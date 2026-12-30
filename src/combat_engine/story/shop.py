"""A place to buy and sell magic items between two scenes. #2215.

By the later printed rules: common items are for sale at their price, and are
bought back for a share of it. A shop has no uncommon or rare one, and only a dealer
buys those (`sale.py`). `market.py` has the prices, and `prices.py` the shares.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from combat_engine.db import game

from . import cure, gloss, market, raising
from .line import Line, Thing
from .sale import SIZES, Dealer
from .sale import read as read_dealers

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Callable

    from combat_engine.engine.components import Gear

    from . import Sheet
    from .module import Module
    from .save import Campaign


#: What a hero nobody plays buys against a bad day: it heals, and one is enough.
POTION = "i2072"


@dataclass(frozen=True)
class Shop:
    """What the page says of it. It is open just before its scene and just after."""

    says: str
    #: The highest level of item it has: 30 where the page gives none, and 0 for a
    #: place that sells nothing.
    top: int = 30
    #: Refs it has besides, each at its lowest level.
    also: tuple[str, ...] = ()
    #: Rituals it has a scroll of, at the ritual's price. Only the ones that do something.
    scrolls: tuple[str, ...] = ()
    #: Who deals in what is not common. `sale.py`.
    dealers: tuple[Dealer, ...] = ()
    #: `village` or `town`, for what a buyer here can pay. `""` is bigger, and no limit.
    size: str = ""

    @property
    def stock(self) -> tuple[tuple[str, int, int], ...]:
        """What is for sale: ref, level, price. Only what a hero can wear or use up."""
        from .module import WORN as kinds  # module.py reads this file

        return tuple((r["ref"], r["level"], r["cost"]) for r in game().execute(
            "SELECT i.ref, s.level, s.cost FROM item i JOIN item_step s ON s.ref = i.ref "
            "WHERE i.rarity = 'Common' AND s.cost > 0 "
            f"AND (s.level <= ? OR (i.ref IN ({', '.join('?' * len(self.also))}) "
            "AND s.level = (SELECT MIN(level) FROM item_step WHERE ref = i.ref))) "
            f"AND (i.slot IN ({', '.join('?' * len(kinds))}) "
            "OR i.category IN ('Consumable', 'Alchemical Item')) "
            "ORDER BY s.level, i.ref", (self.top, *self.also, *kinds))) + tuple(
            (ref, level, cost) for ref in self.scrolls for level, cost in market.rungs(ref))


def read(raw: Any, where: str, problems: list[str]) -> Shop | None:
    """A shop off the page, or `None` with the reason in `problems`."""
    if (not isinstance(raw, dict) or set(raw) - {
                "says", "top", "also", "scrolls", "dealers", "size"}
            or raw.get("size", "") not in ("", *SIZES)
            or not str(raw.get("says", "")).strip()
            or type(raw.get("top", 30)) is not int or not 0 <= raw.get("top", 30) <= 30
            or not isinstance(raw.get("also", []), list)
            or not isinstance(raw.get("scrolls", []), list)):
        problems.append(
            f"{where}: a shop is 'says', and maybe 'top' (a level, 0 to 30), 'dealers', "
            f"'size' ({' or '.join(SIZES)}), 'also' and 'scrolls' (lists of refs); "
            f"got {raw!r}")
        return None
    also = tuple(raw.get("also", ()))
    if bad := [ref for ref in also if _rarity(ref) != "Common"]:
        problems.append(f"{where}: a shop has common items only, and not {bad}")
        return None
    scrolls = tuple(raw.get("scrolls", ()))
    if bad := [ref for ref in scrolls if ref not in (cure.RITUAL, raising.RITUAL, gloss.RITUAL)]:
        problems.append(f"{where}: nobody can use a scroll of {bad} yet")
        return None
    return Shop(str(raw["says"]).strip(), raw.get("top", 30), also, scrolls,
                read_dealers(raw.get("dealers", []), where, problems), raw.get("size", ""))


def _rarity(ref: Any) -> str:
    row = game().execute("SELECT rarity FROM item WHERE ref = ?", (str(ref),)).fetchone()
    return row["rarity"] if row else ""


def here(campaign: Campaign, module: Module) -> Shop | None:
    """The shop where the party stands between two scenes, if there is one."""
    if campaign.finished:
        return None
    for ident in (*campaign.visited[-1:], campaign.scene):
        scene = module.scenes.get(ident)
        if scene is not None and scene.shop:
            return scene.shop
    return None


def why_not(sheet: Sheet, ref: str, level: int, gear: Gear | None = None) -> str:
    """Why this hero can't buy it, for a player to read. `""` if they can.

    `gear` saves working out what the hero holds, for a page that asks of many.
    """
    from . import wear

    cost = market.price(ref, level)
    if not cost:
        return "This has no price."
    if wear.wearable(ref) and (why := wear.refusal(sheet, ref, gear)):
        return why
    if cost > sheet.coins:
        return f"This costs {cost:,} gold, and this hero has {sheet.coins:,}."
    return ""


def held_at(sheet: Sheet, ref: str) -> int:
    """The level it is sold at: the lowest with the bonus it has. 0 for no price."""
    plus = sheet.packed.get(ref, {}).get("plus", 0)
    steps = game().execute("SELECT level, plus FROM item_step WHERE ref = ? AND cost > 0 "
                           "ORDER BY level", (ref,)).fetchall()
    return next((s["level"] for s in steps if (s["plus"] or 0) >= plus), 0)


def offers(sheet: Sheet) -> list[tuple[str, int, int, str]]:
    """What is in this hero's pack: ref, level, what a shop pays for one, why not."""
    out = []
    for ref, count in sheet.carried.items():
        if count < 1:
            continue
        level = held_at(sheet, ref)
        if not level:
            out.append((ref, 0, 0, "No shop buys this."))
        elif _rarity(ref) != "Common":
            out.append((ref, level, 0, "This is too rare for a shop to buy."))
        else:
            out.append((ref, level, market.sale_price(ref, level), ""))
    return out


