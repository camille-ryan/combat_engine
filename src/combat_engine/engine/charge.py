"""Who can be charged, from where, and the run in. #2389.

The one answer for the menu (`actions._charges`) and for a row whose card says
"charge" (`Cast.charge_at`). The book: move at least 2 squares, every square closer to
the target, and end where the blow reaches it. Already beside it, or with no such way,
there is no charge.
"""

from __future__ import annotations

from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from .components import Mod, Mods, Movement, Position, Powers
from .ecs import World
from .grid import Square, distance
from .types import Condition

#: The `ref` of a charge that ends in a bull rush, which is nobody's row. #2371.
SHOVE = ""


@dataclass(frozen=True)
class Run:
    """One charge that can be made: the blow or `SHOVE`, at whom, and the way there."""

    ref: str
    foe: int
    dest: Square
    path: tuple[Square, ...]


def swings(world: World, actor: int) -> list[str]:
    """What may be swung at the end, the plain blow among them.

    Not one it is barred from: it would run up and never swing. #2370.
    """
    from .dsl import basic_options

    known = world.get(actor, Powers)
    if known is None:
        return []
    return [r for r in basic_options(world, actor, "charge") if r not in known.forbidden]


def runs(world: World, actor: int, foes: Iterable[int] | None = None,
         blows: Iterable[str] | None = None) -> list[Run]:
    """Every charge this creature could make now: the shortest way to each foe for
    each blow, and the way through a body for a trampler.

    `foes` is every enemy unless a card names somebody, who may be anyone. What it
    costs is not asked here.
    """
    return list(_runs(world, actor, foes, blows))


def _runs(world: World, actor: int, foes: Iterable[int] | None,
          blows: Iterable[str] | None) -> Iterator[Run]:
    from .actions import _trample_charge
    from .dsl import get
    from .query import (
        alive,
        can_charge,
        can_walk,
        is_,
        legs,
        may_attack,
        quarry,
        speed,
        squares,
    )

    # *"If you charge, you can move your mount's speed."* #2598.
    mover = legs(world, actor)
    # `can_charge` is "the target cannot charge" and nothing else. #1345.
    if (mover is None or is_(world, mover, Condition.PRONE) or not can_charge(world, actor)
            or not can_walk(world, mover)):
        return
    mine = world.get(mover, Position)
    if mine is None:
        return
    here = mine.square
    # `square` is the low corner of a big body, so what is near is asked of all of it.
    last = mine.size.squares - 1
    blows = list(swings(world, actor) if blows is None else blows)
    move = world.get(actor, Movement)
    trample = move is not None and bool(move.tramples) and mover == actor
    # Priced as a charge: some cards ignore difficult ground on one, or run further.
    # A map of ways is dear, and nearly every foe and blow has the same length of run.
    maps: dict[int, dict[Square, list[Square]]] = {}

    def ways(run: int) -> dict[Square, list[Square]]:
        if run not in maps:
            maps[run] = world.reachable_paths(mover, run, kind="charge")
        return maps[run]

    for foe in sorted(quarry(world, actor) if foes is None else foes):
        if foe == actor or not alive(world, foe) or not may_attack(world, actor, foe):
            continue
        space = squares(world, foe)
        if not space:
            continue
        # Per foe: "+2 to speed when charging an enemy marked by you". #1515.
        base = speed(world, mover, {"charge": True, "target": foe})

        def away(at: Square, space: frozenset[Square] = space) -> int:
            return min(max(at[0] - x, x - at[0] - last, at[1] - y, y - at[1] - last, 0)
                       for x, y in space)

        def closes(path: list[Square]) -> bool:
            """Does every square of this path bring the walker closer?"""
            was = away(here)
            for step in path:
                if (now := away(step)) >= was:
                    return False
                was = now
            return True

        for ref in blows:
            row = get(ref)
            more = row.charge_run(world, actor) if row and row.charge_run else 0
            # Per blow: one with reach may end at reach, not only beside.
            far = max(1, row.reach_of(0).size if row is not None and row.reach else 1)
            near = world.grid.around(space, far)
            lands = near if not last else frozenset(
                (x - dx, y - dy) for x, y in near
                for dx in range(last + 1) for dy in range(last + 1))
            if trample:
                # Offered as well, not instead. #1057.
                through = _trample_charge(world, actor, here, lands, row, foe)
                if through is not None:
                    yield Run(ref, foe, through[0], tuple(through[1]))
            best = min(
                ((len(path), dest, path) for dest, path in ways(base + more).items()
                 if dest in lands and path and distance(here, dest) >= 2 and closes(path)),
                default=None,
            )
            if best is not None:
                yield Run(ref, foe, best[1], tuple(best[2]))


