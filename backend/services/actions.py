"""Durable whole-turn plans, revision-checked writes, and fixed-target interactions."""

import json
import os
from contextlib import closing, nullcontext
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from pydantic import ValidationError
from backend.database import get_connection
from backend.ai import write_tools
from backend.ai import calendar_tools
from backend.services import approval
from backend.services.calendar_errors import CalendarFailure
from backend.schemas import ItemUpdate, ReminderUpdate
from backend.services import records
from backend.services import routine_actions
from backend.repositories.conversations import now, ChatConflict, expire_interactions


def error(code, message):
    return {'ok': False, 'error': {'code': code, 'message': message}}


def has_planned(turn):
    with closing(get_connection()) as connection:
        return connection.execute("SELECT 1 FROM agent_actions WHERE turn_id=? AND attempt=? AND status='planned' LIMIT 1", (turn['id'], turn['attempt'])).fetchone() is not None


def source_capture_id(turn):
    with closing(get_connection()) as connection:
        row = connection.execute('SELECT source_capture_id FROM chat_turns WHERE id=?', (turn['id'],)).fetchone()
        return row['source_capture_id'] if row else None


def current_turn(connection, turn):
    from backend.repositories.conversations import require_conversation
    require_conversation(connection, turn["conversation_id"], allow_processing=True)
    row = connection.execute("SELECT * FROM chat_turns WHERE id=? AND attempt=? AND status='processing' AND lease_expires_at>=?",
                             (turn['id'], turn['attempt'], now())).fetchone()
    if row is None:
        raise ChatConflict('stale_attempt', 'This reply attempt is no longer active.')
    return dict(row)


def target_kind(operation):
    if operation in routine_actions.OPERATIONS:
        return routine_actions.kind(operation)
    if operation.endswith('calendar_event'):
        return 'calendar_event'
    return 'reminder' if operation.endswith('reminder') else 'item'


def action_block(row, result=None):
    row = dict(row)
    result = result if result is not None else json.loads(row['result']) if row['result'] else {}
    args = json.loads(row['arguments'])
    assumptions = list(args.get('assumptions', []))
    title=args.get('_target_title') or args.get('item',{}).get('title') or args.get('routine',{}).get('title') or args.get('event',{}).get('title') or ('Item '+str(args['item_id']) if args.get('item_id') else row['operation'].replace('_',' '))
    controls = []
    from backend.services.undo import calendar_compensation
    if row['status'] == 'succeeded' and not row.get('undo_at'):
        after = result.get('after')
        if after and not row.get('undo_started_at'):
            controls.append({'id': row['id'] + ':edit', 'kind': 'edit',
                             'label': 'Edit event' if target_kind(row['operation']) == 'calendar_event' else 'Edit routine' if target_kind(row['operation']) == 'routine' else 'Edit item'})
        if target_kind(row['operation']) != 'calendar_event' or calendar_compensation(row):
            controls.append({'id': row['id'], 'kind': 'undo', 'label': 'Retry Undo' if row.get('undo_started_at') else 'Undo'})
    if args.get('section_origin') in ('inferred', 'default') and not any(entry['field'] == 'section' for entry in assumptions) and (row['operation'] == 'create_item' or any(change['field'] == 'section' for change in args.get('changes', []))):
        section = (result.get('after') or {}).get('section')
        if section:
            assumptions.append({'field': 'section', 'origin': args['section_origin'], 'show_to_user': False, 'explanation': 'Section selected from the request: ' + {'in_focus': 'In Focus', 'on_horizon': 'On the Horizon', 'inbox': 'Thought Inbox', 'cleared': 'Cleared'}[section] + '.'})
    fallback = 'Cancelled' if row['status'] == 'cancelled' else 'Failed' if row['status'] == 'failed' else 'Awaiting approval'
    summary = result.get('summary') or (fallback + ': ' + title)
    if row['status'] == 'failed' and title not in summary:
        summary += ': ' + title
    return {'type': 'action_result', 'action_id': row['id'], 'source_turn_id': row['turn_id'], 'operation': row['operation'],
            'outcome': 'skipped' if result.get('skipped') else 'uncertain' if result.get('uncertain') else None,
            'status': 'processing' if row['status'] in ('ready', 'executing') else row['status'], 'summary': summary,
            'resource_kind': target_kind(row['operation']), 'resource_id': result.get('resource_id'),
            'before': result.get('before'), 'after': result.get('after'),
            'assumptions': assumptions,
            'error': result.get('error'), 'undone': bool(row.get('undo_at')),
            **({'notification': {'rule_id': result['notification_rule']['id'], 'status': 'saved'}} if result.get('notification_rule') else {}),
            **({'notification': {'status': 'not_saved', 'message': result['notification_warning']}} if result.get('notification_warning') else {}),
            'controls': controls}


