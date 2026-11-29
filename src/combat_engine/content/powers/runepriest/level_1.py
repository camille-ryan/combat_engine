"""Runepriest, level 1.

The runic rows print a clause that applies in one of two rune states.
Nothing on the chassis holds that state, so `_rune` keeps it as a stance:
an unset state counts as the one the row asks for, and using a runic power
switches to the other, which is the printed feature.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    MINOR,
    ONE_CREATURE,
    REF,
    STANDARD,
    STR,
    WILL,
    AdjacencyLost,
    Attack,
    Cast,
    CloseBlast,
    CloseBurst,
    DamageApplied,
    DamageType,
    Keyword,
    Melee,
    Miss,
    MoveEnd,
    PowerResolved,
    TurnEnd,
    When,
    power,
)

DIVINE_WEAPON = [Keyword.DIVINE, Keyword.WEAPON]
DEFENCES = (AC, FORT, REF, WILL)

_DESTRUCTION = "rune:destruction"
_PROTECTION = "rune:protection"


def _in_rune(c: Cast, which: str) -> bool:
    """Is the caster in that rune state? An unset state counts as in it."""
    held = c.world.effects.stance_of(c.me)
    return held is None or which in held.label


def _rune(c: Cast, which: str) -> bool:
    """Read the rune state, then switch to the other one.

    Switching is what using a runic power does. The switch waits for the
    last target so every target of a blast reads the same state.
    """
    here = _in_rune(c, which)
    if c.last:
        c.stance(label=_PROTECTION if which == _DESTRUCTION else _DESTRUCTION)
    return here


@power(
    "p11354",
    level=1,
    cls="runepriest",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.RUNIC],
    attack=Attack(STR, vs=AC),
)
def p11354(c: Cast) -> None:
    """**"...or until you aren't adjacent" is written now.** The old
    note said "nothing ends an effect on a distance", and `AdjacencyLost`
    is the event for exactly that -- emitted twice, mirrored, "so either
    creature can answer it". `p8238` ends its own effect on a `Moved` in
    the same way; this is the narrower version, which does not have to ask
    where anybody went.

    The rune's "next attack" is one spend per ally rather than
    one across all of them: a gate cannot see what another ally has spent.

    The dice-less Hit line stays on `c.damage` and not `c.flat`: it is this
    attack's own damage roll, so the weapon's enhancement belongs in it.
    `c.flat` is for a quantity the card states outright -- which is why the
    rune's extra is laid as a damage bonus below rather than dealt. Measured
    at enhancement 1: 6 as written against 5 through `c.flat`. #1225."""
    victim = c.target
    destruction = _rune(c, _DESTRUCTION)
    if c.strike():
        c.damage(0, c.str_mod)
        held = c.immobilized(until=When.EONT)
        if held is not None and victim is not None:

            def parted(ev: AdjacencyLost) -> None:
                if {ev.actor, ev.other} == {c.me, victim}:
                    c.world.effects.end(held, "the runepriest stepped away")

            held.subs.append(c.world.bus.on(AdjacencyLost, parted))
        if destruction and victim is not None:
            for ally in c.allies():
                c.bonus(
                    "damage",
                    c.wis_mod,
                    on=ally,
                    until=When.EONT,
                    once=True,
                    when=lambda ctx, v=victim: ctx.get("target") == v,
                )


@power(
    "p11355",
    level=1,
    cls="runepriest",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.RUNIC],
    attack=Attack(STR, vs=AC),
)
def p11355(c: Cast) -> None:
    """The larger opportunity-attack vulnerability rides on the attackers as
    a gated damage bonus: `c.vulnerable` has no gate, and only the damage
    context knows the hit was an opportunity attack."""
    victim = c.target
    destruction = _rune(c, _DESTRUCTION)
    if not c.strike():
        return
    c.damage(c.w(), c.str_mod)
    if not destruction or victim is None:
        return
    flat = 2 if c.level < 11 else 4 if c.level < 21 else 6
    against_oa = 5 if c.level < 11 else 7 if c.level < 21 else 10
    c.vulnerable(flat, until=When.EONT)
    for who in [c.me, *c.allies()]:
        c.bonus(
            "damage",
            against_oa - flat,
            on=who,
            until=When.EONT,
            when=lambda ctx, v=victim: bool(ctx.get("opportunity"))
            and ctx.get("target") == v,
        )


