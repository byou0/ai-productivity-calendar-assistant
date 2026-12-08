"""Archived-item HTTP contracts on disposable local PostgreSQL only."""
import os
import unittest
from backend.postgres.tests import test_postgres as local
from backend.postgres.tests.chat_checks import ChatChecks
from backend.postgres.database import owned_transaction


@unittest.skipUnless(os.getenv('TEST_POSTGRES_ADMIN_URL'), 'Disposable local PostgreSQL required')
class ArchiveTests(unittest.TestCase):
    setUpClass = classmethod(local.PostgresTests.setUpClass.__func__)
    cleanup = classmethod(local.PostgresTests.cleanup.__func__)
    setUp = local.PostgresTests.setUp
    test_ai_deletion_remains_unavailable = ChatChecks.test_chat_provider_definitions_are_limited_without_sqlite_fallback
    conversation = ChatChecks.conversation
    message = ChatChecks.message

    def archived(self, title='Archived assignment'):
        response = self.client.post('/captures', headers=self.headers_a, json={'text':title})
        self.assertEqual(response.status_code,201,response.text)
        original = response.json()
        row = original['items'][0]
        response = self.client.patch(f"/items/{row['id']}", headers=self.headers_a,
            json={'archived':True,'type':'task','expected_revision':row['revision']})
        self.assertEqual(response.status_code,200,response.text)
        return response.json(), original['capture']

    def test_archived_retrieval_restore_and_active_exclusion(self):
        row,_ = self.archived()
        self.assertEqual(self.client.get('/items',headers=self.headers_a).json(),[])
        listing = self.client.get('/items?archived=true&type=task',headers=self.headers_a)
        self.assertEqual([record['title'] for record in listing.json()],[row['title']])
        self.assertEqual(self.client.get('/items?archived=true',headers=self.headers_b).json(),[])
        response = self.client.patch(f"/items/{row['id']}",headers=self.headers_a,
            json={'archived':False,'expected_revision':row['revision']})
        self.assertEqual(response.status_code,200,response.text)
        self.assertIsNone(response.json()['archived_at'])
        self.assertEqual(self.client.get('/items?archived=true',headers=self.headers_a).json(),[])
        self.assertEqual(len(self.client.get('/items',headers=self.headers_a).json()),1)

    def test_delete_archived_preserves_capture_and_rejects_other_owners(self):
        row,capture = self.archived()
        url = f"/items/{row['id']}?expected_revision={row['revision']}"
        self.assertEqual(self.client.delete(url).status_code,401)
        self.assertEqual(self.client.delete(url,headers=self.headers_b).status_code,404)
        response = self.client.delete(url,headers=self.headers_a)
        self.assertEqual(response.status_code,204,response.text)
        self.assertEqual(self.client.get('/items?archived=true',headers=self.headers_a).json(),[])
        saved = self.client.get(f"/captures/{capture['id']}",headers=self.headers_a)
        self.assertEqual(saved.json()['capture']['text'],capture['text'])
        self.assertEqual(saved.json()['items'],[])

    def test_stale_archive_selection_cannot_delete_restored_task(self):
        row,_ = self.archived()
        self.client.patch(f"/items/{row['id']}",headers=self.headers_a,
            json={'archived':False,'expected_revision':row['revision']})
        response = self.client.delete(f"/items/{row['id']}?expected_revision={row['revision']}",headers=self.headers_a)
        self.assertEqual(response.status_code,409,response.text)
        self.assertEqual(self.client.get(f"/items/{row['id']}",headers=self.headers_a).status_code,200)

    def test_archived_recurring_task_deletion_uses_existing_related_record_cleanup(self):
        response = self.client.post('/items',headers=self.headers_a,json={'title':'Recurring archived task','type':'task',
            'recurrence_schedule':{'frequency':'monthly','day_of_month':1,'start_date':'2026-12-01','weekdays':[],
                'scheduled_time':None,'timezone':'America/New_York'}})
        self.assertEqual(response.status_code,201,response.text)
        row = response.json()
        reminder = self.client.post(f"/items/{row['id']}/reminders",headers=self.headers_a,
            json={'remind_date':'2026-12-20','timezone':'America/New_York'})
        self.assertEqual(reminder.status_code,201,reminder.text)
        archived = self.client.patch(f"/items/{row['id']}",headers=self.headers_a,
            json={'archived':True,'expected_revision':row['revision']})
        self.assertEqual(archived.status_code,200,archived.text)
        revision = archived.json()['revision']
        response = self.client.delete(f"/items/{row['id']}?expected_revision={revision}",headers=self.headers_a)
        self.assertEqual(response.status_code,204,response.text)
        with owned_transaction(self.pool,self.a) as conn:
            for table in ('recurrence_rules','recurrence_marks','reminders'):
                self.assertEqual(conn.execute(f'SELECT count(*) AS n FROM app.{table} WHERE owner_id=%s AND item_id=%s',
                    (self.a.id,row['id'])).fetchone()['n'],0,table)
