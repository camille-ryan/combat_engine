"""What an encounter on a page is *for*, in terms this edition can build.

An adventure from another edition states its fights in numbers that mean
nothing here. Camille, 2026-12-22:

> *"The edition conversion requires that we get the gist of an encounter, and
> then the 4e encounter constructer can pick relevant number and level of
> monsters and reflavor (or not) to match that gist."*

So a model reads one page and says who is there, what part each plays and how
dangerous it feels; `cast_list` does the rest. **No number is taken from the
page but a count of bodies.**

The questions are asked apart, because asked together the model called every
encounter a fight:

* `STANCE` -- fight, talk, avoid, or nothing here -- with the sentence that
  shows it, checked against the page.
* `NOW` -- asked of a fight only: is it run from this page, or is this the
  chapter telling the DM about it beforehand? Offered as a fifth stance it was
  never once chosen; as its own question it works.
* `NIGHT` -- does the party sleep? A book says so in passing and a party that
  never rests dies in its fourth fight.
* `BEINGS` -- everyone present, each with a side. Asking for the foes alone
  got the captives too; asking which side each is on does not.

`plans/20261214-ner-bakeoff.md` has the measurements.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Container
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from .importer import _CHAPTER
from .module import RANKS, ROLES

if TYPE_CHECKING:
    from . import llm

#: What a scene can be meant as. `none` is a page with nobody to oppose the
#: party, which is most of an adventure.
STANCES = ("fight", "talk", "avoid", "none")

#: When the party sleeps, against what happens on the page.
NIGHTS = ("before", "after", "no")

#: How dangerous it feels -> `module.DIFFICULTY`. The last has no band of its
#: own: a fight the page calls hopeless is as hard as this engine builds.
DANGER = {"easy": "easy", "standard": "standard", "hard": "hard",
          "deadly": "deadly", "overwhelming": "deadly"}

SIDES = ("foe", "ally", "victim", "bystander")

#: Bodies fielded for "too many to count". The budget clamps it, out loud.
HORDE = 12

#: **A verbatim literal**, like every prompt here: a reflow has flipped a
#: model's answer.
STANCE = """\
You help convert an old fantasy adventure to a different game. Decide what ONE encounter on the page is meant to be. Many are not battles.

First find the sentence that best shows how the author expects it to go. Look for: being outnumbered or told that fighting is hopeless; beings who would rather talk, bargain or be reasoned with; advice to run, hide, sneak or trick; or beings who attack on sight and can be beaten.

Then choose:
talk   they would sooner talk, or words can settle it, even if they fight when attacked
avoid  the page says or shows that a straight fight would be lost: far too many, far too strong, or told to flee or sneak
fight  a battle is likely and the heroes can win it
none   nobody on the page would oppose the heroes: background, advice, travel, a place, a trap, or only statistics

Reply with only JSON: {"quote": the sentence copied exactly from the page, "stance": "talk", "avoid", "fight" or "none"}"""  # noqa: E501

BEINGS = """\
You help convert an old fantasy adventure to a different game. Its combat numbers do not carry over, so describe the GIST of one encounter.

Reply with only JSON:
{"beings": [{"name": the page's own name for them, "count": how many, or 0 when too many to count, or -1 when there is one for each hero,
   "side": one of foe (would oppose the heroes here), ally (helps them or needs their help), victim (captive, dead or being harmed), bystander,
   "role": one of soldier (holds a line), brute (hits hard), skirmisher (mobile), artillery (attacks from range), controller (spells and tricks), lurker (hides and ambushes),
   "rank": one of minion (a nobody who falls in one hit), standard, elite (a leader or champion, worth two), solo (fights the whole party alone),
   "nature": the ONE word from THE WORD LIST that best says what sort of being it is,
   "theme": ONE more word from THE WORD LIST only if the page plainly shows it, else ""}],
 "danger": one of easy, standard, hard, deadly, overwhelming,
 "arrives_later": who joins and what brings them, or "",
 "goal": what the foes want,
 "special": terrain, hazards and tricks worth keeping, no numbers}

