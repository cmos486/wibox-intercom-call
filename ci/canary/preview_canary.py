"""Canary for the message preview in Configure, with Home Assistant's real frontend (Playwright, Chromium).

Adds the integration through its config flow (the CI helper's event entity and the canary camera), then, in the
browser: Configure > Quick options > own message, tick Preview, submit; on the preview step it reads the real href of
the link, opens it and checks that the page plays a valid WAV in the browser (an <audio> element that loads it, not a
download). Nothing here talks to an intercom: the text to speech is the CI helper's offline one.
Usage: python preview_canary.py WORK   (writes WORK/artifacts/preview.log, screenshots, and on failure WORK/reason.txt)
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HA = "http://127.0.0.1:8123"
LOG: list[str] = []


def log(text: str) -> None:
    print(text, flush=True)
    LOG.append(text)


def api(env: dict, method: str, path: str, body=None):
    req = urllib.request.Request(HA + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {env['access_token']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def add_intercom(env: dict) -> None:
    if any(e["domain"] == "wibox_intercom_call" for e in api(env, "GET", "/api/config/config_entries/entry")):
        return
    flow = api(env, "POST", "/api/config/config_entries/flow", {"handler": "wibox_intercom_call"})
    result = api(env, "POST", f"/api/config/config_entries/flow/{flow['flow_id']}",
                 {"name": "Canary", "event_entity": "event.canary_call_event", "camera_entity": env["camera"]})
    if result.get("type") != "create_entry":
        raise RuntimeError(f"the integration could not be added: {json.dumps(result)[:300]}")
    log("integration added")


def run(work: Path) -> None:
    env = json.loads((work / "env.json").read_text())
    shots = work / "artifacts"
    shots.mkdir(parents=True, exist_ok=True)
    add_intercom(env)
    tokens = {"access_token": env["access_token"], "refresh_token": env["refresh_token"], "expires_in": env["expires_in"],
              "token_type": "Bearer", "hassUrl": HA, "clientId": env["client_id"], "expires": int(time.time() * 1000) + env["expires_in"] * 1000}
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        page.add_init_script(f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))});")
        try:
            page.goto(f"{HA}/config/integrations/integration/wibox_intercom_call")
            page.get_by_role("button", name="Configure").first.click(timeout=60000)
            page.get_by_text("Quick options", exact=True).click(timeout=30000)
            page.get_by_role("radio", name="Own message").click(timeout=30000)
            page.get_by_role("button", name="Submit").click()
            page.get_by_role("textbox", name="Button label (short)").fill("Hola", timeout=30000)
            page.get_by_role("textbox", name="Message (full text spoken)").fill("Ahora bajo.")
            page.get_by_role("checkbox", name="Preview (play it here in the browser)").check(force=True)
            page.get_by_role("button", name="Submit").click()
            link = page.get_by_role("link", name="Play the preview")
            link.wait_for(timeout=60000)
            page.screenshot(path=str(shots / "preview_step.png"))
            href = link.evaluate("a => a.href")
            log(f"href of the link in the frontend: {href}")
            if "/preview/" not in href:
                raise RuntimeError(f"the preview link lost its path in the frontend: {href}")
            with page.context.expect_page() as opened:
                link.click()
            player = opened.value
            player.wait_for_load_state()
            log(f"opened in a new tab: {player.url.split('?')[0]}; the configuring page stays at {page.url}")
            if "/config/" not in page.url or "/preview/" not in player.url:
                raise RuntimeError(f"the link did not open the preview page in a new tab (page {page.url}, tab {player.url})")
            audio = player.locator("audio")
            audio.wait_for(timeout=30000)
            state = player.wait_for_function(
                "() => { const a = document.querySelector('audio'); return a && a.readyState >= 2 && a.duration > 0 ? "
                "{duration: a.duration, error: a.error && a.error.code, src: a.currentSrc, paused: a.paused} : null }", timeout=30000).json_value()
            player.screenshot(path=str(shots / "preview_page.png"))
            log(f"audio element in the opened page: {json.dumps(state)}")
            wav = player.request.get(state["src"])
            body = wav.body()
            log(f"the audio address answers {wav.status} {wav.headers.get('content-type')} "
                f"{wav.headers.get('content-disposition')}, {len(body)} bytes")
            if wav.status != 200 or body[:4] != b"RIFF" or body[8:12] != b"WAVE" or "audio/wav" not in wav.headers.get("content-type", ""):
                raise RuntimeError("the preview address did not give a WAV")
            log("playing in the browser" if not state["paused"] else "loaded in the browser's player")
            if state["paused"]:
                log("note: the audio is paused (autoplay refused by the browser); the player can still be pressed")
        except Exception:
            page.screenshot(path=str(shots / "preview_failure.png"))
            raise
        finally:
            browser.close()


def main() -> int:
    work = Path(sys.argv[1])
    try:
        run(work)
        log("preview canary: OK")
        return 0
    except Exception as err:  # noqa: BLE001
        log(f"preview canary FAILED: {err}")
        (work / "reason.txt").write_text(f"preview: {err}\n")
        return 1
    finally:
        (work / "artifacts").mkdir(parents=True, exist_ok=True)
        (work / "artifacts" / "preview.log").write_text("\n".join(LOG) + "\n")


if __name__ == "__main__":
    sys.exit(main())
