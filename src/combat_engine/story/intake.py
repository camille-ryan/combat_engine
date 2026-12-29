"""An adventure dropped in, built into something playable while you play.

The second import path, alongside `importer.py`. Both are kept so the two
can be scored against the same `pages/`; this one is **not** a replacement
and `importer.py` is not modified. `plans/20261212-streaming-import.md` is
the design and `#1796` is the goal it serves.

## What this actually is, which is not what it was asked to be

**Pattern-segmented, model-classified.** Say it plainly, because the plan
that produced this file called itself *LLM-first* and that was aspiration
rather than description. Counted:

| decides | by |
|---|---|
| where a scene starts | the PDF outline |
| whether a heading is a scene | `importer.kind_of` + `not_a_scene` |
| the ids and the exits | `_slug` and document order |
| what is thrown away | `_route_for`'s vocabularies |
| the player-facing prose | `read-aloud.json` extraction |
| the monster roster | the `ROSTER` regex |
| **the scene kind** | **the model** |

**One of seven, and a regex can veto even that.** So the thing deciding
what an adventure *contains* is one publisher's dialect -- which is the
treadmill `#1796` exists to escape, kept and given a classifier on top.

Camille's ruling, which this file does not implement:

> *"I'd rather center the LLM as the ingest framework. Where relevant, use
> a fuzzy regex to directly match statements in the source document."*

`propose.py` is the attempt at that reading and is arm three. This file is
kept as arm two on Camille's call -- it is a faster, far better
instrumented version of the old importer, and worth having as the thing to
beat. It is **not** the drop-in-any-edition path, because its vocabularies
are one edition's.

## The skeleton is complete and thin, never partial

`module.parse` has **one severity level**: ~150 checks accumulate into one
list and any of them raises. There is no warning and no partial return. So
there is no such thing as loading a half-built module, and "streaming" has
to mean something else: the skeleton is a *complete, valid, thin* module
from the first second, and enrichment only ever makes it richer.

Three things follow, and each was measured rather than assumed:

* **Every skeleton scene is `roleplay`.** It is the only kind that loads
  with no content -- `combat` needs a foe line, `skill_challenge` a
  complexity and a primary skill, `puzzle` and `vignette` their own blocks.
  `rest` loads and is **unsafe**, because `run.step` would heal the party
  and advance the rest clock for a scene nobody wrote.
* **No field is written as a default.** The per-kind forbidden-field test is
  `if raw.get(name)`, a *truthiness* test, so `"foes": []` passes and
  `"readiness": "ready"` is refused. This is why `importer.draft`'s output
  has never loaded: it writes `"foes": []` and `"primary": []` on scenes
  whose kinds then demand content.
* **Ids are assigned once and never change.** `Campaign.visited`, `cleared`
  and `recalled` all key on scene id, so a rename mid-campaign corrupts a
  live save. `importer._slug` has no dedup and **190 of 542 real headings
  collide (35%)**, so this module dedups deterministically.

## Sub-blocks are not scenes

The 35% of colliding ids are `setup`, `tactics`, area features and
`development` -- the sub-blocks of one encounter, not places the party goes.
Making each a scene gives a module where the party walks through "Setup",
then "Tactics", as separate rooms. They are folded into the scene they
belong to, under a bookkeeping key, which rides along because unknown keys
are ignored by the loader.

## Nothing is dropped silently

Camille's requirement: *"any materials discarded are done with good reason
(recorded)"*. Every heading that does not become a scene gets a line in
`discards.jsonl` carrying the rule that dropped it, the evidence that rule
matched on, **and a route** -- where the material ought to go instead. The
route is what makes the ledger a work queue rather than an apology, which is
`#1810`'s own ask.

Measured on the six adventures on disk before this existed: 542 headings
produced 179 scenes and **177 were skipped with no record at all**, because
`not_a_scene` returns before `_unclassified` is written.
"""
from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # **Under `TYPE_CHECKING`, so the annotation is real without a runtime
    # import.** `llm` is imported inside the functions that use it, which
    # is this component's idiom for keeping the import graph narrow.
    from . import llm

from . import unscan
from .importer import (
    _CHAPTER,
    _GROUPED,
    _MAP_KEY,
    _MAP_PAGES,
    MODULES,
    Heading,
    _slug,
    bounded_by,
    kind_of,
    not_a_scene,
)
from .module import KINDS, ROLES

#: The only scene kind that loads carrying nothing. See the module
#: docstring: `rest` also loads and would heal a party nobody wrote a scene
#: for, which is worse than refusing.
THIN = "roleplay"

#: Where a skeleton and everything built on it lives.
#:
#: **A subdirectory, because the obvious paths collide.** `run._canon` reads
#: exactly `modules/<id>/graph.json` and `scripts/ingest.py` writes exactly
#: that with a whole-file overwrite. Sharing it would have the two import
#: paths clobbering each other, and then they are not parallel arms.
ARM = "v2"

#: Headings that belong to the scene above them rather than being scenes.
#:
#: Drawn from `importer._NOT_A_SCENE`, which is one flat list of "known
#: reference material". That list conflates two different things: a
#: sub-block of an encounter, and a module-level reference section. Only the
#: first can be folded into a parent, so the split is made here rather than
#: by widening the list over there.
SUBBLOCK = frozenset({
    "setup",
    "tactics",
    "features of the area",
    "terrain features",
    "development",
})

#: Reference sections whose prose is *about the world* and belongs in the
#: graph, so a conversation or a knowledge check can reach it. `#1810`.
LORE = frozenset({
    "adventure synopsis",
    "introduction",
    "overview",
    "backgrounds",
    "plot themes and hooks",
    "points of interest",
    "factions and npcs",
})

