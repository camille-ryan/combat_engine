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
    # **`ecs`, not `world`.** This read `combat_engine.engine.world`, which
    # does not exist, so the annotation below resolved to nothing. Under
    # `TYPE_CHECKING` it never raised and no runtime gate could see it --
    # `typecheck` is what found it, and it is the only site in the tree.
    from combat_engine.engine.ecs import World


def armed_with(ref: str) -> Callable[[World, int], bool]:
    """*"Requires <weapon>"* on a monster's own card, asked of its hands.

    **Writable since `0ab38dd1`** and false for every creature before it:
    `loader.spawn` built a bare `Gear()`, so `c.wielding` and
    `query.holding` answered nothing for any monster in the game. The
    printed line has been in `monster.equipment` since `519f036f`, and
    `loader._in_hand` reaches it into the hands of a creature that attacks
    in a single shape -- and since `#1696`, of one that carries both a
    melee weapon and a shooter.

    **By `ref` and not by slug**, and the reason is correctness rather
    than the name rule. `query.holding`'s own comment records what
    guessing cost: a row whose Requirement resolved to a **monster power**
    that happens to share the weapon's word, false for every creature
    while its docstring rationalised the result. A ref cannot collide that
    way; a word can and did.

    **This paragraph used to give the name rule as the reason and that
    was wrong**, measured 2026-12-01. It read *"a slug **is** the printed
    name, so the word cannot enter a tracked file"*. The project has
    already ruled the other way -- `api/wire.py`:

    > *"`Weapon.slug` is the printed word and is **mechanics** by this
    > project's own ruling -- thirty weapon words are in
    > `sanitise.RULES_TERMS` and none is in `names.json`."*

    `RULES_TERMS` holds 173 terms and every weapon word checked is among
    them, so `wire._titled` renders a slug to the page **on purpose** and
    a slug in a tracked file breaks nothing.

    Worth the correction because the false version sends a reader hunting
    a leak that is not there. Measured on the way to finding that out:
    **21 weapon slugs appear in 145 rendered strings across 104 declared
    rows** -- `requires_text` and `trigger` -- and every one of those
    words is *also* the printed name of between 2 and 55 monster
    abilities, because a stat block's melee attack is usually named after
    the weapon. That looks exactly like a tier-1 leak and is not one, for
    the reason `leaks.py --cited`'s first draft had to learn as well: a
    monster ability's printed name is very often a generic mechanics word,
    and 287 of its first 1,379 hits were that same coincidence.

    So `leaks.py` reporting *"no printed names in tracked files"* over all
    145 is the gate being **right**, not the #494 blind spot.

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
