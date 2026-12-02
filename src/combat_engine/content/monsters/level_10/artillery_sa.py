"""Monster abilities, level 10, artillery.

132 rows across 27 stat blocks. `artillery.py` holds the earlier sweep of
this level and is not touched here. Two blocks in the brief (m417, m466)
print no abilities at all and so have nothing to decorate.

Conventions, inherited from the earlier sweeps:

* numbers load from `game.db` -- the attack line is written exactly as
  printed and the damage line goes in the header as data;
* a **trait** costs no action, has no target, and arms the watches that
  hold it, whatever the compendium's action column claims;
* a card with no printed range at all is melee 1;
* a close burst, blast or area naming no target set takes enemies, except
  where it says "creatures in the burst" outright;
* a printed range band "X/Y" takes the **first** number;
* `half_on_miss=True` is card data only -- a Miss line is also written as
  `else: c.hit(half=True)`;
* a blow of two damage types rolled once keeps the first in the header and
  is marked `dropped=("Damage(dtypes=)",)`; two separately named amounts of
  different types are a header blow plus a second `c.flat`, needing no
  marker;
* "Requirement: must be in <form>" is asked in the body, never `requires=`
  on a trait -- `turns.arm_traits_of` arms a trait once and a Requirement
  that starts false is refused for the whole fight.

Several cards carry a flavour name where this creature's own ref, or
nothing at all, sits -- read as the spec tool's own extraction noise and
treated as this row's own attack throughout, never as a cross-reference.
One card (`m1587a3`) is entirely self-referential ("As the c9 power
m1587a3") and so carries no information beyond a Conjuration keyword;
nothing identifies what it would summon.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.monsters.level_01.artillery_sa import _recharge_when_bloodied
from combat_engine.content.monsters.level_02.lurkers_sa import _triggering_enemy
from combat_engine.content.monsters.level_02.soldiers_sa import _missed_me_in_melee
from combat_engine.content.monsters.level_03.soldiers_sa import _secondary
from combat_engine.content.monsters.level_04.lurkers_sa import _hit_me_since_my_turn
from combat_engine.content.monsters.level_05.artillery_sa import _shot_me_from_afar
from combat_engine.content.monsters.level_10.soldiers_sa import _double_turn
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_CREATURE,
    EACH_ENEMY,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    ActionType,
    AreaBurst,
    Attack,
    Budget,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    Cover,
    Damage,
    DamageType,
    Keyword,
    Melee,
    MeleeOrRanged,
    Mod,
    Movement,
    Position,
    Ranged,
    Size,
    Square,
    Target,
    UpTo,
    Usage,
    When,
    World,
    get,
    power,
)
from combat_engine.engine.components import Conjuration
from combat_engine.engine.dsl import Range
from combat_engine.engine.events import (
    AttackDeclared,
    AttackRolled,
    Bloodied,
    DamageApplied,
    Dropped,
    Healed,
    Hit,
    PowerResolved,
    TurnEnd,
    TurnStart,
)
from combat_engine.engine.monster_math import LIMITED, MINION
from combat_engine.engine.query import cover_between, distance_between, team
from combat_engine.engine.triggers import Trigger, about_me, by_me, targets_me
from combat_engine.engine.types import Light

# --------------------------------------------------------------------------
# Shared shapes
# --------------------------------------------------------------------------

ALL_DEFS = (AC, FORT, REF, WILL)


def _bonus_while_bloodied(c: Cast, amount: int) -> None:
    """"+N to hit while bloodied" -- asked per attack, not laid once: the
    bonus has to vanish the instant the creature heals back past half."""
    c.bonus(
        "attack", amount, on=c.me, kind="power", until=When.ENCOUNTER,
        when=lambda _ctx: c.bloodied(on=c.me),
    )


def _adjacent_empty_square(c: Cast, who: int) -> Square | None:
    """A square next to `who` with nobody standing in it, for a shove that
    prints a destination rather than leaving it to the decider."""
    from combat_engine.engine.grid import neighbours
    from combat_engine.engine.query import squares as _squares

    theirs = _squares(c.world, who)
    if not theirs:
        return None
    for sq in neighbours(next(iter(theirs))):
        if c.world.grid.passable(sq) and c.world.grid.occupant(sq) is None:
            return sq
    return None


def _revive_as_undead(c: Cast, label: str) -> None:
    """"Remains standing, gains the undead keyword, continues to fight
    until the end of its next turn."

    **Held at 1 hit point inline, not from a watch.** This armed
    `c.watch(Dropped, rise, ...)` from inside the dispatch of the very
    `Dropped` that offered the row, so the handler was never called for
    that event: the row fired, laid its subscription, and the creature died
    anyway. It audited green because laying the effect counts as doing
    something.

    `resolve._check_down` reads the hit points **again** after the emit, and
    its comment says it does so for exactly this shape -- "a row that
    answers its own `Dropped` by healing itself" -- so the body only has to
    set them. This is `m2066a3`'s shape, which was working all along.

    The label guard stays and is load-bearing here in a way it is not for
    `m2066a3`: both callers are `AT_WILL`, so without it the creature would
    prop itself up again every time it dropped. #815.
    """
    from combat_engine.engine import Health

    me = c.me
    if any(e.label == label for e in c.world.effects.of(me)):
        return
    c.effect(label, until=When.ENCOUNTER, on=me)

    health = c.world.get(me, Health)
    if health is not None:
        health.hp = 1
    c.set_origin("undead", on=me, until=When.EONT)

    def expire(ev: TurnEnd) -> None:
        if ev.actor == me and not ev.ghost:
            c.flat(999, on=me)

    c.watch(TurnEnd, expire, until=When.EONT, on=me, once=True,
            label=f"{label} expiry")


# ==========================================================================
# m1142
# ==========================================================================


@power(
    "m1142a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=15),
    damage=Damage("1d8", 4),
)
def m1142a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m1142a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.THUNDER],
    attack=Attack(vs=REF, printed=14),
    damage=Damage("2d6", 5, dtype=DamageType.THUNDER),
)
def m1142a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m1142a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=4,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_ENEMY,
    keywords=[Keyword.THUNDER],
    attack=Attack(vs=FORT, printed=14),
    damage=Damage("2d6", 5, dtype=DamageType.THUNDER, kind=LIMITED),
)
def m1142a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.dazed(until=When.SAVE_ENDS)


_M1142_DOWN = "it drops to 0 hit points"


@power(
    "m1142a3",
    level=10,
    usage=AT_WILL,
    action=FREE,
    reach=CloseBlast(1),
    target=EACH_ENEMY,
    keywords=[Keyword.CHARM, Keyword.POLYMORPH],
    trigger=_M1142_DOWN,
    on=Trigger(Dropped, about_me, _M1142_DOWN),
    attack=Attack(vs=WILL, printed=13),
)
def m1142a3(c: Cast) -> None:
    """The usage/action columns the spec gives this row are extraction
    noise -- the real header is the trigger line itself, a free action
    answering its own drop."""
    if c.strike():
        c.condition(Condition.DOMINATED, until=When.SAVE_ENDS)


@power(
    "m1142a4",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def m1142a4(c: Cast) -> None:
    """Sensing the distance and direction of a particular guarded
    creature or remains has no combat meaning -- nothing on a board rolls
    for it, and the thing sensed is never a fact a fight could ask about."""


# ==========================================================================
# m115739
# ==========================================================================


@power(
    "m115739a0",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m115739a0(c: Cast) -> None:
    """Two turns a round, by the shape `_double_turn` settled: a second
    spliced slot ten counts under its own, which is where every other
    stat block of this kind puts one.

    "Two immediate actions a round but only one between turns" is not a
    second budget -- it is `Budget.immediate_round`, which `can_spend`
    refuses against while the stamp equals the round. Stamping it out of
    date at the top of each of its two turns gives exactly two a round and
    one between any two of them. On `TurnStart`, which `_begin` emits
    after the refresh rather than before (m193a3 is the precedent)."""
    me = c.me
    _double_turn(c)

    def refresh(ev: TurnStart) -> None:
        if ev.ghost or ev.actor != me:
            return
        budget = c.world.get(me, Budget)
        if budget is not None:
            budget.immediate_round = -1

    c.watch(TurnStart, refresh, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "m115739a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("1d6", 6),
)
def m115739a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m115739a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d6", 6),
)
def m115739a2(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m115739a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d6", 7, kind=LIMITED),
)
def m115739a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.condition(Condition.RESTRAINED, until=When.ENCOUNTER)


# ==========================================================================
# m1587
# ==========================================================================


@power(
    "m1587a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(0),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=12),
    damage=Damage("1d4", 0),
)
def m1587a0(c: Cast) -> None:
    """Two separately named amounts -- untyped in the header, fire as a
    second flat blow -- not one roll of two types, so no marker."""
    if c.strike():
        c.hit()
        c.flat(c.roll("1d8"), dtype=DamageType.FIRE)


@power(
    "m1587a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    attack=Attack(vs=REF, printed=14),
    damage=Damage("2d6", 6, dtype=DamageType.FIRE),
)
def m1587a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.blinded(until=When.SAVE_ENDS)


@power(
    "m1587a2",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=AreaBurst(3, 20),
    target=EACH_ENEMY,
    keywords=[Keyword.FIRE],
    attack=Attack(vs=REF, printed=14),
    damage=Damage("3d6", 6, dtype=DamageType.FIRE, kind=LIMITED, half_on_miss=True),
)
def m1587a2(c: Cast) -> None:
    """No "creatures in the burst" phrase, so the default is enemies --
    which already leaves allies out, so "can exclude two allies" names
    nothing this row would otherwise catch."""
    if c.strike():
        c.hit()
    else:
        c.hit(half=True)


@power(
    "m1587a3",
    level=10,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.CONJURATION],
    todo=("spec.self_citation",),
)
def m1587a3(c: Cast) -> None:
    """The printed line names this row's own ref as what it conjures --
    extraction noise with nothing behind it. There is no second ref to
    summon with.

    **Re-pointed: the marker named the wrong thing.** `Cast.summon(ref=)`
    reads as a missing parameter and `c.summon` has taken a ref as its
    first positional argument all along, so the symbol could never go
    green and the row could never read ready. What is missing is a *usable
    ref in the spec*, which is `spec.ref` -- the symbol five other rows
    already share for exactly this."""


@power(
    "m1587a4",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m1587a4(c: Cast) -> None:
    """Bright light out to 5 squares, dimmable to 2 as a free action.

    **"Light radius has no reader -- the grid holds terrain and cover and
    no light level" was the reason and it stopped being true.**
    `query.light_level` reads `Grid.light`, darkening zones and carried
    radii, and `c.light` is the writer for a carried one. #686.

    Inert on a board nothing has darkened, which is `c.light`'s own stated
    position for a light in daylight -- and not a reason to declare the row
    inert, because it plays the moment a square goes dark.

    **The free-action swap to dim 2 is written now** (#687). It is a
    *replacement*, not an addition -- the creature trades its bright 5 for
    a dim 2, which conceals it -- and `c.illuminate` holds one carried
    level at a time, clearing whatever this row laid before.

    Bright first, so a creature with nobody choosing for it lights the
    board rather than hiding in it: that is the printed default, since the
    dim 2 costs a free action to switch to."""
    c.illuminate((Light.BRIGHT, 5), (Light.DIM, 2),
                 on=c.me, until=When.ENCOUNTER)


# ==========================================================================
# m1740
# ==========================================================================


@power(
    "m1740a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d8", 5),
)
def m1740a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m1740a1",
    level=10,
    usage=Usage.RECHARGE,
    recharge=3,
    action=STANDARD,
    reach=AreaBurst(1, 10),
    target=EACH_ENEMY,
    keywords=[Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("3d6", 5, dtype=DamageType.LIGHTNING, kind=LIMITED, half_on_miss=True),
)
def m1740a1(c: Cast) -> None:
    """"All creatures adjacent to the target" catches its own side too --
    `side="any"`, the target itself left out since it was already paid."""
    if c.strike():
        c.hit()
        victim = c.target
        if victim is not None:
            for who in c.within(1, of=victim, side="any"):
                if who != victim and who != c.me:
                    c.flat(5, dtype=DamageType.LIGHTNING, on=who)
    else:
        c.hit(half=True)


@power(
    "m1740a2",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("3d8", 5, dtype=DamageType.LIGHTNING, kind=LIMITED),
)
def m1740a2(c: Cast) -> None:
    """No range is printed for the "spear of electricity from its mouth"
    line -- the convention for a card with nothing printed is melee 1,
    flavour notwithstanding."""
    if c.strike():
        c.hit()
        c.push(2)
        c.prone()


@power(
    "m1740a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=REF, printed=19),
    damage=Damage("2d8", 4, kind=LIMITED),
    dropped=("c.restrict_targets()",),
)
def m1740a3(c: Cast) -> None:
    """The grab, the pull into its own space and the restrained condition
    all play; `c.shares_space` is what "pulled into the m1740's space"
    asks for, used on the grabber's own square rather than invented.
    "Can only target the m1740" while held has nowhere to attach -- there
    is no way to narrow what a creature may choose to attack, only ways
    to forbid a row or an action outright."""
    victim = c.target
    if victim is None or not c.strike():
        return
    c.hit()
    c.grab()
    c.shares_space(on=c.me, until=When.ENCOUNTER)
    c.pull(1, on=victim, to=c.here)
    held = c.condition(Condition.RESTRAINED, until=When.ENCOUNTER, on=victim)
    me = c.me

    def sustained() -> None:
        c.flat(10, on=victim)

    if held is not None:
        c.on_sustain(held, sustained)
    del me


# ==========================================================================
# m2079
# ==========================================================================


@power(
    "m2079a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=13),
    damage=Damage("1d10", 2),
)
def m2079a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m2079a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.FEAR, Keyword.RADIANT],
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("2d6", 5, dtype=DamageType.RADIANT),
)
def m2079a1(c: Cast) -> None:
    """The burn played and the third clause is written.

    **The old marker named a second symbol for one gap.** It asked for
    `c.condition(cannot_approach=)` while four other rows asked for
    `c.cannot_approach()`, on the reasoning that the printed conditions are
    a fixed list and none of them narrows movement by direction. True, and
    the conclusion does not follow: this is not a condition, it is a
    restriction on the movement menu, which is where `c.leash` already
    lives. One gap, one symbol -- a symbol serving two needs cannot go green
    correctly for either.

    `SAVE_ENDS`, which is the "save ends both" the card prints over the burn
    and this together."""
    if c.strike():
        c.hit()
        c.ongoing(5, DamageType.RADIANT)
        c.cannot_approach()
        victim = c.target
        if victim is not None:
            other = next(
                (
                    f for f in c.enemies()
                    if f != victim and distance_between(c.world, victim, f) <= 5
                ),
                None,
            )
            if other is not None:
                c.flat(c.roll("1d6") + 5, dtype=DamageType.RADIANT, on=other)


@power(
    "m2079a2",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    attack=Attack(vs=WILL, printed=15),
    damage=Damage("4d8", 5, kind=LIMITED),
)
def m2079a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.penalty("attack", 2, until=When.SAVE_ENDS)


@power(
    "m2079a3",
    level=10,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[Keyword.FIRE],
    attack=Attack(vs=FORT, printed=13),
    damage=Damage("2d8", 5, dtype=DamageType.FIRE, kind=LIMITED),
)
def m2079a3(c: Cast) -> None:
    """Requirement: bloodied, asked in the body -- offered fresh each
    turn, so there is nothing for a stale `requires=` to kill."""
    if not c.bloodied(c.me):
        return
    if c.strike():
        c.hit()
        c.blinded(until=When.SAVE_ENDS)


@power(
    "m2079a4",
    level=10,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m2079a4(c: Cast) -> None:
    foe = next(iter(c.enemies()), None)
    if foe is not None:
        c.curse(on=foe, until=When.ENCOUNTER)
    c.bonus(
        "damage", 0, dice="1d8", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: c.cursed(on=ctx.get("target")),
    )


@power(
    "m2079a5",
    level=10,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m2079a5(c: Cast) -> None:
    """Who hurt her lately is asked as the attack rolls, not snapshotted
    now -- the shape `m915a4` settled."""
    me = c.me

    def paid_back(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") in _hit_me_since_my_turn(c)

    c.bonus("attack", 1, on=me, kind="power", until=When.ENCOUNTER, once=True, when=paid_back)
    c.bonus("damage", 7, on=me, until=When.ENCOUNTER, once=True, when=paid_back)


@power(
    "m2079a6",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m2079a6(c: Cast) -> None:
    """Net displacement across the turn, not total squares moved -- the
    closer of the two readings available, matching `m4241a0`'s own call."""
    from combat_engine.engine import distance as square_distance

    me = c.me
    start: dict[str, Square | None] = {"square": None}

    def dawn(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor == me:
            start["square"] = c.here

    def check(ev: TurnEnd) -> None:
        if ev.ghost or ev.actor != me or start["square"] is None:
            return
        if square_distance(start["square"], c.here) >= 3:
            c.conceal(on=me, until=When.EONT)

    c.watch(TurnStart, dawn, until=When.ENCOUNTER, on=me, label=f"{c.ref} dawn")
    c.watch(TurnEnd, check, until=When.ENCOUNTER, on=me, label=f"{c.ref} check")


# ==========================================================================
# m3128
# ==========================================================================


@power(
    "m3128a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.COLD],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d6", 4, dtype=DamageType.COLD),
)
def m3128a0(c: Cast) -> None:
    """"Cannot make opportunity attacks against m3128" is `c.no_provoke`
    read the way its own `from_` is documented: `on=` is who provokes
    nothing and `from_=` is the one creature barred from swinging, so the
    pair says this sentence exactly and leaves every other attack alone.
    The duration is the caster's next turn, which is `EONT`."""
    if c.strike():
        c.hit()
        if c.target is not None:
            c.no_provoke(from_=c.target, on=c.me, until=When.EONT)


@power(
    "m3128a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.COLD],
    attack=Attack(vs=WILL, printed=15),
    damage=Damage("2d8", 5, dtype=DamageType.COLD),
)
def m3128a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.vulnerable(5, DamageType.COLD, until=When.EONT)


@power(
    "m3128a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m3128a2(c: Cast) -> None:
    victim = next(iter(c.enemies()), None)
    if victim is None:
        return
    c.basic(on=victim)
    c.basic(on=victim)


@power(
    "m3128a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=4,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.COLD],
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("2d6", 5, dtype=DamageType.COLD, kind=LIMITED),
)
def m3128a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(5)
        c.condition(Condition.SLOWED, until=When.SAVE_ENDS)


@power(
    "m3128a4",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_ENEMY,
    keywords=[Keyword.COLD, Keyword.TELEPORTATION],
    attack=Attack(vs=FORT, printed=13),
    damage=Damage("2d6", 5, dtype=DamageType.COLD, kind=LIMITED),
)
def m3128a4(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.prone()
    if not c.first:
        return
    area = list(c.area())
    me = c.me
    dest = next(iter(area), c.here)
    c.teleport(1, to=dest)
    for mate in c.allies():
        if distance_between(c.world, me, mate) <= 5:
            c.teleport(1, who=mate, to=dest)


@power(
    "m3128a5",
    level=10,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.COLD, Keyword.TELEPORTATION],
    trigger="it is first bloodied",
    on=Trigger(Bloodied, about_me, "it is first bloodied"),
)
def m3128a5(c: Cast) -> None:
    c.restore_use("m3128a4", on=c.me)
    c.use_power("m3128a4", spend=False)


# ==========================================================================
# m3338
# ==========================================================================


@power(
    "m3338a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("1d10", 8, dtype=DamageType.LIGHTNING),
)
def m3338a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m3338a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d4", 8, dtype=DamageType.LIGHTNING),
)
def m3338a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m3338a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=3,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_ENEMY,
    keywords=[Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d4", 8, dtype=DamageType.LIGHTNING, kind=LIMITED),
)
def m3338a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.weakened(until=When.SAVE_ENDS)


# ==========================================================================
# m3926
# ==========================================================================


@power(
    "m3926a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d8", 6),
)
def m3926a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m3926a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d6", 5),
)
def m3926a1(c: Cast) -> None:
    """"Creates shards to hurl when none are present" is unlimited
    ammunition -- which a monster already has by default, so there is
    nothing this clause adds."""
    if c.strike():
        c.hit()


