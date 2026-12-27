"""The second stat block a card prints beside its own.

Three hundred and seventy-five compendium entries print two blocks under
one id -- a standard-action attack and the free action it grants, a stance
and the attack that only works inside it -- and the importer gives the
second a ref of its own with a letter on the end, because the parent's
columns are wrong for it.

Nearly all of those second blocks carry the same Requirement line: the row
they are printed beside has to be up. `active` is that line. It reads the
effect table rather than the power list, since what the parent leaves
behind is a stance, a form or a hold labelled with its own ref -- which is
what `c.stance`, `c.form` and `c.effect` all default to.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from combat_engine.engine import Cast, When, World
from combat_engine.engine.events import Moved
from combat_engine.engine.grid import Square, spread
from combat_engine.engine.query import squares


def active(ref: str) -> Callable[[World, int], bool]:
    """"Requirement: the <ref> power must be active to use this power."""

    def check(world: World, eid: int) -> bool:
        return any(eff.label == ref for eff in world.effects.of(eid))

    return check


def frees_the_first_square(c: Cast, foes: Iterable[int], *, from_: int | None = None) -> None:
    """The first square beside one of `foes` that the caster leaves this turn provokes
    nothing: from `from_`, or from anybody.

    The gate only looks, because the AI asks it of moves nobody makes. The square is
    spent when the step is done, and `Moved` is that moment. #2390.
    """
    foes, spent = tuple(foes), []

    def beside(where: Iterable[Square]) -> bool:
        there = frozenset(where)
        return any(spread(squares(c.world, foe), 1) & there for foe in foes)

    def stepped(ev: Moved) -> None:
        if ev.actor == c.me and not spent and beside((ev.from_,)):
            spent.append(ev.from_)

    c.watch(Moved, stepped, on=c.me, until=When.EOT)
    c.no_provoke(from_=from_, until=When.EOT,
                 when=lambda ctx: not spent and beside(ctx["left"]))
