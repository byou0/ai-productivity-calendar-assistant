"""Owner-scoped chat claims, history and lease fencing. No provider calls in transactions."""
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
import json
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from backend.postgres.database import owned_transaction
from backend.repositories.conversations import LEASE_SECONDS, error_envelope


def now():
    return datetime.now(timezone.utc)


def plain(value):
    if isinstance(value, datetime): return value.isoformat()
    if isinstance(value, UUID): return str(value)
    if isinstance(value, dict): return {key: plain(item) for key, item in value.items() if key != 'owner_id'}
    if isinstance(value, list): return [plain(item) for item in value]
    return value


def conflict(code, message):
    raise HTTPException(409, {'code':code, 'message':message})


class Conversations:
    def __init__(self, pool, user):
        self.pool, self.user = pool, user
        self.blocks = lambda conn, turn: []
        self.refresh_block = lambda conn, block, cid: block

    def transaction(self):
        return owned_transaction(self.pool, self.user)

    def conversation(self, conn, cid, lock=False, allow_processing=False, allow_archive=False):
        row = conn.execute('SELECT * FROM app.conversations WHERE owner_id=%s AND id=%s' + (' FOR UPDATE' if lock else ''), (self.user.id, str(cid))).fetchone()
        if row is None: raise HTTPException(404, 'Conversation not found')
        if row.get('archived_import_id') and not allow_archive:
            conflict('conversation_archived', 'Imported conversation history is read-only. Start a new conversation to continue.')
        from backend.services.conversation_lifecycle import ended, MESSAGE
        if ended(row, now()):
            processing = conn.execute("SELECT 1 FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND status='processing' AND lease_expires_at>=%s", (self.user.id,str(cid),now())).fetchone()
            if not (allow_processing and processing and not row['retired_at']):
                conflict('conversation_expired', MESSAGE)
        return row

    def turn(self, conn, cid, tid, lock=False):
        row = conn.execute('SELECT * FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND id=%s' + (' FOR UPDATE' if lock else ''), (self.user.id,str(cid),str(tid))).fetchone()
        if row is None: raise HTTPException(404, 'Turn not found')
        return row

    def fenced(self, conn, turn):
        self.conversation(conn, turn['conversation_id'], True, allow_processing=True)
        current = self.turn(conn, turn['conversation_id'], turn['id'], True)
        if current['status'] != 'processing' or current['attempt'] != turn['attempt'] or current['lease_expires_at'] <= now():
            conflict('stale_turn', 'This processing claim is no longer current. Reload the saved conversation.')
        return current

    def create(self, cid, temporary=False):
        with self.transaction() as conn:
            stamp = now()
            conn.execute('INSERT INTO app.conversations(id,owner_id,title,created_at,updated_at,is_temporary,last_user_activity_at,temporary_managed) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING', (str(cid),self.user.id,'New conversation',stamp,stamp,temporary,stamp,temporary))
            return plain(self.conversation(conn,cid))

    def listing(self):
        with self.transaction() as conn:
            return plain(conn.execute('SELECT * FROM app.conversations WHERE owner_id=%s AND NOT is_temporary ORDER BY updated_at DESC,id DESC', (self.user.id,)).fetchall())

    def promote(self, cid):
        with self.transaction() as conn:
            self.conversation(conn,cid,True)
            return plain(conn.execute('UPDATE app.conversations SET is_temporary=false WHERE owner_id=%s AND id=%s RETURNING *', (self.user.id,str(cid))).fetchone())

    def expire(self, conn, cid):
        for row in conn.execute("SELECT * FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND status='processing' AND lease_expires_at<%s FOR UPDATE", (self.user.id,str(cid),now())).fetchall():
            envelope = error_envelope(row,'interrupted','The reply was interrupted. Retry this saved reply; recorded successes will not repeat.')
            envelope['blocks'].extend(self.blocks(conn,row))
            conn.execute("UPDATE app.chat_turns SET status='failed',lease_expires_at=NULL WHERE owner_id=%s AND id=%s",(self.user.id,row['id']))
            conn.execute('UPDATE app.chat_messages SET envelope=%s WHERE owner_id=%s AND id=%s',(Jsonb(envelope),self.user.id,row['assistant_message_id']))
        for row in conn.execute("SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND status='pending' AND expires_at<%s FOR UPDATE",(self.user.id,str(cid),now())).fetchall():
            conn.execute("UPDATE app.agent_interactions SET status='expired' WHERE owner_id=%s AND id=%s",(self.user.id,row['id']))
            for aid in row['payload'].get('action_ids',[]):
                conn.execute("UPDATE app.agent_actions SET status='cancelled' WHERE owner_id=%s AND id=%s AND status='pending_confirmation'",(self.user.id,aid))

    def messages(self, conn, cid, tid=None, archived=False):
        rows = conn.execute('''SELECT m.id,m.turn_id,m.role,m.text,m.envelope,m.created_at,t.status,t.attempt,t.client_message_id
            FROM app.chat_messages m JOIN app.chat_turns t ON t.id=m.turn_id AND t.owner_id=m.owner_id
            WHERE m.owner_id=%s AND m.conversation_id=%s AND t.superseded_by IS NULL''' + (' AND m.turn_id=%s' if tid else '') + ' ORDER BY m.sequence',
            (self.user.id,str(cid),str(tid)) if tid else (self.user.id,str(cid))).fetchall()
        for row in rows:
            if row['envelope'] and not archived:
                row['envelope']['blocks'] = [self.refresh_block(conn, block, str(cid)) for block in row['envelope']['blocks']]
        return plain(rows)

    def detail(self, cid):
        with self.transaction() as conn:
            row = self.conversation(conn,cid,True,allow_processing=True,allow_archive=True)
            archived = bool(row.get('archived_import_id'))
            if not archived: self.expire(conn,cid)
            return {**plain(row),'messages':self.messages(conn,cid,archived=archived)}

    def response(self, conn, turn):
        messages = self.messages(conn,turn['conversation_id'],turn['id'])
        return {'status':turn['status'],'user_message':messages[0],'assistant_message':messages[1]}

    def get_turn(self, cid, tid):
        with self.transaction() as conn:
            self.conversation(conn,cid,True)
            self.expire(conn,cid)
            return self.response(conn,self.turn(conn,cid,tid))

    def claim(self, cid, submission):
        data = submission.model_dump(mode='json')
        selection = {key:data[key] for key in ('interaction_id','control_id','reminder_choices','creation_choices')} if submission.interaction_id else None
        with self.transaction() as conn:
            self.conversation(conn,cid,True)
            self.expire(conn,cid)
            prior = conn.execute('SELECT * FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND client_message_id=%s',(self.user.id,str(cid),str(submission.client_message_id))).fetchone()
            if prior:
                text = conn.execute('SELECT text FROM app.chat_messages WHERE owner_id=%s AND id=%s',(self.user.id,prior['user_message_id'])).fetchone()['text']
                if (text,prior['timezone'],prior['source'],prior['selection_json']) != (submission.text,submission.timezone,submission.source,selection):
                    conflict('submission_mismatch','This submission ID already identifies different content.')
                return prior,False
            latest = conn.execute('SELECT * FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND superseded_by IS NULL ORDER BY created_at DESC,id DESC LIMIT 1',(self.user.id,str(cid))).fetchone()
            if latest and latest['status'] != 'succeeded':
                conflict('conversation_unresolved','Wait for or retry the previous reply before submitting another message.')
            if selection:
                interaction = conn.execute('SELECT * FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s AND id=%s',(self.user.id,str(cid),selection['interaction_id'])).fetchone()
                if interaction is None: raise HTTPException(404,'Interaction not found')
                if not any(control['id']==selection['control_id'] for control in interaction['payload'].get('controls',[])):
                    conflict('invalid_control','Restore the current interaction before answering.')
            tid,uid,aid = (str(uuid4()) for _ in range(3))
            stamp = now()
            turn = conn.execute('''INSERT INTO app.chat_turns(id,owner_id,conversation_id,client_message_id,user_message_id,assistant_message_id,timezone,source,status,lease_expires_at,created_at,selection_json)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'processing',%s,%s,%s) RETURNING *''',
                (tid,self.user.id,str(cid),str(submission.client_message_id),uid,aid,submission.timezone,submission.source,stamp+timedelta(seconds=LEASE_SECONDS),stamp,Jsonb(selection) if selection else None)).fetchone()
            for mid,role,text in ((uid,'user',submission.text),(aid,'assistant','')):
                conn.execute('INSERT INTO app.chat_messages(id,owner_id,conversation_id,turn_id,role,text,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s)',(mid,self.user.id,str(cid),tid,role,text,stamp))
            conn.execute('UPDATE app.conversations SET updated_at=%s,last_user_activity_at=%s,title=CASE WHEN %s THEN %s ELSE title END WHERE owner_id=%s AND id=%s',(stamp,stamp,latest is None,' '.join(submission.text.split())[:80],self.user.id,str(cid)))
            return turn,True

    def retry(self, cid, tid, key):
        with self.transaction() as conn:
            self.conversation(conn,cid,True)
            self.expire(conn,cid)
            turn = self.turn(conn,cid,tid,True)
            if conn.execute('SELECT 1 FROM app.chat_retry_requests WHERE owner_id=%s AND turn_id=%s AND request_id=%s',(self.user.id,str(tid),str(key))).fetchone(): return turn,False
            if turn['status'] in ('processing','succeeded'):
                conn.execute('INSERT INTO app.chat_retry_requests(owner_id,turn_id,request_id) VALUES(%s,%s,%s)',(self.user.id,str(tid),str(key)))
                return turn,False
            envelope = conn.execute('SELECT envelope FROM app.chat_messages WHERE owner_id=%s AND id=%s',(self.user.id,turn['assistant_message_id'])).fetchone()['envelope']
            if not any(block.get('retryable') for block in envelope['blocks'] if block['type']=='error'):
                conflict('not_retryable','This reply needs a corrected new request, not a retry.')
            latest = conn.execute('SELECT id FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s ORDER BY created_at DESC,id DESC LIMIT 1',(self.user.id,str(cid))).fetchone()
            if latest['id'] != str(tid): conflict('stale_retry','Only the latest failed reply can be retried.')
            conn.execute('INSERT INTO app.chat_retry_requests(owner_id,turn_id,request_id) VALUES(%s,%s,%s)',(self.user.id,str(tid),str(key)))
            turn = conn.execute("UPDATE app.chat_turns SET status='processing',attempt=attempt+1,lease_expires_at=%s WHERE owner_id=%s AND id=%s RETURNING *",(now()+timedelta(seconds=LEASE_SECONDS),self.user.id,str(tid))).fetchone()
            conn.execute('UPDATE app.chat_messages SET text=%s,envelope=NULL WHERE owner_id=%s AND id=%s',('',self.user.id,turn['assistant_message_id']))
            return turn,True

    def finish(self, turn, envelope, text=''):
        with self.transaction() as conn:
            self.fenced(conn,turn)
            state = 'failed' if any(block['type']=='error' for block in envelope['blocks']) else 'succeeded'
            conn.execute('UPDATE app.chat_turns SET status=%s,lease_expires_at=NULL WHERE owner_id=%s AND id=%s AND attempt=%s',(state,self.user.id,turn['id'],turn['attempt']))
            conn.execute('UPDATE app.chat_messages SET text=%s,envelope=%s WHERE owner_id=%s AND id=%s',(text,Jsonb(envelope),self.user.id,turn['assistant_message_id']))
            conn.execute('UPDATE app.conversations SET updated_at=%s WHERE owner_id=%s AND id=%s',(now(),self.user.id,turn['conversation_id']))

    def history(self, turn):
        with self.transaction() as conn:
            self.conversation(conn,turn['conversation_id'],allow_processing=True)
            rows = conn.execute('''SELECT m.* FROM app.chat_messages m JOIN app.chat_turns t ON t.id=m.turn_id AND t.owner_id=m.owner_id
                WHERE m.owner_id=%s AND m.conversation_id=%s AND (t.status='succeeded' OR t.id=%s) AND m.id<>%s ORDER BY m.sequence DESC''',
                (self.user.id,turn['conversation_id'],turn['id'],turn['assistant_message_id'])).fetchall()
            history = [{'role':row['role'],'content':row['text']} for row in reversed(rows) if row['text']]
            traces = conn.execute('''SELECT e.* FROM app.chat_tool_executions e JOIN app.chat_turns t ON t.id=e.turn_id AND t.owner_id=e.owner_id
                WHERE e.owner_id=%s AND t.conversation_id=%s ORDER BY e.sequence DESC LIMIT 12''',(self.user.id,turn['conversation_id'])).fetchall()
            state = conn.execute("SELECT id,kind,status,question,payload,resolved_by FROM app.agent_interactions WHERE owner_id=%s AND conversation_id=%s ORDER BY created_at DESC LIMIT 10",(self.user.id,turn['conversation_id'])).fetchall()
            actions = conn.execute('''SELECT a.id,a.operation,a.status,a.result,a.undo_at FROM app.agent_actions a JOIN app.chat_turns t ON t.owner_id=a.owner_id AND t.id=a.turn_id
                WHERE a.owner_id=%s AND t.conversation_id=%s AND a.status<>'planned' ORDER BY a.sequence''',(self.user.id,turn['conversation_id'])).fetchall()
            history.append({'role':'developer','content':'Trusted saved state. Interactions resolved_by the current turn were already consumed by the backend; do not resolve them again. Only the last 12 tool snapshots are included; retrieve current state for older references. Persisted action results below are authoritative. '+json.dumps(plain({'current_turn_id':turn['id'],'pending':[row for row in state if row['status']=='pending'],'interaction_history':[row for row in state if row['status']!='pending'],'recent_tools':traces,'actions':actions}),default=str)})
            return history

    def delete(self, cid):
        with self.transaction() as conn:
            self.conversation(conn,cid,True,allow_archive=True)
            self.expire(conn,cid)
            if conn.execute("SELECT 1 FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND status='processing'",(self.user.id,str(cid))).fetchone():
                conflict('conversation_busy','Wait for processing before deleting this conversation.')
            conn.execute('DELETE FROM app.conversations WHERE owner_id=%s AND id=%s',(self.user.id,str(cid)))

    def retire(self, cid):
        with self.transaction() as conn:
            row = conn.execute('SELECT * FROM app.conversations WHERE owner_id=%s AND id=%s FOR UPDATE',(self.user.id,str(cid))).fetchone()
            if row is None: raise HTTPException(404,'Conversation not found')
            if not row['is_temporary']: return
            if conn.execute("SELECT 1 FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s AND status='processing' AND lease_expires_at>=%s", (self.user.id,str(cid),now())).fetchone():
                conflict('conversation_busy','Wait for the current reply before starting a new capture.')
            conn.execute('UPDATE app.conversations SET retired_at=coalesce(retired_at,%s) WHERE owner_id=%s AND id=%s',(now(),self.user.id,str(cid)))
            conn.execute("UPDATE app.agent_interactions SET status='cancelled' WHERE owner_id=%s AND conversation_id=%s AND status='pending'",(self.user.id,str(cid)))
            conn.execute("UPDATE app.agent_actions SET status='cancelled' WHERE owner_id=%s AND status IN ('planned','pending_confirmation','ready') AND turn_id IN (SELECT id FROM app.chat_turns WHERE owner_id=%s AND conversation_id=%s)",(self.user.id,self.user.id,str(cid)))
