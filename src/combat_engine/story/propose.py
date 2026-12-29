"""The model reads the pages and says where the scenes are. Arm three.

`intake.py` is arm two and is **not** what Camille asked for. Its ruling:

> *"I'd rather center the LLM as the ingest framework. Where relevant, use
> a fuzzy regex to directly match statements in the source document."*

Read strictly that is two instructions, and `intake.py` follows neither.
There, a regex decides what a scene is and the model annotates what the
regex admitted -- so the thing deciding what an adventure *contains* is
`importer.kind_of`, one publisher's dialect, which is the treadmill `#1796`
exists to escape. Counted: of nine decisions in that pipeline, **one** is
the model's, and a regex can veto it.

Here it is the other way round:

| | arm two (`intake`) | arm three (this) |
|---|---|---|
| where a scene starts | the PDF outline | **the model, reading the page** |
| whether it is a scene | `kind_of` regex | **the model** |
| what kind it is | the model | the model |
| is the claim real | nothing | **`ground` against the page** |
| the regexes | the gate | **a check, measured** |
| the outline | the gate | **a check, measured** |

**The regexes and the outline do not disappear; they stop deciding.** They
become the control: for every boundary the model proposes, this records
whether the outline agreed and whether `kind_of` agreed. That is a free
measurement of exactly the question `#1796` asks -- is the dialect doing
work the model cannot, or is the model doing work the dialect got wrong.

## Nothing the model says is taken on its word

Every proposal carries a heading **copied from the page**, and that copy is
`ground`ed -- exact first, then one edit at a time to a cap. A heading the
page does not contain is **refused**, which is the one defence against a
model inventing structure. `story/CLAUDE.md`'s rule for facts applies to
boundaries too: a claim that will not ground is a discard with a reason,
not a stored fact.

## What this costs, which is the honest objection

Arm two's structural pass is **1ms**. This one is one model call per page:
measured on the corpus, 13s for a 6,000-character page, so a 154-page
adventure is **about half an hour**. There is no version of this that hits
the one-minute target by being clever -- it hits it by *streaming*, which
is why the frontier gate exists. The first few pages are enough to start.

So the two arms are not a straight swap and should not be scored as one:
arm two is fast and speaks one dialect; arm three is slow and speaks none.
`scripts/arms.py` scores them side by side rather than picking.

## Measured against a hand-labelled chapter

18 pages read by hand and labelled page-by-page -- 7 scenes, 5
continuation pages, 6 reference pages. The labels are in
`modules/<id>/v3/truth.json`, page and kind only so no printed name enters
the tree. **The outline is not the truth**: over the same pages it offers
18 headings on 12 pages, including the summary section, a Resting
sub-block and four encounter sub-blocks.

```
                     recall  precision  kind    time
arm two               100%      58%     7/7     1ms
arm three, v1          14%     100%     1/1    151s
arm three, v2         100%      54%     2/7    909s
arm three, v3         100%      50%     6/7    742s
```

**v1 asked the model to find the boundaries and it answered "nothing here"
on 12 of 14 pages.** Replaced by propose-then-adjudicate: a generous
candidate finder, then the model ruling on each from a closed set of three.
Recall went 14% -> 100% and has stayed there.

**v2 to v3 is one change: the kind moved to its own call over the whole
page.** Asking for the action and the kind together, ten candidates to a
call and 360 characters of context each, got the kind right on 2 of 7. One
narrow call per accepted scene gets 6 of 7. That is the "keep each call
narrow" principle, and it is worth more here than any prompt wording.

**The honest verdict: arm three matches arm two on recall, is slightly
worse on precision and kind, and is hundreds of thousands of times
slower.** What it buys is that it speaks no publisher's dialect, which is
the only thing that reaches `#1796`'s drop-in goal. It is not yet better at
anything else.

## The one thing arm two structurally cannot do

Arm two segments **from the outline and nothing else** -- `importer.draft`
walks it and there is no other source of boundaries. So any source without
one gets **zero scenes**: every `.txt` or `.md` (`extract_text` writes
`outline.json` as `[]`), and any PDF whose outline was never built. That is
the drop-in case `#1796` is about.

Measured on the same hand-labelled chapter, with the outline withheld:

```
                        recall  precision  kind   scenes
arm two,   no outline      --       --      --      0     cannot run
arm three, with outline   100%     50%     6/7     13
arm three, NO outline     100%     70%     6/7     10
```

**Recall survives at 100% on the page text alone, and precision gets
BETTER -- 50% to 70%.** The outline was contributing false positives: of
the six invented scenes with it, three were headings only the outline
offered, and all three are pages this chapter's labels call reference or
continuation.

**And it plays better.** Both modules were built, enriched from the page
and played headless at the same seed:

```
with the outline     9 scenes played, party 0 of 5 standing
without it          10 scenes played, party 5 of 5 standing
```

The with-outline run dies at `#1821`'s duplicate fight -- a stat-block
page the outline named, accepted as a scene, carrying the roster of the
encounter before it. Withholding the outline removes that page from the
candidate set, so the party survives the chapter.

So on this chapter the outline is not merely unnecessary to arm three; it
is a net loss to it. That is worth stating carefully -- it is one chapter,
and the outline is 261 clean entries on this module, so the reading is
"its *headings* are a worse signal than the page is", not "outlines are
useless".

What is clearly worse without it is **naming**: with no outline heading to
prefer, a mid-sentence line can become a scene's name, and one did.

## A cross-edition page states nothing this engine can read

Camille's ruling, 2026-12-12:

> *"monster stats and skill DCs are completely different between editions.
> A cross edition ingest needs to use 4e best practices to set DCs, and
> should use appropriate encounter budgets, potentially reflavoring
> unrelated monsters."*

Measured on the 2e module in `modules/`, against a 4e one:

```
marker                    2e module   a 4e module
DC n (4e skill check)             0           143
XP n (4e budget)                  0            63
Level n <role> (4e)               0            70
HD n (2e hit dice)               28             0
AC n (both, but inverted)        77            86
```

**There is nothing to carry over**, and the last row is the trap: 2e AC
*descends*, so a reader that trusts the field imports a strong defence as a
weak one. So four rules for a page that is not this edition's:

1. **Never read a number off it.** The model may say a check is *easy,
   moderate or hard* -- a band is a judgement it can make -- and
   `dc.dc(level, band)` turns that into the figure. A DC is not a
   judgement.
2. **Never read an encounter's size off it.** `story.budget(party_level)`
   sizes it and prints the clamp when it bites.
3. **A creature resolves against the database or it is reflavoured**, via
   `cast_list`'s theme tier and `reflavour`, and the reflavour is recorded
   so a reader can see the fight is not the printed one.
4. **The edition is detectable from the text.** A page carrying hit dice
   and no DC is cross-edition, and nothing has to be told which edition it
   is reading.

**This does not contradict "the printed row wins over a printed table".**
That rule is about a 4e row and a 4e table disagreeing. Across editions
there is no row in this system to win -- deriving a DC is not substituting
for a printed number, it is supplying one the source never gave. The rule
stands, scoped: *the printed row wins within its own edition.*

### The level is equivalent across editions, and is stated per chapter

Camille, 2026-12-12: *"let's just keep level equivalent across editions."*
So a 5th-level party is a 5th-level party in either, and nothing converts.

**The 2e module states it, once per chapter**, in a header block --
Camille's correction, and an earlier note here wrongly said the module
never states a level at all. It does; the pattern that looked for it was
wrong in a way worth recording.

**The label is destroyed and the numbers survive.** The header is set in a
decorative display face and the PDF's own text layer mangles it:

```
'JUS+ +HE fAC+S, BERK'    "JUST THE FACTS, BERK"   -- t becomes +
't. 1 4th to 6th'          "LEVELS: 4th to 6th"
'11, 5thto8th'             "LEVELS: 5th to 8th"
```

That is the same publisher and the same font the planescapeRAG read records
-- *"a decorative font for pull quotes that mis-OCRs `t` as `+`"* -- except
here it is the text layer rather than OCR. Matching the **shape** rather
than the label recovers 8 of the headers; one more is unrecoverable
(`1st to J rd`, where the face ate the *digit*), and two were never found.

**A transliteration beats working around it.** Camille pointed at an OCR
pass over the same book, and `importer.extract_text` splits it on the page
markers it kept:

```
                      PDF text layer   transliteration
pages                            129               129
outline entries                    0               274
'Levels: N to M'                   0                10
'Number of PCs: N to M'            0                10
```

So the label reads cleanly for **all ten chapters** where shape-matching
found eight, and 274 headings arrive where the PDF has no bookmark tree at
all. The lesson generalises past this book: **where a source's own text
layer fights you, a better transliteration is worth more than a cleverer
pattern.**

**`party_level` is per chapter and rises through the module:**

```
p15  1-3    p23  2-4    p33  3-5    p43  4-6    p53  4-6
p63  5-8    p69  5-8    p81  6-9    p91  6-9    p103 7-9
```

`Module.party_level` is one field, so a converted multi-chapter module
either carries the first chapter's level and drifts by six levels, or the
field moves onto the scene. That is a real schema question and is not
answered here.

**None of it is built here yet.** `as_module` writes no DC and gets its
roster from a 4e-shaped regex, so on a 2e module it produces scenes with
no fights rather than wrong fights. That is the safe failure and not the
right one.

## What is measured here, and what is not

**The scored metric is binary: scene against not-a-scene, per page.** On
that, recall is 100% and precision 50%.

**The three-way decision the model actually makes is NOT measured**, and
the attempt is recorded here so the number is not mistaken for a verdict:

```
truth vs said         scene   subblock  reference
scene                    39         25         25   n=89  recall 44%
subblock                 12         12         61   n=85  recall 14%
reference                11          6         16   n=33  recall 48%
                                         67/207 = 32%
```

32% against a 33% chance baseline looks damning and **cannot be read that
way**, because the comparison is unfair by construction: a candidate is
scored against its **page's** label, and the candidates are per *heading*.
A stat-block heading on a continuation page scores `subblock` where
`reference` is arguably right; a sub-block heading on a scene's page scores
`scene`. Even the one striking figure -- 61 of 85 sub-blocks called
`reference` -- is confounded, because continuation pages really do carry
reference material next to sub-blocks.

**So the truth set has to be labelled per candidate before the three-way
means anything**, and that matters rather than being a nicety: a sub-block
is folded into the scene above it, carrying that fight's tactics and
terrain, where reference is discarded. `#1810` is 215 headings lost in
exactly that gap, so "did it fold or did it throw away" is the question
worth scoring.

## The gap to close next, named

**70 of 287 candidates came back with no ruling at all.** A batched call
has no guarantee of one reply per input, and an unruled candidate is
dropped. Recall was 100% here so nothing was lost in this range, but
nothing makes that true in general -- the fix is to re-ask the unruled, and
`Ruled.unruled` counts them so the number is visible rather than inferred.
"""
from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import llm

