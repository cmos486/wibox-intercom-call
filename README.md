<p align="center"><img src="docs/brand/out/call/icon-256.png" width="128" height="128" alt="WiBox Intercom Call icon"></p>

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
Phone: Companion app starts WiBox Call -> ring screen over the lock screen with the snapshot
  - no stream while it rings (unless "Live video while ringing" is on: video only)
  - signalling: wss://<ha>/api/webrtc/ws?...  (AlexxIT/WebRTC proxies it to go2rtc /api/ws)
  - media: directly to go2rtc :8555 (public candidate via STUN)
  - answer -> one call with video, the door's audio and the microphone (push-to-talk)
  - "Open door" / answered / poll / new signed URL / snapshot -> encrypted webhook to Home Assistant
```

A ring counts as **answered** when a phone answers, the handset is picked up (`established`,
`physical_handset_answered`), the door is opened (`door_opened`, or the door sensor turning on), or a quick option is
used. It is **missed** on `timeout`, `ring_ignored`, `hang_up_*` or the SIP end events without an answer, or after the
ring timeout (60 s by default). When one phone answers the others stop ringing.

## Requirements

- A Fermax WiBox running the [cmos486/wibox-media](https://github.com/cmos486/wibox-media) firmware, with its MQTT
  entities in Home Assistant (call event, camera, open door button and, optionally, the door unlocked sensor) and its
  RTSP stream **with the audio backchannel** enabled, so the phone's voice reaches the door. Without the backchannel
  you still get the ring, video, door audio and the open door button, but the visitor will not hear you.
- Home Assistant 2026.x with the [Companion app](https://companion.home-assistant.io/) on each Android phone
  (`notify.mobile_app_*`).
- [WebRTC Camera](https://github.com/AlexxIT/WebRTC) (AlexxIT) **v3.7 or newer**, with its go2rtc able to play the
  WiBox camera entity (including the backchannel).
- For calls **away from home**: go2rtc's WebRTC port **8555 (TCP and UDP) forwarded** to it and its public address
  known to go2rtc, for example:

  ```yaml
  webrtc:
    listen: ":8555"
    candidates:
      - stun:8555          # or your.public.host:8555
  ```

  and Home Assistant reachable over HTTPS from outside (reverse proxy, Nabu Casa or similar), with that address set as
  its **external URL** (Settings > System > Network). The phones are given the external URL, so it must also work from
  home (NAT loopback or split DNS). Media goes directly between the phone and go2rtc (STUN only, no TURN): a carrier
  with symmetric NAT can block it. If the
  [wibox-intercom-video-card](https://github.com/cmos486/wibox-intercom-video-card) works remotely, this does too.
- Android 8 or newer (arm64 or armv7 phones).

## Install

### Integration (HACS custom repository)

1. HACS > Integrations > menu > Custom repositories: add `https://github.com/cmos486/wibox-intercom-call`, category
   Integration. (Or copy `custom_components/wibox_intercom_call` into your `config/custom_components/` by hand.)
2. Install "WiBox Intercom Call" and restart Home Assistant.
3. Settings > Devices & services > Add integration > WiBox Intercom Call. Pick the call event entity, the camera, the
   open door button, the door sensor (optional) and the phones to ring (none is ticked by default: pick your
   phones, not watches, computers or wall tablets). Nothing is hard-coded: when a wibox-media device is found, its
   entities are only pre-filled as suggestions, and any entity of the right kind can be chosen. The camera suggested is
   the one on the WiBox's device, else (usually a Generic Camera playing `rtsp://<wibox-ip>:8554/live`) the one whose
   stream source points at the WiBox's address, else the only camera named like the WiBox device. "Open door" is a fixed button of the app (hold to confirm), not a quick option.

The integration creates a system user "WiBox Intercom Call" (group read-only, never shown in the login screen) whose
only use is signing the signalling addresses. It is removed with the last intercom.

### App

