"""The fires and pits a page prints among a room's features, as `Scene.dangers`. #2557.

Plain code and no model, for the two shapes books print over and over: whoever enters it,
or starts or ends a turn in it, takes so much; and whoever falls in takes so much. What
needs an attack roll, a check or a height to fall from is left out.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from .danger import END, ENTER, EVERYWHERE, KINDS, START
from .hauled import _NUMBER, _flat, whose

_HEAD = re.compile(r"(?im)^\W*features of the (?:area|\w+)\W*$|^\W*illumination ?: ")
_NEXT = re.compile(
    r"(?m)^\W*(?:Treasure|TREASURE|Conclusion|CONCLUSION|DEVELOPMENT|Development|Tactics|TACTICS)\b"
    r"|\bLevel \d+ (?:Elite |Solo |Minion )?"
    r"(?:Artillery|Brute|Controller|Lurker|Minion|Skirmisher|Soldier)")
_MOST = 5000
#: "Braziers: ", at the start of a sentence.
_NAMED = re.compile(r"(?:^|(?<=[.)!] )|(?<=\. \W ))(?=[A-Z][\w'()/ -]{2,38}: )")
_WHO = r"\b(?:creature|character|PC|anyone|anything|adventurer|hero)s?\b"
_WHEN = (
    (ENTER, re.compile(r"\b(?:enters?|entering|mov(?:es?|ing) into|steps? (?:on|in)"
                       r"|forced (?:to move )?into|(?:slid|knocked|pushed) into)\b", re.I)),
    (START, re.compile(r"\b(?:(?:starts?|begins?|beginning|starting) (?:its|his or her|a|their)"
                       r" turn|start of (?:its|any|his or her) turn)", re.I)),
    (END, re.compile(r"\b(?:ends?|ending) (?:its|his or her|a|their) turn", re.I)),
)
_HURT = re.compile(rf"\b(?P<much>\d+(?:d\d+)?(?: ?[+\u2013\u2212-] ?\d+)?) (?:points of )?"
                   rf"(?P<sort>(?:{'|'.join(KINDS)}|falling) )?damage\b", re.I)
#: It takes more than being there.
_ROLLED = re.compile(r"\b(?:attack|vs\.|must|succeed|fail\w*|misses|adjacent|check|saving throw"
                     r"|tentacle|weapons?)\b", re.I)
_PIT = re.compile(r"\b(?:pits?|wells?|crevasses?|chasms?|shafts?|holes?|fissures?)\b", re.I)
_FALL = re.compile(r"\bfall(?:s|en|ing)?\b", re.I)
_DEEP = re.compile(r"\b(\d+)(?:-foot| feet)[ -]deep\b|\bdescends? (\d+) feet", re.I)
#: Nobody says "a water".
_MASS = re.compile(r"\b(?:water|ice|lava|slime|mud|sludge|acid|fog|smoke|mist)$")
_COVERED = re.compile(r"\b(?:hidden until|camouflaged|covered (?:it|each|the)|concealed)\b", re.I)
_ONCE = re.compile(r"\bonly (?:one time|once)\b", re.I)
#: The most of one sort. Where they stand is ours, and our floors are small.
_FEW = 4


def features(page: str) -> list[tuple[str, str]]:
    """What a room has in it by its page: each heading, and what is under it."""
    if (at := _HEAD.search(page)) is None:
        return []
    rest = page[at.end():at.end() + _MOST]
    stop = _NEXT.search(rest)
    parts = _NAMED.split(_flat(rest[:stop.start()] if stop else rest))
    return [(name.strip(), said.strip()) for name, colon, said in
            (part.partition(": ") for part in parts) if colon and len(name) < 40]


def _called(heading: str, said: str) -> tuple[str, int]:
    """What one of them is called, and how many there are."""
    name = re.sub(r"\([^)]*\)|\btraps?\b", "", heading, flags=re.I).strip().lower()
    name = re.sub(r"^the ", "", name)
    if not name.endswith("s") or name.endswith("ss"):
        return name, 1
    one = re.sub(r"ies$", "y", name) if name.endswith("ies") else name[:-1]
    words = rf"\b(\w+) (?:\w+ )?{re.escape(name.split()[-1])}\b"
    many = next((_NUMBER[w.lower()] for w in re.findall(words, said, re.I)
                 if _NUMBER.get(w.lower(), 1) > 1), 2)
    return one, min(many, _FEW)


def _dice(said: str) -> str:
    return re.sub(r"[\u2013\u2212]", "-", said).replace(" ", "")


def danger(heading: str, said: str) -> dict[str, Any] | None:
    """The danger this feature is, or nothing when it isn't one of the two shapes."""
    name, count = _called(heading, said)
    pit = bool(_PIT.search(heading))
    out: dict[str, Any] = {}
    for line in re.split(r"(?<=[.!]) (?=[A-Z])", said):
        hurt = _HURT.search(line)
        if hurt is None or (not re.search(_WHO, line, re.I) and not pit):
            continue
        sort = (hurt["sort"] or "").strip().lower()
        if (pit and _FALL.search(line)) or (pit and sort in ("", "falling")):
            out = {"when": [ENTER], "damage": _dice(hurt["much"]), "prone": True}
            break
        when = [moment for moment, words in _WHEN if words.search(line)]
        if when and not _ROLLED.search(line):
            out = {"when": when, "damage": _dice(hurt["much"])}
            if sort in KINDS:
                out["type"] = sort
            break
    # A fall is a die for each ten feet, where the page leaves it at that.
    if not out and pit and _FALL.search(said) and "no damage" not in said and (
            deep := _DEEP.search(said)) and (tens := int(deep[1] or deep[2]) // 10):
        out = {"when": [ENTER], "damage": f"{tens}d10", "prone": True}
    if not out:
        return None
    covered = pit and bool(_COVERED.search(f"{heading} {said}"))
    called = name if _MASS.search(name) else f"{'an' if name[0] in 'aeiou' else 'a'} {name}"
    seen = (f"It was covered: {called}." if covered else f"There is {called} here."
            if count == 1 else f"There is more than one {name} here.")
    out |= {"name": called, "says": seen, "position": EVERYWHERE,
            "size": 2 if pit and count == 1 and not covered else 1}
    if count > 1:
        out["count"] = count
    if covered:
        out |= {"once": True, "hidden": True}
    elif _ONCE.search(said):
        out["once"] = True
    # Whoever dug it knows where it is.
    if covered and re.search(r"\b(?:PC|character)s? (?:moving|who|that)\b", said):
        out["spares"] = ["foes"]
    return out


def put_in(raw: dict[str, Any], page_text: Callable[[int], str], pages: Iterable[int],
           say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure, with the fires and pits of each fight's room in it."""
    for page in pages:
        for heading, said in features(page_text(page)):
            found = danger(heading, said)
            scene = whose(raw, page_text, page) if found else None
            if found and scene and scene["kind"] == "combat":
                scene.setdefault("dangers", []).append(found)
                say(f"{scene['name']}: {found['name']} {found}")
    return raw
