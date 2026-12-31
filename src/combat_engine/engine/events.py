"""Events, and the bus that runs them.

Everything the engine does is an event, because 4e triggers off everything.
An event passes through three beats:

1. the **interrupt window** -- listeners run before it happens, against a
   mutable event they may change or cancel;
2. **resolution** -- it happens;
3. the **reaction window** -- listeners run after, responding to what did.

That ordering is the whole reason immediate interrupts and immediate
reactions are different things, so it lives in the bus rather than in each
caller.

The log is the save format. Events are appended when they are *emitted*, not
when they finish, so a trigger that fires mid-event reads in causal order.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import MISSING, asdict, dataclass, field, fields
from typing import Any

from .grid import Square
from .made import Share
from .types import (
    ActionType,
    Condition,
    DamageType,
    Defense,
    Forced,
    Keyword,
    Relation,
    Window,
)


@dataclass
class Swung:
    """Everything `resolve.attack` stamps onto an attack event.

    **These were set with `setattr` and declared nowhere**, which cost
    two things. A reader of `Hit` could not see that `ev.result` or
    `ev.ctx` exist at all -- the contract lived only in `resolve`'s
    comments, which say these ride *"in the attack context and on all
    four attack events"* -- and `ty` reported 25 unresolved attributes
    across `resolve.py`, `cast.py`, `audit.py` and `drivers.py`, every
    one of them a real attribute it could not know about.

    **Every field is `repr=False`, and that is the whole reason this is
    safe rather than a schema change.** The flag governs two exits at
    once, which `#1103` paid for: `replay`'s fixtures record `str(event)`
    and `Event.wire` ends with `if not f.repr: out.pop(f.name)`. So a
    declared-but-unrepr'd field stays out of the regression net AND out
    of the page and the save format -- which is exactly where these
    belong. `AttackResult.vs`'s own note says so: *"it stays off the wire
    and out of a replay fixture."*

    Proven rather than assumed: the fixtures verify 8 of 8 byte-identical
    and `api`/`browser` are unchanged.

    **Eight more were declared later and the gap was the same gap.**
    `origin`, `vs`, `hand`, `provoked_by`, `provoked_weapon`, `roll` and
    `reprice` were still `setattr`-only, so `ty` carried six of the
    sixteen diagnostics `src/` had above its baseline -- and five of those
    sites already wore a `# ty: ignore`, which is the shape this class
    exists to remove rather than annotate. Same flags, same proof: 8 of 8
    byte-identical. `#1398`.

    `result` is `Any` deliberately -- it holds an `AttackResult`, which
    lives in `resolve` and importing it here would be a cycle. The
    honest alternatives were a `TYPE_CHECKING` import or this; `Any` is
    what the other carried-object fields in this file use.
    """

    #: The whole `AttackResult`, so a rider paying out inside the attack
    #: reads the same answer the roll settled on.
    result: Any = field(default=None, repr=False, kw_only=True)
    #: Everybody this one attack is aimed at, for a burst or a blast.
    among: tuple[int, ...] = field(default=(), repr=False, kw_only=True)
    #: **Which ATTACK this is**, where `among` is who it reached and
    #: `branch` is which line of the row. One number per use of a power,
    #: shared by every target's event.
    #:
    #: `among` is not a substitute and nor is anything else here: a body
    #: runs once per target, so one burst is several `resolve.attack`
    #: calls and several `AttackResult`s -- measured, four hits from one
    #: burst carry four distinct `result` objects. Two attacks on the
    #: same two creatures would also share an `among`. So "two different
    #: attacks" was unaskable, which is what `i724x1` prints and what
    #: `c.struck_with(distinct=)` was named for.
    #:
    #: Taken from a counter on the `World` rather than `id(cast)`, for
    #: the reason `c.once_per_board` exists: CPython hands a collected
    #: object's address to the next allocation.
    #:
    #: `repr=False` like every field here, which is what keeps this off
    #: `Event.wire` and out of the `replay` fixtures -- `#1103`'s flag
    #: doing the job it was added for.
    use: int = field(default=0, repr=False, kw_only=True)
    #: Which attack line of the row this is.
    branch: int = field(default=0, repr=False, kw_only=True)
    #: The named manoeuvre, `""` for an ordinary attack.
    as_: str = field(default="", repr=False, kw_only=True)
    #: Was this an opportunity attack.
    opportunity: bool = field(default=False, repr=False, kw_only=True)
    #: Was this a charge.
    charge: bool = field(default=False, repr=False, kw_only=True)
    #: Who granted the swing, `-1` for nobody.
    granted_by: int = field(default=-1, repr=False, kw_only=True)
    #: Which row granted it.
    granted_via: str = field(default="", repr=False, kw_only=True)
    #: Was an action point spent on it.
    action_point: bool = field(default=False, repr=False, kw_only=True)
    #: Which magic ammunition the shot came from.
    ammo: str = field(default="", repr=False, kw_only=True)
    #: The attack context the roll was settled against.
    ctx: dict[str, Any] = field(default_factory=dict, repr=False,
                                kw_only=True)
    #: **The squares the attack was measured from**, for a burst or a
    #: blast. Stamped by `resolve.attack` on the landing event and by
    #: `dsl.use` on `PowerResolved`.
    origin: tuple[tuple[int, int], ...] = field(default=(), repr=False,
                                                kw_only=True)
    #: Which hand swung, empty for a blow that came from no swing -- the
    #: same field the damage context carries since `#501`.
    hand: str = field(default="", repr=False, kw_only=True)
    #: The provocation window this swing was taken in, and what was in
    #: hand when it opened. `provoked_weapon` is a set, because a
    #: provoking creature may have been holding more than one thing.
    provoked_by: Any = field(default=None, repr=False, kw_only=True)
    provoked_weapon: frozenset[str] = field(default=frozenset(), repr=False,
                                            kw_only=True)
    #: The `Roll` behind the attack, so an interrupt can reach the faces,
    #: and the repricing closure a reroll has to re-run.
    roll: Any = field(default=None, repr=False, kw_only=True)
    reprice: Any = field(default=None, repr=False, kw_only=True)


@dataclass
class Event:
    seq: int = field(default=-1, init=False, kw_only=True)
    depth: int = field(default=0, init=False, kw_only=True)
    cancelled: bool = field(default=False, init=False, kw_only=True)
    reason: str = field(default="", init=False, kw_only=True)

    def __init_subclass__(cls, **kw: Any) -> None:
        """Refuse a field that would shadow one of `Event`'s own properties.

        **`Boosted` declared `kind: str` and nothing noticed for the life of
        the event.** `kind` is the property below -- the class name, which is
        how the bus, the save format and every "did this row do it" test
        name an event -- and a dataclass field of the same name silently
        wins. So `Boosted(...).kind` answered `"check"`, `"attack"` or
        `"save"`, `audit.DID_SOMETHING` could never match it, and 20 of the
        38 rows whose only output is a boost reported SILENT while working
        perfectly. `Event.wire()` shipped the wrong `kind` to the page too.

        A rename fixes that one event; this stops the next one. Checked at
        class creation, so it fires at import rather than in a verdict
        nobody reads.
        """
        super().__init_subclass__(**kw)
        taken = {
            name
            for name, value in vars(Event).items()
            if isinstance(value, property)
        }
        clash = taken.intersection(cls.__annotations__)
        if clash:
            raise TypeError(
                f"{cls.__name__} declares {sorted(clash)}, which would shadow "
                f"Event's own property of that name. `kind` in particular is "
                f"how the bus and the save format identify an event -- pick "
                f"another name (`Boosted.roll_kind` is the worked example)."
            )

    @property
    def kind(self) -> str:
        return type(self).__name__

    def wire(self) -> dict[str, Any]:
        out = {"seq": self.seq, "kind": self.kind, "depth": self.depth}
        out.update(asdict(self))
        for f in fields(self):
            # `asdict` recurses, so a carried event -- `PowerUsed.trigger`
            # -- would inline a whole second event into the save format.
            # It is already in the log at its own seq; the pointer is the
            # useful half and it keeps the schema flat.
            value = getattr(self, f.name)
            if isinstance(value, Event):
                out[f.name] = f"{value.kind}#{value.seq}"
        if not self.cancelled:
            out.pop("cancelled", None)
            out.pop("reason", None)
        # **A field marked `repr=False` is not wire data either**, and the
        # alternative is a broken page rather than a verbose one. `#1103`
        # added `PowerUsed.area` as a frozenset for rows to read; `asdict`
        # put it straight into this payload, and `json.dumps` raises
        # `Object of type frozenset is not JSON serializable` -- which
        # killed the SSE stream mid-fight. The symptom was an **empty log
        # panel**: 9 events arrived and then nothing, with `api` reporting
        # *"raw events came but no narration frames"* and `browser` three
        # failures about the log, while `audit` and `replay` were green.
        #
        # So the same flag governs both exits. It is the right one for the
        # same reason in each: `repr` is the transcript's business, `wire`
        # is the page's and the save format's, and a derived field for rows
        # is neither. 49 squares an event would also be real bloat in a
        # save.
        #
        # **This is not a general guard against an unserialisable field** --
        # a future `set`, `Path` or `datetime` would do it again, and
        # nothing here would say so until a page went blank. Filed.
        for f in fields(self):
            if not f.repr:
                out.pop(f.name, None)
        return out

    def __str__(self) -> str:
        # Fields sitting at their default are noise. `ghost=False` on every
        # turn boundary in a fight is a lot of nothing to read past.
        skip = {"seq", "depth", "cancelled", "reason"}
        bits = []
        for f in fields(self):
            if f.name in skip:
                continue
            # **`repr=False` is honoured**, which this emulation of a
            # dataclass repr did not do. `#1103` added `PowerUsed.area` as
            # a field for rows to read and not for the transcript -- a
            # burst 3 is 49 squares -- and marking it `repr=False` had no
            # effect here, so all 8 `replay` fixtures diverged on lines
            # whose actor, power and targets were identical.
            #
            # The "at its default" skip below could not cover it either: it
            # tests `f.default`, and a field with a `default_factory` has
            # `default is MISSING`, so an empty frozenset printed too.
            #
            # Honouring the flag rather than special-casing the field,
            # because this function is pretending to be a repr and that is
            # the flag a repr takes.
            if not f.repr:
                continue
            value = getattr(self, f.name)
            if f.default is not MISSING and value == f.default:
                continue
            if isinstance(value, Event):
                # An event carried by another event -- `PowerUsed.trigger`
                # -- is already in the log in full at its own seq, and
                # spelling it out again nests a whole repr inside a line.
                value = f"{value.kind}#{value.seq}"
                bits.append(f"{f.name}={value}")
                continue
            bits.append(f"{f.name}={value!r}")
        tail = f"  CANCELLED({self.reason})" if self.cancelled else ""
        return f"{self.kind}({', '.join(bits)}){tail}"


# -- the clock --------------------------------------------------------------


@dataclass
class RoundStart(Event):
    round: int


@dataclass
class RoundEnd(Event):
    round: int


@dataclass
class TurnStart(Event):
    actor: int
    round: int
    #: The creature is dead and takes no actions. The turn is ticked anyway
    #: so that durations measured against it can reach their end.
    ghost: bool = False


@dataclass
class TurnEnd(Event):
    actor: int
    round: int
    ghost: bool = False


# -- movement ---------------------------------------------------------------


@dataclass
class Decision(Event):
    """An event somebody may refuse. Most events are not one.

    Thirty-odd of the classes below are notifications: they say a thing
    happened and there is nothing to argue about. Five are proposals, and
    only those carry `cancel`.

    The distinction used to live on the base class, so every event
    advertised that it could be refused and a `cancel()` on any of the other
    thirty-three compiled, ran, logged nothing and did nothing. Putting the
    method here makes that an AttributeError where it is written instead of
    silence where it is read.

    **Refusing is only half of it.** A proposal is refused by a listener and
    honoured by the *emitter*, and four separate bugs came from an emitter
    that announced something and then went ahead from its own local
    variables. If you emit one of these and then do the work yourself, pass
    the work as `emit`'s second argument: the callback is handed the event,
    so reading the agreed answer is the natural thing to write and the stale
    local is not in scope.
    """

    def cancel(self, reason: str = "") -> None:
        self.cancelled = True
        self.reason = reason


@dataclass
class Refused(Event):
    """A row stopped the thing that triggered it. `#1338`.

    `Decision.cancel` sets a flag and announces nothing, so a row whose
    whole printed Effect is a refusal was **silent by construction** --
    seven rows in the tree call `c.cancel` and nothing else, and six of
    them were silent at the last full sweep for that reason alone.

    An event rather than teaching the harness to diff a flag, which is
    this project's standing answer: an unobservable effect gets an event
    and the verdict reads the bus like everything else.

    `what` is the refused event's class name -- *"you ignore the
    triggering forced movement"* and *"the triggering attack misses"* are
    different sentences and a row answering one should be able to tell.

    Emitted from `Cast.cancel` and **not** from `Decision.cancel`, which
    is the engine's own primitive: `audit.py` cancels `MoveStart`,
    `ForcedMove`, `DamageRolled` and `AttackDeclared` to probe a board,
    and announcing those would credit a row for the harness's doing.
    """

    #: **All four carry defaults**, which is not a style choice: `Event`
    #: declares defaulted fields of its own, and a dataclass cannot put a
    #: required field after a defaulted one. `SkillCheck.purpose` records
    #: the same constraint one class over.
    actor: int = -1
    what: str = ""
    power: str = ""
    reason: str = ""


@dataclass
class SwingOffered(Decision):
    """A creature is about to be handed somebody else's attack.

    *"Use this power when you grant an ally a basic attack. That ally can
    take a standard action instead"* -- `i1541p1`. The grant has to be
    **withdrawable**, and nothing could withdraw one: `c.grant_attack`
    resolves the swing in the same call, and `PowerUsed` is a plain
    notification -- `feats/battlemind_b.py` records that limitation and
    three rows carry markers naming it.

    So this is the narrow door rather than making every power use
    refusable. A listener that wants the swing not to happen calls
    `cancel`, and `c.grant_attack` returns False without resolving --
    whoever cancelled is then responsible for whatever happens instead.

    Announced only by `c.grant_attack`, and only where there is a swing
    to offer: a grant refused for an unknown ref or a dead recipient
    never gets this far, so a listener cannot claim a swing that was
    never going to be made.
    """

    #: Who would swing.
    actor: int
    #: What they would swing -- a basic attack unless the granting row
    #: named a row of its own.
    power: str
    #: Who the swing is aimed at.
    at: int
    #: The row doing the granting, so a listener can tell *"when you
    #: grant an ally a basic attack"* from any other offer.
    by: str = ""
    #: **Who is doing the granting**, which `by` cannot say: the ref names
    #: the card and a board can have two creatures holding it. *"When YOU
    #: grant an ally a basic attack"* is about the granter, so the
    #: predicate needs the creature and not only the row.
    granter: int = -1


@dataclass
class MoveStart(Decision):
    actor: int
    kind_: str  # "walk", "shift", "teleport", "push", "pull", "slide"
    #: **Where the move ends**, known when it is announced rather than after
    #: it. *"An enemy flanked by you moves out of the flanked position"* is
    #: not "moves": a flanked enemy shuffling one square while still flanked
    #: must not fire it, and the destination is the whole trigger.
    #:
    #: **The end of the move, not the next square**, which is the one design
    #: question `#1323` left open and the emit sites settle. This is emitted
    #: **once per move action** -- at the top of `walk`, `shift`, `teleport`
    #: and the landing in `settle` -- and not by `step`, which runs per
    #: square. So every site already knows its whole path and there is no
    #: per-step reading to be ambiguous with. Had it been emitted per square,
    #: an enemy walking *around* a flanker would fire a
    #: "leaves the flank" trigger mid-path.
    #:
    #: **`None` means the destination is not knowable**, not "it did not
    #: move". Forced movement goes through `ForcedMove` rather than these
    #: four sites, so a row reading this must treat `None` as "do not fire"
    #: rather than as a square.
    #:
    #: A field rather than an attribute, unlike `Moved.kind_` and
    #: `Effect.by` -- both of those are bookkeeping about a thing that
    #: already happened, where this is *read by a trigger to decide whether
    #: to interrupt*, which is a change in how a fight resolves. The cost is
    #: that it reaches the wire and the replay fixtures; measured with
    #: `replay.py verify` rather than assumed.
    to: Square | None = None


@dataclass
class LeaveSquare(Event):
    actor: int
    square: Square
    #: How it goes, as on `Moved`, and the squares it will be in: a big creature is still
    #: in some of those it "leaves".
    kind_: str = field(default="", repr=False, kw_only=True)
    into_: frozenset[Square] = field(default=frozenset(), repr=False, kw_only=True)


@dataclass
class EnterSquare(Event):
    actor: int
    square: Square


@dataclass
class Trampled(Event):
    """A charge went straight through somebody. #1057.

    **An event because the effect is otherwise unobservable.** The three
    printed cards say *"the creature can move through one Medium or smaller
    creature's space and make a stamp attack against that creature"*, and
    the stamp is a **separate printed row** on the same stat block. So the
    trait permitting the trample and the attack paying it out are two
    different cards, and the trait has to hear that the move happened in
    order to swing. Nothing else in the move chain says it: `EnterSquare`
    fires per square of a footprint and names the **mover**, so a row
    watching it cannot tell being walked over from somebody walking past.

    `by` is the ref of the trait that allowed it, off `Movement.tramples`,
    so a row can match its own permission rather than reacting to anybody's
    trample.

    Emitted by `actions.execute`'s charge branch and **not** by
    `movement.overrun`, deliberately: ten content rows already call
    `c.overrun()` and handle the returned list themselves, so emitting
    there would add an event to ten working paths and move every fixture
    that reaches one, for no reader. The new path is where the new event
    belongs.
    """

    actor: int
    victim: int
    by: str


@dataclass
class Moved(Event):
    """One step, with both ends of it.

    `EnterSquare` and `LeaveSquare` are per square of a *footprint* -- a Large
    creature emits four of each for one step -- so neither answers "what did
    this creature just do". This does, and it is what an animation plays.

    **`stretched_` rides the same way**, and is how many squares beyond the
    printed distance were actually *spent*. `c.extend_every("shift", 1)` adds
    to a move's **budget** and `World.decide` need not spend it, so "did the
    creature take the extra square" was not observable -- and `f2459` prints
    "you can shift 1 additional square. **If you do so**, you grant combat
    advantage", where the cost falls due only if the square was taken. Laying
    the benefit without the cost would have made that feat strictly better
    than the one on the page, which is why it stayed refused rather than
    taking `dropped=`. #572.

    Spent, not granted: the difference between the square the creature ended
    on and the distance its card printed. `0` on every ordinary move, which
    is every move nothing has lengthened.

    **`kind_` rides as a plain attribute**, set on every emission: walk,
    shift, teleport, push, pull, slide. `MoveEnd` carries the word and no
    squares, `Moved` carried the squares and no word, so "one ally adjacent
    to you *before the teleport*" could be asked of neither -- the only
    event that knew where the creature came from did not know how it got
    there.

    **Both are declared fields now, and the note that said they could not
    be was superseded rather than wrong.** It read: *"a plain annotation
    in a dataclass IS a field, which is the one thing the docstring rules
    out -- `Event.wire` is `asdict`, so it would reach the page and all
    seven replay fixtures"*, and listed `TYPE_CHECKING` and `ClassVar` as
    tried and failing.

    That was true when written. `#1103` changed it: `Event.wire` now ends
    `for f in fields(self): if not f.repr: out.pop(f.name)`, so **the
    `repr=False` flag governs both exits at once** -- `replay`'s fixtures
    record `str(event)` and the wire drops what the repr does not carry.
    A `field(default=..., repr=False)` is therefore a declared, typed
    attribute that reaches neither. The second objection goes with it:
    `ty` demanded both as constructor arguments because they had no
    defaults, and a `field(default=...)` has one.

    Verified rather than argued: `fields(Moved)` carries both,
    `str(Moved(...))` and `Moved(...).wire()` are byte-identical to
    before, and all eight fixtures verify.
    """

    actor: int
    from_: Square
    to: Square
    #: How the creature got here: walk, shift, teleport, push, pull,
    #: slide. `MoveEnd` carries the word and no squares and `Moved`
    #: carried the squares and no word, so *"one ally adjacent to you
    #: before the teleport"* could be asked of neither.
    kind_: str = field(default="", repr=False)
    #: How many squares beyond the printed distance were actually spent.
    #: `0` on every ordinary move. See the docstring for `f2459`, which
    #: is the row that needs it.
    stretched_: int = field(default=0, repr=False)
    #: Whether this step was part of a jump, so the page can draw one leap. #2555.
    leapt_: bool = field(default=False, repr=False)


@dataclass
class MoveEnd(Event):
    actor: int
    at: Square
    #: walk, shift, teleport, forced. A row answering "an adjacent enemy
    #: shifts" has to wait for the move to finish -- `MoveStart` fires
    #: before the first step, so reacting to it puts the responder where
    #: nothing has moved yet -- and this said nothing about what kind of
    #: move had just happened.
    kind_: str = ""
    #: Which row a `c.credit` block says this move is for, or `""`. See
    #: `ForcedMove.credit` -- `c.shift` is the fourth of the four verbs
    #: `#1178` found carrying no attribution, and it ends here.
    credit: str = field(default="", repr=False, kw_only=True)


@dataclass
class AdjacencyGained(Event):
    """`actor` became adjacent to `other`. Aura entry hangs off this.

    Emitted twice, mirrored, so either creature can answer it. `mover` is
    the one that actually moved -- without it, "when an enemy moves adjacent
    to it" also fired when the creature closed the gap itself, which is not
    the printed sentence and is true half the time.
    """

    actor: int
    other: int
    mover: int = 0
    #: How the mover got here, as `Moved.kind_`.
    kind_: str = field(default="", repr=False)


@dataclass
class AdjacencyLost(Event):
    """`actor` stopped being adjacent to `other`. So do opportunity attacks.

    **Emitted twice, mirrored, so either creature can answer it** --
    `movement.py:209-210`, exactly as `AdjacencyGained` above. Said here because
    it was not: a reader who took this docstring at its word and `AdjacencyGained`'s
    at its word would conclude the two differ, and filter one of them wrong.

    `mover` is the one that actually moved, the same field and the same
    reason as `AdjacencyGained`: without it "when an enemy moves away from
    it" also fires when the creature itself walks off, which is not the
    printed sentence and is true about half the time.

    **It arrived late, and the asymmetry was the point of #368.** For as long
    as one of the pair carried `mover` and the other did not, "enters or
    leaves my reach" could not be written once -- a row had to watch two
    events and filter only one of them, and `closed_on_me` had no partner to
    pair with. Defaulting to `0` keeps every existing watcher reading the
    same, since `0` is no creature.
    """

    actor: int
    other: int
    mover: int = 0


@dataclass
class ForcedMove(Decision):
    """Somebody is being pushed, pulled or slid.

    Cancellable: a creature that cannot be moved refuses it here. `power` is
    the row doing the shoving, so "cannot be pushed by a melee or ranged
    attack" can tell one from a burst.
    """

    source: int
    target: int
    how: Forced
    squares: int
    power: str = ""
    #: **Which row a `c.credit` block says this shove is for**, or `""`.
    #:
    #: `#550`'s convention is that a feat clause written into the power it
    #: names wraps what it lays in `c.credit`, so the attribution is the
    #: feat's. That reached two channels -- `Effects.apply` stamping an
    #: effect, and the damage announce -- and the four movement verbs go
    #: through neither: they lay no `Effect` and announce no damage. So
    #: `#1178` measured **26 of 114** credit blocks in `content/` whose
    #: output carried no attribution at all, and 19 of them lay nothing
    #: but a shove or a shift.
    #:
    #: `repr=False`, which is the `Swung` mixin's argument one event over:
    #: the flag keeps a declared field out of `replay`'s `str(event)` and
    #: out of `Event.wire`, so a channel that is empty on every ordinary
    #: shove costs no fixture line. Proven: 8 of 8 byte-identical.
    #:
    #: Read by `audit._claimed`, which already asks every event for a
    #: `credit` attribute -- so this needed no change there.
    credit: str = field(default="", repr=False, kw_only=True)


@dataclass
class Fell(Decision):
    """A creature is falling, announced **before** it lands.

    Cancellable, because "you can attempt a saving throw to avoid falling
    farther" is a printed row and catching yourself has to be able to stop
    the drop. The two fields below are read back after the window closes,
    the way `Bus` insists: an interrupt that softens a fall does not stop
    it, it changes what landing costs.

    `squares` is how far, which is what the damage is worked out from.
    `soften` is how much of that damage a listener has taken off, and
    `prone` is whether the landing still knocks the creature down -- "takes
    no damage from the fall, and consequently does not fall prone" is one
    printed sentence and both halves live here.
    """

    actor: int
    squares: int
    from_: int = 0
    soften: int = 0
    prone: bool = True


@dataclass
class Cushioned(Event):
    """A fall was softened, and by which row.

    `Cast.cushion` writes `Fell.soften` on the event it is answering and
    said nothing, so **four rows whose whole content is that write looked
    inert**: `f1979`, `i840p1`, `p1213` and `p13143` each call it and
    nothing else, and all four reported silent the moment #755 taught the
    harness to make a creature fall. The same shape `WeaponChanged` and
    `WeaponHeld` were added for, and `audit.py` states the rule in its own
    words -- *"the real fix is an event, not an excuse"*.

    `amount` is what came off and `all_of_it` is the printed "takes no
    damage from the fall, and consequently does not fall prone" -- one
    sentence whose two halves are `soften` and `prone`, so a listener can
    tell a partial reduction from a negated fall without re-reading the
    `Fell` it answered. #756.
    """

    actor: int
    by: str
    amount: int
    all_of_it: bool = False


@dataclass
class DamageSpared(Event):
    """Damage in flight was reduced, and by which row.

    `Cushioned` one event over, and for the identical reason. A row whose
    whole printed Effect is *"reduce the damage by N"* writes `amount` on
    the `DamageRolled` it is interrupting; the engine then applies the
    smaller number, so the row is working, and nothing recorded that it
    did. **Seven rows were silent on exactly that**: `p1328`, `p1441`,
    `p7469`, `p11121`, `p12619`, `p12680` and `p9987`. 80 rows mutate a
    pending damage amount and these seven are the ones that do nothing
    else, which is the `Cushioned` population precisely. #1281.

    `amount` is what came off; `left` is what is still coming, so a
    listener can tell "softened" from "stopped" without re-reading the
    event it answered. `all_of_it` is the same flag `Cushioned` carries and
    is **not** `left == 0`: `p12619` zeroes the damage *and* cancels the
    attack, where `p1328` zeroes only the number.

    `by` is the reducing ref, which is what makes the kind admissible to
    `audit.DID_SOMETHING` -- attributable is the only test that set
    applies.
    """

    actor: int
    by: str
    target: int
    amount: int
    left: int
    all_of_it: bool = False


@dataclass
class OpportunityWindow(Decision):
    """`actor` may take an opportunity action against `provoker`.

    The engine opens the window and never decides what goes in it -- a
    controller (a player, or whatever plays the monsters) subscribes and
    answers. Opened while the provoker is still in the square it is leaving,
    because an opportunity attack interrupts the move.

    **`by` is attached, not declared**, and that is deliberate. A row that
    narrows on *what* provoked the opening needs the ref, and the two
    non-movement emitters have it -- `c.provoke` from its caller,
    `_survive_provoking` as the ranged power being used. But this class
    appears **31 times in the committed fixtures** and `Event.wire()` ships
    declared fields, so a real field moves every one of them for a value
    five rows read. `Effect.by` and `Bloodied.weapon` are the precedent:
    `setattr` it, read it with `getattr(ev, "by", "")`, and `replay` never
    sees it.

    Movement leaves it empty, because a move is not a row. **The absence is
    the signal**, which is what lets `f1302` ask "provoked by *this
    movement*" and `f2565` ask "provoked by using a ranged or area power" --
    the two narrowings that `opportunity` alone cannot tell apart, and that
    both of those rows' docstrings named as the reason their clause was
    dropped. #880.
    """

    actor: int
    provoker: int
    why: str
    #: How the provoker moved, when movement is what opened this. `walk`,
    #: `shift`, `charge` -- `movement.step`'s own `kind`. Empty when the window
    #: was opened by something that is not a move.
    #:
    #: **`why` could not answer it.** It reads `"moved away"` for a walk, a charge
    #: and a flight alike, so "your movement **during the charge** does not
    #: provoke" had nothing to test -- while `step` had both facts in scope on the
    #: line that emits this. Four rows wanted them. #301.
    #:
    #: **Named `kind_` because a field called `kind` shadows `Event.kind`**, the
    #: property that returns the class name -- and this event was the only one in the
    #: file that got it wrong. `MoveStart`, `MoveEnd`, `RelationSet` and
    #: `RelationCleared` all carry `kind_` for exactly this reason.
    #:
    #: What the shadowing did, all of it silent: `str()` rendered the event as
    #: `run(actor=1, ...)` and `wire()["kind"]` returned `"run"`, so the class name was
    #: gone from every serialised form. The committed fixtures held 31 of these under
    #: the names `walk`, `""`, `charge` and `run` and **none** under
    #: `OpportunityWindow`; `replay.py coverage` reported the class as never exercised
    #: while it fired 31 times; `render.event_dto` shipped `kind: ""` where the page
    #: expects `"opportunity"`; and `narrate` branches on the class name, so the
    #: opportunity-attack sentence was never once emitted.
    #:
    #: The **ctx key stays `"kind"`** -- see `Cast.does_not_provoke`. That dict is a
    #: separate contract and content rows read `ctx.get("move_kind")`.
    kind_: str = ""
    #: And how it travelled: `walk`, `fly`, `swim`, `burrow`, resolved by
    #: `movement.mode_of`. "Your **flying** does not provoke" is one row.
    mode: str = ""


# -- using a power ----------------------------------------------------------


@dataclass
class PowerUsed(Event):
    """A power has started. `trigger` is what it was used *in answer to*.

    `dsl.use` has always been handed the event a reaction is answering --
    the body reads it as `c.trigger` -- and threw it away on the emit, so
    "when an ally's feature fires, do X to the thing that set it off" had
    nothing to read. `targets` is not that thing and is not a stand-in
    for it: an immediate action is routinely `NO_TARGET`, or aims itself
    at a creature off its own trigger, so the two name different
    creatures exactly when the distinction matters.

    None for an ordinary use -- a power nobody provoked.

    `granted_by` and `granted_via` are the other half of the same
    omission, and the bigger one. A great many cards let one creature
    hand another a swing -- a warlord's command, a defender's
    punishment, a charge somebody else is sent on -- and the swing was
    announced as `mba` like any other use, with nothing saying whose
    doing it was. So "when an ally makes a basic attack you granted" and
    "an attack granted by your Combat Challenge" both had nothing to
    read, and twenty-seven rows were waiting on it.

    `granted_by` is the creature that handed it over and `granted_via`
    the ref of the row that did. **Both are needed and neither implies
    the other**: a defender's punishment is a self-grant, so the granter
    alone cannot tell it from an ordinary swing, and a warlord grants
    through a dozen different rows, so the ref alone cannot say whose.
    -1 and "" mean nobody granted this -- an ordinary use.
    """

    actor: int
    power: str
    targets: list[int]
    trigger: Any = None
    granted_by: int = -1
    granted_via: str = ""
    #: **The squares this use covered**, for an area or close power. `#1103`.
    #:
    #: `dsl.aim_points` enumerates exactly which squares an area covers, at
    #: targeting time, and nothing carried them past that call -- so the
    #: area was computed and thrown away on every use. `targets` is **not**
    #: it: a burst that caught two creatures covered its whole radius, and
    #: most of those squares held nobody.
    #:
    #: Two rows want the same datum from opposite sides -- one writing a
    #: lasting hazard over the area it just attacked, one asking whether a
    #: square is still inside it -- and neither could be written.
    #:
    #: **Empty for the shapes that have no area**, which is most of the
    #: corpus: melee 6,939, personal 10,361 and ranged 2,808 against
    #: close_burst 1,761, close_blast 618, area_burst 575 and wall 9. So
    #: this is populated for about 13% of rows and costs the rest nothing
    #: -- an empty frozenset rather than `None`, so a reader never has to
    #: ask which kind of nothing it got.
    #: **`repr=False`, and that is what keeps the regression net still.**
    #: `replay.py` records `str(event)`, so a field appearing in the repr
    #: diverges every fixture that carries the event -- measured, **8 of 8**
    #: before this, on lines whose actor, power and targets were identical.
    #: That is a re-record for a field no fixture is about.
    #:
    #: It would also be unreadable: a burst 3 is 49 squares, and
    #: `replay._settled` canonicalises a frozenset by splitting its members
    #: on commas and sorting them -- which is stable but scrambles tuples,
    #: so the recorded line reads `{(10, (10, ... 10), 10)}`.
    #:
    #: A row reading `ev.area` is unaffected: `repr` is the transcript's
    #: business and the field is the rows'.
    area: frozenset[tuple[int, int]] = field(
        default_factory=frozenset, repr=False)


@dataclass
class ItemPowerUsed(Event):
    """A magic item's own power fired, and which item it belongs to.

    Its own class rather than a field on `PowerUsed`, which would have
    been free to add -- `Event.wire()` is `asdict`. But `triggers.arm`
    subscribes per event class, so a field would wake every listener of
    every power use to ask a question that is almost always no. Three of
    the artificer's four class-page features hang on this, and they are
    the only readers there will ever be many of.
    """

    actor: int
    power: str
    item: str


@dataclass
class PowerResolved(Event):
    """A power has **finished**. `PowerUsed` says one has started.

    `dsl.use` announces the start before running the body, which is the
    right moment for "when you use a power" and the wrong one for
    everything that reads a consequence. Nothing said a use was over, so
    a row repeating another resolved its repeat *before* the first one's
    effects, and a row wanting the whole set of attack rolls a use made
    had only the last.

    `rolls` is every `AttackResult` the use produced, in order -- which
    is the thing "reroll every attack roll you made with this power" has
    to be given.

    `trigger` is the same field `PowerUsed` carries and for the same
    reason; a row that has to see the consequence *and* name what
    provoked it would otherwise have to watch both events and pair them.
    `granted_by`/`granted_via` are carried here for the same reason
    again -- "if your ally hits with the attack this exploit provides"
    reads the outcome, not the declaration.

    **`origin` is declared and was `setattr`-only**, stamped at two
    `dsl.use` sites. `repr=False`, for the reason the `Swung` mixin at the
    top of this file gives at length: the flag keeps it out of the replay
    net *and* off the wire, which is where plumbing belongs.
    """

    #: The squares the use was measured from. See `Swung.origin`.
    origin: tuple[tuple[int, int], ...] = field(default=(), repr=False,
                                                kw_only=True)

    actor: int
    power: str
    targets: list[int]
    rolls: list[Any] = field(default_factory=list)
    trigger: Any = None
    granted_by: int = -1
    granted_via: str = ""


@dataclass
class AttackDeclared(Swung, Decision):
    attacker: int
    target: int
    power: str
    vs: Defense


@dataclass
class Targeting(Decision):
    """A blast or a burst is about to be aimed. Nothing is settled yet.

    **The one window in `use` that opens before the squares exist.**
    Everything else a reaction can answer about an area attack is
    announced too late to change its shape: `PowerUsed` carries the
    squares precisely because `_auto_targets` has already run, and
    `AttackDeclared` is later still and is per target. A card reading
    *"when you make an area or a close attack ... you can exclude a
    number of squares from the attack's blast or burst"* therefore had
    nothing to fire on that could affect **that** attack, and landed on
    the next one instead. `#1601`.

    Emitted only when the reach really is an area or a close one --
    `dsl.AREA_OR_CLOSE` -- rather than on every use. That is not a
    performance hedge dressed as a rule: a window named for targeting a
    blast has no meaning on a melee swing, and a reaction offered there
    would be answering a question the card does not ask. `use` is the
    hot path and this keeps the emit off the overwhelming majority of
    it.

    `branch` and `augment` are carried because the reach is read through
    `Power.reach_of(branch, augment)` -- an augment can buy a different
    area, so a predicate asking "is this an area attack of mine" has to
    ask about the reach this use will actually have.
    """

    actor: int
    power: str
    branch: int = 0
    augment: int = 0


@dataclass
class AttackRolled(Swung, Event):
    attacker: int
    target: int
    power: str
    vs: Defense
    natural: int
    bonus: int
    total: int
    defence: int
    advantage: bool
    #: What `total` is made of. See `made.py`.
    made: tuple[Share, ...] = field(default=(), repr=False, kw_only=True)


@dataclass
class Hit(Swung, Decision):
    attacker: int
    target: int
    power: str
    critical: bool


@dataclass
class Miss(Swung, Decision):
    attacker: int
    target: int
    power: str


# -- what happens to a creature ---------------------------------------------


@dataclass
class DamageRolled(Decision):
    source: int
    target: int
    amount: int
    dtype: DamageType
    detail: str
    #: What `amount` is made of. See `made.py`.
    made: tuple[Share, ...] = field(default=(), repr=False, kw_only=True)
    #: The **whole** type of the blow, for a blow that is more than one --
    #: "1d8 lightning and thunder damage" is one roll of two types, which
    #: resistance reads as a unit. Empty is the ordinary case and means
    #: "just `dtype`", so every reader that asks `ev.dtype is
    #: DamageType.FIRE` goes on answering for the blows it always did.
    #:
    #: **Writable, and the way a listener retypes a blow to a pair.** A
    #: listener setting `dtype` alone still *overrides* the whole type,
    #: which is what "this weapon deals fire instead" means; set this to
    #: say "and", not "instead".
    dtypes: tuple[DamageType, ...] = ()
    #: The damage context this blow was settled against, so a listener
    #: can read back the keys the modifiers were gated on.
    #: `resolve.deal_damage` stamps it and declared it nowhere;
    #: `repr=False` for the reason the `Swung` mixin above gives --
    #: `replay`'s fixtures record `str(event)` and `Event.wire` drops a
    #: field the repr does not carry. `#1278`.
    ctx: dict[str, Any] = field(default_factory=dict, repr=False,
                                kw_only=True)

    #: The attack this belongs to, `None` for a burn or a fall. Extra damage set off by the
    #: damage is part of the same hit: `c.damage(..., hit=ev)`. #2714.
    result: Any = field(default=None, repr=False, kw_only=True)

    def types(self) -> tuple[DamageType, ...]:
        """Every type this blow is, whether it is one or several."""
        return tuple(self.dtypes) if self.dtypes else (self.dtype,)


@dataclass
class DamageApplied(Event):
    """Damage that actually came off hit points.

    `detail` is what dealt it -- a power ref where one did, or a short note
    like "coup de grace". A trigger reading "when an enemy damages you with
    a melee attack" needs it to find the reach, and had nothing to read.
    """

    source: int
    target: int
    amount: int
    dtype: DamageType
    #: **Temporary hit points spent on this blow, and nothing else.** Not
    #: resistance, which comes off further up and is `resisted` below. A
    #: row asking "did my resistance eat some of this" off `absorbed` is
    #: false in every fight that has no temporary hit points in it, which
    #: is nearly all of them, and true for the wrong reason in the rest.
    absorbed: int
    hp: int
    #: The docstring above has promised this since the class was written and
    #: the field was never there. `triggers._power_of` reads it, so
    #: `by_melee`, `by_ranged` and `by_keyword` were all silently false on
    #: this event -- and one content row had already been routed off `Hit`
    #: to work around it without anyone noticing why.
    detail: str = ""
    #: What `amount` and `absorbed` together are made of. See `made.py`.
    made: tuple[Share, ...] = field(default=(), repr=False, kw_only=True)
    #: The weapon the blow came through, by ref -- an attribute, not a
    #: field. See `Bloodied.weapon`.
    #: The whole type of the blow, as on `DamageRolled`. Empty means "just
    #: `dtype`", which is every blow that is of one type.
    dtypes: tuple[DamageType, ...] = ()
    #: **Points the target's resistance and immunity took off**, before
    #: any of it reached hit points. The gap between the blow that was
    #: rolled and the blow that landed, which is what "if your resistance
    #: reduces the damage" reads and what `absorbed` was being misread
    #: for. Zero is the ordinary blow, so it stays out of the log line.
    resisted: int = 0
    #: What the blow was before an insubstantial target took half of it. Zero when it
    #: was not halved. Resistance comes off afterwards, so `amount` may be less. #2210.
    halved: int = 0

    #: The attack this belongs to, `None` for a burn or a fall. Extra damage set off by the
    #: damage is part of the same hit: `c.damage(..., hit=ev)`. #2714.
    result: Any = field(default=None, repr=False, kw_only=True)

    def types(self) -> tuple[DamageType, ...]:
        """Every type this blow was, whether it was one or several."""
        return tuple(self.dtypes) if self.dtypes else (self.dtype,)


@dataclass
class Healed(Decision):
    source: int
    target: int
    amount: int
    hp: int
    #: The row that did the healing, as a ref. Ten rows wanted it and none
    #: could ask: a rider on "the hit points regained by your cleric
    #: healing powers", "each character healed by one of your encounter or
    #: daily powers", or one named row, has to tell *which* heal it is
    #: looking at, and this event said only who healed whom.
    #:
    #: `""` when nothing named it -- a surge spent on its own, a rest. A
    #: gate on this must therefore test the ref it wants rather than
    #: treating empty as a wildcard, or a short rest reads as every power
    #: at once.
    power: str = ""
    #: **The largest this heal could have paid out, where the amount was
    #: rolled.** `0` means it was not rolled, so `amount` already *is* the
    #: maximum -- true of 474 of the 501 `c.heal` sites in `content/`
    #: (surges, flat numbers, `surge_value`), so the default is the common
    #: case rather than a missing value.
    #:
    #: A number, not the dice expression `i1525p1`'s marker asked for. An
    #: expression would make every reader parse it and has no honest value
    #: for a flat heal; a maximum has one, so `max(amount, most)` is
    #: correct for both kinds without the reader knowing which it got.
    #:
    #: *"Regains hit points equal to the maximum possible result of the
    #: healing effect"* -- `i1525p1`, the one card that reads it. #1487.
    most: int = 0
    #: What was lost for being at full already. Known once the hit points are on.
    over: int = 0


@dataclass
class SustainDue(Event):
    """A sustainable hold is about to lapse for want of being sustained.

    Announced by `Effects._on_turn_end` immediately **before**
    `end(eff, "not sustained")`, which is the only moment a card reading
    *"when a power you could sustain would end"* can act in. Nothing
    announced it, so `i2740p1` -- a free action that sustains without
    paying the cost -- was offered as a standing free action instead of
    being declared against the moment it prints.

    **Not a `Decision`.** Cancelling would leave the hold standing
    unsustained, which is a different thing from sustaining it: the
    sustain bookkeeping (`sustained`, `on_sustain`) would never run. A
    row answering this calls `Effects.sustain` instead, and the emitter
    reads `eff.sustained` back afterwards -- the same
    read-it-back-off-the-event discipline `Bus` insists on, reached
    without making the event refusable.

    `who` is the hold's **source**, which is who may sustain it;
    `effect` is its label and `by` the ref that laid it, so a gate can
    narrow to its own power without the live object.

    The `Effect` itself rides as a plain attribute `hold`, never a field,
    for `#703`'s reason: `Event.wire()` ships every declared field, so a
    component here would reach the page and every replay fixture. A row
    that wants to sustain *this* hold reads it; a row that only wants to
    know it happened does not have to.
    """

    who: int
    effect: str = ""
    by: str = ""


@dataclass
class SurgeSpent(Decision):
    """A healing surge leaving somebody's pool, and refusable.

    Emitted from every place that decrements one, which is the only way a
    row reading "when a creature spends a healing surge in this aura" can
    ever see it happen -- three separate sites were decrementing silently.

    **A `Decision`, so "the target cannot spend healing surges" is
    writable.** `c.no_surges` is the verb and 14 rows waited on it.
    `c.no_healing` was the wrong tool for every one of them: it cancels
    *all* healing, which is a strictly stronger line than any of these
    cards print -- a creature that cannot surge can still be healed by a
    cleric.

    `resolve.spend_surge` is the **only** place `Health.surges` is
    decremented, confirmed by walking the tree, so one refusal reaches all
    three routes a surge is spent by: the second wind, a leader's power
    granting one, and a monster paying its own.

    ## The four extra fields, and why they land together

    Promoting this for `cancel` alone would have left five marker groups
    naming fields it still did not carry:

        SurgeSpent.source       i1807x1, p16053
        SurgeSpent.granted_by   m3764a2
        SurgeSpent.power        f3770
        SurgeSpent.healed       f3688

    So the event is done once rather than widened four more times. Each is
    `0`/`""` when nothing supplied it, which is the honest answer for a
    surge nobody granted and no row caused -- `spend_surge` is reachable
    from a bare `c.spend_surge()` with no context to pass.

    `healed` is what the surge paid out, which is **not** always a quarter
    of maximum: `c.spend_surge` is "spend one and gain nothing", and 80-odd
    rows use it that way. Zero there is the printed answer, not a missing
    one. #386.
    """

    actor: int
    left: int
    #: Who caused the spend, when a row did. The creature itself for a
    #: second wind; the row's caster for "the target loses a healing surge".
    source: int = 0
    #: Who *gave* the surge, for "when an ally grants you a healing surge".
    #: Different from `source`: a leader grants, the spender spends.
    granted_by: int = 0
    #: The row that caused it, for a rider narrowing by power.
    power: str = ""
    #: Hit points the surge actually restored. 0 for a surge spent for
    #: nothing, which is most of them.
    healed: int = 0
    #: **Whose pool actually paid**, when it was not the spender's own. 0 is
    #: the ordinary case and means `actor` paid from his own surges.
    #:
    #: One card lets a creature spend an ally's surges as if they were its
    #: own (`Health.surges_from`, `p15888`). Without this field the spend is
    #: unobservable from the lender's side: `actor` is the borrower and
    #: `left` is the pool that moved, so a row counting *the ally's* surges
    #: would see a number fall with nothing to attribute it to, and "when an
    #: ally spends a healing surge" would answer about the wrong creature.
    #:
    #: Named rather than derived, because a listener cannot work it out:
    #: `left` alone does not say which `Health` it came off.
    pool: int = 0


@dataclass
class SecondWind(Event):
    """A creature took its second wind.

    `Cast.second_wind` is the one implementation and it announced nothing,
    so "when you use your second wind" and "when an ally within 5 squares
    uses his or her second wind" had no moment to hang from at all. Fifty-
    nine rows were waiting on it. `SurgeSpent` is not a substitute: a surge
    is spent by a dozen leader rows that are not a second wind, and the
    healing one is not the whole of what a second wind is.

    `healed` is the hit points it is about to restore -- the surge value,
    clamped by what is actually missing, because a creature two hit points
    off full regains two. "That ally regains the hit points instead of
    you" is the sentence that has to be handed the number.

    `cost` is the action it was taken as. Normally a standard; a printed
    feat turns on its being a **minor**, which is why this is a field and
    not an assumption.

    **Announced before the surge is spent**, not after the healing, and
    that is deliberate: three printed rows read "when you use your second
    wind *while you are bloodied*", and by the time the hit points are
    back that is no longer true. It also puts the log in causal order --
    SecondWind, SurgeSpent, Healed, EffectApplied.
    """

    actor: int
    healed: int
    cost: ActionType = ActionType.STANDARD


@dataclass
class TotalDefence(Event):
    """A creature took the total defence action.

    The sibling of `SecondWind` above and filed for the same reason: eight
    rows print "when you take the total defense action" and `Cast
    .total_defence` announced nothing, so the sentence had no moment to hang
    from. Four of the eight name **both** actions in one line -- "when you
    take the total defense or second wind action" -- which is what makes the
    pair worth keeping symmetrical.

    `amount` is the bonus actually laid, because the verb takes an
    `amount=` and a row reading "you add the enhancement bonus of this
    weapon *instead*" needs to know what it is replacing.
    """

    actor: int
    amount: int


@dataclass
class TempHP(Event):
    source: int
    target: int
    amount: int
    #: The row that granted them, as a ref. Seven rows narrow on it --
    #: "the temporary hit points you gained from your rt:r36-t1 racial
    #: trait" -- and this event said only who gave how many to whom.
    #: `""` when nothing named it. Same contract as `Healed.power`.
    power: str = ""
    #: **The grant happened and the pool did not move**, because a
    #: standing pool was as big or bigger -- temporary hit points do not
    #: stack and the larger wins.
    #:
    #: `resolve.temp_hp` used to return at that test *without emitting*,
    #: so a use whose whole observable act is the pool spent its round
    #: and announced nothing. `f3781` is the card: *"when you use your
    #: bard virtue, you and each ally adjacent to you can shift 1
    #: square"* -- the virtue's only act is the pool, so a virtue
    #: swallowed by a standing one granted no shift either.
    #:
    #: So the emit is unconditional and this flag is what tells the two
    #: apart. A row that pays for *using* the feature reads the event; a
    #: row that pays for the points themselves checks this first.
    #:
    #: `amount` is what the grant was worth either way, which is the
    #: number the card names.
    swallowed: bool = False


@dataclass
class Bloodied(Event):
    """Crossed the half-hit-point line this blow.

    `source` is whoever struck it, and may be None when nothing did --
    ongoing damage that ticks a creature past the line. Same shape and
    same reason as `Dropped.source`: "whenever you bloody an enemy" is a
    common printed trigger and, without it, `by_me` was false on this
    event and nineteen rows had nowhere to ask.

    **`power` is the ref of the row that struck**, and it is the second half
    of the same argument. Five rows print the *shape* of the blow -- "you
    become bloodied from a **melee** attack", "an enemy adjacent to you
    bloodies you with a melee attack" -- or the weapon it came through, and
    `source` alone cannot say either. With the ref, `dsl.reach_of` answers
    the kind and `Cast.weapon_of` the weapon, which are the two questions
    the cards actually ask.
    #
    Empty for ongoing damage and for anything that crosses the line without
    a row behind it, which is the same case `source=None` covers. A reader
    must treat `""` as "nothing to ask about" rather than as a miss --
    `DamageApplied.detail` has carried it this way all along and is where
    this value comes from.
    """

    actor: int
    source: int | None = None
    power: str = ""
    #: The weapon the blow came through, by ref, or "" when it came through
    #: none -- an implement power, ongoing damage, a monster's claws.
    #:
    #: `power` answers the clause's keyword and the attack's shape and says
    #: nothing about *which* weapon swung it, because a weapon power and a
    #: basic attack can both be made with either hand. `i1688p1` prints "you
    #: bloody an enemy with an attack **that uses the augmented weapon**",
    #: and nothing between `Cast.w()` picking a weapon and this event
    #: carried it forward. Stamped by the `Cast` that struck, which is the
    #: only thing that knows.
    #:
    #: **An attribute, not a field**, for the reason `Moved.kind_` and
    #: `Effect.by` are: a field reaches the wire and every replay fixture,
    #: and which arm swung is not a change in how a fight resolves. Declared
    #: as a field first and **all 7 fixtures diverged**, which is the cost
    #: that comment was written about. Read it with
    #: `getattr(ev, "weapon", "")`. #653.


@dataclass
class PowerRecharged(Decision):
    """A spent row came back, on its die or on its printed condition.

    **Nothing announced it, and `triggers.py` said so in its own comment**:
    "there is no `PowerRecharged` event yet -- `m6180a3` wants one and
    carries the marker for it -- and minting one here would put a new event
    in every fixture's stream for a reason unrelated to this change. It
    wants adding on both paths at once, which is its own commit." This is
    that commit. #605.

    **Both paths, and they had to move together.** A recharge happens two
    ways -- `actions.recharge` rolls the printed die at the start of a turn,
    and `triggers.Triggers` restores a row whose printed condition is an
    event rather than a die. Minting this on one and not the other is how a
    row written against it would be right in one half of the game and
    silently wrong in the other.

    `rolled` is the die that brought it back, or 0 when the printed
    condition did -- which is also how a reader tells the two apart without
    a second field for it.

    **A proposal rather than a notification, which it was not and had to
    become.** `p2975` prints *"the next time the target would recharge a
    power, the power instead does not recharge"*, and this was announced
    **after** `known.restore(ref)` on both paths -- so a listener could
    read it and could not stop it: cancelling would have left the power
    back anyway.

    Both emitters now announce before restoring and honour the answer,
    which is `Decision`'s own rule: *"a proposal is refused by a listener
    and honoured by the emitter"*. Moving the announcement earlier costs
    nothing to the readers it already had -- the restore is the next
    statement, and nothing between them reads `Powers`.
    """

    actor: int
    ref: str
    rolled: int = 0


@dataclass
class FamiliarMode(Event):
    """A familiar went into passive mode, or came back out of it.

    `c.familiar_mode` does the work and announced nothing, so *"when you
    switch your familiar into active mode"* had no moment to ride --
    `f2256` carried the marker for it. The state was never missing:
    `Companion.passive` holds it and `feats/general_c._familiar_in` already
    reads it back. Only the announcement was. #620.

    **`mode` rather than a boolean**, because the card names both
    directions and a row reading `passive=False` has to know which of
    "active" and "no familiar at all" it is looking at -- the distinction
    `f2257` turns on.

    Emitted only when the mode actually **changes**: `c.familiar_mode`
    already returns False for a switch into the mode it is in, and an event
    on a no-op would make "when you switch it" fire on a row that switched
    nothing.
    """

    actor: int
    familiar: int
    mode: str


@dataclass
class Aimed(Event):
    """A row was aimed at a **square**, and says which.

    `f3292` pays *"when you use your p1217, ... against one enemy
    adjacent to the target object or square"*, and nothing could answer
    which square that was. The chain had exactly one link missing:
    `Cast.choose` routes through `World.decide` and **emits nothing**, so
    a square picked inside a body is unobservable.

    **Not a `Target` side, which is what the marker asked for.** `Target`
    already has a non-creature kind -- `f3015b` declares
    `Target("object", 1)` -- but that works because an object is an entity
    with a `Position`, and there is nothing to be the entity for a bare
    square. Every area-placing row already picks squares inside its body
    with `target=NO_TARGET`, which is what `p1217` declares. So the gap
    was the announcement, not the header.

    `square` is where it was aimed; `ref` is the row, so *"when you use
    <that row>"* is a predicate rather than a guess.
    """

    actor: int
    ref: str = ""
    square: Square | None = None


@dataclass
class Touched(Event):
    """A creature reached out and handled something on the board.

    *"The illusion lasts ... until a creature touches it or enters its
    space"* -- `i2208p2`. The "enters its space" half was writable from
    `EnterSquare`; touching had no moment at all, and the row dropped it
    for that reason.

    **The printed action behind it is manipulating an object**, which is a
    minor, and `actions._touching` is the offer. Distinct from an attack
    on purpose: a creature may handle a thing it has no intention of
    breaking, and three of this card's four printed ends are already
    `attack hits it`, `end of turn` and `enters its space` -- so folding
    touching into any of those would have made one of them mean two
    things.

    `thing` is what was handled. It carries no result, because handling
    something is not a check: what happens is the thing's own business,
    which is where `i2208p2` keeps its clause.
    """

    actor: int
    thing: int


@dataclass
class ObjectSent(Event):
    """A thing that is not a creature was moved by whoever commands it.

    **Not `MoveStart`/`MoveEnd`, and not `ObjectPlaced`.** The movement
    events are about a creature spending its own movement, and every
    listener for "when a creature moves" -- an opportunity attack, a
    mark, a zone's on-enter -- would start answering a crate being
    pushed about. `ObjectPlaced` says *a thing arrived*, which this is
    not: the thing was already there.

    `actor` is the commander, because the commander is who spent the
    action; the thing has no turn. `frm` and `to` are both carried so a
    row asking "did it leave my square" does not have to have been
    watching beforehand.
    """

    actor: int
    thing: int
    frm: Square
    to: Square


@dataclass
@dataclass
class ObjectPlaced(Event):
    """A thing that is not a creature arrived on the board.

    `Summoned` beside this says why one is needed at all: `World.spawn`
    emits nothing, so a row whose whole printed Effect is "you put a thing
    down" left no trace in the log and `audit.py` reported it SILENT.
    `content.terrain.put` was the writer and announced nothing, which was
    invisible while its only callers dressed a room **before** the fight.

    **Not `Summoned`, deliberately.** That one says *a creature arrived*,
    and every listener for "when a creature is summoned" would start
    answering a crate. The two differ in what they put on the board, which
    is the one thing a listener needs to tell apart.

    `by` is the entity that placed it -- `0` for room dressing nobody cast
    -- and `ref` is the row's, so "when you place one of these" is askable.

    **`thing_kind`, not `kind`.** `Event` owns `kind` as the name the bus
    and the save format identify an event by, and declaring a field of
    that name raises at import -- which is how this was caught, rather
    than by anything subtler. `Boosted.roll_kind` is the same dodge.
    """

    actor: int
    thing: int
    square: Square | None = None
    thing_kind: str = ""
    by: int = 0
    ref: str = ""


@dataclass
class ObjectTaken(Event):
    """A creature picked an object up off the map, and it is gone from it.

    `ObjectPlaced`'s mirror, and declared for one printed sentence that
    nothing else can answer: *"m4620 can recharge this power by picking
    them up"*. A recharge condition is a `Trigger`, a trigger needs an
    event, and taking an object announced nothing because nothing could
    take one.

    `from_power` is the row that **placed** the object, carried through
    from `Scenery.from_power` -- not the row being recharged, though for
    every printed case so far they are the same. That is the field a
    recharge predicate reads, because `actor` says only who picked
    something up and a monster with two object-dropping rows would
    recharge the wrong one.

    `thing` is the entity, which is despawned by the time listeners run
    -- the emit is after the removal, deliberately, so nothing can read
    a half-removed object off the grid. `square` is where it was.

    **`thing_kind`, not `kind`**, for `ObjectPlaced`'s reason: `Event`
    owns `kind` and declaring a field of that name raises at import.
    """

    actor: int
    thing: int
    square: Square | None = None
    thing_kind: str = ""
    ref: str = ""
    from_power: str = ""


@dataclass
class Summoned(Event):
    """A creature arrived on the board because a power put it there.

    `World.spawn` emits nothing, so a row whose whole printed Effect is
    "you summon X" left no trace in the log at all -- `audit.py` could not
    see it and reported four correct rows SILENT. It also makes "when a
    creature is summoned" writable, which nothing could say before.
    """

    actor: int
    summon: int
    ref: str = ""


@dataclass
class Dropped(Event):
    """Went to 0 hit points or below -- dying, or dead outright.

    **Said once each time somebody goes down.** A blow on a creature already
    at 0 or fewer is not a drop, so it says nothing here; if it kills, `Died`
    says so. #2414.

    **`silent` is a death nothing may answer**, which one printed card
    needs: `i3142x1` destroys an undead minion and says *"if the minion
    has powers or traits triggered by its destruction, they are not
    triggered"*.

    **Read centrally, in `triggers._offer`, and that is the whole design
    decision.** The tree's usual way of saying "this happened but pays
    out nothing" is a flag each listener checks -- `TurnStart.ghost` and
    `TurnEnd.ghost`, with five content rows reading `ev.ghost` by hand.
    Copied here that would fail in the dangerous direction: every row
    already listening for a death would go on firing until it was taught
    the field, and one never taught is silently wrong rather than
    visibly unfinished. One guard where the offers are made means no row
    needs to know.

    **It suppresses declared triggers and not `c.watch`.** `_offer` is
    the single door for a header's `on=Trigger(...)`, which is what a
    monster's death throe is; a `c.watch` subscriber goes through the bus
    and still hears this. Said rather than hidden: the printed sentence
    is about *powers and traits*, which are declared rows, and widening
    it to the bus would mean suppressing a listener that may be
    bookkeeping rather than a payout.

    Default `False`, so `Event.__str__` skips it on every ordinary death
    -- no `replay` fixture moves. #1567.

    `dead` says which. Emitted for both because every printed row that
    reads it says "drops to 0 hit points or fewer", and a minion is always
    the second kind.

    `source` is who struck the killing blow, and may be None when nothing
    did -- ongoing damage, a failed death save. Without it "whenever you
    reduce an enemy to 0 hit points" could not be declared at all: two
    waves in a row routed that line off `DamageApplied` instead, which
    carries a source but announces before the creature is down, and a third
    left its row out. `by_me` works on this now.

    **`weapon`** is the weapon the killing blow came through, attached
    rather than declared -- the `Bloodied.weapon` pattern one event over,
    which keeps it off `Event.wire()` and so out of the fixtures. `power`
    says which row swung and not which weapon it swung, and three rows
    carried `dropped=("Dropped.weapon",)` for want of that difference.
    Read it with `getattr(ev, "weapon", "")`. #698.

    `power` is the row that did it, and seven rows need it: the printed
    line is almost never bare -- "with a melee basic attack", "with a
    ranged attack", "with a melee attack". `""` when nothing named the
    blow, which is ongoing damage and a failed death save, so a gate on a
    particular power must test for it rather than treat empty as any.

    `critical` is whether the blow that did it was a critical hit, for the
    two rows printing "reduced to 0 hit points, **but not by a critical
    hit**" -- a clause that could not be asked at all. #428.

    Smaller than it looked: `crit` is already in scope at the one site that
    emits this, so it is a parameter rather than a new fact to thread.
    Defaults to `False`, which is also the honest answer for the deaths that
    no blow caused -- ongoing damage, a failed death save -- where there is
    no attack to have been critical.

    ## This is not a `Decision`, and a card that wants one declares elsewhere

    **"When you are reduced to 0 hit points (immediate interrupt): the
    triggering attack misses" names this event and must not be declared on
    it.** `Dropped` is an announcement of something already true: hit points
    are at zero by the time it is emitted and the resolve path has moved on,
    so `c.cancel()` answers False and the row does nothing -- quietly, because
    `cancel` deliberately does not raise for an event that cannot be refused.

    Making it refusable is not a widening like `source` and `critical` were.
    It would have to mean one of two things and both are worse than the gap:

    * **move the announcement earlier**, which reorders every death throe and
      every "when an enemy drops" rider in the tree, for one sentence; or
    * **let cancel mean "restore it"**, which is not what cancel means
      anywhere else in this engine -- everywhere else it prevents a thing that
      has not happened yet.

    **Declare on `DamageRolled` instead.** It is a `Decision`, it carries the
    amount, and it fires while the hit points are still there -- so "would be
    reduced to 0" is a predicate on the number rather than a fact about the
    creature. The worked example is `i652p1` in `content/items/waist.py`:
    `on=Trigger(DamageRolled, _would_drop_me, "an attack would drop you")`,
    whose docstring states the reasoning. #445.
    """

    actor: int
    dead: bool = False
    source: int | None = None
    critical: bool = False
    #: The row that struck the killing blow. See the note above.
    power: str = ""
    silent: bool = False


@dataclass
class Died(Event):
    """Dead, whether outright or after a while dying.

    **The one to ask for "when it kills".** A hero is knocked down first and
    `Dropped` says that, once; a later blow that finishes them says only this.
    The rest is who did it and how, as `Dropped` has it, and None or empty for
    a failed death save. Off the wire. #2414.
    """

    actor: int
    source: int | None = field(default=None, repr=False)
    power: str = field(default="", repr=False)
    weapon: str = field(default="", repr=False)
    critical: bool = field(default=False, repr=False)
    silent: bool = field(default=False, repr=False)


@dataclass
class ConditionApplied(Decision):
    """A condition went on. `source` is who imposed it.

    **A `Decision`, so an immediate interrupt can refuse it** -- *"instead
    of suffering the triggering effect"*, which `p16408` and `m1937a3`
    print and which had to be *undone* rather than prevented. It was an
    ordinary `Event`, so `c.cancel` -- which enforces the interrupt pairing
    -- had nothing to refuse.

    **The announce did NOT move, and that is the whole of why this is
    safe.** `Effects.apply` installs mods and relations *before* any
    announce, deliberately: announcing first let a listener end the effect
    while the mods list was still empty, leaving a modifier on a creature
    with no live effect to take it off. And the condition itself is
    installed before this event too, which `query.can_react`'s `ignoring=`
    parameter exists for -- a row answering "when you are dazed" is offered
    while already holding the daze.

    So a refusal is honoured by **backing the condition out** in
    `Effects._install_conditions` rather than by holding the install back:
    every listener sees exactly what it saw before, `ignoring=` keeps its
    meaning, and the only new behaviour is that a cancel removes what was
    laid. Nothing else about the ordering is touched.

    No new field, either: `cancelled` and `reason` are `Event`'s, so the
    wire format and every committed fixture are unchanged. #1384.

    **`power` is the row that laid it**, and four rows need it: "whenever
    you daze or stun an enemy with a **primal** power", "using a **psionic**
    power", "when you immobilize a target with a **melee attack**". The
    keyword and the shape both come off the ref, and `source` alone says
    neither -- same argument as `Bloodied.power` and `Dropped.power`, which
    is now three events making it.

    `Effect.by` is where it comes from at both `durations.py` sites: that
    field already holds "the ref of the row that laid this" and is
    defaulted from the label, so 333 call sites keep today's behaviour.

    **Empty when a *relation* imposed it** -- a grab, a domination. Those go
    through `relations.py`, which holds no effect and so knows no row, and
    the condition is a consequence of the hold rather than of a card's
    clause. A reader must treat `""` as "nothing to ask about": gating on a
    keyword would otherwise silently pay out on every grab.
    """

    source: int
    target: int
    condition: Condition
    duration: str
    power: str = ""
    #: The weapon the blow that laid this came through, by ref.
    #: `durations._with_weapon` stamps it at both emit sites.
    #:
    #: `repr=False`, which is what makes this declarable at all: that
    #: helper's note said *"declared as a field first and all seven
    #: fixtures diverged"*, and it was right about a plain field.
    #: `#1103` made the flag govern the wire too, so a `repr=False`
    #: field reaches neither the fixtures nor the page. `#1278`.
    weapon: str = field(default="", repr=False)
    #: The weapon the blow came through, by ref, or "" for none. `power`
    #: answers the keyword and the shape; three rows print *which weapon*
    #: -- "when you immobilize a target with a melee attack using this
    #: weapon" -- and nothing carried it. Hung on the effect by
    #: `Effects.apply` and read off it here, the way `power` reads `by`.
    #:
    #: **An attribute, not a field**, exactly as `Bloodied.weapon` is and
    #: for the same measured reason. #653.


@dataclass
class ConditionEnded(Event):
    target: int
    condition: Condition
    why: str


@dataclass
class RelationSet(Event):
    kind_: Relation
    source: int
    target: int


@dataclass
class RelationCleared(Event):
    kind_: Relation
    source: int
    target: int
    why: str


@dataclass
class Escaped(Event):
    """One attempt to get out of a grab, win or lose.

    Emitted for a failure as well, because "whenever a creature fails an
    escape attempt against you" is printed as often as the other half.
    `holder` is the grabber, so a row about *your* grabs gates on that and
    not on `actor` -- which is the creature struggling.
    """

    actor: int
    holder: int
    skill: str
    success: bool


@dataclass
class ShortRested(Event):
    """Five minutes passed, for this creature.

    **`turns.short_rest` existed and announced nothing**, so every card
    clocked on a rest -- "after a short rest you regain the use of this
    power", "at the end of a short rest choose a phase" -- had no moment to
    hang from. 17 rows named this; for 13 of them it was the only thing they
    were waiting for.

    **One per creature, not one for the party.** A rest is a party-wide
    thing, and every printed clause is about what *you* get back, so a row
    filtering on `actor` is the common case and a single party event would
    make every listener re-derive who it is about. `short_rest` already
    walks the creatures that have `Powers`.

    Emitted **after** the restore, so a row that asks what it has available
    sees the refreshed list rather than the spent one. #506-adjacent; the
    rest family is its own thing.
    """

    actor: int = 0


@dataclass
class ExtendedRested(Event):
    """A long rest ended, for this creature. The sibling of `ShortRested`.

    **"Per day" means this**, which is Camille's answer and the reason this
    exists: the engine has no calendar, so a daily allowance needs a moment
    to reset at, and `turns.extended_rest` is it. It matters for the
    "encounter day" -- four or five fights on one set of resources -- and for
    story mode, where a day is the unit the story engine deals in.
    `story/__init__.py` already reasons about `extended_rest` clearing
    `Powers.used`; this is the announcement it had no way to hear.

    One per creature and emitted after the restore, for the two reasons
    `ShortRested` records: every printed clause is about what *you* get back,
    and a row answering the rest asks what it has available.
    """

    actor: int = 0


@dataclass
class Boosted(Event):
    """A roll already made was added to, and by which row.

    The sibling of `Rerolled` below, filed for the same reason and found the
    same way: `c.boost_roll` mutates the result in place and said nothing, so
    the four feats printing a rider on **"an attack benefiting from"** a
    banked charge had no subject. `artificer_b._banked`'s own docstring
    records the pair of blockers -- the charge needing a rest to be laid at,
    and a landed roll needing something that can add to it -- and this is
    what was left once both of those landed.

    `by` is the ref of the row that paid for the boost, which is what lets a
    rider keyed to one feature ignore a boost somebody else's row bought.
    `amount` is what went on, after the row decided it.

    **`actor` is who *paid*; `rolled_by` is whose roll it was**, and they
    are different creatures whenever a row helps somebody else -- which is
    the common case for this event, since every row that emits it is a
    rider on an ally. The two were one field and `actor` carried the payer,
    so "the effect ends when the **ally** uses the bonus" could not be
    asked: `f3044` watched for the ally and saw the artificer. #679.

    `kind` is `attack`, `save` or `check`, and it says what was boosted
    rather than what the caller was willing to boost -- see
    `Cast.boost_roll`, where the same word is a filter on the way in.
    """

    actor: int = 0
    amount: int = 0
    by: str = ""
    #: Which kind of roll was added to -- "attack", "save" or "check".
    #:
    #: **Not `kind`, and the collision was silent and expensive.**
    #: `Event.kind` is a property returning the class name, and this was the
    #: one event class in the package declaring a *field* of that name --
    #: which shadowed the property, so `Boosted(...).kind` answered
    #: `"check"` and never `"Boosted"`. Two things read the class name off
    #: that property and both were wrong for the whole life of the event:
    #: `audit.DID_SOMETHING`, so every row whose only output is a boost
    #: reported SILENT while working (20 of 38 such rows), and
    #: `Event.wire()`, which ships `{"kind": self.kind}` to the page.
    #: `Event.__init_subclass__` now refuses the name outright.
    roll_kind: str = ""
    #: Whose roll was added to. Last because it has a default and because it
    #: arrived after the other four.
    rolled_by: int = -1


@dataclass
class Rerolled(Event):
    """A d20 was rolled again, and by which row.

    **Nothing announced this and 18 rows print a rider on it** -- "a damage
    bonus when the reroll lands", "combat advantage when the forced second
    roll misses", "a slide or a shift depending on the parity of the
    reroll". `c.reroll_attack` took the reroll and said neither that one
    happened nor what it came up, so every one of those riders had no moment
    to hang from. #496.

    `by` is the ref of the row that bought the reroll, which is what the
    riders actually narrow on: all of them say "the reroll *your racial
    power* grants", not "any reroll". Without it a feat keyed to one racial
    power would pay out on a magic weapon's reroll as well.

    `roll` is `attack`, `save`, `check` or `initiative`. A penalty on a
    rerolled attack must not land on a rerolled save, so the riders need to
    tell them apart.

    **Named `roll` and not `kind` because `Event.kind` is a property** that
    returns the class name and `wire()` puts it in the envelope every replay
    fixture reads. A field of that name shadows it, which breaks the wire
    format rather than only this event.

    `old`, `new` and `die` are the faces, not the totals -- the parity clauses read
    the die, and a total carries modifiers the card does not mention.

    **Damage rerolls are deliberately not this.** `c.reroll_damage` and
    `c.reroll_ones` are standing modifiers read inside `_roll_damage`, where
    there is no d20 and no single face; none of the 18 rows is about one.
    Announcing them is a separate event and a separate issue, and calling
    them `Rerolled` here would make a rider on an attack reroll fire on a
    damage die.
    """

    actor: int
    roll: str
    by: str
    old: int
    new: int
    #: What the second die showed. `new` is the one that counts, and where a
    #: card keeps the better of the two that may be the first again. #2451.
    die: int
    #: The `AttackResult` the reroll settled on, for a rider that pays on
    #: the outcome rather than on the face. `cast.py` stamps both of
    #: these with `setattr` and declared neither, so `ty` reported them
    #: unresolved and a reader of this event could not see they exist.
    #:
    #: `repr=False` for the reason the `Swung` mixin above gives: the
    #: flag keeps a field out of `replay`'s fixtures AND out of
    #: `Event.wire`, which is where a carried result belongs. `Any`
    #: because `AttackResult` lives in `resolve` and importing it here
    #: would be a cycle.
    result: Any = field(default=None, repr=False, kw_only=True)
    #: Did the reroll **replace** the first roll rather than stand beside
    #: it -- the difference between "roll again and use the new one" and
    #: "roll again and keep the better".
    replaced: bool = field(default=False, repr=False, kw_only=True)


@dataclass
class CritChanged(Event):
    """A blow stopped being a critical hit, or started being one.

    **Nineteen rows write this by hand and nothing announced it**, so the
    three whose whole printed effect is the demotion -- "the attack becomes a
    normal hit" -- fired, were correct, and reported SILENT for as long as
    they have existed. The other sixteen demote or promote as a *rider* on
    something else, so they look credited while this clause of them is
    equally unobservable: a regression in it alone would show up nowhere.

    The same shape as `Rerolled` one field over, and `audit.py` makes the
    argument against excusing it in its own words -- *"the real fix is an
    event, not an excuse"*. Admitting `Rerolled` moved 105 rows. #861.

    `by` is the ref of the row that changed it, which is what a rider would
    narrow on, for `Rerolled.by`'s reason: "when *your* feat downgrades a
    crit" must not pay out on somebody else's shield.

    `critical` is the value **after** the change, so a listener reads the
    new state rather than inferring it from a direction. Both writes happen
    in `Window.BEFORE` of the `Hit`, before any damage is rolled, which is
    why demotion changes the dice as well as the riders.
    """

    attacker: int
    target: int
    power: str
    critical: bool
    by: str


@dataclass
class BlowTurned(Event):
    """A blow that had landed was turned aside, or one that missed was made
    to land.

    `CritChanged` one field over, and the same measured shape: **five rows
    rewrite `AttackResult.hit` by hand and nothing announced it**, so the one
    whose whole printed effect is that -- the attack misses, through the
    illusion or turned by a stance -- fired, was correct, and reported SILENT
    for as long as it had existed. The other four do it as a clause of
    something else and look credited while this clause of them is equally
    invisible.

    `by` is the ref of the row that turned it, for `CritChanged.by`'s
    reason: a rider narrowing on "when your trait turns a blow aside" must
    not pay out on another creature's veil.

    `hit` is the value **after** the change, so a listener reads the new
    state rather than inferring a direction from the event's name.

    **There is no `kind` field and there cannot be**: `Event.__init_subclass__`
    refuses one. `Boosted` is why.
    """

    attacker: int
    target: int
    power: str
    hit: bool
    by: str


@dataclass
class BlowRedirected(Event):
    """A blow was pointed at somebody else, or made to come from somebody
    else.

    `BlowTurned`'s sibling and the same omission: **turning a blow aside got
    an event and moving one did not.** `c.redirect` rewrites the live
    event -- `ev.target`, and `result.target` so the damage follows -- and
    announced nothing, so a row whose whole printed effect is "the
    triggering attack targets a creature adjacent to you instead" had no
    observable of its own.

    **The 43 rows of the 69 that looked credited were credited for the
    redirected attack's own damage**, which is worse than the 26 that read
    SILENT. `m115864a5` is the worked example: it fires, chooses a captive,
    rolls, hits and moves the blow -- and what put it on the green side of
    the list was the `DamageApplied` belonging to the power it had just
    moved, landing inside its slice because the row put it there. An
    unrelated chargen change altered which power the board provokes with,
    the accident stopped, and the row went silent while firing *more* often
    than before. #900.

    `was_target` and `was_attacker` are the values **before** the move and
    `target`/`attacker` the values after, for `BlowTurned.hit`'s reason: a
    listener reads the new state rather than inferring a direction from the
    event's name, and here it needs both ends -- "if an attack is redirected
    away from you" and "if one is redirected onto you" are different
    riders.

    Only one end usually moves. `c.redirect(to=)` leaves `was_attacker ==
    attacker` and `c.redirect(by=)` leaves `was_target == target`, so a
    reader compares rather than assuming.

    `by` is the ref that moved it, for `BlowTurned.by`'s reason.

    **There is no `kind` field and there cannot be**: `Event.__init_subclass__`
    refuses one. `Boosted` is why.
    """

    attacker: int
    target: int
    power: str
    was_attacker: int
    was_target: int
    by: str


@dataclass
class DiceRewritten(Event):
    """Damage dice already rolled were rewritten, and by which row.

    `c.set_damage_faces` reads the live `Roll` off the event, assigns every
    face and adds the repriced difference to `ev.amount` **in place**. It
    announced nothing, so there was no moment in the bus log carrying a
    `by`, and `audit.DID_SOMETHING` had nothing to credit: `p10044`, whose
    entire Effect is that one call, fired 48 times out of 8 and reported
    **silent**. #1067.

    Exactly the shape `UseRestored` below was added for, and the third time
    this component has paid for it -- see `RelationCleared` beside
    `RelationSet` in that docstring. A mutation nobody announces is
    indistinguishable from a row that did nothing.

    **Not `Rerolled`, deliberately.** That event is about a **d20** and its
    `roll` field is one of `attack`, `save`, `check` or `initiative`; damage
    dice are none of those, so reusing it would file a damage rewrite as an
    attack reroll and let a rider keyed to one pay out on the other. The
    same reasoning that gave `Rerolled` its `roll` field in the first place.

    `who` is the creature whose blow was rewritten, `dice` how many faces
    were set, `face` what they were set to, and `delta` the change to the
    blow's amount after repricing -- which is **0** when the event carries
    no recipe, and that case is real rather than a bug: a row can legally
    rewrite dice on a blow nothing can reprice, and a reader must be able
    to tell "rewrote nothing" from "rewrote, worth nothing".

    `actor` is the creature whose row did it and `who` the creature whose
    blow was rewritten -- usually not the same one, since the printed
    clause is an interrupt on *taking* damage. `actor` is declared here
    rather than inherited: `Event` carries only `seq`, `depth`, `cancelled`
    and `reason`, so `Rerolled` declares its own too, and passing one to a
    class that has not is a `TypeError` at the emit.

    `by` is the ref that did it, which is the field the whole event exists
    for.
    """

    actor: int
    who: int
    dice: int
    face: int
    delta: int
    by: str


@dataclass
class PayoutReturned(Event):
    """A once-a-window payout was handed back, so it may be spent again.

    `c.unlatch` deletes the entry in `Powers.latched` and answered only a
    bool -- it is the override a feat buys for a limit the engine keeps,
    and there was nothing to see. `f807` is the row the gap was measured
    on: *"you can deal the quarry damage a second time this round"* is
    the whole card, and its body did the work and then said so with a
    `c.note`, which `audit.DID_SOMETHING` refuses because a `Note`
    carries no `by`.

    Same argument as `UseRestored` (`#899`) one layer down. That event is
    a *power* use coming back; this is a payout **inside** a round that a
    row has already used, named by a label rather than by a ref --
    `cf:ranger-f1` in `f807`'s case, which is a class feature's extra
    damage and not a power at all.

    `label` is the hold that was given back and `who` is whose it was,
    which need not be the caster: `c.unlatch(on=)` takes an argument. Only
    a real refund announces -- `unlatch` returns False when there was
    nothing latched, and a row paying an action point for the privilege
    has to be able to tell that apart from a no-op.
    """

    who: int
    label: str
    by: str


@dataclass
class UseRestored(Event):
    """A spent use of a power was handed back.

    `c.restore_use` did the work -- `Powers.restore` -- and announced it as
    a `Note`, which `audit.DID_SOMETHING` deliberately refuses because a
    `Note` carries no `by` and so cannot be attributed to the row that paid.
    So the half-dozen rows whose entire Effect is that one line were
    **silent by construction**, and `i3271p1` only showed it when an
    unrelated chargen change made the row posable at all: it had sat on
    `UNUSED` -- "could not be used on the test board at all" -- rather than
    on the silent list, for its whole life. #899.

    `UseSpent` is the mirror, and both exist for the reason
    `RelationCleared` had to be added beside `RelationSet`: admitting one
    direction and not the other leaves a row whose whole effect is the
    inverse invisible.

    `who` is the creature whose use came back, `power` the row restored, and
    `by` the ref that restored it -- which need not be either of them.
    """

    who: int
    power: str
    by: str


@dataclass
class PointsRegained(Event):
    """Power points were handed back to a psionic pool.

    The mirror of the spend, and declared for exactly the reason
    `UseRestored` above was: `c.spend_points` announces itself as a `Note`,
    which `audit.DID_SOMETHING` refuses because a `Note` carries no `by`
    and cannot be attributed to the row that paid. So a row whose printed
    Effect is *"you regain 2 power points"* would have been **silent by
    construction** -- `p2638` and `p11118` are the two.

    `who` is whose pool grew, `amount` how much actually went in (clamped
    at the pool's maximum, so a full pool reads 0), and `by` the ref that
    gave it -- which need not be the holder: `p11118` hands a point to
    *"you or an ally you can see"*.
    """

    who: int
    amount: int
    by: str


@dataclass
class PointsSpent(Event):
    """Power points were taken out of a psionic pool to augment a row.

    **The spend this file has been describing as a `Note` since
    `PointsRegained` was written.** That docstring says the spend "cannot
    be attributed to the row that paid", and it was right: `Note` carries
    no `by`, so `audit.DID_SOMETHING` refuses it and nothing could watch
    the moment either.

    `left` is why this is an event rather than only an attribution fix.
    Two feats print *"the first time you drop to 0 power points during an
    encounter"* -- `f3322` and `f3323` -- and that is a question about the
    pool **after** the spend, at the moment it happened. A watcher reading
    the pool itself would answer the same thing today and the wrong thing
    the moment anything else moves points between the spend and the
    handler.

    `amount` is what actually went, which can be less than was asked:
    `PowerPoints.spend` clamps at what is there.
    """

    who: int
    amount: int
    left: int
    by: str


@dataclass
class CeilingMoved(Event):
    """A resource **ceiling** moved -- how many surges or points there are
    to begin with, not how many are left.

    A different event from `SurgeSpent`/`SurgeRegained` and from
    `PointsSpent`/`PointsRegained`, and the distinction is the whole
    reason it exists: those four are about the *level* in a tank that
    refills every rest, and this is about the size of the tank. A disease
    that takes a surge away permanently and a feat that grants an extra
    one are the same mechanism in opposite directions, and neither is a
    spend.

    It is also the one of the family that could **not** be carried by a
    `Note`, for the reason `UseRestored` gives: a `Note` has no `by`, so
    `audit.DID_SOMETHING` refuses it. Eleven content sites moved a
    ceiling by hand with no verb and no announcement, so
    `diseases.lost_surges` -- reached from 15 call sites -- had never been
    observed by any instrument. It only looked credited because every row
    carrying it also lays a defence penalty at some stage.

    `what` is the resource word `c.ceiling` takes -- `"surges"` or
    `"points"`. `was` and `now` are the ceiling either side, so a handler
    can read the direction without subtracting, and `spent` is what the
    creature holds **after** the clamp: lowering a ceiling below the
    current level takes the difference with it, which is the half the
    eleven hand-written sites each decided separately.

    Emitted only when `now != was`. A raise that hits no cap and a lower
    to the same number both say nothing, which keeps a trait re-armed on
    a later board from announcing a move it did not make. #1183.
    """

    who: int
    what: str
    was: int
    now: int
    spent: int
    by: str


@dataclass
class PointsStored(Event):
    """Power points were moved out of a pool and banked inside an item.

    Not a spend and not a loss: they are still the character's, and
    `PointsSpent` would say the wrong thing twice -- nothing was
    augmented, and the pool total is not what is left to pay with.

    Declared for the reason the two above were: a row whose entire
    printed Effect is *"expend 1 or 2 power points and place them in the
    orb"* has nothing else to announce, and a `Note` carries no `by`, so
    it would have been silent by construction. `i1980p1` is the row.

    `into` is the item's ref, which is what `PowerPoints.stored` is keyed
    by -- a character may carry two things that bank points.
    """

    who: int
    amount: int
    into: str
    by: str


@dataclass
class OneShotGiven(Event):
    """A one-shot was put in somebody's hands for them to spend later.

    The seed, the scroll, the four berries. `c.give` announced this as a
    `Note`, which `audit.DID_SOMETHING` refuses because a `Note` carries no
    `by` -- so six rows whose whole printed Effect is handing one over fired,
    worked, and reported inert.

    `who` is the carrier, `label` the ref it will spend, `uses` how many
    charges went with it, and `by` the ref that made it -- which is never the
    carrier, since the point of the verb is that the maker and the spender
    differ.
    """

    who: int
    label: str
    uses: int
    by: str


@dataclass
class RowPrepared(Event):
    """A row was prepared into somebody's book, possibly displacing another.

    `c.prepare` announced a `Note` only, so five rows whose printed Effect is
    swapping what is prepared could not be seen. `instead_of` is `""` when
    the card adds rather than exchanges, which is the difference a reader of
    the log most wants and the one a note buried in prose.

    `who` is whose book changed -- the caster by default, because it is your
    book -- and `by` the ref that changed it.
    """

    who: int
    power: str
    instead_of: str
    by: str


@dataclass
class ActionPointGranted(Event):
    """An action point was handed over outside the usual limit.

    The mirror of `ActionPointSpent`, and declared for the reason
    `SurgeRegained` and `PointsRegained` were: the spend has been announced
    all along and the gift was a `Note`. Five rows wanted it.

    `count` is how many were given and `free` the pool afterwards. `free`
    rather than a total because these are the ones outside the per-encounter
    limit -- *"if you do not spend it before the end of the encounter, it is
    lost"* -- so the two numbers are different questions.
    """

    who: int
    count: int
    free: int
    by: str


@dataclass
class SurgeRegained(Event):
    """A healing surge was handed back.

    The third of this shape, declared for the reason `UseRestored` and
    `PointsRegained` above both give: `c.regain_surge` announced itself as a
    `Note`, which `audit.DID_SOMETHING` refuses because a `Note` carries no
    `by` and cannot be attributed to the row that paid. So a row whose whole
    printed Effect is *"the target regains a healing surge"* fired, worked,
    and audited as a row that did nothing.

    **`c.regain_surge`'s own docstring already named this fault** -- it says
    a row handing one back had only `Health.surges += 1` to reach for, which
    "announces nothing and audits as a row that did nothing at all" -- and
    then the verb itself announced a `Note`. `SurgeSpent` has been admitted
    all along; only the giving-back direction had no event.

    `who` is whose pool grew, `count` how many went in, `left` what they hold
    afterwards, and `by` the ref that gave them -- which need not be the
    holder, since every printed line of this shape hands them to allies.
    """

    who: int
    count: int
    left: int
    by: str


@dataclass
class ShroudLaid(Event):
    """An assassin's shroud was laid, and how many that victim now carries.

    `c.shroud` wrote the `Shrouds` component and emitted **nothing at all** --
    not even a `Note` -- so eight rows whose only state-changing verb it is
    could not be seen, seven of them sitting on `silent_refs`.

    `count` is the total after this one rather than the delta, because the
    printed rules pay out on the number carried and because the verb caps it:
    a row laying a fourth shroud on a victim already at the cap is correct and
    has changed nothing, and only the total can say so.

    `on` is the victim and `who` the holder, which are never the same creature
    -- shrouds follow one victim at a time, so naming a new one drops what the
    last was carrying, and that reset is visible as a `count` of 1.
    """

    who: int
    on: int
    count: int
    by: str


@dataclass
class InitiativeChanged(Event):
    """A creature's place in the order moved without a reroll.

    `Encounter.adjust_initiative` does the work -- it writes
    `Initiative.rolled` and re-splices the order -- and announced
    **nothing**, which is `#1164`: *"an initiative change leaves no event,
    so 37 of 74 rows that make one report silent while working"*.

    `UseRestored`'s argument (`#899`) exactly, and the third time this
    file has had to make it: a row whose whole printed Effect is *"you
    gain a +N bonus to your initiative check"* did the thing, changed the
    order, and reported SILENT, because nothing it touched was
    observable. Measured over the feat and item rows alone, **26 of them
    call `c.initiative` and nothing else**, so the verdict was a
    statement about the engine's vocabulary and not about the rows.

    **Announced from `Cast.initiative` rather than from
    `adjust_initiative`**, and the reason is the one `UseRestored` gives:
    `by` is the whole point. The encounter method knows the creature and
    the amount but not the row that paid, and an event that cannot be
    attributed is one `audit.DID_SOMETHING` must refuse -- which is why a
    `Note` was never enough. A change made by some future caller that is
    not a row will therefore not announce; that is the honest trade and
    it is the same one every other verb in this family makes.

    `total` is the creature's new count, which is what
    `adjust_initiative` returns, so a reader does not have to go and ask.
    """

    who: int
    amount: int
    total: int
    by: str


@dataclass
class WeaponIsImplement(Event):
    """A held weapon now counts as an implement for its wielder.

    `c.as_implement` sets `Weapon.as_implement` on the main hand and
    announced nothing, so **38 feat and item rows that call it and
    nothing else** reported SILENT while working -- the commonest single
    property in the magic weapon slot, and the largest silent-by-
    construction cluster in the feat and item corpus.

    Same argument as `InitiativeChanged` above and `UseRestored`
    (`#899`): the state it writes is read by `Gear.implement` and by
    `Cast._enhancement_of`, neither of which is an announcement, so there
    was nothing for the harness to see.

    **Not to be confused with `WeaponChanged`**, which is already in
    `DID_SOMETHING`: that one is a weapon's *numbers* moving --
    `c.weapon_dice`, `c.gains_property` -- and this is a capability being
    added to the weapon the holder already has. `#1009` is why the
    distinction is sharp rather than pedantic: an earlier version of this
    verb rewrote `group` instead of setting a flag, and 32 of 225 dealt
    characters lost their melee basic attack to it.

    `weapon` is the ref of the arm that gained it, so a rule can tell
    which of two held weapons was meant.
    """

    who: int
    weapon: str
    by: str


@dataclass
class RollsTwice(Event):
    """A creature may now roll two d20s on named skill checks.

    `c.roll_twice` writes `Powers.rolls_twice` and `skills.check` reads
    it, and neither is an event -- so a row whose entire effect is this
    one line would be **silent by construction**, which is `UseRestored`'s
    argument (`#899`) and `#1262`'s under `c.initiative`.

    `skills` carries only the ones newly set, so a second feature granting
    the same skill announces nothing: the creature's position did not
    move, and a row that changed nothing should not read as having fired.

    `by` is the ref that granted it. #642.
    """

    who: int
    skills: tuple[str, ...]
    by: str


@dataclass
class UsesRaised(Event):
    """A creature's per-encounter allowance for one row went up.

    `c.more_uses` writes `Powers.extra_uses` and `dsl.usable` reads it, and
    neither of those is an event -- so a row whose entire effect is this
    one line would be **silent by construction**, which is exactly what
    `UseRestored` was added for (`#899`) and what `#1262` records under
    `c.initiative`. Seventeen class-feature rows across six Essentials
    chassis print nothing but this sentence.

    `who` is the creature whose allowance moved, `power` the row it is for,
    `extra` how many were added and `now` the total it may be used -- both
    numbers, because a reader asking "did this feature land" wants the
    delta and a reader asking "how many does it have" wants the sum, and
    deriving either from the other needs `Power.uses`, which the event
    does not carry.

    `by` is the ref that raised it, which need not be the row raised. #642.
    """

    who: int
    power: str
    extra: int
    now: int
    by: str


@dataclass
class UseSpent(Event):
    """A use of a power was spent **without the power running**.

    `UseRestored`'s mirror, from `c.expend_row`: the price half of three
    dozen printed lines, where a use is paid and the row never fires.
    Nothing that goes through `dsl.use` says this, because using a power is
    what those do -- so this is not emitted from the ordinary spend inside
    `dsl.use`, which would announce every power use in the game and credit
    every row for merely being used.

    Same three fields as `UseRestored` and for the same reasons.
    """

    who: int
    power: str
    by: str


@dataclass
class CompanionDestroyed(Event):
    """A familiar or a spirit companion was spent, not killed.

    **`World.despawn` emits nothing**, which is why this exists: two cards
    pay their cost by destroying the caster's familiar, and the clause was
    therefore invisible. `f1334b` hand-rolled `world.despawn(pet)` and
    `f740b` carried a marker for the same sentence, so one row was
    finished and the other dropped on identical text.

    Not `Died` or `Dropped`: those are about hit points and a creature
    that reached zero, and this one was in perfect health. The caster
    chose to spend it.

    `who` is the owner, `companion` the entity that left play, and `by`
    the row that spent it -- the owner's own, which is what distinguishes
    this from anything an enemy did.

    The printed difference between *destroyed* and *dismissed* is what it
    takes to get one back, and that is a ritual (`#453`), so the two are
    one event here. `f1334b`'s note has the ruling: *"coming back is a
    matter for the rest, not the board."*
    """

    who: int
    companion: int
    by: str


@dataclass
class ItemRestored(Event):
    """A one-use item was **not** spent after all, and is back on its owner.

    `ItemConsumed`'s inverse, and it exists for the reason
    `RelationCleared` had to be added beside `RelationSet` and
    `UseRestored` beside `UseSpent`: admitting one direction and not the
    other leaves a row whose whole effect is the inverse invisible.

    `f1983` is the card -- *"on a result of 10 or higher, that item is not
    expended"* -- and its entire printed Effect is this, so without an
    event carrying `by` the row would fire, hand an item back and report
    SILENT. That is the fault `UseRestored`'s docstring records costing a
    row its whole life on the `UNUSED` list.

    `who` is the creature that keeps it, `item` the entry ref that went
    back, and `by` the row that saved it -- which is not one of that
    item's own blocks, unlike `ItemConsumed`.
    """

    who: int
    item: str
    by: str


@dataclass
class ItemDestroyed(Event):
    """An item is **gone**, and not by being used as intended.

    `ItemConsumed`'s sibling and deliberately not the same event. A potion
    drunk and a suit of armour rusted through both leave the inventory,
    and they are opposite kinds of fact: one is the item doing its job,
    the other is the item being taken away -- usually by an enemy.
    `m115879a2` is the worked case, *"the rusting item is destroyed"*,
    and it is an attack against Reflex.

    Collapsing the two would make a row that eats your armour read as a
    row that spent a consumable, and `audit._awake` excuses
    `ItemConsumed` alone on the ground that spending a thing you used is
    not a combat effect. Being disarmed of it very much is, so it must
    not inherit that excuse.

    **Replaces a bare `Note`.** `c.destroy` announced itself as
    `Note(text=f"{ref} is destroyed")`, which `audit.DID_SOMETHING`
    refuses because a `Note` carries no `by` -- so four monster rows
    destroying a weapon had that clause credited to nobody. Nothing read
    the text, and no fixture recorded one, so the `Note` is gone rather
    than kept beside this.

    `who` is the creature that lost it, `item` the entry ref that was
    destroyed, and `by` the row that did it -- which is usually somebody
    else's, and is the whole reason this carries one.
    """

    who: int
    item: str
    by: str


@dataclass
class ItemConsumed(Event):
    """A one-use item on the creature's person was spent.

    A potion or an alchemical item is **gone** once used, and nothing said
    so. `Gear.carried` holds the refs and `dsl.use` takes one out, which is
    a change to the creature's state that no other event covers:
    `UseSpent` is about a *power's* budget and this is about the object
    leaving the inventory.

    Announced for the same reason `UseRestored` and `UseSpent` are, and
    `UseRestored`'s docstring is the argument -- a row whose whole printed
    Effect is the price was silent by construction until the price had an
    event with a `by` on it. So this is in `audit.DID_SOMETHING`.

    **Not emitted from the ordinary spend in `dsl.use`.** `UseSpent`'s
    docstring sets that rule: an event on every power use "would announce
    every power use in the game and credit every row for merely being
    used". This fires only when the used row's *entry* is a ref sitting in
    `Gear.carried`, which is a narrow and real state change rather than a
    restatement that a power ran.

    `who` is the creature that spent it, `item` the entry ref that left the
    inventory -- the item, not the block that was used -- and `by` the row
    whose use spent it, which is one of that item's own blocks.

    Camille's ruling on `#1233`, 2026-11-10, is why there is anything to
    spend: *"random from any consumable"*, two per generated character.
    """

    who: int
    item: str
    by: str


@dataclass
class MarkHeld(Event):
    """A standing mark was held against the rule that would have dropped it.

    `c.mark(keeps=True)` on a creature already marked by the same marker
    **adopts** that effect rather than laying a second one, for the reason
    its docstring gives. Adopting is a change to an effect that already
    exists, so there is no `EffectApplied` to see it -- and a row whose
    entire printed Effect is the exception was therefore silent while being
    correct. `i2762p1` is the one card in the tree that prints it.

    Announced only on the adoption path. Laying a *fresh* kept mark already
    emits `EffectApplied`, and announcing both would credit one mark twice.

    `who` is the marked creature and `by` the ref that held the mark. The
    marker itself is on the effect's relation and is not repeated here.
    """

    who: int
    by: str


@dataclass
class TargetAdded(Event):
    """A creature was appended to the target list of the power running below.

    `c.add_target` did the work and announced **nothing**, so a row whose
    entire printed Effect is "the ally also becomes a target" was silent by
    construction -- the same fault `UseRestored` was added for, found the
    same way. 12 declared rows call the verb; `i2291p1` and `i2614p1` are
    the two whose whole body is the one line, and both sat in the
    *never-usable* bucket rather than on the silent list until the board
    learned to pose their trigger, which is what hid them.

    Worth saying why a state diff would not do instead: the appended
    creature is then attacked by the outer power, so the observable
    consequence is a `DamageApplied` **credited to that power**, not to the
    row that added the target. The row pays for a hit somebody else is
    credited with, which is exactly the misattribution `#690` bounded and
    `#697` had to add a term for.

    `who` is the creature added, `power` the row it was added to -- the one
    running below, not this one -- and `by` the ref that added it.
    """

    who: int
    power: str
    by: str


@dataclass
class RowStored(Event):
    """An object was given a row to hold.

    Announced because the storing **is** the printed effect of two of the
    three cards that want it: an armour's Property whose whole text is
    "during a rest you can store one power in it" does nothing else, and a
    row whose only effect is a write no event reports is the shape
    `audit.DID_SOMETHING` has had to admit seven times. Cheaper to announce
    it now than to find it on the silent list later.

    `holder` is the ref of the row doing the holding -- an item's Property --
    and `row` is what it is holding. `by` is the row that did the storing,
    which is usually the holder and need not be: a rest-time Property can
    store on behalf of an item it is linked to.
    """

    holder: str
    row: str
    actor: int
    by: str


@dataclass
class InitiativeRolled(Event):
    """A creature's place in the order was decided.

    Announced so a row can answer it -- "make a new initiative check" is a
    printed line and `_roll_initiative` said nothing at all, so there was
    no event to hang it from.
    """

    actor: int
    rolled: int


@dataclass
class EffectApplied(Event):
    """An effect landed on somebody, whatever it carries.

    `ConditionApplied` only fires for effects that impose a *condition*, so
    a save-ends effect carrying nothing but ongoing damage announced
    nothing at all -- and "subject to an effect that a save can end" could
    only be declared on the half of the cases that happen to daze you.
    Named by two waves three levels apart.
    """

    source: int
    target: int
    duration: str
    label: str = ""
    save_ends: bool = False


@dataclass
class ChargeSpent(Event):
    """One of a per-encounter charge was spent, and by which row.

    `Cast.spend_charge` increments `Powers.charges[key]` and returned a
    bool and nothing else -- `c.restore_charge` beside it wrote a
    `Note`, so a charge coming **back** was readable and a charge going
    **out** was not. `i2324x1` is the card: *"when you spend your fell
    might on an arcane attack power while using this rod, you gain
    temporary hit points equal to twice the rod's enhancement bonus."*

    `key` is the charge's own name -- `features.warlock.FELL` and its
    kind -- and `by` is the ref of the row that spent it, which is what
    *"on an arcane attack power"* is asked of.

    A plain `Event` and not a `Decision`: no card refuses a spend, and a
    cancel nothing reads is the shape the `Bus` docstring warns about.
    """

    actor: int
    key: str
    by: str = ""


@dataclass
class Transformed(Event):
    """A creature on the board took a different stat block, in place.

    **Not a kill and a fresh spawn**, which is the whole reason this
    exists: the entity id is unchanged, so every relation, effect and
    subscription pointing at the creature keeps pointing at it. Three
    rows print the sentence and all three are wrong if it is written the
    other way -- `i2714p1`'s summon *"is replaced with"* a hostile
    creature, and killing it first would pay out every rider hung on that
    summon dropping.

    `was` is the ref it carried before, because *"until your next
    extended rest"* cards and anything undoing the change need to know
    what to go back to, and the `Ident` has already been overwritten by
    the time a listener runs.
    """

    actor: int = -1
    #: The ref it now carries.
    ref: str = ""
    #: The ref it carried before.
    was: str = ""
    #: The row that did it.
    by: str = ""


@dataclass
class Despawned(Event):
    """A creature left the board without being killed.

    `Dropped` is being killed and four rows answer it; being **dismissed**
    is `Cast.dismiss_companion`, which despawned the body and announced
    nothing -- so *"when your spirit companion disappears as a result of
    one of your shaman attack powers, one ally adjacent to the companion
    **before it disappears** can shift 1 square"* (`f3238`) had no moment
    to hang on and nothing to read the adjacency at.

    **Emitted BEFORE the despawn**, which that card's own wording
    demands: a listener reading `query.adjacent_to` after the entity is
    gone finds nobody.

    `by` is the ref of the row that dismissed it, so *"as a result of one
    of your shaman attack powers"* is askable; `owner` is whose companion
    it was, which the entity no longer answers once it is off the board.
    """

    actor: int
    by: str = ""
    owner: int = -1


@dataclass
class Aided(Event):
    """One creature helped another: aid another, aid attack or aid defence.

    `kind_` is which of the three, as the word `actions.legal` uses --
    `aid_another`, `aid_attack`, `aid_defence`.

    **Why an event and not a readable effect.** Two feats answer "when you
    use the aid attack action", and what the three verbs leave behind is an
    ordinary `c.bonus` whose label names the row that called them. A feat
    gating on that label would be reading the caller's ref, not the action
    -- and one of the two feats sets the granted amount to *zero*, so there
    may be no effect to find at all.

    `enemy` is who the aid was aimed against, and is `None` for the skill
    form, which names no enemy.
    """

    actor: int
    ally: int
    kind_: str
    enemy: int | None = None


@dataclass
class ActionSpent(Event):
    """A creature used up an action. `Encounter.spend` is the one door.

    Several rows read "whenever an enemy takes a standard or a move action",
    and nothing announced one: `PowerUsed` misses a plain walk and counts a
    move-action power twice.
    """

    actor: int
    cost: ActionType


@dataclass
class ActionGranted(Event):
    """A creature was handed an action it had not got. The other half of
    `ActionSpent`, and `Cast.extra_action` is the one door.

    The budget was raised in silence, so a row whose whole printed effect
    is "you can take a move action" left no trace at all -- nothing to
    answer and nothing to show it had worked. An action point announces
    itself with `ActionPointSpent` and emits this too, because the extra
    action is the same thing however it was bought.
    """

    actor: int
    cost: ActionType


@dataclass
class SavingThrow(Decision):
    """A saving throw, announced **before** it is acted on.

    `saved` is read back, so a row printing "the target automatically fails
    the saving throw" or "reroll it" has somewhere to go. It used to be
    emitted and then ignored -- the caller branched on its own local -- and
    the event was decoration.
    """

    actor: int
    against: str
    natural: int
    bonus: int
    saved: bool
    #: **When in the turn this throw was taken.** `"end"` is the ordinary
    #: one; `"early"` is a throw moved to the start of the turn, or an extra
    #: one taken there. Nothing said which, and three rows narrow on it:
    #: `f2553` gives "+2 to saving throws made **at the start of your
    #: turn**" and was paying on both, `f1941` triggers on one, and `i499x1`
    #: moves one. A gate could not be written and a trigger could not tell
    #: the two apart. #671.
    when_: str = "end"
    #: The ref of the row that handed this throw over, empty for the
    #: ordinary end-of-turn one nobody granted. `f2554` and `f1024` print
    #: "a saving throw granted by your `cf:warden-f0` class feature" and
    #: there was nothing to read: `against` is the effect being saved
    #: **against**, and a display string at that. #672.
    #:
    #: **Named `when_` and `granted_via` for `Event.kind`'s reason**: a
    #: field called `when` or `kind` shadows the property `wire()` puts in
    #: the envelope every replay fixture reads, which breaks the wire format
    #: rather than only this event. `Rerolled.roll` records the same
    #: collision from the other side.
    granted_via: str = ""
    #: The keywords of the effect being saved against, read off the row that
    #: laid it. On the event as well as in the modifier context because
    #: `f1941` *triggers* on the throw rather than modifying it -- "when you
    #: save against a poison effect" -- and `against=str(eff)` is a display
    #: string with nothing to match on.
    #: **A sorted tuple and not a `frozenset`, which is `#1120`.** A
    #: `frozenset` is not JSON-serialisable, `wire()` is `asdict`, and the
    #: symptom is an empty log panel rather than an error anybody reads --
    #: the whole of `#1103`'s failure, arriving a second time on a field
    #: nobody had looked at. Two sites populate this one.
    #:
    #: **Sorted, because the order is otherwise salted.** `Keyword` is a
    #: `StrEnum`, so a set of them iterates in per-process hash order --
    #: `replay.py` carries a `_FROZEN` normaliser built precisely because
    #: that made the regression net flaky. Building the tuple from an
    #: unsorted set would move the flake rather than remove it.
    #:
    #: `tuple[Keyword, ...]` is the shape `DamageRolled.dtypes` already
    #: uses for the same reason, so this is the house pattern rather than a
    #: new one. Every reader tests membership (`Keyword.POISON in
    #: ev.keywords`), which a tuple answers.
    keywords: tuple[Keyword, ...] = ()
    #: The conditions the effect being saved against imposes, read off the
    #: effect. The exact mirror of `keywords` above, declared for the same
    #: reason and with the same two constraints -- `f3318` prints *"a saving
    #: throw to avoid being knocked prone"* and had nothing to match on,
    #: because `against` is `str(eff)`, a **display string**, and the one
    #: structured field beside it carried keywords and not conditions.
    #:
    #: `cast.py`'s save context has had a `"conditions"` key all along and
    #: passed it `frozenset()` -- so a *modifier* could be gated on it and
    #: nothing populated it. `durations.py` builds the real set
    #: (`frozenset(eff.conditions)`) 55 lines above the construction site,
    #: so the datum was already in hand at the moment the event was made.
    #:
    #: **A sorted tuple and not a `frozenset`, which is `#1120`** -- see the
    #: whole of `keywords`' note above; `Condition` is a `StrEnum` too, so an
    #: unsorted set would iterate in per-process hash order and move
    #: `replay`'s flake rather than remove it. Membership is what every
    #: reader wants (`Condition.PRONE in ev.conditions`), which a tuple
    #: answers. #1391.
    conditions: tuple[Condition, ...] = ()
    #: **Whose doing the throw was**, `-1` for the ordinary end-of-turn one
    #: nobody granted. The other half of `granted_via` beside it, and
    #: `PowerUsed` carries exactly this pair for exactly this reason --
    #: *"both are needed and neither implies the other"*.
    #:
    #: `granted_via` is a **ref**, and two creatures can hold the same row,
    #: so a gate on it alone cannot tell a throw this character granted from
    #: the identical throw an ally granted with its own copy. `f2858` pays
    #: *"whenever you grant an ally a saving throw"* and would have paid for
    #: both. On the event and in the modifier context, because that row
    #: modifies the roll while a watcher wants the moment.
    #:
    #: `-1` and not `0`, copied from `PowerUsed.granted_by`: entity ids
    #: start at 1 here, so `0` is falsy *and* almost a valid id, and a gate
    #: written `if ev.granted_by:` would then read "nobody" correctly by
    #: accident and break the day ids changed. #1391.
    granted_by: int = -1
    #: **Every damage type the burn being saved against deals**, empty when
    #: the effect deals no ongoing damage at all -- so a non-empty tuple
    #: *is* the "this is an ongoing damage effect" flag and its members are
    #: the type test. The exact field `durations.save` has built into its
    #: modifier context all along and the event did not carry, so a
    #: *modifier* could be narrowed to a fire burn and a **trigger** could
    #: not.
    #:
    #: `i3455x1` is the row -- *"when you roll a saving throw against an
    #: ongoing damage effect that deals fire damage or radiant damage, roll
    #: twice"* -- and `keywords` is not a substitute: those are the laying
    #: row's keywords, not the burn's types.
    #:
    #: A tuple and not one type, because a burn can be more than one: a
    #: gate meaning "against ongoing fire damage" must not read False on a
    #: fire-and-radiant burn, which is the trap `ctx["dtype"]` singular
    #: already documents. Sorted, for `conditions`' reason. #1391.
    dtypes: tuple[DamageType, ...] = ()


@dataclass
class CheckDeclared(Event):
    """A skill check about to be made, announced **before its d20 is rolled**.

    `SkillCheck` below is announced before the *modifiers* are totalled,
    which is early enough for "when you would make an Athletics check, gain
    a bonus" and not early enough for a row that has to **call the die**.
    `f2804` prints *"before making an untrained skill check, choose even
    numbers or odd numbers"*, and `SkillCheck.natural` is already in the
    event: a row answering that one would be guessing with the face in
    hand, which turns a 50/50 into an always-on bonus. Green in the audit
    and wrong in play. #693.

    So this is the one moment before the roll, the way `AttackDeclared`
    precedes the attack roll.

    **An `Event` and not a `Decision`, deliberately.** `Decision`'s own
    docstring is the reason: a proposal is refused by a listener and
    *honoured by the emitter*, and nothing printed in this tier refuses a
    skill check. Declaring it refusable would advertise a `cancel()` that
    `skills.check` does not implement -- which is the silence that comment
    was written about. When a row that forbids a check turns up, this
    becomes a `Decision` and `check()` honours it in the same commit.

    A row that answers this pays at resolution rather than here: the parity
    is not known yet. `skills.modifier` puts the die face in its context
    under `natural`, so the bonus is laid now and gated on the face.

    **`skill` is read back by the emitter, so a listener may change it.**
    That is how *"you would make a Bluff check; you make an Arcana check in
    place of it"* is said -- `c.substitute_check` writes the field and
    `skills.check` rolls whatever it finds here, so the modifier and the
    training follow the substitution. `dc` and `target` are **not** read
    back: they are the caller's statement of what is being attempted.
    """

    actor: int
    skill: str
    dc: int
    target: int | None = None
    #: **What the check is FOR**, as a named printed circumstance and not a
    #: vague intent -- `"climb"`, `"swim"`, `"break objects"`. Empty for
    #: every caller that does not say, which is most of them, so a gate
    #: asking for a purpose is False on an ordinary check rather than
    #: absent from the event.
    #:
    #: **Declared, where `SkillCheck.purpose` was an undeclared attribute
    #: set with a `ty: ignore` -- and this reverses that call on purpose.**
    #: The reason given for the attribute was that a declared field reaches
    #: `wire()` and so the page and every replay fixture, and that what a
    #: check was for is not a change in how a fight resolves. The first
    #: half is measurably not a cost here: an event repr omits a field
    #: still holding its default, so the 23 `CheckDeclared` and 23
    #: `SkillCheck` lines across the eight fixtures are byte-identical
    #: either way, and no re-record is owed.
    #:
    #: What the attribute *did* cost is this component's named failure
    #: mode. Three layers want this datum -- `skills.modifier`'s context
    #: (`#1111`), a row watching a resolved check (`f946`), and
    #: `c.substitute_check` narrowing to one purpose (`f2246`) -- and every
    #: one of them had to reach it through `getattr(ev, "purpose", "")`,
    #: which is indistinguishable from a typo and which `lint.py`'s
    #: predicate walk cannot see. `engine/CLAUDE.md` names exactly this:
    #: *"a predicate reading a field its event lacks... a `getattr` with a
    #: default hides the mistake"*. #1391.
    purpose: str = ""


@dataclass
class CheckSubstituted(Event):
    """One skill was rolled in place of another, before the d20.

    *"You make a History check in place of the knowledge check."* Six cards
    print this and it is not a reroll and not a bonus: the attempt stands,
    answered by a different skill's modifier.

    **It exists because the swap is otherwise unobservable.** The only
    trace a substitution leaves on the bus is that the following
    `SkillCheck` names a different skill -- which is indistinguishable
    from the caller having asked for that skill in the first place. So a
    correct row reported SILENT, which is the same hole #1168 closed for
    `c.boost_check`, and the same reason `Boosted` exists rather than the
    bonus being left to speak for itself.

    **Not `Boosted` with a `roll_kind`, deliberately.** A rider on "a
    check you boosted" must not fire on a check you *replaced* -- one adds
    to the creature's own skill and the other abandons it -- and after the
    fact the only way to tell them apart is to have said which it was.
    `_boosted`'s own docstring makes this argument for the three rolls it
    unifies; this is the case on the other side of that line.

    `was` is the skill the card stood in for, which is what a rider keyed
    to the original attempt reads. `actor` is the creature making the
    check, and `by` the row that substituted -- the payer, as everywhere.
    """

    actor: int
    skill: str
    was: str
    by: str



@dataclass
class SkillCheck(Decision):
    """A skill check, announced **before** its modifiers are totalled.

    `bonus` is the fixed part -- the ability modifier and half level -- and
    is finished inside the resolve callback, which runs after the interrupt
    window. That ordering is the whole point: "Trigger: you would make an
    Athletics check" is a *free action taken before the roll counts*, and it
    answers by laying a modifier the callback then reads. A listener may
    also add to `bonus` directly.

    `dc` of 0 is a check with no number to beat -- "you make a Heal check
    and the target regains half the result" -- and always succeeds.

    `target` is **who the check was made against**, for the seven rows
    whose printed line is about a creature rather than a number: "if you
    successfully intimidate an enemy", "a Bluff check in combat to gain
    combat advantage". A check against nobody leaves it `None`, which is
    most of them -- a History check is about a fact.
    """

    actor: int
    skill: str
    dc: int
    natural: int
    bonus: int
    total: int
    success: bool
    #: **Last, because it has a default.** A dataclass cannot put a
    #: defaulted field before the required ones, and placing it at the top
    #: beside the docstring that describes it made `types.py` report all
    #: seven of the others as "cannot be defined after fields with default
    #: values" -- one mistake reported as seven faults.
    target: int | None = None
    #: Same field as `CheckDeclared.purpose` above, which carries the whole
    #: note. It was `announced.purpose = purpose` with a
    #: `ty: ignore[missing-attribute]` in `skills.check`; declaring it
    #: retires the suppression and makes the datum visible to `lint.py`.
    purpose: str = ""


@dataclass
class SkillChallengeEnded(Event):
    """A skill challenge reached its tally -- won or failed out.

    **The class lives here rather than in `story/` because subscription is
    by type.** `Bus.on(etype, fn)` takes the event class, so a row that
    reacts to a challenge ending has to name it -- and a `content/` row
    naming a `story/` class would invert a seam that runs the other way,
    a worse one than the four `engine -> content` sites already waived.
    `story/challenge.py` emits it; nothing in this component does. #905.

    `scene` is the module scene id, because the printed trigger waits on
    **one named** challenge rather than any. No ref exists for a challenge
    today -- it is an adventure's structure, not a compendium entry -- so a
    row keyed to a particular one has to match on this, and a row that
    cannot name one is broader than print and says so in its docstring.

    `won` separates the two endings. The one row that reads this fires on
    either, so nothing narrows on it yet; it is carried because a tally
    that failed out and one that succeeded are not the same moment, and
    recovering the difference later from `successes` nobody kept is not
    possible.
    """

    scene: str
    won: bool


@dataclass
class ActionPointSpent(Event):
    """A creature spent an action point and gained an extra action.

    `free` is the point that a row handed out and that does not count
    against the one-per-encounter limit, because two printed rows turn on
    exactly that distinction.
    """

    actor: int
    cost: ActionType
    free: bool = False
    #: Which creature pays for each row that answers this point, when the card
    #: says "from only one of them" and two creatures have the row. #2450.
    answered_by: dict[str, Any] = field(
        default_factory=dict, repr=False, kw_only=True)


@dataclass
class EffectExpired(Event):
    actor: int
    what: str
    why: str


@dataclass
class EffectSuspended(Event):
    """An effect was lifted without being ended, or put back.

    **Suspension announced nothing at all.** `Effects.suspend` sets a flag
    and calls `_lift`, and `_lift` emits only what a *condition* leaving
    needs -- so a suspended modifier was an unobservable state change.
    `Effects.end` has announced itself since it existed; this is the same
    courtesy for the thing #470 added beside it.

    Found by a row whose whole content is suspension: `i1014p1` puts out
    every light within 10 squares, fired 48 times with a lit carrier right
    beside it, and read **silent** -- correctly, because nothing it did was
    visible to anything. Teaching the harness to diff state is the wrong
    fix; the event is the right one.

    `back` is False for a suspension and True for a resume, so one event
    covers both halves and a listener can tell them apart -- the same shape
    `Rerolled` uses for `old`/`new` rather than two events.
    """

    actor: int
    what: str
    why: str
    back: bool = False


@dataclass
class EffectSustained(Event):
    """Somebody paid the action to keep an effect going.

    **Sustaining announced nothing at all.** `Effects.sustain` stamped
    `sustained` with the round and ran the `on_sustain` hooks, which reach
    only the row that laid the effect -- so a card about *somebody else's*
    sustain had nothing to listen for. The same courtesy `EffectSuspended`
    one class up was added for, and the same reasoning: teaching the
    harness to diff state is the wrong fix; the event is the right one.

    Found by `m6346a1`, whose whole printed line is *"any enemy that grabs
    the m6346 **or sustains a grab on it** takes 5 damage"*. The grab half
    was readable off `RelationSet` and the sustain half was not readable at
    all -- the row had been carrying a marker aimed at `c.grab(sustain=)`,
    which gives a grab its cost and still announces nothing when the cost
    is paid.

    `actor` is who paid, `what` is the effect's label, and `on` is who the
    effect sits on -- which is the one a row like this gates on, since the
    creature being grabbed is not the creature sustaining.
    """

    actor: int
    what: str
    on: int = 0


# -- areas ------------------------------------------------------------------


@dataclass
class ZoneCreated(Event):
    zone: int
    owner: int
    squares: list[Square]
    label: str


@dataclass
class ZoneEnded(Event):
    zone: int
    why: str


@dataclass
class ZoneResized(Event):
    """An aura's radius changed in place, on a zone that already exists.

    `Zones.refresh` re-cuts `zone.squares` from `zone.aura` every tick, so
    widening an aura is a one-field mutation and nothing announced it. Two
    rows do exactly that and both sat in `audit.KNOWN_SILENT` with the reason
    written out: "widens its own aura, which emits no event for the audit to
    see". The rows were correct and invisible, not inert. #375.

    Both radii, because "while its aura is smaller than 5" is a printed
    recharge condition and a row reading this wants to know which way it went.
    """

    zone: int
    actor: int
    from_: int
    to: int


@dataclass
class WeaponHeld(Event):
    """Which weapon is in a creature's hand changed -- drawn or put away.

    **Not `WeaponChanged`**, which is a weapon's own *fields* changing in
    place. This is the other thing: the same weapon, a different hand.

    Announced for the reason `WeaponChanged` and `ZoneResized` were.
    `c.draw` and `c.stow` mutate `Gear` and emitted a `Note` -- and `Note`
    is deliberately outside `audit.DID_SOMETHING`, because it "carries no
    rules meaning" and has no actor to attribute it with. So a row whose
    whole content is drawing or sheathing was correct and invisible:
    `i1052p1` and `i1556p1` both fired 48 times, did exactly what their
    cards say, and reported silent.

    `drawn` is True for taking up and False for putting away, so one event
    covers both -- the same shape `EffectSuspended` uses for `back`.
    """

    actor: int
    ref: str
    drawn: bool = True
    #: **Caught out of the air rather than drawn off the belt.** One card
    #: triggers on a catch and must not fire on an ordinary draw, and a
    #: `Note` could not tell them apart -- it has no actor and sits outside
    #: `audit.DID_SOMETHING` on purpose. Same arrangement as `drawn` one
    #: field up: one event, two cases, a flag that says which. Only
    #: `Cast.disarm(catch=True)` ever sets it. #745.
    caught: bool = False
    #: **Whose it was**, on a catch. The same fact `Item.was` records for a
    #: weapon that reaches the floor (#736) -- and a caught one never does,
    #: so there is no `Item` to carry it. 0 for an ordinary draw.
    from_: int = 0


@dataclass
class WeaponLoaded(Event):
    """A weapon that had been fired is ready again.

    Emitted by the reload action rather than inferred from the absence of a
    ref in `Gear.unloaded`, for the reason this file keeps restating: a
    reader that has to diff component state to notice something cannot be
    written by a content row, and four rows are about what a reload costs.
    #675, #725.
    """

    actor: int
    ref: str
    cost: Any = None


@dataclass
class WeaponChanged(Event):
    """A carried weapon's own fields changed in place.

    `Gear.weapons` holds per-character `replace(w)` copies, so raising a
    weapon's die or laying a property on it is a plain field write that
    needed no reader -- `_high_crit`, `_weapon_is` and `query.holding` all
    see it with no change to any of them. That is the whole argument for
    `weapon_dice` and `gains_property` working the way they do, and it has
    one cost: **nothing announced it**, so a row whose entire content is
    such a write looked inert.

    Exactly `ZoneResized`'s shape and fixed the same way. Three rows sat in
    `audit.KNOWN_SILENT` for it -- a high-crit property on an unarmed copy,
    a lengthened weapon range, and a silvered blanket -- each correct and
    invisible rather than idle. The alternative was teaching the harness to
    diff component state, which `audit.py` argues against in its own words:
    *"the real fix is an event, not an excuse"*.

    `field` is which one moved -- `"properties"`, `"damage"`, `"range"` --
    and `what` is the value laid, so a listener can tell a silvered blade
    from a high-crit one without re-reading the weapon.

    **`gone=True` is the same write run backwards**: the property named in
    `what` was taken *off*. It defaults False, so every existing emitter and
    reader means what it meant. The flag exists because `what` alone cannot
    tell a grant from a revocation, and one row grants a property for the
    length of a single attack and then removes it -- which would otherwise
    announce itself twice in identical words. #844.
    """

    actor: int
    weapon: str
    field: str
    what: str = ""
    gone: bool = False


@dataclass
class TrapSprung(Event):
    """A trap going off, and what set it off.

    **Nothing announced this and one row's whole trigger is it.** `p11600`
    prints *"Trigger: your Thievery check triggers a trap"* and was refused
    in play for want of a moment to name: a trap's attack went straight from
    `EnterSquare` to `resolve.attack`, so there was no event between the
    skill check and the damage. Its note had it exactly -- *"nothing
    anywhere announces one going off, least of all off the back of a skill
    check"*.

    `why` is how it came to fire, and it is the field that makes the one
    printed trigger writable rather than a guess:

    * `"stepped"` -- somebody walked onto the plate, which is the common
      case and the only one that existed before;
    * `"turn"` -- an ongoing trap attacking on its own initiative;
    * `"disable"` -- a Thievery check that failed by 5 or more, which is
      PHB p189's general rule and what `p11600` is about;
    * `"row"` -- a power set it off deliberately (`c.spring_trap`).

    `by` is the creature that caused it, or 0 for a trap firing on its own
    count. **Not the same as `victim`**: the character who fumbles a
    disarm sets it off, and the trap may then attack somebody else
    entirely.

    An announcement rather than a `Decision`, deliberately. A trap being
    *prevented* is the Thievery check succeeding, which is already its own
    roll; cancelling the firing afterwards would be a second, unprinted
    save.
    """

    trap: int
    victim: int
    by: int = 0
    why: str = "stepped"


@dataclass
class Doused(Decision):
    """A map feature being put out, and refusable.

    **A `Decision` because one card refuses it**, and the refusal had
    nowhere to hook: `Cast.douse` emitted a plain `Note` and despawned, so
    a listener heard about a fire that was already gone. *"Nonmagical fires
    in the aura can be put out only if you allow them to be
    extinguished."*

    The same shape `Healed` and `SurgeSpent` are in, and the same rule
    applies -- the despawn is passed as `emit`'s callback rather than done
    beside it, so a refused dousing leaves the feature standing and the
    caller learns it from the return. An emitter that announces something
    and then goes ahead from its own local variables is the bug
    `Decision`'s own docstring names four times over.

    `by` is who is putting it out, which is what a refusal gated on a
    *side* needs; `what` is the row doing it, for a narrowing by power.
    """

    feature: int
    by: int = 0
    what: str = ""


@dataclass
class DoorMoved(Event):
    """A door was opened or shut, or broken down, by `actor`. #2300."""

    actor: int
    squares: tuple[Square, ...]
    shut: bool
    broken: bool = False
    #: Its lock had been picked first.
    picked: bool = False


@dataclass
class ZoneEntered(Event):
    """`carried` is the zone having been moved over them, not a step of theirs."""

    zone: int
    actor: int
    carried: bool = False


@dataclass
class ZoneExited(Event):
    zone: int
    actor: int


@dataclass
class Note(Event):
    """Engine commentary. Carries no rules meaning; it makes logs readable."""

    text: str


# -- the bus ----------------------------------------------------------------

Listener = Callable[[Any], None]


@dataclass
class Sub:
    id: int
    etype: type[Event]
    fn: Listener
    window: Window
    once: bool
    owner: int | None
    #: Runs after every ordinary listener in the same window. Expiry uses
    #: it: `Effects` subscribes when the world is built, so it was always
    #: first, and a watch hung on "the end of its next turn" was torn down
    #: before its own listener was ever reached.
    late: bool = False


class Bus:
    """The event bus.

    **Two kinds of cancellation, and the difference has cost four bugs.**

    For some events, cancelling works by itself: `_run` stops the rest of
    the window, so an earlier listener refusing the thing prevents the later
    listeners that would have done it. `OpportunityWindow` is the example --
    nothing happens unless a responder acts, so silencing the responders is
    the whole of it, and the emitter is right to ignore the return.

    For the rest, the *emitter* does the work after announcing it, and
    cancelling means nothing unless the emitter reads the answer back.
    `ForcedMove`, `AttackDeclared`, `AttackRolled` and `MoveStart` were all
    of this second kind and all four ignored it, so each looked like a hook
    and was decoration. If you emit an event and then act on it yourself,
    read the return.

    The same applies to fields a listener is invited to change: read them
    back off the event rather than from the local you passed in.
    """

    def __init__(self) -> None:
        self.log: list[Event] = []
        self._subs: list[Sub] = []
        #: How often somebody has stopped listening.
        self._left = 0
        self._next_sub = 0
        self._depth = 0

    # -- subscription --------------------------------------------------------

    def on(
        self,
        etype: type[Event],
        fn: Listener,
        *,
        window: Window = Window.AFTER,
        once: bool = False,
        owner: int | None = None,
        late: bool = False,
    ) -> Sub:
        """Watch `etype`. The returned handle is what a duration cancels with.

        Subscriptions keep insertion order, which is what makes two runs of
        the same seed produce the same log.
        """
        self._next_sub += 1
        sub = Sub(self._next_sub, etype, fn, window, once, owner, late)
        self._subs.append(sub)
        return sub

    def off(self, sub: Sub) -> None:
        if sub in self._subs:
            self._subs.remove(sub)
            self._left += 1

    def off_owner(self, owner: int) -> None:
        self._subs = [s for s in self._subs if s.owner != owner]
        self._left += 1

    # -- dispatch ------------------------------------------------------------

    def emit[E: Event](self, ev: E, resolve: Callable[[E], None] | None = None) -> E:
        ev.seq = len(self.log)
        ev.depth = self._depth
        self.log.append(ev)

        self._depth += 1
        try:
            self._run(ev, Window.BEFORE)
            if not ev.cancelled and resolve is not None:
                resolve(ev)
            if not ev.cancelled:
                self._run(ev, Window.AFTER)
        finally:
            self._depth -= 1
        return ev

    def _run(self, ev: Event, window: Window) -> None:
        # Copy: a listener may subscribe or unsubscribe while this runs, and
        # an interrupt that cancels stops the rest of its own window.
        heard = [s for s in self._subs if s.window is window and isinstance(ev, s.etype)]
        left = self._left
        for sub in [s for s in heard if not s.late] + [s for s in heard if s.late]:
            # Searched for only once somebody has left: it is a walk over every listener.
            if self._left != left and sub not in self._subs:
                continue  # removed by an earlier listener in this same window
            if sub.once:
                self.off(sub)
            sub.fn(ev)
            if ev.cancelled:
                return

    # -- reading it back -----------------------------------------------------

    def since(self, cursor: int) -> list[Event]:
        return self.log[cursor:]

    def render(self, cursor: int = 0) -> str:
        return "\n".join(f"{'  ' * e.depth}{e}" for e in self.log[cursor:])
