"""Bounded sync pool and transaction-local ownership, safe for reused connections."""
from contextlib import contextmanager
import os
from psycopg.rows import dict_row
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool


def enabled():
    return bool(os.getenv('DATABASE_URL', '').strip())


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
            raise RuntimeError('The API database role must not be superuser or BYPASSRLS. Use a dedicated runtime role.')
        # Startup validates migrations; it does not run them.
        from backend.postgres.migrate import migration_files
        applied = {row['version']: row['checksum'] for row in conn.execute('SELECT version,checksum FROM app.schema_migrations')}
        if any(applied.get(path.name) != checksum for path, checksum in migration_files()):
            raise RuntimeError('Database migrations are missing or changed. Run the separate migration command.')


@contextmanager
def owned_transaction(pool, user):
    with pool.connection() as conn, conn.transaction():
        conn.execute("SELECT set_config('app.user_id', %s, true), set_config('statement_timeout','10000',true), set_config('lock_timeout','5000',true)", (str(user.id),))
        conn.execute('INSERT INTO app.app_users(id) VALUES (%s) ON CONFLICT(id) DO NOTHING', (user.id,))
        yield conn
