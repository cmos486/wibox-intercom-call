"""Setting up an intercom (which WiBox entities to use), choosing the phones that ring, quick options and pairing."""

from __future__ import annotations

import html

from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er, selector
from homeassistant.util import slugify

from .const import (
    CONF_REPEAT,
    CONF_VOICE_SPEED,
    DEFAULT_REPEAT,
    DEFAULT_VOICE_SPEED,
    VOICE_SPEED_RANGE,
    CONF_CAMERA,
    CONF_DOOR_SENSOR,
    CONF_EVENT,
    CONF_FRIGATE_CAMERA,
    CONF_FRIGATE_URL,
    CONF_ICE,
    CONF_NAME,
    CONF_NOTIFY,
    CONF_OPEN_DOOR,
    CONF_QUICK,
    CONF_PHONE_MODES,
    CONF_RING_MODE,
    CONF_LIVE_RING,
    CONF_MAX_CALL,
    DEFAULT_MAX_CALL,
    MAX_CALL_RANGE,
    CONF_RING_TIMEOUT,
    CONF_SNAPSHOT,
    DEFAULT_ICE,
    DEFAULT_RING_MODE,
    DEFAULT_RING_TIMEOUT,
    DOMAIN,
    MAX_QUICK,
    QUICK_ICONS,
    RING_MODES,
)
from .crypto import pairing_code
from .backchannel import async_preview_message, async_signed_preview, voice_settings
from .quick import (
    DEFAULT_OPEN_DELAY,
    OPEN_DELAY_RANGE,
    PRESETS,
    is_message,
    listed,
    message_option,
    normalize_url,
    preset_option,
)

# The "add" rows of the quick options list: (an action, an own message, ready-made messages).
NEW_OPTION = {
    "en": ("+ Action", "+ \U0001f50a Own message", "+ \U0001f50a Ready-made messages (tick several)"),
    "es": ("+ Acci\u00f3n", "+ \U0001f50a Mensaje propio", "+ \U0001f50a Mensajes predefinidos (marca varios)"),
    "ca": ("+ Acci\u00f3", "+ \U0001f50a Missatge propi", "+ \U0001f50a Missatges predefinits (marca'n diversos)"),
}
from .ring import async_open_test, async_ring, async_send_doorbells, text


def phone_services(hass) -> list[str]:
    """The Companion app notify services, one per phone."""
    return sorted(name for name in hass.services.async_services_for_domain("notify") if name.startswith("mobile_app_"))


def phone_selector(hass) -> selector.SelectSelector:
    return selector.SelectSelector(selector.SelectSelectorConfig(options=phone_services(hass), multiple=True, mode=selector.SelectSelectorMode.LIST))


def entity(domain: str) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))


def guess(hass, domain: str, suffix: str, device_id: str | None = None) -> str | None:
    """A suggestion only, never a default the user cannot see: the entity of this kind on the same device as the
    intercom's event entity (wibox-media firmware over MQTT discovery), else the only one whose id ends like the
    firmware's (`_call_event`, `_open_door`, `_door_unlocked`), else nothing."""
    if device_id:
        on_device = sorted(e.entity_id for e in er.async_get(hass).entities.values() if e.device_id == device_id and e.domain == domain)
        if suffix:
            on_device = [e for e in on_device if e.endswith(suffix)] or on_device
        if len(on_device) == 1:
            return on_device[0]
    found = [s.entity_id for s in hass.states.async_all(domain) if suffix and s.entity_id.endswith(suffix)]
    if not found and not suffix:
        found = [s.entity_id for s in hass.states.async_all(domain)]
    return found[0] if len(found) == 1 else None


