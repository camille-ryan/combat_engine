"""Monk, level 2: the utilities.

Three rows are missing from this file and the omissions are deliberate --
see the batch report. Everything here that prints a Trigger declares it with
`on=`, since `trigger=` on its own is prose nothing reads.
"""

from __future__ import annotations

from combat_engine.engine import (
    AC,
    DAILY,
    ENCOUNTER,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    AttackDeclared,
    Cast,
    Health,
    Keyword,
    Trigger,
    When,
    both,
    by_me,
    by_melee,
    by_ranged,
    get,
    power,
    targets_me,
)
from combat_engine.engine.events import (
    AttackRolled,
    DamageApplied,
    ForcedMove,
    Hit,
    Miss,
    PowerResolved,
)
from combat_engine.engine.triggers import would_hit_me

from .level_0 import FLURRIES

STANCE_KW = [Keyword.STANCE]


def _melee(ctx: dict) -> bool:
    """Was the power that rolled this damage a melee one?

    The damage context carries no `attacker` and no `ranged`, so the reach
    has to be looked up off the row.
    """
    p = get(ctx.get("power", ""))
    return p is not None and p.reach.kind in ("melee", "close_burst", "close_blast")


@power(
    "p11214",
    level=2,
    cls="monk",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
)
def p11214(c: Cast) -> None:
    """Standing on liquid is a way of moving, so it is granted as a mode
    for the turn alongside the free run over rough ground."""
    c.ignores_difficult(until=When.EOT)
    c.mode("swim", c.speed_of(), until=When.EOT)
    c.move(c.speed_of())


@power(
    "p13144",
    level=2,
    cls="monk",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*STANCE_KW, Keyword.PSIONIC],
)
def p13144(c: Cast) -> None:
    """**"Unarmed" is gated now, and "the damage context carries no
    weapon" was false.** `resolve.py` puts both `weapon` and
    `group` in it, and the comment directly above that line records the
    parameter having been present and simply never reaching the context
    -- the same gap, found the same way, fixed before this note was
    written. #1341.

    `group == "unarmed"` is the tree's own spelling for it:
    `chargen.UNARMED` and `w3678` both file under that group, and
    `feats/defenders_b.py` asks the same question of a held weapon.

    Still melee-**and**-unarmed, both: the card says "your unarmed melee
    attacks", so dropping either half widens it. `_melee` looks the reach
    up off the row because the damage context carries no `ranged`, which
    is its own docstring's point.
    """
    posture = c.stance()
    held = c.bonus(
        "damage",
        c.str_mod,
        on=c.me,
        until=When.ENCOUNTER,
        when=lambda ctx: _melee(ctx) and ctx.get("group") == "unarmed",
    )
    if held is not None:
        posture.on_end.append(lambda: c.world.effects.end(held, "stance ended"))


@power(
    "p13145",
    level=2,
    cls="monk",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
)
def p13145(c: Cast) -> None:
    far = c.speed_of() + c.wis_mod
    c.mode("fly", far, until=When.EOT)
    c.move(far)


@power(
    "p15983",
    level=2,
    cls="monk",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="you are hit by a ranged weapon attack",
    on=Trigger(AttackRolled, both(would_hit_me, by_ranged), "you are hit by a ranged attack"),
)
def p15983(c: Cast) -> None:
    """Superior cover is +5 to AC and Reflex, gated on the attack being a
    ranged one -- which the attack context does carry."""
    for defence in (AC, REF):
        c.bonus(
            defence, 5, on=c.me, until=When.SONT, kind="cover",
            when=lambda ctx: bool(ctx.get("ranged")),
        )

    def sidestep(ev: Miss) -> None:
        if ev.target == c.me and by_ranged(c.world, c.me, ev):
            c.shift(1)

    c.watch(Miss, sidestep, until=When.SONT, waits=True)


@power(
    "p16146",
    level=2,
    cls="monk",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="you hit an enemy with a melee attack",
    on=Trigger(Hit, both(by_me, by_melee), "you hit an enemy with a melee attack", creature=True),
)
def p16146(c: Cast) -> None:
    """Total concealment against one creature is written as being invisible
    to it; the printed line ends it on the first damage the monk takes."""
    foe = getattr(c.trigger, "target", None)
    c.shift(3)
    if foe is None:
        return
    veil = c.invisible(to=foe, on=c.me, until=When.SONT)

    def seen(ev: DamageApplied) -> None:
        if ev.target == c.me and ev.amount > 0 and veil is not None:
            c.world.effects.end(veil, "took damage")

    c.watch(DamageApplied, seen, until=When.SONT, once=True)


