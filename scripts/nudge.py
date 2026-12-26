#!/usr/bin/env python
"""Which of the heroes' settings are wrong? Whole days with the settings nudged. #1883.

    uv run --extra train scripts/nudge.py --out logs/nudge.jsonl --jobs 10
    uv run --extra train scripts/nudge.py --out logs/nudge.jsonl --read

A night in three steps, each only if the one before allows it: a mistake put in on
purpose, all settings at once, and the ones that went on against today's AI. The plan
and its pass marks are `plans/20261225-nudge-the-settings.md`; nothing here adds days.

`--night half` is a night of its own, one step: the four settings that went on, moved half
as far, against today's AI. `plans/20261226-half-a-step-then-the-moment.md`.

**A pair is the same day played twice from the same start.** In step 2 every setting is
drawn at half or at double, and the second day has each the other way round. So one pair
says something about all of them.

It can be stopped: a pair already played is not played again.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import multiprocessing
import random
import sys
import time
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import heavy
import selfplay

#: The settings, chosen by how many choices they change and before any score was seen.
SETTINGS = ("is_power", "hp_swing", "is_charge", "healing_given", "is_action_point",
            "reach_gained", "threat_conceded", "reserve_cost")
#: Drawn like the others and used by nothing, so what is found for it is luck.
NOTHING = "nothing at all"
#: The mistake put in on purpose: ending the turn is worth nearly an attack.
MISTAKE = {"is_end": 5.0}
#: What went on in the settings night, and which way.
WENT_ON = {"is_power": 1, "hp_swing": 1, "is_charge": -1, "threat_conceded": 1}
SEEDS = {1: 69_000_000, 2: 70_000_000, 3: 74_000_000, 4: 76_000_000}
#: Pairs a level for each step of a night.
NIGHTS = {"settings": {1: 134, 2: 1267, 3: 800}, "half": {4: 1200}}
#: Those of the night that is played or read.
PAIRS = dict(NIGHTS["settings"])
#: More broken pairs than this, of 100, and the night stops.
BROKEN = 1.0
#: How far the setting that does nothing may be off, in errors: luck does it 1 time in 100.
LUCK = 2.58

Job = tuple[int, int, int, dict[str, float], dict[str, float], dict[str, int]]


def draws(level: int, seed: int) -> dict[str, int]:
    """Double (1) or half (-1) for every setting, on the first day of the pair."""
    rng = random.Random(f"{seed}:{level}:nudge")
    return {k: rng.choice((-1, 1)) for k in (*SETTINGS, NOTHING)}


def nudged(draw: dict[str, int], way: int) -> dict[str, float]:
    today = selfplay._weights("")
    return {k: today[k] * 2.0 ** (way * draw[k]) for k in SETTINGS}


def halfway() -> dict[str, float]:
    """Half of a doubling, or of a halving, for the four that went on."""
    today = selfplay._weights("")
    return {k: today[k] * 2.0 ** (way / 2) for k, way in WENT_ON.items()}


def first(step: int, draw: dict[str, int], better: dict[str, float]) -> dict[str, float]:
    """What the first day of a pair changes. Nothing found in step 2 is today's AI."""
    if step == 1:
        return MISTAKE
    if step == 2:
        return nudged(draw, 1)
    if step == 4:
        return halfway()
    today = selfplay._weights("")
    return better or {k: today[k] for k in SETTINGS}


def day(level: int, seed: int, changes: dict[str, float]) -> dict:
    """One day, today's monsters, and what the heroes brought to each fight."""
    import prices
    from combat_engine.engine.components import Ident

    had: list[dict] = []

    def before(world: Any, n: int) -> None:
        heroes = [e for e, who in sorted(world.each(Ident), key=lambda one: one[0])
                  if who.ref.startswith("c:")]
        had.append(prices.supplies(world, heroes))

    today = selfplay._weights("")
    unknown = set(changes) - set(today)
    if unknown:
        raise KeyError(f"the AI has no setting called {sorted(unknown)}")
    got = selfplay.play((level, seed, selfplay.FAIR[level], {**today, **changes}, today),
                        before=before)
    dead = round(got["parts"]["deaths"] / selfplay.DEATH)
    thought = got["turns"]["party"]
    return {"score": 0.0 if got["lost"] else 100 * 0.5 ** dead, "lost": got["lost"],
            "dead": dead, "stalled": got["stalled"], "rounds": got["rounds"],
            "turn": sum(thought) / max(1, len(thought)), "had": had}


