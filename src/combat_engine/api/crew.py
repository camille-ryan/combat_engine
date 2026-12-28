"""Keeping a story's heroes as a group, to play them again in another one. #2446.

Camille: *"save the current crew as a party so I can use them again in the future without
remaking them all"*. As they were made, or as they are now.

**As they were made is noted when they join**, since a level gained can't be taken back out
of a sheet. A story from before that has no note, and its heroes keep the level they have.
"""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from combat_engine.story import Party, Sheet, away, xp
from combat_engine.story import save as saves

from . import looks

if TYPE_CHECKING:
    from .story import Story

LONGEST = 40
#: What makes a hero who they are. The rest of a sheet is what happened to them.
_BORN = ("cls", "level", "build", "chassis", "race", "feats", "skills", "arms", "race_up",
         "languages", "rises", "looks", "background", "theme", "worships", "race2",
         "race2_power", "scores", "powers", "choices", "consumables", "kit")


class Taken(ValueError):
    """There is a group of that name already."""


def joined(story: Story) -> None:
    """Note whoever is new, as they were made. One who has fought is not new."""
    if story.gathering:
        return  # who comes along is not settled
    known = {one["who"]["name"] for one in story.made}
    for slot, sheet in enumerate(story.campaign.party.sheets):
        who = story.campaign.persona(slot)
        if who.name not in known and sheet.hp is None:
            story.made.append({"who": asdict(who), "sheet": deepcopy(asdict(sheet))})


def people(story: Story) -> list[dict[str, Any]]:
    """Everybody who could go in, and how each is known: here, dead, or gone."""
    from .story import what  # which imports this module

    campaign = story.campaign
    made = {one["who"]["name"]: one["sheet"] for one in story.made}
    held = {c["name"] for c in away.held(campaign)}
    out = []
    for slot, sheet in enumerate(campaign.party.sheets):
        name = campaign.persona(slot).name
        out.append({"name": name, "what": what(sheet), "now": 0 if sheet.down else sheet.level,
                    "made": made.pop(name, {"level": sheet.level})["level"],
                    "where": "dead" if sheet.down else ""})
    return out + [{"name": name, "what": what(saves._sheet(raw)), "now": 0, "made": raw["level"],
                   "where": "a prisoner" if name in held else "no longer with you"}
                  for name, raw in made.items()]


def _fresh(sheet: Sheet) -> Sheet:
    """A hero with no note: unhurt, with nothing found or earned."""
    born = {name: deepcopy(getattr(sheet, name)) for name in _BORN}
    return Sheet(**born, xp=xp.at(sheet.level))


def _rested(sheet: Sheet) -> Sheet:
    """As they are now, after a night. What a dealer has of theirs stays in the story,
    and so does a spirit, which no player has been told of."""
    now = deepcopy(sheet)
    now.gripped, now.consigned = "", []
    Party(sheets=[now]).rest(extended=True)
    return now


def keep(story: Story, name: str, *, now: bool, who: Sequence[str], over: bool = False) -> str:
    """Save them under this name. `Taken` when it is in use, unless `over` says to."""
    name = " ".join(name.split())
    if not name or len(name) > LONGEST or name[0] == "." or set(name) & set("/\\"):
        raise ValueError(f"Give the group a name of up to {LONGEST} letters, without a slash.")
    campaign = story.campaign
    here = {campaign.persona(i).name: (sheet, campaign.persona(i))
            for i, sheet in enumerate(campaign.party.sheets)}
    noted = {one["who"]["name"]: one for one in story.made}
    party, personas = Party(), []
    for one in dict.fromkeys(who):
        if now:
            if one not in here or here[one][0].down:
                raise ValueError(f"{one} can only go in as they were made.")
            party.sheets.append(_rested(here[one][0]))
            personas.append(here[one][1])
        elif one in noted:
            party.sheets.append(saves._sheet(deepcopy(noted[one]["sheet"])))
            personas.append(saves.Persona(**noted[one]["who"]))
        elif one in here:
            party.sheets.append(_fresh(here[one][0]))
            personas.append(here[one][1])
        else:
            raise ValueError(f"Nobody called {one} is in this story.")
        if one in here:
            # When their powers ask is the player's taste, and nothing that befell them.
            party.sheets[-1].habits = deepcopy(here[one][0].habits)
    if not personas:
        raise ValueError("Pick at least one hero.")
    with looks.WRITING:
        if saves.party_path(name).exists() and not over:
            raise Taken(f"There is a group called {name} already.")
        saves.save_party(party, name, personas)
    return name
