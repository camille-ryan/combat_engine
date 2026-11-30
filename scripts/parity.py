#!/usr/bin/env python
"""Is every row the compendium prints accounted for in `game.db`?

    uv run scripts/parity.py              the report
    uv run scripts/parity.py --quiet       the counts only
    uv run scripts/parity.py --record      write the baseline
    uv run scripts/parity.py --find REGEX  search the SOURCE, per row

**This exists because of a reasoning error, not a bug.** The pattern, over
and over: search `data/game.db`, find nothing, conclude the compendium does
not print it. `#1561` said the superior implements were absent from the
source -- there are 39. `f2624`'s note said *"the compendium has none"* --
wrong category. `f1962`'s said nothing recorded a domain's powers -- the
edges were computed and discarded. A property this importer truncated was
found only by disbelieving the built output.

The root `CLAUDE.md` already states the rule -- *an absence in `game.db` is
a claim about ETL, never about the source* -- and stating it was not
enough. This is the gate version: nothing has to be remembered, because
the number is printed.

## What it asserts

Per source table, how many of its rows reach `game.db`, and for those that
do not, **a named reason**. The reasons are the point: an absence with a
reason is a decision, and an absence without one is this instrument's
whole output.

Matched on the compendium **`id` column**, which every built table carries,
rather than on a ref prefix. That matters: base armour is built as `a1`
from `Item.ID = 1` and base weapons as `w3593`, so a prefix test reports
408 armours and 117 weapons missing when they are all present. Measured --
the first draft did exactly that.

**Per category, never a global union.** Source ids are per-table, so
`Item.ID = 352` and `Class.ID = 352` are different things with the same
integer. Unioning every built table's ids and asking "is 352 present"
answered *yes* for both and reported a clean tree. Also measured, also in
the first draft, and it is the more dangerous of the two mistakes because
it fails towards silence.

## Not a gate at zero, deliberately

The honest count will never be zero. 1,273 items and 4,900 powers are
above the project's level ceiling on purpose, five categories have no
built table at all, and a new book would land hundreds of rows before
anybody writes against them. A check that reds on any of that would be
switched off within a day -- which is what `leaks.py --ingest`'s baseline
exists to avoid, and this follows it: **red on a NEW unexplained absence
only**, and report a shrinking residue as the good direction.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "scripts" / "fixtures" / "parity.json"

#: Each source table and the built tables that may legitimately hold it.
#:
#: An empty tuple means **no built table**, which is a category this
#: project does not model -- not a gap. `scripts/compendium.py` draws the
#: same distinction per row and its note says why it must: collapsing
#: "the ETL did not build it" into "nothing was ever going to" invents a
#: backlog out of the categories nobody intended.
GROUPS: dict[str, tuple[str, ...]] = {
    "Item": ("item", "armour", "weapon"),
    "Power": ("power",),
    "Monster": ("monster",),
    "Feat": ("feat",),
    "Class": ("class",),
    "Race": ("race",),
    "Trap": ("trap",),
    "Terrain": ("terrain",),
    "Poison": ("poison",),
    "Disease": ("disease",),
    "Associate": ("associate",),
    "Companion": ("companion",),
    "Background": ("background",),
    "Deity": ("deity",),
    "Ritual": ("ritual",),
    "ParagonPath": (),
    "EpicDestiny": (),
    "Theme": (),
    "Glossary": (),
    "Skill": (),
}

#: Which source column carries the printed level, where one does. `Power`
#: uses `Level` and `Item` uses `LevelSort`, and getting that wrong is not
#: a small error: reading `LevelSort` off `Power` -- which has no such
#: column -- made every level come out 0 and reported **5,162**
#: unexplained absences where the real number is 262.
LEVEL: dict[str, str] = {
    "Item": "LevelSort",
    "Power": "Level",
    "Monster": "Level",
    "Trap": "Level",
    "Disease": "Level",
    "Poison": "Level",
}

#: The project's level ceiling, read from the importer rather than typed
#: here so the two cannot drift.
def _ceiling() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from combat_engine.etl.item import MAX_ITEM_LEVEL

    return MAX_ITEM_LEVEL


#: Reasons an absence is a decision rather than a finding. Each is a
#: measured population, named, with the count it stood at when written --
#: so a reader can tell "this reason covers 105 rows" from "this reason is
#: a wildcard".
EXCUSED: dict[str, str] = {
    "Class": "the 51 hybrid classes, which this project does not model -- "
             "eight PHB classes only",
    "Companion": "built under its own ref scheme with no `id` column to "
                 "match on; 105 of 105 rows are present in `companion`, "
                 "counted by hand",
    "Power": "the divinity and feat-granted powers printed inside a feat's "
             "entry, built under the FEAT's ref as `fNNNb` rather than "
             "`pNNNN` -- 230 such rows exist in `feat`",
}


#: Which source table a ref's **prefix** names, for the citation pass.
#: `w` is `Item` because a base weapon is built as `w3593` from
#: `Item.ID = 3593`, which `measure`'s own note records as the mistake a
#: prefix test makes if it assumes otherwise.
#:
#: `cf:`, `rt:`, `t:` and `comp:` are deliberately absent: those are refs
#: the **tree** coins rather than ids the importer mints, so there is no
#: source row to ask about and a citation of one is `refs.py`'s question,
#: not this file's.
PREFIX: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^p(\d+)"), "Power"),
    (re.compile(r"^m(\d+)"), "Monster"),
    (re.compile(r"^i(\d+)"), "Item"),
    (re.compile(r"^w(\d+)$"), "Item"),
    (re.compile(r"^f(\d+)b?$"), "Feat"),
    (re.compile(r"^r(\d+)$"), "Race"),
)

#: A ref-shaped token as a **spec** spells them. Anchored on the prefixes
#: the importer mints, like `refs.py`'s pattern and for its stated reason:
#: `d20` and `1d6` are letter-then-digits and are not refs.
#:
#: **The left boundary is `(?<![\w:-])` and not `\b`**, which is the
#: difference between 11 findings and 0. A `\b` matches inside a longer
#: ref: `cf:fighter-slayer-f10` ends in `-f10`, and `-` is a word
#: boundary, so the walk reported `f10` as a cited feat that resolves to
#: nothing -- nine of its eleven first findings were that, one per class
#: feature suffix. The same trap this tree has recorded twice, under
#: *"a stem matched without a left boundary hits words ending in it"*.
CITED = re.compile(
    r"(?<![\w:-])(?:m\d+(?:c\d+)?a\d+|m\d+c\d+|m\d+"
    r"|p\d+|i\d+[px]\d+|i\d+|f\d+b?"
    r"|x\d+_[0-9a-f]+|r\d+|w\d+)\b"
)


def _alias_tables() -> tuple[str, ...]:
    """The source tables the `x<n>_` prefixes index, from the importer.

    Read rather than typed, for `_ceiling`'s reason: the prefix **is** the
    tuple position, so a copy here would be a second source of truth for
    a mapping that is already load-bearing in `etl/build.py`. Its own note
    records the cost of getting one entry wrong by hand.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from combat_engine.etl.build import _ALIAS_TABLES

    return _ALIAS_TABLES


