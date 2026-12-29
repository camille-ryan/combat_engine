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
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from random import Random
from typing import Any

from combat_engine.engine.actions import Action, perform
from combat_engine.engine.cast import Cast
from combat_engine.engine.components import Ident, Movement, Position, Side
from combat_engine.engine.dsl import get, keywords_of
from combat_engine.engine.durations import When
from combat_engine.engine.ecs import World
from combat_engine.engine.events import (
    EnterSquare,
    PowerUsed,
    RoundStart,
    TurnEnd,
    TurnStart,
    ZoneEntered,
)
from combat_engine.engine.grid import Square, distance, neighbours, spread
from combat_engine.engine.movement import forced, place
from combat_engine.engine.query import alive, combatants, kinds_of, squares
from combat_engine.engine.resolve import attack, deal_damage
from combat_engine.engine.rng import dice_or_flat
from combat_engine.engine.skills import SKILLS, check
from combat_engine.engine.types import (
    ActionType,
    Condition,
    DamageType,
    Defense,
    Forced,
    Keyword,
    Light,
    Team,
)
from combat_engine.engine.zones import Harm, Zone

from .objective import BAND, POSITIONS, area

ENTER, START, END = "enter", "start", "end"
MOMENTS = (ENTER, START, END)
EVERYWHERE = "everywhere"
FOES = "foes"
#: Whoever has a swim speed, for `spares`.
SWIMMERS = "swimmers"
#: A strip from the party's side of the floor to the foes', for `position`.
MIDDLE = "middle"
#: What one can leave on a creature. Prone is `prone`, which no save ends.
LEAVES = ("blinded", "dazed", "deafened", "immobilized", "restrained",
          "slowed", "stunned", "weakened")
UNTIL = {"save": When.SAVE_ENDS, "next": When.EOTNT, "start": When.SOTNT}
#: Which way water runs, by the side of the map it makes for.
WAYS = {"west": (-1, 0), "east": (1, 0), "north": (0, -1), "south": (0, 1)}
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
    #: From that side on to the middle of the floor, in one piece. #2273.
    inward: bool = False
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
    #: A foe in this scene that carries it, as a fire does. It starts where
    #: each of them stands, and one more square goes up as each ends a turn.
    follows: str = ""
    #: Damage for each such square next to a creature that ends its turn.
    near: int = 0
    #: Winning the challenge that runs in this fight puts it out.
    quenched: bool = False
    #: Making this check, and it does nothing: a swimmer against a river. #2178.
    skill: str = ""
    dc: int = 0
    #: Water that carries whoever it strikes this many squares, and which way.
    drift: int = 0
    toward: str = ""
    #: The damage of being carried over its last square: a waterfall. Whoever
    #: goes over comes to rest beside the water, for the map has no floor below.
    falls: str = ""
    #: A sort of damage: harmless until the area of such an attack touches the
    #: thing itself, and then it hurts wherever it reaches. #2178.
    lit: str = ""
    #: Fog or smoke: its squares are lightly obscured.
    smokes: bool = False
    #: What the going is there: "water", "mud", "furs". Each square costs one
    #: more to enter. Swimmers wade through water and fliers over anything for
    #: nothing, and so does whoever is in `spares`. #2228.
    slow: str = ""
    #: Harmless until then: "quake", as the scene's earthquake first stops, or "round 3".
    #: Whoever stands on it as it opens is in it. `told` is what the players read. #2434.
    opens: str = ""
    told: str = ""
    #: Whoever is this near one who sets it off is struck as well: a scream. #2473.
    reach: int = 0
    #: Each patch of it strikes a creature once in the fight, and never again.
    once_each: bool = False
    #: A letter on the page's map. Whoever it hits runs for it at once, as far as a run goes.
    runs: str = ""


#: What such a one is called while it is shut, so that its card tells nothing.
SHUT = ", covered"
_WORDS = ("name", "says", "position", "against", "damage", "type", "until", "follows",
          "skill", "toward", "falls", "lit", "slow", "opens", "told", "runs")
