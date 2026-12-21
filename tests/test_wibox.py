"""Config flow, ring, answered/missed and the app channel, on a real Home Assistant core with the WiBox faked."""

import base64
import json
import secrets
import time
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from aiohttp import web
from aiohttp.web_exceptions import HTTPForbidden
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.camera import Image
from homeassistant.components.http import KEY_HASS_USER, HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events, async_fire_time_changed, async_mock_service

from custom_components.wibox_intercom_call.const import DOMAIN, EVENT_ANSWERED, EVENT_BUTTON, EVENT_MISSED, EVENT_RING
from custom_components.wibox_intercom_call.crypto import SealError, open_package, seal

EVENT = "event.my_intercom_call_event"
CAMERA = "camera.my_intercom"
OPEN = "button.my_intercom_open_door"
SENSOR = "binary_sensor.my_intercom_door_unlocked"
JPEG = b"\xff\xd8" + b"x" * 2000
GARAGE = "button.my_garage_open"
# A quick option of the person's own (the "Open door" one is a fixed button of the app since v0.3.2).
GARAGE_OPTION = {"id": 1, "label": "Garage", "icon": "garage", "hold": True, "action": [{"action": "button.press", "target": {"entity_id": GARAGE}}]}
DATA = {"name": "Portero", "event_entity": EVENT, "camera_entity": CAMERA, "open_door_entity": OPEN, "door_sensor_entity": SENSOR}


@pytest.fixture(autouse=True)
def fake_camera():
    """The WiBox camera, giving a picture at once."""
    with patch("custom_components.wibox_intercom_call.snapshot.camera.async_get_image", AsyncMock(return_value=Image("image/jpeg", JPEG))) as mock:
        yield mock


@pytest.fixture(autouse=True)
async def base_url(hass: HomeAssistant):
    await hass.config.async_update(external_url="https://ha.example.org", internal_url="http://192.0.2.5:8123")


def wibox_states(hass: HomeAssistant) -> None:
    hass.states.async_set(EVENT, "unknown", {"event_types": ["ringing", "established", "timeout"]})
    hass.states.async_set(CAMERA, "idle")
    hass.states.async_set(OPEN, "unknown")
    hass.states.async_set(SENSOR, "off")


def fire(hass: HomeAssistant, event_type: str, call_id: str | None = "c1", when=None) -> None:
    """What the MQTT event entity does when the WiBox publishes a call event: its state becomes the time of it."""
    attributes = {"event_type": event_type}
    if call_id:
        attributes["call_id"] = call_id
    hass.states.async_set(EVENT, (when or dt_util.utcnow()).isoformat(timespec="milliseconds"), attributes)