@power(
    "m3926a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=CloseBurst(2),
    target=EACH_ENEMY,
    attack=Attack(vs=FORT, printed=13),
    damage=Damage("1d10", 6, kind=LIMITED),
)
def m3926a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(1)
        c.prone()
    if c.first:
        for defence in ALL_DEFS:
            c.bonus(defence, 2, on=c.me, until=When.SONT)


# ==========================================================================
# m4010
# ==========================================================================


@power(
    "m4010a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=16),
    damage=Damage("1d8", 3),
)
def m4010a0(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(2)


@power(
    "m4010a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=UpTo(2),
    keywords=[Keyword.PSYCHIC],
    attack=Attack(vs=WILL, printed=15),
    damage=Damage("2d8", 4, dtype=DamageType.PSYCHIC),
)
def m4010a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.condition(Condition.IMMOBILIZED, until=When.SAVE_ENDS)


@power(
    "m4010a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_ENEMY,
    keywords=[Keyword.POISON],
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("1d8", 2, dtype=DamageType.POISON, kind=LIMITED),
)
def m4010a2(c: Cast) -> None:
    """One save ends the burn and both penalties -- a second `Mod` beside
    the first, the way `m4205a3` lays an attack and a save penalty
    together."""
    if not c.strike():
        return
    c.hit()
    victim = c.target
    if victim is None:
        return
    mods = [
        (victim, Mod(what="fort", value=-2, kind="untyped", label=c.ref)),
        (victim, Mod(what="save", value=-2, kind="untyped", label=c.ref)),
    ]
    c.world.effects.apply(
        victim, c.me, When.SAVE_ENDS, label=c.ref, mods=mods, ongoing=(5, DamageType.POISON),
    )


@power(
    "m4010a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=AreaBurst(1, 20),
    target=EACH_ENEMY,
    keywords=[Keyword.THUNDER],
    attack=Attack(vs=FORT, printed=13),
    damage=Damage("2d10", 4, dtype=DamageType.THUNDER, kind=LIMITED, half_on_miss=True),
)
def m4010a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.dazed(until=When.SAVE_ENDS)
    else:
        c.hit(half=True)


# ==========================================================================
# m4015
# ==========================================================================


@power(
    "m4015a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=13),
    damage=Damage("1d8", 4),
)
def m4015a0(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(), 4)
        if c.result is not None and c.result.critical:
            c.flat(c.roll("1d8") + 12)
        c.shift(2)


@power(
    "m4015a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON, Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("1d10", 6),
)
def m4015a1(c: Cast) -> None:
    """A range band of "20/40" takes the first number."""
    if c.strike():
        c.hit()
    victim = c.target
    if victim is not None and _secondary(c, 13, FORT, victim):
        c.ongoing(5, DamageType.POISON, on=victim)


@power(
    "m4015a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
)
def m4015a2(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    hits = 0
    for _ in range(2):
        c.use_power("m4015a1", on=victim)
        if c.landed:
            hits += 1
    if hits == 2:
        c.dazed(on=victim, until=When.SAVE_ENDS)


@power(
    "m4015a3",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4015a3(c: Cast) -> None:
    c.conceal(
        on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: (
            (attacker := ctx.get("attacker")) is not None
            and distance_between(c.world, c.me, attacker) > 3
        ),
    )


# ==========================================================================
# m4214
# ==========================================================================


@power(
    "m4214a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d4", 5),
)
def m4214a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m4214a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=UpTo(2),
    keywords=[Keyword.IMPLEMENT, Keyword.POISON],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("1d8", 5, dtype=DamageType.POISON),
)
def m4214a1(c: Cast) -> None:
    """"Up to m4214 different targets" is the spec's own ref sitting where
    a number belongs -- read as "up to two", matching `UpTo(2)`."""
    if c.strike():
        c.hit()
        c.push(3)


@power(
    "m4214a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=AreaBurst(2, 20),
    target=EACH_ENEMY,
    keywords=[Keyword.FORCE, Keyword.IMPLEMENT],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d8", 5, dtype=DamageType.FORCE, kind=LIMITED),
    dropped=("c.damage(ignore_temp_hp=)",),
)
def m4214a2(c: Cast) -> None:
    """The blow and the prone both play. Nothing lets a row's damage skip
    past temporary hit points -- `DamageApplied.absorbed` is a fact read
    afterwards, not a knob set beforehand."""
    if c.strike():
        c.hit()
        c.prone()


@power(
    "m4214a3",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4214a3(c: Cast) -> None:
    me = c.me

    def even_roll(ev: AttackRolled) -> None:
        if ev.attacker != me or ev.natural % 2 != 0:
            return
        row = get(ev.power)
        if row is not None and Keyword.IMPLEMENT in row.keywords:
            c.slide(1, on=ev.target)

    c.watch(AttackRolled, even_roll, until=When.ENCOUNTER, on=me, label=f"{c.ref} slide")


@power(
    "m4214a4",
    level=10,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING, Keyword.TELEPORTATION],
)
def m4214a4(c: Cast) -> None:
    c.teleport(2)
    c.heal(3, on=c.me)


@power(
    "m4214a5",
    level=10,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
)
def m4214a5(c: Cast) -> None:
    c.teleport(10)


@power(
    "m4214a6",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4214a6(c: Cast) -> None:
    me = c.me
    for defence in ALL_DEFS:
        c.bonus(
            defence, 2, on=me, until=When.ENCOUNTER,
            when=lambda ctx: c.is_trap(ctx.get("attacker")),
        )


# ==========================================================================
# m4381
# ==========================================================================


@power(
    "m4381a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d8", 6),
)
def m4381a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m4381a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.FORCE],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d6", 6, dtype=DamageType.FORCE),
)
def m4381a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.slide(2)


