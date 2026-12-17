"""Run a sync for each source, record the result, and re-render the vault note.

Each run writes one JSON line to the log and one row to the runs table, success or not.
A failing source never stops the others, and a failed fetch still re-renders the note
with the last good data plus a warning, so failures are visible in Obsidian.
"""

import json
import time
from dataclasses import asdict, dataclass

from homebase import http
from homebase.config import Settings
from homebase.db import Store, now_iso
from homebase.render import MissingMarkers, whoop_section, write_section
from homebase.sources.whoop import WhoopClient, default_start, local_day
from homebase.tokens import TokenStore


@dataclass
class RunResult:
    source: str
    started_at: str
    duration_ms: int
    records: int
    error: str | None
    render_error: str | None = None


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
    result = RunResult("whoop", started_at, duration_ms, records, error)
    result.render_error = render_whoop(settings, store, error)
    return result


def render_whoop(settings: Settings, store: Store, error: str | None) -> str | None:
    if not settings.home_note:
        return "HOMEBASE_VAULT not set"
    sleep = store.latest("whoop", "sleep", {"nap": 0})
    recovery = store.latest("whoop", "recovery", {"sleep_id": sleep["id"]}) if sleep else None
    day = local_day(sleep["end"], sleep.get("timezone_offset")) if sleep else None
    try:
        write_section(settings.home_note, "whoop", whoop_section(sleep, recovery, day, error=error))
    except (OSError, MissingMarkers) as e:
        # PermissionError here usually means macOS privacy protection: the running
        # interpreter needs Full Disk Access to write into ~/Documents.
        return f"{type(e).__name__}: {e}"
    return None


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
