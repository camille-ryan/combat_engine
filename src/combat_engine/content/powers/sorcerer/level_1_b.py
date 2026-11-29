"""Sorcerer, level 1: the rest of the attack rows.

Two shapes appear here and are reused at every later level.

**A ring of fire around somebody** -- "any enemy that enters a square
adjacent to the target or starts its turn there takes 1d6, once per turn" --
is exactly `c.hazard`, which carries all three clauses including the latch.
The ring is `ground.ringing`, taken where the row is used; it does not
follow the creature, which is the one place this falls short of the card.

**"Reduce the damage you take"** is declared on `DamageRolled` rather than
on the printed `Hit`: the amount rides that event and is read back once the
window closes, so a reaction can empty it. `warlock/level_10.py` uses the
same seam.
"""

from __future__ import annotations

from combat_engine.engine import (
    AT_WILL,
    CHA,
    DAILY,
    EACH_CREATURE,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    FREE,
    ONE_CREATURE,
    REACTION,
    REF,
    STANDARD,
    WILL,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    CloseBurst,
    DamageType,
    Event,
    Hit,
    Keyword,
    Ranged,
    Trigger,
    TurnStart,
    UpTo,
    When,
    World,
    get,
    power,
)
from combat_engine.engine.events import DamageRolled
from combat_engine.engine.zones import Zone

from . import wild_even
from .ground import ringing

ARCANE_IMPLEMENT = [Keyword.ARCANE, Keyword.IMPLEMENT]

_HIT_AND_HURT = "an enemy within 10 squares hits you"


def _hurt_me_from_afar(world: World, me: int, ev: Event) -> bool:
    """"An enemy in the area hits you with an attack", measured by the blow.

    `DamageRolled` names the dealer `source` and carries the row in
    `detail`, which is what tells an attack apart from a burn.
    """
    from combat_engine.engine.query import distance_between, team

    who = getattr(ev, "source", None)
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "amount", 0) > 0
        and who is not None
        and who != me
        and team(world, who) is not team(world, me)
        and get(getattr(ev, "detail", "")) is not None
        and distance_between(world, who, me) <= 10
    )


@power(
    "p3718",
    level=1,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE],
    attack=Attack(CHA, vs=REF),
)
def p3718(c: Cast) -> None:
    """The ring is laid where the target is standing when it is hit. It does
    not follow the target afterwards -- a zone has no anchor, and an aura
    belongs to a creature rather than to an enemy of its maker."""
    if not c.strike():
        return
    c.damage("2d8", c.cha_mod, dtype=DamageType.FIRE)
    ring = ringing(c, c.target)
    if ring:
        c.hazard(
            ring, "1d6", DamageType.FIRE,
            label=c.ref, until=When.SONT, sustain=None,
        )


@power(
    "p5114",
    level=1,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.THUNDER],
    attack=Attack(CHA, vs=FORT),
)
def p5114(c: Cast) -> None:
    if c.strike():
        c.damage("2d10", c.cha_mod, dtype=DamageType.THUNDER)
        c.push(3)


@power(
    "p5259",
    level=1,
    cls="sorcerer",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.ACID],
    attack=Attack(CHA, vs=REF),
    basic="ranged",
)
def p5259(c: Cast) -> None:
    """"Can be used as a ranged basic attack" -- see p10319."""
    if c.strike():
        c.damage("1d10", c.cha_mod, dtype=DamageType.ACID)


@power(
    "p5260",
    level=1,
    cls="sorcerer",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=WILL),
    reads_parity=True,
)
def p5260(c: Cast) -> None:
    """The `cf:sorcerer-f0s3` chain lands now: an even primary roll buys a secondary
    attack, and an even secondary roll buys another, and so on.

    **Three printed restrictions, all three asked.** The secondary is aimed
    within 5 squares of *"the target last hit by this power"*, which is why
    `hit` is tracked rather than reusing `c.target`; *"you can attack a
    creature only once with a single use of this power"* is the `seen` set,
    and it is what makes the chain terminate rather than a repeat count;
    and the chain continues only while the roll keeps coming up even.

    The secondary is its own attack line -- Charisma vs. Will again, but a
    flat 1d6 with no ability modifier -- so its bonus is asked of that line
    rather than reassembled by hand.

    `seen` also bounds the loop against the pathological case the printed
    rule leaves open: a creature may be attacked once, so the chain cannot
    outlast the board. See `wild_even`. `#1303`."""
    shot = c.strike()
    if not shot:
        return
    c.damage("1d10", c.cha_mod, dtype=DamageType.PSYCHIC)
    if not wild_even(c, shot):
        return
    hit = c.target
    seen = {c.me}
    if hit is not None:
        seen.add(hit)
    line = Attack(CHA, vs=WILL)
    bonus = line.bonus_for(c.world, c.me, c.ref, c.branch)
    while hit is not None:
        nearby = [
            foe for foe in c.within(5, of=hit, side="enemy")
            if foe not in seen
        ]
        if not nearby:
            return
        victim = c.choose(nearby, f"{c.ref}: who the chain jumps to")
        if victim is None:
            return
        seen.add(victim)
        again = c.attack(bonus, WILL, on=victim)
        if again.hit:
            c.damage("1d6", dtype=DamageType.PSYCHIC, on=victim)
            hit = victim
        if not wild_even(c, again):
            return


