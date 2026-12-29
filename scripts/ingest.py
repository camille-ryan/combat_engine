"""Build a story graph out of a module's pages, locally and for nothing.

    uv run scripts/ingest.py keep                 every page
    uv run scripts/ingest.py keep --pages 10-14   a chapter, to look first
    uv run scripts/ingest.py keep --dry           extract, report, write nothing
    uv run scripts/ingest.py keep --refresh       paragraphs into a saved graph, no model

`docs/STORY_GRAPH.md` is the design. This is the stage that turns an
adventure's prose into entities with facts, each fact carrying a verbatim
quote and the page it came from, so the DM can be asked "who is this" and
answer out of the book or honestly say nobody knows (#830).

**Local and free, which is a design constraint rather than a convenience.**
The project this borrows from spent $256 on cloud OCR and extraction, and
hit a spending limit by surprise. Two things make the local version
possible:

* **no OCR stage.** 134 of the 154 pages of the module in hand carry a text
  layer, median 2,730 characters. The books that needed GPT-4o vision were
  scans; a digital PDF needs `pypdf` and nothing else.
* **structured output is free** through ollama's `format`, which takes a
  JSON Schema outright. The schema is a guarantee rather than something to
  validate and retry, which is the same mechanism the affordance matcher
  already rests on.

Measured on three real pages: 20, 15 and 14 entities, schema honoured every
time.

## The quote is the point, and it is checked

A fact without a verbatim quote cannot be audited later, so every one is
matched back against the page by **climbing fuzzy match** -- exact first,
then one edit at a time to a hard cap. On a hit the **document's span
replaces the model's text**, so what is stored is what the page says,
hyphenation and all.

    max edits   recovered     wrong page
            0    33/49  67%    0/98   0%
            2    46/49  94%    0/98   0%
            4    47/49  96%    0/98   0%

The knee is at two edits and the negative control is flat zero throughout:
98 attempts to match a quote against a page it did not come from, not one
false hit, even at eight edits. The 4% that never recovers is paraphrase
rather than hallucination -- a third-person restatement of a line the page
prints as dialogue -- and dropping it is right.

Climbing from exact also matters for cost. An error budget set as a
fraction of the quote's length gives a 200-character quote 40 edits, and
one pass at that width over a page does not finish.
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import heavy
from combat_engine.db import ROOT
from combat_engine.story import graph as gr
from combat_engine.story import hearsay, llm, shelf

# **The one home for the fuzzy quote check.** It used to live here and a
# second caller wanted it; a copy would drift away from the curve this
# file's docstring quotes. Verified behaviour-preserving on six cases
# before the switch -- an early draft of the move added `.lower()` and
# changed three of them.
from combat_engine.story.ground import ground

MODULES = ROOT / "modules"


#: What the extractor is asked for. `kind` is an enum so it cannot invent a
#: taxonomy, which is the one thing `format` makes free.
SCHEMA = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "kind": {"enum": list(gr.KINDS)},
                    "quote": {"type": "string"},
                },
                "required": ["name", "kind", "quote"],
            },
        }
    },
    "required": ["entities"],
}

#: **The quote is the fact.** The first version asked for a one-sentence
#: gloss as well, and the model filled it with the entity's own name --
#: the entity's name where a description belonged -- in **38 of 38**
#: cases, while putting the real
#: sentence in the quote. Rather than argue with it, the gloss was deleted:
#: the page's own sentence is better than a paraphrase of it, is already
#: validated against the source, and removes the only place in this stage
#: where the model could write something the adventure does not say.
#:
#: What is left is extraction and not generation. The model's whole job is
#: to point at a span and say who it is about.
SYSTEM = """\
You read one page of a tabletop adventure and list what it names.

For each person, place, thing, group, creature or idea the page names,
give its name exactly as the page spells it, what kind of thing it is, and
**one sentence copied from the page** that says something about it.

Copy the sentence word for word. Do not tidy it, do not shorten it, do not
join two sentences, do not write your own. If there is no sentence on the
page you can copy, leave that entity out.

Skip page furniture: headings, chapter titles, page numbers, product
names, and the labels of rules tables.

