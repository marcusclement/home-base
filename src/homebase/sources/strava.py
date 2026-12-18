"""Strava API: token refresh plus paginated activity fetches.

Docs: https://developers.strava.com/docs/reference/
Rate limits are 100 requests per 15 minutes and 1,000 per day; the shared HTTP
helper backs off on 429.
"""

from datetime import datetime, timedelta

import httpx

from homebase import http
from homebase.sources.whoop import AuthError
from homebase.tokens import TokenStore

API = "https://www.strava.com/api/v3"
TOKEN_URL = "https://www.strava.com/oauth/token"
PAGE_SIZE = 100


class StravaClient:
    def __init__(self, client: httpx.Client, client_id: str, client_secret: str, tokens: TokenStore):
        self.client = client
        self.client_id = client_id
        self.client_secret = client_secret
        self.tokens = tokens
        self._access_token: str | None = None

    def authenticate(self) -> None:
        refresh_token = self.tokens.get("strava")
        if not refresh_token:
            raise AuthError("No Strava refresh token stored. Run: homebase auth set-token strava")
        if not self.client_id:
            raise AuthError("STRAVA_CLIENT_ID is not set")
        response = http.request(
            self.client,
            "POST",
            TOKEN_URL,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )
        if response.status_code in (400, 401):
            raise AuthError(f"Strava rejected the refresh token ({response.status_code}). Re-authorize.")
        response.raise_for_status()
        body = response.json()
        # Strava may return a new refresh token; save it before anything else can fail.
        if body.get("refresh_token") and body["refresh_token"] != refresh_token:
            self.tokens.set("strava", body["refresh_token"])
        self._access_token = body["access_token"]

    def activities(self, after: datetime) -> list[tuple[str, str, dict]]:
        """Rows of (id, local day, activity) for activities that started after `after`."""
        rows = []
        page = 1
        while True:
            response = http.request(
                self.client,
                "GET",
                f"{API}/athlete/activities",
                params={"after": int(after.timestamp()), "per_page": PAGE_SIZE, "page": page},
                headers={"Authorization": f"Bearer {self._access_token}"},
            )
            response.raise_for_status()
            batch = response.json()
            rows += [(str(a["id"]), a["start_date_local"][:10], a) for a in batch]
            if len(batch) < PAGE_SIZE:
                return rows
            page += 1


def default_after(cursor: str | None, now: datetime) -> datetime:
    """Re-fetch 2 days before the cursor (activities get edited after upload); 30 days on first run."""
    if cursor:
        return datetime.fromisoformat(cursor) - timedelta(days=2)
    return now - timedelta(days=30)
