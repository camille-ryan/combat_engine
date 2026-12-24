#!/usr/bin/env python
"""Restart the running game, unless a player says not now. #2025.

    uv run scripts/restart.py --why "a new hero page"
    uv run scripts/restart.py --why "..." --port 8771

Put the new code in the server's folder first: it starts whatever is there.

Every open page shows the reason and counts down a minute. With no page open it
does not wait. Says which it was, and exits 0 when the game restarted, 3 when
somebody said not now, 1 when something went wrong.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

SAID = {"now": "The player said to restart now.",
        "time": "Nobody answered, and the time ran out.",
        "nobody": "No page was open, so it did not wait."}
#: How long a server may take to come back before that is a fault.
BACK = 90


def call(base: str, body: dict | None = None) -> dict:
    asked = urllib.request.Request(
        f"{base}/api/restart", method="POST" if body else "GET",
        data=json.dumps(body).encode() if body else None,
        headers={"content-type": "application/json", "x-combat-engine": "restart"})
    # A server in the middle of a long turn still answers, late.
    with urllib.request.urlopen(asked, timeout=60) as got:
        return json.load(got)


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--why", required=True, help="a few words the player will read")
    args.add_argument("--port", type=int, default=8765)
    args.add_argument("--wait", type=float, default=60, help="seconds to count down")
    said = args.parse_args()
    base = f"http://127.0.0.1:{said.port}"
    try:
        state = call(base, {"why": said.why, "wait": said.wait})
    except urllib.error.HTTPError as no:
        if no.code in (404, 405):
            print("This game is older than the restart bar. Restart it by hand this once.")
        else:
            print(f"Not restarted: {json.load(no).get('detail', no)}")
        return 1
    except OSError as no:
        print(f"No game is running at {base}: {no}")
        return 1
    boot, mine = state["boot"], state["asked"]["id"]
    print(f"Asked. Up to {state['asked']['left']:.0f} seconds.", flush=True)
    told, until = "", time.monotonic() + said.wait + BACK
    while time.monotonic() < until:
        try:
            state = call(base)
        except (OSError, ValueError):
            time.sleep(0.3)
            continue
        if state["boot"] != boot:
            print(f"Restarted. {told}".strip())
            return 0
        asked = state["asked"]
        if asked and asked["id"] == mine and asked["said"]:
            if asked["said"] == "no":
                print("Not restarted: the player said not now.")
                return 3
            told = SAID[asked["said"]]
        time.sleep(0.3)
    print(f"The game has not come back. {told} Look at what it printed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
