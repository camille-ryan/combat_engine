"""Walls and fences on the lines between a drawn map's squares. #2416.

Straight runs, each between two corners of the grid::

    "lines": [{"from": [3, 2], "to": [3, 8], "is": "wall"},
              {"from": [3, 8], "to": [6, 8], "is": "fence", "what": "cage bars"}]

A corner is counted from 0 at the top left, so square (x, y) lies between the corners
(x, y) and (x + 1, y + 1), and the first run above stands between columns 2 and 3 along
rows 2 to 7. A wall stops walking and sight, a fence only walking. A wall with a turn in it
is two runs that meet. A `door`, or a `portcullis` one sees through, is one run, with the
words a door on a square has.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from combat_engine.engine import World
from combat_engine.engine.grid import HUNG, LINES
from combat_engine.engine.types import Team

if TYPE_CHECKING:
    from .battlemap import Leaf

Square = tuple[int, int]
Sides = frozenset[tuple[Square, Square]]

STAY = tuple(kind for kind in LINES if kind not in HUNG)


def crosses(sides: Collection[tuple[Square, Square]], a: Square, b: Square) -> bool:
    """Is the step between these two, which touch, over one of these?

    A step from corner to corner is, by any line that ends in that corner or passes it.
    """
    if not sides:
        return False
    c, d = (a[0], b[1]), (b[0], a[1])
    pairs = ((a, b),) if c in (a, b) else ((a, c), (a, d), (b, c), (b, d))
    return any((min(p), max(p)) in sides for p in pairs)


@dataclass(frozen=True)
class Hung:
    """A door on a line."""

    sides: Sides
    kind: str
    what: str
    leaf: Leaf


@dataclass(frozen=True)
class Lines:
    #: The two squares, the first of them left of or above the other, the sort, and what
    #: the page calls it.
    edges: tuple[tuple[Square, Square, str, str], ...]
    doors: tuple[Hung, ...] = ()

    def lay(self, world: World) -> None:
        for a, b, kind, what in self.edges:
            world.grid.draw(a, b, kind, what)
        for door in self.doors:
            leaf = door.leaf
            world.grid.hang_between(
                door.sides, kind=door.kind, what=door.what, shut=not leaf.open,
                locked=leaf.locked, stuck=leaf.stuck, breaks=leaf.breaks, barred=leaf.barred,
                keys=Team.ENEMY if leaf.theirs else None)

    def shuts(self, a: Square, b: Square, *, doors: bool = False) -> bool:
        """Is the step between these two stopped by one? By a door as well, if asked."""
        sides = {(p, q) for p, q, *_ in self.edges}
        if doors:
            sides.update(*(door.sides for door in self.doors))
        return crosses(sides, a, b)


def read(said: Any, rows: list[str], wrong: Callable[[str], None],
         leaf: Callable[[dict[str, Any]], Leaf | None]) -> Lines | None:
    if said is None:
        return None
    wide, high = len(rows[0]), len(rows)
    if not isinstance(said, list) or not said:
        wrong("the lines are a list of runs, each 'from' one corner 'to' another")
        return None
    out: dict[tuple[Square, Square], tuple[str, str]] = {}
    hung: list[Hung] = []
    for one in said:
        ends = [one.get(k) for k in ("from", "to")] if isinstance(one, dict) else []
        rest = {k: v for k, v in one.items() if k not in ("from", "to", "what")} if ends else {}
        kind = str(rest.get("is"))
        way = leaf(rest) if kind in HUNG else None
        if (not ends or kind not in LINES or (way is None if kind in HUNG else len(rest) > 1)
                or not all(isinstance(e, list) and len(e) == 2
                           and all(type(n) is int for n in e) for e in ends)
                or not str(one.get("what", kind)).strip()
                or (kind in STAY and LINES[kind] and "what" not in one)):
            wrong(f"a line goes 'from' one corner 'to' another, each [across, down], and "
                  f"'is' {', '.join(LINES)}, with 'what' it is if one sees through it, and "
                  f"a door's words if it opens; got {one!r}")
            continue
        (x, y), (to_x, to_y) = sorted(ends)
        if (x == to_x) == (y == to_y):
            wrong(f"the line from {[x, y]} to {[to_x, to_y]} isn't straight along the squares")
        elif not (0 < x < wide and y >= 0 and to_y <= high if x == to_x
                  else 0 < y < high and x >= 0 and to_x <= wide):
            wrong(f"the line from {[x, y]} to {[to_x, to_y]} has no squares on both its sides")
        else:
            run = ([((x - 1, n), (x, n)) for n in range(y, to_y)] if x == to_x
                   else [((n, y - 1), (n, y)) for n in range(x, to_x)])
            what = str(one.get("what", "")).strip()
            for a, b in run:
                if (a, b) in out:
                    wrong(f"two lines stand between {a} and {b}")
                out[a, b] = kind, what
            if way is not None:
                hung.append(Hung(frozenset(run), kind, what, way))
    return Lines(tuple((a, b, *kind) for (a, b), kind in out.items() if kind[0] in STAY),
                 tuple(hung))
