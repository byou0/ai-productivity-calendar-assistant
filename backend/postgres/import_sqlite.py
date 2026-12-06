"""Explicit, one-time owner-scoped workspace import. `inspect` never writes a DB."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.postgres.import_payloads import Remapper, resource, scrub, archived_envelope

VERSION=1
REQUIRED_MIGRATION='0004_workspace_import.sql'
NUMERIC={'captures','items','routines','reminders'}
ORDER=('captures','items','routines','recurrence_rules','recurrence_marks','reminders',
       'conversations','chat_turns','chat_messages','chat_tool_executions','agent_actions',
       'agent_interactions','chat_retry_requests','agent_undo_requests','chat_edits')
JSON_FIELDS={'schedule','selection_json','envelope','arguments','result','payload'}
BOOLEAN={'is_temporary','temporary_managed','plan_locked','paused','show_in_overview','legacy_unresolved'}
POLICY='permanent-conversations-read-only-v1; temporary-conversations-excluded; no external execution'
REQUIRED={
 'captures':{'id','text','created_at'},
 'items':{'id','title','type','section','revision','created_at','updated_at','capture_id','priority'},
 'routines':{'id','title','schedule','revision','created_at','updated_at'},
 'recurrence_rules':{'id','routine_id','item_id','schedule','valid_from','valid_until'},
 'recurrence_marks':{'id','routine_id','item_id','rule_id','occurrence_date','status','marked_at','request_id','fingerprint'},
 'reminders':{'id','item_id','revision','status','created_at','updated_at','timezone','legacy_unresolved'},
 'conversations':{'id','is_temporary','title','created_at','updated_at'},
 'chat_turns':{'id','conversation_id','client_message_id','user_message_id','assistant_message_id','status','created_at'},
 'chat_messages':{'id','conversation_id','turn_id','role','text','envelope','sequence','created_at'},
 'chat_tool_executions':{'id','turn_id','arguments','result','sequence'},
 'agent_actions':{'id','turn_id','arguments','operation','status','sequence'},
 'agent_interactions':{'id','turn_id','conversation_id','kind','status','payload'},
 'chat_retry_requests':{'turn_id','request_id'},
 'agent_undo_requests':{'conversation_id','request_id','target','result'},
 'chat_edits':{'conversation_id','request_id','original_message_id','original_turn_id','replacement_turn_id'},
}


class ImportRefused(Exception):
    """Safe, content-free operator error."""


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),default=str)


def digest(value):return sha256(canonical(value).encode()).hexdigest()


def source_id(row):
    return str(row['id']) if 'id' in row else str(row.get('conversation_id',row.get('turn_id')))+'/'+row['request_id']


def read_source(path):
    path=Path(path).resolve()
    if not path.is_file():raise ImportRefused('Source database does not exist.')
    if any(Path(str(path)+suffix).exists() and Path(str(path)+suffix).stat().st_size for suffix in ('-wal','-journal')):
        raise ImportRefused('Stop SQLite writers and provide a stable, checkpointed snapshot; WAL/journal detected.')
    before=sha256(path.read_bytes()).hexdigest()
    conn=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True);conn.row_factory=sqlite3.Row
    try:
        conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
        names={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        schema={t:[tuple(r) for r in conn.execute('PRAGMA table_info("'+t.replace('"','""')+'")')] for t in sorted(names)}
        counts={t:conn.execute('SELECT count(*) FROM "'+t.replace('"','""')+'"').fetchone()[0] for t in sorted(names)}
        for table,required in REQUIRED.items():
            if not required.issubset({r[1] for r in schema.get(table,[])}):
                raise ImportRefused('Unsupported source schema: '+table)
        if conn.execute('PRAGMA foreign_key_check').fetchone():raise ImportRefused('Source has broken foreign keys.')
        rows={t:[dict(r) for r in conn.execute('SELECT * FROM '+t+' ORDER BY '+('sequence' if 'sequence' in {x[1] for x in schema[t]} else 'rowid'))] for t in ORDER}
    finally:conn.close()
    if sha256(path.read_bytes()).hexdigest()!=before:raise ImportRefused('Source changed during inspection.')
    permanent={r['id'] for r in rows['conversations'] if not r['is_temporary']}
    excluded=[r['id'] for r in rows['conversations'] if r['is_temporary']]
    turns={r['id'] for r in rows['chat_turns'] if r['conversation_id'] in permanent}
    for table in ORDER:
        if table=='conversations':rows[table]=[r for r in rows[table] if r['id'] in permanent]
        elif table in ('chat_turns','chat_messages','agent_interactions','agent_undo_requests','chat_edits'):
            rows[table]=[r for r in rows[table] if r['conversation_id'] in permanent]
        elif table in ('chat_tool_executions','agent_actions','chat_retry_requests'):
            rows[table]=[r for r in rows[table] if r['turn_id'] in turns]
        for row in rows[table]:
            for key in JSON_FIELDS & row.keys():
                if row[key] is not None:
                    try:row[key]=json.loads(row[key])
                    except (TypeError,ValueError):raise ImportRefused('Invalid structured source field: '+table+'.'+key) from None
    validate_source(rows)
    return {'path':str(path),'sha256':before,'logical_sha256':digest(rows),'schema_sha256':digest(schema),
            'counts':counts,'rows':rows,'excluded_temporary_ids':excluded}


def validate_source(rows):
    from backend.recurrence_schemas import Schedule
    for table in ('routines','recurrence_rules'):
        for row in rows[table]:
            schedule=row['schedule']
            if schedule is not None:
                if 'timezone' not in schedule:raise ImportRefused('Schedule is missing an explicit timezone.')
                try:Schedule.model_validate(schedule)
                except Exception:raise ImportRefused('Invalid source recurrence schedule.') from None
    for row in rows['items']:
        if row['type'] not in ('task','note') or row['priority'] not in ('low','normal','high','urgent'):
            raise ImportRefused('Invalid item type or priority.')
        if not row['revision']:raise ImportRefused('Item revision is missing.')
    lookup={t:{str(r['id']):r for r in rows[t]} for t in ('captures','items','routines','recurrence_rules','conversations','chat_turns','chat_messages')}
    from backend.postgres.import_payloads import FIELDS
    for table,records in rows.items():
        for row in records:
            if table in ('chat_messages','agent_interactions') and lookup['chat_turns'][row['turn_id']]['conversation_id']!=row['conversation_id']:
                raise ImportRefused('Cross-conversation history reference: '+table)
            if table=='recurrence_marks' and row.get('rule_id'):
                rule=lookup['recurrence_rules'][row['rule_id']]
                if any(row.get(k)!=rule.get(k) for k in ('item_id','routine_id')):
                    raise ImportRefused('Recurrence mark references a different parent.')
            for key,entity in FIELDS.items():
                if key in row and row[key] is not None and entity in lookup and str(row[key]) not in lookup[entity]:
                    if key=='resolved_by' and str(row[key]) in lookup['chat_messages']:
                        continue  # SQLite stores the answering message; PostgreSQL stores its turn.
                    raise ImportRefused('Unmappable relational reference: '+table+'.'+key)
            for key,value in row.items():
                if value is not None and (key.endswith('_at') or key in ('valid_from','valid_until','lease_expires_at','external_lease_until')):
                    try:
                        stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
                        if stamp.tzinfo is None:raise ValueError()
                    except (TypeError,ValueError):raise ImportRefused('Invalid or timezone-free timestamp: '+table+'.'+key) from None


def initial_mapping(source, namespace, symbolic=True):
    mapper=Remapper(namespace)
    for table,rows in source['rows'].items():
        mapper.maps[table]={}
        for row in rows:
            old=source_id(row)
            if table in NUMERIC:
                if symbolic:mapper.maps[table][old]='$generated:'+table+':'+old
            elif 'id' in row:mapper.generated(table,old)
            for key in ('request_id','client_message_id','call_id'):
                if row.get(key):mapper.generated('requests',row[key])
    for table in ('chat_retry_requests','agent_undo_requests','chat_edits'):
        parent='chat_turns' if table=='chat_retry_requests' else 'conversations'
        field='turn_id' if table=='chat_retry_requests' else 'conversation_id'
        for row in source['rows'][table]:
            mapper.maps[table][source_id(row)]=mapper.maps[parent][row[field]]+'/'+mapper.generated('requests',row['request_id'])
    for interaction in source['rows']['agent_interactions']:
        old=interaction.get('resolved_by')
        if old and str(old) not in mapper.maps['chat_turns']:
            message=next((m for m in source['rows']['chat_messages'] if m['id']==old),None)
            if message:mapper.maps.setdefault('sqlite_resolver_turns',{})[str(old)]=mapper.maps['chat_turns'][message['turn_id']]
    return mapper


def migration_state(conn, require_import=False):
    from backend.postgres.migrate import migration_files
    expected={p.name:h for p,h in migration_files()}
    applied={r['version']:r['checksum'] for r in conn.execute('SELECT version,checksum FROM app.schema_migrations')}
    if any(expected.get(v)!=h for v,h in applied.items()):raise ImportRefused('Destination migration history does not match this checkout.')
    required=set(expected) if require_import else set(expected)-{REQUIRED_MIGRATION}
    if not required.issubset(applied):raise ImportRefused('Required PostgreSQL migrations are missing.')
    return {'applied':applied,'required_import_migration':expected[REQUIRED_MIGRATION]}


def destination_state(conn, owner):
    """Owner-filtered, read-only fingerprint. No credentials/content enter manifests."""
    tables=[r['table_name'] for r in conn.execute("SELECT table_name FROM information_schema.columns WHERE table_schema='app' AND column_name='owner_id' ORDER BY table_name")]
    result={};counts={}
    for table in tables:
        records=conn.execute(sql.SQL('SELECT * FROM app.{} WHERE owner_id=%s').format(sql.Identifier(table)),(owner,)).fetchall()
        for row in records:
            if row.get('archived_import_id') is None:row.pop('archived_import_id',None)
        result[table]=sorted((canonical(r) for r in records));counts[table]=len(records)
    for table in ('workspace_imports','workspace_import_mappings','workspace_import_archive'):
        result.setdefault(table,[]);counts.setdefault(table,0)
    root=conn.execute('SELECT * FROM app.app_users WHERE id=%s',(owner,)).fetchall()
    result['app_users']=[canonical(r) for r in root];counts['app_users']=len(root)
    return {'sha256':digest(result),'counts':counts}


@contextmanager
def connection(url, owner=None, readonly=True):
    with psycopg.connect(url,autocommit=True,connect_timeout=8,row_factory=dict_row) as conn,conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE'+(' READ ONLY' if readonly else ''))
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        conn.execute("SET LOCAL statement_timeout='60000'")
        conn.execute("SET LOCAL lock_timeout='5000'")
        if owner:conn.execute("SELECT set_config('app.user_id',%s,true)",(str(owner),))
        yield conn


def verify_identity(admin_url, owner, email):
    owner=UUID(str(owner))
    with connection(admin_url) as conn:
        row=conn.execute('SELECT id,email FROM auth.users WHERE id=%s',(owner,)).fetchone()
        if not row or row['email'].casefold()!=email.casefold():raise ImportRefused('Auth UUID/email verification failed.')
    return {'id':str(owner),'email':email.casefold()}


def target_configuration(runtime_url, admin_url):
    from psycopg.conninfo import conninfo_to_dict
    from urllib.parse import urlparse
    runtime,admin=conninfo_to_dict(runtime_url),conninfo_to_dict(admin_url)
    def project(config):
        host=config.get('host','')
        if host.endswith('.pooler.supabase.com'):return config.get('user','').partition('.')[2]
        if host.startswith('db.') and host.endswith('.supabase.co'):return host.split('.')[1]
        return None
    remote=project(runtime)
    if runtime.get('dbname')!=admin.get('dbname'):raise ImportRefused('Runtime and identity-verification databases differ.')
    if remote:
        configured=urlparse(os.getenv('SUPABASE_URL','')).hostname
        if project(admin)!=remote or configured and configured.split('.')[0]!=remote:
            raise ImportRefused('Runtime, administrative and Auth project configurations differ.')
    elif (runtime.get('host'),runtime.get('port'))!=(admin.get('host'),admin.get('port')):
        raise ImportRefused('Runtime and identity-verification endpoints differ.')
    return digest({'runtime_host':runtime.get('host'),'admin_host':admin.get('host'),
                   'database':runtime.get('dbname'),'project':remote,'port':runtime.get('port')})


def inspect(source_path, owner, email, runtime_url, admin_url):
    project=target_configuration(runtime_url,admin_url)
    identity=verify_identity(admin_url,owner,email);owner=UUID(identity['id'])
    identity['project_fingerprint']=project
    source=read_source(source_path);namespace=str(uuid4())
    with connection(runtime_url,owner) as conn:
        role=conn.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()
        if role['rolsuper'] or role['rolbypassrls']:raise ImportRefused('Import must use a restricted runtime role.')
        state=migration_state(conn);baseline=destination_state(conn,owner)
        if baseline['counts'].get('workspace_imports'):raise ImportRefused('This owner already has a workspace import. A second import is refused.')
    mapper=initial_mapping(source,namespace)
    for table,rows in source['rows'].items():
        for row in rows:
            before=len(mapper.warnings)
            context=resource(row.get('operation',row.get('name',''))) if table in ('agent_actions','chat_tool_executions') else table
            for field in (JSON_FIELDS-{'schedule'}) & row.keys():
                if row[field] is not None:mapper.rewrite(row[field],context,table+'.'+field)
            for warning in mapper.warnings[before:]:warning.update(source_table=table,source_id=source_id(row))
    counts={t:len(rows) for t,rows in source['rows'].items()}
    deferred={t:{'count':n,'reason':'Integration secrets/operational state or diagnostics are not imported.'} for t,n in source['counts'].items() if t not in ORDER}
    manifest={'manifest_id':namespace,'mapping_version':VERSION,'created_at':datetime.now(timezone.utc).isoformat(),
        'source':{k:source[k] for k in ('path','sha256','logical_sha256','schema_sha256','counts')},
        'destination':identity,'destination_before':baseline,'migrations':state,'archive_policy':POLICY,
        'proposed_counts':counts,'archive_rows':sum(counts.values()),
        'excluded_temporary_ids':source['excluded_temporary_ids'],
        'excluded_conversation_history':{t:source['counts'][t]-counts[t] for t in ORDER if t not in ('captures','items','routines','recurrence_rules','recurrence_marks','reminders')},
        'deferred':deferred,'payload_warnings':mapper.warnings,
        'archived_metadata':['All imported source rows retained in owner-scoped provenance archive, with secret-bearing structured fields removed.', 'SQLite resolved_by message references become PostgreSQL answering-turn references.', 'Original sequences, plan_finalized, leases, and pre-archival statuses remain provenance only.'],
        'id_allocation':{'numeric':'PostgreSQL GENERATED identity; no IDs reserved during inspection',
                         'text':'UUIDv5 per manifest/entity/source ID','maps':mapper.maps}}
    manifest['expected_destination_counts']={**baseline['counts'],**{
        t:baseline['counts'].get(t,0)+n for t,n in counts.items()}}
    manifest['expected_destination_counts'].update(workspace_imports=1,
        workspace_import_archive=sum(counts.values()),
        workspace_import_mappings=sum(len(m) for m in mapper.maps.values()))
    manifest['preserved_integrations']=['calendar_accounts','calendar_oauth_states','calendar_operations']
    manifest['manifest_sha256']=digest(manifest)
    return manifest


def insert(conn, table, fields):
    query=sql.SQL('INSERT INTO app.{} ({}) VALUES ({}) RETURNING *').format(sql.Identifier(table),
        sql.SQL(',').join(map(sql.Identifier,fields)),sql.SQL(',').join(sql.Placeholder() for _ in fields))
    return conn.execute(query,tuple(fields.values())).fetchone()


def import_rows(conn, source, manifest, owner):
    """The caller owns one transaction. No provider/service calls or upserts."""
    mapper=initial_mapping(source,manifest['manifest_id'],symbolic=False)
    columns={t:{r['column_name'] for r in conn.execute('SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s',('app',t))} for t in ORDER}
    for table in ORDER:
        for original in source['rows'][table]:
            row=dict(original);old=source_id(original);context=resource(row.get('operation',row.get('name',''))) if table in ('agent_actions','chat_tool_executions') else table
            # JSON references may point forward: all UUID IDs exist in the map;
            # all live numeric resources are allocated before historical rows.
            for key in JSON_FIELDS & row.keys():
                if row[key] is not None:
                    if key=='schedule':row[key]=Jsonb(row[key]);continue
                    transformed=mapper.rewrite(row[key],context,table+'.'+key)
                    if key=='envelope':
                        transformed=archived_envelope(transformed)
                        from backend.chat_schemas import AssistantTurn,TextBlock
                        try:AssistantTurn.model_validate(transformed)
                        except Exception:
                            historical=original.get('text') or '\n'.join(str(b.get('text') or b.get('summary') or b.get('question') or '') for b in original[key].get('blocks',[]))
                            transformed=AssistantTurn(conversation_id=mapper.reference('conversations',original['conversation_id'],'envelope.conversation'),
                                turn_id=mapper.reference('chat_turns',original['turn_id'],'envelope.turn'),
                                message_id=mapper.reference('chat_messages',original['id'],'envelope.message'),blocks=[TextBlock(text=historical or 'Archived assistant response; original structured data retained in import provenance.')]).model_dump(mode='json')
                            mapper.warnings.append({'path':'chat_messages.envelope','reason':'Legacy envelope rendered as inert text; original is retained in provenance.'})
                    row[key]=Jsonb(transformed)
            from backend.postgres.import_payloads import FIELDS
            for key,entity in FIELDS.items():
                if key in row and row[key] is not None:
                    mapped=mapper.reference(entity,row[key],table+'.'+key)
                    if mapped is None:raise ImportRefused('Relational reference could not be mapped: '+table+'.'+key)
                    row[key]=mapped
            for key in ('request_id','client_message_id','call_id'):
                if row.get(key):row[key]=mapper.generated('requests',row[key])
            if table=='recurrence_marks':
                try: fingerprint=json.loads(row['fingerprint'])
                except (TypeError,ValueError): fingerprint=None
                if isinstance(fingerprint,dict):row['fingerprint']=json.dumps(mapper.rewrite(fingerprint,context,'mark.fingerprint'),sort_keys=True)
            for key in BOOLEAN & row.keys():row[key]=bool(row[key])
            row.pop('sequence',None)
            if table in NUMERIC:row.pop('id')
            elif 'id' in row:row['id']=mapper.maps[table][old]
            if table=='conversations':
                row.update(archived_import_id=UUID(manifest['manifest_id']),is_temporary=False,temporary_managed=False,
                           retired_at=None,history_deleted_at=None)
                row['last_user_activity_at']=max((m['created_at'] for m in source['rows']['chat_messages'] if m['conversation_id']==original['id'] and m['role']=='user'),key=lambda v:datetime.fromisoformat(v.replace('Z','+00:00')),default=original['created_at'])
            if table=='chat_turns':
                row.update(lease_expires_at=None,plan_locked=True)
                if row['status']=='processing':row['status']='failed'
            if table=='agent_actions':
                row.update(external_lease_until=None,undo_started_at=None)
                if row['status'] not in ('succeeded','failed','cancelled'):row['status']='cancelled'
            if table=='agent_interactions' and row['status']=='pending':row['status']='cancelled'
            if table=='agent_undo_requests':
                kind,separator,ident=row['target'].partition(':')
                entity={'action':'agent_actions','turn':'chat_turns'}.get(kind)
                row['target']=kind+separator+str(mapper.reference(entity,ident,'undo.target')) if entity else 'archived:'+old
            row={k:v for k,v in row.items() if k in columns[table]}
            row['owner_id']=owner
            saved=insert(conn,table,row)
            if saved.get('id') is not None:mapper.maps[table][old]=saved['id']
            elif 'request_id' in saved:mapper.maps[table][old]=str(saved.get('conversation_id',saved.get('turn_id')))+'/'+saved['request_id']
            else:raise ImportRefused('Missing destination identifier: '+table)
            insert(conn,'workspace_import_archive',{'owner_id':owner,'import_id':UUID(manifest['manifest_id']),
                'entity':table,'source_id':old,'payload':Jsonb(scrub(original))})
    for table,mapping in mapper.maps.items():
        for old,new in mapping.items():
            insert(conn,'workspace_import_mappings',{'owner_id':owner,'import_id':UUID(manifest['manifest_id']),
                'entity':table,'source_id':old,'destination_id':str(new)})
    return mapper


def apply(manifest, confirmed_owner, expected_hash, acknowledge, runtime_url, admin_url):
    reviewed=dict(manifest);signature=reviewed.pop('manifest_sha256',None)
    if digest(reviewed)!=signature or manifest.get('mapping_version')!=VERSION or manifest.get('archive_policy')!=POLICY:
        raise ImportRefused('Manifest integrity or mapping version mismatch.')
    if not acknowledge or str(UUID(str(confirmed_owner)))!=manifest['destination']['id']:
        raise ImportRefused('Exact destination UUID and explicit exclusion acknowledgment are required.')
    if expected_hash!=manifest['source']['sha256']:raise ImportRefused('Expected source hash does not match the reviewed manifest.')
    if target_configuration(runtime_url,admin_url)!=manifest['destination']['project_fingerprint']:
        raise ImportRefused('Database target changed after manifest review.')
    source=read_source(manifest['source']['path'])
    if any(source[k]!=manifest['source'][k] for k in ('sha256','logical_sha256','schema_sha256')):
        raise ImportRefused('Source snapshot changed. Generate and review a new manifest.')
    owner=UUID(manifest['destination']['id']);verify_identity(admin_url,owner,manifest['destination']['email'])
    with connection(runtime_url,owner,readonly=False) as conn:
        role=conn.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()
        if role['rolsuper'] or role['rolbypassrls']:raise ImportRefused('Import must use a restricted runtime role.')
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(owner),))
        state=migration_state(conn,require_import=True)
        base={k:v for k,v in state['applied'].items() if k!=REQUIRED_MIGRATION}
        reviewed_base={k:v for k,v in manifest['migrations']['applied'].items() if k!=REQUIRED_MIGRATION}
        if base!=reviewed_base:raise ImportRefused('Destination migration state changed after review.')
        if state['required_import_migration']!=manifest['migrations']['required_import_migration']:
            raise ImportRefused('Import migration changed after manifest review.')
        if conn.execute('SELECT 1 FROM app.workspace_imports WHERE owner_id=%s',(owner,)).fetchone():
            raise ImportRefused('Duplicate/second workspace import refused.')
        if destination_state(conn,owner)!=manifest['destination_before']:
            raise ImportRefused('Destination workspace changed. Generate and review a new manifest.')
        conn.execute('INSERT INTO app.app_users(id) VALUES(%s) ON CONFLICT(id) DO NOTHING',(owner,))
        insert(conn,'workspace_imports',{'id':UUID(manifest['manifest_id']),'owner_id':owner,
            'source_sha256':source['sha256'],'logical_sha256':source['logical_sha256'],
            'mapping_version':VERSION,'manifest':Jsonb(manifest)})
        mapper=import_rows(conn,source,manifest,owner)
        return {'import_id':manifest['manifest_id'],'counts':manifest['proposed_counts'],'mapping_warnings':len(mapper.warnings)}


def main():
    from dotenv import load_dotenv
    from backend.postgres.database import connection_url
    load_dotenv(Path(__file__).resolve().parents[2]/'.env',override=False)
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    dry=commands.add_parser('inspect');dry.add_argument('--source',required=True);dry.add_argument('--destination-user',type=UUID,required=True)
    dry.add_argument('--expected-email',required=True);dry.add_argument('--dry-run',action='store_true',required=True);dry.add_argument('--manifest',required=True)
    run=commands.add_parser('apply');run.add_argument('--manifest',required=True);run.add_argument('--confirm-destination-user',type=UUID,required=True)
    run.add_argument('--expected-source-sha256',required=True);run.add_argument('--acknowledge-exclusions',action='store_true',required=True)
    args=parser.parse_args()
    try:
        runtime=connection_url();admin=connection_url('MIGRATION_DATABASE_URL')
        if args.command=='inspect':
            result=inspect(args.source,args.destination_user,args.expected_email,runtime,admin)
            target=Path(args.manifest)
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('x',encoding='utf-8') as file:json.dump(result,file,indent=2)
            print(canonical({'dry_run':True,'manifest':str(target),'source_sha256':result['source']['sha256'],
                'proposed_counts':result['proposed_counts'],'excluded_temporary':len(result['excluded_temporary_ids'])}))
        else:
            result=apply(json.loads(Path(args.manifest).read_text(encoding='utf-8')),args.confirm_destination_user,
                args.expected_source_sha256,args.acknowledge_exclusions,runtime,admin)
            print(canonical(result))
    except ImportRefused as error:raise SystemExit(str(error)) from None
    except Exception:raise SystemExit('Importer stopped safely. No connection details or source content are logged; inspect configuration/schema and regenerate the dry run if needed.') from None


if __name__=='__main__':main()