def _minted_hash() -> re.Pattern[str]:
    """`x12_<sha1[:8]>` -- a shared monster ability with no table behind it.

    The one `x<n>_` prefix `_ALIAS_TABLES` does not produce, which
    `etl/build.py` says in so many words after this was got wrong once.
    Its index is past the end of that tuple, so it is told apart by
    position rather than by the hash shape.
    """
    return re.compile(rf"^x{len(_alias_tables()) + 1}_")


def _source() -> sqlite3.Connection:
    sys.path.insert(0, str(ROOT / "src"))
    from combat_engine.db import SOURCE

    if not Path(SOURCE).exists():
        print(f"  the compendium is not here: {SOURCE}")
        raise SystemExit(0)
    con = sqlite3.connect(str(SOURCE))
    con.row_factory = sqlite3.Row
    return con


def _built() -> sqlite3.Connection:
    sys.path.insert(0, str(ROOT / "src"))
    from combat_engine.db import game

    return game()


def _ids(game: sqlite3.Connection, tables: tuple[str, ...]) -> set[int]:
    """The source ids a group of built tables holds."""
    out: set[int] = set()
    for table in tables:
        cols = {c[1] for c in game.execute(f"PRAGMA table_info({table})")}
        if "id" not in cols:
            continue
        out |= {
            r[0] for r in game.execute(
                f"SELECT DISTINCT id FROM {table} WHERE id IS NOT NULL")
        }
    return out