from . import unscan
from .ground import ground
from .importer import MODULES, kind_of
from .intake import THIN

#: The kinds the model may choose from. A closed list, because the one
#: measurement this tree has on the question says so: asked to judge freely
#: the 7B got 1 of 3 and broke an instruction in its own prompt; handed a
#: closed list and asked to match, 3 of 3 at temperature 0. `#801`.
KINDS = ("combat", "roleplay", "skill_challenge", "rest", "puzzle")

#: What the model is asked, per page. **A verbatim literal, never
#: assembled.** A reflow of word-for-word identical text has flipped this
#: model 5/5 to a different stable answer and does not show in a diff.
#:
#: The heading is asked for **copied exactly** because it is the only part
#: of the answer that can be checked: `ground` either finds it on the page
#: or the boundary is refused. The kind cannot be grounded and is therefore
#: the only thing here taken on trust.
ASK = """\
You are reading one page of a tabletop adventure, in order, to find where
its sections begin.

A section is a place the party goes or a thing that happens to them: a
fight, a conversation, a room, a rest, a test of skill, a puzzle. It is not
a rules table, a stat block, a map key, a credits page or a contents list.

If a new section begins on this page, copy its heading EXACTLY as the page
prints it, and say what kind of section it is:

combat          the characters fight
roleplay        the characters talk to somebody, or look around a place
skill_challenge the characters must pile up successes before failures
rest            the characters stop to recover
puzzle          the characters must work out an answer

Copy the heading letter for letter. Do not tidy it, do not shorten it, do
not write your own. If no new section begins on this page, say so.

Judge the kind by what the page asks the characters to DO, not by the
wording of the heading."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "begins": {"type": "boolean"},
        "heading": {"type": "string"},
        "kind": {"enum": list(KINDS)},
    },
    "required": ["begins"],
}


@dataclass
class Boundary:
    """One scene the model says starts on one page."""

    page: int
    heading: str
    kind: str
    #: The page's own words for the heading, and the edits it took. The
    #: span replaces what the model typed, the way a grounded fact does.
    span: str = ""
    edits: int = 0


@dataclass
class Refused:
    """One proposal that did not survive, and why."""

    page: int
    heading: str
    kind: str
    rule: str
    evidence: str


@dataclass
class Read:
    """What a pass over some pages produced, with its own controls."""

    boundaries: list[Boundary] = field(default_factory=list)
    refused: list[Refused] = field(default_factory=list)
    pages: int = 0
    asked: int = 0
    seconds: float = 0.0
    #: The controls. Counted, never used to gate.
    outline_agreed: int = 0
    outline_had: int = 0
    kind_agreed: int = 0
    kind_had_opinion: int = 0


def page_text(module_id: str, n: int) -> str:
    return "".join(unscan.pages(MODULES, module_id, n, n))


def outline_pages(module_id: str) -> dict[int, str]:
    """`page -> heading` from the stored outline. **A control, not input.**

    This is the data arm two segments on. Here it is only ever compared
    against, so a module with no outline -- which is the case this arm
    exists for -- loses a measurement and nothing else.
    """
    where = MODULES / module_id / "outline.json"
    if not where.exists():
        return {}
    try:
        raw = json.loads(where.read_text())
    except json.JSONDecodeError:
        return {}
    return {int(h["page"]): str(h["title"]) for h in raw
            if isinstance(h, dict) and "page" in h}


def asker(role: llm.Role | None = None) -> Callable[[str], dict]:
    """One page in, one proposal out. Returns `{}` when the model is away.

    A dead server stalls the read rather than crashing it, which is the
    same contract `intake.classifier` has and for the same reason -- a
    streaming build is asking while a party is playing.
    """
    from . import llm

    use: llm.Role = role if role is not None else llm.Role(
        model="qwen2.5:7b-instruct", temperature=0.0, max_tokens=250,
        num_ctx=8192, seed=7)

    def ask(text: str) -> dict:
        try:
            return llm.structured(
                use,
                [
                    {"role": "system", "content": ASK},
                    {"role": "user", "content": "THE PAGE:\n\n" + text},
                ],
                SCHEMA,
                tag="propose",
            )
        except llm.NoModel:
            return {}

    return ask

def read_pages(module_id: str, pages: list[int], *,
               ask: Callable[[str], dict] | None = None,
               say: bool = True) -> Read:
    """Ask the model where the scenes are, and ground every answer.

    `ask` is injectable so the filtering below can be exercised with no
    server -- `story/CLAUDE.md` requires any feature on the model path to
    have an answer for the path without one.
    """
    import time

    ask = ask or asker()
    out = Read()
    control = outline_pages(module_id)
    for n in pages:
        text = page_text(module_id, n)
        if len(text.strip()) < 200:
            continue
        out.pages += 1
        started = time.monotonic()
        got = ask(text)
        out.seconds += time.monotonic() - started
        out.asked += 1
        if not got.get("begins"):
            continue
        heading = str(got.get("heading", "")).strip()
        kind = str(got.get("kind", "")) or "roleplay"
        if not heading:
            out.refused.append(Refused(
                n, "", kind, "no-heading",
                "said a section begins and copied no heading"))
            continue
        found = ground(heading, text)
        if found is None:
            # **The one defence against invented structure.** A heading the
            # page does not contain is a boundary nobody printed.
            out.refused.append(Refused(
                n, heading, kind, "heading-not-on-the-page",
                f"no span within {heading!r} at any edit budget"))
            continue
        span, edits = found
        out.boundaries.append(Boundary(n, heading, kind, span, edits))

        # -- the controls, counted and never consulted
        if n in control:
            out.outline_had += 1
            if ground(control[n], span) or ground(span, control[n]):
                out.outline_agreed += 1
        said = kind_of(heading)
        if said:
            out.kind_had_opinion += 1
            out.kind_agreed += said == kind
        if say:
            mark = "=" if n in control else " "
            print(f"    p{n:<4}{mark} {kind:<16} {span[:46]}", flush=True)
    return out


# ---------------------------------------------------------------------------
# Propose, then adjudicate. The second attempt, and the one that works.
#
# `read_pages` above asks the model to JUDGE -- "does a section begin on this
# page" -- and it answered no on 12 of 14 pages, finding 1 boundary where a
# hand-labelled chapter has 7. That is this tree's measured weak mode for
# this model: judging freely, 1 of 3; matching a closed list, 3 of 3.
#
# Scored against that hand-labelled chapter, the two existing arms fail in
# opposite directions:
#
#     arm two, outline + kind_of    recall 100%   precision 58%
#     arm three, model judges        recall  14%   precision 100%
#
# **So the heuristic already finds everything and the model's job is
# precision.** That is the planescapeRAG pattern -- a generous candidate
# finder, then the model ruling on each candidate from a closed action set --
# and it is a filtering task rather than a search.
# ---------------------------------------------------------------------------

#: What the model may do with one candidate.
ACTIONS = ("scene", "subblock", "reference")

#: The subdirectory this arm writes, stamped into every module it builds.
#:
#: **Named, because it was written twice as a literal and `intake.where`
#: defaulted to the other arm's.** That combination is `#1828`: the
#: publish path could not see anything this arm wrote, and `reload`
#: swapped arm two's module into a live arm-three campaign instead. A
#: caller that needs the directory asks for this rather than spelling it.
ARM = "v3"

#: Asked of a page whose scene the classifier read as a fight, when the
#: regex found no roster. **A verbatim literal.**
#:
#: `intake.roster_in` is a regex shaped for a 4e stat block -- a count, a
#: creature name, a map-key letter, under `SETUP`. A 2e page states its
#: opposition in prose, so the regex finds nothing and the scene cannot
#: become `combat` even though the model read it as one. Measured on the 2e
#: module: **8 of its 45 scenes** were refused that way. `#1834`.
#:
#: **It asks which creatures and how many, and nothing else.** That is the
#: cross-edition rule and it is not caution: a 2e page states AC that
#: *descends*, so the field looks importable and is inverted, and hit dice
#: are not levels. Camille's ruling:
#:
#: > *"A cross edition ingest needs to use 4e best practices to set DCs,
#: > and should use appropriate encounter budgets, potentially reflavoring
#: > unrelated monsters."*
#:
#: So a count of bodies is the only number taken from the page. The level
#: comes from the module, the size from `story.budget`, and the creature
#: from `cast_list`'s three tiers -- which already do exactly what Camille
#: asked for here: *"match the monster by name first ... If no match then
#: try to find something similar (by type?) like demon -> demon. If
#: nothing, then just find something in band and adapt it"*. That is tier
#: 1, tier 2 on the `origin` column, and tier 3 with `reflavour`, and an
#: out-of-band named creature is re-levelled by `monster_math.adjust_level`
#: within the DMG's own +/-5 reach before anything is substituted.
ROSTER_ASK = """\
You read one page of a tabletop adventure and list the creatures the
characters will FIGHT on it.

