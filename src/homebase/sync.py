"""Fetch new data from each source into SQLite and record the result.

Sync never touches the vault, so it can run from launchd without Full Disk Access.
The note is written by `homebase render` (see note.py), which shows the last run's
error as a warning, so failures are visible in Obsidian.

Each run writes one JSON line to the log and one row to the runs table, success or not.
A failing source never stops the others.
"""

import json
import time
from dataclasses import asdict, dataclass

from homebase import http
from homebase.config import Settings
from homebase.db import Store, now_iso
from homebase.sources.whoop import WhoopClient, default_start
from homebase.tokens import TokenStore


@dataclass
class RunResult:
    source: str
    started_at: str
    duration_ms: int
    records: int
    error: str | None


def sync_whoop(settings: Settings, store: Store, tokens: TokenStore) -> RunResult:
    started_at, t0 = now_iso(), time.monotonic()
    records, error = 0, None
    try:
        with http.new_client() as client:
            whoop = WhoopClient(client, settings.whoop_client_id, settings.whoop_client_secret, tokens)
            whoop.authenticate()
            start = default_start(store.get_cursor("whoop", "sleep"))
            sleeps = whoop.sleeps(start)
            records += store.upsert("whoop", "sleep", sleeps)
            sleep_days = {rid: day for rid, day, _ in sleeps}
            records += store.upsert("whoop", "recovery", whoop.recoveries(start, sleep_days))
            if sleeps:
                store.set_cursor("whoop", "sleep", max(r["end"] for _, _, r in sleeps).replace("Z", "+00:00"))
    except Exception as e:  # noqa: BLE001 - any failure is recorded, never raised
        error = f"{type(e).__name__}: {e}"

    duration_ms = int((time.monotonic() - t0) * 1000)
    store.log_run("whoop", started_at, duration_ms, records, error)
    return RunResult("whoop", started_at, duration_ms, records, error)


SOURCES = {"whoop": sync_whoop}


def run(settings: Settings, sources: list[str]) -> list[RunResult]:
    store, tokens = Store(settings.db_path), TokenStore()
    settings.log_path.parent.mkdir(parents=True, exist_ok=True)
    results = []
    for name in sources:
        result = SOURCES[name](settings, store, tokens)
        line = json.dumps(asdict(result))
        print(line)
        with settings.log_path.open("a") as f:
            f.write(line + "\n")
        results.append(result)
    return results
