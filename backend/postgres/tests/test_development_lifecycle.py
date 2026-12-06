"""Opt-in development checks. Only exact synthetic owner roots are cleaned up.

Uses the separately configured execution-only maintenance connection. Never runs
migrations, changes roles, contacts providers, or deletes pre-upgrade history.
"""
import os
import unittest
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
from psycopg import errors
from psycopg.types.json import Jsonb
from backend.postgres.tests import test_development_chat as development_chat
from backend.postgres.tests.lifecycle_checks import LifecycleChecks
from backend.postgres.tests.chat_checks import ChatChecks
from backend.postgres.conversations import Conversations, now
from backend.postgres.database import owned_transaction, make_pool, check_runtime
from backend.postgres.maintenance import make_pool as make_maintenance_pool, check_identity


@unittest.skipUnless(os.getenv('RUN_DEVELOPMENT_LIFECYCLE_TESTS')=='1', 'Opt-in development lifecycle verification only.')
class DevelopmentLifecycleTests(LifecycleChecks, unittest.TestCase):
    setUp = development_chat.DevelopmentChatTests.setUp
    conversation = ChatChecks.conversation
    message = ChatChecks.message
    plan = ChatChecks.plan
    planned = ChatChecks.planned
    confirm = ChatChecks.confirm

    @classmethod
    def setUpClass(cls):
        from cryptography.hazmat.primitives.asymmetric import rsa
        cls.pool=make_pool();cls.addClassCleanup(cls.pool.close);cls.pool.open(wait=True);check_runtime(cls.pool)
        cls.maintenance_pool=make_maintenance_pool();cls.addClassCleanup(cls.maintenance_pool.close)
        cls.maintenance_pool.open(wait=True);check_identity(cls.maintenance_pool)
        cls.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)

    def test_maintenance_permissions_and_api_execution_denial(self):
        with self.pool.connection() as conn:
            with self.assertRaises(errors.InsufficientPrivilege):
                conn.execute('SELECT app.cleanup_temporary_conversations()')
        with self.maintenance_pool.connection() as conn:
            for query in ['SELECT * FROM app.items LIMIT 1', 'SELECT * FROM app.conversations LIMIT 1',
                          'SELECT * FROM app.calendar_accounts LIMIT 1',
                          "UPDATE app.conversations SET title=title WHERE false",
                          'SELECT app.current_owner()']:
                with self.assertRaises(errors.InsufficientPrivilege): conn.execute(query)
        # Grant validation inspects all app tables and all other app functions.
        check_identity(self.maintenance_pool)

    def test_real_user_activity_not_polling_or_worker_completion_renews_window(self):
        cid=self.conversation(temporary=True)
        self.lifecycle_message(cid)
        store=Conversations(self.pool,self.a)
        stamp=now()
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute('UPDATE app.conversations SET last_user_activity_at=%s WHERE owner_id=%s AND id=%s',
                         (stamp-timedelta(hours=23),self.a.id,cid))
        store.detail(cid);store.detail(cid)
        with owned_transaction(self.pool,self.a) as conn:
            self.assertEqual(conn.execute('SELECT last_user_activity_at FROM app.conversations WHERE owner_id=%s AND id=%s',
                (self.a.id,cid)).fetchone()['last_user_activity_at'],stamp-timedelta(hours=23))
        with patch('backend.postgres.conversations.now',return_value=stamp): self.lifecycle_message(cid)
        with owned_transaction(self.pool,self.a) as conn:
            self.assertEqual(conn.execute('SELECT last_user_activity_at FROM app.conversations WHERE owner_id=%s AND id=%s',
                (self.a.id,cid)).fetchone()['last_user_activity_at'],stamp)
        with patch('backend.postgres.conversations.now',return_value=stamp+timedelta(hours=24)):
            from fastapi import HTTPException
            with self.assertRaises(HTTPException) as failure: store.detail(cid)
            self.assertEqual(failure.exception.detail['code'],'conversation_expired')

    def test_expired_confirmations_and_clarifications_cannot_submit(self):
        cid=self.conversation(temporary=True)
        response,_=self.lifecycle_message(cid);tid=response.json()['user_message']['turn_id']
        choices=[]
        with owned_transaction(self.pool,self.a) as conn:
            for kind in ('clarification','confirmation'):
                interaction,control=str(uuid4()),str(uuid4());choices.append((interaction,control))
                conn.execute('''INSERT INTO app.agent_interactions(id,owner_id,conversation_id,turn_id,kind,status,question,payload,created_at)
                    VALUES(%s,%s,%s,%s,%s,'pending','Synthetic pending question',%s,%s)''',
                    (interaction,self.a.id,cid,tid,kind,Jsonb({'controls':[{'id':control,'kind':'confirm','label':'Continue'}],'action_ids':[]}),now()))
        self.age_capture(cid)
        for interaction,control in choices:
            response,_=self.message(cid,interaction_id=interaction,control_id=control)
            self.assertEqual(response.status_code,409,response.text)
        with owned_transaction(self.pool,self.a) as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s',(self.a.id,cid)).fetchone()['n'],1)

    def test_retirement_is_idempotent_and_permanent_never_retired(self):
        cid=self.conversation(temporary=True);self.lifecycle_message(cid)
        for _ in range(2):self.assertEqual(self.client.post(f'/chat/conversations/{cid}/retire',headers=self.headers_a).status_code,204)
        self.assertEqual(self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a).status_code,409)
        with self.maintenance_pool.connection() as conn:conn.execute('SELECT app.cleanup_temporary_conversations()')
        with owned_transaction(self.pool,self.a) as conn:
            self.assertIsNotNone(conn.execute('SELECT history_deleted_at FROM app.conversations WHERE owner_id=%s AND id=%s',(self.a.id,cid)).fetchone()['history_deleted_at'])
        permanent=self.conversation();self.lifecycle_message(permanent)
        before=self.client.get(f'/chat/conversations/{permanent}',headers=self.headers_a).json()
        self.client.post(f'/chat/conversations/{permanent}/retire',headers=self.headers_a)
        self.assertEqual(self.client.get(f'/chat/conversations/{permanent}',headers=self.headers_a).json(),before)

    def test_cleanup_batches_across_two_owners_are_bounded(self):
        for user,count in ((self.a,15),(self.b,13)):
            with owned_transaction(self.pool,user) as conn:
                with conn.cursor() as cursor:
                    cursor.executemany("""INSERT INTO app.conversations(id,owner_id,title,created_at,updated_at,is_temporary,temporary_managed,last_user_activity_at)
                        VALUES(%s,%s,'Synthetic expired batch',now(),now(),true,true,now()-interval '25 hours')""",[(str(uuid4()),user.id) for _ in range(count)])
        results=[]
        for _ in range(3):
            with self.maintenance_pool.connection() as conn:
                results.append(conn.execute('SELECT app.cleanup_temporary_conversations() AS n').fetchone()['n'])
        self.assertEqual(results,[25,3,0])
        for user,count in ((self.a,15),(self.b,13)):
            with owned_transaction(self.pool,user) as conn:
                self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.conversations WHERE owner_id=%s AND history_deleted_at IS NOT NULL',(user.id,)).fetchone()['n'],count)

    def test_confirmed_ai_creation_survives_history_cleanup(self):
        cid=self.conversation(temporary=True)
        _,_,block,_=self.planned(cid)
        response,_=self.confirm(cid,block)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['status'],'succeeded')
        before=self.client.get('/items',headers=self.headers_a).json()
        self.assertEqual(len(before),1)
        self.age_capture(cid)
        with self.maintenance_pool.connection() as conn:conn.execute('SELECT app.cleanup_temporary_conversations()')
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),before)
        self.assertEqual(self.client.get('/items',headers=self.headers_b).json(),[])

    def test_worker_completion_does_not_extend_accepted_user_activity(self):
        from backend.chat_schemas import MessageCreate,AssistantTurn,TextBlock
        cid=self.conversation(temporary=True);store=Conversations(self.pool,self.a);stamp=now()
        with patch('backend.postgres.conversations.now',return_value=stamp):
            turn,_=store.claim(cid,MessageCreate(client_message_id=uuid4(),text='Synthetic worker input',timezone='UTC',source='quick_capture'))
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute('UPDATE app.chat_turns SET lease_expires_at=%s WHERE owner_id=%s AND id=%s',
                (stamp+timedelta(hours=3),self.a.id,turn['id']))
        envelope=AssistantTurn(conversation_id=cid,turn_id=turn['id'],message_id=turn['assistant_message_id'],blocks=[TextBlock(text='Synthetic completed reply')]).model_dump(mode='json')
        with patch('backend.postgres.conversations.now',return_value=stamp+timedelta(hours=2)):
            store.finish(turn,envelope,'Synthetic completed reply')
        with owned_transaction(self.pool,self.a) as conn:
            saved=conn.execute('SELECT last_user_activity_at,updated_at FROM app.conversations WHERE owner_id=%s AND id=%s',(self.a.id,cid)).fetchone()
            self.assertEqual(saved['last_user_activity_at'],stamp)
            self.assertEqual(saved['updated_at'],stamp+timedelta(hours=2))
