"""Confirmation regressions on disposable local PostgreSQL, with mocked AI."""
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from backend.postgres.tests import test_postgres as local
from backend.postgres.tests.chat_checks import ChatChecks, proposal
from backend.postgres import items
from backend.schemas import ItemCreate


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'), 'Disposable local PostgreSQL required')
class ConfirmationLifecycleTests(ChatChecks, unittest.TestCase):
    setUpClass = classmethod(local.PostgresTests.setUpClass.__func__)
    cleanup = classmethod(local.PostgresTests.cleanup.__func__)
    setUp = local.PostgresTests.setUp

    def test_consumed_clarification_can_be_resolved_again_then_update_named_task(self):
        target = items.create(self.pool, self.a, ItemCreate(title='Review biology lecture notes', type='task'))
        cid = self.conversation()
        args = {'question':'Which tasks?', 'known_intent':'Complete sample tasks', 'missing_fields':['target'],
                'candidate_item_ids':[target['id']], 'candidate_reminder_ids':[], 'candidate_routine_ids':[], 'suggestions':['Only samples']}
        def ask(h,z,t,e):
            e(SimpleNamespace(name='request_clarification', arguments=json.dumps(args), call_id=str(uuid4())))
            return ''
        with patch('backend.postgres.chat.provider.generate_reply', side_effect=ask):
            response,_ = self.message(cid, 'Clear sample tasks')
        block = next(b for b in response.json()['assistant_message']['envelope']['blocks'] if b['type']=='interaction')
        update = {'action_key':'complete','scope':'high_impact','assumptions':[], 'item_id':target['id'],
                  'expected_revision':target['revision'],'section_origin':'explicit','changes':[{'field':'completed','value':True}]}
        def answer(history,z,t,e):
            state = json.loads(history[-1]['content'].split('authoritative. ',1)[1])
            self.assertEqual(state['pending'], [])
            self.assertEqual(state['interaction_history'][0]['resolved_by'], state['current_turn_id'])
            resolve = {'interaction_id':block['interaction_id'],'decision':'answer','selected_item_id':None,'selected_reminder_id':None}
            self.assertTrue(json.loads(e(SimpleNamespace(name='resolve_interaction',arguments=json.dumps(resolve),call_id=str(uuid4()))))['ok'])
            for _ in range(2):  # Stored display metadata must not break proposal idempotency.
                self.assertTrue(json.loads(e(SimpleNamespace(name='update_item',arguments=json.dumps(update),call_id=str(uuid4()))))['ok'])
            e.finalize()
            return ''
        with patch('backend.postgres.chat.provider.generate_reply', side_effect=answer):
            response,_ = self.message(cid, 'Only samples')
        self.assertEqual(response.json()['status'],'succeeded',response.text)
        question = next(b for b in response.json()['assistant_message']['envelope']['blocks'] if b['type']=='interaction')
        self.assertEqual(question['preview'][0]['title'], target['title'])
        detail = self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a).json()
        saved = next(b for m in detail['messages'] for b in (m['envelope'] or {}).get('blocks',[]) if b.get('interaction_id')==question['interaction_id'])
        self.assertEqual(saved['preview'], question['preview'])
        confirmed,_ = self.confirm(cid,question)
        self.assertEqual(confirmed.json()['status'],'succeeded',confirmed.text)
        self.assertIsNotNone(items.retrieve(self.pool,self.a,target['id'])['completed_at'])
        resolved = next(b for b in confirmed.json()['assistant_message']['envelope']['blocks'] if b['type']=='interaction')
        self.assertEqual(resolved['decision'],'confirm')
        self.confirm(cid,question)  # Replayed confirmation still cannot execute twice.
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=lambda h,z,t,e:self.plan(e,proposal(scope='specific'))):
            fresh,_ = self.message(cid,'New independent task')
        self.assertEqual(fresh.json()['status'],'succeeded',fresh.text)

    def test_cancelled_plan_does_not_block_new_request(self):
        cid,_,question,_ = self.planned()
        cancel = next(c for c in question['controls'] if c['kind']=='cancel')
        response,_ = self.message(cid,'Cancel',interaction_id=question['interaction_id'],control_id=cancel['id'])
        self.assertEqual(response.json()['status'],'succeeded',response.text)
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=lambda h,z,t,e:self.plan(e,proposal(scope='specific'))):
            response,_ = self.message(cid,'Create instead')
        self.assertEqual(response.json()['status'],'succeeded',response.text)
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)

    def test_failed_confirmed_update_allows_new_independent_plan(self):
        target = items.create(self.pool,self.a,ItemCreate(title='Original task',type='task'))
        cid = self.conversation()
        args = {'action_key':'edit','scope':'high_impact','assumptions':[], 'item_id':target['id'],
                'expected_revision':target['revision'],'section_origin':'explicit','changes':[{'field':'completed','value':True}]}
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=lambda h,z,t,e:self.plan(e,args,'update_item')):
            response,_ = self.message(cid,'Complete it')
        question = next(b for b in response.json()['assistant_message']['envelope']['blocks'] if b['type']=='interaction')
        self.client.patch(f"/items/{target['id']}",headers=self.headers_a,json={'title':'Newer manual title','expected_revision':target['revision']})
        failed,_ = self.confirm(cid,question)
        blocks = failed.json()['assistant_message']['envelope']['blocks']
        self.assertTrue(any(b['type']=='action_result' and b['status']=='failed' for b in blocks),failed.text)
        self.assertIsNone(items.retrieve(self.pool,self.a,target['id'])['completed_at'])
        with patch('backend.postgres.chat.provider.generate_reply',side_effect=lambda h,z,t,e:self.plan(e,proposal(scope='specific'))):
            fresh,_ = self.message(cid,'New independent task')
        self.assertEqual(fresh.json()['status'],'succeeded',fresh.text)
