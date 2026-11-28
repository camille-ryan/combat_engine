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


#: The fourth weapon category, which the compendium has no rows for.
#:
#: **Hand-written, and the reason first given here was wrong.** This said
#: *"they are not items and the compendium holds no row for them"*. The
#: compendium has **four**, and `parity.py` names them: `i3624`, `i3625`,
#: `i3626` and `i3634`, `Category='Weapon'`, `LevelSort=0`, carrying
#: exactly these profiles. They are four of the six `Item` rows
#: `parity.py` reports absent from `game.db` with no recorded reason.
#:
#: So this is the mistake `CLAUDE.md` names -- *"an absence in `game.db`
#: is a claim about ETL, never about the source"* -- made while writing a
#: table to work around it, and `f1843`'s own note had already got it
#: right before I overrode it: *"Four `Item` rows carry these same
#: profiles and ETL drops all four on the level-0 clause."*
#:
#: **The numbers below are unaffected**: they were transcribed from the
#: PDF and the glossary, not inferred from an absence, and the two
#: printings agree on every column a `Weapon` carries.
#:
#: What the correction changes is the *status*: this is an interim table,
#: not a permanent home. The level-0 exclusion that drops those four rows
#: is `#1581`'s remainder, and if they are imported into `weapon` this
#: constant should go rather than become a second source for the same
#: numbers. Until then `chargen` is still the wrong home -- it is a
#: component and the kernel wants these too -- so the `armour.py`/`dc.py`
#: argument for living below every component stands. #1240, #1582, #1581.
#:
#: **Read from both printings, which disagree, and the mechanics agree.**
#: Verified against `resources/` and the compendium rather than quoted
#: from an issue:
#:
#: | | PHB Deluxe p220 | Rules Compendium p272 |
#: |---|---|---|
#: | one-handed | `1d4`, 1-5 lb., group `None` | `1d4`, 5 lb. or less, group `None or unarmed` |
#: | unarmed attack | its own row, `1d4`, group `Unarmed` | folded into the row above |
#: | two-handed | `1d8`, 6-12 lb., group `None` | `1d8`, 6 lb. or more, group `--` |
#: | ranged | `1d4`, 5/10, 1 lb. | `1d4`, 5/10, weight `Varies` |
#:
#: Every column a `Weapon` carries is identical across the two: `n/a`
#: proficiency, `1d4`/`1d8`/`1d4`, no melee range, 5/10 thrown, no group.
#: What the printings differ on is **weight**, which nothing here models,
#: and whether the unarmed line is its own row. So no precedence rule is
#: needed and none is applied -- had one been, the root `CLAUDE.md` rule
#: is that a printed row wins and the place for an override is a named
#: house-rule flag.
#:
#: `proficiency=0` is the printed `n/a`, not a default. `Weapon`'s own
#: default is `2`, so these must say it.
#:
#: **Deliberately NOT in `printed()`**, and that is the load-bearing line
#: here rather than a tidiness choice: `chargen` iterates `printed()` to
#: build everything a character can be dealt, and `melee()` answers *"a
#: different weapon from any melee category"* off it. Folding a chair in
#: would put one in a dealt hand and in that card's list, which no card
#: says. `row()` is the door that sees both.
IMPROVISED: dict[str, Printed] = {
    "w:improvised-one-handed": Printed(
        ref="w:improvised-one-handed",
        slug="improvised-one-handed",
        category="improvised",
        hands="one-handed",
        damage="1d4",
        proficiency=0,
        reach=1,
        group="",
        properties=frozenset({"one-handed"}),
        melee=True,
        ranged=None,
        thrown=None,
    ),
    "w:improvised-two-handed": Printed(
        ref="w:improvised-two-handed",
        slug="improvised-two-handed",
        category="improvised",
        hands="two-handed",
        damage="1d8",
        proficiency=0,
        reach=1,
        group="",
        properties=frozenset({"two-handed"}),
        melee=True,
        ranged=None,
        thrown=None,
    ),
    # The improvised *ranged* profile, on the same page as the melee pair
    # in both printings. Worth saying it is here, because `#1240` quoted
    # the melee table off PHB p220 and concluded "the two `Any*` rows are
    # not [in game.db]" -- there are three, and the third is on the same
    # page it read. A table quoted in an issue is evidence a table exists.
    "w:improvised-ranged": Printed(
        ref="w:improvised-ranged",
        slug="improvised-ranged",
        category="improvised",
        hands="one-handed",
        damage="1d4",
        proficiency=0,
        reach=1,
        group="",
        properties=frozenset({"one-handed"}),
        melee=False,
        ranged=(5, 10),
        thrown=None,
    ),
    # Printed as its own row in the PHB and folded into the one-handed row
    # by the Rules Compendium. Kept separate, because the engine needs the
    # distinction the PHB draws: this is the only improvised profile in the
    # `unarmed` group, and `f1843` prints *"not including unarmed
    # attacks"*, so a row that excludes it has to be able to name it.
    #
    # **Not the same thing as the three `grp='unarmed'` rows in
    # `game.db`.** `#1240` said the unarmed improvised row "**is** in
    # `game.db` -- one row"; there are three (`w3635`, `w3678`, `w3724`),
    # they are `+2`/`+3` proficiency weapons a character **buys**, and
    # `Weapon.unarmed`'s own docstring already draws that line. None of
    # them is this `n/a` profile.
    "w:improvised-unarmed": Printed(
        ref="w:improvised-unarmed",
        slug="improvised-unarmed",
        category="improvised",
        hands="one-handed",
        damage="1d4",
        proficiency=0,
        reach=1,
        group="unarmed",
        properties=frozenset({"one-handed"}),
        melee=True,
        ranged=None,
        thrown=None,
    ),
}


def row(ref: str) -> Printed | None:
    """One printed weapon profile by ref, improvised ones included.

    **The door that sees both tables**, where `printed()` deliberately
    sees only the dealt one. Every reader asking *"what does the page say
    about this ref"* wants this; the readers that enumerate what a
    character may be **given** want `printed()` and must keep wanting it.

    `components.weapon_from_printed` is the caller that matters: it is the
    one mapper from a column set to a `Weapon`, so routing it through here
    is what lets `c.as_weapon(base="w:improvised-two-handed")` put a chair
    in a hand without a chair entering any draw.
    """
    got = printed().get(ref)
    return got if got is not None else IMPROVISED.get(ref)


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
    from combat_engine.db import game

    out: dict[str, Printed] = {}
    try:
        rows = list(game().execute("SELECT * FROM weapon"))
    except Exception:            # no database yet; the constants still work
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
