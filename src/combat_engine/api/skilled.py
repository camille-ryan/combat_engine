"""The party's skills, each with whoever is best at it, for the page. #2402.

Camille, 2026-12-27: *"have a list of skills somewhere, with the name of the character with
the best score, and what that score is."*

**All the skills, in one order, whatever a challenge asks for.** Which ones it wants is for
the players to find out, or for the hint to say. One is out only once the party has seen
that it is. #2376.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.engine.skills import SKILLS
from combat_engine.story import Party
from combat_engine.story import challenge as challenge_mod
from combat_engine.story import table as table_mod

#: Why this hero, by slot, can do nothing more with a skill. `""` while they can.
Shut = Callable[[int, str], str]

TRIED = "Tried it once already."


def spent(run: challenge_mod.Running) -> Shut:
    """What the party has used up in this challenge. The limits are the party's, but for a
    skill the page doesn't list, which each hero may try once."""
    def why(slot: int, skill: str) -> str:
        if challenge_mod.shut(run, skill):
            if skill not in run.scene.primary and skill not in run.opened:
                return "It has helped already."
            if (cap := run.scene.cap_for(skill)) and run.won_with.get(skill, 0) >= (
                    cap + run.cap_bonus.get(skill, 0)):
                return "The party has had all it gives here."
            return "It went wrong too often here."
        return TRIED if (slot, skill) in run.unlisted else ""
    return why


class Skilled:
    """One party's scores, by the numbers a roll would use."""

    def __init__(self, party: Party, names: list[str]) -> None:
        self._party, self._names = party, names
        self._table: table_mod.Table | None = None

    def _scores(self, skill: str) -> dict[int, int]:
        """Of those still standing, by slot, the best first."""
        if self._table is None:
            # A board of its own. Nothing on it is written back to the party.
            self._table = table_mod.lay(self._party)
        got = {i: self._table.modifier(i, skill) for i, sheet in enumerate(self._party.sheets)
               if not sheet.down}
        return dict(sorted(got.items(), key=lambda one: -one[1]))

    def told(self, shut: Shut = lambda _slot, _skill: "") -> list[dict[str, Any]]:
        """Every skill, everybody's score in it, and who is best of those who still may."""
        rows = []
        for skill in sorted(SKILLS):
            each = [{"slot": i, "who": self._names[i], "bonus": bonus, "why": shut(i, skill)}
                    for i, bonus in self._scores(skill).items()]
            may = [one for one in each if not one["why"]]
            rows.append({
                "ref": skill, "each": each,
                # More than one when they are as good as each other.
                "best": [one for one in may if one["bonus"] == may[0]["bonus"]],
                "why": "" if may or not each else
                       "Everybody has tried it once." if each[0]["why"] == TRIED
                       else each[0]["why"],
            })
        return rows
