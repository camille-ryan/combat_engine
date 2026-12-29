"""Who may use up an oil or a poison that was bought, and in which fights. #1102.

Camille said yes to this: companions may, but only in hard fights, and the player's own hero
never without being asked. So nobody may until the page has named them with `let`, and it
names the player's own hero only once the player has said so for this fight.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from functools import cache
from typing import Any
from weakref import WeakKeyDictionary

from combat_engine.engine.components import Build, Ident, Powers, Side, Stats
from combat_engine.engine.types import Team

#: A fight is hard from this many levels above the party on. The printed line: easy is one
#: or two below, standard is the party's own or one above, hard is two to four above.
HARD = 2

#: Those who may, for each board. Nobody on a board that nobody has spoken for.
MAY: WeakKeyDictionary[Any, frozenset[int]] = WeakKeyDictionary()


def let(world: Any, who: Iterable[int]) -> None:
    """These, and only these, may use up what they carry, if the fight is hard."""
    MAY[world] = frozenset(who)


def may(world: Any, eid: int) -> bool:
    """May this creature use up an oil or a poison now?"""
    return eid in MAY.get(world, ()) and hard_fight(world)


def carries(world: Any, eid: int) -> list[str]:
    """The rows of what it carries that the AI would use up, for the page to ask about."""
    from . import threat as T
    from .doctrine import WORTH_A_BOOST, used_up

    known = world.get(eid, Powers)
    return [] if known is None else sorted(
        r for r in known.all if used_up(world, eid, r)
        and T.lifts(world, eid, r)[0] >= WORTH_A_BOOST)


def hard_fight(world: Any) -> bool:
    """Is this fight worth at least what one two levels above the party is?

    By the printed budget: one ordinary monster of that level for each hero. The dead count
    on both sides, so that a fight stays as hard as it was.
    """
    heroes = [world.need(e, Stats).level for e, _ in world.each(Build)
              if (side := world.get(e, Side)) is not None and side.team is Team.PC]
    if not heroes:
        return False
    against = sum(_worth(one.ref) for e, one in world.each(Ident)
                  if (side := world.get(e, Side)) is not None and side.team is Team.ENEMY)
    return against >= sum(_ordinary(level + HARD) for level in heroes)


@cache
def _worth(ref: str) -> int:
    """The experience printed for one of these, or 0."""
    from combat_engine.db import game

    row = game().execute("SELECT xp FROM monster WHERE ref = ?", (ref,)).fetchone()
    return int(row[0] or 0) if row else 0


@cache
def _ordinary(level: int) -> int:
    """What one ordinary monster of this level is worth: the commonest figure there, or
    that of the highest level we have monsters of."""
    from combat_engine.db import game

    rows = game().execute(
        "SELECT level, xp FROM monster WHERE level <= ? AND minion = 0 AND xp > 0 "
        "AND (rank IS NULL OR rank = 'standard')", (level,)).fetchall()
    top = max(r[0] for r in rows)
    return Counter(xp for its, xp in rows if its == top).most_common(1)[0][0]


def deals(world: Any, eid: int) -> dict[str, float]:
    """The best blow this creature has of each usage, against the practice foe, in hit points.

    To tell whether something worn helps its wearer in a fight: ask with it on and with it
    off. It changes nothing on `world` and needs no foe there. A plain swing counts only for
    one who has a melee power, or no attack to use at will: a caster would never make it, so
    a harder one is no gain. #2610, #1443.
    """
    from combat_engine.engine.dsl import get
    from combat_engine.engine.types import Usage

    from . import doctrine, threat

    # A price is kept for the board and the creature, and what it wears may have changed.
    doctrine.forget()
    known = world.get(eid, Powers)
    if known is None:
        return {}
    # By harm and not by the attack roll: some spells hit without one.
    harm = {ref: (row, threat.row_damage(world, eid, ref)) for ref in threat.swings(world, eid)
            if (row := get(ref)) is not None}
    own = [row for ref, (row, hurt) in harm.items()
           if hurt > 0 and ref not in (known.basic, known.ranged)]
    swings = any(row.reach is not None and row.reach.kind == "melee" for row in own) or not any(
        row.usage is Usage.AT_WILL for row in own)
    best: dict[str, float] = {}
    for ref, (row, hurt) in harm.items():
        if ref != known.basic or swings:
            best[row.usage.name] = max(best.get(row.usage.name, 0.0), hurt)
    return best
