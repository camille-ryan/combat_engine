"""Getting an adventure you own out of a PDF and into a shape worth filling in.

The first half of a **hybrid** pipeline, and the division is Camille's call:
this extracts mechanically, a session fills in by hand. #789.

## Why not a parser

The obvious thing is to parse the PDF into a module. The module now in
`modules/` says why not, in one data point: it has twenty combat encounters
and **one of the twenty headings is misspelled**. A regex drops that encounter
silently and reports nineteen; nobody notices until the campaign skips a fight
three hours in. A reader does not make that mistake, and no amount of
tightening the pattern generalises to the next publisher's layout or the next
edition's vocabulary.

So this does the part a machine is better at -- splitting 154 pages into files,
pulling the embedded outline, and working out which pages each section spans --
and writes a brief asking for the part a machine is worse at. It also pulls
the adventure's italicised boxed text into `read-aloud.json` -- the half of
an adventure already written for the player, which plain extraction flattens
into the DM's prose and loses.

## What the outline buys

It is worth pulling separately from the text because a well-made PDF has the
structure already. That module's outline has **261 entries** in exactly the
shape the schema wants: chapter, then session, then encounter, with the same
five subsections under every encounter. `draft` turns it into a scene graph
with the ids, kinds, chapters and page ranges filled in and the prose left
blank, so the hand-written half is description and judgement rather than
transcription.

A PDF with no outline gets an empty draft and a brief that says so. That is a
worse starting point and still a working one.

## None of it is ours

Everything written here lands under `modules/<id>/`, which is git-ignored.
The pages are the publisher's prose, the draft carries their section titles,
and the brief quotes neither. This module writes files; it never puts any of
it anywhere a commit could reach.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from combat_engine.db import ROOT

from . import more, pictures
from .module import DIFFICULTY, KINDS, RANKS, ROLES, ModuleError, complexity_table
from .objective import KINDS as OBJECTIVES
from .objective import POSITIONS

#: Where an imported module lives. Git-ignored.
MODULES = ROOT / "modules"

#: An encounter heading. Tolerant on purpose -- see the module docstring: the
#: module in hand misspells one of its own.
#:
#: **A miss costs the whole scene, not a hint.** `scenes_from` skips any
#: heading `kind_of` cannot name, so these patterns decide what an adventure
#: *has*. Measured across the five adventures on disk: one of them yielded
#: **zero** scenes, because it heads its rooms with a bare map code and its
#: conversations with a word this file did not know, so nothing matched.
_ENCOUNTER = re.compile(r"^enc\w*t\w*r\s+([\w-]+)", re.I)
_CHALLENGE = re.compile(r"^skill\s+challenge\b", re.I)
_SESSION = re.compile(r"^session\s+(\d+)", re.I)
_CHAPTER = re.compile(r"^chapter\s+(\w+)", re.I)
_REST = re.compile(r"^rest(ing)?\b", re.I)
#: A numbered conversation between the dungeons. Two of the five adventures
#: spell the number as a word and one as a digit, so neither `\d` nor a
#: single `\w+` would take both -- hence no capture at all.
_INTERLUDE = re.compile(r"^interlude\b", re.I)
#: A room headed by its map label rather than by the word "encounter":
#: optionally "area", then a short code, then a colon.
#:
#: **The colon is required.** Without it the same pattern takes any prose
#: heading starting with the word "area", of which these adventures have
#: several -- and a reference section becoming a scene is the fault the
#: unclassified list below exists to avoid.
_AREA = re.compile(r"^(?:area\s+)?[a-z]{0,2}\d+\s*:", re.I)
#: **The same words can head a container instead of a room**, and a
#: parenthesised code range is what tells them apart: a heading ending
#: `(<code>-<code>)` introduces a group whose members each carry their own
#: heading further down, so taking it as a scene fields the same rooms
#: twice -- once as a group with no stat block and once properly. Checked
#: against the adventures rather than assumed: in all four such headings
#: every member is separately headed as an encounter.
#: The dash class carries an en dash as an escape, because a PDF outline
#: sets a range with one and `ruff` refuses the literal character.
_GROUPED = re.compile("\\(\\s*[a-z]?\\d+\\s*[-\u2013]\\s*[a-z]?\\d+\\s*\\)\\s*$", re.I)
#: The first scene and the last, spelled as prose rather than numbered.
#: The two prose spellings below appear in three of the five adventures and
#: are always the opening conversation -- the hook, the patron, and what the
#: party is being asked to do.
_OPENING = re.compile(
    r"^(?:opening\s+scene|starting\s+the\s+adventure|adventure\s+begins)\b",
    re.I)
_CONCLUSION = re.compile(r"^conclu(?:sion|ding)\b", re.I)

#: A map section, headed by what it maps and how many sheets it spans.
_MAP_PAGES = re.compile(r"\(\s*\d+\s+pages?\s*\)\s*$", re.I)
#: A key into an encounter's own map: a letter, digits, then a **full
#: stop**. The stop is what separates these from the colon-terminated room
#: codes that *are* scenes.
_MAP_KEY = re.compile(r"^[a-z]{1,2}\d+\.\s", re.I)


@dataclass
class Heading:
    """One outline entry: what it is called, how deep, and where it starts."""

    title: str
    depth: int
    page: int


def _slug(text: str, fallback: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    return out[:48] or fallback


def read_outline(reader: object) -> list[Heading]:
    """Flatten a PDF's embedded outline, keeping the nesting depth."""
    found: list[Heading] = []

    def walk(items: object, depth: int) -> None:
        for item in items:
            if isinstance(item, list):
                walk(item, depth + 1)
                continue
            title = str(item.get("/Title", "")).strip()
            try:
                page = int(reader.get_destination_page_number(item))
            except Exception:
                page = -1
            if title:
                found.append(Heading(title=title, depth=depth, page=page))

    try:
        walk(reader.outline, 0)
    except Exception:
        return []
    return found


#: Headings that are **certainly not scenes**, so an unclassified list is
#: short enough to act on. Front matter, back matter, reference sections, and
#: the sub-headings an adventure puts *inside* an encounter.
#:
#: **The sub-headings are the load-bearing half.** One adventure repeats the
#: same seven DM-facing section labels under every single encounter -- 102
#: outline entries for 13 scenes. They are skipped today only because no
#: pattern happens to match them, which is luck rather than a decision.
#:
#: Matched on the **whole** stripped title, lowercased, so the bare plural
#: is caught here and "map of <somewhere>" by the prefix list below it.
#: **Every multi-word entry here was checked against the adventures' own
#: extracted pages**, because this is a tracked file and a run of words
#: lifted from a book Camille owns is what `leaks.py --modules` exists to
#: catch. 15 of 26 candidate phrases appeared in some page. Six were dropped
#: for appearing in **one** adventure only -- that is the signal for a
#: particular book's own structure, and the only cost of omitting them is a
#: longer advisory list.
#:
#: Nine are kept. Six appear in three or more of the six adventures, which
#: is the evidence that they are the edition's section vocabulary. **Three
#: appear in only two and are kept anyway**, as a judgement rather than a
#: measurement: they are instructional ("how to use", "new monsters") or
#: they are functional matcher data rather than advisory -- the opening
#: heading is what classifies two adventures' first conversation, and
#: dropping it to satisfy a phrase count would lose a scene to protect a
#: section label.
#:
#: **And that gate cannot currently see four of the five.** It globs
#: `modules/*/module.json`, so an imported-but-unconverted adventure is
#: invisible to it however much of its prose is on disk. The check above was
#: therefore done by hand against `pages/*.txt`.
_NOT_A_SCENE = frozenset({
    "introduction", "overview", "credits", "quick rules", "magic items",
    "new monsters", "setting pictures", "maps", "backgrounds",
    "factions and npcs", "plot themes and hooks", "adventure synopsis",
    "encounters", "setup", "tactics", "development",
    "features of the area", "terrain features", "points of interest",
})

