"""A foe that stops before it is dead: it runs, or it gives up. #1873, #2016.

The page says which foe and when. Overcoming is not killing, so the party is
paid for it either way.

**Running is a turn's work, not a vanishing.** It is decided as somebody's turn
ends, and the foe goes on its own next turn: so the party has until then, it
takes the swings that running past people invites, and one that is held fast
fights on.

**One that gives up stays on the board**, and hitting it brings it back in for
good, the same as one a hero talks down (`Cast.surrender`). A page may say an
attack on one wakes them all.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from combat_engine.engine import Ident, Side, Team, skills
from combat_engine.engine.cast import Cast
from combat_engine.engine.components import Health, Position
from combat_engine.engine.durations import When
from combat_engine.engine.ecs import World
from combat_engine.engine.events import AttackRolled, DamageApplied, TurnEnd
from combat_engine.engine.grid import distance
from combat_engine.engine.movement import walk
from combat_engine.engine.query import alive, bloodied, can_act, combatants, is_
from combat_engine.engine.types import ActionType, Condition

from .module import Quits, Until

if TYPE_CHECKING:
    from combat_engine.engine import Encounter

    from .seat import Seat

REF = "story:quits"


@dataclass(frozen=True)
class Part:
    """Who a creature is on the page, and what makes it stop."""

    name: str = ""
    quits: Quits | None = None


@dataclass(frozen=True)
class Guest:
    """One who ran from another fight: which, its name there, and how hurt."""

    one: str
    name: str
    hp: int


@dataclass(frozen=True)
class Apart:
    """On nobody's side: it fights the heroes and their other foes alike. #2393."""


def foes_up(world: World) -> int:
    """The heroes' foes still up, but for those on nobody's side."""
    return sum(side.team is Team.ENEMY and world.get(eid, Apart) is None
               and eid in combatants(world) and alive(world, eid)
               and not is_(world, eid, Condition.SURRENDERED)
               for eid, side in world.each(Side))


def take_sides(world: World) -> None:
    """Those on nobody's side are the heroes' foes once no other foe is up.

    The rules ask only the heroes and their foes whether a fight is over, so it would
    end with one of these still coming for them.
    """
    others = foes_up(world)
    for eid, _ in world.each(Apart):
        world.need(eid, Side).team = Team.NEUTRAL if others else Team.ENEMY