List every being present in THIS encounter, not elsewhere on the page. An ordinary person is human, unless the page says otherwise. Do not call anything undead or a construct unless it is. Use the old numbers only as clues to who is strong and who is weak; never copy them. Untrained workers and mobs are minions. Danger is for the whole encounter against four heroes: a few weak guards is easy."""  # noqa: E501

NOW = """\
You sort the pages of a fantasy adventure book for the person running it.

Answer which one this page mostly is:
now    it is run at the table from this page: it describes a place or a scene as it happens, says what the people or creatures here do when the heroes arrive, often with text to read aloud
about  it is told to the person running the game beforehand: what the chapter is about, the villain's plan, what happened before, a numbered list of what will happen, how a kind of creature behaves in general, or a roll of who lives somewhere

Reply with only JSON: {"clue": a few words copied from the page that show it, "page": "now" or "about"}"""  # noqa: E501

NIGHT = """\
You read one page of a fantasy adventure book. Decide whether the heroes get a night's sleep, or a day or more passes for them, in the story on this page.

before  it happens before the main events of this page: "the next night", "days later", "a full day's travel brings them", "while they are resting at the inn"
after   the page ends with it: they are offered beds, make camp, or stay the night
no      no such thing happens to the heroes. Also answer no when it is about other people, about how a place works at night, when something stops them before they can rest, or when only a few hours pass

