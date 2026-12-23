#!/usr/bin/env python
"""Play a whole fight and print the log.

    uv run scripts/fight.py
    uv run scripts/fight.py --seed 12 --scaling bounded
    uv run scripts/fight.py --level 3 --quiet

The thing to read. Combat contains no randomness beyond one seeded generator,
so the same seed gives the same log every time and a difference between two
runs is always a code change.

`--scaling bounded` turns off 4e's level treadmill everywhere at once -- see
`engine/scaling.py` -- which is worth watching at higher levels, where the
numbers should stay where they were at level 1 while the hit points do not.
"""

from __future__ import annotations

import argparse

from combat_engine import story
from combat_engine.engine import (
    Encounter,
    Ident,
    World,
)
from combat_engine.engine.monster_math import PRESETS as MATHS
from combat_engine.engine.query import alive, creatures
from combat_engine.engine.scaling import PRESETS
from combat_engine.engine.turns import extended_rest, short_rest
from combat_engine.policy import install, take_turn
from combat_engine.policy.doctrine import DoctrinePolicy

#: Which four classes take the field. What each of them *knows* is worked
#: out from the registry rather than listed, because a hand-written list goes
#: stale the moment a row lands -- and it did. For a long while this party
#: carried no class features at all: no mark, no channel, no extra damage.
#: The rogue was swinging a dagger for 1d4 with none of its extra damage,
#: which is not a rogue, and the fight it produced said more about the
#: roster than about the engine.
#: Re-exported from `story`, which owns it now -- `winrate.py` reads
#: `fight.PARTY` and there is one definition again.
PARTY = story.PARTY

def build(
    seed: int, level: int, scaling: str, math: str = "printed",
    feats: dict[str, list[str]] | None = None,
    powers: dict[str, list[str]] | None = None,
    enemies: list[str] | None = None,
    pcs: list[str] | None = None,
) -> tuple[World, Encounter]:
    """One fight, built from a seed.

    `feats` pins what each class has taken, by class name. It exists for
    `replay.py`: a character's feats are otherwise dealt from the pool
    of *declared* ones, so every content wave changed the party and
    every fixture diverged -- which meant re-recording after each batch,
    and a real regression could have ridden in under a feat-draw change
    without anybody seeing it. Pinning them makes the fixture a test of
    the engine again rather than of the corpus's size.

    `powers` pins each class's **hand**, pre-swap, for the same reason and it
    was simply never built: a hand is dealt from the pool of declared rows
    too, so writing a clause into a power could change which powers a
    character was dealt and every choice downstream of that. #783.

    `pcs` names the party's classes, and `story.PARTY`'s four -- fighter,
    cleric, rogue, wizard -- are the default on **every seed**. Measured
    across all five fixture seeds: the same four, always. So every event
    belonging to any other class was unreachable by any fixture, which is
    how `Boosted` sat at zero with nothing to do about it -- `story`'s
    `field_encounter` had taken `pcs` the whole time and nothing passed it.
    #525.

    `enemies` pins the opposition, for exactly the same reason one step over.
    Which monsters a seed fields is drawn from every usable monster at the level
    now -- it used to be the first four by ref, the same four every seed -- so
    writing one more monster would otherwise change the draw and re-diverge every
    fixture. `replay.py` names them per case.
    """

    fielded = story.field_encounter(
        seed, level, scaling=scaling, math=math, feats=feats, powers=powers,
        enemies=enemies, pcs=pcs,
    )
    world = fielded.world
    # Beside `world.scaling` and `world.monster_math`, which are set the same way
    # and for the same reason: the log has to be able to say what it was.
    world.paradigm = fielded.paradigm
    if not fielded.enemies:
        raise SystemExit(
            "no monster anywhere has all of its abilities written.\n"
            "Run: uv run scripts/written.py --monsters --max-level 3"
        )
    if fielded.found_at != level:
        print(
            f"# no monster at level {level} is fully written yet, so this "
            f"fight uses level {fielded.found_at} ones\n"
        )
    return world, Encounter(world)










