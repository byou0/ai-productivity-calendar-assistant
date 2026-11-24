"""Content-free request/turn diagnostics. Telemetry never controls action execution."""

import json
import logging
import os
from contextlib import contextmanager, closing
from contextvars import ContextVar
from datetime import datetime, timezone
from time import monotonic
from uuid import uuid4

from backend.database import get_connection


_active = ContextVar('ai_usage', default=None)
logger = logging.getLogger('dehaze.ai.usage')
_diagnostic_handler = logging.StreamHandler()
_diagnostic_handler.setFormatter(logging.Formatter('%(message)s'))


def _integer(value):
    return value if type(value) is int and value >= 0 else None


def _field(value, key):
    return value.get(key) if isinstance(value, dict) else getattr(value, key, None)


def _size(value):
    return len(json.dumps(value, ensure_ascii=True, separators=(',', ':')))


def _tool_name(name):
    from backend.ai import read_tools, write_tools, calendar_tools
    return name if name in read_tools.MODELS or name in write_tools.MODELS or name in calendar_tools.READS or name in calendar_tools.WRITES else 'unsupported'


def request(client, phase, iteration, **payload):
    meter = _active.get()
    if meter is None:
        return client.responses.create(**payload)
    row = {'sequence': len(meter.requests) + 1, 'phase': phase, 'iteration': iteration,
           'input_chars': _size(payload.get('input', [])),
           'instruction_chars': len(payload.get('instructions', '')),
           'tool_schema_chars': _size(payload.get('tools', [])),
           'input_tokens': None, 'cached_input_tokens': None, 'uncached_input_tokens': None, 'output_tokens': None,
           'total_tokens': None, 'tool_calls': 0, 'status': 'error'}
    started = monotonic()
    try:
        response = client.responses.create(**payload)
        details = _field(response, 'usage')
        row.update(input_tokens=_integer(_field(details, 'input_tokens')),
                   cached_input_tokens=_integer(_field(_field(details, 'input_tokens_details'), 'cached_tokens')),
                   output_tokens=_integer(_field(details, 'output_tokens')),
                   total_tokens=_integer(_field(details, 'total_tokens')),
                   tool_calls=sum(item.type == 'function_call' for item in response.output),
                   tool_names=[_tool_name(item.name) for item in response.output if item.type == 'function_call'],
                   status='completed' if response.status == 'completed' else 'incomplete')
        if row['input_tokens'] is not None and row['cached_input_tokens'] is not None:
            row['uncached_input_tokens'] = row['input_tokens'] - row['cached_input_tokens']
        return response
    finally:
        row['latency_ms'] = round((monotonic() - started) * 1000, 3)
        meter.requests.append(row)


def tool(name, raw_chars, sent_chars, elapsed_ms, reused=False):
    meter = _active.get()
    if meter is not None:
        # Only allowlisted names, sizes and timing: no arguments, results or exception text.
        safe_name = _tool_name(name)
        meter.tools.append({'name': safe_name, 'raw_chars': raw_chars, 'sent_chars': sent_chars,
                            'latency_ms': round(elapsed_ms, 3), 'reused': bool(reused)})


class TurnUsage:
    def __init__(self, turn):
        self.turn = turn
        self.requests = []
        self.tools = []
        self.started = monotonic()
        self.status = 'error'
        self.created_at = datetime.now(timezone.utc).isoformat()

    def summary(self):
        totals = {field: sum(row[field] or 0 for row in self.requests)
                  for field in ('input_tokens', 'cached_input_tokens', 'output_tokens', 'total_tokens')}
        cached_known = all(row['cached_input_tokens'] is not None for row in self.requests)
        return {'turn_id': self.turn['id'], 'attempt': self.turn['attempt'], 'status': self.status,
                'schema_version': 1,
                'request_count': len(self.requests), **totals,
                'uncached_input_tokens': totals['input_tokens'] - totals['cached_input_tokens'] if cached_known else None,
                'usage_missing_requests': sum(row['input_tokens'] is None or row['output_tokens'] is None or row['total_tokens'] is None for row in self.requests),
                'cached_usage_missing_requests': sum(row['cached_input_tokens'] is None for row in self.requests),
                'tool_calls': len(self.tools), 'model_tool_calls': sum(row['tool_calls'] for row in self.requests),
                'tool_iterations': sum(row['tool_calls'] > 0 for row in self.requests),
                'tool_raw_chars': sum(row['raw_chars'] for row in self.tools),
                'tool_sent_chars': sum(row['sent_chars'] for row in self.tools),
                'read_results_reused': sum(row['reused'] for row in self.tools),
                'latency_ms': round((monotonic() - self.started) * 1000, 3)}

    def persist(self):
        summary = self.summary()
        try:
            with closing(get_connection()) as connection, connection:
                connection.execute('INSERT OR REPLACE INTO ai_turn_usage(turn_id,attempt,created_at,metrics) VALUES(?,?,?,?)',
                                   (self.turn['id'], self.turn['attempt'], self.created_at, json.dumps(summary)))
                for row in self.requests:
                    connection.execute('INSERT INTO ai_request_usage(id,turn_id,attempt,metrics) VALUES(?,?,?,?)',
                                       (str(uuid4()), self.turn['id'], self.turn['attempt'], json.dumps(row)))
                for row in self.tools:
                    connection.execute('INSERT INTO ai_tool_usage(id,turn_id,attempt,metrics) VALUES(?,?,?,?)',
                                       (str(uuid4()), self.turn['id'], self.turn['attempt'], json.dumps(row)))
        except Exception:
            logger.warning('AI usage persistence unavailable; conversation processing was not changed.')
        if os.getenv('AI_USAGE_LOG') == '1':
            logger.addHandler(_diagnostic_handler)
            logger.setLevel(logging.INFO)
            logger.propagate = False
            logger.info('ai_turn_usage %s', json.dumps(summary))


@contextmanager
def observe(turn):
    meter = TurnUsage(turn)
    token = _active.set(meter)
    try:
        yield meter
    finally:
        _active.reset(token)
        meter.persist()


def diagnostics(turn_id):
    """Local developer inspection only; no content-bearing tables are read."""
    with closing(get_connection()) as connection:
        return {name: [json.loads(row['metrics']) for row in connection.execute(
            f'SELECT metrics FROM {table} WHERE turn_id=? ORDER BY rowid', (turn_id,))]
            for name, table in [('turns', 'ai_turn_usage'), ('requests', 'ai_request_usage'), ('tools', 'ai_tool_usage')]}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Print content-free local AI usage for a turn.')
    parser.add_argument('--turn', required=True)
    args = parser.parse_args()
    print(json.dumps(diagnostics(args.turn), indent=2))
