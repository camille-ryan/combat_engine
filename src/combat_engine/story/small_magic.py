"""What magic a hero has when nobody is fighting, for the companion who plays them. #1787.

One line in six a caster companion said was a spell nobody has: they were never told theirs.
Told the names on their cards they used those instead, for things they don't do. So they are
told what each does, in our words, and that there is no other.
"""
from __future__ import annotations

import json
from collections.abc import Iterable

#: The cards that do something away from a fight. By hand, from each card.
DOES = {
    "p1217": "make a noise or a whisper come from a spot nearby",
    "p1225": "make a thing nearby shine",
    "p1227": "move small things with a floating hand",
    "p1930": "do harmless tricks, as sparks, a smell, or lighting a candle",
    "p16273": "send a few words on the wind to a place you know",
    "p16272": "walk on water for a moment",
    "p15853": "have a small spirit of the air carry things or shine",
    "p15854": "open an unlocked door from afar, stir a breeze, or light a torch",
    "p15855": "sense disease, corpses, or a kind of plant or animal close by",
    "p15857": "draw a long vine from the ground to use as a rope",
    "p15890": "turn into a fox, a cat or another small beast",
}
SOURCES = frozenset(("arcane", "divine", "primal", "psionic", "shadow", "elemental"))


def line(powers: Iterable[str]) -> str:
    """For a prompt. Empty for whoever has no spell to fight with and none of these."""
    refs = [*dict.fromkeys(powers)]
    can = [DOES[ref] for ref in refs if ref in DOES]
    if can:
        return ("The only magic you have outside a fight: you can "
                + "; you can ".join(can) + ". Use it only when that would help.")
    return ("Your magic is for fighting. Outside a fight you have none, and do things by hand."
            ) if any(map(_strikes, refs)) else ""


def _strikes(ref: str) -> bool:
    from combat_engine.db import game

    row = game().execute("SELECT kind, keywords FROM power WHERE ref = ?", (ref,)).fetchone()
    return bool(row) and "Attack" in (row[0] or "") and bool(
        SOURCES & {*json.loads(row[1] or "[]")})