_FLAGS = ("half", "prone", "once", "hidden", "quenched", "smokes", "inward",
          "once_each")
_COUNTS = ("size", "count", "beside", "ongoing", "push", "near",
           "dc", "drift", "reach")
_LISTS = ("when", "leaves", "spares")


def read(raw: Any, where: str, problems: list[str],
         letters: Collection[str] = ()) -> Danger | None:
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
            if key not in ("name", "says", "told", "runs"):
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
    if raw.get("position") in letters:      # a letter on the page's map, as it is
        got["position"] = raw["position"]

    said_: dict[str, Any] = {"name": "", "says": "", **got}
    made = Danger(**said_)
    for key in ("name", "says"):
        if not getattr(made, key):
            bad(f"a danger needs {key!r}")
    strikes = bool(made.damage or made.ongoing or made.leaves or made.prone
                   or made.push or made.drift or made.runs)
    if made.when and made.slow and not strikes:
        bad("ground that is only slow has no 'when'")
    if not made.when and (strikes or not made.slow):
        bad(f"a danger needs 'when': {', '.join(MOMENTS)}")
    for word, known, what in (
            *((w, MOMENTS, "when") for w in made.when),
            *((w, LEAVES, "leaves") for w in made.leaves),
            (made.position, (*POSITIONS, MIDDLE, EVERYWHERE, *letters), "position"),
            (made.until, tuple(UNTIL), "until")):
        if word not in known:
            bad(f"{what} {word!r} is not one of {', '.join(known)}")
    if made.type and made.type not in KINDS:
        bad(f"type {made.type!r} is not a sort of damage")
    if (made.attack is None) != (not made.against):
        bad("'attack' and 'against' go together")
    elif made.against and made.against not in DEFENCES:
        bad(f"against {made.against!r} is not one of {', '.join(DEFENCES)}")
    for key in ("damage", "falls"):
        if (said := getattr(made, key)) and not re.fullmatch(
                r"\d+(d\d+)?([+-]\d+)?", said):
            bad(f"{key} {said!r} is not dice or a number")
    if made.half and (made.attack is None or not made.damage):
        bad("'half' needs an attack that can miss and damage to halve")
    if not strikes and not made.slow:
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
    if made.follows and any(k in raw for k in (
            "size", "count", "position", "beside", "once", "hidden")):
        bad("one that 'follows' a foe is where that foe has been, so it has no "
            "place, size or count of its own")
    if made.near and not made.follows:
        bad("'near' counts the squares of one that spreads: it needs 'follows'")
    if made.skill and made.skill not in SKILLS:
        bad(f"skill {made.skill!r} is not one")
    if bool(made.skill) != bool(made.dc):
        bad("'skill' and 'dc' go together")
    if made.toward and made.toward not in WAYS:
        bad(f"toward {made.toward!r} is not one of {', '.join(WAYS)}")
    if bool(made.drift) != bool(made.toward):
        bad("'drift' and 'toward' go together")
    if made.falls and not made.drift:
        bad("'falls' is for water that carries: it needs 'drift'")
    if (made.lit and made.lit not in KINDS) or made.lit == "untyped":
        bad(f"lit {made.lit!r} is not a sort of damage")
    if made.lit and (not made.size or made.once or made.hidden or made.quenched):
        bad("one that has to be 'lit' is a thing with a 'size', seen from the "
            "start, and nothing here puts it out")
    if made.slow and (made.hidden or made.lit or made.follows):
        bad("slow ground is seen from the start and stays where it is")
    if bool(made.opens) != bool(made.told):
        bad("'opens' and 'told', what is read as it does, go together")
    if made.opens and not re.fullmatch(r"quake|round ([2-9]|[1-9]\d+)", made.opens):
        bad(f"opens {made.opens!r} is not 'quake' or a later round, as in 'round 3'")
    if made.opens and (made.hidden or made.lit or made.follows or made.quenched
                       or ENTER not in made.when):
        bad("one that 'opens' stays where it is, takes whoever enters it, and nothing "
            "else hides it, lights it or puts it out")
    if made.inward and made.position not in WAYS:
        bad(f"'inward' goes from a side of the floor: {', '.join(WAYS)}")
    if (made.reach or made.once_each) and (made.when != (ENTER,) or made.once or made.follows):
        bad("'reach' and 'once_each' are for one that stays where it is and strikes whoever "
            "enters it, and more than once")
    if made.once_each and made.size:
        bad("'once_each' is by the patch, so it has no 'size'")
    if made.runs and made.drift:
        bad("nobody runs from water that carries them")
    if made.hidden and made.smokes:
        bad("a hidden one cannot smoke")
    return made if len(problems) == before else None


