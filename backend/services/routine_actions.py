"""Transactional agent adapter over the same recurrence services as manual APIs."""
import json
from copy import deepcopy
from uuid import uuid4

from backend.repositories import routines
from backend.recurrence_schemas import RoutineCreate, RoutineUpdate, TaskSchedule, OccurrenceAction, OccurrenceReopen
from backend.services.records import RecordConflict
from backend.repositories.conversations import ChatConflict, now

OPERATIONS = {'create_routine', 'update_routine', 'mark_routine', 'set_task_recurrence', 'mark_task_occurrence', 'reopen_task_occurrence'}


def kind(operation):
    return 'routine' if operation.endswith('routine') else 'item'


def snapshot(conn, resource_kind, ident):
    table = 'routines' if resource_kind == 'routine' else 'items'
    row = conn.execute(f'SELECT * FROM {table} WHERE id=?', (ident,)).fetchone()
    return dict(row) if row else None


def state(conn, resource_kind, ident):
    parent = snapshot(conn, resource_kind, ident)
    if parent is None:
        return None
    column = 'routine_id' if resource_kind == 'routine' else 'item_id'
    return {'parent': parent,
            'rules': [dict(row) for row in conn.execute(f'SELECT * FROM recurrence_rules WHERE {column}=? ORDER BY id', (ident,))],
            'marks': [dict(row) for row in conn.execute(f'SELECT * FROM recurrence_marks WHERE {column}=? AND deleted_at IS NULL ORDER BY id', (ident,))]}


def execute(conn, operation, args, action_id):
    resource_kind = kind(operation)
    ident = args.get('routine_id') if resource_kind == 'routine' else args.get('item_id')
    before_state = state(conn, resource_kind, ident) if ident else None
    before = routines.describe(conn, 'routine' if resource_kind == 'routine' else 'task', ident) if ident else None
    before_item = None
    reopened = None
    if resource_kind == 'item' and before_state:
        from backend.organization import project
        before_item = project(before_state['parent'], connection=conn)
    if before and before['revision'] != args['expected_revision']:
        raise RecordConflict('The routine/task changed. Retrieve it before trying again.')
    if operation == 'create_routine':
        after = routines.create(RoutineCreate.model_validate(args['routine']), conn)
        ident = after['id']
    elif operation == 'update_routine':
        after = routines.update('routine', ident, RoutineUpdate.model_validate({
            'expected_revision': args['expected_revision'], **{change['field']: change['value'] for change in args['changes']}}), conn)
    elif operation == 'set_task_recurrence':
        after = routines.update('task', ident, TaskSchedule.model_validate({
            'expected_revision': args['expected_revision'], 'schedule': args['schedule'],
            'replace_existing_due': args.get('replace_existing_due', False)}), conn)
    elif operation == 'reopen_task_occurrence':
        if not any(mark['id'] == args['mark_id'] for mark in before_state['marks']):
            raise RecordConflict('That occurrence is already reopened or no longer available. Read its current history.')
        reopened = routines.reopen_task(ident, args['mark_id'], OccurrenceReopen.model_validate({
            'expected_revision': args['expected_revision'], 'expected_marked_at': args['expected_marked_at']}), conn)
        after = routines.describe(conn, 'task', ident)
    else:
        routines.mark('routine' if resource_kind == 'routine' else 'task', ident,
            OccurrenceAction.model_validate({'request_id': 'agent-' + action_id, 'expected_revision': args['expected_revision'],
                'rule_id': args['rule_id'], 'occurrence_date': args['occurrence_date'], 'status': args['status']}), conn)
        after = routines.describe(conn, 'routine' if resource_kind == 'routine' else 'task', ident)
    if resource_kind == 'item':
        from backend.organization import project
        if before:
            before = {**before_item, 'recurrence': before}
        after = {**project(snapshot(conn, 'item', ident), connection=conn), 'recurrence': after}
    return {'resource_id': ident, 'before': before, 'after': after,
            'recurrence_before': before_state, 'recurrence_after': state(conn, resource_kind, ident),
            'reopened_mark': reopened,
            'summary': f"Reopened {after['title']} occurrence scheduled {reopened['occurrence_date']}" if reopened else f"{operation.replace('_', ' ').capitalize()}: {after['title']}"}


