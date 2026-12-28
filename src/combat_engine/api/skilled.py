"""The party's skills, each with whoever is best at it, for the page. #2402.

Camille, 2026-12-27: *"have a list of skills somewhere, with the name of the character with
the best score, and what that score is."*

**All the skills, in one order, whatever a challenge asks for.** Which ones it wants is for
the players to find out, or for the hint to say. One is out only once the party has seen
that it is. #2376.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from combat_engine import chargen
from combat_engine.engine.components import Gear, Powers, Skills
from combat_engine.engine.dsl import get
from combat_engine.engine.skills import SKILLS
from combat_engine.engine.types import Usage
from combat_engine.story import Party, Sheet
from combat_engine.story import challenge as challenge_mod
from combat_engine.story import table as table_mod

#: Why this hero, by slot, can do nothing more with a skill. `""` while they can.
Shut = Callable[[int, str], str]

#: The jobs in a fight, as a party that has nobody for one is told of it.
JOBS = {
    "defender": "nobody to stand in front (a defender)",
    "leader": "nobody to heal the others (a leader)",
    "striker": "nobody who hits one foe very hard (a striker)",
    "controller": "nobody who hits many foes at once (a controller)",
}
AFAR = "nobody who can keep attacking from afar"

TRIED = "Tried it once already."


def _at_ease(_slot: int, _skill: str) -> str:
    return ""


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

    def _laid(self) -> table_mod.Table:
        if self._table is None:
            # A board of its own. Nothing on it is written back to the party.
            self._table = table_mod.lay(self._party)
        return self._table

    def _standing(self) -> list[int]:
        return [i for i, sheet in enumerate(self._party.sheets) if not sheet.down]

    def scores(self, skill: str) -> dict[int, int]:
        """Of those still standing, by slot, the best first."""
        got = {i: self._laid().modifier(i, skill) for i in self._standing()}
        return dict(sorted(got.items(), key=lambda one: -one[1]))

    def untrained(self, skill: str) -> bool:
        """Is nobody still standing trained in it?"""
        table = self._laid()
        has = [table.world.get(table.eids[i], Skills) for i in self._standing()]
        return not any(one and skill in one.trained for one in has)

    def _afar(self, slot: int) -> bool:
        """Can this one attack from a distance every turn, by a weapon or a power?"""
        table = self._laid()
        gear = table.world.get(table.eids[slot], Gear)
        if gear and any(w.ranged or w.thrown for w in gear.weapons):
            return True
        rows = [get(ref) for ref in table.world.need(table.eids[slot], Powers).known
                if not ref.startswith("basic:")]
        return any(row and row.attack and row.usage is Usage.AT_WILL and row.reach
                   and row.reach.kind in ("ranged", "area_burst", "area_wall") for row in rows)

    def lacks(self) -> list[str]:
        """What a fight will miss in this party. Nothing says a party must have it. #2403."""
        if not (standing := self._standing()):
            return []
        jobs = {chargen.CLASSES[self._party.sheets[i].cls].role for i in standing
                if self._party.sheets[i].cls in chargen.CLASSES}
        return [words for job, words in JOBS.items() if job not in jobs] + (
            [] if any(self._afar(i) for i in standing) else [AFAR])

    def told(self, shut: Shut = _at_ease) -> list[dict[str, Any]]:
        """Every skill, everybody's score in it, and who is best of those who still may."""
        rows = []
        for skill in sorted(SKILLS):
            each = [{"slot": i, "who": self._names[i], "bonus": bonus, "why": shut(i, skill)}
                    for i, bonus in self.scores(skill).items()]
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

    def gaps(self) -> list[dict[str, Any]]:
        """As `told`, saying too which of them nobody is trained in. #2403."""
        return [row | {"untrained": self.untrained(row["ref"])} for row in self.told()]


def beside(party: Party, names: Sequence[str], sheet: Sheet, slot: int | None = None,
           ) -> list[dict[str, Any]]:
    """One hero's number in each skill, next to the best of the others. #2403.

    `sheet` would join the party, or stand in `slot` in place of the hero there, who gains
    a level. `up` is how much better the party's best gets by it. The others are asked
    again with the hero among them, since some heroes help those beside them.
    """
    at = len(party.sheets) if slot is None else slot
    sheets = [*party.sheets[:at], sheet, *party.sheets[at + 1:]]
    after = Skilled(replace(party, sheets=sheets),
                    [*names[:at], "this hero", *names[at + 1:]])
    before = Skilled(party, list(names))
    rows = []
    for row in after.gaps():
        others = [one for one in row["each"] if one["slot"] != at]
        was = max(before.scores(row["ref"]).values(), default=None)
        now = max(one["bonus"] for one in row["each"])
        rows.append(row | {
            "you": next(one["bonus"] for one in row["each"] if one["slot"] == at),
            "best": [one for one in others if one["bonus"] == others[0]["bonus"]],
            "up": 0 if was is None else max(0, now - was),
        })
    return rows
