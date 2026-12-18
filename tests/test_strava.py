import tomllib
from datetime import UTC, date, datetime

import httpx
import pytest
import respx

from homebase.autocheck import apply_strava
from homebase.db import Store
from homebase.note import activities_section
from homebase.profile import parse_profile
from homebase.sources.strava import API, TOKEN_URL, StravaClient
from homebase.sources.whoop import AuthError

PROFILE = parse_profile(tomllib.loads("""
activities_hide = ["Walk"]
[habits]
lift     = { type = "check", strava_types = ["WeightTraining"] }
mobility = { type = "check", optional = true, strava_types = ["Yoga"], strava_keywords = ["mobility"] }
"""))


class MemoryTokens:
    def __init__(self, token="old"):
        self.saved = {"strava": token}

    def get(self, provider):
        return self.saved.get(provider)

    def set(self, provider, token):
        self.saved[provider] = token


def activity(id_, sport, day, name="Workout", distance=0.0, moving=3600):
    return {"id": id_, "sport_type": sport, "name": name, "distance": distance, "moving_time": moving,
            "start_date": f"{day}T18:00:00Z", "start_date_local": f"{day}T10:00:00Z"}


@respx.mock
def test_rotated_token_saved_and_pages_followed():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "a", "refresh_token": "new"}))
    page1 = [activity(i, "Run", "2026-12-10") for i in range(100)]
    page2 = [activity(100, "Run", "2026-12-11")]
    route = respx.get(f"{API}/athlete/activities").mock(
        side_effect=[httpx.Response(200, json=page1), httpx.Response(200, json=page2)]
    )
    tokens = MemoryTokens()
    client = StravaClient(httpx.Client(), "id", "secret", tokens)
    client.authenticate()
    assert tokens.saved["strava"] == "new"
    rows = client.activities(datetime(2026, 12, 1, tzinfo=UTC))
    assert len(rows) == 101 and route.call_count == 2
    assert rows[-1][:2] == ("100", "2026-12-11")


@respx.mock
def test_rejected_token_is_auth_error():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(400, json={"message": "Bad Request"}))
    with pytest.raises(AuthError, match="Re-authorize"):
        StravaClient(httpx.Client(), "id", "secret", MemoryTokens()).authenticate()


@respx.mock
def test_rate_limit_is_retried(monkeypatch):
    monkeypatch.setattr("homebase.http.time.sleep", lambda s: None)
    respx.post(TOKEN_URL).mock(side_effect=[
        httpx.Response(429, headers={"Retry-After": "1"}),
        httpx.Response(200, json={"access_token": "a", "refresh_token": "old"}),
    ])
    StravaClient(httpx.Client(), "id", "secret", MemoryTokens()).authenticate()


def test_new_activities_check_habits_once(tmp_path):
    store = Store(tmp_path / "t.db")
    rows = [("1", "2026-12-14", activity(1, "WeightTraining", "2026-12-14")),
            ("2", "2026-12-14", activity(2, "Workout", "2026-12-14", name="Evening Mobility")),
            ("3", "2026-12-15", activity(3, "Walk", "2026-12-15"))]
    assert apply_strava(PROFILE, store, rows) == 2
    day = store.habits_for_day("2026-12-14")
    assert day["lift"]["value"] == 1 and day["mobility"]["value"] == 1
    assert store.habits_for_day("2026-12-15") == {}


def test_activities_section_hides_walks_and_shows_pace(tmp_path):
    store = Store(tmp_path / "t.db")
    store.upsert("strava", "activity", [
        ("1", "2026-12-16", activity(1, "Run", "2026-12-16", "Tempo", distance=5000, moving=1200)),
        ("2", "2026-12-16", activity(2, "Walk", "2026-12-16", "Stroll", distance=2000)),
        ("3", "2026-12-01", activity(3, "Run", "2026-12-01", "Too old", distance=5000)),
    ])
    text = activities_section(PROFILE, store, date(2026, 12, 17))
    assert "🏃 Tempo | 20m | 3.11 mi | 6:26 /mi" in text
    assert "Stroll" not in text and "Too old" not in text
    assert activities_section(PROFILE, Store(tmp_path / "empty.db"), date(2026, 12, 17)) == ""
