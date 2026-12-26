"""Somebody breaks a rest and sells answers: up to three, at a price each. #2029.

It costs gold, or a healing surge of whichever hero gives one. What is sold is on the
page, so nobody makes it up, and an answer about a place the party has been is left
out. Only until the party moves on. Nothing here saves. A party with no player buys
nothing: it can't use what it is told.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from combat_engine.engine.components import Health

from . import raising
from . import table as table_mod
from .line import Line

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .module import Module
    from .save import Campaign


@dataclass(frozen=True)
class Answer:
    says: str
    #: Of no use once the party has been in this scene.
    before: str = ""


@dataclass(frozen=True)
class Sells:
    who: str
    gp: int
    answers: tuple[Answer, ...]
    most: int = 3

    def left(self, told: Collection[int], been: Collection[str]) -> list[int]:
        """Which can still be bought, in the order they are given."""
        return [] if len(told) >= self.most else [
            i for i, a in enumerate(self.answers) if i not in told and a.before not in been]


def read(raw: Any, at: str, problems: list[str]) -> Sells | None:
    good = isinstance(raw, dict) and {"who", "gp", "answers"} <= set(raw) \
        and not set(raw) - {"who", "gp", "answers", "most"} \
        and bool(str(raw["who"]).strip()) \
        and all(type(n) is int and n > 0 for n in (raw["gp"], raw.get("most", 3))) \
        and isinstance(raw["answers"], list) and bool(raw["answers"]) \
        and all(isinstance(a, dict) and str(a.get("says", "")).strip()
                and not set(a) - {"says", "before"} for a in raw["answers"])
    if not good:
        problems.append(f"{at}: 'sells' is 'who', the 'gp' for each answer, and "
                        "'answers': what each 'says', and the scene it is of no use after")
        return None
    return Sells(str(raw["who"]).strip(), raw["gp"], tuple(
        Answer(str(a["says"]).strip(), str(a.get("before", "")).strip())
        for a in raw["answers"]), raw.get("most", 3))


def begin(campaign: Campaign, kept: dict[str, Any], least: int) -> None:
    kept["selling"] = {"least": least, "at": len(campaign.visited), "told": []}


def _open(campaign: Campaign, module: Module) -> tuple[Sells, dict[str, Any]] | None:
    for i, table in enumerate(module.unquiet):
        on = campaign.unquiet.get(str(i), {}).get("selling")
        if on and on["at"] == len(campaign.visited) and not campaign.finished:
            for event in table.events:
                if event.least == on["least"] and event.sells \
                        and event.sells.left(on["told"], campaign.visited):
                    return event.sells, on
    return None


def offers(campaign: Campaign, module: Module) -> dict[str, Any] | None:
    """Who sells, what it costs and who can pay. None when nobody does."""
    if (now := _open(campaign, module)) is None:
        return None
    sells, on = now
    purse = sum(s.coins for s in raising._packs(campaign))
    surges = _surges(campaign)
    return {
        "who": sells.who, "gp": sells.gp, "purse": purse,
        "left": min(sells.most - len(on["told"]),
                    len(sells.left(on["told"], campaign.visited))),
        "missing": "" if purse >= sells.gp else
        f"An answer costs {sells.gp} gold, and the party has {purse:,}.",
        "heroes": [{"slot": i, "name": campaign.persona(i).name, "surges": surges[i]}
                   for i, s in enumerate(campaign.party.sheets)
                   if not s.down and surges[i] > 0],
    }


def _surges(campaign: Campaign) -> list[int]:
    """What each has left. A board counts it for one who has not fought yet."""
    sheets = campaign.party.sheets
    if all(s.surges is not None for s in sheets):
        return [s.surges or 0 for s in sheets]
    board = table_mod.lay(campaign.party, seed=campaign.seed)
    return [board.world.need(board.who(i), Health).surges for i in range(len(sheets))]


def buy(campaign: Campaign, module: Module, slot: int | None = None) -> list[Line]:
    """One answer, for a healing surge of `slot`, or for gold. `ValueError` if not."""
    one, now = offers(campaign, module), _open(campaign, module)
    if one is None or now is None:
        raise ValueError("There is nobody here to ask.")
    sells, on = now
    if slot is None:
        if one["missing"]:
            raise ValueError(one["missing"])
        raising.pay(campaign, sells.gp)
        paid = f"{sells.gp} gold vanishes from your purses."
    else:
        hero = next((h for h in one["heroes"] if h["slot"] == slot), None)
        if hero is None:
            raise ValueError("This hero has no healing surge to give.")
        campaign.party.sheets[slot].surges = hero["surges"] - 1
        paid = f"{hero['name']} pays, turns pale, and loses a healing surge."
    at = sells.left(on["told"], campaign.visited)[0]
    on["told"].append(at)
    says = sells.answers[at].says
    campaign.told.remember(sells.who, f"Told the party: {says}", where=campaign.visited[-1],
                           source="earned")
    last = "" if _open(campaign, module) else f" Then {sells.who} is gone."
    return [Line(f"Answer {len(on['told'])} of {sells.most} from {sells.who}.", "scene",
                 f"{paid} {says}{last}")]
