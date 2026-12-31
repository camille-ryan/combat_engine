"""Offering a power when its printed trigger happens.

4e hangs a great deal on immediate actions -- "when an enemy moves adjacent
to you", "when you are hit by a melee attack", "when an ally within 5 squares
drops". Until this existed, `Power.trigger` was a line of prose that nothing
read, so every one of those rows could be written and none could ever fire:
the interface never offered them, because the interface only offers what a
creature can do *on its own turn*, and by definition none of these happen
then.

The whole mechanism is two observations.

**The bus already has the ordering.** An immediate *interrupt* resolves
before the thing that triggered it and may stop it; an immediate *reaction*
resolves after. `Bus.emit` runs `Window.BEFORE`, then the action itself, then
`Window.AFTER`, and a `BEFORE` listener that cancels stops the action. So the
two action types are the two windows, and nothing new had to be invented to
sequence them.

**The budget already exists.** `Encounter.can_spend` has known since it was
written that an immediate action is once per round and an opportunity action
is once per *other creature's* turn. It simply had no callers for either.

What is left is this file: watch the events that some declared row names,
work out who may respond, and ask them.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache, partial
from types import CodeType
from typing import TYPE_CHECKING, Any

from . import lost, settle
from .components import Powers, Side
from .conditions import rules
from .ecs import Asking
from .events import (
    AttackRolled,
    ConditionApplied,
    EffectApplied,
    Event,
    Miss,
    RelationSet,
    SavingThrow,
    SkillCheck,
)
from .query import adjacent, alive, bloodied, can_act, hidden_from, is_trap, unused_by
from .relations import IMPLIES
from .types import ActionType, Condition, Keyword, Window

if TYPE_CHECKING:
    from .ecs import World
    from .turns import Encounter


def _always(world: World, me: int, ev: Event) -> bool:
    return True


def _substituted(world: Any, eid: int, ref: str) -> list[int]:
    """1-based variant numbers for every substitution registered on a row.

    The same count `actions._variants` offers the turn menu, read here
    rather than imported: `actions` reaches into this module, and a
    triggered row has to be offered its variants without that becoming a
    cycle.
    """
    known = world.get(eid, Powers)
    if known is None:
        return []
    found = sum(
        len(entries)
        for (on_ref, _what), entries in known.pre_empts.items()
        if on_ref == ref
    )
    return list(range(1, found + 1))


@dataclass(frozen=True)
class Trigger:
    """A printed Trigger line, in a form something can act on.

    `event` is what to watch and `when` is the rest of the sentence. The two
    are separate because the event class is what gets subscribed -- cheap, and
    known at import time -- while the predicate is per-responder and only runs
    for a creature that could actually answer.

    `when` is handed `(world, me, event)`, where `me` is the creature being
    offered the power, not the one that caused the event. "When you are hit"
    and "when an ally is hit" are the same event class and differ only here.

    `text` is the printed line, kept for the power card. It is prose and no
    code reads it; `when` is the authority.
    """

    event: type[Event]
    when: Callable[[World, int, Any], bool] = _always
    text: str = ""
    #: **More event classes, for a printed trigger that names two
    #: different moments.** `f2130b`'s card is *"you succeed on an
    #: Intimidate check **or** hit with an attack"*, which is two event
    #: classes and one power; `either(...)` composes predicates and
    #: cannot help, because the thing that differs is what gets
    #: subscribed.
    #:
    #: The usual escape -- moving the trigger into a `c.watch` the way
    #: `f3313` does -- is not open to a row like that: it is a DAILY
    #: whose use is spent by the declared trigger firing, so a trait
    #: would change what the row **costs** as well as when it runs.
    #:
    #: Read through `classes` and never directly, so all four readers in
    #: this module see the same answer. `when` is handed whichever event
    #: arrived, so a predicate for a two-class trigger has to look at
    #: what it was given -- which is the same discipline any `when` on a
    #: shared event class already needs. #1519.
    events: tuple[type[Event], ...] = ()
    #: Which side of the event to answer on, when the action's own window is
    #: the wrong one. A free action is a reaction almost always -- "when you
    #: hit, free action: ..." -- so `WINDOW_OF` puts it after. A handful of
    #: printed lines read "**before** the ally makes his first attack roll",
    #: and those cannot be said any other way: the roll, the hit and the
    #: damage all happen inside the `AttackDeclared` emit.
    window: Window | None = None
    #: **Which branch of the row this trigger fires.** Defaults to 0, so
    #: every trigger written before this behaves exactly as it did.
    #:
    #: A card can print a second *way of being used* with its own action
    #: cost, requirement and body -- `p16497`'s *"you can expend this power
    #: at the start of your turn to make a saving throw"*, beside a
    #: minor-action Effect. `Power.action_alt`, `requires_alt` and
    #: `body_alt` hold the three halves, and this says which branch the
    #: trigger belongs to, so the window, the action budget and the
    #: requirement are all read off **that** branch rather than off the
    #: base line.
    #:
    #: Without it a trigger on such a row was checked against `p.action` --
    #: the minor -- so the window was wrong and the branch's own body was
    #: unreachable.
    branch: int = 0
    #: **It has to come before the rest of the hit.** An answer to something settled --
    #: a hit, a drop -- waits until that hit is finished (`engine/settle.py`), which is
    #: wrong for the few that change the hit itself: a miss rolled again, damage added to
    #: this same blow, somebody kept standing. Read off the card. #2453.
    at_once: bool = False
    #: The line says whom the blow is at: "an enemy", "a creature", "a target". So a blow
    #: at a trap doesn't count, where a plain "when you hit" does. #2583.
    creature: bool = False

    def answers(self, world: World, me: int, ev: Event) -> bool:
        """Is this the moment the card means? The class of the event is asked before."""
        if self.creature and is_trap(world, _struck(ev)):
            return False
        return self.when(world, me, ev)

    @property
    def classes(self) -> tuple[type[Event], ...]:
        """Every event class this trigger answers, `event` first.

        The one door for all four readers in this module, so a two-class
        trigger cannot be half-subscribed: `isinstance` takes a tuple, so
        the two dispatch sites need no other change.
        """
        return (self.event, *self.events)


#: Refs currently resolving, keyed by responder. A reaction that emits the
#: event it watches -- a riposte is an attack, and attacks are what it
#: watches -- would otherwise answer itself forever. The set itself lives in
#: `dsl` now, because every other route into a row needed the same guard and
#: only this one had it; imported where used, since `dsl` imports this back.


WINDOW_OF = {
    ActionType.IMMEDIATE_INTERRUPT: Window.BEFORE,
    ActionType.IMMEDIATE_REACTION: Window.AFTER,
    ActionType.OPPORTUNITY: Window.BEFORE,
    ActionType.FREE: Window.AFTER,
    # "No Action" with a printed Trigger. Not a trait -- a trait is simply
    # true and is armed once at the start -- but a thing that happens when
    # its trigger does and costs nothing. Without an entry here no such row
    # was ever offered to anybody, and four print it.
    ActionType.NONE: Window.AFTER,
    # **A standard action with a printed Trigger, which three rows are**, and
    # the entry is missing for exactly the reason the one above was. Two of
    # the three are death throes -- *"when reduced to 0 hit points"* and
    # *"when first bloodied and again when it drops to 0"* -- so `AFTER` is
    # not a default but the reading: the throe happens once the drop has.
    #
    # `m4741a4` and `m3987a4` had **never fired**, both reporting "could not
    # be used on the test board at all", and neither for a reason any card
    # of theirs states. `_offer`'s own comment records a death throe being
    # unreachable once before, for the liveness check, and says three were
    # written and none had fired; that fix left these two blocked on a
    # second cause in the same breath.
    #
    # `p12828` is the third and fired only by accident: it declared
    # `window=` itself, and `_watched` drops the subscription for a row
    # whose action has no entry here, so it was being offered through
    # *another* row's subscription of the same pair. Re-pointing those rows
    # took the pair away and the row went from silent to never-offered,
    # which is how this was found. #1215.
    ActionType.STANDARD: Window.AFTER,
    # **And a MINOR action with a printed Trigger**, which is the third
    # action `#1165` named and the one the `STANDARD` entry missed. One
    # row: `p16497`, *"you are dominated at the start of your turn"*,
    # `Trigger(TurnStart)` with no window of its own.
    #
    # It audited **green** the whole time, which is the trap this table's
    # notes keep arriving at: 48 other rows contribute a `TurnStart`
    # subscription, so the event was on the bus anyway and `_answers` was
    # reached. Green today, dead the moment those 48 move to another event
    # or window -- the same accident `p12828` was fired by, recorded two
    # paragraphs up.
    #
    # `AFTER` is the reading and not a default: *"at the start of your
    # turn"* is a thing that has happened by the time the row answers it,
    # exactly as the death throes above are.
    ActionType.MINOR: Window.AFTER,
}


def _shrugging(ev: Event, eid: int) -> Condition | None:
    """The condition this creature is being asked to answer, if any.

    `Effects.apply` installs a condition and *then* announces it, and that
    ordering is deliberate: announcing first let a listener end the effect
    while its modifiers were still unattached, leaving a penalty on the
    creature forever. The cost is that a row printed as "when you are
    affected by a condition, immediate interrupt: you remove it" is
    offered to a creature that already has the condition -- and dazed and
    stunned both forbid an immediate action, so the two conditions that
    line most exists for were the two it could never answer.

    Waiving exactly the condition being applied, and nothing else, is the
    narrow fix: a creature stunned a round ago still cannot react, which
    is right.

    **A grab, a mark and a domination arrive as a `RelationSet`** and are
    never announced as conditions at all -- #222. So this read them as no
    condition, built no waiver, and every row printed "immediate
    interrupt: you are dominated" was correctly armed and still answered
    nothing: a dominated creature cannot take an immediate action, and
    the one waiver that would have let it was not made. Three rows sat in
    that gap. `IMPLIES` is the same table `Relations._apply_condition`
    uses, so the two stay in step by construction.
    """
    if isinstance(ev, ConditionApplied) and getattr(ev, "target", None) == eid:
        return ev.condition
    if isinstance(ev, RelationSet) and getattr(ev, "target", None) == eid:
        return IMPLIES.get(ev.kind_)
    # "It may save against an effect as it lands": the stun it brings is on already. The
    # one that bars the most, when it brings several. #2489.
    if isinstance(ev, EffectApplied) and ev.target == eid:
        return max(getattr(ev, "conditions", ()), default=None,
                   key=lambda one: (rules(one).cannot_act, rules(one).no_reactions))
    return None


@cache
def _naming(_rows: int) -> dict[Window, dict[type[Event], set[str]]]:
    """Which rows print a trigger on each event class, by window. See `_watched`."""
    from .dsl import REGISTRY

    out: dict[Window, dict[type[Event], set[str]]] = {w: {} for w in Window}
    for ref, p in REGISTRY.items():
        for t in p.triggers:
            window = t.window or WINDOW_OF.get(p.action_of(t.branch))
            # With no window a row was never asked: `None` is not a window to match.
            if window is not None:
                for watching in t.classes:
                    out[window].setdefault(watching, set()).add(ref)
    return out


@cache
def _could_answer(rows: int, etype: type[Event], window: Window) -> frozenset[str]:
    """Every row that names this event, or a class it belongs to, in this window.

    Most rows answer most events with no, and nothing on the board can change
    that, so it is settled here before anything has to look at the board.
    """
    named = _naming(rows)[window]
    return frozenset().union(*(named.get(c, ()) for c in etype.__mro__))


@cache
def _watched(_rows: int) -> dict[type[Event], set[Window]]:
    """Every event class a declared row triggers off, and in which windows.

    **Keyed on `REGISTRY.changed` rather than on nothing**, so a row declared
    after the first call invalidates this instead of being silently missed.
    Not on how many there are: a rule in `drivers.py` takes one out and puts
    another in, and the count is then the same.

    `Triggers.arm`'s own docstring is the justification: the set is fixed once
    content has imported, and it was being rebuilt from a 23,060-row walk on
    every `Encounter.start()`.
    """
    from .dsl import REGISTRY

    watched: dict[type[Event], set[Window]] = {}
    for p in REGISTRY.values():
        window = WINDOW_OF.get(p.action)
        for trig in p.triggers:
            # **A trigger naming its own window is self-sufficient.** This
            # used to `continue` on a missing `WINDOW_OF` entry *before*
            # looking at `trig.window`, so such a row contributed no
            # subscription and fired only if some other row happened to
            # want the same (event, window) pair. `p12828` was exactly
            # that, and it stopped firing when the rows it was riding on
            # moved to another event -- a dependency nothing declared and
            # no instrument could see. `_answers` already consults
            # `trig.window` first; this makes the two agree. #1215.
            resolved = trig.window or window
            if resolved is None:
                continue
            for watching in trig.classes:
                watched.setdefault(watching, set()).add(resolved)
    return watched


@cache
def _recharge_events(_rows: int) -> tuple[type[Event], ...]:
    """Every event class a printed recharge condition names. See `_watched`.

    Sorted by name so the subscription order is stable between runs, which it
    has to be: `Bus.on` appends, and a replay compares logs by index.
    """
    from .dsl import REGISTRY

    return tuple(sorted(
        {cls for p in REGISTRY.values() for t in p.recharges
         for cls in t.classes},
        key=lambda e: e.__name__,
    ))


@dataclass
class Triggers:
    """The dispatcher. One per encounter; owned by it."""

    world: World
    encounter: Encounter
    _subs: list[Any] = field(default_factory=list)

    def arm(self) -> None:
        """Subscribe to every event class any declared row triggers off.

        Done once, from the registry, rather than per creature: the set of
        watched classes is fixed at import time and is small, and a listener
        that walks the creatures is cheaper than a subscription per creature
        per row -- of which a fight would hold several hundred.

        **The registry walk is memoised, because "fixed at import time" above
        is the whole argument for doing it.** This ran twice over all 23,060
        declared rows on *every* `Encounter.start()` -- so once per board, and
        a row that never fires builds 48 boards. Measured at 8ms of self time
        a call, 144 calls over three silent rows.
        """
        from .dsl import REGISTRY

        for etype, windows in _watched(REGISTRY.changed).items():
            for window in sorted(windows, key=lambda w: w.name):
                self._subs.append(
                    self.world.bus.on(
                        etype,
                        lambda ev, w=window: self._offer(ev, w),
                        window=window,
                    )
                )

        # **The recharge conditions, from the same registry walk.** A card
        # printing "Recharge when first bloodied" names an event exactly as a
        # Trigger line does, so the subscription is the same shape -- once per
        # event class, not once per creature per row.
        #
        # Deliberately **not** armed when the row is spent. 169 rows do it that
        # way by hand and it works, but it means the condition cannot be read
        # without running the row, and it has to be disarmed again. Asking
        # "is this ref spent?" at the moment the event fires needs no state at
        # all and cannot leak a watcher. #449.
        for etype in _recharge_events(REGISTRY.changed):
            self._subs.append(self.world.bus.on(etype, self._recharge))

    def _recharge(self, ev: Event) -> None:
        """Give back any spent row whose printed condition this event meets.

        Initiative order for the same reason `_offer` uses it: a replay of
        the same seed must restore in the same sequence.

        The predicate is handed `(world, me, event)` where `me` is the
        creature that *holds* the row, not the one that caused the event --
        the same contract `Trigger.when` documents, and the one that lets
        "when the creature is first bloodied" and "when an ally drops" be the
        same event class.
        """
        from .dsl import get

        for eid in list(self.encounter.order):
            known = self.world.get(eid, Powers)
            if known is None or not known.spent:
                continue
            for ref in sorted(known.spent):
                p = get(ref)
                if p is None:
                    continue
                for trig in p.recharges:
                    if isinstance(ev, trig.classes) and trig.answers(
                            self.world, eid, ev):
                        # **Announced now, and on both paths at once**, which
                        # is what the comment here used to say this wanted.
                        # `rolled=0` because no die brought it back -- the
                        # printed condition did, and that zero is how a
                        # reader tells the two paths apart. #605.
                        from .events import PowerRecharged

                        # **The restore is the callback here too.** Minting
                        # a proposal on one path and honouring it on the
                        # other is the bug shape `#605`'s own note names:
                        # a row written against it would be right in half
                        # the game and silently wrong in the other half.
                        self.world.bus.emit(
                            PowerRecharged(actor=eid, ref=ref, rolled=0),
                            lambda ev, k=known: k.restore(ev.ref),
                        )
                        break

    def disarm(self) -> None:
        for sub in self._subs:
            self.world.bus.off(sub)
        self._subs.clear()

    # -- the offer -----------------------------------------------------------

    def _offer(self, ev: Event, window: Window) -> None:
        """Ask everyone who could answer this event whether they want to.

        Initiative order, so a replay of the same seed offers in the same
        sequence. An interrupt that cancels the event ends the round of
        offers: the thing being responded to is no longer happening.
        """
        # **A death nothing may answer.** `i3142x1` destroys an undead
        # minion and prints *"if the minion has powers or traits
        # triggered by its destruction, they are not triggered"*.
        #
        # Here rather than on each listener, which is the whole point:
        # the tree's `ghost` convention has five content rows checking a
        # flag by hand, and copying it would leave every row already
        # watching for a death firing until it was taught the field.
        # One guard at the door means no row needs to know. #1567.
        if getattr(ev, "silent", False):
            return
        from combat_engine.engine.dsl import REGISTRY, get

        if not _could_answer(REGISTRY.changed, type(ev), window):
            return
        for eid in list(self.encounter.order):
            if ev.cancelled:
                return
            # A creature may answer its **own** downfall. A death throe
            # triggers on dropping to 0, and by the time `Dropped` is
            # emitted the thing is no longer alive -- so the liveness check
            # meant no row of that shape could ever be offered to anybody.
            # Three were already written and none of them had ever fired.
            about_itself = getattr(ev, "actor", None) == eid
            # **And a creature may answer a condition just laid on IT**,
            # which is a second case the `actor` test above cannot reach:
            # `ConditionApplied` names its subject `target`, and
            # `Effects._install_conditions` installs the condition *before*
            # announcing it -- deliberately, see `Effects.apply`. So by the
            # time the offer is made, `can_act` is already False for the
            # very condition the row exists to refuse, and the creature was
            # skipped here.
            #
            # `Condition.STUNNED` sets `cannot_act`, so a card reading
            # *"when you are stunned or dominated"* could fire on the
            # domination -- `DOMINATED` sets only `one_action` -- and never
            # on the stun. Half of a printed "or", dead, with nothing
            # saying so.
            #
            # **`_shrugging` is that waiver and already existed** -- it was
            # passed to `can_spend` in `_answers` and not to `can_act`
            # here, so a row could pass the budget test it was written for
            # and be skipped one check earlier. Reused rather than
            # re-derived: it also handles the conditions that arrive as a
            # `RelationSet` and are never announced as conditions at all,
            # which a hand-rolled `ev.condition` read would miss.
            # `alive` is still required, unlike the `actor` branch -- a
            # death throe answering its own `Dropped` is a different
            # argument and keeps its own case. #1384.
            if not about_itself and not (
                alive(self.world, eid)
                and can_act(self.world, eid, ignoring=_shrugging(ev, eid))
            ):
                continue
            blow = settle.waits(self.world, ev, eid) if window is Window.AFTER else None
            now: list[tuple[str, Trigger]] = []
            for ref, t in self._triggered(eid, ev, window):
                if blow is not None and not t.at_once:
                    aimed = self._at(get(ref), eid, ev)
                    blow.waiting.append(
                        (ev, partial(self._later, eid, ref, t, ev, window, aimed)))
                elif self._able(eid, ref, t, ev):
                    now.append((ref, t))
            for n, (ref, t) in enumerate(now):
                # The answer before it may have spent the action it needs. #2512.
                if n and not self._able(eid, ref, t, ev):
                    continue
                self._ask(eid, ref, ev, t.branch, _wasted(
                    self.world, eid, ref, ev, window))
                if ev.cancelled:
                    return

    def _later(self, eid: int, ref: str, t: Trigger, ev: Event, window: Window,
               aimed: list[int] | None) -> None:
        """An answer whose turn has come, the hit it waited for being over. #2453.

        Whether it was set off was judged when it happened. Whether the creature can
        still act and pay is judged now: the one before it may have stunned it. So is
        whether the one it was `aimed` at is still there: a push for the foe you hit is
        lost if the hit killed it, and does not go to the next foe along.
        """
        from .dsl import get

        if ev.cancelled:
            return
        if aimed is not None and self._at(get(ref), eid, ev) is None:
            return
        known = self.world.get(eid, Powers)
        if known is not None and ref in known.all and self._able(eid, ref, t, ev):
            self._ask(eid, ref, ev, t.branch, _wasted(self.world, eid, ref, ev, window))

    def _triggered(self, eid: int, ev: Event,
                   window: Window) -> list[tuple[str, Trigger]]:
        """Which of this creature's rows this event sets off, in order, and by which of
        their triggers. Whether it can use them is `_able`.

        **The trigger rather than a bare ref**, because a row may print
        a second way of being used whose action cost, requirement and body
        are its own -- see `Trigger.branch`. Every trigger declares branch
        0 unless it says otherwise, so this reads as before for all but
        the handful that do.
        """
        from combat_engine.engine.dsl import REGISTRY, get

        known = self.world.get(eid, Powers)
        could = _could_answer(REGISTRY.changed, type(ev), window)
        if known is None or could.isdisjoint(known.all):
            return []
        out: list[tuple[str, Trigger]] = []
        for ref in known.all:
            if ref not in could:
                continue
            p = get(ref)
            if p is None:
                continue
            # **The window and the cost come off the trigger's own
            # branch.** `action_of` is `action_alt or action` for branch 1,
            # so a row printing a second way of being used is checked
            # against that way rather than against its base action line.
            # **A per-creature widening, OR'd with the printed
            # predicate.** `f2091` prints "you can use your `p1452` power
            # when an attack hits an ALLY within 10 squares", and a
            # `Trigger` is header data shared by everybody holding the
            # row -- so the feat cannot edit it without editing it for
            # all of them. See `Powers.retriggers`.
            #
            # Never replacing: the card says *you can also use it when*,
            # so the printed trigger keeps working. And the class test
            # above is unchanged, which is the stated limit -- a class no
            # declared row watches is never subscribed. #1531
            wider = known.retriggers.get(ref) or ()
            answered = [
                t for t in p.triggers
                if isinstance(ev, t.classes)
                and (t.window or WINDOW_OF.get(p.action_of(t.branch))) is window
                and (t.answers(self.world, eid, ev)
                     or any(extra(self.world, eid, ev) for extra in wider))
            ]
            if not answered or unused_by(self.world, eid, ref, ev):
                continue
            # Any of them. A row naming several printed triggers answers
            # whichever one actually happened -- and the first that matches
            # decides the branch, which is the order they are declared in.
            if (eid, ref) in self.world.in_flight:
                continue
            # Of the two ways to use it, one that is open just now. #2737.
            out.append((ref, next((t for t in answered if len(p.branches) > 1
                                   and p.can_branch(self.world, eid, t.branch)), answered[0])))
        return out

    def _able(self, eid: int, ref: str, t: Trigger, ev: Event) -> bool:
        """Can this creature use the row it was set off to use, as things stand?"""
        from combat_engine.engine.dsl import get, usable

        p = get(ref)
        if p is None or (t.branch and not p.can_branch(self.world, eid, t.branch)):
            return False
        dying = getattr(ev, "actor", None) == eid and not alive(self.world, eid)
        if not dying and not self.encounter.can_spend(
            eid, p.action_of(t.branch), ignoring=_shrugging(ev, eid)
        ):
            return False
        # **`ignoring=` here too, and leaving it off was the bug.**
        # `_shrugging` was threaded into `can_spend` two lines up and
        # into nothing else, so a row printed *"immediate interrupt:
        # when you are stunned"* passed the budget gate it was written
        # for and was then refused by `usable` with "cannot act" --
        # which is the same condition, read a second time without the
        # waiver. `usable` has taken `ignoring` all along.
        ok, _why = usable(
            self.world, eid, p, dying=dying,
            ignoring=_shrugging(ev, eid),
        )
        return ok

    def _ask(self, eid: int, ref: str, ev: Event, branch: int = 0,
             wasted: bool = False) -> None:
        """Offer one power, and use it if it is taken.

        The offer is a real choice -- a printed trigger is permission, not an
        obligation, and several are worth declining to keep the immediate
        action for something better later in the round. With no decider
        installed the first option wins, so taking it comes first: a declared
        reaction that never fired would be the harder bug to see.
        """
        from . import foresee
        from .dsl import get, use

        p = get(ref)
        if p is None:
            return
        # Each clause substitution registered against this row is another
        # way of taking it, so it joins the offer the dispatcher already
        # makes rather than becoming a second question. A triggered row
        # never reaches the turn menu, so this is the only place its
        # variants can be shown -- without this the registration would be
        # a modifier nothing consults, which is this component's
        # commonest bug and the one four feats here would have had.
        #
        # The printed card stays first, because the note above still
        # holds: with no decider installed the first option wins, and
        # that must be the row as printed rather than whichever feat
        # happened to register.
        options = [ref, *(f"{ref}#{n}" for n in _substituted(self.world, eid, ref)), ""]
        # Comma-joined rather than " or "-joined: an author writing the
        # second fragment naturally ("or knocked prone") would otherwise get
        # "or or" on the card.
        printed = ", ".join(t.text for t in p.triggers if t.text)
        # No comes first when a yes would throw a success away. A person is
        # still asked, since the card allows it. #2128.
        if wasted:
            options = ["", *options[:-1]]
        # Put back, not cleared: one question can come inside another.
        before = self.world.asking
        self.world.asking = Asking(
            ref, ev, wasted=wasted, branch=branch,
            turns=None if self.world.decider is None or not foresee.may_turn(ref)
            else foresee.turns(self.world, eid, ref, ev, branch=branch,
                                targets=self._at(p, eid, ev)))
        try:
            taken = self.world.decide(eid, "trigger", options, printed)
        finally:
            self.world.asking = before
        if not taken or taken.split("#")[0] != ref:
            return
        variant = int(taken.split("#")[1]) if "#" in taken else 0
        dying = getattr(ev, "actor", None) == eid and not alive(self.world, eid)
        # **`action_of(branch)`, not `p.action`.** `_answers` CHECKS
        # affordability against the trigger's own branch and this SPENT the
        # base line's cost, so a row printing a second way of being used --
        # `p16497`'s no-action Special beside a minor-action Effect -- was
        # offered correctly and then charged a minor it did not have, and
        # `spend` refused it here. The same check-here-spend-there
        # asymmetry as the `_shrugging` threading two commits ago, in the
        # same function.
        if not dying and not self.encounter.spend(
            eid, p.action_of(branch), ignoring=_shrugging(ev, eid)
        ):
            return

        # `use` adds the pair itself, so nothing is added here -- doing both
        # would have the inner check refuse every triggered row.
        # **`ignoring=` on the way in, which is the fourth and last site.**
        # `_shrugging` is plumbed through `can_act`, `can_react`,
        # `can_spend`, `usable` and `use` -- every gate takes it -- and the
        # dispatcher passed it at **one** of the four places it asks. So a
        # row printed *"immediate interrupt: when you are stunned"* cleared
        # the budget gate, cleared `usable` once that was threaded, and was
        # then refused a third time inside `use`, which re-checks. Each
        # refusal was the same condition read again without the waiver.
        was = lost.before(self.world, ev, p.action_of(branch))
        use(self.world, eid, ref, targets=self._at(p, eid, ev), trigger=ev,
            variant=variant, ignoring=_shrugging(ev, eid), branch=branch)
        lost.after(self.world, ev, was)

    def _at(self, p, eid: int, ev: Event) -> list[int] | None:  # noqa: ANN001
        """Who a triggered row is aimed at: whoever the event was about.

        "Make a basic attack against **the enemy**" means the one that just
        swung, and the dispatcher used to pass no targets at all -- so
        `_auto_targets` chose, and a reaction to being attacked shot back at
        whichever enemy happened to be nearest. It shot the wrong one
        whenever two were in reach.

        Only for a row that takes a single creature. A burst picks its own
        targets and a self-buff has none, and neither wants overriding.

        **Which creature depends on the side.** For an enemy row it is
        whoever swung; for an ally row it is whoever it happened *to* --
        "an ally is hit: you take the damage instead" means that ally, and
        this used to handle the enemy case only, so such a row was aimed at
        the nearest ally rather than the hurt one. Silently, and only
        wrong when more than one ally was in range.

        **And when you are the one who swung, it is whoever you hit.** The
        third variant of the same mistake, and the commonest shape in the
        magic item corpus: "when you hit an enemy with this weapon, use
        this power on it" answers your *own* `Hit`, so the attacker is
        you -- the old code found `who == eid`, gave up, and let
        `_auto_targets` pick whichever enemy was nearest. The row applied
        its condition to a creature you had not touched, silently, and
        only when more than one enemy was in reach.
        """
        from .dsl import candidates

        side = p.target.side
        if p.target.everyone or p.target.count != 1:
            return None
        if side == "enemy":
            who = getattr(ev, "attacker", None) or getattr(ev, "actor", None)
            if who == eid:
                who = getattr(ev, "target", None)
        elif side in ("ally", "any", "other"):
            who = getattr(ev, "target", None) or getattr(ev, "actor", None)
        else:
            return None
        if who is None or who == eid:
            return None
        return [who] if who in candidates(self.world, eid, p) else None


# -- the predicates rows actually want --------------------------------------
#
# Written once here rather than as a lambda in every row: "when you are hit"
# is the same sentence in forty places, and forty hand-written versions is
# forty chances to read the wrong field off the event.


def targets_me(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "target", None) == me


def by_me(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "attacker", getattr(ev, "source", None)) == me


# An answer to a hit waits until the hit is finished (`settle`), and by then the damage is
# done and the push made. So what the card says of the moment of the hit is asked here, in
# the trigger, and not in the row's body. #2493.


def _struck(ev: Event) -> int:
    """Whom a blow was at, or who went down."""
    return getattr(ev, "target", None) or getattr(ev, "actor", None) or 0


def _other(me: int, ev: Event) -> int | None:
    """The other party to an attack: whom I attacked, or who attacked me."""
    struck = getattr(ev, "target", None)
    return getattr(ev, "attacker", None) if struck == me else struck


def struck_bloodied(world: World, me: int, ev: Event) -> bool:
    """"You hit a **bloodied** enemy"."""
    struck = getattr(ev, "target", None)
    return struck is not None and bloodied(world, struck)


def struck_unbloodied(world: World, me: int, ev: Event) -> bool:
    """"You hit an **unbloodied** enemy": also when this very blow bloodies it."""
    return not struck_bloodied(world, me, ev)


def beside_me(world: World, me: int, ev: Event) -> bool:
    """"You hit an **adjacent** enemy", or an adjacent enemy hits you."""
    other = _other(me, ev)
    return other is not None and adjacent(world, me, other)


def unseen_by_it(world: World, me: int, ev: Event) -> bool:
    """"You hit an enemy you are **hidden** from": the attack then gives you away."""
    struck = getattr(ev, "target", None)
    return struck is not None and struck in hidden_from(world, me)


def under_my(ref: str) -> Callable[[World, int, Event], bool]:
    """"While you are under the effect of your <ref>"."""

    def check(world: World, me: int, ev: Event) -> bool:
        return any(one.source == me and ref in one.label for one in world.effects.of(me))

    return check


def by_action_point(world: World, me: int, ev: Event) -> bool:
    """Was the attack this event is about bought with an action point?

    `resolve.attack` rides the flag on all four attack events, the way it
    does `charge`, so "you spend an action point to make an attack and
    miss" is one `both(by_me, by_action_point)` on `Miss`.
    """
    return bool(getattr(ev, "action_point", False))


def by_power(ref: str) -> Callable[[World, int, Any], bool]:
    """A use of one named row, by the creature being asked.

    `"Recharge when the m4210 uses m4210a3"` is 17 monster rows, and the
    pattern is older than that: `items/implement_b.py` and
    `items/implement_d.py` each grew a private `_used_by_me(ref)` doing
    exactly this. It belongs beside `about_me` and `targets_me` rather than a
    third time in `monsters/`.

    Reads `actor`, so it is false on any event that names its subject
    something else -- the same trap `about_me`'s note describes.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        return getattr(ev, "actor", None) == me and getattr(ev, "power", "") == ref

    return check


