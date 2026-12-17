from pathlib import Path

import pytest

from homebase.db import Store
from homebase.importers import import_habit_history, parse_habit_history
from homebase.profile import ConfigError, load_profile, parse_profile

EXAMPLES = Path(__file__).parent.parent / "examples"

HISTORY = """# Habit History

| Date | 📚 Coursework | 💪 Lift | 🏃 Run | 🧘 Mobility |
| --- | --- | --- | --- | --- |
| 2026-05-12 | false | true | true | false |
| 2026-05-13 | true | false | maybe | true |
"""


@pytest.mark.parametrize("name", ["marcus.toml", "config.example.toml"])
def test_example_configs_load(name):
    profile = load_profile(EXAMPLES / name)
    assert profile.habits


def test_marcus_schedule():
    profile = load_profile(EXAMPLES / "marcus.toml")
    assert profile.workout_for(0).name.endswith("Upper")
    assert profile.workout_for(2).kind == "run"
    assert profile.habit("mobility").optional
    assert profile.habit("meals").type == "count"


def test_unscheduled_day_is_rest():
    assert parse_profile({}).workout_for(3).kind == "rest"


@pytest.mark.parametrize("raw, message", [
    ({"habits": {"x": {"type": "bogus"}}}, "habits.x.type"),
    ({"habits": {"x": {"type": "auto"}}}, "no source"),
    ({"schedule": {"funday": {"kind": "lift"}}}, "schedule.funday"),
    ({"daily_todos": "not a list"}, "daily_todos"),
])
def test_bad_config_names_the_key(raw, message):
    with pytest.raises(ConfigError, match=message):
        parse_profile(raw)


def test_parse_history_uses_header_and_skips_bad_cells():
    days = parse_habit_history(HISTORY)
    assert days["2026-05-12"] == {"coursework": False, "lift": True, "run": True, "mobility": False}
    assert "run" not in days["2026-05-13"]  # "maybe" is ignored, not guessed


def test_import_is_idempotent_and_keeps_newer_entries(tmp_path):
    path = tmp_path / "Habit History.md"
    path.write_text(HISTORY)
    store = Store(tmp_path / "t.db")
    store.set_habit("2026-05-12", "lift", 0)  # logged in the new app, must survive
    assert import_habit_history(path, store) == (6, 1)
    assert import_habit_history(path, store) == (0, 7)
    assert store.habits_for_day("2026-05-12")["lift"]["value"] == 0


def test_count_and_text_habits(tmp_path):
    store = Store(tmp_path / "t.db")
    store.set_habit("2026-12-17", "meals", 3)
    store.set_habit("2026-12-17", "reflection", None, "Good day")
    day = store.habits_for_day("2026-12-17")
    assert day["meals"]["value"] == 3 and day["reflection"]["text"] == "Good day"
