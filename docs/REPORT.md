# Report

What was built, what was tested and how, and what still needs your doorbell, your Home Assistant and your phone.
Nothing was installed, restarted or changed on the author's production Home Assistant.

## Phases

| Phase | Commit | Content |
|---|---|---|
| F1 | 57ca350, e11523d | Fork of Reocom (history kept, `upstream` remote). Reolink removed: Baichuan client, Reolink entities, chime, manual camera mode. Renamed to `wibox_intercom_call` / `es.cmos486.wiboxcall` / WiBox Call. LICENSE, NOTICE with Reocom and patrick11994 attribution. |
| F2 | 57ca350 | Integration driven by `event.*_call_event`: ring on `ringing`, several phones, answered (phone, handset, door sensor) and missed (WiBox end events, timeout), snapshot with retries, open door quick option by default, encrypted app channel. |
| F3 | e11523d, 7bec4af | WebRTC in the app (libwebrtc), signed signalling URL via an integration system user, renewed over the app channel, reconnection with backoff. |
| F4 | e11523d, 7bec4af | Push to talk with slide-to-lock, echo cancellation, door ducking while talking, reconnection keeps the mic. |
| F5 | efc3c97, 4428cf6 and later | Docs (README, DESIGN, DECISIONS, this report), APK, tag v0.1.0, pre-release. |

The app commit e11523d covers F1 to F4 at once (see DECISIONS). The integration commit before it leaves `android/`
not compiling: build from e11523d or later.

## Tested (actually run)

- **Integration, 38 pytest tests** (`pytest`, pytest-homeassistant-custom-component, a real Home Assistant core in
  the test process): config flow and options; system user creation, reuse and removal; ring per mode (notify,
  open_app, both) and per phone (paired, not paired); ignoring stale, `unavailable`-restored and repeated `ringing`;
  snapshot retries and image entity fallback; the snapshot view refusing anonymous access; answered by `established`,
  by handset, by `door_opened`, by door sensor, by phone; missed by WiBox event and by timeout, with the right
  notifications/clears; app channel (button, answered, poll, webrtc, sealed snapshot, refusing replays, old messages,
  wrong keys); **the signed URL is accepted by a copy of AlexxIT's permission check with the system user, rejected
  after expiry and with a changed entity**; pairing; quick options; services; Spanish texts; config flow suggestions following the event entity's device
  with renamed entities and a second camera, and no suggestion without a WiBox.
- **App unit tests, 27** (`./gradlew testDebugUnitTest`): sealed package format against Reocom's fixed vectors,
  package parsing with `webrtc`, `wsUrl()`, pairing QR, ring history, signal level, updater versions and picking the newest non-draft release from GitHub's list.
- **Signalling against a real go2rtc 1.11** (local binary, test stream: H.264 test pattern + PCMA tone), with
  `scripts/signalling_check.py` (aiortc, same offer shapes and messages as the app): full call, without mic, video
  only. All three connected in under 0.3 s and received video and audio.
- **The app itself on an Android 15 emulator (arm64) against that go2rtc**, with packages from
  `scripts/make_test_package.py`:
  - live call: connected in about 3.5 s after launch (emulator), first frame shown, timer, signal bars;
  - ring with the screen off: screen turned on, ring screen over it, live video in the round badge (video-only
    session), "Abrir puerta" behind Quick options;
  - slide to answer: the ring session closed, a new audio+video session connected in 2 s, call screen;
  - push to talk: "Talking - slide up to lock", mic track on;
  - go2rtc killed mid call: retries at 1, 2, 4, 8, 15 s, then kept retrying; go2rtc started again: reconnected by
    itself;
  - Spanish UI (strings, settings screen), the Companion check card ("not installed" on the emulator).
  Bugs found there and fixed: the call timer counted from the ring instead of the answer; signal bars stayed lit after
  the call dropped.
- `./gradlew assembleDebug`: debug APK, 23 MB (ARM only).

## Not tested (needs your hardware or install)

- Anything with the **real WiBox**: the actual event sequence and `call_id`s, the snapshot timing, the camera's
  codecs, **the ONVIF backchannel receiving the phone's audio** (the emulator test proves the mic track is sent, not
  that the WiBox plays it), echo and volume levels at the door.
