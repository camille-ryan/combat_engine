"""Knows-line usage and repetition, from the captures of one arm.

Four numbers, because fixing repetition by removing delivery is the trap
`#1801`'s two withdrawn arms both fell into:

    offers      how much went over
    used        distinct lines the DM actually said
    repeats     sayings of a line it had already said
    back-to-back  of those, on CONSECUTIVE beats -- what a player notices
"""
import itertools
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, "scripts")
sys.path.insert(0, "src")
import beats

for arm in sys.argv[1:]:
    offers = used = repeats = consec = 0
    for p in sorted(Path("logs").glob(f"{arm}-*.prompts.jsonl")):
        rows = [json.loads(line) for line in p.read_text().splitlines()
                if line.strip()]
        dm = [r for r in rows if r.get("tag") == "dm"]
        by = defaultdict(list)
        for r in dm:
            by[(r.get("supplied") or {}).get("scene", "?")].append(r)
        for _scene, rs in by.items():
            said_at = defaultdict(list)
            for i, r in enumerate(rs):
                u = next((m["content"] for m in r["messages"]
                          if m.get("role") == "user"), "")
                reply = str(r.get("reply", ""))
                for block in re.findall(r"May say: ([^\n]+)", u):
                    for one in block.split("; "):
                        k = one.strip()
                        if not k:
                            continue
                        offers += 1
                        if beats.quotes(k, reply):
                            said_at[k].append(i)
            used += len(said_at)
            for _k, at in said_at.items():
                repeats += max(0, len(at) - 1)
                consec += sum(1 for a, b in itertools.pairwise(at) if b == a + 1)
    print(f"  {arm:10} offers {offers:4}  used {used:3}  "
          f"repeats {repeats:3}  back-to-back {consec:3}")

print("\n  stepE is the same code WITHOUT the cooldown, same bank, same seeds.")