#: Reference sections that are rules or statistics rather than the
#: adventure. Not lore, not a scene, and correctly not played.
REFERENCE = frozenset({
    "credits",
    "magic items",
    "new monsters",
    "quick rules",
    "setting pictures",
    "encounters",
})


#: Fields each kind **refuses**, mirrored from the `unused` table inside
#: `module._as_scene`.
#:
#: **A mirror, because that table is a local inside the parser** and cannot
#: be imported. A mirror that drifts is the whole hazard here: enriching a
#: thin `roleplay` scene with the obvious thing -- `terrain: ["rough"]`,
#: because the page says the floor is rubble -- is a *fatal* refusal, and
#: the module stops loading for the live campaign reading it.
#:
#: **So it is proved rather than trusted.** `agrees_with_loader()` builds a
#: scene per kind per field and checks the real loader refuses every one,
#: which is the only thing that can catch this going stale. `check-table`
#: on the CLI runs it.
REFUSES = {
    "roleplay": ("foes", "terrain", "complexity", "primary", "secondary",
                 "objective", "readiness", "features"),
    "skill_challenge": ("foes", "terrain", "affordances", "objective",
                        "readiness", "details", "features", "lore"),
    "combat": ("affordances", "details", "lore"),
    "rest": ("foes", "terrain", "complexity", "primary", "secondary",
             "objective", "readiness", "features"),
    "puzzle": ("foes", "terrain", "complexity", "primary", "secondary",
               "objective", "readiness", "affordances", "npcs", "lore",
               "details", "features"),
    "vignette": ("foes", "terrain", "complexity", "primary", "secondary",
                 "objective", "readiness", "features"),
}

#: A value that is truthy, so the forbidden-field test actually fires on it.
#: The test is `if raw.get(name)`, so a falsy probe proves nothing -- which
#: is exactly how `"foes": []` slips through and why a skeleton must omit
#: rather than default.
#: Each value must be **well formed as well as truthy**, or the loader
#: refuses it for its own shape and the probe says nothing about whether the
#: kind forbids the field. The first draft had four like that -- a bare
#: string in `features`, an affordance with no win/lose text, a lore row
#: with no skill -- and they showed up as nine false disagreements.
_PROBE = {
    "foes": [{"count": 1, "name": "x"}],
    "terrain": ["rough"],
    "complexity": 1,
    "primary": ["Athletics"],
    "secondary": ["Insight"],
    "objective": {"kind": "defeat_all"},
    "readiness": "ready",
    "features": [{"ref": "x"}],
    "affordances": [{"id": "a", "what": "w", "skill": "Athletics",
                     "win": "it opens", "lose": "it holds"}],
    "details": ["a detail"],
    "npcs": [{"name": "somebody"}],
    "lore": [{"fact": "a fact", "dc": 10, "skill": "History"}],
}


#: The least a scene of each kind needs in order to load at all.
#:
#: Needed because the probe below has to add one field to a scene that
#: **already loads**. Without this, a `combat` probe is refused for having
#: no foe and the probe proves nothing about the field under test -- the
#: unreachable-plant fault.
_BASE = {
    "roleplay": {},
    "rest": {},
    "combat": {"foes": [{"count": 1, "name": "x"}]},
    "skill_challenge": {"complexity": 1, "primary": ["Athletics"]},
    "puzzle": {"puzzle": {"prompt": "p", "answers": ["a"]}},
    "vignette": {"vignette": {
        "kind": "interaction", "conflict": "c",
        "sides": [{"slots": [0], "goal": "g"},
                  {"slots": [1], "goal": "h"}]}},
}


def _loads(kind: str, name: str = "", value: object = None) -> str:
    """`""` if a minimal scene of `kind` plus one field loads, else why."""
    from . import module as module_mod

    scene = dict({"id": "s", "kind": kind}, **_BASE[kind])
    if name:
        scene[name] = value
    raw = {"id": "s", "start": "s", "scenes": [scene]}
    try:
        module_mod.parse(raw, Path("probe.json"))
    except module_mod.ModuleError as exc:
        lines = str(exc).splitlines()
        return (lines[1].strip() if len(lines) > 1 else lines[0].strip())
    return ""


def agrees_with_loader() -> list[str]:
    """Check `REFUSES` against the real parser. Empty means it agrees.

    **Both directions, because one of them is the direction that rots.** A
    field this table lists and the loader allows makes an enricher throw
    away good content; a field the loader refuses and this table omits makes
    the enricher write a module that will not load, which stops a live
    campaign. The second is worse and is the one a one-way check misses --
    this function's first draft only checked the first and said in its own
    docstring that it checked both.

    Each probe is added to a scene that **already loads**, so a refusal can
    only be about the field under test.
    """
    bad: list[str] = []
    for kind in REFUSES:
        base = _loads(kind)
        if base:
            bad.append(f"{kind}: the minimal scene does not load: {base}")
            continue
        for name, value in _PROBE.items():
            why = _loads(kind, name, value)
            listed = name in REFUSES[kind]
            refused = f"must not carry {name!r}" in why
            if listed and not refused:
                bad.append(
                    f"{kind}: REFUSES lists {name!r} and the loader "
                    + (f"refused it for another reason ({why})" if why
                       else "ACCEPTS it"))
            elif refused and not listed:
                bad.append(f"{kind}: the loader refuses {name!r} and "
                           f"REFUSES does not list it")
    return bad


def strip_for(kind: str, scene: dict) -> tuple[dict, list[str]]:
    """A scene legal for `kind`. Returns it and what had to come off.

    **Removed rather than refused**, because the caller is an enricher that
    has just learnt what the scene really is: a thin scene carries roleplay
    fields and a scene the page reveals to be a fight must lose them. What
    is dropped is returned so it can be recorded instead of vanishing.
    """
    out = dict(scene)
    lost: list[str] = []
    for name in REFUSES.get(kind, ()):
        if out.get(name):
            lost.append(name)
        out.pop(name, None)
    if kind != "puzzle":
        if out.get("puzzle"):
            lost.append("puzzle")
        out.pop("puzzle", None)
    if kind != "vignette":
        if out.get("vignette"):
            lost.append("vignette")
        out.pop("vignette", None)
    return out, lost