- **Your Home Assistant**: AlexxIT WebRTC proxying the signed URL (only tested against a copy of its permission check),
  your reverse proxy passing the WebSocket, `command_activity` and notifications from the Companion, the external URL
  from home (NAT loopback).
- **A real phone**: lock screen behaviour, alarm stream ring with Do Not Disturb, vendor battery
  optimisation killing the Companion, real microphone and hardware AEC, Wi-Fi to mobile handover, the real overlay
  permission check against the Companion (on the emulator it said "not installed", which is right there).
- **Media away from home**: go2rtc :8555 reachable from outside with STUN only. If your mobile carrier does
  symmetric NAT, WebRTC without TURN can fail; the app will then show "camera disconnected".
- The GitHub Actions release build (runs on the tag; see below).

## Install

1. Home Assistant: copy `custom_components/wibox_intercom_call` into `config/custom_components/` (or add the repo to
   HACS as a custom repository; it is private, so HACS needs a GitHub token), restart, *Add integration* -> WiBox Intercom
   Call. Pick the event, camera, open door button, door sensor and your `notify.mobile_app_*` phone.
2. Phone: install `wiboxcall-0.1.0.apk` from the release (allow unknown sources). Open it, *Pair this phone*.
3. Home Assistant: integration -> *Configure* -> *Pair a phone*, scan the QR with the app.
4. Companion app: allow *Display over other apps* (the app's settings card links there), and exclude the Companion
   from battery optimisation.
5. *Configure* -> *Test ring*.

The integration needs AlexxIT WebRTC >= 3.7  and go2rtc with the camera stream and
`webrtc.candidates` set to your public address.

## Doubts and decisions to review

- **APK signing**: APKs are signed with a release key made for this project (certificate `CN=WiBox Call`, SHA-256
  `6ae13df2...33d3d3`). The keystore and its passwords are **only** in `~/.android/wiboxcall-release.jks` and
  `~/.android/wiboxcall-release.txt` on the build Mac (and as the `SIGNING_*` repo secrets for CI). **Back them up
  somewhere safe**: without them no future update installs over the current app. The first v0.1.0 APK (debug key, now
  deleted) does not update to this one: uninstall it first.
- **External URL only**: if the external address does not resolve or loop back at home, I need to send the internal URL
  too.
- **Video-only while ringing**: answering costs about a second of reconnection (2 s on the emulator). The
  alternative is one session with audio from the start, at the cost of the ring being ducked and the mic indicator.
- **Offer shape** copied from your card (mic sendonly + video + audio recvonly), not the "audio sendrecv" in the brief.
- **Only `ringing`** starts a ring; `ring_repeated` is ignored.
- The **system user** "WiBox Intercom Call" (read-only group) appears under Settings -> People with "show system
  users"; it is removed with the last intercom.
- **Updater** disabled while the repo is private.
- Frigate links in the history are kept from Reocom (off unless configured).

## Making the repository public

Done after this review (see DECISIONS, "Public repository, history rewritten first"):

- Searched the whole history (`git log -p`) and the tree for the HA host, LAN addresses, tokens and keys, personal
  emails, phone names and the author's entity ids. Found in **commits made since the fork** (tests, report, decisions):
  the Home Assistant host name, the phone's notify service and the WiBox entity ids of the author's house. No tokens,
  keys or LAN addresses of the author's network were ever committed (the test vectors use 192.0.2.x documentation
  addresses; upstream Reocom only has its example 192.168.1.20).
- **The history was rewritten** with `git filter-repo --replace-text` (host -> `ha.example.com`, phone ->
  `mobile_app_my_phone`, entity ids -> `*.my_intercom*`), then `main` and `v0.1.0` were force-pushed. Commit hashes
  in the Phases table above are the rewritten ones. The first v0.1.0 pre-release (built from the old commits, debug
  key) was deleted and published again from the rewritten tag, signed with the release key.
- Entity ids are no longer assumed anywhere (the camera was suggested by a `wifi_intercom` name match): suggestions
  now follow the event entity's device.
- The updater is on and reads this repo's public releases.
- GitHub may keep unreferenced old commits reachable by hash for a while after a force-push; they contained no
  secrets, only the names above.

## v0.1.1: no stream while ringing by default

