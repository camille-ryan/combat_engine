"""How long the party has once certain scenes are done, counted in nights. #2206.

A page says "8 hours": one night's sleep fits in that and a second doesn't. So
nights are what is counted, and nobody has to keep hours. The timeline counts
from the start of the adventure and brings on a scene. This counts from
something the party did, and running out **loses the adventure**.

**Nobody loses to it unwarned**: told as it starts, and again before the night
that would be too long.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Deadline:
    #: Every one of these has to be played before it starts.
    after: tuple[str, ...]
    #: Playing this one is being in time.
    until: str
    #: How many nights still fit.
    nights: int
    #: What the players are told as it starts, before the night that is one
    #: too many, and once that night is over.
    says: str
    warns: str
    lost: str


def read(raw: Any, where: str, scenes: Collection[str],
         problems: list[str]) -> Deadline | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object")
        return None
    before = len(problems)
    after = raw.get("after")
    if not isinstance(after, list) or not after:
        problems.append(f"{where}: 'after' lists the scenes that start it")
        after = []
    words = {k: str(raw.get(k, "")).strip() for k in ("until", "says", "warns", "lost")}
    for key, said in words.items():
        if not said:
            problems.append(f"{where}: needs {key!r}")
    for named in (*after, words["until"]):
        if named and named not in scenes:
            problems.append(f"{where}: {named!r} is not a scene")
    if words["until"] in after:
        problems.append(f"{where}: starts and ends with {words['until']!r}")
    nights = raw.get("nights")
    if type(nights) is not int or nights < 0:
        problems.append(f"{where}: 'nights' is how many still fit, got {nights!r}")
    if odd := sorted(set(raw) - {*words, "after", "nights"}):
        problems.append(f"{where}: does not know {', '.join(odd)}")
    if len(problems) > before or type(nights) is not int:
        return None
    return Deadline(after=tuple(after), nights=nights, **words)


def begin(deadlines: Sequence[Deadline], due: dict[str, int],
          been: Collection[str], rests: int) -> list[Deadline]:
    """Start those whose time has come. `due` keeps the nights slept by then."""
    fresh = []
    for i, one in enumerate(deadlines):
        if str(i) not in due and one.until not in been and set(one.after) <= set(been):
            due[str(i)] = rests
            fresh.append(one)
    return fresh


def tight(deadlines: Sequence[Deadline], due: dict[str, int],
          been: Collection[str], rests: int) -> Deadline | None:
    """The one that is missed with `rests` nights slept, if any is."""
    return next((one for i, one in enumerate(deadlines)
                 if str(i) in due and one.until not in been
                 and rests - due[str(i)] > one.nights), None)
