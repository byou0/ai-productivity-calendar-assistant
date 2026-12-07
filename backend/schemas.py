"""Validated item request and response models."""

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from backend.recurrence_schemas import Schedule
from backend.notification_schemas import ReminderTiming


ItemType = Literal["task", "note"]
TaskPriority = Literal['low', 'normal', 'high', 'urgent']
ItemSection = Literal["inbox", "in_focus", "on_horizon", "cleared"]


def validate_schedule(values, prefix: str, required: bool = False):
    exact_date = getattr(values, f"{prefix}_date")
    instant = getattr(values, f"{prefix}_at")
    start = getattr(values, f"{prefix}_window_start")
    end = getattr(values, f"{prefix}_window_end")
    if (start is None) != (end is None):
        raise ValueError("Both scheduling window boundaries are required")
    if start is not None and end < start:
        raise ValueError("Scheduling window end must not precede its start")
    if sum(value is not None for value in (exact_date, instant, start)) > 1:
        raise ValueError("Use only one scheduling precision: date, timestamp, or window")
    if required and all(value is None for value in (exact_date, instant, start)):
        if not (getattr(values, f"{prefix}_text") or "").strip():
            raise ValueError("A reminder needs a schedule or original reminder text")
    return values


def calendar_date(value):
    if value is None or (isinstance(value, date) and not isinstance(value, datetime)):
        return value
    if isinstance(value, str) and len(value) == 10 and value[4] == "-" and value[7] == "-":
        return date.fromisoformat(value)
    raise ValueError("Use a calendar date in YYYY-MM-DD format")


def utc_instant(value):
    if value is not None:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Exact timestamps must include a timezone offset")
        return value.astimezone(timezone.utc)
    return value


class DueFields(BaseModel):
    due_date: date | None = None
    due_at: datetime | None = None
    due_window_start: date | None = None
    due_window_end: date | None = None
    due_text: str | None = None

    _dates = field_validator("due_date", "due_window_start", "due_window_end", mode="before")(calendar_date)
    _instant = field_validator("due_at")(utc_instant)


class ItemCreate(DueFields):
    # Reject typos/unsupported fields instead of silently discarding user data.
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    description: str | None = None
    type: ItemType = "note"
    section: ItemSection = "inbox"
    section_mode: Literal['automatic', 'manual'] | None = None
    recurrence_schedule: Schedule | None = None
    priority: TaskPriority = 'normal'
    notification: ReminderTiming | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Title must not be blank")
        return value

    @model_validator(mode="after")
    def validate_section(self):
        if self.recurrence_schedule:
            from backend.recurrence import due_matches
            if not due_matches(self.recurrence_schedule, self.model_dump(mode='json')):
                raise ValueError('The independent deadline conflicts with recurrence. Choose the recurrence schedule or keep a one-time task.')
        if self.recurrence_schedule and (self.type != 'task' or self.section == 'cleared'):
            raise ValueError('Only active tasks can be created with recurrence.')
        if self.type == "note" and self.section == "cleared":
            raise ValueError("Notes cannot be completed or placed in cleared")
        return validate_schedule(self, "due")


class ItemRead(ItemCreate):
    stored_due: dict | None = None
    recurrence: dict | None = None
    section_mode: Literal['automatic', 'manual']
    stored_section: ItemSection | None = None
    revision: str
    section_origin: Literal['explicit', 'inferred', 'default']
    id: int
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    capture_id: int | None
    archived_at: datetime | None
    previous_section: Literal["inbox", "in_focus", "on_horizon"] | None


