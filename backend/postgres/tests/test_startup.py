"""Sanitized lifespan failures. Uses mocks, never a database or provider."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from psycopg.errors import InsufficientPrivilege
from psycopg_pool import PoolTimeout
from backend.postgres.app import create_app
from backend.postgres.database import RuntimeValidationError, check_runtime


class StartupTests(unittest.TestCase):
    secret = 'postgresql://user:PRIVATE_PASSWORD@host/db?token=PRIVATE_TOKEN'

    def test_failures_identify_stage_without_exception_text(self):
        cases=[('configuration',ValueError(self.secret),'invalid_database_configuration'),
               ('pool_open',PoolTimeout(self.secret),'pool_timeout'),
               ('runtime_validation',InsufficientPrivilege(self.secret),'database_permission_denied'),
               ('runtime_validation',RuntimeValidationError('migration_checksum_mismatch',self.secret),'migration_checksum_mismatch'),
               ('cleanup_initialization',ImportError(self.secret),'startup_dependency_missing')]
        for stage,error,code in cases:
            with self.subTest(stage=stage,code=code):
                pool=MagicMock()
                with patch('backend.postgres.app.database.make_pool',return_value=pool) as factory, \
                     patch('backend.postgres.app.database.check_runtime') as validate, \
                     patch('backend.services.conversation_cleanup.start') as cleanup:
                    if stage=='configuration':factory.side_effect=error
                    elif stage=='pool_open':pool.open.side_effect=error
                    elif stage=='runtime_validation':validate.side_effect=error
                    else:cleanup.side_effect=error
                    with self.assertLogs('backend.postgres.app',level='ERROR') as logs:
                        with self.assertRaises(RuntimeError) as failure:
                            with TestClient(create_app()):pass
                    text=str(failure.exception)+' '.join(logs.output)
                    self.assertIn('stage='+stage,text);self.assertIn('code='+code,text)
                    self.assertNotIn('PRIVATE',text);self.assertNotIn('postgresql://',text)
                    self.assertTrue(failure.exception.__suppress_context__)
                    if stage!='configuration':pool.close.assert_called_once()

    def test_successful_managed_lifespan_closes_both_pools(self):
        pool=MagicMock();cleanup=MagicMock()
        with patch('backend.postgres.app.database.make_pool',return_value=pool), \
             patch('backend.postgres.app.database.check_runtime') as validate, \
             patch('backend.services.conversation_cleanup.start',return_value=cleanup):
            with TestClient(create_app()) as client:
                self.assertEqual(client.get('/health/live').status_code,200)
                validate.assert_called_once_with(pool)
            cleanup.shutdown.assert_called_once_with(wait=True)
            pool.close.assert_called_once()

    def test_migration_missing_and_mismatch_remain_fail_closed(self):
        for applied,code in [([], 'migration_missing'),([{'version':'0004.sql','checksum':'different'}],'migration_checksum_mismatch')]:
            pool=MagicMock();conn=pool.connection.return_value.__enter__.return_value
            role=MagicMock();role.fetchone.return_value={'rolsuper':False,'rolbypassrls':False}
            rows=MagicMock();rows.__iter__.return_value=iter(applied)
            conn.execute.side_effect=[role,rows]
            with TemporaryDirectory() as folder:
                path=Path(folder)/'0004.sql'
                path.write_bytes(b'SELECT 1;\n')
                with patch('backend.postgres.migrate.migration_files',return_value=[(path,'expected')]):
                    with self.assertRaises(RuntimeValidationError) as failure:check_runtime(pool)
            self.assertEqual(failure.exception.code,code)
