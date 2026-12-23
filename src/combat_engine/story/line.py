"""One printed line: what the log keeps, and what a player reads.

Below the rest of `story/` and importing none of it, so whatever writes a
line can write both halves of it. #1945.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

#: What wrote a line, so a reader can tell canon from dice from invention.
#:
#: **The split is the same one the graph draws between `page`, `earned`
#: and `invented`**, and it is not decoration: who wrote a line governs
#: how much it should be trusted. The adventure's prose is canon, a roll
#: is a fact the dice produced, and the DM's paragraph is a model's
#: invention that is allowed to be wrong. A reader shown all three in one
#: voice cannot tell them apart, which is the thing this whole component
#: spends its effort on. #930.
KINDS = ("scene", "recall", "roll", "mine", "dm", "note", "exit")


@dataclass(frozen=True)
class Thing:
    """Something a line mentions that has a ref and maybe a printed name."""

    ref: str
    #: The words `Line.shown` uses for it, which are ours and always safe.
    plain: str
    #: Keep the plain words after the name: *"<name>, a magic weapon"*.
    both: bool = False


class Line(str):
    """A printed line that remembers what kind of thing it is.

    **A `str` subclass rather than a dataclass, deliberately.** `lines`
    is read in a dozen places that do `" ".join(...)`, `ln.strip()` and
    `print(ln)` -- in `play.py`, `dm.py`, the campaign log and nine
    drivers -- and every one of them keeps working unchanged against a
    string that happens to carry an attribute. A dataclass would have
    meant touching all of them to gain nothing a reader of the CLI can
    see.

    **The sharp edge, stated because it will bite somebody:** any
    transformation returns a plain `str` and drops the kind.
    `line.strip()` is text, not a `Line`. Carry the object until the last
    moment and read `.kind` off the original.
    """

    kind: str
    #: What a player reads. **The string itself keeps the numbers**, so the
    #: campaign log and the drivers still have the d20 and the DC, and only
    #: whoever prints to a person asks for this. Same as the string on every
    #: line that has no arithmetic in it. #1767.
    #:
    #: **It never holds a ref or a printed name.** `named` adds the names,
    #: for a caller that is allowed them. #1945.
    shown: str
    #: What `shown` mentions, in the order it mentions them.
    things: tuple[Thing, ...]

    def __new__(cls, text: str, kind: str = "scene", shown: str = "",
                things: tuple[Thing, ...] = ()) -> Line:
        made = super().__new__(cls, text)
        made.kind = kind if kind in KINDS else "scene"
        made.shown = shown or text
        made.things = things
        return made

    def named(self, look: Callable[[str], str]) -> str:
        """`shown`, with the printed names `look` knows. `""` is unknown.

        The caller brings `look`, because who may be shown a name is the
        caller's to answer: the page has a switch for it and this does not.
        """
        out, rest = "", self.shown
        for thing in self.things:
            before, found, after = rest.partition(thing.plain)
            if not found:
                continue
            name = look(thing.ref)
            said = thing.plain if not name else (
                f"{name}, {thing.plain}" if thing.both else name)
            out, rest = out + before + said, after
        return out + rest
