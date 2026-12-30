"""A weapon a monster throws and "must retrieve before it can throw it again"."""

from __future__ import annotations

from combat_engine.content.terrain import put
from combat_engine.engine import Cast
from combat_engine.engine.query import squares


def thrown_down(c: Cast) -> None:
    """Leave this row's weapon in the target's square. `took_back(ref)` gives the row back."""
    if c.target is None:
        return
    put(c.world, min(squares(c.world, c.target)), kind="object", solid=False, by=c.me,
        ref=c.ref, from_power=c.ref)
