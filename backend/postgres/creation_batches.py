"""Owner-scoped staging of reviewed proposals; execution stays in Actions."""
import json
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from backend.ai.proposals import BatchSubmission, CreationProposal
from backend.services.calendar_errors import CalendarFailure
from backend.postgres.actions import error


def stage(chat, turn, submission):
    batch = submission if isinstance(submission, BatchSubmission) else BatchSubmission.model_validate_json(submission)
    valid, invalid, results, keys, fingerprints = [], [], [], set(), set()

    def reject(index, raw, issues):
        resource = next((raw.get(key) for key in ('item', 'routine', 'event', 'reminder') if isinstance(raw.get(key), dict)), {})
        nested = next((resource.get(key) for key in ('item', 'routine', 'event') if isinstance(resource.get(key), dict)), {})
        invalid.append({'index': index, 'action_key': resource.get('action_key'),
                        'title': str(nested.get('title') or f'Proposal {index + 1}')[:500], 'errors': issues})

    for index, raw in enumerate(batch.proposals):
        try:
            if raw.get('review_error'):
                raise ValueError(str(raw['review_error'])[:600])
            proposal = CreationProposal.model_validate(raw)
            data = proposal.action().model_dump(mode='json')
            fingerprint = json.dumps({'operation': proposal.operation,
                'payload': {k: v for k, v in data.items() if k not in ('action_key', 'scope', 'assumptions')},
                'window': proposal.scheduled_window.model_dump(mode='json') if proposal.scheduled_window else None}, sort_keys=True)
            if data['action_key'] in keys or fingerprint in fingerprints:
                raise ValueError('Remove duplicate action keys or identical proposals.')
            keys.add(data['action_key']); fingerprints.add(fingerprint)
            valid.append((index, raw, proposal, data))
        except ValidationError as failure:
            reject(index, raw, [{'path': list(issue['loc']), 'code': issue['type'], 'reason': issue['msg']}
                for issue in failure.errors(include_input=False, include_context=False)[:10]])
        except ValueError as failure:
            reject(index, raw, [{'path': [], 'code': 'invalid_proposal', 'reason': str(failure)}])

    parents = set()
    for index, raw, proposal, data in sorted(valid, key=lambda entry: entry[2].operation == 'create_reminder'):
        try:
            if proposal.reminder and proposal.reminder.item_action_key and proposal.reminder.item_action_key not in parents:
                raise ValueError('The associated item was missing or rejected; correct or exclude its reminder.')
            if proposal.scheduled_window:
                field = 'item' if proposal.operation == 'create_item' else 'routine'
                window = proposal.scheduled_window.model_dump(mode='json', exclude_none=True)
                data[field]['description'] = ((data[field].get('description') or '') +
                    '\n\nScheduled window (completion/activity tracking; not a blocked Calendar event): ' + json.dumps(window)).strip()
            if proposal.operation == 'create_item':
                data['item'].pop('priority', None); data['item'].pop('notification', None)
            data['scope'] = 'broad'
            result = chat.actions.stage(turn, proposal.operation, json.dumps(data))
            if not result.get('ok'):
                reject(index, raw, result.get('invalid_fields') or [{'path': [], 'code': result['error']['code'], 'reason': result['error']['message']}])
                continue
            if proposal.operation == 'create_item': parents.add(data['action_key'])
            with chat.store.transaction() as conn:
                chat.store.fenced(conn, turn)
                record = conn.execute('SELECT arguments FROM app.agent_actions WHERE owner_id=%s AND id=%s FOR UPDATE', (chat.user.id, result['action_id'])).fetchone()
                arguments = {**record['arguments'], '_creation_batch': True, '_proposal_source': proposal.source_text}
                if proposal.scheduled_window: arguments['_scheduled_window'] = proposal.scheduled_window.model_dump(mode='json')
                conn.execute('UPDATE app.agent_actions SET arguments=%s WHERE owner_id=%s AND id=%s', (Jsonb(arguments), chat.user.id, result['action_id']))
            results.append({'action_id': result['action_id'], 'action_key': data['action_key'], 'status': 'planned'})
        except (ValueError, HTTPException, CalendarFailure) as failure:
            # Provider messages and database details are never echoed into review cards.
            reason = failure.message if isinstance(failure, CalendarFailure) else str(failure) if isinstance(failure, ValueError) else 'The referenced resource is unavailable or invalid.'
            reject(index, raw, [{'path': [], 'code': getattr(failure, 'code', 'invalid_proposal'), 'reason': reason}])
    with chat.store.transaction() as conn:
        chat.store.fenced(conn, turn)
        for result in results:
            conn.execute("UPDATE app.agent_actions SET arguments=arguments || %s WHERE owner_id=%s AND id=%s",
                         (Jsonb({'_batch_invalid': invalid}), chat.user.id, result['action_id']))
    if not results:
        details = '; '.join(entry['title'] + ': ' + ', '.join(
            '.'.join(map(str, issue['path'])) + ': ' + issue['reason'] for issue in entry['errors']) for entry in invalid)
        return {**error('invalid_batch', 'No proposals were staged or created. ' + details[:5000]), 'invalid_items': invalid, 'staged': 0}
    return {'ok': True, 'status': 'partially_planned' if invalid else 'planned', 'actions': results,
            'invalid_items': invalid, 'staged': len(results), 'created': 0}


