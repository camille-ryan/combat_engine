#!/usr/bin/env python
"""Two AIs at the same moment of the same fight. Which one's choice does better? #2084.

    uv run scripts/moments.py --was 1978bf6e --now ea0dfc45 --find 150 --play 200 100
    uv run scripts/moments.py --read a.jsonl

A small change to the AI moves a few turns in a hundred, and whole days are too
noisy to show that. So this plays fights with the `was` AI on both sides, asks
the `now` AI at every choice as well, and keeps the moments where they differ.
Then it plays on from each moment both ways.

* **At most one hero moment and one monster moment from a fight**, picked by
  chance from all the fight had. So the moments of a side are all from
  different fights, and the likely range can be worked out over moments.
* **Only the side whose turn it was changes its AI**, from that choice on. The
  other side is the `was` AI both ways.
* **The same dice both ways.** Each pair starts from the same new seed.
* **The short count ends where the creature's next turn ends**, whether or not
  it lived to take it. So both ways get the same length. `--long` also plays
  the fight out.

The score is hit points taken off the other team, less those lost by its own,
in hundredths of an ordinary creature of that level. A minion is a quarter of
one. Creatures dropped, powers spent and conditions laid are counted apart.

Each AI is a commit, as `frozen.py` loads it. Everything else is this tree's.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import random
import signal
import sys
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import frozen
import heavy
import selfplay

LEVELS = (1, 5, 10)
SIDES = ("pc", "enemy")
LINES = ("dropped", "powers", "conditions")
#: Seconds one play may take before it is called broken.
LONGEST = 300


def ordinary(level: int) -> int:
    """Hit points of a middling monster."""
    return 24 + 8 * level


def _late(*_: Any) -> None:
    raise TimeoutError(f"still playing after {LONGEST}s")


class Fight:
    """One fight by the `was` AI, with the `now` AI asked at every choice.

    With no `stops` it only lists where they differ. With some, it stops at
    those choices, by number, and plays on from there.
    """

    def __init__(self, was: str, now: str, stops: dict[int, dict] | None = None,
                 dice: int = 0, long: bool = False) -> None:
        self.was, self.now = frozen.load(was), frozen.load(now)
        self.commit, self.stops, self.dice, self.long = was, stops or {}, dice, long
        self.asked = 0
        self.found: list[dict] = []
        self.played: list[dict] = []
        self.child: dict[str, Any] | None = None
        self.sides: dict[Any, Any] = {}
        self.other: Any = None

    # -- playing the fight --------------------------------------------------

    def run(self, level: int, seed: int) -> dict:
        import combat_engine.policy
        import combat_engine.story

        today: Any = combat_engine.policy
        story: Any = combat_engine.story
        self.level, self.seed = level, seed
        # The policy the choices go through is `was`'s own, so patch that class.
        mind = self.was.doctrine.DoctrinePolicy
        act, turn = mind.act, self.was.take_turn
        install, harvest = today.install, story.harvest

        def installed(world: Any, encounter: Any, policies: Any, **kw: Any) -> None:
            self.now.threat.clear()
            self.now.doctrine.forget()
            self.other = self.now.doctrine.DoctrinePolicy()
            self.sides = policies
            install(world, encounter, policies, **kw)

        def acted(policy: Any, world: Any, encounter: Any, actor: int, options: Any) -> Any:
            first = act(policy, world, encounter, actor, options)
            if self.child is not None:
                return first
            return self.ask(world, encounter, actor, options, first)

        def turned(world: Any, encounter: Any, actor: int, policy: Any, **kw: Any) -> None:
            if self.child is not None:
                self.maybe_short(world, encounter)
                policy = self.sides.get(self.team(world, actor), policy)
            turn(world, encounter, actor, policy, **kw)

        def harvested(world: Any, party: Any) -> Any:
            if self.child is not None:
                self.finish(world)
            return harvest(world, party)

        mind.act, self.was.take_turn = acted, turned
        today.install, story.harvest = installed, harvested
        try:
            return selfplay.play((level, seed, (1.0,), {}, {}), (self.commit, self.commit))
        except Exception:
            # A play that broke must not carry on as if it were the whole fight.
            if self.child is not None:
                self.send({"broke": traceback.format_exc()[-2500:]})
            raise
        finally:
            mind.act, self.was.take_turn = act, turn
            today.install, story.harvest = install, harvest

    @staticmethod
    def team(world: Any, eid: int) -> Any:
        from combat_engine.engine.components import Side

        side = world.get(eid, Side)
        return side.team if side else None

    def ask(self, world: Any, encounter: Any, actor: int, options: Any, first: Any) -> Any:
        from combat_engine.engine.components import Ident

        self.asked += 1
        team = self.team(world, actor)
        if team is None or team.value not in SIDES:
            return first
        second = self.other.act(world, encounter, actor, options)
        if str(first) == str(second):
            return first
        who = world.get(actor, Ident)
        here = {"at": self.asked, "side": team.value, "role": who.role if who else "",
                "round": world.round, "was": first.kind, "now": second.kind}
        if self.stops.get(self.asked) is None:
            self.found.append(here)
            return first
        if self.stops[self.asked] != here:
            raise RuntimeError(f"not the same fight: {here} for {self.stops[self.asked]}")
        plays: dict[str, list[dict]] = {"was": [], "now": []}
        for n in range(self.dice):
            for way in plays:
                got = self.branch(world, encounter, actor, team, way, n)
                if got is None:  # the child: carry on playing with its choice
                    return first if way == "was" else second
                plays[way].append(got)
        self.played.append({**here, "level": self.level, "seed": self.seed, "plays": plays})
        return first

    # -- one play from a moment ---------------------------------------------

    def branch(self, world: Any, encounter: Any, actor: int, team: Any, way: str,
               n: int) -> dict | None:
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
        world.rng._r = random.Random(f"{self.seed}/{self.asked}/{n}")
        if way == "now":
            self.sides[team] = self.other
        self.child = {"into": into, "actor": actor, "team": team, "round": world.round,
                      "slot": encounter.order.index(actor), "short": None,
                      "hp": self.hit_points(world, team), "lines": Counter()}
        self.listen(world)
        return None

    def hit_points(self, world: Any, mine: Any) -> dict[int, tuple[bool, float]]:
        """By creature: is it on the other team, and what it has left."""
        from combat_engine.engine.components import Health
        from combat_engine.engine.query import is_minion

        out = {}
        for eid, body in world.each(Health):
            team = self.team(world, eid)
            if team is not None and team.value in SIDES:
                left = max(0, body.hp)
                out[eid] = (team is not mine, 25.0 * (left > 0) if is_minion(world, eid)
                            else 100.0 * left / ordinary(self.level))
        return out

    def listen(self, world: Any) -> None:
        from combat_engine.engine.dsl import get
        from combat_engine.engine.events import ConditionApplied, Dropped, PowerUsed
        from combat_engine.engine.types import ActionType, Usage

        child = self.child
        assert child is not None

        # The dead have no side to look up, so it is written down first.
        teams = {eid: self.team(world, eid) for eid in child["hp"]}

        def add(what: str, eid: int) -> None:
            team = teams.get(eid) or self.team(world, eid)
            if team is not None and team.value in SIDES:
                child["lines"][f"{what} {'own' if team is child['team'] else 'other'}"] += 1

        def used(ev: Any) -> None:
            row = get(ev.power)
            if (row is not None and row.usage in (Usage.ENCOUNTER, Usage.DAILY)
                    and row.action is not ActionType.NONE):
                add("powers", ev.actor)

        def laid(ev: Any) -> None:
            if not ev.cancelled:
                add("conditions", ev.target)

        world.bus.on(Dropped, lambda ev: add("dropped", ev.actor))
        world.bus.on(PowerUsed, used)
        world.bus.on(ConditionApplied, laid)

    def count(self, world: Any) -> dict:
        child = self.child
        assert child is not None
        now, score = self.hit_points(world, child["team"]), 0.0
        # Only who was there at the moment. Somebody gone has nothing left.
        for eid, (other, had) in child["hp"].items():
            lost = had - now.get(eid, (other, 0.0))[1]
            score += lost if other else -lost
        return {"score": round(score, 2), "round": world.round, **child["lines"]}

    def maybe_short(self, world: Any, encounter: Any) -> None:
        """Called as each turn begins. Has the creature's next turn gone by?"""
        child = self.child
        assert child is not None
        if child["short"] is not None:
            return
        actor = child["actor"]
        slot = encounter.order.index(actor) if actor in encounter.order else child["slot"]
        if (world.round, encounter.index) > (child["round"] + 1, slot):
            child["short"] = self.count(world)
            if not self.long:
                self.send({"short": child["short"]})

    def finish(self, world: Any) -> None:
        child = self.child
        assert child is not None
        whole = self.count(world)
        # Without `--long` only the short fights would get this far.
        self.send({"short": child["short"] or whole, **({"long": whole} if self.long else {})})

    def send(self, what: dict) -> None:
        """Hand the count to the parent. The child ends here."""
        assert self.child is not None
        with os.fdopen(self.child["into"], "w") as f:
            f.write(json.dumps(what))
        os._exit(0)


