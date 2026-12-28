#!/usr/bin/env python
"""One choice, played on many times each way: which left the party better off? #1883.

    uv run scripts/choices.py --out logs/c.jsonl --moments 8 --plays 140 40 --jobs 10
    uv run scripts/choices.py --out logs/c.jsonl --read --prices logs/prices.jsonl

A moment is the start of a wizard's turn where standing back is a real choice: today's
AI would end within reach of a foe, and a square that fewer foes can reach is within its
move, with somebody to attack from there. One moment from a day, drawn by chance from one
fight of it: the first in one day, the second in the next, and so on.

* **a**: what today's AI does.
* **b**: to the safest square first, no more steps this turn, and the AI does the rest.
* **c**: nothing at all this turn. A mistake put in on purpose.

After that turn today's AI plays both sides to the end of the fight. The days are those of
`prices.py`, and its model says what the party is then worth. A lost fight is 0, and after
the last one it is the day's own score. The plan is `plans/20261225-one-choice-on-the-side.md`.

A restart carries on from the file.
"""

from __future__ import annotations

import argparse
import importlib
import json
import multiprocessing
import os
import random
import signal
import sys
import time
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import heavy
import prices
import selfplay

SEEDS = 51_000_000
WAYS = ("a", "b", "c")
FIGHTS = 3
#: Seconds one play may take before it is called broken.
LONGEST = 600
STEPS = ("move", "run", "shift", "teleport", "charge")
#: A moment is played on in so many parts, and a restart loses no more than a part.
PARTS = 2
#: Spread, in points, under which a moment has nothing left to decide.
QUIET = 1.0
#: Shuffles for the odds that chance alone does as well.
AGAIN = 10_000


def _late(*_: Any) -> None:
    raise TimeoutError(f"still playing after {LONGEST}s")


def _heroes(world: Any) -> dict[int, str]:
    from combat_engine.engine.components import Ident

    return {e: who.ref for e, who in sorted(world.each(Ident), key=lambda one: one[0])
            if who.ref.startswith("c:")}


class Reach:
    """Where each foe could stand after one move, and how far it hits from there."""

    def __init__(self, world: Any, me: int) -> None:
        from combat_engine.engine.query import speed, squares
        from combat_engine.policy import _reach_of
        from combat_engine.policy import doctrine as D

        self.foes = []
        for foe in D.foes(world, me):
            if world.get(foe, _side()) is None:
                continue
            stands = set(squares(world, foe)) | set(
                world.reachable_squares(foe, speed(world, foe)))
            self.foes.append((frozenset(stands), max(1, _reach_of(world, foe))))

    def hit_at(self, square: Any) -> int:
        """How many foes could be beside `square` next turn and hit it."""
        from combat_engine.engine.grid import distance

        return sum(any(distance(s, square) <= reach for s in stands)
                   for stands, reach in self.foes)


def _side() -> Any:
    from combat_engine.engine.components import Side

    return Side


def _attacks_from(world: Any, me: int, square: Any) -> bool:
    from combat_engine.engine.components import Powers
    from combat_engine.policy import doctrine as D
    from combat_engine.policy import threat as T

    known = world.need(me, Powers)
    return any(known.available(ref) and D._in_area(world, me, square, ref)
               and T.row_damage(world, me, ref) > 0 for ref in T.swings(world, me))


def safest(world: Any, encounter: Any, me: int) -> tuple[int, Any, Any] | None:
    """How many foes could hit there or on the way, the square, and the step to it."""
    from combat_engine.engine.actions import legal
    from combat_engine.engine.components import Position
    from combat_engine.policy import doctrine as D

    here = world.need(me, Position).square
    reach = Reach(world, me)
    offers = [(here, None, 0, 0)]
    for step in legal(world, encounter, me):
        if step.kind in ("move", "shift") and step.available and step.dest is not None:
            swings = 0 if step.kind == "shift" else len(
                D.provokers(world, me, step))
            offers.append((step.dest, step, swings, len(step.path)))
    good = [(reach.hit_at(to) + swings, walk, to, step.kind if step else "", step)
            for to, step, swings, walk in offers if _attacks_from(world, me, to)]
    if not good:
        return None
    n, _, to, _, step = min(good, key=lambda one: one[:4])
    return n, to, step


