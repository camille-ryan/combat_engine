"""Initiative, the round loop, and the action economy.

The economy's two awkward limits are here because they are not per-turn:
an immediate action is once per **round**, and an opportunity action is once
per **other creature's turn**. Both are stamped with what they were spent on
rather than reset at any single boundary, which is the only way a creature
that takes an opportunity attack on the fighter's turn still has one
available on the wizard's.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .components import (
    Budget,
    Gear,
    Health,
    Initiative,
    Movement,
    Powers,
    Trap,
)
from .conditions import rules
from .durations import When, asked
from .events import (
    ActionSpent,
    ConditionApplied,
    Died,
    Event,
    InitiativeRolled,
    Moved,
    RoundEnd,
    RoundStart,
    SavingThrow,
    TurnEnd,
    TurnStart,
)
from .query import (
    active,
    alive,
    can_act,
    can_react,
    combatants,
    is_summoned,
    surge_value,
    team,
)
from .types import DOWNGRADES, ActionType, Condition, Keyword, Team, Usage

if TYPE_CHECKING:
    from .ecs import World


def arm_traits(world: World, eid: int) -> None:
    """Turn on one creature's traits. Needs no encounter, by design.

    **Lifted out of `Encounter.arm_traits_of` because a rest needs it.** A
    rest happens *between* encounters -- `scripts/fight.py` calls
    `short_rest(world)` and only then `encounter.start()` -- so at the
    moment a rest event fires there is no encounter, nothing has been armed,
    and a row whose printed effect happens during a rest had laid no
    watcher. #498 predicted this exactly: the event would be "correct,
    observable in the log, and reach no row", which is this component's
    commonest failure shape.

    It was not a prediction either. Three features and five feats were
    written against `events.ShortRested`, all of them audited green, and all
    of them dead in both of `fight.py`'s paths -- they fire only when a rest
    happens *inside* an encounter, which is the one place a rest does not
    happen. The audit board arms traits and then provokes, so it could not
    see it.

    Nothing in the loop ever needed the encounter: it reads `Powers` off the
    world and calls `dsl.use`. The method above is now a hop to this.
    """
    from .components import Powers
    from .dsl import get, use
    from .types import ActionType

    known = world.get(eid, Powers)
    if known is None:
        return
    # **Re-read, because arming can lengthen the list.** `Powers.all`
    # builds a fresh list, so a ref `c.grant_row` appended while this
    # loop was walking the old one was never armed -- and a feat whose
    # whole printed benefit is "you gain class feature X" is exactly
    # that shape, so it sat inert. Passes rather than an index, so the
    # first pass keeps the order it has always had and anything handed
    # over during it is armed after, which is the order it happens in.
    seen: set[str] = set()
    while True:
        fresh = [ref for ref in known.all if ref not in seen]
        if not fresh:
            break
        seen.update(fresh)
        for ref in fresh:
            p = get(ref)
            # A trait is simply *true*: no action and nothing to wait
            # for. A no-action row that declares a trigger is a
            # different thing -- it happens when its trigger does --
            # and arming it at the start would fire it once, out of
            # nowhere, and never again.
            if p is not None and p.action is ActionType.NONE and not p.triggers:
                before, world.arming = world.arming, eid
                try:
                    use(world, eid, ref, spend=True)
                finally:
                    world.arming = before
    # **The riders of a superior implement, once, after the passes.**
    # Outside the loop for `#1182`'s reason -- being inside meant every
    # pass after the first ran every body again -- and idempotent by label
    # besides, so a granted row re-running the passes cannot double them.
    # `f2624` is the feat that pays for them; `#1609` is the context key
    # that lets each one be gated on the implement actually used.
    from .equipment import superior_properties

    superior_properties(world, eid)
    # **Once, after the passes, and it used to be once per pass.** A
    # disease does not come from `Powers.all` -- it comes from
    # `Afflictions.contracted` -- so no grant can add one and there was
    # never anything for a second pass to find. Being inside the loop
    # meant every pass after the first ran every stage body again.
    #
    # Measured before the fix, planting a stage and counting the calls for
    # one entity on one board: **9 of 18** draws armed twice, across six
    # classes at level 5 over three seeds. It depends on the hand, because
    # the second pass exists only when something was granted during the
    # first, and 175 trait-shaped rows call `c.grant_row`. So a disease was
    # right for half the party and wrong for the other half, decided by
    # the draw.
    #
    # What it cost where the effect is not idempotent: `c.vulnerable` is a
    # running total in `Defences.vulnerable`, so two identical calls give
    # 10 where the page prints 5 -- `x5_66` laid 10 at stage 2 and 30 at
    # stage 3. `c.penalty` collapses by `Mod.label` and so hid it for every
    # row whose stages print defence penalties, which is most of them.
    #
    # The `once_per_board` guards in `diseases.lost_surges` and
    # `paragon_b._vulnerable` stay: the first is load-bearing for its own
    # reason (`story._wear` clamping), and a guard in 69 rows written
    # months apart was never the right place for this. #1182.
    arm_afflictions(world, eid)


def arm_afflictions(world: World, eid: int) -> None:
    """Turn on the stage effect of each disease this creature carries. #948.

    **The dispatcher `#948` step 3 was blocked on.** The track has worked
    for a while -- `Cast.contract` records a stage, `story.harvest` carries
    it onto a `Sheet`, `story.affliction.tick` moves it at an extended rest
    -- and nothing ever read a stage back to *apply* what it does. So the 69
    disease rows had no caller, and writing them first would have produced
    the drawable-and-inert shape that issue twice refused to ship.

    A disease's ref **is** the row's ref, so there is no lookup table and no
    second naming: `x5_11` at stage 2 runs `x5_11`'s body, which asks
    `c.stage` and branches. One row per disease, because that is how the
    page prints them -- a single card with a paragraph per stage.

    `board=True`, because the creature does not *know* the row. `dsl.usable`
    refuses a ref absent from `Powers.all` unless told the row belongs to
    the board rather than the hand, which is the arrangement terrain powers
    already use (`#1127`). A disease is the same shape: something happening
    *to* a creature rather than a card it holds.

    `spend=False`, because a disease is not a resource with uses. Spending
    would mark it used on the first arming and leave `Powers.used` carrying
    a ref nobody has.

    **Stage 0 is cured and arms nothing.** `affliction.tick` deletes a ref
    that reaches 0, so this is belt-and-braces against a sheet written by
    hand -- but it is the difference between "no disease" and "a disease
    whose stage-0 paragraph says the target recovers", and every page prints
    that paragraph.

    ## The lifetime is re-arming, not a new `When`

    `#948` asks for "a rest-length lifetime" and the honest answer is that
    one is not needed. A `World` does not outlive its fight, and this runs
    at the start of each one off state the `Sheet` carries -- so an effect
    laid `until=When.ENCOUNTER` is re-laid next fight and expires when the
    disease is cured, which is what a rest-length lifetime would have
    bought. The same reasoning `arm_traits` above rests on.

    **What that asks of an author, and it is the one trap here:** a stage
    body must lay a *standing* effect, never charge a one-time cost. "While
    affected by stage 1, the target loses a healing surge" is a reduction
    that holds while diseased -- re-arming a `c.surge()` spend instead would
    take a surge per fight, which no page says. Said here because the rows
    are delegable and this is the sentence their brief has to carry.
    """
    from .components import Afflictions
    from .dsl import get, use

    got = world.get(eid, Afflictions)
    if got is None or not got.contracted:
        return
    # Sorted, so two diseases on one creature arm in a stable order and a
    # fixture cannot depend on dict insertion.
    for ref, stage in sorted(got.contracted.items()):
        if stage <= 0 or get(ref) is None:
            continue
        use(world, eid, ref, spend=False, board=True)


@dataclass
class _AtCount:
    """An act at a count that is nobody's turn, and the last round it was played."""

    eid: int
    at: int
    act: Callable[[], None]
    round: int = 0


