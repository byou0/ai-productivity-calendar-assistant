"""Persistent PostgreSQL web service; maintenance belongs to the worker process."""
import os

os.environ.setdefault('APP_ENV', 'production')
os.environ['CHAT_CLEANUP_ENABLED'] = '0'
os.environ['NOTIFICATIONS_SCHEDULER_ENABLED'] = '0'

from backend.postgres import database
from backend.postgres.app import create_app

database.require_production_database()
if not database.enabled():
    raise RuntimeError('The Railway API requires PostgreSQL configuration.')

app = create_app()