def _inward(world: World, side: str) -> frozenset[tuple[int, int]]:
    """From that side of the floor to the far edge of its middle, as wide as that."""
    middle, dx, dy = area(world, "centre"), *WAYS[side]
    wide, high = world.grid.width, world.grid.height
    return frozenset((x + dx * n, y + dy * n) for x, y in middle
                     for n in range(max(wide, high))
                     if 0 <= x + dx * n < wide and 0 <= y + dy * n < high)


def _patches(room: frozenset[Square]) -> list[frozenset[Square]]:
    """The pieces of it that don't touch."""
    out, left = [], set(room)
    while left:
        patch, edge = set(), {min(left)}
        while edge:
            patch |= edge
            edge = (spread(edge, 1) & left) - patch
        left -= patch
        out.append(frozenset(patch))
    return out


def _spots(world: World, danger: Danger, pick: Random,
           taken: set[tuple[int, int]],
           at: Callable[[str], Iterable[tuple[int, int]]] | None = None,
           ) -> list[tuple[frozenset[tuple[int, int]], frozenset[tuple[int, int]]]]:
    """Each one: its own squares, and those it reaches. Off everybody and each other."""
    wide, high = world.grid.width, world.grid.height
    floor = frozenset((x, y) for x in range(wide) for y in range(high)
                      ) - world.grid.blocking
    hard = frozenset(at(danger.position)) & world.grid.blocking if at else frozenset()
    if hard:
        # A pillar nobody walks through, that hurts whoever is beside it. #2477.
        return [(hard, spread(hard, danger.beside) & floor)]
    strip = high // 2 - BAND // 2
    room = floor if danger.position == EVERYWHERE else floor & frozenset(
        at(danger.position)) if at else frozenset(
        sq for sq in floor if strip <= sq[1] < strip + BAND
    ) if danger.position == MIDDLE else area(world, danger.position) & floor
    if danger.inward:
        room |= _inward(world, danger.position) & floor
    if at is None and (danger.drift or (danger.slow and danger.position != EVERYWHERE)):
        # A party comes to a river on its bank or its bridge. #2227.
        room -= spread({sq for eid in combatants(world)
                        if world.need(eid, Side).team is Team.PC
                        for sq in squares(world, eid)}, 1)
    if danger.once_each:
        return [(patch, patch) for patch in _patches(room)]
    if not danger.size:
        return [(room, room)] if room else []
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
        out.append((chosen, spread(chosen, danger.beside) & floor))
        taken |= spread(out[-1][1], 1)
    return out


