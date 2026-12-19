"""SQLite development-only brief cache and bounded source reads."""
from contextlib import contextmanager, closing
import json
from backend.database import get_connection


def initialize(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS daily_briefs (timezone TEXT NOT NULL, calendar INTEGER NOT NULL, state TEXT NOT NULL, PRIMARY KEY(timezone,calendar))')


class Repository:
    @contextmanager
    def lock(self, zone, calendar):
        with closing(get_connection()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT state FROM daily_briefs WHERE timezone=? AND calendar=?',(zone,int(calendar))).fetchone()
            def save(state):
                conn.execute('INSERT INTO daily_briefs VALUES(?,?,?) ON CONFLICT(timezone,calendar) DO UPDATE SET state=excluded.state', (zone,int(calendar),json.dumps(state)))
            yield json.loads(row['state']) if row else {}, save

    def collect(self, zone):
        from backend.repositories import items, routines
        with closing(get_connection()) as conn:
            ids = conn.execute("SELECT id FROM items WHERE type='task' AND completed_at IS NULL AND archived_at IS NULL ORDER BY CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 ELSE 2 END,coalesce(due_date,due_at,'9999'),id LIMIT 100").fetchall()
            tasks = [items.get_item(row['id'], zone) for row in ids]
            recurring = [routines.describe(conn,'routine',row['id']) for row in conn.execute('SELECT id FROM routines WHERE NOT paused ORDER BY id LIMIT 30')]
        return tasks, recurring