#: Prefixes that make a heading reference material whatever follows them.
_NOT_A_SCENE_PREFIX = (
    "map of", "printable map", "adventure book", "how to use",
    "dm's quick-start", "roleplaying ",
)


def kind_of(title: str) -> str:
    """The scene kind a heading suggests. `""` when it suggests none.

    **Order matters in one place**: `_GROUPED` is tested before `_AREA`,
    because a container heading matches both and only the container test
    distinguishes them.
    """
    bare = title.strip()
    if _CHALLENGE.search(title):
        return "skill_challenge"
    if _ENCOUNTER.match(bare):
        return "combat"
    if _REST.match(bare):
        return "rest"
    if _SESSION.match(bare) or _CHAPTER.match(bare) or _INTERLUDE.match(bare):
        return "roleplay"
    if _OPENING.match(bare) or _CONCLUSION.match(bare):
        return "roleplay"
    if _GROUPED.search(bare):
        return ""
    if _AREA.match(bare):
        return "combat"
    return ""


def not_a_scene(title: str, page: int = 1) -> bool:
    """Is this heading certainly reference material rather than a scene?

    Only ever used to keep `_unclassified` actionable. **A false positive
    here loses a scene silently**, which is the fault this whole list exists
    to stop, so it is a closed set, a short prefix list and three shapes --
    never a heuristic about prose.

    `page <= 0` is the cover: four of the five adventures head page zero
    with their own title, and one heads it twice -- the second time with the
    source filename. A cover is never a scene and no scene is ever on page
    zero, so this costs nothing.
    """
    return bool(why_not_a_scene(title, page))


def why_not_a_scene(title: str, page: int = 1) -> str:
    """Which rule skips this heading, or `""` if none does. `#1810`.

    **The reason, not just the verdict**, because a heading this is
    confident about is dropped and nothing used to record it -- so the only
    inventory of skipped material, `_unclassified`, excluded the 177
    headings the code was *most* sure of, every map among them. Camille,
    reviewing a flowchart of ingest:

    > *"If the code cannot tell what kind of scene a heading names it skips
    > it. This is a problem. We should diagnose what kind of material is
    > being skipped."*

    A verdict cannot be diagnosed and a rule name can, so `draft` records
    this against every drop and the question becomes a count.

    **`not_a_scene` is this function**, rather than a second copy of the
    same five tests. Two predicates over one closed set is how they come to
    disagree, and `scripts/CLAUDE.md` has the general form of that rule.
    """
    bare = title.strip().lower()
    if page <= 0:
        return "cover"
    if bare in _NOT_A_SCENE:
        return "known-reference"
    if _MAP_PAGES.search(bare) or _MAP_KEY.match(bare):
        return "map"
    # A container heading. Its members each carry their own heading further
    # down, so it is known reference rather than an open question.
    if _GROUPED.search(bare):
        return "container"
    if any(bare.startswith(p) for p in _NOT_A_SCENE_PREFIX):
        return "prefix"
    return ""


#: Shortest italic block worth calling read-aloud.
#:
#: An adventure sets three different things in italics and only one of them
#: is boxed text: the running head on every page, a power's one-line flavour
#: in a stat block -- a single sentence of scene-setting, printed above the
#: mechanics -- and the thing we want. Length separates them cleanly: the
#: real boxed text on the module in hand runs 400-2,800 characters and the
#: impostors run 20-65.
#:
#: **This note used to quote one of those flavour lines verbatim** to show
#: what gets rejected, which put a printed line in a tracked file --
#: `24989a8`, and `leaks.py --modules` is what finally saw it, since the
#: compendium-name passes had nothing to match it against. Described rather
#: than quoted; the length argument is the part that mattered. #917.
READ_ALOUD = 150


#: An x gap wider than this starts a new column.
#:
#: The module in hand sets boxed text in two columns whose line starts sit at
#: x=53.9 and x=316.4 -- a gutter of 262 -- and every other gap on the page
#: is a word space. Anything in the low hundreds separates the two cleanly.
GUTTER = 120


#: Trademark and copyright marks, and how many make a block the publisher's
#: own voice rather than the adventure's.
#:
#: Two. A credits line carries a mark per product named and the module in
#: hand prints three in 153 characters; the adventure's prose carries none in
#: 2,800. **This deliberately matches on the marks and not on the products
#: they follow**, because the products are names and a name must not enter a
#: tracked file -- the root `CLAUDE.md` rule applies to a filter pattern as
#: much as to a column.
CREDIT_MARKS = re.compile(r"[™®©]")
CREDIT_MARKS_MIN = 2


#: A page that grants permission to photocopy itself is a handout.
#:
#: The phrase is boilerplate rather than a name, which is what makes it
#: usable here. It marks the pre-generated character sheets and the rules
#: primer at the back of the module in hand -- pages 124, 125 and 131 --
#: whose italics are long enough to pass `READ_ALOUD` and are not prose.
HANDOUT = re.compile(r"permission is granted to photocopy", re.I)


def read_aloud(page: object) -> list[str]:
    """The italicised boxed text on one page: what the DM reads out.

    **This is the half of an adventure written for the player**, and nothing
    was pulling it. `extract` wrote `page.extract_text()`, which flattens
    every font to one plain string, so the one passage on the page that is
    already player-facing arrived indistinguishable from the DM's prose
    around it. Chapter 1 was then authored by paraphrasing the DM's text --
    both worse writing and the wrong voice, when the adventure had written
    the right words and the only signal saying so was being discarded.

    Three things have to be undone to read it back, and each was found by
    getting the output wrong:

    * **Every line is drawn twice**, at the same baseline and the same
      offset, so a naive join gives "Redolent with the smell of swamp,
      Redolent with the smell of swamp". Keying by `(y, x)` collapses the
      duplicate onto itself.
    * **Two columns interleave.** Sorting a row's runs by x alone reads
      straight across the gutter and produces a sentence from one column
      spliced into a sentence from the other -- which looked like prose and
      was gibberish. Columns are separated first, by `GUTTER`.
    * **Runs arrive in draw order.** Baseline descending, then x.

    Blocks split where the baseline jumps more than a line's height, so two
    boxes in one column stay apart.

    ## Two things that are italic and are not the adventure

    `READ_ALOUD` was the only filter and it is a length proxy, so two kinds
    of long italic block came through. **Neither is the one #909 was filed
    about** -- that issue says a stat block's power flavour concatenates
    into something long enough to pass, and a probe over the 80 blocks in
    hand found no such block at all. What it found instead:

    * **a credits line**, 153 characters, *identical on three pages*, naming
      the publisher's products. `CREDIT_MARKS`.
    * **the pre-generated character sheets and the rules primer** at the
      back, which are hundreds of characters of italic explaining what an
      ability score is. `HANDOUT`, which drops the whole page.

    Dropping a whole page is the bigger hammer and it is the right one: a
    page offering itself for photocopying is a form, and a form has no boxed
    text on it. The cost if a publisher ever puts a player's letter on such
    a page is that the letter is lost, which is recoverable by hand; the
    cost of keeping these is that they reach an authoring brief as the
    adventure's own words, which is not.

    Repetition looked like the cleaner signal and **is wrong**: three blocks
    repeat across pages here and one of them is a real item description,
    printed twice because the item appears twice.
    """
    runs: list[tuple[float, float, str]] = []

    def visit(text: str, _cm: object, tm: list, font: dict, _size: object) -> None:
        if not font or "Italic" not in str(font.get("/BaseFont", "")):
            return
        if text.strip():
            runs.append((round(tm[5], 1), round(tm[4], 1), text))

    page.extract_text(visitor_text=visit)
    if not runs:
        return []

    # Column bands: sorted x starts, cut wherever the gap is a gutter.
    xs = sorted({x for _, x, _ in runs})
    edges = [xs[0]]
    for near, far in pairwise(xs):
        if far - near > GUTTER:
            edges.append(far)

    def column(x: float) -> int:
        return max(i for i, edge in enumerate(edges) if x >= edge)

    cells: dict[tuple[int, float], dict[float, str]] = {}
    for y, x, text in runs:
        cells.setdefault((column(x), y), {})[x] = text

    out: list[str] = []
    for col in range(len(edges)):
        lines = [
            (y, "".join(cells[(col, y)][x] for x in sorted(cells[(col, y)])).strip())
            for (c, y) in sorted(cells, key=lambda k: -k[1]) if c == col
        ]
        block: list[tuple[float, str]] = []
        last: float | None = None
        for y, line in lines:
            if last is not None and abs(last - y) > 20 and block:
                out.append(_paragraphs(block))
                block = []
            block.append((y, line))
            last = y
        if block:
            out.append(_paragraphs(block))
    # The handout test reads every block, not only the long ones: the
    # permission line is one short sentence and is the thing that identifies
    # the page, so filtering by length first would throw away the evidence.
    if any(HANDOUT.search(b) for b in out):
        return []
    return [
        _mend(b) for b in out
        if len(b) >= READ_ALOUD
        and len(CREDIT_MARKS.findall(b)) < CREDIT_MARKS_MIN
    ]