@power(
    "p5261",
    level=1,
    cls="sorcerer",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.THUNDER],
    attack=Attack(CHA, vs=FORT),
)
def p5261(c: Cast) -> None:
    """"Before or after the attack" is a choice with no consequence here --
    the shift is one square and nothing is resolved between the two -- so it
    is taken afterwards."""
    if c.strike():
        c.damage("1d8", c.cha_mod, dtype=DamageType.THUNDER)
    c.shift(1)


@power(
    "p5262",
    level=1,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(3),
    target=UpTo(2),
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=WILL),
    reads_parity=True,
)
def p5262(c: Cast) -> None:
    """The `cf:sorcerer-f0s3` clause lands now: a slide **instead of** the push, on
    an even roll.

    The distance is unchanged -- the card says "you slide the target
    instead of pushing it" and names no new number, so it is the same
    Dexterity modifier either way, which `p3162`'s version of the sentence
    does not do. See `wild_even`. `#1303`."""
    shot = c.strike()
    if shot:
        c.damage("1d10", c.cha_mod, dtype=DamageType.PSYCHIC)
        if wild_even(c, shot):
            c.slide(c.dex_mod)
        else:
            c.push(c.dex_mod)


@power(
    "p5263",
    level=1,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD],
    attack=Attack(CHA, vs=FORT),
)
def p5263(c: Cast) -> None:
    if c.strike():
        c.damage("3d6", c.cha_mod, dtype=DamageType.COLD)
        c.penalty(REF, 2)


@power(
    "p5264",
    level=1,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.RADIANT],
    attack=Attack(CHA, vs=WILL),
    reads_parity=True,
)
def p5264(c: Cast) -> None:
    """The `cf:sorcerer-f0s3` clause lands now: a save-ends penalty to the target's
    attacks **against you**, equal to your Dexterity modifier.

    Gated on the attack context's `target` rather than laid flat, so it is
    the printed narrowing and not a penalty to everything the creature
    swings at -- the same shape `p13780` uses for the same sentence.

    **On an even roll whether the attack hit or not.** The clause is
    printed between the Hit and the Miss line, and it is about the roll
    rather than about the hit: nothing in it depends on damage landing.
    That is why `wild_even` asks nothing about hitting. See its note.
    `#1303`."""
    me = c.me
    shot = c.strike()
    if shot:
        c.damage("6d6", c.cha_mod, dtype=DamageType.RADIANT)
    else:
        c.half_damage("6d6", c.cha_mod, dtype=DamageType.RADIANT)
    if wild_even(c, shot):
        c.penalty(
            "attack", c.dex_mod, on=c.target, until=When.SAVE_ENDS,
            when=lambda ctx: ctx.get("target") == me,
        )


@power(
    "p5265",
    level=1,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=UpTo(2),
    keywords=[*ARCANE_IMPLEMENT, Keyword.POISON],
    attack=Attack(CHA, vs=FORT),
)
def p5265(c: Cast) -> None:
    """The Miss line is the full damage again rather than half of it, which
    is what the card prints -- only the burn is lost."""
    if c.strike():
        c.damage("2d8", c.cha_mod)
        c.ongoing(5, DamageType.POISON)
    else:
        c.damage("2d8", c.cha_mod)


