"""Daily upstream watch: new stable releases of AlexxIT/WebRTC, home-assistant/core and AlexxIT/go2rtc.

The last versions seen are kept in the body of an issue titled "Upstream versions (state)" (label upstream-state), so
the watch commits nothing. The first run only records the current versions. For each new version it opens an issue
"Upstream: <repo> <version>" (label upstream; never twice for the same title) with the diff, between the previous and
the new version, of the files this repository depends on, then starts the canary workflow with that version.

  python check.py --profile card|call [--dispatch canary.yml] [--dry-run]
Needs GH_TOKEN and GH_REPO (the repository the issues go to).
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "github"))
import issues  # noqa: E402

STATE_TITLE = "Upstream versions (state)"
WEBRTC_FILES = ["custom_components/webrtc/__init__.py", "custom_components/webrtc/utils.py", "custom_components/webrtc/www/webrtc-camera.js"]
PROFILES = {
    # what each repository depends on: files, and directories taken whole
    "card": {
        "AlexxIT/WebRTC": {"input": "webrtc_version", "files": WEBRTC_FILES},
        "home-assistant/core": {"input": "ha_version", "files": ["homeassistant/components/http/auth.py"]},
        "AlexxIT/go2rtc": {"input": "go2rtc_version", "files": []},
    },
    "call": {
        "AlexxIT/WebRTC": {"input": "webrtc_version", "files": WEBRTC_FILES},
        "home-assistant/core": {"input": "ha_version", "files": ["homeassistant/components/http/auth.py"], "dirs": ["homeassistant/auth"]},
        "AlexxIT/go2rtc": {"input": "go2rtc_version", "files": []},
    },
}
BODY_LIMIT = 60000


def api(path: str):
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request("https://api.github.com/" + path, headers=headers), timeout=30) as resp:
        return json.load(resp)


def raw(repo: str, ref: str, path: str) -> list[str]:
    try:
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/{repo}/{ref}/{path}", timeout=30) as resp:
            return resp.read().decode("utf-8", "replace").splitlines(keepends=True)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return []
        raise


def files_in(repo: str, ref: str, directory: str) -> list[str]:
    try:
        items = api(f"repos/{repo}/contents/{directory}?ref={ref}")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return []
        raise
    out = []
    for item in items:
        if item["type"] == "dir":
            out += files_in(repo, ref, item["path"])
        elif item["name"].endswith(".py"):
            out.append(item["path"])
    return out


def diff(repo: str, old: str, new: str, spec: dict) -> str:
    paths = list(spec["files"])
    for d in spec.get("dirs", []):
        paths += sorted(set(files_in(repo, old, d)) | set(files_in(repo, new, d)))
    parts = []
    for path in paths:
        a, b = raw(repo, old, path), raw(repo, new, path)
        if a == b:
            continue
        lines = "".join(difflib.unified_diff(a, b, f"{old}/{path}", f"{new}/{path}"))
        parts.append(f"### `{path}`\n\n```diff\n{lines}```\n")
    return "\n".join(parts) if parts else "_No change in the files this repository depends on._\n"


def load_state() -> tuple[int | None, dict]:
    found = issues.find(STATE_TITLE)
    if not found:
        return None, {}
    body = issues.gh("issue", "view", str(found["number"]), "--json", "body", "-q", ".body")
    m = re.search(r"```json\n(.*?)\n```", body, re.S)
    return found["number"], (json.loads(m.group(1)) if m else {})


def state_body(state: dict) -> str:
    return ("Kept by the Upstream watch workflow: the last stable versions seen. Edit the versions to make it report "
            "again from an older one (see docs/CI.md).\n\n```json\n" + json.dumps(state, indent=2, sort_keys=True) + "\n```\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--dispatch", default="canary.yml")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    watched = PROFILES[args.profile]

    latest = {repo: api(f"repos/{repo}/releases/latest")["tag_name"] for repo in watched}
    print("latest:", latest)
    number, state = load_state()
    if not args.dry_run:
        issues.label("upstream", "1d76db", "New upstream release to check")
        issues.label("upstream-state", "c5def5", "State of the upstream watch")

    changed = {repo: tag for repo, tag in latest.items() if state.get(repo) not in (None, tag)}
    first = {repo: tag for repo, tag in latest.items() if repo not in state}
    for repo, new in changed.items():
        old = state[repo]
        spec = watched[repo]
        title = f"Upstream: {repo} {new}"
        body = (f"New stable release of [{repo}](https://github.com/{repo}/releases/tag/{new}): **{old} -> {new}** "
                f"([compare](https://github.com/{repo}/compare/{old}...{new})).\n\n"
                f"The canary runs against it; if it fails, a `Canary failed` issue follows (and a proposed fix, once).\n\n"
                f"## Changes in the files this repository depends on\n\n{diff(repo, old, new, spec)}")
        if len(body) > BODY_LIMIT:
            body = body[:BODY_LIMIT] + "\n\n_(diff cut: see the compare link)_\n"
        print(f"new: {repo} {old} -> {new}")
        if args.dry_run:
            print(body[:3000])
            continue
        if issues.find(title):
            print(f"  issue already exists: {title}")
        else:
            with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
                f.write(body)
            n = issues.upsert(title, "upstream", f.name)
            print(f"  opened #{n}")
            subprocess.run(["gh", "workflow", "run", args.dispatch, "-f", f"{spec['input']}={new}", "-f", f"upstream_issue={n}",
                            "-f", f"upstream={repo} {new}"], check=True)
            print(f"  canary started with {spec['input']}={new}")
    if first:
        print("recorded without a report (first time seen):", first)
    new_state = {**state, **latest}
    if args.dry_run or new_state == state:
        return
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(state_body(new_state))
    if number is None:
        url = issues.gh("issue", "create", "--title", STATE_TITLE, "--label", "upstream-state", "--body-file", f.name).strip()
        subprocess.run(["gh", "issue", "pin", url], check=False)
    else:
        issues.gh("issue", "edit", str(number), "--body-file", f.name)


if __name__ == "__main__":
    main()