- New intercom option **Live video while ringing** (default off), sent to the phones in the package (`liveRing`).
  Off: the ring screen shows the snapshot only, and no WebSocket or PeerConnection is opened until the phone answers,
  then one call with video, audio and microphone. On: the v0.1.0 behaviour. Reason: wibox-media opens the intercom bus
  while an RTSP viewer is connected, which can stop the indoor monitor from answering (see DESIGN, "The intercom bus").
- Also fixed: a network change while ringing would have started a session; it no longer does when the option is off.
- **Tested**:
  - 39 integration tests, including the option's default, the settings form and `liveRing` in the ring package.
  - 31 app unit tests, including `RingPolicy` (no session while ringing with the option off) and parsing `liveRing`,
    with a missing field meaning off.
  - On the Android emulator, against go2rtc and a fake Home Assistant that logs every request (app channel and the
    signalling WebSocket):
    - option off: during a 15 s ring, with Wi-Fi and data switched off and on in the middle, the logs show the
      snapshot and polls but **no signalling socket**; the badge shows the snapshot. After the answer there is exactly
      one socket, connected 1.2 s after the swipe, first frame after 1.8 s;
    - option off, ring answered elsewhere (poll says `answered`, as for `physical_handset_answered`) or `missed`: the
      phone stopped ringing and closed, with no socket ever opened;
    - option on: video-only socket while ringing, closed on answer and replaced by an audio+video one.
- **Not tested**: whether the indoor monitor can answer with a real WiBox in either mode. The poll interval (2 s)
  is how long the phone may still ring after the monitor answered.

## v0.1.2: config flow fixes (found on a real Home Assistant)

- No phone is ticked by default any more (v0.1.1 ticked every `notify.mobile_app_*`, watches, Macs and wall tablets
  included).
- The camera is suggested when it is a Generic Camera (another device) on the WiBox's RTSP: matched by the host of
  its stream source against the WiBox device's `configuration_url`, else by the device's name; several candidates, no
  suggestion.
- **Tested**: 44 integration tests. New: Generic Camera matched by host (with a camera on another host and one whose
  source raises), two cameras on the host suggest none, name fallback without readable sources, several named alike
  suggest none, no phone ticked with four mobile_app services. The 3 behaviour tests fail on v0.1.1 and pass now.
  Stream sources are mocked (`async_get_stream_source`), not read from a real Generic Camera.
- **Not tested**: on your Home Assistant. The app is unchanged apart from its version number.

## v0.1.3: family icons

- New icon (see DECISIONS, "Icons"): Home Assistant brand files (`icon`, `icon@2x`, `logo`, `logo@2x`), Android
  adaptive icon with a monochrome layer, legacy mipmaps, a notification small icon (silhouette), ring screen logo, and
  the README header. Kit and preview in `docs/brand/`.
- **Checked**: on the Android 15 emulator, the launcher icon (circle mask), the ring screen and the missed call
  notification's small icon; the 48 px icon and the monochrome layer viewed at real size; 44 integration tests,
  app unit tests and the build pass.
- **Not checked**: themed icons on a real launcher (the monochrome layer was only viewed as an image); how Home
  Assistant shows the brand files (not looked at in a real Home Assistant).

## v0.1.4: simplified icon for small sizes

- The 48 px glyphs could not be told apart. New simplified variant for 64 px and below, also used for Home
  Assistant's `icon.png` / `icon@2x.png` and the notification small icon (see DECISIONS). The launcher icon and the
  HA logo keep the detailed drawing.
- **Checked**: the three icons side by side at real 48 px (detailed vs simplified), the HA icon scaled to 48 px, the
  notification icon; `preview.png` regenerated (now also showing the simplified variant at 128 px). App build and
  tests pass. No code changes.

## v0.1.5: clearer pairing and alert choice

- New pairing step "How to alert this phone when someone rings", per phone, "Both" preselected, "Open the app"
  marked recommended with the Android permission it needs; the paired phone is added to the phones that ring. Every
  step says whether it happens in Home Assistant or on the phone (en, es, ca), and so does the app's pairing help.
- **Tested**: 45 integration tests; new: the pairing flow's alert step (default, order) and a phone paired as
  "notification" getting only the notification while another follows the default. App build and unit tests pass.
- **Not checked**: how the texts look in Home Assistant's dialog (no real HA used).

## v0.1.6: pairing feedback on the phone, audio diagnostics

