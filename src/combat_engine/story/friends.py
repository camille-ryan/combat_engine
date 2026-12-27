"""The wounds of a friend who goes along with the party. #2304.

Somebody a page lists as an ally in one fight, and by `lived` in a later one, is the
same person. They come to the next fight as the last one left them: hit points,
healing surges and spent powers. A rest does for them what it does for a hero. One who
is down is on their feet with 1 hit point, as a hero is after a rest.

They are also the same creature: where the page's own one isn't written, something
like it is drawn, and that is drawn once.

By name, since that is all a page gives. An ally of the same name without `lived` is
somebody fresh, unless this very fight is fought again.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from combat_engine.engine.components import Health, Ident, Powers
from combat_engine.engine.query import alive

if TYPE_CHECKING:  # pragma: no cover - typing only
    from combat_engine.engine import World

    from .cast_list import Dressed
    from .module import Scene
    from .save import Campaign


def remember(campaign: Campaign, world: World, helpers: dict[int, str],
             gone: set[int]) -> None:
    """After a fight: how each one who lived came out of it."""
    now: dict[str, list[dict]] = {name: [] for name in helpers.values()}
    for eid, name in helpers.items():
        health = world.get(eid, Health)
        if health is None or eid in gone or not alive(world, eid):
            continue
        powers = world.get(eid, Powers)
        now[name].append({
            "ref": world.need(eid, Ident).ref,
            "hp": max(1, health.hp), "max": health.max_hp, "surges": health.surges,
            "used": dict(powers.used) if powers else {}})
    campaign.worn.update(now)


def _left(campaign: Campaign, scene: Scene) -> dict[str, list[dict]]:
    """Who of the scene's allies is somebody the party knows, by name."""
    same = {a.name for a in scene.allies if a.lived or scene.id in campaign.beside}
    return {name: list(them) for name, them in campaign.worn.items() if name in same}


def same_as_before(campaign: Campaign, scene: Scene, dressed: Dressed) -> None:
    """Whoever was drawn, it is the creature that stood there last time."""
    left = _left(campaign, scene)
    for i, name in enumerate(dressed.ally_names):
        if left.get(name):
            dressed.allies[i] = left[name].pop(0)["ref"]


def as_they_were(campaign: Campaign, scene: Scene, world: World,
                 stood: dict[int, str]) -> None:
    """Before a fight, or when one is called into it."""
    left = _left(campaign, scene)
    for eid, name in stood.items():
        if not left.get(name) or "hp" not in (was := left[name].pop(0)):
            continue
        health = world.need(eid, Health)
        health.hp = min(health.hp, was["hp"])
        health.surges = min(health.surges, was["surges"])
        if (powers := world.get(eid, Powers)) is not None:
            powers.used.update({r: n for r, n in was["used"].items() if r in powers.known})


def who_came(campaign: Campaign, scene: Scene) -> Scene:
    """A talk, with those of its people who had to live through a fight and did."""
    if not any(n.lived for n in scene.npcs):
        return scene
    here = [n for n in scene.npcs
            if not n.lived or campaign.beside.get(n.lived, {}).get(n.name, 0)]
    names = {n.name for n in here}
    return replace(
        scene, npcs=tuple(here),
        affordances=tuple(a for a in scene.affordances if not a.who or a.who in names),
        sets="\n\n".join(filter(None, [scene.sets, *(n.arrives for n in here)])))


def rest(campaign: Campaign, *, night: bool) -> None:
    """A night makes them as good as new. Five minutes is what it is for a hero."""
    from combat_engine.engine.dsl import get
    from combat_engine.engine.types import Usage

    if night:
        campaign.worn = {name: [{"ref": w["ref"]} for w in them]
                         for name, them in campaign.worn.items()}
        return
    for one in (w for them in campaign.worn.values() for w in them if "hp" in w):
        while one["hp"] < one["max"] and one["surges"] > 0:
            one["hp"] = min(one["max"], one["hp"] + max(1, one["max"] // 4))
            one["surges"] -= 1
        one["used"] = {ref: n for ref, n in one["used"].items()
                       if (row := get(ref)) is not None and row.usage is Usage.DAILY}