Reply with only JSON: {"quote": the words copied exactly from the page that show it, or "" if none, "night": "before", "after" or "no"}"""  # noqa: E501

#: Not told to the model: words every creature carries, or none is known by.
_PLAIN = frozenset({
    "tiny", "small", "medium", "large", "huge", "gargantuan", "magical",
    "male", "female", "one", "living", "blind", "mount", "natural"})


@lru_cache(maxsize=1)
def vocabulary(least: int = 8) -> tuple[str, ...]:
    """The kind words `cast_list` can match on, commonest first.

    Read off the database, so the model chooses among words that find
    something. A word a handful of creatures carry finds too little.
    """
    from combat_engine.db import game

    seen: Counter[str] = Counter()
    for (said,) in game().execute(
            "SELECT keywords FROM monster WHERE xp > 0"):
        seen.update({w.strip("() ").lower() for w in json.loads(said or "[]")})
    return tuple(w for w, n in seen.most_common()
                 if n >= least and w and " " not in w and w not in _PLAIN)


def _schemas(words: tuple[str, ...]) -> tuple[dict[str, Any], dict[str, Any]]:
    text = {"type": "string", "maxLength": 300}
    being = {
        "name": {"type": "string", "maxLength": 60},
        "count": {"type": "integer", "minimum": -1, "maximum": 999},
        "side": {"enum": list(SIDES)},
        "role": {"enum": list(ROLES)},
        "rank": {"enum": list(RANKS)},
        "nature": {"enum": list(words)},
        "theme": {"enum": ["", *words]},
    }
    reply = {
        "beings": {"type": "array", "maxItems": 8, "items": {
            "type": "object", "properties": being, "required": list(being)}},
        "danger": {"enum": list(DANGER)},
        "arrives_later": text, "goal": text, "special": text,
    }
    return (
        {"type": "object", "required": ["quote", "stance"], "properties": {
            "quote": text, "stance": {"enum": list(STANCES)}}},
        {"type": "object", "required": list(reply), "properties": reply},
    )


_WHEN = {"type": "object", "required": ["clue", "page"], "properties": {
    "clue": {"type": "string", "maxLength": 160},
    "page": {"enum": ["now", "about"]}}}
_SLEPT = {"type": "object", "required": ["quote", "night"], "properties": {
    "quote": {"type": "string", "maxLength": 200},
    "night": {"enum": list(NIGHTS)}}}


@dataclass
class Gist:
    """One page's encounter. `foes` is ready for a scene's own field."""

    #: One of `STANCES`, or `"told"`: a fight this page only talks about.
    stance: str
    #: The page's own words for why, or `""` when it did not ground.
    quote: str = ""
    difficulty: str = ""
    foes: list[dict[str, Any]] = field(default_factory=list)
    later: str = ""
    goal: str = ""
    special: str = ""
    night: str = "no"
    #: The page's words for the night. A rest is a gift, so no words, no rest.
    slept: str = ""


def _foe(being: dict[str, Any], party: int) -> dict[str, Any]:
    """One foe line, with the two corrections the model needs.

    **A group is not elite.** It ranks trained soldiers that way whatever
    their number, and an elite costs double, so three riders came out as one.
    """
    count = int(being.get("count") or 0)
    count = party if count < 0 else count or HORDE
    rank = being["rank"]
    if count != 1 and rank in ("elite", "solo"):
        rank = "standard"
    words = dict.fromkeys(w for w in (being["nature"], being["theme"]) if w)
    return {"count": count,
            "name": " ".join(being["name"].split()), "words": list(words),
            "role": being["role"], "rank": rank}


def reader(role: llm.Role,
           party: int = 4) -> Callable[[str, str], Gist | None]:
    """`(encounter, page text) -> Gist`, or `None` when no model answers.

    The role is the caller's to name: this was measured on a 14B and the
    default 7B was not tried. `party` is how many "one for each hero" means.
    """
    from . import llm
    from .ground import ground

    words = vocabulary()
    first, second = _schemas(words)

    def ask(system: str, title: str, body: str, schema: dict) -> dict:
        about = f"\n\nTHE ENCOUNTER: {title}" if title else ""
        return llm.structured(role, [
            {"role": "system", "content": system},
            {"role": "user", "content": f"THE PAGE:\n{body}{about}"},
        ], schema, tag="gist")

    def read(title: str, body: str) -> Gist | None:
        try:
            meant = ask(STANCE, title, body, first)
            if meant.get("stance") not in STANCES:
                return None
            shown = ground(meant["quote"], body)
            out = Gist(meant["stance"], shown[0] if shown else "")
            slept = ask(NIGHT, "", body, _SLEPT)
            said = ground(slept.get("quote", ""), body)
            if said and slept["night"] != "no":
                out.night, out.slept = slept["night"], said[0]
            if (out.stance == "fight"
                    and ask(NOW, "", body, _WHEN).get("page") == "about"):
                out.stance = "told"
            if out.stance in ("none", "told"):
                return out
            told = ask(f"{BEINGS}\n\nTHE WORD LIST: {', '.join(words)}",
                       title, body, second)
        except llm.NoModel:
            return None
        if not told:
            return None
        out.foes = [_foe(b, party) for b in told["beings"]
                    if b["side"] == "foe" and len(b["name"].strip()) > 1]
        out.difficulty = DANGER[told["danger"]]
        out.later, out.goal, out.special = (
            told["arrives_later"], told["goal"], told["special"])
        return out

    return read


def _title(scene: dict[str, Any], page: int, body: str) -> str:
    """What to call this page's encounter when asking about it."""
    if page == _pages(scene)[0]:
        return str(scene.get("name") or "the main encounter on this page")
    heads = re.findall(r"^#+\s+(.+?)\s*$", body, re.M)
    return heads[0] if heads else "the main encounter on this page"


def _pages(scene: dict[str, Any]) -> range:
    lo, _, hi = str(scene.get("_pages", "0-0")).partition("-")
    return range(int(lo), int(hi or lo) + 1)


def chapters(outline: list[dict[str, Any]]) -> set[int]:
    """The first page of each chapter.

    A contents page lists them all too, so the last page a title is on wins.
    """
    return set({
        " ".join(h["title"].lower().split()): int(h["page"]) for h in outline
        if _CHAPTER.match(h["title"].strip())}.values())


