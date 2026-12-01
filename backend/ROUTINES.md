# Recurrence backend

The Routines page supports schedule/passive creation, editing, pause/resume,
completion, skipping and history. Existing tasks can configure recurrence in
their item editor. Task-list completion records the targeted occurrence and
keeps the parent active. Manual task creation can configure recurrence before
saving; `/items` also accepts an optional `recurrence_schedule` atomically.

AI Chat and Quick Capture share routine tools and journaled actions, including
occurrence completion. The shared item-update path rejects parent completion, moving to Cleared, and
note conversion while recurrence is active. AI deletion of tasks with recurrence
history is blocked until Undo can restore that history; manual editor deletion
remains explicit and cascades. Normal task/AI editing remains available.

## Model

- `routines`: one scheduled or passive activity, with title, description, pause
  state, saved schedule, timestamps, revision and opt-in `show_in_overview` flag.
- `recurrence_rules`: immutable schedule versions attached to exactly one
  routine or existing task. Editing, pausing or removing recurrence closes the
  active version without rewriting history.
- `recurrence_marks`: completion/skip receipts, unique by rule and local date,
  and by parent and client request ID. Passive activities have no rule/date.
  Deleted passive marks retain a tombstone to protect delayed retries.

Tables are created additively at startup. Existing items are not backfilled or
modified. Foreign keys cascade on parent deletion. No task copies, background
jobs, counters, or provider requests are generated.
Earlier recurrence databases are upgraded in place with the nullable
`recurrence_marks.deleted_at` column and `routines.show_in_overview` (default off). Existing marks remain visible; no history
is deleted. Restart the backend after updating code to apply startup upgrades.

## Schedule

```json
{
  "frequency": "weekdays",
  "start_date": "2026-12-01",
  "weekdays": [0, 2, 4],
  "scheduled_time": "09:00",
  "timezone": "America/New_York"
}
```

Frequencies: `daily`, `weekly` (weekday of start_date), `weekdays`
(Monday=0 through Sunday=6). Time is optional. Timezone defaults to the existing
organization timezone. Date-only occurrences remain dates, overdue after their
local day ends. Timed occurrences become overdue after the scheduled instant.
DST gaps move forward by the offset change; repeated times use the first instant.

Only the latest elapsed occurrence is actionable. Completing or skipping it
does not complete earlier misses or resurface them as a backlog. History derives
unmarked elapsed occurrences as `missed`; future/current date-only occurrences
are `scheduled`. Reads do not write. This is a projection of scheduled history,
not an event log asserting when the application observed a miss.

Initial rules may start in the past. Replacement/resumed rules become effective
at the edit instant, so they do not create retroactive occurrences during pauses.
Existing history remains available. Passive elapsed time uses stored UTC marks.

## Endpoints

| Method | Path | Input |
|---|---|---|
| GET / POST | `/routines` | POST: title, optional description and schedule |
| GET / PATCH / DELETE | `/routines/{id}` | PATCH: expected_revision and changed fields; DELETE: expected_revision query |
| GET / PUT | `/items/{id}/recurrence` | PUT: expected_revision, schedule (null removes recurrence) |
| GET | `/routines/{id}/history` | start/end dates, inclusive, at most 366 days apart |
| GET | `/items/{id}/recurrence/history` | same range |
| POST | `/routines/{id}/occurrences` | occurrence action below |
| POST | `/items/{id}/recurrence/occurrences` | same action |
| PATCH / DELETE | `/routines/{id}/marks/{mark_id}` | expected_marked_at; PATCH also marked_at with offset. DELETE is passive-only. |

An occurrence action supplies `request_id`, `expected_revision`, `rule_id`,
`occurrence_date` and `status` (`completed` or `skipped`). Use the exact occurrence
target from the parent's `outstanding` field. Passive marks omit rule/date and
support completion only. PATCH supports omitted-versus-null semantics; null
schedule makes a routine passive. Paused routines cannot be marked.

Missing records return 404, invalid schemas/ranges 422, stale revisions or
non-actionable occurrences 409. Write transactions reserve the SQLite writer
before checking state. Repeated identical mark requests return the persisted
receipt; conflicting reuse of request IDs is rejected. Creation itself does not
yet have an idempotency-key contract.

## Frontend and remaining integration

Item list/detail/update responses include optional `recurrence` metadata with
the current actionable target and next occurrence. Existing category/filter
rules are retained. Nonrecurring completion is unchanged. Completion must use
the exact target and stable request ID; generic completed=true is deliberately
rejected for recurring parents.

The editor saves item details then recurrence with the returned revision; a
second-step failure is reported as a partial save and does not discard the draft.
New task creation stores its recurrence in the same transaction. History shows the
past year; both scheduled and passive mark timestamps can be edited, while
scheduled occurrence identities remain fixed. Missed occurrences are read-only.

Use **Show on Overview** on routine cards to opt into the compact preview above
the agenda. Paused routines are excluded. Views refresh on navigation, window
focus and successful AI actions, without a background scheduler.

## AI tools and action recovery

Read tools: `find_routines` (bounded literal query), `get_routine`, and
`get_task_recurrence`. Item reads also include current recurrence metadata.
Ambiguous targets use the existing persisted clarification flow with candidate
routine IDs/revisions, selectable suggestions and free-text answers.

Write tools: `create_routine`, `update_routine` (including pause/resume and Overview
visibility), `mark_routine` (complete/skip or passive mark), `set_task_recurrence`,
and `mark_task_occurrence`. New task creation can include `recurrence_schedule`.
Clear local operations execute normally; broad/high-impact operations use the
existing configurable confirmation threshold and fixed validated target set.

The agent adapter calls the same recurrence services with the journal's existing
transaction. Authoritative before/after state, IDs and stable action keys are
recorded with each result. Summaries never establish success by themselves.
Routine action cards expose Edit routine (fetching current state) and Undo.

Undo supports routine creation, edits, pause/resume, marks/skips, and task
recurrence changes. It compares the current parent, rule versions and visible
history against the recorded state and revision. Later changes cause a conflict,
not an overwrite. Grouped Undo is transactional; unchanged predecessor revisions
are rebased to support reversing a chain. Undone marks are tombstoned and can be
completed again as a new action; earlier missed occurrences remain untouched.

Restrictions: routine deletion and deletion of tasks with recurrence history
remain manual. AI deletion stays blocked until lossless history restoration is
supported. Undo of task creation cannot discard active occurrence marks. Manual
routine/occurrence changes are not automatically journaled for Undo. Undo is
conservative: later changes to the same parent's history may require reversing
newer actions first. Existing manual creation endpoints have no new request-key
contract; AI submission/action deduplication uses the existing durable journal.

Calendar and notification delivery are independent. No PostgreSQL migration is
included. History date ranges for passive marks use UTC dates.