def death_save(world: World, eid: int) -> bool:
    """One death saving throw, and what comes of it: at the end of a dying creature's turn,
    or when a card makes it. Did it save? #2737."""
    health = world.need(eid, Health)
    roll = world.rng.d20()
    # **`bonus=0` was written straight in**, so `c.bonus("save", ...)`
    # was unreadable here while `Effects.roll_saves` has always read
    # it -- a death save was the one throw in the game no modifier
    # could reach, and it is the one most rows print a bonus to. Four
    # rows across three feat files were laying one into the void.
    #
    # `against="death"` goes into the context as the label, so
    # "a +2 bonus to death saving throws" is a gate rather than a
    # blanket save bonus.
    from .components import Mods

    mods = world.get(eid, Mods)
    ctx = (
        # **`when_` is `"end"` here because the EVENT already says so**,
        # and the two disagreeing about one throw is the bug this
        # closes. `SavingThrow.when_` defaults to `"end"`, so a watcher
        # has always seen a death save as an end-of-turn throw -- which
        # is right, print makes it one -- while this context omitted the
        # key, so a *modifier* gated on "a saving throw made at the end
        # of your turn" read False on the same throw a trigger read
        # True. `granted_via`/`granted_by`/`effect` are the honest
        # nothings: a death save is nobody's grant and against no
        # effect. #1391.
        {"actor": eid, "label": "death", "conditions": frozenset(),
         "ongoing": False, "dtype": None, "dtypes": (),
         "keywords": frozenset(), "effect": None, "when_": "end",
         "granted_via": "", "granted_by": -1}
    )
    bonus = mods.total("save", ctx) if mods is not None and mods.items else 0
    saved = roll.total + bonus >= 10
    rolled = world.bus.emit(
        asked(SavingThrow(
            actor=eid, against="death", natural=roll.total,
            bonus=bonus, saved=saved,
        ), ctx)
    )
    saved = rolled.saved
    if saved:
        if roll.total == 20:
            world.heal(eid, eid, surge_value(world, eid))
        return True
    health.failures += 1
    # `Health.dies_at_failures`, not a literal 3: one card moves the
    # threshold to 2 for an encounter, and this is the read that kills.
    if health.failures >= health.dies_at_failures:
        from .resolve import _die

        _die(world, eid)
    return False


def _acts(world: World, eid: int) -> bool:
    """Is this slot a turn, or a dead creature's ghost?

    **`alive` was the real gate on #956, not `Side`.** It reads
    `health is not None and hp > dying_at`, so an entity with no `Health`
    answers False -- and a trap put into the order would therefore have held
    a place and been `_ghost`ed every round, taking a slot and never acting.
    That is a quieter failure than a crash and it is what reading the code
    found rather than reasoning about components.

    A trap is live while it is on the board. It has no hit points to lose,
    so there is nothing else for "acts" to mean; `#955` is where being
    attackable is decided and it is a different question.

    Everything else is unchanged: a creature still has to be above its dying
    line, which is the whole of what this gate meant before. #956.
    """
    if world.get(eid, Trap) is not None:
        return True
    return alive(world, eid)


def _extra_immediates(world: World, eid: int) -> int:
    """Immediate actions between its turns beyond the one everybody has. #2670."""
    from .components import Mods

    mods = world.get(eid, Mods)
    return mods.total("immediate_actions", {}) if mods is not None else 0


