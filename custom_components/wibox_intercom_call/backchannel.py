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
from datetime import timedelta
import logging
import os
import secrets
import time

from aiohttp import web
from homeassistant.components import camera
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DEFAULT_GO2RTC, DOMAIN, MAX_MESSAGE_SECONDS

_LOGGER = logging.getLogger(__name__)

MESSAGE_PATH = "/api/wibox_intercom_call/message"
WAV_HEADER = 44
PCMA_BYTES_PER_SECOND = 8000
START_MARGIN = 0.5  # seconds go2rtc takes to start a message (ffmpeg, RTSP setup), seen about 0.1-0.3 s in CI
KEEP_SECONDS = 30  # how long a message address answers after the message would have ended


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


def wav_seconds(wav: bytes) -> float:
    return max(0, len(wav) - WAV_HEADER) / PCMA_BYTES_PER_SECOND


async def async_convert(hass: HomeAssistant, source: str | None, data: bytes | None = None, limit: int = MAX_MESSAGE_SECONDS) -> bytes:
    """Any audio (a file, an address, or bytes) as a PCMA 8 kHz mono WAV of at most `limit` seconds."""
    args = [ffmpeg_binary(hass), "-hide_banner", "-v", "error", "-i", source if source else "pipe:0",
            "-t", str(limit), "-vn", "-ac", "1", "-ar", "8000", "-c:a", "pcm_alaw", "-f", "wav", "pipe:1"]
    try:
        proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as err:
        raise HomeAssistantError(f"ffmpeg could not be started: {err}") from err
    try:
        out, err = await asyncio.wait_for(proc.communicate(data), timeout=60)
    except TimeoutError as exc:
        proc.kill()
        raise HomeAssistantError("ffmpeg took too long to convert the message") from exc
    if proc.returncode != 0 or len(out) <= WAV_HEADER:
        raise HomeAssistantError(f"The message could not be converted: {err.decode(errors='replace').strip()[:300] or 'no audio'}")
    return out


async def async_tts_audio(hass: HomeAssistant, message: str, engine: str | None) -> bytes:
    """The message spoken by Home Assistant's text to speech (the default engine unless one is given)."""
    from homeassistant.components import tts

    try:
        media_id = tts.generate_media_source_id(hass, message, engine=engine)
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
                             source: str | None = None) -> float:
    """wibox_intercom_call.play_message for one camera: make the audio, convert it, play it."""
    wav = await async_message_audio(hass, message, media, tts_engine)
    seconds = await async_play(hass, camera_entity, wav, go2rtc, source)
    if wait:
        # Until the audio has really ended at the door: go2rtc starts playing a moment after it took the message.
        await asyncio.sleep(seconds + START_MARGIN)
    return seconds


async def async_message_audio(hass: HomeAssistant, message: str | None, media: str | None, tts_engine: str | None) -> bytes:
    """The audio of a message exactly as the door gets it: same text to speech or file, PCMA 8 kHz mono, cut at 15 s."""
    if bool(message) == bool(media):
        raise ServiceValidationError("Give either a message (text to speech) or media (a sound file)")
    if message:
        return await async_convert(hass, None, await async_tts_audio(hass, message, tts_engine))
    path, data = await async_media_audio(hass, str(media))
    return await async_convert(hass, path, data)


async def async_playable(hass: HomeAssistant, door_wav: bytes) -> bytes:
    """The door's audio (A-law) as 16-bit PCM WAV, same sound: many players and phones do not play A-law WAV."""
    args = [ffmpeg_binary(hass), "-hide_banner", "-v", "error", "-i", "pipe:0", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"]
    proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(door_wav), timeout=30)
    if proc.returncode != 0 or len(out) <= WAV_HEADER:
        raise HomeAssistantError(f"The preview could not be made: {err.decode(errors='replace').strip()[:200]}")
    return out


async def async_preview_audio(hass: HomeAssistant, message: str | None, media: str | None = None, tts_engine: str | None = None) -> bytes:
    """What play_message would say at the door, as a playable WAV. The intercom is not used."""
    return await async_playable(hass, await async_message_audio(hass, message, media, tts_engine))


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
                                tts_engine: str | None = None) -> float:
    """wibox_intercom_call.preview_message: the message on a media player, never through the intercom."""
    wav = await async_preview_audio(hass, message, media, tts_engine)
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


class PreviewView(HomeAssistantView):
    """GET /api/wibox_intercom_call/preview/<random>.wav?authSig=...: a message preview for the browser that configures.

    Needs Home Assistant's login or a signed link (authSig, a few minutes): the address from async_signed_preview.
    """

    url = PREVIEW_PATH + "/{token}"
    name = "api:wibox_intercom_call:preview"
    requires_auth = True

    async def get(self, request: web.Request, token: str) -> web.Response:
        previews = request.app[KEY_HASS].data.get(DOMAIN, {}).get("previews", {})
        item = previews.get(token.removesuffix(".wav"))
        if item is None or item[1] < time.time():
            return web.Response(status=404)
        return web.Response(body=item[0], content_type="audio/wav", headers={"Cache-Control": "no-store"})


async def async_signed_preview(hass: HomeAssistant, message: str, tts_engine: str | None = None) -> tuple[str, float]:
    """Makes the preview (same audio as play_message, go2rtc untouched) and returns a signed, short-lived relative link
    to it, for the browser of the person configuring, and its length in seconds."""
    wav = await async_preview_audio(hass, message, None, tts_engine)
    token = secrets.token_hex(24)
    previews: dict = hass.data[DOMAIN].setdefault("previews", {})
    now = time.time()
    for old in [t for t, (_, until) in previews.items() if until < now]:
        previews.pop(old, None)
    previews[token] = (wav, now + PREVIEW_MINUTES * 60)
    link = async_sign_path(hass, f"{PREVIEW_PATH}/{token}.wav", timedelta(minutes=PREVIEW_MINUTES))
    return link, (len(wav) - WAV_HEADER) / 16000
