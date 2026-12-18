"""homebase command line."""

import argparse
import getpass
import sys
from datetime import date, timedelta
from pathlib import Path

from homebase import schedule, sync
from homebase.config import load_settings
from homebase.db import Store
from homebase.importers import import_habit_history
from homebase.note import render
from homebase.profile import ConfigError, config_path, load_profile
from homebase.tokens import TokenStore


def cmd_sync(args) -> int:
    settings = load_settings()
    results = sync.run(settings, args.source or list(sync.SOURCES))
    return 0 if all(r.error is None for r in results) else 1


def cmd_render(args) -> int:
    settings = load_settings()
    if args.sync:
        sync.run(settings, list(sync.SOURCES))
    try:
        warnings = render(settings, load_profile(), Store(settings.db_path))
    except (ConfigError, RuntimeError, OSError) as e:
        print(f"Render failed: {e}", file=sys.stderr)
        return 1
    for w in warnings:
        print(f"warning: {w}")  # stdout, so the Obsidian hook can count them
    print(f"Updated {settings.home_note}")
    return 0


def cmd_schedule(args) -> int:
    if args.action == "install":
        path = schedule.install(args.hours)
        print(f"Installed {path}: homebase sync every {args.hours:g}h and at login")
    else:
        print("Removed" if schedule.uninstall() else "No schedule installed")
    return 0


def cmd_status(args) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    print(f"vault:    {settings.vault or '(not set)'}")
    print(f"database: {settings.db_path}")
    for name in sync.SOURCES:
        token = "stored" if TokenStore().get(name) else "missing"
        print(f"{name}: last success {store.last_success(name) or 'never'}, token {token}")
    return 0


def cmd_set_token(args) -> int:
    # Read from stdin when piped, otherwise prompt without echoing.
    token = sys.stdin.read().strip() if not sys.stdin.isatty() else getpass.getpass("Refresh token: ")
    if not token:
        print("No token given", file=sys.stderr)
        return 1
    TokenStore().set(args.provider, token)
    print(f"Saved {args.provider} refresh token to the keychain")
    return 0


def cmd_config(args) -> int:
    try:
        profile = load_profile()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 1
    src = config_path() if config_path().is_file() else "built-in defaults"
    print(f"config: {src}")
    print("todos:  " + ", ".join(profile.daily_todos))
    for day, w in profile.schedule.items():
        print(f"  {day:<9} {w.kind:<4} {w.name}")
    for h in profile.habits:
        print(f"  habit {h.key:<10} {h.type:<5} {h.label}{' (optional)' if h.optional else ''}")
    return 0


def _parse_day(text: str) -> str:
    if text == "today":
        return date.today().isoformat()
    if text == "yesterday":
        return (date.today() - timedelta(days=1)).isoformat()
    return date.fromisoformat(text).isoformat()


def cmd_log(args) -> int:
    profile, store = load_profile(), Store(load_settings().db_path)
    habit = profile.habit(args.habit)
    if not habit:
        print(f"Unknown habit {args.habit!r}. Known: {[h.key for h in profile.habits]}", file=sys.stderr)
        return 1
    day = _parse_day(args.day)
    current = store.habits_for_day(day).get(habit.key, {})
    if habit.type == "count":
        # "+1" adds to today's count, a bare number sets it
        if args.value.startswith("+"):
            value = (current.get("value") or 0) + int(args.value[1:])
        else:
            value = int(args.value)
        store.set_habit(day, habit.key, value)
    elif habit.type == "text":
        store.set_habit(day, habit.key, None, args.value)
        value = "saved"
    elif habit.type == "check":
        value = 0 if args.value.lower() in ("false", "no", "0") else 1
        store.set_habit(day, habit.key, value)
    else:
        print(f"{habit.key} is filled in automatically from {habit.source}", file=sys.stderr)
        return 1
    print(f"{day} {habit.key} = {value}")
    return 0


def cmd_import_habits(args) -> int:
    written, skipped = import_habit_history(Path(args.path), Store(load_settings().db_path))
    print(f"Imported {written} entries, kept {skipped} existing")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="homebase")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("sync", help="Fetch new data into the local database")
    p.add_argument("--source", action="append", choices=list(sync.SOURCES))
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("render", help="Save what you entered in the note, then write today's note")
    p.add_argument("--sync", action="store_true", help="Fetch new data first")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("schedule", help="Run sync in the background (macOS launchd)")
    p.add_argument("action", choices=["install", "uninstall"])
    p.add_argument("--hours", type=float, default=3, help="Hours between syncs (default 3)")
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("status", help="Show last successful sync per source")
    p.set_defaults(func=cmd_status)

    auth = sub.add_parser("auth", help="Manage API credentials").add_subparsers(dest="auth_cmd", required=True)
    p = auth.add_parser("set-token", help="Store a refresh token in the keychain")
    p.add_argument("provider", choices=list(sync.SOURCES))
    p.set_defaults(func=cmd_set_token)

    p = sub.add_parser("config", help="Validate and show your config")
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("log", help="Log a habit, e.g. homebase log meals +1")
    p.add_argument("habit")
    p.add_argument("value", nargs="?", default="true", help="true/false, a number, +N, or text")
    p.add_argument("--day", default="today", help="today, yesterday or YYYY-MM-DD")
    p.set_defaults(func=cmd_log)

    p = sub.add_parser("import-habits", help="Import an old Habit History.md table")
    p.add_argument("path")
    p.set_defaults(func=cmd_import_habits)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
