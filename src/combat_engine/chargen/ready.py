"""What a hero has ready for the day: a mage's spells, an executioner's vials.

Chosen after each night's sleep. A hero keeps every spell and recipe learned
(`option:<slot>:<ref>`); this is which of them is ready, `ready:<slot>:<ref>`,
one for each slot. #2108, #2111.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import product
from random import Random
from typing import Protocol

from . import book_ready, brewed, power_level

#: The rungs of a mage that put two spells in the book, one of them ready.
MAGE_BOOK = tuple(f"cf:wizard-mage-f{n}" for n in (9, 10, *range(13, 20)))
#: Where every recipe an executioner knows is written, whichever rung taught it.
RECIPES = "cf:assassin-executioner-f3"


class Holder(Protocol):
    powers: list[str]
    feats: list[str]
    choices: list[str]


@dataclass(frozen=True)
class Ready:
    """One slot, what it may hold, and what it holds today."""

    slot: str
    kind: str
    options: tuple[str, ...]
    now: str


def _wrote(records: Iterable[str], slot: str) -> list[str]:
    start = f"option:{slot}:"
    return sorted(r[len(start):] for r in records if r.startswith(start))


def _said(records: set[str], slot: str, options: list[str]) -> str:
    return next((r for r in options if f"ready:{slot}:{r}" in records), options[0])


def slots(sheet: Holder, records: Iterable[str]) -> list[Ready]:
    records = set(records)
    out = [Ready(slot, "spell", tuple(both), _said(records, slot, both))
           for slot in MAGE_BOOK if (both := _wrote(records, slot))]
    # A bladesinger never has two of one level ready, so a slot offers what the
    # other slots leave free.
    book = book_ready(records)
    for slot, now in book.items():
        taken = {power_level(r) for at, r in book.items() if at != slot}
        free = [r for r in _wrote(records, slot) if power_level(r) not in taken]
        out.append(Ready(slot, "spell", tuple(free), now))
    if knows := _wrote(records, RECIPES):
        vials = brewed({*sheet.powers, *sheet.feats}, records)
        out += [Ready(slot, "poison", tuple(knows), now) for slot, now in vials.items()]
    return out


def may_ready(sheet: Holder) -> list[Ready]:
    """What this hero chooses after a night's sleep: the slots with two or more to pick from."""
    return [one for one in slots(sheet, sheet.choices) if len(one.options) > 1]


def make_ready(sheet: Holder, picks: Mapping[str, str]) -> None:
    """Have these ready, by slot. A slot not named keeps what it has.

    `ValueError`, and nothing changed, for a slot or a spell the hero hasn't got,
    or for two of one level where the page forbids it.
    """
    there = {one.slot: one for one in slots(sheet, sheet.choices)}
    for slot, ref in picks.items():
        if slot not in there or ref not in _wrote(
                sheet.choices, RECIPES if there[slot].kind == "poison" else slot):
            raise ValueError(f"{ref} can't be made ready in {slot}")
    kept = [r for r in sheet.choices if not any(r.startswith(f"ready:{slot}:") for slot in picks)]
    kept += [f"ready:{slot}:{ref}" for slot, ref in picks.items()]
    now = {one.slot: one.now for one in slots(sheet, kept)}
    if any(now.get(slot) != ref for slot, ref in picks.items()):
        raise ValueError("two of one level can't be ready on the same day")
    sheet.choices[:] = sorted(kept)


def draw_ready(sheet: Holder, rng: Random) -> None:
    """A fresh day's choice for whoever nobody asks: a companion, a hero the computer
    plays. #2581.

    The slots are drawn together: a bladesinger's could each hold what the other needs, and
    then neither could be changed alone.
    """
    knows = {one.slot: _wrote(sheet.choices, RECIPES if one.kind == "poison" else one.slot)
             for one in slots(sheet, sheet.choices)}
    days = list(product(*knows.values()))
    rng.shuffle(days)
    for day in days:
        try:
            return make_ready(sheet, dict(zip(knows, day, strict=True)))
        except ValueError:
            continue    # two of one level