def interaction_block(row):
    payload = json.loads(row['payload'])
    return {'type': 'interaction', 'interaction_id': row['id'], 'kind': row['kind'],
            'status': row['status'], 'question': row['question'], 'controls': payload.get('controls', []),
            'known_intent': payload.get('known_intent'), 'missing_fields': payload.get('missing_fields', []),
            'invalid_items': payload.get('invalid_items', []),
            'preview': payload.get('preview', [])}


def action_rows(connection, turn_id):
    return [dict(row) for row in connection.execute('SELECT * FROM agent_actions WHERE turn_id=? ORDER BY sequence', (turn_id,))]


def context(turn):
    with closing(get_connection()) as connection:
        expire_interactions(connection, turn['conversation_id'])
        connection.commit()
        pending = [interaction_block(row) for row in connection.execute("SELECT * FROM agent_interactions WHERE conversation_id=? AND status='pending' ORDER BY created_at", (turn['conversation_id'],))]
        actions = [action_block(row) for row in action_rows(connection, turn['id']) if row['status'] != 'planned']
        resolved = []
        for row in connection.execute('SELECT * FROM agent_interactions WHERE resolved_by=?', (turn['user_message_id'],)):
            resolved.append({'interaction': interaction_block(row), 'details': json.loads(row['payload']),
                             'action_results': [action_block(action) for action in action_rows(connection, row['turn_id']) if action['status'] != 'planned']})
        locked = connection.execute('SELECT plan_locked FROM chat_turns WHERE id=?', (turn['id'],)).fetchone()['plan_locked']
        return {'plan_locked': bool(locked), 'pending_interactions': pending, 'recorded_actions_for_this_submission': actions,
                'resolved_interactions_for_current_reply': resolved,
                'retry_policy': 'Recorded successful actions must not be repeated; plan is locked after execution. Resolve pending interactions rather than recreating actions.'}


