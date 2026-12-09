"""Real restricted PostgreSQL/RLS with synthetic OAuth and mocked Google transport."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import json
import os
import threading
from types import SimpleNamespace
from urllib.parse import urlparse,parse_qs,urlencode
from uuid import uuid4
from unittest.mock import patch
from cryptography.fernet import Fernet
from backend.services import calendar_auth as auth
from backend.services.calendar_context import configuration
from backend.services.calendar_errors import CalendarFailure
from backend.postgres import calendar as binding
from backend.postgres.calendar_repository import CalendarRepository
from backend.postgres.database import owned_transaction


EVENT={'title':'Synthetic meeting','start':{'date_time':'2026-12-08T15:00:00-05:00','timezone':'America/New_York'},'end':{'date_time':'2026-12-08T16:00:00-05:00','timezone':'America/New_York'}}


class Google:
    def __init__(self):self.events={};self.lock=threading.Lock();self.inserts=0;self.fail_after_insert=False
    def call(self,resource,method,etag=None,**args):
        with self.lock:
            owner=configuration().account_id;cid='calendar-'+owner
            if resource=='calendarList':
                raw={'id':cid,'summary':'Synthetic calendar','timeZone':'America/New_York','accessRole':'owner','primary':True}
                if method=='list':return {'items':[raw]}
                if args['calendarId'] not in (cid,'primary'):raise CalendarFailure(403,'calendar_permission_denied','Not accessible.')
                return raw
            if args['calendarId']!=cid:raise CalendarFailure(403,'calendar_permission_denied','Not accessible.')
            records=self.events.setdefault(owner,{})
            if method=='list':
                from backend.services.calendar_conflicts import instant
                lower=datetime.fromisoformat(args['timeMin']);upper=datetime.fromisoformat(args['timeMax'])
                return {'items':[deepcopy(row) for row in records.values() if instant(row['start'],'America/New_York')<upper and instant(row['end'],'America/New_York')>lower],'timeZone':'America/New_York'}
            ident=args.get('eventId') or args.get('body',{}).get('id')
            if method=='insert':
                if ident in records:raise CalendarFailure(409,'google_conflict','Already exists.')
                self.inserts+=1;row={**deepcopy(args['body']),'etag':'"v1"','organizer':{'self':True},'status':'confirmed'};records[ident]=row
                if self.fail_after_insert:self.fail_after_insert=False;raise CalendarFailure(503,'google_unavailable','Synthetic response timeout.',True)
                return deepcopy(row)
            if ident not in records:raise CalendarFailure(404,'calendar_resource_not_found','Not found.')
            row=records[ident]
            if method=='get':return deepcopy(row)
            if row['etag']!=etag:raise CalendarFailure(409,'stale_event','Changed.')
            if method=='delete':del records[ident];return {}
            row.update(deepcopy(args['body']));row['etag']='"'+uuid4().hex+'"';return deepcopy(row)


class CalendarChecks:
    def calendar_setup(self):
        self.enterContext(patch.dict(os.environ,{'GOOGLE_TOKEN_ENCRYPTION_KEY':Fernet.generate_key().decode(),'GOOGLE_OAUTH_REDIRECT_URI':'https://backend.example/calendar/oauth/callback','CORS_ALLOWED_ORIGINS':'https://frontend.example','GOOGLE_OAUTH_FRONTEND_RETURN_URL':''}))
        class Flow:
            def authorization_url(flow,**kw):return 'https://accounts.google.com/o/oauth2/auth?'+urlencode({'state':kw['state']}),kw['state']
            def fetch_token(flow,**kw):pass
            @property
            def credentials(flow):
                owner=configuration().account_id
                data={'token':'access-'+owner,'refresh_token':'refresh-'+owner,'token_uri':'https://oauth2.googleapis.com/token','client_id':'synthetic-client','client_secret':'synthetic-secret','scopes':auth.SCOPES,'expiry':'2099-01-01T00:00:00Z'}
                return SimpleNamespace(granted_scopes=auth.SCOPES,refresh_token=data['refresh_token'],to_json=lambda:json.dumps(data))
        self.enterContext(patch('backend.services.calendar_auth.make_flow',side_effect=lambda *args:Flow()))
        self.google=Google()
        @contextmanager
        def gateway(account):
            credentials,generation=auth.credentials_for(account)
            self.assertEqual(credentials.token,'access-'+account)
            yield self.google,generation
        self.enterContext(patch('backend.services.calendar.gateway',side_effect=gateway))
        self.enterContext(patch('backend.database.get_connection',side_effect=AssertionError('SQLite Calendar fallback')))
    def headers(self,user=None):return {**(self.headers_a if user is None or user==self.a else self.headers_b),'X-Dehaze-Calendar':'1','Origin':'https://frontend.example'}
    def connect_google(self,user=None):
        user=user or self.a;headers=self.headers(user);base='/calendar/accounts/'+str(user.id)
        response=self.client.post(base+'/connect',headers=headers);self.assertEqual(response.status_code,200,response.text)
        result=response.json();bootstrap=result['authorization_url']
        started=self.client.get(bootstrap,follow_redirects=False)
        self.assertEqual(started.status_code,200,started.text)
        self.assertNotIn(result['browser_challenge'],bootstrap)
        ticket=parse_qs(urlparse(bootstrap).query)['ticket'][0]
        authorized=self.client.post('https://backend.example/calendar/oauth/start',headers={'Origin':'https://backend.example'},json={'ticket':ticket,'browser_challenge':result['browser_challenge']})
        self.assertEqual(authorized.status_code,200,authorized.text)
        self.assertIn('Secure',authorized.headers['set-cookie']);self.assertIn('HttpOnly',authorized.headers['set-cookie'])
        state=parse_qs(urlparse(authorized.json()['authorization_url']).query)['state'][0]
        foreign=self.client.get('https://backend.example/calendar/oauth/callback',params={'state':state,'code':'synthetic-code'},headers=self.headers_b if user==self.a else self.headers_a)
        self.assertEqual(foreign.status_code,403,foreign.text)
        callback=self.client.get('https://backend.example/calendar/oauth/callback',params={'state':state,'code':'synthetic-code'})
        self.assertEqual(callback.status_code,200,callback.text)
        self.assertEqual(callback.json()['account_id'],str(user.id));self.assertFalse(callback.json()['local_development_only'])
        selected=self.client.put(base+'/preferred-calendar',headers=headers,json={'calendar_id':'primary'})
        self.assertEqual(selected.status_code,200,selected.text)
        return base,state
    def create_google(self,base,event=None,key=None):
        response=self.client.post(base+'/events',headers={**self.headers(),'Idempotency-Key':key or str(uuid4())},json=event or EVENT)
        self.assertEqual(response.status_code,201,response.text);return response.json()

    def test_calendar_two_users_encryption_and_isolation(self):
        self.calendar_setup();a,_=self.connect_google();b,_=self.connect_google(self.b)
        event=self.create_google(a)
        self.assertEqual(self.client.get(a+'/events/'+event['id'],headers=self.headers(self.b)).status_code,403)
        self.assertEqual(self.client.get(b+'/events/'+event['id'],headers=self.headers(self.b)).status_code,404)
        with binding.scope(self.pool,self.a):
            row=CalendarRepository(self.pool,self.a).account(str(self.a.id))
            self.assertNotIn('refresh-',row['credentials']);self.assertNotIn('access-',row['credentials'])
            self.assertIn('refresh-'+str(self.a.id),auth.decrypt(auth.settings(),row['credentials']))
        self.assertEqual(self.client.get(a+'/connection').status_code,401)
        config=self.client.get('/calendar/config',headers=self.headers()).json();self.assertEqual(config['account_id'],str(self.a.id));self.assertFalse(config['local_development_only'])

    def test_calendar_oauth_browser_binding_replay_and_failures(self):
        self.calendar_setup()
        a='/calendar/accounts/'+str(self.a.id);b='/calendar/accounts/'+str(self.b.id)
        def begin(base,headers):
            result=self.client.post(base+'/connect',headers=headers).json()
            ticket=parse_qs(urlparse(result['authorization_url']).query)['ticket'][0]
            wrong=self.client.post('https://backend.example/calendar/oauth/start',headers={'Origin':'https://backend.example'},json={'ticket':ticket,'browser_challenge':'x'*64})
            self.assertEqual(wrong.status_code,400)
            one=self.client.post('https://backend.example/calendar/oauth/start',headers={'Origin':'https://backend.example'},json={'ticket':ticket,'browser_challenge':result['browser_challenge']})
            return parse_qs(urlparse(one.json()['authorization_url']).query)['state'][0]
        state_a=begin(a,self.headers());state_b=begin(b,self.headers(self.b))
        denied=self.client.get('https://backend.example/calendar/oauth/callback',params={'state':state_a,'code':'code'})
        self.assertEqual(denied.status_code,400)
        denied=self.client.get('https://backend.example/calendar/oauth/callback',params={'state':state_b,'error':'access_denied'})
        self.assertEqual(denied.status_code,400)
        bad=self.client.get('https://backend.example/calendar/oauth/start?ticket=forged',follow_redirects=False);self.assertEqual(bad.status_code,400)
        base,state=self.connect_google()
        replay=self.client.get('https://backend.example/calendar/oauth/callback',params={'state':state,'code':'code'})
        self.assertEqual(replay.status_code,400)
        no_header=self.client.post(base+'/connect',headers=self.headers_a);self.assertEqual(no_header.status_code,403)
        untrusted=self.client.post(base+'/connect',headers={**self.headers(),'Origin':'https://untrusted.example'});self.assertEqual(untrusted.status_code,403)

    def test_calendar_refresh_generation_disconnect_and_revocation(self):
        from google.auth.exceptions import RefreshError
        self.calendar_setup();base,_=self.connect_google()
        with binding.scope(self.pool,self.a):
            repo=CalendarRepository(self.pool,self.a);row=repo.account(str(self.a.id))
            fake=SimpleNamespace(valid=False,to_json=lambda:json.dumps({'token':'new'}),refresh=lambda request:None)
            with patch('backend.services.calendar_auth.Credentials.from_authorized_user_info',return_value=fake):
                credentials,generation=auth.credentials_for(str(self.a.id));self.assertEqual(generation,row['generation'])
            repo.save_credentials(str(self.a.id),row['generation'],row['credentials'])
            with patch('backend.services.calendar_auth.requests.post',return_value=SimpleNamespace(status_code=200)):
                response=self.client.delete(base+'/connection',headers=self.headers())
            self.assertEqual(response.status_code,200,response.text)
            self.assertFalse(repo.save_credentials(str(self.a.id),row['generation'],row['credentials']))
        self.assertFalse(self.client.get(base+'/connection',headers=self.headers()).json()['connected'])
        base,_=self.connect_google()
        broken=SimpleNamespace(valid=False,refresh=lambda request:(_ for _ in ()).throw(RefreshError('revoked')))
        with binding.scope(self.pool,self.a),patch('backend.services.calendar_auth.Credentials.from_authorized_user_info',return_value=broken):
            with self.assertRaises(CalendarFailure) as failure:auth.credentials_for(str(self.a.id))
            self.assertEqual(failure.exception.status,401)
        self.assertTrue(self.client.get(base+'/connection',headers=self.headers()).json()['requires_reauthorization'])

    def test_calendar_manual_etags_ledger_and_concurrent_keys(self):
        self.calendar_setup();base,_=self.connect_google();key=str(uuid4())
        with ThreadPoolExecutor(max_workers=2) as workers:
            results=list(workers.map(lambda _:self.client.post(base+'/events',headers={**self.headers(),'Idempotency-Key':key},json=EVENT),range(2)))
        self.assertTrue(all(result.status_code in (201,409) for result in results),[result.text for result in results]);self.assertEqual(self.google.inserts,1)
        event=self.create_google(base,key=key)
        changed=self.client.patch(base+'/events/'+event['id'],headers={**self.headers(),'Idempotency-Key':str(uuid4()),'If-Match':event['etag']},json={'location':'Room'})
        self.assertEqual(changed.status_code,200,changed.text)
        stale=self.client.delete(base+'/events/'+event['id'],headers={**self.headers(),'Idempotency-Key':str(uuid4()),'If-Match':event['etag']})
        self.assertEqual(stale.status_code,409)
        changed_event=changed.json()
        removed=self.client.delete(base+'/events/'+event['id'],headers={**self.headers(),'Idempotency-Key':str(uuid4()),'If-Match':changed_event['etag']})
        self.assertEqual(removed.status_code,200,removed.text)

    def test_calendar_timeout_retry_recovers_same_event(self):
        self.calendar_setup();base,_=self.connect_google();key=str(uuid4());self.google.fail_after_insert=True
        failed=self.client.post(base+'/events',headers={**self.headers(),'Idempotency-Key':key},json=EVENT)
        self.assertEqual(failed.status_code,503)
        recovered=self.create_google(base,key=key)
        self.assertEqual(self.google.inserts,1);self.assertEqual(recovered['title'],EVENT['title'])

    def test_calendar_ai_confirmation_creation_undo_and_promotion(self):
        self.calendar_setup();self.connect_google();cid=self.conversation(temporary=True)
        args={'action_key':'meeting','scope':'high_impact','assumptions':[],'calendar_id':None,'event':EVENT}
        proposed=self.ai(cid,'create_calendar_event',args)
        question=next(block for block in proposed['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        confirmed,_=self.confirm(cid,question);action=self.action(confirmed.json())
        self.assertEqual(self.google.inserts,1)
        promoted=self.client.post(f'/chat/conversations/{cid}/promote',headers=self.headers_a);self.assertEqual(promoted.status_code,200)
        denied=self.undo(cid,action['action_id'],self.headers_b);self.assertEqual(denied.status_code,404)
        preview=self.ai(cid,'update_calendar_event',{'action_key':'rename','scope':'specific','assumptions':[],'calendar_id':action['after']['calendar_id'],'event_id':action['after']['id'],'expected_etag':action['after']['etag'],'changes':[{'field':'title','value':'Corrected title'}]})
        question=next(block for block in preview['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        edited=self.action(self.confirm(cid,question)[0].json())
        edit_undo=self.undo(cid,edited['action_id']);self.assertEqual(edit_undo.status_code,200,edit_undo.text)
        undone=self.undo(cid,action['action_id']);self.assertEqual(undone.status_code,200,undone.text)
        self.assertEqual(self.google.events[str(self.a.id)],{})
        self.assertEqual(self.undo(cid,action['action_id']).status_code,200)

    def test_calendar_ai_conflict_consent_and_delete_confirmation(self):
        self.calendar_setup();base,_=self.connect_google();self.create_google(base);cid=self.conversation()
        args={'action_key':'overlap','scope':'specific','assumptions':[],'calendar_id':None,'event':EVENT}
        proposed=self.ai(cid,'create_calendar_event',args)
        approval=next(block for block in proposed['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        proposed=self.confirm(cid,approval)[0].json()
        conflict=next(block for block in proposed['assistant_message']['envelope']['blocks'] if block['type']=='interaction' and block['status']=='pending')
        self.assertIn('overlap',conflict['question']);self.assertEqual(self.google.inserts,1)
        confirmed,_=self.confirm(cid,conflict);action=self.action(confirmed.json());self.assertEqual(self.google.inserts,2)
        args={'action_key':'delete','scope':'specific','assumptions':[],'calendar_id':action['after']['calendar_id'],'event_id':action['after']['id'],'expected_etag':action['after']['etag']}
        proposed=self.ai(cid,'delete_calendar_event',args)
        preview=next(block for block in proposed['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        confirmed,_=self.confirm(cid,preview);deleted=self.action(confirmed.json());self.assertEqual(deleted['operation'],'delete_calendar_event');self.assertEqual(deleted['controls'],[])

    def test_calendar_ai_update_undo_and_external_conflict(self):
        self.calendar_setup();base,_=self.connect_google();event=self.create_google(base);cid=self.conversation()
        args={'action_key':'edit','scope':'specific','assumptions':[],'calendar_id':event['calendar_id'],'event_id':event['id'],'expected_etag':event['etag'],'changes':[{'field':'title','value':'Updated'}]}
        proposed=self.ai(cid,'update_calendar_event',args)
        approval=next(block for block in proposed['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        action=self.action(self.confirm(cid,approval)[0].json())
        undone=self.undo(cid,action['action_id']);self.assertEqual(undone.status_code,200,undone.text)
        self.assertEqual(self.google.events[str(self.a.id)][event['id']]['summary'],EVENT['title'])
        latest=self.client.get(base+'/events/'+event['id'],headers=self.headers()).json()
        args.update(action_key='edit-again',expected_etag=latest['etag'],changes=[{'field':'location','value':'New room'}])
        proposed=self.ai(cid,'update_calendar_event',args)
        approval=next(block for block in proposed['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        action=self.action(self.confirm(cid,approval)[0].json())
        self.google.events[str(self.a.id)][event['id']]['etag']='"externally-modified"'
        blocked=self.undo(cid,action['action_id']);self.assertEqual(blocked.status_code,409,blocked.text)
        refreshed=self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a).json()
        saved=[block for message in refreshed['messages'] for block in (message.get('envelope') or {}).get('blocks',[]) if block.get('action_id')==action['action_id']][-1]
        self.assertTrue(any(control['kind']=='edit' for control in saved['controls']))

    def test_calendar_ai_partial_failure_retry_preserves_local_success(self):
        from backend.postgres.tests.chat_checks import proposal
        self.calendar_setup();self.connect_google();cid=self.conversation();self.google.fail_after_insert=True
        def plan(history,zone,stamp,execute):
            for name,args in [('create_item',proposal(scope='specific')),('create_calendar_event',{'action_key':'calendar','scope':'specific','assumptions':[],'calendar_id':None,'event':EVENT})]:
                value=json.loads(execute(SimpleNamespace(name=name,arguments=json.dumps(args),call_id=str(uuid4()))));self.assertTrue(value['ok'],value)
            execute.finalize();return ''
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=plan):response,_=self.message(cid,'Create a task and meeting')
        approval=next(block for block in response.json()['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        response,_=self.confirm(cid,approval)
        self.assertEqual(response.json()['status'],'failed',response.text)
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)
        tid=response.json()['assistant_message']['turn_id'];key={'retry_request_id':str(uuid4())}
        with patch('backend.postgres.chat.provider.generate_reply',return_value='Recovered saved event'):
            retry=self.client.post(f'/chat/conversations/{cid}/turns/{tid}/retry',headers=self.headers_a,json=key)
        self.assertEqual(retry.json()['status'],'succeeded',retry.text);self.assertEqual(self.google.inserts,1)
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)
        repeat=self.client.post(f'/chat/conversations/{cid}/turns/{tid}/retry',headers=self.headers_a,json=key)
        self.assertEqual(repeat.json()['status'],'succeeded');self.assertEqual(self.google.inserts,1)

    def test_calendar_notification_dependency_is_invalidated_after_google_mutation(self):
        self.calendar_setup();base,_=self.connect_google();event=self.create_google(base)
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute("INSERT INTO app.notification_rules(id,owner_id,account_id,source_kind,source_id,calendar_id,timing,enabled,revision,request_id,fingerprint,created_at) VALUES(%s,%s,%s,'calendar_event',%s,%s,'{}'::jsonb,true,%s,%s,%s,now())",(uuid4().hex,self.a.id,str(self.a.id),event['id'],event['calendar_id'],uuid4().hex,uuid4().hex,'synthetic'))
        result=self.client.patch(base+'/events/'+event['id'],headers={**self.headers(),'Idempotency-Key':str(uuid4()),'If-Match':event['etag']},json={'title':'Should not change'})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.google.events[str(self.a.id)][event['id']]['summary'],'Should not change')
