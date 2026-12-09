"""Beta approval boundary: mocked Google/AI and disposable local PostgreSQL only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
from psycopg.types.json import Jsonb
from backend.postgres.tests import test_postgres as local
from backend.postgres.tests.chat_checks import ChatChecks, proposal
from backend.postgres.tests.calendar_checks import CalendarChecks, EVENT
from backend.postgres.database import owned_transaction

PROMPTS = [
 'Draft a Google Calendar event titled Beta QA Dec 9 — Bench booking for December 18, 2026, 2 to 3 PM Eastern. Show it for approval first.',
 'Draft a Google Calendar event titled Beta QA Evidence — Bench booking repeat for December 21, 2026, 2 to 3 PM Eastern. Show it for approval first. Do not create or save the event until I approve.'
]


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'), 'Disposable local PostgreSQL required')
class BetaApprovalTests(unittest.TestCase):
    setUpClass=classmethod(local.PostgresTests.setUpClass.__func__)
    cleanup=classmethod(local.PostgresTests.cleanup.__func__)
    setUp=local.PostgresTests.setUp
    conversation=ChatChecks.conversation
    message=ChatChecks.message
    confirm=ChatChecks.confirm
    calendar_setup=CalendarChecks.calendar_setup
    headers=CalendarChecks.headers
    connect_google=CalendarChecks.connect_google
    create_google=CalendarChecks.create_google

    def stage(self, name='create_calendar_event', args=None, text=PROMPTS[0], source='chat'):
        cid=self.conversation()
        if args is None:
            event=deepcopy(EVENT);event['title']='Beta QA Dec 9 — Bench booking'
            event['start']['date_time']='2026-12-18T14:00:00-05:00';event['end']['date_time']='2026-12-18T15:00:00-05:00'
            if 'December 21' in text:
                event['title']='Beta QA Evidence — Bench booking repeat'
                for field in ('start','end'):event[field]['date_time']=event[field]['date_time'].replace('12-18','12-21')
            args={'action_key':'calendar','scope':'specific','assumptions':[],'calendar_id':None,'event':event}
        def model(h,z,t,e):
            value=json.loads(e(SimpleNamespace(name=name,arguments=json.dumps(args),call_id=str(uuid4()))))
            self.assertTrue(value['ok'],value);e.finalize();return ''
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=model):
            response,_=self.message(cid,text,source=source)
        self.assertEqual(response.json()['status'],'succeeded',response.text)
        question=next(b for b in response.json()['assistant_message']['envelope']['blocks'] if b['type']=='interaction')
        return cid,question,response.json()

    def test_exact_prompts_wait_for_approval_and_concurrent_confirmation_writes_once(self):
        self.calendar_setup();self.connect_google()
        for index,text in enumerate(PROMPTS):
            cid,question,_=self.stage(text=text,source='quick_capture' if index else 'chat')
            self.assertEqual(self.google.inserts,index)
            detail=self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a)
            self.assertIn('pending',detail.text)
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies=list(pool.map(lambda _:self.confirm(cid,question)[0],range(2)))
            self.assertTrue(all(r.status_code in (200,202,409) for r in replies))
            self.assertEqual(self.google.inserts,index+1)
            self.confirm(cid,question);self.assertEqual(self.google.inserts,index+1)

    def test_cancel_expiry_and_read_only_followup_never_write(self):
        self.calendar_setup();self.connect_google()
        cid,q,_=self.stage()
        cancel=next(c for c in q['controls'] if c['kind']=='cancel')
        self.message(cid,'Cancel',interaction_id=q['interaction_id'],control_id=cancel['id'])
        self.confirm(cid,q);self.assertEqual(self.google.inserts,0)
        cid,q,_=self.stage()
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute("UPDATE app.agent_interactions SET expires_at=now()-interval '1 second' WHERE owner_id=%s AND id=%s",(self.a.id,q['interaction_id']))
        self.confirm(cid,q);self.assertEqual(self.google.inserts,0)
        cid,q,_=self.stage()
        with patch('backend.postgres.chat.provider.generate_reply',return_value='The proposed event is not saved.'):
            self.message(cid,'Read only: show the proposal, do not save it.')
        self.assertEqual(self.google.inserts,0)

    def test_destination_or_payload_tampering_rejects_approval(self):
        self.calendar_setup();self.connect_google()
        for field in ('calendar_id','event'):
            cid,q,_=self.stage()
            with owned_transaction(self.pool,self.a) as conn:
                row=conn.execute('SELECT id,arguments FROM app.agent_actions WHERE owner_id=%s AND id=%s',(self.a.id,q['preview'][0]['action_id'])).fetchone()
                args=row['arguments'];args[field]='another-calendar' if field=='calendar_id' else {**args['event'],'title':'Changed after review'}
                conn.execute('UPDATE app.agent_actions SET arguments=%s WHERE owner_id=%s AND id=%s',(Jsonb(args),self.a.id,row['id']))
            response,_=self.confirm(cid,q)
            self.assertIn('proposal changed',response.text);self.assertEqual(self.google.inserts,0)

    def test_create_edit_delete_all_wait_for_approval(self):
        self.calendar_setup();base,_=self.connect_google();event=self.create_google(base)
        for name in ('update_calendar_event','delete_calendar_event'):
            args={'action_key':name,'scope':'specific','assumptions':[],'calendar_id':event['calendar_id'],'event_id':event['id'],'expected_etag':event['etag']}
            if name.startswith('update'):args['changes']=[{'field':'location','value':'Approved room'}]
            cid,q,_=self.stage(name,args)
            self.assertEqual(self.google.events[str(self.a.id)][event['id']]['etag'],event['etag'])
            response,_=self.confirm(cid,q);self.assertEqual(response.json()['status'],'succeeded',response.text)
            if name.startswith('update'):event=self.client.get(base+'/events/'+event['id'],headers=self.headers()).json()
            else:self.assertNotIn(event['id'],self.google.events[str(self.a.id)])

    def test_uncertain_create_recovery_never_inserts_twice(self):
        self.calendar_setup();self.connect_google();cid,q,_=self.stage()
        self.google.fail_after_insert=True
        failed,_=self.confirm(cid,q)
        self.assertEqual(failed.json()['status'],'failed',failed.text)
        self.assertEqual(self.google.inserts,1)
        self.assertTrue(any(b.get('outcome')=='uncertain' for b in failed.json()['assistant_message']['envelope']['blocks']))
        with patch('backend.postgres.chat.provider.generate_reply',return_value='Recovered recorded event.'):
            result=self.client.post(f"/chat/conversations/{cid}/turns/{failed.json()['assistant_message']['turn_id']}/retry",headers=self.headers_a,json={'retry_request_id':str(uuid4())})
        self.assertEqual(result.json()['status'],'succeeded',result.text);self.assertEqual(self.google.inserts,1)

    def test_preview_only_internal_task_waits_without_losing_fast_capture(self):
        cid,q,_=self.stage('create_item',proposal(scope='specific'),text='Draft a task; show it for approval first.')
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
        self.confirm(cid,q)
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)

    def test_changed_availability_needs_a_new_approval(self):
        self.calendar_setup();base,_=self.connect_google()
        cid,q,_=self.stage()
        event=deepcopy(EVENT)
        event['start']['date_time']='2026-12-18T14:30:00-05:00';event['end']['date_time']='2026-12-18T15:30:00-05:00'
        self.create_google(base,event)
        reply,_=self.confirm(cid,q)
        question=next(b for b in reply.json()['assistant_message']['envelope']['blocks'] if b['type']=='interaction' and b['status']=='pending')
        self.assertIn('overlaps',question['question']);self.assertEqual(self.google.inserts,1)
        self.confirm(cid,question);self.assertEqual(self.google.inserts,2)

    def test_model_and_other_user_cannot_authorize_a_calendar_write(self):
        self.calendar_setup();self.connect_google();cid,q,_=self.stage()
        denied,_=self.confirm(cid,q,self.headers_b)
        self.assertEqual(denied.status_code,404)
        with patch('backend.postgres.chat.provider.generate_reply',return_value='Use the approval button.'):
            response,_=self.message(cid,'Confirm')
        self.assertIn('approval button',response.text)
        self.assertEqual(self.google.inserts,0)

    def test_dispatch_rechecks_authorization_after_approval(self):
        from backend.postgres.chat import Chat
        self.calendar_setup();self.connect_google();cid,q,_=self.stage()
        with patch('backend.postgres.calendar_actions.CalendarActions.execute_pending'):
            response,_=self.confirm(cid,q)
        self.assertEqual(self.google.inserts,0)
        with owned_transaction(self.pool,self.a) as conn:
            saved=conn.execute('SELECT id,arguments FROM app.agent_actions WHERE owner_id=%s AND id=%s',(self.a.id,q['preview'][0]['action_id'])).fetchone()
            args=saved['arguments'];args['calendar_id']='changed-after-approval'
            conn.execute('UPDATE app.agent_actions SET arguments=%s WHERE owner_id=%s AND id=%s',(Jsonb(args),self.a.id,saved['id']))
        chat=Chat(self.pool,self.a)
        turn,_=chat.store.retry(cid,response.json()['assistant_message']['turn_id'],uuid4())
        chat.actions.calendar.execute_pending(turn)
        self.assertEqual(self.google.inserts,0)
        with owned_transaction(self.pool,self.a) as conn:
            row=conn.execute('SELECT result FROM app.agent_actions WHERE owner_id=%s AND id=%s',(self.a.id,saved['id'])).fetchone()
            self.assertEqual(row['result']['error']['code'],'approval_required')
