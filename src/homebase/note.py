"""The daily Home Base note: read what you entered, save it, then write today's note.

Flow of `homebase render`:
  1. harvest()  read checkboxes, counters and text sections out of the current note
  2. merge()    save only the values you changed in Obsidian since the last render
  3. finalize() once a day is over, record unchecked required habits as missed
  4. build()    write today's note from config + database, then remember what it showed

Lines the app reads carry a hidden Obsidian comment tag such as %%hb:project%%,
so labels and emojis can change freely without breaking parsing. Count habits are a
list of checkboxes tagged %%hb-count:meals%%; the count is how many are checked, and
there is always one spare box (the Obsidian hook re-renders to add one when all are full).
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from homebase import dashboard
from homebase.config import Settings
from homebase.dashboard import GRID_DAYS
from homebase.db import Store
from homebase.profile import Profile
from homebase.render import atomic_write, whoop_section

DAY_RE = re.compile(r"^homebase_day:\s*(\d{4}-\d{2}-\d{2})\s*$", re.MULTILINE)
CHECK_RE = re.compile(r"- \[([ xX])\] .*%%hb:(\w+)%%\s*$")
COUNT_RE = re.compile(r"- \[([ xX])\] .*%%hb-count:(\w+)%%\s*$")
TEXT_RE = re.compile(r"%%hb:(\w+):start%%\n(.*?)%%hb:\1:end%%", re.DOTALL)


@dataclass
class NoteState:
    day: str | None = None
    checks: dict[str, int] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)


# ---- 1. harvest ----

def harvest(text: str) -> NoteState:
    state = NoteState()
    m = DAY_RE.search(text)
    if m:
        try:
            state.day = date.fromisoformat(m.group(1)).isoformat()
        except ValueError:
            return state  # a broken date means we cannot trust which day this is
    for line in text.splitlines():
        if c := CHECK_RE.search(line):
            state.checks[c.group(2)] = int(c.group(1) in "xX")
        elif c := COUNT_RE.search(line):
            key = c.group(2)
            state.counts[key] = state.counts.get(key, 0) + int(c.group(1) in "xX")
    for key, body in TEXT_RE.findall(text):
        state.texts[key] = body.strip()
    return state


# ---- 2. merge ----

def merge(state: NoteState, profile: Profile, store: Store) -> list[str]:
    """Write values that differ from what the note last showed. Returns warnings.

    Saved values then become the new baseline, so the same edit is never applied twice
    (otherwise a later change from the CLI or web app would be overwritten by it).
    """
    if not state.day:
        return []
    shown = store.get_rendered(state.day)
    baseline = dict(shown)
    for key, value in [*state.checks.items(), *state.counts.items()]:
        if not profile.habit(key):
            continue
        if value != (shown.get(key, (0, None))[0] or 0):
            store.set_habit(state.day, key, value)
        baseline[key] = (value, None)
    for key, text in state.texts.items():
        if not profile.habit(key):
            continue
        if text != (shown.get(key, (None, ""))[1] or ""):
            store.set_habit(state.day, key, None, text or None)
        baseline[key] = (None, text)
    store.set_rendered(state.day, baseline)
    return []


# ---- 3. finalize ----

def finalize(day: str, profile: Profile, store: Store) -> None:
    """After a day ends, a required habit with no entry becomes an explicit miss (0)."""
    weekday = date.fromisoformat(day).weekday()
    logged = store.habits_for_day(day)
    for h in profile.habits:
        required = h.type in ("check", "count") and profile.is_expected(h, weekday)
        if required and logged.get(h.key, {}).get("value") is None:
            store.set_habit(day, h.key, 0, overwrite=False)


def update_auto_habits(profile: Profile, store: Store, start: str, end: str) -> None:
    for h in profile.habits:
        if h.type == "auto" and h.source == "whoop":
            for day, sleep in store.records_between("whoop", "sleep", start, end):
                if sleep.get("nap"):
                    continue
                perf = (sleep.get("score") or {}).get("sleep_performance_percentage")
                if perf is not None:
                    store.set_habit(day, h.key, int(perf >= (h.min or 0)))


def write_reflections(day: str, profile: Profile, store: Store, vault: Path) -> None:
    """Text habits are also saved as one note per day, so they stay searchable in the vault."""
    label = date.fromisoformat(day).strftime("%A, %B %-d, %Y")
    for key, entry in store.habits_for_day(day).items():
        h = profile.habit(key)
        if h and h.type == "text" and entry["text"]:
            folder = vault / profile.reflections_folder
            folder.mkdir(exist_ok=True)
            name = f"{day}.md" if key == "reflection" else f"{day} {key}.md"
            atomic_write(folder / name, f"---\ndate: {day}\ntags: [{key}]\n---\n\n"
                                        f"# {h.label} · {label}\n\n{entry['text']}\n")


# ---- 4. build ----

CELL = {"done": "🟩", "missed": "🟥", "none": "⬛"}


def _duration(seconds: int) -> str:
    h, m = seconds // 3600, (seconds % 3600) // 60
    return f"{h}h {m}m" if h else f"{m}m"


def habit_grid(profile: Profile, store: Store, today: date) -> str:
    lines = ["> [!abstract] Last 28 Days · 🟩 Done  🟥 Missed  ⬛ No data / not scheduled", ">"]
    for row in dashboard.grid(profile, store, today):
        s = row["streak"]
        cells = "".join(CELL[c["state"]] for c in row["cells"])
        lines += [f"> **{row['label']}**{f' 🔥 {s}d' if s > 1 else ''}: {cells}", ">"]
    return "\n".join(lines[:-1])


def whoop_block(store: Store, today: date) -> str:
    w = dashboard.whoop_summary(store)
    return whoop_section(w["sleep"], today, w["error"])


def activities_section(profile: Profile, store: Store, today: date) -> str:
    rows = dashboard.activities(profile, store, today)
    if not rows:
        return ""
    lines = ["| Day | Activity | Time | Distance | Pace |", "| --- | --- | --- | --- | --- |"]
    for a in rows:
        day = date.fromisoformat(a["day"]).strftime("%a %-m/%-d")
        dist = f"{a['miles']:.2f} mi" if a["miles"] else ""
        p = a["pace_s_per_mi"]
        pace = f"{p // 60}:{p % 60:02d} /mi" if p else ""
        lines.append(f"| {day} | {a['emoji']} {a['name']} | {_duration(a['moving_s'])} | {dist} | {pace} |")
    return "---\n\n## 🏅 Recent Activities\n\n" + "\n".join(lines) + "\n\n"


def schedule_section(store: Store, today: date) -> str:
    """Today's events from Google Calendar. Before it's connected, the Obsidian Google
    Calendar plugin's view, which is what the note always showed."""
    if not dashboard.calendar_connected(store):
        return (f"```gEvent\ntype: day\ndate: {today.isoformat()}\nnavigation: true\n"
                "height: 400\ntheme: auto\n```")
    events = dashboard.events_for(store, today)
    if not events:
        return "Nothing on the calendar today."
    lines = []
    for e in events:
        where = f" · {e['location']}" if e["location"] else ""
        lines.append(f"- **{e['time']}** {e['title']}{where}")
    return "\n".join(lines)


