"""A fight's own map, square by square, as rows of letters. #2297.

A person draws it from the page and can mend it by hand::

    "map": {"rows": ["########",
                     "#p..bb.#",
                     "#p..ooM#",
                     "########"],
            "key": {"M": "the miller",
                    "b": {"is": "rough", "what": "underbrush", "cover": "both", "dim": true},
                    "o": {"is": "solid", "what": "boulder"}}}

`#` is wall, `.` floor, `:` rough ground, `+` a plain shut door and `p` where the
party starts. Every other letter is in the key: a foe's name, a sort of ground, or a
door the page says more about, as `{"is": "door", "locked": 20}`. A foe's letter
is on open floor, in its top left square. `{"is": "bars"}` is where the scene's `bars`
stand, `{"is": "danger"}` where one of its `dangers` is, by its `position`, and an
obstacle's `position` may be a letter too. A pillar that burns whoever stands `beside` it is
`{"is": "solid", "what": "pillar", "danger": true}`. A foe who starts on something
is `{"foe": "the miller", "on": "b"}`. `{"ally": "the guard"}` is where one of the scene's
allies stands; those without a letter stand by the party. `{"is": "fence", "what": "cage
bars"}` nobody walks through and everybody shoots through, and a map may have many.
`{"is": "open", "what": "curtain", "hides": true}` is the other way about: nobody sees past
it and anybody walks through, slowly if it is `rough`. #2308. Rough ground that no card
has a word for says which it counts as: `{"is": "rough", "what": "stairs", "slow":
"uneven stone"}`. Stairs say which way they climb, as `"up": "north"`, the top row being
north; where the page tells only the line they run along, `"up": "north or south"`. #2536.

`{"trap": "the arrow slits"}` is where a trap of the scene's stands, once for each square;
with `"wall": true` it is built into one, and nobody walks there. `{"sets_off": "the arrow
slits"}` is floor that looks like any other and wakes all of them, and `{"sets_off":
"bars"}` brings down the scene's `bars`, which are up until a hero steps there. With `"whole": true`
its squares that touch are one trap, which strikes whoever is on any of them, once; and
with `"slow": "ice"` they are hard going too. #2480. A trap that is part of the stairs, or
of any other ground on the map, says so as a foe does: `"on": "b"`.

A `floor` says what is underfoot, for the picture and for nothing else: one word,
or rows and a key of its own, as `{"rows": ["ggrrrr", ...], "key": {"g": "grass",
"r": "road"}}`. `lines` are walls and fences between squares: see `lines.py`.
`heights` are written as a `floor` is: see `heights.py`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any

from combat_engine.engine import Side, Team, World
from combat_engine.engine.components import Mod, Mods, Position, Scenery
from combat_engine.engine.durations import When
from combat_engine.engine.events import TurnStart
from combat_engine.engine.grid import distance, neighbours, spread
from combat_engine.engine.movement import place, standing_at
from combat_engine.engine.types import Cover

from . import bars, heights
from .lines import Lines
from .lines import read as read_lines

Square = tuple[int, int]

SMALLEST, LARGEST = 5, 40
UPS = ("north", "east", "south", "west", "north or south", "east or west")
WALL, FLOOR, ROUGH, PARTY, DOOR = "#", ".", ":", "p", "+"
SOLID, SLOW, OPEN = KINDS = ("solid", "rough", "open")
#: `in`: whoever stands there is harder to hit. `both`: and so is anybody they
#: attack from there. `past`: it is low, and hides whoever is behind it, not on it.
IN, BOTH, PAST = COVERS = ("in", "both", "past")
BARS, HARM, FENCE = "bars", "danger", "fence"


@dataclass(frozen=True)
class Ground:
    """What a letter in the key stands for, when it is no foe."""

    kind: str
    what: str
    cover: str = ""
    #: Lightly obscured: somebody can hide there.
    dim: bool = False
    #: Nobody sees past it, and whoever stands in it sees and is seen.
    hides: bool = False
    #: What a card calls such going, where that isn't what the players read.
    slow: str = ""
    #: On stairs: the way one walks to go up, one of `UPS`. Empty: the map doesn't say.
    up: str = ""


@dataclass(frozen=True)
class Leaf:
    """A door on the map. The numbers are the page's; 0 is the book's plain one."""

    #: The Thievery to pick it, the Strength to get a stuck one moving, and the
    #: Strength to break it down.
    locked: int = 0
    stuck: int = 0
    breaks: int = 0
    barred: bool = False
    #: It stands open as the fight starts.
    open: bool = False
    #: The foes have the key, or the bar is on their side.
    theirs: bool = False


@dataclass(frozen=True)
class Plan:
    rows: tuple[str, ...]
    ground: tuple[tuple[str, Ground], ...]
    #: Letter to the scene's name for that foe, in small letters.
    foes: tuple[tuple[str, str], ...]
    #: Letter to the scene's name for that ally, in small letters. #2482.
    friends: tuple[tuple[str, str], ...] = ()
    #: What is underfoot, and where. Empty when nobody said.
    floors: tuple[tuple[str, frozenset[Square]], ...] = ()
    #: Letter to the sort of door it is.
    leaves: tuple[tuple[str, Leaf], ...] = ()
    #: Where the scene's `bars` stand.
    gate: frozenset[Square] = frozenset()
    #: A foe's or a trap's letter, to the letter of what it stands on.
    under: tuple[tuple[str, str], ...] = ()
    #: The letters a danger of the scene is at.
    harms: tuple[str, ...] = ()
    #: Letter to the trap it is, and to the trap that stepping there sets off.
    traps: tuple[tuple[str, str], ...] = ()
    plates: tuple[tuple[str, str], ...] = ()
    #: Those of the traps that are in a wall.
    walled: tuple[str, ...] = ()
    #: Those that are one trap over all their squares, and what makes them slow, if so.
    whole: tuple[tuple[str, str], ...] = ()
    #: Letter to what sort of cage, railing or grate it is. #2475.
    fences: tuple[tuple[str, str, bool], ...] = ()
    #: Walls and fences between two squares.
    lines: Lines | None = None
    #: How high each square is, when the page says so.
    high: heights.Heights | None = None
    #: Made up by `floors.py`, and none of it the page's. What the scene places by our
    #: words for a room, "the middle", is still placed by those.
    made: bool = False

    @property
    def ways(self) -> set[Square]:
        """Doorways and the gate: nobody is put down in one."""
        return set(self.gate).union(*(door for door, _ in self.doors))

    @property
    def things(self) -> list[tuple[str, frozenset[Square]]]:
        """What stands or grows here and where, for the picture: rocks, brush."""
        return [(g.what, frozenset(self.at(letter))) for letter, g in self.ground]

    @property
    def width(self) -> int:
        return len(self.rows[0])

    @property
    def height(self) -> int:
        return len(self.rows)

    def at(self, letter: str) -> list[Square]:
        """Its squares, top row first, and those of any foe or trap that is on it."""
        here = {letter, *(one for one, on in self.under if on == letter)}
        return [(x, y) for y, row in enumerate(self.rows)
                for x, one in enumerate(row) if one in here]

    @property
    def shut(self) -> set[Square]:
        """Every square nobody can stand on."""
        return self.solid | {sq for letter, *_ in self.fences for sq in self.at(letter)}

    @property
    def solid(self) -> set[Square]:
        """Those that stop sight as well."""
        return {sq for letter in (WALL, *self.walled,
                                  *(k for k, g in self.ground if g.kind == SOLID))
                for sq in self.at(letter)}

    @property
    def doors(self) -> list[tuple[frozenset[Square], Leaf]]:
        """Squares of one letter that touch are one door."""
        return [(door, leaf) for letter, leaf in self.leaves
                for door in _touching(self.at(letter))]

    def spots(self, name: str, spot: str = "") -> list[Square]:
        """The squares of this foe: all its letters, or the one its line names."""
        return [sq for letter, whom in self.foes if whom == name.lower()
                and spot in ("", letter) for sq in self.at(letter)]

    def of_trap(self, name: str, *, plates: bool = False) -> list[Square]:
        """Where this trap stands, or what sets it off."""
        return [sq for letter, what in (self.plates if plates else self.traps)
                if what == name.lower() for sq in self.at(letter)]

    def trap_bodies(self, name: str) -> list[frozenset[Square]]:
        """Each trap of this name that stands here, by the squares it takes."""
        whole = {letter for letter, _ in self.whole}
        return [body for letter, what in self.traps if what == name.lower()
                for body in (_touching(self.at(letter)) if letter in whole
                             else [frozenset({sq}) for sq in self.at(letter)])]

    def lay(self, world: World) -> None:
        """The walls and the ground. Nobody stands on it yet."""
        grid = world.grid
        grid.blocking |= self.solid
        if self.lines:
            self.lines.lay(world)
        if self.high:
            self.high.lay(world)
        for letter, what, low in self.fences:
            for squares in _touching(self.at(letter)):
                stands = bars.lay(
                    world, bars.Bars(what, bars.FOES, 0, 0, 0, 0, "", "", plain=low),
                    sorted(squares), lambda: None, lambda _eid: "", alone=True)
                world.add(stands, Scenery(kind=what))   # so that the page shows it
        for sq in self.at(ROUGH):
            grid.difficult[sq] = "rubble"
        for squares, leaf in self.doors:
            grid.hang(squares, shut=not leaf.open, locked=leaf.locked, stuck=leaf.stuck,
                      breaks=leaf.breaks, barred=leaf.barred,
                      keys=Team.ENEMY if leaf.theirs else None)
        for letter, slow in self.whole:
            if slow:
                world.zones.create(0, slow, frozenset(self.at(letter)), When.ENCOUNTER,
                                   difficult=slow)
        for letter, ground in self.ground:
            squares = frozenset(self.at(letter))
            if ground.kind == SOLID:
                continue
            world.zones.create(
                0, ground.what, squares, When.ENCOUNTER,
                difficult=(ground.slow or ground.what) if ground.kind == SLOW else False,
                obscured="dim" if ground.dim else "", blocks_sight=ground.hides)
            if ground.cover:
                _covers(world, squares, ground.cover)

    def party(self, bands: Iterable[str], many: int) -> list[Square]:
        """Where each hero starts: those who walk in front, nearest the foes."""
        foes = [sq for letter, _ in self.foes for sq in self.at(letter)]
        starts = sorted(self.at(PARTY), key=lambda sq: (
            min(distance(sq, foe) for foe in foes), sq))
        shut, seen, queue = self.shut, set(starts), list(starts)
        while queue and len(starts) < many:     # more heroes than places drawn
            at = queue.pop(0)
            for sq in sorted(neighbours(at)):
                if (self.inside(sq) and sq not in seen | shut
                        and not self.between(at, sq, doors=True)):
                    seen.add(sq)
                    queue.append(sq)
                    if self.rows[sq[1]][sq[0]] == FLOOR:
                        starts.append(sq)
        starts = starts[:many]
        rank = {"front": 0, "back": 2}
        said = [*bands][:many]
        said += [""] * (many - len(said))
        out: list[Square] = [(0, 0)] * many
        for sq, slot in zip(starts, sorted(
                range(many), key=lambda i: rank.get(said[i], 1)), strict=False):
            out[slot] = sq
        return out

    def between(self, a: Square, b: Square, *, doors: bool = False) -> bool:
        """Does a wall or fence on a line stop the step between these two? Or a door?"""
        return self.lines is not None and self.lines.shuts(a, b, doors=doors)

    def inside(self, sq: Square) -> bool:
        return 0 <= sq[0] < self.width and 0 <= sq[1] < self.height

    def stand(self, world: World, who: list[tuple[int, str, str]]) -> int:
        """Put each foe on a square with its letter. Returns how many had none left.

        Those whose line names a letter first, or the others may be standing on it.
        """
        for eid, *_ in who:
            world.grid.lift(eid)
        over = 0
        for eid, name, spot in sorted(who, key=lambda one: not one[2]):
            to = next((sq for sq in self.spots(name, spot) if _fits(world, eid, sq)), None)
            if to is None:
                over += 1
                to = next((sq for sq in self.near(name, spot)
                           if _fits(world, eid, sq)), world.need(eid, Position).square)
            place(world, eid, to)
        return over

    def near(self, name: str = "", spot: str = "") -> list[Square]:
        """Every open square, those by this foe's letters first, or by any foe's."""
        by = self.spots(name, spot) or [sq for letter, _ in self.foes for sq in self.at(letter)]
        return self._open(by)

    def _open(self, by: list[Square]) -> list[Square]:
        """Every square to stand on, those nearest these first. A doorway is none."""
        shut = self.shut | self.ways
        return sorted(
            ((x, y) for x in range(self.width) for y in range(self.height)
             if (x, y) not in shut),
            key=lambda sq: (min(distance(sq, one) for one in by), sq))

    def come_in(self, world: World, many: int, name: str,
                at: Square | None = None, spot: str = "") -> list[Square]:
        """Where somebody who comes later walks on. `at` is a square of its own."""
        return [sq for sq in (self.near(name, spot) if at is None else self._open([at]))
                if not world.grid.bodies(sq)][:many]

    def for_allies(self, world: World, called: list[str]) -> list[Square]:
        """A square for each of these: its letter's, or by the party if those are taken."""
        own = {name: [sq for letter, whom in self.friends if whom == name.lower()
                      for sq in self.at(letter)] for name in called}
        near = self.beside_party(world, len(called) + sum(map(len, own.values())))
        mine = {sq for sqs in own.values() for sq in sqs}
        rest = [sq for sq in near if sq not in mine]
        return [(own[name] or rest).pop(0) for name in called if own[name] or rest]

    def clear(self, world: World) -> None:
        """Whoever is where the bars come down gets out from under them, unhurt."""
        for eid in sorted({eid for sq in self.gate for eid in world.grid.bodies(sq)}):
            to = next((sq for sq in self._open([world.need(eid, Position).square])
                       if _fits(world, eid, sq)), None)
            if to is not None:
                place(world, eid, to)
                heights.settle(world, [eid])

    def beside_party(self, world: World, many: int) -> list[Square]:
        by, shut = self.at(PARTY), self.shut | self.ways
        ring = [sq for sq in spread(set(by), 6) if self.inside(sq)]
        return sorted((sq for sq in ring if sq not in shut and not world.grid.bodies(sq)),
                      key=lambda sq: (min(distance(sq, p) for p in by), sq))[:many]


