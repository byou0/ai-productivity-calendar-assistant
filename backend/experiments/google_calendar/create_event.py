"""Create a sample event using https://developers.google.com/workspace/calendar/api/guides/create-events."""

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from quickstart import DEFAULT_CREDENTIALS, EXPERIMENT_DIR, get_credentials


SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def main():
    parser = argparse.ArgumentParser(description="Create a 30-minute sample calendar event.")
    parser.add_argument("--calendar-id", default="primary")
    parser.add_argument("--credentials", type=Path, default=DEFAULT_CREDENTIALS)
    # Separate token so the read-only script keeps its original permissions.
    parser.add_argument("--token", type=Path, default=EXPERIMENT_DIR / "token.events.json")
    args = parser.parse_args()

    try:
        creds = get_credentials(args.credentials, args.token, SCOPES)
        service = build("calendar", "v3", credentials=creds)
        start = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(microsecond=0)
        end = start + timedelta(minutes=30)
        event = {
            "summary": "Sample event for the Google Calendar",
            "description": "This is a an event!",
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()},
            "reminders": {"useDefault": False},
        }
        created = service.events().insert(calendarId=args.calendar_id, body=event).execute()
        print(f"Created: {created.get('summary', event['summary'])}")
        print(f"Start (UTC): {start.isoformat()}")
        print(f"End (UTC): {end.isoformat()}")
        print(f"Event ID: {created['id']}")
        print(f"Open in Google Calendar: {created.get('htmlLink', '(link unavailable)')}")
        return 0
    except HttpError as error:
        print(f"Event creation failed (HTTP {error.resp.status}). Check that the Calendar "
              "API is enabled and you have permission to edit this calendar.", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Could not read OAuth files or complete authorization. Check your credentials "
              "and token files. Remove token.events.json to authorize again.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