For each kind of creature, give its name exactly as the page spells it and
how many of them there are.

Only creatures that fight the characters. Not the characters themselves,
not people they talk to, not creatures the page merely mentions, not an
example in a rules note.

If the page names no creatures to fight, give an empty list. Do not invent
one to fill the gap.

Give the COUNT and nothing else numeric. Ignore hit dice, armour class,
damage and level -- those numbers do not mean here what they meant in the
book this page came from."""

#: **No `minItems`**, deliberately, and this is the one place in the tree
#: where that is the right call rather than the bug `#1824` was. An empty
#: answer here is informative: it says the page names nobody to fight,
#: which means the classifier was wrong about the scene. Forcing a row
#: would turn that into an invented creature, and `#1831` measured what
#: forcing an answer out of this model costs. The caller records the empty
#: answer instead.
ROSTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "creatures": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "count": {"type": "integer"},
                },
                "required": ["name", "count"],
            },
        },
    },
    "required": ["creatures"],
}


#: A trailing parenthetical on a creature name: the edition's own
#: shorthand. 4e puts a map-key letter there, 2e puts the stat block.
_TRAILING_CODE = re.compile(r"\s*\([^()]*\)\s*$")


def roster(role: llm.Role | None = None) -> Callable[[str], list[dict]]:
    """A page-to-roster reader, for a page the 4e regex cannot read.

    Returns `[{"count": n, "name": str}]` -- the shape `intake.roster_in`
    returns and `module.parse` accepts -- or `[]` when the page names
    nobody to fight.

    **Every name is grounded against the page.** A creature the page does
    not spell is refused, which is the same defence this arm applies to a
    proposed heading: a claim that will not ground is a discard, not a
    stored fact. Without it a model that paraphrases "orcs" as "orc
    warriors" would quietly invent a creature the adventure never named,
    and `cast_list` would then resolve the invention.

    **The regex's own bounds are kept** -- 1 to 20 of a kind, at most six
    kinds. They are measured guards rather than taste: a count outside
    that band is almost always a page number caught by accident, and a
    roster longer than six is a budget nothing can field.
    """
    from . import llm

    use: llm.Role = role if role is not None else llm.Role(
        model="qwen2.5:7b-instruct", temperature=0.0, max_tokens=500,
        num_ctx=8192, seed=7)

    def read(body: str) -> list[dict]:
        if not body.strip():
            return []
        try:
            got = llm.structured(
                use,
                [
                    {"role": "system", "content": ROSTER_ASK},
                    {"role": "user", "content": f"THE PAGE:\n\n{body}"},
                ],
                ROSTER_SCHEMA,
                tag="propose-roster",
            )
        except llm.NoModel:
            # A dead server leaves the scene as the page had it, the same
            # answer `intake.classifier` gives. It does not crash a run.
            return []
        out: list[dict] = []
        for item in got.get("creatures") or ():
            name = " ".join(str(item.get("name", "")).split())
            try:
                count = int(item.get("count", 0))
            except (TypeError, ValueError):
                continue
            if len(name) < 3 or not 1 <= count <= 20:
                continue
            # **Grounded before the parenthetical is stripped**, so the
            # check is against what the page actually spells.
            if ground(name, body) is None:
                continue
            # **A trailing parenthetical is the edition's shorthand, not
            # part of the name.** A 2e page spells a creature with its stat
            # block attached -- its hit dice, its class-and-alignment code
            # -- and handing that to `cast_list.find_by_name` resolves
            # nothing. The 4e path strips the same thing: `ROSTER` captures
            # the map-key letter in its own group and `roster_in` drops it.
            #
            # Measured on the 2e module, two of the first four rosters read
            # came back carrying one. Stripped here rather than asked for
            # in the prompt, because *"its name exactly as the page spells
            # it"* is the instruction that makes the model honest and the
            # page does spell it that way.
            bare = _TRAILING_CODE.sub("", name).strip(" -,:")
            if len(bare) >= 3:
                name = bare
            out.append({"count": count, "name": name})
            if len(out) == 6:
                break
        return out

    return read


#: Asked per candidate, in a batch. **A verbatim literal.**
#:
#: The candidate is handed over with its page's opening text, because that is
#: what separates the three actions: a scene opens with prose addressed to
#: the party, a sub-block continues the scene above it, and reference matter
#: is a table, a stat block or front matter.
RULE = """\
You are sorting the headings of a tabletop adventure.

