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
- AI Chat and Settings are visibly unavailable. Routines and notification delivery
  are not implemented. Reminder instructions can be saved but do not send notifications.

## Structure

`src/api/` handles HTTP requests; `src/components/` contains reusable interface
parts; `src/utils/` contains date and scheduling helpers. `App.jsx` coordinates data
and navigation. API failure states preserve form input and allow retrying initial load.

## Checks

```powershell
npm --prefix frontend test
npm --prefix frontend run build
```

Date tests use Node's built-in test runner, including timezone and daylight-saving
cases. Browser visual/interaction checks are still required for the first UI pass.
