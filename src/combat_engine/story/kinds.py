"""Who a page calls by a kind, and who by a name. #2576.

An import takes "Gatekeeper" for a name, and in play they say "I am Gatekeeper". The book
tells the two apart: a kind is written with "a" or "the", in small letters, or more than
one at a time. So those become "the gatekeeper", and `Playing.strangers` leaves them be.
"""
from __future__ import annotations

import re
from typing import Any

#: Where what somebody is stops, and where or how they are begins.
_REST = re.compile(r"\s(?:(?:of|in|at|by|behind|from|with|on|the|for|near)\s|\().*",
                   re.S | re.I)
_AHEAD = r"(?:the|an?|two|three|four|five|six|several|some|these|those|any|each|every|one)"
#: One name in four stands behind an article somewhere ("the Asmiel I knew"), and no more.
SHARE = 3


def head(name: str) -> str:
    """The word that says what they are: "the old man by the door" is a man."""
    return (_REST.sub("", re.sub(
        r"^(?:one of )?(?:the|an?)\s+", "", name, flags=re.I)).split() or [""])[-1]


def _more(word: str) -> str:
    return word[:-3] + "men" if word.endswith("man") else (
        word[:-1] + "ies" if re.search(r"[^aeiou]y$", word) else word + "s")


def _is_kind(what: str, book: str) -> bool | None:
    """Does the book write this as a kind? `None` if it never writes it at all."""
    word = re.escape(what)
    every = len(re.findall(rf"\b{word}\b", book, re.I))
    many = len(re.findall(rf"\b{re.escape(_more(what))}\b", book, re.I))
    if not every + many:
        return None
    ahead = len(re.findall(rf"\b{_AHEAD}\s+{word}\b", book, re.I))
    small = len(re.findall(rf"\b{re.escape(what.lower())}\b", book))
    return (max(ahead, small) + many) * SHARE >= every + many


def _some(what: str, book: str) -> bool:
    """More than one? "Dabus" and "abyss" are one, and the book says "a dabus"."""
    last = head(what)
    if last.endswith("men") and re.search(rf"\b{re.escape(last[:-3])}man\b", book, re.I):
        return True
    return bool(re.search(r"(?:[^s]s|men)$", last)) and not any(
        re.search(rf"\ban?\s+(?:\w+\s+)?{re.escape(x)}\b", book, re.I) for x in {what, last})


def called(name: str, book: str) -> str:
    """The name as it is, or "the gatekeeper" where the book has it for a kind."""
    if re.match(r"(?:the|[Oo]ne|[Ss]ome|[Tt]wo|[Tt]hree|[Ff]our)\s", name):
        return name
    what = re.sub(r"^(?:[Tt]he|[Aa]n?)\s+", "", name)
    if what == name and name[:1].isupper():
        kind = _is_kind(name, book)
        if kind is None:
            kind = _is_kind(head(name), book)
        if not kind:
            return name

    def small(m: re.Match[str]) -> str:
        low = len(re.findall(rf"\b{re.escape(m[0].lower())}\b", book))
        return m[0].lower() if low and low >= len(
            re.findall(rf"\b{re.escape(m[0])}\b", book)) else m[0]
    first = re.sub(r"[^\W\d_]+", small, _REST.sub("", what))
    # One of them does the talking: "the guards says" is no English, and "I" is no guards.
    return f"{'one of ' if _some(what, book) else ''}the {first}{what[len(first):]}"


def put_right(raw: dict[str, Any], pages: list[str], say: Any = print) -> dict[str, Any]:
    """The same adventure, with whoever has no name called by what they are."""
    book = " ".join(" ".join(pages).split())
    said = set()
    for scene in raw["scenes"]:
        now: dict[str, str] = {}
        for npc in scene.get("npcs", ()):
            new = called(npc["name"], book)
            # "A guard" and "Guard" in one scene are two people, and stay so.
            now[npc["name"]] = npc["name"] if new in now.values() else new
        for npc in scene.get("npcs", ()):
            npc["name"] = now[npc["name"]]
        if "to_tell" in scene:
            scene["to_tell"] = [[now.get(who, who), what] for who, what in scene["to_tell"]]
        for way in scene.get("affordances", ()):
            if way.get("who") in now:
                way["who"] = now[way["who"]]
        for was, new in now.items():
            if was != new and was not in said:
                said.add(was)
                say(f"{was!r} is no name: {new!r}")
    return raw
