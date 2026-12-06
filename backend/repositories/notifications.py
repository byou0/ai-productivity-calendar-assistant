"""Database-backed notification rules, durable inbox and foreground receipts."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from uuid import uuid4
from pathlib import Path
from dotenv import load_dotenv
from backend.database import get_connection
from backend.services.records import RecordConflict, RecordNotFound

load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)


def account_id():
    # Same explicit single-local-profile boundary as Calendar. Not authentication.
    return os.getenv('GOOGLE_LOCAL_ACCOUNT_ID', 'local-dev')


def now():
    return datetime.now(timezone.utc)


def initialize(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS notification_workspace (id INTEGER PRIMARY KEY CHECK(id=1),account_id TEXT NOT NULL)')
    conn.execute('INSERT OR IGNORE INTO notification_workspace VALUES(1,?)', (account_id(),))
    conn.execute('''CREATE TABLE IF NOT EXISTS notification_rules (
        id TEXT PRIMARY KEY, account_id TEXT NOT NULL, source_kind TEXT NOT NULL
        CHECK(source_kind IN ('item','routine','calendar_event','reminder')),
        source_id TEXT NOT NULL, calendar_id TEXT NOT NULL DEFAULT '', timing TEXT NOT NULL,
        enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), revision TEXT NOT NULL,
        calendar_generation TEXT, source_created_at TEXT,
        action_id TEXT, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
        checked_at TEXT, next_check_at TEXT, last_error TEXT, created_at TEXT NOT NULL,
        UNIQUE(account_id,request_id), UNIQUE(account_id,source_kind,source_id,calendar_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS notifications (
        id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
        rule_id TEXT NOT NULL REFERENCES notification_rules(id), rule_revision TEXT NOT NULL,
        occurrence_key TEXT NOT NULL, source_version TEXT NOT NULL,
        title TEXT NOT NULL, target TEXT NOT NULL, scheduled_at TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('scheduled','delivered','cancelled')),
        delivered_at TEXT, read_at TEXT, created_at TEXT NOT NULL,
        UNIQUE(rule_id,rule_revision,occurrence_key))''')
    if 'calendar_generation' not in {row['name'] for row in conn.execute('PRAGMA table_info(notification_rules)')}:
        conn.execute('ALTER TABLE notification_rules ADD COLUMN calendar_generation TEXT')
    if 'next_check_at' not in {row['name'] for row in conn.execute('PRAGMA table_info(notification_rules)')}:
        conn.execute('ALTER TABLE notification_rules ADD COLUMN next_check_at TEXT')
    if 'source_created_at' not in {row['name'] for row in conn.execute('PRAGMA table_info(notification_rules)')}:
        conn.execute('ALTER TABLE notification_rules ADD COLUMN source_created_at TEXT')
        for kind, table in [('item', 'items'), ('routine', 'routines'), ('reminder', 'reminders')]:
            conn.execute(f"UPDATE notification_rules SET source_created_at=(SELECT created_at FROM {table} WHERE id=cast(notification_rules.source_id AS INTEGER)) WHERE source_kind=?", (kind,))
    conn.execute('''CREATE TABLE IF NOT EXISTS notification_browser_receipts (
        notification_id TEXT NOT NULL REFERENCES notifications(id), account_id TEXT NOT NULL,
        device_id TEXT NOT NULL, claimed_at TEXT NOT NULL,
        PRIMARY KEY(notification_id,device_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS notification_worker_leases (
        name TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_notification_inbox ON notifications(account_id,status,delivered_at DESC,id)')
    if 'dismissed_at' not in {row['name'] for row in conn.execute('PRAGMA table_info(notifications)')}:
        conn.execute('ALTER TABLE notifications ADD COLUMN dismissed_at TEXT')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_notification_rules_scan ON notification_rules(account_id,checked_at,id)')


def require_workspace(conn):
    row = conn.execute('SELECT account_id FROM notification_workspace WHERE id=1').fetchone()
    if row and row['account_id'] != account_id():
        raise RecordConflict('Notifications belong to another local profile. Use a separate database for that profile.')


def view(row):
    value = dict(row)
    for key in ('timing', 'target'):
        if key in value:
            value[key] = json.loads(value[key])
    for key in ('fingerprint', 'request_id'):
        value.pop(key, None)
    return value


CALENDAR_VISIBLE = """(r.source_kind<>'calendar_event' OR EXISTS(SELECT 1 FROM calendar_accounts a
    WHERE a.id=r.account_id AND a.generation=r.calendar_generation AND a.credentials IS NOT NULL AND a.needs_authorization=0))"""


def inbox(limit=30, offset=0):
    owner = account_id()
    with closing(get_connection()) as conn:
        conn.execute('BEGIN')
        require_workspace(conn)
        visible = "n.account_id=? AND r.account_id=n.account_id AND r.enabled=1 AND r.revision=n.rule_revision AND n.status='delivered' AND " + CALENDAR_VISIBLE
        rows = conn.execute('SELECT n.* FROM notifications n JOIN notification_rules r ON r.id=n.rule_id WHERE ' + visible + ' ORDER BY n.delivered_at DESC,n.id DESC LIMIT ? OFFSET ?', (owner, limit + 1, offset)).fetchall()
        unread = conn.execute('SELECT count(*) FROM notifications n JOIN notification_rules r ON r.id=n.rule_id WHERE ' + visible + ' AND n.read_at IS NULL', (owner,)).fetchone()[0]
        return {'account_id': owner, 'records': [view(row) for row in rows[:limit]], 'has_more': len(rows) > limit, 'unread_count': unread}


def set_read(identifier, read):
    with closing(get_connection()) as conn, conn:
        require_workspace(conn)
        if not conn.execute("UPDATE notifications SET read_at=? WHERE id=? AND account_id=? AND status='delivered'", (now().isoformat() if read else None, identifier, account_id())).rowcount:
            raise RecordNotFound('Notification no longer exists.')


def dismiss(identifier):
    with closing(get_connection()) as conn, conn:
        require_workspace(conn)
        if not conn.execute("UPDATE notifications SET dismissed_at=coalesce(dismissed_at,?),status='cancelled' WHERE id=? AND account_id=?",(now().isoformat(),identifier,account_id())).rowcount:
            raise RecordNotFound('Notification no longer exists.')


def claim_browser(device_id, since):
    owner, stamp = account_id(), now().isoformat()
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        require_workspace(conn)
        rows = conn.execute("""SELECT n.* FROM notifications n JOIN notification_rules r ON r.id=n.rule_id
            WHERE n.account_id=? AND r.account_id=n.account_id AND r.enabled=1 AND r.revision=n.rule_revision AND n.status='delivered'
            AND n.read_at IS NULL AND n.delivered_at>=? AND NOT EXISTS
            (SELECT 1 FROM notification_browser_receipts receipt WHERE receipt.notification_id=n.id AND receipt.device_id=?)
            AND """ + CALENDAR_VISIBLE + ' ORDER BY n.delivered_at,n.id LIMIT 5', (owner, since.astimezone(timezone.utc).isoformat(), str(device_id))).fetchall()
        ready = []
        for row in rows:
            rule = dict(conn.execute('SELECT * FROM notification_rules WHERE id=? AND account_id=?', (row['rule_id'], owner)).fetchone())
            if rule['source_kind'] != 'calendar_event':
                from backend.services.notifications import source
                current_source = source(conn, rule)
                if current_source is None or current_source['revision'] != row['source_version']:
                    conn.execute("UPDATE notifications SET status='cancelled' WHERE id=?", (row['id'],))
                    continue
                target = json.loads(row['target'])
                if target.get('rule_id') and conn.execute('SELECT 1 FROM recurrence_marks WHERE rule_id=? AND occurrence_date=? AND deleted_at IS NULL', (target['rule_id'], target['occurrence_date'])).fetchone():
                    conn.execute("UPDATE notifications SET status='cancelled' WHERE id=?", (row['id'],))
                    continue
            conn.execute('INSERT INTO notification_browser_receipts VALUES(?,?,?,?)', (row['id'], owner, str(device_id), stamp))
            ready.append(view(row))
        return {'account_id': owner, 'records': ready}


def save_rule(conn, data, source, action_id=None):
    require_workspace(conn)
    owner = account_id()
    values = data.model_dump(mode='json')
    timing = {key: values[key] for key in ('offset_minutes', 'date_hour', 'timezone', 'remind_at')}
    fingerprint = json.dumps(values, sort_keys=True)
    old = conn.execute('SELECT * FROM notification_rules WHERE account_id=? AND request_id=?', (owner, str(data.request_id))).fetchone()
    if old:
        if old['fingerprint'] != fingerprint:
            raise RecordConflict('Reminder submission ID already used for different settings.')
        return view(old)
    if data.expected_revision != source['revision']:
        raise RecordConflict('The source changed. Reopen it before saving a reminder.')
    existing = conn.execute('SELECT * FROM notification_rules WHERE account_id=? AND source_kind=? AND source_id=? AND calendar_id=?', (owner, data.source_kind, data.source_id, data.calendar_id or '')).fetchone()
    generation = conn.execute('SELECT generation FROM calendar_accounts WHERE id=?', (owner,)).fetchone() if data.source_kind == 'calendar_event' else None
    same_connection = data.source_kind != 'calendar_event' or generation and existing and existing['calendar_generation'] == generation['generation']
    if existing and existing['source_created_at'] == source.get('created_at') and same_connection:
        raise RecordConflict('A reminder rule already exists. Edit it in Notifications instead.')
    identifier, revision = uuid4().hex, uuid4().hex
    if data.source_kind == 'calendar_event' and not generation:
        raise RecordConflict('Connect this local profile to Google Calendar first.')
    if existing:
        identifier = existing['id']
        conn.execute("UPDATE notifications SET status='cancelled' WHERE rule_id=?", (identifier,))
        # Preserve referenced audit rows; replace only the current binding after
        # an explicit opt-in for a newly created source that reused a SQLite ID.
    conn.execute('''INSERT INTO notification_rules(id,account_id,source_kind,source_id,calendar_id,timing,enabled,revision,action_id,request_id,fingerprint,created_at,calendar_generation,source_created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET timing=excluded.timing,enabled=excluded.enabled,
        revision=excluded.revision,action_id=excluded.action_id,request_id=excluded.request_id,fingerprint=excluded.fingerprint,
        created_at=excluded.created_at,calendar_generation=excluded.calendar_generation,source_created_at=excluded.source_created_at,checked_at=NULL,next_check_at=NULL,last_error=NULL''',
        (identifier, owner, data.source_kind, data.source_id, data.calendar_id or '', json.dumps(timing), int(data.enabled), revision, action_id, str(data.request_id), fingerprint, now().isoformat(), generation['generation'] if generation else None, source.get('created_at')))
    return view(conn.execute('SELECT * FROM notification_rules WHERE id=?', (identifier,)).fetchone())


def target(identifier):
    with closing(get_connection()) as conn:
        conn.execute('BEGIN')
        require_workspace(conn)
        row = conn.execute("SELECT n.* FROM notifications n JOIN notification_rules r ON r.id=n.rule_id WHERE n.id=? AND n.account_id=? AND r.account_id=n.account_id AND r.enabled=1 AND r.revision=n.rule_revision AND n.status='delivered' AND " + CALENDAR_VISIBLE, (identifier, account_id())).fetchone()
        if not row:
            raise RecordNotFound('This notification is no longer active.')
        rule = dict(conn.execute('SELECT * FROM notification_rules WHERE id=?', (row['rule_id'],)).fetchone())
        if rule['source_kind'] != 'calendar_event':
            from backend.services.notifications import source
            current_source = source(conn, rule)
            if current_source is None or current_source['revision'] != row['source_version']:
                raise RecordNotFound('The original source is no longer active.')
        return {'target': json.loads(row['target'])}
