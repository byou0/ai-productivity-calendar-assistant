"""Local-development HTTP boundary; OAuth tokens never appear in responses."""

from datetime import datetime
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Cookie, Depends, Header, Query, Request, Response

from backend.calendar_schemas import (AuthorizationStart, CalendarPage, CalendarSelection,
    ConnectionStatus, DisconnectResult, EventCreate, EventPage, EventRead, EventUpdate, Identifier,
    CalendarErrorResponse, PreferredCalendarRead, DeletedEventRead, CalendarClientConfig)
from backend.services import calendar as service, calendar_auth as auth
from backend.services.calendar_errors import CalendarFailure


def local_only(request: Request, x_dehaze_calendar: Annotated[str | None, Header(
        alias='X-Dehaze-Calendar',
        description='Enter 1 for POST, PUT, PATCH and DELETE requests. Not required for GET requests.',
    )] = None):
    config = auth.settings()
    if request.url.hostname not in {'localhost', '127.0.0.1', '::1'} or request.client.host not in {'127.0.0.1', '::1'}:
        raise CalendarFailure(403, 'local_development_only', 'Calendar endpoints are restricted to loopback local development.')
    origin = request.headers.get('origin')
    callback = urlparse(config.redirect_uri)
    backend_origin = f'{callback.scheme}://{callback.netloc}'
    if origin and origin not in {backend_origin, 'http://localhost:5173', 'http://127.0.0.1:5173', 'http://127.0.0.1:8000'}:
        raise CalendarFailure(403, 'untrusted_origin', 'Untrusted Calendar request origin.')
    if request.method not in {'GET', 'HEAD', 'OPTIONS'} and x_dehaze_calendar != '1':
        raise CalendarFailure(403, 'calendar_header_required', 'Calendar mutations require X-Dehaze-Calendar: 1.')


router = APIRouter(prefix='/calendar', tags=['Google Calendar (local development)'], dependencies=[Depends(local_only)],
                   responses={code: {'model': CalendarErrorResponse} for code in (400, 401, 403, 404, 409, 410, 428, 429, 502, 503)})


def account(account_id: str):
    if account_id != auth.settings().account_id:
        raise CalendarFailure(403, 'local_profile_mismatch', 'Only the configured local development profile is available; this is not multi-user authentication.')
    return account_id


Account = Annotated[str, Depends(account)]
CalendarID = Annotated[Identifier | None, Query()]
RequestKey = Annotated[str, Header(alias='Idempotency-Key', min_length=8, max_length=128, pattern=r'^[A-Za-z0-9_.:-]+$')]
Version = Annotated[str, Header(alias='If-Match', min_length=1, max_length=256, pattern=r'^"[^"\x00-\x1f\x7f]+"$')]


@router.get('/config', response_model=CalendarClientConfig, response_model_exclude_defaults=True)
def client_config():
    config = auth.settings()
    return {'account_id': config.account_id, 'oauth_callback_uri': config.redirect_uri}


@router.get('/accounts/{account_id}/connection', response_model=ConnectionStatus)
def connection(account_id: Account):
    return auth.status(account_id)


@router.post('/accounts/{account_id}/connect', response_model=AuthorizationStart)
def connect(account_id: Account, response: Response):
    url, browser = auth.connect(account_id)
    response.set_cookie('dehaze_calendar_oauth', browser, max_age=600, httponly=True,
                        samesite='lax', path='/calendar/oauth/callback', secure=False)
    response.headers['Cache-Control'] = 'no-store'
    return {'authorization_url': url}


@router.get('/oauth/callback', response_model=ConnectionStatus)
def callback(response: Response, state: str = Query(min_length=1, max_length=512),
             code: str | None = Query(default=None, max_length=4096),
             error: str | None = Query(default=None, max_length=256),
             dehaze_calendar_oauth: Annotated[str | None, Cookie()] = None):
    response.delete_cookie('dehaze_calendar_oauth', path='/calendar/oauth/callback')
    response.headers['Cache-Control'] = 'no-store'
    return auth.callback(state, dehaze_calendar_oauth or '', code, error)


@router.delete('/accounts/{account_id}/connection', response_model=DisconnectResult)
def disconnect(account_id: Account):
    return auth.disconnect(account_id)


@router.get('/accounts/{account_id}/calendars', response_model=CalendarPage)
def calendars(account_id: Account, page_size: int = Query(default=50, ge=1, le=100),
              page_token: str | None = Query(default=None, max_length=4096)):
    return service.list_calendars(account_id, page_size, page_token)


@router.put('/accounts/{account_id}/preferred-calendar', response_model=PreferredCalendarRead)
def preference(account_id: Account, body: CalendarSelection):
    return service.select_calendar(account_id, body.calendar_id)


@router.get('/accounts/{account_id}/events', response_model=EventPage)
def events(account_id: Account, start: datetime, end: datetime, calendar_id: CalendarID = None,
           page_size: int = Query(default=50, ge=1, le=100),
           page_token: str | None = Query(default=None, max_length=4096)):
    return service.list_events(account_id, start, end, calendar_id, page_size, page_token)


@router.get('/accounts/{account_id}/events/{event_id}', response_model=EventRead)
def event(account_id: Account, event_id: Identifier, calendar_id: CalendarID = None):
    return service.get_event(account_id, event_id, calendar_id)


@router.post('/accounts/{account_id}/events', response_model=EventRead, status_code=201)
def create(account_id: Account, body: EventCreate, idempotency_key: RequestKey, calendar_id: CalendarID = None):
    return service.write(account_id, 'create', idempotency_key, body.model_dump(mode='json'), calendar_id=calendar_id)


@router.patch('/accounts/{account_id}/events/{event_id}', response_model=EventRead)
def update(account_id: Account, event_id: Identifier, body: EventUpdate, idempotency_key: RequestKey,
           if_match: Version, calendar_id: CalendarID = None):
    return service.write(account_id, 'update', idempotency_key, body.model_dump(mode='json', exclude_unset=True),
                         event_id, if_match, calendar_id)


@router.delete('/accounts/{account_id}/events/{event_id}', response_model=DeletedEventRead)
def delete(account_id: Account, event_id: Identifier, idempotency_key: RequestKey,
           if_match: Version, calendar_id: CalendarID = None):
    return service.write(account_id, 'delete', idempotency_key, event_id=event_id, etag=if_match, calendar_id=calendar_id)
