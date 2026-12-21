# Decisions

Each entry: the decision, the alternatives, and why. Ask me to revisit any of them.

## Names

- **Decision**: repo `cmos486/wibox-intercom-call`, folder `~/Documents/tmp/wibox-intercom-call`, domain
  `wibox_intercom_call`, package `es.cmos486.wiboxcall`, app name "WiBox Call", pairing prefix `wiboxcall1`.
- **Alternatives**: "Wiboxcom" / `app.wiboxcom` (first brief).
- **Why**: the names you gave in your follow-up message.

## How the app phases were committed

- **Decision**: the integration is one commit (F1+F2), and the app is one commit covering F1 to F4.
- **Alternatives**: one commit per phase for the app too.
- **Why**: removing the Baichuan stack and adding WebRTC are both changes to the media code in `CallActivity`. An
  app that compiles after F1 but has no media would have been throwaway code. The integration did go phase by phase.
  Each commit was checked: integration tests pass, the app compiles, and the app unit tests pass.

## WebRTC library: io.getstream:stream-webrtc-android 1.3.10 (+ -ui)

- **Alternatives**: building libwebrtc yourself (hours, gigabytes); `org.webrtc:google-webrtc` (abandoned in 2022);
  `com.dafruits:webrtc` (smaller community).
- **Why**: a maintained prebuilt libwebrtc on Maven Central (Apache-2.0), with the standard `org.webrtc` API. It also
  ships `VideoTextureViewRenderer`, a TextureView, which keeps Reocom's round-badge trick (clip and move the video over
  the ring screen).

## Offer shape: mic sendonly + video recvonly + audio recvonly (not one audio sendrecv)

- **Alternatives**: the brief's "video recvonly, audio sendrecv".
- **Why**: this is the exact shape of wibox-intercom-video-card, which already works with your go2rtc and WiBox
  backchannel. One sendrecv line might not map onto the RTSP producer plus the ONVIF backchannel the same way. Not
  tested on the WiBox: kept the known-good shape.

## While it rings: snapshot only by default (v0.1.1)

- **Decision**: a ringing phone opens no WebSocket and no PeerConnection unless the intercom option "Live video while
  ringing" is on (default off). Answering starts one call with video, door audio and microphone.
- **Alternatives**: always live video (v0.1.0); the option per phone in the app's settings.
- **Why**: with wibox-media an RTSP viewer opens the intercom bus line, so a phone watching while the panel rings can
  stop the indoor monitor from answering. The option lives **in the integration** and goes in the package (`liveRing`)
  because the bus is a property of the intercom, not of a phone: one phone with it on blocks the monitor for the whole
  house, so it is set once, by whoever administers Home Assistant, for every phone. Packages without the field
  (v0.1.0) mean off.

## With live video while ringing: video only, answering reconnects with audio

- **Alternatives**: one call from the start, with the mic track disabled and the door audio muted.
- **Why**: Reocom keeps the door's sound and the microphone off while ringing, so a voice-call stream does not turn
  the ring down and the mic indicator does not light up. With libwebrtc, an audio transceiver can start the audio
  device module (playout and recording) as soon as the call connects, even with the track disabled. go2rtc cannot
  renegotiate, so adding audio later means a new call. The cost: about a second without new frames after you answer.
  The last frame stays on screen meanwhile. To verify on the phone.

## Signing: a system user in the read-only group

- **Alternatives**: (a) an admin user: works, but too much power; (b) a custom group with a policy for one camera:
  Home Assistant has no supported API to create groups, and writing `auth` storage by hand is fragile; (c) a long-lived
  token in the integration options: you would have to make it by hand, and it would be unlimited.
- **Why**: `async_create_system_user(group_ids=["system-read-only"], local_only=False)` plus one system refresh token.
  The user cannot change anything, never shows on the login screen, and a signature only opens one path with one
  query for 5 minutes. AlexxIT 3.7.1 accepts it: the user is active and may read the camera. The user is removed with
  the last intercom.

## Signature lifetime 5 minutes, renewed over the app channel

- **Why**: the signature is only checked when the socket opens. A ring package is fresh for 90 s; reconnections and
  late answers get a new one with the `webrtc` message. Short enough that a leaked URL is useless soon after.

