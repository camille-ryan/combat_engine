"""Does the code mean what its signatures say? `ty`, on the files that moved.

**Changed files only, and that is the whole design.** Pointed at `engine/`
alone this reports **113** diagnostics, nearly all of them standing debt from
before it existed; pointed at `scripts/drivers.py` it reports **372**. Fixing
that backlog is a project and suppressing it is noise, so neither is what this
is for.

**That drivers figure is a moving target by design** -- `#1398` is working it
down in slices on Camille's *"carry on"*, and it also grows when the rule
suite does, so it has read 166, 1,002, 455, 441, 434 and now 372 at different
times. Do not quote it from here; the command is below and takes seconds.

**The drivers figure said 40 until 2026-12-01, which is 11x out and was the
most misleading number in this file** -- a reader pricing `#1398` off it would
have taken a project for an afternoon. It is not drift in the checker: the
file has grown past 48,000 lines since the figure was taken, and its baseline
entry still holds **0**. Measured with `typecheck.py scripts/drivers.py`,
which is one command and the only honest way to quote it. The `113` above is
left as it was found: pointing this at `src/combat_engine/engine` checks one
unit and reports *"14 carried, at or below baseline"*, so that number could
not be reproduced to confirm or correct it -- do not quote it either without
re-measuring. What it is for is the file you just edited, where the count is normally
zero and anything it says is yours.

**It paid for itself in its first minute**, which is the measurement that
justifies it being here. Three bugs in `features/sorcerer.py`, all committed
an hour earlier, all of them past `ruff`, past `lint.py`, and past `audit`
reporting "2 of 2 rows fire and do something":

* `c.flat(amount, DamageType.FIRE, ...)` -- `dtype` is keyword-only.
* `c.teleport(n, on=me)` -- the parameter is `who=`.
* `c.choose` returns `T | None` and the result went into a dict lookup.

Two of the three would have raised in a real fight and `audit` could not see
them: the branches only run on a `TurnStart` or a `Miss` while the creature
is in one particular phase, which its board never reaches. That is the gap
this fills -- not "is the row written", but "would the code run at all".

Not a gate on the backlog. `--all` exists to look at the standing debt
deliberately, and it is expected to be red.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Where a type error is worth hearing about. `content/` is deliberately out:
#: 783 modules of hand-written rows, written by many agents over a long time,
#: and a row is data more than logic.
#:
#: **This used to end "the per-file run below still covers any content file
#: that actually changed, which is the case that matters", and that was
#: false.** A file outside this tuple is compared against a whole-scope run
#: that never reads it, so `seen` is empty by construction, every diagnostic
#: compares `0 <= baseline`, and `_compare` called all of them scope
#: artifacts. The per-file run looked at content files and discarded
#: everything it found.
#:
#: What it cost: `ty` printed `Object of type Effect has no attribute live`
#: for a content row, exactly and correctly, and this instrument reported
#: `ok`. That row raised `AttributeError` every time its watch fired.
#: `audit.py` reports `0 raise` either way -- its board never poses the
#: trigger -- so the crash was found by a probe playing real fights for an
#: unrelated issue. #1155.
SCOPE = ("src/combat_engine/engine", "src/combat_engine/chargen",
         "src/combat_engine/api", "src/combat_engine/etl", "scripts")


#: An `unresolved-attribute` on a file outside `SCOPE` that is a **real
#: crash** rather than a loose annotation.
#:
#: Measured over `ty check src/combat_engine/content/`: 177 of them, in 14
#: distinct `(type, attribute)` pairs, and **13 of the 14 are benign** for
#: one of two reasons --
#:
#: * the handler is annotated with a **looser or sibling** event class and
#:   receives one that does have the field. `Moved` has no `kind_`;
#:   `MoveStart` and `MoveEnd` both declare it, and that is what the rows
#:   actually get. 37 of the 177 are `Event . actor/target/attacker/...`,
#:   same shape;
#: * the attribute is **attached at runtime** by `engine/`. `expect.py` does
#:   `ev.result = ...`, so `Hit . result` exists when a handler sees it --
#:   22 of the 177.
#:
#: The fourteenth was a genuine `AttributeError` that fired every time its
#: row's watch ran: `Effect . live`. `live` is the **registry**
#: (`Effects.live`), never a field on a hold, and `Effect` has no subclass
#: that carries it.
#:
#: So the discriminator is: **an Event subclass is waived, anything else has
#: to really have the attribute.** Both endemic excuses above are properties
#: of the event hierarchy and of nothing else, so outside it a missing
#: attribute is missing. #1155.
_UNRESOLVED = re.compile(
    r"Object of type `([A-Za-z_][\w]*)` has no attribute `([A-Za-z_]\w*)`")


def _really_absent(fingerprint: str) -> bool:
    """Is this `unresolved-attribute` a crash rather than a loose annotation?

    Fails **closed** -- an unknown type, an unimportable module or a type
    whose name does not resolve is reported as benign, because a guess in
    the other direction reddens ordinary content work and that is how an
    instrument gets routed around.
    """
    if not fingerprint.startswith("unresolved-attribute|"):
        return False
    found = _UNRESOLVED.search(fingerprint)
    if found is None:
        return False
    name, attr = found.groups()
    try:
        import dataclasses

        from combat_engine.engine import components, durations
        from combat_engine.engine import events as ev_mod
    except Exception:
        return False
    if issubclass(getattr(ev_mod, name, type(None)) or type(None),
                  getattr(ev_mod, "Event", type(None))):
        return False
    cls = None
    for mod in (ev_mod, durations, components):
        cls = getattr(mod, name, None)
        if cls is not None:
            break
    if cls is None or not isinstance(cls, type):
        return False
    family = [cls, *_subclasses(cls)]
    for one in family:
        if not dataclasses.is_dataclass(one):
            if hasattr(one, attr):
                return False
            continue
        if attr in {f.name for f in dataclasses.fields(one)} or hasattr(one, attr):
            return False
    return True


def _subclasses(cls: type) -> list[type]:
    out: list[type] = []
    for sub in cls.__subclasses__():
        out.append(sub)
        out.extend(_subclasses(sub))
    return out


def _changed() -> list[str]:
    """Python files that differ from HEAD, staged or not, plus untracked."""
    out: set[str] = set()
    for args in (["diff", "--name-only", "HEAD"],
                 ["ls-files", "--others", "--exclude-standard"]):
        done = subprocess.run(["git", *args], cwd=ROOT,
                              capture_output=True, text=True, check=False)
        out |= {ln.strip() for ln in done.stdout.splitlines() if ln.strip()}
    return sorted(f for f in out if f.endswith(".py") and (ROOT / f).exists())


#: Per-file error counts as of the last time this was blessed. **A baseline
#: that may shrink and must not grow**, which is `fixtures/audited.json`'s
#: contract and is here for the same reason: the content tree carries years
#: of standing type debt, so a file with 6 pre-existing errors must not fail
#: the moment somebody edits an unrelated line in it.
#:
#: The first version of this had no baseline and went red on exactly that --
#: three monster files with 4, 6 and 7 standing errors, none of them near the
#: change. A check that cannot pass stops being read, which `audit.py`'s own
#: docstring records the cost of.
BASELINE = ROOT / "scripts" / "fixtures" / "types.json"

#: **Drift above the baseline on a whole-tree run: reported, not failed.**
#: Distinct from 1, which means "the change in hand put a file over its
#: baseline" and is a fault in that change. A `--all` run finds drift that
#: has already landed, often commits ago -- `scripts/drivers.py` was 29 over
#: before anybody noticed, and the gate then blamed whoever next edited the
#: file. So the wide run names it and `check.py` withholds "all clean"
#: without calling the run unhappy. #870.
DRIFT = 4


#: The key `types.json` records the checker's own version under.
#:
#: Underscore-led so neither `_baseline` nor `_unmigrated` can mistake it
#: for a file entry: the first keeps only `dict` values and the second only
#: `int`, and this is a `str`. Checked, not assumed.
CHECKER_KEY = "_checker"

#: The `ty` release this baseline was measured against, pinned.
#:
#: **`uvx ty` resolves the newest release every run**, so without this the
#: baseline is invalidated by an upstream publish nobody in this project
#: chose -- and `_moved_checker`'s note then cannot tell a renamed rule
#: from code drift, which is the half hour `#1202` and `#1583` each spent.
#:
#: Measured when this was pinned, over the 13 files the gate was naming:
#: `0.0.112` and `0.0.113` produce **byte-identical** output, 554
#: diagnostics each, line for line. So the note was firing on a release
#: that moved nothing while 515 real diagnostics sat above the line.
#:
#: Bumping it is a commit of its own, and what that commit owes is the
#: same diff: run both versions over the files the gate names and say
#: whether anything moved before writing a new baseline.
TY = "0.0.113"


def _checker_version() -> str:
    """What `ty` calls itself right now, or "" if it cannot be asked."""
    try:
        done = subprocess.run(["uvx", f"ty@{TY}", "--version"], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (done.stdout or done.stderr or "").strip().splitlines()[0] \
        if (done.stdout or done.stderr).strip() else ""


def _recorded_checker() -> str:
    """The version the baseline was written against, or ""."""
    if not BASELINE.exists():
        return ""
    try:
        raw = json.loads(BASELINE.read_text())
    except (OSError, ValueError):
        return ""
    got = raw.get(CHECKER_KEY, "")
    return got if isinstance(got, str) else ""


def _version_of(line: str) -> str:
    """`0.0.113` out of `ty 0.0.113 (de148df54 2026-11-28)`.

    The version alone, because that is what a reader means by "the
    checker moved": the build hash and date differ between a release's
    per-platform builds, and comparing them made a pinned checker report
    a move on a second machine. Falls back to the whole line when no
    version is found, which keeps a strange `--version` output comparable
    rather than silently equal to everything.
    """
    got = re.search(r"\b\d+\.\d+\.\d+\b", line or "")
    return got.group(0) if got else (line or "").strip()


def _checker_moved() -> str:
    """A line to print when the checker is not the one the baseline knows.

    **The baseline is keyed on `rule|message` and nothing else**, so it
    cannot tell three things apart: a new fault, a renamed rule, and the
    same diagnostic rendered differently. `#1202` is the first kind of
    event (a `ty` upgrade renaming 36 rules read as 118 new errors) and
    `#1583` is the second (one inferred type rendered
    `dict[Any, None | Any]` instead of `dict[Any | LiteralString, None |
    Any]`, so one entry read as fixed and one as new, net zero).

    Recording the version does not fix either, and is not meant to: it
    makes them **attributable**. A reader seeing "the checker moved" knows
    to suspect the renderer before the tree, which is the half hour each
    of those two issues spent.

    **And the version is pinned now, which is what makes this note worth
    reading.** It used to fire on any release `uvx` happened to fetch:
    two days after a baseline write it named `0.0.112 -> 0.0.113` beside
    515 diagnostics above the line, and both versions produce
    byte-identical output over the 13 files the gate named -- 554 each,
    line for line. So the note was pointing at a renderer that had not
    moved. See `TY`.
    """
    was, now = _recorded_checker(), _checker_version()
    # **Compared on the VERSION, not the whole string, because the build
    # hash is not what "the checker moved" means.** `ty --version` prints
    # `ty 0.0.113 (de148df54 2026-11-28)` -- a version, a build hash and a
    # build date -- and the desktop running the same pinned `ty@0.0.113`
    # reported a string that differed from this Mac's, so the note fired
    # on every remote sweep while the pin was doing its job. A note that
    # cannot stop firing is the thing `--history` exists to prevent.
    #
    # The full string stays in the baseline: a reader wanting the build
    # can see it, and only the comparison narrows. `#1398`.
    if not was or not now or _version_of(was) == _version_of(now):
        return ""
    return (f"the checker moved since this baseline was written"
            f" ({was} -> {now}), so a diagnostic reading NEW may be the"
            f" same fault under a new rule name or a new rendering --"
            f" see #1202 and #1583 before treating it as a regression")


def _baseline() -> dict[str, dict[str, int]]:
    """The recorded diagnostics, `{file: {fingerprint: count}}`.

    **An old per-file count is refused rather than adapted.** A `{file: int}`
    entry carries no fingerprints, so the only honest reading of it is "we
    do not know which errors these were" -- and quietly treating the number
    as a tolerance would reintroduce exactly the blindness #891 is about,
    while looking migrated. `--migrate` is the one command that may read the
    old shape.
    """
    if not BASELINE.exists():
        return {}
    raw = json.loads(BASELINE.read_text())
    return {f: dict(v) for f, v in raw.items() if isinstance(v, dict)}


def _unmigrated() -> dict[str, int]:
    """Entries still in the old per-file-count shape, if any."""
    if not BASELINE.exists():
        return {}
    raw = json.loads(BASELINE.read_text())
    return {f: v for f, v in raw.items() if isinstance(v, int)}


def _total(held: dict[str, dict[str, int]]) -> int:
    return sum(sum(d.values()) for d in held.values())


def _per_file(text: str) -> dict[str, int]:
    """How many errors each file owns. `_owned` collapsed to a count.

    Kept because three callers want the number and nothing else -- the
    scope-artifact re-measure, the `carried` line, and the `--all` clearing
    pass. The *record* is per diagnostic now (see `_owned`); this is a view
    over it.
    """
    return {f: sum(d.values()) for f, d in _owned(text).items()}


def _owned(text: str) -> dict[str, dict[str, int]]:
    """Which diagnostics each file owns: `{file: {fingerprint: count}}`.

    **The record is per diagnostic, not per file, and that is #891.** A
    baseline of `{"scripts/drivers.py": 33}` says a number and nothing about
    *which* 33, so it cannot answer the three questions that matter:

    * is this error one we recorded? -- attribute nothing
    * is it new? -- red, and name it
    * did a recorded one go away? -- lower the baseline for free

    A count collapses all three. Ten errors fixed and ten introduced reads
    as no change, and a commit is blamed for debt it inherited the moment an
    unrelated edit pulls a file into a narrow run's scope.

    **The fingerprint is `rule|message` and deliberately carries no line
    number.** A line drifts whenever anything above it moves, which is the
    same reasoning `impact.py` gives for fingerprinting at function
    granularity rather than by line -- and a baseline that churns on every
    insertion is one nobody can read a diff of.

    **A count per fingerprint, not a set.** `ty` reports the identical
    message more than once in a file -- `scripts/drivers.py` has
    the message "Object of type AttackRolled has no attribute result" twice
    -- and
    a set would collapse them, so fixing one of the two would look like
    fixing neither. The count is what keeps the ratchet honest at that
    grain.

    Ownership is unchanged and is the half that was already hard-won: the
    first `-->` after each `error[`, and only that one.

    **The first `-->` after each `error[`, and only that one.** A diagnostic
    carries its primary location *and* any number of `info:` back-pointers
    -- "Type variable defined here", "function defined here" -- each on its
    own `-->` line. Counting every one of them charged a file for errors it
    does not own, and two things followed:

    * **a file could go over its baseline because somebody edited another
      file.** `engine/events.py` read 3 against a baseline of 1 on a commit
      that did not touch it: one real error, plus two `info:` pointers at
      `events.py:1592` where `Bus.emit`'s type variable is declared, both
      belonging to errors in `engine/durations.py`. Proved by bisect --
      reverting the `events.py` edit left the count at 3.
    * **`scripts/drivers.py:70` was charged twice for `Result.that`'s own
      `def` line**, which is the definition a bad call points back at.

    So the count was never "errors this file owns"; it was "times this file
    was mentioned". `ty` prints one `error[` line per diagnostic, so arming
    on that and taking the next location is exactly ownership.
    """
    out: dict[str, dict[str, int]] = {}
    want = ""
    for line in text.splitlines():
        if line.startswith("error["):
            rule, _, message = line[len("error["):].partition("]:")
            want = f"{rule}|{message.strip()}"
            continue
        if not want:
            continue
        m = re.match(r"\s*-->\s*([^:]+\.py):", line)
        if m:
            held = out.setdefault(m.group(1), {})
            held[want] = held.get(want, 0) + 1
            want = ""
    return out


def _asked_about(reported: dict[str, int], targets: list[str]) -> set[str]:
    """Of the files `ty` reported on, which did this run actually ask about?

    **`ty` reports diagnostics for files it merely imported**, and their
    counts are *lower* than the same files' full-scope counts, because a
    narrower file set resolves fewer types. So the two things a bless must
    not confuse: a file that got better, and a file that was never asked
    about and looks better for it.

    This cost a real baseline. Blessing after a three-file run recorded
    `cast.py` 45 -> 1, `dsl.py` 332 -> 9 and `query.py` 81 -> 7 -- none of
    them edited, none of them a target, every one of those numbers an
    artifact of the scope. It passed the "only ever downward" guard above
    because downward is exactly the direction the artifact points, which is
    why that guard is not sufficient on its own. The next `--all` would have
    been red by ~440 for no reason.

    Worse, the comment in `main` already *claimed* this -- "only the files
    actually checked in this run are touched" -- and nothing did it.

    `targets` is either a list of files or, under `--all`, the `SCOPE`
    directory prefixes, so both forms have to match.
    """
    asked: set[str] = set()
    for f in reported:
        for t in targets:
            t = t.rstrip("/")
            if f == t or f.startswith(t + "/"):
                asked.add(f)
                break
    return asked


def _run(paths: list[str]) -> tuple[int, str]:
    done = subprocess.run(["uvx", f"ty@{TY}", "check", *paths], cwd=ROOT,
                          capture_output=True, text=True, check=False)
    text = done.stdout + done.stderr
    count = sum(1 for ln in text.splitlines() if ln.startswith("error["))
    return count, text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bless", action="store_true",
                    help="record the current diagnostics as the baseline")
    ap.add_argument("--all", action="store_true",
                    help="the whole scope, backlog included")
    ap.add_argument("--migrate", action="store_true",
                    help="convert a per-file-count baseline to fingerprints")
    ap.add_argument("paths", nargs="*", help="specific files")
    args = ap.parse_args()

    stale = _unmigrated()
    if stale and not args.migrate:
        print(f"{len(stale)} baseline entry(ies) still hold a per-file count"
              f" ({sum(stale.values())} error(s)) and carry no fingerprints,"
              f" so nothing can be attributed: {' '.join(sorted(stale))}")
        print("run `typecheck.py --migrate` on a clean tree. #891")
        return 1

    if args.migrate:
        return _migrate(stale)

    if args.paths:
        targets = args.paths
    elif args.all:
        targets = list(SCOPE)
    else:
        targets = _changed()
        if not targets:
            print("no changed Python files")
            return 0

    _, text = _run(targets)
    if args.bless:
        return _bless(text, targets, args.all)
    return _compare(text, targets, args.all)


def _migrate(stale: dict[str, int]) -> int:
    """Turn `{file: count}` into `{file: {fingerprint: count}}`, once.

    **Mechanism only: it must not move a verdict.** So it measures the whole
    `SCOPE` and records exactly what is there, and it **refuses** any file
    whose live total exceeds the count the old baseline allowed -- that is
    pre-existing drift, and recording it would be a loosening dressed up as
    a format change. #891.
    """
    if not stale:
        print("nothing to migrate: every entry already holds fingerprints")
        return 0
    _, text = _run(list(SCOPE))
    live = _owned(text)
    counts = {f: sum(d.values()) for f, d in live.items()}
    in_scope = _asked_about(dict.fromkeys(stale, 0), list(SCOPE))
    over = {f: (counts[f], stale[f]) for f in in_scope
            if counts.get(f, 0) > stale[f]}
    if over:
        for f, (now, was) in sorted(over.items()):
            print(f"  REFUSING {f}: {now} error(s) against an allowance of"
                  f" {was} -- that is drift to fix or argue for, not to"
                  f" migrate")
        return 1
    fresh = {f: dict(live.get(f, {})) for f in in_scope}
    # Entries for files outside `SCOPE` are dropped, which is what `--bless
    # --all` already does to them and for the same reason: this instrument
    # never checks them, so their counts could never go red or be lowered.
    outside = {f: n for f, n in stale.items() if f not in in_scope}
    # **The one key whose value is a string, not a count map.**
    # `BASELINE` is `{file: {diagnostic: count}}` plus `_checker`,
    # which holds the `ty` version the baseline was taken with -- that
    # is what makes a checker upgrade visible instead of silent. The
    # annotation cannot say both, so the write is marked rather than
    # the type widened, which would lose the shape every other reader
    # relies on. #1277.
    fresh[CHECKER_KEY] = _checker_version()  # ty: ignore[invalid-assignment]
    BASELINE.write_text(json.dumps(fresh, indent=2, sort_keys=True) + "\n")
    print(f"migrated {len(fresh)} entry(ies), {_total(fresh)} error(s) across"
          f" {sum(len(d) for d in fresh.values())} distinct diagnostic(s)")
    for f in sorted(fresh):
        was, now = stale[f], sum(fresh[f].values())
        if was != now:
            print(f"  {f}: {was} -> {now} (lower; the live count is what is"
                  f" recorded)")
    if outside:
        print(f"  dropped {len(outside)} entry(ies) outside SCOPE,"
              f" {sum(outside.values())} error(s)")
    return 0


def _compare(text: str, targets: list[str], wide: bool) -> int:
    """Is every diagnostic one the baseline already holds?

    **Not gated by `_asked_about`, deliberately.** A swept-in file's narrow
    count is the *lower* one, so comparing it against a full-scope baseline
    can only ever let it pass -- gating here would discard a real finding to
    tidy up a symmetry. If a swept-in file ever does report higher than its
    baseline, that is a question worth being red about, not a scope artifact
    to waive. Narrowing a check to match a bless is how the loosening in
    `scripts/CLAUDE.md`'s first rule happens.
    """
    base = _baseline()
    now = _owned(text)
    # Per fingerprint, which is the whole of #891: ten fixed and ten
    # introduced used to read as no change.
    over: dict[str, dict[str, tuple[int, int]]] = {}
    for f, held in now.items():
        had = base.get(f, {})
        bad = {fp: (n, had.get(fp, 0)) for fp, n in held.items()
               if n > had.get(fp, 0)}
        if bad:
            over[f] = bad

    # **A target can be over its baseline on scope alone**, and that is not a
    # regression. A count is only comparable against a baseline taken at the
    # same scope -- `cast.py` is 46 alone and 45 across the whole `SCOPE` --
    # so a file that looks worse is re-measured at the scope the baseline
    # came from, and only then believed. One extra `ty` run, on the failing
    # path only. The fix is not a tolerance. #618.
    explained: dict[str, dict[str, tuple[int, int]]] = {}
    if over:
        _, text_wide = _run(list(SCOPE))
        at_scope = _owned(text_wide)
        for f, bad in list(over.items()):
            seen = at_scope.get(f, {})
            ok = {fp: v for fp, v in bad.items()
                  if seen.get(fp, 0) <= v[1]}
            left = {fp: (seen.get(fp, n), was) for fp, (n, was) in bad.items()
                    if fp not in ok}
            if ok:
                explained[f] = ok
            if left:
                over[f] = left
            else:
                del over[f]
        outside = set(explained) - _asked_about(
            dict.fromkeys(explained, 0), list(SCOPE))
        for f, ok in sorted(explained.items()):
            if f in outside:
                # **A file the wide run never looked at cannot be explained
                # by it**, and this is where a real crash was thrown away.
                # `SCOPE` holds `engine`, `chargen`, `api`, `etl` and
                # `scripts` -- not `content`, `story` or `policy` -- so for
                # a file outside it `seen` is empty by construction, every
                # diagnostic compares `0 <= baseline`, and the answer is
                # always "a scope artifact". That is vacuous rather than
                # reassuring: it proves the wide run is blind to the file,
                # not that the finding is an artefact of narrowing.
                #
                # Measured: `ty` printed `Object of type Effect has no
                # attribute live` for a content row, exactly and correctly,
                # and this instrument reported `ok`. The row raised
                # `AttributeError` every time its watch fired; `audit.py`
                # reports `0 raise` because its board never poses that
                # trigger; it was found by a probe playing real fights for
                # another issue. Row fixed in `07b9e72b`.
                #
                # **Printed and not failed, deliberately.** Un-blinding
                # these makes a content file report its pre-existing
                # diagnostics too, and 13 of the 14 (type, attribute) pairs
                # under `content/` are a base-class annotation artefact or
                # an attribute `engine/` really does attach at runtime --
                # so failing here would redden ordinary content work, which
                # is how an instrument gets routed around. Adopting those
                # paths into `SCOPE` with a bless is the real fix and is a
                # decision rather than a line: #1155.
                crashes = {fp: v for fp, v in ok.items()
                           if _really_absent(fp)}
                print(f"  {f}: {len(ok)} diagnostic(s), and this file is"
                      f" OUTSIDE SCOPE -- the whole-scope run never read"
                      f" it, so it cannot call them artifacts. Read them;"
                      f" see #1155")
                for fp, (now_n, was) in sorted(ok.items()):
                    mark = "  <- ABSENT, a real crash" if fp in crashes else ""
                    print(f"      {fp}  (now {now_n}, baseline {was}){mark}")
                if crashes:
                    over[f] = crashes
                    continue
                # `pop`, not `del`: the loop above has already removed this
                # file when every one of its diagnostics was explained, so a
                # bare `del` raised `KeyError` on the clean path -- which is
                # the control, i.e. the one run that has to pass.
                over.pop(f, None)
                continue
            print(f"  {f}: {len(ok)} diagnostic(s) at this scope that the"
                  f" whole scope does not report above baseline -- a scope"
                  f" artifact, not a regression")

    if over:
        print(text.rstrip())
        print()
        for f, bad in sorted(over.items()):
            print(f"  {f}:")
            for fp, (n, was) in sorted(bad.items()):
                rule, _, message = fp.partition("|")
                tag = "NEW" if not was else f"{was} -> {n}"
                print(f"      {tag:9} [{rule}] {message[:92]}")
        total = sum(n - was for bad in over.values()
                    for n, was in bad.values())
        print(f"\n{total} error(s) above the baseline in {len(over)} file(s),"
              f" named above -- each one is a diagnostic the baseline does"
              f" not hold")
        # Printed **with** the count rather than instead of it: the count
        # is still true, and this says what else it could mean. #1202.
        moved = _checker_moved()
        if moved:
            print(f"  NOTE: {moved}")
        # **`--all` reports drift rather than failing on it.** The drift
        # happened in whichever commit caused it, and a red that is not
        # about your work is how red gets ignored -- `_sweep_owed`'s
        # reasoning, and `scripts/CLAUDE.md`'s record of a check that could
        # not pass. So a third code, which `check.py` prints and lets
        # withhold "all clean" without calling the run unhappy. #870.
        return DRIFT if wide else 1

    carried = _total({f: d for f, d in now.items()})
    # **Two populations, said separately, because conflating them is what
    # `#1073` was**: this line used to call a count that had merely fallen
    # "no longer occurs" and the advice "free", and taking the advice
    # deleted the entry and reddened the instrument. Both are safe to
    # bless now -- one clears, one tightens -- and a reader can see which
    # is which.
    gone = _gone(base, now, targets) if wide else {}
    fell = _fell(base, now, targets) if wide else {}
    if gone:
        print(f"  {sum(len(d) for d in gone.values())} recorded diagnostic(s)"
              f" in {len(gone)} file(s) no longer occur at all --"
              f" `--bless --all` clears them")
    if fell:
        print(f"  {sum(len(d) for d in fell.values())} recorded count(s) in"
              f" {len(fell)} file(s) are higher than what occurs now --"
              f" `--bless --all` tightens them")
    note = f" ({carried} carried, at or below baseline)" if carried else ""
    print(f"ok: {len(targets)} file(s) checked{note}")
    return 0


def _gone(base: dict[str, dict[str, int]], now: dict[str, dict[str, int]],
          targets: list[str]) -> dict[str, dict[str, int]]:
    """Recorded diagnostics that no longer occur **at all**, per file.

    **`--all` only**, and that restriction is the whole of its safety: under
    a narrow run almost every file in `SCOPE` is absent from the report
    because it was never checked, and "absent" would then mean "never
    looked at" rather than "fixed". `--all` is the one invocation where in
    scope and silent means clean. Same reasoning the old per-file `cleared`
    pass carried, at the finer grain. #886, #891.

    **"No longer occurs" means a count of zero, and this used to test
    `n > held`** -- that a count had merely *fallen*. The two are different
    populations and the difference broke `--bless`: a recorded 30 that now
    occurs 13 times was reported here as gone, so the bless **deleted** the
    entry while printing `tightened 30 -> 13`, and the 13 live occurrences
    lost their cover. A clean instrument became a red one and the run that
    did it said `blessed`. The entries whose count fell belong to `_fell`
    and the tighten path, which is the mechanism for shrinking an entry
    rather than removing it. #1073.
    """
    in_scope = _asked_about(dict.fromkeys(base, 0), list(SCOPE))
    out: dict[str, dict[str, int]] = {}
    for f in in_scope:
        held = now.get(f, {})
        missing = {fp: n for fp, n in base[f].items() if not held.get(fp, 0)}
        if missing:
            out[f] = missing
    return out


def _fell(base: dict[str, dict[str, int]], now: dict[str, dict[str, int]],
          targets: list[str]) -> dict[str, dict[str, int]]:
    """Recorded diagnostics that still occur, **fewer times than recorded**.

    The other half of what `_gone` used to answer, and the half the clean
    run's advice is really about: these are lowered rather than removed, so
    `--bless --all` tightens them and nothing loses its cover. Reported
    separately because conflating the two is what `#1073` was.

    `--all` only, for `_gone`'s reason: a narrow run's silence is not
    evidence a count fell.
    """
    in_scope = _asked_about(dict.fromkeys(base, 0), list(SCOPE))
    out: dict[str, dict[str, int]] = {}
    for f in in_scope:
        held = now.get(f, {})
        down = {fp: held[fp] for fp, n in base[f].items()
                if 0 < held.get(fp, 0) < n}
        if down:
            out[f] = down
    return out


def _bless(text: str, targets: list[str], wide: bool) -> int:
    """Record the current diagnostics. **Only ever downward.**

    `fixtures/audited.json`'s contract, and here for the same reason: the
    tree carries years of standing type debt, so a file with 6 pre-existing
    errors must not fail the moment somebody edits an unrelated line in it.

    Three refusals, each of which a plant has proved necessary:

    * **a diagnostic the baseline does not hold** -- new, or a higher count
      of a recorded one. That is the thing to fix or to argue for, never to
      bless; `scripts/CLAUDE.md`'s first rule.
    * **a file arriving with errors and no entry.** A missing entry is an
      implied 0, so recording its diagnostics is a loosening wearing a
      different word. Only a clean newcomer is recorded.
    * **a file swept in but not asked about.** `ty` reports diagnostics for
      files it merely imported, and their counts are *lower* than the same
      files' full-scope counts, so blessing them records a figure nothing
      measured. This cost a real baseline once: a three-file run recorded
      `cast.py` 45 -> 1, `dsl.py` 332 -> 9 and `query.py` 81 -> 7, none of
      them edited, every number an artifact of the scope. It passed the
      only-ever-downward guard because downward is the direction the
      artifact points, which is why that guard is not sufficient alone.
    """
    base = _baseline()
    reported = _owned(text)
    asked = _asked_about({f: 0 for f in reported}, targets)
    now = {f: d for f, d in reported.items() if f in asked}
    swept = {f: d for f, d in reported.items() if f not in asked}

    risen: dict[str, dict[str, tuple[int, int]]] = {}
    lowered: dict[str, dict[str, tuple[int, int]]] = {}
    for f, held in now.items():
        had = base.get(f)
        if had is None:
            continue
        up = {fp: (had.get(fp, 0), n) for fp, n in held.items()
              if n > had.get(fp, 0)}
        down = {fp: (had[fp], held.get(fp, 0)) for fp in had
                if held.get(fp, 0) < had[fp]}
        if up:
            risen[f] = up
        if down:
            lowered[f] = down
    fresh = {f: {} for f, d in now.items() if f not in base and not d}
    arriving = {f: d for f, d in now.items() if f not in base and d}

    # **Clearing a recorded diagnostic that no longer occurs is `--all` only**
    # -- see `_gone`. Lowering a count for a diagnostic still present is not,
    # which is the behaviour this had before #891 and the same risk profile.
    cleared = _gone(base, now, targets) if wide else {}
    dropped: dict[str, dict[str, int]] = {}
    if wide:
        in_scope = _asked_about(dict.fromkeys(base, 0), list(SCOPE))
        dropped = {f: d for f, d in base.items() if f not in in_scope}

    # **The clear must not eat an entry the tighten just wrote**, which is
    # exactly what `#1073` did: `_gone`'s old predicate overlapped
    # `lowered`, the pop ran second, and the entry went while the printed
    # line said `tightened 30 -> 13`. With `_gone` asking about zero the
    # two are disjoint by construction -- a tightened entry still occurs,
    # a cleared one does not -- and this asserts it rather than relying on
    # the order of two loops.
    overlap = {
        (f, fp)
        for f, missing in cleared.items()
        for fp in missing
        if fp in lowered.get(f, {}) and lowered[f][fp][1]
    }
    if overlap:
        raise SystemExit(
            "refusing to write the baseline: "
            f"{len(overlap)} entry(ies) are both tightened and cleared, "
            "which would delete a diagnostic that still occurs -- #1073. "
            f"{sorted(overlap)[:4]}"
        )
    for f, down in lowered.items():
        for fp, (_was, n) in down.items():
            if n:
                base[f][fp] = n
            else:
                base[f].pop(fp, None)
    for f, missing in cleared.items():
        for fp in missing:
            base[f].pop(fp, None)
    base.update(fresh)
    for f in dropped:
        del base[f]
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    # A new version only when the whole scope was measured with it. #2569.
    checker = (_checker_version() if wide else "") or _recorded_checker()
    record = {**base, **({CHECKER_KEY: checker} if checker else {})}
    BASELINE.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")

    for f, down in sorted(lowered.items()):
        for fp, (was, n) in sorted(down.items()):
            print(f"  tightened {f}: {fp.partition('|')[0]} {was} -> {n}")
    for f in sorted(fresh):
        print(f"  recorded  {f}: clean, and now in the baseline")
    for f, up in sorted(risen.items()):
        for fp, (was, n) in sorted(up.items()):
            rule, _, message = fp.partition("|")
            tag = "NEW" if not was else f"{was} -> {n}"
            print(f"  LEFT ALONE {f}: {tag} [{rule}] {message[:76]}"
                  f" -- fix it or argue for it, do not bless it")
    for f, d in sorted(arriving.items()):
        print(f"  LEFT ALONE {f}: arriving with {sum(d.values())} error(s)"
              f" and no baseline; an implied 0 is the stricter record")
    # Named rather than silently dropped. A reader who watched `ty` print
    # diagnostics for `dsl.py` and then saw nothing about it here would
    # reasonably think the bless had missed something.
    for f, d in sorted(swept.items()):
        print(f"  not a target {f}: {sum(d.values())} error(s) at this scope,"
              f" which is not comparable to a full-scope baseline")
    if cleared:
        print(f"  cleared {sum(len(d) for d in cleared.values())}"
              f" diagnostic(s) in {len(cleared)} file(s) that no longer"
              f" occur")
    if dropped:
        print(f"  dropped {len(dropped)} entry(ies) for files outside SCOPE,"
              f" {_total(dropped)} error(s) that could never go red or be"
              f" lowered")
    print(f"blessed {len(lowered) + len(fresh) + len(cleared)} file(s);"
          f" {len(risen) + len(arriving)} refused;"
          f" {len(swept)} swept in but not asked about;"
          f" {len(base)} entries, {_total(base)} error(s)")
    return 1 if (risen or arriving) else 0


if __name__ == "__main__":
    raise SystemExit(main())