class ItemUpdate(DueFields):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    description: str | None = None
    type: ItemType | None = None
    section: ItemSection | None = None
    section_mode: Literal['automatic', 'manual'] | None = None
    archived: bool | None = None
    completed: bool | None = None
    expected_revision: str | None = None
    priority: TaskPriority | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        # None is an omission default, but cannot explicitly clear required fields.
        for field in ("title", "type", "section", "section_mode", "archived", "completed", "priority"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if self.title is not None:
            self.title = ItemCreate.validate_title(self.title)
        if self.completed is True and self.section not in (None, "cleared"):
            raise ValueError("A completed task must be in cleared")
        if self.completed is False and self.section == "cleared":
            raise ValueError("A reopened task cannot be in cleared")
        return self


class CompletedOccurrenceRead(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    entry_kind: Literal['recurring_occurrence']
    parent_item_id: int
    mark_id: str
    parent_revision: str | None = None
    can_reopen: bool = False
    title: str
    description: str | None
    type: Literal['task']
    section: Literal['cleared']
    priority: TaskPriority
    occurrence_date: date
    scheduled_at: datetime | None
    timezone: str
    completed_at: datetime
    created_at: datetime
    archived_at: None = None


class CompletedRecurringTaskRead(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    entry_kind: Literal['recurring_task']
    parent_item_id: int
    parent_revision: str | None = None
    latest_mark_id: str | None = None
    latest_occurrence_date: date | None = None
    can_reopen: bool = False
    title: str
    type: Literal['task']
    section: Literal['cleared']
    priority: TaskPriority
    completed_count: int = Field(ge=1)
    recurrence_schedule: Schedule
    recurrence_active: bool
    completed_at: datetime
    created_at: datetime
    archived_at: None = None


class CompletedOccurrencePage(BaseModel):
    records: list[CompletedOccurrenceRead]
    has_more: bool
    limit: int
    offset: int


class ClearedPage(BaseModel):
    records: list[ItemRead | CompletedRecurringTaskRead]
    has_more: bool
    limit: int
    offset: int
    completed_this_week: int


class CaptureCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value):
        if not value.strip():
            raise ValueError("Capture text must not be blank")
        return value  # Preserve the exact input, including whitespace.


class CaptureRead(CaptureCreate):
    id: int
    created_at: datetime


class CaptureResult(BaseModel):
    capture: CaptureRead
    items: list[ItemRead]


class ReminderFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    remind_at: datetime | None = None
    remind_date: date | None = None
    remind_window_start: date | None = None
    remind_window_end: date | None = None
    remind_text: str | None = None
    timezone: str | None = None

    @field_validator('timezone')
    @classmethod
    def known_timezone(cls, value):
        if value is not None:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError('Use a valid IANA timezone') from None
        return value

    _dates = field_validator("remind_date", "remind_window_start", "remind_window_end", mode="before")(calendar_date)
    _instant = field_validator("remind_at")(utc_instant)


class ReminderCreate(ReminderFields):
    @model_validator(mode="after")
    def validate_reminder(self):
        return validate_schedule(self, "remind", required=True)


class ReminderUpdate(ReminderFields):
    status: Literal["pending", "dismissed"] | None = None
    expected_revision: str | None = None

    @model_validator(mode="after")
    def validate_status(self):
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be null")
        return self


class ReminderRead(ReminderCreate):
    revision: str
    legacy_unresolved: bool
    id: int
    item_id: int
    status: Literal["pending", "delivered", "dismissed"]
    created_at: datetime
    updated_at: datetime


class ScheduledReminderCreate(ReminderCreate):
    timezone: str
    remind_date: date | None = Field(default=None, description='Specific calendar date for a fully valid sticky reminder. If the user names a day without a time, use this field immediately; no time clarification needed.')
    remind_at: datetime | None = Field(default=None, description='Exact timed reminder only when a time is actually specified or reliably established. Otherwise use remind_date for a known date.')

    @model_validator(mode='after')
    def strict_schedule(self):
        if (self.remind_date is None) == (self.remind_at is None):
            raise ValueError('Choose exactly one reminder date or exact time')
        if self.remind_window_start is not None or self.remind_window_end is not None:
            raise ValueError('Flexible reminders require clarification, not a scheduled notification')
        return self


