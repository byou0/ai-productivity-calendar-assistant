# Frontend (working name: Dehaze)

Laptop-focused React dashboard for the productivity assistant. Uses real FastAPI
records; no sample tasks or events are inserted.

## Run locally

Start the backend from the repository root in one terminal:

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

In another terminal, also from the repository root:

```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```

Open http://localhost:5173. Vite forwards `/api` requests to FastAPI at
`http://127.0.0.1:8000`.
For deployment, provide a same-origin `/api` reverse proxy or set `VITE_API_URL` to
an appropriate API URL before building and configure backend CORS accordingly.
Never put credentials or API keys in frontend environment variables.

## Available workflow

- Overview: expandable In Focus, On the Horizon, and Thought Inbox previews beside
  a day timeline, designed for laptop viewports of 1024px and wider.
- Quick Capture uses Enter for new lines and Ctrl+Enter / Cmd+Enter to submit.
  It saves exact original text with an editable inbox note. Add as task
  reveals a section and optional date-only deadline; detailed scheduling is in the editor.
- Tasks combines All active, In Focus, On the Horizon, and Cleared filters. Inbox and Archive
  have dedicated views. Sidebar navigation supports browser back/forward via hashes.
- Newly checked tasks stay struck through in their current list until navigation,
  a Tasks filter change, or a full refresh. Completion saves immediately; the
  temporary row remains available to uncheck. Previously completed tasks appear
  only under Cleared. Unchecking restores Focus or Horizon; tasks with no organized
  history (including Inbox origins) return to In Focus. Inbox remains a manual
  placement option. Lists use
  creation time and ID for stable ordering across edits, reopening, and refreshes.
- Item details: edit, convert a note to a task, move, complete/reopen, archive/restore,
  delete, review original capture text, and manage associated reminders.
- The day timeline shows exact deadlines as markers and date-only deadlines above
  it. Flexible windows, reminders, and unscheduled intentions are not time blocks.
  Dates/times display in the browser's timezone. Google Calendar is not connected.
- AI Chat supports saved multi-turn conversations, text/error responses, explicit
  retries, and restored history through `#chat/<conversation-id>`. It can read saved
  tasks, notes, captures, deadlines, and reminders through bounded backend tools,
  and create/edit/manage tasks, notes, and attached reminders through validated
  write tools, with confirmation where required.
  Calendar access, settings, routines, and notification delivery
  remain unavailable. Quick Capture is unchanged and still uses the manual workflow.

## Chat recovery

Start a conversation from AI Chat. Enter sends; Shift+Enter adds a new line. The
backend saves accepted messages before calling OpenAI. Errors appear as persistent
reply cards with Retry when supported. Checking/restoring a conversation never
regenerates a reply. Use New conversation to leave a failed thread unresolved.

Conversation selection, drafts, and unconfirmed submission keys are kept in
browser local storage; the backend stores canonical history in SQLite. Reloading
restores saved messages and pending processing. If acknowledgement was lost, Check
saved conversation performs a read; Resubmit same request safely reuses the original
submission key. Retry reply is a separate deliberate attempt for a saved failure.
Retries can incur another API request. No API key is sent to or stored in the browser.

The text/error block renderer and shared API support future compact Quick Capture
conversations. That interface, full resource widgets, and Undo are not enabled
in this milestone. Architecture decisions are maintained in the local development log.

Use Delete chat in the selected conversation's header to permanently remove it.
Confirming removes its saved messages and local draft; tasks, notes, captures, and
reminders are kept. The button is unavailable while that chat is processing a
reply. Failed deletions leave the conversation and draft available for retry.

## Structure

`src/api/` handles HTTP requests; `src/components/` contains reusable interface
parts; `src/utils/` contains date and scheduling helpers. `App.jsx` coordinates data
and navigation. API failure states preserve form input and allow retrying initial load.

## Checks

```powershell
npm --prefix frontend run build
```

Browser visual/interaction checks are still required for the first UI pass.


## Validated Chat actions (Milestone 3)

Chat can create/edit tasks and notes, move them, complete/reopen, archive/restore,
and manage attached date-only/timed reminders. Basic action cards show committed
outcomes, failures and meaningful assumptions. Pending questions support ordinary
replies and suggested choices. Deletion and broad plans require Confirm/Cancel;
stale previews must be refreshed before execution. Undo is not enabled.

A whole request is planned before writes. Confirmations preview a fixed set of
operations; the backend checks revisions and permission again before executing.
The dashboard refreshes after Chat requests. Reloaded history shows resolved
interaction states rather than live-looking stale controls. Submitted messages,
controls and action results keep stable IDs through retries/navigation.

Reminder creation/editing now requires an exact date or date-and-time; timezone
comes from the browser. Legacy flexible reminders remain visible with an unresolved
label. Editing one starts a strict date/time form while keeping its original wording;
restoration requires first resolving its schedule. No notification delivery is added.

Browser checks: create and follow up on a task, change its deadline/section, complete
and reopen, archive and restore, create/dismiss/edit a reminder, cancel/confirm a
delete, reload a pending question, and test a five-action preview. Also edit the
same resource manually before confirming a preview and verify stale-state rejection.

Chat replies support lightweight bold emphasis as escaped React content. Routine
date/section reasoning stays out of default action feedback; consequential
assumptions remain visible. Original provenance stays in backend action records.