class Day:
    """One day. With no `stop` it lists the moments; with one, it plays on from there."""

    def __init__(self, level: int, seed: int, stop: dict | None = None,
                 plays: tuple[int, int] = (0, 0), part: int = 0) -> None:
        self.level, self.seed, self.stop = level, seed, stop
        self.plays, self.part = plays, part
        self.fight = self.turn = 0
        self.world: Any = None
        self.found: list[dict] = []
        self.got: dict[str, list[dict]] = {}
        self.child: dict[str, Any] | None = None

    def run(self) -> None:
        import combat_engine.policy
        import combat_engine.policy.doctrine

        today: Any = combat_engine.policy
        mind: Any = combat_engine.policy.doctrine.DoctrinePolicy
        act, turn = mind.act, today.take_turn

        def acted(policy: Any, world: Any, encounter: Any, actor: int, options: Any) -> Any:
            child = self.child
            if child is None or child["over"] or actor != child["actor"]:
                return act(policy, world, encounter, actor, options)
            if child["way"] == "c":
                return next(a for a in options if a.kind == "end")
            if child["way"] == "b":
                if child["step"] is not None:
                    step, child["step"] = child["step"], None
                    return next(a for a in options if (a.kind, a.dest) == step)
                options = [a for a in options if a.kind not in STEPS]
            return act(policy, world, encounter, actor, options)

        def turned(world: Any, encounter: Any, actor: int, policy: Any, **kw: Any) -> None:
            if self.child is None and _heroes(world).get(actor) == "c:wizard":
                self.look(world, encounter, actor, policy, turn)
            turn(world, encounter, actor, policy, **kw)
            child = self.child
            if child is not None and not child["over"]:
                from combat_engine.engine.components import Health, Position

                child["over"] = True
                at, up = world.get(actor, Position), world.need(actor, Health).hp > 0
                child["at"] = list(at.square) if at and up else None
                if child["way"] == "?":
                    self.send({"at": child["at"]})

        def before(world: Any, n: int) -> None:
            heroes = _heroes(world)
            if self.child is not None:
                # The next fight begins: what does the party bring to it?
                self.send({"left": FIGHTS + 1 - n, **self.lines(),
                           **prices.supplies(world, list(heroes))})
            self.fight, self.world = n, world

        mind.act, today.take_turn = acted, turned
        base = selfplay._weights("")
        try:
            day = selfplay.play((self.level, self.seed, selfplay.FAIR[self.level],
                                 base, base), before=before)
        except Exception:
            # A play that broke must not carry on as if it were the whole day.
            if self.child is not None:
                self.send({"broke": traceback.format_exc()[-1500:]})
            raise
        finally:
            mind.act, today.take_turn = act, turn
        if self.child is not None:
            dead = round(day["parts"]["deaths"] / selfplay.DEATH)
            self.send({"score": 0.0 if day["lost"] else 0.5 ** dead, "lost": day["lost"],
                       "stalled": day["stalled"], **self.lines()})

    def look(self, world: Any, encounter: Any, me: int, policy: Any, turn: Any) -> None:
        """A wizard's turn begins. Is it a moment, and is it the one to stop at?"""
        from combat_engine.engine.components import Position

        self.turn += 1
        if self.stop is not None and self.turn != self.stop["turn"]:
            return
        safe = safest(world, encounter, me)
        if safe is None:
            return
        n, to, step = safe
        reach = Reach(world, me)
        ends = self.branch(world, me, "?", 0, None)
        if ends is None:
            return      # the child: it plays this turn and says where it ended
        if "broke" in ends:
            raise RuntimeError(ends["broke"])
        if ends["at"] is None or reach.hit_at(tuple(ends["at"])) <= n:
            return
        moment = {"turn": self.turn, "fight": self.fight, "round": world.round,
                  "from": list(world.need(me, Position).square), "a": list(ends["at"]),
                  "a hit by": reach.hit_at(tuple(ends["at"])), "b": list(to),
                  "b hit by": n, "step": step.kind if step else ""}
        if self.stop is None:
            self.found.append(moment)
            return
        if self.stop != moment:
            raise RuntimeError(f"not the same day: {moment} for {self.stop}")
        self.got = {way: [] for way in WAYS}
        many, few = self.plays
        for i in range(many):
            for way in WAYS:
                if i % PARTS != self.part or (way == "c" and i >= few):
                    continue
                played = self.branch(world, me, way, i,
                                     (step.kind, step.dest) if step else None)
                if played is None:
                    return
                self.got[way].append(played)

    def branch(self, world: Any, me: int, way: str, i: int, step: Any) -> dict | None:
        """In the parent, what the play came to. In the child, None."""
        out, into = os.pipe()
        pid = os.fork()
        if pid:
            os.close(into)
            with os.fdopen(out) as f:
                text = f.read()
            _, status = os.waitpid(pid, 0)
            return json.loads(text) if text else {"broke": f"stopped with {status}"}
        os.close(out)
        signal.signal(signal.SIGALRM, _late)
        signal.alarm(LONGEST)
        from combat_engine.engine.events import Died, Dropped, PowerUsed
        from combat_engine.policy.doctrine import _is_attack

        if way != "?":
            world.rng._r = random.Random(f"{self.seed}/{self.turn}/{i}")
        self.child = {"into": into, "actor": me, "way": way, "step": step, "over": False,
                      "fell": 0, "died": 0, "at": None, "blows": 0, "from": world.round,
                      "world": world, "heroes": _heroes(world)}
        child = self.child

        def fell(ev: Any) -> None:
            child["fell"] += ev.actor == me

        def died(ev: Any) -> None:
            child["died"] += ev.actor in child["heroes"]

        def used(ev: Any) -> None:
            child["blows"] += ev.actor == me and not child["over"] and _is_attack(ev.power)

        world.bus.on(PowerUsed, used)
        world.bus.on(Dropped, fell)
        world.bus.on(Died, died)
        return None

    def lines(self) -> dict:
        assert self.child is not None
        return {**{k: self.child[k] for k in ("fell", "died", "at", "blows")},
                "rounds": self.child["world"].round - self.child["from"]}

    def send(self, what: dict) -> None:
        """Hand it to the parent. The child ends here."""
        assert self.child is not None
        with os.fdopen(self.child["into"], "w") as f:
            f.write(json.dumps(what))
        os._exit(0)