@power(
    "m4381a2",
    level=10,
    once_per_round=True,
    usage=AT_WILL,
    action=MINOR,
    reach=CloseBurst(10),
    target=Target(side="ally", count=2, label="ally"),
)
def m4381a2(c: Cast) -> None:
    mate = c.target
    if mate is None:
        return
    c.shift(2, who=mate)
    foe = next((f for f in c.enemies() if c.adjacent_to(mate, f)), None)
    if foe is not None:
        c.basic(who=mate, on=foe)


@power(
    "m4381a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=AreaBurst(2, 20),
    target=EACH_ENEMY,
    keywords=[Keyword.FORCE, Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d8", 5, dtype=[DamageType.FORCE, DamageType.LIGHTNING], kind=LIMITED),
)
def m4381a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.slowed(until=When.EONT)


@power(
    "m4381a4",
    level=10,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
)
def m4381a4(c: Cast) -> None:
    """Shift 6, through enemies and over liquid, ignoring rough ground and
    taking no squeezing penalty.

    **The exemption was laid after the shift, so it never reached it.**
    `c.shift` builds its destinations from `world.reachable_paths`, which
    charges for rough going, and nothing re-runs that afterwards: on a
    board of rubble the caster was offered 35 destinations where the
    waiver gives 155. Both calls go before the move now, which is the
    order `m4382a3` -- this identical card one tier down -- already had.

    **The squeezing half was never a gap and the old note was stale.**
    "Neither is its own knob" is exactly what `c.waive` (#508) exists to
    contradict: `conditions.RULES[Condition.SQUEEZING]` is three knobs and
    all three are waivable, so "takes no penalties for squeezing" is
    `attack`, `halve_speed` and `grants_ca` together. Twelve rows in the
    tree already say it that way.

    **And the hazardous half is written now: the verb exists and the
    marker named it with one letter missing.** This note argued at length
    that `Grid` has no hazardous category and that `c.ignores_difficult`
    is a cost waiver which cannot stop damage. Both true, and the
    conclusion was wrong: `Cast.ignores_hazards` is exactly this and its
    own docstring says so --

    > *"The twin of `c.ignores_difficult` and a different question: that
    > one waives the **cost** of rough ground, this waives the **damage** a
    > hazard laid over it deals. Four monster rows print both halves in one
    > sentence ... and only the first was sayable."*

    This is one of those four. The marker read `c.ignore_hazards()` and the
    verb is `ignores_hazards`, so `todo.py`'s census never matched it --
    the shape the memory on that instrument records. Bare, because the
    card says *"hazardous terrain"* with no kind named and the bare call
    is every sort.

    `m2960a5` is the same printed card at level 8 and claims this in a
    docstring with no marker. That row is now **right** rather than
    over-claiming, which is worth a line here because this note accused
    it. #1675.
    """
    c.ignores_difficult(on=c.me, until=When.EOT)
    c.ignores_hazards(on=c.me, until=When.EOT)
    c.waive(
        Condition.SQUEEZING, "attack", "halve_speed", "grants_ca",
        on=c.me, until=When.EOT,
    )
    c.shift(6, share=True)


# ==========================================================================
# m4638
# ==========================================================================


@power(
    "m4638a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d6", 5),
)
def m4638a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m4638a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d6", 4),
)
def m4638a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m4638a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON, Keyword.FIRE],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d8", 4),
)
def m4638a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.ongoing(10, DamageType.FIRE, until=When.SAVE_ENDS)


