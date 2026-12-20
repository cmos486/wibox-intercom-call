"""v0.3.0: the ring's description, recorded messages at the door, and the last ring in Home Assistant."""

import json
import shutil
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.wibox_intercom_call.const import DOMAIN
from custom_components.wibox_intercom_call.crypto import open_package

from .test_wibox import CAMERA, JPEG, OPEN, SENSOR, _paired, _post, base_url, fake_camera, fire  # noqa: F401 - autouse fixtures

SENSOR_ID = "sensor.portero_last_ring"
IMAGE_ID = "image.portero_photo_of_the_last_ring"


def _open(keys, phone, sealed: str) -> dict:
    return json.loads(open_package(keys[phone][1], sealed))


# --- Description ---


async def test_a_description_reaches_the_phones_of_the_ring_and_the_history(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, _calls, keys = await _paired(hass, phones=("mobile_app_phone", "mobile_app_other"))
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    client = await hass_client_no_auth()
    body = await (await _post(hass, client, "mobile_app_phone", keys, type="poll", doorbell=entry.entry_id, ring="c1")).json()
    assert "sealed" not in body  # nothing yet

    answer = await hass.services.async_call(DOMAIN, "set_description", {"text": "  A courier with a parcel  "}, blocking=True, return_response=True)
    assert answer == {"intercom": "Portero", "call_id": "c1"}
    for phone in ("mobile_app_phone", "mobile_app_other"):
        body = await (await _post(hass, client, phone, keys, type="poll", doorbell=entry.entry_id, ring="c1")).json()
        assert body["state"] == "ringing" and _open(keys, phone, body["sealed"]) == {"desc": "A courier with a parcel"}
    assert hass.states.get(SENSOR_ID).attributes["description"] == "A courier with a parcel"

    # Late (already answered): the answered phone still gets it when it asks.
    await _post(hass, client, "mobile_app_phone", keys, type="answered", doorbell=entry.entry_id, ring="c1")
    await hass.services.async_call(DOMAIN, "set_description", {"text": "Two people", "call_id": "c1"}, blocking=True)
    body = await (await _post(hass, client, "mobile_app_phone", keys, type="poll", doorbell=entry.entry_id, ring="c1")).json()
    assert body["state"] == "answered" and _open(keys, "mobile_app_phone", body["sealed"])["desc"] == "Two people"
    # Another ring's id gets nothing.
    body = await (await _post(hass, client, "mobile_app_phone", keys, type="poll", doorbell=entry.entry_id, ring="old")).json()
    assert "sealed" not in body


async def test_a_description_needs_a_ring(hass: HomeAssistant) -> None:
    await _paired(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "set_description", {"text": "x"}, blocking=True)
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "set_description", {"text": "x", "call_id": "other"}, blocking=True)


# --- The last ring in Home Assistant ---


async def test_the_last_ring_sensor_and_photo(hass: HomeAssistant, hass_client) -> None:
    entry, _calls, keys = await _paired(hass)
    assert hass.states.get(SENSOR_ID).state == "unknown"
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    state = hass.states.get(SENSOR_ID)
    assert dt_util.parse_datetime(state.state) is not None
    assert state.attributes["result"] == "ringing" and state.attributes["call_id"] == "c1"
    # The photo is the ring's snapshot.
    image = hass.states.get(IMAGE_ID)
    assert image is not None and image.state != "unknown"
    resp = await (await hass_client()).get(f"/api/image_proxy/{IMAGE_ID}")
    assert resp.status == 200 and await resp.read() == JPEG

    from custom_components.wibox_intercom_call.history import history

    history(hass).answered(entry.entry_id, "c1", "mobile_app_phone")  # what a phone's "answered" leads to
    await hass.async_block_till_done()
    state = hass.states.get(SENSOR_ID)
    assert state.attributes["result"] == "answered_phone" and state.attributes["phone"] == "mobile_app_phone"
    fire(hass, "hang_up_0", "c1")
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR_ID).attributes["duration"] is not None


