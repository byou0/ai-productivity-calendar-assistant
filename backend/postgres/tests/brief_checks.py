"""Included only in the existing disposable LOCAL PostgreSQL integration suite."""
from unittest.mock import patch
from backend.postgres import items
from backend.postgres.database import owned_transaction
from backend.schemas import ItemCreate
from backend.services import daily_brief as brief


class BriefChecks:
    def test_daily_brief_owner_isolation_cache_and_forced_rls(self):
        a=items.create(self.pool,self.a,ItemCreate(title='Brief owner A',type='task',section='in_focus',section_mode='manual'))
        b=items.create(self.pool,self.b,ItemCreate(title='Brief owner B',type='task',section='in_focus',section_mode='manual'))
        from backend.preferences import defaults
        for headers in (self.headers_a,self.headers_b):
            response=self.client.put('/settings',headers=headers,json={**defaults(),'daily_brief_ai_enabled':True,'expected_revision':0})
            self.assertEqual(response.status_code,200,response.text)
        def select(rows):
            return brief.Selection(items=[brief.Pick(key=rows[0]['key'],reason=rows[0]['reasons'][0])])
        with patch.object(brief,'model_select',side_effect=select) as model:
            first=self.client.post('/daily-brief?timezone=UTC',headers=self.headers_a,json={})
            self.assertEqual(first.status_code,200,first.text)
            self.assertEqual(first.json()['items'][0]['id'],a['id'])
            again=self.client.post('/daily-brief?timezone=UTC',headers=self.headers_a,json={})
            self.assertEqual(again.json(),first.json())
            other=self.client.post('/daily-brief?timezone=UTC',headers=self.headers_b,json={})
            self.assertEqual(other.json()['items'][0]['id'],b['id'])
            self.assertEqual(model.call_count,2)
        with owned_transaction(self.pool,self.b) as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.daily_briefs WHERE owner_id=%s',(self.a.id,)).fetchone()['n'],0)
        with self.pool.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM app.daily_briefs').fetchone()['n'],0)
