"""Offline workspace regression checks. Only temporary SQLite fixtures and mocked providers.

Optional --legacy runs every available local backend/tests fixture unchanged.
Legacy fixtures also verify that AI permanent deletion is prohibited.
It never connects to PostgreSQL/Supabase.
"""
import argparse
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MAINTAINED = [
    'backend.postgres.tests.test_daily_brief',
    'backend.postgres.tests.test_redesign_safeguards',
    'backend.postgres.tests.test_temporary_lifecycle',
    'backend.postgres.tests.test_beta_sqlite_approval',
    'backend.postgres.tests.test_priority_workflow',
    'backend.postgres.tests.test_auth',
    'backend.postgres.tests.test_configuration',
    'backend.postgres.tests.test_screenshot_interpretation',
    'backend.postgres.tests.test_interaction_safety',
]
LEGACY = ['backend.tests.' + name for name in (
    'test_creation_batches', 'test_calendar', 'test_items', 'test_organization',
    'test_routines', 'test_task_lifecycle', 'test_quick_capture', 'test_notifications')]


def leaves(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from leaves(test)
        else:
            yield test


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--legacy', action='store_true')
    args = parser.parse_args()
    if args.legacy:
        missing = [name for name in LEGACY if not ROOT.joinpath(*name.split('.')).with_suffix('.py').exists()]
        if missing:
            parser.error('Local legacy fixtures are unavailable: ' + ', '.join(missing))
    os.environ.update(DATABASE_URL='', APP_ENV='development', NOTIFICATIONS_SCHEDULER_ENABLED='0', CHAT_TEMP_CLEANUP_ENABLED='0')
    with patch('dotenv.load_dotenv'):
        tests = list(leaves(unittest.defaultTestLoader.loadTestsFromNames(MAINTAINED + (LEGACY if args.legacy else []))))
        result = unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite(tests))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
