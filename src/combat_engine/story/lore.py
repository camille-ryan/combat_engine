"""What the party knows of somebody or something named, and by which roll. #2356.

Asked for a name that stands in the DM's own words, so it never says that somebody
exists. Three things come of it:

* what every local would tell a stranger, as `hearsay` sorted the book's facts. No roll.
* what the party has found out in play, and who of them, when not all were there.
* of a kind of creature, what the printed roll gives: its origin, type and keywords at a
  moderate DC for its level, and what it shrugs off at a hard one. Each hero rolls once,
  and keeps that die for the whole story, though not the bonus.

**What it holds back it does not mention.** A fact the book keeps from the street is not
here, nor is the kind of anybody with a name of their own: that may be the secret.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from random import Random
from typing import TYPE_CHECKING, Any

from combat_engine.db import game
from combat_engine.dc import dc

from . import cast_list, plain
from . import table as table_mod
from .graph import _fold

if TYPE_CHECKING:
    from .graph import Entity, Graph
    from .module import FoeSpec, Module
    from .save import Campaign

#: The printed table: the skill, by a creature's origin or keyword.
SKILLS = {"aberrant": "dungeoneering", "construct": "arcana", "elemental": "arcana",
          "fey": "arcana", "immortal": "religion", "natural": "nature", "shadow": "arcana",
          "undead": "religion"}
_SIZES = {"tiny", "small", "medium", "large", "huge", "gargantuan"}
#: Words for whoever runs the game, and not from anybody in the street.
_TO_THE_DM = re.compile(r"\b(?:PCs?|characters?|adventurers?|players?|DM|party|heroes|"
                        r"encounter|adventure|DC|you|your|squares?)\b", re.I)
#: Facts for one card. A town has dozens.
MOST = 3


@dataclass(frozen=True)
class Roll:
    """The best of the party's, who made it, what it had to beat, and what it told."""

    who: str
    skill: str
    total: int
    dc: int
    says: tuple[str, ...] = ()


@dataclass(frozen=True)
class Known:
    """`says` took no roll. A roll that was lost is not here: that one was made says that
    the name is some kind of creature."""

    says: tuple[str, ...] = ()
    rolls: tuple[Roll, ...] = ()


def _words(name: str) -> frozenset[str]:
    """One goblin and a horde of goblins are the same kind."""
    return frozenset(w[:-3] + "f" if w.endswith("lves") else cast_list._singulars(w)[-1]
                     for w in re.findall(r"\w+", _fold(name)))


def _somebody(foe: FoeSpec) -> bool:
    """Is it one being and no kind? A boss mostly is, and "Such a one the Bold", and
    "Such a one, orc chief"."""
    return (foe.rank in ("elite", "solo") or "," in foe.name
            or " the " in f" {foe.name.lower()} ")


@lru_cache(maxsize=512)
def _creature(ref: str) -> dict[str, Any]:
    row = game().execute("SELECT level, keywords, resist, vulnerable, immune, rank FROM monster "
                         "WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        return {}
    words = [w for part in json.loads(row[1] or "[]")
             if (w := part.strip("(), ").lower()) and w not in _SIZES]
    return {"level": int(row[0]), "words": list(dict.fromkeys(words)),
            "resist": json.loads(row[2] or "{}"),
            "vulnerable": json.loads(row[3] or "{}"), "immune": json.loads(row[4] or "[]")}


def _kinds(module: Module, name: str) -> list[dict[str, Any]]:
    """The creatures of this adventure that go by it, and none who is somebody."""
    asked = _words(name)
    people = {w for s in module.scenes.values() for n in s.npcs for w in _words(n.name)}
    people |= {w for c in module.cast for w in _words(c.name)}
    refs = {cast_list.find_by_name(foe.name) for s in module.scenes.values() for foe in s.foes
            if asked and asked <= _words(foe.name) and not _somebody(foe)}
    if not asked or asked <= people:
        return []
    return [kind for ref in sorted(refs - {""}) if (kind := _creature(ref))]


def _amounts(what: dict[str, Any]) -> str:
    return plain.listed([f"{kind} {much}" for kind, much in sorted(what.items())])


def _shared(kinds: list[dict[str, Any]], key: str) -> dict[str, Any]:
    first, *rest = (k[key] for k in kinds)
    return {k: v for k, v in first.items() if all(r.get(k) == v for r in rest)}


@lru_cache(maxsize=8)
def _bonuses(_key: tuple[Any, ...], party: Any) -> list[dict[str, int]]:
    table = table_mod.lay(party.held)
    return [{skill: table.modifier(slot, skill) for skill in {*SKILLS.values()}}
            for slot in range(len(party.held.sheets))]


class _Held:
    """A party, for a cache that goes by who is in it."""

    def __init__(self, party: Any) -> None:
        self.held = party

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Held)

    def __hash__(self) -> int:
        return 0


