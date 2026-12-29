"""The numbered places of a town or a region, off the pages that list them. #1795.

A book that maps a town prints a key: "1. The Gate", a few lines, "2. The Mill", and so
on, often over several pages. Reads that and nothing else, and asks no model.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

#: Fewer in a row than this is a list of something else.
LEAST = 5

_HEAD = re.compile(r"^[ \t]*(?:area[ \t]+)?(\S{1,3}?)[.:]?[ \t]+([A-Z][^\n.:;,!?]{2,45}?)[ \t]*$",
                   re.IGNORECASE)
#: What a page read off a picture puts round a heading.
_MARKS = re.compile(r"^[ \t]*(?:#+[ \t]*)?(?:\*\*)?|\*\*[ \t]*$")
#: A capital the typesetting set apart from its word. "A" and "I" are words.
_APART = re.compile(r"\b([B-HJ-Z]) (?=[a-z]{2})")
#: A creature's block, and no place.
_BLOCK = re.compile(r"\blevel \d", re.IGNORECASE)
#: A heading that runs on to the next line.
_GOES_ON = re.compile(r"\b(?:and|or|the|of|to|in|at)$", re.IGNORECASE)
#: Pages with a picture on them may stand between two of one list.
APART = 2
_OTHER = re.compile(r"^[ \t]*\(([A-Z][^()\n]{2,45})\)?[ \t]*$", re.IGNORECASE)
#: What a scan makes of a digit, by the digit.
_LOOKS = {"1": "1IlJ|!", "2": "2Zz", "3": "3", "4": "4A", "5": "5Ss", "6": "6Gb",
          "7": "7ZT?", "8": "8B", "9": "9gq", "0": "0OoQ"}


@dataclass(frozen=True)
class Listed:
    number: int
    name: str
    #: The other name printed under it, in brackets.
    other: str
    page: int
    text: str


def _reads(said: str, number: int) -> bool:
    want = str(number)
    return len(said) == len(want) and all(c in _LOOKS[d] for c, d in zip(said, want, strict=True))


def _title(name: str) -> bool:
    """A name and not the start of a sentence: its longer words have capitals."""
    long = [w for w in re.findall(r"[^\W\d_]+", name) if len(w) > 3]
    return bool(long) and all(w[0].isupper() for w in long)


def listed(pages: Mapping[int, str]) -> list[list[Listed]]:
    """Each numbered list of places, in the order printed."""
    lines = [(n, _APART.sub(r"\1", _MARKS.sub("", line))) for n in sorted(pages)
             for line in pages[n].splitlines()]
    out, at = [], 0
    while at < len(lines):
        heads, number, on = [], 1, at
        for i in range(at, len(lines)):
            if heads and lines[i][0] > heads[-1][3] + APART:
                break
            m = _HEAD.match(lines[i][1])
            if m is None or not _title(m[2]) or _BLOCK.search(m[2]):
                continue
            # One heading may be lost to the scan, and not the first.
            step = next((s for s in range(2 if heads else 1) if _reads(m[1], number + s)), None)
            if step is not None:
                number += step
                heads.append((number, i, m[2].strip(), lines[i][0]))
                number, on = number + 1, i
        if len(heads) < LEAST:
            at = (heads[0][1] if heads else len(lines)) + 1
            continue
        found = []
        for k, (num, i, name, page) in enumerate(heads):
            last = heads[k + 1][1] if k + 1 < len(heads) else next(
                (j for j in range(i, len(lines)) if lines[j][0] > page), len(lines))
            body = [line for _n, line in lines[i + 1:last]]
            if _GOES_ON.search(name) and body and _title(body[0]):
                name, body = f"{name} {body[0].strip()}", body[1:]
            other = _OTHER.match(body[0]) if body else None
            found.append(Listed(num, name, other[1].strip() if other else "", page,
                                "\n".join(body[1:] if other else body).strip()))
        # A row with nothing under it, after others that had: a table begins there.
        said = next((k for k, p in enumerate(found) if k and not p.text
                     and all(q.text for q in found[:k])), len(found))
        out.append(found[:said] if said >= LEAST else found)
        at = on + 1
    return out