#: A line this much shorter than the column's measure may end a paragraph.
SHORT = 0.85


def _paragraphs(block: list[tuple[float, str]]) -> str:
    """Put the paragraph breaks back, from where the lines run short.

    **The box is set justified with no indent** -- every line in it starts at
    the same x -- so the only thing left saying where a paragraph ended is
    that its last line does not reach the measure. Without this the opening
    read-aloud arrives as one 986-character wall, which is legible on a page
    and is not legible in a terminal.

    Length alone is not enough and says so twice on the first page tried.
    One line describing a character runs 50 characters against a 65
    measure and **begins** a paragraph; another opening a list of tasks
    does the same. Both are short because the font is
    proportional and character count is a poor proxy for width.

    What separates them is punctuation: a line that *ends* a paragraph ends a
    sentence. Short **and** closing is right on all nine real breaks on that
    page and rejects both impostors.
    """
    widest = max(len(line) for _, line in block)
    paras: list[list[str]] = [[]]
    for _, line in block:
        paras[-1].append(line)
        short = len(line) < widest * SHORT
        if short and line.rstrip().endswith((".", "?", "!", "\u201d", '"')):
            paras.append([])
    return "\n\n".join(
        " ".join(" ".join(p).split()) for p in paras if any(p)
    )


def _mend(text: str) -> str:
    """Undo what the typesetter did to words, as far as is safe.

    **Only the unambiguous half.** A hyphen with a space after it inside a
    word is always a line break -- "apart- ment", "vis- ible", "scoun-
    drels" -- because a real hyphenated compound has no space, so joining is
    safe and there is no English word it damages.

    **The `fl` ligature is left alone, deliberately.** It comes out as two
    characters with a space between them -- "f loor", "half ling", "f lash"
    -- and the obvious rule, join "f l" into "fl", also turns "of large"
    into "oflarge" and "if left" into "ifleft". There is no way to tell the
    two apart from the text alone, and silently corrupting a correct phrase
    to fix a broken one is the worse trade. The author sees it and fixes it
    by hand; `BRIEF.md` says to look for it.
    """
    return re.sub(r"(\w)- (\w)", r"\1\2", text)


