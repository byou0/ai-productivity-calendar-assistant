"""Original Quick Capture input and its associated editable items."""

from datetime import datetime, timezone

from backend.database import get_connection
from backend.repositories.items import insert_item
from backend.schemas import CaptureCreate, ItemCreate
from backend.organization import project


def create_capture(capture: CaptureCreate) -> dict:
    connection = get_connection()
    try:
        cursor = connection.execute(
            "INSERT INTO captures (text, created_at) VALUES (?, ?)",
            (capture.text, datetime.now(timezone.utc).isoformat()),
        )
        capture_id = cursor.lastrowid
        # Both writes commit together; neither survives a partial failure.
        item = insert_item(connection, ItemCreate(title=capture.text), capture_id)
        saved = dict(connection.execute(
            "SELECT * FROM captures WHERE id = ?", (capture_id,)
        ).fetchone())
        connection.commit()
        return {"capture": saved, "items": [item]}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_capture(capture_id: int) -> dict | None:
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT * FROM captures WHERE id = ?", (capture_id,)
        ).fetchone()
        if row is None:
            return None
        items = connection.execute(
            "SELECT * FROM items WHERE capture_id = ? ORDER BY id", (capture_id,)
        ).fetchall()
        return {"capture": dict(row), "items": [project(item) for item in items]}
    finally:
        connection.close()
