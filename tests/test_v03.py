"""v0.3.0: the ring's description, recorded messages at the door, and the last ring in Home Assistant."""

import json
import shutil
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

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
    sleep.assert_awaited_once_with(3.0)  # the next step (the door) waits for the message to end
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


async def test_ready_made_messages_are_offered_not_set_up(hass: HomeAssistant) -> None:
    entry, _calls, _keys = await _paired(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "quick"})
    values = [o["value"] for o in result["data_schema"].schema["slot"].config["options"]]
    assert values == ["1", "new", "preset_coming", "preset_mailbox", "preset_stairs"]
    assert len(entry.options["quick_options"]) == 1  # nothing added by itself

    result = await hass.config_entries.options.async_configure(result["flow_id"], {"slot": "preset_stairs"})
    defaults = {str(k): k.default() for k in result["data_schema"].schema}
    assert defaults["hold"] is True and defaults["icon"] == "door"
    assert defaults["action"] == [
        {"action": f"{DOMAIN}.play_message", "data": {"intercom": entry.entry_id, "message": "We are not at home. I'll open the door, please leave it on the stairs."}},
        {"action": "button.press", "target": {"entity_id": OPEN}},
    ]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {k: defaults[k] for k in ("label", "icon", "hold", "action")})
    assert [o["id"] for o in entry.options["quick_options"]] == [1, 2]
