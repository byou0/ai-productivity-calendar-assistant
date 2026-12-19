# Dehaze frontend

React/Vite frontend for the authenticated Dehaze workspace and public site.
The production stack is Vercel, Railway FastAPI/background worker, and Supabase
PostgreSQL/Auth. Deployment and secret configuration are documented in
[backend/DEPLOYMENT.md](../backend/DEPLOYMENT.md).

## Routes and authentication

`index.html` loads `src/main.jsx`, `AuthGate`, then the authorized workspace.
Signed-out visitors see the homepage at `/`; restored sessions open the workspace.
`/home`, `/privacy` and `/terms` are public. `/signin` and `/signup` use the existing
Supabase email/password forms. Workspace hash routes and OAuth callback hashes
retain their destinations. Public pages do not mount the workspace or request
private records. Vercel's SPA rewrite supports direct public-page visits/reloads.

The API transport obtains the current access token, attaches Bearer authentication,
and rejects stale responses after account changes. PostgreSQL independently verifies
tokens and ownership. User-dependent browser storage is scoped by account.

## Workspace

Original Overview, Focus/Horizon, Thought Inbox, Tasks & notes, Calendar, Routines,
Chat, Cleared and Archive navigation is preserved. All manual controls remain
available. Permanent deletion is manual-only; AI may archive records.

Quick Capture is the inline temporary AI workspace. Collapse preserves history and
drafts; New capture retires temporary history without deleting saved resources.
The global toolbar opens the same session. Continue in AI Chat explicitly promotes
that conversation. Temporary sessions expire after 24 hours of meaningful inactivity.
Screenshot extraction, review, confirmation and receipts share existing APIs.

Ask AI presents persistent Chat beside the workspace. Context markers reference
specific authorized records and can be removed. Expand keeps the same conversation
ID, draft and pending reviews in full Chat. Return restores the originating workspace.
Context is not approval; server validation and action journals remain authoritative.
Calendar writes require approval and retries must not replay successful writes.

## Manual workflows and recovery

Create Task and Item details share the same editor. Automatic placement is derived
from deadline/occurrence data; explicit manual placement survives unrelated edits.
Reset to automatic releases the pin. Date-only deadlines stay dates, while timed
values retain their timezone semantics. Recurrence controls the occurrence deadline
instead of an independent parent deadline. See [ROUTINES.md](../backend/ROUTINES.md).

Recurring completion records scheduled and actual completion times while leaving
the parent active. Cleared groups occurrences by parent and exposes individual
history. Reopening restores the intended occurrence without changing its anchor.
Archive supports restore and confirmed manual deletion, including selected batches.

Chat and AI Quick Capture use Enter to send and Shift+Enter for a newline. Manual
capture uses Enter to save and Shift+Enter for a newline. Saved messages, questions,
action receipts and request identities restore from the backend. Check saved
conversation reads history; Resubmit same request reuses its submission key;
Retry reply recovers a saved failure without replaying committed writes. Edit/Undo
use current revisions and recorded outcomes; conflicts require review.

Calendar details read current ETags. Uncertain requests retain their exact key,
body and ETag for recovery, rather than creating another operation. Google-deleted
events cannot be restored through Undo. See [CALENDAR.md](../backend/CALENDAR.md).

The notification bell provides the persistent inbox, read state, source navigation
and browser permission controls. In-app records work without browser permission;
foreground alerts need an open application. Web Push and email are not implemented.
App alerts are distinct from reminder notes and task deadlines. See
[NOTIFICATIONS.md](../backend/NOTIFICATIONS.md).

## Daily Brief

The compact Overview brief selects up to three grounded observations from saved
tasks, scheduled routine occurrences and optionally the connected Calendar.
AI chooses validated keys/reasons; displayed factual text and links come from the
authorized snapshot. It has no mutation tools. Missing/failed AI falls back to
current deterministic observations without blocking Overview.