@pytest.mark.parametrize(("event", "result"), [("physical_handset_answered", "answered_handset"), ("door_opened", "door_opened"), ("established", "answered_phone")])
async def test_how_the_intercom_says_it_was_answered(hass: HomeAssistant, event: str, result: str) -> None:
    await _paired(hass)
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    fire(hass, event, "c1")
    await hass.async_block_till_done()
    state = hass.states.get(SENSOR_ID)
    assert state.attributes["result"] == result and state.attributes["phone"] is None


async def test_door_sensor_and_missed(hass: HomeAssistant) -> None:
    await _paired(hass)
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    hass.states.async_set(SENSOR, "on")
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR_ID).attributes["result"] == "door_opened"

    fire(hass, "ringing", "c2")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    state = hass.states.get(SENSOR_ID)
    assert state.attributes["result"] == "missed" and state.attributes["call_id"] == "c2" and state.attributes["duration"] is None


async def test_the_last_ring_comes_back_after_a_restart(hass: HomeAssistant, hass_storage) -> None:
    entry, _calls, _keys = await _paired(hass)
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    await hass.async_block_till_done()
    saved = hass_storage[f"{DOMAIN}.history"]["data"]["last"][entry.entry_id]
    assert saved["result"] == "missed" and saved["photo"]

    from custom_components.wibox_intercom_call.history import History

    again = History(hass)
    await again.async_load()
    assert again.get(entry.entry_id)["call_id"] == "c1"
    assert await again.async_photo_bytes(entry.entry_id) == JPEG


# --- Recorded messages ---


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
async def test_any_audio_becomes_short_pcma(hass: HomeAssistant, tmp_path) -> None:
    from custom_components.wibox_intercom_call.backchannel import async_convert, wav_seconds

    import asyncio

    src = tmp_path / "long.wav"
    proc = await asyncio.create_subprocess_exec("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=20", "-ac", "2", str(src))
    await proc.wait()
    wav = await async_convert(hass, str(src), limit=15)
    assert wav[:4] == b"RIFF" and int.from_bytes(wav[20:22], "little") == 6  # format 6 = A-law
    assert int.from_bytes(wav[22:24], "little") == 1 and int.from_bytes(wav[24:28], "little") == 8000
    assert 14.5 <= wav_seconds(wav) <= 15.1
    with pytest.raises(HomeAssistantError):
        await async_convert(hass, None, b"not audio")


async def test_a_message_goes_to_the_cameras_backchannel_through_go2rtc(hass: HomeAssistant, aioclient_mock, hass_client_no_auth) -> None:
    from custom_components.wibox_intercom_call import backchannel

    await _paired(hass)
    hass.data["webrtc"] = "http://go2rtc.local:1984/"
    aioclient_mock.patch("http://go2rtc.local:1984/api/streams", text="")
    aioclient_mock.post("http://go2rtc.local:1984/api/streams", json={})
    wav = b"RIFF" + b"\0" * 40 + b"\xd5" * 16000  # 2 s of A-law silence
    with patch.object(backchannel, "async_convert", AsyncMock(return_value=wav)) as convert, \
         patch.object(backchannel, "async_tts_audio", AsyncMock(return_value=b"mp3")) as tts, \
         patch("homeassistant.components.camera.async_get_stream_source", AsyncMock(return_value="rtsp://192.0.2.10:8554/live")), \
         patch.object(backchannel.asyncio, "sleep", AsyncMock()) as sleep:
        answer = await hass.services.async_call(DOMAIN, "play_message", {"message": "Ahora bajo", "tts_engine": "tts.piper"}, blocking=True, return_response=True)
    assert answer == {"seconds": 2.0}
    tts.assert_awaited_once_with(hass, "Ahora bajo", "tts.piper")
    convert.assert_awaited_once()
    sleep.assert_awaited_once_with(2.5)  # until the audio has ended at the door (2 s + the start margin)
    (m1, u1, _d1, _h1), (m2, u2, _d2, _h2) = aioclient_mock.mock_calls
    assert m1 == "PATCH" and u1.query["name"] == CAMERA and u1.query["src"] == "rtsp://192.0.2.10:8554/live"
    assert m2 == "POST" and u2.query["dst"] == CAMERA
    src = u2.query["src"]
    assert src.startswith("ffmpeg:http://192.0.2.5:8123/api/wibox_intercom_call/message/") and src.endswith(".wav#input=file#audio=pcma")
    # go2rtc fetches the audio without a login, at that address only.
    path = src.removeprefix("ffmpeg:http://192.0.2.5:8123").split("#")[0]
    client = await hass_client_no_auth()
    resp = await client.get(path)
    assert resp.status == 200 and await resp.read() == wav
    assert (await client.get("/api/wibox_intercom_call/message/" + "0" * 48 + ".wav")).status == 404