@power(
    "m4638a3",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
)
def m4638a3(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    c.use_power("m4638a1", on=victim)
    c.use_power("m4638a1", on=victim)


@power(
    "m4638a4",
    level=10,
    usage=Usage.RECHARGE,
    recharge=4,
    action=STANDARD,
    reach=CloseBurst(2),
    target=EACH_ENEMY,
    keywords=[Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d6", 4, dtype=DamageType.LIGHTNING, kind=LIMITED),
)
def m4638a4(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(2)


_M4638_ROLLED = "it makes an attack roll"


@power(
    "m4638a5",
    level=10,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=_M4638_ROLLED,
    on=Trigger(AttackRolled, by_me, _M4638_ROLLED),
)
def m4638a5(c: Cast) -> None:
    c.reroll_attack(keep="new")


@power(
    "m4638a6",
    level=10,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
)
def m4638a6(c: Cast) -> None:
    c.shift(3)
    c.phasing(until=When.EOT)


# ==========================================================================
# m5193
# ==========================================================================


@power(
    "m5193a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
    attack=Attack(vs=REF, printed=13),
    damage=Damage("2d8", 5, dtype=DamageType.NECROTIC),
)
def m5193a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m5193a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE, Keyword.RADIANT],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d6", 11, dtype=[DamageType.FIRE, DamageType.RADIANT]),
)
def m5193a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m5193a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=Range("close_blast", 3, alt=AreaBurst(3, 10)),
    target=EACH_OTHER,
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("3d6", 9, kind=LIMITED),
)
def m5193a2(c: Cast) -> None:
    """"Close blast 3 **or** area burst 3 within 10" -- both forms, offered.

    **The marker said this had nowhere to sit and it had.** It read
    "`reach_alt` is a numeric alternative, not a second reach kind" --
    there is no `Power.reach_alt` field at all, and the thing that does the
    job is `Range.alt`, which holds a whole `Range` rather than a number.
    So a blast with a burst in its `alt` is exactly this card, and
    `Range.branches` makes both reachable: `actions._aimings` offers one
    action per open branch, so the choice is the player's and the policy
    scores each.

    Written with `Range(...)` rather than `CloseBlast(3, alt=...)` because
    the three shape helpers do not expose `alt`; 137 declared rows reach
    `alt` the same way.

    **Not the same gap as the family's other two.** `m6683a0` prints
    "Melee 2, or 4 while bloodied" and `m1826a4` "close burst 2 (5 while
    bloodied)" -- those are *conditional* on a state, where a branch is a
    choice, and no branch can be gated on hit points. #614."""
    _recharge_when_bloodied(c)
    if c.strike():
        c.hit()
        c.push(2)
        c.prone()


