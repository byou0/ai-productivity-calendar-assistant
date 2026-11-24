# Google Calendar backend

Calendar endpoints operate directly on Google Calendar. They do not create or
synchronize local tasks, notes, or reminders. The React Calendar page supports manual
operations; AI calendar tools are not enabled. Interactive schemas are available
at **http://localhost:8000/docs**.

## Local development boundary

The application does not have user authentication. `local-dev` is an explicit
local profile, not an authenticated user. Calendar routes accept only loopback
clients/hosts and the configured profile. Bind Uvicorn to `127.0.0.1`; do not put
these endpoints behind a public proxy. Profile IDs are not passwords or authorization.
Other application endpoints have their existing local-development security model.

The repository and services scope credentials, preferences, OAuth attempts, and
operation keys by profile. Supporting multiple actual users requires application
authentication, authenticated profile ownership checks, production HTTPS/session
protection, and an appropriate secrets store before removing these local restrictions.

## Google Cloud setup

1. Create or select a Google Cloud project and enable **Google Calendar API**.
2. Configure Google Auth Platform branding, audience, and consent. While the app
   is in Testing, add your Google account as a test user.
3. Request these permissions in Data Access:
   - `https://www.googleapis.com/auth/calendar.events`
   - `https://www.googleapis.com/auth/calendar.calendarlist.readonly`
4. Create an OAuth client of type **Web application**. Register this exact
   authorized redirect URI: `http://localhost:8000/calendar/oauth/callback`.
5. Download that client's JSON to `backend/credentials.calendar-web.json`.
   Existing desktop credentials and experimental script tokens are separate;
   they are not imported, modified, or reused automatically.