def stage(turn, operation, arguments, *, connection=None, prepared=None):
    model = write_tools.MODELS.get(operation) or calendar_tools.WRITES.get(operation)
    if model is None:
        return error('feature_unavailable', 'That operation is not available to the assistant. Permanent task deletion is manual-only.')
    try:
        parsed = model.model_validate_json(arguments)
    except ValidationError as failure:
        result = error('invalid_arguments', 'Correct the listed fields. No action was staged or executed.')
        result['invalid_fields'] = [{'path': list(issue['loc']), 'reason': issue['msg'], 'code': issue['type']} for issue in failure.errors(include_input=False, include_context=False)[:10]]
        return result
    except ValueError:
        return error('invalid_arguments', 'Use the documented write fields and valid schedules. No action executed.')
    if operation == 'request_clarification':
        return clarify(turn, parsed)
    if operation == 'resolve_interaction':
        return resolve(turn, parsed)
    try:
        payload = prepared if prepared is not None else calendar_tools.prepare(operation, parsed) if operation in calendar_tools.WRITES else parsed.model_dump(mode='json')
    except CalendarFailure as failure:
        return {'ok': False, 'error': {'code': failure.code, 'message': failure.message, 'retryable': failure.retryable}}
    except ValueError:
        return error('invalid_arguments', 'Use valid Calendar changes and schedules.')
    try:
        if operation == 'update_item':
            ItemUpdate.model_validate(write_tools.changes_dict(parsed.changes))
        elif operation == 'update_reminder':
            ReminderUpdate.model_validate(write_tools.changes_dict(parsed.changes))
    except (ValidationError, ValueError):
        return error('invalid_arguments', 'Use unique, supported field assignments with valid values. No action executed.')
    supplied = connection is not None
    with (nullcontext(connection) if supplied else closing(get_connection())) as connection, (nullcontext() if supplied else connection):
        if not supplied:
            connection.execute('BEGIN IMMEDIATE')
        state = current_turn(connection, turn)
        previous = connection.execute('SELECT * FROM agent_actions WHERE turn_id=? AND action_key=?', (turn['id'], parsed.action_key)).fetchone()
        if state['plan_locked']:
            if previous:
                return {'ok': True, 'recorded': action_block(dict(previous))}
            return error('plan_locked', 'This submission has already been finalized. Use its recorded results; a new user request is needed for additional changes.')
        if previous and previous['attempt'] == turn['attempt']:
            old = {key: value for key, value in json.loads(previous['arguments']).items() if not key.startswith('_')}
            if old != payload:
                return error('action_key_conflict', 'An action key identifies one immutable proposal.')
            return {'ok': True, 'status': 'planned', 'action_id': previous['id'], 'action_key': parsed.action_key}
        targets = {}
        if operation == 'create_reminder' and payload['item_id'] is not None:
            parent = records.snapshot(connection, 'item', payload['item_id'])
            if parent is None:
                return error('not_found', 'The reminder needs an existing parent item.')
            targets[f"item:{parent['id']}"] = parent['revision']
            payload['_target_title'] = f"Reminder for {parent['title']}"
        record_id = payload.get('routine_id') if target_kind(operation) == 'routine' else payload.get('item_id') if target_kind(operation) == 'item' else payload.get('reminder_id')
        if (operation.startswith(('update_', 'delete_')) or operation in routine_actions.OPERATIONS - {'create_routine'}) and operation not in calendar_tools.WRITES:
            kind = target_kind(operation)
            existing = routine_actions.snapshot(connection, kind, record_id) if kind == 'routine' else records.snapshot(connection, kind, record_id)
            if existing is None:
                return error('not_found', 'The target no longer exists. Retrieve it again or clarify the intended record.')
            if existing['revision'] != parsed.expected_revision:
                return error('stale_revision', 'The target changed. Retrieve current state before proposing a change.')
            payload['_before'] = existing
            payload['_target_title'] = existing.get('title') or f'{kind} {record_id}'
            if kind == 'reminder':
                parent = records.snapshot(connection, 'item', existing['item_id'])
                when = existing['remind_date'] or existing['remind_at'] or existing['remind_text'] or 'unresolved schedule'
                payload['_target_title'] = f"Reminder for {parent['title'] if parent else 'saved item'}: {when}"
            targets[f'{kind}:{record_id}'] = existing['revision']
            if operation == 'delete_item':
                payload['_cascade_before'] = [dict(reminder) for reminder in connection.execute('SELECT * FROM reminders WHERE item_id=? ORDER BY id', (record_id,))]
                for reminder in connection.execute('SELECT id, revision FROM reminders WHERE item_id=?', (record_id,)):
                    targets[f"reminder:{reminder['id']}"] = reminder['revision']
        payload['_targets'] = targets
        # Same semantic proposal under another key must not create duplicate records.
        canonical = {key: value for key, value in payload.items() if key != 'action_key'}
        for row in action_rows(connection, turn['id']):
            other = json.loads(row['arguments']); other.pop('action_key', None)
            if row['attempt'] == turn['attempt'] and row['operation'] == operation and other == canonical:
                return {'ok': True, 'status': 'planned', 'action_id': row['id'], 'action_key': row['action_key']}
        identifier = previous['id'] if previous else str(uuid4())
        connection.execute('''INSERT INTO agent_actions(id, turn_id, action_key, operation, arguments, attempt, status, created_at)
            VALUES(?,?,?,?,?,?,'planned',?) ON CONFLICT(turn_id,action_key) DO UPDATE SET
            operation=excluded.operation,arguments=excluded.arguments,attempt=excluded.attempt,status='planned',result=NULL''',
            (identifier, turn['id'], parsed.action_key, operation, json.dumps(payload), turn['attempt'], now()))
        return {'ok': True, 'status': 'planned', 'action_id': identifier, 'action_key': parsed.action_key,
                'message': 'Proposal only. Finish planning all requested operations; backend will validate and execute or request confirmation.'}


def preview(row, timezone_name='UTC'):
    args = json.loads(row['arguments'])
    title = args.get('item', {}).get('title') or args.get('routine', {}).get('title') or args.get('event', {}).get('title') or args.get('_target_title')
    target = args.get('routine_id') or args.get('item_id') or args.get('reminder_id') or args.get('event_id')
    from backend.services.notification_actions import offer
    reminder_offer = offer(row, timezone_name)
    return {'action_id': row['id'], 'operation': row['operation'], 'target_id': target,
            'creation_batch': bool(args.get('_creation_batch')),
            'possible_duplicates': args.get('_duplicate_titles', []),
            **({'reminder_offer': reminder_offer} if reminder_offer else {}),
            'title': title, 'arguments': {k: v for k, v in args.items() if not k.startswith('_') or k=='_before'}}


def threshold():
    try:
        return max(1, int(os.getenv('AI_CONFIRMATION_THRESHOLD', '5')))
    except ValueError:
        return 5


def finalize(turn):
    outcome = finalize_workspace(turn)
    calendar_tools.execute_pending(turn)
    return calendar_tools.refresh_results(outcome)


