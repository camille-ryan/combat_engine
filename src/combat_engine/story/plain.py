"""Our own words for things the engine knows only by ref. #1945.

**Never a printed name.** These are what a player reads on a machine with no
`localization/`, so every word here is a common noun or a number.
"""

from __future__ import annotations

from combat_engine.db import game

#: What sort of thing an item is, by `item.category`.
ITEMS = {
    "Weapon": "a magic weapon",
    "Armor": "a suit of magic armor",
    "Implement": "a magic tool for casting spells",
    "Arms": "something magic to wear on the arms",
    "Neck": "something magic to wear at the neck",
    "Head": "something magic to wear on the head",
    "Hands": "something magic to wear on the hands",
    "Feet": "something magic to wear on the feet",
    "Waist": "something magic to wear at the waist",
    "Consumable": "a magic item that works once",
    "Alchemical Item": "an alchemist's mixture that works once",
    "Wondrous": "a strange magic object",
    "Equipment": "a piece of gear",
    "Ammunition": "some magic ammunition",
    "Ring": "a magic ring",
    "Mount": "an animal to ride",
    "Companion": "an animal to travel with",
    "Familiar": "a small magic creature to travel with",
    "ritual": "a scroll with a ritual on it",
}


#: What a creature does in a fight, where the printed word is not an
#: everyday one for a person.
ROLES = {"artillery": "shooter", "brute": "bruiser", "controller": "caster",
         "minion": "underling"}


def item(ref: str) -> str:
    """What sort of thing this item is."""
    row = game().execute(
        "SELECT category FROM item WHERE ref = ? UNION ALL "
        "SELECT 'ritual' FROM ritual WHERE ref = ?", (ref, ref)).fetchone()
    return ITEMS.get(row[0] if row else "", "an item")


def foe(ref: str) -> str:
    """A creature nobody has a name for, by level and what it does."""
    row = game().execute(
        "SELECT level, role FROM monster WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        return "a creature"
    return f"a level {row[0]} {ROLES.get(row[1], row[1]) or 'creature'}"


def words(slug: str) -> str:
    """An id a module wrote, as words: `find-the-miller`."""
    return slug.replace("-", " ").replace("_", " ").strip()


def some(count: int, one: str, many: str = "") -> str:
    """`1 surge`, `2 surges`."""
    return f"{count} {one if count == 1 else many or one + 's'}"


def listed(things: list[str]) -> str:
    """`cold, heat and high altitude`."""
    if len(things) < 2:
        return "".join(things)
    return f"{', '.join(things[:-1])} and {things[-1]}"
