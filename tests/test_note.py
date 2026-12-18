import tomllib
from datetime import date

import pytest

from homebase.config import Settings
from homebase.dashboard import streak
from homebase.db import Store
from homebase.note import build, harvest, merge, render
from homebase.profile import parse_profile

# A fixed test profile, so editing a personal config never breaks the tests
PROFILE = parse_profile(tomllib.loads("""
[schedule]
wednesday = { kind = "run", name = "🏃 Run" }
thursday  = { kind = "lift", name = "💪 Push", exercises = ["Incline Smith Press · 2 × 6-8", "Pec Deck · 2 × 6-8"] }

[habits]
project    = { type = "check", label = "💻 1 hour project time" }
lift       = { type = "check", label = "💪 Lift" }
run        = { type = "check", label = "🏃 Run" }
mobility   = { type = "check", label = "🧘 Mobility", optional = true }
meals      = { type = "count", label = "🥗 Whole food meals" }
reflection = { type = "text",  label = "📝 Reflection" }
"""))
THU = date(2026, 12, 17)  # Thursday: push day
WED = date(2026, 12, 16)  # Wednesday: run day


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


@pytest.fixture
def settings(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    return Settings(vault=vault, data_dir=tmp_path, whoop_client_id="", whoop_client_secret="")


def edit(text: str, old: str, new: str) -> str:
    assert old in text, f"{old!r} not in note"
    return text.replace(old, new, 1)


def test_build_shows_workout_counter_and_reflection(store):
    text, shown = build(PROFILE, store, THU, [])
    assert "homebase_day: 2026-12-17" in text
    assert "- [ ] **💪 Push** %%hb:lift%%\n>     - Incline Smith Press · 2 × 6-8" in text
    assert "🏃 Run *(optional)* %%hb:run%%" in text  # not a run day
    assert "> - 🥗 Whole food meals: **0**\n>     - [ ] 1 %%hb-count:meals%%\n" in text  # one spare box
    assert "%%hb:reflection:start%%" in text
    assert shown["meals"] == (0, None)


def test_round_trip_saves_obsidian_edits(store):
    text, shown = build(PROFILE, store, THU, [])
    store.set_rendered(THU.isoformat(), shown)
    text = edit(text, "- [ ] 💻 1 hour project time %%hb:project%%", "- [x] 💻 1 hour project time %%hb:project%%")
    text = edit(text, "- [ ] 1 %%hb-count:meals%%", "- [x] 1 %%hb-count:meals%%")
    text = edit(text, "%%hb:reflection:start%%\n", "%%hb:reflection:start%%\nGood lift.\nSlept late.\n")

    assert merge(harvest(text), PROFILE, store) == []
    day = store.habits_for_day(THU.isoformat())
    assert day["project"]["value"] == 1
    assert day["meals"]["value"] == 1
    assert day["reflection"]["text"] == "Good lift.\nSlept late."


def test_unchanged_note_does_not_overwrite_cli_edits(store):
    text, shown = build(PROFILE, store, THU, [])
    store.set_rendered(THU.isoformat(), shown)
    store.set_habit(THU.isoformat(), "meals", 3)  # logged from CLI after the render
    merge(harvest(text), PROFILE, store)  # note still says 0
    assert store.habits_for_day(THU.isoformat())["meals"]["value"] == 3


def test_counter_always_has_one_spare_box(store):
    store.set_habit(THU.isoformat(), "meals", 3)
    text, shown = build(PROFILE, store, THU, [])
    assert text.count("- [x]") == 3 and text.count("%%hb-count:meals%%") == 4
    assert harvest(text).counts["meals"] == 3
    # Check the spare and uncheck one: still 3, and merge sees no change
    text = edit(text, "- [ ] 4 %%hb-count", "- [x] 4 %%hb-count")
    text = edit(text, "- [x] 1 %%hb-count", "- [ ] 1 %%hb-count")
    store.set_rendered(THU.isoformat(), shown)
    merge(harvest(text), PROFILE, store)
    assert store.habits_for_day(THU.isoformat())["meals"]["value"] == 3


def test_note_without_day_is_not_harvested(store):
    assert harvest("# Old note\n- [x] 💻 project %%hb:project%%").day is None
    assert merge(harvest("- [x] x %%hb:project%%"), PROFILE, store) == []
    assert harvest("homebase_day: 2026-13-45\n").day is None


def test_render_new_day_finalizes_yesterday_and_writes_reflection(store, settings):
    render(settings, PROFILE, store, today=WED)
    note = settings.home_note
    text = edit(note.read_text(), "%%hb:reflection:start%%\n", "%%hb:reflection:start%%\nRan 5 miles.\n")
    text = edit(text, "- [ ] **🏃 Run** %%hb:run%%", "- [x] **🏃 Run** %%hb:run%%")
    note.write_text(text)

    render(settings, PROFILE, store, today=THU)

    wed = store.habits_for_day(WED.isoformat())
    assert wed["run"]["value"] == 1
    assert wed["project"]["value"] == 0  # required, unchecked -> missed
    assert "lift" not in wed  # not a lift day, so not a miss
    assert "mobility" not in wed  # optional, never a miss
    assert "Ran 5 miles." in (settings.vault / "Reflections" / "2026-12-16.md").read_text()
    assert "homebase_day: 2026-12-17" in note.read_text()
    assert "Ran 5 miles." not in note.read_text()  # today's reflection section starts empty


def test_render_twice_same_day_is_stable(store, settings):
    render(settings, PROFILE, store, today=THU)
    first = settings.home_note.read_text()
    render(settings, PROFILE, store, today=THU)
    assert settings.home_note.read_text() == first


@pytest.mark.parametrize("cells, expected, n", [
    ("ddd", [True] * 3, 3),
    ("dmd", [True] * 3, 1),
    ("ddn", [True] * 3, 2),  # today not done yet does not break it
    ("dnd", [True, False, True], 2),  # unscheduled day is skipped
    ("dndd", [True, True, True, True], 2),  # scheduled day with no data ends it
])
def test_streak(cells, expected, n):
    states = {"d": "done", "m": "missed", "n": "none"}
    assert streak([states[c] for c in cells], expected) == n


def test_saved_note_edit_is_not_applied_twice(store):
    """Obsidian edit saved, then +1 from the web app, then a re-render: must keep the +1."""
    text, shown = build(PROFILE, store, THU, [])
    store.set_rendered(THU.isoformat(), shown)
    text = edit(text, "- [ ] 1 %%hb-count:meals%%", "- [x] 1 %%hb-count:meals%%")
    merge(harvest(text), PROFILE, store)  # save_edits: meals = 1 from the note
    store.set_habit(THU.isoformat(), "meals", 2)  # web app +1
    merge(harvest(text), PROFILE, store)  # the re-render reads the same, unchanged note
    assert store.habits_for_day(THU.isoformat())["meals"]["value"] == 2
