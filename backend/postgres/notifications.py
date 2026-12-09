"""Owner-scoped notification persistence and restart-safe in-app delivery."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from backend.notification_schemas import ReminderTiming
from backend.postgres import scheduling, items, calendar as binding
from backend.postgres.database import owned_transaction
from backend.services.notification_sources import project_source, digest
from backend.services.records import RecordConflict


def now(): return datetime.now(timezone.utc)


def view(row):
    result=items.wire(row)
    for key in ('fingerprint','request_id'): result.pop(key,None)
    return result


def source(conn,user,rule,event=None):
    if rule['source_kind']=='calendar_event': return project_source(items.wire(rule),event=event)
    ident=rule['source_id']; reminder=None; kind=rule['source_kind']
    if kind=='reminder':
        reminder=conn.execute('SELECT * FROM app.reminders WHERE owner_id=%s AND id=%s',(user.id,ident)).fetchone()
        if not reminder: return None
        ident=reminder['item_id']
    table='routines' if kind=='routine' else 'items'
    parent=conn.execute(f'SELECT * FROM app.{table} WHERE owner_id=%s AND id=%s',(user.id,ident)).fetchone()
    if not parent: return None
    recurring=kind=='routine' or kind!='reminder' and conn.execute('SELECT 1 FROM app.recurrence_rules WHERE owner_id=%s AND item_id=%s AND valid_until IS NULL',(user.id,ident)).fetchone()
    state=scheduling.describe(conn,user,'routine' if kind=='routine' else 'task',int(ident)) if recurring else None
    return project_source(items.wire(rule),parent=items.wire(parent),reminder=items.wire(reminder) if reminder else None,recurrence=state)


def event_source(pool,user,rule):
    from backend.services import calendar as service
    from backend.postgres.calendar_repository import CalendarRepository
    from backend.services.calendar_errors import CalendarFailure
    with binding.scope(pool,user):
        account=CalendarRepository(pool,user).account(str(user.id))
        if not account or not account['credentials'] or account['needs_authorization'] or account['generation']!=rule.get('calendar_generation'):
            raise CalendarFailure(409,'connection_changed','Reconnect Calendar and review this reminder.')
        return service.get_event(str(user.id),rule['source_id'],rule['calendar_id'])


def create(conn,user,data,action_id=None,event=None):
    conn.execute('SELECT id FROM app.app_users WHERE id=%s FOR UPDATE',(user.id,))
    if data.source_kind=='calendar_event':
        pending=conn.execute("SELECT undo_started_at,undo_at FROM app.agent_actions WHERE owner_id=%s AND operation LIKE '%%calendar_event' AND result->>'resource_id'=%s FOR UPDATE",(user.id,data.source_id)).fetchall()
        if any(row['undo_started_at'] and not row['undo_at'] for row in pending): raise RecordConflict('Wait for Calendar Undo before adding a reminder.')
    values=data.model_dump(mode='json'); fingerprint=digest(values)
    prior=conn.execute('SELECT * FROM app.notification_rules WHERE owner_id=%s AND request_id=%s',(user.id,str(data.request_id))).fetchone()
    if prior:
        if prior['fingerprint']!=fingerprint: raise RecordConflict('This reminder submission ID identifies different settings.')
        return view(prior)
    timing={key:values[key] for key in ('offset_minutes','date_hour','timezone','remind_at')}
    rule={'source_kind':data.source_kind,'source_id':data.source_id,'calendar_id':data.calendar_id or '', 'timing':timing}
    state=source(conn,user,rule,event)
    if not state: raise RecordConflict('This source is inactive, undated, passive, or already has Google alerts.')
    revision=state['revision'] if data.source_kind=='calendar_event' else state['revision'].split(':',1)[0]
    if revision!=data.expected_revision: raise RecordConflict('The source changed. Reload before saving its reminder.')
    generation=None
    if data.source_kind=='calendar_event':
        account=conn.execute('SELECT * FROM app.calendar_accounts WHERE owner_id=%s AND id=%s',(user.id,str(user.id))).fetchone()
        if not account or not account['credentials'] or account['needs_authorization']: raise RecordConflict('Connect Calendar first.')
        generation=account['generation'];rule['calendar_id']=event['calendar_id']
    existing=conn.execute('SELECT * FROM app.notification_rules WHERE owner_id=%s AND source_kind=%s AND source_id=%s AND calendar_id=%s',
        (user.id,data.source_kind,data.source_id,rule['calendar_id'])).fetchone()
    if existing and (data.source_kind!='calendar_event' or existing['calendar_generation']==generation):
        raise RecordConflict('A reminder already exists. Edit it in Notifications.')
    if existing:
        conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND rule_id=%s",(user.id,existing['id']))
    timing['timezone']=state['timezone']
    return view(conn.execute('''INSERT INTO app.notification_rules(id,owner_id,account_id,source_kind,source_id,calendar_id,timing,enabled,revision,
        calendar_generation,source_created_at,action_id,request_id,fingerprint,created_at)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(id) DO UPDATE SET timing=excluded.timing,enabled=excluded.enabled,revision=excluded.revision,
        calendar_generation=excluded.calendar_generation,source_created_at=excluded.source_created_at,action_id=excluded.action_id,
        request_id=excluded.request_id,fingerprint=excluded.fingerprint,checked_at=NULL,next_check_at=NULL,last_error=NULL,created_at=excluded.created_at
        WHERE app.notification_rules.owner_id=excluded.owner_id RETURNING *''',
        (existing['id'] if existing else uuid4().hex,user.id,str(user.id),data.source_kind,data.source_id,rule['calendar_id'],Jsonb(timing),data.enabled,uuid4().hex,
         generation,state.get('created_at'),action_id,str(data.request_id),fingerprint,now())).fetchone())


def create_rule(pool,user,data):
    event=None
    if data.source_kind=='calendar_event':
        from backend.services import calendar as service
        with binding.scope(pool,user): event=service.get_event(str(user.id),data.source_id,data.calendar_id)
    with owned_transaction(pool,user) as conn: return create(conn,user,data,event=event)


def get(conn,user,ident,lock=False):
    row=conn.execute('SELECT * FROM app.notification_rules WHERE owner_id=%s AND id=%s'+(' FOR UPDATE' if lock else ''),(user.id,ident)).fetchone()
    if not row: raise HTTPException(404,'Reminder rule not found.')
    return row


def update_rule(pool,user,ident,data):
    with owned_transaction(pool,user) as conn: initial=get(conn,user,ident)
    enabled=data.enabled if 'enabled' in data.model_fields_set else initial['enabled']
    event=event_source(pool,user,initial) if enabled and initial['source_kind']=='calendar_event' else None
    with owned_transaction(pool,user) as conn:
        row=get(conn,user,ident,True)
        if row.get('action_id') and conn.execute('SELECT 1 FROM app.agent_actions WHERE owner_id=%s AND id=%s AND undo_started_at IS NOT NULL AND undo_at IS NULL',(user.id,row['action_id'])).fetchone():
            raise RecordConflict('Wait for Undo before editing this reminder.')
        if row['revision']!=data.expected_revision: raise RecordConflict('The reminder changed. Reload before saving.')
        timing={**row['timing'],**data.model_dump(mode='json',exclude_unset=True,exclude={'enabled','expected_revision'})}
        previous_timing=dict(row['timing'])
        ReminderTiming.model_validate(timing)
        if enabled:
            if row['source_kind']=='calendar_event':
                account=conn.execute('SELECT generation,credentials,needs_authorization FROM app.calendar_accounts WHERE owner_id=%s AND id=%s',(user.id,str(user.id))).fetchone()
                if not account or not account['credentials'] or account['needs_authorization'] or account['generation']!=row['calendar_generation']:
                    raise RecordConflict('Calendar was reconnected. Review a fresh reminder for this connection.')
            state=source(conn,user,{**row,'timing':timing},event)
            if not state: raise RecordConflict('This source cannot currently deliver a reminder.')
            if (state['active_rule'] or row['source_kind']=='reminder') and 'timezone' in data.model_fields_set and timing['timezone']!=state['timezone']:
                raise RecordConflict('This reminder follows its source timezone; edit the source first.')
            timing['timezone']=state['timezone']
            if state['active_rule'] or row['source_kind']=='reminder': previous_timing['timezone']=state['timezone']
        if timing==previous_timing and enabled==row['enabled']:
            return view(conn.execute('UPDATE app.notification_rules SET timing=%s WHERE owner_id=%s AND id=%s RETURNING *',(Jsonb(timing),user.id,ident)).fetchone())
        conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND rule_id=%s",(user.id,ident))
        return view(conn.execute('UPDATE app.notification_rules SET timing=%s,enabled=%s,revision=%s,checked_at=NULL,next_check_at=NULL,last_error=NULL WHERE owner_id=%s AND id=%s RETURNING *',
            (Jsonb(timing),enabled,uuid4().hex,user.id,ident)).fetchone())


VISIBLE="""n.owner_id=%s AND n.status='delivered' AND n.dismissed_at IS NULL AND r.enabled AND r.revision=n.rule_revision
 AND (r.source_kind<>'calendar_event' OR EXISTS(SELECT 1 FROM app.calendar_accounts a WHERE a.owner_id=r.owner_id AND a.id=r.account_id
 AND a.generation=r.calendar_generation AND a.credentials IS NOT NULL AND NOT a.needs_authorization))"""
JOIN=' FROM app.notifications n JOIN app.notification_rules r ON r.owner_id=n.owner_id AND r.id=n.rule_id WHERE '


def inbox(pool,user,limit=30,offset=0):
    with owned_transaction(pool,user) as conn:
        rows=conn.execute('SELECT n.*'+JOIN+VISIBLE+' ORDER BY n.delivered_at DESC,n.id DESC LIMIT %s OFFSET %s',(user.id,limit+1,offset)).fetchall()
        unread=conn.execute('SELECT count(*) AS n'+JOIN+VISIBLE+' AND n.read_at IS NULL',(user.id,)).fetchone()['n']
        return {'account_id':str(user.id),'records':[view(row) for row in rows[:limit]],'unread_count':unread,'has_more':len(rows)>limit}


def rules(pool,user,kind=None,ident=None,calendar_id=None,offset=0):
    with owned_transaction(pool,user) as conn:
        query="""SELECT r.* FROM app.notification_rules r WHERE r.owner_id=%s AND (r.source_kind<>'calendar_event'
            OR EXISTS(SELECT 1 FROM app.calendar_accounts a WHERE a.owner_id=r.owner_id AND a.id=r.account_id
            AND a.generation=r.calendar_generation AND a.credentials IS NOT NULL AND NOT a.needs_authorization))""";args=[user.id]
        for key,value in [('source_kind',kind),('source_id',ident),('calendar_id',calendar_id)]:
            if value is not None: query+=' AND r.'+key+'=%s';args.append(value)
        rows=conn.execute(query+' ORDER BY created_at DESC,id DESC LIMIT 51 OFFSET %s',(*args,offset)).fetchall()
        records=[]
        for row in rows[:50]:
            value=view(row); value['effective_timezone']=row['timing']['timezone'];value['title']=row['source_kind']+' '+row['source_id']
            if row['source_kind']!='calendar_event':
                state=source(conn,user,row)
                if state: value.update(title=state['title'],effective_timezone=state['timezone'])
                upcoming=min((at for _,at in state['candidates'] if at>=now()),default=None) if state and row['enabled'] else None
                value['next_scheduled_at']=upcoming.isoformat() if upcoming else None
            else:
                notification=conn.execute('SELECT title FROM app.notifications WHERE owner_id=%s AND rule_id=%s ORDER BY created_at DESC LIMIT 1',(user.id,row['id'])).fetchone()
                if notification: value['title']=notification['title']
                scheduled=conn.execute("SELECT min(scheduled_at) AS at FROM app.notifications WHERE owner_id=%s AND rule_id=%s AND rule_revision=%s AND status='scheduled' AND dismissed_at IS NULL",(user.id,row['id'],row['revision'])).fetchone()
                value['next_scheduled_at']=scheduled['at'].isoformat() if scheduled['at'] and row['enabled'] else None
            records.append(value)
        return {'account_id':str(user.id),'records':records,'has_more':len(rows)>50}


def set_read(pool,user,ident,read):
    with owned_transaction(pool,user) as conn:
        if not conn.execute("UPDATE app.notifications SET read_at=%s WHERE owner_id=%s AND id=%s AND status='delivered'",(now() if read else None,user.id,ident)).rowcount:
            raise HTTPException(404,'Notification not found.')


def dismiss(pool,user,ident):
    with owned_transaction(pool,user) as conn:
        if not conn.execute("UPDATE app.notifications SET dismissed_at=coalesce(dismissed_at,%s),status='cancelled' WHERE owner_id=%s AND id=%s",(now(),user.id,ident)).rowcount:
            raise HTTPException(404,'Notification not found.')


def current(conn,user,row):
    rule=get(conn,user,row['rule_id'])
    if rule['source_kind']=='calendar_event': return True # Worker verifies external state; never network inside inbox transactions.
    state=source(conn,user,rule)
    return bool(state and state['revision']==row['source_version'] and (not row['target'].get('rule_id') or any(key==row['occurrence_key'] for key,_ in state['candidates'])))


def target(pool,user,ident):
    with owned_transaction(pool,user) as conn:
        row=conn.execute('SELECT n.*'+JOIN+VISIBLE+' AND n.id=%s',(user.id,ident)).fetchone()
        if not row or not current(conn,user,row): raise HTTPException(404,'The notification source is no longer active.')
        return {'target':row['target']}


def claim_browser(pool,user,device,since):
    with owned_transaction(pool,user) as conn:
        rows=conn.execute('SELECT n.*'+JOIN+VISIBLE+''' AND n.read_at IS NULL AND n.delivered_at>=%s
            AND NOT EXISTS(SELECT 1 FROM app.notification_browser_receipts b WHERE b.owner_id=n.owner_id AND b.notification_id=n.id AND b.device_id=%s)
            ORDER BY n.delivered_at,n.id LIMIT 5 FOR UPDATE OF n SKIP LOCKED''',(user.id,since,str(device))).fetchall()
        ready=[]
        for row in rows:
            if not current(conn,user,row):
                conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND id=%s",(user.id,row['id']));continue
            inserted=conn.execute('INSERT INTO app.notification_browser_receipts(owner_id,notification_id,account_id,device_id,claimed_at) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING notification_id',
                (user.id,row['id'],str(user.id),str(device),now())).fetchone()
            if inserted: ready.append(view(row))
        return {'account_id':str(user.id),'records':ready}


def process(pool,user,lease_token):
    """One claimed owner. Network reads outside SQL; revalidate lease and revision."""
    with owned_transaction(pool,user) as conn:
        lease=conn.execute("SELECT * FROM app.notification_worker_leases WHERE owner_id=%s AND name='notifications' FOR UPDATE",(user.id,)).fetchone()
        if not lease or lease['owner']!=str(lease_token) or lease['expires_at']<=now(): return 0
        # Explicit saved reminders are existing user opt-ins, not inferred task alerts.
        reminders=conn.execute("""SELECT m.* FROM app.reminders m WHERE m.owner_id=%s AND m.status='pending' AND NOT m.legacy_unresolved AND m.timezone IS NOT NULL
            AND NOT EXISTS(SELECT 1 FROM app.notification_rules r WHERE r.owner_id=m.owner_id AND r.source_kind='reminder' AND r.source_id=m.id::text) LIMIT 100""",(user.id,)).fetchall()
        for reminder in reminders:
            conn.execute('''INSERT INTO app.notification_rules(id,owner_id,account_id,source_kind,source_id,timing,enabled,revision,request_id,fingerprint,created_at,source_created_at)
                VALUES(%s,%s,%s,'reminder',%s,%s,true,%s,%s,'saved-reminder',%s,%s) ON CONFLICT DO NOTHING''',
                (uuid4().hex,user.id,str(user.id),str(reminder['id']),Jsonb({'offset_minutes':0,'date_hour':9,'timezone':reminder['timezone'],'remind_at':None}),uuid4().hex,'saved-reminder:'+str(reminder['id']),now(),reminder['created_at']))
        rows=conn.execute("SELECT * FROM app.notification_rules WHERE owner_id=%s AND (source_kind<>'calendar_event' OR NOT enabled OR next_check_at IS NULL OR next_check_at<=%s) ORDER BY checked_at NULLS FIRST,id LIMIT 100",(user.id,now())).fetchall()
    delivered=0; external=0
    for rule in rows:
        event=None;failure=None;delay=60
        if rule['enabled'] and rule['source_kind']=='calendar_event':
            if external>=5: continue
            external+=1
            try: event=event_source(pool,user,rule)
            except Exception as exc:
                failure=getattr(exc,'code','calendar_unavailable')
                try: delay=max(15,min(3600,int(getattr(exc,'retry_after',None) or 60)))
                except (ValueError,TypeError): delay=60
        with owned_transaction(pool,user) as conn:
            lease=conn.execute("SELECT * FROM app.notification_worker_leases WHERE owner_id=%s AND name='notifications' FOR UPDATE",(user.id,)).fetchone()
            if not lease or lease['owner']!=str(lease_token) or lease['expires_at']<=now(): return delivered
            row=get(conn,user,rule['id'],True)
            if row['revision']!=rule['revision']: continue
            if rule['source_kind']=='calendar_event':
                account=conn.execute('SELECT * FROM app.calendar_accounts WHERE owner_id=%s AND id=%s',(user.id,str(user.id))).fetchone()
                if not account or not account['credentials'] or account['needs_authorization'] or account['generation']!=rule['calendar_generation']: failure='connection_changed'
            conn.execute('UPDATE app.notification_rules SET checked_at=%s,last_error=%s,next_check_at=%s WHERE owner_id=%s AND id=%s',
                (now(),failure,now()+timedelta(seconds=delay) if rule['source_kind']=='calendar_event' else None,user.id,rule['id']))
            if failure:
                # Never expose stale Calendar notifications while authorization/provider state is uncertain.
                conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND rule_id=%s",(user.id,rule['id']));continue
            try: state=source(conn,user,rule,event) if rule['enabled'] else None
            except ValueError: state=None
            if not state:
                if rule['enabled']:
                    conn.execute("UPDATE app.notification_rules SET last_error='source_inactive' WHERE owner_id=%s AND id=%s",(user.id,rule['id']))
                conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND rule_id=%s",(user.id,rule['id']));continue
            keys=[key for key,_ in state['candidates']]
            conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND rule_id=%s AND (rule_revision<>%s OR NOT (occurrence_key=ANY(%s)))",
                (user.id,rule['id'],rule['revision'],keys))
            for key,at in state['candidates']:
                ident=digest([rule['id'],rule['revision'],key]); target=dict(state['target'])
                if state['active_rule']: target.update(rule_id=key.split(':')[0],occurrence_date=key.split(':')[1])
                conn.execute('''INSERT INTO app.notifications(id,owner_id,account_id,rule_id,rule_revision,occurrence_key,source_version,title,target,scheduled_at,status,created_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'scheduled',%s) ON CONFLICT DO NOTHING''',
                    (ident,user.id,str(user.id),rule['id'],rule['revision'],key,state['revision'],state['title'],Jsonb(target),at,now()))
                conn.execute("UPDATE app.notifications SET status=CASE WHEN delivered_at IS NULL THEN 'scheduled' ELSE 'delivered' END,title=%s,target=%s,source_version=%s,scheduled_at=%s WHERE owner_id=%s AND id=%s AND dismissed_at IS NULL",
                    (state['title'],Jsonb(target),state['revision'],at,user.id,ident))
                delivered+=conn.execute("UPDATE app.notifications SET status='delivered',delivered_at=%s WHERE owner_id=%s AND id=%s AND status='scheduled' AND scheduled_at<=%s AND dismissed_at IS NULL",(now(),user.id,ident,now())).rowcount
    return delivered
