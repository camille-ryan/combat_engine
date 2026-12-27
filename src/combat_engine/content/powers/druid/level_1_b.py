"""Druid, level 1: the at-will attacks, second half.

The beast form rows begin here, and they are the shortest in the package:
three of them are a die, a modifier and one rider, and the whole of what
makes them beast form rows is the `requires=` gate in the header.

Two of them print "Special: this power can be used as a melee basic attack",
which has nowhere to go -- see the note in `level_1.py`.

`p9634` prints a second stanza: an opportunity action at range 10 against a
target that takes a provoking action. It is `p9634b`, declared in
`second_card.py`, and all this row leaves behind is the pair of holds that
one reads -- the printed Requirement, and which creature was set alight.
The window it answers is **somebody else's**: the engine opens one only for
a creature standing in reach, so no window ten squares away is ever the
druid's own, and another creature's is the board's record that the target
did something provoking.
"""

from __future__ import annotations

from combat_engine.engine import (
    AT_WILL,
    EACH_CREATURE,
    EACH_OTHER,
    FORT,
    ONE_CREATURE,
    REF,
    STANDARD,
    WIS,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    DamageType,
    Keyword,
    Melee,
    Moved,
    MoveEnd,
    Ranged,
    When,
    power,
    spread,
)
from combat_engine.engine.query import squares

from .forms import (
    at_end_of_its_next_turn,
    burns_if,
    in_beast_form,
    zone_hold,
)

PRIMAL_IMPLEMENT = [Keyword.PRIMAL, Keyword.IMPLEMENT]
BEAST_FORM = "you must be in beast form"


@power(
    "p5034",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.AREA, Keyword.COLD],
    attack=Attack(WIS, vs=FORT),
)
def p5034(c: Cast) -> None:
    """No ability modifier on the damage line, which is printed and not an
    omission: this is the one at-will of the set that trades it for an area."""
    if c.strike():
        c.damage("1d6", dtype=DamageType.COLD)
        c.slide(1)


@power(
    "p5036",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.MELEE, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
    basic="melee",
)
def p5036(c: Cast) -> None:
    """Melee touch is reach 1. The printed Special -- usable as a melee basic
    attack -- has no header field to go in; see `level_1.py`."""
    if c.strike():
        c.damage("1d8", c.wis_mod)
        c.slowed()


@power(
    "p5037",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.MELEE, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
    instead_of_basic="charge",
)
def p5037(c: Cast) -> None:
    """"The next creature that attacks it" is as wide as the relation goes in
    one direction: `GRANTS_CA_TO` names beneficiaries, and `to="team"` is
    the whole of the druid's side. An enemy swinging at its own would not
    benefit, which the printed line would allow.
    """
    if c.strike():
        c.damage("1d8", c.wis_mod)
        c.grants_advantage(until=When.EONT, to="team", once=True)


@power(
    "p5038",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.MELEE, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
    basic="melee",
)
def p5038(c: Cast) -> None:
    if c.strike():
        c.damage("1d8", c.wis_mod)
        c.slide(1)


@power(
    "p5039",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.RANGED, Keyword.LIGHTNING],
    attack=Attack(WIS, vs=REF),
)
def p5039(c: Cast) -> None:
    """"Doesn't move at least 2 squares" is counted in steps: `Moved` is one
    step with both ends of it, where `MoveEnd` says only that a move finished
    and a creature that shuffles one square has finished one."""
    if not c.strike():
        return
    c.damage("1d8", c.wis_mod, dtype=DamageType.LIGHTNING)
    victim = c.target
    if victim is None:
        return
    steps = [0]

    def stepped(ev: Moved) -> None:
        if ev.actor == victim:
            steps[0] += 1

    counting = c.watch(
        Moved, stepped, until=When.ENCOUNTER, on=victim, label=f"{c.ref} steps"
    )

    def judge() -> None:
        if steps[0] < 2:
            c.flat(c.wis_mod, dtype=DamageType.LIGHTNING, on=victim, from_attack=False)
        c.world.effects.end(counting, "its turn ended")

    at_end_of_its_next_turn(c, victim, judge)


@power(
    "p5505",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.RANGED, Keyword.FIRE, Keyword.ZONE],
    attack=Attack(WIS, vs=REF),
)
def p5505(c: Cast) -> None:
    """The fire bites enemies only, which `c.burns` cannot say -- it bites
    whoever is standing there. `forms.burns_if` is that method with the
    printed filter and the same once-a-turn latch."""
    if not c.strike():
        return
    c.damage("1d6", dtype=DamageType.FIRE)
    victim = c.target
    if victim is None:
        return
    around = spread(squares(c.world, victim), 1)
    zone = c.zone(around, label=c.ref, until=When.EONT)
    foes = set(c.enemies())
    burns_if(
        c, zone, c.wis_mod, DamageType.FIRE,
        ok=lambda who: who in foes, until=When.EONT,
    )


@power(
    "p7411",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.AREA],
    attack=Attack(WIS, vs=FORT),
)
def p7411(c: Cast) -> None:
    """The secondary is printed as an opportunity action and is written as a
    watch on the target's own move: no window opens for a caster ten squares
    off, and the printed trigger is the leaving rather than the provoking.

    Rolled against Reflex through `c.attack`, since `c.strike` rolls the one
    line the header declares.
    """
    area = c.area()
    if c.strike():
        c.damage("1d6", c.wis_mod)
    victim = c.target
    if victim is None or not area:
        return

    def wandered(ev: MoveEnd) -> None:
        if ev.actor != victim or squares(c.world, victim) & area:
            return
        if not c.may("take the opportunity", who=c.me):
            return
        if c.attack(c.wis_, REF, on=victim):
            c.prone(on=victim)

    c.watch(MoveEnd, wandered, until=When.EONT, on=c.me, once=True, label=c.ref)


@power(
    "p9634",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.RANGED, Keyword.FIRE],
    attack=Attack(WIS, vs=REF),
)
def p9634(c: Cast) -> None:
    """The second stanza is `p9634b`, a row of its own costing an opportunity
    action. What is left here is the window it needs: a hold on the caster,
    which is the printed "must be activated", and one on the creature struck,
    which is how the attack knows whose opening it may answer."""
    if not c.strike():
        return
    c.damage("1d8", c.wis_mod, dtype=DamageType.FIRE)
    victim = c.target
    if victim is None:
        return
    c.effect(c.ref, on=c.me, until=When.SONT)
    c.effect(c.ref, on=victim, until=When.SONT)


@power(
    "p9636",
    level=1,
    cls="druid",
    usage=AT_WILL,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.CLOSE, Keyword.ZONE, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p9636(c: Cast) -> None:
    """The zone is laid once for the whole blast rather than once per target,
    and its riders follow the enemies walking in and out of it."""
    if c.strike():
        c.damage("1d8", c.wis_mod)
    if not c.first:
        return
    area = c.area()
    if not area:
        return
    zone = c.zone(area, label=c.ref, until=When.EONT)
    foes = set(c.enemies())
    zone_hold(
        c, zone,
        lambda who: who in foes,
        lambda who: c.grants_advantage(on=who, to="team", until=When.ENCOUNTER),
        until=When.EONT,
    )
