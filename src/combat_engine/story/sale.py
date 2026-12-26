"""Selling an uncommon or a rare magic item, to somebody who deals in them. #2244.

> *"I think that magic item sales should work something like the transfer of rare
> and precious goods in the real world. Something like consignment specialists and
> auctions."* -- Camille, 2026-12-25, and then: *"build all 3"*

The book prints only what one sells for: half its price if uncommon, all of it if
rare. The rest is ours, and every number is in `prices.py`. A `Dealer` is who they
are and what they do; a place can have several. `Campaign.consigned` holds what
waits to be sold. Nothing here saves.

A buyer has only so much to spend on one visit, and a hero can ask around for one
more. #2246, and Camille on it, 2026-12-26: *"that sounds good."*
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from random import Random
from typing import TYPE_CHECKING, Any

from combat_engine import dc
from combat_engine.db import game

from . import market, prices
from . import table as table_mod
from .line import Line, Thing

if TYPE_CHECKING:  # pragma: no cover - typing only
    from . import Sheet
    from .module import Module
    from .save import Campaign

#: What a dealer may do: buy it now, sell it for you, or hold an auction.
WAYS = ("now", "for you", "auction")
#: How big a place may be, where its buyers can't pay just anything.
SIZES = ("village", "town")
#: The buyer a hero finds by asking around.
FOUND = "the buyer you found"


@dataclass(frozen=True)
class Dealer:
    """Somebody who deals in rare things."""

    name: str
    #: Where they are, to read after "Ask for it back": "at the inn".
    place: str
    ways: tuple[str, ...] = WAYS[:2]
    #: What the player is told of them.
    says: str = ""
    #: What they can spend at once on one visit, if the page says. 0 goes by the place.
    purse: int = 0
    #: How much more than a dealer they pay at once, in hundredths.
    more: int = 0

    def pays(self, worth: int, way: str) -> int:
        """What the hero ends up with, of the book's sale price. From an auction it is
        what one brings on the whole: `auction` has the least and the most."""
        if way == "now":
            return worth * prices.NOW_PAYS * (100 + self.more) // 10_000
        return worth * {
            "for you": 100 - prices.FOR_YOU_KEEPS,
            "auction": (prices.AUCTION_LOW + prices.AUCTION_HIGH) // 2
            * (100 - prices.AUCTION_KEEPS) // 100}[way] // 100


def read(raw: Any, where: str, problems: list[str]) -> tuple[Dealer, ...]:
    """The dealers off a page's shop."""
    out = []
    for one in raw if isinstance(raw, list) else [raw]:
        ways = one.get("ways", list(WAYS[:2])) if isinstance(one, dict) else None
        if (not isinstance(one, dict) or set(one) - {"name", "place", "ways", "says", "purse"}
                or type(one.get("purse", 1)) is not int or one.get("purse", 1) < 1
                or not all(str(one.get(k, "")).strip() for k in ("name", "place"))
                or not isinstance(ways, list) or not ways or set(ways) - set(WAYS)):
            problems.append(f"{where}: a dealer is a 'name' and a 'place', and maybe "
                            f"'says', 'purse' (gold) and 'ways' of {', '.join(WAYS)}; "
                            f"got {one!r}")
            continue
        out.append(Dealer(str(one["name"]).strip(), str(one["place"]).strip(),
                          tuple(ways), str(one.get("says", "")).strip(),
                          one.get("purse", 0)))
    if len({d.name for d in out}) < len(out):
        problems.append(f"{where}: two dealers with one name")
    return tuple(out)


def worth(sheet: Sheet, ref: str) -> int:
    """The book's sale price of one in this pack. 0 for a common one: a shop's."""
    from .shop import held_at

    row = game().execute("SELECT rarity FROM item WHERE ref = ?", (ref,)).fetchone()
    share = {"Uncommon": prices.UNCOMMON, "Rare": prices.RARE}.get(
        row["rarity"] if row else "", 0)
    return market.price(ref, held_at(sheet, ref)) * share // 100 if share else 0


