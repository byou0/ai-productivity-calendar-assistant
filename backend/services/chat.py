"""Shared conversation and read-tool workflow, independent of React entry surface."""

from backend.ai.provider import generate_reply, ProviderFailure
from backend.chat_schemas import AssistantTurn, TextBlock
from backend.repositories import conversations as repository
from backend.ai import read_tools
from backend.ai import write_tools
from backend.services import actions
import json


def process_claim(turn, claimed):
    if claimed:
        try:
            control_result = actions.consume_selection(turn)
            history = repository.provider_history(turn)
            state = actions.context(turn)
            if state['pending_interactions'] or state['recorded_actions_for_this_submission'] or state['resolved_interactions_for_current_reply'] or turn.get('selection_json'):
                history.append({'role': 'developer', 'content': 'Trusted persisted interaction/action state: ' + json.dumps(state) + '. Current control selection: ' + str(turn.get('selection_json'))})
            if control_result is not None:
                history.append({'role': 'developer', 'content': 'Server control resolution result: ' + json.dumps(control_result)})

            def execute_tool(call):
                try:
                    if call.name in write_tools.MODELS:
                        result = actions.stage(turn, call.name, call.arguments)
                    else:
                        result = read_tools.execute(call.name, call.arguments, turn["timezone"])
                except Exception:
                    code = 'tool_failed' if call.name in write_tools.MODELS else 'read_failed'
                    result = {"ok": False, "error": {"code": code, "message": "The tool request could not be completed. Check recorded action outcomes before trying again."}}
                encoded = read_tools.bounded_result(result)
                repository.record_tool_execution(turn, call, encoded)
                return encoded

            execute_tool.write_enabled = True
            execute_tool.finalize = lambda: actions.finalize(turn)
            execute_tool.has_planned = lambda: actions.has_planned(turn)

            text = generate_reply(history, turn["timezone"], turn["created_at"], execute_tool)
            envelope = AssistantTurn(
                conversation_id=turn["conversation_id"], turn_id=turn["id"],
                message_id=turn["assistant_message_id"], blocks=[TextBlock(text=text)],
            ).model_dump(mode="json")
        except ProviderFailure as error:
            text = ""
            envelope = repository.error_envelope(turn, error.code, error.message, error.retryable)
        except Exception:
            # Never leak API request bodies, keys, provider internals, or user text.
            text = ""
            envelope = repository.error_envelope(turn, "reply_failed", "The reply could not be completed. Your message is saved; you can retry it.")
        envelope['blocks'].extend(actions.blocks(turn))
        # Persisted actions stay visible even when the final provider summary fails.
        envelope['source_capture_id'] = actions.source_capture_id(turn)
        repository.finish_turn(turn, envelope, text)
    return repository.get_turn(turn["conversation_id"], turn["id"])


def submit(conversation_id, message):
    return process_claim(*repository.claim_submission(conversation_id, message))


def retry(conversation_id, turn_id, retry_request_id):
    return process_claim(*repository.claim_retry(conversation_id, turn_id, retry_request_id))
