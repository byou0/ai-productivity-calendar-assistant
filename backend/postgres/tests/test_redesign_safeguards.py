"""Redesign regression gates using temporary SQLite and fixed clocks; no providers."""
from contextlib import closing
from datetime import datetime, timezone
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import database
from backend.ai import write_tools
from backend.repositories import items
from backend.schemas import ItemCreate
from backend.chat_schemas import MessageCreate
from backend.repositories import conversations
from backend.services import actions
from backend.services import chat
from backend.postgres.tests import test_priority_workflow as fixtures


class RedesignSafeguards(unittest.TestCase):
    setUp = fixtures.PriorityWorkflowTests.setUp
    turn = fixtures.PriorityWorkflowTests.turn
    args = fixtures.PriorityWorkflowTests.args

    def test_scratchpad_multi_turn_save_retry_and_clear_preserve_resources_without_chat_history(self):
        cid = str(uuid4())
        conversations.create_conversation(cid, True)
        calls = []

        def reply(history, timezone, received_at, execute):
            calls.append(execute.source)
            if len(calls) == 2:
                arguments = {'action_key': 'scratchpad-save', 'scope': 'specific', 'assumptions': [],
                             'section_origin': 'explicit', 'item': {'title': 'Scratchpad saved task', 'type': 'task', 'section': 'in_focus'}}
                result = actions.stage(current[0], 'create_item', json.dumps(arguments))
                self.assertTrue(result['ok'], result)
                execute.finalize()
            return 'Synthetic discussion' if len(calls) == 1 else 'Saved the requested task'

        with patch('backend.services.chat.generate_reply', side_effect=reply):
            first = MessageCreate(client_message_id=uuid4(), text='Maybe discuss my assignment.', source='quick_capture', timezone='UTC')
            current = conversations.claim_submission(cid, first)
            chat.process_claim(*current)
            second = MessageCreate(client_message_id=uuid4(), text='Save a task now.', source='quick_capture', timezone='UTC')
            current = conversations.claim_submission(cid, second)
            chat.process_claim(*current)
            # Same submission identity acknowledges the saved turn, never replays.
            chat.process_claim(*conversations.claim_submission(cid, second))
        self.assertEqual(calls, ['quick_capture', 'quick_capture'])
        self.assertEqual(len(conversations.get_conversation(cid)['messages']), 4)
        self.assertNotIn(cid, [row['id'] for row in conversations.list_conversations()])
        with closing(database.get_connection()) as conn:
            saved = conn.execute("SELECT id FROM items WHERE title='Scratchpad saved task'").fetchall()
        self.assertEqual(len(saved), 1)
        conversations.retire_conversation(cid)
        conversations.cleanup_temporary()
        self.assertEqual(items.get_item(saved[0]['id'])['title'], 'Scratchpad saved task')

    def test_seven_day_transition_is_derived_without_changing_revision_or_manual_pin(self):
        automatic=items.create_item(ItemCreate(title='Boundary fixture',type='task',section='in_focus',section_mode='automatic',due_date='2026-12-19'))
        manual=items.create_item(ItemCreate(title='Manual pin',type='task',section='on_horizon',section_mode='manual',due_date='2026-12-18'))
        with patch('backend.organization.now',return_value=datetime(2026,12,11,17,tzinfo=timezone.utc)),patch.dict('os.environ',{'UPCOMING_WINDOW_DAYS':'7'}):
            self.assertEqual(items.get_item(automatic['id'],'America/New_York')['section'],'on_horizon')
        with patch('backend.organization.now',return_value=datetime(2026,12,12,17,tzinfo=timezone.utc)),patch.dict('os.environ',{'UPCOMING_WINDOW_DAYS':'7'}):
            saved=items.get_item(automatic['id'],'America/New_York')
            self.assertEqual(saved['section'],'in_focus');self.assertEqual(saved['revision'],automatic['revision'])
            self.assertEqual(items.get_item(manual['id'],'America/New_York')['section'],'on_horizon')

    def test_ai_deletion_not_advertised_or_staged_and_legacy_pending_delete_cannot_execute(self):
        self.assertNotIn('delete_item',write_tools.MODELS)
        self.assertNotIn('delete_item',[tool['name'] for tool in write_tools.definitions()])
        turn=self.turn()
        self.assertFalse(actions.stage(turn,'delete_item',json.dumps(self.args()))['ok'])
        result=actions.stage(turn,'update_item',json.dumps(self.args(priority_origin='explicit')))
        self.assertTrue(result['ok'],result)
        with closing(database.get_connection()) as conn,conn:
            conn.execute("UPDATE agent_actions SET operation='delete_item' WHERE turn_id=?",(turn['id'],))
            row=dict(conn.execute('SELECT * FROM agent_actions WHERE turn_id=?',(turn['id'],)).fetchone())
            outcomes=actions.execute_rows(conn,turn,[row])
            self.assertEqual(outcomes[0]['status'],'failed')
            self.assertIsNotNone(conn.execute('SELECT id FROM items WHERE id=?',(self.item['id'],)).fetchone())

    def test_failed_receipt_retains_the_calendar_target_name(self):
        row={'id':'failed-event','turn_id':'synthetic-turn','operation':'create_calendar_event','status':'failed',
            'arguments':json.dumps({'event':{'title':'Bench booking'}}),
            'result':json.dumps({'summary':'Calendar action did not complete','error':{'message':'Provider unavailable'}})}
        self.assertIn('Bench booking',actions.action_block(row)['summary'])
        row['result']=json.dumps({'summary':None})
        self.assertEqual(actions.action_block(row)['summary'],'Failed: Bench booking')

    def test_temporary_pending_archive_review_survives_explicit_promotion(self):
        cid=str(uuid4())
        conversations.create_conversation(cid,True)
        turn=conversations.claim_submission(cid,MessageCreate(client_message_id=uuid4(),text='Archive this task after review.',timezone='America/New_York',source='quick_capture'))[0]
        args=self.args(scope='high_impact',changes=[{'field':'archived','value':True}])
        self.assertTrue(actions.stage(turn,'update_item',json.dumps(args))['ok'])
        result=actions.finalize(turn)
        interaction=result['interaction']
        conversations.finish_turn(turn,{'schema_version':'1.0','conversation_id':cid,'turn_id':turn['id'],
            'message_id':turn['assistant_message_id'],'blocks':actions.blocks(turn)},'')
        before=conversations.get_conversation(cid)['messages']
        conversations.promote_conversation(cid)
        self.assertEqual(before,conversations.get_conversation(cid)['messages'])
        confirm=next(control for control in interaction['controls'] if control['kind']=='confirm')
        answer=conversations.claim_submission(cid,MessageCreate(client_message_id=uuid4(),text='Confirm',timezone='America/New_York',source='chat',interaction_id=interaction['interaction_id'],control_id=confirm['id']))[0]
        self.assertTrue(actions.consume_selection(answer)['ok'])
        self.assertIsNotNone(items.get_item(self.item['id'])['archived_at'])
