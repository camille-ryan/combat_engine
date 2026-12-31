"""An attack an interrupt has made impossible is lost. #2694.

> *"If an interrupt invalidates a triggering action, the triggering action is lost. [...]
> If the enemy can no longer reach her, its attack action is lost."*

Asked just before and just after one interrupt is used, and only a changed answer counts.
Many rows strike from where a plain test of reach says they can't (a zone, a trap, a second
attack with its own range, a blow by something already dead), and those must go on landing.
"""

from __future__ import annotations

from collections.abc import Iterable
from copy import copy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .components import Position
from .query import alive, distance_between, line_of_effect, squares
from .types import ActionType

if TYPE_CHECKING:
    from .ecs import World
    from .grid import Square

INTERRUPTS = frozenset({ActionType.IMMEDIATE_INTERRUPT, ActionType.OPPORTUNITY})
_AREAS = frozenset({"close_burst", "close_blast", "area_burst", "wall"})


@dataclass
class Way:
    """How one attack gets to whoever it is aimed at."""

    attacker: int
    power: str
    branch: int = 0
    augment: int = 0
    #: The squares an area covers, as they were when it was used.
    area: frozenset[Square] = frozenset()
    #: Everybody this use is aimed at. One of them may leave before its own turn comes.
    among: tuple[int, ...] = ()
    #: Whom an interrupt has put out of reach. Shared by every attack of one use.
    gone: set[int] = field(default_factory=set)

    def reaches(self, world: World, target: int) -> bool:
        from .dsl import _apparent, _reach_of, get, origins, reach_of

        row, me = get(self.power), self.attacker
        if row is None or world.get(target, Position) is None:
            return False
        shape = reach_of(world, me, row, self.branch, self.augment)
        if shape.kind in _AREAS:
            return bool(squares(world, target) & self.area)
        if shape.kind not in ("melee", "ranged") or world.get(me, Position) is None:
            return False
        far = _reach_of(world, me, shape, row.ref)
        return any(
            (_apparent(world, me, target, row.ref, shape.kind) if eye == me
             else distance_between(world, eye, target)) <= far
            and line_of_effect(world, eye, target)
            for eye in origins(world, me, shape, row))


@dataclass
class Before:
    """What was true of a blow before one interrupt was used."""

    stood: bool
    landing: bool
    reached: frozenset[int]


def _blow(ev: Any) -> Any:
    # Not `or`: a result that didn't hit is false.
    result = getattr(ev, "result", None)
    return getattr(ev, "blow", None) if result is None else result


def _landing(world: World, ev: Any) -> bool:
    """Does it hit as things stand? A defence raised after the roll is only read later."""
    from .events import AttackRolled
    from .resolve import _mods, defence, settle

    result = _blow(ev)
    if not isinstance(ev, AttackRolled) or not result.hit:
        return bool(result.hit)
    now = copy(result)
    now.target_defence = defence(world, ev.target, ev.vs, ev.ctx)
    settle(now, floor=20 - _mods(world, ev.attacker, "crit_range", ev.ctx))
    return now.hit


def before(world: World, ev: Any, cost: ActionType) -> Before | None:
    way = getattr(_blow(ev), "way", None)
    if way is None or cost not in INTERRUPTS:
        return None
    return Before(alive(world, way.attacker), _landing(world, ev), frozenset(
        t for t in {ev.target, *way.among} if way.reaches(world, t)))


def after(world: World, ev: Any, was: Before | None) -> None:
    """Lose the blow if that interrupt made it impossible."""
    if was is None:
        return
    result = _blow(ev)
    way: Way = result.way
    left = {t for t in was.reached if not way.reaches(world, t)}
    way.gone |= left
    if ev.cancelled:
        return
    if was.stood and not alive(world, way.attacker):
        lose(world, ev, "the attacker is down")
    # A card that turned it into a miss may let its user step away for that, and the miss
    # still happened.
    elif ev.target in left and not (was.landing and not _landing(world, ev)):
        lose(world, ev, "out of reach")


def still_reached(world: World, ev: Any, who: int, spots: Iterable[Square]) -> set[Square]:
    """Of `spots`, those where this blow could still get to `who`, asked before they move.

    Empty when it can't say, and so no promise that the others are safe: a trap or a zone
    strikes, or the blow couldn't be traced to them where they stand. #2703.
    """
    way, stands = getattr(_blow(ev), "way", None), world.get(who, Position)
    if way is None or stands is None or not way.reaches(world, who):
        return set()
    here, found = stands.square, set()
    try:
        for spot in spots:
            stands.square = spot
            if way.reaches(world, who):
                found.add(spot)
    finally:
        stands.square = here
    return found


def left_already(world: World, way: Way, target: int) -> bool:
    """Was this one put out of reach before the attack on it was even made?"""
    if target in way.gone and way.reaches(world, target):
        way.gone.discard(target)
    return target in way.gone


def lose(world: World, ev: Any, why: str) -> None:
    from .events import Note

    result = _blow(ev)
    result.lost, result.cancelled, result.hit, result.critical = why, True, False, False
    ev.cancelled, ev.reason = True, f"lost: {why}"
    world.bus.emit(Note(text=f"{result.way.attacker}'s attack on {ev.target} is lost: {why}"))
