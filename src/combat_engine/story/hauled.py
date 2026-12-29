"""What an imported page says is there to be taken. #2556.

Plain code and no model: a page prints it under a heading of its own, in a handful of
shapes. A magic item is believed only when we know one by that name. Whatever else is
there, a letter or a key, is not treasure and stays in the page's own text.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from itertools import pairwise
from typing import Any

from . import treasure
from .gist import _pages

_HEAD = re.compile(r"(?m)^\W*(?:Treasures?\W*$|Treasures?: |TREASURES?\b(?! PARCELS))")
#: How a table shares it out, and no thing in a room.
_RULES = re.compile(r"\b(?:following rules|each character gets|play tracker)\b", re.I)
#: Where it stops: the next heading, somebody's numbers, or the foot of the page.
_NEXT = re.compile(
    r"(?m)^(?:[A-Z][\w\u2019' -]{2,40}: (?=[A-Z])|[A-Z][A-Z \u2019':&-]{7,}$"
    r"|Conclusion\b|Development\b|Tactics\b|Features of\b|What.s Next"
    r"|.*\bLevel \d+ (?:Elite |Solo |Minion ?)?"
    r"(?:Artillery|Brute|Controller|Lurker|Minion|Skirmisher|Soldier)|.*\bindd\b"
    r"|.*\b(?:Perception|Insight|History|Religion|Arcana|Dungeoneering|Nature) Check\b\s*$)")
_ABOUT = re.compile(r"(?!Tactics|Conclusion|Development)[\w\u2019' -]{3,41}: ")
#: The most of a page that is about its treasure, in letters.
_MOST = 1500
_NUMBER = {w: n for n, w in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
     "eleven", "twelve"], 1)} | {"a": 1, "an": 1, "the": 1, "single": 1, "his": 1, "her": 1}
_COUNTED = "|".join(sorted(_NUMBER, key=len, reverse=True))
_OLD = {"c": 0.01, "s": 0.1, "g": 1, "p": 100}
_SUM = r"(?P<sum>\d[\d,]*(?:\.\d+)?)"
_COINS = re.compile(rf"{_SUM}[ -]?(?P<sort>[gscp]p|(?:gold|silver|copper|platinum) pieces?)\b",
                    re.I)
#: What a thing that is no coin is worth, before it or after it.
_WORTH = re.compile(rf"\(?(?:(?:also |each |total )?worth (?:about |a total of )?|\()"
                    rf"{_SUM} ?gp\b(?P<each> each| apiece)?(?! worth)\)?", re.I)
#: "Six 100-gp turquoise gems", "three 200 gp gems", "500 gp worth of amber".
_WORTH_OF = re.compile(
    rf"(?:\b(?P<many>{_COUNTED}) )?{_SUM}(?: ?gp worth of |-gp | gp (?=(?:[a-z]+ )?(?:gem|jewel)))"
    r"(?P<what>[a-z][a-z -]{1,28}?)"
    r"(?=[^\w -]|$| (?:and|in|on|from|with|that|under|tucked|hidden)\b)",
    re.I)
#: A line that says something lies there or is carried, with no heading over it.
_LIES = re.compile(r"\b(?:contain(?:s|ing)?|holds?|hidden|scattered|consists?|includes|totaling"
                   r"|recovers?|discovers?|finds?|carr(?:y|ies)|(?:he|she|it|they) (?:has|have))\b",
                   re.I)
#: And is no wage, bribe, prize or line of somebody's sheet.
_NOT_THERE = re.compile(r"\b(?:value|rewards?|offers?|pay\w*|paid|cost\w*|price|sell\w*|buy\w*"
                        r"|bounty|fee|charges?|demands?|receives?|gives?|gift|bribe|wager|property"
                        r"|renown|\d(?:st|nd|rd|th) level|provides?|up to|no more than)\b", re.I)
#: A price and no treasure: what an item costs, or what somebody asks or offers for one.
_PRICE = re.compile(r"\b(?:value|cost\w*|price\w*|sells?|buys?|pay\w*|offer\w*|for|reward\w*"
                    r"|bounty|up to|per)\W*(?:of |at |them |is |a |total )*$", re.I)
_SOLD = re.compile(rf"\bsell (?P<what>(?:the|this|these) [\w' -]{{2,40}}?) for {_SUM} ?gp\b", re.I)
_LEVEL = re.compile(
    r"\b(?:(?P<how>common|uncommon|rare) )?"
    r"(?:level (?P<level>\d+)(?: or lower)? (?:suit of )?(?:(?P<kind>common|uncommon|rare) )?"
    r"(?:(?P<slot>arms|head|neck|waist|feet|hands)[ -]?slot )?(?:magic )?"
    r"(?P<what>item|weapon|armor|implement|neck|ring)(?: or (?:magic )?(?P<or>weapon|implement))?"
    r"|(?:magic )?item of level (?P<of>\d+))\b", re.I)
_OR = re.compile(r"\b(?:alternatively|or (?:has |have )?some other|replace|instead|another"
                 r"|or a? ?level)\b", re.I)
_EACH = re.compile(r" (?:per|for each|to each) (?:character|hero|PC)", re.I)
_EACH_GETS = re.compile(r"\beach (?:character |hero |PC )?(?:receives|gets|finds)"
                        r"(?: an additional| another)? ?$", re.I)
_ARTICLES = ("a", "an", "the", "his", "her")
_THING = re.compile(rf"(?<!level )\b({_COUNTED}|\d+)\s+((?:[a-z][\w'-]*\s*){{1,12}})$", re.I)
#: What comes before the thing itself.
_BEFORE = re.compile(r"[.;:,]|\b(?:contains?|holds?|carr(?:y|ies)|has|have|is|are|finds?|wears?"
                     rf"|includes?|discover|and(?= (?:{_COUNTED}|\d+)\b))\b", re.I)
_ARMOR = re.compile(r"\b(?:(?:cloth|leather|hide|scale|plate) armor|chainmail|robes?|armor)$", re.I)
_PARCEL = re.compile(r"(?m)^\W*(\d{1,2})[.,] ?(.+)$")
_SUGGESTED = re.compile(r"\bsuggested: ?(\d+)", re.I)


def _flat(text: str) -> str:
    """One line, with the words a line's end cut in two put together."""
    text = re.sub(r"\+ (?=\d)", "+", text)
    return " ".join(re.sub(r"(?<=[a-z])- ?\n(?=[a-z])", "", text).replace("\u2019", "'").split())