For each heading you are given the text that follows it on the page. Decide
what the heading is:

scene      a place the party goes or a thing that happens to them. The text
           after it sets up something for them to do.
subblock   part of the scene above it, not a place of its own. Tactics for
           monsters already fielded, the features of a room already
           entered, what happens after an encounter already run, a
           conclusion.
reference  not played at all. A contents list, a summary of what is coming,
           an introduction for the person running the game, a stat block, a
           rules table, a map label, a credits or cover page.

When it is a scene, also say what kind:

combat          the characters fight
roleplay        the characters talk to somebody, or look around a place
skill_challenge the characters pile up successes before failures
rest            the characters stop to recover
puzzle          the characters work out an answer

Judge by what the text asks the characters to DO. A heading that merely
POINTS at a section elsewhere is reference, not a scene."""

BATCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rulings": {
            "type": "array",
            # **`minItems` is the whole of `#1824`'s fix**, and without it
            # `{"rulings": []}` validated -- so a batch the model declined
            # satisfied the schema and nothing retried. Measured over one
            # chapter: **80 of 287 candidates (28%) lost**, in eight whole
            # batches, all-or-nothing.
            #
            # Attributed rather than assumed, because the first attempt
            # changed the prompt as well and the prompt turned out to be
            # doing nothing:
            #
            #     batch that failed       RULE as is   RULE + a clause
            #     schema as is                     0                 0
            #     minItems: 1                     10                10
            #
            # So the schema ships alone and `RULE` stays byte-identical --
            # it is a measured literal, and the clause moved 30 of the 207
            # rulings that were already being made. `#1820` holds that
            # clause as a candidate wanting a bigger labelled set.
            #
            # **`1` and not `len(batch)`**: 1 is what was measured, and it
            # was sufficient -- 287 of 287 ruled, no partial batch. The
            # stronger per-call form states the real requirement and is
            # unmeasured, so the residue is *recorded* instead; see
            # `adjudicate`.
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "action": {"enum": list(ACTIONS)},
                    "kind": {"enum": list(KINDS)},
                },
                "required": ["n", "action"],
            },
        },
    },
    "required": ["rulings"],
}


@dataclass
class Candidate:
    """One thing that might be a heading. Proposed cheaply, ruled on dearly."""

    page: int
    text: str
    #: Where it came from, so a reader can see which finder earns its keep.
    finder: str
    #: The outline's nesting depth, or -1. **A feature shown to the model,
    #: never a gate** -- measured, it does not port: one module on disk is
    #: flat at depth 0 and another keeps its content at depth 3.
    depth: int = -1
    after: str = ""


#: A line that might be a heading, judged typographically rather than by
#: vocabulary. **Generous on purpose**: a false positive costs one slot in a
#: batched model call, where a false negative costs a whole scene.
HEADINGISH = re.compile(
    r"^[ \t]*("
    r"[A-Z][A-Za-z'\u2019\u2013\u2014:,\- ]{2,58}"   # Title Case or a phrase
    r"|[A-Z][A-Z0-9'\u2019\u2013\u2014:,\- ]{2,58}"  # ALL CAPS
    r")[ \t]*$",
    re.M,
)


def typographic(text: str, page: int) -> list[Candidate]:
    """Candidate headings from the shape of the page, not its words.

    No publisher vocabulary at all, which is the point: `kind_of`'s dialect
    is what `#1796` is about. This finds short standalone lines and lets the
    model decide, so a new edition costs nothing here.
    """
    out = []
    for m in HEADINGISH.finditer(text):
        line = m.group(1).strip()
        if len(line.split()) > 9 or line.isdigit():
            continue
        after = text[m.end():m.end() + 420].strip()
        if len(after) < 40:
            continue
        out.append(Candidate(page, line, "typographic", -1, after))
    return out


def candidates(module_id: str, pages: list[int], *,
               use_outline: bool = True) -> list[Candidate]:
    """Every plausible heading, from both finders, deduplicated.

    Two finders with different biases, which is the planescapeRAG lesson:
    its heuristic surfaced the groupings its model missed and vice versa, so
    the two were complementary rather than redundant. Here the outline is
    precise and shallow, and the typographic pass is broad and noisy.
    """
    out: list[Candidate] = []
    control = outline_pages(module_id)
    where = MODULES / module_id / "outline.json"
    # **`use_outline=False` is the drop-in case, not a degraded one.** Arm
    # two reads the outline and nothing else, so a source with none -- any
    # `.txt` or `.md`, and any PDF whose outline was never built -- gives it
    # zero scenes. This is the one thing arm three can do that arm two
    # structurally cannot, so it has to be runnable on its own.
    if use_outline and where.exists():
        try:
            raw = json.loads(where.read_text())
        except json.JSONDecodeError:
            raw = []
        for h in raw:
            n = int(h.get("page", -1))
            if n in pages:
                text = page_text(module_id, n)
                got = ground(str(h.get("title", "")), text)
                after = ""
                if got:
                    at = text.find(got[0])
                    after = text[at + len(got[0]):at + len(got[0]) + 420].strip()
                out.append(Candidate(n, str(h.get("title", "")), "outline",
                                     int(h.get("depth", -1)), after))
    for n in pages:
        out += typographic(page_text(module_id, n), n)
    seen: set[tuple[int, str]] = set()
    uniq = []
    for c in out:
        key = (c.page, " ".join(c.text.split()).lower())
        if key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    del control
    return uniq


@dataclass
class Ruled:
    """What the adjudicating pass decided, with its controls."""

    scenes: dict = field(default_factory=dict)      # page -> kind, pass A
    #: `page -> kind` from the second, single-purpose pass. Preferred over
    #: `scenes` wherever it has an answer.
    kinds: dict = field(default_factory=dict)
    actions: dict = field(default_factory=dict)     # action -> count
    calls: int = 0
    seconds: float = 0.0
    refused: list = field(default_factory=list)
    #: Every ruling, per candidate: `(page, heading, action, kind)`.
    #:
    #: **Kept because counts cannot score a three-way decision.** The first
    #: measurement of this pass graded scene-vs-not-scene and nothing else,
    #: so a `subblock` ruled `reference` counted as correct -- and those two
    #: are not interchangeable: a sub-block is folded into the scene above
    #: it, carrying that fight's tactics and terrain, where reference is
    #: discarded. `#1810` is 215 headings lost in exactly that gap.
    rulings: list = field(default_factory=list)
    #: Headings the model called a label every chapter has. `#1830`.
    parts: set[str] = field(default_factory=set)
    #: How many rulings came off a checkpoint rather than the model.
    resumed: int = 0
    #: Why the run ended early, or `""`.
    stopped: str = ""
    #: Candidates the model returned **no ruling for**. Measured, because a
    #: batched call has no guarantee of one reply per input: on the first
    #: live run 80 of 287 came back unruled and were silently dropped. An
    #: unruled candidate that was a scene is a lost scene, so this number
    #: has to be visible rather than inferred from arithmetic.
    unruled: int = 0


def ruler(role: llm.Role | None = None,
          ) -> Callable[[list[Candidate]], list[dict]]:
    """A batched adjudicator. One call per batch, `{}` when the model is away."""
    from . import llm

    use: llm.Role = role if role is not None else llm.Role(
        model="qwen2.5:7b-instruct", temperature=0.0, max_tokens=900,
        num_ctx=8192, seed=7)

    def rule(batch: list[Candidate]) -> list[dict]:
        lines = []
        for i, c in enumerate(batch, 1):
            depth = "" if c.depth < 0 else f" [outline depth {c.depth}]"
            lines.append(f"{i}. HEADING: {c.text}{depth}\n"
                         f"   TEXT AFTER IT: {c.after[:360]}")
        try:
            got = llm.structured(
                use,
                [
                    {"role": "system", "content": RULE},
                    {"role": "user", "content": "\n\n".join(lines)},
                ],
                BATCH_SCHEMA,
                tag="propose-rule",
            )
        except llm.NoModel:
            return []
        return list(got.get("rulings") or ())

    return rule


#: **A verbatim literal.** Measured on the 14B, 74 repeated headings in six
#: books: 41 of 43 standing labels found. `#1830`.
SAME = """\
You are sorting the headings of a tabletop adventure. One heading is printed several times in the book. You are shown each place it appears and the text after it.

