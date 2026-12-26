"""A hero who drops outside a fight. #2259.

> *"characters should be able to die out of combat. This should even be a possibility
> (albeit rare) in skill challenges."* -- Camille, 2026-11-20

Nobody is fighting, so everybody standing helps, a round at a time: each may try to
stabilise somebody, the one nearest to death first, and each who is still dying then
throws a death save. Three bad ones is the end, and so is falling past the floor.
A 20 has them on their feet, at 1, and helping: only somebody with no surge comes to this.
"""

from __future__ import annotations

from random import Random
from typing import TYPE_CHECKING

from combat_engine.engine.actions import STABILISE_DC

from . import table as table_mod

if TYPE_CHECKING:  # pragma: no cover - typing only
    from . import Sheet
    from .run import Step
    from .save import Campaign

SAVED_ON, UP_ON, TOO_MANY = 10, 20, 3


def awake(sheet: Sheet) -> bool:
    return sheet.hp is None or sheet.hp > 0


def standing(campaign: Campaign) -> set[int]:
    return {i for i, sheet in enumerate(campaign.party.sheets) if awake(sheet)}


def tend(campaign: Campaign, were_up: set[int], seed: int, made: Step) -> None:
    """See to those of `were_up` who have dropped since, and bury who can't be helped."""
    sheets = campaign.party.sheets
    fell = were_up - standing(campaign)
    if not fell:
        return
    who = {i: campaign.persona(i).name or sheets[i].cls.title() for i in fell}
    for i in sorted(fell):
        made.say(f"{who[i]} drops at {sheets[i].hp} hp, outside a fight.", "scene",
                 f"{who[i]} collapses.")
        sheets[i].stable, sheets[i].failures = False, 0
    dice, board = Random(seed), table_mod.lay(campaign.party, seed=seed)

    def dying() -> list[int]:
        left = [i for i in sorted(fell) if not sheets[i].down and not sheets[i].stable
                and (sheets[i].hp or 0) <= 0 and sheets[i].failures < TOO_MANY]
        return sorted(left, key=lambda i: -sheets[i].failures)

    while dying():
        for one in sorted(standing(campaign)):
            if not (left := dying()):
                break
            got = dice.randint(1, 20) + board.modifier(one, "heal")
            made.say(f"slot {one} Heal {got} against {STABILISE_DC} for {who[left[0]]}.",
                     "note", "")
            sheets[left[0]].stable = got >= STABILISE_DC
        for i in dying():
            roll = dice.randint(1, 20)
            if roll >= UP_ON:
                sheets[i].hp, sheets[i].failures = 1, 0
            elif roll < SAVED_ON:
                sheets[i].failures += 1
            made.say(f"{who[i]} death save {roll}, {sheets[i].failures} failed.", "note", "")
    for i in sorted(fell):
        if sheets[i].failures >= TOO_MANY:
            # What `Sheet.down` reads, and so what `bury` does.
            sheets[i].hp = min(sheets[i].hp or 0, -(sheets[i].max_hp // 2))
        if sheets[i].down:
            made.say(f"{who[i]} is dead.", "scene",
                     f"{who[i]} dies." if not standing(campaign) else
                     f"There is nothing the others can do. {who[i]} dies.")
        elif (sheets[i].hp or 0) > 0:
            made.say(f"{who[i]} is up at 1.", "scene",
                     f"Then {who[i]} opens their eyes, and gets up.")
        else:
            made.say(f"{who[i]} is stable at {sheets[i].hp}.", "scene",
                     f"The others keep {who[i]} alive. They need rest before they can get up.")
    campaign.bury()
