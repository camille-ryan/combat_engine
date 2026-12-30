"""A challenge the page runs through a part of the adventure, read off the page. #2374.

A page says so in words ("throughout their visit"), prints things that get in the way with
their own numbers, and says what each failure does. A rule reads all three. What it can't
read is said, and never guessed.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from combat_engine.dc import dc

from .gist import _pages
from .long import MOST
from .module import FAILURES, complexity_table
from .printed_challenge import _FOOT, _SCANNED, _skill

#: A scene's first and last page, by its id.
Placed = Mapping[str, tuple[int, int]]

_LONG = re.compile(
    r"structure\s+challenge|"
    r"(?:lasts?|runs?|continues?|takes place)\s+(?:\w+\s+){0,3}?"
    r"(?:throughout|all through|over the course of|"
    r"between\s+(?:\w+\s+){0,3}?encounters)|"
    r"skill\s+checks?\s+throughout\s+the\s+adventure", re.I)
#: A heading over a box beside the text: capitals to the end of the line.
_BOX = re.compile(r"^[A-Z0-9][A-Z0-9 .,?!'\u2019&-]{7,}$", re.M)
#: "Stage 2", "Hour 3": a challenge told in order.
_STAGE = re.compile(r"^\W*(?:stage|hour|day|phase|part|step)\s+\d+\b(?=\s*[:,.(]|\s*$)",
                    re.I | re.M)
_HARD = re.compile(r"^\W*complexity\s*:", re.I | re.M)
#: "Collapse: A wall begins to fall."
_NAMED = re.compile(r"^(?P<name>(?:I )?[A-Z][a-z]+(?: [A-Z]?[a-z]+){0,3}): "
                    r"(?=[\"\u201cA-Z])", re.M)
#: "sprint away (DC 12 Athletics check)", or with two skills.
_WAY = re.compile(r"(?P<how>[^,.(]+)\(\s*DC\s*(?P<dc>[\dIlSO]{1,2})\s+"
                  r"(?P<skills>[A-Z]\w+(?: or [A-Z]\w+)*)\s+checks?\s*\)")
#: "Bluff (DC 10)": the other way round, as a page prints what the party may set going itself.
_BY = re.compile(r"\b(?P<skill>[A-Z][a-z]+)\s*\(\s*DC\s*(?P<dc>[\dIlSO]{1,2})\s*\)")
#: That the page pays for such a thing.
_PAYS = re.compile(r"\bgains?\s+(?:1|one)\s+or\s+more\s+successes", re.I)
#: What the players are told first, so it reads as an offer and not as done.
CHANCE = "You see a chance to turn your enemies on each other, or to lead them astray."
_THEY = re.compile(r"^(?:while [^,]+, )?the (?:characters|adventurers|heroes|PCs|party) ", re.I)
_SAY = re.compile(r"^(?:or\s+)?(?:they|the (?:characters|adventurers|heroes|PCs|party))?\s*"
                  r"(?:(?:can|could|might|may)\s+)?(?:use|try|using)?\s+", re.I)
_TOGETHER = re.compile(r"group\s+(?:skill\s+)?check|at least half", re.I)
_CAN = re.compile(r"^.*\b(?:could|might|can|may)\b(?: quickly| also| instead)?\s+|"
                  r"^\s*(?:or|and)\s+", re.I)
_THEIRS = re.compile(r"\bthe (?:characters|adventurers|heroes|PCs|party)['\u2019](?:s\b)?", re.I)
_PARTY = re.compile(r"\b(the (?:characters|adventurers|heroes|PCs|party))\b(?!['\u2019])( is\b)?",
                    re.I)
_STEP = re.compile(r"^\W*(?P<n>[\dIlOo])\s*failures?\s*:", re.I | re.M)
_GETS_AWAY = re.compile(r"\bescape\b[^.]{0,80}\b(?:gains?|earns?|counts? as)\s+"
                        r"(?:1|one|a)\s+failure", re.I)
_MORE = re.compile(r"need\s+(\d|one|two)\s+additional\s+success", re.I)

#: Of the things where everybody rolls, how many come up in one challenge, unless the page
#: says. The rest of it is trouble one hero can meet. #2374.
SURPRISES = 2
_COUNT = {w: n for n, w in enumerate(("one", "two", "three", "four", "five", "six"), 1)}
#: "at least three surprises", "all four events"; never "one of the following", which is
#: how a page says to take them singly.
_HOW_MANY = re.compile(
    r"\b(?:at least|at most|up to|no more than|exactly|a total of|all)\s+"
    rf"(?P<n>[1-9]|{'|'.join(_COUNT)})\s+(?:of\s+(?:the|these)\s+)?(?:\w+\s+)?"
    r"(?:surprises?|events?|complications?|obstacles?|hazards?)\b", re.I)

#: What a failure can do, by the page's words for it: what the players are told, and what
#: it changes. The worst that a paragraph names is the one that counts.
_DOES: tuple[tuple[re.Pattern[str], str, str, bool], ...] = (
    (re.compile(r"\baware\s+of\s+the\s+(?:party|characters|adventurers)|\bhunt",
                re.I),
     "They know about you now, and they are looking for you.", "the hunt for the party", True),
    (re.compile(r"\balert\b|\bguard\b|surprise rounds?|patrol", re.I),
     "They are on their guard now. Whoever you meet from here on will be ready.",
     "how well the place is guarded", True),
    (re.compile(r"rumou?rs?|overhear|gossip|\btalk\b|spread (?:the )?word", re.I),
     "Somebody noticed. People have begun to talk about strangers.",
     "the talk about strangers", False),
)

#: Trouble of our own for each skill, for when the page prints less than the challenge
#: needs. It fits a street, a wood or a cellar, and names no way out.
TROUBLE: dict[str, tuple[str, str]] = {
    "acrobatics": (
        "The only way on is a narrow ledge, slick with wet, and it has begun to tilt.",
        "Something gives way underfoot, and everything around you starts to slide."),
    "arcana": (
        "The air hums ahead of you. A faint mark glows, and it grows brighter as you come near.",
        "A light with nobody holding it drifts your way, stops, and seems to look at you."),
    "athletics": (
        "The way ahead is blocked by a drop, too wide to step over and too deep to see down.",
        "Something heavy has come down across the way, and there is no room to go round."),
    "bluff": (
        "Somebody steps out in front of you and asks what you are doing here.",
        "A voice calls out for a password. It waits, and then calls again, louder."),
    "diplomacy": (
        "An old one sits in the way with arms folded, and will not move for strangers.",
        "Two of them are quarrelling loudly right where you must pass, and both turn to you."),
    "dungeoneering": (
        "The way splits in three, and all three look the same and smell of damp stone.",
        "Dust trickles from above. Somewhere close, stone grinds on stone."),
    "endurance": (
        "The air here is foul, and there is a long way to go before it gets better.",
        "There is nothing for it but to wait, crouched and cold, until they have moved off."),
    "heal": (
        "Somebody lies hurt by the way and moans, louder each time.",
        "One of you has begun to cough and can't stop, and it carries a long way."),
    "history": (
        "An old sign is cut over the way in. Half of it is a warning, and half is worn away.",
        "A faded map is painted on a wall here. The place has changed a good deal since."),
    "insight": (
        "Somebody offers to show you a quiet way through. They smile a little too much.",
        "A child watches you, looks over one shoulder, and watches you again."),
    "intimidate": (
        "Three young toughs block the way and want to see what you are carrying.",
        "Somebody has seen you, and draws breath to shout."),
    "nature": (
        "A guard animal lifts its head, sniffs, and gets to its feet.",
        "A cloud of biting flies rises all round you, and birds go up from the roofs beyond."),
    "perception": (
        "It has gone very quiet. A moment ago there were voices.",
        "Somebody is following you. The steps stop whenever you do."),
    "religion": (
        "A small shrine stands in the way, and whoever tends it waits to see what you will do.",
        "People go by in a line with their heads bowed, and look up as they reach you."),
    "stealth": (
        "Footsteps are coming your way, more than one pair, and there is little to hide behind.",
        "A lookout sits up high with a clear view of the only way across."),
    "streetwise": (
        "The way you were told of isn't there any more, and the next turning looks wrong.",
        "Everybody here stops talking as you come by. You are doing something no local would."),
    "thievery": (
        "A gate stands in the way, shut with a good lock.",
        "A thin cord is stretched across the way at the height of an ankle."),
}


def is_long(text: str) -> bool:
    """Does the page say this challenge runs on between other things?"""
    return bool(_LONG.search(" ".join(text.split())))


def _joined(pages: list[str]) -> str:
    """The pages as one text, without a box that stands in the middle of a sentence."""
    out = []
    # A scan reads a W as "\\V".
    pages = [_FOOT.sub("", t).replace("\ufffe", "\u00ad").replace("\\V", "W").strip()
             for t in pages]
    for text in pages:
        for box in _BOX.finditer(text):
            before = text[:box.start()].rstrip()
            if text is pages[-1] or _BOX.search(before[before.rfind("\n") + 1:]):
                continue        # the last page is read by its headings, and one may take two lines
            if before and before[-1] not in ".!?:\u201d\")" and "." in text[box.end():]:
                text = before
                break
        out.append(text)
    return re.sub(r"\s*[\u00ad-]\s*\n\s*(?=[a-z])", "", "\n".join(out))


def _parts(text: str, heads: re.Pattern[str]) -> list[tuple[re.Match[str], str]]:
    marks = [*heads.finditer(text)]
    out = []
    for n, m in enumerate(marks):
        ends = [marks[n + 1].start()] if n + 1 < len(marks) else []
        ends += [b.start() for b in [_BOX.search(text, m.end())] if b]
        out.append((m, " ".join(text[m.end():min(ends, default=len(text))].split())))
    return out


def _hurdles(text: str) -> list[dict[str, Any]]:
    """What gets in the way, by the page: what they see, and each way past it."""
    out = []
    for m, said in _parts(text, _NAMED):
        ways = [*_WAY.finditer(said)]
        if len(ways) < 2:
            continue
        lead = [s for s in re.split(r"(?<=[.!?])\s+", said[:ways[0].start("dc")])[:-1] if s]
        rows: dict[str, dict[str, Any]] = {}
        above = text[:m.start()][-900:]
        for way in ways:
            how = _CAN.sub("", way["how"]).strip(" ,;")
            for word in way["skills"].split(" or "):
                if skill := _skill(word):
                    rows.setdefault(skill, {
                        "skill": skill, "dc": int(way["dc"].translate(_SCANNED)), "what": how,
                        **({"group": "half"} if _TOGETHER.search(above) or (
                            out and "group" in out[-1]["primary"][0]) else {})})
        if lead and rows:
            seen = _PARTY.sub(lambda p: ("You" if p[1][0] == "T" else "you")
                              + (" are" if p[2] else ""), " ".join(lead))
            seen = _THEIRS.sub(lambda p: "Your" if p[0][0] == "T" else "your", seen)
            seen = re.sub(r",(?=[a-z])", ", ", re.sub(r"\s+([.,])", r"\1", seen))
            out.append({"sets": seen, "primary": [*rows.values()]})
    return out


def _tricks(text: str) -> list[dict[str, Any]]:
    """What the party may set going itself, where the page pays successes for it. #2633.

    A page leaves how many to the DM: each is one, as any check here is. Missing it is a
    failure, as any check here is.
    """
    if not _PAYS.search(" ".join(text.split())):
        return []
    out = []
    for _m, said in _parts(text, _NAMED):
        # Letters off the edge of a scanned page, which stand alone in the line.
        said = " ".join(w for w in said.split()
                        if w in "AaI" or re.search(r"\w\w|\d", w) or w[-1:] in ",;.")
        if not (they := _THEY.match(said)):
            continue
        does = re.split(r"(?<=[.!?])\s+", said[they.end():])[0].strip(" .")
        rows: dict[str, dict[str, Any]] = {}
        for bit in re.split(r"(?<=[.!?])\s+|,\s+(?=or they\b)", said):
            found = [(s, w) for w in _BY.finditer(bit) if (s := _skill(w["skill"]))]
            how = _SAY.sub("", re.sub(r"\s+", " ", re.sub(
                r"^\s*to\s+", "", _BY.sub("", bit[found[0][1].start():])))) if found else ""
            # One skill in a sentence says what it is for. A list of them does not.
            how = re.split(r"\s*\.(?:\s|$)", how)[0].strip(" ,")
            what = how if len(found) == 1 and len(how) > 12 else does
            for skill, way in found:
                rows.setdefault(skill, {"skill": skill, "dc": int(way["dc"].translate(_SCANNED)),
                                        "what": what})
        if rows and does:
            out.append({"sets": f"{CHANCE} The party could {does}.", "primary": [*rows.values()]})
    return out


def read(pages: list[str], level: int, limit: int = FAILURES) -> dict[str, Any]:
    """What the pages say about it as it goes on: `hurdles`, `steps`, `escapes`, `more`,
    and how many `surprises`, where the page says."""
    text = _joined(pages)
    steps = []
    for m, said in _parts(text, _STEP):
        at = int(m["n"].translate(_SCANNED))
        does = next((d for d in _DOES if d[0].search(said)), None)
        if not 0 < at <= limit or does is None:
            continue
        step: dict[str, Any] = {"at": at, "says": does[1], "about": does[2]}
        if does[3]:
            step["rouses"] = True
        if re.search(r"surprise rounds?", said, re.I):
            step["ambush"] = {"dc": dc(level, "moderate")}
        steps.append(step)
    flat = " ".join(text.split())
    more = _MORE.search(flat)
    return {"hurdles": _hurdles(text), "tricks": _tricks(text), "steps": steps,
            "escapes": bool(_GETS_AWAY.search(flat)),
            "surprises": (_COUNT.get(said["n"].lower()) or int(said["n"])
                          if (said := _HOW_MANY.search(flat)) else None),
            "more": {"one": 1, "two": 2}.get(more[1].lower(), 0) or int(more[1]) if more else 0}


#: What else would get somebody past each of those, besides the skill itself.
ALSO: dict[str, tuple[str, str]] = {
    "acrobatics": ("athletics dungeoneering", "athletics dungeoneering"),
    "arcana": ("thievery religion perception dungeoneering", "stealth bluff religion"),
    "athletics": ("acrobatics dungeoneering", "endurance acrobatics dungeoneering"),
    "bluff": ("diplomacy intimidate streetwise", "intimidate stealth streetwise history"),
    "diplomacy": (
        "bluff intimidate streetwise history insight",
        "bluff intimidate insight stealth"),
    "dungeoneering": (
        "perception nature history streetwise",
        "perception acrobatics athletics"),
    "endurance": ("heal nature athletics", "stealth perception"),
    "heal": ("diplomacy religion stealth", "endurance nature bluff"),
    "history": ("dungeoneering religion streetwise", "dungeoneering perception streetwise"),
    "insight": ("diplomacy bluff streetwise perception", "diplomacy bluff perception stealth"),
    "intimidate": ("diplomacy bluff streetwise athletics", "diplomacy bluff stealth"),
    "nature": ("stealth intimidate athletics", "endurance stealth"),
    "perception": ("stealth insight nature", "stealth streetwise bluff athletics"),
    "religion": ("diplomacy history bluff insight", "diplomacy history bluff stealth"),
    "stealth": ("bluff athletics acrobatics perception", "perception bluff athletics"),
    "streetwise": ("history perception dungeoneering", "bluff diplomacy insight"),
    "thievery": ("athletics acrobatics", "perception acrobatics dungeoneering"),
}


def ours(scene: dict[str, Any], printed: int, room: int) -> list[dict[str, Any]]:
    """Trouble of our own, as much as it takes to win or lose the challenge.

    One for each skill the page lists, then a second for each. The skills on the page's list
    that make sense there may meet it, at the page's numbers. If that leaves fewer than two,
    any on the list may, so nobody is held up for want of one skill.
    """
    needs = complexity_table()[scene["complexity"]][0]
    want = min(needs + scene.get("failures", FAILURES) - 1, room) - printed
    listed = [r["skill"] for r in scene["primary"] if r["skill"] in TROUBLE]
    out: list[dict[str, Any]] = []
    for turn, skill in [(turn, skill) for turn in (0, 1) for skill in listed][:max(0, want)]:
        fits = {skill, *ALSO[skill][turn].split()}
        rows = [dict(r) for r in scene["primary"] if r["skill"] in fits]
        out.append({"sets": TROUBLE[skill][turn], **({"primary": rows} if len(rows) > 1 else {})})
    return out


def _mixed(few: list[Any], many: list[Any]) -> list[Any]:
    """Both lists as one, the first of the page's own first and the rest evenly between."""
    out, step = [*many], (len(many) + len(few)) / max(1, len(few))
    for n, one in enumerate(few):
        out.insert(round(n * step), one)
    return out


