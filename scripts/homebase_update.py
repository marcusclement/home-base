import json, re, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

VAULT = "/Users/marcusclement/Documents/Obsidian Vault"
HB_FILE = VAULT + "/Home Base.md"
HISTORY_FILE = VAULT + "/Habit History.md"

today = datetime.now()
date_label = today.strftime("%A, %B %-d, %Y")
day = today.weekday()  # 0=Mon 1=Tue 2=Wed 3=Thu 4=Fri 5=Sat 6=Sun

LIFT_DAYS = {0, 1, 3, 4, 5}  # Mon Tue Thu Fri Sat
LIFT_REST = {2, 6}            # Wed Sun — no penalty

workout_map = {
    0: ["> - [ ] 🏋️ **Upper** — Incline Smith Press · Lat Pulldown · Chest Supported Row · Lat Raises · Incline DB Curls"],
    1: ["> - [ ] 🦵 **Legs** — Trap Bar Deadlift · Box Jumps · Split Squat Jumps · Explosive Calf Raises · Abs"],
    2: ["> - 🌿 Rest Day — full recovery"],
    3: ["> - [ ] 💪 **Push** — Flat DB/Machine Press · Pec Deck · Shoulder Press · Tricep Ext. · Rope Pushdowns"],
    4: ["> - [ ] 🔙 **Pull** — Weighted Pull-Ups · T-Bar Row · Rear Delt Fly · Hammer Curls · Preacher Curls"],
    5: ["> - [ ] 🦵 **Legs** — Hack Squat · RDL · Leg Extension · Hamstring Curl · Standing Calf Raises",
        "> - 💡 Keep intensity moderate — long run tomorrow"],
    6: ["> - 🌿 Rest Day — full recovery"],
}
workout_lines = "\n".join(workout_map.get(day, ["> - 🌿 Rest Day"]))