async def _entry(hass: HomeAssistant, phones=("mobile_app_phone",), **options) -> MockConfigEntry:
    wibox_states(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Portero",
        data=DATA,
        unique_id=EVENT,
        options={"notify": list(phones), "ring_mode": "both", "ring_timeout": 60, "ice_servers": "stun:stun.example:3478", "quick_options": [GARAGE_OPTION], **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _paired(hass: HomeAssistant, phones=("mobile_app_phone",), **options):
    calls = {p: async_mock_service(hass, "notify", p) for p in phones}
    entry = await _entry(hass, phones, **options)
    keys = {p: await hass.data[DOMAIN]["keys"].async_pair(p) for p in phones}
    return entry, calls, keys


def _blob(call) -> str:
    if call.data.get("message") == "command_activity":
        return call.data["data"]["intent_extras"].removeprefix("blob:").removesuffix(":String")
    return call.data["data"]["clickAction"].split(";S.blob=")[1].removesuffix(";end")


def _message(key: bytes, phone_id: str, **fields) -> str:
    body = {"t": int(time.time()), "n": secrets.token_hex(8), "type": "button", **fields}
    return seal(phone_id, key, json.dumps(body).encode())


async def _post(hass, client, phone, keys, **fields):
    phone_id, key = keys[phone]
    return await client.post(f"/api/webhook/{hass.data[DOMAIN]['app_webhook']}", data=_message(key, phone_id, **fields))


# --- Setup ---


async def test_setup_picks_the_wibox_entities_and_adds_open_door(hass: HomeAssistant) -> None:
    wibox_states(hass)
    async_mock_service(hass, "notify", "mobile_app_my_phone")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    # The WiBox entities are found by their MQTT discovery names.
    schema = {str(k): k.description for k in result["data_schema"].schema}
    assert schema["event_entity"]["suggested_value"] == EVENT and schema["open_door_entity"]["suggested_value"] == OPEN
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**DATA, "notify": ["mobile_app_my_phone"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"] == DATA
    options = result["options"]
    assert options["notify"] == ["mobile_app_my_phone"] and options["ring_mode"] == "both" and options["live_ring"] is False
    assert options["quick_options"] == []  # "Open door" is the app's fixed button, not a quick option

    # The same intercom twice is refused.
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_suggestions_come_from_the_events_device_whatever_the_names(hass: HomeAssistant) -> None:
    """Renamed entities and a second camera: the suggestions follow the event entity's device, and are only suggestions."""
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "wibox1")})
    reg = er.async_get(hass)
    for domain, uid, object_id in (("event", "e", "porch_call_event"), ("camera", "c", "porch"), ("button", "b", "porch_open_door"),
                                   ("button", "r", "porch_restart"), ("binary_sensor", "s", "porch_door_unlocked")):
        reg.async_get_or_create(domain, "mqtt", uid, suggested_object_id=object_id, device_id=device.id)
    hass.states.async_set("event.porch_call_event", "unknown")
    hass.states.async_set("camera.garden", "idle")  # another camera, not the intercom's
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    schema = {str(k): k.description for k in result["data_schema"].schema}
    assert schema["event_entity"]["suggested_value"] == "event.porch_call_event"
    assert schema["camera_entity"]["suggested_value"] == "camera.porch"
    assert schema["open_door_entity"]["suggested_value"] == "button.porch_open_door"
    assert schema["door_sensor_entity"]["suggested_value"] == "binary_sensor.porch_door_unlocked"


async def _wibox_device_without_camera(hass: HomeAssistant, name: str = "Portal", url: str | None = "http://192.0.2.10"):
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "wibox_x")}, name=name, configuration_url=url)
    er.async_get(hass).async_get_or_create("event", "mqtt", "e", suggested_object_id="wibox_call_event", device_id=device.id)
    hass.states.async_set("event.wibox_call_event", "unknown")


async def _suggested_camera(hass: HomeAssistant, sources: dict[str, str | None]) -> str | None:
    for camera in sources:
        hass.states.async_set(camera, "idle", {"friendly_name": camera.split(".")[1].replace("_", " ").title()})

    async def source(_hass, entity_id):
        if sources[entity_id] == "error":
            raise RuntimeError("no source")
        return sources[entity_id]

    with patch("homeassistant.components.camera.async_get_stream_source", side_effect=source):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    schema = {str(k): k.description for k in result["data_schema"].schema}
    return (schema["camera_entity"] or {}).get("suggested_value")


async def test_a_generic_camera_on_the_wiboxs_host_is_suggested(hass: HomeAssistant) -> None:
    await _wibox_device_without_camera(hass)
    found = await _suggested_camera(hass, {
        "camera.front": "rtsp://user:secret@192.0.2.10:8554/live",
        "camera.garden": "rtsp://192.0.2.99:554/stream",
        "camera.broken": "error",
    })
    assert found == "camera.front"


async def test_two_cameras_on_the_wiboxs_host_suggest_none(hass: HomeAssistant) -> None:
    await _wibox_device_without_camera(hass)
    assert await _suggested_camera(hass, {"camera.a": "rtsp://192.0.2.10:8554/live", "camera.b": "rtsp://192.0.2.10:8554/live"}) is None


async def test_without_a_readable_source_the_camera_named_like_the_device_is_suggested(hass: HomeAssistant) -> None:
    await _wibox_device_without_camera(hass, name="Portal", url=None)
    assert await _suggested_camera(hass, {"camera.portal_rtsp": None, "camera.garden": None}) == "camera.portal_rtsp"


async def test_several_cameras_named_like_the_device_suggest_none(hass: HomeAssistant) -> None:
    await _wibox_device_without_camera(hass, name="Portal")
    assert await _suggested_camera(hass, {"camera.portal": None, "camera.portal_hd": "error", "camera.garden": None}) is None


