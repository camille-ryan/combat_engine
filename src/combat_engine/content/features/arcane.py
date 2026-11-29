"""The arcane feature a character pays for in its allies' hit points.

One row, `p16699`, and it is the only thing in this tree written from a
page that **is not in the compendium at all**.

`#1618` measured that: 0 `Power` rows carry it, 0 rows in any other table
carry it by name, and the 29 tables that cite it do so as a prerequisite
or a rider -- *"you gain the ... power"* -- which is evidence a mechanic
exists and never evidence of what it does. The one full text in the import
is a creature's triggered action carrying that stat block's own necrotic
damage and square count, so a character's version written off it would
have invented two numbers no page prints.

Camille supplied the page instead, on `#1618`:

> *"I just dropped p16699 in the resources folder as a .txt"*

so the row below is written from the printed card in `resources/`, which
is where this project's rules say a printed table or card comes from, and
`resources/` is git-ignored so the prose stays out of the tree.

## The ref is minted, one past the end of the import

`p16699` is **not in `game.db`** and cannot be: the compendium's highest
`Power` id is 16698, so this is the next number and Camille's choice of it
says exactly that -- the page is real and this snapshot lacks it.

That is an established shape rather than a new one. **46 declared rows
already carry a ref the database has no row for** -- `mba`, `rba`,
`bmba`, `cf:avenger-oath`, `cf:barbarian-aura`, `f2793b` and the
synthetic sub-refs among them. What it costs is what it costs those: the
draw cannot deal the row, because `chargen` deals what the database
holds, so the feature reaches a character only by being granted. Nothing
here grants it yet, and `i694x1` is written to read it rather than to
hand it out.

## What is written and what is not

The card has two triggers and the engine can say one of them exactly:

* **an attack roll** -- `c.reroll_attack(keep="new")` is *"reroll the
  triggering roll but must use the second result"*, verbatim;
* **a damage roll** -- no verb rerolls one particular damage roll and
  keeps the new number. `c.reroll_damage` is *"roll the damage twice and
  use the higher result"*, which is a different and strictly better
  sentence, and `c.reroll_ones` is about faces showing a 1. So that half
  is `dropped=`.

And the damage to allies is dealt as ordinary necrotic. The card says it
*"ignores immunities and cannot be reduced in any way"*, which has no
spelling here -- the same gap `powers/fighter/level_6_b.py`,
`powers/cleric/level_2_b.py` and `powers/barbarian/level_7.py` each record
in prose. Those three carry no marker for it; this one does, because a
named symbol is how the four get found together when somebody builds it.
"""

from __future__ import annotations

from combat_engine.engine import (
    AT_WILL,
    FREE,
    NO_TARGET,
    PERSONAL,
    Cast,
    DamageType,
    Keyword,
    Trigger,
    Usage,
    World,
    power,
)
from combat_engine.engine.dsl import get
from combat_engine.engine.events import AttackRolled, DamageRolled


# *"as part of an arcane daily attack power"* is three tests and not one:
# the keyword, the usage, and that it is an **attack** power. A daily
# arcane utility is not one.
def _arcane_daily(ref: str) -> bool:
    # **`p.keywords` and not `dsl.keywords_of`.** That reader takes
    # `(world, actor, p)` and answers what the keywords are *for this
    # caster*, which is a different question and raised here -- the first
    # audit of this row went red on `keywords_of() missing 2 required
    # positional arguments`. What the card asks is what the power is
    # printed as, which is the declared tuple.
    p = get(ref)
    return bool(
        p is not None
        and Keyword.ARCANE in (p.keywords or ())
        and p.usage is Usage.DAILY
        and p.attack is not None
    )


