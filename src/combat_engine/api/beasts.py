"""The beast a ranger has, for the page: its numbers, its name, and the feats that want
another kind. #2440."""

from __future__ import annotations

import re

from combat_engine import chargen
from combat_engine.chargen import choices
from combat_engine.content import loader
from combat_engine.db import game
from combat_engine.engine.types import Defense
from combat_engine.story import Sheet

from .hero_gear import feat_gates
from .wire import Wire

#: The question's id on the page.
SLOT = f"beast:{chargen.BEAST_CHOICE}:0"

_SKILLS = re.compile(r"Trained Skills?: ([A-Z][a-z]+(?:, [A-Z][a-z]+)*)")
_DEFENCES = (("Armor", Defense.AC), ("Fortitude", Defense.FORT), ("Reflex", Defense.REF),
             ("Will", Defense.WILL))


def facts(ref: str, level: int) -> str:
    """Its numbers at this level, off its page."""
    block = loader.companion(ref)
    spec = game().execute("SELECT spec FROM companion WHERE ref = ?", (ref,)).fetchone()[0]
    ways = "".join(f", {how} {far}" for how, far in block.modes.items())
    more = (block.scores[block.ability] - 10) // 2
    defences = ", ".join(f"{word} {block.defences[what] + level}" for word, what in _DEFENCES)
    good = found[1] if (found := _SKILLS.search(spec)) else ""
    return (f"{block.hp_base + block.hp_per_level * level} hit points. {defences}. "
            f"Speed {block.speed}{ways}. Attack +{level + block.attack}, "
            f"{block.damage}+{more} damage." + (f" Good at {good}." if good else ""))


def called(ref: str, wire: Wire) -> str:
    """Such as "a wolf". A ref with names off, which has to be told from the others."""
    name = wire.power(ref).split()[-1].lower() if wire.show_names else ref
    return f"{'an' if name[0] in 'aeiou' else 'a'} {name}" if wire.show_names else name


def of(sheet: Sheet, wire: Wire) -> str:
    """Such as "a wolf", "a beast" with names off, or `""` for a hero with none."""
    ref = chargen.beast_of(sheet.character)
    return "" if not ref else called(ref, wire) if wire.show_names else "a beast"


def _asks(node: object) -> bool:
    """Does a feat's gate name a kind of beast?"""
    if isinstance(node, list):
        return any(map(_asks, node))
    if not isinstance(node, dict):
        return False
    return any(key == "companion" or (_asks(chargen.TERM_MEANS.get(str(value)))
                                      if key == "term" else _asks(value))
               for key, value in node.items())


def shut(sheet: Sheet) -> dict[str, tuple[str, ...]]:
    """The feats only this hero's beast closes, and the beasts that would open each."""
    who = sheet.character
    if not chargen.beast_of(who):
        return {}
    held = [*who.powers, *who.feats]
    key = f"option:{chargen.BEAST_CHOICE}:"
    rest = [c for c in sheet.choices if not c.startswith(key)]
    each = {ref: chargen.replace(sheet, choices=[*rest, key + ref]).character
            for ref in chargen.options_for(chargen.BEAST_CHOICE)}
    out = {}
    for ref, node in feat_gates().items():
        if ref in held or not _asks(node) or not choices._written(ref) or chargen.meets(
                node, who, held):
            continue
        if fit := tuple(b for b, other in each.items() if chargen.meets(node, other, held)):
            out[ref] = fit
    return out
