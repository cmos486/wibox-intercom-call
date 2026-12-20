"""Sensor "Last ring": when the intercom last rang, and how the ring ended (see history.py)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import LastRingEntity
from .history import history


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([LastRingSensor(entry)])


class LastRingSensor(LastRingEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry: ConfigEntry) -> None:
        super().__init__(entry, "last_ring")

    @property
    def native_value(self) -> datetime | None:
        record = history(self.hass).get(self._entry.entry_id)
        return datetime.fromisoformat(record["time"]) if record else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        record = history(self.hass).get(self._entry.entry_id)
        if not record:
            return None
        return {k: record.get(k) for k in ("result", "phone", "duration", "description", "call_id")}
