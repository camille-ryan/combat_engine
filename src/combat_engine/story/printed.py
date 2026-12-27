"""What a page prints in a fixed shape: a quest with its XP, a foe's rank. #2398.

A stat block's heading says "Level 3 Solo Brute", and a quest has its XP beside it. No
model is needed for either, and a small one asked for the rank often gets it wrong.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .gist import _pages

_XP = r"(?P<xp>\d[\d, ]*) ?XP"
_KIND = r"(?P<kind>major|minor) quest"
_QUESTS = (
    re.compile(r"QUEST: *(?P<name>[^\n]+)\n[^\n(]*\b" + _KIND + r" *\(" + _XP
               + r"\)", re.I),
    re.compile(r"^\W*" + _KIND + r"(?: \(optional\))?: *(?P<name>[^\n]+?) +" + _XP,
               re.I | re.M),
    re.compile(r"(?P<name>)quest xp: *" + _XP + r"(?: \(" + _KIND
               + r"\))?", re.I))
_HOOK = re.compile(r"^\W*hook:", re.I | re.M)
#: What a quest is worth to a whole party at first level. Under it, a page prints a share.
_LEAST = {"minor": 100, "major": 400}
_LEVEL = re.compile(r"\blevel ?\d+ (?:(elite|solo|minion)\b)?(?=.*\b(?:artillery|brute|controller"
                    r"|lurker|minion|skirmisher|soldier)\b)", re.I)


@dataclass
class Printed:
    """A quest as its page has it."""

    name: str
    kind: str
    xp: int
    #: One way in of several. A party has one of them.
    hook: bool = False


def quests(page: str, party: int = 5, before: str = "") -> list[Printed]:
    """Every quest a page prints under a heading or on a line of its own.

    `before` is the page before it, whose hooks may run on over this one.
    """
    out = []
    for shape in _QUESTS:
        for m in shape.finditer(page):
            kind = (m["kind"] or "major").lower()
            xp = int(re.sub(r"\D", "", m["xp"]))
            hook = not m["name"] and bool(
                _HOOK.search(page[:m.start()]) or _HOOK.search(before))
            out.append(Printed(" ".join(m["name"].split()), kind,
                               xp * party if xp < _LEAST[kind] else xp, hook))
    return out


def _words(name: str) -> set[str]:
    """The words of a name, with one rat the same as three rats."""
    return {w[:5].rstrip("s") for w in re.findall(r"[a-z]{3,}", name.lower())}


def rank(name: str, page: str) -> str:
    """The rank in the foe's own heading, or `""` when no heading is surely theirs."""
    mine, found = _words(name), {}
    for line in page.splitlines():
        if not (hit := _LEVEL.search(line)) or not mine:
            continue
        # "3 Ravenous Wolves (R)": how many and the letter on the map are no part of it.
        theirs = _words(re.sub(r"\([^)]*\)|\b\d+\b", "", line[:hit.start()]))
        if mine <= theirs or (theirs <= mine and len(theirs) > 1):
            minion = re.search(r"\bminion\b", line[hit.start():], re.I)
            found.setdefault(len(mine ^ theirs), set()).add(
                "minion" if minion else (hit[1] or "standard").lower())
    best = found.get(min(found, default=0), set())
    return next(iter(best)) if len(best) == 1 and min(found) < 2 else ""


def right_ranks(raw: dict[str, Any], page_text: Callable[[int], str],
                say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with every foe the rank its own heading gives it."""
    for scene in raw["scenes"]:
        text = "\n".join(page_text(n) for n in _pages(scene))
        for foe in scene.get("foes", ()):
            if (said := rank(foe["name"], text)) and said != foe.get("rank", "standard"):
                say(f"{foe['name']} is {said} by the page, not {foe.get('rank', 'standard')}")
                foe["rank"] = said
    return raw
