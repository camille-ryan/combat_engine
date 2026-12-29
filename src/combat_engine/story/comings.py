"""Who comes into an imported fight late, and who leaves it alive. #2068.

A model reads the fight's pages once for each question. It finds most of it and makes
little up, but it is loose with numbers and names, so its answer only points: the sentence
has to be on the page, the name in the fight, and a number in the sentence. What can't be
set that way is left as it was, and said.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .gist import _pages
from .ground import ground

if TYPE_CHECKING:
    from . import llm

#: **Verbatim literals**, both. Asked about every foe by name, or a sentence at a time, the
#: same model found no more and made up three to ten times as much.
LATER = """\
You help run a fantasy adventure. The page is the secret notes of the person running one fight, and below it stands who is in this fight in all. Some of them may not be there when it starts. Find those who come into it later.

Look for sentences such as "in the second round ... arrive", "if they hear fighting, ... come to help", "the noise brings ...", "when ... opens the door, ... rush out", "one more appears each round".

Leave out anyone who is there from the start, even if they are hidden, asleep or in another corner of the same place. Leave out creatures from other fights that are not in the list. Leave out what the page says could happen on another day.

For each group that comes later:
sentence  the sentence that says so, copied from the page
who       their name in the list
count     how many of them come at that moment
how       "round" when the page names the round, "noise" when they come because they hear or see the fight, are called or are warned, "event" when something else brings them: a door opened, a line crossed, somebody hurt, a die rolled. "start" when they are there from the start after all
round     the round in which they come: the one the page names. When the page names none, 2 if they are near and 3 if they are farther away. 0 for "event" and "start"

Most fights have nobody who comes later. Then the list is empty.
Reply with only JSON: {"comes": [...]}
"""  # noqa: E501

STOPS = """\
You help run a fantasy adventure. The page is the secret notes of the person running one fight, and below it stands who is in this fight. Most of them fight to the death. Find those who stop before that: they run away for good, or they give up.

Look for sentences such as "flees when bloodied", "if only one is left, he surrenders", "once their leader falls, they try to escape", "begs for mercy when reduced to 20 hit points".

Leave out anyone who only steps back and goes on fighting, who moves to a better place, or who runs in a round to fetch help and comes back. Leave out anyone the page says fights to the death.

For each group that stops:
sentence  the sentence that says so, copied from the page
who       their name in the list
how       "runs" or "gives up"
when      "hurt" when it is their own wounds, "few left" when most of their side is down or things look hopeless, "somebody dies" when it is the fall of one the page names, "talked round" when it is only because the heroes talk or threaten, "never" when they do not stop after all
number    for "hurt" the hit points the page names, or 0 for bloodied. For "few left" how many are left when they stop, or 0 when the page does not say. Else 0
whose     for "somebody dies" the name of the one who falls, else ""

Many fights have nobody who stops. Then the list is empty.
Reply with only JSON: {"stops": [...]}
"""  # noqa: E501

_WHO = {"sentence": {"type": "string"}, "who": {"type": "string"}}


def _schema(name: str, more: dict[str, Any]) -> dict[str, Any]:
    fields = {**_WHO, **more}
    return {"type": "object", "required": [name], "properties": {name: {
        "type": "array", "items": {"type": "object", "required": list(fields),
                                   "properties": fields}}}}


_ASKS = {
    "comes": (LATER, _schema("comes", {
        "count": {"type": "integer"},
        "how": {"type": "string", "enum": ["round", "noise", "event", "start"]},
        "round": {"type": "integer"}})),
    "stops": (STOPS, _schema("stops", {
        "how": {"type": "string", "enum": ["runs", "gives up"]},
        "when": {"type": "string", "enum": ["hurt", "few left", "somebody dies",
                                            "talked round", "never"]},
        "number": {"type": "integer"}, "whose": {"type": "string"}})),
}

#: `(which question, the page and who is in the fight) -> what was found`.
Ask = Callable[[str, str], "list[dict[str, Any]] | None"]

#: More of a page than this, and the model loses the list of names at its end.
_MOST = 9000
#: Nobody is asked about a page with none of these words on it.
_COMES = re.compile(
    r"\b(?:arriv\w+|joins?|reinforce\w*|rounds?|roll\w* initiative|enters?|running|rush\w*"
    r"|bursts?|emerges?|appears?|hears?|sounds? of|investigat\w+|alert\w*|warn\w*|call\w*"
    r"|awak\w+|animat\w+|rises?|come)\b", re.I)
_STOPS = re.compile(
    r"\b(?:flees?|fleeing|retreat\w*|surrenders?|escapes?|runs? (?:away|off|for)|makes a run"
    r"|gives? up|begs?|mercy|withdraws?|abandons?|yields?|defeat|stops? (?:fighting|attacking)"
    r"|scatters?|until \w+ dies)\b", re.I)
#: Gone from where they stood, and still in the fight.
_STAYS = re.compile(r"\b(?:take up|returns?|returning|out of harm|better position)\b", re.I)
_NEXT = re.compile(r"\bencounter level \d", re.I)
_NUMBERS = {w: n for n, w in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"], 1)} | {
        "last": 1, "single": 1, "alone": 1}
#: No fight here is still going much later than this.
_LAST_ROUND = 10


def reader(role: llm.Role) -> Ask:
    """What the model finds, or `None` when it doesn't answer."""
    from . import llm

    def ask(which: str, body: str) -> list[dict[str, Any]] | None:
        system, schema = _ASKS[which]
        try:
            got = llm.structured(role, [{"role": "system", "content": system},
                                        {"role": "user", "content": body}],
                                 schema, tag="comings")
        except llm.NoModel:
            return None
        return [x for x in got.get(which, ()) if isinstance(x, dict)]

    return ask


