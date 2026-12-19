#!/usr/bin/env bash
# Starts the canary environment and configures it through the API. Inputs (environment):
#   WORK            work directory (created; config, logs and env.json go here)
#   HA_VERSION      Home Assistant image tag, e.g. 2026.12.3 (default: stable)
#   WEBRTC_VERSION  AlexxIT/WebRTC tag, e.g. v3.7.1 (default: latest release)
#   GO2RTC_VERSION  AlexxIT/go2rtc tag, e.g. v1.11.0 (default: latest release)
#   EXTRA_COMPONENTS  space separated directories copied into config/custom_components
#   EXTRA_WWW         space separated files copied into config/www (served at /local/)
#   EXTRA_CONFIG      extra lines appended to configuration.yaml
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
: "${WORK:?set WORK}"
latest() { curl -fsSL ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} "https://api.github.com/repos/$1/releases/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])'; }
HA_VERSION="${HA_VERSION:-stable}"
WEBRTC_VERSION="${WEBRTC_VERSION:-$(latest AlexxIT/WebRTC)}"
GO2RTC_VERSION="${GO2RTC_VERSION:-$(latest AlexxIT/go2rtc)}"
export WORK HA_VERSION GO2RTC_TAG="${GO2RTC_VERSION#v}"

mkdir -p "$WORK/config/custom_components" "$WORK/config/www" "$WORK/logs"
cp "$HERE/go2rtc.yaml" "$WORK/go2rtc.yaml"
cp "$HERE/configuration.yaml" "$WORK/config/configuration.yaml"
[ -n "${EXTRA_CONFIG:-}" ] && printf '\n%s\n' "$EXTRA_CONFIG" >> "$WORK/config/configuration.yaml"

# AlexxIT/WebRTC from its release source, the way a manual install does (no HACS).
tmp="$(mktemp -d)"
curl -fsSL "https://codeload.github.com/AlexxIT/WebRTC/tar.gz/refs/tags/$WEBRTC_VERSION" | tar -xz -C "$tmp"
rm -rf "$WORK/config/custom_components/webrtc"
cp -R "$tmp"/*/custom_components/webrtc "$WORK/config/custom_components/webrtc"
rm -rf "$tmp"
for d in ${EXTRA_COMPONENTS:-}; do rm -rf "$WORK/config/custom_components/$(basename "$d")"; cp -R "$d" "$WORK/config/custom_components/"; done
for f in ${EXTRA_WWW:-}; do cp "$f" "$WORK/config/www/"; done

printf '{"ha": "%s", "webrtc": "%s", "go2rtc": "%s"}\n' "$HA_VERSION" "$WEBRTC_VERSION" "$GO2RTC_VERSION" > "$WORK/versions.json"
echo "versions: $(cat "$WORK/versions.json")"
docker compose -f "$HERE/compose.yml" up -d --quiet-pull
python3 "$HERE/setup_ha.py" "$WORK"
