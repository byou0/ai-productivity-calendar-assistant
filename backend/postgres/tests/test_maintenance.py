"""Offline fail-closed scheduler tests; no database or provider calls."""
import unittest
from unittest.mock import patch, MagicMock
from backend.services import conversation_cleanup
from backend.postgres.maintenance import check_identity


class MaintenanceTests(unittest.TestCase):
    def test_missing_maintenance_credentials_does_not_fall_back(self):
        with patch.dict('os.environ',{'CHAT_CLEANUP_ENABLED':'1','CHAT_MAINTENANCE_DATABASE_URL':''}), \
             patch('backend.postgres.maintenance.make_pool') as make, \
             self.assertLogs(conversation_cleanup.log,level='WARNING'):
            self.assertIsNone(conversation_cleanup.start(postgres=True))
            make.assert_not_called()

    def test_unsafe_identity_disables_cleanup_without_breaking_api_startup(self):
        pool=MagicMock()
        with patch.dict('os.environ',{'CHAT_CLEANUP_ENABLED':'1','CHAT_MAINTENANCE_DATABASE_URL':'configured'}), \
             patch('backend.postgres.maintenance.make_pool',return_value=pool), \
             patch('backend.postgres.maintenance.check_identity',side_effect=RuntimeError('unsafe')), \
             self.assertLogs(conversation_cleanup.log,level='ERROR'):
            self.assertIsNone(conversation_cleanup.start(postgres=True))
            pool.close.assert_called_once()

    def test_maintenance_rejects_privileged_roles_before_sweeping(self):
        pool=MagicMock()
        conn=pool.connection.return_value.__enter__.return_value
        conn.execute.return_value.fetchone.return_value={'oid':1,'rolsuper':False,'rolbypassrls':True,
            'rolinherit':False,'rolcreatedb':False,'rolcreaterole':False,'rolreplication':False}
        with self.assertRaises(RuntimeError):check_identity(pool)
        self.assertEqual(conn.execute.call_count,1)

    def test_shutdown_closes_separate_maintenance_pool(self):
        pool=MagicMock()
        with patch.dict('os.environ',{'CHAT_CLEANUP_ENABLED':'1','CHAT_MAINTENANCE_DATABASE_URL':'configured'}), \
             patch('backend.postgres.maintenance.make_pool',return_value=pool), \
             patch('backend.postgres.maintenance.check_identity'), \
             patch.object(conversation_cleanup,'BackgroundScheduler') as scheduler:
            instance=conversation_cleanup.start(postgres=True)
            self.assertEqual(scheduler.return_value.add_job.call_args.kwargs['args'],[pool])
            instance.shutdown()
            pool.close.assert_called_once()