async def guess_camera(hass, device_id: str | None) -> str | None:
    """The intercom's camera, as a suggestion. On the event's own device if it has one; else (the usual case: a Generic
    Camera, another device, playing the WiBox's RTSP) the only camera whose stream source points at the WiBox's host
    (its MQTT device's configuration_url); else, when no source could be matched, the only camera whose id or name
    contains the device's name. Several candidates at any step: no suggestion."""
    if not device_id:
        return None
    on_device = sorted(e.entity_id for e in er.async_get(hass).entities.values() if e.device_id == device_id and e.domain == "camera")
    if on_device:
        return on_device[0] if len(on_device) == 1 else None
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return None
    cameras = [s.entity_id for s in hass.states.async_all("camera")]
    host = urlsplit(device.configuration_url or "").hostname
    if host:
        from homeassistant.components.camera import async_get_stream_source

        matches = []
        for camera in cameras:
            try:
                source = await async_get_stream_source(hass, camera)
            except Exception:  # noqa: BLE001 - a camera that cannot say is simply not matched
                source = None
            if source and urlsplit(str(source)).hostname == host:
                matches.append(camera)
        if matches:
            return matches[0] if len(matches) == 1 else None
    name = slugify(device.name_by_user or device.name or "")
    if not name:
        return None
    named = [
        c for c in cameras
        if name in c.split(".", 1)[1] or name in slugify(str((hass.states.get(c).attributes.get("friendly_name")) or ""))
    ]
    return named[0] if len(named) == 1 else None


def device_of(hass, entity_id: str | None) -> str | None:
    entry = er.async_get(hass).async_get(entity_id) if entity_id else None
    return entry.device_id if entry else None


class WiboxCallConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_EVENT])
            self._abort_if_unique_id_configured()
            data = {k: user_input[k] for k in (CONF_NAME, CONF_EVENT, CONF_CAMERA, CONF_OPEN_DOOR) if user_input.get(k)}
            if user_input.get(CONF_DOOR_SENSOR):
                data[CONF_DOOR_SENSOR] = user_input[CONF_DOOR_SENSOR]
            options = {
                CONF_NOTIFY: user_input.get(CONF_NOTIFY, []),
                CONF_RING_MODE: DEFAULT_RING_MODE,
                CONF_RING_TIMEOUT: DEFAULT_RING_TIMEOUT,
                CONF_LIVE_RING: False,
                CONF_ICE: DEFAULT_ICE,
                CONF_QUICK: [],  # "Open door" is a fixed button of the app, not a quick option
            }
            return self.async_create_entry(title=data[CONF_NAME], data=data, options=options)

        hass = self.hass
        event = guess(hass, "event", "_call_event")
        device = device_of(hass, event)
        suggested = {
            CONF_NAME: text(hass, "default_name"),
            CONF_EVENT: event,
            CONF_CAMERA: await guess_camera(hass, device),
            CONF_OPEN_DOOR: guess(hass, "button", "_open_door", device),
            CONF_DOOR_SENSOR: guess(hass, "binary_sensor", "_door_unlocked", device),
        }
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): str,
                vol.Required(CONF_EVENT): entity("event"),
                vol.Required(CONF_CAMERA): entity("camera"),
                vol.Optional(CONF_OPEN_DOOR): entity("button"),
                vol.Optional(CONF_DOOR_SENSOR): entity("binary_sensor"),
                vol.Optional(CONF_NOTIFY): phone_selector(hass),
            }
        )
        return self.async_show_form(step_id="user", data_schema=self.add_suggested_values_to_schema(schema, {k: v for k, v in suggested.items() if v}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return WiboxCallOptionsFlow()


class WiboxCallOptionsFlow(OptionsFlow):
    def __init__(self) -> None:
        self._pairing: str | None = None
        self._phone: str | None = None
        self._slot: int | None = None  # the quick option being edited; None for a new one
        self._preset: dict[str, Any] | None = None  # a ready-made option to fill a new one with
        self._queue: list[dict[str, Any]] = []  # ready-made messages ticked together, still to be shown
        self._added: list[dict[str, Any]] = []  # ...and those already confirmed
        self._draft: dict[str, Any] | None = None  # what was typed in a message form, kept while previewing
        self._preview_link = ""
        self._preview_seconds = 0.0
        self._options: dict[str, Any] | None = None  # options changed during pairing, saved when the flow ends

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["settings", "quick", "pair", "test_ring", "open_test"])

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = self.config_entry.options
        if user_input is not None:
            # Keep what this form does not hold (the quick options); a field left empty in it is taken away.
            optional = (CONF_FRIGATE_URL, CONF_FRIGATE_CAMERA, CONF_SNAPSHOT)
            data = {k: v for k, v in options.items() if k not in optional}
            data.update(user_input)
            data[CONF_RING_TIMEOUT] = int(user_input[CONF_RING_TIMEOUT])
            data[CONF_MAX_CALL] = int(user_input.get(CONF_MAX_CALL, DEFAULT_MAX_CALL))
            data[CONF_VOICE_SPEED] = round(float(user_input.get(CONF_VOICE_SPEED, DEFAULT_VOICE_SPEED)), 2)
            data[CONF_REPEAT] = int(user_input.get(CONF_REPEAT, DEFAULT_REPEAT))
            if data.get(CONF_FRIGATE_URL):
                data[CONF_FRIGATE_URL] = normalize_url(data[CONF_FRIGATE_URL])
            return self.async_create_entry(data={k: v for k, v in data.items() if v not in ("", None)})

        schema = vol.Schema(
            {
                vol.Optional(CONF_NOTIFY, default=[p for p in options.get(CONF_NOTIFY, []) if p in phone_services(self.hass)]): phone_selector(self.hass),
                vol.Required(CONF_RING_MODE, default=options.get(CONF_RING_MODE, DEFAULT_RING_MODE)): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=list(RING_MODES), translation_key="ring_mode", mode=selector.SelectSelectorMode.LIST)
                ),
                vol.Required(CONF_RING_TIMEOUT, default=options.get(CONF_RING_TIMEOUT, DEFAULT_RING_TIMEOUT)): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=15, max=300, step=5, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(CONF_MAX_CALL, default=options.get(CONF_MAX_CALL, DEFAULT_MAX_CALL)): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=MAX_CALL_RANGE[0], max=MAX_CALL_RANGE[1], step=10, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(CONF_LIVE_RING, default=options.get(CONF_LIVE_RING, False)): bool,
                vol.Required(CONF_VOICE_SPEED, default=float(options.get(CONF_VOICE_SPEED, DEFAULT_VOICE_SPEED))): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=VOICE_SPEED_RANGE[0], max=VOICE_SPEED_RANGE[1], step=0.05, unit_of_measurement="x", mode=selector.NumberSelectorMode.SLIDER)
                ),
                vol.Required(CONF_REPEAT, default=str(options.get(CONF_REPEAT, DEFAULT_REPEAT))): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=["1", "2"], translation_key="message_repeat", mode=selector.SelectSelectorMode.LIST)
                ),
                vol.Required(CONF_ICE, default=options.get(CONF_ICE, DEFAULT_ICE)): str,
                vol.Optional(CONF_SNAPSHOT, description={"suggested_value": options.get(CONF_SNAPSHOT)}): entity("image"),
                vol.Optional(CONF_FRIGATE_URL, description={"suggested_value": options.get(CONF_FRIGATE_URL, "")}): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.URL)),
                vol.Optional(CONF_FRIGATE_CAMERA, description={"suggested_value": options.get(CONF_FRIGATE_CAMERA, "")}): str,
            }
        )
        return self.async_show_form(step_id="settings", data_schema=schema)

    # --- Quick options: up to three shortcuts for the ringing and call screens ---

    def _quick(self) -> list[dict[str, Any]]:
        return [dict(o) for o in self.config_entry.options.get(CONF_QUICK, [])]

    def _save_quick(self, options: list[dict[str, Any]]) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, CONF_QUICK: sorted(options, key=lambda o: o["id"])})

    async def async_step_quick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick a quick option to change, or add: an action, a message, or several ready-made messages at once."""
        options = self._quick()
        language = (self.hass.config.language or "en").split("-")[0]
        if user_input is not None:
            slot = user_input["slot"]
            self._preset = None
            self._slot = None
            self._queue, self._added = [], []
            if slot == "presets":
                return await self.async_step_quick_presets()
            if slot == "new_message":
                return await self.async_step_quick_message()
            if slot == "new":
                return await self.async_step_quick_edit()
            self._slot = int(slot)
            current = next((o for o in options if o["id"] == self._slot), {})
            return await (self.async_step_quick_message() if is_message(current) else self.async_step_quick_edit())
        # Each option as label and, for a message, the full text it says.
        choices = [selector.SelectOptionDict(value=str(o["id"]), label=listed(o)) for o in options]
        if len(options) < MAX_QUICK:
            new_action, new_message, presets = NEW_OPTION.get(language, NEW_OPTION["en"])
            choices.append(selector.SelectOptionDict(value="presets", label=presets))
            choices.append(selector.SelectOptionDict(value="new_message", label=new_message))
            choices.append(selector.SelectOptionDict(value="new", label=new_action))
        schema = vol.Schema({vol.Required("slot", default=choices[0]["value"]): selector.SelectSelector(selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.LIST))})
        return self.async_show_form(step_id="quick", data_schema=schema, description_placeholders={"max": str(MAX_QUICK)})

    def _presets(self) -> dict[str, dict[str, Any]]:
        language = (self.hass.config.language or "en").split("-")[0]
        return {key: option for key in PRESETS if (option := preset_option(key, language, self.config_entry.data.get(CONF_OPEN_DOOR)))}

    async def async_step_quick_presets(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tick the ready-made messages to add (as many as there are free places); each is then shown to edit."""
        options = self._quick()
        free = MAX_QUICK - len(options)
        presets = self._presets()
        errors: dict[str, str] = {}
        if user_input is not None:
            picked = [k for k in presets if k in user_input.get("presets", [])]
            if not picked:
                errors["presets"] = "none_picked"
            elif len(picked) > free:
                errors["presets"] = "too_many"
            else:
                self._queue = [dict(presets[k]) for k in picked]
                self._added = []
                return await self.async_step_quick_message()
        choices = [selector.SelectOptionDict(value=k, label=listed(o)) for k, o in presets.items()]
        schema = vol.Schema({vol.Required("presets", default=[]): selector.SelectSelector(selector.SelectSelectorConfig(options=choices, multiple=True, mode=selector.SelectSelectorMode.LIST))})
        return self.async_show_form(step_id="quick_presets", data_schema=schema, errors=errors, description_placeholders={"free": str(free)})

    def _new_id(self, options: list[dict[str, Any]]) -> int:
        return self._slot or next(i for i in range(1, MAX_QUICK + 1) if i not in {o["id"] for o in options})

    async def async_step_quick_edit(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The look of a quick option and the Home Assistant action it runs."""
        options = self._quick()
        current = next((o for o in options if o["id"] == self._slot), {})
        if user_input is not None:
            if user_input.get("remove") and self._slot is not None:
                return self._save_quick([o for o in options if o["id"] != self._slot])
            option_id = self._new_id(options)
            option = {"id": option_id, "label": user_input["label"].strip(), "icon": user_input["icon"], "hold": user_input["hold"], "action": user_input["action"]}
            return self._save_quick([o for o in options if o["id"] != option_id] + [option])
        fields: dict[Any, Any] = {
            vol.Required("label", default=current.get("label", "")): str,
            vol.Required("icon", default=current.get("icon", QUICK_ICONS[0])): selector.SelectSelector(
                selector.SelectSelectorConfig(options=list(QUICK_ICONS), translation_key="quick_icon", mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Required("hold", default=current.get("hold", True)): bool,
            vol.Required("action", default=current.get("action", [])): selector.ActionSelector(),
        }
        if self._slot is not None:
            fields[vol.Optional("remove", default=False)] = bool
        return self.async_show_form(step_id="quick_edit", data_schema=vol.Schema(fields))

    async def async_step_quick_message(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A message at the door and, optionally, the door opened when it has ended (after the wait).

        With "Listen on" (a media player) the form plays the message there, exactly as the door would get it, and comes
        back with what was typed, to confirm or change it. Ready-made messages ticked together come here one by one.
        """
        options = self._quick()
        current = next((o for o in options if o["id"] == self._slot), None) or (self._queue[0] if self._queue else None) or self._preset or {}
        can_open = bool(self.config_entry.data.get(CONF_OPEN_DOOR))
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("remove") and self._slot is not None:
                return self._save_quick([o for o in options if o["id"] != self._slot])
            open_door = bool(user_input.get("open_door")) and can_open
            option = message_option(user_input["label"].strip(), user_input["message"].strip(), open_door, float(user_input.get("open_delay", DEFAULT_OPEN_DELAY)), user_input["icon"])
            if not open_door:
                option["hold"] = bool(user_input.get("hold", False))
            listen = user_input.get("listen")
            if user_input.get("preview") or listen:
                # A preview: nothing saved, the form comes back with what was typed.
                self._draft = dict(option)
                if listen:
                    try:
                        await async_preview_message(self.hass, listen, option["message"], voice=voice_settings(self.config_entry))
                    except Exception:  # noqa: BLE001 - say so in the form
                        errors["listen"] = "preview_failed"
                if user_input.get("preview") and not errors:
                    try:
                        self._preview_link, seconds = await async_signed_preview(self.hass, option["message"], voice=voice_settings(self.config_entry))
                    except Exception:  # noqa: BLE001
                        errors["preview"] = "preview_failed"
                    else:
                        self._preview_seconds = seconds
                        return await self.async_step_quick_preview()
                current = self._draft
            elif self._queue:
                self._queue.pop(0)
                self._added.append(option)
                if self._queue:
                    return self.async_show_form(step_id="quick_message", data_schema=self._message_schema(self._queue[0], can_open, False), errors={},
                                                description_placeholders=self._placeholders(self._queue[0]))
                saved = list(options)
                for added in self._added:
                    saved.append({"id": self._new_id(saved), **added})
                return self._save_quick(saved)
            else:
                option_id = self._new_id(options)
                return self._save_quick([o for o in options if o["id"] != option_id] + [{"id": option_id, **option}])
        return self.async_show_form(step_id="quick_message", data_schema=self._message_schema(current, can_open, self._slot is not None), errors=errors,
                                    description_placeholders=self._placeholders(current))

    async def async_step_quick_preview(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The preview, to play in this browser (a signed link for a few minutes); submitting goes back to the form."""
        if user_input is not None:
            can_open = bool(self.config_entry.data.get(CONF_OPEN_DOOR))
            current = self._draft or {}
            return self.async_show_form(step_id="quick_message", data_schema=self._message_schema(current, can_open, self._slot is not None),
                                        description_placeholders=self._placeholders(current))
        return self.async_show_form(step_id="quick_preview", data_schema=vol.Schema({}), description_placeholders={
            # An HTML link opening a new tab: a markdown link to this same host is caught by the frontend's router,
            # which drops the path and keeps only the query (seen with the real frontend, ci/canary/preview_canary.py).
            "link": f'<a href="{html.escape(self._preview_link)}" target="_blank" rel="noopener">\u25b6 {html.escape(text(self.hass, "play_preview"))}</a>', "seconds": f"{self._preview_seconds:.1f}", "message": (self._draft or {}).get("message", ""),
        })

    def _placeholders(self, option: dict[str, Any]) -> dict[str, str]:
        return {"label": option.get("label", "") or "-", "message": option.get("message", "") or "-"}

    def _message_schema(self, current: dict[str, Any], can_open: bool, editing: bool) -> vol.Schema:
        fields: dict[Any, Any] = {
            vol.Required("label", default=current.get("label", "")): str,
            vol.Required("message", default=current.get("message", "")): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Required("icon", default=current.get("icon", "bell")): selector.SelectSelector(
                selector.SelectSelectorConfig(options=list(QUICK_ICONS), translation_key="quick_icon", mode=selector.SelectSelectorMode.DROPDOWN)
            ),
        }
        if can_open:
            fields[vol.Required("open_door", default=bool(current.get("open_door", False)))] = bool
            fields[vol.Required("open_delay", default=float(current.get("open_delay", DEFAULT_OPEN_DELAY)))] = selector.NumberSelector(
                selector.NumberSelectorConfig(min=OPEN_DELAY_RANGE[0], max=OPEN_DELAY_RANGE[1], step=0.5, unit_of_measurement="s", mode=selector.NumberSelectorMode.SLIDER)
            )
        fields[vol.Required("hold", default=bool(current.get("hold", False)))] = bool
        fields[vol.Optional("preview", default=False)] = bool
        # Empty each time: kept filled, every submit would preview again instead of saving.
        fields[vol.Optional("listen")] = selector.EntitySelector(selector.EntitySelectorConfig(domain="media_player"))
        if editing:
            fields[vol.Optional("remove", default=False)] = bool
        return vol.Schema(fields)

    async def async_step_test_ring(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Send a test ring to the chosen phones, the way a real one arrives with the current ring mode."""
        self.hass.async_create_task(async_ring(self.hass, self.config_entry, "test"))
        return self.async_create_entry(data=self.config_entry.options)  # nothing in the options changed

    async def async_step_open_test(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask a paired phone's Home Assistant app to open WiBox Call's test screen, as a ring would open the app."""
        paired = sorted(self.hass.data[DOMAIN]["keys"].paired())
        if not paired:
            return self.async_abort(reason="no_paired")
        if user_input is not None:
            await async_open_test(self.hass, user_input["phone"])
            return self.async_abort(reason="open_test_sent", description_placeholders={"phone": user_input["phone"]})
        schema = vol.Schema({vol.Required("phone", default=paired[0]): selector.SelectSelector(selector.SelectSelectorConfig(options=paired, mode=selector.SelectSelectorMode.LIST))})
        return self.async_show_form(step_id="open_test", data_schema=schema)

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pair a phone: make a new key for it and show it as a QR code for the app to scan."""
        phones = phone_services(self.hass)
        if not phones:
            return self.async_abort(reason="no_phones")
        if user_input is not None:
            keys = self.hass.data[DOMAIN]["keys"]
            self._phone = user_input["phone"]
            phone_id, key = await keys.async_pair(self._phone)
            self._pairing = pairing_code(phone_id, key)
            return await self.async_step_pair_show()
        schema = vol.Schema({vol.Required("phone", default=phones[0]): selector.SelectSelector(selector.SelectSelectorConfig(options=phones, mode=selector.SelectSelectorMode.LIST))})
        paired = sorted(self.hass.data[DOMAIN]["keys"].paired())
        return self.async_show_form(step_id="pair", data_schema=schema, description_placeholders={"paired": ", ".join(paired) or "-"})

    async def async_step_pair_show(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._pairing is not None
        if user_input is not None:
            self._pairing = None
            return await self.async_step_pair_mode()
        schema = vol.Schema(
            {vol.Optional("qr_code"): selector.QrCodeSelector(selector.QrCodeSelectorConfig(data=self._pairing, scale=6, error_correction_level=selector.QrErrorCorrectionLevel.QUARTILE))}
        )
        return self.async_show_form(step_id="pair_show", data_schema=schema, description_placeholders={"code": self._pairing})

    async def async_step_pair_mode(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """How a ring reaches this phone. The phone is also added to the phones that ring."""
        options = dict(self.config_entry.options)
        assert self._phone is not None
        if user_input is not None:
            options[CONF_PHONE_MODES] = {**options.get(CONF_PHONE_MODES, {}), self._phone: user_input[CONF_RING_MODE]}
            if self._phone not in options.get(CONF_NOTIFY, []):
                options[CONF_NOTIFY] = [*options.get(CONF_NOTIFY, []), self._phone]
            self._options = options
            return await self.async_step_pair_done()
        current = options.get(CONF_PHONE_MODES, {}).get(self._phone, DEFAULT_RING_MODE)
        schema = vol.Schema(
            {
                vol.Required(CONF_RING_MODE, default=current): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=list(RING_MODES), translation_key="ring_mode", mode=selector.SelectSelectorMode.LIST)
                )
            }
        )
        return self.async_show_form(step_id="pair_mode", data_schema=schema, description_placeholders={"phone": self._phone})

    def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self._options if self._options is not None else self.config_entry.options)

    async def async_step_pair_done(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """After the scan: the phone knows no intercom yet; offer to send them."""
        return self.async_show_menu(step_id="pair_done", menu_options=["open_app", "send_doorbells", "skip"])

    async def async_step_open_app(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._phone:
            await async_send_doorbells(self.hass, [self._phone], direct=True)
        return self._finish()

    async def async_step_send_doorbells(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._phone:
            await async_send_doorbells(self.hass, [self._phone])
        return self._finish()

    async def async_step_skip(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self._finish()