@power(
    "p5266",
    level=1,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[*ARCANE_IMPLEMENT, Keyword.LIGHTNING],
    attack=Attack(CHA, vs=REF),
)
def p5266(c: Cast) -> None:
    """**The `cf:sorcerer-f0s1` clause is written now** -- 5 lightning on top of
    the shove -- and "goes with the fork" was the premise `#1303`
    refuted for `wild`: a missing class-feature
    row read as a missing build. `BUILDS["sorcerer"]` carries all four
    sources, and the printed ref maps to its leg off its own spec text.
    #1351.

    It rides inside the recoil watcher, because the printed sentence is a
    rider on that clause: "the enemy **also** takes 5 lightning damage"
    is about the enemy the shove pushed, so it pays only when the shove
    does.
    """
    if c.strike():
        c.damage("3d8", c.cha_mod, dtype=DamageType.LIGHTNING)
    else:
        c.half_damage("3d8", c.cha_mod, dtype=DamageType.LIGHTNING)

    if not c.first:
        return
    me = c.me

    def shove(ev: Hit) -> None:
        p = get(ev.power)
        if ev.target == me and p is not None and p.reach.kind == "melee":
            c.push(1, on=ev.attacker, anchor=c.here)
            if c.build("dragon"):
                c.flat(
                    5,
                    dtype=DamageType.LIGHTNING,
                    on=ev.attacker,
                    from_attack=False,
                )

    c.watch(Hit, shove, until=When.EONT, on=me, label=f"{c.ref} recoil")


@power(
    "p5840",
    level=1,
    cls="sorcerer",
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.RADIANT, Keyword.FIRE, Keyword.ZONE],
    attack=Attack(CHA, vs=REF),
)
def p5840(c: Cast) -> None:
    """The burning ground is the whole `cf:sorcerer-f0s0` clause and goes with the
    fork; the burst itself is what every sorcerer gets."""
    if c.strike():
        c.damage("1d4", c.cha_mod, dtype=DamageType.RADIANT)


@power(
    "p5841",
    level=1,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.LIGHTNING],
    attack=Attack(CHA, vs=REF),
)
def p5841(c: Cast) -> None:
    if c.strike():
        c.damage("2d6", c.cha_mod, dtype=DamageType.LIGHTNING)
        c.prone()
        c.slowed()


@power(
    "p5842",
    level=1,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD],
    attack=Attack(CHA, vs=WILL),
)
def p5842(c: Cast) -> None:
    """"Cannot shift" is `c.cannot_shift` rather than immobilised -- the
    target still walks.

    **The `cf:sorcerer-f0s0` penalty is written now** and "goes with the fork"
    was the premise `#1303` refuted for `wild`: a missing class-feature
    row read as a missing build. `BUILDS["sorcerer"]` carries all four
    sources, and the printed ref maps to its leg off its own spec text.
    #1351.

    `until=When.EOTNT` is the card's clock -- "the end of **its** next
    turn", the target's, which is the same one the shift ban above uses
    and a different one from the caster's `EONT`.
    """
    victim = c.target
    if c.strike():
        c.damage("2d6", c.cha_mod, dtype=DamageType.COLD)
        c.cannot_shift(until=When.EOTNT)
        if c.build("cosmic") and victim is not None:
            c.penalty("attack", 1, on=victim, until=When.EOTNT)


@power(
    "p5843",
    level=1,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=WILL),
)
def p5843(c: Cast) -> None:
    """**The `cf:sorcerer-f0s0` clause is written now, and "goes with the fork"
    was false.** `chargen.BUILDS["sorcerer"]` carries `cosmic`, and
    `cf:sorcerer-f0s0`'s own spec text is the one about the sun, the moon
    and the stars -- so the ref maps to the leg by reading rather than by
    guessing. This is the same mistake `#1303` found and corrected for
    `wild`: a missing class-feature row read as a missing build. #1351.

    "**You choose the benefit instead of rolling**" is a replacement, so
    the die is not rolled at all on that leg -- rolling and then letting
    the choice override would spend a roll the card never makes, which
    matters because `p5845` lets a sorcerer declare a roll's parity and
    reads real rolls off the `Cast`.

    The three outcomes are named rather than offered as numbers, because
    `c.choose` reaches the wire and the AI policy, and "1-2" is not a
    thing a player picks -- the ongoing damage is.

    "The power gains the radiant keyword" is still **not** written: that
    is a header field and cannot be turned on mid-run. The burn is
    radiant either way, so what is missing is the keyword's own
    consequences -- a resistance that reads it -- and not the damage.
    """
    if c.strike():
        c.damage("2d8", c.cha_mod, dtype=DamageType.PSYCHIC)
    else:
        c.half_damage("2d8", c.cha_mod, dtype=DamageType.PSYCHIC)

    picked = ""
    if c.build("cosmic"):
        picked = c.choose(
            ["the radiant burn", "slowed", "dazed"],
            f"{c.ref}: which benefit the stars grant",
        ) or ""
    if not picked:
        face = c.roll("1d6")
        picked = (
            "the radiant burn" if face <= 2
            else "slowed" if face <= 4
            else "dazed"
        )
    if picked == "the radiant burn":
        c.ongoing(5, DamageType.RADIANT)
    elif picked == "slowed":
        c.slowed(until=When.SAVE_ENDS)
    else:
        c.dazed(until=When.SAVE_ENDS)


