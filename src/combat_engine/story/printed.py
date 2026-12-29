"""What a page prints in a fixed shape: a quest, a foe's rank, how light it is. #2398.

A stat block's heading says "Level 3 Solo Brute", and a quest has its XP beside it. No
model is needed for either, and a small one asked for the rank often gets it wrong.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from itertools import takewhile
from typing import Any

from combat_engine.db import game
from combat_engine.engine.types import Size

from . import cast_list
from .gist import _pages

_XP = r"(?P<xp>\d[\d, ]*) ?XP"
_KIND = r"(?P<kind>major|minor) quest"
_QUESTS = (
    re.compile(r"QUEST: *(?P<name>[^\n]+)\n[^\n(]*\b" + _KIND + r" *\(" + _XP
               + r"\)", re.I),
    re.compile(r"^\W*" + _KIND + r"(?: \(optional\))?: *(?P<name>[^\n]+?) +" + _XP,
               re.I | re.M),
    re.compile(r"(?P<name>)quest xp: *" + _XP + r"(?: \(" + _KIND
               + r"\))?", re.I))
_HOOK = re.compile(r"^\W*hook:", re.I | re.M)
#: What a quest is worth to a whole party at first level. Under it, a page prints a share.
_LEAST = {"minor": 100, "major": 400}
#: The foe's XP, on the line under its heading.
_PAID = re.compile(r"\bXP (\d[\d,]*)")
#: What a whole fight is worth, in its own heading. A scanner reads "Level 1" as "Levell".
_TOTAL = re.compile(r"\bencounter level ?[\dl]+ ?\((\d[\d,]*) ?XP\)", re.I)
#: The same, or the least it is worth: "Encounter Level 1+ (500+ XP)".
_HEADED = re.compile(r"\bencounter level ?[\dl]+\+? ?\((\d[\d,]*)\+? ?XP\)", re.I)
_LEVEL = re.compile(r"\blevel ?\d+ (?:(elite|solo|minion)\b)?(?=.*\b(?:artillery|brute|controller"
                    r"|lurker|minion|skirmisher|soldier)\b)", re.I)
#: How big it is and what it is, on the line under its heading.
_SIZE = re.compile(r"^\W*((?:tiny|small|medium|large|huge|gargantuan) "
                   r"(?:(?:aberrant|elemental|fey|immortal|natural|shadow) ){1,2}"
                   r"(?:magical )?(?:animate|beast|humanoid))\b", re.I | re.M)
_KINDS = ("animate", "beast", "humanoid")


@dataclass
class Printed:
    """A quest as its page has it."""

    name: str
    kind: str
    xp: int
    #: One way in of several. A party has one of them.
    hook: bool = False
    #: Where on the page it stands.
    at: int = 0
    #: What it pays the whole party, in gold.
    coins: int = 0


#: Gold somebody pays, and not a price or a find.
_GP = re.compile(r"(\d[\d,]*) ?-?gp\b(?! per day)", re.I)
_PAYS = re.compile(r"\b(?:pay(?:s|ing)?|reward\w*|offer\w*|pledg\w+|award\w*|promis\w+)\b", re.I)
_EACH = re.compile(r"\beach\b|\bapiece\b|\bper (?:character|hero|person|PC)\b", re.I)
#: How far from the quest's own line its pay is looked for.
_ROUND = 900


def _pay(near: str, party: int) -> int:
    """The last gold somebody pays in this text, for the whole party."""
    out = 0
    for one in re.split(r"(?<=[.!?”])\s+", " ".join(near.split())):
        if _PAYS.search(one) and (got := _GP.search(one)):
            out = int(got[1].replace(",", "")) * (party if _EACH.search(one) else 1)
    return out


def _coins(page: str, hit: re.Match[str], last: int, party: int) -> int:
    """What a quest pays: beside its XP, or else where somebody offers it, just before.
    `last` is where the quest before it ends. A quest with a heading is told below it."""
    beside, *more = re.split(r"[.!?]\s", page[hit.end():hit.end() + _ROUND], maxsplit=2)
    if more and _PAYS.search(more[0]) and re.match(r"(?:In addition|Also)\b", more[0]):
        beside = f"{beside} {more[0]}"
    if got := _GP.search(beside):
        return int(got[1].replace(",", "")) * (party if _EACH.search(beside) else 1)
    below = page[hit.end():hit.end() + _ROUND]
    if hit["name"].strip():
        cut = [m.start() for shape in _QUESTS for m in shape.finditer(below)]
        return _pay(below[:min(cut, default=len(below))], party)
    return _pay(page[max(last, hit.start() - _ROUND):hit.start()], party)


def quests(page: str, party: int = 5, before: str = "") -> list[Printed]:
    """Every quest a page prints under a heading or on a line of its own.

    `before` is the page before it, whose hooks may run on over this one.
    """
    out: list[Printed] = []
    for shape in _QUESTS:
        last = 0
        for m in shape.finditer(page):
            kind = (m["kind"] or "major").lower()
            xp = int(re.sub(r"\D", "", m["xp"]))
            hook = not m["name"] and bool(
                _HOOK.search(page[:m.start()]) or _HOOK.search(before))
            out.append(Printed(" ".join(m["name"].split()), kind,
                               xp * party if xp < _LEAST[kind] else xp, hook,
                               m.start(), _coins(page, m, last, party)))
            last = m.end()
    return out


def _words(name: str) -> set[str]:
    """The words of a name, with one rat the same as three rats, and one elf as three elves."""
    return {re.sub(r"(?:ves?|fe?)$", "v", w)[:5].rstrip("s")
            for w in re.findall(r"[a-z]{3,}", name.lower())}


def misread(name: str, page: str) -> str:
    """The name as its card spells it, where the scan got one letter of it wrong, or `""`."""
    out = set()
    for line in page.splitlines():
        if not (hit := _LEVEL.search(line)):
            continue
        for right in re.findall(r"[A-Za-z]{3,}", line[:hit.start()]):
            for wrong in re.findall(r"[A-Za-z]{3,}", name):
                a, b = right.lower(), wrong.lower()
                if len(a) == len(b) and sum(x != y for x, y in zip(a, b, strict=True)) == 1:
                    said = re.sub(rf"\b{wrong}\b", right if wrong[0].isupper() else a, name)
                    # All of the name, or another foe a letter away would do.
                    if _words(said) == _words(line[:hit.start()]):
                        out.add(said)
    return out.pop() if len(out) == 1 else ""


def _card(name: str, page: str) -> tuple[str, int, str]:
    """The rank, the XP and the size and kind on the foe's own card, or nothing of each when no
    card is surely theirs."""
    mine, found, lines = _words(name), {}, page.splitlines()
    for n, line in enumerate(lines):
        if not (hit := _LEVEL.search(line)) or not mine:
            continue
        # A long name runs on, and "Name, what they are" is them by the name alone.
        named = line[:hit.start()]
        theirs = min(map(_words, (named, named.split(",")[0], " ".join(
            [named, *lines[n + 1:n + 2]]))), key=lambda w: len(w ^ mine))
        if mine <= theirs or (theirs <= mine and len(theirs) > 1):
            minion = re.search(r"\bminion\b", line[hit.start():], re.I)
            under = list(takewhile(lambda x: not _LEVEL.search(x), lines[n + 1:n + 4]))
            paid = _PAID.search(" ".join(lines[n:n + 3]))
            big = _SIZE.search("\n".join(under))
            found.setdefault(len(mine ^ theirs), set()).add((
                "minion" if minion else (hit[1] or "standard").lower(),
                int(paid[1].replace(",", "")) if paid else 0, big[1].lower() if big else ""))
    best = found.get(min(found, default=0), set())
    return next(iter(best)) if len(best) == 1 and min(found) < 2 else ("", 0, "")


def rank(name: str, page: str) -> str:
    """The rank in the foe's own heading, or `""` when no heading is surely theirs."""
    return _card(name, page)[0]


