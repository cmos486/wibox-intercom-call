"""A fake intercom camera for CI: an RTSP server whose only use is its ONVIF audio backchannel.

It answers like a camera with two-way audio: DESCRIBE gives a video track and a PCMA audio track marked sendonly (the
backchannel: the camera receives on it). It never sends video. What a client sends on the backchannel (RTP over the
RTSP TCP connection) is counted, and GET http://<host>:8080/stats tells:
    {"sessions": [{"setup": [...], "play": bool, "packets": n, "bytes": payload bytes, "payload_types": [...],
                   "first": t, "last": t, "closed": t | null, "require": "<Require header of DESCRIBE>"}], "now": t}
so a test can check that a message arrived, as PCMA, how long it was, and that the session was closed after it.
Only for tests: no auth, one file, standard library.
"""

import asyncio
import json
import time

SDP = (
    "v=0\r\no=- 1 1 IN IP4 0.0.0.0\r\ns=doorcam\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\n"
    "m=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\na=fmtp:96 packetization-mode=1\r\na=control:trackID=0\r\na=recvonly\r\n"
    "m=audio 0 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=control:trackID=1\r\na=sendonly\r\n"
)
SESSIONS: list[dict] = []


async def rtsp(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    info = {"setup": [], "play": False, "packets": 0, "bytes": 0, "payload_types": [], "first": None, "last": None, "closed": None, "require": ""}
    SESSIONS.append(info)
    channels: dict[int, str] = {}
    try:
        while True:
            first = await reader.readexactly(1)
            if first == b"$":  # interleaved RTP/RTCP
                head = await reader.readexactly(3)  # channel, then the 16-bit size
                channel, size = head[0], int.from_bytes(head[1:3], "big")
                packet = await reader.readexactly(size)
                info.setdefault("frames", {})
                info["frames"][str(channel)] = info["frames"].get(str(channel), 0) + 1
                if channels.get(channel) == "trackID=1" and size >= 12:
                    pt = packet[1] & 0x7F
                    info["packets"] += 1
                    info["bytes"] += size - 12 - 4 * (packet[0] & 0x0F)
                    if pt not in info["payload_types"]:
                        info["payload_types"].append(pt)
                    info["first"] = info["first"] or time.time()
                    info["last"] = time.time()
                continue
            head = first + await reader.readuntil(b"\r\n\r\n")
            lines = head.decode(errors="replace").split("\r\n")
            method, url = lines[0].split(" ")[:2]
            headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:] if line)}
            if int(headers.get("content-length", "0")):
                await reader.readexactly(int(headers["content-length"]))
            cseq = headers.get("cseq", "0")
            print(f"doorcam: {method} {url} {headers.get('transport', '')}", flush=True)
            extra, body = "", ""
            if method == "OPTIONS":
                extra = "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN, GET_PARAMETER\r\n"
            elif method == "DESCRIBE":
                info["require"] = headers.get("require", "")
                body = SDP
                extra = f"Content-Type: application/sdp\r\nContent-Base: {url.rstrip('/')}/\r\n"
            elif method == "SETUP":
                track = url.rstrip("/").rsplit("/", 1)[-1]
                transport = headers.get("transport", "")
                low = int(transport.split("interleaved=")[1].split("-")[0]) if "interleaved=" in transport else len(channels) * 2
                channels[low] = track
                info["setup"].append(track)
                extra = f"Transport: RTP/AVP/TCP;unicast;interleaved={low}-{low + 1}\r\nSession: 12345678;timeout=60\r\n"
            elif method == "PLAY":
                info["play"] = True
                extra = "Session: 12345678\r\n"
            elif method == "TEARDOWN":
                writer.write(f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\n\r\n".encode())
                await writer.drain()
                break
            writer.write(f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\n{extra}Content-Length: {len(body)}\r\n\r\n{body}".encode())
            await writer.drain()
    except (asyncio.IncompleteReadError, ConnectionError, ValueError, IndexError):
        pass
    finally:
        info["closed"] = time.time()
        writer.close()


async def stats(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    await reader.readuntil(b"\r\n\r\n")
    body = json.dumps({"sessions": SESSIONS, "now": time.time()}).encode()
    writer.write(b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
    await writer.drain()
    writer.close()


async def main() -> None:
    await asyncio.start_server(rtsp, "0.0.0.0", 8554)
    await asyncio.start_server(stats, "0.0.0.0", 8080)
    print("doorcam: rtsp :8554, stats :8080", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