@dataclass
class Discard:
    """One thing not carried into the skeleton, and why.

    `rule` names what dropped it and `evidence` is what that rule matched
    on, so a reader can disagree with the decision without re-deriving it.
    `route` says where the material should go instead -- a discard whose
    route is `"unknown"` is the only honest kind of open question here.
    """

    what: str
    title: str
    pages: str
    rule: str
    evidence: str
    route: str

    def line(self) -> str:
        return json.dumps(
            {
                "what": self.what, "title": self.title, "pages": self.pages,
                "rule": self.rule, "evidence": self.evidence,
                "route": self.route,
            },
            ensure_ascii=False,
        )


@dataclass
class Built:
    """What a skeleton pass produced."""

    module: dict
    discards: list[Discard] = field(default_factory=list)
    folded: int = 0
    collisions: int = 0

    @property
    def scenes(self) -> int:
        return len(self.module.get("scenes", ()))


def _route_for(title: str, page: int) -> tuple[str, str, str]:
    """`(rule, evidence, route)` for a heading that is not a scene.

    Every branch here mirrors a branch in `importer.not_a_scene`, which
    answers the same question and throws the answer away. Keeping the
    mapping in one place means a reader can check the two agree.
    """
    bare = title.strip().lower()
    if page <= 0:
        return ("cover", "on page zero, which no scene is", "reference")
    if bare in SUBBLOCK:
        return ("subblock", f"{bare!r} is a block of the encounter above it",
                "folded")
    if bare in LORE:
        return ("reference-section", f"{bare!r} is a named lore section",
                "graph")
    if bare in REFERENCE:
        return ("reference-section", f"{bare!r} is rules or statistics",
                "reference")
    if bare == "maps" or bare.startswith(("map of", "printable map")):
        return ("map", f"{bare!r} names a map", "map-parser")
    if bare.startswith("roleplaying "):
        return ("cast", f"{bare!r} is guidance for playing one person",
                "cast")
    if bare.startswith(("adventure book", "how to use", "dm's quick-start")):
        return ("frontmatter", f"{bare!r} is front matter", "reference")
    # **The three `importer` rules left to last, because they are the ones
    # whose material is wanted most and is hardest to place.** A container
    # heading's members carry their own headings, so the container itself is
    # reference. A map-key heading is a *room* -- very likely a real scene --
    # which is exactly why it goes to the map parser rather than being
    # guessed at here. `#1795`.
    if _GROUPED.search(bare):
        return ("container", "its members carry their own headings",
                "container")
    if _MAP_KEY.match(bare) or _MAP_PAGES.search(bare):
        return ("map-key", "a map label or a map's page count",
                "map-parser")
    # **`unknown` is the work queue, not a shrug.** 165 of 542 real headings
    # land here and that is the correct answer for them: no rule names them
    # and no kind matches. Growing the pattern list to shrink this number is
    # the treadmill this arm exists to escape -- `#1796` records four heading
    # dialects added for five adventures of *one* publisher. The LLM
    # classifier consumes this queue; a regex must not pre-empt it.
    return ("unclassified", "no rule names it and no kind matches it",
            "unknown")


def _ids(outline: list[Heading], keep: list[int]) -> dict[int, str]:
    """A stable, unique id per kept heading.

    **Deduplicated deterministically**, because `_slug` alone collides on
    35% of real headings and a duplicate id is fatal at load. The suffix is
    the ordinal of the collision rather than the page, so re-running over
    the same outline produces the same ids -- which matters because an id is
    immutable once a campaign has visited it.
    """
    out: dict[int, str] = {}
    seen: dict[str, int] = {}
    for n, i in enumerate(keep):
        base = _slug(outline[i].title, f"scene-{n}") or f"scene-{n}"
        if base in seen:
            seen[base] += 1
            out[i] = f"{base}-{seen[base]}"
        else:
            seen[base] = 1
            out[i] = base
    return out


