import os
import time
import tomllib
from datetime import date, datetime, timedelta

import httpx
import pytest
import respx

from homebase import dashboard, sync
from homebase.config import Settings
from homebase.db import Store
from homebase.note import schedule_section
from homebase.profile import parse_profile
from homebase.sources.google import (
    API,
    TOKEN_URL,
    CalendarNotFound,
    GoogleCalendarClient,
    normalize,
)
from homebase.sources.whoop import AuthError

DAY = date(2026, 12, 18)
EVENTS = f"{API}/calendars/primary/events"


@pytest.fixture(autouse=True)
def pacific_time(monkeypatch):
    """Run in one fixed time zone so local times are the same on every machine."""
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    yield
    monkeypatch.delenv("TZ")
    time.tzset()


class MemoryTokens:
    def __init__(self, token="r1"):
        self.saved = {"google": token} if token else {}

    def get(self, provider):
        return self.saved.get(provider)

    def set(self, provider, token):
        self.saved[provider] = token


def timed(id_, start, end, title="Meeting", **extra):
    return {"id": id_, "summary": title, "start": {"dateTime": start}, "end": {"dateTime": end}, **extra}


def all_day(id_, start, end, title="Trip"):
    return {"id": id_, "summary": title, "start": {"date": start}, "end": {"date": end}}


def api(client=None):
    return GoogleCalendarClient(client or httpx.Client(), "id", "secret", MemoryTokens())


# ---- the API client ----

def test_times_become_local_and_odd_events_are_dropped():
    utc = normalize(timed("a", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z"), "primary")
    assert utc[1] == "2026-12-18" and utc[2]["start"].startswith("2026-12-18T09:00:00-08:00")
    late = normalize(timed("b", "2026-12-19T06:00:00Z", "2026-12-19T07:00:00Z"), "primary")
    assert late[1] == "2026-12-18"  # 10pm Pacific is still the 18th here
    assert normalize(timed("c", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z",
                           status="cancelled"), "primary") is None
    declined = timed("d", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z",
                     attendees=[{"self": True, "responseStatus": "declined"}])
    assert normalize(declined, "primary") is None
    messy = normalize(timed("e", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z",
                            title="Line one\nline two"), "primary")
    assert messy[2]["title"] == "Line one line two"
    trip = normalize(all_day("f", "2026-12-18", "2026-12-21"), "primary")
    assert trip[2]["all_day"] and trip[2]["end"] == "2026-12-21"


@respx.mock
def test_pages_are_followed():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "a"}))
    route = respx.get(EVENTS).mock(side_effect=[
        httpx.Response(200, json={"items": [timed("1", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z")],
                                  "nextPageToken": "p2"}),
        httpx.Response(200, json={"items": [all_day("2", "2026-12-19", "2026-12-20")]}),
    ])
    client = api()
    client.authenticate()
    rows = client.events("primary", DAY, DAY + timedelta(days=7))
    assert [r[0] for r in rows] == ["primary:1", "primary:2"]
    first, second = (dict(c.request.url.params) for c in route.calls)
    assert first["singleEvents"] == "true" and "pageToken" not in first and second["pageToken"] == "p2"
    assert first["timeMin"] == "2026-12-18T00:00:00-08:00"  # local midnight, not UTC
    assert route.calls[0].request.headers["Authorization"] == "Bearer a"


@respx.mock
def test_expired_login_explains_testing_mode():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(AuthError, match="Testing mode"):
        api().authenticate()


def test_missing_login_says_how_to_connect():
    client = GoogleCalendarClient(httpx.Client(), "id", "secret", MemoryTokens(token=None))
    with pytest.raises(AuthError, match="homebase auth google"):
        client.authenticate()


@respx.mock
def test_unknown_calendar_is_a_clear_error():
    respx.get(f"{API}/calendars/work%40example.com/events").mock(return_value=httpx.Response(404))
    client = api()
    client._access_token = "a"
    with pytest.raises(CalendarNotFound, match="work@example.com"):
        client.events("work@example.com", DAY, DAY)


# ---- syncing ----

@pytest.fixture
def setup(tmp_path, monkeypatch):
    settings = Settings(vault=None, data_dir=tmp_path, whoop_client_id="", whoop_client_secret="",
                        google_client_id="gid", google_client_secret="gs")
    monkeypatch.setattr(sync, "load_profile", lambda: parse_profile({}))
    monkeypatch.setattr("homebase.http.time.sleep", lambda s: None)  # retries without waiting
    monkeypatch.setattr(sync.google_api, "window",
                        lambda today: (DAY - timedelta(days=1), DAY + timedelta(days=7)))
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "a"}))
    return settings, Store(settings.db_path)


