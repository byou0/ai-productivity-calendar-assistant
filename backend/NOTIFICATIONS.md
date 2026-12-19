# Notification scheduling and delivery

## Operation

SQLite notifications use the existing connection/transaction conventions. PostgreSQL uses owner-scoped repositories and a separate dispatcher as documented below. Startup
adds notification tables without rebuilding or deleting existing task, routine,
conversation or Calendar data:

- `notification_rules`: server-owned local profile, source kind/ID, timezone,
  explicit time or relative offset, date-only hour, enabled state, revision,
  request fingerprint, optional originating action and Calendar generation.
  Source creation timestamps prevent a reused SQLite numeric ID from inheriting
  an old rule; a new source requires a new explicit opt-in.
- `notifications`: stable delivery key, rule revision/occurrence, scheduled and
  delivered timestamps, source version, trusted navigation target, processing
  status (`scheduled`, `delivered`, `cancelled`) and read timestamp.
- `notification_browser_receipts`: device delivery claims, independent of read state.
- `notification_worker_leases`: fenced, expiring processor ownership.
- `notification_workspace`: binds this database's notifications to one local profile.

The Railway combined worker runs notification scans every 60 seconds. The
standalone notification worker and SQLite scheduler retain 15-second defaults.
APScheduler uses coalescing wake-up jobs; its memory job store
contains no user schedules. The database is authoritative; a scan materializes
only the latest outstanding and next unmarked occurrence per enabled rule, then
atomically publishes due in-app records. Unique keys prevent repeated processing
from creating duplicate deliveries. Completion/skip, pause, archive, source
deletion, schedule edits and disabled rules invalidate affected records without
deleting audit history. Undo can restore an eligible occurrence notification;
foreground delivery receipts prevent repeating an already displayed alert.

On startup, an immediate scan recovers overdue work. Shutdown waits for the active
job. A five-minute database lease fences overlapping processes; a killed worker
may delay takeover until that lease expires. Interrupted transactions roll back,
and committed deliveries are not published again on restart. Batches are bounded
to 100 rules, including at most five Calendar reads. Retained history is paginated;
no unbounded future occurrence expansion occurs.

## Reminder policy

- No dated task acquires a reminder automatically. Creation offers an unchecked
  app-reminder control; existing eligible item/routine/event editors also expose
  saved-schedule reminder settings. Undated intentions and passive routines have
  no inferred trigger.
- Date-only rules use the displayed, accepted hour (initially **9 AM**) in the
  applicable timezone, not an invented midnight deadline. Timed schedules retain
  exact instants. Relative offsets are elapsed minutes before that instant.
- Existing exact pending task/note reminders are already user instructions and
  are bridged into delivery rules, not duplicated as tasks. Their date-only default
  is 9 AM, visible in Notifications and editable per rule. Legacy unresolved
  reminder windows are not scheduled. Instruction lifecycle and notification
  delivery/read state remain separate; delivery does not edit task/reminder revisions.
- Recurring tasks and scheduled routines reuse the existing recurrence selection,
  anchors, completed/skipped marks and pause behavior. No duplicate parent tasks
  or routine-completion history is generated.
- DST gaps resolve forward via UTC and ambiguous local hours use the first fold,
  consistent with recurrence. Notification offsets never change recurrence anchors.
- Calendar rules reference exact calendar/event IDs and reuse the existing OAuth,
  timeout and event-read service. Calendar defaults and event overrides are checked;
  app alerts are suppressed when Google already manages reminders. No Google
  reminder settings, events or tasks are created/changed by the scheduler.

Calendar data is checked at most once per minute per rule, with persisted cooldowns
respecting `Retry-After`. Failed verification never publishes a Calendar alert.
Local Calendar writes invalidate cached scheduling immediately; external changes
are detected on a later scan. Availability and external updates cannot be atomic
with SQLite, so delivery is best effort against concurrently changing Google data.
Disconnected/reconnected generations are hidden immediately and require review.

## Confirmation and Undo

