"""The avenger's oath, and the two questions the rest of the class asks of it.

Sixty of the hundred and forty rows below read "your oath of enmity target",
and nothing in the engine held one. `c.quarry` and `c.curse` are the same
relational shape -- one creature, named by one striker, asked about later --
but both are hard-wired to a `Relation` of their own (`QUARRY_OF`,
`CURSED_BY`) and there is no third. Borrowing the ranger's would make
`c.is_quarry()` true for an avenger, which is a different sentence.

So the oath is held as a named effect instead: `c.effect` is "a named hold
with no mechanical content of its own", and `c.suffering(label)` already
answers "everyone carrying an effect **I** applied", which is the per-avenger
part. `swear` and `sworn` are the only two things the level files use.

The benefit is the other half. "You make two attack rolls and use either
result" is not a bonus and there is no `c.strike(twice=True)`; what there is
is the live `AttackResult` riding on `AttackRolled`, and the engine deciding
hit or miss **from the result** after that event has been announced -- which
is what `c.reroll_attack` is built on. `better_of_two` raises the die in that
window, so a second roll is a second roll and not a +2.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.engine import (
    ENCOUNTER,
    INTERRUPT,
    MINOR,
    ONE_ALLY,
    ONE_CREATURE,
    STANDARD,
    WILL,
    WIS,
    Attack,
    AttackRolled,
    Cast,
    CloseBurst,
    DamageType,
    Dropped,
    Keyword,
    Trigger,
    When,
    World,
    get,
    power,
)
from combat_engine.engine.query import distance_between, enemies, team

#: The label the hold carries. Substring-matched by `c.suffering`.
OATH = "oath of enmity"


def swear(c: Cast, victim: int | None = None) -> None:
    """Name a creature, releasing whoever was named before.

    "Replacing your current oath of enmity target if you have one" is
    printed on every row that re-swears, so the release is here rather than
    in each of them.
    """
    who = c.target if victim is None else victim
    if who is None:
        return
    for held in list(c.suffering(OATH, include_self=True)):
        for effect in list(c.world.effects.of(held)):
            if effect.source == c.me and OATH in effect.label:
                c.world.effects.end(effect, "sworn anew")
    c.effect(OATH, until=When.ENCOUNTER, on=who)
    _pays(c, who)


#: The ref the oath's two watches are laid under, whichever row swore it.
#: `f`-rows that end or hand back the oath look for this at the label's head.
SWORN_BY = "p3069"


def _pays(c: Cast, victim: int) -> None:
    """What the oath is worth: two rolls against that creature, and the
    power back when it falls.

    Laid by `swear` and not by `p3069` alone, because six rows move the oath
    -- "the target becomes the target of your oath, replacing the current
    target" -- and the two rolls have to go with it. #2400.
    """
    me = c.me
    for effect in list(c.world.effects.of(me)):
        if effect.source == me and effect.label in (SWORN_BY, f"{SWORN_BY} release"):
            c.world.effects.end(effect, "sworn anew")

    def pays(target: int | None, row: str, branch: int) -> bool:
        """In melee, against the sworn one, with no other enemy beside the avenger."""
        return (target == victim and _in_melee(row, branch)
                and not any(foe != victim and c.adjacent(foe) for foe in enemies(c.world, me)))

    def twice(ev: AttackRolled) -> None:
        if ev.attacker == me and pays(ev.target, ev.power, getattr(ev, "branch", 0)):
            better_of_two(c, ev)

    held = c.watch(AttackRolled, twice, until=When.ENCOUNTER, on=me, label=SWORN_BY)

    # For whoever forecasts the attack. It rolls nothing, and ends with `held`. #2401.
    c.bonus("attack_rolls_twice", 1, on=me, onto=held, when=lambda ctx: pays(
        ctx.get("target"), ctx.get("power") or "", ctx.get("branch") or 0))

    def released(ev: Dropped) -> None:
        if ev.actor == victim:
            c.world.effects.end(held, "the oath is discharged")
            c.restore_use(SWORN_BY, on=me)

    c.watch(Dropped, released, until=When.ENCOUNTER, on=me, label=f"{SWORN_BY} release")


def sworn(world: World, me: int, who: int | None) -> bool:
    """Is that creature the oath target of *this* avenger?"""
    if who is None:
        return False
    return any(
        effect.source == me and OATH in effect.label
        for effect in world.effects.of(who)
    )


def is_oath(c: Cast, who: int | None = None) -> bool:
    """"If the target is your oath of enmity target"."""
    return sworn(c.world, c.me, c.target if who is None else who)


def oath_target(c: Cast) -> int | None:
    """Whoever is sworn against, for the rows that target them outright."""
    for eid in c.suffering(OATH):
        if sworn(c.world, c.me, eid):
            return eid
    return None


def better_of_two(c: Cast, ev: Any) -> None:
    """Roll the attack a second time and keep whichever is better.

    Mutates the live result the way `c.reroll_attack` does. Safe only in the
    `AttackRolled` window: `resolve.attack` re-reads `result.natural` after
    announcing the roll, and decides hit, miss and critical from it.
    """
    result = getattr(ev, "result", None)
    if result is None:
        return
    fresh = c.world.rng.d20().total
    # Recorded whether or not it is the better face: "you roll the same
    # number on each die of the attack roll" is asked of both dice, and the
    # loser is thrown away everywhere else.
    result.rolls.append(fresh)
    if fresh > result.natural:
        result.total += fresh - result.natural
        result.natural = fresh


def _in_melee(ref: str, branch: int) -> bool:
    declared = get(ref)
    return declared is not None and declared.reach_of(branch).kind == "melee"


def _melee(ev: Any) -> bool:
    return _in_melee(getattr(ev, "power", ""), getattr(ev, "branch", 0))


@power(
    "p3069",
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(10),
    target=ONE_CREATURE,
    keywords=[Keyword.DIVINE],
)
def p3069(c: Cast) -> None:
    """The oath: once an encounter, and back again when the sworn enemy falls.
    `swear` does all of it, so a row that moves the oath moves the lot.

    There was a second, hand-written oath, at-will and `Ranged(10)`. Every
    avenger held both, and using it beside a foe drew a free attack. #2400.
    """
    if c.target is not None:
        swear(c)


@power(
    "p5330",
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(5),
    target=ONE_CREATURE,
    keywords=[Keyword.DIVINE, Keyword.IMPLEMENT, Keyword.RADIANT],
    attack=Attack(WIS, vs=WILL),
    group=CHANNEL_DIVINITY,
)
def p5330(c: Cast) -> None:
    """"One undead creature in the burst" is a filter the targeting layer
    cannot apply -- it picks by side, not by type -- so the type is asked in
    the body and a living target is simply not attacked.

    "You can use only one channel divinity power per encounter" is the
    class page's own feature and it is a budget across a set of rows, which
    is what `group=` is. It was dropped when this was written because
    nothing in the header spanned rows; the field exists, so the sentence is
    declared here and on the other row that prints it.
    """
    if not c.is_kind("undead"):
        return
    dice = f"{3 + sum(c.level >= n for n in (5, 11, 15, 21, 25))}d10"
    if c.strike():
        c.damage(dice, c.wis_mod, dtype=DamageType.RADIANT)
        c.instead_of("pull", lambda: c.pull(1 + c.wis_mod))
        c.immobilized(until=When.EONT)
    else:
        c.half_damage(dice, c.wis_mod, dtype=DamageType.RADIANT)
        c.instead_of("pull", lambda: c.pull(1))


_ALLY_SWINGS = "an ally within 10 squares attacks your oath of enmity target"


def _ally_swings_at_oath(world: World, me: int, ev: AttackRolled) -> bool:
    who = ev.attacker
    if who == me or team(world, who) is not team(world, me):
        return False
    if not sworn(world, me, ev.target):
        return False
    return distance_between(world, me, who) <= 10


@power(
    "p5331",
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=CloseBurst(10),
    target=ONE_ALLY,
    keywords=[Keyword.DIVINE],
    trigger=_ALLY_SWINGS,
    on=Trigger(AttackRolled, _ally_swings_at_oath, _ALLY_SWINGS),
    group=CHANNEL_DIVINITY,
)
def p5331(c: Cast) -> None:
    """`AttackRolled` rather than `AttackDeclared`: the second roll has to
    beat the first, and only this window has a rolled die to raise.
    `resolve.attack` re-reads the result after announcing it, so a better
    number here is a hit.
    """
    better_of_two(c, c.trigger)