def comparable(value):
    value = deepcopy(value)
    if value:
        value['parent'].pop('updated_at', None)
    return value


def reverse(conn, action):
    result = json.loads(action['result'])
    resource_kind = kind(action['operation'])
    ident = result['resource_id']
    before, after = result['recurrence_before'], deepcopy(result['recurrence_after'])
    if resource_kind == 'item':
        # Journals written before the additive priority column used implicit Normal.
        # Explicit later priority edits still conflict through revisions/state.
        after['parent'].setdefault('priority', 'normal')
    if action['undo_expected_revision']:
        after['parent']['revision'] = action['undo_expected_revision']
    current = state(conn, resource_kind, ident)
    if comparable(current) != comparable(after):
        raise ChatConflict('undo_conflict', 'This routine/task or its history changed. Undo newer changes first; no history was overwritten.')
    reopened = result.get('reopened_mark')
    if reopened:
        saved = conn.execute('SELECT * FROM recurrence_marks WHERE id=? AND item_id=?', (reopened['id'], ident)).fetchone()
        if not saved or dict(saved) != reopened:
            raise ChatConflict('undo_conflict', 'The reopened occurrence changed. No history was overwritten.')
    table = 'routines' if resource_kind == 'routine' else 'items'
    column = 'routine_id' if resource_kind == 'routine' else 'item_id'
    if before is None:
        conn.execute(f'DELETE FROM {table} WHERE id=?', (ident,))
    else:
        if reopened:
            conn.execute('UPDATE recurrence_marks SET deleted_at=NULL WHERE id=?', (reopened['id'],))
        # Preserve receipts for undone marks so delayed submissions cannot replay them.
        prior_marks = {mark['id'] for mark in before['marks']}
        for mark in after['marks']:
            if mark['id'] not in prior_marks:
                conn.execute('UPDATE recurrence_marks SET deleted_at=? WHERE id=?', (now(), mark['id']))
        prior_rules = {rule['id'] for rule in before['rules']}
        for rule in after['rules']:
            if rule['id'] not in prior_rules:
                conn.execute('DELETE FROM recurrence_rules WHERE id=?', (rule['id'],))
        # Close newer active versions before reopening an earlier unique active rule.
        conn.execute(f'UPDATE recurrence_rules SET valid_until=? WHERE {column}=? AND valid_until IS NULL', (now(), ident))
        for rule in before['rules']:
            conn.execute('UPDATE recurrence_rules SET valid_until=? WHERE id=?', (rule['valid_until'], rule['id']))
        parent = dict(before['parent'])
        parent['revision'] = uuid4().hex
        parent['updated_at'] = now()
        fields = {key: value for key, value in parent.items() if key != 'id'}
        conn.execute(f"UPDATE {table} SET {','.join(key+'=?' for key in fields)} WHERE id=?", (*fields.values(), ident))
        # Rebase only uninterrupted predecessor revisions, retaining original audit state.
        for row in conn.execute("SELECT * FROM agent_actions WHERE status='succeeded' AND undo_at IS NULL AND id<>?", (action['id'],)):
            saved = json.loads(row['result'] or '{}')
            previous = saved.get('recurrence_after', {}).get('parent') if row['operation'] in OPERATIONS else saved.get('after') if resource_kind == 'item' and row['operation'] in ('create_item', 'update_item') else None
            if previous and previous['id'] == ident and (row['undo_expected_revision'] or previous['revision']) == before['parent']['revision']:
                conn.execute('UPDATE agent_actions SET undo_expected_revision=? WHERE id=?', (parent['revision'], row['id']))
    conn.execute('UPDATE agent_actions SET undo_at=? WHERE id=?', (now(), action['id']))