class Encounter:
    """One fight. Owns the clock; owns nothing else."""

    def __init__(self, world: World) -> None:
        self.world = world
        world.encounter = self
        self.order: list[int] = []
        self.index = 0
        #: What somebody does at a count of its own, outside its turn. `acts_at`. #2738.
        self.counts: list[_AtCount] = []
        #: Who came into the order beside whom, so the next comes after them.
        self.came_beside: dict[int, int] = {}
        #: The count being played now, 0 for none. `_turn_stamp`.
        self._at_count = 0
        self.started = False
        self.finished = False
        #: How many actions are under way, one inside another. `actions.perform`.
        self.acting = 0
        #: Whether round 1 is a surprise round. See `start`.
        self._surprise = False
        world.bus.on(TurnEnd, self._death_saves)
        # **The printed in-fight suffocation check**, a sibling of the death
        # saves above and subscribed the same way. `#1115`. It owes nothing
        # on a dry board -- `suffocation.owed` reads `world.terrain`, which
        # only a module sets (`#1083`) -- so every arcade board and every
        # `replay` fixture is untouched by construction rather than by a
        # flag somebody has to remember.
        world.bus.on(TurnEnd, self._suffocation)
        world.bus.on(Died, self._on_death)
        # **The two printed releases of a grab that nothing performed.**
        # `#1595`, and the page is PHB (Deluxe) pdf 290:
        #
        # > If you are affected by a condition that prevents you from
        # > taking opportunity actions (such as dazed, stunned,
        # > surprised, or unconscious), you immediately let go of a
        # > grabbed enemy. If you move away from the creature you're
        # > grabbing, you let go and the grab ends.
        #
        # The free action was already built -- `actions.release_grab` --
        # and `escape.attempt` is the victim's escape. These two are the
        # grabber's own, and a grab that never ended this way looked
        # exactly like a victim who had not escaped yet, which is a legal
        # state.
        #
        # Subscribed here beside the death saves and the suffocation
        # check for the same reason: they are standing printed rules
        # rather than anything a row asks for, and they owe nothing on a
        # board where nobody grabs.
        world.bus.on(ConditionApplied, self._grab_lost_to_a_condition)
        world.bus.on(Moved, self._grab_lost_to_distance)
        from .triggers import Triggers

        #: Offers a row when its printed trigger happens. Armed at `start`,
        #: because it walks the initiative order to decide who may answer.
        self.triggers = Triggers(world, self)

    # -- the clock -----------------------------------------------------------

    def start(self, surprised: Iterable[int] = ()) -> None:
        """Begin the fight. `surprised` is whoever did not see it coming.

        **There was no surprise round at all**, which is why a rogue could
        never open a fight with a sneak attack -- and why eight content
        rows that read `Condition.SURPRISED` were permanently false.
        Every occurrence of it in the tree was a reader or a cure; nothing
        anywhere applied it.

        The condition already says what being surprised means -- grants
        combat advantage, cannot act, no reactions -- so the round falls
        out of applying it: the surprised take their turn and can do
        nothing with it, and it lifts when the round does.
        """
        # Armed *before* the rolls, so a row triggered on `InitiativeRolled`
        # can hear the opening ones. Arming after meant the only initiative
        # rolls a row could ever answer were rerolls, which is not what any
        # printed line says.
        from .falling import set_on_floor

        # The rest is over the moment the fight starts -- see
        # `World.resting`, which `short_rest` opens.
        self.world.resting = ""
        self.triggers.arm()
        self._refresh_pools()
        for eid in self.world.entities:
            set_on_floor(self.world, eid)       # the map may be drawn after they came
        self.order = self._roll_initiative()
        self._arm_traits()
        self.started = True
        self.world.round = 1
        self.index = 0
        for eid in surprised:
            self.world.effects.apply(
                eid, eid, When.ENCOUNTER, label="surprised",
                conditions=[Condition.SURPRISED],
            )
        self._surprise = bool(surprised)
        self.world.bus.emit(RoundStart(round=1))
        # Whoever joined just now and goes first moved the cursor on, as though a turn
        # were under way, and the creature it moved to then lost its first turn. #2251.
        self.index = 0
        self._play_counts(self.order[0])
        self._begin(self.order[self.index])

    def _end_surprise(self) -> None:
        """The surprise round is over; everybody is in the fight now."""
        if not self._surprise:
            return
        self._surprise = False
        for eff in list(self.world.effects.live.values()):
            if eff.label == "surprised":
                self.world.effects.end(eff, "the surprise round is over")

    def _refresh_pools(self) -> None:
        """Power points come back and the action-point limit resets.

        Both are per-encounter and both would otherwise only ever be right
        for the first fight of a session.
        """
        from .components import ActionPoints, PowerPoints

        for _, pool in self.world.each(PowerPoints):
            pool.refresh()
        for _, points in self.world.each(ActionPoints):
            points.refresh()

    def _arm_traits(self) -> None:
        """Turn on everything that is simply *true* of a creature.

        A trait -- `action=NONE` -- is not something anybody does. A rogue's
        extra damage, a fighter's answer to being ignored, a monster's aura:
        they are in force from the moment the fight starts and no turn is
        spent on them.

        Until this existed a trait was an action like any other, and the
        policy re-took it every turn it had a spare moment. Seven rounds in,
        the rogue had armed its extra damage seventy-one times -- seventy-one
        separate watchers, each with its own once-a-round latch, each paying
        out. Arming once, here, is both the rule and the fix.
        """

        # A copy of the order: a trait may splice into it -- `c.extra_turn`
        # during arming is how several solos work -- and inserting at or
        # before the cursor made the loop revisit a creature. Harmless only
        # because an encounter-usage trait is refused the second time.
        for eid in list(self.order):
            self.arm_traits_of(eid)
        self._resume_carried()

    def _resume_carried(self) -> None:
        """Re-hang the watches over state a row carried into this fight.

        A `c.watch` dies with its duration and its closure dies with the
        `World`, so a printed effect that outlives the encounter -- not the
        encounter's *longest* duration, but genuinely past it -- cannot be
        held by a watch alone. `p14141` is the case: three recorded d20
        results that end on an **extended rest**.

        So the state lives in `Powers.kept_rolls` (mirrored to
        `story.Sheet`) and `Power.resume` re-arms over it.

        **Keyed on who carries the state, not on who knows the row.**
        `p14141` records its results on an **ally**, who does not own the
        card -- so walking `powers.known` would find nobody. This walks the
        store.

        Called from `_arm_traits` rather than beside it so the ordering is
        stated once: traits are in force first, then anything carried over,
        and both before the first turn.
        """
        from .components import Powers
        from .dsl import get

        for eid in list(self.order):
            known = self.world.get(eid, Powers)
            if known is None or not known.kept_rolls:
                continue
            for ref, left in sorted(known.kept_rolls.items()):
                if not left:
                    continue
                row = get(ref)
                if row is None or row.resume is None:
                    continue
                from .cast import Cast

                row.resume(Cast(world=self.world, me=eid, ref=ref))

    def arm_traits_of(self, eid: int) -> None:
        """Turn on one creature's traits.

        Split out because `join` needs it: a creature that arrives mid-fight
        went into the order with every `action=NONE` row silently unarmed,
        so a summoned monster had no aura, no regeneration and none of the
        things that are simply true of it. Every summon in the tree was
        quietly weaker than its stat block.

        A thin hop to `arm_traits` below, which took the loop out of this
        class because **a rest needs it and has no encounter**. See there.
        """
        arm_traits(self.world, eid)

    def _roll_initiative(self) -> list[int]:
        """Everybody rolls, then the rolls are announced, then they are read.

        Three beats rather than one, because "you and each ally gain +5 to
        your initiative check" answers *one* creature's roll and reaches for
        everybody's. Announcing each roll as it was made meant half the
        party had not rolled yet, so the bonus landed on a number that was
        then overwritten -- and the half that had rolled were already in the
        sort, which was built from a local copy. The row read as working and
        moved nobody.
        """
        from .query import level_term, turn_takers

        # **The roster, not the win condition.** `over` and `winner` below
        # go on asking `combatants`, deliberately: a trap takes a slot and
        # is not a side, so a standing one must not be able to keep a fight
        # from ending. See `turn_takers`. #956.
        order = list(turn_takers(self.world))
        for eid in order:
            init = self.world.get(eid, Initiative) or self.world.add(eid, Initiative())
            init.natural = self.world.rng.d20().total
            init.kinds.clear()
            init.rolled = (
                init.natural
                + init.bonus
                + level_term(self.world, eid, init.scale)
            )
        # The dispatcher offers an event to `encounter.order` and to nobody
        # else, and at this point in `start` that list is still empty -- so
        # arming the triggers before the rolls, which the comment there says
        # is done so the opening rolls can be answered, put every row of
        # that shape in front of an empty room. Four were written against
        # it and none had ever fired. Provisional, in roll order; `start`
        # overwrites it with the sort a beat later.
        self.order = list(order)
        for eid in order:
            init = self.world.need(eid, Initiative)
            self.world.bus.emit(InitiativeRolled(actor=eid, rolled=init.rolled))
        # Read back off the component, not off what was announced, so
        # `c.initiative` reaches the order it exists to change. Ties go to
        # the higher modifier, then to spawn order, so two runs of the same
        # seed produce the same order.
        rolls: list[tuple[int, int, int, int]] = []
        for eid in order:
            init = self.world.need(eid, Initiative)
            rolls.append((-init.rolled, -init.bonus, eid, eid))
        return [eid for _, _, eid, _ in sorted(rolls)]

    def adjust_initiative(self, eid: int, amount: int) -> int:
        """Move a creature up or down the order without rolling again.

        "Each target gains a +10 bonus to his or her initiative check" is a
        modifier to a number that has already been rolled, and there was
        nowhere to put it: `Initiative.bonus` is read *before* the d20, and
        setting `InitiativeRolled.rolled` from a listener changes a copy the
        sort never looks at. So it goes on the component, and during the
        opening rolls that is enough -- `_roll_initiative` reads the
        component back. Later, the order already exists, so the creature is
        lifted out and spliced in again. The turn in progress keeps its
        slot, because moving the creature that is acting would end its turn
        somewhere else.
        """
        init = self.world.get(eid, Initiative) or self.world.add(eid, Initiative())
        init.rolled += amount
        # `self.started` is set *after* `_arm_traits`, so a trait whose whole
        # content is "you and each ally gain +2 to initiative" bumped the
        # number and never touched the order -- which is the only thing that
        # number is for. What the guard is really protecting is the turn in
        # progress, and during arming there is none.
        if self.order and eid in self.order:
            was = self.order.index(eid)
            if not self.started or was != self.index:
                self.order.pop(was)
                if was < self.index:
                    self.index -= 1
                self._splice(eid, init.rolled)
        return init.rolled

    def swap_initiative(self, a: int, b: int) -> bool:
        """Two creatures change places in the initiative order.

        The counts go with the slots, so anything spliced in later still
        sorts against the number each creature is now acting on.

        When one of them is the creature whose turn it is, the slot being
        played has changed owner, and the cursor steps back so that
        `advance` plays that slot again for its new occupant. That is the
        printed "the ally takes his or her next turn immediately, even if he
        or she has already acted during this round"; the creature swapped
        out then acts where the ally would have.
        """
        if a == b or a not in self.order or b not in self.order:
            return False
        i, j = self.order.index(a), self.order.index(b)
        self.order[i], self.order[j] = self.order[j], self.order[i]
        first = self.world.get(a, Initiative) or self.world.add(a, Initiative())
        second = self.world.get(b, Initiative) or self.world.add(b, Initiative())
        first.rolled, second.rolled = second.rolled, first.rolled
        # The face travels with the count, or the two disagree for
        # anything reading `natural` after a swap.
        first.natural, second.natural = second.natural, first.natural
        if self.started and self.index in (i, j):
            self.index -= 1
        return True

    def reroll_initiative(self, eid: int) -> int:
        """Roll again and move the creature to its new place.

        The turn in progress keeps its slot: `_splice` shifts the cursor
        when it inserts at or before it, and the creature is lifted out
        first so it does not end up in the order twice.
        """
        from .query import level_term

        init = self.world.get(eid, Initiative) or self.world.add(eid, Initiative())
        init.natural = self.world.rng.d20().total
        init.kinds.clear()
        init.rolled = (
            init.natural
            + init.bonus
            + level_term(self.world, eid, init.scale)
        )
        # **Announced while the creature is still IN the order**, which is
        # the same fault `_roll_initiative` records for the opening roll
        # and fixes the same way. `Triggers._offer` walks
        # `encounter.order` and nobody else, so lifting the creature out
        # first -- which this did, before computing the roll -- announced
        # its own reroll to a room it was not in. A **trait** never
        # noticed: `c.watch` listens on the bus directly and bypasses the
        # dispatcher, so the only rows this silenced were the ones
        # declaring `on=Trigger(InitiativeRolled, ...)`, which is the
        # shape `#1534` moved `f2807` to. #1539.
        self.world.bus.emit(InitiativeRolled(actor=eid, rolled=init.rolled))
        # Lifted out only now, and by its CURRENT index: a listener that
        # answered the event may have called `c.initiative`, and
        # `adjust_initiative` re-splices, so an index read before the
        # emit would point at the wrong slot.
        was = self.order.index(eid) if eid in self.order else None
        if was is not None:
            self.order.pop(was)
            if was < self.index:
                self.index -= 1
        self._splice(eid, init.rolled)
        return init.rolled

    def join(self, eid: int, *, beside: int | None = None, count: int | None = None) -> int:
        """Put a creature that was not here at the start into the order.

        Rolls its initiative and splices it in by that, so it acts where it
        belongs rather than wherever it happened to arrive. Anything spawned
        mid-fight was simply absent from the order before this, which meant
        it never got a turn at all.

        `beside` is **"Initiative as conjurer"**, which 10 of the 12 stat
        blocks printed inside an item's own entry say outright (#601), and
        it is a printed rule rather than a convenience: a creature summoned
        onto its summoner's count acts in the same part of the round every
        time, and one that rolls its own does not. Given it, nothing is
        rolled -- the count is copied -- and it lands **directly after** that
        creature, and after whoever else came beside it, even where somebody
        else has the same count.

        A `beside` that is not in the order falls back to rolling. That is
        the honest answer rather than a raise: the conjurer can have left
        the fight between the summon being written and it happening, and a
        creature with no slot at all is the one outcome worth avoiding.

        `count` is for one whose card says the count itself.

        Returns the slot it landed in.
        """
        from .query import level_term

        if eid in self.order:
            return self.order.index(eid)
        init = self.world.get(eid, Initiative) or self.world.add(eid, Initiative())
        theirs = self.world.get(beside, Initiative) if beside is not None else None
        if theirs is not None and beside in self.order:
            # **`natural` stays 0 on a copied count**, which is the honest
            # answer rather than copying the conjurer's face: no d20 was
            # rolled for this creature, so a card gating on the face must
            # read no match. See `Initiative.natural`.
            init.rolled = theirs.rolled
        elif count is not None:
            init.rolled = count
        else:
            init.natural = self.world.rng.d20().total
            init.kinds.clear()
            init.rolled = (
                init.natural
                + init.bonus
                + level_term(self.world, eid, init.scale)
            )
        after = None
        if theirs is not None and beside in self.order:
            self.came_beside[eid], after = beside, self.order.index(beside) + 1
            while after < len(self.order) and self.came_beside.get(self.order[after]) == beside:
                after += 1
        where = self._splice(eid, init.rolled, after)
        self.arm_traits_of(eid)
        return where

    def extra_turn(self, eid: int, at: int) -> int:
        """Give a creature a *second* slot, at that initiative count.

        A solo acting twice a round is one creature in two places in the
        order, which is what the printed rule describes. Duplicated rather
        than special-cased, so every reader of the order keeps working.
        """
        return self._splice(eid, at)

    def acts_at(self, eid: int, at: int, act: Callable[[], None]) -> None:
        """"On an initiative of 10 + its check, it can use a free action to": `act`, once
        a round when the order comes to that count. It isn't a turn: nothing that counts
        turns hears of it. #2738."""
        gone = 0
        if self.started and self.index < len(self.order):
            now = self.world.get(self.order[self.index], Initiative)
            if now is not None and now.rolled < at:
                gone = self.world.round
        self.counts.append(_AtCount(eid, at, act, gone))
        self.counts.sort(key=lambda one: -one.at)

    def _play_counts(self, nxt: int) -> None:
        """Everything due before `nxt` has its turn."""
        below = self.world.get(nxt, Initiative)
        for n, one in enumerate(list(self.counts), 1):
            if (one.round >= self.world.round or below is None or one.at <= below.rolled
                    or self.over):
                continue
            one.round = self.world.round
            self._at_count = n
            try:
                one.act()
            finally:
                self._at_count = 0

    def _splice(self, eid: int, rolled: int, at: int | None = None) -> int:
        """Insert a slot by initiative, or at `at`, keeping the current turn's place."""
        where = len(self.order) if at is None else at
        for i, other in enumerate(self.order if at is None else ()):
            init = self.world.get(other, Initiative)
            if init is not None and init.rolled < rolled:
                where = i
                break
        self.order.insert(where, eid)
        # The creature whose turn it is must keep its slot. Inserting at or
        # before the cursor shifts everything after it along by one, and
        # without this the newcomer would steal the turn in progress.
        if where <= self.index:
            self.index += 1
        return where

    def _begin(self, eid: int) -> None:
        self.world.turn = eid
        budget = self.world.get(eid, Budget) or self.world.add(eid, Budget())
        budget.refresh()
        # **How far it has gone this action, cleared with the action economy
        # itself.** `movement.walk` zeroes this at the top of each move
        # action, which is what the Stealth rule asks for -- but a creature
        # that does not move at all would otherwise still be carrying last
        # turn's number when it hides. #784.
        mv = self.world.get(eid, Movement)
        if mv is not None:
            mv.went = 0
            mv.went_kind = ""
            mv.went_from = None
        # "Once per turn you can draw a weapon as a free action" is an
        # allowance like the action budget beside it, so it refills here
        # rather than from a watcher that would have to be installed per
        # creature. Untouched for everyone whose draw costs the printed
        # minor, which is everyone but three rows.
        gear = self.world.get(eid, Gear)
        if gear is not None and gear.draw_cost is not None and gear.draws_left >= 0:
            gear.draws_left = gear.draw_allowance
            gear.draw_half = False
        # **Its own guard, not a line inside the draw's.** The first version
        # of this sat under `draw_cost is not None`, so a creature with a
        # cheap reload and an ordinary draw never got its allowance back --
        # silently, and in exactly the arrangement the four rows create.
        # "Once per turn" is a turn's worth either way. #725.
        if gear is not None and gear.load_cost is not None and gear.loads_left >= 0:
            gear.loads_left = gear.load_allowance
        from .traps import notice

        notice(self.world)
        self.world.bus.emit(TurnStart(actor=eid, round=self.world.round))

    def end_turn(self) -> None:
        eid = self.world.turn
        if eid is None:
            return
        from .movement import settle

        settle(self.world, eid)  # a flyer comes down before the turn is over
        _uncommanded(self.world, eid)
        self.world.bus.emit(TurnEnd(actor=eid, round=self.world.round))
        self.world.turn = None

    def delay_until(self, eid: int, after: int) -> bool:
        """Move a creature's slot to just behind another's.

        Delaying is not an action; it is a change to the order, taken
        *instead* of acting and only before anything else this turn.
        The slot travels with the creature, so what it delays past is a
        whole turn and not merely a position.

        The cursor steps back with the removal, because the creature
        that was next has just slid down into the index the delayer
        vacated -- without that, `advance` skips it and one creature
        loses a turn for somebody else's decision.
        """
        if eid == after or eid not in self.order or after not in self.order:
            return False
        here = self.order.index(eid)
        self.order.pop(here)
        self.order.insert(self.order.index(after) + 1, eid)
        if self.started and here <= self.index:
            self.index -= 1
        return True

    def advance(self) -> int | None:
        """End the current turn and begin the next living creature's.

        Returns whose turn it now is, or None when the fight is over.
        """
        if not self.started or self.finished:
            return None
        self.end_turn()
        if self.over:
            self.finish()
            return None
        for _ in range(len(self.order) + 1):
            self.index += 1
            if self.index >= len(self.order):
                self.index = 0
                self.world.bus.emit(RoundEnd(round=self.world.round))
                self._end_surprise()
                self.world.round += 1
                self.world.bus.emit(RoundStart(round=self.world.round))
            self._play_counts(self.order[self.index])
            if self.over:
                self.finish()
                return None
            nxt = self.order[self.index]
            if _acts(self.world, nxt):
                self._begin(nxt)
                return nxt
            self._ghost(nxt)
        self.finish()
        return None

    def _ghost(self, eid: int) -> None:
        """Tick a dead creature's slot without giving it a turn.

        A creature killed after dazing somebody "until the end of your next
        turn" does not release that daze by dying -- the daze lasts until the
        point it *would have* acted. The dead therefore keep their place in
        the order, and their slot still opens and closes so that anything
        measured against it can come to an end.

        Nobody acts on a ghost turn. `world.turn` is left alone, so nothing
        reads it as the dead creature's turn, and `ghost=True` is on both
        events so the interface and any policy can ignore the pair outright.
        """
        if not self.world.effects.clocked_on(eid):
            return
        self.world.bus.emit(TurnStart(actor=eid, round=self.world.round, ghost=True))
        self.world.bus.emit(TurnEnd(actor=eid, round=self.world.round, ghost=True))

    @property
    def beaten(self) -> bool:
        """Are all the heroes down, with some of them still dying? #2394.

        The fight is lost, and what becomes of the dying is the story's. It used to go on
        until each was killed where they lay. An ally on their feet keeps it going, and so
        does somebody down with a card that raises them as their turn starts. Regeneration
        doesn't: it asks for 1 hit point. #2617. A twenty on a death save is only a chance.
        Asleep or stunned isn't down: it ends by itself. What a power summoned doesn't
        fight on alone. With no foe left, the party has won.
        """
        up = [e for e in combatants(self.world) if alive(self.world, e)]
        ours = [e for e in up
                if team(self.world, e) is Team.PC and not is_summoned(self.world, e)]
        foes = any(team(self.world, e) is Team.ENEMY for e in up)
        return foes and bool(ours) and not any(
            self.world.need(e, Health).hp > 0
            or self._rises(e) for e in ours)

    def _rises(self, eid: int) -> bool:
        """Does this one, dying, hold a card ready that raises them as their turn starts?"""
        from .dsl import get, usable

        held = self.world.get(eid, Powers)
        rows = [p for ref in (held.all if held else ()) if (p := get(ref)) is not None]
        return self.world.need(eid, Health).surges > 0 and any(
            Keyword.HEALING in p.keywords
            and any(t.event is TurnStart for t in p.triggers)
            and usable(self.world, eid, p, dying=True)[0] for p in rows)

    @property
    def over(self) -> bool:
        if self.beaten:
            return True
        sides = {team(self.world, e) for e in combatants(self.world) if alive(self.world, e)}
        sides.discard(Team.NEUTRAL)
        sides.discard(None)
        return len(sides) < 2

    @property
    def winner(self) -> Team | None:
        sides = {team(self.world, e) for e in combatants(self.world) if alive(self.world, e)}
        sides.discard(Team.NEUTRAL)
        sides.discard(None)
        if self.beaten:
            sides.discard(Team.PC)
        return next(iter(sides)) if len(sides) == 1 else None

    def finish(self) -> None:
        if self.finished:
            return
        self.finished = True
        self.world.turn = None
        self.triggers.disarm()
        self.world.effects.end_encounter()

    # -- spending actions ----------------------------------------------------

    @staticmethod
    def _earmark(purpose: str, what: ActionType) -> str:
        """The key a purpose-restricted grant is held under."""
        return f"{purpose}:{what.value}"

    def can_spend(
        self, eid: int, what: ActionType, *, ignoring: Condition | None = None,
        purpose: str = "",
    ) -> bool:
        """Is that action available? `purpose` is what it would be spent ON.

        **A purpose can only ever widen this**, which is the property that
        makes the parameter safe to add: it is consulted after the ordinary
        budget has already said no, so every one of the 59 call sites that
        passes nothing keeps exactly today's answer. `i2897p1` grants *"an
        extra move action that you can use only to command the creature"*,
        and without a purpose that grant is invisible -- correctly, because
        an unrestricted spend must not be able to take it.
        """
        budget = self.world.get(eid, Budget)
        if budget is None:
            return False
        if what in (ActionType.FREE, ActionType.NONE):
            return True
        if what in (ActionType.IMMEDIATE_INTERRUPT, ActionType.IMMEDIATE_REACTION):
            return can_react(self.world, eid, ignoring=ignoring) and (
                budget.immediate_round < 0
                or 0 < budget.immediates <= _extra_immediates(self.world, eid)
            )
        if what is ActionType.OPPORTUNITY:
            from .components import Mods

            mods = self.world.get(eid, Mods)
            return (can_react(self.world, eid)
                    and budget.opportunity_turn != self._turn_stamp()
                    and not (mods is not None and mods.total("no_opportunities", {}) > 0))
        if self.world.turn != eid or not can_act(self.world, eid):
            return False
        if what is ActionType.STANDARD and any(
            rules(c).no_standard for c in active(self.world, eid)
        ):
            return False
        if self.one_action(eid):
            return budget.standard + budget.move + budget.minor > 0
        if any(getattr(budget, slot.value) > 0 for slot in DOWNGRADES[what]):
            return True
        # **Last, so an earmarked action is spent only when nothing else
        # can pay.** A character with a move still in hand should spend
        # that one on a command and keep the restricted grant for later;
        # checking this first would burn the narrower resource first,
        # which is the wrong way round for the holder.
        return bool(purpose) and budget.earmarked.get(
            self._earmark(purpose, what), 0
        ) > 0

    def spend(
        self, eid: int, what: ActionType, *, ignoring: Condition | None = None,
        purpose: str = "",
    ) -> bool:
        """Take the action if it is available. Returns False if it was not.

        `purpose` is what the action is being spent **on**, and
        `actions.perform` passes `action.kind` -- so every action a menu
        offers carries one and a purpose-restricted grant can pay for it.
        Rows spending an action directly for their own clauses pass
        nothing and are unaffected.
        """
        if not self.can_spend(eid, what, ignoring=ignoring, purpose=purpose):
            return False
        self.world.bus.emit(ActionSpent(actor=eid, cost=what))
        budget = self.world.need(eid, Budget)
        if what in (ActionType.FREE, ActionType.NONE):
            return True
        if what in (ActionType.IMMEDIATE_INTERRUPT, ActionType.IMMEDIATE_REACTION):
            budget.immediate_round = self.world.round
            budget.immediates += 1
            return True
        if what is ActionType.OPPORTUNITY:
            budget.opportunity_turn = self._turn_stamp()
            return True
        if self.one_action(eid):
            # Dazed: one action of any kind, so spending it empties the turn.
            #
            # **An action point still buys another one, and that is a table ruling
            # rather than a printed rule.** The condition says one action and the
            # action point rules say an extra action, and the two were never
            # reconciled in print -- it is argued both ways and there is no official
            # answer. Camille's call is that the point works, which is what this
            # does: the budget is emptied here, `_action_points` is offered off the
            # pool rather than off the budget, and `Cast.action_point` restores a
            # slot, so a dazed creature that has acted can spend a point and attack.
            #
            # Recorded because it reads like a bug. Checked: dazed, one action
            # spent, `can_spend(STANDARD)` False, point spent, `can_spend` True and
            # 14 attacks offered again.
            budget.standard = budget.move = budget.minor = 0
            return True
        # A standard may be spent as a move and a move as a minor, so take the
        # cheapest slot that can pay and leave the richer ones alone.
        for slot in DOWNGRADES[what]:
            if getattr(budget, slot.value) > 0:
                setattr(budget, slot.value, getattr(budget, slot.value) - 1)
                return True
        # **The earmarked grant, last and only on a match**, in the same
        # order `can_spend` answers in: the ordinary budget is spent first
        # so the narrower resource survives as long as it can.
        key = self._earmark(purpose, what)
        if purpose and budget.earmarked.get(key, 0) > 0:
            budget.earmarked[key] -= 1
            return True
        return False

    def one_action(self, eid: int) -> bool:
        """Has it one action in all this turn: dazed, or in a surprise round. #1954."""
        return self._surprise or any(rules(c).one_action for c in active(self.world, eid))

    _one_action = one_action   # `policy/` still asks by the old name

    @property
    def surprise_round(self) -> bool:
        """Is this the surprise round?

        Whoever isn't surprised gets one standard, move or minor action, free ones
        besides, and may not spend an action point. Being quick to react is unhurt.
        """
        return self._surprise

    def _turn_stamp(self) -> int:
        """Identifies one creature's turn. Opportunity actions refresh on it."""
        # The slot being played, not the first slot this creature owns. A
        # solo with a second turn holds two, and looking the eid up gave
        # both of them the same stamp -- so its opportunity action never
        # refreshed on the second one.
        #
        # An act at a count of its own comes between two turns, and is neither.
        return self.world.round * 1000 + (500 + self._at_count if self._at_count
                                          else self.index)

    # -- dying ---------------------------------------------------------------

    def _suffocation(self, ev: TurnEnd) -> None:
        """DMG p159's end-of-turn check for a creature holding its breath.

        Delegated whole to `suffocation.check`, which carries the rule and
        the reasoning. Here only so it hangs off the same `TurnEnd` the
        death saves do -- and after them in subscription order, which is
        the printed order: a creature that stabilises this turn is still
        underwater.
        """
        from . import suffocation

        suffocation.check(self.world, ev.actor)

    def _grab_lost_to_a_condition(self, ev: Event) -> None:
        """*"A condition that prevents you from taking opportunity
        actions ... you immediately let go of a grabbed enemy."* `#1595`.

        **The question is asked, not enumerated.** The page gives
        examples -- *"such as dazed, stunned, surprised, or
        unconscious"* -- and `query.can_react` is already *"can this
        creature spend an immediate action"*, which is the same
        question. Listing the four would go stale the next time a
        condition carries `no_reactions`, and three of the four reach it
        through that flag today while unconscious reaches it through
        `cannot_act`.

        Asked of the creature the condition landed on, which is the
        grabber in the printed sentence.
        """
        from .escape import let_go
        from .query import can_react

        who = getattr(ev, "target", None)
        if who is None or can_react(self.world, who):
            return
        let_go(self.world, who, why="cannot hold on")

    def _grab_lost_to_distance(self, ev: Event) -> None:
        """*"If you move away from the creature you're grabbing, you let
        go and the grab ends."* `#1595`.

        Read after the move rather than refused during it, because the
        printed rule is a consequence and not a restriction: the grabber
        is allowed to walk off and the grab is what pays.

        **Reach, not adjacency and not the distance moved**, which is the
        distinction `#1595` draws against a per-square reading: a
        reach-2 creature holding somebody two squares away has not moved
        away by stepping once. `movement._threat` is the number the rest
        of the engine uses for "how far does this creature reach", and
        it is what `query.threatened_by` walks -- so a grab is kept
        exactly as far as the grabber could still swing, which is the
        honest reading of a grab made with a melee attack.
        """
        from .escape import holding, kept_within, let_go
        from .movement import _threat, bring_along
        from .query import distance_between
        from .resolve import _mods

        who = getattr(ev, "actor", None)
        if who is None:
            return
        far = max(1, _threat(self.world, who))
        for victim in list(holding(self.world, who)):
            if distance_between(self.world, who, victim) <= max(
                    far, kept_within(self.world, who, victim)):
                continue
            kind = getattr(ev, "kind_", "walk")
            if not (_mods(self.world, who, "hauls", {"target": victim, "kind": kind}) > 0
                    and bring_along(self.world, who, victim)):
                let_go(self.world, who, why="moved away", victim=victim)

    def _death_saves(self, ev: TurnEnd) -> None:
        from .query import is_

        if not is_(self.world, ev.actor, Condition.DYING):
            return
        # **Stabilised stops the clock and nothing else.** The printed Heal
        # check says a stabilised character "can stop making death saving
        # throws", so this is the one place `STABLE` is read -- they are
        # still dying, still unconscious, still at a negative total, and
        # every other reader should go on treating them as dying. #1074.
        if is_(self.world, ev.actor, Condition.STABLE):
            return
        death_save(self.world, ev.actor)

    def _on_death(self, ev: Died) -> None:
        if ev.actor in self.order and self.world.turn == ev.actor:
            pass  # the turn ends normally; `advance` skips the dead
        # **"Death Ends: If you die, the conjuration ends immediately."**
        # The same printed clause `Zones.refresh` now honours for a zone,
        # one keyword over, and it was missing in the same way: a
        # conjuration is despawned when **its effect's duration** ends --
        # `Cast._banish` on the effect's `on_end` -- and nothing asked
        # whether the creature that conjured it was still alive. One laid
        # `When.ENCOUNTER` by a creature that then died stayed on the board
        # for the rest of the fight, holding its square.
        #
        # Ending the *effect* rather than despawning the entity, so the
        # existing `on_end` does the taking-off and anything else hung on
        # that effect unwinds too. Ending an already-ended effect is a
        # no-op, so a conjuration whose duration lapsed first is safe.
        #
        # Here rather than in `resolve` beside the `Died` emit: this is a
        # subscriber, so a creature killed by any route pays it. #998.
        from .components import Conjuration

        for eid in list(self.world.having(Conjuration)):
            conj = self.world.get(eid, Conjuration)
            if conj is None or conj.by != ev.actor:
                continue
            held = self.world.effects.live.get(conj.effect)
            if held is not None:
                self.world.effects.end(held, "its conjurer died")