def build(profile: Profile, store: Store, today: date, warnings: list[str]
          ) -> tuple[str, dict[str, tuple[int | None, str | None]]]:
    """Returns the note text and what it shows for each habit (saved as the snapshot)."""
    day = today.isoformat()
    logged = store.habits_for_day(day)
    workout = profile.workout_for(today.weekday())
    shown: dict[str, tuple[int | None, str | None]] = {}

    todo = [f"> - [ ] {t}" for t in profile.daily_todos]
    for h in profile.habits:
        entry = logged.get(h.key, {})
        if h.type == "check":
            box = "x" if entry.get("value") else " "
            label = h.label
            is_workout = h.key == workout.kind
            if is_workout:
                label = f"**{workout.name}**" + (f" · {workout.detail}" if workout.detail else "")
            elif h.optional or not profile.is_expected(h, today.weekday()):
                label += " *(optional)*"
            todo.append(f"> - [{box}] {label} %%hb:{h.key}%%")
            if is_workout:
                todo += [f">     - {e}" for e in workout.exercises]
            shown[h.key] = (int(bool(entry.get("value"))), None)
        elif h.type == "count":
            n = entry.get("value") or 0
            todo.append(f"> - {h.label}: **{n}**")
            todo += [f">     - [{'x' if i < n else ' '}] {i + 1} %%hb-count:{h.key}%%" for i in range(n + 1)]
            shown[h.key] = (n, None)

    texts = []
    for h in profile.habits:
        if h.type == "text":
            body = logged.get(h.key, {}).get("text") or ""
            texts.append(f"---\n\n## {h.label}\n\n%%hb:{h.key}:start%%\n{body}\n%%hb:{h.key}:end%%")
            shown[h.key] = (None, body)

    text_sections = "".join(t + "\n\n" for t in texts)
    brief = store.get_briefing(day)
    last = store.last_run("briefing")
    if profile.briefing and not brief and last and not last["ok"]:
        warnings = [*warnings, "The AI briefing failed. Run `homebase brief` to see why."]
    # A blank line after each callout, or Obsidian merges the next one into it
    warn = "".join(f"> [!warning] {w}\n\n" for w in warnings)
    brief_block = ("> [!abstract] 🤖 Daily Briefing\n> " + brief["text"].replace("\n", "\n> ")
                   + "\n\n") if brief else ""
    goals = f"---\n\n## 🎯 Goals\n\n{profile.goals}\n\n" if profile.goals else ""
    nav = ("[[#📅 Today's Schedule|📅 Schedule]]   •   [[#😴 Last Night's Sleep|😴 Sleep]]"
           "   •   [[#✅ Today|✅ Today]]   •   [[#📊 Habits|📊 Habits]]")

    text = f"""---
tags: [home-base]
homebase_day: {day}
---

# 🏠 Home Base
### {today.strftime("%A, %B %-d, %Y")}

{warn}{brief_block}> [!note] Quick Nav
> {nav}

---

## 📅 Today's Schedule

{schedule_section(store, today)}

---

## 😴 Last Night's Sleep

{whoop_block(store, today)}

{activities_section(profile, store, today)}---

## ✅ Today

> [!todo] Today's plan · {workout.name}
{chr(10).join(todo)}

{text_sections}{goals}---

## 📊 Habits

{habit_grid(profile, store, today)}
"""
    return text, shown


