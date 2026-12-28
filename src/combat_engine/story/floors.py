"""A floor of our own for a fight whose map nobody has drawn. #2297.

Each used to be the same bare 16 by 12. The page says at least what sort of place it is,
so a cave is a cave, a street has houses, and a wood has trees: made up, from the scene's
id, so it is the same place every time. **None of it is the page's**, and it never says so.

It makes what `battlemap.read` reads, so a fight there is like one on a drawn map. Every
way through is three squares wide or more, for a creature that size to pass, and there are
always two, so there is a way round.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import replace
from random import Random
from typing import TYPE_CHECKING, Any

from combat_engine.content.terrain import arm, named_trap
from combat_engine.engine import World, traps
from combat_engine.engine.cast import DIFFICULT_LABELS
from combat_engine.engine.components import Position, Trap
from combat_engine.engine.events import EnterSquare, RoundStart

from . import battlemap

if TYPE_CHECKING:
    from .module import Module, Scene, TrapSpec

Square = tuple[int, int]

CAVE, ROOMS, STREET, WOODS, OPEN = "cave", "rooms", "street", "woods", "open"
#: The first that fits, by the scene's ground words and then by its name and what is seen.
_SORTS = (
    (WOODS, re.compile(r"\b(?:forest|woods?|woodland|grove|thicket|jungle|orchard)\b", re.I)),
    (STREET, re.compile(r"\b(?:urban|streets?|alleys?|market|slums?|docks?|square)\b", re.I)),
    (OPEN, re.compile(r"\b(?:outdoors|snow|desert|road|trail|hills?|hillside|fields?|camp"
                      r"|clearing|valley|meadow|moor|ruins|courtyard|graveyard)\b", re.I)),
    (CAVE, re.compile(r"\b(?:caves?|caverns?|tunnels?|mines?|burrows?|grotto|den|warrens?"
                      r"|chasm|fissure)\b", re.I)),
)
#: Nobody starts nearer the party than this.
APART = 7
#: Places for the party. More heroes than this stand beside them.
STARTS = 6
#: Who stands at the back.
_BACK = ("artillery", "controller", "lurker")
_LETTERS = "ABCDEFGHIJKLMNOQRSTUVWXYZ"


def sort_of(terrain: Iterable[str], words: str) -> str:
    """What sort of place it is. Under a roof when nothing says."""
    ground = " ".join(terrain)
    for sort, said in _SORTS:
        if said.search(ground):
            return sort
    if "underground" not in ground:
        return next((sort for sort, said in _SORTS if said.search(words)), ROOMS)
    return CAVE if _SORTS[-1][1].search(words) else ROOMS


def _disc(at: Square, far: float) -> set[Square]:
    n = int(far) + 1
    return {(at[0] + x, at[1] + y) for x in range(-n, n + 1) for y in range(-n, n + 1)
            if x * x + y * y <= far * far + 1}


def _way(one: Square, two: Square, pick: Random) -> set[Square]:
    """A crooked way between them, three wide."""
    (x, y), out = one, _disc(one, 1)
    while (x, y) != two:
        dx, dy = (two[0] > x) - (two[0] < x), (two[1] > y) - (two[1] < y)
        if dx and dy and pick.random() < 0.6:
            dx, dy = (dx, 0) if pick.random() < 0.5 else (0, dy)
        x, y = x + dx, y + dy
        out |= {(x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)}
    return out


def _cave(pick: Random) -> list[list[str]]:
    wide, high = pick.randint(17, 19), pick.randint(15, 17)
    here, there = (3, pick.randint(6, high - 7)), (wide - 4, pick.randint(6, high - 7))
    # The rock the two ways go round.
    rock = _disc((wide // 2, high // 2), 1)
    floor = _disc(here, 2.6) | _disc(there, 3)
    for y in (3, high - 4):
        middle = (wide // 2 + pick.randint(-1, 1), y)
        way = rock
        while way & rock:
            way = _way(here, middle, pick) | _way(middle, there, pick)
        floor |= _disc(middle, pick.choice((1.5, 2, 2.6))) | way
    rows = [["." if (x, y) in floor and 0 < x < wide - 1 and 0 < y < high - 1 else "#"
             for x in range(wide)] for y in range(high)]
    _patches(rows, pick, ":", 3, 1)
    return rows


def _box(wide: int, high: int) -> list[list[str]]:
    return [["#" if x in (0, wide - 1) or y in (0, high - 1) else "." for x in range(wide)]
            for y in range(high)]


def _rooms(pick: Random) -> list[list[str]]:
    """Two rooms with two ways between, a room round a block, a pillared hall, or a
    round room."""
    wide, high = pick.randint(17, 19), pick.randint(12, 14)
    rows = _box(wide, high)
    which = pick.choice(("two", "block", "hall", "round"))
    if which == "two":
        x = wide // 2 + pick.randint(-1, 1)
        gaps = {*range(pick.randint(1, 2), 5), *range(high - 5, high - pick.randint(1, 2))}
        for y in range(1, high - 1):
            if y not in gaps:
                rows[y][x] = "#"
        _patches(rows, pick, ":", 2, 1)
    elif which == "block":
        for y in range(4, high - 4):
            for x in range(7, wide - 7):
                rows[y][x] = "#"
        _patches(rows, pick, ":", 2, 1)
    elif which == "hall":
        for x in range(4 + pick.randint(0, 1), wide - 3, 4):
            rows[3][x] = rows[high - 4][x] = "o"
        _patches(rows, pick, "t", 2, 0)
    else:
        for y in range(high):
            for x in range(wide):
                if min(x, wide - 1 - x) + min(y, high - 1 - y) < 5:
                    rows[y][x] = "#"
        _patches(rows, pick, "o", 1, 0)
        _patches(rows, pick, ":", 2, 1)
    return rows


def _street(pick: Random) -> list[list[str]]:
    """A street, a lane behind the houses on each side, and an alley between them."""
    wide, high = 19, 16
    rows = [["."] * wide for _ in range(high)]
    for top in (3, 10):
        alley = pick.randint(8, 9)
        for y in range(top, top + 3):
            for x in range(4, wide - 3):
                if not alley <= x < alley + 3:
                    rows[y][x] = "#"
    _patches(rows, pick, "c", 4, 0)
    _patches(rows, pick, ":", 1, 1)
    return rows


def _woods(pick: Random) -> list[list[str]]:
    wide = pick.randint(18, 21)
    rows = [["."] * wide for _ in range(pick.randint(14, 16))]
    _patches(rows, pick, "b", 4, 1)
    _patches(rows, pick, "t", 11, 0)
    return rows


def _open(pick: Random) -> list[list[str]]:
    wide = pick.randint(18, 21)
    rows = [["."] * wide for _ in range(pick.randint(13, 15))]
    # A ditch from side to side, with two places to cross.
    x = wide // 2 + pick.randint(-1, 1)
    cross = {*range(2, 5), *range(len(rows) - 5, len(rows) - 2)}
    for y in range(len(rows)):
        if y not in cross:
            rows[y][x] = ":"
        x += pick.choice((-1, 0, 0, 1)) if abs(x - wide // 2) < 2 else 0
    _patches(rows, pick, "o", 5, 0)
    _patches(rows, pick, "w", 3, 0)
    return rows


def _patches(rows: list[list[str]], pick: Random, letter: str, many: int, far: int) -> None:
    """Puts some of it down on open floor, clear of where either side starts and with
    room to walk between."""
    wide, high = len(rows[0]), len(rows)
    spots = [(x, y) for x in range(5, wide - 4) for y in range(1, high - 1)]
    pick.shuffle(spots)
    for x, y in spots:
        if not many:
            return
        near = [(a, b) for a in range(x - 3, x + 4) for b in range(y - 3, y + 4)
                if 0 <= a < wide and 0 <= b < high]
        # Three clear squares between two solid things, or none: against a wall is fine.
        if rows[y][x] != "." or any(rows[b][a] not in ".#:b" for a, b in near) or (
                far == 0 and any(rows[b][a] == "#" for a, b in near
                                 if max(abs(a - x), abs(b - y)) < 4)):
            continue
        for a, b in _disc((x, y), far) if far else ((x, y),):
            if 0 <= a < wide and 0 <= b < high and rows[b][a] == ".":
                rows[b][a] = letter
        many -= 1


_KEY: dict[str, dict[str, Any]] = {
    "o": {"is": "solid", "what": "pillar"},
    "t": {"is": "solid", "what": "tree"},
    "b": {"is": "rough", "what": "underbrush", "cover": "in"},
    "c": {"is": "open", "what": "crates", "cover": "past"},
    "w": {"is": "open", "what": "low wall", "cover": "past"},
}
_MAKERS: dict[str, tuple[Callable[[Random], list[list[str]]], str]] = {
    CAVE: (_cave, "packed earth"), ROOMS: (_rooms, "stone"), STREET: (_street, "cobbles"),
    WOODS: (_woods, "grass"), OPEN: (_open, "grass")}


def _reach(rows: list[list[str]], start: Square) -> dict[Square, int]:
    """How many steps to each square anybody can walk to."""
    shut, far, queue = "#ot", {start: 0}, [start]
    for x, y in queue:
        for sq in ((x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
            if sq not in far and 0 <= sq[1] < len(rows) and 0 <= sq[0] < len(rows[0]) and (
                    rows[sq[1]][sq[0]] not in shut):
                far[sq] = far[x, y] + 1
                queue.append(sq)
    return far


def made(seed: str, sort: str, foes: list[tuple[str, int, str]]) -> dict[str, Any]:
    """A map for `foes`, each a name, how many and a role, as `battlemap.read` reads it."""
    pick = Random(f"{seed}:floor")
    make, under = _MAKERS[sort]
    rows = make(pick)
    wide, high = len(rows[0]), len(rows)
    here = min(((x, y) for x in range(1, 5) for y in range(high) if rows[y][x] == "."),
               key=lambda sq: (abs(sq[0] - 2) + abs(sq[1] - high // 2), sq))
    far = _reach(rows, here)
    starts = sorted((sq for sq in far if rows[sq[1]][sq[0]] == "."),
                    key=lambda sq: (far[sq], sq))[:STARTS]
    middle = max((sq for sq in far if sq[0] <= wide - 3), key=lambda sq: (
        sq[0], -abs(sq[1] - high // 2)))
    back = _reach(rows, middle)
    spots = sorted((sq for sq in far if rows[sq[1]][sq[0]] == "." and all(
        max(abs(sq[0] - x), abs(sq[1] - y)) >= APART for x, y in starts)),
        key=lambda sq: (back[sq], sq))
    many = sum(n for _, n, _ in foes)
    for gap in (3, 2, 1):
        taken: list[Square] = []
        for sq in spots:
            if len(taken) == many:
                break
            if all(max(abs(sq[0] - x), abs(sq[1] - y)) >= gap for x, y in taken):
                taken.append(sq)
        if len(taken) == many:
            break
    # Whoever shoots stands behind whoever hits.
    taken.sort(key=lambda sq: -far[sq])
    key: dict[str, Any] = {}
    order = sorted(foes, key=lambda f: f[2] not in _BACK)
    for (name, n, _role), letter in zip(order, _LETTERS, strict=False):
        key[letter] = name
        for x, y in taken[:n]:
            rows[y][x] = letter
        taken = taken[n:]
    for x, y in starts:
        rows[y][x] = "p"
    lines = ["".join(row) for row in rows]
    drawn = {*"".join(lines)}
    look = dict(_KEY)
    if sort == OPEN:
        look["o"] = {"is": "solid", "what": "boulder"}
    elif sort == ROOMS:
        look["t"] = {"is": "solid", "what": "statue"}
    return {"rows": lines, "floor": under,
            "key": {**key, **{k: v for k, v in look.items() if k in drawn}}}


def _undrawn(scene: Scene) -> bool:
    """A fight that says nothing of its floor's shape. One that does is left alone, and
    so is one with something in it that needs a square of our plain room."""
    return (scene.kind == "combat" and not (scene.map or scene.room or scene.bars
                                            or scene.objective or scene.solid)
            and not any(o.position for o in scene.obstacles))


def laid(module: Module) -> Module:
    """The same adventure with a floor for every fight nobody has drawn one for."""
    scenes = dict(module.scenes)
    for sid, scene in module.scenes.items():
        if not _undrawn(scene):
            continue
        # The fight a talk ends in is in the same place as the talk.
        words = f"{scene.name} {scene.sets}"
        foes = [(f.name, f.count, f.role) for f in scene.foes
                if f.at <= 1 and f.when is None and not f.rides]
        problems: list[str] = []
        raw = made(f"{module.id}:{sid}", sort_of(scene.terrain, words), foes)
        raw["floor"] = next((w for w in ("snow", "ice") if w in scene.terrain), raw["floor"])
        plan = battlemap.read(
            raw, sid,
            [(name, many, False, "") for name, many, _ in foes],
            DIFFICULT_LABELS.__contains__, problems)
        if plan:
            scenes[sid] = replace(scene, map=replace(plan, made=True))
    return replace(module, scenes=scenes)


def arm_drawn(world: World, plan: battlemap.Plan, lines: Iterable[tuple[TrapSpec, str]],
              seed: int) -> None:
    """The page's own traps where the map has them, from the first round. #2297."""
    pick = Random(f"{seed}:drawn traps")

    def one(spec: TrapSpec, ref: str) -> None:
        row = named_trap(ref)
        if row is None:
            return
        made = []
        for body in plan.trap_bodies(spec.name):
            middle = tuple(sum(at) / len(body) for at in zip(*body, strict=True))
            made.append(arm(
                world, min(sorted(body), key=lambda sq, to=middle: max(
                    abs(sq[0] - to[0]), abs(sq[1] - to[1]))),
                level=row["level"] or 1, pick=pick, printed=row))
            if len(body) > 1:
                # The map says whom it reaches: whoever is on it. #2480.
                world.need(made[-1], Position).spans = body
                world.need(made[-1], Trap).shape = ""
        for eid in made:
            if spec.spares_foes:
                traps.spare_foes(world, eid)
            if spec.awake:
                traps.wake(world, eid)
        plate = frozenset(plan.of_trap(spec.name, plates=True))

        def stepped(ev: EnterSquare) -> None:
            if ev.square not in plate:
                return
            for eid in made:
                trap = world.get(eid, Trap)
                if (trap is None or trap.sprung or traps.suppressed(world, eid)
                        or not traps.sets_off(world, eid, ev.actor)):
                    continue
                if trap.initiative is None:
                    trap.sprung = True
                    traps.go_off(world, eid, ev.actor)
                else:
                    traps.wake(world, eid)
        if plate:
            world.bus.on(EnterSquare, stepped)

    def later(_: RoundStart) -> None:
        for spec, ref in lines:
            one(spec, ref)
    world.bus.on(RoundStart, later, once=True)


def lay(plan: battlemap.Plan, seed: int, level: int, afford: int | None,
        ) -> Callable[[World], None]:
    """That floor, with the traps an undrawn one always had: none to two, and no more than
    the fight has left to pay for."""
    def put(world: World) -> None:
        plan.lay(world)
        world.grid.ground = "earth" if plan.floors[0][0] in ("grass", "packed earth") else "stone"
        pick = Random(f"{seed}:traps")
        clear = {sq for sq in plan.at(battlemap.FLOOR) if 4 <= sq[0] < plan.width - 4}
        chosen = pick.sample(sorted(clear), min(
            2 if afford is None else afford, pick.choice((0, 1, 1, 2))))

        def later(_: RoundStart) -> None:
            for sq in chosen:
                if world.grid.occupant(sq) is None:
                    arm(world, sq, level=level, pick=pick)
        world.bus.on(RoundStart, later, once=True)
    return put
