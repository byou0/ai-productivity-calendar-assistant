"""Explicit AI priority edits use existing validation, journals and Undo."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError
from backend import database
from backend.ai import write_tools, read_tools
from backend.ai.instructions import INSTRUCTIONS
from backend.chat_schemas import MessageCreate
from backend.repositories import conversations, items
from backend.schemas import ItemCreate
from backend.services import actions, undo


class PriorityWorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict('os.environ', {'DATABASE_URL':''}))
        self.enterContext(patch.object(database, 'DATABASE_PATH', Path(folder)/'priority.sqlite3'))
        database.initialize_database()
        self.cid = str(uuid4())
        conversations.create_conversation(self.cid)
        self.item = items.create_item(ItemCreate(title='Inspect calipers', section='in_focus', section_mode='manual', due_date='2026-12-22'))

    def args(self, value='urgent', **extra):
        return {'action_key':'set_priority', 'scope':'specific', 'assumptions':[],
            'item_id':self.item['id'], 'expected_revision':self.item['revision'],
            'section_origin':'default', 'changes':[{'field':'priority','value':value}], **extra}

    def turn(self):
        return conversations.claim_submission(self.cid, MessageCreate(client_message_id=uuid4(),
            text='Mark Inspect calipers urgent.', timezone='America/New_York'))[0]

    def test_explicit_priority_is_required_and_values_are_validated(self):
        with self.assertRaises(ValidationError):
            write_tools.UpdateItem.model_validate(self.args())
        for value in ('low', 'normal', 'high', 'urgent'):
            self.assertEqual(write_tools.UpdateItem.model_validate(self.args(value, priority_origin='explicit')).changes[0].value, value)
        for value in (None, True, 'critical', 'HIGH'):
            with self.assertRaises(ValidationError):
                write_tools.UpdateItem.model_validate(self.args(value, priority_origin='explicit'))
        with self.assertRaises(ValidationError):
            write_tools.AgentItemCreate.model_validate({'title':'Inferred priority', 'priority':'urgent'})

    def test_priority_edit_journals_retries_and_undo_without_moving_or_rescheduling(self):
        turn = self.turn()
        args = self.args(priority_origin='explicit')
        result = actions.stage(turn, 'update_item', json.dumps(args))
        self.assertTrue(result['ok'], result)
        self.assertTrue(actions.stage(turn, 'update_item', json.dumps(args))['ok'])
        actions.finalize(turn)
        with closing(database.get_connection()) as conn:
            saved = dict(conn.execute('SELECT * FROM items WHERE id=?', (self.item['id'],)).fetchone())
            journal = conn.execute('SELECT * FROM agent_actions WHERE turn_id=?', (turn['id'],)).fetchall()
        self.assertEqual(saved['priority'], 'urgent')
        for key in ('id', 'section', 'section_mode', 'due_date'):
            self.assertEqual(saved[key], self.item[key])
        self.assertEqual(len(journal), 1)
        snapshot = json.loads(journal[0]['result'])
        self.assertEqual(snapshot['before']['priority'], 'normal')
        self.assertEqual(snapshot['after']['priority'], 'urgent')
        conversations.finish_turn(turn, {'schema_version':'1.0', 'conversation_id':self.cid,
            'turn_id':turn['id'], 'message_id':turn['assistant_message_id'], 'blocks':actions.blocks(turn)}, '')
        undo.undo(self.cid, str(uuid4()), action_id=journal[0]['id'])
        with closing(database.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT priority FROM items WHERE id=?', (self.item['id'],)).fetchone()[0], 'normal')

    def test_recommendation_policy_preserves_user_control_and_deadlines(self):
        self.assertIn('Do not change priority while recommending work', INSTRUCTIONS)
        self.assertIn('Do not claim complete coverage from a bounded page', INSTRUCTIONS)

    def test_recommendation_reads_include_priority_without_mutation(self):
        result = read_tools.execute('get_item', json.dumps({'item_id':self.item['id']}), 'America/New_York')
        self.assertTrue(result['ok'])
        self.assertEqual(result['data']['priority'], 'normal')
        with closing(database.get_connection()) as conn:
            saved = dict(conn.execute('SELECT * FROM items WHERE id=?', (self.item['id'],)).fetchone())
        self.assertEqual(saved['priority'], 'normal')
        self.assertEqual(saved['revision'], self.item['revision'])


if __name__ == '__main__':
    unittest.main()
