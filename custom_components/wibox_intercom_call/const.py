"""Constants for WiBox Intercom Call."""

DOMAIN = "wibox_intercom_call"

CONF_NAME = "name"
CONF_EVENT = "event_entity"  # event.*_call_event of the WiBox firmware
CONF_CAMERA = "camera_entity"  # camera.* served by go2rtc (AlexxIT WebRTC integration)
CONF_OPEN_DOOR = "open_door_entity"  # button.*_open_door
CONF_DOOR_SENSOR = "door_sensor_entity"  # optional binary_sensor.*_door_unlocked
CONF_SNAPSHOT = "snapshot_entity"  # optional image.*_snapshot, used before the camera
CONF_NOTIFY = "notify"  # notify service names of the phones to ring
CONF_RING_MODE = "ring_mode"  # how a ring reaches the phones: see RING_MODES (default for phones without their own)
CONF_PHONE_MODES = "phone_ring_modes"  # {notify service: ring mode}, chosen when the phone is paired
CONF_LIVE_RING = "live_ring"  # open the live video while it rings (may hold the intercom bus, see DESIGN)
CONF_MAX_CALL = "max_call_seconds"  # the app hangs up a call after this long (frees the intercom bus)
CONF_RING_TIMEOUT = "ring_timeout"  # seconds without an answer before a ring counts as missed
CONF_ICE = "ice_servers"  # STUN/TURN urls for the app, comma separated
CONF_QUICK = "quick_options"  # up to MAX_QUICK shortcuts shown on the ringing and call screens
CONF_FRIGATE_URL = "frigate_url"  # optional: the app links the recording around a ring
CONF_FRIGATE_CAMERA = "frigate_camera"

MAX_QUICK = 4
QUICK_ICONS = ("door", "gate", "light", "lock", "bell", "power", "garage")
APP_MESSAGE_WINDOW = 120  # seconds a message from the app may differ from the clock
APP_NONCE_KEEP = 600  # seconds a message id is remembered, so a copy of a message does nothing
RING_ACTIVE = 180  # seconds after a ring that "answered" still counts for it
# A ring arrives as a notification to tap, as the app opened straight into the ringing screen, or both.
RING_MODES = ("open_app", "notify", "both")
DEFAULT_RING_MODE = "both"
DEFAULT_RING_TIMEOUT = 60
DEFAULT_MAX_CALL = 150  # 30 s under the firmware's rtsp_intercom_line_max_seconds (180): the app hangs up first
MAX_CALL_RANGE = (30, 600)
DEFAULT_ICE = "stun:stun.cloudflare.com:3478"
SIGN_SECONDS = 300  # how long a signed signalling URL can be used to open the socket
EVENT_MAX_AGE = 30  # an event entity state older than this (restored after a restart) never rings

# WiBox call_event types (firmware cmos486/wibox-media).
RING_TYPES = ("ringing",)
ANSWER_TYPES = ("established", "physical_handset_answered", "door_opened")
END_TYPES = ("timeout", "ring_ignored", "hang_up_0", "hang_up_1", "sip_ended", "sip_failed", "sip_cancelled")

EVENT_RING = "wibox_intercom_call_ring"
EVENT_ANSWERED = "wibox_intercom_call_answered"
EVENT_MISSED = "wibox_intercom_call_missed"
EVENT_BUTTON = "wibox_intercom_call_button"

# The app that a notification opens, and the activity that shows the call.
APP_PACKAGE = "es.cmos486.wiboxcall"
APP_ACTIVITY = "es.cmos486.wiboxcall/.CallActivity"
APP_OPEN_TEST = "es.cmos486.wiboxcall.OpenTestActivity"  # the screen a test of the automatic opening shows

MAX_MESSAGE_SECONDS = 15  # a recorded message holds the intercom bus while it plays: never longer than this
DEFAULT_GO2RTC = "http://localhost:1984"  # where AlexxIT/WebRTC runs go2rtc itself when no address is configured
DESCRIPTION_POLL = 3  # seconds between the app's questions for a late description (see app_channel.py)

SIGNAL_PATH = "/api/webrtc/ws"  # AlexxIT/WebRTC proxy to go2rtc /api/ws
SYSTEM_USER_NAME = "WiBox Intercom Call"

CONF_VOICE_SPEED = "voice_speed"
DEFAULT_VOICE_SPEED = 0.8  # messages slower than the engine's own speed: clearer on the intercom's loudspeaker
VOICE_SPEED_RANGE = (0.6, 1.2)
CONF_REPEAT = "message_repeat"
DEFAULT_REPEAT = 1  # 1 or 2 (twice with 0.7 s between, if both fit in 15 s)
