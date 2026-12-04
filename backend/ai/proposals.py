"""Bounded creation plans shared by conversational and screenshot entry points."""
from typing import Literal
import json
from pydantic import Field, model_validator
from backend.ai.write_tools import StrictModel, CreateItem, CreateRoutine, CreateReminder
from backend.ai.calendar_tools import CreateCalendarEvent
from backend.calendar_schemas import EventTime, EventCreate


CLASSIFICATION = '''Classify by intent, not the presence of a time: assignments and
repeating obligations (rent/timesheets) are tasks; recurring habits are scheduled
routines; passive routines require explicitly unscheduled tracking. Appointments
and lectures are events. An exam is a completion-tracked scheduled obligation:
use a task and preserve its complete scheduled window in its description for
review; this version has no independently blocked task interval. Never substitute
a deadline for an extracted start/end window. Recurring Calendar series are not
supported: preserve their recurrence wording and ask the user to review an
alternative, never silently create a single occurrence as a complete series.
Missing essential recurrence fields require clarification before creation.'''
CLASSIFICATION += '\nUse scheduled_window for a task/routine with an exact start/end interval. It is validated and retained as review metadata and in the description, not as a Calendar reservation. Limit batches to 20 total actions including attached reminders; explain this limit rather than silently omitting requested items.'


class ScheduledWindow(StrictModel):
    start: EventTime
    end: EventTime

    @model_validator(mode='after')
    def valid_range(self):
        EventCreate(title='Scheduled obligation', start=self.start, end=self.end)
        return self


class CreationProposal(StrictModel):
    operation: Literal['create_item', 'create_routine', 'create_reminder', 'create_calendar_event']
    item: CreateItem | None = None
    routine: CreateRoutine | None = None
    reminder: CreateReminder | None = None
    event: CreateCalendarEvent | None = None
    source_text: str = Field(default='', max_length=4000)
    scheduled_window: ScheduledWindow | None = None

    @model_validator(mode='after')
    def matching_payload(self):
        field = {'create_item': 'item', 'create_routine': 'routine',
                 'create_reminder': 'reminder', 'create_calendar_event': 'event'}[self.operation]
        if getattr(self, field) is None or sum(getattr(self, key) is not None for key in ('item', 'routine', 'reminder', 'event')) != 1:
            raise ValueError('Supply exactly the payload matching operation.')
        if self.scheduled_window and self.operation not in ('create_item', 'create_routine'):
            raise ValueError('Events have their own interval; attached reminders have a notification schedule.')
        return self

    def action(self):
        return next(value for value in (self.item, self.routine, self.reminder, self.event) if value is not None)


class CreationBatch(StrictModel):
    proposals: list[CreationProposal] = Field(min_length=1, max_length=20)

    @model_validator(mode='after')
    def stable_keys(self):
        keys = [proposal.action().action_key for proposal in self.proposals]
        if len(set(keys)) != len(keys):
            raise ValueError('Each proposal requires a distinct stable action_key.')
        fingerprints = []
        for proposal in self.proposals:
            payload = proposal.action().model_dump(mode='json', exclude={'action_key', 'scope', 'assumptions'})
            fingerprints.append(json.dumps({'operation': proposal.operation, 'payload': payload, 'window': proposal.scheduled_window.model_dump(mode='json') if proposal.scheduled_window else None}, sort_keys=True))
        if len(set(fingerprints)) != len(fingerprints):
            raise ValueError('Remove duplicate creation proposals or distinguish their actual fields.')
        parents = {proposal.action().action_key for proposal in self.proposals if proposal.operation == 'create_item'}
        for proposal in self.proposals:
            if proposal.reminder and proposal.reminder.item_action_key and proposal.reminder.item_action_key not in parents:
                raise ValueError('A new reminder parent must be included in this batch.')
        return self


class BatchSubmission(StrictModel):
    """Transport bound only; validate each proposal independently in the service."""
    proposals: list[dict] = Field(min_length=1, max_length=20)


def strict_schema(schema):
    schema.pop('default', None)
    if schema.get('type') == 'object':
        schema['additionalProperties'] = False
        schema['required'] = list(schema.get('properties', {}))
    for value in schema.values():
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, dict):
                strict_schema(child)
    return schema


def definitions():
    from backend.ai.context import compact_schema
    return compact_schema([{'type': 'function', 'name': 'propose_creation_batch', 'strict': True,
        'description': 'Plan up to 20 heterogeneous creations in ONE call, not one model round per item. '
        'Use for multi-item requests. Stable unique action keys, reminders reference item action keys. '
        'This creates a fixed review preview, not saved resources. After success STOP planning and let '
        'the backend request confirmation. If asked for any number choose a small bounded representative '
        'set; do not attempt an unlimited simulation. ' + CLASSIFICATION,
        'parameters': strict_schema(CreationBatch.model_json_schema())}])