def after_short_rest() -> Callable[[World, int, Any], bool]:
    """This creature's own short rest.

    `ShortRested` is emitted once per creature, so the predicate is a
    self-check: a party of five rests and each row answers for its own
    holder rather than five times over.
    """
    def ok(world: World, eid: int, ev: Any) -> bool:
        return getattr(ev, "actor", None) == eid

    return ok


def after_extended_rest() -> Callable[[World, int, Any], bool]:
    """This creature's own long rest. The sibling of `after_short_rest`."""
    def ok(world: World, eid: int, ev: Any) -> bool:
        return getattr(ev, "actor", None) == eid

    return ok


def rerolled_by(ref: str, *, roll: str = "") -> Callable[[World, int, Any], bool]:
    """A `Rerolled` bought by this row, optionally of one kind of roll.

    The riders on a reroll all narrow on *which* row granted it -- "the
    reroll your racial power forces", never "any reroll" -- so a bare watch
    on `Rerolled` would pay a feat keyed to one racial power out on a magic
    weapon's reroll as well. #496.

    `roll` narrows further, because a penalty on a rerolled attack must not
    land on a rerolled saving throw.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        if getattr(ev, "by", None) != ref:
            return False
        if roll and getattr(ev, "roll", "") != roll:
            return False
        return getattr(ev, "actor", None) == me

    return check


def after_reroll_by(ref: str) -> Callable[[World, int, Any], bool]:
    """A settled `Hit` or `Miss` whose attack this row rolled again.

    The other half of `rerolled_by`, and the one most of the eighteen rows
    want: "a damage bonus when the reroll lands on your sworn enemy",
    "combat advantage when the forced second roll misses". Those hang on the
    **outcome**, not on the moment the die was thrown, so they read
    `AttackResult.rerolled_by` off the settled event rather than watching
    `Rerolled`.

    Reads `attacker`, not `actor`: `Hit` and `Miss` have no `actor`, and
    reading one that is not there is this component's documented way of
    being silently false.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        result = getattr(ev, "result", None)
        if result is None or ref not in getattr(result, "rerolled_by", ()):
            return False
        return getattr(ev, "attacker", None) == me

    return check


