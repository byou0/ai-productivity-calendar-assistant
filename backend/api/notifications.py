"""Single-local-profile notification API; all ownership comes from the server."""
from contextlib import closing
from fastapi import APIRouter, HTTPException, Query, Response, Depends
from backend.database import get_connection
from backend.notification_schemas import RuleCreate, RuleUpdate, ReadUpdate, BrowserClaim
from backend.repositories import notifications as repository
from backend.services import notifications as service
from backend.services.records import RecordConflict, RecordNotFound

def local_profile():
    with closing(get_connection()) as conn:
        try:
            repository.require_workspace(conn)
        except RecordConflict as error:
            raise HTTPException(409, {'code': 'notification_profile_mismatch', 'message': str(error)}) from None


router = APIRouter(prefix='/notifications', tags=['notifications'], dependencies=[Depends(local_profile)])


def call(function, *args):
    try:
        return function(*args)
    except RecordNotFound as error:
        raise HTTPException(404, str(error)) from None
    except (RecordConflict, ValueError) as error:
        raise HTTPException(409, str(error)) from None


@router.get('')
def inbox(limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0, le=5000)):
    return repository.inbox(limit, offset)


@router.get('/rules')
def rules(source_kind: str | None = None, source_id: str | None = None, calendar_id: str | None = None,
          offset: int = Query(default=0, ge=0, le=5000)):
    clauses, args = ['r.account_id=?', repository.CALENDAR_VISIBLE], [repository.account_id()]
    for column, value in [('source_kind', source_kind), ('source_id', source_id), ('calendar_id', calendar_id)]:
        if value is not None:
            clauses.append('r.' + column + '=?'); args.append(value)
    if source_id is not None and source_kind in ('item', 'routine', 'reminder'):
        table = {'item': 'items', 'routine': 'routines', 'reminder': 'reminders'}[source_kind]
        clauses.append(f'r.source_created_at=(SELECT created_at FROM {table} WHERE id=cast(r.source_id AS INTEGER))')
    with closing(get_connection()) as conn:
        rows = conn.execute('''SELECT r.*,coalesce(CASE
            WHEN r.source_kind='routine' THEN (SELECT json_extract(schedule,'$.timezone') FROM routines WHERE id=cast(r.source_id AS INTEGER))
            WHEN r.source_kind='item' THEN (SELECT json_extract(schedule,'$.timezone') FROM recurrence_rules WHERE item_id=cast(r.source_id AS INTEGER) AND valid_until IS NULL)
            WHEN r.source_kind='reminder' THEN (SELECT timezone FROM reminders WHERE id=cast(r.source_id AS INTEGER))
            END,json_extract(r.timing,'$.timezone')) AS effective_timezone,
            coalesce((SELECT title FROM notifications n WHERE n.rule_id=r.id
            ORDER BY n.created_at DESC LIMIT 1),r.source_kind || ' ' || r.source_id) AS title FROM notification_rules r
            WHERE ''' + ' AND '.join(clauses) + ' ORDER BY r.created_at DESC,r.id DESC LIMIT 51 OFFSET ?', (*args, offset)).fetchall()
        records=[]
        for row in rows[:50]:
            value=repository.view(row)
            state=service.source(conn,dict(row)) if row['enabled'] and row['source_kind']!='calendar_event' else None
            scheduled=min((at for _,at in state['candidates'] if at>=repository.now()),default=None) if state else None
            if row['source_kind']=='calendar_event' and row['enabled']:
                saved=conn.execute("SELECT min(scheduled_at) AS at FROM notifications WHERE rule_id=? AND rule_revision=? AND status='scheduled'",(row['id'],row['revision'])).fetchone()
                value['next_scheduled_at']=saved['at']
            else:value['next_scheduled_at']=scheduled.isoformat() if scheduled else None
            records.append(value)
        return {'account_id': repository.account_id(), 'records': records, 'has_more': len(rows) > 50}


@router.post('/rules', status_code=201)
def create_rule(data: RuleCreate):
    return call(service.create_rule, data)


@router.patch('/rules/{rule_id}')
def update_rule(rule_id: str, data: RuleUpdate):
    return call(service.update_rule, rule_id, data)


@router.patch('/{notification_id}/read', status_code=204)
def read(notification_id: str, data: ReadUpdate):
    call(repository.set_read, notification_id, data.read)
    return Response(status_code=204)


@router.get('/{notification_id}/target')
def notification_target(notification_id: str):
    return call(repository.target, notification_id)


@router.delete('/{notification_id}', status_code=204)
def dismiss(notification_id: str):
    call(repository.dismiss, notification_id)
    return Response(status_code=204)


@router.post('/browser-claims')
def browser_claim(data: BrowserClaim):
    return repository.claim_browser(data.device_id, data.since)
