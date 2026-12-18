import tomllib
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from homebase import briefing
from homebase.config import Settings
from homebase.db import Store
from homebase.demo import seed
from homebase.note import build
from homebase.profile import parse_profile


class FakeClaude:
    def __init__(self, text="Push hard today.", stop="end_turn", error=None):
        self.calls, self.text, self.stop, self.error = [], text, stop, error
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop,
                               content=[SimpleNamespace(type="text", text=self.text)])


TODAY = date.today()
MORNING = datetime.combine(TODAY, datetime.min.time()).replace(hour=8).astimezone()
AFTERNOON = MORNING.replace(hour=14)


def profile(enabled=True):
    from homebase.demo import DEMO_TOML
    extra = '\n[briefing]\nabout = "Training for a sub 20 minute 5K"\n' if enabled else ""
    return parse_profile(tomllib.loads(DEMO_TOML + extra))


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    seed(tmp_path)
    settings = Settings(vault=None, data_dir=tmp_path, whoop_client_id="", whoop_client_secret="")
    return settings, Store(settings.db_path)


def test_writes_once_per_day(env):
    settings, store = env
    claude = FakeClaude()
    first = briefing.ensure(settings, profile(), store, now=MORNING, client=claude)
    assert first.error is None and store.get_briefing(TODAY.isoformat())["text"] == "Push hard today."
    assert briefing.ensure(settings, profile(), store, now=MORNING, client=claude) is None
    assert len(claude.calls) == 1
    call = claude.calls[0]
    assert call["model"] == "claude-haiku-5-5" and "WHOOP" in call["system"]


def test_prompt_uses_real_data(env):
    _, store = env
    text = briefing.context(profile(), store, TODAY)
    assert "sub 20 minute 5K" in text and "Bench 225" in text  # about + goals
    assert "recovery" in text and "Run miles: this week" in text and "Lifting sessions" in text
    assert "not synced yet" not in text  # the demo has last night's sleep


def test_off_without_config_or_key(env, monkeypatch):
    settings, store = env
    claude = FakeClaude()
    assert briefing.ensure(settings, profile(enabled=False), store, now=MORNING, client=claude) is None
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert briefing.ensure(settings, profile(), store, now=MORNING, client=claude) is None
    assert claude.calls == []


def test_waits_for_sleep_until_noon(env):
    settings, store = env
    store.conn.execute("DELETE FROM records WHERE source = 'whoop' AND day = ?", (TODAY.isoformat(),))
    claude = FakeClaude()
    assert briefing.why_not(profile(), store, MORNING) == "waiting for last night's WHOOP data"
    assert briefing.ensure(settings, profile(), store, now=AFTERNOON, client=claude).error is None
    assert "not synced yet" in claude.calls[0]["messages"][0]["content"]


@pytest.mark.parametrize("claude, message", [
    (FakeClaude(stop="refusal"), "declined"),
    (FakeClaude(text=""), "No usable briefing"),
    (FakeClaude(error=RuntimeError("API down")), "API down"),
])
def test_failures_are_recorded_and_not_retried_at_once(env, claude, message):
    settings, store = env
    result = briefing.ensure(settings, profile(), store, now=MORNING, client=claude)
    assert message in result.error and store.get_briefing(TODAY.isoformat()) is None
    soon = datetime.now().astimezone() + timedelta(minutes=5)
    assert briefing.why_not(profile(), store, soon) == \
        "last attempt failed less than 30 minutes ago"


def test_note_shows_briefing_or_a_warning(env):
    _, store = env
    text, _ = build(profile(), store, TODAY, [])
    assert "Daily Briefing" not in text and "briefing failed" not in text
    store.log_run("briefing", "2026-01-01T00:00:00+00:00", 10, 0, "RuntimeError: API down")
    assert "The AI briefing failed" in build(profile(), store, TODAY, [])[0]
    store.set_briefing(TODAY.isoformat(), "Line one.\nLine two.", "claude-haiku-5-5")
    text, _ = build(profile(), store, TODAY, [])
    assert "> [!abstract] 🤖 Daily Briefing\n> Line one.\n> Line two.\n" in text
    assert "briefing failed" not in text
