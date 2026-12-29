"""Turns an imported road into a town, where the book says it is one. #1795.

An import plays the pages in order. This looks for three things a book prints: a sentence
that leaves the order to the players, a numbered list of places, and which encounter each
place names. With all three the scenes of those places are hung on the places, in
`town.Town`'s shape. No model is asked, and with one of them missing nothing is changed.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from . import places, scrub

#: The players choose where to go next, and not a fighter what to do in a turn.
_FREE = re.compile(
    r"\b(?:in )?(?:any|the|whatever) order (?:they|the (?:PCs|characters|heroes|party|players))"
    r"(?: \w+)? (?:want|wants|like|likes|choose|chooses|please|wish)\b", re.IGNORECASE)
_WHO = re.compile(r"\b(?:PCs|characters|heroes|party|players|adventurers)\b", re.IGNORECASE)
#: How far from the list that sentence may stand.
NEAR = 3
#: Fewer places with something to do than this is no town to walk through.
LEAST = 3
_NUMBERED = re.compile(r"\bencounter ([A-Z]?\d{1,2}(?:-\d+)?)\b", re.IGNORECASE)
_ANYWHERE = re.compile(r"\bcan (?:occur|happen|take place) anywhere\b", re.IGNORECASE)
#: The list of names under that sentence.
_BULLET = re.compile(r"^\W*encounter ([A-Z]?\d{1,2}(?:-\d+)?)\b", re.IGNORECASE)
_LIST = re.compile(r"^\s*[^\w\s\"'(]\s*encounter ", re.IGNORECASE)
#: The looks of a place come first on the page, and what goes on there after that.
FIRST = 3
#: What a player may know of a place before they have been there.
_LOOKS = 180

#: About somebody named in a sentence that isn't told, or about a rulebook.
_UNSEEN = re.compile(r"^(?:he|she|his|her)\b|\bhandbook\b", re.IGNORECASE)


def _free(pages: Mapping[int, str], first: int, last: int) -> bool:
    for n in range(first - NEAR, last + NEAR + 1):
        text = " ".join(pages.get(n, "").split())
        for hit in _FREE.finditer(text):
            if _WHO.search(text[max(0, hit.start() - 120):hit.end()]):
                return True
    return False


def _anywhere(pages: Mapping[int, str], first: int, last: int) -> set[str]:
    """The encounters listed under "can occur anywhere"."""
    found: set[str] = set()
    for n in range(first, last + NEAR + 1):
        lines = pages.get(n, "").splitlines()
        for i in range(len(lines)):
            if not _ANYWHERE.search(" ".join(lines[i:i + 2])) or (
                    _ANYWHERE.search(" ".join(lines[i + 1:i + 3]))):
                continue
            begun = False
            for line in lines[i + 1:]:
                hit = _BULLET.match(line)
                if hit:
                    begun = True
                    found.add(hit[1].upper())
                elif begun:
                    break
    return found


def _named(text: str) -> set[str]:
    """The encounters a place's own words speak of, and not a list of them after it."""
    kept = " ".join(x for x in text.splitlines() if not _LIST.match(x))
    return {x.upper() for x in _NUMBERED.findall(kept)}


def looks(text: str, names: Iterable[str]) -> str:
    """What can be seen from outside: nothing of who is there or what happens."""
    names = [n.lower() for n in names if len(n) > 3]
    out = ""
    text = re.sub(r" ?\u00ad\s*|(?<=[a-z])-\s+(?=[a-z])", "", text)
    for one in re.split(r"(?<=[.!?])\s+", " ".join(scrub.seen(text).split()))[:FIRST]:
        if _NUMBERED.search(one) or len(out) + len(one) > _LOOKS:
            break
        if len(one) < 15 or _UNSEEN.search(one) or any(n in one.lower() for n in names):
            continue
        out = f"{out} {one}".strip()
    return out


def titled(name: str) -> str:
    small = {"of", "or", "the", "and", "in", "at", "to"}
    words = name.lower().split()
    return " ".join(w if n and w in small else w[:1].upper() + w[1:] for n, w in enumerate(words))


def leads(at: Mapping[str, dict[str, Any]], one: str, two: str) -> None:
    """Scene `two` comes after `one`, and after whatever is a turn of `one`."""
    was = next(iter(at[one].get("exits", ())), "")
    at[one]["exits"] = [two] if two else []
    aside = at.get(f"{one}-if")
    if aside and aside.get("exits") == [was]:
        aside["exits"] = [two] if two else []
    for act in at[one].get("affordances", ()):
        if was and act.get("leads_to") == was:
            act["leads_to"] = two


