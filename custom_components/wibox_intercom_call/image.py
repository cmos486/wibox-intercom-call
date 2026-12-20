"""Image "Photo of the last ring": the snapshot taken when the intercom last rang, kept across restarts."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import LastRingEntity
from .history import history


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([LastRingImage(hass, entry)])


class LastRingImage(LastRingEntity, ImageEntity):
    _attr_content_type = "image/jpeg"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        LastRingEntity.__init__(self, entry, "last_ring_photo")
        ImageEntity.__init__(self, hass)
        self._set_time(hass)

    def _set_time(self, hass: HomeAssistant | None = None) -> None:
        record = history(hass or self.hass).get(self._entry.entry_id) or {}
        self._attr_image_last_updated = datetime.fromisoformat(record["photo"]) if record.get("photo") else None

    @callback
    def _update(self) -> None:
        self._set_time()
        super()._update()

    async def async_image(self) -> bytes | None:
        record = history(self.hass).get(self._entry.entry_id) or {}
        return await history(self.hass).async_photo_bytes(self._entry.entry_id) if record.get("photo") else None
