# PostgreSQL and verified authentication ? milestones 1?3

PostgreSQL mode supports authenticated ordinary Items/Captures and persistent
Chat, recurring tasks, attached reminders, and scheduled/passive routines. Without `DATABASE_URL`, the existing single-workspace SQLite application
runs unchanged. Unmigrated endpoints return `503 repository_not_migrated`;
unavailable model tools return an explicit error. There is no SQLite fallback.

## Milestone 2: conversations and ordinary actions

The shared Responses API adapter uses owner-scoped PostgreSQL persistence for
conversations, messages, tool traces, pending interactions, action journals and
Undo requests. Temporary conversations and promotion retain the same IDs.
Existing response envelopes and chat routes remain compatible. JWT identity is
verified before access; every query is owner-scoped and forced RLS remains active.
No new schema migration is required: the foundation already created these tables.

Available tools: `find_items`, `get_item`, `get_capture`, `find_routines`,
`get_routine`, `get_task_recurrence`, `list_reminders`, `get_reminder`,
`create_item`, `update_item`, `create_routine`, `update_routine`, `mark_routine`,
`set_task_recurrence`, `mark_task_occurrence`, `create_reminder`,
`update_reminder`, `delete_reminder`, `request_clarification`,
`resolve_interaction`, and workspace `propose_creation_batch`.
Low-risk actions execute automatically under the existing policy; broad plans
and reminder deletions produce fixed, revision-checked confirmations. Local
confirmed batches execute in one transaction, including linked reminders.
Calendar proposals and independently scheduled task time windows remain unavailable.

Confirmation, rejection, clarification continuation, explicit retry, individual
Undo and grouped Undo use persisted state. Creation preserves source capture text.
Undo preserves captures and refuses unrelated newer changes.

Conversation claims serialize submissions, persist user messages before calling
OpenAI, and fence expired workers by attempt. Provider calls run outside database
transactions. Local confirmed plans execute transactionally; failed summaries
retain committed outcomes. Retries do not replay successful mutations. Reads
remain bounded; original conversation messages remain persisted. Model context
includes conversation text, the latest 12 tool snapshots, pending interactions
and authoritative action results; oversized context can still fail safely.

## Milestone 3: scheduling and routines

Both backends share the pure recurrence calculation and projection code. Schedules
support daily, weekly (anchored to start-date weekday), selected weekdays and
monthly recurrence. Monthly dates clamp to the month's final day without moving
the selected anchor. Local scheduled times follow the IANA zone; DST gaps resolve
forward and ambiguous times use their first occurrence, matching SQLite behavior.

The existing routine CRUD/history/mark routes, task recurrence routes, and attached
reminder routes are available with verified owner identity. Schedule versions and
occurrence marks remain separate from the persistent parent. Completion selects
the latest outstanding occurrence, otherwise the next future task occurrence;
parents stay active. Parent row locks serialize mutations; unique occurrence and
request receipts prevent duplicate completion. Marks advance the parent revision.
Direct recurring-task completion requires the current revision; use the existing
occurrence endpoint and stable request ID for retryable manual completion.

Occurrence schedules determine effective task deadlines and organization. Independent
deadline edits are rejected while recurrence is active. Conflicting conversions
return `409` with `due_conflict`; explicit replacement can be selected. Removing
recurrence preserves history and leaves the ordinary task undated. Cleared groups
completed marks by parent before pagination; history retains individual dates.
Passive routines have no automatic overdue status; elapsed time is derived from
actual marks. Pausing, resuming, and editing preserve versioned history.

Attached reminders support date-only sticky and timed records, timezone, original
wording, dismissal and restoration. This milestone stores instructions only: it
starts no scheduler or delivery worker, and enabled notification-rule creation
still fails explicitly. Notification suggestions/controls are not migrated.

Scheduling actions journal before/after parent, rule and mark state. Undo covers
creation, edits, pause/resume, occurrence marks, recurrence changes, and reminder
creation/edits when state still matches. Undo tombstones marks to preserve retry
receipts. It refuses schedule removal if the new rule has any history, unrelated
newer changes, and unsafe dependency reversal. Deleted reminders cannot yet be
restored; deletion requires confirmation and has no Undo control. A grouped Undo
that encounters a conflict rolls back entirely. Undoing several consecutive
changes on the same parent may require a future revision-rebasing enhancement;
no history is overwritten to force success.

No new migration is needed: existing owner-aware tables, constraints, forced RLS
and grants support these repositories. Existing migration files remain unchanged.
Search results are bounded, but recurrence-aware date/section searches currently
project the owner's matching candidates before pagination. Large recurring
workspaces may need batched state reads/indexed projections later; no task list is
injected wholesale into the model prompt.

