"""A pairing code and a sealed package for trying the app without Home Assistant, against a plain go2rtc.

The app joins wsUrl = <ha> + <ws path>; go2rtc's own /api/ws ignores the authSig the real path carries, so:

  python3 scripts/make_test_package.py --ha http://10.0.2.2:1984 --ws "/api/ws?src=test" [--ring]
  adb shell am start -n es.cmos486.wiboxcall/.CallActivity --es debug_pair "<line 1>" --es blob "<line 2>"

(debug_pair only works in debug builds). Quick options, poll, answered and the snapshot need Home Assistant: with no
"app" webhook they are simply not used.
"""

import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from custom_components.wibox_intercom_call.crypto import new_phone, pairing_code, seal  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ha", required=True, help="base address the app talks to (http:// or https://)")
    parser.add_argument("--ws", default="/api/ws?src=test", help="signalling path")
    parser.add_argument("--name", default="Test")
    parser.add_argument("--ring", action="store_true", help="ring first, as a real call does")
    args = parser.parse_args()
    phone, key = new_phone()
    now = int(time.time())
    package = {
        "v": 1, "doorbell": "test", "name": args.name, "issued": now, "ring": args.ring, "ringId": "",
        "webrtc": {"ws": args.ws, "exp": now + 300, "ice": []},
        "buttons": [{"id": 1, "label": "Abrir puerta", "icon": "door", "hold": True}],
        "ha": args.ha, "app": "", "frigate": None,
    }
    print(pairing_code(phone, key))
    print(seal(phone, key, json.dumps(package).encode()))


if __name__ == "__main__":
    main()
