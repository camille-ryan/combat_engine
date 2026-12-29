"""The ground shakes, for a while, and again later. By the page's numbers. #2075.

A danger (`danger.py`) waits for somebody to come to it. This comes to everybody,
at the start of a round: the first shaking goes on for as long as a d20 says, and
after it each round may bring one more. Whoever flies feels nothing, and whoever
is flat on the ground already is moved one square and not hurt.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from random import Random
from typing import Any

from combat_engine.engine.components import Ident, Movement, Position
from combat_engine.engine.durations import When
from combat_engine.engine.ecs import World
from combat_engine.engine.events import RoundStart
from combat_engine.engine.movement import forced
from combat_engine.engine.query import alive, combatants, is_
from combat_engine.engine.resolve import attack, deal_damage
from combat_engine.engine.rng import dice_or_flat
from combat_engine.engine.types import Condition, DamageType, Forced

from .danger import DEFENCES


@dataclass(frozen=True)
class Quake:
    """One page's earthquake."""

    #: Told each time the ground shakes.
    says: str
    attack: int
    against: str
    damage: str
    #: Squares it moves whoever it hits, some way or other.
    slides: int = 0
    #: The round it begins in.
    starts: int = 1
    #: It goes on for another round on this much or more on a d20, and once it
    #: has stopped it is back for one on this much or more on a d6. 0 is never.
    lasts: int = 0
    again: int = 0
    #: What the page pays for it, on top of the foes.
    xp: int = 0


def read(raw: Any, where: str, problems: list[str]) -> Quake | None:
    """A quake off the page, or `None` with the reason in `problems`."""
    before = len(problems)

    def bad(why: str) -> None:
        problems.append(f"{where}: quake: {why}")

    names = set(Quake.__dataclass_fields__)
    if not isinstance(raw, dict) or not {"says", "attack", "against", "damage"} <= set(raw):
        bad("is an object with 'says', 'attack', 'against' and 'damage'")
        return None
    if extra := sorted(set(raw) - names):
        bad(f"does not know {', '.join(extra)}")
        return None
    numbers = {k: v for k, v in raw.items() if k not in ("says", "against", "damage")}
    if not all(type(v) is int and v >= 0 for v in numbers.values()):
        bad("all but 'says', 'against' and 'damage' are whole numbers")
        return None
    if not str(raw["says"]).strip():
        bad("'says' is what the players are told")
    if raw["against"] not in DEFENCES:
        bad(f"against {raw['against']!r} is not one of {', '.join(DEFENCES)}")
    if not re.fullmatch(r"\d+(d\d+)?([+-]\d+)?", str(raw["damage"])):
        bad(f"damage {raw['damage']!r} is not dice or a number")
    if raw.get("starts", 1) < 1:
        bad("'starts' is a round, 1 or later")
    if raw.get("lasts", 0) > 20 or raw.get("again", 0) > 6:
        bad("'lasts' is rolled on a d20 and 'again' on a d6")
    if len(problems) > before:
        return None
    made: dict[str, Any] = {
        **raw, "says": str(raw["says"]).strip(), "damage": str(raw["damage"])}
    return Quake(**made)


def lay(world: World, quake: Quake, seed: int, tell: Callable[[int], None],
        after: Iterable[Callable[[], None]] = ()) -> None:
    """Have it shake this board. `tell` is handed the round, each time it does, and
    each of `after` is called once, when it first stops."""
    dice = Random(f"{seed}:quake")
    ground = world.spawn(Ident(ref="z:the earthquake"))
    shaking, waiting = [True], list(after)

    def round_(ev: RoundStart) -> None:
        if ev.round < quake.starts:
            return
        if not shaking[0] and (
                not quake.again or dice.randint(1, 6) < quake.again):
            return
        tell(ev.round)
        for who in combatants(world):
            _shake(world, quake, ground, who, dice)
        shaking[0] = shaking[0] and bool(quake.lasts) \
            and dice.randint(1, 20) >= quake.lasts
        while waiting and not shaking[0]:
            waiting.pop(0)()

    world.bus.on(RoundStart, round_)


def _shake(world: World, quake: Quake, ground: int, who: int, dice: Random) -> None:
    moves = world.get(who, Movement)
    if not alive(world, who) or world.get(who, Position) is None \
            or (moves is not None and moves.modes.get("fly")):
        return
    down = is_(world, who, Condition.PRONE)
    if not attack(world, ground, who, quake.attack, DEFENCES[quake.against],
                  power="the earthquake", advantage=False, ignore_cover=True, dying=True):
        return
    if not down:
        deal_damage(world, ground, who, world.rng.roll(dice_or_flat(quake.damage)).total,
                    DamageType.UNTYPED, "the earthquake", from_attack=True)
        if not alive(world, who):
            return
        world.effects.apply(who, ground, When.ENCOUNTER, label="the earthquake",
                            conditions=[Condition.PRONE], by="the earthquake")
    dx, dy = dice.choice([(x, y) for x in (-1, 0, 1) for y in (-1, 0, 1) if x or y])
    for _ in range(min(quake.slides, 1) if down else quake.slides):
        x, y = world.need(who, Position).square
        if not world.grid.inside((x + dx, y + dy)) or not forced(
                world, ground, who, Forced.SLIDE, 1, to=(x + dx, y + dy),
                power="the earthquake"):
            break