# -- many fights -------------------------------------------------------------


def find(job: tuple) -> dict:
    was, now, level, seed = job
    try:
        fight = Fight(was, now)
        fight.run(level, seed)
        return {"level": level, "seed": seed, "asked": fight.asked, "found": fight.found}
    except Exception:
        return {"level": level, "seed": seed, "broke": traceback.format_exc()[-800:]}


def play(job: tuple) -> dict:
    was, now, level, seed, stops, dice, long = job
    try:
        fight = Fight(was, now, {s["at"]: s for s in stops}, dice, long)
        fight.run(level, seed)
        if len(fight.played) != len(stops):
            raise RuntimeError(f"met {len(fight.played)} of {len(stops)} moments")
        return {"level": level, "seed": seed, "played": fight.played}
    except Exception:
        return {"level": level, "seed": seed, "broke": traceback.format_exc()[-800:]}


def pick(fights: list[dict], want: dict[str, int]) -> dict[tuple[int, int], list[dict]]:
    """One moment a side from a fight, by chance, the same number at each level."""
    out: dict[tuple[int, int], list[dict]] = {}
    levels = sorted({f["level"] for f in fights})
    for side in SIDES:
        for i, level in enumerate(levels):
            left = want[side] // len(levels) + (i < want[side] % len(levels))
            for f in sorted((f for f in fights if f["level"] == level),
                            key=lambda f: f["seed"]):
                mine = [m for m in f.get("found", ()) if m["side"] == side]
                if mine and left:
                    left -= 1
                    chance = random.Random(f"{f['seed']}/{side}")
                    out.setdefault((level, f["seed"]), []).append(chance.choice(mine))
            if left:
                print(f"SHORT: {left} {side} moment(s) too few at level {level}")
    return out


