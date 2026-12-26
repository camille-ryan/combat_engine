"""Bringing a dead hero back with the ritual `x0_27`. #2201.

> *"I think by defualt, it ends unless someone living in your party has the raise
> dead ritual and the money for it."* -- Camille, 2026-12-25, #2198

The card: 500 gp, eight hours, dead 30 days at most, and -1 to attack rolls,
skill checks, saving throws and ability checks until three milestones. A scroll
serves anybody, whatever the ritual's level, and is used up. No hero can learn a
ritual yet, so a scroll is the one way there is.

`Campaign.dead` holds who waits. Only between scenes, and nothing here saves.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from combat_engine.db import game

if TYPE_CHECKING:  # pragma: no cover - typing only
    from . import Sheet
    from .module import Module
    from .save import Campaign, Persona

RITUAL = "x0_27"
#: Days, and one long rest is one.
TOO_LONG = 30
#: Milestones the -1 lasts.
WEAK_FOR = 3
#: What it is taken off, as `Mods` spells it.
WEAK_AT = ("attack", "skill", "ability_check", "save")


@dataclass
class Dead:
    """A hero who is dead for good, and all it takes to have them back."""

    sheet: Sheet
    who: Persona
    name: str
    control: str
    #: Where in the party they stood, and their place in the marching order.
    slot: int
    place: list = field(default_factory=list)
    #: `Campaign.rests` when they died.
    night: int = 0
    #: The player was asked and said no, so nobody asks again.
    left: bool = False


def price() -> int:
    row = game().execute(
        "SELECT component FROM ritual WHERE ref = ?", (RITUAL,)).fetchone()
    return int(row["component"].split()[0].replace(",", ""))


def weak(name: str) -> str:
    """What it leaves them with, for a player to read."""
    return (f"{name} will be weak at first: 1 less on every roll to attack, to save or "
            f"to use a skill, until the party has reached {WEAK_FOR} milestones.")


def _packs(campaign: Campaign) -> list[Sheet]:
    """Whose purse and pack the party can reach: the living first, and then the
    dead, whose bodies they carry."""
    return [*(s for s in campaign.party.sheets if not s.down),
            *(d.sheet for d in campaign.dead)]


def _scroll(campaign: Campaign) -> Sheet | None:
    return next((s for s in _packs(campaign) if s.carried.get(RITUAL, 0)), None)


def _by(campaign: Campaign) -> str:
    """Who would do it: the living hero with the scroll, or the first alive."""
    alive = [i for i, s in enumerate(campaign.party.sheets) if not s.down]
    has = [i for i in alive if campaign.party.sheets[i].carried.get(RITUAL, 0)]
    return campaign.persona((has or alive)[0]).name if alive else ""


def at_blows(campaign: Campaign, module: Module) -> str:
    """A talk has just turned into its fight, so there is no time for anything. #2254."""
    here = next((module.scenes[s] for s in reversed(campaign.visited)
                 if s in module.scenes), None)
    if here is not None and here.attack and campaign.scene == here.on_failure:
        return "Not now. The talk is over, and the fight is about to start."
    return ""


def missing(campaign: Campaign, one: Dead) -> str:
    """Why they cannot be brought back now, for a player to read. `""` if they can."""
    if all(s.down for s in campaign.party.sheets):
        return "There is nobody left to do it."
    if campaign.rests - one.night > TOO_LONG:
        return f"{one.name} has been dead for too long."
    if _scroll(campaign) is None:
        return f"Nobody in the party has a ritual that could bring {one.name} back."
    purse = sum(s.coins for s in _packs(campaign))
    if purse < price():
        return (f"Bringing {one.name} back costs {price()} gold, and the party "
                f"has {purse}.")
    return ""


def offers(campaign: Campaign, module: Module | None = None) -> list[dict]:
    """Everybody who waits, for a page. `at` is the number `bring_back` takes, and
    `ask` is whether the player should be asked now. With the adventure, it also
    says when a fight is about to start."""
    out, now = [], at_blows(campaign, module) if module else ""
    for at, one in enumerate(campaign.dead):
        lacks = now or missing(campaign, one)
        out.append({
            "at": at, "name": one.name, "control": one.control,
            "by": _by(campaign),
            "price": price(),
            "purse": sum(s.coins for s in _packs(campaign)),
            "takes": "It takes a night, and uses up the scroll.",
            "penalty": weak(one.name),
            "missing": lacks, "ask": not lacks and not one.left,
        })
    return out


def leave(campaign: Campaign, at: int) -> None:
    """The player says no. They may still change their mind; nobody asks again."""
    campaign.dead[at].left = True


def pay(campaign: Campaign, cost: int) -> None:
    """Out of every purse, as evenly as they can."""
    purses = sorted(_packs(campaign), key=lambda s: s.coins)
    for n, sheet in enumerate(purses):
        part = min(sheet.coins, -(-cost // (len(purses) - n)))
        sheet.coins -= part
        cost -= part


def back_in(campaign: Campaign, at: int) -> int:
    """Pay, use up the scroll and put them back where they stood. Their slot."""
    from . import Party

    one = campaign.dead[at]
    if why := missing(campaign, one):
        raise ValueError(why)
    holder = _scroll(campaign)
    assert holder is not None
    pay(campaign, price())
    carried = holder.carried
    carried[RITUAL] -= 1
    if not carried[RITUAL]:
        del carried[RITUAL]
    del campaign.dead[at]
    sheets = campaign.party.sheets
    # Lists that run beside `sheets` by index and may be short of it.
    for n in range(len(campaign.personas), len(sheets)):
        campaign.personas.append(campaign.persona(n))
    for n in range(len(campaign.control), len(sheets)):
        campaign.control.append(campaign.controls(n))
    slot = min(one.slot, len(sheets))
    if one.place and len(campaign.formation) >= slot:
        campaign.formation.insert(slot, one.place[0])
    sheets.insert(slot, one.sheet)
    campaign.personas.insert(slot, one.who)
    campaign.control.insert(slot, one.control)
    Party(sheets=[one.sheet]).rest(extended=True)
    one.sheet.weak = WEAK_FOR
    return slot