def after_forced_reroll(ref: str) -> Callable[[World, int, Any], bool]:
    """A settled outcome of an attack **against me** that I made be rolled
    again.

    `after_reroll_by`'s mirror, and both are needed because the two racial
    powers this family rides on point opposite ways: one rerolls your own
    attack, the other makes the creature hitting you roll again. So on the
    settled `Hit` or `Miss` the feat holder is the `attacker` in one case and
    the `target` in the other, and a single predicate reading `attacker`
    would be silently false for every row of the second shape -- five of the
    eighteen. #496.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        result = getattr(ev, "result", None)
        if result is None or ref not in getattr(result, "rerolled_by", ()):
            return False
        return getattr(ev, "target", None) == me

    return check


def took_back(ref: str) -> Callable[[World, int, Any], bool]:
    """I picked up an object **my own** `ref` put on the floor.

    *"Recharge this power by picking them up"* -- `m4620a2`'s shackles
    and `m6606a1`'s net, the two rows that print it. The predicate reads
    `ObjectTaken.from_power` rather than its `ref`: the event's `ref` is
    the object's own identity, and `from_power` is the row that dropped
    it, which is what the printed sentence means by *"them"*.

    **`actor` and not `by`**, because an `ObjectTaken` carries only the
    creature that took the thing. `actions.take_object` already refuses
    anybody but the placer, so by the time this is asked the two are the
    same creature -- and asserting it here as well would read as a
    second gate rather than as the one it is.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        return (getattr(ev, "actor", None) == me
                and getattr(ev, "from_power", "") == ref)

    return check


