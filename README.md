# Dehaze: AI Productivity Assistant

**EGR404, Fall 2026 - University of Rhode Island**

**Project partners:** Benson You and Joel Zumbahlen

[Project Report](EGR404%20Final%20Project%20Report.pdf) | [Presentation Slides](AI%20Productivity%20and%20Calendar%20Assistant%20Presentation.pdf)

The project aims to create an AI-powered personal productivity application to simplify routine events, and task management through reminders and calendar events. Compared to calendar apps where the user manually enters and organizes event information, the application aims to make inputting events easier by using a natural language interface. Similarly, a model can assist with the workflow of importing a schedule via screenshot.

The application features a web interface, displaying an agenda of upcoming tasks and events, a calendar view, as well as task organization tools. It features notification delivery to ensure the user is aware of upcoming tasks as well as a daily summary of items the user should be aware of, with both lists for today and upcoming events, influenced by a priority system. Users can utilize both the web interface or the AI conversation to create and manage tasks and events in their calendar.


[Features](#features) | [Technology Stack](#technology-stack) |
[Getting Started](#getting-started) | [Testing](#testing) | [Deployment](#deployment) |
[Known Limitations](#known-limitations)

## Features

- **Tasks and Notes:** Organize responsibilities using Thought Inbox, In Focus, and On the Horizon, with priorities, deadlines, and automatic organization.
- **AI Assistant:** Manage tasks and calendar events through natural-language conversations, with contextual assistance, Quick Capture, and confirmation of proposed actions.
- **Calendar Integration:** View and manage scheduled events through a calendar interface with Google Calendar integration.
- **Screenshot Import:** Extract tasks and events from screenshots into editable drafts for review and confirmation.
- **Routines and Reminders:** Manage recurring responsibilities, schedule reminders, and receive in-app notifications.
- **Daily Brief:** Review upcoming tasks and events through a daily summary, with optional AI-generated insights.
- **Customization:** Adjust organization preferences and choose from five appearance themes.

## Technology Stack

| Component | Technologies |
| --- | --- |
| Frontend | React, Vite, JavaScript, CSS |
| Backend | Python, FastAPI, Pydantic, Uvicorn |
| Database & Authentication | Supabase (PostgreSQL and Authentication), SQLite for local development |
| AI Integration | OpenAI API for natural-language interaction, screenshot interpretation, and optional AI-generated summaries |
| Calendar Integration | Google Calendar API and OAuth 2.0 |
| Background Processing | APScheduler for reminders and scheduled maintenance |
| Hosting | Vercel (frontend), Railway (backend and background worker), Supabase (database and authentication) |
| Development | OpenAI Codex |

Dehaze uses a React frontend connected to a FastAPI backend, which handles application logic, AI requests, database operations, and Google Calendar integration. Supabase provides persistent storage and user authentication, while background processing supports reminders and notifications.

The application is deployed using Vercel, Railway, and Supabase.

Primary resources are [React](https://react.dev/), [Vite](https://vite.dev/),
[FastAPI](https://fastapi.tiangolo.com/), [Supabase](https://supabase.com/docs),
[OpenAI](https://platform.openai.com/docs),
[Google Calendar API](https://developers.google.com/workspace/calendar/api),
[psycopg](https://www.psycopg.org/psycopg3/docs/), and
[APScheduler](https://apscheduler.readthedocs.io/en/3.x/).

## Deliverables
Functional web app that demonstrates task/event creation capability from natural language. Demo includes screenshot interpretation into a calendar event, as well as use cases from a student standpoint (i.e. Remind me EGR404 lab is due Wednesday). Support task management, dashboard featuring an agenda/task overview, AI chat implementation. 

## Timeline
1.	Initial setup: Establish architecture and useful tools 
2.	Model task recognition, format, management. Define necessary operations.
3.	Basic Streamlit interface and dashboard with SQLite database persistence 
4.	AI Assistant integration (basic chat functionality with OpenAI API, expected response)
5.	AI Structuring and Tools (tool calls, output structure), allow AI to perform task-management tools and operations.
6.	Start frontend React development, integrate FastAPI and backend
7.	Calendar Integration – Integrate with Google Calendar events, attempt notification delivery
8.	Visual recognition – Interpret screenshots, create events, if necessary, events to be approved.
9.	Final database integration, application tests, potential voice input if time permits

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

- **AI functionality:** Natural-language interactions, screenshot interpretation, and AI-generated summaries require access to the OpenAI API and may incur usage costs. AI-generated results should be reviewed for accuracy.
- **Google Calendar:** Integration requires Google OAuth authorization. Users may need to reconnect their accounts if authorization expires or is revoked. Calendar updates are not synchronized automatically in real time.
- **Notifications:** Reminders depend on the background worker being active. Browser notifications require Dehaze to be open and do not support background push notifications.
- **Account Management:** Account deletion and data export are not currently implemented.