def blocks(page: str) -> list[str]:
    """Each piece of the page under a heading that says treasure."""
    out: dict[str, None] = {}
    for hit in _HEAD.finditer(page):
        rest = page[hit.end():hit.end() + _MOST]
        stops = [*(x.start() for x in _NEXT.finditer(rest, 1)), len(rest)]
        # "The Boss: he carries 40 gp" is a heading that is still about it.
        end = next((a for a, b in pairwise(stops) if not _ABOUT.match(rest[a:])
                    or _HEAD.match(rest[a:]) or not _money(_flat(rest[a:b]))), stops[-1])
        out[_flat(rest[:end])] = None
    # A scan can have the same page twice over.
    return [b for b in out if b and not _RULES.search(b)]


def loose(page: str) -> list[str]:
    """Each sentence that has money lie there or be carried, under no such heading."""
    text = _flat(page)
    for block in blocks(page):
        text = text.replace(block, ". ")
    lines = dict.fromkeys(re.split(r"(?<=[.!?])\s+(?=[A-Z])", text))
    return [s for s in lines if _COINS.search(s) and _LIES.search(s) and not _NOT_THERE.search(s)]


def _money(text: str) -> bool:
    return any(not _PRICE.search(text[:hit.start()]) for hit in _COINS.finditer(text))


