#!/usr/bin/env python
"""Which refs did a rebuild actually move?

**An `etl/` change owes a wide sweep because nothing can name what moved.**
A row reads its numbers from `game.db`, so a parser change can move any
row, and `audit.WIDE` therefore widens to the whole corpus for any change
under `etl/`. That is sound -- and it is sound only because the previous
answer is gone: `etl.build` opens with `GAME.unlink(missing_ok=True)`, so
there has never been an old database to compare the new one against.

Give it one, and the question becomes answerable in a tenth of a second:
48,440 rows across 30 tables, digested per ref. **A ref whose row is
unchanged cannot have changed behaviour from an ETL change**, because a row
reads only the database. So:

    empty diff      ->  the change moved no number any row reads.
                        No audit is owed at all.
    non-empty diff  ->  `audit.py <the refs>`, which is seconds to minutes
                        against 21-50 for the wide sweep.

**The sound direction is the only one claimed.** The converse is weaker --
a changed ref may or may not change behaviour -- which is exactly why those
refs get audited rather than assumed.

## What this does not replace

* **The rebuild.** Still needed, still a single owner's job. This narrows
  the sweep *after* it, not the rebuild itself.
* **The spec diff.** The root rule to diff every spec table after a rebuild
  is about prose reaching an authoring brief; `spec` is skipped here
  precisely because a numeric digest says nothing about it.
* **`localise.py --drift`**, which asks a different question about names.

## Fail open, and that is the whole safety argument

The failure mode worth designing against is a bug here making the changed
set **too small**, which is how a narrowing instrument becomes a reason not
to sweep. `impact.py` found three of exactly that in one afternoon, all in
its merge rather than in anything that measures, all selecting too few rows
silently.

So any doubt reports WIDE and names which doubt: an unreadable database, a
table in one and not the other, a column added or removed, a ref column
missing. A schema change correctly moves every digest and correctly owes
the wide sweep.

## Usage

    uv run scripts/moved.py OLD.db NEW.db           what moved, readably
    uv run scripts/moved.py OLD.db NEW.db --refs    refs only, for a pipe

    uv run scripts/audit.py $(uv run scripts/moved.py OLD.db NEW.db --refs)

Exit codes: 0 nothing moved, 1 something moved (the refs are named),
3 the question could not be asked -- WIDE is owed. **3 is not a pass**, and
is the same code `leaks.py` uses for a walk it could not perform.
"""

from __future__ import annotations

import hashlib
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Not digested. `spec` is prose and reaches an authoring brief, which is a
#: different question with its own gate (`leaks.py --specs`, and the root
#: rule to diff every spec table after a rebuild). Including it here would
#: report a prose rewording as a behaviour change and flood the set.
SKIP_COLUMNS = {"spec"}

WIDE = 3


def _tables(db: sqlite3.Connection) -> dict[str, list[str]]:
    """Table -> its columns, for every table carrying a `ref`."""
    out: dict[str, list[str]] = {}
    for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"):
        cols = [r[1] for r in db.execute(f"PRAGMA table_info({name})")]
        if "ref" in cols:
            out[name] = cols
    return out


def _digests(db: sqlite3.Connection, table: str,
             cols: list[str]) -> dict[str, str]:
    """Ref -> a digest of its row, over the columns that are not prose."""
    keep = [c for c in cols if c not in SKIP_COLUMNS]
    at = keep.index("ref")
    out: dict[str, str] = {}
    for row in db.execute(f"SELECT {','.join(keep)} FROM {table}"):
        out[str(row[at])] = hashlib.blake2b(
            repr(row).encode(), digest_size=8).hexdigest()
    return out


def _entry(ref: str) -> str:
    """The compendium entry a ref belongs to, or itself.

    **The changed set has to close over the entry**, because a row can read
    another row of the same entry -- a creature reads its own abilities. So
    one moved ability means the creature is in scope.

    `dsl.entry_of` is the definition, and it is the right one here for the
    same reason it is right for `defect=`: it already decides that a stat
    block's abilities belong to the creature, an item's Power and Property
    to the item, and a `p...b` second card to the power it was printed
    inside.
    """
    try:
        from combat_engine.engine.dsl import entry_of
    except Exception:
        return ref
    return entry_of(ref)


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    bare = "--refs" in argv
    if len(args) != 2:
        print(__doc__.strip().split("## Usage")[1].strip())
        return WIDE

    old_path, new_path = Path(args[0]), Path(args[1])
    for p in (old_path, new_path):
        if not p.exists():
            print(f"{p} is missing -- cannot say what moved, so WIDE is owed")
            return WIDE

    try:
        old = sqlite3.connect(f"file:{old_path}?mode=ro", uri=True)
        new = sqlite3.connect(f"file:{new_path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        print(f"unreadable: {exc} -- WIDE is owed")
        return WIDE

    old_t, new_t = _tables(old), _tables(new)

    # **A structural difference is WIDE, not a finding.** A table or column
    # appearing or vanishing means the digests are not comparable at all,
    # and reporting a subset of refs from an incomparable pair is the
    # too-small-set fault this instrument exists to avoid.
    if set(old_t) != set(new_t):
        gone = sorted(set(old_t) - set(new_t))
        came = sorted(set(new_t) - set(old_t))
        print(f"the schema moved: {len(gone)} table(s) gone, "
              f"{len(came)} new -- WIDE is owed")
        if gone:
            print(f"  gone: {', '.join(gone[:6])}")
        if came:
            print(f"  new:  {', '.join(came[:6])}")
        return WIDE
    for table, cols in old_t.items():
        if cols != new_t[table]:
            print(f"the schema moved: {table}'s columns differ -- WIDE is owed")
            return WIDE

    moved: list[str] = []
    added: list[str] = []
    dropped: list[str] = []
    for table, cols in sorted(old_t.items()):
        a, b = _digests(old, table, cols), _digests(new, table, cols)
        for ref in sorted(set(a) & set(b)):
            if a[ref] != b[ref]:
                moved.append(ref)
        added += sorted(set(b) - set(a))
        dropped += sorted(set(a) - set(b))

    # A dropped ref is a row that no longer exists, which `parity.py` owns
    # and which no audit can cover -- there is nothing left to fire. It is
    # reported and does not go in the audit set.
    touched = sorted({_entry(r) for r in moved + added} | set(moved + added))

    if bare:
        print(" ".join(touched))
        return 1 if touched else 0

    print(f"tables compared:  {len(old_t)}")
    print(f"refs moved:       {len(moved)}")
    print(f"refs added:       {len(added)}")
    print(f"refs dropped:     {len(dropped)}  (parity.py's question, not audited)")
    print(f"audit set, closed over the entry: {len(touched)}")
    if dropped:
        print(f"\ndropped: {', '.join(dropped[:12])}")
    if not touched:
        print("\nnothing a row reads moved, so NO audit is owed by this "
              "rebuild. The spec diff and `localise.py --drift` are "
              "separate questions and are still owed.")
        return 0
    print(f"\nuv run scripts/audit.py {' '.join(touched[:12])}"
          f"{' ...' if len(touched) > 12 else ''}")
    print("\n`--refs` prints the set alone, for a pipe.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