Calendar inclusion is an explicit account-scoped preference with OpenAI-processing
disclosure. The server reads only the selected authorized Calendar. Known overlaps
require actual timed intervals; no available time or event duration is invented.

A persistent owner-scoped cache reuses results for the local day and coordinates
replicas with a short generation lease. Material changes mark the brief stale;
Refresh is bounded by a cooldown. The latest payload replaces the prior daily
payload. See [POSTGRES.md](../backend/POSTGRES.md) for ownership/cache details.

## Build and configuration

From this directory: `npm ci`, then `npm run build:release`. Output is `dist`.
The release build applies the exact public-variable allowlist and production Auth/API
checks. Vercel must use the `frontend` project root and rebuild with actual public
settings; never publish artifacts built with test fixture endpoints.

Public variables: VITE_AUTH_MODE=supabase, VITE_API_URL (Railway HTTPS root),
VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY (or the existing public anon-key
compatibility). Database credentials, OpenAI/Google secrets and maintenance URLs
belong exclusively on the backend. See `.env.example` for the public template.

Privacy and Terms describe implemented processing; they do not claim Google
verification, legal certification or fixed provider-retention guarantees. Support
email and operator identity are omitted by product-owner choice.

## Verification

`npm run test:auth`, `npm run lint` and `npm run build:release` cover the frontend.
Backend and isolated browser regression commands are in
[backend/TESTING.md](../backend/TESTING.md). Tests never substitute for real-account
acceptance of a deployed revision. No standalone experimental preview is required.

## Settings and personalization

Settings is available from the existing sidebar and mobile menu. Categories are
Appearance, Tasks & Organization, Notifications & Reminders, Calendar & Scheduling,
AI Assistant, and Account & Data. Preferences save through GET/PUT `/settings` with
an expected revision; conflicts preserve the local draft until the user explicitly
reloads. Drafts and cached preferences are account-scoped. Appearance/motion alone
are also cached for signed-out pages on the same device; authenticated account
preferences replace that visual cache when loaded.

Original Dehaze Light remains the default. Dark and device appearance use the same
components/navigation. Reduced motion supplements the device accessibility setting.
Calm Editorial, Precision Workspace and Ambient Intelligence are optional palette/typography adaptations using the same components and routes. Original Light and Dark remain the primary appearances. Production does not import the disposable design-study files.

Task defaults affect Create Task, direct manual task capture, and validated AI task
proposals. The upcoming window is 1-21 days (default 7); explicit manual destinations
remain pinned. Existing undated tasks retain their base placement; Inbox remains a
triage destination, and flexible windows do not become exact deadlines. Open task
views refresh on focus/visibility and every minute while visible, without editing
records. Saved ordering applies to Overview Focus/Horizon and task lists; explicit
view sorting takes precedence. Organization timezone changes task date boundaries,
not existing Calendar/routine schedules or device-local Calendar input conversion.

Notification Settings reuses the existing rule/browser-alert manager. Browser
permission and browser-alert enablement remain device/account-scoped. In-app alerts
do not require browser permission; Web Push is not implemented. Calendar Settings
reuses per-user OAuth, disconnect and preferred writable calendar controls. Response
style affects subsequent Chat/Quick Capture model context, never action approval.
No new account deletion/export capability is introduced.

Reminder defaults (lead time and date-only local hour) seed new editors and AI
suggestions; reminders remain off until enabled. Existing rules keep their timing.
The default event duration applies only to new manual Calendar forms, preserving
existing event intervals and extracted/AI proposals. Communication tone and response
detail affect subsequent assistant requests without changing approval requirements.
Preferences refresh on window focus/visibility (throttled to 15 seconds). Remote
updates preserve unsaved drafts and their original revision; conflicts require an
explicit reload. Calendar connection checks are not a push-sync status indicator.

PostgreSQL deployments require explicit migration 0007 before starting this backend;
see backend/POSTGRES.md. SQLite uses its existing additive initialization. No new
frontend secrets or environment variables are required.
