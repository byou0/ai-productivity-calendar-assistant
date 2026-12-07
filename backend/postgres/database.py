"""Bounded sync pool and transaction-local ownership, safe for reused connections."""
from contextlib import contextmanager
import os
from psycopg.rows import dict_row
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool
from backend.postgres.migration_checksums import matches_checksum


class RuntimeValidationError(RuntimeError):
    """Static diagnostic code; never carries credentials or SQL error text."""
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def enabled():
    return bool(os.getenv('DATABASE_URL', '').strip())


def require_production_database():
    """A missing deployment secret must never expose the local SQLite app."""
    if os.getenv('APP_ENV','development').lower() in ('production','staging') and not enabled():
        raise RuntimeError('DATABASE_URL is required outside local development. SQLite fallback is disabled.')


def connection_url(variable='DATABASE_URL'):
    value = os.getenv(variable, '').strip()
    if not value.startswith(('postgresql://', 'postgres://')):
        raise RuntimeError('Configure a PostgreSQL database URL; its value is never logged.')
    try:
        config = conninfo_to_dict(value)
        if config.get('host') not in ('localhost', '127.0.0.1', '::1') and config.get('sslmode') not in ('require','verify-ca','verify-full'):
            raise ValueError()
    except Exception:
        raise RuntimeError('Invalid PostgreSQL configuration. Remote connections require an explicit TLS sslmode.') from None
    return value


def make_pool():
    return ConnectionPool(connection_url(), min_size=1,
        max_size=int(os.getenv('POSTGRES_POOL_MAX_SIZE', '5')), timeout=10, open=False,
        kwargs={'autocommit': True, 'row_factory': dict_row,
                'connect_timeout': 5, 'prepare_threshold': None})


def check_runtime(pool):
    with pool.connection() as conn:
        role = conn.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()
        if role['rolsuper'] or role['rolbypassrls']:
            raise RuntimeValidationError('unsafe_runtime_role', 'The API database role must not be superuser or BYPASSRLS. Use a dedicated runtime role.')
        # Startup validates migrations; it does not run them.
        from backend.postgres.migrate import migration_files
        applied = {row['version']: row['checksum'] for row in conn.execute('SELECT version,checksum FROM app.schema_migrations')}
        for path, _checksum in migration_files():
            if path.name not in applied:
                raise RuntimeValidationError('migration_missing', 'Required database migrations are missing. Run the separate migration command.')
            if not matches_checksum(path.read_bytes(), applied[path.name]):
                raise RuntimeValidationError('migration_checksum_mismatch', 'An applied migration checksum differs from this checkout. Do not edit applied migrations.')
        if conn.execute("SELECT has_function_privilege(current_user,'app.cleanup_temporary_conversations()','EXECUTE') AS allowed").fetchone()['allowed']:
            raise RuntimeValidationError('unsafe_cleanup_grant', 'The API role must not execute global conversation cleanup.')
        if conn.execute("SELECT has_function_privilege(current_user,'app.claim_notification_work(uuid)','EXECUTE') AS allowed").fetchone()['allowed']:
            raise RuntimeValidationError('unsafe_notification_grant', 'The API role must not claim global notification work.')



@contextmanager
def owned_transaction(pool, user):
    with pool.connection() as conn, conn.transaction():
        conn.execute("SELECT set_config('app.user_id', %s, true), set_config('statement_timeout','10000',true), set_config('lock_timeout','5000',true)", (str(user.id),))
        conn.execute('INSERT INTO app.app_users(id) VALUES (%s) ON CONFLICT(id) DO NOTHING', (user.id,))
        yield conn
