#!/usr/bin/env python
"""What does a fight cost the party? The AI against itself, or one AI against another.

    uv run scripts/selfplay.py --seeds 20                  single fights, 1/5/10
    uv run scripts/selfplay.py --seeds 20 --day 0.75 1 1.25    whole days, by the
                                                           size of each fight
    uv run scripts/selfplay.py --seeds 100 --fair          the days an AI is judged on
    uv run scripts/selfplay.py --seeds 100 --fair --dealt  the same, with drawn classes
    uv run scripts/selfplay.py --party new.json            a changed party AI
    uv run scripts/selfplay.py --monsters new.json         a changed monster AI
    uv run scripts/selfplay.py --monsters-ai a25d69ba      an older AI, as
                                                           `frozen.py` loads it
    uv run scripts/selfplay.py --read a.jsonl              print a saved run again
    uv run scripts/selfplay.py --read a.jsonl b.jsonl      b against a, seed by seed

The score is the cost to the party, in healing surges, and it is the number
training will push: the party wants it small and the monsters want it big. The
prices are on #314.

A weights file is `{"weight name": number}`. It changes those and leaves the
rest as they are. A name the AI does not have is refused.

**Always the same party path.** One fight here is a day of one, so a single
fight and the first fight of a day are the same fight.

**A game that hits the round limit counts as lost, and is counted out loud.**
The party did not win it, and a free draw would teach the party to stall.

**Two runs are compared game by game.** The same seed is the same party and
the same monsters, so the difference is the AI. The spread of the differences
is what says how many seeds a comparison needs.
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import multiprocessing
import os
import statistics
import sys
import time
import traceback
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import frozen
import heavy

#: Healing surges each thing costs the party. #314.
SURGE, DAILY, ACTION_POINT, DEATH = 1.0, 2.0, 1.0, 10.0
LEVELS = (1, 5, 10)
#: Held back for the last test of a trained AI, and refused without `--final`.
#: A choice made after seeing these would make them practice like the rest. #314.
HELD = range(7001, 7201)
#: A day today's AI clears about half the time, so there is room to see it get
#: better or worse. Chosen on seeds 5001 to 5040, which score nothing: 25 of 40,
#: 16 of 40 and 19 of 38 on `cd44a298`. #314.
FAIR = {1: (0.75, 1.0, 1.25), 5: (0.75, 1.0, 1.25), 10: (0.5, 0.75, 1.0)}
CAP = 30


def _weights(path: str) -> dict[str, float]:
    """Today's weights, with the file's laid over them."""
    from combat_engine.policy.doctrine import DoctrinePolicy

    base = dict(DoctrinePolicy().weights)
    if not path:
        return base
    changes = json.loads(Path(path).read_text())
    unknown = sorted(set(changes) - set(base))
    if unknown:
        raise SystemExit(f"{path}: the AI has no weight called {', '.join(unknown)}")
    return {**base, **{k: float(v) for k, v in changes.items()}}


def _dailies(refs: Any) -> list[str]:
    """The daily rows somebody chooses to spend. A trait is not a choice."""
    from combat_engine.engine.dsl import get
    from combat_engine.engine.types import ActionType, Usage

    rows = ((ref, get(ref)) for ref in refs)
    return [ref for ref, row in rows if row is not None
            and row.usage is Usage.DAILY and row.action is not ActionType.NONE]


def bill(sheet: Any, given: int = 0) -> dict[str, float]:
    """What the day has cost one character so far.

    `given` is the action points milestones handed it, on top of the one it
    started the day with.
    """
    each = max(1, sheet.max_hp // 4)
    dead = sheet.down
    return {
        "surges": SURGE * max(0, sheet.max_surges - (sheet.surges or 0)),
        # From 0, because healing somebody below 0 starts at 0. A dead
        # character is priced as dead and not as hurt as well.
        "hurt": 0.0 if dead else
        SURGE * max(0, sheet.max_hp - max(0, sheet.hp or 0)) / each,
        "dailies": DAILY * sum(sheet.spent[r] for r in _dailies(sheet.spent)),
        "points": ACTION_POINT * max(0, 1 + given - sheet.action_points),
        "deaths": DEATH if dead else 0.0,
    }


#: Level, seed, the size of each fight, the party's weights, the monsters'.
Job = tuple[int, int, tuple[float, ...], dict[str, float], dict[str, float]]
#: A day's sizes and its level, then its seed.
Key = tuple[tuple[float, ...], int, int]


def play(job: Job, ais: tuple[str, str] = ("", ""), before: Any = None,
         dealt: bool = False) -> dict:
    """One day. A plain dict, so it can cross a process and be saved.

    `ais` is a commit for the party's AI and for the monsters', today's if empty.
    An older one brings its own weights.
    `before` is called with the board and which fight it is, before anybody acts.
    `dealt` draws the four classes by the seed, as the game does, and not always
    `story.PARTY`. #2449.
    """
    from combat_engine import story
    from combat_engine.engine.components import Health, Ident, Powers, Side
    from combat_engine.engine.events import Dropped
    from combat_engine.engine.turns import Encounter
    from combat_engine.engine.types import Team
    from combat_engine.policy import Policy, install

    level, seed, sizes, party_w, monster_w = job
    fights = len(sizes)
    began = time.perf_counter()
    classes = story.role_balanced(seed) if dealt else list(story.PARTY)
    party = story.Party.of(classes, level, seed=seed)
    everybody = list(party.sheets)
    out: dict[str, Any] = {
        "level": level, "seed": seed, "sizes": sizes, "classes": classes, "won": 0,
        "rounds": [], "drops": 0, "stalled": False, "lost": False,
    }
    minds: dict[Team, Any] = {
        team: frozen.load(ai) if ai else frozen.whole("combat_engine.policy")
        for team, ai in zip((Team.PC, Team.ENEMY), ais, strict=True)}
    sides: dict[Team, Policy] = {
        team: minds[team].doctrine.DoctrinePolicy(**({} if ai else {"weights": dict(w)}))
        for team, ai, w in zip(minds, ais, (party_w, monster_w), strict=True)}
    turns: dict[Team, list[float]] = {team: [] for team in sides}
    most = 0.0
    given = [0] * len(everybody)
    for n in range(1, fights + 1):
        fielded = story.field_encounter(seed + n, level, scaling="full", party=party,
                                        scale=sizes[n - 1])
        world = fielded.world
        world.paradigm = fielded.paradigm
        # A single fight is left saying nothing, which the AI reads as the first
        # of four. Told it was the last, it would see no reason to save a daily
        # and then be charged for using it.
        if fights > 1:
            world.fights_left = fights - n + 1
        world.milestones = (n - 1) // 2
        if n == 1:
            # Everything the party walked in with, spent, and everybody dead.
            for eid, side in world.each(Side):
                known, body = world.get(eid, Powers), world.get(eid, Health)
                if side.team is Team.PC and known and body and body.surges:
                    most += (SURGE * (body.surges + 4) + ACTION_POINT + DEATH
                             + DAILY * len(_dailies(known.known)))
        if before is not None:
            before(world, n)
        encounter = Encounter(world)
        for mind in minds.values():
            mind.threat.clear()
            mind.doctrine.forget()
        install(world, encounter, sides, default=sides[Team.ENEMY])

        def dropped(ev: Dropped, world: Any = world) -> None:
            who = world.get(ev.actor, Ident)
            out["drops"] += who is not None and who.ref.startswith("c:")

        world.bus.on(Dropped, dropped)
        encounter.start()
        while not encounter.finished and world.round <= CAP:
            actor = world.turn
            if actor is None:
                break
            # A trap or something conjured can take a turn and be on no side.
            side = world.get(actor, Side)
            team = side.team if side and side.team in sides else Team.ENEMY
            thinking = time.process_time()
            minds[team].take_turn(world, encounter, actor, sides[team])
            turns[team].append(round(time.process_time() - thinking, 3))
            encounter.advance()
        out["rounds"].append(world.round)
        story.harvest(world, party)
        if encounter.finished and encounter.winner is Team.PC:
            out["won"] += 1
        else:
            out["lost"], out["stalled"] = True, not encounter.finished
            break
        party.bury()
        if n < fights:
            party.rest()
            # A milestone is every two fights, and it is worth a point each.
            # `story/run.py` pays it the same way.
            for i, sheet in enumerate(everybody):
                if n % 2 == 0 and any(sheet is one for one in party.sheets):
                    sheet.action_points += 1
                    given[i] += 1
    parts: dict[str, float] = defaultdict(float)
    for sheet, more in zip(everybody, given, strict=True):
        for what, cost in bill(sheet, more).items():
            parts[what] += cost
    # A lost day costs more than the dearest won one could, so no saving is
    # worth a loss. It is topped up to that and not added to the bill, which
    # would price the same loss twice. Losing sooner costs more: without that,
    # every lost day scores the same and nothing can be learned from one.
    never = fights - len(out["rounds"])
    worst = (most + 1) * (1 + never / fights)
    parts["loss"] = max(1.0, worst - sum(parts.values())) if out["lost"] else 0.0
    out["parts"] = {k: round(v, 3) for k, v in parts.items()}
    out["cost"] = round(sum(parts.values()), 3)
    out["most"] = most
    out["turns"] = {"party": turns[Team.PC], "monsters": turns[Team.ENEMY]}
    out["seconds"] = round(time.perf_counter() - began, 2)
    return out


def tried(job: Job, ais: tuple[str, str] = ("", ""), dealt: bool = False) -> dict:
    """`play`, but one broken game does not end a night's run."""
    try:
        return play(job, ais, dealt=dealt)
    except Exception:
        return {"level": job[0], "seed": job[1], "sizes": job[2],
                "broke": traceback.format_exc()}