def hit_with(ref: str) -> Callable[[World, int, Any], bool]:
    """A **hit** landed with one named row, by the creature being asked.

    Not a spelling of `by_power`, and the difference is the kind that goes
    silently false: `Hit` names the swinger `attacker` where `PowerUsed`
    names it `actor`, so `by_power` on a `Hit` reads a field that is not
    there and is never true. Same trap `about_me`'s note describes, which is
    why these are two functions and not one with a `getattr` fallback -- a
    default would hide the mistake instead of making it impossible.

    "Recharge when the m2243 hits with m2243a2" is the printed shape, and it
    is a different sentence from "when it uses" -- a miss does not recharge
    it.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        return getattr(ev, "attacker", None) == me and getattr(ev, "power", "") == ref

    return check


def summon_dropped(ref: str) -> Callable[[World, int, Any], bool]:
    """One of **my own** summoned creatures of that kind went down.

    *"Recharges when one of the m4167's vaporous spirits is reduced to 0 hit
    points"* is the printed shape. Three questions in one, and leaving any
    of them out makes it wrong rather than narrow:

    * the creature that dropped is a `Companion`, not an ordinary monster;
    * its `ref` is the named kind, so a dragon with two sorts of summon is
      not recharged by the wrong one;
    * its `owner` is the creature being asked, so an identical dragon on
      the other side of the board does not recharge this one's breath.

    Reads `ev.actor`, which on `Dropped` is the creature that fell --
    `ev.source` is whoever struck the blow, and reading that instead would
    recharge the row when the *killer* happened to be a summon of mine.
    `about_me`'s note is the same trap one field over.

    Beside `by_power` and `hit_with` rather than private to `monsters/`, for
    the reason `by_power`'s own note gives about being written three times.
    """
    from .components import Companion

    def check(world: World, me: int, ev: Any) -> bool:
        who = getattr(ev, "actor", None)
        if who is None:
            return False
        pet = world.get(who, Companion)
        return pet is not None and pet.ref == ref and pet.owner == me

    return check


def familiar_dropped(world: World, me: int, ev: Any) -> bool:
    """**My** familiar went down.

    `summon_dropped` beside this asks the same question keyed on the
    creature's `ref`, because its cards name a kind of summon -- "one of the
    m4167's vaporous spirits". A familiar is named by `Companion.kind`
    instead and has no ref of its own to match, so the two cannot share.

    Reads `ev.actor`, which on `Dropped` is the creature that fell;
    `ev.source` is whoever struck the blow, and reading that would fire this
    whenever the *killer* happened to be my familiar. `summon_dropped`'s own
    note is the same trap one field over, and it is the mistake this file
    has made before.
    """
    from .components import Companion

    who = getattr(ev, "actor", None)
    if who is None:
        return False
    pet = world.get(who, Companion)
    return pet is not None and pet.kind == "familiar" and pet.owner == me


def about_me(world: World, me: int, ev: Event) -> bool:
    """Reads `ev.actor`, and **only** `ev.actor`.

    Several events name their subject `target` instead -- `ConditionApplied`
    is the common one -- and on those this is silently false, which looks
    exactly like a trigger that never happens. Use `targets_me` there.
    """
    return getattr(ev, "actor", None) == me


def felled_by_enemy(world: World, me: int, ev: Event) -> bool:
    """"An enemy reduces you to 0 hit points": not a friend, and not your own fire. #2732."""
    from .query import team

    who = getattr(ev, "source", None)
    return about_me(world, me, ev) and who is not None and team(world, who) is not team(
        world, me)


