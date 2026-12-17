"""WHOOP v2 API: token refresh plus paginated sleep and recovery fetches.

Docs: https://developer.whoop.com/api
"""

from datetime import UTC, datetime, timedelta

import httpx

from homebase import http
from homebase.tokens import TokenStore

API = "https://api.prod.whoop.com/developer/v2"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
PAGE_LIMIT = 25  # WHOOP's maximum


class AuthError(Exception):
    """The refresh token was rejected. The user has to re-authorize."""


def local_day(timestamp: str, offset: str | None) -> str:
    """Convert a UTC timestamp to the local calendar day using WHOOP's timezone_offset (e.g. -08:00)."""
    dt = datetime.fromisoformat(timestamp)
    if offset:
        sign = -1 if offset.startswith("-") else 1
        hours, minutes = offset.lstrip("+-").split(":")
        dt = dt + sign * timedelta(hours=int(hours), minutes=int(minutes))
    return dt.date().isoformat()


class WhoopClient:
    def __init__(self, client: httpx.Client, client_id: str, client_secret: str, tokens: TokenStore):
        self.client = client
        self.client_id = client_id
        self.client_secret = client_secret
        self.tokens = tokens
        self._access_token: str | None = None

    def authenticate(self) -> None:
        refresh_token = self.tokens.get("whoop")
        if not refresh_token:
            raise AuthError("No WHOOP refresh token stored. Run: homebase auth set-token whoop")
        response = http.request(
            self.client,
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": "offline",
            },
        )
        if response.status_code in (400, 401):
            raise AuthError(f"WHOOP rejected the refresh token ({response.status_code}). Re-authorize.")
        response.raise_for_status()
        body = response.json()
        # WHOOP rotates refresh tokens: the old one is now dead. Save the new one before
        # doing anything else, so a crash later in the run cannot lose it.
        if body.get("refresh_token"):
            self.tokens.set("whoop", body["refresh_token"])
        self._access_token = body["access_token"]

    def _paginate(self, path: str, start: datetime) -> list[dict]:
        records: list[dict] = []
        params: dict = {"limit": PAGE_LIMIT, "start": start.isoformat().replace("+00:00", "Z")}
        while True:
            response = http.request(
                self.client,
                "GET",
                f"{API}{path}",
                params=params,
                headers={"Authorization": f"Bearer {self._access_token}"},
            )
            response.raise_for_status()
            body = response.json()
            records.extend(body.get("records", []))
            next_token = body.get("next_token")
            if not next_token:
                return records
            params["nextToken"] = next_token

    def sleeps(self, start: datetime) -> list[tuple[str, str, dict]]:
        rows = []
        for r in self._paginate("/activity/sleep", start):
            rows.append((r["id"], local_day(r["end"], r.get("timezone_offset")), r))
        return rows

    def recoveries(self, start: datetime, sleep_days: dict[str, str]) -> list[tuple[str, str, dict]]:
        """Recovery has no id of its own; it is keyed by cycle_id and dated by its sleep."""
        rows = []
        for r in self._paginate("/recovery", start):
            day = sleep_days.get(r.get("sleep_id", "")) or r["created_at"][:10]
            rows.append((str(r["cycle_id"]), day, r))
        return rows


def default_start(cursor: str | None) -> datetime:
    """Re-fetch 2 days before the cursor (scores can update after the fact); 30 days on first run."""
    if cursor:
        return datetime.fromisoformat(cursor) - timedelta(days=2)
    return datetime.now(UTC) - timedelta(days=30)
