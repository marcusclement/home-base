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

    def latest(self, source: str, kind: str, where_json: dict | None = None) -> dict | None:
        sql = "SELECT data FROM records WHERE source = ? AND kind = ?"
        params: list = [source, kind]
        for key, value in (where_json or {}).items():
            sql += f" AND json_extract(data, '$.{key}') = ?"
            params.append(value)
        row = self.conn.execute(sql + " ORDER BY day DESC, synced_at DESC LIMIT 1", params).fetchone()
        return json.loads(row["data"]) if row else None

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

    def last_success(self, source: str) -> str | None:
        row = self.conn.execute(
            "SELECT started_at FROM runs WHERE source = ? AND ok = 1 ORDER BY id DESC LIMIT 1", (source,)
        ).fetchone()
        return row["started_at"] if row else None
