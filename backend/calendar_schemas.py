"""Calendar contracts. Google events are not local task records."""

from datetime import date as CalendarDate, datetime, timezone as utc
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from backend.schemas import calendar_date


Identifier = Annotated[str, Field(min_length=1, max_length=1024, pattern=r'^[^\x00-\x1f\x7f]+$')]


class CalendarModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class EventTime(CalendarModel):
    date: CalendarDate | None = None
    date_time: datetime | None = None
    timezone: str | None = None

    _calendar_date = field_validator('date', mode='before')(calendar_date)

    @model_validator(mode='after')
    def valid_time(self):
        if (self.date is None) == (self.date_time is None):
            raise ValueError('Supply exactly one of date or date_time.')
        if self.date is not None:
            if self.timezone is not None:
                raise ValueError('All-day values are calendar dates, without a timezone field.')
            return self
        if not self.timezone:
            raise ValueError('Timed events require an explicit IANA timezone.')
        try:
            zone = ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Unknown IANA timezone.') from None
        if self.date_time.utcoffset() is None:
            raise ValueError('date_time must include an explicit UTC offset.')
        local = self.date_time.astimezone(zone)
        if (local.replace(tzinfo=None) != self.date_time.replace(tzinfo=None)
                or local.utcoffset() != self.date_time.utcoffset()):
            raise ValueError('The offset/local time does not match this timezone (including DST).')
        return self

    def google(self):
        if self.date is not None:
            return {'date': self.date.isoformat()}
        return {'dateTime': self.date_time.isoformat(), 'timeZone': self.timezone}


class EventCreate(CalendarModel):
    title: str = Field(min_length=1, max_length=1024)
    description: str | None = Field(default=None, max_length=20000)
    location: str | None = Field(default=None, max_length=2048)
    start: EventTime
    end: EventTime

    @field_validator('title')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('Title cannot be blank.')
        return value

    @model_validator(mode='after')
    def valid_range(self):
        if (self.start.date is None) != (self.end.date is None):
            raise ValueError('Start and end must both be all-day or both timed.')
        start = self.start.date or self.start.date_time.astimezone(utc.utc)
        end = self.end.date or self.end.date_time.astimezone(utc.utc)
        if end <= start:
            raise ValueError('End must be after start; all-day end is exclusive.')
        return self

    def google(self):
        return {'summary': self.title, 'description': self.description or '',
                'location': self.location or '', 'start': self.start.google(), 'end': self.end.google()}


class EventUpdate(CalendarModel):
    title: str | None = Field(default=None, min_length=1, max_length=1024)
    description: str | None = Field(default=None, max_length=20000)
    location: str | None = Field(default=None, max_length=2048)
    start: EventTime | None = None
    end: EventTime | None = None

    @model_validator(mode='after')
    def valid_patch(self):
        if not self.model_fields_set:
            raise ValueError('Supply at least one changed field.')
        for name in ('title', 'start', 'end'):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f'{name} cannot be null.')
        if self.title is not None and not self.title.strip():
            raise ValueError('Title cannot be blank.')
        return self


class CalendarSelection(CalendarModel):
    calendar_id: Identifier | None


class CalendarRead(BaseModel):
    id: str
    title: str
    timezone: str | None = None
    access_role: str
    primary: bool = False


class CalendarPage(BaseModel):
    calendars: list[CalendarRead]
    next_page_token: str | None = None


class EventRead(BaseModel):
    id: str
    calendar_id: str
    etag: str
    title: str
    description: str | None = None
    location: str | None = None
    start: dict
    end: dict
    status: str
    transparency: str = 'opaque'
    self_response_status: str | None = None
    html_link: str | None = None
    recurring_event_id: str | None = None
    organizer_self: bool = False


class EventPage(BaseModel):
    events: list[EventRead]
    next_page_token: str | None = None
    timezone: str | None = None


class ConnectionStatus(BaseModel):
    account_id: str
    local_development_only: bool = True
    configured: bool
    connected: bool
    requires_reauthorization: bool
    preferred_calendar_id: str | None


class AuthorizationStart(BaseModel):
    authorization_url: str


class CalendarClientConfig(BaseModel):
    local_development_only: bool = True
    account_id: str
    oauth_callback_uri: str


class DisconnectResult(BaseModel):
    disconnected: bool = True
    revocation_confirmed: bool


class CalendarErrorBody(BaseModel):
    code: str
    message: str
    retryable: bool = False


class CalendarErrorResponse(BaseModel):
    detail: CalendarErrorBody


class PreferredCalendarRead(BaseModel):
    preferred_calendar_id: str | None


class DeletedEventRead(BaseModel):
    deleted: bool
    calendar_id: str
    event_id: str
