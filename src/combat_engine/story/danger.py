"""A room that is dangerous in itself, by the page's own numbers. #2052.

A brazier that burns whoever stands in it, a pillar that stuns, a pit with no
card of its own. A printed trap with a card is `Scene.traps`; ground that is
only slow or dark is `Scene.terrain`.

**The page gives the numbers and seldom the squares**, so the squares are ours
and the notes say so. A patch keeps off anybody's own square at the start.

**It strikes a creature once a turn**, however it earned it. Older pages do not
print that limit; the later rules put it on every zone.

It is a `Zone` with `hindering` set, so a creature shoved into one gets the
printed saving throw. The striking is done here and not by the zone, which
knows only one timing and no attack roll.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from random import Random
from typing import Any

from combat_engine.engine.components import Ident, Movement, Position, Side
from combat_engine.engine.durations import When
from combat_engine.engine.ecs import World
from combat_engine.engine.events import EnterSquare, TurnEnd, TurnStart, ZoneEntered
from combat_engine.engine.grid import spread
from combat_engine.engine.movement import forced
from combat_engine.engine.query import alive, combatants, kinds_of, squares
from combat_engine.engine.resolve import attack, deal_damage
from combat_engine.engine.rng import dice_or_flat
from combat_engine.engine.types import Condition, DamageType, Defense, Forced, Team
from combat_engine.engine.zones import Harm, Zone

from .objective import POSITIONS, area

ENTER, START, END = "enter", "start", "end"
MOMENTS = (ENTER, START, END)
EVERYWHERE = "everywhere"
FOES = "foes"
#: What one can leave on a creature. Prone is `prone`, which no save ends.
LEAVES = ("blinded", "dazed", "deafened", "immobilized", "restrained",
          "slowed", "stunned", "weakened")
UNTIL = {"save": When.SAVE_ENDS, "next": When.EOTNT}
DEFENCES = {"ac": Defense.AC, "fortitude": Defense.FORT,
            "reflex": Defense.REF, "will": Defense.WILL}
KINDS = tuple(k.value for k in DamageType)


@dataclass(frozen=True)
class Danger:
    """One dangerous thing in a room."""

    #: What it is, in a word or two: "a brazier". Shown on the map.
    name: str
    #: What the players see of it before the fight.
    says: str
    #: Which of `MOMENTS` set it off.
    when: tuple[str, ...]
    #: One of `objective.POSITIONS`, or `EVERYWHERE`: with a `size`, anywhere.
    position: str = "centre"
    #: Squares on a side. 0 is all of `position`.
    size: int = 0
    count: int = 1
    #: Starting or ending a turn this near is enough: 1 is next to it. Those
    #: squares are then part of the zone, so the map shows where it hurts.
    beside: int = 0
    #: The attack bonus. `None` strikes without a roll.
    attack: int | None = None
    against: str = ""
    damage: str = ""
    type: str = ""
    #: Half the damage on a miss.
    half: bool = False
    ongoing: int = 0
    leaves: tuple[str, ...] = ()
    until: str = "save"
    prone: bool = False
    push: int = 0
    #: Each one strikes once and is done, as a covered pit is.
    once: bool = False
    #: Covered, as a pit is: not on the map and not told of until it strikes.
    hidden: bool = False
    #: Who it leaves alone: a foe's name in this scene, a printed sort of
    #: creature ("undead"), or `FOES` where the page says "a character".
    spares: tuple[str, ...] = ()


_WORDS = ("name", "says", "position", "against", "damage", "type", "until")
_FLAGS = ("half", "prone", "once", "hidden")
_COUNTS = ("size", "count", "beside", "ongoing", "push")
_LISTS = ("when", "leaves", "spares")


def read(raw: Any, where: str, problems: list[str]) -> Danger | None:
    """One danger off the page, or `None` with the reason in `problems`."""
    before = len(problems)

    def bad(why: str) -> None:
        problems.append(f"{where}: {why}")

    if not isinstance(raw, dict):
        bad("a danger is an object with a 'name', 'says' and 'when'")
        return None
    if extra := sorted(set(raw) - {*_WORDS, *_FLAGS, *_COUNTS, *_LISTS, "attack"}):
        bad(f"a danger does not know {', '.join(extra)}")
    got: dict[str, Any] = {}
    for key in _WORDS:
        if key in raw:
            got[key] = str(raw[key]).strip()
            if key not in ("name", "says"):
                got[key] = got[key].lower()
    for key in _FLAGS:
        got[key] = raw.get(key, False)
        if not isinstance(got[key], bool):
            bad(f"{key} is true or false")
    for key in _COUNTS:
        got[key] = raw.get(key, int(key == "count"))
        if not isinstance(got[key], int) or isinstance(got[key], bool) \
                or got[key] < int(key == "count"):
            bad(f"{key} is a number")
    for key in _LISTS:
        said = raw.get(key, [])
        if not isinstance(said, list) or not all(isinstance(w, str) for w in said):
            bad(f"{key} is a list of words")
            said = []
        got[key] = tuple(w.strip().lower() for w in said)
    got["attack"] = raw.get("attack")
    if got["attack"] is not None and (
            not isinstance(got["attack"], int) or isinstance(got["attack"], bool)):
        bad("attack is the printed bonus")
    if len(problems) > before:
        return None

    made = Danger(**{"name": "", "says": "", **got})
    for key in ("name", "says"):
        if not getattr(made, key):
            bad(f"a danger needs {key!r}")
    if not made.when:
        bad(f"a danger needs 'when': {', '.join(MOMENTS)}")
    for word, known, what in (
            *((w, MOMENTS, "when") for w in made.when),
            *((w, LEAVES, "leaves") for w in made.leaves),
            (made.position, (*POSITIONS, EVERYWHERE), "position"),
            (made.until, tuple(UNTIL), "until")):
        if word not in known:
            bad(f"{what} {word!r} is not one of {', '.join(known)}")
    if made.type and made.type not in KINDS:
        bad(f"type {made.type!r} is not a sort of damage")
    if (made.attack is None) != (not made.against):
        bad("'attack' and 'against' go together")
    elif made.against and made.against not in DEFENCES:
        bad(f"against {made.against!r} is not one of {', '.join(DEFENCES)}")
    if made.damage and not re.fullmatch(r"\d+(d\d+)?([+-]\d+)?", made.damage):
        bad(f"damage {made.damage!r} is not dice or a number")
    if made.half and (made.attack is None or not made.damage):
        bad("'half' needs an attack that can miss and damage to halve")
    if not (made.damage or made.ongoing or made.leaves or made.prone or made.push):
        bad("a danger that does nothing is not one")
    if made.beside and ENTER in made.when:
        bad("'beside' is about starting or ending a turn there")
    if made.beside and not made.size:
        bad("'beside' needs the 'size' of the thing")
    if made.position == EVERYWHERE and not made.size and ENTER in made.when:
        bad("one that fills the room has no way in")
    if made.count > 1 and not made.size:
        bad("a 'count' needs the 'size' of each")
    if made.once and not made.size:
        bad("one that strikes once needs a 'size'")
    if made.hidden and not (made.once and made.when == (ENTER,)):
        bad("a hidden one strikes on 'enter', and 'once': then it is seen")
    return made if len(problems) == before else None


def _spots(world: World, danger: Danger, pick: Random,
           taken: set[tuple[int, int]]) -> list[frozenset[tuple[int, int]]]:
    """The squares of each one, off everybody and off each other."""
    wide, high = world.grid.width, world.grid.height
    floor = frozenset((x, y) for x in range(wide) for y in range(high)
                      ) - world.grid.blocking
    room = floor if danger.position == EVERYWHERE else (
        area(world, danger.position) & floor)
    if not danger.size:
        return [room] if room else []
    out = []
    n = range(danger.size)
    for _ in range(danger.count):
        fits = [
            here for x, y in sorted(room)
            if (here := frozenset((x + i, y + j) for i in n for j in n)) <= room
            and not spread(here, danger.beside) & taken]
        if not fits:
            break
        chosen = pick.choice(fits)
        out.append(spread(chosen, danger.beside) & floor)
        taken |= spread(out[-1], 1)
    return out


def lay(world: World, dangers: tuple[Danger, ...], seed: int,
        named: Callable[[int], str] = lambda _eid: "") -> list[int]:
    """Put a scene's dangers on the floor. Returns each one, and may be short."""
    pick = Random(f"{seed}:dangers")
    taken = {sq for eid in combatants(world) for sq in squares(world, eid)}
    return [
        _arm(world, danger, spot, named)
        for danger in dangers for spot in _spots(world, danger, pick, taken)]


