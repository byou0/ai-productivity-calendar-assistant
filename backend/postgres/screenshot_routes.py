"""Authenticated screenshot extraction and fixed reviews; no SQLite fallback."""
from hashlib import sha256
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from psycopg.types.json import Jsonb
from backend.api.items import item_timezone
from backend.api.screenshot_import import ScreenshotRequest, ExtractionResult, ReviewedTask, ReviewedBatch, extract_screenshot
from backend.chat_schemas import MessageCreate, RetryRequest, TurnResponse
from backend.schemas import ItemRead
from backend.organization import organization_context
from backend.postgres import items
from backend.postgres.chat import Chat
from backend.postgres.conversations import now, conflict
from backend.postgres.creation_batches import stage, apply_choices


def finish(chat, turn, failure=None):
    with chat.store.transaction() as conn:
        chat.store.fenced(conn, turn)
        blocks = chat.actions.blocks(conn, turn)
        source = chat.store.turn(conn, turn['conversation_id'], turn['id'])['source_capture_id']
    recovery = chat.actions.calendar.retry_error(turn)
    if recovery: blocks.append(recovery)
    if failure:
        blocks.append({'type': 'error', 'code': failure['code'], 'message': failure['message'], 'retryable': False})
    chat.store.finish(turn, {'schema_version': '1.0', 'conversation_id': turn['conversation_id'],
        'turn_id': turn['id'], 'message_id': turn['assistant_message_id'], 'source_capture_id': source, 'blocks': blocks})
    return chat.store.get_turn(turn['conversation_id'], turn['id'])


def batch_access(chat, cid):
    with chat.store.transaction() as conn:
        chat.store.conversation(conn, cid, True)
        receipt = conn.execute("SELECT 1 FROM app.screenshot_task_imports WHERE owner_id=%s AND payload @> %s LIMIT 1",
            (chat.user.id, Jsonb({'kind': 'batch', 'conversation_id': str(cid)}))).fetchone()
        if not receipt: raise HTTPException(404, 'Screenshot review not found.')