async def test_no_phone_is_ticked_by_default(hass: HomeAssistant) -> None:
    wibox_states(hass)
    for phone in ("mobile_app_my_phone", "mobile_app_watch", "mobile_app_macbook", "mobile_app_wall_tablet"):
        async_mock_service(hass, "notify", phone)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    notify = next(k for k in result["data_schema"].schema if str(k) == "notify")
    assert not (notify.description or {}).get("suggested_value")
    assert notify.default is vol.UNDEFINED


async def test_nothing_is_suggested_without_a_wibox(hass: HomeAssistant) -> None:
    hass.states.async_set("camera.a", "idle")
    hass.states.async_set("camera.b", "idle")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    schema = {str(k): k.description for k in result["data_schema"].schema}
    assert not (schema["event_entity"] or {}).get("suggested_value") and not (schema["camera_entity"] or {}).get("suggested_value")


async def test_the_integration_keeps_a_read_only_system_user(hass: HomeAssistant, hass_storage) -> None:
    entry = await _entry(hass)
    user_id = hass_storage[f"{DOMAIN}.signer"]["data"]["user_id"]
    user = await hass.auth.async_get_user(user_id)
    assert user.system_generated and user.is_active and not user.is_admin and not user.local_only
    assert [g.id for g in user.groups] == ["system-read-only"]

    # A reload uses the same user; removing the last intercom removes it.
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass_storage[f"{DOMAIN}.signer"]["data"]["user_id"] == user_id
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.auth.async_get_user(user_id) is None


# --- Ring ---