Write in English."""

#: Asked **once** when `SYSTEM` returns nothing at all for a page.
#:
#: `SYSTEM` without its verbatim-copy paragraph, and the reason is
#: measured. On a page the scan mangled, that paragraph makes the model
#: give up on the **whole page** rather than hand over what it can: 7 of
#: module D's 33 text-carrying pages returned `{"entities": []}`, 9 times
#: out of 9 at a fixed seed, and one of them is the adventure's own
#: factions-and-NPCs page. Ablating the prompt clause by clause, this is
#: the only line whose removal recovers them. `#1831`.
#:
#: **The clause is not earning what it asks for.** Without it the model
#: copies verbatim anyway -- 7 of 8 quotes came back at 0 edits -- and the
#: one that did not was refused by `ground()`, which checks every quote
#: against the page regardless. So the paragraph duplicates a gate we
#: already have, and its way of failing loses a page where `ground()`
#: loses a fact.
#:
#: **A retry rather than a deletion**, on Camille's call: *"Try the first
#: for now."* Of the three options measured, this one leaves `SYSTEM`
#: byte-identical for every page that already works and pays one extra
#: call on about 1 page in 10:
#:
#:     arm                    grounded  exact  pages lost
#:     SYSTEM only                  48     28           7
#:     SYSTEM, retry on empty       96     60           0
#:     SYSTEM_RETRY only           105     56           0
#:
#: **A second verbatim literal, not `SYSTEM.replace(...)`.** Assembling it
#: would make a later edit to `SYSTEM` silently turn the retry into a
#: duplicate of the first call -- a dead retry that still costs a request.
#: `agrees_with_system()` asserts the two differ by exactly that paragraph.
SYSTEM_RETRY = """\
You read one page of a tabletop adventure and list what it names.

For each person, place, thing, group, creature or idea the page names,
give its name exactly as the page spells it, what kind of thing it is, and
**one sentence copied from the page** that says something about it.

Skip page furniture: headings, chapter titles, page numbers, product
names, and the labels of rules tables.

Write in English."""

#: The paragraph the retry drops. Written once, read by the check below.
_VERBATIM_CLAUSE = """\
Copy the sentence word for word. Do not tidy it, do not shorten it, do not
join two sentences, do not write your own. If there is no sentence on the
page you can copy, leave that entity out.