def _arm(world: World, danger: Danger, spot: frozenset[tuple[int, int]],
         named: Callable[[int], str]) -> int:
    if danger.hidden:
        zone = world.spawn(Ident(ref=f"z:{danger.name}"))
    else:
        zone = world.zones.create(0, danger.name, spot, When.ENCOUNTER)
        held = world.need(zone, Zone)
        # Set after it is made: given to `create`, the zone would burn as well.
        # "0" says it harms, for one that only dazes: the AI steers by this.
        # Not where it fills the room, or no push would ever land there.
        if danger.size or danger.position != EVERYWHERE:
            held.hindering = danger.damage or str(danger.ongoing)
            held.hindering_type = danger.type
    struck: dict[int, tuple[int, int]] = {}
    done: list[int] = []

    def spared(who: int) -> bool:
        sorts = {named(who).lower(), *kinds_of(world, who)}
        if world.need(who, Side).team is Team.ENEMY:
            sorts.add(FOES)
        return bool(sorts & set(danger.spares))

    def price(_: TurnStart | None = None) -> None:
        """Write down what it does. Each turn, for whoever joined since."""
        held = world.get(zone, Zone)
        if held is not None:
            held.harm = Harm(
                danger.when,
                frozenset(e for e in combatants(world) if spared(e)),
                danger.attack, DEFENCES.get(danger.against),
                tuple(Condition(w) for w in danger.leaves),
                UNTIL[danger.until] if danger.leaves else None, danger.ongoing)

    price()
    if danger.spares and not danger.hidden:
        world.bus.on(TurnStart, price)

    def strike(who: int) -> None:
        turn = (world.round, getattr(world.encounter, "index", 0))
        if struck.get(who) == turn or not alive(world, who):
            return
        if spared(who):
            return
        struck[who] = turn
        hit(world, danger, zone, who, spot)
        if danger.once:
            done.append(who)
            if not danger.hidden:
                world.zones.end(zone)

    def entered(ev: ZoneEntered | EnterSquare) -> None:
        if done or (ev.square not in spot if isinstance(ev, EnterSquare)
                    else ev.zone != zone):
            return
        # A flier only passing over takes nothing, as in `Zones._burns`.
        moving = world.get(ev.actor, Movement)
        if moving is None or not moving.passing:
            strike(ev.actor)

    def turned(ev: TurnStart | TurnEnd) -> None:
        if (not ev.ghost and not done
                and world.get(ev.actor, Position) is not None
                and squares(world, ev.actor) & spot):
            strike(ev.actor)

    for moment, event, answer in (
            (ENTER, EnterSquare if danger.hidden else ZoneEntered, entered),
            (START, TurnStart, turned),
            (END, TurnEnd, turned)):
        if moment in danger.when:
            world.bus.on(event, answer)
    return zone