def size(name: str, page: str) -> str:
    """How big the foe's own card says it is, where whoever stands in for it by name is
    another size or nobody does by name. `""` when no card is surely theirs, or when the card
    has another kind of creature than we know by that name: then the book mixed up its lines.
    #2481."""
    said, ref = _card(name, page)[2].split(), cast_list.find_by_name(name)
    if not said:
        return ""
    row = game().execute("SELECT keywords FROM monster WHERE ref = ?", (ref,)).fetchone()
    ours = {w for w in _KINDS if row and w in row[0]}
    if ref and (Size(said[0]).squares == cast_list.biggest([ref])
                or (ours and said[-1] not in ours)):
        return ""
    return said[0]


def fights(page: str) -> list[int]:
    """What each encounter headed on this page is worth. #2605."""
    return list(dict.fromkeys(int(x.replace(",", "")) for x in _HEADED.findall(page)))


def worth(foes: list[dict[str, Any]], page: str, over: str = "",
          alone: bool = True) -> int:
    """What a fight pays by its page, or 0 when the page doesn't say. #2552.

    The heading's figure counts the traps too, so it goes first. Where the import made
    two fights of the page (`alone` is false) each is worth what its own foes' cards say.
    """
    if alone and len(whole := {got.replace(",", "") for got in _TOTAL.findall(page)}) == 1:
        return int(whole.pop())
    each = [_card(f["name"], f"{page}\n{over}")[1] for f in foes]     # often overleaf
    return sum(x * f.get("count", 1) for x, f in zip(each, foes, strict=True)
               ) if all(each) else 0