async def test_a_wibox_ring_opens_the_app_and_notifies_with_the_picture(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    events = async_capture_events(hass, EVENT_RING)
    fire(hass, "ringing", "call-42")
    await hass.async_block_till_done()

    sent = calls["mobile_app_phone"]
    # The app first, then the notification without waiting for the snapshot, then the same notification with the picture.
    assert [c.data["message"] for c in sent] == ["command_activity", "Someone is at the door", "Someone is at the door"]
    assert sent[0].data["data"]["intent_class_name"] == "es.cmos486.wiboxcall.CallActivity"
    assert "image" not in sent[1].data["data"]
    note = sent[2].data["data"]
    assert note["alert_once"] is True and note["tag"] == sent[1].data["data"]["tag"]
    assert note["image"].startswith(f"/api/wibox_intercom_call/snapshot/{entry.entry_id}?t=") and note["clickAction"].startswith("intent:#Intent;package=es.cmos486.wiboxcall;")

    package = json.loads(open_package(keys["mobile_app_phone"][1], _blob(sent[0])))
    assert package["ring"] is True and package["ringId"] == "call-42" and package["doorbell"] == entry.entry_id
    assert package["ha"] == "https://ha.example.org"  # the external address: it works at home and away
    assert package["webrtc"]["ws"].startswith(f"/api/webrtc/ws?entity={CAMERA}&authSig=")
    assert package["webrtc"]["ice"] == ["stun:stun.example:3478"]
    assert package["buttons"] == [{"id": 1, "label": "Garage", "icon": "garage", "hold": True, "msg": False, "door": False}]  # nothing about the action
    assert package["liveRing"] is False  # by default the phone shows the snapshot while it rings, no live video
    assert "button.press" not in json.dumps(package)
    assert events[0].data == {"intercom": entry.entry_id, "name": "Portero", "kind": "ringing", "ring": "call-42"}


@pytest.mark.parametrize(("mode", "messages"), [("notify", ["Someone is at the door"] * 2), ("open_app", ["command_activity"]), ("both", ["command_activity", "Someone is at the door", "Someone is at the door"])])
async def test_a_ring_reaches_the_phone_by_the_chosen_mode(hass: HomeAssistant, mode, messages) -> None:
    entry, calls, keys = await _paired(hass, ring_mode=mode)
    fire(hass, "ringing")
    await hass.async_block_till_done()
    assert [c.data["message"] for c in calls["mobile_app_phone"]] == messages


async def test_an_unpaired_phone_still_rings_but_cannot_answer(hass: HomeAssistant) -> None:
    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    await _entry(hass)
    fire(hass, "ringing")
    await hass.async_block_till_done()
    assert len(calls) == 2 and "clickAction" not in calls[0].data["data"] and "Pair this phone" in calls[0].data["message"]


async def test_only_a_fresh_ringing_event_rings(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    sent = calls["mobile_app_phone"]
    fire(hass, "established")  # not a ring
    fire(hass, "ringing", "old", when=dt_util.utcnow() - timedelta(minutes=5))  # restored after a restart
    hass.states.async_set(EVENT, "unavailable")
    fire(hass, "ringing", "back")  # coming back from unavailable is not a new event
    await hass.async_block_till_done()
    assert sent == []

    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    fire(hass, "ringing", "c1", when=dt_util.utcnow() + timedelta(milliseconds=5))  # the same call announced again
    await hass.async_block_till_done()
    assert [c.data["message"] for c in sent] == ["command_activity", "Someone is at the door", "Someone is at the door"]


async def test_the_snapshot_is_asked_again_when_the_wibox_gives_an_empty_one(hass: HomeAssistant, fake_camera) -> None:
    fake_camera.side_effect = [Image("image/jpeg", b""), Image("image/jpeg", JPEG)]
    entry, calls, keys = await _paired(hass)
    with patch("custom_components.wibox_intercom_call.snapshot.RETRY_SECONDS", 0):
        fire(hass, "ringing")
        await hass.async_block_till_done()
    assert fake_camera.await_count == 2 and hass.data[DOMAIN]["snapshots"][entry.entry_id] == JPEG
    assert "image" in calls["mobile_app_phone"][-1].data["data"]


async def test_no_snapshot_still_rings(hass: HomeAssistant, fake_camera) -> None:
    fake_camera.side_effect = Exception("camera down")
    entry, calls, keys = await _paired(hass)
    with patch("custom_components.wibox_intercom_call.snapshot.RETRY_SECONDS", 0):
        fire(hass, "ringing")
        await hass.async_block_till_done()
    assert "image" not in calls["mobile_app_phone"][-1].data["data"]


async def test_the_snapshot_needs_a_login(hass: HomeAssistant, hass_client, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass)
    fire(hass, "ringing")
    await hass.async_block_till_done()
    url = f"/api/wibox_intercom_call/snapshot/{entry.entry_id}"
    assert (await (await hass_client_no_auth()).get(url)).status == 401
    resp = await (await hass_client()).get(url)
    assert resp.status == 200 and await resp.read() == JPEG


# --- Answered and missed ---


async def test_the_intercom_answering_stops_the_ring(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass, phones=("mobile_app_phone", "mobile_app_other"))
    answered = async_capture_events(hass, EVENT_ANSWERED)
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    client = await hass_client_no_auth()
    assert (await (await _post(hass, client, "mobile_app_phone", keys, type="poll", doorbell=entry.entry_id, ring="c1")).json())["state"] == "ringing"

    fire(hass, "physical_handset_answered", "c1")
    await hass.async_block_till_done()
    assert answered[0].data["by"] == "intercom"
    body = await (await _post(hass, client, "mobile_app_other", keys, type="poll", doorbell=entry.entry_id, ring="c1")).json()
    assert body == {"ok": True, "state": "answered", "answered": True}
    # The ring notification is taken away on every phone.
    assert calls["mobile_app_other"][-1].data == {"message": "clear_notification", "data": {"tag": f"{DOMAIN}_{entry.entry_id}"}}


async def test_one_phone_answering_silences_the_others(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass, phones=("mobile_app_phone", "mobile_app_other"))
    answered = async_capture_events(hass, EVENT_ANSWERED)
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    client = await hass_client_no_auth()
    resp = await _post(hass, client, "mobile_app_phone", keys, type="answered", doorbell=entry.entry_id, ring="c1")
    assert await resp.json() == {"ok": True}
    await hass.async_block_till_done()
    assert answered[0].data["by"] == "mobile_app_phone"
    assert (await (await _post(hass, client, "mobile_app_other", keys, type="poll", doorbell=entry.entry_id, ring="c1")).json())["answered"] is True
    # A second answer, or the handset later, changes nothing.
    await _post(hass, client, "mobile_app_other", keys, type="answered", doorbell=entry.entry_id, ring="c1")
    fire(hass, "established", "c1")
    await hass.async_block_till_done()
    assert len(answered) == 1
    # An answer for an old ring does nothing.
    assert await (await _post(hass, client, "mobile_app_phone", keys, type="answered", doorbell=entry.entry_id, ring="nope")).json() == {"ok": False}


async def test_the_door_opening_answers_the_ring(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    answered = async_capture_events(hass, EVENT_ANSWERED)
    fire(hass, "ringing")
    await hass.async_block_till_done()
    hass.states.async_set(SENSOR, "on")
    await hass.async_block_till_done()
    assert answered[0].data["by"] == "door"


async def test_the_wibox_ending_the_call_makes_it_missed(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass, ring_mode="notify")
    missed = async_capture_events(hass, EVENT_MISSED)
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    fire(hass, "timeout", "c1")
    await hass.async_block_till_done()
    assert missed[0].data["reason"] == "timeout"
    last = calls["mobile_app_phone"][-1].data
    assert last["message"] == "Missed call" and last["data"]["tag"] == f"{DOMAIN}_{entry.entry_id}" and "image" in last["data"]
    client = await hass_client_no_auth()
    assert (await (await _post(hass, client, "mobile_app_phone", keys, type="poll", doorbell=entry.entry_id, ring="c1")).json())["state"] == "missed"
    # Answering after that does not change it.
    fire(hass, "established", "c1")
    await hass.async_block_till_done()
    assert not async_capture_events(hass, EVENT_ANSWERED)


async def test_no_answer_within_the_ring_timeout_is_missed(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass, ring_timeout=30)
    missed = async_capture_events(hass, EVENT_MISSED)
    fire(hass, "ringing")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert missed[0].data["reason"] == "timeout"
    # The app was opened on the phone (ring mode both): it shows its own missed call, Home Assistant's notification goes.
    assert calls["mobile_app_phone"][-1].data["message"] == "clear_notification"


async def test_answered_before_the_timeout_is_not_missed(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass, ring_timeout=30)
    missed = async_capture_events(hass, EVENT_MISSED)
    fire(hass, "ringing")
    await hass.async_block_till_done()
    fire(hass, "door_opened")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert missed == []


# --- The app channel ---


async def test_the_app_can_open_the_door(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass)
    presses = async_mock_service(hass, "button", "press")
    events = async_capture_events(hass, EVENT_BUTTON)
    client = await hass_client_no_auth()
    phone_id, key = keys["mobile_app_phone"]
    message = _message(key, phone_id, doorbell=entry.entry_id, button=1)
    resp = await client.post(f"/api/webhook/{hass.data[DOMAIN]['app_webhook']}", data=message)
    await hass.async_block_till_done()
    assert resp.status == 200 and await resp.json() == {"ok": True}
    assert presses[0].data["entity_id"] == [GARAGE] and events[0].data["label"] == "Garage"
    # The same message again is a copy: it does nothing.
    resp = await client.post(f"/api/webhook/{hass.data[DOMAIN]['app_webhook']}", data=message)
    assert resp.status == 400 and len(presses) == 1


async def test_the_app_channel_works_from_outside_the_home(hass: HomeAssistant, hass_client_no_auth) -> None:
    """Remote phones post through the reverse proxy: the webhook must not be local only."""
    entry, calls, keys = await _paired(hass)
    assert hass.data["webhook"][hass.data[DOMAIN]["app_webhook"]].local_only is False


async def test_what_the_app_sends_is_checked(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass)
    presses = async_mock_service(hass, "button", "press")
    phone_id, key = keys["mobile_app_phone"]
    client = await hass_client_no_auth()
    url = f"/api/webhook/{hass.data[DOMAIN]['app_webhook']}"
    now = int(time.time())

    async def post(data):
        return (await client.post(url, data=data)).status

    assert await post(seal(phone_id, bytes(32), json.dumps({"t": now, "n": "a", "type": "button", "doorbell": entry.entry_id, "button": 1}).encode())) == 400
    assert await post("not a package") == 400
    assert await post(seal("ffffffff", key, b"{}")) == 401
    assert await post(seal(phone_id, key, json.dumps({"t": now - 3600, "n": "b", "type": "button", "doorbell": entry.entry_id, "button": 1}).encode())) == 400
    assert await post(_message(key, phone_id, doorbell=entry.entry_id, button=9)) == 404
    assert await post(_message(key, phone_id, doorbell="nope", button=1)) == 404
    assert await post(_message(key, phone_id, doorbell=entry.entry_id, type="reboot")) == 404
    await hass.async_block_till_done()
    assert presses == []


async def test_the_app_gets_the_snapshot_sealed(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass)
    client = await hass_client_no_auth()
    assert (await _post(hass, client, "mobile_app_phone", keys, type="snapshot", doorbell=entry.entry_id)).status == 404  # none yet
    fire(hass, "ringing")
    await hass.async_block_till_done()
    body = await (await _post(hass, client, "mobile_app_phone", keys, type="snapshot", doorbell=entry.entry_id)).json()
    assert base64.b64decode(json.loads(open_package(keys["mobile_app_phone"][1], body["sealed"]))["jpeg"]) == JPEG
    with pytest.raises(SealError):
        open_package(bytes(32), body["sealed"])


class FakeWebRtcView(HomeAssistantView):
    """The check AlexxIT/WebRTC v3.7.1 makes before it proxies the socket (check_request_permissions, entity branch)."""

    url = "/api/webrtc/ws"
    name = "api:webrtc:ws:test"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        user = request.get(KEY_HASS_USER)
        if user is None or not user.is_active:
            raise HTTPForbidden
        if len(request.query) != len(set(request.query)):
            raise HTTPForbidden
        entity = request.query.get("entity", "")
        if not user.is_admin and (not entity.startswith("camera.") or not user.permissions.check_entity(entity, POLICY_READ)):
            raise HTTPForbidden
        return web.Response(text=f"ok {entity}")


async def test_the_signed_url_is_accepted_and_can_be_renewed(hass: HomeAssistant, hass_client_no_auth, freezer) -> None:
    entry, calls, keys = await _paired(hass)
    hass.http.register_view(FakeWebRtcView())
    client = await hass_client_no_auth()
    fire(hass, "ringing")
    await hass.async_block_till_done()
    ws = json.loads(open_package(keys["mobile_app_phone"][1], _blob(calls["mobile_app_phone"][0])))["webrtc"]["ws"]
    resp = await client.get(ws)
    assert resp.status == 200 and await resp.text() == f"ok {CAMERA}"

    # Changed, unsigned or for another camera: refused.
    assert (await client.get(ws.replace(CAMERA, "camera.other"))).status == 403
    assert (await client.get(ws.split("&authSig=")[0])).status == 403

    # The app asks for a new one over the sealed channel.
    body = await (await _post(hass, client, "mobile_app_phone", keys, type="webrtc", doorbell=entry.entry_id)).json()
    fresh = json.loads(open_package(keys["mobile_app_phone"][1], body["sealed"]))["webrtc"]
    assert fresh["ws"].startswith("/api/webrtc/ws?entity=") and (await client.get(fresh["ws"])).status == 200

    # Expired: refused.
    freezer.tick(timedelta(seconds=301))
    assert (await client.get(fresh["ws"])).status == 403


# --- Options and pairing ---


async def _pair_flow(hass: HomeAssistant, entry, phone="mobile_app_phone"):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "pair"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"phone": phone})
    assert result["step_id"] == "pair_show"
    code = result["description_placeholders"]["code"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    return result, code


async def test_pairing_a_phone_from_the_options(hass: HomeAssistant, hass_storage) -> None:
    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await _entry(hass)
    result, code = await _pair_flow(hass, entry)
    prefix, phone_id, _ = code.split(":")
    assert prefix == "wiboxcall1" and result["step_id"] == "pair_mode"
    # How this phone is alerted: "both" is preselected, "open_app" first (recommended).
    mode = next(k for k in result["data_schema"].schema if str(k) == "ring_mode")
    assert mode.default() == "both" and result["data_schema"].schema[mode].config["options"][0] == "open_app"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"ring_mode": "both"})
    assert result["step_id"] == "pair_done"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "open_app"})
    await hass.async_block_till_done()
    assert calls[-1].data["message"] == "command_activity"
    assert hass_storage[f"{DOMAIN}.keys"]["data"]["mobile_app_phone"]["id"] == phone_id