@power(
    "p16147",
    level=2,
    cls="monk",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*STANCE_KW, Keyword.PSIONIC],
)
def p16147(c: Cast) -> None:
    """The stance's second stat block is a row of its own, gated on this
    one being up.

    **The Perception bonus is written now, and it was never narrative.**
    The old note called it that; a skill check is a roll this engine makes,
    `combat_engine/dc.py` holds 90 numbers for it, and
    `c.bonus("skill:perception", ...)` is the key several rows already
    use. A `narrative=` marker is for a clause with no combat meaning, and
    a +5 to a roll the engine rolls is not one. #1341.
    """
    c.stance()
    c.bonus("skill:perception", 5, on=c.me, until=When.STANCE, kind="power")


@power(
    "p16149",
    level=2,
    cls="monk",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="an enemy attacks you",
    on=Trigger(AttackDeclared, targets_me, "an enemy attacks you"),
)
def p16149(c: Cast) -> None:
    c.temp_hp(c.dex_mod, on=c.me)
    foe = getattr(c.trigger, "attacker", None)
    if foe is not None:
        c.grants_advantage(on=foe, to="me", until=When.EONT)


@power(
    "p7457",
    level=2,
    cls="monk",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="you are pulled, pushed, or slid",
    on=Trigger(ForcedMove, targets_me, "you are pulled, pushed, or slid"),
)
def p7457(c: Cast) -> None:
    """Refusing the shove is the whole power: the interrupt cancels the
    forced move and spends the same distance as a shift."""
    far = getattr(c.trigger, "squares", 0)
    c.cancel()
    if far > 0:
        c.shift(far)


@power(
    "p7458",
    level=2,
    cls="monk",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
)
def p7458(c: Cast) -> None:
    """The damage bonus is owed only once the temporary hit points are
    gone, so it waits on the damage that finishes them."""
    c.temp_hp(c.wis_mod, on=c.me)

    def emptied(ev: DamageApplied) -> None:
        if ev.target != c.me:
            return
        pool = c.world.get(c.me, Health)
        if pool is not None and pool.temp <= 0:
            c.bonus(
                "damage", c.wis_mod, on=c.me, until=When.EONT,
                once=True, when=_melee,
            )

    c.watch(DamageApplied, emptied, until=When.EONT, once=True)


def _used_a_flurry(world: object, me: int, ev: object) -> bool:
    """"You use your <class feature> power" -- whichever of the five it is.

    `PowerResolved` names the row, so the question is membership in the
    set the class page prints; the monk knows exactly one of them.
    """
    return getattr(ev, "actor", None) == me and getattr(ev, "power", "") in FLURRIES


@power(
    "p11215",
    level=2,
    cls="monk",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
    trigger="you use your class feature's attack and its trigger resolves",
    on=Trigger(
        PowerResolved,
        _used_a_flurry,
        "you use your class feature's attack and its trigger resolves",
    ),
)
def p11215(c: Cast) -> None:
    """Step away and do it again.

    Refused for a long while for naming a class feature nothing had
    declared. Five rows are that feature -- one per printed option -- and
    the row does not choose between them: the event says which one the
    monk just used, which is by definition the one it knows.

    `reentrant=True` is the second use. Without it the once-a-round rider
    every one of the five carries would refuse the repeat, which is the one
    thing this row exists to cause.

    Triggered on `PowerResolved`, so the repeat really does come second.
    It used to answer `PowerUsed`, which `dsl.use` announces *before*
    running the body -- the only event available at the time -- and the
    printed order of first-then-repeat came out repeat-then-first. The
    card's own wording is the giveaway: "and resolve the effects of the
    power that triggered it".

    The triggering hit is still fetched off the log rather than handed on
    as `c.trigger`: the five read `c.trigger.target` to tell a fresh
    victim from the one the attack already caught, and giving them this
    row's own trigger would tell all five that every victim was fresh.
    """
    from combat_engine.engine.dsl import use

    ref = getattr(c.trigger, "power", "")
    if ref not in FLURRIES:
        return
    c.shift(max(1, c.speed_of() // 2))
    struck = next(
        (
            ev
            for ev in reversed(c.world.bus.log)
            if isinstance(ev, Hit) and ev.attacker == c.me
        ),
        None,
    )
    use(c.world, c.me, ref, trigger=struck, reentrant=True)
