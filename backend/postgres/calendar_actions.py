"""Calendar actions execute after SQL commits, with durable per-owner recovery."""
from datetime import timedelta
from uuid import uuid4
import json
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from backend.ai import calendar_tools
from backend.calendar_schemas import EventUpdate
from backend.postgres import calendar as binding
from backend.postgres.calendar_repository import CalendarRepository
from backend.postgres.conversations import now,conflict,plain
from backend.services import calendar as service,calendar_auth as auth,calendar_conflicts
from backend.services.calendar_errors import CalendarFailure
from backend.services import approval

WRITES=set(calendar_tools.WRITES)


class CalendarActions:
    def __init__(self,actions):
        self.actions,self.store=actions,actions.store
        self.pool,self.user=self.store.pool,self.store.user
        self.repo=CalendarRepository(self.pool,self.user)
    def prepare(self,name,args):
        with binding.scope(self.pool,self.user):
            if not auth.status(str(self.user.id))['connected']: raise CalendarFailure(409,'calendar_disconnected','Connect Google Calendar first.')
            payload=args.model_dump(mode='json')
            payload['calendar_id']=service.resolve_calendar(str(self.user.id),args.calendar_id)
            payload['_calendar_account']=str(self.user.id)
            payload['_calendar_generation']=self.repo.account(str(self.user.id))['generation']
            payload['_target_title']=args.event.title if name=='create_calendar_event' else ''
            if name!='create_calendar_event':
                if name=='update_calendar_event':
                    if len({change.field for change in args.changes})!=len(args.changes): raise ValueError('Duplicate event changes')
                    EventUpdate.model_validate({change['field']:change['value'] for change in payload['changes']})
                event=service.get_event(str(self.user.id),args.event_id,args.calendar_id)
                if event['etag']!=args.expected_etag: raise CalendarFailure(409,'stale_event','Retrieve current event details before proposing this change.')
                payload.update(_before=event,_target_title=event['title'],calendar_id=event['calendar_id'])
                payload['_calendar_name'] = event.get('calendar_name') or event['calendar_id']
            return payload
    def rows(self,conn,turn):
        interactions=conn.execute('SELECT turn_id,payload FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND (resolved_by=%s OR turn_id=%s)',(self.user.id,turn['conversation_id'],turn['id'],turn['id'])).fetchall()
        sources={turn['id']}|{row['turn_id'] for row in interactions}
        ids=[aid for row in interactions for aid in row['payload'].get('action_ids',[])]
        return conn.execute('SELECT a.* FROM app.agent_actions a JOIN app.chat_turns t ON t.owner_id=a.owner_id AND t.id=a.turn_id WHERE a.owner_id=%s AND t.conversation_id=%s AND (a.turn_id=ANY(%s) OR a.id=ANY(%s)) AND a.operation=ANY(%s) ORDER BY a.sequence',(self.user.id,turn['conversation_id'],list(sources),ids,list(WRITES))).fetchall()

    def execute_pending(self,turn):
        with self.store.transaction() as conn:
            self.store.fenced(conn,turn); rows=self.rows(conn,turn)
        for row in rows:
            prior=row.get('result') or {}
            eligible=row['status']=='ready' or row['status']=='executing' and (not row['external_lease_until'] or row['external_lease_until']<now()) or row['status']=='failed' and prior.get('error',{}).get('retryable') and turn['attempt']>1
            if not eligible: continue
            lease=now()+timedelta(seconds=120)
            with self.store.transaction() as conn:
                self.store.fenced(conn,turn)
                fresh=conn.execute('SELECT * FROM app.agent_actions WHERE owner_id=%s AND id=%s FOR UPDATE',(self.user.id,row['id'])).fetchone()
                if fresh['status'] in ('succeeded','cancelled','planned','pending_confirmation') or fresh['status']=='executing' and fresh['external_lease_until'] and fresh['external_lease_until']>=now():continue
                approvals=conn.execute("SELECT payload FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND kind='confirmation' AND status='resolved'",(self.user.id,turn['conversation_id'])).fetchall()
                if not any(saved['payload'].get('resolution_decision')=='confirm' and saved['payload'].get('approved_fingerprints',{}).get(str(fresh['id']))==approval.fingerprint(fresh) for saved in approvals):
                    result={'summary':'Calendar action needs fresh approval','error':{'code':'approval_required','message':'No Calendar write was authorized for this exact proposal. Request a fresh preview.','retryable':False}}
                    prior=conn.execute('SELECT status FROM app.calendar_operations WHERE owner_id=%s AND account_id=%s AND request_key=%s',(self.user.id,str(self.user.id),'agent-'+fresh['id'])).fetchone()
                    if prior and prior['status'] in ('uncertain','succeeded'):
                        result['uncertain']=True
                        result['error']['message']='Approval metadata does not match this earlier attempt. Check Calendar and reconcile its recorded outcome before proposing another event; no new write was attempted.'
                    conn.execute("UPDATE app.agent_actions SET status='failed',result=%s WHERE owner_id=%s AND id=%s",(Jsonb(result),self.user.id,fresh['id']))
                    continue
                row=fresh
                conn.execute("UPDATE app.agent_actions SET status='executing',external_lease_until=%s WHERE owner_id=%s AND id=%s",(lease,self.user.id,row['id']))
            args=row['arguments']
            try:
                with binding.scope(self.pool,self.user):
                    if args['_calendar_account']!=str(self.user.id) or self.repo.account(str(self.user.id))['generation']!=args['_calendar_generation']: raise CalendarFailure(409,'connection_changed','Calendar was disconnected or reconnected. Request a fresh action.')
                    previous=self.repo.operation('agent-'+row['id'])
                    if not previous or previous['status'] not in ('uncertain','succeeded'):
                        overlaps=calendar_conflicts.find(args,row['operation'],turn['timezone'])
                        versions={event['id']:event['etag'] for event in overlaps}
                        if any(args.get('_approved_conflicts',{}).get(ident)!=version for ident,version in versions.items()):
                            self.conflict(turn,row,args,lease,overlaps,versions);continue
                    data=args.get('event') if row['operation']=='create_calendar_event' else {change['field']:change['value'] for change in args['changes']} if row['operation']=='update_calendar_event' else None
                    value=service.write(str(self.user.id),row['operation'].split('_')[0],'agent-'+row['id'],data,args.get('event_id'),args.get('expected_etag'),args['calendar_id'])
                result={'before':args.get('_before'),'after':None if row['operation']=='delete_calendar_event' else value,'resource_id':value.get('id') or args.get('event_id'),'summary':row['operation'].replace('_',' ').capitalize()+': '+(value.get('title') or args['_target_title'])}
                status='succeeded'
            except Exception as failure:
                status='failed';result={'before':args.get('_before'),'after':None,'resource_id':args.get('event_id'),'summary':'Calendar action did not complete','error':{'code':failure.code if isinstance(failure,CalendarFailure) else 'calendar_unavailable','message':failure.message if isinstance(failure,CalendarFailure) else 'Calendar could not complete the operation. Retry the saved reply safely.','retryable':failure.retryable if isinstance(failure,CalendarFailure) else True}}
                operation=self.repo.operation('agent-'+row['id'])
                result['uncertain']=bool(operation and operation['status']=='uncertain')
                if result['uncertain']:result['summary']='Calendar outcome uncertain: '+args['_target_title']
            with self.store.transaction() as conn:
                if status=='succeeded' and row['operation']=='create_calendar_event':
                    from backend.postgres.notification_actions import attach
                    try:
                        with conn.transaction(): attach(conn,self.user,row,args,result)
                    except Exception:
                        result['notification_warning']='The event was saved, but its app reminder was not. Review it in Notifications or the event editor.'
                conn.execute("UPDATE app.agent_actions SET status=%s,result=%s,external_lease_until=NULL WHERE owner_id=%s AND id=%s AND status='executing' AND external_lease_until=%s",(status,Jsonb(result),self.user.id,row['id'],lease))
    def conflict(self,turn,row,args,lease,overlaps,versions):
        question=('This overlaps '+str(len(overlaps))+' event(s) on the selected calendar: '+'; '.join(event['title'] for event in overlaps[:3])+'. Schedule anyway or choose another time?')[:600]
        payload={'calendar_conflict':True,'action_ids':[row['id']],'conflict_signatures':versions,'conflicts':overlaps,'preview':[self.actions.preview(row,turn['timezone'])],'known_intent':'Resolve overlap for the saved event.','controls':[{'id':str(uuid4()),'kind':kind,'label':label} for kind,label in [('confirm','Schedule anyway'),('answer','Choose another time'),('cancel','Cancel')]]}
        with self.store.transaction() as conn:
            self.store.fenced(conn,turn)
            payload['proposal_fingerprints']=approval.bindings([row])
            changed=conn.execute("UPDATE app.agent_actions SET status='pending_confirmation',external_lease_until=NULL WHERE owner_id=%s AND id=%s AND status='executing' AND external_lease_until=%s",(self.user.id,row['id'],lease)).rowcount
            if changed:conn.execute("INSERT INTO app.agent_interactions(id,owner_id,conversation_id,turn_id,kind,status,question,payload,created_at,expires_at) VALUES(%s,%s,%s,%s,'confirmation','pending',%s,%s,%s,%s)",(str(uuid4()),self.user.id,turn['conversation_id'],turn['id'],question,Jsonb(payload),now(),now()+timedelta(minutes=15)))
    def retry_error(self,turn):
        with self.store.transaction() as conn:
            rows=self.rows(conn,turn)
        if any(row['status'] in ('ready','executing') or row['status']=='failed' and (row['result'] or {}).get('error',{}).get('retryable') for row in rows):
            return {'type':'error','code':'calendar_incomplete','message':'Calendar processing is unfinished. Saved successful actions will not repeat; retry this reply to recover the same operation.','retryable':True}
        return None
    def undo(self,cid,request_id,aid):
        from backend.services.undo import calendar_compensation
        target='action:'+str(aid)
        with self.store.transaction() as conn:
            self.store.conversation(conn,cid,True);self.store.expire(conn,cid)
            prior=conn.execute('SELECT * FROM app.agent_undo_requests WHERE owner_id=%s AND conversation_id=%s AND request_id=%s',(self.user.id,str(cid),str(request_id))).fetchone()
            if prior:
                if prior['target']!=target:conflict('request_mismatch','Undo request belongs to another target.')
                if prior['result'].get('status')=='undone':return prior['result']
            row=conn.execute('SELECT a.* FROM app.agent_actions a JOIN app.chat_turns t ON t.owner_id=a.owner_id AND t.id=a.turn_id WHERE a.owner_id=%s AND t.conversation_id=%s AND a.id=%s FOR UPDATE OF a',(self.user.id,str(cid),str(aid))).fetchone()
            if not row:raise HTTPException(404,'Action not found')
            values=plain(row);values['arguments']=json.dumps(values['arguments']);values['result']=json.dumps(values['result'])
            compensation=calendar_compensation(values)
            if row['status']!='succeeded' or not compensation:conflict('undo_unavailable','This Calendar action cannot be safely reversed.')
            result={'status':'undone','action_ids':[str(aid)],'calendar_changed':True}
            if row['undo_at']:return result
            if conn.execute("SELECT 1 FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND status='processing'",(self.user.id,str(cid))).fetchone():conflict('conversation_busy','Wait for the current reply before Undo.')
            from backend.postgres.notification_actions import check_undo
            check_undo(conn,self.user,row)
            args=row['arguments'];after=row['result']['after']
            conn.execute('INSERT INTO app.agent_undo_requests(owner_id,conversation_id,request_id,target,result,created_at) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(self.user.id,str(cid),str(request_id),target,Jsonb({'status':'pending'}),now()))
            conn.execute('UPDATE app.agent_actions SET undo_started_at=coalesce(undo_started_at,now()) WHERE owner_id=%s AND id=%s',(self.user.id,str(aid)))
        with binding.scope(self.pool,self.user):
            try:
                if args['_calendar_account']!=str(self.user.id) or self.repo.account(str(self.user.id))['generation']!=args['_calendar_generation']:raise CalendarFailure(409,'connection_changed','The Google connection changed. Review this event in Calendar.')
                restored=service.write(str(self.user.id),compensation['operation'],'undo-'+str(aid),data=compensation['data'],event_id=after['id'],etag=row['undo_expected_revision'] or after['etag'],calendar_id=after['calendar_id'])
            except CalendarFailure as failure:
                if not failure.retryable:
                    with self.store.transaction() as conn:
                        conn.execute('UPDATE app.agent_actions SET undo_started_at=NULL WHERE owner_id=%s AND id=%s',(self.user.id,str(aid)))
                raise
        with self.store.transaction() as conn:
            from backend.postgres.notification_actions import cancel
            cancel(conn,self.user,str(aid))
            before=row['result'].get('before')
            if compensation['operation']=='update' and before and restored.get('etag'):
                for candidate in conn.execute("SELECT * FROM app.agent_actions WHERE owner_id=%s AND id<>%s AND status='succeeded' AND undo_at IS NULL AND operation IN ('create_calendar_event','update_calendar_event')",(self.user.id,str(aid))).fetchall():
                    prior_args=candidate['arguments'];prior=(candidate['result'] or {}).get('after') or {}
                    if (prior.get('id'),prior.get('calendar_id'),prior_args.get('_calendar_generation'),candidate['undo_expected_revision'] or prior.get('etag'))==(after['id'],after['calendar_id'],args['_calendar_generation'],before.get('etag')):
                        conn.execute('UPDATE app.agent_actions SET undo_expected_revision=%s WHERE owner_id=%s AND id=%s',(restored['etag'],self.user.id,candidate['id']))
            conn.execute('UPDATE app.agent_actions SET undo_at=now(),undo_started_at=NULL WHERE owner_id=%s AND id=%s',(self.user.id,str(aid)))
            conn.execute('UPDATE app.agent_undo_requests SET result=%s WHERE owner_id=%s AND conversation_id=%s AND request_id=%s',(Jsonb(result),self.user.id,str(cid),str(request_id)))
        return result