@power(
    "p5844",
    level=1,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=UpTo(2),
    keywords=[*ARCANE_IMPLEMENT, Keyword.LIGHTNING],
    attack=Attack(CHA, vs=REF),
)
def p5844(c: Cast) -> None:
    """The standing crackle is an aura for the board to draw plus a watch on
    turn starts: the printed line bites only on a creature *starting* its
    turn adjacent, where `c.burns` would also bite on arrival.

    **"You can dismiss the effect as a free action" is written now.** The
    old note was right that `c.aura` takes no `drop_cost` and wrong that
    nothing else can set one: `c.endable` does, on any effect handed to
    it, and `c.aura` returns a zone id whose hold is `Zone.effect` -- the
    same route `p15852` takes. `FREE` because that is the action the card
    prints; `c.endable`'s cost defaults to a minor, which would be a
    different line.
    """
    if c.strike():
        c.damage("3d6", c.cha_mod, dtype=DamageType.LIGHTNING)
        c.pull(c.dex_mod)

    if not c.first:
        return
    ring = c.aura(1, label=c.ref, until=When.ENCOUNTER)
    standing = c.world.get(ring, Zone)
    if standing is not None:
        c.endable(standing.effect, FREE)
    me, bite = c.me, c.dex_mod

    def crackle(ev: TurnStart) -> None:
        if ev.ghost or ev.actor == me:
            return
        if c.adjacent(ev.actor):
            c.flat(bite, dtype=DamageType.LIGHTNING, on=ev.actor)

    c.watch(TurnStart, crackle, until=When.ENCOUNTER, on=me, label=f"{c.ref} arc")


@power(
    "p7405",
    level=1,
    cls="sorcerer",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE],
    attack=Attack(CHA, vs=REF),
)
def p7405(c: Cast) -> None:
    """"Any enemy providing the target cover against this attack" is asked of
    the grid one creature at a time: `Grid.cover` takes the squares to treat
    as blockers, so an enemy provides cover exactly when its own space is
    enough to spoil the line."""
    from combat_engine.engine.query import squares
    from combat_engine.engine.types import Cover

    victim = c.target
    if not c.strike():
        return
    c.damage("1d8", c.cha_mod, dtype=DamageType.FIRE)
    here, there = c.here, c.there
    for foe in c.enemies():
        if foe == victim:
            continue
        blocks = squares(c.world, foe)
        if c.world.grid.cover(here, there, blockers=set(blocks)) is not Cover.NONE:
            c.flat(c.cha_mod, dtype=DamageType.FIRE, on=foe, from_attack=False)


@power(
    "p7426",
    level=1,
    cls="sorcerer",
    usage=DAILY,
    action=REACTION,
    reach=CloseBurst(10),
    target=ONE_CREATURE,
    keywords=ARCANE_IMPLEMENT,
    attack=Attack(CHA, vs=REF),
    trigger=_HIT_AND_HURT,
    on=Trigger(DamageRolled, when=_hurt_me_from_afar, text=_HIT_AND_HURT),
)
def p7426(c: Cast) -> None:
    """The Effect line runs before the attack, and the blow it softens is
    still on the event as a mutable number."""
    ev = c.trigger
    if ev is not None:
        ev.amount = max(0, getattr(ev, "amount", 0) - c.cha_mod)

    foe = getattr(ev, "source", None) or c.target
    if foe is None:
        return
    if c.strike(on=foe):
        c.damage("1d10", c.cha_mod, on=foe)
        c.slowed(until=When.SAVE_ENDS, on=foe)
        c.slide(2, on=foe)
    else:
        c.half_damage("1d10", c.cha_mod, on=foe)
        c.slide(1, on=foe)