# ---- NRC 18-Week Marathon Plan ----
NRC_PLAN = {
    18: [("Recovery","Ten Minute Run","10:00 Recovery Run"),
         ("Speed","First Speed Run","Intervals: 5:00 Warm Up, 8 x 1:00 5K Pace, 1:00 Recovery Between Intervals"),
         ("Recovery","Two Mile Run","3.2K/2 Mile Recovery Run"),
         ("Recovery","7 Minute Run","7:00 Recovery Run"),
         ("Long","Five Mile Run","8K/5 Mile Run")],
    17: [("Recovery","12 Minute Run","12:00 Recovery Run"),
         ("Recovery","One Mile Run","1.6K/1 Mile Recovery Run"),
         ("Recovery","5K Run","5K/3.1 Mile Recovery Run"),
         ("Speed","Next Speed Run","Intervals: 5:00 WU, 1:00 5K/2:00 10K/1:00 5K, 2x0:45 Mile, 2:00 10K, 1:00 5K, 0:45 Mile, 0:30 Best, 0:15 Best Pace"),
         ("Long","10K Run","10K/6.2 Mile Run")],
    16: [("Recovery","15 Minute Run","15:00 Recovery Run"),
         ("Recovery","Another 5K Run","5K/3.1 Mile Recovery Run"),
         ("Speed","One Hard Two Easy","Fartlek: 5:00 WU, 21:00 alternating 1:00 hard / 2:00 easy"),
         ("Recovery","Easy Run","25:00 Recovery Run"),
         ("Long","Seven Mile Run","11.25K/7 Mile Run")],
    15: [("Recovery","Go 20 with Bill Nye","20:00 Recovery Run"),
         ("Recovery","Run with Headspace","30:00 Recovery Run"),
         ("Speed","Runner Up","Hill Workout: 5:00 WU, 45s 10K Effort / 15s Best Effort x5"),
         ("Recovery","A Hot Run","35:00 Recovery Run"),
         ("Long","Another 10K Run","10K/6.2 Mile Run")],
    14: [("Recovery","Lunch Run","25:00 Recovery Run"),
         ("Recovery","Running Towards Your Goal with Headspace","40:00 Recovery Run"),
         ("Speed","Speedurance","Intervals: 7:00 WU, 3x2:00 5K Pace, 10:00 Tempo Run, 3x2:00 5K Pace"),
         ("Recovery","A Rainy Run","45:00 Recovery Run"),
         ("Long","Eight Mile Run","13K/8 Mile Run")],
    13: [("Recovery","Just A Run","30:00 Recovery Run"),
         ("Recovery","Recovery Run with Headspace","35:00 Recovery Run"),
         ("Speed","Stronger Faster","Intervals: 5:00 WU, 3:00 5K Pace, 4x0:30 Mile Pace, series x3"),
         ("Recovery","A Cold Run","45:00 Recovery Run"),
         ("Long","Ten Mile Run","16K/10 Mile Run")],
    12: [("Recovery","Just Another Run","35:00 Recovery Run"),
         ("Recovery","Morning Run with Headspace","30:00 Recovery Run"),
         ("Speed","Tempo Run with Paula Radcliffe","Tempo: 7:00 WU, 20:00 Tempo Run"),
         ("Recovery","Running in the Dark","48:00 Recovery Run"),
         ("Long","15K Run","15K/9.32 Mile Run")],
    11: [("Recovery","Suckcess Run","35:00 Recovery Run"),
         ("Recovery","End of the Day Run with Headspace","25:00 Recovery Run"),
         ("Speed","Triple 7's","Intervals: 5:00 WU, 3x7:00 5K Pace, 2:30 recovery between intervals"),
         ("Recovery","Run with Shy","7K/4.3 Mile Recovery Run"),
         ("Long","20K Run","20K/12.4 Mile Run")],
    10: [("Recovery","Run with Shalane","45:00 Recovery Run"),
         ("Recovery","Running on Empty with Headspace","32:00 Recovery Run"),
         ("Speed","Tempo Run with Emily Infeld","Tempo: 7:00 WU, 25:00 Tempo Run"),
         ("Recovery","Fuel the Run with Shalane","33:00 Recovery Run"),
         ("Long","Half Marathon Run","21.1K/13.1 Miles")],
    9: [("Recovery","Mindful Miles","50:00 Recovery Run"),
        ("Recovery","Mindful Meters","60:00 Recovery Run"),
        ("Speed","5x5x10K Pace","Intervals: 5:00 WU, 5x5:00 10K Pace, 2:00 recovery between intervals"),
        ("Recovery","Run for Life","33:00 Recovery Run"),
        ("Long","Two Hour Run","120:00 Run")],
    8: [("Recovery","Run with Paula Radcliffe","40:00 Recovery Run"),
        ("Recovery","Recovery Run with Headspace","35:00 Recovery Run"),
        ("Speed","Out Strong Back Fast","Tempo: 5:00 WU, 23:00 Tempo Run (12:00 out strong, 11:00 back progressively faster)"),
        ("Recovery","Run with Lopez Lomong #1","30:00 Recovery Run"),
        ("Long","Long Run","22-26K/14-16 Mile Run")],
    7: [("Recovery","Run with Eliud","60:00 Recovery Run"),
        ("Recovery","New Morning Run with Headspace","30:00 Recovery Run"),
        ("Speed","Hill Hillier Hilliest","Hill Workout: 5:00 WU, 1:00 10K/0:45 5K/0:30 Mile Effort, series x3"),
        ("Recovery","Run with Lopez Lomong #2","30:00 Recovery Run"),
        ("Long","Long Run","26-29K/16-18 Mile Run")],
    6: [("Recovery","Run with Joanie","65:00 Recovery Run"),
        ("Recovery","Breaking Through Barriers with Headspace","31:00 Recovery Run"),
        ("Speed","Long and Strong and Fast","Intervals: 5:00 WU, 8:00 10K/4:00 5K/2:00 Mile Pace, series x3"),
        ("Recovery","Run with Lopez Lomong #3","30:00 Recovery Run"),
        ("Long","90 Minute Run","90:00 Run")],
    5: [("Recovery","Run Long with Evan Jager","75:00 Recovery Run"),
        ("Recovery","Not Motivated Run with Headspace","25:00 Recovery Run"),
        ("Speed","Two Hard One Easy","Fartlek: 5:00 WU, 21:00 alternating 2:00 hard / 1:00 easy"),
        ("Recovery","I Need A Win Run","30:00 Recovery Run"),
        ("Long","Long Run","29-35K/18-22 Mile Run")],
    4: [("Recovery","Thank You Run","45:00 Recovery Run"),
        ("Recovery","Whole Run with Headspace","45:00 Recovery Run"),
        ("Speed","Power Pyramid","Intervals: 5:00 WU, 1:00 Mile/5:00 5K/10:00 10K/5:00 5K/1:00 Mile Pace"),
        ("Recovery","Don't Wanna Run Run","25:00 Recovery Run"),
        ("Long","Long Run","24-26K/15-16 Mile Run")],
    3: [("Recovery","Run Long with Joanie","80:00 Recovery Run"),
        ("Recovery","Stress Free Run with Headspace","25:00 Recovery Run"),
        ("Speed","8K Tempo Run","Tempo: 2K WU, 8K Tempo Run, 2K Cool Down"),
        ("Recovery","30 Minute Head Starts","30:00 Recovery Run"),
        ("Long","Long Run","19-23K/12-14 Mile Run")],
    2: [("Recovery","Another Thank You Run","45:00 Recovery Run"),
        ("Recovery","Four Mile Run","6.5K/4.0 Mile Recovery Run"),
        ("Speed","In Control","Intervals: 6:00 WU, 1:00 Mile/3:00 5K/5:00 10K/7:00 Recovery Pace"),
        ("Recovery","One Hour Run","60:00 Recovery Run"),
        ("Long","Another Ten Mile Run","16K/10 Mile Run")],
    1: [("Recovery","5K Head Starts","5K/3.1 Mile Recovery Run"),
        ("Recovery","Big Day Run with Headspace","25:00 Recovery Run"),
        ("Speed","Bring It Down","Tempo: 5:00 WU, 5:00 Recovery/4:00 10K/3:00 5K/2:00 Mile/1:00 Best Pace — 15:00 Progression Tempo"),
        ("Recovery","Another Mile Run","1.6K/1 Mile Run"),
        ("Long","THE RACE","42.2K/26.2 Miles")],
}