Which is it?

name  it names one particular place, person, group or event in this story, and the book comes back to that same one
part  it is a standing label the book uses again and again for a part of a chapter or of an encounter, and the text after it is about something different each time

Reply with only JSON: {"about": what each place is about, in a few words, "answer": "name" or "part"}"""  # noqa: E501

SAME_SCHEMA: dict[str, Any] = {
    "type": "object", "required": ["about", "answer"],
    "properties": {"about": {"type": "string", "maxLength": 300},
                   "answer": {"enum": ["name", "part"]}}}

#: Pages a heading must be on before it is asked about. **Not lower**: at two
#: it is mostly a contents list and the chapter it points at, and the model
#: called 8 of 31 of those a standing label.
REPEATS = 3

#: How many of its places are shown.
_SHOWN = 4


def same_heading(role: llm.Role) -> Callable[[list[Candidate]], str]:
    """Asks once about a heading printed all over the book. `#1830`.

    `"part"` for a label every chapter has, `"name"` for one place or person
    the book comes back to, `""` when no model answers.
    """
    from . import llm

    def ask(places: list[Candidate]) -> str:
        some = places
        if len(places) > _SHOWN:
            some = [places[round(i * (len(places) - 1) / (_SHOWN - 1))]
                    for i in range(_SHOWN)]
        try:
            got = llm.structured(role, [
                {"role": "system", "content": SAME},
                {"role": "user", "content": f"HEADING: {places[0].text}\n\n"
                 + "\n\n".join(f"PAGE {c.page}:\n{c.after[:300] or '(nothing)'}"
                               for c in some)},
            ], SAME_SCHEMA, tag="propose-same")
        except llm.NoModel:
            return ""
        return str(got.get("answer", ""))

    return ask


def _plain(text: str) -> str:
    return " ".join(text.split()).lower().strip(" .:")


def repeated(cands: list[Candidate]) -> dict[str, list[Candidate]]:
    """Outline headings on `REPEATS` pages or more, one candidate a page."""
    by: dict[str, dict[int, Candidate]] = {}
    outlined = set()
    for c in cands:
        by.setdefault(_plain(c.text), {}).setdefault(c.page, c)
        if c.finder == "outline":
            outlined.add(_plain(c.text))
    return {text: [at[n] for n in sorted(at)] for text, at in by.items()
            if text in outlined and len(at) >= REPEATS}


def _headed(text: str, page: str) -> bool:
    """Is this heading on the page? A line of its own is enough.

    `ground` refuses anything under its floor, which is right for a fact and
    refused every one-word heading. `#1890`.
    """
    want = _plain(re.sub(r"^[#>*\s]+", "", text).strip("*_ "))
    return (bool(want) and any(
        want == _plain(re.sub(r"^[#>*\s]+", "", line).strip("*_ "))
        for line in page.splitlines())) or ground(text, page) is not None


def _ckey(c: Candidate) -> str:
    """A candidate's identity for the checkpoint.

    **Keyed on the page and the folded text, never on an index.** An index
    resumes wrongly and silently the moment candidate generation changes;
    a key that does not match simply gets ruled again, which is safe.
    """
    return f"{c.page}:{' '.join(c.text.split()).lower()}"


def _resume(path: Any) -> tuple[dict, dict]:
    """Rulings and kinds already on disk. `({key: row}, {page: kind})`."""
    done: dict[str, dict] = {}
    kinds: dict[int, str] = {}
    if path is None or not path.exists():
        return done, kinds
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            # A half-written last line is what a kill leaves. Skip it; the
            # candidate it belonged to is simply ruled again.
            continue
        if row.get("what") == "kind":
            kinds[int(row["page"])] = str(row["kind"])
        elif row.get("key"):
            done[str(row["key"])] = row
    return done, kinds


def _groups(path: Any) -> dict[str, str]:
    """What was already answered about repeated headings."""
    out: dict[str, str] = {}
    if path is None or not path.exists():
        return out
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("what") == "group":
            out[str(row["text"])] = str(row["answer"])
    return out


def adjudicate(module_id: str, pages: list[int], *,
               rule: Callable[[list[Candidate]], list[dict]] | None = None,
               classify: Callable[[str], str] | None = None,
               same: Callable[[list[Candidate]], str] | None = None,
               use_outline: bool = True,
               checkpoint: Any = None, budget: float = 0.0,
               per: int = 10, say: bool = True) -> Ruled:
    """Propose candidates cheaply, then have the model rule on each.

    **`classify` is a SECOND pass and the kind comes from it, not from the
    batched ruling.** Measured: asking for the action and the kind together,
    ten candidates to a call and 360 characters of context each, got the
    kind right on 2 of 7 -- against 7 of 7 for the regex it was meant to
    beat. A single-purpose classifier over the whole page scores MCC +0.612
    on the same question. So the batched call answers one three-way
    question and nothing else, which is the "keep each call narrow"
    principle the planescapeRAG read turned up.

    **The model never searches.** It is handed a numbered list and an action
    set of three, which is the task this tree measured it at 3 of 3 rather
    than the one it measured at 1 of 3.

    One scene per page is kept -- the first the model calls a scene -- which
    is a real limitation and not a claim: a page holding two scenes loses
    one. Recorded here rather than discovered later.

    **`same` is asked once about each heading printed all over the book**, and
    a label every chapter has is folded into the scene above it wherever it
    stands. Judged one at a time, 20 of one book's came back as places. The
    model still decides; there is no list of words. `#1830`.

    `checkpoint` is a JSONL appended to **as each batch lands**, and read
    on start to skip what is already ruled. A 129-page module is about two
    and a half hours of model time, and the first version of this held
    every ruling in memory and wrote nothing until it returned -- which is
    `scripts/ingest.py`'s own flaw, where a run killed partway loses
    everything it extracted. A resumed run costs only the batches it had
    not reached.

    `budget` is a wall-clock ceiling in seconds, checked between batches.
    It stops rather than raising, so a partial run is still a resumable
    one. `0` is no ceiling.
    """
    import time

    rule = rule or ruler()
    out = Ruled()
    cands = candidates(module_id, pages, use_outline=use_outline)
    done, out.kinds = _resume(checkpoint)
    if done or out.kinds:
        out.resumed = len(done)
        if say:
            print(f"    resuming: {len(done)} candidate(s) and "
                  f"{len(out.kinds)} kind(s) already on disk", flush=True)
    opened = None
    if checkpoint is not None:
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        opened = checkpoint.open("a")
    asked = _groups(checkpoint)
    for text, places in (repeated(cands) if same else {}).items():
        if text not in asked and same is not None and (said := same(places)):
            asked[text] = said
            if opened is not None:
                opened.write(json.dumps(
                    {"what": "group", "text": text, "answer": said}) + "\n")
                opened.flush()
    out.parts = {text for text, said in asked.items() if said == "part"}

    def settled(c: Candidate, action: str) -> str:
        return ("subblock" if action == "scene"
                and _plain(c.text) in out.parts else action)

    # **Replay what is on disk before asking for anything.** A resumed run
    # has to reach the same `scenes` the first run had, or the module it
    # builds depends on where the kill happened.
    for c in cands:
        row = done.get(_ckey(c))
        if row is None:
            continue
        action = settled(c, str(row.get("action", "")))
        out.actions[action] = out.actions.get(action, 0) + 1
        out.rulings.append((c.page, c.text, action, str(row.get("kind") or "")))
        if action == "scene":
            if not _headed(c.text, page_text(module_id, c.page)):
                out.refused.append((c.page, c.text, "heading-not-on-the-page"))
            else:
                out.scenes.setdefault(c.page, str(row.get("kind")
                                                  or "roleplay"))

    silent: list[Candidate] = []

    def turns() -> Iterator[list[Candidate]]:
        """Every batch, and then whatever got no answer once more: one slow reply
        took ten headings, and the scenes under them, out of a book. #2353."""
        for at in range(0, len(cands), per):
            if batch := [c for c in cands[at:at + per] if _ckey(c) not in done]:
                yield batch
        # Not when nothing answers at all.
        left = silent[:] if done else []
        for at in range(0, len(left), per):
            del silent[:len(left[at:at + per])]
            yield left[at:at + per]

    wall = time.monotonic()
    for at, batch in enumerate(turns()):
        if budget and time.monotonic() - wall > budget:
            out.stopped = "budget"
            if say:
                print(f"    stopping: {budget:.0f}s budget spent, "
                      f"{len(done)} candidate(s) ruled. Resumable.",
                      flush=True)
            break
        started = time.monotonic()
        rulings = rule(batch)
        out.seconds += time.monotonic() - started
        out.calls += 1
        answered = set()
        for r in rulings:
            try:
                i = int(r.get("n", 0)) - 1
            except (TypeError, ValueError):
                continue
            if not 0 <= i < len(batch):
                continue
            answered.add(i)
            c = batch[i]
            said = str(r.get("action", ""))
            action = settled(c, said)
            out.actions[action] = out.actions.get(action, 0) + 1
            out.rulings.append((c.page, c.text, action,
                                str(r.get("kind") or "")))
            done[_ckey(c)] = {"key": _ckey(c), "action": said,
                              "kind": str(r.get("kind") or "")}
            if opened is not None:
                opened.write(json.dumps(done[_ckey(c)]) + "\n")
                opened.flush()
            if action != "scene":
                continue
            # **Grounded before it is kept.** A heading the page does not
            # carry is a boundary nobody printed.
            if not _headed(c.text, page_text(module_id, c.page)):
                out.refused.append((c.page, c.text, "heading-not-on-page"))
                continue
            out.scenes.setdefault(c.page, str(r.get("kind") or "roleplay"))
            if classify is not None and c.page not in out.kinds:
                said = classify(page_text(module_id, c.page))
                if said:
                    out.kinds[c.page] = said
                    if opened is not None:
                        opened.write(json.dumps(
                            {"what": "kind", "page": c.page,
                             "kind": said}) + "\n")
                        opened.flush()
        # **A candidate nobody ruled on is a discard, so it is recorded.**
        # This used to be the count alone, which is how 28% of one
        # chapter's candidates went missing without a single finding
        # printed -- `Ruled.unruled` said "80" and no line said which or
        # why. `minItems` above should make this branch dead; recording it
        # is what makes that claim checkable rather than assumed, and it
        # is the same discipline every other drop in this arm follows.
        # `#1824`.
        silent += [c for i, c in enumerate(batch) if i not in answered]
        if say:
            print(f"    batch {at + 1:>3}  {len(out.scenes)} scene(s) "
                  f"so far  {out.seconds:.0f}s", flush=True)
    out.refused += [(c.page, c.text, "the model returned no ruling for this "
                     "candidate, asked twice" if done else "no model answered")
                    for c in silent]
    out.unruled = len(silent)
    if opened is not None:
        opened.close()
    return out


