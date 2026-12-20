#!/usr/bin/env bash
# Saves the container logs into $WORK/logs and stops the environment.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
: "${WORK:?set WORK}"
export WORK HA_VERSION="${HA_VERSION:-stable}" GO2RTC_TAG="${GO2RTC_TAG:-latest}"
mkdir -p "$WORK/logs"
for s in homeassistant go2rtc doorcam; do docker compose -f "$HERE/compose.yml" logs --no-color "$s" > "$WORK/logs/$s.log" 2>&1; done
cp "$WORK/config/home-assistant.log" "$WORK/logs/" 2>/dev/null || true
docker compose -f "$HERE/compose.yml" down -v --remove-orphans >/dev/null 2>&1
exit 0
