"""Where the built database and the localisation live, and how to read them.

**The smallest module in the package, and it sits below every component.**
Nothing here imports anything else in `combat_engine`, which is what lets ETL,
content, chargen, story and the API all use it without any of them reaching
through another.

It used to live in `etl/build.py`, the module that *writes* `game.db`, and that
was the wrong place in a way with consequences rather than merely untidy:

* **Five components read it and none of them writes.** `chargen` (8 sites),
  `story` (3), `content` (2), `api` (2) and `scripts/` (18). The only writer is
  `scripts/build.py`.
* **Almost every one of those imports was function-local** -- buried inside the
  function that needed it rather than at the top of the file. That is not a
  style choice, it is people avoiding the import, and what they were avoiding
  is 3,828 lines of compendium parsing (`etl.feat`, `etl.html`, `etl.item`,
  `etl.monster`, `etl.power`, `etl.sanitise`, `etl.wields`) pulled in to open a
  read-only sqlite file.
* **`etl/CLAUDE.md` had to carry a warning about it**: that an ETL schema change
  reaches `engine` transitively through `content/loader.py`, so "engine does not
  import etl" is a wrong reading of the seam. With the read path here that
  warning describes a route that no longer exists.
* **And it caused a real bug.** `game()`'s docstring used to justify
  `check_same_thread=False` by reasoning about FastAPI's threadpool -- the
  extraction pipeline deciding connection policy for every reader in the system,
  on an argument about a web framework, somewhere nothing in `api/` could see
  it. Eight concurrent `POST /api/encounter` returned seven 500s. See
  `_connections`.

#334.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache, lru_cache
from pathlib import Path

#: The repository root. `parents[2]` from here -- `src/combat_engine/db.py` --
#: where it was `parents[3]` from `src/combat_engine/etl/build.py`. One
#: directory shallower, which is the whole difference and is easy to get wrong.
ROOT = Path(__file__).resolve().parents[2]

#: Your own copy of the compendium. Never committed, and nothing but `etl/`
#: should open it -- the path lives here because the ETL needs to know where to
#: read from and `scripts/leaks.py` needs it to check what came out.
SOURCE = ROOT / "compendium.sqlite"

#: The built database. Recreated from scratch by every build, by design.
GAME = ROOT / "data" / "game.db"

#: Printed names and flavour, git-ignored. The legal boundary: this file is the
#: only place a printed name is allowed to be, and the engine never reads it.
NAMES = ROOT / "localization" / "names.json"


#: A creature an adventure prints and the compendium lacks is numbered from
#: here. Its numbers are in `etl/book_creatures.json`, its name in that
#: adventure's own git-ignored `names.json`. **Nothing that draws a creature
#: may draw one**: it is for the page that names it. #2001.
FROM_A_BOOK = 9_000_000

#: Where an adventure keeps those names.
BOOK_NAMES = ROOT / "modules"


#: One connection per **thread**, not per process.
#:
#: This was `@lru_cache(maxsize=1)` plus `check_same_thread=False`, with a
#: docstring reasoning that "read-only, so sharing it is safe". That is not what
#: `check_same_thread` does: it makes sqlite3 *permit* cross-thread use, it does
#: not serialise it. One `Connection` has shared statement and cursor state, so
#: two threads executing on it interleave -- read-only prevents the *data* being
#: corrupted, not one thread's `fetchone()` being answered from another thread's
#: cursor.
#:
#: Measured. `POST /api/encounter` runs on a FastAPI worker thread, deliberately
#: (`api/app.py:113-118`), and eight concurrent creates returned **seven 500s
#: and one 200**. The tracebacks all landed in `content/loader.load` and
#: `loader.pick`, with `KeyError: 'no monster m1010'` for a ref that exists and
#: `IndexError: tuple index out of range` -- the two classic shapes of a cursor
#: read from the wrong thread. Run sequentially the same eight all returned 200.
#:
#: It also made `scripts/browser.py` -- the entire cover for `web/` --
#: non-deterministic: 5 failures, then 3, then 3, on byte-identical code.
_connections = threading.local()


def _open_game() -> sqlite3.Connection:
    db = getattr(_connections, "game", None)
    if db is None:
        if not GAME.exists():
            raise SystemExit(f"{GAME} is missing. Run: uv run scripts/build.py")
        # `check_same_thread` can go back to its default now: each connection is
        # only ever touched by the thread that opened it, which is the actual
        # invariant.
        db = sqlite3.connect(f"file:{GAME}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        _connections.game = db
    return db


def game() -> sqlite3.Connection:
    """The built database. The engine reads this, never the compendium.

    One connection per thread, opened once and kept. It used to open a fresh one
    on every call, and `loader.spawn` calls it several times per creature -- so
    building an audit board opened six connections, and an audit builds a
    hundred thousand boards. That optimisation is intact; what changed is that
    the cache is per thread rather than per process, because a
    `sqlite3.Connection` cannot be used from two at once. See `_connections`.
    """
    if _SEALED:
        raise sqlite3.OperationalError(
            "a build is running, and what is in game.db is the build before")
    return _open_game()


#: True while `etl.build` runs. See `sealed`.
_SEALED = False


@contextmanager
def sealed() -> Iterator[None]:
    """Nobody reads the built database while a new one is being made.

    A build that reads the last build's answer depends on what lay on the
    disk. Six names moved that way once. #1758, #1759.
    """
    global _SEALED
    _SEALED = True
    try:
        yield
    finally:
        _SEALED = False


@cache
def associated(feat: str, *, usage: str = "") -> tuple[str, ...]:
    """The powers a feat's printed Associated section names, by ref.

    *"A +2 bonus to attack rolls with that domain's associated at-will
    powers"* -- `f1962`, whose clause cannot be written any other way: the
    names in a feat's spec are prose to a row body, and matching them
    there would be a second copy of `etl.feat._associated_refs`' parse,
    which is the hardest thing in that importer.

    Read off `feat_power`, which ETL writes from the source's `href` ids
    rather than from the spec text -- the answer sheet rather than a
    parse. See that table's own comment.

    `usage` narrows to powers printed at that cadence, which is what a
    card naming *"associated **at-will** powers"* asks for. Measured when
    this landed: all 34 `Domain` feats name exactly 4 powers and **all 136
    are at-will**, so the filter is a no-op on today's data and is still
    the right read -- a later domain feat listing an encounter power would
    otherwise be paid for by a card that does not mention one.

    Cached per feat because a body calls it on a trigger and the answer
    cannot change inside a process. `associated.cache_clear()` after a
    rebuild, like `localisation` below.
    """
    sql = (
        "SELECT fp.power FROM feat_power fp "
        "JOIN power p ON p.ref = fp.power WHERE fp.feat = ?"
    )
    args: tuple[str, ...] = (feat,)
    if usage:
        sql += " AND p.usage = ?"
        args += (usage,)
    return tuple(r[0] for r in game().execute(sql + " ORDER BY fp.power", args))


@lru_cache(maxsize=1)
def shared_abilities() -> dict[str, str]:
    """Each monster ability ref mapped to the printed ability it is a copy
    of, or absent if it is the only printing.

    `#1622`. `monster_power` mints a ref per stat block, so one printed
    ability is 2 to 100 refs -- the largest is printed by 388 blocks --
    and a clause reading *"when an ally uses that ability"* could only
    ever match the copy in the reader's own block. `m3617a3` fired for its
    own kin and nothing else.

    The shared id is `x12_<digest of the printed name>`, which ETL already
    mints for the scrub and now writes rows for. A digest rather than a
    counter, so it is stable as the corpus grows; opaque, so no printed
    name enters a column.

    Read as one dict rather than per ref, because a trigger asks it on
    every `PowerUsed` on the board and the table is 4,636 rows -- one read
    and a dict lookup beats a query per event. `shared_abilities.cache_clear()`
    after a rebuild, like `localisation` below.
    """
    try:
        rows = game().execute("SELECT copy_ref, ref FROM shared_ability")
    except Exception:
        # A database built before `#1622` has no such table. An empty map
        # is the honest answer -- every ability is its own printing -- and
        # is exactly the behaviour every row had before this existed.
        return {}
    return {copy: shared for copy, shared in rows}


def same_printed_ability(one: str, two: str) -> bool:
    """Are these two refs copies of **one** printed ability? `#1622`.

    True for the same ref, which keeps every existing reading intact: a
    trigger that matched its own block's copy still does.

    False when either is the only printing, rather than falling back to
    something looser. An ability one block prints identifies that block,
    and `#175` is the whole argument for not guessing past that.
    """
    if one == two:
        return True
    if not one or not two:
        return False
    shared = shared_abilities()
    mine = shared.get(one)
    return bool(mine) and mine == shared.get(two)


@lru_cache(maxsize=1)
def localisation() -> dict[str, dict[str, str]]:
    """Printed names, if this machine has them. The engine never calls this.

    Cached: it is seventeen thousand entries, it is read once per name looked
    up, and re-parsing it each time was a quarter of the time taken to draw
    the board. Call `localisation.cache_clear()` after a rebuild.
    """
    if not NAMES.exists():
        return {}
    return json.loads(NAMES.read_text()) | book_names()


def book_names() -> dict[str, dict[str, str]]:
    """The names of creatures that only an adventure prints. #2001."""
    out: dict[str, dict[str, str]] = {}
    for path in sorted(BOOK_NAMES.glob("*/names.json")):
        out |= json.loads(path.read_text())
    return out
