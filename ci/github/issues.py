"""Small issue helpers on top of the gh CLI (GH_TOKEN and GH_REPO come from the workflow).

  issues.py label NAME COLOR DESCRIPTION        create or update a label
  issues.py find TITLE                          print the number of the issue with exactly this title (any state)
  issues.py upsert TITLE LABEL BODY_FILE        open issue with that title gets a comment; else a new issue. Prints its number
  issues.py has-label NUMBER LABEL              exit 0 if the issue has the label
  issues.py add-label NUMBER LABEL
"""

from __future__ import annotations

import json
import subprocess
import sys


def gh(*args: str, input_text: str | None = None) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, input=input_text).stdout


def find(title: str, state: str = "all") -> dict | None:
    out = gh("issue", "list", "--state", state, "--limit", "100", "--search", f'in:title "{title}"', "--json", "number,title,state")
    return next((i for i in json.loads(out) if i["title"] == title), None)


def label(name: str, color: str, description: str) -> None:
    gh("label", "create", name, "--color", color, "--description", description, "--force")


def upsert(title: str, label_name: str, body_file: str) -> int:
    body = open(body_file).read()
    existing = find(title, "open")
    if existing:
        gh("issue", "comment", str(existing["number"]), "--body-file", "-", input_text=body)
        return existing["number"]
    url = gh("issue", "create", "--title", title, "--label", label_name, "--body-file", "-", input_text=body).strip()
    return int(url.rstrip("/").split("/")[-1])


def has_label(number: str, name: str) -> bool:
    out = gh("issue", "view", number, "--json", "labels")
    return any(lab["name"] == name for lab in json.loads(out)["labels"])


def main() -> None:
    cmd, *args = sys.argv[1:]
    if cmd == "label":
        label(*args)
    elif cmd == "find":
        found = find(args[0])
        if found:
            print(found["number"])
    elif cmd == "upsert":
        print(upsert(*args))
    elif cmd == "has-label":
        sys.exit(0 if has_label(*args) else 1)
    elif cmd == "add-label":
        gh("issue", "edit", args[0], "--add-label", args[1])
    else:
        raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
