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
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

from combat_engine.engine import Action, Encounter, World, legal, perform
from combat_engine.engine.components import Health, Side, Team
from combat_engine.engine.query import alive, can_act, mind
from combat_engine.policy import spending, threat
from combat_engine.story import Shape, away, corners_of, ways_through
from combat_engine.story.plain import listed
from combat_engine.story.seat import Tally, Way
from combat_engine.story.table import characters

from . import asks, dangers, picking, whose
from .render import _speed, _wet, one_thing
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

    #: The heroes the player holds, now. It can change at any time. #2399.
    mine: frozenset[int] = frozenset()
    #: The seat it is played from.
    seat: Seat | None = None
    #: False once the player has said "play it for me".
    by_hand: bool = True
    over: bool = False
    #: True while the story plays and the player waits.
    playing: bool = True
    #: What stops the party running, as the last turn began. None before the first.
    stuck: str | None = None
    #: How the party runs once this turn is over: `away.CARRY` or `ALONE`.
    runs: str = ""
    left: bool = False
    #: What running would come to, each way there is to do it.
    ways_out: Callable[[], list[dict[str, str]]] = list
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

    def act(self, index: int, whom: Sequence[int] = ()) -> None:
        options = self.options()
        if not 0 <= index < len(options):
            raise IndexError(f"no option {index}")
        actor = self.current
        self._hand(picking.aimed(self.world, actor, options[index], whom)
                   if whom and actor is not None else options[index])

    def answer(self, index: int) -> None:
        question = self.gate.question
        if question is not None:
            self._hand(question.options[max(0, min(index, len(question.options) - 1))])

    def end_turn(self) -> None:
        for option in self.options():
            if option.kind == "end":
                self._hand(option)
                return

    def running(self) -> dict[str, Any] | None:
        """What the page says about running from this fight. #2245."""
        if self.stuck is None or not self.by_hand:
            return None
        open_ = not (self.over or self.stuck)
        return {"why_not": self.stuck, "ways": self.ways_out() if open_ else [],
                "soon": bool(self.runs), "left": self.left}

    def run(self, how: str) -> None:
        """The party runs, once this turn is over. On the player's own turn that is now.
        Refused, the `ValueError` says why."""
        now = self.running()
        if now is None or self.over:
            raise ValueError("There is no fight to run from now.")
        if self.stuck:
            raise ValueError(self.stuck)
        if how not in {w["how"] for w in now["ways"]}:
            raise ValueError("That is no way to run.")
        self.runs = how
        question = self.gate.question
        if question is None:
            self.end_turn()
        elif question.kind == "run":
            self.answer(0)
        elif question.kind == "way":
            self.answer(len(question.options) - 1)  # there is no turn left to do it in

    def _slot(self, actor: int) -> int | None:
        return (self.seat.party.index(actor)
                if self.seat is not None and actor in self.seat.party else None)

    def habits(self, actor: int) -> asks.Habits:
        """On the hero's own sheet, so they go along into the next fight and the next story."""
        slot = self._slot(actor)
        return (super().habits(actor) if slot is None or self.seat is None
                else self.seat.story.campaign.party.sheets[slot].habits)

    def keep_habits(self, actor: int) -> None:
        from .story import note_habits

        slot = self._slot(actor)
        if slot is not None and self.seat is not None:
            note_habits(self.seat.story, slot)

    def hands(self) -> dict[str, Any] | None:
        """Who plays whom, for the page. #2399."""
        if self.seat is None or self.over or not self.by_hand:
            return None
        return {"who": self.seat.story.fights, "each": [
            {"id": self.wire.id(eid), "name": self.wire.label(eid),
             "plays": eid in self.mine, "ally": eid not in self.seat.party}
            for eid in (*self.seat.party, *self.seat.allies()) if alive(self.world, eid)]}

    def spends(self) -> list[dict[str, Any]]:
        """The player's own heroes nobody has said may use up what they carry. #1102."""
        if self.seat is None or not (self.awaiting and self.by_hand):
            return []
        return [{**one, "id": self.wire.id(eid), "plays": eid in self.mine}
                for eid, one in self.seat.unsaid(self.world, self.wire).items()]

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

    def _moves(self, actor: int) -> bool:
        """Does the player choose this one's move? Whoever dominates it does. #2587."""
        return self._held(mind(self.fight.world, actor))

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
        while self._moves(actor):
            end = next(o for o in options if o.kind == "end")
            down = world.need(actor, Health).hp <= 0 and len(options) == 1
            # Won in the middle of the turn, or down or dead with nothing to choose.
            if encounter.winner is not None or down or self.fight.runs:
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
        held = self._held(actor) if kind == "trigger" else self._moves(actor)
        if held and self.fight.encounter.started and len(options) > 1:
            if kind == "trigger" and (
                    said := asks.settled(self.fight, actor, options)) is not None:
                return said
            said = self._ask(Question(kind, actor, prompt, list(options)))
            if said is not FOR_ME:
                return said
        return self.computer.decide(world, actor, kind, options, prompt)

    def trigger(self, world: World, encounter: Encounter, actor: int,
                options: list[Any], prompt: str) -> Any:
        if self._held(actor) and encounter.started:
            if (said := asks.settled(self.fight, actor, options)) is not None:
                return said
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


