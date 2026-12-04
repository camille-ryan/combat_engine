#!/usr/bin/env python
"""Are the agent instruction files still inside their budgets?

**The files only ever grow, and nothing measured it.** `#1748` counted the
history: 187 commits across the four largest `CLAUDE.md` files, **zero of
them net-negative**. Not one line had ever been removed on balance, and
`story/CLAUDE.md` went 290 lines to 3,249 in six weeks. `analytics/`
charted the total climbing from 31,376 bytes to 350,376 and the chart was
the only thing watching.

That matters more than a byte count, because these files are loaded into
context on every task that touches the component they govern -- so their
size is a tax on all of it. And the growth was not rules: classified
section by section, **62% of all nine files was reasoning** -- worked
examples, superseded measurements, post-mortems and self-corrections. The
reasoning is worth keeping and was not deleted; `#1748` moved it to a
sibling `NOTES.md`, which is not always loaded.

**So this is the release valve, and it is a ratchet rather than a target.**
Every budget below is a high-water mark with modest headroom: it is set
*above* what the file holds today, so the instrument is green on arrival
and goes red when a file grows past it. Lowering a budget is a deliberate
act that follows a trim -- never the other way round.

**Why headroom rather than the exact current count.** An exact mark reds on
the next commit that adds one genuine rule, and `scripts/CLAUDE.md` argues
in four separate places that a gate reddening on normal progress gets
routed around. So each run prints the headroom left, which makes the drift
visible for a while before it is a failure -- the same shape as
`audited.json`'s per-ref baseline, which names what moved in both
directions rather than scoring a total.

**`NOTES.md` is deliberately not capped.** It is where the reasoning went,
and capping it would rebuild the problem one file over. It is also not
loaded by default, which is the whole point of the split. The omission is
stated here so a later reader does not read it as an oversight and "fix"
it.

**What this does NOT check.** It counts lines; it cannot tell a rule from a
post-mortem, so a file can stay inside its budget and still fill up with
history. The only gate on *content* is the second assertion below -- that a
file with a sibling `NOTES.md` points at it -- and the judgement stays
human. A count against a budget is the cheapest thing that would have
caught the thing that actually happened.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BASELINE = Path(__file__).resolve().parent / "fixtures" / "docs.json"

#: A rules file narrating its own past text. Camille, shown the first draft
#: of this very instrument's commit, which had added one:
#:
#:   > *"this paragraph used to say" etc. Isn't this the same kind of
#:   > reasoning cruft that we already had?*
#:
#: It is, and it is the single commonest shape of it -- 27 lines across five
#: files, 15 in the root one. A sentence explaining what this document used
#: to get wrong is **reasoning about the document**, which is one layer
#: further from a rule than the worked examples `#1748` moved out. The rule
#: survives without it and the correction belongs in `NOTES.md`, where the
#: history lives.
#:
#: Narrow on purpose: every clause is the file talking about *its own* prior
#: wording. "The compendium's census went stale" is a fact about the world
#: and must not match.
NARRATIVE = re.compile(
    r"used to (say|read|tell|describe|hold|state|warn|carry)"
    r"|(this|that) (file|paragraph|bullet|table|section|sentence|line|note"
    r"|list|row)\s+(said|read|carried|claimed)"
    r"|\bthis said\b|(has|had) gone stale|told on itself|which is the joke",
    re.I,
)

#: path -> the most lines it may hold. Above today's count, deliberately:
#: see the module docstring on why an exact mark is the wrong shape.
#:
#: **Every one is now a post-trim measurement.** `#1748` distilled all nine
#: files: 6,433 lines of rules-and-reasoning became 2,392 of rules, with the
#: reasoning in five sibling `NOTES.md` files. So these are no longer
#: arrival sizes to be worked down -- they are what the rules actually need,
#: plus headroom for the next few. Coming down further is welcome; going up
#: wants a reason in the commit.
BUDGETS: dict[str, int] = {
    "CLAUDE.md": 650,
    "scripts/CLAUDE.md": 450,
    "src/combat_engine/api/CLAUDE.md": 125,
    "src/combat_engine/content/CLAUDE.md": 400,
    "src/combat_engine/engine/CLAUDE.md": 175,
    "src/combat_engine/etl/CLAUDE.md": 175,
    "src/combat_engine/policy/CLAUDE.md": 175,
    "src/combat_engine/story/CLAUDE.md": 550,
    "web/CLAUDE.md": 75,
}


def _tracked() -> list[str]:
    """Every tracked `CLAUDE.md`, from git rather than from a glob.

    A glob would walk `.claude/worktrees/`, which holds whole stale
    checkouts of this repo -- their own `CLAUDE.md` copies are another
    branch's and are nobody's business here. `leaks.py` reads the tree the
    same way and for the same reason.
    """
    out = subprocess.run(
        ("git", "ls-files", "*CLAUDE.md"),
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    return sorted(line for line in out.stdout.splitlines() if line)


def _budgets(problems: list[str]) -> int:
    """Is every tracked `CLAUDE.md` inside its budget, and does each have one?

    **An unbudgeted file is a failure, not a skip.** A new component file
    would otherwise be the one thing this instrument cannot see, which is
    the "a check that runs on half its runs is not a check" fault
    `scripts/CLAUDE.md` opens with.
    """
    bad = 0
    tracked = _tracked()
    rows: list[tuple[str, int, int]] = []

    for rel in tracked:
        held = len((ROOT / rel).read_text().splitlines())
        budget = BUDGETS.get(rel)
        if budget is None:
            problems.append(
                f"  {rel}: {held} lines and NO BUDGET. Add one to "
                f"`docs.BUDGETS` -- above what it holds today, so it is a "
                f"ratchet and not a target.")
            bad = 1
            continue
        rows.append((rel, held, budget))
        if held > budget:
            problems.append(
                f"  {rel}: {held} lines against a budget of {budget}, "
                f"OVER by {held - budget}. Move the reasoning -- the worked "
                f"examples and the measurements behind a rule -- to the "
                f"sibling NOTES.md, which is uncapped and is not always "
                f"loaded. Lower the budget only after a trim, never to make "
                f"this pass.")
            bad = 1

    missing = sorted(set(BUDGETS) - set(tracked))
    for rel in missing:
        problems.append(
            f"  {rel}: budgeted here but not a tracked file. It was renamed, "
            f"deleted, or untracked -- fix `docs.BUDGETS`, and check "
            f"`analytics/collect.sh` and `analytics/charts.py`, which name "
            f"these paths too.")
        bad = 1

    print(f"budgets   {len(rows)} files")
    for rel, held, budget in rows:
        left = budget - held
        flag = "OVER" if left < 0 else f"{left} left"
        print(f"  {held:>5} / {budget:<5} {flag:>10}  {rel}")
    if rows:
        print(f"  {sum(h for _r, h, _b in rows):>5} / "
              f"{sum(b for _r, _h, b in rows):<5} "
              f"{'total':>10}")
    return bad


def _pointers(problems: list[str]) -> int:
    """Does a file with a sibling `NOTES.md` point at it?

    The split only works if a reader of the rules knows where the reasoning
    went. Without this, a trim that moves 3,000 lines out reads to the next
    session as 3,000 lines deleted -- and the next thing they do is write
    the argument back into the rules file, which is how it grew the first
    time.

    Checks for the filename rather than for a sentence, so rewording the
    pointer is free and removing it is not.
    """
    bad = 0
    found = 0
    for rel in _tracked():
        notes = (ROOT / rel).parent / "NOTES.md"
        if not notes.exists():
            continue
        found += 1
        if "NOTES.md" not in (ROOT / rel).read_text():
            problems.append(
                f"  {rel}: a sibling NOTES.md exists and this file never "
                f"names it. A reader of the rules cannot find the reasoning, "
                f"and the next session writes it back in here.")
            bad = 1
    print(f"pointers  {found} files have a NOTES.md beside them")
    return bad


def _said(line: str) -> str:
    """One matched line, normalised so the baseline keys on its words."""
    return " ".join(line.split()).lower()


def _narrative(problems: list[str], *, record: bool = False) -> int:
    """Is any rules file narrating its own past text, beyond the baseline?

    **Per line, not per count**, and that is the whole design. A count
    against a count cannot tell one narrative removed from one added, which
    is the hole `scripts/CLAUDE.md` describes a count-against-zero leaving.
    So the baseline lists the lines, and it is strict in *both* directions:
    a new one is red, and a listed one that has gone is **also** red, so the
    file gets tightened as passes two and three clean it up rather than
    carrying an allowance nobody shrinks.

    It may only ever shrink. `--record` is for after a cleanup, never for
    making a red run green -- the same rule as `keywords.py` and
    `targets.py`, whose baselines have the same shape for the same reason.
    """
    held = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    found: dict[str, list[str]] = {}

    for rel in _tracked():
        hits = [_said(line)
                for line in (ROOT / rel).read_text().splitlines()
                if NARRATIVE.search(line)]
        if hits:
            found[rel] = sorted(hits)

    if record:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps(found, indent=2, sort_keys=True) + "\n")
        total = sum(len(v) for v in found.values())
        print(f"recorded {total} line(s) across {len(found)} file(s)")
        return 0

    bad = 0
    total = sum(len(v) for v in found.values())
    for rel in sorted(set(found) | set(held)):
        mine, theirs = found.get(rel, []), held.get(rel, [])
        for line in sorted(set(mine) - set(theirs)):
            problems.append(
                f"  {rel}: a new line narrating this file's own past "
                f"wording. Put the correction in the sibling NOTES.md and "
                f"leave the rule here:\n      {line[:100]}")
            bad = 1
        for line in sorted(set(theirs) - set(mine)):
            problems.append(
                f"  {rel}: the baseline lists a line that is no longer "
                f"there. Good -- tighten it with `docs.py --record` in the "
                f"same commit:\n      {line[:100]}")
            bad = 1

    print(f"narrative {total} line(s) against a baseline of "
          f"{sum(len(v) for v in held.values())}")
    return bad


def main() -> int:
    if "--record" in sys.argv:
        return _narrative([], record=True)
    problems: list[str] = []
    bad = _budgets(problems) | _pointers(problems) | _narrative(problems)
    if problems:
        print()
        for line in problems:
            print(line)
    else:
        print("every instruction file is inside its budget")
    return bad


if __name__ == "__main__":
    sys.exit(main())
