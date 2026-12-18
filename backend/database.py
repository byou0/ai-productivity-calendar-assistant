"""SQLite connection configuration and table initialization."""

from pathlib import Path
import sqlite3
import os
from dotenv import load_dotenv


# An absolute path keeps the same database when you run from another directory.
# *.sqlite3 is already excluded by the repository's .gitignore.
load_dotenv(Path(__file__).resolve().parents[1] / '.env', override=False)
_configured_path = os.getenv('SQLITE_DATABASE_PATH')
DATABASE_PATH = Path(_configured_path).expanduser() if _configured_path else Path(__file__).resolve().parent / 'productivity.sqlite3'
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = Path(__file__).resolve().parents[1] / DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    """Return a NEW configured connection; the caller must close it."""
    if os.getenv('DATABASE_URL', '').strip():
        raise RuntimeError('This repository is SQLite-only. Use the owner-scoped PostgreSQL implementation; fallback is disabled.')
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
        conn.execute("CREATE TABLE IF NOT EXISTS user_preferences(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)")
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
            "priority": "TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low','normal','high','urgent'))",
            "capture_id": "INTEGER REFERENCES captures(id)",
            "archived_at": "TEXT",
            "previous_section": "TEXT CHECK (previous_section IN ('inbox', 'in_focus', 'on_horizon'))",
            "due_date": "TEXT",
            "due_at": "TEXT",
            "due_window_start": "TEXT",
            "due_window_end": "TEXT",
            "due_text": "TEXT",
            "revision": "TEXT",
            "section_origin": "TEXT NOT NULL DEFAULT 'explicit'",
            "section_mode": "TEXT NOT NULL DEFAULT 'automatic' CHECK (section_mode IN ('automatic','manual'))",
        }
        for name, definition in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE items ADD COLUMN {name} {definition}")
        if 'section_mode' not in columns:
            # Unknown/legacy origins were already migrated to explicit. Preserve intentional placement.
            conn.execute("UPDATE items SET section_mode='manual' WHERE section_origin='explicit'")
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
        reminder_columns = {row['name'] for row in conn.execute('PRAGMA table_info(reminders)')}
        for name, definition in {'revision': 'TEXT', 'timezone': 'TEXT',
                                 'legacy_unresolved': 'INTEGER NOT NULL DEFAULT 1'}.items():
            if name not in reminder_columns:
                conn.execute(f'ALTER TABLE reminders ADD COLUMN {name} {definition}')
        for table in ('items', 'reminders'):
            conn.execute(f'UPDATE {table} SET revision=lower(hex(randomblob(16))) WHERE revision IS NULL')
        # Legacy rows remain readable; resolved/new schedules also have a DB guard.
        for event in ('INSERT', 'UPDATE'):
            conn.execute(f'''CREATE TRIGGER IF NOT EXISTS strict_reminder_{event.lower()}
                BEFORE {event} ON reminders WHEN NEW.legacy_unresolved=0 AND (
                    (NEW.remind_date IS NOT NULL) + (NEW.remind_at IS NOT NULL) != 1
                    OR NEW.remind_window_start IS NOT NULL OR NEW.remind_window_end IS NOT NULL
                    OR NEW.timezone IS NULL OR length(trim(NEW.timezone))=0)
                BEGIN SELECT RAISE(ABORT, 'Resolved reminders require a date or exact time and timezone'); END''')
        conn.execute("""UPDATE reminders SET legacy_unresolved = 1 WHERE remind_window_start IS NOT NULL
                        OR (remind_date IS NULL AND remind_at IS NULL) OR timezone IS NULL""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_items_capture_id ON items(capture_id)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conversation_columns = {row['name'] for row in conn.execute('PRAGMA table_info(conversations)')}
        if 'is_temporary' not in conversation_columns:
            conn.execute('ALTER TABLE conversations ADD COLUMN is_temporary INTEGER NOT NULL DEFAULT 0 CHECK (is_temporary IN (0,1))')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_conversations_history ON conversations(is_temporary,updated_at)')
        # Existing captures are protected from automatic deletion, including on upgrade.
        for name, definition in {
            'last_user_activity_at': 'TEXT', 'retired_at': 'TEXT',
            'history_deleted_at': 'TEXT', 'temporary_managed': 'INTEGER NOT NULL DEFAULT 0',
        }.items():
            if name not in conversation_columns:
                conn.execute(f'ALTER TABLE conversations ADD COLUMN {name} {definition}')
        conn.execute("CREATE INDEX IF NOT EXISTS idx_temporary_cleanup ON conversations(temporary_managed,is_temporary,history_deleted_at,last_user_activity_at)")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_turns (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                client_message_id TEXT NOT NULL,
                user_message_id TEXT NOT NULL,
                assistant_message_id TEXT NOT NULL,
                timezone TEXT NOT NULL,
                source TEXT NOT NULL CHECK (source IN ('chat', 'quick_capture')),
                status TEXT NOT NULL CHECK (status IN ('processing', 'succeeded', 'failed')),
                attempt INTEGER NOT NULL DEFAULT 1,
                lease_expires_at TEXT,
                created_at TEXT NOT NULL,
                UNIQUE (conversation_id, client_message_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT NOT NULL UNIQUE,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                text TEXT NOT NULL,
                envelope TEXT,
                created_at TEXT NOT NULL,
                UNIQUE (turn_id, role)
            )
        """)
        conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_active_turn
                        ON chat_turns(conversation_id) WHERE status = 'processing'""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_retry_requests (
                turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
                request_id TEXT NOT NULL,
                PRIMARY KEY (turn_id, request_id)
            )
        """)
        conn.execute("""CREATE INDEX IF NOT EXISTS idx_chat_messages_conversation
                        ON chat_messages(conversation_id, sequence)""")
        turn_columns = {row['name'] for row in conn.execute('PRAGMA table_info(chat_turns)')}
        for name, definition in {'selection_json': 'TEXT', 'source_capture_id': 'INTEGER REFERENCES captures(id)',
                                 'plan_locked': 'INTEGER NOT NULL DEFAULT 0', 'superseded_by': 'TEXT'}.items():
            if name not in turn_columns:
                conn.execute(f'ALTER TABLE chat_turns ADD COLUMN {name} {definition}')
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_tool_executions (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT NOT NULL UNIQUE,
                turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
                attempt INTEGER NOT NULL,
                call_id TEXT NOT NULL,
                name TEXT NOT NULL,
                arguments TEXT NOT NULL,
                result TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (turn_id, attempt, call_id)
            )
        """)
        conn.execute('''CREATE TABLE IF NOT EXISTS agent_actions (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
            turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
            action_key TEXT NOT NULL, operation TEXT NOT NULL, arguments TEXT NOT NULL,
            attempt INTEGER NOT NULL, status TEXT NOT NULL, result TEXT,
            created_at TEXT NOT NULL, UNIQUE(turn_id, action_key))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS agent_interactions (
            id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
            kind TEXT NOT NULL, status TEXT NOT NULL, question TEXT NOT NULL, payload TEXT NOT NULL,
            created_at TEXT NOT NULL, expires_at TEXT, resolved_by TEXT)''')
        action_columns = {row['name'] for row in conn.execute('PRAGMA table_info(agent_actions)')}
        for name in ('undo_at', 'undo_expected_revision', 'external_lease_until', 'undo_started_at'):
            if name not in action_columns:
                conn.execute(f'ALTER TABLE agent_actions ADD COLUMN {name} TEXT')
        conn.execute('''CREATE TABLE IF NOT EXISTS chat_edits (
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            request_id TEXT NOT NULL, original_message_id TEXT NOT NULL, original_turn_id TEXT NOT NULL,
            replacement_turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
            text TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(conversation_id,request_id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS agent_undo_requests (
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            request_id TEXT NOT NULL, target TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(conversation_id,request_id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS ai_turn_usage (
            turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
            attempt INTEGER NOT NULL, created_at TEXT NOT NULL, metrics TEXT NOT NULL,
            PRIMARY KEY(turn_id,attempt))''')
        for table in ('ai_request_usage', 'ai_tool_usage'):
            conn.execute(f'''CREATE TABLE IF NOT EXISTS {table} (
                id TEXT PRIMARY KEY, turn_id TEXT NOT NULL REFERENCES chat_turns(id) ON DELETE CASCADE,
                attempt INTEGER NOT NULL, metrics TEXT NOT NULL)''')
            conn.execute(f'CREATE INDEX IF NOT EXISTS idx_{table}_turn ON {table}(turn_id,attempt)')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_interactions_conversation_status ON agent_interactions(conversation_id,status,created_at)')
        from backend.repositories.calendar import initialize as initialize_calendar
        initialize_calendar(conn)
        from backend.repositories.routines import initialize as initialize_routines
        initialize_routines(conn)
        from backend.repositories.notifications import initialize as initialize_notifications
        initialize_notifications(conn)
        from backend.repositories.daily_brief import initialize as initialize_daily_briefs
        initialize_daily_briefs(conn)
        conn.execute("""UPDATE conversations SET last_user_activity_at=coalesce(
            (SELECT max(created_at) FROM chat_messages WHERE conversation_id=conversations.id AND role='user'),created_at)
            WHERE last_user_activity_at IS NULL""")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
