"""The words of a scanned book, read off the pictures of its pages. #1791.

A scan carries text some program once guessed at: "8raspin8" for "grasping", and a
page's lines in any order. macOS has a far better reader built in, so a book whose text
is that bad is read again. Nothing is installed and nothing leaves the machine. Where
there is no such reader the book keeps the text it came with, and `unscan` mends it.
"""

from __future__ import annotations

import json
import re
import shutil
import statistics
import subprocess
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import unscan

READER = Path(__file__).with_name("pictures.swift")
#: Fewer letters a page than this, through a whole book, and it has no text at all.
BARE = 200
#: The space between two columns is looked for in the middle of the page.
MIDDLE = [n / 100 for n in range(35, 66)]
#: A line this much further from black than most of its page is in coloured ink.
COLOURED = 0.04
#: More of the lines than this across it, and it isn't a space between columns.
ACROSS = 0.15


@dataclass(frozen=True)
class Line:
    """One line of print, and where it stands: 0 to 1, from the top left."""

    t: str
    x: float
    y: float
    w: float
    h: float
    #: How far from black it is printed, 0 to 1.
    ink: float = 0.0


def needed(texts: Sequence[str]) -> bool:
    """Is what the PDF says its pages say too bad to use?"""
    whole = "\n".join(texts)
    return len(whole) < BARE * len(texts) or unscan.rough(whole)


def read(pdf: Path) -> list[list[Line]] | None:
    """Every page's lines, or None where this machine cannot read a picture."""
    swift = shutil.which("swift")
    if swift is None or not Path("/System/Library/Frameworks/Vision.framework").exists():
        return None
    got = subprocess.run([swift, str(READER), str(pdf)], capture_output=True, text=True,
                         check=False)
    if got.returncode:
        return None
    return [[Line(**one) for one in json.loads(row)["lines"]]
            for row in got.stdout.splitlines()]


def _rows(lines: Iterable[Line], aloud: Callable[[Line], bool]) -> list[str]:
    """One column, top to bottom. What stands side by side is one row.

    Two or more lines of coloured print are what the DM reads out, and get the mark a
    quoted block has in a book that is text: `sight.read_aloud` looks for it.
    """
    rows: list[list[Line]] = []
    for one in sorted(lines, key=lambda a: a.y + a.h / 2):
        last = rows[-1][-1] if rows else None
        if last and abs(one.y + one.h / 2 - last.y - last.h / 2) < min(one.h, last.h) / 2:
            rows[-1].append(one)
        else:
            rows.append([one])
    said = [" ".join(a.t for a in sorted(row, key=lambda a: a.x)) for row in rows]
    marked = [all(aloud(a) for a in row) for row in rows]
    # One line with a smudge in it does not end the block. "When they come in, read:" does.
    marked = [on or (marked[n - 1:n] + marked[n + 1:n + 2] == [True, True]
              and not said[n].endswith(":")) for n, on in enumerate(marked)]
    return ["> " + text if on and any(marked[max(0, n - 1):n] + marked[n + 1:n + 2]) else text
            for n, (text, on) in enumerate(zip(said, marked, strict=True))]


def laid_out(lines: Sequence[Line]) -> str:
    """A page's lines in the order a person reads them."""
    # What runs up the edge of the page is its running title.
    flat = [a for a in lines if a.h < a.w or len(a.t) < 3]
    if not flat:
        return ""

    def over(g: float) -> list[Line]:
        return [a for a in flat if a.x < g - 0.005 and a.x + a.w > g + 0.005]

    ink = statistics.median(a.ink for a in flat)
    tall = statistics.median(a.h for a in flat)

    def aloud(a: Line) -> bool:
        # A heading is in colour too, and bigger.
        return a.ink > ink + COLOURED and a.h < tall * 1.3 and any(c.islower() for c in a.t)

    gutter = min(MIDDLE, key=lambda g: (len(over(g)), abs(g - 0.5)))
    wide = over(gutter)
    if len(wide) > ACROSS * len(flat):
        return "\n".join(_rows(flat, aloud))
    out: list[str] = []
    top = -1.0
    # A title across the page ends both columns above it.
    for stop in [*sorted(wide, key=lambda a: a.y), None]:
        end = stop.y if stop else 2.0
        band = [a for a in flat if a not in wide and top <= a.y < end]
        for side in (True, False):
            out += _rows((a for a in band if (a.x + a.w / 2 < gutter) is side), aloud)
        if stop:
            out.append(stop.t)
        top = end
    return "\n".join(out)


def reread(pdf: Path, texts: Sequence[str],
           read: Callable[[Path], list[list[Line]] | None] = read) -> list[str] | None:
    """The pages again, read off their pictures, or None when that is no help."""
    if not needed(texts):
        return None
    got = read(pdf)
    if got is None or len(got) != len(texts):
        return None
    # A page the reader found nothing on keeps what it had.
    return [laid_out(page) or old for page, old in zip(got, texts, strict=True)]


def boxed(page: str) -> list[str]:
    """What a page read again has the DM read out, one text a block."""
    blocks: list[list[str]] = [[]]
    for line in page.splitlines():
        if line.startswith("> "):
            blocks[-1].append(line[2:])
        elif blocks[-1]:
            blocks.append([])
    return [re.sub(r"(?<=[a-z])- (?=[a-z])", "", " ".join(b)) for b in blocks if b]