def lay(world: World, dangers: tuple[Danger, ...], seed: int,
        named: Callable[[int], str] = lambda _eid: "",
        at: Callable[[str], Iterable[tuple[int, int]]] | None = None,
        tell: Callable[[Danger], None] = lambda _danger: None,
        after_quake: list[Callable[[], None]] | None = None) -> list[int]:
    """Put a scene's dangers on the floor. Returns each one, and may be short.

    `at` is where a letter is, on the page's map. `after_quake` is given what is to
    happen when the earthquake stops, and `tell` is called with each that opens.
    """
    pick = Random(f"{seed}:dangers")
    # On the page's map it lies where the letter is, whoever stands in it. #2471.
    taken = set() if at else {sq for eid in combatants(world) for sq in squares(world, eid)}
    out = []
    for danger in dangers:
        if danger.follows:
            carry = [e for e in combatants(world) if named(e).lower() == danger.follows]
            under = frozenset(sq for e in carry for sq in squares(world, e))
            spots = [(under, under)]
        else:
            carry, spots = [], _spots(world, danger, pick, taken, at)
        for thing, spot in spots:
            if not spot:
                continue
            if danger.opens:
                out.append(_shut(world, danger, spot, named, tell, after_quake))
                continue
            out.append(_wait(world, danger, thing, spot, named) if danger.lit
                       else _arm(world, danger, spot, named,
                                 frozenset(at(danger.runs)) if at and danger.runs else frozenset()))
            if carry:
                _spreads(world, danger, out[-1], named, pick)
    return out


def _shut(world: World, danger: Danger, spot: frozenset[tuple[int, int]],
          named: Callable[[int], str], tell: Callable[[Danger], None],
          after_quake: list[Callable[[], None]] | None) -> int:
    """Floor that holds, until it opens under whoever is on it. #2434."""
    zone = world.zones.create(0, danger.name + SHUT, spot, When.ENCOUNTER)

    def open_() -> None:
        if world.get(zone, Zone) is None:
            return
        world.zones.end(zone)
        tell(danger)
        now = _arm(world, danger, spot, named)
        # They were there before it was, so nobody has come into it yet.
        world.zones.inside.pop(now, None)
        world.zones.refresh()

    if danger.opens == "quake":
        if after_quake is not None:
            after_quake.append(open_)
    else:
        world.bus.on(RoundStart, lambda ev: open_() if ev.round >= int(
            danger.opens.split()[1]) else None)
    return zone


def _wait(world: World, danger: Danger, thing: frozenset[tuple[int, int]],
          spot: frozenset[tuple[int, int]], named: Callable[[int], str]) -> int:
    """A thing that does nothing until it is set off. It is on the map as it is."""
    zone = world.zones.create(0, danger.name, thing, When.ENCOUNTER)

    def touched(ev: PowerUsed) -> None:
        power = get(ev.power)
        if (power is None or not ev.area & thing or world.get(zone, Zone) is None
                or Keyword(danger.lit) not in keywords_of(world, ev.actor, power)):
            return
        world.zones.end(zone)
        _arm(world, danger, spot, named)

    world.bus.on(PowerUsed, touched)
    return zone


def _spreads(world: World, danger: Danger, zone: int,
             named: Callable[[int], str], pick: Random) -> None:
    """One more square as each that carries it ends a turn, toward the party."""
    def grow(ev: TurnEnd) -> None:
        held = world.get(zone, Zone)
        if (held is None or ev.ghost or not alive(world, ev.actor)
                or world.get(ev.actor, Position) is None
                or named(ev.actor).lower() != danger.follows):
            return
        free = [sq for sq in sorted(spread(frozenset(squares(world, ev.actor)), 1))
                if world.grid.inside(sq) and sq not in world.grid.blocking
                and world.grid.occupant(sq) is None and sq not in held.squares]
        party = frozenset(
            sq for e in combatants(world) if alive(world, e)
            and world.need(e, Side).team is Team.PC for sq in squares(world, e))
        if at := [sq for sq in free if sq in spread(party, 1)] or free:
            # Nobody stands on it, so nobody has just come into it.
            held.squares = held.squares | {pick.choice(at)}

    world.bus.on(TurnEnd, grow)


