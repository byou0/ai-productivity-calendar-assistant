"""SQL operations for items and their lifecycle transitions."""

from uuid import uuid4

from backend.database import get_connection
from backend.schemas import ItemCreate, ItemUpdate
from backend.organization import project, select_items
from backend.services.item_lifecycle import task_return_section, create_fields, update_fields, TASK_SECTIONS

def insert_item(connection, item: ItemCreate, capture_id: int | None = None) -> dict:
    """Insert using the caller's transaction, allowing atomic Quick Capture."""
    fields = create_fields(item, capture_id)
    now = fields['created_at']
    # Column names come only from the validated, fixed schema and server fields.
    columns = ", ".join(fields)
    placeholders = ", ".join("?" for _ in fields)
    cursor = connection.execute(
        f"INSERT INTO items ({columns}) VALUES ({placeholders})", tuple(fields.values())
    )
    if item.recurrence_schedule:
        from backend.repositories.routines import version
        version(connection, 'task', cursor.lastrowid, item.recurrence_schedule, now)
    if item.notification and item.notification.enabled:
        from backend.notification_schemas import RuleCreate
        from backend.services.notifications import create_rule
        create_rule(RuleCreate(**item.notification.model_dump(mode='json'), source_kind='item', source_id=str(cursor.lastrowid),
            request_id=uuid4(), expected_revision=fields['revision']), connection)
    return dict(connection.execute(
        "SELECT * FROM items WHERE id = ?", (cursor.lastrowid,)
    ).fetchone())


def create_item(item: ItemCreate, connection=None) -> dict:
    """Insert one item and return its saved database row as a dictionary."""
    owned = connection is None
    connection = connection or get_connection()
    try:
        result = insert_item(connection, item)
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


def list_items(section: str | None = None, item_type: str | None = None,
               archived: bool = False, timezone_name=None) -> list[dict]:
    """Return saved items in a deterministic order; no rows means []."""
    connection = get_connection()
    try:
        clauses = ["archived_at IS NOT NULL" if archived else "archived_at IS NULL"]
        values = []
        for column, value in (("effective_section", section), ("type", item_type)):
            if value is not None:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = connection.execute(
            select_items(connection, timezone_name) + where + " ORDER BY created_at DESC, id DESC", values
        ).fetchall()
        return [project(row, timezone_name) for row in rows]
    finally:
        connection.close()


def update_item(item_id: int, update: ItemUpdate, connection=None, timezone_name=None) -> dict | None:
    """Validate the merged item and save its changes atomically."""
    owned = connection is None
    connection = connection or get_connection()
    try:
        # Reserve the write transaction before reading to avoid a stale merge.
        if owned:
            connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            return None
        existing = dict(row)
        changes = update.model_dump(exclude_unset=True, mode="json")
        recurring = connection.execute('SELECT id FROM recurrence_rules WHERE item_id=? AND valid_until IS NULL', (item_id,)).fetchone()
        if recurring and any(key.startswith('due_') and value is not None for key, value in changes.items()):
            from backend.services.records import RecordConflict
            raise RecordConflict('Recurrence controls the task deadline. Edit its recurrence schedule instead of setting an independent due date.')
        if recurring and (changes.get('completed') is True or changes.get('section') == 'cleared' or changes.get('type') == 'note'):
            from backend.services.records import RecordConflict
            raise RecordConflict('This task repeats. Complete its current occurrence in the task view, or remove recurrence before completing the parent or converting it to a note.')
        fields = update_fields(existing, update, project(existing, timezone_name, connection=connection))
        if fields is None:
            return existing
        assignments = ", ".join(f"{key} = ?" for key in fields)
        connection.execute(
            f"UPDATE items SET {assignments} WHERE id = ?", (*fields.values(), item_id)
        )
        result = dict(connection.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone())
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


def delete_item(item_id: int, connection=None) -> bool:
    """Delete an item, returning whether a record existed."""
    owned = connection is None
    connection = connection or get_connection()
    try:
        cursor = connection.execute("DELETE FROM items WHERE id = ?", (item_id,))
        if owned:
            connection.commit()
        return cursor.rowcount > 0
    except Exception:
        if owned:
            connection.rollback()
        raise
    finally:
        if owned:
            connection.close()


def get_item(item_id: int, timezone_name=None) -> dict | None:
    """Return a row, or None when the ID does not exist."""
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        return project(row, timezone_name, connection=connection) if row is not None else None
    finally:
        connection.close()