def skeleton(module_id: str, outline: list[Heading],
             total_pages: int) -> Built:
    """A complete, valid, thin module from an outline. No model, no prose.

    Every heading either becomes a `roleplay` scene, is folded into the
    scene above it, or is recorded as a discard with a reason and a route.
    The three are exhaustive by construction, which is what lets the caller
    reconcile the arithmetic.
    """
    assert THIN in KINDS  # the loader must still accept the thin kind
    keep: list[int] = []
    pending: list[Discard] = []
    folded: dict[int, list[dict]] = {}
    discards: list[Discard] = []

    for i, head in enumerate(outline):
        over = bounded_by(outline, i, total_pages)
        span = f"{head.page}-{max(over - 1, head.page)}"
        if kind_of(head.title) and not not_a_scene(head.title, head.page):
            keep.append(i)
            continue
        rule, evidence, route = _route_for(head.title, head.page)
        found = Discard(
            what="heading", title=head.title.strip(), pages=span,
            rule=rule, evidence=evidence, route=route,
        )
        if route == "folded" and keep:
            # **Attached to the scene above, not dropped.** A sub-block is
            # the encounter's own detail -- its terrain, its monsters'
            # behaviour, what happens afterwards -- so it belongs to that
            # scene and is where an enricher will look first.
            folded.setdefault(keep[-1], []).append(
                {"title": found.title, "pages": span, "rule": rule})
        else:
            if route == "folded":
                # A sub-block before any scene has no parent. Recorded as
                # an orphan rather than quietly attached to the first scene
                # that happens along.
                found.rule = "subblock-orphan"
                found.evidence = "a block with no encounter above it"
                found.route = "unknown"
            discards.append(found)
    discards += pending

    ids = _ids(outline, keep)
    collisions = sum(1 for v in ids.values() if v[-2:-1] == "-" and
                     v[-1].isdigit())
    scenes: list[dict] = []
    # **Carried forward from the last chapter heading, the way `draft`
    # does it.** The first version declared this and never assigned it, so
    # `if chapter:` was a branch that could not run and **no scene ever got
    # a chapter** -- the published adventure's own structure, silently
    # dropped. Found by `ty`, which reported the condition as always falsy;
    # nothing else could see it, because a missing optional field is what a
    # module with no chapters looks like.
    chapter = ""
    for i in keep:
        head = outline[i]
        if _CHAPTER.match(outline[i].title.strip()):
            chapter = outline[i].title.strip()
        over = bounded_by(outline, i, total_pages)
        scene: dict = {
            "id": ids[i],
            "kind": THIN,
            "name": head.title.strip(),
            # `_pages` in the exact `"lo-hi"` shape `converted.py` parses,
            # so the fidelity instrument can score this arm unchanged.
            "_pages": f"{head.page}-{max(over - 1, head.page)}",
            "exits": [],
        }
        if chapter:
            scene["chapter"] = chapter
        if folded.get(i):
            scene["_blocks"] = folded[i]
        # **Nothing else is written.** Not `sets`, not `brief`, not an empty
        # `foes` -- the forbidden-field test is truthiness, so a helpful
        # default is the one way to make this unloadable.
        scenes.append(scene)

    for a, b in itertools.pairwise(scenes):
        # Document order, which also guarantees nothing is orphaned: an
        # unreachable scene is fatal at load, so the chain is load-bearing
        # and not a convenience. A real edge is appended beside it later;
        # `next_of` takes `exits[0]`, so this one stays first.
        a["exits"] = [b["id"]]

    return Built(
        module={
            "id": module_id,
            "party_level": 1,
            "party_size": 5,
            "start": scenes[0]["id"] if scenes else "",
            "scenes": scenes,
            "_arm": ARM,
        },
        discards=discards,
        folded=sum(len(v) for v in folded.values()),
        collisions=collisions,
    )


#: A roster line in a setup block: a count, some words, and a parenthesised
#: map letter. Conservative on purpose -- it must not invent a creature.
#:
#: **A regex and not the model, which is Camille's ruling read narrowly.**
#: "Where relevant, use a fuzzy regex to directly match statements in the
#: source document": the model may say a section is a fight, and the *roster*
#: is a statement the page makes and must be matched rather than generated.
#: `#1796` states the other half -- a number from a model cannot be audited.
#: **`[ \t]+` and never `\s+` between the count and the name.** `\s+`
#: crosses a newline, so the page number printed at the top of a page gets
#: glued to the first stat-block header below it. Measured: 3 phantom foe
#: lines across 5 pages, and one of them put **15 of a creature** into a
#: scene, which clamped to 3 plus 2 and wiped a party in a played run. The
#: count and the name are on one line in every roster a page prints.
ROSTER = re.compile(
    r"^[ \t]*(\d+)[ \t]+([A-Za-z][A-Za-z'\- ]{2,40}?)[ \t]*\(([A-Za-z]\d?)\)",
    re.M,
)

#: The least a kind needs before it may be assigned.
#:
#: **An enrichment that cannot be completed legally does not half-land.**
#: A scene the model calls `combat` with no roster the page states stays
#: `roleplay` and the reason is recorded -- which is the difference between
#: a gap that is counted and a scene that plays as the wrong thing.
NEEDS = {
    "combat": "a roster line the page states",
    "skill_challenge": "a printed complexity and a primary skill",
    "puzzle": "a prompt and at least one answer",
    "vignette": "a conflict and two sides",
}


def page_text(module_id: str, lo: int, hi: int) -> str:
    """The text of a page range, with what the scanner misread put right."""
    return "\n".join(unscan.pages(MODULES, Path(module_id).name, lo, hi))


def _span(scene: dict) -> tuple[int, int]:
    lo, _, hi = str(scene.get("_pages", "0-0")).partition("-")
    try:
        return int(lo), int(hi or lo)
    except ValueError:
        return 0, 0


def read_aloud_for(module_id: str, lo: int, hi: int) -> str:
    """The boxed text on a page range, which is already player-facing.

    **Not asked of the model, deliberately.** `#1796`: *"Do not ask the
    model for prose the page already has. The read-aloud **is** the
    player-facing text."* `importer.extract` pulled it out for exactly this
    and nothing has ever read it back.
    """
    where_ = MODULES / Path(module_id).name / "read-aloud.json"
    if not where_.exists():
        return ""
    try:
        boxed = json.loads(where_.read_text())
    except json.JSONDecodeError:
        return ""
    out: list[str] = []
    for n in range(lo, hi + 1):
        out += [str(s).strip() for s in boxed.get(str(n), ()) if str(s).strip()]
    return "\n\n".join(out)


#: Where a page starts listing who is in the fight.
LISTS = re.compile(r"^\s*setup\s*$|\bcreatures?\s*[.:]\s*$", re.I)
#: One line of that list. The count is missing when there is one of them, which
#: is how a book prints its leader. `#1993`.
LISTED = re.compile(
    r"^\s*(?:(\d{1,2})\+?\s+)?([A-Za-z][^.:;!?()]{2,55}?)\s*(\([^()]{1,14}\))?\s*$")
#: A thing on the list that is a trap, by what kind of thing it is.
_A_TRAP = re.compile(r"\b(?:traps?|hazards?|sets of|statues?|"
                     r"turrets?|vortex|spheres?|pillars?|sheets|mushrooms?)\b", re.I)
