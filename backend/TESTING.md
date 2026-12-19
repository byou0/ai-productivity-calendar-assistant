# Regression verification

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

`/health/live` reports process liveness; `/health/ready` checks database access.
The PostgreSQL API does not start an embedded notification scheduler. After migration 0005, run the separate notification worker; see [NOTIFICATIONS.md](NOTIFICATIONS.md). Calendar, screenshot review and notifications use owner-scoped PostgreSQL repositories.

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

### Opt-in hosted-development workspace, Chat and Calendar tests

With the authorized development runtime `DATABASE_URL` configured, run:

```powershell
$env:RUN_DEVELOPMENT_CHAT_TESTS = "1"
python -m unittest backend.postgres.tests.test_development_chat -v
```

These tests use real PostgreSQL and the restricted runtime role, mock Google/OpenAI and
JWT key retrieval, create unique canary owners, and delete only those generated
owner roots. No migrations, schema changes, Google requests or paid model calls
are made. Never run against production. A connection outage can prevent cleanup;
retain the reported canary IDs for exact cleanup rather than deleting by title.
The default discovery command skips this opt-in suite and local-admin fixtures.



## Application regression commands

From the repository root:

- `python scripts/verify_workspace.py`
- `npm --prefix frontend run test:auth`
- `npm --prefix frontend run lint`
- `npm --prefix frontend run build:release`
- `git diff --check`

The isolated browser harness uses `scripts/workspace_browser_server.py`: it binds
loopback, ignores project secrets, uses its own temporary SQLite database and mocks
OpenAI/vision. Run the actual Vite app with process-local VITE_AUTH_MODE=sqlite and
VITE_API_URL=/api on port 5173. An isolated Chromium CDP on 9342 is used by
`scripts/verify_workspace_browser.mjs`. Restart the disposable server for each run.
The test endpoint marker prevents running mutations against a normal backend.

`scripts/verify_public_browser.mjs` checks public routes/forms without submitting
credentials. PUBLIC_APP_URL selects a loopback-only origin, including a built Vite
preview on port 4174. Use harmless public Supabase configuration for isolated
signed-out checks, never production tokens. Screenshots go to ignored test-results.
Neither harness is an alternate frontend or proof of hosted authentication.

The optional `--legacy` switch needs additional local `backend/tests` modules that
are not all tracked in this repository. It is not the clean-clone regression command.
Keep local fixtures intact; use the maintained runner and PostgreSQL test discovery
above for reproducible checkout verification. Neither skipped database tests nor
mocked provider responses establish hosted integration success.