1. Install `wiboxcall-<version>.apk` from the [releases](https://github.com/cmos486/wibox-intercom-call/releases)
   (allow installing from your browser or file manager). The app checks these releases for updates (Settings > About)
   and offers the newer APK; every release is signed with the same key, so it installs over the old one.
2. Pair it (three steps, the screens say where each one happens):
   1. **In Home Assistant**: the integration > Configure > Pair a phone, and choose the phone.
   2. **On the phone**: WiBox Call > Settings > Pair this phone, and scan the QR code Home Assistant shows. Back in
      Home Assistant, press Submit.
   3. **In Home Assistant**: choose how this phone is alerted when someone rings: *Open the app* (recommended: call
      screen over the lock screen; the Home Assistant app on the phone needs "Display over other apps"),
      *Notification* (an alert with the picture, to tap) or *Both* (default: opens the app, the notification stays as
      a backup). Then send the intercom to the phone (open the app now, or a notification to tap).
3. In Home Assistant: Configure > Send a test ring.

### Android permissions

| Permission | Where | Why |
|---|---|---|
| Display over other apps | **Home Assistant app** (Settings > Apps > Home Assistant > Display over other apps) | Lets the Companion app open the call screen by itself (`command_activity`). Without it only the notification arrives. Check it with *Settings > Test the automatic opening* in the app (or Configure > *Test the automatic opening on a phone* in Home Assistant): the app's test screen must open within 10 seconds. If it does not, the app has a button to that permission screen. |
| Notifications | WiBox Call and Home Assistant | Ring notification, missed call notification. |
| Microphone | WiBox Call | Push-to-talk. Without it the call is listen-only. |
| Install unknown apps | your browser / WiBox Call | Installing the APK and, later, its updates. |
| Alarms in Do Not Disturb | System > Do Not Disturb > Alarms | The ring plays on the alarm stream; with "Ring during Do Not Disturb" on in the app it also rings in DND if alarms are allowed. |
| Battery: unrestricted | Home Assistant app | So its push channel is not delayed. |

### Diagnostics

If a call misbehaves (for example video but no door audio), a long press on the call's timer shows the live
connection stats (ICE state, tracks, video frames, incoming audio bytes and level), and *Settings > Diagnostics >
Share call diagnostics* exports the log of the last calls (no keys or addresses). A call whose video plays but whose
audio stays silent for 6 seconds is started again automatically, once.

### Call length and the intercom bus

A call holds the intercom's bus line while it is open, so the app hangs up by itself: after the **maximum call
length** set in Home Assistant (default 150 s, warning 10 s before, with one "Keep going"), when the screen is left
(background, screen off; it calls again when you come back), and after 20 s without network. With the wibox-media
firmware, keep the maximum call length 30 s under its `rtsp_intercom_line_max_seconds` (firmware default 180, so the
app's default is 150): the app always hangs up first, and the firmware stays the safety net for other viewers. See `docs/DESIGN.md`, "The intercom bus".

## Settings (Configure in Home Assistant)

- **Phones and settings**: phones to ring; how to alert phones without their own choice from pairing (open the app,
  notification, both: default both); missed
  after N seconds; **maximum call length** (default 150 s, 30-600: the app hangs up after it); **live video while ringing** (default off: the ringing phone shows the snapshot and the video starts
  when you answer. Turning it on gives live video while it rings, but with wibox-media a video viewer can hold the
  intercom bus line and stop the indoor monitor from answering); ICE servers (default `stun:stun.cloudflare.com:3478`); an optional image entity used for the
  snapshot when the camera gives none; optional Frigate address and camera for the recording link in the history.
- **Open door**: a big fixed button (hold to confirm) on the ring, call and main screens of the app, pressing the
  intercom's open door entity chosen when it was added. It is not a quick option. Upgrading from v0.3.1 or older
  removes the "Open door" quick option that setup used to add (an action pressing that same entity); your other
  options stay.
- **Quick options**: up to four buttons on the ring and call screens, for messages and actions (also when the call screen is opened by hand),
  of two kinds: an **action** (any Home Assistant action, optionally hold to confirm) or a **message** at the door
  (see "Messages through the intercom's loudspeaker"). The phone only knows their label, icon and kind.
- **Pair a phone**, **Send a test ring**, **Test the automatic opening on a phone** (the phone's Home Assistant app is
  asked to open WiBox Call's test screen; the result is kept in the app's Settings).

Services: `wibox_intercom_call.test_ring`, `wibox_intercom_call.send_doorbells`,
`wibox_intercom_call.set_description`, `wibox_intercom_call.play_message` (below). Events:
`wibox_intercom_call_ring`, `wibox_intercom_call_answered` (`by`: phone, `intercom`, `door`),
`wibox_intercom_call_missed` (`reason`), `wibox_intercom_call_button`.

## Description of the visitor (for example from an AI)

`wibox_intercom_call.set_description` (`text`; optional `call_id`, the ring in progress by default; optional
`intercom`) sends a text to the phones of that ring over their encrypted channel. The app shows it under the
intercom's name on the ringing screen as soon as it arrives (nothing waits for it), keeps it in the ring's history,
and, if it comes after the answer, shows it on the call screen. It is also the `description` of the "Last ring"
sensor. The integration does not call any AI service: it only carries the text. Example with
[LLM Vision](https://github.com/valentinfrlch/ha-llmvision) (fill in your own provider):

```yaml
automation:
  - alias: Describe who is at the door
    triggers:
      - trigger: event
        event_type: wibox_intercom_call_ring
    actions:
      - action: llmvision.image_analyzer
        data:
          provider: YOUR_PROVIDER_ENTRY_ID
          image_entity: [camera.my_intercom]
          message: >-
            In one short sentence, in Spanish, describe who is at the door and what they carry.
          max_tokens: 60
        response_variable: vision
      - action: wibox_intercom_call.set_description
        data:
          text: "{{ vision.response_text }}"
          call_id: "{{ trigger.event.data.ring }}"
```

The phone asks for it while it rings (every 2 s) and for up to about 3 minutes after the answer (every 3 s), so a
description that takes a few seconds still arrives.

## Messages through the intercom's loudspeaker

`wibox_intercom_call.play_message` speaks a text (`message`, with Home Assistant's text to speech: the default engine,
or `tts_engine`) or plays a sound file (`media`: a `media-source://` id, an http(s) address, or a file Home Assistant
may read) at the door, through the camera's two-way audio:

- the audio is converted to PCMA (G.711 A-law) 8 kHz mono and **cut at 15 seconds**;
- it goes to the go2rtc server AlexxIT/WebRTC uses (its configured address, else `http://localhost:1984`), which
  plays it to the camera's ONVIF backchannel (`POST /api/streams?dst=<camera entity>&src=...`);
- the action returns when the message has ended (`{"seconds": ...}`), so a door opening after it in the same script
  waits for it.

**While a message plays, the intercom's bus (VDS line) is busy**, as during a call: the RTSP session to the WiBox is
open from the start of the message until about a second after its end, and then closed. Keep messages short. Whether
the WiBox panel plays audio when no call is active has not been tested on a real intercom yet (see docs/REPORT.md).
go2rtc must reach Home Assistant at its internal address (Settings > System > Network) to fetch the message.

```yaml
action: wibox_intercom_call.play_message
data:
  message: Ahora bajo.
```

### Message quick options

Configure > Quick options lists your options and, while there is room (four at most), "+ Ready-made messages",
"+ Own message" and "+ Action". Each message is listed as its button **label** (short) and, in quotes, the full
**text** it says, so you can check the text is the one you want. A speaker marks a message and a speaker with a door
marks **message + open the door**. "Ready-made messages" is a list with tick boxes: tick several (as many as there
are free places) and each then opens in turn to check or change its label and text. Nothing is set up by itself.
Ready-made (in the language of Home Assistant: English, Spanish or Catalan):

| | Message (Spanish) | Opens the door |
|---|---|---|
| 1 | Ahora bajo. | no |
| 2 | Un momento, por favor. | no |
| 3 | Le abro. | yes |
| 4 | No estamos en casa. Le abro, d&eacute;jelo dentro del portal, gracias. | yes |
| 5 | No estamos en casa. D&eacute;jelo en el buz&oacute;n, gracias. | no |
| 6 | No estamos en casa. Si necesita firma, deje el aviso en el buz&oacute;n, gracias. | no |
| 7 | No estamos en casa. Por favor, vuelva m&aacute;s tarde. | no |
| 8 | No nos interesa, gracias. | no |

A message option speaks the message and, with **Message + open the door**, opens the door when the message has
ended, after **Wait before opening** (default 1 s, 0-5 s: the lock's noise would otherwise cover the end of the
message). Options that open the door always need hold to confirm.

**Hold to confirm** (the fixed "Open door" button, options that open the door and actions marked so): the button
says "Hold" under its name. Holding fills it; when full (1 s by default, 0.5-2 s in the app's Settings, "Hold to
confirm") the phone vibrates, the button shows "Opening..." and then "Done". A short tap does nothing but explain:
a short vibration, "Hold to open" on the button for a moment and the fill running back.

**Opening the app by hand** (not from a ring) goes straight into the call (video and audio), with the fixed
"Open door" button and the quick options (messages, message + open the door, actions). In the app's Settings, "When
the app is opened" can be changed to **Messages screen (no video)**: "Open door", the message buttons and "View and
talk", with nothing streaming (a message holds the intercom's bus only while it plays).

The app asks Home Assistant for the intercom's current quick options, name and open door button (over the sealed
channel) whenever it opens or comes back to the foreground: changes in Configure need no ring and no
`send_doorbells`.

**Previews (the intercom is not used, nothing goes to go2rtc)**:

- In the form of each message option, tick **Preview**: submitting makes the same audio as `play_message` (same
  processing, below) and shows a step with a signed link (valid 10 minutes) that opens, in a new tab, a small page
  playing it in the browser you are configuring with. Submitting that step brings back the form with what you typed,
  to confirm or change it.
- **Listen on** (a media player, optional) also plays the preview there: a speaker, or a browser with
  [browser_mod](https://github.com/thomasloven/hass-browser_mod), which makes a browser a media player.
- The action `wibox_intercom_call.preview_message` (`media_player`, and `message` or `media`, optional `tts_engine`)
  does the same on a media player from scripts.

**How messages sound** (the same for `play_message`, message options and every preview):

- **Voice speed** (Configure > Phones and settings, default 0.8x, 0.6-1.2): if the text to speech engine has a speed
  option (`speed`, or Piper-style `length_scale`) it is used; otherwise the audio is slowed down with ffmpeg keeping
  the pitch. Piper through Wyoming has no speed option in Home Assistant, so it is slowed down by ffmpeg.
- Voice band 300-3400 Hz before going down to 8 kHz, a gentle compressor, then the peak normalised to -3 dBFS (no
  clipping).
- 0.4 s of silence before the voice (so the intercom's line opens its audio without eating the start) and 0.2 s
  after. The door of a "message + open the door" option opens after all of it (and the wait).
- **Say each message**: once (default) or twice with 0.7 s between, only if both fit in 15 s.
- Always at most 15 s.

Remember: `play_message` and every message option hold the intercom's bus (VDS line) while the message plays.

## The last ring in Home Assistant

Each intercom has a device with:

- **Last ring** (`sensor.<intercom>_last_ring`): the time of the last ring; attributes `result` (`answered_phone`,
  `answered_handset`, `door_opened`, `missed`, or `ringing` while it rings), `phone` (the phone that answered, when
  it was one of the paired phones), `duration` (seconds the answered call lasted, once the WiBox says it ended),
  `description` (from `set_description`) and `call_id`;
- **Photo of the last ring** (`image.<intercom>_photo_of_the_last_ring`): the snapshot taken when it rang.

Both are kept across restarts. Entity ids depend on your language and intercom name. A dashboard card:

```yaml
type: vertical-stack
cards:
  - type: picture-entity
    entity: image.my_intercom_photo_of_the_last_ring
    show_state: false
    name: Last ring
  - type: markdown
    content: >-
      {% set s = 'sensor.my_intercom_last_ring' %}
      **{{ as_timestamp(states(s)) | timestamp_custom('%d/%m %H:%M') if states(s) not in ['unknown', 'unavailable'] else '-' }}**
      - {{ state_attr(s, 'result') | replace('_', ' ') }}
      {% if state_attr(s, 'phone') %}({{ state_attr(s, 'phone') }}){% endif %}
      {% if state_attr(s, 'duration') %}, {{ state_attr(s, 'duration') }} s{% endif %}

      {{ state_attr(s, 'description') or '' }}
```

## Security

- Each phone has its own 256-bit key (QR pairing, kept in the Android Keystore). Everything Home Assistant sends to a
  phone is sealed with it (AES-256-GCM); everything the phone sends back is sealed too, carries a timestamp and a
  random id, and is refused when old or seen before.
- The app webhook accepts requests from outside the home network; without a phone key nothing is accepted.
- A message for the door is served to go2rtc without a login, from a random address (192 bits) that answers only while
  the message plays.
- The signalling address is signed by Home Assistant for one path and query (`/api/webrtc/ws?entity=<camera>`), for
  5 minutes, on behalf of a read-only system user. It cannot be used for anything else.

## Development

```
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
cd android && ./gradlew testDebugUnitTest assembleDebug        # JDK 17, Android SDK 35
python3 scripts/signalling_check.py --help                   # WebRTC signalling against a local go2rtc
```

Design notes: [docs/DESIGN.md](docs/DESIGN.md). Decisions: [docs/DECISIONS.md](docs/DECISIONS.md). Status and test report: [docs/REPORT.md](docs/REPORT.md).

## WiBox family

Three projects, one origin, same icon family:

- [wibox-media](https://github.com/cmos486/wibox-media): firmware for the Fermax WiBox module: SIP, RTSP video with audio backchannel, MQTT entities for Home Assistant.
- [wibox-intercom-video-card](https://github.com/cmos486/wibox-intercom-video-card): Home Assistant dashboard card: live WebRTC video, two-way audio and the door button.
- **wibox-intercom-call** (this project): Home Assistant integration and Android app: the door rings on your phone like a call.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