def towned(raw: dict[str, Any], pages: Mapping[int, str], outline: Iterable[Mapping[str, Any]],
           say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with a `town`, or as it was."""
    at = {s["id"]: s for s in raw["scenes"]}
    road, on = [], raw["start"]
    while on and on not in road:
        road.append(on)
        on = next(iter(at[on].get("exits", ())), "")

    def page(sid: str) -> int:
        return int(str(at[sid].get("_pages", "0")).split("-")[0])

    #: Where each numbered encounter begins, and where the next heading does.
    heads = sorted((int(h["page"]), str(h["title"])) for h in outline)
    starts = {}
    for k, (n, title) in enumerate(heads):
        if hit := re.match(r"\s*encounter ([A-Z]?\d{1,2}(?:-\d+)?)\b", title, re.IGNORECASE):
            starts[hit[1].upper()] = (n, next((m for m, _ in heads[k + 1:] if m > n), 10 ** 6))
    parts = {num: here for num, (lo, hi) in starts.items() if (here := [
        s for s in road if lo <= page(s) < hi and at[s]["kind"] != "rest"])}
    for listed in places.listed(pages):
        first, last = listed[0].page, listed[-1].page
        if not _free(pages, first, last):
            continue
        roams = _anywhere(pages, first, last) & {*parts}
        named = [_named(place.text) & {*parts} - roams for place in listed]
        homes: list[list[str]] = [[] for _ in listed]
        #: Who else speaks of what is at a place: that is how the party hears of it.
        told: dict[int, set[str]] = {}
        for n in sorted({n for some in named for n in some}, key=lambda n: road.index(parts[n][0])):
            by = [k for k, some in enumerate(named) if n in some]
            # Where it is the only one, and not where the last one points on to it.
            home = min(by, key=lambda k: (len(named[k]), k))
            homes[home].append(n)
            told.setdefault(home, set()).update(
                m for k in by if k != home for m in named[k] if m != n)
        taken = {n for mine in homes for n in mine} | roams
        if sum(map(bool, homes)) < LEAST:
            continue
        housed = [n for mine in homes for n in mine]
        spots = [road.index(parts[n][0]) for n in housed]
        begin = min(spots)
        end = max(road.index(parts[n][-1]) for n in housed)
        # On the road among them, with no place of its own: it finds the party somewhere.
        between = [n for n in parts if n not in taken
                   and begin < road.index(parts[n][0]) < end]
        roams |= {*between}
        inside = {s for n in (*housed, *roams) for s in parts[n]}
        before = [s for s in road[:begin] if s not in inside and at[s]["kind"] != "rest"]
        after = [s for s in road[end + 1:] if s not in inside and at[s]["kind"] != "rest"]
        if not before or not after:
            say(f"p{first}: a town, but the import has no way in or out of it")
            continue
        rest = [s for s in road if at[s]["kind"] == "rest"
                and road.index(before[-1]) < road.index(s) < road.index(after[0])]
        lost = [s for s in road[begin:end + 1] if s not in inside and at[s]["kind"] != "rest"]
        names = {n["name"] for s in raw["scenes"] for n in s.get("npcs", ())} | {
            f["name"] for s in raw["scenes"] for f in s.get("foes", ())}
        # The road goes through one part after the other: what belongs together stays so.
        order = [s for n in sorted((*housed, *roams), key=lambda n: road.index(parts[n][0]))
                 for s in parts[n]]
        gone = {*rest, *lost, *(f"{s}-if" for s in lost)}
        outside = [s for s in road if s not in inside and s not in gone]
        way_in = outside.index(before[-1]) + 1
        whole = [*outside[:way_in], *order, *outside[way_in:]]
        for one, two in zip(whole, [*whole[1:], ""], strict=True):
            leads(at, one, two)
        raw["scenes"] = [s for s in raw["scenes"] if s["id"] not in gone]
        raw["start"] = whole[0]
        raw["town"] = {
            "name": "The town", "opens": before[-1], "out": after[0],
            "out_says": "Go on from here, and leave the rest behind.",
            # Which of them the party came for is more than the list says: all of them.
            "needs": [parts[n][0] for n in housed],
            "places": [{
                "id": str(place.number),
                "name": titled(place.name) + (f" ({titled(place.other)})" if place.other else ""),
                "looks": looks(place.text, names) or "You know only where it is.",
                "scenes": [parts[n][0] for n in mine],
                "told_by": [parts[m][0] for m in sorted(told.get(k, ())) if m not in mine]}
                for k, (place, mine) in enumerate(zip(listed, homes, strict=True))],
            "roaming": [parts[n][0] for n in sorted(roams, key=lambda n: road.index(parts[n][0]))]}
        say(f"p{first}: a town of {len(listed)} places, {sum(map(bool, homes))} with something to "
            f"do; {len(roams)} that can happen anywhere"
            + (f"; not in it: {', '.join(at[s]['name'] for s in lost)}" if lost else ""))
        break
    return raw