@dataclass
class Quitting:
    """Watches one fight. `say` is handed the record's line and the players'."""

    world: World
    say: Callable[[str, str], None]
    #: Are more of them still to come, whatever happens?
    coming: Callable[[], bool] = lambda: False
    #: Those whose nerve has gone, and who go on their next turn.
    running: set[int] = field(default_factory=set)
    #: Refs that left, and refs that gave up and were not hit again.
    ran: list[str] = field(default_factory=list)
    #: The same, by who it was on this board.
    left: dict[int, str] = field(default_factory=dict)
    #: Of those, the ones that got away: the page's name, and the hit
    #: points each had. #2098, #2100.
    fled: dict[str, list[int]] = field(default_factory=dict)
    #: Those a hero can talk into giving up, for as long as it is so.
    listens: set[int] = field(default_factory=set)
    #: Had their one chance to give up.
    asked: set[int] = field(default_factory=set)

    def attach(self) -> None:
        # Before the reinforcements' own, so a board with only prisoners left
        # reads as clear to them.
        self.world.bus.on(TurnEnd, self._turned, late=True)

    # -- who is still in it ---------------------------------------------------

    def _foes(self) -> list[int]:
        return [e for e in combatants(self.world)
                if alive(self.world, e)
                and self.world.need(e, Side).team is Team.ENEMY]

    def _fighting(self) -> list[int]:
        return [e for e in self._foes()
                if not is_(self.world, e, Condition.SURRENDERED)]

    def _reason(self, eid: int, part: Part) -> Until | None:
        """The first of the page's reasons that is so now."""
        assert part.quits is not None
        health = self.world.get(eid, Health)
        for want in part.quits.when:
            if want.bloodied and not bloodied(self.world, eid):
                continue
            if want.hp and (health is None or health.hp > want.hp):
                continue
            if want.left and (self.coming()
                              or len(self._fighting()) > want.left):
                continue
            if any(self._down(name) < most for name, most in want.fallen):
                continue
            return want
        return None

    def up(self, name: str) -> int:
        """How many of these are here and still in the fight."""
        return sum(1 for eid in self._fighting()
                   if (part := self.world.get(eid, Part)) is not None
                   and part.name == name)

    def _down(self, name: str) -> int:
        return sum(1 for eid, part in self.world.each(Part)
                   if part.name == name and not alive(self.world, eid))

    # -- as each turn ends ----------------------------------------------------

    def _turned(self, _ev: TurnEnd) -> None:
        for eid in self._fighting():
            part = self.world.get(eid, Part)
            if part is None or part.quits is None or (
                    eid in self.asked and eid not in self.running):
                continue
            why = self._reason(eid, part)
            if part.quits.talk is not None:
                (self.listens.discard if why is None else self.listens.add)(eid)
                continue
            # One about to run can still give up instead.
            if why is None or (eid in self.running and why.how == "runs"):
                continue
            self.asked.add(eid)
            if why.how == "runs":
                self.running.add(eid)
                self.say(f"{self._who(eid)} means to run.",
                         f"{part.name or 'One of them'} looks ready to run.")
            else:
                self.running.discard(eid)
                self._yield(eid, part)
        foes = self._foes()
        if foes and not self._fighting():
            self.all_stop(f"Only {len(foes)} left, and they have given up.",
                          "Nobody is left who wants to fight.")

    def all_stop(self, note: str, told: str) -> None:
        """Everybody still here is out of the fight, and paid for like the dead."""
        for eid in {*self._foes(), *(e for e, _ in self.world.each(Apart)
                                     if alive(self.world, e))}:
            self.world.drop(eid, Apart)
            self.ran.append(self._who(eid))
            self.left[eid] = self._who(eid)
            self.world.add(eid, Side(Team.NEUTRAL))
        self.say(note, told)

    def _who(self, eid: int) -> str:
        return self.world.need(eid, Ident).ref

    def talk(self, encounter: Encounter, actor: int, seat: Seat | None) -> str:
        """As a hero's turn starts: make one that listens give up. The skill
        tried, or `""`. The computer only tries what is likely to work."""
        world = self.world
        for eid in sorted(self.listens):
            part = world.get(eid, Part)
            if (part is None or part.quits is None or part.quits.talk is None
                    or not can_act(world, actor) or not alive(world, eid)
                    or is_(world, eid, Condition.SURRENDERED)):
                continue
            talk = part.quits.talk
            if (talk.unbloodied and bloodied(world, actor)) \
                    or not encounter.can_spend(actor, ActionType.STANDARD):
                continue
            from .seat import Way

            ways = [Way(talk.what, "standard", s, skills.modifier(world, actor, s), talk.dc)
                    for s in talk.skills]
            best = max(range(len(ways)), key=lambda i: ways[i].odds)
            if seat is not None and seat.holds(actor):
                got = seat.offer(actor, ways)
            else:
                got = best if ways[best].odds >= 0.5 else None
            if got is None or not encounter.spend(
                    actor, ActionType.STANDARD, purpose=f"talk:{ways[got].skill}"):
                continue
            skill = ways[got].skill
            if skills.check(world, actor, skill, talk.dc, purpose="talk").success:
                self.listens.discard(eid)
                self.asked.add(eid)
                self._yield(eid, part)
            else:
                self.say(f"{skill} DC {talk.dc} on {self._who(eid)}: failure",
                         f"{part.name or 'It'} will not listen, and fights on.")
            return skill
        return ""

    def _yield(self, eid: int, part: Part) -> None:
        cast = Cast(self.world, eid, REF)
        given = cast.condition(
            Condition.SURRENDERED, on=eid, until=When.ENCOUNTER)
        if given is None:
            return

        def wake() -> None:
            if given.ended:
                return
            self.world.effects.end(given, "attacked after giving up")
            cast.bonus("no_surrender", 1, on=eid, until=When.ENCOUNTER,
                       kind=REF)

        together = part.quits is not None and part.quits.together

        def meant(target: int) -> bool:
            at = self.world.get(target, Part)
            return target == eid or (
                together and at is not None and at.name == part.name)

        def hurt(ev: DamageApplied) -> None:
            if meant(ev.target) and ev.amount > 0:
                wake()

        def swung(ev: AttackRolled) -> None:
            by = self.world.get(ev.attacker, Side)
            if (together and meant(ev.target) and by is not None
                    and by.team is Team.PC):
                wake()

        self.world.bus.on(DamageApplied, hurt, late=True)
        self.world.bus.on(AttackRolled, swung, late=True)
        self.say(f"{self._who(eid)} gives up.",
                 (part.quits.says if part.quits else "")
                 or f"{part.name or 'One of them'} gives up.")

    # -- its own turn ---------------------------------------------------------

    def go(self, eid: int) -> bool:
        """Run, if it means to and can. True if that was its whole turn."""
        if eid not in self.running or not can_act(self.world, eid):
            return False
        part = self.world.need(eid, Part)
        assert part.quits is not None
        cast = Cast(self.world, eid, REF)
        moved = 0
        # Two moves: its move action, and its standard spent on another.
        for _ in range(2):
            paths = self.world.reachable_paths(eid, cast.speed_of(eid))
            near = [self.world.need(e, Position).square
                    for e in combatants(self.world)
                    if alive(self.world, e)
                    and self.world.need(e, Side).team is Team.PC
                    and self.world.get(e, Position) is not None]
            if not paths or not near:
                break
            away = max(sorted(paths), key=lambda sq: min(
                distance(sq, n) for n in near))
            moved += walk(self.world, eid, paths[away])
            if not alive(self.world, eid):
                return True
        if not moved:
            return False
        ref = self._who(eid)
        self.running.discard(eid)
        self.ran.append(ref)
        self.left[eid] = ref
        self.fled.setdefault(part.name, []).append(
            self.world.need(eid, Health).hp)
        self.say(f"{ref} runs, and is gone.",
                 part.quits.says
                 or f"{part.name or 'One of them'} turns and runs.")
        self.world.despawn(eid)
        return True
