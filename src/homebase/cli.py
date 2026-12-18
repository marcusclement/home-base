"""homebase command line."""

import argparse
import getpass
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from homebase import entries, oauth, schedule, sync
from homebase.config import load_settings
from homebase.db import Store
from homebase.importers import import_habit_history
from homebase.note import render, save_edits
from homebase.profile import ConfigError, config_path, load_profile
from homebase.tokens import TokenStore


def cmd_sync(args) -> int:
    settings = load_settings()
    results = sync.run(settings, args.source or sync.configured(settings))
    return 0 if all(r.error is None for r in results) else 1


def cmd_render(args) -> int:
    settings = load_settings()
    # --save-only, or HOMEBASE_RENDER_MODE=save from the Obsidian hook (Templater passes
    # function arguments as environment variables): save note edits, do not rewrite it.
    save_only = args.save_only or os.environ.get("HOMEBASE_RENDER_MODE") == "save"
    if args.sync and not save_only:
        sync.run(settings, sync.configured(settings))
    try:
        if save_only:
            warnings = save_edits(settings, load_profile(), Store(settings.db_path))
        else:
            warnings = render(settings, load_profile(), Store(settings.db_path))
    except (ConfigError, RuntimeError, OSError) as e:
        print(f"Render failed: {e}", file=sys.stderr)
        return 1
    for w in warnings:
        print(f"warning: {w}")  # stdout, so the Obsidian hook can count them
    print(f"{'Saved edits from' if save_only else 'Updated'} {settings.home_note}")
    return 0


def cmd_schedule(args) -> int:
    if args.action == "install":
        path = schedule.install(args.hours)
        print(f"Installed {path}: homebase sync every {args.hours:g}h and at login")
    else:
        print("Removed" if schedule.uninstall() else "No schedule installed")
    return 0


def cmd_serve(args) -> int:
    import uvicorn  # imported here so other commands start fast

    from homebase.web.app import create_app

    url = f"http://127.0.0.1:{args.port}"
    print(f"Home Base running at {url} (Ctrl+C to stop)")
    if args.open:
        import threading
        import webbrowser
        threading.Timer(1.0, webbrowser.open, [url]).start()
    # 127.0.0.1 only: the dashboard has no login, so it must not be reachable from the network
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def cmd_demo(args) -> int:
    import tempfile

    import uvicorn

    from homebase.config import Settings
    from homebase.demo import demo_profile, seed
    from homebase.web.app import create_app

    data_dir = Path(tempfile.mkdtemp(prefix="homebase-demo-"))
    seed(data_dir, briefing=True)
    settings = Settings(vault=None, data_dir=data_dir, whoop_client_id="", whoop_client_secret="")
    app = create_app(settings, profile_loader=demo_profile, render_note=False, demo=True)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Demo with made-up data at {url} (Ctrl+C to stop). Data: {data_dir}")
    if args.open:
        import threading
        import webbrowser
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def cmd_mcp(args) -> int:
    from homebase.mcp_server import main as run_mcp  # imported here so other commands start fast

    run_mcp()  # stdio: stdout belongs to the MCP protocol, so nothing else may print
    return 0


def cmd_status(args) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    print(f"vault:    {settings.vault or '(not set)'}")
    print(f"database: {settings.db_path}")
    for name in sync.SOURCES:
        token = "stored" if TokenStore().get(name) else "missing"
        print(f"{name}: last success {store.last_success(name) or 'never'}, token {token}")
    from datetime import date

    from homebase import briefing
    from homebase.profile import ConfigError, load_profile

    try:
        reason = briefing.why_not(load_profile(), store, datetime.now().astimezone())
    except ConfigError as e:
        reason = f"config error: {e}"
    done = store.get_briefing(date.today().isoformat())
    print(f"briefing: {'written today' if done else reason or 'due on the next sync'}")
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


