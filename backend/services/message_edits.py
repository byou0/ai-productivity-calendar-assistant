"""Latest-message replacement with immutable superseded audit history."""

from contextlib import closing
from backend.database import get_connection
from backend.chat_schemas import MessageCreate
from backend.repositories import conversations as repo


def claim(conversation_id, message_id, edit):
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        repo.require_conversation(connection, conversation_id)
        saved = connection.execute('SELECT * FROM chat_edits WHERE conversation_id=? AND request_id=?', (conversation_id, str(edit.request_id))).fetchone()
        if saved:
            if saved['original_message_id'] != message_id or saved['text'] != edit.text:
                raise repo.ChatConflict('edit_key_conflict', 'This edit request ID belongs to a different correction.')
            return dict(connection.execute('SELECT * FROM chat_turns WHERE id=?', (saved['replacement_turn_id'],)).fetchone()), False
        if connection.execute("SELECT 1 FROM chat_turns WHERE conversation_id=? AND status='processing'", (conversation_id,)).fetchone():
            raise repo.ChatConflict('conversation_busy', 'Wait for the current response before editing.')
        latest = connection.execute('''SELECT t.* FROM chat_turns t JOIN chat_messages m ON m.id=t.user_message_id
            WHERE t.conversation_id=? AND t.superseded_by IS NULL ORDER BY m.sequence DESC LIMIT 1''', (conversation_id,)).fetchone()
        if not latest or latest['user_message_id'] != message_id or latest['attempt'] != edit.expected_attempt:
            raise repo.ChatConflict('stale_edit', 'Only the latest completed user message can be edited. Reload the conversation.')
        unsafe = connection.execute("""SELECT 1 FROM agent_actions WHERE (turn_id=? OR turn_id IN
            (SELECT turn_id FROM agent_interactions WHERE resolved_by=?)) AND
            ((status='succeeded' AND undo_at IS NULL) OR status IN ('ready','executing')
             OR (operation LIKE '%calendar_event' AND status='failed' AND json_extract(result,'$.error.retryable')=1))""", (latest['id'], latest['user_message_id'])).fetchone()
        if unsafe:
            raise repo.ChatConflict('edit_requires_undo', 'Editing does not reverse saved changes. Undo the affected workspace actions first, or send a correction as a new message. Calendar changes require explicit updates.')
        connection.execute("UPDATE agent_interactions SET status='cancelled' WHERE turn_id=? AND status='pending'", (latest['id'],))
        connection.execute("UPDATE agent_actions SET status='cancelled' WHERE turn_id=? AND status IN ('planned','pending_confirmation')", (latest['id'],))
        turn = repo.insert_submission(connection, conversation_id, MessageCreate(client_message_id=edit.request_id,
            text=edit.text, timezone=latest['timezone'], source=latest['source']))
        connection.execute('UPDATE chat_turns SET superseded_by=? WHERE id=?', (turn['id'], latest['id']))
        connection.execute('INSERT INTO chat_edits VALUES (?,?,?,?,?,?,?)',
            (conversation_id, str(edit.request_id), message_id, latest['id'], turn['id'], edit.text, repo.now()))
        return turn, True