def felled_by_enemy_attack(world: World, me: int, ev: Event) -> bool:
    """"An enemy reduces you to 0 hit points **with an attack**": ongoing damage is none."""
    return felled_by_enemy(world, me, ev) and bool(getattr(ev, "attacked", False))


def not_me(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "actor", getattr(ev, "attacker", None)) != me


def ally_within(squares: int) -> Callable[[World, int, Event], bool]:
    """An ally -- not you -- within range of whoever the event is about."""
    from .query import distance_between, team

    def check(world: World, me: int, ev: Event) -> bool:
        # The creature the event is *about*. On an attack that is the one
        # swinging, not the one being swung at -- `Hit`, `Miss` and
        # `AttackDeclared` have no `actor`, so falling through to `target`
        # measured the distance to the creature that was missed and called
        # it an ally missing. Silently wrong, and `enemy_within` has had
        # the right fallback all along.
        who = getattr(ev, "actor", None)
        if who is None:
            who = getattr(ev, "attacker", getattr(ev, "target", None))
        if who is None or who == me:
            return False
        if team(world, who) is not team(world, me):
            return False
        return distance_between(world, me, who) <= squares

    return check


def _against(world: World, me: int, who: int | None) -> bool:
    """Is this an enemy of mine? Terrain and a trap have no side, and are nobody's. #2071."""
    from .query import team

    side = None if who is None else team(world, who)
    return side is not None and side is not team(world, me)


