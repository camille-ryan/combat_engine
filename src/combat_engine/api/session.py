"""One encounter, held open across HTTP requests.

The interesting problem here is that a power can ask a question halfway
through resolving. "One ally within 5 squares gains a bonus" -- which ally?
The engine asks through `world.decide`, which is an ordinary synchronous
call, and the answer has to come from a browser several seconds later.

`Turnstile` is the answer. The action runs on a worker thread; when it needs
a choice it parks on a queue and the request thread returns with `pending`
set. The player's answer goes back down the queue and the action carries on
from exactly where it stopped -- no replaying, no rollback, no partial state
to undo.

Only one action is ever in flight per session, so nothing races, and the
worker is the only thread that touches the world or the dice. Replay stays
exact.
"""

from __future__ import annotations

import queue
import threading
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from typing import Any

from combat_engine import story
from combat_engine.engine import (
    Action,
    Encounter,
    Ident,
    Team,
    World,
    legal,
    perform,
)
from combat_engine.engine.actions import recharge
from combat_engine.engine.events import OpportunityWindow, TurnStart
from combat_engine.engine.grid import Square
from combat_engine.engine.query import alive, mind
from combat_engine.policy import take_turn
from combat_engine.policy.doctrine import DoctrinePolicy
from combat_engine.story.battlemap import Plan
from combat_engine.transcript import Transcript

from . import asks, picking
from .mini import Watch
from .wire import Wire

#: Which four classes take the field. What each of them *knows* is dealt by
#: `chargen.spawn` from the registry -- this file used to keep its own list
#: of ids, `scripts/fight.py` kept another, and both had gone stale: the
#: party the server dealt out carried no class features at all, so its rogue
#: had no extra damage and its fighter could not mark.
#: `story` owns the roster now; this stays as a name for the transcript line
#: below and so nothing outside has to learn a new import.
PARTY = story.PARTY


@dataclass
class Question:
    kind: str
    chooser: int
    prompt: str
    options: list[Any]


class Turnstile:
    """Runs one action on a worker thread, stopping when it needs an answer."""

    def __init__(self) -> None:
        # **`Any`, not `int`, so a caller can park on something that is not
        # a choice from a list.** The engine's `decide` picks an option by
        # index and always will; the story loop's `ask_human` wants a line
        # of typed text. One queue serves both because only one question is
        # ever in flight. `answer` keeps its exact signature so the fight
        # path is unchanged. #930's UI needs the second shape.
        self._answers: queue.Queue[Any] = queue.Queue(maxsize=1)
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=1)
        self._thread: threading.Thread | None = None
        #: Between two scenes there is no question either, so that cannot say it. #2163.
        self.running = False
        self.question: Question | None = None
        self.error: BaseException | None = None

    @property
    def busy(self) -> bool:
        return self.question is not None

    @property
    def working(self) -> bool:
        """Something is being worked out, and nobody is asked anything."""
        return self.running and self.question is None

    def run(self, fn: Callable[[], None]) -> None:
        """Start `fn`. Returns once it finishes or parks on a question."""
        if self.running:
            raise RuntimeError("an action is already in flight")

        def body() -> None:
            try:
                fn()
            except BaseException as exc:
                self.error = exc
            self._events.put(("done", None))

        self.error, self.running = None, True
        self._thread = threading.Thread(target=body, daemon=True)
        self._thread.start()
        self._pump()

    def answer(self, index: int) -> None:
        """Hand back a choice and let the action carry on."""
        if self.question is None:
            return
        self.question = None
        self._answers.put(index)
        self._pump()

    def _pump(self) -> None:
        kind, payload = self._events.get()
        self.question = payload if kind == "ask" else None
        self.running = kind == "ask"
        if self.error is not None:
            err, self.error = self.error, None
            raise err

    # -- what the engine calls ----------------------------------------------

    def decide(self, actor: int, kind: str, options: list[Any], prompt: str) -> Any:
        """Called on the worker thread, from inside a power body."""
        if len(options) == 1:
            return options[0]
        self._events.put(("ask", Question(kind, actor, prompt, list(options))))
        index = self._answers.get()
        return options[max(0, min(index, len(options) - 1))]

    # -- the same machinery, for an answer that is not an index -------------

    def ask_free(self, actor: int, kind: str, prompt: str,
                 options: list[Any] | None = None) -> Any:
        """Park for a typed answer rather than a choice from a list.

        The story loop asks a person what their character *says*, which no
        list of options can express. Everything else about the parking is
        identical, which is why this shares `Turnstile` rather than
        copying forty lines of threading beside it.

        `options` is what the page shows beside the question. The answer is
        still whatever the caller reads it as.
        """
        self.post(actor, kind, prompt, options)
        return self.wait()

    def post(self, actor: int, kind: str, prompt: str,
             options: list[Any] | None = None) -> None:
        """Ask, and carry on working. `wait` gets the answer when it is wanted."""
        self._events.put(("ask", Question(kind, actor, prompt, options or [])))

    def wait(self) -> Any:
        return self._answers.get()

    def answer_free(self, said: Any) -> None:
        """Hand back a typed answer and let the worker carry on."""
        if self.question is None:
            return
        self.question = None
        self._answers.put(said)
        self._pump()


