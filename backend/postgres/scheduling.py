"""Owner-scoped schedule versions and occurrence receipts; never generates task copies."""
from datetime import date, datetime
import json
from uuid import uuid4
from fastapi import HTTPException
from psycopg import sql
from psycopg.types.json import Jsonb
from backend import recurrence
from backend.recurrence_schemas import Schedule
from backend.services.records import RecordConflict, DueConflict
from backend.services.recurrence_projection import describe_state, history_state
from backend.postgres.items import wire


def target(kind):
    return {'routine':('routines','routine_id'),'task':('items','item_id')}[kind]


def parent(conn,user,kind,ident,lock=False):
    table,_ = target(kind)
    row = conn.execute(f'SELECT * FROM app.{table} WHERE owner_id=%s AND id=%s'+(' FOR UPDATE' if lock else ''),(user.id,ident)).fetchone()
    if not row: raise HTTPException(404,'Routine or task not found')
    if kind=='task' and row['type']!='task': raise RecordConflict('Only tasks can have recurrence.')
    return row


def state(conn,user,kind,ident,lock=False):
    row = parent(conn,user,kind,ident,lock)
    _,column = target(kind)
    rules = conn.execute(f'SELECT * FROM app.recurrence_rules WHERE owner_id=%s AND {column}=%s ORDER BY id',(user.id,ident)).fetchall()
    marks = conn.execute(f'SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND {column}=%s AND deleted_at IS NULL ORDER BY id',(user.id,ident)).fetchall()
    return {'parent':wire(row),'rules':[wire(rule) for rule in rules],'marks':[wire(mark) for mark in marks]}


def describe(conn,user,kind,ident):
    saved = state(conn,user,kind,ident)
    return describe_state(kind,saved['parent'],saved['rules'],saved['marks'])


def version(conn,user,kind,ident,schedule,stamp):
    _,column = target(kind)
    previous = conn.execute(f'SELECT 1 FROM app.recurrence_rules WHERE owner_id=%s AND {column}=%s LIMIT 1',(user.id,ident)).fetchone()
    conn.execute(f'UPDATE app.recurrence_rules SET valid_until=%s WHERE owner_id=%s AND {column}=%s AND valid_until IS NULL',(stamp,user.id,ident))
    if schedule:
        beginning = stamp if previous else recurrence.occurrence(schedule,schedule.start_date)
        conn.execute(f'INSERT INTO app.recurrence_rules(id,owner_id,{column},schedule,valid_from) VALUES(%s,%s,%s,%s,%s)',(uuid4().hex,user.id,ident,Jsonb(schedule.model_dump(mode='json')),beginning))


def create(conn,user,data):
    stamp = recurrence.now()
    row = conn.execute('INSERT INTO app.routines(owner_id,title,description,schedule,revision,created_at,updated_at,show_in_overview) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id',
        (user.id,data.title,data.description,Jsonb(data.schedule.model_dump(mode='json')) if data.schedule else None,uuid4().hex,stamp,stamp,data.show_in_overview)).fetchone()
    version(conn,user,'routine',row['id'],data.schedule,stamp)
    saved=describe(conn,user,'routine',row['id'])
    if data.notification and data.notification.enabled:
        from backend.postgres.notifications import create as create_rule
        from backend.notification_schemas import RuleCreate
        create_rule(conn,user,RuleCreate(**data.notification.model_dump(),source_kind='routine',source_id=str(row['id']),expected_revision=saved['revision'],request_id=uuid4()))
    return saved


def touch(conn,user,kind,ident):
    table,_ = target(kind)
    conn.execute(f'UPDATE app.{table} SET revision=%s,updated_at=%s WHERE owner_id=%s AND id=%s',(uuid4().hex,recurrence.now(),user.id,ident))


def update(conn,user,kind,ident,data):
    row = parent(conn,user,kind,ident,True)
    if row['revision']!=data.expected_revision: raise RecordConflict('This record changed. Reload before saving.')
    stamp = recurrence.now()
    if kind=='routine':
        changes = data.model_dump(exclude_unset=True,mode='json'); changes.pop('expected_revision')
        schedule = data.schedule if 'schedule' in changes else Schedule.model_validate(row['schedule']) if row['schedule'] else None
        paused = changes.get('paused',row['paused'])
        if 'schedule' in changes: changes['schedule'] = Jsonb(changes['schedule']) if changes['schedule'] else None
        if changes:
            query = sql.SQL('UPDATE app.routines SET {} WHERE owner_id=%s AND id=%s').format(sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(key)) for key in changes))
            conn.execute(query,(*changes.values(),user.id,ident))
        if 'schedule' in changes or paused!=row['paused']: version(conn,user,kind,ident,None if paused else schedule,stamp)
    else:
        if row['completed_at']: raise RecordConflict('Reopen the task before changing its recurrence.')
        active = conn.execute('SELECT * FROM app.recurrence_rules WHERE owner_id=%s AND item_id=%s AND valid_until IS NULL',(user.id,ident)).fetchone()
        if not active and data.schedule is None: return describe(conn,user,kind,ident)
        if data.schedule and not recurrence.due_matches(data.schedule,row) and not data.replace_existing_due:
            raise DueConflict('The independent deadline conflicts with recurrence. Explicitly choose which schedule to keep.')
        if data.schedule is None or not active or Schedule.model_validate(active['schedule'])!=data.schedule: version(conn,user,kind,ident,data.schedule,stamp)
        conn.execute('UPDATE app.items SET due_date=NULL,due_at=NULL,due_window_start=NULL,due_window_end=NULL,due_text=NULL WHERE owner_id=%s AND id=%s',(user.id,ident))
    touch(conn,user,kind,ident)
    return describe(conn,user,kind,ident)


