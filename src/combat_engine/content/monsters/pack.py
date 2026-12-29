"""One of a kind charges, and another of its kind goes at the same foe."""

from __future__ import annotations

from collections.abc import Callable

from combat_engine.engine.components import Ident
from combat_engine.engine.ecs import World
from combat_engine.engine.events import AttackDeclared, PowerUsed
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