The existing fixed action confirmation includes optional reminder controls for
eligible task, routine and event creation. Defaults are off. The same confirmation
submits validated settings alongside its persisted interaction/control IDs; retries
retain the same selection. Free-text confirmation without settings adds no rule.
Ordinary unambiguous automatic actions still execute without new confirmation steps.

Internal source creation plus accepted rule creation share the action savepoint.
Failure rolls both back, and authoritative results record the attached rule.
Undo disables that rule and cancels its deliveries in the same transaction. Later
manual rule edits cause a conflict instead of silently discarding those changes.
An independently added reminder must be disabled before Undo can delete its source.
Schedule/occurrence Undo uses the existing journal; reconciliation restores the
corresponding eligible scheduling state.

Google writes cannot share a SQLite transaction. If the event succeeds but the
app rule cannot be saved (including existing Google alerts), the successful event
result is retained with a visible reminder warning. It is not falsely reported as
an event failure or recreated on retry. Review reminder settings separately.

## API and interface

- `GET /notifications?limit=30&offset=0`: delivered inbox and unread count.
- `DELETE /notifications/{id}`: persistently dismiss an alert (idempotent while retained).
- `PATCH /notifications/{id}/read`: `{ "read": true }` or false.
- `GET /notifications/{id}/target`: validate the current source binding before navigation.
- `GET /notifications/rules`: bounded rule pages; optional source/calendar filters.
- `POST /notifications/rules`: source kind/ID, optional Calendar ID, source revision
  or ETag, UUID request ID, enabled flag and timing.
- `PATCH /notifications/rules/{id}`: expected rule revision and changed settings;
  omitted settings are preserved. Only explicit user actions enable new rules.
- `POST /notifications/browser-claims`: device UUID and session start timestamp.

Relative example (use real current IDs/revisions from the relevant source):

```json
{
  "source_kind": "item",
  "source_id": "1",
  "expected_revision": "current-source-revision",
  "request_id": "d764b41e-a5f9-4e88-a777-62a69f580b57",
  "enabled": true,
  "offset_minutes": 60,
  "date_hour": 9,
  "timezone": "America/New_York"
}
```

The bell polls while the app is open and exposes read/unread controls, source
navigation and reminder settings. Browser permission is requested only by clicking
Enable browser alerts. Denied/unsupported browsers retain the in-app inbox.
Foreground alerts use persistent server claims and stable tags across polls/tabs
and refreshes. Claim-before-display provides at-most-once attempts per device;
a browser crash or unsupported constructor after claiming can lose an OS alert,
but the in-app record remains. Old backlog is not replayed as browser alerts on
every app open. Closing the app stops browser alerts, not database scheduling.

## SQLite local profile and deployment

SQLite mode has **no application authentication or multi-user task isolation**. The
server selects the existing `GOOGLE_LOCAL_ACCOUNT_ID`; clients cannot select a
notification owner. Inbox/rule/receipt queries are account-scoped and a database
bound to another profile fails closed. Use separate databases for separate local
profiles. Google connection generations also guard old Calendar notifications.
This is not a substitute for authenticated ownership checks across all sources.

Install `backend/requirements.txt` in the backend virtual environment. Local
single-worker FastAPI starts the scheduler by default. Set
`NOTIFICATIONS_SCHEDULER_ENABLED=0` to disable it in API workers, and run exactly
one dedicated processor with:

```powershell
python -m backend.notification_worker
```

For Railway/Render, use an always-running process and persistent storage. Optional
`SQLITE_DATABASE_PATH` selects a file on an already mounted writable volume; omit
it to keep the existing local file. API and worker must access the **same file**.
Independent service-local volumes are not a shared database. Use a single service/
instance with one scheduler for the current SQLite deployment; horizontal scaling
needs a shared production database and proper authentication first. Sleeping/free
instances delay processing until they wake. Do not expose this local-profile API
publicly as a multi-user service.

PostgreSQL support, authenticated ownership and production worker configuration are described below. SQLite-specific queries are confined to the SQLite repositories; no SQL-replacement shim is used.

## Implementation files

The notification implementation is split across `notification_schemas.py`,
`repositories/notifications.py`, `services/notifications.py`,
`services/notification_scheduler.py`, `services/notification_actions.py`,
`api/notifications.py`, and the dedicated `notification_worker.py` entry point.
Startup/schema initialization and existing item/routine creation, confirmation,
Calendar metadata/invalidation and Undo paths call these shared services.

