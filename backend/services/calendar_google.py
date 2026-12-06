"""Small official-client adapter: bounded transport, sanitized errors, and ETag headers.

gcsa remains available for prototypes. Its mutation methods execute requests internally,
so this adapter uses the approved official-client fallback for conditional writes.
"""

from contextlib import contextmanager
import json
import socket

from google.auth.exceptions import RefreshError, TransportError
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import httplib2

from backend.services.calendar_context import repository
from backend.services import calendar_auth as auth
from backend.services.calendar_errors import CalendarFailure


def translate(error):
    status = int(error.resp.status)
    reasons = set()
    try:
        reasons = {entry.get('reason') for entry in json.loads(error.content).get('error', {}).get('errors', [])}
    except (ValueError, AttributeError, TypeError):
        pass
    if status == 429 or reasons.intersection({'rateLimitExceeded', 'userRateLimitExceeded', 'quotaExceeded'}):
        delay = error.resp.get('retry-after', '5')
        return CalendarFailure(429, 'google_rate_limited', 'Google Calendar request limit reached. Retry later with the same request key.', True,
                               delay if str(delay).isdigit() else '5')
    mapping = {
        400: (422, 'google_invalid_request', 'Google rejected the Calendar request.'),
        401: (401, 'google_authorization_expired', 'Reconnect Google Calendar.'),
        403: (403, 'calendar_permission_denied', 'Google does not allow this operation on this calendar or event.'),
        404: (404, 'calendar_resource_not_found', 'Calendar or event not found or not accessible.'),
        410: (410, 'calendar_resource_gone', 'This Calendar resource is no longer available.'),
        409: (409, 'google_conflict', 'The Google Calendar resource already exists or conflicts.'),
        412: (409, 'stale_event', 'This event changed. Retrieve it again before editing or deleting.'),
    }
    if status in mapping:
        return CalendarFailure(*mapping[status])
    return CalendarFailure(503, 'google_unavailable', 'Google Calendar is temporarily unavailable. Retry with the same request key.', True)


class Gateway:
    def __init__(self, service):
        self.service = service

    def call(self, resource, method, etag=None, **arguments):
        request = getattr(getattr(self.service, resource)(), method)(**arguments)
        if etag is not None:
            request.headers['If-Match'] = etag
        try:
            return request.execute(num_retries=0)
        except HttpError as error:
            raise translate(error) from None
        except (httplib2.HttpLib2Error, socket.timeout, OSError, TransportError):
            raise CalendarFailure(503, 'google_unavailable', 'Google Calendar request did not complete. Retry using the same request key.', True) from None


@contextmanager
def gateway(account_id):
    credentials, generation = auth.credentials_for(account_id)
    transport = AuthorizedHttp(credentials, http=httplib2.Http(timeout=auth.TIMEOUT), max_refresh_attempts=1)
    try:
        service = build('calendar', 'v3', http=transport, cache_discovery=False, static_discovery=True)
        yield Gateway(service), generation
    except RefreshError as error:
        if getattr(error, 'retryable', False):
            raise CalendarFailure(503, 'google_unavailable', 'Google authorization is temporarily unavailable.', True) from None
        repository.invalidate(account_id, generation)
        raise CalendarFailure(401, 'google_authorization_expired', 'Google authorization expired or was revoked. Reconnect Calendar.') from None
    except CalendarFailure as error:
        if error.code == 'google_authorization_expired':
            repository.invalidate(account_id, generation)
        raise
    finally:
        try:
            # Save any automatic refresh, but never resurrect a disconnected connection.
            if credentials.valid:
                repository.save_credentials(account_id, generation, auth.encrypt(auth.settings(), credentials.to_json()))
        finally:
            transport.http.close()
