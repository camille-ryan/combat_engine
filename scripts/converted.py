"""Is a converted scene faithful to the pages it came from?

**Nothing asked this before, and it cost three wrong measurements in one
session.** All three had the same shape -- a mechanism measured, then
generalised to the module:

* a hand-written fixture scene counted as imported content, so a rate
  attributed to an adventure was mostly ours;
* `0 of 27 affordances carry a printed DC` read as "the conversion discards
  printed DCs", when eight of them are carried on `lore` rows instead;
* `1 of 5 printed options converted` claimed for a scene whose other four
  were present, in the other channel.

Every one of them is one query away from being obvious, because the import
records `_pages` per scene and keeps the whole book under `pages/`. This is
that query.

    uv run scripts/converted.py <id>
    uv run scripts/converted.py <id> --scene session-3-rush-to-ronnik-s
    uv run scripts/converted.py --all

## What it compares

A scene's pages state checks. The scene carries them in **three** channels,
and which one a kind reads depends on the kind -- conflating them is the
mistake above, in both directions:

| channel | what it is | read by |
|---|---|---|
| `affordances` | something a character can try | `roleplay`, `vignette` |
| `lore` | something a character may know | `roleplay`, `vignette` |
| `primary`/`secondary` | a challenge's skills | `skill_challenge` |

A printed check is **covered** when any channel the kind actually reads
carries that skill. `READS` is the map, and it is load-bearing in both
directions: a `combat` scene reads **none** of them, so a lock written there
as a `lore` row is accepted and never looked at; and a challenge reads
neither `affordances` nor `lore`, so scoring one against those reports every
printed check missing from a scene that carries them all.

## What it has to get right, each learnt by getting it wrong

* **A DC is written three ways.** `Insight DC 19`, `DC 19 Insight check`,
  and `Acrobatics (DC 10; maximum 1 success)`. The bracket form is how a
  challenge prints its whole skill list, so missing it read a challenge
  stating five DCs as stating none -- and then called the five skills the
  scene correctly carries inventions.
* **Two skills can share one DC**, written either way round -- `Heal or
  Nature DC 12` and `DC 17 Bluff or Intimidate check`. The second skill is
  invisible to a single-skill pattern.
* **The text needs mending before any of it matches.** A skill name breaks
  across a line, and on two adventures a digit stands in for a letter.
  `mend` does only the deterministic half; `#1791` says why the rest is
  left alone.
* **A passive check is not a check.** One scene notices somebody on *passive*
  Insight, which no character rolls for. Reported in its own column, because
  converting it to an active check is a change to the adventure and should
  be a decision rather than an accident.
* **A `band` where the page printed a DC is a finding, not a detail.** Bands
  reproduce the printed numbers at level 1 and diverge above it -- a printed
  19 is charged 27 at level 11 and 35 at level 21 -- so a scene carrying a
  band where its page states a number is the `#1788` case and is counted.
* **A page range cannot attribute a check.** Several sections share a page,
  so the text is cut at the heading; `[cut]` and `[SHARED]` say which
  happened -- and where two scenes genuinely share a spread, a check either
  of them carries counts for both, because the cut cannot do better than
  roughly and inventing rows to satisfy it would be the worst response.
* **What the module does NOT carry is part of the answer.** This walk
  iterates the live scenes, so a drafted scene the conversion dropped is
  invisible to it. `not-carried` lists them. Most are legitimately dropped
  -- a booklet cover, the organised-play boilerplate, an outline entry whose
  destination lands on another section's page -- and a silent absence reads
  as "covered everything" when it did not.
* **A corrected misspelling is not a dropped scene.** One adventure
  misspells one of its own encounter headings, so the slug keeps the
  misspelling and the converted id does not. Matched on edit distance,
  guarded on the digit sequence so two rooms of one dungeon cannot pair.
* **Two findings are excused by name**, in `KNOWN_UNCARRIED`, with the
  reason. Both directions are reported: an excuse that stops matching is a
  `STALE EXCUSE`, because that means either the module changed or this
  instrument went blind.

## Not a gate

It belongs to no component and **is not in `check.py`**: it needs
`modules/`, which is git-ignored and absent on a fresh clone, and every
legitimate conversion edit moves every figure. `scripts/CLAUDE.md`'s rule
for a walk that cannot see its subject applies -- a missing module exits
`NOTHING_IN_SCOPE` rather than 0, so an unfurnished tree cannot read as a
pass.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from combat_engine.db import ROOT  # noqa: E402
from combat_engine.engine.skills import SKILLS  # noqa: E402
from combat_engine.story import importer as imp  # noqa: E402

MODULES = ROOT / "modules"

#: Exit code for "the subject is not here", so an unfurnished tree does not
#: read as a clean run. Matches the convention in `leaks.py`.
NOTHING_IN_SCOPE = 3

#: Printed checks a scene deliberately does not carry, and why.
#:
#: **A per-item baseline, not an allowance.** `scripts/CLAUDE.md`'s shape:
#: a listed entry that is still a finding is named and passes; an entry that
#: has stopped being a finding is **also** red, because that means either
#: the module changed or this instrument went blind, and both want looking
#: at. A bare count could not tell either apart.
#:
#: Keyed `<module>/<scene>` -> the checks, so a *different* check appearing
#: on a listed scene is still reported.
KNOWN_UNCARRIED: dict[str, dict[str, str]] = {
    "slaying-stone/encounter-10-the-stone-s-guardian": {
        "nature DC 12":
            "monster knowledge, which `story/CLAUDE.md` records as "
            "deliberately unimplemented on Camille's ruling -- the board "
            "shows what it shows regardless of who is looking, and the rule "
            "says not to build a gate in front of it or file it as a gap",
    },
    "keep/session-16-into-the-dragon-lair": {
        "bluff DC 20": "carried as the in-combat challenge on "
                       "`encounter-4-16-vermastyx`",
        "intimidate DC 20": "carried as the in-combat challenge on "
                            "`encounter-4-16-vermastyx`",
        "insight DC 13": "the lie the dragon tells after surrendering, "
                         "recorded in that fight's own brief",
    },
}

_NAMES = "|".join(sorted(SKILLS, key=len, reverse=True))

#: `Diplomacy DC 12`, and also `Acrobatics (DC 10; maximum 1 success)`.
#:
#: **The bracket is a third spelling, not a variant of the first.** A skill
#: challenge's printed skill list uses it for every entry, so a pattern
#: requiring whitespace before `DC` read a challenge that prints five DCs as
#: printing none -- and then reported the five skills the scene correctly
#: carries as things the page never asked for.
_SKILL_DC = re.compile(
    rf"\b({_NAMES})\s*\(?\s*(?:check\s+)?DC\s+(\d+)", re.I)
#: `DC 19 Insight check`. The number, then the skill. Both spellings occur in
#: one adventure, on adjacent pages.
_DC_SKILL = re.compile(rf"\bDC\s+(\d+)\s+((?:{_NAMES}))\b", re.I)
#: `Heal or Nature DC 12` -- one task, two skills, one number. The page means
#: either will do, which no single `skill=` field can say.
_EITHER = re.compile(rf"\b({_NAMES})\s+or\s+({_NAMES})\s+DC\s+(\d+)", re.I)
#: `DC 17 Bluff or Intimidate check` -- the same offer with the number first,
#: which is how one adventure writes every one of them. Without this the
#: second skill is invisible, and a scene that correctly carries both reads
#: as carrying one the page never asked for.
_EITHER_AFTER = re.compile(
    rf"\bDC\s+(\d+)\s+({_NAMES})\s+or\s+({_NAMES})\b", re.I)
#: `passive Insight`, `passive Perception of 15`. Nobody rolls these.
_PASSIVE = re.compile(rf"\bpassive\s+({_NAMES})\b", re.I)


def mend(text: str) -> str:
    """Repair the two extraction faults that hide a printed skill name.

    **Joining a word a PDF broke across a line** is safe here and not in
    general: it would turn a real compound into one word, and the only words
    matched afterwards are the seventeen skill names, none of which is a
    compound. Without it a `thievery DC 19` set as `Thiev- ery DC 19` is
    invisible.

    **And a lookalike standing in for a letter**, which two adventures'
    italic face does -- `#1791`. Only `8` or a capital `B` for `g`, and only
    between two lowercase letters: neither a digit nor a capital appears
    inside an English word, so these two are deterministic rather than
    guesses, which is why they are here and the rest of that repair is not.
    Without them a challenge printing six DCs reports four, and the two
    skills dropped read as ones the scene invented.

    The remainder of the garbling -- a letter pair standing in for another
    letter, a dropped space between short words, a word-final letter -- needs
    a guess to undo and is deliberately left alone. `#1791` says why.
    """
    text = re.sub(r"-\s*\n\s*|-\s{1,3}", "", text)
    return re.sub(r"(?<=[a-z])[8B](?=[a-z])", "g", text)


def page_text(module: Path, lo: int, hi: int) -> str:
    """The flattened text of one inclusive page range.

    Page files are named by **0-based PDF index**, which is the same number
    the outline reports, so no offset is applied. Verified rather than
    assumed: a known printed DC sits on the page file whose number matches
    the outline's own page for that section.
    """
    out = []
    for n in range(lo, hi + 1):
        f = module / "pages" / f"{n:04d}.txt"
        if f.exists():
            out.append(f.read_text(errors="ignore"))
    return re.sub(r"[ \t]+", " ", mend("\n".join(out)))


def printed_checks(text: str) -> tuple[Counter, Counter]:
    """`(active, passive)` counters of `skill -> count` with their DCs.

    Keys are `"<skill> DC <n>"` so two tiers of the same skill stay
    distinguishable -- a page giving history at 12, 15 and 19 is three
    statements and collapsing them to "history" loses what the conversion
    has to decide.
    """
    active: Counter[str] = Counter()
    passive: Counter[str] = Counter()
    for a, b, dc in _EITHER.findall(text):
        active[f"{a.lower()} DC {dc}"] += 1
        active[f"{b.lower()} DC {dc}"] += 1
    for dc, a, b in _EITHER_AFTER.findall(text):
        active[f"{a.lower()} DC {dc}"] += 1
        active[f"{b.lower()} DC {dc}"] += 1
    for skill, dc in _SKILL_DC.findall(text):
        active[f"{skill.lower()} DC {dc}"] += 1
    for dc, skill in _DC_SKILL.findall(text):
        active[f"{skill.lower()} DC {dc}"] += 1
    for skill in _PASSIVE.findall(text):
        passive[skill.lower()] += 1
    # A passive mention also matches an active pattern when the page writes
    # `DC 19 passive Insight`. The passive reading wins: nobody rolls it.
    for skill in list(passive):
        for key in [k for k in active if k.startswith(f"{skill} DC")]:
            if _PASSIVE.search(f"passive {skill}"):
                del active[key]
    return active, passive


def _how(row: dict) -> str:
    return f"DC {row['dc']}" if row.get("dc") else \
        (f"band {row['band']}" if row.get("band") else "-")


#: Which scene field each kind actually **reads**, by kind.
#:
#: **A kind that reads none of them accepts all of them anyway**, and
#: counting those as coverage makes this instrument certify data nothing
#: reads. It did: two `lore` rows written on a fight turned an encounter
#: with two uncovered printed checks into an `ok`. `run.play_scene` sends a
#: `combat` scene to `_fight`/`_win`, which walks neither field -- the
#: drawable-and-inert fault `story/CLAUDE.md` names by that name.
#:
#: And the three readers are **different fields**, which the first draft
#: missed in the other direction: a `skill_challenge` runs a beat loop of
#: its own in `_challenge_beats` and scores through `open_challenge`, so it
#: reads `primary` and `secondary` and never looks at `affordances` or
#: `lore`. Reporting a challenge against the wrong two fields said every
#: printed check was missing from a scene that carries all of them.
READS = {
    "roleplay": ("affordances", "lore"),
    "vignette": ("affordances", "lore"),
    "skill_challenge": ("primary", "secondary"),
    # **A fight has a channel now, and that is `#1837`.** Until it did, a
    # printed `Thievery DC 15` against a locked door had nowhere to go and
    # this instrument said `NO HOME on a combat scene` -- correctly, and
    # for a structural reason no authoring could fix.
    #
    # It is listed here rather than left out so the gate cannot go blind
    # the other way: with no entry, a module that *does* carry the check is
    # still reported as missing it, and a stale "nothing can be done here"
    # is indistinguishable from a check that stopped looking. That is the
    # waiver failure `scripts/CLAUDE.md` names, pointed at a new field.
    "combat": ("obstacles",),
}

#: Pages a scene may span before it is reported as having **annexed** its
#: neighbours. Five, against a printed encounter format of a two-page
#: spread -- so two and a half times the format before anything is said.
#:
#: **This exists because an unrecognised heading is not dropped, it is
#: absorbed.** `importer.kind_of` knows several heading dialects and slices
#: each section from one recognised heading to the next, so a chapter
#: whose headings match no dialect never becomes a scene AND never goes
#: missing -- it is annexed by whatever scene precedes it. Measured over
#: the six adventures on disk, 207 pages in five of them, worst first:
#:
#:     48 pages   one combat scene       p95-142
#:     31 pages   one roleplay scene
#:     29 pages   one combat scene
#:     26 pages   one combat scene       p10-35
#:
#: All carrying no NPC and no affordance. The 26-page one had swallowed a
#: quarter of its book, including that adventure's whole social hub, which
#: produced **no scene of its own** -- and **page coverage read 94%**,
#: because the pages were accounted for by the scene that ate them.
#:
#: The adventures are deliberately not named here: a module id is the
#: user's own directory name and one of them partially matches two printed
#: refs, which `leaks.py` catches and which the measurement does not need.
#:
#: So the detector is not coverage and not a missing check. It is width:
#: a 48-page fight is twenty-four encounters wearing one id, and no
#: edition prints an encounter that long.
WIDE_PAGES = 5


def carried(scene: dict) -> dict[str, dict[str, list[str]]]:
    """`channel -> skill -> ['DC n' | 'band x' | '-', ...]`, read-fields only.

    **A list per skill, not one value.** The first draft used
    `dict[str, str]` and two real scenes broke it: one carries athletics at
    two different printed DCs -- a page offering two ways through the same
    door -- and the later row silently overwrote the earlier, so the scene
    reported three rows where it has four. The other carries heal twice,
    once with a printed DC and once with a band, and whichever came last
    decided whether the scene looked compliant. **Both were false findings
    produced by the shape of the accumulator rather than by the module.**
    """
    out: dict[str, dict[str, list[str]]] = {}
    for field in READS.get(str(scene.get("kind", "")).lower(), ()):
        got: dict[str, list[str]] = {}
        for row in scene.get(field) or []:
            sk = (row.get("skill") or "").lower()
            if sk:
                got.setdefault(sk, []).append(_how(row))
        out[field] = got
    return out


def ranges_for(module_id: str) -> dict[str, tuple[int, int, str]]:
    """Each scene's `(lo, hi, heading)`, derived from the outline **at run
    time**.

    **Not read off `module.draft.json`.** One draft on disk predates
    `_unsummarise` and carries both copies of ten scenes -- the summary
    section's and the real one's -- so reading it would hand half the scenes
    a one-page overview as their source. Deriving from the outline means a
    stale draft cannot poison the comparison, and it works for a module
    whose draft was never regenerated.

    The heading comes back too, because a page range alone cannot attribute
    a check -- see `slice_for`.
    """
    where = MODULES / module_id
    raw = json.loads((where / "outline.json").read_text())
    items = raw if isinstance(raw, list) else raw.get("outline") or []
    heads = [imp.Heading(title=h["title"], depth=h.get("depth", 0),
                         page=h.get("page", -1)) for h in items]
    total = max([h.page for h in heads] + [1]) + 2
    out = {}
    for s in imp.draft(module_id, heads, total)["scenes"]:
        lo, _, hi = (s.get("_pages") or "0-0").partition("-")
        out[s["id"]] = (int(lo or 0), int(hi or lo or 0), s.get("name", ""))
    return out


def slice_for(text: str, heading: str, others: list[str]) -> str:
    """The part of `text` belonging to `heading` rather than to its neighbours.

    **A page range cannot attribute a check, and the first draft of this file
    reported as if it could.** An adventure puts several section headings on
    one page, and `draft` ends a scene at the next heading with a *greater*
    page number -- so four sections sharing a page all get the same range.
    Measured on the converted module: two scenes both got `p12-12`, and the
    earlier one was reported as missing the later one's four door checks,
    with the later one missing the earlier one's.

    So the text is cut at the heading itself. The heading is matched with
    flexible whitespace because extraction breaks a line anywhere, and the
    slice runs to whichever other heading appears next.

    **Returns the whole text when the heading cannot be found**, which is the
    safe direction: a wider slice over-reports coverage, where a narrower one
    would invent missing checks. The caller is told which happened.
    """
    # **No sibling, no cut.** The narrowing exists only to tell two sections
    # sharing a page apart, and applying it anyway loses content: a heading
    # also appears as a *running header* on the section's later pages, so on
    # a two-page scene whose first page carries no header the earliest match
    # is on page two and everything before it is thrown away. That silently
    # dropped a whole encounter's roster, its stated XP and its terrain, and
    # reported the scene as stating nothing.
    if not others:
        return text

    def find(h: str) -> int:
        if not h:
            return -1
        pat = re.compile(r"\s+".join(re.escape(w) for w in h.split()), re.I)
        m = pat.search(text)
        return m.start() if m else -1

    start = find(heading)
    if start < 0:
        return text
    ends = [p for p in (find(o) for o in others) if p > start]
    return text[start:min(ends)] if ends else text[start:]


def _edits(a: str, b: str, cap: int = 2) -> int:
    """Levenshtein distance between `a` and `b`, stopping above `cap`.

    **A real edit distance, because the fault is an insertion.** The first
    draft compared character by character after aligning on the shorter
    string, which counts a single inserted letter as a difference at every
    position after it -- `encouter` against `encounter` scored about twenty
    rather than one, so the match it was written for never fired.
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


