"""Canary for wibox-intercom-call against a real Home Assistant + AlexxIT/WebRTC + go2rtc (see docs/CI.md).

Asks the integration's Signer (through the CI-only wibox_canary helper) for the signed signalling path the app would
get, then runs scripts/signalling_check.py on it: the app's offer (mic sendonly, video and audio recvonly), the answer,
the connection, and video and audio arriving. Writes WORK/artifacts/signalling.log and, on failure, WORK/reason.txt.
Usage: python call_canary.py WORK
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def signed_path(env: dict) -> str:
    req = urllib.request.Request(
        env["ha"] + "/api/services/wibox_canary/sign?return_response",
        data=json.dumps({"entity": env["camera"]}).encode(),
        headers={"Authorization": f"Bearer {env['access_token']}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)["service_response"]["path"]


def reason_of(output: str, code: int) -> str | None:
    if code == 0:
        return None
    if m := re.search(r"HTTP (\d{3})", output):
        return f"signalling WebSocket rejected (HTTP {m.group(1)})"
    if "not connected within" in output:
        return "answer received but the peer connection did not connect" if "answer m-lines" in output else "no webrtc/answer on the signalling WebSocket"
    if "no media" in output:
        return "connected but no video or audio arrived"
    return "signalling check failed (see signalling.log)"


def main() -> None:
    work = Path(sys.argv[1])
    env = json.loads((work / "env.json").read_text())
    art = work / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    try:
        path = signed_path(env)
    except Exception as err:  # noqa: BLE001 - say why
        output, code = f"could not get a signed path from the integration: {err}", 1
        reason = "the integration's Signer gave no signed path"
    else:
        url = env["ha"].replace("http", "ws", 1) + path
        run = subprocess.run([sys.executable, str(ROOT / "scripts" / "signalling_check.py"), url, "--seconds", "5"], capture_output=True, text=True, timeout=120)
        output, code = (run.stdout + run.stderr).replace(path.split("authSig=")[-1], "<sig>"), run.returncode
        reason = reason_of(output, code)
    (art / "signalling.log").write_text(output)
    print(output)
    if reason:
        (work / "reason.txt").write_text(reason + "\n")
        print(f"CANARY FAILED: {reason}")
        sys.exit(1)
    print("CANARY OK: signed URL accepted, answer, connected, video and audio received")


if __name__ == "__main__":
    main()