def _touching(squares: Iterable[Square]) -> list[frozenset[Square]]:
    """These squares, in the groups that touch."""
    left, out = set(squares), []
    while left:
        group, edge = set(), {left.pop()}
        while edge:
            group |= edge
            edge = {n for sq in edge for n in neighbours(sq)} & left
            left -= edge
        out.append(frozenset(group))
    return out


def _fits(world: World, eid: int, at: Square) -> bool:
    body = standing_at(world.need(eid, Position), at)
    return not world.grid.split(body) and all(
        world.grid.passable(sq) and not world.grid.bodies(sq) for sq in body)


def _covers(world: World, squares: frozenset[Square], how: str) -> None:
    """Whom it makes harder to hit: a word of `COVERS`."""
    label = f"map:{min(squares)}"

    def hides(ctx: dict[str, Any]) -> bool:
        if how == PAST:
            a, b = (world.get(ctx.get(end, 0), Position) for end in ("attacker", "target"))
            return a is not None and b is not None and all(
                world.grid.cover(x, y, blockers=set(squares)) is not Cover.NONE
                for x in a.squares for y in b.squares)
        ends = ("target", "attacker") if how == BOTH else ("target",)
        return any((at := world.get(ctx.get(end, 0), Position)) is not None
                   and bool(at.squares & squares) for end in ends)

    def give(_ev: TurnStart | None = None) -> None:
        """To everybody, and to whoever has come since."""
        for eid, _ in list(world.each(Side)):
            mods = world.get(eid, Mods)
            if mods is not None and not any(m.label == label for m in mods.items):
                mods.items.append(Mod("cover", 2, label=label, when=hides))

    world.bus.on(TurnStart, give)