async def test_a_camera_without_two_way_audio_is_said(hass: HomeAssistant, aioclient_mock) -> None:
    from custom_components.wibox_intercom_call import backchannel

    await _paired(hass)
    aioclient_mock.patch("http://localhost:1984/api/streams", text="")
    aioclient_mock.post("http://localhost:1984/api/streams", status=500, text="can't find consumer")
    with patch("homeassistant.components.camera.async_get_stream_source", AsyncMock(return_value="rtsp://192.0.2.10/live")):
        with pytest.raises(HomeAssistantError, match="two-way audio"):
            await backchannel.async_play(hass, CAMERA, b"RIFF" + b"\0" * 40 + b"\xd5" * 800)
    assert not hass.data[DOMAIN]["messages"]


async def test_a_message_or_a_file_not_both(hass: HomeAssistant) -> None:
    await _paired(hass)
    for data in ({}, {"message": "a", "media": "http://x/y.mp3"}):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(DOMAIN, "play_message", data, blocking=True)


async def test_ready_made_messages_ticked_together_then_each_checked(hass: HomeAssistant) -> None:
    entry, _calls, _keys = await _paired(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "quick"})
    assert [o["value"] for o in result["data_schema"].schema["slot"].config["options"]] == ["1", "presets", "new_message", "new"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"slot": "presets"})
    assert result["step_id"] == "quick_presets"
    options = result["data_schema"].schema["presets"].config["options"]
    labels = {o["value"]: o["label"] for o in options}
    assert list(labels) == ["coming", "moment", "open", "inside", "mailbox", "signature", "later", "not_interested"]
    # The label and, in quotes, the full text; a speaker and a door for those that open it, never "Open:" alone.
    assert labels["coming"] == '\U0001f50a Coming down  \u2014  "I\'m coming down."'
    assert labels["inside"].startswith("\U0001f50a\U0001f6aa Leave it inside")
    assert len(entry.options["quick_options"]) == 1  # nothing added by itself

    # Three free places: four ticked is refused.
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"presets": ["coming", "moment", "open", "later"]})
    assert result["errors"] == {"presets": "too_many"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"presets": ["inside", "coming"]})
    # One form per ticked message, in the list's order: label and text to check or change.
    assert result["step_id"] == "quick_message" and result["description_placeholders"]["label"] == "Coming down"
    defaults = {str(k): k.default() for k in result["data_schema"].schema if k.default is not vol.UNDEFINED}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {**defaults, "label": "Bajo"})
    assert result["step_id"] == "quick_message" and result["description_placeholders"]["message"].startswith("We're not at home. I'll open")
    defaults = {str(k): k.default() for k in result["data_schema"].schema if k.default is not vol.UNDEFINED}
    assert defaults["open_door"] is True and defaults["hold"] is True and defaults["open_delay"] == 1.0
    result = await hass.config_entries.options.async_configure(result["flow_id"], {**defaults, "message": "Le abro, gracias.", "hold": False})
    saved = entry.options["quick_options"]
    assert [o["id"] for o in saved] == [1, 2, 3]
    assert saved[1] == {"id": 2, "label": "Bajo", "icon": "bell", "hold": False, "message": "I'm coming down.", "open_door": False, "open_delay": 1.0}
    assert saved[2] == {"id": 3, "label": "Leave it inside", "icon": "door", "hold": True, "message": "Le abro, gracias.", "open_door": True, "open_delay": 1.0}


