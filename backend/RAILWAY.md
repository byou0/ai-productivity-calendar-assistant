# Railway API and background worker

The selected deployment is **Vercel frontend + Railway API/worker + existing
Supabase**. Nothing here creates hosted resources, changes secrets or deploys.
No database migration or SQLite import runs during application startup/build.

## Services and commands

Create only these two Railway services, from the same repository and approved
Git revision. Keep the build context/root directory at **repository root `/`**;
do not set it to `backend`. Both use the existing **root `Dockerfile`**, Python
3.12, `backend/requirements.production.txt` and unprivileged UID 10001.

| Setting | `backend` web service | `background-worker` service |
| --- | --- | --- |
| Builder | Dockerfile, path `Dockerfile` | Same |
| Start | Docker CMD, or command below | `python -m backend.background_worker` |
| Health path | `/health/ready` | None; process readiness log |
| Replicas | 1 | 1 |
| Restart | On failure, up to 10 retries | Same |
| Shutdown/drain allowance | 60 seconds; Uvicorn graceful timeout 30 seconds | 60 seconds; waits for running jobs |
| Public networking | Generate Railway HTTPS domain, assigned `PORT` | No public domain or port |
| Pre-deploy command | **None** | **None** |

Exact web command (Railway Docker start-command override):

```sh
sh -c 'exec uvicorn backend.railway_app:app --host 0.0.0.0 --port ${PORT:-8000} --timeout-graceful-shutdown 30'
```

The explicit shell expands `PORT`; `exec` passes termination signals to Uvicorn.
The Docker CMD already does this. `backend.railway_app` loads the existing
PostgreSQL application, fails closed without PostgreSQL and disables both
embedded schedulers even if a shared environment accidentally enables them.
Local SQLite development continues using `backend.main:app` outside this image.

The web API is mounted at the root: `/items`, `/chat/...`, `/calendar/...`,
`/health/ready`. Do not use `backend.vercel_app`, `--root-path /api`, or add `/api`
to the Railway frontend URL. The experimental Vercel adapter remains isolated.
Readiness checks database connectivity; `/health/live` is process liveness.
Railway health checks gate deployment, but do not provide continuous monitoring.

## Configuration files and creation steps

Railway's current documentation replaces deprecated `railway.json`/`railway.toml`
with Infrastructure as Code for new services. `.railway/railway.ts` describes the
two services without provisioning a database, domains, credentials or migrations.
The pinned `railway` SDK is isolated under `.railway/`; it is not a Python or
frontend dependency. `preserve()` means retain the operator-configured secret;
it does not create a credential. Sources are intentionally omitted so config
evaluation cannot select a repository/branch or overwrite an existing source.

After deployment is authorized:

1. Create a Railway project and two empty services with the exact names above.
   Avoid triggering an initial deployment until variables/settings are ready.
2. Connect each service to this repository and the chosen revision, with root `/`.
   Git deploys do not include local uncommitted changes. Select the root Dockerfile.
3. Enter each service's private variables from the checklist below. Use existing
   restricted Supabase Session pooler URLs; never paste secrets into Git/chat.
4. Set the table's commands, health check, replicas, restart policy and drain
   allowance in the dashboard. Do not attach volumes or create a Railway database.
5. Alternatively, with a current Railway CLI supporting IaC (SDK minimum 5.42.1),
   install the config SDK and validate offline:

   ```sh
   npm --prefix .railway ci --ignore-scripts
   npm --prefix .railway run check
   ```

   Only after authorization, authenticate/link the intended Railway project, then
   run `railway config plan` from repository root. Review its sources, secrets,
   resource names and any removals before approving `railway config apply`.
   This configuration owns both named services; never apply it to an unrelated
   project or a project with additional managed resources without reviewing the
   plan. No authenticated Railway plan/apply was run during preparation.
6. Deploy the API and generate its Railway HTTPS domain. Update the Google
   callback/JSON and frontend configuration below before accepting Calendar use.
