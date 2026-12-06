"""Reminder choices on the existing fixed action confirmation and journal."""
import json
from uuid import uuid4
from psycopg.types.json import Jsonb
from backend.notification_schemas import ConfirmReminder, RuleCreate
from backend.services.notification_actions import offer as shared_offer
from backend.services.records import RecordConflict
from backend.postgres import notifications


def offer(row,zone):
    return shared_offer({**row,'arguments':json.dumps(row['arguments'])},zone)


def choices(conn,user,rows,values,zone,*,apply=True):
    by_id={row['id']:row for row in rows};seen=set();prepared=[]
    for value in values:
        choice=ConfirmReminder.model_validate(value);ident=str(choice.action_id)
        if ident in seen or ident not in by_id or not offer(by_id[ident],zone): raise RecordConflict('The reminder is not part of this fixed preview.')
        seen.add(ident);row=by_id[ident]
        args={**row['arguments'],'_notification_choice':choice.model_dump(mode='json',exclude={'action_id'})}
        prepared.append((row,args))
    if apply:
        for row,args in prepared:
            row['arguments']=args
            conn.execute('UPDATE app.agent_actions SET arguments=%s WHERE owner_id=%s AND id=%s',(Jsonb(args),user.id,row['id']))


def attach(conn,user,row,args,result):
    choice=args.get('_notification_choice')
    if not choice or not choice['enabled'] or not result.get('after'): return
    kind={'create_item':'item','create_routine':'routine','create_calendar_event':'calendar_event'}.get(row['operation'])
    if not kind: raise RecordConflict('This action cannot have a suggested reminder.')
    if kind=='calendar_event':
        account=conn.execute('SELECT generation FROM app.calendar_accounts WHERE owner_id=%s AND id=%s',(user.id,str(user.id))).fetchone()
        if not account or account['generation']!=args.get('_calendar_generation'):
            raise RecordConflict('Calendar was reconnected before the app reminder could be saved.')
    after=result['after']
    data=RuleCreate.model_validate({**choice,'source_kind':kind,'source_id':str(result['resource_id']),
        'calendar_id':after.get('calendar_id') if kind=='calendar_event' else None,
        'expected_revision':after['etag'] if kind=='calendar_event' else after['revision'],'request_id':row['id']})
    result['notification_rule']=notifications.create(conn,user,data,row['id'],after if kind=='calendar_event' else None)


def check_undo(conn,user,row):
    result=row['result'] or {}; saved=result.get('notification_rule')
    kind={'create_item':'item','create_routine':'routine','create_calendar_event':'calendar_event'}.get(row['operation'])
    if kind and result.get('after'):
        dependent=conn.execute('''SELECT 1 FROM app.notification_rules WHERE owner_id=%s AND source_kind=%s AND source_id=%s AND enabled
            AND (action_id IS NULL OR action_id<>%s) LIMIT 1''',(user.id,kind,str(result['resource_id']),row['id'])).fetchone()
        if dependent: raise RecordConflict('A reminder was added after this action. Disable it before Undo.')
    if saved:
        current=conn.execute('SELECT revision FROM app.notification_rules WHERE owner_id=%s AND id=%s FOR UPDATE',(user.id,saved['id'])).fetchone()
        if current and current['revision']!=saved['revision']: raise RecordConflict('The attached reminder changed after the action. Review it before Undo.')


def cancel(conn,user,aid):
    conn.execute('UPDATE app.notification_rules SET enabled=false,revision=%s WHERE owner_id=%s AND action_id=%s',(uuid4().hex,user.id,aid))
    conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND rule_id IN (SELECT id FROM app.notification_rules WHERE owner_id=%s AND action_id=%s)",(user.id,user.id,aid))
