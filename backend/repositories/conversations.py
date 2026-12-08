"""Durable conversations, single-flight submissions, and explicit retry claims."""

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from backend.database import get_connection
from backend.chat_schemas import AssistantTurn, ErrorBlock


LEASE_SECONDS = 180


class ChatNotFound(Exception):
    pass


class ChatConflict(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def error_envelope(turn, code, message, retryable=True):
    return AssistantTurn(
        conversation_id=turn["conversation_id"], turn_id=turn["id"],
        message_id=turn["assistant_message_id"],
        blocks=[ErrorBlock(code=code, message=message, retryable=retryable)],
    ).model_dump(mode="json")


def expire_turns(connection, conversation_id):
    expired = connection.execute(
        """SELECT * FROM chat_turns WHERE conversation_id = ?
           AND status = 'processing' AND lease_expires_at < ?""", (conversation_id, now())
    ).fetchall()
    for turn in expired:
        envelope = error_envelope(turn, "interrupted", "The reply was interrupted. Your message is saved; you can retry it.")
        from backend.services.actions import blocks
        envelope['blocks'].extend(blocks(dict(turn), connection))
        connection.execute("UPDATE chat_turns SET status = 'failed', lease_expires_at = NULL WHERE id = ?", (turn["id"],))
        connection.execute("UPDATE chat_messages SET envelope = ? WHERE id = ?", (json.dumps(envelope), turn["assistant_message_id"]))


def require_conversation(connection, conversation_id, allow_processing=False):
    row = connection.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    if row is None:
        raise ChatNotFound("Conversation not found")
    from backend.services.conversation_lifecycle import ended, MESSAGE
    if ended(row, now()):
        processing = connection.execute("SELECT 1 FROM chat_turns WHERE conversation_id=? AND status='processing' AND lease_expires_at>=?", (conversation_id, now())).fetchone()
        if not (allow_processing and processing and not row['retired_at']):
            raise ChatConflict('conversation_expired', MESSAGE)
    return dict(row)


def expire_interactions(connection, conversation_id):
    for expired in connection.execute("SELECT * FROM agent_interactions WHERE conversation_id=? AND status='pending' AND expires_at<?", (conversation_id, now())).fetchall():
        connection.execute("UPDATE agent_interactions SET status='expired' WHERE id=?", (expired['id'],))
        for identifier in json.loads(expired['payload']).get('action_ids', []):
            connection.execute("UPDATE agent_actions SET status='cancelled' WHERE id=? AND status='pending_confirmation'", (identifier,))


def recover_responses(connection, conversation_id):
    """Repair legacy empty-text questions and expose safe retry without replaying tools."""
    from backend.services.actions import blocks
    expire_interactions(connection, conversation_id)
    for saved in connection.execute("SELECT * FROM chat_turns WHERE conversation_id=? AND status='failed' AND superseded_by IS NULL", (conversation_id,)).fetchall():
        turn = dict(saved)
        message = connection.execute('SELECT envelope FROM chat_messages WHERE id=?', (turn['assistant_message_id'],)).fetchone()
        envelope = json.loads(message['envelope'] or '{}')
        errors = [block for block in envelope.get('blocks', []) if block['type'] == 'error']
        pending = connection.execute("SELECT * FROM agent_interactions WHERE turn_id=? AND status='pending' AND (expires_at IS NULL OR expires_at>=?)", (turn['id'], now())).fetchall()
        if pending and errors and all(error['code'] == 'empty_response' for error in errors):
            envelope['blocks'] = [block for block in blocks(turn, connection) if block['type'] != 'interaction' or block['status'] == 'pending']
            connection.execute("UPDATE chat_turns SET status='succeeded' WHERE id=?", (turn['id'],))
            connection.execute('UPDATE chat_messages SET text=?,envelope=? WHERE id=?', (pending[0]['question'], json.dumps(envelope), turn['assistant_message_id']))
            continue
        for error in errors:
            if error['code'] == 'tool_limit':
                error.update(retryable=True, message='The tool budget was reached. Retry this saved reply in the same conversation; completed actions will not repeat.')
        if pending:
            connection.execute("UPDATE agent_interactions SET status='cancelled' WHERE turn_id=? AND status='pending'", (turn['id'],))
            connection.execute("UPDATE agent_actions SET status='cancelled' WHERE turn_id=? AND status='pending_confirmation'", (turn['id'],))
            envelope['blocks'] = [block for block in envelope['blocks'] if block['type'] not in ('interaction', 'action_result')] + blocks(turn, connection)
        connection.execute('UPDATE chat_messages SET envelope=? WHERE id=?', (json.dumps(envelope), turn['assistant_message_id']))


def create_conversation(conversation_id, is_temporary=False):
    with closing(get_connection()) as connection, connection:
        timestamp = now()
        connection.execute(
            "INSERT OR IGNORE INTO conversations (id, title, created_at, updated_at, is_temporary,last_user_activity_at,temporary_managed) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (conversation_id, "New conversation", timestamp, timestamp, int(is_temporary), timestamp, int(is_temporary)),
        )
        return require_conversation(connection, conversation_id)


def list_conversations():
    with closing(get_connection()) as connection:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM conversations WHERE is_temporary=0 ORDER BY updated_at DESC, id DESC"
        )]


