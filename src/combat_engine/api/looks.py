"""How the player picked for a saved hero's paper mini to look. #1900.

Seven small values, kept on `story.Sheet.looks`. No rule reads them. Which ones suit a
race is `web/minis.js`'s to say: this only keeps junk out of the file.
"""

from __future__ import annotations

import json
import re
import threading

from combat_engine.story import save as saves

from .mini import BEASTS

Looks = dict[str, str | int | bool]

COLOURS = ("skin", "hair", "cloth", "trim")

#: Held by everybody here who reads a group's file and writes it back.
WRITING = threading.Lock()


def clean(looks: Looks) -> Looks:
    """What is a look out of what a page sent."""
    out: Looks = {}
    for part in COLOURS:
        value = looks.get(part)
        if isinstance(value, str) and re.fullmatch(r"#[0-9a-f]{6}", value):
            out[part] = value
    style, beard = looks.get("style"), looks.get("beard")
    if type(style) is int and 0 <= style < 10:
        out["style"] = style
    if isinstance(beard, bool):
        out["beard"] = beard
    if looks.get("beast") in BEASTS:
        out["beast"] = looks["beast"]
    return out


def keep(group: str, at: int, cls: str, race: str, looks: Looks) -> bool:
    """Change one hero's looks in a group's file, and nothing else in it.

    False where that place holds somebody else by now: the group was saved again.
    """
    where = saves.party_path(group)
    with WRITING:
        if not where.exists():
            return False
        raw = json.loads(where.read_text())
        sheets = raw.get("party", [])
        if at >= len(sheets) or (sheets[at].get("cls"), sheets[at].get("race")) != (cls, race):
            return False
        sheets[at]["looks"] = looks
        new = where.with_suffix(".new")
        new.write_text(json.dumps(raw, indent=2) + "\n")
        new.replace(where)  # whole or not at all
    return True
