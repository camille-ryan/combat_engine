"""The printed weapon table: what each base weapon's columns say.

**Below every component, for the reason `db.py` and `armour.py` are**, and
this module's shape copies `armour.py`'s because it is the same situation
one table over: a printed table that lived inside `chargen` while a second
reader wanted it from the kernel.

`#852` is the precedent and the argument is identical:

* **The reader already existed and was in the wrong layer.**
  `chargen._printed_weapons` has read this table into `Weapon` objects
  since `#339`, correctly and in detail -- the `melee` split between
  `ranged` and `thrown`, a weapon filed under two groups keeping the first
  -- and `chargen.PRINTED` is the result.
* **`engine -> chargen` is contractually zero**, and its contract carries
  no `ignore_imports` deliberately, because `#852` removed that edge
  rather than allow-listing it. So `c.as_weapon(base=)` could not reach
  the printed columns at all: not by importing chargen, which the gate
  refuses, and not by a second read, which is the duplication `#852`
  existed to end.

So the **columns** come out here and the **`Weapon`** is built one layer
up, in `components.weapon_from_printed`. That split is what lets this
module sit below everything: `Weapon` is an engine component, and a
printed table that imported the engine would not be a table any more.

The numbers are a **table, not behaviour**. Nothing here decides anything,
which is the test for whether something belongs this low.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache


@dataclass(frozen=True)
class Printed:
    """One row of the `weapon` table, the range columns split in two.

    The table prints **one** pair of range columns for both meanings and
    tells them apart with its `melee` flag, so `ranged` and `thrown` are
    the one thing here that is not a straight copy of a column. That is a
    reading of the page, so it belongs beside the page's own numbers.

    `melee` is kept as well. It is what the split is made from and a set
    filter should be able to ask the page's own question.

    All 117 printed weapons: 102 melee, 15 not, and the three categories
    the cards name (`simple`, `military`, `superior`) are the whole table
    rather than a subset of it.

    `chargen`'s reader has carried both halves since `#214`, where
    treating "not a ranged weapon" as "has no range" threw a dagger's
    printed 5/10 and a javelin's 10/20 away. Keep them separate:
    `Gear.ranged` means *can be fired*, and letting a thrown melee weapon
    answer it hands a rogue a ranged basic attack it does not have.
    """

    ref: str
    slug: str
    category: str
    hands: str
    damage: str
    proficiency: int
    reach: int
    group: str
    properties: frozenset[str]
    #: The table's own `melee` flag, kept as a column rather than derived
    #: back out of the two below. `ranged is None` does mean melee today,
    #: but it says so by accident -- a melee weapon that is not thrown
    #: carries `None` in both -- and a set filter asking "is this a melee
    #: weapon" should read the page's own word for it.
    melee: bool
    #: Short and long range when **fired**; `None` for a melee weapon.
    ranged: tuple[int, int] | None
    #: Short and long range when **thrown**; `None` for a weapon that is not.
    thrown: tuple[int, int] | None


#: What the four printed **improvised** profiles used to be, and why the
#: constant is gone.
#:
#: They lived here as a hand-written `IMPROVISED` table, on a note that
#: twice got the reason wrong -- first *"the compendium holds no row for
#: them"*, which is false (`i3624`, `i3625`, `i3626`, `i3634`), then
#: *"ETL drops all four on the level-0 clause"*, which is also false: the
#: weapon importer has no level test. The gate was `_PROFICIENT`, because
#: the page prints no proficiency for a chair, and that is the printed
#: `n/a` rather than an omission.
#:
#: `etl.build._weapons` admits them now, so the numbers have one home and
#: the interim table that held them is deleted. `#1621`.
#:
#: **What survives from that note is the arrangement**, and it is load
#: bearing: `printed()` sees only the dealt categories and `row()` sees
#: every category, so `c.as_weapon(base="w3626")` can put a chair in a
#: hand without a chair entering any draw. The exclusion simply moved
#: from "a separate dict" to "a `WHERE` clause", and `melee()` keeps its
#: three categories for the same reason.
IMPROVISED_CATEGORY = "improvised"


def row(ref: str) -> Printed | None:
    """One printed weapon profile by ref, improvised ones included.

    **The door that sees both tables**, where `printed()` deliberately
    sees only the dealt one. Every reader asking *"what does the page say
    about this ref"* wants this; the readers that enumerate what a
    character may be **given** want `printed()` and must keep wanting it.

    `components.weapon_from_printed` is the caller that matters: it is the
    one mapper from a column set to a `Weapon`, so routing it through here
    is what lets `c.as_weapon(base="w3626")` put a chair in a hand without
    a chair entering any draw.
    """
    got = printed().get(ref)
    return got if got is not None else improvised().get(ref)


@cache
def printed() -> dict[str, Printed]:
    """Every base weapon the book prints, by ref.

    `@cache`d, so the table is read once per process however many readers
    ask -- `armour.py` and `dc.py` both do the same, and there are three
    callers here (chargen's constants, `chargen.PRINTED`, and
    `Cast.as_weapon`).

    **Returns `{}` when there is no database rather than raising**, which
    is `chargen`'s own behaviour and is load-bearing there: its sixteen
    hand-written constants still work without one, and a `chargen` that
    raised at import would take every instrument with it.
    """
    return _by_ref(f"category != '{IMPROVISED_CATEGORY}'")


@cache
def improvised() -> dict[str, Printed]:
    """The four printed improvised profiles, by ref.

    Kept apart from `printed()` rather than filtered by its callers, which
    is the arrangement the deleted `IMPROVISED` constant had and the half
    worth keeping: `chargen` iterates `printed()` to build everything a
    character can be **dealt**, and `melee()` answers *"a different weapon
    from any melee category"* off it. A chair in either of those is a
    thing no card says. `row()` is the door that sees both. `#1621`.
    """
    return _by_ref(f"category = '{IMPROVISED_CATEGORY}'")


def _by_ref(where: str) -> dict[str, Printed]:
    """`weapon` rows matching `where`, as `Printed`, keyed by ref.

    One mapper for both readers above. It was inlined in `printed()` while
    the improvised profiles were a hand-written dict; with both coming off
    the same table a second copy of this would be a second place for a
    column to be read wrongly.
    """
    from combat_engine.db import game

    out: dict[str, Printed] = {}
    try:
        rows = list(game().execute(f"SELECT * FROM weapon WHERE {where}"))
    except Exception:            # no database yet; the readers still answer
        return out
    for row in rows:
        span = (
            (row["range_short"], row["range_long"])
            if row["range_short"]
            else None
        )
        out[row["ref"]] = Printed(
            ref=row["ref"],
            # The printed word a card can name this weapon by. The ref used
            # to be this string and three sites un-slugged it to ask; see
            # `Weapon.slug`. #339.
            slug=row["slug"] or "",
            category=row["category"],
            hands=row["hands"] or "",
            damage=row["damage"],
            proficiency=row["proficiency"],
            reach=row["reach"],
            group=row["grp"],
            melee=bool(row["melee"]),
            # A weapon filed under two printed groups keeps the first as its
            # `group` and carries the rest as properties, which is where
            # `chargen._fits_base` already looks: a khopesh is an axe that a
            # heavy-blade item may still be laid on. `hands` joins them
            # because ten content sites gate on "two-handed" as a property.
            properties=frozenset(
                [*json.loads(row["properties"] or "[]"), row["hands"]]
            ),
            ranged=span if not row["melee"] else None,
            thrown=span if row["melee"] else None,
        )
    return out


def melee(*categories: str) -> tuple[str, ...]:
    """The refs of every printed melee weapon in those categories, sorted.

    For a card that names a **set** of weapons rather than one -- *"a
    different weapon from any melee category (simple, military, or
    superior)"* -- so the row offers `c.choose` a list it did not invent.

    Sorted, because two characters offered the same choice must see the
    same order; the same reason `_wild_talents` and `_arcane_rows` sort.

    With no categories it is every melee weapon, which is what those three
    words come to: the table carries exactly `simple`, `military` and
    `superior` and nothing else.
    """
    want = {c.lower() for c in categories}
    return tuple(
        ref
        for ref, row in sorted(printed().items())
        if row.melee
        if not want or row.category.lower() in want
    )