def _item(said: str, bonus: bool) -> tuple[str, int]:
    """The longest name of an item we know at the start of these words, and how many words."""
    words = said.split()
    for n in range(min(len(words), 7), 0, -1):
        name = " ".join(words[:n]).strip(" ,.;:()")
        # A so-and-so sabre is a so-and-so weapon, but only a bonus tells it from a sabre.
        tries = [name, *((re.sub(r"\S+$", "weapon", name), _ARMOR.sub("armor", name))
                         if bonus else ())]
        # One plain word is a weapon in anybody's hand, and not a find.
        for known in dict.fromkeys(tries if n > 1 and words[0].lower() not in _NUMBER else ()):
            if treasure.item_named(known):
                return known, n
    return "", 0


def _rung(name: str, plus: int) -> int:
    """The level an item has with that bonus, or its lowest."""
    from combat_engine.db import game

    rows = game().execute("SELECT level, plus FROM item_step WHERE ref = ? ORDER BY level",
                          (treasure.item_named(name),)).fetchall()
    return next((lv for lv, p in rows if p == plus), 0) if plus else rows[0][0] if rows else 0


def _items(text: str) -> list[dict[str, Any]]:
    """The magic items named in it that we know, each once."""
    out: dict[str, dict[str, Any]] = {}
    words = text.split()
    at = 0
    while at < len(words):
        tail = words[at:at + 9]
        plus = re.fullmatch(r"\+(\d)", tail[0])
        rest = tail[1:] if plus else tail
        # "a so-and-so +2" has it behind.
        behind = re.match(r"(?:[a-z'-]+ ){1,5}\W*\+(\d)", " ".join(rest))
        name, long = _item(" ".join(rest), bool(plus or behind))
        if not name:
            at += 1
            continue
        bonus = plus or behind
        if not bonus and re.match(r"magic\b", name, re.I):
            at += 1
            continue
        many = _NUMBER.get(words[at - 1].lower(), 1) if at else 1
        find: dict[str, Any] = {"what": name.lower()}
        level = _rung(name, int(bonus[1]) if bonus else 0)
        at += long + bool(plus)
        # "A cloak +2 hidden in the straw" is no hidden weapon besides.
        if behind and at < len(words) and words[at].startswith("+"):
            at += 1
        # A plain holy symbol has no level, and a mask can be only a mask.
        if (not level and "scroll" not in name.lower()) or re.search(
                r"(?:isn't|is not|not) magic", " ".join(words[at:at + 4])):
            continue
        if level:
            find["level"] = level
        if many > 1:
            find["count"] = many
        out.setdefault(treasure.item_named(name), find)
    return list(out.values())