def _shut(campaign: Campaign, module: Module, slot: int) -> str:
    if here(campaign, module) is None:
        return "There is no shop here."
    if campaign.controls(slot) != "human":
        return "This hero looks after their own gold."
    return ""


def buy(campaign: Campaign, module: Module, slot: int, ref: str, level: int) -> str:
    """A player buys one thing. `""`, or why not. Nothing is saved here."""
    if why := _shut(campaign, module, slot):
        return why
    shop, sheet = here(campaign, module), campaign.party.sheets[slot]
    if shop is None or not any((r, at) == (ref, level) for r, at, _cost in shop.stock):
        return "This shop does not have that."
    if why := why_not(sheet, ref, level):
        return why
    if not market.buy(sheet, ref, level):
        return "This can't be bought."
    if ref == gloss.RITUAL:
        gloss.study(sheet, campaign.rests)
    return ""


def sell(campaign: Campaign, module: Module, slot: int, ref: str) -> str:
    """A player sells one thing out of the pack. `""`, or why not. Nothing is saved."""
    from . import sale

    if ((why := _shut(campaign, module, slot))
            and (slot, ref) not in sale.spare(campaign, module)):
        return why
    sheet = campaign.party.sheets[slot]
    one = next((o for o in offers(sheet) if o[0] == ref), None)
    if one is None:
        return "This is not in the pack."
    if one[3]:
        return one[3]
    return "" if market.sell(sheet, ref, one[1]) else "This can't be sold."


def _wish(sheet: Sheet, stock: tuple[tuple[str, int, int], ...],
          most: int) -> tuple[str, int] | None:
    """What a hero nobody plays would buy for this much: ref and level.

    What raises a bonus most, or else fills an empty place with something that helps
    this one hero, a plus first, and of those the cheapest. If there is none, a potion, unless they
    have one.
    """
    from . import wear

    near = [one for one in stock if one[2] <= most and wear.wearable(one[0])]
    if near:
        gear, now = wear._bare(sheet), None
        for up, _plus, _cost, ref, level in sorted((
                (wear.gain(sheet, ref, wear.plus_at(ref, level), gear), wear.has_plus(ref),
                 -cost, ref, level) for ref, level, cost in near), reverse=True):
            if not up:
                break
            now = now or wear.able(sheet)
            if wear.helps(sheet, ref, level, now):
                return ref, level
    if sheet.carried.get(POTION, 0):
        return None
    return next(((ref, level) for ref, level, cost in stock
                 if ref == POTION and cost <= most), None)


def _to_read(campaign: Campaign, module: Module, shop: Shop,
             say: Callable[[Line], None]) -> None:
    """Somebody buys the ritual that reads what the party found and can't. #1761."""
    slot = gloss.wanted(campaign, module) if gloss.RITUAL in shop.scrolls else -1
    if slot < 0:
        return
    sheet, cost = campaign.party.sheets[slot], market.price(gloss.RITUAL)
    purse = sum(s.coins for s in raising._packs(campaign))
    if purse < cost + gloss.price():
        return
    raising.pay(campaign, cost)
    sheet.carried[gloss.RITUAL] = sheet.carried.get(gloss.RITUAL, 0) + 1
    book = gloss.study(sheet, campaign.rests)
    say(Line(f"Bought: {gloss.RITUAL} for {cost}.", "note",
             f"{campaign.persona(slot).name} buys a {'book' if book else 'scroll'} with a "
             f"ritual that reads any language, for {cost} gold"
             f"{', and will study it tonight' if book else ''}."))


def by_themselves(campaign: Campaign, module: Module, say: Callable[[Line], None]) -> None:
    """The heroes nobody plays spend their own gold, one thing each. #2261.

    Never so much that the party could not pay to raise somebody.
    """
    from . import wear

    shop = here(campaign, module)
    if shop is None:
        return
    stock = shop.stock
    _to_read(campaign, module, shop, say)
    for slot, sheet in enumerate(campaign.party.sheets):
        if campaign.controls(slot) == "human" or sheet.down:
            continue
        spare = sum(s.coins for s in raising._packs(campaign)) - raising.price()
        wish = _wish(sheet, stock, min(sheet.coins, spare))
        if wish is None or not market.buy(sheet, *wish):
            continue
        ref, level = wish
        worn = wear.wearable(ref) and not wear.put_on(sheet, ref)
        what = "something new" if worn else "a potion"
        say(Line(f"Bought: {ref} for {market.price(ref, level)}.", "note",
                 f"{campaign.persona(slot).name} buys {what} for "
                 f"{market.price(ref, level):,} gold{' and puts it on' if worn else ''}.",
                 (Thing(ref, what),)))