def finalize_workspace(turn):
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        state = current_turn(connection, turn)
        if state['plan_locked']:
            return {'actions': [action_block(row) for row in action_rows(connection, turn['id']) if row['status'] != 'planned']}
        rows = [row for row in action_rows(connection, turn['id']) if row['attempt'] == turn['attempt']]
        # Unfinished proposals from an interrupted earlier planning attempt never execute.
        connection.execute("DELETE FROM agent_actions WHERE turn_id=? AND attempt<>? AND status='planned'", (turn['id'], turn['attempt']))
        if not rows:
            return {'actions': []}
        unresolved = connection.execute("SELECT 1 FROM agent_interactions WHERE turn_id=? AND kind='clarification' AND status='pending' LIMIT 1", (turn['id'],)).fetchone()
        if unresolved and any(row['operation'] == 'create_routine' or (row['operation'] == 'create_item' and json.loads(row['arguments']).get('item', {}).get('recurrence_schedule')) for row in rows):
            # Incomplete recurrence must not silently become a saved passive habit.
            # Keep unexecuted proposals for audit, hidden from successful results.
            # The clarification's known intent resumes in a fresh answer turn.
            connection.execute('UPDATE chat_turns SET plan_locked=1 WHERE id=?', (turn['id'],))
            return {'actions': []}
        affected = set()
        for row in rows:
            args = json.loads(row['arguments'])
            affected.update(args['_targets'])
            if row['operation'] in calendar_tools.WRITES and args.get('event_id'):
                affected.add('calendar:' + args['calendar_id'] + ':' + args['event_id'])
            if row['operation'].startswith('create_'):
                affected.add('new:' + row['id'])
        text = connection.execute('SELECT text FROM chat_messages WHERE id=?',(turn['user_message_id'],)).fetchone()['text']
        risky = approval.preview_requested(text) or any(row['operation'] in calendar_tools.WRITES or row['operation'].startswith('delete_') or json.loads(row['arguments'])['scope'] != 'specific' for row in rows)
        risky = risky or len(affected) >= threshold()
        # Also treat a plan covering a whole retrieved collection as broad.
        for execution in connection.execute("SELECT name,arguments,result FROM chat_tool_executions WHERE turn_id=? AND name IN ('find_items','find_routines')", (turn['id'],)):
            prefix = 'routine:' if execution['name'] == 'find_routines' else 'item:'
            targeted = {int(key.split(':')[1]) for key in affected if key.startswith(prefix)}
            query = json.loads(execution['arguments']); data = json.loads(execution['result']).get('data', {})
            ids = {record['id'] for record in data.get('records', [])}
            if query.get('query') is None and not data.get('has_more') and len(ids) > 1 and ids.issubset(targeted):
                risky = True
        connection.execute('UPDATE chat_turns SET plan_locked=1 WHERE id=?', (turn['id'],))
        if risky:
            identifier = str(uuid4())
            payload = {'action_ids': [row['id'] for row in rows], 'proposal_fingerprints': approval.bindings(rows), 'preview': [preview(row, turn['timezone']) for row in rows],
                       'invalid_items': next((json.loads(row['arguments'])['_batch_invalid'] for row in rows if json.loads(row['arguments']).get('_batch_invalid')), []),
                       'known_intent': 'Execute the fixed, validated action preview.', 'missing_fields': [],
                       'controls': [{'id': str(uuid4()), 'kind': decision, 'label': label} for decision, label in [('confirm', 'Confirm'), ('cancel', 'Cancel')]]}
            connection.execute('''INSERT INTO agent_interactions(id,conversation_id,turn_id,kind,status,question,payload,created_at,expires_at)
                VALUES(?,?,?,'confirmation','pending',?,?,?,?)''',
                (identifier, turn['conversation_id'], turn['id'], f"Confirm these {len(rows)} actions?", json.dumps(payload), now(),
                 (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()))
            connection.execute("UPDATE agent_actions SET status='pending_confirmation' WHERE turn_id=?", (turn['id'],))
            return {'actions': [action_block(row) for row in action_rows(connection, turn['id'])],
                    'interaction': interaction_block(connection.execute('SELECT * FROM agent_interactions WHERE id=?', (identifier,)).fetchone())}
        return {'actions': execute_rows(connection, turn, rows)}


def validate_targets(connection, args, updated=None):
    if '_calendar_account' in args:
        row = connection.execute('SELECT generation FROM calendar_accounts WHERE id=?', (args['_calendar_account'],)).fetchone()
        if not row or row['generation'] != args['_calendar_generation']:
            raise records.RecordConflict('The Google connection changed. Request a fresh operation.')
    if '_cascade_before' in args:
        actual = {str(row['id']): row['revision'] for row in connection.execute('SELECT id,revision FROM reminders WHERE item_id=?', (args['item_id'],))}
        expected = {str(row['id']): row['revision'] for row in args['_cascade_before']}
        if actual != expected:
            raise records.RecordConflict('Attached reminders changed. Request a fresh deletion preview.')
    for key, revision in args.get('_targets', {}).items():
        kind, record_id = key.split(':')
        current = routine_actions.snapshot(connection, kind, int(record_id)) if kind == 'routine' else records.snapshot(connection, kind, int(record_id))
        allowed = (updated or {}).get(key, revision)
        if current is None or current['revision'] != allowed:
            raise records.RecordConflict('The preview is stale. Retrieve current records and request a new operation.')


def execute_rows(connection, source_turn, rows):
    atomic = bool(rows) and all(json.loads(row['arguments']).get('_creation_batch') for row in rows)
    if not atomic:
        return _execute_rows(connection, source_turn, rows)
    connection.execute('SAVEPOINT local_creation_batch')
    results = _execute_rows(connection, source_turn, rows)
    if any(result.get('status') == 'failed' for result in results):
        connection.execute('ROLLBACK TO local_creation_batch')
        results = []
        for row in rows:
            result = {'error': {'code': 'batch_rolled_back', 'message': 'A local batch operation failed. All local creations were rolled back; no Calendar writes were dispatched.'}, 'summary': 'Batch not applied'}
            connection.execute("UPDATE agent_actions SET status='failed',result=? WHERE id=?", (json.dumps(result), row['id']))
            results.append(action_block({**row, 'status': 'failed', 'result': json.dumps(result)}))
    connection.execute('RELEASE local_creation_batch')
    return results


def _execute_rows(connection, source_turn, rows):
    results, updated = [], {}
    for row in rows:
        args = json.loads(row['arguments'])
        operation = row['operation']
        before = after = None
        connection.execute('SAVEPOINT agent_action')
        try:
            if operation == 'delete_item':
                raise records.RecordConflict('Permanent task deletion is manual-only. Use the authorized task interface.')
            validate_targets(connection, args, updated)
            kind = target_kind(operation)
            if operation in routine_actions.OPERATIONS:
                effective = dict(args)
                for target, revision in updated.items():
                    if target in args['_targets']:
                        effective['expected_revision'] = revision
                result = routine_actions.execute(connection, operation, effective, row['id'])
                from backend.services.notification_actions import attach
                attach(connection, row, args, result)
                updated[f"{kind}:{result['resource_id']}"] = result['after']['revision']
                connection.execute("UPDATE agent_actions SET status='succeeded',result=? WHERE id=?", (json.dumps(result), row['id']))
                connection.execute('RELEASE agent_action')
                results.append(action_block({**row, 'status': 'succeeded', 'result': json.dumps(result)}))
                continue
            if operation in calendar_tools.WRITES:
                result = {'before': args.get('_before'), 'after': None, 'resource_id': args.get('event_id'),
                          'summary': 'Calendar action queued for validated execution'}
                connection.execute("UPDATE agent_actions SET status='ready',result=? WHERE id=?", (json.dumps(result), row['id']))
                connection.execute('RELEASE agent_action')
                results.append(action_block({**row, 'status': 'ready', 'result': json.dumps(result)}))
                continue
            record_id = args.get('item_id') if kind == 'item' else args.get('reminder_id')
            if operation == 'delete_item' and connection.execute('SELECT id FROM recurrence_rules WHERE item_id=? LIMIT 1', (record_id,)).fetchone():
                raise records.RecordConflict('Delete this recurring task from its item editor. AI deletion is unavailable until recurrence history can be restored by Undo.')
            if operation == 'create_item':
                data = args['item']
                turn_state = connection.execute('SELECT source_capture_id FROM chat_turns WHERE id=?', (source_turn['id'],)).fetchone()
                capture_id = turn_state['source_capture_id']
                if capture_id is None:
                    text = connection.execute('SELECT text FROM chat_messages WHERE id=?', (source_turn['user_message_id'],)).fetchone()['text']
                    capture_id = connection.execute('INSERT INTO captures(text,created_at) VALUES(?,?)', (text, now())).lastrowid
                    connection.execute('UPDATE chat_turns SET source_capture_id=? WHERE id=?', (capture_id, source_turn['id']))
            elif operation == 'create_reminder':
                data = dict(args['reminder'])
                parent = args['item_id']
                if parent is None:
                    dependency = connection.execute('SELECT * FROM agent_actions WHERE turn_id=? AND action_key=?', (source_turn['id'], args['item_action_key'])).fetchone()
                    if dependency is None or dependency['operation'] != 'create_item' or dependency['status'] != 'succeeded':
                        raise records.RecordConflict('The parent item action did not succeed; its reminder was not created.')
                    parent = json.loads(dependency['result'])['resource_id']
                data['item_id'] = parent
                capture_id = None
            elif operation.startswith('update_'):
                data = {change['field']: change['value'] for change in args['changes']}
                if operation == 'update_reminder' and {'remind_date', 'remind_at'}.intersection(data):
                    data.update(remind_window_start=None, remind_window_end=None)
                capture_id = None
            else:
                data, capture_id = {}, None
            before, after = records.mutate(connection, operation, data, record_id,
                                           section_origin=args.get('section_origin', 'explicit'), capture_id=capture_id,
                                           classification_reason=args.get('classification_reason', 'none'),
                                           timezone_name=source_turn['timezone'])
            if after:
                record_id = after['id']
                updated[f'{kind}:{record_id}'] = after['revision']
            title = (after or before or {}).get('title') or f'{kind} {record_id}'
            result = {'resource_id': record_id, 'before': before, 'after': after,
                      'summary': f"{operation.replace('_', ' ').capitalize()}: {title}"}
            if kind == 'reminder' and (after or before):
                parent = records.snapshot(connection, 'item', (after or before)['item_id'])
                result['parent_revision'] = parent['revision'] if parent else None
            if operation == 'delete_item':
                result['affected_reminder_revisions'] = {key: value for key, value in args['_targets'].items() if key.startswith('reminder:')}
                result['affected_reminders_before'] = args['_cascade_before']
            from backend.services.notification_actions import attach
            attach(connection, row, args, result)
            status = 'succeeded'
            connection.execute('RELEASE agent_action')
        except Exception as exc:
            connection.execute('ROLLBACK TO agent_action'); connection.execute('RELEASE agent_action')
            code = 'stale_revision' if isinstance(exc, records.RecordConflict) else 'validation_failed' if isinstance(exc, (ValidationError, ValueError)) else 'action_failed'
            message = str(exc) if isinstance(exc, records.RecordConflict) else 'The action could not be applied. No change from this action was saved.'
            result = {'summary': f"{operation.replace('_', ' ').capitalize()} failed", 'error': {'code': code, 'message': message}, 'before': None, 'after': None, 'resource_id': args.get('routine_id') or args.get('item_id') or args.get('reminder_id')}
            status = 'failed'
        connection.execute('UPDATE agent_actions SET status=?, result=? WHERE id=?', (status, json.dumps(result), row['id']))
        row = {**row, 'status': status, 'result': json.dumps(result)}
        results.append(action_block(row))
    return results


def clarify(turn, args):
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE'); current_turn(connection, turn)
        candidates = {}
        for kind, identifiers in [('item', args.candidate_item_ids), ('reminder', args.candidate_reminder_ids), ('routine', args.candidate_routine_ids)]:
            for identifier in identifiers:
                record = routine_actions.snapshot(connection, kind, identifier) if kind == 'routine' else records.snapshot(connection, kind, identifier)
                if record is None:
                    return error('not_found', 'A clarification candidate no longer exists.')
                candidates[f'{kind}:{identifier}'] = record['revision']
        existing = connection.execute("SELECT * FROM agent_interactions WHERE turn_id=? AND kind='clarification' AND status='pending' AND question=?", (turn['id'], args.question)).fetchone()
        if existing:
            return {'ok': True, 'interaction': interaction_block(existing)}
        payload = args.model_dump(mode='json')
        payload['candidate_revisions'] = candidates
        payload['timezone'] = turn['timezone']
        payload['controls'] = [{'id': str(uuid4()), 'kind': 'answer', 'label': label[:200]} for label in args.suggestions]
        identifier = str(uuid4())
        connection.execute('''INSERT INTO agent_interactions(id,conversation_id,turn_id,kind,status,question,payload,created_at)
            VALUES(?,?,?,'clarification','pending',?,?,?)''', (identifier, turn['conversation_id'], turn['id'], args.question, json.dumps(payload), now()))
        return {'ok': True, 'interaction': interaction_block(connection.execute('SELECT * FROM agent_interactions WHERE id=?', (identifier,)).fetchone())}


def invalidate_failed_interactions(turn):
    with closing(get_connection()) as connection, connection:
        current_turn(connection, turn)
        connection.execute("UPDATE agent_interactions SET status='cancelled' WHERE turn_id=? AND status='pending'", (turn['id'],))
        connection.execute("UPDATE agent_actions SET status='cancelled' WHERE turn_id=? AND status='pending_confirmation'", (turn['id'],))


def resolve(turn, args):
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE'); current_turn(connection, turn)
        row = connection.execute('SELECT * FROM agent_interactions WHERE id=? AND conversation_id=?', (args.interaction_id, turn['conversation_id'])).fetchone()
        if row is None:
            return error('not_found', 'Unknown interaction in this conversation.')
        if row['status'] in ('expired', 'cancelled'):
            return error('interaction_' + row['status'], 'This interaction is no longer active. Restore the conversation and use the current question or preview.')
        if row['status'] != 'pending':
            return {'ok': True, 'interaction': interaction_block(row), 'message': 'Already resolved; no actions repeated.'}
        if row['expires_at'] and row['expires_at'] < now():
            connection.execute("UPDATE agent_interactions SET status='expired' WHERE id=?", (row['id'],))
            return error('interaction_expired', 'This confirmation expired. Request a fresh preview.')
        payload = json.loads(row['payload'])
        if row['turn_id'] == turn['id']:
            return error('answer_required', 'The original request is not an answer to its own clarification.')
        selection = json.loads(turn.get('selection_json') or 'null')
        text = connection.execute('SELECT text FROM chat_messages WHERE id=?', (turn['user_message_id'],)).fetchone()['text']
        trusted = next((control for control in payload.get('controls', []) if selection and selection.get('interaction_id') == row['id'] and selection.get('control_id') == control['id']), None)
        if row['kind'] == 'confirmation' and payload.get('calendar_conflict') and args.decision == 'answer':
            # Choosing a different time cancels only this fixed proposal. Its full
            # preview remains available to the model for the next scheduling turn.
            for identifier in payload['action_ids']:
                connection.execute("UPDATE agent_actions SET status='cancelled' WHERE id=? AND status='pending_confirmation'", (identifier,))
            payload['answer'] = text
            results = []
        elif row['kind'] == 'confirmation':
            normalized = text.casefold().strip().strip('.!')
            pending_count = connection.execute("SELECT count(*) FROM agent_interactions WHERE conversation_id=? AND kind='confirmation' AND status='pending'", (turn['conversation_id'],)).fetchone()[0]
            consent = trusted and trusted['kind'] == args.decision
            consent = consent or (pending_count == 1 and normalized in ({'yes', 'confirm', 'yes please', 'yes, please', 'go ahead', 'do it', 'yes, do it'} if args.decision == 'confirm' else {'no', 'cancel', 'no thanks', 'never mind'}))
            if payload.get('calendar_conflict') and pending_count == 1 and args.decision == 'confirm':
                consent = consent or normalized in {'schedule anyway', 'schedule it anyway', 'yes, schedule anyway', 'yes schedule anyway'}
            if args.decision not in ('confirm', 'cancel') or not consent:
                return error('confirmation_required', 'Use Confirm/Cancel, or reply explicitly yes or no to the single pending confirmation.')
            rows = [dict(connection.execute('SELECT * FROM agent_actions WHERE id=?', (identifier,)).fetchone()) for identifier in payload['action_ids']]
            if args.decision == 'confirm':
                if any(action['operation'] in calendar_tools.WRITES for action in rows) and not (trusted and trusted['kind']=='confirm'):
                    return error('confirmation_required','Use the approval button on this Calendar preview. No changes were made.')
                if payload.get('proposal_fingerprints') and not approval.matches(rows,payload['proposal_fingerprints']):
                    return error('stale_proposal','The proposal changed. Request a fresh approval.')
                if any(action['operation'] in calendar_tools.WRITES for action in rows) and not payload.get('proposal_fingerprints'):
                    return error('stale_proposal','This older Calendar preview needs fresh approval.')
                connection.execute('SAVEPOINT confirmation_choices')
                if selection and selection.get('creation_choices'):
                    from backend.services.creation_batches import apply_choices
                    failure = apply_choices(connection, rows, selection['creation_choices'])
                    if failure:
                        connection.execute('ROLLBACK TO confirmation_choices'); connection.execute('RELEASE confirmation_choices')
                        return failure
                    rows = [dict(connection.execute('SELECT * FROM agent_actions WHERE id=?', (action['id'],)).fetchone()) for action in rows]
                    rows = [action for action in rows if action['status'] != 'cancelled']
                try:
                    for action in rows:
                        validate_targets(connection, json.loads(action['arguments']))
                except records.RecordConflict:
                    connection.execute('ROLLBACK TO confirmation_choices'); connection.execute('RELEASE confirmation_choices')
                    connection.execute("UPDATE agent_interactions SET status='expired' WHERE id=?", (row['id'],))
                    for action in rows:
                        connection.execute("UPDATE agent_actions SET status='cancelled' WHERE id=? AND status='pending_confirmation'", (action['id'],))
                    return error('stale_revision', 'The fixed preview changed. No actions executed; request a fresh preview.')
                if payload.get('calendar_conflict'):
                    for action in rows:
                        values = json.loads(action['arguments'])
                        values['_approved_conflicts'] = payload['conflict_signatures']
                        action['arguments'] = json.dumps(values)
                        connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (action['arguments'], action['id']))
                source = dict(connection.execute('SELECT * FROM chat_turns WHERE id=?', (row['turn_id'],)).fetchone())
                if selection and selection.get('reminder_choices'):
                    from backend.services.notification_actions import apply_choices
                    from backend.notification_schemas import ConfirmReminder
                    try:
                        apply_choices(connection, rows, [ConfirmReminder.model_validate(choice) for choice in selection['reminder_choices']], source['timezone'])
                    except (ValidationError, records.RecordConflict):
                        connection.execute('ROLLBACK TO confirmation_choices'); connection.execute('RELEASE confirmation_choices')
                        return error('invalid_reminder', 'Review the reminder settings on the fixed confirmation.')
                connection.execute('RELEASE confirmation_choices')
                rows = [dict(connection.execute('SELECT * FROM agent_actions WHERE id=?',(action['id'],)).fetchone()) for action in rows]
                payload['approved_fingerprints']=approval.bindings(rows)
                payload['preview']=[preview(action,source['timezone']) for action in rows]
                results = execute_rows(connection, source, rows)
            else:
                for action in rows:
                    connection.execute("UPDATE agent_actions SET status='cancelled' WHERE id=? AND status='pending_confirmation'", (action['id'],))
                results = []
        else:
            if args.decision not in ('answer', 'cancel'):
                return error('invalid_selection', 'Clarification needs an answer or cancellation.')
            for kind, identifier in [('item', args.selected_item_id), ('reminder', args.selected_reminder_id), ('routine', args.selected_routine_id)]:
                if identifier is not None:
                    if f'{kind}:{identifier}' not in payload['candidate_revisions']:
                        return error('invalid_selection', 'The selected record is not a saved candidate.')
                    record = routine_actions.snapshot(connection, kind, identifier) if kind == 'routine' else records.snapshot(connection, kind, identifier)
                    if record is None or record['revision'] != payload['candidate_revisions'][f'{kind}:{identifier}']:
                        return error('stale_revision', 'This candidate changed. Retrieve it again before resolving the question.')
            payload['answer'] = text
            payload['selected_item_id'] = args.selected_item_id
            payload['selected_reminder_id'] = args.selected_reminder_id
            payload['selected_routine_id'] = args.selected_routine_id
            results = []
        status = 'cancelled' if args.decision == 'cancel' else 'resolved'
        payload['resolution_decision']=args.decision
        connection.execute('UPDATE agent_interactions SET status=?,payload=?,resolved_by=? WHERE id=?', (status, json.dumps(payload), turn['user_message_id'], row['id']))
        if row['kind'] == 'confirmation' and (args.decision in ('confirm', 'cancel') or trusted):
            # A confirmation/choice click authorizes only its fixed plan, not
            # additional model-proposed mutations in the acknowledgement turn.
            connection.execute('UPDATE chat_turns SET plan_locked=1 WHERE id=?', (turn['id'],))
        return {'ok': True, 'actions': results, 'status': status, 'answer': text}


