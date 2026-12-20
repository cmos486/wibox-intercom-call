"""One ring has one outcome: answered (by a phone, the handset, the door) or missed.

Home Assistant remembers the latest ring of each intercom with an id (the WiBox call_id when it gives one) that travels
in the package to the phones. A phone tells it "answered" (sealed, like all of the app's messages) and the ringing phones
ask it every moment "still ringing?". The first answer wins and silences the others; the WiBox saying the call ended, or
no answer within the ring timeout, makes it missed.
"""

from __future__ import annotations

import secrets
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .history import history
from .const import CONF_RING_TIMEOUT, DEFAULT_RING_TIMEOUT, DOMAIN, EVENT_ANSWERED, EVENT_MISSED, RING_ACTIVE

RINGING = "ringing"
ANSWERED = "answered"
MISSED = "missed"


def _rings(hass: HomeAssistant) -> dict[str, dict]:
    return hass.data[DOMAIN].setdefault("rings", {})


def _timers(hass: HomeAssistant) -> dict[str, CALLBACK_TYPE]:
    return hass.data[DOMAIN].setdefault("ring_timers", {})


def _cancel_timer(hass: HomeAssistant, entry_id: str) -> None:
    if (cancel := _timers(hass).pop(entry_id, None)) is not None:
        cancel()


@callback
def start_ring(hass: HomeAssistant, entry: ConfigEntry, call_id: str | None = None) -> str:
    """A new ring of this intercom: its id, for the packages. Missed after the ring timeout unless answered first."""
    ring_id = str(call_id) if call_id else secrets.token_hex(6)
    _rings(hass)[entry.entry_id] = {"id": ring_id, "t": time.time(), "state": RINGING, "by": None, "desc": None}
    history(hass).ring(entry.entry_id, ring_id)
    _cancel_timer(hass, entry.entry_id)

    @callback
    def timeout(_now) -> None:
        _timers(hass).pop(entry.entry_id, None)
        mark_missed(hass, entry, ring_id, "timeout")

    _timers(hass)[entry.entry_id] = async_call_later(hass, entry.options.get(CONF_RING_TIMEOUT, DEFAULT_RING_TIMEOUT), timeout)
    return ring_id


def current_ring(hass: HomeAssistant, entry: ConfigEntry) -> dict | None:
    ring = _rings(hass).get(entry.entry_id)
    return ring if ring is not None and time.time() - ring["t"] <= RING_ACTIVE else None


@callback
def mark_answered(hass: HomeAssistant, entry: ConfigEntry, ring_id: str | None, by: str, how: str | None = None) -> bool:
    """The latest ring is answered (when `ring_id` is given it must be that ring). False if there is no such ring.

    `by` is a phone's notify service, "intercom" or "door" (as in the answered event); `how`, the WiBox event type when
    the intercom said it, tells the history what it was (handset, door, a remote phone).
    """
    ring = current_ring(hass, entry)
    if ring is None or (ring_id and ring_id != ring["id"]):
        return False
    if ring["state"] == RINGING:
        ring["state"], ring["by"] = ANSWERED, by
        _cancel_timer(hass, entry.entry_id)
        history(hass).answered(entry.entry_id, ring["id"], how or by)
        hass.bus.async_fire(EVENT_ANSWERED, {"intercom": entry.entry_id, "name": entry.title, "ring": ring["id"], "by": by})
    return True


@callback
def mark_missed(hass: HomeAssistant, entry: ConfigEntry, ring_id: str | None, reason: str) -> bool:
    """The latest ring ended without an answer. Nothing happens when it was answered already."""
    ring = current_ring(hass, entry)
    if ring is None or (ring_id and ring_id != ring["id"]) or ring["state"] != RINGING:
        return False
    ring["state"] = MISSED
    _cancel_timer(hass, entry.entry_id)
    history(hass).missed(entry.entry_id, ring["id"])
    hass.bus.async_fire(EVENT_MISSED, {"intercom": entry.entry_id, "name": entry.title, "ring": ring["id"], "reason": reason})
    return True


def ring_state(hass: HomeAssistant, entry: ConfigEntry, ring_id: str) -> str:
    """ringing, answered or missed; "unknown" for a ring that is not the latest (or is too old)."""
    ring = current_ring(hass, entry)
    return ring["state"] if ring is not None and ring["id"] == ring_id else "unknown"


def forget(hass: HomeAssistant, entry_id: str) -> None:
    _cancel_timer(hass, entry_id)
    _rings(hass).pop(entry_id, None)


def find_ring(hass: HomeAssistant, entries: list[ConfigEntry], call_id: str | None) -> tuple[ConfigEntry, dict] | None:
    """The ring a description is for: the one with this call id, or else the latest ring still active."""
    found = [(e, r) for e in entries if (r := current_ring(hass, e)) is not None and (not call_id or r["id"] == call_id)]
    return max(found, key=lambda pair: pair[1]["t"]) if found else None


@callback
def describe(hass: HomeAssistant, entry: ConfigEntry, ring: dict, text: str) -> None:
    """The description of a ring (from wibox_intercom_call.set_description): the phones get it when they next ask."""
    ring["desc"] = text
    history(hass).describe(entry.entry_id, ring["id"], text)


def ring_description(hass: HomeAssistant, entry: ConfigEntry, ring_id: str) -> str | None:
    ring = current_ring(hass, entry)
    return ring.get("desc") if ring is not None and ring["id"] == ring_id else None
