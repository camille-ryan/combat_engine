"""A creature that gets back up: one printed sentence, on two dozen stat blocks."""

from __future__ import annotations

from collections.abc import Callable

from combat_engine.engine import (
    ActionType,
    Cast,
    Condition,
    DamageApplied,
    DamageType,
    Dropped,
    Hit,
    When,
)
from combat_engine.engine.components import Health, Undying
from combat_engine.engine.query import alive


def gets_back_up(
    c: Cast,
    hp: int,
    *ends_it: DamageType,
    as_move: bool = False,
    times: int = 0,
    gone: bool = False,
    burns: Callable[[], bool] | None = None,
    crit_after: bool = False,
    falls: Callable[[], object] | None = None,
    returns: Callable[[], object] | None = None,
) -> None:
    """"Reduced to 0 by an attack that does not deal acid or fire damage, it rises on its
    next turn with 10 hit points."

    It is never dead in between, or `Effects.bereave` would take this very watch away and
    the fight could be over. So it lies there at 1 hit point, out cold and prone, and any
    blow that isn't one of `ends_it` leaves it at 1.

    `as_move` is "(as a move action)": it stands as it rises, and has no move left.
    `times` is how often, 0 for no limit. `gone` is for one nobody can reach until then.
    `burns` is asked before one of `ends_it` finishes it as it lies there. `crit_after`
    is "if it takes a critical hit after using this, it is destroyed".
    """
    me, world = c.me, c.world
    down = f"{c.ref} down"
    c.revives_unless(*ends_it, on=me)
    mark = world.need(me, Undying)
    burned: list[bool] = [False]
    rose: list[int] = [0]
    over: list[bool] = [False]

    def lying() -> bool:
        return any(eff.label == down for eff in world.effects.of(me))

    def took(ev: DamageApplied) -> None:
        if ev.target == me:
            burned[0] = bool(set(ends_it) & set(ev.types()))

    def rise() -> None:
        health = world.get(me, Health)
        # Killed as it lay there, or the trait or the fight is over.
        if health is None or world.effects.closing or not alive(world, me) or trait.ended:
            return
        c.heal(max(0, hp - health.hp), on=me)
        enc = world.encounter
        if as_move and world.turn == me and enc is not None and enc.spend(me, ActionType.MOVE):
            c.cure(Condition.PRONE, on=me)
        if returns is not None:
            returns()

    def fell(ev: Dropped) -> None:
        health = world.get(me, Health)
        if ev.actor != me or health is None or over[0]:
            return
        if lying():
            if not mark.burned and (not burned[0] or (burns is not None and not burns())):
                health.hp = 1
            return
        if burned[0] or (times and rose[0] >= times):
            return
        rose[0] += 1
        health.hp = 1
        if falls is not None:
            falls()
        if gone:
            c.condition(Condition.REMOVED, on=me, until=When.SONT, label=down, on_end=[rise])
            return
        c.prone(on=me)
        c.condition(Condition.UNCONSCIOUS, on=me, until=When.SONT, label=down, on_end=[rise])

    c.watch(DamageApplied, took, until=When.ENCOUNTER, on=me, label=f"{c.ref} last blow")
    trait = c.watch(Dropped, fell, until=When.ENCOUNTER, on=me, label=f"{c.ref} falls")

    if DamageType.FIRE in ends_it:
        mark.burnable = lambda: lying() and not trait.ended and (burns is None or burns())

    if crit_after:

        def pierced(ev: Hit) -> None:
            if ev.target == me and ev.critical and rose[0]:
                over[0] = True

        def shattered(_ev: Hit) -> None:
            if over[0] and alive(world, me):
                c.kill(on=me)

        c.watch(Hit, pierced, until=When.ENCOUNTER, on=me, label=f"{c.ref} pierced")
        c.watch(Hit, shattered, until=When.ENCOUNTER, on=me, label=f"{c.ref} shattered",
                waits=True)
