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
before building, and configure backend CORS for the frontend origin. Never put API
keys in frontend environment variables. Vite's development proxy is not a production
API server; a preview/deployment must also have an API connection configured.

## Dashboard

- Overview shows In Focus, On the Horizon, and Thought Inbox beside a local day
  timeline, with expandable previews for laptop screens.
- Quick Capture saves exact original text and an editable Inbox note. Add as task
  opens manual task options. Enter adds a line; Ctrl/Cmd+Enter submits.
- Tasks offers All active, In Focus, On the Horizon, and Cleared filters. Inbox and
  Archive have dedicated views. Hash navigation supports browser back/forward.
- Newly completed tasks remain struck through until navigation, filter change, or
  refresh, so they can be unchecked immediately. Reopened tasks return to their
  last organized section, falling back to In Focus. Lists retain creation ordering.
- Item details support editing, task/note conversion, movement, completion/reopening,
  archive/restore, deletion, original capture text and attached reminders.
- Manual task entry starts in Thought Inbox. Its initial category is a starting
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

## AI Chat

Chat supports persistent conversations, task/note/reminder operations, clarification,
and confirmed actions. Enter sends; Shift+Enter adds a line. Basic action cards show
saved outcomes, failures and consequential assumptions. Replies support lightweight
bold emphasis. Date calculations and routine classification reasons are not
automatically narrated.

Deletion and broad plans require a fixed preview and Confirm/Cancel. Questions also
accept ordinary replies and proposed choices. Stale previews must be refreshed before
execution. Dashboard records refresh after Chat requests.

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

## Current limits

Quick Capture is manual. Google Calendar access, notification delivery, routines,
settings and Undo are unavailable. The day timeline uses local task deadlines.

## Source layout

`src/api/` handles HTTP requests, `src/components/` contains interface components,
and `src/utils/` contains scheduling, task and Chat helpers. `App.jsx` coordinates
navigation and dashboard data. See the [backend documentation](../backend/README.md)
for API, configuration and usage diagnostics.
