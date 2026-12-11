# Recurrence backend

The Routines page supports schedule/passive creation, editing, pause/resume,
completion, skipping and history. Existing tasks can configure recurrence in
their item editor. Task-list completion records the targeted occurrence and
keeps the parent active. Manual task creation can configure recurrence before
saving; `/items` also accepts an optional `recurrence_schedule` atomically.

Completed recurring occurrences can be reopened individually. In Cleared, uncheck
the grouped card to reopen its most recently completed occurrence, or expand
Completed history and uncheck a specific row. Completing an active occurrence
also offers Undo completion. These controls never complete/reopen the parent or
change the recurrence anchor. The existing outstanding/next-occurrence policy
determines which occurrence appears on the active card; an older reopened miss
does not displace a more recent outstanding occurrence.

The grouped checkmark remains a real button when cached/older list responses lack
reopen metadata. Clicking resolves the exact completion timestamp shown on that
card through existing history reads before submitting; it never substitutes a
newer completion. Known read-only occurrences have a disabled button and visible
explanation. The new reopen endpoint must be loaded in the running backend;
an older backend's missing route produces an explicit restart/update message.

`POST /items/{item_id}/recurrence/marks/{mark_id}/reopen` requires
`expected_revision` (parent revision) and `expected_marked_at` (the observed
completion timestamp). It soft-retires just that completion, retaining its receipt
and timestamps. Identical retries are harmless; stale/replaced completions conflict.
Removed/replaced schedules and archived/completed parents are protected: historical
completion records stay readable but cannot be reopened into an obsolete schedule.
No schema migration is needed. SQLite uses its existing immediate transaction;
PostgreSQL locks the owner-scoped parent and mark under forced RLS.

AI uses `get_task_recurrence` (20 recent completions), optionally paginated
`list_task_completions`, then `reopen_task_occurrence` with the exact mark and
timestamp. It must clarify ambiguous tasks/occurrences and never guess a mark ID.
The reopen is journaled separately from action Undo. Supported Undo restores the
same completion only if the parent/history and retained mark have not changed.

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

### Task deadlines and Cleared

For recurring tasks, `due_date`/`due_at` in item responses are projections of
`recurrence.completion_target`: the latest outstanding occurrence, otherwise
the next unmarked occurrence. Date-only schedules remain dates; timed schedules
remain instants in the configured timezone. Organization and bounded item searches
use that same projection before filtering or pagination. Manual placement still wins.

New recurring tasks may supply a compatible one-time deadline, which is consumed
when saving recurrence. Contradictory creation payloads are rejected. Converting
an existing dated task requires a compatible schedule or explicit resolution:
`PUT /items/{id}/recurrence` accepts `replace_existing_due: true` alongside
`expected_revision` and `schedule`. A conflict otherwise returns HTTP 409 with
`detail.code: due_conflict`. Active recurring tasks reject independent non-null
deadline PATCHes; change the recurrence instead. Removing recurrence leaves the
ordinary task undated; a new deadline can then be set explicitly.

Legacy parent deadlines are not rewritten on reads. Active recurrence takes
precedence, and the read-only `stored_due` property exposes the old values for
editor conflict resolution and accurate Undo. Saving or removing recurrence
clears independent deadline fields without changing historical rules or marks.
An unchanged recurrence rule retains its existing ID and anchor.

`GET /items/cleared` merges ordinary completed items with one recurring-task
summary per parent ID, derived from completed marks across all rule versions.
Matching parents are grouped before pagination, so occurrences cannot
split one task across pages. It accepts `query`, `type`, `timezone`, `limit`
(1-100, default 50), and `offset` (0-5000), returning `records`, `has_more`,
`limit`, `offset`, and `completed_this_week`. Ordinary relative creation ordering
is retained; groups sort by their latest actual completion, with stable ID ties.
The weekly summary still counts work completed, not cards. Skipped/deleted marks
and archived parents are excluded. A completed parent with occurrence history
also appears only once.

