"""Assassin, level 9."""

from __future__ import annotations

from combat_engine.engine import (
    DAILY,
    DEX,
    FORT,
    ONE_CREATURE,
    REF,
    STANDARD,
    WILL,
    Attack,
    Cast,
    DamageApplied,
    Keyword,
    Melee,
    When,
    power,
)


@power(
    "p9435",
    level=9,
    cls="assassin",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.IMPLEMENT, Keyword.RELIABLE, Keyword.SHADOW],
    attack=Attack(DEX, vs=REF),
)
def p9435(c: Cast) -> None:
    """The Special, sustaining it as a minor action for a plain grab, is a second cost for
    one sustain and has nowhere to go."""
    victim = c.target
    if victim is None or not c.strike():
        return
    held = c.grab(on=victim, escape_penalty=5)
    if held is None:
        return
    c.penalty("attack", 2, on=victim, onto=held, when=lambda ctx: ctx.get("target") == c.me)
    c.sustained(held, cost=STANDARD, then=lambda: c.damage("2d10", c.dex_mod, on=victim))
    held.on_end.append(lambda: c.damage("1d10", c.dex_mod, on=victim))


@power(
    "p9436",
    level=9,
    cls="assassin",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.SHADOW, Keyword.WEAPON],
    attack=Attack(DEX, vs=FORT),
)
def p9436(c: Cast) -> None:
    """The Effect line stands whether the swing lands or not, so the watch is
    armed outside the branch."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
    else:
        c.half_damage(c.w(2), c.dex_mod)

    def backlash(ev: DamageApplied) -> None:
        if ev.target == c.me and ev.source in c.enemies():
            c.flat(5, on=victim)

    c.watch(DamageApplied, backlash, until=When.ENCOUNTER)


@power(
    "p9437",
    level=9,
    cls="assassin",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.ILLUSION, Keyword.SHADOW, Keyword.WEAPON],
    attack=Attack(DEX, vs=WILL),
)
def p9437(c: Cast) -> None:
    """"The target cannot see you" is the same held state as being invisible,
    pointed at one creature and ended by a save."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(3), c.dex_mod)
    else:
        c.half_damage(c.w(3), c.dex_mod)
    c.invisible(to=victim, on=c.me, until=When.SAVE_ENDS)
