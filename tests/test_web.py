import tomllib
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from homebase.config import Settings
from homebase.db import Store
from homebase.profile import parse_profile
from homebase.web.app import create_app

PROFILE = parse_profile(tomllib.loads("""
goals = "> - [ ] Bench 275\\n> - [x] Run a 5K"
[schedule]
monday = { kind = "lift", name = "Upper", exercises = ["Press · 2 × 5"] }
[habits]
lift    = { type = "check" }
meals   = { type = "count" }
journal = { type = "text" }
sleep   = { type = "auto", source = "whoop", min = 70 }
"""))
TODAY = date.today().isoformat()


@pytest.fixture
def client(tmp_path):
    settings = Settings(vault=None, data_dir=tmp_path, whoop_client_id="", whoop_client_secret="")
    app = create_app(settings, profile_loader=lambda: PROFILE, render_note=False)
    return TestClient(app, base_url="http://127.0.0.1"), Store(settings.db_path)


def test_dashboard_shape(client):
    c, _ = client
    data = c.get("/api/dashboard").json()
    assert data["day"]["day"] == TODAY
    assert [h["key"] for h in data["day"]["habits"]] == ["lift", "meals", "journal", "sleep"]
    assert len(data["grid"][0]["cells"]) == 28
    assert data["goals"] == [{"text": "Bench 275", "done": False}, {"text": "Run a 5K", "done": True}]
    assert data["whoop"] == {"error": None, "sleep": None}


def test_check_count_and_text(client):
    c, store = client
    assert c.post("/api/habits/lift", json={"day": TODAY, "value": 1}).status_code == 200
    for _ in range(3):
        c.post("/api/habits/meals", json={"day": TODAY, "delta": 1})
    c.post("/api/habits/meals", json={"day": TODAY, "delta": -1})
    c.post("/api/habits/journal", json={"day": TODAY, "text": "  wrote by hand  "})
    day = store.habits_for_day(TODAY)
    assert day["lift"]["value"] == 1 and day["meals"]["value"] == 2
    assert day["journal"]["text"] == "wrote by hand"


@pytest.mark.parametrize("key, body, message", [
    ("nope", {"value": 1}, "Unknown habit"),
    ("lift", {"value": 5}, "0 or 1"),
    ("meals", {"delta": -1}, "below 0"),
    ("sleep", {"value": 1}, "automatically"),
])
def test_bad_updates_are_rejected(client, key, body, message):
    c, _ = client
    res = c.post(f"/api/habits/{key}", json={"day": TODAY, **body})
    assert res.status_code == 400 and message in res.json()["detail"]


def test_future_day_rejected(client):
    c, _ = client
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert c.post("/api/habits/lift", json={"day": tomorrow, "value": 1}).status_code == 400
    assert c.get(f"/api/dashboard?day={tomorrow}").status_code == 400


def test_past_day_can_be_edited(client):
    c, _ = client
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    c.post("/api/habits/lift", json={"day": yesterday, "value": 1})
    assert c.get(f"/api/dashboard?day={yesterday}").json()["day"]["habits"][0]["value"] == 1


def test_non_json_writes_blocked(client):
    # A cross-site HTML form can only send form or text bodies, never JSON without a preflight
    c, _ = client
    res = c.post("/api/habits/lift", content="value=1", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert res.status_code == 415


def test_foreign_host_blocked(client):
    # DNS rebinding: a malicious domain pointed at 127.0.0.1 still sends its own Host header
    c, _ = client
    assert c.get("/api/dashboard", headers={"Host": "evil.example"}).status_code == 400


def test_page_served(client):
    c, _ = client
    assert "Home Base" in c.get("/").text
    assert c.get("/static/app.js").status_code == 200


def test_demo_data_fills_the_dashboard(tmp_path):
    from homebase.demo import demo_profile, seed

    seed(tmp_path, briefing=True)
    settings = Settings(vault=None, data_dir=tmp_path, whoop_client_id="", whoop_client_secret="")
    c = TestClient(create_app(settings, profile_loader=demo_profile, render_note=False, demo=True),
                   base_url="http://127.0.0.1")
    data = c.get("/api/dashboard").json()
    assert data["whoop"]["sleep"]["performance"] > 0
    assert data["activities"] and len(data["grid"]) == 7
    assert any(c["state"] == "done" for h in data["grid"] for c in h["cells"])
    assert "WHOOP's" in data["briefing"]["text"] and data["calendar"]
    assert c.post("/api/sync", json={}).json()["results"] == []  # demo never syncs


def test_partner_logos_are_served_and_page_revalidates(client):
    c, _ = client
    for name in ("whoop-wordmark-white", "whoop-wordmark-black", "powered-by-strava-orange",
                 "powered-by-strava-white"):
        r = c.get(f"/static/brand/{name}.svg")
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg")
    assert c.get("/").headers["cache-control"] == "no-cache"


def test_past_day_shows_that_nights_sleep(tmp_path):
    from homebase.demo import demo_profile, seed

    seed(tmp_path)
    settings = Settings(vault=None, data_dir=tmp_path, whoop_client_id="", whoop_client_secret="")
    c = TestClient(create_app(settings, profile_loader=demo_profile, render_note=False, demo=True),
                   base_url="http://127.0.0.1")
    today = date.today()
    seen = {}
    for back in range(3):
        day = (today - timedelta(days=back)).isoformat()
        sleep = c.get("/api/dashboard", params={"day": day}).json()["whoop"]["sleep"]
        assert sleep["day"] == day
        seen[day] = sleep["performance"]
    assert len(set(seen.values())) > 1  # different nights, not today's night three times

    store = Store(tmp_path / "homebase.db")
    with store.conn:
        store.conn.execute("DELETE FROM records WHERE kind = 'sleep' AND day = ?",
                           ((today - timedelta(days=1)).isoformat(),))
    yesterday = (today - timedelta(days=1)).isoformat()
    assert c.get("/api/dashboard", params={"day": yesterday}).json()["whoop"]["sleep"] is None