"""


def agrees_with_system() -> str:
    """`SYSTEM_RETRY` is `SYSTEM` minus the verbatim-copy paragraph.

    Two literals rather than one built from the other, so this is what
    stops them drifting. A retry identical to the first call is the
    failure being guarded: it would cost a request, recover nothing, and
    look exactly like the model declining twice.
    """
    want = SYSTEM.replace(_VERBATIM_CLAUSE, "")
    if want == SYSTEM_RETRY:
        return ""
    if SYSTEM_RETRY == SYSTEM:
        return "SYSTEM_RETRY is identical to SYSTEM -- the retry is dead"
    return ("SYSTEM_RETRY is not SYSTEM minus the verbatim-copy "
            "paragraph; one of the three has been edited alone")


#: Curly punctuation the page uses and a model does not. Written as escapes
#: rather than literals because `ruff` reads a bare curly quote in source as
#: an ambiguous character, which it is.
CURLY = {"\u2019": "'", "\u2018": "'", "\u201c": '"',
         "\u201d": '"', "\u2014": "-", "\u2013": "-"}


#: Names that are page furniture rather than things in the world. The
#: prompt asks the model to skip these and it mostly does not: one run
#: offered a chapter heading, a product title, a rules-table label and a
#: four-digit code off a page footer.
FURNITURE = re.compile(
    r"^(chapter|part|appendix|encounter|session|table|sidebar)\b"
    r"|^[a-z]?\d{2,}$"
    r"|\blevel \d+ \(", re.I)


def _furniture(name: str) -> bool:
    return bool(FURNITURE.search(name.strip()))


#: Three shapes a page prints that are not claims about anything.
#:
#: `harvest` stores whatever span `ground` can point at the page, and a page
#: holds more than prose. **18 of chapter 1's 188 facts were furniture**,
#: and they come in exactly three shapes:
#:
#: * **shouted** -- a section heading or, worse, an **artist's credit**: a
#:   real living person was held in the graph as a `person` whose only fact
#:   was their own name in capitals.
#: * **a map key** -- the bracketed letter is the token on the tactical
#:   map, shaped `Marsh lurker (M)`. The creature named is often a real
#:   opponent and that is still not a fact about it.
#: * **a treasure-table row** -- the trailing `Encounter 1-1` is the column
#:   the cell sat in.
#:
#: **This tests the span; `FURNITURE` tests the name.** Both are needed and
#: they miss different things: a heading offered under an ordinary-looking
#: name passes `FURNITURE` and then becomes the only fact of the entity it
#: named.
#:
#: **An exact shape beat a verb test on both counts, which is why there is
#: no verb test here.** "A fact is a claim and a claim has a verb" sounds
#: righter and measured worse. It was **less complete** -- a map key and a
#: table row usually end in a plural noun, so `[a-z]+s` saved 7 of them --
#: and it had a **false positive on real adventure prose**, dropping a
#: five-word sentence whose only verb was a bare infinitive. 14 with one
#: wrong against 18 with none.
#:
#: What this deliberately keeps: three spans that identify without claiming
#: -- a bare noun phrase naming a place or a person. They are vacuous in a
#: prompt and they are also **correct**, so they are not worth a loose rule
#: that can drop a sentence.
#:
#: ## It drops seven creatures, and that is not `MECHANICAL`'s case
#:
#: On the graph in hand this takes **126 entities to 115**: eleven had no
#: other fact, and seven of those are real opponents whose only fact was
#: their map key. `MECHANICAL` argues the opposite way for a creature --
#: "dropping it would lose a real opponent" -- so the distinction matters.
#:
#: There, the creature has a real sentence and only its *name* looks
#: mechanical. Here it has no sentence at all, and what is being discarded
#: is **encounter composition**: which tokens start on which map. That is
#: real information and it is not a fact about the world; it belongs to the
#: module's own fight definition, which is where a converter puts it. The
#: graph is for what the pages *say*.
#:
#: And behaviourally a factless entity buys nothing: `beat.standing` reads
#: `found.facts`, so an entity with none falls through to `would_know`
#: exactly as a miss does. #916.
SHOUTED = re.compile(r"^[^a-z]*[A-Z]{2,}[^a-z]*$")
MAP_KEY = re.compile(r"\([A-Z]\)\s*$")
TABLE_ROW = re.compile(r"\bEncounter\s+\d+-\d+\s*$", re.I)


def _a_claim(span: str) -> bool:
    span = span.strip()
    return not (SHOUTED.match(span) or MAP_KEY.search(span)
                or TABLE_ROW.search(span))


#: A table of contents, which the front of a book prints as prose.
#:
#: Shaped `Session 4: <a title> starts on page 22, and Encounter 4-1: <a
#: title>`. Three of these were stored as facts about the places they name,
#: so an entity's one fact was where to find it in the book. Exact, so it
#: runs before the model is asked anything.
#:
#: **The shape is written out and the real line is not**, because a
#: docstring is a tracked file: quoting one here leaked a scene title and
#: `leaks.py --modules` caught it on the first run after this landed. #915.
CONTENTS = re.compile(r"\bstarts on page \d+", re.I)


#: What the page is *about*: the fiction, or the business of playing.
#:
#: **The second half of #915, and the half that needs a model.** The front
#: of this book is organized-play administration -- awarding renown, what
#: to do when a character dies, dividing treasure between players -- and
#: `harvest` stored all of it tagged `page`, which is the provenance that
#: means *canon, do not contradict*. `beat.standing` then hands it to the
#: DM under "already true", and the words that reach it are not obscure:
#: **"the characters" resolved to a sentence about which character sheets
#: to bring to the table**, and "the players" to one about whose
#: responsibility that is.
#:
#: Paraphrased, not quoted. A docstring is a tracked file and the book's
#: page text is 44,079 eight-word runs that `leaks.py --modules` cannot
#: see, because it reads `module.json` and `read-aloud.json` only.
#:
#: **Both options are named things of the same kind**, deliberately. An
#: enum whose options differ in kind -- a name against a description --
#: biases the answer here: 3/5 on a 14B, 6/6 when both sides are named.
#: `story/CLAUDE.md`.
WORLDLY = "something true in the world of the story"
SESSION_RULE = "a rule for running the game session"

SORT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": [SESSION_RULE, WORLDLY]},
    },
    "required": ["verdict"],
}

#: Naming the register rather than the words, because the words do not
#: separate: administration addresses the reader, so a second-person test
#: looks promising and measures **44% against 22%** with false positives on
#: plain prose -- "you arrive at the keep". The last paragraph is carrying
#: that failure.
#:
#: ## Written out verbatim, and **the line breaks are part of it**
#:
#: This was first built as an f-string interpolating the two enum values,
#: which reflowed the paragraphs. The result was word-for-word identical --
#: `" ".join(a.split()) == " ".join(b.split())` is `True` -- and **gave the
#: opposite answer**, perfectly stably, on a real fact:
#:
#:     probe wrapping     5/5  a rule for running the game session
#:     f-string wrapping  5/5  something true in the world of the story
#:
#: Same words, different wrap, and 2 of the 8 facts behind the reported
#: exposure flipped back to canon on a graph built with the second one.
#: `story/CLAUDE.md` says a prompt *addition* is not free; a prompt
#: **reflow** is not free either, and it is far harder to notice because a
#: diff of the collapsed text shows nothing.
#:
#: So the text below is the one the measurements in `_about_the_world` were
#: taken with, written as a literal and not assembled. `drivers.py
#: graph_administration` asserts both enum values still appear in it, which
#: is what keeps renaming an option from silently desyncing the two.
SORT_SYSTEM = """You sort sentences from a tabletop adventure book into two kinds.

