"""Seventeen diseases a monster hands on, which had no row. #2631, #2388.

Five are one card printed at five levels, so `_wasting` is the page and each row its
level. A stage's paragraph restates everything it does, so a stage is one branch.
"""

from __future__ import annotations

from combat_engine.content.diseases import lost_surges
from combat_engine.engine import (
    AC,
    AT_WILL,
    FORT,
    NO_TARGET,
    REF,
    WILL,
    ActionType,
    Cast,
    Condition,
    Melee,
    SavingThrow,
    When,
    Window,
    power,
)
from combat_engine.engine.dsl import get
from combat_engine.engine.events import (
    AttackDeclared,
    Bloodied,
    DamageType,
    Died,
    Healed,
    SurgeSpent,
    TurnStart,
)
from combat_engine.engine.types import Keyword


def _wasting(c: Cast) -> None:
    """The page `x5_11`, `x5_19`, `x5_21`, `x5_26` and `x5_29` all print."""
    if c.stage < 3:
        lost_surges(c, 1)
    if c.stage >= 2:
        for defence in (AC, FORT, REF):
            c.penalty(defence, 2, on=c.me, until=When.ENCOUNTER)
    if c.stage >= 3:
        c.no_surges(on=c.me, until=When.ENCOUNTER)
        c.no_healing(on=c.me, until=When.ENCOUNTER)


