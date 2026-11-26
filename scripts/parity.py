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
    return report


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

    print(f"  {owed} row(s) absent with no recorded reason, and none of them"
          " is new")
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