def _arm(world: World, danger: Danger, spot: frozenset[tuple[int, int]],
         named: Callable[[int], str], away: frozenset[Square] = frozenset()) -> int:
    if danger.hidden:
        zone = world.spawn(Ident(ref=f"z:{danger.name}"))
    else:
        zone = world.zones.create(0, danger.name, spot, When.ENCOUNTER,
                                  obscured=Light.DIM if danger.smokes else "",
                                  difficult=danger.slow or False)
        held = world.need(zone, Zone)
        # Set after it is made: given to `create`, the zone would burn as well.
        # "0" says it harms, for one that only dazes: the AI steers by this.
        # Not where it fills the room, or no push would ever land there.
        if danger.when and (danger.size or danger.position != EVERYWHERE):
            held.hindering = danger.damage or str(danger.ongoing)
            held.hindering_type = danger.type
    def ground() -> frozenset[tuple[int, int]]:
        """Its squares now: one may have spread, or been put out."""
        held = world.get(zone, Zone)
        return spot if danger.hidden else held.squares if held else frozenset()

    struck: dict[int, tuple[int, int]] = {}
    done: list[int] = []

    def spared(who: int) -> bool:
        side = world.get(who, Side)
        if side is None:
            return True     # a trap on its turn: it has hit points and is nobody. #2076
        sorts = {named(who).lower(), *kinds_of(world, who)}
        if side.team is Team.ENEMY:
            sorts.add(FOES)
        if modes(who).get("swim"):
            sorts.add(SWIMMERS)
        return bool(sorts & set(danger.spares))

    def modes(who: int) -> dict[str, int]:
        moves = world.get(who, Movement)
        return moves.modes if moves is not None else {}

    def wade(_: TurnStart | None = None) -> None:
        """Whom it does not slow. Each turn, for whoever joined since."""
        for who in combatants(world):
            moves = world.get(who, Movement)
            if moves is not None and (spared(who) or modes(who).get("fly") or (
                    danger.slow == "water" and modes(who).get("swim"))):
                moves.ignores.add(danger.slow)

    if danger.slow:
        wade()
        world.bus.on(TurnStart, wade)
    if not danger.when:
        return zone

    def price(_: TurnStart | None = None) -> None:
        """Write down what it does. Each turn, for whoever joined since."""
        held = world.get(zone, Zone)
        if held is not None:
            held.harm = Harm(
                danger.when,
                frozenset(e for e in combatants(world) if spared(e)
                          or (danger.once_each and e in struck)),
                danger.attack, DEFENCES.get(danger.against),
                tuple(Condition(w) for w in danger.leaves),
                UNTIL[danger.until] if danger.leaves else None, danger.ongoing, danger.near)

    price()
    if (danger.spares or danger.once_each) and not danger.hidden:
        world.bus.on(TurnStart, price)

    def strike(who: int) -> None:
        turn = (world.round, getattr(world.encounter, "index", 0))
        if (struck.get(who) == turn or not alive(world, who)
                or (danger.once_each and who in struck)):
            return
        if spared(who):
            return
        struck[who] = turn
        if danger.skill and check(world, who, danger.skill, danger.dc,
                                  purpose=danger.name).success:
            return
        hit(world, danger, zone, who, ground(), away)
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
        if moving is not None and moving.passing:
            return
        near = [] if not danger.reach or spared(ev.actor) else [
            e for e in combatants(world) if e != ev.actor and any(
                distance(a, b) <= danger.reach
                for a in squares(world, e) for b in squares(world, ev.actor))]
        for who in (ev.actor, *near):
            strike(who)

    def turned(ev: TurnStart | TurnEnd) -> None:
        if (not ev.ghost and not done
                and world.get(ev.actor, Position) is not None
                and squares(world, ev.actor) & ground()):
            strike(ev.actor)

    def close(ev: TurnEnd) -> None:
        if (ev.ghost or not alive(world, ev.actor) or spared(ev.actor)
                or world.get(ev.actor, Position) is None):
            return
        body = frozenset(squares(world, ev.actor))
        if n := len((spread(body, 1) - body) & ground()):
            deal_damage(world, zone, ev.actor, n * danger.near,
                        DamageType(danger.type or "untyped"), danger.name)

    for moment, event, answer in (
            (ENTER, EnterSquare if danger.hidden else ZoneEntered, entered),
            (START, TurnStart, turned),
            (END, TurnEnd, turned)):
        if moment in danger.when:
            world.bus.on(event, answer)
    if danger.near:
        world.bus.on(TurnEnd, close)
    return zone


