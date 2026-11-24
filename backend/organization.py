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
    zone = ZoneInfo(timezone_name or os.getenv('ORGANIZATION_TIMEZONE', 'UTC'))
    days = int(os.getenv('UPCOMING_WINDOW_DAYS', '7'))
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


def project(item, timezone_name=None, *, context=None):
    if item is None:
        return None
    result = dict(item)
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
    return '''SELECT items.*, effective_item_section(section,type,section_mode,completed_at,
               due_date,due_at) AS effective_section FROM items'''
