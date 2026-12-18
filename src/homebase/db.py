"""SQLite store. API records are upserted by (source, kind, id), so reruns never duplicate."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    source     TEXT NOT NULL,
    kind       TEXT NOT NULL,
    id         TEXT NOT NULL,
    day        TEXT,              -- local date the record belongs to, YYYY-MM-DD
    data       TEXT NOT NULL,     -- raw JSON from the API
    synced_at  TEXT NOT NULL,
    PRIMARY KEY (source, kind, id)
);
CREATE INDEX IF NOT EXISTS records_day ON records (source, kind, day);

CREATE TABLE IF NOT EXISTS cursors (
    source TEXT NOT NULL,
    kind   TEXT NOT NULL,
    value  TEXT NOT NULL,
    PRIMARY KEY (source, kind)
);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    records     INTEGER NOT NULL,
    ok          INTEGER NOT NULL,
    error       TEXT
);

-- One row per habit per day. value holds checks (0/1) and counts; text holds reflections.
CREATE TABLE IF NOT EXISTS habit_log (
    day        TEXT NOT NULL,
    habit      TEXT NOT NULL,
    value      INTEGER,
    text       TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (day, habit)
);

-- What the last render showed in the note, per habit. Comparing the note against this
-- tells us which values you changed in Obsidian (those win) and which you did not
-- (the database wins, so edits from the CLI or web app are not overwritten).
CREATE TABLE IF NOT EXISTS rendered (
    day   TEXT NOT NULL,
    habit TEXT NOT NULL,
    value INTEGER,
    text  TEXT,
    PRIMARY KEY (day, habit)
);

-- One AI briefing per day, written once and read by every view.
CREATE TABLE IF NOT EXISTS briefings (
    day        TEXT PRIMARY KEY,
    text       TEXT NOT NULL,
    model      TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def upsert(self, source: str, kind: str, rows: list[tuple[str, str | None, dict]]) -> int:
        """rows: (id, day, data). Returns how many rows were written."""
        synced = now_iso()
        with self.conn:
            self.conn.executemany(
                """INSERT INTO records (source, kind, id, day, data, synced_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (source, kind, id) DO UPDATE SET
                     day = excluded.day, data = excluded.data, synced_at = excluded.synced_at""",
                [(source, kind, rid, day, json.dumps(data), synced) for rid, day, data in rows],
            )
        return len(rows)

    def replace_window(self, source: str, kind: str, start: str, end: str,
                       rows: list[tuple[str, str | None, dict]]) -> int:
        """Swap every record with a day in [start, end] for rows, in one transaction.

        For sources like a calendar, where an event can be deleted or moved: what the API
        returns for the window is the whole truth, so anything not in it is gone.
        """
        synced = now_iso()
        with self.conn:
            self.conn.execute("DELETE FROM records WHERE source = ? AND kind = ? AND day BETWEEN ? AND ?",
                              (source, kind, start, end))
            self.conn.executemany(
                "INSERT OR REPLACE INTO records (source, kind, id, day, data, synced_at) VALUES (?,?,?,?,?,?)",
                [(source, kind, rid, day, json.dumps(data), synced) for rid, day, data in rows],
            )
        return len(rows)

    def latest(self, source: str, kind: str, where_json: dict | None = None,
               until: str | None = None) -> dict | None:
        """Newest record, optionally only from days on or before `until` (YYYY-MM-DD)."""
        sql = "SELECT data FROM records WHERE source = ? AND kind = ?"
        params: list = [source, kind]
        if until:
            sql += " AND day <= ?"
            params.append(until)
        for key, value in (where_json or {}).items():
            sql += f" AND json_extract(data, '$.{key}') = ?"
            params.append(value)
        row = self.conn.execute(sql + " ORDER BY day DESC, synced_at DESC LIMIT 1", params).fetchone()
        return json.loads(row["data"]) if row else None

    def existing_ids(self, source: str, kind: str, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        marks = ",".join("?" * len(ids))
        rows = self.conn.execute(
            f"SELECT id FROM records WHERE source = ? AND kind = ? AND id IN ({marks})", [source, kind, *ids]
        )
        return {r["id"] for r in rows}

    def get(self, source: str, kind: str, rid: str) -> dict | None:
        row = self.conn.execute(
            "SELECT data FROM records WHERE source = ? AND kind = ? AND id = ?", (source, kind, rid)
        ).fetchone()
        return json.loads(row["data"]) if row else None

    def get_cursor(self, source: str, kind: str) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM cursors WHERE source = ? AND kind = ?", (source, kind)
        ).fetchone()
        return row["value"] if row else None

    def set_cursor(self, source: str, kind: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO cursors VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET value = excluded.value",
                (source, kind, value),
            )

    def log_run(self, source: str, started_at: str, duration_ms: int, records: int, error: str | None):
        with self.conn:
            self.conn.execute(
                "INSERT INTO runs (source, started_at, duration_ms, records, ok, error) VALUES (?,?,?,?,?,?)",
                (source, started_at, duration_ms, records, int(error is None), error),
            )

    def get_briefing(self, day: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM briefings WHERE day = ?", (day,)).fetchone()
        return dict(row) if row else None

    def set_briefing(self, day: str, text: str, model: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO briefings (day, text, model, created_at) VALUES (?,?,?,?)",
                (day, text, model, now_iso()),
            )

    def last_run(self, source: str) -> dict | None:
        row = self.conn.execute(
            "SELECT started_at, ok, error FROM runs WHERE source = ? ORDER BY id DESC LIMIT 1", (source,)
        ).fetchone()
        return dict(row) if row else None

    def records_between(self, source: str, kind: str, start: str, end: str) -> list[tuple[str, dict]]:
        rows = self.conn.execute(
            "SELECT day, data FROM records WHERE source = ? AND kind = ? AND day BETWEEN ? AND ? ORDER BY day",
            (source, kind, start, end),
        )
        return [(r["day"], json.loads(r["data"])) for r in rows]

    def last_success(self, source: str) -> str | None:
        row = self.conn.execute(
            "SELECT started_at FROM runs WHERE source = ? AND ok = 1 ORDER BY id DESC LIMIT 1", (source,)
        ).fetchone()
        return row["started_at"] if row else None

    # ---- habits ----

    def set_habit(self, day: str, habit: str, value: int | None = None, text: str | None = None,
                  overwrite: bool = True) -> bool:
        """Returns True if a row was written. With overwrite=False an existing entry is kept."""
        conflict = "DO UPDATE SET value = excluded.value, text = excluded.text, updated_at = excluded.updated_at"
        with self.conn:
            cur = self.conn.execute(
                f"""INSERT INTO habit_log (day, habit, value, text, updated_at) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (day, habit) {conflict if overwrite else 'DO NOTHING'}""",
                (day, habit, value, text, now_iso()),
            )
        return cur.rowcount > 0

    def habits_for_day(self, day: str) -> dict[str, dict]:
        rows = self.conn.execute("SELECT habit, value, text FROM habit_log WHERE day = ?", (day,))
        return {r["habit"]: {"value": r["value"], "text": r["text"]} for r in rows}

    def habit_range(self, start: str, end: str) -> dict[str, dict[str, int | None]]:
        """{day: {habit: value}} for start <= day <= end."""
        out: dict[str, dict[str, int | None]] = {}
        rows = self.conn.execute(
            "SELECT day, habit, value FROM habit_log WHERE day BETWEEN ? AND ?", (start, end)
        )
        for r in rows:
            out.setdefault(r["day"], {})[r["habit"]] = r["value"]
        return out

    def set_rendered(self, day: str, shown: dict[str, tuple[int | None, str | None]]) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM rendered WHERE day = ?", (day,))
            self.conn.executemany(
                "INSERT INTO rendered (day, habit, value, text) VALUES (?, ?, ?, ?)",
                [(day, k, v, t) for k, (v, t) in shown.items()],
            )

    def get_rendered(self, day: str) -> dict[str, tuple[int | None, str | None]]:
        rows = self.conn.execute("SELECT habit, value, text FROM rendered WHERE day = ?", (day,))
        return {r["habit"]: (r["value"], r["text"]) for r in rows}
