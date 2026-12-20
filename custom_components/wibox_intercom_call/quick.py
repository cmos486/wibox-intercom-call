"""The quick options: shortcuts a person picks on the ringing and call screens, such as opening the door.

The app never says what to do, only "option 2 was pressed": what that does is kept here, in the intercom's options.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.script import Script

from .const import CONF_CAMERA, CONF_FRIGATE_CAMERA, CONF_FRIGATE_URL, CONF_OPEN_DOOR, CONF_QUICK, DOMAIN, EVENT_BUTTON


def open_door_option(entity_id: str, label: str = "Open door") -> dict[str, Any]:
    """The default quick option: press the WiBox open door button, with hold to confirm."""
    return {"id": 1, "label": label, "icon": "door", "hold": True, "action": [{"action": "button.press", "target": {"entity_id": entity_id}}]}


# Message options: a quick option of this kind speaks a message at the door (play_message) and, when it says so, opens
# the door once the message has ended, after a short wait (the lock's noise would cover the end of the message).
DEFAULT_OPEN_DELAY = 1.0
OPEN_DELAY_RANGE = (0.0, 5.0)
SPEAKER = "\U0001f50a"
DOOR = "\U0001f6aa"

# Ready-made message options, none set up by itself: the person picks one, sees it filled in (and can change the text),
# and saves it. key: (opens the door, {language: (label, message)})
PRESETS: dict[str, tuple[bool, dict[str, tuple[str, str]]]] = {
    "coming": (False, {
        "en": ("Coming down", "I'm coming down."),
        "es": ("Ahora bajo", "Ahora bajo."),
        "ca": ("Ara baixo", "Ara baixo."),
    }),
    "moment": (False, {
        "en": ("One moment", "One moment, please."),
        "es": ("Un momento", "Un momento, por favor."),
        "ca": ("Un moment", "Un moment, si us plau."),
    }),
    "open": (True, {
        "en": ("I'll open", "I'll open the door for you."),
        "es": ("Le abro", "Le abro."),
        "ca": ("Li obro", "Li obro."),
    }),
    "inside": (True, {
        "en": ("Leave it inside", "We're not at home. I'll open the door, please leave it inside the entrance. Thank you."),
        "es": ("D\u00e9jelo en el portal", "No estamos en casa. Le abro, d\u00e9jelo dentro del portal, gracias."),
        "ca": ("Deixi-ho al portal", "No som a casa. Li obro, deixi-ho dins del portal, gr\u00e0cies."),
    }),
    "mailbox": (False, {
        "en": ("Mailbox", "We're not at home. Please leave it in the mailbox. Thank you."),
        "es": ("Buz\u00f3n", "No estamos en casa. D\u00e9jelo en el buz\u00f3n, gracias."),
        "ca": ("B\u00fastia", "No som a casa. Deixi-ho a la b\u00fastia, gr\u00e0cies."),
    }),
    "signature": (False, {
        "en": ("Signature notice", "We're not at home. If you need a signature, please leave a notice in the mailbox. Thank you."),
        "es": ("Aviso de firma", "No estamos en casa. Si necesita firma, deje el aviso en el buz\u00f3n, gracias."),
        "ca": ("Av\u00eds de signatura", "No som a casa. Si necessita signatura, deixi l'av\u00eds a la b\u00fastia, gr\u00e0cies."),
    }),
    "later": (False, {
        "en": ("Come back later", "We're not at home. Please come back later."),
        "es": ("Vuelva m\u00e1s tarde", "No estamos en casa. Por favor, vuelva m\u00e1s tarde."),
        "ca": ("Torni m\u00e9s tard", "No som a casa. Si us plau, torni m\u00e9s tard."),
    }),
    "not_interested": (False, {
        "en": ("Not interested", "We're not interested, thank you."),
        "es": ("No nos interesa", "No nos interesa, gracias."),
        "ca": ("No ens interessa", "No ens interessa, gr\u00e0cies."),
    }),
}


def preset_option(key: str, language: str, open_door: str | None) -> dict[str, Any] | None:
    """A ready-made message option (without its id). None for one that opens the door when there is no door button."""
    opens, texts = PRESETS[key]
    if opens and not open_door:
        return None
    label, message = texts.get(language.split("-")[0], texts["en"])
    return message_option(label, message, opens, DEFAULT_OPEN_DELAY)


def message_option(label: str, message: str, open_door: bool, open_delay: float, icon: str | None = None) -> dict[str, Any]:
    """A message option. One that opens the door always needs hold to confirm."""
    return {
        "label": label,
        "icon": icon or ("door" if open_door else "bell"),
        "hold": True if open_door else False,
        "message": message,
        "open_door": open_door,
        "open_delay": max(OPEN_DELAY_RANGE[0], min(OPEN_DELAY_RANGE[1], float(open_delay))),
    }


def is_message(option: dict[str, Any]) -> bool:
    return bool(option.get("message"))


def listed(option: dict[str, Any]) -> str:
    """An option in Home Assistant's lists: its marks and label and, for a message, the full text it says."""
    if not is_message(option):
        return option["label"]
    return f'{marked_label(option)}  \u2014  "{option["message"]}"'


