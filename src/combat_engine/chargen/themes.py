"""Themes: which there are, what each gives, and who may take one. #1740.

One theme at most, and none is fine. It gives its first power at once. The later
ones are picked in place of a class power of the same kind (Heroes of the
Elemental Chaos p38, Heroes of the Feywild p104).
"""

from __future__ import annotations

from functools import cache
from random import Random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import Build


@cache
def _themes() -> dict[str, tuple[str, ...]]:
    from combat_engine.engine.dsl import REGISTRY

    found: dict[str, list[str]] = {}
    for ref, row in sorted(REGISTRY.items()):
        if (row.cls or "").startswith("x7_"):
            found.setdefault(row.cls, []).append(ref)
    return {theme: tuple(sorted(refs, key=lambda r: REGISTRY[r].level))
            for theme, refs in found.items()}


def _plays(ref: str) -> bool:
    """Is this row one a hero can use: finished, and not declined."""
    from combat_engine.engine.dsl import REGISTRY

    return not REGISTRY[ref].unfinished and not REGISTRY[ref].declined


def themes() -> list[str]:
    """Every theme with a row that plays, now or later."""
    return sorted(t for t, refs in _themes().items() if any(map(_plays, refs)))


def starts_with(theme: str) -> list[str]:
    """The rows a theme gives when it is taken. Empty where none is written."""
    from combat_engine.engine.dsl import REGISTRY

    if not theme:  # and do not read the rows before they are all in
        return []
    return [r for r in _themes().get(theme, ()) if not REGISTRY[r].level and _plays(r)]


def later(theme: str) -> list[str]:
    """The powers a theme adds to what a class may pick from, lowest first."""
    from combat_engine.engine.dsl import REGISTRY

    if not theme:  # and do not read the rows before they are all in
        return []
    return [r for r in _themes().get(theme, ()) if REGISTRY[r].level and _plays(r)]


_R3_LINE = ("r3", "r56", "r57")
_R4_LINE = ("r4", "r58", "r59", "r64")
_FEY = (*_R3_LINE, *_R4_LINE, "r20", "r44", "r60", "r61", "r62", "r65", "r66")
_DIVINE = ("avenger", "cleric", "invoker", "paladin", "runepriest")

#: What a theme's page asks of whoever takes it: `race` and `class` each want one
#: of the list, `skill` wants training. Read off each page by hand. Alignment
#: and gender are on no sheet, so those halves are not here.
NEEDS: dict[str, dict[str, tuple[str, ...]]] = {
    "x7_865": {"race": ("r7",)},
    "x7_868": {"race": ("r7", "r6", "r5")},
    "x7_869": {"race": _R3_LINE},
    "x7_870": {"race": ("r7",)},
    "x7_871": {"race": ("r7", "r27", "r30")},
    "x7_872": {"race": ("r2", "r54", "r55")},
    "x7_874": {"race": ("r7", "r26", "r52")},
    "x7_877": {"race": ("r16",)},
    "x7_898": {"race": (*_R3_LINE, *_R4_LINE, "r6")},
    "x7_916": {"race": ("r6", "r16", *_FEY)},
    "x7_917": {"race": ("r7", "r6")},
    "x7_939": {"race": _FEY},
    "x7_940": {"race": ("r7", "r5")},
    "x7_974": {"class": ("wizard", "sorcerer")},
    "x7_998": {"race": ("r16",), "class": _DIVINE},
    "x7_999": {"race": ("r16",), "class": _DIVINE},
    "x7_1001": {"race": ("r16",)},
    "x7_1002": {"race": ("r16",), "class": (
        "fighter", "ranger", "rogue", "warlord",
        "battlemind", "paladin", "swordmage", "warden")},
    "x7_1003": {"race": ("r16",), "class": (
        "artificer", "bard", "sorcerer", "swordmage", "warlock", "wizard")},
    "x7_1005": {"race": ("r16",)},
    "x7_1006": {"race": ("r16",)},
    "x7_1017": {"skill": ("diplomacy",)},
}

#: What a theme's page also asks for and no sheet holds, so nobody can check it.
UNSEEN: dict[str, str] = {
    "x7_973": "alignment",
    "x7_974": "alignment",
    "x7_998": "gender",
    "x7_999": "gender",
    "x7_1001": "gender",
}


def lacks(theme: str, race: str, cls: str, skills: list[str]) -> dict[str, tuple[str, ...]]:
    """What this hero is missing for a theme, in the shape of `NEEDS`."""
    has = {"race": {race}, "class": {cls}, "skill": {s.lower() for s in skills}}
    return {what: want for what, want in NEEDS.get(theme, {}).items()
            if not has[what] & set(want)}


#: Themes whose first power works off an ability it names, any one of them. The
#: rest say *highest* or *primary*, or need none. Read off each card by hand.
LEANS: dict[str, tuple[str, ...]] = {
    "x7_859": ("wis", "cha"),
    "x7_868": ("str", "dex"),
    "x7_927": ("int", "wis", "cha"),
    "x7_990": ("cha",),
}

#: Themes whose first power does nothing for a dealt hero here, and why. A
#: player may still pick one.
IDLE: dict[str, str] = {
    "x7_850": "needs an animal minion, which the theme does not hand over here",
    "x7_854": "waits on a monster knowledge check, which a story never asks for",
    "x7_920": "helps while riding, and with a weapon the hero is not dealt",
    "x7_940": "helps while riding, and with a weapon the hero is not dealt",
    "x7_986": "rerolls one skill, and adventures seldom ask for it",
    "x7_988": "needs an item nobody is dealt",
    "x7_989": "helps to look for something outside a fight",
}


#: Themes whose first power starts to pay above level 1: half of 1 is nothing.
FROM: dict[str, int] = {"x7_1008": 2}


def deal_theme(rng: Random, race: str, cls: str, build: Build,
               skills: list[str], level: int = 1) -> str:
    """A theme for a hero nobody chose one for, or `""`. #1740.

    Any this hero may take, that gives something at once, and whose first
    power does not lean on an ability the hero is weak in. #1700.
    """
    strong = {build.primary.value, build.secondary.value}
    fits = [t for t in themes()
            if starts_with(t) and t not in IDLE and level >= FROM.get(t, 1)
            and not lacks(t, race, cls, skills)
            and (t not in LEANS or strong & set(LEANS[t]))]
    return rng.choice(fits) if fits else ""
