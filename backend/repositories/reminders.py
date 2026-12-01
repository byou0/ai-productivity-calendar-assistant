"""Exact reminder instructions, reconciled by the notification delivery service."""

from datetime import datetime, timezone
from uuid import uuid4

from backend.database import get_connection
from backend.schemas import ReminderCreate, ReminderUpdate


def list_reminders(item_id: int) -> list[dict] | None:
    connection = get_connection()
    try:
        if connection.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone() is None:
            return None
        return [dict(row) for row in connection.execute(
            "SELECT * FROM reminders WHERE item_id = ? ORDER BY id", (item_id,)
        )]
    finally:
        connection.close()


def create_reminder(item_id: int, reminder: ReminderCreate, connection=None) -> dict | None:
    owned = connection is None
    connection = connection or get_connection()
    try:
        if owned:
            connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone() is None:
            return None
        now = datetime.now(timezone.utc).isoformat()
        fields = reminder.model_dump(mode="json")
        fields.update(item_id=item_id, status="pending", created_at=now, updated_at=now, revision=uuid4().hex, legacy_unresolved=int(not reminder.timezone or (bool(reminder.remind_date) == bool(reminder.remind_at))))
        cursor = connection.execute(
            f"INSERT INTO reminders ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",
            tuple(fields.values()),
        )
        result = dict(connection.execute(
            "SELECT * FROM reminders WHERE id = ?", (cursor.lastrowid,)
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


def update_reminder(reminder_id: int, update: ReminderUpdate, connection=None) -> dict | None:
    owned = connection is None
    connection = connection or get_connection()
    try:
        if owned:
            connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        if row is None:
            return None
        existing = dict(row)
        changes = update.model_dump(exclude_unset=True, mode="json")
        expected = changes.pop("expected_revision", None)
        if expected is not None and expected != existing["revision"]:
            from backend.services.records import RecordConflict
            raise RecordConflict("This record changed. Reload it before saving.")
        if not changes:
            return existing
        status = changes.pop("status", existing["status"])
        fields = {key: existing[key] for key in ReminderCreate.model_fields}
        fields.update(changes)
        validated = ReminderCreate.model_validate(fields)
        fields = validated.model_dump(mode="json")
        fields.update(status=status, updated_at=datetime.now(timezone.utc).isoformat(), revision=uuid4().hex)
        assignments = ", ".join(f"{key} = ?" for key in fields)
        connection.execute(
            f"UPDATE reminders SET {assignments} WHERE id = ?", (*fields.values(), reminder_id)
        )
        result = dict(connection.execute(
            "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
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


def get_reminder(reminder_id: int) -> dict | None:
    connection = get_connection()
    try:
        row = connection.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        return dict(row) if row is not None else None
    finally:
        connection.close()


def delete_reminder(reminder_id: int, connection=None) -> bool:
    owned = connection is None
    connection = connection or get_connection()
    try:
        cursor = connection.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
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
