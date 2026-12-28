"""Reading what nobody in the party can, with the ritual `x0_39`. #1761, #2176.

The card: 10 gp and ten minutes, and the caster has one language they saw or heard
that day, for 24 hours. Its check is only for speaking and writing, which nothing here
asks for, so nothing is rolled.

A scroll serves anybody and is used up. A hero who can master rituals casts it from a
book as often as they like. The book costs what the scroll does, and takes a night to
learn. No other ritual is learned here.

Only what is written can be read afterwards: words somebody spoke are gone. A writing
counts as still to hand, copied down if it isn't something to carry. That is our
reading. Only between scenes; nothing here saves.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from combat_engine.db import game

from . import raising
from .line import Line

if TYPE_CHECKING:  # pragma: no cover - typing only
    from . import Sheet
    from .module import Found, Module, Scene
    from .save import Campaign

RITUAL = "x0_39"
#: The classes whose page gives the feat for rituals, and the one chassis that has it.
CASTERS = {"artificer": "original", "bard": "original", "cleric": "templar",
           "druid": "original", "invoker": "original", "psion": "original",
           "wizard": "arcanist"}
#: The feat, and the two that work like it for this ritual.
FEATS = frozenset(("f159", "f1394", "f2042"))
#: These start with one level 1 ritual of their choice. It is this one, the only one
#: a hero can use here.
STARTS = frozenset(("bard", "invoker", "psion"))
#: One feat gives the ritual itself. It and `f2042` pay for it once a day.
GIVES = "f2878"
FREE = (GIVES, "f2042")


def masters(sheet: Sheet) -> bool:
    """Can this hero learn it from a book?"""
    return (CASTERS.get(sheet.cls) == sheet.chassis or bool(FEATS & set(sheet.feats))
            or (sheet.theme == "x7_1003" and sheet.level >= 5))


def knows(sheet: Sheet, nights: int) -> bool:
    """Has this hero mastered it? A book bought today is learned by tomorrow."""
    return (GIVES in sheet.feats
            or (sheet.cls in STARTS and CASTERS[sheet.cls] == sheet.chassis)
            or (masters(sheet) and sheet.rituals.get(RITUAL, nights) < nights))


def price() -> int:
    row = game().execute("SELECT component FROM ritual WHERE ref = ?", (RITUAL,)).fetchone()
    return int(row["component"].split()[0].replace(",", ""))


def understands(campaign: Campaign, slot: int, language: str) -> bool:
    """Does this hero have that language until the next night, by the ritual?"""
    return campaign.glossed.get(language) == [campaign.rests, campaign.persona(slot).name]


def unread(campaign: Campaign, module: Module) -> list[tuple[Scene, Found]]:
    """Every writing the party has found and not read."""
    out = []
    for ident in dict.fromkeys(campaign.visited):
        for item in module.scenes[ident].finds if ident in module.scenes else ():
            held = campaign.told.find(item.about) if item.tongue else None
            facts = [f.text for f in held.facts] if held else []
            if item.tongue and item.says in facts and item.tongue.means not in facts:
                out.append((module.scenes[ident], item))
    return out


def offers(campaign: Campaign, module: Module) -> list[dict]:
    """Each language something unread is in, and what reading it takes, for a page.

    `missing` says why it can't be done now, for a player to read.
    """
    found = unread(campaign, module)
    if not found or campaign.finished:
        return []
    up = [(slot, s) for slot, s in enumerate(campaign.party.sheets)
          if s.hp is None or s.hp > 0]
    able = [one for one in up if knows(one[1], campaign.rests)]
    free = next(((slot, ref) for slot, s in able for ref in FREE
                 if ref in s.feats and s.per_day_left(ref, 1)), None)
    scroll = any(s.carried.get(RITUAL, 0) for s in raising._packs(campaign))
    by = free[0] if free else able[0][0] if able else up[0][0] if up and scroll else -1
    cost = 0 if free else price()
    purse = sum(s.coins for s in raising._packs(campaign))
    learning = next((slot for slot, s in up if RITUAL in s.rituals and masters(s)), -1)
    why = (raising.at_blows(campaign, module)
           or (f"{campaign.persona(learning).name} has the book, and needs a night to "
               "learn the ritual." if by < 0 and learning >= 0 else "")
           or ("Nobody in the party knows a ritual to read it with, and there is no "
               "scroll of one." if by < 0 else "")
           or (f"The ritual costs {cost} gold, and the party has {purse:,}."
               if purse < cost else ""))
    return [{
        "language": language, "about": [i.about for _, i in found
                                        if i.tongue and i.tongue.language == language],
        "slot": by, "by": campaign.persona(by).name if by >= 0 else "",
        "scroll": by >= 0 and not able, "free": free[1] if free else "",
        "price": cost, "purse": purse, "missing": why,
    } for language in dict.fromkeys(i.tongue.language for _, i in found if i.tongue)]


def cast(campaign: Campaign, module: Module, language: str) -> list[Line]:
    """Do it, and say what the words mean. Raises `ValueError` with the reason."""
    from .run import _put_on_record

    one = next((o for o in offers(campaign, module) if o["language"] == language), None)
    if one is None:
        raise ValueError("There is nothing unread in that language.")
    if one["missing"]:
        raise ValueError(one["missing"])
    if one["free"]:
        campaign.party.sheets[one["slot"]].spend_per_day(one["free"], 1)
    raising.pay(campaign, one["price"])
    if one["scroll"]:
        holder = next(s for s in raising._packs(campaign) if s.carried.get(RITUAL, 0))
        holder.carried[RITUAL] -= 1
        if not holder.carried[RITUAL]:
            del holder.carried[RITUAL]
    campaign.glossed[language] = [campaign.rests, one["by"]]
    costs = f"It costs {one['price']} gold" if one["price"] else "It costs nothing"
    said = [Line(f"{RITUAL} cast by {one['by']} for {language}, {one['price']} gp.", "scene",
                 f"{one['by']} works a ritual for ten minutes, and can read "
                 f"{language.title()} until the next night. {costs}"
                 f"{' and uses up the scroll' if one['scroll'] else ''}.")]
    for scene, item in unread(campaign, module):
        if item.tongue and item.tongue.language == language:
            said += [Line(item.says, "scene"), Line(item.tongue.means, "scene")]
            _put_on_record(campaign, scene, item.about, item.tongue.means,
                           told_by=(one["by"],))
    return said


def study(sheet: Sheet, nights: int) -> bool:
    """A hero who can master it has bought the book, and not a scroll."""
    if not masters(sheet) or knows(sheet, nights) or RITUAL in sheet.rituals:
        return False
    sheet.rituals[RITUAL] = nights
    sheet.carried[RITUAL] -= 1
    if not sheet.carried[RITUAL]:
        del sheet.carried[RITUAL]
    return True


def wanted(campaign: Campaign, module: Module) -> int:
    """Which hero nobody plays should buy it now, or -1. Whoever can keep it, first."""
    one = next(iter(offers(campaign, module)), None)
    if one is None or one["slot"] >= 0 or any(RITUAL in s.rituals
                                              for s in campaign.party.sheets):
        return -1
    able = [slot for slot, s in enumerate(campaign.party.sheets)
            if not s.down and campaign.controls(slot) != "human"]
    return min(able, key=lambda slot: not masters(campaign.party.sheets[slot]), default=-1)


def by_themselves(campaign: Campaign, module: Module) -> list[Line]:
    """A party with no player reads whatever it can."""
    if any(campaign.controls(i) == "human" for i in range(len(campaign.party.sheets))):
        return []
    said: list[Line] = []
    while one := next((o for o in offers(campaign, module) if not o["missing"]), None):
        said += cast(campaign, module, one["language"])
    return said
