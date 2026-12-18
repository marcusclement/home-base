"""Rendering helpers: safe file writes and the WHOOP sleep table."""

import os
import tempfile
from datetime import date
from pathlib import Path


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


def _fmt_ms(ms: int) -> str:
    h, m = ms // 3_600_000, (ms % 3_600_000) // 60_000
    return f"{h}h {m}m" if h else f"{m}m"


def whoop_section(sleep: dict | None, today: date, error: str | None = None) -> str:
    """sleep: dashboard.whoop_summary()["sleep"]."""
    lines = []
    if error:
        lines += [f"> [!warning] WHOOP sync failed: {error}", "> Showing the last data that synced.", ""]
    if not sleep:
        return "\n".join(lines + ["> [!info] No WHOOP sleep data yet."])
    if sleep["day"] != today.isoformat():
        lines += [f"> [!caution] Latest WHOOP data is from {sleep['day']}", ""]

    perf, rec = sleep["performance"], sleep["recovery"]
    sleep_dot = "🟢" if perf >= 85 else "🟡" if perf >= 70 else "🔴"
    rows = [
        ("😴 **Sleep Score**", f"{sleep_dot} {perf}%"),
        ("💚 **Recovery**", "pending" if rec is None else
         f"{'🟢' if rec >= 67 else '🟡' if rec >= 34 else '🔴'} {rec}%"),
        ("🕐 **Time Asleep**", _fmt_ms(sleep["asleep_ms"])),
        ("🌀 **REM**", _fmt_ms(sleep["rem_ms"])),
        ("🔵 **Deep**", _fmt_ms(sleep["deep_ms"])),
        ("⚪ **Light**", _fmt_ms(sleep["light_ms"])),
    ]
    if rec is not None:
        rows += [("💓 **HRV**", f"{sleep['hrv']} ms"), ("❤️ **Resting HR**", f"{sleep['rhr']} bpm")]
    rows.append(("🌙 **Disturbances**", str(sleep["disturbances"])))
    lines += ["| Metric | Value |", "| --- | --- |"] + [f"| {k} | {v} |" for k, v in rows]
    return "\n".join(lines)
