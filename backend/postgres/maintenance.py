"""Separate execution-only cleanup identity. Never uses API/migration credentials."""
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from backend.postgres.database import connection_url


def make_pool(variable='CHAT_MAINTENANCE_DATABASE_URL'):
    return ConnectionPool(connection_url(variable), min_size=1,
        max_size=2, timeout=10, open=False,
        kwargs={'autocommit':True,'row_factory':dict_row,'connect_timeout':5,'prepare_threshold':None})


def check_identity(pool, functions=('app.cleanup_temporary_conversations()',)):
    with pool.connection() as conn:
        role = conn.execute('''SELECT oid,rolsuper,rolbypassrls,rolinherit,rolcreatedb,
            rolcreaterole,rolreplication FROM pg_roles WHERE rolname=current_user''').fetchone()
        if any(role[key] for key in ('rolsuper','rolbypassrls','rolinherit','rolcreatedb','rolcreaterole','rolreplication')):
            raise RuntimeError('Maintenance role attributes are unsafe.')
        if conn.execute('SELECT 1 FROM pg_auth_members WHERE member=%s',(role['oid'],)).fetchone():
            raise RuntimeError('Maintenance role must not inherit or assume other roles.')
        if conn.execute("SELECT has_database_privilege(current_user,current_database(),'CREATE') AS allowed").fetchone()['allowed']:
            raise RuntimeError('Maintenance role must not create database schemas.')
        if conn.execute("SELECT has_schema_privilege(current_user,'app','CREATE') AS allowed").fetchone()['allowed']:
            raise RuntimeError('Maintenance role must not create application objects.')
        if conn.execute('''SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='app' AND c.relkind IN ('r','p','v','m','f')
            AND has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') LIMIT 1''').fetchone():
            raise RuntimeError('Maintenance role must not access application tables directly.')
        if conn.execute("""SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='app' AND c.relkind='S'
            AND has_sequence_privilege(current_user,c.oid,'USAGE,SELECT,UPDATE') LIMIT 1""").fetchone():
            raise RuntimeError('Maintenance role must not access application sequences.')
        if conn.execute('''SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='app' AND p.oid<>ALL(%s::regprocedure[])
            AND has_function_privilege(current_user,p.oid,'EXECUTE') LIMIT 1''',(list(functions),)).fetchone():
            raise RuntimeError('Maintenance role must execute only the approved application function.')
        for function in functions:
            if not conn.execute("SELECT has_function_privilege(current_user,%s,'EXECUTE') AS allowed",(function,)).fetchone()['allowed']:
                raise RuntimeError('Maintenance execution grant is missing.')