def find(job: tuple[int, int]) -> dict:
    level, seed = job
    try:
        day = Day(level, seed)
        day.run()
        some = [m for m in day.found if m["fight"] == seed // 100 % FIGHTS + 1]
        pick = random.Random(f"{seed}:{level}:moment").choice(some) if some else None
        return {"what": "find", "level": level, "seed": seed, "many": len(day.found),
                "turns": day.turn, "moment": pick}
    except Exception:
        return {"what": "find", "level": level, "seed": seed,
                "broke": traceback.format_exc()[-1500:]}


def play(job: tuple[int, int, dict, tuple[int, int], int]) -> dict:
    level, seed, moment, plays, part = job
    began = time.perf_counter()
    try:
        day = Day(level, seed, moment, plays, part)
        day.run()
        if not day.got:
            raise RuntimeError("the moment never came")
        return {"what": "play", "level": level, "seed": seed, "part": part,
                "moment": moment, "plays": day.got,
                "seconds": round(time.perf_counter() - began, 1)}
    except Exception:
        return {"what": "play", "level": level, "seed": seed, "part": part,
                "broke": traceback.format_exc()[-1500:]}


# -- reading ------------------------------------------------------------------


def worth(path: Path) -> Any:
    """What a play left the party with, as the day score to expect of it."""
    np = importlib.import_module("numpy")
    got = sorted((d for d in prices.days(path) if "broke" not in d),
                 key=lambda d: (d["seed"], d["level"]))
    # Who was only dying as the fight ended was counted dead in 4 of 3,000 days. #2212.
    t = prices.table([{**d, "score": 0.0 if d["lost"] else 0.5 ** len(d["died"])}
                      for d in got])
    model = prices._fit(
        np.column_stack([prices._where(t), t["had"] - t["took"], t["alive"], t["hp"]]),
        t["score"], np.ones(len(t["score"])))

    def of(level: int, plays: list[dict]) -> Any:
        ask = [p for p in plays if "left" in p]
        out = np.array([p.get("score", 0.0) for p in plays], float)
        if ask:
            one = {"level": np.array([level] * len(ask)),
                   "left": np.array([p["left"] for p in ask])}
            x = np.column_stack([
                prices._where(one),
                np.array([[p[f"had {k}"] for k in prices.KINDS] for p in ask], float),
                [p["alive"] for p in ask], [p["hp"] for p in ask]])
            out[[i for i, p in enumerate(plays) if "left" in p]] = \
                model.predict_proba(x)[:, 1]
        return 100 * out

    return of


def _mean(name: str, xs: Any) -> None:
    np = importlib.import_module("numpy")
    off = 1.96 * np.std(xs, ddof=1) / len(xs) ** 0.5
    print(f"  {name:34} {np.mean(xs):+6.2f} +/- {off:.2f}"
          f"{'' if abs(np.mean(xs)) > off else '   can not tell'}")


def together(one: Any, two: Any, own: Any, group: Any) -> tuple[float, float, int]:
    """How far two halves go together, and how often a shuffle does as well.

    Each moment counts in its own spread, or the wild ones decide it all: shuffled as
    they are, nothing at all passed 10 times in 100. Its group's mean comes off first and
    the shuffles stay in the group, since a level or a fight is not a single choice.
    """
    np = importlib.import_module("numpy")
    live = own >= QUIET
    one, two, group = one[live] / own[live], two[live] / own[live], group[live]
    places = [np.flatnonzero(group == g) for g in np.unique(group)]
    for at in places:
        one[at] -= one[at].mean()
        two[at] -= two[at].mean()
    rng, beat = np.random.default_rng(1), 0
    for _ in range(AGAIN):
        mixed = two.copy()
        for at in places:
            mixed[at] = two[rng.permutation(at)]
        beat += one @ mixed >= one @ two
    return (float(one @ two / (one @ one * (two @ two)) ** 0.5), beat / AGAIN,
            int(live.sum()))


def whole(rows: list[dict]) -> list[dict]:
    """The moments with every part there and no broken play, the parts put together."""
    by: dict[tuple[int, int], list[dict]] = {}
    for r in rows:
        by.setdefault((r["level"], r["seed"]), []).append(r)
    return [{**parts[0], "plays": {w: [p for r in parts for p in r["plays"][w]] for w in WAYS}}
            for _, parts in sorted(by.items())
            if len(parts) == PARTS and not any("broke" in r for r in parts)
            and not any("broke" in p for r in parts for ps in r["plays"].values() for p in ps)]


def spread(rows: list[dict], of: Any) -> None:
    """How far one play's score lies from the next, within one way. No way is named, so
    nothing is given away."""
    np = importlib.import_module("numpy")
    each = [(r["moment"]["fight"], np.var(of(r["level"], r["plays"]["a"]), ddof=1))
            for r in whole(rows)]
    print(f"one play's score spreads by {np.mean([v for _, v in each]) ** 0.5:.1f} of 100")
    for n in range(1, FIGHTS + 1):
        some = [v ** 0.5 for fight, v in each if fight == n]
        print(f"  fight {n}: {len(some)} moments, {', '.join(f'{v:.0f}' for v in some)}")


def show(rows: list[dict], of: Any) -> None:
    np = importlib.import_module("numpy")
    kept, many = whole(rows), len({(r["level"], r["seed"]) for r in rows})
    print(f"{many} moments, {many - len(kept)} not whole or with a play that broke")
    v = [{w: of(r["level"], r["plays"][w]) for w in WAYS} for r in kept]
    half = [len(one["a"]) // 2 for one in v]
    print("\n1. The mistake on purpose")
    _mean("c less a", np.array([o["c"].mean() - o["a"].mean() for o in v]))
    print("2. Nothing where there is nothing")
    _mean("a's second half less its first", np.array(
        [o["a"][h:].mean() - o["a"][:h].mean() for o, h in zip(v, half, strict=True)]))
    print("3. Single choices")
    d = [o["b"] - o["a"] for o in v]
    group = np.array([10 * r["level"] + r["moment"]["fight"] for r in kept])
    own = np.array([((o["a"].var(ddof=1) + o["b"].var(ddof=1)) / 2) ** 0.5 for o in v])
    r, p, live = together(np.array([x[:h].mean() for x, h in zip(d, half, strict=True)]),
                          np.array([x[h:].mean() for x, h in zip(d, half, strict=True)]),
                          own, group)
    print(f"  the halves go together by {r:+.2f} in {live} moments;"
          f" chance does as well {100 * p:.1f} in 100")
    print("\nWhere should the wizard stand?")
    _mean("b less a", np.array([x.mean() for x in d]))
    for lv in selfplay.LEVELS:
        at = [x.mean() for x, k in zip(d, kept, strict=True) if k["level"] == lv]
        if len(at) > 1:
            _mean(f"  level {lv}, {len(at)} moments", np.array(at))
    last = [x.mean() for x, k in zip(d, kept, strict=True) if k["moment"]["fight"] == FIGHTS]
    if len(last) > 1:
        _mean(f"  third fights, no price, {len(last)}", np.array(last))
    stood = [p["at"] == k["moment"]["b"] for k in kept for p in k["plays"]["b"] if p["at"]]
    print(f"\nb ended the turn on its square in {100 * np.mean(stood):.0f} of 100")
    print("in 100 plays        " + "".join(f"{w:>8}" for w in WAYS))
    for name, of_play in (("the wizard fell", lambda p: p["fell"] > 0),
                          ("the fight was lost", lambda p: p.get("lost", False)),
                          ("heroes died", lambda p: p["died"]),
                          ("attacked that turn", lambda p: p["blows"] > 0)):
        print(f"  {name:18}" + "".join(
            f"{100 * np.mean([np.mean([of_play(p) for p in k['plays'][w]]) for k in kept]):8.1f}"
            for w in WAYS))


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, type=Path, help="the moments, one a line")
    ap.add_argument("--moments", type=int, default=0,
                    help="how many from each fight of the day at each level")
    ap.add_argument("--look", type=int, default=0,
                    help="days to look in at each level; 6 times the moments if left out")
    ap.add_argument("--plays", type=int, nargs=2, default=(10, 10), metavar=("AB", "C"))
    ap.add_argument("--from-seed", type=int, default=SEEDS)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--read", action="store_true")
    ap.add_argument("--spread", action="store_true", help="only how far plays lie apart")
    ap.add_argument("--prices", type=Path, help="the days the price model is fitted on")
    args = ap.parse_args()
    rows = prices.days(args.out)
    if args.read or args.spread:
        played = sorted((r for r in rows if r["what"] == "play"),
                        key=lambda r: (r["level"], r["seed"]))
        (spread if args.spread else show)(played, worth(args.prices))
        return 0
    if args.jobs > 1:
        heavy.take("cpu", "choices.py " + " ".join(sys.argv[1:]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    look = args.look or args.moments * 6
    pool = multiprocessing.get_context("spawn").Pool(args.jobs, maxtasksperchild=4)
    with pool, args.out.open("a") as f:

        def do(work: Any, jobs: list[Any]) -> None:
            for n, row in enumerate(pool.imap_unordered(work, jobs), 1):
                rows.append(row)
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(time.strftime("%H:%M"), row["what"], n, "of", len(jobs),
                      row["level"], row["seed"], row.get("seconds", ""),
                      row.get("broke", "")[-200:], flush=True)

        done = {(r["level"], r["seed"]) for r in rows if r["what"] == "find"}
        do(find, [j for i in range(look) for level in selfplay.LEVELS
                  if (j := (level, args.from_seed + 100 * i)) not in done])
        jobs: list[Any] = []
        done = {(r["level"], r["seed"], r["part"]) for r in rows if r["what"] == "play"}
        found = sorted((r for r in rows if r["what"] == "find" and r.get("moment")),
                       key=lambda r: r["seed"])
        for level in selfplay.LEVELS:
            for n in range(1, FIGHTS + 1):
                some = [r for r in found if (r["level"], r["moment"]["fight"]) == (level, n)]
                print(f"level {level}, fight {n}: {len(some)} days have a moment,"
                      f" {len(some[:args.moments])} taken")
                jobs += [(level, r["seed"], r["moment"], tuple(args.plays), part)
                         for r in some[:args.moments] for part in range(PARTS)
                         if (level, r["seed"], part) not in done]
        # The slowest first, so that none is left over at the end.
        do(play, sorted(jobs, key=lambda j: (-j[0], j[1], j[4])))
    broke = sum("broke" in r for r in rows)
    plays = [p for r in rows if "plays" in r for ps in r["plays"].values() for p in ps]
    print(f"{len(plays)} plays, {sum('broke' in p for p in plays)} broke;"
          f" {broke} days or moments broke")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