def _visit(campaign: Campaign, module: Module) -> dict:
    """What has happened on this visit to a shop: `asked`, `more` and `paid`. A visit is
    from just before the scene with the shop to just after."""
    been = campaign.visited
    just = module.scenes.get(been[-1]) if been else None
    here = (f"{been[-1]}:{been.count(been[-1])}" if just is not None and just.shop
            else f"{campaign.scene}:{been.count(campaign.scene) + 1}")
    if campaign.visit.get("at") != here:
        campaign.visit = {"at": here, "asked": False, "more": 0, "paid": {}}
    return campaign.visit


def dealers(campaign: Campaign, module: Module) -> tuple[Dealer, ...]:
    """Who buys rare things where the party stands, and what each can spend: 0 for
    no limit. The last may be one a hero found."""
    from .shop import here

    shop = here(campaign, module)
    if shop is None:
        return ()
    purse = {"village": prices.VILLAGE_BUYS, "town": prices.TOWN_BUYS}.get(shop.size, 0)
    out = [replace(d, purse=d.purse or purse) for d in shop.dealers]
    if more := _visit(campaign, module)["more"]:
        out.append(Dealer(FOUND, "near the shop", ("now",),
                          f"Pays {more}% more than a dealer does.", purse, more))
    return tuple(out)


def asking(campaign: Campaign, module: Module) -> dict | None:
    """What it would take to ask around here, for a page. None where nobody can.

    `missing` says why it can't be done now.
    """
    from .shop import here

    if here(campaign, module) is None or campaign.finished:
        return None
    board = table_mod.lay(campaign.party, seed=campaign.seed)
    who = board.best("streetwise")
    if who < 0:
        return None
    return {"slot": who, "by": _name(campaign, who),
            "bonus": board.modifier(who, "streetwise"),
            "dc": dc.dc(campaign.party.sheets[who].level),
            "missing": "You have asked around here already."
            if _visit(campaign, module)["asked"] else ""}


def ask_around(campaign: Campaign, module: Module) -> Line:
    """The best of them asks who else buys rare things. Once a visit, and a bad roll
    costs only that. Raises `ValueError` with the reason if it can't be done."""
    one = asking(campaign, module)
    if one is None:
        raise ValueError("There is nobody here to ask.")
    if one["missing"]:
        raise ValueError(one["missing"])
    visit = _visit(campaign, module)
    total = one["bonus"] + Random(f"{campaign.seed}:asking:{visit['at']}").randint(1, 20)
    over = total - one["dc"]
    visit["asked"] = True
    visit["more"] = (0 if over < 0 else prices.ASKING_PAYS_WELL
                     if over >= prices.ASKING_WELL_BY else prices.ASKING_PAYS)
    return Line(f"Streetwise {total} against {one['dc']}: "
                f"{visit['more'] or 'nobody'}.", "note",
                f"{one['by']} asks around for a buyer: Streetwise {total}, against "
                f"{one['dc']}. " + (
                    f"Somebody turns up who pays {visit['more']}% more than a dealer."
                    if visit["more"] else
                    "Nobody new turns up. The party can ask again on another visit."))


def _too_dear(campaign: Campaign, module: Module, one: Dealer, cost: int) -> str:
    """Why this buyer can't pay for it at once. `""` if they can."""
    left = one.purse - _visit(campaign, module)["paid"].get(one.name, 0)
    if not one.purse or cost <= left:
        return ""
    return (f"This is worth {cost:,} gold, and {one.name} can only buy what is worth "
            f"{max(0, left):,} now.")


def bids(campaign: Campaign, module: Module,
         slot: int) -> list[tuple[str, int, str, str, int, str]]:
    """What a hero can get here for each thing that is not common: ref, level, the
    dealer's name, the way, the gold, and why not."""
    sheet = campaign.party.sheets[slot]
    why = ("" if campaign.controls(slot) == "human"
           else "This hero looks after their own things.")
    return [(*bid, why or dear) for *bid, dear in _bids(campaign, module, sheet)]


def _bids(campaign: Campaign, module: Module, sheet: Sheet) -> list[tuple]:
    """The same, whoever plays the hero: the last says only what a buyer can't pay."""
    from .shop import held_at

    near = dealers(campaign, module)
    return [(ref, level := held_at(sheet, ref), one.name, way, one.pays(full, way),
             _too_dear(campaign, module, one, market.price(ref, level))
             if way == "now" else "")
            for ref in sheet.carried if (full := worth(sheet, ref))
            for one in near for way in one.ways]


