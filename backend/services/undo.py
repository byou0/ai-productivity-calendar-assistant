"""Persisted, revision-checked workspace reversals. Never reconstruct state with a model."""

from contextlib import closing
import json
from uuid import uuid4

from backend.database import get_connection
from backend.repositories.conversations import ChatConflict, ChatNotFound, now, require_conversation
from backend.services import routine_actions


OPERATIONS = {'create_item', 'update_item', 'delete_item', 'create_reminder', 'update_reminder', 'delete_reminder'}
OPERATIONS |= routine_actions.OPERATIONS


def calendar_compensation(row):
    """Only reverse fully represented ordinary event fields; never recreate deleted Google events."""
    from backend.calendar_schemas import EventUpdate
    args = json.loads(row['arguments'])
    saved = json.loads(row['result'] or '{}')
    after = saved.get('after') or {}
    if not args.get('_calendar_account') or not args.get('_calendar_generation') or not all(after.get(key) for key in ('id', 'calendar_id', 'etag')):
        return None
    if row['operation'] == 'create_calendar_event':
        return {'operation': 'delete', 'data': None}
    before = saved.get('before')
    if row['operation'] != 'update_calendar_event' or not before or not before.get('etag') or before.get('id') != after['id'] or before.get('calendar_id') != after['calendar_id']:
        return None
    restored = {}
    for change in args.get('changes', []):
        field = change['field']
        if field not in before:
            return None
        value = before[field]
        if field in ('start', 'end'):
            value = {'date': value['date']} if value.get('date') else {'date_time': value.get('dateTime'), 'timezone': value.get('timeZone')}
        restored[field] = value
    try:
        return {'operation': 'update', 'data': EventUpdate.model_validate(restored).model_dump(mode='json', exclude_unset=True)}
    except ValueError:
        return None


def _calendar_undo(conversation_id, request_id, action_id):
    """Compensating write with one durable external operation key, never a SQL-held HTTP call."""
    from backend.ai import calendar_tools
    from backend.services.calendar_errors import CalendarFailure
    calendar_tools.check_access()
    target = 'action:' + action_id
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        require_conversation(connection, conversation_id)
        previous = connection.execute('SELECT * FROM agent_undo_requests WHERE conversation_id=? AND request_id=?', (conversation_id, request_id)).fetchone()
        if previous and previous['target'] != target:
            raise ChatConflict('undo_key_conflict', 'This Undo request ID belongs to another action.')
        if previous and json.loads(previous['result'])['status'] == 'undone':
            return json.loads(previous['result'])
        row = connection.execute('''SELECT a.* FROM agent_actions a JOIN chat_turns t ON t.id=a.turn_id
            WHERE a.id=? AND t.conversation_id=?''', (action_id, conversation_id)).fetchone()
        if not row:
            raise ChatNotFound('Action not found.')
        if row['status'] != 'succeeded':
            raise ChatConflict('undo_unavailable', 'Only successful Calendar actions support Undo.')
        compensation = calendar_compensation(row)
        if compensation is None:
            raise ChatConflict('undo_unavailable', 'This Calendar action has insufficient metadata for safe Undo. Use Edit event for an explicit correction.')
        result = {'status': 'undone', 'action_ids': [action_id], 'calendar_changed': True, 'message': 'Calendar action reversed.'}
        if row['undo_at']:
            connection.execute('INSERT OR REPLACE INTO agent_undo_requests VALUES (?,?,?,?,?)', (conversation_id, request_id, target, json.dumps(result), now()))
            return result
        if connection.execute("SELECT 1 FROM chat_turns WHERE conversation_id=? AND status='processing'", (conversation_id,)).fetchone():
            raise ChatConflict('conversation_busy', 'Wait for the current reply before Undo.')
        args = json.loads(row['arguments'])
        from backend.services.notification_actions import check_undo
        check_undo(connection, row)
        after = json.loads(row['result']).get('after') or {}
        if not all(after.get(key) for key in ('id', 'calendar_id', 'etag')):
            raise ChatConflict('undo_unavailable', 'This older action has insufficient event metadata for safe Undo.')
        account = connection.execute('SELECT generation FROM calendar_accounts WHERE id=?', (args['_calendar_account'],)).fetchone()
        if args['_calendar_account'] != calendar_tools.account_id() or not account or account['generation'] != args['_calendar_generation']:
            raise ChatConflict('connection_changed', 'The Google connection changed. Use Calendar to review this event instead.')
        connection.execute('INSERT OR IGNORE INTO agent_undo_requests VALUES (?,?,?,?,?)',
                           (conversation_id, request_id, target, json.dumps({'status': 'pending'}), now()))
        connection.execute('UPDATE agent_actions SET undo_started_at=? WHERE id=?', (now(), action_id))
    try:
        # write() retrieves current Google state, checks ownership and the saved ETag,
        # and uses If-Match. Its ledger also recovers a committed delete after timeout.
        restored = calendar_tools.calendar_service.write(args['_calendar_account'], compensation['operation'], 'undo-' + action_id,
            data=compensation['data'], event_id=after['id'], etag=row['undo_expected_revision'] or after['etag'], calendar_id=after['calendar_id'])
    except Exception as error:
        if isinstance(error, CalendarFailure) and not error.retryable:
            with closing(get_connection()) as connection, connection:
                connection.execute('UPDATE agent_actions SET undo_started_at=NULL WHERE id=?', (action_id,))
            raise
        raise CalendarFailure(503, 'undo_incomplete', 'Calendar Undo is unfinished. Retry Undo to recover the same operation safely.', True) from None
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        before = json.loads(row['result']).get('before')
        if compensation['operation'] == 'update' and restored.get('etag'):
            for candidate in connection.execute("SELECT * FROM agent_actions WHERE status='succeeded' AND undo_at IS NULL AND id<>? AND operation IN ('create_calendar_event','update_calendar_event')", (action_id,)):
                prior_args = json.loads(candidate['arguments'])
                prior = json.loads(candidate['result'] or '{}').get('after') or {}
                if (prior.get('id'), prior.get('calendar_id'), prior_args.get('_calendar_account'), prior_args.get('_calendar_generation'), candidate['undo_expected_revision'] or prior.get('etag')) == (
                        after['id'], after['calendar_id'], args['_calendar_account'], args['_calendar_generation'], before['etag']):
                    connection.execute('UPDATE agent_actions SET undo_expected_revision=? WHERE id=?', (restored['etag'], candidate['id']))
        connection.execute('UPDATE agent_actions SET undo_at=?,undo_started_at=NULL WHERE id=?', (now(), action_id))
        from backend.services.notifications import cancel_action_rules
        cancel_action_rules(connection, action_id)
        connection.execute('UPDATE agent_undo_requests SET result=? WHERE conversation_id=? AND request_id=?', (json.dumps(result), conversation_id, request_id))
    return result


