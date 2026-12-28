"""The heading over the warlord's six presences.

The six options are rows of their own in `martial_leaders.py`, and a warlord
is dealt the one that was chosen. This row used to pay two of them as well,
so an ally got both, twice. #2450.
"""

from __future__ import annotations

from combat_engine.engine import (
    ENCOUNTER,
    NO_TARGET,
    PERSONAL,
    ActionType,
    Cast,
    Keyword,
    power,
)


@power(
    "cf:warlord-marshal-f4",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
)
def warlord_presence(c: Cast) -> None:
    """The heading of a six-way choice. The chosen option pays, not this."""
