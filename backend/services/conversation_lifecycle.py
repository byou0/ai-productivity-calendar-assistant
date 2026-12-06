"""Temporary chat policy. Reads/retries never renew user activity."""
from datetime import datetime, timedelta, timezone

TTL = timedelta(hours=24)
MESSAGE = 'This Quick Capture has ended. Start a new capture; your saved items are kept.'


def timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    value = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ended(row, clock):
    return bool(row['is_temporary'] and (
        row['retired_at'] or row['history_deleted_at'] or
        timestamp(row['last_user_activity_at'] or row['created_at']) + TTL <= timestamp(clock)))
