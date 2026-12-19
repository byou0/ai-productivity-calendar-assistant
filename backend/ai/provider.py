"""OpenAI Responses adapter. Secrets and provider exceptions stay server-side."""

import os
import json
from datetime import datetime, timezone as utc_timezone
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from openai import OpenAI, APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError, RateLimitError
from backend.ai import read_tools, write_tools, usage, context
from hashlib import sha256
from backend.ai.instructions import INSTRUCTIONS, QUICK_CAPTURE
from backend.ai import calendar_tools, proposals


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "gpt-6-luna"


class ProviderFailure(Exception):
    def __init__(self, code, message, retryable=True):
        self.code, self.message, self.retryable = code, message, retryable
        super().__init__(message)


def generate_reply(history, timezone, received_at, execute_tool=None):
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key or "your-real-api-key" in key:
        raise ProviderFailure("configuration_missing", "Chat is not configured yet. Set OPENAI_API_KEY on the backend, then retry this saved message.")
    if len(json.dumps(history)) > 80000:
        raise ProviderFailure("context_limit", "This conversation is too long for the initial Chat version. Your history is saved; start a new conversation.", False)
    model = os.getenv("OPENAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    # Match the non-reasoning chat baseline while retaining Responses compatibility.
    model_options = {"reasoning": {"effort": "none"}} if model.startswith("gpt-6-luna") else {}
    current = datetime.now(utc_timezone.utc)
    local = current.astimezone(ZoneInfo(timezone))
    runtime = f"User timezone: {timezone}. Server now UTC: {current.isoformat()}. Local now: {local.isoformat()}. Message originally received at: {received_at}. Historical tool results are past snapshots; re-read for current facts."
    from backend.preferences import current as preference_context
    preferences=preference_context.get() or {}
    style={'concise':'Prefer brief, direct responses.','detailed':'Explain useful detail while staying relevant.','balanced':'Use a balanced level of detail.'}[preferences.get('response_style','balanced')]
    runtime += ' Communication preference: '+style
    tone={'calm':'Use calm, nonjudgmental language.','direct':'Be straightforward and matter-of-fact, without guilt or pressure.','supportive':'Be warm and supportive without exaggerated praise or pressure.'}[preferences.get('assistant_tone','calm')]
    runtime += ' Tone preference: '+tone
    runtime += ' Default task placement preference: '+preferences.get('default_placement','automatic')+'. Explicit user destinations and saved manual placement take precedence; ambiguous notes and save-for-later thoughts may stay in Inbox. Preferences never authorize mutations or override approval rules.'
    policy_message = {'role': 'developer', 'content': INSTRUCTIONS + '\n' + proposals.CLASSIFICATION + ('\n' + context.MODEL_CONVENTIONS if context.enabled() else '')}
    if getattr(execute_tool, 'source', None) == 'quick_capture':
        policy_message['content'] += '\n' + QUICK_CAPTURE
    clock_message = {'role': 'developer', 'content': runtime}
    inputs = [policy_message, *history, clock_message]
    # Preserve the original conversation budget: moving policy from instructions
    # to input must not reduce the amount of user/history context admitted.
    def context_chars():
        return len(json.dumps([item for item in inputs if item is not policy_message and item is not clock_message]))
    definitions = read_tools.tool_definitions() + (write_tools.definitions() if getattr(execute_tool, 'write_enabled', False) else [])
    if getattr(execute_tool, 'write_enabled', False):
        definitions += calendar_tools.definitions()
        definitions += proposals.definitions()
    allowed = getattr(execute_tool, 'allowed_tools', None)
    if allowed is not None:
        definitions = [definition for definition in definitions if definition['name'] in allowed]
        policy_message['content'] += '\nThe following backend capability list overrides earlier general integration descriptions. Backend capabilities for this request: ' + getattr(execute_tool, 'capabilities', '')
    cache_key = 'dehaze-' + sha256((model + INSTRUCTIONS + context.dumps(definitions)).encode()).hexdigest()[:24]
    deadline = monotonic() + 120
    calls_seen, result_chars = set(), 0
    try:
        with OpenAI(api_key=key, timeout=45.0, max_retries=0) as client:
            for round_index in range(read_tools.MAX_ROUNDS + 1):
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise ProviderFailure("tool_time_limit", "The request took too long. Your message and recorded action outcomes are saved; you can retry the reply.")
                if context_chars() > 80000:
                    raise ProviderFailure("context_limit", "The retrieved context is too large. Your message is saved; try a narrower question in a new conversation.", False)
                summary_only = getattr(execute_tool, 'summary_only', False)
                can_execute_tools = execute_tool is not None and not summary_only and round_index < read_tools.MAX_ROUNDS and len(calls_seen) < read_tools.MAX_CALLS
                # Keep the final planning response voluntary: no calls means the
                # model finished the whole plan; another requested call means it
                # still needs work, which we reject without executing it. Forcing
                # tool_choice=none here cannot distinguish those two situations.
                options = {"tools": definitions, "tool_choice": "none" if summary_only else "auto"} if execute_tool else {}
                if execute_tool is not None:
                    clock_message['content'] = runtime + (
                        f" Remaining executable tool rounds: {max(0, read_tools.MAX_ROUNDS - round_index)};"
                        f" remaining tool calls: {read_tools.MAX_CALLS - len(calls_seen)}.")
                response = usage.request(client, "planning", round_index + 1,
                    model=model, input=inputs, prompt_cache_key=cache_key,
                    store=False, max_output_tokens=6000, timeout=min(45.0, remaining),
                    **model_options, **options,
                )
                if response.status != "completed":
                    raise ProviderFailure("incomplete_response", "The reply did not finish. Your message is saved; you can retry it.")
                calls = [item for item in response.output if item.type == "function_call"]
                if not calls:
                    if execute_tool is not None and not summary_only and hasattr(execute_tool, 'finalize'):
                        outcome = execute_tool.finalize()
                        if getattr(execute_tool, 'pending_interaction', lambda: False)():
                            return ''
                        if outcome.get('actions'):
                            remaining = deadline - monotonic()
                            if remaining <= 0:
                                raise ProviderFailure('reply_timeout', 'Action results are saved, but the summary timed out. Check them before retrying.')
                            inputs.extend(item.model_dump(mode='json', exclude_none=True) for item in response.output)
                            inputs.append({'role': 'developer', 'content': 'Authoritative backend results for the completed plan. Answer naturally from these actual results only; do not describe pending/failed operations as successful. Do not repeat operations. ' + context.dumps(context.project(outcome))})
                            if context_chars() > 80000:
                                raise ProviderFailure('context_limit', 'Action results are saved, but there is too much context to summarize. Review the action results and start a new conversation.', False)
                            response = usage.request(client, "final_summary", round_index + 2, model=model, input=inputs, prompt_cache_key=cache_key,
                                store=False, max_output_tokens=2000, timeout=min(45.0, remaining),
                                tool_choice='none', **model_options)
                    break
                if not can_execute_tools or len(calls_seen) + len(calls) > read_tools.MAX_CALLS:
                    raise ProviderFailure("tool_limit", "The tool budget was reached. Your message and recorded action outcomes are saved. Retry this reply in the same conversation; completed actions will not repeat.")
                inputs.extend(item.model_dump(mode="json", exclude_none=True) for item in response.output)
                for call in calls:
                    argument_limit = 60000 if call.name == 'propose_creation_batch' else 8000
                    if call.call_id in calls_seen or len(call.arguments) > argument_limit:
                        raise ProviderFailure("invalid_tool_call", "The AI returned an invalid or repeated tool call. Your message is saved; you can retry it.")
                    calls_seen.add(call.call_id)
                    result = execute_tool(call)
                    result_chars += len(result)
                    if result_chars > read_tools.MAX_TOTAL_RESULT_CHARS:
                        raise ProviderFailure("tool_result_limit", "The question retrieved too much data. Try a narrower question.", False)
                    inputs.append({"type": "function_call_output", "call_id": call.call_id, "output": result})
                if getattr(execute_tool, 'pending_interaction', lambda: False)():
                    # Backend questions are complete replies, without another model request.
                    return ''
        if response.status != "completed":
            raise ProviderFailure("incomplete_response", "The reply did not finish. Your message is saved; you can retry it.")
        text = response.output_text.strip()
        if not text:
            refusal = any(
                content.type == "refusal"
                for output in response.output if output.type == "message"
                for content in output.content
            )
            if refusal:
                return "I can’t help with that request, but I can help with a safer alternative. You can continue here."
            raise ProviderFailure("empty_response", "No reply was returned. Your message is saved; you can retry it.")
        return text
    except AuthenticationError:
        raise ProviderFailure("authentication_failed", "The backend API credentials were not accepted. Update the configuration and retry.") from None
    except RateLimitError:
        raise ProviderFailure("rate_limited", "Chat is temporarily rate-limited or its API quota is unavailable. Try again later.") from None
    except (APIConnectionError, APITimeoutError):
        raise ProviderFailure("provider_unavailable", "Could not finish connecting to the AI service. Your message is saved; you can retry it.") from None
    except APIStatusError:
        raise ProviderFailure("provider_error", "The AI service could not complete this request. Your message is saved; you can retry it.") from None