def _key(r: dict) -> Key:
    return tuple(r["sizes"]), r["level"], r["seed"]


def read(path: str) -> dict[Key, dict]:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    return {_key(r): r for r in rows if "cost" in r}


def _mean(xs: list[float]) -> tuple[float, float, float]:
    """The mean, the spread, and how far off the mean could be (95%)."""
    sd = statistics.stdev(xs) if len(xs) > 1 else 0.0
    return statistics.fmean(xs), sd, 1.96 * sd / math.sqrt(len(xs))


def _day(sizes: tuple[float, ...]) -> str:
    return f"{len(sizes)} fight(s) of {' '.join(f'{s:g}' for s in sizes)}"


def _party(r: dict) -> list[str]:
    """Its classes. A day saved before #2449 doesn't say, and had always the same."""
    from combat_engine import story

    return r.get("classes") or list(story.PARTY)


def show(games: dict[Key, dict]) -> None:
    for sizes, level in sorted({k[:2] for k in games}):
        rows = [r for k, r in sorted(games.items()) if k[:2] == (sizes, level)]
        mean, sd, off = _mean([r["cost"] for r in rows])
        won = [r for r in rows if not r["lost"]]
        fights = len(sizes)
        print(f"\nlevel {level}, {_day(sizes)}, {len(rows)} day(s)")
        lines = {tuple(_party(r)) for r in rows}
        print("  party     " + (", ".join(*lines) if len(lines) == 1 else
                                f"dealt, {len(lines)} different ones"))
        print(f"  cost      {mean:6.2f} +/- {off:.2f}   spread {sd:.2f}")
        if won:
            wm, ws, wo = _mean([r["cost"] for r in won])
            print(f"  when won  {wm:6.2f} +/- {wo:.2f}   spread {ws:.2f}")
        print("  made of   " + ", ".join(
            f"{k} {statistics.fmean(r['parts'][k] for r in rows):.2f}"
            for k in rows[0]["parts"]))
        if fights > 1:
            print(f"  fights won a day  {statistics.fmean(r['won'] for r in rows):.2f}"
                  f" of {fights}")
        print(f"  won {len(won)} of {len(rows)}, "
              f"{sum(r['stalled'] for r in rows)} stopped at {CAP} rounds; "
              f"{sum(r['drops'] for r in rows) / len(rows):.2f} heroes down a day; "
              f"{statistics.fmean(x for r in rows for x in r['rounds']):.1f} rounds a"
              f" fight; {statistics.fmean(r['seconds'] for r in rows):.1f}s a day")