def hit(world: World, danger: Danger, zone: int, who: int,
        spot: frozenset[tuple[int, int]]) -> None:
    """Strike one creature: the roll if there is one, then what it does."""
    dtype = DamageType(danger.type) if danger.type else DamageType.UNTYPED
    # `dying`: it has no hit points, and without this an attacker that cannot
    # act has its attack dropped with nothing said.
    lands = danger.attack is None or bool(attack(
        world, zone, who, danger.attack, DEFENCES[danger.against],
        power=danger.name, advantage=False, ignore_cover=True, dying=True))
    if danger.damage and (lands or danger.half):
        rolled = world.rng.roll(dice_or_flat(danger.damage)).total
        deal_damage(world, zone, who, rolled if lands else rolled // 2, dtype,
                    danger.name, from_attack=danger.attack is not None)
    if not lands or not alive(world, who):
        return
    if danger.push:
        near = min(spot, key=lambda sq: max(
            abs(sq[0] - x) + abs(sq[1] - y) for x, y in squares(world, who)))
        forced(world, zone, who, Forced.PUSH, danger.push, anchor=near,
               power=danger.name)
    if danger.prone:
        world.effects.apply(who, zone, When.ENCOUNTER, label=danger.name,
                            conditions=[Condition.PRONE], by=danger.name)
    if danger.leaves or danger.ongoing:
        world.effects.apply(
            who, zone, UNTIL[danger.until], label=danger.name,
            ongoing=(danger.ongoing, dtype) if danger.ongoing else None,
            conditions=[Condition(w) for w in danger.leaves], by=danger.name)


def ref_name(names: dict[str, str], world: World) -> Callable[[int], str]:
    """What the scene calls a creature, from its stat block's ref."""
    def named(eid: int) -> str:
        ident = world.get(eid, Ident)
        return names.get(ident.ref, "") if ident else ""
    return named