The scopes allow event operations on accessible calendars and reading the
subscribed calendar list; they do not grant calendar creation or ACL management.
See Google's [scope definitions](https://developers.google.com/workspace/calendar/api/auth)
and [web-server OAuth guide](https://developers.google.com/identity/protocols/oauth2/web-server).
Testing-mode authorizations may expire and require reconnecting; Google controls
token lifetimes and can revoke authorization independently of this application.

## Backend configuration

Add the following optional settings to the root `.env`. Do not overwrite an
existing `.env` or commit it.

```dotenv
GOOGLE_OAUTH_CLIENT_FILE="backend/credentials.calendar-web.json"
GOOGLE_OAUTH_REDIRECT_URI="http://localhost:8000/calendar/oauth/callback"
GOOGLE_LOCAL_ACCOUNT_ID="local-dev"
GOOGLE_TOKEN_ENCRYPTION_KEY="paste-your-generated-Fernet-key-here"
```

Generate a key locally, then copy its output into the private `.env`:

```powershell
.\backend\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep this key stable and back it up securely, separately from database backups.
Losing it makes saved authorization unreadable; restoring the original key or
disconnecting/reconnecting resolves that. `cryptography` is an explicit runtime
dependency alongside the existing Google libraries.

Access/refresh tokens and the PKCE verifier are encrypted in SQLite. The encryption
key stays in backend environment configuration. SQLite also stores account IDs,
calendar preferences, operation fingerprints and event result snapshots; those
snapshots are personal data even though they are not OAuth secrets. Restrict OS
access to `.env`, client JSON and SQLite files. The existing `.gitignore` excludes
all three, including SQLite WAL/journal files. Disconnect removes local credentials
but is not a secure erasure guarantee for old SQLite pages or backups.

## Connect and disconnect

The React app's Calendar page provides Connect/Disconnect, calendar selection, a
seven-day agenda and an event editor. Start the frontend on **http://localhost:5173**
with the backend on **http://localhost:8000** (the backend may bind to 127.0.0.1;
browser-facing URLs must consistently use localhost). The existing Vite `/api`
proxy forwards requests; Calendar requests include cookies and required headers.
Do not set a mixed-host absolute frontend API URL.

Connect opens Google's authorization page in a popup. The main app checks local
connection status every two seconds for up to ten minutes; no Google API calls are
made by these status checks. After success it refreshes the calendars and attempts
to close the popup. If browser isolation prevents closure, close the completed
authorization tab manually. A cancelled/denied popup can be retried with Connect;
Refresh also rechecks connection state. Navigation away stops frontend polling;
returning to Calendar restores the saved backend connection.

The read-only, loopback-protected `GET /calendar/config` endpoint returns only
`account_id` and `oauth_callback_uri`, allowing the client to discover its local
profile and detect hostname mismatches. It exposes no credentials or tokens.

The Swagger procedure remains available:

Start the backend normally, then open **http://localhost:8000/docs** in a browser.
Use `POST /calendar/accounts/local-dev/connect` with header `X-Dehaze-Calendar: 1`.
Click **Try it out** and enter `1` in the `X-Dehaze-Calendar` header field. Swagger
shows this shared field on Calendar routes; it is required for mutations only.
Open its returned `authorization_url` in the **same browser** and grant access.
Google returns to the backend callback, which displays connection status JSON.
Use `localhost` consistently: cookies from `127.0.0.1` do not transfer to `localhost`.
Starting OAuth from PowerShell and opening its link in a different browser will
fail browser binding; begin in Swagger instead.

OAuth uses a ten-minute, single-use state, a browser-bound HttpOnly/SameSite cookie,
and PKCE. A failed token exchange requires a fresh Connect request. Starting a new
Connect invalidates older authorization attempts, clears the previous local token
and preferred calendar, and prevents refresh/callback races from restoring it.
The callback never returns access/refresh tokens. Uvicorn's standard access log
redacts callback queries; configure any additional access log/proxy to redact them
too. Do not enable HTTP/OAuth debug logging containing secrets.

`GET .../connection` reports saved local status without contacting Google. Token
validity/revocation is checked when a calendar request uses or refreshes credentials.
Expired access tokens refresh automatically; invalid grants require reconnecting.
Transient refresh errors retain saved authorization for retry.

`DELETE .../connection`, with `X-Dehaze-Calendar: 1`, removes local authorization
and attempts Google revocation. `revocation_confirmed: false` means revocation
could not be confirmed, including when no usable token was available. If needed,
remove the app manually from your Google account's connected-app permissions.
Local disconnect still succeeds when Google is unavailable or the encryption key
was lost. It cannot cancel an external request already in flight.

## Endpoints

All account paths below start with `/calendar/accounts/{account_id}`. Only the
configured local profile is accepted. Mutations require `X-Dehaze-Calendar: 1`.
Cross-origin browser requests also undergo an origin check. These checks protect
local browser access; they do not authenticate other programs on the same machine.

| Method | Suffix | Behavior |
| --- | --- | --- |
| GET | `/connection` | Saved connection/configuration status and preferred calendar |
| POST | `/connect` | Begin OAuth; set browser cookie and return authorization URL |
| DELETE | `/connection` | Local disconnect and best-effort revocation |
| GET | `/calendars` | One bounded page of subscribed calendars |
| PUT | `/preferred-calendar` | Set `{"calendar_id":"..."}` or clear with null |
| GET | `/events` | Bounded event page using required `start` and `end` query values |
| GET | `/events/{event_id}` | Current event, including ETag |
| POST | `/events` | Create an event; requires `Idempotency-Key` |
| PATCH | `/events/{event_id}` | Partial edit; requires `Idempotency-Key` and `If-Match` |
| DELETE | `/events/{event_id}` | Delete; requires `Idempotency-Key` and `If-Match` |

Google's browser callback is `GET /calendar/oauth/callback`; it is not an account
selection endpoint. State resolves the profile securely on the backend.

Event operations accept a `calendar_id` query parameter. Omission uses only an
explicitly saved preference; otherwise it is a validation error. Google aliases
such as `primary` are resolved to canonical IDs before journaling. A preferred
calendar must grant writer/owner access. Event reads require reader/writer/owner
access; free/busy-only access is insufficient. Each operation rechecks access.

Lists accept `page_size` (1–100, default 50) and optional `page_token`. Calendar
and event results return `next_page_token`; request subsequent pages explicitly
with the same query/range. No unbounded automatic pagination occurs. Event ranges
require offset-aware timestamps, increasing and at most 366 days. Lists expand
recurring occurrences, sort by start time and omit cancelled events. Google's
range semantics include events overlapping the requested range, rather than only
events starting within it. See [events.list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list).

### Example requests

After connecting in the browser, PowerShell can use the local API directly:

```powershell
$calendarBase = 'http://localhost:8000/calendar/accounts/local-dev'
$calendarHeaders = @{ 'X-Dehaze-Calendar' = '1' }
Invoke-RestMethod "$calendarBase/calendars"
Invoke-RestMethod "$calendarBase/preferred-calendar" -Method Put -Headers $calendarHeaders -ContentType 'application/json' -Body '{"calendar_id":"primary"}'
Invoke-RestMethod "$calendarBase/events?start=2026-11-01T00:00:00Z&end=2026-12-01T00:00:00Z&page_size=25"
```

Timed event request body:

```json
{
  "title": "Project review",
  "description": "Review the current prototype",
  "location": "Study room",
  "start": {"date_time": "2026-11-20T14:00:00-05:00", "timezone": "America/New_York"},
  "end": {"date_time": "2026-11-20T15:00:00-05:00", "timezone": "America/New_York"}
}
```

Submit that JSON to `POST .../events?calendar_id=primary`, with both mutation headers:

```text
X-Dehaze-Calendar: 1
Idempotency-Key: a-new-UUID-for-this-operation
```

For all-day events, supply `start: {"date":"2026-11-20"}` and
`end: {"date":"2026-11-21"}`. End dates are **exclusive**. No timezone is attached
to date-only values. Timed endpoints require an explicit IANA zone and matching
UTC offset, including DST. Nonexistent local times are rejected; an explicit offset
distinguishes repeated fall-back times. No duration, zone or destination is invented.

The event response includes `id`, `calendar_id`, `etag`, `title`, `description`,
`location`, `start`, `end`, `status`, `html_link`, `recurring_event_id`, and
`organizer_self`. Read `start`/`end` use Google's `date` or `dateTime`/`timeZone`
representation; request bodies use the validated `date_time`/`timezone` names above.

To edit, send `PATCH .../events/{id}?calendar_id={calendar_id}` with a new
`Idempotency-Key`, `If-Match` containing the exact quoted ETag, and for example:

```json
{"title": "Updated project review", "description": null}
```

Omitted fields survive; null clears description/location. Title/start/end cannot
be null. The merged interval is validated. Supply both endpoints when switching
between all-day and timed. Deleting uses the same headers and returns
`{"deleted":true,"calendar_id":"...","event_id":"..."}`. This API does not
provide confirmation or Undo: a direct DELETE is an explicit authorized deletion.
Future AI tools must enforce their own approved confirmation policy before calling
the shared service.

## Reliability and errors

The event dialog uses the current event ETag retrieved on opening. An external
edit produces a stale-version error rather than an overwrite; use Reload latest
event, review the new state, and save again with a new operation key. All-day
form dates include the last day; the client converts it to Google's exclusive end.
Timed inputs use the browser timezone automatically, reject DST gaps and offer
first/second occurrence choices only for repeated times. Text-only edits preserve
the original event endpoints/timezone instead of rewriting them.

Uncertain write requests are held in browser session storage with their exact
payload, key and ETag. Resume request / Retry same request recovers the original
operation after navigation or reload. No automatic request replay occurs. While
unresolved, the UI blocks other event writes and disconnect to avoid duplicate
creates. Closing the dialog retains recovery state. Successful writes or definitive
rejections clear it. Session storage contains event drafts (personal data), not
OAuth tokens, and is cleared when the browser session ends. If storage is blocked,
in-memory retries work but reload recovery is unavailable. A manually closed
session can therefore lose an uncertain operation: inspect Google Calendar before
creating it again. The server idempotency ledger remains authoritative.

Each Google transport request has a 15-second timeout; library retries are disabled
and credential refresh is bounded. One HTTP operation can make several Google calls
(access validation, current event, mutation/recovery). `If-Match` is enforced both
against the retrieved event and by Google at mutation time. Stale versions return
409 without overwriting the remote change. This uses the official client fallback
because `gcsa`'s convenience mutation methods do not expose conditional headers.
See Google's [ETag guide](https://developers.google.com/workspace/calendar/api/guides/version-resources).

Operation keys are scoped to the profile and bound to connection generation,
canonical calendar, operation, target/version and validated payload. Reuse the
**same key and body** after a timeout; use a new key for a new intent. A matching
successful retry returns the recorded result. Reusing a key for different arguments
returns 409. Concurrent requests with the same key are leased for 120 seconds;
after a process crash, wait for lease expiry before retrying. Results and keys
persist across restarts and are not automatically pruned.

Creates have a deterministic Google-compatible event ID plus a private operation
marker, so an uncertain insert can be recovered without creating another event.
Updates carry a marker to recognize an already-committed edit after a lost response.
A deletion retry treats absence as success only after a potentially committed
deletion; a first request for a missing event returns not found. Recovery cannot
prove which actor removed an event, and another edit after a successful mutation
may change the eventual state. A previously recorded result is a snapshot, not a
fresh read. Retrieve the event again for current state.

Service errors use:

```json
{"detail":{"code":"stale_event","message":"This event changed. Retrieve it again before editing or deleting.","retryable":false}}
```

| HTTP | Meaning |
| --- | --- |
| 400 | Invalid/expired/replayed OAuth state or denied/incomplete authorization |
| 401 | Google authorization expired/revoked; reconnect |
| 403 | Untrusted/local-profile request, insufficient calendar rights, or unowned/locked event |
| 404 / 410 | Missing, inaccessible, deleted or cancelled Google resource |
| 409 | Disconnected account, stale ETag, key conflict, in-progress request, or unsupported series/type |
| 422 | Invalid body/range/timezone, missing headers, or absent calendar selection |
| 428 | Missing exact event version when calling the shared service directly |
| 429 | Google quota/rate limit; honor `Retry-After` and reuse the operation key |
| 502 / 503 | OAuth exchange failure, configuration/key issue, network failure, or unavailable Google service |

FastAPI request-validation errors retain the normal `detail` list. Google error
payloads and secrets are not passed through to clients. Calendar responses use
`Cache-Control: no-store` and `Referrer-Policy: no-referrer`.

## Boundaries and limitations

- SQLite intent/result commits and Google writes are **not atomic together**.
  Stable IDs, markers, ETags, leases and retry keys provide practical recovery,
  not exactly-once execution across all external failures. Other external editors
  can still change/delete events. Disconnect cannot cancel a write already sent.
- Writes are restricted to unlocked ordinary events organized on the selected
  calendar. Editing/deleting an entire recurring series or a special event type
  needs an explicit future workflow. Individual ordinary occurrences are supported.
- Attendee management, recurring-series creation, calendar/ACL creation, invitations,
  synchronization, and watches/webhooks are not exposed. Writes request
  `sendUpdates=none`; this is not a guarantee that Google will never send emails.
  New events disable inherited reminder defaults. Calendar notifications are separate
  from this application's reminders and notification delivery.
- The local operation ledger stores result snapshots, not a synchronized event
  database. No task/reminder rows are populated or altered by Calendar services.
- A live Google authorization round trip is a manual verification step. Automated
  tests use synthetic temporary SQLite databases and mocked Google APIs only.

## Source boundaries

`api/calendar.py` handles HTTP/local access and cookies. `calendar_schemas.py`
validates requests and defines responses. `services/calendar.py` provides shared
operations; `calendar_google.py` owns the Google client/ETag/error boundary;
`calendar_auth.py` owns OAuth/encryption/refresh; `calendar_logging.py` redacts
callback access logs. `repositories/calendar.py` owns additive SQLite tables
`calendar_accounts`, `calendar_oauth_states`, and `calendar_operations`.
Existing tables and experimental credentials/tokens are preserved.
