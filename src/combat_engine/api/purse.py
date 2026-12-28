"""What each hero has earned, in gold and experience, and what it was for. #2460."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from combat_engine.story import Sheet, xp

#: No level above this one, so there is nothing more to earn towards.
_TOP = 10

#: The log's own lines about something earned, found or paid out.
_EARNED = re.compile(
    r"\bearns? [\d,]+ XP\b|^The party (?:finds|is paid|is given) (?!nothing|no\b)|"
    r"\bfinds .+(?:\bmagic\b|\(level \d+\))|\breaches level \d+")


def of(sheet: Sheet) -> dict[str, Any]:
    """`next` is all the XP the next level takes, counted from nothing like `xp`, or None at
    the top. `ready` when the hero has it: the level comes at the end of the scene."""
    top = sheet.level >= _TOP
    return {"level": sheet.level, "gold": sheet.coins, "xp": sheet.xp,
            "next": None if top else xp.to_advance(sheet.level),
            "ready": not top and xp.ready(sheet)}


def earned(lines: Iterable[dict[str, Any]]) -> list[str]:
    """What the party earned and found, the newest first."""
    return [line["text"] for line in lines
            if line["kind"] == "note" and _EARNED.search(line["text"])][::-1]
