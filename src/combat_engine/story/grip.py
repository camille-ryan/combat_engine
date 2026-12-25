"""A spirit that got into a hero while they slept. #2029.

One page: it goes for the lowest Will. The next time that hero is bloodied, they
make a basic attack against a friend on their next turn, and it is gone. **The
player is not told beforehand**, and a step's notes go to the page, so nothing says
it is there but the save.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from random import Random
from typing import TYPE_CHECKING

from combat_engine.engine.cast import Cast
from combat_engine.engine.ecs import World
from combat_engine.engine.events import Bloodied
from combat_engine.engine.query import alive, can_act, defence
from combat_engine.engine.types import Defense

if TYPE_CHECKING:
    from . import Party
    from .save import Campaign
    from .unquiet import Grips


def take_hold(campaign: Campaign, grips: Grips, seed: int) -> None:
    """It tries the hero with the lowest Will."""
    from . import fielded

    dice, sheets = Random(seed), campaign.party.sheets
    wills = [defence(*fielded(s.character), Defense.WILL) for s in sheets]
    at = dice.choice([i for i, will in enumerate(wills) if will == min(wills)])
    rolled = dice.randint(1, 20)
    if rolled == 20 or (rolled > 1 and rolled + grips.attack >= wills[at]):
        sheets[at].gripped = grips.says


@dataclass
class Gripping:
    """One fight's. `tell` is handed the record's line and the players'."""

    party: Party
    heroes: list[int]
    tell: Callable[[str, str], None]
    #: What the players call a hero.
    name: Callable[[int], str]
    #: Those bloodied since, whose next turn it is.
    ready: set[int] = field(default_factory=set)

    def bloodied(self, ev: Bloodied) -> None:
        if ev.actor in self.heroes \
                and self.party.sheets[self.heroes.index(ev.actor)].gripped:
            self.ready.add(ev.actor)

    def go(self, world: World, actor: int) -> None:
        """As the turn of `actor` starts. With no friend in reach, it waits."""
        if actor not in self.ready or not can_act(world, actor):
            return
        friends = [e for e in self.heroes if e != actor and alive(world, e)]
        cast = Cast(world=world, me=actor, ref="story:grip")
        while friends:
            friend = friends.pop(world.rng.die(len(friends)) - 1)
            if cast.basic(on=friend) or cast.basic(on=friend, ranged=True):
                sheet = self.party.sheets[self.heroes.index(actor)]
                says, sheet.gripped = sheet.gripped, ""
                self.ready.discard(actor)
                self.tell(f"The spirit in {self.name(actor)} strikes at {self.name(friend)}",
                          f"{says} {self.name(actor)} strikes at {self.name(friend)}!")
                return


def watch(world: World, party: Party, heroes: list[int],
          tell: Callable[[str, str], None], *,
          name: Callable[[int], str]) -> Gripping | None:
    if not any(s.gripped for s in party.sheets):
        return None
    made = Gripping(party, heroes, tell, name)
    world.bus.on(Bloodied, made.bloodied)
    return made
