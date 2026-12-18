"""Made-up data for trying the dashboard without connecting WHOOP or Strava.

Everything goes into a throwaway folder: the real database, vault and Keychain tokens are
never read or written. The data is seeded, so every demo looks the same.
"""

import random
import tomllib
from datetime import date, datetime, time, timedelta
from pathlib import Path

from homebase.db import Store
from homebase.profile import Profile, parse_profile

DEMO_TOML = """
daily_todos = []
goals = "> - [ ] Bench 225 lbs\\n> - [ ] Run a sub 25 minute 5K\\n> - [x] Lift 3 times a week for a month"
activities_hide = ["Walk"]

[schedule]
monday    = { kind = "lift", name = "🏋️ Upper", exercises = ["Bench Press · 3 × 5", "Pull-Ups · 3 × 8", "Overhead Press · 3 × 8"] }
tuesday   = { kind = "lift", name = "🦵 Lower", exercises = ["Back Squat · 3 × 5", "Romanian Deadlift · 3 × 8", "Calf Raises · 3 × 12"] }
wednesday = { kind = "run",  name = "🏃 Easy run" }
thursday  = { kind = "lift", name = "💪 Push", exercises = ["Incline Press · 3 × 8", "Dips · 3 × 10", "Lateral Raises · 3 × 15"] }
friday    = { kind = "lift", name = "🔙 Pull", exercises = ["Barbell Row · 3 × 8", "Lat Pulldown · 3 × 10", "Curls · 3 × 12"] }
saturday  = { kind = "lift", name = "⚡ Legs", exercises = ["Front Squat · 3 × 6", "Leg Curl · 3 × 10", "Box Jumps · 3 × 5"] }
sunday    = { kind = "run",  name = "🏃 Long run" }

[habits]
project  = { type = "check", label = "💻 1 hour project time" }
lift     = { type = "check", label = "💪 Lift", strava_types = ["WeightTraining"] }
run      = { type = "check", label = "🏃 Run", strava_types = ["Run"] }
mobility = { type = "check", label = "🧘 Mobility", optional = true }
meals    = { type = "count", label = "🥗 Whole food meals" }
journal  = { type = "check", label = "📝 Journal" }
sleep    = { type = "auto", source = "whoop", min = 70, label = "😴 Good sleep" }
"""

DAYS = 28


def demo_profile() -> Profile:
    return parse_profile(tomllib.loads(DEMO_TOML), source="demo")


def seed(data_dir: Path, today: date | None = None, briefing: bool = False) -> Path:
    """Fill data_dir with 28 days of made-up habits, sleep and activities. Returns the db path."""
    today = today or date.today()
    rng = random.Random(42)
    profile = demo_profile()
    db_path = data_dir / "homebase.db"
    store = Store(db_path)

    sleeps, recoveries, activities = [], [], []
    for back in range(DAYS - 1, -1, -1):
        day = today - timedelta(days=back)
        d = day.isoformat()
        workout = profile.workout_for(day.weekday())

        # WHOOP: one night ending the morning of `day`
        perf = rng.randint(62, 96)
        in_bed = rng.randint(400, 520) * 60_000
        awake = rng.randint(15, 50) * 60_000
        sid = f"demo-sleep-{d}"
        sleeps.append((sid, d, {
            "id": sid, "nap": False, "end": f"{d}T14:30:00+00:00", "timezone_offset": "-08:00",
            "score": {"sleep_performance_percentage": perf, "stage_summary": {
                "total_in_bed_time_milli": in_bed, "total_awake_time_milli": awake,
                "total_rem_sleep_time_milli": int(in_bed * 0.22),
                "total_slow_wave_sleep_time_milli": int(in_bed * 0.18),
                "total_light_sleep_time_milli": int(in_bed * 0.48),
                "disturbance_count": rng.randint(4, 14)}},
        }))
        recoveries.append((f"demo-cycle-{d}", d, {"sleep_id": sid, "score": {
            "recovery_score": max(20, min(99, perf + rng.randint(-25, 10))),
            "hrv_rmssd_milli": rng.uniform(45, 75), "resting_heart_rate": rng.uniform(50, 58)}}))

        # Habits: mostly consistent, a few misses. Today is left partly done for the demo.
        is_today = back == 0

        def hit(p: float) -> bool:
            return rng.random() < p

        done_workout = not is_today and hit(0.9)
        if done_workout and workout.kind == "lift":
            activities.append(_activity(rng, d, "WeightTraining", f"{workout.name[2:].strip()} day"))
        if done_workout and workout.kind == "run":
            activities.append(_activity(rng, d, "Run", workout.name[2:].strip()))
        if not is_today and hit(0.25):
            activities.append(_activity(rng, d, "Basketball", "Pickup basketball"))

        if workout.kind in ("lift", "run") and not is_today:
            store.set_habit(d, workout.kind, int(done_workout))
        if not is_today:
            store.set_habit(d, "project", int(hit(0.8)))
            store.set_habit(d, "journal", int(hit(0.75)))
            store.set_habit(d, "meals", rng.randint(1, 4))
            if hit(0.3):
                store.set_habit(d, "mobility", 1)
        else:
            store.set_habit(d, "project", 1)
            store.set_habit(d, "meals", 1)
        store.set_habit(d, "sleep", int(perf >= 70))

    store.upsert("whoop", "sleep", sleeps)
    store.upsert("whoop", "recovery", recoveries)
    store.upsert("strava", "activity", activities)
    store.upsert("google", "event", _events(today))
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    for source in ("whoop", "strava", "google"):
        store.log_run(source, started, 800, 0, None)
    if briefing:
        recovery = recoveries[-1][2]["score"]["recovery_score"]
        store.set_briefing(today.isoformat(), demo_briefing(recovery, workout.name), "demo")
    return db_path


