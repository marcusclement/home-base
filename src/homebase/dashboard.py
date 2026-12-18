"""Structured dashboard data, shared by the Obsidian note and the web app.

Everything here returns plain dicts and lists (JSON-ready). note.py turns them into
markdown; the web app sends them to the browser as-is.
"""

from datetime import date, datetime, timedelta

from homebase.db import Store
from homebase.profile import Habit, Profile
from homebase.sources.whoop import local_day

GRID_DAYS = 28
ACTIVITY_DAYS = 7
SPORT_EMOJI = {"Run": "🏃", "TrailRun": "🏃", "VirtualRun": "🏃", "WeightTraining": "🏋️",
               "Basketball": "🏀", "Walk": "🚶", "Hike": "🥾", "Ride": "🚴", "Yoga": "🧘", "Swim": "🏊"}


# ---- habits ----

def cell(habit: Habit, entry: dict | None, expected: bool) -> str:
    """'done', 'missed' or 'none' (no data, or not scheduled that day)."""
    entry = entry or {}
    if habit.type == "text":
        return "done" if entry.get("text") else "none"
    value = entry.get("value")
    if value:
        return "done"
    if value == 0 and expected:
        return "missed"
    return "none"


def streak(cells: list[str], expected: list[bool]) -> int:
    """Count done days back from today.

    Days the habit was not scheduled are skipped. A miss, or a scheduled day with no
    data at all, ends the streak. Today only counts once done, so an unfinished today
    never breaks it.
    """
    n = 0
    for i, (c, exp) in enumerate(reversed(list(zip(cells, expected)))):
        if c == "done":
            n += 1
        elif i == 0 or not exp:
            continue
        else:
            break
    return n


def grid(profile: Profile, store: Store, today: date) -> list[dict]:
    days = [today - timedelta(days=i) for i in range(GRID_DAYS - 1, -1, -1)]
    log = store.habit_range(days[0].isoformat(), today.isoformat())
    texts = {d.isoformat(): store.habits_for_day(d.isoformat()) for d in days} \
        if any(h.type == "text" for h in profile.habits) else {}
    rows = []
    for h in profile.habits:
        expected = [profile.is_expected(h, d.weekday()) for d in days]
        cells = []
        for d, exp in zip(days, expected):
            key = d.isoformat()
            day_log = log.get(key, {})
            if h.type == "text":
                entry = texts[key].get(h.key)
            elif h.key in day_log:
                entry = {"value": day_log[h.key]}
            else:
                entry = None
            cells.append(cell(h, entry, exp))
        # Text habits are daily for streak purposes; optional habits get no streak
        s = 0 if h.optional else streak(cells, [True] * len(days) if h.type == "text" else expected)
        rows.append({"key": h.key, "label": h.label, "streak": s,
                     "cells": [{"day": d.isoformat(), "state": c} for d, c in zip(days, cells)]})
    return rows


def day_view(profile: Profile, store: Store, day: date) -> dict:
    """Workout and habit entries for one day."""
    logged = store.habits_for_day(day.isoformat())
    workout = profile.workout_for(day.weekday())
    habits = []
    for h in profile.habits:
        entry = logged.get(h.key, {})
        habits.append({
            "key": h.key, "label": h.label, "type": h.type,
            "value": entry.get("value"), "text": entry.get("text"),
            "optional": h.optional or not profile.is_expected(h, day.weekday()),
            "is_workout": h.key == workout.kind,
        })
    return {
        "day": day.isoformat(),
        "label": day.strftime("%A, %B %-d, %Y"),
        "workout": {"kind": workout.kind, "name": workout.name, "detail": workout.detail,
                    "exercises": list(workout.exercises)},
        "todos": profile.daily_todos,
        "habits": habits,
    }


# ---- Google Calendar ----

LONGEST_EVENT_DAYS = 31  # how far back to look for multi-day events still running


def _clock(t: datetime) -> str:
    return t.strftime("%-I:%M %p")


def events_for(store: Store, day: date) -> list[dict]:
    """Events on one local day: all-day ones first, then by start time."""
    start = (day - timedelta(days=LONGEST_EVENT_DAYS)).isoformat()
    events = []
    for _, e in store.records_between("google", "event", start, day.isoformat()):
        if e["all_day"]:
            if not e["start"] <= day.isoformat() < e["end"]:
                continue
            events.append({"title": e["title"], "all_day": True, "time": "All day",
                           "location": e["location"], "sort": ""})
            continue
        begin, end = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
        day_start = datetime.combine(day, datetime.min.time(), begin.tzinfo)
        if not (begin < day_start + timedelta(days=1) and end > day_start):
            continue
        started_today = begin >= day_start
        ends_today = end <= day_start + timedelta(days=1)
        if started_today and ends_today:
            time = f"{_clock(begin)}–{_clock(end)}"
        elif started_today:
            time = f"From {_clock(begin)}"
        elif ends_today:
            time = f"Until {_clock(end)}"
        else:
            time = "All day"
        events.append({"title": e["title"], "all_day": False, "time": time,
                       "location": e["location"], "sort": begin.isoformat()})
    events.sort(key=lambda e: e["sort"])
    return [{k: v for k, v in e.items() if k != "sort"} for e in events]


