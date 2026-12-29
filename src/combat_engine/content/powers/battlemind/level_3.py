"""Battlemind, level 3."""

from __future__ import annotations

from typing import Any

from combat_engine.content.powers.augment import augment
from combat_engine.engine import (
    AC,
    AT_WILL,
    CHA,
    CON,
    ONE_CREATURE,
    REF,
    STANDARD,
    WILL,
    Attack,
    Augment,
    Cast,
    Condition,
    DamageApplied,
    DamageType,
    Keyword,
    Melee,
    MoveEnd,
    Position,
    TurnEnd,
    TurnStart,
    When,
    distance,
    get,
    power,
    query,
    spread,
)
from combat_engine.engine.events import AdjacencyGained
from combat_engine.engine.types import ActionType

from . import PSIONIC_WEAPON, teleport_beside


@power(
    "p11163",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
)
def p11163(c: Cast) -> None:
    """"Until the target is adjacent to him" is the `AdjacencyGained` half,
    and Augment 1 is simply not arming it. Augment 2 hides every ally rather
    than one; the printed "while they aren't adjacent to it" would let an
    ally's invisibility come back when it stepped away again, and an
    invisibility is a relation rather than a gated modifier, so here it ends
    for good on the first time that ally is reached -- the same rule the
    unaugmented row applies to its one ally."""
    spent = augment(c)
    victim = c.target
    if victim is None or not c.strike():
        return
    c.damage(c.w(2) if spent == 2 else c.w(), c.con_mod)
    mates = [a for a in c.within(5, side="ally") if a != c.me]
    if not mates:
        return
    if spent == 2:
        chosen = mates
    else:
        one = c.choose(mates, "who goes unseen")
        if one is None:
            return
        chosen = [one]
    hidden = {mate: c.invisible(to=victim, on=mate, until=When.EONT) for mate in chosen}

    def closed(ev: AdjacencyGained) -> None:
        for mate, held in hidden.items():
            if held is not None and {ev.actor, ev.other} == {mate, victim}:
                c.world.effects.end(held, "the target is adjacent")

    if spent != 1:
        c.watch(AdjacencyGained, closed, until=When.EONT, on=c.me)


@power(
    "p11164",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=REF),
)
def p11164(c: Cast) -> None:
    """The unaugmented form is the bare attack. Both augments defeat
    insubstantiality: Augment 1 for this blow only, which is
    `c.ignore_condition` -- the quality is suppressed rather than cured, so
    it is still there afterwards -- and Augment 2 for the turn."""
    spent = augment(c)
    ghostly = c.is_(Condition.INSUBSTANTIAL)
    lifted = None
    if spent:
        lifted = c.ignore_condition(
            Condition.INSUBSTANTIAL, until=When.EOT if spent == 1 else When.EONT
        )
    if c.strike():
        extra = c.wis_mod if spent == 1 and ghostly else 0
        c.damage(c.w(2) if spent == 2 else c.w(), c.con_mod + extra)
    # "Against this attack" and no longer: Augment 1's suppression is ended
    # here rather than left on a clock, which would cover the rest of the
    # turn as well.
    if spent == 1 and lifted is not None:
        c.world.effects.end(lifted, "the attack is over")


@power(
    "p12422",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.FORCE, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
    augments=(
        Augment(1, reach=Melee(1, grows=1)),
        Augment(2, reach=Melee(1, grows_by=CHA)),
    ),
)
def p12422(c: Cast) -> None:
    """Both augments are reach, and the difference between them is the whole
    of what `#1315` was about.

    **Both are INCREASES, and writing them as sizes is why Augment 1 never
    worked.** It was `Augment(1, reach=Melee(2))`, unmarked, and this row
    prints *"Melee weapon"* -- so `_reach_of` takes its by-weapon branch,
    which answers `(weapon reach) + GIVES[ref] + stretch` and **never
    reads `size`**, exactly as its own docstring says of the `stretch` it
    once discarded. Six such overrides across four rows were being thrown
    away. `#1315`.

    `p4313` is the row that does work and shows the shape: it prints
    *"Melee weapon +1 reach"*, the ETL recorded the 1 in `GIVES`, and the
    sum picks it up. `GIVES` is keyed by **ref**, so it can say what a card
    grants and not what one of its augments grants -- which is the gap
    `Range.grows` fills.

    **Augment 2 is the only variable one in the corpus**, and `grows_by`
    reads the modifier off the creature at `_reach_of`, which holds the
    world and the actor. It adds rather than replaces, and cannot shorten
    the printed reach: *"increases by"* is the printed word, so a Charisma
    of 8 adds nothing instead of taking a square away.

    Its stronger Hit line lands with it -- 2[W] and a three-square slide --
    which the old note deliberately withheld on the ground that half a
    clause is worse than none. The slide is anchored on the caster's
    square, which is what *"to a square adjacent to you"* means."""
    spent = c.augment
    if c.strike():
        c.damage(
            c.w(2) if spent == 2 else c.w(), c.con_mod,
            dtype=DamageType.FORCE,
        )
        c.slide(3 if spent == 2 else 1, anchor=c.here)


