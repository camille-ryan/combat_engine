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
    "CLAUDE.md": 320,
    "scripts/CLAUDE.md": 440,
    "src/combat_engine/api/CLAUDE.md": 125,
    "src/combat_engine/content/CLAUDE.md": 380,
    "src/combat_engine/engine/CLAUDE.md": 165,
    "src/combat_engine/etl/CLAUDE.md": 175,
    "src/combat_engine/policy/CLAUDE.md": 175,
    "src/combat_engine/story/CLAUDE.md": 530,
    "web/CLAUDE.md": 80,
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


#: A command this gate may execute. **An allowlist, never a deny list**, and
#: the asymmetry is the whole safety argument: a gate that runs whatever it
#: finds in a markdown file would one day find `build.py` (which opens by
#: deleting the database), `check.py --all` (35 minutes), `--record` or
#: `--save` (a baseline write). Those are the six things the root file says
#: have a single owner, and a documentation check is not it.
#:
#: So only read-only queries run. Everything else is **skipped and
#: counted**, because a quiet skip is not a check.
RUNNABLE = ("grep ", "find ", "wc ", "ls ", "sort ", "uv run python -c",
            "git ls-files", "git log", "git rev-parse")

#: Never run, even if something above matches after a pipe.
FORBIDDEN = (">", ">>", "rm ", "--record", "--save", "--freeze", "--all",
             "--bless", "scripts/build", "scripts/check", "nohup", "curl ",
             "git add", "git commit", "git checkout", "unlink")


def _baseline() -> dict[str, object]:
    """`fixtures/docs.json`, or an empty one.

    Three checks share the file, each keyed by its own name, so a `--record`
    after a cleanup rewrites all three together and they cannot drift apart.
    """
    if not BASELINE.exists():
        return {}
    loaded = json.loads(BASELINE.read_text())
    return loaded if isinstance(loaded, dict) else {}


def _held_runs(key: str) -> list[str]:
    """The `duplication` or `numbers` section: a flat list of strings."""
    held = _baseline().get(key)
    return [str(x) for x in held] if isinstance(held, list) else []


def _held_narrative() -> dict[str, list[str]]:
    """The `narrative` section: file -> the lines baselined in it."""
    held = _baseline().get("narrative")
    if not isinstance(held, dict):
        return {}
    return {str(k): [str(x) for x in v] for k, v in held.items()
            if isinstance(v, list)}


def _commands(problems: list[str]) -> int:
    """Does every runnable command in a `CLAUDE.md` actually work?

    **This exists because the rule it enforces was broken by the commit
    that wrote the rule.** `#1748` replaced decayable numbers with the
    commands that answer them — and two of those commands did not work.
    `content/CLAUDE.md` said `find . -name '*.py' | wc -l`, which from a
    session's actual working directory answers **11,677** where the truth is
    841: a *worse* failure than the stale `677` it replaced, because 677 at
    least looked like a count of content modules. `web/CLAUDE.md`'s endpoint
    grep matched nothing at all, the paths being template literals.

    So "write the command instead of the number" is only an improvement if
    the command is **run from the repo root and its output read**. A command
    nobody executed is exactly as trustworthy as a number nobody measured,
    and it looks more trustworthy, which is worse.

    Empty output is a failure too. Both real bugs returned successfully:
    one printed a wrong number, the other printed nothing.
    """
    bad = 0
    ran = skipped = 0
    for rel in _tracked():
        text = (ROOT / rel).read_text()
        for cmd in _fenced(text):
            if any(f in cmd for f in FORBIDDEN) or "<" in cmd:
                skipped += 1
                continue
            if not cmd.startswith(RUNNABLE):
                skipped += 1
                continue
            ran += 1
            try:
                out = subprocess.run(cmd, shell=True, cwd=ROOT, timeout=120,
                                     capture_output=True, text=True)
            except subprocess.TimeoutExpired:
                problems.append(f"  {rel}: command timed out:\n      {cmd}")
                bad = 1
                continue
            if out.returncode != 0:
                why = (out.stderr or "").strip().splitlines()
                problems.append(
                    f"  {rel}: command exits {out.returncode}:\n"
                    f"      {cmd}\n      {why[0] if why else ''}")
                bad = 1
            elif not out.stdout.strip() and _answers(cmd):
                problems.append(
                    f"  {rel}: command succeeds and prints NOTHING, so it "
                    f"answers no question:\n      {cmd}")
                bad = 1
    print(f"commands  {ran} run, {skipped} not runnable from here "
          f"(a placeholder, or on the forbidden list)")
    return bad