NRC_ANCHOR_MONDAY = datetime(2026, 9, 7)   # Monday of the "11 Weeks To Go" week
NRC_START_WEEKS_TO_GO = 11
_nrc_week_offset = (today - NRC_ANCHOR_MONDAY).days // 7
nrc_week_to_go = NRC_START_WEEKS_TO_GO - _nrc_week_offset
_nrc_race_date = NRC_ANCHOR_MONDAY + timedelta(weeks=NRC_START_WEEKS_TO_GO, days=6)
nrc_race_date_label = _nrc_race_date.strftime("%B %-d, %Y")
nrc_runs = NRC_PLAN.get(nrc_week_to_go)

# WHOOP
sleep_perf = 0
recovery = 0
hrv = 0
rhr = 0
asleep_ms = 0
rem_ms = 0
deep_ms = 0
light_ms = 0
data_date = today.strftime("%Y-%m-%d")
is_stale = False
try:
    sleep = json.load(open("/tmp/whoop_sleep.json")).get("records", [{}])[0]
    score = sleep.get("score", {})
    summary = score.get("stage_summary", {})
    sleep_perf   = score.get("sleep_performance_percentage", 0)
    total_ms     = summary.get("total_in_bed_time_milli", 0)
    awake_ms     = summary.get("total_awake_time_milli", 0)
    asleep_ms    = total_ms - awake_ms
    rem_ms       = summary.get("total_rem_sleep_time_milli", 0)
    deep_ms      = summary.get("total_slow_wave_sleep_time_milli", 0)
    light_ms     = summary.get("total_light_sleep_time_milli", 0)
    disturbances = summary.get("disturbance_count", 0)
    rec       = json.load(open("/tmp/whoop_recovery.json")).get("records", [{}])[0]
    rec_score = rec.get("score", {})
    recovery  = rec_score.get("recovery_score", 0)
    hrv       = rec_score.get("hrv_rmssd_milli", 0)
    rhr       = rec_score.get("resting_heart_rate", 0)
    rec_created = rec.get("created_at", "")
    data_date   = rec_created[:10] if rec_created else today.strftime("%Y-%m-%d")
    is_stale    = data_date != today.strftime("%Y-%m-%d")
    def fmt(ms):
        h = ms // 3600000
        m = (ms % 3600000) // 60000
        return f"{h}h {m}m" if h > 0 else f"{m}m"
    se  = "🟢" if sleep_perf >= 85 else "🟡" if sleep_perf >= 70 else "🔴"
    re_ = "🟢" if recovery >= 67   else "🟡" if recovery >= 34  else "🔴"
    sleep_table = f"""| Metric | Value |
| --- | --- |
| 😴 **Sleep Score** | {se} {sleep_perf}% |
| 💚 **Recovery** | {re_} {recovery}% |
| 🕐 **Time Asleep** | {fmt(asleep_ms)} |
| 🌀 **REM** | {fmt(rem_ms)} |
| 🔵 **Deep** | {fmt(deep_ms)} |
| ⚪ **Light** | {fmt(light_ms)} |
| 💓 **HRV** | {round(hrv, 1)} ms |
| ❤️ **Resting HR** | {round(rhr)} bpm |
| 🌙 **Disturbances** | {disturbances} |"""
except Exception as e:
    sleep_table = f"> [!warning] WHOOP sync failed: {e}"

