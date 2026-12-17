#!/usr/bin/env python3
"""
Usage: python3 log_habit.py <date> <habit> <true|false>

Habits: coursework, lift, run, eating, sleep
Date:   YYYY-MM-DD or 'yesterday'

Examples:
  python3 log_habit.py yesterday run true
  python3 log_habit.py 2026-04-08 lift false
  python3 log_habit.py yesterday eating true
"""
import json, re, sys
from datetime import datetime, timedelta
from pathlib import Path

HISTORY_FILE = "/Users/marcusclement/Documents/Obsidian Vault/Habit History.md"
VALID_HABITS = ["coursework", "lift", "run", "eating", "sleep"]

if len(sys.argv) != 4:
    print(__doc__)
    sys.exit(1)

date_arg, habit, value = sys.argv[1], sys.argv[2], sys.argv[3]

if date_arg == "yesterday":
    date_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
elif date_arg == "today":
    date_str = datetime.now().strftime("%Y-%m-%d")
else:
    date_str = date_arg

if habit not in VALID_HABITS:
    print(f"❌ Invalid habit. Choose from: {', '.join(VALID_HABITS)}")
    sys.exit(1)

val = value.lower() in ("true", "yes", "1")

history = {}
try:
    raw = Path(HISTORY_FILE).read_text()
    m = re.search(r"```json\n([\s\S]*?)\n```", raw)
    if m:
        history = json.loads(m.group(1))
except:
    pass

if date_str not in history:
    history[date_str] = {}
history[date_str][habit] = val

Path(HISTORY_FILE).write_text(
    f"# Habit History\n\n```json\n{json.dumps(history, indent=2, sort_keys=True)}\n```\n"
)
print(f"✅ {habit} = {val} logged for {date_str}")
