"""Druid, level 9: the forms of this tier, and the rows that change a type.

`DamageRolled.dtype` is on the event and mutable, and everything downstream
of the emit reads it back off the event -- so "this attack deals poison
damage instead of its normal type" is a listener that writes the field, and
that is the only way the sentence can be said at all.

The three forms follow `level_1_d.py`: the minor action the header
describes, with the shape's standing benefits hung on the form. `p10854` is
the one printed as a standard action, which is what its header says.

The three summoning rows of this level are written the way `level_1_d.py`
writes its own, Instinctive Effects included. `Summon` takes a size now and
these two do not pass one, so the two Large creatures still arrive Medium
and the bonus against creatures of their own size or larger is dropped --
it reads off a size they have not got.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_ENEMY,
    FORT,
    MINOR,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WIS,
    Attack,
    Cast,
    CloseBurst,
    Damage,
    DamageRolled,
    DamageType,
    Defences,
    Keyword,
    Melee,
    Ranged,
    Summon,
    TurnStart,
    UpTo,
    When,
    get,
    power,
)
from combat_engine.engine.query import adjacent

from .forms import (
    aura_hold,
    beast_row,
    burns_at_end,
    ends_with,
    in_beast_form,
    rough_aura,
    take_beast_form,
)
from .summons import close_on, hunt


def _at_least(c, who, mine) -> bool:  # noqa: ANN001
    """Is that creature the bear's own size or larger?

    `Size` is ordered, so the printed comparison is a comparison rather
    than a table of pairs. A target the board cannot name -- no id in the
    context -- answers False, which is the safer wrong answer: the bonus
    is withheld rather than handed out blind.
    """
    if who is None:
        return False
    theirs = c.size_of(who)
    order = list(type(mine))
    return order.index(theirs) >= order.index(mine)


PRIMAL_IMPLEMENT = [Keyword.PRIMAL, Keyword.IMPLEMENT]
PRIMAL_WEAPON = [Keyword.PRIMAL, Keyword.WEAPON]
BEAST_FORM = "you must be in beast form"

#: The five `p12327` offers.
_ELEMENTS = (
    DamageType.ACID, DamageType.COLD, DamageType.FIRE,
    DamageType.LIGHTNING, DamageType.THUNDER,
)


@power(
    "p10372",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.MELEE, Keyword.POISON, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p10372(c: Cast) -> None:
    """"You can choose" is asked once per damage roll rather than settled
    when the row was used, because the choice is per attack and the answer
    can differ between two swings in the same round.

    A beast form attack that already deals poison is not retyped; it is
    deepened, which is the other half of the printed sentence.
    """
    if c.strike():
        c.damage("1d10", c.wis_mod)
        c.ongoing(5, DamageType.POISON)
    else:
        c.half_damage("1d10", c.wis_mod)
    me = c.me

    def retype(ev: DamageRolled) -> None:
        if ev.source != me or not in_beast_form(c.world, me):
            return
        if not beast_row({"power": ev.detail}, world=c.world, who=me):
            return
        if ev.dtype is DamageType.POISON:
            ev.amount += max(0, c.con_mod)
        elif c.may("make it poison", who=me):
            ev.dtype = DamageType.POISON

    c.watch(DamageRolled, retype, until=When.ENCOUNTER, on=me, label=f"{c.ref} venom")


@power(
    "p10850",
    level=9,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.BEAST_FORM],
)
def p10850(c: Cast) -> None:
    """The Stealth half is a check; the speed is real."""
    shape = take_beast_form(c)
    ends_with(
        c, shape, c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER, kind="untyped")
    )


@power(
    "p10852",
    level=9,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.BEAST_FORM],
)
def p10852(c: Cast) -> None:
    """"You must land at the end of each turn" has nothing to read it: the
    board is flat and nothing is ever off the ground, so flight here is a
    way of crossing things rather than a height."""
    take_beast_form(c, modes={"fly": c.speed_of()})
    c.note(f"{c.ref}: the flight must end on the ground each turn, and there is no height here")


@power(
    "p10854",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.POISON, Keyword.BEAST_FORM],
)
def p10854(c: Cast) -> None:
    """A standard action, which is what its own header prints -- the other
    forms of this class are minor ones."""
    shape = take_beast_form(c, modes={"swim": c.speed_of()})
    ends_with(
        c, shape,
        c.bonus(
            "damage", 1, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: bool(ctx.get("opportunity")),
        ),
    )


@power(
    "p12327",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.RANGED, Keyword.PSYCHIC],
    attack=Attack(WIS, vs=FORT),
)
def p12327(c: Cast) -> None:
    """Losing a resistance is written as resistance of the same size going
    the other way: `c.resist` takes a negative, and its own undo puts the
    number back when the hold ends -- which is what "save ends both" wants.

    The retyping half is the same listener `p10372` uses, over the druid's
    own rows rather than over its beast form ones.
    """
    landed = bool(c.strike())
    if landed:
        c.damage("2d8", c.wis_mod, dtype=DamageType.PSYCHIC)
    else:
        c.half_damage("2d8", c.wis_mod, dtype=DamageType.PSYCHIC)
    victim = c.target
    if victim is None:
        return
    kind = c.choose(list(_ELEMENTS), f"{c.ref}: which element") or DamageType.FIRE
    defences = c.world.get(victim, Defences)
    standing = defences.resist.get(kind, 0) if defences is not None else 0
    hold = c.vulnerable(5, kind, until=When.SAVE_ENDS, on=victim)
    if standing and hold is not None:
        stripped = c.resist(-standing, kind, until=When.SAVE_ENDS, on=victim)
        if stripped is not None:
            hold.on_end.append(
                lambda: c.world.effects.end(stripped, "the hold ended")
            )
    me = c.me

    def retype(ev: DamageRolled) -> None:
        if ev.source != me or ev.dtype is kind:
            return
        p = get(ev.detail)
        if p is None or p.cls != "druid" or not p.is_attack:
            return
        if c.may("change the element", who=me):
            ev.dtype = kind

    c.watch(DamageRolled, retype, until=When.ENCOUNTER, on=me, label=f"{c.ref} element")


@power(
    "p13525",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=UpTo(2),
    keywords=[*PRIMAL_WEAPON, Keyword.HEALING],
    attack=Attack(WIS, vs=AC),
)
def p13525(c: Cast) -> None:
    """Three questions at the start of each turn -- is it an ally, is it
    bleeding, is it standing next to me -- and all three are asked then
    rather than when the row was used, because all three change."""
    if c.strike():
        c.damage(c.w(2), c.wis_mod)
    else:
        c.half_damage(c.w(2), c.wis_mod)
    if not c.first:
        return
    me = c.me

    def dawn(ev: TurnStart) -> None:
        who = ev.actor
        if ev.ghost or who == me or who not in c.allies():
            return
        if c.bloodied(who) and adjacent(c.world, who, me):
            c.heal(max(1, c.con_mod), on=who)

    c.watch(TurnStart, dawn, until=When.ENCOUNTER, on=me, label=f"{c.ref} mends")


@power(
    "p13526",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[*PRIMAL_WEAPON, Keyword.CLOSE],
    attack=Attack(WIS, vs=AC),
)
def p13526(c: Cast) -> None:
    """Difficult terrain is a property of the square rather than of who is
    on it, so the aura's going is given a name and the druid's own side is
    excused from that name -- see `forms.rough_aura`."""
    if c.strike():
        c.damage(c.w(2), c.wis_mod)
    else:
        c.half_damage(c.w(2), c.wis_mod)
    if not c.first:
        return
    foes = set(c.enemies())
    rough_aura(c, 1)
    aura_hold(
        c, 1,
        lambda who: who in foes,
        lambda who: c.grants_advantage(on=who, to="team", until=When.ENCOUNTER),
    )


@power(
    "p13527",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[*PRIMAL_WEAPON, Keyword.CLOSE, Keyword.COLD],
    attack=Attack(WIS, vs=AC),
)
def p13527(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.wis_mod, dtype=DamageType.COLD)
    else:
        c.half_damage(c.w(2), c.wis_mod, dtype=DamageType.COLD)
    if not c.first:
        return
    friends = {c.me, *c.allies()}

    def shelter(who: int) -> Any:
        c.ignores_difficult(on=who, until=When.ENCOUNTER)
        return c.bonus("save", 2, on=who, until=When.ENCOUNTER, kind="power")

    aura_hold(c, 1, lambda who: who in friends, shelter)


@power(
    "p16122",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[
        *PRIMAL_IMPLEMENT, Keyword.CLOSE, Keyword.FIRE, Keyword.BEAST_FORM, Keyword.ELEMENTAL,
    ],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p16122(c: Cast) -> None:
    """Growing the aura is a minor action of its own, `p16122:grow`."""
    if c.strike():
        c.damage("2d8", c.wis_mod, dtype=DamageType.FIRE)
    else:
        c.half_damage("2d8", c.wis_mod, dtype=DamageType.FIRE)
    if not c.first:
        return
    ring = c.aura(1, label=c.ref, until=When.ENCOUNTER)
    foes = set(c.enemies())
    burns_at_end(c, ring, c.wis_mod, DamageType.FIRE, ok=lambda who: who in foes)
    c.grant_row("p16122:grow", on=c.me)


@power(
    "p16122:grow",
    level=9,
    cls="",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL, Keyword.BEAST_FORM],
    requires=in_beast_form,
    requires_text=BEAST_FORM,
    once_per_round=True,
)
def p16122_grow(c: Cast) -> None:
    """"Once per round as a minor action while you are in beast form, you can
    increase the aura's size by 1 (up to aura 5).\""""
    c.resize_aura("p16122", plus=1, cap=5)


