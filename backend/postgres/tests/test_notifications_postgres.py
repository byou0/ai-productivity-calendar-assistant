"""Notification integration with real restricted PostgreSQL and synthetic owners."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
import os
import unittest
from unittest.mock import patch
from uuid import uuid4
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from backend.postgres.tests import test_postgres as local
from backend.postgres.tests.chat_checks import ChatChecks
from backend.postgres.tests.calendar_checks import CalendarChecks
from backend.postgres.tests.calendar_checks import EVENT
from backend.postgres import notifications,maintenance
from backend.postgres.database import owned_transaction
from backend.services.calendar_errors import CalendarFailure


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'),'Disposable LOCAL PostgreSQL required, never Supabase.')
class NotificationPostgresTests(unittest.TestCase):
    dispatch=None
    conversation=ChatChecks.conversation
    message=ChatChecks.message
    plan=ChatChecks.plan
    planned=ChatChecks.planned
    confirm=ChatChecks.confirm
    calendar_setup=CalendarChecks.calendar_setup
    connect_google=CalendarChecks.connect_google
    create_google=CalendarChecks.create_google
    headers=CalendarChecks.headers

    @classmethod
    def setUpClass(cls):
        local.PostgresTests.setUpClass.__func__(cls)
        cls.notification_role=cls.name+'_notifications'
        with psycopg.connect(cls.migration_url,autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS NOINHERIT').format(sql.Identifier(cls.notification_role),sql.Literal(cls.password)))
            conn.execute(sql.SQL('GRANT USAGE ON SCHEMA app TO {}').format(sql.Identifier(cls.notification_role)))
            conn.execute(sql.SQL('GRANT EXECUTE ON FUNCTION app.claim_notification_work(uuid) TO {}').format(sql.Identifier(cls.notification_role)))
        cls.dispatch=ConnectionPool(make_conninfo(cls.migration_url,user=cls.notification_role,password=cls.password),min_size=1,max_size=3,kwargs={'autocommit':True,'row_factory':dict_row})
        cls.dispatch.wait();maintenance.check_identity(cls.dispatch,('app.claim_notification_work(uuid)',))

    @classmethod
    def cleanup(cls):
        if cls.dispatch: cls.dispatch.close()
        local.PostgresTests.cleanup.__func__(cls)
        if getattr(cls,'notification_role',None):
            with psycopg.connect(cls.admin,autocommit=True) as conn: conn.execute(sql.SQL('DROP ROLE IF EXISTS {}').format(sql.Identifier(cls.notification_role)))

    def setUp(self):
        local.PostgresTests.setUp(self)
        self.clock=datetime.now(timezone.utc)
        self.enterContext(patch('backend.postgres.notifications.now',side_effect=lambda:self.clock))
        self.enterContext(patch('backend.recurrence.now',side_effect=lambda:self.clock))
        self.enterContext(patch('backend.database.get_connection',side_effect=AssertionError('No SQLite notification fallback.')))
        self.real_event_source=notifications.event_source
        self.enterContext(patch('backend.postgres.notifications.event_source',side_effect=CalendarFailure(503,'synthetic_unavailable','Mocked Calendar unavailable.',True)))

    def item(self,**fields):
        result=self.client.post('/items',headers=self.headers_a,json={'title':'Synthetic deadline','type':'task',**fields})
        self.assertEqual(result.status_code,201,result.text);return result.json()

    def rule(self,item,**timing):
        body={'source_kind':'item','source_id':str(item['id']),'expected_revision':item['revision'],'request_id':str(uuid4()),'enabled':True,'timezone':'UTC',**timing}
        result=self.client.post('/notifications/rules',headers=self.headers_a,json=body)
        self.assertEqual(result.status_code,201,result.text);return result.json(),body

    def claim(self):
        for _ in range(20):
            token=uuid4()
            with self.dispatch.connection() as conn: owners=[r['claimed_owner'] for r in conn.execute('SELECT * FROM app.claim_notification_work(%s)',(token,))]
            if self.a.id in owners:
                with owned_transaction(self.pool,self.a) as conn:
                    conn.execute("UPDATE app.notification_worker_leases SET expires_at=%s WHERE owner_id=%s AND name='notifications'",(self.clock+timedelta(minutes=5),self.a.id))
                return str(token)
        raise AssertionError('Synthetic owner was not dispatched.')

    def process(self):
        token=self.claim()
        try: return notifications.process(self.pool,self.a,token)
        finally:
            with owned_transaction(self.pool,self.a) as conn:
                conn.execute("UPDATE app.notification_worker_leases SET expires_at=clock_timestamp()-interval '1 second' WHERE owner_id=%s AND name='notifications' AND owner=%s",(self.a.id,token))

    def inbox(self): return self.client.get('/notifications',headers=self.headers_a).json()

    def test_saved_rule_next_time_survives_reload_and_disable(self):
        deadline=(self.clock+timedelta(days=2)).replace(microsecond=0)
        item=self.item(due_at=deadline.isoformat())
        rule,_=self.rule(item,offset_minutes=30)
        for _ in range(2):
            result=self.client.get('/notifications/rules',headers=self.headers_a).json()['records'][0]
            scheduled=datetime.fromisoformat(result['next_scheduled_at'])
            self.assertEqual(scheduled,deadline-timedelta(minutes=30))
            self.assertEqual(result['timing']['offset_minutes'],30)
        response=self.client.patch('/notifications/rules/'+rule['id'],headers=self.headers_a,json={**rule['timing'],'enabled':False,'expected_revision':rule['revision']})
        self.assertEqual(response.status_code,200,response.text)
        self.assertIsNone(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'][0]['next_scheduled_at'])

    def test_rule_creation_delivery_read_dismiss_dedup_and_isolation(self):
        self.assertEqual(self.client.get('/notifications').status_code,401)
        task=self.item(due_at=(self.clock-timedelta(minutes=1)).isoformat())
        rule,body=self.rule(task)
        self.assertEqual(self.client.post('/notifications/rules',headers=self.headers_a,json=body).json(),rule)
        self.assertEqual(self.process(),1);self.assertEqual(self.process(),0)
        row=self.inbox()['records'][0];self.assertEqual(self.inbox()['unread_count'],1)
        self.assertEqual(self.client.get('/notifications',headers=self.headers_b).json()['records'],[])
        for method,path,body in [('PATCH',f"/notifications/{row['id']}/read",{'read':True}),('DELETE',f"/notifications/{row['id']}",None),('GET',f"/notifications/{row['id']}/target",None),('PATCH',f"/notifications/rules/{rule['id']}",{'expected_revision':rule['revision'],'enabled':False})]:
            self.assertEqual(self.client.request(method,path,headers=self.headers_b,json=body).status_code,404)
        self.assertEqual(self.client.patch(f"/notifications/{row['id']}/read",headers=self.headers_a,json={'read':True}).status_code,204)
        self.assertEqual(self.inbox()['unread_count'],0)
        self.assertEqual(self.client.delete(f"/notifications/{row['id']}",headers=self.headers_a).status_code,204)
        self.assertEqual(self.process(),0);self.assertEqual(self.inbox()['records'],[])

    def test_create_with_optional_reminder_is_atomic_and_undated_rejected(self):
        self.item(due_date=(self.clock-timedelta(days=1)).date().isoformat(),notification={'enabled':True,'date_hour':9,'timezone':'America/New_York'})
        self.assertEqual(len(self.client.get('/notifications/rules',headers=self.headers_a).json()['records']),1)
        self.assertEqual(self.process(),1)
        invalid=self.client.post('/items',headers=self.headers_a,json={'title':'Not created','type':'task','notification':{'enabled':True}})
        self.assertEqual(invalid.status_code,409,invalid.text)
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)
        self.item(title='No reminder',due_date='2026-12-01')
        self.assertEqual(len(self.client.get('/notifications/rules',headers=self.headers_a).json()['records']),1)

    def test_rule_edit_disable_stale_revision_and_timezone(self):
        task=self.item(due_date='2026-03-08')
        rule,_=self.rule(task,date_hour=9,timezone='America/New_York')
        self.process();row=self.inbox()['records'][0]
        self.assertEqual(datetime.fromisoformat(row['scheduled_at'].replace('Z','+00:00')).hour,13)
        changed=self.client.patch('/notifications/rules/'+rule['id'],headers=self.headers_a,json={'expected_revision':rule['revision'],'date_hour':10})
        self.assertEqual(changed.status_code,200,changed.text)
        self.assertEqual(self.client.patch('/notifications/rules/'+rule['id'],headers=self.headers_a,json={'expected_revision':rule['revision'],'enabled':False}).status_code,409)
        disabled=self.client.patch('/notifications/rules/'+rule['id'],headers=self.headers_a,json={'expected_revision':changed.json()['revision'],'enabled':False})
        self.assertEqual(disabled.status_code,200);self.process();self.assertEqual(self.inbox()['records'],[])

    def test_browser_claims_are_persistent_and_concurrent(self):
        task=self.item(due_at=(self.clock-timedelta(minutes=1)).isoformat());self.rule(task);self.process()
        body={'device_id':str(uuid4()),'since':(self.clock-timedelta(minutes=2)).isoformat()}
        with ThreadPoolExecutor(max_workers=2) as threads:
            results=list(threads.map(lambda _:self.client.post('/notifications/browser-claims',headers=self.headers_a,json=body),range(2)))
        self.assertEqual(sum(len(r.json()['records']) for r in results),1)
        self.assertEqual(self.client.post('/notifications/browser-claims',headers=self.headers_a,json=body).json()['records'],[])
        self.assertEqual(self.client.post('/notifications/browser-claims',headers=self.headers_b,json=body).json()['records'],[])

    def test_worker_permissions_concurrent_claims_and_expired_fencing(self):
        task=self.item(due_at=(self.clock-timedelta(minutes=1)).isoformat());self.rule(task)
        with self.pool.connection() as conn:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege): conn.execute('SELECT * FROM app.claim_notification_work(%s)',(uuid4(),))
        with self.dispatch.connection() as conn:
            for query in ['SELECT * FROM app.items','DELETE FROM app.notifications','SELECT app.cleanup_temporary_conversations()']:
                with self.assertRaises(psycopg.errors.InsufficientPrivilege): conn.execute(query)
        def claim(_):
            token=uuid4()
            with self.dispatch.connection() as conn: return {r['claimed_owner'] for r in conn.execute('SELECT * FROM app.claim_notification_work(%s)',(token,))}
        with ThreadPoolExecutor(max_workers=2) as threads: a,b=list(threads.map(claim,range(2)))
        self.assertFalse(a & b)
        self.assertEqual(notifications.process(self.pool,self.a,'stale-worker'),0)

    def test_restart_recovery_and_saved_reminder_auto_rule(self):
        item=self.item()
        response=self.client.post(f"/items/{item['id']}/reminders",headers=self.headers_a,json={'remind_date':(self.clock-timedelta(days=1)).date().isoformat(),'timezone':'UTC'})
        self.assertEqual(response.status_code,201,response.text)
        token=self.claim()
        with owned_transaction(self.pool,self.a) as conn: conn.execute("UPDATE app.notification_worker_leases SET expires_at=clock_timestamp()-interval '1 second' WHERE owner_id=%s",(self.a.id,))
        self.assertEqual(notifications.process(self.pool,self.a,token),0)
        self.assertEqual(self.process(),1);self.assertEqual(self.process(),0)

    def test_routines_pause_resume_and_passive_rejection(self):
        day=(self.clock-timedelta(days=1)).date().isoformat()
        routine=self.client.post('/routines',headers=self.headers_a,json={'title':'Daily exercise','schedule':{'frequency':'daily','start_date':day,'scheduled_time':'00:00','timezone':'UTC'},'notification':{'enabled':True,'timezone':'UTC'}})
        self.assertEqual(routine.status_code,201,routine.text)
        self.assertGreaterEqual(self.process(),1)
        row=routine.json();paused=self.client.patch(f"/routines/{row['id']}",headers=self.headers_a,json={'expected_revision':row['revision'],'paused':True})
        self.assertEqual(paused.status_code,200,paused.text);self.process();self.assertEqual(self.inbox()['records'],[])
        self.assertEqual(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'][0]['last_error'],'source_inactive')
        resumed=self.client.patch(f"/routines/{row['id']}",headers=self.headers_a,json={'expected_revision':paused.json()['revision'],'paused':False})
        self.assertEqual(resumed.status_code,200);self.process()
        # Resuming follows the existing recurrence engine's new active version;
        # it must schedule the next occurrence, not resurrect a paused occurrence.
        with owned_transaction(self.pool,self.a) as conn:
            self.assertTrue(conn.execute("SELECT 1 FROM app.notifications WHERE owner_id=%s AND status='scheduled'",(self.a.id,)).fetchone())
        passive=self.client.post('/routines',headers=self.headers_a,json={'title':'No implicit schedule','notification':{'enabled':True}})
        self.assertEqual(passive.status_code,409,passive.text)

    def test_ai_confirmation_choices_and_undo_cancel_rule(self):
        cid,_,question,_=self.planned()
        aid=question['preview'][0]['action_id']
        control=next(c for c in question['controls'] if c['kind']=='confirm')
        response,_=self.message(cid,'Confirm',interaction_id=question['interaction_id'],control_id=control['id'],reminder_choices=[{'action_id':aid,'enabled':True,'date_hour':9,'timezone':'UTC'}])
        self.assertEqual(response.json()['status'],'succeeded',response.text)
        self.assertEqual(len(self.client.get('/notifications/rules',headers=self.headers_a).json()['records']),1)
        undo=self.client.post(f'/chat/conversations/{cid}/actions/{aid}/undo',headers=self.headers_a,json={'request_id':str(uuid4())})
        self.assertEqual(undo.status_code,200,undo.text)
        self.assertFalse(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'][0]['enabled'])
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])

    def test_failure_after_notification_insert_rolls_back_and_retry_delivers_once(self):
        item=self.item(due_at=(self.clock-timedelta(minutes=1)).isoformat());self.rule(item)
        from psycopg.types.json import Jsonb
        calls=0
        def fail_second(value):
            nonlocal calls
            calls+=1
            if calls==2: raise RuntimeError('Synthetic transaction failure')
            return Jsonb(value)
        with patch('backend.postgres.notifications.Jsonb',side_effect=fail_second):
            with self.assertRaises(RuntimeError): self.process()
        self.assertEqual(self.inbox()['records'],[])
        self.assertEqual(self.process(),1);self.assertEqual(self.process(),0)

    def test_early_recurring_completion_does_not_notify_the_completed_occurrence(self):
        day=(self.clock+timedelta(days=1)).date().isoformat()
        item=self.item(recurrence_schedule={'frequency':'daily','start_date':day,'timezone':'UTC'})
        self.rule(item)
        state=self.client.get(f"/items/{item['id']}/recurrence",headers=self.headers_a).json()
        occurrence=state['next_occurrence']
        result=self.client.post(f"/items/{item['id']}/recurrence/occurrences",headers=self.headers_a,json={
            'request_id':str(uuid4()),'expected_revision':item['revision'],'rule_id':occurrence['rule_id'],
            'occurrence_date':occurrence['occurrence_date'],'status':'completed'})
        self.assertEqual(result.status_code,200,result.text);self.assertEqual(self.process(),0)
        with owned_transaction(self.pool,self.a) as conn:
            dates=[row['target'].get('occurrence_date') for row in conn.execute("SELECT target FROM app.notifications WHERE owner_id=%s AND status='scheduled'",(self.a.id,))]
            self.assertNotIn(day,dates);self.assertEqual(len(dates),1)

    def test_calendar_retry_reschedule_delete_and_google_alert_exclusion(self):
        self.calendar_setup();base,_=self.connect_google();event=self.create_google(base)
        body={'source_kind':'calendar_event','source_id':event['id'],'calendar_id':event['calendar_id'],'expected_revision':event['etag'],
              'request_id':str(uuid4()),'enabled':True,'timezone':'America/New_York','offset_minutes':40320}
        created=self.client.post('/notifications/rules',headers=self.headers_a,json=body)
        self.assertEqual(created.status_code,201,created.text)
        self.assertEqual(self.process(),0) # Synthetic provider outage, retained for retry.
        self.clock+=timedelta(seconds=61)
        with patch('backend.postgres.notifications.event_source',side_effect=self.real_event_source):
            self.assertEqual(self.process(),1)
            changed=self.client.patch(base+'/events/'+event['id'],headers={**self.headers(),'Idempotency-Key':str(uuid4()),'If-Match':event['etag']},json={
                'start':{'date_time':'2027-12-08T15:00:00-05:00','timezone':'America/New_York'},
                'end':{'date_time':'2027-12-08T16:00:00-05:00','timezone':'America/New_York'}})
            self.assertEqual(changed.status_code,200,changed.text);self.assertEqual(self.inbox()['records'],[])
            self.assertEqual(self.process(),0)
            deleted=self.client.delete(base+'/events/'+event['id'],headers={**self.headers(),'Idempotency-Key':str(uuid4()),'If-Match':changed.json()['etag']})
            self.assertEqual(deleted.status_code,200,deleted.text);self.process();self.assertEqual(self.inbox()['records'],[])
        other=self.create_google(base);self.google.events[str(self.a.id)][other['id']]['reminders']={'overrides':[{'method':'popup','minutes':30}]}
        invalid=self.client.post('/notifications/rules',headers=self.headers_a,json={**body,'source_id':other['id'],'expected_revision':other['etag'],'request_id':str(uuid4())})
        self.assertEqual(invalid.status_code,409,invalid.text)

    def test_calendar_ai_accepted_reminder_and_undo(self):
        self.calendar_setup();self.connect_google();cid=self.conversation()
        args={'action_key':'meeting','scope':'broad','assumptions':[],'event':EVENT}
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=lambda h,z,t,e:self.plan(e,args,'create_calendar_event')):
            staged,_=self.message(cid,'Create a synthetic meeting')
        question=next(b for b in staged.json()['assistant_message']['envelope']['blocks'] if b['type']=='interaction')
        aid=question['preview'][0]['action_id'];control=next(c for c in question['controls'] if c['kind']=='confirm')
        result,_=self.message(cid,'Confirm',interaction_id=question['interaction_id'],control_id=control['id'],reminder_choices=[{'action_id':aid,'enabled':True,'timezone':'America/New_York','offset_minutes':15}])
        self.assertEqual(result.json()['status'],'succeeded',result.text)
        self.assertTrue(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'][0]['enabled'])
        undone=self.client.post(f'/chat/conversations/{cid}/actions/{aid}/undo',headers=self.headers_a,json={'request_id':str(uuid4())})
        self.assertEqual(undone.status_code,200,undone.text)
        self.assertFalse(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'][0]['enabled'])
        self.assertEqual(self.google.events[str(self.a.id)],{})

    def test_edited_attached_rule_prevents_unsafe_undo(self):
        cid,_,question,_=self.planned();aid=question['preview'][0]['action_id'];control=next(c for c in question['controls'] if c['kind']=='confirm')
        confirmed,_=self.message(cid,'Confirm',interaction_id=question['interaction_id'],control_id=control['id'],reminder_choices=[{'action_id':aid,'enabled':True,'timezone':'UTC'}])
        self.assertEqual(confirmed.json()['status'],'succeeded')
        rule=self.client.get('/notifications/rules',headers=self.headers_a).json()['records'][0]
        edited=self.client.patch('/notifications/rules/'+rule['id'],headers=self.headers_a,json={'expected_revision':rule['revision'],'date_hour':10})
        self.assertEqual(edited.status_code,200)
        undo=self.client.post(f'/chat/conversations/{cid}/actions/{aid}/undo',headers=self.headers_a,json={'request_id':str(uuid4())})
        self.assertEqual(undo.status_code,409,undo.text)
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)

    def test_concurrent_rule_submissions_and_same_claim_processing_are_idempotent(self):
        item=self.item(due_at=(self.clock-timedelta(minutes=1)).isoformat())
        body={'source_kind':'item','source_id':str(item['id']),'expected_revision':item['revision'],'request_id':str(uuid4()),'enabled':True,'timezone':'UTC'}
        with ThreadPoolExecutor(max_workers=2) as threads:
            rows=list(threads.map(lambda _:self.client.post('/notifications/rules',headers=self.headers_a,json=body),range(2)))
        self.assertEqual([r.status_code for r in rows],[201,201]);self.assertEqual(rows[0].json(),rows[1].json())
        token=self.claim()
        with ThreadPoolExecutor(max_workers=2) as threads:
            counts=list(threads.map(lambda _:notifications.process(self.pool,self.a,token),range(2)))
        self.assertEqual(sum(counts),1);self.assertEqual(len(self.inbox()['records']),1)

    def test_source_timezone_label_save_preserves_rule_revision(self):
        day=(self.clock+timedelta(days=1)).date().isoformat()
        item=self.item(recurrence_schedule={'frequency':'daily','start_date':day,'timezone':'America/New_York'})
        rule,_=self.rule(item,timezone='America/New_York')
        from psycopg.types.json import Jsonb
        # Simulate the stale label remaining after the source's timezone changed.
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute('UPDATE app.notification_rules SET timing=timing || %s WHERE owner_id=%s AND id=%s',(Jsonb({'timezone':'UTC'}),self.a.id,rule['id']))
        result=self.client.patch('/notifications/rules/'+rule['id'],headers=self.headers_a,json={'expected_revision':rule['revision'],'timezone':'America/New_York'})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['revision'],rule['revision'])

    def test_calendar_reconnect_requires_fresh_opt_in_and_rebinds_old_rule(self):
        self.calendar_setup();base,_=self.connect_google();event=self.create_google(base)
        body={'source_kind':'calendar_event','source_id':event['id'],'calendar_id':event['calendar_id'],'expected_revision':event['etag'],
            'request_id':str(uuid4()),'enabled':True,'timezone':'America/New_York'}
        first=self.client.post('/notifications/rules',headers=self.headers_a,json=body)
        self.assertEqual(first.status_code,201,first.text)
        from backend.postgres.calendar_repository import CalendarRepository
        CalendarRepository(self.pool,self.a).disconnect(str(self.a.id))
        self.assertEqual(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'],[])
        self.connect_google()
        self.assertEqual(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'],[])
        rebound=self.client.post('/notifications/rules',headers=self.headers_a,json={**body,'request_id':str(uuid4())})
        self.assertEqual(rebound.status_code,201,rebound.text)
        self.assertEqual(rebound.json()['id'],first.json()['id'])
        self.assertNotEqual(rebound.json()['revision'],first.json()['revision'])
