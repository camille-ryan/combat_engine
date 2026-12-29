"""Bars or a gate across the room, that hold one side back until they give. #2053.

Nobody walks through while it stands. Both sides see and shoot through it, at -5, as
the rules have it for a portcullis or a grate. Where the page itself says "cover" it is
-2 (`"cover": "plain"`), and so it is over a railing. Where it stands is on the page's
map, if the scene has one. Else it is ours: the middle of the room, with wall to either
side.

It is on the side of whoever it keeps safe, so only those it holds back can
attack it. It takes no turn and does not decide who won.

Where a page prints no numbers for it, it cannot be broken, and something in the
scene has to open it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from combat_engine.engine import World
from combat_engine.engine.components import (
    Barrier,
    Condition,
    Defences,
    Defenses,
    Health,
    Ident,
    Mod,
    Mods,
    Position,
    Side,
)
from combat_engine.engine.events import Dropped, EffectApplied, ForcedMove, MoveStart, TurnStart
from combat_engine.engine.grid import distance
from combat_engine.engine.movement import FAST
from combat_engine.engine.types import DEFENCES, Cover, DamageType, Defense, Team

FOES, PARTY = HOLDS = ("foes", "party")
NUMBERS = {"ac": Defense.AC, "fortitude": Defense.FORT,
           "reflex": Defense.REF}
#: *"An object has immunity to the following"*, and to any attack against Will.
UNHARMED = (DamageType.NECROTIC, DamageType.POISON, DamageType.PSYCHIC)
NO_WILL = 99


@dataclass(frozen=True)
class Bars:
    what: str
    #: Who cannot get through: the `foes` or the `party`.
    holds: str
    #: 0 when the page prints no numbers: then nobody can attack it.
    hp: int
    ac: int
    fortitude: int
    reflex: int
    #: What the players are told of it as the fight starts, and as it breaks.
    says: str
    broken: str
    #: Whoever stands right by it shoots and reaches through with no penalty.
    clear_beside: bool = False
    #: The foes who go between the bars as if they were not there: rats.
    slips: tuple[str, ...] = ()
    #: It gives cover, not superior cover: the page says so, or it is a railing.
    plain: bool = False


@dataclass(frozen=True)
class Shelter:
    """On the thing itself: what it gives whoever is shot at across it."""

    cover: Cover


def read(raw: Any, where: str, foes: tuple[str, ...], problems: list[str]) -> Bars | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: bars is an object")
        return None
    before = len(problems)
    words = {k: str(raw.get(k, "")).strip() for k in ("what", "holds", "says", "broken")}
    for key, said in words.items():
        if not said:
            problems.append(f"{where}: bars need {key!r}")
    if words["holds"] and words["holds"] not in HOLDS:
        problems.append(f"{where}: bars hold back {' or '.join(HOLDS)}, "
                        f"not {words['holds']!r}")
    keys = ("hp", *NUMBERS)
    bare = not any(k in raw for k in keys)
    numbers = {k: 0 if bare else raw.get(k) for k in keys}
    for key, n in numbers.items() if not bare else ():
        if type(n) is not int or n < (key == "hp"):
            problems.append(f"{where}: bars: {key!r} is the page's number, got {n!r}")
    beside = raw.get("clear_beside", False)
    if not isinstance(beside, bool):
        problems.append(f"{where}: bars: 'clear_beside' is true or false")
    slips = raw.get("slips", [])
    if not isinstance(slips, list) or not {str(s).lower() for s in slips} <= {
            f.lower() for f in foes}:
        problems.append(f"{where}: bars: 'slips' is a list of this scene's foes, "
                        f"got {slips!r}")
        slips = []
    cover = raw.get("cover")
    if "cover" in raw and cover != "plain":
        problems.append(f"{where}: bars: 'cover' is \"plain\" where the page says it gives "
                        f"cover, and left out where it doesn't, got {cover!r}")
    if odd := sorted(set(raw) - {*words, *numbers, "clear_beside", "slips", "cover"}):
        problems.append(f"{where}: bars do not know {', '.join(odd)}")
    if len(problems) > before:
        return None
    got: dict[str, Any] = {**words, **numbers, "clear_beside": beside, "plain": cover == "plain",
                           "slips": tuple(str(s).lower() for s in slips)}
    return Bars(**got)


def lay(world: World, bars: Bars, gap: list[tuple[int, int]],
        gone: Callable[[], None], name: Callable[[int], str], *,
        alone: bool = False) -> int:
    """Stand it in `gap`. Returns the thing; `gone` is called once it breaks,
    and `name` is what the scene calls a creature. `alone` is with open floor round it,
    so there is a line past it and the printed rule for cover decides."""
    def thin(eid: int) -> bool:
        return bool(bars.slips) and name(eid).lower() in bars.slips

    safe = Team.PC if bars.holds == FOES else Team.ENEMY
    target = (
        Side(team=safe), Health(hp=bars.hp, max_hp=bars.hp),
        Defenses(values=dict.fromkeys(DEFENCES, NO_WILL) | {
            d: getattr(bars, k) for k, d in NUMBERS.items()}, scale="none"),
    ) if bars.hp else ()
    thing = world.spawn(
        Position(square=min(gap), spans=frozenset(gap)), *target,
        Barrier(squares=frozenset(gap)), Ident(ref="bars:"),
        Defences(immune=set(UNHARMED), immune_conditions=frozenset(Condition)),
        # Some cards let a creature through whoever is in the way, friend or foe.
        Mods(items=[Mod("blocks_entry", FAST, label="bars",
                        when=lambda ctx: not thin(ctx["mover"]))]))
    world.grid.place(thing, frozenset(gap))
    bar, label = frozenset(gap), f"bars:{thing}"
    gives = Cover.PARTIAL if bars.plain else Cover.SUPERIOR
    world.add(thing, Shelter(gives))

    def across(ctx: dict[str, Any]) -> bool:
        a, b = (world.get(ctx.get(k, 0), Position) for k in ("attacker", "target"))
        if world.get(thing, Barrier) is None or a is None or b is None:
            return False
        if bars.clear_beside and any(
                distance(sq, at) <= 1 for sq in gap for at in a.squares):
            return False
        if alone:
            return all(world.grid.cover(x, y, blockers=set(bar)) is not Cover.NONE
                       for x in a.squares for y in b.squares)
        # With the walls, or a line would slip between them and the bars.
        return not any(world.grid.unobstructed(x, y, bar | world.grid.blocking,
                                               world.grid.opaque)
                       for x in a.squares for y in b.squares)

    def cover(_ev: TurnStart | None = None) -> None:
        """Whoever has come since has it as well."""
        for eid, _ in list(world.each(Side)):
            mods = world.get(eid, Mods)
            if eid != thing and mods is not None and not any(
                    m.label == label for m in mods.items):
                mods.items.append(Mod("cover", int(gives), label=label, when=across))
                if thin(eid):
                    mods.items.append(Mod(
                        "may_enter", 1, label=label,
                        when=lambda ctx: ctx["occupant"] == thing))

    def fell(ev: Dropped) -> None:
        if ev.actor == thing:
            away(world, thing)
            gone()

    def stays(ev: ForcedMove | MoveStart) -> None:
        """A blow that pushes whoever it hits slid a gate along the wall."""
        if thing == (ev.target if isinstance(ev, ForcedMove) else ev.actor):
            ev.cancel("bars")

    def sheds(ev: EffectApplied) -> None:
        """It has no turn to burn on or to save at the end of."""
        if ev.target == thing and ev.save_ends:
            for effect in list(world.effects.of(thing)):
                world.effects.end(effect, "a thing")

    cover()
    world.bus.on(EffectApplied, sheds, owner=thing)
    world.bus.on(ForcedMove, stays, owner=thing)
    world.bus.on(MoveStart, stays, owner=thing)
    world.bus.on(TurnStart, cover)
    world.bus.on(Dropped, fell, owner=thing)
    return thing


def away(world: World, thing: int) -> bool:
    """Take it out of the way. Was it still there?"""
    if world.get(thing, Barrier) is None:
        return False
    world.despawn(thing)
    return True
