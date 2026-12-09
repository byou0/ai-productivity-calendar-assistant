"""Server-owned approval bindings; no model/client-provided authorization flags."""
import hashlib
import json
import re


def fingerprint(row):
    arguments = row['arguments']
    if isinstance(arguments, str): arguments = json.loads(arguments)
    return hashlib.sha256(json.dumps({'operation': row['operation'], 'arguments': arguments},
        sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def bindings(rows):
    return {str(row['id']): fingerprint(row) for row in rows}


def matches(rows, expected):
    return isinstance(expected, dict) and bindings(rows) == expected


def preview_requested(text):
    # Conservative consent gate only, never an intent classifier or executor.
    return bool(re.search(r'(?:^|\b(?:please|only|just)\s+)draft\b|\b(?:preview|read[ -]only)\b|show.{0,60}(?:approval|confirm)|'
                          r'(?:do not|don.t|without).{0,40}(?:save|create|add|change|update|edit|delete|modify|archive|complete|execute|approval)|'
                          r'(?:before|until)\s+I\s+(?:approve|confirm)', text, re.I))
