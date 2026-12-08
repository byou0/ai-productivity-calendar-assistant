"""Importer integration on a disposable LOCAL database only; never Supabase."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from unittest.mock import patch
import os
import unittest
import psycopg

from backend.postgres.tests import test_postgres as local
from backend.postgres.tests.import_fixture import fixture
from backend.postgres import import_sqlite as importer, items
from backend.postgres.database import owned_transaction
from backend.schemas import ItemCreate


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'),'Disposable local PostgreSQL is required; never use development Supabase.')
class ImportPostgresTests(unittest.TestCase):
    cleanup=classmethod(local.PostgresTests.cleanup.__func__)

    @classmethod
    def setUpClass(cls):
        local.PostgresTests.setUpClass.__func__(cls)
        with psycopg.connect(cls.migration_url,autocommit=True) as conn:
            conn.execute('CREATE SCHEMA auth')
            conn.execute('CREATE TABLE auth.users(id uuid PRIMARY KEY,email text NOT NULL)')

    def setUp(self):
        local.PostgresTests.setUp(self)
        folder=self.enterContext(TemporaryDirectory());self.source=Path(folder)/'source.sqlite3'
        self.ids=fixture(self.source);self.email='synthetic-import@example.test'
        with psycopg.connect(self.migration_url,autocommit=True) as conn:
            conn.execute('INSERT INTO auth.users(id,email) VALUES(%s,%s)',(self.a.id,self.email))
        with owned_transaction(self.pool,self.a) as conn:
            conn.execute("INSERT INTO app.calendar_accounts(id,owner_id,generation,credentials) VALUES(%s,%s,'preserve-generation','preserve-encrypted-credentials')",(str(self.a.id),self.a.id))
        self.manifest=importer.inspect(self.source,self.a.id,self.email,self.runtime_url,self.migration_url)

    def apply(self, manifest=None):
        manifest=manifest or self.manifest
        return importer.apply(manifest,self.a.id,manifest['source']['sha256'],True,self.runtime_url,self.migration_url)

    def test_complete_import_history_archive_rendering_and_isolation(self):
        self.apply()
        with owned_transaction(self.pool,self.a) as conn:
            mapping={(r['entity'],r['source_id']):r['destination_id'] for r in conn.execute('SELECT * FROM app.workspace_import_mappings WHERE owner_id=%s',(self.a.id,))}
            marks=conn.execute('SELECT * FROM app.recurrence_marks WHERE owner_id=%s ORDER BY occurrence_date',(self.a.id,)).fetchall()
            self.assertEqual(len(marks),3);self.assertEqual(sum(m['deleted_at'] is not None for m in marks),1)
            rule=conn.execute('SELECT schedule FROM app.recurrence_rules WHERE owner_id=%s AND item_id IS NOT NULL',(self.a.id,)).fetchone()
            self.assertEqual(rule['schedule']['day_of_month'],31)
            self.assertEqual(conn.execute('SELECT credentials FROM app.calendar_accounts WHERE owner_id=%s',(self.a.id,)).fetchone()['credentials'],'preserve-encrypted-credentials')
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.items WHERE owner_id=%s',(self.a.id,)).fetchone()['n'],2)
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.conversations WHERE owner_id=%s',(self.a.id,)).fetchone()['n'],1)
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.reminders WHERE owner_id=%s',(self.a.id,)).fetchone()['n'],2)
        cid=mapping['conversations',self.ids['permanent']]
        detail=self.client.get('/chat/conversations/'+cid,headers=self.headers_a)
        self.assertEqual(detail.status_code,200,detail.text)
        self.assertEqual(len(detail.json()['messages']),2)
        self.assertIsNotNone(detail.json()['archived_import_id'])
        self.assertEqual(detail.json()['messages'][1]['envelope']['blocks'][1]['retryable'],False)
        self.assertEqual(self.client.get('/chat/conversations/'+cid,headers=self.headers_b).status_code,404)
        self.assertNotIn(('conversations',self.ids['temporary']),mapping)
        for suffix,body in [('/messages',{'client_message_id':str(uuid4()),'text':'No replay','timezone':'UTC'}),
            (f"/actions/{mapping['agent_actions',self.ids['action']]}/undo",{'request_id':str(uuid4())}),
            (f"/turns/{mapping['chat_turns',self.ids['turn']]}/retry",{'retry_request_id':str(uuid4())})]:
            response=self.client.post('/chat/conversations/'+cid+suffix,headers=self.headers_a,json=body)
            self.assertEqual(response.status_code,409,response.text)
            self.assertEqual(response.json()['detail']['code'],'conversation_archived')
        with owned_transaction(self.pool,self.b) as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.workspace_import_archive').fetchone()['n'],0)

    def test_duplicate_and_changed_destination_rejected(self):
        items.create(self.pool,self.a,ItemCreate(title='Added after review',type='note'))
        with self.assertRaises(importer.ImportRefused):self.apply()
        manifest=importer.inspect(self.source,self.a.id,self.email,self.runtime_url,self.migration_url)
        self.apply(manifest)
        with self.assertRaises(importer.ImportRefused):self.apply(manifest)

    def test_owner_can_delete_imported_conversation_without_deleting_workspace(self):
        self.apply()
        with owned_transaction(self.pool,self.a) as conn:
            cid=str(conn.execute('SELECT id FROM app.conversations WHERE owner_id=%s',
                (self.a.id,)).fetchone()['id'])
            message_id=str(conn.execute("SELECT id FROM app.chat_messages WHERE owner_id=%s AND role='user'",
                (self.a.id,)).fetchone()['id'])
            tables=('items','captures','routines','recurrence_rules','recurrence_marks','reminders',
                'calendar_accounts','workspace_imports','workspace_import_mappings','workspace_import_archive')
            before={table:conn.execute(f'SELECT count(*) AS n FROM app.{table} WHERE owner_id=%s',
                (self.a.id,)).fetchone()['n'] for table in tables}
        url='/chat/conversations/'+cid
        self.assertEqual(self.client.delete(url).status_code,401)
        self.assertEqual(self.client.delete(url,headers=self.headers_b).status_code,404)
        self.assertEqual(self.client.get(url,headers=self.headers_a).status_code,200)
        # Read-only history cannot be continued or promoted before deletion.
        for suffix,body in [('/messages',{'client_message_id':str(uuid4()),'text':'Change history','timezone':'UTC'}),
                            ('/promote',{})]:
            response=self.client.post(url+suffix,headers=self.headers_a,json=body)
            self.assertEqual(response.status_code,409,response.text)
            self.assertEqual(response.json()['detail']['code'],'conversation_archived')
        # PostgreSQL has no message-edit endpoint; imported messages remain unchanged.
        response=self.client.patch(url+'/messages/'+message_id,headers=self.headers_a,json={'text':'Edited'})
        self.assertEqual(response.status_code,503,response.text)
        self.assertEqual(response.json()['detail']['code'],'repository_not_migrated')
        self.assertEqual(self.client.get(url,headers=self.headers_a).json()['messages'][0]['text'],'Historical user')
        response=self.client.delete(url,headers=self.headers_a)
        self.assertEqual(response.status_code,204,response.text)
        self.assertEqual(self.client.get(url,headers=self.headers_a).status_code,404)
        self.assertEqual(self.client.delete(url,headers=self.headers_a).status_code,404)
        with owned_transaction(self.pool,self.a) as conn:
            for table in ('conversations','chat_messages','chat_turns','chat_tool_executions',
                          'agent_actions','agent_interactions','agent_undo_requests','chat_retry_requests'):
                self.assertEqual(conn.execute(f'SELECT count(*) AS n FROM app.{table} WHERE owner_id=%s',
                    (self.a.id,)).fetchone()['n'],0,table)
            for table,count in before.items():
                self.assertEqual(conn.execute(f'SELECT count(*) AS n FROM app.{table} WHERE owner_id=%s',
                    (self.a.id,)).fetchone()['n'],count,table)

    def test_failed_import_rolls_back_everything(self):
        original=importer.insert
        def fail(conn,table,fields):
            if table=='recurrence_rules':raise RuntimeError('Synthetic rollback')
            return original(conn,table,fields)
        with patch.object(importer,'insert',side_effect=fail):
            with self.assertRaises(RuntimeError):self.apply()
        with importer.connection(self.runtime_url,self.a.id) as conn:
            self.assertEqual(importer.destination_state(conn,self.a.id),self.manifest['destination_before'])
        self.apply()  # Rolled-back ledger/UUID mappings do not block a clean retry.

    def test_normal_new_conversation_remains_writable(self):
        self.apply();cid=str(uuid4())
        self.assertEqual(self.client.post('/chat/conversations',headers=self.headers_a,json={'client_conversation_id':cid}).status_code,200)
        with patch('backend.postgres.chat.provider.generate_reply',return_value='Normal new response'):
            response=self.client.post(f'/chat/conversations/{cid}/messages',headers=self.headers_a,
                json={'client_message_id':str(uuid4()),'text':'A new request','timezone':'UTC'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['status'],'succeeded')