def apply_choices(conn, actions, rows, choices, *, apply=True):
    """Validate the entire trusted selection before changing the fixed preview."""
    by_id = {row['id']: row for row in rows}
    prepared, excluded, seen = [], set(), set()
    from backend.ai import write_tools, calendar_tools
    for choice in choices:
        row = by_id.get(choice['action_id'])
        if row is None or row['id'] in seen or not row['arguments'].get('_creation_batch'):
            return error('invalid_choices', 'These choices do not belong to this fixed creation preview.')
        seen.add(row['id'])
        payload = json.loads(json.dumps(row['arguments']))
        if not choice['included']: excluded.add(payload['action_key'])
        if choice.get('title') is not None:
            field = {'create_item': 'item', 'create_routine': 'routine', 'create_calendar_event': 'event'}.get(row['operation'])
            if field is None: return error('invalid_choices', 'Edit the associated item rather than its reminder.')
            payload[field]['title'] = choice['title']
            model = write_tools.MODELS.get(row['operation']) or calendar_tools.WRITES[row['operation']]
            validated = {key: value for key, value in payload.items() if not key.startswith('_')}
            if row['operation']=='create_item':
                validated['item'] = {key: value for key, value in validated['item'].items() if key not in ('priority', 'notification')}
            try: model.model_validate(validated)
            except ValueError: return error('invalid_choices', 'Use a valid nonempty title.')
        prepared.append((row, payload))
    for row in rows:
        if row['arguments'].get('item_action_key') in excluded: excluded.add(row['arguments']['action_key'])
    if not any(row['arguments']['action_key'] not in excluded for row in rows):
        return error('invalid_choices','Select at least one action to save, or cancel the batch.')
    if not apply: return None
    for row, payload in prepared:
        row['arguments'] = payload
        conn.execute('UPDATE app.agent_actions SET arguments=%s WHERE owner_id=%s AND id=%s', (Jsonb(payload), actions.user.id, row['id']))
    for row in rows:
        if row['arguments']['action_key'] in excluded:
            row['status'] = 'cancelled'
            args=row['arguments'];title=args.get('item',{}).get('title') or args.get('routine',{}).get('title') or args.get('event',{}).get('title') or args.get('_target_title') or 'Attached reminder'
            row['result']={'skipped':True,'summary':'Skipped: '+title}
            conn.execute("UPDATE app.agent_actions SET status='cancelled',result=%s WHERE owner_id=%s AND id=%s", (Jsonb(row['result']), actions.user.id, row['id']))
    return None
