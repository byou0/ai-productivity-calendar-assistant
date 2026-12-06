"""Read-only historical impact report. Never initializes or updates SQLite."""
import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from backend.services.conversation_lifecycle import TTL, timestamp


def report(source, clock=None):
    clock = clock or datetime.now(timezone.utc)
    conn = sqlite3.connect(Path(source).resolve().as_uri()+'?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA query_only=ON')
        columns = {r['name'] for r in conn.execute('PRAGMA table_info(conversations)')}
        rows = []
        for row in conn.execute('SELECT * FROM conversations WHERE is_temporary=1 ORDER BY created_at,id'):
            activity = conn.execute("SELECT max(created_at) FROM chat_messages WHERE conversation_id=? AND role='user'",(row['id'],)).fetchone()[0] or row['created_at']
            rows.append({'id':row['id'], 'last_user_activity_at':activity,
                'would_expire':timestamp(activity)+TTL <= clock,
                'automatic_deletion_protected':not bool(row['temporary_managed']) if 'temporary_managed' in columns else True})
        return {'temporary_count':len(rows),'would_expire':sum(r['would_expire'] for r in rows),'conversations':rows}
    finally:
        conn.close()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True)
    args=parser.parse_args()
    print(json.dumps(report(args.source),indent=2))
