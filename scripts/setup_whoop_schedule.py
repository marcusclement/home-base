#!/usr/bin/env python3
import os
import subprocess

# Runs every 5 minutes via launchd. whoop_sync.sh exits immediately if it already
# ran today (checked via /tmp/whoop_last_run), so real work only happens once per
# day — on the first check after you wake your Mac.

plist_content = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.marcusclement.whoopsync</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>/Users/marcusclement/Documents/Obsidian Vault/whoop_sync.sh</string>
    </array>
    <key>StartInterval</key>
    <integer>300</integer>
    <key>RunAtLoad</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/tmp/whoop_sync.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/whoop_sync_error.log</string>
</dict>
</plist>"""

plist_path = os.path.expanduser("~/Library/LaunchAgents/com.marcusclement.whoopsync.plist")

# Write plist file
with open(plist_path, "w") as f:
    f.write(plist_content)
print(f"✅ Plist written to {plist_path}")

# Unload if already loaded
subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", plist_path],
               capture_output=True)

# Load it
result = subprocess.run(
    ["launchctl", "bootstrap", f"gui/{os.getuid()}", plist_path],
    capture_output=True, text=True
)

if result.returncode == 0:
    print("✅ WHOOP sync active — runs on Mac wake (checks every 5 min, syncs once per day)")
else:
    print(f"❌ Bootstrap failed: {result.stderr}")
    # Fallback: try cron
    print("Trying cron fallback...")
    cron_line = '*/5 * * * * /bin/bash "/Users/marcusclement/Documents/Obsidian Vault/whoop_sync.sh"\n'
    result2 = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    existing = result2.stdout if result2.returncode == 0 else ""
    if cron_line not in existing:
        new_cron = existing + cron_line
        proc = subprocess.run(["crontab", "-"], input=new_cron, text=True, capture_output=True)
        if proc.returncode == 0:
            print("✅ Cron fallback set (every 5 min)")
        else:
            print(f"❌ Cron also failed: {proc.stderr}")
    else:
        print("✅ Cron job already exists")
