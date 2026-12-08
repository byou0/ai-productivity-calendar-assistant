"""SQLite integration tests with controlled clocks and isolated databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from backend import database
from backend.chat_schemas import MessageCreate, AssistantTurn, TextBlock
from backend.repositories import conversations as repo
from backend.services import actions, undo


class TemporaryLifecycleTests(TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict('os.environ', {'DATABASE_URL': ''}))
        self.enterContext(patch.object(database, 'DATABASE_PATH', Path(temp)/'isolated.sqlite3'))
        database.initialize_database()
        self.clock = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        self.enterContext(patch.object(repo, 'now', side_effect=lambda: self.clock.isoformat()))
        self.cid = str(uuid4())
        repo.create_conversation(self.cid, True)

    def message(self):
        return MessageCreate(client_message_id=uuid4(), text='Synthetic thought', timezone='UTC', source='quick_capture')

    def finish(self, turn):
        envelope = AssistantTurn(conversation_id=self.cid, turn_id=turn['id'], message_id=turn['assistant_message_id'], blocks=[TextBlock(text='Saved')])
        repo.finish_turn(turn, envelope.model_dump(mode='json'), 'Saved')

    def test_exact_boundary_and_promotion(self):
        self.clock += timedelta(hours=24)
        for call in (lambda: repo.get_conversation(self.cid), lambda: repo.promote_conversation(self.cid),
                     lambda: repo.claim_submission(self.cid, self.message()),
                     lambda: undo.undo(self.cid, str(uuid4()), turn_id=str(uuid4()))):
            with self.assertRaises(repo.ChatConflict) as failure: call()
            self.assertEqual(failure.exception.code, 'conversation_expired')
        self.assertEqual(repo.cleanup_temporary(), 1)
        self.assertEqual(repo.cleanup_temporary(), 0)
        with self.assertRaises(repo.ChatConflict): repo.create_conversation(self.cid, True)

    def test_expiration_is_elapsed_hours_across_daylight_saving(self):
        from zoneinfo import ZoneInfo
        from backend.services.conversation_lifecycle import ended
        zone=ZoneInfo('America/New_York')
        row={'is_temporary':True,'retired_at':None,'history_deleted_at':None,
             'last_user_activity_at':datetime(2026,3,7,12,tzinfo=zone),'created_at':repo.now()}
        self.assertFalse(ended(row,datetime(2026,3,8,12,tzinfo=zone)))
        self.assertTrue(ended(row,datetime(2026,3,8,13,tzinfo=zone)))

    def test_user_activity_extends_but_reads_and_completion_do_not(self):
        self.clock += timedelta(hours=23)
        turn, _ = repo.claim_submission(self.cid, self.message())
        self.finish(turn)
        self.clock += timedelta(hours=23)
        repo.get_conversation(self.cid)
        self.clock += timedelta(hours=1)
        with self.assertRaises(repo.ChatConflict): repo.get_conversation(self.cid)

    def test_retry_does_not_extend_expiration(self):
        turn, _ = repo.claim_submission(self.cid, self.message())
        envelope = repo.error_envelope(turn, 'provider_error', 'Synthetic failure')
        repo.finish_turn(turn, envelope)
        self.clock += timedelta(hours=23)
        retry, _ = repo.claim_retry(self.cid, turn['id'], str(uuid4()))
        self.finish(retry)
        self.clock += timedelta(hours=1)
        with self.assertRaises(repo.ChatConflict): repo.claim_retry(self.cid, turn['id'], str(uuid4()))

    def test_retirement_cancels_interactions_preserves_resources(self):
        turn, _ = repo.claim_submission(self.cid, self.message())
        self.finish(turn)
        with closing(database.get_connection()) as c, c:
            c.execute("INSERT INTO captures(text,created_at) VALUES('Preserved original',?)", (repo.now(),))
            c.execute("INSERT INTO items(title,type,section,created_at,updated_at) VALUES('Preserved item','note','inbox',?,?)", (repo.now(),repo.now()))
            c.execute("INSERT INTO items(title,type,section,created_at,updated_at,capture_id) VALUES('Preserved task','task','in_focus',?,?,1)", (repo.now(),repo.now()))
            c.execute("INSERT INTO agent_actions(id,turn_id,action_key,operation,arguments,attempt,status,created_at) VALUES(?,?,?,'create_item','{}',1,'succeeded',?)", (str(uuid4()),turn['id'],'creation',repo.now()))
            c.execute("INSERT INTO agent_interactions(id,conversation_id,turn_id,kind,status,question,payload,created_at) VALUES(?,?,?,'clarification','pending','Question','{}',?)", (str(uuid4()),self.cid,turn['id'],repo.now()))
        repo.retire_conversation(self.cid)
        repo.retire_conversation(self.cid)
        with closing(database.get_connection()) as c, c:
            self.assertEqual(c.execute('SELECT status FROM agent_interactions').fetchone()[0], 'cancelled')
        self.assertEqual(repo.cleanup_temporary(), 1)
        with closing(database.get_connection()) as c, c:
            self.assertEqual(c.execute('SELECT count(*) FROM items').fetchone()[0], 2)
            self.assertEqual(c.execute('SELECT count(*) FROM captures').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT count(*) FROM chat_messages').fetchone()[0], 0)
            self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_active_processing_finishes_after_boundary(self):
        self.clock += timedelta(hours=23, minutes=59)
        turn, _ = repo.claim_submission(self.cid, self.message())
        # Simulate reaching the expiration boundary while a renewed worker lease is valid.
        self.clock += timedelta(hours=24)
        with closing(database.get_connection()) as c, c:
            c.execute('UPDATE chat_turns SET lease_expires_at=? WHERE id=?', ((self.clock+timedelta(minutes=1)).isoformat(),turn['id']))
        self.assertEqual(repo.cleanup_temporary(), 0)
        # Read-only restoration can observe an accepted, still-leased turn.
        self.assertEqual(repo.get_conversation(self.cid)['messages'][-1]['status'], 'processing')
        with self.assertRaises(repo.ChatConflict): repo.claim_submission(self.cid, self.message())
        with patch.object(actions, 'now', side_effect=lambda: self.clock.isoformat()):
            with closing(database.get_connection()) as c, c: actions.current_turn(c, turn)
        with self.assertRaises(repo.ChatConflict): repo.retire_conversation(self.cid)
        self.finish(turn)
        with self.assertRaises(repo.ChatConflict): repo.get_conversation(self.cid)
        self.assertEqual(repo.cleanup_temporary(), 1)

    def test_historical_rows_never_automatically_purged(self):
        with closing(database.get_connection()) as c, c:
            c.execute('UPDATE conversations SET temporary_managed=0 WHERE id=?',(self.cid,))
        self.clock += timedelta(days=100)
        database.initialize_database()
        self.assertEqual(repo.cleanup_temporary(), 0)
        with closing(database.get_connection()) as c, c:
            self.assertIsNone(c.execute('SELECT history_deleted_at FROM conversations').fetchone()[0])

    def test_promoted_permanent_conversation_survives(self):
        repo.promote_conversation(self.cid)
        repo.retire_conversation(self.cid)
        self.clock += timedelta(days=100)
        self.assertEqual(repo.cleanup_temporary(), 0)
        self.assertFalse(repo.get_conversation(self.cid)['is_temporary'])

    def test_two_cleanup_processes_and_promotion_are_serialized(self):
        self.clock += timedelta(days=2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sum(executor.map(lambda _: repo.cleanup_temporary(), range(2))), 1)
        with self.assertRaises(repo.ChatConflict): repo.promote_conversation(self.cid)

    def test_retired_worker_cannot_mutate(self):
        turn, _ = repo.claim_submission(self.cid, self.message())
        self.finish(turn)
        repo.retire_conversation(self.cid)
        with closing(database.get_connection()) as c, c:
            with self.assertRaises(repo.ChatConflict): actions.current_turn(c, turn)

    def test_http_expiration_blocks_pending_controls_retry_edit_and_undo(self):
        from fastapi.testclient import TestClient
        from backend.main import app
        with patch.dict('os.environ', {'CHAT_CLEANUP_ENABLED':'0','NOTIFICATIONS_SCHEDULER_ENABLED':'0'}), TestClient(app) as client:
            turn,_ = repo.claim_submission(self.cid,self.message())
            self.finish(turn)
            interaction_id=str(uuid4())
            control_id=str(uuid4())
            with closing(database.get_connection()) as c,c:
                c.execute("INSERT INTO agent_interactions(id,conversation_id,turn_id,kind,status,question,payload,created_at) VALUES(?,?,?,'clarification','pending','Synthetic question','{}',?)", (interaction_id,self.cid,turn['id'],repo.now()))
            self.clock += timedelta(hours=24)
            url=f'/chat/conversations/{self.cid}'
            for path,body in [('/messages',{'client_message_id':str(uuid4()),'text':'Answer','timezone':'UTC','interaction_id':interaction_id,'control_id':control_id}),
                              (f"/turns/{turn['id']}/retry",{'retry_request_id':str(uuid4())}),
                              (f"/turns/{turn['id']}/undo",{'request_id':str(uuid4())}),
                              (f"/messages/{turn['user_message_id']}/edit",{'request_id':str(uuid4()),'text':'Changed','expected_attempt':1})]:
                response=client.post(url+path,json=body)
                self.assertEqual(response.status_code,409,response.text)
                self.assertEqual(response.json()['detail']['code'],'conversation_expired')
            with closing(database.get_connection()) as c:
                self.assertEqual(c.execute('SELECT count(*) FROM chat_turns').fetchone()[0],1)

    def test_blocked_external_work_does_not_starve_other_expired_captures(self):
        turn,_=repo.claim_submission(self.cid,self.message())
        self.finish(turn)
        with closing(database.get_connection()) as c,c:
            c.execute("INSERT INTO agent_actions(id,turn_id,action_key,operation,arguments,attempt,status,created_at) VALUES(?,?,?,'create_calendar_event','{}',1,'executing',?)", (str(uuid4()),turn['id'],'external',repo.now()))
        second=str(uuid4())
        repo.create_conversation(second,True)
        self.clock += timedelta(days=2)
        self.assertEqual(repo.cleanup_temporary(limit=1),1)
        with closing(database.get_connection()) as c:
            self.assertIsNone(c.execute('SELECT history_deleted_at FROM conversations WHERE id=?',(self.cid,)).fetchone()[0])
            self.assertIsNotNone(c.execute('SELECT history_deleted_at FROM conversations WHERE id=?',(second,)).fetchone()[0])
