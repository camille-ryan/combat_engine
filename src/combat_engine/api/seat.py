"""A story's fight, with the player's own hero in the player's hands. #2161.

The story plays its fights on its own thread and asks a policy what everybody does.
`Seat.sit` hands it one that asks the player for the heroes they hold and the computer
for the rest, so turns, reactions and choices inside a power all come through one door.

Two threads, and one of them moves at a time. The story's is the only one that touches
the world. A request says what the player chose, lets the story play on, and waits
until it is the player's move again. So a companion's turn runs inside the player's
request, as a monster's does in a single fight.
"""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

from combat_engine.engine import Action, Encounter, World, legal, perform
from combat_engine.engine.components import Health
from combat_engine.story import Shape, corners_of, ways_through
from combat_engine.story.seat import Tally, Way
from combat_engine.story.table import characters

from . import dangers
from .render import one_thing
from .session import SESSIONS, Question, Session
from .wire import Wire

if TYPE_CHECKING:
    from .story import Story

#: The player's answer when the computer is to go on from here.
FOR_ME = object()
#: The player's answer to an offer they do not take.
LEAVE = "Not this turn"


@dataclass
class StoryFight(Session):
    """What the fight page reads. The story owns the world; this only shows it."""

    #: The heroes the player holds.
    mine: frozenset[int] = frozenset()
    #: False once the player has said "play it for me".
    by_hand: bool = True
    over: bool = False
    #: True while the story plays and the player waits.
    playing: bool = True
    _said: Any = None
    _baton: threading.Condition = field(default_factory=threading.Condition)

    # -- the story's side ---------------------------------------------------

    def ask(self, question: Question | None) -> Any:
        """Stop until the player has chosen: an answer, or with no question an action."""
        with self._baton:
            self.gate.question = question
            self.playing = False
            self._baton.notify_all()
            self._baton.wait_for(lambda: self.playing)
            return self._said

    def close(self) -> None:
        """Nothing more will be asked. The board stays, to be looked at."""
        with self._baton:
            self.gate.question = None
            self.over, self.playing = True, False
            self._baton.notify_all()

    # -- the player's side --------------------------------------------------

    def _hand(self, said: Any) -> None:
        with self._baton:
            if self.playing or self.over:
                return
            self.gate.question = None
            self._said, self.playing = said, True
            self._baton.notify_all()
            self._baton.wait_for(lambda: not self.playing)

    def settled(self) -> None:
        """Wait until the board stands still, so that nobody reads it half moved."""
        with self._baton:
            self._baton.wait_for(lambda: not self.playing)

    @property
    def awaiting(self) -> bool:
        return not (self.over or self.playing)

    def options(self) -> list[Action]:
        return super().options() if self.awaiting else []

    def act(self, index: int) -> None:
        options = self.options()
        if not 0 <= index < len(options):
            raise IndexError(f"no option {index}")
        self._hand(options[index])

    def answer(self, index: int) -> None:
        question = self.gate.question
        if question is not None:
            self._hand(question.options[max(0, min(index, len(question.options) - 1))])

    def end_turn(self) -> None:
        for option in self.options():
            if option.kind == "end":
                self._hand(option)
                return

    def play_for_me(self) -> None:
        """The computer plays the rest, from wherever the fight is."""
        self.by_hand = False
        self._hand(FOR_ME)


class Hands:
    """A policy: the player's for the heroes they hold, the computer's for the rest."""

    def __init__(self, fight: StoryFight, seat: Seat) -> None:
        self.fight, self.seat, self.computer = fight, seat, fight.policy
        #: The story's own, which `sit` runs on.
        self.thread = threading.current_thread()

    def _held(self, actor: int) -> bool:
        # A roll made while the page is drawn can ask something too. That is a request
        # reading the board, and one that waited here would wait for itself.
        return (self.fight.by_hand and actor in self.fight.mine
                and threading.current_thread() is self.thread)

    def _ask(self, question: Question | None) -> Any:
        self.seat.show()
        return self.fight.ask(question)

    def act(self, world: World, encounter: Encounter, actor: int,
            options: list[Action]) -> Action:
        """The player's whole turn, and then the end of it.

        Played here and not one action at a time, because `take_turn` stops after a
        dozen: a guard for the computer, and no rule.
        """
        while self._held(actor):
            end = next(o for o in options if o.kind == "end")
            down = world.need(actor, Health).hp <= 0 and len(options) == 1
            # Won in the middle of the turn, or down or dead with nothing to choose.
            if encounter.winner is not None or down:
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
        # A choice made while the fight is set out is no move, as in a single fight.
        if self._held(actor) and self.fight.encounter.started and len(options) > 1:
            said = self._ask(Question(kind, actor, prompt, list(options)))
            if said is not FOR_ME:
                return said
        return self.computer.decide(world, actor, kind, options, prompt)

    def trigger(self, world: World, encounter: Encounter, actor: int,
                options: list[Any], prompt: str) -> Any:
        if self._held(actor) and encounter.started:
            said = self._ask(Question("trigger", actor, prompt, list(options)))
            if said is not FOR_ME:
                return said
        return self.computer.trigger(world, encounter, actor, options, prompt)

    def react(self, world: World, encounter: Encounter, actor: int,
              window: Any) -> Action | None:
        """The computer says which attack fits the opening, the player whether."""
        choice = self.computer.react(world, encounter, actor, window)
        if choice is not None and self._held(actor):
            who = self.fight.wire.label(window.provoker)
            said = self._ask(Question(
                "opening", actor, f"{who} gives you an opening. Attack?", [True, False]))
            return choice if said is FOR_ME or said else None
        return choice


