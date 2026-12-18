"""Date-derived item views shared by dashboard and bounded agent queries."""

from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv


def now():
    return datetime.now(timezone.utc)


def organization_context(timezone_name=None):
    load_dotenv(Path(__file__).resolve().parents[1] / '.env', override=False)
    from backend.preferences import current
    saved=current.get() or {}
    zone = ZoneInfo(saved.get('organization_timezone') or timezone_name or os.getenv('ORGANIZATION_TIMEZONE', 'UTC'))
    days = saved.get('upcoming_window_days', int(os.getenv('UPCOMING_WINDOW_DAYS', '7')))
    if not 0 <= days <= 366:
        raise ValueError('UPCOMING_WINDOW_DAYS must be between 0 and 366.')
    return now().astimezone(zone).date(), days, zone


def effective_section(section, item_type, mode, completed_at, due_date, due_at, *, context):
    if completed_at:
        return 'cleared'
    if item_type != 'task' or mode == 'manual' or section not in ('in_focus', 'on_horizon'):
        return section
    today, days, zone = context
    # A flexible window remains flexible; no exact deadline is fabricated from it.
    if due_date:
        deadline = date.fromisoformat(due_date)
    elif due_at:
        deadline = datetime.fromisoformat(due_at.replace('Z', '+00:00')).astimezone(zone).date()
    else:
        return section
    return 'in_focus' if (deadline - today).days <= days else 'on_horizon'


def placement_policy(timezone_name=None):
    """Public routing metadata only; no workspace records or credentials."""
    today, days, zone = organization_context(timezone_name)
    return {'today': today.isoformat(), 'upcoming_window_days': days, 'timezone': str(zone)}


def occurrence_due(view):
    target = view['completion_target']
    return {'due_date': target['occurrence_date'] if target and not target['scheduled_at'] else None,
            'due_at': target['scheduled_at'] if target else None,
            'due_window_start': None, 'due_window_end': None, 'due_text': None}


def project(item, timezone_name=None, *, context=None, connection=None):
    if item is None:
        return None
    result = dict(item)
    from backend.recurrence import DUE_FIELDS
    if 'recurrence_effective' in result:
        active = result.pop('recurrence_effective')
        saved = {key: result.pop('stored_' + key) for key in DUE_FIELDS}
        result['stored_due'] = saved if active else None
    elif result.get('stored_due') is None and result.get('type') == 'task' and not result.get('completed_at') and result.get('id'):
        from backend.database import get_connection
        from backend.repositories import routines
        owned = connection is None
        conn = connection or get_connection()
        try:
            if conn.execute('SELECT 1 FROM recurrence_rules WHERE item_id=? AND valid_until IS NULL', (result['id'],)).fetchone():
                result['stored_due'] = {key: result.get(key) for key in DUE_FIELDS}
                result.update(occurrence_due(routines.describe(conn, 'task', result['id'])))
        finally:
            if owned:
                conn.close()
    stored = result.get('stored_section') or result['section']
    result['stored_section'] = stored
    result['section'] = result.pop('effective_section', None) or effective_section(
        stored, result['type'], result['section_mode'], result['completed_at'],
        result['due_date'], result['due_at'], context=context or organization_context(timezone_name))
    return result


def select_items(connection, timezone_name=None):
    """Register a frozen per-query clock; filter computed sections BEFORE LIMIT/OFFSET."""
    context = organization_context(timezone_name)
    connection.create_function('effective_item_section', 6,
        lambda *values: effective_section(*values, context=context), deterministic=True)
    from backend.recurrence import DUE_FIELDS
    from backend.repositories import routines
    projected = {row['item_id']: occurrence_due(routines.describe(connection, 'task', row['item_id']))
                 for row in connection.execute("SELECT r.item_id FROM recurrence_rules r JOIN items i ON i.id=r.item_id WHERE r.valid_until IS NULL AND i.type='task' AND i.completed_at IS NULL").fetchall()}
    connection.create_function('recurrence_due', 3,
        lambda ident, field, fallback: projected[ident][field] if ident in projected else fallback)
    connection.create_function('recurrence_active', 1, lambda ident: int(ident in projected))
    columns = [row['name'] for row in connection.execute('PRAGMA table_info(items)')]
    fields = [f"recurrence_due(items.id,'{key}',items.{key}) AS {key}" if key in DUE_FIELDS else f'items.{key}' for key in columns]
    fields += [f'items.{key} AS stored_{key}' for key in DUE_FIELDS]
    fields.append('recurrence_active(items.id) AS recurrence_effective')
    return '''SELECT items.*, effective_item_section(section,type,section_mode,completed_at,
               due_date,due_at) AS effective_section FROM (SELECT ''' + ','.join(fields) + ' FROM items) AS items'
