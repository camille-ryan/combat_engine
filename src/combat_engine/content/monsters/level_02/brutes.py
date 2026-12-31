"""Monster abilities, level 2: the brutes and the soldiers beside them.

A stat block's numbers load from `game.db`; this is only its behaviour. The
attack and damage lines are written exactly as printed -- `Attack(vs=AC,
printed=6)` and `Damage("1d10", 5)` -- and the engine takes the level back
out of the attack and rescales the damage if a fight is being played on
another edition's maths. See `engine/scaling.py` and
`engine/monster_math.py`.
"""

from __future__ import annotations

from combat_engine.content.monsters.level_07.soldiers import _aura, _tolls
from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    ActionType,
    Attack,
    Cast,
    CloseBurst,
    Condition,
    Damage,
    DamageType,
    Defences,
    Defense,
    Effect,
    Health,
    Ident,
    Keyword,
    Melee,
    Position,
    Ranged,
    Relation,
    UpTo,
    Usage,
    When,
    Window,
    World,
    distance,
    get,
    power,
)
from combat_engine.engine.events import (
    ActionSpent,
    AdjacencyGained,
    AdjacencyLost,
    AttackDeclared,
    Bloodied,
    ConditionApplied,
    DamageApplied,
    Dropped,
    ForcedMove,
    Hit,
    TurnEnd,
    TurnStart,
    ZoneEntered,
)
from combat_engine.engine.monster_math import LIMITED
from combat_engine.engine.query import (
    adjacent,
    bloodied,
    holds_somebody,
    team,
    types_of,
)
from combat_engine.engine.triggers import (
    Trigger,
    about_me,
    ally_within,
    both,
    by_melee,
    enemy_within,
    leaves_me_out,
)

#: The four defences, for the rows whose penalty is to all of them at once.
ALL_DEFENCES = (Defense.AC, Defense.FORT, Defense.REF, Defense.WILL)

#: The reaches a printed "by melee or ranged attacks" covers. A burst is
#: neither, which is the whole point of the rows that name these two.
HAND_OR_BOW = ("melee", "ranged")

#: The two action costs m2858a0 bites for. `ActionSpent` announces every
#: cost there is, and the printed line names these.
COSTLY = (ActionType.STANDARD, ActionType.MOVE)

#: The other two conditions a creature that has dropped is carrying. A hold
#: with any of them in it is the one `_check_down` laid on, and ending it to
#: cancel the prone would stand the creature back up out of unconsciousness.
DOWNED = (Condition.UNCONSCIOUS, Condition.DYING)


def _same_row(c: Cast, who: int, ref: str) -> bool:
    """Is that creature another of this stat block?

    By id. A body is never told what anything is called, and `c.is_kind`
    answers about type words -- beast, natural -- which several different
    stat blocks share.
    """
    ident = c.world.get(who, Ident)
    return ident is not None and ident.ref == ref


def _crowd(c: Cast, victim: int, ref: str) -> int:
    """How many *more* of this stat block are pressed against that creature.

    The caster is left out: every one of these lines reads "each additional",
    and the caster is the one the count is additional to.
    """
    return sum(
        1
        for other in c.within(1, of=victim, side="ally")
        if other != c.me and _same_row(c, other, ref)
    )


def _taking_ongoing(c: Cast, who: int, dtype: DamageType) -> bool:
    """Is that creature already carrying ongoing damage of this type?"""
    return any(
        eff.ongoing is not None and eff.ongoing[1] is dtype
        for eff in c.world.effects.of(who)
    )


def _resist(c: Cast, dtype: DamageType, amount: int, *, until: When) -> None:
    """Shrug off `amount` of one damage type for a while.

    `Cast` has `vulnerable` and no opposite number, so this is written the
    same way it is: `Defences.resist` is what `resolve.deal_damage` reads,
    and the effect carries the undo.
    """
    defences = c.world.get(c.me, Defences) or c.world.add(c.me, Defences())
    had = defences.resist.get(dtype, 0)
    if amount <= had:
        return
    defences.resist[dtype] = amount

    def undo() -> None:
        if had:
            defences.resist[dtype] = had
        else:
            defences.resist.pop(dtype, None)

    c.world.effects.apply(c.me, c.me, until, label=f"{c.ref} resist", on_end=[undo])