async def test_each_phone_keeps_the_alert_chosen_when_paired(hass: HomeAssistant) -> None:
    """A phone paired with "notification" gets only the notification; it is added to the phones that ring; the others
    follow the intercom's default."""
    entry, calls, keys = await _paired(hass, phones=("mobile_app_phone",), ring_mode="both")
    calls["mobile_app_tablet"] = async_mock_service(hass, "notify", "mobile_app_tablet")
    result, _ = await _pair_flow(hass, entry, phone="mobile_app_tablet")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"ring_mode": "notify"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "skip"})
    await hass.async_block_till_done()
    assert entry.options["phone_ring_modes"] == {"mobile_app_tablet": "notify"}
    assert entry.options["notify"] == ["mobile_app_phone", "mobile_app_tablet"]
    assert entry.options["quick_options"][0]["label"] == "Garage"  # the rest of the options kept
    fire(hass, "ringing", "call-9")
    await hass.async_block_till_done()
    assert [c.data["message"] for c in calls["mobile_app_phone"]] == ["command_activity", "Someone is at the door", "Someone is at the door"]
    assert [c.data["message"] for c in calls["mobile_app_tablet"]] == ["Someone is at the door"] * 2


async def test_quick_options_are_added_edited_and_removed(hass: HomeAssistant) -> None:
    entry = await _entry(hass)

    async def flow(*steps):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "quick"})
        for step in steps:
            result = await hass.config_entries.options.async_configure(result["flow_id"], step)
        await hass.async_block_till_done()
        return result

    light = [{"action": "light.toggle", "target": {"entity_id": "light.porch"}}]
    await flow({"slot": "new"}, {"label": "Luz", "icon": "light", "hold": False, "action": light})
    assert [o["label"] for o in entry.options["quick_options"]] == ["Garage", "Luz"]
    await flow({"slot": "2"}, {"label": "Luz porche", "icon": "light", "hold": False, "action": light})
    assert entry.options["quick_options"][1]["label"] == "Luz porche"
    await flow({"slot": "1"}, {"label": "x", "icon": "door", "hold": True, "action": [], "remove": True})
    assert [o["id"] for o in entry.options["quick_options"]] == [2]


