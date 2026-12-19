# Dehaze — AI Productivity Assistant

**EGR404, Fall 2026 — University of Rhode Island**

**Project partners:** Benson You and Joel Zumbahlen

Dehaze is an AI-powered productivity application developed to simplify task
organization, routine management, reminders, and calendar scheduling through
natural-language interaction. It addresses the repetitive manual entry involved
in recording and organizing responsibilities, including importing schedule details
from screenshots.

Designed with student workflows in mind, Dehaze helps users capture course
deadlines, manage recurring study routines, and review upcoming tasks and events.
Users can work through conventional interface controls or AI-assisted workflows:
create and edit records directly, describe a plan in conversation, or review
editable suggestions extracted from an image. AI assistance complements direct
control rather than replacing it.

[Features](#features) | [Technology Stack](#technology-stack) |
[Getting Started](#getting-started) | [Testing](#testing) | [Deployment](#deployment) |
[Known Limitations](#known-limitations)

## Features

- **Tasks and notes:** In Focus, On the Horizon, and Thought Inbox; priorities,
  date-only/timed deadlines, automatic placement with manual overrides, filtering,
  completion/reopening, Cleared history, and Archive restore/manual deletion.
- **Routines and recurring responsibilities:** scheduled and passive routines,
  recurrence rules, individual occurrence completion, and history.
- **Calendar:** agenda and rolling seven-day views, per-user Google OAuth, event
  creation/editing/deletion, timezone-aware review, and supported Edit/Undo.
- **Persistent AI Chat:** multi-turn conversations, record lookup, clarifications,
  structured action proposals, selected-action confirmation, and named receipts.
  AI Calendar writes require explicit approval. Some reversible local actions may
  save directly under the configured policy, with Edit/Undo; AI cannot permanently
  delete tasks.
- **Quick Capture:** inline temporary AI scratchpad, distinct from persistent Chat.
  Close/collapse preserves the session; New capture retires temporary history
  without deleting saved resources. Sessions expire after 24 hours of meaningful
  inactivity. Continue in AI Chat deliberately promotes a session.
- **Ask AI:** contextual access to the same persistent Chat system, with removable
  record references and expansion into full Chat without duplicating conversations.
- **Screenshot Import:** PNG/JPEG/WebP extraction into editable drafts, compact
  selection and batch confirmation, per-item results, and failed-item recovery.
  Extraction itself does not create records or Calendar events.
- **Daily Brief:** a deterministic, read-only briefing is available without model
  calls. Optional AI assistance selects grounded observations from authorized
  records; model failure falls back to deterministic results. See the behavior
  and cost controls below.
- **Reminders and notifications:** saved reminder rules, persistent in-app delivery,
  read/dismiss state, and optional browser alerts while Dehaze is open.
- **Settings:** account-scoped organization, reminder, scheduling, and assistant
  preferences. Five appearances: Original Dehaze Light/Dark, Calm Editorial,
  Precision Workspace, and Ambient Intelligence. System mode follows the device
  for Original Light/Dark. Reduced-motion preferences are supported.
- **Public site and authentication:** homepage, email/password sign-in/registration,
  Privacy and Terms pages, session restoration, and authenticated workspace access.

### Daily Brief behavior and cost controls

AI assistance is **off by default**. Enable **AI-assisted Daily Brief** in
Settings > AI Assistant and click **Save preferences** to apply the change.

- With AI off, Overview and **Refresh** use the deterministic briefing. The backend
  enforces the saved preference, including requests that change Calendar inclusion;
  a changed summary does not by itself mean a model call occurred.
- With AI enabled, the backend can generate a brief for a new local-day cache.
  The cache is scoped to the account, timezone, and Calendar-inclusion choice;
  ordinary Overview visits reuse matching cached results rather than calling AI
  on every visit. Changing timezone or Calendar inclusion can select a new cache.
- Relevant record changes during the same day produce an updated deterministic
  briefing marked stale instead of automatic paid regeneration. **Refresh with AI**
  requests regeneration, subject to a 60-second cooldown and a generation lease
  that prevents duplicate simultaneous requests.
- AI generation may consume API credits. Turning it off prevents new Daily Brief
  model calls; requests already in progress may finish. The brief never executes
  task, routine, or Calendar mutations.

## Technology Stack

| Layer | Implementation |
| --- | --- |
| Frontend | React, Vite, JavaScript, semantic CSS theme tokens; Supabase JS client |
| API | Python, FastAPI, Pydantic, Uvicorn; shared services with explicit persistence implementations |
| Persistence/authentication | Supabase PostgreSQL/Auth, psycopg 3, verified asymmetric JWTs, explicit ownership predicates and forced RLS |
| Local development | SQLite single-workspace mode; not a public multi-user deployment mode |
| AI | OpenAI API for structured tool calling, screenshot interpretation, and grounded brief selection |
| Calendar | Official Google Calendar API client and OAuth libraries; encrypted per-user credentials |
| Background work | APScheduler wake-ups; PostgreSQL owns notification, lease, deduplication, and cleanup state |
| Hosting | Vercel frontend, Railway FastAPI and separate persistent worker, Supabase database/authentication |

The browser calls FastAPI through the centralized authenticated transport. Services
validate actions and revisions; PostgreSQL operations use transaction-local owner
identity. Calendar credentials and AI/database secrets remain server-side. Web
replicas do not run the Railway dispatch loops or apply migrations at startup.

Primary resources are [React](https://react.dev/), [Vite](https://vite.dev/),
[FastAPI](https://fastapi.tiangolo.com/), [Supabase](https://supabase.com/docs),
[OpenAI](https://platform.openai.com/docs),
[Google Calendar API](https://developers.google.com/workspace/calendar/api),
[psycopg](https://www.psycopg.org/psycopg3/docs/), and
[APScheduler](https://apscheduler.readthedocs.io/en/3.x/).
## Getting Started

Commands below run from the repository root in PowerShell. Use Python **3.12**
(the Docker baseline), Node **22.12+** with npm, and an existing or new Supabase
project for authenticated mode. Never overwrite an existing `.env` or database.

### 1. Clone and install

```powershell
git clone https://github.com/byou0/ai-productivity-calendar-assistant.git
cd ai-productivity-calendar-assistant
python -m venv backend/.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
Copy-Item .env.example .env
Copy-Item frontend/.env.example frontend/.env.local
```

On macOS/Linux, activate with `source backend/.venv/bin/activate` and use `cp`
for the two copies. `requirements.production.txt` is the separate pinned **Linux
container** dependency snapshot; use `requirements.txt` for local installation.

### 2. Configure authenticated PostgreSQL

In a new Supabase project, use asymmetric signing keys (ES256/RS256) and email/password
Auth. Configure the local frontend origin `http://localhost:5173` in Auth's site/redirect
settings; deployed origins must be configured separately. Email confirmation follows
the Supabase project's policy.

Follow [PostgreSQL setup](backend/POSTGRES.md#setup) to create the restricted API
role and the two execution-only maintenance roles **before** the first migration.
Set separate passwords securely, then fill the root `.env`:

| Backend variable | Purpose |
| --- | --- |
| `MIGRATION_DATABASE_URL` | Administrator direct/session connection used only for explicit migrations |
| `DATABASE_URL` | Restricted `dehaze_api` connection, never a superuser/BYPASSRLS login |
| `SUPABASE_URL` | Public project URL; must match frontend configuration |
| `CORS_ALLOWED_ORIGINS` | Exact frontend origins, e.g. `http://localhost:5173` |
| `OPENAI_API_KEY` | Server-only key for AI Chat, screenshot extraction, and opted-in AI brief generation; not needed for deterministic summaries or direct task management |
| `OPENAI_MODEL` | Model available to your account with required tool/structured-output support |
| `OPENAI_VISION_MODEL` | Optional image-capable override for Screenshot Import |
| `DAILY_BRIEF_MODEL` | Optional backend-only brief model override; otherwise uses `OPENAI_MODEL` |
| `SUPABASE_JWT_AUDIENCE` | Optional; defaults to `authenticated` |
| `POSTGRES_POOL_MAX_SIZE` | Optional; Railway configuration starts with `2` per runtime pool |

Remote database URLs require TLS (`sslmode=require` at minimum). Shared Supabase
Session pooler usernames are project-qualified, e.g. `dehaze_api.PROJECT_REF`.
URL-encode password components. Do not publish complete connection strings.

Apply migrations explicitly, then finish the runtime grants documented in POSTGRES.md:

```powershell
python -m backend.postgres.migrate
```

The runner applies **0001 through 0007** in order: owner schema, RLS, temporary-conversation
lifecycle, workspace-import archival/ledger support, notifications, Daily Brief,
and preferences. It skips matching applied versions and rejects changed checksums.
Do not edit applied SQL, reset migration history, or run the workspace importer as
part of setup. The importer is a separate operator tool, not a prerequisite.

Configure `frontend/.env.local` with **public values only**:

```dotenv
VITE_AUTH_MODE=supabase
VITE_SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLIC_PUBLISHABLE_KEY
```

A legacy public anon key may use `VITE_SUPABASE_ANON_KEY` instead. Omit
`VITE_API_URL` locally to use Vite's `/api` proxy to port 8000. Never place database,
maintenance, OpenAI, Google client-secret, or encryption credentials in `VITE_` variables.

### 3. Optional Google Calendar integration

Enable Google Calendar API and create a **Web application** OAuth client. Register
`http://localhost:8000/calendar/oauth/callback` and add your account as a test user
while consent is in Testing. The app requests `calendar.events` and
`calendar.calendarlist.readonly`; it does not request calendar/ACL administration.

Set `GOOGLE_OAUTH_CLIENT_FILE` to the private downloaded JSON, or supply the entire
JSON through server-only `GOOGLE_OAUTH_CLIENT_JSON`. Set `GOOGLE_OAUTH_REDIRECT_URI`
and a stable `GOOGLE_TOKEN_ENCRYPTION_KEY`. Generate the key locally:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Store that output privately; losing/changing it prevents decrypting existing
credentials. Restart the backend, sign into Dehaze, and connect Google from Calendar
or Settings. See [Calendar setup](backend/CALENDAR.md) for HTTPS callbacks, frontend
return origins, and recovery. No Calendar connection is required for ordinary task use.

### 4. Start the application

```powershell
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

In another terminal:

```powershell
npm --prefix frontend run dev
```

Open **http://localhost:5173**. API schemas are at **http://localhost:8000/docs**.
`/health/live` and `/health/ready` are the production PostgreSQL health endpoints.
Missing AI credentials prevent AI generation, not direct task management; Daily
Brief has a deterministic fallback.

For a **single-user local SQLite** session instead, omit `DATABASE_URL`, keep
`APP_ENV` out of production mode, and set `VITE_AUTH_MODE=sqlite`. Do not expose
SQLite mode publicly or treat its local profile as authenticated user isolation.
SQLite initializes additively on startup; no PostgreSQL migration is involved.

### 5. Background notifications and cleanup

For PostgreSQL, configure the separate restricted
`CHAT_MAINTENANCE_DATABASE_URL` and `NOTIFICATION_MAINTENANCE_DATABASE_URL` from
[POSTGRES.md](backend/POSTGRES.md) and [NOTIFICATIONS.md](backend/NOTIFICATIONS.md).
The combined worker also needs the ordinary `DATABASE_URL`. It never uses the
migration administrator connection. Set the local API's `CHAT_CLEANUP_ENABLED=0`
and `NOTIFICATIONS_SCHEDULER_ENABLED=0` when using the dedicated worker:

```powershell
$env:NOTIFICATION_POLL_INTERVAL_SECONDS="60"
python -m backend.background_worker
```

Keep the worker running for timely dispatch and cleanup. Railway uses 60-second
notification and cleanup intervals; the standalone notification-worker default is
15 seconds. Database rules/leases survive restarts. In-app alerts persist without
an open browser, but browser pop-ups require permission **and an open Dehaze tab**.
Web Push and email delivery are not implemented. Existing historical temporary
conversations protected by migration 0003 are not bulk-purged automatically.

## Testing

With the Python environment activated and frontend dependencies installed:

```powershell
python scripts/verify_workspace.py
npm --prefix frontend run test:auth
npm --prefix frontend run lint
npm --prefix frontend run build
git diff --check
```

The maintained offline runner uses temporary SQLite and mocked providers. Frontend
tests cover authentication transport, account isolation, selection/approval,
workflow state, settings, themes, contrast pairs, and UI foundations. The optional
`--legacy` runner needs additional local fixtures not all tracked in a fresh clone.

[Backend testing](backend/TESTING.md) documents broader unittest discovery,
disposable local PostgreSQL integration, and guarded browser checks. Real PostgreSQL
tests skip without a suitable local instance; never point destructive database
fixtures at hosted Supabase. Automated OpenAI/Google mutations use mocks. Passing
these tests does not establish live OAuth, model access, browser delivery, or
production acceptance.

For a production build with the required public configuration supplied:

```powershell
npm --prefix frontend run build:release
```

This validates production Auth/API values and builds `frontend/dist`; it does not deploy.
Verify sign-in, Google consent, and notification delivery with authorized accounts
in the target environment before public release.

## Deployment

- **Vercel:** project root `frontend`, Vite, `npm ci`, `npm run build:release`, output
  `dist`. Set `VITE_API_URL=https://YOUR_RAILWAY_BACKEND_DOMAIN` without `/api` for
  the root-routed Railway API. Public and workspace deep links use the SPA rewrite.
- **Railway API:** repository-root Dockerfile and `backend.railway_app:app`; binds
  `0.0.0.0` and assigned `PORT`, requires PostgreSQL, and disables embedded dispatch.
- **Railway worker:** same image, `python -m backend.background_worker`, no HTTP port,
  dedicated maintenance credentials. Keep it persistent rather than sleeping.
- **Supabase:** all seven migrations, restricted roles, asymmetric Auth signing keys,
  and correctly matched frontend/backend project URLs.

Set `APP_ENV=production`, exact HTTPS `CORS_ALLOWED_ORIGINS`, Supabase Auth redirects,
and the exact Railway Google OAuth callback. Preserve the encryption key. Do not
put migration credentials into deployed runtimes. Deploy matching frontend/backend
revisions and apply required migrations before starting the backend.

[Deployment](backend/DEPLOYMENT.md) and [Railway](backend/RAILWAY.md) contain the
per-service inventory. Railway configuration is in `.railway/railway.ts`. Set the
Vercel project root to `frontend`; the repository-root multi-service `vercel.json`
is not used for the Vercel-frontend/Railway-backend deployment. Configure public
origins for the intended environment.

## Known Limitations

- AI and screenshot extraction require an accessible, compatible OpenAI model and
  can incur API costs. Source grounding/validation reduces unsupported output but
  does not make AI judgment infallible. Review consequential changes.
- Google consent/testing restrictions and token revocation can require reconnecting.
  Calendar reads occur on refresh; automatic watch-channel/push synchronization is
  not implemented. Deleted Calendar events are not recreated by Undo.
- Notification timing depends on a running worker and polling/lease recovery.
  Browser alerts are not background Web Push.
- Account deletion and data export are not implemented. JWT expiration applies;
  user revocation is not rechecked on every request. See the public Privacy/Terms
  pages and [AI safeguards](backend/AI_SAFETY.md) for relevant behavior.
- Dedicated voice capture and semantic/vector retrieval are not implemented.
