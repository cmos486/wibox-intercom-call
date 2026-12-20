"""The way back from the app: encrypted messages that Home Assistant checks and carries out.

The app posts a sealed package, made with the key it shares with Home Assistant, to a webhook only the paired phones
know. A message is only acted on when it can be opened with that phone's key, is recent, and has not been seen before.
The webhook is reachable from outside the home network (local_only=False): without the phone's key nothing can be done.

Messages ("type"):
    button    {"button": n}   run quick option n
    answered  {"ring": id}    this phone answered: the others stop
    poll      {"ring": id}    -> {"state": "ringing" | "answered" | "missed" | "unknown", "answered": bool,
                                  "sealed": <package with {"desc": text}> once the ring has a description}
                              The app asks every couple of seconds while it rings, and every DESCRIPTION_POLL s
                              during the answered call until a description came (or the ring is over).
    webrtc    {}              -> {"sealed": <package with {"webrtc": {...}}>}: a fresh signed signalling URL
    snapshot  {}              -> {"sealed": <package with {"jpeg": base64}>} or 404 while there is none
    open_test {}              Home Assistant opens the app's test screen on this phone (command_activity)
    open_door {}              the fixed "Open door" button: the intercom's open door button (v0.3.2)
    preview   {"button": n}   -> {"sealed": <package with {"wav": base64}>}: what message option n says, as a
                              16-bit WAV for the phone to play itself; the intercom is not used (v0.3.2)
"""

from __future__ import annotations

import base64
import json
import logging
import secrets
import time

from aiohttp import web
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .answered import ANSWERED, mark_answered, ring_description, ring_state
from .const import APP_MESSAGE_WINDOW, APP_NONCE_KEEP, DOMAIN
from .crypto import SealError, open_package, package_phone_id, seal
from .backchannel import async_preview_audio
from .quick import Seen, async_open_door, async_run, option_by_id
from .ring import async_open_test, webrtc_view

_LOGGER = logging.getLogger(__name__)

TYPES = ("button", "answered", "poll", "webrtc", "snapshot", "open_test", "open_door", "preview")


async def async_setup_app_channel(hass: HomeAssistant) -> str:
    """Registers the webhook for the app's messages; returns its id, which goes to the phones in their packages."""
    store: Store[dict] = Store(hass, 1, f"{DOMAIN}.app")
    webhook_id = (await store.async_load() or {}).get("webhook_id")
    if not webhook_id:
        webhook_id = secrets.token_hex(24)
        await store.async_save({"webhook_id": webhook_id})
    seen = Seen()

    async def handle(hass: HomeAssistant, _id: str, request: web.Request) -> web.Response:
        text = (await request.text()).strip()
        try:
            phone_id = package_phone_id(text)
            phone = hass.data[DOMAIN]["keys"].find(phone_id)
            if phone is None:
                return web.json_response({"ok": False, "error": "unknown phone"}, status=401)
            message = json.loads(open_package(phone[1], text))
        except (SealError, ValueError, KeyError):
            return web.json_response({"ok": False, "error": "not readable"}, status=400)

        # Recent, and never seen before: an old or copied message does nothing.
        if abs(time.time() - float(message.get("t", 0))) > APP_MESSAGE_WINDOW:
            return web.json_response({"ok": False, "error": "too old"}, status=400)
        if not message.get("n") or not seen.fresh(str(message["n"]), APP_NONCE_KEEP):
            return web.json_response({"ok": False, "error": "seen before"}, status=400)

        entry = next((e for e in hass.config_entries.async_loaded_entries(DOMAIN) if e.entry_id == message.get("doorbell")), None)
        kind = message.get("type")
        if entry is None or kind not in TYPES:
            return web.json_response({"ok": False, "error": "unknown"}, status=404)

        def sealed(payload: dict) -> web.Response:
            body = json.dumps(payload, separators=(",", ":")).encode()
            return web.json_response({"ok": True, "sealed": seal(phone_id, phone[1], body)})

        if kind == "answered":
            return web.json_response({"ok": mark_answered(hass, entry, str(message.get("ring", "")) or None, phone[0])})
        if kind == "poll":
            ring_id = str(message.get("ring", ""))
            state = ring_state(hass, entry, ring_id)
            answer = {"ok": True, "state": state, "answered": state == ANSWERED}
            if desc := ring_description(hass, entry, ring_id):
                # Only the phones of this ring can read it: sealed with the asking phone's key.
                answer["sealed"] = seal(phone_id, phone[1], json.dumps({"desc": desc}, separators=(",", ":")).encode())
            return web.json_response(answer)
        if kind == "webrtc":
            return sealed({"webrtc": webrtc_view(hass, entry)})
        if kind == "open_door":
            try:
                done = await async_open_door(hass, entry)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Open door failed: %s", err)
                return web.json_response({"ok": False, "error": "failed"}, status=500)
            return web.json_response({"ok": done}, status=200 if done else 404)
        if kind == "preview":
            option = option_by_id(entry, int(message.get("button", -1)))
            if option is None or not option.get("message"):
                return web.json_response({"ok": False, "error": "no such message"}, status=404)
            try:
                wav = await async_preview_audio(hass, option["message"])
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Preview of option %s failed: %s", option["id"], err)
                return web.json_response({"ok": False, "error": "failed"}, status=500)
            return sealed({"wav": base64.b64encode(wav).decode("ascii")})
        if kind == "open_test":
            return web.json_response({"ok": await async_open_test(hass, phone[0])})
        if kind == "snapshot":
            jpeg = hass.data[DOMAIN].get("snapshots", {}).get(entry.entry_id)
            if jpeg is None:
                return web.json_response({"ok": False, "error": "no snapshot"}, status=404)
            return sealed({"jpeg": base64.b64encode(jpeg).decode("ascii")})
        try:
            done = await async_run(hass, entry, int(message.get("button", -1)))
        except Exception as err:  # noqa: BLE001 - say it failed, and why in the log
            _LOGGER.warning("Quick option %s failed: %s", message.get("button"), err)
            return web.json_response({"ok": False, "error": "failed"}, status=500)
        return web.json_response({"ok": done}, status=200 if done else 404)

    webhook.async_register(hass, DOMAIN, "WiBox Call app", webhook_id, handle, local_only=False, allowed_methods=["POST"])
    return webhook_id
