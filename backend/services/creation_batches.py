"""Validate proposals independently and stage their valid set for fixed confirmation."""
import json
from contextlib import closing
from pydantic import ValidationError
from backend.ai.proposals import CreationBatch, BatchSubmission, CreationProposal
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
    if not any(json.loads(row['arguments'])['action_key'] not in excluded for row in rows):
        return actions.error('invalid_choices','Select at least one action to save, or cancel the batch.')
    for row, payload in prepared:
        connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (json.dumps(payload), row['id']))
    for row in rows:
        if json.loads(row['arguments'])['action_key'] in excluded:
            args=json.loads(row['arguments']);title=args.get('item',{}).get('title') or args.get('routine',{}).get('title') or args.get('event',{}).get('title') or args.get('_target_title') or 'Attached reminder'
            connection.execute("UPDATE agent_actions SET status='cancelled',result=? WHERE id=?", (json.dumps({'skipped':True,'summary':'Skipped: '+title}),row['id']))
    return None


def stage(turn, arguments):
    try:
        if isinstance(arguments, (CreationBatch, BatchSubmission)):
            raw = arguments.proposals
        else:
            raw = BatchSubmission.model_validate_json(arguments).proposals
    except (ValidationError, ValueError):
        return actions.error('invalid_batch', 'Supply 1-20 creation proposals. Nothing was staged or created.')
    valid, invalid, seen_keys, fingerprints = [], [], set(), set()
    def reject(index, proposal, issues):
        if isinstance(proposal, CreationProposal):
            payload = proposal.action().model_dump(mode='json')
        else:
            payload = next((proposal.get(field) for field in ('item', 'routine', 'event', 'reminder') if isinstance(proposal.get(field), dict)), {})
        resource = next((payload.get(field) for field in ('item', 'routine', 'event') if isinstance(payload.get(field), dict)), {})
        title = resource.get('title')
        key = payload.get('action_key')
        invalid.append({'index': index, 'action_key': key if isinstance(key, str) else None, 'title': title[:500] if isinstance(title, str) and title else f'Proposal {index + 1}', 'errors': issues})
    prepared = {}
    for index, raw_proposal in enumerate(raw):
        try:
            if isinstance(raw_proposal, dict) and raw_proposal.get('review_error'):
                reject(index, raw_proposal, [{'path': ['review'], 'code': 'incomplete_review', 'reason': str(raw_proposal['review_error'])[:600]}])
                continue
            proposal = raw_proposal if isinstance(raw_proposal, CreationProposal) else CreationProposal.model_validate(raw_proposal)
            data = proposal.action().model_dump(mode='json')
            key = data['action_key']
            if key in seen_keys:
                raise ValueError('action_key must be unique within this batch.')
            fingerprint = json.dumps({'operation': proposal.operation, 'data': {k: v for k, v in data.items() if k not in ('action_key', 'scope', 'assumptions')}, 'window': proposal.scheduled_window.model_dump(mode='json') if proposal.scheduled_window else None}, sort_keys=True)
            if fingerprint in fingerprints:
                raise ValueError('Duplicate creation proposal; exclude it or distinguish its actual fields.')
            if proposal.operation == 'create_calendar_event':
                payload = actions.calendar_tools.prepare(proposal.operation, proposal.event)
                payload['scope'] = 'broad'
                prepared[key] = payload
            seen_keys.add(key); fingerprints.add(fingerprint)
            valid.append((index, proposal))
        except ValidationError as failure:
            reject(index, raw_proposal, [{'path': list(issue['loc']), 'code': issue['type'], 'reason': issue['msg']} for issue in failure.errors(include_input=False, include_context=False)[:10]])
        except (ValueError, CalendarFailure) as failure:
            reject(index, raw_proposal, [{'path': [], 'code': getattr(failure, 'code', 'invalid_proposal'), 'reason': getattr(failure, 'message', str(failure))}])
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('SAVEPOINT creation_batch')
        results = []
        # Parents precede attached reminders, regardless of extraction ordering.
        ordered = sorted(valid, key=lambda entry: entry[1].operation == 'create_reminder')
        staged_parents = set()
        for index, proposal in ordered:
            if proposal.reminder and proposal.reminder.item_action_key and proposal.reminder.item_action_key not in staged_parents:
                reject(index, proposal, [{'path': ['reminder', 'item_action_key'], 'code': 'invalid_parent', 'reason': 'The parent item was missing or rejected; correct or exclude the attached reminder.'}])
                continue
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
            connection.execute('SAVEPOINT proposal_stage')
            result = actions.stage(turn, proposal.operation, json.dumps(data), connection=connection, prepared=prepared.get(data['action_key']))
            if not result.get('ok'):
                connection.execute('ROLLBACK TO proposal_stage'); connection.execute('RELEASE proposal_stage')
                reject(index, proposal, result.get('invalid_fields') or [{'path': [], 'code': result['error']['code'], 'reason': result['error']['message']}])
                continue
            connection.execute('RELEASE proposal_stage')
            if proposal.operation == 'create_item':
                staged_parents.add(data['action_key'])
            if proposal.source_text and result.get('action_id'):
                row = connection.execute('SELECT arguments FROM agent_actions WHERE id=?', (result['action_id'],)).fetchone()
                payload = json.loads(row['arguments'])
                payload['_proposal_source'] = proposal.source_text
                connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (json.dumps(payload), result['action_id']))
            if result.get('action_id'):
                row = connection.execute('SELECT arguments FROM agent_actions WHERE id=?', (result['action_id'],)).fetchone()
                payload = json.loads(row['arguments'])
                payload['_creation_batch'] = True
                payload['_has_attached_reminder'] = any(entry.reminder and entry.reminder.item_action_key == data['action_key'] for _, entry in valid)
                if proposal.scheduled_window:
                    payload['_scheduled_window'] = proposal.scheduled_window.model_dump(mode='json')
                title = data.get('item', data.get('routine', {})).get('title')
                if title:
                    table = 'routines' if proposal.operation == 'create_routine' else 'items'
                    matches = connection.execute(f'SELECT id,title FROM {table} WHERE lower(title)=lower(?) LIMIT 5', (title,)).fetchall()
                    payload['_duplicate_titles'] = [{'id': match['id'], 'title': match['title']} for match in matches]
                connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (json.dumps(payload), result['action_id']))
            results.append({'action_key': data['action_key'], 'action_id': result.get('action_id'), 'status': 'planned'})
        for result in results:
            if result.get('action_id'):
                row = connection.execute('SELECT arguments FROM agent_actions WHERE id=?', (result['action_id'],)).fetchone()
                payload = json.loads(row['arguments']); payload['_batch_invalid'] = invalid
                payload['_has_attached_reminder'] = any(entry.reminder and entry.reminder.item_action_key == result['action_key'] and entry.action().action_key in {staged['action_key'] for staged in results} for _, entry in valid)
                connection.execute('UPDATE agent_actions SET arguments=? WHERE id=?', (json.dumps(payload), result['action_id']))
        connection.execute('RELEASE creation_batch')
    if not results:
        details = '; '.join(f"{item['title']}: " + ', '.join('.'.join(map(str, issue['path'])) + ': ' + issue['reason'] for issue in item['errors']) for item in invalid)
        return {'ok': False, 'error': {'code': 'invalid_batch', 'message': 'No proposals were staged or created. ' + details}, 'invalid_items': invalid, 'staged': 0}
    return {'ok': True, 'status': 'partially_planned' if invalid else 'planned', 'actions': results,
            'invalid_items': invalid, 'staged': len(results), 'created': 0,
            'message': 'Valid proposals are staged for confirmation; rejected items are listed separately and will NOT execute. Stop planning and present the review. Cancel to correct rejected items in a revised submission, or confirm only the valid set.'}
