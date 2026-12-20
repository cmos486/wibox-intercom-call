<p align="center"><img src="docs/brand/out/call/icon-256.png" width="128" height="128" alt="WiBox Intercom Call icon"></p>

# WiBox Intercom Call

When someone rings the street door, your Android phone shows a real call screen: it wakes the screen, shows over the
lock screen, rings on the alarm stream with vibration, and you slide to answer. You get live video, push-to-talk, an
"Open door" button and spoken messages at the door, at home and away, without a VPN.

<p align="center">
<img src="docs/screenshots/app-ring-lock-screen.png" width="240" alt="Ringing over the lock screen">
<img src="docs/screenshots/app-call-video.png" width="240" alt="Call with video, Open door and message buttons">
<img src="docs/screenshots/app-messages-screen.png" width="240" alt="Messages screen without video">
</p>

It is made of two parts:

- **A Home Assistant integration** (`custom_components/wibox_intercom_call`) that listens to the call events of a
  Fermax WiBox running the [cmos486/wibox-media](https://github.com/cmos486/wibox-media) firmware, wakes the phones
  through the Home Assistant Companion app, and hands each phone a short-lived signed address for the video call.
- **An Android app** ("WiBox Call", `android/`, package `es.cmos486.wiboxcall`) with the call screen.

The screenshots of the app are in Spanish (the app follows the phone's language: English, Spanish or Catalan). Camera
images from a real intercom are blurred; the Home Assistant screenshots come from the test environment (a synthetic
camera, no intercom). [Guia rapida en espanol](#en-espanol).

It is a fork of [Reocom](https://github.com/DrieWielRr/Reocom) (Reolink doorbells), with everything Reolink-specific
replaced. See [NOTICE](NOTICE).

**Contents**: [What you need](#what-you-need) - [Installation](#installation) - [Setup](#setup) -
[Daily use](#daily-use) - [Automations](#automations) - [Troubleshooting](#troubleshooting) -
[How it works](#how-it-works) - [Security](#security) - [Development](#development) - [WiBox family](#wibox-family)

## What you need

- A **Fermax WiBox** running the [cmos486/wibox-media](https://github.com/cmos486/wibox-media) firmware, with its MQTT
  entities in Home Assistant (call event, camera, open door button and, optionally, the door unlocked sensor) and its
  RTSP stream **with the audio backchannel** enabled, so your voice and the messages reach the door. Without the
  backchannel you still get the ring, video, the door's audio and the open door button, but the visitor will not hear
  you.
- **Home Assistant 2026.x** with the [Companion app](https://companion.home-assistant.io/) on each Android phone
  (`notify.mobile_app_*`).
- **[WebRTC Camera](https://github.com/AlexxIT/WebRTC) (AlexxIT) v3.7 or newer**, with its go2rtc able to play the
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
- **Android 8 or newer** (arm64 or armv7 phones).

## Installation

### 1. The integration (Marketplace)

**Home Assistant 2026.11 or newer** (the built-in Marketplace, which replaces HACS):

1. Settings > **Marketplace** > menu (three dots) > add a custom repository ("Add from link"):
   `cmos486/wibox-intercom-call`, category **Integration**. The Marketplace needs a GitHub account connected to it.
2. Install "WiBox Intercom Call" and restart Home Assistant.

Updates appear in the Marketplace itself; installing one needs a restart of Home Assistant.

**Home Assistant 2026.10 or older** (HACS):

1. HACS > menu > Custom repositories: add `https://github.com/cmos486/wibox-intercom-call`, type Integration.
2. Install "WiBox Intercom Call" and restart Home Assistant.

Or copy `custom_components/wibox_intercom_call` into your `config/custom_components/` by hand.

### 2. Add the intercom (in Home Assistant)

Settings > Devices & services > Add integration > **WiBox Intercom Call**.

<p><img src="docs/screenshots/ha-add-intercom.png" width="420" alt="Add a WiBox intercom"></p>

Pick the **call event** entity, the **camera**, the **open door button**, the door unlocked sensor (optional) and the
**phones** to ring (none is ticked by default: pick your phones, not watches, computers or wall tablets). When a
wibox-media device is found its entities are pre-filled as suggestions; any entity of the right kind can be chosen.
The camera suggested is the one on the WiBox's device, else (usually a Generic Camera playing
`rtsp://<wibox-ip>:8554/live`) the one whose stream source points at the WiBox's address.

The integration creates a system user "WiBox Intercom Call" (read-only, never shown in the login screen) whose only
use is signing the signalling addresses. It is removed with the last intercom.

### 3. The app (APK, on the phone)

Install `wiboxcall-<version>.apk` from the [releases](https://github.com/cmos486/wibox-intercom-call/releases) (allow
installing from your browser or file manager). The app checks these releases for updates (Settings > About) and
offers the newer APK; every release is signed with the same key, so it installs over the old one.

## Setup

Everything is in **Configure** on the integration's card in Home Assistant, plus a few things on the phone.

<p><img src="docs/screenshots/ha-options-menu.png" width="420" alt="Configure menu"></p>

### Pair a phone

Three steps; the screens say where each one happens:

1. **In Home Assistant**: Configure > **Pair a phone**, choose the phone. A QR code is shown.
2. **On the phone**: WiBox Call > Settings > **Pair this phone** > Scan QR code (or paste the text code shown under the
   QR). The phone says "Code read" and waits.
3. **In Home Assistant**: press Submit, choose **how this phone is alerted** when someone rings, and send the intercom
   to the phone (open the app now, or a notification to tap). The phone's screen changes by itself when it arrives.

<p><img src="docs/screenshots/app-pairing-code-read.png" width="300" alt="Code read, waiting for Home Assistant"></p>

Alert modes (per phone, chosen when pairing; Phones and settings has the default for phones without their own):

- **Open the app** (recommended): the call screen over the lock screen. Needs "Display over other apps" for the Home
  Assistant app (below).
- **Notification**: only an alert with the picture, which you tap.
- **Both** (default): opens the app and leaves the notification as a backup.

Then: Configure > **Send a test ring**.

### Android permissions

| Permission | Where | Why |
|---|---|---|
| Display over other apps | **Home Assistant app** (Android Settings > Apps > Home Assistant > Display over other apps) | Lets the Companion app open the call screen by itself. Without it only the notification arrives. Check it with *Test the automatic opening* in the app's Settings (or Configure > *Test the automatic opening on a phone*): the app's test screen must open within 10 seconds. If it does not, the app has a button to that permission screen. |
| Battery: unrestricted | **Home Assistant app** (Apps > Home Assistant > Battery) | So its push channel is not delayed or killed. |
| Alarms in Do Not Disturb | Android Settings > Do Not Disturb > Alarms | The ring plays on the alarm stream. With "Ring during Do Not Disturb" on (WiBox Call > Settings > Ring sound and vibration) it rings in Do Not Disturb if alarms are allowed there. |
| Notifications | WiBox Call and Home Assistant | Ring and missed call notifications. |
| Microphone | WiBox Call | Push-to-talk. Without it the call is listen-only. |
| Install unknown apps | your browser / WiBox Call | Installing the APK and, later, its updates. |

### Phones and settings

<p><img src="docs/screenshots/ha-settings.png" width="420" alt="Phones and settings"></p>

- **Phones** to ring, the default **alert mode**, **missed after** N seconds without an answer (default 60).
- **Maximum call length** (default 150 s, 30-600). A call holds the intercom's bus (VDS line) while it is open, so the
  app hangs up by itself after this (warning 10 s before, with one "Keep going"), when the screen is left (it calls
  again when you come back), and after 20 s without network. With wibox-media keep it 30 s under the firmware's
  `rtsp_intercom_line_max_seconds` (180 by default). See `docs/DESIGN.md`, "The intercom bus".
- **Live video while ringing** (default off): the ringing phone shows the snapshot and the video starts when you
  answer. On gives live video while it rings, but with wibox-media **a video viewer can hold the intercom bus** and
  stop the indoor monitor from answering.
- **Voice speed of messages** (default 0.8x, 0.6-1.2) and **Say each message** (once, or twice if both fit in 15 s).
- ICE servers (default `stun:stun.cloudflare.com:3478`), an optional snapshot image entity, optional Frigate address
  and camera (recording link in the history).

### Quick options and messages

Up to four buttons on the ring and call screens, besides the fixed **Open door** button: spoken **messages** at the
door, **message + open the door**, or **actions** (any Home Assistant action). Configure > **Quick options**:

<p><img src="docs/screenshots/ha-quick-options.png" width="420" alt="Quick options list"></p>

Each message is listed as its button **label** (short) and, in quotes, the full **text** spoken. A speaker marks a
message; a speaker and a door, a message that then opens the door. Pick an option to edit or remove it, or add one:

- **Ready-made messages (tick several)**: tick as many as there are free places; each then opens to check or change
  its label and text. In the language of Home Assistant (English, Spanish or Catalan).

  <p><img src="docs/screenshots/ha-quick-presets.png" width="420" alt="Ready-made messages"></p>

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

- **Own message**: a label and the text. **Message + open the door** opens the door when the message has ended, after
  **Wait before opening** (default 1 s, 0-5 s: the lock's noise would otherwise cover the end). Options that open the
  door always need hold to confirm.

  <p><img src="docs/screenshots/ha-message-edit.png" width="420" alt="A message that opens the door"></p>

- **Action**: a label, an icon, any Home Assistant action, optionally hold to confirm.

**Preview** (nothing goes to the intercom): tick **Preview** in a message's form and submit. You get the same audio the
door would get and a link (valid 10 minutes) that opens a small player page in a new tab. Submitting that step brings
the form back with what you typed, to confirm or change it. **Listen on** (optional) also plays it on a media player:
a speaker, or a browser with [browser_mod](https://github.com/thomasloven/hass-browser_mod).

<p><img src="docs/screenshots/ha-message-form.png" width="420" alt="Message form with Preview ticked"></p>
<p><img src="docs/screenshots/ha-message-preview.png" width="420" alt="Preview step with the link"><br><img src="docs/screenshots/ha-preview-page.png" width="420" alt="Preview page playing in the browser"></p>

How messages sound (the same for every message, preview and `play_message`): the voice slowed to the voice speed (the
engine's own speed option when it has one, else ffmpeg keeping the pitch: Piper through Wyoming has none), voice band
300-3400 Hz, a gentle compressor, peak at -3 dBFS, 0.4 s of silence before and 0.2 s after, PCMA 8 kHz, at most
15 s. **While a message plays the intercom's bus is busy**, as during a call: keep messages short.

The app fetches the current quick options, name and open door button from Home Assistant (over the encrypted
channel) whenever it opens or comes back to the foreground: changes need no ring and no re-pairing.

## Daily use

### Answer

When it rings the phone shows the call screen over the lock screen with the snapshot (and the visitor's description,
if an automation sends one). Slide **Answer** for video and audio, the red button to decline, **Open door** without
answering, or **Quick options** to send a message without opening the video. When one phone answers the others stop
ringing.

<p><img src="docs/screenshots/app-ring-lock-screen.png" width="260" alt="Ringing"> <img src="docs/screenshots/app-call-video.png" width="260" alt="In a call"></p>

### Talk

Hold **Hold to talk** (Mant&eacute;n para hablar). Slide up while holding, or press twice quickly, to keep the microphone
on; a press ends it. The speaker button switches between earpiece and loudspeaker.

### Open the door: hold to confirm

The fixed **Open door** button and every option that opens the door need a hold, and say so under their name. A short
tap only explains: a short vibration, "Hold to open" on the button and the fill running back. Hold until it fills
(1 s by default, 0.5-2 s in the app's Settings): the phone vibrates, the button shows "Opening..." and then "Done".

<p><img src="docs/screenshots/app-hold-hint.png" width="380" alt="A short tap explains how to open"> <img src="docs/screenshots/app-hold-opening-done.png" width="300" alt="Filling, Opening..., Done"></p>

### Messages with and without a call

During a ring or a call, the message buttons speak at the door. Opening the app by hand goes straight into a call
(video and audio). In the app's Settings, **When the app is opened** can be changed to **Messages screen (no video)**:
Open door, the message buttons and "View and talk", with nothing streaming; a message holds the bus only while it
plays.

### History

Settings > **Recent calls**: each ring with its photo, time and result (answered, declined, missed), and the
visitor's description.

<p><img src="docs/screenshots/app-history.png" width="260" alt="Recent calls"></p>

### App settings and diagnostics

<p><img src="docs/screenshots/app-settings-1.png" width="260" alt="App settings: when the app is opened, hold time"> <img src="docs/screenshots/app-settings-2.png" width="260" alt="App settings: diagnostics"></p>

- **When the app is opened**: direct call, or the messages screen.
- **Hold to confirm**: the hold time.
- **Echo cancellation**, **Ring sound and vibration** (sound, vibration, ring during Do Not Disturb).
- **Test the automatic opening**: checks that a ring can open the app over the lock screen.
- **Diagnostics**: *Share call diagnostics* exports the log of the last calls (connection, tracks, audio and video
  bytes; no keys or addresses). During a call, a long press on the timer shows it live.

## Automations

### Describe the visitor (for example with LLM Vision)

`wibox_intercom_call.set_description` (`text`; optional `call_id`, the ring in progress by default; optional
`intercom`) sends a text to the phones of that ring. The app shows it on the ringing screen as soon as it arrives,
keeps it in the history and, if it comes after the answer, shows it in the call. It is also the `description` of the
"Last ring" sensor. The integration calls no AI service itself. Example with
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

### Speak at the door

`wibox_intercom_call.play_message` speaks a text (`message`, with the default text to speech engine or `tts_engine`)
or plays a sound (`media`: a `media-source://` id, an http(s) address or a file Home Assistant may read) through the
camera's backchannel, processed as above. It returns when the message has ended (`{"seconds": ...}`), so a door
opening after it in the same script waits for it. go2rtc must reach Home Assistant at its internal address.

```yaml
action: wibox_intercom_call.play_message
data:
  message: I am coming down.
```

`wibox_intercom_call.preview_message` (`media_player`, and `message` or `media`) plays the same audio on a media
player instead, without the intercom.

### Events and services

- Events: `wibox_intercom_call_ring` (`ring`: the ring id), `wibox_intercom_call_answered` (`by`: phone, `intercom`,
  `door`), `wibox_intercom_call_missed` (`reason`), `wibox_intercom_call_button` (a quick option pressed).
- Services: `test_ring`, `send_doorbells`, `set_description`, `play_message`, `preview_message`.

A ring counts as **answered** when a phone answers, the handset is picked up, the door is opened (or the door sensor
turns on) or a quick option is used; **missed** on the intercom's timeout or hang-up events without an answer, or
after "Missed after".

### Entities

Each intercom has a device with:

- **Last ring** (`sensor.<intercom>_last_ring`, for example `sensor.portero_ultimo_timbrazo` in Spanish): the time of
  the last ring; attributes `result` (`answered_phone`, `answered_handset`, `door_opened`, `missed`, or `ringing`),
  `phone`, `duration` (seconds), `description` and `call_id`.
- **Photo of the last ring** (`image.<intercom>_photo_of_the_last_ring`, `image.portero_foto_del_ultimo_timbrazo`).

Both are kept across restarts. Entity ids depend on your language and intercom name. A card:

<p><img src="docs/screenshots/ha-last-ring-card.png" width="380" alt="Last ring card (test camera)"></p>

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

## Troubleshooting

**It does not ring on the phone.**
Run *Test the automatic opening* in the app's Settings: if the test screen does not open within 10 s, give the
**Home Assistant app** "Display over other apps" and set its battery to **unrestricted**. Check the phone is ticked in
Phones and settings and paired (Configure > Send a test ring). If the ring is silent: Do Not Disturb needs alarms
allowed and "Ring during Do Not Disturb" on; the app's Settings shows a warning when rings would be silent.

**Black screen in the call (no video).**
Check the camera plays in Home Assistant with the WebRTC Camera card (v3.7 or newer). Away from home: port 8555 TCP and
UDP forwarded to go2rtc and its public candidate set, and Home Assistant's external URL working from outside and from
home. A long press on the call timer shows the connection (ICE state, video frames): ICE failing points to the port or
the NAT.

**No audio.**
No sound from the door: a call whose video plays but whose audio stays silent for 6 s is started again once; check the
WiBox stream has audio. The visitor does not hear you: the firmware's backchannel must be enabled, the app needs the
microphone permission, and if your voice sounds cut, turn off Echo cancellation. Share the call diagnostics when
reporting it.

**The preview link opens the dashboard or downloads a file.**
Update the integration to 0.3.4 or newer: the link opens a player page in a new tab. Links last 10 minutes: submit the
form with Preview ticked again for a new one.

**Forms show old texts or fields after an update.**
Updates of the integration show up in the Marketplace (HACS on 2026.10 or older). Restart Home Assistant after updating, then reload the browser without its cache (Ctrl+Shift+R, or
clear the Home Assistant app's frontend cache on a phone).

**App updates.**
Settings > About checks the GitHub releases and offers the new APK (allow "Install unknown apps" for WiBox Call). All
releases are signed with the same key, so they install over the old one and keep the pairing. Upgrading the
integration from v0.3.1 or older removes the old "Open door" quick option (the fixed button replaces it).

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

## En espanol

WiBox Intercom Call hace que el timbre de la calle suene en tu Android como una llamada: pantalla sobre el bloqueo,
video, hablar, abrir la puerta (manteniendo pulsado) y mensajes hablados en la puerta. Necesitas el firmware
wibox-media con backchannel, WebRTC Camera (AlexxIT) 3.7 o superior, la app Companion de Home Assistant y, para usarlo
fuera de casa, el puerto 8555 de go2rtc accesible. Guia rapida con los pasos esenciales:
[docs/GUIA.md](docs/GUIA.md).

## WiBox family

Three projects, one origin, same icon family:

- [wibox-media](https://github.com/cmos486/wibox-media): firmware for the Fermax WiBox module: SIP, RTSP video with audio backchannel, MQTT entities for Home Assistant.
- [wibox-intercom-video-card](https://github.com/cmos486/wibox-intercom-video-card): Home Assistant dashboard card: live WebRTC video, two-way audio and the door button.
- **wibox-intercom-call** (this project): Home Assistant integration and Android app: the door rings on your phone like a call.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
