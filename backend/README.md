# Backend

```text
backend/
  main.py              Application startup and route registration
  database.py          SQLite connections and schema upgrades
  schemas.py           Request/response validation
  api/                 HTTP routes for items, captures, and reminders
  repositories/        SQL operations and transactions
  tests/               Automated tests using temporary databases
  experiments/         Standalone Google Calendar exploration
```

From the repository root:

```powershell
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

Backend imports use the `backend` package; run these commands from the repository
root rather than launching `main.py` directly inside the backend directory.

Interactive API documentation: http://127.0.0.1:8000/docs

| Method | Route | Result |
| --- | --- | --- |
| GET | `/` | Health message |
| POST | `/items` | Create a task or note |
| GET | `/items` | List items, newest first |
| GET | `/items/{id}` | Retrieve one item |
| PATCH | `/items/{id}` | Edit fields, move, complete, or reopen an item |
| DELETE | `/items/{id}` | Delete an item (204; missing IDs return 404) |
| POST | `/captures` | Save original text and create an editable inbox note |
| GET | `/captures/{id}` | Retrieve original text and its remaining linked items |
| GET | `/items/{id}/reminders` | List an item's reminder instructions |
| POST | `/items/{id}/reminders` | Add a reminder, initially pending |
| PATCH | `/reminders/{id}` | Edit, dismiss, or reset a reminder to pending |
| DELETE | `/reminders/{id}` | Delete a reminder |

`GET /items` accepts optional `section` and `type` query filters, combined with AND.
PATCH changes only supplied fields; `description: null` clears the description.
Required fields cannot be null. Send `{"completed": true}` to complete a task and
`{"completed": false}` to reopen it in its last organized task section (In Focus
or On the Horizon). The backend
stores that section when completing, including through `section: "cleared"`.
Older cleared tasks without an organized origin, including saved Inbox origins,
reopen in In Focus. An explicit active
`section` overrides the restore destination. Contradictory completion/section fields
are rejected. Editing completed tasks preserves their completion timestamp.
Empty patches leave the record unchanged. `previous_section` is server-managed.

Archive/restore an item with PATCH `{"archived": true}` / `{"archived": false}`.
The default list excludes archived items; `GET /items?archived=true` lists only
archived items. Archiving preserves the section and completion state, and a direct
GET by ID still retrieves archived records.

Items accept `due_date`, `due_at`, `due_window_start`, `due_window_end`, and
`due_text`. Use only one structured precision at a time. Windows require both
boundaries and use inclusive calendar dates. Exact timestamps require offsets and
normalize to UTC; calendar dates use `YYYY-MM-DD`. Text alone is allowed without
parsing or inventing a deadline. When changing precision with PATCH, explicitly
clear the old fields with null.

POST `/captures` with `{"text": "Maybe discuss the project scope"}`.
The response contains `capture` and `items`. The capture retains the exact text;
the linked note can be edited, converted to a task, archived, or deleted without
rewriting the source capture. Both initial records save in one transaction.

Reminders accept `remind_at`, `remind_date`, `remind_window_start`,
`remind_window_end`, and `remind_text`, with the same precision rules. At least a
schedule or nonblank original text is required. For example:

```json
{
  "remind_window_start": "2026-11-09",
  "remind_window_end": "2026-11-15",
  "remind_text": "next week"
}
```

Multiple reminders can belong to one item. Deleting the item cascades to its
reminders. Completing or archiving preserves the reminder instructions; the future
delivery worker must exclude those items. Users can set reminder status to pending
or dismissed; delivered is reserved for the future delivery worker. There is no
notification delivery, automatic reminder default, or natural-language processing
in this implementation.

SQLite data is stored in `backend/productivity.sqlite3`, excluded from Git.
Startup creates missing tables and applies the known additive schema upgrades
transactionally, preserving existing item records. Other schema changes still
require an explicit migration.

Run integration tests against temporary databases:

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -p "test_*.py" -v
```

Google Calendar experiments and their instructions are in `experiments/google_calendar/`.

