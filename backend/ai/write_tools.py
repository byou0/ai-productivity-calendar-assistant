"""Typed write proposals; backend planning, confirmation and execution stay authoritative."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator, AwareDatetime
from backend.schemas import ItemCreate, ScheduledReminderCreate
from backend.ai.context import compact_schema
from backend.recurrence_schemas import RoutineCreate, RoutineUpdate, Schedule
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo
from pydantic.json_schema import SkipJsonSchema


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Assumption(StrictModel):
    field: str = Field(min_length=1, max_length=60)
    origin: Literal['explicit', 'inferred', 'default']
    explanation: str = Field(min_length=1, max_length=400)
    show_to_user: bool = Field(default=False, description='True only for a consequential assumption the user may need to correct or genuine uncertainty. False for routine relative-date conversion, ordinary title cleanup, or expected section classification. Keep any displayed explanation brief.')


class Action(StrictModel):
    action_key: str = Field(min_length=1, max_length=80, pattern=r'^[a-zA-Z0-9_-]+$')
    scope: Literal['specific', 'broad', 'high_impact']
    assumptions: list[Assumption] = Field(max_length=12)


class AgentSchedule(Schedule):
    """Normalize redundant model representations, without changing recurrence semantics."""
    @model_validator(mode='before')
    @classmethod
    def canonical_schedule(cls, value):
        if not isinstance(value, dict):
            return value
        value = dict(value)
        try:
            start = date.fromisoformat(str(value.get('start_date')))
        except ValueError:
            return value  # The regular date validator reports the invalid field.
        if value.get('frequency') == 'weekly' and value.get('weekdays'):
            days = value['weekdays']
            if days == [start.weekday()] and not isinstance(days[0], bool):
                value['weekdays'] = []
            else:
                raise ValueError('weekdays must be [] for weekly recurrence, or one weekday matching start_date (Monday=0). Use frequency=weekdays for selected days.')
        raw_time = value.get('scheduled_time')
        if isinstance(raw_time, str):
            try:
                try:
                    parsed = time.fromisoformat(raw_time)
                except ValueError:
                    raise ValueError('scheduled_time must be a valid local HH:MM or HH:MM:SS time.') from None
                if parsed.tzinfo:
                    zone = ZoneInfo(value.get('timezone', 'UTC'))
                    wall = datetime.combine(start, parsed.replace(tzinfo=None))
                    matches = [wall.replace(tzinfo=zone, fold=fold) for fold in (0, 1)]
                    if not any(instant.utcoffset() == parsed.utcoffset() and instant.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) == wall for instant in matches):
                        raise ValueError('scheduled_time offset must match timezone on start_date; use local HH:MM without an offset.')
                    value['scheduled_time'] = parsed.replace(tzinfo=None).isoformat()
            except (KeyError, TypeError):
                pass  # Preserve regular timezone/time validation.
        return value


class AgentItemCreate(ItemCreate):
    recurrence_schedule: AgentSchedule | None = None
    # Priority is manual metadata, never a model-facing action parameter.
    priority: SkipJsonSchema[Literal['normal']] = 'normal'
    notification: SkipJsonSchema[None] = None

    @model_validator(mode='before')
    @classmethod
    def no_priority_assignment(cls, values):
        if isinstance(values, dict) and 'priority' in values:
            raise ValueError('Priority is user-controlled metadata. Use the manual task editor.')
        if isinstance(values, dict) and values.get('notification') is not None:
            raise ValueError('Reminder choices must come from the existing confirmation controls.')
        return values


class CreateItem(Action):
    item: AgentItemCreate
    section_origin: Literal['explicit', 'inferred', 'default']

    @model_validator(mode='after')
    def placement_preference(self):
        from backend.preferences import current
        pref=current.get() or {}
        if self.section_origin != 'explicit':
            destination=pref.get('default_placement','automatic')
            if self.item.type=='task' and self.item.section!='inbox' and destination!='automatic':
                self.item.section=destination
                self.item.section_mode='manual'
                # The saved manual destination is an explicit user preference,
                # bound into this proposal before review, not model authority.
                self.section_origin='explicit'
            else:
                self.item.section_mode='automatic'
        return self


ItemField = Literal['title', 'description', 'type', 'section', 'section_mode', 'completed', 'archived',
                    'due_date', 'due_at', 'due_window_start', 'due_window_end', 'due_text', 'priority']
ReminderField = Literal['remind_date', 'remind_at', 'remind_text', 'timezone', 'status']


class ItemChange(StrictModel):
    field: ItemField
    value: str | bool | None


class ReminderChange(StrictModel):
    field: ReminderField
    value: str | None


class ItemTarget(Action):
    item_id: int = Field(gt=0, strict=True)
    expected_revision: str = Field(min_length=1, max_length=80)


class UpdateItem(ItemTarget):
    changes: list[ItemChange] = Field(min_length=1, max_length=14)
    section_origin: Literal['explicit', 'inferred', 'default']
    classification_reason: Literal['deadline', 'urgency', 'explicit', 'none'] = 'none'
    priority_origin: Literal['explicit'] | None = None

    @model_validator(mode='after')
    def explicit_priority(self):
        priorities = [change.value for change in self.changes if change.field == 'priority']
        if priorities and self.priority_origin != 'explicit':
            raise ValueError('Change priority only at the user\'s explicit request; set priority_origin=explicit.')
        if any(value not in ('low', 'normal', 'high', 'urgent') for value in priorities):
            raise ValueError('Priority must be low, normal, high or urgent.')
        return self


class ReminderTarget(Action):
    reminder_id: int = Field(gt=0, strict=True)
    expected_revision: str = Field(min_length=1, max_length=80)


class UpdateReminder(ReminderTarget):
    changes: list[ReminderChange] = Field(min_length=1, max_length=6)


class CreateReminder(Action):
    item_id: int | None = Field(gt=0, strict=True)
    item_action_key: str | None
    reminder: ScheduledReminderCreate

    @model_validator(mode='after')
    def parent(self):
        if (self.item_id is None) == (self.item_action_key is None):
            raise ValueError('Supply an existing item_id OR the action_key of a new item')
        return self


class Clarification(StrictModel):
    question: str = Field(min_length=1, max_length=600)
    known_intent: str = Field(min_length=1, max_length=2000)
    missing_fields: list[str] = Field(min_length=1, max_length=12)
    candidate_item_ids: list[int] = Field(max_length=25)
    candidate_reminder_ids: list[int] = Field(max_length=25)
    candidate_routine_ids: list[int] = Field(default_factory=list, max_length=25)
    suggestions: list[str] = Field(max_length=5)


class Resolve(StrictModel):
    interaction_id: str
    decision: Literal['confirm', 'cancel', 'answer']
    selected_item_id: int | None
    selected_reminder_id: int | None
    selected_routine_id: int | None = None


class AgentRoutineCreate(RoutineCreate):
    schedule: AgentSchedule | None = None
    notification: SkipJsonSchema[None] = None


class CreateRoutine(Action):
    routine: AgentRoutineCreate


class RoutineTarget(Action):
    routine_id: int = Field(gt=0, strict=True)
    expected_revision: str = Field(min_length=1, max_length=80)


class RoutineChange(StrictModel):
    field: Literal['title', 'description', 'schedule', 'paused', 'show_in_overview']
    value: str | bool | AgentSchedule | None


class UpdateRoutine(RoutineTarget):
    changes: list[RoutineChange] = Field(min_length=1, max_length=4)

    @model_validator(mode='after')
    def valid_changes(self):
        if len({change.field for change in self.changes}) != len(self.changes):
            raise ValueError('Duplicate routine changes.')
        RoutineUpdate.model_validate({'expected_revision': self.expected_revision,
            **{change.field: change.value for change in self.changes}})
        return self


class MarkRoutine(RoutineTarget):
    rule_id: str | None
    occurrence_date: date | None
    status: Literal['completed', 'skipped']


class TaskRecurrence(ItemTarget):
    schedule: AgentSchedule | None
    replace_existing_due: bool = False


class MarkTask(ItemTarget):
    rule_id: str
    occurrence_date: date
    status: Literal['completed', 'skipped']


class ReopenTaskOccurrence(ItemTarget):
    mark_id: str = Field(min_length=1)
    expected_marked_at: AwareDatetime


MODELS = {'create_item': CreateItem, 'update_item': UpdateItem,
          'create_routine': CreateRoutine, 'update_routine': UpdateRoutine,
          'mark_routine': MarkRoutine, 'set_task_recurrence': TaskRecurrence,
          'mark_task_occurrence': MarkTask,
          'reopen_task_occurrence': ReopenTaskOccurrence,
          'create_reminder': CreateReminder, 'update_reminder': UpdateReminder,
          'delete_reminder': ReminderTarget, 'request_clarification': Clarification,
          'resolve_interaction': Resolve}
DESCRIPTIONS = {
    'reopen_task_occurrence': 'Reopen one exact completed recurring-task occurrence. Read get_task_recurrence recent_completed_occurrences for its mark_id (id), marked_at and can_reopen plus current task revision. For an unambiguous request to undo the latest completion choose the most recently marked completion, not the next scheduled date. Match a requested historical date exactly; clarify ambiguous targets and do not guess if outside the returned history. Use expected_marked_at from that record. Soft-removes only that completion; keeps the parent active, recurrence anchor and other completions. No extra confirmation for this local change. Replaced/removed schedules cannot be reopened. Reuse action_key on retries.',
    'create_routine': 'Create a habit/practice, not a repeating obligation (use create_item recurrence_schedule for rent, timesheets, trash). schedule=null is ONLY for explicitly unscheduled elapsed-time/activity tracking, NEVER a fallback for missing recurrence information. Support daily, weekly, weekdays (Monday=0), or monthly with required day_of_month=1..31. Clarify missing essential day before proposing creation. Time is optional; do not invent notification times. One persistent routine, no task copies.',
    'update_routine': 'Edit a retrieved routine or pause/resume it using typed changes and the retrieved expected_revision. Omit unchanged fields; a schedule change with value=null explicitly makes it passive. Resolve similar names using find_routines; clarify if multiple plausible matches. Never guess IDs.',
    'mark_routine': 'Record a completion or skip using the exact current outstanding.rule_id and occurrence_date returned by get_routine/find_routines. For a passive mark both are null and status=completed. No arbitrary backdating, no completing all missed occurrences. Reuse a stable action_key for retries.',
    'set_task_recurrence': 'Add/change/remove recurrence using the actual task revision. A compatible one-time deadline is consumed; a conflict requires asking whether to use recurrence or keep a one-time task. replace_existing_due=true is only for the user explicitly choosing recurrence over the old deadline; never silently change the anchor. schedule=null stops recurrence, preserves history and leaves the task undated. Active recurring deadlines must be edited here, not via update_item due fields. No duplicate task copies.',
    'mark_task_occurrence': 'Complete the authoritative completion_target from current item.recurrence/get_task_recurrence: outstanding first, otherwise the next uncompleted scheduled occurrence, which may be completed early. Skip is only for an outstanding occurrence. Send its exact rule_id/date; never skip over an outstanding occurrence or mark multiple future dates automatically. A fresh item read with metadata is sufficient. Keeps the parent and recurrence anchor unchanged; use this instead of completed=true. Clarify only genuinely ambiguous identity.',
    'create_item': 'Propose creating a task/note. Choose a contextual base section: unresolved ideas inbox; urgent work in_focus; later plans on_horizon; only completed tasks cleared. Backend automatically places organized dated tasks using its upcoming window. Set section_origin=explicit only for an intentional user placement, not your recommendation; recommendations use inferred/default and remain automatic. Do not invent urgency or deadlines. Include consequential assumptions/provenance. action_key is stable within this request. Proposals are NOT yet persisted items: backend executes the whole plan after planning finishes.',
    'update_item': 'Propose editing a previously retrieved item using its actual revision. A fresh unambiguous find_items result already supplies the ID and revision; do not repeat it with get_item. Typed field assignments preserve omitted fields; null clears nullable fields. Clear conflicting schedule precision fields explicitly. Include a newly inferred base section only when deadline/urgency changes; section_mode=manual is protected. Change section_mode only on explicit user request: automatic releases the placement override; manual keeps it. Such requests use section_origin=explicit. Lifecycle uses completed/archived booleans. No mutation occurs until backend finalizes the whole plan.',
    'create_reminder': 'Propose an attached date-only sticky or exact timed reminder. Search/reuse a confident existing parent; if none exists, create an identifiable task/note and link it via item_action_key without asking permission. Multiple plausible parents require clarification. Check existing reminders on reused items to avoid repeating the same pending schedule. A SPECIFIC DAY WITHOUT A TIME is sufficient: immediately propose remind_date and remind_at=null, never ask for an optional time. Exactly one schedule, timezone and original wording. No flexible/text-only schedules. For a newly planned item use item_action_key, otherwise known item_id. Backend resolves IDs after item creation.',
    'update_reminder': 'Propose reminder schedule edits or status pending/dismissed using a retrieved reminder revision. Date/time are mutually exclusive: clear the other with null. Setting a schedule resolves legacy flexible fields. No notification delivery.',
    'delete_reminder': 'Propose deleting a retrieved reminder. Backend ALWAYS requires confirmation.',
    'request_clarification': 'Persist a targeted unresolved question, known intent, missing fields, retrieved candidate IDs and optional proposed answer labels. Use for consequential ambiguous targets or insufficient reminder schedules. Do not create duplicate items merely to hold an unresolved reminder on an existing item.',
    'resolve_interaction': 'Resolve a persisted interaction using the CURRENT user reply. Confirmation only succeeds with server-verified consent for one fixed preview or a trusted UI control. Cancellation does not mutate records. Clarification selections must match stored candidates; obtain current revisions before proposing writes.',
}


def definitions():
    def strict(schema):
        schema.pop('default', None)
        if schema.get('type') == 'object':
            schema['additionalProperties'] = False
            schema['required'] = list(schema.get('properties', {}))
        for value in list(schema.values()):
            if isinstance(value, dict):
                strict(value)
            elif isinstance(value, list):
                for entry in value:
                    if isinstance(entry, dict):
                        strict(entry)
        return schema
    return compact_schema([{'type': 'function', 'name': name, 'description': DESCRIPTIONS[name],
             'strict': True, 'parameters': strict(model.model_json_schema())}
            for name, model in MODELS.items()])


def changes_dict(changes):
    if len({change.field for change in changes}) != len(changes):
        raise ValueError('Duplicate field assignments are not allowed')
    return {change.field: change.value for change in changes}