def _rest_window(world: World, rested: list[int]) -> None:
    """Arm each resting creature's traits, so a rest clause has a listener.

    **#498's second half, and it was needed exactly as that issue said.**
    Emitting the rest event is the easy part and on its own reaches nothing:
    a trait lays its watcher when an encounter arms it, and a rest happens
    *between* encounters -- `scripts/fight.py` calls `short_rest(world)` and
    only then `encounter.start()`.

    It was not a prediction by the time this was written. Three class
    features and five feats had been written against `events.ShortRested`,
    all audited green, and every one of them was dead in both of
    `fight.py`'s paths. They fire only when a rest happens *inside* an
    encounter, which is the one place a rest does not happen. The audit
    board arms traits and then provokes, so it could not see it.

    **Not a dispatcher**, which is what #498 sketched. A rest has no turns,
    no action windows and no interrupts, and what a rest-clocked row needs
    is simply to have run its trait body -- which is what arming *is*.
    Reusing `arm_traits` is a dozen lines against a second
    `Triggers`-shaped object that would have to make every window and every
    interrupt meaningful with no turn order.

    **A no-op while an encounter is running.** `Encounter.start` has already
    armed everything, and arming twice lays a second copy of every standing
    modifier -- the seventy-one-watchers bug `_arm_traits` documents, in one
    step rather than over seven rounds. A rest mid-fight is not a printed
    situation; the audit board is where it happens, and that board arms
    first.

    **`started`, not the mere existence of an `Encounter`, and that
    distinction was the whole of this function being a no-op.** The guard
    read `world.encounter is not None`, and `Encounter.__init__` sets that
    field -- so it was true from the moment the object was constructed,
    before any fight had begun. `scripts/fight.py` builds the encounter and
    *then* rests:

        world, encounter = build(...)   # <- world.encounter is set here
        short_rest(world)               # <- so this armed nothing
        encounter.start(caught)

    Measured in that exact order: **0** `arm_traits` calls during the rest,
    against **14** with the field cleared by hand. So the fix this function
    is documented as being had never run in the one path it was written for,
    and the eight rows its own note says were dead stayed dead -- including
    through the sweep, because the audit board arms before it provokes and
    so cannot pose a rest at all.

    Found because a `drivers` plant refused to go red: neutering this
    function changed nothing, which is the tell that it was already doing
    nothing. #498.
    """
    running = world.encounter is not None and world.encounter.started
    if running:
        return
    for eid in rested:
        arm_traits(world, eid)