#: What they do with whoever they catch, in words for the player.
_CATCH = {"prisoner": "They take prisoners.", "eaten": "They eat whoever they catch.",
          "raised": "Whoever they kill gets up again on their side.",
          "dead": "They kill whoever they catch."}


def _ways_out(fight: StoryFight, scene: Any, party: list[int],
              sheets: list[Any]) -> list[dict[str, str]]:
    """Each way to run: who is carried, who is left, and whether the foes can follow."""
    world, label = fight.world, fight.wire.label
    fallen = [i for i, eid in enumerate(party) if not can_act(world, eid)]
    # How far anybody swims is rolled only as they go.
    sure = (("They may come after you. ", "They may not be able to come after you. ")
            if _wet(world) else
            ("They are fast enough to come after you. ", "They won't come after you. "))
    out = []
    for how in (away.CARRY, away.ALONE) if fallen else (away.ALONE,):
        plan = away.plan(world, scene, party, sheets, how, speed_of=_speed)
        behind = [i for i in fallen if any(sheets[i] is s for s in plan.behind)]
        said = "Run"
        if taken := [label(party[i]) for i in fallen if i not in behind]:
            said += f", and carry {listed(taken)}"
        if behind:
            who = listed([label(party[i]) for i in behind])
            said += f", and leave {who} behind"
        caught = plan.slowest or plan.behind
        out.append({"how": how, "label": said, "says": (
            sure[0] if plan.slowest else sure[1]) + (_CATCH[plan.fate] if caught else "")})
    return out