def calendar(store: Store, today: date, days: int) -> list[dict]:
    """The next `days` days, today first, each with its events."""
    out = []
    for i in range(days):
        d = today + timedelta(days=i)
        out.append({"day": d.isoformat(), "label": d.strftime("%A, %B %-d"),
                    "events": events_for(store, d)})
    return out


def calendar_connected(store: Store) -> bool:
    return store.last_run("google") is not None


# ---- WHOOP ----

def whoop_summary(store: Store, day: date | None = None) -> dict:
    """A night of sleep plus its recovery, and the last sync error if any.

    With no day, the newest night. With a day, the night that ended that morning,
    or no sleep if that night is missing: never another night's data."""
    last = store.last_run("whoop")
    out: dict = {"error": last["error"] if last and not last["ok"] else None, "sleep": None}
    sleep = store.latest("whoop", "sleep", {"nap": 0}, until=day.isoformat() if day else None)
    if not sleep:
        return out
    if day and local_day(sleep["end"], sleep.get("timezone_offset")) != day.isoformat():
        return out
    recovery = store.latest("whoop", "recovery", {"sleep_id": sleep["id"]})
    score = sleep.get("score") or {}
    stages = score.get("stage_summary") or {}
    rec = (recovery or {}).get("score") or {}
    out["sleep"] = {
        "day": local_day(sleep["end"], sleep.get("timezone_offset")),
        "performance": score.get("sleep_performance_percentage") or 0,
        "asleep_ms": stages.get("total_in_bed_time_milli", 0) - stages.get("total_awake_time_milli", 0),
        "rem_ms": stages.get("total_rem_sleep_time_milli", 0),
        "deep_ms": stages.get("total_slow_wave_sleep_time_milli", 0),
        "light_ms": stages.get("total_light_sleep_time_milli", 0),
        "disturbances": stages.get("disturbance_count", 0),
        "recovery": rec.get("recovery_score") if rec else None,
        "hrv": round(rec.get("hrv_rmssd_milli", 0), 1) if rec else None,
        "rhr": round(rec.get("resting_heart_rate", 0)) if rec else None,
    }
    return out


def sleep_trend(store: Store, today: date, days: int) -> list[dict]:
    """One row per night (naps skipped), oldest first, with that night's recovery."""
    start = (today - timedelta(days=days - 1)).isoformat()
    out = []
    for day, sleep in store.records_between("whoop", "sleep", start, today.isoformat()):
        if sleep.get("nap"):
            continue
        score = sleep.get("score") or {}
        stages = score.get("stage_summary") or {}
        rec = (store.latest("whoop", "recovery", {"sleep_id": sleep["id"]}) or {}).get("score") or {}
        asleep = stages.get("total_in_bed_time_milli", 0) - stages.get("total_awake_time_milli", 0)
        out.append({
            "day": day,
            "performance": score.get("sleep_performance_percentage"),
            "asleep_h": round(asleep / 3_600_000, 2) if asleep else None,
            "recovery": rec.get("recovery_score"),
            "hrv": round(rec["hrv_rmssd_milli"], 1) if rec.get("hrv_rmssd_milli") else None,
            "rhr": round(rec["resting_heart_rate"]) if rec.get("resting_heart_rate") else None,
        })
    return out


# ---- Strava ----

def activities(profile: Profile, store: Store, today: date,
               days: int = ACTIVITY_DAYS) -> list[dict]:
    start = (today - timedelta(days=days - 1)).isoformat()
    rows = [a for _, a in store.records_between("strava", "activity", start, today.isoformat())
            if a.get("sport_type") not in profile.activities_hide]
    out = []
    for a in sorted(rows, key=lambda a: a.get("start_date_local", ""), reverse=True):
        sport = a.get("sport_type", "")
        meters, secs = a.get("distance") or 0, a.get("moving_time") or 0
        miles = meters / 1609.344
        pace = secs / miles if miles > 0.1 and "Run" in sport else None
        out.append({
            "id": str(a.get("id")), "day": a["start_date_local"][:10], "sport": sport,
            "emoji": SPORT_EMOJI.get(sport, "•"), "name": a.get("name", sport),
            "moving_s": secs, "miles": round(miles, 2) if meters else None,
            "pace_s_per_mi": round(pace) if pace else None,
        })
    return out


def last_syncs(store: Store, sources: list[str]) -> dict[str, dict | None]:
    return {s: store.last_run(s) for s in sources}


def goals(profile: Profile) -> list[dict]:
    """Checklist items from the goals markdown: [{"text": ..., "done": bool}]."""
    items = []
    for line in profile.goals.splitlines():
        line = line.lstrip("> \t")
        if line.startswith(("- [ ] ", "- [x] ", "- [X] ")):
            items.append({"text": line[6:].strip(), "done": line[3] in "xX"})
        elif line.startswith("- "):
            items.append({"text": line[2:].strip(), "done": False})
    return items