@power(
    "p11356",
    level=1,
    cls="runepriest",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.RUNIC],
    attack=Attack(STR, vs=AC),
)
def p11356(c: Cast) -> None:
    """The temporary hit points are paid when the ally swings at the target,
    which is the only moment "his next attack" names."""
    victim = c.target
    destruction = _rune(c, _DESTRUCTION)
    if not c.strike():
        return
    c.damage(c.w(), c.str_mod)
    if not destruction or victim is None:
        return

    def pay(ev: Any, v: int = victim) -> None:
        if ev.target == v:
            c.temp_hp(c.wis_mod, on=ev.attacker)

    for ally in c.allies():
        c.bonus(
            "damage",
            c.wis_mod,
            on=ally,
            until=When.EONT,
            once=True,
            when=lambda ctx, v=victim: ctx.get("target") == v,
        )
        c.on_attack(pay, by=ally, until=When.EONT, once=True)


@power(
    "p11368",
    level=1,
    cls="runepriest",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.RUNIC],
    attack=Attack(STR, vs=AC),
)
def p11368(c: Cast) -> None:
    victim = c.target
    destruction = _rune(c, _DESTRUCTION)
    if not c.strike():
        return
    c.damage(c.w(), c.str_mod)
    if not destruction or victim is None:
        return

    def backlash(ev: Any, v: int = victim) -> None:
        near = [a for a in c.allies() if c.adjacent_to(c.me, a)]
        if ev.target != c.me and ev.target not in near:
            return
        if c.marked(on=v, by=ev.target):
            return
        c.flat(c.con_mod, on=v, from_attack=False)

    c.on_attack(backlash, by=victim, until=When.EONT, once=True)


@power(
    "p11369",
    level=1,
    cls="runepriest",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.RUNIC],
    attack=Attack(STR, vs=FORT),
)
def p11369(c: Cast) -> None:
    """**The resist 5 is written now.** The old note said `c.resist` "cannot
    be pointed at one creature's attacks", and its `when=` is handed the
    damage context -- `source`, `power`, `dtype`, `opportunity`, `charge` --
    which its own docstring offers for exactly this narrowing. `source` is
    who dealt it, so "against the target's attacks" is a gate rather than
    the different and stronger power the note was right to refuse. #1341.

    `dtype=None` because the card says "resist 5 to **all** damage" and
    narrows by attacker instead.
    """
    victim = c.target
    destruction = _rune(c, _DESTRUCTION)
    if not c.strike():
        return
    c.damage(c.w(), c.str_mod)
    if victim is not None:
        c.resist(
            5, None, on=c.me, until=When.SONT,
            when=lambda ctx, v=victim: ctx.get("source") == v,
        )
    if not destruction or victim is None:
        return

    def on_shift(ev: Any, v: int = victim) -> None:
        if ev.actor != v or ev.kind_ != "shift":
            return
        for who in [c.me, *[a for a in c.allies() if c.adjacent_to(c.me, a)]]:
            c.bonus(
                "attack",
                c.con_mod,
                on=who,
                until=When.EONT,
                once=True,
                when=lambda ctx, t=v: bool(ctx.get("opportunity"))
                and ctx.get("target") == t,
            )
            c.provoke(who, on=v, why="p11369")

    c.watch(MoveEnd, on_shift, until=When.EONT)


@power(
    "p11370",
    level=1,
    cls="runepriest",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.THUNDER, Keyword.RUNIC],
    attack=Attack(STR, vs=AC),
)
def p11370(c: Cast) -> None:
    destruction = _rune(c, _DESTRUCTION)
    if c.strike():
        extra = c.wis_mod if destruction else 0
        c.damage(c.w(), c.str_mod + extra, dtype=DamageType.THUNDER)
        if destruction:
            c.grants_advantage(until=When.EONT, to="team")


