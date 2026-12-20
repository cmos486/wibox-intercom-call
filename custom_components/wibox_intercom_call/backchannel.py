"""Recorded messages through the intercom's loudspeaker: text to speech (or a sound file) sent to the door.

How it reaches the door (go2rtc, the server AlexxIT/WebRTC uses):
  1. The audio is made here: Home Assistant's text to speech, or the given file, converted with ffmpeg to PCMA (G.711
     A-law) 8 kHz mono, cut at MAX_MESSAGE_SECONDS, as a WAV served once from a random address of this integration.
  2. go2rtc gets the camera's stream under the name AlexxIT/WebRTC gives it (the camera's entity id), with the same
     source: PATCH /api/streams?name=<entity>&src=<stream source> (nothing is written to go2rtc's config).
  3. POST /api/streams?dst=<entity>&src=ffmpeg:<wav address>#input=file#audio=pcma: go2rtc plays it to the camera's
     two-way audio. For an RTSP camera that is the ONVIF backchannel (the audio track the camera offers when asked with
     "Require: www.onvif.org/ver20/backchannel"). When nobody is watching, go2rtc opens its own RTSP session for it and
     closes it a second after the audio ends; when a call is on, the audio goes over the call's session.
While it plays, the RTSP session holds the intercom's bus (the VDS line), like a call: hence the length limit.
"""

from __future__ import annotations

import asyncio
import html
from array import array
from datetime import timedelta
import logging
import os
import secrets
import sys
import time

from aiohttp import web
from homeassistant.components import camera
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DEFAULT_GO2RTC, DEFAULT_REPEAT, DEFAULT_VOICE_SPEED, DOMAIN, MAX_MESSAGE_SECONDS

_LOGGER = logging.getLogger(__name__)

MESSAGE_PATH = "/api/wibox_intercom_call/message"
WAV_HEADER = 44
PCMA_BYTES_PER_SECOND = 8000
START_MARGIN = 0.5  # seconds go2rtc takes to start a message (ffmpeg, RTSP setup), seen about 0.1-0.3 s in CI
LEAD_SECONDS = 0.4  # silence before the voice: the intercom's line opens its audio without eating the start
TAIL_SECONDS = 0.2
REPEAT_GAP_SECONDS = 0.7
PEAK_LEVEL = 0.708  # -3 dBFS
SILENCE_LEVEL = 0.01  # -40 dBFS: quieter than this at the edges is trimmed before the margins are added
MAX_SOURCE_SECONDS = 60  # read at most this much of a source before arranging it
KEEP_SECONDS = 30  # how long a message address answers after the message would have ended


def voice_settings(entry) -> dict:
    """The intercom's message voice: speed and repeat (Configure > Phones and settings)."""
    from .const import CONF_REPEAT, CONF_VOICE_SPEED  # noqa: PLC0415

    options = entry.options if entry is not None else {}
    return {"speed": float(options.get(CONF_VOICE_SPEED, DEFAULT_VOICE_SPEED)), "repeat": int(options.get(CONF_REPEAT, DEFAULT_REPEAT))}


def go2rtc_url(hass: HomeAssistant) -> str:
    """The go2rtc server AlexxIT/WebRTC uses: its configured address, or the one it runs itself on this host."""
    value = hass.data.get("webrtc")
    if isinstance(value, str) and value:
        return value.rstrip("/")
    return DEFAULT_GO2RTC


def ffmpeg_binary(hass: HomeAssistant) -> str:
    try:
        from homeassistant.components.ffmpeg import get_ffmpeg_manager

        return get_ffmpeg_manager(hass).binary
    except Exception:  # noqa: BLE001 - the ffmpeg integration is not loaded: the binary on the path
        return "ffmpeg"