# -- m258 -------------------------------------------------------------------


@power(
    "m258a0",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=7),
    damage=Damage("1d10", 3),
)
def m258a0(c: Cast) -> None:
    """"1d10 + 3, or 1d10 + 9 beside an ally" is one die and two bonuses, so
    the smaller goes in the header where it rescales and the extra six rides
    on top when the company is there to earn it."""
    if c.strike():
        c.hit()
        if [a for a in c.within(2, side="ally") if a != c.me]:
            c.damage(bonus=6, hit=c.result)


# -- m2830 ------------------------------------------------------------------


@power(
    "m2830a0",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m2830a0(c: Cast) -> None:
    """An aura 1 for the board to draw, with the bite hung off turn starts.

    How many more of its kind are crowding the victim is asked when the turn
    starts rather than stored with the aura: the count changes every time
    anything moves, and a membership worked out once would be stale
    immediately.
    """
    c.aura(1, until=When.ENCOUNTER)
    me = c.me

    def swarm(ev: TurnStart) -> None:
        if ev.ghost or ev.actor == me or ev.actor not in c.enemies():
            return
        if c.distance(ev.actor) > 1:
            return
        c.flat(3 + 2 * _crowd(c, ev.actor, "m2830"), on=ev.actor)

    c.watch(TurnStart, swarm, until=When.ENCOUNTER, on=me, label="m2830a0")


@power(
    "m2830a1",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m2830a1(c: Cast) -> None:
    """All three printed sentences.

    `c.shares_space` is the standing property `c.shift(share=True)` could not
    say -- that one is an argument to a single move, made by the mover, and
    this belongs to the creature being entered. It carries the rough-going
    half too, so "difficult terrain for whoever steps in" needs nothing else.

    `c.immovable` refuses *all* forced movement and this one is refused only
    from a melee or a ranged attack, so the listener is written out and gated
    on the reach of whatever shoved it.

    Squeezing through a gap has no content on a square grid: the narrowest
    passage is one square and this creature walks into one already.
    """
    c.shares_space()
    c.may_enter(stay=True, on=c.me, until=When.ENCOUNTER)
    me = c.me

    def brace(ev: ForcedMove) -> None:
        if ev.target != me:
            return
        p = get(ev.power)
        if p is not None and p.reach.kind in HAND_OR_BOW:
            ev.cancel("m2830a1")

    c.watch(
        ForcedMove, brace, until=When.ENCOUNTER, window=Window.BEFORE, on=me,
        label="m2830a1",
    )


@power(
    "m2830a2",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    attack=Attack(vs=AC, printed=5),
    damage=Damage("2d6"),
)
def m2830a2(c: Cast) -> None:
    """The crowd bonus is a second expression, so it is rolled on top of the
    declared damage rather than folded into it. What the target was already
    carrying is read *before* this row's own poison goes on, or every hit
    after the first would weaken.
    """
    if not c.strike():
        return
    already = _taking_ongoing(c, c.target, DamageType.POISON)
    c.hit()
    extra = _crowd(c, c.target, "m2830")
    if extra:
        c.damage(bonus=extra, hit=c.result)
    c.ongoing(5, DamageType.POISON)
    if already:
        c.weakened(until=When.SAVE_ENDS)


# -- m2858 ------------------------------------------------------------------

#: What however many of these auras can take off a creature between them.
_M2858_CAP = 5


@power(
    "m2858a0",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m2858a0(c: Cast) -> None:
    """An aura 1 that bites whoever is standing in it for *doing* something.

    `ActionSpent` announces every cost there is, free and immediate
    included, so the two the printed line names are the two that pay out.

    The cap is on the total from however many of these auras a creature is
    in at once, and each aura is a separate row paying its own 1. Which of
    them are covering the victim is counted here and the ones past the fifth
    keep quiet, which is what makes five the ceiling without anybody adding
    up. Counted at the moment of the action rather than stored, because it
    changes every time either of them moves.
    """
    c.aura(1, until=When.ENCOUNTER)
    me = c.me

    def sear(ev: ActionSpent) -> None:
        if ev.cost not in COSTLY or ev.actor == me or ev.actor not in c.enemies():
            return
        if c.distance(ev.actor) > 1:
            return
        burning = sorted(
            other
            for other in c.within(1, of=ev.actor, side="ally")
            if _same_row(c, other, "m2858")
        )
        if me in burning[:_M2858_CAP]:
            c.flat(1, on=ev.actor)

    c.watch(ActionSpent, sear, until=When.ENCOUNTER, on=me, label="m2858a0")


@power(
    "m2858a1",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=5),
    damage=Damage("2d6", 2),
)
def m2858a1(c: Cast) -> None:
    if c.strike():
        c.hit()


_M2858_BLOODIED = "the m2858 is first bloodied"


@power(
    "m2858a2",
    level=2,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=UpTo(2),
    attack=Attack(vs=AC, printed=5),
    damage=Damage("2d6", 2),
    trigger=_M2858_BLOODIED,
    on=Trigger(Bloodied, when=about_me, text=_M2858_BLOODIED),
)
def m2858a2(c: Cast) -> None:
    """m2858a1 once or twice, and `UpTo(2)` is what lets the two swings land
    on different creatures. The line is repeated here rather than fired
    through that row so each target gets its own roll; the damage stays a
    normal one because that is the line being repeated. "First bloodied" needs
    no guard -- `Bloodied` is emitted on the crossing and nowhere else.
    """
    if c.strike():
        c.hit()


_M2858_DROPS = "the m2858 drops to 0 hit points"


@power(
    "m2858a3",
    level=2,
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(1),
    target=NO_TARGET,
    keywords=[Keyword.POISON, Keyword.ZONE],
    trigger=_M2858_DROPS,
    on=Trigger(Dropped, when=about_me, text=_M2858_DROPS),
)
def m2858a3(c: Cast) -> None:
    """What is left of it is a cloud, and its own kind walk through it.

    `c.hazard` would be the whole row but it bites everything standing in the
    zone and the printed line spares demons, so the zone is laid down bare
    and given its teeth here -- including `hazard`'s once-per-turn latch,
    which is a rule of zones rather than of this one.
    """
    zone = c.zone(c.area(), until=When.SONT)
    struck: dict[int, int] = {}

    def bite(who: int) -> None:
        if c.is_kind("demon", on=who) or struck.get(who) == c.world.round:
            return
        struck[who] = c.world.round
        c.flat(5, dtype=DamageType.POISON, on=who)

    def entered(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            bite(ev.actor)

    def began(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor in c.world.zones.occupants(zone):
            bite(ev.actor)

    c.watch(ZoneEntered, entered, until=When.SONT, on=c.me, label="m2858a3")
    c.watch(TurnStart, began, until=When.SONT, on=c.me, label="m2858a3 turn")


# -- m300 -------------------------------------------------------------------


@power(
    "m300a0",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=7),
    damage=Damage("1d6", 6),
)
def m300a0(c: Cast) -> None:
    """The mark is an Effect line, so it lands whether or not the swing did."""
    if c.strike():
        c.hit()
    c.mark()


@power(
    "m300a1",
    level=2,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=REF, printed=5),
    damage=Damage("2d6", 7, kind=LIMITED, half_on_miss=True),
)
def m300a1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.immobilized()
    else:
        c.hit(half=True)
        c.slowed()


@power(
    "m300a2",
    level=2,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m300a2(c: Cast) -> None:
    c.shift(1)


_M300_CROWDED = "an enemy moves to a square adjacent to the m300"


@power(
    "m300a3",
    level=2,
    usage=AT_WILL,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    # The printed line is two halves joined by "or"; only the second one is
    # declarable. An adjacent enemy *shifting* announces `Moved`, which says
    # nothing about what kind of move it was, so the shift half cannot be
    # told from a walk and is left out rather than fired on both.
    trigger="an enemy adjacent to the m300 shifts, or an enemy moves adjacent to it",
    on=Trigger(AdjacencyGained, when=enemy_within(1), text=_M300_CROWDED),
)
def m300a3(c: Cast) -> None:
    c.shift(1)


# -- m3028 ------------------------------------------------------------------


@power(
    "m3028a0",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=8),
    damage=Damage("1d10", 3),
)
def m3028a0(c: Cast) -> None:
    """No range is printed, and melee 1 is what a stat block giving none means."""
    if c.strike():
        c.hit()


@power(
    "m3028a1",
    level=2,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10, long=20),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON, Keyword.WEAPON],
    attack=Attack(vs=AC, printed=6),
    damage=Damage("1d6", 3, kind=LIMITED),
)
def m3028a1(c: Cast) -> None:
    """The secondary attack is a second roll against a different defence, so
    it cannot live in the header; its printed +4 is trimmed by hand the way
    `Attack.bonus_for` trims the header's, or the row would ignore whatever
    scaling the fight is being played on.
    """
    if not c.strike():
        return
    c.hit()
    if c.attack(c.world.scaling.trim(4, c.level), FORT):
        c.damage("2d6", 3, dtype=DamageType.POISON)


