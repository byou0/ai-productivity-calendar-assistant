"""Attached reminders only; no notification delivery or SQLite fallback."""
from uuid import uuid4
from psycopg import sql
from backend.schemas import ScheduledReminderCreate, ReminderCreate
from backend.postgres.items import get as get_item, wire
from backend.services.records import RecordConflict
from fastapi import HTTPException
from backend.recurrence import now


def get(conn,user,ident,lock=False):
    row = conn.execute('SELECT * FROM app.reminders WHERE owner_id=%s AND id=%s'+(' FOR UPDATE' if lock else ''),(user.id,ident)).fetchone()
    if not row: raise HTTPException(404,'Reminder not found')
    return row


def listing(conn,user,item_id):
    get_item(conn,user,item_id)
    return [wire(row) for row in conn.execute('SELECT * FROM app.reminders WHERE owner_id=%s AND item_id=%s ORDER BY id',(user.id,item_id))]


def create(conn,user,item_id,data):
    get_item(conn,user,item_id,True)
    values = ScheduledReminderCreate.model_validate(data.model_dump(mode='json')).model_dump(mode='json')
    values.update(owner_id=user.id,item_id=item_id,status='pending',created_at=now(),updated_at=now(),revision=uuid4().hex,legacy_unresolved=False)
    query = sql.SQL('INSERT INTO app.reminders ({}) VALUES ({}) RETURNING *').format(sql.SQL(',').join(map(sql.Identifier,values)),sql.SQL(',').join(sql.Placeholder() for _ in values))
    return wire(conn.execute(query,tuple(values.values())).fetchone())


def update(conn,user,ident,data):
    row = get(conn,user,ident,True)
    if data.expected_revision and data.expected_revision!=row['revision']: raise RecordConflict('This reminder changed. Reload before saving.')
    changes = data.model_dump(exclude_unset=True,mode='json'); changes.pop('expected_revision',None)
    if not changes: return wire(row)
    fields = {key:row[key] for key in ReminderCreate.model_fields}; fields.update({key:value for key,value in changes.items() if key!='status'})
    if 'remind_date' in changes or 'remind_at' in changes:
        fields.update(remind_window_start=None,remind_window_end=None)
    if row['legacy_unresolved'] and not any(key in changes for key in ('remind_date','remind_at')):
        fields = ReminderCreate.model_validate(fields).model_dump(mode='json')
    else:
        fields = ScheduledReminderCreate.model_validate(fields).model_dump(mode='json')
    fields.update(status=changes.get('status',row['status']),revision=uuid4().hex,updated_at=now())
    if 'remind_date' in changes or 'remind_at' in changes: fields['legacy_unresolved']=False
    query = sql.SQL('UPDATE app.reminders SET {} WHERE owner_id=%s AND id=%s RETURNING *').format(sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(key)) for key in fields))
    return wire(conn.execute(query,(*fields.values(),user.id,ident)).fetchone())


def delete(conn,user,ident,expected=None):
    row = get(conn,user,ident,True)
    if expected and row['revision']!=expected: raise RecordConflict('This reminder changed. Reload before deleting.')
    conn.execute('DELETE FROM app.reminders WHERE owner_id=%s AND id=%s',(user.id,ident))
