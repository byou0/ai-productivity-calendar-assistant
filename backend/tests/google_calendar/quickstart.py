"""Read upcoming events using Google's Calendar Python quickstart OAuth flow.

Source: https://developers.google.com/workspace/calendar/api/quickstart/python
"""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
TEST_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TEST_DIR.parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DEFAULT_CREDENTIALS = next(
    (directory / "credentials.json" for directory in (TEST_DIR, BACKEND_DIR, PROJECT_ROOT)
     if (directory / "credentials.json").is_file()),
    TEST_DIR / "credentials.json",
)


def main():
    parser = argparse.ArgumentParser(description="Read the next 10 calendar events.")
    parser.add_argument("--calendar-id", default="primary", help="Calendar ID (default: primary)")
    parser.add_argument("--credentials", type=Path, default=DEFAULT_CREDENTIALS)
    parser.add_argument("--token", type=Path, default=TEST_DIR / "token.json")
    args = parser.parse_args()

    try:
        creds = None
        if args.token.exists():
            creds = Credentials.from_authorized_user_file(str(args.token), SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except RefreshError:
                    # Expired or revoked authorization requires signing in again.
                    creds = None

            if not creds or not creds.valid:
                if not args.credentials.is_file():
                    print(
                        f"OAuth credentials not found: {args.credentials}\n"
                        "Download a Desktop app OAuth client from Google Cloud, "
                        "or pass --credentials PATH.",
                        file=sys.stderr,
                    )
                    return 1
                flow = InstalledAppFlow.from_client_secrets_file(str(args.credentials), SCOPES)
                creds = flow.run_local_server(host="localhost", port=0)

            args.token.write_text(creds.to_json(), encoding="utf-8")

        service = build("calendar", "v3", credentials=creds)
        result = service.events().list(
            calendarId=args.calendar_id,
            timeMin=datetime.now(timezone.utc).isoformat(),
            maxResults=10,
            singleEvents=True,
            orderBy="startTime",
        ).execute()
        events = result.get("items", [])
        if not events:
            print("No upcoming events found.")
        for event in events:
            start = event["start"].get("dateTime", event["start"].get("date"))
            print(f"{start}  {event.get('summary', '(Untitled event)')}")
        return 0
    except HttpError as error:
        print(f"Calendar request failed (HTTP {error.resp.status}). Check that the "
              "Calendar API is enabled and your account can access this calendar.", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Could not read OAuth files or complete authorization. Check the file paths "
              "and JSON format. If token.json is invalid, remove it and sign in again.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
