"""Fetch new data from each source into SQLite and record the result.

Sync never touches the vault, so it can run from launchd without Full Disk Access.
The note is written by `homebase render` (see note.py), which shows the last run's
error as a warning, so failures are visible in Obsidian.

Each run writes one JSON line to the log and one row to the runs table, success or not.
A failing source never stops the others.
"""

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from homebase import http
from homebase.autocheck import apply_strava
from homebase.config import Settings
from homebase.db import Store, now_iso
from homebase.profile import load_profile
from homebase.sources import google as google_api
from homebase.sources import strava as strava_api
from homebase.sources.whoop import WhoopClient, default_start
from homebase.tokens import TokenStore


@dataclass
class RunResult:
    source: str
    started_at: str
    duration_ms: int
    records: int
    error: str | None


def timed(source: str, store: Store, fetch: Callable[[], int]) -> RunResult:
    """Run one source's fetch, catching any failure, and record the run."""
    started_at, t0 = now_iso(), time.monotonic()
    records, error = 0, None
    try:
        records = fetch()
    except Exception as e:  # noqa: BLE001 - any failure is recorded, never raised
        error = f"{type(e).__name__}: {e}"
    duration_ms = int((time.monotonic() - t0) * 1000)
    store.log_run(source, started_at, duration_ms, records, error)
    return RunResult(source, started_at, duration_ms, records, error)


def sync_whoop(settings: Settings, store: Store, tokens: TokenStore) -> RunResult:
    def fetch() -> int:
        with http.new_client() as client:
            whoop = WhoopClient(client, settings.whoop_client_id, settings.whoop_client_secret, tokens)
            whoop.authenticate()
            start = default_start(store.get_cursor("whoop", "sleep"))
            sleeps = whoop.sleeps(start)
            n = store.upsert("whoop", "sleep", sleeps)
            sleep_days = {rid: day for rid, day, _ in sleeps}
            n += store.upsert("whoop", "recovery", whoop.recoveries(start, sleep_days))
            if sleeps:
                store.set_cursor("whoop", "sleep", max(r["end"] for _, _, r in sleeps).replace("Z", "+00:00"))
            return n

    return timed("whoop", store, fetch)


def sync_strava(settings: Settings, store: Store, tokens: TokenStore) -> RunResult:
    def fetch() -> int:
        with http.new_client() as client:
            api = strava_api.StravaClient(client, settings.strava_client_id,
                                          settings.strava_client_secret, tokens)
            api.authenticate()
            after = strava_api.default_after(store.get_cursor("strava", "activity"), datetime.now(UTC))
            rows = api.activities(after)
            seen = store.existing_ids("strava", "activity", [rid for rid, _, _ in rows])
            n = store.upsert("strava", "activity", rows)
            apply_strava(load_profile(), store, [r for r in rows if r[0] not in seen])
            if rows:
                latest = max(a["start_date"] for _, _, a in rows).replace("Z", "+00:00")
                store.set_cursor("strava", "activity", latest)
            return n

    return timed("strava", store, fetch)


def sync_google(settings: Settings, store: Store, tokens: TokenStore) -> RunResult:
    def fetch() -> int:
        calendars = load_profile().calendars
        with http.new_client() as client:
            api = google_api.GoogleCalendarClient(client, settings.google_client_id,
                                                  settings.google_client_secret, tokens)
            api.authenticate()
            start, end = google_api.window(datetime.now().astimezone().date())
            rows = [r for cal in calendars for r in api.events(cal, start, end)]
            # Only replaced after every calendar loaded, so a failure keeps the last good copy
            return store.replace_window("google", "event", start.isoformat(), end.isoformat(), rows)

    return timed("google", store, fetch)


SOURCES = {"whoop": sync_whoop, "strava": sync_strava, "google": sync_google}


def configured(settings: Settings) -> list[str]:
    """Sources with a client ID set. The rest are skipped, so an unused one never warns."""
    ids = {"whoop": settings.whoop_client_id, "strava": settings.strava_client_id,
           "google": settings.google_client_id}
    return [name for name in SOURCES if ids[name]]


def run(settings: Settings, sources: list[str]) -> list[RunResult]:
    store, tokens = Store(settings.db_path), TokenStore()
    settings.log_path.parent.mkdir(parents=True, exist_ok=True)
    results = [SOURCES[name](settings, store, tokens) for name in sources]
    # The AI briefing runs after the data it summarizes (skipped unless due and enabled)
    from homebase import briefing
    from homebase.profile import ConfigError

    try:
        brief = briefing.ensure(settings, load_profile(), store)
    except ConfigError:
        brief = None
    if brief:
        results.append(brief)
    for result in results:
        line = json.dumps(asdict(result))
        print(line)
        with settings.log_path.open("a") as f:
            f.write(line + "\n")
    return results