_US = re.compile(r"\b(?:PCs?|characters?|adventurers?|party|intruders?)\b", re.I)
#: The party may come up on them unseen, by the page.
_NEAR = re.compile(r"\b(?:approach|enter|near|notic|unobserved|cautious)", re.I)
_FIRST = re.compile(r"\bthey gain a surprise round", re.I)
#: They come up on the party, and this is what notices it.
_SPOT = re.compile(
    r"passive Perception (?:score )?of (?P<passive>\d+) or (?P<way>higher|lower)"
    r"|Perception check DC (?P<dc>\d+)|DC (?P<dc2>\d+) Perception check", re.I)
_CAUGHT = re.compile(r"\b(?:surprised|unaware|surprise round)\b", re.I)


def surprise(page: str) -> dict[str, Any]:
    """Who may catch whom, as a scene's `ambush` or its `sneak`, or `{}`."""
    creep = False
    for one in re.split(r"(?<=[.!?])\s+", " ".join(page.split())):
        if not _US.search(one):
            continue
        if (hit := _SPOT.search(one)) and _CAUGHT.search(one):
            if hit["passive"]:
                return {"ambush": {"dc": int(hit["passive"]) + (hit["way"].lower() == "lower"),
                                   "passive": True}}
            return {"ambush": {"dc": int(hit["dc"] or hit["dc2"])}}
        creep |= bool(_FIRST.search(one) or (
            "Stealth" in one and _NEAR.search(one) and "against the characters" not in one))
    return {"sneak": True} if creep else {}


_LIT = re.compile(r"Illumination ?: *([^.]*)", re.I)
_HOW = re.compile(r"\b(?P<bright>bright(?:ly)?)\b|\b(?P<dim>dim(?:ly)?)\b|\bdark|\bnone\b", re.I)
#: The ground words for it. A bright room needs none.
DARK, DIM, BRIGHT = "darkness", "dim light", "bright"


def light(page: str) -> str:
    """How light a fight's page says it is, or `""` where it doesn't, or says two things.

    The first word counts: "bright light in the hall, dim behind it" is a bright room.
    """
    said = set()
    for line in _LIT.findall(" ".join(page.split())):
        # "Locations 3, 5 and 6 are dark" is about a whole book's rooms.
        if (hit := _HOW.search(line)) and not re.match(r"locations?\b|areas? \d", line, re.I):
            said.add(BRIGHT if hit["bright"] else DIM if hit["dim"] else DARK)
    return said.pop() if len(said) == 1 else ""


def lit(scene: dict[str, Any]) -> str:
    """How light the scene has it."""
    return next((w for w in (DARK, DIM) if w in scene.get("terrain", ())), BRIGHT)


_ON = re.compile(r"\b(?:mounted (?:on|atop)|astride|rides?(?: on| atop)?|riding(?: on| atop)?)"
                 r" (?:the|an?|his|her|its|their|one of the) ([^.,;:()]*)", re.I)
#: What could be, or is over.
_NOT_YET = re.compile(r"\b(?:if|unless|may|might|could|can|no longer|once|used to)\b", re.I)


def riders(foes: list[dict[str, Any]], page: str) -> dict[str, str]:
    """Who the page has on whose back as the fight begins, both by their foe's name. #2392."""
    found: dict[str, str] = {}
    for one in re.split(r"(?<=[.!?])\s+", " ".join(page.split())):
        if not (hit := _ON.search(one)) or _NOT_YET.search(one[:hit.start()]):
            continue
        under = _words(" ".join(hit[1].split()[:4]))
        down = {f["name"] for f in foes if _words(f["name"]) & under}
        # The nearest one named before it: a heading may stand in front of the sentence.
        up: set[str] = set()
        for word in reversed(re.findall(r"[A-Za-z]{3,}", one[:hit.start()])):
            if up := {f["name"] for f in foes if _words(f["name"]) & _words(word)} - down:
                break
        if len(up) == len(down) == 1:
            found.setdefault(*up, *down)
    return found