@power(
    "p13039",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.TELEPORTATION, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
    augments=(
        Augment(1, reach=Melee(1, grows=1)),
        Augment(2),
    ),
)
def p13039(c: Cast) -> None:
    """Augment 2 is 2[W] and a second recall if the target runs -- "more than
    2 squares on its next turn" measured from where its turn began, so the
    square it started in is caught on the move itself.

    Augment 1 is a square of extra reach, which is the header, so it is
    declared there and the spend is settled before the target is chosen."""
    spent = augment(c, 1, 2) == 2
    victim = c.target
    if victim is None or not c.strike():
        return
    c.damage(c.w(2) if spent else c.w(), c.con_mod)
    teleport_beside(c, victim, c.me)
    if not spent:
        return
    began: dict[str, Any] = {}

    def began_turn(ev: TurnStart) -> None:
        at = c.world.get(victim, Position) if ev.actor == victim else None
        if at is not None:
            began["at"] = at.square

    def ran(ev: MoveEnd) -> None:
        start = began.get("at")
        if ev.actor == victim and start is not None and distance(start, ev.at) > 2:
            began.pop("at")
            teleport_beside(c, victim, c.me)

    c.watch(TurnStart, began_turn, until=When.EOTNT, on=victim, label=c.ref)
    c.watch(
        MoveEnd, ran, until=When.EOTNT, on=victim, label=c.ref,
        action=ActionType.IMMEDIATE_REACTION,
    )


@power(
    "p13040",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.TELEPORTATION, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
)
def p13040(c: Cast) -> None:
    """Augment 1 adds the modifier to the damage. Augment 2 also widens the
    blink: any damage at all sets it off, from anywhere, and it goes 3
    squares rather than 2."""
    spent = augment(c)
    if c.strike():
        c.damage(c.w(2) if spent == 2 else c.w(), c.con_mod if spent else 0)
    elif spent != 2:
        return      # only Augment 2 prints the blink as an Effect

    def blink(ev: DamageApplied) -> None:
        if ev.target != c.me:
            return
        if spent == 2:
            c.teleport(3)
            return
        if ev.source is not None and ev.source in c.enemies() and not c.adjacent(ev.source):
            c.teleport(2)

    c.watch(DamageApplied, blink, until=When.SONT, on=c.me, action=ActionType.IMMEDIATE_REACTION,
            waits=True)


@power(
    "p13041",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=WILL),
    augments=(
        Augment(1, reach=Melee(5)),
        Augment(2, reach=Melee(5)),
    ),
)
def p13041(c: Cast) -> None:
    """Both augments print Melee 5, which is the header's reach and is
    measured before the body runs, so both are declared there -- and with
    the reach declared, the longer pull and the prone that come with them
    are writable below.

    **Written: `c.confine(to=)` was the wrong name for `c.leash`.** "The
    target can move only to squares adjacent to you" is a tether with a
    radius of 1 anchored on the caster, and `c.leash` is read in
    `movement.reachable`, so a square off the tether is never offered
    rather than punished after the step. The anchor is a creature, which
    is what makes it follow the caster the way the printed line does.
    `until=When.EONT` is the card's own clock, in place of the verb's
    save-ends default -- this one times out, it is not saved out of."""
    spent = augment(c, 1, 2)
    if not c.strike():
        return
    victim = c.target
    c.damage(c.w() if spent == 2 else 0, c.con_mod)
    c.pull(4 if spent else 1)
    if spent == 2:
        c.prone()
    if victim is not None:
        c.leash(1, to=c.me, on=victim, until=When.EONT)


