# Backend

FastAPI serves the dashboard and Chat APIs. Authenticated PostgreSQL workspaces
store application records, conversation history, action results, and pending
interactions with owner isolation. SQLite remains available for single-workspace
local development. Manual edits and agent actions reuse shared validation and services.

`DATABASE_URL` selects the authenticated PostgreSQL backend. Production API,
worker, secret and redirect configuration is documented in
[DEPLOYMENT.md](DEPLOYMENT.md); notification operations are in
[NOTIFICATIONS.md](NOTIFICATIONS.md).

## Run

From the repository root, after the [initial setup](../README.md#run-locally):

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

Run as `backend.main:app` from the root rather than launching `main.py` directly.
Interactive request/response schemas: http://127.0.0.1:8000/docs.

Google Calendar's optional backend endpoints, OAuth setup, request examples and
limitations are documented in [CALENDAR.md](CALENDAR.md). Use
http://localhost:8000/docs for its browser-bound OAuth flow, or connect through the
React Calendar page on localhost. Calendar events remain separate from local tasks
and reminders. Chat and Quick Capture use the same Calendar services through
validated agent tools.

## Configuration

Copy the root `.env.example` to `.env` if needed. Process environment variables
take precedence over `.env`. Restart the backend after changing configuration.

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENAI_API_KEY` | Unset | Enables AI Chat; manual features do not require it |
| `OPENAI_MODEL` | `gpt-6-luna` | Responses API model; Luna uses reasoning effort `none` |
| `AI_CONFIRMATION_THRESHOLD` | `5` | Number of affected item/reminder records requiring confirmation |
| `UPCOMING_WINDOW_DAYS` | `7` | Automatic task window: today through this many calendar days ahead, inclusive (0–366) |
| `ORGANIZATION_TIMEZONE` | `UTC` | Fallback IANA zone for clients that do not supply their timezone |
| `AI_USAGE_LOG` | `0` | Set `1` for content-free terminal usage summaries |
| `AI_COMPACT_CONTEXT` | `1` | Leave enabled normally; `0` disables model-facing snapshot/schema compaction for diagnosis |

API keys remain server-side. Selected conversation history and relevant retrieved
records are sent to OpenAI with `store=False`.

## API

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/` | Health message |
| POST / GET | `/items` | Create / list tasks and notes |
| GET / PATCH / DELETE | `/items/{id}` | Retrieve / update / delete an item |
| POST | `/captures` | Preserve text and create an editable Inbox note |
| GET | `/captures/{id}` | Original text and remaining linked items |
| GET / POST | `/items/{id}/reminders` | List / create attached reminders |
| PATCH / DELETE | `/reminders/{id}` | Update / delete a reminder |
| POST / GET | `/chat/conversations` | Create / list conversations |
| GET / DELETE | `/chat/conversations/{id}` | Restore / delete a conversation |
| POST | `/chat/conversations/{id}/promote` | Idempotently make a temporary conversation permanent |
| POST | `/chat/conversations/{id}/messages` | Submit a message |
| POST | `/chat/conversations/{id}/turns/{turn_id}/retry` | Explicitly retry the latest failed reply |

### Items and captures

`GET /items` supports `section`, `type`, and `archived` filters. The default excludes
archived records; `archived=true` returns archived records only. Lists are ordered
by creation time and ID, newest first.

### Automatic organization

Items persist a base `section` and independent `section_mode` (`automatic` or
`manual`). Reads expose the current effective section as `section` and retain
the base as `stored_section`. Automatic organized tasks with exact deadlines are
In Focus when overdue or due today through seven calendar days ahead; later
deadlines belong On the Horizon. Date-only deadlines remain local calendar dates;
exact instants use the caller's timezone. Flexible windows, undated tasks, notes,
and unresolved Inbox items retain their contextual base placement. Completion
always displays Cleared; existing note-completion restrictions remain unchanged.

Manual placements persist through deadline edits, completion and reopening.
An explicit active `section` in a manual request pins that placement. Set
`section_mode: "automatic"` to release a pin, or `"manual"` to keep the current
visible placement. New requests that explicitly supply a section retain the
existing manual API behavior unless they also choose automatic mode. AI-inferred
sections remain automatic; they do not count as explicit user placements.
The dashboard's manual task-entry form sends automatic mode explicitly: its initial
selection is a starting category, not a permanent pin. Later editor moves pin the
category. A conditional Reset to automatic action releases it on Save changes.

`GET /items`, `POST /items` and `GET/PATCH /items/{id}` accept an optional
IANA `timezone` query parameter; the dashboard sends its browser timezone, and
agent operations use the conversation timezone. Reads derive categories without
updating rows, timestamps or revisions. Filtering happens on the effective section
before pagination; existing creation-time sorting is preserved. The dashboard
refreshes item data every minute while visible and on tab focus/visibility return.

The additive migration preserves existing explicit/unknown placements as manual.
Existing inferred/default placements become automatic. It runs once when adding
`section_mode`; restarting does not reset later choices. Existing records can opt
into automatic organization through Item details. No scheduler/model calls or
additional task-creation dates are required. Restart after configuration changes.

PATCH changes only supplied fields. Explicit null clears nullable fields; required
fields cannot be null. `completed=true` moves a task to Cleared; `completed=false`
reopens it in its last organized task section, falling back to In Focus. An explicit
active section overrides that destination. Notes cannot be completed. Archiving
preserves section and completion state.

Deadlines use one structured precision: `due_date`, `due_at`, or the inclusive pair
`due_window_start`/`due_window_end`. `due_text` preserves wording and can stand alone.
Dates use `YYYY-MM-DD`; exact timestamps require an offset and normalize to UTC.
When changing precision, explicitly clear conflicting fields with null.

`POST /captures` accepts `{"text": "Consider the project scope"}` and returns
`capture` and `items`. Original text is retained when linked items are edited or
deleted. AI-created items also retain original input; one capture may link to
multiple items.

### Reminders and revisions

A new reminder requires exactly one of `remind_date` (date-only sticky) or
`remind_at` (exact timed), plus an IANA `timezone`. `remind_text` preserves wording.

```json
{"remind_date": "2026-11-20", "timezone": "America/New_York", "remind_text": "Friday"}
```

A date-only reminder needs no time. Flexible windows/text alone are not valid new
schedules. Existing records marked `legacy_unresolved=true` remain readable and
can be dismissed or deleted; restoration requires resolving their schedule and
timezone. Exact pending reminders are processed by the persistent notification service;
date-only reminders use the documented 9 AM default (editable in Notifications).

Deleting an item deletes its attached reminders. Completion/archive retain them.
Updates accept `expected_revision`; stale tokens return 409. Browser editors send
the loaded revision. DELETE accepts the same token as a query parameter. Missing
item/reminder IDs return 404; successful deletion returns 204.

## Chat and agent actions

Chat and Quick Capture share model-facing interaction safety guidance for harmful
requests, privacy, untrusted content and supportive refusals. See
[AI_SAFETY.md](AI_SAFETY.md) for scope, tests and limitations; action authorization
remains enforced separately by the backend.

The following tool list describes SQLite development mode. PostgreSQL uses an
explicit capability allowlist; permanent item deletion is manual-only there.
See [POSTGRES.md](POSTGRES.md) for supported PostgreSQL operations.

Available SQLite tools:

- Read: `find_items`, `get_item`, `get_capture`, `list_reminders`, `get_reminder`.
- Write: `create_item`, `update_item`, `delete_item`, `create_reminder`,
  `update_reminder`, `delete_reminder`.
- Interactions: `request_clarification`, `resolve_interaction`.
- Calendar read: `calendar_status` (includes preferred calendar), `list_calendars`,
  `list_calendar_events`, `get_calendar_event`.
- Calendar write: `create_calendar_event`, `update_calendar_event`,
  `delete_calendar_event`. See [CALENDAR.md](CALENDAR.md#agent-access).

For reminder capture, the agent searches for a matching item first. It reuses one
confident match, asks about multiple plausible matches, or creates the missing
parent item and its attached reminder in the same plan. A reminder date does not
automatically become a task deadline. A date without an hour creates a sticky
date-only reminder. See [Notification scheduling](NOTIFICATIONS.md) for delivery defaults,
foreground alerts, saved rules and deployment limits.

Relative dates use the submitted IANA timezone and the current server clock.
Weeks start Monday. `next <weekday>` means that weekday in the next Monday–Sunday
week; an unqualified weekday means its upcoming occurrence, including today.
Context that materially contradicts this convention requires clarification.
Successful replies show the resolved date. Clarification uses one question block
with optional suggestions and accepts conversational answers.

The agent interprets informal references and scheduling context. Explicit section
choices are preserved; inferred placement can change with deadline/urgency context.
Deadlines and reminder triggers remain independent. Ambiguous targets or reminder
dates require clarification. Search is literal substring matching, with model-directed
alternative queries; pages default to 10 records, maximum 25, offset up to 200.

The complete action plan is assessed before writes. Deletion, broad/high-impact
plans, whole retrieved collections, and the configured record threshold require
confirmation. Previews expire after 15 minutes and are revalidated against current
revisions, including attached-reminder changes. Stale previews execute nothing.
Independent successes remain visible if another action fails. Semantic interpretation
is model-driven; schema, revision, deletion and count safeguards are backend-enforced.

### Submission and recovery

Conversation creation accepts optional `is_temporary` (default false). Existing
conversations migrate to permanent. Quick Capture sends true only when submitting
its first message; rendering the compact composer does not create a conversation.
`GET /chat/conversations` lists permanent conversations only. Temporary conversations
remain readable by ID and use the same messages, tools, action journals, interaction
controls, revision checks and submission/retry keys as full Chat.

Promotion changes the existing row in place, preserving ID, messages, pending
clarifications/confirmations and action history. It is safe to repeat or perform
during a processing turn. Repeating conversation creation never downgrades a
promoted conversation or implicitly promotes an existing temporary one. Temporary captures expire after 24 hours since the last accepted user message
(or edited replacement). Reads, retries, Undo, and worker completion do not renew
that window. New capture retires the prior temporary session through the backend;
Continue in AI Chat promotes it in place before expiration. Permanent chats do not
expire. Ended sessions reject reads, submissions, promotion, retries, and Undo
with `conversation_expired` (409).

A 60-second APScheduler wake-up performs bounded cleanup. Active processing and
uncertain external actions/Undo defer history deletion. Created workspace records
survive; lightweight conversation tombstones prevent replay/recreation. Existing
pre-upgrade conversations are protected from automatic deletion. Inspect them
without initialization or writes using:

```powershell
python -m backend.temporary_conversation_report --source backend/productivity.sqlite3
```

PostgreSQL cleanup additionally requires backend-only
`CHAT_MAINTENANCE_DATABASE_URL` for the execution-only maintenance login. It never
uses the ordinary API connection or migration credentials. Missing maintenance
configuration disables background cleanup with a warning while request expiration
continues. See [PostgreSQL configuration](POSTGRES.md#temporary-quick-capture-retention).

Set `CHAT_CLEANUP_ENABLED=0` to disable the wake-up job; server-side expiration
remains enforced. No historical bulk deletion is authorized by this upgrade.

Creating a conversation requires `client_conversation_id`. A message requires
`client_message_id` and `text`, with optional IANA `timezone` and `source`. Responses
contain stable turn/message IDs and a version 1.0 envelope with text, error,
action-result, and interaction blocks. Full schemas are available in `/docs`.

Accepted text is saved before provider requests. Duplicate submission/retry keys
reuse existing results; mismatched submissions return 409. One turn processes per
conversation. Retry uses a new `retry_request_id`, retains message IDs, and does not
repeat committed writes. It can incur another provider request. An unresolved reply
blocks later submissions; expired processing becomes a saved error on the next read.
Reload/navigation never resubmits actions.

Tool-budget failures can be retried in the same conversation. Uncommitted proposals
are replanned; finalized plans stay locked and successful mutations are never
replayed. After recovery of a finalized plan, the model only summarizes the saved
outcomes. Partial success remains visible through individual action results.

A saved clarification or confirmation is a complete assistant reply even without
ordinary text. Its controls and free-text replies remain usable after reload and
promotion. Legacy empty-response failures with valid saved questions are repaired
on restoration without calling the model or replaying tools. Genuine failures
cancel their pending controls before retry; expired/superseded controls cannot
execute. The original request cannot answer its own question during a retry.

Deleting a conversation refuses active processing (409) and otherwise returns 204,
including repeat deletion. Messages and Chat metadata are removed; tasks, notes,
captures, and reminders remain.

### Message corrections and action controls

Both Chat presentations use these endpoints under `/chat/conversations/{id}`:

| Method | Path | Body |
| --- | --- | --- |
| POST | `/messages/{message_id}/edit` | `request_id` (UUID), `text`, `expected_attempt` (integer) |
| POST | `/actions/{action_id}/undo` | `request_id` (UUID) |
| POST | `/turns/{source_turn_id}/undo` | `request_id` (UUID) |

Only the latest completed user message can be edited. The backend creates a
replacement turn, excludes the superseded turn from visible/model history, cancels
its pending controls, and retains original messages and journals for audit. Retry
the same edit with the same request ID after an uncertain response. Earlier
conversation context remains unchanged. Editing never reverses saved changes:
committed actions must first be undone where supported, or corrected through their
resource editor/new message. Uncertain Calendar writes must be recovered before
editing the message. Concurrent/stale edits return 409.

Undo supports item/note and reminder creation, updates and deletion restoration,
including category, completion and archive changes. It restores saved snapshots
with fresh revisions; it does not use the model. Item deletion restoration includes
the recorded attached reminders. Original capture text is retained. Later changes,
reused IDs, missing/changed reminder parents, or added dependencies return 409
instead of overwriting work. Undo a newly created item's reminders first, or use
the workspace group control. Selected workspace reversals are atomic: a conflict
reverses none of them. Calendar actions are excluded from group Undo.

Undo state and request IDs persist across reloads and temporary-conversation
promotion. Repeated Undo is harmless. Action blocks expose `source_turn_id`,
`undone`, and backend-issued Edit/Undo controls. **Edit item** opens the existing
item editor with fresh data (including its reminders). **Edit event** opens Calendar
and retrieves the exact event again before using the existing event editor.
**Edit message** only changes conversational input.

Calendar creation Undo deletes the journaled event only if its current ETag still
matches. Update Undo restores only the changed fields, and is offered only when
valid prior values/timezone metadata are present. Both use the shared Calendar
service, connection generation, ownership checks and a stable external operation
key. Later external/manual changes cause a conflict instead of being overwritten.
Google deletion has no Undo: the available snapshot cannot faithfully recreate it.
Calendar actions remain excluded from grouped workspace Undo. Retry an unfinished
Calendar Undo using its card; retry state survives reload. Active Undo temporarily
blocks deleting its conversation. Calendar mutations refresh connected views.
Deleting a conversation also deletes its journals and future Undo access, while
leaving its saved resources intact.

Startup applies additive migrations: `chat_turns.superseded_by`; action fields
`undo_at`, `undo_expected_revision`, `external_lease_until`, `undo_started_at`; and the `chat_edits`
and `agent_undo_requests` tables. Existing messages and application records are
preserved. No Calendar event synchronization or automatic cleanup is introduced.

### Limits and storage

A turn allows four tool rounds and ten calls, 24,000 serialized characters per tool
result, 80,000-character result/context budgets, 45-second provider request
timeouts, and a 120-second tool-loop budget. Incomplete plans are not applied when
limits are reached. After the last executable round, the model can voluntarily
finish planning; if it instead requests another tool, that call is rejected and
staged changes remain unapplied. This completion check does not increase the tool
budget. Fresh search results already contain item IDs/revisions for updates;
another detail read is needed only for missing or stale information.
Committed outcomes remain visible if their final summary fails.
Full history and journals remain in SQLite; model-facing snapshots are compacted
without dropping dialogue, IDs, revisions or pending interactions.

The database is `backend/productivity.sqlite3`. Startup creates missing tables and
applies supported additive upgrades while retaining records. Keep database files
and credentials out of version control. Standalone Calendar scripts are documented
in [experiments/google_calendar](experiments/google_calendar/README.md).

## Usage statistics

These persisted diagnostics and the CLI below apply to SQLite development mode.
PostgreSQL does not currently persist usage diagnostics.

1. Set `AI_USAGE_LOG=1` in the root `.env` and restart FastAPI.
2. Send a Chat message and read the `ai_turn_usage` JSON in the backend terminal.
3. Copy its `turn_id` and inspect it from the repository root:

```powershell
.\backend\.venv\Scripts\python.exe -m backend.ai.usage --turn "copied-turn-id"
```

`turns` contains totals per attempt; `requests` contains individual OpenAI requests;
`tools` contains response sizes, timing and reuse. Logging is optional: statistics
persist with `AI_USAGE_LOG=0`. Without terminal logs, obtain `user_message.turn_id`
from the submission response in the browser's Network developer tools. This differs
from the conversation ID in the address bar.

Metrics include input, cached/uncached input, output and total tokens, request/tool
counts and latency. Cached input is part of total input, not an extra count. Usage
missing from failed requests is explicitly unknown. Attempts are separate: include
all attempts when measuring spending, but do not add attempt totals to their own
individual request totals. Timing excludes browser transport and the diagnostic
persistence write. Metrics contain no message text, keys, arguments or record payloads.
New per-request `tool_names` contains allowlisted names only, including requests
rejected before execution. Request tool iterations may therefore exceed executed
tool iterations/call counts. Older metrics lack these names. Calendar tools are
identified by name rather than grouped as unsupported tools.

### Cost estimates

USD costs are not calculated automatically. Diagnostics capture cached reads but
not cache-write tokens or model/tier pricing metadata. For total input I, cached
reads C, cache writes W and output O, using rates per million tokens:

```text
USD = ((I - C - W) * input_rate + C * cached_rate
       + W * cache_write_rate + O * output_rate) / 1,000,000
```

Consult [model pricing](https://developers.openai.com/api/docs/models/gpt-6-luna)
and [pricing details](https://developers.openai.com/api/docs/pricing). Missing usage,
cache-write premiums and processing tiers prevent treating a simple estimate as
an invoice total.

## Source layout

`api/` translates HTTP requests, `schemas.py` and `chat_schemas.py` validate data,
`repositories/` handles SQL, `services/` coordinates records/actions/conversations,
and `ai/` contains the provider, tool contracts, policy and usage diagnostics.

## Notifications

The bell shows a persistent inbox with read/unread state and source navigation.
APScheduler wakes a database-backed processor; no user schedules
are stored only in memory. New dated tasks and scheduled routines can opt into
relative reminders, including within existing AI confirmations. No passive routine
or undated intention acquires an inferred trigger. Google reminder settings are
checked before app alerts are enabled for an event.

See [NOTIFICATIONS.md](NOTIFICATIONS.md) for endpoints, timing/Undo behavior,
`NOTIFICATIONS_SCHEDULER_ENABLED`, optional `SQLITE_DATABASE_PATH`, and the
SQLite single-profile boundary and PostgreSQL worker configuration. Railway's combined
worker polls notifications every 60 seconds; the standalone worker defaults to 15 seconds.
Web Push and email are not implemented.

## Railway deployment

See [RAILWAY.md](RAILWAY.md) for the selected Vercel frontend + Railway API and
combined notification/cleanup worker deployment, exact commands and secret
checklists. Deployment preparation does not provision hosted services.
