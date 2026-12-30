"""What a number in the log is made of, in words: the engine's `Share`s, a line each. #2383."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from combat_engine.engine import Event
from combat_engine.engine.events import AttackRolled, DamageApplied
from combat_engine.engine.made import Share

from . import dto
from .wire import Wire

_ABILITY = {"str": "Strength", "con": "Constitution", "dex": "Dexterity",
            "int": "Intelligence", "wis": "Wisdom", "cha": "Charisma"}
#: The engine's word for a part, as a player reads it. One not here is shown as it is.
_WORD = {
    "advantage": "combat advantage",
    "changed": "changed afterwards",
    "condition": "the attacker's condition",
    "grip": "held in two hands",
    "half": "halved",
    "mark": "marked by somebody else",
    "miss": "takes nothing from a miss",
    "range": "long range",
    "unseen": "can't see the target",
    "water": "under water",
    "zone": "what it was aimed through",
}
#: What stands after the name of whatever gave the part.
_AFTER = {"magic": "magic", "proficiency": "proficiency", "crit": "critical hit",
          "ongoing": "ongoing"}


@dataclass(frozen=True)
class Number:
    """One number in a line, by the words before it, and the events it sums up."""

    before: str
    shown: str
    events: tuple[Event, ...]


def _says(wire: Wire, one: Share, of: str) -> str:
    """One part of an attack or of damage, whichever `of` says."""
    name = wire.power(one.ref) if one.ref and one.what != "ability" else ""
    if one.what == "ability":
        said = _ABILITY.get(one.ref, one.ref or "ability")
    elif one.what in ("die", "dice"):
        said = one.dice
        if len(one.faces) > 1:
            said += f", rolled {' and '.join(map(str, one.faces))}"
    elif one.what == "crit" and not one.ref:
        said = f"{one.dice} at its highest, critical hit".strip()
    elif one.what == "flat" and not one.ref:
        said = f"{of} bonus"
    elif one.what == "turned":
        said = "turned into another kind" if one.amount < 0 else "turned"
    else:
        said = ", ".join(filter(None, (name, one.dice, _AFTER.get(one.what, "")))) or (
            _WORD.get(one.what, one.what))
        if name and one.what in _WORD:
            said = f"{name}, {_WORD[one.what]}"
    kinds = " and ".join(t.value for t in one.dtypes)
    return f"{said} ({kinds})" if kinds else said


def because(wire: Wire, each: list[list[Share]]) -> str:
    """What the situation does to the odds, where it does it against every target. A
    hero's own feats and lasting bonuses have a ref, and are left out."""
    same = [s for s in (each[0] if each else [])
            if s.amount and not s.ref and all(s in other for other in each)]
    return ", ".join(f"{s.amount:+d} {_says(wire, s, 'attack')}" for s in same)


def _sum(wire: Wire, event: Event) -> dto.SumDTO | None:
    if isinstance(event, AttackRolled):
        of, head = "attack", f"{event.total} vs {event.vs.value.upper()} {event.defence}"
    elif isinstance(event, DamageApplied):
        of, head = "damage", f"{event.amount} damage"
    else:
        return None
    parts = [dto.PartDTO(amount=f"{s.amount:+d}", says=_says(wire, s, of)) for s in event.made]
    # The parts make up what landed, and temporary hit points took some of it.
    if parts and (soaked := getattr(event, "absorbed", 0)):
        parts.append(dto.PartDTO(amount=f"{-soaked:+d}", says="off temporary hit points"))
    return dto.SumDTO(head=head, parts=parts) if parts else None


def bits(wire: Wire, text: str, numbers: Iterable[Number]) -> list[dto.BitDTO]:
    """The line cut at each number that can say what it is made of. Empty when none can."""
    found: dict[int, tuple[int, list[dto.SumDTO]]] = {}
    for one in numbers:
        sums = [s for s in (_sum(wire, e) for e in one.events) if s is not None]
        look = re.compile(rf"(?:^|, ){re.escape(one.before)}({re.escape(one.shown)})(?!\d)")
        # Two blows can read the same. The next one is the next number.
        hit = next((m for m in look.finditer(text) if m.start(1) not in found), None)
        if sums and hit is not None:
            found[hit.start(1)] = (hit.end(1), sums)
    out, at = [], 0
    for start, (end, sums) in sorted(found.items()):
        out += [dto.BitDTO(text=text[at:start]), dto.BitDTO(text=text[start:end], sums=sums)]
        at = end
    return [b for b in (*out, dto.BitDTO(text=text[at:])) if b.text] if out else []
