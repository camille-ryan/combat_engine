"""A creature that turns into another stat block, and back."""

from __future__ import annotations

from combat_engine.engine import ActionType, Cast, Condition, When
from combat_engine.engine.components import (
    Defences,
    Defenses,
    Health,
    Ident,
    Initiative,
    Movement,
    Position,
    Powers,
    Stats,
)
from combat_engine.engine.movement import make_room, place
from combat_engine.engine.query import alive

#: What a block is made of. Hit points stay its own, on the cards that use this.
_WORN = (Ident, Stats, Defenses, Defences, Movement, Initiative, Powers)


def wears_block(c: Cast, block: str, *, revert: ActionType) -> None:
    """"It uses that creature's statistics instead of its own, except for hit points."

    Its own traits go quiet meanwhile, since they are its own statistics. It has the other's
    actions and not its own, and the way back is an offer of the shape itself.
    """
    me, world = c.me, c.world
    label = f"{c.ref} shape"
    if any(eff.label == label for eff in world.effects.of(me)):
        return
    mine = [world.need(me, kind) for kind in _WORN]
    health = world.need(me, Health)
    seat = world.need(me, Position)
    size = seat.size
    traits = [eff for eff in world.effects.of(me)
              if eff.source == me and eff.when is When.ENCOUNTER and not eff.suspended]
    if not c.transform(block, on=me):
        return
    world.add(me, health)
    make_room(world, me)
    for eff in traits:
        world.effects.suspend(eff, "it wears another shape")

    def back() -> None:
        for bit in mine:
            world.add(me, bit)
        seat.size = size
        if alive(world, me) and not c.is_(Condition.REMOVED, on=me):
            place(world, me, seat.square)
        for eff in traits:
            world.effects.resume(eff)

    c.form(on=me, until=When.ENCOUNTER, revert=revert, label=label).on_end.append(back)
