"""What answers a hit waits until that hit is finished. #2453.

The book: a free action or a reaction set off by a hit "waits for that hit to be
resolved, but does not wait for the entire power to be resolved". A power's body is one
function and its events are told from inside it, so an answer played on the spot came
before the rest of the hit's own line.

`dsl.use` opens a `Blow` round the body. While an attack of it is being settled, the
dispatcher (`triggers.Triggers`) puts its answers on the blow's list. The list is played
before the next attack of the same power, and when the body is done. One attack on many
targets, a burst say, is one attack: its answers come after the last target.

The forecast (`expect`) opens one too, or it would answer in another order.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from .ecs import World
from .events import (
    AdjacencyGained,
    Bloodied,
    ConditionApplied,
    DamageApplied,
    Died,
    Dropped,
    EffectApplied,
    Event,
    Hit,
    Miss,
    Moved,
)

#: What has happened and will not be changed by an answer.
SETTLED = (Hit, Miss, DamageApplied, Dropped, Died, Bloodied, ConditionApplied, EffectApplied)
#: A step somebody was made to take. A walk is answered square by square, also inside a
#: power.
STEPS = (Moved, AdjacencyGained)
SHOVED = frozenset({"push", "pull", "slide"})


@dataclass
class Blow:
    """One use of a power, and what is waiting for its attack to be settled."""

    actor: int
    targets: tuple[int, ...]
    #: Its own line says one attack on several creatures.
    many: bool
    open: bool = False
    rolled: set[int] = field(default_factory=set)
    #: The last roll was at somebody the power was not aimed at: a second attack.
    aside: bool = False
    waiting: list[tuple[Event, Callable[[], None]]] = field(default_factory=list)


def begin(world: World, actor: int, targets: Iterable[int], many: bool) -> Blow:
    one = Blow(actor, tuple(targets), many)
    world.blows.append(one)
    return one


def end(world: World, one: Blow) -> None:
    """For a `finally`: a body that stopped with an error leaves nobody waiting."""
    one.waiting.clear()
    while world.blows and world.blows.pop() is not one:
        pass


def rolls(world: World, attacker: int, target: int) -> None:
    """An attack is about to be rolled. Whatever waited for the one before it comes first."""
    one = world.blows[-1] if world.blows else None
    if one is None or one.actor != attacker:
        return
    aside = bool(one.targets) and target not in one.targets
    if not one.many or target in one.rolled or aside != one.aside:
        play(one)
    one.aside = aside
    one.rolled.add(target)
    one.open = True


def waits(world: World, ev: Event, eid: int) -> Blow | None:
    """The blow this creature's answer to `ev` has to wait for, or `None` to answer now."""
    one = world.blows[-1] if world.blows else None
    if one is None or not one.open:
        return None
    if isinstance(ev, (Dropped, Died)) and ev.actor == eid:
        return None     # its own downfall: it may be what keeps it up
    if isinstance(ev, STEPS):
        return one if ev.kind_ in SHOVED else None
    return one if isinstance(ev, SETTLED) else None


def play(one: Blow) -> None:
    """The attack is settled: everybody who waited answers, in the order it happened."""
    one.open = False
    one.rolled.clear()
    while one.waiting:
        _ev, answer = one.waiting.pop(0)
        answer()


def undone(world: World, ev: Event) -> None:
    """A hit became a miss, or the other way: nobody answers the one that was not."""
    for one in world.blows:
        one.waiting[:] = [w for w in one.waiting if w[0] is not ev]


def pending(world: World) -> list[Any]:
    """What is waiting now, for a rule to look at."""
    return [w[0] for one in world.blows for w in one.waiting]