@power(
    "m3028a2",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m3028a2(c: Cast) -> None:
    """A standing bonus rather than an action, whatever the section line says.

    The gate is asked at the moment of the roll rather than when the trait is
    armed, because who it is standing beside is the whole condition and it
    changes every turn.
    """
    c.bonus(
        "attack",
        2,
        until=When.ENCOUNTER,
        on=c.me,
        when=lambda _ctx: bool([a for a in c.within(1, side="ally") if a != c.me]),
    )


@power(
    "m3028a3",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m3028a3(c: Cast) -> None:
    """Never off its feet, and never moved against its will.

    Forced movement is `c.immovable`. "Cannot be knocked prone" has no card
    of its own -- nothing refuses a condition before it lands -- so the hold
    carrying it is ended the moment it is announced, which `Effects.apply`
    installs everything ahead of the announcement precisely to allow. The
    bundle a creature gets for dropping to 0 is left alone: ending that one
    would stand it back up out of unconsciousness.
    """
    me = c.me
    c.immovable(until=When.ENCOUNTER, on=me)

    def stay_up(ev: ConditionApplied) -> None:
        if ev.target != me or ev.condition is not Condition.PRONE:
            return
        for eff in list(c.world.effects.of(me)):
            if Condition.PRONE in eff.conditions and not any(
                cond in DOWNED for cond in eff.conditions
            ):
                c.world.effects.end(eff, "m3028a3")

    c.watch(ConditionApplied, stay_up, until=When.ENCOUNTER, on=me, label="m3028a3")


# -- m3029 ------------------------------------------------------------------


@power(
    "m3029a0",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=5),
    damage=Damage("2d6", 3),
)
def m3029a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m3029a1",
    level=2,
    usage=AT_WILL,
    action=MINOR,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    attack=Attack(vs=AC, printed=4),
)
def m3029a1(c: Cast) -> None:
    """All of the damage is ongoing, so there is no declared line to hit with."""
    if c.strike():
        c.ongoing(5, DamageType.POISON)


