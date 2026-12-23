#!/usr/bin/env python
"""Learn the AI's weights by playing: one side changes, the other stays as it is.

    uv run --extra train scripts/train.py --side party --out logs/train/one
    uv run --extra train scripts/train.py --out logs/train/one --resume
    uv run --extra train scripts/train.py --out logs/train/one --show

Each round, `cma` proposes a handful of weight tables. Every one plays the same
fights, and `cma` moves towards those that did well. It reads only the order
they finished in, never the numbers. #314.

* **The party is trained to make the cost small and the monsters to make it
  big**, by `selfplay.py`'s prices. A game's cost is divided by the worst that
  party could have run up, so level 10 does not outvote level 1.
* **Fresh seeds every round, and never `selfplay.py`'s.** Learning on the fights
  it is judged on would only show that it remembers them.
* **A weight keeps its sign and is scaled**, up to about 7 times either way. One
  that is 0 today stays 0: those are for reports.
* **Every game is saved**, with who played it, so another price for a loss can be
  tried on the same games. `--loss` is the training price only. An AI is judged
  on the full price, by `selfplay.py`.
* **It can be stopped.** Each round is saved when it ends, and `--resume` carries
  on from the last one.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import multiprocessing
import os
import pickle
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import heavy
import selfplay

#: Training seeds start here. `selfplay.py` multiplies by 100 and stays below.
SEEDS = 10_000_000
#: The furthest a weight may move, as a power of e.
FAR = 2.0


def table(base: dict[str, float], names: list[str], x: Any) -> dict[str, float]:
    return {**base, **{n: base[n] * math.exp(float(v))
                       for n, v in zip(names, x, strict=True)}}


def worth(game: dict, loss: float) -> float:
    """One game's cost as a share of the worst it could have been.

    `loss` is what losing adds. At 1 a lost game is the full price.
    """
    if not game["lost"]:
        return game["cost"] / (game["most"] + 1)
    spent = (game["cost"] - game["parts"]["loss"]) / (game["most"] + 1)
    return spent + loss * (game["cost"] / (game["most"] + 1) - spent)


def split(pairs: list[tuple[int, dict]], loss: float) -> float:
    """Do two halves of a round's fights rank the tables alike? 1 is yes, 0 is luck."""
    halves: list[dict[int, list[float]]] = [{}, {}]
    for who, game in pairs:
        halves[game["seed"] % 2].setdefault(who, []).append(worth(game, loss))
    if len(halves[0]) < 3 or set(halves[0]) != set(halves[1]):
        return float("nan")
    ids = sorted(halves[0])
    a, b = ([statistics.fmean(h[i]) for i in ids] for h in halves)
    if len(set(a)) < 2 or len(set(b)) < 2:
        return float("nan")
    return statistics.correlation(a, b, method="ranked")


