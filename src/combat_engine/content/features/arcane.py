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
    DEFENCES,
    FREE,
    NO_TARGET,
    PERSONAL,
    Cast,
    DamageType,
    Keyword,
    Trigger,
    Usage,
    When,
    World,
    power,
)
from combat_engine.engine.dsl import get
from combat_engine.engine.events import (
    AttackRolled,
    DamageRolled,
    PowerResolved,
)
from combat_engine.engine.query import feats_of

#: The feature's own ref. Named because `f3237` has to recognise it in an
#: event stream from another file, and a bare string there is a second
#: place for the number to be wrong.
DEFILING = "p16699"


def arcane_daily(ref: str) -> bool:
    """*"An arcane daily attack power"*, as a test on a declared row.

    Public because `f3237` asks the same question from
    `feats/general_q.py` -- its clause pays out when one of these is used
    **without** the feature, so the two rows have to agree on what counts.
    A second copy of the three tests there is how they stop agreeing.
    """
    return _arcane_daily(ref)


#: The two usages `f3190` opens the feature up to, which the printed card
#: names and the base clause excludes.
_OPENED_USAGES = (Usage.AT_WILL, Usage.ENCOUNTER)


def _opened_by_f3190(world: World, me: int, ev: object) -> bool:
    """*"When you spend an action point to use an at-will or an encounter
    arcane attack power, you can use your arcane defiling with that
    power."* -- `f3190`.

    A widening of the trigger rather than a row of its own, which is
    `#550`'s arrangement and `#1652`'s settled shape: the gate has to be
    asked where the trigger runs, and only this predicate runs there.

    **`AttackRolled` carries `action_point` and `DamageRolled` does
    not**, so the widening reaches the attack arm alone. That is not a
    gap to mark: the damage arm is already `dropped=` for want of a verb
    that rerolls one damage roll, so there is nothing for it to open.

    `query.feats_of` rather than `c.feat`, because a `Trigger` predicate
    is handed `(world, me, ev)` and has no `Cast`.
    """
    if "f3190" not in feats_of(world, me):
        return False
    if not getattr(ev, "action_point", False):
        return False
    p = get(getattr(ev, "power", "") or "")
    return bool(
        p is not None
        and Keyword.ARCANE in (p.keywords or ())
        and p.usage in _OPENED_USAGES
        and p.attack is not None
    )


def _f3244_rider(c: Cast, power: str) -> None:
    """*"When you use an arcane daily attack power with your arcane
    defiling, each enemy you hit with the attack takes a -2 penalty to all
    defenses (save ends)."* -- `f3244`.

    Written here and not in the feat, which is `#550`'s rule for a feat
    naming one power: this body is the only place that knows the feature
    is firing and **which** attack it is firing inside. `#1652`'s comment
    settled that the nesting is the printed *"with that power"* and needs
    no new mechanism.

    **`PowerResolved` and not `Hit`, which is measured rather than
    chosen.** This row's trigger is `AttackRolled`, and it is tempting to
    read that as "before the swing lands" and hang a `Hit` watch here.
    The log says otherwise -- the trigger is answered in a later window:

        PowerUsed      m1105a6   depth 0
        AttackRolled   m1105a6   depth 1
        Hit            m1105a6   depth 1      <- already gone
        PowerUsed      p16699    depth 1      <- this row runs here
        PowerResolved  m1105a6   depth 0

    So a `Hit` watch armed from this body catches nothing, and the first
    draft of this clause did exactly that and reported clean on an audit
    while laying nothing. `PowerResolved` is still ahead, and it is the
    better reader anyway: *"each enemy you hit with the attack"* wants
    **every** result of the use, and `ev.rolls` is the only place that
    carries them together -- the same reason `_unfettered` in
    `powers/sorcerer/souls.py` reads them there.

    That also settles a counting problem. The Special limits this row to
    once per power, so on an area daily it fires on one target's roll --
    and a per-`AttackRolled` reading would penalise that one enemy where
    the card names all of them.

    The four penalties are **one** effect, which is `p10404`'s reasoning
    and not tidiness: *"save ends"* on a line naming all defences is one
    saving throw, where four `c.penalty` calls would be four.
    """
    me = c.me

    def done(ev: PowerResolved) -> None:
        if ev.actor != me or ev.power != power:
            return
        for res in ev.rolls:
            if not getattr(res, "hit", False) or not res.target:
                continue
            with c.credit("f3244"):
                # Every defence on ONE hold, so one saving throw
                # governs the lot. `#1326`: `hold_label=` keeps the
                # effect's own name, which `c.penalty` would otherwise
                # auto-generate per defence.
                # **`until=` and `hold_label=` go on the LAYING call
                # only.** `c.bonus(onto=)` refuses a duration -- the hold
                # already has one -- so passing it on every pass of the
                # loop raises. It survives when the value happens to be
                # the verb's own default, which is worse than raising.
                hold = None
                for d in DEFENCES:
                    if hold is None:
                        hold = c.penalty(
                            d, 2, on=res.target, until=When.SAVE_ENDS,
                            hold_label="f3244 defences-2")
                    else:
                        c.penalty(d, 2, on=res.target, onto=hold)

    c.watch(PowerResolved, done, until=When.EOT, on=me, label="f3244")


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
        if ev.attacker != me:
            return False
        # `f3190` is the second arm, and it opens the gate rather than
        # replacing it -- a holder still defiles its dailies.
        return (_arcane_daily(ev.power)
                or _opened_by_f3190(world, me, ev))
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
    # **`f3244` is laid on either arm of the trigger, and that is the
    # card rather than a convenience.** Its condition is *"when you use
    # an arcane daily attack power with your arcane defiling"* -- the
    # feature having fired with that power -- and says nothing about
    # which roll it answered. Gating it on the attack arm was the first
    # draft and it paid out almost never: measured on a board for
    # `m1105a6`, `c.trigger` is the **`DamageRolled`**, because the
    # damage roll is what reaches this row first on a hit. So the attack
    # arm is the rarer of the two, not the normal case.
    if c.feat("f3244"):
        _f3244_rider(c, ref)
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
