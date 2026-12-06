"""Shared real-database chat checks. Provider calls are mocked, not SQL."""
from concurrent.futures import ThreadPoolExecutor
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from backend.ai.provider import ProviderFailure
from backend.ai.provider import generate_reply as real_generate_reply
from backend.chat_schemas import MessageCreate
from backend.postgres.chat import Chat
from backend.postgres.database import owned_transaction
from backend.schemas import ItemCreate
from backend.postgres import items


def proposal(key='create', title='Synthetic assignment', scope='high_impact'):
    return {'action_key':key,'scope':scope,'assumptions':[],'section_origin':'inferred',
            'item':{'title':title,'type':'task','section':'in_focus','due_date':'2026-12-08'}}


class ChatChecks:
    def conversation(self, headers=None, temporary=False):
        cid = str(uuid4())
        response = self.client.post('/chat/conversations',headers=headers or self.headers_a,
            json={'client_conversation_id':cid,'is_temporary':temporary})
        self.assertEqual(response.status_code,200,response.text)
        return cid

    def message(self,cid,text='Create an assignment',headers=None,**extra):
        body = {'client_message_id':str(uuid4()),'text':text,'timezone':'America/New_York',**extra}
        return self.client.post(f'/chat/conversations/{cid}/messages',headers=headers or self.headers_a,json=body),body

    def plan(self, execute, payload=None, name='create_item'):
        result = json.loads(execute(SimpleNamespace(name=name,arguments=json.dumps(payload or proposal()),call_id=str(uuid4()))))
        self.assertTrue(result.get('ok'),result)
        execute.finalize()
        return ''

    def planned(self,cid=None):
        cid = cid or self.conversation()
        with patch('backend.postgres.chat.provider.generate_reply', side_effect=lambda h,z,t,e:self.plan(e)):
            response,body = self.message(cid)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['status'],'succeeded')
        block = next(block for block in response.json()['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        return cid,response.json(),block,body

    def confirm(self,cid,block,headers=None):
        control = next(control for control in block['controls'] if control['kind']=='confirm')
        return self.message(cid,'Confirm',headers=headers,interaction_id=block['interaction_id'],control_id=control['id'])

    def test_chat_create_confirm_undo_persistence_and_promotion(self):
        cid = self.conversation(temporary=True)
        cid,source,question,original = self.planned(cid)
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
        response,body = self.confirm(cid,question)
        self.assertEqual(response.status_code,200,response.text)
        result = response.json()
        action = next(block for block in result['assistant_message']['envelope']['blocks'] if block['type']=='action_result')
        self.assertEqual(action['status'],'succeeded')
        self.assertIn('undo',{control['kind'] for control in action['controls']})
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)
        self.assertEqual(self.client.get('/items',headers=self.headers_b).json(),[])
        repeat = self.client.post(f'/chat/conversations/{cid}/messages',json=body,headers=self.headers_a)
        self.assertEqual(repeat.json()['assistant_message']['id'],result['assistant_message']['id'])
        # Repeated click with a NEW submission ID must not replay committed writes.
        self.assertEqual(self.confirm(cid,question)[0].status_code,200)
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)
        promoted = self.client.post(f'/chat/conversations/{cid}/promote',headers=self.headers_a)
        self.assertEqual(promoted.json()['id'],cid)
        detail = self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a).json()
        self.assertEqual(detail['messages'][0]['id'],source['user_message']['id'])
        url = f"/chat/conversations/{cid}/actions/{action['action_id']}/undo"
        undo = {'request_id':str(uuid4())}
        self.assertEqual(self.client.post(url,json=undo,headers=self.headers_a).status_code,200)
        self.assertEqual(self.client.post(url,json=undo,headers=self.headers_a).status_code,200)
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
        detail = self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a).json()
        self.assertTrue(any(block.get('undone') for message in detail['messages'] for block in (message['envelope'] or {}).get('blocks',[])))

    def test_chat_two_user_and_cross_conversation_controls_rejected(self):
        cid,source,question,_ = self.planned()
        other = self.conversation(self.headers_b)
        self.assertEqual(self.client.get(f'/chat/conversations/{cid}',headers=self.headers_b).status_code,404)
        self.assertEqual(self.confirm(cid,question,self.headers_b)[0].status_code,404)
        self.assertEqual(self.confirm(other,question,self.headers_b)[0].status_code,404)
        action = next(block for block in source['assistant_message']['envelope']['blocks'] if block['type']=='action_result')
        for path in (f"/chat/conversations/{cid}/actions/{action['action_id']}/undo",f"/chat/conversations/{other}/actions/{action['action_id']}/undo"):
            self.assertEqual(self.client.post(path,headers=self.headers_b,json={'request_id':str(uuid4())}).status_code,404)
        self.assertEqual(self.client.get('/chat/conversations',headers=self.headers_b).json()[0]['id'],other)
        with owned_transaction(self.pool,self.b) as conn:
            self.assertIsNone(conn.execute('SELECT id FROM app.agent_actions WHERE id=%s',(action['action_id'],)).fetchone())

    def test_chat_retry_preserves_message_and_does_not_repeat_success(self):
        cid = self.conversation()
        def fail_after_write(h,z,t,execute):
            self.plan(execute,proposal(scope='specific'))
            raise ProviderFailure('synthetic_timeout','Synthetic summary failure',True)
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=fail_after_write):
            failed,body = self.message(cid)
        self.assertEqual(failed.json()['status'],'failed')
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)
        self.assertEqual(self.client.post(f'/chat/conversations/{cid}/messages',headers=self.headers_a,json=body).json()['status'],'failed')
        def summary(h,z,t,execute):
            self.assertTrue(execute.summary_only)
            result = json.loads(execute(SimpleNamespace(name='create_item',arguments=json.dumps(proposal(key='unintended',scope='specific')),call_id=str(uuid4()))))
            self.assertEqual(result['error']['code'],'plan_locked')
            return 'The recorded task was saved.'
        key = {'retry_request_id':str(uuid4())}
        url = f"/chat/conversations/{cid}/turns/{failed.json()['assistant_message']['turn_id']}/retry"
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=summary) as model:
            retried = self.client.post(url,headers=self.headers_a,json=key)
            self.assertEqual(retried.json()['status'],'succeeded',retried.text)
            self.client.post(url,headers=self.headers_a,json=key)
            self.assertEqual(model.call_count,1)
        self.assertEqual(retried.json()['user_message']['id'],failed.json()['user_message']['id'])
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)

    def test_chat_fixed_preview_stale_revisions_and_transaction_rollback(self):
        target = items.create(self.pool,self.a,ItemCreate(title='Existing',type='task',due_date='2026-12-09'))
        cid = self.conversation()
        def model(h,z,t,execute):
            execute(SimpleNamespace(name='create_item',arguments=json.dumps(proposal()),call_id=str(uuid4())))
            payload = {'action_key':'edit','scope':'high_impact','assumptions':[],'item_id':target['id'],'expected_revision':target['revision'],'section_origin':'explicit',
                'changes':[{'field':'due_at','value':'2026-12-10T15:00:00Z'}]}
            result = json.loads(execute(SimpleNamespace(name='update_item',arguments=json.dumps(payload),call_id=str(uuid4()))))
            self.assertTrue(result['ok'],result)
            execute.finalize(); return ''
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=model):
            response,_ = self.message(cid)
        question = next(block for block in response.json()['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        confirmed,_ = self.confirm(cid,question)
        self.assertEqual(confirmed.status_code,200,confirmed.text)
        actions = [block for block in confirmed.json()['assistant_message']['envelope']['blocks'] if block['type']=='action_result']
        self.assertTrue(all(block['status']=='failed' for block in actions))
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)
        self.assertNotIn('Saved the confirmed',confirmed.text)
        cid = self.conversation()
        def update(h,z,t,execute):
            args = {'action_key':'edit','scope':'high_impact','assumptions':[],'item_id':target['id'],'expected_revision':target['revision'],'section_origin':'explicit','changes':[{'field':'title','value':'AI edit'}]}
            return self.plan(execute,args,'update_item')
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=update): response,_ = self.message(cid)
        question = next(block for block in response.json()['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        self.client.patch(f"/items/{target['id']}",headers=self.headers_a,json={'title':'Manual newer edit','expected_revision':target['revision']})
        confirmed,_ = self.confirm(cid,question)
        self.assertIn('stale_revision',confirmed.text)
        self.assertEqual(items.retrieve(self.pool,self.a,target['id'])['title'],'Manual newer edit')

    def test_chat_undo_rejects_unrelated_newer_edit(self):
        cid,_,question,_ = self.planned()
        confirmed,_ = self.confirm(cid,question)
        action = next(block for block in confirmed.json()['assistant_message']['envelope']['blocks'] if block['type']=='action_result')
        response = self.client.patch(f"/items/{action['resource_id']}",headers=self.headers_a,json={'title':'Manual correction'})
        self.assertEqual(response.status_code,200)
        undo = self.client.post(f"/chat/conversations/{cid}/actions/{action['action_id']}/undo",headers=self.headers_a,json={'request_id':str(uuid4())})
        self.assertEqual(undo.status_code,409,undo.text)

    def test_chat_reads_context_clarification_and_unavailable_tools(self):
        first = items.create(self.pool,self.a,ItemCreate(title='Homework one',type='task',section='in_focus',due_date='2026-12-08'))
        items.create(self.pool,self.a,ItemCreate(title='Homework two',type='task',section='in_focus',due_date='2026-12-09'))
        items.create(self.pool,self.b,ItemCreate(title='Homework private',type='task'))
        cid = self.conversation()
        def ask(h,z,t,execute):
            result = json.loads(execute(SimpleNamespace(name='find_items',arguments=json.dumps({'query':'Homework','type':'task','status':'open','archive':'active','order':'deadline'}),call_id=str(uuid4()))))
            self.assertEqual([row['title'] for row in result['data']['records']],['Homework one','Homework two'])
            unsupported = json.loads(execute(SimpleNamespace(name='import_screenshot',arguments='{}',call_id=str(uuid4()))))
            self.assertEqual(unsupported['error']['code'],'feature_unavailable')
            payload = {'question':'Which homework?','known_intent':'Complete homework','missing_fields':['item_id'],'candidate_item_ids':[row['id'] for row in result['data']['records']],
                       'candidate_reminder_ids':[],'candidate_routine_ids':[],'suggestions':['First','Second']}
            execute(SimpleNamespace(name='request_clarification',arguments=json.dumps(payload),call_id=str(uuid4())))
            return ''
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=ask): question,_ = self.message(cid,'Finish my homework')
        self.assertEqual(question.json()['status'],'succeeded',question.text)
        def answer(history,z,t,execute):
            self.assertIn('Which homework?',json.dumps(history))
            payload = {'action_key':'complete','scope':'specific','assumptions':[],'item_id':first['id'],'expected_revision':first['revision'],'section_origin':'inferred','changes':[{'field':'completed','value':True}]}
            return self.plan(execute,payload,'update_item')
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=answer): reply,_ = self.message(cid,'The first')
        self.assertEqual(reply.json()['status'],'succeeded',reply.text)
        self.assertEqual(items.retrieve(self.pool,self.a,first['id'])['section'],'cleared')
        self.assertFalse(any(block['type']=='interaction' and block['status']=='pending' for block in reply.json()['assistant_message']['envelope']['blocks']))

    def test_chat_concurrent_duplicate_confirmation_creates_once(self):
        cid,_,question,_ = self.planned()
        control = next(control for control in question['controls'] if control['kind']=='confirm')
        body = {'client_message_id':str(uuid4()),'text':'Confirm','timezone':'UTC','interaction_id':question['interaction_id'],'control_id':control['id']}
        def send(_): return self.client.post(f'/chat/conversations/{cid}/messages',headers=self.headers_a,json=body).status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertTrue(all(status in (200,202) for status in executor.map(send,range(2))))
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)

    def test_chat_provider_failure_before_actions_can_retry(self):
        cid = self.conversation()
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=ProviderFailure('provider_unavailable','Synthetic outage')):
            failed,_ = self.message(cid,'Keep my original message')
        self.assertEqual(failed.json()['status'],'failed')
        key = {'retry_request_id':str(uuid4())}
        with patch('backend.postgres.chat.provider.generate_reply',return_value='Recovered'):
            response = self.client.post(f"/chat/conversations/{cid}/turns/{failed.json()['assistant_message']['turn_id']}/retry",headers=self.headers_a,json=key)
        self.assertEqual(response.json()['status'],'succeeded',response.text)
        self.assertEqual(response.json()['user_message']['text'],'Keep my original message')

    def test_chat_expired_processing_claim_is_fenced_and_recoverable(self):
        cid = self.conversation()
        chat = Chat(self.pool,self.a)
        body = MessageCreate(client_message_id=uuid4(),text='Recover an interrupted turn',timezone='UTC')
        turn,claimed = chat.store.claim(cid,body)
        self.assertTrue(claimed)
        duplicate = self.client.post(f'/chat/conversations/{cid}/messages',headers=self.headers_a,json=body.model_dump(mode='json'))
        self.assertEqual(duplicate.status_code,202)
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute("UPDATE app.chat_turns SET lease_expires_at=now()-interval '1 minute' WHERE owner_id=%s AND id=%s",(self.a.id,turn['id']))
        detail = self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a)
        self.assertEqual(detail.json()['messages'][-1]['status'],'failed')
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            chat.actions.stage(turn,'create_item',json.dumps(proposal()))
        with patch('backend.postgres.chat.provider.generate_reply',return_value='Recovered safely'):
            result = self.client.post(f"/chat/conversations/{cid}/turns/{turn['id']}/retry",headers=self.headers_a,json={'retry_request_id':str(uuid4())})
        self.assertEqual(result.json()['status'],'succeeded',result.text)
        self.assertEqual(result.json()['user_message']['id'],turn['user_message_id'])
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])

    def test_chat_grouped_creation_undo_and_source_capture(self):
        cid = self.conversation()
        def plan(h,z,t,execute):
            for key,title in [('first','First task'),('second','Second task')]:
                execute(SimpleNamespace(name='create_item',arguments=json.dumps(proposal(key,title)),call_id=str(uuid4())))
            execute.finalize(); return ''
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=plan): response,_ = self.message(cid,'Create two tasks')
        question = next(block for block in response.json()['assistant_message']['envelope']['blocks'] if block['type']=='interaction')
        confirmed,_ = self.confirm(cid,question)
        blocks = [block for block in confirmed.json()['assistant_message']['envelope']['blocks'] if block['type']=='action_result']
        self.assertEqual(len(blocks),2)
        captures = {block['after']['capture_id'] for block in blocks}
        self.assertEqual(len(captures),1)
        capture = self.client.get(f'/captures/{captures.pop()}',headers=self.headers_a)
        self.assertEqual(capture.json()['capture']['text'],'Create two tasks')
        source = blocks[0]['source_turn_id']
        undo = self.client.post(f'/chat/conversations/{cid}/turns/{source}/undo',headers=self.headers_a,json={'request_id':str(uuid4())})
        self.assertEqual(undo.status_code,200,undo.text)
        self.assertEqual(len(undo.json()['action_ids']),2)
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])

    def test_chat_update_undo_restores_parent_and_preserves_priority(self):
        target = items.create(self.pool,self.a,ItemCreate(title='Existing task',type='task',section='on_horizon',priority='urgent'))
        cid = self.conversation()
        args = {'action_key':'complete','scope':'specific','assumptions':[],'item_id':target['id'],'expected_revision':target['revision'],'section_origin':'inferred','changes':[{'field':'completed','value':True}]}
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=lambda h,z,t,e:self.plan(e,args,'update_item')):
            response,_ = self.message(cid,'Complete the existing task')
        action = next(block for block in response.json()['assistant_message']['envelope']['blocks'] if block['type']=='action_result')
        self.assertEqual(action['status'],'succeeded')
        self.assertEqual(items.retrieve(self.pool,self.a,target['id'])['section'],'cleared')
        undo = self.client.post(f"/chat/conversations/{cid}/actions/{action['action_id']}/undo",headers=self.headers_a,json={'request_id':str(uuid4())})
        self.assertEqual(undo.status_code,200,undo.text)
        current = items.retrieve(self.pool,self.a,target['id'])
        self.assertEqual(current['section'],'on_horizon'); self.assertEqual(current['priority'],'urgent')

    def test_chat_provider_definitions_are_limited_without_sqlite_fallback(self):
        cid = self.conversation()
        reply = SimpleNamespace(status='completed',output=[],output_text='Hello from the shared Responses adapter.')
        with patch('backend.ai.provider.OpenAI') as sdk, patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic-test-key'}), patch('backend.database.get_connection',side_effect=AssertionError('SQLite fallback')):
            sdk.return_value.__enter__.return_value.responses.create.return_value = reply
            with patch('backend.postgres.chat.provider.generate_reply',side_effect=real_generate_reply):
                response,_ = self.message(cid,'Hello')
        self.assertEqual(response.json()['status'],'succeeded',response.text)
        names = {tool['name'] for tool in sdk.return_value.__enter__.return_value.responses.create.call_args.kwargs['tools']}
        self.assertIn('create_item',names); self.assertIn('find_items',names)
        self.assertIn('create_routine',names); self.assertIn('create_reminder',names)
        self.assertIn('create_calendar_event',names)
        self.assertFalse(names & {'delete_item'})

    def test_chat_expired_confirmation_cannot_execute(self):
        cid,_,question,_ = self.planned()
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute("UPDATE app.agent_interactions SET expires_at=now()-interval '1 minute' WHERE owner_id=%s AND id=%s",(self.a.id,question['interaction_id']))
        response,_ = self.confirm(cid,question)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
        detail = self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a).json()
        self.assertFalse(any(block['type']=='interaction' and block['status']=='pending' for message in detail['messages'] for block in (message['envelope'] or {}).get('blocks',[])))
