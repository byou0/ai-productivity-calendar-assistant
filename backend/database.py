"""SQLite connection configuration and table initialization."""

from pathlib import Path
import sqlite3


# An absolute path keeps the same database when you run from another directory.
# *.sqlite3 is already excluded by the repository's .gitignore.
DATABASE_PATH = Path(__file__).resolve().parent / "productivity.sqlite3"


def get_connection() -> sqlite3.Connection:
    """Return a NEW configured connection; the caller must close it."""
    connection = sqlite3.connect(DATABASE_PATH)
    # Named columns are easier to turn into JSON than positional tuples.
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    return connection


def initialize_database() -> None:
    """Create tables and apply additive schema upgrades without deleting saved data."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS captures (
                id INTEGER PRIMARY KEY,
                text TEXT NOT NULL CHECK (length(trim(text)) > 0),
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL CHECK (length(trim(title)) > 0),
                description TEXT,
                type TEXT NOT NULL CHECK (type IN ('task', 'note')),
                section TEXT NOT NULL CHECK (
                    section IN ('inbox', 'in_focus', 'on_horizon', 'cleared')
                ),
                completed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CHECK (
                    (section = 'cleared' AND type = 'task' AND completed_at IS NOT NULL)
                    OR (section != 'cleared' AND completed_at IS NULL)
                )
            )
        """)
        # Upgrade the original items table in place. Only internal names enter SQL.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(items)")}
        additions = {
            "capture_id": "INTEGER REFERENCES captures(id)",
            "archived_at": "TEXT",
            "previous_section": "TEXT CHECK (previous_section IN ('inbox', 'in_focus', 'on_horizon'))",
            "due_date": "TEXT",
            "due_at": "TEXT",
            "due_window_start": "TEXT",
            "due_window_end": "TEXT",
            "due_text": "TEXT",
        }
        for name, definition in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE items ADD COLUMN {name} {definition}")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY,
                item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                remind_at TEXT,
                remind_date TEXT,
                remind_window_start TEXT,
                remind_window_end TEXT,
                remind_text TEXT,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'delivered', 'dismissed')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CHECK ((remind_window_start IS NULL) = (remind_window_end IS NULL)),
                CHECK (remind_window_start IS NULL OR remind_window_start <= remind_window_end),
                CHECK ((remind_at IS NOT NULL) + (remind_date IS NOT NULL)
                       + (remind_window_start IS NOT NULL) <= 1),
                CHECK (remind_at IS NOT NULL OR remind_date IS NOT NULL
                       OR remind_window_start IS NOT NULL OR coalesce(length(trim(remind_text)), 0) > 0)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reminders_item_id ON reminders(item_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_items_capture_id ON items(capture_id)")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
