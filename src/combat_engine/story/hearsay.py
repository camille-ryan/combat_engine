"""What anybody in the street may know, sorted once at import. #1915.

`reached` opens a fact when the party has been to its page. Alone that holds
back far too much: the background, the maps and the reference pages are never
visited, and what a town is known for is printed there.

So each printed fact carries `Fact.common`: `True` for what every local would
tell a stranger, `False` for the rest, and `None` when nobody has asked yet.
**`None` is held back like `False`.** It is kept apart so a half-finished run
can be picked up, and so a graph nobody sorted can say so.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from . import llm
from .graph import Fact, Graph

#: **A verbatim literal, and tested as it stands.** See `story/CLAUDE.md` on
#: what a reflow alone does to this model.
SORT = """\
You sort sentences from an adventure book, so a storyteller knows what the
people in the story may say.

ANYBODY MAY KNOW THIS is only what every local would tell a stranger in the
street: what a public place is and who runs it, what a town or a group is
known for, how somebody looks, where a road goes, old history.

KEEP THIS BACK is everything else:
- what somebody plans, hides or is lying about, or who secretly works for whom
- what is in a room, a lair or a hideout, or who waits there
- how somebody fights, or what they do when attacked
- what the adventurers do, find, see or meet, or what happens next
- words somebody speaks
- any note to the person running the game

When you are not sure, keep it back."""

OPEN, HELD = "anybody may know this", "keep this back"

_SCHEMA = {
    "type": "object",
    "properties": {"verdict": {"type": "string", "enum": [HELD, OPEN]}},
    "required": ["verdict"],
}

#: Saved this often, so a run that is stopped loses little.
EVERY = 25


def ask(role: llm.Role, text: str) -> bool | None:
    """May anybody know this? `None` when the model gave no answer."""
    got = llm.structured(
        role, [{"role": "system", "content": SORT},
               {"role": "user", "content": f"SENTENCE:\n{text}"}],
        _SCHEMA).get("verdict")
    return {OPEN: True, HELD: False}.get(str(got))


def _printed(graph: Graph) -> list[Fact]:
    return [f for e in graph.entities.values() for f in e.facts
            if f.source == "page"]


def unsorted(graph: Graph) -> int:
    """How many printed facts nobody has sorted."""
    return sum(f.common is None for f in _printed(graph))


def is_sorted(graph: Graph) -> bool:
    """Whether every printed fact of the adventure in play has been sorted.

    A finished book's pages carry its name and are open whatever their mark.
    """
    return not any(f.common is None for f in _printed(graph)
                   if ":" not in f.where)


def warn(graph: Graph) -> str:
    """What to say at load when nothing can be held back. Empty when it can."""
    left = unsorted(graph)
    return (f"{left} fact(s) are not sorted, so people may tell the party "
            "things from later pages. Sort them with ingest.py --common"
            ) if left else ""


def _mark(graph: Graph, marks: dict[str, bool]) -> None:
    for entity in graph.entities.values():
        entity.facts = [
            replace(f, common=marks[f.text.strip()])
            if f.source == "page" and f.text.strip() in marks else f
            for f in entity.facts]


def sort(graph: Graph, may: Callable[[str], bool | None],
         save: Callable[[Graph], None] = lambda _: None) -> int:
    """Ask about every printed fact without a mark. Returns how many remain.

    One question a sentence, however many people it is on record under, and a
    sentence marked already is not asked again. A model that fails part way
    leaves the marks it gave, saved, and the error still reaches the caller.
    """
    marks = {f.text.strip(): f.common for f in _printed(graph)
             if f.common is not None}
    todo = [t for t in dict.fromkeys(f.text.strip() for f in _printed(graph))
            if t not in marks]
    try:
        for n, text in enumerate(todo, 1):
            got = may(text)
            if got is not None:
                marks[text] = got
            if n % EVERY == 0:
                _mark(graph, marks)
                save(graph)
    finally:
        _mark(graph, marks)
        save(graph)
    return unsorted(graph)
