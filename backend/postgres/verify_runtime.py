"""Non-destructive checks for an explicitly authorized DEVELOPMENT database.

No migrations, CREATE/DROP DATABASE/ROLE/TABLE, TRUNCATE, or broad cleanup.
Only fresh UUID-owned canary records are committed; those exact owners are
removed in finally. JWT signing-key retrieval alone is mocked for HTTP checks.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import argparse
import json
import logging
import os

from cryptography.hazmat.primitives.asymmetric import ec
from dotenv import load_dotenv
from fastapi.testclient import TestClient
import jwt
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege

from backend.auth import CurrentUser
from backend.postgres import items
from backend.postgres.app import create_app
from backend.postgres.database import make_pool, owned_transaction, check_runtime
from backend.schemas import ItemCreate, ItemUpdate
from backend.services.records import RecordConflict


def verify():
    results = {}
    created = []
    pool = concurrent_pool = None
    def check(name, condition):
        results[name] = bool(condition)
        if not condition:
            raise RuntimeError(name)
    try:
        # A single connection makes the reuse/identity-reset assertion meaningful.
        with patch.dict(os.environ, {'POSTGRES_POOL_MAX_SIZE':'1'}):
            pool = make_pool()
        pool.open(wait=True)
        check_runtime(pool)
        results['runtime_role_and_migration_checksums'] = True
        with pool.connection() as conn:
            role = conn.execute('SELECT current_user AS name,rolsuper,rolbypassrls,rolinherit,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user').fetchone()
            check('restricted_runtime_role', role['name'] == 'dehaze_api' and not any(role[key] for key in ('rolsuper','rolbypassrls','rolinherit','rolcreatedb','rolcreaterole')))
            privilege = conn.execute("SELECT has_schema_privilege(current_user,'app','USAGE') AS usage,has_schema_privilege(current_user,'app','CREATE') AS create_schema,has_database_privilege(current_user,current_database(),'CREATE') AS create_db").fetchone()
            check('schema_access_without_ddl', privilege['usage'] and not privilege['create_schema'] and not privilege['create_db'])
            tables = conn.execute("SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,pg_get_userbyid(c.relowner)=current_user AS owns,has_table_privilege(current_user,c.oid,'SELECT') AND has_table_privilege(current_user,c.oid,'INSERT') AND has_table_privilege(current_user,c.oid,'UPDATE') AND has_table_privilege(current_user,c.oid,'DELETE') AS crud FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='app' AND c.relkind='r' AND c.relname<>'schema_migrations'").fetchall()
            check('all_application_tables_forced_rls', len(tables) == 27 and all(table['relrowsecurity'] and table['relforcerowsecurity'] and not table['owns'] for table in tables))
            check('application_crud_grants', all(table['crud'] for table in tables))
            check('no_migration_write_privileges', not conn.execute("SELECT has_table_privilege(current_user,'app.schema_migrations','INSERT,UPDATE,DELETE,TRUNCATE') AS allowed").fetchone()['allowed'])
            for operation in (
                'UPDATE app.schema_migrations SET checksum=checksum WHERE false',
                "INSERT INTO app.schema_migrations(version,checksum) SELECT 'canary','canary' WHERE false",
                'DELETE FROM app.schema_migrations WHERE false',
            ):
                denied = False
                try:
                    with conn.transaction(force_rollback=True):
                        conn.execute(operation)
                except InsufficientPrivilege:
                    denied = True
                check('migration_' + operation.split()[0].lower() + '_denied', denied)
            pid = conn.execute('SELECT pg_backend_pid() AS pid').fetchone()['pid']

        def reset_check(name):
            with pool.connection() as conn:
                state = conn.execute('SELECT pg_backend_pid() AS pid,app.current_owner() AS owner').fetchone()
                check(name, state['pid'] == pid and state['owner'] is None)
                check(name + '_rows_hidden', conn.execute('SELECT count(*) AS n FROM app.items').fetchone()['n'] == 0)
        reset_check('no_identity_initially')
        users = [CurrentUser(uuid4()), CurrentUser(uuid4())]
        for user in users:
            # Explicit insert, never ON CONFLICT: cleanup only roots created here.
            with pool.connection() as conn, conn.transaction():
                conn.execute("SELECT set_config('app.user_id',%s,true)", (str(user.id),))
                if conn.execute('SELECT id FROM app.app_users WHERE id=%s', (user.id,)).fetchone():
                    raise RuntimeError('Unexpected canary UUID collision; no existing owner is reused.')
                conn.execute('INSERT INTO app.app_users(id) VALUES(%s)', (user.id,))
                # Track before COMMIT so an uncertain commit response is still
                # covered by the exact-ID cleanup attempt in finally.
                created.append(user)
        reset_check('identity_reset_after_commit')

        private_key = ec.generate_private_key(ec.SECP256R1())
        issuer = os.environ['SUPABASE_URL'].rstrip('/') + '/auth/v1'
        def headers(user):
            now = datetime.now(timezone.utc)
            token = jwt.encode({'sub':str(user.id),'iss':issuer,'aud':os.getenv('SUPABASE_JWT_AUDIENCE','authenticated'),
                'role':'authenticated','iat':now,'exp':now+timedelta(minutes=5)},private_key,algorithm='ES256',headers={'kid':'development-canary'})
            return {'Authorization':'Bearer '+token}
        a, b = users
        # This is an isolated test provider, NOT a change to deployed verification.
        with patch('backend.auth.signing_keys') as jwks, TestClient(create_app(pool=pool)) as client:
            jwks.return_value.get_signing_key_from_jwt.return_value = SimpleNamespace(key=private_key.public_key())
            check('missing_authentication_401', client.get('/items').status_code == 401)
            check('invalid_authentication_401', client.get('/items',headers={'Authorization':'Bearer malformed'}).status_code == 401)
            captures = []
            for user in users:
                response = client.post('/captures',headers=headers(user),json={'text':'Development verification canary '+uuid4().hex})
                check('capture_create_' + ('a' if user == a else 'b'),response.status_code == 201)
                captures.append(response.json())
            ca, cb = captures
            ia, ib = ca['items'][0], cb['items'][0]
            for method,path,body in [('GET',f"/items/{ia['id']}",None),('PATCH',f"/items/{ia['id']}",{'title':'Not owned'}),('DELETE',f"/items/{ia['id']}",None),('GET',f"/captures/{ca['capture']['id']}",None)]:
                check('cross_user_' + method.lower() + '_' + path.split('/')[1] + '_404',client.request(method,path,headers=headers(b),json=body).status_code == 404)
            check('separate_user_lists',len(client.get('/items',headers=headers(a)).json()) == 1 and len(client.get('/items',headers=headers(b)).json()) == 1)
            check('body_owner_rejected',client.post('/items',headers=headers(a),json={'title':'Invalid ownership','owner_id':str(b.id)}).status_code == 422)
            changed = client.patch(f"/items/{ia['id']}",headers=headers(a),json={'type':'task','section':'in_focus','priority':'urgent','expected_revision':ia['revision']})
            check('item_patch_contract',changed.status_code == 200 and changed.json()['priority'] == 'urgent')
            complete = client.patch(f"/items/{ia['id']}",headers=headers(a),json={'completed':True,'expected_revision':changed.json()['revision']})
            check('completion_contract',complete.status_code == 200 and complete.json()['section'] == 'cleared')
            reopened = client.patch(f"/items/{ia['id']}",headers=headers(a),json={'completed':False,'expected_revision':complete.json()['revision']})
            check('reopening_and_priority',reopened.status_code == 200 and reopened.json()['section'] == 'in_focus' and reopened.json()['priority'] == 'urgent')
            check('stale_api_revision_409',client.patch(f"/items/{ia['id']}",headers=headers(a),json={'description':'Stale edit','expected_revision':ia['revision']}).status_code == 409)
            check('unported_routes_503',client.get('/routines',headers=headers(a)).status_code == 503)

        with owned_transaction(pool,b) as conn:
            check('rls_hides_other_capture',conn.execute('SELECT count(*) AS n FROM app.captures WHERE id=%s',(ca['capture']['id'],)).fetchone()['n'] == 0)
            check('rls_hides_other_item',conn.execute('SELECT count(*) AS n FROM app.items WHERE id=%s',(ia['id'],)).fetchone()['n'] == 0)
            denied = False
            try:
                with conn.transaction():
                    conn.execute('UPDATE app.items SET capture_id=%s WHERE id=%s',(ca['capture']['id'],ib['id']))
            except ForeignKeyViolation:
                denied = True
            check('cross_owner_parent_constraint',denied)
            denied = False
            try:
                with conn.transaction():
                    conn.execute('UPDATE app.items SET owner_id=%s WHERE id=%s',(a.id,ib['id']))
            except InsufficientPrivilege:
                denied = True
            check('rls_with_check_blocks_owner_rewrite',denied)
        reset_check('identity_reset_after_owned_commit')
        class RollbackCanary(Exception): pass
        marker = 'Rollback canary ' + uuid4().hex
        try:
            with owned_transaction(pool,a) as conn:
                items.insert(conn,a,ItemCreate(title=marker))
                raise RollbackCanary()
        except RollbackCanary:
            pass
        reset_check('identity_reset_after_rollback')
        with owned_transaction(pool,a) as conn:
            check('rollback_discards_canary_write',conn.execute('SELECT count(*) AS n FROM app.items WHERE title=%s',(marker,)).fetchone()['n'] == 0)

        with patch.dict(os.environ, {'POSTGRES_POOL_MAX_SIZE':'2'}):
            concurrent_pool = make_pool()
        concurrent_pool.open(wait=True)
        def update(title):
            try:
                items.update(concurrent_pool,a,ia['id'],ItemUpdate(title=title,expected_revision=reopened.json()['revision']))
                return 'saved'
            except RecordConflict:
                return 'conflict'
        with ThreadPoolExecutor(max_workers=2) as executor:
            check('concurrent_revision_one_winner', sorted(executor.map(update,['Canary edit one','Canary edit two'])) == ['conflict','saved'])
        results['http_jwks_provider_mocked_es256_signatures_real'] = True
    except Exception as error:
        results['verification_failed'] = type(error).__name__  # No driver errors, records or URLs.
    finally:
        if concurrent_pool: concurrent_pool.close()
        if pool:
            cleanup = True
            for user in created:
                try:
                    with owned_transaction(pool,user) as conn:
                        conn.execute('DELETE FROM app.app_users WHERE id=%s',(user.id,))
                    with pool.connection() as conn, conn.transaction():
                        conn.execute("SELECT set_config('app.user_id',%s,true)",(str(user.id),))
                        cleanup = cleanup and conn.execute('SELECT count(*) AS n FROM app.app_users WHERE id=%s',(user.id,)).fetchone()['n'] == 0
                except Exception:
                    cleanup = False
            results['exact_canary_owners_cleaned'] = cleanup
            if not cleanup:
                results['canary_ids_requiring_cleanup'] = [str(user.id) for user in created]
            pool.close()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--development',action='store_true',help='Explicitly authorize this configured development project; never use production.')
    args = parser.parse_args()
    if not args.development:
        parser.error('The explicit --development authorization is required.')
    load_dotenv(Path(__file__).resolve().parents[2] / '.env',override=False)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    report = verify()
    print(json.dumps(report,indent=2))
    raise SystemExit(0 if report and all(value is True for value in report.values()) else 1)


if __name__ == '__main__':
    main()
