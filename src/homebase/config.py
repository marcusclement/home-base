"""Settings loaded from environment variables and an optional .env file.

Lookup order for .env: $HOMEBASE_ENV_FILE, ./.env, ~/.config/homebase/.env.
Real environment variables always win over values in the file.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

CONFIG_DIR = Path.home() / ".config" / "homebase"
DATA_DIR = Path(os.environ.get("HOMEBASE_DATA_DIR", Path.home() / ".local" / "share" / "homebase"))


def _load_env_file() -> None:
    candidates = [os.environ.get("HOMEBASE_ENV_FILE"), Path.cwd() / ".env", CONFIG_DIR / ".env"]
    for path in candidates:
        if path and Path(path).is_file():
            load_dotenv(path, override=False)
            return


@dataclass(frozen=True)
class Settings:
    vault: Path | None
    data_dir: Path
    whoop_client_id: str
    whoop_client_secret: str
    strava_client_id: str = ""
    strava_client_secret: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""

    @property
    def db_path(self) -> Path:
        return self.data_dir / "homebase.db"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "logs" / "sync.jsonl"

    @property
    def home_note(self) -> Path | None:
        name = os.environ.get("HOMEBASE_NOTE", "Home Base.md")
        return self.vault / name if self.vault else None


def load_settings() -> Settings:
    _load_env_file()
    vault = os.environ.get("HOMEBASE_VAULT")
    return Settings(
        vault=Path(vault).expanduser() if vault else None,
        data_dir=DATA_DIR,
        whoop_client_id=os.environ.get("WHOOP_CLIENT_ID", ""),
        whoop_client_secret=os.environ.get("WHOOP_CLIENT_SECRET", ""),
        strava_client_id=os.environ.get("STRAVA_CLIENT_ID", ""),
        strava_client_secret=os.environ.get("STRAVA_CLIENT_SECRET", ""),
        google_client_id=os.environ.get("GOOGLE_CLIENT_ID", ""),
        google_client_secret=os.environ.get("GOOGLE_CLIENT_SECRET", ""),
    )