7. Deploy the worker; require its sanitized readiness log showing **three
   validated identities**, then check task reminders and a test capture lifecycle.

## Per-service variables

All database URLs and integration credentials belong only in backend service
variables. There are no service-role keys and no migration/admin credentials in
either service. `PORT` is Railway-assigned; do not hardcode the public port.

| Variable | API | Combined worker |
| --- | --- | --- |
| `APP_ENV` | `production` | `production` |
| `DATABASE_URL` | Restricted `dehaze_api.PROJECT_REF` Session pooler URL, TLS | Same restricted runtime role |
| `POSTGRES_POOL_MAX_SIZE` | Start at `2` | Start at `2` |
| `NOTIFICATION_POLL_INTERVAL_SECONDS` | Omit | `60`, set by Railway IaC; positive integer |
| `SUPABASE_URL` | Existing project's public HTTPS URL, for verified JWT issuer/JWKS | Not required for scheduling |
| `SUPABASE_JWT_AUDIENCE` | `authenticated` default | Not required |
| `CORS_ALLOWED_ORIGINS` | Exact Vercel origin, e.g. `https://YOUR_FRONTEND.vercel.app` | Same origin for Calendar configuration |
| `OPENAI_API_KEY` | Secret, for Chat/OCR | **Omit** |
| `OPENAI_MODEL` | Preserve the currently tested model | Omit |
| `OPENAI_VISION_MODEL` | Existing optional OCR override | Omit |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | **Existing unchanged key** | Same key for Calendar-event reminders |
| `GOOGLE_OAUTH_CLIENT_JSON` | Server-only secret: Google web-client JSON | Same configuration for Calendar reminders |
| `GOOGLE_OAUTH_REDIRECT_URI` | `https://YOUR_BACKEND.up.railway.app/calendar/oauth/callback` | Same URI |
| `GOOGLE_OAUTH_FRONTEND_RETURN_URL` | `https://YOUR_FRONTEND.vercel.app/#calendar` | Not required |
| `CHAT_CLEANUP_ENABLED` | `0` (entrypoint enforces it) | Not used: combined worker explicitly schedules cleanup |
| `NOTIFICATIONS_SCHEDULER_ENABLED` | `0` (entrypoint enforces it) | Not used: combined worker explicitly schedules delivery |
| `NOTIFICATION_MAINTENANCE_DATABASE_URL` | **Omit** | Required: dedicated execution-only notification role |
| `CHAT_MAINTENANCE_DATABASE_URL` | **Omit** | Required: separate execution-only cleanup role |
| `UPCOMING_WINDOW_DAYS` | Preserve current value, default `7` | Preserve if configured |
| `ORGANIZATION_TIMEZONE` | Preserve current IANA zone | Same configuration |

Use each role's own password and project-qualified pooler username. Runtime
privilege/migration checks are read-only. Missing migrations stop startup: apply
them separately with explicit approval and `MIGRATION_DATABASE_URL`, which must
not be configured in hosted services. No changes to the existing database are
required for these entrypoints.

`GOOGLE_OAUTH_CLIENT_JSON` contains the same web-client document previously read
from `GOOGLE_OAUTH_CLIENT_FILE`; JSON takes precedence when set. Existing OAuth
endpoint/redirect validation remains. It is parsed in memory, not written to a
temporary file. Update its `web.redirect_uris` and Google Cloud's authorized
redirects to include the exact Railway callback. Local credential files remain
excluded from Docker. Local development may continue using its existing file.

## Worker behavior and security

One Python process uses two scheduler threads: notification scans every **60
seconds** on Railway, cleanup every **60 seconds**. Notification polling uses
`NOTIFICATION_POLL_INTERVAL_SECONDS` (default 15 when omitted outside Railway).
Both use `max_instances=1` and coalescing. The first notification scan still runs
immediately on startup, and existing database deduplication/leases are unchanged.
Due notifications can wait roughly one polling interval, plus processing time.
Runtime, dispatch and cleanup each use separate validated connection pools:

- Runtime SQL is owner-scoped with transaction-local identity and forced RLS.
- Dispatch can execute only `app.claim_notification_work(uuid)`.
- Cleanup can execute only `app.cleanup_temporary_conversations()`.

Roles are not merged or given new grants. A job failure does not block the other
job; a process failure restarts both. Startup fails if any required identity is
missing or unsafe. Existing leases, uniqueness constraints, bounded cleanup,
row locks, tombstones and processing protections remain authoritative. Restarted
notification scans recover persisted work; cleanup waits until its next minute.
Created resources survive conversation cleanup.

SIGTERM/SIGINT wait for in-flight jobs before closing pools. A job outlasting
Railway's drain allowance can still be forcibly terminated; existing leases and
transactions provide recovery, not a guarantee of graceful completion. Verify
the account's allowed drain setting and longest Calendar-reminder scan. Keep
replicas at one initially; the existing database protections tolerate overlap
during redeploy. Do not also run the old notification worker beside this one.

With runtime pool cap 2, the API uses at most 2 connections. The worker uses at
most 2 runtime + 2 dispatch + 2 cleanup connections (normally one minimum per
pool). Budget **8 total maximum**, doubled transiently by overlapping deployments.
Do not increase replicas without checking Supabase's pooler/connection limits.

## Vercel frontend and OAuth

Set Vercel **Root Directory = `frontend`**, keeping `frontend/vercel.json`.
Do not select repository root: that would use the experimental multi-service
configuration and force browser traffic through `/api`. Those experimental files
remain intact as an alternative, not the chosen deployment path.

Set only public build-time values:

```dotenv
VITE_AUTH_MODE=supabase
VITE_SUPABASE_URL=https://YOUR_PROJECT.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLIC_KEY
VITE_API_URL=https://YOUR_BACKEND.up.railway.app
```

No `/api` suffix, internal hostname, Railway private-network binding, database
password or Google/OpenAI secret belongs here. Rebuild after changes. Auth
registration uses the Vercel origin; keep Supabase Auth Site URL and redirect
allowlist on that exact HTTPS frontend origin. Google returns to Railway, then
the configured Vercel `/#calendar` URL. Existing browser challenge, PKCE,
HttpOnly/Secure callback cookie and validated return-origin checks remain.

## Local verification and resource limits

Focused tests and an offline SDK evaluation need no hosted changes. Docker smoke
uses only generated local PostgreSQL credentials and cleans its UUID-named
containers/network; never point its fixtures at Supabase:

```sh
python -m unittest backend.postgres.tests.test_railway_deployment backend.postgres.tests.test_calendar_config backend.postgres.tests.test_configuration
npm --prefix .railway run check
docker build -t dehaze-railway-check:local .
python -m backend.postgres.tests.railway_smoke
```

Railway currently documents Free with a $5 monthly resource allowance, at most
three services, and 1 vCPU/0.5 GB per service. Services may sleep on outbound
inactivity, and stop when credits run out. The worker's polling keeps making
database requests and therefore consumes resources even without browser traffic.
Two processes/services minimize Python and connection overhead; no hosted Redis,
queue, database or volume is needed. Start with one replica and one Uvicorn
process, omit reload/debug, and monitor actual RSS, CPU and egress. Local idle
memory measurements are not a monthly cost forecast or proof of peak OCR load.
The local idle smoke sample was approximately 87 MiB for the API and 51 MiB for
the combined worker; production concurrency, OCR images and model context add load.
Do not promise continuous notification delivery on exhausted/free credits.

Before accepting production: authorize hosted service creation/secrets, verify
Railway plan/credits and outbound Supabase/Google/OpenAI connectivity, configure
public domains/CORS/Auth/Google redirects, and perform real sign-in and longest
request tests. No real OAuth exchanges, paid model calls or hosted modifications
are included in the preparation checks.

Sources: [Railway IaC](https://docs.railway.com/infrastructure-as-code),
[health checks](https://docs.railway.com/deployments/healthchecks),
[Free plan](https://docs.railway.com/pricing/free-plan).