Not migrated: notification rules/delivery, Calendar OAuth/events, OCR, agent item
deletion, message editing, rich batch editing, and usage-diagnostic persistence.
Unsupported endpoints/tools fail explicitly without SQLite fallback. This is not
yet a complete backend for every frontend feature.

## Setup

1. Install `backend/requirements.txt`. New dependencies are psycopg 3 (binary and
   bounded pool) and PyJWT with cryptography.
2. Prepare a new PostgreSQL database or an empty `app` schema. Existing SQLite
   data is not imported, changed, or deleted. No live Supabase connection is made
   by local tests unless explicitly configured; integration tests reject remote hosts.
3. Supply a **separate migration administrator** URL as `MIGRATION_DATABASE_URL`,
   using a direct/session connection, not a transaction-pooling endpoint. Run:

   ```sh
   python -m backend.postgres.migrate
   ```

   Numbered SQL files run transactionally with a migration advisory lock and
   SHA-256 checksums. Repeating the command skips applied migrations; changed
   applied files are rejected. Add another migration instead. Startup validates
   versions/checksums and never creates or upgrades production tables.
4. Provision a dedicated runtime login. For example, as an administrator:

   ```sql
   CREATE ROLE dehaze_api LOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
   -- Set its password securely using your database administration tool.
   GRANT USAGE ON SCHEMA app TO dehaze_api;
   GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO dehaze_api;
   GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO dehaze_api;
   REVOKE INSERT, UPDATE, DELETE ON app.schema_migrations FROM dehaze_api;
   ```

   Set `DATABASE_URL` to this login, **not** the Supabase `postgres` login or a
   BYPASSRLS role. Startup rejects superuser/BYPASSRLS runtime connections. Keep
   these grants in sync with later migrations. The migration role may have higher
   privileges; it is never used by the HTTP application. No runtime schema/DDL
   privilege or browser access to this schema is required.
5. Set `SUPABASE_URL=https://PROJECT_REF.supabase.co`; use Supabase asymmetric
   signing keys (ES256/RS256). `SUPABASE_JWT_AUDIENCE` defaults to `authenticated`.
   HS256 legacy signing secrets are deliberately unsupported. Verification uses
   a bounded/cached JWKS request to the configured project's fixed URL, checks
   signature, algorithm, issuer, audience, expiration, issued-at, role, and UUID
   subject, and never trusts client-supplied ownership. No Supabase service key
   is required. JWKS connection failures fail closed with 503; invalid tokens
   return 401. Revocation/deleted-user status is not checked on every request;
   normal JWT expiration applies.
6. Configure `CORS_ALLOWED_ORIGINS` with explicit frontend origins. Start from
   repository root:

   ```sh
   uvicorn backend.main:app --host 0.0.0.0 --port 8000
   ```

   Use `Authorization: Bearer ACCESS_TOKEN` for Items/Captures. Frontend Supabase
   sign-in/session wiring is a later milestone; the current frontend does not
   automatically supply this header. Do not put database URLs or server secrets
   into Vite variables. Remote database URLs must explicitly specify TLS
   (`sslmode=require` at minimum; prefer certificate verification where available).

### Supabase shared Session pooler