def terms(way: str) -> str:
    """What this way of selling is, for a player to read."""
    def rests(least: int, most: int) -> str:
        many = f"{least}" if least == most else f"{least} to {most}"
        return f"{many} long rest{'' if most == 1 else 's'}"

    if way == "now":
        return "The dealer buys it, and you get the gold at once."
    if way == "for you":
        return ("The dealer finds somebody who wants it. That takes "
                f"{rests(prices.FOR_YOU_SHORTEST, prices.FOR_YOU_LONGEST)}, and the "
                f"dealer keeps {prices.FOR_YOU_KEEPS}% of the price.")
    return (f"It goes to the best bid, after {rests(*[prices.AUCTION_WAIT] * 2)}: from "
            f"{prices.AUCTION_LOW}% to {prices.AUCTION_HIGH}% of what it is worth. The "
            f"house keeps {prices.AUCTION_KEEPS}% of the bid.")


def _after_the_house(worth: int, bid: int) -> int:
    return worth * bid * (100 - prices.AUCTION_KEEPS) // 10_000


def auction(worth: int) -> tuple[int, int]:
    """The least and the most a hero ends up with from an auction."""
    return (_after_the_house(worth, prices.AUCTION_LOW),
            _after_the_house(worth, prices.AUCTION_HIGH))


