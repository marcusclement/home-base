"""One-time imports from the original vault files."""

import re
from pathlib import Path

from homebase.db import Store

ROW = re.compile(r"^\|\s*(\d{4}-\d{2}-\d{2})\s*\|(.+)\|\s*$")


def parse_habit_history(text: str) -> dict[str, dict[str, bool]]:
    """Parse the editable table in Habit History.md.

    Column names come from the header row, so the import works even if columns
    were added or reordered. Emojis are stripped: "📚 Coursework" -> "coursework".
    """
    header: list[str] | None = None
    days: dict[str, dict[str, bool]] = {}
    for line in text.splitlines():
        if header is None and line.startswith("| Date"):
            cells = [c.strip() for c in line.strip("|").split("|")][1:]
            header = [re.sub(r"[^a-z ]", "", c.lower()).strip().replace(" ", "_") for c in cells]
            continue
        m = ROW.match(line)
        if header and m:
            values = [c.strip().lower() for c in m.group(2).split("|")]
            days[m.group(1)] = {k: v == "true" for k, v in zip(header, values) if v in ("true", "false")}
    return days


def import_habit_history(path: Path, store: Store) -> tuple[int, int]:
    """Returns (rows written, rows skipped because they already exist). Safe to rerun."""
    written = skipped = 0
    for day, habits in parse_habit_history(path.read_text(encoding="utf-8")).items():
        for habit, done in habits.items():
            if store.set_habit(day, habit, int(done), overwrite=False):
                written += 1
            else:
                skipped += 1
    return written, skipped
