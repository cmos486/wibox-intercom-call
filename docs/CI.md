# CI: compatibility canary, upstream watch and proposed fixes

In December 2026 AlexxIT/WebRTC v3.7 (commit 10ebf45) started to require the query parameters of `/api/webrtc/ws` to
be part of the signed path, and the sister card stopped working until v1.0.2. This CI is there to notice that kind of
break by itself and to propose a fix as a pull request. It never merges and never releases.

The test environment and the scripts are shared with
[wibox-intercom-video-card](https://github.com/cmos486/wibox-intercom-video-card), which uses this repository's `ci/`
directory at a pinned commit (see "Shared toolkit").

## Layer 1: upstream watch (`.github/workflows/upstream.yml`)

- **When**: every day at 04:23 UTC, and by hand (Actions > Upstream watch > Run workflow).
- **What**: it looks for new stable releases of AlexxIT/WebRTC, home-assistant/core and AlexxIT/go2rtc
  (`/releases/latest`, which skips pre-releases).
- **State**: the last versions seen are kept in the issue **"Upstream versions (state)"** (label `upstream-state`,
  pinned), as JSON in its body. No commits. The first run only records the current versions.
- **New version**: it opens an issue **"Upstream: <repo> <version>"** (label `upstream`). It looks for an issue with
  that title first, in any state, so it never opens the same one twice. The issue holds the diff between the previous
  and the new version of the files this repository depends on:
  - AlexxIT/WebRTC: `custom_components/webrtc/__init__.py` (WebSocketView, check_request_permissions, ws_connect),
    `custom_components/webrtc/utils.py`, `custom_components/webrtc/www/webrtc-camera.js` (signPath);
  - home-assistant/core: `homeassistant/components/http/auth.py` (async_sign_path and signature validation) and every
    `.py` file under `homeassistant/auth/` (system users, refresh tokens);
  - AlexxIT/go2rtc: release link only.

  It then starts the canary (layer 2) with that version (`workflow_dispatch`, with the issue number).
- **To make it report again from an older version**: edit the version in the state issue (for example
  `"AlexxIT/WebRTC": "v3.7.0"`), then run the workflow by hand.

## Layer 2: canary (`.github/workflows/canary.yml`)

- **When**:
  - every push to `main` and every pull request;
  - every Monday at 05:41 UTC;
  - when layer 1 finds a new version;
  - by hand, with optional versions (Actions > Canary > Run workflow: `ha_version`, `webrtc_version`,
    `go2rtc_version`).
- **Environment** (`ci/env`, Docker on the runner, nothing real):
  - Home Assistant, the `stable` image by default;
  - AlexxIT/WebRTC, the latest release by default, installed by copying `custom_components/webrtc` from the release
    source (no HACS);
  - go2rtc, the latest release by default. Its stream `test` is an H.264 test pattern plus a PCMA 440 Hz tone, served
    over RTSP (`rtsp://go2rtc:8554/test`) and WebRTC (port 8555, candidate 127.0.0.1).
- **Setup** (`ci/env/setup_ha.py`), through the API: onboarding (user, core config, analytics), an access token, then
  the config flows of AlexxIT/WebRTC (go2rtc at `http://go2rtc:1984`) and a Generic Camera on the RTSP stream
  (`camera.go2rtc`).
- **This repository's check** (`ci/canary/call_canary.py`):
  1. The integration is installed in that Home Assistant together with a CI-only helper, `ci/canary/wibox_canary`. It
     is never shipped: it only exposes the integration's own `Signer` as a service.
  2. The canary gets the signed signalling path the app would get: same system user, same refresh token, same
     `async_sign_path`.
  3. It runs `scripts/signalling_check.py` on it (aiortc): the app's offer (mic sendonly, video recvonly, audio
     recvonly). It checks that the answer comes back, that the peer connection connects, and that video and audio
     frames arrive.
- **Messages at the door** (`ci/canary/backchannel_canary.py`, v0.3.0): a fake intercom camera (`ci/canary/doorcam`,
  service `doorcam`, `rtsp://doorcam:8554/door`) offers an ONVIF backchannel (PCMA, sendonly) and records what it
  gets. Through the CI helper, the integration's own `play_message` code runs against the real go2rtc with an offline
  text to speech (`wibox_canary` platform, a tone; no internet, not the demo integration). It checks that go2rtc asks
  for the backchannel, that the audio arrives as PCMA for as long as the message lasts, that a 20 s file is cut at 15 s,
  and that the RTSP session is closed within 6 s of the end.
- **If it fails**:
  - The logs are uploaded as the `canary-logs` artifact: Home Assistant and go2rtc logs, the signalling log (signature
    masked), `versions.json` and `reason.txt`.
  - An issue **"Canary failed: <reason>"** (label `canary`) is opened, or commented if one with the same title is
    already open. This does not happen for pull requests.
  - When the run was started by layer 1, layer 3 follows.
- The pytest suite (`tests.yml`) is unchanged.

## Layer 3: proposed fix (`.github/workflows/claude-fix.yml`)

