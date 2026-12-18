"""Write actions shared by the web app and the MCP server.

Both follow the same order: save unsaved edits from the Obsidian note, apply the change,
then re-render the note so every view agrees.
"""

from datetime import date

from homebase import entries, sync
from homebase.config import Settings
from homebase.db import Store
from homebase.note import render, save_edits
from homebase.profile import Profile


def _render(settings: Settings, profile: Profile, store: Store) -> dict:
    try:
        render(settings, profile, store)
        return {"ok": True}
    except Exception as e:  # noqa: BLE001 - reported to the caller, never fatal
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def log_habit(settings: Settings, profile: Profile, store: Store, key: str, day: date, *,
              value: int | None = None, delta: int | None = None, text: str | None = None,
              render_note: bool = True) -> dict:
    """Raises entries.EntryError for a bad update. Returns the entry and the note result."""
    if render_note:
        # So "+1 meal" adds to what was checked in Obsidian instead of being overwritten by it
        try:
            save_edits(settings, profile, store)
        except Exception:  # noqa: BLE001, S110 - the re-render below reports note problems
            pass
    entry = entries.update(profile, store, key, day, value=value, delta=delta, text=text)
    note = _render(settings, profile, store) if render_note else {"ok": True, "skipped": True}
    return {"entry": entry, "note": note}


def sync_now(settings: Settings, profile: Profile, store: Store, sources: list[str],
             render_note: bool = True) -> dict:
    results = sync.run(settings, sources)
    note = _render(settings, profile, store) if render_note else {"ok": True, "skipped": True}
    return {"results": [r.__dict__ for r in results], "note": note}
