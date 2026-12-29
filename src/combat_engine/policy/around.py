"""How much farther it is to walk than it looks, because of what is solid. #2299.

The AI measured every approach in a straight line, so a creature with a wall
between it and its enemy stood at the wall: the way round leads away first, and
scored less than standing still. Both sides did it, and the fight ran out of rounds.

**Extra steps and not steps**, so that a board with nothing in the way gives 0 and
every sum made with it stays what it was.

Creatures in the way are left out on purpose: they move. A gate is a creature to the
engine and doesn't, so it counts as solid. #2349. What the ground costs
is left out as well, as it has terms of its own.

A wall or a fence on the line between two squares is in the way too, and so is a side too
steep to step up, or a drop that hurts. #2416, #2360.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine.actions import door_held
from combat_engine.engine.components import Barrier, Position
from combat_engine.engine.grid import CLIMB_DC, _meeting
from combat_engine.engine.grid import side as shared
from combat_engine.engine.movement import blocks_entry, drops, phasing, sheer
from combat_engine.engine.query import speed, squares
from combat_engine.engine.skills import modifier

from . import threat as T

Square = tuple[int, int]

#: The most one pillar costs a body one square wide, now that nobody cuts its corner.
#: Where nothing costs more there is no wall, so it is left out.
PILLAR = 2

NONE: frozenset[Square] = frozenset()

#: The store on the board, beside `threat`'s own.
AROUND = "around"


def _store(world: Any) -> dict:
    """What is remembered, forgotten when something solid comes or goes."""
    store = T.memo(world, AROUND)
    solid, bridged = world.grid.blocking, world.grid.bridged
    edges, floor = world.grid.edges, world.grid.elevation
    now = (len(world.bus.log), len(solid), len(bridged), len(edges), len(floor))
    if store.get("asked") != now:
        doors: list = [(d.squares, d.sides, d.shut, d.stuck, d.barred, d.lock)
                       for d in world.grid.doors]
        doors.append(set(world.grid.locked))
        if (store.get("solid") != solid or store.get("bridged") != bridged
                or store.get("doors") != doors or store.get("edges") != edges
                or store.get("floor") != floor):
            store.clear()
            store["edges"], store["floor"] = dict(edges), dict(floor)
            store["solid"], store["bridged"] = set(solid), set(bridged)
            store["doors"] = doors
        store["asked"] = now
        store["who"] = {}
    return store


def _through(door: Any) -> frozenset:
    """What a door stands in: its squares, or the sides of one on a line. #2416."""
    return door.sides or door.squares


def _ways(world: Any, actor: int, *, locked: bool, without: Any = None) -> frozenset:
    """The squares and sides of shut doors that count as a way through for `actor`. #2300."""
    return frozenset(
        sq for d in world.grid.doors
        if d.shut and d is not without
        and (locked or d.stuck or not door_held(world, actor, d))
        for sq in _through(d))


def gates_against(world: Any, actor: int) -> frozenset[Square]:
    """The squares of standing gates that `actor` can't pass and the walls don't hold."""
    return frozenset(
        sq for gate, bars in world.each(Barrier)
        if blocks_entry(world, gate, actor)
        for sq in bars.squares if sq not in world.grid.blocking)


def _off(at: int, goal: int, side: int) -> int:
    """How far one side of a body at `at` is from covering `goal`."""
    return max(goal - side + 1 - at, at - goal, 0)


def _cut(solid: set[Square], x: int, y: int, to_x: int, to_y: int, side: int) -> bool:
    """Is one of the two squares solid that a body passes over on this diagonal? #2478."""
    return ((x + side if to_x > x else to_x, y if to_y > y else y + side - 1) in solid
            or (x if to_x > x else x + side - 1, y + side if to_y > y else to_y) in solid)


def _body(sq: Square, side: int) -> list[Square]:
    return [(sq[0] + i, sq[1] + j) for i in range(side) for j in range(side)]


