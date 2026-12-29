"""Foes on a page's map who haven't noticed the fight yet. #2297.

They are off the board until they do, so nobody is shown them and nobody can aim at
them. Then they come in on their own squares and roll for their turn. The numbers for
hearing are the Player's Handbook's, under Perception.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace

from combat_engine.engine import Side, Team, World
from combat_engine.engine.grid import Grid, distance, neighbours
from combat_engine.engine.query import alive, squares
from combat_engine.engine.skills import passive

from .lines import crosses
from .module import SEES, START, Scene
from .reflavour import Reflavour, Wave

Square = tuple[int, int]

#: The one switch. False and every foe is in the fight from the start.
FOES_WAIT = True

BATTLE, DOOR, WALL, FAR = 0, 5, 10, 2
#: Further off than this and it is harder to hear.
NEAR = 10

SAW, HEARD, OVER = (
    "There are more of them, and now they have seen the party.",
    "The noise of the fight brings more of them.",
    "Somebody else was here, and comes to see what the noise was about.")


def to_hear(grid: Grid, ear: Iterable[Square], noise: Iterable[Square]) -> int:
    """The number to hear a battle from there.

    Sound goes round corners, so a wall counts only when there is no open way about
    it, and a shut door only when every way is through one.
    """
    ear, noise = set(ear), set(noise)
    shut = {sq for door in grid.doors for sq in door.squares}
    # Walls on the lines between squares, and the doors in them.
    walls = grid.opaque - {pair for door in grid.doors for pair in door.sides}
    seen, edge, doors = set(ear), set(ear), 0
    while edge and not seen & noise and doors * DOOR < WALL:
        behind: set[Square] = set()
        while edge:
            step: set[Square] = set()
            for sq in edge:
                for n in neighbours(sq):
                    if n in seen or crosses(walls, sq, n):
                        continue
                    if not crosses(grid.opaque, sq, n):
                        step.add(n)
                    elif grid.passable(n):
                        behind.add(n)
            behind |= step & shut
            edge = {sq for sq in step if grid.passable(sq)}
            seen |= edge
        if seen & noise:
            break
        doors, edge = doors + 1, behind - seen
        seen |= behind
    through = min(doors * DOOR, WALL) if seen & noise else WALL
    off = min(distance(a, b) for a in ear for b in noise)
    return BATTLE + through + (FAR if off > NEAR else 0)


@dataclass(frozen=True)
class Foe:
    ref: str
    flavour: Reflavour
    at: Square
    body: frozenset[Square]
    hears: int
    #: It comes only if it sees them.
    deaf: bool

    @property
    def wave(self) -> Wave:
        return Wave(at=1, every=0, until=0, refs=(self.ref,), flavour=self.flavour,
                    name=self.flavour.name, when=("notice", 0), square=self.at)


def _sees(world: World, body: Iterable[Square], who: Iterable[Square]) -> bool:
    return any(world.grid.line_of_effect(a, b) for a in body for b in who)


def _party(world: World) -> set[Square]:
    return {sq for eid, side in world.each(Side)
            if side.team is Team.PC and alive(world, eid) for sq in squares(world, eid)}


def split(world: World, foes: list[tuple[int, str, Reflavour, Square]],
          needed: Collection[str]) -> dict[int, Foe]:
    """Which of these haven't noticed, by their place in the list.

    `needed` are names something else in the scene counts from the start. If nobody
    sees the party and the page has nobody start, the nearest and whoever sees that
    one begin the fight.
    """
    if not FOES_WAIT or not foes:
        return {}
    party = _party(world)
    body = [squares(world, eid) for eid, *_ in foes]
    in_it = {i for i in range(len(foes)) if _sees(world, body[i], party)}
    if not in_it and not any(flavour.joins == START for *_, flavour, _ in foes):
        first = min(range(len(foes)), key=lambda i: min(
            distance(a, b) for a in body[i] for b in party))
        in_it = {i for i in range(len(foes)) if _sees(world, body[i], body[first])}
    return {i: Foe(ref, flavour, at, frozenset(body[i]), passive(world, eid, "perception"),
                   flavour.joins == SEES)
            for i, (eid, ref, flavour, at) in enumerate(foes)
            if i not in in_it and flavour.joins != START
            and flavour.name.lower() not in needed}


class Unaware:
    """Who is still to notice, by their wave's place in the list."""

    def __init__(self, world: World, foes: dict[int, Foe]) -> None:
        self.world = world
        self.foes = foes
        self.noise: set[Square] = set()

    def heard(self, *who: int) -> None:
        """An attack was made, by one of these on another."""
        self.noise |= {sq for eid in who for sq in squares(self.world, eid)}

    def saw(self) -> list[int]:
        party = _party(self.world)
        return self._gone([i for i, foe in self.foes.items()
                           if _sees(self.world, foe.body, party)])

    def listened(self) -> list[int]:
        """Whoever hears what this turn sounded like, once it is over."""
        noise, self.noise = self.noise, set()
        return self._gone([i for i, foe in self.foes.items() if noise and not foe.deaf
                           and foe.hears >= to_hear(self.world.grid, foe.body, noise)])

    def everybody(self) -> list[int]:
        return self._gone([*self.foes])

    def _gone(self, which: list[int]) -> list[int]:
        for i in which:
            del self.foes[i]
        return which


def needed(scene: Scene) -> set[str]:
    """The names something in the scene counts on having here from the start."""
    out = {name for foe in scene.foes for name, _ in foe.needs}
    out |= {name for foe in scene.foes if foe.quits for want in foe.quits.when
            for name, _ in want.fallen}
    out |= {foe.goes_after for foe in scene.foes}
    out |= {str(foe.when[1]) for foe in scene.foes if foe.when and foe.when[0] == "acted"}
    # A rider and its mount: apart, each would come in by itself and on foot.
    out |= {name for foe in scene.foes if foe.rides for name in (foe.name, foe.rides)}
    if scene.sway is not None:
        out |= {scene.sway.by, scene.sway.whom}
    return {name.lower() for name in out if name}


def waves(foes: dict[int, Foe]) -> list[Wave]:
    return [replace(foe.wave, when=("notice", n)) for n, foe in enumerate(foes.values())]
