"""How much farther it is to walk than it looks, because of what is solid. #2299.

The AI measured every approach in a straight line, so a creature with a wall
between it and its enemy stood at the wall: the way round leads away first, and
scored less than standing still. Both sides did it, and the fight ran out of rounds.

**Extra steps and not steps**, so that a board with nothing in the way gives 0 and
every sum made with it stays what it was.

Creatures in the way are left out on purpose: they move. So is what the ground
costs, which has terms of its own.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine.components import Position
from combat_engine.engine.movement import phasing
from combat_engine.engine.query import squares

from . import threat as T

Square = tuple[int, int]

#: What one pillar on the exact diagonal costs. Where nothing costs more there is no
#: wall, so it is left out and an ordinary room plays as it did.
PILLAR = 1

#: The store on the board, beside `threat`'s own.
AROUND = "around"


def _store(world: Any) -> dict:
    """What is remembered, forgotten when something solid comes or goes."""
    store = T.memo(world, AROUND)
    solid, bridged = world.grid.blocking, world.grid.bridged
    now = (len(world.bus.log), len(solid), len(bridged))
    if store.get("asked") != now:
        if store.get("solid") != solid or store.get("bridged") != bridged:
            store.clear()
            store["solid"], store["bridged"] = set(solid), set(bridged)
        store["asked"] = now
        store["who"] = {}
    return store


def _off(at: int, goal: int, side: int) -> int:
    """How far one side of a body at `at` is from covering `goal`."""
    return max(goal - side + 1 - at, at - goal, 0)


def _steps(world: Any, store: dict, goal: Square, side: int) -> dict[Square, int]:
    """Steps from every square a body `side` squares wide fits in, to covering `goal`."""
    key = (goal, side)
    got = store.get(key)
    if got is not None:
        return got
    grid = world.grid
    fits = store.get(side)
    if fits is None:
        free = {(x, y) for x in range(grid.width) for y in range(grid.height)
                if grid.passable((x, y))}
        fits = store[side] = free if side == 1 else {
            (x, y) for x, y in free
            if all((x + i, y + j) in free for i in range(side) for j in range(side))}
    x, y = goal
    edge = [(x - i, y - j) for i in range(side) for j in range(side)]
    got = store[key] = dict.fromkeys(edge, 0)
    far = 0
    while edge:
        far += 1
        after = []
        for x, y in edge:
            for sq in ((x - 1, y - 1), (x, y - 1), (x + 1, y - 1), (x - 1, y),
                       (x + 1, y), (x - 1, y + 1), (x, y + 1), (x + 1, y + 1)):
                if sq not in got and sq in fits:
                    got[sq] = far
                    after.append(sq)
        edge = after
    return got


def detours(world: Any, actor: int, foe: int) -> dict[Square, int]:
    """The squares from which `actor` has farther to walk to `foe` than it looks,
    and by how many steps. Empty where nothing is in the way.

    A square with no way at all is left out, so that nobody is stopped from
    coming closer.
    """
    if not world.grid.blocking:
        return {}
    store = _store(world)
    who = store["who"]
    got = who.get((actor, foe))
    if got is not None:
        return got
    mine, theirs = world.get(actor, Position), world.get(foe, Position)
    if mine is None or theirs is None or phasing(world, actor):
        got = {}
    else:
        side, goal = mine.size.squares, theirs.square
        got = store.get(("far", goal, side))
        if got is None:
            got = {
                sq: more for sq, steps in _steps(world, store, goal, side).items()
                if (more := steps - max(_off(sq[0], goal[0], side),
                                        _off(sq[1], goal[1], side)))}
            if max(got.values(), default=0) <= PILLAR:
                got = {}
            store["far", goal, side] = got
    who[actor, foe] = got
    return got


def extra(world: Any, actor: int, sq: Square | None, foe: int) -> int:
    """Steps `actor` must add to the straight line to walk from `sq` to `foe`."""
    return detours(world, actor, foe).get(sq, 0)


def walled_off(world: Any, actor: int, sq: Square | None, foe: int) -> bool:
    """Is something solid between `sq` and `foe`, with a longer way round it?"""
    return sq in detours(world, actor, foe) and not any(
        world.grid.line_of_effect(sq, at) for at in squares(world, foe))
