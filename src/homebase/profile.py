"""Your personal setup: daily todos, weekly workout schedule and habits to track.

Loaded from $HOMEBASE_CONFIG or ~/.config/homebase/config.toml. With no file, a small
default profile is used. See examples/ for a full config.
"""

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from homebase.config import CONFIG_DIR

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
HABIT_TYPES = {"check", "count", "text", "auto"}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Workout:
    kind: str  # "lift", "run" or "rest"
    name: str
    detail: str = ""
    exercises: tuple[str, ...] = ()  # shown as a list under the workout checkbox


@dataclass(frozen=True)
class Habit:
    key: str
    type: str
    label: str
    optional: bool = False  # a day without it is not a miss
    source: str | None = None  # for type "auto", e.g. "whoop"
    min: float | None = None  # for type "auto": threshold that counts as done
    strava_types: tuple[str, ...] = ()  # check habits: Strava sport types that check it off
    strava_keywords: tuple[str, ...] = ()  # ...or words in the activity name (case ignored)


@dataclass(frozen=True)
class Briefing:
    about: str = ""  # personal context for the briefing, e.g. training goals
    model: str = "claude-haiku-5-5"
    include_calendar: bool = False  # send today's event titles to Claude too


@dataclass(frozen=True)
class Profile:
    daily_todos: list[str] = field(default_factory=list)
    schedule: dict[str, Workout] = field(default_factory=dict)  # weekday name -> workout
    habits: list[Habit] = field(default_factory=list)
    goals: str = ""  # markdown, shown as-is in the Goals section
    reflections_folder: str = "Reflections"
    activities_hide: tuple[str, ...] = ()  # Strava sport types left out of Recent activities
    briefing: Briefing | None = None  # AI daily briefing, only when [briefing] is in the config
    calendars: tuple[str, ...] = ("primary",)  # Google Calendar IDs to sync

    def workout_for(self, weekday: int) -> Workout:
        """weekday: 0 = Monday, like datetime.weekday()."""
        return self.schedule.get(WEEKDAYS[weekday], Workout("rest", "Rest"))

    def habit(self, key: str) -> Habit | None:
        return next((h for h in self.habits if h.key == key), None)

    def is_expected(self, habit: Habit, weekday: int) -> bool:
        """Does a missing entry count as a miss on this weekday?

        A habit whose key matches a workout kind ("lift", "run") is only expected on days
        scheduled for that kind, so a lift on a run day is a bonus, never a miss.
        """
        if habit.optional or habit.type == "text":
            return False
        kinds = {w.kind for w in self.schedule.values()}
        if habit.key in kinds:
            return self.workout_for(weekday).kind == habit.key
        return True


DEFAULT_TOML = """
daily_todos = ["Daily reflection"]

[habits]
sleep      = { type = "auto", source = "whoop", min = 70, label = "😴 Good sleep" }
reflection = { type = "text", label = "📝 Reflection" }
"""


def config_path() -> Path:
    return Path(os.environ.get("HOMEBASE_CONFIG", CONFIG_DIR / "config.toml"))


def load_profile(path: Path | None = None) -> Profile:
    path = path or config_path()
    if path.is_file():
        with path.open("rb") as f:
            return parse_profile(tomllib.load(f), source=str(path))
    return parse_profile(tomllib.loads(DEFAULT_TOML), source="defaults")


def parse_profile(raw: dict, source: str = "config") -> Profile:
    """Validate a parsed TOML dict. Errors name the file and key so they are easy to fix."""
    todos = raw.get("daily_todos", [])
    if not isinstance(todos, list) or not all(isinstance(t, str) for t in todos):
        raise ConfigError(f"{source}: daily_todos must be a list of strings")

    schedule = {}
    for day, entry in raw.get("schedule", {}).items():
        if day not in WEEKDAYS:
            raise ConfigError(f"{source}: schedule.{day} is not a weekday name")
        if entry.get("kind") not in {"lift", "run", "rest"}:
            raise ConfigError(f"{source}: schedule.{day}.kind must be lift, run or rest")
        exercises = entry.get("exercises", [])
        if not isinstance(exercises, list) or not all(isinstance(e, str) for e in exercises):
            raise ConfigError(f"{source}: schedule.{day}.exercises must be a list of strings")
        schedule[day] = Workout(entry["kind"], entry.get("name", entry["kind"].title()),
                                entry.get("detail", ""), tuple(exercises))

    habits = []
    for key, entry in raw.get("habits", {}).items():
        htype = entry.get("type")
        if htype not in HABIT_TYPES:
            raise ConfigError(f"{source}: habits.{key}.type must be one of {sorted(HABIT_TYPES)}")
        if htype == "auto" and not entry.get("source"):
            raise ConfigError(f"{source}: habits.{key} is type auto but has no source")
        for field_name in ("strava_types", "strava_keywords"):
            value = entry.get(field_name, [])
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ConfigError(f"{source}: habits.{key}.{field_name} must be a list of strings")
        habits.append(Habit(key, htype, entry.get("label", key.replace("_", " ").title()),
                            bool(entry.get("optional", False)), entry.get("source"), entry.get("min"),
                            tuple(entry.get("strava_types", [])),
                            tuple(k.lower() for k in entry.get("strava_keywords", []))))

    goals = raw.get("goals", "")
    if not isinstance(goals, str):
        raise ConfigError(f"{source}: goals must be a string (use triple quotes for markdown)")
    briefing = None
    if "briefing" in raw:
        b = raw["briefing"]
        if not isinstance(b, dict) or not all(isinstance(b.get(k, ""), str) for k in ("about", "model")):
            raise ConfigError(f"{source}: [briefing] takes text values: about, model")
        if not isinstance(b.get("include_calendar", False), bool):
            raise ConfigError(f"{source}: [briefing] include_calendar must be true or false")
        briefing = Briefing(b.get("about", "").strip(), b.get("model") or Briefing.model,
                            b.get("include_calendar", False))
    calendars = raw.get("calendars", ["primary"])
    if not isinstance(calendars, list) or not calendars or not all(
            isinstance(c, str) and c for c in calendars):
        raise ConfigError(f'{source}: calendars must be a list of calendar IDs, like ["primary"]')
    return Profile(todos, schedule, habits, goals.strip("\n"),
                   raw.get("reflections_folder", "Reflections"),
                   tuple(raw.get("activities_hide", [])), briefing, tuple(calendars))
