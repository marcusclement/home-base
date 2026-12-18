"""Background sync on macOS via a launchd agent.

The job only runs `homebase sync` (APIs -> SQLite), never the vault render, so it
needs no Full Disk Access. RunAtLoad plus a fixed interval means it also catches up
shortly after the Mac wakes or you log in.
"""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

from homebase.config import DATA_DIR

LABEL = "com.homebase.sync"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _domain() -> str:
    return f"gui/{os.getuid()}"


def install(interval_hours: float) -> Path:
    if sys.platform != "darwin":
        raise RuntimeError("homebase schedule uses launchd, so it only works on macOS for now")
    exe = Path(sys.argv[0]).resolve()  # the homebase entry point that is running now
    logs = DATA_DIR / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": LABEL,
        "ProgramArguments": [str(exe), "sync"],
        "StartInterval": int(interval_hours * 3600),
        "RunAtLoad": True,
        "StandardOutPath": str(logs / "launchd.out.log"),
        "StandardErrorPath": str(logs / "launchd.err.log"),
    }
    uninstall()  # replace any previous version cleanly
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with PLIST.open("wb") as f:
        plistlib.dump(plist, f)
    subprocess.run(["launchctl", "bootstrap", _domain(), str(PLIST)], check=True)
    return PLIST


def uninstall() -> bool:
    if not PLIST.exists():
        return False
    # check=False: the job may already be unloaded, which is fine
    subprocess.run(["launchctl", "bootout", _domain(), str(PLIST)], check=False, capture_output=True)
    PLIST.unlink()
    return True