@power(
    "m3029a2",
    level=2,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10, long=20),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON, Keyword.WEAPON],
    attack=Attack(vs=AC, printed=5),
    damage=Damage("1d6", 3, kind=LIMITED),
)
def m3029a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.ongoing(5, DamageType.POISON)


@power(
    "m3029a3",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m3029a3(c: Cast) -> None:
    """Only the throw against an ongoing poison burn is worse, so the penalty
    is gated on what is being saved against."""
    _aura(
        c,
        1,
        lambda who: who in c.enemies(),
        lambda who: c.penalty(
            "save", 2, on=who, until=When.ENCOUNTER,
            when=lambda ctx: DamageType.POISON in (ctx.get("dtypes") or ()),
        ),
    )


# -- m308 -------------------------------------------------------------------


@power(
    "m308a0",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m308a0(c: Cast) -> None:
    """An aura 1, biting at the end of a turn rather than the start of one --
    `c.hazard` does both ends and entry besides, which this line does not."""
    c.aura(1, until=When.ENCOUNTER)
    me = c.me

    def scour(ev: TurnEnd) -> None:
        if ev.ghost or ev.actor == me or ev.actor not in c.enemies():
            return
        if c.distance(ev.actor) <= 1:
            c.flat(2, on=ev.actor)

    c.watch(TurnEnd, scour, until=When.ENCOUNTER, on=me, label="m308a0")


@power(
    "m308a1",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=5),
    damage=Damage("1d8", 2),
)
def m308a1(c: Cast) -> None:
    if c.strike():
        c.hit()


# -- m3101 ------------------------------------------------------------------


@power(
    "m3101a0",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=9),
    damage=Damage("1d8", 5),
)
def m3101a0(c: Cast) -> None:
    if c.strike():
        c.hit()


