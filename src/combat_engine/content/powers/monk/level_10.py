"""Monk, level 10: the utilities."""

from __future__ import annotations

from combat_engine.engine import (
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    PERSONAL,
    SELF,
    Cast,
    Condition,
    DamageType,
    Effect,
    Keyword,
    Trigger,
    When,
    about_me,
    both,
    by_me,
    by_melee,
    get,
    power,
    targets_me,
)
from combat_engine.engine.events import DamageRolled, Dropped, Hit, TurnStart
from combat_engine.engine.movement import stand as get_up
from combat_engine.engine.query import types_of

STANCE_KW = [Keyword.STANCE]

ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.THUNDER,
)


def _fire(ctx: dict) -> bool:
    p = get(ctx.get("power", ""))
    return p is not None and Keyword.FIRE in p.keywords


def _ends_with(c: Cast, posture: Effect, held: Effect | None) -> None:
    if held is not None:
        posture.on_end.append(lambda: c.world.effects.end(held, "stance ended"))


@power(
    "p11231",
    level=10,
    cls="monk",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING, Keyword.PSIONIC],
)
def p11231(c: Cast) -> None:
    c.surge(on=c.me, bonus=c.roll("2d6"))


@power(
    "p11232",
    level=10,
    cls="monk",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="you are prone at the start of your turn",
    on=Trigger(TurnStart, about_me, "your turn starts"),
)
def p11232(c: Cast) -> None:
    """Standing up is the rule the stand action follows; the prone
    half of the printed trigger is asked here, since no predicate reads a
    condition off the creature being offered the row."""
    if c.is_(Condition.PRONE, on=c.me):
        get_up(c.world, c.me)


@power(
    "p13176",
    level=10,
    cls="monk",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="an attack that deals a specific damage type hits you",
    on=Trigger(DamageRolled, lambda w, me, ev: ev.target == me and bool(types_of(ev)),
               "you are about to take typed damage"),
)
def p13176(c: Cast) -> None:
    """Declared on the damage rather than on the hit: the type is not known
    until the damage is rolled, and this row is entirely about the type."""
    for kind in types_of(c.trigger):
        c.resist(3 + c.wis_mod, kind, until=When.EONT)


@power(
    "p13177",
    level=10,
    cls="monk",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
)
def p13177(c: Cast) -> None:
    c.resist(5, until=When.EONT)


@power(
    "p13178",
    level=10,
    cls="monk",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING, Keyword.PSIONIC],
    trigger="you hit an enemy with a melee attack",
    on=Trigger(Hit, both(by_me, by_melee), "you hit an enemy with a melee attack", creature=True),
)
def p13178(c: Cast) -> None:
    c.heal(5 + c.wis_mod, on=c.me)


@power(
    "p13179",
    level=10,
    cls="monk",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*STANCE_KW, Keyword.PSIONIC],
)
def p13179(c: Cast) -> None:
    posture = c.stance()

    def early(ev: TurnStart) -> None:
        if ev.actor == c.me and not ev.ghost:
            c.save(on=c.me, bonus=-3)

    _ends_with(c, posture, c.watch(TurnStart, early, until=When.ENCOUNTER))


@power(
    "p16174",
    level=10,
    cls="monk",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ELEMENTAL, Keyword.PSIONIC],
    trigger="you take acid, cold, fire, lightning, or thunder damage",
    on=Trigger(DamageRolled,
               lambda w, me, ev: ev.target == me and bool(types_of(ev, ELEMENTS)),
               "you are about to take elemental damage"),
)
def p16174(c: Cast) -> None:
    """The aftereffect hangs off the first resistance ending, which is the
    only moment "afterwards" happens."""
    for kind in types_of(c.trigger, ELEMENTS):
        held = c.resist(5, kind, until=When.SONT)
        if held is not None:
            held.on_end.append(lambda k=kind: c.resist(3, k, until=When.ENCOUNTER))


@power(
    "p16175",
    level=10,
    cls="monk",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*STANCE_KW, Keyword.ELEMENTAL, Keyword.PSIONIC],
)
def p16175(c: Cast) -> None:
    posture = c.stance()
    _ends_with(c, posture, c.bonus("speed", 2, on=c.me, until=When.ENCOUNTER, kind="power"))
    _ends_with(
        c, posture,
        c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, when=_fire, kind="power"),
    )


@power(
    "p16176",
    level=10,
    cls="monk",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="you hit an enemy with a melee attack",
    on=Trigger(Hit, both(by_me, by_melee), "you hit an enemy with a melee attack", creature=True),
)
def p16176(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    held = c.mark(on=foe, until=When.ENCOUNTER)
    if held is None:
        return

    def gone(ev: Dropped) -> None:
        if ev.actor == foe:
            c.world.effects.end(held, "dropped to 0")

    c.watch(Dropped, gone, until=When.ENCOUNTER, once=True)


@power(
    "p7469",
    level=10,
    cls="monk",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="you take damage",
    on=Trigger(DamageRolled, targets_me, "you are about to take damage"),
)
def p7469(c: Cast) -> None:
    """`DamageRolled` carries a mutable amount, which is where "the damage
    is reduced by N" is written."""
    ev = c.trigger
    if ev is None:
        return
    c.spare_damage(10 + c.wis_mod, ev=ev)


@power(
    "p7470",
    level=10,
    cls="monk",
    usage=AT_WILL,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
)
def p7470(c: Cast) -> None:
    """Climbing is a mode, granted for the turn the climb happens in."""
    c.mode("climb", c.speed_of(), until=When.EOT)
    c.move(c.speed_of())
