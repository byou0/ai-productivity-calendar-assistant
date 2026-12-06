# Deployment runbook

**Current choice: Vercel frontend, Railway FastAPI plus a combined persistent
notification/cleanup worker, existing Supabase.** Follow [RAILWAY.md](RAILWAY.md)
for the exact commands, per-service secrets, supported Railway IaC and smoke
checks. Select `frontend` as the Vercel project root. The experimental multi-service
configuration below is retained as an alternative and is not the active plan.

## Experimental Vercel multi-service alternative

The repository-root `vercel.json` prepares a single Vercel project with public
`backend` (FastAPI under `/api`) and `frontend` (Vite for other paths). Select the
**repository root**, not `frontend`, in this mode. This supersedes the
frontend-only instructions below when using services. The nested
`frontend/vercel.json` remains for the separate frontend-only deployment option;
root services configuration explicitly declares each service's build settings.

The frontend service build sets `VITE_API_URL=/api`. Browser requests go to
public ingress on the same origin. There are **no runtime service bindings**:
this frontend is static React, and the API has no calls into another declared
service. Binding URLs are server-runtime values and must not be baked into a
Vite bundle. A private API would require an actual server-side frontend/proxy;
that architectural change is not included here. Do not manually configure a
binding URL or expose backend secrets using `VITE_` variables.

Vercel preserves the request prefix. `backend/vercel_app.py` exports the existing
PostgreSQL application with `/api` ASGI root-path handling, preserves redirects
and generated URLs, and keeps existing `backend.*` imports working from the
backend service root. It does not initialize SQLite. Python is pinned to 3.12,
with the tested Linux requirements installed explicitly. `.vercelignore` excludes
local databases, credentials and private test artifacts from upload.

Set `APP_ENV=production`, restricted `DATABASE_URL`, `SUPABASE_URL`, existing JWT
verification settings, and backend integration secrets per the inventory below.
Set the public Supabase frontend variables as before. Set `CHAT_CLEANUP_ENABLED=0`
for the API (the Vercel entrypoint enforces this); do not put maintenance or
migration credentials in the API runtime. Continuous notification processing and
global chat cleanup need a separately operated worker/maintenance process; they
are not additional routed HTTP services in this configuration. Request-time
expiration still works. Do not assume an in-process scheduler survives function
suspension. No worker or new infrastructure is provisioned here.

For `https://YOUR_DOMAIN`, Supabase Auth redirects to that origin and Calendar
OAuth must use `https://YOUR_DOMAIN/api/calendar/oauth/callback`. Keep the existing
encryption key to read stored Google credentials. Update the allowed frontend
origin/return URL consistently; keep credentials and callback settings out of the
frontend bundle. Provisioning Google client configuration on a function filesystem
still needs an operator-managed secret mechanism; do not upload local secrets.

Local combined testing uses `vercel dev --local` from the repository root with
a current Services-capable CLI. The CLI is not installed by this preparation.
Before hosted acceptance, verify the service bundle includes all `backend.*`
modules, lifespan startup, `/api/health/ready`, authenticated CRUD, Google callback,
and the provider's function duration/connection limits for full Chat/OCR turns.
Keep PostgreSQL pool sizes small per function instance. No hosted build or actual
Services routing is claimed verified by local ASGI tests.