def read(text: str, party: int = 5) -> dict[str, Any]:
    """`Scene.treasure` from the words under the heading. Empty when there is none."""
    coins, finds = 0.0, []
    gone: list[tuple[int, int]] = []

    def much(hit: re.Match[str]) -> float:
        """The sum in it, for everybody where the page has it for each."""
        end = hit.end("sort") if "sort" in hit.groupdict() else hit.end("sum") + 3
        each = _EACH.match(text[end:]) or _EACH_GETS.search(text[:hit.start()])
        return float(hit["sum"].replace(",", "")) * (party if each else 1)

    for hit in _WORTH_OF.finditer(text):
        many = _NUMBER.get((hit["many"] or "").lower(), 1)
        finds.append({"what": hit["what"].strip(), "gp": much(hit),
                      **({"count": many} if many > 1 else {})})
        gone.append(hit.span())
    for hit in _SOLD.finditer(text):
        finds.append({"what": hit["what"].strip(), "gp": much(hit)})
        gone.append(hit.span())
    for hit in _WORTH.finditer(text):
        if any(a <= hit.start() < b for a, b in gone):
            continue
        gone.append(hit.span())
        before = re.sub(r"\([^()]*\)", "", text[:hit.start()]).rstrip(" ,(")
        thing = _THING.search(_BEFORE.split(before)[-1].strip())
        # What it would cost to give instead of the item is nothing that lies there.
        if _OR.search(text[:hit.start()].rsplit(". ", 1)[-1]):
            continue
        many = (_NUMBER.get(thing[1].lower()) or int(thing[1])) if thing else 1
        if "total" in hit[0].lower():
            many = 1
        elif "one for each" in text[:hit.start()].rsplit(". ", 1)[-1]:
            many = party
        # "It has no magic in it, but would fetch 550 gp."
        finds.append({"what": " ".join(
            thing[0 if thing[1].lower() in _ARTICLES else 2].split()) if thing
            else "something of value",
                      "gp": much(hit), **({"count": many} if many > 1 else {})})
    for hit in _COINS.finditer(text):
        if not any(a <= hit.start() < b for a, b in gone) and not _PRICE.search(
                text[:hit.start()]) and not text[hit.end():].lstrip().startswith(("each", "gem")):
            coins += much(hit) * _OLD[hit["sort"][0].lower()]
    named = _items(text)
    for left in _LEVEL.finditer(text):
        # "Or another level 8 item from their wish lists" is instead of the one it names.
        if not (named and _OR.search(text[:left.start()].rsplit(". ", 1)[-1])):
            sorts = [w.lower() for w in (left["slot"], left["what"], left["or"]) if w]
            of = [w for w in sorts if w != "item"]
            rarity = (left["how"] or left["kind"] or "").capitalize()
            named.append({"level": int(left["level"] or left["of"]), **({"of": of} if of else {}),
                          **({"rarity": rarity} if rarity else {})})
    finds += named
    return {**({"coins": round(coins, 2)} if coins else {}), **({"finds": finds} if finds else {})}


def parcels(pages: Iterable[str]) -> dict[int, str]:
    """The book's own list of its parcels, by number, where it has one."""
    for page in pages:
        if (at := re.search(r"(?im)^\W*treasure parcels\W*$", page)) is None:
            continue
        rows = {int(hit[1]): hit[2] for hit in _PARCEL.finditer(page[at.end():at.end() + 900])}
        if rows:
            return rows
    return {}


def add(one: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    coins = round(one.get("coins", 0) + other.get("coins", 0), 2)
    finds = one.get("finds", []) + other.get("finds", [])
    return {**({"coins": coins} if coins else {}), **({"finds": finds} if finds else {})}


_NEW_FIGHT = re.compile(r"\bencounter level \d", re.I)


def whose(raw: dict[str, Any], page_text: Callable[[int], str], page: int) -> dict[str, Any] | None:
    """The scene that something printed on this page belongs to.

    The page's fight, or the fight just before when the page has none, as a fight runs
    overleaf. Failing both, the first scene on that page.
    """
    scenes = [s for s in raw["scenes"] if s["kind"] != "rest"]
    on = [s for s in scenes if page in _pages(s)]
    before = [] if _NEW_FIGHT.search(page_text(page)) else [
        s for s in scenes if page - 1 in _pages(s)]
    fights = [s for s in on + before if s["kind"] == "combat"]
    return next(iter(fights or on), None)


def put_in(raw: dict[str, Any], page_text: Callable[[int], str], pages: Iterable[int],
           say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure, with what each page has to be found where the page has it."""
    pages = list(pages)
    listed = parcels(page_text(n) for n in pages)
    for page in pages:
        seen: list[dict[str, Any]] = []
        text = page_text(page)
        scene = whose(raw, page_text, page)
        if scene is None:
            continue
        # A talk is full of sums nobody finds, so there only a heading counts.
        for block in blocks(text) + (loose(text) if scene["kind"] == "combat" else []):
            got: dict[str, Any] = {}
            for n in _SUGGESTED.findall(block):
                got = add(got, read(listed.get(int(n), "")))
            got = add(got, read(_SUGGESTED.sub("", block)))
            # The same page twice over in a scan, with a letter read wrong in one.
            if got and got not in seen:
                seen.append(got)
                scene["treasure"] = add(scene.get("treasure", {}), got)
                say(f"{scene['name']}: treasure {got}")
    return raw
