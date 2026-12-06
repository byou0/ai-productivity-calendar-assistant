"""One persistent scheduler, three separate least-privilege PostgreSQL pools."""
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import logging
import os
import signal

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler
from backend.postgres import database, maintenance
from backend.postgres.notification_worker import tick
from backend.services.conversation_cleanup import sweep

log = logging.getLogger(__name__)


def notification_poll_interval():
    try:
        interval = int(os.getenv('NOTIFICATION_POLL_INTERVAL_SECONDS', '15'))
        if interval <= 0:
            raise ValueError()
        return interval
    except ValueError:
        raise RuntimeError('NOTIFICATION_POLL_INTERVAL_SECONDS must be a positive integer.') from None


def scheduler_for(runtime, dispatch, cleanup):
    interval = notification_poll_interval()
    scheduler = BlockingScheduler(timezone='UTC', executors={'default': ThreadPoolExecutor(max_workers=2)})

    def notifications():
        try:
            tick(runtime, dispatch)
        except Exception:
            log.error('Notification scan failed; persisted work will retry. No source or connection details are logged.')

    scheduler.add_job(notifications, 'interval', seconds=interval, id='notification-scan',
                      max_instances=1, coalesce=True, misfire_grace_time=45,
                      next_run_time=datetime.now(timezone.utc))
    scheduler.add_job(sweep, 'interval', seconds=60, args=[cleanup], id='temporary-chat-cleanup',
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    return scheduler


def main():
    # Own logger only: do not enable provider/HTTP debug logging globally.
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(levelname)s %(message)s'))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    scheduler = None
    old_handlers = {}
    try:
        with ExitStack() as stack:
            runtime = stack.enter_context(closing(database.make_pool()))
            dispatch = stack.enter_context(closing(maintenance.make_pool('NOTIFICATION_MAINTENANCE_DATABASE_URL')))
            cleanup = stack.enter_context(closing(maintenance.make_pool('CHAT_MAINTENANCE_DATABASE_URL')))
            runtime.open(wait=True)
            database.check_runtime(runtime)
            dispatch.open(wait=True)
            maintenance.check_identity(dispatch, ('app.claim_notification_work(uuid)',))
            cleanup.open(wait=True)
            maintenance.check_identity(cleanup)
            scheduler = scheduler_for(runtime, dispatch, cleanup)

            def stop(signum, frame):
                if scheduler.running:
                    scheduler.shutdown(wait=True)

            for name in (signal.SIGTERM, signal.SIGINT):
                old_handlers[name] = signal.signal(name, stop)
            log.info('Background worker ready: separate runtime, notification-dispatch and cleanup identities verified; polling %ss/60s.', notification_poll_interval())
            try:
                scheduler.start()
            finally:
                if scheduler.running:
                    scheduler.shutdown(wait=True)
    except Exception:
        raise RuntimeError('Background worker failed. Verify migrations and all three restricted database connections; details are not logged.') from None
    finally:
        for name, previous in old_handlers.items():
            signal.signal(name, previous)


if __name__ == '__main__':
    main()