async def test_listen_on_previews_and_comes_back(hass: HomeAssistant) -> None:
    from custom_components.wibox_intercom_call import config_flow

    entry, _calls, _keys = await _paired(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "quick"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"slot": "new_message"})
    typed = {"label": "Hola", "message": "Hola, ahora bajo.", "icon": "bell", "open_door": False, "open_delay": 1.0, "hold": False}
    with patch.object(config_flow, "async_preview_message", AsyncMock(return_value=1.2)) as preview:
        result = await hass.config_entries.options.async_configure(result["flow_id"], {**typed, "listen": "media_player.kitchen"})
    preview.assert_awaited_once_with(hass, "media_player.kitchen", "Hola, ahora bajo.")
    assert result["step_id"] == "quick_message" and len(entry.options["quick_options"]) == 1  # not saved yet
    assert result["description_placeholders"] == {"label": "Hola", "message": "Hola, ahora bajo."}
    defaults = {str(k): k.default() for k in result["data_schema"].schema if k.default is not vol.UNDEFINED}
    assert "listen" not in defaults  # empty again: the next submit saves
    result = await hass.config_entries.options.async_configure(result["flow_id"], typed)
    assert entry.options["quick_options"][1]["message"] == "Hola, ahora bajo."


async def test_spanish_presets(hass: HomeAssistant) -> None:
    from custom_components.wibox_intercom_call.quick import PRESETS, preset_option

    # Exactly the texts agreed, with their accents.
    assert [preset_option(k, "es", OPEN)["message"] for k in PRESETS] == [
        "Ahora bajo.",
        "Un momento, por favor.",
        "Le abro.",
        "No estamos en casa. Le abro, d\u00e9jelo dentro del portal, gracias.",
        "No estamos en casa. D\u00e9jelo en el buz\u00f3n, gracias.",
        "No estamos en casa. Si necesita firma, deje el aviso en el buz\u00f3n, gracias.",
        "No estamos en casa. Por favor, vuelva m\u00e1s tarde.",
        "No nos interesa, gracias.",
    ]
    assert [PRESETS[k][0] for k in PRESETS] == [False, False, True, True, False, False, False, False]  # which open the door

    assert preset_option("signature", "es", OPEN)["message"] == "No estamos en casa. Si necesita firma, deje el aviso en el buz\u00f3n, gracias."
    assert preset_option("inside", "ca-ES", OPEN)["message"].startswith("No som a casa. Li obro")
    assert preset_option("open", "es", None) is None  # no door button: no option that opens it
    assert len(PRESETS) == 8 and all(set(texts) == {"en", "es", "ca"} for _opens, texts in PRESETS.values())


async def test_message_then_wait_then_door(hass: HomeAssistant, hass_client_no_auth) -> None:
    """The order: the audio really ends, then the wait, then the door. Never the door before."""
    from custom_components.wibox_intercom_call import backchannel

    message = {"id": 2, "label": "Le abro", "icon": "door", "hold": True, "message": "Le abro.", "open_door": True, "open_delay": 1.5}
    entry, _calls, keys = await _paired(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "quick_options": [*entry.options["quick_options"], message]})
    await hass.async_block_till_done()
    order: list = []

    async def fake_play(_hass, camera, wav, go2rtc=None, source=None):
        order.append(("audio starts", camera))
        return 3.0  # a 3 s message

    async def fake_sleep(seconds):
        order.append(("wait", seconds))
        if len(order) == 2:
            order.append(("audio ended",))

    async def press_recorder(call):
        order.append(("door", call.data["entity_id"]))

    with patch.object(backchannel, "async_convert", AsyncMock(return_value=b"RIFF")), \
         patch.object(backchannel, "async_tts_audio", AsyncMock(return_value=b"mp3")), \
         patch.object(backchannel, "async_play", fake_play), \
         patch("asyncio.sleep", fake_sleep):
        hass.services.async_register("button", "press", press_recorder)
        client = await hass_client_no_auth()
        resp = await _post(hass, client, "mobile_app_phone", keys, type="button", doorbell=entry.entry_id, button=2)
        assert resp.status == 200
    assert order == [("audio starts", CAMERA), ("wait", 3.5), ("audio ended",), ("wait", 1.5), ("door", OPEN)]