def _hammer(worth: int, dice: Random) -> list[int]:
    """What each bidder offers, the best first, as what the hero ends up with."""
    best = dice.randint(prices.AUCTION_LOW, prices.AUCTION_HIGH)
    rest = sorted((dice.randint(best // 2, best) for _ in
                   range(prices.AUCTION_BIDDERS - 1)), reverse=True)
    return [_after_the_house(worth, n) for n in (best, *rest)]


def spare(campaign: Campaign, module: Module) -> list[tuple[int, str]]:
    """What the computer's heroes carry that nobody in the party could wear, and that
    can be sold here: slot and ref. A player is asked before any of it goes."""
    from . import shop

    if shop.here(campaign, module) is None:
        return []
    sheets = campaign.party.sheets
    return [(slot, ref) for slot, ref in _unwanted(campaign) if any(
        b[0] == ref and not b[5] for b in _bids(campaign, module, sheets[slot]))
        or any(o[0] == ref and not o[3] for o in shop.offers(sheets[slot]))]


def _unwanted(campaign: Campaign) -> list[tuple[int, str]]:
    """What the computer's heroes carry that nobody in the party could wear."""
    from . import wear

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
            if all(wear.refusal(s, ref, g) for s, g in zip(sheets, gear, strict=True)):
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
    sheet = campaign.party.sheets[slot]
    one = next((b for b in _bids(campaign, module, sheet)
                if (b[0], b[2], b[3]) == (ref, dealer, way)), None)
    if one is None:
        return "Nobody here offers that."
    if campaign.controls(slot) != "human" and (slot, ref) not in spare(campaign, module):
        return "This hero looks after their own things."
    if one[5]:
        return one[5]
    gold = one[4]
    full = worth(sheet, ref)
    if least < 0 or least > auction(full)[1]:
        return f"No auction here would bring more than {auction(full)[1]:,} gold for it."
    cost = market.price(ref, one[1])
    held = _take(sheet, ref)
    if way == "now":
        paid = _visit(campaign, module)["paid"]
        paid[dealer] = paid.get(dealer, 0) + cost
        sheet.coins += gold
        return ""
    ident = 1 + max((c["id"] for c in campaign.consigned), default=0)
    roll = Random(f"{campaign.seed}:{ref}:{campaign.rests}:{ident}")
    offers = _hammer(full, roll) if way == "auction" else []
    sheet.consigned.append(ident)
    campaign.consigned.append({
        "way": way, "bids": offers, "least": least,
        "id": ident, "ref": ref, "who": _name(campaign, slot), "dealer": dealer,
        "place": next(d.place for d in dealers(campaign, module) if d.name == dealer),
        "gold": offers[0] if offers else gold, "held": held, "since": campaign.rests,
        "night": campaign.rests + (prices.AUCTION_WAIT if offers else roll.randint(
            prices.FOR_YOU_SHORTEST, prices.FOR_YOU_LONGEST))})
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
            "id": one["id"], "ref": one["ref"], "slot": _slot(campaign, one),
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
    sheet = campaign.party.sheets[_slot(campaign, one) or 0]
    if one["ref"] not in sheet.carried:
        sheet.packed[one["ref"]] = one["held"]
    sheet.carried[one["ref"]] = sheet.carried.get(one["ref"], 0) + 1
    _done(campaign, one)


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


def _slot(campaign: Campaign, one: dict) -> int | None:
    """Whose it is, if they are still in the party."""
    return next((i for i, sheet in enumerate(campaign.party.sheets)
                 if one["id"] in sheet.consigned), None)


def _done(campaign: Campaign, one: dict) -> None:
    """It is with nobody any more. A dead hero's sheet forgets it too: ids come back."""
    campaign.consigned.remove(one)
    for sheet in (*campaign.party.sheets, *(d.sheet for d in campaign.dead)):
        if one["id"] in sheet.consigned:
            sheet.consigned.remove(one["id"])


#: What an item is called when nobody has its name.
_THING = "a magic item"


def _told(log: str, ref: str, shown: str) -> Line:
    """A line that names the thing, where the names are."""
    return Line(log, "note", shown, (Thing(ref, _THING),))


def settle(campaign: Campaign, module: Module, say: Callable[[Line], None]) -> None:
    """Pay out what has been sold, wherever somebody deals in such things, and when
    the adventure is over. The gold of a hero who is gone is shared."""
    from .shop import here

    sheets = campaign.party.sheets
    over, shop = campaign.finished, here(campaign, module)
    if not sheets or not (over or (shop and shop.dealers)):
        return
    for one in list(campaign.consigned):
        if campaign.rests < one["night"] and not over:
            continue
        if _short(one):
            _back(campaign, one)
            say(_told(f"Not sold: {one['ref']}, best bid {one['gold']} of "
                      f"{one['least']}.", one["ref"],
                      f"{one['dealer']} gives back {_THING}. The best bid at the auction "
                      f"would have left {one['who']} {one['gold']:,} gold, and that is "
                      "too little."))
            continue
        slot = _slot(campaign, one)
        _done(campaign, one)
        for n, sheet in enumerate(sheets if slot is None else [sheets[slot]]):
            among = len(sheets) if slot is None else 1
            sheet.coins += one["gold"] // among + (n < one["gold"] % among)
        whose = _name(campaign, slot) if slot is not None else "the party"
        say(_told(f"Sold: {one['ref']} for {one['gold']} to {whose}.", one["ref"],
                  f"{one['dealer']} has sold {_THING}"
                  f"{' at auction' if one['bids'] else ''}. {whose[:1].upper()}{whose[1:]} "
                  f"gets {one['gold']:,} gold."))


def sell_spare(campaign: Campaign, module: Module, say: Callable[[Line], None]) -> None:
    """A party with no player sells what none of them could use, for what it gets now.
    With something rare to sell they ask around first, and what nobody here can pay for
    at once they hand to a dealer."""
    from . import shop

    if any(campaign.controls(i) == "human" for i in range(len(campaign.party.sheets))):
        return
    if (one := asking(campaign, module)) and not one["missing"] and any(
            worth(campaign.party.sheets[s], ref) for s, ref in _unwanted(campaign)):
        say(ask_around(campaign, module))
    for slot, ref in spare(campaign, module):
        sheet, got = campaign.party.sheets[slot], 0
        offered = [b for b in _bids(campaign, module, sheet) if b[0] == ref and not b[5]]
        now = [b for b in offered if b[3] == "now"]
        later = next((b for b in offered if b[3] == "for you"), None)
        if now:
            best = max(now, key=lambda b: b[4])
            if not sell_rare(campaign, module, slot, ref, best[2], "now"):
                got = best[4]
        elif later:
            if not sell_rare(campaign, module, slot, ref, later[2], "for you"):
                say(_told(f"Handed over: {ref} to {later[2]}.", ref,
                          f"{_name(campaign, slot)} leaves {_THING}, which nobody can use, "
                          f"with {later[2]}, to be sold."))
        else:
            for item, level, gold, why in shop.offers(sheet):
                if item == ref and not why and market.sell(sheet, ref, level):
                    got = gold
        if got:
            say(_told(f"Sold: {ref} for {got}.", ref,
                      f"{_name(campaign, slot)} sells {_THING}, which nobody can use, "
                      f"for {got:,} gold."))
