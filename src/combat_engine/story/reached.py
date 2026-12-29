"""Which pages of the book a campaign has been to. #1915.

The graph holds the whole adventure, so a guard met on page 12 can recite
what the party is meant to find on page 62. Holding that back needs to know
where the party has been, and a converted scene does not say.

**A scene is put on a page only when something settles it**, in this order:

1. the scene says so itself, in `_pages`;
2. a long run of its read-aloud text is printed on exactly one page. This
   beats the outline: a chapter heading can sit pages before its first scene;
3. the outline has the heading the scene was made from.

Anything else is **not placed**, and a scene that is not placed opens
nothing. The other default would hand over the whole book because of one
scene nobody could find.

**What is reached is a set of pages and never "up to here".** One converted
adventure visits its pages out of order.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from combat_engine.db import ROOT

from .graph import Fact
from .importer import Heading, _slug, bounded_by, draft
from .module import Module, Scene
from .printed import fights

if TYPE_CHECKING:
    from .save import Campaign

#: Words in one run, and how many runs a page must have to itself before the
#: wording is taken as proof. Over six adventures, every page the outline
#: disagreed with had 13 or more, and was right when read by eye.
RUN = 6
RUNS = 10

Range = tuple[int, int, str]


def _headings(folder: Path) -> tuple[list[Heading], int]:
    where = folder / "outline.json"
    if not where.exists():
        return [], 0
    raw = json.loads(where.read_text())
    items = raw if isinstance(raw, list) else raw.get("outline") or []
    heads = [Heading(title=h["title"], depth=h.get("depth", 0),
                     page=h.get("page", -1)) for h in items]
    return heads, max([h.page for h in heads] + [1]) + 2


def ranges_for(folder: Path) -> dict[str, Range]:
    """Each scene's `(lo, hi, heading)`, derived from the outline **at run
    time**.

    **Not read off `module.draft.json`.** One draft on disk predates
    `_unsummarise` and carries both copies of ten scenes -- the summary
    section's and the real one's -- so reading it would hand half the scenes
    a one-page overview as their source.

    The heading comes back too, because a page range alone cannot attribute
    a check -- see `converted.slice_for`.
    """
    heads, total = _headings(folder)
    out: dict[str, Range] = {}
    if not heads:
        return out
    for s in draft(folder.name, heads, total)["scenes"]:
        lo, _, hi = (s.get("_pages") or "0-0").partition("-")
        out[s["id"]] = (int(lo or 0), int(hi or lo or 0), s.get("name", ""))
    return out


def edits(a: str, b: str, cap: int = 2) -> int:
    """Levenshtein distance between `a` and `b`, stopping above `cap`.

    **A real edit distance, because the fault is an insertion.** Comparing
    character by character counts one inserted letter as a difference at
    every position after it.
    """
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def near(sid: str, pages: Mapping[str, Range]) -> Range | None:
    """The outline entry whose id is a corrected spelling of `sid`, or None.

    **Guarded by the digits, not by similarity.** The ids of two different
    rooms in one dungeon differ only in a number -- `area-1-...` against
    `area-2-...` is one edit -- so the **digit sequence must be identical**.
    """
    if not sid:
        return None
    mine = re.findall(r"\d+", sid)
    best: tuple[int, Range] | None = None
    for other, rng in pages.items():
        if other == sid or re.findall(r"\d+", other) != mine:
            continue
        d = edits(sid, other)
        if d <= 2 and (best is None or d < best[0]):
            best = (d, rng)
    return best[1] if best else None


def _plain_headings(folder: Path) -> dict[str, Range]:
    """Every heading that is printed once, scene or not, by its slug.

    A town a converter wrote a scene for by hand is under a heading the
    draft files as reference, so it is not in `ranges_for`.
    """
    heads, total = _headings(folder)
    out: dict[str, Range] = {}
    twice: set[str] = set()
    for i, h in enumerate(heads):
        slug = _slug(h.title, "")
        if not slug or h.page < 0:
            continue
        if slug in out:
            twice.add(slug)
        out[slug] = (h.page, max(bounded_by(heads, i, total) - 1, h.page),
                     h.title)
    return {k: v for k, v in out.items() if k not in twice}


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i:i + RUN]) for i in range(len(words) - RUN + 1)}


def _worded(scene: Scene, book: Mapping[int, set[tuple[str, ...]]],
            ) -> int | None:
    """The one page this scene's read-aloud text is printed on, or None.

    A run printed on two pages says nothing about which, so it is not
    counted: an opening can be repeated in part on the back of the book.
    """
    mine = _runs(scene.sets)
    if len(mine) < RUNS:
        return None
    hits = {n: mine & runs for n, runs in book.items() if mine & runs}
    seen = Counter(run for found in hits.values() for run in found)
    sure = [n for n, found in hits.items()
            if sum(seen[run] == 1 for run in found) >= RUNS]
    return sure[0] if len(sure) == 1 else None


def _stated(scene: Scene) -> tuple[int, int] | None:
    got = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", scene.pages)
    if got is None:
        return None
    lo, hi = int(got[1]), int(got[2] or got[1])
    return (lo, hi) if lo <= hi else None


_PLACED: dict[Path, dict[str, tuple[int, int]]] = {}


def forget(module_id: str = "") -> None:
    """Drop what was worked out for one module, or for all of them."""
    if module_id:
        _PLACED.pop(ROOT / "modules" / module_id, None)
    else:
        _PLACED.clear()


def place(module: Module, folder: Path | None = None,
          ) -> dict[str, tuple[int, int]]:
    """The first and last page of every scene that could be placed.

    A scene that is not in the answer could not be. `missing` lists those.
    """
    folder = folder or ROOT / "modules" / module.id
    if folder in _PLACED:
        return _PLACED[folder]
    book = {int(p.stem): _runs(p.read_text(errors="replace"))
            for p in (folder / "pages").glob("*.txt") if p.stem.isdigit()}
    drafted, plain = ranges_for(folder), _plain_headings(folder)
    out: dict[str, tuple[int, int]] = {}
    for scene in module.scenes.values():
        said = _stated(scene)
        if said is not None:
            out[scene.id] = said
            continue
        found = (drafted.get(scene.id) or near(scene.id, drafted)
                 or plain.get(scene.id))
        page = _worded(scene, book)
        if page is not None and not (found and found[0] <= page <= found[1]):
            out[scene.id] = (page, page)
        elif found:
            out[scene.id] = found[:2]
    _PLACED[folder] = out
    return out


def spanned(said: str) -> list[int]:
    """The pages of "12-15", or of "66, 79"."""
    out: list[int] = []
    for lo, hi in re.findall(r"(\d+)(?: *- *(\d+))?", said):
        out += range(int(lo), int(hi or lo) + 1)
    return out


#: For a book whose fights have no heading to look for.
UNTOLD = "no page heads a fight with its XP, so a lost one can't be told"


def fights_lost(module: Module, pages: Mapping[int, str], read: int | None = None,
                where: Mapping[str, tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    """Page and XP of each printed encounter where no fight or challenge of ours is. #2605.

    `read` is the last page that was imported.
    """
    headed = [(n, xp) for n, page in sorted(pages.items()) for xp in fights(page)
              if read is None or n <= read]
    if not headed:
        return []
    where = place(module) if where is None else where
    ours: set[int] = set()
    # A fight that stands on no such page may be one of these all the same. Each is one.
    adrift: list[int] = []
    for s in module.scenes.values():
        if s.kind in ("combat", "skill_challenge"):
            lo, hi = where.get(s.id, (0, -1))
            ours |= {*range(lo, hi + 1)}
            if s.kind == "combat" and not any(lo <= n <= hi for n, _ in headed):
                adrift.append(s.xp)
    out = []
    for n, xp in headed:
        if n not in ours:
            if xp in adrift:
                adrift.remove(xp)
            else:
                out.append((n, xp))
    return out


def missing(module: Module, folder: Path | None = None) -> list[str]:
    """Scenes with no page, but for a rest, which has nothing on one."""
    placed = place(module, folder)
    return [s.id for s in module.scenes.values()
            if s.id not in placed and s.kind != "rest"]


def pages(module: Module, scenes: Iterable[str],
          folder: Path | None = None) -> frozenset[int]:
    """Every page the party has been to, given the scenes they have been in."""
    placed = place(module, folder)
    return frozenset(n for sid in scenes if sid in placed
                     for n in range(placed[sid][0], placed[sid][1] + 1))


def so_far(campaign: Campaign, module: Module,
           folder: Path | None = None) -> frozenset[int]:
    """Every page this campaign has been to, the scene it is in included."""
    return pages(module, [*campaign.visited, campaign.scene], folder)


def report(module: Module, folder: Path | None = None) -> str:
    """What to say about scenes that have no page. Empty when all have one.

    Empty too with no book on disk, where there is nothing to place.
    """
    folder = folder or ROOT / "modules" / module.id
    if not (folder / "pages").is_dir():
        return ""
    lost = missing(module, folder)
    return (f"{len(lost)} scene(s) matched to no page, so they count as "
            f"nowhere new: {', '.join(lost)}") if lost else ""


def is_open(fact: Fact, reached: frozenset[int]) -> bool:
    """Whether the party may be told this: anybody may, or they have been there.

    What the table earned or made up was said in play, so it is always open.
    **A printed fact whose page cannot be read is not.**
    """
    if fact.source != "page" or fact.common is True:
        return True
    got = re.fullmatch(r"p(\d+)", fact.where)
    return got is not None and int(got[1]) in reached
