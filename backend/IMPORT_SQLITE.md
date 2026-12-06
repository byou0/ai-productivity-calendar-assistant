# One-time SQLite workspace import

This operator-only CLI appends a SQLite workspace to a verified Supabase Auth
UUID. It is not an HTTP endpoint and does not grant privileges to an application
user. It never calls OpenAI or Google and never copies OAuth credentials.

Use the project-root `.env` for the existing restricted `DATABASE_URL` and
`MIGRATION_DATABASE_URL`. The latter is used **read-only** to corroborate the
explicit destination UUID against `auth.users`; all import writes use the
restricted runtime connection, transaction-local identity, owner predicates and
forced RLS. Administrative and runtime connections must address the same project.

## Review first

Stop SQLite writers and use a stable snapshot. Inspection opens it in SQLite
read-only mode and refuses an active WAL/journal. Neither inspection nor apply
initializes, checkpoints, or changes the source database.

From the repository root, with the backend virtual environment active:

```powershell
python -m backend.postgres.import_sqlite inspect `
  --source "<SQLite snapshot path>" `
  --destination-user "<verified Auth UUID>" `
  --expected-email "<expected account email>" `
  --dry-run --manifest "<new local manifest path>"
```

The manifest contains hashes, counts, identifiers, proposed mappings, exclusions,
archival policy and validation warnings, **not message text or credential values**.
It refuses to overwrite an existing manifest. Keep it local; the repository's
`backend/import-manifests/` directory is ignored for this purpose.

Inspect works before migration `0004_workspace_import.sql` is applied. Applying
requires that separately reviewed migration; do not alter migrations 0001–0003.
This feature does not automatically run migrations or import at application
startup. The new backend checkout requires migration 0004 before PostgreSQL app
startup, as with other pending migrations.

## Scope and historical safety

All captures, tasks/notes, routines, rules, marks (including soft deletions) and
reminders are imported independently of their creating conversations. Date-only
and timed precision, recurrence anchors, priorities, organization and timestamps
remain intact. Temporary conversations and their chat-specific descendants are
excluded; their created workspace resources remain included.

Permanent conversations become **read-only imported history**. The backend rejects
messages, promotion, Retry, confirmation, clarification resumption and Undo on
them with `conversation_archived`. Start a new normal conversation to continue.
Historical controls and retry eligibility are removed from rendered envelopes;
source statuses and full supported source records remain in owner-scoped import
provenance. The normal action engine never replays imported history.

SQLite interaction resolvers refer to answering messages; PostgreSQL resolvers
refer to turns. The importer maps those explicitly. New numeric IDs are allocated
by PostgreSQL; text identifiers are generated within a manifest-specific UUID
namespace. Foreign keys and recognized JSON references are remapped by field,
never by replacing text. Missing/deleted/external targets become inert references
with manifest warnings; original identifiers remain archival metadata. Legacy
envelopes that cannot satisfy the current response contract use readable text,
with their original structured representation retained in provenance.

Google credentials, OAuth state, Calendar operation ledgers, notification rules
and delivery/browser/worker state, OCR state, and usage diagnostics are deferred
and counted. Existing destination integrations are never overwritten. Structured
secret-bearing fields are removed even from provenance.

## Apply only after approval

```powershell
python -m backend.postgres.import_sqlite apply `
  --manifest "<reviewed manifest path>" `
  --confirm-destination-user "<same Auth UUID>" `
  --expected-source-sha256 "<reviewed SHA-256>" `
  --acknowledge-exclusions
```

UUID confirmation, source hash and exclusion acknowledgment are mandatory. The
operator should pause destination edits during this short operation. Owner-wide
data fingerprints detect changes since inspection, including integration changes.
Schema checks, source hashes and account identity are revalidated at apply time.
The importer uses a serializable transaction and import-specific advisory lock;
serialization/lock failures abort rather than automatically replaying writes.
It does not lock out all ordinary application writers across users. Concurrent
writes may serialize after the import; nothing is overwritten or title-merged.

Data, provenance, ID maps and the import ledger commit atomically. A failure
rolls everything back (PostgreSQL sequence gaps are normal). One workspace import
per destination owner is permitted; modified sources or new manifests cannot
accidentally import the same workspace again. A second import needs a separately
designed reconciliation process. No cross-service transaction is involved.

## Tests

Offline tests: `python -m unittest backend.postgres.tests.test_workspace_import`.
Real importer tests require `TEST_POSTGRES_ADMIN_URL` pointing to a **local,
disposable PostgreSQL server**. They create/drop only generated test databases
and roles and use a synthetic Auth table; they must never target Supabase.
`python -m unittest backend.postgres.tests.test_import_postgres` runs full imports,
archive rendering/rejection, Calendar preservation, RLS, duplicate protection,
destination conflicts, rollback, and normal-chat compatibility.
