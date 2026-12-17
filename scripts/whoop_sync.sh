#!/bin/bash

# Load secrets from .env next to the repo root (gitignored)
ENV_FILE="$(cd "$(dirname "$0")/.." && pwd)/.env"
[ -f "$ENV_FILE" ] && set -a && . "$ENV_FILE" && set +a

VAULT="/Users/marcusclement/Documents/Obsidian Vault"
TOKEN_FILE="$VAULT/.whoop_refresh_token"
CLIENT_ID="${WHOOP_CLIENT_ID:?WHOOP_CLIENT_ID not set}"
CLIENT_SECRET="${WHOOP_CLIENT_SECRET:?WHOOP_CLIENT_SECRET not set}"

# Skip if already ran today
LAST_RUN_FILE="/tmp/whoop_last_run"
TODAY=$(date +%Y-%m-%d)
if [ -f "$LAST_RUN_FILE" ] && [ "$(cat $LAST_RUN_FILE)" = "$TODAY" ]; then
    echo "Already ran today, skipping"
    exit 0
fi

REFRESH_TOKEN=$(cat "$TOKEN_FILE" 2>/dev/null | tr -d '[:space:]')
if [ -z "$REFRESH_TOKEN" ]; then echo "ERROR: No refresh token"; exit 1; fi

curl -s -X POST "https://api.prod.whoop.com/oauth/oauth2/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "grant_type=refresh_token&refresh_token=${REFRESH_TOKEN}&client_id=${CLIENT_ID}&client_secret=${CLIENT_SECRET}" \
  -o /tmp/whoop_token.json

ACCESS_TOKEN=$(python3 -c "import json; d=json.load(open('/tmp/whoop_token.json')); print(d['access_token'])" 2>/dev/null)
NEW_REFRESH=$(python3 -c "import json; d=json.load(open('/tmp/whoop_token.json')); print(d.get('refresh_token',''))" 2>/dev/null)

if [ -z "$ACCESS_TOKEN" ]; then echo "ERROR: No access token"; cat /tmp/whoop_token.json; exit 1; fi
if [ ! -z "$NEW_REFRESH" ]; then echo -n "$NEW_REFRESH" > "$TOKEN_FILE"; fi

curl -s "https://api.prod.whoop.com/developer/v2/activity/sleep?limit=1" \
  -H "Authorization: Bearer $ACCESS_TOKEN" -o /tmp/whoop_sleep.json

curl -s "https://api.prod.whoop.com/developer/v2/recovery?limit=1" \
  -H "Authorization: Bearer $ACCESS_TOKEN" -o /tmp/whoop_recovery.json

# ---- Strava sync ----
STRAVA_TOKEN_FILE="$VAULT/.strava_refresh_token"
STRAVA_CLIENT_ID="${STRAVA_CLIENT_ID:-}"
STRAVA_CLIENT_SECRET="${STRAVA_CLIENT_SECRET:-}"
STRAVA_REFRESH=$(cat "$STRAVA_TOKEN_FILE" 2>/dev/null | tr -d '[:space:]')

if [ ! -z "$STRAVA_CLIENT_ID" ] && [ ! -z "$STRAVA_REFRESH" ] && [ "$STRAVA_CLIENT_ID" != "YOUR_CLIENT_ID" ]; then
    curl -s -X POST "https://www.strava.com/oauth/token" \
      -d "client_id=$STRAVA_CLIENT_ID&client_secret=$STRAVA_CLIENT_SECRET&grant_type=refresh_token&refresh_token=$STRAVA_REFRESH" \
      -o /tmp/strava_token.json

    STRAVA_ACCESS=$(python3 -c "import json; d=json.load(open('/tmp/strava_token.json')); print(d.get('access_token',''))" 2>/dev/null)
    STRAVA_NEW_REFRESH=$(python3 -c "import json; d=json.load(open('/tmp/strava_token.json')); print(d.get('refresh_token',''))" 2>/dev/null)

    if [ ! -z "$STRAVA_ACCESS" ]; then
        [ ! -z "$STRAVA_NEW_REFRESH" ] && echo -n "$STRAVA_NEW_REFRESH" > "$STRAVA_TOKEN_FILE"
        curl -s "https://www.strava.com/api/v3/athlete/activities?per_page=100" \
          -H "Authorization: Bearer $STRAVA_ACCESS" \
          -o /tmp/strava_activities.json
        echo "Strava sync OK"
    else
        echo "Warning: Strava token exchange failed" && cat /tmp/strava_token.json
    fi
else
    echo "Strava not configured, skipping"
fi

SYNC_OUTPUT=$(python3 "/Users/marcusclement/Documents/Obsidian Vault/homebase_update.py")
echo "$SYNC_OUTPUT"

if echo "$SYNC_OUTPUT" | grep -q "^FRESH$"; then
    echo "$TODAY" > "$LAST_RUN_FILE"
else
    echo "Data still reflects a previous cycle -- will retry on next wake check"
fi
