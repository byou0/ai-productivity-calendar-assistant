"""Owner-scoped PostgreSQL cache; short row locks never surround model calls."""
from contextlib import contextmanager
import json
from backend.postgres.database import owned_transaction


class Repository:
    def __init__(self,pool,user): self.pool,self.user=pool,user

    @contextmanager
    def lock(self,zone,calendar):
        with owned_transaction(self.pool,self.user) as conn:
            conn.execute('INSERT INTO app.daily_briefs(owner_id,timezone,calendar,state) VALUES(%s,%s,%s,\'{}\') ON CONFLICT DO NOTHING',(self.user.id,zone,calendar))
            row=conn.execute('SELECT state FROM app.daily_briefs WHERE owner_id=%s AND timezone=%s AND calendar=%s FOR UPDATE',(self.user.id,zone,calendar)).fetchone()
            def save(state):
                conn.execute('UPDATE app.daily_briefs SET state=%s::jsonb WHERE owner_id=%s AND timezone=%s AND calendar=%s',(json.dumps(state),self.user.id,zone,calendar))
            yield row['state'],save

    def collect(self,zone):
        from backend.postgres import items,scheduling
        with owned_transaction(self.pool,self.user) as conn:
            ids=conn.execute("SELECT id FROM app.items WHERE owner_id=%s AND type='task' AND completed_at IS NULL AND archived_at IS NULL ORDER BY CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 ELSE 2 END,coalesce(due_date::text,due_at::text,'9999'),id LIMIT 100",(self.user.id,)).fetchall()
            tasks=[items.view(items.get(conn,self.user,row['id']),zone) for row in ids]
            routines=[scheduling.describe(conn,self.user,'routine',row['id']) for row in conn.execute('SELECT id FROM app.routines WHERE owner_id=%s AND NOT paused ORDER BY id LIMIT 30',(self.user.id,))]
        return tasks,routines
