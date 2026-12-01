"""Transactional recurrence storage. Occurrences never create task copies."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import json
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.database import get_connection
from backend import recurrence
from backend.recurrence_schemas import Schedule
from backend.services.records import RecordConflict, RecordNotFound, DueConflict


def initialize(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS routines (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL CHECK(length(trim(title))>0),
        description TEXT, paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0,1)),
        schedule TEXT, revision TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
    routine_columns = {row['name'] for row in conn.execute('PRAGMA table_info(routines)')}
    if 'show_in_overview' not in routine_columns:
        conn.execute('ALTER TABLE routines ADD COLUMN show_in_overview INTEGER NOT NULL DEFAULT 0 CHECK(show_in_overview IN (0,1))')
    conn.execute('''CREATE TABLE IF NOT EXISTS recurrence_rules (
        id TEXT PRIMARY KEY, routine_id INTEGER REFERENCES routines(id) ON DELETE CASCADE,
        item_id INTEGER REFERENCES items(id) ON DELETE CASCADE, schedule TEXT NOT NULL,
        valid_from TEXT NOT NULL, valid_until TEXT,
        CHECK((routine_id IS NOT NULL) != (item_id IS NOT NULL)))''')
    for key in ('routine_id', 'item_id'):
        conn.execute(f'''CREATE UNIQUE INDEX IF NOT EXISTS idx_recurrence_active_{key}
            ON recurrence_rules({key}) WHERE valid_until IS NULL''')
    conn.execute('''CREATE TABLE IF NOT EXISTS recurrence_marks (
        id TEXT PRIMARY KEY, routine_id INTEGER REFERENCES routines(id) ON DELETE CASCADE,
        item_id INTEGER REFERENCES items(id) ON DELETE CASCADE,
        rule_id TEXT REFERENCES recurrence_rules(id) ON DELETE CASCADE, occurrence_date TEXT,
        status TEXT NOT NULL CHECK(status IN ('completed','skipped')), marked_at TEXT NOT NULL,
        deleted_at TEXT,
        request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
        CHECK((routine_id IS NOT NULL) != (item_id IS NOT NULL)),
        CHECK((rule_id IS NULL) = (occurrence_date IS NULL)),
        UNIQUE(rule_id,occurrence_date), UNIQUE(routine_id,request_id), UNIQUE(item_id,request_id))''')
    # CREATE TABLE IF NOT EXISTS does not update the first recurrence schema.
    # NULL preserves existing marks as visible, undeleted history.
    mark_columns = {row['name'] for row in conn.execute('PRAGMA table_info(recurrence_marks)')}
    if 'deleted_at' not in mark_columns:
        conn.execute('ALTER TABLE recurrence_marks ADD COLUMN deleted_at TEXT')
    for column in ('routine_id', 'item_id'):
        conn.execute(f'CREATE INDEX IF NOT EXISTS idx_recurrence_history_{column} ON recurrence_marks({column},marked_at)')
    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_cleared_marks ON recurrence_marks(status,deleted_at,marked_at DESC,id) WHERE item_id IS NOT NULL")
    conn.execute('CREATE INDEX IF NOT EXISTS idx_cleared_items ON items(section,archived_at,created_at DESC,id)')


def parent(conn, kind, ident):
    table = {'routine': 'routines', 'task': 'items'}[kind]
    row = conn.execute(f'SELECT * FROM {table} WHERE id=?', (ident,)).fetchone()
    if row is None:
        raise RecordNotFound('Routine or task not found.')
    row = dict(row)
    if kind == 'task' and row['type'] != 'task':
        raise RecordConflict('Only tasks can have recurrence.')
    return row


def key(kind):
    return {'routine': 'routine_id', 'task': 'item_id'}[kind]


def item_views(conn, records):
    if not records:
        return []
    identifiers = [record['id'] for record in records]
    placeholders = ','.join('?' for _ in identifiers)
    recurring = {row[0] for row in conn.execute(f'SELECT item_id FROM recurrence_rules WHERE valid_until IS NULL AND item_id IN ({placeholders})', identifiers)}
    return [{**record, 'recurrence': describe(conn, 'task', record['id']) if record['id'] in recurring else None} for record in records]


def version(conn, kind, ident, schedule, stamp):
    column = key(kind)
    previous = conn.execute(f'SELECT id FROM recurrence_rules WHERE {column}=? LIMIT 1', (ident,)).fetchone()
    conn.execute(f'UPDATE recurrence_rules SET valid_until=? WHERE {column}=? AND valid_until IS NULL', (stamp, ident))
    if schedule:
        # Initial schedules may intentionally start in the past. Edits/resumes
        # start now, preserving old versions rather than rewriting their history.
        beginning = recurrence.occurrence(schedule, schedule.start_date).isoformat() if not previous else stamp
        conn.execute(f'INSERT INTO recurrence_rules(id,{column},schedule,valid_from) VALUES(?,?,?,?)',
                     (uuid4().hex, ident, schedule.model_dump_json(), beginning))


@contextmanager
def transaction(connection=None):
    if connection is not None:
        yield connection
    else:
        with closing(get_connection()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            yield conn


def create(data, connection=None):
    with transaction(connection) as conn:
        stamp = recurrence.now().isoformat()
        ident = conn.execute('INSERT INTO routines(title,description,schedule,revision,created_at,updated_at,show_in_overview) VALUES(?,?,?,?,?,?,?)',
            (data.title, data.description, data.schedule.model_dump_json() if data.schedule else None, uuid4().hex, stamp, stamp, int(data.show_in_overview))).lastrowid
        version(conn, 'routine', ident, data.schedule, stamp)
        if data.notification and data.notification.enabled:
            from backend.notification_schemas import RuleCreate
            from backend.services.notifications import create_rule
            create_rule(RuleCreate(**data.notification.model_dump(mode='json'), source_kind='routine', source_id=str(ident),
                request_id=uuid4(), expected_revision=parent(conn, 'routine', ident)['revision']), conn)
        return describe(conn, 'routine', ident)


def update(kind, ident, data, connection=None):
    with transaction(connection) as conn:
        row = parent(conn, kind, ident)
        if row['revision'] != data.expected_revision:
            raise RecordConflict('This record changed. Reload before saving.')
        stamp = recurrence.now().isoformat()
        if kind == 'routine':
            changes = data.model_dump(exclude_unset=True)
            schedule = data.schedule if 'schedule' in changes else Schedule.model_validate_json(row['schedule']) if row['schedule'] else None
            paused = changes.get('paused', bool(row['paused']))
            conn.execute('UPDATE routines SET title=?,description=?,paused=?,schedule=?,revision=?,updated_at=?,show_in_overview=? WHERE id=?',
                (changes.get('title', row['title']), changes.get('description', row['description']), int(paused),
                 schedule.model_dump_json() if schedule else None, uuid4().hex, stamp, int(changes.get('show_in_overview', row['show_in_overview'])), ident))
            if 'schedule' in changes or paused != bool(row['paused']):
                version(conn, kind, ident, None if paused else schedule, stamp)
        else:
            if row['completed_at']:
                raise RecordConflict('Reopen the task before changing its recurrence.')
            active = conn.execute('SELECT * FROM recurrence_rules WHERE item_id=? AND valid_until IS NULL', (ident,)).fetchone()
            if not active and data.schedule is None:
                return describe(conn, kind, ident)
            if data.schedule and not recurrence.due_matches(data.schedule, row) and not data.replace_existing_due:
                raise DueConflict('The existing deadline conflicts with this recurrence. Explicitly choose to replace the independent deadline, or keep the task one-time.')
            if data.schedule is None or not active or Schedule.model_validate_json(active['schedule']) != data.schedule:
                version(conn, kind, ident, data.schedule, stamp)
            conn.execute('UPDATE items SET due_date=NULL,due_at=NULL,due_window_start=NULL,due_window_end=NULL,due_text=NULL WHERE id=?', (ident,))
            conn.execute('UPDATE items SET revision=?,updated_at=? WHERE id=?', (uuid4().hex, stamp, ident))
        return describe(conn, kind, ident)


def history(conn, kind, ident, lower, upper):
    parent(conn, kind, ident)
    column = key(kind)
    current = recurrence.now()
    rows = []
    marks = [dict(row) for row in conn.execute(f'''SELECT * FROM recurrence_marks WHERE {column}=? AND deleted_at IS NULL
        AND ((occurrence_date>=? AND occurrence_date<=?) OR
             (rule_id IS NULL AND substr(marked_at,1,10)>=? AND substr(marked_at,1,10)<=?))''',
        (ident, lower.isoformat(), upper.isoformat(), lower.isoformat(), upper.isoformat()))]
    indexed = {(mark['rule_id'], mark['occurrence_date']): mark for mark in marks}
    for rule in conn.execute(f'SELECT * FROM recurrence_rules WHERE {column}=?', (ident,)):
        schedule = Schedule.model_validate_json(rule['schedule'])
        for day in recurrence.dates(schedule, lower, upper):
            instant = recurrence.occurrence(schedule, day)
            mark = indexed.get((rule['id'], day.isoformat()))
            if not mark and (instant < datetime.fromisoformat(rule['valid_from']) or (rule['valid_until'] and instant >= datetime.fromisoformat(rule['valid_until']))):
                continue
            local_today = current.astimezone(ZoneInfo(schedule.timezone)).date()
            passed = instant < current if schedule.scheduled_time else day < local_today
            rows.append({'id': mark['id'] if mark else None, 'rule_id': rule['id'], 'occurrence_date': day.isoformat(),
                         'scheduled_at': instant.isoformat() if schedule.scheduled_time else None,
                         'timezone': schedule.timezone,
                         'status': mark['status'] if mark else 'missed' if passed else 'scheduled',
                         'marked_at': mark['marked_at'] if mark else None})
    rows.extend(mark for mark in marks if mark['rule_id'] is None and lower.isoformat() <= mark['marked_at'][:10] <= upper.isoformat())
    return sorted(rows, key=lambda value: value.get('occurrence_date') or value['marked_at'], reverse=True)


def describe(conn, kind, ident):
    row = parent(conn, kind, ident)
    column = key(kind)
    active = conn.execute(f'SELECT * FROM recurrence_rules WHERE {column}=? AND valid_until IS NULL', (ident,)).fetchone()
    schedule = Schedule.model_validate_json(active['schedule']) if active else None
    current = recurrence.now()
    last = conn.execute(f"SELECT max(marked_at) FROM recurrence_marks WHERE {column}=? AND status='completed' AND deleted_at IS NULL", (ident,)).fetchone()[0]
    outstanding = None
    next_occurrence = None
    if schedule and not row.get('completed_at') and not row.get('archived_at'):
        today = current.astimezone(ZoneInfo(schedule.timezone)).date()
        marked_dates = {row[0] for row in conn.execute('SELECT occurrence_date FROM recurrence_marks WHERE rule_id=? AND deleted_at IS NULL AND occurrence_date>=?', (active['id'], today.isoformat()))}
        start = max(today, schedule.start_date)
        # Search only far enough to pass the finite set of already marked dates.
        end = date.fromordinal(min(date.max.toordinal(), start.toordinal() + 32 * (len(marked_dates) + 1)))
        for day in recurrence.dates(schedule, start, end):
            instant = recurrence.occurrence(schedule, day)
            if instant > current and instant >= datetime.fromisoformat(active['valid_from']) and day.isoformat() not in marked_dates:
                next_occurrence = {'rule_id': active['id'], 'occurrence_date': day.isoformat(), 'scheduled_at': instant.isoformat() if schedule.scheduled_time else None}
                break
        # A bounded window also covers a full month without shifting the anchor.
        for day in reversed(list(recurrence.dates(schedule, today - timedelta(days=32), today))):
            instant = recurrence.occurrence(schedule, day)
            if instant > current or instant < datetime.fromisoformat(active['valid_from']):
                continue
            marked = conn.execute('SELECT id FROM recurrence_marks WHERE rule_id=? AND occurrence_date=? AND deleted_at IS NULL', (active['id'], day.isoformat())).fetchone()
            # Completing the latest occurrence never resurfaces an earlier miss.
            if not marked:
                outstanding = {'rule_id': active['id'], 'occurrence_date': day.isoformat(),
                    'scheduled_at': instant.isoformat() if schedule.scheduled_time else None,
                    'overdue': instant < current if schedule.scheduled_time else day < today}
            break
    return {'id': ident, 'kind': kind, 'title': row['title'], 'description': row['description'],
            'revision': row['revision'], 'paused': bool(row.get('paused', 0)),
            'schedule': (json.loads(row['schedule']) if kind == 'routine' and row['schedule'] else schedule.model_dump(mode='json') if schedule else None),
            'last_completed_at': last, 'elapsed_seconds': max(0, (current - datetime.fromisoformat(last)).total_seconds()) if last else None,
            'outstanding': outstanding, 'next_occurrence': next_occurrence,
            'completion_target': outstanding or (next_occurrence if kind == 'task' else None),
            'show_in_overview': bool(row.get('show_in_overview', 0))}


def mark(kind, ident, data, connection=None):
    with transaction(connection) as conn:
        row = parent(conn, kind, ident)
        column = key(kind)
        fingerprint = json.dumps(data.model_dump(mode='json', exclude={'request_id', 'expected_revision'}), sort_keys=True)
        existing = conn.execute(f'SELECT * FROM recurrence_marks WHERE {column}=? AND request_id=?', (ident, data.request_id)).fetchone()
        if existing:
            if existing['fingerprint'] != fingerprint:
                raise RecordConflict('Request ID already used for a different operation.')
            return dict(existing)
        if row['revision'] != data.expected_revision:
            raise RecordConflict('This record changed. Reload before marking.')
        view = describe(conn, kind, ident)
        if data.rule_id:
            outstanding = view['outstanding'] or (view['next_occurrence'] if kind == 'task' and data.status == 'completed' else None)
            if not outstanding or outstanding['rule_id'] != data.rule_id or outstanding['occurrence_date'] != data.occurrence_date.isoformat():
                # A repeated click with a different request ID is also harmless.
                old = conn.execute(f'SELECT * FROM recurrence_marks WHERE {column}=? AND rule_id=? AND occurrence_date=?', (ident, data.rule_id, data.occurrence_date.isoformat())).fetchone()
                if old and old['status'] == data.status:
                    return dict(old)
                raise RecordConflict('That occurrence is no longer actionable.')
        elif kind != 'routine' or row['schedule'] or data.status != 'completed':
            raise RecordConflict('Scheduled occurrences require an explicit occurrence target.')
        if row.get('paused'):
            raise RecordConflict('Resume the routine before marking it.')
        result = {'id': uuid4().hex, column: ident, 'rule_id': data.rule_id,
                  'occurrence_date': data.occurrence_date.isoformat() if data.occurrence_date else None,
                  'status': data.status, 'marked_at': recurrence.now().isoformat(),
                  'request_id': data.request_id, 'fingerprint': fingerprint}
        previous_mark = conn.execute('SELECT id FROM recurrence_marks WHERE rule_id=? AND occurrence_date=? AND deleted_at IS NOT NULL', (data.rule_id, result['occurrence_date'])).fetchone() if data.rule_id else None
        if previous_mark:
            result['id'] = previous_mark['id']
            conn.execute('UPDATE recurrence_marks SET status=?,marked_at=?,request_id=?,fingerprint=?,deleted_at=NULL WHERE id=?',
                         (result['status'], result['marked_at'], result['request_id'], fingerprint, result['id']))
            return result
        conn.execute(f"INSERT INTO recurrence_marks({','.join(result)}) VALUES({','.join('?' for _ in result)})", tuple(result.values()))
        return result


def edit_mark(ident, mark_id, expected, value=None):
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        parent(conn, 'routine', ident)
        row = conn.execute('SELECT * FROM recurrence_marks WHERE id=? AND routine_id=?', (mark_id, ident)).fetchone()
        if row is None or row['deleted_at']:
            if value is None:
                return None
            raise RecordNotFound('Activity mark not found.')
        if row['rule_id'] is not None and value is None:
            raise RecordConflict('Scheduled occurrence marks cannot be deleted here.')
        if row['marked_at'] != expected:
            raise RecordConflict('This activity mark changed. Reload before editing.')
        if value is None:
            # Retain the submission receipt so a delayed retry cannot recreate it.
            conn.execute('UPDATE recurrence_marks SET deleted_at=? WHERE id=?', (recurrence.now().isoformat(), mark_id))
            return None
        if value > recurrence.now():
            raise RecordConflict('A completion mark cannot be in the future.')
        conn.execute('UPDATE recurrence_marks SET marked_at=? WHERE id=?', (value.isoformat(), mark_id))
        return dict(conn.execute('SELECT * FROM recurrence_marks WHERE id=?', (mark_id,)).fetchone())