def _not_grabbing(world: World, eid: int) -> bool:
    """"Recharge when it does not have a creature grabbed."

    A state, not a moment, which is why it is `recharge_while=` and not a
    `Trigger`: the grab ends when the held creature escapes, or saves, or
    dies, or this creature drops it to do something else. Watching all four
    and re-asking is the fragile way -- miss one and the power is gone for
    the fight. #489.
    """
    return not holds_somebody(world, eid)


@power(
    "m3101a1",
    level=2,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.HEALING],
    attack=Attack(vs=FORT, printed=9),
    damage=Damage("1d8", 4, kind=LIMITED),
    recharge_while=_not_grabbing,
)
def m3101a1(c: Cast) -> None:
    """The grab ends unless a standard action keeps it, and keeping it feeds on
    whoever is held."""
    if not c.strike():
        return
    c.hit()
    victim = c.target
    held = c.grab(until=When.SUSTAIN, sustain=STANDARD)

    def feed() -> None:
        c.damage("2d8", 4, on=victim, detail=c.ref)
        c.heal(5, on=c.me)

    c.on_sustain(held, feed)


@power(
    "m3101a2",
    level=2,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m3101a2(c: Cast) -> None:
    """Whoever it is holding comes along: the shift leaves them a square
    behind it, and a pull of 1 puts them back against it."""
    held = c.world.relations.targets(Relation.GRABBED_BY, c.me)
    if not c.shift(1):
        return
    for victim in held:
        c.pull(1, on=victim)


# -- m4810 ------------------------------------------------------------------


@power(
    "m4810a0",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4810a0(c: Cast) -> None:
    """An aura 1, and inside it an enemy is open to the whole side.

    `c.grants_advantage` hands the advantage to the caster alone and the
    printed line gives it to everybody, so the relation is applied once per
    ally, all on one effect that is torn down when the enemy steps out.
    Membership is kept by the two adjacency events rather than rescanned,
    which is how everything else that cares about standing next to something
    is written.
    """
    c.aura(1, until=When.ENCOUNTER)
    me = c.me
    exposed: dict[int, Effect] = {}

    def open_up(foe: int) -> None:
        if foe in exposed or foe not in c.enemies():
            return
        exposed[foe] = c.world.effects.apply(
            foe,
            me,
            When.ENCOUNTER,
            label="m4810a0",
            relations=[
                (Relation.GRANTS_CA_TO, foe, friend) for friend in (me, *c.allies())
            ],
        )

    def close_up(foe: int) -> None:
        effect = exposed.pop(foe, None)
        if effect is not None:
            c.world.effects.end(effect, "left the aura")

    def arrived(ev: AdjacencyGained) -> None:
        if ev.other == me:
            open_up(ev.actor)

    def departed(ev: AdjacencyLost) -> None:
        if ev.other == me:
            close_up(ev.actor)

    for foe in c.within(1, side="enemy"):
        open_up(foe)
    c.watch(AdjacencyGained, arrived, until=When.ENCOUNTER, on=me, label="m4810a0 in")
    c.watch(AdjacencyLost, departed, until=When.ENCOUNTER, on=me, label="m4810a0 out")


@power(
    "m4810a1",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=5),
    damage=Damage("1d12", 5),
)
def m4810a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m4810a2",
    level=2,
    usage=AT_WILL,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4810a2(c: Cast) -> None:
    """Five squares of shift, ending beside the nearest bloodied enemy.

    The destination is named rather than left to the decider, because the
    printed line names it. When nothing it can reach is actually adjacent to
    that creature it takes the closest square it can, which is the only
    sensible reading of a rush that falls short.
    """
    hurt = [e for e in c.enemies() if c.bloodied(e)]
    if not hurt:
        return
    quarry = min(hurt, key=c.distance)
    where = c.world.get(quarry, Position)
    options = c.world.reachable_squares(c.me, 5)
    if where is None or not options:
        return
    c.shift(5, to=min(options, key=lambda sq: distance(sq, where.square)))


#: The five damage types this creature learns from.
_M4810_ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.THUNDER,
)