def extract(pdf: Path, into: Path) -> tuple[int, list[Heading]]:
    """Split a PDF into per-page text files and pull its outline.

    Returns the page count and the outline. Raises `SystemExit` with the
    install line when `pypdf` is absent, because that is a setup problem and
    not a bug.
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        raise SystemExit(
            "reading a PDF needs pypdf, which is an optional dependency.\n"
            "Run: uv sync --extra modules\n"
            "Or convert the adventure to .txt or .md yourself and pass that "
            "instead -- the rest of the import does not care which it was."
        ) from None

    reader = PdfReader(str(pdf))
    pages = into / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    boxed: dict[str, list[str]] = {}
    texts = [page.extract_text() or "" for page in reader.pages]
    if again := pictures.reread(pdf, texts):
        print(f"{pdf.name} is a scan with poor text: its pages were read again")
    elif pictures.needed(texts):
        print(f"{pdf.name} is a scan with poor text, and nothing here can read it better")
    for i, page in enumerate(reader.pages):
        (pages / f"{i:04d}.txt").write_text((again or texts)[i])
        found = pictures.boxed(again[i]) if again else read_aloud(page)
        if found:
            boxed[str(i)] = found
    (into / "read-aloud.json").write_text(
        json.dumps(boxed, indent=2, ensure_ascii=False) + "\n")
    outline = read_outline(reader)
    (into / "outline.json").write_text(
        json.dumps(
            [{"title": h.title, "depth": h.depth, "page": h.page} for h in outline],
            indent=2,
        )
        + "\n"
    )
    return len(reader.pages), outline


#: Where a page starts in a book that was scanned to text.
_PAGE_MARK = re.compile(r"^<!--\s*page\s+(\d+)\s*-->\s*$", re.M)

#: A markdown heading in one.
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.M)


def extract_text(source: Path, into: Path) -> tuple[int, list[Heading]]:
    """The same, for a book that is already text.

    Split on `<!-- page N -->`, and the headings are the markdown's own, with
    `#` as depth 0 so a depth means what a PDF outline's does. What comes
    before the first marker is page 0. A file with no markers is one page.
    """
    pages = into / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    text = source.read_text(errors="replace")
    marks = list(_PAGE_MARK.finditer(text))
    ends = [m.start() for m in marks[1:]] + [len(text)]
    spans = [(int(m.group(1)), text[m.end():end])
             for m, end in zip(marks, ends, strict=False)]
    head = text[:marks[0].start()] if marks else text
    if head.strip() or not spans:
        spans.insert(0, (0, head))
    outline = []
    for n, body in spans:
        (pages / f"{n:04d}.txt").write_text(body)
        outline += [Heading(title=m.group(2), depth=len(m.group(1)) - 1, page=n)
                    for m in _HEADING.finditer(body)]
    (into / "outline.json").write_text(json.dumps(
        [{"title": h.title, "depth": h.depth, "page": h.page}
         for h in outline], indent=2, ensure_ascii=False) + "\n")
    return len(spans), outline


#: A heading that introduces a recurring person, and the word it uses.
#: `Module.cast` holds `wants`, `voice` and `looks` for somebody who appears
#: in more than one scene, and an adventure introduces them under a heading
#: of this shape. #1810, step 2.
_ROLEPLAYING = re.compile(r"^roleplay(?:ing)?\s+(.+)$", re.I)

#: Words that follow "Roleplaying" and are **not** a person's name.
#: Measured over every such heading in every adventure: 9 of them, and 4
#: are these -- *"the Scene"* three times and a bare *"Roleplaying"* once.
#: A naive prefix strip would file "the Scene" as a cast member.
_NOT_A_PERSON = re.compile(r"^(the\s+)?(scene|encounter|fight|battle|"
                           r"room|area|monsters?|creatures?|npcs?)$", re.I)


#: A heading whose section is background prose rather than a scene --
#: what a chapter opens with, and what `graph.py` ingests facts from.
#: `#1810` step 2: *"a synopsis or introduction heading goes to the graph
#: lane as page ranges worth ingesting"*.
_BACKGROUND = re.compile(r"^(synopsis|introduction|adventure background|"
                         r"background|overview|the story so far)\b", re.I)


def _background_pages(entries: list[dict]) -> list[dict]:
    """Page ranges whose prose is background, for the graph lane. `#1810`.

    **Ranges, not text.** `scripts/ingest.py` reads pages and grounds every
    fact it stores against them, so what it needs from `draft` is *which
    pages are worth reading*, and nothing else -- routing prose through
    here would hand the graph an ungrounded copy of what it is about to
    read for itself.

    Measured over the corpus: 10 such headings, and one adventure carries
    **five `Introduction` sections**, one per chapter, each a single page.
    So this is per-chapter background rather than a single front-matter
    block, which is why it is a list of ranges and not one range.

    The owner comes along for the same reason it does on every other
    ledger entry: a chapter's introduction read against the chapter it
    opens is worth more than one read alone.
    """
    out: list[dict] = []
    for entry in entries:
        if not _BACKGROUND.match((entry.get("title") or "").strip()):
            continue
        if not entry.get("pages"):
            continue
        out.append({
            "title": (entry.get("title") or "").strip(),
            "pages": entry["pages"],
            "under": list(entry.get("under", ())),
        })
    return out


def _cast_hints(entries: list[dict]) -> list[dict]:
    """Headings that introduce a recurring person, for `Module.cast`.

    **A hint, not a cast entry.** `draft` leaves every judgement blank and
    `wants`, `voice` and `looks` are judgements; what it can say is *this
    heading introduces somebody, here is the page and the scene it sits
    under*. The converter writes the person.

    **The remainder has to look like a name**, which is the whole content
    of this function. Measured over every `Roleplaying ...` heading on
    disk:

    ```
    names a person   5   e.g. two given names, one surname
    names no person  4   "the Scene" x3, a bare "Roleplaying" x1
    ```

    So a prefix strip alone files *"the Scene"* as a cast member on 3 of 9.
    The test is a capitalised remainder that is not one of the generic
    words above -- and **not** the mid-sentence proper-noun test, which
    `#1843` measured as losing a real name on page text because OCR breaks
    lines constantly. A heading is short and intact, so plain
    capitalisation is the right test here and would not be on a page.
    """
    out: list[dict] = []
    for entry in entries:
        found = _ROLEPLAYING.match((entry.get("title") or "").strip())
        if not found:
            continue
        who = found.group(1).strip()
        if _NOT_A_PERSON.match(who) or not who[:1].isupper():
            continue
        out.append({
            "who": who,
            "pages": entry.get("pages", ""),
            "under": list(entry.get("under", ())),
        })
    return out


def _merged(entries: list[dict]) -> dict[str, dict]:
    """One entry per title, with every owner kept. See `_under`."""
    out: dict[str, dict] = {}
    for entry in entries:
        seen = out.setdefault(entry["title"], dict(entry))
        if seen is not entry:
            owners = seen.setdefault("under", [])
            for owner in entry.get("under", ()):
                if owner not in owners:
                    owners.append(owner)
    return out


def _under(entries: list[dict], scenes: list[dict]) -> int:
    """Name the scene each skipped heading sits under. Returns how many. `#1810`.

    **The attachment, which is the half of that issue that needs no text
    splitting.** Its step is *"the sub-blocks do not reach their
    encounter"*, and the hard-sounding part -- getting a sub-block's own
    prose out of a page -- is a different problem: only 20 of 108
    sub-blocks have a page range to themselves, so three paragraphs share
    one page and a range cannot separate them.

    The **owner** is not like that. Measured over every sub-block heading
    in every adventure: all 99 have a scene starting at or before them, 94
    of them a `combat` scene, and none has no scene before it at all. So
    the owner is the last scene to start on or before the entry's first
    page, and it is unambiguous.

    **This records the owner and does not fill a field.** `draft`'s own
    premise is *"every judgement left blank"*, and a `Tactics` section's
    prose is content rather than a judgement -- the hand-authored
    `Scene.tactics` fields in the converted adventures are **paraphrases
    with printed names replaced by descriptions**, which is a converter's
    work and not a splitter's. What a converter needs from here is which
    encounter to read it against, which is this.
    """
    starts: list[tuple[int, str]] = []
    for scene in scenes:
        lo, _, _hi = str(scene.get("_pages", "")).partition("-")
        try:
            starts.append((int(lo), str(scene.get("id", ""))))
        except ValueError:
            continue
    starts.sort()
    named = 0
    for entry in entries:
        lo, _, _hi = str(entry.get("pages", "")).partition("-")
        try:
            page = int(lo)
        except ValueError:
            continue
        before = [sid for start, sid in starts if start <= page]
        if not before:
            continue
        # **A list, always, because `_unclassified` is deduplicated by
        # title.** One `Setup` entry stands for 31 of them under 31
        # different encounters, so a single owner on it would name one
        # arbitrarily -- the last writer into the dict comprehension. A
        # list cannot mislead, and on `_reference`, which is not
        # deduplicated, it is simply a list of one.
        owners = entry.setdefault("under", [])
        if before[-1] not in owners:
            owners.append(before[-1])
        named += 1
    return named


def _unsummarise(
    scenes: list[dict],
) -> tuple[list[dict], list[dict | str]]:
    """Drop the scenes an adventure's summary section invents.

    An adventure opens by listing every session by name, and the heading
    walk makes a scene out of each of those as well as out of the real
    section later in the book. On the module in hand that was **10 of 65**
    -- and the cost is not tidiness: a converter can fill in the summary
    copy, whose `_pages` points at a one-page overview with none of the
    detail, and the result **validates and plays**, just thinly. The
    phantom also sits in the middle of the graph, so the party walks
    through a scene that is a table of contents.

    **For a duplicated title, the later copy is the real one.** Checked
    against the module before being relied on: the first copies start on
    pages 8, 9 and 34, and every scene starting on 8 or 9 is a duplicate,
    as are 4 of the 6 on 34 -- those are the summary pages. Two signals I
    tried first do not work. Width does not: `session-2` has both copies
    one page wide. Nor does "the wider one is real": one pair runs (34,35)
    then (36,36), with the *summary* copy wider.

    A real adventure that revisits a location under the same heading would
    lose the first visit here. That is why the names are returned rather
    than discarded -- `BRIEF.md` prints them, and restoring one is an edit
    to the draft. A silently shorter list reads as "the adventure has 55
    scenes", which is a different claim from "we removed 10 we believe are
    duplicates".
    """
    seen: dict[str, int] = {}
    for i, scene in enumerate(scenes):
        seen[scene["id"]] = i
    kept = [s for i, s in enumerate(scenes) if seen[s["id"]] == i]
    # **Names deduplicated, count NOT.** The names are a set because a
    # title repeated three times is one thing to look at; the *number* of
    # scenes removed is a different claim and was being collapsed into it.
    # Measured on the module in hand: 21 scenes dropped, reported as 12
    # names. The caller is told both now. #1811.
    gone = [s for i, s in enumerate(scenes) if seen[s["id"]] != i]
    # **With its page range, like the other two ledgers.** This returned
    # bare titles, and `#1810`'s own argument for `_unclassified` applies
    # here word for word: *"a title alone does not say where to read, and
    # the range is the half that makes the list actionable"*. Measured
    # before the fix: `_unclassified` 53 entries and `_reference` 74, every
    # one carrying `pages`, against `_dropped` 13 entries carrying none --
    # so the one ledger a converter cannot act on was the phantom half.
    #
    # **The count is still reported separately**, and still not collapsed
    # into the titles: a title repeated three times is one thing to look at
    # and three scenes removed is a different claim. #1811.
    titles = sorted({s["name"] for s in gone})
    dropped: list[dict | str] = [
        {"title": s["name"], "pages": s.get("_pages", "")} for s in gone
    ]
    if len(gone) != len(titles):
        dropped = [f"_{len(gone)} scene(s) under {len(titles)} title(s)",
                   *dropped]
    return kept, dropped


def _subtree(outline: list[Heading], j: int) -> list[Heading]:
    """`outline[j]` and everything nested under it."""
    base = outline[j].depth
    out = [outline[j]]
    for h in outline[j + 1:]:
        if h.depth <= base:
            break
        out.append(h)
    return out


def holds_a_scene(outline: list[Heading], j: int) -> bool:
    """Does this heading, or anything under it, suggest a scene kind?

    **This is what tells a child SECTION from a child SCENE**, and the
    distinction is the whole of why `bounded_by` cannot simply stop at the
    next heading of any depth.

    Two real shapes, both in `modules/`:

    * an `Encounters` child, itself matching nothing, holding a run of
      keyed encounter headings. It **must** bound its parent, or the
      parent interlude runs to the next interlude and swallows eleven
      fights -- measured at 27, 24 and 14 pages on one adventure.
    * a leaf label inside an encounter -- tactics, features, treasure --
      which must **not** bound it. `_NOT_A_SCENE`'s note records an
      adventure repeating seven of these under every encounter, 102
      outline entries for 13 scenes, and several sit on the spread's
      second page. Letting those bound would cut every encounter to its
      first page and lose the half that carries the monsters.

    So the question asked of a child is not what it is called but whether
    there are scenes inside it. No title is matched for its own sake.
    """
    return any(kind_of(h.title) for h in _subtree(outline, j))


def bounded_by(outline: list[Heading], i: int, total_pages: int) -> int:
    """The page a scene starting at `outline[i]` ends before.

    **The next heading at the SAME OR SHALLOWER depth**, which is document
    structure and nothing else -- no title is matched, so nothing here can
    rot when an adventure words its sections differently.

    The first version asked for the next heading `kind_of` recognised, and
    that is the bug `#1800` is filed on: a heading the matcher does not
    know **bounds nothing**, so its pages are annexed by the scene in front
    of it rather than going missing. Measured on five of six modules, 207
    pages, the worst cases being

        48 pages   one combat scene
        31 pages   one roleplay scene, in the hand-converted module
        29 pages   one combat scene
        26 pages   one combat scene holding its adventure's whole social
                   hub, which produced no scene of its own

    and **page coverage read 94%** throughout, because the pages were
    accounted for by the scene that ate them. The adventures are not named
    here -- a module id is the user's own directory name and one of them
    partially matches two printed refs, which `leaks.py` catches.

    Depth rather than *any* next heading, because a sub-heading nested
    inside an encounter must not truncate it: `_NOT_A_SCENE`'s own note
    records an adventure repeating seven DM-facing labels under every
    encounter, 102 outline entries for 13 scenes. Those are deeper, so they
    do not bound. A sibling section is at the same depth, so it does.

    A heading with no resolvable page is `-1` from `read_outline` and is
    skipped rather than treated as page zero -- it would otherwise bound
    every scene in the book at its own start.
    """
    here = outline[i]
    return next(
        (h.page for j, h in enumerate(outline[i + 1:], i + 1)
         if h.page > here.page
         and (h.depth <= here.depth or holds_a_scene(outline, j))),
        total_pages,
    )


def draft(module_id: str, outline: list[Heading], total_pages: int) -> dict:
    """A scene graph from the outline, with every judgement left blank.

    Only headings that suggest a kind become scenes; the rest become the
    `pages` hint on whichever scene they fall under, which is what tells the
    reader where to look. Scenes are chained in document order, because that
    is the order a published adventure is written in and a converter correcting
    one edge is doing less work than one drawing the whole graph.
    """
    scenes: list[dict] = []
    unclassified: list[dict] = []
    #: Headings a rule RECOGNISED as reference, with which rule. Distinct
    #: from `unclassified`, which is the ones nothing could classify --
    #: `write_brief`'s `skipped` argument means that list, not this one.
    #: `#1810`.
    reference: list[dict] = []
    chapter = ""
    for i, head in enumerate(outline):
        if _CHAPTER.match(head.title.strip()):
            chapter = head.title.strip()
        kind = kind_of(head.title)
        if not kind:
            # **Named rather than silently absent**, for `_unsummarise`'s own
            # reason: a shorter list reads as "the adventure has N scenes",
            # which is a different claim from "N headings were not
            # recognised". Several of these genuinely are scenes -- a
            # conversation headed as prose rather than as `Session 2` -- and
            # no heading pattern can tell those from a reference section, so
            # the converter is handed the list instead of being guessed for.
            #
            # **With its page range**, which the first version left out and
            # which is the half that makes the list actionable: a title
            # alone does not say where to read, and `#1800` is a quarter of
            # an adventure sitting behind five of these. The range is
            # computed exactly as a scene's would be, so what the converter
            # is pointed at is what a scene here would have covered.
            over = bounded_by(outline, i, total_pages)
            where = f"{head.page}-{max(over - 1, head.page)}"
            why = why_not_a_scene(head.title, head.page)
            if not why:
                unclassified.append({
                    "title": head.title.strip(),
                    "pages": where,
                })
            else:
                # **Recorded, not dropped.** `_unclassified` keeps its
                # actionable filter -- a converter's to-do list should not
                # carry 177 maps -- and this is the inventory, which did not
                # exist. Routing any of it anywhere needs a record of it
                # first, which is `#1810`'s actual finding.
                reference.append({
                    "title": head.title.strip(),
                    "pages": where,
                    "rule": why,
                })
            continue
        ends = bounded_by(outline, i, total_pages)
        scene: dict = {
            "id": _slug(head.title, f"scene-{len(scenes)}"),
            "kind": kind,
            "name": head.title.strip(),
            "chapter": chapter,
            "sets": "",
            "brief": "",
            "_pages": f"{head.page}-{max(ends - 1, head.page)}",
            "exits": [],
        }
        if kind == "combat":
            scene |= {"difficulty": "standard", "terrain": [], "foes": [], "tactics": ""}
        elif kind == "skill_challenge":
            scene |= {
                "complexity": 1, "level": 0,
                "primary": [], "secondary": [], "secondary_grants": "bonus",
                "on_success": "", "on_failure": "",
            }
        elif kind == "rest":
            scene |= {"extended": False}
        scenes.append(scene)

    scenes, phantom = _unsummarise(scenes)
    # **After the fold, so an entry never points at a phantom.** Naming the
    # owner before `_unsummarise` would attach sub-blocks to the summary
    # copy of a scene, which is the one being removed. #1810.
    _under(unclassified, scenes)
    _under(reference, scenes)

    for a, b in itertools.pairwise(scenes):
        a["exits"] = [b["id"]]

    return {
        "id": module_id,
        "_dropped": phantom,
        # **Deduplicated for the reader, counted for the record.** 165
        # occurrences collapsed to 103 titles with nothing saying so, which
        # understates what the converter has to look at. #1811.
        # **Owners merged across the collapse, not dropped.** The dict
        # comprehension keeps the last entry per title, so without this a
        # `Setup` standing for 31 sections would carry one owner -- the
        # 31st. #1810.
        "_unclassified": sorted(
            _merged(unclassified).values(), key=lambda u: u["title"]),
        "_unclassified_seen": len(unclassified),
        # **Who the adventure introduces, with the page and the scene.**
        # `#1810` step 2's third destination. A hint and not a cast entry:
        # `wants`, `voice` and `looks` are judgements and `draft` leaves
        # those blank, so this says *somebody is introduced here* and the
        # converter writes the person.
        "_cast_hints": _cast_hints(reference + unclassified),
        # **Pages the graph lane should read, not prose.** `#1810` step
        # 2's second destination. `ingest.py` grounds every fact against
        # the page, so handing it text would be an ungrounded copy of what
        # it is about to read itself.
        "_background": _background_pages(reference + unclassified),
        # **Every heading a rule skipped, with the rule.** The inventory
        # `#1810` found missing: 177 headings over six adventures were
        # dropped with no record, every map among them, so nothing could be
        # routed anywhere because nothing knew what had been set aside.
        "_reference": sorted(reference, key=lambda r: (r["rule"], r["title"])),
        "edition": "",
        "party_level": 1,
        "party_size": 5,
        "start": scenes[0]["id"] if scenes else "",
        "flags": {},
        "scenes": scenes,
    }


BRIEF = """# Converting `{module_id}`

