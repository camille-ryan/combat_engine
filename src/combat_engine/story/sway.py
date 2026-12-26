"""A foe asks somebody on the party's side to change sides. #2017.

One page: as the villain's turn starts in round 3 he makes the bailiff an offer.
The bailiff takes it unless a hero speaks up, and wins a Diplomacy or Intimidate
check against the villain's Bluff.

**He makes up his mind on his own next turn**, so whoever acts before then may
speak. A player is asked; if none of them does, the best talker the computer
plays does it. One of them speaks, once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from combat_engine.engine import Side, Team
from combat_engine.engine.ecs import World
from combat_engine.engine.query import alive, can_act, combatants
from combat_engine.engine.rng import dice_or_flat

if TYPE_CHECKING:
    from .seat import Seat
    from .table import Table


@dataclass(frozen=True)
class Sway:
    """The page's own terms."""

    #: The foe who asks, and the ally who is asked, by the scene's names.
    by: str
    whom: str
    #: The round it is said in.
    at: int
    #: What the hero may roll, and the bonus the page prints for the foe.
    skills: tuple[str, ...]
    bonus: int
    #: What the players are told: the offer, a refusal, and a yes.
    says: str
    stays: str
    turns: str


@dataclass
class Swaying:
    """One fight's. `tell` is handed the record's line and the players'."""

    sway: Sway
    floor: Table
    tell: Callable[[str, str], None]
    #: What the players call the hero in this place of the party.
    who: Callable[[int], str]
    seat: Seat | None = None
    #: The ally who has been asked and not answered yet.
    waits: int | None = None
    made: bool = False
    #: Whoever went over, for the end of the fight: they are nobody's kill.
    turned: list[int] = field(default_factory=list)

    def go(self, world: World, actor: int) -> None:
        """As the turn of `actor` starts."""
        if self.waits is None:
            if self.made or world.round < self.sway.at \
                    or not _is(world, actor, self.sway.by) or not can_act(world, actor):
                return
            self.made = True
            self.waits = next((
                eid for eid in combatants(world) if _is(world, eid, self.sway.whom)
                and world.need(eid, Side).team is Team.PC and can_act(world, eid)), None)
            if self.waits is not None:
                self.tell(f"{self.sway.by} asks {self.sway.whom} to change sides",
                          self.sway.says)
            return
        if not alive(world, self.waits) or not any(
                _is(world, eid, self.sway.by) and alive(world, eid)
                for eid in combatants(world)):
            self.waits = None
        elif actor == self.waits:
            who = self._best(world)
            if who is None:
                self._over(world)
            else:
                self._speaks(world, *who)
        elif self.seat is not None and self.seat.holds(actor) and can_act(world, actor):
            self._ask(world, actor)

    def _heroes(self) -> dict[int, int]:
        return {self.floor.who(i): i for i in range(len(self.floor.party.sheets))}

    def _best(self, world: World) -> tuple[int, str] | None:
        """The best talker who can speak and was not asked, and the skill."""
        return max(((eid, skill) for eid in self._heroes() for skill in self.sway.skills
                    if can_act(world, eid)
                    and not (self.seat is not None and self.seat.holds(eid))),
                   key=lambda one: self._bonus(*one), default=None)

    def _bonus(self, eid: int, skill: str) -> int:
        return self.floor.modifier(self._heroes()[eid], skill)

    def _ask(self, world: World, actor: int) -> None:
        from .seat import Way

        assert self.seat is not None
        if actor not in self._heroes():
            return
        # The odds against a middling roll of theirs, theirs being hidden.
        got = self.seat.offer(actor, [
            Way(f"speak up, so {self.sway.whom} stays", "free", skill,
                self._bonus(actor, skill), 11 + self.sway.bonus)
            for skill in self.sway.skills])
        if got is not None:
            self._speaks(world, actor, self.sway.skills[got])

    def _speaks(self, world: World, eid: int, skill: str) -> None:
        def roll(bonus: int) -> int:
            return world.rng.roll(dice_or_flat("1d20")).total + bonus

        ours, theirs = roll(self._bonus(eid, skill)), roll(self.sway.bonus)
        who = self.who(self._heroes()[eid])
        self.tell(f"{who}, {skill}: {ours} against {self.sway.by}'s {theirs}",
                  f"{who} speaks up.")
        # A tie changes nothing, and they are on the party's side.
        if ours >= theirs:
            self.waits = None
            self.tell(f"{self.sway.whom} stays", self.sway.stays)
        else:
            self._over(world)

    def _over(self, world: World) -> None:
        assert self.waits is not None
        from .module import Quits, Until
        from .quits import Part

        world.need(self.waits, Side).team = Team.ENEMY
        # In it for what he was promised: with nobody to keep that, he runs.
        world.add(self.waits, Part(self.sway.whom, Quits(
            (Until(fallen=((self.sway.by, 1),)),))))
        self.turned.append(self.waits)
        self.waits = None
        self.tell(f"{self.sway.whom} changes sides", self.sway.turns)


def _is(world: World, eid: int, name: str) -> bool:
    from .quits import Part

    part = world.get(eid, Part)
    return part is not None and part.name.lower() == name.lower()


def read(raw: Any, where: str, foes: tuple[str, ...], allies: tuple[str, ...],
         known: Callable[[str], bool], problems: list[str]) -> Sway | None:
    before = len(problems)

    def bad(why: str) -> None:
        problems.append(f"{where}: sway: {why}")

    if not isinstance(raw, dict):
        bad("is an object")
        return None
    words = {k: str(raw.get(k, "")).strip()
             for k in ("by", "whom", "says", "stays", "turns")}
    for key, said in words.items():
        if not said:
            bad(f"needs {key!r}")
    for key, names, what in (("by", foes, "a foe"), ("whom", allies, "an ally")):
        if words[key] and words[key].lower() not in {n.lower() for n in names}:
            bad(f"{words[key]!r} is not the name of {what} here")
    numbers = {k: raw.get(k) for k in ("at", "bonus")}
    if any(type(n) is not int for n in numbers.values()):
        bad("'at' is a round and 'bonus' the page's number")
    elif numbers["at"] < 1:
        bad("'at' is round 1 or later")
    skills = raw.get("skills")
    if not isinstance(skills, list) or not skills \
            or not all(isinstance(s, str) and known(s) for s in skills):
        bad("'skills' is a list of skills a hero may roll")
        skills = []
    if odd := sorted(set(raw) - {*words, *numbers, "skills"}):
        bad(f"does not know {', '.join(odd)}")
    if len(problems) > before:
        return None
    got: dict[str, Any] = {**words, **numbers, "skills": tuple(skills)}
    return Sway(**got)
