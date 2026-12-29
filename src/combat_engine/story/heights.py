"""How high each square of a drawn map is: ledges, stairs, pits. #2360.

Written like a map's `floor`, as rows and a key of its own::

    "heights": {"rows": ["......", "..hh..", "..s...", "....pp"],
                "key": {"h": {"feet": 10, "climb": 20},
                        "s": {"feet": 5, "slope": true},
                        "p": {"feet": -20, "climb": 15, "fall": "2d10"}}}

A dot is level with the board. `feet` is above it, or below with a minus. A `slope` is
walked, one square of height at a time. `climb` is the page's Athletics number for the side
of a ledge or a pit, 0 for a ladder; without it the engine asks for its own. `fall` is the
damage of landing there, only where the page prints another than 1d10 for each 10 feet.

A thing nobody stands on has no height, so a pillar on a ledge may lie under the ledge's
letter.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from typing import Any

from combat_engine.engine import World
from combat_engine.engine.components import Position
from combat_engine.engine.grid import neighbours

Square = tuple[int, int]

#: Feet on a side of a square, and so what one step of height is.
SQUARE = 5
LEVEL = "."
HARDEST = 40


@dataclass(frozen=True)
class Heights:
    """What the grid is told, square by square."""

    #: In squares above the board, or below it. Only those that aren't level with it.
    floor: tuple[tuple[Square, int], ...]
    slopes: frozenset[Square]
    #: On the high side of each, as the grid wants it.
    climbs: tuple[tuple[Square, int], ...]
    landings: tuple[tuple[Square, str], ...]

    def lay(self, world: World) -> None:
        world.grid.elevation.update(self.floor)
        world.grid.slopes |= self.slopes
        world.grid.climbs.update(self.climbs)
        world.grid.landings.update(self.landings)


def settle(world: World, who: Iterable[int] | None = None) -> None:
    """Whoever was just put down stands on the floor there. Everybody, if not said."""
    if not world.grid.elevation:
        return
    for eid in [e for e, _ in world.each(Position)] if who is None else who:
        at = world.need(eid, Position)
        at.height = world.grid.stand(at.squares)


def read(said: Any, rows: list[str], shut: Collection[Square],
         wrong: Callable[[str], None]) -> Heights | None:
    """`shut` is every square nobody can stand on."""
    if said is None:
        return None
    if (not isinstance(said, dict) or set(said) != {"rows", "key"}
            or not isinstance(said["rows"], list) or not isinstance(said["key"], dict)
            or not all(isinstance(r, str) for r in said["rows"])
            or [len(r) for r in said["rows"]] != [len(r) for r in rows]
            or set("".join(said["rows"])) - {LEVEL} != set(said["key"])):
        wrong("the heights are rows as big as the map's, and a key for each letter in "
              f"them but {LEVEL!r}, which is level")
        return None
    fine = True
    for letter, one in said["key"].items():
        if (not isinstance(one, dict) or set(one) - {"feet", "slope", "climb", "fall"}
                or type(one.get("feet")) is not int or one["feet"] % SQUARE
                or one.get("slope", True) is not True
                or type(one.get("climb", 0)) is not int
                or not 0 <= one.get("climb", 0) <= HARDEST
                or not re.fullmatch(r"\d+(d\d+)?([+-]\d+)?", str(one.get("fall", "0")))
                or (set(one) == {"feet"} and not one["feet"])):
            wrong(f"height {letter!r} has 'feet', in steps of {SQUARE} and with a minus "
                  "for a pit, and may have 'slope' (true), 'climb' (the Athletics number, "
                  "0 for a ladder) and 'fall' (dice, or \"0\")")
            fine = False
    if not fine:
        return None
    at = {(x, y): said["key"][letter] for y, row in enumerate(said["rows"])
          for x, letter in enumerate(row) if letter != LEVEL and (x, y) not in shut}
    for letter in sorted(set(said["key"])):
        if not any(one is said["key"][letter] for one in at.values()):
            wrong(f"height {letter!r} is only where nobody can stand")
    floor = {sq: one["feet"] // SQUARE for sq, one in at.items()}
    slopes = {sq for sq, one in at.items() if "slope" in one}

    def beside(sq: Square) -> list[Square]:
        return [n for n in neighbours(sq) if n not in shut
                and 0 <= n[0] < len(rows[0]) and 0 <= n[1] < len(rows)]

    left = set(slopes)
    while left:
        stairs, edge = set(), {min(left)}
        while edge:
            stairs |= edge
            edge = {n for sq in edge for n in beside(sq)} & left - stairs
        left -= stairs
        ends = {floor.get(n, 0) for sq in stairs for n in beside(sq)
                if n not in slopes and abs(floor.get(n, 0) - floor.get(sq, 0)) <= 1}
        if len(ends) < 2 and not any(
                x in (0, len(rows[0]) - 1) or y in (0, len(rows) - 1) for x, y in stairs):
            wrong(f"the slope at {min(stairs)}, counted from 0 at the top left, joins no "
                  f"two heights: one walks {SQUARE} feet up or down with each square")
    climbs = {sq: one["climb"] for sq, one in at.items()
              if "climb" in one and one["feet"] >= 0}
    # A pit's number is about its sides, which the grid keeps on the squares round it.
    round_it: dict[Square, list[int]] = {}
    for sq, one in at.items():
        for n in beside(sq) if "climb" in one and one["feet"] < 0 else ():
            if n not in climbs and floor[sq] < floor.get(n, 0) <= 0:
                round_it.setdefault(n, []).append(one["climb"])
    climbs |= {sq: 0 if 0 in asked else max(asked) for sq, asked in round_it.items()}
    return Heights(tuple((sq, up) for sq, up in floor.items() if up), frozenset(slopes),
                   tuple(climbs.items()),
                   tuple((sq, str(one["fall"])) for sq, one in at.items() if "fall" in one))