## The phones get Home Assistant's external URL (prefer_external)

- **Alternatives**: the internal URL, as in Reocom (VPN use); sending both and trying them in order.
- **Why**: the requirement is "at home and away without VPN". The external URL (your Home Assistant behind a reverse
  proxy) also works from home if the router does NAT loopback or split DNS. If it does not, this is the first thing to
  change: send both URLs.

## The app webhook accepts requests from outside (local_only=False)

- **Alternatives**: local only (Reocom).
- **Why**: away from home the app posts through the reverse proxy. Every message is sealed with the phone's key,
  timestamped and checked for replay, so being reachable gives nothing to someone without a key.

## The snapshot reaches the app over the sealed channel

- **Alternatives**: the notification image URL (needs a Home Assistant login the app does not have); putting it in
  the package (too big for FCM).
- **Why**: the app asks with `snapshot` and gets the JPEG sealed. Before taking a new picture, the integration drops
  the old one, so the app never shows the last ring's picture. The app asks up to 6 times, 1 s apart.

## command_activity first, snapshot afterwards

- **Why**: taking the snapshot can take up to about 2 s (retries for the WiBox's empty first picture). The call screen
  should not wait for it, and it starts its own video anyway. The notification (with picture) follows.

## Default ring mode "both"

- **Alternatives**: "notify" (Reocom's default).
- **Why**: the requirement is a real call screen that opens by itself. The notification stays as a fallback for when
  the Companion lacks "Display over other apps".

## Missed call: one notification, not two

- **Decision**: in modes open_app/both, the app posts the missed call notification and Home Assistant clears its own.
  In mode notify, Home Assistant replaces the ring notification with "Missed call" plus the picture.

## Only `ringing` starts a ring

- **Alternatives**: also `ring_repeated`.
- **Why**: the brief says so. A second `ringing` with the same `call_id` is ignored (no second ring); one with a new
  `call_id` starts a new ring. `ring_repeated` and the other types are ignored.

## No entities

- **Why**: Reocom's entities were all Reolink (volumes, chime, alarms). The WiBox firmware already exposes its own
  entities over MQTT. The integration has services, events and config/option flows only.

## Echo cancellation on by default

- **Alternatives**: off (Reocom's default, for its own microphone capture).
- **Why**: libwebrtc's AEC is good and the browser card uses it. The door is also turned down to 30 % while you talk.
  The setting is kept in the app.

## Updater on, reading the public release list (pre-releases included)

- **Alternatives**: `/releases/latest` (skips pre-releases, and every release here is a pre-release); off (it was off
  while the repo was private, since GitHub answers 404 to an anonymous client).
- **Why**: the repo is public now. The app reads `/releases?per_page=10`, skips drafts, takes the highest version and
  only downloads an `.apk` from this repo's own release downloads. Android refuses an update signed with another key.

## Manual camera mode removed

- **Why**: it connected to a Reolink by address and login. WebRTC through go2rtc needs Home Assistant's signed proxy,
  so there is no standalone equivalent.

## Kept from Reocom although not Reolink-specific

- Frigate recording link in the history (optional, off unless set).
- CallMode (call audio mode with the loudspeaker), ported from patrick11994's Java to Kotlin (Apache-2.0, see NOTICE).

## Build: local SDK and CI

- **Decision**: built locally with Homebrew openjdk@17 and android-commandlinetools (SDK 35). GitHub Actions builds
  too: `tests.yml` runs the tests and a debug build; `release.yml` attaches an APK to a `v*` tag.
- **Release signing**: one release keystore, generated locally, kept **outside the repo**, and given to CI as the
  `SIGNING_*` repository secrets; `release.yml` signs every tagged APK with it. Alternatives: the debug key (each CI
  runner makes its own, so no update would install over another); committing a keystore (anyone could sign "updates").
  If the keystore is lost, users must uninstall and install again.

## Signalling verification without the doorbell

- **Decision**: `scripts/signalling_check.py` (aiortc) runs the same offer and messages against a local go2rtc
  (binary, no Docker; Docker was not running). The Kotlin session was also run on an Android emulator against the same
  go2rtc (see REPORT for what was and was not proven).

## Entity ids are never assumed

- **Decision**: every entity is picked in the config flow. Suggestions only: the `*_call_event` event entity if there
  is exactly one, then the `*_open_door` button and `*_door_unlocked` sensor **on the same device** (entity
  registry), else by those firmware suffixes when unique, else nothing. The camera (v0.1.2): on the same device; else
  the camera whose `stream_source` has the host of the WiBox device's `configuration_url` (wibox-media publishes
  `http://<ip>`), the usual Generic Camera on `rtsp://<ip>:8554/live`; else, if no source matched, the only camera
  whose id or name contains the device's name. Two or more candidates at a step: no suggestion. Phones: **none ticked
  by default** (v0.1.0 ticked every `notify.mobile_app_*`, watches and computers included). The app never knows entity ids: it gets the
  signed path from Home Assistant.
- **Alternatives**: matching the author's entity names (what v0.1.0 drafts did through a `wifi_intercom` camera match).
- **Why**: renamed entities, several cameras and several WiBoxes must all work.

## Public repository, history rewritten first

- **Decision**: before making `cmos486/wibox-intercom-call` public, the commits made since the fork were rewritten
  (`git filter-repo --refs <fork point>..main --replace-text`; Reocom's own GitHub-signed commits were left untouched) to swap the author's Home Assistant host, phone notify service and entity ids for
  generic examples (`ha.example.com`, `mobile_app_my_phone`, `camera.my_intercom`...). Then main and the tag were
  force-pushed, the old v0.1.0 pre-release was deleted and made again, and the visibility was changed with
  `gh repo edit --visibility public` (done 2026-12-19, after the v0.1.0 pre-release was rebuilt with the release key).
- **Alternatives**: a fresh repo with one squashed commit (loses Reocom's history and attribution); leaving the history
  (the data would stay public in old commits).
- **Why**: the brief asks for no personal data in the public history. Reocom's upstream commits only hold Reolink
  example addresses (192.168.1.20), which are not personal and were kept. Commit author emails were kept, as asked.

## Icons: one family system for the WiBox projects (v0.1.3)

- **Decision**: a shared icon kit (master in wibox-media `docs/brand/`, copied into each repo's `docs/brand/`): a
  rounded teal tile, the WiBox module drawn simply (slightly tall box with depth, Wi-Fi mark, LED, slider button,
  vents), and an amber badge with the project's glyph: chip with `<>` (firmware), screen with play (card), door and
  handset (this repo). Flat, thick round outlines (14 px at 512) so it reads at 48 px. No Fermax marks.
- **Palette**: tile `#23707A`, ink `#10292E`, body `#F7F5F0`, body side `#CBD9DB`, accent `#FFB238`.
- **Alternatives**: a dark tile (disappears on Home Assistant's dark theme) or a white one (disappears on the light
  theme), each needing `dark_*` variants; the green door icon of v0.1.0 (no family resemblance).
- **Why**: the mid teal contrasts with both HA backgrounds (`#F5F6F7`, `#111418`), so one icon set serves both
  themes and no `dark_icon`/`dark_logo` is shipped. The HA `logo` is the transparent mark (module + badge), whose
  light body and amber badge read on both themes.
- **Android**: the adaptive icon uses PNG layers per density (foreground = the mark drawn at 72 of 108 dp, background =
  the tile colour, monochrome = the mark's silhouette for themed icons) plus legacy square/round 48 dp PNGs. The
  notification small icon `ic_stat_wibox` is the same silhouette (white on transparent, ink details as holes), and
  the ring screen shows the mark on a tile-coloured disc with amber rings. PNG instead of vector drawables: one
  pipeline (`docs/brand/build.py`: rsvg-convert + ImageMagick) for every output, no hand-made SVG to VectorDrawable
  conversion. `docs/art/make_art.py` no longer writes the launcher icon.
- **Handset glyph**: the Material Design "phone" path (Apache-2.0, like the rest of the in-app art).

## Icons: a simplified variant for 64 px and below (v0.1.4)

- **Decision**: `template-small.svg` with the module as a plain silhouette, a badge of about 55 % of the icon and a
  thick glyph without fine details (`glyphs/<project>-small.svg`). Used for the 64 and 48 px exports, the preview's
  48 px column, the Android notification icon (24 dp), and **Home Assistant's `icon.png` / `icon@2x.png`**. The
  detailed icon stays for the logo, the 128 px and larger exports and the Android launcher (drawn at 48 dp = 96 to
  192 px on real screens).
- **Why for HA's icon**: Home Assistant shows the integration icon at about 40 to 48 px; side by side at 48 px the
  detailed glyphs (chip, screen, door) blur together and the simplified ones stay distinct.
- **Alternatives**: one icon for every size (v0.1.3: the glyphs were indistinguishable at 48 px); simplifying the
  only icon (loses the module's details at large sizes).

## The ring mode is chosen per phone, while pairing (v0.1.5)

- **Decision**: pairing ends with a step "How to alert this phone when someone rings" (open the app (recommended),
  notification, both (default)), stored per phone in `phone_ring_modes`; the phone is also added to the phones that
  ring. The intercom's ring mode in *Phones and settings* stays as the default for phones without their own choice
  (v0.1.4 installs keep working unchanged). Every pairing step says where it happens (in Home Assistant / on the
  phone), and the old post-pairing menu is reworded as a one-time "send the intercom to the phone", which it always was.
- **Alternatives**: only rewording the global setting (the title "this phone" would be false); dropping the global
  setting (would change existing installs).
- **Why**: users read the post-pairing menu ("open the app" / "send a notification") as the ring mode choice. Asking
  it there, for that phone, matches what they expect, and a watch or a tablet can be set to notification while the
  phone opens the app.

## Pairing on the phone waits for Home Assistant's last step (v0.1.6)

- **Decision**: after the scan the app no longer closes the pairing screen: it says "Code read. Last step, in Home
  Assistant: press Submit..." and turns into "Paired" by itself when an intercom sealed for this phone arrives
  (checked every 1.5 s and on return to the screen; a "Check again" button too). The app cannot ask Home Assistant
  anything before it has an intercom (it does not know its address yet), so "arrived" means "stored on the phone".
- **"Display over other apps"**: reading another app's app-op is best effort and was wrong on a real phone (permission
  allowed, notice shown). Only a clear "allowed" hides the notice; otherwise it is an informative note ("if you already
  allowed it, ignore this note"), moved below the talk settings, away from pairing.

## Silent door audio on a first call: diagnostics and one retry (v0.1.6), cause not confirmed

- **Seen**: one first call over 4G with video and no door audio; the next call was fine. **Not reproduced** (emulator
  against go2rtc: audio always arrived).
- **What it is not**: since v0.1.1 an answered call is one session, with audio and video bundled on one ICE transport,
  so "ICE connected video before audio" or a renegotiation on answer cannot happen. **Likely**: go2rtc or the WiBox
  not sending audio on the first consumer (the first viewer may be the one that opens the RTSP stream, and the firmware
  opens the bus line then), or local playout (audio device module, audio mode). The new diagnostics tell these apart:
  `audioBytes` stays 0 when nothing arrives; bytes rising with no sound points at playout.
- **Decision**: stats every 2 s (ICE and connection state, tracks received, video frames decoded, audio bytes, packets,
  level, codec, RTT), shown over the video with a long press on the call timer, and written every 10 s plus every
  connection event to a small log (128 KB, no keys or addresses) shared from Settings > Diagnostics. If, in a call
  with sound, video frames arrive but no audio byte after 6 s, the call is started again, once per call.
- **Alternatives**: an always-on overlay (clutters the call); retrying until audio arrives (a camera without audio
  would loop).

## The ring is heard in Do Not Disturb by default (v0.1.7)

- **Seen on a real phone kept in Do Not Disturb (priority mode, alarms allowed)**: the ring screen woke the phone but
  never made a sound or vibrated. **Confirmed cause** (logcat, two gates in `RingPlayer.start`): "Ring during Do Not
  Disturb" was off by default, so the ring returned before playing; with it on, Android also reports the ringer as
  silent in Do Not Disturb (`dnd=2 ringer=0`), so the "respect silent mode" check cut it again.
- **Decision**: "Ring during Do Not Disturb" is on by default (a doorbell is like an alarm, and the sound already goes
  over the alarm stream); when Do Not Disturb is on and the ring may go through it, the silent-mode check is skipped.
  Settings warns when the alarm volume is 0 or when Do Not Disturb would keep rings quiet. Every ring logs its
  decision (`ring sound|silent|vibrate only`, DND filter, ringer mode, alarm volume) to the diagnostics log, and the
  shared diagnostics cover the last 60 minutes.
- **Alternatives**: asking for Do Not Disturb access (not needed: alarms pass a priority Do Not Disturb that allows
  them, and "total silence" blocks alarms anyway); keeping the old default (the person never hears the door).

## Black ring screen over the lock screen: not reproduced (v0.1.7), cause not confirmed

- **Seen once**: on a locked phone the ring showed the status bar and a black, unresponsive screen. **Not reproduced**
  in three test rings on the same phone (cold start, warm process, app in the background) nor on a PIN-locked
  emulator: the window was shown over the keyguard (`isKeyguardShowing=true`, focus on the call screen) each time.
- **Checked**: `setShowWhenLocked`/`setTurnScreenOn` are called in `onCreate` before the content is set; the ring
  screen draws its controls and a placeholder right away and the snapshot loads on a background thread, so nothing on
  the main thread waits for the network. If it happens again, the diagnostics log of that hour says when the ring
  arrived and what the screen did.

## Calls end by themselves so the intercom bus is freed (v0.1.8)

- **Decision**: maximum call length as an intercom option (`max_call_seconds`, default 180, 30-600), sent as `maxCall`;
  warning 10 s before with one "Keep going" (the count starts again, once); at the limit the app closes the session
  and shows "Call again" (no automatic reconnect). Leaving the screen (`onStop`) hangs up at once and calls again when
  the screen comes back (as opening the app does); 20 s without network hangs up and does not reconnect by itself.
- **Alternatives**: a grace period before hanging up in the background (simpler to reason about without one: nobody
  can talk to a stopped screen, and the call comes back on return); counting the limit per reconnection (a flaky
  network would then never end a call).
- **Firmware**: recommend `rtsp_intercom_line_max_seconds` = maximum call length + 30 s, so the app always ends first.

## Automatic opening tested end to end (v0.1.8)

- **Decision**: a new sealed app message `open_test`; Home Assistant answers with a `command_activity` to that phone for
  `OpenTestActivity`, carrying a sealed, recent probe. The test counts as working only if that screen opens within 10 s
  with a valid probe; the result and date are kept and shown in Settings, and the same test can be sent from the
  integration's options. The permission button opens, for the installed Home Assistant app
  (`io.homeassistant.companion.android` or `.minimal`; the beta is the same package), its **app details on Android 11+**
  and `ACTION_MANAGE_OVERLAY_PERMISSION` with `package:` before: on the real phone (Android 15) the overlay intent with
  `package:` of another app resolved but showed the list of every app, so the asked-for fallback never triggered.
- **Alternatives**: keep reading the app-op (wrong on a real phone); have the phone report the result to Home Assistant
  (not needed: the person looks at the phone).
- A screen that opens after the 10 s still records "it works" (the latest fact wins); the test button works without
  the Home Assistant app installed, and then fails, which is the right answer.

## Normal releases from v0.2.0 (v0.2.0)

- **Decision**: v0.2.0 is the first stable release, published as a normal release marked Latest; from now on releases
  are normal, and pre-releases only when asked for something experimental. The release workflow creates the release
  with `--latest`. Reason: HACS lists versions only from normal releases (with only pre-releases it shows commits).
- The app's updater reads GitHub's release list (not `/releases/latest`), skipping only drafts, so it takes normal
  releases and pre-releases alike (unit test with a normal release after pre-releases; checked against the live list).

## Maximum call length 150 s by default, firmware untouched (v0.2.0)

- **Decision**: the firmware keeps `rtsp_intercom_line_max_seconds` at its default 180; the app's default maximum call
  length becomes 150 s, so the app always hangs up first. Recommendation in README and DESIGN: maximum call length =
  `rtsp_intercom_line_max_seconds` - 30 (replaces the v0.1.8 advice of raising the firmware value).
- An intercom whose options were already saved in v0.1.8 keeps the value saved then (180 if the default was kept):
  change it in Configure > Phones and settings.

## Compatibility CI: canary, upstream watch, proposed fixes (CI only, no release)

- **Shared toolkit**: the Docker environment, its API setup, the upstream watch and the issue helpers live in `ci/` here
  and the card checks them out at a pinned commit. Alternatives: a reusable workflow (it cannot run the card's own
  Playwright step inside the same job as the environment) or a copy in each repository (two copies drift).
- **Watch state in a pinned issue** ("Upstream versions (state)"), not in a committed file: the watch then never pushes
  to `main`, and the state is easy to edit by hand to replay a version.
- **The signed URL comes from a CI-only helper component** (`ci/canary/wibox_canary`) that calls the integration's own
  `Signer`: no test endpoint in the shipped integration, and the same user, token and signing as the app gets. Setting
  up a full intercom entry would need the WiBox firmware's entities.
- **Home Assistant**: only `stable` by default (an older version by hand with `ha_version`). A second version doubles
  the run for little: the API the canary uses changed rarely. Can be turned into a matrix later.
- **Proposed fixes**: Claude only edits and tests; the workflow commits as `github-actions[bot]` and opens the PR, so
  the title, the branch and "never merge" are fixed in the workflow, not left to the model. One attempt per upstream
  version (label `claude-fix-attempted`). Skipped with a warning without `ANTHROPIC_API_KEY`.
- **Actions pinned by commit** in the new workflows (checkout v7.0.1, setup-python v7.1.0, upload-artifact v7.0.2,
  claude-code-action v1.0.298); permissions are set per job, the workflow default is none. The older workflows
  (tests, validate, release) are left as they were.

## Description, messages at the door and the last ring (v0.3.0)

- **The description travels in `poll`**, sealed per phone, instead of a push. Alternatives: a `command_activity`
  (reopens the screen) or a notification (shows a notification for a text). The phones already poll while ringing;
  after the answer the app keeps asking every 3 s until it has one (at most 170 s). Cost: a few small requests.
- **The integration calls no AI**: it only receives the text (`set_description`); the README shows LLM Vision.
- **Messages are made in Home Assistant and played by go2rtc**: text to speech and ffmpeg in Home Assistant (PCMA
  8 kHz mono, cut at 15 s) and `POST /api/streams?dst=<entity>&src=ffmpeg:<wav address>` in go2rtc. Alternatives:
  give go2rtc the text to speech address and let its ffmpeg convert (no guaranteed length limit: `#raw=-t 15` has a
  space, which go2rtc's API refuses), or send RTP from Home Assistant (a second RTSP client next to go2rtc's).
- **The go2rtc stream is named after the camera entity**, like AlexxIT/WebRTC does, and created with PATCH (not PUT,
  which writes go2rtc's config), so a call and a message share one RTSP session.
- **The WAV is served without login** from a random 192-bit address that lives only while the message plays: go2rtc
  cannot log in.
- **Limit 15 s, in the conversion**; the action waits for the end of the message, so "message then open the door" is
  two steps of one script. go2rtc closes its own RTSP session a second after the audio ends.
- **Ready-made messages are offered in the quick options, none set up**: picking one fills in the form, which is saved
  only when the person submits it. The one that opens the door needs hold to confirm.
- **`established` counts as answered on a phone** (unknown which): the WiBox has its own events for the handset and
  the door. The answered event keeps `by: intercom` for compatibility; only the history uses the WiBox event type.
- **The last ring is kept in a store and a file**, saved at once on every change (a ring is rare), not with
  RestoreEntity: the image needs its bytes and both entities share one record.
- **Duration is the answered call's length** (answer to the WiBox's end event), empty for missed rings or when the
  WiBox gives no end.
- **The message canary uses a fake camera and a CI-only text to speech** (no internet, no demo integration, which
  adds its own cameras). The real WiBox is never used.

## Message options, messages without a call (v0.3.1)

- **Message options are their own kind** (`message`, `open_door`, `open_delay`) instead of an action list with
  play_message and button.press: the wait, the order (audio end, wait, door) and hold to confirm are kept by the
  integration, not by what the person types. The v0.3.0 ready-made options, saved as actions, keep working as actions.
- **"End of the audio"** is play_message's length plus 0.5 s (go2rtc starts a message 0.1-0.3 s after taking it, seen
  in CI); the configurable wait comes after it.
- **The main screen without video appears only for intercoms with message options**, and only when the app is opened
  by hand. Alternative: always open on it (one more tap for everyone who only wants to look). Without message options
  the app opens straight into the call, as before.
- **The app's press waits up to 45 s** for Home Assistant (a 15 s message, the wait, the door), was 25 s.
- **Four quick options**: they fit side by side on a 360 dp screen (emulator, labels in two lines at most, ellipsized).
- **Ready-made messages replaced**: the eight asked for, in English, Spanish and Catalan; none set up by itself.

## Fixed Open door button, ticked presets, previews (v0.3.2)

- **Open door**: a fixed app button driven by the intercom's open door entity (package flag `openDoor`, sealed
  message `open_door`), not a quick option. Migration: at start, drop quick options that are an action pressing
  exactly that entity (what setup added). Alternatives: keep it as a quick option flagged "fixed" (still uses a place),
  or ask the user to remove it (needs an action from them). Reason: simplest, no place used, nothing to do by hand.
- **Ready-made messages**: a multi-select step, then the message form once per ticked item (a queue), saved together
  at the end. Ticking more than the free places is refused. Alternatives: add them unedited (no chance to check the
  text), or a form with all of them (too long). Reason: one step to choose, still each text seen before saving.
- **Labels and texts**: in lists, `marks label -- "full text"`; in the form, the text in the description and the
  fields named "Button label (short)" and "Message (full text spoken)".
- **preview_message**: the same function that makes the door's audio (A-law 8 kHz, 15 s) followed by a conversion
  to 16-bit PCM (same sound, playable by any player), served at the same random-token address, played with
  `media_player.play_media`. Alternative: the TTS URL directly (not the same audio, no 15 s cut). Reason: what you
  hear is what the door gets.
- **"Listen on" in the form**: an optional media player field; with it, submit previews and shows the form again
  with the typed values; without it, submit saves. Alternative: a separate preview step. Reason: one form.
- **App preview**: sealed `preview` returns the WAV in base64 (a few hundred KB at most); the app plays it with
  MediaPlayer as media. Long press on message chips; hold-to-confirm chips cannot use a long press (holding confirms),
  so the main screen's list also has a play button per message. The ring and call screens use the long press only
  (no room).

## Direct call, previews in the browser, options fetched by the app (v0.3.3)

- **Opening by hand**: straight into the call (as before v0.3.1); the messages screen is a local app setting, off by
  default. Alternative: a setting in Home Assistant. Reason: it is a preference of each phone.
- **Preview in the browser**: a form checkbox, then a step whose description holds a markdown link signed with Home
  Assistant's `async_sign_path` (10 minutes) to a view that needs login or that signature. Alternatives: an
  unauthenticated random link like the go2rtc one (no signature), or an inline player (config flow forms cannot
  embed one). Reason: the browser opens a WAV link natively, and the link is useless after a few minutes.
- **"Listen on" no longer kept filled** after a preview: kept, every submit would preview again instead of saving.
- **App preview removed** (asked for), with the integration's `preview` message.
- **Fresh options**: sealed message `config` answered with the same sealed package a ring carries (ring false); the
  app stores it and redraws the buttons if quick options, name or the open door flag changed. Asked at opening and
  when coming back to the foreground, at most once per 5 s. Alternative: push from Home Assistant on each change
  (needs a notification per phone). Reason: no notification, works with the existing channel.

## Preview link, preview page, message audio (v0.3.4)

- **Preview link**: an HTML `<a target="_blank" rel="noopener">` built by the integration as the `{link}` placeholder.
  Reproduced cause: the frontend's router catches same-host links. Alternatives: an absolute URL (still same host:
  still caught), escaping underscores or a path without them (not the cause), an autolink (same router). Reason: a
  target makes the browser open it, verified with the real frontend.
- **Preview page**: a signed HTML page with `<audio controls autoplay>` and a separately signed WAV served inline.
  Alternative: only `Content-Disposition: inline` on the WAV (some browsers still download a WAV). Reason: always
  heard in the browser.
- **Audio processing**: ffmpeg for tempo (atempo, keeps pitch), band 300-3400 Hz, resample to 8 kHz and a gentle
  compressor; then in Python: trim the edges' silence, peak to -3 dBFS, margins, repeat, 15 s cut; then ffmpeg to
  A-law. Alternatives: loudnorm (two passes for accuracy, resamples to 192 kHz) or alimiter (peak not exact). Reason:
  an exact peak without clipping, simple to test. The engine's own speed option is preferred when it exists.
- **Repeat** skipped (said once) when twice would not fit in 15 s, rather than cutting the second one.

## Hold to confirm hints (v0.3.5)

- **Short tap feedback** in the button itself (the hint line turns amber, "Hold to open"), with a short double
  vibration and the fill running back. Alternative: a snackbar (the ring overlay and call screen have no snackbar
  place, and it would cover the buttons). Reason: the explanation appears where the finger is.
- **Hold time** 1 s by default, 0.5-2 s by 0.1 s in the app's Settings (a slider), read at each press so a change
  applies without reopening the screen. Alternative: a fixed time (it was 0.7 s). Reason: asked for.
- **Vibration** through the Vibrator service as well as view haptics, since view haptics can be off system-wide.
- Only the app changes; the integration keeps its version number moving with the release (0.3.5) for one tag.

## User manual and screenshots (v0.3.6)

- **Phone screenshots** from the real phone, in Spanish (the language it runs in), with the status bar cropped and the
  camera image blurred (pixelated, then a strong Gaussian blur) wherever it appears: ringing thumbnail, call video,
  history photo. Alternative: replace the picture with go2rtc's test image (would show a screen that never happens).
  Reason: real screens, nothing recognisable.
- **"Opening... / Done" and "Code read"** from the emulator with the fake Home Assistant: on the real phone the first
  would open the real door and the second would store a fake pairing.
- **Home Assistant screenshots** from the canary's Docker Home Assistant (2026.12.3) with Playwright, in English, with
  a template button standing in for the open door button and go2rtc's test pattern as the camera.
- **Installation**: the built-in Marketplace (Home Assistant 2026.11+, replaces HACS) as the main way, HACS for
  2026.10 or older (corrected after the owner explained what "Marketplace" meant).
- **Version 0.3.6** for both parts with no code change, so the release tag matches the manifest and the app.

## Ring delivery: high priority pushes, notification before the snapshot (v0.3.7)

- **Seen**: a real ring reached the phone 19 s after `ringing` in Home Assistant; the app rang 82 ms after its
  intent, so the delay was the push. The `command_activity` messages (ring, test screen, `send_doorbells` with
  `open_app`) went without `priority`/`ttl`, so FCM delivered them as normal priority and Android held them in Doze.
- **Decision**: every push that must arrive now carries `"priority": "high", "ttl": 0` (one `URGENT` constant in
  `ring.py`). The Companion docs give these two only for ordinary notifications (critical notifications page) and say
  nothing either way for commands; the app sends all notify data through the same FCM path, so they are set on the
  commands too. To be confirmed on the next real ring with the new diagnostics line.
- **Order of a ring**: `command_activity` first (as before), then the ring notification at once, then the snapshot;
  when the picture is ready the same notification (same tag) is sent again with `image` and `alert_once: true`, so it
  does not ring a second time. Not sent if the ring was answered, missed or replaced meanwhile, so an ended ring is
  never brought back. Before, the notification in `notify`/`both` waited for the snapshot and its retries.
- **App diagnostics**: the time the intent arrives (wall clock, ms) and, for a ring, `issued` of the package and the
  difference: Home Assistant -> phone latency, with second precision on `issued` and both clocks assumed in sync.
