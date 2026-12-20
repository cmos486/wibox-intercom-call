"""CI only, never shipped: exposes the integration's Signer so the canary gets the same signed signalling URL the app
gets over its encrypted channel (wibox_intercom_call.signer.Signer, its system user and refresh token).

Service wibox_canary.sign {"entity": "camera.x"} -> {"path": "/api/webrtc/ws?entity=camera.x&authSig=..."}
Service wibox_canary.play {"name", "source", "message" | "media", "tts_engine"} -> {"seconds": s}: the integration's
    play_message for a stream that is not a camera entity (the fake door camera with a backchannel, ci/canary/doorcam).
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

    async def play(call: ServiceCall) -> dict:
        from custom_components.wibox_intercom_call.backchannel import async_play_message  # noqa: PLC0415

        seconds = await async_play_message(hass, call.data["name"], call.data.get("message"), call.data.get("media"), call.data.get("tts_engine"), source=call.data["source"])
        return {"seconds": seconds}

    hass.services.async_register(
        DOMAIN, "play", play,
        vol.Schema({vol.Required("name"): cv.string, vol.Required("source"): cv.string, vol.Optional("message"): cv.string,
                    vol.Optional("media"): cv.string, vol.Optional("tts_engine"): cv.string}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, "sign", sign, vol.Schema({vol.Required("entity"): cv.entity_id}), supports_response=SupportsResponse.ONLY)
    return True