@power(
    "m5193a3",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(2, 10),
    target=EACH_ENEMY,
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("2d6", 5, kind=LIMITED),
)
def m5193a3(c: Cast) -> None:
    """Requirement: bloodied, asked in the body."""
    if not c.bloodied(c.me):
        return
    if c.strike():
        c.hit()
        c.ongoing(5)
    if c.first:
        for mate in c.allies():
            if distance_between(c.world, c.me, mate) <= 2:
                c.temp_hp(5, on=mate)


_M5193_DOWN = "it drops to 0 hit points and is killed"


@power(
    "m5193a4",
    level=10,
    usage=AT_WILL,
    action=ActionType.IMMEDIATE_REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=_M5193_DOWN,
    on=Trigger(Dropped, about_me, _M5193_DOWN),
)
def m5193a4(c: Cast) -> None:
    _revive_as_undead(c, "m5193a4")


_M5193_LANDED = "it bloodies an enemy or reduces one to 0 hit points or fewer"


@power(
    "m5193a5",
    level=10,
    usage=ENCOUNTER,
    action=ActionType.IMMEDIATE_REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=_M5193_LANDED,
    on=(
        Trigger(Bloodied, by_me, _M5193_LANDED),
        Trigger(Dropped, by_me, _M5193_LANDED),
    ),
)
def m5193a5(c: Cast) -> None:
    c.temp_hp(c.roll("1d6") + 4, on=c.me)


# ==========================================================================
# m5330
# ==========================================================================


@power(
    "m5330a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=15),
    damage=Damage("2d8", 5),
)
def m5330a0(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.grab()


@power(
    "m5330a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d10", 6),
)
def m5330a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(2)
        c.prone()


@power(
    "m5330a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d10", 5),
)
def m5330a2(c: Cast) -> None:
    """Requirement: a creature grabbed, asked in the body. The shove picks
    whoever else is nearest the held creature to land it beside."""
    held = c.grabbing()
    if not held:
        return
    victim = next(iter(held))
    other = min(
        (f for f in c.enemies() if f != victim),
        key=lambda f: distance_between(c.world, victim, f),
        default=None,
    )
    if other is None:
        return
    dest = _adjacent_empty_square(c, other)
    c.push(10, on=victim, to=dest)
    c.prone(on=victim)
    c.flat(c.roll("2d10") + 5, on=victim)
    if c.strike(on=other):
        c.hit(on=other)
        c.push(3, on=other)
        c.prone(on=other)


_M5330_MISSED = "it is missed by a melee attack"


@power(
    "m5330a3",
    level=10,
    usage=AT_WILL,
    action=ActionType.IMMEDIATE_REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=_M5330_MISSED,
    on=Trigger(Hit, _missed_me_in_melee, _M5330_MISSED),
)
def m5330a3(c: Cast) -> None:
    c.shift(1)


# ==========================================================================
# m5703
# ==========================================================================


@power(
    "m5703a0",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m5703a0(c: Cast) -> None:
    """The card names three kinds of rough ground; one representative
    word stands for the set, the same call `m6230a1` made."""
    c.ignores_difficult("rubble", on=c.me, until=When.ENCOUNTER)


@power(
    "m5703a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("2d6", 8),
)
def m5703a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m5703a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d6", 6),
)
def m5703a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        victim = c.target
        if victim is not None:
            other = next(
                (
                    f for f in c.enemies()
                    if f != victim and distance_between(c.world, victim, f) <= 3
                ),
                None,
            )
            if other is not None:
                c.flat(5, on=other)