def pair(job: Job) -> dict:
    step, level, seed, one, two, draw = job
    row = {"step": step, "level": level, "seed": seed, "one": one, "two": two, "draw": draw}
    began = time.perf_counter()
    try:
        row["days"] = [day(level, seed, one), day(level, seed, two)]
    except Exception:
        row["broke"] = traceback.format_exc()[-1500:]
    return {**row, "seconds": round(time.perf_counter() - began, 1)}


# -- reading ------------------------------------------------------------------


def _apart(rows: list[dict]) -> Any:
    np = importlib.import_module("numpy")
    return np.array([r["days"][0]["score"] - r["days"][1]["score"] for r in rows])


def _luck(z: float) -> float:
    """How often luck alone is this far off, either way."""
    return math.erfc(abs(z) / 2**0.5)


def fit(rows: list[dict]) -> dict[str, tuple[float, float]]:
    """For each setting, double less half in points of day score, and its error."""
    np = importlib.import_module("numpy")
    names = (*SETTINGS, NOTHING)
    x, y = np.array([[r["draw"][k] for k in names] for r in rows], float), _apart(rows)
    inside = np.linalg.inv(x.T @ x)
    found = inside @ x.T @ y
    noise = (y - x @ found).std(ddof=len(names))
    return {k: (float(f), float(noise * s))
            for k, f, s in zip(names, found, np.sqrt(np.diag(inside)), strict=True)}


def going_on(found: dict[str, tuple[float, float]]) -> dict[str, int]:
    """Who goes on, and which way: Holm's rule, 5 in 100 for all of them together."""
    odds = sorted((_luck(found[k][0] / found[k][1]), k) for k in SETTINGS)
    out: dict[str, int] = {}
    for n, (p, k) in enumerate(odds):
        if p >= 0.05 / (len(SETTINGS) - n):
            break
        out[k] = 1 if found[k][0] > 0 else -1
    return out


def _range(y: Any) -> tuple[float, float]:
    return float(y.mean()), float(1.96 * y.std(ddof=1) / len(y) ** 0.5)


def ends(rows: list[dict]) -> dict[str, float]:
    """The better side of every setting that goes on, as the AI's own numbers."""
    today = selfplay._weights("")
    return {k: today[k] * 2.0**way for k, way in going_on(fit(rows)).items()}


def whole(rows: list[dict], step: int) -> list[dict]:
    """The pairs of a step that count, or nothing while some are still to play."""
    some = [r for r in rows if r["step"] == step]
    if len(some) < PAIRS[step] * len(selfplay.LEVELS):
        return []
    return [r for r in some if "broke" not in r]


def show(rows: list[dict]) -> None:
    for step in PAIRS:
        some = [r for r in rows if r["step"] == step]
        broke = sum("broke" in r for r in some)
        print(f"step {step}: {len(some)} of {PAIRS[step] * len(selfplay.LEVELS)} pairs,"
              f" {broke} broke")
        good = whole(rows, step)
        if not good:
            print("  not all played, so nothing is read")
            return
        if step == 2:
            found = fit(good)
            on = going_on(found)
            print("  points of day score    double less half        over today at best")
            for k, (f, e) in found.items():
                print(f"  {k:18} {f:+6.2f} +/- {1.96 * e:.2f}      about {abs(f) / 2:.2f}"
                      f"   {'goes on, ' + ('double' if on[k] > 0 else 'half') if k in on else ''}")
            f, e = found[NOTHING]
            print("  the setting that does nothing:",
                  "within luck" if abs(f) <= LUCK * e else "**NOT within luck**")
            continue
        mid, off = _range(_apart(good))
        what = "the mistake less today's" if step == 1 else "the new settings less today's"
        print(f"  {what}: {mid:+.2f} +/- {off:.2f} points")
        for lv in selfplay.LEVELS:
            m, o = _range(_apart([r for r in good if r["level"] == lv]))
            print(f"    level {lv}: {m:+.2f} +/- {o:.2f}")
        for n, name in enumerate(("changed", "today")):
            days = [r["days"][n] for r in good]
            print(f"    {name:8} lost {100 * sum(d['lost'] for d in days) / len(days):.1f} of"
                  f" 100, dead {sum(d['dead'] for d in days) / len(days):.2f} a day, at the round"
                  f" limit {sum(d['stalled'] for d in days)}, seconds a turn"
                  f" {sum(d['turn'] for d in days) / len(days):.3f}")
        if step >= 3:
            print("  **better**" if mid - off > 0 else "  **not shown to be better**")