def short_rest(world: World, *, surges: bool = True) -> None:
    """Five minutes: encounter powers come back, daily ones do not.

    **This had no callers.** It was written, correct, and unreachable,
    which is why "a number of times per day" and "once per encounter"
    were the same sentence to this engine: a `World` never outlived one
    fight, so nothing ever had to tell a daily from an encounter power.

    Healing surges are *spent* over a short rest to get hit points back;
    the pool itself does not refill. That is `Cast.surge`, not this.
    """
    from .components import PowerPoints
    from .dsl import get
    from .events import ShortRested

    # **Opened here and closed by `Encounter.start`**, so a row printing
    # "you must be taking a short rest" has an interval to be offered in.
    # See `World.resting`.
    world.resting = "short"
    rested: list[int] = []
    for eid, powers in world.each(Powers):
        for ref in list(powers.used):
            declared = get(ref)
            # **`as_daily` first**, because it is a fact about this
            # creature and `Power.usage` is a fact about the card -- the
            # same card is an encounter power for everybody else. The
            # three `cf:wizard-bladesinger-f2` rungs are the printed
            # case -- see `chargen.SPELLBOOK`.
            if ref in powers.as_daily:
                continue
            if declared is None or declared.usage is not Usage.DAILY:
                powers.restore(ref)
        # Per-encounter charges go back whole. They are not rows, so the
        # daily test above cannot be asked about them, and there is nothing
        # to ask: a charge is per-encounter by definition -- that is what
        # distinguishes it from `Powers.per_day`. #529.
        powers.charges.clear()
        # **And the remnant history, which the card names a rest for.**
        # `#1046`: *"any other vestige you have been bargaining with since
        # your last short or extended rest"*, so a short rest ends the
        # window exactly as an extended one does.
        powers.vestiges_used.clear()
        rested.append(eid)
    for _, pool in world.each(PowerPoints):
        pool.refresh()          # "you regain all your power points". #2563.
    # **After the restore, and in a second pass.** A row answering the rest
    # asks what it has available -- an artificer's banked charge, a
    # sorcerer's phase -- so it has to see the refreshed list. Collected
    # first because emitting inside `world.each` would let a listener that
    # grants a power mutate what is being walked.
    _rest_window(world, rested)
    if surges:
        _spend_surges_to_full(world, rested)
    for eid in rested:
        world.bus.emit(ShortRested(actor=eid))


