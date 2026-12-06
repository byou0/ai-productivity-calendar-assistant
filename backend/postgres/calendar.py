"""Per-user Calendar binding and explicitly configured deployment OAuth settings."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
from uuid import UUID
from urllib.parse import urlparse,urlencode
from cryptography.fernet import InvalidToken
from dotenv import load_dotenv
from backend.auth import CurrentUser
from backend.services import calendar_auth as auth
from backend.services.calendar_context import bind
from backend.services.calendar_errors import CalendarFailure
from backend.postgres.calendar_repository import CalendarRepository


def origin(value):
    parsed=urlparse(value)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment: return None
    if parsed.scheme=='http' and parsed.hostname not in ('localhost','127.0.0.1','::1'): return None
    if parsed.scheme not in ('http','https'): return None
    return parsed.scheme+'://'+parsed.netloc


def settings(user):
    load_dotenv(auth.ROOT/'.env',override=False)
    callback=os.getenv('GOOGLE_OAUTH_REDIRECT_URI','http://localhost:8000/calendar/oauth/callback')
    parsed=urlparse(callback)
    if not origin(callback) or parsed.path not in ('/calendar/oauth/callback','/api/calendar/oauth/callback'):
        raise CalendarFailure(503,'calendar_not_configured','Configure an exact HTTPS Calendar callback, or HTTP loopback for development.')
    allowed={value.strip().rstrip('/') for value in os.getenv('CORS_ALLOWED_ORIGINS','http://localhost:5173').split(',') if value.strip()}
    if '*' in allowed or any(origin(value)!=value for value in allowed): raise CalendarFailure(503,'calendar_not_configured','Configure explicit frontend origins; wildcards and paths are not permitted.')
    filename=Path(os.getenv('GOOGLE_OAUTH_CLIENT_FILE','backend/credentials.calendar-web.json'))
    return auth.Settings(str(user.id),filename if filename.is_absolute() else auth.ROOT/filename,callback,os.getenv('GOOGLE_TOKEN_ENCRYPTION_KEY',''))


@contextmanager
def scope(pool,user):
    with bind(CalendarRepository(pool,user),settings(user)): yield


def seal(config,data): return auth.encrypt(config,json.dumps(data,separators=(',',':')))


def unseal(config,value,kind):
    try:
        payload=json.loads(config.cipher().decrypt(value.encode(),ttl=600))
        if payload['kind']!=kind: raise ValueError()
        UUID(payload['owner'])
        return payload
    except (InvalidToken,ValueError,KeyError,TypeError):
        raise CalendarFailure(400,'invalid_oauth_state','Calendar authorization expired or belongs to another browser. Connect again.') from None


def start(pool,user,frontend_origin):
    with scope(pool,user):
        url,browser=auth.connect(str(user.id))
        config=auth.settings()
        ticket=seal(config,{'kind':'start','owner':str(user.id),'frontend_origin':frontend_origin,'url':url})
        base=origin(config.redirect_uri)
        return base+oauth_path(config,'start')+'?'+urlencode({'ticket':ticket}),browser


def oauth_path(config,operation):
    """Public browser paths follow the explicitly validated callback prefix."""
    if operation not in ('start','callback'):
        raise ValueError('Unsupported OAuth operation.')
    return urlparse(config.redirect_uri).path.removesuffix('/callback')+'/'+operation


def ticket_settings():
    # No caller-supplied identity is accepted: this placeholder only loads the key.
    return settings(CurrentUser(UUID(int=0)))


def return_url():
    value=os.getenv('GOOGLE_OAUTH_FRONTEND_RETURN_URL','').strip()
    if not value: return None
    allowed={entry.strip().rstrip('/') for entry in os.getenv('CORS_ALLOWED_ORIGINS','http://localhost:5173').split(',')}
    parsed=urlparse(value)
    base=parsed.scheme+'://'+parsed.netloc
    if not origin(base) or base not in allowed or parsed.username or parsed.password or parsed.query:
        raise CalendarFailure(503,'calendar_not_configured','The OAuth return URL must use an explicitly allowed frontend origin without a query.')
    return value
