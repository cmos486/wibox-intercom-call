"""CI only, never shipped: exposes the integration's Signer so the canary gets the same signed signalling URL the app
gets over its encrypted channel (wibox_intercom_call.signer.Signer, its system user and refresh token).

Service wibox_canary.sign {"entity": "camera.x"} -> {"path": "/api/webrtc/ws?entity=camera.x&authSig=..."}
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

DOMAIN = "wibox_canary"
CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    from custom_components.wibox_intercom_call import _signer  # noqa: PLC0415 - the integration under test

    async def sign(call: ServiceCall) -> dict:
        signer = await _signer(hass)
        return {"path": signer.sign(call.data["entity"])}

    hass.services.async_register(DOMAIN, "sign", sign, vol.Schema({vol.Required("entity"): cv.entity_id}), supports_response=SupportsResponse.ONLY)
    return True
