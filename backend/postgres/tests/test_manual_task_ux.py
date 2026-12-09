"""Manual editor contracts with fixed dates and a disposable PostgreSQL database."""
from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch
from backend.postgres.tests import test_postgres as local


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'), 'Disposable local PostgreSQL required')
class ManualTaskTests(unittest.TestCase):
    setUpClass=classmethod(local.PostgresTests.setUpClass.__func__)
    cleanup=classmethod(local.PostgresTests.cleanup.__func__)

    def setUp(self):
        local.PostgresTests.setUp(self)
        self.enterContext(patch('backend.organization.now',return_value=datetime(2026,12,9,17,tzinfo=timezone.utc)))
        self.enterContext(patch.dict(os.environ,{'UPCOMING_WINDOW_DAYS':'7'}))

    def create(self,**fields):
        result=self.client.post('/items?timezone=America/New_York',headers=self.headers_a,json={
            'title':'Manual fixture','type':'task','section':'in_focus','section_mode':'automatic','priority':'high',**fields})
        self.assertEqual(result.status_code,201,result.text)
        return result.json()

    def test_policy_is_authenticated_and_matches_routing(self):
        self.assertEqual(self.client.get('/items/placement-policy').status_code,401)
        result=self.client.get('/items/placement-policy?timezone=America/New_York',headers=self.headers_a)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json(),{'today':'2026-12-09','upcoming_window_days':7,'timezone':'America/New_York'})
        self.assertEqual(self.create()['section'],'in_focus')
        self.assertEqual(self.create(due_date='2026-12-23')['section'],'on_horizon')
        manual=self.create(due_date='2026-12-23',section_mode='manual')
        self.assertEqual(manual['section'],'in_focus')

    def test_explicit_move_reset_and_unrelated_edits_persist_on_same_record(self):
        row=self.create(due_date='2026-12-23')
        url=f"/items/{row['id']}?timezone=America/New_York"
        moved=self.client.patch(url,headers=self.headers_a,json={'section':'in_focus','section_mode':'manual','expected_revision':row['revision']})
        self.assertEqual(moved.status_code,200,moved.text)
        row=moved.json();self.assertEqual(row['section'],'in_focus')
        renamed=self.client.patch(url,headers=self.headers_a,json={'title':'Updated manual task','description':'Preserved notes','expected_revision':row['revision']})
        row=renamed.json();self.assertEqual(row['priority'],'high');self.assertEqual(row['section'],'in_focus')
        self.assertEqual(self.client.get(url,headers=self.headers_a).json()['id'],row['id'])
        automatic=self.client.patch(url,headers=self.headers_a,json={'section_mode':'automatic','expected_revision':row['revision']})
        self.assertEqual(automatic.json()['section'],'on_horizon')
        self.assertEqual(automatic.json()['title'],'Updated manual task')

    def test_date_only_timed_conversion_and_invalid_deadlines(self):
        row=self.create(due_date='2026-12-23',section_mode='manual')
        url=f"/items/{row['id']}?timezone=America/New_York"
        converted=self.client.patch(url,headers=self.headers_a,json={'due_date':None,'due_at':'2026-12-23T15:00:00-05:00','expected_revision':row['revision']})
        self.assertEqual(converted.status_code,200,converted.text)
        row=converted.json();self.assertIsNone(row['due_date']);self.assertIn('20:00:00',row['due_at'])
        self.assertEqual(row['section'],'in_focus');self.assertEqual(row['priority'],'high')
        for fields in ({'due_date':''},{'due_at':'2026-12-23T'},{'due_window_start':'2026-12-23','due_window_end':'2026-12-22'}):
            result=self.client.post('/items',headers=self.headers_a,json={'title':'Invalid task','type':'task',**fields})
            self.assertEqual(result.status_code,422,result.text)

    def test_recurrence_authority_and_optional_alerts(self):
        schedule={'frequency':'monthly','day_of_month':23,'start_date':'2026-12-23','weekdays':[],'scheduled_time':None,'timezone':'America/New_York'}
        row=self.create(recurrence_schedule=schedule)
        self.assertEqual(row['due_date'],'2026-12-23');self.assertEqual(row['section'],'on_horizon')
        manual=self.create(recurrence_schedule=schedule,section_mode='manual')
        self.assertEqual(manual['section'],'in_focus')
        self.assertEqual(self.client.get('/notifications/rules',headers=self.headers_a).json()['records'],[])
        self.create(due_date='2026-12-23',notification={'enabled':True,'offset_minutes':0,'date_hour':9,'timezone':'America/New_York'})
        rules=self.client.get('/notifications/rules',headers=self.headers_a).json()['records']
        self.assertEqual(len(rules),1);self.assertTrue(rules[0]['enabled'])