def _duplicate_of_previous(foes: list[dict], before: list[dict]) -> bool:
    """Is this roster the one the previous scene already fielded?

    **A stat-block page restates the roster of the encounter above it**, and
    a candidate accepted there becomes a second copy of that fight. Played,
    that is not a thin phantom: the party fights it twice back to back with
    no rest and the resource carry-over kills them. `#1821`.

    Compared on the folded creature names and the counts, so a page that
    reprints the same list is caught and a genuinely new fight that happens
    to reuse one creature is not.
    """
    if not foes or not before:
        return False

    def shape(rows: list[dict]) -> set[tuple[str, int]]:
        return {(" ".join(str(r.get("name", "")).split()).lower(),
                 int(r.get("count", 0))) for r in rows}

    mine, theirs = shape(foes), shape(before)
    if not mine or not theirs:
        return False
    # Every line of this roster already appeared in the one before it.
    return mine <= theirs


#: An adventure's own statement of what level its chapter is for.
#:
#: Written `Levels: 1st to 3rd.` and, in a transliterated source, bolded --
#: `**Levels:** 1st to 3rd.` -- so the `\**` after the colon is load-bearing
#: and its absence is why a first attempt at this matched **1 of 10**
#: chapters. The colon is required: without it `"an F2,T3 is a multiclassed
#: 2nd-level"` matches, which is a rules note about character classes and
#: not a chapter's band.
LEVEL_BAND = re.compile(
    r"\blevels?\s*:\**\s*(\d+)\s*(?:st|nd|rd|th)?\s*"
    r"(?:to|through|[-\u2013])\s*\**\s*(\d+)", re.I)