@power(
    "p5375",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.SUMMONING],
    summon=Summon(
        speed=6, size="large",
        attack=Attack(WIS, vs=FORT), damage=Damage("2d6", "wis"),
        instinctive=hunt,
    ),
)
def p5375(c: Cast) -> None:
    """Its Instinctive Effect is the shared tail and nothing else, so the
    header points straight at `summons.hunt`.

    **The bear arrives Large now, and `Summon.size`'s own comment is
    about this row.** It reads: *"Large creatures arrive Large. Two druid
    blocks print one and both were spawned Medium, which is a square of
    footprint and a reach."* This is one of the two. #1341.

    With a size it has got, the +4 "against creatures its own size or
    larger" is readable: `c.size_of` answers both ends and `Size` is
    ordered, so the comparison is the printed one rather than a guess.
    It is laid **on the bear** and gated per target, because the card
    gives the bonus to the bear's attacks and not to the druid's.
    """
    made = c.summon_inline(get(c.ref).summon)
    if not made:
        return
    mine = c.size_of(made)
    c.bonus(
        "attack", 4, on=made, until=When.ENCOUNTER, kind="untyped",
        when=lambda ctx: _at_least(c, ctx.get("target"), mine),
    )
    c.command(made, on=c.target)


def _p5377_instinct(c: Cast, who: int) -> None:
    """Attack whatever it is holding; failing that, the tail.

    "Sustains the grab" needs nothing done: the grab hangs on the
    encounter clock, so it is still there. What it holds is read back off
    the relation, which is why the body grabs with `by=`.
    """

    def hold(foe: int) -> None:
        c.grab(on=foe, by=who)

    held = [f for f in c.grabbing(of=who) if f in c.enemies()]
    if held:
        c.command(who, on=held[0])
        return
    hunt(c, who, then=hold)


