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

from combat_engine.engine.actions import door_held
from combat_engine.engine.components import Position
from combat_engine.engine.grid import distance
from combat_engine.engine.movement import phasing
from combat_engine.engine.query import squares

from . import threat as T

Square = tuple[int, int]

NONE: frozenset[Square] = frozenset()

#: The store on the board, beside `threat`'s own.
AROUND = "around"


def _store(world: Any) -> dict:
    """What is remembered, forgotten when something solid comes or goes."""
    store = T.memo(world, AROUND)
    solid, bridged = world.grid.blocking, world.grid.bridged
    now = (len(world.bus.log), len(solid), len(bridged))
    if store.get("asked") != now:
        doors = [(d.squares, d.shut, d.barred, d.broken) for d in world.grid.doors]
        doors.append(set(world.grid.locked))
        if (store.get("solid") != solid or store.get("bridged") != bridged
                or store.get("doors") != doors):
            store.clear()
            store["solid"], store["bridged"] = set(solid), set(bridged)
            store["doors"] = doors
        store["asked"] = now
    return store


def _ways(world: Any, actor: int, *, locked: bool, without: Any = None,
          ) -> frozenset[Square]:
    """The squares of shut doors that count as a way through for `actor`. #2300."""
    return frozenset(
        sq for d in world.grid.doors
        if d.shut and d is not without
        and (locked or d.stuck or not door_held(world, actor, d))
        for sq in d.squares)


def _off(at: int, goal: int, side: int) -> int:
    """How far one side of a body at `at` is from covering `goal`."""
    return max(goal - side + 1 - at, at - goal, 0)


def _steps(world: Any, store: dict, goal: Square, side: int,
           ways: frozenset[Square] = NONE) -> dict[Square, int]:
    """Steps from every square a body `side` squares wide fits in, to covering `goal`.

    `ways` are solid squares to walk through all the same: doors it could open.
    """
    key = (goal, side, ways)
    got = store.get(key)
    if got is not None:
        return got
    grid = world.grid
    fits = store.get((side, ways))
    if fits is None:
        free = {(x, y) for x in range(grid.width) for y in range(grid.height)
                if (x, y) in ways or grid.passable((x, y))}
        fits = store[side, ways] = free if side == 1 else {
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


def extra(world: Any, actor: int, sq: Square | None, foe: int) -> int:
    """Steps `actor` must add to the straight line to walk from `sq` to `foe`.

    0 where there is no way at all, so that nobody is stopped from coming closer.
    A shut door is a way through, and a locked one only if there is no other.
    """
    got = _extra(world, actor, sq, foe, _ways(world, actor, locked=False))
    if got is None and world.grid.doors:
        got = _extra(world, actor, sq, foe, _ways(world, actor, locked=True))
    return got or 0


def _extra(world: Any, actor: int, sq: Square | None, foe: int,
           ways: frozenset[Square]) -> int | None:
    """As `extra`, through `ways`. `None` where there is no way."""
    if not world.grid.blocking or sq is None or phasing(world, actor):
        return 0
    mine, theirs = world.get(actor, Position), world.get(foe, Position)
    if mine is None or theirs is None:
        return 0
    side, goal = mine.size.squares, theirs.square
    steps = _steps(world, _store(world), goal, side, ways).get(sq)
    if steps is None:
        return None
    return steps - max(_off(sq[0], goal[0], side), _off(sq[1], goal[1], side))


def walled_off(world: Any, actor: int, sq: Square | None, foe: int) -> bool:
    """Is something solid between `sq` and `foe`, with a longer way round it?

    A shut door counts though it is on the shortest way: nobody strikes through it.
    """
    return (extra(world, actor, sq, foe) > 0 or bool(_ways(world, actor, locked=True))) and not any(
        world.grid.line_of_effect(sq, at) for at in squares(world, foe))


def opens_up(world: Any, actor: int, sq: Square | None, foes: list[int],
             door: Any) -> int:
    """How many steps nearer the nearest of `foes` comes once `door` is open. #2300.

    Never more than a turn's walk, which is what is asked for where there is no
    other way at all.
    """
    from combat_engine.engine.query import speed

    if sq is None or not foes:
        return 0
    others = _ways(world, actor, locked=False, without=door)
    walk = max(1, speed(world, actor))
    through = shut = None
    for foe in foes:
        at = world.need(foe, Position).square
        line = distance(sq, at)
        open_ = _extra(world, actor, sq, foe, others | door.squares)
        round_ = _extra(world, actor, sq, foe, others)
        if open_ is not None:
            through = min(line + open_, through if through is not None else line + open_)
        if round_ is not None:
            shut = min(line + round_, shut if shut is not None else line + round_)
    if through is None:
        return 0
    return walk if shut is None else max(0, min(walk, shut - through))
