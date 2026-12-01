"""Pure local-calendar recurrence calculations shared by routines and tasks."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def now():
    return datetime.now(timezone.utc)


def scheduled_on(schedule, day):
    if day < schedule.start_date:
        return False
    if schedule.frequency == 'daily':
        return True
    if schedule.frequency == 'weekly':
        return day.weekday() == schedule.start_date.weekday()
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
        day += timedelta(days=1)
