"""Cleric feats.

The useful thing about this list is that most of its prerequisites name
the power the feat rides on **by ref** -- `has p1455`, `has p7885`. So
"when you use your healing word" is not a naming gap at all: it is
`Trigger(PowerUsed, ...)` against a ref the brief handed over, and five
rows that would otherwise be unwritable simply work.

`PowerUsed` is announced before the body runs, which is right here --
every one of these pays out *alongside* the power rather than reading
what it did.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    FORT,
    PERSONAL,
    REF,
    SELF,
    WILL,
    ActionType,
    Cast,
    DamageType,
    Health,
    Hit,
    Miss,
    PowerUsed,
    Trigger,
    When,
    power,
)
from combat_engine.engine.query import allies, distance_between


def _i_used(ref: str):  # noqa: ANN202
    """You used that one row, named by its ref."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


@power("f1495", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1455",
       on=Trigger(PowerUsed, _i_used("p1455"), "you use p1455"))
def f1495(c: Cast) -> None:
    """**You** regain the hit points, not the target."""
    c.heal(c.str_mod, on=c.me)


@power("f1508", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1455",
       on=Trigger(PowerUsed, _i_used("p1455"), "you use p1455"))
def f1508(c: Cast) -> None:
    """The target of that power, which `PowerUsed` carries -- targets are
    chosen before the body runs, so `ev.targets` is trustworthy here
    even though what the body *does* is not yet."""
    for who in c.trigger.targets:
        for defence in (AC, FORT, REF, WILL):
            c.bonus(defence, c.cha_mod, on=who, until=When.EONT,
                    kind="power", once=True)


@power("f1507", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p7885",
       on=Trigger(PowerUsed, _i_used("p7885"), "you use p7885"))
def f1507(c: Cast) -> None:
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, c.cha_mod, on=c.me, until=When.EONT, kind="power")


@power("f1499", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1450 and the attack hits",
       on=Trigger(PowerUsed, _i_used("p1450"), "you use p1450"))
def f1499(c: Cast) -> None:
    """One ally within 5 spends a surge. Which ally is a choice the
    scorer cannot weigh, so the most hurt one is taken -- that is what
    the sentence is for."""
    near = [
        a for a in allies(c.world, c.me)
        if distance_between(c.world, c.me, a) <= 5
    ]
    if near:
        c.surge(on=min(near, key=lambda a: c.world.get(a, Health).hp))


