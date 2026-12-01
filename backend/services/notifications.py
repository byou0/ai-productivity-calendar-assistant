"""Deterministic source reconciliation and atomic in-app delivery. No OS sending."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
from uuid import uuid4
from zoneinfo import ZoneInfo
from backend.database import get_connection
from backend.repositories import notifications as store, routines
from backend.services.records import RecordConflict, RecordNotFound
from backend.notification_schemas import ReminderTiming, RuleCreate


def local_time(day, hour, zone):
    # Same DST policy as recurrence: first fold, gaps resolve forward via UTC.
    return datetime.combine(date.fromisoformat(str(day)), time(hour), ZoneInfo(zone)).astimezone(timezone.utc)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def event_source(rule):
    from backend.services.calendar import get_event
    if rule.get('calendar_generation'):
        from backend.repositories.calendar import account
        from backend.services.calendar_errors import CalendarFailure
        if account(rule['account_id'])['generation'] != rule['calendar_generation']:
            raise CalendarFailure(409, 'connection_changed', 'The Google connection changed; review this reminder.')
    return get_event(rule['account_id'], rule['source_id'], rule['calendar_id'])


def connection_valid(conn, rule):
    account = conn.execute('SELECT * FROM calendar_accounts WHERE id=?', (rule['account_id'],)).fetchone()
    return bool(account and account['credentials'] and not account['needs_authorization'] and account['generation'] == rule.get('calendar_generation'))


def source(conn, rule, event=None):
    timing = ReminderTiming.model_validate(json.loads(rule['timing']))
    kind, ident = rule['source_kind'], rule['source_id']
    effective_zone = timing.timezone
    candidates, active_rule, created_at = [], None, None
    if kind == 'calendar_event':
        if event is None:
            raise ValueError('Calendar state must be fetched outside the database transaction.')
        if event.get('status') == 'cancelled':
            return None
        google = event.get('google_reminders') or {}
        configured = event.get('google_alerts_configured', bool(google.get('useDefault') or google.get('overrides')))
        if configured:
            return None  # Google already owns delivery; never duplicate its alerts.
        start = event['start']
        at = datetime.fromisoformat(start['dateTime'].replace('Z', '+00:00')) if start.get('dateTime') else local_time(start['date'], timing.date_hour, start.get('timeZone') or timing.timezone)
        title, revision = event['title'], event['etag']
        target = {'kind': kind, 'id': ident, 'calendar_id': rule['calendar_id']}
        candidates = [(at.isoformat(), at)]
    else:
        table = 'routines' if kind == 'routine' else 'items'
        if kind == 'reminder':
            reminder = conn.execute('SELECT * FROM reminders WHERE id=?', (ident,)).fetchone()
            if not reminder or reminder['status'] != 'pending' or reminder['legacy_unresolved']:
                return None
            created_at = reminder['created_at']
            if rule.get('source_created_at') and rule['source_created_at'] != created_at:
                return None
            ident = str(reminder['item_id'])
        row = conn.execute(f'SELECT * FROM {table} WHERE id=?', (ident,)).fetchone()
        if not row or (kind == 'routine' and row['paused']) or (kind != 'routine' and (row['completed_at'] or row['archived_at'])):
            return None
        if kind != 'reminder':
            created_at = row['created_at']
            if rule.get('source_created_at') and rule['source_created_at'] != created_at:
                return None
        title, revision = row['title'], row['revision']
        target = {'kind': 'routine' if kind == 'routine' else 'item', 'id': int(ident)}
        if kind == 'reminder':
            effective_zone = reminder['timezone']
            at = datetime.fromisoformat(reminder['remind_at'].replace('Z', '+00:00')) if reminder['remind_at'] else local_time(reminder['remind_date'], timing.date_hour, reminder['timezone'])
            revision += ':' + reminder['revision']
            candidates = [(at.isoformat(), at)]
        else:
            recurring = kind == 'routine' or conn.execute('SELECT 1 FROM recurrence_rules WHERE item_id=? AND valid_until IS NULL', (ident,)).fetchone()
            if recurring:
                view = routines.describe(conn, 'routine' if kind == 'routine' else 'task', int(ident))
                if not view['schedule']:
                    return None  # Passive routines never acquire implicit reminders.
                effective_zone = view['schedule']['timezone']
                if timing.remind_at:
                    raise ValueError('Repeating sources require a relative reminder rule.')
                for occurrence in (view['outstanding'], view['next_occurrence']):
                    if occurrence:
                        active_rule = occurrence['rule_id']
                        at = datetime.fromisoformat(occurrence['scheduled_at']) if occurrence['scheduled_at'] else local_time(occurrence['occurrence_date'], timing.date_hour, view['schedule']['timezone'])
                        candidates.append((f"{occurrence['rule_id']}:{occurrence['occurrence_date']}", at))
                revision += ':' + digest(view['schedule'])
            elif timing.remind_at:
                candidates = [(timing.remind_at.isoformat(), timing.remind_at)]
            elif row['due_at']:
                at = datetime.fromisoformat(row['due_at'].replace('Z', '+00:00'))
                candidates = [(at.isoformat(), at)]
            elif row['due_date']:
                at = local_time(row['due_date'], timing.date_hour, timing.timezone)
                candidates = [(at.isoformat(), at)]
            else:
                return None
    return {'title': title, 'revision': revision, 'created_at': created_at, 'timezone': effective_zone, 'target': target, 'active_rule': active_rule,
        'candidates': [(key, at.astimezone(timezone.utc) - timedelta(minutes=timing.offset_minutes)) for key, at in dict(candidates).items()]}


def create_rule(data, conn=None, action_id=None, event=None):
    owned = conn is None
    connection = conn or get_connection()
    try:
        rule = {'source_kind': data.source_kind, 'source_id': data.source_id, 'calendar_id': data.calendar_id,
            'account_id': store.account_id(), 'timing': json.dumps({key: value for key, value in data.model_dump(mode='json').items() if key in ReminderTiming.model_fields})}
        if data.source_kind == 'calendar_event':
            account = connection.execute('SELECT generation FROM calendar_accounts WHERE id=?', (store.account_id(),)).fetchone()
            rule['calendar_generation'] = account['generation'] if account else None
        if data.source_kind == 'calendar_event' and event is None:
            event = event_source(rule)
        if data.source_kind == 'calendar_event' and event:
            data = data.model_copy(update={'calendar_id': event['calendar_id']})
            rule['calendar_id'] = data.calendar_id
        if owned:
            connection.execute('BEGIN IMMEDIATE')
        store.require_workspace(connection)
        if data.source_kind == 'calendar_event' and not connection_valid(connection, rule):
            raise RecordConflict('The Google connection changed. Review this reminder before saving.')
        state = source(connection, rule, event)
        if not state:
            raise RecordConflict('This source is not eligible: it is inactive, undated, passive, or already has Google reminders.')
        # Internal source revisions include scheduling context; HTTP guards use
        # the actual parent revision/ETag, never a model-generated identity.
        state['revision'] = state['revision'].split(':', 1)[0] if data.source_kind != 'calendar_event' else state['revision']
        data = data.model_copy(update={'timezone': state['timezone']})
        result = store.save_rule(connection, data, state, action_id)
        if owned:
            connection.commit()
        return result
    except Exception:
        if owned:
            connection.rollback()
        raise
    finally:
        if owned:
            connection.close()


def update_rule(identifier, data):
    owner = store.account_id()
    with closing(get_connection()) as conn:
        row = conn.execute('SELECT * FROM notification_rules WHERE id=? AND account_id=?', (identifier, owner)).fetchone()
    if not row:
        raise RecordNotFound('Reminder rule not found.')
    will_enable = data.enabled if 'enabled' in data.model_fields_set else bool(row['enabled'])
    event = event_source(dict(row)) if row['source_kind'] == 'calendar_event' and will_enable else None
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        current = conn.execute('SELECT * FROM notification_rules WHERE id=? AND account_id=?', (identifier, owner)).fetchone()
        if current['revision'] != data.expected_revision:
            raise RecordConflict('The reminder changed. Reload it before editing.')
        if will_enable and current['source_kind'] == 'calendar_event' and not connection_valid(conn, dict(current)):
            raise RecordConflict('The Google connection changed. Review this reminder before saving.')
        previous_timing = json.loads(current['timing'])
        timing = {**previous_timing, **data.model_dump(mode='json', exclude_unset=True, exclude={'expected_revision', 'enabled'})}
        ReminderTiming.model_validate(timing)
        enabled = data.enabled if 'enabled' in data.model_fields_set else bool(current['enabled'])
        candidate = {**dict(current), 'timing': json.dumps(timing)}
        if enabled:
            state = source(conn, candidate, event)
            if not state:
                raise RecordConflict('This source cannot currently deliver a reminder.')
            if (state['active_rule'] or current['source_kind'] == 'reminder') and 'timezone' in data.model_fields_set and timing['timezone'] != state['timezone']:
                raise RecordConflict('Change the source schedule timezone first; this reminder follows that schedule.')
            timing['timezone'] = state['timezone']
            if state['active_rule'] or current['source_kind'] == 'reminder':
                previous_timing = {**previous_timing, 'timezone': state['timezone']}
        if bool(current['enabled']) == enabled and previous_timing == timing:
            # Repeated Save is not a new schedule or delivery. Updating only a
            # source-derived timezone label must not invalidate browser receipts.
            conn.execute('UPDATE notification_rules SET timing=? WHERE id=?', (json.dumps(timing), identifier))
            return store.view(conn.execute('SELECT * FROM notification_rules WHERE id=?', (identifier,)).fetchone())
        conn.execute('UPDATE notification_rules SET timing=?,enabled=?,revision=?,checked_at=NULL,next_check_at=NULL,last_error=NULL WHERE id=?', (json.dumps(timing), int(enabled), uuid4().hex, identifier))
        conn.execute("UPDATE notifications SET status='cancelled' WHERE rule_id=?", (identifier,))
        return store.view(conn.execute('SELECT * FROM notification_rules WHERE id=?', (identifier,)).fetchone())


def cancel_action_rules(conn, action_id):
    conn.execute('UPDATE notification_rules SET enabled=0,revision=? WHERE action_id=? AND account_id=?', (uuid4().hex, action_id, store.account_id()))
    conn.execute("UPDATE notifications SET status='cancelled' WHERE rule_id IN (SELECT id FROM notification_rules WHERE action_id=? AND account_id=?)", (action_id, store.account_id()))


def calendar_changed(account_id, calendar_id, event_id):
    """Advisory invalidation after a committed Google write. Polling recovers it."""
    try:
        with closing(get_connection()) as conn, conn:
            conn.execute("UPDATE notification_rules SET next_check_at=NULL WHERE account_id=? AND source_kind='calendar_event' AND source_id=? AND calendar_id=?", (account_id, event_id, calendar_id))
            conn.execute("""UPDATE notifications SET status='cancelled' WHERE rule_id IN
                (SELECT id FROM notification_rules WHERE account_id=? AND source_kind='calendar_event' AND source_id=? AND calendar_id=?)""", (account_id, event_id, calendar_id))
    except Exception:
        # Never turn a successful Google operation into a retryable write failure.
        import logging
        logging.getLogger(__name__).warning('Calendar notification invalidation deferred to the next scan.')


def lease(owner):
    stamp = store.now()
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        try:
            store.require_workspace(conn)
        except RecordConflict:
            return False
        row = conn.execute('SELECT * FROM notification_worker_leases WHERE name=?', (store.account_id(),)).fetchone()
        if row and row['owner'] != owner and row['expires_at'] > stamp.isoformat():
            return False
        conn.execute('INSERT INTO notification_worker_leases VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET owner=excluded.owner,expires_at=excluded.expires_at',
            (store.account_id(), owner, (stamp + timedelta(minutes=5)).isoformat()))
        return True


def process(owner=None):
    """Bounded, restart-safe scan. One future occurrence + latest outstanding only."""
    owner = owner or uuid4().hex
    if not lease(owner):
        return 0
    delivered, external = 0, 0
    try:
        # Exact saved reminders are already explicit user instructions. Undated
        # tasks and legacy unresolved windows do not acquire new rules.
        with closing(get_connection()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            for reminder in conn.execute("""SELECT * FROM reminders m WHERE status='pending' AND legacy_unresolved=0 AND timezone IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM notification_rules r WHERE r.account_id=? AND r.source_kind='reminder' AND r.source_id=cast(m.id AS TEXT) AND r.source_created_at=m.created_at) LIMIT 100""", (store.account_id(),)):
                timing = json.dumps({'offset_minutes': 0, 'date_hour': 9, 'timezone': reminder['timezone'], 'remind_at': None})
                conn.execute('''INSERT INTO notification_rules(id,account_id,source_kind,source_id,timing,enabled,revision,request_id,fingerprint,created_at,source_created_at)
                    VALUES(?,?,'reminder',?,?,1,?,?,?,?,?)
                    ON CONFLICT(account_id,source_kind,source_id,calendar_id) DO UPDATE SET
                    timing=excluded.timing,enabled=1,revision=excluded.revision,request_id=excluded.request_id,
                    source_created_at=excluded.source_created_at,checked_at=NULL,next_check_at=NULL,last_error=NULL''', (uuid4().hex, store.account_id(), str(reminder['id']), timing, uuid4().hex,
                    'saved-reminder:' + str(reminder['id']), 'saved-reminder', store.now().isoformat(), reminder['created_at']))
        with closing(get_connection()) as conn:
            rows = [dict(row) for row in conn.execute("SELECT * FROM notification_rules WHERE account_id=? AND (source_kind<>'calendar_event' OR enabled=0 OR next_check_at IS NULL OR next_check_at<=?) ORDER BY checked_at IS NOT NULL,checked_at,id LIMIT 100", (store.account_id(), store.now().isoformat()))]
        for rule in rows:
            event, failure, delay = None, None, 60
            if rule['enabled'] and rule['source_kind'] == 'calendar_event':
                if external >= 5:
                    continue
                external += 1
                try:
                    event = event_source(rule)
                except Exception as exc:
                    failure = getattr(exc, 'code', 'calendar_unavailable')
                    try:
                        delay = max(15, min(3600, int(getattr(exc, 'retry_after', None) or 60)))
                    except (ValueError, TypeError):
                        delay = 60
            stamp = store.now().isoformat()
            with closing(get_connection()) as conn, conn:
                conn.execute('BEGIN IMMEDIATE')
                fence = conn.execute('SELECT * FROM notification_worker_leases WHERE name=?', (store.account_id(),)).fetchone()
                current = conn.execute('SELECT * FROM notification_rules WHERE id=? AND account_id=?', (rule['id'], store.account_id())).fetchone()
                if not fence or fence['owner'] != owner or fence['expires_at'] <= stamp:
                    return delivered
                if not current or current['revision'] != rule['revision']:
                    continue
                if rule['source_kind'] == 'calendar_event' and rule['enabled'] and not connection_valid(conn, rule):
                    failure = 'connection_changed'
                conn.execute('UPDATE notification_rules SET checked_at=?,last_error=? WHERE id=?', (stamp, failure, rule['id']))
                if rule['source_kind'] == 'calendar_event':
                    conn.execute('UPDATE notification_rules SET next_check_at=? WHERE id=?', ((store.now() + timedelta(seconds=delay)).isoformat(), rule['id']))
                if failure:
                    if failure in ('event_not_found', 'calendar_not_found', 'calendar_resource_not_found', 'calendar_resource_gone', 'calendar_disconnected', 'calendar_authorization_required', 'google_authorization_expired', 'calendar_permission_denied', 'connection_changed'):
                        conn.execute("UPDATE notifications SET status='cancelled' WHERE rule_id=?", (rule['id'],))
                    continue  # Never deliver unverified Calendar data on failure.
                try:
                    state = source(conn, rule, event) if rule['enabled'] else None
                except ValueError:
                    state = None
                if not state:
                    if rule['enabled']:
                        conn.execute("UPDATE notification_rules SET last_error='source_inactive' WHERE id=?", (rule['id'],))
                    conn.execute("UPDATE notifications SET status='cancelled' WHERE rule_id=?", (rule['id'],))
                    continue
                keys = [key for key, _ in state['candidates']]
                conn.execute("UPDATE notifications SET status='cancelled' WHERE rule_id=? AND status='scheduled' AND (rule_revision<>? OR occurrence_key NOT IN (SELECT value FROM json_each(?)))", (rule['id'], rule['revision'], json.dumps(keys)))
                # Completed/skipped occurrences and obsolete rule versions cease
                # being actionable, without deleting notification/history records.
                if state['active_rule']:
                    conn.execute("""UPDATE notifications SET status='cancelled' WHERE rule_id=? AND
                        (json_extract(target,'$.rule_id')<>? OR EXISTS(SELECT 1 FROM recurrence_marks m
                        WHERE m.rule_id=json_extract(notifications.target,'$.rule_id')
                        AND m.occurrence_date=json_extract(notifications.target,'$.occurrence_date') AND m.deleted_at IS NULL))""", (rule['id'], state['active_rule']))
                else:
                    conn.execute("UPDATE notifications SET status='cancelled' WHERE rule_id=? AND occurrence_key NOT IN (SELECT value FROM json_each(?))", (rule['id'], json.dumps(keys)))
                for key, at in state['candidates']:
                    identifier = digest([rule['id'], rule['revision'], key])
                    target = dict(state['target'])
                    if state['active_rule']:
                        target.update(rule_id=key.split(':')[0], occurrence_date=key.split(':')[1])
                    conn.execute("""INSERT OR IGNORE INTO notifications
                        (id,account_id,rule_id,rule_revision,occurrence_key,source_version,title,target,scheduled_at,status,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,'scheduled',?)""", (identifier, store.account_id(), rule['id'], rule['revision'], key,
                        state['revision'], state['title'], json.dumps(target), at.isoformat(), stamp))
                    conn.execute("UPDATE notifications SET status=CASE WHEN delivered_at IS NULL THEN 'scheduled' ELSE 'delivered' END WHERE id=? AND status='cancelled'", (identifier,))
                    conn.execute("UPDATE notifications SET title=?,target=?,source_version=?,scheduled_at=? WHERE id=? AND status<>'cancelled'", (state['title'], json.dumps(target), state['revision'], at.isoformat(), identifier))
                    delivered += conn.execute("UPDATE notifications SET status='delivered',delivered_at=? WHERE id=? AND status='scheduled' AND scheduled_at<=?", (stamp, identifier, stamp)).rowcount
        return delivered
    finally:
        with closing(get_connection()) as conn, conn:
            conn.execute('DELETE FROM notification_worker_leases WHERE name=? AND owner=?', (store.account_id(), owner))
