"""Pure recurrence projection shared by both persistence implementations."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import json
from backend import recurrence
from backend.recurrence_schemas import Schedule


def describe_state(kind, row, rules, marks):
    ident = row['id']
    active = next((rule for rule in rules if rule['valid_until'] is None), None)
    schedule = (Schedule.model_validate(active['schedule']) if isinstance(active['schedule'], dict) else Schedule.model_validate_json(active['schedule'])) if active else None
    current = recurrence.now()
    last = max((mark['marked_at'] for mark in marks if mark['status']=='completed' and not mark.get('deleted_at')), default=None)
    outstanding = None
    next_occurrence = None
    if schedule and not row.get('completed_at') and not row.get('archived_at'):
        today = current.astimezone(ZoneInfo(schedule.timezone)).date()
        marked_dates = {mark['occurrence_date'] for mark in marks if mark['rule_id']==active['id'] and not mark.get('deleted_at') and mark['occurrence_date']>=today.isoformat()}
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
            marked = any(mark['rule_id']==active['id'] and mark['occurrence_date']==day.isoformat() and not mark.get('deleted_at') for mark in marks)
            # Completing the latest occurrence never resurfaces an earlier miss.
            if not marked:
                outstanding = {'rule_id': active['id'], 'occurrence_date': day.isoformat(),
                    'scheduled_at': instant.isoformat() if schedule.scheduled_time else None,
                    'overdue': instant < current if schedule.scheduled_time else day < today}
            break
    return {'id': ident, 'kind': kind, 'title': row['title'], 'description': row['description'],
            'revision': row['revision'], 'paused': bool(row.get('paused', 0)),
            'schedule': ((row['schedule'] if isinstance(row['schedule'],dict) else json.loads(row['schedule'])) if kind == 'routine' and row['schedule'] else schedule.model_dump(mode='json') if schedule else None),
            'last_completed_at': last, 'elapsed_seconds': max(0, (current - datetime.fromisoformat(last)).total_seconds()) if last else None,
            'outstanding': outstanding, 'next_occurrence': next_occurrence,
            'completion_target': outstanding or (next_occurrence if kind == 'task' else None),
            'recent_completed_occurrences': [
                {**{key: mark[key] for key in ('id', 'rule_id', 'occurrence_date', 'marked_at')}, 'can_reopen': bool(active and mark['rule_id'] == active['id'] and not row.get('archived_at') and not row.get('completed_at'))}
                for mark in sorted((mark for mark in marks if mark['status'] == 'completed' and not mark.get('deleted_at')),
                                   key=lambda mark: (mark['marked_at'], mark['id']), reverse=True)[:20]] if kind == 'task' else [],
            'show_in_overview': bool(row.get('show_in_overview', 0))}



def history_state(kind, ident, rules, marks, lower, upper):
    current = recurrence.now()
    rows = []
    marks = [mark for mark in marks if not mark.get('deleted_at')]
    indexed = {(mark['rule_id'], mark['occurrence_date']): mark for mark in marks}
    for rule in rules:
        schedule = Schedule.model_validate(rule['schedule']) if isinstance(rule['schedule'],dict) else Schedule.model_validate_json(rule['schedule'])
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