def _lined(grid: Any, body: list[Square], dx: int, dy: int, ways: frozenset) -> bool:
    """`Grid.fenced`, with the sides in `ways` left open."""
    return any(
        pair in grid.edges and pair not in ways for x, y in body
        for pair in (_meeting(x + (dx > 0), y + (dy > 0)) if dx and dy
                     else (shared((x, y), (x + dx, y + dy)),)))


def climbs_in(world: Any, actor: int, here: list[Square], there: list[Square]) -> float:
    """The chance that `actor` climbs from one to the other at the first try. #2200."""
    grid = world.grid
    high = max((there, here), key=grid.stand)
    dc = max((grid.climbs.get(sq, CLIMB_DC["rough"]) for sq in high
              if grid.floor(sq) == grid.stand(high)), default=CLIMB_DC["rough"])
    more = modifier(world, actor, "athletics", purpose="climb")
    return max(0.0, min(1.0, (21 - dc + more) / 20))


def _climb(world: Any, actor: int, sq: Square, to: Square, side: int) -> int:
    """How many steps this one costs in time: 1 for a step, more for a climb, and 0 for no
    way. A climb is at half speed, and as often again as it takes to succeed."""
    grid, body, top = world.grid, _body(sq, side), _body(to, side)
    if not grid.elevation or not (
            sheer(world, actor, body, top) or drops(world, actor, body, top)):
        return 1
    chance = climbs_in(world, actor, body, top)
    return round(2 * abs(grid.stand(top) - grid.stand(body)) / chance) if chance else 0


def _barred(world: Any, actor: int, sq: Square, to: Square, side: int, blow: bool,
            ways: frozenset) -> bool:
    """Does a line between two squares stop this step? A blow goes over a fence, and
    through no wall. `ways` holds the sides of doors it could open."""
    grid, body = world.grid, _body(sq, side)
    return _lined(grid, body, to[0] - sq[0], to[1] - sq[1], ways) and not (
        blow and any(grid.line_of_effect(a, b) for a in body for b in _body(to, side)))


def _steps(world: Any, actor: int, store: dict, goal: Square, side: int,
           ways: frozenset[Square] = NONE, gates: frozenset[Square] = NONE,
           ) -> dict[Square, int]:
    """Steps from every square a body `side` squares wide fits in, to covering `goal`.

    `ways` are solid squares to walk through all the same: doors it could open.
    `gates` are open ones not to.
    """
    # Who can climb or fly differs, and nothing else about them does.
    key = (goal, side, ways, gates, actor if world.grid.elevation else 0)
    got = store.get(key)
    if got is not None:
        return got
    grid = world.grid
    fits = store.get((side, ways, gates))
    if fits is None:
        free = {(x, y) for x in range(grid.width) for y in range(grid.height)
                if (x, y) not in gates and ((x, y) in ways or grid.passable((x, y)))}
        fits = store[side, ways, gates] = free if side == 1 else {
            (x, y) for x, y in free
            if all((x + i, y + j) in free for i in range(side) for j in range(side))}
    solid = grid.blocking - grid.bridged - ways
    x, y = goal
    edge = [(x - i, y - j) for i in range(side) for j in range(side)]
    got = store[key] = dict.fromkeys(edge, 0)
    far = 0
    # The squares a climb gets to later than a step would.
    later: dict[int, dict[Square, None]] = {}
    while edge or later:
        far += 1
        after = [sq for sq in later.pop(far, ()) if sq not in got]
        got.update(dict.fromkeys(after, far))
        for x, y in edge:
            for sq in ((x - 1, y - 1), (x, y - 1), (x + 1, y - 1), (x - 1, y),
                       (x + 1, y), (x - 1, y + 1), (x, y + 1), (x + 1, y + 1)):
                if sq not in got and sq in fits:
                    # Nobody passes the corner of a wall (`movement.cuts_corner`), but
                    # the last step is a blow and not a step: it goes past one.
                    if (solid and far > 1 and sq[0] != x and sq[1] != y
                            and _cut(solid, x, y, sq[0], sq[1], side)):
                        continue
                    if grid.edges and _barred(world, actor, sq, (x, y), side, far == 1,
                                              ways):
                        continue
                    if grid.elevation and (took := _climb(
                            world, actor, sq, (x, y), side)) != 1:
                        if took:
                            later.setdefault(far + took - 1, {})[sq] = None
                        continue
                    got[sq] = far
                    after.append(sq)
        edge = after
    return got


