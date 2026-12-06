"""Owner-scoped PostgreSQL Items/Captures repository reference implementation."""
from datetime import date, datetime, timezone
from psycopg import sql
from fastapi import HTTPException
from backend.schemas import ItemCreate
from backend.organization import project, organization_context
from backend.services.item_lifecycle import update_fields, create_fields
from backend.services.records import RecordConflict
from backend.postgres.database import owned_transaction


def wire(row):
    return {key: value.isoformat() if isinstance(value, (date, datetime)) else value for key, value in row.items() if key not in ('owner_id','_recurrence')}


def view(row, timezone_name=None, context=None):
    result = wire(row)
    result.pop('unsupported_recurrence', None)
    from backend.recurrence import DUE_FIELDS
    from backend.organization import occurrence_due
    state = row.get('_recurrence')
    active = bool(state and state['schedule'])
    result['recurrence_effective'] = active
    for field in DUE_FIELDS:
        result['stored_'+field] = result.get(field)
    if active:
        result.update(occurrence_due(state))
    result['recurrence'] = state if active else None
    return project(result, timezone_name, context=context)


def insert(conn, user, item, capture_id=None):
    if capture_id is not None and not conn.execute('SELECT id FROM app.captures WHERE owner_id=%s AND id=%s', (user.id, capture_id)).fetchone():
        raise HTTPException(404, 'Capture not found')
    fields = create_fields(item, capture_id)
    fields['owner_id'] = user.id
    query = sql.SQL('INSERT INTO app.items ({}) VALUES ({}) RETURNING *').format(
        sql.SQL(',').join(map(sql.Identifier, fields)), sql.SQL(',').join(sql.Placeholder() for _ in fields))
    row = conn.execute(query, tuple(fields.values())).fetchone()
    if item.recurrence_schedule:
        from backend.postgres import scheduling
        scheduling.version(conn,user,'task',row['id'],item.recurrence_schedule,datetime.now(timezone.utc))
    saved=get(conn,user,row['id'])
    if item.notification and item.notification.enabled:
        from backend.postgres.notifications import create as create_rule
        from backend.notification_schemas import RuleCreate
        from uuid import uuid4
        create_rule(conn,user,RuleCreate(**item.notification.model_dump(),source_kind='item',source_id=str(row['id']),expected_revision=row['revision'],request_id=uuid4()))
    return saved


def get(conn, user, ident, lock=False):
    query = '''SELECT i.*, EXISTS(SELECT 1 FROM app.recurrence_rules r WHERE r.owner_id=i.owner_id AND r.item_id=i.id AND r.valid_until IS NULL) AS unsupported_recurrence
               FROM app.items i WHERE i.owner_id=%s AND i.id=%s'''
    row = conn.execute(query + (' FOR UPDATE OF i' if lock else ''), (user.id, ident)).fetchone()
    if row is None:
        raise HTTPException(404, 'Item not found')
    if row.pop('unsupported_recurrence',False):
        from backend.postgres import scheduling
        row['_recurrence'] = scheduling.describe(conn,user,'task',ident)
    return row


def create(pool, user, item, timezone_name=None):
    with owned_transaction(pool, user) as conn:
        return view(insert(conn, user, item), timezone_name)


def retrieve(pool, user, ident, timezone_name=None):
    with owned_transaction(pool, user) as conn:
        return view(get(conn, user, ident), timezone_name)


def listing(pool, user, section=None, item_type=None, archived=False, timezone_name=None):
    with owned_transaction(pool, user) as conn:
        rows = conn.execute('''SELECT i.*, EXISTS(SELECT 1 FROM app.recurrence_rules r WHERE r.owner_id=i.owner_id AND r.item_id=i.id AND r.valid_until IS NULL) AS unsupported_recurrence
            FROM app.items i WHERE i.owner_id=%s AND (i.archived_at IS NOT NULL)=%s ORDER BY i.created_at DESC,i.id DESC''', (user.id, archived)).fetchall()
        clock = organization_context(timezone_name)
        projected = [view(get(conn,user,row['id']) if row.get('unsupported_recurrence') else row, timezone_name, clock) for row in rows]
        return [row for row in projected if (section is None or row['section'] == section) and (item_type is None or row['type'] == item_type)]


