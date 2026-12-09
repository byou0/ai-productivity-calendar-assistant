"""SQLite approval compatibility using temporary files and mocked Calendar services."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from backend import database
from backend.ai import calendar_tools
from backend.chat_schemas import MessageCreate
from backend.repositories import conversations
from backend.services import actions


class SQLiteApprovalTests(TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict('os.environ',{'DATABASE_URL':''}))
        self.enterContext(patch.object(database,'DATABASE_PATH',Path(folder)/'approval.sqlite3'))
        database.initialize_database()
        with closing(database.get_connection()) as conn,conn:
            conn.execute("INSERT INTO calendar_accounts(id,generation) VALUES('synthetic','qa-generation')")
        self.cid=str(uuid4());conversations.create_conversation(self.cid)
        self.enterContext(patch.object(calendar_tools,'account_id',return_value='synthetic'))
        self.enterContext(patch.object(calendar_tools.calendar_auth,'status',return_value={'connected':True}))
        self.enterContext(patch.object(calendar_tools.calendar_repository,'account',return_value={'generation':'qa-generation'}))
        self.enterContext(patch.object(calendar_tools.calendar_service,'resolve_calendar',return_value='qa-calendar'))
        self.event={'id':'qa-event','title':'Beta QA meeting','etag':'"v1"','calendar_id':'qa-calendar',
            'start':{'dateTime':'2026-12-18T14:00:00-05:00'},'end':{'dateTime':'2026-12-18T15:00:00-05:00'}}
        self.enterContext(patch.object(calendar_tools.calendar_service,'get_event',return_value=self.event))
        self.enterContext(patch('backend.services.calendar_conflicts.gate',return_value=True))
        self.write=self.enterContext(patch.object(calendar_tools.calendar_service,'write',return_value=self.event))

    def turn(self,text='Draft an event. Show it for approval first.',**extra):
        return conversations.claim_submission(self.cid,MessageCreate(client_message_id=uuid4(),text=text,timezone='America/New_York',**extra))[0]

    def finish(self,turn):
        conversations.finish_turn(turn,{'schema_version':'1.0','conversation_id':self.cid,'turn_id':turn['id'],'message_id':turn['assistant_message_id'],'blocks':actions.blocks(turn)},'')

    def propose(self,operation):
        turn=self.turn();args={'action_key':operation,'scope':'specific','assumptions':[],'calendar_id':None}
        if operation=='create_calendar_event':args['event']={'title':'QA event','start':{'date':'2026-12-18'},'end':{'date':'2026-12-19'}}
        else:
            args.update(event_id='qa-event',expected_etag='"v1"')
            if operation=='update_calendar_event':args['changes']=[{'field':'location','value':'QA room'}]
        self.assertTrue(actions.stage(turn,operation,json.dumps(args))['ok'])
        result=actions.finalize(turn);self.write.assert_not_called();self.finish(turn)
        return result['interaction']

    def test_create_edit_delete_require_persisted_approval_and_do_not_replay(self):
        for operation in ('create_calendar_event','update_calendar_event','delete_calendar_event'):
            self.write.reset_mock();question=self.propose(operation)
            confirm=next(c for c in question['controls'] if c['kind']=='confirm')
            turn=self.turn('Confirm',interaction_id=question['interaction_id'],control_id=confirm['id'])
            result=actions.consume_selection(turn);self.assertTrue(result['ok'],result)
            calendar_tools.execute_pending(turn);self.finish(turn);self.write.assert_called_once()
            turn=self.turn('Confirm',interaction_id=question['interaction_id'],control_id=confirm['id'])
            actions.consume_selection(turn);calendar_tools.execute_pending(turn);self.finish(turn)
            self.write.assert_called_once()

    def test_natural_confirmation_is_not_calendar_authorization(self):
        question=self.propose('create_calendar_event')
        from backend.ai.write_tools import Resolve
        turn=self.turn('Confirm');result=actions.resolve(turn,Resolve(interaction_id=question['interaction_id'],decision='confirm',selected_item_id=None,selected_reminder_id=None))
        self.assertFalse(result['ok']);calendar_tools.execute_pending(turn);self.write.assert_not_called()

    def test_changed_calendar_needs_new_approval(self):
        question=self.propose('create_calendar_event')
        with closing(database.get_connection()) as conn,conn:
            row=conn.execute('SELECT id,arguments FROM agent_actions').fetchone()
            args=json.loads(row['arguments']);args['calendar_id']='other-calendar'
            conn.execute('UPDATE agent_actions SET arguments=? WHERE id=?',(json.dumps(args),row['id']))
        confirm=next(c for c in question['controls'] if c['kind']=='confirm')
        turn=self.turn('Confirm',interaction_id=question['interaction_id'],control_id=confirm['id'])
        result=actions.consume_selection(turn);self.assertEqual(result['error']['code'],'stale_proposal')
        calendar_tools.execute_pending(turn);self.write.assert_not_called()

    def test_read_only_task_proposal_waits_but_normal_capture_stays_fast(self):
        for text,preview in [('Read only: draft a task for review.',True),('Create a task called Draft history essay outline.',False)]:
            turn=self.turn(text)
            result=actions.stage(turn,'create_item',json.dumps({'action_key':'task','scope':'specific','assumptions':[],
                'section_origin':'explicit','item':{'title':'Draft history essay outline','type':'task','section':'in_focus'}}))
            self.assertTrue(result['ok'],result)
            outcome=actions.finalize(turn)
            self.assertEqual(outcome['actions'][0]['status'],'pending_confirmation' if preview else 'succeeded')
            self.finish(turn)
