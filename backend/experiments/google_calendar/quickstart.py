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
EXPERIMENT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = EXPERIMENT_DIR.parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DEFAULT_CREDENTIALS = next(
    (directory / "credentials.json" for directory in (EXPERIMENT_DIR, BACKEND_DIR, PROJECT_ROOT)
     if (directory / "credentials.json").is_file()),
    EXPERIMENT_DIR / "credentials.json",
)


def get_credentials(credentials_path, token_path, scopes):
    """Load, refresh, or request authorization for the requested scopes."""
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), scopes)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                # Expired or revoked authorization requires signing in again.
                creds = None

        if not creds or not creds.valid:
            if not credentials_path.is_file():
                print(
                    f"OAuth credentials not found: {credentials_path}\n"
                    "Download a Desktop app OAuth client from Google Cloud, "
                    "or pass --credentials PATH.",
                    file=sys.stderr,
                )
                raise FileNotFoundError(credentials_path)
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
            creds = flow.run_local_server(host="localhost", port=0)

        token_path.write_text(creds.to_json(), encoding="utf-8")

    return creds


def main():
    parser = argparse.ArgumentParser(description="Read the next 10 calendar events.")
    parser.add_argument("--calendar-id", default="primary", help="Calendar ID (default: primary)")
    parser.add_argument("--credentials", type=Path, default=DEFAULT_CREDENTIALS)
    parser.add_argument("--token", type=Path, default=EXPERIMENT_DIR / "token.json")
    args = parser.parse_args()

    try:
        creds = get_credentials(args.credentials, args.token, SCOPES)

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
