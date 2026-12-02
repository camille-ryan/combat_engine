"""What a stat block's printed `Equipment :` line lets its rows ask.

**One helper, and it is here because 31 files want it.** `_armed_with`
was written inside `level_08/minions_sa.py` for a single minion row, and
`#1668` turned it into a facility: **63 heroic rows** print a Requirement
naming a weapon whose block now holds it, across 31 modules. Importing a
gate out of a minion module 31 times is the accidental home its own
docstring warned about, so it moved beside `conjured.py` and `forms.py`,
which are the precedent for a shared monster helper.

Nothing here is a row. This module declares no `@power`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from combat_engine.engine.world import World


def armed_with(ref: str) -> Callable[[World, int], bool]:
    """*"Requires <weapon>"* on a monster's own card, asked of its hands.

    **Writable since `0ab38dd1`** and false for every creature before it:
    `loader.spawn` built a bare `Gear()`, so `c.wielding` and
    `query.holding` answered nothing for any monster in the game. The
    printed line has been in `monster.equipment` since `519f036f`, and
    `loader._in_hand` reaches it into the hands of a creature that attacks
    in a single shape -- and since `#1696`, of one that carries both a
    melee weapon and a shooter.

    **By `ref` and not by slug**, which is the half worth keeping: a slug
    **is** the printed name, so the word cannot enter a tracked file --
    and `query.holding`'s own comment records what guessing cost, a row
    whose Requirement resolved to a **monster power** that happens to
    share the weapon's name, false for every creature while its docstring
    rationalised the result.

    **Pair it with `requires_text`.** A `requires=` with none is invisible
    to every board knob, so the row refuses on boards the harness cannot
    see a reason for.

    ## What it does not reach

    Two kinds of row print this Requirement and still cannot use this:

    * a block whose line carries **no shooter** while the creature prints
      a ranged attack -- `m2508a4`, `m4680a2`. `_in_hand` keeps its hands
      empty rather than hand over a weapon the printed shot cannot be
      fired with, which is the trade `#1655` measured and `#1696`
      deliberately kept;
    * a block carrying **three** weapons, which is handed two, so a
      Requirement naming the third stays unaskable -- `#1703`, 8 blocks.

    And `m954a0` is ungated for a third reason that is nothing to do with
    hands: it carries no `requires_text` at all and its condition lives
    inside a `c.threatens(when=)` in the body.
    """

    def gate(world: World, eid: int) -> bool:
        from combat_engine.engine.query import holding

        return bool(holding(world, eid, ref))

    return gate
