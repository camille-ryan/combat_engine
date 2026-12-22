"""What does each monster look like, and how do we know?

`api/mini_shapes.tsv` gives every monster an outline for its paper mini, and a letter for
how that is known (`api/mini.py` lists them). This finds better evidence for the weak
ones, in books you supply yourself:

    uv run scripts/shapes.py                 how many rest on what
    uv run scripts/shapes.py --find          search the books, write the passages out
    uv run scripts/shapes.py --apply FILE    take answers back in

`--find` reads every PDF in `resources/` and `modules/`, and the compendium's other
tables. It writes only to `plans/out/`, which is git-ignored, because the passages are the
publishers' words and carry printed names. Web addresses behind the `w` answers are in
`localization/mini_sources.tsv`, for the same reason. **It does not decide.** A reader does, since
most passages that share a word with a monster are about something else.

`--apply` takes `ref, shape, head, known` a line, tab separated, and refuses the whole
file if any line is not a known ref and a shape the page can draw.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from combat_engine.api.mini import SHAPES
from combat_engine.db import NAMES, ROOT

OUT = ROOT / "plans" / "out" / "shapes"
SOURCE = ROOT / "compendium.sqlite"
TABLES = ("Race", "Companion", "Glossary", "Associate", "Background", "Theme", "Ritual",
          "ParagonPath", "EpicDestiny", "Trap", "Item", "Terrain")
KNOWN = {"t": "the card", "b": "a book", "w": "a web page", "k": "memory only", "u": "a guess"}
WEAK = "ku"

#: Words that describe a body. A passage needs three different ones.
BODY = re.compile(
    r"\b(resembl\w+|looks? like|appear(?:s|ance)|tall|squat|skin|fur|furry|scal(?:es|y)"
    r"|feather\w*|wings?|winged|tail|horn(?:s|ed)?|tusks?|snout|muzzle|beak|claws?|talons?"
    r"|tentacl\w+|eyes?|teeth|fangs|legs?|legged|limbs?|arms?|body|bodies|heads?|torso"
    r"|hooves|mane|serpentine|reptil\w+|insect\w*|humanoid|canine|feline|skeletal|corpse"
    r"|rotting|gaunt|hulking|hairy|bald|ears?|slim[ey]|carapace|shell)\b", re.IGNORECASE)
CUES = 3
#: A word on more monsters than this is a job or a colour, not a kind of creature.
COMMON = 40


def table() -> dict[str, list[str]]:
    rows = (line.split("\t") for line in SHAPES.read_text().splitlines())
    return {ref: rest for ref, *rest in rows}


def _pages(path: Path) -> list[tuple[str, int, str]]:
    import logging

    from pypdf import PdfReader

    logging.disable(logging.ERROR)
    try:
        texts = [page.extract_text() or "" for page in PdfReader(path).pages]
    except Exception as exc:
        print(f"  unreadable: {path.name}: {exc}", file=sys.stderr)
        return []
    return [(path.stem, n, re.sub(r"\s+", " ", re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", t)))
            for n, t in enumerate(texts, 1)]


def library() -> list[tuple[str, int, str]]:
    books = [p for d in ("resources", "modules") for p in sorted((ROOT / d).glob("*.pdf"))]
    for d in ("resources", "modules"):
        if not (ROOT / d).is_dir():
            print(f"  no {d}/ here, so none of its books were read", file=sys.stderr)
    with ProcessPoolExecutor(4) as pool:
        pages = [page for book in pool.map(_pages, books) for page in book]
    print(f"{len(books)} books, {len(pages)} pages")
    with sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True) as src:
        for name in TABLES:
            for key, title, text in src.execute(f"SELECT ID, Name, PlainTxt FROM {name}"):
                pages.append((f"compendium {name}", key, " ".join(f"{title}. {text}".split())))
    return pages


def _words(name: str) -> list[str]:
    plain = re.sub(r"\(.*?\)", "", name)
    found = re.findall(r"[A-Za-z][A-Za-z'\u2019-]{3,}", plain)
    return [re.sub(r"['\u2019]s$", "", word.lower()) for word in found]


def find() -> int:
    names = {ref: v if isinstance(v, str) else v.get("name", "")
             for ref, v in json.loads(NAMES.read_text()).items() if v}
    rows = table()
    often = Counter(w for ref in rows for w in set(_words(names.get(ref, ""))))
    pages = library()
    index: dict[str, set[int]] = defaultdict(set)
    for n, (_, _, text) in enumerate(pages):
        for word in set(re.findall(r"[a-z][a-z'\u2019-]+", text.lower())):
            index[word].add(n)

    groups: dict[str, list[str]] = defaultdict(list)
    for ref, (_, _, known) in rows.items():
        if known in WEAK:
            words = [w for w in _words(names.get(ref, "")) if often[w] <= COMMON]
            for word in words:
                groups[word].append(ref)

    OUT.mkdir(parents=True, exist_ok=True)
    found: set[str] = set()
    with (OUT / "passages.txt").open("w") as out:
        for word, refs in sorted(groups.items()):
            best = []
            for n in index[word] | index[word + "s"]:
                book, page, text = pages[n]
                for hit in re.finditer(rf"\b{re.escape(word)}s?\b", text, re.IGNORECASE):
                    said = text[max(0, hit.start() - 120):hit.end() + 330]
                    cues = len({c.lower() for c in BODY.findall(said)})
                    if cues >= CUES:
                        best.append((cues, book, page, said))
            if not best:
                continue
            found.update(refs)
            out.write(f"## {word}\n")
            for _, book, page, said in sorted(best, reverse=True)[:2]:
                out.write(f"  [{book} p{page}] {said}\n")
            for ref in refs:
                out.write(f"  {ref}\t{names[ref]}\tnow: {' '.join(rows[ref])}\n")
    weak = sum(known in WEAK for _, _, known in rows.values())
    print(f"{len(found)} of {weak} weak answers have a passage to read: {OUT / 'passages.txt'}")
    return 0


def apply(path: Path) -> int:
    rows = table()
    shapes = {shape for shape, _, _ in rows.values()}
    heads = {head for _, head, _ in rows.values()}
    new = {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        ref, shape, head, known = line.split("\t")[:4]
        if ref not in rows or shape not in shapes or head not in heads or known not in KNOWN:
            print(f"line {n} refused, nothing written: {line}", file=sys.stderr)
            return 1
        new[ref] = [shape, head, known]
    moved = sum(rows[ref][:2] != row[:2] for ref, row in new.items())
    rows |= new
    SHAPES.write_text("".join("\t".join([ref, *row]) + "\n" for ref, row in rows.items()))
    print(f"{len(new)} answers taken, {moved} of them a different picture")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--find", action="store_true", help="search the books for the weak ones")
    ap.add_argument("--apply", type=Path, metavar="FILE", help="take answers back in")
    args = ap.parse_args()
    if args.apply:
        return apply(args.apply)
    if args.find:
        return find()
    count = Counter(known for _, _, known in table().values())
    for letter, what in KNOWN.items():
        print(f"{count[letter]:6d}  {letter}  {what}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
