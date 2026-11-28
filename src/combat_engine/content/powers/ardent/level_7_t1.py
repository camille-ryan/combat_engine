"""Ardent, level 7: the at-will that spoils the target's damage rolls."""

from __future__ import annotations

from combat_engine.content.powers.augment import augment
from combat_engine.engine import (
    AC,
    AT_WILL,
    CHA,
    MELEE,
    ONE_CREATURE,
    RANGED,
    STANDARD,
    Attack,
    Cast,
    Keyword,
    Melee,
    Powers,
    When,
    power,
)


@power(
    "p12958",
    level=7,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
)
def p12958(c: Cast) -> None:
    """The unaugmented line is 1[W] with no ability modifier; the rider is
    the whole point of it. Augment 2 buys the modifier, a second die and a
    flat damage penalty in place of the rider.

    **Augment 1 is offered now, and its own note had the diagnosis right
    and the conclusion wrong.** It said *"the target's basic attacks deal
    half damage"* cannot be written because `query.deals_half` reads
    `Condition.WEAKENED` off the **creature** rather than off the attack.
    That is true of the condition and not of the verb:
    `c.deals_half(when=)` takes a predicate over the damage context, and
    `p12947`'s Augment 2 -- the mirror clause, *not* a basic attack -- has
    been written that way since `#1303`. This is its complement.

    `is_basic` is `p12947`'s `not_basic` negated, and it has to read
    `Powers` the same way for the same reason: a monster points
    `Powers.basic` at one of its own rows, so "a basic attack" is what the
    creature's basic actually *is* and not a fixed pair.
    """
    spent = augment(c, 1, 2)
    victim = c.target
    if victim is None or not c.strike():
        return
    if spent >= 2:
        c.damage(c.w(2), c.cha_mod)
        c.penalty("damage", c.con_mod, until=When.EONT)
        return
    if spent:
        c.damage(c.w(), c.cha_mod)

        def is_basic(ctx: dict) -> bool:
            known = c.world.get(victim, Powers)
            basics = {MELEE, RANGED}
            if known is not None:
                basics |= {known.basic, *known.instead_of_basic("opportunity")}
            return ctx.get("power") in basics

        c.deals_half(on=victim, until=When.EONT, when=is_basic)
        return
    c.damage(c.w())
    c.damage_disadvantage(until=When.SONT)