async def test_settings_keep_the_quick_options(hass: HomeAssistant) -> None:
    entry = await _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "settings"})
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"notify": [], "ring_mode": "notify", "ring_timeout": 45, "ice_servers": "stun:a:3478, stun:b:3478", "frigate_url": "frigate.local:5000/", "frigate_camera": "entrada"}
    )
    await hass.async_block_till_done()
    assert entry.options["ring_timeout"] == 45 and entry.options["frigate_url"] == "http://frigate.local:5000"
    assert entry.options["quick_options"][0]["label"] == "Garage"
    from custom_components.wibox_intercom_call.ring import ice_servers

    assert ice_servers(entry) == ["stun:a:3478", "stun:b:3478"]
    assert entry.options["live_ring"] is False  # the form's default


async def test_live_video_while_ringing_goes_in_the_package(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "settings"})
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"notify": ["mobile_app_phone"], "ring_mode": "both", "ring_timeout": 60, "live_ring": True, "ice_servers": "stun:a:3478"}
    )
    await hass.async_block_till_done()
    assert entry.options["live_ring"] is True
    fire(hass, "ringing", "call-7")
    await hass.async_block_till_done()
    package = json.loads(open_package(keys["mobile_app_phone"][1], _blob(calls["mobile_app_phone"][0])))
    assert package["liveRing"] is True and package["ringId"] == "call-7"


