"""Shared deterministic notification projection; no database or provider access."""
from datetime import date,datetime,time,timedelta,timezone
from zoneinfo import ZoneInfo
import json
from backend.notification_schemas import ReminderTiming

def local_time(day,hour,zone):
    return datetime.combine(date.fromisoformat(str(day)),time(hour),ZoneInfo(zone)).astimezone(timezone.utc)

def digest(value):
    from hashlib import sha256
    return sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()

def project_source(rule, *, parent=None, reminder=None, recurrence=None, event=None):
    timing = ReminderTiming.model_validate(json.loads(rule['timing']) if isinstance(rule['timing'],str) else rule['timing'])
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
        if kind == 'reminder':
            if not reminder or reminder['status'] != 'pending' or reminder['legacy_unresolved']:
                return None
            created_at = reminder['created_at']
            if rule.get('source_created_at') and rule['source_created_at'] != created_at:
                return None
            ident = str(reminder['item_id'])
        row = parent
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
            if recurrence is not None:
                view = recurrence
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

