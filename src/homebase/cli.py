"""homebase command line."""

import argparse
import getpass
import sys

from homebase import sync
from homebase.config import load_settings
from homebase.db import Store
from homebase.tokens import TokenStore


def cmd_sync(args) -> int:
    settings = load_settings()
    results = sync.run(settings, args.source or list(sync.SOURCES))
    return 0 if all(r.error is None for r in results) else 1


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="homebase")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("sync", help="Fetch new data and update the vault note")
    p.add_argument("--source", action="append", choices=list(sync.SOURCES))
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("status", help="Show last successful sync per source")
    p.set_defaults(func=cmd_status)

    auth = sub.add_parser("auth", help="Manage API credentials").add_subparsers(dest="auth_cmd", required=True)
    p = auth.add_parser("set-token", help="Store a refresh token in the keychain")
    p.add_argument("provider", choices=list(sync.SOURCES))
    p.set_defaults(func=cmd_set_token)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
