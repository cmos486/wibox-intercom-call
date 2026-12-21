"""What happens on a ring: the phones are woken, a snapshot is taken, and the ring ends answered or missed."""

from __future__ import annotations

import json
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .answered import RINGING, start_ring
from .const import (
    APP_ACTIVITY,
    APP_PACKAGE,
    CONF_CAMERA,
    CONF_ICE,
    CONF_LIVE_RING,
    CONF_MAX_CALL,
    DEFAULT_MAX_CALL,
    APP_OPEN_TEST,
    CONF_NAME,
    CONF_NOTIFY,
    CONF_OPEN_DOOR,
    CONF_PHONE_MODES,
    CONF_RING_MODE,
    CONF_SNAPSHOT,
    DEFAULT_ICE,
    DEFAULT_RING_MODE,
    DOMAIN,
    EVENT_RING,
    SIGN_SECONDS,
)
from .crypto import seal
from .history import history
from .keys import PhoneKeys
from .quick import base_url, frigate_view, public_view
from .snapshot import async_take, store_snapshot

_LOGGER = logging.getLogger(__name__)

TEXTS = {
    "en": {"ring": "Someone is at the door", "unpaired": "Someone is at the door. Pair this phone with WiBox Call to answer.", "answer": "Answer", "missed": "Missed call", "add": "Tap to add your intercoms to this phone.", "add_button": "Add intercoms", "open": "Open door", "default_name": "Front door", "play_preview": "Play the preview (new tab)"},
    "es": {"ring": "Llaman a la puerta", "unpaired": "Llaman a la puerta. Empareja este m\u00f3vil con WiBox Call para contestar.", "answer": "Contestar", "missed": "Llamada perdida", "add": "Toca para a\u00f1adir tus porteros a este m\u00f3vil.", "add_button": "A\u00f1adir porteros", "open": "Abrir puerta", "default_name": "Portero", "play_preview": "Reproducir la previsualizaci\u00f3n (pesta\u00f1a nueva)"},
    "ca": {"ring": "Truquen a la porta", "unpaired": "Truquen a la porta. Aparella aquest m\u00f2bil amb WiBox Call per respondre.", "answer": "Respondre", "missed": "Trucada perduda", "add": "Toca per afegir els teus porters a aquest m\u00f2bil.", "add_button": "Afegeix porters", "open": "Obrir porta", "default_name": "Porter", "play_preview": "Reproduir la previsualitzaci\u00f3 (pestanya nova)"},
}


def text(hass: HomeAssistant, key: str) -> str:
    return TEXTS.get((hass.config.language or "en").split("-")[0], TEXTS["en"])[key]


def ice_servers(entry: ConfigEntry) -> list[str]:
    return [u.strip() for u in str(entry.options.get(CONF_ICE, DEFAULT_ICE)).split(",") if u.strip()]