def show(folder: Path) -> None:
    rounds = [json.loads(x) for x in (folder / "rounds.jsonl").read_text().splitlines()]
    for r in rounds:
        print(f"round {r['round']:3}: mean {r['mean']:.4f}, best {r['best']:.4f},"
              f" lost {r['lost']:.0%}, step {r['sigma']:.3f}, {r['seconds']:.0f}s")
    print("\nDo two halves of the same fights rank the tables alike? By loss price:")
    games: dict[int, list[tuple[int, dict]]] = {}
    for line in (folder / "games.jsonl").read_text().splitlines():
        g = json.loads(line)
        if "cost" in g:
            games.setdefault(g["round"], []).append((g["who"], g))
    for loss in (0.0, 0.1, 0.25, 0.5, 1.0):
        got = [s for g in games.values() if not math.isnan(s := split(g, loss))]
        if got:
            print(f"  {loss:4.2f}: {statistics.fmean(got):+.2f} over {len(got)} round(s)")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="the run's folder")
    ap.add_argument("--side", choices=("party", "monsters"), default="party")
    ap.add_argument("--rounds", type=int, default=1, help="how many more to play")
    ap.add_argument("--fights", type=int, default=20, help="days per level per table")
    ap.add_argument("--level", type=int, action="append")
    ap.add_argument("--day", type=float, nargs="+", default=[1.0])
    ap.add_argument("--fair", action="store_true", help="`selfplay.py --fair`'s days")
    ap.add_argument("--tables", type=int, default=0, help="tables a round; 0 lets cma say")
    ap.add_argument("--step", type=float, default=0.3)
    ap.add_argument("--loss", type=float, default=1.0)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()
    folder = Path(args.out)
    if args.show:
        show(folder)
        return 0

    # An optional library, so asked for by name: most trees do not have it.
    cma = importlib.import_module("cma")

    saved = folder / "state.pickle"
    if saved.exists() != args.resume:
        raise SystemExit(f"{folder} " + ("has no run to resume" if args.resume else
                                         "already holds a run: --resume, or another --out"))
    base = selfplay._weights("")
    state: dict[str, Any]
    kept: dict[str, Any]
    if args.resume:
        state = pickle.loads(saved.read_bytes())
        # What was asked for the first time decides, or the rounds do not compare.
        kept = state["args"]
        if state["base"] != base:
            raise SystemExit("today's weights have changed since this run began")
    else:
        folder.mkdir(parents=True, exist_ok=True)
        names = sorted(k for k, v in base.items() if v)
        opts: dict[str, Any] = {"seed": 1, "bounds": [-FAR, FAR], "verbose": -9}
        if args.tables:
            opts["popsize"] = args.tables
        kept = {"side": args.side, "fights": args.fights, "loss": args.loss}
        kept["days"] = {level: selfplay.FAIR[level] if args.fair else tuple(args.day)
                        for level in args.level or selfplay.LEVELS}
        state = {"es": cma.CMAEvolutionStrategy([0.0] * len(names), args.step, opts),
                 "names": names, "base": base, "args": kept, "round": 0}
    es, names = state["es"], state["names"]
    days = kept["days"]
    each = kept["fights"] * len(days)
    if args.rounds * es.popsize * kept["fights"] * sum(map(len, days.values())) > heavy.FIGHTS:
        heavy.take("cpu", "train.py " + " ".join(sys.argv[1:]))
    print(f"{kept['side']}: {len(names)} weights, {es.popsize} tables a round,"
          f" {each} day(s) each, {args.jobs} job(s)", flush=True)

    with multiprocessing.get_context("spawn").Pool(args.jobs) as pool:
        for _ in range(args.rounds):
            began, n = time.perf_counter(), state["round"]
            xs = es.ask()
            tables = [table(base, names, x) for x in xs]
            jobs = []
            for i in range(kept["fights"]):
                for level, day in days.items():
                    for t in tables:
                        a, b = (t, base) if kept["side"] == "party" else (base, t)
                        seed = SEEDS + 100 * (n * kept["fights"]) + 100 * i + i % 2
                        jobs.append((level, seed, day, a, b))
            who = [w for _i in range(each) for w in range(len(tables))]
            got = list(zip(who, pool.map(selfplay.tried, jobs, chunksize=1), strict=True))
            broke = [g for _w, g in got if "cost" not in g]
            # A fight that broke for one table is dropped for all, or that table
            # is judged on different fights from the rest.
            bad = {(g["level"], g["seed"]) for g in broke}
            fair = [(w, g) for w, g in got if (g["level"], g["seed"]) not in bad]
            if not fair:
                raise SystemExit("every fight broke:\n" + broke[0]["broke"])
            cost = [statistics.fmean(worth(g, kept["loss"]) for w, g in fair if w == i)
                    for i in range(len(tables))]
            es.tell(xs, cost if kept["side"] == "party" else [-c for c in cost])
            state["round"] = n + 1
            with (folder / "games.jsonl").open("a") as f:
                for w, g in got:
                    f.write(json.dumps({"round": n, "who": w, **g}) + "\n")
            line = {"round": n, "mean": statistics.fmean(cost), "sigma": float(es.sigma),
                    "best": min(cost) if kept["side"] == "party" else max(cost),
                    "lost": statistics.fmean(g["lost"] for _w, g in fair),
                    "seconds": time.perf_counter() - began, "broke": len(broke),
                    "costs": cost, "tables": [list(map(float, x)) for x in xs]}
            with (folder / "rounds.jsonl").open("a") as f:
                f.write(json.dumps(line) + "\n")
            # The middle of where it is looking, and not the luckiest table.
            middle = table(base, names, es.result.xfavorite)
            (folder / "weights.json").write_text(json.dumps(middle, indent=1))
            part = saved.with_suffix(".part")
            part.write_bytes(pickle.dumps(state))
            part.replace(saved)
            print(f"round {n}: mean {line['mean']:.4f}, best {line['best']:.4f}, lost"
                  f" {line['lost']:.0%}, step {line['sigma']:.3f}, {line['seconds']:.0f}s"
                  + (f", {len(broke)} BROKE: {broke[0]['broke'].splitlines()[-1]}"
                     if broke else ""), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