async def test_the_test_ring_service(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    await hass.services.async_call(DOMAIN, "test_ring", {}, blocking=True)
    assert [c.data["message"] for c in calls["mobile_app_phone"]] == ["command_activity", "Someone is at the door", "Someone is at the door"]


async def test_the_send_doorbells_service(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    await hass.services.async_call(DOMAIN, "send_doorbells", {}, blocking=True)
    package = json.loads(open_package(keys["mobile_app_phone"][1], _blob(calls["mobile_app_phone"][-1])))
    assert package["ring"] is False and package["name"] == "Portero"


async def test_notifications_follow_the_home_assistant_language(hass: HomeAssistant) -> None:
    await hass.config.async_update(language="es")
    entry, calls, keys = await _paired(hass)
    fire(hass, "ringing")
    await hass.async_block_till_done()
    assert calls["mobile_app_phone"][-1].data["message"] == "Llaman a la puerta"


async def test_the_maximum_call_length_goes_in_the_package(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    fire(hass, "ringing", "call-1")
    await hass.async_block_till_done()
    assert json.loads(open_package(keys["mobile_app_phone"][1], _blob(calls["mobile_app_phone"][0])))["maxCall"] == 150  # default
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "settings"})
    limit = next(k for k in result["data_schema"].schema if str(k) == "max_call_seconds")
    assert result["data_schema"].schema[limit].config["min"] == 30 and result["data_schema"].schema[limit].config["max"] == 600
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"notify": ["mobile_app_phone"], "ring_mode": "both", "ring_timeout": 60, "max_call_seconds": 90.0, "live_ring": False, "ice_servers": "stun:a:3478"}
    )
    await hass.async_block_till_done()
    assert entry.options["max_call_seconds"] == 90
    fire(hass, "ringing", "call-2")
    await hass.async_block_till_done()
    assert json.loads(open_package(keys["mobile_app_phone"][1], _blob(calls["mobile_app_phone"][-2])))["maxCall"] == 90


