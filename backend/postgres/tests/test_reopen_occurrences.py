"""Exact occurrence lifecycle in SQLite and disposable owner-scoped PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend import database
from backend.main import app
from backend.postgres.tests import test_postgres as local

STAMP = datetime(2026, 12, 4, 17, tzinfo=timezone.utc)


class ReopenChecks:
    def request(self, method, path, body=None, headers=None):
        return self.client.request(method, path, json=body, headers=self.headers_a if headers is None else headers)

    def get(self, ident):
        return self.request('GET', f'/items/{ident}').json()

    def create_task(self, frequency='weekly', **extra):
        rule = dict(frequency=frequency, start_date='2026-12-05', timezone='America/New_York', **extra)
        response = self.request('POST', '/items', dict(title='Pay rent', type='task', section='on_horizon', priority='high', recurrence_schedule=rule))
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def complete(self, item):
        target = item['recurrence']['completion_target']
        response = self.request('POST', f"/items/{item['id']}/recurrence/occurrences", dict(
            request_id=str(uuid4()), expected_revision=item['revision'], rule_id=target['rule_id'], occurrence_date=target['occurrence_date']))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json(), self.get(item['id'])

    def reopen(self, item, mark, headers=None):
        return self.request('POST', f"/items/{item['id']}/recurrence/marks/{mark['id']}/reopen",
            dict(expected_revision=item['revision'], expected_marked_at=mark['marked_at']), headers)

    def cleared(self):
        return self.request('GET', '/items/cleared').json()['records']

    def test_early_completion_reopen_preserves_anchor_and_rejects_delayed_old_reopen(self):
        for frequency, extra in [('daily', {}), ('weekly', {}), ('monthly', {'day_of_month': 31})]:
            with self.subTest(frequency=frequency):
                original = self.create_task(frequency, **extra)
                mark, current = self.complete(original)
                grouped = next(row for row in self.cleared() if row['parent_item_id'] == original['id'])
                self.assertEqual(grouped['latest_mark_id'], mark['id'])
                self.assertTrue(grouped['can_reopen'])
                self.assertEqual(self.reopen(current, mark).status_code, 200)
                self.assertEqual(self.reopen(current, mark).status_code, 200)
                reopened = self.get(original['id'])
                self.assertIsNone(reopened['completed_at']); self.assertEqual(reopened['priority'], 'high')
                self.assertEqual(reopened['recurrence']['completion_target'], original['recurrence']['completion_target'])
                self.assertEqual(reopened['recurrence']['schedule'], original['recurrence']['schedule'])
                self.assertFalse(any(row['parent_item_id'] == original['id'] for row in self.cleared()))
                with patch('backend.recurrence.now', return_value=STAMP + timedelta(minutes=1)):
                    replacement, newest = self.complete(reopened)
                    self.assertEqual(replacement['id'], mark['id'])
                    self.assertEqual(self.reopen(current, mark).status_code, 409)
                    self.assertEqual(len(newest['recurrence']['recent_completed_occurrences']), 1)

    def test_exact_history_target_keeps_other_completions_and_counts(self):
        item = self.create_task()
        first, current = self.complete(item)
        with patch('backend.recurrence.now', return_value=STAMP + timedelta(minutes=1)):
            second, current = self.complete(current)
            group = self.cleared()[0]
            self.assertEqual(group['completed_count'], 2); self.assertEqual(group['latest_mark_id'], second['id'])
            history = self.request('GET', f"/items/{item['id']}/recurrence/completions").json()
            self.assertEqual(history['records'][0]['parent_revision'], current['revision'])
            self.assertEqual(self.reopen(current, first).status_code, 200)
            self.assertEqual(self.cleared()[0]['completed_count'], 1)
            remaining = self.request('GET', f"/items/{item['id']}/recurrence/completions").json()['records']
            self.assertEqual([row['mark_id'] for row in remaining], [second['id']])
            self.assertEqual(self.get(item['id'])['recurrence']['completion_target']['occurrence_date'], first['occurrence_date'])

    def test_stale_task_revision_and_replaced_schedule_fail_without_history_loss(self):
        _, item = self.complete(self.create_task())
        mark = item['recurrence']['recent_completed_occurrences'][0]
        renamed = self.request('PATCH', f"/items/{item['id']}", {'title': 'Updated rent', 'expected_revision': item['revision']})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(self.reopen(item, mark).status_code, 409)
        current = self.get(item['id'])
        removed = self.request('PUT', f"/items/{item['id']}/recurrence", {'expected_revision': current['revision'], 'schedule': None})
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(self.reopen(self.get(item['id']), mark).status_code, 409)
        self.assertEqual(self.cleared()[0]['completed_count'], 1)
        self.assertFalse(self.cleared()[0]['can_reopen'])

    def test_overdue_reopen_and_concurrent_duplicate_requests(self):
        item = self.create_task('daily', **{})
        with patch('backend.recurrence.now', return_value=STAMP + timedelta(days=8)):
            item = self.get(item['id'])
            mark, current = self.complete(item)
            with ThreadPoolExecutor(max_workers=2) as executor:
                responses = list(executor.map(lambda _: self.reopen(current, mark), range(2)))
            self.assertEqual([r.status_code for r in responses], [200, 200], [r.text for r in responses])
            self.assertEqual(self.get(item['id'])['recurrence']['completion_target']['occurrence_date'], mark['occurrence_date'])

    def test_ai_reopen_manual_completion_retry_and_undo(self):
        mark, item = self.complete(self.create_task())
        cid = str(uuid4())
        self.assertEqual(self.request('POST', '/chat/conversations', {'client_conversation_id': cid, 'is_temporary': True}).status_code, 200)
        def reply(history, zone, stamp, execute):
            def tool(name, args):
                result = json.loads(execute(SimpleNamespace(name=name, arguments=json.dumps(args), call_id=str(uuid4()))))
                self.assertTrue(result.get('ok'), result)
                return result
            read = tool('get_task_recurrence', {'item_id': item['id']})['data']
            latest = read['recent_completed_occurrences'][0]
            self.assertEqual(latest['id'], mark['id'])
            page = tool('list_task_completions', {'item_id': item['id'], 'limit': 1, 'offset': 0})['data']
            self.assertEqual(page['records'][0]['mark_id'], latest['id'])
            self.assertEqual(page['records'][0]['parent_revision'], read['revision'])
            tool('reopen_task_occurrence', dict(action_key='reopen', scope='specific', assumptions=[], item_id=item['id'],
                expected_revision=read['revision'], mark_id=latest['id'], expected_marked_at=latest['marked_at']))
            execute.finalize()
            return 'Reopened that occurrence.'
        body = dict(client_message_id=str(uuid4()), text='Undo my last Pay rent completion', timezone='America/New_York')
        with patch(self.provider, side_effect=reply) as model:
            response = self.request('POST', f'/chat/conversations/{cid}/messages', body)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['status'], 'succeeded', response.text)
            self.assertEqual(self.request('POST', f'/chat/conversations/{cid}/messages', body).status_code, 200)
            self.assertEqual(model.call_count, 1)
        action = next(block for block in response.json()['assistant_message']['envelope']['blocks'] if block['type'] == 'action_result')
        self.assertEqual(action['operation'], 'reopen_task_occurrence')
        self.assertEqual(self.cleared(), [])
        self.assertEqual(self.request('POST', f'/chat/conversations/{cid}/promote').status_code, 200)
        if hasattr(self, 'headers_b'):
            denied = self.request('POST', f"/chat/conversations/{cid}/actions/{action['action_id']}/undo", {'request_id': str(uuid4())}, self.headers_b)
            self.assertEqual(denied.status_code, 404)
        undo = self.request('POST', f"/chat/conversations/{cid}/actions/{action['action_id']}/undo", {'request_id': str(uuid4())})
        self.assertEqual(undo.status_code, 200, undo.text)
        self.assertEqual(self.cleared()[0]['completed_count'], 1)
        self.assertEqual(self.cleared()[0]['latest_mark_id'], mark['id'])
        with patch(self.provider, side_effect=reply):
            second = self.request('POST', f'/chat/conversations/{cid}/messages', {**body, 'client_message_id': str(uuid4())})
        self.assertEqual(second.json()['status'], 'succeeded', second.text)
        second_action = next(block for block in second.json()['assistant_message']['envelope']['blocks'] if block['type'] == 'action_result' and block['operation'] == 'reopen_task_occurrence')
        self.complete(self.get(item['id']))
        conflict = self.request('POST', f"/chat/conversations/{cid}/actions/{second_action['action_id']}/undo", {'request_id': str(uuid4())})
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(self.cleared()[0]['completed_count'], 1)


class SQLiteReopenTests(ReopenChecks, unittest.TestCase):
    provider = 'backend.services.chat.generate_reply'
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(database, 'DATABASE_PATH', Path(directory) / 'reopen.sqlite3'))
        self.enterContext(patch('backend.recurrence.now', return_value=STAMP))
        self.client = self.enterContext(TestClient(app))
        self.headers_a = {}


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'), 'Requires disposable local PostgreSQL, never Supabase.')
class PostgreSQLReopenTests(ReopenChecks, unittest.TestCase):
    provider = 'backend.postgres.chat.provider.generate_reply'
    setUpClass = classmethod(local.PostgresTests.setUpClass.__func__)
    cleanup = classmethod(local.PostgresTests.cleanup.__func__)
    def setUp(self):
        local.PostgresTests.setUp(self)
        self.enterContext(patch('backend.recurrence.now', return_value=STAMP))

    def test_cross_user_reopen_and_reads_are_rejected(self):
        mark, item = self.complete(self.create_task())
        self.assertEqual(self.reopen(item, mark, self.headers_b).status_code, 404)
        self.assertEqual(self.request('GET', f"/items/{item['id']}/recurrence/completions", headers=self.headers_b).status_code, 404)
        self.assertEqual(self.cleared()[0]['completed_count'], 1)
