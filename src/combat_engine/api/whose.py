"""Who plays whom in a story's fights: the player or the computer. #2399.

Fights only. Who speaks for a hero in a talk is `campaign.control`, and that stays as it is.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .story import Story

#: Nobody, the player's own heroes, or the whole party.
Who = Literal["", "own", "all"]


def _usual(story: Story, slot: int) -> bool:
    """Is this hero the player's by the choice for the whole party?"""
    return story.fights == "all" or (
        story.fights == "own" and story.campaign.controls(slot) == "human")


def plays(story: Story, slot: int) -> bool:
    """Does the player play this hero in a fight?"""
    return story.handed.get(story.campaign.persona(slot).name, _usual(story, slot))


def choose(story: Story, who: Who) -> None:
    """One choice for everybody. It takes back what was said of any one hero."""
    story.fights, story.handed = who, {}
    _heed(story)


def hand(story: Story, slot: int, mine: bool) -> None:
    """One hero taken, or handed to the computer. By name: a slot moves when somebody dies."""
    if not 0 <= slot < len(story.campaign.party.sheets):
        raise ValueError("There is no such hero.")
    name = story.campaign.persona(slot).name
    others = {n: kept for n, kept in story.handed.items() if n != name}
    story.handed = others if mine == _usual(story, slot) else {**others, name: mine}
    _heed(story)


def _heed(story: Story) -> None:
    from .story import note

    note(story, "fights", "handed")
    if story.seat is not None:
        story.seat.rehand()