class Seat:
    """The player's place at a story's table: one for each scene that is played."""

    def __init__(self, story: Story) -> None:
        self.story = story
        self.fight: StoryFight | None = None
        self._shown = self._begun = False
        #: The adventure's own names for its creatures.
        self.names: dict[int, str] = {}
        #: The round the player was last asked whether the others run.
        self._asked = -1
        #: The party on the board, in the order of its sheets, and the allies the player
        #: took over for this fight.
        self.party: list[int] = []
        self.taken: frozenset[int] = frozenset()
        #: May this hero of the player's own use up what they carry? For one fight. #1102.
        self.may: dict[int, bool] = {}

    def _mine(self) -> frozenset[int]:
        return self.taken | {eid for slot, eid in enumerate(self.party)
                             if whose.plays(self.story, slot)}

    def _own(self) -> list[int]:
        """The player's own heroes, whoever plays them in this fight."""
        return [eid for slot, eid in enumerate(self.party)
                if self.story.campaign.controls(slot) == "human"]

    def unsaid(self, world: World, wire: Wire) -> dict[int, dict[str, Any]]:
        """Whom to ask about before the computer plays them, and what they carry. In a hard
        fight companions may use it up, and the player's own hero never unasked. #1102."""
        if self.story.god:
            return {}
        open_ = [e for e in self._own() if e not in self.may and alive(world, e)]
        if not open_ or not spending.hard_fight(world):
            return {}
        return {eid: {"name": self.story.campaign.persona(self.party.index(eid)).name,
                      "what": list(dict.fromkeys(wire.power(ref) for ref in things))}
                for eid in open_ if (things := spending.carries(world, eid))}

    def allow(self, world: World, eid: int, yes: bool) -> None:
        """The player has said whether their own hero may, in this fight."""
        if eid not in self._own():
            raise ValueError("That is not your own hero.")
        self.may[eid] = yes
        self._let(world)

    def _let(self, world: World) -> None:
        own = self._own()
        spending.let(world, [e for e in self.party
                             if (self.may.get(e, False) if e in own else True)])

    def _ask_first(self, world: World, mine: frozenset[int]) -> None:
        """Of heroes the computer plays from the start, before anybody moves."""
        # No trait is armed yet. What a power is worth now must not be kept for the fight.
        kept = threat.other_stores(world, "before the fight")
        try:
            open_ = self.unsaid(world, Wire.of(world))
        finally:
            threat.put_stores(world, kept)
        for eid, one in open_.items():
            if eid not in mine:
                said = self.story.gate.ask_free(0, "spend", "", [one])
                self.allow(world, eid, said == 0)

    def allies(self) -> list[int]:
        """Who fights beside the party and is none of it: the computer's, unless taken."""
        if self.fight is None:
            return []
        sides = ((eid, self.fight.world.get(eid, Side)) for eid in self.names)
        return [eid for eid, side in sides if side is not None
                and side.team is Team.PC and eid not in self.party]

    def take(self, eid: int, mine: bool) -> None:
        """The player takes somebody on the board, or hands them to the computer."""
        if eid in self.party:
            whose.hand(self.story, self.party.index(eid), mine)
        elif eid in self.allies():
            self.taken = self.taken | {eid} if mine else self.taken - {eid}
            self.rehand()
        else:
            raise ValueError("They are not on your side.")

    def rehand(self) -> None:
        """Somebody else plays some of the party from now on. Is the player being asked
        for one who is no longer theirs, the computer answers."""
        fight = self.fight
        if fight is None or fight.over:
            return
        fight.mine = self._mine()
        asked = fight.gate.question
        turn = asked.chooser if asked else fight.current
        if turn is None or mind(fight.world, turn) not in fight.mine:
            fight._hand(FOR_ME)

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
        self.party, self.taken, self.may = party, frozenset(), {}
        mine = self._mine()
        self._let(world)
        self._ask_first(world, mine)
        if not mine:
            return policy
        self.fight = StoryFight(
            id=uuid.uuid4().hex[:12], world=world, encounter=encounter,
            wire=Wire.of(world), policy=policy, seed=campaign.seed,
            level=min(s.level for s in campaign.party.sheets), scaling="full",
            saved=dict(zip(party, campaign.party.sheets, strict=False)), mine=mine,
            seat=self)
        self.fight.doorways = self._doorways(world)
        scene = self.story.module.scenes.get(campaign.scene or "")
        if scene is not None:
            foes = [f.name for f in scene.foes]
            called = {k: g.what for k, g in scene.map.ground} if scene.map else {}
            self.fight.dangers = {d.name: dangers.words(d, foes, called) for d in scene.dangers}
            self.fight.made_of = {d.name: dangers.made_of(d) for d in scene.dangers}
            self.fight.props = {
                d.name: (model, partial(dangers.stands, d)) for d in scene.dangers
                if (model := dangers.prop(d.name))}
            self.fight.plan = scene.map
            self.fight.bars = dangers.gate(scene.bars, scene.obstacles) if scene.bars else []
            self.fight.ways_out = partial(
                _ways_out, self.fight, scene, party, campaign.party.sheets)
        for slot, eid in enumerate(party):
            self.fight.wire.call(eid, campaign.persona(slot).name)
        self._shown, self._begun, self.names = False, False, {}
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
        if self.fight is None or self.fight.runs:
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

    def runs(self, why: str) -> str:
        """As each turn begins: does the party run? `why` is what stops it. #2245."""
        fight = self.fight
        if fight is None:
            return ""
        if not self._begun:
            # Nobody has moved. The page plays the turns before the player's from here. #2384.
            self._begun = True
            fight.look()
        fight.stuck = why
        how, fight.runs = fight.runs, ""
        if how and why:
            self.tell(why)
        # With no hero left standing the player has no turn to say it in.
        if not (how or why) and fight.by_hand and fight.mine and self._asked != (
                now := fight.world.round) and all(
                fight.world.need(e, Health).hp <= 0 for e in fight.mine):
            self._asked = now
            self.show()
            ways = {f"{w['label']}. {w['says']}".strip(): w["how"] for w in fight.ways_out()}
            how = ways.get(fight.ask(Question(
                "run", min(fight.mine), "None of your heroes is standing. The others fight "
                "on. Do they run?", ["Fight on", *ways])), "") or fight.runs
            fight.runs = ""
        if why:
            return ""
        fight.left = bool(how)
        return how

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
