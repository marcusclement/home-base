"""AI daily briefing: one short coaching paragraph per day, written by Claude.

Runs at the end of `homebase sync` and is stored in SQLite, so the note, the web app and
the MCP server all read the same text and Claude is called once a day, not on every render.

Only runs when the config has a [briefing] section and ANTHROPIC_API_KEY is set, because it
sends a summary of your health data to the Anthropic API.
"""

import os
from datetime import date, datetime, timedelta

import anthropic

from homebase import dashboard
from homebase.config import Settings
from homebase.db import Store
from homebase.profile import Profile
from homebase.sync import RunResult, timed

RETRY_AFTER = timedelta(minutes=30)  # after a failure, don't retry on every Obsidian launch
WAIT_FOR_SLEEP_UNTIL = 12  # hour: until then, wait for last night's WHOOP data

SYSTEM = """You write a short morning briefing for a personal fitness and habit dashboard.

Write 4 to 6 sentences of plain prose, direct and specific, using the numbers you are given.
No greeting, sign-off, headings, lists, or filler like "Great work" or "Keep it up".

Cover, in this order:
1. How hard to push today, based on WHOOP recovery. Follow WHOOP's zones and never contradict
   them: 67-100% (green) means ready for strain, 34-66% (yellow) means moderate effort,
   0-33% (red) means prioritize recovery.
2. One specific observation about recent training, such as run volume, pace or lifting
   frequency, tied to the user's goals when relevant.
3. One concrete priority for today's scheduled workout. If calendar events are given, fit
   the workout around them.

If some data is missing, say so in a few words instead of guessing. No medical advice."""


class BriefingError(RuntimeError):
    pass


def _miles(acts: list[dict], start: date, end: date) -> float:
    return sum(a["miles"] or 0 for a in acts
               if "Run" in a["sport"] and start.isoformat() <= a["day"] <= end.isoformat())


def _pace(seconds: int | None) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}/mi" if seconds else "n/a"


def context(profile: Profile, store: Store, today: date) -> str:
    """The data Claude sees, as plain text. Built from the same views as the dashboard."""
    day = dashboard.day_view(profile, store, today)
    whoop = dashboard.whoop_summary(store)
    trend = dashboard.sleep_trend(store, today, 7)
    acts = dashboard.activities(profile, store, today, 14)
    grid = dashboard.grid(profile, store, today)
    goals = dashboard.goals(profile)
    lines = [f"Today: {today:%A, %B %-d, %Y}"]
    if profile.briefing and profile.briefing.about:
        lines.append(f"About the user: {profile.briefing.about}")
    if goals:
        lines.append("Goals: " + "; ".join(g["text"] + (" (done)" if g["done"] else "") for g in goals))

    w = day["workout"]
    exercises = f" ({', '.join(w['exercises'])})" if w["exercises"] else ""
    lines.append(f"\nToday's workout: {w['name']}{exercises}")
    # Event titles are personal, so they're only sent when the user turns this on
    if profile.briefing and profile.briefing.include_calendar and dashboard.calendar_connected(store):
        events = dashboard.events_for(store, today)
        lines.append("Calendar today: " + ("; ".join(f"{e['time']} {e['title']}" for e in events)
                                            if events else "nothing scheduled"))

    s = whoop["sleep"]
    if s and s["day"] == today.isoformat():
        lines.append(
            f"\nWHOOP last night: recovery {s['recovery']}%, sleep performance {round(s['performance'])}%, "
            f"HRV {s['hrv']} ms, resting HR {s['rhr']} bpm, asleep {s['asleep_ms'] / 3_600_000:.1f} h")
    else:
        lines.append("\nWHOOP last night: not synced yet")
    if trend:
        lines.append("Last 7 nights (date: recovery %, sleep %, HRV): " + "; ".join(
            f"{t['day'][5:]}: {t['recovery']}, {t['performance']}, {t['hrv']}" for t in trend))

    monday = today - timedelta(days=today.weekday())
    lines.append(f"\nRun miles: this week {_miles(acts, monday, today):.1f}, "
                 f"last week {_miles(acts, monday - timedelta(days=7), monday - timedelta(days=1)):.1f}")
    runs = [a for a in acts if "Run" in a["sport"]]
    if runs:
        lines.append("Recent runs: " + "; ".join(
            f"{a['day'][5:]} {a['miles']} mi @ {_pace(a['pace_s_per_mi'])}" for a in runs[:6]))
    lifts = [a for a in acts if a["sport"] == "WeightTraining"]
    week_ago = (today - timedelta(days=6)).isoformat()
    lines.append(f"Lifting sessions: last 7 days {sum(a['day'] >= week_ago for a in lifts)}, "
                 f"last 14 days {len(lifts)}")

    habit_bits = []
    for h in grid:
        habit = profile.habit(h["key"])
        if habit.type == "auto" or habit.optional:
            continue
        last7 = h["cells"][-7:]
        done = sum(c["state"] == "done" for c in last7)
        scheduled = sum(c["state"] != "none" for c in last7)
        habit_bits.append(f"{h['label']} streak {h['streak']}, {done}/{scheduled} in the last 7 days")
    if habit_bits:
        lines.append("\nHabits: " + "; ".join(habit_bits))
    return "\n".join(lines)


def write(profile: Profile, store: Store, today: date, client: anthropic.Anthropic) -> str:
    """Ask Claude for today's briefing and store it. Raises BriefingError or an API error."""
    model = profile.briefing.model
    response = client.messages.create(
        model=model, max_tokens=2000, system=SYSTEM, output_config={"effort": "low"},
        messages=[{"role": "user", "content": context(profile, store, today)}],
    )
    if response.stop_reason == "refusal":
        raise BriefingError("Claude declined to write the briefing")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if response.stop_reason == "max_tokens" or not text:
        raise BriefingError(f"No usable briefing (stop reason {response.stop_reason})")
    store.set_briefing(today.isoformat(), text, model)
    return text


def why_not(profile: Profile, store: Store, now: datetime, force: bool = False) -> str | None:
    """None if a briefing should be written now, else the reason it is skipped."""
    today = now.date().isoformat()
    if not profile.briefing:
        return "not enabled (no [briefing] section in the config)"
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "no ANTHROPIC_API_KEY set"
    if force:
        return None
    if store.get_briefing(today):
        return "already written today"
    last = store.last_run("briefing")
    if last and not last["ok"] and now - datetime.fromisoformat(last["started_at"]) < RETRY_AFTER:
        return "last attempt failed less than 30 minutes ago"
    sleep = dashboard.whoop_summary(store)["sleep"]
    if (not sleep or sleep["day"] != today) and now.hour < WAIT_FOR_SLEEP_UNTIL:
        return "waiting for last night's WHOOP data"
    return None


def ensure(settings: Settings, profile: Profile, store: Store, *, now: datetime | None = None,
           client: anthropic.Anthropic | None = None, force: bool = False) -> RunResult | None:
    """Write today's briefing if it's due. Returns the run result, or None if skipped."""
    now = now or datetime.now().astimezone()
    if why_not(profile, store, now, force):
        return None
    return timed("briefing", store,
                 lambda: bool(write(profile, store, now.date(), client or anthropic.Anthropic())))
