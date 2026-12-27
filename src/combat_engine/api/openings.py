"""Which skills a challenge is still open to, for the page. #2376.

Camille, 2026-12-27: *"can each character only use each skill once? or the party can only
use it once?"* The limit is the party's, and the page is where that can be seen.
"""

from __future__ import annotations

from typing import Any

from combat_engine.story import Party
from combat_engine.story import challenge as challenge_mod
from combat_engine.story import table as table_mod


class Openings:
    """One challenge's skills, told again after each check."""

    def __init__(self, party: Party, names: list[str]) -> None:
        self._party, self._names = party, names
        self._table: table_mod.Table | None = None

    def _best(self, skill: str) -> dict[str, Any] | None:
        """Who is best at it, of those still standing. A tie names each."""
        if self._table is None:
            # A board of its own. Nothing on it is written back to the party.
            self._table = table_mod.lay(self._party)
        good = {i: self._table.modifier(i, skill) for i, sheet in enumerate(self._party.sheets)
                if not sheet.down}
        if not good:
            return None
        top = max(good.values())
        return {"who": [self._names[i] for i, n in good.items() if n == top], "bonus": top}

    def told(self, run: challenge_mod.Running) -> list[dict[str, Any]]:
        """Each skill the page lists or a check has opened, in the page's order.

        **What another skill would open is not here before it does**, nor is it hinted at.
        """
        scene = run.scene
        shown = []
        for skill in dict.fromkeys((*scene.primary, *sorted(run.opened), *scene.secondary)):
            counts = skill in scene.primary or skill in run.opened
            cap = scene.cap_for(skill) if counts else 0
            left = max(0, cap + run.cap_bonus.get(skill, 0) - run.won_with.get(skill, 0))
            shut = challenge_mod.shut(run, skill)
            shown.append({
                "ref": skill,
                "state": "used" if shut else "open" if counts else "helps",
                # How many more times it counts. 0 is no limit, or nothing left.
                "left": left if cap and not shut else 0,
                # Why it is used up: it `won` all it may, `missed` too often, or `helped`.
                "why": "" if not shut else "helped" if not counts
                       else "won" if cap and not left else "missed",
                "together": bool(counts and scene.group_of(skill)),
                "what": scene.trying(skill).what,
                "best": self._best(skill),
            })
        return shown