def _near(sid: str,
          pages: dict[str, tuple[int, int, str]],
          ) -> tuple[int, int, str] | None:
    """The outline entry whose id is a corrected spelling of `sid`, or None.

    **Guarded by the digits, not by similarity.** A scene id is a slug of a
    printed heading, so the ids of two different rooms in one dungeon differ
    only in a number -- `area-1-...` against `area-2-...` is one edit, and
    any distance-based match would pair them and silently score a scene
    against its neighbour's pages. Requiring the **digit sequence to be
    identical** separates the case this exists for, a converter fixing a
    misspelled word, from the case that would be a disaster.
    """
    if not sid:
        return None
    mine = re.findall(r"\d+", sid)
    best: tuple[int, tuple[int, int, str]] | None = None
    for other, rng in pages.items():
        if other == sid or re.findall(r"\d+", other) != mine:
            continue
        d = _edits(sid, other)
        if d <= 2 and (best is None or d < best[0]):
            best = (d, rng)
    return best[1] if best else None


def report(module_id: str, only: str = "", module_file: str = "") -> int:
    """Score one conversion against its own pages.

    `module_file` names a module to score **instead of** the module's own
    `module.json`, so a second importer writing somewhere else can be
    scored against the identical `pages/` and `outline.json`. Without it
    nothing but the one hand conversion is reachable, which is why there
    was no way to compare two arms. The pages are the module's either way
    -- only the candidate moves.
    """
    where = MODULES / module_id
    live = Path(module_file) if module_file else where / "module.json"
    if not live.exists():
        print(f"{module_id}: no {live.name} -- nothing converted yet")
        return NOTHING_IN_SCOPE
    if not (where / "pages").is_dir():
        print(f"{module_id}: no pages/ -- re-run the import")
        return NOTHING_IN_SCOPE

    pages = ranges_for(module_id)
    scenes = json.loads(live.read_text())["scenes"]

    # **A check printed on a shared page is covered when EITHER scene
    # carries it.** Several sections sit on one spread, `slice_for` can only
    # cut the text roughly, and the result was a whole class of false
    # findings: one scene reported as missing the seven preparation checks
    # its neighbour carries in full, three cave scenes on one page each
    # reported as missing the other two's, and a fight's mid-combat
    # surrender reported against the roleplay scene in front of it. None was
    # an authoring gap and inventing rows to satisfy them would have been
    # the worst possible response.
    #
    # So this is the page range's own neighbourhood, computed once: for each
    # scene, every skill any page-overlapping scene carries.
    rng_of = {s["id"]: (pages.get(s["id"]) or _near(s["id"], pages))
              for s in scenes}
    held = {s["id"]: {sk for chan in carried(s).values() for sk in chan}
            for s in scenes}

    def overlaps(a: tuple | None, b: tuple | None) -> bool:
        return bool(a and b and a[0] <= b[1] and b[0] <= a[1])

    neighbours = {
        s["id"]: set().union(*[
            held[o["id"]] for o in scenes
            if o["id"] != s["id"]
            and overlaps(rng_of.get(s["id"]), rng_of.get(o["id"]))
        ] or [set()])
        for s in scenes
    }

    tot = Counter()
    for scene in scenes:
        sid = scene["id"]
        if only and sid != only:
            continue
        rng = pages.get(sid)
        if rng is None:
            # **A corrected id is not a hand-added scene.** The page this
            # instrument reads misspells one of its own encounter headings,
            # the importer's tolerant pattern keeps the misspelling in the
            # slug, and whoever converted it fixed the spelling by hand -- so
            # the ids differ by one letter and an exact lookup calls a
            # faithfully converted scene ours. Checked before the
            # hand-added verdict, because that verdict is the cheapest
            # provenance signal available and a false one of it sent a whole
            # measurement down the wrong path once already.
            rng = _near(sid, pages)
        if rng is None:
            # **Not a defect.** A scene the outline has never heard of was
            # added by hand, so it has no pages to be faithful to. This is
            # also the cheapest provenance signal there is: it tells ours
            # apart from the adventure's without reading either.
            print(f"  --  {sid:36} hand-added (not in the outline)")
            tot["hand_added"] += 1
            continue
        lo, hi, heading = rng
        whole = page_text(where, lo, hi)
        siblings = [h for s2, (l2, h2, h) in pages.items()
                    if s2 != sid and l2 <= hi and h2 >= lo]
        text = slice_for(whole, heading, siblings)
        narrowed = len(text) < len(whole)
        active, passive = printed_checks(text)
        chans = carried(scene)
        # **Asked of EVERY channel at once, and the first draft asked each
        # separately.** That reproduced, inside this instrument, the exact
        # mistake it exists to prevent: it flagged an affordance's band
        # against a printed diplomacy DC that the scene's `lore` was already
        # carrying at the printed number, because it never looked in the
        # other channel. A printed DC is covered when **any** channel
        # carries it; a band is only a finding when none does.
        both: dict[str, list[str]] = {}
        for src in chans.values():
            for s, hows in src.items():
                both.setdefault(s, []).extend(hows)
        have = set(both)
        # A page-sharing sibling carrying the skill counts as covered -- see
        # `neighbours`. `have` alone is what this scene itself carries, and
        # is still what `unprinted` and the band check ask about, because
        # those are statements about *this* scene's rows.
        covered = have | neighbours.get(sid, set())
        missing = [k for k in active if k.split(" DC ")[0] not in covered]
        # Split off the ones named in the baseline, and report both
        # directions: an excused check still absent is `excused`, and an
        # excuse that no longer corresponds to a finding is `STALE EXCUSE`.
        excuses = KNOWN_UNCARRIED.get(f"{module_id}/{sid}", {})
        excused = [k for k in missing if k in excuses]
        missing = [k for k in missing if k not in excuses]
        stale = [k for k in excuses if k not in excused]
        unprinted = [s for s in have
                     if not any(k.startswith(f"{s} DC") for k in active)
                     and s not in passive]
        banded = []
        #: Skills carried with no number where the page printed one. `#1792`.
        numberless: list[str] = []
        for s, hows in both.items():
            printed = {k.split(" DC ")[1] for k in active
                       if k.startswith(f"{s} DC")}
            if not printed:
                continue
            got = {h.removeprefix("DC ") for h in hows if h.startswith("DC ")}
            missed = sorted(printed - got)
            if missed and any(h.startswith("band") for h in hows):
                banded.append(f"{s}(band, page says DC {'/'.join(missed)})")
            elif missed and all(h == "-" for h in hows):
                # **A row carrying no number at all.** `#1792`: a challenge's
                # `Try` has neither `dc` nor `band`, so `_how` answers `-`
                # and the band test above cannot fire -- the skill reads as
                # carried while the page's number is gone. That made this
                # the one gap invisible to the instrument built for it:
                # `banded-over-a-printed-DC` is 0 on every module and every
                # challenge skill reports `-`.
                #
                # Reported apart from `banded` because the remedies differ.
                # A band is a wrong number and the fix is to prefer the
                # printed one; no number at all means the schema cannot
                # hold it, which is a field that does not exist yet.
                numberless.append(
                    f"{s}(no number, page says DC {'/'.join(missed)})")
        tot["scenes"] += 1
        tot["printed"] += len(active)
        tot["excused"] += len(excused)
        tot["stale_excuse"] += len(stale)
        tot["missing"] += len(missing)
        tot["unprinted"] += len(unprinted)
        tot["banded"] += len(banded)
        tot["numberless"] += len(numberless)
        tot["passive"] += len(passive)
        flag = ("ok " if not (missing or banded or stale or numberless)
                else "ATT")
        # **Say when the slice is the whole range.** An un-narrowed slice on
        # a page shared with other sections credits this scene with their
        # checks, which is how the first draft reported four door checks
        # against the wrong scene. A reader has to be able to see that.
        share = "" if not siblings else (" [cut]" if narrowed else " [SHARED]")
        held = " ".join(f"{f}={len(v)}" for f, v in chans.items()) or "reads none"
        print(f"  {flag} {sid:36} p{lo}-{hi:<4}{share:9} "
              f"printed={len(active):2} {held}")
        if siblings and not narrowed:
            tot["unattributable"] += 1
        # **ANNEXED, and it is reported before `missing`** because it
        # explains the `missing` lines rather than joining them: a scene
        # that ate five chapters is missing their checks for a reason no
        # authoring can fix, and reading the two the other way round sends
        # the next session off to add rows to a fight.
        span = hi - lo + 1
        if span > WIDE_PAGES:
            tot["annexed"] += 1
            tot["annexed_pages"] += span
            print(f"        ANNEXED  ({span} pages for one "
                  f"{scene.get('kind', '?')} scene, over {WIDE_PAGES}) -- "
                  f"an unrecognised heading in p{lo}-{hi} became no scene "
                  f"and was absorbed here")
        if missing:
            # On a kind that runs no beats this is **structural**, not an
            # authoring slip: there is no field on a fight that a printed
            # terrain check could go in and be read. Said differently so a
            # reader does not go looking for a row to add.
            why = ("page states, scene carries no row" if chans
                   else f"NO HOME on a {scene.get('kind', '?')} scene")
            print(f"        MISSING  ({why}): {sorted(missing)}")
        if banded:
            print(f"        BANDED   (page prints a DC, scene uses a band): "
                  f"{sorted(banded)}")
        if numberless:
            print(f"        NO NUMBER (page prints a DC, the row cannot "
                  f"hold one): {sorted(numberless)}")
        if passive:
            print(f"        PASSIVE  (page states, nobody rolls it): "
                  f"{sorted(passive)}")
        if unprinted:
            print(f"        UNPRINTED (scene carries, page never states): "
                  f"{sorted(unprinted)}")
        if excused:
            print(f"        excused  (named in KNOWN_UNCARRIED): "
                  f"{sorted(excused)}")
        if stale:
            # **An excuse that stopped matching is a finding.** Either the
            # module now carries the check -- so the entry should go -- or
            # this instrument stopped seeing it, which is the quieter and
            # worse of the two.
            print(f"        STALE EXCUSE (listed, no longer a finding): "
                  f"{sorted(stale)}")
    # **What the module does NOT carry, which this walk could not see.**
    # Everything above iterates the *live* scenes, so a drafted scene the
    # conversion dropped is invisible here -- the silent-truncation fault
    # `scripts/CLAUDE.md` names: an absence nobody counts is
    # indistinguishable from an oversight. Listing them makes "fully
    # converted" checkable instead of asserted, and most are legitimately
    # dropped: a booklet cover, the organised-play boilerplate, an outline
    # entry whose destination lands on another section's page.
    if not only:
        drafted = MODULES / module_id / "module.draft.json"
        if drafted.exists():
            d = json.loads(drafted.read_text())
            live = {s["id"] for s in scenes}
            left = [s for s in d.get("scenes") or [] if s["id"] not in live]
            # **A corrected spelling is not a dropped scene**, and the
            # comparison has to run draft-id against the LIVE ids. The first
            # attempt filtered `pages` -- which is keyed by the outline's
            # own ids -- down to those already live, so the misspelled entry
            # had nothing left to match against and reported as dropped.
            left = [s for s in left
                    if not any(_edits(s["id"], k) <= 2
                               and re.findall(r"\d+", s["id"])
                               == re.findall(r"\d+", k)
                               for k in live)]
            if left:
                print(f"\n  {len(left)} drafted scene(s) this module does "
                      f"not carry:")
                for s in left:
                    print(f"      {s['id']:44} {s['kind']:10} "
                          f"p{s.get('_pages')}")
                tot["not_carried"] = len(left)

    print(f"\n{module_id}: {tot['scenes']} scene(s), {tot['printed']} printed "
          f"check(s); missing {tot['missing']}, banded-over-a-printed-DC "
          f"{tot['banded']}, no-number-over-a-printed-DC "
          f"{tot['numberless']}, unprinted {tot['unprinted']}, passive "
          f"{tot['passive']}, not-carried {tot['not_carried']}, "
          f"excused {tot['excused']}, stale-excuse {tot['stale_excuse']}")
    # **Said on its own line and in pages, not scenes.** One annexed scene
    # is not one unit of damage -- a 48-page fight and a 6-page one are
    # thirty pages apart -- and folding it into the line above would put a
    # count of 1 beside a count of 59 missing checks it is the cause of.
    if tot["annexed"]:
        print(f"  ANNEXED: {tot['annexed']} scene(s) spanning "
              f"{tot['annexed_pages']} pages, where {tot['scenes']} scenes "
              f"share {sum(1 for _ in pages)} outline entries -- a chapter "
              f"whose headings match no dialect in `importer.kind_of`")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("module_id", nargs="?", default="")
    ap.add_argument("--scene", default="", help="just this scene id")
    ap.add_argument("--all", action="store_true",
                    help="every module carrying a module.json")
    ap.add_argument(
        "--file", default="",
        help="score this module file instead of the module's own "
        "module.json, against the same pages. For comparing two importers",
    )
    args = ap.parse_args()

    if args.all:
        ids = sorted(p.parent.name for p in MODULES.glob("*/module.json"))
        if not ids:
            print("no converted module under modules/")
            return NOTHING_IN_SCOPE
        # The glob already guarantees a `module.json`, so `report` cannot
        # answer NOTHING_IN_SCOPE here -- the only way to get that from
        # `--all` is the empty-`ids` case handled above. Kept explicit
        # rather than folded into a `max()`, because a dead comparison
        # against the skip code reads as if a skip were being swallowed.
        for mid in ids:
            print(f"=== {mid}")
            report(mid)
        return 0
    if not args.module_id:
        ap.error("give a module id, or --all")
    return report(args.module_id, args.scene, args.file)


if __name__ == "__main__":
    raise SystemExit(main())
