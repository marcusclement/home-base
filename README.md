# Home Base

A personal health and productivity dashboard. It syncs WHOOP and Strava data (Google Calendar next) into a local database, tracks daily habits, and writes a daily note into an Obsidian vault. A local web app and an MCP server for Claude are in progress.

## How it works

```
WHOOP, Strava ─► homebase sync ─► SQLite (~/.local/share/homebase)
                                 │
Obsidian note ◄─ homebase render ┘   reads your checkboxes first, then writes today's note
```

- `sync` only talks to APIs and the database, so it can run in the background without access to your vault.
- `render` saves what you checked, counted or wrote in the note, then writes a fresh note for today. Only values you changed in Obsidian are saved, so entries made from the CLI are never overwritten by a stale note.
- Your todos, workout schedule and habits come from `~/.config/homebase/config.toml`.

## Setup

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
mkdir -p ~/.config/homebase
cp .env.example ~/.config/homebase/.env                  # vault path and API credentials
cp examples/config.example.toml ~/.config/homebase/config.toml
homebase auth set-token whoop                            # paste your WHOOP refresh token
homebase auth set-token strava                           # and your Strava one
homebase sync && homebase render
homebase schedule install                                # background sync every 3 hours
```

## Commands

| Command | What it does |
| --- | --- |
| `homebase sync` | Fetch new data into the database |
| `homebase render [--sync]` | Save your note entries, then write today's note |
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

## Development

```bash
.venv/bin/pytest && .venv/bin/ruff check src tests
```
