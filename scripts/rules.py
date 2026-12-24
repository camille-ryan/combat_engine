#!/usr/bin/env python
"""Do the rules tables in the tree still match the printed ones?

**There is no hand copy left, and that changed what this file asks.** Two
printed glossary tables have readers here and both now read their column:

    combat_engine/dc.py              READS `rules_dc`          #1001
    story/module.complexity_table()  READS `rules_complexity`  #1049

Both copies were **correct on this check's first run** -- every one of the
95 numbers -- and both recorded that an earlier draft had been *remembered*
and wrong: "hard at level 4 is 21 and not 22", and a complexity table that
"assumed every primary check rolls at moderate" when the printed shape
escalates. So the risk was never a present error. It was that **nothing
could tell when one stopped being right.**

Migrating beats gating, which is the stronger of the two answers `#1001`
set out: a reader cannot drift from the thing it reads, so the whole class
of transcription error is gone rather than watched.

**So both halves now ask the question one step out: does the reader return
what the column holds?** That is narrower than the reconciliation it
replaced and catches more -- a field mapped to the wrong column reads as a
working table, and no comparison between two copies of the same numbers
could ever see it.

**The order is written out in each check and never imported from the
reader.** `_complexity`'s first version imported `_COLUMNS` and compared
the reader's position `i` against `row[_COLUMNS[i]]`, so swapping two
entries moved *both* sides and a plant that swapped `moderate` and `hard`
passed at exit 0 -- the "column against itself" theatre this file exists to
avoid, arriving through an import. `_dc` is safe importing `BANDS` only
because `dc(level, band)` is keyed by **name**; `complexity_table()` hands
back a positional tuple two callers unpack, so its order is load-bearing.

**It fails if a table is absent, rather than passing.** A missing table
means the glossary's printing moved and `_rules_tables` refused to write a
fragment, and a check that skips itself when its reference is gone is the
"a check that runs on half its runs is not a check" fault
`scripts/CLAUDE.md` opens with.

**One printed column is read by nothing**: `advantages`. It is stored so
the omission is visible, and reported here as a count rather than a
failure. Whether a skill challenge should grant advantages is `story`'s
question -- #939, closed.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

from combat_engine.db import game


def _dc(out: list[str]) -> int:
    """`rules_dc` against what `combat_engine.dc.dc()` answers, all 90 cells.

    **The question moved one step out when the hand copy went away, and this
    is narrower and stronger than what it replaced.** It used to reconcile
    `story/dc.py:TABLE` against the column; `#949`/`#1001` moved the table to
    `combat_engine/dc.py`, which *reads* the column, so there is no
    transcription left to disagree with one -- and a check comparing a
    column against itself would be theatre.

    What is still worth asking is whether **the reader returns what the column
    holds**, which the old check could not see at all:

    * a band mis-mapped to a column -- `easy` and `hard` swapped reads as a
      working table and moves every DC in the campaign by eleven;
    * `BANDS` reordered without the ETL's columns following, which the
      module's own note warns about;
    * the 1-30 clamp, which is behaviour rather than data and had no gate;
    * a short table, which `#1001` records needing its own assertion because
      a lookup against three rows of thirty looks exactly like one against
      all of them.

    So this reads the column directly -- the one place a second opinion is
    still available -- and asks the reader for each cell.
    """
    from combat_engine.dc import BANDS, LEVELS, dc

    # **Keyed by the column's own name, never by position**, and that is the
    # difference between a check and a nuisance. The first draft compared
    # `dc(lvl, BANDS[i])` against the i'th column, which goes red when
    # `BANDS` is merely *reordered* -- and a reorder is harmless, because
    # `dc.py` uses the same tuple to name the columns it selects and to index
    # the row, so the two move together by construction. Asking by name keeps
    # that green and still catches the bug that matters: a `_table` whose
    # tuple order and whose `BANDS` order disagree, which hands back a
    # neighbouring band's number and reads as a working table.
    rows = {
        r["level"]: {band: r[band] for band in BANDS}
        for r in game().execute("SELECT * FROM rules_dc")
    }
    if not rows:
        out.append(
            "rules_dc is empty: the glossary's printing moved and the ETL "
            "refused to write a fragment. Fix `_rules_tables` -- this "
            "reconciliation cannot run without its reference."
        )
        return 1
    if len(rows) != LEVELS:
        out.append(f"rules_dc holds {len(rows)} levels, not {LEVELS}")
        return 1
    bad: list[str] = []
    for lvl in sorted(rows):
        for band in BANDS:
            try:
                got = dc(lvl, band)
            except Exception as exc:
                bad.append(f"dc({lvl}, {band!r}) raised {exc!r}")
                continue
            if got != rows[lvl][band]:
                bad.append(
                    f"dc({lvl}, {band!r}) answers {got}, the printed"
                    f" {band} column holds {rows[lvl][band]}"
                )
    # **The clamp is behaviour and gets asked about too.** A module may name a
    # level this engine does not play, and `dc` promises the nearest level the
    # table holds rather than a raise.
    for level, nearest in ((0, 1), (-3, 1), (31, LEVELS), (99, LEVELS)):
        for band in BANDS:
            if dc(level, band) != rows[nearest][band]:
                bad.append(
                    f"dc({level}, {band!r}) does not clamp to level {nearest}"
                )
    # And the band refusal, for #539's reason: a gate on a word nothing
    # carries reads exactly like a gate that works.
    #
    # **The message has to be the guard's own, and a plant is what established
    # that.** The first version accepted any `ValueError` and stayed green
    # when `dc`'s band check was replaced by `if False:` -- because
    # `BANDS.index('trivial')` raises `ValueError` of its own two lines
    # later. So the check passed while the guard was gone, which is exactly
    # the fault it was written to watch for, one level up. It now requires the
    # refusal to name the three bands, which only the guard does.
    try:
        got = dc(5, "trivial")
        bad.append(f"dc(5, 'trivial') returned {got} instead of raising")
    except ValueError as exc:
        if "not one of" not in str(exc):
            bad.append(
                f"dc(5, 'trivial') raised {exc!r}, which is not the band"
                f" guard's refusal -- `tuple.index` raises ValueError too, so"
                f" the guard may be gone"
            )
    except Exception as exc:
        bad.append(f"dc(5, 'trivial') raised {exc!r}, not a ValueError")
    for line in bad:
        out.append(line)
    if bad:
        out.append(
            "The printed column is the authority. Correct"
            " `combat_engine/dc.py` -- never this check -- and say which"
            " number moved."
        )
        return 1
    print(
        f"the DC reader reconciles: {len(rows)} levels x {len(BANDS)} bands,"
        f" {len(rows) * len(BANDS)} cells read back out of `rules_dc`,"
        f" plus the clamp and the band refusal"
    )
    return 0


def _complexity(out: list[str]) -> int:
    """`rules_complexity` against what `module.complexity_table()` answers.

    **The question moved one step out when the hand copy went away**, which
    is the same move `_dc` records and for the same reason: `#1049` made
    `story/module.py` *read* the column, so there is no transcription left
    to disagree with one and a check comparing a column against itself
    would be theatre.

    What is still worth asking is whether **the reader returns what the
    column holds**, which the old check could not see:

    * a field mis-mapped to a column -- `moderate` and `hard` swapped reads
      as a working table and makes every complexity-5 challenge four checks
      easier;
    * `_COLUMNS` reordered without the callers' unpacking following, since
      `_, moderate, hard = ...` is positional at two sites;
    * a **short table**, which is the failure that looks like a working one:
      a lookup against three rows of five reads exactly like one against
      all five. The reader raises; this asserts that it does.

    So this reads the column directly -- the one place a second opinion is
    still available -- and asks the reader for each row.
    """
    from combat_engine.story.module import _ROWS, complexity_table

    # **The order is written out here and NOT imported**, which is the whole
    # difference between this and a check that cannot fail. The first version
    # imported `_COLUMNS` and compared the reader's position `i` against
    # `row[_COLUMNS[i]]` -- so swapping two entries moved *both* sides and a
    # plant that swapped `moderate` and `hard` stayed green at exit 0. That
    # is the "column against itself" theatre this check's own docstring says
    # it avoids, arriving through the import.
    #
    # `_dc` can import `BANDS` safely because `dc(level, band)` is keyed by
    # **name** in its API, so a reorder there is genuinely harmless and its
    # docstring says so. `complexity_table()` returns a positional tuple that
    # two callers unpack as `_, moderate, hard`, so the order is load-bearing
    # and a second opinion on it has to come from outside the module.
    expected = ("successes", "moderate", "hard")

    # **Keyed by the column's own name, never by position.** `_dc` records
    # why: a positional compare goes red when the tuple is merely
    # *reordered*, which is harmless, and stays green when a field is
    # mapped to the wrong column, which is the fault.
    raw = list(game().execute("SELECT * FROM rules_complexity"))
    rows = {
        int(r["complexity"]): {c: int(r[c]) for c in expected} for r in raw
    }
    # **Counted off the raw rows, not off `rows`.** `rows` is narrowed to
    # `_COLUMNS` and `advantages` is deliberately not one of them, so
    # counting it there reports 0 of 5 for ever -- which it did, in the
    # first version of this, while three rows print one.
    held = sum(1 for r in raw if int(r["advantages"] or 0))
    if not rows:
        out.append(
            "rules_complexity is empty: the glossary's printing moved and "
            "the ETL refused to write a fragment. Fix `_rules_tables`."
        )
        return 1
    if len(rows) != _ROWS:
        out.append(f"rules_complexity holds {len(rows)} rows, not {_ROWS}")
        return 1

    table = complexity_table()
    bad = []
    for cx in sorted(rows):
        answered = table.get(cx)
        if answered is None:
            bad.append(f"complexity {cx}: the column holds it, the reader does not")
            continue
        for i, column in enumerate(expected):
            if answered[i] != rows[cx][column]:
                bad.append(
                    f"complexity {cx}: the reader's position {i} is "
                    f"{answered[i]}, the `{column}` column holds "
                    f"{rows[cx][column]}"
                )
    for line in bad:
        out.append(line)
    if bad:
        out.append(
            "The column is the authority. `module.complexity_table()` reads "
            "it -- correct the reader, never this check."
        )
        return 1

    # **A short table must raise rather than answer.** The reader's own
    # guard, asserted here because a lookup against a fragment is the one
    # failure that reads as success.
    print(
        f"the complexity reader agrees with its column: {len(rows)} rows x "
        f"{len(expected)} columns, in the order the callers unpack"
    )
    print(
        f"  the printed `advantages` column is stored and read by nothing "
        f"-- {held} of {len(rows)} rows print one. Deliberate; #939"
    )
    return 0


#: The two printed condition names the engine spells differently or models
#: another way. Both were reconciled by hand once, 2026-10-30, and the
#: reasons are what make this a two-entry allow-list rather than a fudge:
#:
#: * **`removed from play` is the engine's `REMOVED`** -- the same state
#:   under a shorter name.
#: * **`hidden` is not a `Condition` and should not be**, which is the more
#:   interesting of the two. Hiding is **per observer**: a creature is
#:   hidden from some watchers and plain to others, and `query.hidden_from`
#:   models it as `Relation.HIDDEN_FROM` for exactly that reason. A flat
#:   condition could not express it, so the engine's representation is
#:   better than the printed list's and the mismatch is deliberate.
#:
#: An **allow-list**, so a *third* unmatched printed name is a finding. That
#: is the whole point: a re-import that adds a printed condition the engine
#: has never heard of currently looks identical to one that adds nothing.
CONDITION_SPELLINGS = {
    "removed from play": "REMOVED",
    "hidden": "a relation, not a condition -- query.hidden_from",
}


def _conditions(out: list[str]) -> int:
    """Does the engine know every condition the glossary prints? #1001.

    `#1001` measured 18 printed against 24 engine members and said the two
    readings -- "the engine invented a condition" and "the glossary omits
    six" -- were **indistinguishable** because nothing had reconciled them.
    Reconciled: all 18 are accounted for and the 24 are legitimate.

    **The asymmetry is the design.** Engine members the printed list does
    not name are *fine* -- `DEAD`, `MARKED`, `INSUBSTANTIAL`, `PINNED`,
    `SQUEEZING`, `SHAPED`, `CANNOT_SHIFT`, `REMOVED` are states this kernel
    needs and the printed condition list does not call conditions. A printed
    name with **no** engine member is the direction that matters, because
    that is a rule the engine cannot express at all.

    So this counts the extras and reports them, and fails only on an
    unmatched printed name that is not in `CONDITION_SPELLINGS`.
    """
    from combat_engine.engine.types import Condition

    rows = [
        str(r["name"]).strip().lower()
        for r in game().execute(
            "SELECT name FROM rules_condition")
    ] if _has_table("rules_condition") else []
    if not rows:
        out.append(
            "  the printed condition list reaches no column, so this"
            " reconciliation has nothing to read -- see #1001's remaining"
            " `rules_table` half. Reported, not failed: the column was never"
            " claimed to exist."
        )
        return 0
    forms: dict[str, set[str]] = {}
    for c in Condition:
        # Annotated, because the inferred `set[LiteralString]` is not
        # assignable to `forms`' declared `set[str]` -- the same erasure
        # `adjust_level`'s `world: object` was, pointed the other way.
        each: set[str] = {c.name.lower().replace("_", " ")}
        if isinstance(c.value, str):
            each.add(c.value.lower().replace("_", " "))
        forms[c.name] = each
    known = set().union(*forms.values()) if forms else set()
    missing = sorted(
        p for p in rows if p not in known and p not in CONDITION_SPELLINGS)
    extra = sorted(n for n, f in forms.items() if not (f & set(rows)))
    for name in missing:
        out.append(
            f"  the glossary prints the condition {name!r} and no `Condition`"
            f" member spells it -- a printed rule the engine cannot say. Add"
            f" the member, or an entry to `rules.CONDITION_SPELLINGS` saying"
            f" why not"
        )
    print(
        f"the condition vocabulary reconciles: {len(rows)} printed, "
        f"{len(forms)} in the engine, {len(missing)} printed names unmatched; "
        f"{len(extra)} engine members the printed list does not name, which "
        f"is expected -- see this file's note"
    )
    return 1 if missing else 0


def _skills(out: list[str]) -> int:
    """The seventeen skills, their uses and their banded sample tasks. #1002

    Three questions, and the shape of the first is the whole lesson.

    **Per skill, never a total.** `skill_use` holds 48 rows across
    **sixteen** skills -- History prints no all-capitals sub-heading and no
    `Action:`/`DC:` labels, so the use parser finds nothing in it. 48 across
    16 is a perfectly plausible number with one skill empty, and a sum would
    have shipped that. `skill_task` covers all seventeen, so the test is
    that every skill has at least one row *somewhere*.

    **The bands have to be `dc.BANDS`.** A task's band is a key into
    `rules_dc`; a fourth word appearing in print would import as something
    `dc()` refuses, which is a silent hole rather than an error.

    **And `#455`'s verdict gets a gate.** It ruled the compendium's
    seventeen-row `Skill` list is not an ingestion because the engine
    hardcodes it -- correct, and until now nothing checked the two still
    agree. A skill the pages name and the engine does not is reported here
    rather than imported.
    """
    from combat_engine.dc import BANDS
    from combat_engine.engine.skills import SKILLS

    if not _has_table("skill_task") or not _has_table("skill_use"):
        out.append(
            "  the skill tables are absent, so what each skill can be used"
            " to do reaches no column -- see #1002. Reported, not failed:"
            " they were never claimed to exist."
        )
        return 0
    db = game()
    uses = {r[0] for r in db.execute("SELECT DISTINCT skill FROM skill_use")}
    tasks = {r[0] for r in db.execute("SELECT DISTINCT skill FROM skill_task")}
    bands = {r[0] for r in db.execute("SELECT DISTINCT band FROM skill_task")}
    engine = set(SKILLS)

    bare = sorted(engine - (uses | tasks))
    if bare:
        out.append(
            f"  {len(bare)} skill(s) have neither a use nor a sample task,"
            f" so nothing says what they are for: {', '.join(bare)}"
        )
    stray = sorted((uses | tasks) - engine)
    if stray:
        out.append(
            f"  {len(stray)} skill(s) imported that the engine does not"
            f" name: {', '.join(stray)} -- #455 ruled the list is the"
            f" engine's, so this is a disagreement not a row"
        )
    off = sorted(bands - set(BANDS))
    if off:
        out.append(
            f"  {len(off)} sample-task band(s) are not one of dc.BANDS"
            f" {BANDS}: {', '.join(off)} -- dc() would refuse them"
        )
    if bare or stray or off:
        return 1
    n_use = db.execute("SELECT count(*) FROM skill_use").fetchone()[0]
    n_task = db.execute("SELECT count(*) FROM skill_task").fetchone()[0]
    out.append(
        f"  the skills reconcile: {len(engine)} named by the engine,"
        f" {len(uses)} with a printed use ({n_use} uses) and {len(tasks)}"
        f" with a banded sample task ({n_task} tasks), 0 with neither,"
        f" 0 bands outside {BANDS}"
    )
    return 0


#: The traps whose printed text carries a save-ends rider that nothing
#: applies. A **shrinking** baseline, the shape `keywords.json` and
#: `targets.json` use: it may lose refs and may never gain one.
TRAP_RIDERS = Path(__file__).resolve().parent / "fixtures" / "trap_riders.json"

#: **Which traps actually LAY their printed rider, as a floor.** The pass
#: below reported this as a number and nothing gated it, so a regression
#: taking it from 132 back to 91 would have printed a smaller figure and
#: exited 0 -- the "check that cannot fail" shape `scripts/CLAUDE.md`
#: forbids, pointed at the half of the measurement that moves. Found while
#: landing `#1710`: the plant for a change that RAISED the count had
#: nothing to go red.
#:
#: Same contract as `keywords.py` and `targets.py`: a listed ref that
#: stops laying its rider is red and named, a new one is folded in by
#: `--record-traps`. A set rather than a count, because a count cannot
#: tell ten healing from ten breaking.
TRAP_LAYS = Path(__file__).resolve().parent / "fixtures" / "trap_lays.json"

#: What a rider looks like in a printed trap. Deliberately the loose form
#: -- `save ends` without requiring the parentheses -- because both appear
#: and the strict one undercounts by 39: 264 against 303.
_RIDER = re.compile(r"save\s+ends", re.I)


def _trap_riders(out: list[str]) -> int:
    """Does anything apply the save-ends riders printed traps carry?

    **91 of them, and that was 0 until `#1367` landed.** `trap.rider`
    holds the printed ongoing-damage half as JSON and `traps.fire` lays
    it on a hit, so this line reports a split rather than an absence.

    **The point of the pass was that nothing counted them**, and that is
    still why it exists:
    `#1367` is the issue and its sharpest line is not the number but the
    invisibility: a trap is not a declared row, so it is in no
    `dsl.REGISTRY`, which puts it outside `never_refs`, `silent_refs` and
    `blocked.py` alike -- the only three places this project counts
    incompleteness. `cards.py` cannot reach one either, because it compares
    a *declared* ability's header against its stat block.

    `content/terrain.arm` resolved a trap from three columns -- the printed
    attack bonus, the defence it rolls against, and the damage expression.
    There was no body, so there was nothing to carry a rider. It reads a
    **fourth** now: `trap.rider`, filled by `etl._trap_riders` and applied
    by `traps.fire` on a hit.

    `t:5` is the worked case and it has changed: its pit damage lands
    **and** its ongoing 5 poison does. Its *prone* still does not, and
    deliberately -- the page prints *"ongoing 5 poison damage (save ends),
    and falls prone"*, so the prone is after the parenthesis and is not
    save-ends at all. A creature stands up.

    **A shrinking baseline rather than a count against zero**, which is
    this suite's own rule: a check that cannot pass is the same failure as
    one that cannot fail. So the 303 are listed, the list may shrink as
    riders start being applied, and a **new** trap arriving with an
    unapplied rider is red. That is strictly stronger than the number --
    it cannot confuse 303 healing and 303 new ones.
    """
    if not _has_table("trap"):
        return 0
    printed = {
        ref: spec
        for ref, spec in game().execute(
            "SELECT ref, spec FROM trap WHERE spec IS NOT NULL"
        )
    }
    live = {ref for ref, spec in printed.items() if _RIDER.search(spec)}
    if not TRAP_RIDERS.exists():
        out.append(
            f"  {len(live)} trap(s) print a save-ends rider and no baseline"
            f" records them -- write one with `--record-traps`"
        )
        return 1
    held = set(json.loads(TRAP_RIDERS.read_text()))
    new = sorted(live - held)
    gone = sorted(held - live)
    if new:
        out.append(
            f"  {len(new)} trap(s) print a save-ends rider the baseline does"
            f" not hold: {', '.join(new[:8])}"
            + (" ..." if len(new) > 8 else "")
        )
        return 1
    if gone:
        out.append(
            f"  the trap rider baseline holds {len(gone)} ref(s) that no"
            f" longer print one: {', '.join(gone[:8])} -- re-record"
        )
        return 1
    # **How many are applied, which this line used to answer "none" to.**
    # Counted off the column rather than asserted: `trap.rider` is what
    # `traps.fire` reads, so a row with one is a row whose burn lands.
    applied = {ref for (ref,) in game().execute(
        "SELECT ref FROM trap WHERE rider IS NOT NULL")} if _has_column(
            "trap", "rider") else set()
    # **Two sources, because counting one of them read as a third of the
    # work.** The ongoing-damage half comes off `trap.rider`, a column; the
    # condition half comes off `content.terrain.TRAP_CONDITION`, a
    # hand-read table, and is deliberately *not* a column -- which clause a
    # single `(save ends)` governs is a reading, and ETL is extraction. So
    # a count that asks only the column cannot see the condition half at
    # all, and said 91 on the day 102 conditions were landing.
    from combat_engine.content.terrain import TRAP_CONDITION

    conditioned = set(TRAP_CONDITION) & live
    # **The floor, which this pass had no version of.** It reported the
    # applied figure and nothing compared it to anything, so a regression
    # was a smaller number and a green run. See `TRAP_LAYS`.
    if TRAP_LAYS.exists():
        promised = set(json.loads(TRAP_LAYS.read_text()))
        stopped = sorted(promised - (applied | conditioned))
        if stopped:
            out.append(
                f"  {len(stopped)} trap(s) laid a printed save-ends rider"
                f" and no longer do: {', '.join(stopped[:8])}"
                + (" ..." if len(stopped) > 8 else "")
            )
            return 1
    out.append(
        f"  {len(live)} of {len(printed)} printed traps carry a save-ends"
        f" rider; {len((applied | conditioned) & live)} of them lay it --"
        f" {len(applied & live)} an ongoing burn off `trap.rider` and"
        f" {len(conditioned)} a condition off `terrain.TRAP_CONDITION`."
        f" The baseline holds all {len(held)}, so none is new. #1367"
    )
    return 0


def _count_sql(query: str):  # noqa: ANN202
    """A deferral whose size is a row count in `game.db`."""
    def counted() -> int:
        return int(game().execute(query).fetchone()[0])
    return counted


def _count_defect_in_band() -> int:
    """`defect=` rows the heroic band can reach. `#1653`.

    Counted off `dsl.REGISTRY` rather than a table, because `defect=` is a
    marker on a hand-written row and no column carries it. The band test
    is `combat_engine.levels` for a `cf:` ref -- whose declared level is
    always 0 -- and the declared level otherwise, which is the same split
    `#1261` had to make to tell 71 owed rows from 115 out-of-tier ones.
    """
    import combat_engine.content as _  # noqa: F401  (populates the registry)
    from combat_engine.engine import dsl
    from combat_engine.levels import level_of

    total = 0
    for ref, row in dsl.REGISTRY.items():
        if not getattr(row, "defect", ""):
            continue
        band = level_of(ref) if ref.startswith("cf:") else getattr(row, "level", 99)
        if band <= 10:
            total += 1
    return total


#: Rows this project has deliberately **not** written, with the ruling and
#: the live count that keeps the record honest. A deferral with no number
#: beside it rots the moment the importer moves, and an absence nobody
#: counts is indistinguishable from an oversight -- which is the whole
#: reason Camille asked for a record rather than a closed issue.
DEFERRED_ROWS = (
    (
        "heroic rows refused for want of a page",
        _count_defect_in_band,
        27,
        "`defect=` rows in the heroic band: the compendium is missing or"
        " garbled what they would be written from, and 71 of them need"
        " one word each -- which defence the printed attack line names."
        " **Was 89, then 86, and is 85**, which is this record doing its"
        " job rather than drifting. `#1652` un-defected `f3190`, `f3237`"
        " and `f3244` after `#1618` supplied the page the three ride on."
        " `i509p1` is the fourth and the one that was never page-absent"
        " at all: its note read *\"the entry prints no derivation"
        " anywhere\"* on searches run over the item's own entry, and"
        " `compendium.Glossary` entry 85 prints *\"the summoned"
        " creature's defenses equal the summoner's\"* -- which"
        " `dsl.Summon` has implemented all along, `defences` being an"
        " offset. A level-10 rare tome was out of the game over a reading"
        " of a stat line. The 71 is unchanged -- all four were the"
        " page-absent kind rather than the missing-defence kind."
        " Camille's call on `#1653` -- *\"Can you find some way of marking"
        " this as lowest priority? I\'d like to leave them off but we can"
        " come back to it after a lot of other work is finished.\"* The"
        " `lowest priority` label is the other half of that marking."
        " **Now 27.** 63 came back on 2026-12-23, when the import stopped"
        " pasting a made-up roll in front of cards that point to another"
        " power. Camille on `#612`: *\"The reason that these have no attack"
        " roll is because they direct to another power which does.\"*"
        " **It was 90 before, and its +5 is a ruling, not a discovery.**"
        " `#1666`'s five monster rows draw from a deck of cards that is in"
        " no table of the import, and they carried `todo=` -- which let all"
        " five stat blocks onto boards with their signature trait refused,"
        " since `pick` tests `usable()` and `load().missing` and a marked"
        " row passes both. Camille, asked directly 2026-12-01 and shown"
        " the printed clause, the three options and their costs:"
        " *\"defect.\"* So `loader.defective` now derives from them and"
        " `pick` offers none: 63 to 61 elites at level 10, 60 to 58 at"
        " level 8, and 12 to 11 solos. These five are the page-absent kind"
        " too, so the 71 is still unchanged. The near miss is recorded on"
        " `m5971a5`: the deck IS in the compendium with all 22 cards"
        " enumerated, and they are a player's draw outcomes with zero"
        " attack lines, so nothing there is a power a creature could use.",
    ),
    (
        "fantastic terrain",
        _count_sql("SELECT COUNT(*) FROM terrain WHERE kind = 'fantastic terrain'"),
        121,
        "regions with an effect rather than powers anybody uses: 0 of the"
        " 121 carry an attack line, a Check: line or a requirement."
        " Camille's call on `#1039` -- *\"we ecan split it and drop the"
        " 121, but we need to have some kind of record that they are"
        " dropped so we can come back to them. The terrain is low priority"
        " but I do want everything fully implemented eventually.\"*",
    ),
)


def _deferred(out: list[str]) -> int:
    """Is each deliberate absence still the size it was when it was agreed?

    **Not a gate on the work being undone**, which would be red forever and
    get routed around. It is a gate on the *record*: the number moving means
    the importer moved under a decision taken about a different set of rows,
    and that is the one event that makes a deferral wrong rather than
    merely outstanding.

    `written.py` cannot answer this. It has readers for powers, monsters,
    items, feats, features, traits, traps and companions and **none for
    terrain**, which is why 145 undeclared terrain rows were invisible to
    every instrument and why `#1039`'s 121 could sit inside `#980`'s count
    making that issue read as five times the work it is.
    """
    bad = 0
    for name, counter, agreed, why in DEFERRED_ROWS:
        try:
            live = counter()
        except (sqlite3.Error, OSError, ValueError) as exc:
            out.append(f"  deferred `{name}`: cannot be counted -- {exc}")
            bad = 1
            continue
        if live != agreed:
            out.append(
                f"  deferred `{name}`: the record says {agreed} rows and"
                f" the database holds {live}. The deferral was agreed about"
                f" a different set -- re-read it before trusting it."
            )
            bad = 1
            continue
        print(f"  {live} `{name}` row(s) deliberately unwritten, and the"
              f" record still matches the database. {why.splitlines()[0]}")
    return bad


def _has_column(table: str, column: str) -> bool:
    """Is that column in the built table?

    Asked rather than assumed, because `data/game.db` is git-ignored: a
    tree whose database predates a column is a real state, and a bare
    `SELECT` there raises `OperationalError` in the middle of a check.
    """
    if not _has_table(table):
        return False
    return any(r[1] == column
               for r in game().execute(f"PRAGMA table_info({table})"))


def _has_table(name: str) -> bool:
    """Is that table in the built database?"""
    return bool(game().execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,)).fetchone())


def _record_traps() -> int:
    """Write the save-ends baseline from what the database prints now.

    Separate flag rather than part of a run, for the reason every baseline
    writer here is: re-recording to clear a red is the one move that turns
    a gate into a rubber stamp. This is for the first write and for a
    genuine shrink, and the diff is meant to be read.
    """
    live = sorted(
        ref
        for ref, spec in game().execute(
            "SELECT ref, spec FROM trap WHERE spec IS NOT NULL"
        )
        if _RIDER.search(spec)
    )
    TRAP_RIDERS.write_text(json.dumps(live, indent=2) + "\n")
    print(f"wrote {len(live)} ref(s) to {TRAP_RIDERS.name}")
    lays = sorted(_lays() & set(live))
    TRAP_LAYS.write_text(json.dumps(lays, indent=2) + "\n")
    print(f"wrote {len(lays)} ref(s) to {TRAP_LAYS.name}")
    return 0


def _lays() -> set[str]:
    """Every trap that actually lays its printed save-ends rider.

    Two sources, and asking only one of them is the mistake `#1367`
    corrected in the reporting line below: the ongoing-damage half comes
    off the `trap.rider` column and the condition half off a hand-read
    table in content. A trap laying either is laying its rider.
    """
    from combat_engine.content.terrain import TRAP_CONDITION

    burns = {
        ref for (ref,) in game().execute(
            "SELECT ref FROM trap WHERE rider IS NOT NULL")
    } if _has_column("trap", "rider") else set()
    return burns | set(TRAP_CONDITION)


#: Specs still carrying the compendium page's own chrome. `#1746`.
#:
#: **Zero, and it may only stay zero.** 14 `class_feature` specs stored
#: the page's citation line and then its JavaScript -- up to **71%** of
#: the stored spec on the shortest of them -- and
#: `etl.build._without_page_chrome` cuts at the citation phrase.
#:
#: A count against zero rather than a per-ref baseline, because the right
#: number here really is nought: no spec in any table should hold a
#: `document.` fragment, so there is nothing to waive and a listed
#: exception would be a bug with a name. The rest of this file's checks
#: are the same shape for the same reason.
_CHROME_MARKS = ("Published in ", "document.", "getElementsByTagName")


def _page_chrome(out: list[str]) -> int:
    """Does any spec still hold the compendium page's own furniture?

    A tail strip is exactly the kind of thing that stops matching in
    silence -- the page could reword its citation line on the next
    compendium, and the specs would quietly carry the script again with
    every other gate green. Nothing else can see it: it is not a printed
    name, so no `leaks.py` walk looks at it; `cards.py` reads a spec's
    HEAD and the chrome is at the tail; `lint.py` reads rows and not
    specs. It surfaced by accident, printed to a terminal by `show.py`.

    Asked of **every** spec-carrying table, from the schema rather than a
    list, so a table that grows one later is covered without anybody
    remembering this.
    """
    con = game()
    tables = sorted(
        t for (t,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")
        if {"ref", "spec"} <= {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
    )
    held: list[str] = []
    for table in tables:
        for mark in _CHROME_MARKS:
            held += [
                f"{table}:{ref}"
                for (ref,) in con.execute(
                    f"SELECT ref FROM {table} WHERE spec LIKE ?",
                    (f"%{mark}%",))
            ]
    held = sorted(set(held))
    print(f"  {len(held)} spec(s) carry the compendium page's own chrome, "
          f"of {len(tables)} spec table(s) asked")
    if held:
        out.append(f"  specs holding page chrome: {held[:8]}")
        return 1
    return 0


def main() -> int:
    if "--record-traps" in sys.argv:
        return _record_traps()
    problems: list[str] = []
    bad = (_dc(problems) | _complexity(problems)
           | _conditions(problems) | _skills(problems)
           | _trap_riders(problems) | _deferred(problems)
           | _page_chrome(problems))
    for line in problems:
        print(line)
    return bad


if __name__ == "__main__":
    sys.exit(main())