@power(
    "p11371",
    level=1,
    cls="runepriest",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.RUNIC],
    attack=Attack(STR, vs=AC),
)
def p11371(c: Cast) -> None:
    victim = c.target
    destruction = _rune(c, _DESTRUCTION)
    if not c.strike() or victim is None:
        return
    c.damage(c.w(), c.str_mod)
    for ally in c.allies():
        c.bonus(
            "damage",
            2,
            on=ally,
            until=When.EONT,
            when=lambda ctx, v=victim: ctx.get("target") == v, kind="untyped")
    if not destruction:
        return
    near = c.within(5, side="ally")
    pick = c.choose(near, "an ally to guide") if near else None
    if pick is not None:
        c.bonus(
            "attack",
            4,
            on=pick,
            until=When.SONT,
            once=True,
            when=lambda ctx, v=victim: ctx.get("target") == v, kind="power")


@power(
    "p11372",
    level=1,
    cls="runepriest",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_ENEMY,
    keywords=[*DIVINE_WEAPON, Keyword.FIRE, Keyword.HEALING, Keyword.RUNIC],
    attack=Attack(STR, vs=AC),
)
def p11372(c: Cast) -> None:
    destruction = _rune(c, _DESTRUCTION)
    if c.strike():
        c.damage(c.w(), c.str_mod, dtype=DamageType.FIRE)
    if c.first and destruction:
        for ally in c.in_squares(c.area(), side="ally"):
            c.bonus("damage", 3, on=ally, until=When.EONT, kind="power")


@power(
    "p11373",
    level=1,
    cls="runepriest",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.FIRE, Keyword.RADIANT],
    attack=Attack(STR, vs=AC),
)
def p11373(c: Cast) -> None:
    """**Two corrections.** "Fire **and** radiant damage" is one blow of
    both types -- `dtypes` -- where the old note said `c.damage` takes
    one and dealt it as fire alone. Fifth time that claim has been wrong
    in this tree.

    And "your attacks deal fire and radiant damage instead of their
    normal damage types" is `c.deals(dtypes=)`, the standing retype:
    `_typed` reads it, its docstring calls that sentence "an override
    [that] beats the type the power printed", and it takes a **tuple**
    precisely because "a retype may be of two at once". #1341.

    The last third of the Effect line is still dropped and its reason
    stands: nothing enlarges the hit points a character's powers grant.
    """
    if c.strike():
        c.damage(
            c.w(2), c.str_mod,
            dtypes=(DamageType.FIRE, DamageType.RADIANT),
        )
        c.blinded(until=When.EONT)
    else:
        c.half_damage(
            c.w(2), c.str_mod,
            dtypes=(DamageType.FIRE, DamageType.RADIANT),
        )
    if c.first:
        c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER)
        c.deals(
            dtypes=(DamageType.FIRE, DamageType.RADIANT),
            until=When.ENCOUNTER,
        )


@power(
    "p11374",
    level=1,
    cls="runepriest",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=DIVINE_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p11374(c: Cast) -> None:
    """"Cannot shift" is `c.cannot_shift`.

    **"And deals no damage on a miss" is written now**, and the old note
    was right about why it could not be read the obvious way: `Miss`
    carries `power`, but a `Power` has no miss field at all -- the miss
    clause lives in the body, as a branch. So the header cannot be asked.

    What the card actually turns on is not what the power *prints* but
    what it *did*: "deals no damage on a miss". That is observable. A miss
    on the target opens a tally, any damage landing on the target closes
    it, and `PowerResolved` settles it -- punishing only if nothing landed.

    This replaces a rune that fired on **every** miss made next to the
    caster, which was stronger than the card and is the direction this
    tree refuses. #1341.
    """
    victim = c.target
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.slowed(until=When.SAVE_ENDS)
        c.cannot_shift(until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), c.str_mod)
        c.slowed(until=When.EONT)
        c.cannot_shift(until=When.EONT)
    if victim is None:
        return

    # seq of each miss on the target that is still waiting to be judged,
    # against whether anything has hurt the target since.
    pending: dict[int, bool] = {}

    def missed(ev: Miss, v: int = victim) -> None:
        if ev.target == v and c.adjacent(v):
            pending[ev.seq] = False

    def landed(ev: DamageApplied, v: int = victim) -> None:
        if ev.target == v and ev.amount > 0:
            for key in pending:
                pending[key] = True

    def settle(ev: PowerResolved, v: int = victim) -> None:
        if not pending:
            return
        if not any(pending.values()):
            c.flat(c.str_mod, on=v, from_attack=False)
        pending.clear()

    c.watch(Miss, missed, until=When.ENCOUNTER)
    c.watch(DamageApplied, landed, until=When.ENCOUNTER)
    c.watch(PowerResolved, settle, until=When.ENCOUNTER)


