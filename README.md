# Home Base

A personal health and productivity dashboard. It syncs WHOOP, Strava and Google Calendar data into an Obsidian vault, and (in progress) serves the same data through a local web app and an MCP server for Claude.

## Status

Early. The `scripts/` folder holds the original sync scripts as they ran in my vault. They are being refactored into an installable Python package with a FastAPI web app, so anyone can point it at their own vault.

## Setup (current scripts)

1. Copy `.env.example` to `.env` and fill in your API credentials and vault path.
2. Run `scripts/whoop_sync.sh`.

Secrets live only in `.env`, which is gitignored.
