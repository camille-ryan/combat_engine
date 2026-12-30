"""Which picks on the hero page go well with the rest of the party. #1782.

> yeah sounds good
> -- Camille, 28 Dec, to a highlight in the hero maker

`chargen/tricks.py` knows which cards make a pair. Here they get their words.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence

from combat_engine.chargen.tricks import TRICKS, pair
from combat_engine.engine.components import Gear
from combat_engine.story import Party

from . import dto
from .wire import Wire

#: The shelf that holds only these.
SHELF = "Goes well together"


def hands(gear: Gear) -> frozenset[str]:
    """What sorts of thing this hero fights with."""
    return frozenset({w.group for w in gear.weapons if w.group}
                     | {"two-handed" for w in gear.weapons if w.hands == "two-handed"}
                     | ({"shield"} if gear.shield else set()))


def friends(party: Party, names: Sequence[str], place: int | None = None
            ) -> list[tuple[str, list[str]]]:
    """Everybody else in the party, and what they have."""
    called = [*names, *[""] * len(party.sheets)]
    return [(called[i] or f"your {s.cls}", [*s.powers, *s.feats])
            for i, s in enumerate(party.sheets) if i != place and not s.down]


def _whose(name: str) -> str:
    return "Your" if not name else f"{name[0].upper()}{name[1:]}'s"


def light(options: Iterable[dto.HeroOptionDTO], own: list[str],
          others: list[tuple[str, list[str]]], held: Collection[str], wire: Wire) -> None:
    """Mark every option that makes a pair with something this hero or a friend has."""
    for option in options:
        if option.why or option.closed or option.ref[:1] not in "pf":
            continue
        # One line to a trick, a friend's first: that is the one a player can't see here.
        lines: dict[tuple[str, bool], list[tuple[str, str]]] = {}
        for name, refs in (*others, ("", own)):
            for ref in dict.fromkeys(refs):
                if ref != option.ref and (
                        found := pair(option.ref, ref, not name, held)) is not None:
                    lines.setdefault(found, []).append((name, ref))
        for (trick, gains), whom in lines.items():
            this, that = TRICKS[trick].sets, TRICKS[trick].gains
            if gains:
                this, that = that, this
            name, ref = whom[0]
            more = f" {len(whom) - 1} more" if whom[1:] else ""
            more = more and f" So {'does' if len(whom) == 2 else 'do'}{more}."
            option.combos.append(
                f"This {this}. {_whose(name)} {wire.power(ref)} {that}.{more}")
        first = next(iter(lines.values()), [])
        if first:
            option.shelves.append(SHELF)
            mine = "your gear" if first[0][1][:1] == "i" else "your picks"
            option.combo = f"Works with {first[0][0] or mine}"
