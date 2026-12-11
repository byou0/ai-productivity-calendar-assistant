# Frontend

React/Vite dashboard and Chat interface for the productivity assistant. The interface
uses FastAPI records; it does not insert sample tasks or events.

## Run and build

Complete the [initial setup](../README.md#run-locally) and start FastAPI, then run
from the repository root:

```powershell
npm --prefix frontend run dev
```

Open http://localhost:5173. Vite proxies `/api` to http://127.0.0.1:8000.

```powershell
npm --prefix frontend run build
npm --prefix frontend run preview
```

For deployment, provide a same-origin `/api` reverse proxy or set `VITE_API_URL`
before building, and configure backend CORS for the frontend origin. Only a
Supabase publishable/anon key belongs in frontend configuration; server secrets do not. Vite's development proxy is not a production
API server; a preview/deployment must also have an API connection configured.

## Supabase authentication and PostgreSQL mode

Copy `frontend/.env.example` to `frontend/.env.local` and supply the public URL and
publishable key from the **same** Supabase project as the backend. Never use a
service-role/secret key. The file is gitignored. `VITE_AUTH_MODE=supabase` explicitly
requires authentication; incomplete configuration displays a setup error rather
than opening the workspace. Supplying Supabase variables also enables this mode.
With no Supabase variables (or explicit `VITE_AUTH_MODE=sqlite`), the existing
single-workspace SQLite interface remains available. The backend must use the
matching database mode; there is no automatic SQLite fallback or data import.

The supported Supabase client handles email/password sign-in, registration, email
confirmation, session persistence, PKCE confirmation redirects, and token refresh.
In Supabase Auth, enable Email sign-in and configure the frontend Site URL and
allowed redirect URL (local `http://localhost:5173`, plus the deployed origin).
The confirmation email's redirect returns to that origin. A confirmation link
opened in another browser may require a subsequent password sign-in.

The workspace mounts only after session restoration/sign-in. Sign out closes it
immediately; signing in again switches accounts. The single API transport supplies
the current access token to FastAPI, which independently verifies JWTs and ownership.
Refresh occurs before requests when needed; 401 does not automatically replay a
mutation. A Google authorization 401 prompts Calendar reconnection without logging
out the Supabase user. A failed session restore offers retry or password sign-in.

Account changes abort pending requests, fence late results, and remount the workspace.
Manual capture drafts, Chat selections/drafts/outboxes, and Calendar write recovery
are namespaced by user. Old callbacks cannot write into a new account's namespace.
Re-signing into the original account restores that account's own unfinished drafts;
logout does not erase server conversations or actions. Benign Calendar view preferences
are kept. Browser storage is not an authorization boundary or encrypted secret store;
use a trusted browser profile and protect the application against XSS.

### Available PostgreSQL interface

- Tasks, notes, captures, recurring tasks, routines, reminders and Cleared history.
- Full Chat and temporary Quick Capture, persisted questions/confirmations and supported Undo.
- Per-user Calendar connection/preferences/events and the existing popup challenge handshake.
- Screenshot extraction and confirmed task/note/routine/event import, with account-scoped drafts.
- Notifications and reminder settings are supported after backend migration 0005 and worker startup. Browser alerts require explicit permission and an open application.
- Message editing remains unavailable. Unsupported operations never access SQLite.

### Local startup

For Vercel and the separate FastAPI/worker services, see the repository's
[deployment runbook](../backend/DEPLOYMENT.md). Set public build-time API/Auth
variables explicitly; the Vite development proxy does not run on Vercel.

From repository root, with an already migrated development database. Copy the
example only on first setup; edit an existing `.env.local` rather than overwriting it:

```powershell
npm --prefix frontend ci
Copy-Item frontend/.env.example frontend/.env.local
# Edit frontend/.env.local with public values before continuing.
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

In another terminal:

```powershell
npm --prefix frontend run dev
```

Open `http://localhost:5173`. Leave `VITE_API_URL` unset to use the local Vite proxy.
For a separate backend origin, set it to that backend's root URL, and configure
`CORS_ALLOWED_ORIGINS` with the exact frontend origin. Use HTTPS on both deployed
origins. Changes to `VITE_` settings require restarting Vite/rebuilding the frontend.

Backend-only secrets stay in the project-root `.env`: restricted `DATABASE_URL`,
`OPENAI_API_KEY`, Google client file/secret and `GOOGLE_TOKEN_ENCRYPTION_KEY`.
`MIGRATION_DATABASE_URL` is administrator configuration for migrations only.
Backend `SUPABASE_URL` must match the frontend project; retain asymmetric JWT
verification and its configured audience. Set `NOTIFICATIONS_SCHEDULER_ENABLED=0`
for PostgreSQL API processes; notification delivery runs in a separate worker.
See [backend setup](../backend/POSTGRES.md) and
[Calendar OAuth configuration](../backend/CALENDAR.md).

### Acceptance and tests

1. Register an account, confirm its email if required, and sign in. Verify invalid
   credentials show an error, and reload restores the session without another login.
2. Create/edit a task, a recurring task and a routine; complete an occurrence and
   inspect Cleared. Add/edit an attached reminder.
3. Use Chat to propose a task, confirm it and Undo it. Promote a Quick Capture conversation.
4. Leave a Manual draft/pending conversation, sign out, then sign in as a different
   user. Verify no previous items, Chat, pending cards, drafts or Calendar status appear.
   Re-signing into the original account restores only its own state.
5. Connect Calendar using the deployed/local callback configuration. Real Google
   mutations require a deliberately selected test calendar and explicit operator approval.
6. Verify screenshot extraction/review/confirmation, account-scoped drafts, notification read/dismiss/settings, and session-expiration recovery. See `backend/SCREENSHOT_IMPORT.md`.

Run tracked authentication tests with `npm --prefix frontend run test:auth`, plus
`npm --prefix frontend run lint` and `npm --prefix frontend run build`.
The existing local frontend regression suite uses Node's test runner. Automated
Auth tests use mocks; a real Supabase-issued sign-in and production email delivery
remain manual acceptance checks. No automated test creates a real Auth account.

## Dashboard

- Overview shows In Focus, On the Horizon, and Thought Inbox beside a local day
  timeline, with expandable previews for laptop screens.
- Quick Capture defaults to a compact AI conversation. A small Manual toggle shows
  the existing direct-to-Inbox form instead. AI capture uses Enter to send and
  Shift+Enter for a newline; Manual uses Enter for a newline and Ctrl/Cmd+Enter to save.
- Tasks offers All active, In Focus, On the Horizon, and Cleared filters. Inbox and
  Archive have dedicated views. Hash navigation supports browser back/forward.
- Create Task beside the task-page heading opens the shared item editor. It supports
  description, initial placement, priority, deadline and recurrence, with In Focus
  as its initial placement. A recurring task is saved atomically with its schedule;
  its occurrence supplies the effective deadline instead of an independent parent
  deadline. Creation navigates to the saved task's section without a page reload.
- Recurring-task checkboxes complete the outstanding or next scheduled occurrence,
  including future occurrences. The parent stays active. Cleared shows one card
  per recurring task, with cadence, latest completion, total completed count and
  View task. Expand Completed history to page through original scheduled dates
  and actual completion timestamps. Ordinary completed tasks remain individual.
  A failed detail refresh does not discard a saved completion or block history
  refresh. Ordinary-task completion/reopening keeps its existing behavior.
- Newly completed tasks remain struck through until navigation, filter change, or
  refresh, so they can be unchecked immediately. Reopened tasks return to their
  last organized section, falling back to In Focus. Lists retain creation ordering.
- Item details support editing, task/note conversion, movement, completion/reopening,
  archive/restore, deletion, original capture text and attached reminders.
- Manual Quick Capture task entry starts in Thought Inbox. Its initial category is a starting
  placement, without a manual pin. Later moves in Item details pin the chosen
  category through deadline edits. A small Reset to automatic action appears only
  for pinned tasks; save the edit to apply it. Automatic dated tasks move between
  In Focus and On the Horizon using the backend upcoming window (seven days by
  default). Inbox thoughts, notes and undated/contextual placement are preserved.
  Counts and views refresh while visible every minute and on returning to the tab.
- The day timeline shows exact deadlines and date-only entries. Flexible windows,
  reminders and unscheduled intentions are not calendar time blocks.

Reminder forms accept a date or date/time and use the browser timezone. Legacy
flexible reminders remain visible as unresolved. Resolving them retains original
wording; restoring them requires a valid schedule/timezone.

## Quick Capture conversations

AI Quick Capture has its own selection, independent of the full Chat selection and
URL hash. A temporary conversation is created only on first send. Follow-up input
continues that conversation, including multiple items, clarification and confirmation.
Task creation does not reset it. Switching modes, collapsing the panel or navigating
away retains a still-valid session; reopening restores saved messages, drafts and pending work.
Both Chat surfaces use the same composer, transport, response blocks and agent tools.

Temporary conversations do not appear in full Chat history. Continue in AI Chat
promotes the same conversation and opens its exact ID, retaining messages, controls,
draft/outbox and action history. Promotion failure keeps the capture for retry;
successful promotion clears the Quick Capture reference so its next send starts
fresh. Existing full Chat selection changes only for this explicit handoff.

New capture retires the previous temporary conversation while preserving saved
workspace items. It is blocked during an in-flight/unconfirmed submission; unanswered
clarifications/confirmations and unsent drafts require confirmation before switching.
Temporary captures expire after 24 hours since the last accepted user message or
replacement edit. Quick Capture checks on opening, returning to the app, and at the
expected expiration time. Only a server-confirmed expired/missing capture is cleared;
unsent composer text is kept for a fresh capture, with a brief notice. Active accepted
processing remains visible until it settles. Offline errors do not discard a capture,
and these checks never send messages or extend its lifetime. Promote captures you
want to keep in permanent history. Local session references/drafts depend
on browser storage, with in-tab fallback when storage is blocked.

Full Chat and AI Quick Capture use Enter to send and Shift+Enter for a newline.
Manual capture uses multiline Enter and Ctrl/Cmd+Enter to save, bypasses the AI model
and retains its Inbox note / Add as task workflow.

## Google Calendar

Overview's Your day timeline shows events from the preferred Google calendar,
including all-day and multi-day events, alongside distinctly labelled local task
deadlines. Selecting an event opens its current details in Calendar. Day navigation
updates both sources; Google pagination is explicit. The connection footer links
to Calendar for setup/selection. Calendar errors leave task deadlines usable.
The preview refreshes on focus/visibility return and every five minutes while
visible; returning from the Calendar page reloads it immediately.

Open **http://localhost:5173** and choose Calendar in the sidebar. Run the backend
on port 8000 using the existing Vite `/api` proxy. Use localhost consistently for
browser-facing app/API/callback URLs; mixing it with 127.0.0.1 breaks OAuth cookies.
The app offers the matching hostname when it detects a mismatch. Backend OAuth
setup is documented in [CALENDAR.md](../backend/CALENDAR.md).

Connect opens a Google authorization window; allow popups and complete consent.
The app checks local connection status and loads available calendars on success.
Choose a calendar to display a seven-day agenda. Today, previous/next seven days,
and a date picker control the range. More calendars / Load more events explicitly
retrieve additional pages. Read-only calendars are viewable; availability-only
calendars do not expose event details. Writable selections become the preferred
calendar. Disconnect retains Google events and removes the app's local access.

Schedule / 7 days switches between the agenda and a rolling seven-day time grid;
the choice is remembered locally. Both share the selected range, loaded events,
pagination and editor, without refetching on a view change. The grid displays all-day
events above timed duration blocks, places overlaps side by side and splits
overnight events across dates. Scroll to see all hours; headers remain visible.
Local labels adjust for 23-/25-hour DST days, including repeated-hour zone labels.
Very short events have a minimum clickable height. There is no drag/resizing;
click an event to open its existing editor.

New event and event details support title, date/time, all-day dates, description
and location. Creation offers a target calendar; moving existing events between
calendars is not supported. Times use the browser timezone automatically. All-day
Last day is inclusive in the form. Invalid ranges/DST gaps are rejected; ambiguous
fall-back times offer first/second occurrence choices only when necessary.

Details retrieve a current ETag. External edits cause a conflict requiring Reload
latest event and review; saving never silently adopts a new version. Deletion
requires confirmation. Successful mutations refresh the agenda. An uncertain
request preserves its exact key/body/ETag in session storage; Resume request and
Retry same request recover it without automatic replay or duplicate creation.
Other writes/disconnect remain blocked until that request resolves. If browser
storage is blocked, in-memory retries still work but reload recovery does not.
Event drafts may be present in session storage; OAuth tokens never are.

## AI Chat

Chat supports persistent conversations, task/note/reminder operations, clarification,
and confirmed actions. Enter sends; Shift+Enter adds a line. Basic action cards show
saved outcomes, failures and consequential assumptions. Replies support lightweight
bold emphasis. Date calculations and routine classification reasons are not
automatically narrated.

Deletion and broad plans require a fixed preview and Confirm/Cancel. Questions also
accept ordinary replies and proposed choices. Stale previews must be refreshed before
execution. Dashboard records refresh after Chat requests.

The latest completed user message has an **Edit message** action with Save and Cancel.
Enter saves the correction; Shift+Enter inserts a line. Regeneration preserves
earlier context and cancels superseded pending controls. Editing does not reverse
saved actions: Undo supported changes first, or send a new correction.

Successful workspace action cards expose **Undo**. Multi-action requests also
offer **Undo workspace actions**. Reversals affect saved data and refresh the
dashboard; later edits cause a conflict rather than being overwritten. Undo state
survives refresh and Continue in AI Chat. **Edit item** opens the existing item and
reminder editor with current data. **Edit event** navigates to Calendar, retrieves
the exact event and opens the existing editor; saving uses its current ETag.
Calendar creation and supported updates offer per-action **Undo** with version
checks. Later changes cause a conflict. An unfinished operation displays **Retry
Undo**; deleted Google events cannot be restored. No Calendar Undo is included in
workspace group reversal. These controls also appear in Quick Capture.
These controls and message editing use the same component in Quick Capture.

Connected Google Calendar can be queried and modified through either Chat
presentation. Deletions require confirmation, and ambiguous event references need
clarification. Event changes refresh Calendar and the Overview calendar. For an
uncertain Calendar error, use Retry reply to recover the same operation safely.
Reminder capture can create a missing associated task without asking permission;
dates without times are saved as date-only reminders. The notification service
uses its visible default hour for these reminders; it does not invent a task
deadline. Clarification appears once, with optional suggestions.

Use Delete chat in the selected thread's header to remove its saved history and
local draft. Tasks, notes, captures and reminders remain. Deletion is unavailable
while that chat is processing a reply.

## Recovery

History is restored through `#chat/<conversation-id>`. Selection, drafts and
unconfirmed submission keys are kept in browser local storage; canonical messages,
interactions and action results are stored on the backend.

- Check saved conversation reads existing history without generating another reply.
- Resubmit same request reuses the original submission key after an uncertain response.
- Retry reply deliberately retries a saved failure. Committed writes are not repeated,
  although another model request can incur API cost.
- New conversation leaves a failed thread available in history.

Errors preserve pending input. Reload restores processing and interaction state;
resolved controls stop being active. No OpenAI API key is stored in the browser.

Saved questions are complete replies: choices and the composer stay enabled even
when there is no separate assistant text. Legacy empty-response/question states
repair on restoration. Genuine failures disable/cancel old choices and offer safe
Retry reply where supported, including tool-budget failures in the same chat.

AI Calendar creation/rescheduling checks the target calendar for overlaps. A saved
conflict prompt offers Schedule anyway, Choose another time, or Cancel. New time
choices retain the event details and ask for missing scheduling information.
Availability is rechecked after delayed consent; changed conflicts can prompt
again. Other calendars are not included, and concurrent Google changes remain
possible. Existing event editing, Undo and manual Calendar controls are unchanged.

## Current limits

Settings and deleted Calendar event restoration remain unavailable. Web Push and
email are not implemented. Calendar events stay separate from workspace task deadlines. Calendar retains
the backend's loopback-only local profile model, not authenticated multi-user access.

## Source layout

`src/api/` handles HTTP requests, `src/components/` contains interface components,
and `src/utils/` contains scheduling, task and Chat helpers. `App.jsx` coordinates
navigation and dashboard data. See the [backend documentation](../backend/README.md)
for API, configuration and usage diagnostics.


## Workspace interactions

- In Focus shows overdue work first, followed by today, upcoming deadlines and
  undated work. This changes display order only, not saved categories or manual placement.
- Tasks & notes and Overview section views show both types by default. The Show
  filter can narrow to Tasks only or Notes only, independently of organization.
  Section and type restore from hashes such as `#tasks/in_focus/note`. Overview's
  View all opens `#section/on_horizon` (or In Focus) with both types visible.
- Quick Capture starts in AI mode on first use. The selected mode and unfinished
  Manual text, task option, section and date are saved in this browser. A successful
  save clears the text and date; a failed save keeps them. Enter saves the Manual
  capture, Shift+Enter adds a newline, matching the AI composers.
- Thought Inbox offers Make task, Keep as note and Discuss with AI. Make task
  and Keep as note open the existing editor with a selected type and a visible
  suggested destination (In Focus for tasks, On the Horizon for notes). Users can
  change the destination before saving. Existing organized destinations are kept
  during type changes. Cancel leaves the saved item unchanged. Saving updates
  the same record, preserving its capture reference, and provides an Open item
  shortcut. Discuss with AI opens an editable conversation draft referencing the
  saved item; it does not send the draft automatically.
- Cleared includes a Completed this week count, using local Monday midnight and
  current completion timestamps. Reopened items no longer contribute to the count.
- Active and archived item reads fail independently. Available records remain
  visible while a localized warning offers retry.
- Narrow screens use a Menu button; the weekly Calendar scrolls within its own
  panel. Chat keeps its composer visible while messages scroll independently.

Frontend checks: `node --test frontend/tests/*.test.js` from the repository root;
run `npm run lint` and `npm run build` from `frontend/`.


## Chat interaction feedback

Suggestion choices retain their existing submit behavior and show a selected/sending
state immediately. While a choice is being sent, the controls are disabled; recovery
continues through the existing saved submission and retry flow.

Clarification questions render inline as assistant text, with choice buttons only
when supplied. Answered questions keep their original wording without inactive
buttons or a generic resolved card; the following user message preserves the answer.
Original proposal context remains expandable when present. Cancelled or expired
clarifications retain a brief status note. Confirmation cards and their expandable
resolved history are unchanged. Pending questions remain fully interactive. Repeated successful action records render once at their latest occurrence,
matched by action ID; failures remain visible. Saved tool actions and completed tasks
use distinct labels. Available Edit/Undo controls and the persisted transcript are kept.

Workspace buttons, filters, completion controls and Calendar controls share hover,
pressed and focus feedback. Reduced-motion preferences disable their transitions.

## Notifications

The header bell shows the persistent inbox, unread count, source navigation and
reminder settings. In-app delivery works without browser permission. Enable browser
alerts explicitly from the bell; blocked or unsupported browsers retain the inbox.
Alerts use durable server claims and stable tags to avoid replay on polling/refresh.
Closing the app stops foreground alerts; saved in-app notifications remain.

Task and scheduled-routine creation offer an optional, initially disabled app
reminder. Date-only reminders show an explicit hour (initially 9 AM). Existing
eligible editors expose reminder settings for their saved schedule. AI confirmations
share these controls and execute accepted internal rules with the source action;
there is no second confirmation flow. Passive routines have no automatic reminders.
Google alerts are not duplicated for Calendar events. See
[backend notification documentation](../backend/NOTIFICATIONS.md) for scheduling,
connection/profile boundaries and deployment requirements.