@power(
    "m5703a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m5703a3(c: Cast) -> None:
    victim = c.target
    c.use_power("m5703a2", on=victim)
    c.use_power("m5703a2", on=victim)


_M5703_SHOT = "an enemy hits it with a ranged or an area attack"


@power(
    "m5703a4",
    level=10,
    usage=AT_WILL,
    action=ActionType.IMMEDIATE_REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=_M5703_SHOT,
    on=Trigger(Hit, _shot_me_from_afar(0), _M5703_SHOT),
)
def m5703a4(c: Cast) -> None:
    foe = _triggering_enemy(c)
    if foe is not None:
        c.use_power("m5703a2", on=foe)


# ==========================================================================
# m5724
# ==========================================================================


@power(
    "m5724a0",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m5724a0(c: Cast) -> None:
    me = c.me
    state = {"shielded": False}

    def hurt(ev: DamageApplied) -> None:
        if ev.target != me:
            return
        types = ev.types()
        if DamageType.RADIANT in types or DamageType.FORCE in types:
            state["shielded"] = True
            return
        if not state["shielded"]:
            c.halve(ev)

    def lift(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor == me:
            state["shielded"] = False

    c.watch(DamageApplied, hurt, until=When.ENCOUNTER, on=me, label=f"{c.ref} half")
    c.watch(TurnStart, lift, until=When.ENCOUNTER, on=me, label=f"{c.ref} lift")


@power(
    "m5724a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d8", 4, dtype=DamageType.NECROTIC),
)
def m5724a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m5724a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=UpTo(2),
    keywords=[Keyword.NECROTIC],
    attack=Attack(vs=AC, printed=16),
    damage=Damage("1d8", 5, dtype=DamageType.NECROTIC),
)
def m5724a2(c: Cast) -> None:
    me = c.me
    if c.strike():
        c.hit()
        victim = c.target
        if victim is not None:
            c.penalty(
                "attack", 5, on=victim, until=When.EONT,
                when=lambda ctx: ctx.get("target") == me,
            )


@power(
    "m5724a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=6,
    action=STANDARD,
    reach=AreaBurst(1, 10),
    target=EACH_CREATURE,
    attack=Attack(vs=WILL, printed=14),
    damage=Damage("4d8", 4, kind=LIMITED),
)
def m5724a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.blinded(until=When.SONT)


@power(
    "m5724a4",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=UpTo(3),
    attack=Attack(vs=FORT, printed=14),
)
def m5724a4(c: Cast) -> None:
    if c.strike():
        c.weakened(until=When.SAVE_ENDS)
    else:
        c.weakened(until=When.EONT)


@power(
    "m5724a5",
    level=10,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m5724a5(c: Cast) -> None:
    c.phasing(until=When.EONT)


# ==========================================================================
# m5743
# ==========================================================================


@power(
    "m5743a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("3d6", 8),
)
def m5743a0(c: Cast) -> None:
    _bonus_while_bloodied(c, 2)
    if c.strike():
        c.hit()


@power(
    "m5743a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d10", 7),
)
def m5743a1(c: Cast) -> None:
    _bonus_while_bloodied(c, 2)
    if c.strike():
        c.hit()


@power(
    "m5743a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=4,
    action=STANDARD,
    reach=AreaBurst(1, 20),
    target=EACH_ENEMY,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d10", 8, kind=LIMITED),
)
def m5743a2(c: Cast) -> None:
    _bonus_while_bloodied(c, 2)
    if c.strike():
        c.hit()


@power(
    "m5743a3",
    level=10,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[Keyword.COLD],
    attack=Attack(vs=REF, printed=13),
    damage=Damage("1d6", 6, dtype=DamageType.COLD, kind=LIMITED),
)
def m5743a3(c: Cast) -> None:
    _bonus_while_bloodied(c, 2)
    if c.strike():
        c.hit()
        c.push(1)


# ==========================================================================
# m5786
# ==========================================================================

_M5786_LABEL = "m5786a5 beast"


def _in_beast_form(c: Cast) -> bool:
    return any(e.label == _M5786_LABEL for e in c.world.effects.of(c.me))


@power(
    "m5786a0",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m5786a0(c: Cast) -> None:
    c.ignores_difficult(on=c.me, when="shift", until=When.ENCOUNTER)


@power(
    "m5786a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("2d8", 9),
)
def m5786a1(c: Cast) -> None:
    """Requirement: humanoid form, asked in the body."""
    if _in_beast_form(c):
        return
    if c.strike():
        c.hit()


@power(
    "m5786a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=UpTo(2),
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("3d6", 9, kind=LIMITED),
)
def m5786a2(c: Cast) -> None:
    """Requirement: humanoid form, asked in the body."""
    if _in_beast_form(c):
        return
    res = c.strike()
    if res:
        c.hit()
        if res.critical:
            c.prone()


@power(
    "m5786a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    attack=Attack(vs=REF, printed=13),
    damage=Damage("3d10", 12, kind=LIMITED),
    recharge_when=Trigger(Bloodied, about_me,
        "when first bloodied"),
)
def m5786a3(c: Cast) -> None:
    """Requirement: beast form, asked in the body."""
    if not _in_beast_form(c):
        return
    _recharge_when_bloodied(c)
    if c.strike():
        c.hit()
        c.ongoing(10)
    if c.first:
        for defence in ALL_DEFS:
            c.bonus(defence, 4, kind="power", on=c.me, until=When.EOT)
        c.shift(c.speed_of())


@power(
    "m5786a4",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=AreaBurst(1, 20),
    target=EACH_CREATURE,
    keywords=[Keyword.LIGHTNING, Keyword.THUNDER, Keyword.ZONE],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("4d8", 10, dtype=DamageType.LIGHTNING, kind=LIMITED),
)
def m5786a4(c: Cast) -> None:
    """Requirement: humanoid form, asked in the body."""
    if _in_beast_form(c):
        return
    if c.strike():
        c.hit()
        c.ongoing(10, DamageType.THUNDER)
    if not c.first:
        return
    me = c.me
    zone = c.zone(c.area(), until=When.EONT, label=c.ref)

    def toll(ev: TurnEnd) -> None:
        if not ev.ghost and ev.actor in c.world.zones.occupants(zone):
            c.flat(10, dtype=DamageType.LIGHTNING, on=ev.actor)

    c.watch(TurnEnd, toll, until=When.EONT, on=me, label=f"{c.ref} zone")


@power(
    "m5786a5",
    level=10,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.POLYMORPH],
)
def m5786a5(c: Cast) -> None:
    me = c.me
    existing = next((e for e in c.world.effects.of(me) if e.label == _M5786_LABEL), None)
    if existing is not None:
        c.world.effects.end(existing, "returns to humanoid form")
    else:
        c.form(until=When.ENCOUNTER, label=_M5786_LABEL)


@power(
    "m5786a6",
    level=10,
    once_per_round=True,
    usage=AT_WILL,
    action=MINOR,
    reach=Ranged(20),
    target=ONE_CREATURE,
    attack=Attack(vs=WILL, printed=13),
)
def m5786a6(c: Cast) -> None:
    victim = c.target
    if victim is None or not c.strike():
        return
    me = c.me
    mate = min(
        c.allies(),
        key=lambda a: distance_between(c.world, me, a),
        default=None,
    )
    if mate is not None:
        c.mark(on=victim, by=mate, until=When.SAVE_ENDS)


# ==========================================================================
# m5789
# ==========================================================================


@power(
    "m5789a0",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    todo=("c.immune(vs=)",),
)
def m5789a0(c: Cast) -> None:
    """"Takes damage as normal but ignores all other effects" of a Will
    attack has no general hook -- a rider is applied by the attacking
    row's own body right after `c.hit()`, not through anything this
    creature could intercept or cancel after the fact."""


@power(
    "m5789a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("4d4", 4),
)
def m5789a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m5789a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d8", 9),
)
def m5789a2(c: Cast) -> None:
    """"If adjacent to [this creature]" reads off itself, not a name --
    the only flavour-free reading the extraction left."""
    victim = c.target
    if victim is None or not c.strike():
        return
    if victim is not None and c.adjacent(victim):
        c.flat(c.roll("4d8") + 9)
    else:
        c.hit()
    c.push(2)


_M5789_ADJACENT_END = "an enemy ends its turn adjacent to it"


def _enemy_ends_adjacent(world: Any, me: int, ev: Any) -> bool:
    who = getattr(ev, "actor", None)
    if who is None or ev.ghost:
        return False
    from combat_engine.engine.query import team

    if team(world, who) is team(world, me):
        return False
    return distance_between(world, me, who) <= 1


@power(
    "m5789a3",
    level=10,
    usage=AT_WILL,
    action=ActionType.IMMEDIATE_REACTION,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=[Keyword.WEAPON],
    trigger=_M5789_ADJACENT_END,
    on=Trigger(TurnEnd, _enemy_ends_adjacent, _M5789_ADJACENT_END),
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d8", 9),
)
def m5789a3(c: Cast) -> None:
    foe = _triggering_enemy(c)
    if foe is None:
        return
    c.shift(3)
    if c.strike(on=foe):
        c.hit(on=foe)
        c.prone(on=foe)


# ==========================================================================
# m5810
# ==========================================================================


@power(
    "m5810a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    attack=Attack(vs=REF, printed=13),
    damage=Damage("2d4", 5),
)
def m5810a0(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.slide(1)


@power(
    "m5810a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE, Keyword.IMPLEMENT, Keyword.NECROTIC],
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("2d10", 2, dtype=[DamageType.FIRE, DamageType.NECROTIC]),
)
def m5810a1(c: Cast) -> None:
    c.bonus(
        "crit_range", 2, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") == c.ref,
    )
    res = c.strike()
    if res:
        c.hit()
        if res.critical:
            c.weakened(until=When.SAVE_ENDS)


@power(
    "m5810a2",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.IMPLEMENT, Keyword.NECROTIC],
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("4d8", 9, dtype=DamageType.NECROTIC, kind=LIMITED, half_on_miss=True),
)
def m5810a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.blinded(until=When.SAVE_ENDS)
    else:
        c.hit(half=True)


def _ranged_or_area(ref: str) -> bool:
    """"A ranged or an area attack power", asked of a row's ref.

    The damage context's `ranged` key is `resolve._is_ranged`, which is the
    printed "Ranged" line **alone** -- so the area half is read here off the
    same ref the context already carries. The two kinds are the pair
    `triggers.by_ranged` and `_shot_me_from_afar` both count: a close burst
    is not an area attack and is deliberately out.
    """
    row = get(ref)
    return row is not None and row.reach_of(0).kind in ("ranged", "area_burst")


def _damaged_me_from_afar(world: World, me: int, ev: Any) -> bool:
    """"An enemy damages it with a ranged or an area attack power."

    `_shot_me_from_afar` asks the same question of an *attack* event and so
    reads `attacker` and `power`. `DamageApplied` spells those `source` and
    `detail`, which is why that helper cannot be handed this event.
    """
    if ev.target != me or team(world, ev.source) is team(world, me):
        return False
    return _ranged_or_area(ev.detail)


_M5810_SHOT = "an enemy damages it with a ranged or an area attack power"


