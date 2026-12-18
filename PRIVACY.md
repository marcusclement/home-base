# Privacy

Home Base is a tool you install and run on your own computer. There is no Home Base server, and the author never receives your data.

## What it reads
- **WHOOP:** sleep, recovery and cycle data.
- **Strava:** your activities.
- **Google Calendar:** your events, with read-only access. It cannot create, change or delete events.

## Where your data goes
- Data is stored on your computer: a SQLite database in `~/.local/share/homebase/`, your Obsidian vault, and login tokens in your system keychain.
- The web dashboard and MCP server only listen on `127.0.0.1`, so they can't be reached from other devices.
- **Optional AI briefing:** if you turn it on, a daily summary of your health data is sent to Anthropic's API, using your own API key. Calendar event titles are included only if you set `include_calendar = true`. Anthropic's handling of that data is covered by its own privacy policy.
- Nothing is sold, shared or sent anywhere else.

## Google user data
Home Base's use of information received from Google APIs follows the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements. Calendar data is used only to show your schedule in your own note, dashboard and AI briefing.

## Removing your data
- Delete `~/.local/share/homebase/` and `~/.config/homebase/`.
- Remove the `homebase` entries from your keychain.
- Revoke access at [myaccount.google.com/permissions](https://myaccount.google.com/permissions), and in WHOOP and Strava's settings.

## Contact
Open an issue at [github.com/marcusclement/home-base](https://github.com/marcusclement/home-base/issues).