def enemy_within(squares: int) -> Callable[[World, int, Event], bool]:
    from .query import distance_between

    def check(world: World, me: int, ev: Event) -> bool:
        who = getattr(ev, "actor", getattr(ev, "attacker", None))
        return (who is not None and _against(world, me, who)
                and distance_between(world, me, who) <= squares)

    return check


def _power_of(ev: Event):  # noqa: ANN202
    """Which row caused this, whichever field the event keeps it in.

    An attack event spells it `power`; a damage event spells it `detail`.
    A trigger reading "damages you with a *melee* attack" watches the
    damage and so found nothing to look the reach up from.
    """
    from .dsl import get

    return get(getattr(ev, "power", "") or getattr(ev, "detail", "") or "")


def _attacker_of(ev: Event) -> int | None:
    """Who made the attack, whichever field the event keeps it in.

    The companion of `_power_of` and the same split: an attack event spells
    it `attacker` (`AttackRolled`, `Hit`, `Miss`), a damage or drop event
    spells it `source` (`DamageRolled`, `DamageApplied`, `Bloodied`,
    `Dropped`). `source` is nullable and is `None` for ongoing damage, a
    failed death save, and anything else with no attacker -- which the
    three readers below treat as "fall back to the print", the same answer
    they give when `_power_of` finds no row.

    **Needed because the reach is per-creature and the creature is not the
    subscriber.** `by_melee` and friends are handed `me`, which is whoever
    is *watching* -- usually the victim. Reading the reshape off `me` would
    be the wrong creature's and worse than reading the header. #898.
    """
    who = getattr(ev, "attacker", None)
    return who if who is not None else getattr(ev, "source", None)


def _reach_as_made(world: World, ev: Event, p: Any) -> Any:
    """The shape the attack was **made** with, not the one it prints.

    `dsl.reach_of`'s rule is that every reader holding a world and an actor
    comes through it, because a replacing reshape can change the `kind`
    itself -- `i2467p1` prints "its area changed to 1 square", so a card's
    printed `area_burst` is a `close_burst` in that creature's hands. #894
    fixed five sites in `dsl.py` on exactly this and these three were a
    sixth, seventh and eighth, in another module and so outside its sweep.

    Falls back to the print when the event names no attacker, which is the
    honest answer rather than a guess: with nobody to read a reshape off,
    the card is all there is.
    """
    from .dsl import reach_of

    who = _attacker_of(ev)
    branch = getattr(ev, "branch", 0)
    if who is None:
        return p.reach_of(branch)
    return reach_of(world, who, p, branch)


def by_melee(world: World, me: int, ev: Event) -> bool:
    """Was the attack that caused this a melee one?

    "Missed by a *melee* attack" is four rows, and the reach is on the power
    rather than the event. `resolve._is_ranged` already does this lookup for
    cover; this is the other half of the same question.
    """

    p = _power_of(ev)
    if p is None:
        return False
    return _reach_as_made(world, ev, p).kind in (
        "melee", "close_burst", "close_blast",
    )


def save_ends_on_me(world: World, me: int, ev: Event) -> bool:
    """An effect a save can end has just landed on me. Not every effect: my own traits
    arrive as effects too, and would spend the answer as the fight opens. #2740."""
    return getattr(ev, "target", -1) == me and bool(getattr(ev, "save_ends", False))


def by_area_or_close(world: World, me: int, ev: Event) -> bool:
    """"An area or a close attack", by the shape it was made with."""
    from .dsl import AREA_OR_CLOSE

    p = _power_of(ev)
    return p is not None and _reach_as_made(world, ev, p).kind in AREA_OR_CLOSE


def by_melee_only(world: World, me: int, ev: Event) -> bool:
    """Was it a **melee** attack, close attacks excluded?

    `by_melee` above answers "melee or close", which is the right question
    for the four rows that read it -- "missed by a melee attack" on a card
    that does not distinguish. Five other rows do distinguish: "you become
    bloodied from a **melee** attack", "an enemy adjacent to you bloodies
    you with a melee attack". A close burst is a *close* attack and not a
    melee one, so counting it would pay those rows out on a blast.

    Both exist rather than one being widened, because changing `by_melee`
    would silently narrow four written rows -- and whether *those* four
    should be strict is a question about their cards, not about this
    predicate. Worth asking one day; not answered here.

    Reads `ev.power` through `_power_of`, so it works on any event carrying
    the ref -- `Hit`, `Miss`, `Dropped`, and `Bloodied` since it gained one.
    `False` with no ref, which is right for ongoing damage.
    """
    p = _power_of(ev)
    if p is None:
        return False
    return _reach_as_made(world, ev, p).kind == "melee"