#: Which kind of option a clicked square resolves to, by the mode the page
#: asked for. `run` was unreachable by pointing until it was listed here: the
#: engine has offered `run` options for a while and the old reader tested only
#: for "shift", so the one surface most people play could not run.
#:
#: "walk" is the word the page has always sent for a plain move.
MODES = {"move": "move", "walk": "move", "shift": "shift", "run": "run",
         "jump": "jump", "climb": "climb"}


@dataclass
class Session:
    id: str
    world: World
    encounter: Encounter
    wire: Wire
    policy: DoctrinePolicy
    seed: int
    level: int
    scaling: str
    gate: Turnstile = field(default_factory=Turnstile)
    #: Every event of this fight, written to `logs/<id>.jsonl` as it happens.
    transcript: Transcript | None = None
    #: The ways through a wall across the room, for the page to draw. #2149.
    doorways: list[list[tuple[int, int]]] = field(default_factory=list)
    #: The scene's own map, if it has one. #2297.
    plan: Plan | None = None
    #: Where the hero whose turn it is could do something besides fight, had they started
    #: the turn there: whose turn, which round, what it is, and the squares. #2241.
    places: list[tuple[int, int, str, list[str], frozenset[tuple[int, int]]]] = (
        field(default_factory=list))
    #: What the gate across the room does, if there is one.
    bars: list[str] = field(default_factory=list)

    def hands(self) -> dict | None:
        """Who plays whom. Only a story's fight has it."""
        return None

    def spends(self) -> list[dict]:
        """Whom to ask about before they use up what they carry. Only a story's fight."""
        return []

    def running(self) -> dict | None:
        """What there is to say about running from it. Only a story's fight has it."""
        return None
    #: What each dangerous thing in the room does, by its name on the map.
    dangers: dict[str, list[str]] = field(default_factory=dict)
    #: And what it is made of, for its colour: "water", "fire".
    made_of: dict[str, str] = field(default_factory=dict)
    #: And the small model that stands there, with which of a zone's squares it is on.
    props: dict[str, tuple[str, Callable[[Collection[Square], Collection[Square]],
                                         list[Square]]]] = field(default_factory=dict)
    #: True while  is running somebody else's turn, so a
    #: character's triggered row asks the policy rather than parking a
    #: question the player has no way to answer.
    _theirs: bool = False
    #: True while the encounter is being set up, for the same reason and
    #: with a worse deadlock: `encounter.start()` arms every trait, and a
    #: trait that asks its owner something is asking before the session
    #: exists to be asked. The worker blocks on an answer that cannot be
    #: sent until `create` returns, and `create` cannot return until the
    #: worker unblocks, so the whole request hangs rather than erroring.
    #: A build choice made at arming time is a setup fact, and the policy
    #: is the right answerer for it.
    _setting_up: bool = False
    #: The saved group that is fighting, and its sheets by hero, in the file's order.
    group: str = ""
    saved: dict[int, story.Sheet] = field(default_factory=dict)

    def __post_init__(self) -> None:
        #: When anybody's mini changed, for the page to redraw it then. #2330.
        self.minis = Watch(self.world)
        #: Whose turn began under somebody else's will: who that is, by the event's number.
        self.ruled: dict[int, int] = {}
        self.world.bus.on(TurnStart, self._who_decides, late=True)

    def _who_decides(self, ev: TurnStart) -> None:
        if (master := mind(self.world, ev.actor)) != ev.actor:
            self.ruled[ev.seq] = master

    def plays(self, actor: int) -> bool:
        """Does the player choose what this creature does now? Whoever dominates it chooses
        on its turn, whichever side either of them is on. #2587."""
        from combat_engine.engine import Side

        side = self.world.get(mind(self.world, actor), Side)
        return side is not None and side.team is Team.PC

    # -- building -----------------------------------------------------------

    @classmethod
    def create(
        cls,
        *,
        seed: int,
        level: int = 1,
        scaling: str = "full",
        pcs: list[str] | None = None,
        enemies: list[str] | None = None,
        party: story.Party | None = None,
        scale: float = 1.0,
        on_fielded: Callable[[Session], None] | None = None,
        names: Sequence[str] = (),
        group: str = "",
    ) -> Session:
        # **`party` and `scale` are what an adventuring day adds**, and both
        # are pass-throughs to `story.field_encounter` rather than anything
        # this method decides. A day hands the same `Party` to every leg so
        # the wear carries across, and a `scale` so each leg is built to its
        # own share of the printed XP budget. `api.day` is the caller; a
        # single fight passes neither and is unchanged.
        # **One place fields an encounter**, and it is not here any more: this
        # method and `scripts/fight.build` were the same six steps twice over,
        # with the replay fixtures pinning the other one. #229.
        #
        # This path gains something by the move. Its own monster pick returned
        # `loader.pick(level)` raw, so the band was in id order -- an all-brute
        # line-up -- while the scripts copy had been ordering by role for a
        # while. `story.opposition` is the ordered one.
        # **Forget the threat cache before fielding a new board.** `policy.threat`
        # keys its scratch boards on `id(world)`, and a world that has been
        # collected frees its id for the next one -- so a long-lived server would
        # serve one session's figures for another session's creature. A
        # correctness fix with no visible symptom until it has one, which is why
        # it goes in with the renderer that started reading those figures. #262.
        #
        # Safe to clear wholesale: everything in there is derived and recomputed
        # on demand, and `scripts/winrate.py` clears per fight for this reason.
        from combat_engine.policy import threat as _threat_cache

        _threat_cache.clear()

        # **A one-off encounter draws its party now, which is the arcade
        # half of `#1249`.** Camille's ruling: *"CERTAINLY in both arcade and
        # story mode, they should be randomly chosen."* Story mode got it
        # from `api.day` handing a `Party` through; this path passed none, so
        # `field_encounter` built each character with no `build=` and no
        # `chassis=` and the resolver returned `options[0]` every time -- the
        # page served the same four builds whatever the seed.
        #
        # Drawn only when the caller named **neither** a party nor `pcs`. A
        # `pcs` list is a request for particular classes and must still win,
        # which is what `api.day` and every pinned test rely on.
        if party is None and not pcs:
            party = story.Party.of(level=level, seed=seed)
        if group and party is not None:
            # A budget is for a whole party, and a saved group may be one hero. #2147.
            scale *= len(party.sheets) / len(story.PARTY)
        on_board = story.field_encounter(
            seed, level, scaling=scaling, pcs=pcs, enemies=enemies,
            party=party, scale=scale,
        )
        world = on_board.world
        if not on_board.enemies:
            raise ValueError("no monster is fully written yet")
        fielded = on_board.enemies
        encounter = Encounter(world)
        policy = DoctrinePolicy()
        ident = uuid.uuid4().hex[:12]
        session = cls(
            id=ident,
            world=world,
            encounter=encounter,
            wire=Wire.of(world),
            policy=policy,
            seed=seed,
            level=level,
            scaling=scaling,
        )
        # In the party's order, as `story.harvest` reads them. A beast is not one.
        heroes = [eid for eid, ident in world.each(Ident) if ident.ref.startswith("c:")]
        for eid, name in zip(heroes, names, strict=False):
            session.wire.call(eid, name)
        if group and party is not None:
            session.group = group
            session.saved = dict(zip(heroes, party.sheets, strict=True))
        session._install()
        # **The one moment the party as it walked in exists.** `create` ends
        # by running the monsters' turns, so by the time it returns the
        # enemies may already have had a round -- a caller that snapshots the
        # party from the returned session is reading the party *after* being
        # shot at, not before. A day's per-leg curve is read as "walked in
        # with, left with", and without this hook its first number was
        # already the second one.
        if on_fielded is not None:
            on_fielded(session)
        # Attached before the fight starts, so initiative and the traits
        # armed at the top of round one are in the file like everything
        # else. A transcript that begins on round two is a transcript of
        # the wrong fight.
        session.transcript = Transcript.open(
            ident,
            {
                "seed": seed,
                "level": level,
                "scaling": scaling,
                "pcs": list(pcs or PARTY),
                "enemies": fielded,
                # Recorded so a transcript of a day's third fight says it was
                # the third and what it was built to, which the log otherwise
                # cannot distinguish from a standalone fight at that level.
                "scale": scale,
            },
        )
        session.transcript.attach(world)
        session._setting_up = True
        try:
            encounter.start()
        finally:
            session._setting_up = False
        session.look()
        session._run_monsters()
        return session

    def _install(self) -> None:
        """Characters ask the player; monsters ask the policy."""
        from combat_engine.engine import Side

        def ready(ev: TurnStart) -> None:
            # `take_turn` rolls this for whoever the computer plays.
            side = self.world.get(ev.actor, Side)
            if side and side.team is not Team.PC and self.plays(ev.actor):
                recharge(self.world, ev.actor)

        self.world.bus.on(TurnStart, ready, late=True)

        def decide(actor: int, kind: str, options: list[Any], prompt: str) -> Any:
            # What answers something that happened is still the creature's own to use.
            side = self.world.get(actor, Side)
            asked = side and side.team is Team.PC if kind == "trigger" else self.plays(actor)
            # `theirs` is the same rule `on_window` below already states:
            # a question parked inside somebody else's action cannot be
            # answered, because the answer arrives on a request that cannot
            # be made until this one returns. `_run_monsters` runs the
            # monsters' turns inside the player's `act`, so a character's
            # triggered row offered during a monster's move deadlocked the
            # whole session -- the worker blocked on `_answers.get()` and
            # the HTTP call never came back. The first row in the tree to
            # be offered that way hung the app at round 3.
            if asked and not (self._theirs or self._setting_up):
                said = asks.settled(self, actor, options) if kind == "trigger" else None
                return self.gate.decide(actor, kind, options, prompt) if said is None else said
            return self.policy.decide(self.world, actor, kind, options, prompt)

        self.world.decider = decide

        def on_window(ev: OpportunityWindow) -> None:
            # An opportunity attack is taken by whoever is provoked, on either
            # side, and it interrupts a move already in progress. Asking a
            # human here would mean parking a question inside somebody else's
            # action, so for now the policy answers for both sides.
            choice = self.policy.react(self.world, self.encounter, ev.actor, ev)
            if choice is not None:
                perform(self.world, self.encounter, ev.actor, choice)

        self.world.bus.on(OpportunityWindow, on_window)

    # -- playing ------------------------------------------------------------

    @property
    def current(self) -> int | None:
        return self.world.turn

    @property
    def awaiting(self) -> bool:
        """Is it a character's turn, with the player owed a decision?"""
        if self.gate.busy:
            return True
        actor = self.current
        if actor is None or self.encounter.finished:
            return False
        return self.plays(actor)

    def options(self) -> list[Action]:
        actor = self.current
        if actor is None or self.encounter.finished or self.gate.busy:
            return []
        return legal(self.world, self.encounter, actor)

    def act(self, index: int, whom: Sequence[int] = ()) -> None:
        """Take the option at `index`, pausing if the power asks something.

        `whom` is the player's own pick, for a power on "up to N creatures"."""
        actor = self.current
        if actor is None or self.gate.busy:
            return
        options = self.options()
        if not 0 <= index < len(options):
            raise IndexError(f"no option {index}")
        self._take(actor, picking.aimed(self.world, actor, options[index], whom)
                   if whom else options[index])

    def _take(self, actor: int, choice: Action) -> None:
        def body() -> None:
            perform(self.world, self.encounter, actor, choice)

        self.gate.run(body)
        if not self.gate.busy:
            self._after_action(choice)

    def answer(self, index: int) -> None:
        self.gate.answer(index)
        if not self.gate.busy:
            self._after_action(None)

    # -- playing by pointing at squares --------------------------------------

    def walk_to(self, square: tuple[int, int], *, mode: str = "move") -> None:
        """Move to a square the player clicked.

        Resolved to one of the same options `legal` produced, so clicking the
        board and picking from the list are the same act and cannot disagree
        about what is allowed.
        """
        wanted = MODES.get(mode)
        if wanted is None:
            raise LookupError(f"no way of moving called {mode!r}")
        for i, option in enumerate(self.options()):
            if option.kind == wanted and option.dest == square:
                self.act(i)
                return
        raise LookupError(
            f"cannot {wanted} to {square}"
            + (" -- a shift is one square" if wanted == "shift" else " -- out of reach")
        )

    def aim(self, power_index: int, square: tuple[int, int]) -> None:
        """Use the `power_index`th entry of the roster, aimed at a square.

        The square means whichever of two things the power needs: the origin
        of a burst or a blast, or whoever is standing there.
        """
        from combat_engine.engine.query import squares as occupies

        actor = self.current
        refs = self.roster_refs()
        if actor is None or not 0 <= power_index < len(refs):
            raise LookupError(f"no power {power_index}")
        ref = refs[power_index]

        standing = [
            c
            for c in self.world.entities
            if self.world.has(c, Ident) and square in occupies(self.world, c)
        ]
        mine = [
            (i, o)
            for i, o in enumerate(self.options())
            if o.kind == "power" and o.ref == ref
        ]
        # **An aimed power is aimed at the square, and only at the square.**
        # The two tests used to be an `or`, so a click anywhere on a large
        # creature also matched the first option that merely *caught* it --
        # and the option list is in origin order, so a zone dropped on the
        # creature's anchor square instead of where the player clicked. The
        # bigger the creature, the further the spell landed from the point
        # of it. The target test is for a power with no origin at all,
        # where clicking a creature is how you name it.
        aimed = [(i, o) for i, o in mine if o.origin is not None]
        if aimed:
            for i, option in aimed:
                if option.origin == square:
                    self.act(i)
                    return
            # The list leaves most empty squares out. The rules don't. #2315.
            laid = picking.laid(self.world, actor, [o for _, o in aimed], square)
            if laid is not None:
                self._take(actor, laid)
                return
        else:
            for i, option in mine:
                if any(t in standing for t in option.targets):
                    self.act(i)
                    return
        if not standing:
            raise LookupError("There is nobody there to aim at.")
        raise LookupError("That power cannot be aimed there.")

    def roster_refs(self) -> list[str]:
        """The refs behind the roster, in the order the page is shown them.

        The page sends back a position in that list, so both ends have to
        derive it the same way -- hence one function, called by both.
        """
        from combat_engine.engine import Powers, get

        actor = self.current
        if actor is None:
            return []
        known = self.world.get(actor, Powers)
        if known is None:
            return []
        # Traits are left out. A trait is not something a player picks --
        # it is armed when the fight starts and is simply true -- so putting
        # it in the list of things you can use offered five rogue class
        # features as choices, each showing a raw ref because a feature has
        # no printed name to look up. They belong in `ActorDTO.traits`.
        from combat_engine.engine.types import ActionType

        return [
            ref
            for ref in known.all
            if (p := get(ref)) is not None and p.action is not ActionType.NONE
        ]

    def _after_action(self, choice: Action | None) -> None:
        """Advance past anything the player does not control."""
        try:
            if choice is not None and choice.kind == "end":
                self._advance()
            self._run_monsters()
        finally:
            self._write_log()

    def _advance(self) -> None:
        """Step the turn with the same guard `_run_monsters` uses.

        **The advance is not the player's move either.** Ending a turn
        emits `TurnEnd` and then `TurnStart`, and a character's triggered
        row offered from there reaches `gate.decide` on *this* thread --
        which blocks on an answer that can only arrive on a request this
        one is holding open. `_run_monsters` states that rule and wraps
        its loop; these two call sites ran the advance just outside it.

        Nothing offered it until races were dealt, because no raceless
        character in the fixtures carried a row that answers a turn
        boundary. The hole was there the whole time.
        """
        self._theirs = True
        try:
            self.encounter.advance()
        finally:
            self._theirs = False

    #: The board as the fight began, before anybody's turn, for the page to play from. Only
    #: until the player has moved or a page has had it: a reload goes to where it stands. #2384.
    opening: Any = None

    def look(self) -> None:
        """Keep the board as it stands now, unless the player has the first turn."""
        from .render import state

        self.opening = None if self.awaiting else state(self)

    def _run_monsters(self) -> None:
        """Play every turn that is not the player's until one is."""
        # The flag covers the whole loop, not just `take_turn`. Advancing
        # the turn emits `TurnEnd`, a character's watch answers it, and the
        # first row in the tree to ask a question from there deadlocked the
        # session exactly as a mid-turn interrupt did -- the guard had to
        # be around everything that runs while it is not the player's move,
        # which is the entire body of this method.
        self._theirs = True
        try:
            for _ in range(200):
                if self.encounter.finished:
                    return
                actor = self.current
                if actor is None:
                    self.encounter.advance()
                    continue
                if self.plays(actor) and alive(self.world, actor):
                    return
                take_turn(self.world, self.encounter, actor, self.policy)
                self.encounter.advance()
        finally:
            self._theirs = False

    #: What a story said during the fight: after how many events, and the words. A
    #: single fight has none.
    told: list[tuple[Any, ...]] = field(default_factory=list)
    #: What the heroes of a single fight have chosen, by hero. `asks.py`. #2447.
    _habits: dict[int, asks.Habits] = field(default_factory=dict)
    #: What has been said to stay quiet in this fight, by hero, power and line.
    hushed: set[tuple[int, str, str]] = field(default_factory=set)

    def habits(self, actor: int) -> asks.Habits:
        """When this hero's powers ask first. It is theirs to change."""
        return self._habits.setdefault(actor, {})

    def keep_habits(self, actor: int) -> None:
        """A single fight has nowhere to keep them longer than it lasts."""

    def settled(self) -> None:
        """A single fight only moves inside a request. A story's does not. #2161."""

    def end_turn(self) -> None:
        try:
            self._advance()
            self._run_monsters()
        finally:
            self._write_log()

    def _write_log(self) -> None:
        """Put the transcript on disk, whatever just happened.

        Flushed when the board comes back to the player, which is the moment
        it is worth having: whatever looked wrong is in the file before they
        can ask about it.

        In a `finally`, and on this path too. `end_turn` did not flush at
        all, so a monster turn that raised left every event of that turn --
        the ones that would say what went wrong -- unwritten in memory. A
        fight wedged mid-monster-turn and the log stopped at the player's
        last action, which is exactly the shape that is hardest to diagnose.
        """
        if self.transcript is not None:
            self.transcript.flush()

    # -- reading ------------------------------------------------------------

    @property
    def status(self) -> str:
        if self.encounter.finished:
            return "finished"
        return "active" if self.encounter.started else "setup"

    def since(self, cursor: int) -> list:
        return self.world.bus.log[cursor:]






SESSIONS: dict[str, Session] = {}