#: A line that ends by saying so is on the list with no count and no letter.
_SAYS_TRAP = re.compile(r"\b(?:traps?|hazards?)$", re.I)
#: On the list and neither.
_NOT_A_FOE = re.compile(r"\b(?:prisoners?|captives?)\b|\bcorpses$", re.I)


def traps_in(text: str) -> list[dict]:
    """The traps on the page's own list of who is in the fight. #2002."""
    return [{"count": row["count"], "name": re.sub(r"^sets of ", "", row["name"],
                                                   flags=re.I)}
            for row in _listed(text, traps=True)]


def _is_a_trap(name: str) -> bool:
    """By its words, or by being a trap we know and no creature we know. #2554."""
    from .cast_list import find_by_name, find_trap

    return bool(_A_TRAP.search(name)) or bool(find_trap(name) and not find_by_name(name))


def foes_listed(text: str) -> list[dict]:
    """The foes on the page's own list of who is in the fight. Empty without one."""
    return _listed(text)


def _listed(text: str, *, traps: bool = False) -> list[dict]:
    """The page's own list of who is in the fight, read as a block of lines."""
    lines = text.splitlines()
    for at, line in enumerate(lines):
        if not LISTS.search(line):
            continue
        # A sentence that ends in "creatures:" can be split over two lines.
        rows: list[tuple[str, str, bool]] = []
        for row in lines[at + 1:at + 16]:
            if not row.strip():
                continue
            hit = LISTED.match(row)
            if hit is None or not (hit[1] or hit[3] or not rows
                                   or _SAYS_TRAP.search(hit[2])):
                break
            rows.append((hit[1] or "", " ".join(hit[2].split()), bool(hit[3])))
        # **A line with no count and no letter is only believed as the first
        # of several**, or any short line of prose is a creature.
        if not any(n for n, _, _ in rows) and not all(k for *_, k in rows):
            continue
        if len(rows) == 1 and not (rows[0][0] or rows[0][2]):
            continue
        out = []
        for n, name, _ in rows:
            name = re.sub(r"^or more ", "", name)
            if _NOT_A_FOE.search(name) or _is_a_trap(name) != traps:
                continue
            count = int(n or 1)
            who, comma, what = name.partition(",")
            if not n and comma and " and " in who:
                # Two people named on one line, and what they both are.
                count, name = 1 + who.count(" and "), what.strip()
            if 1 <= count <= 40:
                out.append({"count": count, "name": name})
        if out:
            return out
    return []


def roster_in(text: str) -> list[dict]:
    """Foe lines the text states. Empty when the page states none."""
    out: list[dict] = _listed(text)
    if out:
        return out
    for count, words, _code in ROSTER.findall(text):
        name = " ".join(words.split())
        if not name or len(name) < 3:
            continue
        try:
            n = int(count)
        except ValueError:
            continue
        if not 1 <= n <= 20:
            # A number outside this band is almost certainly a page or a
            # page reference caught by accident. Refused rather than
            # clamped: a clamped roster is a fight nobody printed.
            continue
        out.append({"count": n, "name": name})
    return out[:6]


def _proper(name: str, body: str) -> bool:
    """Does the page treat this as a proper name rather than a kind of thing?

    **Case, read off the page, not a vocabulary.** A common noun gets
    written in lower case somewhere -- `the guards close the door` -- and a
    proper name does not. A heading capitalises everything, so the roster
    line itself cannot answer this and the running prose can.

    Sentence-initial positions are skipped, since every word is capitalised
    there. `etl.sanitise.ordinary` is the vocabulary that would answer the
    same question, and `story/` must not import `etl/` -- see
    `.importlinter`, which is the authority on that seam.
    """
    words = re.findall(r"[\w']+", name)
    if not words:
        return False
    for word in words:
        if len(word) < 3:
            continue
        for hit in re.finditer(rf"(?<![.!?:\"]\s)(?<!^)\b{re.escape(word)}\b",
                               body, re.I):
            if body[hit.start()].islower():
                return False
    return True


def _one(word: str) -> str:
    """A creature's name with its last word singular, in a form to compare."""
    out = " ".join(re.findall(r"[a-z0-9']+", word.lower().replace("\u2019", "'")))
    for many, one in (("wolves", "wolf"), ("dwarves", "dwarf"), ("thieves", "thief"),
                      ("men", "man"), ("ies", "y"), ("ches", "ch"), ("shes", "sh"),
                      ("xes", "x"), ("sses", "ss")):
        if out.endswith(many):
            return out[:-len(many)] + one
    return out[:-1] if out.endswith("s") and not out.endswith(("ss", "us")) else out


#: The line over a creature's numbers: who, a level, and what shape of foe.
#: "Level 5 Encounter" is the whole fight and has no role, so it is not one.
_CARD = re.compile(
    r"^[ \t]*(?:\d{1,2}[ \t]+)?(?P<who>[A-Za-z][^\n:;!?.]{1,60}?)[ \t]*(?:\([^()\n]{1,14}\))?"
    r"[ \t]*,?\s+Level[ \t]+(?P<level>\d{1,2})[ \t]+(?:(?P<rank>Elite|Solo|Minion)\b[ \t]*)?"
    rf"(?P<role>{'|'.join(ROLES)})?\b", re.I | re.M)


