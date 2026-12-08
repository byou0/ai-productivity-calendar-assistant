"""Real PostgreSQL lifecycle checks; mixed into disposable-database tests only."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from unittest.mock import patch
from backend.postgres.conversations import Conversations
from backend.postgres.database import owned_transaction
from backend.postgres import items
from backend.schemas import ItemCreate


class LifecycleChecks:
    def lifecycle_message(self,cid):
        with patch('backend.postgres.chat.provider.generate_reply',return_value='Synthetic saved reply'):
            return self.message(cid)

    def age_capture(self, cid):
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute("UPDATE app.conversations SET last_user_activity_at=clock_timestamp()-interval '25 hours' WHERE owner_id=%s AND id=%s",(self.a.id,cid))

    def test_temporary_expiration_rejects_operations_and_cross_owner(self):
        cid=self.conversation(temporary=True)
        response,_=self.lifecycle_message(cid)
        self.assertEqual(response.status_code,200)
        tid=response.json()['user_message']['turn_id']
        self.age_capture(cid)
        url=f'/chat/conversations/{cid}'
        requests=[('get',url,None),('post',url+'/promote',None),
                  ('post',url+'/messages',{'client_message_id':str(uuid4()),'text':'Synthetic followup','timezone':'UTC','source':'quick_capture'}),
                  ('post',url+f'/turns/{tid}/retry',{'retry_request_id':str(uuid4())}),
                  ('post',url+f'/turns/{tid}/undo',{'request_id':str(uuid4())})]
        for method,path,body in requests:
            kwargs={'headers':self.headers_a}
            if body is not None: kwargs['json']=body
            reply=getattr(self.client,method)(path,**kwargs)
            self.assertEqual(reply.status_code,409,reply.text)
            self.assertEqual(reply.json()['detail']['code'],'conversation_expired')
        self.assertEqual(self.client.post(url+'/retire',headers=self.headers_b).status_code,404)

    def test_temporary_cleanup_preserves_items_and_tombstone(self):
        cid=self.conversation(temporary=True)
        self.lifecycle_message(cid)
        item=items.create(self.pool,self.a,ItemCreate(title='Survives expiration',type='note',section='inbox'))
        self.age_capture(cid)
        barrier=Barrier(2)
        def clean(_):
            with self.maintenance_pool.connection() as conn:
                barrier.wait(timeout=15)
                return conn.execute('SELECT pg_backend_pid() AS pid,app.cleanup_temporary_conversations() AS n').fetchone()
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes=list(executor.map(clean,range(2)))
        self.assertEqual(len({row['pid'] for row in outcomes}),2)
        self.assertEqual(sum(row['n'] for row in outcomes),1)
        with owned_transaction(self.pool,self.a) as conn:
            row=conn.execute('SELECT * FROM app.conversations WHERE owner_id=%s AND id=%s',(self.a.id,cid)).fetchone()
            self.assertIsNotNone(row['history_deleted_at'])
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.chat_messages WHERE owner_id=%s AND conversation_id=%s',(self.a.id,cid)).fetchone()['n'],0)
            self.assertIsNotNone(items.get(conn,self.a,item['id']))
        self.assertEqual(self.client.post('/chat/conversations',headers=self.headers_a,json={'client_conversation_id':cid,'is_temporary':True}).status_code,409)

    def test_permanent_and_protected_history_not_purged(self):
        cid=self.conversation(temporary=True)
        self.lifecycle_message(cid)
        self.assertEqual(self.client.post(f'/chat/conversations/{cid}/promote',headers=self.headers_a).status_code,200)
        self.assertEqual(self.client.post(f'/chat/conversations/{cid}/retire',headers=self.headers_a).status_code,204)
        self.age_capture(cid)
        protected=self.conversation(temporary=True)
        self.age_capture(protected)
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute('UPDATE app.conversations SET temporary_managed=false WHERE owner_id=%s AND id=%s',(self.a.id,protected))
        with self.maintenance_pool.connection() as conn: conn.execute('SELECT app.cleanup_temporary_conversations()')
        self.assertEqual(self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a).status_code,200)
        with owned_transaction(self.pool,self.a) as conn:
            self.assertIsNone(conn.execute('SELECT history_deleted_at FROM app.conversations WHERE owner_id=%s AND id=%s',(self.a.id,protected)).fetchone()['history_deleted_at'])

    def test_cleanup_skips_live_processing_and_promotion_is_atomic(self):
        from backend.chat_schemas import MessageCreate
        cid=self.conversation(temporary=True)
        store=Conversations(self.pool,self.a)
        turn,_=store.claim(cid,MessageCreate(client_message_id=uuid4(),text='In flight',source='quick_capture',timezone='UTC'))
        self.age_capture(cid)
        with self.maintenance_pool.connection() as conn: conn.execute('SELECT app.cleanup_temporary_conversations()')
        with owned_transaction(self.pool,self.a) as conn:
            self.assertIsNone(conn.execute('SELECT history_deleted_at FROM app.conversations WHERE owner_id=%s AND id=%s',(self.a.id,cid)).fetchone()['history_deleted_at'])
            store.fenced(conn,turn)
        visible=self.client.get(f'/chat/conversations/{cid}',headers=self.headers_a)
        self.assertEqual(visible.status_code,200,visible.text)
        self.assertEqual(visible.json()['messages'][-1]['status'],'processing')
        self.assertEqual(self.client.get(f'/chat/conversations/{cid}',headers=self.headers_b).status_code,404)
        rejected=self.client.post(f'/chat/conversations/{cid}/messages',headers=self.headers_a,json={'client_message_id':str(uuid4()),'text':'Cannot renew expired capture'})
        self.assertEqual(rejected.status_code,409,rejected.text)
        fresh=self.conversation(temporary=True)
        with ThreadPoolExecutor(max_workers=2) as executor:
            promotion=executor.submit(store.promote,fresh)
            def sweep():
                with self.maintenance_pool.connection() as conn: conn.execute('SELECT app.cleanup_temporary_conversations()')
            cleanup=executor.submit(sweep)
            promotion.result();cleanup.result()
        self.assertFalse(store.detail(fresh)['is_temporary'])