def compare(was: dict, now: dict) -> None:
    both = sorted(set(was) & set(now))
    if any(_party(was[k]) != _party(now[k]) for k in both):
        raise SystemExit("not the same parties: one of these runs was dealt its classes")
    print(f"\n{len(both)} day(s) in both runs; {len(set(was) ^ set(now))} in only one")
    for sizes, level in sorted({k[:2] for k in both}):
        keys = [k for k in both if k[:2] == (sizes, level)]
        gap, sd, off = _mean([now[k]["cost"] - was[k]["cost"] for k in keys])
        same = sum(now[k]["cost"] == was[k]["cost"] for k in keys)
        verdict = ("no clear change" if abs(gap) <= off else
                   "costs the party more" if gap > 0 else "costs the party less")
        # What it would take to see one surge, at the usual 95% and 80%.
        need = math.ceil((2.8 * sd) ** 2)
        print(f"  level {level}, {_day(sizes)}: {gap:+.2f} +/- {off:.2f}, {verdict}"
              f"  (spread {sd:.2f}, {same} of {len(keys)} the same;"
              f" {need} days to see 1 surge)")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--from-seed", type=int, default=1)
    ap.add_argument("--level", type=int, action="append")
    ap.add_argument("--day", type=float, nargs="+", action="append", metavar="SIZE",
                    help="one size per fight, 1 is the printed budget. Repeat it to"
                         " try several days")
    ap.add_argument("--final", action="store_true",
                    help="allow the seeds held back for the last test")
    ap.add_argument("--fair", action="store_true",
                    help="the day each level clears about half the time")
    ap.add_argument("--party", default="", help="weights file for the party")
    ap.add_argument("--monsters", default="", help="weights file for the monsters")
    ap.add_argument("--party-ai", default="", metavar="COMMIT", help="an older party AI")
    ap.add_argument("--monsters-ai", default="", metavar="COMMIT", help="an older monster AI")
    ap.add_argument("--dealt", action="store_true",
                    help="draw the party's classes, as the game does, and not always"
                         " fighter, cleric, rogue and wizard")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--out", default="", help="where to save; default logs/selfplay/")
    ap.add_argument("--read", nargs="+", metavar="FILE", help="print saved runs")
    args = ap.parse_args()
    if args.read:
        first = read(args.read[0])
        show(first)
        for path in args.read[1:]:
            other = read(path)
            show(other)
            compare(first, other)
        return 0

    levels = tuple(args.level or LEVELS)
    asked = range(args.from_seed, args.from_seed + args.seeds)
    if not args.final and max(asked.start, HELD.start) < min(asked.stop, HELD.stop):
        raise SystemExit(f"seeds {HELD.start} to {HELD.stop - 1} are held back for the"
                         " last test of a trained AI: --final, once")
    if args.fair and (args.day or not set(levels) <= set(FAIR)):
        raise SystemExit(f"--fair picks the day itself, for levels {sorted(FAIR)}")
    days = {level: [FAIR[level]] if args.fair else
            [tuple(day) for day in args.day or [[1.0]]] for level in levels}
    total = args.seeds * sum(len(day) for each in days.values() for day in each)
    if total > heavy.FIGHTS:
        heavy.take("cpu", "selfplay.py " + " ".join(sys.argv[1:]))
    ais = args.party_ai, args.monsters_ai
    if any(ai and w for ai, w in zip(ais, (args.party, args.monsters), strict=True)):
        raise SystemExit("an older AI brings its own weights")
    party_w, monster_w = _weights(args.party), _weights(args.monsters)
    # Seeds are spread out because a day's nth fight is drawn from `seed + n`,
    # so days one seed apart would share three of their four fights.
    jobs = [(level, 100 * (args.from_seed + i), day, party_w, monster_w)
            for i in range(args.seeds) for level in levels for day in days[level]]
    path = Path(args.out or time.strftime("logs/selfplay/%Y%m%d-%H%M%S.jsonl"))
    path.parent.mkdir(parents=True, exist_ok=True)
    began = time.perf_counter()
    done: dict[Key, dict] = {}
    broke: list[dict] = []
    with path.open("w") as f, multiprocessing.get_context("spawn").Pool(args.jobs) as pool:
        f.write(json.dumps({"party": party_w, "monsters": monster_w, "ais": ais,
                            "args": sys.argv[1:]}) + "\n")
        for row in pool.imap_unordered(functools.partial(tried, ais=ais, dealt=args.dealt),
                                       jobs):
            f.write(json.dumps(row) + "\n")
            f.flush()
            if "broke" in row:
                broke.append(row)
                continue
            done[_key(row)] = row
    took = time.perf_counter() - began
    show(done)
    print(f"\n{len(done)} of {len(jobs)} day(s) in {took:.0f}s on {args.jobs} job(s),"
          f" {took / max(1, total):.2f}s a fight. Saved to {path}")
    for row in broke:
        print(f"BROKE: level {row['level']}, seed {row['seed']}:"
              f" {row['broke'].strip().splitlines()[-1]}")
    return 0 if len(done) == len(jobs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
