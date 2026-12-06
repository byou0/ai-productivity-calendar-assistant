"""Server-side OAuth for one explicit local profile; no application user authentication."""

from dataclasses import dataclass
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from oauthlib.oauth2 import OAuth2Error
import requests

from backend.services.calendar_context import repository
from backend.services.calendar_errors import CalendarFailure


ROOT = Path(__file__).resolve().parents[2]
SCOPES = ['https://www.googleapis.com/auth/calendar.events',
          'https://www.googleapis.com/auth/calendar.calendarlist.readonly']
TIMEOUT = 15


@dataclass(frozen=True)
class Settings:
    account_id: str
    client_file: Path
    redirect_uri: str
    encryption_key: str

    def cipher(self):
        try:
            return Fernet(self.encryption_key.encode())
        except (ValueError, TypeError):
            raise CalendarFailure(503, 'calendar_not_configured', 'Set a valid GOOGLE_TOKEN_ENCRYPTION_KEY on the backend.') from None


def settings():
    from backend.services.calendar_context import configuration
    scoped=configuration()
    if scoped is not None: return scoped
    load_dotenv(ROOT / '.env', override=False)
    filename = Path(os.getenv('GOOGLE_OAUTH_CLIENT_FILE', 'backend/credentials.calendar-web.json'))
    config = Settings(os.getenv('GOOGLE_LOCAL_ACCOUNT_ID', 'local-dev'),
                      filename if filename.is_absolute() else ROOT / filename,
                      os.getenv('GOOGLE_OAUTH_REDIRECT_URI', 'http://localhost:8000/calendar/oauth/callback'),
                      os.getenv('GOOGLE_TOKEN_ENCRYPTION_KEY', ''))
    parsed = urlparse(config.redirect_uri)
    if (parsed.scheme != 'http' or parsed.hostname not in ('localhost', '127.0.0.1', '::1')
            or parsed.path != '/calendar/oauth/callback' or parsed.query or parsed.fragment
            or parsed.username or parsed.password):
        raise CalendarFailure(503, 'calendar_not_configured', 'Calendar OAuth requires the configured loopback HTTP callback URL.')
    return config


def encrypt(config, text):
    return config.cipher().encrypt(text.encode()).decode()


def decrypt(config, value):
    try:
        return config.cipher().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        raise CalendarFailure(503, 'calendar_key_mismatch', 'Cannot read Calendar authorization. Restore the original encryption key or disconnect and reconnect.') from None


def digest(text):
    return sha256(text.encode()).hexdigest()


def make_flow(config, verifier):
    config.cipher()
    try:
        # A web OAuth client is required; desktop prototype clients are not reused implicitly.
        # Hosts without secret-file mounts may provide the same web-client JSON
        # as a server-only secret. Never write it into the image or logs.
        supplied = os.getenv('GOOGLE_OAUTH_CLIENT_JSON', '').strip()
        client = json.loads(supplied if supplied else config.client_file.read_text(encoding='utf-8'))
        web = client['web']
        if (web['auth_uri'] != 'https://accounts.google.com/o/oauth2/auth'
                or web['token_uri'] != 'https://oauth2.googleapis.com/token'
                or config.redirect_uri not in web['redirect_uris']):
            raise ValueError('Invalid web OAuth configuration')
        return Flow.from_client_config(client, SCOPES, redirect_uri=config.redirect_uri,
                                       code_verifier=verifier, autogenerate_code_verifier=False)
    except (OSError, ValueError, KeyError, TypeError):
        raise CalendarFailure(503, 'calendar_not_configured', 'Configure a Google web OAuth client file with the exact callback URL.') from None


def status(account_id):
    config = settings()
    row = repository.account(account_id)
    try:
        make_flow(config, None)
        configured = True
    except CalendarFailure:
        configured = False
    return {'account_id': account_id, 'configured': configured,
            'connected': bool(row['credentials']) and not row['needs_authorization'],
            'requires_reauthorization': bool(row['needs_authorization']),
            'preferred_calendar_id': row['preferred_calendar_id']}


