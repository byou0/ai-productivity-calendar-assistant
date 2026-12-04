# Reviewed creation batches

`propose_creation_batch` lets the agent propose up to 20 creation actions in one
tool call. Tasks/notes (including recurrence), scheduled/passive routines,
attached exact reminders, and supported Calendar events use their existing typed
creation contracts. Each proposal has an immutable action key, source excerpt,
and the action's explicit/inferred/default assumptions. New reminders reference
their parent task's action key rather than guessing a database ID.

All batches require the existing fixed-preview confirmation. The preview allows
title corrections and exclusions, with optional app reminder settings. Excluding
a parent also excludes its newly attached reminders. Other Chat scheduling
corrections can be requested conversationally after cancelling the preview.
No model round is needed for each item or to display the pending confirmation.
Tool-call/iteration limits remain unchanged; planning output allows 6,000 tokens
to accommodate a bounded structured batch. Requests beyond the batch bound must
be narrowed explicitly rather than silently truncated.

Validation and staging complete before any resource creation. Each proposal is
validated independently: rejected proposals include the item key/title, field
path, and validation reason. Valid proposals remain in a fixed confirmation with
the rejected-item list clearly excluded. No partial batch is automatically
executed. Cancel the preview to correct rejected items in a revised submission,
or confirm only the displayed valid set. OCR retains invalid extracted recurrence
data in its description/warnings for correction rather than losing valid neighbors.
Staging uses one SQLite transaction with per-proposal savepoints.
Confirmed local creations and attached reminder choices use
a batch savepoint: a local failure rolls back all local creations and prevents
dispatching queued Calendar writes. Existing per-action results, revisions,
action IDs and Undo remain authoritative. Existing non-batch execution semantics
are unchanged.

AI/OCR schedule adapters normalize two redundant representations only when they
agree with the authoritative schedule: a weekly singleton weekday matching
`start_date` becomes `[]`, and a time offset matching the IANA timezone on that
date becomes local wall-clock time. Conflicting weekdays/offsets and nonexistent
local times are rejected. The canonical manual schedule contract is unchanged:
weekly follows `start_date`, only selected-weekday rules use `weekdays`, and
`scheduled_time` has no offset. Recurrence still follows IANA daylight saving.

Google writes execute **after** the local commit, through the existing service,
conflict checks, ETags and deterministic idempotency keys. A Google failure can
leave successful local records and earlier events intact; each result reports
its actual status. Repeating an acknowledged confirmation does not repeat writes.
Retryable external failures use the existing saved-turn recovery mechanism; this is
not a cross-service transaction or an automatic compensating deletion.

## Screenshot review

Extraction and Chat share the classification guidance and validated creation
proposal/action services. Extraction itself never saves resources. Screenshot
review supports correcting classification, title/description, deadlines,
start/end windows, recurrence and extracted attached reminders, plus exclusions.
Individual reviews and batch reviews use the same confirmation and journal.
The existing source editors can be opened from successful action controls.

Date precedence is explicit screenshot dates, supplied context, then reasonable
current-date interpretation. Proposed missing-year/relative-date inferences must
be listed in `inferred_fields` and shown for correction. Exact reminder dates are
distinct from task deadlines; approximate notification windows remain unresolved.
Incomplete essential recurrence is flagged for correction, never silently made
passive. Exact-title duplicate warnings cover local tasks/routines; Calendar
interval checks continue through the existing conflict workflow. This is not
semantic duplicate detection across all external calendars.

A `scheduled_window` preserves a validated task/routine interval in journal
metadata and the description. This is an explicit review alternative: it does
not block Calendar time or create a duplicate event. Recurring Calendar series
remain unsupported by the Calendar service and are not flattened into an
apparently complete series of one-time events.

Endpoints:

- `POST /screenshot-import/extract?timezone=...`: existing image/context request,
  extended suggestions with classification, recurrence, inference and reminder fields.
- `POST /screenshot-import/batches?timezone=...`: `{conversation_id, request_id,
  batch: {proposals: [...]}}`; returns the existing turn envelope with confirmation.
- `POST /screenshot-import/batches/{conversation_id}/respond`: existing
  `MessageCreate` control selection, including optional `reminder_choices` and
  `creation_choices: [{action_id, included, title}]`; executes without OpenAI.
- `POST /screenshot-import/batches/{conversation_id}/turns/{turn_id}/retry`:
  `{retry_request_id}` recovers recorded external batch operations without OpenAI,
  using the existing turn claim and Calendar ledger. Successful operations are skipped.

Use UUIDs and retain the same request/body when recovering an uncertain response.
Changed content requires a new request ID. Calendar requests retain the existing
credentials and `X-Dehaze-Calendar: 1` opt-in boundary. Original images are not
persisted; reviewed source excerpts are retained in the existing journals/captures.
Old unfinished individual screenshot saves retain their original recovery path.

No schema migration or new dependency is needed. The application still has its
existing single local-workspace identity model, **not authenticated multi-user
isolation**. Conversation controls are scoped to their conversation and Calendar
access uses its existing local-account safeguards. Deployment with multiple users
requires the separate authentication/ownership work.
