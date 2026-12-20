"""The last ring of each intercom, for Home Assistant itself: a sensor (when, and how it ended) and an image (its photo).

Kept in a store and a picture file, so both come back after a restart. The ring's outcome comes from answered.py:

    answered_phone    a phone answered (`phone` says which, when Home Assistant knows it)
    answered_handset  the handset in the home was picked up
    door_opened       the door was opened while it rang
    missed            nobody answered
    ringing           still ringing (only for the ring in progress)

`duration` is how long the answered call lasted, in seconds, once the WiBox says it ended; `description` is the text
sent with wibox_intercom_call.set_description, if any.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

RINGING = "ringing"
ANSWERED_PHONE = "answered_phone"
ANSWERED_HANDSET = "answered_handset"
DOOR_OPENED = "door_opened"
MISSED = "missed"
RESULTS = (ANSWERED_PHONE, ANSWERED_HANDSET, DOOR_OPENED, MISSED, RINGING)
MAX_DESCRIPTION = 500  # characters kept of a description (the phone shows a few lines)


def signal(entry_id: str) -> str:
    return f"{DOMAIN}_history_{entry_id}"


def result_of(by: str) -> tuple[str, str | None]:
    """What answered.py's `by` means for the history: the result, and the phone when it was one."""
    if by in ("door", "door_opened"):
        return DOOR_OPENED, None
    if by == "physical_handset_answered":
        return ANSWERED_HANDSET, None
    if by in ("established", "intercom"):  # the WiBox says the call was taken, not by whom: a remote phone
        return ANSWERED_PHONE, None
    return ANSWERED_PHONE, by


class History:
    """The last ring of every intercom: {entry_id: record}. Saved on every change."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.history")
        self.records: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        self.records = (await self._store.async_load() or {}).get("last", {})

    def get(self, entry_id: str) -> dict[str, Any] | None:
        return self.records.get(entry_id)

    @callback
    def _save(self) -> None:
        # At once, not delayed: a ring is rare, and its outcome must survive a restart that comes right after it.
        self.hass.async_create_task(self._store.async_save({"last": self.records}), eager_start=True)

    @callback
    def _changed(self, entry_id: str) -> None:
        self._save()
        async_dispatcher_send(self.hass, signal(entry_id))

    @callback
    def ring(self, entry_id: str, ring_id: str) -> None:
        self.records[entry_id] = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "call_id": ring_id,
            "result": RINGING,
            "phone": None,
            "duration": None,
            "description": None,
            "answered_at": None,
            "photo": None,
        }
        self._changed(entry_id)

    def _current(self, entry_id: str, ring_id: str | None) -> dict[str, Any] | None:
        record = self.records.get(entry_id)
        if record is None or (ring_id and record["call_id"] != ring_id):
            return None
        return record

    @callback
    def answered(self, entry_id: str, ring_id: str, by: str) -> None:
        if (record := self._current(entry_id, ring_id)) is None:
            return
        record["result"], record["phone"] = result_of(by)
        record["answered_at"] = time.time()
        self._changed(entry_id)

    @callback
    def missed(self, entry_id: str, ring_id: str) -> None:
        if (record := self._current(entry_id, ring_id)) is None:
            return
        record["result"] = MISSED
        self._changed(entry_id)

    @callback
    def ended(self, entry_id: str) -> None:
        """The WiBox says the call is over: an answered call now has its length."""
        record = self.records.get(entry_id)
        if record is None or record.get("answered_at") is None or record.get("duration") is not None:
            return
        record["duration"] = max(0, round(time.time() - record["answered_at"]))
        self._changed(entry_id)

    @callback
    def describe(self, entry_id: str, ring_id: str, text: str) -> None:
        if (record := self._current(entry_id, ring_id)) is None:
            return
        record["description"] = text
        self._changed(entry_id)

    async def async_photo(self, entry_id: str, ring_id: str, jpeg: bytes) -> None:
        """The ring's snapshot, written next to the store so the image entity shows it after a restart too."""
        if (record := self._current(entry_id, ring_id)) is None:
            return
        try:
            await self.hass.async_add_executor_job(_write, photo_path(self.hass, entry_id), jpeg)
        except OSError as err:  # the photo is lost, the ring goes on
            _LOGGER.warning("The photo of the ring could not be kept: %s", err)
            return
        record["photo"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._changed(entry_id)

    async def async_photo_bytes(self, entry_id: str) -> bytes | None:
        return await self.hass.async_add_executor_job(_read, photo_path(self.hass, entry_id))

    async def async_forget(self, entry_id: str) -> None:
        self.records.pop(entry_id, None)
        self._save()
        await self.hass.async_add_executor_job(_remove, photo_path(self.hass, entry_id))


def photo_path(hass: HomeAssistant, entry_id: str) -> str:
    return hass.config.path(".storage", f"{DOMAIN}.photo.{entry_id}.jpg")


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _read(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def history(hass: HomeAssistant) -> History:
    return hass.data[DOMAIN]["history"]
