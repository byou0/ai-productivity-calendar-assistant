# Dehaze workspace integration

The approved hybrid interface is the application interface on
`experimental/frontend-new`. The standalone experimental preview is retired.
No merge, deployment, hosted mutation or database migration was performed.

## Application wiring

`index.html` -> `src/main.jsx` -> `auth/AuthGate.jsx` -> `App.jsx`.
Supabase mode restores/refreshes the session before rendering the account-keyed
workspace. Central API transport obtains the access token, attaches Bearer auth,
and fences stale responses after logout/account changes. PostgreSQL independently
verifies identity and resource ownership. SQLite remains an explicit local mode.
There is no mock adapter, fixed clock or synthetic dataset in the application.

The original Overview, Focus/Horizon, Thought Inbox, Tasks & notes, Calendar,
Routines, Chat, Cleared and Archive routes remain. App imports `workspace.css` for
shared workspace/assistant/review layouts; no experimental entry point is required.

## Interaction contracts

- Quick Capture: original inline panel near the top of Overview, with Manual,
  screenshot import and collapse/expand controls. Sending starts a temporary
  conversation lazily and displays its transcript. Collapse preserves state;
  New capture explicitly retires temporary history, with unfinished-work protection.
  Saved resources and screenshot review survive. The toolbar reveals/focuses this
  same mounted panel on other destinations. Temporary sessions expire server-side
  after 24 hours of meaningful inactivity; they are excluded from saved Chat.
- Ask AI: a compact presentation of persistent Chat, with lazy conversation creation,
  saved-conversation selection, removable explicit context references and shared
  drafts. Expand uses the same conversation ID in full Chat. Return restores the
  originating workspace/hash and search. Context records are reread through the
  existing authorized APIs; chips never grant permissions or approve writes.
- Context entry points: saved task/note details, Inbox discussion, Calendar dates
  and events, routine series and outstanding occurrences. Changed/missing targets
  fail with a recoverable explanation. No whole lists are attached silently.
- Overview: Quick Capture, deterministic daily brief, original Focus/Horizon/Inbox
  previews and routine/Calendar widgets. The duplicate High-priority list stays
  consolidated. Brief counts use API records and local date/occurrence semantics;
  there is no model call or synthetic recommendation.
- Reviews/receipts: shared ResponseBlocks and confirmation projection retain exact
  selected/edited payloads, excluded rows, Calendar before/after and timezone,
  named outcomes, partial failures and safe retries. Server approval and journals
  remain authoritative. AI permanent deletion remains prohibited; manual deletion
  uses the existing authorized controls.

## Local application startup

Configure backend `.env` as described in `backend/POSTGRES.md` and
`backend/DEPLOYMENT.md`. Run from repository root:

```powershell
backend/.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
npm --prefix frontend run dev
```

Copy `frontend/.env.example` to `.env.local` if needed. Public frontend settings:
`VITE_AUTH_MODE=supabase`, `VITE_SUPABASE_URL`,
`VITE_SUPABASE_PUBLISHABLE_KEY`, and optionally `VITE_API_URL`.
Never put backend credentials or service-role keys in Vite variables.
Open the actual application at http://localhost:5173/ and sign in.
The default local `/api` proxy targets port 8000. For a direct backend URL,
configure exact CORS origins. Existing Google OAuth continuation is unchanged.
Migrations remain an explicit administrative step outside application startup.

## Verification performed

- `npm --prefix frontend run test:auth`: 100 passing tests.
- `backend/.venv/Scripts/python.exe scripts/verify_workspace.py --legacy`:
  201 passing SQLite/mocked-provider/authentication-policy regression tests.
- `npm --prefix frontend run lint`, `npm --prefix frontend run build`, and
  `git diff --check`: pass. There is no separate TypeScript check configured.
- `node scripts/verify_workspace_browser.mjs`: actual index.html and real disposable
  SQLite HTTP persistence, with mocked AI/vision providers. It verifies temporary
  conversation exclusion from Chat, navigation/drafts, pending approval after reload,
  no write before confirmation, one saved task/receipt, Clear preserving resources,
  persistent Chat expansion/return, context removal, screenshot extraction/review/save,
  original routes and tablet/390px/360px layouts. Generated images go to ignored
  `test-results/workspace-browser/`.
- The old promotion fixture used AI deletion. It now tests approval/promotion with
  archiving and separately asserts deletion rejection without removing the item.
  The regression file is explicitly retained in Git despite the legacy test-folder
  ignore policy. No backend permission was weakened.

No real Supabase-issued test session was available for browser acceptance.
Supabase login/logout, hosted PostgreSQL persistence/RLS and connected Google
Calendar operations therefore remain manual acceptance items. Authentication and
account-boundary tests use mocked SDK/token fixtures. Calendar approval/retry/Undo
and cross-owner rules are covered by existing mocked-provider tests, not live writes.
Screen-reader and on-device soft-keyboard acceptance were not performed.

## Repeat the isolated browser check

This is a test harness, never an alternate application or authentication bypass.
Use a fresh isolated Chromium profile and disposable backend per run:

```powershell
backend/.venv/Scripts/python.exe scripts/workspace_browser_server.py
# Second terminal: process-local settings only; do not change normal .env.local.
$env:VITE_AUTH_MODE='sqlite'
$env:VITE_API_URL='/api'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173
# Launch an isolated Chromium browser with remote debugging on 9342 at this URL.
node scripts/verify_workspace_browser.mjs
```

The server ignores project secrets, binds loopback, disables schedulers, creates
and removes only its own temporary database, and mocks paid providers. Restart it
for each browser run. Browser checks assert backend results over real HTTP; they do
not override frontend API functions. Do not run the harness against a real workspace.

## Cleanup

Removed `frontend/experiments/hybrid.html`, four obsolete preview/browser scripts
(`verify_hybrid.py`, `verify_hybrid_ui.mjs`, `verify_inline_capture.mjs`,
`verify_original_capture.mjs`), and the generated `hybrid-ui`,
`hybrid-inline-capture`, `hybrid-original-capture` PNG galleries.
Renamed/trimmed production styles from `hybrid.css` to `workspace.css`, removing
unused Capture-sidebar and mode-switch rules. Production components, frontend
specs, backend safeguard tests, migrations, other QA bundles, design documents,
import manifests, Calendar credentials and the full-redesign branch are preserved.
