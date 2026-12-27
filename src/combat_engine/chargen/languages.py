"""Which languages a hero speaks and reads. #2176.

Worked out from the ancestry, feats and theme each time, so a feat traded away takes
its languages along, and a hero saved before this has their ancestry's own. A sheet
keeps only what was *picked* where the page leaves a choice.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import cache
from random import Random

#: The printed list, and how many foes of levels 1 to 10 speak each. A dealt hero's
#: choice leans on that: what is of use in general, whatever the adventure needs.
SPOKEN: dict[str, int] = {
    "common": 1506, "draconic": 287, "elven": 243, "goblin": 177, "giant": 144,
    "abyssal": 126, "primordial": 119, "deep speech": 118, "dwarven": 101,
    "supernal": 58,
}
#: What an ancestry's free choice may be. The two others are never a first language.
STARTS = tuple(w for w in SPOKEN if w not in ("common", "abyssal", "supernal"))
_SCHOLARS = ("draconic", "dwarven", "elven")
_ANY = tuple(SPOKEN)

#: Feats and themes that give a language outright, and from which level. Read off
#: each page by hand. Two themes give one that no adventure is written in, and they
#: are left out.
GIVES: dict[str, tuple[int, str]] = {
    "f1071": (1, "primordial"), "f1073": (1, "deep speech"), "f1354": (1, "supernal"),
    "f3450": (1, "supernal"),
    "x7_943": (5, "abyssal"), "x7_944": (1, "primordial"), "x7_946": (1, "primordial"),
    "x7_947": (1, "primordial"), "x7_948": (1, "primordial"),
    "x7_949": (1, "primordial"), "x7_950": (1, "primordial"),
    "x7_951": (1, "primordial"), "x7_955": (1, "primordial"),
    "x7_987": (5, "deep speech"), "x7_990": (10, "deep speech"),
}
#: The ones that let the hero choose: from which level, how many, and out of which.
#: The first three are the feats. `f2900` gives one an ancestry of the player's choice
#: speaks, and some of those speak any.
CHOICES: dict[str, tuple[tuple[int, int, tuple[str, ...]], ...]] = {
    "f150": ((1, 3, _ANY),), "f1394": ((1, 4, _ANY),), "f1701": ((1, 1, _ANY),),
    "f2900": ((1, 1, _ANY),),
    "x7_852": ((10, 1, tuple(w for w in _ANY if w != "supernal")),),
    "x7_854": ((1, 1, _SCHOLARS), (5, 1, _SCHOLARS)),
}
#: Themes that read everything from a level on. The first knows every language; the
#: second has a power, once a fight, for any language seen that day.
READS_ALL = {"x7_854": 10, "x7_866": 1}

_LINE = re.compile(r"^\s*Languages\s*:\s*([^\n]+)", re.M)
_MORE = re.compile(r"choice of (one|two) others?", re.I)

#: Where a choice comes from, and what it may be.
Slot = tuple[str, tuple[str, ...]]


@cache
def _born(race: str) -> tuple[tuple[str, ...], tuple[Slot, ...]]:
    """What an ancestry's page prints: the languages it gives, and the choices."""
    from combat_engine.db import game

    from . import RACES

    row = game().execute("SELECT spec FROM race WHERE ref = ?", (race,)).fetchone()
    line = _LINE.search(row["spec"] or "") if row else None
    if line is None:
        # A variant prints no list of its own and has its parent's.
        kin = RACES[race].parent if race in RACES else ""
        return _born(kin) if kin and kin != race else (("common",), ())
    known: list[str] = []
    slots: list[Slot] = []
    for part in (p.strip().lower() for p in line[1].split(",")):
        if more := _MORE.fullmatch(part):
            slots += [("born", STARTS)] * {"one": 1, "two": 2}[more[1]]
        elif part.startswith("either "):
            slots.append(("born", tuple(part.removeprefix("either ").split(" or "))))
        else:
            # A people's own language is named for them, so it reads as their ref.
            known.append(part)
    return tuple(known), tuple(slots)


def given(race: str, feats: Iterable[str], theme: str, level: int
          ) -> tuple[list[str], list[Slot]]:
    """What a hero knows without choosing, and what they get to choose."""
    born, choices = _born(race)
    known, slots = list(born), list(choices)
    for ref in (*feats, theme):
        if ref in GIVES and level >= GIVES[ref][0]:
            word = GIVES[ref][1]
            if ref == "x7_949" and word in known:
                slots.append((ref, ("abyssal", "dwarven", "giant")))
            known.append(word)
        for since, many, pool in CHOICES.get(ref, ()):
            if level >= since:
                slots += [(ref, pool)] * many
    if level >= READS_ALL.get(theme, 99):
        known += SPOKEN
    return list(dict.fromkeys(known)), slots


def offers(slot: Slot, known: Iterable[str]) -> list[str]:
    """What is left to choose there. A scholar who has all three may have any."""
    held = set(known)
    return [w for w in slot[1] if w not in held] or (
        [w for w in _ANY if w not in held] if slot[1] == _SCHOLARS else [])


def spoken(race: str, feats: Iterable[str], theme: str, level: int,
           picked: Iterable[str] = ()) -> tuple[str, ...]:
    """Every language this hero has. `picked` holds `<where it is from>:<language>`.

    A choice nobody made is the one most foes speak.
    """
    known, slots = given(race, feats, theme, level)
    left = [tuple(p.split(":", 1)) for p in picked]
    for slot in slots:
        offer = offers(slot, known)
        if not offer:
            continue
        mine = next((p for p in left if p[0] == slot[0] and p[-1] in offer), None)
        if mine:
            left.remove(mine)
        known.append(mine[-1] if mine else offer[0])
    return tuple(known)


def deal(key: str, race: str, feats: Iterable[str], theme: str, level: int) -> list[str]:
    """What a dealt hero picks, on a stream of its own."""
    rng = Random(f"{key}:language")
    known, slots = given(race, feats, theme, level)
    out = []
    for slot in slots:
        if offer := offers(slot, known):
            took = rng.choices(offer, [SPOKEN[w] for w in offer])[0]
            known.append(took)
            out.append(f"{slot[0]}:{took}")
    return out