def carded(foe: dict, body: str) -> dict:
    """A roster line with the level, role and rank off its own card. #2068.

    Read only when nothing we have answers to the name, and then they decide
    who stands in. A page of another edition prints no such line and gives none.
    """
    said = str(foe.get("name", ""))
    whole, parts = _one(said), {_one(x) for x in said.split(",")} - {""}
    for hit in _CARD.finditer(body):
        if not (hit["rank"] or hit["role"]):
            continue
        who = _one(hit["who"])
        # Never part against part: two dragons "of the hill" are two dragons.
        if whole and (who == whole or who in parts
                      or whole in {_one(x) for x in hit["who"].split(",")}):
            got = {"level": int(hit["level"]), "role": (hit["role"] or "").lower(),
                   "rank": (hit["rank"] or "").lower()}
            return {**{k: v for k, v in got.items() if v}, **foe}
    return foe


def _ranked(foe: dict, body: str) -> dict:
    """A roster line of one proper-named creature is a boss, so: `elite`.

    A `count: 1` line whose name the page treats as somebody's name is,
    narratively, an antagonist, and the draw fields it as a `standard` --
    so an adventure's villain reads as a mook. `elite` is the rank 4e uses
    for exactly that and **559 of them are already written**, so this needs
    no new content.

    **Written here rather than chosen in the draw**, for three reasons:

    * the module then *states* the rank, so `play.py --cast` reports it and
      a reader can disagree with it;
    * `cast_list` prices a line off the **drawn creature's own XP**, not
      off `spec.rank`, so an elite is paid for at its real cost and cannot
      blow the budget the way swapping one in afterwards would;
    * `rank` only steers the *pool*, and the pool is consulted only when
      the name does not resolve -- so when the database does know the
      creature, this changes nothing at all.

    **Not applied to a count above one.** A pack is not a boss, and `20
    knights` wanting to be minions is the same question from the other end
    and is not answered here (`#1835`).
    """
    if int(foe.get("count", 0)) != 1 or foe.get("rank"):
        return foe
    if not _proper(str(foe.get("name", "")), body):
        return foe
    return {**foe, "rank": "elite"}


def enrich_scene(module_id: str, scene: dict, *,
                 classify: Callable[[str], str] | None = None,
                 roster: Callable[[str], list[dict]] | None = None,
                 ) -> tuple[dict, list[Discard]]:
    """Fill one thin scene from its own pages. Returns it and what was not used.

    The order is deliberate: everything the page already states is taken
    first and without a model, and the model is asked only the one question
    measured to suit it -- picking from a closed list.
    """
    lo, hi = _span(scene)
    out = dict(scene)
    dropped: list[Discard] = []
    body = page_text(module_id, lo, hi)

    boxed = read_aloud_for(module_id, lo, hi)
    if boxed:
        out["sets"] = boxed
    if body.strip():
        # The DM-facing brief is the page's own prose, trimmed. Not
        # generated: a summary the model writes is a claim nothing grounds.
        out["brief"] = " ".join(body.split())[:1200]

    want = classify(body) if classify and body.strip() else ""
    if want and want != THIN:
        blocked = ""
        if want == "combat":
            foes = roster_in(body)
            # **The regex first, the model only when it finds nothing.**
            # `roster_in` is free and exact on the edition it was shaped
            # for; the reader costs a call and is the only thing that can
            # read a page from another one. Measured on the 2e module: 8
            # of 45 scenes were refused as `combat` for want of a roster
            # the regex could not see. `#1834`.
            if not foes and roster is not None:
                foes = roster(body)
            if foes:
                out["foes"] = [_ranked(carded(f, body), body) for f in foes]
                if traps := traps_in(body):
                    out["traps"] = traps
            else:
                blocked = NEEDS["combat"]
        else:
            blocked = NEEDS.get(want, f"{want} is not built yet")
        if blocked:
            # **Recorded, and the scene stays what it was.** `kind` is
            # final once a scene has been played, so a kind that cannot be
            # completed must not be written at all.
            dropped.append(Discard(
                what="kind", title=str(scene.get("name", scene.get("id"))),
                pages=scene.get("_pages", ""), rule="kind-not-grounded",
                evidence=f"read as {want!r} but needs {blocked}",
                route="unknown",
            ))
        else:
            out["kind"] = want

    kind = str(out.get("kind", THIN))
    out, lost = strip_for(kind, out)
    for name in lost:
        dropped.append(Discard(
            what="field", title=str(scene.get("id")),
            pages=scene.get("_pages", ""), rule="field-not-for-kind",
            evidence=f"a {kind} scene must not carry {name!r}",
            route="reference",
        ))
    return out, dropped


def where(module_id: str, arm: str = ARM) -> Path:
    """One arm's directory for one module. Git-ignored, like all of it.

    **`arm` is a parameter because `ARM` alone was wrong**, and silently.
    Every frontier and publish path routes through here, arm three writes
    `v3`, and this constant said `v2` -- so the enricher, the frontier
    gate, `reload` and the atomic publish could only ever see arm two's
    module. The consequence was not inertness but **substitution**:
    measured, `reload` swapped arm two's 22-scene module into a live
    arm-three campaign, which then walked 15 scenes of a build nobody
    asked for. `#1828`.

    Camille's call on that issue was the parameter **and** the cross-arm
    refusal in `reload`, because a parameter alone would have prevented
    that run by luck -- pass the wrong arm and the same substitution is
    back.
    """
    return MODULES / Path(module_id).name / arm


def ready_path(module_id: str, arm: str = ARM) -> Path:
    """Which scenes are built. The frontier, as one small file."""
    return where(module_id, arm) / "ready.json"


def ready(module_id: str, arm: str = ARM) -> set[str]:
    """The scene ids an enricher has finished. Missing file means none."""
    path = ready_path(module_id, arm)
    if not path.exists():
        return set()
    try:
        return {str(s) for s in json.loads(path.read_text())}
    except (json.JSONDecodeError, TypeError):
        # **An unreadable frontier holds everything rather than releasing
        # it.** The failure that matters is a party let into a scene nobody
        # wrote; being held one scene early is a pause, and `#1810`'s rule
        # applies -- a refusal that cannot be read is refused, not defaulted.
        return set()


