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
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import llm

from .ground import ground
from .importer import MODULES, kind_of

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
    page = MODULES / module_id / "pages" / f"{n:04d}.txt"
    return page.read_text(errors="replace") if page.exists() else ""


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