def mark(conn,user,kind,ident,data):
    row = parent(conn,user,kind,ident,True)
    _,column = target(kind)
    fingerprint = json.dumps(data.model_dump(mode='json',exclude={'request_id','expected_revision'}),sort_keys=True)
    old = conn.execute(f'SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND {column}=%s AND request_id=%s',(user.id,ident,data.request_id)).fetchone()
    if old:
        if old['fingerprint']!=fingerprint: raise RecordConflict('Request ID belongs to a different occurrence operation.')
        return wire(old)
    view = describe(conn,user,kind,ident)
    old = None
    if data.rule_id:
        old = conn.execute(f'SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND {column}=%s AND rule_id=%s AND occurrence_date=%s',(user.id,ident,data.rule_id,data.occurrence_date)).fetchone()
        if old and not old['deleted_at'] and old['status']==data.status: return wire(old)
    if row['revision']!=data.expected_revision: raise RecordConflict('This record changed. Reload before marking.')
    if row.get('paused') or row.get('archived_at') or row.get('completed_at'): raise RecordConflict('Resume or reopen this record before marking.')
    if data.rule_id:
        selected = view['outstanding'] or (view['next_occurrence'] if kind=='task' and data.status=='completed' else None)
        if not selected or selected['rule_id']!=data.rule_id or selected['occurrence_date']!=data.occurrence_date.isoformat(): raise RecordConflict('That occurrence is no longer actionable.')
    elif kind!='routine' or row['schedule'] or data.status!='completed': raise RecordConflict('Scheduled occurrences require an explicit occurrence target.')
    stamp = recurrence.now()
    if old:
        result = conn.execute('UPDATE app.recurrence_marks SET status=%s,marked_at=%s,request_id=%s,fingerprint=%s,deleted_at=NULL WHERE owner_id=%s AND id=%s RETURNING *',(data.status,stamp,data.request_id,fingerprint,user.id,old['id'])).fetchone()
    else:
        result = conn.execute(f'INSERT INTO app.recurrence_marks(id,owner_id,{column},rule_id,occurrence_date,status,marked_at,request_id,fingerprint) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
            (uuid4().hex,user.id,ident,data.rule_id,data.occurrence_date,data.status,stamp,data.request_id,fingerprint)).fetchone()
    touch(conn,user,kind,ident)
    return wire(result)


def history(conn,user,kind,ident,start,end):
    if end<start or (end-start).days>366: raise HTTPException(422,'History range must be ordered and at most 366 days.')
    saved = state(conn,user,kind,ident)
    return history_state(kind,ident,saved['rules'],saved['marks'],start,end)


def reopen_task(conn,user,ident,mark_id,data):
    row = parent(conn,user,'task',ident,True)
    mark = conn.execute('SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND item_id=%s AND id=%s FOR UPDATE',
        (user.id,ident,mark_id)).fetchone()
    if not mark: raise HTTPException(404,'Completed occurrence not found')
    if mark['marked_at'] != data.expected_marked_at: raise RecordConflict('This occurrence changed. Reload its history before reopening.')
    if mark['deleted_at']: return wire(mark)
    if row['revision'] != data.expected_revision: raise RecordConflict('This task changed. Reload before reopening its occurrence.')
    active = conn.execute('SELECT id FROM app.recurrence_rules WHERE owner_id=%s AND item_id=%s AND valid_until IS NULL',(user.id,ident)).fetchone()
    if row['completed_at'] or row['archived_at'] or not active or active['id'] != mark['rule_id']:
        raise RecordConflict('Only an active task occurrence from its current schedule can be reopened.')
    if mark['status'] != 'completed': raise RecordConflict('Only completed occurrences can be reopened.')
    saved = conn.execute('UPDATE app.recurrence_marks SET deleted_at=%s WHERE owner_id=%s AND id=%s RETURNING *',
        (recurrence.now(),user.id,mark_id)).fetchone()
    touch(conn,user,'task',ident)
    return wire(saved)


def edit_mark(conn,user,ident,mark_id,expected,value=None):
    parent(conn,user,'routine',ident,True)
    row = conn.execute('SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND routine_id=%s AND id=%s FOR UPDATE',(user.id,ident,mark_id)).fetchone()
    if not row or row['deleted_at']:
        if value is None: return None
        raise HTTPException(404,'Activity mark not found')
    if value is None and row['rule_id']: raise RecordConflict('Scheduled occurrence marks cannot be deleted here.')
    if row['marked_at'].isoformat()!=expected: raise RecordConflict('This mark changed. Reload before editing.')
    if value and value>recurrence.now(): raise RecordConflict('Completion cannot be in the future.')
    if value is None: conn.execute('UPDATE app.recurrence_marks SET deleted_at=%s WHERE owner_id=%s AND id=%s',(recurrence.now(),user.id,mark_id))
    else: conn.execute('UPDATE app.recurrence_marks SET marked_at=%s WHERE owner_id=%s AND id=%s',(value,user.id,mark_id))
    touch(conn,user,'routine',ident)
    return wire(conn.execute('SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND id=%s',(user.id,mark_id)).fetchone()) if value else None
