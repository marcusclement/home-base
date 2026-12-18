"""Local MCP server over stdio: read your Home Base data and log habits from Claude.

Read tools never change anything. The two write tools are marked as such, so clients
like Claude Code and Claude Desktop ask before running them. Every call is appended to
logs/mcp.jsonl (tool, arguments, ok, duration) for debugging and evals.
"""

import functools
import json
import time
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from homebase import actions, dashboard, entries, sync
from homebase.config import Settings, load_settings
from homebase.db import Store
from homebase.profile import ConfigError, load_profile

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False,
                        openWorldHint=False)
SYNC = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                       openWorldHint=True)

INSTRUCTIONS = """Personal health and habit data: today's workout and habit checklist, \
a 28-day habit grid with streaks, WHOOP sleep and recovery, Strava activities and \
Google Calendar events. The get_ tools read what is already synced to a local database; \
use them when a question is about the user's own data, and answer general questions \
directly. Only call log_habit or sync_now when the user asks to log something or to \
bring in new data from a source."""


def parse_day(value: str | None) -> date:
    """'today', 'yesterday' or YYYY-MM-DD."""
    if value in (None, "", "today"):
        return date.today()
    if value == "yesterday":
        return date.today() - timedelta(days=1)
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise ToolError(f"day must be 'today', 'yesterday' or YYYY-MM-DD, got {value!r}") from e


LOG_HABIT_DOC = """Log a habit and update the Obsidian note. Only call when the user asks
to log or change something. Check habits take value 1 (done) or 0 (undo). Count habits take
delta (+1 adds one) or an exact value. day is 'today', 'yesterday' or YYYY-MM-DD; future
days are rejected."""


def habit_keys_doc(profile) -> str:
    """The user's habit keys, so Claude can log without looking them up first."""
    lines = [f"- {h.key} ({h.type}): {h.label}" for h in profile.habits if h.type != "auto"]
    return "\n\nHabit keys:\n" + "\n".join(lines)


def build_server(settings: Settings | None = None, profile_loader=load_profile,
                 render_note: bool = True) -> MCPServer:
    settings = settings or load_settings()
    server = MCPServer("homebase", instructions=INSTRUCTIONS)
    log_path = settings.data_dir / "logs" / "mcp.jsonl"

    def store() -> Store:
        return Store(settings.db_path)

    def profile():
        try:
            return profile_loader()
        except ConfigError as e:
            raise ToolError(f"Config error: {e}") from e

    def logged(fn):
        @functools.wraps(fn)
        def wrapper(**kwargs):
            started, error = time.monotonic(), None
            try:
                return fn(**kwargs)
            except Exception as e:
                error = f"{type(e).__name__}: {e}"
                raise
            finally:
                line = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "tool": fn.__name__,
                        "args": kwargs, "ok": error is None, "error": error,
                        "ms": round((time.monotonic() - started) * 1000)}
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a") as f:
                    f.write(json.dumps(line, default=str) + "\n")
        return wrapper

    @server.tool(annotations=READ)
    @logged
    def get_today(day: str = "today") -> dict:
        """Get one day's plan and progress: the scheduled workout with its exercises, every
        habit with whether it is done (meals is a count), that day's calendar events, last
        night's WHOOP sleep and recovery, the user's goals and that day's AI briefing if one
        was written. day is 'today', 'yesterday', 'tomorrow' or YYYY-MM-DD, up to 14 days
        ahead to see a planned workout."""
        d = date.today() + timedelta(days=1) if day == "tomorrow" else parse_day(day)
        if d > date.today() + timedelta(days=14):
            raise ToolError("Can look at most 14 days ahead")
        p, s = profile(), store()
        events = dashboard.events_for(s, d) if dashboard.calendar_connected(s) else None
        return {"day": dashboard.day_view(p, s, d), "events": events,
                "whoop": dashboard.whoop_summary(s, d if d < date.today() else None),
                "goals": dashboard.goals(p),
                "briefing": s.get_briefing(d.isoformat())}

    @server.tool(annotations=READ)
    @logged
    def get_habit_history() -> list[dict]:
        """Get the last 28 days of habits with current streaks. Each habit has 28 cells,
        oldest first: 'done', 'missed' or 'none' (not scheduled or not logged). Use for
        streaks, consistency and 'how often did I...' questions."""
        return dashboard.grid(profile(), store(), date.today())

    @server.tool(annotations=READ)
    @logged
    def get_recent_activities(days: int = 7, sport: str | None = None) -> list[dict]:
        """Get Strava activities from the last N days (1 to 90), newest first, with
        distance in miles, moving time and run pace in seconds per mile. sport filters by
        Strava sport type, for example 'Run' or 'WeightTraining'."""
        if not 1 <= days <= 90:
            raise ToolError("days must be between 1 and 90")
        rows = dashboard.activities(profile(), store(), date.today(), days)
        if sport:
            rows = [a for a in rows if a["sport"].lower() == sport.lower()]
        return rows

    @server.tool(annotations=READ)
    @logged
    def get_sleep_trend(days: int = 14) -> list[dict]:
        """Get WHOOP sleep and recovery per night for the last N days (1 to 90), oldest
        first: sleep performance %, hours asleep, recovery %, HRV (ms) and resting heart
        rate. Use for trends and comparisons; get_today has only last night."""
        if not 1 <= days <= 90:
            raise ToolError("days must be between 1 and 90")
        return dashboard.sleep_trend(store(), date.today(), days)

    @server.tool(annotations=READ)
    @logged
    def get_calendar(days: int = 7) -> list[dict]:
        """Get Google Calendar events for the next N days (1 to 8), starting today, each day
        with its events' times, titles and locations. Use for schedule and free time
        questions across several days, like 'when am I free this week?'."""
        if not 1 <= days <= 8:
            raise ToolError("days must be between 1 and 8 (the calendar syncs a week ahead)")
        s = store()
        if not dashboard.calendar_connected(s):
            raise ToolError("Google Calendar isn't connected. Run: homebase auth google")
        return dashboard.calendar(s, date.today(), days)

    try:
        log_doc = LOG_HABIT_DOC + habit_keys_doc(profile_loader())
    except ConfigError:
        log_doc = LOG_HABIT_DOC + "\n\nHabit keys are listed by get_today."

    @server.tool(annotations=WRITE, description=log_doc)
    @logged
    def log_habit(habit: str, value: int | None = None, delta: int | None = None,
                  day: str = "today") -> dict:
        p, s = profile(), store()
        try:
            return actions.log_habit(settings, p, s, habit, parse_day(day), value=value,
                                     delta=delta, render_note=render_note)
        except entries.EntryError as e:
            raise ToolError(str(e)) from e

    @server.tool(annotations=SYNC)
    @logged
    def sync_now(source: Literal["all", "whoop", "strava", "google"] = "all") -> dict:
        """Download new data from WHOOP, Strava or Google Calendar into the local database
        now, then update the Obsidian note. The get_ tools only read what was already
        downloaded, so use this when the user asks to fetch, sync or refresh data from a
        source, or says something recent is missing. Data also syncs every 3 hours on its
        own, so don't call it just to answer a question."""
        sources = sync.configured(settings) if source == "all" else [source]
        return actions.sync_now(settings, profile(), store(), sources, render_note)

    return server


def main() -> None:
    build_server().run("stdio")
