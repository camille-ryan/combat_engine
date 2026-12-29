"""A skill challenge as a page prints it. #2500.

The books print one in a fixed shape: how hard it is, the skills by name, and then each
with its number, how often it counts and what it does. The first of them have the numbers
inside the sentences, and say "twelve successes before six failures". So no model is needed, and one
that was asked made plain talk of it.

What a skill turns up is told to whoever succeeds and never in what they can try: that
the miller is afraid is the prize, not the idea.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from difflib import get_close_matches
from typing import Any

from combat_engine.dc import dc

from .gist import _pages
from .module import complexity_table

#: What somebody would type to try it. In our words, since the page's are about what comes
#: of it.
TRY = {
    "acrobatics": "tumble, balance, squeeze through",
    "arcana": "draw on what you know of magic, study the magic here",
    "athletics": "climb, jump, swim, force a way",
    "bluff": "lie, make something up, put them off the scent",
    "diplomacy": "persuade them, bargain, speak politely",
    "dungeoneering": "draw on what you know of caves and old buildings, find the way below ground",
    "endurance": "push on, hold out, carry on through it",
    "heal": "tend somebody, look at the wound",
    "history": "recall the old stories, tell what you know of the past",
    "insight": "read them, work out what they really want",
    "intimidate": "threaten them, stare them down",
    "nature": "find a path outdoors, read the weather, the land and its beasts",
    "perception": "look around, listen, watch for trouble",
    "religion": "draw on what you know of gods and rites, pray",
    "stealth": "go quietly, hide, keep out of sight",
    "streetwise": "ask around, use what you know of towns",
    "thievery": "pick, disarm or tamper with it, use quick fingers",
}
_SCANNED = str.maketrans({"I": "1", "l": "1", "i": "1", "S": "5", "O": "0", "o": "0"})
_START = re.compile(r"^\W*complexity\W{0,3}\s*(?:(?P<n>[\dIl])\b|"
                    r"(?P<wins>\w+) successes before (?P<losses>\w+) failures)[^\n]*", re.I | re.M)
_COUNT = {w: n for n, words in enumerate((
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve"), 1) for w in (words, str(n))}
_LOSSES = re.compile(r"before\s+(\w+)\s+failures", re.I)
_LEVEL = re.compile(r"^\W*level\W{0,3}\s*(\d+)\b", re.I | re.M)
_FIRST = re.compile(r"^\W*primary skills?\W*:", re.I | re.M)
_SECOND = re.compile(r"^\W*(?:secondary|other) skills?\W*:", re.I | re.M)
#: "Stealth (DC 12; maximum 1 success): ..."
_ENTRY = re.compile(
    r"^\W*(?P<name>[A-Z][\w.!]{2,16}(?:(?:,? (?:or|and)|,) [A-Z]\w{2,16})*)\s*"
    r"(?:\(\s*(?:DC\s*(?P<dc>[\dIlSO]{1,2})|(?P<band>easy|moderate|hard) DCs?)\b(?P<more>[^)]*)\)"
    r"\s*[:;]|:(?=\s*use of this skill))", re.M | re.I)
_ONE = "|".join(TRY)
#: "Arcana or History: ...", its number somewhere in what follows.
_OLDER = re.compile(rf"^\W*(?P<name>(?:{_ONE})(?:(?:,? (?:or|and)|,) (?:{_ONE}))*)\s*:",
                    re.M | re.I)
_WITHIN = re.compile(r"\bDC\s*(\d+)", re.I)
_AT_MOST = re.compile(r"(?:no more than|only|maximum(?: of)?) (\w+)\s+success", re.I)
#: A line the printer left on the page.
_FOOT = re.compile(r"^.*\.indd\b.*$", re.M)
#: Whatever else the block prints under a word of its own, or a heading, ends an entry.
_OTHER = re.compile(r"^\W*(?:success|failure|special|skill alterations|target|attack|setup|"
                    r"success/failure)\W*:|^\W*(?=[^\n]* )(?:[A-Zl][A-Z0-9'l]*[ :]*){2,}\W*$|"
                    r"^[^\n]*single-use terrain", re.M)
_OTHER_I = re.compile(r"^\W*(?:success|failure|special|skill alterations|setup|reward)\W*:"
                      r"|^conclusion\W*$",
                      re.I | re.M)
_CAP = re.compile(r"maxim\w+\s+([\dIl]+)\s+success", re.I)
_ACTION = re.compile(r"\b(standard|move|minor)\s+action", re.I)
#: How it counts, which the DM reads and nobody is told.
_RULE = re.compile(r"[+\u2212-]\d|\b(?:DCs?|checks?|success\w*|failures?|skills?|bonus|penalty|"
                   r"party gains|used? once|counts? (?:double|as)|squares?|players?|you|DM)\b",
                   re.I)
_WHO = re.compile(r"^(?:the|a|an|this|each)?\s*(?:characters?|adventurers?|hero(?:es)?|PCs?|"
                  r"party)\s+(?:\w+ly\s+)?(?:can\s+)?", re.I)
#: "finds a boat, and grants a +2 bonus": the first half is worth telling.
_AND_COUNTS = re.compile(r",? (?:and|which|granting) (?:grants? )?(?:a |the )?[+\u2212-]?\d[^.]*|"
                         r",? and gain(?:s|ing) (?:a|1|one) success")
#: The page talks to the DM. This is read to the players.
_ONE_OF = re.compile(r"\b(?:the|a|an|this|each) (?:character|adventurer|hero|PC)\b(?!['\u2019])",
                     re.I)
#: They learn it by succeeding.
_LEARNT = re.compile(r"(?:understands?|realizes?|learns?|senses?|notices?|spots?|sees|recalls?|"
                     r"remembers?|deduces?|determines?|knows?|recounts?|discovers?|finds?|"
                     r"figures?)\b", re.I)
_FAILS = re.compile(r"(?:use of|using) this skill (?:earns|counts as|is|causes|results in)"
                    r"\W+(?:a|an|1)[\w ]*failure", re.I)
_CANCELS = re.compile(r"cancels? (?:1|one|a) failure", re.I)
#: "A PC can gain a success with ...": it counts, whichever list it stands in.
_SCORES = re.compile(r"\bgains? (?:a|one) success\b", re.I)
#: "On the first failure with this skill, the PCs can no longer use it."
_ONE_MISS = re.compile(r"first failure with this skill", re.I)
_ALIKE = 0.6
#: "Moderate DC", in a challenge for any level: the row says nothing, and the party's counts.
BY_PARTY = -1
_BARELY = 0.35


def _skill(word: str, among: Iterable[str] = TRY, alike: float = _ALIKE) -> str:
    """The skill a word is, through a poor scan: `InsilJht`."""
    plain = re.sub(r"[^a-z]", "", word.lower().translate({ord("0"): "o", ord("1"): "l"}))
    return next(iter(get_close_matches(plain, [*among], 1, alike)), "") if plain else ""


def _said(text: str) -> tuple[str, str]:
    """`(what they do, what is told of it)` out of an entry's own words."""
    text = re.sub(r"\u00ad\s*", "", text)
    text = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", text)
    text = _AND_COUNTS.sub("", re.sub(r" (?=[.,;!?])", "", " ".join(text.split())))
    told = [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"\u201c])", text)
            if s.endswith((".", "!", "?")) and not _RULE.search(s)]
    first = told[0].strip() if told else ""
    does = _WHO.sub("", first)
    return ("" if does == first or _LEARNT.match(does) else does.rstrip(".").strip(),
            _ONE_OF.sub(lambda m: "One of you" if m[0][0].isupper() else "one of you",
                        " ".join(s.strip() for s in told[:2])))


