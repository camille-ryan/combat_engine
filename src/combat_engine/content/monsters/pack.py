"""What one of a kind does when another of its kind charges, or falls."""

from __future__ import annotations

from collections.abc import Callable

from combat_engine.engine.components import Ident
from combat_engine.engine.ecs import World
from combat_engine.engine.events import AttackDeclared, Dropped, PowerUsed
from combat_engine.engine.query import distance_between, team


def kin_charges(ref: str, radius: int = 5) -> Callable[[World, int, AttackDeclared], bool]:
    """"One other of them within 5 squares can charge a target that it charges."

    Asked by the other one: nobody takes an immediate action on its own turn, so the
    one that charges could never use it. One answers a charge, and not all of them:
    the answer is a charge too, and nobody answers that.
    """

    def check(world: World, me: int, ev: AttackDeclared) -> bool:
        mate = ev.attacker
        mine, theirs = world.get(me, Ident), world.get(mate, Ident)
        if (mate, ref) in world.in_flight:
            return False
        if (mate == me or not ev.charge or mine is None or theirs is None
                or mine.ref != theirs.ref or team(world, mate) is not team(world, me)):
            return False
        taken = any(isinstance(e, PowerUsed) and e.power == ref and e.trigger is ev
                    for e in world.bus.log)
        return not taken and distance_between(world, me, mate) <= radius

    return check


#: The stat blocks their cards call by one family word, which no type line has: "any <one>
#: within 10 squares drops to 0 hit points" is any of these. #2388.
HIVE = frozenset({"m1065", "m2797", "m2798", "m2799", "m2800", "m2801", "m4313"})


def of_the_hive(world: World, who: int) -> bool:
    ident = world.get(who, Ident)
    return ident is not None and ident.ref in HIVE


def hive_falls(radius: int = 10) -> Callable[[World, int, Dropped], bool]:
    """Another of the hive drops within this far, on whichever side."""

    def check(world: World, me: int, ev: Dropped) -> bool:
        return (ev.actor != me and of_the_hive(world, ev.actor)
                and distance_between(world, me, ev.actor) <= radius)

    return check