def blocks(turn, connection=None):
    if connection is None:
        with closing(get_connection()) as owned:
            return blocks(turn, owned)
    actions = [action_block(row) for row in action_rows(connection, turn['id']) if row['status'] != 'planned']
    resolved = connection.execute('SELECT turn_id FROM agent_interactions WHERE resolved_by=?', (turn['user_message_id'],)).fetchall()
    for source in resolved:
        actions.extend(action_block(row) for row in action_rows(connection, source['turn_id']) if row['status'] != 'planned')
    interactions = [interaction_block(row) for row in connection.execute('''SELECT * FROM agent_interactions WHERE conversation_id=?
        AND (turn_id=? OR (kind='confirmation' AND (resolved_by=? OR turn_id IN (SELECT turn_id FROM agent_interactions WHERE resolved_by=?)))) ORDER BY created_at''',
        (turn['conversation_id'], turn['id'], turn['user_message_id'], turn['user_message_id']))]
    unique = {block['action_id']: block for block in actions}
    return list(unique.values()) + interactions

def consume_selection(turn):
    selection = json.loads(turn.get('selection_json') or 'null')
    if not selection:
        return None
    with closing(get_connection()) as connection:
        row = connection.execute('SELECT * FROM agent_interactions WHERE id=? AND conversation_id=?', (selection['interaction_id'], turn['conversation_id'])).fetchone()
        if row is None:
            return error('invalid_control', 'This interaction is unavailable.')
        control = next((control for control in json.loads(row['payload']).get('controls', []) if control['id'] == selection['control_id']), None)
        if control is None:
            return error('invalid_control', 'This choice is unavailable. Restore the conversation before answering.')
    return resolve(turn, write_tools.Resolve(interaction_id=selection['interaction_id'], decision=control['kind'], selected_item_id=None, selected_reminder_id=None))