def level_bands(module_id: str) -> list[tuple[int, int, int]]:
    """`(page, low, high)` per chapter, read off the pages' own label.

    **Derived, never hand-written.** The first version of this was a
    `levels.json` produced by a scratchpad script, which is the fault
    `#1833` is about: a figure nobody can reproduce. Reading it from the
    pages makes it a property of the adventure instead of a property of
    the session that imported it.
    """
    out: list[tuple[int, int, int]] = []
    for page in sorted(int(p.stem)
                       for p in (MODULES / module_id / "pages").glob("*.txt")):
        text = " ".join(page_text(module_id, page).split())
        got = LEVEL_BAND.search(text)
        if not got:
            continue
        low, high = int(got.group(1)), int(got.group(2))
        if 1 <= low <= high <= 30:
            out.append((page, low, high))
    return out


_TH = r"(?P<low>\d{1,2}) ?(?:st|nd|rd|th)"
#: Whom an adventure says it is for. A person of some level in it is not that, nor is a
#: hero somebody brings: each shape names the characters together with the adventure.
_FOR = (
    re.compile(r"\b(?:adventures?|designed)\b[^.]{0,60}? for \b[^.]{0,60}?"
               r"\b(?:characters?|pcs|heroes)\)? (?:of|from|at)(?: the)? "
               r"(?:levels? (?P<n>\d{1,2})\b|" + _TH + r")", re.I),
    re.compile(r"\b(?:adventures?|designed)\b[^.]{0,60}? for \b[^.]{0,40}?\b" + _TH
               + r"[- ](?:[^.]{0,20}?)level[^.]{0,30}?\b(?:characters?|pcs|heroes)\b", re.I),
    re.compile(r"\badventures?\b[^.]{0,60}?\btakes?\b[^.]{0,60}?\b(?:characters?|pcs|"
               r"heroes)\)? from (?:levels? (?P<n>\d{1,2})\b|" + _TH + ")", re.I),
)


def starts_at(texts: Iterable[str]) -> int:
    """The level the heroes begin at, off the first page that says so. 0 when none does.

    A book of several chapters says it at the head of each, and the first is where play
    begins. #2550.
    """
    for text in texts:
        flat = " ".join(text.split())
        found = [(got.start(), next(int(v) for v in got.groupdict().values() if v))
                 for shape in _FOR if (got := shape.search(flat))]
        if band := LEVEL_BAND.search(flat):
            found.append((band.start(), int(band[1])))
        if found and 1 <= min(found)[1] <= 30:
            return min(found)[1]
    return 0


