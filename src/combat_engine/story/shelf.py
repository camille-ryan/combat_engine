"""Which pages of a book are an adventure, and which only describe the world.

An adventure becomes scenes. A setting book makes none, and only adds to what
the campaign knows. One book can be both: a boxed set with a short adventure
after each place it describes, so the answer is by page and never by book.
#1880.

**No model.** An adventure talks to the party on nearly every page and a
setting page almost never does, so the words are counted and the answer is
smoothed, because an adventure has quiet pages too. Fitted on six books;
`plans/20261222-adventure-or-setting.md` has the score on eight others.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

#: Words for the players' own characters.
_PARTY = re.compile(
    r"\b(?:PCs?|player characters?|(?:the|your) (?:party|heroes|adventurers"
    r"|characters))\b(?!['\u2019]s? (?:handbook|class))", re.I)

#: Words for the people at the table. A page of advice or rules uses these.
_TABLE = re.compile(
    r"\b(?:players?(?!['\u2019]s? characters?| characters?)|campaigns?"
    r"|dungeon masters?|gaming)\b", re.I)

#: Shorter than this and a page says nothing either way.
_THIN = 40

#: Party words per 1,000 words, on an adventure page and on any other.
_PLAYED, _TOLD = 8.0, 0.6

#: The most one page can count for, towards an adventure and against. A page
#: full of the party is strong evidence and a quiet one is weak.
_LOUD, _QUIET = 3.0, 1.5

#: What it costs to change from one kind to the other between two pages.
_TURN = 4.0

#: A line that is only this, just after an adventure, starts the part that
#: tells what its ending changed. **Only after the last page:** inside an
#: adventure the same word heads the last scene, which is played.
_AFTER = re.compile(r"^\W*(?:epilogue|aftermath)\W*$", re.I | re.M)

#: The back of the book, which gives nothing away.
_BACK = re.compile(r"^\W*(?:an )?appendix\b[^.\n]*$", re.I | re.M)

#: How many pages with words on them after the last one may pass before it.
_SOON = 2


def _lean(text: str) -> float:
    words = len(text.split())
    if words < _THIN:
        return 0.0
    said = len(_PARTY.findall(text)) * math.log(_PLAYED / _TOLD)
    return max(-_QUIET, min(_LOUD, said - words / 1000 * (_PLAYED - _TOLD)))


def _advice(texts: list[str]) -> bool:
    """Most of these pages talk about the table more than about the party."""
    said = [(len(_TABLE.findall(t)), len(_PARTY.findall(t))) for t in texts]
    said = [pair for pair in said if any(pair)]
    return 2 * sum(table > party for table, party in said) > len(said)


def adventures(pages: dict[int, str]) -> list[tuple[int, int]]:
    """The first and last page of each adventure in a book, in order.

    Empty for a book that is all setting.
    """
    if not pages:
        return []
    order = sorted(pages)
    # The best path through two states. `back` says, for each page, whether
    # the best way to be in each state was to have been in it already.
    playing = telling = 0.0
    back: list[tuple[bool, bool]] = []
    for n in order:
        half = _lean(pages[n]) / 2
        stay = (playing >= telling - _TURN, telling >= playing - _TURN)
        back.append(stay)
        playing, telling = (
            (playing if stay[0] else telling - _TURN) + half,
            (telling if stay[1] else playing - _TURN) - half)
    on = playing > telling
    played: list[bool] = []
    for stay in reversed(back):
        played.append(on)
        on = on if stay[0 if on else 1] else not on
    found: list[tuple[int, int]] = []
    was = False
    for n, now in zip(order, reversed(played), strict=True):
        if now:
            found.append((found.pop()[0] if was else n, n))
        was = now
    return [(a, b) for a, b in found
            if not _advice([pages[n] for n in order if a <= n <= b])]


def afterwards(pages: dict[int, str]) -> frozenset[int]:
    """The pages that say what happened once an adventure was over.

    They run from the epilogue to the next adventure, the appendix or the end
    of the book. The whole run and not each page: most of it is headed like
    any page about the world. Camille, #1908:

    > *"This is definitely post-adventure and shouldn't factor into play
    > unless the party completes the adventure and the DM continues the
    > story."*
    """
    played = adventures(pages)
    found: set[int] = set()
    for i, (_, last) in enumerate(played):
        stop = played[i + 1][0] if i + 1 < len(played) else max(pages) + 1
        rest = [n for n in sorted(pages) if last < n < stop
                and len(pages[n].split()) >= _THIN]
        start = next((k for k, n in enumerate(rest[:_SOON])
                      if _AFTER.search(pages[n])), None)
        if start is None:
            continue
        for n in rest[start:]:
            if _BACK.search(pages[n]):
                break
            found.add(n)
    return frozenset(found)


def pages_in(folder: Path) -> dict[int, str]:
    """An imported book's pages, by number."""
    return {int(p.stem): p.read_text(errors="replace")
            for p in sorted(folder.glob("*.txt"))}


def say(found: list[tuple[int, int]], total: int) -> str:
    """The answer as a line for a person."""
    if not found:
        return f"a setting book, {total} pages and no adventure in them"
    runs = ", ".join(f"{a}-{b}" for a, b in found)
    count = sum(b - a + 1 for a, b in found)
    return (f"{len(found)} adventure{'s' if len(found) > 1 else ''}, "
            f"page{'s' if count > 1 else ''} {runs} of {total}")
