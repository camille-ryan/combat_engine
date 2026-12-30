"""A cloud that blocks sight for all but its maker and blinds whoever is wholly inside. #2388."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from combat_engine.engine import ActionType, Cast, Effect, Square, When
from combat_engine.engine.events import (
    EnterSquare,
    Event,
    MoveEnd,
    TurnStart,
    ZoneEntered,
    ZoneExited,
)
from combat_engine.engine.query import creatures, squares
from combat_engine.engine.zones import Zone


def blinding_cloud(
    c: Cast,
    area: Iterable[Square],
    *,
    until: When = When.EONT,
    sustain: ActionType | None = None,
    label: str = "",
    maker_sees: bool = True,
    spares: Iterable[int] = (),
    unless: Callable[[int], bool] | None = None,
    obscured: str = "",
    seen_through: str = "",
    no_light: bool = False,
) -> int:
    """Lay it and return the zone, or 0 with no squares to lay it on.

    "Any creature": the maker's allies are blinded too. `spares` are the others it does
    nothing to, and `unless` is who its darkness blinds nobody of, asked at every look.
    """
    ground = frozenset(area)
    if not ground:
        return 0
    immune = set(spares) | ({c.me} if maker_sees else set())
    cloud = c.zone(
        ground, label=label or c.ref, until=until, sustain=sustain, blocks_sight=True,
        exempt=immune, obscured=obscured, seen_through=seen_through, no_light=no_light,
    )
    blinds_inside(c, cloud, seen_through=seen_through, unless=unless)
    return cloud


def blinds_inside(
    c: Cast, cloud: int, *, seen_through: str = "",
    unless: Callable[[int], bool] | None = None,
) -> None:
    """Whoever stands wholly in the zone is blind until it leaves or the zone goes."""
    world, me = c.world, c.me
    held: dict[int, Effect] = {}

    def look(_ev: Event | None = None) -> None:
        zone = world.get(cloud, Zone)
        inside = set() if zone is None else {
            who for who in creatures(world)
            # The zone itself is asked who is immune: f1305 adds to it later.
            if who not in zone.exempt
            and (where := squares(world, who)) and where <= zone.squares
            and not (seen_through and c.has_sense(seen_through, on=who))
            and not (unless is not None and unless(who))
        }
        for who in sorted(set(held) - inside):
            world.effects.end(held.pop(who), "out of the cloud")
        for who in sorted(inside - set(held)):
            blind = c.blinded(until=When.ENCOUNTER, on=who)
            if blind is not None:
                held[who] = blind

    def lifted() -> None:
        while held:
            world.effects.end(held.popitem()[1], "the cloud is gone")

    zone = world.get(cloud, Zone)
    if zone is not None and zone.effect is not None:
        zone.effect.on_end.append(lifted)
        # Steps as well as entering: a big creature is inside once all of it is.
        for kind in (ZoneEntered, ZoneExited, EnterSquare, MoveEnd, TurnStart):
            zone.effect.subs.append(world.bus.on(kind, look, owner=me))
    look()
