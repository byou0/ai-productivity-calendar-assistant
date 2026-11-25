"""Account-scoped Calendar credentials, OAuth state, and external-operation ledger."""

from contextlib import closing
import json
import time
from uuid import uuid4

from backend.database import get_connection


def initialize(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS calendar_accounts (
        id TEXT PRIMARY KEY, generation TEXT NOT NULL, credentials TEXT,
        needs_authorization INTEGER NOT NULL DEFAULT 0, preferred_calendar_id TEXT)''')
    connection.execute('''CREATE TABLE IF NOT EXISTS calendar_oauth_states (
        state_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES calendar_accounts(id),
        browser_hash TEXT NOT NULL, verifier TEXT NOT NULL, generation TEXT NOT NULL,
        expires_at REAL NOT NULL)''')
    connection.execute('''CREATE TABLE IF NOT EXISTS calendar_operations (
        account_id TEXT NOT NULL REFERENCES calendar_accounts(id), request_key TEXT NOT NULL,
        fingerprint TEXT NOT NULL, status TEXT NOT NULL, lease_until REAL NOT NULL,
        attempt TEXT NOT NULL, response TEXT, PRIMARY KEY(account_id, request_key))''')


def account(account_id):
    with closing(get_connection()) as conn, conn:
        conn.execute('INSERT OR IGNORE INTO calendar_accounts(id,generation) VALUES (?,?)', (account_id, uuid4().hex))
        return dict(conn.execute('SELECT * FROM calendar_accounts WHERE id=?', (account_id,)).fetchone())


def save_credentials(account_id, generation, encrypted):
    with closing(get_connection()) as conn, conn:
        return conn.execute('''UPDATE calendar_accounts SET credentials=?, needs_authorization=0
            WHERE id=? AND generation=?''', (encrypted, account_id, generation)).rowcount == 1


def invalidate(account_id, generation):
    with closing(get_connection()) as conn, conn:
        conn.execute('''UPDATE calendar_accounts SET needs_authorization=1,credentials=NULL,generation=?
            WHERE id=? AND generation=?''', (uuid4().hex, account_id, generation))


def disconnect(account_id):
    with closing(get_connection()) as conn, conn:
        conn.execute('DELETE FROM calendar_oauth_states WHERE account_id=?', (account_id,))
        conn.execute('''UPDATE calendar_accounts SET credentials=NULL,needs_authorization=0,
            preferred_calendar_id=NULL,generation=? WHERE id=?''', (uuid4().hex, account_id))


def preference(account_id, calendar_id):
    with closing(get_connection()) as conn, conn:
        conn.execute('UPDATE calendar_accounts SET preferred_calendar_id=? WHERE id=?', (calendar_id, account_id))


def start_oauth(account_id, state_hash, browser_hash, verifier):
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('DELETE FROM calendar_oauth_states WHERE account_id=? OR expires_at<?', (account_id, time.time()))
        generation = uuid4().hex
        # Starting a new authorization invalidates older in-flight OAuth callbacks.
        conn.execute('''UPDATE calendar_accounts SET generation=?,credentials=NULL,
            needs_authorization=1,preferred_calendar_id=NULL WHERE id=?''', (generation, account_id))
        conn.execute('INSERT INTO calendar_oauth_states VALUES (?,?,?,?,?,?)',
                     (state_hash, account_id, browser_hash, verifier, generation, time.time() + 600))


def consume_oauth(state_hash, browser_hash):
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('''SELECT s.* FROM calendar_oauth_states s JOIN calendar_accounts a
            ON a.id=s.account_id AND a.generation=s.generation
            WHERE s.state_hash=? AND s.browser_hash=? AND s.expires_at>?''',
                           (state_hash, browser_hash, time.time())).fetchone()
        if row:
            conn.execute('DELETE FROM calendar_oauth_states WHERE state_hash=?', (state_hash,))
        return dict(row) if row else None


def claim(account_id, key, fingerprint):
    """Return (attempt token, prior response, recovering). Never hold SQL open over HTTP."""
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM calendar_operations WHERE account_id=? AND request_key=?', (account_id, key)).fetchone()
        if row:
            if row['fingerprint'] != fingerprint:
                raise ValueError('key_conflict')
            if row['status'] == 'succeeded':
                return None, json.loads(row['response']), False
            if row['lease_until'] > time.time():
                raise ValueError('in_progress')
        attempt = uuid4().hex
        conn.execute('''INSERT INTO calendar_operations VALUES (?,?,?,'pending',?,?,NULL)
            ON CONFLICT(account_id,request_key) DO UPDATE SET lease_until=excluded.lease_until,
            attempt=excluded.attempt''', (account_id, key, fingerprint, time.time() + 120, attempt))
        return attempt, None, row is not None and row['status'] == 'uncertain'


def finish(account_id, key, attempt, response=None, uncertain=False):
    with closing(get_connection()) as conn, conn:
        conn.execute('''UPDATE calendar_operations SET status=?,lease_until=0,response=?
            WHERE account_id=? AND request_key=? AND attempt=?''',
                     ('succeeded' if response is not None else ('uncertain' if uncertain else 'pending'),
                      json.dumps(response) if response is not None else None, account_id, key, attempt))


def mark_sent(account_id, key, attempt):
    """Persist possible external execution BEFORE sending, including process-crash recovery."""
    with closing(get_connection()) as conn, conn:
        return conn.execute('''UPDATE calendar_operations SET status='uncertain'
            WHERE account_id=? AND request_key=? AND attempt=? AND lease_until>?''',
                            (account_id, key, attempt, time.time())).rowcount == 1
