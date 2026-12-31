"""What a feat's own card lets its taker choose. #2443, #2448.

One entry here for each choice. The maker asks it once, the sheet keeps the answer as
`option:<key>:<value>`, and the row reads it back with `c.chosen_option(<key>)`.
**None is drawn for a hero nobody asked**: with no answer kept, the row does what it
did before anybody could be asked.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from combat_engine.engine.components import Weapon

    from . import Build, Character, ClassLine

#: A list to pick from, the usual one first.
Offer = Callable[["Character", "Build"], list[str]]

#: The feat that teaches a kind of implement.
NEW_KIND = "f1115"
#: The feat that adds a second of a race's "choose one".
NEW_GIFT = "f604"
_DAGGER = "w3594"
#: The kinds that are weapons too, as the class pages say them.
WEAPON_KINDS = ("dagger", "light blade", "heavy blade")


@dataclass(frozen=True)
class Pick:
    ask: str
    offer: Offer
    #: The feat, where the key is not one: a card's second choice.
    of: str = ""
    #: What is on the list and shut, and why.
    refused: Offer | None = None
    why: str = ""


def kinds_of(arm: Weapon | None) -> frozenset[str]:
    """The kinds of implement this thing is, as a card would say them."""
    from . import SUPERIOR_BASE

    if arm is None:
        return frozenset()
    if arm.group == "implement":
        return frozenset({SUPERIOR_BASE.get(arm.ref, arm.ref)})
    return frozenset({"w:staff" if arm.group == "staff" else arm.group,
                      *(["dagger"] if arm.ref == _DAGGER else [])})


@cache
def class_kinds(cls: str) -> tuple[str, ...]:
    """The kinds of implement on a class's own page, in the page's order."""
    from combat_engine.db import game

    from . import IMPLEMENTS

    row = game().execute(
        "SELECT implements FROM class WHERE lower(name) = ?", (cls,)).fetchone()
    printed = (row["implements"] or "").lower() if row is not None else ""
    words = {**{ref: ref.removeprefix("w:").replace("-", " ") for ref in IMPLEMENTS},
             **{kind: kind for kind in WEAPON_KINDS}}
    return tuple(sorted((k for k, word in words.items() if word in printed),
                        key=lambda k: printed.index(words[k])))


def taught_kind(records: Iterable[str]) -> str:
    """The kind of implement a hero said `NEW_KIND` teaches."""
    mine = f"option:{NEW_KIND}:"
    return next((r.removeprefix(mine) for r in sorted(records) if r.startswith(mine)), "")


def teachers(feats: Iterable[str], records: Iterable[str]) -> list[str]:
    """The feats as `proficiency` reads them, each with what it was taken for."""
    kind = taught_kind(records)
    return [f for ref in feats
            for f in ([kind] if ref == NEW_KIND and kind else [ref])]


def my_kinds(who: Character, build: Build) -> list[str]:
    """Every kind of implement a hero may use, the one in hand first."""
    from . import IMPLEMENTS, proficiency, specialised_arms, starting_arms

    records = who.choices_pinned
    held = [k for w in specialised_arms(
                starting_arms(who.line, build, who.race, who.arms), records)
            if w.group == "implement" or w.as_implement
            for k in sorted(kinds_of(w)) if k != "dagger" or "dagger" in class_kinds(who.cls)]
    learned = [w.ref for w in proficiency(teachers(who.feats, records))
               if w.ref in IMPLEMENTS]
    kind = taught_kind(records) if NEW_KIND in who.feats else ""
    first = [k for k in [held_kind(records)] if k and (k == kind or NEW_KIND in who.feats)]
    return list(dict.fromkeys(
        [*first, *held, *class_kinds(who.cls), *learned, *([kind] if kind else [])]))


def _arcane() -> list[str]:
    from . import CLASSES, power_source

    return list(dict.fromkeys(k for cls in sorted(CLASSES) if power_source(cls) == "arcane"
                              for k in class_kinds(cls)))


def _without(who: Character) -> Character:
    """The hero as they were before `NEW_KIND`."""
    return replace(who, feats=[f for f in who.feats if f != NEW_KIND])


def _new_kinds(who: Character, build: Build) -> list[str]:
    known = my_kinds(_without(who), build)
    found = [k for k in _arcane() if k not in known
             and (k.startswith("w:") or blade_for(who.line, build, who.race, k))]
    # The one it taught when nobody was asked.
    return sorted(found, key=lambda k: k != "w:wand")


def _known_kinds(who: Character, build: Build) -> list[str]:
    known = my_kinds(_without(who), build)
    return [k for k in _arcane() if k in known] if _new_kinds(who, build) else []


def blade_for(line: ClassLine, build: Build, race: str, kind: str) -> Weapon | None:
    """The weapon a hero would cast through, of a kind that is a weapon."""
    from . import _bought_weapons, trained_arms

    def hurts(arm: Weapon) -> float:
        dice = re.fullmatch(r"(\d+)d(\d+)", arm.damage)
        return arm.proficiency + (int(dice[1]) * (int(dice[2]) + 1) / 2 if dice else 0)

    fits = [w for w in trained_arms(line, build, race)
            if kind in kinds_of(w) and w.ranged is None and w.ref in _bought_weapons()
            and "two-handed" not in w.properties]
    return min(fits, key=lambda w: (-hurts(w), w.ref), default=None)


def held_kind(records: Iterable[str]) -> str:
    """The kind of implement a player wants in hand."""
    from . import IMPLEMENTS

    held = (r.removeprefix("hold:") for r in sorted(records) if r.startswith("hold:"))
    return next((k for k in held if k in IMPLEMENTS or k in WEAPON_KINDS), "")


def recast(line: ClassLine, build: Build, race: str, carried: list[Weapon],
           records: Iterable[str]) -> tuple[ClassLine, list[Weapon], list[Weapon]]:
    """The class line, what is in hand and what goes on the belt, once a feat has taught
    a kind of implement or was taken for one. Only a `hold:` puts another in hand, so a
    kind learnt later leaves the magic one there."""
    from . import IMPLEMENTS, cast_through

    records = tuple(records)
    kind = held_kind(records)
    if casts := {taught_kind(records), kind} & set(WEAPON_KINDS):
        line = replace(line, casts_through=line.casts_through | casts)
        carried = cast_through(line, carried)
    if not kind:
        return line, carried, []
    arm = (IMPLEMENTS.get(kind)
           or next((w for w in carried if kind in kinds_of(w)), None)
           or blade_for(line, build, race, kind))
    if arm is None or any(w.ref == arm.ref and w.group == "implement" for w in carried):
        return line, carried, []
    old = [w for w in carried if w.group == "implement"]
    rest = [w for w in carried if w.group != "implement"]
    new = [] if any(w.ref == arm.ref for w in rest) else [replace(arm)]
    return line, cast_through(line, [*rest, *new]), old


def _groups(who: Character, build: Build) -> list[str]:
    """The weapon groups a hero can use, the one in hand first."""
    from . import starting_arms, trained_arms

    held = starting_arms(who.line, build, who.race, who.arms)
    return list(dict.fromkeys(
        w.group for w in [*held, *sorted(trained_arms(who.line, build, who.race),
                                         key=lambda w: w.group)]
        if w.group and w.group != "implement"))


def _asked(who: Character, feat: str) -> list[tuple[str, list[str]]]:
    """What a feat's own row would ask this hero with no answer kept, by key. The row is
    played on an empty board, so the list is always the one it takes from."""
    from combat_engine.engine import Bus, Cast, Grid, Rng, World
    from combat_engine.engine.dsl import REGISTRY

    from . import spawn

    found: list[tuple[str, list[str]]] = []

    class Probe(Cast):
        def pick(self, options, prompt="", *, nth=1, ask=True,  # noqa: ANN001, ANN202
                 usual=None, also=()):  # noqa: ANN001
            key = feat if nth == 1 else f"{feat}.{nth}"
            if options and self.chosen_option(key) is None:
                offer = [*sorted(options, key=lambda o: o != usual), *also]
                found.append((key, [str(getattr(o, "value", o)) for o in offer]))
                return offer[0]
            return super().pick(options, prompt, nth=nth, ask=ask, usual=usual, also=also)

    world = World(bus=Bus(), grid=Grid(8, 8), rng=Rng(0))
    me = spawn(world, who, (4, 4))
    REGISTRY[feat].body(Probe(world=world, me=me, ref=feat))
    return found


def row_asks(who: Character, feat: str, asked: Iterable[str]) -> tuple[str, str, list[str]] | None:
    """The next question a feat's row has for its taker: key, prompt, list."""
    from combat_engine.engine.dsl import REGISTRY

    row = REGISTRY.get(feat)
    if row is None or not row.asks:
        return None
    for key, offer in _asked(who, feat):
        if key not in asked:
            return key, row.asks[int(key.partition(".")[2] or 1) - 1], offer
    return None


