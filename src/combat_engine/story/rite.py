"""A foe who works at something of their own while the others fight. #2177.

One page: each round, as a minor action, the leader makes a check. A captive is
used up at the second success and another at the third. Taking the captives out
of the circle puts an end to it.

**It costs the foe the action**, so there is that much less they can do to the
party. What comes of it is told as it happens, and what was left once the fight
is won.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from combat_engine.engine.ecs import World
from combat_engine.engine.query import can_act
from combat_engine.engine.rng import dice_or_flat
from combat_engine.engine.turns import Encounter
from combat_engine.engine.types import ActionType

ACTIONS = ("standard", "move", "minor")


@dataclass(frozen=True)
class Rite:
    """The page's own numbers for it."""

    #: Which foe, by the scene's name for them.
    by: str
    #: What is seen of it before the fight.
    says: str
    #: The bonus the page prints for that foe, and the DC.
    bonus: int
    dc: int
    #: What each success brings, in order. The last one completes it.
    steps: tuple[str, ...]
    #: What the party finds once they have won, by how many successes there
    #: were: none first, so one longer than `steps`.
    after: tuple[str, ...]
    #: What it is, by the word a player would ask with. The record is read by it.
    about: str
    action: str = "minor"


@dataclass
class Working:
    """One fight's. `tell` is handed the record's line and the players'."""

    rite: Rite
    tell: Callable[[str, str], None]
    done: int = 0
    broken: bool = False

    @property
    def over(self) -> bool:
        return self.broken or self.done >= len(self.rite.steps)

    def go(self, world: World, encounter: Encounter, actor: int, name: str) -> None:
        """As the turn of `actor`, called `name`, starts: whoever's work it is goes on."""
        if self.over or name.lower() != self.rite.by.lower() or not can_act(world, actor):
            return
        cost = ActionType(self.rite.action)
        if not encounter.can_spend(actor, cost) \
                or not encounter.spend(actor, cost, purpose="rite"):
            return
        got = world.rng.roll(dice_or_flat("1d20")).total + self.rite.bonus
        if got < self.rite.dc:
            self.tell(f"{self.rite.by}, {self.rite.about}: {got} against "
                      f"{self.rite.dc}, not yet", "")
            return
        self.done += 1
        self.tell(f"{self.rite.by}, {self.rite.about}: {got} against "
                  f"{self.rite.dc}, {self.done} of {len(self.rite.steps)}",
                  self.rite.steps[self.done - 1])


def read(raw: Any, where: str, foes: tuple[str, ...],
         problems: list[str]) -> Rite | None:
    before = len(problems)

    def bad(why: str) -> None:
        problems.append(f"{where}: rite: {why}")

    if not isinstance(raw, dict):
        bad("is an object")
        return None
    words = {k: str(raw.get(k, "")).strip() for k in ("by", "says", "about")}
    for key, said in words.items():
        if not said:
            bad(f"needs {key!r}")
    if words["by"] and words["by"].lower() not in {f.lower() for f in foes}:
        bad(f"{words['by']!r} is not the name of a foe here")
    numbers = {k: raw.get(k) for k in ("bonus", "dc")}
    if any(type(n) is not int for n in numbers.values()):
        bad("'bonus' and 'dc' are the page's numbers")
    lists = {}
    for key in ("steps", "after"):
        said = raw.get(key)
        if not isinstance(said, list) or not said \
                or not all(isinstance(t, str) and t.strip() for t in said):
            bad(f"{key!r} is a list of what is told")
            said = []
        lists[key] = tuple(t.strip() for t in said)
    if len(problems) == before and len(lists["after"]) != len(lists["steps"]) + 1:
        bad("'after' has one line for each number of successes, none first")
    action = str(raw.get("action", "minor")).strip().lower()
    if action not in ACTIONS:
        bad(f"action {action!r} is not one of {', '.join(ACTIONS)}")
    if odd := sorted(set(raw) - {*words, *numbers, *lists, "action"}):
        bad(f"does not know {', '.join(odd)}")
    if len(problems) > before:
        return None
    got: dict[str, Any] = {**words, **numbers, **lists, "action": action}
    return Rite(**got)