def _restore(connection, kind, snapshot, insert=False):
    table = {'item': 'items', 'reminder': 'reminders'}[kind]
    columns = {row['name'] for row in connection.execute(f'PRAGMA table_info({table})')}
    fields = {key: value for key, value in snapshot.items() if key in columns}
    if kind == 'item':
        fields['section'] = snapshot.get('stored_section') or snapshot['section']
        if snapshot.get('stored_due') is not None:
            fields.update(snapshot['stored_due'])
    fields['revision'] = uuid4().hex
    fields['updated_at'] = now()
    if insert:
        names = list(fields)
        connection.execute(f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join('?' for _ in names)})", tuple(fields.values()))
    else:
        identifier = fields.pop('id')
        connection.execute(f"UPDATE {table} SET {','.join(key + '=?' for key in fields)} WHERE id=?", (*fields.values(), identifier))
    return fields['revision']


def _record(connection, kind, identifier):
    table = {'item': 'items', 'reminder': 'reminders'}[kind]
    row = connection.execute(f'SELECT * FROM {table} WHERE id=?', (identifier,)).fetchone()
    return dict(row) if row else None


def _rebase_predecessors(connection, kind, identifier, old_revision, revision, exclude):
    # A restored snapshot gets a fresh revision. Only an uninterrupted predecessor
    # may follow that new revision; original audit snapshots remain immutable.
    for candidate in connection.execute("SELECT * FROM agent_actions WHERE status='succeeded' AND undo_at IS NULL AND id<>?", (exclude,)):
        if candidate['operation'] not in OPERATIONS or candidate['operation'].endswith('reminder') != (kind == 'reminder'):
            continue
        previous = json.loads(candidate['result'] or '{}').get('after')
        if previous and previous['id'] == identifier and (candidate['undo_expected_revision'] or previous['revision']) == old_revision:
            connection.execute('UPDATE agent_actions SET undo_expected_revision=? WHERE id=?', (revision, candidate['id']))