async def test_the_phone_learns_which_options_are_messages(hass: HomeAssistant) -> None:
    from custom_components.wibox_intercom_call.quick import public_view

    entry, _calls, _keys = await _paired(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "quick_options": [
        *entry.options["quick_options"],
        {"id": 2, "label": "Ahora bajo", "icon": "bell", "hold": False, "message": "Ahora bajo.", "open_door": False, "open_delay": 1.0},
    ]})
    view = public_view(entry)
    assert [(o["msg"], o["door"]) for o in view] == [(False, False), (True, False)]
    assert all("message" not in o for o in view)  # the text stays in Home Assistant


# --- v0.3.2: the fixed Open door button, previews ---


async def test_the_old_open_door_quick_option_is_taken_away(hass: HomeAssistant) -> None:
    from custom_components.wibox_intercom_call.quick import open_door_option

    entry, calls, keys = await _paired(hass, quick_options=[open_door_option(OPEN, "Abrir puerta"), {
        "id": 2, "label": "Bajo", "icon": "bell", "hold": False, "message": "Ahora bajo.", "open_door": False, "open_delay": 1.0}])
    assert [o["id"] for o in entry.options["quick_options"]] == [2]  # the fixed button replaces it, the rest stays


async def test_the_fixed_open_door_button(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry, calls, keys = await _paired(hass)
    presses = async_mock_service(hass, "button", "press")
    fire(hass, "ringing", "c1")
    await hass.async_block_till_done()
    from .test_wibox import _blob

    package = json.loads(open_package(keys["mobile_app_phone"][1], _blob(calls["mobile_app_phone"][0])))
    assert package["openDoor"] is True
    client = await hass_client_no_auth()
    resp = await _post(hass, client, "mobile_app_phone", keys, type="open_door", doorbell=entry.entry_id)
    assert resp.status == 200 and (await resp.json())["ok"] is True
    assert presses[0].data["entity_id"] == OPEN



async def test_the_app_asks_for_the_current_options(hass: HomeAssistant, hass_client_no_auth) -> None:
    """Changed in Configure, known by the phone at its next start: no ring and no send_doorbells needed."""
    entry, _calls, keys = await _paired(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "quick_options": [
        {"id": 1, "label": "Bajo", "icon": "bell", "hold": False, "message": "Ahora bajo.", "open_door": False, "open_delay": 1.0}]})
    await hass.async_block_till_done()
    client = await hass_client_no_auth()
    resp = await _post(hass, client, "mobile_app_phone", keys, type="config", doorbell=entry.entry_id)
    body = await resp.json()
    package = json.loads(open_package(keys["mobile_app_phone"][1], body["package"]))
    assert package["ring"] is False and package["openDoor"] is True and package["doorbell"] == entry.entry_id
    assert package["buttons"] == [{"id": 1, "label": "Bajo", "icon": "bell", "hold": False, "msg": True, "door": False}]
    resp = await _post(hass, client, "mobile_app_phone", keys, type="preview", doorbell=entry.entry_id, button=1)
    assert resp.status == 404  # the app's preview of v0.3.2 is gone