def demo_briefing(recovery: int, workout: str) -> str:
    """Fixed text for the demo's briefing card, so the demo never calls the API."""
    workout = workout[2:].strip() if not workout[0].isalnum() else workout
    if recovery >= 67:
        zone, push = "green", "it's a good day to push intensity"
    elif recovery >= 34:
        zone, push = "yellow", "train as planned but keep a rep or two in reserve"
    else:
        zone, push = "red", "keep it light and focus on recovery"
    return (f"Recovery is {recovery}%, in WHOOP's {zone} zone, so {push}. "
            f"Today is {workout}; fit it in before pickup basketball at 6 PM, since back to "
            "back sessions will cut into tomorrow's recovery. Your lifting streak is solid, "
            "but runs have slipped this week, so protect Sunday's run.")


DEMO_WEEK = [  # (days from today, start, end, title, location); None times = all day
    (0, "09:00", "09:15", "Team standup", ""),
    (0, "11:00", "12:00", "Design review", "Room 4B"),
    (0, "15:30", "16:00", "Dentist", ""),
    (0, "18:00", "19:30", "Pickup basketball", "Rec center"),
    (1, "10:00", "11:00", "1:1 with manager", ""),
    (1, None, None, "Mom's birthday", ""),
    (2, "13:00", "14:00", "Lunch with Sam", "Cafe Lune"),
]


def _events(today: date) -> list[tuple[str, str, dict]]:
    tz = datetime.now().astimezone().tzinfo
    rows = []
    for i, (offset, start, end, title, where) in enumerate(DEMO_WEEK):
        day = today + timedelta(days=offset)
        if start is None:
            begin, finish, all_day = day.isoformat(), (day + timedelta(days=1)).isoformat(), True
        else:
            begin = datetime.combine(day, time.fromisoformat(start), tz).isoformat()
            finish = datetime.combine(day, time.fromisoformat(end), tz).isoformat()
            all_day = False
        rows.append((f"demo:{i}", day.isoformat(), {"calendar": "primary", "title": title,
                     "start": begin, "end": finish, "all_day": all_day, "location": where}))
    return rows


def _activity(rng: random.Random, day: str, sport: str, name: str) -> tuple[str, str, dict]:
    aid = f"demo-{sport}-{day}"
    hour = rng.randint(6, 18)
    if sport == "Run":
        miles = round(rng.uniform(2.5, 6.5), 2)
        moving = int(miles * rng.uniform(470, 560))  # 7:50 to 9:20 per mile
        distance = miles * 1609.344
    else:
        moving, distance = rng.randint(45, 80) * 60, 0
    return aid, day, {"id": aid, "sport_type": sport, "name": name, "distance": distance,
                      "moving_time": moving, "start_date_local": f"{day}T{hour:02d}:15:00",
                      "start_date": f"{day}T{hour + 8 if hour < 16 else 23:02d}:15:00Z"}