def detours(world: Any, actor: int, foe: int,
            gates: frozenset[Square] | None = None) -> dict[Square, int]:
    """The squares from which `actor` has farther to walk to `foe` than it looks,
    and by how many steps. Empty where nothing is in the way.

    A square with no way at all is left out, so that nobody is stopped from
    coming closer. A shut door is a way, and a locked one where there is no other.
    `gates` is `gates_against`, for somebody who asks about many foes.
    """
    if gates is None:
        gates = gates_against(world, actor)
    grid = world.grid
    if not (grid.blocking or gates or grid.edges or grid.elevation):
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
        ways = _ways(world, actor, locked=False)
        every = _ways(world, actor, locked=True)
        whose = actor if grid.elevation else 0
        got = store.get(("far", goal, side, ways, gates, whose))
        if got is None:
            found = _steps(world, actor, store, goal, side, ways, gates)
            if every != ways or gates:
                found = _steps(world, actor, store, goal, side, every) | found
            got = {
                sq: more for sq, steps in found.items()
                if (more := steps - max(_off(sq[0], goal[0], side),
                                        _off(sq[1], goal[1], side)))}
            # With a door in a wall on a line the way is never much longer, but the squares
            # along that wall must still differ, or nobody walks to the door. #2416.
            if max(got.values(), default=0) <= PILLAR and not (grid.edges or grid.elevation):
                got = {}
            store["far", goal, side, ways, gates, whose] = got
    who[actor, foe] = got
    return got


def extra(world: Any, actor: int, sq: Square | None, foe: int) -> int:
    """Steps `actor` must add to the straight line to walk from `sq` to `foe`."""
    return detours(world, actor, foe).get(sq, 0)


def walled_off(world: Any, actor: int, sq: Square | None, foe: int) -> bool:
    """Is something solid between `sq` and `foe`, with a longer way round it?

    A shut door counts though it is on the shortest way: nobody strikes through it.
    """
    return (sq in detours(world, actor, foe)
            or any(d.shut for d in world.grid.doors)) and not any(
        world.grid.line_of_effect(sq, at) for at in squares(world, foe))


def opens_up(world: Any, actor: int, sq: Square | None, foes: list[int],
             door: Any) -> int:
    """How many steps nearer the nearest of `foes` comes once `door` is open. #2300.

    Never more than a turn's walk, which is what is asked for where there is no
    other way at all.
    """
    mine = world.get(actor, Position)
    if sq is None or mine is None:
        return 0
    store, side = _store(world), mine.size.squares
    others = _ways(world, actor, locked=False, without=door)
    gates = gates_against(world, actor)

    def nearest(ways: frozenset[Square]) -> int | None:
        return min((got for foe in foes if (got := _steps(
            world, actor, store, world.need(foe, Position).square, side, ways, gates).get(sq))
            is not None), default=None)

    through, round_ = nearest(others | _through(door)), nearest(others)
    if through is None:
        return 0
    walk = max(1, speed(world, actor))
    return walk if round_ is None else max(0, min(walk, round_ - through))


def saved_by(world: Any, actor: int, gate: int, foes: list[int]) -> int | None:
    """Steps nearer the nearest of `foes` with `gate` gone. None where only a gate stops it.

    A shut door is a way round only for somebody who can open it. #2349.
    """
    mine, bars = world.get(actor, Position), world.get(gate, Barrier)
    if mine is None or bars is None:
        return None
    store, side = _store(world), mine.size.squares
    ways, gates = _ways(world, actor, locked=False), gates_against(world, actor)

    def nearest(through: frozenset[Square], shut: frozenset[Square]) -> int | None:
        return min((got for foe in foes if (got := _steps(
            world, actor, store, world.need(foe, Position).square, side, through, shut,
        ).get(mine.square)) is not None), default=None)

    round_ = nearest(ways, gates)
    if round_ is None:
        return None
    return round_ - (nearest(ways | bars.squares, gates - bars.squares) or 0)