def _named(text: str) -> list[str]:
    """The skills in a list that ends with the first full stop at a line's end."""
    line = re.sub(r"\s*[\u00ad-]\s*\n\s*", "", re.split(r"\.\s*(?:\n|$)", text, maxsplit=1)[0])
    return [s for w in re.findall(r"[A-Z]\w{3,}", line) if (s := _skill(w))]


def _entries(body: str) -> list[tuple[re.Match[str], str]]:
    """Each skill's own heading, and the words under it."""
    marks = [*_ENTRY.finditer(body)] or [*_OLDER.finditer(body)]
    out = []
    for n, m in enumerate(marks):
        ends = [shape.search(body, m.end()) for shape in (_OTHER, _OTHER_I, _SECOND)]
        stops = [x.start() for x in (*marks[n + 1:n + 2], *ends) if x]
        out.append((m, body[m.end():min(stops, default=m.end() + 900)]))
    return out


def _row(skill: str, number: int, said: str, more: str) -> dict[str, Any]:
    does, told = _said(said)
    row: dict[str, Any] = {"skill": skill, **({} if number == BY_PARTY else {"dc": number}),
                           "what": "; ".join(x for x in (TRY[skill], does) if x)}
    if told:
        row["win"] = told
    if act := _ACTION.search(more):
        row["action"] = act[1].lower()
    return row


