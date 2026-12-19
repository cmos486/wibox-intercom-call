"""The snapshot of the last ring, served to the phone's notification only to someone who is logged in to Home Assistant.

It is kept in memory (one picture per intercom, replaced by the next ring). The WiBox can give an empty picture in the
first second after a ring, so it is asked again a few times.
"""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web
from homeassistant.components import camera
from homeassistant.components.image.const import DATA_COMPONENT as IMAGE_COMPONENT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

SNAPSHOT_PATH = "/api/wibox_intercom_call/snapshot"
ATTEMPTS = 3
RETRY_SECONDS = 1.0
MIN_JPEG_BYTES = 1000  # anything smaller is not a real picture from the camera


async def _one(hass: HomeAssistant, entity_id: str) -> bytes | None:
    if entity_id.startswith("image."):
        return await _image(hass, entity_id)
    return (await camera.async_get_image(hass, entity_id, timeout=5)).content


async def _image(hass: HomeAssistant, entity_id: str) -> bytes | None:
    component = hass.data.get(IMAGE_COMPONENT)
    entity = component.get_entity(entity_id) if component else None
    return await entity.async_image() if entity is not None else None


async def async_take(hass: HomeAssistant, sources: list[str], attempts: int = ATTEMPTS, wait: float = RETRY_SECONDS) -> bytes | None:
    """One JPEG from the first source that gives a real one, or None; a missing picture must not stop a ring."""
    for attempt in range(attempts):
        for entity_id in sources:
            try:
                data = await _one(hass, entity_id)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("No snapshot from %s (try %s): %s", entity_id, attempt + 1, err)
                continue
            if data and len(data) >= MIN_JPEG_BYTES:
                return data
        if attempt + 1 < attempts:
            await asyncio.sleep(wait)
    _LOGGER.warning("No snapshot from %s", ", ".join(sources))
    return None


def store_snapshot(hass: HomeAssistant, entry_id: str, jpeg: bytes) -> str:
    """Keeps the picture and returns the (relative) address the notification shows it from."""
    hass.data[DOMAIN].setdefault("snapshots", {})[entry_id] = jpeg
    return f"{SNAPSHOT_PATH}/{entry_id}"


class SnapshotView(HomeAssistantView):
    """GET /api/wibox_intercom_call/snapshot/<entry id>: the latest snapshot. The Companion app sends its login when it fetches it."""

    url = SNAPSHOT_PATH + "/{entry_id}"
    name = "api:wibox_intercom_call:snapshot"
    requires_auth = True

    async def get(self, request: web.Request, entry_id: str) -> web.Response:
        jpeg = request.app[KEY_HASS].data.get(DOMAIN, {}).get("snapshots", {}).get(entry_id)
        if jpeg is None:
            return web.Response(status=404)
        return web.Response(body=jpeg, content_type="image/jpeg", headers={"Cache-Control": "no-store"})
