"""A person at the table for a fight a story runs. #2161.

`run.step(seat=)` hands the fight to one of these. Without one the computer
plays everybody, which is every check and `play.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple, Protocol

from combat_engine.engine.ecs import World
from combat_engine.engine.turns import Encounter
from combat_engine.policy import Policy


@dataclass(frozen=True)
class Way:
    """Something besides fighting that a hero may spend an action on now."""

    #: The page's words for it, or the skill's name where the page has none.
    what: str
    #: What it costs, paid if they say yes: `standard`, `move`, `minor`, or
    #: `free` for nothing.
    action: str
    #: What is rolled. Empty where the page asks for the action and no roll.
    skill: str = ""
    bonus: int = 0
    dc: int = 0
    #: Whom it would strike, foes and friends, where it is turned on somebody.
    #: The spot is picked already: say yes or no. #2165.
    hits: tuple[int, ...] = ()

    @property
    def odds(self) -> float:
        """How likely it comes off, from 0 to 1."""
        return max(0, min(20, 21 - self.dc + self.bonus)) / 20 if self.skill else 1.0


class Tally(NamedTuple):
    """How far along a challenge is."""

    done: int
    needs: int
    failed: int
    #: This many failures lose it.
    limit: int


class Seat(Protocol):
    """Whoever plays some of the heroes in this fight."""

    def sit(self, world: World, encounter: Encounter, policy: Policy) -> Policy:
        """Before the first turn. What comes back answers for everybody: ask
        the person for the heroes they hold, and `policy` for the rest."""
        ...

    def called(self, eid: int, name: str) -> None:
        """What this adventure calls a foe or a helper, where it says. Right
        after `sit`, and as each arrival is set down, before it joins the order."""
        ...

    def holds(self, actor: int) -> bool:
        """Is a person playing this one now?"""
        ...

    def offer(self, actor: int, ways: list[Way], tally: Tally | None = None) -> int | None:
        """As their turn starts: which of these, by index, or none of them.
        Asked only of a hero this holds, and only what they can pay for.
        `tally` where they add up to something. #2277."""
        ...

    def far(self, actor: int, way: Way, squares: frozenset[tuple[int, int]]) -> None:
        """As their turn starts: this could be offered from one of these squares, and
        they are on none of them. Asked only of a hero this holds. #2241."""
        ...

    def rise(self) -> None:
        """The fight is over, and its wounds are on the sheets."""
        ...