def promote_conversation(conversation_id):
    """Promote in place, including during processing; messages/actions are never replayed."""
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        require_conversation(connection, conversation_id)
        connection.execute('UPDATE conversations SET is_temporary=0 WHERE id=?', (conversation_id,))
        return require_conversation(connection, conversation_id)


def delete_conversation(conversation_id):
    """Manual deletion; cascades only Chat history, retries, and read metadata."""
    with closing(get_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        expire_turns(connection, conversation_id)
        active = connection.execute(
            "SELECT 1 FROM chat_turns WHERE conversation_id = ? AND status = 'processing'",
            (conversation_id,),
        ).fetchone()
        if active:
            raise ChatConflict("conversation_busy", "Wait for the current reply to finish before deleting this chat.")
        if connection.execute('''SELECT 1 FROM agent_actions a JOIN chat_turns t ON t.id=a.turn_id
            WHERE t.conversation_id=? AND a.undo_started_at>=? AND a.undo_at IS NULL''',
            (conversation_id, (datetime.now(timezone.utc) - timedelta(seconds=LEASE_SECONDS)).isoformat())).fetchone():
            raise ChatConflict('undo_incomplete', 'Calendar Undo is in progress. Retry Undo, or wait for its processing window before deleting this chat.')
        connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))


def message_record(row, connection=None):
    result = dict(row)
    result["envelope"] = json.loads(result["envelope"]) if result["envelope"] else None
    if connection is not None and result['envelope']:
        from backend.services.actions import action_block, interaction_block
        projected = []
        for block in result['envelope']['blocks']:
            if block['type'] == 'interaction':
                current = connection.execute('SELECT * FROM agent_interactions WHERE id=?', (block['interaction_id'],)).fetchone()
                if current:
                    # Older envelopes copied resolved questions into the answering
                    # turn. Project each clarification only in its owning message.
                    if current['kind'] == 'clarification' and current['turn_id'] != result['turn_id']:
                        continue
                    block = interaction_block(current)
            elif block['type'] == 'action_result':
                current = connection.execute('SELECT * FROM agent_actions WHERE id=?', (block['action_id'],)).fetchone()
                if current:
                    block = action_block(dict(current))
            projected.append(block)
        result['envelope']['blocks'] = projected
    return result


MESSAGE_SELECT = """SELECT m.id, m.turn_id, m.role, m.text, m.envelope, m.created_at,
                           t.status, t.attempt, t.client_message_id FROM chat_messages m
                    JOIN chat_turns t ON t.id = m.turn_id"""


