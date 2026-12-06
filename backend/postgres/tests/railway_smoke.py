"""Opt-in Docker smoke: generated LOCAL PostgreSQL only, no hosted credentials.

Run from repository root after building dehaze-railway-check:local:
python -m backend.postgres.tests.railway_smoke
Creates/removes only UUID-named containers/network and an isolated database.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from backend.auth import CurrentUser
from backend.postgres import items
from backend.postgres.database import owned_transaction
from backend.postgres.migrate import migrate
from backend.schemas import ItemCreate


def docker(*args, check=True):
    result = subprocess.run(['docker', *args], capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError('Disposable Docker smoke command failed; no connection details are logged.')
    return result.stdout.strip()


def wait_for(check, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if check():
                return
        except (OSError, psycopg.Error):
            pass
        time.sleep(1)
    raise RuntimeError('Timed out waiting for the isolated smoke-test condition.')


def main():
    suffix = uuid4().hex
    network, pg, api, worker = ['dehaze-railway-' + name + '-' + suffix for name in ('net', 'pg', 'api', 'worker')]
    image = 'dehaze-railway-check:local'
    password = uuid4().hex
    cache = Path('.cache')
    cache.mkdir(exist_ok=True)
    try:
        docker('network', 'create', network)
        docker('run', '-d', '--name', pg, '--network', network, '--network-alias', 'database',
               '-e', 'POSTGRES_PASSWORD=' + password, '-p', '127.0.0.1::5432', 'postgres:17-alpine')
        port = docker('port', pg, '5432/tcp').rsplit(':', 1)[1]
        admin = f'postgresql://postgres:{password}@127.0.0.1:{port}/postgres'

        def pg_ready():
            with psycopg.connect(admin, connect_timeout=1):
                return True
        wait_for(pg_ready, 30)
        # Production requires explicit TLS for a non-loopback hostname. Enable
        # real TLS in the disposable fixture rather than weakening that guard.
        with tempfile.TemporaryDirectory(prefix='railway-tls-', dir=cache) as folder:
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'database')])
            cert = x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc)-timedelta(minutes=1)).not_valid_after(datetime.now(timezone.utc)+timedelta(days=1)).sign(key, hashes.SHA256())
            cert_file, key_file = Path(folder)/'server.crt', Path(folder)/'server.key'
            cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            docker('cp', str(cert_file), pg+':/tmp/railway-test.crt')
            docker('cp', str(key_file), pg+':/tmp/railway-test.key')
            docker('exec', '--user', '0', pg, 'sh', '-c', 'chown postgres:postgres /tmp/railway-test.crt /tmp/railway-test.key && chmod 600 /tmp/railway-test.key')
            with psycopg.connect(admin, autocommit=True) as conn:
                conn.execute("ALTER SYSTEM SET ssl_cert_file='/tmp/railway-test.crt'")
                conn.execute("ALTER SYSTEM SET ssl_key_file='/tmp/railway-test.key'")
                conn.execute('ALTER SYSTEM SET ssl=on')
                conn.execute('SELECT pg_reload_conf()')
        migrate(admin)
        with psycopg.connect(admin, autocommit=True) as conn:
            for role in ('test_api', 'test_dispatch', 'test_cleanup'):
                conn.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS NOINHERIT').format(sql.Identifier(role), sql.Literal(password)))
                conn.execute(sql.SQL('GRANT USAGE ON SCHEMA app TO {}').format(sql.Identifier(role)))
            conn.execute('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA app TO test_api')
            conn.execute('REVOKE INSERT,UPDATE,DELETE ON app.schema_migrations FROM test_api')
            conn.execute('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA app TO test_api')
            conn.execute('GRANT EXECUTE ON FUNCTION app.current_owner() TO test_api')
            conn.execute('GRANT EXECUTE ON FUNCTION app.claim_notification_work(uuid) TO test_dispatch')
            conn.execute('GRANT EXECUTE ON FUNCTION app.cleanup_temporary_conversations() TO test_cleanup')
        owner, cid = CurrentUser(uuid4()), str(uuid4())
        runtime = f'postgresql://test_api:{password}@127.0.0.1:{port}/postgres'
        with ConnectionPool(runtime, kwargs={'autocommit': True, 'row_factory': dict_row}) as pool:
            task = items.create(pool, owner, ItemCreate(title='Synthetic Railway smoke', type='task', due_date=datetime.now(timezone.utc).date().isoformat(),
                notification={'enabled': True, 'remind_at': datetime.now(timezone.utc)-timedelta(minutes=1), 'timezone':'UTC'}))
            with owned_transaction(pool, owner) as conn:
                conn.execute("INSERT INTO app.conversations(id,owner_id,title,created_at,updated_at,is_temporary,temporary_managed,last_user_activity_at) VALUES(%s,%s,'Synthetic expired',now()-interval '2 days',now()-interval '2 days',true,true,now()-interval '2 days')", (cid, owner.id))
        with tempfile.TemporaryDirectory(prefix='railway-smoke-', dir=cache) as folder:
            common = {'APP_ENV':'production', 'DATABASE_URL':f'postgresql://test_api:{password}@database:5432/postgres?sslmode=require',
                      'SUPABASE_URL':'https://synthetic.supabase.co', 'POSTGRES_POOL_MAX_SIZE':'2',
                      'CORS_ALLOWED_ORIGINS':'https://frontend.example', 'PORT':'8765'}
            web_env, worker_env = Path(folder)/'web.env', Path(folder)/'worker.env'
            web_env.write_text('\n'.join(f'{k}={v}' for k,v in common.items()))
            worker_env.write_text(web_env.read_text() + f'\nNOTIFICATION_MAINTENANCE_DATABASE_URL=postgresql://test_dispatch:{password}@database:5432/postgres?sslmode=require\nCHAT_MAINTENANCE_DATABASE_URL=postgresql://test_cleanup:{password}@database:5432/postgres?sslmode=require\n')
            docker('run','-d','--name',api,'--network',network,'--env-file',str(web_env),'-p','127.0.0.1::8765',image)
            api_port=docker('port',api,'8765/tcp').rsplit(':',1)[1]
            base=f'http://127.0.0.1:{api_port}'
            wait_for(lambda: urlopen(base+'/health/ready',timeout=2).status == 200)
            try:
                urlopen(base+'/items',timeout=2)
                raise AssertionError('Missing JWT must be rejected')
            except HTTPError as error:
                assert error.code == 401
            request=Request(base+'/items',method='OPTIONS',headers={'Origin':'https://frontend.example','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,content-type'})
            assert urlopen(request).headers['access-control-allow-origin']=='https://frontend.example'
            docker('run','-d','--name',worker,'--network',network,'--env-file',str(worker_env),image,'python','-m','backend.background_worker')

            def count():
                with psycopg.connect(admin) as conn:
                    return conn.execute('SELECT count(*) FROM app.notifications').fetchone()[0]
            wait_for(lambda: count()==1)
            docker('restart','--time','60',worker)

            def cleaned():
                with psycopg.connect(admin) as conn:
                    return conn.execute('SELECT history_deleted_at IS NOT NULL FROM app.conversations WHERE id=%s',(cid,)).fetchone()[0]
            wait_for(cleaned,100)
            assert count()==1
            with psycopg.connect(admin) as conn:
                assert conn.execute('SELECT count(*) FROM app.items WHERE id=%s',(task['id'],)).fetchone()[0]==1
            usage=docker('stats','--no-stream','--format','{{.Name}} {{.MemUsage}}',api,worker)
            # Emit role-free, content-free results only.
            print(json.dumps({'ready':200,'missing_jwt':401,'cors':'passed','notification_count':1,'restart_deduplication':'passed','cleanup':'passed','task_preserved':True}))
            print(usage)
            docker('stop','--time','60',worker,api)
            assert docker('inspect','--format','{{.State.ExitCode}}',worker)=='0'
            assert docker('inspect','--format','{{.State.ExitCode}}',api)=='0'
            print('API and combined worker graceful SIGTERM shutdown passed.')
    finally:
        for name in (worker, api, pg):
            docker('rm','-f','-v',name,check=False)
        docker('network','rm',network,check=False)


if __name__ == '__main__':
    main()
