"""Monk, level 7: encounter attacks, two stat blocks apiece."""

from __future__ import annotations

from combat_engine.engine import (
    DEX,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    ONE_CREATURE,
    REF,
    STANDARD,
    Attack,
    Cast,
    CloseBurst,
    Condition,
    DamageType,
    Gear,
    Keyword,
    Melee,
    Ranged,
    UpTo,
    When,
    World,
    power,
)
from combat_engine.engine.events import AttackDeclared, ConditionEnded
from combat_engine.engine.types import ActionType

# Psionic is printed on every one of these cards and the constant
# omitted it, so 28 rows declared half their keyword line -- the
# `MARTIAL_WEAPON` idiom the fighter files use, missing its source.
# #486.
PSIONIC_IMPLEMENT = [Keyword.PSIONIC, Keyword.IMPLEMENT]


def _hand_free(world: World, eid: int) -> bool:
    """"Requirement: you must have at least one hand free"."""
    gear = world.get(eid, Gear)
    if gear is None:
        return True
    if gear.shield or len(gear.melee) > 1:
        return False
    return gear.main is None or not gear.main.two_handed


@power(
    "p11224",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p11224(c: Cast) -> None:
    if c.strike():
        c.damage("2d6", c.dex_mod)
        c.dazed(until=When.EONT)


@power(
    "p11226",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p11226(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.dex_mod)
        c.push(c.str_mod)


@power(
    "p13163",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.LIGHTNING, Keyword.TELEPORTATION,
              Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p13163(c: Cast) -> None:
    if c.strike():
        c.damage("2d10", c.dex_mod, dtype=DamageType.LIGHTNING)
        c.push(2)
        if c.wielding("mace") or c.wielding("staff"):
            c.penalty(
                "attack", c.con_mod, until=When.EONT,
                when=lambda ctx: ctx.get("target") == c.me,
            )
        else:
            c.penalty("attack", 2, until=When.EONT)


@power(
    "p13165",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p13165(c: Cast) -> None:
    """The secondary burst is wider than the header's, so the whole power
    is resolved in the first body call: the second ring is found by range
    rather than by the declared target list.

    The secondary Hit line is dice-free and stays `c.damage`: it is rolled
    against its own target, so it is that attack's damage roll and the
    implement's enhancement applies, exactly as on the primary. #1225."""
    if not c.first:
        return
    inner = [f for f in c.targets if c.can_see(f)]
    for foe in inner:
        if c.strike(on=foe):
            c.damage("1d8", c.dex_mod, on=foe)
    for foe in c.within(2, side="enemy"):
        if foe in c.targets or not c.can_see(foe):
            continue
        if c.strike(on=foe):
            c.flat(c.dex_mod, on=foe)
            c.push(2, on=foe)


@power(
    "p13167",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=FORT),
)
def p13167(c: Cast) -> None:
    """Standing up is the prone condition ending, which is the only moment
    the printed opening exists."""
    if c.strike():
        c.damage("2d6", c.dex_mod)
        c.prone()
        victim = c.target

        def rose(ev: ConditionEnded) -> None:
            if ev.target == victim and ev.condition is Condition.PRONE:
                c.provoke(c.me, on=victim, why="stood up")

        c.watch(ConditionEnded, rose, until=When.EONT, once=True)


@power(
    "p13169",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p13169(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.dex_mod)
        crowd = [a for a in c.allies() if a != c.me and c.adjacent_to(c.target, a)]
        if crowd:
            c.flat(2 * len(crowd), hit=c.result)


@power(
    "p13225",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p13225(c: Cast) -> None:
    if c.strike():
        c.damage("2d10", c.dex_mod)
        c.slide(3, anchor=c.here)


@power(
    "p15987",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=FORT),
)
def p15987(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.dex_mod)

        def retort(ev: AttackDeclared) -> None:
            if ev.target == c.me and ev.attacker != c.me and c.adjacent(ev.attacker):
                c.damage("1d8", 0, on=ev.attacker)

        c.watch(AttackDeclared, retort, until=When.SONT, action=ActionType.FREE)


@power(
    "p16163",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.THUNDER, Keyword.ELEMENTAL, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p16163(c: Cast) -> None:
    if c.strike():
        c.damage("2d10", c.dex_mod, dtype=DamageType.THUNDER)
    if not c.last:
        return
    for near in c.within(1, side="other"):
        c.condition(Condition.DEAFENED, on=near, until=When.EONT)


@power(
    "p16166",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FIRE, Keyword.ELEMENTAL, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p16166(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.dex_mod, dtype=DamageType.FIRE)
    else:
        spare = [f for f in c.within(5, side="enemy") if f != c.target]
        if spare:
            unlucky = c.choose(spare, "who catches the stray flame")
            if unlucky is not None:
                c.damage("1d8", 0, dtype=DamageType.FIRE, on=unlucky)


@power(
    "p16168",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
    requires=_hand_free,
    requires_text="needs at least one hand free",
)
def p16168(c: Cast) -> None:
    """**The escape penalty is written now.** The old note said it "has no
    modifier key to write to", and `"escape"` is one of `c.penalty`'s keys
    with fourteen callers in the tree; `escape.attempt` reads it. #1341.

    No `once=`, deliberately: this card's penalty lasts "until the end of
    your next turn" rather than being spent on the first attempt, which is
    the distinction `p13806` turns on -- and `c.bonus` refuses `once=` for
    this key anyway, because it has no spend moment.
    """
    if c.strike():
        c.damage("2d6", c.dex_mod)
        c.grab()
        c.penalty("escape", c.str_mod, on=c.target, until=When.EONT)


@power(
    "p7465",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=UpTo(2),
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=REF),
)
def p7465(c: Cast) -> None:
    if c.strike():
        c.damage("2d6", c.dex_mod)
        c.shift(1)


@power(
    "p7466",
    level=7,
    cls="monk",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_IMPLEMENT, Keyword.FULL_DISCIPLINE],
    attack=Attack(DEX, vs=FORT),
)
def p7466(c: Cast) -> None:
    """The secondary burst is centred on the primary target, so it is found
    by measuring from that creature after the slide."""
    if c.strike():
        c.damage("2d10", c.dex_mod)
        c.slide(c.wis_mod)
        victim = c.target
        for other in c.within(1, of=victim, side="any"):
            if other in (victim, c.me):
                continue
            if c.strike(on=other):
                c.prone(on=other)