# ---- orchestration ----

def save_edits(settings: Settings, profile: Profile, store: Store) -> list[str]:
    """Save what you changed in the note without rewriting it (safe while you are typing)."""
    if not settings.vault or not settings.home_note or not settings.home_note.exists():
        return []
    state = harvest(settings.home_note.read_text(encoding="utf-8"))
    if not state.day:
        return []
    warnings = merge(state, profile, store)
    write_reflections(state.day, profile, store, settings.vault)
    return warnings


def render(settings: Settings, profile: Profile, store: Store, today: date | None = None) -> list[str]:
    """Run the full flow. Returns warnings (also shown at the top of the note)."""
    if not settings.vault or not settings.home_note:
        raise RuntimeError("HOMEBASE_VAULT is not set")
    today = today or date.today()
    note = settings.home_note
    warnings: list[str] = []

    if note.exists():
        state = harvest(note.read_text(encoding="utf-8"))
        if state.day:
            warnings += merge(state, profile, store)
            write_reflections(state.day, profile, store, settings.vault)
            if state.day < today.isoformat():
                finalize(state.day, profile, store)

    start = (today - timedelta(days=GRID_DAYS)).isoformat()
    update_auto_habits(profile, store, start, today.isoformat())

    text, shown = build(profile, store, today, warnings)
    atomic_write(note, text)
    store.set_rendered(today.isoformat(), shown)
    return warnings
