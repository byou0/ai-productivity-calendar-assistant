"""PostgreSQL-only Vercel entrypoint, also importable from the backend service root."""
import os
import sys
from pathlib import Path

# Existing modules intentionally use backend.* imports. Preserve that package
# layout when Vercel starts with backend/ as the current working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.postgres.database import require_production_database
from backend.postgres.app import create_app
from backend.vercel_routing import PublicApiPrefix

os.environ.setdefault('APP_ENV', 'production')
# Never start maintenance threads in a request-serving function, even if shared
# project settings accidentally contain the worker's cleanup flag.
os.environ['CHAT_CLEANUP_ENABLED'] = '0'
require_production_database()
if not os.getenv('DATABASE_URL', '').strip():
    raise RuntimeError('The Vercel API requires PostgreSQL configuration.')

app = create_app()
app.add_middleware(PublicApiPrefix)
