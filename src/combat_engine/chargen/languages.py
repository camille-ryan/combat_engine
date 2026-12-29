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

#: Feats, themes and backgrounds that give a language outright, and from which level. Read off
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
    # Backgrounds with a benefit of their own. #2419.
    "x6_2": (1, "elven"), "x6_12": (1, "deep speech"), "x6_16": (1, "deep speech"),
    "x6_20": (1, "elven"), "x6_747": (1, "elven"), "x6_750": (1, "goblin"),
    "x6_751": (1, "elven"),
    # This or one that no adventure is written in.
    "x6_757": (1, "draconic"),
}
#: The ones that let the hero choose: from which level, how many, and out of which.
#: The first three are the feats. `f2900` gives one an ancestry of the player's choice
#: speaks, and some of those speak any.
CHOICES: dict[str, tuple[tuple[int, int, tuple[str, ...]], ...]] = {
    "f150": ((1, 3, _ANY),), "f1394": ((1, 4, _ANY),), "f1701": ((1, 1, _ANY),),
    "f2900": ((1, 1, _ANY),),
    "x7_852": ((10, 1, tuple(w for w in _ANY if w != "supernal")),),
    "x7_854": ((1, 1, _SCHOLARS), (5, 1, _SCHOLARS)),
    **dict.fromkeys(("x6_1", "x6_5", "x6_10", "x6_14", "x6_18", "x6_41", "x6_42", "x6_55",
                     "x6_276"), ((1, 1, _ANY),)),
}
#: Themes that read everything from a level on. The first knows every language; the
#: second has a power, once a fight, for any language seen that day.
READS_ALL = {"x7_854": 10, "x7_866": 1}

#: What a background's page lists as its languages, one of which may come instead of the
#: +2 to a skill. #2419. Read off each page. "Spoken by your enemy", "by your adoptive
#: parent" and "by the imitated race" are the player's to say, so any. Left out: a secret
#: one, a people's own, and those no adventure here is written in.
_FROM_BIRTH = tuple(w for w in SPOKEN if w not in ("abyssal", "supernal"))
TONGUES: dict[str, tuple[str, ...]] = {ref: tongues for tongues, refs in (
    (("draconic",), "x6_150 x6_293 x6_300 x6_423 x6_553 x6_667 x6_789"),
    (("elven",), "x6_310 x6_450 x6_483 x6_563 x6_564 x6_566 x6_567 x6_618 x6_619 x6_620 "
                 "x6_621 x6_643 x6_644 x6_645 x6_760 x6_761 x6_799 x6_802 x6_813"),
    (("goblin",), "x6_305 x6_573"),
    (("giant",), "x6_559 x6_622 x6_623 x6_624 x6_652 x6_653 x6_787"),
    (("abyssal",), "x6_424 x6_448 x6_532 x6_625 x6_626 x6_627"),
    (("primordial",), "x6_306 x6_482 x6_666 x6_711"),
    (("deep speech",), "x6_442 x6_637 x6_638 x6_639 x6_640 x6_665 x6_758"),
    (("dwarven",), "x6_304 x6_800"),
    (("supernal",), "x6_400 x6_403 x6_531"),
    (("giant", "dwarven"), "x6_302 x6_308 x6_628 x6_629 x6_630"),
    (("giant", "primordial"), "x6_299"),
    (("draconic", "goblin"), "x6_301"),
    (("draconic", "primordial"), "x6_307"),
    (("elven", "deep speech"), "x6_309 x6_786"),
    (("goblin", "giant", "primordial"), "x6_580"),
    (("goblin", "giant", "dwarven"), "x6_791"),
    (("draconic", "elven", "giant", "deep speech"), "x6_715"),
    (_FROM_BIRTH, "x6_143 x6_149 x6_166 x6_555"),
    (tuple(w for w in SPOKEN if w != "supernal"), "x6_707"),
    (_ANY, "x6_145 x6_412 x6_541 x6_542 x6_543"),
) for ref in refs.split()}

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


def given(race: str, feats: Iterable[str], theme: str, level: int,
          background: str = "", pinned: Iterable[str] = ()) -> tuple[list[str], list[Slot]]:
    """What a hero knows without choosing, and what they get to choose.

    `pinned` is what they chose before: a background may give a language or a skill.
    """
    from . import background_gift

    born, choices = _born(race)
    known, slots = list(born), list(choices)
    if background_gift(background, pinned)[0] == "language":
        # One the page names is given, and only a choice is asked for.
        if len(pool := TONGUES[background]) > 1:
            slots.append((background, pool))
        else:
            known += pool
    for ref in (background, *feats, theme):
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
           picked: Iterable[str] = (), background: str = "",
           pinned: Iterable[str] = ()) -> tuple[str, ...]:
    """Every language this hero has. `picked` holds `<where it is from>:<language>`.

    A choice nobody made is the one most foes speak.
    """
    known, slots = given(race, feats, theme, level, background, pinned)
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


def deal(key: str, race: str, feats: Iterable[str], theme: str, level: int,
         background: str = "", pinned: Iterable[str] = ()) -> list[str]:
    """What a dealt hero picks, on a stream of its own."""
    rng = Random(f"{key}:language")
    known, slots = given(race, feats, theme, level, background, pinned)
    out = []
    for slot in slots:
        if offer := offers(slot, known):
            took = rng.choices(offer, [SPOKEN[w] for w in offer])[0]
            known.append(took)
            out.append(f"{slot[0]}:{took}")
    return out