def _answers(cmd: str) -> bool:
    """Is this command asked for an answer, or is it an assertion?

    Empty output is a failure for the first and correct for the second.
    `python -c "import combat_engine.content.items.implement_b"` is the
    worked case: it is the smoke-import a content author runs before
    writing, and printing nothing is exactly what success looks like. The
    first draft of this check called it a defect.
    """
    return any(k in cmd for k in
               ("print(", "wc ", "sort", "grep", "find ", "ls ", "ls_files"))


def _fenced(text: str) -> list[str]:
    """Commands inside fenced blocks, one per line, description stripped.

    These files write a command and its gloss on one line, separated by a
    run of spaces (`uv run scripts/check.py      every instrument`), so the
    gloss has to come off or nothing would parse. A trailing `\\` continues
    onto the next line.
    """
    out: list[str] = []
    inside = False
    buf = ""
    for line in text.splitlines():
        # `lstrip` and not `startswith`: a fence inside a bullet is indented,
        # and the first draft of this missed every one of them -- which was
        # every `uv run python -c` query in the root and `etl/` files, i.e.
        # exactly the commands most worth executing. The check reported "3
        # run" and read as working.
        if line.lstrip().startswith("```"):
            inside = not inside
            continue
        if not inside:
            continue
        body = re.split(r" {3,}", line.strip(), maxsplit=1)[0].strip()
        if not body:
            continue
        if body.endswith("\\"):
            buf += body[:-1]
            continue
        out.append((buf + body).strip())
        buf = ""
    return [c for c in out if c]


def _shingles(text: str, n: int = 8) -> set[str]:
    words = re.sub(r"[^a-z0-9 ]", " ", text.lower()).split()
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def _shared_runs() -> dict[str, list[str]]:
    """Every run of prose that appears in more than one `CLAUDE.md`.

    Split out from the check so neither function has to return two
    different types. Overloading one on a `record=` flag needed four
    `# type: ignore` comments, which `lint.py`'s structural walk refuses
    outright -- correctly, since `ty` does not honour them and the
    signature was simply lying.
    """
    files = _tracked()
    sh = {f: _shingles((ROOT / f).read_text()) for f in files}
    found: dict[str, list[str]] = {}
    for i, a in enumerate(files):
        for b in files[i + 1:]:
            for run in sh[a] & sh[b]:
                found.setdefault(run, [])
                for f in (a, b):
                    if f not in found[run]:
                        found[run].append(f)
    return found


def _duplication(problems: list[str]) -> int:
    """Is any run of prose stated in two `CLAUDE.md` files?

    **One home per rule, and the others point at it.** A rule stated twice
    is a rule that will disagree with itself: the name rule was in five
    files with five scopes, and the marker set in four with four different
    lists, one of which omitted a marker the others documented.

    This is here because stating that rule in a skill did not keep it.
    `#1748` catalogued 28 duplications and its own rewrite **reproduced at
    least 15 of them** — including the one listed first — because each file
    was rewritten from its own original with no cross-file pass. Nothing
    could see that; the per-file budget cannot, by construction.

    Baselined per run rather than counted, like `_narrative`, and for the
    same reason: a count cannot tell one duplication resolved from one
    introduced. The baseline holds the **deliberate** repetition — the
    `NOTES.md` pointer and the "global rules are in the root" line, which
    every component file should carry.
    """
    held = set(_held_runs("duplication"))
    found = _shared_runs()

    bad = 0
    fresh = sorted(set(found) - held)
    # Collapse overlapping runs so one duplicated sentence reports once.
    shown: list[str] = []
    for s in fresh:
        if any(s[:45] in t for t in shown):
            continue
        shown.append(s)
        where = ", ".join(found[s])
        problems.append(
            f"  stated in {len(found[s])} files ({where}) — give the rule "
            f"ONE home and have the others point at it:\n      {s[:95]}")
        bad = 1
    print(f"duplicat. {len(found)} run(s) shared between files, "
          f"{len(held)} of them baselined as deliberate")
    return bad


