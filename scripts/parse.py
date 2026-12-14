#!/usr/bin/env python
"""Run one parser over one block, before any rebuild. `#1757`.

`etl/build.py` names a "parse-level harness" four times as the thing the
rules already ask for, and there was no entry point for it -- so it was
improvised in-session each time, and the session after that reached for a
rebuild instead. A rebuild is 20+ minutes and deletes its own output first;
this is seconds and touches nothing.

## Why this is an instrument and not a unit test

The root rule against unit tests is right everywhere behaviour is emergent:
this engine's failure mode is *silently false* -- a modifier nothing
consults -- and a unit test of the modifier passes. Only a board shows that
nothing read it.

`etl/` is the exception, structurally: it is near-pure functions over text.
A parser takes a block of HTML and returns a value. There is no board,
nothing emergent and no mock -- so the cheap narrow check is not a unit
test wearing a costume, it is an instrument that happens to be fast.

## The expectation is the compendium's own columns, not the parser's output

The failure to avoid is a fixture that encodes **what the parser does**
rather than **what the page says** -- the "asserting the implementation"
fault `prove-a-rule` is about. So nothing here records a parsed value as
truth. The `Monster` table carries `Level`, `Role` and `XP` as its own
columns, independent of the stat block text the parser reads, and those are
the page's statement. This asks whether the parser agrees with them.

**That is also why no expectation is stored in a tracked file.** The
comparison is computed per run against the compendium, so the fixture holds
only **ids and a reason** -- the disagreements that are known and explained.
A tracked fixture of expected *values* would carry printed names for any
field that is a name, which the one rule forbids outright.

## What it reads

`compendium.sqlite`, never `data/game.db` -- the whole point is to run
*before* a rebuild, so it cannot depend on the rebuild's output. It exits
`NOTHING_IN_SCOPE` when the compendium is absent rather than passing, which
is a tree with nothing to look at rather than a clean one.

    uv run scripts/parse.py --show 1455        one block, every field it got
    uv run scripts/parse.py                    the agreement check
    uv run scripts/parse.py --limit 400        a sample, for a quick read
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from combat_engine.db import ROOT
from combat_engine.etl import monster as monster_mod

#: `check.py`'s "there was nothing here to look at" code, which is not a
#: pass. A walk that cannot see its subject must not exit 0 -- one branch
#: here used to and it read exactly like a clean run (#1704).
NOTHING_IN_SCOPE = 3

#: Ids whose parsed value disagrees with the compendium's own column, with
#: the reason. **A per-ref baseline, not a count**: an id not on this list
#: that disagrees is red, and an id on it that now *agrees* is also red, so
#: the file tightens when a parser is fixed and cannot be used to absorb a
#: regression. Same shape as `cards.KNOWN` and `localise.KNOWN_LABEL_DRIFT`.
WAIVERS = pathlib.Path(__file__).resolve().parent / "fixtures" / "parsed.json"

#: The columns the compendium states for itself, against the `Monster`
#: attribute the parser fills from the block's text.
CHECKED = (("XP", "xp"), ("Level", "level"))


def _compendium() -> sqlite3.Connection | None:
    path = pathlib.Path(ROOT) / "compendium.sqlite"
    if not path.exists():
        return None
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _parsed(row: sqlite3.Row) -> monster_mod.Monster:
    """One block through the real parser, with the real column hints."""
    return monster_mod.parse(
        int(row["ID"]), row["Txt"] or "",
        source=row["Source"] or "",
        printed_level=int(row["Level"]) if row["Level"] is not None else None,
        printed_role=row["Role"] or "",
    )


def _as_int(value: object) -> int | None:
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def show(con: sqlite3.Connection, row_id: int) -> int:
    """Every mechanical field one block parses to. **No name is printed.**"""
    row = con.execute(
        "SELECT ID, Txt, Source, Level, Role, XP FROM Monster WHERE ID = ?",
        (row_id,),
    ).fetchone()
    if row is None:
        print(f"no block with id {row_id} in the compendium")
        return 1
    got = _parsed(row)
    print(f"id {row_id}, {len(row['Txt'] or '')} characters of source")
    print(f"  the compendium's own columns: "
          f"Level={row['Level']!r} Role={row['Role']!r} XP={row['XP']!r}")
    print("  what the parser read out of the block:")
    for name in ("level", "role", "xp", "hp", "ac", "fort", "ref", "will",
                 "initiative", "speed", "size", "origin", "kind", "minion",
                 "elite", "solo", "leader", "keywords", "resist", "immune"):
        if hasattr(got, name):
            print(f"    {name:12} {getattr(got, name)!r}")
    print(f"  abilities: {len(got.abilities)}")
    return 0


def agree(con: sqlite3.Connection, limit: int = 0) -> int:
    """Does the parser agree with the columns the compendium states itself."""
    waived: dict[str, str] = {}
    if WAIVERS.exists():
        waived = json.loads(WAIVERS.read_text()).get("disagree", {})

    sql = ("SELECT ID, Txt, Source, Level, Role, XP FROM Monster "
           "WHERE Txt IS NOT NULL ORDER BY ID")
    if limit:
        sql += f" LIMIT {int(limit)}"

    disagree: dict[str, list[str]] = {}
    seen = 0
    for row in con.execute(sql):
        seen += 1
        try:
            got = _parsed(row)
        except Exception as exc:  # a raise is the loudest disagreement there is
            disagree.setdefault(str(row["ID"]), []).append(
                f"parse raised {type(exc).__name__}")
            continue
        for column, attribute in CHECKED:
            want = _as_int(row[column])
            if want is None:
                continue
            mine = _as_int(getattr(got, attribute, None))
            if mine != want:
                disagree.setdefault(str(row["ID"]), []).append(
                    f"{attribute}={mine} against the column's {column}={want}")

    new = {k: v for k, v in disagree.items() if k not in waived}
    healed = [k for k in waived if k not in disagree]

    print(f"{seen} blocks parsed, {len(CHECKED)} column(s) compared each")
    print(f"  disagreeing: {len(disagree)}  "
          f"({len(waived)} of them explained in {WAIVERS.name})")
    for ref, why in sorted(new.items())[:20]:
        print(f"  NEW  id {ref}: {'; '.join(why)}")
    # **Not reported under `--limit`, and a plant is why.** A sample stops
    # before most ids, so every waived id the sample never reached reads as
    # healed -- my own plant printed `HEALED 5452` while the sample ended at
    # 800. A sample cannot clear a waiver, and printing that it did is the
    # same lie as acting on it.
    if limit:
        print(f"  ({len(waived)} waiver(s) not re-checked: a sample cannot "
              f"clear one, so HEALED is not reported under --limit)")
    else:
        for ref in sorted(healed)[:20]:
            print(f"  HEALED  id {ref} agrees now -- take it off the waiver "
                  f"list in the same commit")
    if new:
        print(f"{len(new)} block(s) disagree with the compendium's own "
              f"columns and are not explained")
        return 1
    if healed and not limit:
        print(f"{len(healed)} waiver(s) are no longer needed -- a waiver kept "
              f"past its cause hides the next regression")
        return 1
    print("every block agrees with the columns the compendium states, or is "
          "explained")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--show", type=int, metavar="ID",
                    help="print every field one block parses to")
    ap.add_argument("--limit", type=int, default=0,
                    help="parse only the first N blocks, for a quick read."
                         " A sample cannot clear a waiver, so HEALED is not"
                         " reported under it")
    args = ap.parse_args()

    con = _compendium()
    if con is None:
        print("SKIPPED: no compendium.sqlite -- this instrument reads the "
              "compendium, never game.db, so it has nothing to look at")
        return NOTHING_IN_SCOPE
    if args.show is not None:
        return show(con, args.show)
    return agree(con, args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