@power(
    "p13042",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
)
def p13042(c: Cast) -> None:
    """Augment 1 lengthens the step to your speed. Augment 2 replaces it with
    a charge at somebody else that gives no openings."""
    spent = augment(c)
    victim = c.target
    if c.strike():
        c.damage(c.w(), c.con_mod)
    if not c.last:
        return
    others = [e for e in c.enemies() if e != victim]
    if spent == 2:
        safe = c.no_provoke(when=lambda ctx: ctx["move_kind"] == "charge")
        c.charge_one(among=others)
        if safe is not None:
            c.world.effects.end(safe, "the charge is over")
        return
    far = c.speed_of() if spent else 2
    near = spread(frozenset().union(*(query.squares(c.world, e) for e in others)), 1)
    spots = [sq for sq in c.world.reachable_squares(c.me, far, kind="shift") if sq in near]
    if spots:
        c.shift(far, to=c.world.decide(c.me, "shift", spots, f"{c.ref}: shift {far}"))


@power(
    "p13466",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
)
def p13466(c: Cast) -> None:
    """This row prints no Augment 1, only an Augment 2, which raises the dice
    and extends the concealment to the allies beside you.

    The concealment is `c.conceal` on whoever has it, gated on the attacker
    being the target. "Until you end your turn in a square not adjacent to
    the target" is the end condition, so it is checked at `TurnEnd` rather
    than held on a clock."""
    spent = augment(c, 2)
    victim = c.target
    if not c.strike():
        return
    c.damage(c.w(2) if spent else c.w(), c.con_mod)
    if victim is None:
        return

    def theirs(ctx: dict[str, Any]) -> bool:
        return ctx.get("attacker") == victim

    hidden = [c.conceal(on=c.me, until=When.ENCOUNTER, when=theirs)]
    if spent:
        hidden += [
            c.conceal(on=a, until=When.ENCOUNTER, when=theirs)
            for a in c.within(1, side="ally") if a != c.me
        ]

    def checked(ev: TurnEnd) -> None:
        if ev.actor != c.me or c.adjacent(victim):
            return
        for held in hidden:
            if held is not None:
                c.world.effects.end(held, "you ended your turn away from it")

    c.watch(TurnEnd, checked, until=When.ENCOUNTER, on=c.me, label=c.ref)


@power(
    "p2626",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
)
def p2626(c: Cast) -> None:
    """Augment 1 adds a Charisma-sized penalty to the target's melee and
    close attacks, which is a gate on the reach of whatever row it swings --
    the attack context carries the ref and `get` does the rest. Augment 2
    raises the dice and immobilises."""
    spent = augment(c)
    if not c.strike():
        return
    c.damage(c.w(2) if spent == 2 else c.w(), c.con_mod)
    c.grants_advantage(until=When.EONT, to="team")
    if spent == 2:
        c.immobilized(until=When.EONT)
        return

    def up_close(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        return p is not None and p.reach.kind in ("melee", "close_burst", "close_blast")

    if spent:
        c.penalty("attack", c.cha_mod, until=When.EONT, when=up_close)


@power(
    "p2627",
    level=3,
    cls="battlemind",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.FEAR, Keyword.AUGMENTABLE],
    attack=Attack(CON, vs=AC),
)
def p2627(c: Cast) -> None:
    """Augment 1 pushes by Charisma and lengthens every later shove of the
    target by a square. That last is a **negative** `"forced"` modifier on
    the target, because the shove reads resistance off the creature being
    moved and the gate it is handed carries only `how` and `power` -- so it
    lengthens an enemy's shove of the target too, where the card says you or
    your allies. Augment 2 pushes by Charisma and then slides everybody the
    target was left standing next to."""
    spent = augment(c)
    victim = c.target
    if not c.strike():
        return
    c.damage(c.w(), c.con_mod)
    c.push(c.cha_mod if spent else 2)
    if spent == 1:
        c.penalty("forced", 1, until=When.EONT)
    elif spent == 2 and victim is not None:
        for foe in c.within(1, of=victim, side="enemy"):
            if foe != victim:
                c.slide(1, on=foe)