def _carry(world: World, danger: Danger, zone: int, who: int,
           spot: frozenset[tuple[int, int]]) -> bool:
    """Move them along with the water, a square at a time. Did they go over?"""
    dx, dy = WAYS[danger.toward]
    # The throw to stop short is for being shoved *into* it. They are in it,
    # and swimming was their chance.
    held = world.need(zone, Zone)
    harms, held.hindering = held.hindering, ""
    try:
        for _ in range(danger.drift):
            x, y = world.need(who, Position).square
            ahead = (x + dx, y + dy)
            if ahead not in spot:
                # Its lower end is the falls. A bank or a bridge on the way is neither.
                return bool(danger.falls) and dx * x + dy * y == max(
                    dx * a + dy * b for a, b in spot)
            if not forced(world, zone, who, Forced.SLIDE, 1, to=ahead,
                          power=danger.name):
                break
        return False
    finally:
        held.hindering = harms


def _over(world: World, danger: Danger, zone: int, who: int,
          spot: frozenset[tuple[int, int]]) -> None:
    """Over the falls: the damage of the drop, flat on their back, and out of it."""
    here = world.need(who, Position).square
    dry = [sq for x in range(world.grid.width) for y in range(world.grid.height)
           if (sq := (x, y)) not in spot and sq not in world.grid.blocking
           and world.grid.occupant(sq) is None]
    if dry:
        place(world, who, min(dry, key=lambda sq: (distance(sq, here), sq)))
        world.zones.refresh()
    deal_damage(world, zone, who, world.rng.roll(dice_or_flat(danger.falls)).total,
                DamageType.UNTYPED, danger.name)
    if alive(world, who):
        world.effects.apply(who, zone, When.ENCOUNTER, label=danger.name,
                            conditions=[Condition.PRONE], by=danger.name)


def hit(world: World, danger: Danger, zone: int, who: int,
        spot: frozenset[tuple[int, int]], away: frozenset[Square] = frozenset()) -> None:
    """Strike one creature: the roll if there is one, then what it does."""
    over = bool(danger.drift) and _carry(world, danger, zone, who, spot)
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
    if over and alive(world, who):
        _over(world, danger, zone, who, spot)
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
    if away:
        _bolt(world, who, away)


def _bolt(world: World, who: int, there: frozenset[Square]) -> None:
    """Off they run, by the shortest way there and as far as a run goes. Their own legs, so
    it provokes, and it costs them what a run costs. #2473."""
    if world.encounter is None:
        return
    far, edge, n = dict.fromkeys(there, 0), set(there), 0
    while edge:
        n += 1
        edge = {sq for at in edge for sq in neighbours(at)
                if sq not in far and world.grid.passable(sq)}
        far |= dict.fromkeys(edge, n)
    speed = Cast(world, who, "").speed_of(who) + 2
    paths = world.reachable_paths(who, speed, kind="run")
    here = world.need(who, Position).square
    if not (nearer := [sq for sq in sorted(paths) if far.get(sq, n) < far.get(here, n)]):
        return
    dest = min(nearer, key=lambda sq: (far[sq], len(paths[sq])))
    perform(world, world.encounter, who, Action(
        kind="run", cost=ActionType.FREE, dest=dest, path=tuple(paths[dest])))


def ref_name(names: dict[str, str], world: World) -> Callable[[int], str]:
    """What the scene calls a creature, from its stat block's ref."""
    def named(eid: int) -> str:
        ident = world.get(eid, Ident)
        return names.get(ident.ref, "") if ident else ""
    return named
