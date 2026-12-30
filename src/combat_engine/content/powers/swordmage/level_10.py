"""Swordmage, level 10: the utilities.

`p5753` undoes a condition rather than applying one, and there is no method
for that -- so it reaches into the live effects and ends the hold that is
carrying the prone. Everything else here is a stance or a blink.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    PERSONAL,
    REF,
    SELF,
    WILL,
    Cast,
    Condition,
    ConditionApplied,
    Fell,
    Hit,
    Keyword,
    Trigger,
    When,
    World,
    about_me,
    both,
    by_melee,
    by_ranged,
    hits_me,
    power,
    targets_me,
)
from combat_engine.engine.dsl import get

from . import beside


def _prone_on_me(world: World, me: int, ev: Any) -> bool:
    """`ConditionApplied` names its subject `target`, so `about_me` would be
    false here forever. `targets_me` is the half of this that is ready-made;
    the condition itself has no predicate of its own."""
    return targets_me(world, me, ev) and getattr(ev, "condition", None) is Condition.PRONE


@power(
    "p10437",
    level=10,
    cls="swordmage",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.STANCE],
)
def p10437(c: Cast) -> None:
    """One bonus, sized by the build. Written as a +1 plus a gated +1 it
    would come to +1 forever, since two power bonuses do not add."""
    me = c.me
    step = 2 if c.build("assault") else 1
    stance = c.stance(label=c.ref)

    def guard(ev: Hit) -> None:
        if ev.attacker != me or not by_melee(c.world, me, ev):
            return
        p = get(ev.power or "")
        if p is None or Keyword.WEAPON not in p.keywords:
            return
        for what in (AC, FORT, REF, WILL):
            c.bonus(what, step, on=me, until=When.SONT, kind="power")

    rider = c.watch(Hit, guard, until=When.ENCOUNTER, on=me, label=c.ref)
    stance.on_end.append(lambda: c.world.effects.end(rider, "stance ended"))


@power(
    "p3368",
    level=10,
    cls="swordmage",
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.TELEPORTATION],
    trigger="an enemy within 20 squares of you hits you with a ranged attack",
    on=Trigger(
        Hit,
        both(hits_me, by_ranged),
        "an enemy within 20 squares of you hits you with a ranged attack",
    ),
)
def p3368(c: Cast) -> None:
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    spot = beside(c, foe)
    if spot is not None:
        c.teleport(c.distance(foe) + 1, to=spot)


@power(
    "p3957",
    level=10,
    cls="swordmage",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.STANCE],
)
def p3957(c: Cast) -> None:
    """The three skill bonuses are not board state; the speed and the rough
    ground are."""
    me = c.me
    stance = c.stance(label=c.ref)
    for rider in (
        c.bonus("speed", 2, on=me, until=When.ENCOUNTER, kind="power"),
        c.ignores_difficult(on=me, until=When.ENCOUNTER),
    ):
        if rider is not None:
            stance.on_end.append(lambda r=rider: c.world.effects.end(r, "stance ended"))


@power(
    "p3958",
    level=10,
    cls="swordmage",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def p3958(c: Cast) -> None:
    """An Athletics check at +10, jumped as far as it allows.

    **"Jumping is not modelled as movement" was the reason and it stopped
    being true**: `c.jump` is a move that clears what is in the way and
    lands somewhere legal, and `c.check` rolls a skill. Both were there.

    **Divided by 5, not 10, and the card is why.** A long jump covers the
    check result over 10 in squares -- *unless you moved at least 2 squares
    first, when it is over 5*. This card says "you are considered to have a
    running start", which is exactly that exemption, so the 5 is the
    printed reading rather than a generous one. Looked up, not guessed.

    Floored, because the rule says not to round."""
    rolled = c.check("athletics", bonus=10)
    c.jump(max(0, rolled.total // 5))


@power(
    "p5753",
    level=10,
    cls="swordmage",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
    trigger="you are knocked prone or fall",
    on=(
        Trigger(ConditionApplied, _prone_on_me, "you are knocked prone"),
        Trigger(Fell, about_me, "you fall"),
    ),
)
def p5753(c: Cast) -> None:
    """A free action answers after the fact, so the prone has landed by the
    time this runs and has to be taken off again. A fall is answered before
    the landing."""
    if isinstance(c.trigger, Fell):
        c.cushion()
        return
    for eff in list(c.world.effects.of(c.me)):
        if Condition.PRONE in eff.conditions:
            c.world.effects.end(eff, c.ref)


@power(
    "p3367",
    level=10,
    cls="swordmage",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def p3367(c: Cast) -> None:
    """Left out of the first pass: the +2 is worked out inside
    `query.has_combat_advantage` from the board, so no modifier reached it
    until that read a key. `c.no_advantage` shuts all four routes, which is
    what "to any of your enemies" means."""
    c.no_advantage(until=When.EONT)


@power(
    "p3369",
    level=10,
    cls="swordmage",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.STANCE],
)
def p3369(c: Cast) -> None:
    """The field the class page gives every swordmage, spread over the other
    three defences.

    Refused for a long while on the grounds that nothing laid the field at
    all -- true until `cf:swordmage-f2` was written, and the reason this
    reads that row's own `warding` rather than a number of its own. "Its
    bonus" is whatever the grip is worth at the moment of the roll, so the
    same two-modifier shape is repeated here and the larger of the pair
    wins inside this row's bucket. AC is left alone: the feature already
    covers it, and a second +1 there would be this row paying twice.
    """
    from combat_engine.content.features.defenders_sa import warding

    me, world = c.me, c.world
    stance = c.stance(label=c.ref)

    def at_least(size: int) -> Any:
        return lambda _ctx: warding(world, me) >= size

    for what in (FORT, REF, WILL):
        for size in (1, 3):
            rider = c.bonus(
                what, size, on=me, until=When.ENCOUNTER, stacks=False,
                when=at_least(size),
            )
            if rider is not None:
                stance.on_end.append(
                    lambda r=rider: c.world.effects.end(r, "stance ended")
                )
