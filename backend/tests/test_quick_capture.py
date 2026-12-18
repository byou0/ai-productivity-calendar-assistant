"""Temporary Quick Capture reuses Chat messages, tools, journals and persistence."""

from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import database
from backend.main import app
from backend.ai.provider import ProviderFailure
from backend.ai.write_tools import Clarification
from backend.chat_schemas import MessageCreate
from backend.repositories import conversations as repo, items
from backend.schemas import ItemCreate
from backend.services import actions, chat


class QuickCaptureTests(TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(database, 'DATABASE_PATH', Path(temporary) / 'capture.sqlite3'))
        self.enterContext(patch.dict(os.environ, {'AI_USAGE_LOG': '0'}))
        self.client = self.enterContext(TestClient(app))

    def create(self, temporary=True):
        cid = str(uuid4())
        response = self.client.post('/chat/conversations', json={'client_conversation_id': cid, 'is_temporary': temporary})
        self.assertEqual(response.status_code, 200, response.text)
        return cid

    def message(self, text='Capture a thought'):
        return {'client_message_id': str(uuid4()), 'text': text, 'timezone': 'America/New_York', 'source': 'quick_capture'}

    def detail(self, cid):
        return self.client.get(f'/chat/conversations/{cid}').json()

    def promote(self, cid):
        response = self.client.post(f'/chat/conversations/{cid}/promote')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()['is_temporary'])
        return response.json()

    def claim(self, cid, text='A thought'):
        turn, claimed = repo.claim_submission(cid, MessageCreate.model_validate(self.message(text)))
        self.assertTrue(claimed)
        return turn

    def finish(self, turn):
        envelope = {'schema_version': '1.0', 'conversation_id': turn['conversation_id'], 'turn_id': turn['id'],
            'message_id': turn['assistant_message_id'], 'source_capture_id': None,
            'blocks': [{'type': 'text', 'text': 'Saved result'}, *actions.blocks(turn)]}
        repo.finish_turn(turn, envelope, 'Saved result')

    def test_temporary_hidden_permanent_visible_and_creation_retries_do_not_change_lifetime(self):
        temporary, permanent = self.create(), self.create(False)
        self.assertEqual([row['id'] for row in self.client.get('/chat/conversations').json()], [permanent])
        self.assertTrue(self.detail(temporary)['is_temporary'])
        # A repeated create with an omitted/default flag must not promote an existing capture.
        repeated = self.client.post('/chat/conversations', json={'client_conversation_id': temporary})
        self.assertTrue(repeated.json()['is_temporary'])
        self.promote(temporary)
        retry = self.client.post('/chat/conversations', json={'client_conversation_id': temporary, 'is_temporary': True})
        self.assertFalse(retry.json()['is_temporary'])
        self.assertEqual(len(self.client.get('/chat/conversations').json()), 2)

    def test_multiple_captures_and_context_use_one_conversation_and_duplicate_submission_is_safe(self):
        cid = self.create()
        body = self.message('First thought')
        with patch.object(chat, 'generate_reply', side_effect=['First reply', 'Second reply']) as model:
            first = self.client.post(f'/chat/conversations/{cid}/messages', json=body)
            self.assertEqual(first.json()['status'], 'succeeded')
            duplicate = self.client.post(f'/chat/conversations/{cid}/messages', json=body)
            self.assertEqual(duplicate.json()['user_message']['id'], first.json()['user_message']['id'])
            second = self.client.post(f'/chat/conversations/{cid}/messages', json=self.message('Work with that thought'))
            self.assertEqual(second.json()['status'], 'succeeded')
            self.assertEqual(model.call_count, 2)
            self.assertEqual([entry['role'] for entry in model.call_args.args[0]], ['user', 'assistant', 'user'])
        self.assertEqual(len(self.detail(cid)['messages']), 4)
        self.assertEqual(self.client.get('/chat/conversations').json(), [])
        database.initialize_database()
        self.assertEqual(len(self.detail(cid)['messages']), 4)

    def test_promotion_keeps_exact_ids_history_and_does_not_run_model(self):
        cid = self.create()
        with patch.object(chat, 'generate_reply', return_value='A reply'):
            self.client.post(f'/chat/conversations/{cid}/messages', json=self.message())
        before = self.detail(cid)
        with patch.object(chat, 'generate_reply') as model:
            self.promote(cid); self.promote(cid)
        model.assert_not_called()
        after = self.detail(cid)
        self.assertEqual(before['messages'], after['messages'])
        self.assertEqual(before['id'], after['id'])
        self.assertEqual(len(self.client.get('/chat/conversations').json()), 1)

    def test_promotion_during_processing_preserves_turn_lease_and_subsequent_result(self):
        cid = self.create()
        turn = self.claim(cid)
        before = self.detail(cid)['messages']
        self.promote(cid)
        self.assertEqual(self.detail(cid)['messages'], before)
        self.finish(turn)
        self.assertEqual(self.detail(cid)['messages'][-1]['status'], 'succeeded')

    def test_pending_confirmation_and_journal_survive_promotion_and_can_be_confirmed(self):
        cid = self.create()
        item = items.create_item(ItemCreate(title='Synthetic old note'))
        turn = self.claim(cid, 'Archive the old note after approval')
        proposed = actions.stage(turn, 'update_item', json.dumps({'action_key': 'archive-note', 'scope': 'broad', 'section_origin': 'explicit',
            'assumptions': [], 'item_id': item['id'], 'expected_revision': item['revision'],
            'changes': [{'field': 'archived', 'value': True}]}))
        self.assertTrue(proposed['ok'])
        finalized = actions.finalize(turn)
        self.assertIn('interaction', finalized)
        self.finish(turn)
        before = self.detail(cid)
        with closing(database.get_connection()) as connection:
            journal = [dict(row) for row in connection.execute('SELECT * FROM agent_actions')]
        self.promote(cid)
        self.assertEqual(before['messages'], self.detail(cid)['messages'])
        with closing(database.get_connection()) as connection:
            self.assertEqual(journal, [dict(row) for row in connection.execute('SELECT * FROM agent_actions')])
        interaction = next(block for block in self.detail(cid)['messages'][-1]['envelope']['blocks'] if block['type'] == 'interaction')
        confirm = next(control for control in interaction['controls'] if control['kind'] == 'confirm')
        with patch.object(chat, 'generate_reply', return_value='Confirmed'):
            result = self.client.post(f'/chat/conversations/{cid}/messages', json={**self.message('Confirm'),
                'source': 'chat', 'interaction_id': interaction['interaction_id'], 'control_id': confirm['id']})
        self.assertEqual(result.json()['status'], 'succeeded', result.text)
        self.assertIsNotNone(items.get_item(item['id'])['archived_at'])

    def test_ai_permanent_deletion_is_rejected_and_preserves_item(self):
        cid = self.create()
        item = items.create_item(ItemCreate(title='Manual deletion only'))
        turn = self.claim(cid, 'Delete this note')
        proposed = actions.stage(turn, 'delete_item', json.dumps({'action_key': 'blocked-delete',
            'scope': 'specific', 'assumptions': [], 'item_id': item['id'],
            'expected_revision': item['revision']}))
        self.assertFalse(proposed['ok'])
        self.assertIsNotNone(items.get_item(item['id']))

    def test_pending_clarification_survives_promotion(self):
        cid = self.create()
        turn = self.claim(cid, 'Remind me next week')
        actions.clarify(turn, Clarification(question='Which day?', known_intent='Set an attached reminder',
            missing_fields=['remind_date'], candidate_item_ids=[], candidate_reminder_ids=[], suggestions=['Monday', 'Friday']))
        self.finish(turn)
        before = self.detail(cid)['messages']
        self.promote(cid)
        self.assertEqual(self.detail(cid)['messages'], before)
        self.assertEqual(before[-1]['envelope']['blocks'][-1]['status'], 'pending')

    def test_new_capture_and_discard_do_not_delete_saved_items(self):
        old = self.create()
        turn = self.claim(old, 'Save a project task')
        actions.stage(turn, 'create_item', json.dumps({'action_key': 'project', 'scope': 'specific', 'assumptions': [],
            'section_origin': 'inferred', 'item': {'title': 'Synthetic project', 'type': 'task', 'section': 'on_horizon'}}))
        self.assertEqual(actions.finalize(turn)['actions'][0]['status'], 'succeeded')
        self.finish(turn)
        before = items.list_items()
        new = self.create()
        self.assertNotEqual(old, new)
        self.assertEqual(items.list_items(), before)
        self.assertEqual(len(self.detail(old)['messages']), 2)
        self.assertEqual(self.client.delete(f'/chat/conversations/{old}').status_code, 204)
        self.assertEqual(items.list_items(), before)

    def test_api_failure_keeps_capture_message_and_retry_ids(self):
        cid = self.create()
        body = self.message('Keep this original text')
        with patch.object(chat, 'generate_reply', side_effect=ProviderFailure('unavailable', 'Try again')):
            result = self.client.post(f'/chat/conversations/{cid}/messages', json=body).json()
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(self.detail(cid)['messages'][0]['text'], body['text'])
        self.promote(cid)
        retry_body = {'retry_request_id': str(uuid4())}
        path = f"/chat/conversations/{cid}/turns/{result['user_message']['turn_id']}/retry"
        with patch.object(chat, 'generate_reply', return_value='Recovered') as model:
            self.assertEqual(self.client.post(path, json=retry_body).json()['status'], 'succeeded')
            self.client.post(path, json=retry_body)
            self.assertEqual(model.call_count, 1)
        self.assertEqual(len(self.detail(cid)['messages']), 2)

    def test_existing_conversations_migrate_to_permanent_without_message_loss(self):
        cid = self.create(False)
        with patch.object(chat, 'generate_reply', return_value='Existing reply'):
            self.client.post(f'/chat/conversations/{cid}/messages', json=self.message('An existing conversation'))
        messages = self.detail(cid)['messages']
        with closing(database.get_connection()) as connection, connection:
            connection.execute('DROP INDEX idx_conversations_history')
            connection.execute('DROP INDEX idx_temporary_cleanup')
            connection.execute('ALTER TABLE conversations DROP COLUMN is_temporary')
        database.initialize_database()
        self.assertFalse(self.detail(cid)['is_temporary'])
        self.assertEqual(self.detail(cid)['messages'], messages)
        self.assertEqual(self.client.get('/chat/conversations').json()[0]['id'], cid)

    def test_missing_promotion_is_404_and_permanent_creation_remains_default(self):
        self.assertEqual(self.client.post(f'/chat/conversations/{uuid4()}/promote').status_code, 404)
        response = self.client.post('/chat/conversations', json={'client_conversation_id': str(uuid4())})
        self.assertFalse(response.json()['is_temporary'])
