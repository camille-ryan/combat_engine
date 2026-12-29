"""Something a hero does in the room that weakens a foe for good. #2571.

One page has the party bring what was cut from a monster back to four marked places. Each
costs an action there, takes hit points off it at once, and lowers one of its numbers. The
XP it prints counts on the party doing so.

**The page's numbers, and to the end of the fight.** The computer's heroes walk there for it.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from combat_engine.engine.components import Condition, Mod, Mods
from combat_engine.engine.ecs import World
from combat_engine.engine.grid import Square
from combat_engine.engine.movement import walk
from combat_engine.engine.query import alive, can_act, is_, squares
from combat_engine.engine.resolve import deal_damage
from combat_engine.engine.turns import Encounter
from combat_engine.engine.types import DEFENCES, ActionType

#: What can be lowered, and what `Mods` calls it.
LOWERS = {"attacks": ("attack",), "damage": ("damage",),
          "defences": tuple(d.value for d in DEFENCES)}


@dataclass(frozen=True)
class Weakens:
    #: By the scene's name for it.
    foe: str
    says: str
    #: Hit points it loses at once.
    hurt: int = 0
    #: What is taken off which of `LOWERS`.
    less: tuple[tuple[str, int], ...] = ()


def whom(world: World, weakens: Weakens) -> list[int]:
    from .quits import Part  # which reads `module`, which reads this

    return [e for e, part in world.each(Part)
            if part.name.lower() == weakens.foe.lower() and alive(world, e)]


def strike(world: World, actor: int, weakens: Weakens, what: str) -> None:
    for eid in whom(world, weakens):
        mods = world.get(eid, Mods) or world.add(eid, Mods())
        mods.items += [Mod(key, -by, label=what)
                       for name, by in weakens.less for key in LOWERS[name]]
        if weakens.hurt:
            deal_damage(world, actor, eid, weakens.hurt, detail=what, from_attack=False)


def walk_to(encounter: Encounter, actor: int, there: Collection[Square], then: ActionType) -> None:
    """The computer's hero goes to one of these squares, if a move gets it there through
    nothing that hurts, and leaves it the action it goes for."""
    from combat_engine.engine.cast import Cast

    world = encounter.world
    if (not can_act(world, actor) or is_(world, actor, Condition.DAZED)
            or then is ActionType.MOVE or not encounter.can_spend(actor, then)
            or not encounter.can_spend(actor, ActionType.MOVE)):
        return
    paths = world.reachable_paths(actor, Cast(world, actor, "").speed_of(actor))
    hurts = {sq for _, zone in world.zones.all() if zone.hindering for sq in zone.squares}
    near = [sq for sq in sorted(paths) if sq in there and sq not in squares(world, actor)
            and hurts.isdisjoint({sq, *paths[sq]})]
    if near and encounter.spend(actor, ActionType.MOVE, purpose="obstacle: on the way"):
        walk(world, actor, paths[min(near, key=lambda sq: len(paths[sq]))])


def read(raw: Any, where: str, foes: Collection[str], problems: list[str]) -> Weakens | None:
    def bad(said: str) -> None:
        problems.append(f"{where}: weakens {said}")

    if not isinstance(raw, dict) or not {"foe", "says"} <= set(raw):
        return bad("is an object with the 'foe' and what the players are told ('says')")
    if odd := sorted(set(raw) - {"foe", "says", "hurt", *LOWERS}):
        return bad(f"does not know {', '.join(odd)}")
    foe, says = str(raw["foe"]).strip(), str(raw["says"]).strip()
    if foe.lower() not in {f.lower() for f in foes}:
        return bad(f"{foe!r}, and no foe here is called that")
    numbers = {k: raw[k] for k in ("hurt", *LOWERS) if k in raw}
    if not says or not numbers or any(type(n) is not int or n < 1 for n in numbers.values()):
        return bad(f"by one or more of hurt, {', '.join(LOWERS)}: what is taken off, "
                   "each a number from 1, and says so in 'says'")
    return Weakens(foe, says, numbers.pop("hurt", 0), tuple(numbers.items()))
