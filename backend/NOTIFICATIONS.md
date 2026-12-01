# Notification scheduling and delivery

## Operation

Notifications use the existing SQLite connection/transaction conventions. Startup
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

APScheduler runs one coalescing wake-up job every 15 seconds. Its memory job store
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

## Local profile and deployment

There is **no application authentication or multi-user task isolation**. The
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

A later PostgreSQL migration must port the additive tables, uniqueness constraints,
transaction fencing, parameter syntax and SQLite JSON queries. It must preserve
delivery/receipt identities and introduce authenticated source ownership; no
PostgreSQL migration is included here.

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
