"""WiBox Intercom Call: answer a Fermax WiBox intercom from an Android phone, with a real call screen."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
import voluptuous as vol

from .answered import current_ring, forget, mark_answered, mark_missed
from .app_channel import async_setup_app_channel
from .const import (
    ANSWER_TYPES,
    CONF_DOOR_SENSOR,
    CONF_EVENT,
    DOMAIN,
    END_TYPES,
    EVENT_ANSWERED,
    EVENT_MAX_AGE,
    EVENT_MISSED,
    RING_TYPES,
)
from .keys import PhoneKeys
from .ring import async_ring, async_ring_ended, async_send_doorbells
from .signer import Signer
from .snapshot import SnapshotView

_LOGGER = logging.getLogger(__name__)

SERVICE_TEST_RING = "test_ring"
SERVICE_SEND_DOORBELLS = "send_doorbells"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    keys = PhoneKeys(hass)
    await keys.async_load()
    hass.data[DOMAIN] = {"keys": keys}
    hass.data[DOMAIN]["app_webhook"] = await async_setup_app_channel(hass)
    try:
        hass.http.register_view(SnapshotView())
    except RuntimeError as err:  # a router that was frozen before this was set up: only the notification's picture is lost
        _LOGGER.warning("The snapshot address could not be registered, notifications will not show the picture: %s", err)

    async def handle_test_ring(call: ServiceCall) -> None:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        wanted = call.data.get("intercom")
        chosen = [e for e in entries if wanted in (None, e.entry_id, e.title)]
        if not chosen:
            raise ServiceValidationError("No such intercom")
        for entry in chosen:
            await async_ring(hass, entry, "test")

    async def handle_send_doorbells(call: ServiceCall) -> None:
        phone = call.data.get("phone")
        if not await async_send_doorbells(hass, [phone] if phone else None, direct=call.data.get("open_app", False)):
            raise ServiceValidationError("No paired phone to send the intercoms to")

    hass.services.async_register(DOMAIN, SERVICE_SEND_DOORBELLS, handle_send_doorbells, vol.Schema({vol.Optional("phone"): cv.string, vol.Optional("open_app", default=False): cv.boolean}))
    hass.services.async_register(DOMAIN, SERVICE_TEST_RING, handle_test_ring, vol.Schema({vol.Optional("intercom"): cv.string}))
    return True


async def _signer(hass: HomeAssistant) -> Signer:
    if (signer := hass.data[DOMAIN].get("signer")) is None:
        signer = Signer(hass)
        await signer.async_load()
        hass.data[DOMAIN]["signer"] = signer
    return signer


def _fresh(state_value: str) -> bool:
    """An event entity's state is the time of its last event: a restored, old one must never ring."""
    try:
        when = datetime.fromisoformat(state_value)
    except ValueError:
        return False
    return abs((datetime.now(timezone.utc) - when).total_seconds()) <= EVENT_MAX_AGE


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await _signer(hass)

    @callback
    def call_event(event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if new is None or old is None or old.state == STATE_UNAVAILABLE or not _fresh(new.state):
            return
        kind = str(new.attributes.get("event_type", ""))
        call_id = new.attributes.get("call_id")
        _LOGGER.debug("%s: %s (call %s)", entry.title, kind, call_id)
        if kind in RING_TYPES:
            ring = current_ring(hass, entry)
            if ring is not None and call_id and ring["id"] == str(call_id):
                return  # the same call announced again
            hass.async_create_task(async_ring(hass, entry, kind, str(call_id) if call_id else None))
        elif kind in ANSWER_TYPES:
            mark_answered(hass, entry, None, "intercom")
        elif kind in END_TYPES:
            mark_missed(hass, entry, None, kind)

    @callback
    def door_sensor(event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if new is not None and new.state == "on" and (old is None or old.state != "on"):
            mark_answered(hass, entry, None, "door")

    @callback
    def ended(event: Event) -> None:
        if event.data.get("intercom") == entry.entry_id:
            hass.async_create_task(async_ring_ended(hass, entry, missed=event.event_type == EVENT_MISSED))

    entry.async_on_unload(async_track_state_change_event(hass, [entry.data[CONF_EVENT]], call_event))
    if entry.data.get(CONF_DOOR_SENSOR):
        entry.async_on_unload(async_track_state_change_event(hass, [entry.data[CONF_DOOR_SENSOR]], door_sensor))
    entry.async_on_unload(hass.bus.async_listen(EVENT_ANSWERED, ended))
    entry.async_on_unload(hass.bus.async_listen(EVENT_MISSED, ended))
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    forget(hass, entry.entry_id)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The intercom is deleted: take away what it left behind; with the last one, the integration's user goes too."""
    hass.data.get(DOMAIN, {}).get("snapshots", {}).pop(entry.entry_id, None)
    if not [e for e in hass.config_entries.async_entries(DOMAIN) if e.entry_id != entry.entry_id]:
        signer = hass.data.get(DOMAIN, {}).pop("signer", None) or Signer(hass)
        await signer.async_remove()

