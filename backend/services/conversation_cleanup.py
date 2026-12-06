"""Bounded maintenance wake-up; database locks arbitrate across processes."""
import logging
import os
from apscheduler.schedulers.background import BackgroundScheduler

log = logging.getLogger(__name__)


def sweep(pool=None):
    try:
        if pool is None:
            from backend.repositories.conversations import cleanup_temporary
            return cleanup_temporary()
        with pool.connection() as conn, conn.transaction():
            conn.execute("SET LOCAL statement_timeout='10000'")
            return conn.execute('SELECT app.cleanup_temporary_conversations() AS n').fetchone()['n']
    except Exception:
        log.error('Temporary conversation cleanup unavailable; the next bounded sweep will retry.')


def start(*, postgres=False):
    if os.getenv('CHAT_CLEANUP_ENABLED', '1') != '1':
        return None
    pool = None
    if postgres:
        if not os.getenv('CHAT_MAINTENANCE_DATABASE_URL', '').strip():
            log.warning('Temporary conversation cleanup disabled: maintenance credentials are not configured. Request expiration remains enforced.')
            return None
        try:
            from backend.postgres.maintenance import make_pool, check_identity
            pool = make_pool()
            pool.open(wait=True, timeout=10)
            check_identity(pool)
        except Exception:
            if pool is not None: pool.close()
            log.error('Temporary conversation cleanup disabled: maintenance identity validation failed. Request expiration remains enforced.')
            return None
    scheduler = BackgroundScheduler(timezone='UTC')
    if pool is not None:
        original_shutdown = scheduler.shutdown
        def shutdown(wait=True):
            try: original_shutdown(wait=wait)
            finally: pool.close()
        scheduler.shutdown = shutdown
    scheduler.add_job(sweep, 'interval', seconds=60, args=[pool],
                      id='temporary-chat-cleanup', max_instances=1, coalesce=True)
    scheduler.start()
    return scheduler
