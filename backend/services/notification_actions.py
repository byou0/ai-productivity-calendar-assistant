"""Reminder choices extend the existing fixed confirmation, never model UI code."""
import json
from backend.notification_schemas import RuleCreate
from backend.repositories import notifications as store
from backend.services import notifications
from backend.services.records import RecordConflict


def offer(row, zone):
    args = json.loads(row['arguments'])
    if args.get('_has_attached_reminder'):
        return None
    operation = row['operation']
    eligible = operation == 'create_item' and args['item'].get('section') != 'cleared' and bool(args['item'].get('due_date') or args['item'].get('due_at') or args['item'].get('recurrence_schedule'))
    eligible = eligible or operation == 'create_routine' and bool(args['routine'].get('schedule'))
    eligible = eligible or operation == 'create_calendar_event'
    if not eligible:
        return None
    zone = (args.get('routine', {}).get('schedule') or args.get('item', {}).get('recurrence_schedule') or {}).get('timezone') or args.get('event', {}).get('start', {}).get('timezone') or zone
    from backend.preferences import current
    pref=current.get() or {}
    return {'action_id': row['id'], 'enabled': False, 'offset_minutes': pref.get('reminder_offset_minutes',0), 'date_hour': pref.get('reminder_date_hour',9), 'timezone': zone,
            'note': 'Optional app reminder. Date-only schedules use the shown hour. Google alerts are not duplicated.'}


def apply_choices(conn, rows, choices, zone):
    by_id = {row['id']: row for row in rows}
    seen = set()
    prepared = []
    for choice in choices:
        identifier = str(choice.action_id)
        if identifier in seen or identifier not in by_id or not offer(by_id[identifier], zone):
            raise RecordConflict('This reminder is not part of the fixed confirmation.')
        seen.add(identifier)
        values = json.loads(by_id[identifier]['arguments'])
        values['_notification_choice'] = choice.model_dump(mode='json', exclude={'action_id'})
        prepared.append((identifier, json.dumps(values)))
    for identifier, values in prepared:
        by_id[identifier]['arguments'] = values
        conn.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (values, identifier))


def attach(conn, row, args, result):
    choice = args.get('_notification_choice')
    if not choice or not choice['enabled']:
        return
    after = result.get('after')
    if not after:
        return
    kind = {'create_item': 'item', 'create_routine': 'routine', 'create_calendar_event': 'calendar_event'}.get(row['operation'])
    if not kind:
        raise RecordConflict('This operation cannot create a suggested reminder.')
    if kind == 'calendar_event':
        account = conn.execute('SELECT generation FROM calendar_accounts WHERE id=?', (store.account_id(),)).fetchone()
        if not account or account['generation'] != args.get('_calendar_generation'):
            raise RecordConflict('The Google connection changed before its reminder could be saved.')
    data = RuleCreate.model_validate({**choice, 'source_kind': kind, 'source_id': str(result['resource_id']),
        'calendar_id': after.get('calendar_id') if kind == 'calendar_event' else None,
        'expected_revision': after['etag'] if kind == 'calendar_event' else after['revision'], 'request_id': row['id']})
    result['notification_rule'] = notifications.create_rule(data, conn, row['id'], event=after if kind == 'calendar_event' else None)


def check_undo(conn, row):
    result = json.loads(row['result'] or '{}')
    kind = {'create_item': 'item', 'create_routine': 'routine', 'create_calendar_event': 'calendar_event'}.get(row['operation'])
    if kind and result.get('after'):
        after = result['after']
        birth = after.get('created_at') or result.get('recurrence_after', {}).get('parent', {}).get('created_at')
        dependent = conn.execute('''SELECT 1 FROM notification_rules WHERE account_id=? AND source_kind=?
            AND source_id=? AND calendar_id=? AND source_created_at IS ? AND enabled=1
            AND (action_id IS NULL OR action_id<>?) LIMIT 1''',
            (store.account_id(), kind, str(result['resource_id']), after.get('calendar_id', '') if kind == 'calendar_event' else '', birth, row['id'])).fetchone()
        if dependent:
            from backend.repositories.conversations import ChatConflict
            raise ChatConflict('undo_dependencies', 'A reminder was added after this action. Disable that reminder before undoing source creation.')
    saved = result.get('notification_rule')
    if not saved:
        return
    current = conn.execute('SELECT revision FROM notification_rules WHERE id=? AND account_id=?', (saved['id'], store.account_id())).fetchone()
    if current and current['revision'] != saved['revision']:
        from backend.repositories.conversations import ChatConflict
        raise ChatConflict('undo_conflict', 'The attached reminder was edited after this action. Review it before Undo.')


def undo(conn, row):
    check_undo(conn, row)
    notifications.cancel_action_rules(conn, row['id'])