References: [Services](https://vercel.com/docs/services),
[routing](https://vercel.com/docs/services/routing),
[bindings](https://vercel.com/docs/services/service-bindings).

### Validation and remaining hosted checks

The current published Vercel JSON schema accepts this configuration, including
the backend-scoped `functions.vercel_app.py.maxDuration=300`. Services are
documented as beta on all plans; this is platform/schema support, not proof of
availability or a successful build in a particular account. There is currently
no linked `.vercel/project.json` or installed Vercel CLI in this workspace.
Use a current Services-capable CLI for `vercel dev --local`, and verify the
hosted project has Fluid compute enabled before deployment. No project settings
have been inspected or modified through an authenticated Vercel control plane.

The 300-second function limit is within the documented Fluid compute Hobby
maximum. Chat's model loop budgets 120 seconds, with each model call limited to
45 seconds and no SDK retries; persistence and external tool calls add time.
The platform can terminate the request without running the application's normal
failure handler. Treat a gateway timeout as an uncertain result: reload persisted
action outcomes and use existing idempotent retry controls. Do not replay a fresh
creation blindly. Hosted maximum-size and longest-turn smoke tests remain needed.

Google OAuth is prefix-aware end to end: the configured callback, encrypted start
ticket URL, browser POST, secure callback-cookie path and cookie deletion all use
`/api/calendar/oauth/...`. Existing unprefixed local/separate-host flows remain
supported. Register the **exact** production callback in Google Cloud and in the
server-side web-client configuration's `redirect_uris`. No Google settings were
changed or real authorization exchange performed during offline tests. The
server-side client configuration needs secure provisioning through
`GOOGLE_OAUTH_CLIENT_JSON` or a secret file; `.vercelignore` intentionally excludes
local credential files.

The selected Railway worker command is `python -m backend.background_worker`,
which runs notification scans and global cleanup with separate role-specific
pools. The original notification-only command remains available for deployments
that deliberately separate workers, but must not run beside the combined worker.
Do not enable maintenance loops on Vercel or
attach maintenance credentials to request-serving functions. Without that runner,
24-hour expiration is still enforced on requests, but physical cleanup does not
run. No additional worker infrastructure is provisioned by `vercel.json`.

OCR currently accepts files up to 5 MiB, while Vercel Functions' default request
limit is 4.5 MB including multipart overhead. Such larger uploads will receive
413 before FastAPI can validate them. Until the upload limit is aligned or an
appropriate platform large-body option is explicitly selected, use smaller
images and do not promise the full existing upload allowance on Vercel.

Limits: [function duration and payload limits](https://vercel.com/docs/functions/limitations).

## Separate-host alternative

The alternative topology is Vercel for React/Vite, one Railway/Render FastAPI web
service, one notification worker, and Supabase PostgreSQL/Auth. Nothing in these
files provisions or deploys hosted services automatically. The root README remains
the class project specification.

## Services and build configuration

| Service | Repository root/build | Start/output | Health |
| --- | --- | --- | --- |
| Vercel frontend | Set project root to `frontend`; `vercel.json` uses `npm ci` and `npm run build` | `dist` | Open frontend and verify authenticated loading |
| Railway/Render API | Repository-root Dockerfile, Python 3.12, non-root UID 10001 | Image CMD: `uvicorn backend.railway_app:app --host 0.0.0.0 --port $PORT` | `/health/ready`; `/health/live` for process liveness |
| Combined worker | Same Dockerfile/image; separate worker service | Override start command with `python -m backend.background_worker` | Process supervisor, sanitized ready log and processing; no HTTP port |

Use a Node version supported by the installed Vite version (22.12+ or a compatible
newer LTS). Vite's development `/api` proxy is not a production proxy. The UI uses
hash navigation, so its ordinary views do not require SPA path rewrites.

The Dockerfile binds the provider's `PORT`, uses `exec` for signal handling and
installs the exact Linux dependency snapshot in `requirements.production.txt`.
That file is a production-only lock; keep using `requirements.txt` for Windows
development. Refresh the lock deliberately in a tested Linux image when changing
dependencies. `.dockerignore` excludes credentials, environment files, local
databases, private manifests, test artifacts and frontend dependencies. Google
client secrets must be mounted separately, not copied into the image.

Railway can use the Dockerfile CMD for the API and an explicit start-command
override for the worker. On Render choose **Web Service** for FastAPI and
**Background Worker** for the worker; do not configure a port health check on the
background worker. Keep the worker always running. A sleeping service delays
scheduled notifications.

## Environment inventory

### Frontend-first Vercel setup

1. Import the repository into Vercel and set **Root Directory** to `frontend`.
   Select **Vite**, Node **22.x** (at least 22.12), install `npm ci`, build
   `npm run build`, and output `dist`. The checked-in `frontend/vercel.json`
   supplies these build commands. Git-based deployments only include pushed
   files; local uncommitted preparation is not included automatically.
2. Set the public variables below for Production and, if used, Preview.
   `VITE_API_URL` must be the separately hosted FastAPI HTTPS base URL, with
   no `/api` suffix unless that host explicitly serves the API under that path.
   The current backend serves routes at its root. If the backend hostname is
   not yet known, choose it before making a functional deployment; a reserved
   future HTTPS hostname permits a frontend-only shell, not a working workspace.
3. Vercel builds fail if the API URL is missing, relative or loopback, if Auth
   is not public Supabase configuration, or if undocumented `VITE_` variables
   are present. Do not add backend secrets to the frontend project. This check
   uses Vercel's `VERCEL=1` system environment variable.
4. Use hash URLs such as `/#chat` as implemented by the app. Hash fragments do
   not reach Vercel, so no catch-all rewrite or API proxy is configured.
5. After the frontend origin is assigned, set Supabase Auth **Site URL** and
   **Redirect URLs** to that exact HTTPS origin. Registration sends
   `emailRedirectTo=window.location.origin`; there is no separate Auth callback
   path. Add local origins only for development, and explicit preview origins
   only when testing them. Verify email templates and SMTP for registration.
6. When FastAPI is deployed, allow this exact origin in
   `CORS_ALLOWED_ORIGINS`, configure the existing Calendar frontend origin and
   backend HTTPS callback, then redeploy the frontend if its API URL changed.

Before FastAPI is available, Supabase login can work independently, but tasks,
Chat, routines, OCR, notifications and Calendar cannot load or execute. The
frontend reports API failures; it does not connect directly to PostgreSQL or
provide an offline workspace. Browser notifications also require backend
delivery plus a running worker. No hosted settings are changed by this runbook.

### Frontend: public build-time values

| Variable | Required value |
| --- | --- |
| `VITE_AUTH_MODE` | `supabase` |
| `VITE_SUPABASE_URL` | The intended project's public HTTPS URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | Public publishable key; public anon key via `VITE_SUPABASE_ANON_KEY` is supported |
| `VITE_API_URL` | Exact HTTPS API origin, without `/api` unless an actual reverse proxy provides that prefix |

Vite embeds these values at build time; rebuild after changing them. Never place
database URLs, maintenance credentials, OpenAI keys, Google client secrets or the
token-encryption key in any `VITE_` value. Configure Vercel Production and Preview
environments intentionally; previews must not silently use production accounts.

### Backend and worker: server-side configuration

| Variable | API | Worker | Notes |
| --- | --- | --- | --- |
| `APP_ENV=production` | Required | Required | Missing `DATABASE_URL` then fails closed instead of mounting SQLite |
| `DATABASE_URL` | Required secret | Required secret | Restricted `dehaze_api` connection, not the administrator; TLS required remotely |
| `SUPABASE_URL` | Required | Keep consistent | Backend JWT issuer must match frontend project |
| `SUPABASE_JWT_AUDIENCE` | `authenticated` default | Not used for dispatch | Asymmetric JWKS verification remains independent of React |
| `CORS_ALLOWED_ORIGINS` | Required exact frontend HTTPS origins | Same Calendar configuration | Comma-separated origins without paths, wildcards or trailing slashes |
| `POSTGRES_POOL_MAX_SIZE` | Start with `2` | Start with `2` | Per process; account for maintenance pools too |
| `OPENAI_API_KEY` | Required secret for Chat/OCR | Omit | Never used by the notification worker |
| `OPENAI_MODEL` | Chosen supported model | Omit | Preserve current tested model setting |
| `OPENAI_VISION_MODEL` | Optional image-capable override | Omit | OCR requires image inputs and structured outputs |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | Required stable secret for Calendar | Same key for event reminders | Changing this breaks existing encrypted credentials |
| `GOOGLE_OAUTH_CLIENT_JSON` | Server-only web-client JSON secret | Same configuration for Calendar reminders | Preferred on Railway; takes precedence over client file |
| `GOOGLE_OAUTH_CLIENT_FILE` | Alternative secret-file path | Same configuration if needed | File must be readable by container UID 10001 |
| `GOOGLE_OAUTH_REDIRECT_URI` | Exact HTTPS backend callback | Same Calendar configuration | Must end in `/calendar/oauth/callback` |
| `GOOGLE_OAUTH_FRONTEND_RETURN_URL` | Optional exact frontend `/#calendar` | Same config if set | Its origin must be in CORS allowlist |
| `NOTIFICATION_MAINTENANCE_DATABASE_URL` | **Omit** | Required secret | Execution-only notification dispatch identity |
| `CHAT_MAINTENANCE_DATABASE_URL` | **Omit** | Required for combined worker | Execution-only cleanup identity |
| `CHAT_CLEANUP_ENABLED` | `0`, enforced by Railway entrypoint | Not used by combined worker | Worker explicitly registers both jobs |
| `NOTIFICATIONS_SCHEDULER_ENABLED` | `0` recommended | Not a PostgreSQL worker switch | PostgreSQL API never embeds the notification scheduler |
| `UPCOMING_WINDOW_DAYS` | `7` default | Preserve app setting | Dynamic organization policy |
| `ORGANIZATION_TIMEZONE` | Valid IANA timezone | Preserve app setting | User-supplied validated timezone still takes precedence |

`MIGRATION_DATABASE_URL` belongs only in a separate, explicitly run migration
environment. Do not put it in hosted API or worker services. No Supabase
service-role key is needed. `GOOGLE_LOCAL_ACCOUNT_ID` is SQLite-only.

Use Supabase Session pooler usernames qualified with the project reference, such
as `dehaze_api.PROJECT_REF` and
`dehaze_notification_maintenance.PROJECT_REF`, with their own role passwords.
Retain `sslmode=require` or stronger verified TLS. Do not replace passwords or
connection strings blindly; use [POSTGRES.md](POSTGRES.md) and
[NOTIFICATIONS.md](NOTIFICATIONS.md).

Budget connections across all replicas: each API/worker runtime pool has its own
maximum, and chat-cleanup/notification-dispatch pools each add up to two. Start
with one API process and one worker, small pools, and check the actual Supabase
plan's pool limits before increasing replicas. Never run `--reload` in production.

## Supabase Auth and Google OAuth

Supabase Auth's **Site URL** must be the production frontend URL. Allow the exact
frontend redirect origin used by signup (`window.location.origin`), and explicitly
retain local development redirects only where intended. Prefer exact production
redirects; avoid broad production wildcard allowlists. The app currently supports
email/password with PKCE session handling; a successful notification test using a
mock auth service does not replace a real deployed sign-in/email-confirmation test.

Verify custom SMTP and Auth email limits before opening public email signup.
Supabase's default email service is for testing and restricts delivery to project
team addresses; it is not a public-signup mail service. Existing confirmed demo
accounts can still use password login. Do not disable email verification as a
workaround without an explicit product/security decision.

Google Calendar authorization is separate from Supabase sign-in. Configure the
Google Web application's authorized redirect URI as
`https://YOUR_API_DOMAIN/calendar/oauth/callback`, not the Vercel URL. Preserve the
existing state/PKCE/browser challenge handshake, secure cookies and callback
ownership. Use the exact frontend origin in CORS and do not mix localhost with
127.0.0.1 in local acceptance.

The current scopes are `calendar.events` and `calendar.calendarlist.readonly`.
Confirm Google consent-screen publishing/test-user settings before public release.
Testing-mode refresh tokens for these scopes can expire after seven days; broader
production use may require OAuth verification. Do not rotate the encryption key,
replace existing Google credentials or reconnect demonstration accounts merely to
prepare hosting. Separate production Google/Supabase projects are recommended
when moving beyond the controlled class demonstration.

## Release order and checks

1. Approve the hosting provider, service creation/costs, final domains and intended
   production Supabase project. Configure secrets privately. These steps were not
   performed by preparing this repository.
2. Explicitly apply versioned migrations in the chosen database with the migration
   identity. Startup validates checksums but never runs migrations. Development
   migrations 0001–0005 are already applied; do not re-import the SQLite workspace.
3. Provision the separate execution-only notification role and, if desired, the
   existing chat-maintenance identity with their documented grants. No global
   maintenance execution belongs to the API role.
4. Deploy the API, verify readiness 200 and protected requests without a valid JWT
   return 401. Authenticated responses use `Cache-Control: no-store`.
5. Configure Supabase redirects, Google callback, frontend API URL and exact CORS
   origins; deploy the frontend. Run real sign-in, refresh, logout and account-switch
   acceptance using ordinary accounts. Test Google connection only with approval.
6. Start the notification worker. Its ready log confirms restricted runtime and
   execution-only dispatch validation. Verify an opted-in synthetic task reminder,
   recurrence completion/pause cancellation, read/dismiss persistence and restart
   deduplication. Delete only the explicitly created acceptance records.
7. Check temporary Quick Capture expiration remains enforced. Notification and
   chat cleanup use separate identities/functions and must not share secrets.

The worker scans immediately and then every 15 seconds. It writes durable in-app
notifications regardless of an open browser; browser alerts still require an open
application and explicit permission. Web Push and email are not implemented.
Observe worker errors and connection usage; paused/sleeping hosts and external
Calendar outages can delay delivery. No cross-service atomicity is claimed.

## Local verification commands

```powershell
docker build -t dehaze-deployment-check:local .
# Configure runtime secrets through a private env file or hosting secret store.
docker run --rm --env-file PRIVATE_RUNTIME_ENV -p 8000:8000 dehaze-deployment-check:local
# Run as a separate process; use worker-only dispatch credentials.
python -m backend.notification_worker
```

From `frontend`: `node --test tests/*.test.js specs/*.test.js`, `npm run lint`,
`npm run build`. Backend local PostgreSQL fixtures require
`TEST_POSTGRES_ADMIN_URL` pointing only to a disposable local database. Never
point those destructive fixture setup/teardown routines at hosted Supabase.

## Provider documentation

- [Vite on Vercel](https://vercel.com/docs/frameworks/frontend/vite)
- [Railway Dockerfiles](https://docs.railway.com/builds/dockerfiles) and
  [start commands](https://docs.railway.com/deployments/start-command)
- [Render background workers](https://render.com/docs/background-workers) and
  [health checks](https://render.com/docs/health-checks)
- [Supabase Auth redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls)
  and [production SMTP configuration](https://supabase.com/docs/guides/auth/auth-smtp)
- [Google OAuth policies](https://developers.google.com/identity/protocols/oauth2/production-readiness/policy-compliance)
  and [token expiration](https://developers.google.com/identity/protocols/oauth2)
