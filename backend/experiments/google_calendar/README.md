# Google Calendar read test

To create a sample event using Google Calendar Simple API (`gcsa`), run
from the repository root after installing the backend requirements:

```powershell
.\backend\.venv\Scripts\python.exe backend/experiments/google_calendar/gcsa_create.py
```

To create a sample event, run from the repository root:

```powershell
.\backend\.venv\Scripts\python.exe backend/experiments/google_calendar/create_event.py
```

This opens Google consent for event access on the first run and saves a separate,
Git-ignored `token.events.json` beside the script. The read script continues using
its read-only `token.json`. Both scripts share `get_credentials()` in `quickstart.py`
to load a saved token, refresh expired access, or request browser authorization.

The creation script inserts a 30-minute event starting one hour from execution,
titled `Sample event - Calendar API test`, into your primary calendar. UTC timestamps
include their offset; Google Calendar displays them in your calendar's timezone.
It prints the new event ID and browser link. Each run creates another event.
Use `--calendar-id ID` to target another calendar you can edit.

The read script calls `events.list()` to fetch up to 10 upcoming events, expands
recurring events, sorts by start time, and prints each start and title. The creation
script builds an event dictionary and sends it with `events.insert()`.

Based on [Google's Python quickstart](https://developers.google.com/workspace/calendar/api/quickstart/python).
The script requests read-only access and prints the next 10 events on your primary
calendar, including recurring occurrences and all-day events.

1. Enable the Google Calendar API in your Google Cloud project.
2. Configure the OAuth consent screen. If the app is External and in Testing,
   add your Google account as a test user.
3. Create an OAuth client with application type **Desktop app** and save its
   downloaded JSON as `credentials.json` in `backend/experiments/google_calendar/`.

From the repository root, run in PowerShell:

```powershell
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\backend\.venv\Scripts\python.exe backend/experiments/google_calendar/quickstart.py
```

The first run opens a browser for Google sign-in and consent. The script saves
authorization in `backend/experiments/google_calendar/token.json` and refreshes it on subsequent runs. Both
`credentials.json` and `token.json` are ignored by Git. Keep these files private.
If you change the requested scopes, remove `token.json` and authorize again.

To select a different calendar or credentials location:

```powershell
.\backend\.venv\Scripts\python.exe backend/experiments/google_calendar/quickstart.py --calendar-id 'your-calendar-id' --credentials backend/credentials.json
```

The script looks for credentials beside the script, then in `backend/`, then in
the repository root. It stores the token beside the script regardless of your working directory.
Explicit path arguments are relative to your current working directory.
Use the default token filename to keep it covered by the repository ignore rules.