def _spend_surges_to_full(world: World, rested: list[int]) -> None:
    """Spend surges up to full, which is what a short rest is for.

    **The board half, which did not exist.** `story.Sheet.heal` has done
    this on the *record* since the multi-encounter loop was written --
    without it a party walked into its second fight at -34 hit points --
    and it moves the numbers directly. So no surge was ever spent on a
    board at a rest, nothing emitted `SurgeSpent`, and every card reading
    *"when a character spends healing surges at the end of the rest"* had
    no moment to hang from. That is `turns.short_rest(surges=)`.

    Through `resolve.spend_surge`, which is the only place `Health.surges`
    is decremented and the only thing that announces it -- so a row can
    watch the rest's healing the same way it watches a second wind, and a
    creature that `c.no_surges` has refused keeps its pool here too.

    Up to full and no further, one surge at a time, which is the obvious
    reading of *"any number"* for somebody who wants to keep fighting --
    the wording `story.Sheet.heal` already settled on.

    **Nothing for a creature that is down.** Dying is not a thing five
    minutes fixes, and the record's version says so; stabilising is
    `story.Sheet.stabilise`'s job and stays there.
    """
    from .query import surge_value
    from .resolve import spend_surge

    for eid in rested:
        health = world.get(eid, Health)
        if health is None or health.max_hp <= 0 or health.hp <= 0:
            continue
        while health.hp < health.max_hp and health.surges > 0:
            if not spend_surge(world, eid, healed=surge_value(world, eid)):
                break
            health.hp = min(health.max_hp, health.hp + surge_value(world, eid))