def cmd_login(args) -> int:
    from homebase import oauth

    settings = load_settings()
    creds = {"whoop": (settings.whoop_client_id, settings.whoop_client_secret),
             "strava": (settings.strava_client_id, settings.strava_client_secret),
             "google": (settings.google_client_id, settings.google_client_secret)}[args.provider]
    try:
        oauth.login(args.provider, *creds, port=args.port)
    except oauth.OAuthError as e:
        print(f"Login failed: {e}", file=sys.stderr)
        return 1
    print(f"Connected {oauth.PROVIDERS[args.provider].name}. The refresh token is in your Keychain.")
    return 0


def cmd_brief(args) -> int:
    from datetime import date

    from homebase import briefing
    from homebase.db import Store
    from homebase.profile import load_profile

    settings, profile = load_settings(), load_profile()
    store = Store(settings.db_path)
    if args.refresh:
        reason = briefing.why_not(profile, store, datetime.now().astimezone(), force=True)
        if reason:
            print(f"Can't write a briefing: {reason}", file=sys.stderr)
            return 1
        result = briefing.ensure(settings, profile, store, force=True)
        if result and result.error:
            print(f"Briefing failed: {result.error}", file=sys.stderr)
            return 1
    today = store.get_briefing(date.today().isoformat())
    if today:
        print(today["text"])
        return 0
    last = store.last_run("briefing")
    reason = briefing.why_not(profile, store, datetime.now().astimezone())
    if last and not last["ok"]:
        print(f"Last attempt failed at {last['started_at']}: {last['error']}", file=sys.stderr)
    print(f"No briefing yet today: {reason or 'it will be written on the next sync'}")
    return 0


def cmd_init(args) -> int:
    from homebase.config import CONFIG_DIR
    from homebase.init import run_init

    try:
        return run_init(CONFIG_DIR, vault_arg=args.vault, port=args.port)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Run homebase init again to pick up where you left off.")
        return 1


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
    kwargs: dict = {}
    if habit and habit.type == "count":
        # "+1" adds to the day's count, a bare number sets it
        if args.value.startswith(("+", "-")):
            kwargs["delta"] = int(args.value)
        else:
            kwargs["value"] = int(args.value)
    elif habit and habit.type == "text":
        kwargs["text"] = args.value
    else:
        kwargs["value"] = 0 if args.value.lower() in ("false", "no", "0") else 1
    try:
        entry = entries.update(profile, store, args.habit, date.fromisoformat(_parse_day(args.day)), **kwargs)
    except entries.EntryError as e:
        known = [h.key for h in profile.habits]
        print(f"{e}. Habits: {known}", file=sys.stderr)
        return 1
    print(f"{_parse_day(args.day)} {args.habit} = {entry.get('text') or entry.get('value')}")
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
    p.add_argument("--save-only", action="store_true", help="Save note edits without rewriting the note")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("schedule", help="Run sync in the background (macOS launchd)")
    p.add_argument("action", choices=["install", "uninstall"])
    p.add_argument("--hours", type=float, default=3, help="Hours between syncs (default 3)")
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("serve", help="Run the web dashboard on localhost")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="Open it in your browser")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("demo", help="Try the dashboard with made-up data (touches nothing real)")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--open", action="store_true", help="Open it in your browser")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("mcp", help="Run the MCP server over stdio (for Claude Code / Desktop)")
    p.set_defaults(func=cmd_mcp)

    p = sub.add_parser("status", help="Show last successful sync per source")
    p.set_defaults(func=cmd_status)

    auth = sub.add_parser("auth", help="Manage API credentials").add_subparsers(dest="auth_cmd", required=True)
    for provider in oauth.PROVIDERS:
        p = auth.add_parser(provider, help=f"Log in to {provider.title()} in your browser")
        p.add_argument("--port", type=int, default=8723, help="Local port for the login redirect")
        p.set_defaults(func=cmd_login, provider=provider)

    p = sub.add_parser("brief", help="Show today's AI briefing")
    p.add_argument("--refresh", action="store_true", help="Write it again now")
    p.set_defaults(func=cmd_brief)

    p = sub.add_parser("init", help="First-time setup: vault, config and logins")
    p.add_argument("--vault", help="Path to your Obsidian vault (asked if left out)")
    p.add_argument("--port", type=int, default=8723, help="Local port for the login redirect")
    p.set_defaults(func=cmd_init)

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
