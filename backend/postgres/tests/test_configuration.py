import os
import unittest
from unittest.mock import MagicMock, patch
from backend.postgres.database import connection_url, check_runtime,require_production_database
from backend import database


class ConfigurationTests(unittest.TestCase):
    def test_production_without_database_cannot_select_sqlite(self):
        for mode in ('production','staging'):
            with patch.dict(os.environ,{'APP_ENV':mode,'DATABASE_URL':''}):
                with self.assertRaises(RuntimeError): require_production_database()
        with patch.dict(os.environ,{'APP_ENV':'development','DATABASE_URL':''}): require_production_database()
    def test_remote_connections_require_explicit_tls_and_do_not_expose_credentials(self):
        with patch.dict(os.environ, {'DATABASE_URL':'postgresql://user:synthetic-private-password@remote.invalid/db'}):
            with self.assertRaises(RuntimeError) as error:
                connection_url()
            self.assertNotIn('synthetic-private-password', str(error.exception))
        with patch.dict(os.environ, {'DATABASE_URL':'postgresql://user:synthetic@remote.invalid/db?sslmode=require'}):
            self.assertTrue(connection_url().startswith('postgresql://'))

    def test_admin_runtime_role_is_rejected_before_queries_to_user_tables(self):
        for role in ({'rolsuper':True,'rolbypassrls':False}, {'rolsuper':False,'rolbypassrls':True}):
            pool = MagicMock()
            conn = pool.connection.return_value.__enter__.return_value
            conn.execute.return_value.fetchone.return_value = role
            with self.assertRaises(RuntimeError):
                check_runtime(pool)
            self.assertEqual(conn.execute.call_count,1)

    def test_postgres_mode_cannot_fall_back_to_sqlite(self):
        with patch.dict(os.environ, {'DATABASE_URL':'postgresql://user:synthetic@localhost/db'}), patch('backend.database.sqlite3.connect') as connect:
            with self.assertRaises(RuntimeError):
                database.get_connection()
            connect.assert_not_called()