def extended_rest(world: World) -> None:
    """Six hours: everything comes back.

    Every power, every healing surge, and full hit points -- and action
    points do **not** carry over: the rule is that you lose any unspent
    ones and start the day with one, which is the only part of the
    action-point economy that was never modelled because nothing could
    ever end a day.
    """
    from .components import ActionPoints, Health, PowerPoints

    for _, powers in world.each(Powers):
        powers.used.clear()
        powers.last_round.clear()
        powers.recharging.clear()
        powers.forbidden.clear()
        powers.charges.clear()
        powers.vestiges_used.clear()      # `#1046`, as the short rest does
        # **The day's allowances, which "everything comes back" never
        # included.** `Powers.per_day` is the board half of
        # `story.Sheet.per_day` and the sheet half *is* emptied here --
        # `story.rest` clears it inside its `if extended` fork, which is
        # why the omission is invisible in a campaign. It is reachable from
        # `fight.py` and `replay.py`, which play more than one encounter in
        # one `World` and call this between them: a count of uses "today"
        # outlived the day there.
        #
        # The short rest deliberately does **not** do this: that is the
        # whole distinction the `charges` comment above draws, and a day
        # allowance a short rest refilled would be a per-encounter one.
        powers.per_day.clear()
    # **Points banked in an item end with the day and not with the
    # fight.** `PowerPoints.refresh` deliberately leaves `stored` alone --
    # "they remain there until you use them or until you take an extended
    # rest" is the printed sentence, and the first half of it is what makes
    # the store worth having -- so this is the one place that empties it.
    for _, pool in world.each(PowerPoints):
        pool.stored.clear()
        # **And a point that stayed spent comes back.** `f3389` prints
        # *"once you spend this power point, you do not regain the power
        # point until you take an extended rest"*, which `refresh`
        # cannot honour -- it refills every encounter. `locked` is how
        # far short it leaves the pool, and this is the one place that
        # clears it, exactly as with `stored` above.
        pool.locked = 0
        pool.points = pool.maximum
    for _, health in world.each(Health):
        health.hp = health.max_hp
        health.temp = 0
        health.failures = 0
        health.surges = health.max_surges
    for _, points in world.each(ActionPoints):
        points.points = 1
        points.free = 0
        points.spent = 0
        points.spent_round = -1
    # **After everything is restored**, same as `short_rest`: a row answering
    # the rest asks what it has back. Collected first so a listener that
    # grants a power cannot mutate what is being walked.
    from .events import ExtendedRested

    woken = [eid for eid, _ in world.each(Powers)]
    _rest_window(world, woken)
    for eid in woken:
        world.bus.emit(ExtendedRested(actor=eid))


