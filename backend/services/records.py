"""Shared manual/agent mutations using the existing repository business rules."""

from contextlib import closing

from backend.database import get_connection
from backend.repositories import items, reminders
from backend.schemas import ItemCreate, ItemUpdate, ReminderUpdate, ScheduledReminderCreate
from backend.organization import project


class RecordConflict(ValueError):
    pass


class DueConflict(RecordConflict):
    pass


class RecordNotFound(ValueError):
    pass


def snapshot(connection, kind, record_id, timezone_name=None):
    table = {'item': 'items', 'reminder': 'reminders'}[kind]
    row = connection.execute(f'SELECT * FROM {table} WHERE id = ?', (record_id,)).fetchone()
    return project(row, timezone_name, connection=connection) if row and kind == 'item' else dict(row) if row else None


def mutate(connection, operation, data, record_id=None, expected_revision=None,
           section_origin='explicit', capture_id=None, classification_reason='none', timezone_name=None):
    kind = 'reminder' if operation.endswith('reminder') else 'item'
    before = snapshot(connection, kind, record_id, timezone_name) if record_id else None
    if operation.startswith(('update_', 'delete_')):
        if before is None:
            raise RecordNotFound('The record no longer exists.')
        if expected_revision is not None and before['revision'] != expected_revision:
            raise RecordConflict('This record changed. Retrieve it again before applying this action.')
    if operation == 'create_item':
        after = items.insert_item(connection, ItemCreate.model_validate(data), capture_id)
    elif operation == 'update_item':
        changes = dict(data)
        changes.pop('expected_revision', None)
        if section_origin != 'explicit':
            changes.pop('section_mode', None)
        if 'section' in changes and section_origin != 'explicit' and before['section_mode'] == 'manual':
            changes.pop('section')
        if 'section' in changes and section_origin != 'explicit' and classification_reason != 'urgency' and not any(key.startswith('due_') for key in changes):
            changes.pop('section')
        after = items.update_item(record_id, ItemUpdate.model_validate(changes), connection, timezone_name)
    elif operation == 'delete_item':
        items.delete_item(record_id, connection)
        after = None
    elif operation == 'create_reminder':
        fields = dict(data)
        parent = fields.pop('item_id')
        if snapshot(connection, 'item', parent) is None:
            raise RecordNotFound('The reminder needs an existing parent item.')
        after = reminders.create_reminder(parent, ScheduledReminderCreate.model_validate(fields), connection)
    elif operation == 'update_reminder':
        changes = dict(data)
        changes.pop('expected_revision', None)
        schedule_keys = {'remind_date', 'remind_at', 'remind_window_start', 'remind_window_end', 'timezone', 'remind_text'}
        if schedule_keys.intersection(changes):
            merged = {key: before[key] for key in ScheduledReminderCreate.model_fields}
            merged.update({key: value for key, value in changes.items() if key in merged})
            ScheduledReminderCreate.model_validate(merged)
        elif before['legacy_unresolved'] and changes.get('status') == 'pending':
            raise RecordConflict('Resolve the legacy reminder schedule and timezone before restoring it.')
        after = reminders.update_reminder(record_id, ReminderUpdate.model_validate(changes), connection)
    elif operation == 'delete_reminder':
        reminders.delete_reminder(record_id, connection)
        after = None
    else:
        raise ValueError('Unsupported mutation')
    if after is not None and kind == 'item' and ('section' in data or operation == 'create_item'):
        origin = section_origin if not before or before['section_origin'] != 'explicit' or section_origin == 'explicit' else 'explicit'
        connection.execute('UPDATE items SET section_origin=? WHERE id=?', (origin, after['id']))
        if section_origin != 'explicit' and (operation == 'create_item' or before['section_mode'] != 'manual'):
            connection.execute("UPDATE items SET section_mode='automatic' WHERE id=?", (after['id'],))
        after = snapshot(connection, kind, after['id'], timezone_name)
    if after is not None and kind == 'reminder':
        unresolved = not (bool(after['remind_date']) ^ bool(after['remind_at'])) or not after['timezone']
        connection.execute('UPDATE reminders SET legacy_unresolved=? WHERE id=?', (int(unresolved), after['id']))
        after = snapshot(connection, kind, after['id'])
    return before, project(after, timezone_name, connection=connection) if after is not None and kind == 'item' else after


def manual(operation, data=None, record_id=None, timezone_name=None):
    values = data or {}
    from backend.preferences import current
    pref=current.get() or {}
    if operation == 'create_item' and values.get('type') == 'task' and 'section' not in values and pref:
        placement=pref.get('default_placement','automatic')
        values={**values,'section':'in_focus' if placement=='automatic' else placement,'section_mode':'automatic' if placement=='automatic' else 'manual'}
    expected = values.get('expected_revision')
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        origin = 'explicit' if 'section' in values or 'section_mode' in values else 'default'
        return mutate(connection, operation, values, record_id, expected, section_origin=origin, timezone_name=timezone_name)[1]
