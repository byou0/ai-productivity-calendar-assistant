# Backend

FastAPI serves the dashboard and Chat APIs. SQLite stores application records,
conversation history, action results, and pending interactions. Manual edits and
agent actions share the record services and repository validation.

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
and reminders; AI calendar tools are not enabled.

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
timezone. Notification activation/delivery is not implemented.

Deleting an item deletes its attached reminders. Completion/archive retain them.
Updates accept `expected_revision`; stale tokens return 409. Browser editors send
the loaded revision. DELETE accepts the same token as a query parameter. Missing
item/reminder IDs return 404; successful deletion returns 204.

## Chat and agent actions

Available tools:

- Read: `find_items`, `get_item`, `get_capture`, `list_reminders`, `get_reminder`.
- Write: `create_item`, `update_item`, `delete_item`, `create_reminder`,
  `update_reminder`, `delete_reminder`.
- Interactions: `request_clarification`, `resolve_interaction`.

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
promoted conversation or implicitly promotes an existing temporary one. No expiry
scheduler or separate temporary-message table is used. Starting a new capture
does not delete its previous conversation or any saved application records.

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

Deleting a conversation refuses active processing (409) and otherwise returns 204,
including repeat deletion. Messages and Chat metadata are removed; tasks, notes,
captures, and reminders remain.

### Limits and storage

A turn allows four tool rounds and ten calls, 24,000 serialized characters per tool
result, 80,000-character result/context budgets, 45-second provider request
timeouts, and a 120-second tool-loop budget. Incomplete plans are not applied when
limits are reached. Committed outcomes remain visible if their final summary fails.
Full history and journals remain in SQLite; model-facing snapshots are compacted
without dropping dialogue, IDs, revisions or pending interactions.

The database is `backend/productivity.sqlite3`. Startup creates missing tables and
applies supported additive upgrades while retaining records. Keep database files
and credentials out of version control. Standalone Calendar scripts are documented
in [experiments/google_calendar](experiments/google_calendar/README.md).

## Usage statistics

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
