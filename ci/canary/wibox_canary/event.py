"""CI only: an event entity standing in for the intercom's call event, so the canary can add the integration through
its real config flow (`event: - platform: wibox_canary` in configuration.yaml)."""

from __future__ import annotations

from homeassistant.components.event import EventEntity


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None) -> None:
    async_add_entities([CanaryCallEvent()])


class CanaryCallEvent(EventEntity):
    _attr_name = "Canary call event"
    _attr_unique_id = "wibox_canary_call_event"
    _attr_event_types = ["ringing", "answered"]
