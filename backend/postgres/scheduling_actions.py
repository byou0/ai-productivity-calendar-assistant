"""Scheduling action adapter and conservative persisted-state compensation."""
from uuid import uuid4
from psycopg import sql
from psycopg.types.json import Jsonb
from backend.postgres import scheduling,reminders,items
from backend.recurrence_schemas import RoutineCreate,RoutineUpdate,TaskSchedule,OccurrenceAction,OccurrenceReopen
from backend.schemas import ScheduledReminderCreate,ReminderUpdate
from backend.services.records import RecordConflict
from backend.recurrence import now

OPERATIONS = {'create_routine','update_routine','mark_routine','set_task_recurrence','mark_task_occurrence','reopen_task_occurrence','create_reminder','update_reminder','delete_reminder'}


def execute(conn,user,operation,args,aid):
    if 'reminder' in operation:
        ident = args.get('reminder_id')
        before = items.wire(reminders.get(conn,user,ident,True)) if ident else None
        if operation=='create_reminder':
            after = reminders.create(conn,user,args['item_id'],ScheduledReminderCreate.model_validate(args['reminder'])); ident=after['id']
        elif operation=='update_reminder': after=reminders.update(conn,user,ident,ReminderUpdate(expected_revision=args['expected_revision'],**{change['field']:change['value'] for change in args['changes']}))
        else: reminders.delete(conn,user,ident,args['expected_revision']); after=None
        return {'resource_id':ident,'before':before,'after':after,'summary':operation.replace('_',' ').capitalize(),'reminder_state':True}
    kind = 'routine' if operation.endswith('routine') else 'task'
    ident = args.get('routine_id') if kind=='routine' else args.get('item_id')
    before = scheduling.state(conn,user,kind,ident,True) if ident else None
    reopened = None
    if before and before['parent']['revision']!=args['expected_revision']: raise RecordConflict('The schedule changed. Retrieve it before trying again.')
    if operation=='create_routine':
        view=scheduling.create(conn,user,RoutineCreate.model_validate(args['routine'])); ident=view['id']
    elif operation=='update_routine': view=scheduling.update(conn,user,kind,ident,RoutineUpdate(expected_revision=args['expected_revision'],**{change['field']:change['value'] for change in args['changes']}))
    elif operation=='set_task_recurrence': view=scheduling.update(conn,user,kind,ident,TaskSchedule(expected_revision=args['expected_revision'],schedule=args['schedule'],replace_existing_due=args.get('replace_existing_due',False)))
    elif operation=='reopen_task_occurrence':
        if not any(mark['id']==args['mark_id'] for mark in before['marks']): raise RecordConflict('That occurrence is already reopened or no longer available. Read its current history.')
        reopened=scheduling.reopen_task(conn,user,ident,args['mark_id'],OccurrenceReopen(expected_revision=args['expected_revision'],expected_marked_at=args['expected_marked_at']))
        view=scheduling.describe(conn,user,kind,ident)
    else:
        scheduling.mark(conn,user,kind,ident,OccurrenceAction(request_id='agent-'+aid,expected_revision=args['expected_revision'],rule_id=args['rule_id'],occurrence_date=args['occurrence_date'],status=args['status']))
        view=scheduling.describe(conn,user,kind,ident)
    return {'resource_id':ident,'before':None if before is None else scheduling_view(before,kind), 'after':items.view(items.get(conn,user,ident)) if kind=='task' else view,
        'recurrence_before':before,'recurrence_after':scheduling.state(conn,user,kind,ident),'recurrence_kind':kind,'reopened_mark':reopened,'summary':operation.replace('_',' ').capitalize()+': '+view['title']}


def scheduling_view(state,kind):
    from backend.services.recurrence_projection import describe_state
    view=describe_state(kind,state['parent'],state['rules'],state['marks'])
    return items.view({**state['parent'],'_recurrence':view}) if kind=='task' else view


def restore_fields(conn,user,table,ident,fields):
    fields={key:value for key,value in fields.items() if key not in ('id','owner_id')}
    if table=='routines' and fields.get('schedule') is not None: fields['schedule']=Jsonb(fields['schedule'])
    fields['revision']=uuid4().hex; fields['updated_at']=now()
    conn.execute(sql.SQL('UPDATE app.{} SET {} WHERE owner_id=%s AND id=%s').format(sql.Identifier(table),sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(key)) for key in fields)),(*fields.values(),user.id,ident))


def reverse(conn,user,result):
    ident=result['resource_id']
    if result.get('reminder_state'):
        after,before=result['after'],result['before']
        if after is None: raise RecordConflict('Deleted reminder restoration is not supported safely yet.')
        current=items.wire(reminders.get(conn,user,ident,True))
        if current!=after: raise RecordConflict('The reminder changed after this action.')
        if before is None: reminders.delete(conn,user,ident,after['revision'])
        else: restore_fields(conn,user,'reminders',ident,before)
        return
    kind=result.get('recurrence_kind','task'); before,after=result['recurrence_before'],result['recurrence_after']
    current=scheduling.state(conn,user,kind,ident,True)
    if current!=after: raise RecordConflict('The task/routine or its history changed. Undo newer changes first.')
    reopened=result.get('reopened_mark')
    if reopened:
        saved=conn.execute('SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND item_id=%s AND id=%s FOR UPDATE',(user.id,ident,reopened['id'])).fetchone()
        if not saved or items.wire(saved)!=reopened: raise RecordConflict('The reopened occurrence changed. No history was overwritten.')
    table,column=scheduling.target(kind)
    if before is None:
        dependencies=conn.execute('SELECT 1 FROM app.notification_rules WHERE owner_id=%s AND source_kind=%s AND source_id=%s AND enabled LIMIT 1',(user.id,'routine' if kind=='routine' else 'item',str(ident))).fetchone()
        if dependencies or kind=='task' and conn.execute('SELECT 1 FROM app.reminders WHERE owner_id=%s AND item_id=%s LIMIT 1',(user.id,ident)).fetchone(): raise RecordConflict('Dependent records prevent safe Undo.')
        conn.execute(f'DELETE FROM app.{table} WHERE owner_id=%s AND id=%s',(user.id,ident)); return
    prior_marks={mark['id'] for mark in before['marks']}; prior_rules={rule['id'] for rule in before['rules']}
    if reopened: conn.execute('UPDATE app.recurrence_marks SET deleted_at=NULL WHERE owner_id=%s AND id=%s',(user.id,reopened['id']))
    for mark in after['marks']:
        if mark['id'] not in prior_marks: conn.execute('UPDATE app.recurrence_marks SET deleted_at=%s WHERE owner_id=%s AND id=%s',(now(),user.id,mark['id']))
    for rule in after['rules']:
        if rule['id'] not in prior_rules:
            if conn.execute('SELECT 1 FROM app.recurrence_marks WHERE owner_id=%s AND rule_id=%s LIMIT 1',(user.id,rule['id'])).fetchone(): raise RecordConflict('New schedule has history; it cannot be removed safely.')
            conn.execute('DELETE FROM app.recurrence_rules WHERE owner_id=%s AND id=%s',(user.id,rule['id']))
    conn.execute(f'UPDATE app.recurrence_rules SET valid_until=%s WHERE owner_id=%s AND {column}=%s AND valid_until IS NULL',(now(),user.id,ident))
    for rule in before['rules']:
        conn.execute('UPDATE app.recurrence_rules SET valid_until=%s WHERE owner_id=%s AND id=%s',(rule['valid_until'],user.id,rule['id']))
    restore_fields(conn,user,table,ident,before['parent'])