def _more_gifts(who: Character, build: Build) -> list[str]:
    """The ones a race has its people choose from, less what this hero shows already."""
    from . import RACES

    line = RACES.get(who.race)
    held = {r.split(":", 2)[2] for r in who.choices_pinned if r.startswith("manifest:")}
    return [leg for leg in line.fork if leg not in held] if line else []


PICKS: dict[str, Pick] = {
    NEW_GIFT: Pick("Which one do you learn to show as well?", _more_gifts),
    "f233": Pick("Which kind of weapon do you hit harder with?", _groups),
    "f1032": Pick("Which kind of weapon do you hit better with?", _groups),
    "f734": Pick("Which kind of implement do you hit better with?", my_kinds),
    NEW_KIND: Pick("Which kind of implement do you learn to use?", _new_kinds,
                   refused=_known_kinds, why="You can use this kind already."),
    "f2785": Pick("Which kind of implement do you hit better with?", my_kinds),
    "f2785.2": Pick("Which kind of weapon do you hit better with?", _groups, of="f2785"),
    "f3142": Pick("Which kind of implement do you hit harder with?", my_kinds),
}


#: The choices that are a kind of implement. A new hero holds the one they chose.
HELD = (NEW_KIND, "f734", "f2785", "f3142")


def taken_for(record: str, feats: Iterable[str]) -> bool:
    """Is this record what one of these feats was taken for?"""
    from combat_engine.engine.dsl import REGISTRY

    feat = record.partition(":")[2].partition(":")[0].partition(".")[0]
    return record.startswith("option:f") and feat in feats and (
        feat in PICKS or bool((row := REGISTRY.get(feat)) and row.asks))


def picks_of(feat: str) -> list[str]:
    """The keys of what a feat asks, in the order it asks them."""
    return [key for key, pick in PICKS.items() if (pick.of or key) == feat]
