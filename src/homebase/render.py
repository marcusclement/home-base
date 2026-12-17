"""Render synced data into Obsidian notes.

Only the text between a section's markers is replaced, so everything else in the note
(your todos, goals, edits) is left alone:

    <!-- homebase:whoop:start -->
    ...generated...
    <!-- homebase:whoop:end -->
"""

import os
import re
import tempfile
from datetime import date
from pathlib import Path


class MissingMarkers(Exception):
    pass


def atomic_write(path: Path, text: str) -> None:
    """Write to a temp file in the same folder, then rename over the target.

    A rename is atomic on the same filesystem, so Obsidian (or a sync tool) never
    sees a half-written note even if the process dies mid-write.
    """
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def replace_section(text: str, name: str, body: str) -> str:
    pattern = re.compile(
        rf"(<!-- homebase:{name}:start -->\n).*?(\n<!-- homebase:{name}:end -->)", re.DOTALL
    )
    if not pattern.search(text):
        raise MissingMarkers(f"No <!-- homebase:{name}:start/end --> markers found")
    return pattern.sub(lambda m: m.group(1) + body + m.group(2), text, count=1)


def write_section(path: Path, name: str, body: str) -> None:
    text = path.read_text(encoding="utf-8")
    updated = replace_section(text, name, body)
    if updated != text:
        atomic_write(path, updated)


def _fmt_ms(ms: int) -> str:
    h, m = ms // 3_600_000, (ms % 3_600_000) // 60_000
    return f"{h}h {m}m" if h else f"{m}m"


def whoop_section(sleep: dict | None, recovery: dict | None, sleep_day: str | None,
                  today: date | None = None, error: str | None = None) -> str:
    lines = []
    if error:
        lines += [f"> [!warning] WHOOP sync failed: {error}", "> Showing the last data that synced.", ""]
    if not sleep:
        return "\n".join(lines + ["> [!info] No WHOOP sleep data yet."])

    today = today or date.today()
    if sleep_day and sleep_day != today.isoformat():
        lines += [f"> [!caution] Latest WHOOP data is from {sleep_day}", ""]

    score = sleep.get("score") or {}
    stages = score.get("stage_summary") or {}
    perf = score.get("sleep_performance_percentage") or 0
    asleep = stages.get("total_in_bed_time_milli", 0) - stages.get("total_awake_time_milli", 0)
    rec = (recovery or {}).get("score") or {}
    rec_pct = rec.get("recovery_score") or 0

    sleep_dot = "🟢" if perf >= 85 else "🟡" if perf >= 70 else "🔴"
    rec_dot = "🟢" if rec_pct >= 67 else "🟡" if rec_pct >= 34 else "🔴"

    rows = [
        ("😴 **Sleep Score**", f"{sleep_dot} {perf}%"),
        ("💚 **Recovery**", f"{rec_dot} {rec_pct}%" if rec else "pending"),
        ("🕐 **Time Asleep**", _fmt_ms(asleep)),
        ("🌀 **REM**", _fmt_ms(stages.get("total_rem_sleep_time_milli", 0))),
        ("🔵 **Deep**", _fmt_ms(stages.get("total_slow_wave_sleep_time_milli", 0))),
        ("⚪ **Light**", _fmt_ms(stages.get("total_light_sleep_time_milli", 0))),
    ]
    if rec:
        rows += [
            ("💓 **HRV**", f"{round(rec.get('hrv_rmssd_milli', 0), 1)} ms"),
            ("❤️ **Resting HR**", f"{round(rec.get('resting_heart_rate', 0))} bpm"),
        ]
    rows.append(("🌙 **Disturbances**", str(stages.get("disturbance_count", 0))))

    lines += ["| Metric | Value |", "| --- | --- |"] + [f"| {k} | {v} |" for k, v in rows]
    return "\n".join(lines)