def stops(rows: list[dict], step: int) -> str:
    """Why the night ends after `step`, or nothing."""
    some = [r for r in rows if r["step"] == step]
    broke = 100 * sum("broke" in r for r in some) / max(1, len(some))
    if broke > BROKEN:
        return f"{broke:.1f} of 100 pairs broke"
    good = whole(rows, step)
    if step == 1:
        mid, off = _range(_apart(good))
        return "" if mid + off < 0 else "the mistake put in on purpose was not seen"
    if step == 2:
        found = fit(good)
        if abs(found[NOTHING][0]) > LUCK * found[NOTHING][1]:
            return "the setting that does nothing came out as something"
        return "" if going_on(found) else "no setting is off by more than luck"
    return ""


def load(path: Path) -> list[dict]:
    """The pairs played. A line cut short by a stop is played again."""
    rows = []
    for line in path.read_text().splitlines() if path.exists() else ():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--out", required=True, type=Path, help="the pairs, one a line")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--read", action="store_true")
    ap.add_argument("--trial", type=int, default=0, metavar="N",
                    help="only N pairs of each step a level, from other seeds, no scores shown")
    ap.add_argument("--night", choices=NIGHTS, default="settings", help="which night")
    args = ap.parse_args()
    PAIRS.clear()
    PAIRS.update(NIGHTS[args.night])
    rows = load(args.out)
    if args.read:
        show(rows)
        return 0
    if args.jobs > 1:
        heavy.take("cpu", "nudge.py " + " ".join(sys.argv[1:]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists() and not args.out.read_bytes().endswith(b"\n"):
        with args.out.open("a") as f:
            f.write("\n")
    pool = multiprocessing.get_context("spawn").Pool(args.jobs, maxtasksperchild=8)
    with pool, args.out.open("a") as f:
        for step in PAIRS:
            better: dict[str, float] = {}
            if step == 3 and not args.trial:
                better = ends([r for r in rows if r["step"] == 2 and "broke" not in r])
                print("goes on:", better, flush=True)
            done = {(r["level"], r["seed"]) for r in rows if r["step"] == step}
            jobs: list[Job] = []
            for n in range(args.trial or PAIRS[step]):
                for level in selfplay.LEVELS:
                    seed = SEEDS[step] + 100 * n + (900_000 if args.trial else 0)
                    if (level, seed) in done:
                        continue
                    draw = draws(level, seed) if step == 2 else {}
                    jobs.append((step, level, seed, first(step, draw, better),
                                 nudged(draw, -1) if step == 2 else {}, draw))
            print(time.strftime("%H:%M"), f"step {step}: {len(jobs)} pairs to play", flush=True)
            for n, row in enumerate(pool.imap_unordered(pair, jobs), 1):
                rows.append(row)
                f.write(json.dumps(row) + "\n")
                f.flush()
                if "broke" in row or n % 50 == 0 or args.trial:
                    print(time.strftime("%H:%M"), n, "of", len(jobs), row["level"], row["seed"],
                          row["seconds"], row.get("broke", "")[-300:], flush=True)
            if not args.trial and (why := stops(rows, step)):
                print(f"STOPPED after step {step}: {why}", flush=True)
                return 0
    print("ALL STEPS PLAYED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
