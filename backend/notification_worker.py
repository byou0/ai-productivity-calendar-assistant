"""Dedicated scheduler entry point. API workers must disable their embedded job."""
from datetime import datetime, timezone
from uuid import uuid4
import signal
from apscheduler.schedulers.blocking import BlockingScheduler
from backend.database import initialize_database
from backend.services.notification_scheduler import tick


def main():
    from backend.postgres.database import enabled,require_production_database
    require_production_database()
    if enabled():
        from backend.postgres.notification_worker import main as postgres_main
        return postgres_main()
    initialize_database()
    scheduler = BlockingScheduler(timezone='UTC')
    scheduler.add_job(tick, 'interval', seconds=15, args=[uuid4().hex], id='notification-scan',
        max_instances=1, coalesce=True, misfire_grace_time=45, next_run_time=datetime.now(timezone.utc))
    def stop(signum, frame):
        if scheduler.running:
            scheduler.shutdown(wait=True)
    signal.signal(signal.SIGTERM, stop)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        if scheduler.running:
            scheduler.shutdown(wait=True)


if __name__ == '__main__':
    main()
