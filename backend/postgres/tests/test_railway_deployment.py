"""Offline production entrypoint and combined-worker lifecycle contracts."""
import importlib
import os
import signal
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from backend import background_worker as worker


class RailwayDeploymentTests(unittest.TestCase):
    def test_production_web_startup_is_root_routed_and_has_no_scheduler_or_migrations(self):
        pool = MagicMock()
        with patch.dict(os.environ, {
            'DATABASE_URL': 'postgresql://synthetic@localhost/synthetic',
            'CHAT_CLEANUP_ENABLED': '1', 'NOTIFICATIONS_SCHEDULER_ENABLED': '1',
            'CORS_ALLOWED_ORIGINS': 'https://frontend.example',
        }), patch('backend.postgres.database.make_pool', return_value=pool), \
             patch('backend.postgres.database.check_runtime') as checked, \
             patch('backend.postgres.migrate.migrate', side_effect=AssertionError('No startup migrations')), \
             patch('backend.services.conversation_cleanup.BackgroundScheduler', side_effect=AssertionError('No embedded cleanup')):
            sys.modules.pop('backend.railway_app', None)
            app = importlib.import_module('backend.railway_app').app
            with TestClient(app) as client:
                self.assertEqual(client.get('/health/ready').status_code, 200)
                self.assertEqual(client.get('/items').status_code, 401)
                response = client.options('/items', headers={'Origin': 'https://frontend.example',
                    'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'authorization,content-type'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers['access-control-allow-origin'], 'https://frontend.example')
                denied = client.options('/items', headers={'Origin': 'https://untrusted.example', 'Access-Control-Request-Method': 'POST'})
                self.assertNotIn('access-control-allow-origin', denied.headers)
                self.assertNotIn('access-control-allow-origin', client.get('/health/live', headers={'Origin':'https://untrusted.example'}).headers)
                # The Vercel prefix middleware must not be mounted on Railway.
                self.assertEqual(client.get('/api/health/ready').status_code, 401)
            checked.assert_called_once_with(pool)
            pool.close.assert_called_once()

    def test_worker_jobs_keep_cadence_and_separate_pools(self):
        runtime, dispatch, cleanup = object(), object(), object()
        with patch.dict(os.environ, {'NOTIFICATION_POLL_INTERVAL_SECONDS': '60'}):
            scheduler = worker.scheduler_for(runtime, dispatch, cleanup)
        jobs = {job.id: job for job in scheduler.get_jobs()}
        self.assertEqual(jobs['notification-scan'].trigger.interval.total_seconds(), 60)
        self.assertLessEqual(jobs['notification-scan'].next_run_time, datetime.now(timezone.utc))
        self.assertEqual(jobs['temporary-chat-cleanup'].trigger.interval.total_seconds(), 60)
        self.assertEqual(jobs['temporary-chat-cleanup'].args, (cleanup,))
        for job in jobs.values():
            self.assertTrue(job.coalesce)
            self.assertEqual(job.max_instances, 1)
        with patch.object(worker, 'tick') as tick:
            jobs['notification-scan'].func()
            tick.assert_called_once_with(runtime, dispatch)
        with patch.object(worker, 'tick', side_effect=RuntimeError('synthetic-private')), self.assertLogs(worker.log, 'ERROR') as logs:
            jobs['notification-scan'].func()
        self.assertNotIn('synthetic-private', ''.join(logs.output))

    def test_notification_interval_default_and_invalid_configuration(self):
        with patch.dict(os.environ):
            os.environ.pop('NOTIFICATION_POLL_INTERVAL_SECONDS', None)
            self.assertEqual(worker.notification_poll_interval(), 15)
        for value in ('0', '-1', 'invalid', '1.5', ''):
            with patch.dict(os.environ, {'NOTIFICATION_POLL_INTERVAL_SECONDS': value}), self.assertRaises(RuntimeError):
                worker.scheduler_for(object(), object(), object())

    def test_worker_validates_roles_and_closes_pools_after_sigterm(self):
        runtime, dispatch, cleanup = MagicMock(), MagicMock(), MagicMock()
        scheduler = MagicMock()
        scheduler.running = False
        handlers = {}
        def install(sig, callback):
            previous = handlers.get(sig)
            handlers[sig] = callback
            return previous
        def start():
            scheduler.running = True
            handlers[signal.SIGTERM](signal.SIGTERM, None)
        scheduler.start.side_effect = start
        scheduler.shutdown.side_effect = lambda **kwargs: setattr(scheduler, 'running', False)
        with patch.object(worker.database, 'make_pool', return_value=runtime), \
             patch.object(worker.database, 'check_runtime') as checked, \
             patch.object(worker.maintenance, 'make_pool', side_effect=[dispatch, cleanup]) as pools, \
             patch.object(worker.maintenance, 'check_identity') as identities, \
             patch.object(worker, 'scheduler_for', return_value=scheduler), \
             patch.object(worker.signal, 'signal', side_effect=install):
            worker.main()
        self.assertEqual([call.args for call in pools.call_args_list], [('NOTIFICATION_MAINTENANCE_DATABASE_URL',), ('CHAT_MAINTENANCE_DATABASE_URL',)])
        self.assertEqual([call.args for call in identities.call_args_list], [(dispatch, ('app.claim_notification_work(uuid)',)), (cleanup,)])
        checked.assert_called_once_with(runtime)
        scheduler.shutdown.assert_called_once_with(wait=True)
        for pool in (runtime, dispatch, cleanup):
            pool.open.assert_called_once_with(wait=True)
            pool.close.assert_called_once()

    def test_worker_fails_closed_and_sanitizes_startup_errors(self):
        pools = [MagicMock() for _ in range(3)]
        with patch.object(worker.database, 'make_pool', return_value=pools[0]), \
             patch.object(worker.maintenance, 'make_pool', side_effect=pools[1:]), \
             patch.object(worker.database, 'check_runtime', side_effect=RuntimeError('synthetic-password')), \
             patch.object(worker, 'scheduler_for') as scheduler:
            with self.assertRaises(RuntimeError) as caught:
                worker.main()
        self.assertNotIn('synthetic-password', str(caught.exception))
        scheduler.assert_not_called()
        for pool in pools:
            pool.close.assert_called_once()