def get_conversation(conversation_id):
    with closing(get_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        conversation = require_conversation(connection, conversation_id, allow_processing=True)
        expire_turns(connection, conversation_id)
        recover_responses(connection, conversation_id)
        conversation["messages"] = [message_record(row, connection) for row in connection.execute(
            MESSAGE_SELECT + " WHERE m.conversation_id = ? AND t.superseded_by IS NULL ORDER BY m.sequence", (conversation_id,)
        )]
        return conversation


def turn_response(connection, turn):
    messages = [message_record(row, connection) for row in connection.execute(
        MESSAGE_SELECT + " WHERE m.turn_id = ? ORDER BY m.sequence", (turn["id"],)
    )]
    return {"status": turn["status"], "user_message": messages[0], "assistant_message": messages[1]}


def get_turn(conversation_id, turn_id):
    with closing(get_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        require_conversation(connection, conversation_id)
        expire_turns(connection, conversation_id)
        recover_responses(connection, conversation_id)
        turn = connection.execute("SELECT * FROM chat_turns WHERE id = ? AND conversation_id = ?", (turn_id, conversation_id)).fetchone()
        if turn is None:
            raise ChatNotFound("Turn not found")
        return turn_response(connection, turn)


def claim_submission(conversation_id, submission):
    """Return (turn, claimed). Identical POSTs never generate another reply."""
    with closing(get_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        require_conversation(connection, conversation_id)
        expire_turns(connection, conversation_id)
        recover_responses(connection, conversation_id)
        selection = json.dumps({'interaction_id': str(submission.interaction_id), 'control_id': str(submission.control_id), **({'creation_choices': [choice.model_dump(mode='json') for choice in submission.creation_choices]} if submission.creation_choices else {}), **({'reminder_choices': [choice.model_dump(mode='json') for choice in submission.reminder_choices]} if submission.reminder_choices else {})}) if submission.interaction_id else None
        existing = connection.execute(
            "SELECT * FROM chat_turns WHERE conversation_id = ? AND client_message_id = ?",
            (conversation_id, str(submission.client_message_id)),
        ).fetchone()
        if existing:
            text = connection.execute("SELECT text FROM chat_messages WHERE id = ?", (existing["user_message_id"],)).fetchone()["text"]
            if text != submission.text or existing["timezone"] != submission.timezone or existing["source"] != submission.source or existing['selection_json'] != selection:
                raise ChatConflict("submission_mismatch", "That submission ID already belongs to a different message.")
            return dict(existing), False
        latest = connection.execute(
            "SELECT t.* FROM chat_turns t JOIN chat_messages m ON m.id = t.user_message_id WHERE t.conversation_id = ? AND t.superseded_by IS NULL ORDER BY m.sequence DESC LIMIT 1",
            (conversation_id,),
        ).fetchone()
        if latest and latest["status"] != "succeeded":
            raise ChatConflict("conversation_unresolved", "Wait for or retry the previous reply before sending another message. Your draft has not been submitted.")
        turn = insert_submission(connection, conversation_id, submission)
        if latest is None:
            title = " ".join(submission.text.split())[:80]
            connection.execute("UPDATE conversations SET title = ? WHERE id = ?", (title, conversation_id))
        return turn, True


def insert_submission(connection, conversation_id, submission):
    """Common insertion for normal input and audited edited replacements."""
    turn_id, user_id, assistant_id = (str(uuid4()) for _ in range(3))
    timestamp = now()
    lease = (datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS)).isoformat()
    selection = json.dumps({'interaction_id': str(submission.interaction_id), 'control_id': str(submission.control_id), **({'creation_choices': [choice.model_dump(mode='json') for choice in submission.creation_choices]} if submission.creation_choices else {}), **({'reminder_choices': [choice.model_dump(mode='json') for choice in submission.reminder_choices]} if submission.reminder_choices else {})}) if submission.interaction_id else None
    connection.execute('''INSERT INTO chat_turns (id,conversation_id,client_message_id,user_message_id,
        assistant_message_id,timezone,source,status,lease_expires_at,created_at,selection_json)
        VALUES (?,?,?,?,?,?,?,'processing',?,?,?)''',
        (turn_id, conversation_id, str(submission.client_message_id), user_id, assistant_id,
         submission.timezone, submission.source, lease, timestamp, selection))
    for identifier, role, text in ((user_id, 'user', submission.text), (assistant_id, 'assistant', '')):
        connection.execute('INSERT INTO chat_messages(id,conversation_id,turn_id,role,text,created_at) VALUES (?,?,?,?,?,?)',
                           (identifier, conversation_id, turn_id, role, text, timestamp))
    connection.execute('UPDATE conversations SET updated_at=?,last_user_activity_at=? WHERE id=?', (timestamp, timestamp, conversation_id))
    return dict(connection.execute('SELECT * FROM chat_turns WHERE id=?', (turn_id,)).fetchone())


def claim_retry(conversation_id, turn_id, retry_request_id):
    with closing(get_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        require_conversation(connection, conversation_id)
        expire_turns(connection, conversation_id)
        recover_responses(connection, conversation_id)
        row = connection.execute("SELECT * FROM chat_turns WHERE id = ? AND conversation_id = ?", (turn_id, conversation_id)).fetchone()
        if row is None:
            raise ChatNotFound("Turn not found")
        turn = dict(row)
        if turn['superseded_by']:
            raise ChatConflict('superseded_turn', 'This reply was replaced by an edited message. Restore the conversation.')
        # Store every retry key, including previous failed attempts, to prevent replay.
        duplicate = connection.execute("SELECT 1 FROM chat_retry_requests WHERE turn_id = ? AND request_id = ?", (turn_id, retry_request_id)).fetchone()
        if duplicate:
            return turn, False
        if turn["status"] in ("processing", "succeeded"):
            connection.execute("INSERT INTO chat_retry_requests (turn_id, request_id) VALUES (?, ?)", (turn_id, retry_request_id))
            return turn, False
        assistant = connection.execute("SELECT envelope FROM chat_messages WHERE id = ?", (turn["assistant_message_id"],)).fetchone()
        envelope = json.loads(assistant["envelope"])
        if not any(block.get("retryable") for block in envelope["blocks"] if block["type"] == "error"):
            raise ChatConflict("not_retryable", "This reply cannot be retried. Start a new conversation.")
        latest = connection.execute("SELECT turn_id FROM chat_messages WHERE conversation_id = ? ORDER BY sequence DESC LIMIT 1", (conversation_id,)).fetchone()
        if latest["turn_id"] != turn_id:
            raise ChatConflict("stale_retry", "Only the latest failed reply can be retried.")
        connection.execute("INSERT INTO chat_retry_requests (turn_id, request_id) VALUES (?, ?)", (turn_id, retry_request_id))
        lease = (datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS)).isoformat()
        connection.execute("UPDATE chat_turns SET status = 'processing', attempt = attempt + 1, lease_expires_at = ? WHERE id = ?", (lease, turn_id))
        connection.execute("UPDATE chat_messages SET envelope = NULL, text = '' WHERE id = ?", (turn["assistant_message_id"],))
        return dict(connection.execute("SELECT * FROM chat_turns WHERE id = ?", (turn_id,)).fetchone()), True


def provider_history(turn):
    from backend.ai import context
    with closing(get_connection()) as connection:
        # Include completed exchanges and this request, never error text or later messages.
        rows = connection.execute(
            """SELECT m.role, m.text, t.id AS turn_id, t.attempt FROM chat_messages m JOIN chat_turns t ON t.id = m.turn_id
               WHERE m.conversation_id = ? AND (t.status = 'succeeded' OR m.id = ?)
               AND t.superseded_by IS NULL AND m.text != '' ORDER BY m.sequence""",
            (turn["conversation_id"], turn["user_message_id"]),
        ).fetchall()
        history = []
        executions_by_turn, actions_by_turn = {}, {}
        for execution in connection.execute('''SELECT e.* FROM chat_tool_executions e
            JOIN chat_turns t ON t.id=e.turn_id WHERE t.conversation_id=?
            AND t.superseded_by IS NULL AND t.status='succeeded' AND e.attempt=t.attempt ORDER BY e.sequence''', (turn['conversation_id'],)):
            executions_by_turn.setdefault(execution['turn_id'], []).append(execution)
        for action in connection.execute('''SELECT a.turn_id,a.result,a.undo_at FROM agent_actions a
            JOIN chat_turns t ON t.id=a.turn_id WHERE t.conversation_id=?
            AND t.superseded_by IS NULL AND t.status='succeeded' AND a.status!='planned' ORDER BY a.sequence''', (turn['conversation_id'],)):
            actions_by_turn.setdefault(action['turn_id'], []).append(action)
        for row in rows:
            if row["role"] == "assistant":
                for execution in executions_by_turn.get(row['turn_id'], []):
                    history.extend([
                        {"type": "function_call", "call_id": execution["call_id"], "name": execution["name"], "arguments": context.arguments(execution["arguments"])},
                        {"type": "function_call_output", "call_id": execution["call_id"], "output": context.tool_result(execution["result"])},
                    ])
                saved_actions = actions_by_turn.get(row['turn_id'], [])
                if saved_actions:
                    outcomes = [{**json.loads(action['result']), 'undone': bool(action['undo_at'])} for action in saved_actions if action['result']]
                    history.append({'role': 'developer', 'content': 'Authoritative persisted action outcomes for this exchange: ' + (context.dumps(context.project(outcomes)) if context.enabled() else json.dumps(outcomes))})
            history.append({"role": row["role"], "content": row["text"]})
        return history


def record_tool_execution(turn, call, result):
    """Keep read provenance separate from visible messages, fenced by active attempt."""
    with closing(get_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT 1 FROM chat_turns WHERE id = ? AND attempt = ? AND status = 'processing' AND lease_expires_at >= ?",
            (turn["id"], turn["attempt"], now()),
        ).fetchone()
        if current is None:
            raise ChatConflict("stale_attempt", "This reply attempt is no longer active.")
        connection.execute(
            """INSERT INTO chat_tool_executions
               (id, turn_id, attempt, call_id, name, arguments, result, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (str(uuid4()), turn["id"], turn["attempt"], call.call_id, call.name, call.arguments, result, now()),
        )


def finish_turn(turn, envelope, text=""):
    with closing(get_connection()) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        status = "failed" if any(block["type"] == "error" for block in envelope["blocks"]) else "succeeded"
        changed = connection.execute(
            "UPDATE chat_turns SET status = ?, lease_expires_at = NULL WHERE id = ? AND status = 'processing' AND attempt = ?",
            (status, turn["id"], turn["attempt"]),
        ).rowcount
        if changed:
            connection.execute("UPDATE chat_messages SET text = ?, envelope = ? WHERE id = ?", (text, json.dumps(envelope), turn["assistant_message_id"]))
            connection.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now(), turn["conversation_id"]))


def retire_conversation(conversation_id):
    """Idempotent temporary-only retirement. Permanent chats are never changed."""
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute('SELECT * FROM conversations WHERE id=?', (conversation_id,)).fetchone()
        if row is None: return
        if not row['is_temporary']: return
        if connection.execute("SELECT 1 FROM chat_turns WHERE conversation_id=? AND status='processing' AND lease_expires_at>=?", (conversation_id, now())).fetchone():
            raise ChatConflict('conversation_busy', 'Wait for the current reply before starting a new capture.')
        connection.execute('UPDATE conversations SET retired_at=coalesce(retired_at,?) WHERE id=?', (now(),conversation_id))
        connection.execute("UPDATE agent_interactions SET status='cancelled' WHERE conversation_id=? AND status='pending'", (conversation_id,))
        connection.execute("UPDATE agent_actions SET status='cancelled' WHERE status IN ('planned','pending_confirmation','ready') AND turn_id IN (SELECT id FROM chat_turns WHERE conversation_id=?)", (conversation_id,))


def cleanup_temporary(limit=25):
    """Bounded serialized sweep. Pre-upgrade history is never automatically purged."""
    from backend.services.conversation_lifecycle import TTL, timestamp
    cutoff = (timestamp(now()) - TTL).isoformat()
    with closing(get_connection()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        rows = connection.execute("""SELECT id FROM conversations WHERE is_temporary=1 AND temporary_managed=1
            AND history_deleted_at IS NULL AND (retired_at IS NOT NULL OR coalesce(last_user_activity_at,created_at)<=?)
            AND NOT EXISTS(SELECT 1 FROM chat_turns t WHERE t.conversation_id=conversations.id AND
                ((t.status='processing' AND t.lease_expires_at>=?) OR EXISTS(SELECT 1 FROM agent_actions a
                WHERE a.turn_id=t.id AND (a.status='executing' OR (a.undo_started_at IS NOT NULL AND a.undo_at IS NULL)))))
            ORDER BY coalesce(last_user_activity_at,created_at),id LIMIT ?""", (cutoff,now(),max(1,min(limit,100)))).fetchall()
        count = 0
        for row in rows:
            cid = row['id']
            if connection.execute("""SELECT 1 FROM chat_turns t WHERE t.conversation_id=? AND
                ((t.status='processing' AND t.lease_expires_at>=?) OR EXISTS(SELECT 1 FROM agent_actions a
                WHERE a.turn_id=t.id AND (a.status='executing' OR (a.undo_started_at IS NOT NULL AND a.undo_at IS NULL))))""", (cid,now())).fetchone(): continue
            connection.execute("UPDATE notification_rules SET action_id=NULL WHERE action_id IN (SELECT a.id FROM agent_actions a JOIN chat_turns t ON t.id=a.turn_id WHERE t.conversation_id=?)", (cid,))
            for table in ('agent_interactions','chat_edits','agent_undo_requests','chat_turns'):
                connection.execute(f'DELETE FROM {table} WHERE conversation_id=?', (cid,))
            connection.execute("UPDATE conversations SET retired_at=coalesce(retired_at,?),history_deleted_at=?,title='Expired Quick Capture' WHERE id=?", (now(),now(),cid))
            count += 1
        return count
