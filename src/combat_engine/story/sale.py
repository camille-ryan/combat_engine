"""Selling an uncommon or a rare magic item, to somebody who deals in them. #2244.

> *"I think that magic item sales should work something like the transfer of rare
> and precious goods in the real world. Something like consignment specialists and
> auctions."* -- Camille, 2026-12-25, and then: *"build all 3"*

The book prints only what one sells for: half its price if uncommon, all of it if
rare. The rest is ours. A `Dealer` is who they are and what they do; a place can
have several. `Campaign.consigned` holds what waits to be sold. Nothing here saves.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from random import Random
from typing import TYPE_CHECKING, Any

from combat_engine.db import game

from . import market

if TYPE_CHECKING:  # pragma: no cover - typing only
    from . import Sheet
    from .module import Module
    from .save import Campaign

#: What a dealer may do: buy it now, sell it for you, or hold an auction.
WAYS = ("now", "for you", "auction")
#: The book's sale price, as a share of the item's own.
SHARE = {"Uncommon": 0.5, "Rare": 1.0}
#: What a dealer keeps for selling it for you, in hundredths.
KEEPS = 10
#: The least and the most an auction brings, in hundredths of the book's price.
LOW, HIGH = 70, 130
#: How many bid at one. The best bid takes it.
BIDDERS = 3
#: The most long rests that takes. It is rolled.
LONGEST = 3


@dataclass(frozen=True)
class Dealer:
    """Somebody who deals in rare things. What they can pay belongs here, too."""

    name: str
    #: Where they are, to read after "Ask for it back": "at the inn".
    place: str
    ways: tuple[str, ...] = WAYS[:2]
    #: What the player is told of them.
    says: str = ""

    def pays(self, worth: int, way: str) -> int:
        """What the hero ends up with, of the book's sale price. From an auction it is
        what one brings on the whole: `auction` has the least and the most."""
        return worth if way == "now" else worth * (100 - KEEPS) // 100


def read(raw: Any, where: str, problems: list[str]) -> tuple[Dealer, ...]:
    """The dealers off a page's shop."""
    out = []
    for one in raw if isinstance(raw, list) else [raw]:
        ways = one.get("ways", list(WAYS[:2])) if isinstance(one, dict) else None
        if (not isinstance(one, dict) or set(one) - {"name", "place", "ways", "says"}
                or not all(str(one.get(k, "")).strip() for k in ("name", "place"))
                or not isinstance(ways, list) or not ways or set(ways) - set(WAYS)):
            problems.append(f"{where}: a dealer is a 'name' and a 'place', and maybe "
                            f"'says' and 'ways' of {', '.join(WAYS)}; got {one!r}")
            continue
        out.append(Dealer(str(one["name"]).strip(), str(one["place"]).strip(),
                          tuple(ways), str(one.get("says", "")).strip()))
    if len({d.name for d in out}) < len(out):
        problems.append(f"{where}: two dealers with one name")
    return tuple(out)


def worth(sheet: Sheet, ref: str) -> int:
    """The book's sale price of one in this pack. 0 for a common one: a shop's."""
    from .shop import held_at

    row = game().execute("SELECT rarity FROM item WHERE ref = ?", (ref,)).fetchone()
    share = SHARE.get(row["rarity"], 0) if row else 0
    return int(market.price(ref, held_at(sheet, ref)) * share) if share else 0


def dealers(campaign: Campaign, module: Module) -> tuple[Dealer, ...]:
    """Who buys rare things where the party stands."""
    from .shop import here

    shop = here(campaign, module)
    return shop.dealers if shop else ()


def bids(campaign: Campaign, module: Module,
         slot: int) -> list[tuple[str, int, str, str, int, str]]:
    """What a hero can get here for each thing that is not common: ref, level, the
    dealer's name, the way, the gold, and why not."""
    from .shop import held_at

    sheet = campaign.party.sheets[slot]
    why = ("" if campaign.controls(slot) == "human"
           else "This hero looks after their own things.")
    return [(ref, held_at(sheet, ref), one.name, way, one.pays(full, way), why)
            for ref in sheet.carried if (full := worth(sheet, ref))
            for one in dealers(campaign, module) for way in one.ways]