def router(verifier, database):
    routes = APIRouter(prefix='/screenshot-import', tags=['Screenshot import'])

    def service(user=Depends(verifier), pool=Depends(database)):
        return Chat(pool, user)

    @routes.post('/extract', response_model=ExtractionResult)
    def extract(body: ScreenshotRequest, user=Depends(verifier), timezone=Depends(item_timezone)):
        # Shared image validation, normalization and provider handling. No SQL or files.
        return extract_screenshot(body, timezone)

    @routes.post('/tasks', response_model=ItemRead)
    def legacy_task(body: ReviewedTask, chat=Depends(service), timezone=Depends(item_timezone)):
        if body.item.type != 'task': raise HTTPException(422, 'Screenshot task import requires a task.')
        payload = {'kind': 'task', 'item': body.item.model_dump(mode='json', exclude_unset=True), 'timezone': timezone}
        with chat.store.transaction() as conn:
            # Serialize receipt reservation and creation for the same owner's retries.
            conn.execute('SELECT id FROM app.app_users WHERE id=%s FOR UPDATE', (chat.user.id,))
            prior = conn.execute('SELECT * FROM app.screenshot_task_imports WHERE owner_id=%s AND request_id=%s', (chat.user.id, str(body.request_id))).fetchone()
            if prior:
                if prior['payload'] != payload: conflict('request_mismatch', 'This request ID identifies different details.')
                return prior['result']
            result = items.view(items.insert(conn, chat.user, body.item), timezone)
            conn.execute('INSERT INTO app.screenshot_task_imports(owner_id,request_id,payload,result) VALUES(%s,%s,%s,%s)',
                         (chat.user.id, str(body.request_id), Jsonb(payload), Jsonb(result)))
            return result

    @routes.post('/batches', response_model=TurnResponse)
    def review(body: ReviewedBatch, chat=Depends(service), timezone=Depends(item_timezone)):
        zone = timezone or organization_context()[2].key
        digest = sha256(body.batch.model_dump_json().encode()).hexdigest()
        cid, key = str(body.conversation_id), str(body.request_id)
        payload = {'kind': 'batch', 'conversation_id': cid, 'sha256': digest, 'timezone': zone}
        with chat.store.transaction() as conn:
            conn.execute('SELECT id FROM app.app_users WHERE id=%s FOR UPDATE', (chat.user.id,))
            prior = conn.execute('SELECT * FROM app.screenshot_task_imports WHERE owner_id=%s AND request_id=%s', (chat.user.id, key)).fetchone()
            if prior:
                if prior['payload'] != payload: conflict('request_mismatch', 'This request ID identifies different screenshot details.')
            else:
                if conn.execute('SELECT id FROM app.conversations WHERE owner_id=%s AND id=%s', (chat.user.id, cid)).fetchone():
                    conflict('review_exists', 'Start a new screenshot review rather than appending another batch.')
                stamp = now()
                # A globally colliding UUID is not a license to attach to another owner's conversation.
                created = conn.execute('''INSERT INTO app.conversations(id,owner_id,title,created_at,updated_at,is_temporary,last_user_activity_at,temporary_managed)
                    VALUES(%s,%s,'Screenshot review',%s,%s,true,%s,true) ON CONFLICT(id) DO NOTHING RETURNING id''',
                    (cid, chat.user.id, stamp, stamp, stamp)).fetchone()
                if not created: conflict('review_exists', 'Choose a new review identifier.')
                conn.execute('INSERT INTO app.screenshot_task_imports(owner_id,request_id,payload,result) VALUES(%s,%s,%s,%s)',
                             (chat.user.id, key, Jsonb(payload), Jsonb({'conversation_id': cid})))
        source = '\n'.join(str(proposal.get('source_text', '')) for proposal in body.batch.proposals)[:6500]
        turn, claimed = chat.store.claim(cid, MessageCreate(client_message_id=body.request_id,
            text=f'Review screenshot proposals [{digest}]\n{source}', timezone=zone))
        if not claimed: return chat.store.get_turn(cid, turn['id'])
        result = stage(chat, turn, body.batch)
        if result.get('ok'): chat.actions.finalize(turn)
        return finish(chat, turn, result.get('error'))

    @routes.post('/batches/{cid}/respond', response_model=TurnResponse)
    def respond(cid: UUID, body: MessageCreate, chat=Depends(service)):
        batch_access(chat, cid)
        if not body.interaction_id or not body.control_id: raise HTTPException(422, 'Choose a persisted confirmation control.')
        with chat.store.transaction() as conn:
            interaction = conn.execute('SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND id=%s',
                (chat.user.id, str(cid), str(body.interaction_id))).fetchone()
            if not interaction: raise HTTPException(404, 'Interaction not found.')
            control = next((value for value in interaction['payload'].get('controls', []) if value['id'] == str(body.control_id)), None)
            if interaction['kind'] != 'confirmation' or not control or control['kind'] not in ('confirm', 'cancel', 'answer'):
                raise HTTPException(422, 'Use a saved screenshot confirmation choice.')
            if interaction['status']=='pending' and control['kind']=='confirm':
                rows = conn.execute('SELECT * FROM app.agent_actions WHERE owner_id=%s AND id=ANY(%s) ORDER BY sequence',
                    (chat.user.id, interaction['payload'].get('action_ids', []))).fetchall()
                if not rows or any(not row['arguments'].get('_creation_batch') for row in rows):
                    raise HTTPException(422, 'Use the saved screenshot creation preview.')
                failure = apply_choices(conn, chat.actions, rows,
                    [choice.model_dump(mode='json') for choice in body.creation_choices], apply=False)
                if failure: raise HTTPException(422, failure['error'])
                from backend.postgres.notification_actions import choices
                from backend.services.records import RecordConflict
                try: choices(conn,chat.user,rows,[choice.model_dump(mode='json') for choice in body.reminder_choices],body.timezone,apply=False)
                except (ValueError,RecordConflict): raise HTTPException(422,'Choose valid reminders from this saved preview.') from None
        turn, claimed = chat.store.claim(cid, body)
        if not claimed: return chat.store.get_turn(cid, turn['id'])
        outcome = chat.actions.consume(turn)
        chat.actions.calendar.execute_pending(turn)
        return finish(chat, turn, outcome.get('error') if outcome else {'code': 'invalid_control', 'message': 'No confirmation was selected.'})

    @routes.post('/batches/{cid}/turns/{tid}/retry', response_model=TurnResponse)
    def retry(cid: UUID, tid: UUID, body: RetryRequest, chat=Depends(service)):
        batch_access(chat, cid)
        with chat.store.transaction() as conn:
            turn = chat.store.turn(conn, cid, tid)
            blocks = chat.actions.blocks(conn, turn)
            aids = [block['action_id'] for block in blocks if block['type'] == 'action_result']
            rows = conn.execute('SELECT arguments FROM app.agent_actions WHERE owner_id=%s AND id=ANY(%s)', (chat.user.id, aids)).fetchall()
            if not rows or any(not row['arguments'].get('_creation_batch') for row in rows):
                conflict('not_batch_retry', 'Use Chat recovery for a non-screenshot reply.')
        turn, claimed = chat.store.retry(cid, tid, body.retry_request_id)
        if not claimed: return chat.store.get_turn(cid, tid)
        # Recover only recorded external operations, never restage or re-run extraction.
        chat.actions.calendar.execute_pending(turn)
        return finish(chat, turn)

    return routes
