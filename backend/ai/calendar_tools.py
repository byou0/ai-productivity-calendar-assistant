"""Model-facing Calendar contracts and external execution through the shared services."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from backend.ai.write_tools import Action
from backend.ai.context import compact_schema
from backend.calendar_schemas import EventCreate, EventTime, EventUpdate
from backend.database import get_connection
from backend.repositories import calendar as calendar_repository
from backend.services import calendar as calendar_service, calendar_auth
from backend.services.calendar_errors import CalendarFailure


_access_error = ContextVar('calendar_agent_access_error', default=None)


@contextmanager
def request_scope(request):
    """Apply the same local HTTP authorization boundary as manual Calendar routes."""
    from backend.api.calendar import local_only
    failure = None
    try:
        local_only(request, request.headers.get('x-dehaze-calendar'))
    except CalendarFailure as error:
        failure = error
    token = _access_error.set(failure)
    try:
        yield
    finally:
        _access_error.reset(token)


def check_access():
    if _access_error.get() is not None:
        raise _access_error.get()


class Arguments(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Empty(Arguments):
    pass


class CalendarList(Arguments):
    page_size: int = Field(default=25, ge=1, le=100)
    page_token: str | None = Field(default=None, max_length=4096)


class CalendarEvents(CalendarList):
    calendar_id: str | None = Field(default=None, max_length=1024)
    start: datetime
    end: datetime

    @model_validator(mode='after')
    def bounded(self):
        if self.start.utcoffset() is None or self.end.utcoffset() is None or not timedelta(0) < self.end - self.start <= timedelta(days=366):
            raise ValueError('Use an offset-aware increasing range no longer than 366 days.')
        return self


class CalendarEvent(Arguments):
    calendar_id: str | None = Field(default=None, max_length=1024)
    event_id: str = Field(min_length=1, max_length=1024)


class CreateCalendarEvent(Action):
    calendar_id: str | None = Field(default=None, max_length=1024)
    event: EventCreate


class EventChange(Arguments):
    field: Literal['title', 'description', 'location', 'start', 'end']
    value: str | EventTime | None


class UpdateCalendarEvent(Action):
    calendar_id: str | None = Field(default=None, max_length=1024)
    event_id: str = Field(min_length=1, max_length=1024)
    expected_etag: str = Field(min_length=1, max_length=256)
    changes: list[EventChange] = Field(min_length=1, max_length=5)


class DeleteCalendarEvent(Action):
    calendar_id: str | None = Field(default=None, max_length=1024)
    event_id: str = Field(min_length=1, max_length=1024)
    expected_etag: str = Field(min_length=1, max_length=256)


READS = {'calendar_status': Empty, 'list_calendars': CalendarList,
         'list_calendar_events': CalendarEvents, 'get_calendar_event': CalendarEvent}
WRITES = {'create_calendar_event': CreateCalendarEvent, 'update_calendar_event': UpdateCalendarEvent,
          'delete_calendar_event': DeleteCalendarEvent}
DESCRIPTIONS = {
    'calendar_status': 'Read Google connection/configuration status and the explicitly preferred calendar. No credentials are returned. Disconnected users must connect through Calendar; never claim unavailable personal events.',
    'list_calendars': 'Read one bounded page of accessible subscribed calendars, roles and IDs. Use actual calendar choices or the saved preference; do not invent a calendar. Follow next_page_token when relevant.',
    'list_calendar_events': 'Read events overlapping a bounded offset-aware start/end range, in start-time order. Interpret local days using the user timezone. Results may be paginated; do not claim full coverage before checking next_page_token. Resolve ambiguous matches before editing.',
    'get_calendar_event': 'Read full current event details including its actual calendar ID and ETag before changing it.',
    'create_calendar_event': 'Propose a Google event through the shared Calendar service. Both start and end and a validated timezone are required for timed events; all-day ends are exclusive. Use the preferred calendar when omitted. Do not invent durations, attendees or missing commitments. No changes occur until the whole plan is finalized. Backend cards provide Edit event and version-checked creation Undo.',
    'update_calendar_event': 'Propose supported edits to a freshly retrieved Google event with its exact ETag. Changes are explicit typed assignments: null clears description/location only. Preserve other fields. Resolve multiple plausible matches before selecting the event. Backend cards offer Edit event and Undo only when saved prior fields can be safely restored.',
    'delete_calendar_event': 'Propose deleting a retrieved Google event using its exact ETag. Backend ALWAYS requires confirmation of this fixed calendar/event/version. Never claim success while pending. No automatic Calendar Undo.',
}


def definitions():
    def strict(schema):
        schema.pop('default', None)
        if schema.get('type') == 'object':
            schema['additionalProperties'] = False
            schema['required'] = list(schema.get('properties', {}))
        for value in schema.values():
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, dict):
                    strict(child)
        return schema
    return compact_schema([{'type': 'function', 'name': name, 'description': DESCRIPTIONS[name],
                            'strict': True, 'parameters': strict(model.model_json_schema())}
                           for name, model in {**READS, **WRITES}.items()])


def account_id():
    return calendar_auth.settings().account_id


def read(name, arguments):
    try:
        check_access()
        args = READS[name].model_validate_json(arguments)
        account = account_id()
        if name == 'calendar_status':
            result = calendar_auth.status(account)
        elif name == 'list_calendars':
            result = calendar_service.list_calendars(account, args.page_size, args.page_token)
        elif name == 'get_calendar_event':
            result = calendar_service.get_event(account, args.event_id, args.calendar_id)
        else:
            result = calendar_service.list_events(account, args.start, args.end, args.calendar_id, args.page_size, args.page_token)
            result['events'] = [{key: value for key, value in event.items() if key not in ('description', 'html_link')} for event in result['events']]
        return {'ok': True, 'data': result}
    except CalendarFailure as error:
        return {'ok': False, 'error': {'code': error.code, 'message': error.message, 'retryable': error.retryable}}
    except ValueError:
        return {'ok': False, 'error': {'code': 'invalid_arguments', 'message': 'Use bounded dates and the documented Calendar fields.'}}


def prepare(operation, parsed):
    check_access()
    account = account_id()
    status = calendar_auth.status(account)
    if not status['connected']:
        raise CalendarFailure(409, 'calendar_disconnected', 'Connect Google Calendar in the Calendar page first.')
    payload = parsed.model_dump(mode='json')
    payload['calendar_id'] = calendar_service.resolve_calendar(account, parsed.calendar_id)
    payload['_calendar_account'] = account
    payload['_calendar_generation'] = calendar_repository.account(account)['generation']
    payload['_targets'] = {}
    if operation != 'create_calendar_event':
        if operation == 'update_calendar_event':
            if len({change.field for change in parsed.changes}) != len(parsed.changes):
                raise ValueError('Duplicate changes')
            EventUpdate.model_validate({change['field']: change['value'] for change in payload['changes']})
        event = calendar_service.get_event(account, parsed.event_id, payload['calendar_id'])
        if event['etag'] != parsed.expected_etag:
            raise CalendarFailure(409, 'stale_event', 'This event changed. Retrieve current details before proposing a change.')
        payload['calendar_id'] = event['calendar_id']
        payload['_before'] = event
        payload['_calendar_name'] = event.get('calendar_name') or event['calendar_id']
        payload['_target_title'] = event['title']
    else:
        payload['_target_title'] = parsed.event.title
    return payload


def execute_pending(turn):
    """Execute reserved external work only AFTER the plan/confirmation transaction commits."""
    from backend.repositories.conversations import now
    from backend.services.actions import current_turn
    sources = {turn['id']}
    with closing(get_connection()) as connection:
        sources.update(row['turn_id'] for row in connection.execute('SELECT turn_id FROM agent_interactions WHERE resolved_by=?', (turn['user_message_id'],)))
        rows = [dict(row) for row in connection.execute('''SELECT a.* FROM agent_actions a JOIN chat_turns t ON t.id=a.turn_id
            WHERE t.conversation_id=? AND a.operation LIKE '%calendar_event' ORDER BY a.sequence''', (turn['conversation_id'],)) if row['turn_id'] in sources]
    for row in rows:
        prior = json.loads(row['result'] or '{}')
        eligible = row['status'] == 'ready' or row['status'] == 'executing' and (row['external_lease_until'] or '') < now()
        eligible = eligible or row['status'] == 'failed' and prior.get('error', {}).get('retryable') and turn['attempt'] > 1
        if not eligible:
            continue
        check_access()
        lease = (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat()
        with closing(get_connection()) as connection, connection:
            connection.execute('BEGIN IMMEDIATE'); current_turn(connection, turn)
            fresh = connection.execute('SELECT * FROM agent_actions WHERE id=?', (row['id'],)).fetchone()
            if fresh['status'] in ('succeeded', 'cancelled', 'planned', 'pending_confirmation') or fresh['status'] == 'executing' and (fresh['external_lease_until'] or '') >= now():
                continue
            from backend.services import approval
            approved = [json.loads(saved['payload']) for saved in connection.execute("SELECT payload FROM agent_interactions WHERE conversation_id=? AND kind='confirmation' AND status='resolved'",(turn['conversation_id'],))]
            if not any(saved.get('resolution_decision')=='confirm' and saved.get('approved_fingerprints',{}).get(fresh['id'])==approval.fingerprint(fresh) for saved in approved):
                result={'summary':'Calendar action needs fresh approval','error':{'code':'approval_required','message':'This exact Calendar proposal has not been approved. Request a fresh preview.','retryable':False}}
                values=json.loads(fresh['arguments'])
                prior=connection.execute('SELECT status FROM calendar_operations WHERE account_id=? AND request_key=?',(values['_calendar_account'],'agent-'+fresh['id'])).fetchone()
                if prior and prior['status'] in ('uncertain','succeeded'):
                    result['uncertain']=True
                    result['error']['message']='Approval metadata does not match this earlier attempt. Check Calendar and reconcile its recorded outcome before proposing another event; no new write was attempted.'
                connection.execute("UPDATE agent_actions SET status='failed',result=? WHERE id=?",(json.dumps(result),fresh['id']))
                continue
            row=dict(fresh)
            connection.execute("UPDATE agent_actions SET status='executing',external_lease_until=? WHERE id=?", (lease, row['id']))
        args = json.loads(row['arguments'])
        try:
            if calendar_repository.account(args['_calendar_account'])['generation'] != args['_calendar_generation']:
                raise CalendarFailure(409, 'connection_changed', 'The Google connection changed. Request a fresh operation.')
            from backend.services.calendar_conflicts import gate
            if not gate(turn, row, args, lease):
                continue
            data = args.get('event') if row['operation'] == 'create_calendar_event' else (
                {change['field']: change['value'] for change in args['changes']} if row['operation'] == 'update_calendar_event' else None)
            value = calendar_service.write(args['_calendar_account'], row['operation'].split('_')[0], 'agent-' + row['id'],
                data, args.get('event_id'), args.get('expected_etag'), args['calendar_id'])
            result = {'before': args.get('_before'), 'after': None if row['operation'] == 'delete_calendar_event' else value,
                'resource_id': value.get('id') or args.get('event_id'),
                'summary': row['operation'].replace('_', ' ').capitalize() + ': ' + (value.get('title') or args['_target_title'])}
            status = 'succeeded'
        except Exception as error:
            status = 'failed'
            result = {'before': args.get('_before'), 'after': None, 'resource_id': args.get('event_id'),
                'summary': 'Calendar action did not complete', 'error': {
                    'code': error.code if isinstance(error, CalendarFailure) else 'calendar_unavailable',
                    'message': error.message if isinstance(error, CalendarFailure) else 'Calendar could not complete the request. Retry the saved reply to recover the same operation.',
                    'retryable': error.retryable if isinstance(error, CalendarFailure) else True}}
        with closing(get_connection()) as connection, connection:
            if status == 'succeeded':
                from backend.services.notification_actions import attach
                try:
                    attach(connection, row, args, result)
                except Exception:
                    # External event creation cannot be rolled back by SQLite.
                    # Keep its successful ledger result and report the local gap.
                    result['notification_warning'] = 'The event was saved, but no app reminder was added. Google alerts are not duplicated; review reminder settings in Notifications.'
            if status=='failed':
                operation=connection.execute('SELECT status FROM calendar_operations WHERE account_id=? AND request_key=?',(args['_calendar_account'],'agent-'+row['id'])).fetchone()
                result['uncertain']=bool(operation and operation['status']=='uncertain')
                if result['uncertain']:result['summary']='Calendar outcome uncertain: '+args['_target_title']
            connection.execute('''UPDATE agent_actions SET status=?,result=?,external_lease_until=NULL
                WHERE id=? AND status='executing' AND external_lease_until=?''', (status, json.dumps(result), row['id'], lease))


def refresh_results(outcome):
    from backend.services.actions import action_block
    if not outcome or not outcome.get('actions'):
        return outcome
    with closing(get_connection()) as connection:
        outcome['actions'] = [action_block(dict(connection.execute('SELECT * FROM agent_actions WHERE id=?', (entry['action_id'],)).fetchone())) for entry in outcome['actions']]
    return outcome