def _floors(said: Any, rows: list[str], wrong: Callable[[str], None],
            ) -> tuple[tuple[str, frozenset[Square]], ...]:
    if said is None:
        return ()
    if isinstance(said, str) and said.strip():
        said = {"rows": ["x" * len(row) for row in rows], "key": {"x": said}}
    if (not isinstance(said, dict) or set(said) != {"rows", "key"}
            or not isinstance(said["rows"], list) or not isinstance(said["key"], dict)
            or not all(isinstance(r, str) for r in said["rows"])
            or [len(r) for r in said["rows"]] != [len(r) for r in rows]
            or set("".join(said["rows"])) != set(said["key"])
            or not all(isinstance(w, str) and w.strip() for w in said["key"].values())):
        wrong("the floor is one word, or rows as big as the map's and a key with a "
              "word for each letter in them")
        return ()
    return tuple((word.strip(), frozenset(
        (x, y) for y, row in enumerate(said["rows"]) for x, one in enumerate(row)
        if one == letter)) for letter, word in said["key"].items())


NUMBERS = ("locked", "stuck", "breaks")
YES = ("barred", "open", "theirs")


def _leaf(said: dict[str, Any]) -> Leaf | None:
    rest = {k: v for k, v in said.items() if k != "is"}
    if (set(rest) - {*NUMBERS, *YES}
            or not all(type(rest[k]) is int and 1 <= rest[k] <= 40
                       for k in NUMBERS if k in rest)
            or not all(rest[k] is True for k in YES if k in rest)
            or ("open" in rest and set(rest) & {"locked", "stuck", "barred"})):
        return None
    return Leaf(**rest)