def _one_of(name: str, n: int) -> str:
    """`the ash ghouls`, the second of them: `Ash ghoul 2`. Alone, `n` is 0."""
    name = re.sub(r"^(the|its|a|an) ", "", name.split(",")[0], flags=re.IGNORECASE)
    if n:
        for end, one in (("ies", "y"), ("ves", "f"), ("ches", "ch"), ("shes", "sh"),
                         ("sses", "ss"), ("xes", "x"), ("s", "")):
            if name.endswith(end) and not name.endswith(("ss", "us", "is")):
                name = name.removesuffix(end) + one
                break
        name = f"{name} {n}"
    return name[:1].upper() + name[1:]


class Seat:
    """The player's place at a story's table: one for each scene that is played."""

    def __init__(self, story: Story) -> None:
        self.story = story
        self.fight: StoryFight | None = None
        self._shown = False
        #: The adventure's own names for its creatures.
        self.names: dict[int, str] = {}

    def _doorways(self, world: World) -> list[list[tuple[int, int]]]:
        """The ways through a wall this scene's room has, if it was built with one."""
        scene = self.story.module.scenes.get(self.story.campaign.scene or "")
        if scene is None or not scene.room:
            return []
        room = Shape(world.grid.width, world.grid.height, scene.room[2])
        return ways_through(room) if corners_of(room) <= world.grid.blocking else []

    def sit(self, world: World, encounter: Encounter, policy: Any) -> Any:
        campaign = self.story.campaign
        party = characters(world)
        mine = frozenset(eid for slot, eid in enumerate(party)
                         if campaign.controls(slot) == "human")
        if not mine:
            return policy
        self.fight = StoryFight(
            id=uuid.uuid4().hex[:12], world=world, encounter=encounter,
            wire=Wire.of(world), policy=policy, seed=campaign.seed,
            level=min(s.level for s in campaign.party.sheets), scaling="full",
            saved=dict(zip(party, campaign.party.sheets, strict=False)), mine=mine)
        self.fight.doorways = self._doorways(world)
        scene = self.story.module.scenes.get(campaign.scene or "")
        if scene is not None:
            foes = [f.name for f in scene.foes]
            self.fight.dangers = {d.name: dangers.words(d, foes) for d in scene.dangers}
            self.fight.made_of = {d.name: dangers.made_of(d) for d in scene.dangers}
            self.fight.props = {
                d.name: (model, partial(dangers.stands, d)) for d in scene.dangers
                if (model := dangers.prop(d.name))}
            self.fight.bars = dangers.gate(scene.bars, scene.obstacles) if scene.bars else ""
        for slot, eid in enumerate(party):
            self.fight.wire.call(eid, campaign.persona(slot).name)
        self._shown, self.names = False, {}
        return Hands(self.fight, self)

    def called(self, eid: int, name: str) -> None:
        """The board says what the story says. Several of a kind are numbered."""
        if self.fight is None:
            return
        wire = self.fight.wire
        wire.refresh(self.fight.world)
        self.names[eid] = name
        alike = [e for e, given in self.names.items() if given == name]
        for n, each in enumerate(alike, 1):
            wire.known_as(each, _one_of(name, n if len(alike) > 1 else 0))

    def tell(self, words: str) -> None:
        """A line of the story's, put in the board's log where it belongs."""
        fight = self.fight
        if fight is not None and not fight.over and words.strip():
            fight.told.append((len(fight.world.bus.log),
                               words.strip().replace(" -- ", " \u2014 ")))

    def holds(self, actor: int) -> bool:
        return (self.fight is not None and self.fight.by_hand
                and actor in self.fight.mine)

    def offer(self, actor: int, ways: list[Way], tally: Tally | None = None) -> int | None:
        """Something else to do here. The last answer is to leave it, and costs nothing."""
        if self.fight is None:
            return None
        self.show()
        free = [way.action == "free" for way in ways]
        ask = ("It costs no action. Will you?" if all(free) else "Will you?" if any(free)
               else "Spend an action on it?")
        # One thing that several skills can do is said once, above them.
        one = f": {ways[0].what}" if one_thing(ways) else ""
        far = (f" It needs {tally.needs} success{'' if tally.needs == 1 else 'es'} before"
               f" {tally.limit} failure{'' if tally.limit == 1 else 's'}."
               f" So far: {tally.done} and {tally.failed}." if tally else "")
        said = self.fight.ask(Question(
            "way", actor, f"There is something else to do here{one}.{far} {ask}",
            [*ways, LEAVE]))
        return ways.index(said) if isinstance(said, Way) else None

    def far(self, actor: int, way: Way, squares: frozenset[tuple[int, int]]) -> None:
        """Mark on the board where they would have to start a turn for this."""
        if self.fight is None:
            return
        now = (actor, self.fight.world.round)
        self.fight.places = [p for p in self.fight.places if p[:2] == now]
        self.fight.places.append((*now, way.what, dangers.place(way), squares))

    def show(self) -> None:
        """Tell the story page there is a fight, the first time the player is needed."""
        if self._shown or self.fight is None:
            return
        self._shown = True
        SESSIONS[self.fight.id] = self.fight
        self.story.gate.post(0, "fight", "", [{"id": self.fight.id}])

    def rise(self) -> None:
        """The fight is over. The story goes on when the player comes back to it."""
        if self.fight is None:
            return
        self.fight.close()
        if self._shown:
            self.story.gate.wait()

    def leave(self) -> None:
        """Whatever happened, nobody may be left waiting on this fight."""
        if self.fight is not None:
            self.fight.close()