def connect(account_id):
    config = settings()
    state, browser, verifier = (secrets.token_urlsafe(48) for _ in range(3))
    flow = make_flow(config, verifier)
    url, _ = flow.authorization_url(state=state, access_type='offline', prompt='consent')
    repository.account(account_id)
    repository.start_oauth(account_id, digest(state), digest(browser), encrypt(config, verifier))
    return url, browser


def callback(state, browser, code, error=None):
    row = repository.consume_oauth(digest(state), digest(browser))
    if not row:
        raise CalendarFailure(400, 'invalid_oauth_state', 'Authorization expired, was already used, or belongs to another browser. Connect again.')
    if error or not code:
        raise CalendarFailure(400, 'oauth_denied', 'Google authorization was not completed. Connect again when ready.')
    config = settings()
    flow = make_flow(config, decrypt(config, row['verifier']))
    try:
        # Passing code directly avoids weakening OAuthlib's HTTPS checks for loopback callbacks.
        flow.fetch_token(code=code, timeout=TIMEOUT)
        credentials = flow.credentials
        granted = credentials.granted_scopes or credentials.scopes or []
        if not set(SCOPES).issubset(set(granted)) or not credentials.refresh_token:
            raise CalendarFailure(400, 'oauth_incomplete', 'Grant both Calendar permissions and offline access, then reconnect.')
        saved = repository.save_credentials(row['account_id'], row['generation'], encrypt(config, credentials.to_json()))
        if not saved:
            raise CalendarFailure(409, 'connection_changed', 'The connection changed during authorization. Connect again.')
    except (OAuth2Error, requests.RequestException, ValueError):
        raise CalendarFailure(502, 'oauth_exchange_failed', 'Could not complete Google authorization. Connect again.', True) from None
    return status(row['account_id'])


def credentials_for(account_id):
    config = settings()
    row = repository.account(account_id)
    if not row['credentials'] or row['needs_authorization']:
        raise CalendarFailure(409, 'calendar_disconnected', 'Connect Google Calendar first.')
    try:
        credentials = Credentials.from_authorized_user_info(json.loads(decrypt(config, row['credentials'])), SCOPES)
        if not credentials.valid:
            credentials.refresh(partial(Request(), timeout=TIMEOUT))
            if not repository.save_credentials(account_id, row['generation'], encrypt(config, credentials.to_json())):
                raise CalendarFailure(409, 'connection_changed', 'Calendar was disconnected or reconnected during this request.')
        return credentials, row['generation']
    except RefreshError as error:
        if getattr(error, 'retryable', False):
            raise CalendarFailure(503, 'google_unavailable', 'Google authorization is temporarily unavailable.', True) from None
        repository.invalidate(account_id, row['generation'])
        raise CalendarFailure(401, 'google_authorization_expired', 'Google authorization is no longer valid. Reconnect Calendar.') from None
    except (TransportError, requests.RequestException):
        raise CalendarFailure(503, 'google_unavailable', 'Google authorization is temporarily unavailable.', True) from None
    except (ValueError, KeyError):
        raise CalendarFailure(503, 'invalid_saved_authorization', 'Saved Calendar authorization cannot be used. Disconnect and reconnect.') from None


def disconnect(account_id):
    config = settings()
    row = repository.account(account_id)
    token = None
    if row['credentials']:
        try:
            saved = json.loads(decrypt(config, row['credentials']))
            token = saved.get('refresh_token') or saved.get('token')
        except (CalendarFailure, ValueError):
            pass
    # Local disconnect succeeds even if Google is unavailable or the key was lost.
    repository.disconnect(account_id)
    revoked = False
    if token:
        try:
            response = requests.post('https://oauth2.googleapis.com/revoke', data={'token': token}, timeout=TIMEOUT)
            revoked = response.status_code == 200
        except requests.RequestException:
            pass
    return {'disconnected': True, 'revocation_confirmed': revoked}