- **When**: only after a canary run started by layer 1 fails. It can also be run by hand with the upstream issue
  number, the upstream release and the id of the failed canary run.
- **What**:
  1. [anthropics/claude-code-action](https://github.com/anthropics/claude-code-action) gets the canary logs and the
     upstream diff (the upstream issue's body).
  2. It is asked to fix the repository and to run `pytest` and the canary. It must not commit.
  3. The workflow then pushes `fix/compat-<upstream>-<version>` and opens a PR titled
     **"fix: compat with <upstream> <version>"**.
  4. It starts the canary on that branch: a PR opened with `GITHUB_TOKEN` does not start workflows by itself.
  5. It links the PR from the issues.
- **Limits**:
  - It never merges and never releases.
  - **One attempt per upstream version**: the upstream issue gets the label `claude-fix-attempted` before Claude runs,
    and an issue with that label is never tried again. To try again, remove the label and run the workflow by hand.
- **Secret**: `ANTHROPIC_API_KEY`. Without it the job is skipped with the warning *"Claude fix skipped: The
  ANTHROPIC_API_KEY secret is not set"*, and nothing else changes.

### Adding the secret (done by the owner)

1. Get an API key at https://console.anthropic.com (Settings > API keys).
2. Add it as a repository secret, in either of two ways:
   - in the browser: GitHub > the repository > Settings > Secrets and variables > Actions > New repository secret,
     name `ANTHROPIC_API_KEY`;
   - or with the CLI: `gh secret set ANTHROPIC_API_KEY -R cmos486/wibox-intercom-call` (paste the key when asked).
3. Repeat for `cmos486/wibox-intercom-video-card` if the card should get fixes too.

The fix commits are made by `github-actions[bot]` with a `Co-Authored-By: Claude` line. Merging is up to the owner.

## Shared toolkit

`ci/` in this repository is used by both repositories:
- `ci/env`: the Docker environment and its API setup;
- `ci/upstream/check.py`: the watch, with a `card` or `call` profile;
- `ci/github/issues.py`: issue helpers.

The card checks it out at a fixed commit (`TOOLKIT_REF` and the `ref:` lines in its workflows). After a change here,
bump that commit in the card on purpose.

## What the canary does not cover

- **The WiBox itself**: its ONVIF audio backchannel (the canary uses a fake camera that follows the ONVIF profile;
  whether the WiBox panel plays a message without an active call is pending, docs/REPORT.md), the VDS bus line, `rtsp_intercom_line_max_seconds`, SIP. They
  cannot be emulated, and the real intercom is never used from CI: opening its RTSP stream takes the bus.
- **The Android app's own WebRTC stack** (libwebrtc) and its screens. The canary speaks the same signalling and offer
  with aiortc; the app's unit tests run in `tests.yml`.
- The encrypted app channel, rings, notifications and the Home Assistant Companion app (pytest covers the integration
  logic).
- HTTPS, reverse proxies, TURN and mobile networks. The test runs over plain HTTP on the runner.
- Older Home Assistant versions: only `stable` by default. Another version can be tested by hand with `ha_version`.

## Running it by hand

- Canary with given versions: Actions > Canary > Run workflow, for example `webrtc_version=v3.7.1`, `ha_version=2026.12.3`.
- Watch now: Actions > Upstream watch > Run workflow.
- Locally (Docker, Python 3.13 with `aiortc websockets`):

```sh
WORK=$PWD/.canary EXTRA_COMPONENTS="custom_components/wibox_intercom_call ci/canary/wibox_canary" \
  EXTRA_CONFIG=$'wibox_canary:\ntts:\n  - platform: wibox_canary' WEBRTC_VERSION=v3.7.1 bash ci/env/up.sh
python ci/canary/call_canary.py $PWD/.canary
python ci/canary/backchannel_canary.py $PWD/.canary
WORK=$PWD/.canary bash ci/env/down.sh
```

## Validation (19 December 2026)

- **Canary on GitHub Actions**, run 50546992621: Home Assistant stable (2026.12.3), WebRTC v3.7.1, go2rtc v1.11.0.
  - Signed URL accepted, answer received, connected.
  - 127 video frames and 40 audio frames in 5 s.
- **It catches a bad signature** (local, same environment):
  - the signed path with one character changed is refused: `HTTP 403`;
  - the path without `authSig` is refused: `HTTP 403`;
  - `call_canary.py` reports both as "signalling WebSocket rejected (HTTP 403)".
- **Upstream watch**: the first run (50548082035) recorded the versions in issue #1 "Upstream versions (state)".
- **The whole failure chain**, run on the card, which uses the same scripts and workflows:
  1. The upstream issue opens with the diff.
  2. The canary fails on the upstream version.
  3. An issue "Canary failed: signalling WebSocket rejected (HTTP 403)" is opened.
  4. The Claude step is skipped with the warning.

  See docs/CI.md in wibox-intercom-video-card.
- **Not validated**: layer 3 with a real key (the secret is not set). Nothing needs the real WiBox.