def by_ranged(world: World, me: int, ev: Event) -> bool:
    """Was it a **ranged or area** attack? "A ranged attack damages you."

    The only member of this family that had no docstring at all, which is
    some part of why it was the one nobody checked -- #898 found it and its
    two siblings reading the printed reach with a world in hand.

    `ranged` and `area_burst` together, because the printed clauses this
    serves name both and no card in the tier separates them. 56 rows carry
    it.
    """
    p = _power_of(ev)
    if p is None:
        return False
    return _reach_as_made(world, ev, p).kind in ("ranged", "area_burst")


def by_opportunity(world: World, me: int, ev: Event) -> bool:
    """Was this an opportunity attack? "When it makes one of those, ..."

    Reads the flag the attack now carries. Before that flag existed the
    question could not be asked at all, and rows printing it were left out.
    """
    return bool(getattr(ev, "opportunity", False))


def not_critical(world: World, me: int, ev: Event) -> bool:
    """The blow was **not** a critical hit. "...but not by a critical hit."

    Reads `Dropped.critical`, which could not be asked at all until #428 gave
    the event the field. Two level-2 rows print the clause and both fired on
    any drop.

    Defaults to `False` for the event rather than raising, so a drop that no
    attack caused -- ongoing damage, a failed death save -- reads as "not a
    critical", which is both true and the printed reading.
    """
    return not getattr(ev, "critical", False)


def by_somebody_adjacent(world: World, me: int, ev: Event) -> bool:
    """Is whoever swung standing next to me? "A creature *adjacent* to it ..."

    An opportunity attack is usually made from an adjacent square, which is
    why a card printing the word reads as saying nothing -- and why
    `m5583a4` dropped the clause and looked finished. **A reach weapon makes
    one from 2 or 3**, and 12 of 117 printed weapons have reach above 1, so
    against one of those the clause is the whole difference.

    Separate from `closed_on_me`, which asks who *moved*. This asks where
    the attacker stands at the moment of the swing, and it is the attacker
    rather than the target because `targets_me` already pins that end.
    """
    from .query import adjacent

    foe = getattr(ev, "attacker", getattr(ev, "source", None))
    return foe is not None and foe != me and adjacent(world, me, foe)


def about_somebody_adjacent(world: World, me: int, ev: Event) -> bool:
    """Is the creature this event is *about* standing next to me?

    "Recharges when an adjacent creature becomes bloodied" is three monster
    rows, and `by_somebody_adjacent` is the wrong half of the same question:
    that one reads `attacker`/`source` -- whoever **struck** -- where this
    reads `actor`, the creature the event happened *to*. On a `Bloodied`
    those are two different creatures and usually on opposite sides, so
    using the other one would recharge the row off the wrong body.

    Same `about_me` / `by_me` split, one square out.
    """
    from .query import adjacent

    who = getattr(ev, "actor", None)
    return who is not None and who != me and adjacent(world, me, who)


def closed_on_me(world: World, me: int, ev: Event) -> bool:
    """Somebody *else* moved into reach of me.

    "When an enemy moves adjacent to it" -- the creature's own approach does
    not count, and `AdjacencyGained` is emitted mirrored so both ends see
    it. Without asking who moved, a row of this shape fired on its own
    advance as readily as on the enemy's.
    """
    mover = getattr(ev, "mover", 0)
    return mover != 0 and mover != me and getattr(ev, "other", None) in (me, mover)


def left_me(world: World, me: int, ev: Event) -> bool:
    """Somebody *else* moved out of reach of me. `closed_on_me`'s partner.

    "When an enemy moves away from it" -- the creature's own retreat does not
    count, and `AdjacencyLost` is emitted mirrored so both ends see it.

    **This could not be written until `AdjacencyLost` carried `mover`** (#368),
    which is why six rows printing the clause fired on their own withdrawal as
    readily as on the enemy's. Same body as `closed_on_me` because the two
    events are now the same shape, which is the whole point of giving the lost
    half the field the gained half already had: "enters or leaves my reach" is
    one rule and wants one filter.
    """
    mover = getattr(ev, "mover", 0)
    return mover != 0 and mover != me and getattr(ev, "other", None) in (me, mover)


def by_charge(world: World, me: int, ev: Event) -> bool:
    """Was this a charge? "When the m200 charges, ..." """
    return bool(getattr(ev, "charge", False))


def can_be_charged(field: str = "attacker") -> Callable[[World, int, Any], bool]:
    """Could I charge that one now? "You charge the triggering enemy." #2389.

    Without it the row is spent and nothing happens. `field` is where the event has them.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        from .charge import chargeable

        who = getattr(ev, field, None)
        return who is not None and bool(chargeable(world, me, [who]))

    return check


def beside_or_charged(field: str = "attacker") -> Callable[[World, int, Any], bool]:
    """Beside me, or somebody I could charge: "a melee basic attack or a charge". #2389."""
    charge = can_be_charged(field)

    def check(world: World, me: int, ev: Any) -> bool:
        from .query import adjacent

        who = getattr(ev, field, None)
        return who is not None and (adjacent(world, me, who) or charge(world, me, ev))

    return check


def by_bull_rush(world: World, me: int, ev: Event) -> bool:
    """Was this a bull rush? "An enemy hits or misses you with a bull rush."

    Reads `as_`, which rides the outcome as a plain attribute and is the only
    thing naming the manoeuvre -- a bull rush is an action kind, so it carries
    no ref a trigger could name. `by_charge` beside it answers the sibling
    question off `ev.charge`, and two cards print the pair together.
    """
    return getattr(ev, "as_", "") == "bull_rush"


def granted_by_me(world: World, me: int, ev: Event) -> bool:
    """"When an ally makes an attack you granted." Whose doing was it?

    Reads the provenance `c.grant_attack`, `c.basic` and `c.charge_at`
    now put on the use. Not `ev.actor`, which names the creature
    swinging -- the whole point of the question is that those are two
    different creatures.
    """
    return getattr(ev, "granted_by", -1) == me


def granted_via(*refs: str) -> Callable[[World, int, Event], bool]:
    """"The melee basic attack granted by <that row>."

    The ref, not the granter: a defender's punishment grants the
    defender its own swing, so "granted by me" is true of half the
    fighter's turn and says nothing. Several refs because one printed
    feature is sometimes two rows.
    """

    def check(world: World, me: int, ev: Event) -> bool:
        return getattr(ev, "granted_via", "") in refs

    return check


def leaves_me_out(world: World, me: int, ev: Event) -> bool:
    """Did this attack miss me out entirely?

    What a defender's mark actually asks. An attack is announced once per
    target, so `ev.target != me` only says *this announcement* was not aimed
    at me -- a burst that caught me still passed that test on every other
    target's row, and both marks punished an enemy for an attack that did
    include them. `among` carries the whole target list of the one power
    use, which is the only thing that can answer it.
    """
    return me not in getattr(ev, "among", (getattr(ev, "target", None),))


def enemy_target_within(squares: int) -> Callable[[World, int, Event], bool]:
    """An enemy of mine, within range, was *on the receiving end* of this.

    "An enemy adjacent to it is hit" reads `ev.target`, where
    `enemy_within` reads the attacker and `ally_within` wants the same
    team. Neither says it, so a row needing it had to write its own.
    """
    from .query import distance_between, team

    def check(world: World, me: int, ev: Event) -> bool:
        who = getattr(ev, "target", None)
        if who is None or who == me:
            return False
        if team(world, who) is team(world, me):
            return False
        return distance_between(world, me, who) <= squares

    return check


def would_hit_me(world: World, me: int, ev: Event) -> bool:
    """This attack is aimed at me and, as things stand, lands.

    For an interrupt on `AttackRolled`: the die is down and the total is
    known, but the defence is read again once this window closes, so a row
    that raises one can still turn the blow aside. Reading `Hit` instead is
    too late -- by then the comparison has been made and the only thing left
    to change is the damage.
    """
    result = getattr(ev, "result", None)
    return getattr(ev, "target", None) == me and bool(result and result.hit)


