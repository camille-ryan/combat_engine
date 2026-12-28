"""A creature that sees somebody, or everybody, badly.

"All creatures have concealment against the target" is read off whoever is attacked, as
all concealment is: melee and ranged attacks only, and the larger of it and cover. A
penalty to the target's attack rolls is neither. #2323.
"""

from __future__ import annotations

from collections.abc import Callable

from combat_engine.engine import AttackDeclared, Cast, Effect, When, Window
from combat_engine.engine.query import creatures, distance_between


def sees_badly(
    c: Cast, victim: int, hold: Effect | None = None, *, until: When = When.EONT,
    beyond: int = 0, whom: Callable[[int], bool] | None = None, total: bool = False,
) -> Effect | None:
    """Everybody has concealment from `victim`, or `whom` does.

    `beyond=1` is "creatures not adjacent to it", asked at every attack. It lasts as long
    as `hold`, the one its card ties it to; with none, a hold of its own on the victim, so
    that "save ends" is the victim's save and one save clears it from everybody.
    """
    if hold is None:
        hold = c.effect(c.ref, until=until, on=victim)
    if hold is None:
        return None
    kept = hold
    hidden: set[int] = set()

    def hide(who: int) -> None:
        if who == victim or who in hidden or (whom is not None and not whom(who)):
            return
        hidden.add(who)
        veil = c.conceal(
            on=who, until=When.ENCOUNTER, total=total,
            when=lambda ctx: ctx.get("attacker") == victim
            and distance_between(c.world, victim, who) > beyond,
        )
        if veil is not None:
            kept.on_end.append(lambda: c.world.effects.end(veil, "it sees clearly again"))

    for who in creatures(c.world):
        hide(who)

    def late(ev: AttackDeclared) -> None:
        """Somebody who came after."""
        if ev.attacker == victim and not kept.ended:
            hide(ev.target)

    kept.subs.append(
        c.world.bus.on(AttackDeclared, late, window=Window.BEFORE, owner=c.me))
    return kept
