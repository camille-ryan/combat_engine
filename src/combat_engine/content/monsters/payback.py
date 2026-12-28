"""A blow back at whoever drew blood: one printed sentence, on sixteen stat blocks."""

from __future__ import annotations

from typing import Any

from combat_engine.engine import Cast, When
from combat_engine.engine.events import Hit, Miss, PowerResolved, TurnEnd


def hit_me_since_my_turn(c: Cast) -> set[int]:
    """Who has landed a blow on this creature since its last turn ended.

    From the end of that turn and not from its latest `TurnStart`: asked on its
    own turn, that one is this turn's, and nobody has hit it yet. #2082.

    Ask it as the next attack rolls and never when the action is spent: a monster
    spends a minor before being hit as often as after.
    """
    recent: set[int] = set()
    for ev in reversed(c.world.bus.log):
        if isinstance(ev, TurnEnd) and ev.actor == c.me and not ev.ghost:
            break
        if isinstance(ev, Hit) and ev.target == c.me:
            recent.add(ev.attacker)
    return recent


def pay_back(c: Cast, hurt: int = 0, *, push: int = 0, kind: str = "power") -> None:
    """"+1 to its next attack roll against an enemy that hit it since its last turn.
    If the attack hits and deals damage, it deals `hurt` extra damage."

    One attack, hit or miss: what it does on a hit is gone if that one misses. #2081.
    """
    me, world = c.me, c.world

    def owed(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") in hit_me_since_my_turn(c)

    aim = c.bonus("attack", 1, on=me, kind=kind, until=When.ENCOUNTER, once=True, when=owed)
    if aim is None:
        return
    # The roll takes `aim`, so from then until that attack is over it is the one.
    blow = c.bonus("damage", hurt, on=me, until=When.ENCOUNTER, once=True,
                   when=lambda ctx: aim.ended and owed(ctx)) if hurt else None
    done: list[bool] = []

    def over(ev: Miss | PowerResolved) -> None:
        mine = ev.attacker if isinstance(ev, Miss) else ev.actor
        if mine != me or not aim.ended or done:
            return
        done.append(True)
        if blow is not None and not blow.ended:
            world.effects.end(blow, "that attack is over")

    def landed(ev: Hit) -> bool:
        """Is this that attack's hit?"""
        if ev.attacker != me or not aim.ended or done:
            return False
        done.append(True)
        return True

    if push:
        c.watch(Hit, lambda ev: c.push(push, on=ev.target), until=When.ENCOUNTER, on=me,
                label=f"{c.ref} push", waits=landed)
    c.watch(Miss, over, until=When.ENCOUNTER, on=me, label=f"{c.ref} missed")
    c.watch(PowerResolved, over, until=When.ENCOUNTER, on=me, label=f"{c.ref} over")
