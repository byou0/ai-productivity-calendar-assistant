# Dehaze — AI Productivity Assistant

**EGR404, Fall 2026 · University of Rhode Island**

**Project partners:** Benson You and Joel Zumbahlen

Dehaze helps students and other people managing varied responsibilities capture
thoughts, organize work, and turn natural-language plans into reviewable actions.
It combines conventional task, routine, and Calendar controls with AI assistance,
so users can work directly or ask for help without giving up control.

[Features](#features) | [Architecture and resources](#architecture-and-resources) |
[Development progress](#deliverables-and-development-progress) |
[Local setup](#local-setup) | [Testing](#testing) | [Deployment](#deployment) |
[Limitations](#known-limitations)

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
- **AI Daily Brief:** compact, read-only observations grounded in authorized tasks,
  routine occurrences, and optionally Calendar data; caching and deterministic fallback.
- **Reminders and notifications:** saved reminder rules, persistent in-app delivery,
  read/dismiss state, and optional browser alerts while Dehaze is open.
- **Settings:** account-scoped organization, reminder, scheduling, and assistant
  preferences. Five appearances: Original Dehaze Light/Dark, Calm Editorial,
  Precision Workspace, and Ambient Intelligence. System mode follows the device
  for Original Light/Dark. Reduced-motion preferences are supported.
- **Public site and authentication:** homepage, email/password sign-in/registration,
  Privacy and Terms pages, session restoration, and authenticated workspace access.

## Architecture and resources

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
Claude Code and OpenAI Codex were used as development assistants. No external
training dataset is required; screenshots and workspace records are supplied by users.
The proposal considered Lab 6 voice-note/input synthesis and Lab 4 RAG concepts;
this repository does not establish direct reuse of lab code. Dedicated voice input
and a vector/RAG pipeline are not implemented.

## Deliverables and development progress

The submitted deliverables are the React/FastAPI application, persistence and
integration layers, operational documentation, and automated regression coverage.

The completed development stages include:

1. Local SQLite-backed task/capture services and conversational action workflows.
2. React workspace with direct task, note, routine, and Calendar management.
3. Authenticated PostgreSQL persistence, ownership/RLS, revision checks, and explicit migrations.
4. Per-user Calendar integration, screenshot review, notifications, and temporary-chat retention.
5. Contextual Ask AI, shared action reviews, Daily Brief, public pages, Settings,
   responsive/accessibility refinements, and five production appearances.

Compared with the proposal, Supabase became the primary multi-user persistence/auth
layer rather than a stretch goal. React/FastAPI is the delivered interface rather
than the proposed intermediate Streamlit interface. Calendar writes use the official
Google client instead of the proposed simple wrapper. Voice input and dedicated
RAG retrieval remain deferred. This README summarizes deliverables; it does not
substitute for the final evaluation report or claim every hosted path was verified.

## Local setup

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
| `OPENAI_API_KEY` | Server-only key for AI Chat, screenshot extraction, and AI brief generation |
| `OPENAI_MODEL` | Model available to your account with required tool/structured-output support |
| `OPENAI_VISION_MODEL` | Optional image-capable override for Screenshot Import |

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

For a release build with actual public production configuration supplied:

```powershell
npm --prefix frontend run build:release
```

This validates production Auth/API values and builds `frontend/dist`; it does not deploy.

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
put migration credentials into deployed runtimes. Deploy backend support for the
appearance enum before releasing the corresponding frontend options.

[Deployment](backend/DEPLOYMENT.md) and [Railway](backend/RAILWAY.md) contain the
per-service inventory. `.railway/railway.ts` is retained deployment configuration;
root `vercel.json` is an alternate multi-service configuration, **not** the selected
Vercel-frontend/Railway-backend release path. Deployment URLs are environment-specific; configure the public origins for the
intended release environment.

## Known limitations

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
- Appearance checks use local Chromium and deterministic fixtures. They are not a
  complete WCAG certification or a claim of testing every browser/device.
- Dedicated voice capture and semantic/vector retrieval remain outside the final
  delivered scope. Live external integrations still need release acceptance with
  authorized test accounts; mocked tests cannot replace it.