def marked_label(option: dict[str, Any]) -> str:
    """The label as Home Assistant lists it: a speaker for a message, speaker and door for message + open door."""
    if not is_message(option):
        return option["label"]
    return f"{SPEAKER}{DOOR if option.get('open_door') else ''} {option['label']}"


def is_default_open_door(option: dict[str, Any], entity_id: str | None) -> bool:
    """The "Open door" quick option that setting up an intercom added before v0.3.2 (now a fixed button)."""
    return (not is_message(option) and entity_id is not None
            and option.get("action") == [{"action": "button.press", "target": {"entity_id": entity_id}}])


def without_default_open_door(options: list[dict[str, Any]], entity_id: str | None) -> list[dict[str, Any]]:
    return [o for o in options if not is_default_open_door(o, entity_id)]


async def async_open_door(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """The fixed "Open door" button of the app: the intercom's open door button. False when it has none."""
    door = entry.data.get(CONF_OPEN_DOOR)
    if not door:
        return False
    hass.bus.async_fire(EVENT_BUTTON, {"intercom": entry.entry_id, "button": 0, "label": "open_door"})
    await hass.services.async_call("button", "press", {"entity_id": door}, blocking=True, context=Context())
    return True


def option_by_id(entry: ConfigEntry, option_id: int) -> dict[str, Any] | None:
    return next((o for o in options_of(entry) if o["id"] == option_id), None)


def options_of(entry: ConfigEntry) -> list[dict[str, Any]]:
    return list(entry.options.get(CONF_QUICK, []))


def public_view(entry: ConfigEntry) -> list[dict[str, Any]]:
    """What the phone is told about the options: how to draw them, never what they do."""
    return [
        {"id": o["id"], "label": o["label"], "icon": o["icon"], "hold": bool(o.get("hold")), "msg": is_message(o), "door": bool(o.get("open_door"))}
        for o in options_of(entry)
    ]


def normalize_url(url: str) -> str:
    """An address as people type it ("frigate.local:5000") made into a web address; empty when there is nothing."""
    url = url.strip().rstrip("/")
    if any(c.isspace() for c in url):
        return ""
    if url and not url.startswith(("http://", "https://")):
        url = f"http://{url}"
    return url


def frigate_view(entry: ConfigEntry) -> dict[str, str] | None:
    url = normalize_url(str(entry.options.get(CONF_FRIGATE_URL, "")))
    camera = str(entry.options.get(CONF_FRIGATE_CAMERA, "")).strip()
    if not url or not camera:
        return None
    return {"url": url, "camera": camera}


def base_url(hass: HomeAssistant) -> str:
    """The address the phone reaches Home Assistant on, at home and away: the external one when there is one."""
    try:
        return get_url(hass, allow_internal=True, allow_external=True, prefer_external=True, allow_cloud=False)
    except NoURLAvailableError:
        return ""


async def async_run(hass: HomeAssistant, entry: ConfigEntry, option_id: int) -> bool:
    """Do what option `option_id` of this intercom stands for. False when there is no such option."""
    option = next((o for o in options_of(entry) if o["id"] == option_id), None)
    if option is None:
        return False
    hass.bus.async_fire(EVENT_BUTTON, {"intercom": entry.entry_id, "button": option_id, "label": option["label"]})
    if is_message(option):
        await async_run_message(hass, entry, option)
        return True
    script = Script(hass, cv.SCRIPT_SCHEMA(option["action"]), f"WiBox {option['label']}", DOMAIN)
    await script.async_run(context=Context())
    return True


async def async_run_message(hass: HomeAssistant, entry: ConfigEntry, option: dict[str, Any]) -> None:
    """The message at the door; then, if the option says so, the wait and the door. The door never opens before the
    message has ended: play_message returns when the audio is over."""
    from .backchannel import async_play_message  # noqa: PLC0415 - only for message options

    door = entry.data.get(CONF_OPEN_DOOR)
    if option.get("open_door") and not door:
        raise HomeAssistantError("This intercom has no open door button")
    await async_play_message(hass, entry.data[CONF_CAMERA], message=option["message"])
    if option.get("open_door"):
        await asyncio.sleep(float(option.get("open_delay", DEFAULT_OPEN_DELAY)))
        await hass.services.async_call("button", "press", {"entity_id": door}, blocking=True, context=Context())


class Seen:
    """Message ids already used, for a while: a recorded message sent again does nothing."""

    def __init__(self) -> None:
        self._ids: dict[str, float] = {}

    def fresh(self, message_id: str, keep: int) -> bool:
        now = time.time()
        self._ids = {i: t for i, t in self._ids.items() if now - t < keep}
        if message_id in self._ids:
            return False
        self._ids[message_id] = now
        return True
