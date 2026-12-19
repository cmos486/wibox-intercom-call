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
`poll` (-> ring state), `webrtc` (-> sealed `{webrtc}`), `snapshot` (-> sealed base64 JPEG). Answers that carry
anything for the phone are sealed with its key.

## Formats

- Pairing code (QR): `wiboxcall1:<phone id>:<base64url key>`.
- Package: `1.<phone id>.<base64url(nonce + ciphertext + tag)>`, AES-256-GCM, associated data `1.<phone id>`, JSON
  plaintext. Same format as Reocom, so its fixed test vectors still apply.
