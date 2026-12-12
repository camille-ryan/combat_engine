"""Can the 66M head catch a paraphrased restatement the shingle misses?

`#1801`'s deterministic cooldown fired 3 times in 74 because it needs six
consecutive words and the DM paraphrases. The question it actually wants
asked is *"did the previous reply already convey this line"* -- which is
`#1798`'s `conveyed` output, unchanged and untrained, pointed at a
different pair.

Scored against the enum judge, which is the incumbent for exactly this
question and is what `#1798`'s real-set labels came from.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, "scripts")
sys.path.insert(0, "src")
sys.path.insert(0, "data/governor")
from serve import load, score

import beats

model, tok = load()
role = beats.judge_role("", "")
bad = beats.judge_controls(role)
if bad:
    sys.exit("judge controls FAILED -- withheld")
print(f"judge {role.model}, controls passed\n")

pairs = []
for p in sorted(Path("logs").glob("stepE-*.prompts.jsonl")):
    rows = [json.loads(line) for line in p.read_text().splitlines()
            if line.strip()]
    dm = [r for r in rows if r.get("tag") == "dm"]
    prev = ""
    for r in dm:
        u = next((m["content"] for m in r["messages"]
                  if m.get("role") == "user"), "")
        if prev:
            for block in re.findall(r"May say: ([^\n]+)", u):
                for one in block.split("; "):
                    k = one.strip()
                    if k:
                        pairs.append((k, prev))
        prev = str(r.get("reply", ""))

# dedupe, and keep it affordable: the judge is ~1s a pair
seen, use = set(), []
for k, prev in pairs:
    key = (k, prev[:120])
    if key not in seen:
        seen.add(key)
        use.append((k, prev))
use = use[:120]
print(f"{len(use)} distinct (knows line, previous reply) pairs\n")

t = time.perf_counter()
head = [score(model, tok, k, prev)["conveyed"] for k, prev in use]
head_ms = (time.perf_counter() - t) / len(use) * 1000
shingle = [beats.quotes(k, prev) for k, prev in use]
t = time.perf_counter()
judged = [beats.judged(role, k, prev) for k, prev in use]
judge_ms = (time.perf_counter() - t) / len(use) * 1000

truth = [bool(j) for j in judged]
print(f"the judge says the previous reply already conveyed it: "
      f"{sum(truth)} of {len(truth)}\n")
print(f"{'detector':16} {'caught':>7} {'missed':>7} {'false+':>7} {'ms':>8}")
for name, got, ms in (("6-word shingle", shingle, 0.0),
                      ("66M head >0.5", [h >= 0.5 for h in head], head_ms),
                      ("66M head >0.2", [h >= 0.2 for h in head], head_ms),
                      ("66M head >0.1", [h >= 0.1 for h in head], head_ms)):
    tp = sum(1 for g, t_ in zip(got, truth, strict=True) if g and t_)
    fn = sum(1 for g, t_ in zip(got, truth, strict=True) if not g and t_)
    fp = sum(1 for g, t_ in zip(got, truth, strict=True) if g and not t_)
    print(f"{name:16} {tp:7} {fn:7} {fp:7} {ms:8.1f}")
print(f"{'enum judge':16} {sum(truth):7} {0:7} {0:7} {judge_ms:8.1f}"
      "   (it IS the truth here, so its row is definitional)")