def webrtc_view(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """Where the app opens the signalling socket (a signed path, short-lived) and the ICE servers it uses."""
    return {"ws": hass.data[DOMAIN]["signer"].sign(entry.data[CONF_CAMERA]), "exp": int(time.time()) + SIGN_SECONDS, "ice": ice_servers(entry)}


def intent_uri(*packages: str) -> str:
    """The link a notification opens: this app only, with the sealed package(s) attached ("blob", "blob1", ...)."""
    extras = ";".join(f"S.blob{'' if i == 0 else i}={package}" for i, package in enumerate(packages))
    return f"intent:#Intent;package={APP_PACKAGE};component={APP_ACTIVITY};{extras};end"


def build_package(hass: HomeAssistant, entry: ConfigEntry, ring: bool = False, ring_id: str = "") -> bytes:
    """What the app needs to know about this intercom, as JSON; it is sealed per phone before it is sent."""
    return json.dumps(
        {
            "v": 1,
            "doorbell": entry.entry_id,
            "name": entry.data[CONF_NAME],
            "issued": int(time.time()),
            "ring": ring,
            "ringId": ring_id,
            "liveRing": bool(entry.options.get(CONF_LIVE_RING, False)),
            "maxCall": max_call(entry),
            "openDoor": bool(entry.data.get(CONF_OPEN_DOOR)),  # the app shows its fixed "Open door" button
            "webrtc": webrtc_view(hass, entry),
            "buttons": public_view(entry),
            "ha": base_url(hass),
            "app": hass.data[DOMAIN]["app_webhook"],
            "frigate": frigate_view(entry),
        },
        separators=(",", ":"),
    ).encode()


# FCM high priority and no time to live: a ring must reach a phone in Doze at once, not at its next maintenance window
# (a real ring with normal priority arrived 19 s late). The Companion app passes these on for commands too.
URGENT = {"priority": "high", "ttl": 0}


def direct_payload(packages: list[str]) -> dict:
    """The Home Assistant app's `command_activity`: it launches WiBox Call itself, with the sealed package(s) as extras.

    "blob:<value>:String,blob1:...": a name, the value, and its type (so a value is never taken for a number).
    Android lets only the person allow this, once, as "Display over other apps" for the Home Assistant app.
    """
    return {
        "message": "command_activity",
        "data": {
            "intent_package_name": APP_PACKAGE,
            "intent_class_name": f"{APP_PACKAGE}.CallActivity",
            "intent_action": "android.intent.action.MAIN",
            "intent_extras": ",".join(f"blob{'' if i == 0 else i}:{package}:String" for i, package in enumerate(packages)),
            **URGENT,
        },
    }


def max_call(entry: ConfigEntry) -> int:
    """Seconds after which the app hangs up a call, so a forgotten call does not hold the intercom bus."""
    return int(entry.options.get(CONF_MAX_CALL, DEFAULT_MAX_CALL))


def open_test_payload(package: str) -> dict:
    """A `command_activity` that opens the app's test screen: the same way a ring opens the app, without ringing."""
    return {
        "message": "command_activity",
        "data": {
            "intent_package_name": APP_PACKAGE,
            "intent_class_name": APP_OPEN_TEST,
            "intent_action": "android.intent.action.MAIN",
            "intent_extras": f"probe:{package}:String",
            **URGENT,
        },
    }


async def async_open_test(hass: HomeAssistant, service: str) -> bool:
    """Ask the Home Assistant app on this phone to open WiBox Call's test screen. False when the phone is not paired."""
    paired = hass.data[DOMAIN]["keys"].get(service)
    if paired is None:
        return False
    body = json.dumps({"probe": True, "issued": int(time.time())}, separators=(",", ":")).encode()
    await _notify(hass, service, open_test_payload(seal(paired[0], paired[1], body)))
    return True


def tag(entry: ConfigEntry) -> str:
    return f"{DOMAIN}_{entry.entry_id}"


async def _notify(hass: HomeAssistant, service: str, payload: dict) -> None:
    try:
        await hass.services.async_call("notify", service, payload, blocking=False)
    except Exception as err:  # noqa: BLE001 - one phone failing must not stop the others
        _LOGGER.warning("Could not notify %s: %s", service, err)


def phone_mode(entry: ConfigEntry, service: str) -> str:
    """How a ring reaches this phone: its own choice from pairing, else the intercom's default."""
    return entry.options.get(CONF_PHONE_MODES, {}).get(service) or entry.options.get(CONF_RING_MODE, DEFAULT_RING_MODE)


async def async_ring(hass: HomeAssistant, entry: ConfigEntry, kind: str, call_id: str | None = None) -> str:
    """Handle one ring of this intercom. The app is opened first (it starts the video itself); the snapshot follows."""
    name = entry.data[CONF_NAME]
    ring_id = start_ring(hass, entry, call_id)
    hass.data[DOMAIN].setdefault("snapshots", {}).pop(entry.entry_id, None)  # never the picture of the last ring
    hass.bus.async_fire(EVENT_RING, {"intercom": entry.entry_id, "name": name, "kind": kind, "ring": ring_id})

    keys: PhoneKeys = hass.data[DOMAIN]["keys"]
    package = build_package(hass, entry, ring=True, ring_id=ring_id)
    phones = list(entry.options.get(CONF_NOTIFY, []))
    sealed: dict[str, str | None] = {}
    for service in phones:
        paired = keys.get(service)
        sealed[service] = seal(paired[0], paired[1], package) if paired is not None else None
        if sealed[service] is not None and phone_mode(entry, service) in ("open_app", "both"):
            await _notify(hass, service, direct_payload([sealed[service]]))

    # The notification goes out now too: the snapshot can take seconds (retries), the picture follows in an update.
    notified: dict[str, dict] = {}
    for service in phones:
        if sealed[service] is not None and phone_mode(entry, service) == "open_app":
            continue
        payload = {
            "title": name,
            "message": text(hass, "ring"),
            "data": {"tag": tag(entry), "channel": "wibox_call_ring", "importance": "high", **URGENT},
        }
        if sealed[service] is not None:
            uri = intent_uri(sealed[service])
            payload["data"]["clickAction"] = uri
            payload["data"]["actions"] = [{"action": "URI", "title": text(hass, "answer"), "uri": uri}]
        else:
            payload["message"] = text(hass, "unpaired")
        notified[service] = payload
        await _notify(hass, service, payload)

    sources = [s for s in (entry.data.get(CONF_CAMERA), entry.options.get(CONF_SNAPSHOT)) if s]
    if (data := await async_take(hass, sources)) is not None:
        # Kept in memory and shown from an address that needs a login: the Companion app sends its own.
        image = f"{store_snapshot(hass, entry.entry_id, data)}?t={int(time.time())}"
        await history(hass).async_photo(entry.entry_id, ring_id, data)
        current = hass.data[DOMAIN].get("rings", {}).get(entry.entry_id) or {}
        if current.get("id") != ring_id or current.get("state") != RINGING:
            return ring_id  # answered, missed or a newer ring meanwhile: the notification is not put back
        for service, payload in notified.items():
            # Same tag: replaces the notification with the picture, without ringing a second time.
            update = {**payload, "data": {**payload["data"], "image": image, "alert_once": True}}
            await _notify(hass, service, update)
    return ring_id


async def async_ring_ended(hass: HomeAssistant, entry: ConfigEntry, missed: bool) -> None:
    """Answered: the ring notification goes away. Missed: it becomes a missed call notification, with the picture.

    When the app was opened on the phone too (ring mode open_app or both) the app posts its own missed call
    notification, so the one from Home Assistant is only taken away.
    """
    keys: PhoneKeys = hass.data[DOMAIN]["keys"]
    for service in entry.options.get(CONF_NOTIFY, []):
        app_opened = phone_mode(entry, service) != "notify" and keys.get(service) is not None
        if not missed or app_opened:
            await _notify(hass, service, {"message": "clear_notification", "data": {"tag": tag(entry)}})
            continue
        payload = {"title": entry.data[CONF_NAME], "message": text(hass, "missed"), "data": {"tag": tag(entry), "channel": "wibox_call_missed"}}
        if entry.entry_id in hass.data[DOMAIN].get("snapshots", {}):
            payload["data"]["image"] = f"/api/wibox_intercom_call/snapshot/{entry.entry_id}?t={int(time.time())}"
        await _notify(hass, service, payload)


MAX_SENT = 10  # the app takes up to this many intercoms from one notification


async def async_send_doorbells(hass: HomeAssistant, services: list[str] | None = None, direct: bool = False) -> list[str]:
    """Send every intercom to paired phones (all of them by default), so the app knows them without waiting for a ring.

    By default one notification per phone: a tap adds the intercoms to the app and opens the first. With `direct`, the
    Home Assistant app launches WiBox Call itself (`command_activity`). Returns the phones it went to.
    """
    keys: PhoneKeys = hass.data[DOMAIN]["keys"]
    entries = hass.config_entries.async_loaded_entries(DOMAIN)[:MAX_SENT]
    sent: list[str] = []
    for service in services if services is not None else sorted(keys.paired()):
        paired = keys.get(service)
        if paired is None or not entries:
            continue
        packages = [seal(paired[0], paired[1], build_package(hass, entry)) for entry in entries]
        if direct:
            payload = direct_payload(packages)
        else:
            uri = intent_uri(*packages)
            payload = {
                "title": "WiBox Call",
                "message": text(hass, "add"),
                "data": {"tag": f"{DOMAIN}_doorbells", "clickAction": uri, "actions": [{"action": "URI", "title": text(hass, "add_button"), "uri": uri}]},
            }
        await _notify(hass, service, payload)
        sent.append(service)
    return sent