# -- reading -----------------------------------------------------------------


def gaps(moment: dict, count: str, line: str) -> float | None:
    """`now` less `was`, over the dice both ways finished."""
    pairs = [(a[count], b[count]) for a, b in
             zip(moment["plays"]["was"], moment["plays"]["now"], strict=True)
             if count in a and count in b]
    if not pairs:
        return None
    return sum(b.get(line, 0) - a.get(line, 0) for a, b in pairs) / len(pairs)


def show(rows: list[dict]) -> None:
    broke = [r for r in rows if "broke" in r]
    moments = [m for r in rows for m in r.get("played", ())]
    plays = [p for m in moments for way in m["plays"].values() for p in way]
    print(f"{len(moments)} moment(s), {len(plays)} play(s);"
          f" {len(broke)} fight(s) and {sum('broke' in p for p in plays)} play(s) broke")
    for why, n in Counter(p["broke"].strip().splitlines()[-1] for p in plays
                          if "broke" in p).most_common(5):
        print(f"  BROKE: {n} play(s): {why}")
    # A pair is left out if either play broke. If one AI's plays are the ones that
    # break, what is left out is not a fair share.
    for side, way in ((s, w) for s in SIDES for w in ("was", "now")):
        n = [sum("broke" in p for p in m["plays"][way]) for m in moments if m["side"] == side]
        if any(n):
            print(f"  BROKE: {side}, after the `{way}` choice: {sum(n)} play(s)"
                  f" in {sum(map(bool, n))} moment(s)")
    for r in broke:
        print(f"  BROKE: level {r['level']}, seed {r['seed']}:"
              f" {r['broke'].strip().splitlines()[-1]}")
    for side in SIDES:
        for count in ("short", "long"):
            mine = [m for m in moments if m["side"] == side
                    and gaps(m, count, "score") is not None]
            if len(mine) < 2:
                continue
            print(f"\n{side}, {count} count, {len(mine)} moment(s), now less was")
            for line in ("score", *(f"{x} {w}" for x in LINES for w in ("other", "own"))):
                got = [g for m in mine if (g := gaps(m, count, line)) is not None]
                mean, sd, off = selfplay._mean(got)
                say = ("too few to tell" if abs(mean) <= off else
                       "up" if mean > 0 else "down")
                print(f"  {line:17} {mean:+7.2f} +/- {off:.2f}  {say}  (spread {sd:.2f})")
            for name, key in (("level", "level"), ("role", "role")):
                for value in sorted({m[key] for m in mine}, key=str):
                    part = [g for m in mine if m[key] == value
                            and (g := gaps(m, count, "score")) is not None]
                    mean, _, off = selfplay._mean(part)
                    print(f"    {name} {value or 'none'}: {len(part)}, {mean:+.2f}"
                          + (f" +/- {off:.2f}" if len(part) > 1 else ""))
            kinds = Counter((m["was"], m["now"]) for m in mine)
            print("    " + ", ".join(f"{a} to {b} {n}" for (a, b), n in kinds.most_common()))


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--was", metavar="COMMIT", help="the AI that plays the fights")
    ap.add_argument("--now", metavar="COMMIT", help="the AI being tried")
    ap.add_argument("--find", type=int, nargs="+", default=[8], metavar="N",
                    help="fights to look in: one number for every level, or one for each"
                         " of 1, 5 and 10")
    ap.add_argument("--from-seed", type=int, default=61_000_000)
    ap.add_argument("--play", type=int, nargs=2, default=(0, 0), metavar=("HERO", "MONSTER"),
                    help="moments to play on from. 0 0 only finds them")
    ap.add_argument("--dice", type=int, default=20, help="plays each way from a moment")
    ap.add_argument("--long", action="store_true", help="play each fight out as well")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--out", default="logs/moments.jsonl")
    ap.add_argument("--read", metavar="FILE", help="print a saved run")
    args = ap.parse_args()
    if args.read:
        show([json.loads(x) for x in Path(args.read).read_text().splitlines()
              if x.startswith("{") and '"args"' not in x])
        return 0
    if not (args.was and args.now) or args.was == args.now:
        raise SystemExit("--was and --now, two different commits")
    if args.jobs > 1:
        heavy.take("cpu", "moments.py " + " ".join(sys.argv[1:]))
    # One load each here, so the workers find the files already made.
    frozen.load(args.was), frozen.load(args.now)
    looks = args.find * len(LEVELS) if len(args.find) == 1 else args.find
    if len(looks) != len(LEVELS):
        raise SystemExit(f"--find takes 1 number or {len(LEVELS)}")
    where = [(args.was, args.now, level, args.from_seed + 100 * i)
             for i in range(max(looks)) for level, n in zip(LEVELS, looks, strict=True) if i < n]
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    # A pool's workers may not have children of their own by `multiprocessing`,
    # but `os.fork` is allowed.
    with path.open("w") as f, multiprocessing.get_context("spawn").Pool(
            args.jobs, maxtasksperchild=50) as pool:
        f.write(json.dumps({"args": sys.argv[1:]}) + "\n")
        fights = []
        for row in pool.imap_unordered(find, where):
            fights.append(row)
            f.write(json.dumps(row) + "\n")
            f.flush()
        for side in SIDES:
            n = [sum(m["side"] == side for m in r.get("found", ())) for r in fights]
            print(f"{side}: {sum(n)} choice(s) differ, in {sum(map(bool, n))} of"
                  f" {len(fights)} fight(s)")
        rows += [r for r in fights if "broke" in r]
        chosen = pick(fights, dict(zip(SIDES, args.play, strict=True)))
        jobs = [(args.was, args.now, *key, stops, args.dice, args.long)
                for key, stops in chosen.items()]
        for row in pool.imap_unordered(play, jobs):
            rows.append(row)
            f.write(json.dumps(row) + "\n")
            f.flush()
    show(rows)
    print(f"Saved to {path}")
    return 1 if any("broke" in r for r in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
