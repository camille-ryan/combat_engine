"""Choosing for a creature somebody else controls. #2587.

*"The dominator chooses a single action for the creature to take on the creature's turn."*
Its friends stay its friends, so nothing changes sides in play. Only while that one action
is being weighed does it count as one of its dominator's, and it is put back before
anything is played.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from weakref import WeakKeyDictionary

from combat_engine.engine.components import Side
from combat_engine.engine.query import mind

from . import threat as T

#: The store that says who is counted as whose, while it is.
TURNED = "turned"

#: Who plays each creature on this board, as `install` was told.
OWNERS: WeakKeyDictionary[Any, Callable[[int], Any]] = WeakKeyDictionary()

#: What still counts for a creature that isn't choosing for itself. The rest is about its
#: own good: its cover, its guard, getting nearer for a next turn it may have to itself.
COUNTS = frozenset({
    "hp_swing", "is_power", "is_charge", "is_end", "is_move", "is_shift", "run_penalty",
    "charge_without_melee", "inert_wastes_action", "inert_costs_turn", "expected_hits",
    "is_drop", "is_release_grab", "is_wield", "is_load", "is_pick_up"})

#: What costs the creature itself is what its dominator gains.
TURNS_ROUND = ("threat_conceded", "into_hazard")

#: Walked into a danger, it gets a save first: 10 or more on a d20 keeps it out.
WALKS_IN = 9 / 20


def master_of(world: Any, actor: int) -> int | None:
    """Who is to choose for this creature and isn't counted in yet, or nobody."""
    if T.memo(world, TURNED).get(actor) is not None:
        return None
    boss = mind(world, actor)
    return boss if boss != actor else None


def chooser(world: Any, actor: int) -> int:
    """Whose wits this is chosen with: its own, or its dominator's while it's counted in."""
    return T.memo(world, TURNED).get(actor, actor)


@contextmanager
def counted_in(world: Any, actor: int, master: int) -> Iterator[None]:
    """The creature on its dominator's side, with memos of its own."""
    side, theirs = world.need(actor, Side), world.need(master, Side)
    team, stores = side.team, T.other_stores(world, (TURNED, actor, master))
    try:
        side.team = theirs.team
        T.memo(world, TURNED)[actor] = master
        yield
    finally:
        side.team = team
        T.put_stores(world, stores)