def mount_up(foes: list[dict[str, Any]], page: str) -> list[str]:
    """Puts those riders up, with a mount for each and the rest of them on foot."""
    said = []
    if any(f.get("rides") for f in foes):
        return said
    for who, beast in riders(foes, page).items():
        here = [f for f in foes if not (f.get("arrives") or f.get("goes_after"))]
        backs = sum(f.get("count", 1) for f in here if f["name"] == beast)
        foe = next((f for f in here if f["name"] == who), None)
        if foe is None or not backs:
            continue
        if (rest := foe.get("count", 1) - backs) > 0:
            foes.insert(foes.index(foe) + 1, {**foe, "count": rest})
            foe["count"] = backs
        foe["rides"] = beast
        said.append(f"{who} rides {beast}")
    return said


def called(foes: list[dict[str, Any]]) -> list[str]:
    """Takes out those another foe here calls in by itself, or they would come twice: a
    page lists them with the rest and says elsewhere that they aren't there yet. #2031."""
    refs = {id(f): cast_list.find_by_name(f["name"]) for f in foes}
    by = {whom: f["name"] for f in foes for whom in cast_list.calls(refs[id(f)])}
    out = [f for f in foes if refs[id(f)] in by]
    foes[:] = [f for f in foes if refs[id(f)] not in by]
    return [f"{f.get('count', 1)} {f['name']} left out: {by[refs[id(f)]]} calls them in"
            for f in out]


def put_right(raw: dict[str, Any], page_text: Callable[[int], str],
              say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with every foe the rank its own heading gives it, every fight
    as light as its page has it, and with what the page says of surprise on a fight that
    has nothing yet. #2404."""
    fights = Counter(n for s in raw["scenes"] if s["kind"] == "combat" for n in _pages(s))
    for scene in raw["scenes"]:
        text = "\n".join(page_text(n) for n in _pages(scene))
        over = page_text(_pages(scene)[-1] + 1) if _pages(scene) else ""
        for foe in scene.get("foes", ()):
            # A name we know a creature by is no misreading: a rat is not a bat. #2582.
            if not rank(foe["name"], f"{text}\n{over}") and not cast_list.find_by_name(
                    foe["name"]) and (said := misread(foe["name"], f"{text}\n{over}")):
                say(f"{foe['name']} is {said} by the page")
                foe["name"] = said
            said = rank(foe["name"], f"{text}\n{over}")            # often overleaf
            if said and said != foe.get("rank", "standard"):
                say(f"{foe['name']} is {said} by the page, not {foe.get('rank', 'standard')}")
                foe["rank"] = said
        for foe in scene.get("foes", ()):
            if not foe.get("size") and (big := size(foe["name"], f"{text}\n{over}")):
                say(f"{foe['name']} is {big} by the page")
                foe["size"] = big
        # With a price of its own a fight is fielded whole, and not cut to our budget.
        if scene["kind"] == "combat" and not scene.get("xp") and (
                paid := worth(scene.get("foes") or [], text, over,
                              all(fights[n] == 1 for n in _pages(scene)))):
            scene["xp"] = paid
        if scene["kind"] == "combat" and (how := light(text)) and how != lit(scene):
            say(f"{scene['name']}: {how} by the page, not {lit(scene)}")
            scene["terrain"] = [w for w in scene.get("terrain", ()) if w not in (DARK, DIM)] + (
                [] if how == BRIGHT else [how])
        if scene["kind"] == "combat":
            for line in called(scene.get("foes") or []):
                say(f"{scene['name']}: {line}")
            # How they fight is overleaf too. Both must be foes here, so it can't mislead.
            for line in mount_up(scene.get("foes") or [], f"{text}\n{over}"):
                say(f"{scene['name']}: {line}")
        # Whoever provokes a fight isn't creeping up on it.
        if scene["kind"] == "combat" and not scene["id"].endswith("-if") and not any(
                scene.get(k) for k in ("ambush", "sneak", "readiness")) and (
                    who := surprise(text)):
            scene.update(who)
            say(f"{scene['name']}: {who}")
    return raw
