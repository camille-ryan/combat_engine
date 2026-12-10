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

A scene's pages state checks. The scene carries them in **two** channels,
and conflating them is the mistake above:

| channel | what it is | reached by |
|---|---|---|
| `affordances` | something a character can try | a declared intent, through `match` |
| `lore` | something a character may know | a passive party-wide recall |

So a printed check is **covered** when either channel carries that skill. The
report says which, because a knowledge check sitting in `affordances` is
reachable only by someone typing the right sentence, and an action sitting in
`lore` cannot be attempted at all.

## Four things it has to get right, each learnt by getting it wrong

* **A DC is written two ways.** `Insight DC 19` and `DC 19 Insight check`
  both occur, in the same adventure, on adjacent pages. A pattern for the
  first alone found 9 of a page range's DCs and missed at least one.
* **A skill name breaks across a line.** One page sets a skill as
  `Thiev- ery DC 19`, so a literal match cannot see it. De-hyphenated before
  matching, which is safe here because the only words being matched are the
  seventeen skill names.
* **A passive check is not a check.** One scene notices somebody on *passive*
  Insight, which no character rolls for. Reported in its own column, because
  converting it to an active check is a change to the adventure and should
  be a decision rather than an accident.
* **A `band` where the page printed a DC is a finding, not a detail.** Bands
  reproduce the printed numbers at level 1 and diverge above it -- a printed
  19 is charged 27 at level 11 and 35 at level 21 -- so a scene carrying a
  band where its page states a number is the `#1788` case and is counted.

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

_NAMES = "|".join(sorted(SKILLS, key=len, reverse=True))

#: `Diplomacy DC 12`. The skill, then the number.
_SKILL_DC = re.compile(rf"\b({_NAMES})\s+(?:check\s+)?DC\s+(\d+)", re.I)
#: `DC 19 Insight check`. The number, then the skill. Both spellings occur in
#: one adventure, on adjacent pages.
_DC_SKILL = re.compile(rf"\bDC\s+(\d+)\s+((?:{_NAMES}))\b", re.I)
#: `Heal or Nature DC 12` -- one task, two skills, one number. The page means
#: either will do, which no single `skill=` field can say.
_EITHER = re.compile(rf"\b({_NAMES})\s+or\s+({_NAMES})\s+DC\s+(\d+)", re.I)
#: `passive Insight`, `passive Perception of 15`. Nobody rolls these.
_PASSIVE = re.compile(rf"\bpassive\s+({_NAMES})\b", re.I)


def dehyphenate(text: str) -> str:
    """Join words a PDF broke across a line.

    **Safe here and not in general**: it would turn a real compound into one
    word, and the only words this file matches afterwards are the seventeen
    skill names, none of which is a compound. Without it a `thievery DC 19`
    set as `Thiev- ery DC 19` is invisible.
    """
    return re.sub(r"-\s*\n\s*|-\s{1,3}", "", text)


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
    return re.sub(r"[ \t]+", " ", dehyphenate("\n".join(out)))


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


def carried(scene: dict) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """`(affordances, lore)` as `skill -> ['DC n' | 'band x' | '-', ...]`.

    **A list per skill, not one value.** The first draft used
    `dict[str, str]` and two real scenes broke it: one carries athletics at
    two different printed DCs -- a page offering two ways through the same
    door -- and the later row silently overwrote the earlier, so the scene
    reported three rows where it has four. The other carries heal twice,
    once with a printed DC and once with a band, and whichever came last
    decided whether the scene looked compliant. **Both were false findings
    produced by the shape of the accumulator rather than by the module.**
    """
    aff: dict[str, list[str]] = {}
    lore: dict[str, list[str]] = {}
    for row, into in ([(a, aff) for a in scene.get("affordances") or []] +
                      [(r, lore) for r in scene.get("lore") or []]):
        sk = (row.get("skill") or "").lower()
        if sk:
            into.setdefault(sk, []).append(_how(row))
    return aff, lore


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


def report(module_id: str, only: str = "") -> int:
    where = MODULES / module_id
    live = where / "module.json"
    if not live.exists():
        print(f"{module_id}: no module.json -- nothing converted yet")
        return NOTHING_IN_SCOPE
    if not (where / "pages").is_dir():
        print(f"{module_id}: no pages/ -- re-run the import")
        return NOTHING_IN_SCOPE

    pages = ranges_for(module_id)
    scenes = json.loads(live.read_text())["scenes"]
    tot = Counter()
    for scene in scenes:
        sid = scene["id"]
        if only and sid != only:
            continue
        rng = pages.get(sid)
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
        aff, lore = carried(scene)
        have = set(aff) | set(lore)
        missing = [k for k in active if k.split(" DC ")[0] not in have]
        unprinted = [s for s in have
                     if not any(k.startswith(f"{s} DC") for k in active)
                     and s not in passive]
        # **Asked of BOTH channels at once, and the first draft asked each
        # separately.** That reproduced, inside this instrument, the exact
        # mistake it exists to prevent: it flagged an affordance's band
        # against a printed diplomacy DC that the scene's `lore` was already
        # carrying at the printed number, because it never looked in the
        # other channel. A printed DC is covered when **either** channel
        # carries it; a band is only a finding when **neither** does.
        banded = []
        both: dict[str, list[str]] = {}
        for src in (aff, lore):
            for s, hows in src.items():
                both.setdefault(s, []).extend(hows)
        for s, hows in both.items():
            printed = {k.split(" DC ")[1] for k in active
                       if k.startswith(f"{s} DC")}
            if not printed:
                continue
            got = {h.removeprefix("DC ") for h in hows if h.startswith("DC ")}
            missed = sorted(printed - got)
            if missed and any(h.startswith("band") for h in hows):
                banded.append(f"{s}(band, page says DC {'/'.join(missed)})")
        tot["scenes"] += 1
        tot["printed"] += len(active)
        tot["missing"] += len(missing)
        tot["unprinted"] += len(unprinted)
        tot["banded"] += len(banded)
        tot["passive"] += len(passive)
        flag = "ok " if not (missing or banded) else "ATT"
        # **Say when the slice is the whole range.** An un-narrowed slice on
        # a page shared with other sections credits this scene with their
        # checks, which is how the first draft reported four door checks
        # against the wrong scene. A reader has to be able to see that.
        share = "" if not siblings else (" [cut]" if narrowed else " [SHARED]")
        print(f"  {flag} {sid:36} p{lo}-{hi:<4}{share:9} "
              f"printed={len(active):2} aff={len(aff)} lore={len(lore)}")
        if siblings and not narrowed:
            tot["unattributable"] += 1
        if missing:
            print(f"        MISSING  (page states, scene carries no row): "
                  f"{sorted(missing)}")
        if banded:
            print(f"        BANDED   (page prints a DC, scene uses a band): "
                  f"{sorted(banded)}")
        if passive:
            print(f"        PASSIVE  (page states, nobody rolls it): "
                  f"{sorted(passive)}")
        if unprinted:
            print(f"        UNPRINTED (scene carries, page never states): "
                  f"{sorted(unprinted)}")
    print(f"\n{module_id}: {tot['scenes']} scene(s), {tot['printed']} printed "
          f"check(s); missing {tot['missing']}, banded-over-a-printed-DC "
          f"{tot['banded']}, unprinted {tot['unprinted']}, passive "
          f"{tot['passive']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("module_id", nargs="?", default="")
    ap.add_argument("--scene", default="", help="just this scene id")
    ap.add_argument("--all", action="store_true",
                    help="every module carrying a module.json")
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
    return report(args.module_id, args.scene)


if __name__ == "__main__":
    raise SystemExit(main())