def _roll(campaign: Campaign, name: str, skills: set[str], need: int) -> Roll:
    sheets = campaign.party.sheets
    key = (campaign.seed, *((s.cls, s.level) for s in sheets))
    best = max(
        (Random(f"{campaign.seed}:lore:{name}:{slot}").randint(1, 20) + mine[skill], -slot, skill)
        for slot, mine in enumerate(_bonuses(key, _Held(campaign.party))) for skill in skills)
    return Roll(campaign.persona(-best[1]).name, best[2], best[0], need)


def _of_creature(module: Module, campaign: Campaign, name: str) -> tuple[Roll, ...]:
    kinds = _kinds(module, name)
    if not kinds:
        return ()
    words = [w for w in kinds[0]["words"] if all(w in k["words"] for k in kinds)]
    # Of two sorts that share only a word nobody can say what it is.
    skills = {SKILLS[w] for w in words if w in SKILLS}
    if not skills:
        return ()
    level = min(k["level"] for k in kinds)
    roll = _roll(campaign, " ".join(sorted(_words(name))), skills, dc(level, "moderate"))
    if roll.total < roll.dc:
        return ()
    says = [f"A kind of {' '.join(words)}."]
    if roll.total >= dc(level, "hard"):
        says += [f"{word}: {_amounts(got)}." for word, key in (
            ("Resists", "resist"), ("Vulnerable", "vulnerable")) if (got := _shared(kinds, key))]
        if immune := [w for w in kinds[0]["immune"] if all(w in k["immune"] for k in kinds)]:
            says.append(f"Immune: {plain.listed(immune)}.")
    return (replace(roll, says=tuple(says)),)


def _tidy(text: str) -> str:
    return " ".join(re.sub(r" ?\u00ad\s*", "", text).split())


def _street(entity: Entity | None) -> list[str]:
    return [_tidy(f.text) for f in entity.facts
            if f.common is True and not f.after and not _TO_THE_DM.search(f.text)
            ][:MOST] if entity else []


def _theirs(graph: Graph | None, name: str) -> Entity | None:
    """Whoever goes by it as their own name. Said of "the old woman", a fact about somebody
    she is called elsewhere tells who she is, and nothing marks which such ties are secret."""
    held = graph.find(name) if graph else None
    own = {*re.findall(r"\w+", _fold(held.name))} if held else set()
    return held if {*re.findall(r"\w+", _fold(name))} <= own else None


def card(module: Module, campaign: Campaign, name: str, canon: Graph | None = None) -> Known:
    """What the party knows of `name`, as it stands written in a line they have read."""
    says = _street(_theirs(canon, name))
    held = _theirs(campaign.told, name)
    for fact in held.facts if held else ():
        if fact.source == "earned":
            who = f" ({plain.listed([*fact.told_by])})" if fact.told_by else ""
            says.append(f"{_tidy(fact.text)}{who}")
    return Known((*dict.fromkeys(says),), _of_creature(module, campaign, name))