def _words(name: str) -> set[str]:
    return {w[:5].rstrip("s") for w in re.findall(r"[a-z]{3,}", name.lower())}


def _named(who: str, foes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The lines of this fight that the model's name is for. The nearest name only."""
    said = _words(who)
    near = {id(f): len(_words(f["name"]) ^ said) for f in foes
            if said and (said <= _words(f["name"]) or _words(f["name"]) <= said)}
    return [f for f in foes if id(f) in near and near[id(f)] == min(near.values())]


def _counted(quote: str) -> set[int]:
    """The numbers a sentence has in it, as figures or as words."""
    return {int(n) for n in re.findall(r"\d+", quote)} | {
        n for w, n in _NUMBERS.items() if re.search(rf"\b{w}\b", quote, re.I)}


def _said(got: dict[str, Any], page: str, shape: re.Pattern[str]) -> str:
    """The sentence as the page has it, or `""` when it isn't there or is about nothing."""
    found = ground(str(got.get("sentence", "")), page)
    return " ".join(found[0].split()) if found and shape.search(found[0]) else ""


def late(foes: list[dict[str, Any]], found: list[dict[str, Any]], page: str,
         say: Callable[[str], None]) -> None:
    """Gives those lines the round they come in, a part of a line as a line of its own."""
    was = [dict(f) for f in foes]
    for got in found:
        quote = _said(got, page, _COMES)
        if not quote or got["how"] == "start":
            continue
        lines = [f for f in _named(got["who"], foes) if not set(f) & {
            "at", "when", "every", "rides", "arrives", "goes_after"}]
        if not lines:
            continue
        if got["how"] == "event":
            say(f"{lines[0]['name']} should come later, and is there from the start: {quote}")
            continue
        at = got["round"] if got["how"] == "round" else 3 if got["round"] > 2 else 2
        if not 2 <= at <= _LAST_ROUND:
            continue
        foe, some = lines[0], got["count"]
        if 0 < some < foe.get("count", 1):
            foe["count"] -= some
            foes.insert(foes.index(foe) + 1, {**foe, "count": some, "at": at})
        else:
            foe["at"] = at
        say(f"{some or foe.get('count', 1)} {foe['name']} come in round {at}: {quote}")
    if foes and all("at" in f for f in foes):
        say("nobody would be there as the fight begins, so all of them are")
        foes[:] = was


def leaving(foes: list[dict[str, Any]], found: list[dict[str, Any]], page: str,
            say: Callable[[str], None]) -> None:
    """Gives those lines the moment they run or give up."""
    heads = sum(f.get("count", 1) for f in foes)
    for got in found:
        quote = _said(got, page, _STOPS)
        if not quote or _STAYS.search(quote):
            continue
        there, number = _counted(quote), got["number"]
        until: dict[str, Any] = {}
        if got["when"] == "hurt":
            if re.search(r"\bhit points?\b|\bhp\b", quote, re.I) and number in there and number > 1:
                until = {"hp": number}
            elif re.search(r"\b(?:bloodied|wounded|hurt)\b", quote, re.I):
                until = {"bloodied": True}
        elif got["when"] == "few left":
            until = {"left": number if number in there and number < heads else
                     max(1, heads // 3)}
        elif got["when"] == "somebody dies" and (dead := _named(got["whose"], foes)):
            until = {"fallen": {dead[0]["name"]: sum(
                f.get("count", 1) for f in dead if f["name"] == dead[0]["name"])}}
        for foe in _named(got["who"], foes) if until else ():
            if "quits" in foe or foe["name"] in until.get("fallen", ()):
                continue
            foe["quits"] = {"when": [until], "how": "runs" if got["how"] == "runs" else "yields"}
            say(f"{foe['name']} {foe['quits']['how']} at {until}: {quote}")


def put_in(raw: dict[str, Any], page_text: Callable[[int], str], ask: Ask,
           say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure, its foes coming and going as the pages have it."""
    for scene in raw["scenes"]:
        foes, pages = scene.get("foes") or [], _pages(scene)
        if scene["kind"] != "combat" or not foes or not pages:
            continue
        text = "\n".join(page_text(n) for n in pages)
        if not _NEXT.search(over := page_text(pages[-1] + 1)):
            text += "\n" + over
        text = text[:_MOST]
        many: dict[str, int] = {}
        for f in foes:
            many[f["name"]] = many.get(f["name"], 0) + f.get("count", 1)
        body = f"THE PAGE:\n{text}\n\nWHO IS IN THIS FIGHT:\n" + "\n".join(
            f"- {n} x {name}" for name, n in many.items())

        def tell(line: str, here: str = scene["name"]) -> None:
            say(f"{here}: {line}")

        # Leaving goes first: a part of a line that comes later leaves as the rest does.
        if _STOPS.search(text):
            leaving(foes, ask("stops", body) or [], text, tell)
        if _COMES.search(text):
            late(foes, ask("comes", body) or [], text, tell)
    return raw