def _level(row: sqlite3.Row, col: str | None) -> int:
    # **`set(row.keys())` and not `col in row`.** A `sqlite3.Row` is a
    # sequence, so `in` tests its VALUES -- ruff's SIM118 fix here would
    # have asked whether the column *name* is one of the row's cells,
    # which is False for every row and would have made every level 0.
    if not col or col not in set(row.keys()):
        return 0
    try:
        return int(str(row[col]).strip() or 0)
    except (TypeError, ValueError):
        return 0


def measure() -> dict:
    src, game, ceiling = _source(), _built(), _ceiling()
    report: dict = {"ceiling": ceiling, "tables": {}}
    for table, tables in GROUPS.items():
        have = _ids(game, tables)
        rows = band = unexplained = 0
        missing: list[int] = []
        col = LEVEL.get(table)
        for row in src.execute(f"SELECT * FROM [{table}]"):
            rows += 1
            if row["ID"] in have:
                continue
            if col and _level(row, col) > ceiling:
                band += 1
            else:
                unexplained += 1
                missing.append(row["ID"])
        report["tables"][table] = {
            "rows": rows,
            "built": len(have),
            "above_band": band,
            "unexplained": unexplained,
            # Kept per id, not only counted, for the reason
            # `audited.json`'s per-ref lists exist: a count cannot tell
            # ten rows arriving from ten rows leaving.
            "missing": sorted(missing),
            "no_table": not tables,
            "excused": EXCUSED.get(table, ""),
        }
    report["cited"] = _cited(src, game, ceiling)
    return report


def _spec_tables(game: sqlite3.Connection) -> list[str]:
    """Every built table carrying both a `ref` and a `spec` column.

    **Asked of the schema rather than listed.** The root `CLAUDE.md`
    records a list of eleven going stale against a schema of fifteen, and
    a reader diffing eleven of them missed four. A list here would grow
    the same way: a table gains a `spec` column whenever an importer
    lands.
    """
    out = []
    for (name,) in game.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        cols = {c[1] for c in game.execute(f"PRAGMA table_info({name})")}
        if {"ref", "spec"} <= cols:
            out.append(name)
    return sorted(out)


def _every_ref(game: sqlite3.Connection) -> set[str]:
    """Every ref `game.db` holds, in any table that has the column.

    **Every table, not a list of them.** `refs.py` carries 19 names and
    `game.db` has 25 tables with a `ref` column, so a citation of a
    ritual, a deity, a poison or a condition resolves there and not here
    -- and `refs.py`'s own comment records that exact failure happening
    once before, when 110 refs were flagged and most were races in a
    table it had not loaded.
    """
    out: set[str] = set()
    for (name,) in game.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        try:
            out |= {r[0] for r in game.execute(f"SELECT ref FROM {name}")
                    if r[0]}
        except sqlite3.OperationalError:
            continue
    return out