def mark_ready(module_id: str, ids: list[str],
               arm: str = ARM) -> set[str]:
    """Add scene ids to the frontier. Atomic, and the union of what was."""
    now = ready(module_id, arm) | {str(i) for i in ids}
    path = ready_path(module_id, arm)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(sorted(now), indent=2) + "\n")
    tmp.replace(path)
    return now


def reload(module_id: str, current: Any, *, standing: str = "",
           arm: str = ARM) -> tuple:
    """Swap in the module the importer has since written, or keep this one.

    Returns `(module, note)`. The note is empty when the swap happened and
    says why when it did not -- never silent, because a campaign quietly
    running on a stale module for an hour looks exactly like one running on
    a fresh one.

    **This cannot live inside `run.step`**, which is where
    `plans/20261212-streaming-import.md` put it: `step` takes `module` as a
    parameter, so it has no way to rebind the caller's reference. One
    function the caller invokes at the scene boundary is the nearest honest
    thing, and it keeps the swap in a single place.

    Four refusals, each one a measured hazard rather than caution:

    * **A candidate built by a different arm is refused.** Measured, not
      imagined: with `ARM` hardcoded this swapped arm two's 22-scene
      module into a live arm-three campaign, which walked 15 scenes of a
      build nobody asked for. The standing-scene check below did not stop
      it, and the reason is worth keeping -- **the one scene id the two
      views shared was the start scene**, so the guard was satisfied by
      coincidence. One coincidence wide. `#1828`.

      Compared against the `arm` the caller declares rather than against
      the module in play, because `Module` carries no arm: the file says
      which arm built it and the caller says which arm it is reading, and
      those two disagreeing is the fault. **A view with no `_arm` at all
      is allowed through** -- refusing it would break any module written
      before the field existed.
    * **The candidate is parsed before it is adopted.** `module.parse`
      accumulates ~150 checks and raises if any fired, so one bad
      enrichment anywhere makes the whole file unloadable. Writing
      atomically protects against a *half-written* file and does nothing
      about an *invalid* one.
    * **A candidate that has lost the scene the party is standing in is
      refused.** `Module.scene` is a bare dict index and raises `KeyError`,
      so adopting such a file crashes the next `step` rather than degrading.
    * **The canon cache is dropped on every successful swap.**
      `run._canon` memoises its `None` sentinel, so a graph written after
      the first roleplay scene would never be read again for the life of
      the process.
    """
    from . import module as module_mod
    from . import run as run_mod

    view = where(module_id, arm) / "module.view.json"
    if not view.exists():
        return current, f"no {view.name} to swap in"
    try:
        raw = json.loads(view.read_text())
    except json.JSONDecodeError as exc:
        return current, f"refused, unreadable JSON: {exc}"
    # **Before parsing, because this is cheaper and because a cross-arm
    # file may parse perfectly well** -- that is exactly what made the
    # measured substitution silent.
    built_by = str(raw.get("_arm", "") or "")
    if built_by and built_by != arm:
        return current, (f"refused, built by arm {built_by!r} and this "
                         f"campaign is reading arm {arm!r}")
    try:
        fresh = module_mod.parse(raw, view)
    except module_mod.ModuleError as exc:
        lines = str(exc).splitlines()
        return current, ("refused, will not load: "
                         + (lines[1].strip() if len(lines) > 1
                            else lines[0].strip()))
    if standing and standing not in fresh.scenes:
        return current, (f"refused, it no longer carries {standing!r}, "
                         f"the scene the party is standing in")
    run_mod.forget_canon(module_id)
    return fresh, ""


#: What the classifier is asked. **A verbatim literal, never assembled.**
#: A reflow of word-for-word identical text has flipped this model 5/5 to a
#: different stable answer and does not show in a diff, so this string is
#: not interpolated, dedented or wrapped at runtime. The kinds are written
#: out here by hand AND declared in the schema below; `agrees_with_prompt`
#: asserts the two still name the same set.
CLASSIFY = """\
You read one section of a tabletop adventure and say what kind of scene it is.

combat          the characters fight. The section lists creatures to field,
                or describes a battle, or gives tactics for enemies.
roleplay        the characters talk to somebody, or look around a place.
                Nobody fights and no dice are demanded.
skill_challenge the characters must accumulate successes at skill checks
                before they accumulate failures. Often says so outright.
rest            the characters stop to recover. Camp, a night's sleep, an
                interlude between dangers.
puzzle          the characters must work out an answer. A riddle, a
                mechanism, a sequence to get right.

Read the section and pick the one kind that fits it best. Judge by what the
section asks the characters to DO, not by its title."""

#: The closed set the model picks from. Measured: asked to judge freely the
#: 7B got 1 of 3; asked to match a closed list, 3 of 3. `#801`.
#: Annotated, because an unannotated nested literal makes every subscript
#: of it a separate `invalid-argument-type` -- `ty` infers the innermost
#: value type and then refuses `["kind"]` on it. Three diagnostics here and
#: one in `scripts/intake.py` came from leaving it bare.
CLASSIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {"enum": ["combat", "roleplay", "skill_challenge",
                          "rest", "puzzle"]},
    },
    "required": ["kind"],
}

#: How much of a section the classifier is shown.
#:
#: **Measured at both ends.** A 1,200-character section classifies in about
#: 1.3s and a 6,000-character one took about 13s over the corpus, and the
#: enricher has to stay ahead of a party, so the cap is a latency decision
#: rather than a context one. The accuracy figure in
#: `plans/20261212-streaming-import.md` was taken at 6,000.
CLASSIFY_CHARS = 6000