def chargeable(world: World, actor: int, foes: Iterable[int] | None = None,
               blows: Iterable[str] | None = None) -> list[int]:
    """Who it could charge now."""
    return list(dict.fromkeys(r.foe for r in runs(world, actor, foes, blows)))


def can_charge_somebody(world: World, actor: int) -> bool:
    """A `requires=` for the row whose effect is a charge."""
    return next(_runs(world, actor, None, None), None) is not None


@contextmanager
def despite(world: World, actor: int, condition: Condition | None) -> Generator[None]:
    """One condition does not stop it for this: "even if the target is stunned"."""
    move = world.get(actor, Movement)
    if move is None or condition is None:
        yield
        return
    before, move.despite = move.despite, condition
    try:
        yield
    finally:
        move.despite = before


@contextmanager
def charging(world: World, actor: int, ref: str = "") -> Generator[None]:
    """It is charging for the whole of this: the run, what the run draws, and the blow.

    `query.charging` reads it. #732. Some blows make their user harder to hit on the
    way in, which is `charge_ac`, and some give no openings, `charge_safe`. #2382, #2412.
    """
    from .cast import Cast
    from .dsl import get

    move, row = world.get(actor, Movement), get(ref) if ref else None
    before = move.charging if move is not None else False
    if move is not None:
        move.charging = True
    guard = Mod(
        what="ac", value=row.charge_ac(world, actor) if row and row.charge_ac else 0,
        label=ref, when=lambda ctx: bool(ctx.get("opportunity")))
    mods = world.get(actor, Mods) if guard.value else None
    if mods is not None:
        mods.items.append(guard)
    safe = None
    if row is not None and row.charge_safe is not None and row.charge_safe(world, actor):
        safe = Cast(world=world, me=actor, ref=ref).no_provoke(
            when=lambda ctx: ctx["move_kind"] == "charge")
    try:
        yield
    finally:
        if safe is not None:
            world.effects.end(safe, "the charge is over")
        if mods is not None and guard in mods.items:
            mods.items.remove(guard)
        if move is not None:
            move.charging = before
            if not before:
                move.drawn.clear()


def go(world: World, actor: int, run: Any) -> bool:
    """Make the run. True if it got there: something may stop it on the way. #1891.

    `run` is a `Run`, or the menu's action, which has the same `ref`, `dest` and `path`.
    """
    from .actions import _bodies_on, _charge_arrived
    from .events import Trampled
    from .movement import overrun, walk
    from .query import legs
    from .types import Size

    move, stood = world.get(actor, Movement), world.get(actor, Position)
    ran_from = stood.square if stood is not None else None
    # Through a body only when the card allows it and somebody is in the way: a
    # trample walks a straight line, and any other charge its searched one. #1057.
    mover = legs(world, actor)
    if mover is None:
        return False
    if (move is not None and move.tramples and mover == actor and run.dest
            and _bodies_on(world, actor, list(run.path))):
        for victim in overrun(world, actor, run.dest, kind="charge"):
            theirs = world.get(victim, Position)
            # "One Medium or smaller creature": the first, of what it really crossed.
            if theirs is not None and theirs.size.order <= Size.MEDIUM.order:
                world.bus.emit(Trampled(actor=actor, victim=victim, by=move.tramples))
                break
    else:
        walk(world, mover, list(run.path), kind="charge")
    foes = (run.foe,) if isinstance(run, Run) else run.targets
    return _charge_arrived(world, actor, run.ref, foes, ran_from)


def blow(world: World, actor: int, ref: str, foes: list[int], **how: Any) -> bool:
    """The swing at the end.

    What the run made impossible gives way to the plain one: a row that needs its user
    hidden, say. A burst takes in everybody it reaches. #2382.
    """
    from .dsl import get, usable, use
    from .query import distance_between

    known, row = world.get(actor, Powers), get(ref)
    if (row is not None and known is not None and known.basic and ref != known.basic
            and not usable(world, actor, row, spent_ok=not how.get("spend", True),
                           aimed=not how.get("spend", True),
                           ignoring=how.get("ignoring"))[0]):
        ref, row = known.basic, get(known.basic)
    move = world.get(actor, Movement)
    if foes and move is not None and move.drawn:
        far = max(1, row.reach_of(0).size if row is not None and row.reach else 1)
        near = [who for who in move.drawn
                if who not in foes and distance_between(world, actor, who) <= far]
        if near:
            foes = [world.decide(actor, "choose", [foes[0], *near], "who the charge ends on")]
    burst = row is not None and row.reach_of(0).kind.startswith("close")
    return use(world, actor, ref, charge=True, targets=None if burst else foes or None, **how)