def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--level", type=int, default=1)
    ap.add_argument("--scaling", choices=sorted(PRESETS), default="full")
    ap.add_argument(
        "--paradigm", choices=sorted(story.SHAPES_BY_NAME), default=None,
        help="field a named encounter shape instead of drawing one. "
             "The printed templates -- double line, battlefield control, "
             "wolf pack -- are askable but never drawn (#951)")
    ap.add_argument(
        "--monster-math",
        choices=sorted(MATHS),
        default="printed",
        help="rescale Monster Manual 1 and 2 damage to the MM3 curve",
    )
    ap.add_argument("--quiet", action="store_true", help="the summary only")
    ap.add_argument("--rounds", type=int, default=30, help="give up after this many")
    ap.add_argument(
        "--fights", type=int, default=1,
        help="play this many encounters against one party, resting between "
        "them. The only way a daily power differs from an encounter one in "
        "play: a World does not outlive a fight, so the party is what carries "
        "hit points, surges, action points and spent dailies from one to the "
        "next (#72)",
    )
    ap.add_argument(
        "--between", default="short", choices=("none", "short", "extended"),
        help="the rest the party takes between encounters, with --fights",
    )
    ap.add_argument(
        "--surprise",
        choices=("none", "party", "monsters"),
        default="none",
        help="who did not see it coming. A surprised creature grants combat "
        "advantage and can do nothing on the first round, which is the only "
        "way a rogue ever opens a fight with a sneak attack",
    )
    ap.add_argument(
        "--milestones", type=int, default=0, metavar="N",
        help="how many milestones the party has already reached today, for a "
        "single fight. With --fights this is derived instead -- every two "
        "completed encounters, Camille's ruling on #666 -- so a flag is only "
        "needed to pose one fight mid-day, which is what c.milestone()'s "
        "seven rows read",
    )
    ap.add_argument(
        "--rest",
        choices=("none", "short", "extended"),
        help="take a rest before the fight, which is the only way a daily "
        "power differs from an encounter one: a World never outlived a "
        "single fight, so nothing ever had to tell them apart",
    )
    args = ap.parse_args()

    if args.fights > 1:
        return _a_day(args)

    world, encounter = build(args.seed, args.level, args.scaling, args.monster_math)
    world.milestones = max(0, args.milestones)
    policy = DoctrinePolicy()
    install(world, encounter, {}, default=policy)

    caught: list[int] = []
    if args.surprise != "none":
        from combat_engine.engine.query import combatants, team
        from combat_engine.engine.types import Team

        losing = Team.PC if args.surprise == "party" else Team.ENEMY
        caught = [c for c in combatants(world) if team(world, c) is losing]
    if args.rest == "short":
        short_rest(world)
    elif args.rest == "extended":
        extended_rest(world)
    encounter.start(caught)
    while not encounter.finished and world.round <= args.rounds:
        actor = world.turn
        if actor is None:
            break
        take_turn(world, encounter, actor, policy)
        encounter.advance()

    if not args.quiet:
        print(world.bus.render())
        print()

    print(
        f"seed {args.seed}   level {args.level}   "
        f"encounter {getattr(world, 'paradigm', '?')}   "
        f"scaling {world.scaling.describe()}   "
        f"monsters {world.monster_math.describe()}"
    )
    print(f"rounds {world.round}   events {len(world.bus.log)}   winner {encounter.winner}")
    print()
    from combat_engine.engine import Health

    for eid in creatures(world):
        ident = world.get(eid, Ident)
        # `need`: every creature the grid yields has `Health`, so a `None`
        # here is a broken board rather than a branch -- and the f-string
        # below would raise on it anyway.
        health = world.need(eid, Health)
        state = "dead" if not alive(world, eid) else f"{health.hp}/{health.max_hp}"
        print(f"  {ident!s:<10} {state}")
    return 0


def _a_day(args: argparse.Namespace) -> int:
    """Several encounters against one party, which is what #72 is for.

    Written because the capability needs a caller. That issue opens by
    recording that `refresh_encounter_powers` was written, correct, and had
    **zero callers** -- so a short rest existed and nothing in the repository
    could perform one, which is exactly how the daily/encounter distinction
    stayed theoretical. A durable party with nothing fielding two fights would
    be the same mistake with a new name.

    One `Party`, a fresh `World` per fight, and the wear harvested back between
    them.
    """
    party = story.Party.of(story.PARTY, args.level, seed=args.seed)
    for n in range(1, args.fights + 1):
        fielded = story.field_encounter(
            args.seed + n, args.level, scaling=args.scaling,
            math=args.monster_math, party=party, paradigm=args.paradigm,
        )
        world = fielded.world
        if not fielded.enemies:
            raise SystemExit("no monster anywhere has all of its abilities written.")
        encounter = Encounter(world)
        # **How many fights are left, including this one.** `policy.doctrine.reserved`
        # prices a daily partly on this: one spent in the first of four fights has three
        # fights to regret it in and one spent in the last has none. This loop is the
        # only thing in the tree that knows, and without it the policy falls back to
        # `doctrine.DAY` -- which is the right default for a standalone fight but makes
        # every fight look like fight one of four, including the last.
        world.fights_left = args.fights - n + 1
        # **How many milestones the party has reached today**, which is the
        # other thing only this loop knows. Camille's ruling on #666: every
        # two completed encounters. `n` is 1-based and counts the fight about
        # to be played, so `n - 1` is the number finished.
        #
        # Set before `encounter.start()` arms anything, so a trait that reads
        # it at arming gets the right number -- `api/day.py` does the same
        # through its `on_fielded` hook and for the same reason.
        world.milestones = (n - 1) // 2
        policy = DoctrinePolicy()
        install(world, encounter, {}, default=policy)
        encounter.start()
        while not encounter.finished and world.round <= args.rounds:
            actor = world.turn
            if actor is None:
                break
            take_turn(world, encounter, actor, policy)
            encounter.advance()
        story.harvest(world, party)
        if not args.quiet:
            print(world.bus.render())
            print()
        print(f"-- fight {n}: rounds {world.round}   winner {encounter.winner}")
        for sheet in party.sheets:
            hp = "full" if sheet.hp is None else str(sheet.hp)
            surges = "full" if sheet.surges is None else str(sheet.surges)
            print(
                f"   {sheet.cls:<8} hp {hp:>5}   surges {surges:>4}   "
                f"action points {sheet.action_points}   spent {len(sheet.spent)}"
            )
        # As `api/day.py` has it: the dead leave the party, and every second
        # fight pays the living an action point. Before the rest, because an
        # extended one erases who died and starts the points again at 1.
        for slot in party.bury():
            print(f"   the hero in place {slot + 1} is dead and leaves the party")
        if not party.sheets:
            print("   nobody is left")
            break
        if n < args.fights and n % 2 == 0:
            for sheet in party.sheets:
                sheet.action_points += 1
            print("   -- a milestone: one more action point each")
        if n < args.fights and args.between != "none":
            party.rest(extended=args.between == "extended")
            print(f"   -- {args.between} rest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
