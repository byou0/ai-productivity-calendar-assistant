"""Bounded availability checks and fixed conflict consent for agent scheduling."""
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
import json
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.database import get_connection
from backend.services import calendar as service
from backend.services.calendar_errors import CalendarFailure


def instant(endpoint, zone):
    if endpoint.get('date'):
        return datetime.combine(datetime.fromisoformat(endpoint['date']).date(), time.min, ZoneInfo(zone)).astimezone(timezone.utc)
    value = endpoint.get('date_time') or endpoint.get('dateTime')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.utcoffset() is None:
        raise ValueError('Missing timezone')
    return parsed.astimezone(timezone.utc)


def find(args, operation, user_zone):
    if operation == 'delete_calendar_event':
        return []
    if operation == 'update_calendar_event':
        changes = {change['field']: change['value'] for change in args['changes']}
        if not {'start', 'end'}.intersection(changes):
            return []
        proposed = {**args['_before'], **changes}
    else:
        proposed = args['event']
    start, end = instant(proposed['start'], user_zone), instant(proposed['end'], user_zone)
    all_day = bool(proposed['start'].get('date'))
    # All-day dates belong to the calendar's timezone. Fetch a bounded margin until
    # Google's calendar timezone is known, then compare exact local midnights.
    lower, upper = (start - timedelta(days=1), end + timedelta(days=1)) if all_day else (start, end)
    events, token, seen_tokens, zone = {}, None, set(), user_zone
    for _ in range(5):
        page = service.list_events(args['_calendar_account'], lower, upper, args['calendar_id'], 100, token)
        zone = page.get('timezone') or zone
        for event in page['events']:
            events[event['id']] = event
        token = page.get('next_page_token')
        if not token:
            break
        if token in seen_tokens:
            raise CalendarFailure(409, 'availability_incomplete', 'Calendar availability pagination did not complete. Review this time in Calendar before scheduling.')
        seen_tokens.add(token)
    else:
        raise CalendarFailure(409, 'availability_incomplete', 'Too many events to check availability safely. Review this time in Calendar.')
    start, end = instant(proposed['start'], zone), instant(proposed['end'], zone)
    conflicts = []
    for event in events.values():
        if event['id'] == args.get('event_id') or event.get('status') == 'cancelled' or event.get('transparency') == 'transparent' or event.get('self_response_status') == 'declined':
            continue
        if instant(event['start'], zone) < end and instant(event['end'], zone) > start:
            conflicts.append({'id': event['id'], 'etag': event['etag'], 'title': event.get('title', '(Untitled event)')[:160]})
    if len(conflicts) > 25:
        raise CalendarFailure(409, 'availability_incomplete', 'Too many conflicting events. Review this time in Calendar before scheduling.')
    return conflicts


def gate(turn, row, args, lease):
    """Recheck before every unsent operation, including resumed confirmations."""
    from backend.repositories.conversations import now
    from backend.services.actions import current_turn, preview
    # Recover a possibly committed write with its existing ledger, not a new
    # availability query that might mistake that very event for a new conflict.
    with closing(get_connection()) as connection:
        prior = connection.execute('SELECT status FROM calendar_operations WHERE account_id=? AND request_key=?',
            (args['_calendar_account'], 'agent-' + row['id'])).fetchone()
    if prior and prior['status'] in ('uncertain', 'succeeded'):
        return True
    conflicts = find(args, row['operation'], turn['timezone'])
    signatures = {entry['id']: entry['etag'] for entry in conflicts}
    approved = args.get('_approved_conflicts', {})
    if not any(approved.get(identifier) != version for identifier, version in signatures.items()):
        return True
    titles = '; '.join(entry['title'] for entry in conflicts[:3])
    question = f"This overlaps {len(conflicts)} event(s) on the selected calendar: {titles}. Schedule anyway or choose another time?"[:600]
    from backend.services import approval
    payload = {'calendar_conflict': True, 'action_ids': [row['id']], 'proposal_fingerprints':approval.bindings([row]), 'conflict_signatures': signatures,
        'conflicts': conflicts, 'known_intent': 'Resolve overlap for the saved proposed event.', 'missing_fields': [],
        'preview': [preview(row, turn['timezone'])], 'controls': [
            {'id': str(uuid4()), 'kind': kind, 'label': label} for kind, label in
            [('confirm', 'Schedule anyway'), ('answer', 'Choose another time'), ('cancel', 'Cancel')]]}
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE'); current_turn(connection, turn)
        changed = connection.execute("UPDATE agent_actions SET status='pending_confirmation',external_lease_until=NULL WHERE id=? AND status='executing' AND external_lease_until=?", (row['id'], lease)).rowcount
        if changed:
            connection.execute('''INSERT INTO agent_interactions(id,conversation_id,turn_id,kind,status,question,payload,created_at,expires_at)
                VALUES(?,?,?,'confirmation','pending',?,?,?,?)''', (str(uuid4()), turn['conversation_id'], row['turn_id'], question,
                json.dumps(payload), now(), (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()))
    return False