Grouped rows use `entry_kind: recurring_task`, `id: recurring-task:<item_id>`,
`parent_item_id`, current `title`/`priority`, `completed_count`, latest
`completed_at`, `recurrence_schedule`, and `recurrence_active`. When recurrence
has been removed, the latest completed rule supplies a clearly historical cadence.
`GET /items/{id}/recurrence/completions?limit=20&offset=0` pages completed marks
only (limit 1-100, offset 0-5000), with original scheduled dates/times and actual
completion timestamps. It returns `records`, `has_more`, `limit`, and `offset`.
The existing date-range history API remains unchanged.

Cleared cards expose View task and expandable completed history, without parent
Reopen, Archive or Delete controls. Existing journaled occurrence Undo updates
the count/latest date, removing the card only when no completions remain.
History corrections are reflected on refresh; schedule edits do not rewrite
historical scheduled dates. Explicit parent deletion still cascades history,
as before. No records are merged, copied or removed by grouping.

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
(Monday=0 through Sunday=6), and `monthly` with required `day_of_month` (1–31).
Monthly rules use the selected day or a short month's final day, retaining the
original anchor. For example, day 31 gives January 31, February 28/29, March 31
and April 30. Late completion never shifts subsequent occurrences. This rule is
stored in the existing versioned schedule JSON; old daily/weekly rules need no
backfill. Time is optional. Timezone defaults to the existing
organization timezone. Date-only occurrences remain dates, overdue after their
local day ends. Timed occurrences become overdue after the scheduled instant.
DST gaps move forward by the offset change; repeated times use the first instant.

For routines, only the latest elapsed occurrence is actionable. Completing or skipping it
does not complete earlier misses or resurface them as a backlog. History derives
unmarked elapsed occurrences as `missed`; future/current date-only occurrences
are `scheduled`. Reads do not write. This is a projection of scheduled history,
not an event log asserting when the application observed a miss.

Initial rules may start in the past. Replacement/resumed rules become effective
at the edit instant, so they do not create retroactive occurrences during pauses.
Existing history remains available. Passive elapsed time uses stored UTC marks.

Recurring tasks expose one `completion_target`: the latest outstanding occurrence
first, otherwise the next unmarked future occurrence. That future occurrence may
be completed early, one explicitly identified rule/date per request. `marked_at`
stores the actual completion instant; `occurrence_date` retains the scheduled day.
The next-date search skips completed future dates without shifting the anchor.
Early marks remain in history even if their rule is later replaced. Skip still
requires an outstanding occurrence; early completion does not apply to routines.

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

For task completion, use the authoritative `completion_target` instead. Never
substitute a future date while an outstanding occurrence exists. The backend
rejects dates beyond the next eligible occurrence, and duplicate requests for an
already marked date return its existing receipt rather than completing another.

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

Clarification interactions belong to their original assistant turn. Resolving one
updates that historical question; it is not appended to the successful answer.
Conversation reads also correct older envelopes that copied clarifications into
another turn, preserving raw messages/audit records and confirmation behavior.

Recurring obligations normally become tasks; habits/practices become scheduled
routines. Passive routines require an explicitly unscheduled tracking intent.
Essential missing schedule information is clarified before creation, including
the monthly anchor day. Pending clarification defers new routine/recurring-task
creation plans, with no successful action card. The saved intent resumes in the
answer turn; passive routines are not incomplete-schedule placeholders.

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

## Task priority

`POST /items` and `PATCH /items/{id}` accept `priority`: `low`, `normal`, `high`
or `urgent`. Omitted creation priority defaults to `normal`; omitted PATCH
priority preserves the saved value. Invalid/null values are rejected. Startup
adds the constrained SQLite column without modifying existing IDs, revisions,
timestamps or content; existing records receive Normal.

Manual task creation/editing exposes the same four levels. Non-Normal task cards
show a restrained badge; notes and Normal tasks add no priority badge. Priority
does not change categories, recurrence, reminders or scheduling. Tasks & notes
offers optional priority filtering and sorting; the existing default order remains
unchanged. Overview shows open High/Urgent work using the same task records.
AI recommendations consider saved priority alongside deadlines without changing
it. Explicit requests can update an existing task through `update_item` with
`priority_origin=explicit`; automatic assignments and creation-time AI priorities
remain unsupported. Omitted priorities are preserved, and legacy Undo snapshots
treat an absent priority as the former implicit Normal default.
