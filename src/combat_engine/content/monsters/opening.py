"""A Stealth check a card hands out, with something to hide behind and no action spent."""

from __future__ import annotations

from combat_engine.engine import Cast
from combat_engine.engine.types import Cover


def tries_to_hide(
    c: Cast, *, bonus: int = 0, always: int = 0, need: Cover = Cover.PARTIAL,
    cover: bool = True,
) -> bool:
    """*"If it has cover or concealment, it can make a Stealth check to become hidden."*

    One check, held against each of the enemies it has something to hide from behind.
    `always` is a result the card gives instead of the roll. `cover=False` is a card that
    asks for concealment alone.
    """
    return c.hide(
        check=True, need=need, cover=cover, bonus=bonus, always=always) is not None


def hides_at_the_start(c: Cast) -> None:
    """*"...when it rolls initiative"*, so called from the body, as the trait comes on.

    The rolls are made before any trait is on: one that watches for its own first roll
    never hears it. #2637.
    """
    tries_to_hide(c)
