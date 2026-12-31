"""What a hero makes ready after a night's sleep: which spells of the book, which poisons.

`ready.may_ready` says what there is to choose and `ready.make_ready` writes it on the
sheet. This part knows when: from the night until the next scene. #2108, #2111.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

from combat_engine.chargen import ready
from combat_engine.story import run as run_mod

from .wire import printed_name, printed_rules

if TYPE_CHECKING:
    from .story import Story


def _open(story: Story) -> bool:
    """Has the party just slept, with nothing being worked out? A place with several ways
    on asks which one right after the night, and waits."""
    asked = story.gate.question
    return (not (story.gate.working or story.over or story.gathering)
            and (asked is None or asked.kind == "door")
            and run_mod.morning(story.campaign, story.module))


def _mine(story: Story) -> Iterator[tuple[int, Any]]:
    """The player's own living heroes. A companion's are chosen for them each night."""
    campaign = story.campaign
    for at, (who, sheet) in enumerate(zip(campaign.control, campaign.party.sheets, strict=False)):
        if who == "human" and not sheet.down:
            yield at, sheet


def _spell(ref: str) -> dict[str, Any]:
    return {"name": printed_name(ref) or ref, "does": printed_rules(ref).splitlines()}


def offers(story: Story, item: Callable[..., dict[str, Any]]) -> list[dict[str, Any]]:
    """Each hero with something to make ready, and what may fill each place. `item` says
    what a poison is called and does, as in a shop."""
    if not _open(story):
        return []
    out = []
    for at, sheet in _mine(story):
        places = [{"id": r.slot, "kind": r.kind, "now": r.now, "options": [
            {"ref": ref, **(item(ref, 0, sheet.level) if r.kind == "poison" else _spell(ref))}
            for ref in r.options]} for r in ready.may_ready(sheet)]
        if places:
            out.append({"slot": at, "name": story.campaign.persona(at).name, "places": places})
    return out


def pick(story: Story, slot: int, place: str, ref: str) -> None:
    """Make one thing ready. What can't be is refused, and changes nothing."""
    sheet = dict(_mine(story)).get(slot) if _open(story) else None
    if sheet is None:
        raise ValueError("That is chosen after a night's sleep.")
    ready.make_ready(sheet, {place: ref})
