"""What a found item asks its owner: which spells are in the book, what sort of creature
the symbol works on. `wear.questions` says what is open and `wear.answer` settles it, and
this part puts it in words for the gear page. #2520.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from combat_engine.story import wear

from .wire import printed_name, printed_rules

if TYPE_CHECKING:
    from .story import Story


def _option(ref: str) -> dict[str, Any]:
    """A power has a printed name and rules. A sort of creature is a plain word."""
    plain = ref if any(c.isdigit() for c in ref) else ref.capitalize()
    return {"ref": ref, "name": printed_name(ref) or plain,
            "does": printed_rules(ref).splitlines()}


def waiting(story: Story) -> set[int]:
    """The heroes with something to choose."""
    return {q["slot"] for q in wear.questions(story.campaign)}


def offers(story: Story, slot: int) -> list[dict[str, Any]]:
    return [{"row": q["row"], "item": printed_name(q["ref"]) or q["ref"], "says": q["says"],
             "picks": q["picks"], "usual": q["usual"],
             "options": sorted((_option(ref) for ref in q["options"]), key=lambda o: o["name"])}
            for q in wear.questions(story.campaign) if q["slot"] == slot]
