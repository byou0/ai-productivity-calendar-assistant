"""Create the same sample event as create_event.py using the gcsa wrapper."""

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

from gcsa.event import Event
from gcsa.google_calendar import GoogleCalendar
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
        calendar = GoogleCalendar(default_calendar=args.calendar_id, credentials=creds)
        start = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(microsecond=0)
        end = start + timedelta(minutes=30)
        event = Event(
            summary="Sample event for the Google Calendar",
            description="This is a an event!",
            start=start,
            end=end,
            default_reminders=False,
        )
        created = calendar.add_event(event)
        print(f"Created: {created.summary or event.summary}")
        print(f"Start (UTC): {start.isoformat()}")
        print(f"End (UTC): {end.isoformat()}")
        print(f"Event ID: {created.id}")
        print(f"Open in Google Calendar: {created.other.get('htmlLink', '(link unavailable)')}")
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
