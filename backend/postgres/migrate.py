"""Run explicitly: python -m backend.postgres.migrate (never on API startup)."""
from pathlib import Path
import psycopg
from dotenv import load_dotenv
from backend.postgres.database import connection_url
from backend.postgres.migration_checksums import canonical_checksum, matches_checksum


def migration_files():
    files = [(path, canonical_checksum(path.read_bytes())) for path in sorted(
        (Path(__file__).parent / 'migrations').glob('[0-9][0-9][0-9][0-9]_*.sql'))]
    if not files:
        raise RuntimeError('Packaged migration SQL files are missing.')
    return files


def migrate(url=None):
    # Use a direct/session connection for the session-scoped migration lock.
    with psycopg.connect(url or connection_url('MIGRATION_DATABASE_URL'), autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(hashtext('dehaze_schema_migrations'))")
        try:
            conn.execute('CREATE SCHEMA IF NOT EXISTS app')
            conn.execute('CREATE TABLE IF NOT EXISTS app.schema_migrations(version TEXT PRIMARY KEY, checksum TEXT NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())')
            for path, checksum in migration_files():
                with conn.transaction():
                    prior = conn.execute('SELECT checksum FROM app.schema_migrations WHERE version=%s', (path.name,)).fetchone()
                    if prior:
                        if not matches_checksum(path.read_bytes(), prior[0]):
                            raise RuntimeError('Applied migration checksum changed; create a new migration instead.')
                        continue
                    conn.execute(path.read_text(encoding='utf-8'))
                    conn.execute('INSERT INTO app.schema_migrations(version,checksum) VALUES(%s,%s)', (path.name, checksum))
        finally:
            conn.execute("SELECT pg_advisory_unlock(hashtext('dehaze_schema_migrations'))")


if __name__ == '__main__':
    load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
    try:
        migrate()
    except Exception:
        raise SystemExit('Migration failed. No connection details are logged; inspect configuration and migration state securely.') from None
    print('PostgreSQL migrations are current.')