def _on(scene: dict[str, Any], placed: Placed) -> tuple[int, ...]:
    """The pages a scene is from: its own word for it, else where it was placed."""
    if scene.get("_pages"):
        return tuple(_pages(scene))
    return (placed[scene["id"]][0],) if scene["id"] in placed else ()


def covered(raw: dict[str, Any], scene: dict[str, Any], placed: Placed) -> list[str]:
    """The scenes it runs through: one for each page after it that has something to play.

    A fight behind a choice is left out, since most parties never see it. `long.within`
    knows it by the scene that leads there.
    """
    after = raw["scenes"][raw["scenes"].index(scene) + 1:]
    chosen = {a.get("leads_to") for s in raw["scenes"] for a in s.get("affordances", ())
              if a.get("leads_to") not in s.get("exits", ())}
    out, seen = [], {_on(scene, placed)}
    for one in after:
        if (one["kind"] in ("combat", "roleplay", "skill_challenge") and one.get("exits")
                and one["id"] not in chosen and (on := _on(one, placed)) and on not in seen):
            seen.add(on)
            out.append(one["id"])
    return out


def put_in(raw: dict[str, Any], page_text: Callable[[int], str],
           say: Callable[[str], None] = print, placed: Placed | None = None) -> dict[str, Any]:
    """The same adventure, with each challenge that runs on doing so.

    `placed` is `reached.place`'s answer, for a book whose scenes don't say their pages.
    """
    placed = placed or {}
    for scene in raw["scenes"]:
        if scene["kind"] != "skill_challenge" or scene.get("spans") or not (
                pages := _on(scene, placed)):
            continue
        page = min(pages)
        if not is_long(page_text(page) or ""):
            continue
        spans = covered(raw, scene, placed)
        got = read([page_text(p) or "" for p in (page, page + 1)],
                   scene.get("level") or raw.get("party_level", 1), scene.get("failures", FAILURES))
        if not spans or not got["hurdles"]:
            say(f"p{page}: A LONG CHALLENGE PLAYED IN ONE GO: the page runs it through the "
                "adventure, and prints nothing in the way that could be read")
            continue
        printed = _mixed(got["hurdles"], got["tricks"])
        together = sum(any("group" in r for r in h["primary"]) for h in got["hurdles"])
        most = SURPRISES if got["surprises"] is None else got["surprises"]
        more = ours(scene, len(printed) - max(0, together - most), len(spans) * MOST)
        if together:
            scene["surprises"] = most
        scene["spans"], scene["hurdles"] = spans, _mixed(printed, more)
        if got["steps"]:
            scene["steps"] = got["steps"]
        if got["escapes"]:
            scene["escapes"] = True
        later = next((s["id"] for s in raw["scenes"][raw["scenes"].index(scene) + 1:]
                      if s["kind"] == "skill_challenge"), "")
        if got["more"] and later and all(c.get("scene") != later for c in scene.get("cost", ())):
            scene.setdefault("cost", []).append(
                {"what": "success", "scene": later, "each": got["more"],
                 "says": "If this goes wrong, it will be harder to be believed later."})
        for key in ("on_success", "on_failure"):
            scene.pop(key, None)
        say(f"p{page}: a long challenge, through {len(spans)} scenes. The page prints "
            f"{len(got['hurdles'])} things in the way, {len(got['tricks'])} tricks the party may "
            f"try (HOW MUCH ONE IS WORTH IS OURS: one success), and what "
            f"{', '.join(str(s['at']) for s in got['steps']) or 'no'} failure(s) do. "
            f"{len(more)} more things in the way ARE OURS, and WHICH SCENES IT COVERS")
        if together > most and got["surprises"] is None:
            say(f"p{page}: everybody rolls at {together} of them, and at most {most} come up in "
                "one game, WHICH IS OURS")
    return raw


def lost(raw: dict[str, Any], pages: Mapping[int, str],
         placed: Placed | None = None) -> list[str]:
    """What the pages print of long challenges and stages that the file hasn't got."""
    out = []
    for n, page in pages.items():
        here = [s for s in raw["scenes"] if s["kind"] == "skill_challenge"
                and n in _on(s, placed or {})]
        if is_long(page) and not here:
            out.append(f"p{n}: a challenge that runs through the adventure, NOT IN AT ALL")
        elif is_long(page) and not any(s.get("spans") for s in here):
            out.append(f"p{n}: a challenge that runs through the adventure, in as one scene")
        # The next page's are its own once it begins another.
        told = f"{page}\n{_HARD.split(pages.get(n + 1, ''))[0]}"
        if _HARD.search(page) and len({m[0].lower() for m in _STAGE.finditer(told)}) > 1:
            out.append(f"p{n}: a challenge told in stages, "
                       + ("in without them" if here else "NOT IN AT ALL"))
    return out