@power("x5_19", cls="disease", level=1, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_19(c: Cast) -> None:
    _wasting(c)


@power("x5_11", cls="disease", level=3, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_11(c: Cast) -> None:
    _wasting(c)


@power("x5_21", cls="disease", level=5, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_21(c: Cast) -> None:
    _wasting(c)


@power("x5_29", cls="disease", level=7, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_29(c: Cast) -> None:
    _wasting(c)


@power("x5_26", cls="disease", level=11, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_26(c: Cast) -> None:
    _wasting(c)


@power("x5_41", cls="disease", level=4, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("affliction.tick(dies=)",))
def x5_41(c: Cast) -> None:
    """Stage 3 is the death, which is the rest's to deal. Until it does, a hero there
    carries stage 2."""
    if c.stage == 1:
        lost_surges(c, 1)
        c.vulnerable(5, DamageType.NECROTIC, on=c.me, until=When.ENCOUNTER)
    elif c.stage >= 2:
        lost_surges(c, 2)
        c.penalty("skill", 4, on=c.me, until=When.ENCOUNTER)


@power("x5_52", cls="disease", level=6, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_52(c: Cast) -> None:
    """`x5_36` a printing later: here stage 2's one throw is not only while bloodied."""
    me = c.me
    if c.stage == 1:
        c.penalty("save", 2, on=me, until=When.ENCOUNTER, when=lambda ctx: c.bloodied(on=me))
    elif c.stage == 2:
        spent = f"{c.ref} throw"

        def one_only(ev: SavingThrow) -> None:
            if ev.actor != me or ev.when_ != "end":
                return
            if c.latched(spent, on=me, per_turn=True):
                ev.cancel(c.ref)
            else:
                c.latch(spent, on=me, per_turn=True)

        c.watch(SavingThrow, one_only, until=When.ENCOUNTER, on=me,
                window=Window.BEFORE, label=f"{c.ref} one throw")
    elif c.stage >= 3:
        def two_dice(ev: SavingThrow) -> None:
            if ev.actor == me and c.bloodied(on=me):
                c.reroll_save(keep="worst", ev=ev)

        c.watch(SavingThrow, two_dice, until=When.ENCOUNTER, on=me,
                window=Window.BEFORE, label=f"{c.ref} two dice")


@power("x5_30", cls="disease", level=8, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("affliction.tick(failures=)",))
def x5_30(c: Cast) -> None:
    """ "Each time the target fails to improve from this step, the target takes an
    additional -2 penalty." The rest moves a hero to stage 3 at the first failure and
    counts no more of them, so stage 3 is one more -2. The last state, at a Reflex of 0,
    is never reached."""
    c.penalty(REF, 4 if c.stage >= 3 else 2, on=c.me, until=When.ENCOUNTER)


@power("x5_31", cls="disease", level=9, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_31(c: Cast) -> None:
    """The walk to the creatures' lair is for between fights."""
    if c.stage == 1:
        c.penalty(WILL, 4, on=c.me, until=When.ENCOUNTER)
    elif c.stage == 2:
        c.grants_advantage(on=c.me, to="all", until=When.ENCOUNTER)
    elif c.stage >= 3:
        c.condition(Condition.DOMINATED, on=c.me, until=When.ENCOUNTER)


@power("x5_35", cls="disease", level=11, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("c.hands_to_claws(damage=)",))
def x5_35(c: Cast) -> None:
    """Stage 2 swaps what the hero holds for a claw. Taking the weapon and giving no claw
    would leave them nothing to strike with, so neither half is laid."""
    me = c.me
    if c.stage == 1:
        c.penalty("attack", 2, on=me, until=When.ENCOUNTER)
    elif c.stage >= 3:
        prey: list[int] = []

        def fixed(ev: AttackDeclared) -> None:
            if ev.attacker != me or prey or ev.target == me:
                return
            hold = c.must_attack(ev.target, on=me, until=When.ENCOUNTER)
            if hold is None:
                return
            prey.append(ev.target)

            def over(gone: Died) -> None:
                if prey and gone.actor == prey[0]:
                    prey.clear()
                    c.world.effects.end(hold, "its prey is dead")

            c.watch(Died, over, until=When.ENCOUNTER, on=me,
                    label=f"{c.ref} prey")

        c.watch(AttackDeclared, fixed, until=When.ENCOUNTER, on=me, label=f"{c.ref} hunt")


@power("x5_56", cls="disease", level=11, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("affliction.tick(source_level=)",))
def x5_56(c: Cast) -> None:
    """Its check is made against the level of what gave it, which no sheet holds. So a
    rest never moves it, and stage 1 is as far as it goes."""
    c.half_healing(on=c.me, until=When.ENCOUNTER)


@power("x5_38", cls="disease", level=21, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("affliction.tick(source_level=)",))
def x5_38(c: Cast) -> None:
    """Stuck at stage 1 for `x5_56`'s reason."""
    c.half_healing(on=c.me, until=When.ENCOUNTER)


@power("x5_13", cls="disease", level=9, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_13(c: Cast) -> None:
    me = c.me
    lost_surges(c, 1)
    if c.stage >= 3:
        c.condition(Condition.BLINDED, on=me, until=When.ENCOUNTER)
    elif c.stage == 2:
        blurred: set[int] = set()

        def blur(who: int) -> None:
            if who == me or who in blurred:
                return
            blurred.add(who)
            c.conceal(on=who, until=When.ENCOUNTER, when=lambda ctx: (
                ctx.get("attacker") == me and c.distance(who) > 10))

        for who in (*c.allies(), *c.enemies()):
            blur(who)
        # Whoever comes later.
        c.watch(TurnStart, lambda ev: blur(ev.actor), until=When.ENCOUNTER, on=me)


@power("x5_16", cls="disease", level=12, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("affliction.tick(action_points=)",))
def x5_16(c: Cast) -> None:
    """Stage 1's day begun with no action points is the rest's to take."""
    me = c.me

    def laughs(ev: Bloodied) -> None:
        if ev.actor == me:
            c.dazed(on=me, until=When.SAVE_ENDS)

    c.watch(Bloodied, laughs, until=When.ENCOUNTER, on=me)
    if c.stage >= 2:
        c.no_action_points(on=me)
    if c.stage >= 3:
        c.condition(Condition.UNCONSCIOUS, on=me, until=When.ENCOUNTER)


@power("x5_17", cls="disease", level=11, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("affliction.tick(failures=)",))
def x5_17(c: Cast) -> None:
    """Stage 2's drop grows at each failure, as `x5_30`'s does, and is counted no better."""
    me = c.me
    if c.stage >= 2:
        c.penalty(FORT, 4 if c.stage >= 3 else 2, on=me, until=When.ENCOUNTER)
        return

    def refused(ev: Healed) -> None:
        row = get(ev.power)
        if ev.target == me and row is not None and Keyword.HEALING in row.keywords:
            ev.cancel(c.ref)

    c.watch(Healed, refused, until=When.ENCOUNTER, on=me, window=Window.BEFORE)


@power("x5_44", cls="disease", level=14, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0))
def x5_44(c: Cast) -> None:
    c.penalty("speed", 1, on=c.me, until=When.ENCOUNTER)
    if c.stage == 2:
        c.slowed(on=c.me, until=When.ENCOUNTER)
    elif c.stage >= 3:
        c.immobilized(on=c.me, until=When.ENCOUNTER)


@power("x5_50", cls="disease", level=16, usage=AT_WILL,
       action=ActionType.NONE, target=NO_TARGET, reach=Melee(0),
       dropped=("affliction.tick(dies=)",))
def x5_50(c: Cast) -> None:
    """The deaths, and what gets up afterwards, are for the rest to deal (#2260)."""
    me = c.me
    if c.stage >= 2:
        lost_surges(c, 2)
        return
    spent: list[bool] = []

    def spends(ev: SurgeSpent) -> None:
        if ev.actor == me and ev.healed:
            spent.append(True)

    def halve(ev: Healed) -> None:
        if ev.target == me and spent:
            spent.clear()
            ev.amount //= 2

    c.watch(SurgeSpent, spends, until=When.ENCOUNTER, on=me)
    c.watch(Healed, halve, until=When.ENCOUNTER, on=me, window=Window.BEFORE)
