"""Dedicated scheduler: execution-only dispatch, then ordinary owner-scoped SQL."""
import logging
from uuid import uuid4
from backend.auth import CurrentUser
from backend.postgres import database,maintenance,notifications

log=logging.getLogger(__name__)


def tick(pool,dispatcher):
    token=uuid4()
    with dispatcher.connection() as conn:
        owners=conn.execute('SELECT claimed_owner FROM app.claim_notification_work(%s)',(token,)).fetchall()
    for claim in owners:
        user=CurrentUser(claim['claimed_owner'])
        try: notifications.process(pool,user,str(token))
        except Exception: log.error('Notification processing failed; persisted work will retry. No source content is logged.')
        finally:
            with database.owned_transaction(pool,user) as conn:
                conn.execute("UPDATE app.notification_worker_leases SET expires_at=clock_timestamp() WHERE owner_id=%s AND name='notifications' AND owner=%s",(user.id,str(token)))


def main():
    from apscheduler.schedulers.blocking import BlockingScheduler
    from datetime import datetime,timezone
    import signal
    if not log.handlers:
        handler=logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(levelname)s %(message)s'))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate=False
    pool=database.make_pool();dispatcher=maintenance.make_pool('NOTIFICATION_MAINTENANCE_DATABASE_URL')
    try:
        pool.open(wait=True);database.check_runtime(pool)
        dispatcher.open(wait=True);maintenance.check_identity(dispatcher,('app.claim_notification_work(uuid)',))
        log.info('Notification worker ready: restricted runtime and execution-only dispatch verified; interval=15 seconds.')
        scheduler=BlockingScheduler(timezone='UTC')
        def wake():
            try: tick(pool,dispatcher)
            except Exception: log.error('Notification dispatch unavailable; the next scan will retry.')
        scheduler.add_job(wake,'interval',seconds=15,id='notification-scan',max_instances=1,coalesce=True,misfire_grace_time=45,next_run_time=datetime.now(timezone.utc))
        def stop(signum,frame):
            if scheduler.running: scheduler.shutdown(wait=True)
        signal.signal(signal.SIGTERM,stop)
        try: scheduler.start()
        except (KeyboardInterrupt,SystemExit):
            if scheduler.running: scheduler.shutdown(wait=True)
    except Exception:
        raise RuntimeError('Notification worker startup failed. Verify migrations and restricted runtime/dispatch configuration; connection details are not logged.') from None
    finally:
        dispatcher.close();pool.close()
