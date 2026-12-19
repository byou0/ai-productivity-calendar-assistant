"""Shared Calendar operations for manual requests, agent actions and compensating Undo."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

from pydantic import ValidationError

from backend.calendar_schemas import EventCreate, EventTime, EventUpdate
from backend.services.calendar_context import repository
from backend.services.calendar_errors import CalendarFailure
from backend.services.calendar_google import gateway


EVENT_FIELDS = ('id,etag,summary,description,location,start,end,status,transparency,attendees(self,responseStatus),htmlLink,'
                'recurringEventId,recurrence,organizer(self),locked,eventType,extendedProperties,reminders')
CALENDAR_FIELDS = 'id,summary,timeZone,accessRole,primary,defaultReminders'


def calendar_view(raw):
    return {'id': raw['id'], 'title': raw.get('summary', ''), 'timezone': raw.get('timeZone'),
            'access_role': raw.get('accessRole', 'none'), 'primary': raw.get('primary', False)}


def event_view(raw, calendar_id, default_reminders=None):
    reminders = raw.get('reminders', {})
    uses_defaults = reminders.get('useDefault', 'reminders' not in raw)
    configured = (bool(default_reminders) if default_reminders is not None else True) if uses_defaults else bool(reminders.get('overrides'))
    return {'id': raw['id'], 'calendar_id': calendar_id, 'etag': raw['etag'],
            'title': raw.get('summary', ''), 'description': raw.get('description'),
            'location': raw.get('location'), 'start': raw.get('start', {}), 'end': raw.get('end', {}),
            'status': raw.get('status', 'confirmed'), 'transparency': raw.get('transparency', 'opaque'),
            'self_response_status': next((entry.get('responseStatus') for entry in raw.get('attendees', []) if entry.get('self')), None),
            'html_link': raw.get('htmlLink'),
            'recurring_event_id': raw.get('recurringEventId'),
            'organizer_self': raw.get('organizer', {}).get('self', False),
            'google_reminders': reminders, 'google_alerts_configured': configured}


def resolve_calendar(account_id, calendar_id):
    chosen = calendar_id or repository.account(account_id)['preferred_calendar_id']
    if not chosen:
        raise CalendarFailure(422, 'calendar_required', 'Supply calendar_id or explicitly select a preferred calendar first.')
    return chosen


def access(api, calendar_id, write=False):
    # Resolves aliases such as primary to Google's canonical calendar ID.
    raw = api.call('calendarList', 'get', calendarId=calendar_id, fields=CALENDAR_FIELDS)
    allowed = {'owner', 'writer'} if write else {'owner', 'writer', 'reader'}
    if raw.get('accessRole') not in allowed:
        raise CalendarFailure(403, 'calendar_permission_denied', 'This calendar does not grant the required event access.')
    return raw


def list_calendars(account_id, page_size=50, page_token=None):
    if not 1 <= page_size <= 100:
        raise CalendarFailure(422, 'invalid_page_size', 'Calendar page_size must be between 1 and 100.')
    with gateway(account_id) as (api, _):
        raw = api.call('calendarList', 'list', maxResults=page_size, pageToken=page_token,
                       fields=f'items({CALENDAR_FIELDS}),nextPageToken')
        return {'calendars': [calendar_view(x) for x in raw.get('items', [])],
                'next_page_token': raw.get('nextPageToken')}


def select_calendar(account_id, calendar_id):
    if calendar_id is None:
        repository.preference(account_id, None)
    else:
        with gateway(account_id) as (api, _):
            # A preferred calendar is also the default creation destination, so require write access.
            raw = access(api, calendar_id, write=True)
            repository.preference(account_id, raw['id'])
    return {'preferred_calendar_id': repository.account(account_id)['preferred_calendar_id']}


def list_events(account_id, start, end, calendar_id=None, page_size=50, page_token=None):
    if (start.utcoffset() is None or end.utcoffset() is None
            or end.astimezone(timezone.utc) <= start.astimezone(timezone.utc)
            or end.astimezone(timezone.utc) - start.astimezone(timezone.utc) > timedelta(days=366)):
        raise CalendarFailure(422, 'invalid_time_range', 'Supply offset-aware start/end, increasing and no more than 366 days apart.')
    if not 1 <= page_size <= 100:
        raise CalendarFailure(422, 'invalid_page_size', 'Event page_size must be between 1 and 100.')
    chosen = resolve_calendar(account_id, calendar_id)
    with gateway(account_id) as (api, _):
        calendar = access(api, chosen)
        raw = api.call('events', 'list', calendarId=calendar['id'], timeMin=start.isoformat(), timeMax=end.isoformat(),
                       singleEvents=True, orderBy='startTime', showDeleted=False, maxResults=page_size,
                       pageToken=page_token, fields=f'items({EVENT_FIELDS}),nextPageToken,timeZone')
        return {'events': [event_view(x, calendar['id'], calendar.get('defaultReminders', [])) for x in raw.get('items', []) if x.get('status') != 'cancelled'],
                'next_page_token': raw.get('nextPageToken'), 'timezone': raw.get('timeZone')}


def current_event(api, calendar_id, event_id):
    raw = api.call('events', 'get', calendarId=calendar_id, eventId=event_id, fields=EVENT_FIELDS)
    if raw.get('status') == 'cancelled':
        raise CalendarFailure(410, 'calendar_resource_gone', 'This event has been deleted or cancelled.')
    return raw


def get_event(account_id, event_id, calendar_id=None):
    chosen = resolve_calendar(account_id, calendar_id)
    with gateway(account_id) as (api, _):
        calendar = access(api, chosen)
        event = event_view(current_event(api, calendar['id'], event_id), calendar['id'], calendar.get('defaultReminders', []))
        # Reuse the calendar metadata already fetched for access validation.
        event['calendar_name'] = calendar.get('summaryOverride') or calendar.get('summary') or calendar['id']
        return event


def editable(raw):
    if raw.get('locked') or not raw.get('organizer', {}).get('self'):
        raise CalendarFailure(403, 'event_not_owned', 'Only unlocked events organized on this calendar can be changed here.')
    if raw.get('recurrence') or raw.get('eventType', 'default') != 'default':
        raise CalendarFailure(409, 'unsupported_event_type', 'Recurring series and special event types require an explicit future editing workflow. Individual ordinary occurrences can be edited.')


def as_time(raw, calendar_timezone):
    if raw.get('date'):
        return EventTime(date=raw['date'])
    value = datetime.fromisoformat(raw['dateTime'].replace('Z', '+00:00'))
    name = raw.get('timeZone') or calendar_timezone
    if name:
        from zoneinfo import ZoneInfo
        value = value.astimezone(ZoneInfo(name))
    return EventTime(date_time=value, timezone=name)


def update_body(raw, changes, calendar_timezone):
    # Validate the merged resource: omitted PATCH fields survive, explicit null clears text.
    data = {'title': raw.get('summary') or '(Untitled event)', 'description': raw.get('description'),
            'location': raw.get('location'), 'start': as_time(raw['start'], calendar_timezone),
            'end': as_time(raw['end'], calendar_timezone)}
    patch = changes.model_dump(exclude_unset=True)
    data.update(patch)
    try:
        valid = EventCreate.model_validate(data)
    except ValidationError:
        raise CalendarFailure(422, 'invalid_event_range', 'The resulting start/end range is invalid. Supply both endpoints when changing between all-day and timed.') from None
    body = {}
    names = {'title': 'summary', 'description': 'description', 'location': 'location'}
    for key in patch:
        if key in ('start', 'end'):
            body[key] = getattr(valid, key).google()
            if 'date' in body[key] and raw[key].get('dateTime'):
                body[key].update(dateTime=None, timeZone=None)
            elif 'dateTime' in body[key] and raw[key].get('date'):
                body[key]['date'] = None
        else:
            body[names[key]] = getattr(valid, key) or ''
    return body


def write(account_id, operation, key, data=None, event_id=None, etag=None, calendar_id=None):
    """Durable idempotency intent + external call + durable result (not a distributed transaction)."""
    if operation not in {'create', 'update', 'delete'}:
        raise CalendarFailure(422, 'invalid_operation', 'Unsupported Calendar operation.')
    if operation != 'create' and (not etag or etag == '*' or not event_id):
        raise CalendarFailure(428, 'event_version_required', 'Supply the exact event ETag in If-Match.')
    if not key or not 8 <= len(key) <= 128:
        raise CalendarFailure(422, 'request_key_required', 'Supply an Idempotency-Key of 8 to 128 characters.')
    # Validate even direct service callers; future tools must use the same rules as HTTP.
    payload = (EventCreate if operation == 'create' else EventUpdate).model_validate(data) if operation != 'delete' else None
    requested = resolve_calendar(account_id, calendar_id)
    with gateway(account_id) as (api, generation):
        calendar = access(api, requested, write=True)
        cid = calendar['id']
        fingerprint = sha256(json.dumps({'operation': operation, 'calendar': cid, 'generation': generation,
            'event_id': event_id, 'etag': etag, 'data': payload.model_dump(mode='json', exclude_unset=True) if payload else None},
            sort_keys=True).encode()).hexdigest()
        try:
            attempt, previous, recovering = repository.claim(account_id, key, fingerprint)
        except ValueError as error:
            if str(error) == 'key_conflict':
                raise CalendarFailure(409, 'idempotency_conflict', 'This request key was already used with different arguments or a different connection.') from None
            raise CalendarFailure(409, 'operation_in_progress', 'This request is still processing. Retry later with the same key.', True, '2') from None
        if previous is not None:
            return previous
        marker = sha256((account_id + ':' + key + ':' + fingerprint).encode()).hexdigest()
        mutation_sent = False
        def begin_mutation():
            from backend.services.calendar_context import before_write
            before_write(account_id,cid,event_id)
            if repository.account(account_id)['generation'] != generation:
                raise CalendarFailure(409, 'connection_changed', 'The Google connection changed. Retrieve the calendar again.')
            if not repository.mark_sent(account_id, key, attempt):
                raise CalendarFailure(409, 'operation_in_progress', 'This attempt expired. Retry with the same request key.', True, '2')
        try:
            if operation == 'create':
                body = payload.google()
                # Hex characters meet Google's base32hex event-ID restrictions.
                body['id'] = 'de' + sha256((account_id + ':' + generation + ':' + cid + ':' + key).encode()).hexdigest()
                body['extendedProperties'] = {'private': {'dehazeOperation': marker}}
                # Avoid inheriting calendar notification defaults without user intent.
                body['reminders'] = {'useDefault': False}
                try:
                    begin_mutation()
                    mutation_sent = True
                    raw = api.call('events', 'insert', calendarId=cid, body=body, sendUpdates='none', fields=EVENT_FIELDS)
                except CalendarFailure as error:
                    if error.code != 'google_conflict':
                        raise
                    raw = current_event(api, cid, body['id'])
                    if raw.get('extendedProperties', {}).get('private', {}).get('dehazeOperation') != marker:
                        raise CalendarFailure(409, 'event_id_conflict', 'An unrelated event has this ID; no changes were made.') from None
                result = event_view(raw, cid, calendar.get('defaultReminders', []))
            else:
                try:
                    raw = current_event(api, cid, event_id)
                except CalendarFailure as error:
                    if operation == 'delete' and recovering and error.status in (404, 410):
                        result = {'deleted': True, 'calendar_id': cid, 'event_id': event_id}
                        repository.finish(account_id, key, attempt, result)
                        from backend.services.calendar_context import changed as calendar_changed
                        calendar_changed(account_id, cid, event_id)
                        return result
                    raise
                if operation == 'update' and recovering and raw.get('extendedProperties', {}).get('private', {}).get('dehazeOperation') == marker:
                    result = event_view(raw, cid, calendar.get('defaultReminders', []))
                else:
                    editable(raw)
                    if raw['etag'] != etag:
                        raise CalendarFailure(409, 'stale_event', 'This event changed. Retrieve it again before editing or deleting.')
                    if operation == 'update':
                        body = update_body(raw, payload, calendar.get('timeZone'))
                        private = dict(raw.get('extendedProperties', {}).get('private', {}))
                        private['dehazeOperation'] = marker
                        body['extendedProperties'] = {'private': private}
                        begin_mutation()
                        mutation_sent = True
                        result = event_view(api.call('events', 'patch', etag=etag, calendarId=cid, eventId=event_id,
                                                    body=body, sendUpdates='none', fields=EVENT_FIELDS), cid, calendar.get('defaultReminders', []))
                    else:
                        begin_mutation()
                        mutation_sent = True
                        api.call('events', 'delete', etag=etag, calendarId=cid, eventId=event_id, sendUpdates='none')
                        result = {'deleted': True, 'calendar_id': cid, 'event_id': event_id}
            repository.finish(account_id, key, attempt, result)
            from backend.services.calendar_context import changed as calendar_changed
            calendar_changed(account_id, cid, result.get('id') or result.get('event_id') or event_id)
            return result
        except Exception as error:
            # A timeout may follow a committed Google write. Keep its key/fingerprint for recovery.
            uncertain = recovering or (mutation_sent and (not isinstance(error, CalendarFailure) or error.retryable))
            repository.finish(account_id, key, attempt, uncertain=uncertain)
            raise
