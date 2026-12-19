"""The shared Responses loop backed by owner-scoped PostgreSQL chat/actions."""
from datetime import timedelta
import json
from uuid import uuid4
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from backend.ai import provider, read_tools, context,calendar_tools
from backend.postgres import calendar as calendar_binding
from backend.services import calendar as calendar_service,calendar_auth
from backend.services.calendar_errors import CalendarFailure
from backend.organization import organization_context
from backend.postgres import items, scheduling, reminders
from backend.postgres.conversations import Conversations, plain, conflict
from backend.postgres.actions import Actions, WRITES, error
from backend.repositories.conversations import error_envelope

READS = set(read_tools.MODELS)
ALLOWED = READS | set(calendar_tools.READS) | WRITES | {'propose_creation_batch'}


class Chat:
    def __init__(self, pool, user):
        self.store = Conversations(pool,user)
        self.actions = Actions(self.store)
        self.pool, self.user = pool,user

    def read(self, name, arguments, zone):
        if name in calendar_tools.READS:
            args=calendar_tools.READS[name].model_validate_json(arguments)
            with calendar_binding.scope(self.pool,self.user):
                account=str(self.user.id)
                if name=='calendar_status': result={**calendar_auth.status(account),'local_development_only':False}
                elif name=='list_calendars':result=calendar_service.list_calendars(account,args.page_size,args.page_token)
                elif name=='get_calendar_event':result=calendar_service.get_event(account,args.event_id,args.calendar_id)
                else:result=calendar_service.list_events(account,args.start,args.end,args.calendar_id,args.page_size,args.page_token)
            return {'ok':True,'data':result}
        args = read_tools.MODELS[name].model_validate_json(arguments)
        if name=='get_item': return {'ok':True,'data':items.retrieve(self.pool,self.user,args.item_id,zone)}
        with self.store.transaction() as conn:
            if name=='get_routine': return {'ok':True,'data':scheduling.describe(conn,self.user,'routine',args.routine_id)}
            if name=='get_task_recurrence': return {'ok':True,'data':scheduling.describe(conn,self.user,'task',args.item_id)}
            if name=='list_task_completions':
                from backend.postgres.cleared import completed_history
                page=completed_history(conn,self.user,args.item_id,args.limit,args.offset)
                return {'ok':True,'data':{**page,'records':[items.wire(row) for row in page['records']]}}
            if name=='get_reminder': return {'ok':True,'data':items.wire(reminders.get(conn,self.user,args.reminder_id))}
            if name=='list_reminders':
                rows=reminders.listing(conn,self.user,args.item_id)
                if args.status!='all': rows=[row for row in rows if row['status']==args.status]
                return {'ok':True,'data':{'records':rows[args.offset:args.offset+args.limit],'has_more':len(rows)>args.offset+args.limit,'limit':args.limit,'offset':args.offset}}
            if name=='find_routines':
                query='SELECT id FROM app.routines WHERE owner_id=%s'; values=[self.user.id]
                if args.query:
                    literal=args.query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
                    query+=" AND (title ILIKE %s OR coalesce(description,'') ILIKE %s)"; values.extend(['%'+literal+'%']*2)
                rows=conn.execute(query+' ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s',(*values,args.limit+1,args.offset)).fetchall()
                return {'ok':True,'data':{'records':[scheduling.describe(conn,self.user,'routine',row['id']) for row in rows[:args.limit]],'has_more':len(rows)>args.limit,'limit':args.limit,'offset':args.offset}}
            if name=='get_capture':
                capture = conn.execute('SELECT * FROM app.captures WHERE owner_id=%s AND id=%s',(self.user.id,args.capture_id)).fetchone()
                if not capture: return error('not_found','The capture is unavailable.')
                rows = conn.execute('SELECT * FROM app.items WHERE owner_id=%s AND capture_id=%s ORDER BY id LIMIT %s OFFSET %s',(self.user.id,args.capture_id,args.limit+1,args.offset)).fetchall()
                return {'ok':True,'data':{'capture':items.wire(capture),'items':{'records':[items.view(items.get(conn,self.user,row['id']),zone) for row in rows[:args.limit]],'has_more':len(rows)>args.limit,'limit':args.limit,'offset':args.offset}}}
            # Project recurrence before applying dates/sections and pagination, so all
            # consumers use the same authoritative occurrence selection.
            from datetime import datetime,date,timezone
            from zoneinfo import ZoneInfo
            values=[self.user.id]; query='SELECT app.items.*, EXISTS(SELECT 1 FROM app.recurrence_rules r WHERE r.owner_id=app.items.owner_id AND r.item_id=app.items.id AND r.valid_until IS NULL) AS unsupported_recurrence FROM app.items WHERE owner_id=%s'
            if args.archive!='all': query+=' AND archived_at IS '+('NOT NULL' if args.archive=='archived' else 'NULL')
            if args.status!='all': query+=' AND completed_at IS '+('NOT NULL' if args.status=='completed' else 'NULL')
            if args.type: query+=' AND type=%s';values.append(args.type)
            if args.query:
                literal=args.query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
                query+=" AND (title ILIKE %s OR coalesce(description,'') ILIKE %s)";values.extend(['%'+literal+'%']*2)
            if args.has_reminders is not None:
                query+=(' AND EXISTS' if args.has_reminders else ' AND NOT EXISTS')+'(SELECT 1 FROM app.reminders r WHERE r.owner_id=app.items.owner_id AND r.item_id=app.items.id)'
            records=[]
            for source in conn.execute(query+' ORDER BY created_at DESC,id DESC',values).fetchall():
                row=items.view(items.get(conn,self.user,source['id']) if source.get('unsupported_recurrence') else source,zone)
                if args.section and row['section']!=args.section: continue
                if args.due_from or args.due_through:
                    day=row['due_date'] or (datetime.fromisoformat(row['due_at']).astimezone(ZoneInfo(zone)).date().isoformat() if row['due_at'] else None)
                    lower=day or row['due_window_start'];upper=day or row['due_window_end']
                    if not lower or not upper or args.due_from and upper<args.due_from.isoformat() or args.due_through and lower>args.due_through.isoformat(): continue
                records.append(row)
            if args.order=='deadline':
                def deadline(row):
                    if row['due_at']: return datetime.fromisoformat(row['due_at']).timestamp()
                    day=row['due_date'] or row['due_window_start']
                    return datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(zone)).timestamp() if day else float('inf')
                records.sort(key=deadline)
            return {'ok':True,'data':{'records':records[args.offset:args.offset+args.limit],'has_more':len(records)>args.offset+args.limit,'limit':args.limit,'offset':args.offset}}

    def process(self, turn, claimed):
        if not claimed: return self.store.get_turn(turn['conversation_id'],turn['id'])
        control = None
        try:
            control = self.actions.consume(turn)
            self.actions.calendar.execute_pending(turn)
            def pending():
                with self.store.transaction() as conn:
                    return any(block['type']=='interaction' and block['status']=='pending' for block in self.actions.blocks(conn,turn))
            def execute(call):
                try:
                    if call.name not in ALLOWED:
                        result = error('feature_unavailable','This tool is not supported in this workspace. No changes were made; do not claim success.')
                    elif call.name in READS or call.name in calendar_tools.READS: result = self.read(call.name,call.arguments,turn['timezone'])
                    elif call.name=='propose_creation_batch':
                        from backend.postgres.creation_batches import stage
                        result = stage(self,turn,call.arguments)
                        if result.get('ok'): self.finish_plan(turn)
                    else: result = self.actions.stage(turn,call.name,call.arguments)
                except CalendarFailure as failure: result={'ok':False,'error':{'code':failure.code,'message':failure.message,'retryable':failure.retryable}}
                except (ValidationError,ValueError): result = error('invalid_arguments','Correct the documented fields and types; no unsupported operations are available.')
                except HTTPException as failure: result = error('not_found' if failure.status_code==404 else 'operation_unavailable','The requested record or operation is unavailable.')
                encoded = read_tools.bounded_result(result)
                try: trace_arguments = json.loads(call.arguments)
                except ValueError: trace_arguments = {'invalid_json':True}
                with self.store.transaction() as conn:
                    self.store.fenced(conn,turn)
                    conn.execute('INSERT INTO app.chat_tool_executions(id,owner_id,turn_id,attempt,call_id,name,arguments,result,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now()) ON CONFLICT(owner_id,turn_id,attempt,call_id) DO NOTHING',
                        (uuid4().hex,self.user.id,turn['id'],turn['attempt'],call.call_id,call.name,Jsonb(trace_arguments),Jsonb(json.loads(encoded))))
                return context.tool_result(encoded)
            execute.write_enabled = True
            execute.source = turn['source']
            execute.allowed_tools = ALLOWED
            execute.capabilities = 'PostgreSQL tasks/notes, captures, recurring tasks, scheduled/passive routines, attached reminders, and per-user Google Calendar are available. App notification choices are controlled by the user through existing confirmations. Screenshot review is available through Import screenshot; item deletion and message editing are unavailable. Use current bounded reads to identify targets. Never claim unavailable writes succeeded.'
            execute.finalize = lambda: self.finish_plan(turn)
            with self.store.transaction() as conn:
                state = self.store.fenced(conn,turn)
            execute.summary_only = bool(state['plan_locked'])
            execute.pending_interaction = pending
            execute.has_planned = lambda: False
            # Trusted controls can be acknowledged entirely from persisted results.
            if control is not None and control.get('decision')!='answer':
                with self.store.transaction() as conn: control['actions']=self.actions.blocks(conn,turn)
                outcomes = [block for block in control.get('actions',[]) if block['type']=='action_result']
                text = control.get('message') or ('Cancelled. No planned changes were applied.' if control.get('decision')=='cancel' else 'The plan could not be applied. Review the recorded errors.' if any(block['status']=='failed' for block in outcomes) else 'Saved the confirmed changes.' if outcomes else 'No changes were made.')
                if not control.get('ok'): text = control['error']['message']
                if pending(): text = ''
            else:
                text = '' if pending() else provider.generate_reply(self.store.history(turn),turn['timezone'],turn['created_at'].isoformat(),execute)
            recovery=self.actions.calendar.retry_error(turn)
            if recovery: text=''
            blocks = [{'type':'text','text':text}] if text else []
            if recovery: blocks.append(recovery)
        except provider.ProviderFailure as failure:
            blocks = error_envelope(turn,failure.code,failure.message,failure.retryable)['blocks']; text = ''
        except Exception:
            blocks = error_envelope(turn,'reply_failed','The reply could not complete. Your message and recorded outcomes are saved; retry safely.')['blocks']; text = ''
        with self.store.transaction() as conn:
            self.store.fenced(conn,turn)
            if any(block['type']=='error' for block in blocks):
                conn.execute("UPDATE app.agent_actions SET status='cancelled' WHERE owner_id=%s AND turn_id=%s AND status='planned'",(self.user.id,turn['id']))
                conn.execute("UPDATE app.agent_interactions SET status='cancelled' WHERE owner_id=%s AND turn_id=%s AND kind='clarification' AND status='pending'",(self.user.id,turn['id']))
            authoritative = self.actions.blocks(conn,turn)
            # Failed model summaries must not obscure committed operations.
            if control and control.get('actions'):
                known = {block.get('action_id') for block in authoritative if block['type']=='action_result'}
                authoritative.extend(block for block in control['actions'] if block['type']=='action_result' and block['action_id'] not in known)
            blocks.extend(authoritative)
            source = conn.execute('SELECT source_capture_id FROM app.chat_turns WHERE owner_id=%s AND id=%s',(self.user.id,turn['id'])).fetchone()['source_capture_id']
        envelope = {'schema_version':'1.0','conversation_id':turn['conversation_id'],'turn_id':turn['id'],'message_id':turn['assistant_message_id'],'source_capture_id':source,'blocks':blocks}
        self.store.finish(turn,envelope,text)
        return self.store.get_turn(turn['conversation_id'],turn['id'])

    def finish_plan(self,turn):
        self.actions.finalize(turn)
        self.actions.calendar.execute_pending(turn)
        with self.store.transaction() as conn: return {'actions':self.actions.blocks(conn,turn)}

    def submit(self,cid,body): return self.process(*self.store.claim(cid,body))
    def retry(self,cid,tid,key): return self.process(*self.store.retry(cid,tid,key))