_M4810_SCALDED = "the m4810 takes acid, cold, fire, lightning, or thunder damage"


def _scalded(world: World, me: int, ev: DamageApplied) -> bool:
    """None of the ready-made predicates reads a damage type, and this row is
    about nothing else."""
    return ev.target == me and ev.amount > 0 and any(d in _M4810_ELEMENTS for d in ev.types())


@power(
    "m4810a3",
    level=2,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger=_M4810_SCALDED,
    on=Trigger(DamageApplied, when=_scalded, text=_M4810_SCALDED),
)
def m4810a3(c: Cast) -> None:
    """Which type it learns is read off the event, so the row is one line
    rather than five."""
    ev = c.trigger
    if ev is not None:
        for kind in types_of(ev, _M4810_ELEMENTS):
            _resist(c, kind, 10, until=When.ENCOUNTER)


# -- m4862 ------------------------------------------------------------------


@power(
    "m4862a0",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4862a0(c: Cast) -> None:
    """Earth and rock are not in its way.

    `c.phasing` is a movement mode like flying, so it lasts the fight and
    comes off the same way anything else would. The printed line names two
    materials and the board knows one sort of blocking terrain, so the mode
    covers all of it -- and the creature still has to *stop* somewhere it
    could stand, which is the printed rule rather than a limitation.
    """
    c.phasing(until=When.ENCOUNTER)


@power(
    "m4862a1",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4862a1(c: Cast) -> None:
    """Thunder rattles it apart for a moment.

    Four penalties rather than one: a modifier names a single defence, and
    "all defenses" is the four of them. Untyped, so they stack with anything
    else going wrong at the same time -- which `c.penalty` already does.
    """
    me = c.me

    def rattle(ev: DamageApplied) -> None:
        if ev.target != me or DamageType.THUNDER not in ev.types() or not ev.amount:
            return
        for which in ALL_DEFENCES:
            c.penalty(which, 2, until=When.EONT, on=me)

    c.watch(DamageApplied, rattle, until=When.ENCOUNTER, on=me, label="m4862a1")


@power(
    "m4862a2",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=7),
    damage=Damage("1d8", 5),
)
def m4862a2(c: Cast) -> None:
    """"Cannot shift" is `c.cannot_shift`, not `c.immobilized`: it still walks, and
    walking away is what this is meant to cost it."""
    if c.strike():
        c.hit()
        c.cannot_shift()


_M4862_ALLY_HIT = "an enemy hits one of the m4862's allies with a melee attack"


@power(
    "m4862a3",
    level=2,
    usage=Usage.RECHARGE,
    recharge=0,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger=_M4862_ALLY_HIT,
    # `enemy_within(1)` is not in the printed line; it is the row's own melee
    # 1 reach, asked before the offer rather than after, so the creature is
    # not offered a reaction it cannot reach. The ally has no printed range at
    # all and 10 squares stands in for the board.
    on=Trigger(
        Hit,
        when=both(by_melee, ally_within(10), enemy_within(1)),
        text=_M4862_ALLY_HIT,
    ),
    recharge_when=Trigger(Bloodied, about_me,
        "when first bloodied"),
)
def m4862a3(c: Cast) -> None:
    """No attack roll is printed -- the target simply goes down."""
    c.prone()


# -- m497 -------------------------------------------------------------------


@power(
    "m497a0",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m497a0(c: Cast) -> None:
    """A critical takes it apart outright.

    `Hit` is announced before the damage is rolled, so answering it takes the
    rest of the hit points off first and the critical's own damage lands on a
    thing that is already down -- which is the printed order, and is why this
    watches the hit rather than the damage.
    """
    me = c.me

    def shatter(ev: Hit) -> None:
        if ev.target != me or not ev.critical:
            return
        health = c.world.get(me, Health)
        if health is not None and health.hp > 0:
            c.flat(health.hp, on=me)

    c.watch(Hit, shatter, until=When.ENCOUNTER, on=me, label="m497a0")


@power(
    "m497a1",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=6),
    damage=Damage("2d6", 2),
)
def m497a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m497a2",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=REF, printed=4),
)
def m497a2(c: Cast) -> None:
    if c.strike():
        c.grab(dc=18)


