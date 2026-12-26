"""Somebody who does not fight, and helps a hero catch their breath. #2017.

One page: a friar cowers. When the fight goes badly he uses his turns to get
next to a hero, who may then take a second wind if there was none so far.

**He has no place on the board**: the page prints no numbers for him, and a foe
who killed him would take the story's villain with him. So he always gets there.
One hero a round, as their turn starts, and only one who is bloodied.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from combat_engine.engine.cast import Cast
from combat_engine.engine.components import Health, Powers
from combat_engine.engine.ecs import World
from combat_engine.engine.query import bloodied, can_act
from combat_engine.engine.types import ActionType

if TYPE_CHECKING:
    from .seat import Seat


@dataclass(frozen=True)
class Aid:
    """The page's own words for it."""

    who: str
    #: What the players are told each time.
    says: str


@dataclass
class Aiding:
    """One fight's. `tell` is handed the record's line and the players'."""

    aid: Aid
    heroes: list[int]
    tell: Callable[[str, str], None]
    #: What the players call a hero.
    name: Callable[[int], str]
    seat: Seat | None = None
    #: The last round he helped in.
    helped: int = 0

    def go(self, world: World, actor: int) -> None:
        """As the turn of `actor` starts."""
        if actor not in self.heroes or self.helped == world.round \
                or not can_act(world, actor) or not bloodied(world, actor):
            return
        known, health = world.get(actor, Powers), world.need(actor, Health)
        if health.surges <= 0 or (known is not None and known.times("second-wind")):
            return
        if self.seat is not None and self.seat.holds(actor):
            from .seat import Way

            if self.seat.offer(actor, [Way(
                    f"take your second wind now, with {self.aid.who}'s help",
                    "free")]) is None:
                return
        if Cast(world=world, me=actor, ref="story:aid").second_wind(cost=ActionType.FREE):
            self.helped = world.round
            self.tell(f"{self.aid.who} helps {self.name(actor)}: second wind",
                      f"{self.aid.says} {self.name(actor)} catches a second wind.")


def read(raw: Any, where: str, problems: list[str]) -> Aid | None:
    if not isinstance(raw, dict) or set(raw) != {"who", "says"} \
            or not all(isinstance(t, str) and t.strip() for t in raw.values()):
        problems.append(f"{where}: aid: is 'who' helps, and what he 'says' or does")
        return None
    return Aid(raw["who"].strip(), raw["says"].strip())