def begins_at(module_id: str) -> int:
    """`starts_at`, for the pages of one imported book."""
    return starts_at(page_text(module_id, page) for page in sorted(
        int(p.stem) for p in (MODULES / module_id / "pages").glob("*.txt")))


def pitch_for(page: int, bands: list[tuple[int, int, int]]) -> int:
    """The level a scene starting on `page` is pitched at. 0 when unknown.

    **The midrange of its chapter's band**, on Camille's ruling:

    > *"Use the midrange of the level band for clamping monster level. Then
    > at runtime select based on the budget for the party."*

    So a chapter written for 1st to 3rd pitches its creatures at 2 and a
    chapter written for 6th to 9th pitches them at 7. The band's **low**
    end was what an earlier pass recorded, which under-levels every fight
    in a chapter by one or two.

    A scene belongs to the last chapter that opened at or before its first
    page -- the chapters are a partition of the book and a scene cannot
    start before the chapter it is in.
    """
    found = 0
    for at, low, high in bands:
        if at <= page:
            found = (low + high) // 2
        else:
            break
    return found


def as_module(module_id: str, ruled: Ruled, pages: list[int]) -> dict:
    """A loadable module from what the adjudicating pass accepted.

    Same rules as `intake.skeleton`, for the same measured reasons: only
    `roleplay` loads carrying nothing, no field is written as a default
    because the loader's per-kind check is a truthiness test, ids are
    deduped deterministically, and the scenes are chained in page order so
    nothing is orphaned.

    **A kind is only written when its required fields can be grounded.** The
    model calls four of seven scenes `combat` here, and a combat scene with
    no roster does not load -- so the kind is dropped to `roleplay` and the
    reason is recorded rather than the module being made unloadable.
    """
    from .intake import roster_in

    chosen = sorted(ruled.scenes)
    if not chosen:
        return {"id": module_id, "party_level": begins_at(module_id) or 1, "party_size": 5,
                "start": "", "scenes": [], "_arm": ARM}

    # **The chapter bands, read once.** Empty for a module whose pages
    # state no band, which is every 4e one -- so `pitch_for` returns 0
    # and the scene says nothing about its level, exactly as before.
    bands = level_bands(module_id)
    scenes: list[dict] = []
    #: slug -> the page the surviving copy came from. `#1829`.
    seen: dict[str, int] = {}
    #: `(dropped page, kept page, slug)` for every summary copy folded.
    folded: list[tuple[int, int, str]] = []
    notes: list[tuple[int, str]] = []
    #: The roster the last accepted fight fielded, for the duplicate check.
    last_foes: list[dict] = []
    for i, n in enumerate(chosen):
        end = (chosen[i + 1] - 1) if i + 1 < len(chosen) else max(pages)
        base = _slug_for(ruled, n) or f"page-{n}"
        if base in seen:
            # **The later copy wins and the earlier is dropped**, which is
            # `importer._unsummarise`'s rule carried across. `#1829`: an
            # adventure's front matter summarises the sessions that follow
            # **using the same headings**, so the heading appears once in
            # the summary and again where it genuinely is the scene. This
            # loop walks pages in order, so the earlier is the summary.
            #
            # Suffixing it `-2` instead made **both** playable, which is
            # what that issue measured: a player dropped into the first
            # gets the DM's own chapter overview narrated at them as
            # though it were a place they had walked into.
            #
            # Dropping from `scenes` is safe because the chain is built
            # from the final list below, by `pairwise` -- so removing a
            # link repairs the chain rather than orphaning anything, which
            # is fatal at load.
            #
            # **Neither copy is told from the other by its words**, and
            # nothing here tries: when two carry the same slug, taking the
            # later one is right whichever is which.
            folded.append((seen[base], n, base))
            scenes[:] = [s for s in scenes if s["id"] != base]
        seen[base] = n
        sid = base
        scene: dict = {
            "id": sid,
            "kind": THIN,
            "name": _name_for(ruled, n) or f"Page {n}",
            "_pages": f"{n}-{max(end, n)}",
            "exits": [],
        }
        # **The level this scene is pitched at**, from the midrange of
        # its chapter's band. Camille: *"select candidate monsters at
        # build, and how many of each at runtime"* -- so this decides
        # which creatures are eligible and the budget stays the party's.
        # Omitted rather than written as 0, because the loader's
        # per-kind field test is a truthiness test and `"level": 0`
        # reads as "the party's" anyway. `#1836`.
        pitch = pitch_for(n, bands)
        if pitch:
            scene["level"] = pitch
        want = ruled.kinds.get(n, ruled.scenes.get(n, THIN))
        if want == "combat":
            foes = roster_in(page_text(module_id, n))
            if not foes:
                notes.append((n, "read as combat, no roster the page states"))
            elif _duplicate_of_previous(foes, last_foes):
                # **Refused rather than fielded.** `#1821`: the fight the
                # page before already ran, run a second time, killed a
                # party in a played module.
                notes.append((n, "read as combat, and its roster is the "
                                 "previous scene's -- a stat-block page "
                                 "restating the fight above it"))
            else:
                scene["kind"] = "combat"
                scene["foes"] = foes
                last_foes = foes
        elif want and want != THIN:
            notes.append((n, f"read as {want}, which needs fields no pass "
                              f"grounds yet"))
        scenes.append(scene)

    for a, b in itertools.pairwise(scenes):
        a["exits"] = [b["id"]]
        # A dropped copy's pages go to the scene before it, or nothing on
        # them is ever read. `#1889`.
        lo, at = (int(s["_pages"].split("-")[0]) for s in (a, b))
        a["_pages"] = f"{lo}-{max(lo, at - 1)}"
    return {
        "id": module_id, "party_level": begins_at(module_id) or 1, "party_size": 5,
        "start": scenes[0]["id"], "scenes": scenes, "_arm": ARM,
        "_kind_not_grounded": [{"page": n, "why": w} for n, w in notes],
        # **Printed, not silent.** A fold removes a scene the adjudicator
        # accepted, and `story/CLAUDE.md` is explicit that a silent cap
        # reads as "covered everything" when it did not. `#1829`.
        "_folded": [{"dropped": a, "kept": b, "id": s} for a, b, s in folded],
    }


def _name_for(ruled: Ruled, page: int) -> str:
    for p, text, action, _k in ruled.rulings:
        if p == page and action == "scene":
            return " ".join(text.split())
    return ""


def _slug_for(ruled: Ruled, page: int) -> str:
    name = _name_for(ruled, page)
    out = "".join(c if c.isalnum() else "-" for c in name.lower())
    return "-".join(w for w in out.split("-") if w)[:48]
