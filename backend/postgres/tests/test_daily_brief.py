"""Controlled clocks, real disposable SQLite, mocked model. No external services."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from backend import database
from backend.repositories.daily_brief import Repository
from backend.services import daily_brief as brief

NOW=datetime(2026,12,18,15,tzinfo=timezone.utc)


def task(ident=1, **changes):
    return dict(id=ident,title=f'Task {ident}',type='task',section='in_focus',priority='normal',
        revision='r1',due_date='2026-12-18',**changes)


class DailyBriefTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict('os.environ',{'DATABASE_URL':''}))
        self.enterContext(patch.object(database,'DATABASE_PATH',Path(folder)/'brief.sqlite3'))
        database.initialize_database()
        self.repo=Repository()
        self.rows=brief.sources([task()],[],[],NOW,'America/New_York')
        self.select=Mock(return_value=brief.Selection(items=[brief.Pick(key='task:1',reason='due_today')]))

    def generate(self,**kwargs):
        return brief.generate(self.repo,self.rows,'America/New_York',now=NOW,ai_enabled=True,select=self.select,**kwargs)

    def test_disabled_by_default_and_refresh_never_calls_model(self):
        for day in (NOW,NOW+timedelta(days=1)):
            result=brief.generate(self.repo,self.rows,'America/New_York',refresh=True,now=day,select=self.select)
            self.assertEqual(result['mode'],'deterministic')
        self.select.assert_not_called()

    def test_disabling_ignores_assisted_cache_without_destroying_it(self):
        self.generate()
        disabled=brief.generate(self.repo,self.rows,'America/New_York',now=NOW,select=self.select)
        self.assertEqual(disabled['mode'],'deterministic')
        self.assertEqual(self.generate()['mode'],'assisted')
        self.select.assert_called_once()

    def test_api_requires_saved_opt_in_even_for_explicit_refresh(self):
        from backend.main import app
        from backend.preferences import defaults
        with TestClient(app) as client,patch.object(brief,'model_select',return_value=self.select.return_value) as model:
            item=client.post('/items',json={'title':'Cost control fixture','type':'task','section':'in_focus','section_mode':'manual'})
            self.assertEqual(item.status_code,201,item.text)
            # Use the authorized source key selected by the actual endpoint.
            model.side_effect=lambda rows: brief.Selection(items=[brief.Pick(key=rows[0]['key'],reason=rows[0]['reasons'][0])])
            self.assertFalse(client.get('/settings').json()['values']['daily_brief_ai_enabled'])
            for body in ({},{'refresh':True}):
                reply=client.post('/daily-brief',json=body)
                self.assertEqual(reply.status_code,200,reply.text)
                self.assertEqual(reply.json()['mode'],'deterministic')
            model.assert_not_called()
            self.assertEqual(client.post('/daily-brief',json={'ai_enabled':True}).status_code,422)
            values={**defaults(),'daily_brief_ai_enabled':True}
            saved=client.put('/settings',json={**values,'expected_revision':0})
            self.assertEqual(saved.status_code,200,saved.text)
            self.assertTrue(client.get('/settings').json()['values']['daily_brief_ai_enabled'])
            self.assertEqual(client.post('/daily-brief',json={}).json()['mode'],'assisted')
            client.post('/daily-brief',json={});model.assert_called_once()
            saved=client.put('/settings',json={**values,'daily_brief_ai_enabled':False,'expected_revision':saved.json()['revision']})
            self.assertEqual(saved.status_code,200,saved.text)
            self.assertEqual(client.post('/daily-brief',json={'refresh':True}).json()['mode'],'deterministic')
            model.assert_called_once()

    def test_cache_is_persistent_and_daily(self):
        first=self.generate()
        self.assertEqual(first['mode'],'assisted')
        self.assertEqual(self.generate(),first)
        brief.generate(Repository(),self.rows,'America/New_York',now=NOW+timedelta(days=1),ai_enabled=True,select=self.select)
        self.assertEqual(self.select.call_count,2)

    def test_empty_does_not_call_ai(self):
        result=brief.generate(self.repo,[],'UTC',now=NOW,ai_enabled=True,select=self.select)
        self.select.assert_not_called()
        self.assertIn('Nothing urgent',result['summary'])

    def test_source_change_marks_stale_without_automatic_paid_regeneration(self):
        self.generate(); self.rows[0]['title']='Changed title'
        result=self.generate()
        self.assertTrue(result['stale'])
        self.assertNotIn('Task 1',result['summary'])
        self.select.assert_called_once()

    def test_manual_refresh_and_cooldown(self):
        self.generate()
        self.assertIn('refresh_available_at',self.generate(refresh=True))
        brief.generate(self.repo,self.rows,'America/New_York',refresh=True,now=NOW+timedelta(minutes=2),ai_enabled=True,select=self.select)
        self.assertEqual(self.select.call_count,2)

    def test_timeout_invalid_id_and_invalid_reason_fall_back(self):
        for response in [TimeoutError(),brief.Selection(items=[brief.Pick(key='task:999',reason='focus')]),brief.Selection(items=[brief.Pick(key='task:1',reason='calendar')])]:
            with self.subTest(response=response):
                with closing(database.get_connection()) as conn,conn: conn.execute('DELETE FROM daily_briefs')
                self.select.side_effect=response if isinstance(response,Exception) else None
                self.select.return_value=response
                self.assertEqual(self.generate()['mode'],'deterministic')

    def test_completed_and_archived_tasks_never_enter_ai_context(self):
        rows=[task(),task(2,completed_at='2026-12-17'),task(3,archived_at='2026-12-17')]
        self.assertEqual([r['id'] for r in brief.sources(rows,[],[],NOW,'UTC')],[1])

    def test_priority_focus_and_deadlines_compete_without_changing_records(self):
        rows=[task(),task(2),task(3)]
        rows[0].update(priority='urgent',due_date=None)
        rows[1].update(due_date='2026-12-01')
        rows[2].update(due_date='2026-12-22')
        candidates=brief.sources(rows,[],[],NOW,'UTC')
        self.assertIn('priority',candidates[0]['reasons'])
        self.assertIn('overdue',candidates[1]['reasons'])
        self.assertIn('upcoming',candidates[2]['reasons'])
        self.assertEqual(rows[0]['priority'],'urgent')

    def test_routine_future_completed_paused_and_passive(self):
        base=dict(id=1,title='Evening reading',schedule={'frequency':'daily'},revision='r1',outstanding=None,
            next_occurrence={'occurrence_date':'2026-12-18','scheduled_at':'2026-12-18T23:00:00+00:00'})
        rows=[base,base|{'id':2,'paused':True},base|{'id':3,'schedule':None},base|{'id':4,'next_occurrence':None}]
        self.assertEqual([r['id'] for r in brief.sources([],rows,[],NOW,'America/New_York')],[1])

    def test_local_day_and_dst(self):
        current=datetime(2026,3,9,2,tzinfo=timezone.utc)
        rows=[task()];rows[0]['due_date']='2026-03-08'
        self.assertIn('due_today',brief.sources(rows,[],[],current,'America/New_York')[0]['reasons'])
        self.assertIn('overdue',brief.sources(rows,[],[],current,'UTC')[0]['reasons'])

    def test_timed_deadline_can_be_overdue_while_date_only_today_is_not(self):
        rows=[task(),task(2,due_at='2026-12-18T14:00:00+00:00')]
        result=brief.sources(rows,[],[],NOW,'America/New_York')
        by_id={row['id']:row for row in result}
        self.assertIn('due_today',by_id[1]['reasons'])
        self.assertIn('overdue',by_id[2]['reasons'])

    def test_calendar_disconnected_and_cancelled(self):
        with patch('backend.services.calendar.list_events',side_effect=RuntimeError()):
            self.assertEqual(brief.calendar_events('synthetic','UTC',NOW),[])
        event={'id':'e','calendar_id':'c','title':'Commitment','start':{'date':'2026-12-19'}}
        self.assertEqual(brief.sources([],[],[event|{'status':'cancelled'}],NOW,'UTC'),[])
        self.assertEqual(brief.sources([],[],[event],NOW,'UTC')[0]['id'],'e')

    def test_timed_overlaps_are_grounded_and_all_day_is_not_assumed_busy(self):
        first={'id':'a','calendar_id':'c','title':'One','start':{'dateTime':'2026-12-18T10:00:00-05:00'},'end':{'dateTime':'2026-12-18T11:00:00-05:00'}}
        second=first|{'id':'b','start':{'dateTime':'2026-12-18T10:30:00-05:00'}}
        all_day={'id':'d','calendar_id':'c','title':'Holiday','start':{'date':'2026-12-18'}}
        rows=brief.sources([],[],[first,second,all_day],NOW,'America/New_York')
        self.assertIn('overlap',rows[0]['reasons'])
        self.assertNotIn('overlap',rows[2]['reasons'])

    def test_concurrent_requests_share_one_generation_claim(self):
        entered,release=Event(),Event()
        def select(rows):
            entered.set(); release.wait(5)
            return self.select.return_value
        with ThreadPoolExecutor(max_workers=2) as workers:
            first=workers.submit(brief.generate,self.repo,self.rows,'UTC',now=NOW,ai_enabled=True,select=select)
            self.assertTrue(entered.wait(3))
            second=brief.generate(Repository(),self.rows,'UTC',now=NOW,ai_enabled=True,select=self.select)
            self.assertTrue(second['processing'])
            self.select.assert_not_called()
            release.set();self.assertEqual(first.result()['mode'],'assisted')

    def test_expired_claim_recovers(self):
        with self.repo.lock('America/New_York',False) as (_,save):
            save({'token':'abandoned','lease_until':NOW.timestamp()-1})
        self.assertEqual(self.generate()['mode'],'assisted')

    def test_calendar_cache_is_separate_from_workspace_only_cache(self):
        self.generate()
        brief.generate(self.repo,self.rows,'America/New_York',True,now=NOW,ai_enabled=True,select=self.select)
        self.assertEqual(self.select.call_count,2)

    def test_actual_route_and_missing_auth_fail_closed(self):
        from backend.main import app
        with TestClient(app) as client,patch.object(brief,'model_select',return_value=self.select.return_value):
            response=client.post('/daily-brief?timezone=America/New_York',json={})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(client.post('/daily-brief',json={'owner_id':'not-authority'}).status_code,422)
        from backend.postgres.app import create_app
        with TestClient(create_app(pool=object())) as client:
            self.assertEqual(client.post('/daily-brief',json={}).status_code,401)

    def test_postgres_cache_has_explicit_owner_predicates_and_forced_rls(self):
        sql=(Path(__file__).parents[1]/'migrations/0006_daily_briefs.sql').read_text()
        self.assertIn('FORCE ROW LEVEL SECURITY',sql)
        self.assertIn('owner_id=app.current_owner()',sql)
        source=(Path(__file__).parents[1]/'daily_brief.py').read_text()
        self.assertIn('WHERE owner_id=%s',source)
        self.assertNotIn('SECURITY DEFINER',sql)

    def test_provider_is_bounded_read_only_and_does_not_store_responses(self):
        from types import SimpleNamespace
        with patch('openai.OpenAI') as provider, patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}):
            client=provider.return_value.__enter__.return_value
            client.responses.create.return_value=SimpleNamespace(status='completed',output_text='{"items":[{"key":"task:1","reason":"due_today"}]}')
            self.assertEqual(brief.model_select(self.rows).items[0].key,'task:1')
            args=client.responses.create.call_args.kwargs
            self.assertFalse(args['store'])
            self.assertNotIn('tools',args)
            self.assertEqual(args['max_output_tokens'],500)
            self.assertEqual(provider.call_args.kwargs['max_retries'],0)
