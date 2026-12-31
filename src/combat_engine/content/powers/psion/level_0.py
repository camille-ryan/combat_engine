"""Psion, level 0: the class features.

None of the six prints an Augment line, so the `augment` call the rest of
the class makes has nothing to do here. Three of them move objects, conjure
objects or send a sentence, and carry `out_of_combat=True` rather than an
invented combat effect.
"""

from __future__ import annotations

from combat_engine.engine import (
    ENCOUNTER,
    FREE,
    MINOR,
    NO_TARGET,
    ONE_CREATURE,
    STANDARD,
    ActionType,
    Cast,
    CloseBurst,
    Keyword,
    Ranged,
    When,
    power,
)
from combat_engine.engine.components import Position
from combat_engine.engine.events import ActionSpent
from combat_engine.engine.query import hindering_at

PSIONIC = [Keyword.PSIONIC]
PSIONIC_CONJURATION = [Keyword.PSIONIC, Keyword.CONJURATION]


@power(
    "p11267",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=PSIONIC,
    out_of_combat=True,
)
def p11267(c: Cast) -> None:
    """The target is an object of twenty pounds or less, and the engine has
    no objects -- only creatures, conjurations and squares. Everything the
    row does is done to one."""
    c.note(f"{c.ref}: lifts and moves a small object, and keeps it aloft")


@power(
    "p11268",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=FREE,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=PSIONIC,
)
def p11268(c: Cast) -> None:
    """"But not into hindering terrain" is `c.slide(avoid=)`.

    **Written, and the old note read the gap one layer too high.** It
    said the constraint is on the destination and *"the destination is
    the decider's: `to=` names one square outright, which is a different
    sentence"* -- both true, and the conclusion that there was nothing to
    pass was not. `movement.forced` has taken `avoid=` all along and
    filters in `_forced_square` **before** the decider is asked, which is
    the whole point: the card forbids the square as a **rule**, so
    leaving it to the policy would let a headless run break the printed
    line. `c.push` passed it and `c.slide` did not.

    `p11582` is the same printed sentence on a shove and has been
    written that way; this is its slide. With every square forbidden the
    slide stops where it stands, so the constraint costs the slide rather
    than redirecting it. #1544.
    """
    c.slide(3 if c.level >= 21 else 2 if c.level >= 11 else 1,
            avoid=hindering_at)


@power(
    "p13300",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=PSIONIC_CONJURATION,
)
def p13300(c: Cast) -> None:
    """It goes when anything hurts it, and your own powers may start from its square.

    It moves with a move action of yours, whatever you do with that action yourself.
    """
    world, me = c.world, c.me
    shard = c.conjure(label=c.ref, until=When.ENCOUNTER, sustain=None, defences_of=me)
    if not shard:
        return
    c.endable(shard)
    c.blocks_entry(on=shard)
    c.cast_from(shard, optional=True, melee=True, blast=True, burst=True,
                only=(("psion",),), until=When.ENCOUNTER)

    def follows(ev: ActionSpent) -> None:
        spot = world.get(shard, Position)
        if ev.actor != me or ev.cost is not ActionType.MOVE or spot is None:
            return
        free = [sq for sq in world.reachable_squares(shard, c.speed_of())
                if world.grid.occupant(sq) is None]
        if free:
            spot.square = world.decide(
                me, "move", [spot.square, *sorted(free)], f"{c.ref}: where the fragment goes")

    c.watch(ActionSpent, follows, until=When.ENCOUNTER, on=me, label=f"{c.ref} follows")


@power(
    "p13301",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=PSIONIC_CONJURATION,
    out_of_combat=True,
)
def p13301(c: Cast) -> None:
    """A weapon or a piece of adventuring gear. `Gear` is set at build time
    and the object here is equipment rather than anything on the board."""
    c.note(f"{c.ref}: conjures one mundane object, no larger than a person carries")


@power(
    "p8224",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=PSIONIC,
)
def p8224(c: Cast) -> None:
    """"The next creature that attacks it" is anybody at all; the relation
    names one beneficiary each, so `to="team"` is as wide as it goes.
    `once=True` is the "next" part.

    The level lines widen the target to two and then three creatures. The
    header's count is a number, not a function of level, so the base is
    written and the widening is named in the report.
    """
    c.grants_advantage(until=When.EONT, to="team", once=True)


@power(
    "p8225",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=FREE,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=PSIONIC,
    out_of_combat=True,
)
def p8225(c: Cast) -> None:
    """Twenty-five words, and a reply. There is no combat effect at all."""
    c.note(f"{c.ref}: sends a silent message, and hears one back")
