"""Opt-in, non-destructive real PostgreSQL checks using only dehaze_api.

Set RUN_DEVELOPMENT_CHAT_TESTS=1 only for the authorized development database.
Creates two unique owners per test; deletes only those exact canary roots.
Never creates/drops databases, roles or tables, or runs migrations.
"""
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from backend.auth import CurrentUser
from backend.postgres.app import create_app
from backend.postgres.database import make_pool,check_runtime
from backend.postgres.tests.test_auth import token
from backend.postgres.tests.chat_checks import ChatChecks
from backend.postgres.tests.scheduling_checks import SchedulingChecks
from backend.postgres.tests.calendar_checks import CalendarChecks


@unittest.skipUnless(os.getenv('RUN_DEVELOPMENT_CHAT_TESTS')=='1','Opt-in development database check; no production access.')
class DevelopmentChatTests(CalendarChecks,SchedulingChecks,ChatChecks,unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = make_pool()
        cls.addClassCleanup(cls.pool.close)
        cls.pool.open(wait=True)
        check_runtime(cls.pool)
        cls.key = rsa.generate_private_key(public_exponent=65537,key_size=2048)

    def setUp(self):
        created = []
        def cleanup():
            failed = []
            for user in created:
                try:
                    with self.pool.connection() as conn,conn.transaction():
                        conn.execute("SELECT set_config('app.user_id',%s,true)",(str(user.id),))
                        conn.execute('DELETE FROM app.app_users WHERE id=%s',(user.id,))
                except Exception:
                    print('Canary cleanup failed; exact generated owner: '+str(user.id),file=sys.stderr)
                    failed.append(str(user.id))
            if failed: raise RuntimeError('Canary cleanup failed for: '+', '.join(failed))
        self.addCleanup(cleanup)
        self.a,self.b = CurrentUser(uuid4()),CurrentUser(uuid4())
        for user in (self.a,self.b):
            with self.pool.connection() as conn,conn.transaction():
                conn.execute("SELECT set_config('app.user_id',%s,true)",(str(user.id),))
                if conn.execute('SELECT id FROM app.app_users WHERE id=%s',(user.id,)).fetchone(): raise RuntimeError('Canary UUID already exists; never reuse an existing owner.')
                conn.execute('INSERT INTO app.app_users(id) VALUES(%s)',(user.id,))
                created.append(user)
        self.enterContext(patch.dict(os.environ,{'SUPABASE_URL':'https://synthetic.supabase.co'}))
        keys = self.enterContext(patch('backend.auth.signing_keys'))
        keys.return_value.get_signing_key_from_jwt.return_value = SimpleNamespace(key=self.key.public_key())
        self.headers_a = {'Authorization':'Bearer '+token(self.key,self.a.id)}
        self.headers_b = {'Authorization':'Bearer '+token(self.key,self.b.id)}
        self.client = self.enterContext(TestClient(create_app(pool=self.pool)))
        self.enterContext(patch('backend.postgres.chat.provider.generate_reply',side_effect=AssertionError('An unmocked model request is forbidden in tests.')))