@power(
    "p5377",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.SUMMONING],
    summon=Summon(
        speed=6, modes=("swim",),
        attack=Attack(WIS, vs=REF), damage=Damage("1d8", "wis"),
        instinctive=_p5377_instinct,
    ),
)
def p5377(c: Cast) -> None:
    """The grab is the creature's own -- `by=` -- because its instinctive
    effect attacks "the creature it's grabbing" and the relation is the
    only record of what that is. The -3 to escape checks has no check to
    modify, and the block prints Large while the creature arrives Medium.
    """
    made = c.summon_inline(get(c.ref).summon)
    if made and c.command(made, on=c.target):
        c.grab(on=c.target, by=made)


def _p7414_instinct(c: Cast, who: int) -> None:
    """The tail, with combat advantage on either branch.

    The attack line carries it, so the swing grants it; and the move
    clause prints it again for whichever enemy the creature ends beside.
    """

    def exposed(foe: int) -> None:
        c.grants_advantage(on=foe, until=When.EONT)

    if c.within(1, of=who, side="enemy"):
        hunt(c, who, then=exposed)
        return
    foe = close_on(c, who)
    if foe is not None and c.adjacent_to(foe, who):
        exposed(foe)


@power(
    "p7414",
    level=9,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.SUMMONING],
    summon=Summon(
        speed=8, modes=("fly",),
        attack=Attack(WIS, vs=REF), damage=Damage("2d6", "wis"),
        instinctive=_p7414_instinct,
    ),
)
def p7414(c: Cast) -> None:
    """It attacks at one point during the move; the eagle walks first and
    swings after, which is the same thing whenever the target is still in
    reach at the end.

    **Hover is not a dropped clause and this used to say it had nowhere to
    go.** `falling.AIRBORNE` holds `"fly"` and `falling.ground` returns
    early for anything airborne -- *"a flyer is not settled; it is where it
    means to be"* -- so a summon declaring `modes=("fly",)` already stays
    up, and hovering adds nothing on top of that. `c.hover` exists and
    answers the other case: a creature that does **not** fly being
    levitated, which is why its docstring is about not being put "straight
    back down on its next step". The reading `m3023a6` settled -- a printed
    qualifier on the mode, no altitude for the engine to track.
    """
    made = c.summon_inline(get(c.ref).summon)
    if not made:
        return
    c.bonus(
        AC, 4, on=made, until=When.ENCOUNTER,
        when=lambda ctx: bool(ctx.get("opportunity")),
    )
    c.move(8, who=made)
    if c.command(made, on=c.target):
        c.grants_advantage(on=c.target, until=When.EONT)