def update(pool, user, ident, data, timezone_name=None):
    with owned_transaction(pool, user) as conn:
        return update_in_transaction(conn, user, ident, data, timezone_name)


def update_in_transaction(conn, user, ident, data, timezone_name=None):
    """Shared manual/agent transition; caller owns the journal transaction."""
    row = get(conn, user, ident, lock=True)
    visible = view(row, timezone_name)
    if row.get('_recurrence'):
        from backend.recurrence import DUE_FIELDS
        from backend.recurrence_schemas import OccurrenceAction
        from backend.postgres import scheduling
        from uuid import uuid4
        changes = data.model_dump(exclude_unset=True,mode='json')
        if any(field in changes for field in DUE_FIELDS):
            raise RecordConflict('Edit the recurrence schedule instead of an independent deadline.')
        if changes.get('type')=='note': raise RecordConflict('Remove recurrence before converting to a note.')
        if changes.get('completed') is True or changes.get('section')=='cleared':
            if not data.expected_revision: raise RecordConflict('A current revision is required to complete a recurring occurrence.')
            if data.expected_revision and data.expected_revision!=row['revision']: raise RecordConflict('This record changed. Reload before marking.')
            selected = row['_recurrence']['completion_target']
            if not selected: raise RecordConflict('No occurrence is available.')
            scheduling.mark(conn,user,'task',ident,OccurrenceAction(request_id=uuid4().hex,expected_revision=row['revision'],rule_id=selected['rule_id'],occurrence_date=selected['occurrence_date']))
            return view(get(conn,user,ident),timezone_name)
    fields = update_fields(wire(row), data, visible)
    if fields is None:
        return visible
    query = sql.SQL('UPDATE app.items SET {} WHERE owner_id=%s AND id=%s AND revision=%s RETURNING *').format(
        sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(key)) for key in fields))
    changed = conn.execute(query, (*fields.values(), user.id, ident, row['revision'])).fetchone()
    if changed is None:
        raise RecordConflict('This record changed. Reload it before saving.')
    return view(get(conn,user,ident), timezone_name)


def delete(pool, user, ident, expected_revision=None):
    with owned_transaction(pool, user) as conn:
        row = get(conn, user, ident, lock=True)
        view(row)  # Do not silently cascade recurrence before that repository is migrated.
        if expected_revision is not None and row['revision'] != expected_revision:
            raise RecordConflict('This record changed. Reload it before deleting.')
        conn.execute('DELETE FROM app.items WHERE owner_id=%s AND id=%s AND revision=%s', (user.id, ident, row['revision']))


def create_capture(pool, user, capture):
    with owned_transaction(pool, user) as conn:
        row = conn.execute('INSERT INTO app.captures(owner_id,text,created_at) VALUES(%s,%s,%s) RETURNING *',
            (user.id, capture.text, datetime.now(timezone.utc))).fetchone()
        item = insert(conn, user, ItemCreate(title=capture.text), row['id'])
        return {'capture': wire(row), 'items': [view(item)]}


def get_capture(pool, user, ident):
    with owned_transaction(pool, user) as conn:
        row = conn.execute('SELECT * FROM app.captures WHERE owner_id=%s AND id=%s', (user.id, ident)).fetchone()
        if row is None:
            raise HTTPException(404, 'Capture not found')
        rows = conn.execute('''SELECT i.*, EXISTS(SELECT 1 FROM app.recurrence_rules r WHERE r.owner_id=i.owner_id AND r.item_id=i.id AND r.valid_until IS NULL) AS unsupported_recurrence
            FROM app.items i WHERE owner_id=%s AND capture_id=%s ORDER BY id''', (user.id, ident)).fetchall()
        return {'capture': wire(row), 'items': [view(get(conn,user,item['id'])) for item in rows]}
