# Home Base

[![CI](https://github.com/marcusclement/home-base/actions/workflows/ci.yml/badge.svg)](https://github.com/marcusclement/home-base/actions/workflows/ci.yml)

A personal health and productivity dashboard. It syncs WHOOP and Strava data into a local database, tracks daily habits, and shows them in three places: a daily note in your Obsidian vault, a local web dashboard, and an MCP server so Claude can read and log them.

![Demo: the AI briefing and schedule, then checking off a workout, adding meals and opening the exercises in the web dashboard](docs/demo.gif)

*Made-up data from `homebase demo`.*

## How it works

```mermaid
flowchart LR
    whoop[WHOOP API] --> sync
    strava[Strava API] --> sync
    gcal[Google Calendar API] --> sync
    launchd([launchd, every 3h]) -.-> sync
    sync[homebase sync] --> db[(SQLite)]
    db --> render[homebase render]
    db --> serve[homebase serve]
    db --> mcp[homebase mcp]
    templater([Obsidian Templater hook]) -.-> render
    render <--> note[Obsidian daily note]
    serve <--> web[Web dashboard<br/>127.0.0.1:8765]
    mcp <--> claude[Claude Code / Desktop]
```

- `sync` only talks to APIs and the database, so it can run in the background without access to your vault.
- `render` saves what you checked, counted or wrote in the note, then writes a fresh note for today. Only values you changed in Obsidian are saved, so entries made from the CLI are never overwritten by a stale note.
- Your todos, workout schedule and habits come from `~/.config/homebase/config.toml`.

## Setup

```bash
git clone https://github.com/marcusclement/home-base && cd home-base
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/homebase demo --open      # optional: try it with made-up data first
.venv/bin/homebase init             # vault path, starter config, WHOOP, Strava and Google login
```

`init` walks you through everything:
- Saves your vault path and API app credentials to `~/.config/homebase/.env`, readable only by you.
- Writes a starter `~/.config/homebase/config.toml` for your schedule and habits. An existing one is kept.
- Adds `Templates/Home Base startup.md` to your vault, which keeps the note up to date from Obsidian.
- Logs you in to WHOOP, Strava and Google Calendar in your browser. Refresh tokens go to the macOS Keychain. Skip any you don't use.
- Prints the three Templater settings to change.

Each source needs your own free developer app, so your data goes from its API straight to your machine:
- **WHOOP:** create an app at [developer-dashboard.whoop.com](https://developer-dashboard.whoop.com) with the `read:sleep`, `read:recovery` and `read:cycles` scopes, and the redirect URL `http://127.0.0.1:8723/callback`.
- **Strava:** create an app at [strava.com/settings/api](https://www.strava.com/settings/api) with `127.0.0.1` as the Authorization Callback Domain.
- **Google Calendar (optional):** in [Google Cloud Console](https://console.cloud.google.com), create a project, enable the Google Calendar API, set up the OAuth consent screen with the `calendar.readonly` scope, and create an OAuth client of type **Desktop app**. Then set the app's publishing status to **In production**: in Testing mode Google ends your login every 7 days. Google only enables Publish once the Branding page has a home page and privacy policy link: this repo's URL and [PRIVACY.md](PRIVACY.md) work, with `github.com` as the authorized domain. Google will warn that the app is unverified when you log in, which is expected for an app only you use.

To log in again later, run `homebase auth whoop`, `strava` or `google`. Then:

```bash
homebase sync && homebase render    # first note
homebase schedule install           # background sync every 3 hours (macOS)
```

## Commands

| Command | What it does |
| --- | --- |
| `homebase sync` | Fetch new data into the database |
| `homebase render [--sync]` | Save your note entries, then write today's note |
| `homebase render --save-only` | Save note entries without rewriting the note |
| `homebase serve [--open]` | Web dashboard on 127.0.0.1:8765 |
| `homebase init` | First-time setup: vault, config, Obsidian template, logins |
| `homebase auth whoop` / `strava` | Log in in your browser and store the refresh token in the Keychain |
| `homebase demo [--open]` | Dashboard with made-up data on 127.0.0.1:8766. Touches nothing real |
| `homebase brief [--refresh]` | Show today's AI briefing, or write it again |
| `homebase mcp` | MCP server over stdio, for Claude Code and Claude Desktop |
| `homebase log meals +1` | Log a habit: `true`/`false`, a number, `+N`, or text |
| `homebase config` | Validate and show your config |
| `homebase schedule install [--hours 3]` | Run sync in the background with launchd (macOS) |
| `homebase status` | Last successful sync per source |
| `homebase import-habits <file>` | Import an old Habit History.md table |

## Habit types

| Type | In the note | Example |
| --- | --- | --- |
| `check` | Checkbox | Lift, project time |
| `count` | A list of checkboxes; always one spare | Whole food meals |
| `text` | Its own section, also saved to `Reflections/YYYY-MM-DD.md` | Daily reflection |
| `auto` | Filled from a data source | Good sleep from WHOOP |

New Strava activities check off habits whose `strava_types` or `strava_keywords` match, once per activity, so unchecking in the note sticks.

A habit named after a workout kind (`lift`, `run`) only counts as missed on days scheduled for it. `optional = true` habits never count as missed.

## Google Calendar

Syncs events from yesterday through a week ahead, read-only. Each sync replaces that whole window, so deleted and moved events disappear. Declined and cancelled events are left out. Times are shown in your Mac's time zone.

- **Note:** the "📅 Today's Schedule" section lists today's events. Until Google is connected, it keeps the Obsidian Google Calendar plugin's `gEvent` view.
- **Web dashboard:** a Schedule card.
- **Claude:** `get_today` includes the day's events, and `get_calendar` covers the week.
- **Briefing:** event titles are only sent to Claude if you set `include_calendar = true` under `[briefing]`.

```toml
calendars = ["primary", "you@example.com"]   # optional, default ["primary"]
```

## Web dashboard

`homebase serve --open` starts it on `127.0.0.1` only, since it has no login. Other websites cannot drive it through your browser: requests must carry a localhost `Host` header (blocks DNS rebinding) and writes must be JSON (blocks cross-site form posts).

Changes made in the dashboard re-render the Obsidian note. Before applying a change, it saves any unsaved edits from the note, so nothing you checked in Obsidian is lost.

## AI daily briefing

Each morning, after the first sync that has last night's sleep, Claude writes a short coaching paragraph from your data: how hard to push based on WHOOP recovery, one observation about recent training, and one priority for today's workout. It appears at the top of the note, on the web dashboard and in the MCP server's `get_today`.

- **Opt in:** it runs only when your config has a `[briefing]` section and `ANTHROPIC_API_KEY` is set, because it sends a summary of your health data to the Anthropic API. `homebase init` asks.
- **Once a day:** the briefing is stored in SQLite, so rebuilding the note never calls the API again. `homebase brief` shows it and `homebase brief --refresh` writes a new one.
- **Cheap:** Claude Haiku 5.5 by default, about a cent a month. Set `model` in `[briefing]` to change it.
- **Failures** are logged like a failed sync and shown as a short warning, with a 30 minute wait before retrying.

```toml
[briefing]
about = "Training for a sub 20 minute 5K. Lifts 5 times a week."   # optional context
```

## MCP server

Lets Claude answer questions like "how has my sleep been this week?" or log "add a meal" for you. It runs locally over stdio, so your data never leaves your machine except as tool results in your Claude conversation.

| Tool | Kind | What it does |
|---|---|---|
| `get_today` | read | Workout, habits, calendar events, last night's sleep and goals for a day |
| `get_habit_history` | read | 28-day grid with streaks |
| `get_recent_activities` | read | Strava activities, optional sport filter |
| `get_sleep_trend` | read | Sleep and recovery per night |
| `get_calendar` | read | Google Calendar events for the next 1 to 8 days |
| `log_habit` | write | Same validation as the CLI and web app, then re-renders the note |
| `sync_now` | write | Fetch WHOOP, Strava and Google Calendar now |

Write tools are marked with MCP tool annotations, so clients ask before running them. Every call is logged to `~/.local/share/homebase/logs/mcp.jsonl`.

Claude Code:

```
claude mcp add homebase --scope user -- /path/to/home-base/.venv/bin/homebase mcp
```

Claude Desktop, in `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
"mcpServers": {
  "homebase": { "command": "/path/to/home-base/.venv/bin/homebase", "args": ["mcp"] }
}
```

### Tool-selection eval

Two sets of 20 prompts, each with the tool Claude should pick (or none, for general questions):
- `evals/tool_selection.jsonl` (**tuning**): the set the tool descriptions were improved on.
- `evals/heldout_tool_selection.jsonl` (**held out**): written after the fixes and never used for tuning.

`evals/run_tool_selection.py` sends each prompt twice with the server's real tool definitions and grades Claude's first response in code. No tool is executed. `--server evals/mcp_server_v1.py` scores the tools as they were before the fixes.

| Model | Tuning, before | Tuning, after | Held out, before | Held out, after | Cost per run |
|---|---|---|---|---|---|
| Haiku 5.5 | | 100% | 82.5% | 100% | $0.01 |
| Sonnet 5.5 | | 100% | 85% | 100% | $0.18 |
| Opus 5.5 | 77.5% | 100% | 77.5% | 100% | $0.36 |

All runs at medium effort, 40 graded responses each. Results are in `evals/results/`.

**Adding Google Calendar.** Five calendar prompts joined the tuning set (25 cases). They passed at once, but an old one, "Pull my latest WHOOP data", dropped to 1 of 4 on Haiku: with events now in `get_today`, Claude read the data instead of syncing. Saying that the get_ tools only read already synced data, in the server instructions and in `sync_now`, brought both sets back to 100% on Haiku over 4 trials (100/100 tuning, 80/80 held out).

What the fixes were:
- Claude didn't know the habit keys, so it called `get_today` to look them up instead of logging. `log_habit` now lists the keys from your config in its description.
- The server instructions said to use the tools to answer questions, so general fitness questions triggered `get_today`. They now say to use them for questions about your own data.
- The eval also exposed a bug: "what am I doing tomorrow?" picked `get_today`, which rejected future days. It now looks up to 14 days ahead.

The model doesn't matter much here: with good descriptions even Haiku gets every case right, at about a thirtieth of Opus's cost, so Haiku is the default. Run it with `pip install -e .`, an Anthropic API key, then `python evals/run_tool_selection.py --label mine --cases heldout`.

## Trademarks

The WHOOP wordmark and the "Powered by Strava" logo in `src/homebase/web/static/brand/` are the official files from each company's developer site, used unmodified to credit where the data comes from, following their brand guidelines. They belong to WHOOP, Inc. and Strava, Inc. This project is not made or endorsed by either company.

## Development

CI runs ruff and pytest on Python 3.11, 3.12 and 3.13 for every push and pull request. The tests fake the WHOOP and Strava APIs, the Keychain and the vault, so they need no secrets. The eval is not in CI because it calls the Anthropic API.

To run the tests yourself, install the dev extras first. A plain `pip install -e .` leaves out pytest, respx and ruff.

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest && .venv/bin/ruff check src tests evals
```