def auction(worth: int) -> tuple[int, ...]:
    """The least and the most a hero ends up with from an auction."""
    return tuple(worth * n * (100 - KEEPS) // 10_000 for n in (LOW, HIGH))


def _hammer(worth: int, dice: Random) -> list[int]:
    """What each bidder offers, the best first, as what the hero ends up with."""
    best = dice.randint(LOW // 10, HIGH // 10) * 10
    rest = sorted((dice.randint(LOW - 20, best - 1) for _ in range(BIDDERS - 1)),
                  reverse=True)
    return [worth * n * (100 - KEEPS) // 10_000 for n in (best, *rest)]


def spare(campaign: Campaign, module: Module) -> list[tuple[int, str]]:
    """What the computer's heroes carry that nobody in the party could wear, and that
    can be sold here: slot and ref. A player is asked before any of it goes."""
    from . import shop, wear

    if shop.here(campaign, module) is None:
        return []
    sheets = campaign.party.sheets
    out: list[tuple[int, str]] = []
    gear: list = []
    for slot, sheet in enumerate(sheets):
        if campaign.controls(slot) == "human":
            continue
        for ref in sheet.carried:
            if not wear.wearable(ref):
                continue
            gear = gear or [wear._bare(s) for s in sheets]
            if any(not wear.refusal(s, ref, g) for s, g in zip(sheets, gear, strict=True)):
                continue
            if (any(b[0] == ref for b in bids(campaign, module, slot))
                    or any(o[0] == ref and not o[3] for o in shop.offers(sheet))):
                out.append((slot, ref))
    return out


def _take(sheet: Sheet, ref: str) -> dict:
    """One out of the pack, and what was remembered of it."""
    held = dict(sheet.packed.get(ref, {}))
    sheet.carried[ref] -= 1
    if not sheet.carried[ref]:
        del sheet.carried[ref]
        sheet.packed.pop(ref, None)
    return held


def _name(campaign: Campaign, slot: int) -> str:
    return campaign.persona(slot).name or campaign.party.sheets[slot].cls.title()


def sell_rare(campaign: Campaign, module: Module, slot: int, ref: str, dealer: str,
              way: str, least: int = 0) -> str:
    """Sell it to them now, or hand it over to be sold. `""`, or why not.

    `least` is for an auction: if nobody bids enough for the hero to end up with it,
    they get the thing back.
    """
    one = next((b for b in bids(campaign, module, slot)
                if (b[0], b[2], b[3]) == (ref, dealer, way)), None)
    if one is None:
        return "Nobody here offers that."
    if one[5] and (slot, ref) not in spare(campaign, module):
        return one[5]
    sheet, gold = campaign.party.sheets[slot], one[4]
    full = worth(sheet, ref)
    if least < 0 or least > auction(full)[1]:
        return f"No auction here would bring more than {auction(full)[1]:,} gold for it."
    held = _take(sheet, ref)
    if way == "now":
        sheet.coins += gold
        return ""
    ident = 1 + max((c["id"] for c in campaign.consigned), default=0)
    roll = Random(f"{campaign.seed}:{ref}:{campaign.rests}:{ident}")
    offers = _hammer(full, roll) if way == "auction" else []
    campaign.consigned.append({
        "way": way, "bids": offers, "least": least,
        "id": ident, "ref": ref, "who": _name(campaign, slot), "dealer": dealer,
        "place": next(d.place for d in dealers(campaign, module) if d.name == dealer),
        "gold": offers[0] if offers else gold, "held": held, "since": campaign.rests,
        "night": campaign.rests + (1 if offers else roll.randint(1, LONGEST))})
    return ""


def out_for_sale(campaign: Campaign) -> list[dict]:
    """What is with a dealer, for a page. `id` is for `ask_back`, `slot` is `None` if
    its hero is gone, `rests` is how many long rests ago they took it.

    With `sold` the gold waits there, and with `unsold` the thing does: nobody bid
    enough. `gold` and `bids` of an auction are 0 and empty until it has been held.
    """
    out = []
    for one in campaign.consigned:
        held = campaign.rests >= one["night"]
        hidden = one["way"] == "auction" and not held
        out.append({
            "id": one["id"], "ref": one["ref"], "slot": _slot(campaign, one["who"]),
            "who": one["who"], "plus": one["held"].get("plus", 0), "way": one["way"],
            "dealer": one["dealer"], "place": one["place"], "least": one["least"],
            "gold": 0 if hidden else one["gold"], "bids": [] if hidden else one["bids"],
            "rests": campaign.rests - one["since"],
            "sold": held and not _short(one), "unsold": held and _short(one)})
    return out


def _short(one: dict) -> bool:
    return one["gold"] < one["least"]


def _back(campaign: Campaign, one: dict) -> None:
    """It goes back in its hero's pack, or in the first one's if they are gone."""
    sheet = campaign.party.sheets[_slot(campaign, one["who"]) or 0]
    if one["ref"] not in sheet.carried:
        sheet.packed[one["ref"]] = one["held"]
    sheet.carried[one["ref"]] = sheet.carried.get(one["ref"], 0) + 1
    campaign.consigned.remove(one)


def ask_back(campaign: Campaign, module: Module, ident: int) -> str:
    """Have it back, from who has it. `""`, or why not."""
    one = next((c for c in campaign.consigned if c["id"] == ident), None)
    if one is None:
        return "Nobody has that."
    if campaign.rests >= one["night"] and not _short(one):
        return "It is sold already."
    if one["dealer"] not in [d.name for d in dealers(campaign, module)]:
        return f"{one['dealer']} has it, {one['place']}. Go there to ask for it back."
    _back(campaign, one)
    return ""


def _slot(campaign: Campaign, who: str) -> int | None:
    return next((i for i in range(len(campaign.party.sheets))
                 if _name(campaign, i) == who), None)


def settle(campaign: Campaign, module: Module, say: Callable[[str, str], None]) -> None:
    """Pay out what has been sold, wherever somebody deals in such things, and when
    the adventure is over. The gold of a hero who is gone is shared."""
    sheets = campaign.party.sheets
    over = campaign.finished
    if not sheets or not (over or dealers(campaign, module)):
        return
    for one in list(campaign.consigned):
        if campaign.rests < one["night"] and not over:
            continue
        if _short(one):
            _back(campaign, one)
            say(f"Not sold: {one['ref']}, best bid {one['gold']} of {one['least']}.",
                f"The best bid at the auction would have left {one['who']} "
                f"{one['gold']:,} gold, and that is too little. {one['dealer']} gives "
                "back what was left there.")
            continue
        campaign.consigned.remove(one)
        slot = _slot(campaign, one["who"])
        for n, sheet in enumerate(sheets if slot is None else [sheets[slot]]):
            among = len(sheets) if slot is None else 1
            sheet.coins += one["gold"] // among + (n < one["gold"] % among)
        whose = one["who"] if slot is not None else "the party"
        say(f"Sold: {one['ref']} for {one['gold']} to {whose}.",
            f"{one['dealer']} has sold{' at auction' if one['bids'] else ''} "
            f"what {one['who']} left there, and "
            f"{whose} gets {one['gold']:,} gold.")


def sell_spare(campaign: Campaign, module: Module, say: Callable[[str, str], None]) -> None:
    """A party with no player sells what none of them could use, for what it gets now."""
    from . import shop

    if any(campaign.controls(i) == "human" for i in range(len(campaign.party.sheets))):
        return
    for slot, ref in spare(campaign, module):
        sheet, got = campaign.party.sheets[slot], 0
        now = [b for b in bids(campaign, module, slot) if b[0] == ref and b[3] == "now"]
        if now:
            best = max(now, key=lambda b: b[4])
            if not sell_rare(campaign, module, slot, ref, best[2], "now"):
                got = best[4]
        else:
            for item, level, gold, why in shop.offers(sheet):
                if item == ref and not why and market.sell(sheet, ref, level):
                    got = gold
        if got:
            say(f"Sold: {ref} for {got}.",
                f"{_name(campaign, slot)} sells something nobody can use, for "
                f"{got:,} gold.")
