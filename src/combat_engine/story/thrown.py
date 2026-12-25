"""A thing in the room turned on whoever is there, by the page's numbers. #2165.

A catapult on the wall, a brazier knocked over. `Danger` says what it does to a
creature, and this says where it lands and when it is worth doing. **It strikes
friends as well**, as the pages say.

The spot is picked here, for a person too: they are asked with the names of
whom it would catch, and may say no.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from combat_engine.engine.components import Ident, Side
from combat_engine.engine.ecs import World
from combat_engine.engine.grid import Square, blast_placements, spread
from combat_engine.engine.query import alive, combatants, squares, unseen_by
from combat_engine.engine.zones import Zone

from . import danger as danger_mod
from .danger import Danger

#: The computer throws one when it catches this many more foes than friends.
#: Ours: one creature hit is what an ordinary attack does.
WORTH = 2


@dataclass(frozen=True)
class Thrown:
    """What it does, and over what."""

    does: Danger
    #: Squares on a side, touching the hero who tips it over. Or else `burst`.
    blast: int = 0
    #: Squares around any spot on the map.
    burst: int = 0
    #: A sort of damage: ground that deals it is put out where this lands.
    puts_out: str = ""


@dataclass(frozen=True)
class Aim:
    """One place to throw it, and whom it catches."""

    area: frozenset[Square]
    foes: tuple[int, ...] = ()
    friends: tuple[int, ...] = ()

    @property
    def gain(self) -> int:
        return len(self.foes) - len(self.friends)


def best(world: World, actor: int, thrown: Thrown) -> Aim | None:
    """The spot that catches the most foes for the fewest friends, if any.

    Only by whom the hero can see: one that is hidden is hit if it is there,
    and nobody is told beforehand.
    """
    here = squares(world, actor)
    side = world.need(actor, Side).team
    who = {e: squares(world, e) for e in combatants(world) if alive(world, e)}
    foes = [e for e in who if world.need(e, Side).team is not side
            and not unseen_by(world, actor, e)]
    friends = [e for e in who if world.need(e, Side).team is side]
    grid = world.grid
    if thrown.blast:
        areas = [(frozenset(here), a) for a in
                 blast_placements(frozenset(here), thrown.blast).values()]
    else:
        near = spread(frozenset(sq for e in foes for sq in who[e]), thrown.burst)
        areas = [(frozenset({c}), spread({c}, thrown.burst)) for c in near
                 if grid.inside(c) and c not in grid.blocking]
    out = []
    for start, area in areas:
        open_ = frozenset(
            sq for sq in area if grid.inside(sq) and sq not in grid.blocking
            and any(sq == s or grid.line_of_effect(s, sq) for s in start))
        aim = Aim(open_, tuple(e for e in foes if who[e] & open_),
                  tuple(e for e in friends if who[e] & open_))
        if aim.foes:
            out.append(aim)
    return max(out, key=lambda a: (a.gain, len(a.foes), sorted(a.area)), default=None)


def let_go(world: World, thrown: Thrown, aim: Aim) -> list[int]:
    """Strike everybody in the area, once each. Returns whom."""
    source = world.spawn(Ident(ref=f"z:{thrown.does.name}"))
    struck = [e for e in combatants(world)
              if alive(world, e) and squares(world, e) & aim.area]
    for eid in struck:
        if alive(world, eid):
            danger_mod.hit(world, thrown.does, source, eid, aim.area)
    if thrown.puts_out:
        for _, held in list(world.each(Zone)):
            if held.hindering_type == thrown.puts_out:
                held.squares = held.squares - aim.area
        world.zones.refresh()       # whoever stood there is out of it now
    return struck


def read(raw: Any, where: str, problems: list[str]) -> Thrown | None:
    before = len(problems)
    if not isinstance(raw, dict):
        problems.append(f"{where}: 'throws' is an object with a name, what is seen "
                        "('says'), a 'blast' or a 'burst', and what it does")
        return None
    mine = {k: raw.get(k, 0) for k in ("blast", "burst")}
    out = str(raw.get("puts_out", "")).strip().lower()
    rest = {k: v for k, v in raw.items() if k not in (*mine, "puts_out")}
    if odd := sorted(set(rest) - {"name", "says", "attack", "against", "damage", "type",
                                  "half", "ongoing", "leaves", "until", "prone", "push"}):
        problems.append(f"{where}: a thrown thing does not know {', '.join(odd)}")
        return None
    if any(type(n) is not int or n < 0 for n in mine.values()) \
            or bool(mine["blast"]) == bool(mine["burst"]):
        problems.append(f"{where}: one of 'blast' and 'burst', in squares")
    if out and out not in danger_mod.KINDS:
        problems.append(f"{where}: puts_out {out!r} is not a sort of damage")
    does = danger_mod.read({**rest, "when": [danger_mod.ENTER]}, where, problems)
    if len(problems) > before or does is None:
        return None
    return Thrown(does, puts_out=out, **mine)