def weave(raw: dict[str, Any], page_text: Callable[[int], str],
          read: Callable[[str, str], Gist | None],
          say: Callable[[str], None] = print,
          chapters: Container[int] = ()) -> dict[str, Any]:
    """The same adventure with every page's encounter put in.

    **A fight on a later page of a scene becomes a scene after it.** A
    heading can run for seven pages and hold several encounters, and asking
    once per scene found five fights in a whole book.

    What the page means as talk, or as hopeless, stays the scene it was and
    keeps its foes in `_gist`: somebody may still draw a sword.

    **Rests go in where they are owed.** A night where the page gives one and
    where a chapter starts (`chapters`, their first pages), but only if there
    has been a fight since the last; and the usual five minutes between two
    fights with no night between them.

    `raw` is not changed. Fights it already had are asked about again rather
    than trusted, since they came from the reader this replaces.
    """
    scenes: list[dict[str, Any]] = []
    last: set[str] = set()
    #: A fight since the last night, and since the last rest of any kind.
    tired = winded = False
    rests = 0

    def rest(at: int, page: int, why: str, *, night: bool) -> int:
        """Put one in at `at`. How many went in."""
        nonlocal tired, winded, rests
        if not (tired if night else winded):
            return 0
        tired, winded = tired and not night, False
        rests += 1
        scenes.insert(at, {
            "id": f"gist-rest-{rests}", "kind": "rest", "extended": night,
            "name": "A Night's Rest" if night else "Catching Breath",
            "_pages": f"{page}-{page}", "brief": why})
        say(f"p{page}: {'a night' if night else 'five minutes'} -- {why[:70]}")
        return 1

    def field_it(scene: dict[str, Any], page: int, title: str, got: Gist,
                 spot: int) -> None:
        nonlocal tired, winded, last
        note = {"page": page, **asdict(got)}
        if got.stance != "fight":
            scene.setdefault("_gist", []).append(note)
            return
        names = {f["name"].lower() for f in got.foes}
        if names <= last:
            # A page of statistics restates the fight before it. #1821.
            say(f"p{page}: the fight before it again, not fielded twice")
            return
        last = names
        rest(spot, page, "The party stops to get its breath back.",
             night=False)
        tired = winded = True
        fight = {"kind": "combat", "foes": got.foes,
                 "difficulty": got.difficulty, "_gist": [note]}
        if page == _pages(scene)[0]:
            scene |= fight
            return
        scenes.append({
            "id": f"{scene['id']}-p{page}", "name": title,
            "_pages": f"{page}-{page}",
            "brief": " ".join(page_text(page).split())[:1200],
            **({"level": scene["level"]} if scene.get("level") else {}),
            **fight})

    for old in raw["scenes"]:
        scene = {k: v for k, v in old.items()
                 if k not in ("foes", "difficulty", "exits")}
        scene["kind"] = "roleplay"
        scenes.append(scene)
        for page in _pages(scene):
            #: Before the scene on its first page, after it on any other.
            spot = len(scenes) - (page == _pages(scene)[0])
            if page in chapters:
                spot += rest(spot, page, "One chapter ends and the party "
                             "rests before the next.", night=True)
            body = page_text(page)
            if not body.strip():
                continue
            title = _title(scene, page, body)
            got = read(title, body)
            if got is None:
                say(f"p{page}: no answer")
                continue
            say(f"p{page} {title[:40]!r}: {got.stance} {got.difficulty} "
                + ", ".join(f"{f['count']} {f['name']}" for f in got.foes))
            if got.night == "before":
                spot += rest(spot, page, got.slept, night=True)
            if got.stance not in ("none", "told") and got.foes:
                field_it(scene, page, title, got, spot)
            if got.night == "after":
                rest(len(scenes), page, got.slept, night=True)
    for here, after in pairwise(scenes):
        here["exits"] = [after["id"]]
    scenes[-1]["exits"] = []
    return {**raw, "scenes": scenes}
