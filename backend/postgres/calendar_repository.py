"""Verified-owner Calendar credentials, one-time OAuth state and operation leases."""
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from backend.postgres.database import owned_transaction
from backend.services.calendar_errors import CalendarFailure


class CalendarRepository:
    def __init__(self,pool,user): self.pool,self.user,self.account_id=pool,user,str(user.id)
    def check(self,account_id):
        if account_id!=self.account_id: raise CalendarFailure(403,'calendar_owner_mismatch','This Calendar account is not available to the authenticated user.')
    def transaction(self): return owned_transaction(self.pool,self.user)
    def ensure(self,conn):
        conn.execute('INSERT INTO app.calendar_accounts(id,owner_id,generation) VALUES(%s,%s,%s) ON CONFLICT(owner_id) DO NOTHING',(self.account_id,self.user.id,uuid4().hex))
    def account(self,account_id):
        self.check(account_id)
        with self.transaction() as conn:
            self.ensure(conn)
            return conn.execute('SELECT * FROM app.calendar_accounts WHERE owner_id=%s AND id=%s',(self.user.id,account_id)).fetchone()
    def save_credentials(self,account_id,generation,encrypted):
        self.check(account_id)
        with self.transaction() as conn:
            return conn.execute('UPDATE app.calendar_accounts SET credentials=%s,needs_authorization=false WHERE owner_id=%s AND id=%s AND generation=%s',(encrypted,self.user.id,account_id,generation)).rowcount==1
    def invalidate(self,account_id,generation):
        self.check(account_id)
        with self.transaction() as conn:
            conn.execute('UPDATE app.calendar_accounts SET credentials=NULL,needs_authorization=true,generation=%s WHERE owner_id=%s AND id=%s AND generation=%s',(uuid4().hex,self.user.id,account_id,generation))
    def disconnect(self,account_id):
        self.check(account_id)
        with self.transaction() as conn:
            self.ensure(conn)
            conn.execute('SELECT id FROM app.calendar_accounts WHERE owner_id=%s AND id=%s FOR UPDATE',(self.user.id,account_id))
            conn.execute('DELETE FROM app.calendar_oauth_states WHERE owner_id=%s AND account_id=%s',(self.user.id,account_id))
            conn.execute('UPDATE app.calendar_accounts SET credentials=NULL,needs_authorization=false,preferred_calendar_id=NULL,generation=%s WHERE owner_id=%s AND id=%s',(uuid4().hex,self.user.id,account_id))
    def preference(self,account_id,calendar_id):
        self.check(account_id)
        with self.transaction() as conn:
            conn.execute('UPDATE app.calendar_accounts SET preferred_calendar_id=%s WHERE owner_id=%s AND id=%s',(calendar_id,self.user.id,account_id))
    def start_oauth(self,account_id,state_hash,browser_hash,verifier):
        self.check(account_id)
        with self.transaction() as conn:
            self.ensure(conn)
            conn.execute('SELECT id FROM app.calendar_accounts WHERE owner_id=%s AND id=%s FOR UPDATE',(self.user.id,account_id))
            conn.execute('DELETE FROM app.calendar_oauth_states WHERE owner_id=%s AND account_id=%s',(self.user.id,account_id))
            generation=uuid4().hex
            conn.execute('UPDATE app.calendar_accounts SET generation=%s,credentials=NULL,needs_authorization=true,preferred_calendar_id=NULL WHERE owner_id=%s AND id=%s',(generation,self.user.id,account_id))
            conn.execute("INSERT INTO app.calendar_oauth_states(state_hash,owner_id,account_id,browser_hash,verifier,generation,expires_at) VALUES(%s,%s,%s,%s,%s,%s,now()+interval '10 minutes')",(state_hash,self.user.id,account_id,browser_hash,verifier,generation))
    def consume_oauth(self,state_hash,browser_hash,consume=True):
        with self.transaction() as conn:
            # The callback owner comes from a sealed ticket minted after JWT verification.
            row=conn.execute('SELECT s.* FROM app.calendar_oauth_states s JOIN app.calendar_accounts a ON a.owner_id=s.owner_id AND a.id=s.account_id AND a.generation=s.generation WHERE s.owner_id=%s AND s.account_id=%s AND s.state_hash=%s AND s.browser_hash=%s AND s.expires_at>now() FOR UPDATE OF s',(self.user.id,self.account_id,state_hash,browser_hash)).fetchone()
            if row and consume: conn.execute('DELETE FROM app.calendar_oauth_states WHERE owner_id=%s AND state_hash=%s',(self.user.id,state_hash))
            return row
    def claim(self,account_id,key,fingerprint):
        self.check(account_id)
        with self.transaction() as conn:
            # The account row serializes first insertion and claims for this owner.
            conn.execute('SELECT id FROM app.calendar_accounts WHERE owner_id=%s AND id=%s FOR UPDATE',(self.user.id,account_id))
            row=conn.execute('SELECT * FROM app.calendar_operations WHERE owner_id=%s AND account_id=%s AND request_key=%s FOR UPDATE',(self.user.id,account_id,key)).fetchone()
            if row:
                if row['fingerprint']!=fingerprint: raise ValueError('key_conflict')
                if row['status']=='succeeded': return None,row['response'],False
                if row['lease_until']>datetime.now(timezone.utc): raise ValueError('in_progress')
            attempt=uuid4().hex
            conn.execute("INSERT INTO app.calendar_operations(owner_id,account_id,request_key,fingerprint,status,lease_until,attempt) VALUES(%s,%s,%s,%s,'pending',now()+interval '120 seconds',%s) ON CONFLICT(owner_id,account_id,request_key) DO UPDATE SET lease_until=excluded.lease_until,attempt=excluded.attempt",(self.user.id,account_id,key,fingerprint,attempt))
            return attempt,None,bool(row and row['status']=='uncertain')
    def mark_sent(self,account_id,key,attempt):
        self.check(account_id)
        with self.transaction() as conn:
            return conn.execute("UPDATE app.calendar_operations SET status='uncertain' WHERE owner_id=%s AND account_id=%s AND request_key=%s AND attempt=%s AND lease_until>now()",(self.user.id,account_id,key,attempt)).rowcount==1
    def finish(self,account_id,key,attempt,response=None,uncertain=False):
        from psycopg.types.json import Jsonb
        self.check(account_id)
        with self.transaction() as conn:
            conn.execute('UPDATE app.calendar_operations SET status=%s,lease_until=now(),response=%s WHERE owner_id=%s AND account_id=%s AND request_key=%s AND attempt=%s',('succeeded' if response is not None else 'uncertain' if uncertain else 'pending',Jsonb(response) if response is not None else None,self.user.id,account_id,key,attempt))
    def operation(self,key):
        with self.transaction() as conn:
            return conn.execute('SELECT * FROM app.calendar_operations WHERE owner_id=%s AND account_id=%s AND request_key=%s',(self.user.id,self.account_id,key)).fetchone()

    def check_notification_dependencies(self,account_id,calendar_id,event_id):
        self.check(account_id)

    def notification_changed(self,account_id,calendar_id,event_id):
        self.check(account_id)
        try:
            with self.transaction() as conn:
                conn.execute("UPDATE app.notification_rules SET next_check_at=NULL WHERE owner_id=%s AND source_kind='calendar_event' AND source_id=%s AND calendar_id=%s",(self.user.id,event_id,calendar_id))
                conn.execute("UPDATE app.notifications SET status='cancelled' WHERE owner_id=%s AND rule_id IN (SELECT id FROM app.notification_rules WHERE owner_id=%s AND source_kind='calendar_event' AND source_id=%s AND calendar_id=%s)",(self.user.id,self.user.id,event_id,calendar_id))
        except Exception:
            import logging
            logging.getLogger(__name__).warning('Calendar notification refresh deferred to the next scan.')