def read(text: str, over: str = "") -> dict[str, Any] | None:
    """The challenge a page prints, as a scene's own fields, or `None`. `over` is the next
    page, where it may go on.

    `None` too when a skill has no number, or one on the page's own list isn't found: a
    challenge with a hole in it is worse than the talk it was.
    """
    text = _FOOT.sub("", text).replace("\ufffe", "\u00ad")
    over = _FOOT.sub("", over).replace("\ufffe", "\u00ad")
    if not (start := _START.search(text)) or not (first := _FIRST.search(text, start.end())):
        return None
    if start["n"]:
        hard = int(start["n"].translate(_SCANNED))
        few = _LOSSES.search(text, start.start(), first.start())
        losses = _COUNT.get(few[1].lower(), 0) if few else 0
        losses = 0 if losses == 3 else losses       # the usual number
    else:
        wins, losses = (_COUNT.get(start[k].lower(), 0) for k in ("wins", "losses"))
        hard = next((c for c, row in complexity_table().items() if row[0] == wins), 0)
    level = [*_LEVEL.finditer(text, max(0, start.start() - 200), start.start())]
    level = int(level[-1][1]) if level else 0
    body = f"{text[first.end():]}\n{over}"
    if another := _START.search(body):
        body = body[:another.start()]
    second = _SECOND.search(body)
    half = second.start() if second else len(body)
    listed, also = _named(body), _named(body[second.end():] if second else "")
    rows: dict[str, dict[str, Any]] = {}
    caps: dict[str, int] = {}
    primary: list[str] = []
    entries = _entries(body)
    lost: dict[str, str] = {}
    for m, said in entries:
        flat = " ".join(said.split())
        if _FAILS.search(flat):
            lost[_skill(m["name"])] = _said(said)[1]
            continue
        if m.re is _OLDER:
            names = re.findall(_ONE, m["name"].lower())
            within, most = _WITHIN.search(flat), _AT_MOST.search(flat)
            number, more = int(within[1]) if within else 0, ""
            cap = _COUNT.get(most[1].lower(), 0) if most else 0
            if not number and m.start() >= half:
                continue        # it stands in for another, with no number of its own
        else:
            # One the scan has spoilt is whichever on the list it is most like.
            left = listed if m.start() < half else also
            words = re.split(r",? (?:or|and) |, ", m["name"])
            names = [_skill(w) or _skill(w, left, _BARELY) for w in words]
            more = m["more"] or ""
            number = (dc(level, m["band"].lower()) if level else BY_PARTY) if m["band"] else int(
                (m["dc"] or "").translate(_SCANNED) or 0)
            most = _CAP.search(more)
            cap = int(most[1].translate(_SCANNED)) if most else _COUNT.get(
                got[1].lower(), 0) if (got := _AT_MOST.search(flat)) else 0
        for skill in names:
            if not skill or skill in rows:
                continue
            rows[skill] = _row(skill, number, said, more)
            if _ONE_MISS.search(flat):
                rows[skill]["misses"] = 1
            if m.start() < half or _SCORES.search(flat):
                primary.append(skill)
                if cap:
                    caps[skill] = cap
            elif _CANCELS.search(flat):
                rows[skill]["grants"] = "cancel"
    if not hard or not listed or any(r.get("dc") == 0 for r in rows.values()) or (
            {*listed} - {*rows} - {*lost}):
        return None
    out: dict[str, Any] = {
        "complexity": hard, **({"failures": losses} if losses else {}),
        "primary": [rows[s] for s in primary],
        "secondary": [r for s, r in rows.items() if s not in primary]}
    if fails := {s: told for s, told in lost.items() if s and s not in rows}:
        out["fails"] = fails
    if level:
        out["level"] = level
    return {**out, "caps": caps} if caps else out


def put_in(raw: dict[str, Any], page_text: Callable[[int], str],
           say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with each printed challenge a scene of its own.

    It comes behind the talk on its page, so whoever leaves the guards be goes into it, and
    whoever draws on them still fights. A fight on that page comes after it.
    """
    done: set[int] = set()
    for scene in [*raw["scenes"]]:
        if scene["kind"] not in ("roleplay", "combat"):
            continue
        for page in _pages(scene):
            if page in done or (
                    got := read(page_text(page) or "", page_text(page + 1) or "")) is None:
                continue
            done.add(page)
            costed = [r for r in (*got["primary"], *got["secondary"]) if r.get("action")]
            if costed:
                say(f"p{page}: a challenge in the middle of a fight, left out")
                continue
            new = {"id": f"{scene['id']}-challenge", "kind": "skill_challenge",
                   "name": scene["name"], "_pages": f"{page}-{page}",
                   "brief": " ".join(page_text(page).split())[:1200],
                   "sets": scene.get("sets", ""), **got, "exits": []}
            at = raw["scenes"].index(scene)
            if scene["kind"] == "combat":
                for other in raw["scenes"]:
                    _lead(other, scene["id"], new["id"])
                new["exits"] = [scene["id"]]
                if raw.get("start") == scene["id"]:
                    raw["start"] = new["id"]
            else:
                new["exits"] = [*scene.get("exits", ())]
                for on in new["exits"]:
                    _lead(scene, on, new["id"])
                scene["exits"] = [new["id"]]
                at += 1
            raw["scenes"].insert(at, new)
            say(f"p{page}: a skill challenge, complexity {got['complexity']}: "
                + ", ".join(r["skill"] for r in got["primary"]))
            break
    return raw


def _lead(scene: dict[str, Any], old: str, new: str) -> None:
    """Whatever in this scene leads to `old` leads to `new`."""
    scene["exits"] = [new if x == old else x for x in scene.get("exits", ())]
    for way in scene.get("affordances", ()):
        if way.get("leads_to") == old:
            way["leads_to"] = new
