"""Lossless model-facing projections. SQLite journals and visible envelopes stay full."""

import json
import os


def enabled():
    return os.getenv('AI_COMPACT_CONTEXT', '1') != '0'


def dumps(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'))


def compact_schema(value):
    """Remove presentation titles only; retain every validation constraint/description."""
    if not enabled():
        return value
    if isinstance(value, list):
        return [compact_schema(item) for item in value]
    if isinstance(value, dict):
        return {key: compact_schema(item) for key, item in value.items()
                if not (key == 'title' and isinstance(item, str))}
    return value


def project(value):
    if not enabled():
        return value
    if isinstance(value, list):
        return [project(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: project(item) for key, item in value.items()}
    # Recognizable resource rows: omitted fields are null, never unknown.
    # Do NOT prune ordinary dictionaries or changes[].value=null (PATCH clearing).
    if 'id' in value and 'revision' in value:
        result = {key: item for key, item in result.items() if item is not None}
    # Reconstruct before exactly as after + previous_values; changed nulls stay explicit.
    before, after = value.get('before'), value.get('after')
    if isinstance(before, dict) and isinstance(after, dict):
        result.pop('before', None)
        result['previous_values'] = {key: project(item) for key, item in before.items() if item != after.get(key)}
    return result


def tool_result(encoded):
    if not enabled():
        return encoded
    try:
        return dumps(project(json.loads(encoded)))
    except (ValueError, TypeError):
        return encoded


def arguments(encoded):
    """Only JSON whitespace changes: preserve every omitted/explicit-null distinction."""
    if not enabled():
        return encoded
    try:
        return dumps(json.loads(encoded))
    except (ValueError, TypeError):
        return encoded


MODEL_CONVENTIONS = (
    'Resource snapshots omit null fields (absent means null, not unknown). '
    'Action previous_values contains all changed old values, including nulls; '
    'reconstruct before by overlaying it on after. Historical results are snapshots, '
    'not current state. A reused_result_call_id points to the identical fresh read '
    'already included earlier in THIS turn. PATCH changes retain explicit nulls.'
)