Frontend integration uses `NotificationCenter`, `ReminderChoice`,
`SourceReminderSettings`, the shared API helpers, and browser-notification helpers.
The existing item/routine/event editors and shared Chat response controls host these
components; Quick Capture and full Chat retain the same conversation/action system.

## Future Web Push

Add a service worker, authenticated per-device subscriptions, server-side VAPID
secrets and a separate durable transport outbox/attempt ledger. Delivery must handle
expired subscriptions (404/410), bounded retry/backoff, consent changes and endpoint
ownership. Keep push receipts separate from in-app read state. Web Push and email
are not implemented.

Provider references: [APScheduler 3.x lifecycle](https://apscheduler.readthedocs.io/en/3.x/userguide.html),
[browser Notifications API](https://developer.mozilla.org/en-US/docs/Web/API/Notifications_API),
[Google reminder defaults](https://developers.google.com/workspace/calendar/api/concepts/reminders).


## PostgreSQL deployment

Migration **0005_notifications.sql** adds `notifications.dismissed_at`, an enabled-rule index, and the bounded `app.claim_notification_work(uuid)` dispatcher. It does not delete records, change credentials, or weaken forced RLS. Do not edit applied migrations 0001?0004. Startup requires 0005 before this version can serve PostgreSQL requests.

The API uses only `DATABASE_URL` and verified Supabase JWT identity. Rules, inbox pages, read/unread, dismissal, navigation and browser receipts retain the existing HTTP contracts and owner predicates. `account_id` is the verified Auth UUID, not `GOOGLE_LOCAL_ACCOUNT_ID`. The SQLite profile singleton is not used in PostgreSQL.

**No notification scheduler runs in PostgreSQL API processes.** Run a separate Railway worker service or Render Background Worker from the same checkout:

```text
python -m backend.notification_worker
```

The standalone notification worker wakes every 15 seconds, starting immediately.
Railway uses `python -m backend.background_worker` to combine notification dispatch
and temporary-conversation cleanup, with `NOTIFICATION_POLL_INTERVAL_SECONDS=60`;
see [RAILWAY.md](RAILWAY.md). The database, not APScheduler memory, owns all schedules
and delivery state. Multiple workers are safe: bounded dispatch locks owner rows
with `SKIP LOCKED`, then records a five-minute token-fenced owner lease. Processing
checks that lease and rule revision in each publishing transaction. A stopped
worker's work is recoverable after lease expiry. Each dispatch claims at most ten
owners, and each owner processes at most 100 rules and five Calendar reads. This
is polling with bounded lag, not precise real-time delivery.

The worker uses two restricted connections:

- `NOTIFICATION_MAINTENANCE_DATABASE_URL`: execution-only dispatch role. It can execute only `app.claim_notification_work(uuid)` and has no direct application-table/sequence access, role memberships, superuser or BYPASSRLS privileges. The hardened SECURITY DEFINER function has fixed `pg_catalog` search_path, no dynamic SQL or caller-selected user IDs, bounded work, and no PUBLIC/API execution grants. It returns only leased owner IDs.
- `DATABASE_URL`: the ordinary restricted application connection. The worker derives its internal identity only from dispatcher claims and processes each owner through the existing transaction-local RLS context. This connection cannot enumerate global work. No worker path uses `MIGRATION_DATABASE_URL` or Supabase service-role credentials.

### One-time provisioning

Use an administrative migration session, not the application's runtime connection. Create the dedicated login once, with a separately assigned private password:

```sql
CREATE ROLE dehaze_notification_maintenance LOGIN NOSUPERUSER NOBYPASSRLS
 NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
```

Assign its password securely with your database tooling; never put the password in committed SQL. If the role exists before migration 0005, that migration grants only schema USAGE and function EXECUTE. If provisioning the role afterward, apply these two grants explicitly:

```sql
GRANT USAGE ON SCHEMA app TO dehaze_notification_maintenance;
GRANT EXECUTE ON FUNCTION app.claim_notification_work(uuid) TO dehaze_notification_maintenance;
```

Then run the existing explicit migration runner from repository root:

```powershell
backend\.venv\Scripts\python.exe -m backend.postgres.migrate
```

Configure the worker's private dispatch URL in `.env`/hosting secrets. Supabase Session pooler usernames are project-qualified: `dehaze_notification_maintenance.PROJECT_REF`, with the matching role password and TLS (`sslmode=require`). Do not change the working API/migration URLs. Restart FastAPI only after migration succeeds, then start the separate worker.

The API remains usable without dispatch credentials after migration, but server-side notification generation requires the worker. An explicitly started worker fails closed if its credentials, grants or migration state are invalid. No elevated fallback is attempted. Do not expose maintenance or migration secrets to Vercel/React. Remove migration credentials from hosted API/worker environments; use them only for explicit migrations. Size connection pools for both services; `POSTGRES_POOL_MAX_SIZE=2` is a reasonable starting worker setting.

Calendar reminder verification needs the same stable Google token-encryption key and Calendar configuration as the API, so existing encrypted per-user tokens can refresh. It never creates or changes Google events. Calendar errors retain retry cooldowns; disconnected generations are hidden immediately. Successful external event creation cannot be atomic with saving its app reminder: failures retain the successful event and display a reminder warning. Local task/routine creation and accepted reminder rules share a transaction. Undo cancels attached rules and refuses to overwrite later rule edits.

### Frontend and acceptance

The existing bell, settings, optional creation/confirmation reminders and foreground alerts are enabled in PostgreSQL mode. Browser alert preference/device IDs are account-scoped. Late requests are fenced by the shared transport, and active foreground alerts close on logout/account changes. Permission is requested only after explicit Enable browser alerts; denied permission never disables the in-app inbox. Dismissal persists across scans/reloads; marking read remains separate.

After applying 0005 and starting the worker:

1. Sign in, create a dated task with its optional reminder enabled. Pick a timing shortly in the past for an isolated test item, or wait for an upcoming trigger. Within a scan/poll interval verify the bell count and saved title/time.
2. Mark read/unread, refresh, then dismiss; confirm dismissal persists. Check Manage reminders can edit/disable a rule and rejects stale revisions.
3. Complete a recurring occurrence before its reminder, or pause a scheduled routine. Verify that occurrence does not produce an alert. Passive routines never get inferred reminders.
4. Explicitly enable browser alerts. A newly delivered test notification should appear at most once per account/device, including after reload. Permission denial must leave in-app notifications working.
5. Switch accounts: inbox, preferences, pending requests and alerts must remain isolated. Undo a test AI creation with an accepted reminder; its rule and deliveries should be cancelled.
6. Calendar testing uses mocked services automatically. Any live test must use a separately authorized test event/calendar; the scheduler itself performs reads/token refresh only.

### Verification and limits

Run PostgreSQL integration tests only with `TEST_POSTGRES_ADMIN_URL` pointing to disposable local PostgreSQL (CREATEDB/CREATEROLE needed). Fixtures never target hosted Supabase. OpenAI and Google are mocked. Useful commands:

```powershell
backend\.venv\Scripts\python.exe -m unittest backend.postgres.tests.test_notifications_postgres -v
backend\.venv\Scripts\python.exe -m unittest discover -s backend/postgres/tests -t .
# For SQLite tests, set DATABASE_URL empty in the test process.
backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests
cd frontend
node --test tests/*.test.js specs/*.test.js
npm.cmd run lint
npm.cmd run build
```

Existing explicit pending reminders, including eligible imported reminders, are bridged on the first worker scan; ordinary dated tasks do not gain reminders automatically. Date-only saved reminders use the displayed 9 AM default until edited. Delivery does not change task/reminder completion state.

Browser delivery remains foreground best effort: closed tabs receive no browser alert, and a crash after receipt claim may suppress a popup while leaving the in-app record intact. There is no Web Push or email. Google-side changes are eventually observed; no SQLite/PostgreSQL transaction can make external Calendar availability atomic. Delivery/history retention is unchanged; no destructive cleanup is added.
