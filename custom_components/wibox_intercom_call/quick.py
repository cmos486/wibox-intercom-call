"""The quick options: shortcuts a person picks on the ringing and call screens, such as opening the door.

The app never says what to do, only "option 2 was pressed": what that does is kept here, in the intercom's options.
"""

from __future__ import annotations

import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.script import Script

from .const import CONF_FRIGATE_CAMERA, CONF_FRIGATE_URL, CONF_QUICK, DOMAIN, EVENT_BUTTON


def open_door_option(entity_id: str, label: str = "Open door") -> dict[str, Any]:
    """The default quick option: press the WiBox open door button, with hold to confirm."""
    return {"id": 1, "label": label, "icon": "door", "hold": True, "action": [{"action": "button.press", "target": {"entity_id": entity_id}}]}


# Ready-made quick options that speak a recorded message at the door (wibox_intercom_call.play_message). None is set up
# by itself: the person picks one in the quick options, sees it filled in, and saves it.
PRESETS: dict[str, dict[str, tuple[str, str]]] = {
    # key: {language: (label, message)}
    "coming": {
        "en": ("Coming down", "I'm coming down."),
        "es": ("Ahora bajo", "Ahora bajo."),
        "ca": ("Ara baixo", "Ara baixo."),
    },
    "mailbox": {
        "en": ("Leave it in the mailbox", "We are not at home. Please leave it in the mailbox."),
        "es": ("D\u00e9jelo en el buz\u00f3n", "No estamos en casa. D\u00e9jelo en el buz\u00f3n, por favor."),
        "ca": ("Deixi-ho a la b\u00fastia", "No som a casa. Deixi-ho a la b\u00fastia, si us plau."),
    },
    "stairs": {
        "en": ("Open: leave it on the stairs", "We are not at home. I'll open the door, please leave it on the stairs."),
        "es": ("Abrir: d\u00e9jelo en la escalera", "No estamos en casa. Le abro, d\u00e9jelo en la escalera, por favor."),
        "ca": ("Obrir: deixi-ho a l'escala", "No som a casa. Li obro, deixi-ho a l'escala, si us plau."),
    },
}
PRESETS_OPENING = ("stairs",)  # these open the door after the message, so they need hold to confirm


def preset_option(key: str, language: str, intercom: str, open_door: str | None) -> dict[str, Any] | None:
    """A ready-made option (without its id): the message, then the door for the ones that open it. None without a door."""
    if key in PRESETS_OPENING and not open_door:
        return None
    label, message = PRESETS[key].get(language.split("-")[0], PRESETS[key]["en"])
    action: list[dict[str, Any]] = [{"action": f"{DOMAIN}.play_message", "data": {"intercom": intercom, "message": message}}]
    if key in PRESETS_OPENING:
        action.append({"action": "button.press", "target": {"entity_id": open_door}})
    return {"label": label, "icon": "door" if key in PRESETS_OPENING else "bell", "hold": key in PRESETS_OPENING, "action": action}


def options_of(entry: ConfigEntry) -> list[dict[str, Any]]:
    return list(entry.options.get(CONF_QUICK, []))


def public_view(entry: ConfigEntry) -> list[dict[str, Any]]:
    """What the phone is told about the options: how to draw them, never what they do."""
    return [{"id": o["id"], "label": o["label"], "icon": o["icon"], "hold": bool(o.get("hold"))} for o in options_of(entry)]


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
    script = Script(hass, cv.SCRIPT_SCHEMA(option["action"]), f"WiBox {option['label']}", DOMAIN)
    await script.async_run(context=Context())
    return True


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
