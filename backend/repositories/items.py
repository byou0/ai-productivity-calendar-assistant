"""SQL operations for items and their lifecycle transitions."""

from datetime import datetime, timezone
from uuid import uuid4

from backend.database import get_connection
from backend.schemas import ItemCreate, ItemUpdate
from backend.organization import project, select_items


TASK_SECTIONS = ("in_focus", "on_horizon")


def task_return_section(item: dict) -> str:
    """Reopened tasks return to an organized task group, never automatically to Inbox."""
    if item["section"] in TASK_SECTIONS:
        return item["section"]
    if item["previous_section"] in TASK_SECTIONS:
        return item["previous_section"]
    return "in_focus"


def insert_item(connection, item: ItemCreate, capture_id: int | None = None) -> dict:
    """Insert using the caller's transaction, allowing atomic Quick Capture."""
    now = datetime.now(timezone.utc).isoformat()
    fields = item.model_dump(mode="json")
    fields.pop('recurrence_schedule', None)
    fields.pop('notification', None)
    if item.recurrence_schedule:
        from backend.recurrence import DUE_FIELDS
        fields.update({key: None for key in DUE_FIELDS})
    fields.update(
        completed_at=now if item.section == "cleared" else None,
        created_at=now, updated_at=now, capture_id=capture_id, revision=uuid4().hex,
        section_origin="explicit" if "section" in item.model_fields_set else "default",
        section_mode=item.section_mode or ('manual' if 'section' in item.model_fields_set else 'automatic'),
    )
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
        expected = changes.pop("expected_revision", None)
        if expected is not None and expected != existing["revision"]:
            from backend.services.records import RecordConflict
            raise RecordConflict("This record changed. Reload it before saving.")
        if not changes:
            return existing
        archived = changes.pop("archived", None)
        completed = changes.pop("completed", None)
        if changes.get('section_mode') == 'manual' and 'section' not in changes and not existing['completed_at']:
            # Pin the section the user sees, which may differ from the persisted base.
            changes['section'] = project(existing, timezone_name, connection=connection)['section']
        values = {key: existing[key] for key in ItemCreate.model_fields if key not in ('recurrence_schedule', 'notification')}
        values.update(changes)
        if completed is True:
            values["section"] = "cleared"
        elif completed is False and "section" not in changes and existing["section"] == "cleared":
            values["section"] = task_return_section(existing)
        # Field-level validation alone cannot detect conflicts with saved fields.
        validated = ItemCreate.model_validate(values)
        now = datetime.now(timezone.utc).isoformat()
        completed_at = (
            (existing["completed_at"] or now) if validated.section == "cleared" else None
        )
        fields = validated.model_dump(mode="json")
        fields.pop('recurrence_schedule', None)
        fields.pop('notification', None)
        fields.update(completed_at=completed_at, updated_at=now, revision=uuid4().hex)
        if "section" in changes:
            fields["section_origin"] = "explicit"
            if changes['section'] != 'cleared' and 'section_mode' not in changes:
                fields['section_mode'] = 'manual'
        if existing["section"] != "cleared" and validated.section == "cleared":
            fields["previous_section"] = task_return_section(project(existing, timezone_name, connection=connection))
        elif existing["section"] in TASK_SECTIONS and validated.section == "inbox":
            # Keep the last organized group even if an item is temporarily moved to Inbox.
            fields["previous_section"] = existing["section"]
        if archived is not None:
            fields["archived_at"] = (existing["archived_at"] or now) if archived else None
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


