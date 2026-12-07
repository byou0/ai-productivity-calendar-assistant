"""Bounded read projection of real completed items and existing occurrence marks."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone

from backend.database import get_connection
from backend.organization import project, organization_context
from backend.recurrence_schemas import Schedule
from backend import recurrence


def page(query=None, item_type=None, limit=50, offset=0, timezone_name=None):
    now = recurrence.now()
    _, _, zone = organization_context(timezone_name)
    today = now.astimezone(zone).date()
    week_start = datetime.combine(today - timedelta(days=today.weekday()), time.min, zone).astimezone(timezone.utc).isoformat()
    text = (query or '').replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    where = " AND (i.title LIKE ? ESCAPE '\\' OR coalesce(i.description,'') LIKE ? ESCAPE '\\')" if query else ''
    parameters = [f'%{text}%', f'%{text}%'] if query else []
    if item_type:
        where += ' AND i.type=?'
        parameters.append(item_type)
    count = offset + limit + 1
    with closing(get_connection()) as conn:
        # The same snapshot supplies rows and counts, including concurrent Undo.
        conn.execute('BEGIN')
        ordinary = [dict(row) for row in conn.execute("""SELECT i.* FROM items i WHERE i.section='cleared' AND i.archived_at IS NULL
            AND NOT EXISTS (SELECT 1 FROM recurrence_marks done WHERE done.item_id=i.id
                AND done.status='completed' AND done.deleted_at IS NULL)""" + where + ' ORDER BY i.created_at DESC,i.id DESC LIMIT ?', (*parameters, count))]
        groups = conn.execute("""SELECT i.id,i.title,i.priority,i.revision,i.completed_at AS parent_completed,active.id AS active_rule_id,count(*) AS completed_count,
            (SELECT last.id FROM recurrence_marks last WHERE last.item_id=i.id AND last.status='completed' AND last.deleted_at IS NULL ORDER BY last.marked_at DESC,last.id DESC LIMIT 1) AS latest_mark_id,
            max(m.marked_at) AS completed_at,active.schedule IS NOT NULL AS recurrence_active,
            coalesce(active.schedule, (SELECT r.schedule FROM recurrence_marks last
                JOIN recurrence_rules r ON r.id=last.rule_id
                WHERE last.item_id=i.id AND last.status='completed' AND last.deleted_at IS NULL
                ORDER BY last.marked_at DESC,last.id DESC LIMIT 1)) AS recurrence_schedule
            FROM recurrence_marks m JOIN items i ON i.id=m.item_id
            LEFT JOIN recurrence_rules active ON active.item_id=i.id AND active.valid_until IS NULL
            WHERE m.item_id IS NOT NULL AND m.status='completed' AND m.deleted_at IS NULL
            AND i.type='task' AND i.archived_at IS NULL""" + where +
            ' GROUP BY i.id ORDER BY completed_at DESC,i.id DESC LIMIT ?', (*parameters, count)).fetchall()
        records = [project(row, timezone_name, connection=conn) for row in ordinary]
        ids = [row['latest_mark_id'] for row in groups]
        latest = {row['id']: dict(row) for row in conn.execute(f"SELECT * FROM recurrence_marks WHERE id IN ({','.join('?' for _ in ids)})", ids)} if ids else {}
        for source in groups:
            row = dict(source)
            records.append({'id': 'recurring-task:' + str(row['id']), 'entry_kind': 'recurring_task',
                'parent_item_id': row['id'], 'title': row['title'], 'type': 'task', 'section': 'cleared',
                'parent_revision': row['revision'], 'latest_mark_id': row['latest_mark_id'],
                'latest_occurrence_date': latest[row['latest_mark_id']]['occurrence_date'],
                'can_reopen': bool(not row['parent_completed'] and row['active_rule_id'] == latest[row['latest_mark_id']]['rule_id']),
                'priority': row['priority'], 'completed_count': row['completed_count'],
                'recurrence_schedule': Schedule.model_validate_json(row['recurrence_schedule']).model_dump(mode='json'),
                'recurrence_active': bool(row['recurrence_active']),
                'completed_at': row['completed_at'], 'created_at': row['completed_at'], 'archived_at': None})
        # Group BEFORE pagination. Ordinary relative creation order is unchanged;
        # recurring parents are positioned by their most recent actual completion.
        records.sort(key=lambda row: (datetime.fromisoformat(row['created_at'].replace('Z', '+00:00')),
            bool(row.get('entry_kind')), row.get('parent_item_id') or row['id']), reverse=True)
        ordinary_week = conn.execute("SELECT count(*) FROM items WHERE completed_at>=? AND completed_at<=?", (week_start, now.isoformat())).fetchone()[0]
        occurrence_week = conn.execute("""SELECT count(*) FROM recurrence_marks m JOIN items i ON i.id=m.item_id
            WHERE m.item_id IS NOT NULL AND i.type='task' AND m.status='completed' AND m.deleted_at IS NULL
            AND m.marked_at>=? AND m.marked_at<=?""", (week_start, now.isoformat())).fetchone()[0]
        return {'records': records[offset:offset + limit], 'has_more': len(records) > offset + limit,
                'limit': limit, 'offset': offset, 'completed_this_week': ordinary_week + occurrence_week}


def completed_history(item_id, limit=20, offset=0):
    """Page actual completed marks across all rule versions; no derived misses."""
    from backend.repositories.routines import parent
    with closing(get_connection()) as conn:
        conn.execute('BEGIN')
        item = parent(conn, 'task', item_id)
        active = conn.execute('SELECT id FROM recurrence_rules WHERE item_id=? AND valid_until IS NULL', (item_id,)).fetchone()
        rows = conn.execute("""SELECT m.id AS mark_id,m.rule_id,m.occurrence_date,m.marked_at,r.schedule
            FROM recurrence_marks m JOIN recurrence_rules r ON r.id=m.rule_id
            WHERE m.item_id=? AND m.status='completed' AND m.deleted_at IS NULL
            ORDER BY m.marked_at DESC,m.id DESC LIMIT ? OFFSET ?""", (item_id, limit + 1, offset)).fetchall()
        records = []
        for row in rows[:limit]:
            schedule = Schedule.model_validate_json(row['schedule'])
            scheduled_at = recurrence.occurrence(schedule, date.fromisoformat(row['occurrence_date'])).isoformat() if schedule.scheduled_time else None
            records.append({'id': 'occurrence:' + row['mark_id'], 'entry_kind': 'recurring_occurrence',
                'parent_item_id': item_id, 'mark_id': row['mark_id'], 'title': item['title'],
                'parent_revision': item['revision'], 'can_reopen': bool(active and active['id'] == row['rule_id'] and not item['archived_at'] and not item['completed_at']),
                'description': None, 'type': 'task', 'section': 'cleared', 'priority': item['priority'],
                'occurrence_date': row['occurrence_date'], 'scheduled_at': scheduled_at,
                'timezone': schedule.timezone, 'completed_at': row['marked_at'], 'created_at': row['marked_at'], 'archived_at': None})
        return {'records': records, 'has_more': len(rows) > limit, 'offset': offset, 'limit': limit}
