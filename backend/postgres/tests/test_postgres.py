"""Real PostgreSQL tests. Skipped without an explicitly configured LOCAL admin URL.

Creates/drops only a unique dehaze_test_* database and dehaze_test_* runtime role.
Never points the application at an existing user database or live Supabase.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch
from urllib.parse import urlparse
from uuid import uuid4
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from fastapi.testclient import TestClient
from backend.auth import CurrentUser
from backend.postgres.app import create_app
from backend.postgres.database import owned_transaction, check_runtime
from backend.postgres.migrate import migrate, migration_files
from backend.postgres import items
from backend.schemas import ItemCreate, ItemUpdate
from backend.services.records import RecordConflict
from backend.postgres.tests.test_auth import token
from types import SimpleNamespace
from backend.postgres.tests.chat_checks import ChatChecks
from backend.postgres.tests.scheduling_checks import SchedulingChecks
from backend.postgres.tests.calendar_checks import CalendarChecks
from backend.postgres.tests.lifecycle_checks import LifecycleChecks
from backend.postgres.tests.brief_checks import BriefChecks


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'), 'Real PostgreSQL unavailable: set TEST_POSTGRES_ADMIN_URL to a disposable LOCAL administrator connection.')
class PostgresTests(BriefChecks,LifecycleChecks,CalendarChecks, SchedulingChecks, ChatChecks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin = os.environ['TEST_POSTGRES_ADMIN_URL']
        if urlparse(admin).hostname not in ('localhost','127.0.0.1','::1'):
            raise RuntimeError('These integration tests require a local disposable PostgreSQL server, not Supabase.')
        cls.admin = admin
        cls.name = 'dehaze_test_' + uuid4().hex
        cls.password = uuid4().hex
        cls.pool = None
        cls.maintenance_pool = None
        cls.maintenance_name = cls.name + '_maintenance'
        cls.addClassCleanup(cls.cleanup)
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(cls.name)))
            for role in (cls.name,cls.maintenance_name):
                conn.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS NOINHERIT').format(sql.Identifier(role),sql.Literal(cls.password)))
        cls.migration_url = make_conninfo(admin, dbname=cls.name)
        migrate(cls.migration_url)
        migrate(cls.migration_url)  # Repeatability, no destructive recreation.
        with psycopg.connect(cls.migration_url, autocommit=True) as conn:
            for statement in ('GRANT USAGE ON SCHEMA app TO {}', 'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA app TO {}', 'GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA app TO {}', 'REVOKE INSERT,UPDATE,DELETE ON app.schema_migrations FROM {}'):
                conn.execute(sql.SQL(statement).format(sql.Identifier(cls.name)))
            conn.execute(sql.SQL('GRANT EXECUTE ON FUNCTION app.current_owner() TO {}').format(sql.Identifier(cls.name)))
            conn.execute(sql.SQL('GRANT USAGE ON SCHEMA app TO {}').format(sql.Identifier(cls.maintenance_name)))
            conn.execute(sql.SQL('GRANT EXECUTE ON FUNCTION app.cleanup_temporary_conversations() TO {}').format(sql.Identifier(cls.maintenance_name)))
        cls.runtime_url = make_conninfo(admin, dbname=cls.name, user=cls.name, password=cls.password)
        cls.pool = ConnectionPool(cls.runtime_url, min_size=1, max_size=4, kwargs={'autocommit':True,'row_factory':dict_row, 'options':'-c search_path=app,pg_catalog -c statement_timeout=10000 -c lock_timeout=5000'})
        cls.pool.wait()
        cls.maintenance_pool = ConnectionPool(make_conninfo(admin,dbname=cls.name,user=cls.maintenance_name,password=cls.password),min_size=1,max_size=2,kwargs={'autocommit':True,'row_factory':dict_row})
        cls.maintenance_pool.wait()
        from backend.postgres.maintenance import check_identity
        check_identity(cls.maintenance_pool)
        check_runtime(cls.pool)
        from cryptography.hazmat.primitives.asymmetric import rsa
        cls.key = rsa.generate_private_key(public_exponent=65537,key_size=2048)

    @classmethod
    def cleanup(cls):
        if cls.pool: cls.pool.close()
        if cls.maintenance_pool: cls.maintenance_pool.close()
        # Identifiers originate only from this fixture's UUID; no user data is deleted.
        if not cls.name.startswith('dehaze_test_'): raise RuntimeError('Unsafe cleanup target')
        with psycopg.connect(cls.admin, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(cls.name)))
            for role in (cls.name,cls.maintenance_name):
                conn.execute(sql.SQL('DROP ROLE IF EXISTS {}').format(sql.Identifier(role)))

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'SUPABASE_URL':'https://synthetic.supabase.co'}))
        keys = self.enterContext(patch('backend.auth.signing_keys'))
        keys.return_value.get_signing_key_from_jwt.return_value = SimpleNamespace(key=self.key.public_key())
        self.a, self.b = CurrentUser(uuid4()), CurrentUser(uuid4())
        self.headers_a = {'Authorization':'Bearer '+token(self.key,self.a.id)}
        self.headers_b = {'Authorization':'Bearer '+token(self.key,self.b.id)}
        self.client = self.enterContext(TestClient(create_app(pool=self.pool)))
        self.enterContext(patch('backend.postgres.chat.provider.generate_reply',side_effect=AssertionError('An unmocked model request is forbidden in tests.')))

    def test_items_captures_and_cross_user_access(self):
        created = self.client.post('/captures',json={'text':'Original thought'},headers=self.headers_a)
        self.assertEqual(created.status_code,201,created.text)
        capture, item = created.json()['capture'], created.json()['items'][0]
        self.assertEqual(self.client.get('/items',headers=self.headers_b).json(),[])
        for method,path,body in [('GET',f"/items/{item['id']}",None),('PATCH',f"/items/{item['id']}",{'title':'Not yours'}),('DELETE',f"/items/{item['id']}",None),('GET',f"/captures/{capture['id']}",None)]:
            self.assertEqual(self.client.request(method,path,json=body,headers=self.headers_b).status_code,404)
        changed = self.client.patch(f"/items/{item['id']}",headers=self.headers_a,json={'title':'Organized','type':'task','section':'in_focus','priority':'high','expected_revision':item['revision']})
        self.assertEqual(changed.status_code,200,changed.text)
        self.assertEqual(self.client.get(f"/captures/{capture['id']}",headers=self.headers_a).json()['capture']['text'],'Original thought')
        self.assertEqual(self.client.delete(f"/items/{item['id']}",headers=self.headers_a).status_code,204)
        self.assertEqual(self.client.get(f"/captures/{capture['id']}",headers=self.headers_a).json()['items'],[])

    def test_rls_and_composite_foreign_key_enforcement(self):
        capture = items.create_capture(self.pool,self.a,type('Capture',(),{'text':'Owned A'})())['capture']
        other = items.create(self.pool,self.b,ItemCreate(title='Owned B',type='task'))
        with owned_transaction(self.pool,self.b) as conn:
            self.assertIsNone(conn.execute('SELECT * FROM app.captures WHERE id=%s',(capture['id'],)).fetchone())
            with self.assertRaises(psycopg.errors.ForeignKeyViolation), conn.transaction():
                conn.execute('UPDATE app.items SET capture_id=%s WHERE id=%s',(capture['id'],other['id']))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute('UPDATE app.items SET owner_id=%s WHERE id=%s',(self.a.id,other['id']))
        with self.pool.connection() as conn:
            self.assertIsNone(conn.execute('SELECT app.current_owner() AS owner').fetchone()['owner'])
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.items').fetchone()['n'],0)

    def test_atomic_capture_rollback(self):
        with patch.object(items,'insert',side_effect=ValueError('synthetic failure')), self.assertRaises(ValueError):
            items.create_capture(self.pool,self.a,type('Capture',(),{'text':'Rollback'})())
        with owned_transaction(self.pool,self.a) as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.captures').fetchone()['n'],0)

    def test_completion_reopening_archive_priority_patch_null(self):
        item = items.create(self.pool,self.a,ItemCreate(title='Task',type='task',section='in_focus',priority='urgent',description='Details',due_date='2026-12-08'))
        complete = items.update(self.pool,self.a,item['id'],ItemUpdate(completed=True,expected_revision=item['revision']))
        self.assertEqual(complete['section'],'cleared')
        reopened = items.update(self.pool,self.a,item['id'],ItemUpdate(completed=False,description=None,archived=True))
        self.assertEqual(reopened['section'],'in_focus'); self.assertEqual(reopened['priority'],'urgent')
        self.assertIsNone(reopened['description']); self.assertIsNotNone(reopened['archived_at'])
        self.assertEqual(items.listing(self.pool,self.a),[])
        self.assertEqual(len(items.listing(self.pool,self.a,archived=True)),1)

    def test_concurrent_updates_reject_stale_revision(self):
        item = items.create(self.pool,self.a,ItemCreate(title='Concurrent',type='task'))
        def update(title):
            try:
                items.update(self.pool,self.a,item['id'],ItemUpdate(title=title,expected_revision=item['revision']))
                return 'saved'
            except RecordConflict: return 'conflict'
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertCountEqual(executor.map(update,['First','Second']),['saved','conflict'])

    def test_migrations_are_complete_and_runtime_is_not_admin(self):
        with psycopg.connect(self.migration_url) as conn:
            rows = conn.execute('SELECT version,checksum FROM app.schema_migrations ORDER BY version').fetchall()
            self.assertEqual(rows,[(path.name,checksum) for path,checksum in migration_files()])
        check_runtime(self.pool)

    def test_undated_notification_creation_rolls_back_without_sqlite_fallback(self):
        response = self.client.post('/items',headers=self.headers_a,json={'title':'Notifications unavailable','type':'task','notification':{'enabled':True,'offset_minutes':0,'date_hour':9,'timezone':'UTC'}})
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