A RULE FOR RUNNING THE GAME SESSION is about the people at the table and
the business of playing: awarding experience or points, what to do when a
player is absent or a character dies, dividing treasure between players,
bringing a character sheet, how long a session lasts, photocopying a page.

SOMETHING TRUE IN THE WORLD OF THE STORY is about the places, people,
creatures and events of the fiction: who lives where, who wants what, what
a room contains, what happened before the adventure began.

A sentence can mention players or characters and still be about the world
-- "you arrive at the keep" and "the characters can now connect the banker
to the cult" are both the world. The test is what the sentence is ABOUT,
not which words it uses."""


def _about_the_world(span: str, role: llm.Role, ask: Callable[..., dict]) -> bool:
    """Is this sentence the fiction, or the business of playing it?

    **Measured on the 170 facts of the graph in hand**, against hand-reading:

        19 of 170 called a session rule                         11%
        1 false positive in 107 adventure facts                 0.9%
        8 of 8 of the facts behind the reported exposure        caught

    The one false positive is *"the characters can now tie the banker to
    the cult and complete a minor quest"*, which names a session construct
    and is defensible either way. So the cost of running this over
    everything is about **1% of real facts**, against removing 11% of
    administration, and that is the trade.

    Recall is the weaker half -- roughly 70%. It keeps *"when the
    characters find a nonconsumable magic item"* and *"characters can buy
    equipment before beginning play"*, both of which are administration.
    Those are the ones to look at if this is tightened, and tightening is
    what risks the 1% becoming worse.

    **Defaults to keeping.** An empty or unreadable answer means the fact
    is stored, because dropping a real fact on a model's bad turn is the
    worse failure and `llm.structured` returns `{}` rather than raising.
    """
    got = ask(role, [
        {"role": "system", "content": SORT_SYSTEM},
        {"role": "user", "content": f"SENTENCE:\n{span}"},
    ], SORT_SCHEMA)
    return str(got.get("verdict", "")).strip() != SESSION_RULE


#: Kinds that can be rules vocabulary rather than something in the world.
#:
#: A `thing` or an `idea` named by the rules -- "cold damage", "close blast
#: 3", "action points" -- is mechanical vocabulary the extractor picked off
#: a stat block, and an entity for it only adds noise to a prompt. A
#: `creature`, `person`, `place` or `group` is **not** filtered even when
#: the rules name it: a monster that has a stat block is still a monster in
#: this adventure, and dropping it would lose a real opponent.
#:
#: Measured on chapter 1: nine of 134 names are rules phrases, and the
#: split is exactly along this line -- eight `thing`s that are vocabulary,
#: and one `creature` that is an actual opponent.
MECHANICAL = ("thing", "idea")


def _rules_vocabulary() -> set[str]:
    """Two- and three-word phrases the rules themselves use."""
    from combat_engine.db import game

    out: set[str] = set()
    try:
        db = game()
    except Exception:
        return out
    for table in ("power", "monster_power", "class_feature", "item"):
        cols = [r[1] for r in db.execute(f"pragma table_info({table})")]
        if "spec" not in cols:
            continue
        for (spec,) in db.execute(f"select spec from {table}"):
            words = re.findall(r"[a-z]+", (spec or "").lower())
            out |= {
                " ".join(words[i:i + n])
                for n in (2, 3)
                for i in range(len(words) - n + 1)
            }
    return out


#: How many words of a setting page the model reads at once. #1911.
#:
#: A page of a setting book is packed, and asked about a whole one the model
#: stops early. Thirty pages, against a key written first:
#:
#:     words at once       a page   450   250
#:     found, of 154          127   132   134
#:     links, of 157           86    90   100
#:     on neither list         35    64   103   (68 with `COMMON`)
#:
#: **Setting pages only.** An adventure page has not been measured.
PIECE = 250

#: Kinds that are dropped from a **setting** page when the name is all in
#: lower case: a spell, a kind of wood, a brand of ale.
#:
#: Not from an adventure, where a lever or a crystal key is the point of the
#: room. And not a person, a creature, a group or a place: somebody with a job
#: and no name is still somebody to meet.
COMMON = ("thing", "idea")


def _setting(folder: Path) -> frozenset[int]:
    """The pages that describe the world and are no part of an adventure."""
    pages = shelf.pages_in(folder / "pages")
    played = shelf.adventures(pages)
    return frozenset(n for n in pages
                     if not any(a <= n <= b for a, b in played))


def _pieces(text: str) -> list[str]:
    """A page cut between paragraphs into parts of about `PIECE` words.

    A heading goes with what is under it: it is often the only place a name
    is given.
    """
    many = max(1, round(len(text.split()) / PIECE))
    want = len(text.split()) / many
    out: list[list[str]] = [[]]
    words = 0
    for block in re.split(r"\n\s*\n", text):
        last = out[-1]
        if words >= want * len(out) and len(out) < many:
            head = len(last)
            while head and last[head - 1].lstrip().startswith("#"):
                head -= 1
            if head:
                out.append(last[head:])
                del last[head:]
        out[-1].append(block)
        words += len(block.split())
    return ["\n\n".join(part) for part in out]


def _spelled(name: str, text: str) -> str:
    """The name as the page prints it, or nothing if it is not there.

    Only the quote used to be checked, and a model that copies a sentence
    right can still spell the name in it wrong. #1901.
    """
    def flat(s: str) -> str:
        return re.sub(r"\W+", "", gr._fold(s))

    if flat(name) in flat(text):
        return name
    size = len(name.split())
    words = re.findall(r"[^\W\d_][\w'\u2019-]*", text)
    # Only a capitalised word the page never prints was misread.
    wrong = [w for w in name.split() if w not in words]
    if not wrong or not all(w[0].isupper() for w in wrong):
        return ""
    near = {" ".join(words[i:i + size]) for i in range(len(words))}
    # A scan can be worse than the model's reading of it, and a plural is
    # not a correction.
    near = {n for n in near if n[0].isupper()
            and not re.search(r"\d", n)
            and flat(n).rstrip("s") != flat(name).rstrip("s")}
    got = difflib.get_close_matches(name, near, n=2, cutoff=0.85)
    return got[0] if len(got) == 1 else ""


def _listed(name: str, span: str) -> bool:
    """Is this only an entry in a list, such as a spell or a piece of gear?

    A stat block prints names with nothing said about them. #1901.
    """
    rest = _bare(span).replace(_bare(name), " ")
    return len(re.findall(r"\b[a-z]{2,}\b", rest)) < 3


def _bare(text: str) -> str:
    return " ".join(re.findall(r"[\w']+", gr._fold(text)))


def _pages(spec: str, total: int) -> list[int]:
    if not spec:
        return list(range(total))
    lo, _, hi = spec.partition("-")
    return list(range(int(lo), int(hi or lo) + 1))


def read_page(folder: Path, n: int) -> str:
    where = folder / "pages" / f"{n:04d}.txt"
    return where.read_text() if where.exists() else ""


def harvest(folder: Path, pages: list[int], role: llm.Role,
            *, say: bool = True, sort: bool = True,
            ask: Callable[..., dict] = llm.structured
            ) -> tuple[gr.Graph, dict, list[tuple[int, float, dict]]]:
    """Every page through the extractor, every quote checked, into a graph.

    `ask` is the one model call this stage makes, injectable so the loop can
    be driven **without a server**. Everything interesting here is the
    filtering that happens to what comes back -- three drops and a fuzzy
    grounding -- and none of it could be exercised offline while the call
    was reached through the module. `story/CLAUDE.md`: any feature added to
    the model path needs an answer for the path without one.
    """
    graph = gr.Graph()
    vocabulary = _rules_vocabulary()
    told = _setting(folder)
    #: `(page, how many the model offered, which filter took them)` for
    #: every asked page that stored nothing. See the note in the loop.
    silent: list[tuple[int, float, dict]] = []
    tally = {"pages": 0, "offered": 0, "kept": 0, "unquotable": 0,
             "named": 0, "retried": 0, "recovered": 0,
             "mended": 0, "mechanical": 0, "furniture": 0,
             "administration": 0, "unprinted": 0, "respelled": 0,
             "listed": 0, "common": 0, "seconds": 0.0}
    for n in pages:
        text = read_page(folder, n)
        if len(text.strip()) < 200:
            continue
        tally["pages"] += 1
        started = time.monotonic()
        offered: list[dict] = []
        for part in _pieces(text) if n in told else [text]:
            got = ask(role, [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"THE PAGE:\n\n{part}"},
            ], SCHEMA)
            if not (got.get("entities") or []):
                # **Asked again without the verbatim-copy paragraph.** See
                # `SYSTEM_RETRY`: that paragraph makes the model abandon a
                # whole mangled page rather than hand over what it can, and
                # `ground()` below enforces the same fidelity per fact. Once,
                # not until it passes -- `story/CLAUDE.md`'s argument against
                # retries holds, and a second empty answer is the honest one.
                tally["retried"] += 1
                got = ask(role, [
                    {"role": "system", "content": SYSTEM_RETRY},
                    {"role": "user", "content": f"THE PAGE:\n\n{part}"},
                ], SCHEMA)
                if got.get("entities"):
                    tally["recovered"] += 1
            offered += got.get("entities") or []
        tally["seconds"] += time.monotonic() - started
        # **A page that stores nothing is recorded with WHICH reason.**
        # Measured over the six adventures on disk: **43 of 440
        # text-carrying pages (10%) contributed no stored entity**, and
        # every one of them was asked -- the `< 200` guard above means the
        # model saw real prose. Two causes were indistinguishable: the
        # model returning `{"entities": []}`, which is a dropped call, and
        # every entity it offered being filtered, which is this layer
        # working. `#1826`, and `#1824` is the proven instance of the
        # first in the sibling arm.
        #
        # **Diagnosed before it is constrained.** `minItems: 1` on the
        # schema would force an answer, and on a page that genuinely holds
        # no person or place that is an invitation to invent one -- which
        # the grounding gate would then mostly catch, at the cost of a
        # model call and a spurious entity that quotes real text. So the
        # record comes first and the constraint is a decision for after
        # the breakdown exists.
        before = dict(tally)
        for item in offered:
            tally["offered"] += 1
            name = str(item.get("name", "")).strip()
            if not name or _furniture(name):
                # **Counted, because an uncounted filter makes the
                # per-page breakdown fail to reconcile.** This test is
                # on the NAME where `furniture` below is on the span,
                # so it needs its own counter rather than sharing one.
                # Found by a plant: a page offering 2 and storing 0
                # reported one of them and left the other unexplained.
                tally["named"] += 1
                continue
            kind = str(item.get("kind", "person"))
            if kind in MECHANICAL and " ".join(
                    re.findall(r"[a-z]+", name.lower())) in vocabulary:
                tally["mechanical"] += 1
                continue
            if n in told and kind in COMMON and name == name.lower():
                tally["common"] += 1
                continue
            # **A name the page does not print is kept and counted.** On six
            # adventures half of these were real things the scan had broken,
            # and the quote under it is still checked.
            printed = _spelled(name, text)
            tally["unprinted"] += not printed
            tally["respelled"] += printed not in ("", name)
            name = printed or name
            found = ground(str(item.get("quote", "")), text)
            if found is None:
                # **Dropped, not stored unverified.** A fact that cannot be
                # pointed at a page is exactly what this layer exists to
                # keep out; storing it as canon would launder the model's
                # paraphrase into the adventure's voice.
                tally["unquotable"] += 1
                continue
            span, edits = found
            # **Tested on the grounded span, not the model's quote.** The
            # span is what gets stored and what a prompt will carry, and
            # `ground` may have widened the quote to the page's own wording.
            if not _a_claim(span) or CONTENTS.search(span):
                tally["furniture"] += 1
                continue
            if kind in MECHANICAL and _listed(name, span):
                tally["listed"] += 1
                continue
            # **Last, because it costs a model call.** Every exact test
            # above runs first so the classifier is only asked about spans
            # that survived them.
            if sort and not _about_the_world(span, role, ask):
                tally["administration"] += 1
                continue
            tally["mended"] += bool(edits)
            tally["kept"] += 1
            graph.add(gr.Entity(
                id=gr._slug(name), name=name,
                kind=kind,
                facts=[gr.Fact(text=span, source="page", where=f"p{n}",
                               quote=span)]))
        if tally["kept"] == before["kept"]:
            count = tally["offered"] - before["offered"]
            why = {k: tally[k] - before[k] for k in
                   ("named", "unquotable", "mechanical", "furniture",
                    "administration", "listed", "common") if tally[k] - before[k]}
            silent.append((n, count, why))
        if say:
            print(f"  p{n:<4} {tally['kept']:4} kept  "
                  f"{tally['unquotable']:3} unquotable  "
                  f"{tally['seconds']:5.0f}s", flush=True)
    return graph, tally, silent


# **Names are reconciled, with a tail rule rather than a model.** One run
# produced a banker under his surname and his full name, and a keep under
# its short and full name. `graph.reconcile` folds a one-word name into
# the long name it is the *last* word of, when the kinds agree -- the
# surname and head-noun pattern -- and keeps the short form as an alias,
# so nothing is lost if the rule is ever wrong.
#
# A model verifier is the thing to add when a second source arrives, not
# now: across twenty-seven books two deities one letter apart are
# different people, and inside one adventure the tail rule is exact. #903.


def join_up(graph: gr.Graph, folder: Path, pages: list[int]) -> None:
    """Keep the pages' paragraphs, and learn who is called what. #1901.

    No model. The extractor saves one sentence a name, and most of what ties
    two people together is in the sentences it did not pick.
    """
    texts = {n: t for n in pages
             if len((t := read_page(folder, n)).strip()) >= 200}
    late = shelf.afterwards(shelf.pages_in(folder / "pages"))
    for short, long in gr.short_names(graph, "\n\n".join(
            t for n, t in texts.items() if n not in late)):
        print(f"      {short!r} is also {long!r}")
    locked = {f"p{n}" for n in late}
    for entity in graph.entities.values():
        entity.facts = [replace(f, after=f.where in locked)
                        if f.source == "page" else f for f in entity.facts]
    if late:
        held = sum(f.after for e in graph.entities.values() for f in e.facts)
        print(f"  {held:5} facts locked until the adventure is over, pages "
              f"{min(late)}-{max(late)}")
    graph.passages = [gr.Passage(text=p, where=f"p{n}", after=n in late)
                      for n, text in texts.items()
                      for p in gr.paragraphs(text) if not CONTENTS.search(p)]
    for entity in graph.entities.values():
        entity.links = tuple(
            x for x in entity.links if x[0] != gr.NAMED_WITH)
    drawn = gr.derive(graph)
    print(f"  {len(graph.passages):5} paragraphs kept, joining "
          f"{drawn // 2} pairs")


def common(where: Path, host: str = "", *, dry: bool = False) -> int:
    """Mark every saved fact as common knowledge or not. `hearsay`. #1915."""
    if not where.exists():
        raise SystemExit(f"no graph at {where} to sort")
    graph = gr.load(where, ended=True)
    left = hearsay.unsorted(graph)
    print(f"{left} fact(s) to sort")
    if not left or dry:
        return 0
    role = llm.ROLES["match"]
    if host:
        role = replace(role, base_url=host)
    heavy.card(role.base_url, f"ingest.py --common {where.parent.name}")
    if why := llm.reachable(role):
        raise SystemExit(why)
    left = hearsay.sort(graph, lambda text: hearsay.ask(role, text),
                        lambda g: gr.save(g, where))
    marks = [f.common for e in graph.entities.values() for f in e.facts
             if f.source == "page"]
    print(f"  {marks.count(True):5} anybody may know")
    print(f"  {marks.count(False):5} kept back")
    if left:
        print(f"  {left:5} got no answer, so they are kept back. Run it again")
    print(f"\nwrote {where}")
    return 1 if left else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("module", help="a folder under modules/")
    ap.add_argument("--pages", default="", help="e.g. 10-14. Default: all")
    ap.add_argument("--model", default="deepseek-r1:14b")
    ap.add_argument("--host", default="")
    ap.add_argument("--dry", action="store_true",
                    help="extract and report, write nothing")
    # **One extra model call per surviving fact**, which roughly doubles
    # this stage. Worth it by default -- it is the only thing that keeps
    # the book's organized-play administration out of the DM's canon -- and
    # off when the question is the extractor rather than the sorting. #915.
    ap.add_argument("--no-sort", action="store_true",
                    help="skip the session-rule classifier (faster, and "
                         "lets the front matter in)")
    ap.add_argument("--refresh", action="store_true",
                    help="add the paragraphs and short names to the graph "
                         "already saved. No model, seconds")
    ap.add_argument("--common", action="store_true",
                    help="sort the facts already saved into what anybody may "
                         "know and what to keep back. Carries on where it "
                         "stopped. Uses the small model, not --model")
    args = ap.parse_args()

    folder = MODULES / args.module
    if not (folder / "pages").is_dir():
        raise SystemExit(
            f"no pages under {folder}. Import the module first:\n"
            f"  uv run scripts/play.py --import <pdf> --id {args.module}")

    where = folder / "graph.json"
    total = len(list((folder / "pages").glob("*.txt")))
    pages = _pages(args.pages, total)
    if args.refresh:
        if not where.exists():
            raise SystemExit(f"no graph at {where} to refresh")
        graph = gr.load(where, ended=True)
        join_up(graph, folder, pages)
        if not args.dry:
            gr.save(graph, where)
            print(f"\nwrote {where}")
        return 0

    if args.common:
        return common(where, args.host, dry=args.dry)

    # A reasoning model spends its budget thinking before it answers; 200
    # tokens bought 906 characters of thought and an empty string. 4,000
    # covers a page's worth of entities as well as the thinking.
    role = llm.Role(model=args.model, temperature=0.0, num_ctx=16384,
                    max_tokens=4000, timeout=900,
                    **({"base_url": args.host} if args.host else {}))
    heavy.card(role.base_url, f"ingest.py {args.module}")
    why = llm.reachable(role)
    if why:
        raise SystemExit(why)

    # Pay the cold load here, where it is a line on the screen, rather than
    # inside the first page where it is indistinguishable from a hang. The
    # 9 GB model took 3m26s to load and 5s a call after that.
    print(f"warming {role.model}...", end="", flush=True)
    print(f" {llm.warm(role):.0f}s")

    print(f"{args.module}: {len(pages)} of {total} pages, {role.model} "
          f"at {role.base_url.split('//')[-1]}\n")

    graph, tally, silent = harvest(folder, pages, role,
                                   sort=not args.no_sort)

    print(f"\n{tally['pages']} pages with text")
    print(f"  {tally['offered']:5} entities offered")
    print(f"  {tally['kept']:5} kept, with a quote found on the page")
    print(f"  {tally['mended']:5} of those needed a fuzzy match to find")
    print(f"  {tally['unquotable']:5} dropped: no such words on the page")
    print(f"  {tally['mechanical']:5} dropped: rules vocabulary, not this "
          f"adventure's")
    print(f"  {tally['named']:5} dropped: the NAME is page furniture -- a "
          f"chapter title, a product name, a footer code")
    print(f"  {tally['furniture']:5} dropped: the SPAN is a heading, a map "
          f"key or a table row, which claim nothing")
    print(f"  {tally['administration']:5} dropped: how to run a session, not "
          f"what is true in the world")
    folded = gr.reconcile(graph)
    for short, long in folded:
        print(f"      folded {short!r} into {long!r}")
    print(f"  {tally['respelled']:5} names put back to the page's spelling")
    print(f"  {tally['unprinted']:5} kept under a name the page does not "
          f"print")
    print(f"  {tally['listed']:5} dropped: a spell or gear in a list, with "
          f"nothing said about it")
    print(f"  {tally['common']:5} dropped: an ordinary word on a setting "
          f"page, not a name")
    print(f"  {len(graph.entities):5} distinct entities after merging")
    join_up(graph, folder, pages)
    if tally["retried"]:
        # **Printed, because a silent retry is a cost nobody can see.**
        # `#1831`: the first call returns nothing on a mangled page and
        # the second drops the verbatim-copy paragraph. How often that
        # WORKS is the number that says whether the retry earns its
        # request.
        print(f"  {tally['retried']:5} page(s) came back empty and were "
              f"asked again without the verbatim-copy clause")
        print(f"  {tally['recovered']:5} of those then gave something "
              f"({tally['recovered'] / tally['retried']:.0%})")
    if tally["offered"]:
        print(f"  {tally['kept'] / tally['offered']:.0%} of what the model "
              f"offered could be pointed at the page")
    if silent:
        # **Named, not counted.** A page that was asked and stored nothing
        # used to leave no trace at all, so a dropped model call and a
        # page of pure furniture looked identical in the totals. #1826.
        mute = [n for n, offered, _ in silent if not offered]
        print(f"\n  {len(silent)} page(s) with text stored nothing:")
        if mute:
            print(f"      {len(mute):5} the model offered nothing at all "
                  f"-- a dropped call, not a filter: "
                  f"{', '.join(f'p{n}' for n in mute[:12])}"
                  + (" ..." if len(mute) > 12 else ""))
        for n, offered, why in silent:
            if offered:
                print(f"      p{n:<4} offered {offered}, all dropped: "
                      + ", ".join(f"{k} {v}" for k, v in sorted(why.items())))
    print(f"  {tally['seconds']:.0f}s")

    print(f"  {hearsay.unsorted(graph):5} facts not sorted into what anybody "
          f"may know. Run it again with --common")

    if args.dry:
        print("\n--dry: nothing written")
        return 0
    gr.save(graph, where)
    print(f"\nwrote {where}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
