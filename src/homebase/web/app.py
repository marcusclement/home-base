"""Local web dashboard: a JSON API plus one static page.

Runs on 127.0.0.1 only. Two guards stop other websites from driving it through your
browser: the Host header must be localhost (blocks DNS rebinding), and writes must be
JSON (a plain cross-site form cannot send that without a CORS preflight, which we never
allow).

Every change also re-renders (see actions.py) the Obsidian note (best effort), so both views stay in step.
"""

from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from homebase import actions, dashboard, entries, sync
from homebase.config import Settings, load_settings
from homebase.db import Store
from homebase.profile import ConfigError, load_profile

STATIC = Path(__file__).parent / "static"


class HabitUpdate(BaseModel):
    day: date
    value: int | None = None
    delta: int | None = None
    text: str | None = None


def create_app(settings: Settings | None = None, profile_loader=load_profile,
               render_note: bool = True, demo: bool = False) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="Home Base", docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def json_writes_only(request: Request, call_next):
        if request.method == "POST" and request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"detail": "Writes must be application/json"}, status_code=415)
        return await call_next(request)

    @app.middleware("http")
    async def revalidate_static(request: Request, call_next):
        # The page and its files change with each release: make browsers check instead of
        # showing a stale cached copy
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    def store() -> Store:
        # One connection per request: sqlite3 connections should not be shared across threads
        return Store(settings.db_path)

    def profile():
        try:
            return profile_loader()
        except ConfigError as e:
            raise HTTPException(500, f"Config error: {e}") from e

    @app.get("/api/dashboard")
    def get_dashboard(day: date | None = None) -> dict:
        p, s, today = profile(), store(), date.today()
        day = day or today
        if day > today:
            raise HTTPException(400, "Cannot show a future day")
        return {
            "today": today.isoformat(),
            "day": dashboard.day_view(p, s, day),
            "whoop": dashboard.whoop_summary(s, day if day < today else None),
            "activities": dashboard.activities(p, s, today),
            "grid": dashboard.grid(p, s, today),
            "goals": dashboard.goals(p),
            "briefing": s.get_briefing(day.isoformat()),
            "calendar": dashboard.events_for(s, day) if dashboard.calendar_connected(s) else None,
            "syncs": dashboard.last_syncs(
                s, sync.configured(settings) + (["briefing"] if p.briefing else [])),
        }

    @app.post("/api/habits/{key}")
    def update_habit(key: str, body: HabitUpdate) -> dict:
        try:
            return actions.log_habit(settings, profile(), store(), key, body.day, value=body.value,
                                     delta=body.delta, text=body.text, render_note=render_note)
        except entries.EntryError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/sync")
    def run_sync() -> dict:
        if demo:  # never reach the real APIs or Keychain tokens from demo data
            return {"results": [], "note": {"ok": True, "skipped": True}}
        return actions.sync_now(settings, profile(), store(), sync.configured(settings), render_note)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