async def test_preview_in_the_browser_then_back_to_the_form(hass: HomeAssistant, hass_client_no_auth, aioclient_mock) -> None:
    from custom_components.wibox_intercom_call import backchannel

    entry, _calls, _keys = await _paired(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "quick"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"slot": "new_message"})
    typed = {"label": "Hola", "message": "Hola, ahora bajo.", "icon": "bell", "open_door": False, "open_delay": 1.0, "hold": False}
    wav = b"RIFF" + bytes(40) + bytes(16000)
    with patch.object(backchannel, "async_preview_audio", AsyncMock(return_value=wav)) as made:
        result = await hass.config_entries.options.async_configure(result["flow_id"], {**typed, "preview": True})
    made.assert_awaited_once_with(hass, "Hola, ahora bajo.", None, None)
    assert result["step_id"] == "quick_preview" and result["description_placeholders"]["seconds"] == "1.0"
    link = result["description_placeholders"]["link"]
    assert link.startswith("/api/wibox_intercom_call/preview/") and "authSig=" in link
    assert len(entry.options["quick_options"]) == 1 and not aioclient_mock.mock_calls  # nothing saved, nothing to go2rtc
    # The browser plays it with the signed link alone, no login.
    client = await hass_client_no_auth()
    resp = await client.get(link)
    assert resp.status == 200 and await resp.read() == wav
    assert (await client.get(link.split("?")[0])).status == 401  # without the signature: refused
    # Back to the form with what was typed; then it is saved.
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["step_id"] == "quick_message"
    defaults = {str(k): k.default() for k in result["data_schema"].schema if k.default is not vol.UNDEFINED}
    assert defaults["label"] == "Hola" and defaults["message"] == "Hola, ahora bajo." and defaults["preview"] is False
    result = await hass.config_entries.options.async_configure(result["flow_id"], typed)
    assert entry.options["quick_options"][1]["message"] == "Hola, ahora bajo."


async def test_every_form_field_is_translated(hass: HomeAssistant) -> None:
    """The fields of the quick option forms have their label in English, Spanish and Catalan."""
    from homeassistant.helpers.translation import async_get_translations

    entry, _calls, _keys = await _paired(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "quick"})
    steps = {"quick": [str(k) for k in result["data_schema"].schema]}
    nxt = await hass.config_entries.options.async_configure(result["flow_id"], {"slot": "presets"})
    steps["quick_presets"] = [str(k) for k in nxt["data_schema"].schema]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "quick"})
    nxt = await hass.config_entries.options.async_configure(result["flow_id"], {"slot": "new_message"})
    steps["quick_message"] = [str(k) for k in nxt["data_schema"].schema]
    assert "preview" in steps["quick_message"] and "listen" in steps["quick_message"]
    for language in ("en", "es", "ca"):
        texts = await async_get_translations(hass, language, "options", [DOMAIN])
        for step, fields in steps.items():
            for field in fields:
                assert texts.get(f"component.{DOMAIN}.options.step.{step}.data.{field}"), (language, step, field)
        assert texts[f"component.{DOMAIN}.options.step.quick_preview.description"].count("{link}") == 1


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
async def test_preview_message_plays_the_door_audio_on_a_media_player(hass: HomeAssistant, hass_client_no_auth) -> None:
    """Same text to speech and cut as play_message, made playable (16-bit), on the media player; go2rtc untouched."""
    import asyncio

    from custom_components.wibox_intercom_call import backchannel

    await _paired(hass)
    proc = await asyncio.create_subprocess_exec("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=22050:duration=20", "-f", "wav", "pipe:1", stdout=asyncio.subprocess.PIPE)
    tts_wav, _ = await proc.communicate()
    plays = async_mock_service(hass, "media_player", "play_media")
    with patch.object(backchannel, "async_tts_audio", AsyncMock(return_value=tts_wav)) as tts, patch.object(backchannel, "async_play") as door:
        answer = await hass.services.async_call(DOMAIN, "preview_message", {"media_player": "media_player.kitchen", "message": "Ahora bajo.", "tts_engine": "tts.piper"},
                                                blocking=True, return_response=True)
    tts.assert_awaited_once_with(hass, "Ahora bajo.", "tts.piper")
    door.assert_not_called()
    assert 14.5 <= answer["seconds"] <= 15.1  # cut at 15 s like at the door
    url = plays[0].data["media_content_id"]
    assert plays[0].data["entity_id"] == "media_player.kitchen" and url.startswith("http://192.0.2.5:8123/api/wibox_intercom_call/message/")
    resp = await (await hass_client_no_auth()).get(url.removeprefix("http://192.0.2.5:8123"))
    wav = await resp.read()
    assert int.from_bytes(wav[20:22], "little") == 1 and int.from_bytes(wav[24:28], "little") == 8000  # PCM, 8 kHz: the door's sound
