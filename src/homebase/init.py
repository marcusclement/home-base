"""`homebase init`: first-time setup for a new vault.

Writes ~/.config/homebase/.env (vault path, API app credentials; readable only by you) and a
starter config.toml, adds the Obsidian startup template to the vault, then offers to log in
to WHOOP and Strava. Running it again keeps what's already set unless you change it.
"""

import getpass
import os
import shlex
import shutil
import sys
from collections.abc import Callable
from importlib import resources
from pathlib import Path

from dotenv import dotenv_values, set_key

from homebase import oauth

TEMPLATE_NAME = "Home Base startup.md"

APP_HELP = {
    "whoop": "Create an app at https://developer-dashboard.whoop.com with the scopes read:sleep,\n"
             "read:recovery and read:cycles, and add this redirect URL:",
    "strava": "Create an app at https://www.strava.com/settings/api and set its\n"
              "Authorization Callback Domain to 127.0.0.1. The redirect URL used is:",
    "google": "In Google Cloud Console, enable the Google Calendar API and create an OAuth\n"
              "client of type Desktop app. Set the app to In production, or Google signs you\n"
              "out every 7 days. Publishing needs a home page and privacy policy link on the\n"
              "Branding page; this repo and its PRIVACY.md work. Desktop clients accept this\n"
              "redirect without registering it:",
}
ENV_KEYS = {"whoop": ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET"),
            "strava": ("STRAVA_CLIENT_ID", "STRAVA_CLIENT_SECRET"),
            "google": ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")}


def _yes(ask: Callable[[str], str], question: str, default: bool = True) -> bool:
    answer = ask(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not answer else answer.startswith("y")


def _packaged(name: str) -> str:
    return resources.files("homebase").joinpath("files", name).read_text()


def _env_file(config_dir: Path) -> Path:
    config_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(config_dir, 0o700)
    path = config_dir / ".env"
    if not path.exists():
        path.touch()
    os.chmod(path, 0o600)
    return path


def ask_vault(ask, given: str | None) -> Path | None:
    raw = given or ask("Path to your Obsidian vault: ").strip()
    vault = Path(raw.strip("'\"")).expanduser().resolve() if raw else None
    if not vault or not vault.is_dir():
        print(f"Not a folder: {raw or '(empty)'}", file=sys.stderr)
        return None
    if not (vault / ".obsidian").is_dir() and not _yes(
            ask, f"{vault} has no .obsidian folder. Use it anyway?", default=False):
        return None
    return vault


def ask_credentials(ask, ask_secret, env_path: Path, key: str, port: int) -> bool:
    """Ask for one provider's app credentials. Returns True if both are set afterwards."""
    id_key, secret_key = ENV_KEYS[key]
    current = dotenv_values(env_path)
    name = oauth.PROVIDERS[key].name
    print(f"\n{name}: {APP_HELP[key]}\n  {oauth.redirect_uri(port)}")
    hint = " (Enter keeps the current one)" if current.get(id_key) else " (Enter to skip)"
    client_id = ask(f"{name} client ID{hint}: ").strip()
    if client_id:
        set_key(env_path, id_key, client_id)
        secret = ask_secret(f"{name} client secret (hidden): ").strip()
        if secret:
            set_key(env_path, secret_key, secret)
    current = dotenv_values(env_path)
    return bool(current.get(id_key) and current.get(secret_key))


def ask_briefing(ask, ask_secret, env_path: Path, config: Path) -> None:
    """Opt in to the AI daily briefing, which sends a daily data summary to Anthropic."""
    if "\n[briefing]" in "\n" + config.read_text():
        return
    print("\nOptional: an AI daily briefing, a short coaching paragraph each morning written by\n"
          "Claude. It sends a summary of your sleep, workouts and habits to the Anthropic API.")
    if not _yes(ask, "Turn it on?", default=False):
        return
    if not dotenv_values(env_path).get("ANTHROPIC_API_KEY"):
        key = ask_secret("Anthropic API key (hidden, from console.anthropic.com): ").strip()
        if not key:
            print("No key given, so the briefing stays off.")
            return
        set_key(env_path, "ANTHROPIC_API_KEY", key)
    with config.open("a") as f:
        f.write('\n[briefing]\nabout = ""  # optional: your training focus, for context\n')
    print("Briefing on. It is written once a day after the first sync with last night's sleep.")


def run_init(config_dir: Path, *, vault_arg: str | None = None, port: int = oauth.DEFAULT_PORT,
             ask: Callable[[str], str] = input, ask_secret: Callable[[str], str] = getpass.getpass,
             login: Callable = oauth.login) -> int:
    print("Home Base setup. Press Ctrl+C to stop at any time.\n")
    vault = ask_vault(ask, vault_arg)
    if not vault:
        return 1
    env_path = _env_file(config_dir)
    set_key(env_path, "HOMEBASE_VAULT", str(vault))
    print(f"Saved settings to {env_path} (readable only by you)")

    config = config_dir / "config.toml"
    if config.exists():
        print(f"Kept your existing {config}")
    else:
        config.write_text(_packaged("starter_config.toml"))
        print(f"Wrote a starter config to {config}. Edit it to set your schedule and habits.")

    template = vault / "Templates" / TEMPLATE_NAME
    if template.exists():
        print(f"Kept the existing startup template at {template}")
    elif _yes(ask, f"Add the Obsidian startup template to {template.parent}?"):
        template.parent.mkdir(exist_ok=True)
        template.write_text(_packaged(TEMPLATE_NAME))
        print(f"Added {template}")

    for key in oauth.PROVIDERS:
        if not ask_credentials(ask, ask_secret, env_path, key, port):
            continue
        name = oauth.PROVIDERS[key].name
        if _yes(ask, f"Log in to {name} now?"):
            values = dotenv_values(env_path)
            id_key, secret_key = ENV_KEYS[key]
            try:
                login(key, values[id_key], values[secret_key], port=port)
                print(f"Connected {name}. The refresh token is in your Keychain.")
            except oauth.OAuthError as e:
                print(f"{name} login failed: {e}\nRun `homebase auth {key}` to try again.",
                      file=sys.stderr)

    ask_briefing(ask, ask_secret, env_path, config)

    exe = shlex.quote(shutil.which("homebase") or str(Path(sys.argv[0]).resolve()))
    print(f"""
Almost done. In Obsidian:
  1. Install the Templater community plugin.
  2. Templater settings: turn on "Enable user system command functions" and add one named
     homebase_render with the command:  {exe} render --sync
  3. Templater settings: under "Startup templates", add Templates/{TEMPLATE_NAME}

Then run:
  homebase sync && homebase render     # first note
  homebase schedule install            # background sync every 3 hours (macOS)
  homebase serve --open                # web dashboard""")
    return 0
