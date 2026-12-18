"""Check off habits from synced activities.

Runs only for activities seen for the first time, so if you uncheck a habit in the
note afterwards, the next sync or render does not check it again.
"""

from homebase.db import Store
from homebase.profile import Habit, Profile


def matches(habit: Habit, activity: dict) -> bool:
    if activity.get("sport_type") in habit.strava_types:
        return True
    name = (activity.get("name") or "").lower()
    return any(k in name for k in habit.strava_keywords)


def apply_strava(profile: Profile, store: Store, new_rows: list[tuple[str, str, dict]]) -> int:
    """new_rows: (id, day, activity) not previously stored. Returns habits checked."""
    checked = 0
    for _, day, activity in new_rows:
        for h in profile.habits:
            if h.type != "check" or not matches(h, activity):
                continue
            if store.habits_for_day(day).get(h.key, {}).get("value") != 1:
                store.set_habit(day, h.key, 1)
                checked += 1
    return checked
