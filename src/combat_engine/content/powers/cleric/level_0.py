"""Cleric, level 0: the class features and the Channel Divinity rows.

Two printed sentences recur here and neither has a header field.

**"You can use only one channel divinity power per encounter"** is a budget
shared across a *set* of rows. `uses` and `once_per_round` are per row, so
neither says it; `group=CHANNEL_DIVINITY` does, and `dsl._group_spent`
enforces it across every row carrying the name. That is the whole of the
class's first printed feature -- it has no row of its own because a shared
allowance is a header field and not a thing anybody does.

This file was written when `group` was a string nothing spent against and
its two channelled rows were left out of the budget when that stopped being
true, so a cleric could channel twice a fight while the other five rows of
the same set could not.

**"One undead creature"** is a filter on creature type, and the targeting
layer picks by side. Those rows ask `c.is_kind` in the body and leave a
living creature alone, which is the printed rule and looks like silence on
a board with nothing undead in it.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.engine import (
    AC,
    ANY_CREATURE,
    DAILY,
    EACH_ALLY,
    EACH_OTHER,
    ENCOUNTER,
    MINOR,
    ONE_CREATURE,
    STANDARD,
    STR,
    WILL,
    WIS,
    YOU_OR_ONE_ALLY,
    Attack,
    AttackRolled,
    Cast,
    CloseBurst,
    Condition,
    DamageType,
    Hit,
    Keyword,
    Melee,
    When,
    get,
    power,
)

DIVINE_WEAPON_RADIANT = [Keyword.DIVINE, Keyword.WEAPON, Keyword.RADIANT]
DIVINE_IMPLEMENT_RADIANT = [Keyword.DIVINE, Keyword.IMPLEMENT, Keyword.RADIANT]
DIVINE = [Keyword.DIVINE]

#: The seven types "resist 10 to one of the following" offers.
WARDS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.NECROTIC,
    DamageType.POISON,
    DamageType.THUNDER,
)


def _weapon_dice(c: Cast) -> int:
    """"2[W] ... Level 11: 3[W] ... Level 21: 4[W]"."""
    return 4 if c.level >= 21 else 3 if c.level >= 11 else 2


def _melee_weapon(ref: str) -> bool:
    """Was that a melee attack made with a weapon? Read off the row.

    Most melee rows carry no melee *keyword*, so the reach is the authority
    and only the Weapon keyword is asked for directly.
    """
    p = get(ref or "")
    if p is None or p.reach is None:
        return False
    return p.reach.kind == "melee" and Keyword.WEAPON in p.keywords


def _fresh_roll(c: Cast, ev: Any) -> None:
    """Roll the die again and keep the new number, better or worse."""
    result = getattr(ev, "result", None)
    if result is None:
        return
    fresh = c.world.rng.d20().total
    result.total += fresh - result.natural
    result.natural = fresh


@power(
    "p12601",
    level=0,
    cls="cleric",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON_RADIANT, Keyword.CHANNEL_DIVINITY],
    attack=Attack(WIS, vs=WILL),
    group=CHANNEL_DIVINITY,
)
def p12601(c: Cast) -> None:
    if not c.is_kind("undead"):
        return
    dice = c.w(_weapon_dice(c))
    if c.strike():
        c.damage(dice, c.wis_mod, dtype=DamageType.RADIANT)
        c.push(3 + c.con_mod)
        c.immobilized(until=When.EONT)
    else:
        c.half_damage(dice, c.wis_mod, dtype=DamageType.RADIANT)


@power(
    "p12608",
    level=0,
    cls="cleric",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(5),
    target=YOU_OR_ONE_ALLY,
    keywords=DIVINE,
)
def p12608(c: Cast) -> None:
    """A saving throw per save-ends effect, then the disease half, then the
    petrification clause -- in the order the card prints them, which the
    body did not have: the petrification arm returned early when nobody was
    stone, so anything after it could never run.

    **The disease half is written now, and the marker's premise was wrong.**
    It said *"disease has no stage track in the engine, so 'improve the
    disease by 2 stages' has nothing to move"*. `Afflictions.contracted`
    maps a disease's ref to the stage it is at, `c.stage` has been the
    reader since `#948`, and `story.affliction` counts upward into the
    disease -- so improving is subtracting and zero is cured.
    `c.improve_disease` is the writer.

    What *is* true is the component's own note rather than a gap: the stage
    never advances during a fight, because all 69 pages check at the end of
    an extended rest. So a contracted disease sits at the stage it was
    caught at -- **1 for every row in the tree** -- and improving by 2 from
    there cures it outright. That is the card's own outcome, not a no-op,
    and it is why the assertion for it is "the disease is gone" rather than
    "the stage fell by two".

    *"The target regains no hit points for spending the healing surge"* is
    `c.spend_surge`, which is that verb's whole purpose. Asked rather than
    imposed -- the card says the target *can* spend one -- and asked of the
    **target**, whose surge it is.

    **And a bug beside it: both surge clauses were spending the CASTER's.**
    `c.spend_surge` defaults to `self.me`, not to the row's target, and the
    petrification line is *"the target loses any remaining healing
    surges"*. A cleric using this on an ally was paying with its own pool
    and leaving the ally's untouched -- `content/CLAUDE.md`'s "commonest
    single mistake", in a clause that reported finished.
    """
    who = c.target
    if who is None:
        return
    holds = [e for e in c.world.effects.of(who) if e.when is When.SAVE_ENDS]
    for _ in holds:
        c.save(bonus=5)

    # The disease half, before the petrification arm because that is the
    # order the card prints them and because that arm returns early.
    # `c.exposed(on=who)` with no ref is "has caught ANY disease", which is
    # the question the card asks -- not `c.stage`, which is a property about
    # the *row's own* disease and so is always 0 here.
    if (
        c.exposed(on=who)
        and c.may("spend a surge to shake off a disease", who=who)
        and c.spend_surge(on=who)
    ):
        c.improve_disease(2, on=who)

    stone = [e for e in c.world.effects.of(who) if Condition.PETRIFIED in e.conditions]
    if not stone:
        return
    for effect in stone:
        c.world.effects.end(effect, c.ref)
    # `on=who`: the card says *the target* loses its surges, and
    # `c.spend_surge` defaults to the caster.
    for _ in range(20):
        if not c.spend_surge(on=who):
            break


@power(
    "p12614",
    level=0,
    cls="cleric",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=YOU_OR_ONE_ALLY,
    keywords=[Keyword.DIVINE, Keyword.HEALING],
    requires_text="must be used at the end of an extended rest",
    out_of_combat=True,
)
def p12614(c: Cast) -> None:
    """Raising the dead happens between fights, on a creature the encounter
    no longer holds, and the lingering -1 is measured in milestones. None of
    it is a combat effect.

    **The pool is the party**, because the card's target is *"one creature
    that died no more than 24 hours ago"* -- a fallen companion, not a foe.
    `ONE_CREATURE` is the *enemy* pool, so the declaration said the opposite
    of the page. Inert either way on this row, since the body only notes
    what happened and `out_of_combat` keeps it off every board -- changed
    because a declaration that reads backwards is what the next author
    copies. Camille's ruling on `#1153`.
    """
    c.note(f"{c.ref}: the dead are restored, at -1 until three milestones")


@power(
    "p12638",
    level=0,
    cls="cleric",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(2),
    target=YOU_OR_ONE_ALLY,
    keywords=[*DIVINE, Keyword.CHANNEL_DIVINITY],
    group=CHANNEL_DIVINITY,
)
def p12638(c: Cast) -> None:
    """Extra damage of a named type, so it is dealt rather than added as a
    modifier: `c.bonus("damage", ...)` carries no `DamageType` and the
    printed line is lightning.
    """
    who = c.target
    if who is None:
        return
    extra = 8 if c.level >= 21 else 6 if c.level >= 11 else 4

    def jolt(ev: Hit) -> None:
        if ev.attacker != who or not _melee_weapon(ev.power):
            return
        c.flat(extra, dtype=DamageType.LIGHTNING, on=ev.target, hit=ev)

    c.watch(Hit, jolt, until=When.EONT, on=who, once=True, label=c.ref)


@power(
    "p14292",
    level=0,
    cls="cleric",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(3),
    target=ANY_CREATURE,
    keywords=[*DIVINE, Keyword.CHANNEL_DIVINITY],
    group=CHANNEL_DIVINITY,
)
def p14292(c: Cast) -> None:
    """`AttackRolled` rather than `Miss`: by the time a miss is announced the
    result has been read and a new die changes nothing. Here the engine
    re-reads `result.natural` afterwards, so the reroll can turn the attack
    into a hit -- which is the whole of the printed line.
    """
    who = c.target
    if who is None:
        return

    def again(ev: AttackRolled) -> None:
        if ev.attacker != who or ev.natural == 20 or ev.total >= ev.defence:
            return
        _fresh_roll(c, ev)

    c.watch(AttackRolled, again, until=When.EONT, on=who, once=True, label=c.ref)


@power(
    "p14293",
    level=0,
    cls="cleric",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*DIVINE_WEAPON_RADIANT, Keyword.CHANNEL_DIVINITY],
    attack=Attack(STR, vs=AC),
    group=CHANNEL_DIVINITY,
)
def p14293(c: Cast) -> None:
    """The primary attack only. The No Action burst the Effect line orders
    up is `p14293b`, which triggers off this row resolving."""
    if not c.is_kind("undead"):
        return
    dice = c.w(_weapon_dice(c))
    if c.strike():
        c.damage(dice, c.str_mod, dtype=DamageType.RADIANT)
        c.immobilized(until=When.EONT)
    else:
        c.half_damage(dice, c.str_mod, dtype=DamageType.RADIANT)


@power(
    "p16415",
    level=0,
    cls="cleric",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(3),
    target=YOU_OR_ONE_ALLY,
    keywords=[Keyword.DIVINE, Keyword.SHADOW, Keyword.PSYCHIC, Keyword.CHANNEL_DIVINITY],
    group=CHANNEL_DIVINITY,
)
def p16415(c: Cast) -> None:
    c.flat(5, dtype=DamageType.PSYCHIC)
    c.save(bonus=5)


@power(
    "p5981",
    level=0,
    cls="cleric",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(5),
    target=EACH_OTHER,
    keywords=DIVINE_IMPLEMENT_RADIANT,
    attack=Attack(WIS, vs=WILL),
    group=CHANNEL_DIVINITY,
)
def p5981(c: Cast) -> None:
    """Targets every creature in the burst so that the Effect line reaches
    the allies, and the attack half is gated on the dragon keyword -- the
    printed Target. An allied dragon is attacked, which is what it says.
    """
    if c.first:
        amount = 15 if c.level >= 21 else 10
        for friend in c.within(5, side="ally"):
            ward = c.choose(list(WARDS), "which element to ward against")
            c.resist(amount, ward, on=friend, until=When.EONT)

    if not c.is_kind("dragon"):
        return
    dice = "3d10" if c.level >= 21 else "2d10"
    if c.strike():
        c.damage(dice, c.wis_mod, dtype=DamageType.RADIANT)
        c.immobilized(until=When.EONT)
    else:
        c.half_damage(dice, c.wis_mod, dtype=DamageType.RADIANT)


@power(
    "p7885",
    level=0,
    cls="cleric",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(5),
    target=EACH_ALLY,
    keywords=[Keyword.DIVINE, Keyword.HEALING],
    group=CHANNEL_DIVINITY,
)
def p7885(c: Cast) -> None:
    if c.first:
        c.weakened(on=c.me, until=When.EONT)
    if c.bloodied() and c.may("spend a healing surge"):
        c.surge()
