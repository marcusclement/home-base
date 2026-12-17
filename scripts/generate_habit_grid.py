#!/usr/bin/env python3
import json, re, sys
from datetime import datetime, timedelta
from pathlib import Path

VAULT = "/Users/marcusclement/Documents/Obsidian Vault"
HISTORY_FILE = f"{VAULT}/Habit History.md"
HB_FILE = f"{VAULT}/Home Base.md"

HABITS = [
    ("📚", "coursework", "Coursework"),
    ("💪", "lift", "Lift"),
    ("🏃", "run", "Run"),
    ("🥗", "eating", "Clean Eating"),
    ("😴", "sleep", "Good Sleep"),
]

# Load existing history
history = {}
try:
    content = Path(HISTORY_FILE).read_text()
    match = re.search(r"```json\n([\s\S]*?)\n```", content)
    if match:
        history = json.loads(match.group(1))
except:
    pass

# Detect yesterday completions from Home Base
yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
patterns = {
    "coursework": r"- \[x\] 20 Daily Practice problems",
    "lift":       r"- \[x\] (🏋️|⚡|💪|🔙|🦵)",
    "run":        r"- \[x\] 🏃",
    "eating":     r"- \[x\] Eat clean",
    "sleep":      r"- \[x\] Good sleep",
}
try:
    hb = Path(HB_FILE).read_text()
    if yesterday not in history:
        history[yesterday] = {}
    for key, pattern in patterns.items():
        if key not in history[yesterday]:
            history[yesterday][key] = bool(re.search(pattern, hb))
except Exception as e:
    print(f"Warning reading Home Base: {e}")

# Save updated history
Path(HISTORY_FILE).write_text(
    f"# Habit History\n\n```json\n{json.dumps(history, indent=2, sort_keys=True)}\n```\n"
)

# Build last 28 days list
today = datetime.now()
days = [(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(27, -1, -1)]

def get_color(key, date_str):
    if date_str not in history or key not in history[date_str]:
        return "⬛"
    if not history[date_str][key]:
        return "🟥"
    streak = 0
    idx = days.index(date_str)
    for d in reversed(days[:idx+1]):
        if history.get(d, {}).get(key):
            streak += 1
        else:
            break
    if streak >= 7:
        return "🟩"
    elif streak >= 4:
        return "🟨"
    else:
        return "🟧"

# Week headers (show date every 7 days)
header_row = ""
for i, d in enumerate(days):
    dt = datetime.strptime(d, "%Y-%m-%d")
    if i % 7 == 0:
        header_row += dt.strftime("%-m/%-d").ljust(2) + " "
    else:
        header_row += "   "

grid_lines = []
grid_lines.append("## 📊 Habit Grid")
grid_lines.append("")
grid_lines.append("> [!abstract] Last 28 Days — ⬛ No data  🟥 Missed  🟧 1-3d streak  🟨 4-6d streak  🟩 7d+ streak")
grid_lines.append(">")

for emoji, key, label in HABITS:
    cells = "".join(get_color(key, d) for d in days)
    grid_lines.append(f"> **{emoji} {label}**: {cells}")
    grid_lines.append(">")

grid_md = "\n".join(grid_lines)
Path(f"{VAULT}/Habit Grid.md").write_text(grid_md + "\n")
print(grid_md)
print("✅ Habit grid generated")