@respx.mock
def test_sync_replaces_the_window(setup):
    settings, store = setup
    keep = timed("keep", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z", "Standup")
    gone = timed("gone", "2026-12-19T17:00:00Z", "2026-12-19T18:00:00Z", "Cancelled later")
    respx.get(EVENTS).mock(return_value=httpx.Response(200, json={"items": [keep, gone]}))
    assert sync.sync_google(settings, store, MemoryTokens()).records == 2

    respx.get(EVENTS).mock(return_value=httpx.Response(200, json={"items": [keep]}))
    sync.sync_google(settings, store, MemoryTokens())
    titles = [e["title"] for _, e in store.records_between("google", "event", "2026-12-01", "2026-12-31")]
    assert titles == ["Standup"]  # the deleted event is gone, the kept one isn't doubled

    respx.get(EVENTS).mock(return_value=httpx.Response(500))
    failed = sync.sync_google(settings, store, MemoryTokens())
    assert failed.error and len(store.records_between("google", "event", "2026-12-01", "2026-12-31")) == 1


def test_only_set_up_sources_sync():
    settings = Settings(vault=None, data_dir=None, whoop_client_id="w", whoop_client_secret="")
    assert sync.configured(settings) == ["whoop"]


# ---- showing events ----

def store_with(tmp_path, *events):
    store = Store(tmp_path / "db.sqlite")
    store.upsert("google", "event", [r for e in events if (r := normalize(e, "primary"))])
    store.log_run("google", "2026-12-18T08:00:00+00:00", 10, len(events), None)
    return store


def test_day_view_handles_all_day_and_overnight(tmp_path):
    store = store_with(
        tmp_path,
        timed("1", "2026-12-18T23:00:00Z", "2026-12-19T00:00:00Z", "Gym"),            # 3pm
        timed("2", "2026-12-18T17:00:00Z", "2026-12-18T17:30:00Z", "Standup"),        # 9am
        timed("3", "2026-12-19T06:00:00Z", "2026-12-19T10:00:00Z", "Red-eye"),        # 10pm to 2am
        all_day("4", "2026-12-17", "2026-12-20", "Conference"),
        all_day("5", "2026-12-19", "2026-12-20", "Tomorrow only"),
    )
    today = dashboard.events_for(store, DAY)
    assert [(e["time"], e["title"]) for e in today] == [
        ("All day", "Conference"), ("9:00 AM–9:30 AM", "Standup"),
        ("3:00 PM–4:00 PM", "Gym"), ("From 10:00 PM", "Red-eye")]
    tomorrow = [(e["time"], e["title"]) for e in dashboard.events_for(store, DAY + timedelta(days=1))]
    assert ("Until 2:00 AM", "Red-eye") in tomorrow and ("All day", "Tomorrow only") in tomorrow
    assert dashboard.events_for(store, DAY + timedelta(days=2)) == []  # conference ended the 19th


def test_note_keeps_the_plugin_view_until_connected(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    assert "```gEvent" in schedule_section(store, DAY)
    store = store_with(tmp_path, timed("1", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z",
                                       "Standup", location="Zoom"))
    assert schedule_section(store, DAY) == "- **9:00 AM–10:00 AM** Standup · Zoom"
    assert schedule_section(store, DAY + timedelta(days=1)) == "Nothing on the calendar today."


def test_briefing_gets_event_titles_only_when_allowed(tmp_path):
    from homebase.briefing import context
    store = store_with(tmp_path, timed("1", "2026-12-18T17:00:00Z", "2026-12-18T18:00:00Z", "Dentist"))
    off = parse_profile(tomllib.loads('[briefing]\nabout = ""'))
    on = parse_profile(tomllib.loads('[briefing]\ninclude_calendar = true'))
    assert "Dentist" not in context(off, store, DAY)
    assert "Calendar today: 9:00 AM–10:00 AM Dentist" in context(on, store, DAY)


def test_tz_fixture_is_active():
    assert os.environ["TZ"] == "America/Los_Angeles"
    assert datetime(2026, 12, 18, 12).astimezone().utcoffset() == timedelta(hours=-8)
