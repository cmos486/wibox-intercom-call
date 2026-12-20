# WiBox Intercom Call design

> How it works and why, kept in step with what was built. Setup: [README](../README.md). Choices and their
> alternatives: [DECISIONS](DECISIONS.md).

## Goal

The street door rings, the phone behaves like a phone call: screen on, over the lock screen, loud, slide to answer,
see and talk to the visitor, open the door. At home and away, with no VPN.

## Non-goals

- A camera viewer or a recordings browser (Frigate links in the history are kept from Reocom, nothing more).
- A background service on the phone: the Home Assistant Companion app delivers the ring (FCM).
- iPhone.
- Using the app without Home Assistant (Reocom's manual camera mode is gone: WebRTC needs the Home Assistant proxy).

## Overview

```
WiBox (wibox-media firmware)
  |-- MQTT --> event.*_call_event, button.*_open_door, binary_sensor.*_door_unlocked, camera.* (RTSP)
  |                                   |
  |                      Home Assistant + this integration ---- notify (Companion, FCM) ----> phone
  |                                   ^                                                        |
  |                                   +---- sealed webhook: answered / poll / button ---------+
  |                                   |     / webrtc (new signed URL) / snapshot              |
  |                AlexxIT WebRTC: /api/webrtc/ws (signed) <------ signalling (wss) -----------+
  |                                   | proxies to                                             |
  +-- RTSP (+ ONVIF backchannel) <-- go2rtc :8555 <=========== WebRTC media (UDP/TCP) ==========+
```

Media never goes through Home Assistant: the phone and go2rtc talk directly, go2rtc advertising its public address
(STUN). Home Assistant carries the signalling over the same HTTPS address the phone already uses.

## What happens on a ring

1. The WiBox publishes `ringing` (with `call_id`); the MQTT event entity changes state. The integration only reacts to
   a fresh state change (not coming back from `unavailable`, not older than 30 s) and to one `ringing` per call id.
2. It starts the ring (`ring id` = call id), fires `wibox_intercom_call_ring` and, per chosen phone that is paired,
   seals a package: name, ring id, quick options (label and icon only), Home Assistant's external URL, the app
   webhook id and `webrtc = {ws: signed path, exp, ice}`.
3. Ring mode (per phone, chosen when it is paired; the intercom's setting is the default) `open_app`/`both`: `command_activity` to the Companion app first, so the call screen opens as soon as
   possible. Then the snapshot (camera, then the optional image entity, up to 3 tries 1 s apart, because the WiBox can
   give an empty picture in the first second). Ring mode `notify`/`both`: the notification with the picture and an
   Answer action opening the app with the package. A phone that is not paired only gets a notification saying so.
4. The app opens over the lock screen (`setShowWhenLocked`, `setTurnScreenOn`), rings on the alarm stream with
   vibration, asks for the snapshot over the sealed channel and shows it in the round badge. By default it opens
   **no stream at all** while it rings: no WebSocket, no PeerConnection (see "The intercom bus" below). With the
   intercom option "Live video while ringing" on, it starts a **video-only** WebRTC call and the live video replaces
   the snapshot at the first frame.
5. Answer (slide): the ring stops, "answered" goes to Home Assistant, the app enters call mode (loudspeaker) and starts
   **one** call with video, door audio and microphone (with live video on, this replaces the video-only call).
   Deny: the ring stops, the app closes.
6. Every 2 s the ringing app polls the ring state: `answered` (another phone, the handset, the door) closes it as
   answered, `missed` (the WiBox gave up) as missed. The app's own ring duration also ends it as missed, with a local
   missed call notification.

### Answered and missed

| Source | Effect |
|---|---|
| a phone (`answered` message), a quick option pressed while ringing | answered, `by` = notify service |
| `established`, `physical_handset_answered`, `door_opened` | answered, `by` = `intercom` |
| door sensor off -> on | answered, `by` = `door` |
| `timeout`, `ring_ignored`, `hang_up_0/1`, `sip_ended/failed/cancelled` while ringing | missed, `reason` = event type |
| no answer within the ring timeout (60 s) | missed, `reason` = `timeout` |

The first outcome wins. Answered clears the ring notification on every phone. Missed turns it into a "Missed call"
notification with the picture when the phones only got notifications (mode `notify`); otherwise the app posts its own
and the Home Assistant one is cleared.

## The intercom bus

The wibox-media firmware opens the intercom's VDS bus line while an RTSP viewer is connected
(`rtsp_intercom_line_enabled`, see `docs/coexistence.md` in cmos486/wibox-media). A phone watching the video while the
panel rings could keep that line during the panel's call and stop the indoor monitor from answering. So the ringing
phone shows only the snapshot (taken by Home Assistant, sent over the sealed channel) and opens nothing until it is
answered, which the app decides in `RingPolicy`: no session while ringing, a video-only one with `liveRing`, the full
call otherwise. A network change while it rings does not open one either. If the call is answered on the indoor
monitor (`physical_handset_answered`) or ends while the phone rings, the poll closes the ring screen and the phone has
never touched the stream. `liveRing` is an intercom option sent in the package (missing in older packages: off).

A call must not hold the line either. The app closes the WebRTC session (signalling WebSocket and PeerConnection, so
go2rtc drops its consumer and stops pulling the RTSP stream) whenever nobody can be on the call:

- **Maximum call length** (`maxCall` in the package, intercom option, default 150 s, 30-600): 10 s before it a bar says
  "The call ends in N s" with one "Keep going" that starts the count again; at the limit the app hangs up and shows
  "Call again". Quiet reconnects within a call do not restart the count.
- **Screen left** (`onStop`: background, screen off, lock): hung up at once, and called again when the screen comes
  back. While it rings with live video, the video session is closed; the answer opens the call.
- **Network lost** for 20 s: hung up, and nothing reconnects by itself when the network returns.
- **Any exit** (hang-up button, back, the activity destroyed) goes through `onStop`/`onDestroy`, which close the
  session; if the process is killed, the sockets die with it and go2rtc drops the consumer when the connection times out.

The firmware has its own safety net, `rtsp_intercom_line_max_seconds` (wibox-media `sip_media.conf`, default 180): a
viewer that stays connected longer loses the bus line, which stays off until every client has disconnected.
Leave the firmware as it is and set the app's maximum call length 30 s **under** it (recommended: maximum call length =
`rtsp_intercom_line_max_seconds` - 30, so 150 s with the firmware default of 180, which is the app's default):
the app then always hangs up first, cleanly, and the firmware only steps in for a viewer that is not this app (a
dashboard card) or a phone that vanished without closing. With the firmware value below the app's, a long call loses
the door's audio and the microphone before the app's warning.

## WebRTC

Signalling is exactly the wibox-intercom-video-card's, which works with this go2rtc/WiBox setup:

- Offer, unified plan, max-bundle: `audio sendonly` (mic, only in an answered call with the permission),
  `video recvonly`, `audio recvonly` (only in an answered call). go2rtc cannot renegotiate over its WebSocket, so the
  microphone must be in the first offer; push-to-talk enables or disables the track, nothing else.
- Socket open: `{"type":"webrtc/offer","value":sdp}`, then the local candidates gathered meanwhile (go2rtc drops
  candidates sent before the offer), `""` at the end of gathering. Remote `webrtc/candidate` are added with
  `sdpMid "0"`, after the answer. A `keepalive` message every 30 s keeps idle proxies from closing the socket;
  closing the socket ends the call in go2rtc.
- Connection: 20 s to connect. `disconnected` is left alone (Wi-Fi to mobile handover); `failed`/`closed`, or the
  socket closing, end the session. The app then retries after 1, 2, 4, 8, 15 s, each time with a new signed URL
  (`webrtc` message on the app channel), and after 5 quiet retries shows "camera disconnected" with a countdown
  retry (while ringing it keeps retrying). A network change triggers a retry at once.
- Audio: libwebrtc's JavaAudioDeviceModule with its software echo canceller, noise suppression and gain control
  (hardware AEC when the phone has it and "Echo cancellation" is on). While the microphone is open the door is turned
  down to 30 %. Android call mode (MODE_IN_COMMUNICATION, loudspeaker) only while an answered call is on.
- Rendering: `VideoTextureViewRenderer` (a TextureView), so the video can be clipped to the ring screen's round badge
  and moved over it.

## Signed signalling URL

`/api/webrtc/ws` (AlexxIT/WebRTC >= 3.7) has `requires_auth = False` but rejects any request Home Assistant did not
authenticate, and checks that the user is active and may read the camera entity (`check_request_permissions`). The
query must be inside the signed path. Home Assistant signs a path for a refresh token (`async_sign_path`), so the
integration keeps its own system-generated user, group `system-read-only`, `local_only = False` (the phone connects
from outside), with one system refresh token. `sign(camera)` returns
`/api/webrtc/ws?entity=camera.x&authSig=<JWT>`: path and query are part of the signature, valid 5 minutes, checked
only when the socket opens. The user is created on the first setup and removed with the last intercom.

## The app channel

The app posts sealed messages to a webhook whose id it gets in the package (`local_only = False`). Each carries the
time and a random id: messages older than 2 minutes or seen in the last 10 are refused. Types: `button`, `answered`,
`poll` (-> ring state, plus the description sealed as `{"desc": text}` once the ring has one), `webrtc` (-> sealed `{webrtc}`), `snapshot` (-> sealed base64 JPEG), `open_test` (Home
Assistant sends that phone a `command_activity` for the app's `OpenTestActivity`, with a sealed probe
`{"probe": true, "issued": t}`). Answers that carry anything for the phone are sealed with its key.

### Test of the automatic opening

Whether the Home Assistant app may "Display over other apps" cannot be read reliably from another app, so it is tested
end to end: Settings > "Test the automatic opening" sends `open_test`; the Home Assistant app opens `OpenTestActivity`
the way a ring opens the call screen; the screen opens the probe with the phone's key and checks it is under 2 minutes
old. Opened within 10 s: "it works", with the date; otherwise "did not open", with what to check (the permission, the
Home Assistant app's battery set to Unrestricted) and a button to the permission screen of the installed Home Assistant
app: its app details on Android 11+ (there the overlay screen ignores `package:` for another app and lists every app,
seen on a real phone), `ACTION_MANAGE_OVERLAY_PERMISSION` with `package:` before. A Home Assistant without `open_test`
(older integration, 404) is reported as "update the integration", and the last result is left as it was. The
same test can be sent from Home Assistant: Configure > "Test the automatic opening on a phone".

## Description of the visitor

`set_description` stores the text on the ring Home Assistant keeps in memory (the one with that `call_id`, or the
latest still active, 180 s). Nothing is pushed: the phones of the ring already ask `poll` every 2 s while it rings, and
the answer now carries the description sealed with the asking phone's key. After the answer the app asks every 3 s
until a description came, the call ended, or 170 s passed since the ring. So a description reaches exactly the phones
that hold that ring (they know its id and have a key), never blocks the ring, and costs no new channel. A push
(`command_activity` or a notification) was not used: it would reopen the screen or show a notification for a text.

## Messages at the door (backchannel)

How go2rtc plays audio to a camera, from its source (v1.11.0, `internal/streams/play.go`, `api.go`): `POST
/api/streams?dst=<stream>&src=<source>` finds the stream `dst` by name and calls `Stream.Play(src)`. If one of the
stream's producers is already running and can take audio (an RTSP session that set up the backchannel), the source is
attached to it. Otherwise go2rtc opens a new connection to the stream's source, which for RTSP sends `Require:
www.onvif.org/ver20/backchannel` in DESCRIBE, sets up only the camera's sendonly audio track, PLAYs, and writes the
audio as interleaved RTP; when the source ends it stops that connection a second later. The source here is
`ffmpeg:<address>#input=file#audio=pcma` (ffmpeg reads the file at its real speed, `-re`).

AlexxIT/WebRTC names the go2rtc stream of a camera entity after the entity id (`ws_connect`: `name=<entity>`,
`src=<stream source>`), so the integration first does `PATCH /api/streams?name=<entity>&src=<stream source>` (creates
or keeps the stream, nothing written to go2rtc's config) and then the `POST`. A call that is on and a message share the
same stream and RTSP session; without a call the message opens and closes its own.

The audio is made in Home Assistant, not by go2rtc: text to speech through `tts.async_get_media_source_audio`, a file
or address as it is, then Home Assistant's ffmpeg to `pcm_alaw`, 8000 Hz, mono, `-t 15`, WAV. The WAV is kept in
memory under a random token and served at `/api/wibox_intercom_call/message/<token>.wav` without login (go2rtc has
none) until 30 s after the message's end. The length limit is in the conversion, so no message can hold the bus longer
than 15 s whatever the source. The action waits for the length of the message plus a second before it returns.

Validated in CI (`ci/canary/backchannel_canary.py`) against the real go2rtc and a fake camera (`ci/canary/doorcam`)
that offers a PCMA backchannel and records what it gets. Not validated: a WiBox (its ONVIF backchannel, whether the
panel plays audio with no call active, and how the bus behaves), which needs the real intercom.

### Message quick options (v0.3.1)

A quick option is either an action (`action`: a script) or a message (`message`, `open_door`, `open_delay`). A message
option runs in `quick.async_run_message`: `play_message`, which returns when the audio has ended at the door (its
length plus 0.5 s for go2rtc to start it), then `open_delay` (0-5 s, default 1), then `button.press` on the
intercom's open door button. The phone gets `msg` and `door` with each option (never the text) to mark them (speaker,
speaker + door) and to show the message ones on its main screen. That screen appears when the app is opened by hand
on an intercom with message options: it opens no stream, and a press goes over the sealed channel as any quick
option. Up to four options: four chips fit side by side on a 360 dp wide call screen (checked on an emulator).

## The last ring in Home Assistant

`history.py` keeps one record per intercom (time, call id, result, phone, duration, description, photo time) in the
store `wibox_intercom_call.history`, saved on every change, and the snapshot in
`.storage/wibox_intercom_call.photo.<entry>.jpg`. The sensor and the image read it and update by a dispatcher signal.
Results: a phone's `answered` message -> `answered_phone` with that phone; the WiBox `physical_handset_answered` ->
`answered_handset`; `door_opened` or the door sensor -> `door_opened`; `established` (the WiBox says the call was
taken, not by whom) -> `answered_phone` without a phone; timeout or the WiBox ending it unanswered -> `missed`. The
first outcome wins. `duration` is set when the WiBox reports the end of an answered call (any of its end events).

## Formats

- Pairing code (QR): `wiboxcall1:<phone id>:<base64url key>`.
- Package: `1.<phone id>.<base64url(nonce + ciphertext + tag)>`, AES-256-GCM, associated data `1.<phone id>`, JSON
  plaintext. Same format as Reocom, so its fixed test vectors still apply.