`{pages}` pages of text are in `pages/`, one file per page. The PDF's own
outline is in `outline.json`. A skeleton with the ids, kinds and page ranges
already filled in is in `module.draft.json` -- **{scenes} scenes** found.
{dropped}

Your job is to turn the draft into `module.json`. Read the pages a scene
covers (its `_pages` hint) and fill in what a machine could not.

Then: `uv run scripts/play.py --validate modules/{module_id}/module.json`

It reports every problem at once and prints the whole of any closed
vocabulary you miss, so you should not need this file to look a word up.

**`MORE.md` has the rarer things**, one short example each: quests, traps, dangers
in the room, doors, foes who run, a warning from an earlier fight, shops. Look
there before you leave a thing the page says in `brief`.

## What to fill in

**Every scene** -- two descriptions, and getting them the wrong way round is
the most expensive mistake available in this file.

* `sets` is **what a character sees and hears on arriving there, and how the
  party comes to be there.** This is the one that gets printed and the one the
  party's own companions are given. What somebody there tells them is not in it:
  that goes in the person's `knows`, one line for each thing, and comes out in
  the talk. If the page has a road, a door or a fight before the talk, that is
  its own scene and comes first.

  **Look in `read-aloud.json` before writing a word of it.** An adventure
  sets its player-facing boxed text in italics, and the import pulls every
  such block out, keyed by page -- so for most scenes the right `sets` is
  already written, by the people who wrote the adventure, in the voice it
  is meant to be read in. Match it to the scene by `_pages`. On the module
  in hand that covered **11 of 15** scenes in the first chapter.

  The first pass at this file did not have that, and chapter 1 was authored
  by paraphrasing the DM's prose instead: worse writing, wrong voice, and
  one brief that spanned a whole session so the party discussed a cave they
  had not reached. Paraphrase only where there is no box.

  Two things to fix by hand when you copy a block. The `fl` ligature comes
  out split -- "f loor", "half ling", "f lash" -- and is left that way on
  purpose, because the rule that joins it also turns "of large" into
  "oflarge". And a page with two boxes gives you two blocks: check you took
  the right one.
