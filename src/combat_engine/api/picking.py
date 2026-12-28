"""Whom a power on "up to N creatures" may be used on, and the player's own pick. #2461.

The menu lists such a power once, with whoever comes first on the board. The page asks for
the creatures one by one and sends back the ones picked, which are held to the same two
questions the engine asked when it listed the power: who can be aimed at, and who may stand
beside whom.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from combat_engine.engine import World, get
from combat_engine.engine.actions import Action
from combat_engine.engine.dsl import Target, aim_points, candidates, pick_targets, target_of
from combat_engine.engine.grid import Square


@dataclass(frozen=True)
class Choice:
    """At most `most` out of `pool`."""

    most: int
    pool: tuple[int, ...]
    line: Target

    def fits(self, world: World, whom: Sequence[int]) -> bool:
        """May the power be used on exactly these?"""
        return (0 < len(set(whom)) == len(whom) and set(whom) <= set(self.pool)
                and pick_targets(world, list(whom), self.line) == list(whom))

    def beside(self, world: World) -> dict[int, list[int]]:
        """For each, who may be picked along with them. Empty where anybody may."""
        with_them = {e: [o for o in self.pool if o != e and self.fits(world, (e, o))]
                     for e in self.pool}
        free = all(len(mates) == len(self.pool) - 1 for mates in with_them.values())
        return {} if free else with_them


def choice(world: World, actor: int | None, action: Action) -> Choice | None:
    """What there is to pick for this option. None where nothing is."""
    if actor is None or action.kind != "power" or not action.targets:
        return None
    p = get(action.ref)
    if p is None or not p.is_attack_at(action.augment):
        return None
    line = target_of(world, actor, p, action.augment)
    if line.everyone or line.count < 2:
        return None
    pool = candidates(world, actor, p, action.origin, action.branch, action.augment)
    return Choice(line.count, tuple(pool), line) if len(pool) > 1 else None


def aimed(world: World, actor: int, action: Action, whom: Sequence[int]) -> Action:
    """The same option on the ones the player picked."""
    found = choice(world, actor, action)
    if found is None or not found.fits(world, whom):
        raise LookupError("That power cannot be used on those.")
    return replace(action, targets=tuple(whom))


def laid(world: World, actor: int, ways: Sequence[Action], square: Square) -> Action | None:
    """The first of these ways of using an area power that may be centred on this square,
    centred there. The menu lists few of the empty ones. #2315."""
    for way in ways:
        p = get(way.ref)
        if p is None or square not in aim_points(world, actor, p, way.augment):
            continue
        caught = candidates(world, actor, p, square, way.branch, way.augment)
        line = target_of(world, actor, p, way.augment)
        if not line.everyone and len(caught) > line.count:
            raise LookupError("It can't hit everybody there. Click one of them.")
        return replace(way, origin=square, targets=tuple(caught))
    return None
