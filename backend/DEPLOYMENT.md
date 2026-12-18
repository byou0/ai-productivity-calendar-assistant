# Deployment runbook

Production uses Vercel for React/Vite, Railway for FastAPI and the combined
background worker, and Supabase for PostgreSQL/Auth. See [RAILWAY.md](RAILWAY.md)
for service commands, credentials and worker configuration. The Vercel project
root is `frontend`; the repository-root multi-service configuration is not used.

## Services and build configuration

| Service | Repository root/build | Start/output | Health |
| --- | --- | --- | --- |
| Vercel frontend | Set project root to `frontend`; `vercel.json` uses `npm ci` and `npm run build:release` | `dist` | Open frontend and verify authenticated loading |
| Railway/Render API | Repository-root Dockerfile, Python 3.12, non-root UID 10001 | Image CMD: `uvicorn backend.railway_app:app --host 0.0.0.0 --port $PORT` | `/health/ready`; `/health/live` for process liveness |
| Combined worker | Same Dockerfile/image; separate worker service | Override start command with `python -m backend.background_worker` | Process supervisor, sanitized ready log and processing; no HTTP port |

Use a Node version supported by the installed Vite version (22.12+ or a compatible
newer LTS). Vite's development `/api` proxy is not a production proxy. The UI uses
hash navigation for workspace views; public paths such as `/privacy` use the
SPA rewrite in `frontend/vercel.json`.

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

### Vercel configuration

Use project root `frontend`, framework Vite, install `npm ci`, build
`npm run build:release`, and output `dist`. The public API URL is the Railway
HTTPS root without `/api`. Configure exact Supabase Auth redirect origins and
CORS_ALLOWED_ORIGINS, and rebuild after changing public Vite values. Public pages
and authentication forms use the same application; no preview adapter is involved.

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
| `OPENAI_MODEL` | Chosen supported model | Omit | Used by Chat and as the brief default |
| `DAILY_BRIEF_MODEL` | Optional override | Omit | Read-only Daily Brief selection |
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

## Updates, health and recovery

Migrations 0001-0006 are applied, as confirmed by the project operator. Application
startup validates packaged checksums; it never applies migrations. For future
schema changes, use the separate migration identity before releasing dependent
web/worker code. Never alter applied SQL or migration history.

Release the backend and combined worker using the same reviewed revision. Verify
`/health/live`, `/health/ready`, missing-token rejection, authenticated access and
account isolation. Configure the frontend's actual public values, then rebuild it.
Check public routes by direct visit/refresh, Supabase sign-in/session restoration,
Quick Capture continuity, Ask AI expansion, task/routine operations and approvals.

The configured Railway worker polls notifications every 60 seconds and separately
sweeps temporary conversations every 60 seconds. Durable processing/claims prevent
duplicates across restarts; browser alerts still require an open app and permission.
Web Push and email delivery are not implemented. Monitor worker logs, database
connection usage and provider failures; do not run dispatch inside API replicas.

Rollback by restoring the prior application revision while retaining additive
schema changes. Do not drop tables, reset migration history, rerun the workspace
import or disconnect Calendar as a rollback mechanism. Preserve the existing token
encryption key and per-user Calendar credentials.

Regression tooling and safe isolated database requirements are in [TESTING.md](TESTING.md).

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