def _probe(call) -> str:
    assert call.data["message"] == "command_activity"
    data = call.data["data"]
    assert data["intent_class_name"] == "es.cmos486.wiboxcall.OpenTestActivity"
    name, package, kind = data["intent_extras"].split(":")
    assert name == "probe" and kind == "String"
    return package


async def test_the_app_asks_for_a_test_of_the_automatic_opening(hass: HomeAssistant, hass_client_no_auth) -> None:
    """A sealed open_test message: Home Assistant asks that phone's Home Assistant app to open the test screen."""
    entry, calls, keys = await _paired(hass, phones=("mobile_app_phone", "mobile_app_tablet"))
    client = await hass_client_no_auth()
    resp = await _post(hass, client, "mobile_app_phone", keys, type="open_test", doorbell=entry.entry_id)
    await hass.async_block_till_done()
    assert resp.status == 200 and (await resp.json())["ok"] is True
    probe = json.loads(open_package(keys["mobile_app_phone"][1], _probe(calls["mobile_app_phone"][-1])))
    assert probe["probe"] is True and abs(probe["issued"] - time.time()) < 5
    assert calls["mobile_app_tablet"] == []  # only the phone that asked


async def test_the_options_test_the_automatic_opening_on_a_phone(hass: HomeAssistant) -> None:
    entry, calls, keys = await _paired(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "open_test" in result["menu_options"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "open_test"})
    assert result["step_id"] == "open_test"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"phone": "mobile_app_phone"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "open_test_sent"
    _probe(calls["mobile_app_phone"][-1])


# --- Delivery priority ---


async def test_every_push_that_must_arrive_now_is_high_priority_with_no_ttl(hass: HomeAssistant) -> None:
    """Normal FCM priority lets Android hold a message in Doze: a real ring reached the phone 19 s late."""
    from custom_components.wibox_intercom_call.ring import direct_payload, open_test_payload

    for payload in (direct_payload(["a", "b"]), open_test_payload("p")):
        assert payload["data"]["priority"] == "high" and payload["data"]["ttl"] == 0

    entry, calls, keys = await _paired(hass, ring_mode="both")
    fire(hass, "ringing", "c-prio")
    await hass.async_block_till_done()
    for call in calls["mobile_app_phone"]:
        assert call.data["data"]["priority"] == "high" and call.data["data"]["ttl"] == 0, call.data["message"]

    calls["mobile_app_phone"].clear()
    await hass.services.async_call(DOMAIN, "send_doorbells", {"open_app": True}, blocking=True)
    direct = calls["mobile_app_phone"][-1].data
    assert direct["message"] == "command_activity" and direct["data"]["priority"] == "high" and direct["data"]["ttl"] == 0


async def test_the_picture_does_not_bring_back_an_answered_ring(hass: HomeAssistant, fake_camera) -> None:
    """The snapshot arriving after the ring ended must not put the ring notification back."""
    import asyncio

    gate = asyncio.Event()

    async def slow(*_args, **_kwargs):
        await gate.wait()
        return Image("image/jpeg", JPEG)

    fake_camera.side_effect = slow
    entry, calls, keys = await _paired(hass, ring_mode="notify")
    fire(hass, "ringing", "c-late")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    sent = calls["mobile_app_phone"]
    assert [c.data["message"] for c in sent] == ["Someone is at the door"]  # out before the snapshot
    hass.data[DOMAIN]["rings"][entry.entry_id]["state"] = "answered"
    gate.set()
    await hass.async_block_till_done()
    assert len(sent) == 1
