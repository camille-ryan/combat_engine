"""Who answers for whom in a fight the page shows. #2161, #2704.

A fight plays on its own thread and asks one policy what everybody does. `Hands` is that
policy: it asks the player for the creatures they hold and the computer for the rest, so
turns, reactions and choices inside a power all come through one door, on anybody's turn.

Two threads, and one of them moves at a time. The fight's is the only one that touches the
world. A request says what the player chose, lets the fight play on, and waits until it is
the player's move again. A single fight, a day's and a story's all go this way.
"""

from __future__ import annotations

import threading
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from combat_engine.engine import Action, Encounter, World, legal, perform
from combat_engine.engine.components import Health
from combat_engine.engine.query import mind

from . import asks

if TYPE_CHECKING:
    from .seat import Seat
    from .session import Session

#: The player's answer when the computer is to go on from here.
FOR_ME = object()


@dataclass
class Question:
    kind: str
    chooser: int
    prompt: str
    options: list[Any]


class Asked:
    """What the player is being asked now, if anything."""

    def __init__(self) -> None:
        self.question: Question | None = None

    @property
    def busy(self) -> bool:
        return self.question is not None


class Left(BaseException):
    """Nobody holds this fight any more, so its thread may go."""


class Baton:
    """Whose move it is: the fight's thread's, or the player's.

    It knows nothing of the fight, so that a fight nobody holds can be let go of while its
    thread waits here.
    """

    def __init__(self) -> None:
        self._turn = threading.Condition()
        self._said: Any = None
        self._left = False
        #: True while the fight plays and the player waits.
        self.playing = False
        self.over = False
        #: How often the player has been waited for.
        self.asked = 0
        #: What went wrong, for the request that set it off.
        self.error: BaseException | None = None

    def wait(self) -> Any:
        """The fight's side: stop until the player has chosen."""
        with self._turn:
            self.playing, self.asked = False, self.asked + 1
            self._turn.notify_all()
            self._turn.wait_for(lambda: self.playing or self._left)
            if self._left:
                raise Left
            return self._said

    def close(self) -> None:
        """Nothing more will be asked."""
        with self._turn:
            self.over, self.playing = True, False
            self._turn.notify_all()

    def leave(self) -> None:
        with self._turn:
            self._left = True
            self._turn.notify_all()

    def hand(self, said: Any, asked: Asked) -> None:
        """The player's side: say it, and wait until the board stands still."""
        with self._turn:
            if not (self.playing or self.over):
                asked.question = None
                self._said, self.playing = said, True
                self._turn.notify_all()
        self.settled()

    def settled(self) -> None:
        with self._turn:
            self._turn.wait_for(lambda: not self.playing)
            wrong, self.error = self.error, None
        if wrong is not None:
            raise wrong


class Hands:
    """A policy: the player's for whom they hold, the computer's for the rest."""

    def __init__(self, fight: Session, seat: Seat | None = None) -> None:
        # Weakly: the fight's thread holds this while it waits.
        self._fight, self.seat, self.computer = weakref.ref(fight), seat, fight.policy
        #: The fight's own.
        self.thread = threading.current_thread()

    def _holds(self, actor: int) -> bool:
        fight = self._fight()
        return fight is not None and fight.holds(actor)

    def _listens(self) -> bool:
        """Can the player be asked? Not while the fight is set out. And a roll made while
        the page is drawn can ask something too: that is a request reading the board, and
        one that waited here would wait for itself."""
        fight = self._fight()
        return (fight is not None and fight.encounter.started and not fight.reading
                and threading.current_thread() is self.thread)

    def moves(self, actor: int) -> bool:
        """Does the player choose this one's move? Whoever dominates it does. #2587."""
        fight = self._fight()
        return fight is not None and self._listens() and fight.plays(actor)

    def _settled(self, actor: int, options: list[Any]) -> Any:
        fight = self._fight()
        return asks.settled(fight, actor, options) if fight is not None else None

    def _ask(self, question: Question | None) -> Any:
        if self.seat is not None:
            self.seat.show()
        fight = self._fight()
        if fight is None:
            return FOR_ME
        fight.gate.question = question
        baton = fight.baton
        del fight  # or it could never be let go of
        return baton.wait()

    def _stops(self) -> bool:
        """Does the party run from here? Then nobody has a turn left."""
        fight = self._fight()
        return fight is not None and bool(fight.runs)

    def act(self, world: World, encounter: Encounter, actor: int,
            options: list[Action]) -> Action:
        """The player's whole turn, and then the end of it.

        Played here and not one action at a time, because `take_turn` stops after a
        dozen: a guard for the computer, and no rule.
        """
        while self.moves(actor):
            end = next(o for o in options if o.kind == "end")
            down = world.need(actor, Health).hp <= 0 and len(options) == 1
            # Won in the middle of the turn, or down or dead with nothing to choose.
            if encounter.winner is not None or down or self._stops():
                return end
            choice = self._ask(None)
            if choice is FOR_ME:
                break
            if choice.kind == "end":
                return choice
            perform(world, encounter, actor, choice)
            options = legal(world, encounter, actor)
        return self.computer.act(world, encounter, actor, options)

    def decide(self, world: World, actor: int, kind: str, options: list[Any],
               prompt: str) -> Any:
        if kind == "trigger":
            # What answers something that happened is still the creature's own to use.
            return self.trigger(world, world.encounter, actor, options, prompt)
        if self._holds(mind(world, actor)) and len(options) > 1:
            if self._listens():
                said = self._ask(Question(kind, actor, prompt, list(options)))
                if said is not FOR_ME:
                    return said
            elif kind == "amount" and 0 in options:
                return 0  # what is theirs isn't spent unasked. #2704.
        return self.computer.decide(world, actor, kind, options, prompt)

    def trigger(self, world: World, encounter: Encounter, actor: int,
                options: list[Any], prompt: str) -> Any:
        if self._listens() and self._holds(actor):
            if (said := self._settled(actor, options)) is not None:
                return said
            if len(options) > 1:
                said = self._ask(Question("trigger", actor, prompt, list(options)))
                if said is not FOR_ME:
                    return said
        return self.computer.trigger(world, encounter, actor, options, prompt)

    def react(self, world: World, encounter: Encounter, actor: int,
              window: Any) -> Action | None:
        """The computer says which attack fits the opening, the player whether."""
        choice = self.computer.react(world, encounter, actor, window)
        if choice is not None and self._listens() and self._holds(actor):
            said = self._ask(Question(
                "opening", actor, f"{self._label(window.provoker)} gives you an opening. "
                "Attack?", [True, False]))
            return choice if said is FOR_ME or said else None
        return choice

    def _label(self, eid: int) -> str:
        fight = self._fight()
        return fight.wire.label(eid) if fight is not None else ""
