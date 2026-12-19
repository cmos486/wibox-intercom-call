# WiBox Intercom Call

When someone rings the street door, your Android phone shows a real call screen: it wakes the screen, shows over the
lock screen, rings on the alarm stream with vibration, and you slide to answer. You get live video, push-to-talk and an
"Open door" button, at home and away, without a VPN.

It is made of two parts:

- **A Home Assistant integration** (`custom_components/wibox_intercom_call`) that listens to the call events of a
  Fermax WiBox running the [cmos486/wibox-media](https://github.com/cmos486/wibox-media) firmware, wakes the phones
  through the Home Assistant Companion app, and hands each phone a short-lived signed address for the video call.
- **An Android app** (`android/`, package `es.cmos486.wiboxcall`, "WiBox Call") with the call screen. Video and audio
  are WebRTC (libwebrtc), negotiated with go2rtc through the WebSocket proxy of the
  [WebRTC Camera](https://github.com/AlexxIT/WebRTC) integration, the same way the
  [wibox-intercom-video-card](https://github.com/cmos486/wibox-intercom-video-card) does it in the browser.

It is a fork of [Reocom](https://github.com/DrieWielRr/Reocom) (Reolink doorbells), with everything Reolink-specific
replaced. See [NOTICE](NOTICE).

## How it works

```
WiBox --MQTT--> event.*_call_event = ringing
                  |
Home Assistant (this integration)
  - starts a ring (id = the WiBox call_id), takes a snapshot
  - seals a package per paired phone (AES-256-GCM): name, ring id, quick options,
    signed path /api/webrtc/ws?entity=camera.xxx&authSig=... (valid 5 min), ICE servers
  - notify.mobile_app_xxx: "command_activity" (opens the app) and/or a notification
                  |
Phone: Companion app starts WiBox Call -> ring screen over the lock screen, snapshot, live video
  - signalling: wss://<ha>/api/webrtc/ws?...  (AlexxIT/WebRTC proxies it to go2rtc /api/ws)
  - media: directly to go2rtc :8555 (public candidate via STUN)
  - answer -> reconnects with the door's audio and the microphone (push-to-talk)
  - "Open door" / answered / poll / new signed URL / snapshot -> encrypted webhook to Home Assistant
```

A ring counts as **answered** when a phone answers, the handset is picked up (`established`,
`physical_handset_answered`), the door is opened (`door_opened`, or the door sensor turning on), or a quick option is
used. It is **missed** on `timeout`, `ring_ignored`, `hang_up_*` or the SIP end events without an answer, or after the
ring timeout (60 s by default). When one phone answers the others stop ringing.

## Requirements

- Home Assistant 2026.x with the Companion app on each Android phone (`notify.mobile_app_*`).
- The WiBox entities from the wibox-media firmware (MQTT discovery): the call event entity, the camera, the open door
  button and, optionally, the door unlocked sensor.
- [WebRTC Camera](https://github.com/AlexxIT/WebRTC) (AlexxIT) v3.7 or newer, with go2rtc able to play the WiBox camera
  entity, and go2rtc's WebRTC port (8555 TCP/UDP) reachable from the internet for calls away from home. This is the same
  setup the wibox-intercom-video-card needs; if the card works remotely, this works remotely.
- Home Assistant reachable from outside over HTTPS (reverse proxy or similar), with that address set as its external
  URL (Settings > System > Network). The phones are given the external URL, so it must also work from home.

## Install

### Integration (HACS custom repository)

1. HACS > Integrations > menu > Custom repositories: add `https://github.com/cmos486/wibox-intercom-call`, category
   Integration. (The repository is private: HACS needs a GitHub token with access to it, or copy
   `custom_components/wibox_intercom_call` into your `config/custom_components/` by hand.)
2. Install "WiBox Intercom Call" and restart Home Assistant.
3. Settings > Devices & services > Add integration > WiBox Intercom Call. Pick the call event entity, the camera, the
   open door button, the door sensor (optional) and the phones. An "Open door" quick option (hold to confirm) is added.

The integration creates a system user "WiBox Intercom Call" (group read-only, never shown in the login screen) whose
only use is signing the signalling addresses. It is removed with the last intercom.

### App

1. Install the APK from the [releases](https://github.com/cmos486/wibox-intercom-call/releases) (pre-release).
2. In Home Assistant: the integration > Configure > Pair a phone, choose the phone, and scan the QR code from the app
   (Settings > Pair this phone). Then choose "Open the app on the phone with the intercoms".
3. Configure > Send a test ring.

### Android permissions

| Permission | Where | Why |
|---|---|---|
| Display over other apps | **Home Assistant app** (Settings > Apps > Home Assistant > Display over other apps) | Lets the Companion app open the call screen by itself (`command_activity`). Without it only the notification arrives. The app shows whether it is granted in Settings. |
| Notifications | WiBox Call and Home Assistant | Ring notification, missed call notification. |
| Microphone | WiBox Call | Push-to-talk. Without it the call is listen-only. |
| Alarms in Do Not Disturb | System > Do Not Disturb > Alarms | The ring plays on the alarm stream; with "Ring during Do Not Disturb" on in the app it also rings in DND if alarms are allowed. |
| Battery: unrestricted | Home Assistant app | So its push channel is not delayed. |

## Settings (Configure in Home Assistant)

- **Phones and settings**: phones to ring; how a ring arrives (notification, open the app, both: default both); missed
  after N seconds; ICE servers (default `stun:stun.cloudflare.com:3478`); an optional image entity used for the
  snapshot when the camera gives none; optional Frigate address and camera for the recording link in the history.
- **Quick options**: up to three buttons on the ring and call screens, each running any Home Assistant action, optionally
  hold to confirm. The phone only knows their label and icon.
- **Pair a phone**, **Send a test ring**.

Services: `wibox_intercom_call.test_ring`, `wibox_intercom_call.send_doorbells`. Events:
`wibox_intercom_call_ring`, `wibox_intercom_call_answered` (`by`: phone, `intercom`, `door`),
`wibox_intercom_call_missed` (`reason`), `wibox_intercom_call_button`.

## Security

- Each phone has its own 256-bit key (QR pairing, kept in the Android Keystore). Everything Home Assistant sends to a
  phone is sealed with it (AES-256-GCM); everything the phone sends back is sealed too, carries a timestamp and a
  random id, and is refused when old or seen before.
- The app webhook accepts requests from outside the home network; without a phone key nothing is accepted.
- The signalling address is signed by Home Assistant for one path and query (`/api/webrtc/ws?entity=<camera>`), for
  5 minutes, on behalf of a read-only system user. It cannot be used for anything else.

## Development

```
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
cd android && ./gradlew testDebugUnitTest assembleDebug        # JDK 17, Android SDK 35
python3 scripts/signalling_check.py --help                   # WebRTC signalling against a local go2rtc
```

Design notes: [docs/DESIGN.md](docs/DESIGN.md). Decisions: [docs/DECISIONS.md](docs/DECISIONS.md). Status and test report: [docs/REPORT.md](docs/REPORT.md).

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
