"""Reminder storage only; notification scheduling and delivery are deferred."""

from datetime import datetime, timezone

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


def create_reminder(item_id: int, reminder: ReminderCreate) -> dict | None:
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone() is None:
            return None
        now = datetime.now(timezone.utc).isoformat()
        fields = reminder.model_dump(mode="json")
        fields.update(item_id=item_id, status="pending", created_at=now, updated_at=now)
        cursor = connection.execute(
            f"INSERT INTO reminders ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",
            tuple(fields.values()),
        )
        result = dict(connection.execute(
            "SELECT * FROM reminders WHERE id = ?", (cursor.lastrowid,)
        ).fetchone())
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_reminder(reminder_id: int, update: ReminderUpdate) -> dict | None:
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        if row is None:
            return None
        existing = dict(row)
        changes = update.model_dump(exclude_unset=True, mode="json")
        if not changes:
            return existing
        status = changes.pop("status", existing["status"])
        fields = {key: existing[key] for key in ReminderCreate.model_fields}
        fields.update(changes)
        validated = ReminderCreate.model_validate(fields)
        fields = validated.model_dump(mode="json")
        fields.update(status=status, updated_at=datetime.now(timezone.utc).isoformat())
        assignments = ", ".join(f"{key} = ?" for key in fields)
        connection.execute(
            f"UPDATE reminders SET {assignments} WHERE id = ?", (*fields.values(), reminder_id)
        )
        result = dict(connection.execute(
            "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
        ).fetchone())
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_reminder(reminder_id: int) -> bool:
    connection = get_connection()
    try:
        cursor = connection.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        connection.commit()
        return cursor.rowcount > 0
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
