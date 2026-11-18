"""Shared validated-tool orchestration with content-free usage diagnostics."""

from backend.ai.provider import generate_reply, ProviderFailure
from backend.chat_schemas import AssistantTurn, TextBlock
from backend.repositories import conversations as repository
from backend.ai import read_tools, usage
from backend.ai import write_tools
from backend.services import actions
from backend.ai import context, usage
from time import monotonic
import json


def process_claim(turn, claimed):
    if not claimed:
        return repository.get_turn(turn["conversation_id"], turn["id"])
    with usage.observe(turn) as meter:
        result = _process_claim(turn, claimed)
        meter.status = result["status"]
        return result


def _process_claim(turn, claimed):
    if claimed:
        try:
            control_result = actions.consume_selection(turn)
            history = repository.provider_history(turn)
            state = actions.context(turn)
            if state['pending_interactions'] or state['recorded_actions_for_this_submission'] or state['resolved_interactions_for_current_reply'] or turn.get('selection_json'):
                history.append({'role': 'developer', 'content': 'Trusted persisted interaction/action state: ' + context.dumps(context.project(state)) + '. Current control selection: ' + str(turn.get('selection_json'))})
            if control_result is not None:
                history.append({'role': 'developer', 'content': 'Server control resolution result: ' + context.dumps(context.project(control_result))})

            read_results = {}

            def execute_tool(call):
                started = monotonic()
                try:
                    if call.name in write_tools.MODELS:
                        result = actions.stage(turn, call.name, call.arguments)
                    else:
                        result = read_tools.execute(call.name, call.arguments, turn["timezone"])
                except Exception:
                    code = 'tool_failed' if call.name in write_tools.MODELS else 'read_failed'
                    result = {"ok": False, "error": {"code": code, "message": "The tool request could not be completed. Check recorded action outcomes before trying again."}}
                encoded, raw_chars = read_tools.bounded_result(result, return_size=True)
                sent = context.tool_result(encoded)
                reused = False
                if context.enabled() and call.name in read_tools.MODELS and result.get('ok') and raw_chars <= read_tools.MAX_RESULT_CHARS:
                    # Always perform a fresh bounded read. Reuse only identical results,
                    # so concurrent manual writes/new matches invalidate reuse naturally.
                    key = (call.name, context.arguments(call.arguments), encoded)
                    if key in read_results:
                        sent = context.dumps({'ok': True, 'reused_result_call_id': read_results[key],
                                              'message': 'Identical fresh read; use the full result already in this turn.'})
                        reused = True
                    else:
                        read_results[key] = call.call_id
                repository.record_tool_execution(turn, call, encoded)
                usage.tool(call.name, raw_chars, len(sent), (monotonic() - started) * 1000, reused)
                return sent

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