# -- m5025 ------------------------------------------------------------------


@power(
    "m5025a0",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m5025a0(c: Cast) -> None:
    """Turning your back on it costs you.

    `leaves_me_out` is the predicate a mark wants and it reads the whole
    target list of one power use, so a burst that catches this creature does
    not count as ignoring it. The bonuses are gated on the offender rather
    than applied flat, because they are against that enemy alone.
    """
    me = c.me

    def slighted(ev: AttackDeclared) -> None:
        if ev.attacker == me or not c.marked(on=ev.attacker):
            return
        if not leaves_me_out(c.world, me, ev):
            return
        offender = ev.attacker
        for what in ("attack", "damage"):
            c.bonus(
                what,
                4,
                until=When.EONT,
                on=me,
                when=lambda ctx, foe=offender: ctx.get("target") == foe,
            )

    c.watch(AttackDeclared, slighted, until=When.ENCOUNTER, on=me, label="m5025a0")


@power(
    "m5025a1",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=7),
    damage=Damage("2d4", 4),
)
def m5025a1(c: Cast) -> None:
    """The mark is an Effect line and lands whether or not the swing did."""
    if c.strike():
        c.hit()
    c.mark()


@power(
    "m5025a2",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(5, long=10),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=7),
    damage=Damage("1d6", 4),
)
def m5025a2(c: Cast) -> None:
    if c.strike():
        c.hit()


_M5025_OPENING = "a bloodied enemy attacks the m5025 or an adjacent ally of the m5025"


def _bloodied_enemy_swings(world: World, me: int, ev: AttackDeclared) -> bool:
    """Written out because no ready-made predicate reads the attacker's
    health, and being bloodied is half of this printed sentence."""
    if team(world, ev.attacker) is team(world, me):
        return False
    if not bloodied(world, ev.attacker):
        return False
    if ev.target == me:
        return True
    return team(world, ev.target) is team(world, me) and adjacent(world, me, ev.target)


@power(
    "m5025a3",
    level=2,
    usage=ENCOUNTER,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=7),
    damage=Damage("2d4", 4),
    trigger=_M5025_OPENING,
    on=Trigger(AttackDeclared, when=_bloodied_enemy_swings, text=_M5025_OPENING),
)
def m5025a3(c: Cast) -> None:
    """m5025a1, with a stun on top. The line is repeated rather than fired
    through that row because `use` reports whether the power went off and not
    whether it landed, and the stun needs to know. Its Effect line comes too:
    "uses" means the whole row, mark included.
    """
    if c.strike():
        c.hit()
        c.stunned(until=When.EOTNT)
    c.mark()


# -- m77 --------------------------------------------------------------------


@power(
    "m77a0",
    level=2,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=8),
    damage=Damage("1d6", 2),
)
def m77a0(c: Cast) -> None:
    """The extra die against something already down is a second expression, so
    it is rolled in the body and the header keeps the line that rescales."""
    if c.strike():
        c.hit()
        if c.is_(Condition.PRONE):
            c.damage("1d6", hit=c.result)


@power(
    "m77a1",
    level=2,
    usage=AT_WILL,
    action=MINOR,
    once_per_round=True,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=FORT, printed=3),
)
def m77a1(c: Cast) -> None:
    """Knocks down and does nothing else, which is what sets up m77a0."""
    if c.strike():
        c.prone()


@power(
    "m77a2",
    level=2,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m77a2(c: Cast) -> None:
    """`c.basic` swings whatever this creature's basic attack is, so what
    `m77a0` does on a hit comes with it."""
    ring = c.aura(1, until=When.ENCOUNTER)
    _tolls(
        c, ring, lambda who: who in c.enemies(), lambda who: c.basic(on=who), on_entry=False
    )
