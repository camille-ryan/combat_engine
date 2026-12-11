"""Audit what the model was GIVEN, not what it said.

Every metric in `beats.py` is computed on the reply. Eleven of them. The
capture mechanism has existed the whole time and `beats.py` said "no
capture beside this log" on twelve consecutive seeds while I read outputs
and theorised. The one time I dumped a full input it overturned a filed
diagnosis.

So this asks only input-side questions.
"""
import json
import re
from collections import Counter
from pathlib import Path

CAP = Path("logs/cap.prompts.jsonl")
rows = [json.loads(line) for line in CAP.read_text().splitlines() if line.strip()]


def user(r: dict) -> str:
    return next((m["content"] for m in r["messages"]
                 if m.get("role") == "user"), "")


def system(r: dict) -> str:
    return next((m["content"] for m in r["messages"]
                 if m.get("role") == "system"), "")


dm = [r for r in rows if r.get("tag") == "dm"]
comp = [r for r in rows if r.get("tag") == "companion"]
print(f"{len(rows)} calls captured: "
      + ", ".join(f"{k} {v}" for k, v in
                  Counter(r.get("tag") for r in rows).most_common()))

print("\n== 1. how big is what we hand over ==")
for tag, rs in (("dm", dm), ("companion", comp)):
    sizes = sorted(len(system(r)) + len(user(r)) for r in rs)
    print(f"  {tag:10} chars  min {sizes[0]:5}  median "
          f"{sizes[len(sizes)//2]:5}  max {sizes[-1]:5}")

print("\n== 2. a companion's `speech` that is a stage direction, IN THE HISTORY ==")
print("   (the shape that made Kestra copy her own narration back)")
bad = 0
for r in comp:
    for name, said in re.findall(r"(\w+) \(your companion\) said: "
                                 r"\w+: \"([^\"]*)\"", user(r)):
        words = said.strip().rstrip(",.").split()
        # a bare name, or a line opening with the speaker's own name
        if not words:
            continue
        if words[0].rstrip(",").lower() == name.lower() or len(words) == 1:
            bad += 1
            print(f"     {name}: {said!r}")
print(f"   {bad} such line(s) handed to a companion as history")

print("\n== 3. is a companion shown the DM narrating ITS OWN action ==")
loop = 0
for r in comp:
    u = user(r)
    me = system(r).split(",")[0].replace("You are ", "").strip()
    got = re.search(r"They answered: (.+?)(?:\n\n|\Z)", u, re.S)
    if got and me and re.search(rf"\b{re.escape(me)}\b", got.group(1)):
        loop += 1
print(f"   {loop} of {len(comp)} companion prompts show that companion its")
print("   own action, narrated in the third person by the DM")

print("\n== 4. the same `knows` line handed over on consecutive beats ==")
print("   (#1801, checked on the INPUT side for the first time)")
seen: dict[str, list[int]] = {}
for n, r in enumerate(dm):
    for line in re.findall(r"May say: ([^\n]+)", user(r)):
        for part in line.split("; "):
            seen.setdefault(part.strip(), []).append(n)
again = {k: v for k, v in seen.items() if len(v) > 1}
print(f"   {len(again)} of {len(seen)} knows lines appear in more than one"
      f" dm prompt")
for k, v in sorted(again.items(), key=lambda kv: -len(kv[1]))[:4]:
    print(f"     x{len(v)} calls {v}  {k[:62]}")

# **CHECK 5 IS BROKEN AND IS KEPT AS A WARNING.** `\b\w+ \w\b` matches
# "is a", "make a", "on a" -- ordinary English -- so it reported 129 and
# then 32 and both are noise. There is NO measurement of PDF garble
# reaching a prompt. Left in, failing loudly, rather than deleted: a
# missing count reads as a clean result.
print("\n== 5. extraction garbage -- THIS CHECK IS BROKEN, see comment ==")
GARBLE = re.compile(r"\b\w+ \w\b(?= )|[a-z]- [a-z]|\bjus t\b|\bscrib- bled\b")
hits = [(r.get("tag"), m.group(0)) for r in rows
        for m in [GARBLE.search(user(r))] if m]
print(f"   {len(hits)} prompt(s) carry a word broken by the PDF extraction")
for tag, bit in hits[:6]:
    print(f"     {tag:10} {bit!r}")

print("\n== 6. what blocks a dm prompt actually carries ==")
BLOCKS = ("WHO IS HERE", "THE PLAYER --", "THE COMPANIONS --",
          "WHAT THEY ASKED ABOUT", "WHAT IS NOW TRUE",
          "WHAT A COMPANION KNOWS", "NOBODY IN THE PARTY SAID",
          "ONE DETAIL", "THE SCENE:")
for b in BLOCKS:
    n = sum(1 for r in dm if b in user(r))
    print(f"   {n:3}/{len(dm)}  {b}")
