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
    return {key: value.isoformat() if isinstance(value, (date, datetime)) else value for key, value in row.items() if key != 'owner_id'}


def view(row, timezone_name=None, context=None):
    result = wire(row)
    if result.pop('unsupported_recurrence', False):
        raise HTTPException(503, 'Recurring item projection is not migrated yet. Use the SQLite development app for that workflow.')
    # Explicit ordinary projection avoids the SQLite-backed recurrence lookup.
    result['recurrence_effective'] = False
    for field in ('due_date', 'due_at', 'due_window_start', 'due_window_end', 'due_text'):
        result['stored_' + field] = result.get(field)
    return project(result, timezone_name, context=context)


def insert(conn, user, item, capture_id=None):
    if item.recurrence_schedule or item.notification and item.notification.enabled:
        raise HTTPException(503, 'Recurrence and notification creation are not migrated yet. No item was created.')
    if capture_id is not None and not conn.execute('SELECT id FROM app.captures WHERE owner_id=%s AND id=%s', (user.id, capture_id)).fetchone():
        raise HTTPException(404, 'Capture not found')
    fields = create_fields(item, capture_id)
    fields['owner_id'] = user.id
    query = sql.SQL('INSERT INTO app.items ({}) VALUES ({}) RETURNING *').format(
        sql.SQL(',').join(map(sql.Identifier, fields)), sql.SQL(',').join(sql.Placeholder() for _ in fields))
    return conn.execute(query, tuple(fields.values())).fetchone()


def get(conn, user, ident, lock=False):
    query = '''SELECT i.*, EXISTS(SELECT 1 FROM app.recurrence_rules r WHERE r.owner_id=i.owner_id AND r.item_id=i.id AND r.valid_until IS NULL) AS unsupported_recurrence
               FROM app.items i WHERE i.owner_id=%s AND i.id=%s'''
    row = conn.execute(query + (' FOR UPDATE OF i' if lock else ''), (user.id, ident)).fetchone()
    if row is None:
        raise HTTPException(404, 'Item not found')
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
        projected = [view(row, timezone_name, clock) for row in rows]
        return [row for row in projected if (section is None or row['section'] == section) and (item_type is None or row['type'] == item_type)]


def update(pool, user, ident, data, timezone_name=None):
    with owned_transaction(pool, user) as conn:
        return update_in_transaction(conn, user, ident, data, timezone_name)


def update_in_transaction(conn, user, ident, data, timezone_name=None):
    """Shared manual/agent transition; caller owns the journal transaction."""
    row = get(conn, user, ident, lock=True)
    visible = view(row, timezone_name)
    fields = update_fields(wire(row), data, visible)
    if fields is None:
        return visible
    query = sql.SQL('UPDATE app.items SET {} WHERE owner_id=%s AND id=%s AND revision=%s RETURNING *').format(
        sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(key)) for key in fields))
    changed = conn.execute(query, (*fields.values(), user.id, ident, row['revision'])).fetchone()
    if changed is None:
        raise RecordConflict('This record changed. Reload it before saving.')
    return view(changed, timezone_name)


def delete(pool, user, ident, expected_revision=None):
    with owned_transaction(pool, user) as conn:
        row = get(conn, user, ident, lock=True)
        view(row)  # Do not silently cascade recurrence before that repository is migrated.
        if conn.execute('SELECT 1 FROM app.recurrence_rules WHERE owner_id=%s AND item_id=%s LIMIT 1', (user.id, ident)).fetchone():
            raise HTTPException(503, 'Deleting items with recurrence history is not migrated yet.')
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
        return {'capture': wire(row), 'items': [view(item) for item in rows]}
