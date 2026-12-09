"""Real disposable PostgreSQL, verified JWTs and mocked vision/Google only."""
import base64
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4
from PIL import Image
from backend.postgres.tests import test_postgres as local
from backend.postgres.tests.chat_checks import proposal
from backend.postgres.tests.calendar_checks import CalendarChecks, EVENT
from backend.postgres.database import owned_transaction


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'), 'Disposable local PostgreSQL required; never development Supabase.')
class ScreenshotPostgresTests(unittest.TestCase):
    setUpClass = classmethod(local.PostgresTests.setUpClass.__func__)
    cleanup = classmethod(local.PostgresTests.cleanup.__func__)
    calendar_setup = CalendarChecks.calendar_setup
    connect_google = CalendarChecks.connect_google
    headers = CalendarChecks.headers

    def setUp(self):
        local.PostgresTests.setUp(self)
        self.vision = self.enterContext(patch('backend.api.screenshot_import.OpenAI'))
        self.enterContext(patch('backend.api.screenshot_import.load_dotenv'))
        self.enterContext(patch.dict(os.environ, {'OPENAI_API_KEY': 'synthetic-key'}))
        self.enterContext(patch('backend.database.get_connection', side_effect=AssertionError('SQLite fallback is forbidden.')))
        output = io.BytesIO(); Image.new('RGB', (20, 20), 'white').save(output, format='PNG')
        self.image = base64.b64encode(output.getvalue()).decode()

    def batch(self, proposals=None):
        return {'conversation_id': str(uuid4()), 'request_id': str(uuid4()), 'batch': {'proposals': proposals or [
            {'operation': 'create_item', 'item': proposal('lab'), 'source_text': 'Original lab screenshot'}]}}

    def post(self, path, body, headers=None):
        return self.client.post('/screenshot-import' + path, json=body, headers=headers or self.headers_a)

    def review(self, body=None):
        body = body or self.batch()
        result = self.post('/batches?timezone=America/New_York', body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['status'], 'succeeded', result.text)
        question = next(block for block in result.json()['assistant_message']['envelope']['blocks'] if block['type'] == 'interaction')
        return body, result.json(), question

    def respond(self, body, question, kind='confirm', **extra):
        control = next(control for control in question['controls'] if control['kind'] == kind)
        message = {'client_message_id': str(uuid4()), 'text': control['label'], 'timezone': 'America/New_York',
                   'interaction_id': question['interaction_id'], 'control_id': control['id'], **extra}
        return self.post(f"/batches/{body['conversation_id']}/respond", message), message

    def test_authenticated_extract_draft_only_and_note(self):
        suggestion = dict(kind='note', title='Synthetic idea', description='Reference only', location=None, due_date=None,
            due_time=None, start_date=None, start_time=None, end_date=None, end_time=None, all_day=False,
            timezone=None, source_text='Original idea', warnings=[])
        self.vision.return_value.__enter__.return_value.responses.create.return_value = SimpleNamespace(
            status='completed', output_text=json.dumps({'suggestions': [suggestion], 'warnings': []}))
        response = self.post('/extract', {'image_base64': self.image})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['suggestions'][0]['kind'], 'note')
        self.assertEqual(self.client.get('/items', headers=self.headers_a).json(), [])
        self.assertEqual(self.client.post('/screenshot-import/extract', json={'image_base64': self.image}).status_code, 401)
        request = self.vision.return_value.__enter__.return_value.responses.create.call_args.kwargs
        self.assertFalse(request['store']); self.assertTrue(request['text']['format']['strict'])

    def test_invalid_oversized_and_failed_extraction_do_not_persist(self):
        for value, code in [('corrupt', 400), (base64.b64encode(b'x' * (5 * 1024 * 1024 + 1)).decode(), 413)]:
            response = self.post('/extract', {'image_base64': value})
            self.assertEqual(response.status_code, code, response.text)
        self.vision.assert_not_called()
        self.vision.return_value.__enter__.return_value.responses.create.return_value = SimpleNamespace(status='incomplete', output_text='')
        self.assertEqual(self.post('/extract', {'image_base64': self.image}).status_code, 502)
        with owned_transaction(self.pool, self.a) as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.screenshot_task_imports WHERE owner_id=%s', (self.a.id,)).fetchone()['n'], 0)

    def test_confirm_retry_reload_isolation_and_undo(self):
        body, staged, question = self.review()
        self.assertEqual(self.client.get('/items', headers=self.headers_a).json(), [])
        self.assertEqual(self.post('/batches?timezone=America/New_York', body).json(), staged)
        result, message = self.respond(body, question, creation_choices=[{'action_id': question['preview'][0]['action_id'], 'included': True, 'title': 'Reviewed title'}])
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['status'], 'succeeded', result.text)
        repeat = self.post(f"/batches/{body['conversation_id']}/respond", message)
        self.assertEqual(repeat.json(), result.json())
        records = self.client.get('/items', headers=self.headers_a).json()
        self.assertEqual(len(records), 1); self.assertEqual(records[0]['title'], 'Reviewed title')
        capture = self.client.get(f"/captures/{records[0]['capture_id']}", headers=self.headers_a).json()
        self.assertIn('Original lab screenshot', capture['capture']['text'])
        self.assertEqual(self.post(f"/batches/{body['conversation_id']}/respond", message, self.headers_b).status_code, 404)
        with owned_transaction(self.pool, self.b) as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.screenshot_task_imports').fetchone()['n'], 0)
        cid = body['conversation_id']
        self.assertEqual(self.client.post(f'/chat/conversations/{cid}/promote', headers=self.headers_a).status_code, 200)
        restored = self.client.get(f'/chat/conversations/{cid}', headers=self.headers_a)
        self.assertEqual(len(restored.json()['messages']), 4)
        action = next(block for block in result.json()['assistant_message']['envelope']['blocks'] if block['type'] == 'action_result')
        undo = self.client.post(f"/chat/conversations/{cid}/actions/{action['action_id']}/undo", headers=self.headers_a, json={'request_id': str(uuid4())})
        self.assertEqual(undo.status_code, 200, undo.text)
        self.assertEqual(self.client.get('/items', headers=self.headers_a).json(), [])
        self.vision.assert_not_called()

    def test_cancellation_exclusion_and_independent_invalid_items(self):
        first = {'operation': 'create_item', 'item': proposal('first'), 'source_text': 'First'}
        second = {'operation': 'create_item', 'item': {**proposal('second'), 'item': {'title': 'Reference note', 'type': 'note'}}}
        bad = {'operation': 'create_routine', 'routine': {'action_key': 'bad', 'routine': {'title': 'Invalid schedule', 'schedule': {'frequency': 'unsupported'}}}}
        body, _, question = self.review(self.batch([first, second, bad]))
        self.assertEqual(len(question['preview']), 2); self.assertEqual(len(question['invalid_items']), 1)
        result, _ = self.respond(body, question, creation_choices=[{'action_id': question['preview'][0]['action_id'], 'included': False}])
        self.assertEqual(result.json()['status'], 'succeeded', result.text)
        records = self.client.get('/items', headers=self.headers_a).json()
        self.assertEqual(len(records), 1); self.assertEqual(records[0]['type'], 'note')
        other, _, pending = self.review()
        cancelled, _ = self.respond(other, pending, 'cancel')
        self.assertEqual(cancelled.json()['status'], 'succeeded', cancelled.text)
        self.assertEqual(len(self.client.get('/items', headers=self.headers_a).json()), 1)

    def test_beta_task_selection_persists_exactly_one_named_save_and_one_named_skip(self):
        first=proposal('calipers','Beta QA Evidence — Inspect calipers')
        first['item'].pop('due_date',None);first['item']['due_at']='2026-12-22T15:00:00-05:00'
        second=proposal('fasteners','Beta QA Evidence — Count fasteners');second['item'].pop('due_date',None)
        body,_,question=self.review(self.batch([{'operation':'create_item','item':first},{'operation':'create_item','item':second}]))
        result,_=self.respond(body,question,creation_choices=[{'action_id':action['action_id'],'included':index==0} for index,action in enumerate(question['preview'])])
        self.assertEqual(result.json()['status'],'succeeded',result.text)
        records=self.client.get('/items',headers=self.headers_a).json()
        self.assertEqual([row['title'] for row in records],['Beta QA Evidence — Inspect calipers'])
        self.assertIn('20:00:00',records[0]['due_at'])
        blocks=result.json()['assistant_message']['envelope']['blocks']
        skipped=next(block for block in blocks if block.get('outcome')=='skipped')
        self.assertEqual(skipped['summary'],'Skipped: Beta QA Evidence — Count fasteners')
        saved=next(block for block in blocks if block.get('type')=='action_result' and block['status']=='succeeded')
        self.assertEqual(saved['after']['id'],records[0]['id'])
        detail=self.client.get(f"/chat/conversations/{body['conversation_id']}",headers=self.headers_a).json()
        resolved=[block for message in detail['messages'] for block in (message['envelope'] or {}).get('blocks',[]) if block.get('interaction_id')==question['interaction_id']][-1]
        self.assertEqual(len(resolved['preview']),1)

    def test_zero_selected_requires_selection_or_cancellation_without_writes(self):
        body,_,question=self.review()
        result,_=self.respond(body,question,creation_choices=[{'action_id':question['preview'][0]['action_id'],'included':False}])
        self.assertIn('Select at least one',result.text)
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])

    def test_scheduled_window_and_attached_reminder(self):
        item = {'operation': 'create_item', 'item': proposal('exam'), 'source_text': 'Exam 3–4pm',
                'scheduled_window': {'start': EVENT['start'], 'end': EVENT['end']}}
        reminder = {'operation': 'create_reminder', 'reminder': {'action_key': 'notify', 'scope': 'broad', 'assumptions': [],
            'item_id': None, 'item_action_key': 'exam', 'reminder': {'remind_date': '2026-12-08', 'timezone': 'America/New_York'}}}
        body, _, question = self.review(self.batch([reminder, item]))
        self.assertEqual(question['invalid_items'], [])
        self.assertEqual(len(question['preview']), 2)
        response, _ = self.respond(body, question)
        self.assertEqual(response.json()['status'], 'succeeded', response.text)
        record = self.client.get('/items', headers=self.headers_a).json()[0]
        self.assertIn('2026-12-08T15:00:00-05:00', record['description'])
        reminders = self.client.get(f"/items/{record['id']}/reminders", headers=self.headers_a)
        self.assertEqual(reminders.status_code, 200, reminders.text)
        self.assertEqual(reminders.json()[0]['remind_date'], '2026-12-08')

    def test_changed_request_and_conversation_reuse_rejected(self):
        body, _, _ = self.review()
        body['batch']['proposals'][0]['source_text'] = 'Changed'
        self.assertEqual(self.post('/batches?timezone=America/New_York', body).status_code, 409)
        body['request_id'] = str(uuid4())
        self.assertEqual(self.post('/batches', body).status_code, 409)
        other = self.batch(); other['conversation_id'] = body['conversation_id']
        self.assertEqual(self.post('/batches', other, self.headers_b).status_code, 409)

    def test_invalid_confirmation_edit_can_be_corrected_without_blocking_review(self):
        body, _, question = self.review()
        invalid, _ = self.respond(body, question, creation_choices=[{
            'action_id': question['preview'][0]['action_id'], 'title': '   ', 'included': True}])
        self.assertEqual(invalid.status_code, 422, invalid.text)
        result, _ = self.respond(body, question)
        self.assertEqual(result.json()['status'], 'succeeded', result.text)
        self.assertEqual(len(self.client.get('/items', headers=self.headers_a).json()), 1)

    def test_concurrent_confirmations_create_one_record(self):
        body, _, question = self.review()
        message = {'client_message_id': str(uuid4()), 'text': 'Confirm', 'timezone': 'America/New_York',
            'interaction_id': question['interaction_id'], 'control_id': next(c['id'] for c in question['controls'] if c['kind']=='confirm')}
        with ThreadPoolExecutor(max_workers=2) as threads:
            results = list(threads.map(lambda _: self.post(f"/batches/{body['conversation_id']}/respond", message), range(2)))
        self.assertEqual([r.status_code for r in results], [200, 200])
        self.assertEqual(len(self.client.get('/items', headers=self.headers_a).json()), 1)

    def test_all_invalid_review_reports_fields_and_legacy_failure_rolls_back(self):
        body = self.batch([{'operation': 'create_item', 'item': {'action_key': 'invalid', 'item': {'title': 'Bad'}}}])
        result = self.post('/batches', body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['status'], 'failed')
        self.assertIn('item.scope', result.json()['assistant_message']['envelope']['blocks'][0]['message'])
        legacy = {'request_id': str(uuid4()), 'item': {'title': 'Not saved', 'type': 'task'}}
        with patch('backend.postgres.screenshot_routes.items.insert', side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError): self.post('/tasks', legacy)
        with owned_transaction(self.pool, self.a) as conn:
            self.assertIsNone(conn.execute('SELECT 1 FROM app.screenshot_task_imports WHERE owner_id=%s AND request_id=%s', (self.a.id, legacy['request_id'])).fetchone())
        self.assertEqual(self.client.get('/items', headers=self.headers_a).json(), [])

    def test_legacy_receipt_concurrent_retries_and_conflicts(self):
        body = {'request_id': str(uuid4()), 'item': {'title': 'Legacy retry', 'type': 'task'}}
        with ThreadPoolExecutor(max_workers=2) as threads:
            responses = list(threads.map(lambda _: self.post('/tasks', body), range(2)))
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(responses[0].json(), responses[1].json())
        body['item']['title'] = 'Changed'
        self.assertEqual(self.post('/tasks', body).status_code, 409)
        self.assertEqual(len(self.client.get('/items', headers=self.headers_a).json()), 1)

    def test_calendar_review_recovery_does_not_repeat_successful_items(self):
        self.calendar_setup(); self.connect_google()
        event = {'operation': 'create_calendar_event', 'event': {'action_key': 'meeting', 'scope': 'broad', 'assumptions': [], 'event': EVENT}}
        body, _, question = self.review(self.batch([self.batch()['batch']['proposals'][0], event]))
        self.google.fail_after_insert = True
        response, _ = self.respond(body, question)
        self.assertEqual(response.json()['status'], 'failed', response.text)
        retry = {'retry_request_id': str(uuid4())}
        path = f"/batches/{body['conversation_id']}/turns/{response.json()['assistant_message']['turn_id']}/retry"
        result = self.post(path, retry)
        self.assertEqual(result.json()['status'], 'succeeded', result.text)
        self.assertEqual(self.post(path, retry).json(), result.json())
        self.assertEqual(self.google.inserts, 1)
        self.assertEqual(len(self.client.get('/items', headers=self.headers_a).json()), 1)

    def test_multiple_events_selection_edits_partial_results_and_saved_retry(self):
        self.calendar_setup(); self.connect_google()
        proposals = []
        for index, title in enumerate(('Lecture', 'Seminar', 'Excluded')):
            event = deepcopy(EVENT); event['title'] = title
            for endpoint in ('start', 'end'):
                event[endpoint]['date_time'] = event[endpoint]['date_time'].replace('2026-12-08', f'2026-12-{8 + index:02d}')
            proposals.append({'operation': 'create_calendar_event', 'event': {
                'action_key': f'event_{index}', 'scope': 'broad', 'assumptions': [], 'event': event}})
        body, _, question = self.review(self.batch(proposals))
        self.assertEqual(self.google.inserts, 0, 'Staging must not write events')
        original = self.google.call
        failed = False
        def transport(resource, method, **arguments):
            nonlocal failed
            if method == 'insert' and arguments.get('body', {}).get('summary') == 'Seminar' and not failed:
                failed = True; self.google.fail_after_insert = True
            return original(resource, method, **arguments)
        choices = [{'action_id': action['action_id'], 'included': index != 2,
                    'title': 'Edited lecture' if index == 0 else None}
                   for index, action in enumerate(question['preview'])]
        with patch.object(self.google, 'call', side_effect=transport):
            response, confirmation = self.respond(body, question, creation_choices=choices)
            self.assertEqual(response.json()['status'], 'failed', response.text)
            blocks = response.json()['assistant_message']['envelope']['blocks']
            statuses = [block['status'] for block in blocks if block['type'] == 'action_result']
            self.assertIn('succeeded', statuses); self.assertIn('failed', statuses); self.assertIn('cancelled', statuses)
            self.assertEqual(self.post(f"/batches/{body['conversation_id']}/respond", confirmation).json(), response.json())
            retry = {'retry_request_id': str(uuid4())}
            path = f"/batches/{body['conversation_id']}/turns/{response.json()['assistant_message']['turn_id']}/retry"
            recovered = self.post(path, retry)
            self.assertEqual(recovered.json()['status'], 'succeeded', recovered.text)
            self.assertEqual(self.post(path, retry).json(), recovered.json())
        self.assertEqual(self.google.inserts, 2)
        self.assertCountEqual([row['summary'] for row in self.google.events[str(self.a.id)].values()], ['Edited lecture', 'Seminar'])
        history = self.client.get(f"/chat/conversations/{body['conversation_id']}", headers=self.headers_a)
        self.assertEqual(history.status_code, 200)
        self.assertEqual(self.post(path, retry, self.headers_b).status_code, 404)
        self.vision.assert_not_called()

    def test_date_only_interpretation_mixed_review_and_calendar_payloads(self):
        self.calendar_setup(); self.connect_google()
        holiday = dict(kind='event', title='Christmas Day', description=None, location=None, due_date=None,
            due_time=None, start_date='2026-12-25', end_date=None, start_time=None, end_time=None,
            all_day=False, time_interpretation='inferred_all_day', timezone=None,
            source_text='Fri 25 Christmas Day', warnings=['Holiday in the December 2026 calendar.'])
        appointment = {**holiday, 'title': 'Appointment Friday', 'time_interpretation': 'unresolved', 'warnings': []}
        self.vision.return_value.__enter__.return_value.responses.create.return_value = SimpleNamespace(
            status='completed', output_text=json.dumps({'suggestions': [holiday, appointment], 'warnings': []}))
        extraction = self.post('/extract?timezone=America/New_York', {'image_base64': self.image, 'context': 'December 2026'})
        self.assertEqual(extraction.status_code, 200, extraction.text)
        parsed, unresolved = extraction.json()['suggestions']
        self.assertTrue(parsed['all_day']); self.assertFalse(unresolved['all_day'])
        self.assertEqual(unresolved['time_interpretation'], 'unresolved')
        all_day = {'title': parsed['title'], 'start': {'date': parsed['start_date']}, 'end': {'date': '2026-12-26'}}
        def proposed(key, event):
            return {'operation': 'create_calendar_event', 'event': {
                'action_key': key, 'scope': 'broad', 'assumptions': [], 'event': event}}
        invalid = {'title': unresolved['title'], 'start': {}, 'end': {}}
        body, _, question = self.review(self.batch([proposed('holiday', all_day), proposed('timed', EVENT), proposed('unresolved', invalid)]))
        self.assertEqual(len(question['preview']), 2)
        self.assertEqual(len(question['invalid_items']), 1)
        self.assertEqual(self.google.inserts, 0)
        result, reply = self.respond(body, question)
        self.assertEqual(result.json()['status'], 'succeeded', result.text)
        self.assertEqual(self.post(f"/batches/{body['conversation_id']}/respond", reply).json(), result.json())
        self.assertEqual(self.google.inserts, 2)
        records = self.google.events[str(self.a.id)].values()
        saved = next(record for record in records if record['summary'] == 'Christmas Day')
        self.assertEqual(saved['start'], {'date': '2026-12-25'})
        self.assertEqual(saved['end'], {'date': '2026-12-26'})