sleep_checked = sleep_perf >= 70
sleep_goal_check = "x" if sleep_checked else " "
lift_goal_line = "> \t- [ ] 💪 Heavy lift" if day in LIFT_DAYS else ""

yesterday = (today - timedelta(days=1)).strftime("%Y-%m-%d")

# ---- Strava ----
run_section = ""
basketball_section = ""
strava_run_detected = False
strava_lift_detected = False
strava_mobility_detected = False

def fmt_time(seconds):
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"

def act_date(a):
    return (a.get("start_date_local") or a.get("start_local", ""))[:10]

try:
    activities = json.load(open("/tmp/strava_activities.json"))

    # Yesterday's activity auto-detection
    yest_acts = [a for a in activities if act_date(a) == yesterday]
    strava_run_detected      = any(a.get("sport_type") == "Run" and a.get("distance", 0) > 0 for a in yest_acts)
    strava_lift_detected     = any(a.get("sport_type") == "WeightTraining" for a in yest_acts)
    strava_mobility_detected = any(
        a.get("sport_type") == "Yoga" or
        "mobility" in a.get("name", "").lower() or
        "yoga" in a.get("name", "").lower()
        for a in yest_acts
    )

    # Most recent run
    run = next((a for a in activities if a.get("sport_type") == "Run" and a.get("distance", 0) > 0), None)
    if run:
        dist_m   = run.get("distance", 0) or run.get("summary", {}).get("distance", 0)
        dist_km  = dist_m / 1000
        dist_mi  = dist_m / 1609.344
        moving_s = run.get("moving_time", 0) or run.get("summary", {}).get("moving_time", 0)
        elev_m   = run.get("total_elevation_gain", 0) or run.get("summary", {}).get("elevation_gain", 0)
        elev_ft  = elev_m * 3.28084
        avg_hr   = run.get("average_heartrate")
        pr_count = run.get("pr_count", 0) or run.get("summary", {}).get("pr_count", 0)
        calories = run.get("calories") or run.get("summary", {}).get("total_calories")
        run_name = run.get("name", "Run")
        run_date = act_date(run)

        pace_s_per_mi = moving_s / dist_mi if dist_mi > 0 else 0
        pace_min = int(pace_s_per_mi // 60)
        pace_sec = int(pace_s_per_mi % 60)

        rows = [
            f"| 📍 **Distance** | {dist_mi:.2f} mi ({dist_km:.1f} km) |",
            f"| ⏱️ **Moving Time** | {fmt_time(moving_s)} |",
            f"| 🏃 **Avg Pace** | {pace_min}:{pace_sec:02d} /mi |",
            f"| ⬆️ **Elevation** | {elev_ft:.0f} ft ({elev_m:.1f} m) |",
        ]
        if avg_hr:
            rows.append(f"| ❤️ **Avg HR** | {round(avg_hr)} bpm |")
        if calories:
            rows.append(f"| 🔥 **Calories** | {int(calories):,} |")
        if pr_count > 0:
            rows.append(f"| 🏆 **PRs** | {pr_count} PR{'s' if pr_count != 1 else ''} |")

        run_table = "| Metric | Value |\n| --- | --- |\n" + "\n".join(rows)
        run_section = f"""---

## 🏃 Last Run — {run_name}
*{run_date}*

> [!example] Strava

{run_table}"""

    # Basketball sessions (last 14 days)
    cutoff = (today - timedelta(days=14)).strftime("%Y-%m-%d")
    bball = [a for a in activities if a.get("sport_type") == "Basketball" and act_date(a) >= cutoff]
    if bball:
        bball_rows = []
        for b in bball:
            bdate = act_date(b)
            bname = b.get("name", "Basketball")
            dur_s = b.get("moving_time", 0) or b.get("summary", {}).get("moving_time", 0)
            bcal  = b.get("calories") or b.get("summary", {}).get("total_calories", 0)
            dur_str = f"{dur_s // 60} min"
            bball_rows.append(f"| {bdate} | {bname} | {dur_str} | {int(bcal):,} cal |")
        bball_table = "| Date | Activity | Duration | Calories |\n| --- | --- | --- | --- |\n" + "\n".join(bball_rows)
        basketball_section = f"""---

## 🏀 Miscellaneous — Basketball

{bball_table}"""

except FileNotFoundError:
    pass  # Strava not configured yet
except Exception as e:
    run_section = f"""---

## 🏃 Last Run

> [!warning] Strava sync failed: {e}"""

goals_section = f"""> [!success] Long Term Goals
> - [ ] Run a marathon
> \t- [ ] 🏃 Run (log when you go)
> - [ ] Get AWS SCS-C03 Certified
> \t- Linked to 20 Daily Practice problems ↑
> - [ ] Bench 275 lbs{(chr(10) + lift_goal_line) if lift_goal_line else ""}
> \t- [ ] Eat clean, high protein
> \t- [{sleep_goal_check}] Good sleep — WHOOP {sleep_perf}%"""

# ---- Load habit history from editable table ----
history = {}
try:
    raw = Path(HISTORY_FILE).read_text()

    # Parse the editable markdown table (7 columns: date + 6 habits)
    table_pattern = re.compile(
        r"\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*(true|false)\s*\|\s*(true|false)\s*\|\s*(true|false)\s*\|\s*(true|false)\s*\|\s*(true|false)\s*\|\s*(true|false)\s*\|"
    )
    for match in table_pattern.finditer(raw):
        date, coursework, lift, run, eating, sleep_val, mobility_val = match.groups()
        history[date] = {
            "coursework": coursework == "true",
            "lift":       lift == "true",
            "run":        run == "true",
            "eating":     eating == "true",
            "sleep":      sleep_val == "true",
            "mobility":   mobility_val == "true",
        }
except Exception as e:
    print(f"Warning: could not parse habit table: {e}")

# Log yesterday from Home Base checkboxes + Strava
patterns = {
    "coursework": r"- \[x\] 20 Daily Practice problems",
    "lift":       r"- \[x\] (🏋️|🦵|💪|🔙)",
    "run":        r"- \[x\] 🏃",
    "eating":     r"- \[x\] Eat clean",
}
try:
    hb = Path(HB_FILE).read_text()
    if yesterday not in history:
        history[yesterday] = {}
    for key, pattern in patterns.items():
        if key not in history[yesterday]:
            history[yesterday][key] = bool(re.search(pattern, hb))
    history[yesterday]["sleep"] = sleep_checked
    # Auto-detect from Strava (overrides false, never overrides true)
    if strava_run_detected and not history[yesterday].get("run"):
        history[yesterday]["run"] = True
    if strava_lift_detected and not history[yesterday].get("lift"):
        history[yesterday]["lift"] = True
    if strava_mobility_detected and not history[yesterday].get("mobility"):
        history[yesterday]["mobility"] = True
except:
    hb = ""

# ---- Render NRC Marathon Plan section (persist checkbox state week-to-week) ----
_nrc_icons = {"Recovery": "🟢 Recovery", "Speed": "⚡ Speed", "Long": "🏁 Long Run"}
nrc_section = ""
if nrc_runs:
    _nrc_prev_checked = set()
    try:
        _wk_match = re.search(r"(\d+) Weeks? To Go", hb)
        if _wk_match and int(_wk_match.group(1)) == nrc_week_to_go:
            for _m in re.finditer(r"- \[x\] .*? — (.+?) \(", hb):
                _nrc_prev_checked.add(_m.group(1))
    except Exception:
        pass
    _nrc_lines = []
    for _kind, _title, _detail in nrc_runs:
        _box = "x" if _title in _nrc_prev_checked else " "
        _nrc_lines.append(f"> - [{_box}] {_nrc_icons[_kind]} — {_title} ({_detail})")
    _nrc_week_word = "Week" if nrc_week_to_go == 1 else "Weeks"
    nrc_section = (
        "\n---\n\n## 🏃 Marathon Training Plan (NRC 18-Week)\n\n"
        f"> [!success] {nrc_week_to_go} {_nrc_week_word} To Go — Race ≈ {nrc_race_date_label}\n"
        + "\n".join(_nrc_lines)
    )
elif nrc_week_to_go is not None and nrc_week_to_go < 1:
    nrc_section = (
        "\n---\n\n## 🏃 Marathon Training Plan (NRC 18-Week)\n\n"
        "> [!success] Race complete — great work. 🎉"
    )

# ---- Write back updated Habit History with table + JSON ----
sorted_dates = sorted(history.keys())
table_rows = "\n".join(
    f"| {d} | {str(history[d].get('coursework', False)).lower()} | {str(history[d].get('lift', False)).lower()} | {str(history[d].get('run', False)).lower()} | {str(history[d].get('eating', False)).lower()} | {str(history[d].get('sleep', False)).lower()} | {str(history[d].get('mobility', False)).lower()} |"
    for d in sorted_dates
)
json_block = json.dumps(
    {d: history[d] for d in sorted_dates}, indent=2
)

Path(HISTORY_FILE).write_text(
f"""# Habit History

> [!tip] How to edit
> Change `true` to `false` or `false` to `true` in the table below.
> The sync script reads this table and updates the grid automatically.

## ✏️ Edit Habits Here

| Date | 📚 Coursework | 💪 Lift | 🏃 Run | 🥗 Eating | 😴 Sleep | 🧘 Mobility |
| --- | --- | --- | --- | --- | --- | --- |
{table_rows}

---

## 🔒 JSON Source (auto-managed)

```json
{json_block}
```
"""
)

# ---- Build 28-day habit grid ----
HABITS = [
    ("📚", "coursework", "Coursework"),
    ("💪", "lift",       "Lift"),
    ("🏃", "run",        "Run"),
    ("🥗", "eating",     "Clean Eating"),
    ("😴", "sleep",      "Good Sleep"),
    ("🧘", "mobility",   "Mobility"),
]
days = [(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(27, -1, -1)]

def get_color(key, date_str):
    try:
        wd = datetime.strptime(date_str, "%Y-%m-%d").weekday()
    except:
        wd = -1
    if key == "lift" and wd in LIFT_REST:
        return "⬛"
    if date_str not in history or key not in history[date_str]:
        return "⬛"
    return "🟩" if history[date_str][key] else "🟥"

grid_lines = ["> [!abstract] Last 28 Days — ⬛ No data / Rest  🟩 Done  🟥 Missed", ">"]
for emoji, key, label in HABITS:
    cells = "".join(get_color(key, d) for d in days)
    grid_lines.append(f"> **{emoji} {label}**: {cells}")
    grid_lines.append(">")
habit_grid = "\n".join(grid_lines)

# ---- AI Daily Briefing ----
briefing = ""
try:
    api_key_path = Path(VAULT + "/.anthropic_api_key")
    if api_key_path.exists():
        api_key = api_key_path.read_text().strip()

        # Build rich training data from Strava
        recent_runs_detail = []
        lift_7d = 0
        lift_14d = 0
        weekly_miles = {}

        def week_start(date_str):
            d = datetime.strptime(date_str, "%Y-%m-%d")
            return (d - timedelta(days=d.weekday())).strftime("%Y-%m-%d")

        try:
            cutoff_7  = (today - timedelta(days=7)).strftime("%Y-%m-%d")
            cutoff_14 = (today - timedelta(days=14)).strftime("%Y-%m-%d")
            for a in activities:
                sport = a.get("sport_type", "")
                adate = act_date(a)
                dist  = a.get("distance", 0)
                if sport == "Run" and dist > 0:
                    d_mi = dist / 1609.344
                    ws = week_start(adate)
                    weekly_miles[ws] = weekly_miles.get(ws, 0) + d_mi
                    if len(recent_runs_detail) < 7:
                        moving_s = a.get("moving_time", 0)
                        if moving_s > 0 and d_mi > 0:
                            pace_s   = moving_s / d_mi
                            pace_str = f"{int(pace_s//60)}:{int(pace_s%60):02d}/mi"
                        else:
                            pace_str = "N/A"
                        recent_runs_detail.append(f"{adate}: {d_mi:.1f}mi @ {pace_str}")
                if sport == "WeightTraining":
                    if adate >= cutoff_7:  lift_7d  += 1
                    if adate >= cutoff_14: lift_14d += 1
        except:
            pass

        this_monday  = (today - timedelta(days=today.weekday())).strftime("%Y-%m-%d")
        last_monday  = (today - timedelta(days=today.weekday()+7)).strftime("%Y-%m-%d")
        prev_monday  = (today - timedelta(days=today.weekday()+14)).strftime("%Y-%m-%d")
        this_week_mi = weekly_miles.get(this_monday, 0)
        last_week_mi = weekly_miles.get(last_monday, 0)
        prev_week_mi = weekly_miles.get(prev_monday, 0)

        def fmt_ms(ms):
            h = ms // 3600000
            m = (ms % 3600000) // 60000
            return f"{h}h {m}m" if h > 0 else f"{m}m"

        workout_plain = " / ".join(
            l.replace("> - [ ] ", "").replace("> - ", "").replace("> \t- [ ] ", "").replace("> \t- ", "").strip()
            for l in workout_map.get(day, ["Rest day"])
        )
        runs_text = "\n".join(f"  {r}" for r in recent_runs_detail) if recent_runs_detail else "  No runs logged yet"

        prompt = f"""You are a performance coach writing Marcus's morning briefing for his Obsidian dashboard. 4-6 sentences, direct and specific. No greeting, no sign-off, no filler phrases like "Great work" or "Keep it up."

Context: Marcus is training for a marathon. He lifts 5x/week (Mon/Tue/Thu/Fri/Sat). Habit tracking just restarted June 9 — do not mention habits or consistency at all.

Today: {today.strftime("%A, %B %-d, %Y")}

WHOOP last night:
Sleep {sleep_perf}% | Recovery {recovery}% | HRV {round(hrv,1)}ms | RHR {round(rhr)}bpm | Asleep {fmt_ms(asleep_ms) if asleep_ms > 0 else "N/A"}

Today's workout: {workout_plain}

Recent runs (newest first):
{runs_text}

Weekly run mileage: this week {this_week_mi:.1f}mi | last week {last_week_mi:.1f}mi | week before {prev_week_mi:.1f}mi

Lifting sessions: last 7 days {lift_7d} | last 14 days {lift_14d}

Write the briefing covering: (1) how hard to push today based on recovery score, (2) a specific observation about running volume or pace trends, (3) one concrete training priority for today."""

        data = json.dumps({
            "model": "claude-haiku-4-5-20251001",
            "max_tokens": 350,
            "messages": [{"role": "user", "content": prompt}]
        }).encode()

        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=data,
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read())
            briefing = result["content"][0]["text"].strip()
except Exception as e:
    briefing = f"Briefing unavailable: {e}"

briefing_block = ("> [!abstract] 🤖 Daily Briefing\n> " + briefing.replace("\n", "\n> ")) if briefing else ""

new_hb = f"""---
tags: [home-base]
created: 2026-04-01
---

# 🏠 Home Base
### {date_label}

{briefing_block}

> [!note] Quick Nav
> [[#📅 Today's Schedule|📅 Schedule]]   •   [[#😴 Last Night's Sleep|😴 Sleep & Recovery]]   •   [[#🏃 Last Run|🏃 Last Run]]   •   [[#✅ To Do|✅ To Do]]   •   [[#🎯 Goals|🎯 Goals]]   •   [[#📊 Habit Grid|📊 Habits]]   •   [[#🏀 Miscellaneous — Basketball|🏀 Basketball]]

---

## 📅 Today's Schedule

```gEvent
type: day
date: {today.strftime('%Y-%m-%d')}
navigation: true
height: 400
theme: auto
```

---

## 😴 Last Night's Sleep

> [!tip] WHOOP Summary

{sleep_table}
{run_section}
{nrc_section}

---

## ✅ To Do

> [!todo] Work & School
> - [ ] 20 Daily Practice problems
> - [ ] 

> [!example] Health & Wellness
{workout_lines}
> - [ ] 🏃 Run (optional — log if you go)

---

## 🎯 Goals

{goals_section}

---

## 📊 Habit Grid

{habit_grid}
{basketball_section}
"""

Path(HB_FILE).write_text(new_hb)
print("✅ Home Base updated successfully")

# ---- Write WHOOP Data.md (keep in sync with Home Base pipeline) ----
_stale_line = "\nstale: true" if is_stale else ""
Path(VAULT + "/WHOOP Data.md").write_text(
    f"---\ndate: {data_date}{_stale_line}\n---\n\n{sleep_table}\n"
)
print("✅ WHOOP Data.md updated")
print("STALE" if is_stale else "FRESH")
