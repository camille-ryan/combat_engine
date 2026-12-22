"""What an encounter on a page is *for*, in terms this edition can build.

An adventure from another edition states its fights in numbers that mean
nothing here. Camille, 2026-12-22:

> *"The edition conversion requires that we get the gist of an encounter, and
> then the 4e encounter constructer can pick relevant number and level of
> monsters and reflavor (or not) to match that gist."*

So a model reads one page and says who is there, what part each plays and how
dangerous it feels; `cast_list` does the rest. **No number is taken from the
page but a count of bodies.**

Two questions, asked apart, because asked together the model called every
encounter a fight:

* `STANCE` -- fight, talk, avoid, or nothing here -- with the sentence that
  shows it, checked against the page.
* `BEINGS` -- everyone present, each with a side. Asking for the foes alone
  got the captives too; asking which side each is on does not.

`plans/20261214-ner-bakeoff.md` has the measurements.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from .module import RANKS, ROLES

if TYPE_CHECKING:
    from . import llm

#: What a scene can be meant as. `none` is a page with nobody to oppose the
#: party, which is most of an adventure.
STANCES = ("fight", "talk", "avoid", "none")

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


@dataclass
class Gist:
    """One page's encounter. `foes` is ready for a scene's own field."""

    stance: str
    #: The page's own words for why, or `""` when it did not ground.
    quote: str = ""
    difficulty: str = ""
    foes: list[dict[str, Any]] = field(default_factory=list)
    later: str = ""
    goal: str = ""
    special: str = ""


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
        return llm.structured(role, [
            {"role": "system", "content": system},
            {"role": "user", "content":
                f"THE PAGE:\n{body}\n\nTHE ENCOUNTER: {title}"},
        ], schema, tag="gist")

    def read(title: str, body: str) -> Gist | None:
        try:
            meant = ask(STANCE, title, body, first)
            if meant.get("stance") not in STANCES:
                return None
            shown = ground(meant["quote"], body)
            out = Gist(meant["stance"], shown[0] if shown else "")
            if out.stance == "none":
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


def weave(raw: dict[str, Any], page_text: Callable[[int], str],
          read: Callable[[str, str], Gist | None],
          say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with every page's encounter put in.

    **A fight on a later page of a scene becomes a scene after it.** A
    heading can run for seven pages and hold several encounters, and asking
    once per scene found five fights in a whole book.

    What the page means as talk, or as hopeless, stays the scene it was and
    keeps its foes in `_gist`: somebody may still draw a sword.

    `raw` is not changed. Fights it already had are asked about again rather
    than trusted, since they came from the reader this replaces.
    """
    scenes: list[dict[str, Any]] = []
    last: set[str] = set()
    for old in raw["scenes"]:
        scene = {k: v for k, v in old.items()
                 if k not in ("foes", "difficulty", "exits")}
        scene["kind"] = "roleplay"
        scenes.append(scene)
        for page in _pages(scene):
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
            if got.stance == "none" or not got.foes:
                continue
            names = {f["name"].lower() for f in got.foes}
            if got.stance != "fight":
                scene.setdefault("_gist", []).append(
                    {"page": page, **asdict(got)})
                continue
            if names <= last:
                # A page of statistics restates the fight before it. #1821.
                say(f"p{page}: the fight before it again, not fielded twice")
                continue
            last = names
            fight = {"kind": "combat", "foes": got.foes,
                     "difficulty": got.difficulty,
                     "_gist": [{"page": page, **asdict(got)}]}
            if page == _pages(scene)[0]:
                scene |= fight
                continue
            scenes.append({
                "id": f"{scene['id']}-p{page}", "name": title,
                "_pages": f"{page}-{page}",
                "brief": " ".join(body.split())[:1200],
                **({"level": scene["level"]} if scene.get("level") else {}),
                **fight})
    for here, after in pairwise(scenes):
        here["exits"] = [after["id"]]
    scenes[-1]["exits"] = []
    return {**raw, "scenes": scenes}
