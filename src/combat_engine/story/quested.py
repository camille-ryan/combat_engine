"""Puts the quests a book prints into its import. #2398.

A quest's name and XP stand on the page in a fixed shape (`printed.quests`). Where it is
done does not: the book may say "this completes the quest" on that page, and mostly says
nothing. So every later page that names what the quest is about is read by itself, and the
last one where the heroes get it done counts. The first is as a rule only a clue.

A quest nobody can place is left out, and `scripts/openings.py` names it.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from . import printed
from .gist import _pages

if TYPE_CHECKING:
    from . import llm

GOAL = """\
You read one page of an adventure for a roleplaying game. The page sets the heroes a quest.
goal: say in one plain sentence what the heroes must do to complete that quest, as an order to them that begins with a verb, with the names the page uses. Say what the page says. Add nothing.
about: the one to three names or words, copied from the page, of the person, creature or thing the quest is about: whom to find or beat, what to bring back. Not who gives the quest, and not the town."""  # noqa: E501

HERE = """\
You read one page of an adventure, and one quest of the heroes.
Is this the page where the heroes get the quest done: where they find, free, beat, get or hand over what the quest is about?
A page that only tells of it, hints at it, or gives a clue where it is: no.
If yes, copy the sentence of the page that shows it."""  # noqa: E501

#: `(which question, the text it is asked about) -> the answer`, or `None` for no answer.
Ask = Callable[[str, str], "dict[str, Any] | None"]

_SCHEMAS: dict[str, dict[str, Any]] = {
    "goal": {"type": "object", "required": ["goal", "about"], "properties": {
        "goal": {"type": "string"},
        "about": {"type": "array", "items": {"type": "string"}, "maxItems": 3}}},
    "here": {"type": "object", "required": ["why", "done_here", "sentence"], "properties": {
        "why": {"type": "string"}, "done_here": {"type": "boolean"},
        "sentence": {"type": "string"}}}}
#: How much of the page round a quest is read, before it and after it.
_BEFORE, _AFTER = 1500, 900
_LONG = 6500
#: The page says itself that the quest is done here. A word may be cut at a line's end.
_SAID = re.compile(r"\bcom-?\s*plet\w*\s+(?:an?|the|that|this)\s+(?:\w+\s+)?quest\b(?!\s+if\b)",
                   re.I)
#: And names it within this many letters.
_NEAR = 220
#: A word on more pages than this share of them finds nothing.
_COMMON = .35


def reader(role: llm.Role) -> Ask:
    from . import llm

    def ask(which: str, body: str) -> dict[str, Any] | None:
        try:
            return llm.structured(role, [
                {"role": "system", "content": GOAL if which == "goal" else HERE},
                {"role": "user", "content": body}], _SCHEMAS[which], tag="quested") or None
        except llm.NoModel:
            return None

    return ask


def _bare(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def _about(names: list[str], n: int, pages: dict[int, str]) -> set[str]:
    """The words that lead to it: those of its names that come again after page `n`, and
    aren't all over the book if there are others."""
    bare = [_bare(p) for p in pages.values()]
    after = "|".join(_bare(p) for m, p in pages.items() if m > n)
    words = {w for name in names for x in re.findall(r"[^\W\d_]{4,}", name)
             if (w := _bare(x)) in after}
    rare = {w for w in words if sum(w in p for p in bare) < len(bare) * _COMMON}
    return rare or words


def finished(goal: str, about: list[str], n: int, pages: dict[int, str], ask: Ask) -> int:
    """The page after page `n` where a quest is done, or 0."""
    words = _about(about, n, pages)
    later = [m for m in sorted(pages) if m > n and any(w in _bare(pages[m]) for w in words)]
    for m in later:
        for hit in _SAID.finditer(pages[m]):
            round_it = _bare(pages[m][max(0, hit.start() - _NEAR):hit.end() + _NEAR])
            if any(w in round_it for w in words):
                return m
    # From the back: the last yes is the one that counts.
    return next((m for m in reversed(later) if (ask(
        "here", f"THE PAGE:\n{pages[m][:_LONG]}\n\nTHE QUEST: {goal}") or {}).get(
            "done_here")), 0)


def _scene(scenes: list[dict[str, Any]], page: int, *, last: bool) -> int:
    """Which scene of the road a page belongs to, or the last one before it, or -1. A
    fight that only breaks out if somebody starts it (`-if`) is none of them."""
    road = [(i, _pages(s)) for i, s in enumerate(scenes) if s["kind"] != "rest"
            and not s["id"].endswith("-if") and "_pages" in s]
    if on := [i for i, its in road if page in its]:
        return on[-1 if last else 0]
    before = [(its[-1], i) for i, its in road if its[-1] < page]
    return max(before)[1] if before else -1


def _slug(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:7])


def put_in(raw: dict[str, Any], pages: dict[int, str], ask: Ask,
           say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with the quests of these pages that have a scene to end in."""
    scenes, out = raw["scenes"], list(raw.get("quests", ()))
    hooked = 0
    for n in sorted(pages):
        for quest in printed.quests(pages[n], raw.get("party_size", 5), pages.get(n - 1, "")):
            # Hooks are ways into one story, and a party has one of them.
            if quest.hook and hooked and n - hooked < 2:
                hooked = n
                continue
            near = pages[n][max(0, quest.at - _BEFORE):quest.at + _AFTER]
            head = quest.name or " ".join(pages[n][quest.at:quest.at + 90].split())
            got = ask("goal", f"THE PAGE:\n{near}\n\nTHE QUEST IS THE ONE PRINTED AT: "
                              f"\"{head}\"")
            if not got or not got["goal"].strip():
                continue
            what = f"p{n}, {quest.xp} XP"
            end = finished(got["goal"], got["about"], n, pages, ask)
            here = max(0, _scene(scenes, n, last=False))
            done = _scene(scenes, end, last=True)
            if done <= here:
                say(f"quest {what}: no scene ends it")
                continue
            ident = _slug(quest.name or got["goal"])
            if any(q["id"] == ident for q in out):
                ident += f"-p{n}"
            out.append({"id": ident, "kind": quest.kind, "xp": quest.xp,
                        "offered_by": scenes[here]["id"], "done_when": scenes[done]["id"],
                        "says": got["goal"].strip(),
                        **({"coins": quest.coins} if quest.coins else {})})
            hooked = n if quest.hook else hooked
            say(f"quest {what}: from {scenes[here]['id']} to {scenes[done]['id']} (p{end})")
    return {**raw, "quests": out} if out else raw
