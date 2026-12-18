"""Google Calendar API: token refresh plus a read-only event list.

Docs: https://developers.google.com/workspace/calendar/api/v3/reference/events/list
Only the calendar.readonly scope is requested, so this can never change your calendar.
"""

from datetime import date, datetime, timedelta
from urllib.parse import quote

import httpx

from homebase import http
from homebase.sources.whoop import AuthError
from homebase.tokens import TokenStore

API = "https://www.googleapis.com/calendar/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
PAST_DAYS, FUTURE_DAYS = 1, 7  # sync window: yesterday through a week ahead

EXPIRED = ("Google rejected the saved login. Run: homebase auth google. If this happens every "
           "7 days, your Google Cloud app is in Testing mode: set it to In production.")


class CalendarNotFound(Exception):
    pass


def window(today: date) -> tuple[date, date]:
    return today - timedelta(days=PAST_DAYS), today + timedelta(days=FUTURE_DAYS)


def to_local(value: str) -> datetime:
    """An RFC 3339 time from Google, in this computer's time zone."""
    return datetime.fromisoformat(value).astimezone()


def normalize(event: dict, calendar: str) -> tuple[str, str, dict] | None:
    """(id, local start day, event) for one API event, or None if it should be left out."""
    if event.get("status") == "cancelled":
        return None
    me = next((a for a in event.get("attendees", []) if a.get("self")), None)
    if me and me.get("responseStatus") == "declined":
        return None
    start, end = event.get("start", {}), event.get("end", {})
    if "date" in start:  # all-day: dates only, and the end date is exclusive
        all_day, first = True, start["date"]
        start_value, end_value = start["date"], end.get("date", start["date"])
    elif "dateTime" in start:
        all_day = False
        start_value = to_local(start["dateTime"]).isoformat()
        end_value = to_local(end.get("dateTime", start["dateTime"])).isoformat()
        first = start_value[:10]
    else:
        return None
    return (f"{calendar}:{event['id']}", first, {
        # One line each: a newline in a title would break the note's list
        "calendar": calendar, "title": " ".join(event.get("summary", "").split()) or "(no title)",
        "start": start_value, "end": end_value, "all_day": all_day,
        "location": " ".join(event.get("location", "").split()),
    })


class GoogleCalendarClient:
    def __init__(self, client: httpx.Client, client_id: str, client_secret: str, tokens: TokenStore):
        self.client = client
        self.client_id = client_id
        self.client_secret = client_secret
        self.tokens = tokens
        self._access_token: str | None = None

    def authenticate(self) -> None:
        refresh_token = self.tokens.get("google")
        if not refresh_token:
            raise AuthError("No Google login stored. Run: homebase auth google")
        if not self.client_id:
            raise AuthError("GOOGLE_CLIENT_ID is not set")
        response = http.request(self.client, "POST", TOKEN_URL, data={
            "client_id": self.client_id, "client_secret": self.client_secret,
            "grant_type": "refresh_token", "refresh_token": refresh_token,
        })
        if response.status_code in (400, 401):
            raise AuthError(EXPIRED)
        response.raise_for_status()
        body = response.json()
        if body.get("refresh_token") and body["refresh_token"] != refresh_token:
            self.tokens.set("google", body["refresh_token"])
        self._access_token = body["access_token"]

    def events(self, calendar: str, start: date, end: date) -> list[tuple[str, str, dict]]:
        """Events overlapping [start, end], both whole local days, repeating events expanded."""
        tz = datetime.now().astimezone().tzinfo
        params = {
            "timeMin": datetime.combine(start, datetime.min.time(), tz).isoformat(),
            "timeMax": datetime.combine(end + timedelta(days=1), datetime.min.time(), tz).isoformat(),
            "singleEvents": "true", "orderBy": "startTime", "maxResults": "250",
        }
        rows = []
        while True:
            response = http.request(
                self.client, "GET", f"{API}/calendars/{quote(calendar, safe='')}/events",
                params=params, headers={"Authorization": f"Bearer {self._access_token}"},
            )
            if response.status_code == 404:
                raise CalendarNotFound(f"Google Calendar has no calendar '{calendar}'. "
                                       "Check calendars in your config.")
            if response.status_code == 401:
                raise AuthError(EXPIRED)
            response.raise_for_status()
            body = response.json()
            rows += [r for e in body.get("items", []) if (r := normalize(e, calendar))]
            if not body.get("nextPageToken"):
                return rows
            params["pageToken"] = body["nextPageToken"]