- From the real test of v0.1.4: after scanning, the phone now shows "Code read. Last step, in Home Assistant: press
  Submit..." and switches to "Paired" by itself when the intercom arrives. The "Display over other apps" notice is
  informative, hidden only when the permission reads as allowed, and no longer next to pairing.
- Silent door audio on a first 4G call: **cause not confirmed, not reproduced**. Added diagnostics (long press on the
  call timer; Settings > Diagnostics > Share) and one automatic retry when video plays but no audio byte arrives
  within 6 s. See DECISIONS for the analysis.
- **Tested** on the Android 15 emulator with go2rtc and a fake Home Assistant:
  - pairing: code pasted -> "Code read" screen; "Check again" with nothing sent shows the "nothing yet" hint; the
    intercom sent the way Home Assistant's "open the app" does -> back on the screen it reads "Paired. This phone now
    has: Emulador.";
  - Settings: the overlay notice below the talk settings, the diagnostics card, the share button opening the share
    sheet;
  - a call to a go2rtc stream without audio: retried once after 7 s (`tracks=V- frames=170 audioBytes=-1`), not
    again; the overlay and the log show the counters;
  - a normal call: no retry, log shows `tracks=VA audioBytes=93184 codec=audio/PCMA level=0.123` after 11 s.
  - 45 integration tests, 34 app unit tests (new: the silent-audio rule and the diagnostics line).
- **Not tested**: the original 4G case on the real phone (the next time it happens, share the diagnostics).

## v0.1.7: the ring sounds in Do Not Disturb

- **Silent ring, cause confirmed** on the real phone (Android, Do Not Disturb in priority mode): logcat showed the ring
  stopping at "Do Not Disturb" (off by default), then, with it on, at "silent mode" because Do Not Disturb reports the
  ringer as silent (`ring silent (silent mode) dnd=2 ringer=0 alarmVol=3/7`). Fixed (see DECISIONS).
- **Tested on the real phone** (locked, Do Not Disturb on, test ring from Home Assistant, release build installed over
  the paired app): `ring sound dnd=2 ringer=0 alarmVol=3/7 at 146 ms`; the owner confirmed sound and vibration.
- **Black screen over the lock screen**: not reproduced in three test rings on the same phone; recorded as not
  confirmed. The ring screen already paints at once with a placeholder (screenshots of the locked phone and the
  emulator), the snapshot arrives later.
- New: Settings warns when the alarm volume is 0 or Do Not Disturb would silence rings; diagnostics share the last
  hour and log each ring decision.
- **Not tested**: the warnings on the real phone (its alarm volume is not 0 and the ring now goes through DND).

## v0.1.8: calls free the intercom bus, automatic opening tested end to end

