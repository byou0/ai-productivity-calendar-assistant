"""Pure local-calendar recurrence calculations shared by routines and tasks."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from calendar import monthrange

DUE_FIELDS = ('due_date', 'due_at', 'due_window_start', 'due_window_end', 'due_text')


def due_matches(schedule, fields):
    """An existing independent deadline may be consumed only if compatible."""
    from datetime import date
    if not any(fields.get(key) for key in DUE_FIELDS):
        return True
    if fields.get('due_window_start') or fields.get('due_window_end'):
        return False
    try:
        if fields.get('due_at'):
            value = fields['due_at']
            instant = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace('Z', '+00:00'))
            day = instant.astimezone(ZoneInfo(schedule.timezone)).date()
            return bool(schedule.scheduled_time and scheduled_on(schedule, day) and occurrence(schedule, day) == instant.astimezone(timezone.utc))
        if fields.get('due_date'):
            value = fields['due_date']
            day = value if isinstance(value, date) else date.fromisoformat(value)
            return scheduled_on(schedule, day)
    except (ValueError, TypeError):
        return False
    return False


def now():
    return datetime.now(timezone.utc)


def scheduled_on(schedule, day):
    if day < schedule.start_date:
        return False
    if schedule.frequency == 'daily':
        return True
    if schedule.frequency == 'weekly':
        return day.weekday() == schedule.start_date.weekday()
    if schedule.frequency == 'monthly':
        return day.day == min(schedule.day_of_month, monthrange(day.year, day.month)[1])
    return day.weekday() in schedule.weekdays


def occurrence(schedule, day):
    """Resolve DST gaps forward; use the first occurrence of an ambiguous time.

    Date-only occurrences remain dates. The internal midnight is only used for
    rule-version boundaries, not exposed as a fabricated deadline or reminder.
    """
    zone = ZoneInfo(schedule.timezone)
    local = datetime.combine(day, schedule.scheduled_time or time.min, zone)
    resolved = local.astimezone(timezone.utc).astimezone(zone)
    return resolved.astimezone(timezone.utc)


def dates(schedule, lower, upper):
    day = max(lower, schedule.start_date)
    while day <= upper:
        if scheduled_on(schedule, day):
            yield day
        if day == upper:
            return
        day += timedelta(days=1)