@power(
    "m5810a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=0,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    recharge_when=Trigger(DamageApplied, _damaged_me_from_afar, _M5810_SHOT),
)
def m5810a3(c: Cast) -> None:
    """Both halves of the printed pair, on both sides of the card.

    The context carries no flag saying "this blow was an area attack", and
    it does not need one: it carries `power`, and the kind is read off that
    row's own range line -- which is how `resolve._is_ranged` derives the
    `ranged` key sitting beside it. `_ranged_or_area` is that read.

    The recharge condition is the same sentence and goes in the header,
    where `recharge_when=` belongs: `recharge=0` is the honest die for a
    card that prints a condition and no number, and a watcher armed from
    the body cannot be read by the wire or the policy."""
    c.resist(
        1000, None, until=When.EONT,
        when=lambda ctx: (
            bool(ctx.get("ranged")) or _ranged_or_area(str(ctx.get("power") or ""))
        ),
    )


# ==========================================================================
# m5911
# ==========================================================================


@power(
    "m5911a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("2d8", 8),
)
def m5911a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m5911a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON, Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("1d10", 8),
)
def m5911a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.ongoing(5, DamageType.POISON, until=When.SAVE_ENDS)


@power(
    "m5911a2",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m5911a2(c: Cast) -> None:
    victim = c.target
    c.use_power("m5911a1", on=victim)
    c.use_power("m5911a1", on=victim)


@power(
    "m5911a3",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=AreaBurst(1, 15),
    target=EACH_CREATURE,
    keywords=[Keyword.POISON, Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("2d10", 6, kind=LIMITED),
)
def m5911a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.ongoing(10, DamageType.POISON, until=When.SAVE_ENDS)


@power(
    "m5911a4",
    level=10,
    once_per_round=True,
    usage=AT_WILL,
    action=MINOR,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.PSYCHIC],
    attack=Attack(vs=WILL, printed=13),
)
def m5911a4(c: Cast) -> None:
    victim = c.target
    if victim is None or not c.strike():
        return
    me = c.me

    def retaliate(ev: Any) -> None:
        if getattr(ev, "attacker", None) == victim and getattr(ev, "target", None) == me:
            c.flat(10, dtype=DamageType.PSYCHIC, on=victim)

    c.watch(AttackDeclared, retaliate, until=When.EONT, on=me, label=f"{c.ref} {victim}")


# ==========================================================================
# m5930
# ==========================================================================


@power(
    "m5930a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ACID],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d6", 6, dtype=DamageType.ACID),
)
def m5930a0(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.ongoing(5, DamageType.ACID, until=When.SAVE_ENDS)


@power(
    "m5930a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(1, 10),
    target=EACH_CREATURE,
    keywords=[Keyword.ACID],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d4", 3, dtype=DamageType.ACID),
)
def m5930a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.condition(Condition.RESTRAINED, until=When.EONT)


@power(
    "m5930a2",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=NO_TARGET,
)
def m5930a2(c: Cast) -> None:
    for mate in c.allies():
        if distance_between(c.world, c.me, mate) <= 3:
            c.temp_hp(10, on=mate)
            for eff in list(c.world.effects.of(mate)):
                if eff.when is When.SAVE_ENDS:
                    c.world.effects.save(eff)


@power(
    "m5930a3",
    level=10,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ZONE],
)
def m5930a3(c: Cast) -> None:
    zone = c.zone(c.area(), until=When.ENCOUNTER, label=c.ref)
    me = c.me

    def fall(ev: TurnEnd) -> None:
        if ev.ghost or ev.actor not in c.world.zones.occupants(zone):
            return
        move = c.world.get(ev.actor, Movement)
        if move is None or "climb" not in move.modes:
            c.prone(on=ev.actor)

    c.watch(TurnEnd, fall, until=When.ENCOUNTER, on=me, label=f"{c.ref} zone")


# ==========================================================================
# m6178
# ==========================================================================


@power(
    "m6178a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("", 7, kind=MINION),
)
def m6178a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m6178a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(15),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=17),
    damage=Damage("", 9, kind=MINION),
)
def m6178a1(c: Cast) -> None:
    if not c.strike():
        return
    me, victim = c.me, c.target
    cover = cover_between(c.world, victim, me) if victim is not None else Cover.NONE
    c.flat(11 if cover is not Cover.NONE else 9)


# ==========================================================================
# m6368
# ==========================================================================


@power(
    "m6368a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=MeleeOrRanged(1, 10),
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("1d8", 4, dtype=DamageType.NECROTIC),
)
def m6368a0(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.ongoing(10, DamageType.NECROTIC, until=When.SAVE_ENDS)


@power(
    "m6368a1",
    level=10,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=AreaBurst(2, 10),
    target=EACH_ENEMY,
    keywords=[Keyword.NECROTIC],
    attack=Attack(vs=FORT, printed=15),
    damage=Damage("3d6", 4, dtype=DamageType.NECROTIC, kind=LIMITED),
    recharge_when=Trigger(Bloodied, about_me,
        "when first bloodied"),
)
def m6368a1(c: Cast) -> None:
    _recharge_when_bloodied(c)
    if c.strike():
        c.hit()
        c.slowed(until=When.SAVE_ENDS)
        c.no_healing(on=c.target, until=When.SAVE_ENDS)


_M6368_HIT = "it hits with m6368a0"


@power(
    "m6368a2",
    level=10,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.NECROTIC],
    trigger=_M6368_HIT,
    on=Trigger(Hit, by_me, _M6368_HIT),
)
def m6368a2(c: Cast) -> None:
    row = get(getattr(c.trigger, "power", "") or "")
    if row is None or row.ref != "m6368a0":
        return
    victim = getattr(c.trigger, "target", None)
    if victim is None:
        return
    for eff in c.world.effects.of(victim):
        if eff.ongoing and eff.ongoing[1] is DamageType.NECROTIC:
            eff.ongoing = (20, DamageType.NECROTIC)
    from combat_engine.engine import spread

    area = spread({c.here}, 1)
    c.zone(area, difficult=True, until=When.ENCOUNTER, label=f"{c.ref} sand")


_M6368_HEALED_NEARBY = "an enemy within 10 squares regains hit points"


def _enemy_healed_nearby(world: Any, me: int, ev: Any) -> bool:
    from combat_engine.engine.query import team

    target = getattr(ev, "target", None)
    if target is None or team(world, target) is team(world, me):
        return False
    return distance_between(world, me, target) <= 10


@power(
    "m6368a3",
    level=10,
    usage=ENCOUNTER,
    action=ActionType.IMMEDIATE_INTERRUPT,
    reach=CloseBurst(10),
    target=NO_TARGET,
    trigger=_M6368_HEALED_NEARBY,
    on=Trigger(Healed, _enemy_healed_nearby, _M6368_HEALED_NEARBY),
)
def m6368a3(c: Cast) -> None:
    c.reduce(10, c.trigger)
    c.temp_hp(10, on=c.me)


# ==========================================================================
# m6372
# ==========================================================================


@power(
    "m6372a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=15),
    damage=Damage("2d8", 4),
)
def m6372a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m6372a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.IMPLEMENT, Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=15),
    damage=Damage("2d8", 9, dtype=DamageType.LIGHTNING),
)
def m6372a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m6372a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[Keyword.LIGHTNING, Keyword.NECROTIC],
    attack=Attack(vs=REF, printed=13),
    damage=Damage("1d10", 8, dtype=[DamageType.LIGHTNING, DamageType.NECROTIC], kind=LIMITED),
)
def m6372a2(c: Cast) -> None:
    """The hit roll is one blow of two types, which is all one `Damage`
    header can say. The ongoing burn is the *same* pair and does not need
    a marker: `Effects.apply` takes `ongoing_types` for exactly this, so
    the two-type burn is sayable even though the header's single roll is
    not."""
    label = f"{c.ref} burn"
    if c.strike():
        c.hit()
        c.world.effects.apply(
            c.target, c.me, When.SAVE_ENDS, label=label,
            ongoing=(5, DamageType.LIGHTNING),
            ongoing_types=(DamageType.LIGHTNING, DamageType.NECROTIC),
        )
    if not c.first:
        return
    me = c.me

    def still_burning(_ctx: dict[str, Any]) -> bool:
        from combat_engine.engine.query import creatures

        return any(
            any(e.label == label for e in c.world.effects.of(k)) for k in creatures(c.world)
        )

    c.bonus("attack", 2, kind="power", on=me, until=When.ENCOUNTER, when=still_burning)
    # The card types both: "+2 power bonus to attack rolls and a +5 power
    # bonus to damage rolls".
    c.bonus("damage", 5, on=me, kind="power", until=When.ENCOUNTER, when=still_burning)


