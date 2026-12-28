"""The heading over the warlord's six presences.

The six options are rows of their own in `martial_leaders.py`, and a warlord
is dealt the one that was chosen. This row used to pay two of them as well,
so an ally got both, twice. #2450.
"""

from __future__ import annotations

from combat_engine.engine import (
    ENCOUNTER,
    NO_TARGET,
    ActionType,
    Cast,
    CloseBurst,
    Keyword,
    power,
)


@power(
    "cf:warlord-marshal-f4",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    out_of_combat=True,
)
def warlord_presence(c: Cast) -> None:
    """The heading of a six-way choice. The chosen option pays, not this."""