* `brief` is **what the DM needs to run it**, which is usually the page as
  written: who is lying, what they actually want, what is waiting in the
  next room.

A page of an adventure is written for the DM, so copying it into `brief`
alone is the natural thing to do -- and then `sets` falls back to it and the
scene opens by printing the plot. That is not hypothetical: the first chapter
of the first module converted here began by announcing that its friendly
patron served a dark god and meant to set two enemies on each other, before
anybody had spoken a line. Write both, every time.

`name` is already set from the heading; fix it if the heading was a label
rather than a title. Correct `exits`: the draft chains scenes in document
order, which is right for a linear adventure and wrong wherever the adventure
branches.

**Describe every recurring character with `looks`.** Scene text does not
travel: the adventure described one NPC in the opening read-aloud, and three
scenes later the DM saw only that scene's prose -- somebody else's speech --
so it had nothing to go on and wrote *"Orsa nodded slightly, her eyes
downcast"*, twice, for a man the player had read described one scene
earlier. `voice` is how they speak and was never meant to carry this.

**One entry per person, even when the page serves them as a pair.** Two
servants under one `npcs` entry read naturally and then broke three things
that reason by name: the DM is offered the cast as an enum when choosing
who answers, `looks` describes one person, and any check asking "is this
name in the scene" cannot match half of a conjunction -- which reported
eight false leaks against a clean playthrough.

**One name per character, and the page's own.** A character who appears in
two scenes must carry the same `name` in both, taken from the adventure's
text. Written with role words instead -- "the friar", "the spy" -- a player
dined with a named host and then spoke to "the friar" in the very next
scene, and "the friar" was ambiguous on top, because the read-aloud gives
that title to a different character entirely.

There is **no gate for this**: an NPC's name being findable in the scene's
own prose passes for every entry in the module, since "friar" and "spy" are
in the text as role words. It is on the author to read across scenes.

**A combat scene** -- `foes` is the important part, one entry per line of
opposition:

    {{"count": 4, "name": "<what the page calls it>", "words": ["..."],
      "role": "skirmisher", "rank": "standard"}}

`name` is what does the work. If the adventure is 4e, the name almost always
resolves straight to a written creature -- measured on the module in hand,
39 of 39 did -- and nothing else in the entry is consulted. Write it exactly
as the page prints it, singular or plural, either is fine.

`words`, `role` and `rank` are the fallback for when it does not resolve, which
is every adventure from another edition. `words` are what the creature *is*:
origin, type, keywords. They are matched against the database first and used to
reflavour something of the right shape second, so write what you would tell a
player, not a mechanic.

Also set `difficulty` ({difficulty}) from how the page pitches the fight, or
`xp` if it states a number outright. `terrain` takes only: {terrain}.
`tactics` is the page's own guidance and is carried for the DM to read.

**Aquatic terrain is a rule and not a mood: the whole fight is under water**, and
everybody swims. Leave it out for a room with a pool, a stream or shallow water.

**`objective`, only when the page states a goal other than winning the
fight.** Leave it out otherwise -- most fights have none, and a scene with no
objective is judged exactly as it always was. `kind` takes only:
{objectives}.

* `diminish` -- the page says the enemy breaks or routs rather than dying to
  the last. `share` is what fraction of their numbers is left, 0 to 1.
* `defeat_foe` -- the page names a leader whose death ends it. `foes` is the
  **module's own word** for that creature, exactly as written in the `foes`
  list above, and it must be one of them.
* `survive` -- the party has to last. `rounds` is how many.
* `hold` -- the party defends somewhere. `rounds` and, if the page says which
  way the enemy comes from, `position` from: {positions}.

Add `harder` or `easier` (never both) when the page says the objective makes
the fight tougher or lets the party off lighter -- it moves the budget one
band. `says` is the page's own phrasing of the goal, printed to the player.

**`cast`, at the top of the module: the people who appear more than once.**
Each entry is `{{"name": ..., "wants": ..., "voice": ..., "looks": ...}}`.
A scene naming one of them inherits all three, so write them **once** here
rather than in every scene -- and a scene that contradicts the cast is
refused rather than quietly preferring one, which is how a recurring
character used to drift between appearances.

What stays on the scene is what depends on where you meet them: `knows`,
`hides`, `unseen` and `comes`. Somebody who appears in one scene only needs no
cast entry. `comes` is for somebody who is not there at first and joins the talk:
how they come in, as what follows their name -- *"comes down the stairs to join
them"*. Leave it out for everybody who is there from the start.

**`details`, for a roleplay scene: the sensory notes a scene can spend.**
A list of short lines -- a sound, a smell, something moving at the edge of
the room. The scene's own text says where they are and goes to the DM every
time; after the opening it draws one of these per beat, each used at most once.

So put a one-time thing in `details` rather than in `sets`: an offer
written into the scene text can be made again and again, because the text
is in every prompt. This is the book's own shape -- *"you don't need to
pile atmospheric details into your very first description [...] break them
out to add some flair to your narratives as the adventure progresses."*

**`grants`, whenever the page hands the party a thing.** Any kind of scene
may carry one -- an NPC offering a consumable in conversation, a chapter's
treasure line after a fight, something found over a night's rest. Each entry
is `{{"what": ..., "count": N}}`, where `what` is the **page's own name for
the thing** and `count` defaults to 1.

Write it even when you are unsure the item exists in the database. An entry
nothing resolves is **reported when the scene plays** rather than refused at
validation, so a stated grant is always better than a dropped one -- the
fault this exists to fix is a thing the prose handed over and nothing
recorded. Nothing can spend an item yet; this makes it visible and durable.