@power(
    "p11375",
    level=1,
    cls="runepriest",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(3),
    target=EACH_ENEMY,
    keywords=[*DIVINE_WEAPON, Keyword.RADIANT, Keyword.ZONE],
    attack=Attack(STR, vs=AC),
)
def p11375(c: Cast) -> None:
    """The zone's bonus is handed out on entry and to whoever is already
    standing in it; it runs its duration rather than ending when a
    creature walks back out.

    **`c.grants_in(until=)` says that now, and this row hand-rolled it.**
    `#1121`: the sentence above used to end *"which nothing on the
    surface can say"*, and the hand-rolled shape was a loop over whoever
    was inside plus a `ZoneEntered` watcher doing the same thing again --
    the two halves `_while_inside` already has, with the exit half left
    out deliberately.

    `until=` is a parameter on the existing verb rather than a fifth one
    beside its three siblings, which is what that issue settled: all
    four share `_while_inside`, so they are one mechanism with different
    payloads and this is the same payload on a different clock.

    `side="ally"` and `c.me` both: `_side("ally")` excludes the caster,
    and the printed zone shelters the runepriest as well -- which is why
    the hand-rolled version listed `c.me` separately and why the bonus is
    laid on the caster here before the verb takes over the rest."""
    if c.strike():
        c.damage(c.w(), c.str_mod, dtype=DamageType.RADIANT)
    else:
        c.half_damage(c.w(), c.str_mod, dtype=DamageType.RADIANT)
    if not c.first:
        return
    area = c.area()
    zid = c.zone(area, until=When.EONT, sustain=MINOR)
    for defence in DEFENCES:
        c.bonus(defence, 2, on=c.me, until=When.EONT, kind="power")
        c.grants_in(zid, defence, 2, side="ally", kind="power",
                    until=When.EONT)


@power(
    "p11376",
    level=1,
    cls="runepriest",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON, Keyword.VARIES],
    attack=Attack(STR, vs=FORT),
)
def p11376(c: Cast) -> None:
    """The printed choice of damage type is a real choice, so it is offered.

    **"This effect ends if the ally ends his or her turn not adjacent" is
    written now.** The old note said an effect "cannot end itself on
    somebody else's geometry"; it can, and the watch this row already had
    is where it goes -- the same `TurnEnd` that charges the target is
    asked about the ally too, and ends the hold.

    Two creatures, one subscription, because the card's two sentences turn
    on the same moment: whose turn ended, and who was standing where.
    """
    victim = c.target
    kind = c.choose([DamageType.NECROTIC, DamageType.RADIANT], "which rune")
    kind = kind or DamageType.RADIANT
    if c.strike():
        c.damage(c.w(2), c.str_mod, dtype=kind)
    else:
        c.half_damage(c.w(2), c.str_mod, dtype=kind)
    near = c.within(5, side="ally")
    mate = c.choose(near, "the ally the rune binds it to") if near else None
    if mate is None or victim is None:
        return

    rune: list[Any] = []

    def tether(ev: Any, v: int = victim, m: int = mate) -> None:
        if ev.ghost:
            return
        if ev.actor == v and not c.adjacent_to(m, v):
            c.flat(5, dtype=kind, on=v)
        elif ev.actor == m and not c.adjacent_to(m, v) and rune:
            c.world.effects.end(rune[0], "the ally ended a turn away from it")

    rune.append(c.watch(TurnEnd, tether, until=When.ENCOUNTER))
