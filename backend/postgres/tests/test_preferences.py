"""Settings and actual organization behavior, using only a disposable SQLite file."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend import database, preferences
from backend.main import app
from backend.postgres.tests import test_interaction_safety as safety

class SettingsTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,{'DATABASE_URL':'','CHAT_CLEANUP_ENABLED':'0','NOTIFICATION_SCHEDULER_ENABLED':'0'}))
        self.enterContext(patch.object(database,'DATABASE_PATH',Path(folder)/'settings.sqlite3'))
        self.clock=self.enterContext(patch('backend.organization.now',return_value=datetime(2026,12,9,17,tzinfo=timezone.utc)))
        database.initialize_database()
        self.client=TestClient(app)  # no lifespan workers needed
    def save(self,**values):
        old=self.client.get('/settings').json()
        result=self.client.put('/settings',json={**preferences.defaults(),**old['values'],**values,'expected_revision':old['revision']})
        self.assertEqual(result.status_code,200,result.text)
        return result.json()
    def create(self,**values):
        result=self.client.post('/items',json={'title':'Synthetic task','type':'task','section':'in_focus','section_mode':'automatic',**values})
        self.assertEqual(result.status_code,201,result.text)
        return result.json()
    def test_default_validation_reload_and_stale_revision(self):
        self.assertEqual(self.client.get('/settings').json()['values']['upcoming_window_days'],7)
        saved=self.save(upcoming_window_days=14,response_style='concise',appearance='dark')
        self.assertEqual(self.client.get('/settings').json(),saved)
        for value in (0,22):
            self.assertEqual(self.client.put('/settings',json={**saved['values'],'upcoming_window_days':value,'expected_revision':saved['revision']}).status_code,422)
        self.assertEqual(self.client.put('/settings',json={**saved['values'],'organization_timezone':'Invalid/Zone','expected_revision':saved['revision']}).status_code,422)
        self.assertEqual(self.client.put('/settings',json={**saved['values'],'expected_revision':0}).status_code,409)
        self.assertEqual(self.client.put('/settings',json={**saved['values'],'owner_id':'another-user','expected_revision':saved['revision']}).status_code,422)
        self.assertEqual(self.client.get('/settings').json(),saved)
    def test_optional_appearances_persist_and_reject_unknown_values(self):
        for appearance in ('editorial','precision','ambient','light','dark','system'):
            saved=self.save(appearance=appearance)
            self.assertEqual(self.client.get('/settings').json(),saved)
        before=self.client.get('/settings').json()
        bad=self.client.put('/settings',json={**before['values'],'appearance':'unknown-theme','expected_revision':before['revision']})
        self.assertEqual(bad.status_code,422)
        self.assertEqual(self.client.get('/settings').json(),before)

    def test_window_clock_manual_and_reset(self):
        auto=self.create(due_date='2026-12-17')
        manual=self.create(due_date='2026-12-17',section='on_horizon',section_mode='manual')
        self.assertEqual(auto['section'],'on_horizon')
        self.clock.return_value=datetime(2026,12,10,17,tzinfo=timezone.utc)
        self.assertEqual(self.client.get(f"/items/{auto['id']}").json()['section'],'in_focus')
        self.save(upcoming_window_days=1)
        self.assertEqual(self.client.get(f"/items/{auto['id']}").json()['section'],'on_horizon')
        self.save(upcoming_window_days=21)
        self.assertEqual(self.client.get(f"/items/{manual['id']}").json()['section'],'on_horizon')
        reopened=self.client.patch(f"/items/{manual['id']}",json={'section_mode':'automatic','expected_revision':manual['revision']})
        self.assertEqual(reopened.status_code,200,reopened.text)
        self.assertEqual(reopened.json()['section'],'in_focus')
    def test_undated_and_default_placement_do_not_invent_dates(self):
        self.save(default_placement='on_horizon',upcoming_window_days=21)
        saved=self.client.post('/items',json={'title':'Undated task','type':'task'}).json()
        self.assertEqual(saved['section'],'on_horizon')
        self.assertEqual(saved['section_mode'],'manual')
        self.assertIsNone(saved['due_date']);self.assertIsNone(saved['due_at'])
        explicit=self.create(section='inbox',section_mode='manual')
        self.assertEqual(explicit['section'],'inbox')
    def test_context_reset_and_timezone_boundary(self):
        self.save(organization_timezone='Pacific/Kiritimati',upcoming_window_days=1)
        policy=self.client.get('/items/placement-policy?timezone=America/New_York').json()
        self.assertEqual(policy['timezone'],'Pacific/Kiritimati')
        self.assertEqual(policy['today'],'2026-12-10')
        self.assertIsNone(preferences.current.get())

    def test_postgres_main_never_mounts_local_settings_or_middleware(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('backend._settings_entry_test',Path(__file__).parents[2]/'main.py')
        module=importlib.util.module_from_spec(spec)
        with patch.dict(os.environ,{'DATABASE_URL':'postgresql://synthetic@localhost/disposable'}), patch('backend.database.get_connection',side_effect=AssertionError('SQLite fallback forbidden')):
            spec.loader.exec_module(module)
            response=TestClient(module.app).get('/settings')
            self.assertEqual(response.status_code,401,response.text)

    def test_extended_preferences_validate_and_survive_reload(self):
        result=self.save(reminder_offset_minutes=30,reminder_date_hour=8,event_duration_minutes=45,assistant_tone='direct')
        self.assertEqual(self.client.get('/settings').json(),result)
        for fields in ({'reminder_offset_minutes':-1},{'reminder_date_hour':24},{'event_duration_minutes':4},{'event_duration_minutes':7},{'assistant_tone':'ignore approval'}):
            response=self.client.put('/settings',json={**result['values'],**fields,'expected_revision':result['revision']})
            self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self.client.get('/settings').json(),result)

    def test_reminder_defaults_apply_to_new_rules_not_partial_updates(self):
        from backend.notification_schemas import ReminderTiming,RuleUpdate
        from backend.services.notification_actions import offer
        import json
        token=preferences.current.set({**preferences.defaults(),'reminder_offset_minutes':30,'reminder_date_hour':8})
        try:
            timing=ReminderTiming(enabled=True,timezone='America/New_York')
            self.assertEqual((timing.offset_minutes,timing.date_hour),(30,8))
            explicit=ReminderTiming(offset_minutes=5,date_hour=10)
            self.assertEqual((explicit.offset_minutes,explicit.date_hour),(5,10))
            exact=ReminderTiming(remind_at='2026-12-20T14:00:00Z')
            self.assertEqual(exact.offset_minutes,0)
            update=RuleUpdate(enabled=False,expected_revision='original')
            self.assertEqual(update.model_fields_set,{'enabled','expected_revision'})
            suggested=offer({'id':'synthetic','operation':'create_item','arguments':json.dumps({'item':{'due_date':'2026-12-20'}})},'America/New_York')
            self.assertFalse(suggested['enabled'])
            self.assertEqual((suggested['offset_minutes'],suggested['date_hour']),(30,8))
        finally:preferences.current.reset(token)

    def test_new_item_alert_persists_defaults_and_existing_rule_keeps_its_timing(self):
        self.save(reminder_offset_minutes=30,reminder_date_hour=8)
        item=self.create(due_date='2026-12-20',notification={'enabled':True,'timezone':'America/New_York'})
        response=self.client.get('/notifications/rules',params={'source_kind':'item','source_id':str(item['id'])})
        self.assertEqual(response.status_code,200,response.text)
        rule=response.json()['records'][0]
        self.assertEqual((rule['timing']['offset_minutes'],rule['timing']['date_hour']),(30,8))
        self.save(reminder_offset_minutes=60,reminder_date_hour=12)
        reloaded=self.client.get('/notifications/rules',params={'source_kind':'item','source_id':str(item['id'])}).json()['records'][0]
        self.assertEqual(reloaded['timing'],rule['timing'])
        disabled=self.client.patch('/notifications/rules/'+rule['id'],json={'enabled':False,'expected_revision':reloaded['revision']})
        self.assertEqual(disabled.status_code,200,disabled.text)
        self.assertEqual(disabled.json()['timing'],rule['timing'])

class AssistantPreferenceTests(safety.InteractionSafetyTests):
    def test_style_changes_context_without_weakening_policy(self):
        token=preferences.current.set({**preferences.defaults(),'response_style':'concise','assistant_tone':'direct'})
        try:self.reply('Help me plan.',[safety.response('A brief reply.')])
        finally:preferences.current.reset(token)
        self.assertIn('Prefer brief, direct responses.',self.requests[0]['input'][-1]['content'])
        self.assertIn('straightforward and matter-of-fact',self.requests[0]['input'][-1]['content'])
        self.assert_policy(self.requests[0])

    def test_creation_preference_is_bound_before_confirmation(self):
        from backend.ai.write_tools import CreateItem
        token=preferences.current.set({**preferences.defaults(),'default_placement':'on_horizon'})
        try:
            proposal=CreateItem.model_validate({'action_key':'sample','scope':'specific','assumptions':[],'item':{'title':'Sample task','type':'task','section':'in_focus'},'section_origin':'inferred'})
            self.assertEqual(proposal.item.section,'on_horizon')
            self.assertEqual(proposal.item.section_mode,'manual')
        finally:preferences.current.reset(token)
        self.assertEqual(proposal.model_dump()['item']['section_mode'],'manual')

# Optional real PostgreSQL coverage: local disposable database only.
from backend.postgres.tests import test_postgres as local
@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'),'Disposable local PostgreSQL required')
class PostgresPreferenceTests(unittest.TestCase):
    setUpClass=classmethod(local.PostgresTests.setUpClass.__func__)
    cleanup=classmethod(local.PostgresTests.cleanup.__func__)
    def setUp(self):local.PostgresTests.setUp(self)
    def test_owner_revision_and_rls(self):
        from backend.postgres.database import owned_transaction
        self.assertEqual(self.client.get('/settings').status_code,401)
        saved=self.client.put('/settings',headers=self.headers_a,json={**preferences.defaults(),'upcoming_window_days':14,'assistant_tone':'direct','reminder_date_hour':8,'expected_revision':0})
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(self.client.get('/settings',headers=self.headers_a).json()['values']['upcoming_window_days'],14)
        self.assertEqual(self.client.get('/settings',headers=self.headers_b).json()['revision'],0)
        self.assertEqual(self.client.put('/settings',headers=self.headers_b,json={**saved.json()['values'],'owner_id':str(self.a.id),'expected_revision':0}).status_code,422)
        self.assertEqual(self.client.put('/settings',headers=self.headers_a,json={**saved.json()['values'],'expected_revision':0}).status_code,409)
        with owned_transaction(self.pool,self.b) as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.user_preferences').fetchone()['n'],0)
        with self.pool.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.user_preferences').fetchone()['n'],0)