def _defiling_moment(world: World, me: int, ev: object) -> bool:
    """*"You make an attack roll or a damage roll as part of an arcane
    daily attack power."*

    Two events, so `Trigger(events=...)` rather than two rows. The power
    is named differently on each, which is the only reason this is not one
    line: `AttackRolled` carries `power`, and a damage roll carries its
    row in `detail` -- measured, a basic attack's `DamageRolled.detail` is
    `'mba'`.
    """
    if isinstance(ev, AttackRolled):
        return ev.attacker == me and _arcane_daily(ev.power)
    return (getattr(ev, "source", None) == me
            and _arcane_daily(getattr(ev, "detail", "") or ""))


@power(
    "p16699",
    level=1,
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.NECROTIC],
    trigger="you make an attack roll or a damage roll as part of an arcane"
            " daily attack power",
    on=Trigger(AttackRolled, _defiling_moment, "an arcane daily's roll",
               events=(DamageRolled,)),
    dropped=(
        'c.reroll_damage(keep="new", ev=)',
        "c.damage(unreducible=)",
    ),
)
def p16699(c: Cast) -> None:
    """Reroll an arcane daily's roll, and every ally nearby pays for it.

    *"Effect: You can reroll the triggering roll but must use the second
    result. In addition, each ally (willing or unwilling) within 20
    squares of you takes necrotic damage equal to half his or her healing
    surge value."*

    **`c.may` on the reroll and not on the damage**, because the card
    offers the reroll (*"you can"*) and states the cost flatly. Taking the
    reroll is what the clause is; a character who declines it pays
    nothing, which is why the damage sits inside the branch.

    **The allies are not consulted** -- *"willing or unwilling"* is the
    card going out of its way to say so.

    `c.once_per_board(ref)` is the printed Special: *"once for any arcane
    daily attack power you use"*. Keyed on the **triggering power's** ref
    rather than on the board, so a second daily gets its own use and the
    same daily used twice does not -- and `once_per_board` keys on the
    calling row's ref already, so this adds the only part that varies.

    Two clauses are `dropped=` and both are named in the header. The
    damage-roll half of the trigger fires and finds no verb that rerolls
    one damage roll keeping the new number, so it reaches the reroll and
    does nothing; the allies still pay, which is the half of that sentence
    the engine can say. And the damage is ordinary necrotic, where the
    card says it ignores immunity and cannot be reduced.
    """
    ev = c.trigger
    ref = getattr(ev, "power", "") or getattr(ev, "detail", "") or ""
    if not c.once_per_board(ref):
        return
    if not c.may("reroll it and keep the second result"):
        return
    if isinstance(ev, AttackRolled):
        # **`i694x1`'s clause, written here rather than there.** *"When
        # you use the <arcane feature> power, you gain a +2 item bonus to
        # the rerolled attack roll."* `#550`'s arrangement for a card
        # naming one power: the power is the only place that knows a
        # reroll is happening, and `bonus=` takes the number at the
        # moment the die is thrown. That row is the pointer and carries
        # `implemented_in=`.
        # **Both tests, and `c.feat` is the one `lint.py` reads.** It asks
        # only whether the ref is in `Powers.all`, which is true of an
        # item's property for anyone carrying the item -- so it names the
        # pointer (`#553`'s gate: an `implemented_in=` whose target does
        # not name it is a row reported finished and never fired) and the
        # second test is what the card actually requires, the weapon in
        # hand rather than in the pack.
        oiled = (c.feat("i694x1")
                 and any(w.item == "i694" for w in c.held(on=c.me)))
        if oiled:
            # **Inside `c.credit`, which `drivers.every_held_gate_is_credited`
            # red-flagged on the first run.** Without the block the +2 is
            # the *power's* doing: its label and its `by` both say
            # `p16699`, so `i694x1` reports SILENT while working
            # perfectly. The block is one door all the effect verbs reach
            # and it stacks, so an inner one gives the outer back.
            with c.credit("i694x1"):
                c.reroll_attack(ev=ev, keep="new", bonus=2)
        else:
            c.reroll_attack(ev=ev, keep="new")
    for ally in c.allies():
        if c.distance(ally) > 20:
            continue
        c.damage(c.surge_value(of=ally) // 2,
                 dtype=DamageType.NECROTIC, on=ally, detail=c.ref)
