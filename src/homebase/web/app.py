"""Local web dashboard: a JSON API plus one static page.

Runs on 127.0.0.1 only. Two guards stop other websites from driving it through your
browser: the Host header must be localhost (blocks DNS rebinding), and writes must be
JSON (a plain cross-site form cannot send that without a CORS preflight, which we never
allow).

Every change also re-renders the Obsidian note (best effort), so both views stay in step.
"""

from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from homebase import dashboard, entries, sync
from homebase.config import Settings, load_settings
from homebase.db import Store
from homebase.note import render, save_edits
from homebase.profile import ConfigError, load_profile

STATIC = Path(__file__).parent / "static"


class HabitUpdate(BaseModel):
    day: date
    value: int | None = None
    delta: int | None = None
    text: str | None = None


def create_app(settings: Settings | None = None, profile_loader=load_profile,
               render_note: bool = True) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="Home Base", docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def json_writes_only(request: Request, call_next):
        if request.method == "POST" and request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"detail": "Writes must be application/json"}, status_code=415)
        return await call_next(request)

    def store() -> Store:
        # One connection per request: sqlite3 connections should not be shared across threads
        return Store(settings.db_path)

    def profile():
        try:
            return profile_loader()
        except ConfigError as e:
            raise HTTPException(500, f"Config error: {e}") from e

    def sync_note() -> dict:
        if not render_note:
            return {"ok": True, "skipped": True}
        try:
            render(settings, profile(), store())
            return {"ok": True}
        except Exception as e:  # noqa: BLE001 - reported to the page, never fatal
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    @app.get("/api/dashboard")
    def get_dashboard(day: date | None = None) -> dict:
        p, s, today = profile(), store(), date.today()
        day = day or today
        if day > today:
            raise HTTPException(400, "Cannot show a future day")
        return {
            "today": today.isoformat(),
            "day": dashboard.day_view(p, s, day),
            "whoop": dashboard.whoop_summary(s),
            "activities": dashboard.activities(p, s, today),
            "grid": dashboard.grid(p, s, today),
            "goals": dashboard.goals(p),
            "syncs": dashboard.last_syncs(s, list(sync.SOURCES)),
        }

    @app.post("/api/habits/{key}")
    def update_habit(key: str, body: HabitUpdate) -> dict:
        # Pick up unsaved edits from the note first, so "+1 meal" adds to what you
        # checked in Obsidian instead of being overwritten by it on the re-render.
        if render_note:
            try:
                save_edits(settings, profile(), store())
            except Exception:  # noqa: BLE001, S110 - the re-render below reports note problems
                pass
        try:
            entry = entries.update(profile(), store(), key, body.day,
                                   value=body.value, delta=body.delta, text=body.text)
        except entries.EntryError as e:
            raise HTTPException(400, str(e)) from e
        return {"entry": entry, "note": sync_note()}

    @app.post("/api/sync")
    def run_sync() -> dict:
        results = sync.run(settings, list(sync.SOURCES))
        return {"results": [r.__dict__ for r in results], "note": sync_note()}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