def _bare_figures() -> dict[str, str]:
    """Normalised line -> the file it is in, for every bare 3+ digit figure."""
    num = re.compile(r"(?<![#\w.`-])\d{3,}(?![\w.`])")
    skip = re.compile(r"#\d+|20\d\d|11434|\bMM3\b")
    found: dict[str, str] = {}
    for rel in _tracked():
        for line in (ROOT / rel).read_text().splitlines():
            if skip.search(line):
                continue
            if num.search(re.sub(r"`[^`]*`", "", line)):
                found[_said(line)] = rel
    return found


def _numbers(problems: list[str]) -> int:
    """Has a decayable figure crept back into a rules file?

    A corpus count, a file count, a wall-clock, a percentage. `#1748` found
    one claim (`cast.py`'s length) stated at three different wrong values
    across three files, the true figure being nearly double the largest of
    them, and the corpus row count stated **eight** ways.

    **A flag or a code constant is fine** — `--sample 300`, `--tries 250`,
    `every 200 rows` are checkable in one grep and usually pinned by a
    driver. A *measurement* is not, so what this catches is a bare figure
    outside a code span. Baselined per line, so the handful that are
    genuinely constants sit in the file and anything new is named.
    """
    held = set(_held_runs("numbers"))
    found = _bare_figures()

    bad = 0
    for line in sorted(set(found) - held):
        problems.append(
            f"  {found[line]}: a bare figure that decays. Write the command "
            f"that answers it, run it from the repo root, and read the "
            f"output:\n      {line[:95]}")
        bad = 1
    print(f"numbers   {len(found)} bare figure(s), "
          f"{len(held)} baselined as constants")
    return bad


def _said(line: str) -> str:
    """One matched line, normalised so the baseline keys on its words."""
    return " ".join(line.split()).lower()


def _self_narration() -> dict[str, list[str]]:
    """File -> its lines that narrate the file's own past wording."""
    found: dict[str, list[str]] = {}
    for rel in _tracked():
        hits = sorted(_said(line)
                      for line in (ROOT / rel).read_text().splitlines()
                      if NARRATIVE.search(line))
        if hits:
            found[rel] = hits
    return found


def _narrative(problems: list[str]) -> int:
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
    held = _held_narrative()
    found = _self_narration()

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


def _record() -> int:
    """Rewrite all three baselines together, after a real cleanup.

    **Never to make a red run green.** The three sections are written in one
    pass so they cannot drift apart, and the counts are printed so the
    direction is visible: a `--record` that *raises* a number wants a reason
    in the commit.
    """
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    narrative = _self_narration()
    duplication = _shared_runs()
    numbers = _bare_figures()
    BASELINE.write_text(json.dumps({
        "narrative": narrative,
        "duplication": sorted(duplication),
        "numbers": sorted(numbers),
    }, indent=2, sort_keys=True) + "\n")
    print(f"recorded: narrative "
          f"{sum(len(v) for v in narrative.values())} line(s), "
          f"duplication {len(duplication)} run(s), "
          f"numbers {len(numbers)} figure(s)")
    return 0


def main() -> int:
    if "--record" in sys.argv:
        return _record()
    problems: list[str] = []
    bad = (_budgets(problems) | _pointers(problems) | _narrative(problems)
           | _commands(problems) | _duplication(problems)
           | _numbers(problems))
    if problems:
        print()
        for line in problems:
            print(line)
    else:
        print("every instruction file is inside its budget, every command "
              "in them runs, and no rule is stated twice")
    return bad


if __name__ == "__main__":
    sys.exit(main())
