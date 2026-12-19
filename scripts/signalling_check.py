"""Checks the WebRTC signalling the app uses, against a go2rtc server (directly, or through Home Assistant).

It does what android/.../WebRtcSession.kt does, with aiortc instead of libwebrtc:

  offer: [audio sendonly (mic)] + video recvonly + audio recvonly
  -> {"type": "webrtc/offer", "value": sdp}, then {"type": "webrtc/candidate", "value": ...} ("" at the end)
  <- {"type": "webrtc/answer"}, {"type": "webrtc/candidate"}
  then waits for the connection and counts the video frames and audio samples that arrive.

Usage (needs `pip install aiortc websockets`):

  python3 scripts/signalling_check.py ws://127.0.0.1:1984/api/ws?src=test
  python3 scripts/signalling_check.py "wss://ha.example.org/api/webrtc/ws?entity=camera.x&authSig=..."   # a signed URL
  options: --no-mic (video and door audio only, as while ringing), --video-only, --seconds N, --stun URL
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

import websockets
from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import AudioStreamTrack


async def run(url: str, mic: bool, audio: bool, seconds: float, stun: list[str]) -> int:
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(s) for s in stun]))
    if audio and mic:
        pc.addTransceiver(AudioStreamTrack(), direction="sendonly")  # a silent "microphone"
    pc.addTransceiver("video", direction="recvonly")
    if audio:
        pc.addTransceiver("audio", direction="recvonly")

    counts = {"video": 0, "audio": 0}
    connected = asyncio.Event()

    @pc.on("track")
    def on_track(track):
        async def pull():
            while True:
                try:
                    await track.recv()
                except Exception:  # noqa: BLE001 - track ended
                    return
                counts[track.kind] += 1

        asyncio.ensure_future(pull())

    @pc.on("connectionstatechange")
    async def on_state():
        print(f"peer connection: {pc.connectionState}")
        if pc.connectionState == "connected":
            connected.set()

    # aiortc gathers every candidate before setLocalDescription returns: they are in the SDP, so the
    # candidates phase is only the end marker, as the app sends it.
    await pc.setLocalDescription(await pc.createOffer())
    offer = pc.localDescription.sdp
    print("offer m-lines:", [line for line in offer.splitlines() if line.startswith("m=") or line in ("a=sendonly", "a=recvonly", "a=sendrecv")])

    started = time.monotonic()
    async with websockets.connect(url, open_timeout=10) as ws:
        await ws.send(json.dumps({"type": "webrtc/offer", "value": offer}))
        await ws.send(json.dumps({"type": "webrtc/candidate", "value": ""}))

        async def signals():
            async for raw in ws:
                msg = json.loads(raw)
                kind = msg.get("type")
                if kind == "webrtc/answer":
                    answer = msg["value"]
                    print("answer m-lines:", [line for line in answer.splitlines() if line.startswith("m=") or line in ("a=sendonly", "a=recvonly", "a=sendrecv", "a=inactive")])
                    await pc.setRemoteDescription(RTCSessionDescription(answer, "answer"))
                elif kind == "webrtc/candidate":
                    print("remote candidate:", msg.get("value") or "(end)")
                    # aiortc takes candidates in the SDP only; go2rtc also puts them there.
                elif kind == "error":
                    print("go2rtc error:", msg.get("value"))
                    return

        reader = asyncio.ensure_future(signals())
        try:
            await asyncio.wait_for(connected.wait(), 20)
        except TimeoutError:
            print("FAIL: not connected within 20 s")
            reader.cancel()
            await pc.close()
            return 1
        print(f"connected after {time.monotonic() - started:.2f} s")
        await asyncio.sleep(seconds)
        reader.cancel()
    await pc.close()
    print(f"received in {seconds:.0f} s: {counts['video']} video frames, {counts['audio']} audio frames")
    ok = counts["video"] > 0 and (counts["audio"] > 0 or not audio)
    print("OK" if ok else "FAIL: no media")
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url")
    parser.add_argument("--no-mic", action="store_true")
    parser.add_argument("--video-only", action="store_true")
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--stun", action="append", default=[])
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.url, not args.no_mic, not args.video_only, args.seconds, args.stun)))


if __name__ == "__main__":
    main()
