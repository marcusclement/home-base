import json
import tomllib
from datetime import date, timedelta

import anyio
import pytest
from mcp.client import Client

from homebase.config import Settings
from homebase.db import Store
from homebase.mcp_server import build_server
from homebase.profile import parse_profile

PROFILE = parse_profile(tomllib.loads("""
goals = "> - [ ] Bench 275"
[habits]
lift  = { type = "check" }
meals = { type = "count" }
sleep = { type = "auto", source = "whoop", min = 70 }
"""))
TODAY = date.today().isoformat()


@pytest.fixture
def env(tmp_path):
    settings = Settings(vault=None, data_dir=tmp_path, whoop_client_id="", whoop_client_secret="")
    server = build_server(settings, profile_loader=lambda: PROFILE, render_note=False)

    async def _call(name, args):
        async with Client(server) as client:  # a real MCP session, in memory
            return await client.call_tool(name, args)

    def call(name, **args):
        result = anyio.run(_call, name, args)
        if result.is_error:
            return True, result.content[0].text
        data = result.structured_content
        if data is None:  # plain dict returns come back as JSON text
            return False, json.loads(result.content[0].text)
        return False, data["result"] if set(data) == {"result"} else data

    return server, call, Store(settings.db_path), tmp_path


def test_tools_are_listed_with_read_and_write_hints(env):
    server, *_ = env
    tools = {t.name: t for t in anyio.run(server.list_tools)}
    assert set(tools) == {"get_today", "get_habit_history", "get_recent_activities",
                          "get_sleep_trend", "get_calendar", "log_habit", "sync_now"}
    for name in ("get_today", "get_habit_history", "get_recent_activities", "get_sleep_trend"):
        assert tools[name].annotations.read_only_hint is True
    for name in ("log_habit", "sync_now"):
        assert tools[name].annotations.read_only_hint is False


def test_get_today(env):
    _, call, _, _ = env
    err, data = call("get_today")
    assert not err
    assert data["day"]["day"] == TODAY
    assert [h["key"] for h in data["day"]["habits"]] == ["lift", "meals", "sleep"]
    assert data["goals"] == [{"text": "Bench 275", "done": False}]


def test_log_habit_check_and_count(env):
    _, call, store, _ = env
    assert call("log_habit", habit="lift", value=1)[1]["entry"]["value"] == 1
    call("log_habit", habit="meals", delta=1)
    assert call("log_habit", habit="meals", delta=1)[1]["entry"]["value"] == 2
    assert store.habits_for_day(TODAY)["meals"]["value"] == 2
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    call("log_habit", habit="lift", value=1, day="yesterday")
    assert store.habits_for_day(yesterday)["lift"]["value"] == 1


@pytest.mark.parametrize("args, message", [
    ({"habit": "nope", "value": 1}, "Unknown habit"),
    ({"habit": "lift", "value": 5}, "value 0 or 1"),
    ({"habit": "sleep", "value": 1}, "automatically"),
    ({"habit": "lift", "value": 1, "day": "2999-01-01"}, "future"),
    ({"habit": "lift", "value": 1, "day": "someday"}, "YYYY-MM-DD"),
])
def test_log_habit_rejects_bad_input(env, args, message):
    _, call, store, _ = env
    err, text = call("log_habit", **args)
    assert err and message in text
    assert store.habits_for_day(TODAY) == {}


def test_range_limits(env):
    _, call, _, _ = env
    assert call("get_sleep_trend", days=0)[0]
    assert call("get_recent_activities", days=91)[0]
    assert call("get_sleep_trend", days=14) == (False, [])


def test_sleep_trend_joins_recovery(env):
    _, call, store, _ = env
    sleep = {"id": "s1", "nap": False, "score": {"sleep_performance_percentage": 85,
             "stage_summary": {"total_in_bed_time_milli": 8 * 3_600_000,
                               "total_awake_time_milli": 3_600_000}}}
    store.upsert("whoop", "sleep", [("s1", TODAY, sleep)])
    store.upsert("whoop", "recovery", [("c1", TODAY, {"sleep_id": "s1", "score": {
        "recovery_score": 66, "hrv_rmssd_milli": 51.27, "resting_heart_rate": 52.4}})])
    assert call("get_sleep_trend", days=7)[1] == [{"day": TODAY, "performance": 85, "asleep_h": 7.0,
                                                  "recovery": 66, "hrv": 51.3, "rhr": 52}]


def test_calls_are_logged(env):
    _, call, _, tmp = env
    call("get_today")
    call("log_habit", habit="nope", value=1)
    lines = [json.loads(x) for x in (tmp / "logs" / "mcp.jsonl").read_text().splitlines()]
    assert [(x["tool"], x["ok"]) for x in lines] == [("get_today", True), ("log_habit", False)]
    assert lines[1]["args"]["habit"] == "nope"


def test_get_today_can_look_ahead(env):
    _, call, _, _ = env
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert call("get_today", day="tomorrow")[1]["day"]["day"] == tomorrow
    assert call("get_today", day=(date.today() + timedelta(days=15)).isoformat())[0]


def test_log_habit_description_lists_keys(env):
    server, *_ = env
    tools = {t.name: t for t in anyio.run(server.list_tools)}
    doc = tools["log_habit"].description
    assert "- lift (check)" in doc and "- meals (count)" in doc
    assert "sleep" not in doc  # auto habits can't be logged


def test_calendar_tools(env):
    _, call, store, _ = env
    failed, text = call("get_calendar")
    assert failed and "homebase auth google" in text
    _, today = call("get_today")
    assert today["events"] is None  # not connected
    start = f"{TODAY}T09:00:00-08:00"
    store.upsert("google", "event", [("primary:1", TODAY, {
        "calendar": "primary", "title": "Standup", "start": start, "end": f"{TODAY}T09:15:00-08:00",
        "all_day": False, "location": ""})])
    store.log_run("google", start, 10, 1, None)
    _, days = call("get_calendar", days=3)
    assert len(days) == 3 and days[0]["day"] == TODAY and days[0]["events"][0]["title"] == "Standup"
    _, today = call("get_today")
    assert [e["title"] for e in today["events"]] == ["Standup"]
    failed, text = call("get_calendar", days=9)
    assert failed and "between 1 and 8" in text