@power("f1505", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1505(c: Cast) -> None:
    """Temporary hit points for **any ally** that hits an enemy under a
    named racial power's effect.

    Both halves of the old marker were already sayable. A trait's
    `c.watch(Hit)` hears every blow on the board, whoever threw it --
    only a *declared* trigger is narrowed to the caster. And an effect's
    label is the ref of the row that laid it, so `c.suffering("p1831",
    by=)` is "under the effect of **your** p1831" exactly.

    The hit points go to the ally that struck, not to the cleric.
    """
    me = c.me

    def struck(ev: Hit) -> None:
        if ev.attacker == me or ev.attacker not in allies(c.world, me):
            return
        if ev.target in c.suffering("p1831", by=me):
            c.temp_hp(c.cha_mod, on=ev.attacker)

    c.watch(Hit, struck, until=When.ENCOUNTER, on=me)


@power("f1498", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1452 and the attack misses",
       on=Trigger(PowerUsed, _i_used("p1452"), "you use p1452"))
def f1498(c: Cast) -> None:
    """The miss is the enemy's attack failing rather than this power's
    own, so it carries the enemy's ref and cannot be gated on p1452.
    `PowerUsed` fires before the body -- before the reroll -- so a
    one-shot watcher armed here is on the attack the racial power was
    answering. The ally is the most hurt one within 5, as f1499 picks."""
    me = c.me

    def missed(ev: Any) -> None:
        if ev.target != me:
            return
        near = [
            a for a in allies(c.world, me)
            if distance_between(c.world, me, a) <= 5
        ]
        if near:
            c.surge(on=min(near, key=lambda a: c.world.get(a, Health).hp))

    c.watch(Miss, missed, on=me, until=When.EOT, once=True)


@power("f1500", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, 
       trigger="you use p1448",
       on=Trigger(PowerUsed, _i_used("p1448"), "you use p1448"))
def f1500(c: Cast) -> None:
    """Narrows a racial power's blast to enemies only and pays its allies
    temporary hit points.

    **The narrowing is written, and this paragraph said it was not.** It
    read *"the narrowing stays dropped -- nothing rewrites another row's
    target line"*, which was true until `#1497` put the clause in
    `p1448`'s own body: `if c.target in c.allies() and (c.feat("f1500")
    or c.feat("f2176")): return`. Measured -- with this feat held, firing
    `p1448` against an ally emits **nothing**, and against a foe emits
    the full `AttackDeclared/AttackRolled/Hit/DamageRolled/DamageApplied`
    run; without it the ally is struck. `#550`'s convention, and in this
    case the only correct route, for the reason `p1448`'s own comment
    gives.

    `#1412` listed this row as needing `declined_clause=`. It needs no
    marker at all -- it carries none, and the clause it was said to be
    declining is implemented.

    **`implemented_in=("p1448",)` is deliberately NOT added**, which is
    the half worth recording. `audit.py`'s branch for that marker does
    not fire the row *at all* -- *"a row that also points elsewhere has
    no part left here to fire"* -- and this row does: the temporary hit
    points below are its own, and they would stop being audited.

    Keeping `p1448` as `EACH_CREATURE` with the ally merely not struck is
    also what keeps the second half exact rather than approximate.
    `PowerUsed.targets` intersected with this cleric's side **is**
    "allies within the blast", which no other reading of the board gives,
    a blast being a quarter of the squares within its size.

    Targets are chosen before the body runs, so `ev.targets` is
    trustworthy in the window `PowerUsed` opens.

    **`AT_WILL`, not `ENCOUNTER`, and `lint.py` named it.** A declared
    trigger is skipped by `turns.arm_traits`, so an encounter usage is
    spent on the row's first firing -- and this card prints no limit.
    `f2176`, the sibling feat on the same racial power, already had it
    right. Immaterial in play today, because `p1448` is itself an
    encounter power and so fires once a fight anyway; wrong the moment
    anything grants a second use of it, which is exactly the silent
    narrowing the component rules describe. #1497."""
    friends = set(allies(c.world, c.me))
    for who in c.trigger.targets:
        if who in friends:
            c.temp_hp(c.str_mod, on=who)


@power("f1087", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1589",
       on=Trigger(PowerUsed, _i_used("p1589"), "you use p1589"))
def f1087(c: Cast) -> None:
    """Radiant on the first undead struck while a Channel Divinity row's
    bonus is live.

    "An attack for which you gained a bonus from `p1589`" was left
    waiting on an announcement that a particular modifier had been
    spent, and there will not be one -- `Mods` records the number and
    its kind, not the act. But the bonus is `once=True` and runs to the
    end of the next turn, so the *window* answers the same sentence: the
    first roll inside it is the one that spent it. `cleric_b`'s f2007
    made this judgement first and it is made the same way here.

    `p1589` carries `group=CHANNEL_DIVINITY`, so the once-a-fight limit
    is the group's and this row counts nothing of its own.
    """
    me = c.me
    paid: list[int] = []

    def struck(ev: Hit) -> None:
        if ev.attacker != me or paid:
            return
        paid.append(1)
        if c.is_kind("undead", on=ev.target):
            c.flat(5, dtype=DamageType.RADIANT, on=ev.target)

    c.watch(Hit, struck, until=When.EONT, on=me)


def _p146_damage(ctx: dict[str, Any]) -> bool:
    """Damage stamped by p146, including the "(half)" a miss carries."""
    ref = str(ctx.get("power") or "")
    return ref == "p146" or ref.startswith("p146 ")


@power("f1089", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1089(c: Cast) -> None:
    """A trait: the row prints no trigger of its own, so `c.watch` carries
    the rider and the row is armed once.

    `Miss` is announced inside `c.strike()`, above the body's miss branch,
    so the suppression laid here is in place before any miss damage is
    dealt. `deal_damage` stamps half damage as `"<ref> (half)"`, which is
    why the gate accepts that form as well as the bare ref. The
    immobilisation is p146's *hit* line and never reaches a miss.
    """
    me = c.me

    def missed(ev: Miss) -> None:
        if ev.attacker != me or ev.power != "p146":
            return
        c.bonus("no_miss_damage", 1, on=ev.target, until=When.EOT,
                when=_p146_damage)
        c.push(c.cha_mod, on=ev.target)

    c.watch(Miss, missed, until=When.ENCOUNTER)
