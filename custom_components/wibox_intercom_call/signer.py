"""Signed signalling URLs for the app: wss://<ha>/api/webrtc/ws?entity=<camera>&authSig=...

Home Assistant only signs a path on behalf of a refresh token. The integration keeps its own system-generated user
(group "system-read-only": it can read states, and do nothing else) with one system refresh token, and signs with it.
A signature is bound to the exact path and query, and is only checked when the socket opens, so it is given a short life
(SIGN_SECONDS); the app asks for a new one over the encrypted app channel when it has to reconnect.

The AlexxIT/WebRTC view (v3.7+) accepts it: the request is authenticated by Home Assistant with that user, which is
active and may read the camera entity (check_request_permissions).
"""

from __future__ import annotations

from datetime import timedelta
import logging
from urllib.parse import urlencode

from homeassistant.auth.const import GROUP_ID_READ_ONLY
from homeassistant.auth.models import TOKEN_TYPE_SYSTEM
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, SIGN_SECONDS, SIGNAL_PATH, SYSTEM_USER_NAME

_LOGGER = logging.getLogger(__name__)


class Signer:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.signer")
        self._token_id: str | None = None

    async def async_load(self) -> None:
        """Find (or make) the user and its refresh token."""
        data = await self._store.async_load() or {}
        user = await self.hass.auth.async_get_user(data["user_id"]) if data.get("user_id") else None
        if user is None:
            user = await self.hass.auth.async_create_system_user(SYSTEM_USER_NAME, group_ids=[GROUP_ID_READ_ONLY], local_only=False)
        token = next((t for t in user.refresh_tokens.values() if t.token_type == TOKEN_TYPE_SYSTEM), None)
        if token is None:
            token = await self.hass.auth.async_create_refresh_token(user)
        self._token_id = token.id
        if data != {"user_id": user.id}:
            await self._store.async_save({"user_id": user.id})

    def sign(self, camera: str, seconds: int = SIGN_SECONDS) -> str:
        """The signed path (with its query) the app opens, relative to the Home Assistant URL."""
        path = f"{SIGNAL_PATH}?{urlencode({'entity': camera})}"
        return async_sign_path(self.hass, path, timedelta(seconds=seconds), refresh_token_id=self._token_id)

    async def async_remove(self) -> None:
        """The last intercom is gone: take the user away too."""
        data = await self._store.async_load() or {}
        if data.get("user_id") and (user := await self.hass.auth.async_get_user(data["user_id"])) is not None:
            await self.hass.auth.async_remove_user(user)
        await self._store.async_remove()
        self._token_id = None
