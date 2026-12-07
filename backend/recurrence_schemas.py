"""Schedules are local calendar rules, not notification delivery instructions."""
from datetime import date, datetime, time, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, AwareDatetime

from backend.organization import organization_context
from backend.notification_schemas import ReminderTiming


class Schedule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    frequency: Literal['daily', 'weekly', 'weekdays', 'monthly']
    start_date: date
    weekdays: list[int] = Field(default_factory=list, max_length=7, description='Only frequency=weekdays uses this list: Monday=0 through Sunday=6. For weekly, daily and monthly use []; weekly follows start_date weekday.')
    day_of_month: int | None = Field(default=None, ge=1, le=31, strict=True)
    scheduled_time: time | None = Field(default=None, description='LOCAL wall-clock HH:MM or HH:MM:SS, without UTC offset or Z. Timezone is supplied separately and daylight saving follows it.')
    timezone: str = Field(default_factory=lambda: organization_context()[2].key)

    @field_validator('timezone')
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Use a valid IANA timezone.') from None
        return value

    @model_validator(mode='after')
    def valid_rule(self):
        if self.frequency == 'monthly' and self.day_of_month is None:
            raise ValueError('Monthly recurrence requires a selected day of the month.')
        if self.frequency != 'monthly' and self.day_of_month is not None:
            raise ValueError('Only monthly recurrence accepts a day of the month.')
        if any(isinstance(day, bool) or day < 0 or day > 6 for day in self.weekdays):
            raise ValueError('Weekdays use Monday=0 through Sunday=6.')
        if len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError('Weekdays must not repeat.')
        if self.frequency == 'weekdays' and not self.weekdays:
            raise ValueError('Choose at least one weekday.')
        if self.frequency != 'weekdays' and self.weekdays:
            raise ValueError('Only selected-weekday schedules accept weekdays.')
        if self.scheduled_time and self.scheduled_time.tzinfo:
            raise ValueError('Use a local time without an offset.')
        return self


class RoutineCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    schedule: Schedule | None = None
    show_in_overview: bool = False
    notification: ReminderTiming | None = None

    @field_validator('title')
    @classmethod
    def title_not_blank(cls, value):
        if not value.strip():
            raise ValueError('Title cannot be blank.')
        return value.strip()


class RoutineUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: str
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    schedule: Schedule | None = None
    paused: bool | None = None
    show_in_overview: bool | None = None

    @model_validator(mode='after')
    def required_values(self):
        for name in ('title', 'paused', 'show_in_overview'):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f'{name} cannot be null.')
        if self.title is not None:
            self.title = RoutineCreate.title_not_blank(self.title)
        return self


class TaskSchedule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: str
    schedule: Schedule | None
    replace_existing_due: bool = False


class OccurrenceAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: str = Field(min_length=1, max_length=128)
    expected_revision: str
    rule_id: str | None = None
    occurrence_date: date | None = None
    status: Literal['completed', 'skipped'] = 'completed'

    @model_validator(mode='after')
    def paired_target(self):
        if (self.rule_id is None) != (self.occurrence_date is None):
            raise ValueError('Provide both rule_id and occurrence_date.')
        return self


class MarkEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_marked_at: str
    marked_at: AwareDatetime

    @field_validator('marked_at')
    @classmethod
    def utc_mark(cls, value):
        return value.astimezone(timezone.utc)


class OccurrenceReopen(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: str = Field(min_length=1)
    expected_marked_at: AwareDatetime
