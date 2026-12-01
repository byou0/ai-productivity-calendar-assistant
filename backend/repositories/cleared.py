"""Bounded read projection of real completed items and existing occurrence marks."""
from contextlib import closing
from datetime import datetime, time, timedelta, timezone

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
        ordinary = [dict(row) for row in conn.execute("SELECT i.* FROM items i WHERE i.section='cleared' AND i.archived_at IS NULL" + where + ' ORDER BY i.created_at DESC,i.id DESC LIMIT ?', (*parameters, count))]
        marks = conn.execute("""SELECT i.id,i.title,i.priority, m.id AS mark_id,m.occurrence_date,m.marked_at,r.schedule AS occurrence_schedule
            FROM recurrence_marks m JOIN items i ON i.id=m.item_id JOIN recurrence_rules r ON r.id=m.rule_id
            WHERE m.item_id IS NOT NULL AND m.status='completed' AND m.deleted_at IS NULL
            AND i.type='task' AND i.archived_at IS NULL""" + where + ' ORDER BY m.marked_at DESC,m.id DESC LIMIT ?', (*parameters, count)).fetchall()
        records = [project(row, timezone_name, connection=conn) for row in ordinary]
        for source in marks:
            row = dict(source)
            schedule = Schedule.model_validate_json(row['occurrence_schedule'])
            from datetime import date
            scheduled_at = recurrence.occurrence(schedule, date.fromisoformat(row['occurrence_date'])).isoformat() if schedule.scheduled_time else None
            records.append({'id': 'occurrence:' + row['mark_id'], 'entry_kind': 'recurring_occurrence',
                'parent_item_id': row['id'], 'mark_id': row['mark_id'], 'title': row['title'],
                'description': None, 'type': 'task', 'section': 'cleared',
                'priority': row['priority'], 'occurrence_date': row['occurrence_date'],
                'scheduled_at': scheduled_at, 'timezone': schedule.timezone,
                'completed_at': row['marked_at'], 'created_at': row['marked_at'], 'archived_at': None})
        # Preserve ordinary tasks' creation order, using mark creation for virtual rows.
        records.sort(key=lambda row: (datetime.fromisoformat(row['created_at'].replace('Z', '+00:00')),
            bool(row.get('entry_kind')), row['id']), reverse=True)
        ordinary_week = conn.execute("SELECT count(*) FROM items WHERE completed_at>=? AND completed_at<=?", (week_start, now.isoformat())).fetchone()[0]
        occurrence_week = conn.execute("""SELECT count(*) FROM recurrence_marks m JOIN items i ON i.id=m.item_id
            WHERE m.item_id IS NOT NULL AND i.type='task' AND m.status='completed' AND m.deleted_at IS NULL
            AND m.marked_at>=? AND m.marked_at<=?""", (week_start, now.isoformat())).fetchone()[0]
        return {'records': records[offset:offset + limit], 'has_more': len(records) > offset + limit,
                'limit': limit, 'offset': offset, 'completed_this_week': ordinary_week + occurrence_week}