def agrees_with_prompt() -> list[str]:
    """Do the prompt and the schema name the same kinds? Empty means yes.

    The two are written out separately on purpose -- the prompt is a
    measured literal and must not be built from the schema -- so something
    has to notice when one is edited and the other is not. A kind in the
    schema and absent from the prompt is a choice the model is offered and
    never told about.
    """
    listed = set(CLASSIFY_SCHEMA["properties"]["kind"]["enum"])
    described = {line.split()[0] for line in CLASSIFY.splitlines()
                 if line[:1].isalpha() and line.split()[0] in listed}
    bad = []
    for kind in sorted(listed - described):
        bad.append(f"the schema offers {kind!r} and the prompt never "
                   f"describes it")
    for kind in sorted(described - listed):
        bad.append(f"the prompt describes {kind!r} and the schema does "
                   f"not offer it")
    return bad


def classifier(role: llm.Role | None = None) -> Callable[[str], str]:
    """A body-to-kind classifier backed by the local model.

    Returns `""` on any failure, which the caller reads as "leave the scene
    as it is" -- so a server that stops answering mid-import stalls the
    frontier instead of writing a guess. That is the behaviour the hold was
    built for.
    """
    from . import llm

    use: llm.Role = role if role is not None else llm.Role(
        model="qwen2.5:7b-instruct", temperature=0.0, max_tokens=200,
        num_ctx=8192, seed=7)

    def classify(body: str) -> str:
        try:
            got = llm.structured(
                use,
                [
                    {"role": "system", "content": CLASSIFY},
                    {"role": "user",
                     "content": "THE SECTION:\n\n" + body[:CLASSIFY_CHARS]},
                ],
                CLASSIFY_SCHEMA,
                tag="intake-classify",
            )
        except llm.NoModel:
            # **A server that stops answering stalls the frontier; it does
            # not crash the import.** `llm.structured` returns `{}` for an
            # empty or unparseable reply but *raises* `NoModel` for a dead
            # or hung server, and the first draft of this caught only the
            # first -- so a mid-import timeout came out of `enrich` as an
            # unhandled exception. Reproduced live: `reachable()` passed
            # because the tag list answered, then the call timed out at 180s
            # with no model loaded (`#1817`).
            #
            # Returning `""` is read by `enrich_scene` as "say nothing about
            # the kind", so the scene keeps the prose the page gave it and
            # the party simply waits at the hold. That is the behaviour the
            # frontier gate exists for.
            return ""
        return str(got.get("kind", ""))

    return classify


def enrich(module_id: str, ids: list[str], *,
           classify: Callable[[str], str] | None = None,
           roster: Callable[[str], list[dict]] | None = None,
           arm: str = ARM) -> dict:
    """Enrich named scenes, validate the whole module, then publish.

    **Validated as a whole before anything is published**, because
    `module.parse` is all-or-nothing: one bad scene makes the file
    unloadable for the live campaign reading it. On a refusal nothing is
    written and the reason is returned, so the frontier simply does not
    advance -- which the player experiences as a pause rather than a crash.
    """
    view = where(module_id, arm) / "module.view.json"
    raw = json.loads(view.read_text())
    by_id = {s["id"]: i for i, s in enumerate(raw["scenes"])}
    dropped: list[Discard] = []
    done: list[str] = []
    for sid in ids:
        if sid not in by_id:
            continue
        fresh, lost = enrich_scene(module_id, raw["scenes"][by_id[sid]],
                                   classify=classify, roster=roster)
        raw["scenes"][by_id[sid]] = fresh
        dropped += lost
        done.append(sid)

    from . import module as module_mod
    try:
        module_mod.parse(raw, view)
    except module_mod.ModuleError as exc:
        lines = str(exc).splitlines()
        return {"published": [], "discards": dropped, "refused": (
            lines[1].strip() if len(lines) > 1 else lines[0].strip())}

    tmp = view.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(view)
    if dropped:
        with (where(module_id, arm) / "discards.jsonl").open("a") as fh:
            for item in dropped:
                fh.write(item.line() + "\n")
    # **The frontier moves only after the file is on disk.** The other
    # order lets a player be released into a scene that is not published.
    mark_ready(module_id, done, arm)
    return {"published": done, "discards": dropped, "refused": ""}


def holding(module_id: str, arm: str = ARM) -> Callable[[str], bool]:
    """A `run.step(held=)` predicate for a module still being imported.

    **Re-reads the frontier on every call, deliberately.** The whole point
    is that the answer changes while the campaign runs, and a cached set
    would answer "not built" for the life of the process no matter how much
    the enricher finished. `run._CANON` is the worked example of that fault:
    it memoises its `None` sentinel, so a graph written after the first
    roleplay scene is never seen again.

    The file is a few hundred bytes and is asked once per scene boundary,
    so re-reading costs nothing worth saving.
    """
    def held(scene_id: str) -> bool:
        return scene_id not in ready(module_id, arm)

    return held


def write(built: Built, module_id: str,
          arm: str = ARM) -> tuple[Path, Path]:
    """The view the runner loads, and the discard ledger. Atomic.

    **Written to a temp name and renamed**, because the runner re-reads this
    file while a campaign is live and a half-written file is a `ModuleError`
    out of `run.step`.
    """
    into = where(module_id, arm)
    into.mkdir(parents=True, exist_ok=True)

    view = into / "module.view.json"
    tmp = view.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(built.module, indent=2, ensure_ascii=False)
                   + "\n")
    tmp.replace(view)

    ledger = into / "discards.jsonl"
    # Append-only, the same shape as `run.record_scene`: a build that runs
    # again adds to the record rather than replacing it, so a decision can
    # be traced to the run that made it.
    with ledger.open("a") as fh:
        for item in built.discards:
            fh.write(item.line() + "\n")
    return view, ledger
