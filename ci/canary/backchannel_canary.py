"""Canary for wibox_intercom_call.play_message: a message from Home Assistant reaches a camera's ONVIF backchannel.

Runs against the environment of ci/env (up.sh) with the fake door camera (doorcam, rtsp://doorcam:8554/door), the
integration and the CI helper wibox_canary installed, and its offline text to speech (tts: - platform: wibox_canary, in EXTRA_CONFIG). Checks, through the
integration's own code (backchannel.py) and the real go2rtc:
  1. a text to speech message arrives at the camera as PCMA on the backchannel track, for about as long as it lasts,
     and go2rtc closes the RTSP session within a few seconds of the end (the bus is free again);
  2. a 20 s sound file is cut at 15 s.
Usage: python backchannel_canary.py WORK   (writes WORK/artifacts/backchannel.log and, on failure, WORK/reason.txt)
"""

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DOORCAM = "rtsp://doorcam:8554/door"
NAME = "camera.canary_door"
CLOSE_WITHIN = 6  # seconds after the last audio packet by which the RTSP session must be closed
LOG: list[str] = []


def log(text: str) -> None:
    print(text, flush=True)
    LOG.append(text)


def call(env: dict, data: dict) -> dict:
    req = urllib.request.Request(
        "http://127.0.0.1:8123/api/services/wibox_canary/play?return_response",
        data=json.dumps(data).encode(),
        headers={"Authorization": f"Bearer {env['access_token']}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)["service_response"]
    except urllib.error.HTTPError as err:
        raise RuntimeError(f"play_message failed: HTTP {err.code} {err.read().decode(errors='replace')[:300]}") from err


def sessions() -> list[dict]:
    with urllib.request.urlopen("http://127.0.0.1:8080/stats", timeout=5) as r:
        return json.load(r)["sessions"]


def check(before: int, seconds: float, label: str) -> dict:
    deadline = time.time() + 20
    while True:
        new = [s for s in sessions()[before:] if s["packets"]]
        if new and new[-1]["closed"]:
            break
        if time.time() > deadline:
            raise RuntimeError(f"{label}: " + ("no audio reached the camera's backchannel" if not new else "the RTSP session was not closed after the message"))
        time.sleep(0.5)
    s = new[-1]
    heard = s["bytes"] / 8000
    log(f"{label}: session {json.dumps({k: s[k] for k in ('setup', 'require', 'payload_types', 'packets', 'bytes')})}")
    log(f"{label}: {heard:.2f} s of audio received for a {seconds:.2f} s message; closed {s['closed'] - s['last']:.1f} s after the last packet")
    if s["payload_types"] != [8]:
        raise RuntimeError(f"{label}: the backchannel got payload types {s['payload_types']}, not PCMA (8)")
    if "backchannel" not in s["require"]:
        raise RuntimeError(f"{label}: go2rtc did not ask for the ONVIF backchannel (Require: {s['require']!r})")
    if abs(heard - seconds) > 1.0:
        raise RuntimeError(f"{label}: {heard:.2f} s of audio arrived for a {seconds:.2f} s message")
    if s["closed"] - s["last"] > CLOSE_WITHIN:
        raise RuntimeError(f"{label}: the RTSP session stayed open {s['closed'] - s['last']:.1f} s after the message")
    return s


def main() -> int:
    work = Path(sys.argv[1])
    env = json.loads((work / "env.json").read_text())
    (work / "artifacts").mkdir(exist_ok=True)
    try:
        before = len(sessions())
        answer = call(env, {"name": NAME, "source": DOORCAM, "message": "Ahora bajo", "tts_engine": "wibox_canary"})
        check(before, answer["seconds"], "text to speech")

        subprocess.run(["docker", "compose", "-p", "wibox-canary", "exec", "-T", "homeassistant", "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "sine=frequency=600:sample_rate=16000:duration=20", "/config/www/canary_long.wav"], check=True)
        before = len(sessions())
        answer = call(env, {"name": NAME, "source": DOORCAM, "media": "/config/www/canary_long.wav"})
        if not 14.5 <= answer["seconds"] <= 15.1:
            raise RuntimeError(f"a 20 s file was not cut at 15 s ({answer['seconds']} s)")
        check(before, answer["seconds"], "20 s file")
    except Exception as err:  # noqa: BLE001
        reason = f"backchannel: {err}"
        log(f"CANARY FAILED: {reason}")
        (work / "reason.txt").write_text(reason + "\n")
        return 1
    finally:
        (work / "artifacts" / "backchannel.log").write_text("\n".join(LOG) + "\n")
    log("CANARY OK: messages reach the backchannel as PCMA, cut at 15 s, and the RTSP session is closed after them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