def would_land(world: World, me: int, ev: Event) -> bool:
    """`would_hit_me` for a blow at anybody: this roll hits, as things stand. #2693."""
    return bool((result := getattr(ev, "result", None)) and result.hit)


def by_keyword(word: Keyword) -> Callable[[World, int, Event], bool]:
    """Was the attack that caused this of a given kind -- cold, fire, radiant?

    Read off the power in the registry, the same way `by_melee` reads its
    reach. "Whenever it takes cold damage" is a shape several monsters have
    and each was writing its own version of this.
    """

    def check(world: World, me: int, ev: Event) -> bool:

        from .dsl import keywords_of

        p = _power_of(ev)
        return p is not None and word in keywords_of(world, me, p)

    return check


def hits_me(world: World, me: int, ev: Event) -> bool:
    """An enemy hit me, at whatever range.

    `enemy_within(n)` forces a distance the printed line does not name, and
    "an enemy hits it" names none.
    """
    return (getattr(ev, "target", None) == me
            and _against(world, me, getattr(ev, "attacker", None)))


def cursed_by_me(world: World, me: int, ev: Event) -> bool:
    """Is whoever this event is about under my curse?

    Three warlock pact boons pay out when a cursed enemy drops, and the
    curse is a relation rather than anything on the event.
    """
    from .types import Relation

    who = getattr(ev, "actor", getattr(ev, "target", None))
    return who is not None and world.relations.holds(Relation.CURSED_BY, me, who)


def my_check(*skills: str) -> Callable[[World, int, Event], bool]:
    """"You make a Stealth check" -- a `SkillCheck` of yours, by name.

    Nine rows open this way and each was writing the same two `getattr`s.
    Naming no skill means any of them.
    """
    wanted = frozenset(s.lower() for s in skills)

    def check(world: World, me: int, ev: Event) -> bool:
        if getattr(ev, "actor", None) != me:
            return False
        return not wanted or getattr(ev, "skill", "") in wanted

    return check


def _only_adds(row: Any) -> int | None:
    """The most a row adds to a roll already made, or None if it does anything else."""
    code = getattr(getattr(row, "body", None), "__code__", None)
    if code is None or "boost_roll" not in code.co_names or not (
            set(code.co_names) <= {"boost_roll", "roll"}):
        return None
    most = 0
    for said in code.co_consts:
        if isinstance(said, int):
            most += max(0, said)
        elif isinstance(said, str) and (dice := re.fullmatch(r"(\d+)d(\d+)", said)):
            most += int(dice[1]) * int(dice[2])
        elif isinstance(said, CodeType):
            return None
    return most or None


def _wasted(world: World, eid: int, ref: str, ev: Event, window: Window) -> bool:
    """Would this row roll again what its own side has already made? #2128.

    Or add to an attack or a save, where the most it can add changes nothing. #2268.

    A check with no number to beat is never one: a better roll there still
    pays. Before the roll settles, `success` is not known yet, so the total
    is worked out as `skills.check` is about to.

    Nor is an attack where the better roll is kept, which can still turn a
    hit into a critical. An attack on this very creature is not its side's,
    whoever swings. #2129.
    """
    from .dsl import get
    from .skills import SKILLS, modifier

    verb, who = {
        SkillCheck: ("reroll_check", "actor"),
        SavingThrow: ("reroll_save", "actor"),
        AttackRolled: ("reroll_attack", "attacker"),
        Miss: ("reroll_attack", "attacker"),
    }.get(type(ev), ("", ""))
    p = get(ref)
    code = getattr(p.body, "__code__", None) if p is not None else None
    adds = None if isinstance(ev, SkillCheck) else _only_adds(p)
    if not verb or code is None or (verb not in code.co_names and adds is None):
        return False
    mine, theirs = world.get(eid, Side), world.get(getattr(ev, who), Side)
    if mine is None or theirs is None or mine.team is not theirs.team:
        return False
    if adds is not None:
        if isinstance(ev, SavingThrow):
            return ev.saved or ev.natural + ev.bonus + adds < 10
        got = getattr(ev, "result", None)
        if got is None or getattr(ev, "target", None) == eid:
            return False
        short = got.target_defence - got.total
        return short <= 0 if got.hit else got.natural == 1 or short > adds
    if isinstance(ev, AttackRolled):
        return (ev.target != eid and "best" not in code.co_consts
                and bool(getattr(getattr(ev, "result", None), "hit", False)))
    if isinstance(ev, SavingThrow):
        return ev.saved
    if not isinstance(ev, SkillCheck) or ev.dc <= 0:
        return False
    if window is not Window.BEFORE:
        return ev.success
    return ev.skill in SKILLS and ev.dc <= ev.natural + ev.bonus + modifier(
        world, ev.actor, ev.skill, ev.target, ev.natural, ev.purpose)


def check_succeeded(world: World, me: int, ev: Event) -> bool:
    """Did the check this event announces beat its DC?

    **After-window only.** `skills.check` totals the modifiers and settles
    `success` inside the resolve callback, which runs once the interrupt
    window has closed -- so in `Window.BEFORE` this is False for every
    check there is, and a row declaring it there never fires.
    """
    return bool(getattr(ev, "success", False))


def check_failed(world: World, me: int, ev: Event) -> bool:
    """The other half of `check_succeeded`, and after-window only for the
    same reason -- before the roll is settled this is true of everything."""
    return not getattr(ev, "success", False)


def both(*checks: Callable[[World, int, Event], bool]) -> Callable[[World, int, Event], bool]:
    """All of these.

    **`parts` is here so `lint.py` can see inside.** `_dead_triggers` looks a
    predicate up by `__name__` to find which field it reads, and a closure is
    called `check` -- so every trigger built with a combinator was **silently
    skipped**, 505 of them across the tree. A level-7 wave wrote `about_me` on
    `Hit` eight times, which reads `ev.actor` on an event that has only
    `attacker` and `target`; lint caught the three bare ones and missed the five
    wrapped in here. One attribute makes all 505 checkable again.
    """

    def check(world: World, me: int, ev: Event) -> bool:
        return all(c(world, me, ev) for c in checks)

    check.parts = checks  # ty: ignore[missing-attribute]
    return check


def either(*checks: Callable[[World, int, Event], bool]) -> Callable[[World, int, Event], bool]:
    """Any one of these. "You **or** an ally" is a very common opener and
    only `both` existed, so every row saying it wrote its own."""

    def check(world: World, me: int, ev: Event) -> bool:
        return any(c(world, me, ev) for c in checks)

    check.parts = checks  # ty: ignore[missing-attribute]
    return check


def targets_my_side(world: World, me: int, ev: Event) -> bool:
    """This was aimed at me or at somebody on my side, at any range.

    `ally_within(n)` forces a radius the printed line usually does not name.
    """
    from .query import team

    who = getattr(ev, "target", None)
    return who is not None and team(world, who) is team(world, me)


def hits_my_companion(world: World, me: int, ev: Event) -> bool:
    """"An enemy hits your spirit companion."

    The companion is a target like anything else, so the event names *it*
    and every ready-made predicate asks about the caster -- which made this
    printed line silently false for every row that carries it.
    """
    from .components import Companion

    victim = getattr(ev, "target", None)
    if victim is None:
        return False
    mine = world.get(victim, Companion)
    if mine is None or mine.owner != me:
        return False
    return _against(world, me, getattr(ev, "attacker", getattr(ev, "source", None)))


def about_my_companion(world: World, me: int, ev: Event) -> bool:
    """Anything at all happening to your companion, whoever caused it."""
    from .components import Companion

    subject = getattr(ev, "target", getattr(ev, "actor", None))
    if subject is None:
        return False
    mine = world.get(subject, Companion)
    return mine is not None and mine.owner == me
