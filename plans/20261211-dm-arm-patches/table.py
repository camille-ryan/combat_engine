"""Pool an arm's three seeds and show it against another arm.

**Pooled counts, not a mean of rates.** Each seed asks a different number
of questions -- `covered` was asked 33, 30 and 29 times -- so averaging the
three percentages weights the smallest seed highest. Summing hits over
summed denominators is the rate the arm actually achieved.

The per-seed spread is printed beside it, because that is the only thing
that says whether a difference between arms is a difference at all.

    uv run python table.py base            one arm
    uv run python table.py base step1      and the comparison
"""
import json
import sys
from pathlib import Path

OUT = Path("plans/out")
SEEDS = ("11", "23", "37")
SHOW = ("covered", "echo", "rewrote_player", "idle_named", "ghosts",
        "numbers", "secrets", "spoke_for_another", "repeated_a_line",
        "decided_the_outcome")


def arm(name: str) -> dict:
    got: dict[str, list[tuple[int, int]]] = {}
    lengths = []
    for s in SEEDS:
        p = OUT / f"{name}-{s}.json"
        if not p.exists():
            continue
        d = json.loads(p.read_text())
        counts = d.get("counts") or {}
        for k, v in counts.items():
            if isinstance(v, dict) and "hits" in v:
                got.setdefault(k, []).append(
                    (int(v.get("hits") or 0), int(v.get("asked") or 0)))
        if d.get("length_mean"):
            lengths.append(round(d["length_mean"]))
    return {"name": name, "counts": got, "lengths": lengths}


def rate(pairs: list[tuple[int, int]]) -> tuple[int, int, float]:
    h = sum(a for a, _ in pairs)
    n = sum(b for _, b in pairs)
    return h, n, (h / n if n else float("nan"))


def show(a: dict, b: dict | None) -> None:
    head = f"{'metric':20} {'hits':>5} {'asked':>6} {'rate':>7} {'per-seed':>22}"
    if b:
        head += f"   | {b['name']:>12} {'rate':>7}   delta"
    print(head)
    for k in SHOW:
        if k not in a["counts"]:
            continue
        h, n, r = rate(a["counts"][k])
        each = " ".join(
            f"{(x / y * 100 if y else 0):.0f}%" for x, y in a["counts"][k])
        line = f"{k:20} {h:5} {n:6} {r:6.1%}   {each:>20}"
        if b and k in b["counts"]:
            h2, n2, r2 = rate(b["counts"][k])
            # **The spread is the yardstick, not zero.** A delta smaller
            # than the baseline's own seed-to-seed range is not a result.
            lo = min(x / y if y else 0 for x, y in a["counts"][k])
            hi = max(x / y if y else 0 for x, y in a["counts"][k])
            verdict = ("within the baseline spread"
                       if lo <= r2 <= hi else "OUTSIDE the spread")
            line += f"   | {h2:5}/{n2:<6} {r2:6.1%}   {verdict}"
        print(line)
    if a["lengths"]:
        print(f"\n  reply length, {a['name']}: {a['lengths']}")
    if b and b["lengths"]:
        print(f"  reply length, {b['name']}: {b['lengths']}")


def main() -> int:
    one = arm(sys.argv[1])
    two = arm(sys.argv[2]) if len(sys.argv) > 2 else None
    n = len([s for s in SEEDS if (OUT / f"{sys.argv[1]}-{s}.json").exists()])
    print(f"=== {sys.argv[1]}, {n} seed(s) pooled\n")
    show(one, two)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