Use the exact host, database, and port from the project's **Session pooler**
connection details. The shared Session pooler uses port 5432. A custom role logs
in as `dehaze_api.<project-ref>`, not the unqualified `dehaze_api`; its password is
the separate password assigned to that role, not the administrator password.
Preserve the working `MIGRATION_DATABASE_URL`. Store the runtime connection as
`DATABASE_URL` in the project-root `.env`, URL-encoding the username/password
components if assembling the URI. Never print or paste the complete URI into logs
or chat. The project URL for authentication is the project's HTTPS API URL, not
the database pooler host. See [Supabase connection details](https://supabase.com/docs/guides/database/connecting-to-postgres).

## Persistence and ownership

All application tables reside in the private `app` schema with an owner UUID.
An `app_users` row is provisioned only after verified authentication. It records
the Supabase subject without copying email/profile data; it is not a second
authentication system. A direct FK to `auth.users` is intentionally absent so the
same migrations/tests work on ordinary PostgreSQL. Auth-user deletion cleanup
must be implemented before production account-deletion support.

Each repository operation sets `app.user_id` **transaction-locally**, supplies
explicit owner predicates, and uses forced RLS with both USING and WITH CHECK.
Composite owner/parent foreign keys prevent cross-owner links, including
item-to-capture references. The runtime role cannot bypass RLS. Context resets
when the transaction ends, including failures, before the pooled connection is
reused. API ownership never comes from body fields, URLs, or model output.
Automatic prepared statements are disabled for pooler compatibility; ownership
and query/lock timeouts are transaction-local rather than session-level settings.
Migration advisory locks still require their separate direct/session connection.

Items use INSERT RETURNING and row locks plus revision-qualified UPDATE for
read/merge/write operations. Expected revisions remain optional for compatibility;
supplied stale revisions return 409. Capture plus initial Inbox note are one
transaction; deleting the item preserves its source capture. Existing response
models, omitted-versus-null PATCH semantics, priorities, completion/reopening,
archive state, and ordinary effective category calculations are reused.

Dates/instants use PostgreSQL DATE/TIMESTAMPTZ; structured future state uses JSONB.
The repository serializes dates to the existing ISO wire representation. Future
repositories must adapt explicitly to these types; no legacy SQL translation is
performed. The former local `notification_workspace` singleton is not migrated.
Polymorphic notification source references and action JSON targets still require
owner-scoped service validation when those repositories are ported.

Keep IDs and ownership intact in any later explicit SQLite import. No existing
records or Google credentials are automatically assigned to newly signed-in users.

## Tests and current verification limit

Portable tests are tracked under `backend/postgres/tests/`, using unittest:

```sh
python -m unittest discover -s backend/postgres/tests -v
```

JWT tests generate real RSA signatures and mock only JWKS retrieval. No paid
OpenAI calls or Google requests are made. Without `TEST_POSTGRES_ADMIN_URL`, real
database tests explicitly skip. They are **not mocks claiming PostgreSQL coverage**.

To run them, start a disposable local PostgreSQL server and set
`TEST_POSTGRES_ADMIN_URL` to its administrator connection URL. The fixture requires
CREATEDB/CREATEROLE, creates a unique `dehaze_test_*` database and non-bypass role,
runs migrations twice, exercises real JWT-authenticated HTTP requests, RLS,
composite foreign keys, rollback, lifecycle and concurrent revision handling, then
drops **only** those generated test resources. Never use a production database.

`/health/live` identifies this limited mode; `/health/ready` checks database access.
The notification scheduler does not start in PostgreSQL mode. Migration of notification/Calendar/OCR repositories and deployed OAuth requires a separate milestone.

### Safe verification against an existing development project

Do **not** point `TEST_POSTGRES_ADMIN_URL` at hosted Supabase or remove the local
guard from `test_postgres.py`. That fixture needs local CREATEDB/CREATEROLE access
and creates/drops its own database and role. It is suitable for a native local
PostgreSQL installation without Docker, or a local Docker PostgreSQL server.

For an already migrated Supabase **development** project, configure the restricted
`DATABASE_URL` and `SUPABASE_URL` in the root `.env`, then run from repository root:

```sh
python -m backend.postgres.verify_runtime --development
```

This separate checker uses only the runtime role. It does not run migrations,
create/drop databases, roles or tables, truncate anything, alter permissions, or
reset sequences. It checks migration checksums, role/grants, forced RLS, blocked
zero-row writes to migration history, actual owner-scoped Items/Captures requests,
cross-owner constraints, stale/concurrent revisions, rollback, and identity reset
after commit/rollback on the same physical pooled connection.

It creates two fresh UUID canary owners and their synthetic records, checks that
those owners did not already exist, and deletes **only those exact created roots**
in `finally`; foreign-key cascades clean their canary rows. No real Supabase Auth
accounts are created. Sequences may advance normally; they are never reset.
If cleanup fails, only the generated canary IDs are reported for manual cleanup.
Never run this checker on production. The flag is explicit operator authorization
of the configured development project, not automatic environment detection.

HTTP verification generates real ES256 signatures and mocks signing-key retrieval
only inside the checker. Production JWT verification is unchanged. Passing these
checks proves the runtime repository/RLS behavior; it does **not** replace a final
request using an actual Supabase-issued user access token and the live JWKS.
The configured project's public JWKS should advertise ES256 or RS256. No
service-role credentials or shared JWT secret are needed.

Provider references: [Supabase signing keys](https://supabase.com/docs/guides/auth/signing-keys),
[psycopg prepared statements and poolers](https://www.psycopg.org/psycopg3/docs/advanced/prepare.html).

### Opt-in hosted-development chat tests

With the authorized development runtime `DATABASE_URL` configured, run:

```powershell
$env:RUN_DEVELOPMENT_CHAT_TESTS = "1"
python -m unittest backend.postgres.tests.test_development_chat -v
```

These tests use real PostgreSQL and the restricted runtime role, mock OpenAI and
JWT key retrieval, create unique canary owners, and delete only those generated
owner roots. No migrations, schema changes, Google requests or paid model calls
are made. Never run against production. A connection outage can prevent cleanup;
retain the reported canary IDs for exact cleanup rather than deleting by title.
The default discovery command skips this opt-in suite and local-admin fixtures.
