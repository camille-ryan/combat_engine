"""Which words of the DM's text are names, and what the party knows of each. #2357, #2356.

**Only words that stand in the line**, and each written word is a card of its own: a graph
may tie a stranger to somebody the party has not seen through, and nothing marks which
ties are secret. The kind may be a secret too, so it is said only where a scene the party
has reached shows it. What is known comes from `story/lore.py`, which tells nothing
under a name that is only another name of somebody.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache
from typing import Any

from combat_engine.story import graph as graph_mod
from combat_engine.story import lore
from combat_engine.story import run as run_mod
from combat_engine.story.module import Module
from combat_engine.story.save import Campaign

#: The DM's own lines. A roll's or a note's are the game's words.
TOLD = ("scene", "dm")
#: Words inside a name that a book writes small.
SMALL = frozenset({"of", "the", "and", "in", "on", "at", "to", "for", "s"})
#: What may stand between the start of a sentence and its first word.
_OPENS = re.compile(r"(?:(?:^|[.!?:;\n\u2014]|--)[\s\"'\u201c\u2018(\[]*|[\"\u201c(\[])$")
_WORD = re.compile(r"\w+")

Words = tuple[str, ...]


def _words(name: str) -> Words:
    return tuple(_WORD.findall(graph_mod._fold(name)))


@lru_cache(maxsize=8)
def _of_book(module_id: str, past: tuple[str, ...], stamp: int) -> tuple[
        frozenset[Words], frozenset[str]]:
    """Every name the adventure's graph holds, and every word it writes small."""
    canon: Any = _BOOKS[stamp]
    text = " ".join([f.quote or f.text for e in canon.entities.values() for f in e.facts]
                    + [p.text for p in canon.passages])
    return (frozenset(w for key in canon.index if (w := _words(key))),
            frozenset(re.findall(r"(?<![\w'\u2019-])[a-z]\w+", text)))


#: Graphs by identity, so that one read again after an import is looked at again.
_BOOKS: dict[int, Any] = {}


def _names(people: Iterable[str]) -> set[Words]:
    """Everybody's whole name, and each word of it that is theirs alone."""
    out: set[Words] = set()
    for name in people:
        if whole := _words(name):
            out.add(whole)
        own = re.split(r"[(,&/]|\s(?:of|the|and)\s", name)[0]
        for part in re.findall(r"[^\W\d_][\w'\u2019-]+", own):
            if part[0].isupper() and part.lower() not in graph_mod.TITLES:
                out.add(_words(part))
    return out


class Names:
    """What can be named in one campaign as it stands."""

    def __init__(self, module: Module, campaign: Campaign) -> None:
        been = [module.scenes[s] for s in (*campaign.visited, campaign.scene)
                if s in module.scenes]
        self.heroes = {words: f"{sheet.cls.title()}, level {sheet.level}."
                       for slot, sheet in enumerate(campaign.party.sheets)
                       for words in _names([campaign.persona(slot).name])}
        self.people = _names(n.name for scene in been for n in scene.npcs)
        # The whole title, or all of it after "Encounter 3:". A part of one may be
        # whoever lives there.
        self.places = {_words(t) for scene in been
                       for t in (scene.name, scene.name.rpartition(":")[2])}
        self.small: frozenset[str] = frozenset()
        known: set[Words] = {*self.heroes, *self.people}
        past = tuple(p.module for p in campaign.past)
        canon = run_mod._canon(module, past)
        if canon is not None:
            _BOOKS[id(canon)] = canon
            book, self.small = _of_book(module.id, past, id(canon))
            known |= book
        self.known = known
        self.canon: Any = canon
        self.most = max(map(len, known), default=0)

    def kind(self, words: Words) -> str:
        if words in self.heroes:
            return "hero"
        if words in self.people:
            return "person"
        return "place" if words in self.places else ""

    def found(self, text: str) -> list[tuple[str, Words]]:
        """Each name in a line, once, as it is written there."""
        at = [(m.group(), m.start(), m.end()) for m in _WORD.finditer(text)]
        folded = [graph_mod._fold(word) for word, _, _ in at]
        out: dict[Words, str] = {}
        i = 0
        while i < len(at):
            for n in range(min(self.most, len(at) - i), 0, -1):
                words = tuple(folded[i:i + n])
                if words in self.known and self._is_name(text, [w for w, _, _ in at[i:i + n]],
                                                         at[i][1]):
                    out.setdefault(words, text[at[i][1]:at[i + n - 1][2]])
                    i += n
                    break
            else:
                i += 1
        return [(word, words) for words, word in out.items()]

    def _is_name(self, text: str, words: list[str], start: int) -> bool:
        if not all(w[0].isupper() or w[0].isdigit() or w in SMALL for w in words):
            return False
        if len(words) > 1:
            return True
        # A capital says nothing at the start of a sentence.
        return not (words[0].lower() in self.small and _OPENS.search(text[:start]))


def marked(module: Module, campaign: Campaign, lines: list[dict[str, Any]],
           ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """The lines, each with the names in it, and a card for every written name."""
    names = Names(module, campaign)
    cards: dict[str, dict[str, Any]] = {}
    out = []
    for line in lines:
        here = []
        for word, words in names.found(line["text"]) if line["kind"] in TOLD else ():
            key = " ".join(words)
            here.append({"word": word, "key": key})
            if key not in cards:
                scene = module.scenes.get(line.get("scene", ""))
                # Their own party is no secret to anybody.
                known = (lore.Known((names.heroes[words],)) if words in names.heroes else
                         lore.card(module, campaign, word, names.canon))
                cards[key] = {"kind": names.kind(words), "says": list(known.says),
                              # No total and no target: the skill is what the page says.
                              "rolls": [{"who": r.who, "skill": r.skill, "says": list(r.says)}
                                        for r in known.rolls if r.says],
                              "first": scene.title if scene else ""}
        out.append({**line, "names": here} if here else line)
    return out, cards
