"""A single wake-up job. Durable scheduling and delivery live in SQLite."""
import logging
import os
from datetime import datetime, timezone
from uuid import uuid4
from apscheduler.schedulers.background import BackgroundScheduler
from backend.services.notifications import process


log = logging.getLogger(__name__)


def tick(owner):
    try:
        process(owner)
    except Exception:
        # Do not emit message contents, credentials, source records or DB URLs.
        log.error('Notification processing failed; persisted work will retry.')


def start():
    if os.getenv('NOTIFICATIONS_SCHEDULER_ENABLED', '1') != '1':
        return None
    scheduler = BackgroundScheduler(timezone='UTC')
    scheduler.add_job(tick, 'interval', seconds=15, args=[uuid4().hex], id='notification-scan',
        max_instances=1, coalesce=True, misfire_grace_time=45, next_run_time=datetime.now(timezone.utc))
    scheduler.start()
    return scheduler
