"""A Stealth check a card hands out, with something to hide behind and no action spent."""

from __future__ import annotations

from combat_engine.engine import Cast, When
from combat_engine.engine.query import concealment_of, cover_between, light_concealment
from combat_engine.engine.types import Cover


def tries_to_hide(
    c: Cast, *, bonus: int = 0, always: int = 0, need: Cover = Cover.PARTIAL,
    cover: bool = True,
) -> bool:
    """*"If it has cover or concealment, it can make a Stealth check to become hidden."*

    One check, against the sharpest of the enemies it has something to hide behind.
    `always` is a result the card gives instead of the roll. `cover=False` is a card that
    asks for concealment alone.
    """
    world, me = c.world, c.me

    def behind(foe: int) -> bool:
        kinds = [concealment_of(world, me), light_concealment(world, foe, me)]
        if cover:
            kinds.append(cover_between(world, foe, me))
        return max(kinds) >= need

    blocked = [foe for foe in c.enemies() if behind(foe)]
    if not blocked:
        return False
    dc = max(c.passive("perception", of=foe) for foe in blocked)
    if always < dc if always else not c.check("stealth", dc, bonus=bonus):
        return False
    for foe in blocked:
        c.hide(from_=foe, until=When.ENCOUNTER, checked=True)
    return True


def hides_at_the_start(c: Cast) -> None:
    """*"...when it rolls initiative"*, so called from the body, as the trait comes on.

    The rolls are made before any trait is on: one that watches for its own first roll
    never hears it. #2637.
    """
    tries_to_hide(c)
