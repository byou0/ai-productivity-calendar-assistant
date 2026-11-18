# Backend

```text
backend/
  main.py              Application startup and route registration
  database.py          SQLite connections and schema upgrades
  schemas.py           Request/response validation
  chat_schemas.py      Stable conversation/message and response-envelope models
  api/                 HTTP routes for items, captures, reminders, and Chat
  repositories/        SQL operations and transactions
  services/            Shared conversation workflows
  ai/                  OpenAI Responses provider adapter
  experiments/         Standalone Google Calendar exploration
```

From the repository root:

```powershell
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

Backend imports use the `backend` package; run these commands from the repository
root rather than launching `main.py` directly inside the backend directory.

Interactive API documentation: http://127.0.0.1:8000/docs

| Method | Route | Result |
| --- | --- | --- |
| GET | `/` | Health message |
| POST | `/items` | Create a task or note |
| GET | `/items` | List items, newest first |
| GET | `/items/{id}` | Retrieve one item |
| PATCH | `/items/{id}` | Edit fields, move, complete, or reopen an item |
| DELETE | `/items/{id}` | Delete an item (204; missing IDs return 404) |
| POST | `/captures` | Save original text and create an editable inbox note |
| GET | `/captures/{id}` | Retrieve original text and its remaining linked items |
| GET | `/items/{id}/reminders` | List an item's reminder instructions |
| POST | `/items/{id}/reminders` | Add a reminder, initially pending |
| PATCH | `/reminders/{id}` | Edit, dismiss, or reset a reminder to pending |
| DELETE | `/reminders/{id}` | Delete a reminder |
| POST | `/chat/conversations` | Create/retrieve a conversation using a client UUID |
| GET | `/chat/conversations` | List saved conversations |
| GET | `/chat/conversations/{id}` | Restore ordered message history |
| POST | `/chat/conversations/{id}/messages` | Save a message and request a reply |
| POST | `/chat/conversations/{id}/turns/{turn_id}/retry` | Retry the latest failed turn explicitly |

`GET /items` accepts optional `section` and `type` query filters, combined with AND.
PATCH changes only supplied fields; `description: null` clears the description.
Required fields cannot be null. Send `{"completed": true}` to complete a task and
`{"completed": false}` to reopen it in its last organized task section (In Focus
or On the Horizon). The backend
stores that section when completing, including through `section: "cleared"`.
Older cleared tasks without an organized origin, including saved Inbox origins,
reopen in In Focus. An explicit active
`section` overrides the restore destination. Contradictory completion/section fields
are rejected. Editing completed tasks preserves their completion timestamp.
Empty patches leave the record unchanged. `previous_section` is server-managed.

Archive/restore an item with PATCH `{"archived": true}` / `{"archived": false}`.
The default list excludes archived items; `GET /items?archived=true` lists only
archived items. Archiving preserves the section and completion state, and a direct
GET by ID still retrieves archived records.

Items accept `due_date`, `due_at`, `due_window_start`, `due_window_end`, and
`due_text`. Use only one structured precision at a time. Windows require both
boundaries and use inclusive calendar dates. Exact timestamps require offsets and
normalize to UTC; calendar dates use `YYYY-MM-DD`. Text alone is allowed without
parsing or inventing a deadline. When changing precision with PATCH, explicitly
clear the old fields with null.

POST `/captures` with `{"text": "Maybe discuss the project scope"}`.
The response contains `capture` and `items`. The capture retains the exact text;
the linked note can be edited, converted to a task, archived, or deleted without
rewriting the source capture. Both initial records save in one transaction.

New reminders require exactly one schedule: `remind_date` (date-only sticky) or
`remind_at` (offset-aware timed), plus an IANA `timezone`. `remind_text` preserves
original wording. For example:

```json
{"remind_date": "2026-11-20", "timezone": "America/New_York", "remind_text": "Friday"}
```

A specific date needs no time clarification. Approximate windows and text-only
requests require clarification; they are not valid new notification schedules.
Existing flexible/text-only or timezone-unknown records remain readable with
`legacy_unresolved=true`; nothing is deleted or given a fabricated date/time.
Users can dismiss legacy records, or explicitly resolve them by choosing a date
or exact time and timezone. They cannot restore an unresolved record to pending.
Resolved schedules have both Pydantic and SQLite-trigger validation. Actual
notification activation/delivery is not implemented.

Deleting an item still cascades its reminders. Completion/archive preserve saved
reminders. Manual updates use optional `expected_revision`; stale values return
409. Browser editors submit their loaded revision. Manual deletion accepts the
same revision as a query parameter. Omitted PATCH fields remain unchanged, while
explicit null clears nullable fields.

SQLite data is stored in `backend/productivity.sqlite3`, excluded from Git.
Startup creates missing tables and applies the known additive schema upgrades
transactionally, preserving existing item records. Other schema changes still
require an explicit migration.

Google Calendar experiments and their instructions are in `experiments/google_calendar/`.

## AI Chat: Milestones 1?3

Set `OPENAI_API_KEY` in the root `.env` or backend environment. `OPENAI_MODEL`
defaults to `gpt-6-luna`, with reasoning effort `none`. Keys stay server-side.
Responses uses `store=False`; selected conversation history and relevant retrieved
records are sent to OpenAI. Calendar access, notification delivery, compact AI
Quick Capture, and Undo are not implemented. Quick Capture remains manual.

Conversation routes support creation/list/retrieval, message submission, explicit
retry, and manual deletion under `/chat/conversations`. Stable conversation,
turn, message, action, interaction, and control IDs are independent of provider
IDs. Accepted user text is persisted before provider requests. Duplicate message
or retry keys return the stored turn; mismatched reuse is 409. Only the latest
failed turn can be retried. One turn processes per conversation, with a three-minute
lease and attempt fencing. Reload/navigation never resubmits operations.

Delete chat requires UI confirmation and refuses active processing (409). Repeated
DELETE is 204. Chat history/read/action metadata is removed; tasks, notes, captures,
and reminders are retained. Original wording linked to created items stays available.

## Model-directed tools

| Tool | Behavior |
| --- | --- |
| `find_items` | Bounded literal title/description search; section/type, completion/archive, due range, reminder existence, newest/deadline ordering. |
| `get_item`, `get_reminder` | Full current resource, including revision token. |
| `get_capture` | Original text and a bounded linked-item page. |
| `list_reminders` | Bounded page for one item, preserving legacy representation. |
| `create_item` | Task/note plus semantic section and scheduling proposal, with provenance. |
| `update_item` | Revision-checked field edits, deadlines, explicit movement, complete/reopen, archive/restore. |
| `delete_item` | Fixed item/reminder impact preview; always requires confirmation. |
| `create_reminder` | Attached sticky date-only or timed reminder; may depend on a newly planned item. |
| `update_reminder` | Revision-checked schedule, timezone/wording, dismiss/restore; explicit resolution of legacy schedules. |
| `delete_reminder` | Fixed-target confirmation before deletion. |
| `request_clarification` | Persist known intent, missing fields, candidate revisions, question and proposed choices. |
| `resolve_interaction` | Validate the current reply/choice and resolve or cancel a saved interaction. |

No SQL or arbitrary operations are exposed. Schemas reject unsupported fields and
invalid assignments. Updates use `changes: [{field, value}]` and reject duplicate
field assignments. The same `services/records.py` and repository rules serve manual
HTTP edits and AI execution. Repository transaction ownership is explicit so action
changes and journal results commit together.

Classification follows context, not keyword/date-threshold rules: unresolved ideas
in Thought Inbox; near-term/urgent work In Focus; clearly later plans On the Horizon;
completed tasks Cleared. A missing deadline alone does not imply Inbox. Existing
explicit section choices are protected from automatic reclassification; inferred
sections can change for new deadline/urgency context. Unrelated edits do not move
items. Manual editors send section only when it changes. Consequential assumptions
are displayed; source captures preserve exact original text. One capture can link
to several created items. Deadlines and reminder triggers remain independent.

Search interpretation uses model language understanding, not abbreviation tables
or embeddings. Each text query matches one literal substring; alternatives use
separate bounded calls. Empty narrow searches should be broadened before claiming
absence. Match/scope metadata prevents treating one literal failure as global
absence. Results are merged by ID. Work queries prefer open tasks and earliest
known deadlines before pagination. Approximate windows remain approximate; date-only
sort keys use local day-end without changing stored precision. Short answers focus
on the user's intent, keeping search mechanics behind the scenes unless relevant.

Read pages default to 10 records (maximum 25), offset 0?200, with `has_more`.
Date ranges use validated user timezone boundaries; server UTC/local time anchors
relative expressions, with Monday?Sunday weeks. Text-only schedules do not match
date filters. Reminder lookup starts from parent items; no global reminder-date
search or fuzzy matching is implemented.

## Plans, confirmation, idempotency, and partial failures

Write calls first persist proposals. They do not mutate resources or count as
success. When planning finishes, FastAPI assesses the whole fixed plan before any
writes. Deletion, declared broad/high-impact scope, whole retrieved collections,
or at least five affected item/reminder records require confirmation. Configure
this initial count with `AI_CONFIRMATION_THRESHOLD` (default 5). Child reminders
count toward deletion impact. The model has no confirmation-bypass argument.

Confirmations expire after 15 minutes and reference immutable action IDs, target
IDs/revisions and deletion impact. Confirmation revalidates the entire preview,
including newly added/changed child reminders. If stale, nothing from the preview
executes. UI controls use server-issued IDs; simple yes/no replies can resolve one
unambiguous pending confirmation. More complex approval wording may need the
Confirm button. Multiple pending confirmations require an explicit choice.

Clarifications preserve source conversation/turn/message, missing information,
candidate IDs/revisions, original wording via saved messages, timezone and answer.
Candidate selections are validated. They may be answered conversationally or with
proposed-choice buttons. They do not turn approximate requests into scheduled
reminders or create duplicate parent tasks.

Routine validated plans execute sequentially in a local transaction with per-action
savepoints. Each successful change and its before/after result are recorded together.
Independent successes remain when another action fails; failed dependencies do not
create orphan reminders. Action UUIDs and per-turn keys identify operations. Once
finalized, the plan is locked: retries reuse authoritative results and cannot append
or repeat writes. A new user message is needed for additional/failed-action work.

Provider failure after commit still returns persisted action results alongside the
error. Expired turns also retain visible committed outcomes. Successful prior
exchanges restore tool context and authoritative action state for follow-up references.
Failed planning attempts never auto-execute their abandoned proposals. Hitting a
planning limit does not silently apply an incomplete plan.

Tool limits remain four rounds, ten calls, 25 records/page, 24,000 serialized
characters/result, 80,000 result/context budgets, 45-second request timeouts and a
120-second loop budget; a final tools-disabled request summarizes actual outcomes.
No provider call holds a SQLite transaction. API retries may incur provider billing
again but do not replay committed domain actions.

## Persistence and response contract

Additive upgrades introduce `revision`/`section_origin` on items; `revision`,
`timezone`, `legacy_unresolved` on reminders; source/selection/plan state on turns;
`agent_actions` (proposal, before/after outcomes, stable key, attempt, status);
and `agent_interactions` (fixed preview or clarification, controls, status, expiry,
source turn and resolving message). Existing records and original schedules remain.
Old sections are conservatively treated as explicit. Legacy reminder timezones are
not guessed. Resolved reminder triggers validate exact-one scheduling at the DB
boundary while retaining legacy rows for explicit later resolution.

The response envelope remains version 1.0, mixing text/error with authoritative
`action_result` and `interaction` blocks. React displays per-action status,
current affected snapshots, meaningful assumptions and simple interaction controls.
Reload hydrates interaction/action state, so resolved controls stop being active.
Dashboard data refreshes after Chat requests, including requests whose final summary
fails after a successful write. No enabled Undo control is shown.

Classification, ambiguity detection, and semantic high-impact assessment remain
model behaviors. Backend deletion/count gates, revisions, consent controls, schema
validation, transactional journaling and retry locking are enforced independently.

## AI usage and efficiency (Week 4A)

Restart the backend to create the additive `ai_turn_usage`, `ai_request_usage`,
and `ai_tool_usage` tables. They contain numeric counts/timing and allowlisted tool
names, never message text, API keys, arguments, resource snapshots or tool payloads.
Existing conversation/journal storage still retains the content needed for recovery.
Optional `AI_USAGE_LOG=1` emits content-free turn summaries through the
`dehaze.ai.usage` logger. No diagnostic frontend or public endpoint is added.

Inspect a saved turn locally:

```powershell
.\backend\.venv\Scripts\python.exe -m backend.ai.usage --turn "paste-turn-uuid"
```

Request metrics include provider-reported input, cached input, output and total
tokens; phase/iteration, latency, input/schema character counts and proposed tool
calls. Turn metrics aggregate requests, actual/proposed tool calls, tool iterations,
raw/sent result sizes, reuse and processing latency. Cached input is a subset of
input, not an additional charge/count. Uncached input is input minus known cached
input. Missing provider usage stays null in request rows and is explicitly counted
in aggregate completeness fields; failed requests are not assumed free. Turn timing
starts after submission acceptance and excludes browser/network transport and the
diagnostic persistence write. Diagnostics failure never changes action outcomes.

Model-facing payloads now compact null resource fields (absence means null), JSON
whitespace, and redundant before/after values. `previous_values` retains every
changed old value, including nulls; full SQLite journals and UI envelopes stay intact.
PATCH assignments and pending controls/revisions are never pruned. Every user and
assistant message and ordered historical read result remains available to the model;
there is no lossy summary, selective transcript dropping, or automatic truncation.
History reconstruction batches three SELECTs rather than querying per old turn.

Identical reads within a turn can return a reference to the already-present result,
but the backend first performs the read again and compares its complete result.
Concurrent edits/new matches therefore prevent reuse. Full bounded results remain
persisted; references are not reused across turns or retries. Errors/oversized
results are not represented as successful cache hits.

The policy is consolidated and placed in a stable leading developer message; current
clock/timezone state comes later. Planning still advertises all 13 tools, preserving
model-directed selection. Schema titles are removed, while properties/constraints
and descriptions remain. The separate post-commit summary keeps its authoritative
result but omits unused tool schemas. `prompt_cache_key` is a stable non-personal
policy/schema hash; cache benefits are measured, not assumed. `store=False` remains.
No provider-managed conversation/previous-response chaining is introduced: it would
not eliminate billed historical context and would complicate local recovery/state.

The original 80,000-character conversation budget is preserved independently of
the moved policy prefix. Very long threads still reach that explicit guard; full
SQLite history is retained. Prompt caching cannot guarantee latency/cost savings,
and changing the final summary's tool set can change cache reuse. Context growth,
large individual notes, existing pagination limits and unbounded pending-interaction
accumulation remain scaling concerns for later measured work.

### Access usage statistics while testing

1. In the repository-root `.env`, set `AI_USAGE_LOG=1`.
2. Restart the FastAPI backend. After each Chat reply (including failures), its
   terminal prints an `ai_turn_usage` JSON summary with the `turn_id`.
3. Copy that turn ID and run the diagnostic command above from the repository root.
   `turns` contains aggregate statistics per attempt, `requests` contains individual
   OpenAI requests, and `tools` contains content-free tool sizes/timings.

Logging is optional: statistics are persisted even with `AI_USAGE_LOG=0`. Without
terminal logs, find `user_message.turn_id` in the Chat submission response through
the browser's Network developer tools. The conversation ID in the address bar is
different from the turn ID. Data is saved after an attempt finishes; retry attempts
have separate entries. Totals for an attempt already include its requests, so do
not add those aggregates to individual request totals again.

### Estimating model costs

Token usage can be multiplied by the applicable model's current rates. Cached
input is a subset of total input; do not charge it at both rates. Cache-write
premiums, processing tier, model changes and missing usage affect the estimate.
The current diagnostics record cached reads but do not yet record cache-write
tokens or pricing/tier metadata, and do not calculate USD costs automatically.
Therefore a simple three-rate calculation is approximate, not an invoice total.

For Standard GPT-6 Luna, rates checked November 18, 2026 are $0.10 per million
ordinary input tokens, $0.01 cached input, $0.125 default 30-minute cache writes,
and $0.50 output. If I is total input, C cached reads, W cache writes and O output:

```text
estimated USD = ((I - C - W) * 0.10 + C * 0.01 + W * 0.125 + O * 0.50) / 1,000,000
```

Use the [official model pricing](https://developers.openai.com/api/docs/models/gpt-6-luna)
and [pricing details](https://developers.openai.com/api/docs/pricing) when calculating;
rates/tiers can change. Sum all attempts to include paid retries. Requests with
missing usage remain unknown and should not be treated as zero cost.