- **Tested on the Android 15 emulator** (go2rtc, fake Home Assistant, package with `maxCall` 30):
  - the bar "The call ends in N s" with "Keep going" from 20 s; hung up at 30 s ("call ended by the app: time limit
    30s", `peer connection CLOSED`), go2rtc consumers 0, "Call ended after 0:30..." with "Call again";
  - "Call again", then "Keep going" at the warning: limit counted again, hung up 30 s later;
  - Home: hung up ("screen left"), consumers 0; back from the launcher: "screen back: calling again", consumers 1;
  - Wi-Fi and data off during a call: quiet retries, then "call ended by the app: no network for 20s"; network back:
    no reconnect, consumers 0;
  - test of the automatic opening: the fake Home Assistant received `open_test`; without an opening, "Last test: did
    not open" after 10 s with the help text; with the Home Assistant app's `command_activity` simulated by adb (a
    probe sealed with the phone's key), the test screen "It works" and Settings "Last test: it works (date)"; a probe
    an hour old shows "Opened, but not by a valid test" and does not change the result.
  - 48 integration tests (new: `maxCall` in the package and its range, `open_test` from the app, the options action),
    38 app unit tests (new: limit, clamp, package, probe age).
- **Tested on the real phone** (release build over the paired app): the permission button first opened the list of
  every app ("Mostrar sobre otras aplicaciones"), since Android ignores `package:` there for another app; changed to the
  Home Assistant app's details, which then opened. "Test the automatic opening" against the production Home Assistant
  (older integration): the banner says the integration must be updated, and the last result is kept.
- **Not tested**: the whole test through a real Home Assistant (needs this integration version installed, not done on
  the production Home Assistant), and the call limit on the real phone.

## v0.2.0: first stable release

- Normal release (Latest) so HACS shows versions; the release workflow now creates normal releases.
- Maximum call length default 150 s (firmware `rtsp_intercom_line_max_seconds` stays 180); README/DESIGN recommend
  maximum call length = firmware value - 30.
- **Tested**: 48 integration tests, 39 app unit tests (new: the updater picks a normal release after pre-releases);
  after publishing, GitHub's `/releases/latest` is v0.2.0 (normal, not pre-release) and the updater's rule (newest
  non-draft release from `/releases?per_page=10`) applied to the live list picks v0.2.0 with
  `.../download/v0.2.0/wiboxcall-0.2.0.apk`.
- **Tested on the real phone** (0.1.8 installed): Settings > About > Check for updates offered "0.2.0" with the
  release notes; "Download and install" asked for "Install unknown apps" (already allowed), downloaded the APK, Play
  Protect said it looks safe, the owner tapped Install, and the phone now runs 0.2.0.

## v0.3.0: description, messages at the door, last ring

- `wibox_intercom_call.set_description`: the text reaches the phones of the ring sealed in `poll`; the app shows it on
  the ringing screen under the name, on the call screen when it comes late, and in the history.
- `wibox_intercom_call.play_message`: text to speech or a file, PCMA 8 kHz mono, at most 15 s, to the camera's
  backchannel through go2rtc; ready-made quick options (not set up by themselves), one opening the door after it.
- Sensor "Last ring" and image "Photo of the last ring" per intercom, kept across restarts.
- **Tested** (no WiBox, no production Home Assistant, no phone):
  - 61 integration tests (13 new: the description to every phone of the ring and late after the answer, the history
    results for each way of answering, missed, duration, the photo, restart, ffmpeg conversion to A-law 8 kHz mono
    cut at 15 s, the go2rtc requests and the served WAV, a camera without two-way audio, the ready-made options);
  - app unit tests (new: the description kept with the ring and arriving after the answer) and the debug build;
  - in Docker with the real go2rtc v1.11.0, Home Assistant stable and AlexxIT/WebRTC v3.7.1
    (`ci/canary/backchannel_canary.py`, also in the CI canary): a text to speech message through the integration's
    `play_message` code reached a fake camera's ONVIF backchannel (go2rtc sent `Require:
    www.onvif.org/ver20/backchannel`, set up only the sendonly audio track) as PCMA, 1.15 s received for a 1.27 s
    message; a 20 s file arrived as 14.98 s; go2rtc closed the RTSP session 1.1 s after the last packet both times.
    The call canary still passes in the same environment.
- **Pending, to do together on the real intercom**:
  - a message through the WiBox: does its panel play audio **without an active call**, and with a call on (the
    message then shares the call's RTSP session)? Is the volume and the 8 kHz PCMA fine?
  - the bus: does the panel stay free a second after the message ends, and does the indoor monitor still answer?
  - the ready-made "open: leave it on the stairs" (message, then the door);
  - the description on the real phone (ringing screen, late on the call screen, history) with a real AI automation;
  - the "Last ring" sensor and photo after real rings (answered on the phone, the handset, the door, missed).

## v0.3.1: message options, messages without a call

- Message quick options (message, "Message + open the door", "Wait before opening" 1 s by default, 0-5 s; hold to
  confirm always on for those that open), eight ready-made messages (en/es/ca) replacing the three of v0.3.0, up to
  four quick options, and the app's main screen with the message buttons and no stream.
- **Tested** (no WiBox, no production Home Assistant, no phone):
  - 64 integration tests (new: the order audio end -> wait -> door through the app channel, the ready-made list and
    its marks, editing the text before saving with hold kept on, the eight presets in three languages, the phone
    told which options are messages);
  - 42 app unit tests (new: message and door flags, four options kept) and the debug build;
  - on an Android emulator (not a phone), with a test package: four chips side by side fit on the call screen opened
    by hand (no ring), with speaker / speaker + door marks; opened from the launcher, the main screen shows only the
    message options and "View and talk", the log says "main screen: no stream", and a press is sent over the sealed
    channel (Home Assistant unreachable on purpose there, so the app showed "Home Assistant could not be reached").
- **Pending, with the real intercom**: a message option from the main screen and from a ring; "Le abro" opening the
  door after the message with the 1 s wait (is the end of the message heard?).

## v0.3.2: fixed Open door button, ready-made messages by ticking, previews

- "Open door" is a fixed button (hold to confirm) on the ring, call and main screens, using the intercom's open door
  entity (new sealed message `open_door`); it is no longer a quick option. On start the integration removes the old
  "Open door" quick option (an action pressing that entity). New intercoms get no quick option.
- Configure: ready-made messages with tick boxes (several at once, up to the free places), then a form for each;
  lists and forms show the button label and the full text apart; "Listen on" previews in a form.
- `preview_message` and, in the app, a long press (or the play button on the main screen) to hear a message on the
  phone (new sealed message `preview`, a 16-bit WAV of the door's audio).
- **Tested** (no WiBox, no production Home Assistant, no phone):
  - 69 integration tests (new: the old Open door option removed while others stay; the fixed button over the sealed
    channel; ticking presets, too many refused, each checked in turn; "Listen on" plays and comes back without
    saving; the eight Spanish texts exactly as agreed; `preview_message` with real ffmpeg: same text to speech call,
    cut at 15 s, a PCM 8 kHz WAV on the media player and nothing sent to go2rtc; the phone's preview sealed);
  - 43 app unit tests and the debug build;
  - on an Android emulator (not a phone) against a local fake Home Assistant: the ring screen shows "Abrir puerta"
    above "Opciones rapidas"; the main screen shows "Abrir puerta", the messages with a play button each and "View
    and talk"; the play button sent `preview` and the phone played the WAV as media (AudioAttributes USAGE_MEDIA
    seen in dumpsys); holding "Abrir puerta" sent `open_door`.
- **Not tested**: the upgrade migration on your Home Assistant; "Listen on" with a real media player and real text
  to speech; the open door button with the real WiBox.

## v0.3.3: direct call again, previews in the browser, options fetched by the app

- Opening the app by hand goes straight into the call again (with the fixed Open door button and the quick options);
  the messages screen without video is an app setting ("When the app is opened": Direct call, the default / Messages
  screen (no video)).
- The app's message preview (play button, long press) and its sealed `preview` message are removed.
- Configure: "Preview" in the message form shows a step with a signed link (authSig, 10 minutes) to the WAV, for the
  browser; "Listen on" kept (documented with browser_mod). The quick options header says where previews are.
- New sealed message `config`: the app fetches the intercom's package when it opens and when it comes back to the
  foreground.
- The "listen" and "presets" labels: Home Assistant's translation loader returns them in en/es/ca for every field of
  the quick forms (new test). If a browser still shows raw names after updating, it is the browser's cached
  translations: reload the page (Ctrl+F5) after restarting Home Assistant.
- **Tested** (no WiBox, no production Home Assistant, no phone):
  - 71 integration tests (new: preview step with a signed link that plays without login and is refused without the
    signature, back to the form with the typed values, nothing saved and nothing to go2rtc; "Listen on" empty again
    after a preview; every quick form field translated in three languages; the `config` message returns the current
    options; `preview` from the app now refused);
  - 43 app unit tests and the debug build;
  - on an Android emulator against a fake Home Assistant: opened by hand it went straight into the call with "Abrir
    puerta" and three message buttons, already the ones the fake Home Assistant answered to `config` (new name and a
    new option); with "Messages screen (no video)" chosen in Settings it showed that screen; after changing the
    options in the fake Home Assistant, going home and back showed the new ones (one `config` request).
- **Not tested**: the preview link in a real browser against a real Home Assistant, browser_mod.

## v0.3.4: preview link fixed, preview page, message audio quality

- **Preview link bug reproduced** with Home Assistant's real frontend (2026.12.3, canary Docker + Playwright): the
  href in the page was right (`/api/wibox_intercom_call/preview/<token>.wav?authSig=...`), but clicking it went to
  `/home/dashboard?authSig=...`: the frontend's router catches clicks on links to its own host and, not knowing the
  path, falls back to the default dashboard keeping only the query. The underscores were not the cause. A link with
  `target="_blank"` is left to the browser; translations cannot hold HTML (`Translation error: INVALID_TAG`), so the
  whole `<a>` is the `{link}` placeholder, its text translated by the integration.
- The link now opens a minimal page (signed, 10 minutes) with `<audio controls autoplay>` loading the WAV (signed,
  `Content-Disposition: inline`).
- Message audio: voice speed option (default 0.8x), voice band, compressor, -3 dBFS peak, 0.4 s / 0.2 s margins,
  repeat once or twice; the same for play_message, options and previews.
- **Tested**:
  - 74 integration tests (new: a 0.45 s full-scale "voice" with 50 ms lead, like Piper's "Ahora bajo.", comes out
    with at least 0.51 s of voice at 0.8x, peak <= -2 dBFS and above -4.4 dBFS, 0.4 s of silence first and 0.2 s at
    the end; a quiet voice is raised; repeat adds the voice again after 0.7 s and is skipped when it would pass 15 s;
    an engine with a speed option is asked for it and ffmpeg is not used to slow it; the preview page and inline WAV
    with and without signature);
  - canary locally (Docker, Home Assistant 2026.12.3, real frontend, Chromium): the preview canary (new, in CI too)
    clicks the link, a new tab opens the page, its audio element loads a 2.1 s WAV (200 audio/wav inline) and plays;
    the configuring page does not move. The backchannel canary still passes (2.05 s received for a 2.12 s message,
    20 s file cut at 14.98 s).
- **Not tested**: with real Piper and the real intercom (how the slower, normalised voice sounds at the door).

## v0.3.5: hold to confirm explains itself

- Buttons that need a hold (fixed "Open door", message + open the door, actions marked hold) show "Hold" under the
  name. A short tap: short vibration, "Hold to open" (or "Hold to confirm") in amber on the button for 2 s, the fill
  runs back. A full hold: confirmation vibration, "Opening..." while Home Assistant is asked, then "Done" with a tick.
- Hold time 1 s by default (was 0.7 s), 0.5-2 s in the app's Settings, "Hold to confirm".
- **Tested**:
  - 48 app unit tests (new HoldTime: default 1 s, clamp to 0.5-2 s on 0.1 s steps, a tap shorter than the hold is
    not a confirmation, unwind time, slider steps);
  - on the emulator with a fake Home Assistant (no WiBox, no real HA, no phone): the hint under "Open door"; a tap
    showed "Manten pulsado para abrir" and sent nothing; a 1.4 s hold at 1 s sent one open_door, the button showed
    "Abriendo..." then "Hecho" with a tick; with 2.0 s set, 1.4 s sent nothing and 2.4 s opened; with 0.5 s set
    and back to the screen without reopening it, 0.8 s opened. That last case first failed (the time was read when
    the button was built) and was fixed to read it at each press.
- **Not tested**: on a real phone (how the vibrations feel), the message + open the door button on screen (same
  code path as the fixed button, not in the fake config).

## v0.3.6: user manual and screenshots

- README reorganised for third parties (what you need, installation, setup, daily use, automations, troubleshooting),
  with 19 screenshots in `docs/screenshots/` (all under 300 KB), and a Spanish quick guide in `docs/GUIA.md`.
- Screenshots: phone (motorola edge 70, app 0.3.5): ringing over the lock screen (a test ring sent by the owner from
  Home Assistant, declined from the phone without answering), call with video, short tap hint on Open door, messages
  screen, settings (two), history; emulator with the fake Home Assistant: fill / Opening... / Done, Code read; Home
  Assistant (canary Docker, Playwright): add the intercom, Configure menu, quick options, ready-made messages, a
  message that opens the door, message form with Preview, preview step, preview page, Phones and settings, a card
  with the last ring sensor and photo.
- Every screenshot with a camera image (ringing thumbnail, call video, history photo) was blurred and checked by eye.
- No code change; the version number only.

## v0.3.7: rings delivered at once

- `command_activity` (ring, test screen, `send_doorbells` direct) now with FCM `priority: high` and `ttl: 0`; a real
  ring had arrived 19 s late as a normal priority push.
- The ring notification no longer waits for the snapshot: it goes out right after the app is opened, and is updated
  with the picture (same tag, `alert_once`) unless the ring has ended meanwhile.
- App diagnostics log: "intent arrived at HH:mm:ss.SSS" and "ring package issued ... intent N ms later".
- **Tested**: 76 integration tests (new: priority/ttl on every ring push, test screen and direct `send_doorbells`;
  the notification is out before a slow snapshot and the picture does not bring back an answered ring); app unit
  tests and debug build.
- **Not tested**: a real ring on the real phone in Doze (the owner's WiBox, Home Assistant and phone were not touched).