def read(raw: Any, where: str, foes: list[tuple[str, int, bool, str]],
         label: Callable[[str], bool], problems: list[str],
         traps: Iterable[tuple[str, int]] = (),
         allies: Iterable[str] = ()) -> Plan | None:
    """`foes` is each line's name, how many, whether they need squares from the start,
    and the letter they are at, if it says. `traps` is each one's name and how many, and
    `allies` their names. `label` says whether a word is a sort of rough ground."""
    before = len(problems)

    def wrong(what: str) -> None:
        problems.append(f"{where}: map: {what}")

    if not isinstance(raw, dict) or set(raw) - {"rows", "key", "floor", "lines", "heights"}:
        wrong("it is 'rows' and a 'key', and a 'floor', 'lines' and 'heights' if you like")
        return None
    rows, key = raw.get("rows"), raw.get("key", {})
    if (not isinstance(rows, list) or not all(isinstance(r, str) for r in rows)
            or not SMALLEST <= len(rows) <= LARGEST
            or len({len(r) for r in rows}) != 1
            or not SMALLEST <= len(rows[0]) <= LARGEST):
        wrong(f"rows are {SMALLEST} to {LARGEST} strings, all equally long")
        return None
    if not isinstance(key, dict):
        wrong("the key says what each letter is")
        return None
    ground: list[tuple[str, Ground]] = []
    names: list[tuple[str, str]] = []
    friends: list[tuple[str, str]] = []
    leaves: list[tuple[str, Leaf]] = [(DOOR, Leaf())]
    gate: list[str] = []
    fences: list[tuple[str, str, bool]] = []
    under: list[tuple[str, str]] = []
    harms: list[str] = []
    set_up: list[tuple[str, str]] = []
    plates: list[tuple[str, str]] = []
    walled: list[str] = []
    whole: list[tuple[str, str]] = []
    known = {name.lower() for name, *_ in foes}
    many_traps = {name.lower(): many for name, many in traps}
    for letter, said in key.items():
        if len(letter) != 1 or letter in (WALL, FLOOR, ROUGH, PARTY, DOOR, " "):
            wrong(f"{letter!r} can't be a letter in the key")
        elif isinstance(said, str) or (
                isinstance(said, dict) and set(said) == {"foe", "on"}):
            if isinstance(said, dict):
                under.append((letter, str(said["on"])))
                said = str(said["foe"])
            names.append((letter, said.lower()))
            if said.lower() not in known:
                wrong(f"{letter!r} is {said!r}, and no foe here is called that")
        elif isinstance(said, dict) and ("trap" in said or "sets_off" in said):
            where_of = str(said.get("trap", said.get("sets_off"))).lower()
            if (set(said) not in ({"trap"}, {"trap", "wall"}, {"trap", "whole"},
                                  {"trap", "whole", "slow"}, {"sets_off"},
                                  {"trap", "on"}, {"trap", "whole", "on"},
                                  {"sets_off", "on"})
                    or said.get("wall", True) is not True
                    or said.get("whole", True) is not True):
                wrong(f"{letter!r} is a 'trap', with 'wall' (true) if it is in one, or "
                      "'whole' (true) if all its squares are one trap, and then 'slow' "
                      "if they are hard going, or it 'sets_off' one; and one that isn't "
                      "in a wall may be 'on' the letter of some ground")
            elif "slow" in said and not label(str(said["slow"])):
                wrong(f"{letter!r}: {said['slow']!r} is no sort of rough ground we know")
            elif where_of not in many_traps and said.get("sets_off") != BARS:
                wrong(f"{letter!r} is of {where_of!r}, and no trap here is called that")
            else:
                (set_up if "trap" in said else plates).append((letter, where_of))
                walled += [letter] * ("wall" in said)
                if "on" in said:
                    under.append((letter, str(said["on"])))
                if "whole" in said:
                    whole.append((letter, str(said.get("slow", ""))))
        elif isinstance(said, dict) and set(said) == {"ally"}:
            friends.append((letter, str(said["ally"]).lower()))
            if friends[-1][1] not in {name.lower() for name in allies}:
                wrong(f"{letter!r} is {said['ally']!r}, and no ally here is called that")
        elif said == {"is": BARS}:
            gate.append(letter)
        elif isinstance(said, dict) and said.get("is") == FENCE:
            fences.append((letter, str(said.get("what", "")).strip(), "low" in said))
            if (set(said) - {"low"} != {"is", "what"} or not fences[-1][1]
                    or said.get("low", True) is not True):
                wrong(f"{letter!r}: a {FENCE} has 'what' it is, 'low' (true) if one sees "
                      "over it, and nothing more")
        elif said == {"is": HARM}:
            harms.append(letter)
        elif isinstance(said, dict) and said.get("is") == "door":
            if (leaf := _leaf(said)) is None:
                wrong(f"{letter!r}: a door has {', '.join(NUMBERS)} (a number from 1 to "
                      f"40) and {', '.join(YES)} (true), and an open one is not shut "
                      "in any way")
            else:
                leaves.append((letter, leaf))
        elif (not isinstance(said, dict)
              or set(said) - {"is", "what", "cover", "dim", "hides", "up", HARM,
                              *(["slow"] * (said.get("is") == SLOW))}
              or said.get(HARM, True) is not True
              or said.get("is") not in KINDS or not str(said.get("what", "")).strip()
              or said.get("cover", IN) not in COVERS
              or said.get("hides", True) is not True
              or said.get("up", UPS[0]) not in UPS
              or not isinstance(said.get("dim", False), bool)):
            wrong(f"{letter!r} is a foe's name, or 'is' ({', '.join(KINDS)}) and "
                  "'what', with 'cover' ({', '.join(COVERS)}) and 'dim' if the page says so, "
                  "'hides' (true) if nobody sees past it, or 'up' for stairs "
                  f"({', '.join(UPS)})")
        elif said["is"] == SOLID and set(said) - {"is", "what", HARM}:
            wrong(f"{letter!r} is solid, so nobody stands in it")
        elif said["is"] == SLOW and ("slow" in said or "hides" not in said) and not label(
                sort := said.get("slow", said["what"])):
            wrong(f"{letter!r}: {sort!r} is no sort of rough ground we know; 'slow' may "
                  "name one, and 'what' is then free")
        else:
            ground.append((letter, Ground(said["is"], said["what"].strip(),
                                          said.get("cover", ""), said.get("dim", False),
                                          "hides" in said, said.get("slow", ""),
                                          said.get("up", ""))))
            harms += [letter] * (HARM in said)
    hard = {k for k, g in ground if g.kind == SOLID}
    stood = {ROUGH, *harms, *(k for k, _ in ground), *(k for k, _ in whole)} - hard
    for letter, on in under:
        if on not in stood:
            wrong(f"{letter!r} stands on {on!r}, which is no ground on this map")
    drawn = set("".join(rows))
    if odd := sorted(drawn - {WALL, FLOOR, ROUGH, PARTY, DOOR, *key}):
        wrong(f"nothing says what {', '.join(map(repr, odd))} is")
    if spare := sorted(set(key) - drawn):
        wrong(f"{', '.join(map(repr, spare))} is in the key and not on the map")
    plan = Plan(tuple(rows), tuple(ground), tuple(names), tuple(friends),
                _floors(raw.get("floor"), rows, wrong), tuple(leaves),
                frozenset((x, y) for y, row in enumerate(rows)
                          for x, one in enumerate(row) if one in gate), tuple(under),
                tuple(harms), tuple(set_up), tuple(plates), tuple(walled),
                tuple(whole), tuple(fences), read_lines(raw.get("lines"), rows, wrong, _leaf))
    for name, many in many_traps.items():
        if not (found := len(plan.trap_bodies(name))) or found % many:
            wrong(f"{many} of the trap {name!r} are here, and it has {found} "
                  f"{'places' if plan.whole else 'squares'}")
    if plan.of_trap(BARS, plates=True) and not plan.gate:
        wrong("something sets off the bars, and there are none")
    if len(_touching(plan.gate)) > 1:
        wrong("the bars are one gate, so their squares touch")
    if not plan.at(PARTY):
        wrong(f"no {PARTY!r}, so the party starts nowhere")
    asked: dict[str, int] = {}
    at: dict[tuple[str, str], int] = {}
    for name, many, here, spot in foes:
        if spot and (spot, name.lower()) not in plan.foes:
            wrong(f"{name!r} is at {spot!r}, which is no letter of theirs in the key")
        elif here:
            asked[name.lower()] = asked.get(name.lower(), 0) + many
            at[name, spot] = at.get((name, spot), 0) + many
    for (name, spot), many in at.items():
        if spot and (found := len(plan.spots(name, spot))) < many:
            wrong(f"{many} of {name!r} start at {spot!r}, and it has {found} squares")
    for name, many in asked.items():
        if (found := len(plan.spots(name))) < many:
            wrong(f"{many} of {name!r} start here, and it has {found} squares for them")
    plan = replace(plan, high=heights.read(raw.get("heights"), rows, plan.shut, wrong))
    if len(problems) > before:
        return None
    reached, queue = {plan.at(PARTY)[0]}, [plan.at(PARTY)[0]]
    shut = plan.shut
    while queue:
        at_ = queue.pop()
        for sq in neighbours(at_):
            if (plan.inside(sq) and sq not in shut and sq not in reached
                    and not plan.between(at_, sq)):
                reached.add(sq)
                queue.append(sq)
    cut = [sq for letter in (PARTY, *(k for k, _ in (*names, *friends))) for sq in plan.at(letter)
           if sq not in reached]
    if cut:
        wrong(f"nobody can walk between the party and {cut[0]}, counted from 0 "
              "at the top left")
    return plan if len(problems) == before else None
