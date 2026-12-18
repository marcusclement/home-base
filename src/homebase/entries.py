"""Change a habit entry, with the same rules for the CLI and the web app."""

from datetime import date, timedelta

from homebase.db import Store
from homebase.profile import Profile

MAX_PAST_DAYS = 365
MAX_TEXT = 10_000


class EntryError(ValueError):
    pass


def update(profile: Profile, store: Store, key: str, day: date, *, value: int | None = None,
           delta: int | None = None, text: str | None = None) -> dict:
    """Set a check (value 0/1), a count (value or delta) or a text habit. Returns the new entry."""
    habit = profile.habit(key)
    if not habit:
        raise EntryError(f"Unknown habit {key!r}")
    if day > date.today():
        raise EntryError("Cannot log a future day")
    if day < date.today() - timedelta(days=MAX_PAST_DAYS):
        raise EntryError(f"Cannot log more than {MAX_PAST_DAYS} days back")
    d = day.isoformat()

    if habit.type == "check":
        if value not in (0, 1):
            raise EntryError("A check habit takes value 0 or 1")
        store.set_habit(d, key, value)
    elif habit.type == "count":
        current = store.habits_for_day(d).get(key, {}).get("value") or 0
        if delta is not None:
            value = current + delta
        if value is None or value < 0:
            raise EntryError("A count habit takes a value or delta, and cannot go below 0")
        store.set_habit(d, key, value)
    elif habit.type == "text":
        if text is None or len(text) > MAX_TEXT:
            raise EntryError(f"A text habit takes text up to {MAX_TEXT} characters")
        store.set_habit(d, key, None, text.strip() or None)
    else:
        raise EntryError(f"{habit.label} is filled in automatically from {habit.source}")
    return store.habits_for_day(d).get(key, {})
