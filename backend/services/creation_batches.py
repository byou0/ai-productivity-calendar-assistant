"""Stage a bounded batch atomically; execution uses the existing action engine."""
import json
from contextlib import closing
from pydantic import ValidationError
from backend.ai.proposals import CreationBatch
from backend.database import get_connection
from backend.services import actions
from backend.services.calendar_errors import CalendarFailure


def apply_choices(connection, rows, choices):
    """Only the fixed creation set may be edited/excluded by a trusted control."""
    by_id = {row['id']: row for row in rows}
    prepared, excluded, seen = [], set(), set()
    for choice in choices:
        identifier = choice['action_id']
        row = by_id.get(identifier)
        if identifier in seen or row is None or not json.loads(row['arguments']).get('_creation_batch'):
            return actions.error('invalid_choices', 'These edits do not belong to the fixed creation preview.')
        seen.add(identifier)
        payload = json.loads(row['arguments'])
        if not choice['included']:
            excluded.add(payload['action_key'])
        if choice.get('title') is not None:
            field = {'create_item': 'item', 'create_routine': 'routine', 'create_calendar_event': 'event'}.get(row['operation'])
            if field is None:
                return actions.error('invalid_choices', 'Edit the associated item title rather than its reminder.')
            payload[field]['title'] = choice['title']
            model = actions.write_tools.MODELS.get(row['operation']) or actions.calendar_tools.WRITES[row['operation']]
            try:
                validated = {key: value for key, value in payload.items() if not key.startswith('_')}
                if row['operation'] == 'create_item':
                    validated['item'] = {key: value for key, value in validated['item'].items() if key not in ('priority', 'notification')}
                model.model_validate(validated)
            except ValueError:
                return actions.error('invalid_choices', 'Use a valid nonempty title.')
        prepared.append((row, payload))
    # Excluding an item also excludes its newly attached reminders.
    for row in rows:
        payload = json.loads(row['arguments'])
        if payload.get('item_action_key') in excluded:
            excluded.add(payload['action_key'])
    for row, payload in prepared:
        connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (json.dumps(payload), row['id']))
    for row in rows:
        if json.loads(row['arguments'])['action_key'] in excluded:
            connection.execute("UPDATE agent_actions SET status='cancelled' WHERE id=?", (row['id'],))
    return None


def stage(turn, arguments):
    try:
        batch = arguments if isinstance(arguments, CreationBatch) else CreationBatch.model_validate_json(arguments)
    except ValidationError as failure:
        result = actions.error('invalid_batch', 'Correct the listed proposal fields. Nothing was staged or created.')
        result['invalid_fields'] = [{'path': list(issue['loc']), 'code': issue['type']} for issue in failure.errors(include_input=False, include_context=False)[:10]]
        return result
    except ValueError:
        return actions.error('invalid_batch', 'Correct the proposal types, unique keys, parent links and schedules. Nothing was staged.')
    # Calendar authorization may refresh/persist an account. Do this before the
    # SQLite write transaction, never through a second connection while locked.
    prepared = {}
    try:
        for proposal in batch.proposals:
            if proposal.operation == 'create_calendar_event':
                payload = actions.calendar_tools.prepare(proposal.operation, proposal.event)
                payload['scope'] = 'broad'
                prepared[proposal.event.action_key] = payload
    except CalendarFailure as failure:
        return actions.error(failure.code, failure.message)
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('SAVEPOINT creation_batch')
        results = []
        # Parents precede attached reminders, regardless of extraction ordering.
        ordered = sorted(batch.proposals, key=lambda proposal: proposal.operation == 'create_reminder')
        for proposal in ordered:
            data = proposal.action().model_dump(mode='json')
            if proposal.scheduled_window:
                field = 'item' if proposal.operation == 'create_item' else 'routine'
                window = proposal.scheduled_window.model_dump(mode='json', exclude_none=True)
                description = data[field].get('description') or ''
                if 'Scheduled window (' not in description:
                    description += '\n\nScheduled window (completion/activity tracking; not a blocked Calendar event): ' + json.dumps(window)
                data[field]['description'] = description.strip()
            if proposal.operation == 'create_item':
                data['item'].pop('priority', None)
                data['item'].pop('notification', None)
            data['scope'] = 'broad'  # Every batch has a fixed, explicit review.
            result = actions.stage(turn, proposal.operation, json.dumps(data), connection=connection, prepared=prepared.get(data['action_key']))
            if not result.get('ok'):
                connection.execute('ROLLBACK TO creation_batch')
                connection.execute('RELEASE creation_batch')
                return {'ok': False, 'error': result['error'], 'failed_action_key': data['action_key'], 'staged': 0}
            if proposal.source_text and result.get('action_id'):
                row = connection.execute('SELECT arguments FROM agent_actions WHERE id=?', (result['action_id'],)).fetchone()
                payload = json.loads(row['arguments'])
                payload['_proposal_source'] = proposal.source_text
                connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (json.dumps(payload), result['action_id']))
            if result.get('action_id'):
                row = connection.execute('SELECT arguments FROM agent_actions WHERE id=?', (result['action_id'],)).fetchone()
                payload = json.loads(row['arguments'])
                payload['_creation_batch'] = True
                payload['_has_attached_reminder'] = any(entry.reminder and entry.reminder.item_action_key == data['action_key'] for entry in batch.proposals)
                if proposal.scheduled_window:
                    payload['_scheduled_window'] = proposal.scheduled_window.model_dump(mode='json')
                title = data.get('item', data.get('routine', {})).get('title')
                if title:
                    table = 'routines' if proposal.operation == 'create_routine' else 'items'
                    matches = connection.execute(f'SELECT id,title FROM {table} WHERE lower(title)=lower(?) LIMIT 5', (title,)).fetchall()
                    payload['_duplicate_titles'] = [{'id': match['id'], 'title': match['title']} for match in matches]
                connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (json.dumps(payload), result['action_id']))
            results.append({'action_key': data['action_key'], 'action_id': result.get('action_id'), 'status': 'planned'})
        connection.execute('RELEASE creation_batch')
    return {'ok': True, 'status': 'planned', 'actions': results,
            'message': 'Batch validated and staged. End planning now; backend will show its fixed confirmation. No resources created yet.'}
