"""Wizard, level 1.

Implement powers throughout, so no proficiency rides along with the attack.

Several rows leave a zone behind. `c.area()` is the only way to ask what a
burst covered, and it reads the origin off the `Cast` -- which is None when
the caller let the engine pick the aim point, so the zone lands on the
caster rather than where the burst went. Where the shape allows it the zone
is built from the squares the power actually caught instead.
"""

from __future__ import annotations

from combat_engine.engine import (
    AT_WILL,
    DAILY,
    EACH_CREATURE,
    EACH_ENEMY,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    INT,
    MINOR,
    ONE_CREATURE,
    REF,
    STANDARD,
    WILL,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    Condition,
    DamageType,
    Effect,
    Keyword,
    Ranged,
    Target,
    When,
    power,
)
from combat_engine.engine.zones import Zone

ARCANE_IMPLEMENT = [Keyword.ARCANE, Keyword.IMPLEMENT]


@power(
    "p1167",
    level=1,
    cls="wizard",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD, Keyword.EVOCATION],
    attack=Attack(INT, vs=FORT),
)
def p1167(c: Cast) -> None:
    if c.strike():
        c.damage("1d6", c.int_mod, dtype=DamageType.COLD)
        c.slowed()


@power(
    "p1166",
    level=1,
    cls="wizard",
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_ENEMY,
    keywords=[*ARCANE_IMPLEMENT, Keyword.AREA, Keyword.FIRE, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p1166(c: Cast) -> None:
    # An area burst rolls separately against everyone it catches, and the
    # body runs once per target, so there is no loop to write here.
    if c.strike():
        c.damage("1d6", c.int_mod, dtype=DamageType.FIRE)


@power(
    "p463",
    level=1,
    cls="wizard",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FORCE, Keyword.EVOCATION],
    basic="ranged",
)
def p463(c: Cast) -> None:
    # No attack roll at all: the damage simply happens.
    c.flat(2 + c.int_mod, dtype=DamageType.FORCE)


def _yours_to_end(c: Cast, zone: int) -> None:
    """The card says "or until you end it as a minor action"."""
    held = c.world.get(zone, Zone)
    c.endable(held.effect if held is not None else None, MINOR)


@power(
    "p1164",
    level=1,
    cls="wizard",
    usage=AT_WILL,
    action=STANDARD,
    # "Area 1 square within 10 squares": a burst of radius 0.
    reach=AreaBurst(0, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FORCE, Keyword.ZONE, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p1164(c: Cast) -> None:
    """The zone is the one square the power covers, which is the square the
    targets are standing in -- so it is built from there rather than from
    `c.area()`."""
    square = c.there
    if c.strike():
        c.damage("1d6", c.int_mod, dtype=DamageType.FORCE)
    if c.first:
        _yours_to_end(c, c.hazard({square}, max(1, c.wis_mod), DamageType.FORCE,
                                  until=When.EONT, sustain=None))


@power(
    "p1169",
    level=1,
    cls="wizard",
    usage=AT_WILL,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[*ARCANE_IMPLEMENT, Keyword.THUNDER, Keyword.EVOCATION],
    attack=Attack(INT, vs=FORT),
)
def p1169(c: Cast) -> None:
    if c.strike():
        c.damage("1d6", c.int_mod, dtype=DamageType.THUNDER)
        c.push(max(0, c.wis_mod))


@power(
    "p1171",
    level=1,
    cls="wizard",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD, Keyword.EVOCATION],
    attack=Attack(INT, vs=FORT),
)
def p1171(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.int_mod, dtype=DamageType.COLD)
        c.dazed()
    else:
        c.slowed()


@power(
    "p1424",
    level=1,
    cls="wizard",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD, Keyword.ZONE, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p1424(c: Cast) -> None:
    """Difficult ground and nothing else, so a plain zone rather than a
    hazard."""
    if c.strike():
        c.damage("1d6", c.int_mod, dtype=DamageType.COLD)
        c.prone()
    if c.first:
        _yours_to_end(c, c.zone(c.area(), until=When.EONT, difficult=True))


@power(
    "p416",
    level=1,
    cls="wizard",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.NECROTIC, Keyword.NECROMANCY],
    attack=Attack(INT, vs=FORT),
)
def p416(c: Cast) -> None:
    if c.strike():
        c.damage("1d10", c.int_mod, dtype=DamageType.NECROTIC)
        c.weakened()
    else:
        c.half_damage("1d10", c.int_mod, dtype=DamageType.NECROTIC)


@power(
    "p451",
    level=1,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(2, within=20),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.CHARM, Keyword.ENCHANTMENT],
    attack=Attack(INT, vs=WILL),
)
def p451(c: Cast) -> None:
    """No damage at all -- the whole power is the condition.

    "First Failed Saving Throw" is `escalate`, which runs on a failed save:
    the slow ends and unconsciousness replaces it. The replacement carries no
    escalation of its own, so it cannot fire twice. The miss line is the same
    condition without that clause, as printed.
    """

    def worsen(eff: Effect) -> None:
        c.world.effects.end(eff, "worsened")
        c.unconscious(on=eff.owner)

    if c.strike():
        c.condition(Condition.SLOWED, until=When.SAVE_ENDS, escalate=worsen)
    else:
        c.slowed(until=When.SAVE_ENDS)


@power(
    "p464",
    level=1,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.ACID, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p464(c: Cast) -> None:
    """The second block is `p464b`, and it is a free action rather than part
    of this one, so it is used rather than inlined. The Effect line makes it
    unconditional on the primary attack landing.
    """
    primary = c.target
    if c.strike():
        c.damage("2d8", c.int_mod, dtype=DamageType.ACID)
        c.ongoing(5, DamageType.ACID)
    else:
        c.half_damage("2d8", c.int_mod, dtype=DamageType.ACID)
        c.ongoing(2, DamageType.ACID)
    if primary is not None:
        c.use_power("p464b", on=primary, spend=False)


@power(
    "p465",
    level=1,
    cls="wizard",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20),
    # **"One creature or object"**, the printed Primary Target. The
    # aiming half was already written -- `objects=True` unions
    # `query.scenery` into the pool -- and what was missing is that a
    # `Scenery` carried no defences, so an attack on one had nothing to
    # roll against. `terrain.object_defences` is the DMG page-65 table.
    #
    # No `loose=`: this card says "object" without the word unattended,
    # unlike `monk.p13128`. #1233.
    target=Target("enemy", 1, objects=True),
    keywords=[*ARCANE_IMPLEMENT, Keyword.FORCE, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p465(c: Cast) -> None:
    """The second block is `p465b`. Only on a hit, and only at enemies --
    unlike p464, which catches everything in the burst.

    **"One creature or object", and the object half is dropped.** The note
    here said "objects are not on the board" and that is **false** -- there
    is an `"object"` side in `_SIDES`, `candidates` fills it from
    `query.scenery`, and the audit board places a loose Medium one. What is
    true is narrower and is why the clause still cannot be written: a
    scenery object carried **no `Defences` and no `Health`**, so there
    was nothing for `+X vs REF` to roll against and nothing for 2d8 force
    to come off.

    **Both halves have since arrived and this row carries no marker.**
    `terrain.put` lays `object_defences(size)` -- DMG page 65's Object
    Properties table, by size -- and `hp` is the caller's, opt-in, so a
    thing a module states hit points for has `Health`. `Scenery.defences`
    was the symbol and is no longer this row's.

    Aiming at it stopped being part of the gap earlier:
    `Target(objects=True)` unions the scenery into the pool and
    `p11358`/`p11273` are already paid by it, a slide needing no
    defences. #1216. Found by `scripts/targets.py`, which had nothing to
    say about the premise and everything to say about the declaration.
    #855, #1217.
    """
    primary = c.target
    if not c.strike():
        return
    c.damage("2d8", c.int_mod, dtype=DamageType.FORCE)
    if primary is not None:
        c.use_power("p465b", on=primary, spend=False)
