"""Unseen until it attacks, on a creature that hits harder while its victim can't see it."""

from __future__ import annotations

from combat_engine.engine import Cast, When
from combat_engine.engine.durations import Effect
from combat_engine.engine.events import AttackRolled, PowerResolved, RelationCleared
from combat_engine.engine.relations import Relation


def until_its_attack_is_over(
    c: Cast, *holds: Effect | None, listen: When = When.EONT,
) -> None:
    """End `holds` once an attack power of its own is done.

    Not on the roll: the hit and its damage still ask who can see it. A power made of two
    attacks is one power, so the veil lasts through both. The kernel shows an attacker
    once its roll is settled, before the damage, so that is put back till then. #2542.
    `listen` is how long the veil could last.
    """
    me, world = c.me, c.world
    rolled: list[bool] = []

    def swung(ev: AttackRolled) -> None:
        if ev.attacker == me:
            rolled.append(True)

    def over(ev: PowerResolved) -> None:
        if ev.actor != me or not rolled:
            return
        if any(who == me and ref != ev.power for who, ref in world.in_flight):
            return      # one swing of a power that is still going
        for hold in holds:
            if hold is not None and not hold.ended:
                world.effects.end(hold, "it attacked")
        for one in listening:
            world.effects.end(one, "it attacked")

    def shown(ev: RelationCleared) -> None:
        if (ev.kind_ is Relation.HIDDEN_FROM and ev.source == me and ev.why == "attacked"
                and any(hold is not None and not hold.ended for hold in holds)):
            world.relations.set(Relation.HIDDEN_FROM, me, ev.target)

    listening = [
        c.watch(RelationCleared, shown, until=listen, on=me, label=f"{c.ref} still unseen"),
        c.watch(AttackRolled, swung, until=listen, on=me, label=f"{c.ref} swung"),
        c.watch(PowerResolved, over, until=listen, on=me, label=f"{c.ref} over"),
    ]