**`treasure`, whenever the page prints what is found.** It is
`{{"coins": 72, "finds": [...]}}`, the whole party's and not each one's, with
`coins` in gold: 10 silver is 1 and a platinum is 100. A thing to sell is
`{{"what": "a ruby", "gp": 100, "count": 3}}` with `gp` for one of them. A
magic item is `{{"what": "the page's name for it", "level": 7}}`, and when the
page lets the players pick, the level alone. Once any scene has one, the game
stops making up treasure for the others, so write every one the book prints.
An adventure from another edition gets none.

**A skill challenge** -- `complexity` {complexity_lo}-{complexity_hi}, and
`primary`/`secondary` from the skills the page lists. Only these are skills:

{skills}

**List every primary skill the page lists and do not trim them.** This is the
single thing that decides whether a challenge is playable: with two primaries
a challenge the party is ill-suited to is a cliff, and with four or five that
span a party it is a ladder. Measured on the fixture, the win rate by
complexity went from 82/17/7/5/2 percent to 100/55/37/15/7 on that change
alone.

`secondary_grants` is `bonus` and nothing else -- a secondary success is +2
to the next primary check. The `success` reading was retired: DMG2's list of
what a secondary check can do does not include counting outright, it measured
as degenerate (5 wins in 5, three of four successes coming from easy secondary
rolls), and no converted scene ever set it. `parse` refuses any other value.

**Give every skill a `what`** if you want the challenge to be *played* rather
than only rolled -- the words a player would actually type to attempt it, two
or three phrasings, exactly as a roleplay scene's affordances carry. It is the
only thing the matcher compares a declared intent against, and a skill name is
not it:

    bare skill name        3/12 declared intents matched correctly
    a written phrasing    12/12

Write all of them or none of them; a half-phrased challenge hides the rest
from the matcher and is refused. A challenge with no phrasings at all is fine
and still rolls exactly as it always did.

`on_success` and `on_failure` are scene ids. Leave both empty if the adventure
carries on regardless.

**A page that has somebody ask, listen or bargain first, and fight only if that
goes wrong, is two scenes.** The talk is a skill challenge: `on_failure` is the
fight, `exits` go past it, and `xp` is what the page prints for the encounter.
What he gives a party that wins him over is the talk's `treasure`, not the
fight's. `attack` is what the party does if it would rather fight: "draw your
swords and rush him". Leave it out where the page does not let them.

**A roleplay scene** -- this is where the adventure actually gets played, so
it needs two things the page will give you if you look for them.

`npcs` is who is there to talk to:

    {{"name": "the friar", "wants": "the party to take the job and not ask
      who benefits", "voice": "warm, generous, never hurried",
      "knows": ["the informant was taken openly, which reads as bait",
                "he will pay a healing poultice each"],
      "hides": ["he serves a snake god", "he wants the banker destroyed"]}}

`knows` is what they may say out loud. **`hides` is never shown to the model
at all** -- it is recorded so the thing stays written down and so a later
scene can move it into `knows`, not so the model can be told to keep a
secret. A small model given a secret and told not to tell it is one unlucky
sample away from telling it.

`affordances` is what a character can *try* here.

**Write `what` in the words a player would type**, not as a label and not
as a note to yourself. It is the only text the matcher sees. A scene once
ran four beats with every intent unmatched -- "go to bed", three times --
because the affordance to leave read "take the rooms and go, blind or
otherwise", and "blind or otherwise" is a distinction the DM has and the
player does not. Two or three phrasings separated by semicolons is normal.

**Check the transitions hardest.** Ending a scene is the thing most
naturally written from outside it, and in the first chapter converted here
all five were wrong that way.

The shape:

    {{"id": "read-friar", "what": "study him for signs he is hiding
      something", "skill": "insight", "band": "hard",
      "win": "he is holding something back about the banker",
      "lose": "nothing, and he notices the staring",
      "once": true, "leads_to": ""}}

This is the single most important thing you will write, and it is worth
knowing why. The model is **not** asked to decide what needs a check -- asked
to do that it got one of three right and called "ask a willing host a
question" an intimidate check. It is asked to *match* a declared intent
against this list or to "none", which it did 3 of 3 at temperature 0. So the
quality of the scene is the quality of this list.

Write one per thing the page says a character could attempt. `what` is a
sentence a reader would recognise, not a label -- the matcher compares an
intent against *that*, never against the id. `win` and `lose` are the only
facts the DM may state afterwards, so write them as facts rather than as
outcomes: "he names the two guards on the stair", not "the party learns
more". `skill` only where there is real uncertainty; a thing a character can
simply do gets no skill and still belongs in the list, because it tells the
model that doing it is a thing this scene supports.

**What losing a challenge costs goes in `cost`, and it is charged.** A page
that prices a loss by how well it went gets one entry per band, bounded by
the successes scored. A page that starts a later challenge with a failure
already against the party names that challenge:

    {{"what": "surge", "each": 2, "most": 1,
      "says": "It wants something of you, and it will take it."}}
    {{"what": "surge", "each": 1, "least": 2, "most": 3}}
    {{"what": "failure", "scene": "keep-hidden"}}
    {{"what": "success", "scene": "stone-guardian"}}

The last one asks for one more success there than usual.

The sentence is read out before they start, so write it for the players. What
they are told by how many successes they scored, win or lose, goes in
`learns`:

    {{"at": 2, "about": "the key", "says": "The key is iron."}}

`about` is the word a player would use to ask about it later, because that is
how the DM finds it again.

**A penalty that fits none of these is not charged**, so leave it in `brief`
and announce nothing.

`lore` is what a character may **already know**, rolled for when the scene
opens. Nobody declares it; everyone rolls their own check and whoever passes
learns it -- the player hears it directly, a companion tells them.

    {{"fact": "the bridge here collapsed two winters ago",
      "skill": "history", "dc": 15}}

A **combat** scene takes no `lore`. What its page lets a sharp-eyed character
see or hear before the fight goes in `notices`, in the page's own words:

    {{"skill": "perception", "dc": 15,
      "says": "Something scrapes along the far side of the door.",
      "about": "the door"}}

`about` is the word a player would ask with later. Leave it out when the line
matters only to this fight.

What the party finds when the fight is over -- a letter on a body, a map in a
chest, a mark on a wall -- goes in `finds`, in the page's own words. **Never
leave one out**: this is where a book tells the players who is behind it all.

    {{"says": "A letter, sealed in green wax. It orders the bridge burned.",
      "about": "the letter"}}

Add `"skill"` and `"dc"` only when the page makes somebody search for it.

A page that says who is caught off guard when the other side springs out gets
an `ambush`, with the page's number:

    {{"dc": 12, "passive": true}}
    {{"dc": 20, "warns": true}}

`passive` when the page compares a passive score and nobody rolls. `warns`
when one character who notices is enough for all of them. `turns` when
noticing gives the party the free round instead, and `safe` beside it when
missing it costs nothing. `unless` names a flag that calls the ambush off, and
an affordance puts one up with `"flag": "forewarned"`; declare it in the
module's `flags`. A page that says
the opposition **might** surprise them, with no number, gets nothing.

`scripts/checks.py` fills in the ones the page prints plainly.

**This is the single easiest thing to harvest and the page has it in bulk.**
An adventure writes a skill heading and hangs numbered facts off it:

    History
      DC 12: <fact>
      DC 15: <fact>
      DC 19: <fact>

Measured on the module in hand: **78 of its 143 DC sites gate a fact** like
this rather than an action, and most are in exactly that ladder form. Copy
the sentence, take the skill from the heading above, take the number.

