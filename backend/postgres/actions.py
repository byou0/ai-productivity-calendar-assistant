"""Validated ordinary-item proposals, fixed confirmations and transactional Undo."""
from datetime import timedelta
from uuid import uuid4
import json
import os
from fastapi import HTTPException
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from backend.ai import write_tools, calendar_tools
from backend.postgres.calendar_actions import CalendarActions, WRITES as CALENDAR_WRITES
from backend.schemas import ItemUpdate
from backend.postgres import items, scheduling, reminders, scheduling_actions
from backend.postgres.conversations import plain, now, conflict
from backend.services.actions import action_block
from backend.services.records import RecordConflict
from backend.services import approval

WRITES = {'create_item','update_item','request_clarification','resolve_interaction'} | scheduling_actions.OPERATIONS | CALENDAR_WRITES


def error(code, message): return {'ok':False,'error':{'code':code,'message':message}}


class Actions:
    def __init__(self, store):
        self.store, self.user = store, store.user
        store.blocks, store.refresh_block = self.blocks, self.refresh
        self.calendar=CalendarActions(self)

    def rows(self, conn, tid):
        return conn.execute('SELECT * FROM app.agent_actions WHERE owner_id=%s AND turn_id=%s ORDER BY sequence',(self.user.id,tid)).fetchall()

    def block(self, row):
        values = plain(row)
        result = values.get('result')
        if result:
            result = dict(result)
            for key in ('before','after'):
                if result.get(key) and row['operation'] in ('create_item','update_item'): result[key] = items.view(result[key])
        if result and result.get('recurrence_kind')=='task':
            for key,saved in [('before',result.get('recurrence_before')),('after',result.get('recurrence_after'))]:
                if saved: result[key]=scheduling_actions.scheduling_view(saved,'task')
        values['arguments'] = json.dumps(values['arguments'])
        values['result'] = json.dumps(result) if result else None
        block = action_block(values)
        if row['operation']=='delete_reminder': block['controls'] = []
        return block

    def interaction(self, row):
        payload = row['payload']
        return {'type':'interaction','interaction_id':row['id'],'kind':row['kind'],'status':row['status'],
            'question':row['question'],'controls':payload.get('controls',[]),'known_intent':payload.get('known_intent'),
            'missing_fields':payload.get('missing_fields',[]),'preview':payload.get('preview',[]),'invalid_items':payload.get('invalid_items',[]),
            'decision':payload.get('resolution_decision')}

    def refresh(self, conn, block, cid):
        if block['type']=='action_result':
            row = conn.execute('''SELECT a.* FROM app.agent_actions a JOIN app.chat_turns t ON t.owner_id=a.owner_id AND t.id=a.turn_id
                WHERE a.owner_id=%s AND a.id=%s AND t.conversation_id=%s''',(self.user.id,block['action_id'],cid)).fetchone()
            if row: return self.block(row)
        if block['type']=='interaction':
            row = conn.execute('SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND id=%s',(self.user.id,cid,block['interaction_id'])).fetchone()
            if row: return self.interaction(row)
        return block

    def blocks(self, conn, turn):
        sources = {turn['id']}
        interactions = conn.execute('SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND (turn_id=%s OR resolved_by=%s) ORDER BY created_at,id',
            (self.user.id,turn['conversation_id'],turn['id'],turn['id'])).fetchall()
        for row in interactions:
            if row['kind']=='confirmation':
                sources.add(row['turn_id'])
                sources.update(record['turn_id'] for record in conn.execute('SELECT turn_id FROM app.agent_actions WHERE owner_id=%s AND id=ANY(%s)',(self.user.id,row['payload'].get('action_ids',[]))))
        blocks = []
        for tid in sources:
            blocks.extend(self.block(row) for row in self.rows(conn,tid) if row['status']!='planned')
        blocks.extend(self.interaction(row) for row in interactions if row['kind']=='confirmation' or row['turn_id']==turn['id'])
        return blocks

    def stage(self, turn, name, arguments):
        if name not in WRITES: return error('feature_unavailable','That operation is not supported in this workspace. No changes were made.')
        try: args = (calendar_tools.WRITES.get(name) or write_tools.MODELS[name]).model_validate_json(arguments)
        except ValidationError as failure:
            result=error('invalid_arguments','Correct the listed fields before restaging; nothing was saved.')
            result['invalid_fields']=[{'path':list(issue['loc']),'reason':issue['msg'],'code':issue['type']} for issue in failure.errors(include_input=False,include_context=False)[:10]]
            return result
        except ValueError: return error('invalid_arguments','Use the documented scheduling and item fields.')
        if name=='request_clarification': return self.clarify(turn,args)
        if name=='resolve_interaction': return self.resolve(turn,args)
        payload = self.calendar.prepare(name,args) if name in CALENDAR_WRITES else args.model_dump(mode='json')
        if name=='update_item':
            try: ItemUpdate.model_validate(write_tools.changes_dict(args.changes))
            except ValueError: return error('invalid_arguments','Use unique, valid item changes.')
        with self.store.transaction() as conn:
            state = self.store.fenced(conn,turn)
            previous = conn.execute('SELECT * FROM app.agent_actions WHERE owner_id=%s AND turn_id=%s AND action_key=%s',(self.user.id,turn['id'],args.action_key)).fetchone()
            if previous and previous['status']=='succeeded': return {'ok':True,'recorded':self.block(previous)}
            if state['plan_locked']: return error('plan_locked','Use recorded results; this plan is already finalized.')
            if previous and previous['attempt']==turn['attempt']:
                if {key:value for key,value in previous['arguments'].items() if name!='update_item' or key!='_target_title'} != payload: return error('action_key_conflict','An action key identifies one immutable proposal.')
                return {'ok':True,'status':'planned','action_id':previous['id']}
            if name=='update_item':
                current = items.get(conn,self.user,args.item_id)
                items.view(current,turn['timezone'])
                if current['revision'] != args.expected_revision: return error('stale_revision','Retrieve current item state before proposing changes.')
            if name in scheduling_actions.OPERATIONS:
                if hasattr(args,'routine_id'):
                    current = scheduling.parent(conn,self.user,'routine',args.routine_id)
                elif hasattr(args,'reminder_id'):
                    current = reminders.get(conn,self.user,args.reminder_id)
                elif getattr(args,'item_id',None): current = items.get(conn,self.user,args.item_id)
                else: current = None
                if current and hasattr(args,'expected_revision') and current['revision']!=args.expected_revision: return error('stale_revision','Retrieve the current record before proposing changes.')
                if name=='create_reminder' and args.item_action_key:
                    if not any(row['action_key']==args.item_action_key and row['operation']=='create_item' for row in self.rows(conn,turn['id'])): return error('invalid_parent','Stage the associated item first.')
            # Semantic duplicate prevention within this attempt.
            canonical = {key:value for key,value in payload.items() if key!='action_key'}
            for row in self.rows(conn,turn['id']):
                if row['attempt']==turn['attempt'] and row['operation']==name and {key:value for key,value in row['arguments'].items() if key!='action_key' and (name!='update_item' or key!='_target_title')}==canonical:
                    return {'ok':True,'status':'planned','action_id':row['id']}
            if name=='update_item': payload['_target_title']=current['title']
            aid = previous['id'] if previous else str(uuid4())
            conn.execute('''INSERT INTO app.agent_actions(id,owner_id,turn_id,action_key,operation,arguments,attempt,status,created_at)
                VALUES(%s,%s,%s,%s,%s,%s,%s,'planned',%s) ON CONFLICT(owner_id,turn_id,action_key) DO UPDATE SET arguments=excluded.arguments,operation=excluded.operation,attempt=excluded.attempt,status='planned',result=NULL''',
                (aid,self.user.id,turn['id'],args.action_key,name,Jsonb(payload),turn['attempt'],now()))
            return {'ok':True,'status':'planned','action_id':aid,'message':'Proposal only. Finish planning; backend will execute or request confirmation.'}

    def preview(self, row, zone='UTC'):
        args = row['arguments']
        from backend.postgres.notification_actions import offer
        return {'action_id':row['id'],'operation':row['operation'],'target_id':args.get('item_id') or args.get('routine_id') or args.get('reminder_id'),
            'title':args.get('_target_title') or args.get('item',{}).get('title') or args.get('routine',{}).get('title') or args.get('event',{}).get('title') or f"Item {args.get('item_id')}",
            'creation_batch':bool(args.get('_creation_batch')), 'arguments':args, 'reminder_offer':offer(row,zone)}

    def finalize(self, turn):
        with self.store.transaction() as conn:
            state = self.store.fenced(conn,turn)
            if state['plan_locked']: return {'actions':self.blocks(conn,turn)}
            rows = [row for row in self.rows(conn,turn['id']) if row['attempt']==turn['attempt'] and row['status']=='planned']
            conn.execute("UPDATE app.agent_actions SET status='cancelled' WHERE owner_id=%s AND turn_id=%s AND attempt<>%s AND status='planned'",(self.user.id,turn['id'],turn['attempt']))
            conn.execute('UPDATE app.chat_turns SET plan_locked=true WHERE owner_id=%s AND id=%s',(self.user.id,turn['id']))
            if not rows: return {'actions':[]}
            try: threshold = max(1,int(os.getenv('AI_CONFIRMATION_THRESHOLD','5')))
            except ValueError: threshold = 5
            affected = {('item',row['arguments'].get('item_id')) if row['operation']=='update_item' else ('new',row['id']) for row in rows}
            text = conn.execute('SELECT text FROM app.chat_messages WHERE owner_id=%s AND id=%s',(self.user.id,turn['user_message_id'])).fetchone()['text']
            risky = approval.preview_requested(text) or len(affected)>=threshold or any(row['arguments']['scope']!='specific' or row['operation'] in CALENDAR_WRITES or row['operation']=='delete_reminder' for row in rows)
            targets = {ident for kind,ident in affected if kind=='item'}
            for trace in conn.execute("SELECT arguments,result FROM app.chat_tool_executions WHERE owner_id=%s AND turn_id=%s AND name='find_items'",(self.user.id,turn['id'])):
                data = trace['result'].get('data',{})
                ids = {record['id'] for record in data.get('records',[])}
                if trace['arguments'].get('query') is None and not data.get('has_more') and len(ids)>1 and ids.issubset(targets): risky = True
            if risky:
                identifier = str(uuid4())
                payload = {'action_ids':[row['id'] for row in rows],'proposal_fingerprints':approval.bindings(rows),'preview':[self.preview(row,turn['timezone']) for row in rows],
                    'controls':[{'id':str(uuid4()),'kind':kind,'label':label} for kind,label in [('confirm','Confirm'),('cancel','Cancel')]],'known_intent':'Execute the fixed validated item preview.',
                    'invalid_items':next((row['arguments']['_batch_invalid'] for row in rows if row['arguments'].get('_batch_invalid')),[])}
                conn.execute("INSERT INTO app.agent_interactions(id,owner_id,conversation_id,turn_id,kind,status,question,payload,created_at,expires_at) VALUES(%s,%s,%s,%s,'confirmation','pending',%s,%s,%s,%s)",
                    (identifier,self.user.id,turn['conversation_id'],turn['id'],f'Confirm these {len(rows)} actions?',Jsonb(payload),now(),now()+timedelta(minutes=15)))
                conn.execute("UPDATE app.agent_actions SET status='pending_confirmation' WHERE owner_id=%s AND turn_id=%s AND attempt=%s AND status='planned'",(self.user.id,turn['id'],turn['attempt']))
            else:
                self.execute(conn,turn,rows)
            return {'actions':self.blocks(conn,turn)}

    def execute(self, conn, turn, rows):
        try:
            with conn.transaction():
                updated = {}
                created = {}
                for row in rows:
                    if row['status']=='succeeded': continue
                    args = dict(row['arguments']); before = None
                    if row['operation'] in CALENDAR_WRITES:
                        conn.execute("UPDATE app.agent_actions SET status='ready' WHERE owner_id=%s AND id=%s",(self.user.id,row['id']))
                        continue
                    if row['operation'] in scheduling_actions.OPERATIONS:
                        if row['operation']=='create_reminder' and args.get('item_action_key'):
                            if args['item_action_key'] not in created: raise RecordConflict('The parent must be created before its reminder.')
                            args['item_id']=created[args['item_action_key']]
                        result = scheduling_actions.execute(conn,self.user,row['operation'],args,row['id'])
                        from backend.postgres.notification_actions import attach
                        attach(conn,self.user,row,args,result)
                        conn.execute("UPDATE app.agent_actions SET status='succeeded',result=%s WHERE owner_id=%s AND id=%s",(Jsonb(result),self.user.id,row['id']))
                        continue
                    recurrence_before = None
                    if row['operation']=='update_item':
                        snapshot = scheduling.state(conn,self.user,'task',args['item_id'],True) if items.get(conn,self.user,args['item_id'])['type']=='task' else None
                        if snapshot and snapshot['rules']: recurrence_before = snapshot
                    if row['operation']=='create_item':
                        item_args = dict(args['item']); item_args.pop('priority',None); item_args.pop('notification',None)
                        item = write_tools.AgentItemCreate.model_validate(item_args)
                        capture = conn.execute('SELECT source_capture_id FROM app.chat_turns WHERE owner_id=%s AND id=%s',(self.user.id,turn['id'])).fetchone()['source_capture_id']
                        if capture is None:
                            text = conn.execute('SELECT text FROM app.chat_messages WHERE owner_id=%s AND id=%s',(self.user.id,turn['user_message_id'])).fetchone()['text']
                            capture = conn.execute('INSERT INTO app.captures(owner_id,text,created_at) VALUES(%s,%s,%s) RETURNING id',(self.user.id,text,now())).fetchone()['id']
                            conn.execute('UPDATE app.chat_turns SET source_capture_id=%s WHERE owner_id=%s AND id=%s',(capture,self.user.id,turn['id']))
                        after = items.insert(conn,self.user,item,capture)
                        conn.execute('UPDATE app.items SET section_origin=%s,section_mode=%s WHERE owner_id=%s AND id=%s',
                            (args['section_origin'],'manual' if args['section_origin']=='explicit' else 'automatic',self.user.id,after['id']))
                    else:
                        before = items.wire(items.get(conn,self.user,args['item_id'],True)); before.pop('unsupported_recurrence',None)
                        changes = {entry['field']:entry['value'] for entry in args['changes']}
                        if args['section_origin']!='explicit':
                            changes.pop('section_mode',None)
                            if before['section_mode']=='manual' or (args.get('classification_reason')!='urgency' and not any(field.startswith('due_') for field in changes)):
                                changes.pop('section',None)
                        expected = args['expected_revision']
                        if args['item_id'] in updated and updated[args['item_id']][0]==expected:
                            expected = updated[args['item_id']][1]
                        items.update_in_transaction(conn,self.user,args['item_id'],ItemUpdate(expected_revision=expected,**changes),turn['timezone'])
                        after = items.get(conn,self.user,args['item_id'])
                        if 'section' in changes and args['section_origin']!='explicit':
                            conn.execute("UPDATE app.items SET section_mode='automatic',section_origin=%s WHERE owner_id=%s AND id=%s",(args['section_origin'],self.user.id,after['id']))
                    after = items.wire(items.get(conn,self.user,after['id'])); after.pop('unsupported_recurrence',None)
                    if before:
                        updated[after['id']] = (updated.get(after['id'],(before['revision'],None))[0],after['revision'])
                    result = {'before':before,'after':after,'resource_id':after['id'],'summary':row['operation'].replace('_',' ').capitalize()+': '+after['title']}
                    if row['operation']=='create_item': created[args['action_key']] = after['id']
                    if after['type']=='task':
                        saved = scheduling.state(conn,self.user,'task',after['id'])
                        if saved['rules'] or recurrence_before:
                            result.update(recurrence_before=recurrence_before,recurrence_after=saved,recurrence_kind='task')
                    from backend.postgres.notification_actions import attach
                    attach(conn,self.user,row,args,result)
                    conn.execute("UPDATE app.agent_actions SET status='succeeded',result=%s WHERE owner_id=%s AND id=%s",(Jsonb(result),self.user.id,row['id']))
        except (HTTPException,ValueError,ValidationError) as failure:
            for row in rows:
                result = {'before':None,'after':None,'resource_id':row['arguments'].get('item_id'),'summary':'Item plan not applied',
                    'error':{'code':'stale_revision' if isinstance(failure,RecordConflict) else 'validation_failed','message':'The fixed plan is stale or invalid. No changes from this plan were saved; request a fresh preview.'}}
                conn.execute("UPDATE app.agent_actions SET status='failed',result=%s WHERE owner_id=%s AND id=%s",(Jsonb(result),self.user.id,row['id']))

    def clarify(self, turn, args):
        with self.store.transaction() as conn:
            self.store.fenced(conn,turn)
            existing = conn.execute("SELECT * FROM app.agent_interactions WHERE owner_id=%s AND turn_id=%s AND kind='clarification' AND status='pending'",(self.user.id,turn['id'])).fetchone()
            if existing: return {'ok':True,'interaction':self.interaction(existing)}
            revisions = {str(ident):items.get(conn,self.user,ident)['revision'] for ident in args.candidate_item_ids}
            conn.execute("UPDATE app.agent_actions SET status='cancelled' WHERE owner_id=%s AND turn_id=%s AND status='planned'",(self.user.id,turn['id']))
            conn.execute('UPDATE app.chat_turns SET plan_locked=true WHERE owner_id=%s AND id=%s',(self.user.id,turn['id']))
            payload = args.model_dump(mode='json'); payload['candidate_revisions'] = revisions
            payload['routine_revisions'] = {str(ident):scheduling.parent(conn,self.user,'routine',ident)['revision'] for ident in args.candidate_routine_ids}
            payload['reminder_revisions'] = {str(ident):reminders.get(conn,self.user,ident)['revision'] for ident in args.candidate_reminder_ids}
            payload['controls'] = [{'id':str(uuid4()),'kind':'answer','label':label} for label in args.suggestions]
            row = conn.execute("INSERT INTO app.agent_interactions(id,owner_id,conversation_id,turn_id,kind,status,question,payload,created_at) VALUES(%s,%s,%s,%s,'clarification','pending',%s,%s,%s) RETURNING *",(str(uuid4()),self.user.id,turn['conversation_id'],turn['id'],args.question,Jsonb(payload),now())).fetchone()
            return {'ok':True,'interaction':self.interaction(row)}

    def consume(self, turn):
        with self.store.transaction() as conn:
            self.store.fenced(conn,turn)
            selection = turn['selection_json']
            text = conn.execute('SELECT text FROM app.chat_messages WHERE owner_id=%s AND id=%s',(self.user.id,turn['user_message_id'])).fetchone()['text']
            if selection:
                row = conn.execute('SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND id=%s',(self.user.id,turn['conversation_id'],selection['interaction_id'])).fetchone()
                control = next(control for control in row['payload']['controls'] if control['id']==selection['control_id'])
                decision = control['kind']
            else:
                pending = conn.execute("SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND status='pending' AND turn_id<>%s ORDER BY created_at",(self.user.id,turn['conversation_id'],turn['id'])).fetchall()
                if len(pending)!=1: return None
                row = pending[0]
                decision = 'answer' if row['kind']=='clarification' else 'confirm' if text.casefold().strip().strip('.!') in {'yes','confirm','yes please','go ahead','do it'} else 'cancel' if text.casefold().strip().strip('.!') in {'no','cancel','no thanks','never mind'} else None
                if decision is None: return None
        return self.resolve(turn,write_tools.Resolve(interaction_id=row['id'],decision=decision,selected_item_id=None,selected_reminder_id=None))

    def resolve(self, turn, args):
        with self.store.transaction() as conn:
            self.store.fenced(conn,turn)
            row = conn.execute('SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND id=%s FOR UPDATE',(self.user.id,turn['conversation_id'],args.interaction_id)).fetchone()
            if row is None: raise HTTPException(404,'Interaction not found')
            if row['status'] in ('expired','cancelled'): return error('interaction_'+row['status'],'Use a fresh preview; this interaction is no longer pending.')
            if row['status']=='resolved':
                # Re-reading an answered clarification is harmless. Confirmation
                # replay still seals this turn against reproposing committed writes.
                if row['kind']=='confirmation':
                    conn.execute('UPDATE app.chat_turns SET plan_locked=true WHERE owner_id=%s AND id=%s',(self.user.id,turn['id']))
                return {'ok':True,'message':'Already resolved. No operations repeated.','actions':[self.block(record) for record in self.rows(conn,row['turn_id']) if record['status']!='planned']}
            if row['expires_at'] and row['expires_at']<=now():
                conn.execute("UPDATE app.agent_interactions SET status='expired' WHERE owner_id=%s AND id=%s",(self.user.id,row['id']))
                for aid in row['payload'].get('action_ids',[]): conn.execute("UPDATE app.agent_actions SET status='cancelled' WHERE owner_id=%s AND id=%s AND status='pending_confirmation'",(self.user.id,aid))
                return error('interaction_expired','This preview expired. Request a fresh preview.')
            if row['turn_id']==turn['id']: return error('answer_required','The original request cannot answer itself.')
            selection = turn['selection_json']; payload = row['payload']
            text = conn.execute('SELECT text FROM app.chat_messages WHERE owner_id=%s AND id=%s',(self.user.id,turn['user_message_id'])).fetchone()['text']
            trusted = next((control for control in payload['controls'] if selection and selection['interaction_id']==row['id'] and selection['control_id']==control['id']),None)
            if row['kind']=='confirmation':
                normalized = text.casefold().strip().strip('.!')
                pending = conn.execute("SELECT count(*) AS n FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND kind='confirmation' AND status='pending'",(self.user.id,turn['conversation_id'])).fetchone()['n']
                consent = trusted and trusted['kind']==args.decision or pending==1 and normalized in ({'yes','confirm','yes please','go ahead','do it'} if args.decision=='confirm' else {'no','cancel','no thanks','never mind'})
                if payload.get('calendar_conflict') and args.decision=='answer': consent=True
                if args.decision not in ('confirm','cancel','answer') or args.decision=='answer' and not payload.get('calendar_conflict') or not consent: return error('confirmation_required','Confirm or cancel the fixed preview explicitly.')
                source = self.store.turn(conn,turn['conversation_id'],row['turn_id'])
                rows = conn.execute('SELECT a.* FROM app.agent_actions a JOIN app.chat_turns t ON t.owner_id=a.owner_id AND t.id=a.turn_id WHERE a.owner_id=%s AND t.conversation_id=%s AND a.id=ANY(%s) ORDER BY a.sequence',(self.user.id,turn['conversation_id'],payload['action_ids'])).fetchall()
                if args.decision=='confirm' and any(record['operation'] in CALENDAR_WRITES for record in rows) and not (trusted and trusted['kind']=='confirm'):
                    return error('confirmation_required','Use the approval button on this Calendar preview. No Calendar changes were made.')
                if args.decision=='confirm' and payload.get('proposal_fingerprints') and not approval.matches(rows,payload['proposal_fingerprints']):
                    return error('stale_proposal','This proposal changed. Request a fresh approval; nothing was executed.')
                if args.decision=='confirm' and any(record['operation'] in CALENDAR_WRITES for record in rows) and not payload.get('proposal_fingerprints'):
                    return error('stale_proposal','This older Calendar preview needs fresh approval. Request a new proposal.')
                if args.decision=='confirm' and selection:
                    from backend.postgres.creation_batches import apply_choices
                    from backend.postgres.notification_actions import choices
                    failure=apply_choices(conn,self,rows,selection['creation_choices'],apply=False) if selection.get('creation_choices') else None
                    if failure:return failure
                    try:
                        if selection.get('reminder_choices'):choices(conn,self.user,rows,selection['reminder_choices'],turn['timezone'],apply=False)
                    except ValueError:return error('invalid_choices','Use reminder choices from this fixed preview.')
                if args.decision=='confirm' and selection and selection.get('creation_choices'):
                    from backend.postgres.creation_batches import apply_choices
                    failure = apply_choices(conn,self,rows,selection['creation_choices'])
                    if failure: return failure
                    rows = [record for record in rows if record['status']!='cancelled']
                if args.decision=='confirm' and selection and selection.get('reminder_choices'):
                    from backend.postgres.notification_actions import choices
                    try: choices(conn,self.user,rows,selection['reminder_choices'],turn['timezone'])
                    except ValueError: return error('invalid_choices','Use reminder choices from this fixed preview.')
                if payload.get('calendar_conflict') and args.decision=='confirm':
                    for record in rows:
                        record['arguments']={**record['arguments'],'_approved_conflicts':payload['conflict_signatures']}
                        conn.execute('UPDATE app.agent_actions SET arguments=%s WHERE owner_id=%s AND id=%s',(Jsonb(record['arguments']),self.user.id,record['id']))
                if args.decision=='confirm':
                    payload['approved_fingerprints']=approval.bindings(rows)
                    payload['preview']=[self.preview(record,turn['timezone']) for record in rows]
                    self.execute(conn,source,rows)
                else:
                    for record in rows: conn.execute("UPDATE app.agent_actions SET status='cancelled' WHERE owner_id=%s AND id=%s AND status='pending_confirmation'",(self.user.id,record['id']))
                if args.decision!='answer': conn.execute('UPDATE app.chat_turns SET plan_locked=true WHERE owner_id=%s AND id=%s',(self.user.id,turn['id']))
                else: payload['answer']=text
            else:
                for kind,ident in [('routine',args.selected_routine_id),('reminder',args.selected_reminder_id)]:
                    if ident is not None:
                        current = scheduling.parent(conn,self.user,'routine',ident) if kind=='routine' else reminders.get(conn,self.user,ident)
                        if payload.get(kind+'_revisions',{}).get(str(ident))!=current['revision']: return error('stale_revision','The selected candidate changed. Retrieve it again.')
                if args.selected_item_id is not None:
                    current = items.get(conn,self.user,args.selected_item_id)
                    if payload['candidate_revisions'].get(str(args.selected_item_id))!=current['revision']: return error('stale_revision','The selected candidate changed. Retrieve it again.')
                payload['answer'] = text
            payload['resolution_decision']=args.decision
            conn.execute('UPDATE app.agent_interactions SET status=%s,resolved_by=%s,payload=%s WHERE owner_id=%s AND id=%s',('cancelled' if args.decision=='cancel' else 'resolved',turn['id'],Jsonb(payload),self.user.id,row['id']))
            return {'ok':True,'kind':row['kind'],'decision':args.decision,'interaction_id':row['id'],'actions':self.blocks(conn,turn)}

    def undo(self, cid, request_id, action_id=None, turn_id=None):
        if action_id:
            with self.store.transaction() as conn:
                saved=conn.execute('SELECT a.operation FROM app.agent_actions a JOIN app.chat_turns t ON t.owner_id=a.owner_id AND t.id=a.turn_id WHERE a.owner_id=%s AND t.conversation_id=%s AND a.id=%s',(self.user.id,str(cid),str(action_id))).fetchone()
            if saved and saved['operation'] in CALENDAR_WRITES: return self.calendar.undo(cid,request_id,action_id)
        with self.store.transaction() as conn:
            self.store.conversation(conn,cid,True)
            self.store.expire(conn,cid)
            if conn.execute("SELECT 1 FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND status='processing'",(self.user.id,str(cid))).fetchone(): conflict('conversation_busy','Wait for the current reply before Undo.')
            target = 'action:'+str(action_id) if action_id else 'turn:'+str(turn_id)
            prior = conn.execute('SELECT * FROM app.agent_undo_requests WHERE owner_id=%s AND conversation_id=%s AND request_id=%s',(self.user.id,str(cid),str(request_id))).fetchone()
            if prior:
                if prior['target']!=target: conflict('request_mismatch','This Undo ID belongs to a different target.')
                return prior['result']
            rows = conn.execute('''SELECT a.* FROM app.agent_actions a JOIN app.chat_turns t ON t.id=a.turn_id AND t.owner_id=a.owner_id
                WHERE a.owner_id=%s AND t.conversation_id=%s AND '''+('a.id=%s' if action_id else 'a.turn_id=%s')+' ORDER BY a.sequence DESC FOR UPDATE OF a',(self.user.id,str(cid),str(action_id or turn_id))).fetchall()
            if not rows: raise HTTPException(404,'Action or action turn not found')
            changed, undone = {}, []
            for row in rows:
                if row['operation'] in CALENDAR_WRITES: continue
                if row['undo_at'] or row['status']!='succeeded': continue
                result = row['result']; after = result['after']; ident = result['resource_id']
                from backend.postgres.notification_actions import check_undo,cancel
                check_undo(conn,self.user,row)
                cancel(conn,self.user,row['id'])
                if 'recurrence_after' in result or result.get('reminder_state'):
                    scheduling_actions.reverse(conn,self.user,result)
                    conn.execute('UPDATE app.agent_actions SET undo_at=%s WHERE owner_id=%s AND id=%s',(now(),self.user.id,row['id']))
                    undone.append(row['id'])
                    continue
                current = items.get(conn,self.user,ident,True)
                expected = changed.get(ident)
                if current['revision']!=after['revision'] and (not expected or expected!=(current['revision'],after['revision'])):
                    conflict('undo_conflict','The item changed after this action. Undo will not overwrite newer work.')
                before = result['before']
                if before is None:
                    if conn.execute('SELECT 1 FROM app.reminders WHERE owner_id=%s AND item_id=%s UNION ALL SELECT 1 FROM app.recurrence_rules WHERE owner_id=%s AND item_id=%s UNION ALL SELECT 1 FROM app.notification_rules WHERE owner_id=%s AND source_kind=\'item\' AND source_id=%s AND enabled LIMIT 1',(self.user.id,ident,self.user.id,ident,self.user.id,str(ident))).fetchone():
                        conflict('undo_dependencies','The item has dependent records. Undo is blocked until those dependencies can be handled safely.')
                    conn.execute('DELETE FROM app.items WHERE owner_id=%s AND id=%s AND revision=%s',(self.user.id,ident,current['revision']))
                else:
                    fields = {key:value for key,value in before.items() if key not in ('id','owner_id','unsupported_recurrence')}
                    fields['revision'] = uuid4().hex; fields['updated_at'] = now().isoformat()
                    query = sql.SQL('UPDATE app.items SET {} WHERE owner_id=%s AND id=%s').format(sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(key)) for key in fields))
                    conn.execute(query,(*fields.values(),self.user.id,ident))
                    changed[ident] = (fields['revision'],before['revision'])
                conn.execute('UPDATE app.agent_actions SET undo_at=%s WHERE owner_id=%s AND id=%s',(now(),self.user.id,row['id']))
                undone.append(row['id'])
            result = {'action_ids':undone,'calendar_changed':False}
            conn.execute('INSERT INTO app.agent_undo_requests(owner_id,conversation_id,request_id,target,result,created_at) VALUES(%s,%s,%s,%s,%s,%s)',(self.user.id,str(cid),str(request_id),target,Jsonb(result),now()))
            return result