def _uncommanded(world: World, owner: int) -> None:
    """Run what every companion left to its own devices does.

    **Every summon block prints this and none of them could reach it.**
    "If you haven't given it any commands by the end of your turn, it
    ..." -- ten druid blocks say so, and the behaviour was written and
    then openable only by the one utility row that spends an action to
    provoke it. A creature that its owner ignored simply stood there.

    Before `TurnEnd`, so a row answering the end of a turn sees what the
    summon did rather than the board as the owner left it.

    **A beast has no printed Instinctive Effect, and it was the summons'
    behaviour standing in for a rule it does not have.** `Cast.instinctive`
    reads `Powers.summon`, which a beast block does not carry, so it
    returned False and an uncommanded beast did nothing. The printed rule
    for one is that it moves adjacent to its owner and takes no other
    action, so that is what `_follows_its_owner` does -- and eight ranger
    feats waive exactly that half, which is why it has to exist before they
    can say so. #661.
    """
    from .cast import Cast
    from .components import Companion

    for eid in sorted(world.having(Companion)):
        mine = world.get(eid, Companion)
        if mine is None or mine.owner != owner or mine.commanded == world.round:
            continue
        if Cast(world=world, me=owner, ref=mine.ref).instinctive(eid):
            continue
        # **Beasts only, and this is the narrowing that matters.** The
        # follow-your-owner default is the *beast companion's* printed rule.
        # A shaman's spirit stays where it was put and a familiar has its
        # own movement sentence, so a default applied to every
        # instinctive-less companion would walk two other kinds of creature
        # around the board -- wider than any card, which is the direction
        # `m5808a0`'s rule says to err away from.
        if mine.kind == "beast":
            _follows_its_owner(world, owner, eid)


def _follows_its_owner(world: World, owner: int, pet: int) -> None:
    """An uncommanded companion with no printed effect walks to its owner.

    `c.walk_toward` rather than `c.move(toward=)`, because this is a
    compulsion and not a choice: the mover has no say, which is the
    distinction that verb's own docstring draws.

    **Waived by `c.beast_independent`.** Eight feats print "it need not move
    adjacent to you but must remain within 10 squares", and the waiver is a
    modifier rather than a flag on `Companion` so that it can expire with
    the effect that granted it. The leash half is `c.leash` and is laid by
    the feat; this function only stops pulling.
    """
    from .cast import Cast
    from .components import Mods
    from .query import adjacent

    held = world.get(pet, Mods)
    if held is not None and held.items and held.total("roams_free", {}) > 0:
        return
    if adjacent(world, pet, owner):
        return
    Cast(world=world, me=owner, ref="").walk_toward(owner, on=pet)

