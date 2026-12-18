"""Validated local reminder rules; no client-selected account identity."""
from datetime import timezone
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, field_validator, model_validator


class ReminderTiming(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: bool = False
    offset_minutes: int = Field(default=0, ge=0, le=40320)
    date_hour: int = Field(default=9, ge=0, le=23)
    timezone: str = 'UTC'
    remind_at: AwareDatetime | None = None

    @model_validator(mode='before')
    @classmethod
    def preferred_defaults(cls, value):
        if not isinstance(value,dict): return value
        from backend.preferences import current
        pref=current.get() or {}
        value=dict(value)
        if not value.get('remind_at'):
            value.setdefault('offset_minutes',pref.get('reminder_offset_minutes',0))
        value.setdefault('date_hour',pref.get('reminder_date_hour',9))
        return value

    @model_validator(mode='after')
    def timing_mode(self):
        if self.remind_at is not None and self.offset_minutes:
            raise ValueError('Choose an explicit reminder time or a relative offset, not both.')
        return self

    @field_validator('timezone')
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Use a valid IANA timezone.') from None
        return value

    @field_validator('remind_at')
    @classmethod
    def utc(cls, value):
        return value.astimezone(timezone.utc) if value else None


class RuleCreate(ReminderTiming):
    source_kind: Literal['item', 'routine', 'calendar_event']
    source_id: str = Field(min_length=1, max_length=1024)
    calendar_id: str | None = Field(default=None, min_length=1, max_length=1024)
    request_id: UUID
    expected_revision: str = Field(min_length=1, max_length=1024)

    @model_validator(mode='after')
    def source(self):
        if (self.source_kind == 'calendar_event') != bool(self.calendar_id):
            raise ValueError('Only calendar events require calendar_id.')
        if self.source_kind != 'calendar_event' and (not self.source_id.isdecimal() or int(self.source_id) < 1):
            raise ValueError('Use a positive item/routine ID.')
        if self.source_kind != 'calendar_event':
            self.source_id = str(int(self.source_id))
        return self


class RuleUpdate(ReminderTiming):
    expected_revision: str

    @model_validator(mode='before')
    @classmethod
    def preferred_defaults(cls, value):
        # Updates merge into a saved rule; omitted timing must stay omitted.
        return value


class ReadUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    read: bool


class BrowserClaim(BaseModel):
    model_config = ConfigDict(extra='forbid')
    device_id: UUID
    since: AwareDatetime


class ConfirmReminder(ReminderTiming):
    action_id: UUID
