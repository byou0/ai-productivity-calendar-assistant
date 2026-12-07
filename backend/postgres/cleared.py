"""Group completed occurrence history before pagination, without task copies."""
from datetime import datetime,time,timedelta,timezone
from backend.postgres import items,scheduling
from backend.recurrence_schemas import Schedule
from backend import recurrence
from backend.organization import organization_context


def completed_history(conn,user,ident,limit=20,offset=0):
    item=scheduling.parent(conn,user,'task',ident)
    active=conn.execute('SELECT id FROM app.recurrence_rules WHERE owner_id=%s AND item_id=%s AND valid_until IS NULL',(user.id,ident)).fetchone()
    rows=conn.execute("SELECT m.*,r.schedule FROM app.recurrence_marks m JOIN app.recurrence_rules r ON r.owner_id=m.owner_id AND r.id=m.rule_id WHERE m.owner_id=%s AND m.item_id=%s AND m.status='completed' AND m.deleted_at IS NULL ORDER BY m.marked_at DESC,m.id DESC LIMIT %s OFFSET %s",(user.id,ident,limit+1,offset)).fetchall()
    records=[]
    for row in rows[:limit]:
        schedule=Schedule.model_validate(row['schedule'])
        records.append({'id':'occurrence:'+row['id'],'entry_kind':'recurring_occurrence','parent_item_id':ident,'mark_id':row['id'],'title':item['title'],'description':item['description'],'type':'task','section':'cleared','priority':item['priority'],'occurrence_date':row['occurrence_date'],'scheduled_at':recurrence.occurrence(schedule,row['occurrence_date']) if schedule.scheduled_time else None,'timezone':schedule.timezone,'completed_at':row['marked_at'],'created_at':row['marked_at'],'archived_at':None})
        records[-1].update(parent_revision=item['revision'],can_reopen=bool(active and active['id']==row['rule_id'] and not item['archived_at'] and not item['completed_at']))
    return {'records':records,'has_more':len(rows)>limit,'limit':limit,'offset':offset}


def page(conn,user,query=None,item_type=None,limit=50,offset=0,zone=None):
    params=[user.id];where=''
    if item_type:where+=' AND i.type=%s';params.append(item_type)
    if query:
        literal=query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        where+=" AND (i.title ILIKE %s OR coalesce(i.description,'') ILIKE %s)";params.extend(['%'+literal+'%']*2)
    count=offset+limit+1
    ordinary=conn.execute("SELECT i.* FROM app.items i WHERE i.owner_id=%s AND i.section='cleared' AND i.archived_at IS NULL AND NOT EXISTS(SELECT 1 FROM app.recurrence_marks m WHERE m.owner_id=i.owner_id AND m.item_id=i.id AND m.status='completed' AND m.deleted_at IS NULL)"+where+' ORDER BY i.created_at DESC,i.id DESC LIMIT %s',(*params,count)).fetchall()
    groups=conn.execute("""SELECT i.id,i.title,i.priority,i.revision,i.completed_at AS parent_completed,count(*) AS completed_count,max(m.marked_at) AS completed_at,
        (SELECT r.id FROM app.recurrence_rules r WHERE r.owner_id=i.owner_id AND r.item_id=i.id AND r.valid_until IS NULL) AS active_rule_id,
        (SELECT last.id FROM app.recurrence_marks last WHERE last.owner_id=i.owner_id AND last.item_id=i.id AND last.status='completed' AND last.deleted_at IS NULL ORDER BY last.marked_at DESC,last.id DESC LIMIT 1) AS latest_mark_id,
        (SELECT r.schedule FROM app.recurrence_rules r WHERE r.owner_id=i.owner_id AND r.item_id=i.id AND r.valid_until IS NULL) AS active_schedule,
        (SELECT r.schedule FROM app.recurrence_marks last JOIN app.recurrence_rules r ON r.owner_id=last.owner_id AND r.id=last.rule_id WHERE last.owner_id=i.owner_id AND last.item_id=i.id AND last.status='completed' AND last.deleted_at IS NULL ORDER BY last.marked_at DESC,last.id DESC LIMIT 1) AS latest_schedule
        FROM app.items i JOIN app.recurrence_marks m ON m.owner_id=i.owner_id AND m.item_id=i.id WHERE i.owner_id=%s AND i.type='task' AND i.archived_at IS NULL AND m.status='completed' AND m.deleted_at IS NULL"""+where+' GROUP BY i.id ORDER BY completed_at DESC,i.id DESC LIMIT %s',(*params,count)).fetchall()
    records=[items.view(row,zone) for row in ordinary]
    latest={row['id']:row for row in conn.execute('SELECT * FROM app.recurrence_marks WHERE owner_id=%s AND id=ANY(%s)',(user.id,[row['latest_mark_id'] for row in groups])).fetchall()} if groups else {}
    for row in groups:
        records.append({'id':'recurring-task:'+str(row['id']),'entry_kind':'recurring_task','parent_item_id':row['id'],'title':row['title'],'type':'task','section':'cleared','priority':row['priority'],'completed_count':row['completed_count'],'recurrence_schedule':row['active_schedule'] or row['latest_schedule'],'recurrence_active':row['active_schedule'] is not None,'completed_at':row['completed_at'],'created_at':row['completed_at'],'archived_at':None})
        records[-1].update(parent_revision=row['revision'],latest_mark_id=row['latest_mark_id'],latest_occurrence_date=latest[row['latest_mark_id']]['occurrence_date'],can_reopen=bool(not row['parent_completed'] and row['active_rule_id']==latest[row['latest_mark_id']]['rule_id']))
    records.sort(key=lambda row:(datetime.fromisoformat(row['created_at']) if isinstance(row['created_at'],str) else row['created_at'],bool(row.get('entry_kind')),row.get('parent_item_id') or row['id']),reverse=True)
    current=recurrence.now();today=current.astimezone(organization_context(zone)[2]).date();start=datetime.combine(today-timedelta(days=today.weekday()),time.min,organization_context(zone)[2])
    weekly=conn.execute("SELECT (SELECT count(*) FROM app.items WHERE owner_id=%s AND completed_at BETWEEN %s AND %s)+(SELECT count(*) FROM app.recurrence_marks m JOIN app.items i ON i.owner_id=m.owner_id AND i.id=m.item_id WHERE m.owner_id=%s AND m.status='completed' AND m.deleted_at IS NULL AND m.marked_at BETWEEN %s AND %s) AS n",(user.id,start,current,user.id,start,current)).fetchone()['n']
    return {'records':records[offset:offset+limit],'has_more':len(records)>offset+limit,'limit':limit,'offset':offset,'completed_this_week':weekly}