def _reverse(connection, row, changed):
    from backend.services.notification_actions import undo as undo_reminder
    undo_reminder(connection, row)
    if row['operation'] in routine_actions.OPERATIONS:
        routine_actions.reverse(connection, row)
        result = json.loads(row['result'])
        changed.pop((routine_actions.kind(row['operation']), result['resource_id']), None)
        return
    result = json.loads(row['result'])
    kind = 'reminder' if row['operation'].endswith('reminder') else 'item'
    identifier = result['resource_id']
    before, after = result.get('before'), result.get('after')
    current = _record(connection, kind, identifier)
    key = (kind, identifier)
    if after is not None:
        chain = changed.get(key)
        if chain and chain[1] != (row['undo_expected_revision'] or after['revision']):
            raise ChatConflict('undo_conflict', 'These actions do not form an uninterrupted revision chain.')
        expected = chain[0] if chain else row['undo_expected_revision'] or after['revision']
        if not current or current['revision'] != expected:
            raise ChatConflict('undo_conflict', 'This record changed after the action. Undo would overwrite later work; no selected actions were reversed.')
    elif current is not None:
        raise ChatConflict('undo_conflict', 'The deleted record ID has been reused. No selected actions were reversed.')
    if kind == 'reminder' and before:
        parent = _record(connection, 'item', before['item_id'])
        chain = changed.get(('item', before['item_id']))
        expected_parent = chain[0] if chain else result.get('parent_revision')
        if chain and result.get('parent_revision') and chain[1] != result['parent_revision']:
            raise ChatConflict('undo_conflict', 'The reminder parent has an unrelated revision.')
        if not parent or (expected_parent and parent['revision'] != expected_parent):
            raise ChatConflict('undo_conflict', 'The reminder parent changed or no longer exists.')
    if before is None:
        if kind == 'item' and connection.execute('SELECT 1 FROM recurrence_marks WHERE item_id=? AND deleted_at IS NULL LIMIT 1', (identifier,)).fetchone():
            raise ChatConflict('undo_conflict', 'Undo occurrence marks first. Task creation Undo cannot discard recurrence history.')
        if kind == 'item' and connection.execute('SELECT 1 FROM reminders WHERE item_id=?', (identifier,)).fetchone():
            raise ChatConflict('undo_dependencies', 'Undo the attached reminder actions first, or use Undo workspace actions for the whole request.')
        connection.execute(f"DELETE FROM {'items' if kind == 'item' else 'reminders'} WHERE id=?", (identifier,))
        changed.pop(key, None)
    else:
        if after is None and kind == 'item':
            for child in result.get('affected_reminders_before', []):
                if _record(connection, 'reminder', child['id']):
                    raise ChatConflict('undo_conflict', 'An attached reminder ID has been reused.')
        revision = _restore(connection, kind, before, insert=after is None)
        changed[key] = (revision, before['revision'])
        if after is None and kind == 'item':
            for child in result.get('affected_reminders_before', []):
                child_revision = _restore(connection, 'reminder', child, insert=True)
                changed[('reminder', child['id'])] = (child_revision, child['revision'])
                _rebase_predecessors(connection, 'reminder', child['id'], child['revision'], child_revision, row['id'])
        _rebase_predecessors(connection, kind, identifier, before['revision'], revision, row['id'])
    connection.execute('UPDATE agent_actions SET undo_at=? WHERE id=?', (now(), row['id']))


def undo(conversation_id, request_id, action_id=None, turn_id=None):
    if action_id:
        with closing(get_connection()) as connection:
            row = connection.execute('''SELECT a.operation FROM agent_actions a JOIN chat_turns t ON t.id=a.turn_id
                WHERE a.id=? AND t.conversation_id=?''', (action_id, conversation_id)).fetchone()
        if row and row['operation'] in ('create_calendar_event', 'update_calendar_event'):
            return _calendar_undo(conversation_id, request_id, action_id)
    target = 'action:' + action_id if action_id else 'turn:' + turn_id
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        require_conversation(connection, conversation_id)
        previous = connection.execute('SELECT * FROM agent_undo_requests WHERE conversation_id=? AND request_id=?', (conversation_id, request_id)).fetchone()
        if previous:
            if previous['target'] != target:
                raise ChatConflict('undo_key_conflict', 'This Undo request ID belongs to another action.')
            return json.loads(previous['result'])
        if connection.execute("SELECT 1 FROM chat_turns WHERE conversation_id=? AND status='processing'", (conversation_id,)).fetchone():
            raise ChatConflict('conversation_busy', 'Wait for the current reply before Undo.')
        rows = [dict(row) for row in connection.execute('''SELECT a.* FROM agent_actions a JOIN chat_turns t ON t.id=a.turn_id
            WHERE t.conversation_id=? AND ''' + ('a.id=?' if action_id else 'a.turn_id=?') + ' ORDER BY a.sequence DESC',
            (conversation_id, action_id or turn_id))]
        if not rows:
            raise ChatNotFound('No actions found for this request.')
        if action_id and rows[0]['operation'] not in OPERATIONS:
            raise ChatConflict('undo_unavailable', 'Deleted Google events cannot be restored safely through Undo.')
        changed, reversed_ids = {}, []
        for row in rows:
            if row['operation'] not in OPERATIONS or row['status'] != 'succeeded' or row['undo_at']:
                continue
            # A newer reversal may have rebased this predecessor in this transaction.
            row['undo_expected_revision'] = connection.execute('SELECT undo_expected_revision FROM agent_actions WHERE id=?', (row['id'],)).fetchone()[0]
            _reverse(connection, row, changed)
            reversed_ids.append(row['id'])
        result = {'status': 'undone', 'action_ids': reversed_ids, 'calendar_changed': False,
                  'message': 'Workspace actions reversed.' if reversed_ids else 'These workspace actions were already reversed.'}
        connection.execute('INSERT INTO agent_undo_requests VALUES (?,?,?,?,?)', (conversation_id, request_id, target, json.dumps(result), now()))
        return result