**Gate it with `after` when the page gates it.** An adventure usually says
how knowledge is come by -- *"checks around the taverns that evening"* -- and
that is a condition, not decoration. Name the affordance that earns it:

    {{"fact": "...", "skill": "streetwise", "dc": 12,
      "after": "check-his-reputation"}}

Without it, every row fires the moment the scene opens. Authored that way,
the eight tavern facts arrived as eight stacked "You know:" lines before the
player had typed a word -- an exposition dump, and in the wrong place, since
the party had not gone anywhere to ask.

**Use the printed DC, not a band.** `dc` wins; `band` is the fallback for a
page that stated no number. Bands are lossy -- this adventure prints 15s,
and at level 1 the bands are 8, 12 and 19, so translating cost two facts a
rounding up to hard.

A fact is read out to a player, so write it as the thing that is true, not
as the page's instruction to the DM. The page says *"the character discovers
that the host has a stellar reputation"*; the fact is *"the host has a
stellar
reputation"*.

**And nothing you need withheld goes here.** With five characters rolling,
an easy row is known 100% of the time and a moderate one 97-100%; only hard
is a real question. A band cannot keep a secret. A fact that must stay out
of reach belongs to an NPC's `knows`, or behind an affordance.

`leads_to` on an affordance ends the scene and goes there -- use it for the
one that moves the story on. `max_beats` (default 6) is the backstop when
nothing does.

**A rest scene** -- `extended: true` only for a full night. Five minutes is
`false`.

**The module** -- `party_level`, `party_size`, `edition`, and `start` if the
adventure does not open at its first scene. `flags` are any campaign-level
resources it counts: `{{"renown": 0}}`.

## What to leave out

But not `_pages`: **keep that on every scene**. It is how the game knows
which pages the party has been to, and what not to give away yet. For a scene
you add yourself, write the pages it came from, like `"12-15"`.

Do not invent mechanics the page does not state. A creature you cannot find a
word for gets `words: []` and is fielded on role and rank alone -- that is
working as intended, not a gap.

**Only roles are {roles}, and only ranks are {ranks}.** Role is a preference
and never excludes a creature, so guess it if the page implies one.
"""


def _dropped_note(dropped: list[dict | str]) -> str:
    """The note `BRIEF.md` prints about removed duplicates.

    **It says how many scenes went, not how many titles.** The first
    version printed `len(dropped)`, a list of unique names, so a module
    that lost 21 scenes under 12 titles told its converter "12 scene(s)
    were dropped". `_unsummarise` now puts the count in front as a
    leading `_` row and this reads it. #1811.
    """
    if not dropped:
        return ""
    count = len(dropped)
    if dropped and isinstance(dropped[0], str) and dropped[0].startswith("_"):
        head, *dropped = dropped
        got = str(head).lstrip("_").split()
        count = int(got[0]) if got and got[0].isdigit() else len(dropped)
    # **Each row carries its page range now.** The entries were bare
    # titles, and `#1810`'s argument for `_unclassified` applies word for
    # word -- a title alone does not say where to read. A plain string is
    # still accepted, because a caller holding an older draft has them.
    rows = "\n".join(
        f"* {d['title']} (pages {d['pages']})" if isinstance(d, dict)
        and d.get("pages") else
        f"* {d['title']}" if isinstance(d, dict) else f"* {d}"
        for d in dropped)
    return (
        f"\n**{count} scene(s) were dropped as duplicates** of a "
        "later section -- an adventure's summary lists every session by "
        "name and the heading walk makes a scene out of each. The copy on "
        "the later pages was kept. If one of these is a real scene the "
        "party visits twice, add it back:\n\n" + rows + "\n"
    )


def _skipped_note(skipped: list[dict]) -> str:
    """The headings no dialect matched, with where to read them.

    **The brief said nothing about these and that is how `#1800`
    happened.** `_unclassified` existed, in the draft JSON, titles only --
    so a converter reading the brief was never told that headings had been
    skipped, and had no page range to look at if they thought to check.
    On one adventure five of these held a quarter of the book, including
    its entire social hub.

    `scripts/CLAUDE.md`: a silent cap reads as "covered everything" when it
    did not. A heading walk that classifies 31 of 36 headings and says only
    "31 scenes found" is making that exact claim.
    """
    if not skipped:
        return ""
    rows = "\n".join(f"* `p{u['pages']}`  {u['title']}" for u in skipped)
    return (
        f"\n**{len(skipped)} heading(s) matched no dialect and became no "
        "scene.** They are not dropped and they are not reference material "
        "that was recognised as such -- they are the ones nothing could "
        "classify, so **read these page ranges before you trust the scene "
        "count above**. A hub, a gazetteer of people, or a chapter of "
        "places will land here, because none of those is headed like an "
        "encounter:\n\n" + rows + "\n"
    )


def write_brief(into: Path, module_id: str, pages: int, scenes: int,
                dropped: list[str] | None = None,
                skipped: list[dict] | None = None) -> Path:
    """The instructions a session reads before filling the draft in.

    `dropped` names the scenes `_unsummarise` removed. **Printed, never
    implied**: a shorter list on its own reads as "the adventure has this
    many scenes", which is a different claim from "we removed these
    because we believe they are duplicates", and the second is the one
    that is true. If one of them is a real scene, restoring it is an edit
    to the draft and the author has to be able to see it was taken.
    """
    from combat_engine.engine.cast import TERRAIN_WORDS
    from combat_engine.engine.skills import SKILLS

    listed = sorted(SKILLS)
    text = BRIEF.format(
        module_id=module_id,
        pages=pages,
        scenes=scenes,
        dropped=_dropped_note(dropped or [])
                + _skipped_note(skipped or []),
        difficulty=", ".join(sorted(DIFFICULTY)),
        objectives=", ".join(OBJECTIVES),
        positions=", ".join(POSITIONS),
        terrain=", ".join(sorted(TERRAIN_WORDS)),
        complexity_lo=min(complexity_table()),
        complexity_hi=max(complexity_table()),
        skills="\n".join(
            "    " + "  ".join(f"{s:<14}" for s in listed[i:i + 4])
            for i in range(0, len(listed), 4)
        ),
        roles=", ".join(ROLES),
        ranks=", ".join(RANKS),
    )
    where = into / "BRIEF.md"
    where.write_text(text)
    (into / "MORE.md").write_text(more.page())
    return where


@dataclass
class Imported:
    """What an import produced."""

    into: Path
    pages: int
    headings: int
    scenes: int
    draft: Path
    brief: Path


def run_import(source: str | Path, module_id: str) -> Imported:
    """Split an adventure up and write a draft and a brief beside it."""
    src = Path(source)
    if not src.exists():
        # **`ModuleError`, the same as `module.load`'s own missing-file
        # refusal.** One caller -- `play.py --import` -- so this never
        # reached a request, unlike the three `#1852` fixed before it. It
        # is converted for consistency rather than for a measured fault:
        # the shape is identical and `play.py`'s boundary already catches
        # this type, so the alternative was one site raising a
        # `BaseException` for exactly the condition its neighbour raises an
        # ordinary one for.
        raise ModuleError(src, ["the file is missing"])
    assert KINDS  # the vocabularies the brief quotes come from `module`
    into = MODULES / Path(module_id).name
    into.mkdir(parents=True, exist_ok=True)

    if src.suffix.lower() == ".pdf":
        pages, outline = extract(src, into)
    else:
        pages, outline = extract_text(src, into)

    skeleton = draft(Path(module_id).name, outline, pages)
    draft_path = into / "module.draft.json"
    draft_path.write_text(json.dumps(skeleton, indent=2) + "\n")
    brief = write_brief(into, Path(module_id).name, pages,
                        len(skeleton["scenes"]),
                        skeleton.get("_dropped") or [],
                        skeleton.get("_unclassified") or [])
    return Imported(
        into=into, pages=pages, headings=len(outline),
        scenes=len(skeleton["scenes"]), draft=draft_path, brief=brief,
    )