def _cited(src: sqlite3.Connection, game: sqlite3.Connection,
           ceiling: int) -> dict:
    """Every ref a **spec** names, and why a non-resolving one is excused.

    The mirror of `measure` on the other axis. That one asks whether a
    source row reached `game.db`; this asks whether a ref the built specs
    **cite** can be followed -- and a spec is what an author is handed, so
    an unfollowable citation is a row referring to something it cannot
    name.

    **The classification is the whole of the work, and a count is 83%
    noise without it.** Measured over every spec column: 308 distinct
    tokens resolve to nothing across 640 spec rows, and most are
    decisions:

    ```
    p     145 tokens / 259 rows   all present in the source, all above the ceiling
    x7_   113 / 495               Theme: present in the source, no built table
    x8_     1 / 1                 ParagonPath, the same
    x3_    23 / 27                Trap: the row IS built, under `t:<id>` -- #1625
    x12_   21 / 39                minted for a shared ability, no table -- #1392
    m       4 / 6                 2 of the 4 are in the source
    w       1 / 1                 one token
    ```

    So a pass reporting the 308 could not pass, which this project
    forbids outright. The three excuses below each name a measured
    population, exactly as `EXCUSED` does for the row axis.
    """
    aliases, minted = _alias_tables(), _minted_hash()
    have = _every_ref(game)
    ids = {t: _ids(game, g) for t, g in GROUPS.items()}
    # The source level of a row, per table, loaded once: the walk asks
    # about a few hundred ids and a query per id is a few hundred queries.
    levels: dict[str, dict[int, int]] = {}
    for table, col in LEVEL.items():
        try:
            rows = src.execute(f"SELECT ID, [{col}] FROM [{table}]").fetchall()
        except sqlite3.OperationalError:
            continue
        levels[table] = {r[0]: _level(r, col) for r in rows}
    known_ids: dict[str, set[int]] = {}
    for table in GROUPS:
        try:
            known_ids[table] = {
                r[0] for r in src.execute(f"SELECT ID FROM [{table}]")}
        except sqlite3.OperationalError:
            known_ids[table] = set()

    def source_of(token: str) -> tuple[str, int] | None:
        """`(source table, id)` for a token, or None if the tree coined it."""
        got = re.match(r"^x(\d+)_(\d+)$", token)
        if got:
            idx = int(got.group(1))
            if idx < len(aliases):
                return aliases[idx], int(got.group(2))
            return "", 0
        for rx, table in PREFIX:
            m = rx.match(token)
            if m:
                return table, int(m.group(1))
        return None

    seen = 0
    tokens: dict[str, dict] = {}
    for table in _spec_tables(game):
        # **`if not src: continue`, not `src and ...`.** The `and` form
        # made `rows` a `Connection | list`, which the loop below cannot
        # iterate -- a shape `ty` is right about even though `src` is
        # always truthy when the walk runs. #1277.
        if not src:
            continue
        rows = game.execute(
            f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL").fetchall()
        for ref, spec in rows:
            for token in set(CITED.findall(spec or "")):
                seen += 1
                if token in have:
                    continue
                entry = tokens.setdefault(
                    token, {"rows": set(), "reason": ""})
                entry["rows"].add(f"{table}.{ref}")
    for token, entry in tokens.items():
        if minted.match(token):
            entry["reason"] = ("minted for a shared ability with no table"
                               " behind it -- #1392")
            continue
        where = source_of(token)
        if where is None:
            entry["reason"] = "coined by the tree, not minted -- refs.py asks"
            continue
        table, ident = where
        if not table:
            entry["reason"] = "an alias prefix past the end of _ALIAS_TABLES"
            continue
        if not GROUPS.get(table, ()):
            entry["reason"] = f"{table}: no built table -- not modelled"
            continue
        # **"IS built" is asked FIRST, and the order cost two wrong
        # answers while it was not.** Asking the ceiling first excused 14
        # of the 23 trap citations as a level decision when their rows are
        # present, hiding the spelling bug in most of its own population.
        # Asking "is the id in the source" first left `m1664` and `m509`
        # unexplained: neither is a compendium `Monster` id -- both are
        # conjurations whose parent entry is an **item** -- and both are
        # built, as `m1664c0` and `m509c0`, with the parent id in
        # `monster.id`. All six orphan conjuration parents are like that.
        #
        # A row that is present is present whatever its level and whatever
        # table its id came from. Absence is the only thing the ceiling
        # and the source can explain.
        if ident in ids.get(table, set()):
            entry["reason"] = (f"{table}: the row IS built, under another"
                               " ref spelling -- #1625")
            continue
        if ident not in known_ids.get(table, set()):
            entry["reason"] = ""
            continue
        if levels.get(table, {}).get(ident, 0) > ceiling:
            entry["reason"] = f"{table}: above the level ceiling"
            continue
        entry["reason"] = ""
    return {
        "seen": seen,
        "dead": {k: {"rows": sorted(v["rows"]), "reason": v["reason"]}
                 for k, v in sorted(tokens.items())},
    }


#: Imported mechanics no code names, by ref. `#1607`.
#:
#: **The second axis, and `parity.py` could not answer it.** Everything
#: above compares the source against the built database -- *present?* A
#: row can be imported, at exact parity, and read by nothing, which is
#: the question `#1607` is titled for and which that issue was closed
#: against its own last paragraph for.
#:
#: Asked of the **items with printed mechanics and no `item_block`**,
#: which is the population that issue measured: nothing is declarable
#: from them, so no author is ever handed one, and no reader takes
#: `item.spec` for behaviour.
#:
#: **"No `item_block`" is not "unreachable", and the difference is 41 of
#: 54.** `#1607` reports *"54 item rows carry printed text nothing can
#: read"*. Measured by asking whether each ref is **named anywhere** in
#: `src/` or `scripts/`:
#:
#: ```
#: spec-carrying, no block        54
#:   named somewhere              41     39 Weapon + 2 Item Set
#:   named NOWHERE                13     all Item Set
#: ```
#:
#: The 39 are the **superior implements**, reached through
#: `chargen.SUPERIOR_IMPLEMENTS` and `SUPERIOR_BASE` -- hand-transcribed
#: tables keyed by these very refs, with `chargen.SUPERIOR` deriving a
#: `Weapon` for each and `BUILD_OPTIONS["f2624"]` offering the armable
#: ones. They have no `item_block` because an implement's benefit is a
#: property table rather than a power, which is the same reason 255 other
#: no-block items are fine.
#:
#: So the real finding is **13**, every one an `Item Set`, and the gap is
#: narrower than a missing roster. **The roster exists**: `item_set(set_ref,
#: member_ref, ord)` holds 68 membership rows across all 15 sets, and
#: `Cast.item_set()` reads it. What these thirteen are is the set
#: **definition** rows, whose `spec` carries the graduated payout --
#: *"Pieces 2: ...; Pieces 4: ..."* -- and there is nowhere to declare
#: that: a row is declared against an `item_block`, a set has none, and
#: `c.item_set()` answers *how many pieces* rather than *what the set pays
#: for having them*.
#:
#: Said at this length because `#1607`'s closing comment asserted the
#: opposite -- *"the database has no set column and no set table"* -- in a
#: commit about reachability, without running the one `select` that
#: answers it.
#:
#: **What this proves and what it does not.** A ref named in a `.py` file
#: is not necessarily *read* -- it could sit in a comment. What a ref
#: named **nowhere** proves is the stronger half and the one that
#: matters: no code can reach it, whatever it says. So the number is a
#: floor on reachable and an exact count of unreachable, which is the
#: direction the gate needs.
#:
#: Shrinks and never grows, like every baseline here.
UNREACHABLE: frozenset[str] = frozenset({
    # `i399`-`i411` less `i407`, and `i431`: printed item SETS, the
    # definition rows rather than members. Their specs hold the graduated
    # payout and nothing can declare it -- see the note above, and note
    # that the **roster is not** what is missing: `item_set` holds 68
    # membership rows across all 15 sets and `c.item_set()` reads them.
    "i399", "i400", "i401", "i402", "i403", "i404", "i405", "i406",
    "i408", "i409", "i410", "i411", "i431",
})


def _unreachable() -> tuple[list[str], list[str]]:
    """`(named nowhere, newly named)` among the spec-carrying no-block items.

    Both directions, because a baseline that only grows catches nothing:
    a ref that becomes reachable has to come **out** of `UNREACHABLE`, or
    the list stops meaning what it says.
    """
    import re as _re

    game = _built()
    items = {r["ref"]: (r["spec"] or "")
             for r in game.execute("SELECT ref, spec FROM item")}
    blocks = {r["ref"] for r in game.execute("SELECT ref FROM item_block")}
    subject = sorted(
        ref for ref, spec in items.items()
        if spec.strip()
        and not any(b.startswith(ref) and b != ref for b in blocks)
    )
    # **This file is excluded, and leaving it in made the check
    # vacuous.** `UNREACHABLE` lists the refs by name, so the first run
    # after the baseline was written reported **0 orphans** and then
    # reported all 13 as *"named now -- take it out"*: the list had made
    # its own subject reachable. `scripts/CLAUDE.md`'s *"a check that
    # passes over its own subject matter is the one to distrust"*,
    # arriving through the baseline rather than the matcher.
    #
    # Only this file. A ref named in `drivers.py` is named by a rule that
    # drives it, which is a real reader for this question; a ref named in
    # the list of things nothing reads is not.
    here = (ROOT / "scripts" / "parity.py").resolve()
    source: list[str] = []
    for root in ("src/combat_engine", "scripts"):
        for f in (ROOT / root).rglob("*.py"):
            if f.resolve() == here:
                continue
            source.append(f.read_text())
    blob = "\n".join(source)
    orphan = [ref for ref in subject
              if not _re.search(rf'"{_re.escape(ref)}"', blob)]
    return orphan, sorted(set(orphan) - UNREACHABLE)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quiet", action="store_true", help="counts only")
    ap.add_argument("--record", action="store_true", help="write the baseline")
    ap.add_argument("--find", metavar="REGEX",
                    help="search the SOURCE and say what is built")
    args = ap.parse_args()

    if args.find:
        return _find(args.find)

    got = measure()
    was = json.loads(BASELINE.read_text()) if BASELINE.exists() else None

    owed = 0
    if not args.quiet:
        print(f"  the level ceiling is {got['ceiling']}\n")
        head = f"  {'source':14}{'rows':>6}{'built':>7}{'band':>7}{'unexpl':>8}"
        print(head)
    exact = []
    for table, t in got["tables"].items():
        if not args.quiet:
            note = ""
            if t["no_table"]:
                note = "  no built table -- not modelled"
            elif t["excused"] and t["unexplained"]:
                note = "  excused: " + t["excused"][:48]
            print(f"  {table:14}{t['rows']:6}{t['built']:7}"
                  f"{t['above_band']:7}{t['unexplained']:8}{note}")
        if (t["rows"] == t["built"]) and t["rows"]:
            exact.append(table)
        if not t["no_table"] and not t["excused"]:
            owed += t["unexplained"]

    print(f"\n  {len(exact)} table(s) at EXACT parity: {', '.join(exact)}")

    # ---- the citation axis -------------------------------------------
    # **`Any`, because this really is dynamic.** `got` is parsed JSON,
    # so the checker can only say `Unknown | int | dict` for anything
    # read out of it -- and the four diagnostics below (`.items`,
    # `.values`, `len`, a subscript) are all that one fact. Annotating
    # the shape honestly is better than four suppressions. #1277.
    cited: dict[str, Any] = got.get("cited") or {"seen": 0, "dead": {}}
    dead: dict[str, dict[str, Any]] = cited["dead"]
    bare = sorted(k for k, v in dead.items() if not v["reason"])
    if not args.quiet:
        why: dict[str, int] = {}
        for v in dead.values():
            if v["reason"]:
                why[v["reason"]] = why.get(v["reason"], 0) + 1
        print(f"\n  {cited['seen']} ref(s) cited in a spec,"
              f" {len(dead)} resolving to nothing:")
        for reason, n in sorted(why.items(), key=lambda kv: -kv[1]):
            print(f"      {n:4} excused -- {reason}")
        print(f"      {len(bare):4} with NO recorded reason")

    # **`--record` has to work with no baseline**, which the first draft
    # got wrong: this branch returned before reaching the write below, so
    # the one invocation meant to create the file could never create it.
    if was is None:
        if args.record:
            _write(got)
            return 0
        print("  no baseline yet -- write one with `--record`")
        return 0

    fresh: list[str] = []
    healed: list[str] = []
    for table, t in got["tables"].items():
        old = (was.get("tables") or {}).get(table) or {}
        before = set(old.get("missing") or [])
        now = set(t["missing"])
        for i in sorted(now - before):
            fresh.append(f"{table}:{i}")
        for i in sorted(before - now):
            healed.append(f"{table}:{i}")

    if healed:
        print(f"  {len(healed)} absence(s) resolved since the baseline, which"
              f" is the good direction: {', '.join(healed[:6])}"
              f"{' ...' if len(healed) > 6 else ''}")
    if fresh:
        print(f"\n  {len(fresh)} row(s) NEWLY absent from `game.db`:")
        for item in fresh[:20]:
            print(f"      {item}")
        print("\n  A source row this build stopped taking. Either the"
              " importer narrowed or the reason is missing from `EXCUSED` --"
              " say which, and re-record only once it is explained.")
        return 1

    # **Per token, and the baseline may shrink and never grow**, which is
    # `keywords.json`'s shape and is stricter than the count beside it: a
    # count cannot tell one citation healing from another arriving.
    was_cited = (was.get("cited") or {}).get("dead") or {}
    had_bare = {k for k, v in was_cited.items() if not (v or {}).get("reason")}
    new_bare = sorted(set(bare) - had_bare)
    gone_bare = sorted(had_bare - set(bare))
    if gone_bare:
        print(f"\n  {len(gone_bare)} citation(s) now followable or excused,"
              f" which is the good direction: {', '.join(gone_bare[:6])}"
              f"{' ...' if len(gone_bare) > 6 else ''}")
    if new_bare:
        print(f"\n  {len(new_bare)} ref(s) NEWLY cited by a spec and"
              f" resolving to nothing:")
        for token in new_bare[:20]:
            print(f"      {token} <- "
                  + ", ".join(dead[token]["rows"][:3]))
        print("\n  A spec names a ref an author cannot follow. Either the"
              " mint and the importer disagree about the spelling, or the"
              " entity is genuinely absent -- say which. #1392, #1625.")
        return 1

    # ---- the reachability axis, which is a different question --------
    orphan, fresh_orphan = _unreachable()
    healed_orphan = sorted(UNREACHABLE - set(orphan))
    if fresh_orphan:
        print(f"\n  {len(fresh_orphan)} imported row(s) with printed"
              f" mechanics are named NOWHERE in src/ or scripts/, so no"
              f" code can reach them:")
        for ref in fresh_orphan[:20]:
            print(f"      {ref}")
        print("  Either something has to read it or the reason belongs in"
              " `parity.UNREACHABLE`. #1607.")
        return 1
    if healed_orphan:
        print(f"\n  {len(healed_orphan)} entr"
              f"{'y' if len(healed_orphan) == 1 else 'ies'} in"
              f" `UNREACHABLE` is named now -- take it out, or the list"
              f" stops meaning what it says:")
        for ref in healed_orphan[:20]:
            print(f"      {ref}")
        return 1
    print(f"  {len(orphan)} imported row(s) with printed mechanics are"
          f" named nowhere, all of them recorded (#1607)")
    print(f"  {owed} row(s) absent with no recorded reason, and none of them"
          " is new")
    print(f"  {len(bare)} cited ref(s) resolve to nothing with no recorded"
          f" reason, and none of them is new")
    if args.record:
        _write(got)
    return 0


def _write(got: dict) -> None:
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    BASELINE.write_text(json.dumps(got, indent=2, sort_keys=True) + "\n")
    print(f"  baseline written to {BASELINE.relative_to(ROOT)}")


def _find(pattern: str) -> int:
    """Search the **source** and say, per row, whether it was built.

    The half that makes the right query the easy one. The reasoning error
    this file exists for is not that `game.db` is hard to query -- it is
    that querying it is the obvious thing to do and gives a confidently
    wrong answer about the source.
    """
    src, game = _source(), _built()
    rx = re.compile(pattern, re.I)
    hits = 0
    for table, tables in GROUPS.items():
        have = _ids(game, tables)
        for row in src.execute(f"SELECT ID, Name FROM [{table}]"):
            if not rx.search(row["Name"] or ""):
                continue
            hits += 1
            if not tables:
                where = "no built table for this category"
            elif row["ID"] in have:
                where = f"built -- in {' or '.join(tables)}"
            else:
                where = "NOT BUILT"
            print(f"  {table:12} id={row['ID']:<6} {where}")
    print(f"\n  {hits} source row(s) matched {pattern!r}")
    print("  Names are deliberately not printed: this reports WHERE a row"
          " is, not what it says.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
