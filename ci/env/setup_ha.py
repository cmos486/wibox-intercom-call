"""Configures the canary Home Assistant through its API, the way a person would, and writes WORK/env.json.

Onboarding (user, core config, analytics, integrations), an access and refresh token, then the config flows:
AlexxIT/WebRTC pointing at the go2rtc container, and a Generic Camera on its RTSP test stream. Standard library only.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HA = "http://127.0.0.1:8123"
CLIENT_ID = "http://127.0.0.1:8123/"
RTSP = "rtsp://go2rtc:8554/test"
USER, PASSWORD = "canary", "canary-password"


def call(method: str, path: str, body=None, token: str | None = None, form: bool = False, ok=(200, 201)):
    data = None
    headers = {}
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(HA + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode()
            status = resp.status
    except urllib.error.HTTPError as err:
        text, status = err.read().decode(), err.code
    if status not in ok:
        raise SystemExit(f"{method} {path} -> {status}: {text[:500]}")
    return json.loads(text) if text else None


def wait_for_ha(seconds: int = 300) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(HA + "/api/onboarding", timeout=5) as resp:
                if resp.status == 200:
                    return
        except Exception:  # noqa: BLE001 - not up yet
            pass
        time.sleep(3)
    raise SystemExit("Home Assistant did not come up")


def flow(token: str, handler: str, *steps: dict) -> dict:
    result = call("POST", "/api/config/config_entries/flow", {"handler": handler, "show_advanced_options": True}, token)
    for step in steps:
        if result.get("type") != "form":
            break
        result = call("POST", f"/api/config/config_entries/flow/{result['flow_id']}", step, token)
    if result.get("type") != "create_entry":
        raise SystemExit(f"config flow {handler} did not finish: {json.dumps(result)[:800]}")
    return result


def main(work: str) -> None:
    wait_for_ha()
    done = {s["step"] for s in call("GET", "/api/onboarding") if s["done"]}
    if "user" in done:
        raise SystemExit("already onboarded: start from an empty WORK")
    code = call("POST", "/api/onboarding/users", {"client_id": CLIENT_ID, "name": "Canary", "username": USER, "password": PASSWORD, "language": "en"})["auth_code"]
    tokens = call("POST", "/auth/token", {"grant_type": "authorization_code", "code": code, "client_id": CLIENT_ID}, form=True)
    token = tokens["access_token"]
    call("POST", "/api/onboarding/core_config", {}, token)
    call("POST", "/api/onboarding/analytics", {}, token)
    call("POST", "/api/onboarding/integration", {"client_id": CLIENT_ID, "redirect_uri": CLIENT_ID}, token)

    flow(token, "webrtc", {"url": "http://go2rtc:1984"})
    flow(token, "generic", {"stream_source": RTSP, "advanced": {"framerate": 2, "verify_ssl": False, "rtsp_transport": "tcp"}}, {"confirmed_ok": True})

    camera = None
    for _ in range(40):
        cameras = [s["entity_id"] for s in call("GET", "/api/states", token=token) if s["entity_id"].startswith("camera.")]
        if cameras:
            camera = cameras[0]
            break
        time.sleep(1)
    if camera is None:
        raise SystemExit("no camera entity after the Generic Camera flow")
    # The image tag may be "stable": record the version that actually ran.
    versions_file = f"{work}/versions.json"
    try:
        with open(versions_file) as f:
            versions = json.load(f)
        versions["ha"] = call("GET", "/api/config", token=token)["version"]
        with open(versions_file, "w") as f:
            json.dump(versions, f)
    except FileNotFoundError:
        pass
    env = {"ha": HA, "client_id": CLIENT_ID, "access_token": token, "refresh_token": tokens["refresh_token"], "expires_in": tokens["expires_in"], "camera": camera}
    with open(f"{work}/env.json", "w") as f:
        json.dump(env, f, indent=2)
    print(f"Home Assistant ready, camera {camera}")


if __name__ == "__main__":
    main(sys.argv[1])