async def _ffmpeg(hass: HomeAssistant, args: list[str], data: bytes | None, what: str) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(ffmpeg_binary(hass), "-hide_banner", "-v", "error", *args,
                                                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as err:
        raise HomeAssistantError(f"ffmpeg could not be started: {err}") from err
    try:
        out, err = await asyncio.wait_for(proc.communicate(data), timeout=60)
    except TimeoutError as exc:
        proc.kill()
        raise HomeAssistantError(f"ffmpeg took too long ({what})") from exc
    if proc.returncode != 0 or not out:
        raise HomeAssistantError(f"The message could not be converted ({what}): {err.decode(errors='replace').strip()[:300] or 'no audio'}")
    return out


async def async_voice_pcm(hass: HomeAssistant, source: str | None, data: bytes | None, tempo: float) -> array:
    """Any audio as 8 kHz mono 16-bit samples for the intercom's loudspeaker: slowed by `tempo` keeping the pitch
    (atempo), voice band 300-3400 Hz before going down to 8 kHz, then a gentle compressor for intelligibility."""
    filters = ([f"atempo={tempo:.3f}"] if abs(tempo - 1) > 0.001 else []) + [
        "highpass=f=300", "lowpass=f=3400", "aresample=8000",
        "acompressor=threshold=0.1:ratio=3:attack=5:release=80:makeup=2",
    ]
    out = await _ffmpeg(hass, ["-i", source or "pipe:0", "-vn", "-ac", "1", "-af", ",".join(filters), "-ar", "8000",
                               "-t", str(MAX_SOURCE_SECONDS), "-f", "s16le", "-c:a", "pcm_s16le", "pipe:1"], data, "voice")
    samples = array("h")
    samples.frombytes(out[: len(out) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def arrange(samples: array, repeat: int = 1) -> array:
    """The message as the door plays it: the edges' silence trimmed, the peak at -3 dBFS, 0.4 s of silence first (the
    line opens its audio without eating the start) and 0.2 s at the end; said twice with 0.7 s between when asked
    and when both fit in 15 s. Always at most 15 s."""
    quiet = int(32767 * SILENCE_LEVEL)
    loud = [i for i in range(len(samples)) if abs(samples[i]) > quiet]
    voice = samples[loud[0]: loud[-1] + 1] if loud else array("h")
    peak = max((abs(v) for v in voice), default=0)
    if peak:
        gain = PEAK_LEVEL * 32767 / peak
        voice = array("h", (max(-32767, min(32767, int(round(v * gain)))) for v in voice))
    def silence(seconds: float) -> array:
        return array("h", bytes(int(seconds * 8000) * 2))
    body = voice
    room = MAX_MESSAGE_SECONDS * 8000 - int((LEAD_SECONDS + TAIL_SECONDS) * 8000)
    if repeat >= 2 and 2 * len(voice) + int(REPEAT_GAP_SECONDS * 8000) <= room:
        body = voice + silence(REPEAT_GAP_SECONDS) + voice
    out = silence(LEAD_SECONDS) + body[:room] + silence(TAIL_SECONDS)
    return out[: MAX_MESSAGE_SECONDS * 8000]


async def async_encode_pcma(hass: HomeAssistant, samples: array) -> bytes:
    raw = array("h", samples)
    if sys.byteorder == "big":
        raw.byteswap()
    return await _ffmpeg(hass, ["-f", "s16le", "-ar", "8000", "-ac", "1", "-i", "pipe:0", "-c:a", "pcm_alaw", "-f", "wav", "pipe:1"],
                         raw.tobytes(), "encode")


def wav_seconds(wav: bytes) -> float:
    return max(0, len(wav) - WAV_HEADER) / PCMA_BYTES_PER_SECOND


def tts_speed_options(hass: HomeAssistant, engine: str | None, speed: float) -> dict | None:
    """Text to speech options for a slower voice, when the engine has one ("speed", or Piper-style "length_scale")."""
    try:
        from homeassistant.components import tts
        from homeassistant.components.tts.helper import get_engine_instance

        instance = get_engine_instance(hass, tts.async_resolve_engine(hass, engine) or "")
        supported = set(instance.supported_options or []) if instance else set()
    except Exception:  # noqa: BLE001 - unknown engine: slowed down by ffmpeg instead
        return None
    if "speed" in supported:
        return {"speed": speed}
    if "length_scale" in supported:
        return {"length_scale": round(1 / speed, 3)}
    return None


async def async_tts_audio_at(hass: HomeAssistant, message: str, engine: str | None, speed: float) -> tuple[bytes, bool]:
    """The message spoken at the voice speed: by the engine when it can (True), else at its own speed (False)."""
    options = tts_speed_options(hass, engine, speed) if abs(speed - 1) > 0.001 else None
    if options:
        try:
            return await async_tts_audio(hass, message, engine, options), True
        except HomeAssistantError:
            _LOGGER.debug("Text to speech refused %s; slowing down with ffmpeg", options)
    return await async_tts_audio(hass, message, engine), False


async def async_tts_audio(hass: HomeAssistant, message: str, engine: str | None, options: dict | None = None) -> bytes:
    """The message spoken by Home Assistant's text to speech (the default engine unless one is given)."""
    from homeassistant.components import tts

    try:
        media_id = tts.generate_media_source_id(hass, message, engine=engine, options=options)
        _ext, data = await tts.async_get_media_source_audio(hass, media_id)
    except HomeAssistantError:
        raise
    except Exception as err:  # noqa: BLE001
        raise HomeAssistantError(f"Text to speech failed: {err}") from err
    return data


async def async_media_audio(hass: HomeAssistant, media: str) -> tuple[str | None, bytes | None]:
    """A sound file: a media-source id, an http(s) address, or a path Home Assistant may read."""
    if media.startswith("media-source://"):
        from homeassistant.components import media_source
        from homeassistant.components.media_player.browse_media import async_process_play_media_url

        if media.startswith("media-source://tts/"):
            from homeassistant.components import tts

            return None, (await tts.async_get_media_source_audio(hass, media))[1]
        resolved = await media_source.async_resolve_media(hass, media, None)
        media = async_process_play_media_url(hass, resolved.url)
    if media.startswith(("http://", "https://")):
        session = async_get_clientsession(hass)
        async with session.get(media, timeout=30) as response:
            if response.status != 200:
                raise HomeAssistantError(f"The sound file could not be fetched (HTTP {response.status})")
            return None, await response.read()
    if not hass.config.is_allowed_path(media) or not await hass.async_add_executor_job(os.path.isfile, media):
        raise ServiceValidationError(f"{media} is not a file Home Assistant may read (allowlist_external_dirs)")
    return media, None


class MessageView(HomeAssistantView):
    """GET /api/wibox_intercom_call/message/<random>.wav: a message for go2rtc, for a short while only.

    No login: go2rtc has none. The address is random (192 bits), lives only while the message plays, and gives only
    that audio.
    """

    url = MESSAGE_PATH + "/{token}"
    name = "api:wibox_intercom_call:message"
    requires_auth = False

    async def get(self, request: web.Request, token: str) -> web.Response:
        messages = request.app[KEY_HASS].data.get(DOMAIN, {}).get("messages", {})
        item = messages.get(token.removesuffix(".wav"))
        if item is None or item[1] < time.time():
            return web.Response(status=404)
        return web.Response(body=item[0], content_type="audio/wav", headers={"Cache-Control": "no-store"})


def ha_url_for_go2rtc(hass: HomeAssistant) -> str:
    """Where go2rtc fetches the message from Home Assistant: the internal address (go2rtc is on the home network)."""
    try:
        return get_url(hass, allow_external=False, allow_cloud=False, prefer_external=False)
    except NoURLAvailableError:
        try:
            return get_url(hass, allow_cloud=False)
        except NoURLAvailableError as err:
            raise HomeAssistantError("Home Assistant has no address go2rtc could fetch the message from (Settings > System > Network)") from err


async def async_play(hass: HomeAssistant, camera_entity: str, wav: bytes, go2rtc: str | None = None, source: str | None = None) -> float:
    """Plays a PCMA WAV through the camera's two-way audio. Returns its length in seconds once go2rtc took it."""
    seconds = wav_seconds(wav)
    token = secrets.token_hex(24)
    messages: dict = hass.data[DOMAIN].setdefault("messages", {})
    now = time.time()
    for old in [t for t, (_, until) in messages.items() if until < now]:
        messages.pop(old, None)
    messages[token] = (wav, now + seconds + KEEP_SECONDS)

    server = (go2rtc or go2rtc_url(hass)).rstrip("/")
    try:
        source = source or await camera.async_get_stream_source(hass, camera_entity)
    except Exception as err:  # noqa: BLE001
        messages.pop(token, None)
        raise HomeAssistantError(f"{camera_entity} has no stream: {err}") from err
    if not source:
        messages.pop(token, None)
        raise HomeAssistantError(f"{camera_entity} has no stream source")
    audio = f"ffmpeg:{ha_url_for_go2rtc(hass)}{MESSAGE_PATH}/{token}.wav#input=file#audio=pcma"
    session = async_get_clientsession(hass, verify_ssl=False)
    try:
        # The stream under the name AlexxIT/WebRTC gives it, so a call that is on and the message share one session.
        async with session.patch(f"{server}/api/streams", params={"name": camera_entity, "src": source}, timeout=10) as r:
            if r.status >= 400:
                raise HomeAssistantError(f"go2rtc refused the camera stream (HTTP {r.status}): {(await r.text()).strip()[:200]}")
        async with session.post(f"{server}/api/streams", params={"dst": camera_entity, "src": audio}, timeout=20) as r:
            if r.status >= 400:
                text = (await r.text()).strip()[:200]
                if "consumer" in text:
                    raise HomeAssistantError(f"The camera offers no two-way audio (go2rtc: {text})")
                raise HomeAssistantError(f"go2rtc could not play the message (HTTP {r.status}): {text}")
    except (TimeoutError, OSError) as err:
        messages.pop(token, None)
        raise HomeAssistantError(f"go2rtc at {server} could not be reached: {err}") from err
    except HomeAssistantError:
        messages.pop(token, None)
        raise
    _LOGGER.debug("Message of %.1f s sent to %s through %s (%s)", seconds, camera_entity, server, audio.split("/message/")[0])
    return seconds


async def async_play_message(hass: HomeAssistant, camera_entity: str, message: str | None = None, media: str | None = None,
                             tts_engine: str | None = None, go2rtc: str | None = None, wait: bool = True,
                             source: str | None = None, voice: dict | None = None) -> float:
    """wibox_intercom_call.play_message for one camera: make the audio, convert it, play it. The wait covers the
    whole audio, margins and repeat included, so a door opened afterwards never cuts the message."""
    wav = await async_message_audio(hass, message, media, tts_engine, voice)
    seconds = await async_play(hass, camera_entity, wav, go2rtc, source)
    if wait:
        # Until the audio has really ended at the door: go2rtc starts playing a moment after it took the message.
        await asyncio.sleep(seconds + START_MARGIN)
    return seconds


async def async_message_audio(hass: HomeAssistant, message: str | None, media: str | None, tts_engine: str | None,
                              voice: dict | None = None) -> bytes:
    """The audio of a message exactly as the door gets it (also what the previews play): text to speech (slower by
    the voice speed) or a file, then the same processing (voice band, compression, -3 dBFS peak, margins, repeat),
    PCMA 8 kHz mono, at most 15 s."""
    if bool(message) == bool(media):
        raise ServiceValidationError("Give either a message (text to speech) or media (a sound file)")
    voice = voice or {}
    speed = float(voice.get("speed", DEFAULT_VOICE_SPEED))
    repeat = int(voice.get("repeat", DEFAULT_REPEAT))
    if message:
        data, slowed = await async_tts_audio_at(hass, message, tts_engine, speed)
        pcm = await async_voice_pcm(hass, None, data, 1.0 if slowed else speed)
    else:
        path, data = await async_media_audio(hass, str(media))
        pcm = await async_voice_pcm(hass, path, data, 1.0)  # a sound file keeps its own speed
    return await async_encode_pcma(hass, arrange(pcm, repeat))


async def async_playable(hass: HomeAssistant, door_wav: bytes) -> bytes:
    """The door's audio (A-law) as 16-bit PCM WAV, same sound: many players and phones do not play A-law WAV."""
    args = [ffmpeg_binary(hass), "-hide_banner", "-v", "error", "-i", "pipe:0", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"]
    proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(door_wav), timeout=30)
    if proc.returncode != 0 or len(out) <= WAV_HEADER:
        raise HomeAssistantError(f"The preview could not be made: {err.decode(errors='replace').strip()[:200]}")
    return out


async def async_preview_audio(hass: HomeAssistant, message: str | None, media: str | None = None, tts_engine: str | None = None,
                              voice: dict | None = None) -> bytes:
    """What play_message would say at the door, as a playable WAV. The intercom is not used."""
    return await async_playable(hass, await async_message_audio(hass, message, media, tts_engine, voice))


def serve(hass: HomeAssistant, wav: bytes, seconds: float) -> str:
    """Serves a WAV from a random address for a while; returns the full address (Home Assistant's internal one)."""
    token = secrets.token_hex(24)
    messages: dict = hass.data[DOMAIN].setdefault("messages", {})
    now = time.time()
    for old in [t for t, (_, until) in messages.items() if until < now]:
        messages.pop(old, None)
    messages[token] = (wav, now + seconds + KEEP_SECONDS)
    return f"{ha_url_for_go2rtc(hass)}{MESSAGE_PATH}/{token}.wav"


async def async_preview_message(hass: HomeAssistant, media_player: str, message: str | None = None, media: str | None = None,
                                tts_engine: str | None = None, voice: dict | None = None) -> float:
    """wibox_intercom_call.preview_message: the message on a media player, never through the intercom."""
    wav = await async_preview_audio(hass, message, media, tts_engine, voice)
    seconds = (len(wav) - WAV_HEADER) / 16000
    url = serve(hass, wav, seconds + 60)
    await hass.services.async_call(
        "media_player", "play_media",
        {"entity_id": media_player, "media_content_id": url, "media_content_type": "music"},
        blocking=True,
    )
    return seconds


PREVIEW_PATH = "/api/wibox_intercom_call/preview"
PREVIEW_MINUTES = 10


PLAYER_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>body{{font-family:sans-serif;background:#111;color:#eee;display:flex;flex-direction:column;
align-items:center;justify-content:center;min-height:90vh;margin:0}}audio{{width:min(90vw,420px)}}p{{max-width:90vw}}</style>
</head><body><p>{message}</p><audio controls autoplay src="{wav}"></audio></body></html>
"""


class PreviewView(HomeAssistantView):
    """A message preview for the browser that configures, with Home Assistant's login or a signed link (authSig):
    /api/wibox_intercom_call/preview/<random>      a minimal page that plays it (<audio controls autoplay>)
    /api/wibox_intercom_call/preview/<random>.wav  the audio itself, served to play inline
    """

    url = PREVIEW_PATH + "/{token}"
    name = "api:wibox_intercom_call:preview"
    requires_auth = True

    async def get(self, request: web.Request, token: str) -> web.Response:
        previews = request.app[KEY_HASS].data.get(DOMAIN, {}).get("previews", {})
        item = previews.get(token.removesuffix(".wav"))
        if item is None or item["until"] < time.time():
            return web.Response(status=404)
        headers = {"Cache-Control": "no-store"}
        if token.endswith(".wav"):
            return web.Response(body=item["wav"], content_type="audio/wav", headers={**headers, "Content-Disposition": 'inline; filename="preview.wav"'})
        page = PLAYER_PAGE.format(title="WiBox Intercom Call", message=html.escape(item["message"]), wav=html.escape(item["wav_link"]))
        return web.Response(text=page, content_type="text/html", headers=headers)


async def async_signed_preview(hass: HomeAssistant, message: str, tts_engine: str | None = None, voice: dict | None = None) -> tuple[str, float]:
    """Makes the preview (same audio as play_message, go2rtc untouched) and returns a signed, short-lived relative link
    to a page that plays it, for the browser of the person configuring, and its length in seconds."""
    wav = await async_preview_audio(hass, message, None, tts_engine, voice)
    token = secrets.token_hex(24)
    previews: dict = hass.data[DOMAIN].setdefault("previews", {})
    now = time.time()
    for old in [t for t, item in previews.items() if item["until"] < now]:
        previews.pop(old, None)
    expires = timedelta(minutes=PREVIEW_MINUTES)
    previews[token] = {"wav": wav, "until": now + PREVIEW_MINUTES * 60, "message": message,
                       "wav_link": async_sign_path(hass, f"{PREVIEW_PATH}/{token}.wav", expires)}
    return async_sign_path(hass, f"{PREVIEW_PATH}/{token}", expires), (len(wav) - WAV_HEADER) / 16000
