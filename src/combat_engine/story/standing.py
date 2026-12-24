"""Where the foes start, when the page says. #2056.

A page says it in words: the helpers block the passage, the hounds stay by
their master. The squares are on a map we do not have, so the squares are ours
and the note says so. A line that says nothing keeps the square it was dealt.

This runs after everybody is on the board and before the fight starts, so it
knows how big each creature is and what is already in the way.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from combat_engine.engine import World
from combat_engine.engine.components import Position
from combat_engine.engine.grid import distance
from combat_engine.engine.movement import place, standing_at

from .module import BESIDE, SPREAD, WAY

if TYPE_CHECKING:
    from .reflavour import Reflavour

#: Empty squares left between the party and the nearest foe moved here.
CLEAR = 3


def _fits(world: World, eid: int, at: tuple[int, int]) -> bool:
    return all(
        world.grid.passable(sq) and not world.grid.bodies(sq)
        for sq in standing_at(world.need(eid, Position), at))


def stand(
    world: World, eids: list[int], flavours: list[Reflavour],
    party: list[tuple[int, int]],
    ways: Sequence[Sequence[tuple[int, int]]] = (),
) -> list[str]:
    """Move the foes whose line says where they stand. Returns what it did.

    `ways` are the gaps in a wall, if the room has one.
    """
    told = [(eid, f) for eid, f in zip(eids, flavours, strict=False)
            if f.stands and world.get(eid, Position) is not None]
    if not told:
        return []
    grid = world.grid
    front = max((x for x, _ in party), default=0)
    moving = {eid for eid, _ in told}
    dealt = {eid: world.need(eid, Position).square for eid in eids
             if world.get(eid, Position) is not None}
    # Lifted together, so nobody is kept off a square its neighbour is leaving.
    for eid in moving:
        grid.lift(eid)
    # Their own half, and never right on top of the party.
    near = min(max(front + CLEAR + 1, grid.width // 2), grid.width - 2)
    # The middle of every gap first, then the squares either side of it.
    gaps = [way[i] for i in (1, 0, 2) for way in ways]
    if gaps:
        near = max(near, gaps[0][0] + 1)
    ours = [(x, y) for x in range(near, grid.width)
            for y in range(grid.height)]
    fixed = [at for eid, at in dealt.items() if eid not in moving]
    stood: dict[int, tuple[int, int]] = {
        eid: at for eid, at in dealt.items() if eid not in moving}
    names: dict[str, list[int]] = {}
    for eid, f in zip(eids, flavours, strict=False):
        names.setdefault(f.name, []).append(eid)

    def put(eid: int, best: list[tuple[int, int]]) -> None:
        at = next((sq for sq in best if _fits(world, eid, sq)), None)
        place(world, eid, dealt[eid] if at is None else at)
        stood[eid] = world.need(eid, Position).square

    order = {SPREAD: 0, WAY: 1, BESIDE: 2}
    # The rest first, then those in front of them, then whoever stays by one.
    for eid, f in sorted(told, key=lambda one: order[one[1].stands[0]]):
        how, whom = f.stands
        home = dealt[eid]
        if how == SPREAD:
            put(eid, sorted(ours, key=lambda sq: (
                -min((distance(sq, o) for o in stood.values()), default=0),
                distance(sq, home), sq)))
        elif how == WAY:
            put(eid, [*gaps, *_across(
                grid.height, near, front, fixed or [home], ours, stood)])
        else:
            by = [stood[e] for e in names.get(whom, ()) if e in stood]
            put(eid, sorted(ours, key=lambda sq: (
                min((distance(sq, b) for b in by), default=distance(sq, home)),
                distance(sq, home), sq)))
    if any(grid.squares_of(eid) != world.need(eid, Position).squares
           for eid in moving):
        for eid in moving:
            grid.lift(eid)
        for eid in sorted(moving):
            place(world, eid, dealt[eid])
        return ["there is no room to stand them where the page says, so they "
                "start in a row"]
    said: dict[tuple[str, tuple[str, str]], int] = {}
    for _eid, f in told:
        line = (f.name or "a foe", f.stands)
        said[line] = said.get(line, 0) + 1
    return [
        f"{n}x {name} start {' '.join(w for w in how if w)}, as the page says; "
        "the squares are ours"
        for (name, how), n in said.items()]


def _across(
    height: int, near: int, front: int, rest: list[tuple[int, int]],
    ours: list[tuple[int, int]], stood: dict[int, tuple[int, int]],
) -> list[tuple[int, int]]:
    """A line across the room, between the party and whoever is behind it.

    Every other row, so the party can still get past, and a second line on the
    rows between once the first is full.
    """
    behind = min(x for x, _ in rest)
    line = max(near, (front + behind) // 2)
    middle = (height - 1) / 2
    taken = set(stood.values())
    first = [sq for sq in ours if sq[0] == line and sq[1] % 2 == 0]
    second = [sq for sq in ours if sq[0] == line + 2 and sq[1] % 2 == 1]

    def from_middle(sq: tuple[int, int]) -> tuple[float, int]:
        return (abs(sq[1] - middle), sq[1])

    others = sorted(
        set(ours) - set(first) - set(second),
        key=lambda sq: (abs(sq[0] - line), from_middle(sq)))
    return [sq for sq in
            [*sorted(first, key=from_middle), *sorted(second, key=from_middle),
             *others] if sq not in taken]