_M6372_HIT = "it is hit by an attack"


@power(
    "m6372a3",
    level=10,
    usage=ENCOUNTER,
    action=ActionType.IMMEDIATE_INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=_M6372_HIT,
    on=Trigger(Hit, targets_me, _M6372_HIT),
)
def m6372a3(c: Cast) -> None:
    """No fly speed is on this stat block, so "flies" is read as the
    movement verb the extraction kept and written as a shift."""
    foe = _triggering_enemy(c)
    if foe is not None:
        c.push(2, on=foe)
    c.shift(6)


# ==========================================================================
# m958
# ==========================================================================


@power(
    "m958a0",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.FORCE, Keyword.IMPLEMENT],
    attack=Attack(vs=REF, printed=14),
    damage=Damage("2d4", 9, dtype=DamageType.FORCE),
)
def m958a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m958a1",
    level=10,
    usage=AT_WILL,
    action=STANDARD,
    reach=CloseBurst(3),
    target=EACH_ENEMY,
    keywords=[Keyword.IMPLEMENT],
    attack=Attack(vs=FORT, printed=14),
    damage=Damage("1d6", 9, kind=LIMITED),
)
def m958a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(2)


@power(
    "m958a2",
    level=10,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.IMPLEMENT, Keyword.LIGHTNING],
    attack=Attack(vs=REF, printed=14),
    damage=Damage("2d6", 9, dtype=DamageType.LIGHTNING, kind=LIMITED),
)
def m958a2(c: Cast) -> None:
    """The primary target is the row's own header; the two secondary
    targets roll separately near it, the `m1118a2` shape."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.hit()
    near = [f for f in c.enemies() if f != victim and distance_between(c.world, victim, f) <= 10]
    near.sort(key=lambda f: distance_between(c.world, victim, f))
    for extra in near[:2]:
        if _secondary(c, 14, REF, extra):
            c.damage("1d6", 9, dtype=DamageType.LIGHTNING, on=extra)


@power(
    "m958a3",
    level=10,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.CONJURATION, Keyword.FORCE, Keyword.IMPLEMENT],
    attack=Attack(vs=REF, printed=14),
    damage=Damage("1d10", 9, dtype=DamageType.FORCE, kind=LIMITED),
)
def m958a3(c: Cast) -> None:
    """*"Ranged 10; +14 vs Reflex; 1d10+9 force damage. Sustain minor:
    sword attacks again. Move action: move the sword to a new target
    within range."*

    **The sword is on the board now, and the facility the marker asked
    for already existed.** This carried `dropped=("c.conjure(sustained=)",)`
    -- a conjuration whose life is the sustain rather than a duration --
    and that is `c.conjure`'s **default**: `until=When.SUSTAIN,
    sustain=ActionType.MINOR` are its signature defaults, so the row
    needed no new engine surface, only to stop laying an effect on the
    caster. Fifth marker this session naming something already in `Cast`;
    see the memory on checking a marker against the live code rather than
    the census.

    **Where it appears is printed, in the character version of the same
    power** -- the stat block gives no placement, and its wizard entry
    does: *"You conjure a sword of force in an **unoccupied square within
    range**, and it lasts until the end of your next turn. You then make
    the following attack."* So `_free_square_near` the victim, which is
    an unoccupied square and is within range whenever the target is. Not
    derived -- read off the page that prints it.

    **The sword makes the attack, not the caster** -- *"sword attacks
    again"* -- so `from_=` it, which is the idiom `p1195` and three other
    conjuring rows already use. `on_sustain` reaches it through
    `Conjuration.effect`, the same way.

    **Finished now, and the move action is the half that was marked.**
    *"Move action: move the sword to a new target"* needed a granted
    action that could reach a conjuration, which was `#1396`. That
    facility exists -- `move_conjuration` is a `GRANTABLE` word whose
    offer and `execute` branch both live in `actions.py` -- so the row
    grants it and the marker is gone.

    `#1673` recorded this and the conjuring half as sequential, and both
    have now landed: the sword stands, and it can be moved.
    """
    victim = c.target
    if victim is None:
        return
    # **`size=` is required and has no default** -- `#1288`, a Large
    # summon offered a corner it overlapped its own summoner in. A
    # conjured sword is Medium: `c.conjure` sets no size and the printed
    # line says *"an unoccupied square"*, singular.
    spot = c._free_square_near(
        c.world.need(victim, Position).square, size=Size.MEDIUM)
    if spot is None:
        return
    sword = c.conjure(at=spot, label=f"{c.ref} sword")
    if not sword:
        return
    # **"Move action: move the sword to a new target within range."**
    # Granted before the strike, so a miss still leaves the sword
    # movable -- the printed line is about the sword standing, not about
    # the attack landing.
    #
    # No `squares_`: the offer in `actions.py` takes
    # `max(far, speed(world, subject))`, so the sword walks its own
    # speed and a card naming no distance does not shrink it to one
    # square. And no duration tracking -- the offer is gated on a
    # `Conjuration` whose `by` is this caster, so when the sustain
    # lapses there is nothing to offer and the grant is inert on its
    # own.
    c.grant_action("move_conjuration", MOVE, on=c.me, until=When.ENCOUNTER)
    if c.strike(from_=sword):
        c.hit()

    def again() -> None:
        c.use_power("m958a3", on=victim, again=True)

    conj = c.world.get(sword, Conjuration)
    c.on_sustain(
        c.world.effects.live.get(conj.effect) if conj else None, again)


@power(
    "m958a4",
    level=10,
    usage=Usage.RECHARGE,
    recharge=6,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
)
def m958a4(c: Cast) -> None:
    c.teleport(10)


@power(
    "m958a5",
    level=10,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m958a5(c: Cast) -> None:
    me = c.me

    def paid_back(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") in _hit_me_since_my_turn(c)

    c.bonus("attack", 1, on=me, kind="power", until=When.ENCOUNTER, once=True, when=paid_back)

    def push_on_hit(ev: Hit) -> None:
        if ev.attacker != me:
            return
        c.push(1, on=ev.target)

    c.watch(Hit, push_on_hit, until=When.ENCOUNTER, on=me, once=True, label=f"{c.ref} push")


@power(
    "m958a6",
    level=10,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m958a6(c: Cast) -> None:
    c.bonus(
        "attack", 1, kind="racial", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: c.bloodied(on=ctx.get("target")),
    )


@power(
    "m958a7",
    level=10,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING],
)
def m958a7(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.heal(39, on=c.me)
    for defence in ALL_DEFS:
        c.bonus(defence, 2, on=c.me, until=When.SONT)


@power(
    "m958a8",
    level=10,
    usage=DAILY,
    action=FREE,
    reach=CloseBlast(3),
    target=NO_TARGET,
    keywords=[Keyword.LIGHTNING, Keyword.THUNDER],
)
def m958a8(c: Cast) -> None:
    me = c.me

    def after(ev: PowerResolved) -> None:
        if ev.actor != me:
            return
        row = get(ev.power)
        if row is None or not ({Keyword.LIGHTNING, Keyword.THUNDER} & set(row.keywords)):
            return
        for foe in c.enemies():
            if distance_between(c.world, me, foe) <= 3:
                c.flat(c.roll("1d8"), dtypes=(DamageType.LIGHTNING, DamageType.THUNDER), on=foe)

    c.watch(PowerResolved, after, until=When.ENCOUNTER, on=me, label=f"{c.ref} staff")
