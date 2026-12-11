"""Did a margin reach the player as a token? `#1806`, over an arm's captures.

The baseline printed `[barely]` verbatim in 1 of the 19 prompts that carried
a margin. After Step C there is nothing bracketed to print, so this should
be 0 by construction -- and a phrase quoted verbatim is a sentence, not a
leak, which is the whole point of the change.
"""
import json
import re
import sys
from pathlib import Path

TOKEN = re.compile(r"[\[(](barely|clearly|nowhere near)[\])]", re.I)
total = hits = carried = 0
for p in sorted(Path("logs").glob(f"{sys.argv[1]}-*.prompts.jsonl")):
    for line in p.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("tag") != "dm":
            continue
        user = next((m["content"] for m in row.get("messages") or ()
                     if m.get("role") == "user"), "")
        reply = str(row.get("reply", ""))
        total += 1
        # a prompt "carried a margin" if any closed-set word is in it
        if re.search(r"\b(barely|clearly|nowhere near|close thing|"
                     r"never in doubt|not close)\b", user, re.I):
            carried += 1
        got = TOKEN.search(reply)
        if got:
            hits += 1
            print(f"  LEAK {p.name}: {got.group(0)!r}")
print(f"{sys.argv[1]}: margin printed as a token in {hits} of {total} dm "
      f"replies ({carried} prompts carried a margin)")
