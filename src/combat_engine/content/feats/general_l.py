"""General feats, the twelfth batch: action-point riders, one setting
condition's family (`m6393a2`), and a long tail of weapon and posture feats.

Four shapes account for most of this file.

**The action-point rider.** Six rows here pay out when *an ally* spends a
point. `ActionPointSpent` names its subject `actor`, so `by_me` is false
on it forever -- it reads `attacker` then `source` -- and every one of
these predicates is written out by hand.

**The `f651` tail.** Eighteen rows share one gate and every one of
them ends "If you have `f651`, ...". The ETL gives that feat a ref now,
so `c.feat("f651")` is an ordinary question and the clause is *written*
rather than dropped -- `spec.feat_ref()` has left this file entirely. A
feat cannot be taken mid-fight, so the question is asked once while the
row arms and the number it settles is baked into the modifier. Several
of the same rows also deal "fire and necrotic damage", which is one blow
of two types -- `c.flat(dtypes=)` and `c.ongoing(dtypes=)` say that.

**Weapon groups are a carried column and this paragraph used to deny it.**
It said hammer, pick and polearm "are printed groups this engine does not
carry, so a row gated on one of them can only be marked". The `weapon`
table answers 18 distinct groups, hammer (5 entries), pick (4) and polearm
(4) among them, and `chargen.HAMMER`, `chargen.PICK`, `chargen.POLEARM` and
`chargen.WHIP` are all dealt. `f2596`, `f2597` and `f2609` are written
rather than marked because of it.

**But group membership is not one column**, which is the trap worth
carrying here instead. A weapon printed in two groups keeps the first in
`Weapon.group` and the second among `Weapon.properties`: measured, **8**
weapons are polearms and only **4** of them answer `group == "polearm"`.
The other four -- `chargen.POLEARM` itself is one of them -- answer
`"polearm" in properties`. So ask `c.wielding("polearm")`, which tests
group, category and properties over every weapon held; a bare
`group ==` comparison is a gate that is half dead and audits green.

**A printed Trigger keeps a row out of the action menu** -- `_powers`
refuses anything carrying one -- so the rows here whose printed benefit
has no per-encounter limit are `AT_WILL` rather than `ENCOUNTER`. An
encounter budget on "whenever you hit" would spend the whole feat on the
first blow of the fight.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.content.items.alchemical import ALCHEMICAL, of_category
from combat_engine.engine import (
    AC,
    AREA_OR_CLOSE,
    AT_WILL,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    NO_TARGET,
    PERSONAL,
    REF,
    SELF,
    WILL,
    YOU_AND_EACH_ALLY,
    Ability,
    ActionPointSpent,
    ActionType,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    ConditionApplied,
    ConditionEnded,
    DamageRolled,
    DamageType,
    Dropped,
    Forced,
    ForcedMove,
    Gear,
    Healed,
    Hit,
    InitiativeRolled,
    Keyword,
    Miss,
    Moved,
    MoveEnd,
    OpportunityWindow,
    Relation,
    SavingThrow,
    Size,
    SkillPowers,
    Swap,
    TotalDefence,
    Trigger,
    Usage,
    When,
    Window,
    about_me,
    after_forced_reroll,
    after_reroll_by,
    get,
    hits_me,
    power,
    query,
)
from combat_engine.engine.components import Health
from combat_engine.engine.events import (
    PowerResolved,
    PowerUsed,
    RowStored,
    SecondWind,
)
from combat_engine.engine.query import (
    alive,
    allies,
    distance_between,
    team,
)

from ._picked import group_for, swung_from, through_chosen

#: The trait the five cards below are about. It hands over a 1st-level
#: at-will borrowed from another class, and **which one is recorded**:
#: `c.borrow_row` stores the pick under the trait's own ref, so
#: `c.stored_row(of=BORROWED)` is the answer those cards need. `""` for a
#: character who took the other leg of the trait's printed fork, where the
#: trait itself stands down. #914.
BORROWED = "rt:r6-t3"
#: The three racial powers of `r44`, which the page offers as a choice.
R44 = ("p7441", "p7442", "p7443")
#: Which weapons a character may pick up is settled when it is built.
PROFICIENCY = ("chargen.proficiency()",)
#: Total defence is not an action this engine has.
#: Was `("c.total_defence()",)`. The action exists and announces itself as
#: `TotalDefence` now, so the three rows that carried this say their sentence.
_HUNKER = "you take the total defence action"
#: Trading one power for another out of a named pool, which is settled when
#: the character is built. `chargen.BUILDS` was the marker before this one
#: and was wrong: that dict exists, and what it holds is the ability fork a
#: class takes, not a swap.
#:
#: **One row keeps this now, where four did.** The swap itself is built:
#: `chargen.power_swap` removes the lowest qualifying row deterministically
#: and, for `Swap.pool == "class"`, draws the incoming card from the class
#: list at the same level and usage, scores it with `ratings.score`, and puts
#: the outgoing one back when nothing is drawable. Four rows elsewhere use it
#: today. So `pool=` names the gap only for the row whose **pool** is the
#: thing missing; the three multiclass rows below are blocked a layer under
#: that and carry `MULTICLASS` instead.
#: **Three symbols, because `f2580` has three needs and the old single
#: `chargen.power_swap(pool=)` named one of them.** Its own note already
#: enumerated all three; the marker did not, so `blocked.py` priced the row
#: at a parameter and `todo.py` would have reported it ready the day a
#: selector landed with two thirds of the work untouched.
#:
#: * `chargen.power_swap(select=)` -- the pool is a **per-character**
#:   filter, not a fourth `pool` string: the printed gate is *"a skill
#:   power for which you meet the prerequisites"*, which `chargen.meets`
#:   answers per character against the trained set. A pool *name* cannot
#:   express that, which is the note's own conclusion.
#: * `chargen.Swap.asymmetric` -- `power_swap` filters both halves through
#:   one `trade.utility`, the identical expression on the outgoing pool and
#:   the incoming offer. This card takes an **attack** power out and brings
#:   a **utility** in, and all 134 skill powers have `attack is None`, so
#:   no single value is right for both ends.
#: * `Powers.granted_by` -- *"your bonus at-will attack power"* is one
#:   specific card, not the lowest qualifying one, and `Powers.known` keeps
#:   no record of **which row granted** each power. Its own symbol so
#:   `blocked.py --group` prices it, which reports it at **1 row**.
#:
#:   **Not shared with `f1120`, and the note above says it is.** That claim
#:   was taken from this row's docstring -- *"the same fact
#:   `feats/bard_b.f1120` waits on"* -- and checked against `blocked.py
#:   --group`, which answers one row. `f1120`'s marker is
#:   `chargen.paragon_multiclass`, and its own note records that
#:   feat-granted provenance already **exists**: a multiclassed fighter
#:   holding `f2698` carries `option:f2698:p13780` on `Build.choices`. So
#:   the provenance question was answered on the routes that have an
#:   option record, and what this row needs is the half with none -- a
#:   bonus at-will arriving through the class's own loadout, which writes
#:   no `option:` key.
#: **TWO of the three arrived and the row is still blocked, which is why
#: this is one symbol now and not three.** `#1614` step one landed:
#:
#: * `chargen.Swap.asymmetric` is `Swap.incoming_utility`, built and read
#:   by `power_swap`'s incoming filter -- the asymmetric half is done;
#: * `Powers.granted_by` exists, `Cast.grant_row` is its one writer, and
#:   84 content files reach it. `todo.py` went RED on exactly that, which
#:   is the gate working.
#:
#: **And neither helps this row**, which is the measurement that matters:
#: a dealt psion, ardent and battlemind all carry an EMPTY `granted_by`.
#: Their bonus at-will comes from the class's own `ATTACK_GAINS` table and
#: is never *granted* at all -- so a `select=` reader would match nothing
#: for exactly the three classes this card is about.
#:
#: So the one thing left is a selector **and** a provenance for it to
#: read, and the second is where the work is: moving that gain onto the
#: class feature moves every psionic hand and owes a `replay` re-record.
#: One symbol, because `blocked.py --group` should price this at one piece
#: of work rather than three, and `drivers.grant_provenance` pins the
#: emptiness so nobody reads `granted_by` landing as this being ready.
SWAP = ("chargen.power_swap(select=)",)
#: Which class a character multiclassed into, which nothing records.
#: `Character` has no field for it, so `power_swap`'s pool draw -- which
#: resolves `"class"` as `getattr(row, "cls", "") == cls`, *this* character's
#: class -- has nothing to point a second value at. The symbol is the one
#: `feats/bard_b.f1120` already waits on rather than a synonym, because the
#: four rows are one missing fact and `blocked.py --group` should say so.
#: **The fact has landed; what is left is the "augmentable" test.**
#: `Character.multiclass` records the class (`#1161`) and
#: `Swap.pool == "multiclass"` draws from it, so the pool half of these
#: three cards is built. What is not sayable is which at-will attack
#: powers are *augmentable*: measured over the declared corpus, **78**
#: are and only **20** say so in `augments=` -- the other 58 call
#: `powers/augment.augment` inside the body, where no header filter can
#: see it.
#:
#: A derivation is available and is the obvious next step rather than a
#: new field: `chargen._does_more_than_damage` already walks an `ast`
#: for `c.<verb>` calls (`#1093`), and "does this body call `augment`"
#: is the same walk one name over. Not built here, because it decides
#: what 78 rows are and wants its own measurement.
MULTICLASS = ("dsl.augmentable",)
#: The other feat this card asks about, by ref. Asked once at arming:
#: nobody takes a feat in the middle of a fight.
PLAGUE_FEAT = "f651"

DIVINE = [Keyword.DIVINE]

_BIG = (Size.LARGE, Size.HUGE, Size.GARGANTUAN)
_CLOSE = ("melee", "close_burst", "close_blast")
#: The four the transfer card names.
_TRANSFERABLE = (
    Condition.DAZED,
    Condition.IMMOBILIZED,
    Condition.STUNNED,
    Condition.SLOWED,
)


# -- small shared questions -------------------------------------------------


def _used(ref: str):  # noqa: ANN202
    """`PowerUsed` names its subject `actor`, which `by_me` never reads."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


def _used_any(*refs: str):  # noqa: ANN202
    """"A <race> racial power", where the race prints more than one."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power in refs

    return when


def _finished(ref: str):  # noqa: ANN202
    """`PowerResolved`, for a row that must read what the use *left behind*.

    `dsl.use` emits `PowerUsed` **above** the body -- its own comment says
    so, and `powers/cleric/second_card.py` is declared here for the same
    reason -- so a feat reaching for the effect another row laid finds
    nothing in the `_used` window. This is the one after.
    """

    def when(world, me: int, ev: PowerResolved) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


def _reach_kind(ref: str) -> str:
    p = get(ref)
    return p.reach.kind if p is not None and p.reach is not None else ""


def _melee(ref: str) -> bool:
    return _reach_kind(ref) == "melee"


def _melee_or_close(ref: str) -> bool:
    return _reach_kind(ref) in _CLOSE


def _keyword(ref: str, word: Keyword) -> bool:
    p = get(ref)
    return p is not None and word in p.keywords


def _gear(c: Cast) -> Gear | None:
    return c.world.get(c.me, Gear)


def _group_in(c: Cast, *groups: str) -> bool:
    gear = _gear(c)
    return gear is not None and any(w.group in groups for w in gear.held)


def _ref_in(c: Cast, *refs: str) -> bool:
    """A card naming weapons rather than a group. Several here do, and
    the weapon table keys on exactly this ref."""
    gear = _gear(c)
    return gear is not None and any(w.ref in refs for w in gear.held)


def _armour(c: Cast) -> str:
    gear = _gear(c)
    return gear.armour if gear is not None else ""


def _ally_point(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """An ally spends an action point. `ActionPointSpent.actor`, by hand."""
    return ev.actor != me and team(world, ev.actor) == team(world, me)


def _my_mount_rolled(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """An attack roll **my mount** made, which `p1450` does not answer.

    `p1450`'s own trigger is `triggers.by_me`, so it is offered on the
    holder's roll and on nothing else. That is correct for the racial power
    and is why `f2793`'s second clause wanted a trigger of its own rather
    than an edit to somebody else's header.

    `me` is excluded deliberately: `p1450` already answers that roll, and
    admitting it here would offer the same reroll twice for one die.
    """
    who = getattr(ev, "attacker", None)
    if who is None or who == me:
        return False
    return who in world.relations.sources(Relation.RIDDEN_BY, me)


def _my_point(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """`ActionPointSpent.actor`, and `by_me` reads `attacker` then
    `source` -- so it is false on this event as well."""
    return ev.actor == me


def _i_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me


def _i_crit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and ev.critical


def _my_opportunity_hammer(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """`Hit` does not declare `opportunity` -- `resolve.attack` sets it
    afterwards as a plain attribute -- so it is read with `getattr`."""
    gear = world.get(me, Gear)
    return (
        ev.attacker == me
        and getattr(ev, "opportunity", False)
        and gear is not None
        and any(w.group == "hammer" for w in gear.held)
    )


def _i_am_bloodied(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor == me


def _i_dropped(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor == me


def _grants(ref: str, card: str):  # noqa: ANN202
    """The parent half of a feat whose whole benefit is the card beside it."""

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF)
    def parent(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    parent.__name__ = ref
    parent.__doc__ = f"Hands over {card}, which is the whole of the feat."
    return parent


# -- riders on somebody else's action point ---------------------------------


@power("f2543", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally you can see spends an action point to attack",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f2543(c: Cast) -> None:
    """The ally chooses, and the choice costs it something -- so the
    combat advantage is laid only once the ally has actually rolled, and
    against whoever it rolled at. `EOTNT` because the printed duration is
    the *ally's* next turn, and the effect is held on the ally."""
    friend = c.trigger.actor
    if not c.may("take the damage bonus", who=friend):
        return
    c.bonus("damage", 4, on=friend, until=When.EONT, once=True)
    spent = False

    def grant(ev: Any) -> None:
        nonlocal spent
        if spent or ev.attacker != friend:
            return
        spent = True
        c.grants_advantage(on=friend, to=ev.target, until=When.EOTNT)

    c.watch(AttackRolled, grant, on=friend, until=When.EONT)


def _one_hand_free(world, eid: int) -> bool:  # noqa: ANN001
    """One weapon in hand, it is not two-handed, and no shield."""
    gear = world.get(eid, Gear)
    if gear is None:
        return False
    held = gear.in_hand
    return len(held) == 1 and not held[0].two_handed and not gear.shield


def _my_roll_on_my_turn(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """An attack roll of mine, taken during my own turn.

    `by_me` alone would also answer an opportunity attack, which is a
    swing of mine on somebody else's turn -- and the card prints "during
    your turn".
    """
    return ev.attacker == me and world.turn == me


@power("f2544", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       requires=_one_hand_free,
       requires_text="a weapon in one hand and nothing in the other",
       trigger="an attack roll you just made, during your turn",
       on=Trigger(AttackRolled, _my_roll_on_my_turn,
                  "you make an attack roll"))
def f2544(c: Cast) -> None:
    """One free action buying either of two benefits, so the choice is the
    row.

    **The old note was stale.** "A +1 bonus to an attack roll you just
    made" is a number added to a die already down, and `c.boost_roll`
    (#495) is exactly that -- it adds to the triggering roll and re-decides
    the outcome off the untouched natural, where `c.bonus("attack", ...)`
    is read by the *next* swing.

    **It reads `c.trigger`, so the roll has to be declared**, and the card
    prints no trigger -- only a free action during your turn. Declaring the
    attack roll narrows the AC half to the moment after a swing, and that
    costs nothing in play: the AC bonus runs to the start of your next
    turn, so it is worth most taken late in this one. `i3468p1` and
    `m1796a3` are the same card shape -- a free action on "a roll you just
    made" -- written the same way.

    The free-hand requirement is a fact about the board, so it is a
    `requires=` rather than a prerequisite column.
    """
    # The printed order: the roll first, so a headless run exercises the
    # half that was missing rather than the one that always worked.
    if c.choose(["the attack roll", "AC"], f"{c.ref}: which bonus") == "AC":
        c.bonus(AC, 1, on=c.me, until=When.SONT)
    else:
        c.boost_roll(1, kind="attack")


@power("f2545", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF)
def f2545(c: Cast) -> None:
    """Chainmail is `"chain"` here, and the light band is cloth, leather
    and hide -- `chargen.LIGHT`. Two weapons is `Gear.two_weapon`.

    The gear test lives in the gate rather than above the `c.bonus`,
    because dropping a weapon and picking one up are both actions: a
    check made when the free action is taken is a fact about one moment
    being held for a whole turn.
    """
    me = c.me

    def kitted(ctx: dict[str, Any]) -> bool:
        gear = _gear(c)
        return (
            gear is not None
            and gear.two_weapon
            and gear.armour in ("cloth", "leather", "hide", "chain")
            and _melee_or_close(ctx.get("power", ""))
        )

    c.bonus("damage", 1, on=me, until=When.EOT, when=kitted)


@power("f2546", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally you can see spends an action point",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f2546(c: Cast) -> None:
    """A plain "+1 bonus", so untyped, and held on the ally so `EOTNT`
    reads as the ally's next turn."""
    friend = c.trigger.actor
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 1, on=friend, until=When.EOTNT)


@power("f2547", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally you can see spends an action point to attack",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f2547(c: Cast) -> None:
    """Hit *or* miss, so both halves are armed and the first of the
    ally's attacks to land settles which one pays. The damage bonus is
    `once`, and a `Hit` closes the miss half rather than leaving it to
    catch some later swing."""
    friend = c.trigger.actor
    c.bonus("damage", 3, on=friend, until=When.EONT, once=True)
    settled = False

    def landed(ev: Any) -> None:
        nonlocal settled
        if ev.attacker == friend:
            settled = True

    def missed(ev: Any) -> None:
        nonlocal settled
        if settled or ev.attacker != friend:
            return
        settled = True
        c.temp_hp(3, on=friend)

    c.watch(Hit, landed, on=friend, until=When.EONT)
    c.watch(Miss, missed, on=friend, until=When.EONT)


@power("f2548", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally you can see spends an action point",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f2548(c: Cast) -> None:
    """"Before or after the extra action" -- the point is announced
    before the action is taken, so this is the "before" half, which is
    the one the event can reach."""
    friend = c.trigger.actor
    if c.may("shift 1 square", who=friend):
        c.shift(1, who=friend)


@power("f2570", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you spend an action point to gain an extra action",
       on=Trigger(ActionPointSpent, _my_point, "you spend an action point"))
def f2570(c: Cast) -> None:
    """Second wind for a minor action. `c.grant_action` used to eat
    anything that was not a shift or a stand; `second_wind` is a word it
    reads now and `actions._powers` offers the cheaper line, so the row
    is written rather than marked.

    `AT_WILL` because the card prints no limit of its own -- the limit is
    the action point, and a second one in the same fight should pay out
    again.
    """
    c.grant_action("second_wind", MINOR, on=c.me, until=When.EOT)


# -- the borrowed class features, named in prose ----------------------------


@power("f2542", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2542(c: Cast) -> None:
    """A fighter class feature, and the spec names it by ref now --
    which is what the five rows in `general_d.py` were waiting for as
    well. One `c.grant_row` is the whole benefit."""
    c.grant_row("cf:fighter-weaponmaster-f0", on=c.me, until=When.ENCOUNTER)


@power("f2549", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2549(c: Cast) -> None:
    """The benefit of a rogue class feature for a turn, and the spec
    names it by ref.

    Handed over for the encounter rather than for the turn: the printed
    line is a free action taken once a fight to gain the benefit until
    the end of that turn, and nothing cuts a duration a granted row
    lays. Since the row is spent once either way, the difference is the
    tail of one turn.

    That feature carries a `todo` of its own, so it is refused in play
    until that clears -- the ref still lands in `Powers.known`, which is
    what any later feat's prerequisite reads."""
    c.grant_row("cf:rogue-scoundrel-f1s2", on=c.me, until=When.ENCOUNTER)


@power("f2628", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2628(c: Cast) -> None:
    """A battlemind power with a re-clocked mark, named by ref.

    `uses=1` is load-bearing: the granted row is an **at-will** on its own
    card and the feat gives it once per encounter, so handed over bare it
    would be a minor-action mark every turn for one feat.

    **Written, and the marker was wrong in both halves.** It read
    *"the feat lengthens the mark the granted row lays, and nothing
    stretches a duration another row wrote"*, under
    `dropped=("c.extend_effect()",)`.

    *The direction is the other way.* `p10438` lays
    `c.mark(until=When.ENCOUNTER)` -- its card is "until you use this
    power again or until the end of the encounter" -- and this feat's
    printed clause is "the mark lasts until the end of your next turn".
    That is a **shortening**, so a symbol named for extending could never
    have described it, and a reader taking the note at its word would have
    written the opposite of the card.

    *And nothing was missing.* A live `Effect` is a mutable dataclass and
    its clock is a field: `items/implement_a.i1960p1` moves `EOT` to
    `EONT` exactly this way and `powers/druid/level_6_b.p5052` holds a
    zone a turn longer by the same route. `items/implement_c.i2323x1` is
    the one that is genuinely blocked and its re-diagnosis says why --
    *"finding the effects is not the problem ... `When` has no such
    value"*. `EONT` is a rung that exists, so this row needs no rung and
    no door.

    **`Effects.mark_by` is the find, not a relation walk of our own.** It
    exists for this (`#834`), takes the newest mark rather than the first
    found -- a board that arms traits has one standing before any row runs
    -- and returns the effect, which is the thing that carries the clock.

    **`PowerResolved`, not `PowerUsed`.** `dsl.use` announces the start
    *before* running the body, so on `PowerUsed` the mark this clause is
    about has not been laid yet. The resolved event carries the same
    `targets`, so there is nothing to pair up.

    **`latch` is copied from the rule `Effects.apply` uses rather than set
    to True.** An `EONT` effect laid on its own clock-holder's turn has to
    skip one boundary or the very next `TurnEnd` ends it, and `apply`
    writes `when in (EONT, EOTNT) and world.turn == clock`. Re-clocking by
    hand is the same question asked at a different moment, so it gets the
    same answer rather than a guess: used on somebody else's turn -- an
    immediate action, a readied one -- the mark should die at the end of
    this character's *next* turn without a free turn first.

    Gated on the holder and on the ref, and nothing narrower is needed: a
    multiclass feat for another class is taken by a character who does not
    have the row, and `uses=1` means there is one use of it to re-clock."""
    me = c.me
    c.grant_row("p10438", on=me, until=When.ENCOUNTER, uses=1)

    def re_clock(ev: PowerResolved) -> None:
        if ev.actor != me or ev.power != "p10438":
            return
        for victim in ev.targets:
            held = c.world.effects.mark_by(victim, me)
            if held is None or held.when is When.EONT:
                continue
            held.when = When.EONT
            held.clock = me
            held.latch = c.world.turn == me

    c.watch(PowerResolved, re_clock, until=When.ENCOUNTER, on=me)


@power("f2694", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:ki-focus",))
def f2694(c: Cast) -> None:
    """One of the monk's named powers, chosen at build time, plus a
    proficiency.

    **The choice half is written now and the marker has moved.** It was
    `todo=("chargen.power_choice()",)` and that symbol served five
    different needs across ten claimants -- see `#1112`. This row is the
    only one of the ten whose card names a **finite set**, which is what
    `chargen.BUILD_OPTIONS` holds, so it is the only one that table could
    ever have answered.

    `BUILD_OPTIONS["f2694"]` carries the five flurry refs and
    `_build_options` puts `option:f2694:<ref>` on `Build.choices`, which
    `c.chosen_option` reads back. The grant was already written four lines
    above, exactly as the old docstring said it would be.

    **The ki focus is written, and the marker's premise was true of one
    table and false of the one that answers.** It read *"no implement is
    imported as an arm at all -- `chargen.PRINTED` holds 117 weapons and
    0 implements, and the `weapon` table has no ki-focus group"*. Both
    counts are exact: `PRINTED` is 117 weapons across 18 groups and none
    of them an implement, and the `weapon` table has **0** rows whose
    `grp` is `implement`.

    `chargen.IMPLEMENTS` is the sibling table and holds **all eight**,
    hand-written, each with `group="implement"` -- `w:ki-focus` among
    them. And `chargen.proficiency` already resolves a header ref through
    *both*: `PRINTED.get(want) or IMPLEMENTS.get(want)`, which
    `armour_opened`'s own docstring quotes as the reason it had to be
    split out. So the proficiency this card grants needed one header
    entry and no facility at all. #1547.

    The skill-training clause needs nothing: `_trained_skills` already adds
    what a feat trains, reading the feat's own columns.

    **Re-aimed a third time, and `c.flurry_of_blows()` was never the hold.**
    That verb answers "which flurry does this creature *hold*", and the whole
    point of this card is that it is taken by somebody who holds none -- it is
    how a non-monk acquires one. So the verb arriving changed nothing here, and
    the row sat red against a symbol that had already landed.

    What is missing is the **choice**: the card says "choose one of the monk's
    Flurry of Blows powers" and there are five, which differ. Picking one here
    would be right for a fifth of the characters who take this. Once the choice
    is recorded, `c.grant_row(ref, uses=1)` is the rest of the card and is
    written four lines above this one.

    **The claim this docstring used to end on was wrong**, and it is worth
    keeping because it is what delayed the row: *"eight rows already wait on
    exactly this -- a build-time pick from a named set of rows -- and a
    ninth spelling would split the group for no reason."* Measured against
    all ten cards, **none** of the other nine is a pick from a named set.
    Six want a pick from a **computed pool**, one from the character's own
    hand, one is a rest-crafted resource mis-marked onto the symbol, and
    one is this. So the shared spelling was not grouping a family; it was
    hiding four.
    """
    chose = c.chosen_option("f2694")
    if chose:
        c.grant_row(chose, on=c.me, uses=1, until=When.ENCOUNTER)


@power("f2731", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which at-will power do you learn?",))
def f2731(c: Cast) -> None:
    """A chosen 1st-level at-will of another class, once per encounter.

    The card names a set, not a ref, and `c.borrow_row` reads the set
    off the registry the way `chargen.loadout` does.

    Dropped, and **re-aimed**: the missing half is "and you cannot
    augment it". `dsl.use(augment=)` was the old marker and it has
    arrived, so the augment now exists and is offered -- which is
    precisely what makes the clause say something. What has no verb is
    taking the offer away again for one creature's copy of one row.
    `c.forbid` removes a row whole; nothing removes a form of one."""
    borrowed = c.borrow_row("psion", level=1, uses=1)
    # **"And you cannot augment it."** `c.borrow_row` hands back the ref
    # it chose, which is what makes this one line: the clause is about
    # the row that was borrowed and nothing else this character holds.
    #
    # `c.forbid` is the near miss and would remove the row whole. This
    # removes a FORM of it -- the plain use stays and the augmented ones
    # do not, which is what the card says. #1527.
    if borrowed:
        c.no_augment(borrowed, on=c.me)


@power("f2859", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which at-will power do you learn?",))
def f2859(c: Cast) -> None:
    """A chosen arcane at-will used as an encounter power, rolled with the
    best ability the character has if a second feat is held.

    The set is "any arcane class" rather than one named class, so it is
    gathered by keyword across the registry and handed to `among=`.

    The second sentence is written now, and it needed both halves that were
    missing: `c.feat` asks whether `f651` is held, and `c.rolls_with` reaches
    into the row that was chosen and changes the ability it rolls. "Your
    highest ability" is the largest modifier on the sheet -- half level,
    proficiency and enhancement are common to all six, so the largest
    modifier is the largest bonus.

    `borrow_row` returns the ref it settled on, which is what makes the swap
    nameable: the row is not known until the choice is made.
    """
    from combat_engine.chargen import power_source
    from combat_engine.engine.dsl import REGISTRY

    arcane = [
        ref
        for ref, row in REGISTRY.items()
        if row.level == 1
        and row.usage is Usage.AT_WILL
        and row.attack is not None
        and not row.todo
        and re.fullmatch(r"p\d+", ref) and power_source(row.cls) == "arcane"
    ]
    chosen = c.borrow_row(among=arcane, uses=1)
    if chosen and c.feat("f651"):
        best = max(
            (
                Ability.STR, Ability.CON, Ability.DEX,
                Ability.INT, Ability.WIS, Ability.CHA,
            ),
            key=c.stats.mod,
        )
        with c.credit("f651"):
            c.rolls_with(chosen, best)


@power("f2697", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       swap=Swap(1, Usage.AT_WILL, pool="multiclass",
                 augmentable=True, incoming_augmentable=True,
                 ceiling=True))
def f2697(c: Cast) -> None:
    """Swaps one augmentable at-will for another class's.

    **Three paragraphs of open gaps used to stand here and every one of
    them had been closed.** They said `Character` had no field for the
    class multiclassed into, that `power_swap` filtered augmentability off
    a header and so saw 20 of 78, and that one `trade.usage` could not be
    two values. All three were true when written; the marker they
    justified -- `dsl.Swap.limits_the_incoming_power` -- outlived them,
    and the row sat refused in play with a *"**Written.**"* paragraph
    directly underneath saying so. Deleted rather than left above the
    correction, which is the shape this tree has been caught by before: a
    reader takes the first account and stops.

    Measured, all three descriptors and each in its own direction, since
    one pose cannot serve them -- psionic classes print **no** encounter
    attack powers at all, which is the whole psionic mechanic and is why
    a single class pair silently proved nothing:

        f2697  ardent at-will  -> psion at-will, augmentable both ends
        f2698  fighter encounter -> psion at-will augmentable
        f2732  ardent at-will  -> fighter encounter

    **Written.** `Character.multiclass` records the class (`#1161`),
    `Swap.pool == "multiclass"` draws the incoming card from it, and
    `dsl.augmentable` answers the half no header could -- 78 at-will
    attack rows are augmentable and only 22 declare it, the other 56
    calling `augment` in the body.

    `chargen.power_swap` takes the outgoing card back and records the
    incoming one as `option:<feat>:<power>`; the body grants what it drew,
    which is `features/binder._pick`'s idiom and the same one every pool
    row uses.

    **Which half must be augmentable is per card and the header says so.**
    A single flag would have read as "both" and been wrong on two of the
    three in opposite directions -- silently, since a swap whose halves
    are each individually legal reports nothing. Likewise
    `incoming_usage`: the filter matched one usage on both halves, so an
    encounter-for-at-will trade would have drawn an encounter power in.
    """
    for took in c.chosen_options(c.ref):
        c.grant_row(took, on=c.me, until=When.ENCOUNTER)


@power("f2698", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       swap=Swap(1, Usage.ENCOUNTER, pool="multiclass",
                 incoming_usage=Usage.AT_WILL,
                 incoming_augmentable=True, ceiling=True,
                 points=1))
def f2698(c: Cast) -> None:
    """Trades an encounter attack power for an augmentable at-will, and
    hands out points by level band.

    **Both halves are written now.** `Swap.points=1` is the gain and
    the amount is a band of the **incoming** at-will's level -- *"level
    1-10, 2 power points; level 11-20, 4; and level 21-30, 6"*.

    A **sign** on the descriptor rather than an amount, because the
    at-will is a different side of the trade on this card and on
    `f2732`: `chargen.power_swap` knows which side is `AT_WILL` and is
    the one place that can price it, so a literal amount here would be a
    second copy of the band table.

    `spawn` adds the delta to `PowerPoints` and to its **maximum**: the
    card says the character *gains* points, not that it starts one day
    with extra, so a rest refills to the larger number.

    What used to stand here described `Swap` filtering both halves through
    one `trade.usage` -- *"one field, both sides"* -- and this card takes
    an **encounter** power out and brings an **at-will** in, so no single
    value was right. `incoming_usage` and `incoming_augmentable` are those
    second fields and `power_swap` tests them, measured on this row's own
    descriptor: a fighter's encounter attack out, a psion's augmentable
    at-will in. Deleted rather than left standing above the correction.

    **The pose is the part worth keeping.** The outgoing half has to come
    from a class that *has* encounter attacks, because psionic classes
    print **none** -- that is the psionic mechanic, points augmenting
    at-wills instead -- so a probe that paired two psionic classes found
    no outgoing candidate and proved nothing about the filter.

    Still owed: the points. The bands are printed, so no number here is
    derived, but `PowerPoints` is granted at build time and
    `power_swap` returns refs with nowhere to put them --
    `chargen.power_points_for_swap()`, which `f2732` shares.

    **Written.** `Character.multiclass` records the class (`#1161`),
    `Swap.pool == "multiclass"` draws the incoming card from it, and
    `dsl.augmentable` answers the half no header could -- 78 at-will
    attack rows are augmentable and only 22 declare it, the other 56
    calling `augment` in the body.

    `chargen.power_swap` takes the outgoing card back and records the
    incoming one as `option:<feat>:<power>`; the body grants what it drew,
    which is `features/binder._pick`'s idiom and the same one every pool
    row uses.

    **Which half must be augmentable is per card and the header says so.**
    A single flag would have read as "both" and been wrong on two of the
    three in opposite directions -- silently, since a swap whose halves
    are each individually legal reports nothing. Likewise
    `incoming_usage`: the filter matched one usage on both halves, so an
    encounter-for-at-will trade would have drawn an encounter power in.
    """
    for took in c.chosen_options(c.ref):
        c.grant_row(took, on=c.me, until=When.ENCOUNTER)


@power("f2732", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       swap=Swap(1, Usage.AT_WILL, pool="multiclass",
                 incoming_usage=Usage.ENCOUNTER,
                 augmentable=True, ceiling=True,
                 points=-1))
def f2732(c: Cast) -> None:
    """The same trade as `f2698` in the other direction, and it spends
    points rather than granting them.

    Both halves are written now, `points=-1` being the loss: the same
    printed band table as `f2698` read off the **outgoing** at-will,
    which is why the descriptor carries a sign and not an amount.
    `spawn` floors the pool at zero, so a class with no points of its
    own cannot end up owing them. A paragraph here used to say both of `f2697`'s extra gaps
    applied at once -- augmentability off a header, and one `trade.usage`
    for two halves -- and both are fields now. Measured on this row's own
    descriptor, in its own direction: an ardent's augmentable at-will out,
    a fighter's encounter attack in.

    **Written.** `Character.multiclass` records the class (`#1161`),
    `Swap.pool == "multiclass"` draws the incoming card from it, and
    `dsl.augmentable` answers the half no header could -- 78 at-will
    attack rows are augmentable and only 22 declare it, the other 56
    calling `augment` in the body.

    `chargen.power_swap` takes the outgoing card back and records the
    incoming one as `option:<feat>:<power>`; the body grants what it drew,
    which is `features/binder._pick`'s idiom and the same one every pool
    row uses.

    **Which half must be augmentable is per card and the header says so.**
    A single flag would have read as "both" and been wrong on two of the
    three in opposite directions -- silently, since a swap whose halves
    are each individually legal reports nothing. Likewise
    `incoming_usage`: the filter matched one usage on both halves, so an
    encounter-for-at-will trade would have drawn an encounter power in.
    """
    for took in c.chosen_options(c.ref):
        c.grant_row(took, on=c.me, until=When.ENCOUNTER)


@power("f2580", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, todo=SWAP)
def f2580(c: Cast) -> None:
    """Swaps the bonus at-will for a skill power.

    **The marker carried `chargen.power_swap(pool=)` alone and this note
    already listed three needs, which is the mismatch worth fixing.** The
    sentence that stood here said *"this one keeps
    `chargen.power_swap(pool=)`, and it is the only one of the four that
    should"* -- true about which of the four rows owns a *pool* problem,
    and wrong as a statement of what this row waits on. `SWAP` carries all
    three symbols now; see its note.

    The pool half is still real and is the first of the three: it is not a
    class the character is not, it is the skill-power list, and
    `Swap.pool` is a single string with no value for it.

    **Half of the old reason has gone, which is why the docstring is
    longer rather than shorter.** The pool used to be real and empty -- 134
    imported rows, none declared, none drawable. All 134 are declared now
    and the utility draw selects them against the trained set, so there is
    something to draw. What is left is three things, and none of them is in
    this file:

    *The pool value itself.* **Not the prerequisite test, which this used
    to name and which exists.** The printed gate is "a skill power for
    which you meet the prerequisites", and `chargen.meets` answers a
    `{"skill": ...}` atom against the trained set -- so the pool is
    `power.prereq`: 76 powers gated on a skill, all 76 declared, and a
    level-4 rogue trained in two of them meets 8 once the level floor is
    applied. What is true of the old note is the narrower half: a pool
    *name* cannot express a per-character filter, so this wants a
    selector rather than a fourth `pool` string. #1558.

    *An asymmetric trade.* `power_swap` filters both halves through one
    `trade.utility`: `(row.attack is None) is trade.utility` on the
    outgoing pool and the identical expression on the incoming offer. This
    card takes an **attack** power out and brings a **utility** in -- all
    134 skill powers have `attack is None`, measured -- so no single value
    is right, exactly as `f2698`'s usage field is not.

    *Which power goes.* "Your bonus at-will attack power" is one specific
    card, not the lowest qualifying one, and how a row got into
    `Powers.known` is a provenance that component does not keep -- the same
    fact `feats/bard_b.f1120` waits on.

    The retraining clause is not a gap: `chargen.retrain` exists and
    changing one feat is what it does."""


@power("f2618", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       skill_powers=SkillPowers(extra=1))
def f2618(c: Cast) -> None:
    """*"You gain a skill power of your level or lower from a skill in
    which you are trained."*

    **A header field and an empty body**, which is `swap=`'s shape and
    for its reason: the whole effect is settled when the character is
    built, so a body would have nothing to do on a board.
    `chargen.loadout` is the one reader -- it already widens the utility
    pool with the skill powers a character's training opens (`#1162`),
    and `extra=1` buys one more slot out of that pool.

    **Drawn from the pool the character's own training opens**, so a
    character trained in nothing gains nothing: that is the printed
    *"from a skill in which you are trained"* and it falls out of the
    arrangement rather than needing a guard.

    Added to the slot **count** rather than appended to the hand, so the
    same chooser picks it and a duplicate cannot arise.

    The old note is kept below because its measurement is what made this
    writable.

    Grants a utility power drawn from a trained skill. Not a swap and
    not a build fork -- it is a power picked out of a pool, and its own ref
    for that power is this feat, which is an ETL self-reference rather
    than a card.

    **Re-pointed, and half the old reason is gone.** This said the pool is
    one *"the spec does not enumerate"*. It is enumerated now: `#999`
    imported the 134 skill powers, `#1163` declared them, and `#1162`
    taught `chargen.loadout` to select them by `cls` against the trained
    set and filter by level. So the pool exists and is drawable.

    What is left is the **choice**, and it now names
    `chargen.skill_power_choice()` rather than the generic
    `chargen.power_choice()`: `f3548` already waited on that precise
    symbol and widens the eligibility for the very choice this row makes,
    so the two are one family and were in different groups. The generic
    symbol served five different needs across ten claimants -- `#1112`.
    """


# -- the multiclass feats whose power the spec does name --------------------


@power("f2693", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2693(c: Cast) -> None:
    """The power arrives as a ref, so the grant is ordinary. "Once per
    day" is written as once per encounter -- see #72 -- and the row's own
    usage is what says so."""
    c.grant_row("p10273", on=c.me, until=When.ENCOUNTER)


@power("f2695", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which at-will power do you learn?",))
def f2695(c: Cast) -> None:
    """The daily has a ref and is handed over; the "choose one 1st-level
    at-will" half names a set rather than a ref and is `c.borrow_row`.

    **"You do not regain the use of that power when you spend an action
    point" needs nothing, and the marker that asked for a narrowing was
    describing a refresh that does not exist.** `c.action_point` decrements
    the pool, stamps `spent_round` and calls `extra_action`; it hands no
    use back. `c.restore_use` is the only thing in the vocabulary that
    does, and nothing calls it on `ActionPointSpent`. So the printed
    exception is already true of every row on the board and there is
    nothing here to switch off."""
    c.grant_row("p9501", on=c.me, until=When.ENCOUNTER)
    c.borrow_row("seeker", level=1, uses=1)


@power("f2696", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2696(c: Cast) -> None:
    c.grant_row("p11353", on=c.me, until=When.ENCOUNTER)


# -- the channelled pair ----------------------------------------------------


_grants("f2574", "f2574b")


def _burdened_nearby(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """`ConditionApplied` names its subject `target`, so `about_me` --
    which reads `actor` and only `actor` -- is false on it forever."""
    return (
        ev.condition in _TRANSFERABLE
        and team(world, ev.target) == team(world, me)
        and distance_between(world, me, ev.target) <= 5
    )


@power("f2574b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=CloseBurst(5),
       target=NO_TARGET, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="you or an ally within range becomes dazed, immobilized, "
               "stunned or slowed",
       on=Trigger(ConditionApplied, _burdened_nearby, "an ally is held"))
def f2574b(c: Cast) -> None:
    """`c.transfer` moves the live hold intact, which is the printed
    line -- the effect keeps its duration and its save. The event does
    not carry the `Effect`, so it is found by the condition it named."""
    victim = c.trigger.target
    want = c.trigger.condition
    eff = next(
        (e for e in c.world.effects.of(victim) if want in e.conditions), None
    )
    if eff is None:
        return
    taker = next(
        (
            who
            for who in (c.me, *c.allies())
            if who != victim and c.distance(to=who) <= 5
        ),
        None,
    )
    if taker is not None:
        c.transfer(eff, to=taker)


_grants("f2575", "f2575b")


@power("f2575b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(5), target=YOU_AND_EACH_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f2575b(c: Cast) -> None:
    """"You and each ally in the burst" -- the caster is added on the
    first target rather than trusted to be one of them."""
    c.ignores_difficult(on=c.target, until=When.EONT)
    if c.first:
        c.ignores_difficult(on=c.me, until=When.EONT)


# -- the r8 aura and the three feats that ride on it ------------------------


@power("f2576", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2576(c: Cast) -> None:
    """The Insight and Perception halves are checks; the card is the
    combat half and it has a ref."""
    c.grant_row("f2576b", on=c.me, until=When.ENCOUNTER)


@power("f2576b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def f2576b(c: Cast) -> None:
    """An aura carrying the penalty rather than a penalty laid on each
    enemy standing there now: the printed line is "while within 5
    squares", and a creature that walks in later is inside it too.
    `c.grants_in` is what hangs a modifier on a zone."""
    me = c.me
    ring = c.aura(5, label=c.ref, on=me, until=When.EONT)
    c.grants_in(ring, "attack", -2, side="enemy", kind="untyped")

    def missed(ev: Any) -> None:
        c.slide(1, on=ev.attacker)

    c.watch(Miss, missed, on=me, until=When.EONT,
            waits=lambda ev: ev.attacker != me and c.distance(to=ev.attacker) <= 5)


@power("f2577", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2577(c: Cast) -> None:
    """Rolling an Insight check twice. Not a fight."""


def _slid_by_the_aura(c: Cast):  # noqa: ANN202
    """`Cast.slide` passes `power=self.ref`, so a slide the card made can
    be told from anybody else's."""

    def when(ev: Any) -> bool:
        return (
            ev.source == c.me
            and ev.how == Forced.SLIDE
            and ev.power == "f2576b"
        )

    return when


@power("f2578", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2578(c: Cast) -> None:
    """A trait rather than a declared trigger, because the row is armed
    once and then answers every slide the card makes."""
    me = c.me
    mine = _slid_by_the_aura(c)

    def slid(ev: Any) -> None:
        if mine(ev):
            c.mark(on=ev.target, until=When.EOTNT)

    c.watch(ForcedMove, slid, on=me, until=When.ENCOUNTER)


@power("f2579", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2579(c: Cast) -> None:
    """Both halves. The old note deferred to `general_b.f629b` and that row
    has since reversed itself, so the later reading is the one that stands:
    `engine/skills.py` reads a bare `skill` key beside `skill:<name>` and
    says so outright -- "a blanket `skill` modifier applies to every check"
    -- which is exactly a bonus the card declines to pin to one skill.

    The printed "or" is a choice made when the bonus is spent and nothing
    carries that, so both one-shots are laid, as `f629b` lays them: a
    character who both attacks and rolls a skill before the end of its next
    turn takes it twice."""
    me = c.me
    mine = _slid_by_the_aura(c)

    def slid(ev: Any) -> None:
        if mine(ev):
            c.bonus("attack", 2, on=me, until=When.EONT, once=True)
            c.bonus("skill", 2, on=me, until=When.EONT, once=True)

    c.watch(ForcedMove, slid, on=me, until=When.ENCOUNTER)


# -- the racial powers named in prose ---------------------------------------


@power("f2460", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2460(c: Cast) -> None:
    """The racial power is `p1767` by ref, so this is a plain damage
    modifier gated on it -- the damage context carries `power`. No type
    word is printed in front of "extra damage", so it is untyped, and a
    standing modifier needs no trigger to lay it."""
    c.bonus(
        "damage", c.str_mod, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx["power"] == "p1767",
    )


@power("f2583", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a r44 racial power",
       on=Trigger(PowerUsed, _used_any(*R44), "you use a r44 racial power"))
def f2583(c: Cast) -> None:
    """"A r44 racial power" is a race and the race's three are declared,
    so the trigger names them. `side="ally"` leaves the caster out,
    which is what "an ally is within 2 squares of you" means."""
    if c.within(2, side="ally"):
        c.temp_hp(3 + max(c.con_mod, c.wis_mod), on=c.me)


@power("f2584", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a r44 racial power",
       on=Trigger(PowerUsed, _used_any(*R44), "you use a r44 racial power"))
def f2584(c: Cast) -> None:
    """Your surge, their hit points: `c.spend_surge` defaults to the
    caster and the healing is the *ally's* surge value, which is what
    "as if he or she had spent a healing surge" prints."""
    down = [
        a for a in c.allies()
        if c.can_see(a) and c.is_(Condition.UNCONSCIOUS, on=a)
    ]
    who = c.choose(down, "which ally")
    if who is not None and c.spend_surge():
        c.heal(c.surge_value(of=who), on=who)


@power("f2600", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f2600(c: Cast) -> None:
    """Three clauses on three refs -- `p7441`, `p7442`, `p7443` -- and all
    three are written now.

    The middle one is an ordinary attack modifier gated on the ref, because
    the attack context carries `power`. The other two lengthen the distance
    *one named row* moves, which is what `c.extend_move` does (#502): a
    `c.teleport` or `c.shift` written here would be a second, separate move
    rather than two more squares on the printed one.

    **This row was briefly re-pointed to `c.extend_move(any_of=)` and that
    was wrong** -- `any_of=` is for a card naming a *class* of rows ("every
    martial encounter power that lets you shift"), and this one names three
    refs outright. Re-reading the card is what caught it.
    """
    c.bonus(
        "attack", 2, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx["power"] == "p7442",
    )
    c.extend_move("p7441", 2)
    c.extend_move("p7443", 2)


@power("f2617", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you drop to 0 hit points or fewer",
       on=Trigger(Dropped, _i_dropped, "you drop"))
def f2617(c: Cast) -> None:
    """The r44 racial powers are `p7441`, `p7442` and `p7443` now, so
    `c.restore_use` has something to name and the half that used to be
    the whole marker is written.

    "Once per day" is this row's own `ENCOUNTER` budget -- see #72 --
    and a card that prints a limit is what lets a triggered row carry
    one.

    **The marker is gone and its premise was false.** It said *"the aspect
    of nature is still a race choice nothing records"*. The choice **is**
    recorded: `RACES["r44"].one_of` holds all three powers and
    `RaceLine.granted(pick)` deals exactly **one** of them into the
    character's rows, so which aspect was chosen is readable as the row
    the character holds -- which is how `f602` reads its own
    manifestation, unmarked.

    And this body never needed to know. It restores any **spent** row in
    the family; the two the character does not hold can never be spent, so
    the loop is correct whichever aspect was dealt. The marker was pure
    residue: `dropped=` on a row with nothing dropped.

    Found by its premise rather than its name -- name-matching the six
    rows carrying this symbol returns six, and asking which commit
    falsified each note returns four. #1112.
    """
    spent = set(c.expended())
    for ref in R44:
        if ref in spent:
            c.restore_use(ref)


@power("f2842", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p377",
       on=Trigger(PowerResolved, _finished("p377"), "you use that racial power"))
def f2842(c: Cast) -> None:
    """Bolts a sustain standard onto `p377`, which the prerequisite names
    by ref.

    **The old note's premise was wrong about where a sustain lives.** It
    said `sustain=` is a header field of the row that lays the hold. It is
    not: the header only seeds `Effect.sustain_cost`, a field on the
    *effect*, and `actions._sustaining` offers the sustain to the effect's
    source for any live one carrying a cost, whichever row set it. So
    reaching into `p377`'s hold and giving it a cost is the whole sustain
    clause, and `c.on_sustain` then has somewhere to hang the price.

    **`PowerResolved`, not `PowerUsed`, and that is the load-bearing
    line.** `dsl.use` announces `PowerUsed` *above* the body -- its own
    comment says the event "is right for 'when you use a power' and wrong
    for anything reading a consequence" -- so a `_used("p377")` trigger
    runs before `p377` has laid anything and finds no hold at all. `f719`
    gets away with `_used` because it only arms watchers there and asks
    `_under(c, "p377")` later; this row reads the effect in its own body,
    so it needs the window after. `powers/cleric/second_card.py` is
    declared on the same event for the same reason.

    **"Until you attack" is re-armed here rather than left to `p377`.**
    That power's own `_until_you_attack` watcher is `until=When.EONT`, so
    it is gone by the second turn boundary -- which is exactly where a
    sustained hold starts living. Without this watch the clause would stop
    binding the moment sustaining began to matter.

    `AT_WILL`, not `ENCOUNTER`: a declared trigger spends its usage when it
    fires, and the card prints no limit of its own. The limit is `p377`'s
    single encounter use, and `f2617`-style restores can hand that back.
    `f719` is declared on the same power and reads the same way.
    """
    me = c.me
    # `c.invisible` labels `"p377 unseen"` and passes `by=self.ref`, so the
    # laying row is asked by `by` rather than by parsing the label.
    # `getattr`, because `by` is attached to the `Effect` at runtime
    # (`durations.py:524`) rather than declared as a field -- the same shape
    # as `Hit.result`. It reads correctly (`eff.by == "p377"` on a real
    # board) and `ty` cannot see it, so the defensive spelling is the
    # honest one rather than a blessed diagnostic.
    hold = next((eff for eff in c.world.effects.of(me)
                 if getattr(eff, "by", None) == "p377"), None)
    if hold is None:
        return
    hold.when = When.SUSTAIN
    hold.sustain_cost = ActionType.STANDARD
    # `sustained` is left alone: `effects.apply` set it to the round the hold
    # was laid, which is what makes the first turn boundary free and the next
    # one the one that charges -- the printed "until the end of your next
    # turn" with nothing sustained.
    price = 2 if c.feat(PLAGUE_FEAT) else 5

    def charge() -> None:
        # A `def` rather than a lambda: `c.flat` returns the damage dealt
        # and `on_sustain` wants `Callable[[], None]`, so the lambda was
        # the right behaviour with the wrong type.
        c.flat(price, on=me)

    c.on_sustain(hold, charge)

    def stop(ev: Any) -> None:
        if ev.attacker == me:
            c.end_effect(hold, why=f"{c.ref}: you attacked")

    c.watch(AttackRolled, stop, until=When.ENCOUNTER, on=me, once=True)


def _borrowed(c: Cast, lay: Callable[[str], None]) -> None:
    """Hand `lay` the row `rt:r6-t3` chose, whenever that becomes known.

    **Arming order, and it is the reason this is a function rather than
    one line in five bodies.** All five cards below read the pick as they
    arm, and `turns.arm_traits` walks the creature's rows in its own order:
    on the audit board for `f2871` the feat arms *before* the trait, so
    the pick is `""` and every one of the five took its early return
    through all 48 attempts. Reading the store at arming time is correct
    only for the half of the orders where the trait went first, and nothing
    says which this build has.

    So: lay now if the pick is already recorded, and otherwise wait for
    the write. `c.store_row` announces `RowStored`, which `c.borrow_row`
    reaches at the end of its own arming -- so the watch is armed in the
    first order and the event has already passed in the second. `once=`
    spends the hold on the arrangement it lays, and a trait arms once a
    fight, so there is nothing for a second firing to do.

    `lay` is never called at all for a character on the other leg of the
    trait's printed fork: the trait stands down there, borrows nothing and
    stores nothing, and so do these five cards.
    """
    pick = c.stored_row(of=BORROWED)
    if pick:
        lay(pick)
        return
    me = c.me

    def stored(ev: RowStored) -> None:
        if ev.actor == me and ev.holder == BORROWED and ev.row:
            lay(ev.row)

    c.watch(RowStored, stored, until=When.ENCOUNTER, on=me, label=c.ref,
            once=True)


@power("f2871", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2871(c: Cast) -> None:
    """Swaps which ability the `rt:r6-t3` power attacks with.

    **Written, and the hold that was here is spent.** The old note had
    `c.rolls_with` as existing and the *ref* as the blocker: the trait
    picks a 1st-level at-will from another class and nothing said which.
    #914 made that printed fork real, so the trait borrows, and
    `c.borrow_row` records the pick -- `c.stored_row(of=BORROWED)`.

    `c.rolls_with` carries both halves of "attack rolls and damage rolls"
    in one call: `Attack.ability_for` reads the swap before the header, and
    `Cast.attack_mod` -- which is the modifier a weapon power's damage line
    adds -- resolves through the same method rather than off the header.

    Three abilities and no way to read which was taken, so `c.choose`.
    The decline arm is not `optional=`: the card makes you pick one of the
    three, and `c.choose` returns `None` only for an empty list.

    The Special line is multiclass bookkeeping -- which class this counts
    as for a later feat -- which is `chargen.meets` and not a thing that
    happens in a fight."""

    def swap(pick: str) -> None:
        ability = c.choose([Ability.CON, Ability.WIS, Ability.CHA])
        if ability is not None:
            c.rolls_with(pick, ability, on=c.me, until=When.ENCOUNTER)

    _borrowed(c, swap)


@power("f2873", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2873(c: Cast) -> None:
    """A mark on hitting with the `rt:r6-t3` power.

    Written for the reason `f2871` is: the pick is recorded now and
    `c.stored_row` reads it.

    A watch rather than a declared `on=`, because the row the trigger is
    about is not knowable at import -- a predicate would have to reach
    `Powers.stored` off `(world, me, ev)` to find out, and the ref is
    settled once per fight rather than once per event.

    `c.mark` defaults its marker to the caster, which is what "you can mark
    the target" says, and `When.EONT` is the printed duration."""
    me = c.me

    def arm(pick: str) -> None:
        def marks(ev: Hit) -> None:
            if ev.attacker == me and ev.power == pick:
                c.mark(on=ev.target, until=When.EONT)

        c.watch(Hit, marks, until=When.ENCOUNTER, on=me, label=c.ref)

    _borrowed(c, arm)


@power("f2875", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2875(c: Cast) -> None:
    """Offers that borrowed power where a melee basic attack is granted.

    `c.as_basic` files the stand-in under the window that hands the swing
    out, and the card names two of them, so two calls. `dsl.basic_options`
    is what reads them back, at the moment of the swing rather than now.

    **The printed "once per encounter" is already enforced, upstream, and
    that is measured rather than assumed.** The trait borrows with
    `uses=1`, so `c.grant_row`'s counter forbids the ref the moment it is
    used at all -- however it was used. On a board for this feat: one use
    puts the ref in `Powers.forbidden` and `Powers.spent_out` and `usable`
    refuses it afterwards. So there is at most one swing of it per fight
    and the substitution cannot be taken twice.

    Said out loud because it is a *borrowed* limit. If the same card ever
    reached a character holding the row freely -- its own class's at-will,
    say -- this row would be more generous than print, and the cap would
    have to be written here. Nothing can write it today: a swing taken in
    place of a granted basic is not distinguishable afterwards, since
    `use(opportunity=True)` puts the flag on the `Cast` and on no event --
    `triggers.by_opportunity` reads `ev.opportunity`, which no event in
    `events.py` carries.

    "Against a single target" is not enforced either. The borrowed set is
    every 1st-level at-will of another class, which includes close and
    area shapes, and there is no reshape to one creature here."""

    def offer(pick: str) -> None:
        for window in ("charge", "opportunity"):
            c.as_basic(pick, window=window, on=c.me, until=When.ENCOUNTER)

    _borrowed(c, offer)


@power("f2877", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2877(c: Cast) -> None:
    """Radiant damage from that borrowed power, once a fight.

    **Both halves exist now.** `c.deals(ref=)` names one row, and the row
    it has to name is recorded -- the two sentences the old note was
    waiting on. `ref=` also stands `through=` aside, which matters here:
    the borrowed card may carry neither `WEAPON` nor `IMPLEMENT`, and a
    retype scoped to one of those would have skipped it silently.

    `PowerUsed` is announced *above* the body, so a retype laid in this
    handler is standing before the blow is rolled -- the same ordering
    `f2842` depends on -- and `PowerResolved` is what takes it off again.

    **Not `c.deals(once=True)`, and that was the first version.** That
    flag is spent by the blow it recolours, and the printed limit is on
    the *use*: the borrowed set includes close and area at-wills, so a
    use can roll damage more than once. Measured on this board -- the
    pick hits three creatures, and with `once=` the first came out
    radiant and the other two came out in the card's own type. One use,
    one colour, which is the whole sentence.

    The latch is what carries "once per encounter" over a declined offer:
    `c.may` is a printed *can*, and a no should leave the card unspent
    rather than burn it."""
    me = c.me
    taken: list[int] = []

    def arm(pick: str) -> None:
        def recolour(ev: PowerUsed) -> None:
            if taken or ev.actor != me or ev.power != pick:
                return
            if not c.may("deal radiant damage instead"):
                return
            taken.append(1)
            hold = c.deals(DamageType.RADIANT, ref=pick, until=When.ENCOUNTER)
            if hold is None:
                return

            def done(end: PowerResolved) -> None:
                if end.actor == me and end.power == pick:
                    c.end_effect(hold, on=me, why=f"{c.ref}: the use is over")

            c.watch(PowerResolved, done, until=When.ENCOUNTER, on=me,
                    label=c.ref, once=True)

        c.watch(PowerUsed, recolour, until=When.ENCOUNTER, on=me, label=c.ref)

    _borrowed(c, arm)


@power("f2879", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2879(c: Cast) -> None:
    """Extra healing for a turn after hitting with the `rt:r6-t3` power.

    `Healed` is a `Decision` with a mutable `amount`, so the top-up is
    read in `Window.BEFORE` -- the seam `f1404` already uses for the same
    sentence on a different trigger. `c.healed_by` is what "one of your
    healing powers" is asked with; it refuses an unnamed heal, so a surge
    nobody asked for and a rest do not pay this out.

    "Any creature", so the window is not narrowed to allies and not to the
    caster -- only `ev.source` is, which is the "**your** healing powers"
    half.

    `once=True` on the outer watch is the printed "at least one target":
    the first hit of the use arms the window, and a second target of the
    same blow must not arm a second one, which would pay 6. Arming an
    effect is what `watch(once=)` counts as having done something, so the
    hold is spent there and then.

    It also means a later fresh window is never armed -- correct here for
    the reason `f2875` gives: the borrowed row has one use per fight, so
    there is no second hit with it to re-arm from."""
    me = c.me

    def topped(ev: Healed) -> None:
        if (ev.source == me and ev.amount > 0
                and c.healed_by(ev, keyword=Keyword.HEALING)):
            ev.amount += 3

    def arm(pick: str) -> None:
        def landed(ev: Hit) -> None:
            if ev.attacker == me and ev.power == pick:
                c.watch(Healed, topped, until=When.EONT, on=me, label=c.ref,
                        window=Window.BEFORE)

        c.watch(Hit, landed, until=When.ENCOUNTER, on=me, label=c.ref,
                once=True)

    _borrowed(c, arm)


@power("f2753", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="p1452 makes an enemy reroll its attack and the reroll misses",
       on=Trigger(Miss, after_forced_reroll("p1452"),
                  "the attack you forced to be rerolled missed"))
def f2753(c: Cast) -> None:
    """That enemy takes -2 to attack rolls until the end of your next turn.

    A penalty on the enemy's own rolls, so it is laid on the enemy and needs
    no gate -- which is what separates it from `f216`, whose -2 applies only
    to the one forced roll and so has to be a gated modifier on a creature
    that is not the feat holder. #496.
    """
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    # No `kind=`: `c.penalty` refuses one outright, because a penalty has no
    # type in 4e and what stops two from stacking is coming from the same
    # row -- which the label already is.
    c.penalty("attack", 2, on=foe, until=When.EONT)


@power("f2846", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="p1452 makes an enemy reroll its attack",
       on=(
           Trigger(Miss, after_forced_reroll("p1452"),
                   "the forced reroll missed"),
           Trigger(Hit, after_forced_reroll("p1452"),
                   "the forced reroll hit"),
       ))
def f2846(c: Cast) -> None:
    """Fire and necrotic damage to the attacker, and it cannot see you.

    **Both outcomes are declared and they pay out differently**, which is
    what the second printed sentence is for: a miss always pays, and a hit
    pays only with `f651` taken. Declaring only `Miss` would have dropped
    half the card for anyone who has that feat, and declaring only the
    damage would have paid the blinding on a hit as well -- the card does
    not.
    """
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    landed = isinstance(c.trigger, Hit)
    if landed:
        # The hit half pays only with `f651`, so the blow it lays is that
        # feat's doing; the miss half below is this row's own either way.
        if not c.feat("f651"):
            return
        with c.credit("f651"):
            c.flat(c.level, dtypes=(DamageType.FIRE, DamageType.NECROTIC),
                   on=foe)
        return
    c.flat(c.level, dtypes=(DamageType.FIRE, DamageType.NECROTIC), on=foe)
    c.hide(from_=foe, until=When.EONT)


@power("f2849", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an attack p1450 made you roll again hits",
       on=Trigger(Hit, after_reroll_by("p1450"),
                  "the attack you rerolled hit", at_once=True),
       )
def f2849(c: Cast) -> None:
    """Two of the three clauses are written and the cover one is not.

    **The retype was never the gap the old note claimed.**
    `DamageRolled.dtypes` is writable for exactly this, and "in addition to
    its normal damage types" is the printed wording of what it says --
    `(*ev.types(), ...)` rather than a replacement. What was genuinely
    missing was a *moment*: `reroll_by` lives only in the attack context
    (`cast.reroll_attack` builds it to re-sum the roll) and never reaches
    the damage one, so a gated modifier could not see the reroll. The
    settled `Hit` can: `after_reroll_by` reads `AttackResult.rerolled_by`,
    and a `Hit` is announced before the body that rolled it deals its
    damage. So the row declares that outcome and arms the retype for the
    blow about to land. #496 is what made this sayable.

    **Gated on the triggering power's ref, not just on the target**, which
    is what keeps the `f651` burst below out of it: that is `c.flat` from
    this row and would otherwise be the first `DamageRolled` the listener
    saw, spending itself on damage that is already both types.

    Spent by the blow it recolours, so an ongoing tick or a second rider
    from the same power later in the turn is left alone -- the card speaks
    about the attack's damage.

    **The cover clause is written, in `p1450`, and the note that stood
    here was wrong about where cover lives.** It said cover *"is read
    inside `defence()` with `resolve`'s own context"* and that the target
    defence *"was settled at the first roll"*. Neither is so: cover is a
    term in `resolve.situational_attack`, waived by `query.cover_waived`,
    and both read the **attack** context. So the obvious `when=` gate on
    `reroll_by` was the right shape all along.

    What was really missing was narrower. `Cast.reroll_attack` re-summed
    `Mods["attack"]` with `reroll` set and left every ctx-sensitive
    *situational* term at its first-roll value -- so a reroll-gated
    waiver was laid, correct, and consulted by nothing. It takes the
    difference over the whole of `situational_attack` now, which is a
    superset of what it did and one rule rather than a partial copy.

    The clause itself is in `p1450`'s body and not here, which is the
    same wrinkle `f980` already put there: the sentence is about the
    reroll, and `p1450` is what rerolls. This row declares
    `on=Trigger(Hit, after_reroll_by("p1450"))`, so its body runs after
    the reroll is scored -- too late to waive anything, and a
    trigger-declared row's standing modifiers are never laid at all.
    """
    me = c.me
    foe = getattr(c.trigger, "target", None)
    blow = getattr(c.trigger, "power", "")
    if foe is None:
        return
    spent = False

    def also(ev: DamageRolled) -> None:
        nonlocal spent
        if spent or ev.source != me or ev.target != foe or ev.detail != blow:
            return
        spent = True
        ev.dtypes = (*ev.types(), DamageType.FIRE, DamageType.NECROTIC)

    c.watch(DamageRolled, also, until=When.EOT, on=me,
            window=Window.BEFORE, label=c.ref)
    if not c.feat("f651"):
        return
    # "The target of that roll and each creature adjacent to it" -- no side
    # is printed, so an ally standing next to the victim takes it too, and
    # `c.within` centred on the victim already includes the victim.
    with c.credit("f651"):
        for who in c.within(1, of=foe):
            c.flat(1 + c.level // 2,
                   dtypes=(DamageType.FIRE, DamageType.NECROTIC), on=who)


# -- the racial powers that are refs, so the rider is ordinary --------------


@power("f2603", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p11052",
       on=Trigger(PowerUsed, _used("p11052"), "you use that racial power"))
def f2603(c: Cast) -> None:
    """`p11052` is a ref in the prerequisite, so the rider is an ordinary
    trigger rather than the prose gap the rest of this family has."""
    c.save(on=c.me)


@power("f2631", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p11052",
       on=Trigger(PowerUsed, _used("p11052"), "you use that racial power"))
def f2631(c: Cast) -> None:
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, on=c.me, until=When.EONT)


@power("f2851", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p1449",
       on=Trigger(PowerUsed, _used("p1449"), "you use that racial power"))
def f2851(c: Cast) -> None:
    """"Before or after" -- `PowerUsed` is announced above the body, so
    this is the before half, and it is the half the event can reach.

    The second clause is a separate "one creature adjacent to you", so
    the adjacency is asked again after the slide: the creature just
    pushed a square may no longer be one of them."""
    who = next((x for x in c.within(1) if x != c.me), None)
    if who is not None:
        c.slide(1, on=who)
    if c.feat(PLAGUE_FEAT):
        other = next((x for x in c.within(1) if x != c.me), None)
        if other is not None:
            c.teleport(2, who=other)


@power("f2854", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p6189",
       on=Trigger(PowerUsed, _used("p6189"), "you use that racial power"))
def f2854(c: Cast) -> None:
    """Both rings now: `p6189` is `NO_TARGET` and reads the enemy it is
    about off the `Hit` it answered, so the second ring is measured from
    there. Neither you nor that enemy is caught.

    With `f651` it is 5 points of one blow that is fire *and* necrotic,
    which `c.flat(dtypes=)` says as one part rather than as two -- a
    creature resisting only fire still takes all of it."""
    hit = getattr(c.trigger, "trigger", None)
    foe = getattr(hit, "target", None)
    near = set(c.within(1))
    if foe is not None:
        near |= set(c.within(1, of=foe))
    worse = c.feat(PLAGUE_FEAT)
    types = (
        (DamageType.FIRE, DamageType.NECROTIC) if worse else (DamageType.FIRE,)
    )
    for who in sorted(near - {c.me, foe}):
        c.flat(5 if worse else 2, dtypes=types, on=who)


@power("f2841", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p2484",
       on=Trigger(PowerUsed, _used("p2484"), "you use that racial power"))
def f2841(c: Cast) -> None:
    """"While under the effect of `p2484`" is answered by *when that row
    was used* rather than by asking after its effect. The worry was that
    `c.shift_as` would outlive the hold it rides on; it cannot, because
    every modifier `p2484` lays runs `until=When.ENCOUNTER` and nothing
    ends one early. The card's window and the rest of the fight are the
    same window, so `c.under_effect(ref)` is not what this row wanted.

    The `f651` clause pays on each shift, which is `Moved` carrying
    `kind_` -- not a field of the event, so it is read with `getattr`.
    """
    me = c.me
    c.shift_as(ActionType.MOVE, 2, on=me, until=When.ENCOUNTER)
    if not c.feat(PLAGUE_FEAT):
        return

    def shifted(ev: Any) -> None:
        # Inside the callback, not around `c.watch`: the stack is read when
        # the effect is laid, which is when this fires rather than now.
        if ev.actor == me and getattr(ev, "kind_", "") == "shift":
            with c.credit("f651"):
                c.bonus(
                    "damage", 2, on=me, until=When.EOYT, dtype=DamageType.FIRE
                )

    c.watch(Moved, shifted, on=me, until=When.ENCOUNTER)


@power("f2843", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=PERSONAL,
       target=NO_TARGET,
       trigger="you are subjected to a dazing or stunning effect",
       on=Trigger(
           ConditionApplied,
           lambda w, me, ev: (
               ev.target == me
               and ev.condition in (Condition.DAZED, Condition.STUNNED)
           ),
           "you are dazed or stunned",
       ))
def f2843(c: Cast) -> None:
    """The cost plays now, and with it the clause that hangs off it.

    `c.expend_row(ref)` spends a use without running the row, which is
    exactly the printed price. The ref used to come through as
    `x_m4421a6` -- a stat block's ability that shares the name, so
    `expend_row` would have returned False in every fight and the save
    would never have been reached -- and it is `p6186` now.

    The `f651` clause is gated on the same expenditure rather than on the
    trigger, because the card prices it that way: "when you expend it in
    this manner"."""
    if not c.expend_row("p6186"):
        return
    c.save(on=c.me)
    if c.feat("f651", on=c.me):
        for foe in c.enemies():
            if c.adjacent(to=foe):
                c.flat(5, dtype=DamageType.FIRE, on=foe)


@power("f2847", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2847(c: Cast) -> None:
    """"In addition to the damage type it already deals" is one blow of
    two types, which is `DamageRolled.dtypes` -- the creature has to
    resist both to shrug off any of it. The bloodied half is unchanged.

    The `f651` clause is a rider on the hit rather than on the roll, so
    it is a second watcher: a `Hit` names the creature, a `DamageRolled`
    names the blow."""
    me = c.me

    def rot(ev: DamageRolled) -> None:
        if ev.source == me and ev.detail == "p1448":
            ev.dtypes = (*ev.types(), DamageType.NECROTIC)

    c.watch(DamageRolled, rot, until=When.ENCOUNTER, on=me,
            window=Window.BEFORE, label=c.ref)
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") == "p1448" and c.bloodied(on=me),
    )
    if not c.feat(PLAGUE_FEAT):
        return

    def burn(ev: Any) -> None:
        if ev.attacker == me and ev.power == "p1448":
            with c.credit("f651"):
                c.ongoing(5, DamageType.NECROTIC, on=ev.target)

    c.watch(Hit, burn, on=me, until=When.ENCOUNTER)


@power("f2848", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f2848(c: Cast) -> None:
    """The payout half is written, and `Healed.regeneration` was the wrong
    name for its hold. `c.regeneration` ticks through `c.heal`, which puts
    the *granting row's* ref on the event, and `p2483` heals in no other
    way -- so `c.healed_by(ev, ref="p2483")` is exactly "hit points you
    regained from this regeneration".

    Still dropped: raising the amount. `c.regeneration` sets a number and
    takes no additive form, so the base 2 is what pays out.

    The `f651` clause is asked once at arming -- nobody takes a feat
    mid-fight -- and it softens the blow to allies only, which is why the
    minion filter is on the other leg: the card puts "nonminion" on the
    general sentence and not on the ally exception."""
    me = c.me
    softened = c.feat(PLAGUE_FEAT, on=me)
    mine = set(allies(c.world, me))

    # The raise, which was the dropped half. **The absolute total, not the
    # printed delta**: `c.amount_for`'s rule is that the largest wins, so a
    # +1 on a printed 2 is written as 3 -- the same way the aid grants say
    # "a +3 bonus, rather than the normal +2". `p2483` reads the amount now
    # rather than handing out a bare 2, which is what makes this consultable
    # at all; a `change_amount` on a mechanic whose body hard-codes its
    # number is `c.change_amount`'s own commonest bug.
    #
    # Heroic only. The card also says 2 at 11th level and 3 at 21st, which
    # is paragon and epic and defers wholesale with the rest of the tier.
    c.change_amount("p2483", 3, on=me, until=When.ENCOUNTER)

    def regained(ev: Any) -> None:
        if ev.target != me or ev.amount <= 0:
            return
        if not c.healed_by(ev, ref="p2483"):
            return
        for who in c.within(1, of=me):
            if who == me or not c.adjacent(to=who):
                continue
            if softened and who in mine:
                c.flat(1, dtype=DamageType.NECROTIC, on=who)
            elif not c.is_minion(on=who):
                c.flat(ev.amount, dtype=DamageType.NECROTIC, on=who)

    c.watch(Healed, regained, on=me, until=When.ENCOUNTER)


@power("f2855", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2855(c: Cast) -> None:
    """"Becomes cold and necrotic" is an override of the whole type, not
    an addition, so the pair replaces what `p8278` rolled rather than
    joining it. The +2 is gated on the same ref.

    The `f651` clause is concealment *from one creature*, which is
    `c.conceal(when=)` reading the attacker off the attack context --
    not a blanket one, which would hide the character from the room."""
    me = c.me
    worse = c.feat(PLAGUE_FEAT)

    def chill(ev: DamageRolled) -> None:
        if ev.source != me or ev.detail != "p8278":
            return
        ev.dtypes = (DamageType.COLD, DamageType.NECROTIC)
        if worse:
            hurt = ev.target
            with c.credit("f651"):
                c.conceal(
                    on=me, until=When.EONT,
                    when=lambda ctx: ctx.get("attacker") == hurt,
                )

    c.watch(DamageRolled, chill, until=When.ENCOUNTER, on=me,
            window=Window.BEFORE, label=c.ref)
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") == "p8278",
    )


@power("f2857", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit an enemy with p1831",
       on=Trigger(
           Hit,
           lambda w, me, ev: ev.attacker == me and ev.power == "p1831",
           "you hit with that racial power",
       ))
def f2857(c: Cast) -> None:
    """"Each time an attack hits that enemy" -- anybody's attack, so the
    watch is on every `Hit` and the filter is the victim.

    The `f651` clause is concealment held the other way round from
    f2855: one creature is the *attacker* it applies against, and
    everybody else carries it. So it is one `c.conceal(when=)` each,
    gated on that enemy swinging."""
    me = c.me
    victim = c.trigger.target

    def bitten(ev: Any) -> None:
        if ev.target == victim:
            c.flat(2, dtype=DamageType.FIRE, on=victim)

    c.watch(Hit, bitten, on=me, until=When.EONT)
    if not c.feat(PLAGUE_FEAT):
        return
    with c.credit("f651"):
        for who in (me, *c.allies(), *c.enemies()):
            if who != victim:
                c.conceal(
                    on=who, until=When.EONT,
                    when=lambda ctx: ctx.get("attacker") == victim,
                )


# -- the winter chain -------------------------------------------------------


@power("f2702", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2702(c: Cast) -> None:
    """The gate of the chain: the card, plus resist cold. Both halves are
    printed on the parent, so it is not a bare `_grants`."""
    c.grant_row("f2702b", on=c.me, until=When.ENCOUNTER)
    c.resist(5 + c.level // 2, DamageType.COLD, on=c.me, until=When.ENCOUNTER)


@power("f2702b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_REACTION, reach=PERSONAL, target=SELF,
       keywords=[Keyword.TELEPORTATION],
       trigger="an enemy damages you with an attack",
       on=Trigger(Hit, hits_me, "an enemy hits you"))
def f2702b(c: Cast) -> None:
    """Declared on the hit rather than on the damage: `DamageApplied`
    does not say whether an attack caused it, and a hit that rolls no
    damage is not a case this card has to tell apart.

    The teleport goes through `c.instead_of` so that `f2699` can trade it
    away without costing the concealment printed beside it. The
    distance is still read rather than written in, so `f2703` can
    lengthen it. #502, #739."""
    c.instead_of("teleport", lambda: c.teleport(c.squares_for(c.ref, 3)))
    c.conceal(on=c.me, until=When.SONT)


def _f2699_chill(using: Cast) -> None:
    """Cold damage to the triggering enemy in place of `f2702b`'s teleport.

    `using` is `f2702b`'s own `Cast`, handed over by `c.instead_of`, so
    `using.trigger` is the `Hit` that offered it and `attacker` is the
    enemy the card means. The feat's own `c.target` went stale the moment
    it finished arming, which is why the clause is written against the
    using row.

    5, then 10 at 11th and 15 at 21st, off the *using* row's caster --
    `f2005`'s ladder reads the same way and for the same reason.
    """
    foe = getattr(using.trigger, "attacker", None)
    if foe is None:
        return
    using.flat(
        5 + 5 * (using.level >= 11) + 5 * (using.level >= 21),
        dtype=DamageType.COLD, on=foe,
    )


@power("f2699", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2699(c: Cast) -> None:
    """Damage to the triggering enemy *instead of* the teleport.

    **The old note was stale on its last claim.** "A clause of another row
    cannot be suppressed" is what `c.pre_empt` was built for (#479): it
    keys on the clause rather than the row, so only the teleport is
    replaced and `f2702b`'s concealment survives -- which is the trap the
    verb exists to close, since granting the damage *and* the teleport
    would be a strictly better feat than the printed one.

    No trigger on the header. Each registration becomes its own entry in
    the action menu, and `Trigger._ask` offers those for a declared-trigger
    row like `f2702b`, so the choice is made where it can be clicked and
    scored rather than by a question halfway through a body. `f2005` is the
    twin. #739.
    """
    c.pre_empt("f2702b", "teleport", _f2699_chill)


@power("f2700", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2700(c: Cast) -> None:
    """`c.ignores_difficult` takes the sort of ground by name, so two
    named sorts are two calls rather than a blanket one."""
    c.ignores_difficult("ice", on=c.me, until=When.ENCOUNTER)
    c.ignores_difficult("snow", on=c.me, until=When.ENCOUNTER)


@power("f2701", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use f2702b",
       on=Trigger(PowerUsed, _used("f2702b"), "you use that power"))
def f2701(c: Cast) -> None:
    """"Lightly obscured" is concealment for whoever is standing in it,
    and concealment is held on the creature rather than on the ground --
    so it is laid on everyone in the two squares' worth of area."""
    for who in (c.me, *c.within(1)):
        c.conceal(on=who, until=When.SONT)


@power("f2703", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2703(c: Cast) -> None:
    """Lengthens the teleport `f2702b` makes, by the better of two modifiers.

    "Your Dexterity modifier **or** your Intelligence modifier" is the
    holder's choice, and so it is the larger of the two -- nobody picks the
    smaller. #502.
    """
    c.extend_move("f2702b", max(c.dex_mod, c.int_mod))


# -- standing bonuses -------------------------------------------------------


@power("f2564", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2564(c: Cast) -> None:
    """A save bonus against fear.

    **The save-modifier context has no `against`.** That is a field of
    the `SavingThrow` *event*; the context carries `actor`, `effect`,
    `label`, `conditions`, `ongoing`, `dtype` and `keywords`. Six rows
    in this file read it and were silently false in every fight.

    Fear is a keyword, so `keywords` is the key -- derived by
    `durations.keywords_of` from the row that laid the effect.
    """
    me = c.me
    c.bonus(
        "save", 5, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: Keyword.FEAR in ctx.get("keywords", ()),
    )
    # `c.initiative`, not `c.bonus("initiative", ...)`: `Initiative.bonus`
    # is summed before the d20 and `Mods` is never consulted, so the
    # modifier would be laid and no roll would read it.
    c.initiative(2, on=me, kind="feat")


@power("f2565", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2565(c: Cast) -> None:
    """The narrowing is written now. `ctx["provoked_reach"]` is the
    **provoking** row's shape in `ctx["reach"]`'s own vocabulary, so "a
    ranged or an area power" is `"ranged"` or one of `AREA_OR_CLOSE`.

    `opportunity` alone was the old gate and it was wider than printed: it
    also paid for the opening your *walking away* gives, which is a move
    and carries no provoking row at all. #880.
    """
    def provoked_by_a_ranged_power(ctx: dict[str, Any]) -> bool:
        if not ctx.get("opportunity"):
            return False
        shape = ctx.get("provoked_reach", "")
        return shape == "ranged" or shape in AREA_OR_CLOSE

    c.bonus(
        AC, 4, on=c.me, until=When.ENCOUNTER,
        when=provoked_by_a_ranged_power,
    )


@power("f2566", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2566(c: Cast) -> None:
    """`c.forces` is the key the shove reads off the creature *doing* the
    pushing, and its gate is handed `how` and `power` -- which is exactly
    "your pushes and slides, with a melee attack".

    **The heavy half is written.** `Gear.shield` is no longer a flag: it is
    0 for none, 1 for light and 2 for heavy, which `chargen._shield_for`
    writes and `query.shield_bonus` reads -- so "heavy" is `shield == 2`
    and `c.wielding("shield")`, which only tests truthiness, was one kind
    too wide. Asked inside the gate rather than once at arming, because a
    shield can be put down mid-fight.
    """
    me = c.me

    def shoving(ctx: dict[str, Any]) -> bool:
        gear = c.world.get(me, Gear)
        return (
            gear is not None
            and gear.shield == 2
            and ctx.get("how") in ("push", "slide")
            and _melee(ctx.get("power", ""))
        )

    c.forces(1, on=me, until=When.ENCOUNTER, when=shoving)


@power("f2569", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2569(c: Cast) -> None:
    """The +3 step names `f47` by ref now, so `c.feat` asks it and the
    step is written. Asked once while the row arms: a feat is not taken
    in the middle of a fight, and two bonuses of the same kind do not
    add -- so this has to be *one* modifier of the settled size rather
    than a +2 and a gated +1, which would come to +2 forever."""
    me = c.me
    c.bonus(
        "save", 3 if c.feat("f47") else 2,
        on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: c.bloodied(on=me) and any(
            str(x.value) in ("immobilized", "dazed", "stunned", "weakened")
            for x in ctx.get("conditions", ())
        ),
    )


@power("f2586", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2586(c: Cast) -> None:
    """A plain "+2 bonus", so untyped. `c.is_kind` reads the type line."""
    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (t := ctx.get("target")) is not None
        and c.is_kind("aberrant", on=t),
    )


@power("f2594", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2594(c: Cast) -> None:
    c.bonus(
        "save", 4, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: any(
            str(x.value) in ("dazed", "stunned")
            for x in ctx.get("conditions", ())
        ),
    )


@power("f2595", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2595(c: Cast) -> None:
    """Both halves now, and the marker went stale underneath the row
    rather than being wrong when it was written.

    It said *"there is no penalty for shooting a prone target in this
    engine -- `resolve` never asks -- so ignoring one has nothing to
    ignore"*, and that was true of `resolve`. `#1198` put the printed
    bullet in `conditions.RULES` instead: prone carries
    `ranged_defences`, and `query.defence` adds it off the attack context
    when the attack is ranged and the shooter is **not** adjacent. So the
    penalty exists, and it is charged on the target's defences rather
    than on anybody's attack roll.

    **Waived as a bonus on my own roll, because `Mods` is per creature.**
    `query.defence` reads the *target's* modifiers, so nothing laid on the
    shooter can reach that number and nothing laid on the shooter's
    enemies would stay right as the board changes. `+N` on the attack is
    the same arithmetic against the same context -- `situational_attack`
    sums `"attack"` with the very dict `defence` was handed -- and it is
    the shape `c.ignores_long_range` already uses to hand the long-range 2
    back.

    **The amount is read out of the table that charges it**, not written
    here: the card prints no number, so a literal would be this file's
    guess at another module's constant and would go quietly wrong the day
    `#1198`'s number moves. `min` over the four defences because the
    engine adds the entry for whichever defence is being rolled against
    and the context does not carry which -- all four are equal today, so
    it is exact, and if they ever diverge this under-waives rather than
    handing out a bonus the page does not print.

    **The gate is the engine's own three tests and not a looser version.**
    `ctx["ranged"]` is `resolve._is_ranged`, which is
    `reach.kind == "ranged"` per character, so it is the printed "your
    ranged attacks" and not an area power; the target has to be prone; and
    the shooter has to be nonadjacent, because an adjacent archer is
    charged nothing and a bonus there would be a feat this card does not
    print.

    `c.waive` is not the door. It switches off part of what a condition
    costs **its holder**, four named fields, and `ranged_defences` is not
    one of them -- nor would it be right here, since waiving it on the
    prone creature would waive it against everybody on the board.

    The damage half is unchanged and keeps its own reading of the range
    line, which asks the printed card rather than the per-character
    reshape: there is no `"ranged"` key in the damage context."""
    from combat_engine.engine.conditions import rules

    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: _reach_kind(ctx.get("power", "")) == "ranged"
        and (t := ctx.get("target")) is not None
        and c.is_(Condition.PRONE, on=t),
    )
    charged = rules(Condition.PRONE).ranged_defences
    waived = min(charged.values(), default=0)
    if not waived:
        return

    def shooting_a_prone_target(ctx: dict[str, Any]) -> bool:
        if not ctx.get("ranged"):
            return False
        victim = ctx.get("target")
        if victim is None or not c.is_(Condition.PRONE, on=victim):
            return False
        return not c.adjacent(victim)

    c.bonus(
        "attack", waived, on=me, until=When.ENCOUNTER, stacks=False,
        when=shooting_a_prone_target,
    )


@power("f2596", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2596(c: Cast) -> None:
    """Both halves. Polearm is a printed group the weapon table carries,
    and `chargen` now deals one, so the clause is asked rather than
    folded into spear -- which would have widened the feat over every
    shortspear in the game."""
    me = c.me

    def staffed(ctx: dict[str, Any]) -> bool:
        gear = _gear(c)
        arm = gear.main if gear is not None else None
        return (
            arm is not None
            and (arm.of_group("staff") or arm.of_group("polearm"))
            and arm.two_handed
        )

    for defence in (AC, REF):
        c.bonus(
            defence, 1, on=me, until=When.ENCOUNTER, kind="shield",
            when=staffed,
        )


@power("f2597", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with an opportunity attack using a hammer",
       on=Trigger(Hit, _my_opportunity_hammer, "you hit on an opportunity"))
def f2597(c: Cast) -> None:
    """Hammer is a printed group the weapon table carries and `chargen`
    now deals. `AT_WILL` because the card prints no limit, and an
    encounter budget on "whenever you hit" would spend the whole feat on
    the first opportunity of the fight."""
    c.push(1, on=c.trigger.target)


@power("f2598", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2598(c: Cast) -> None:
    """Both groups are real ones, so this one needs no marker."""
    me = c.me
    c.bonus(
        "damage", 5, on=me, until=When.ENCOUNTER,
        when=lambda ctx: _group_in(c, "axe", "heavy blade")
        and (t := ctx.get("target")) is not None
        and c.is_(Condition.PRONE, on=t),
    )


@power("f2599", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2599(c: Cast) -> None:
    """A plain "+1 bonus", so untyped. Being bloodied is asked per blow:
    a target that is whole at the top of the round need not be when the
    swing lands."""
    me = c.me
    c.bonus(
        "attack", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (p := get(ctx.get("power", ""))) is not None
        and p.usage is Usage.AT_WILL
        and (t := ctx.get("target")) is not None
        and c.bloodied(on=t),
    )


@power("f2612", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2612(c: Cast) -> None:
    """"Your first turn" is round 1: everybody takes exactly one turn in
    it, so the round number says the same thing the printed line does
    without needing a turn counter of its own."""
    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: c.world.round <= 1 and _melee(ctx.get("power", "")),
    )


@power("f2625", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2625(c: Cast) -> None:
    """A plain "+1 bonus", so untyped, and asked per attack -- allies
    move. `c.feat` is the printed question and it takes this row's own
    ref."""
    me = c.me
    c.bonus(
        AC, 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: any(
            friend != me and c.adjacent(to=friend) and c.feat(c.ref, on=friend)
            for friend in c.allies()
        ),
    )


@power("f2626", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2626(c: Cast) -> None:
    """Cloth is what `chargen` calls both cloth armour and none -- the
    table gives it a bonus of 0 -- so the two printed cases are one."""
    c.bonus(
        AC, 2, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: _armour(c) in ("", "cloth"),
    )


@power("f2721", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2721(c: Cast) -> None:
    c.bonus(
        "damage", 2, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: _keyword(ctx.get("power", ""), Keyword.PSYCHIC),
    )


@power("f2788", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2788(c: Cast) -> None:
    """The same printed benefit as f2721 behind a different race."""
    c.bonus(
        "damage", 2, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: _keyword(ctx.get("power", ""), Keyword.PSYCHIC),
    )


@power("f2727", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2727(c: Cast) -> None:
    """"A +2 racial bonus", which is the word the card prints in front of
    "bonus" and so is the `kind`. The Perception half is a check."""
    c.bonus(
        "save", 2, on=c.me, until=When.ENCOUNTER, kind="racial",
        when=lambda ctx: Keyword.CHARM in ctx.get("keywords", ()),
    )


@power("f2733", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2733(c: Cast) -> None:
    """`chargen.spawn` gives scale and plate a speed of 5 and everything
    else 6, so the printed penalty exists here for scale alone -- chain
    already costs nothing. Handing back the square only where it was
    taken is the printed benefit; a flat +1 would be a speed bonus the
    feat does not grant."""
    me = c.me
    if _armour(c) == "scale":
        c.bonus("speed", 1, on=me, until=When.ENCOUNTER)
    c.bonus(
        AC, 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (a := ctx.get("attacker")) is not None
        and c.size_of(a) in _BIG,
    )


@power("f2767", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2767(c: Cast) -> None:
    """`c.ignore_cover` takes a gate, and `c.cursed` is the printed
    question -- "cursed **by you**", which is what that method asks."""
    c.ignore_cover(
        on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: (t := ctx.get("target")) is not None and c.cursed(t),
    )


@power("f2785", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2785(c: Cast) -> None:
    """Two choices, asked when the feat is taken. For a hero nobody asked: the group
    in hand, and every kind of implement. #2443."""
    me = c.me
    group = group_for(c, "f2785.2")
    c.bonus(
        "attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: (p := get(ctx.get("power", ""))) is not None
        and (
            (
                Keyword.WEAPON in p.keywords
                and swung_from(c, group, ctx)
            )
            or (Keyword.IMPLEMENT in p.keywords and through_chosen(c, "f2785"))
        ),
    )


@power("f2793", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3598", "w3630"))
def f2793(c: Cast) -> None:
    """The mounted damage half, and the grant is header data.
    Spears and shortbows are the spear and bow groups -- the closest
    this engine says it.

    **The second clause is `f2793b`, and the marker this carried was asking
    for the wrong thing.** The old note said the row "needs to aim `p1450`
    at somebody else's attack roll, and `c.reroll_attack` reads the attack
    off `c.trigger` and takes no creature". Both halves are true and
    neither was the blocker: nothing has to aim `p1450` anywhere, because
    `c.use_power` passes `c.trigger` **through** to the borrowed row -- its
    own docstring says so -- so `p1450` rerolls whatever event the *caller*
    is answering. What was missing was a trigger that fires on a mount's
    roll, and a feat may simply declare one.

    `f3041` in `feats/artificer_b.py` is the same operation written two
    files away: it declares the wider trigger itself and spends the racial
    power with `c.use_power("p377")` rather than editing that power's
    header. #625 is about exactly this -- the answer sitting in the tree
    and not propagating.

    Split rather than crowded into one row because **a row holds either a
    printed trigger or standing modifiers, never both**: with a declared
    `on=` the body runs only when the trigger fires, and a bonus laid there
    is never laid. 72 `f<N>`/`f<N>b` pairs in the tree already have this
    shape."""
    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: c.mount() is not None
        and _group_in(c, "spear", "bow"),
    )
    # **And hand the second card over, which nothing did.** `f2793b` was
    # declared, audited green and **unreachable**: `cls=""` means no draw
    # deals it, `Powers.all` is `known` plus the basics with no derivation,
    # and `triggers._answers` offers a creature only what is in that list.
    # So its trigger could never be reached in play.
    #
    # `c.grant_row` from a standing trait is how every other second card
    # arrives -- 212 of the 218 hand-declared ones, measured -- and this
    # parent is already such a trait. `power_swap`'s docstring states the
    # convention from the other side: *"The card arrives with the feat --
    # its body hands it over -- and this is the other half: something goes
    # back."* This feat has no swap; it only ever had the handing over to
    # do, and did not.
    c.grant_row("f2793b", on=me, until=When.ENCOUNTER)


@power("f2793b", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="your mount makes an attack roll",
       on=Trigger(AttackRolled, _my_mount_rolled,
                  "your mount makes an attack roll"))
def f2793b(c: Cast) -> None:
    """Spend `p1450` on the mount's attack roll instead of your own.

    One line, because `c.use_power` does the work and the borrowed row is
    already right: it passes `c.trigger` through, so `p1450` rerolls the
    event *this* row is answering -- the mount's. `spend=True` is the
    default and is the card's "use your `p1450` racial power", which costs
    the use.

    Silent when the power is spent or absent: `c.use_power` answers False
    and `p1450` is an encounter power, so a second mount roll in one fight
    is simply not rerolled. That is the printed limit and not this row's.

    **`AT_WILL`, not `ENCOUNTER`.** A triggered trait declared for the
    encounter is spent by its first firing, and the limit here is
    `p1450`'s own use -- the same correction `lint.py` made to `f807`.
    """
    c.use_power("p1450")


@power("f2794", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3609", "w3633", "w3668"))
def f2794(c: Cast) -> None:
    """Three named weapons rather than a group, and the weapon table
    carries all three by ref -- so the bonus is gated exactly rather
    than on heavy blade, which would hand it to every longsword in the
    game. Heroic tier, so +2.

    **The third weapon is written now and the old note was wrong twice.**
    It said a `Weapon` has one end so `chargen` deals none. `Weapon.hands`
    carries `double` as its own hand count -- `exploits._double_weapon_
    shift_after_first` already reads it, and 22 rows in the table have it --
    and `chargen.proficiency` reads this header's `proficiency=` straight
    out of `PRINTED`, where `w3668` sits like any other arm.

    **Only the primary end is declared.** The table also holds each
    double's off-hand end as a row of its own (`priced=0`), but the engine
    models the weapon as *one* object with `hands="double"`; nothing deals
    a secondary end into `Gear.held`. Naming it here would let
    `chargen.wield_options` price the off-hand half as a separate arm and
    put it in a hand on its own, which is not a thing the page describes.
    """
    c.bonus(
        "damage", 2, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: _ref_in(c, "w3609", "w3633", "w3668"),
    )


@power("f2611", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2611(c: Cast) -> None:
    """Widens a class feature this engine does have -- and it is written
    out rather than borrowed, because `features/strikers.py:prime_shot`
    gates on `ctx["ranged"]` and an area burst is not the ranged branch.
    The two gates are disjoint, so nothing double-counts."""
    me, world = c.me, c.world

    def alone_in_the_burst(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        if foe is None or _reach_kind(ctx.get("power", "")) != "area_burst":
            return False
        mine = distance_between(world, me, foe)
        return all(
            distance_between(world, mate, foe) >= mine
            for mate in allies(world, me)
            if alive(world, mate)
        )

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, when=alone_in_the_burst)


# -- riders on your own blows -----------------------------------------------


@power("f2550", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you are hit by a melee attack or a close attack",
       on=Trigger(
           Hit,
           lambda w, me, ev: ev.target == me and _melee_or_close(ev.power),
           "a melee or close attack hits you",
       ))
def f2550(c: Cast) -> None:
    """Once per encounter, which is the row's own usage rather than
    anything the body counts."""
    c.temp_hp(c.con_mod, on=c.me)


@power("f2567", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you are bloodied for the first time this encounter",
       on=Trigger(Bloodied, _i_am_bloodied, "you become bloodied"))
def f2567(c: Cast) -> None:
    """"The first time" is the encounter budget, not a counter in the
    body. The combat advantage is the cost of taking the swing, so it is
    laid only if the swing happened -- one relation per enemy, which is
    what `c.grants_advantage` names."""
    foe = next((f for f in c.enemies() if c.adjacent(to=f)), None)
    if foe is None or not c.basic(on=foe):
        return
    for enemy in c.enemies():
        c.grants_advantage(on=c.me, to=enemy, until=When.EONT)


@power("f2587", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you miss an enemy with a melee attack",
       on=Trigger(
           Miss,
           lambda w, me, ev: ev.attacker == me and _melee(ev.power),
           "you miss with a melee attack",
       ))
def f2587(c: Cast) -> None:
    """A plain "+2 bonus", so untyped, and narrowed to that one enemy --
    the attack context carries both `opportunity` and the target."""
    foe = c.trigger.target
    c.bonus(
        "attack", 2, on=c.me, until=When.SONT,
        when=lambda ctx: ctx.get("opportunity", False)
        and ctx.get("target") == foe,
    )


@power("f2590", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2590(c: Cast) -> None:
    """Two events, because neither answers the sentence alone.
    `ForcedMove` knows who is doing the shoving and what sort it is, and
    fires **before** anybody has moved; `Moved` knows where the creature
    ended up and does not know who sent it there. So the first records
    the victim and the second asks whether it landed beside me.

    The record is cleared on each new shove, so a creature pulled once
    cannot be credited to somebody else's slide later on.
    """
    me = c.me
    pending: set[int] = set()

    def shoved(ev: Any) -> None:
        pending.clear()
        if ev.source == me and ev.how in (Forced.PULL, Forced.SLIDE):
            pending.add(ev.target)

    def landed(ev: Any) -> None:
        if ev.actor not in pending:
            return
        if getattr(ev, "kind_", "") not in ("pull", "slide"):
            return
        if c.adjacent(to=ev.actor) and ev.actor in c.enemies():
            pending.discard(ev.actor)
            c.grants_advantage(on=ev.actor, to=me, until=When.EONT)

    c.watch(ForcedMove, shoved, on=me, until=When.ENCOUNTER)
    c.watch(Moved, landed, on=me, until=When.ENCOUNTER)


@power("f2621", level=1, cls="", usage=AT_WILL, action=FREE,
       reach=PERSONAL, target=NO_TARGET, is_charge=True, once_per_round=True,
       trigger="you score a critical hit with a charge attack",
       on=Trigger(
           Hit,
           lambda w, me, ev: (
               ev.attacker == me
               and ev.critical
               and getattr(ev, "charge", False)
           ),
           "you crit with a charge",
       ))
def f2621(c: Cast) -> None:
    """`charge` rides on `Hit` as a plain attribute, the way
    `opportunity` does, so it is read with `getattr`. `charges=True`
    because the row's whole effect is a charge and the engine measures
    reach before the body otherwise."""
    victim = c.trigger.target
    c.charge_one(among=[f for f in c.enemies() if f != victim], optional=True)


@power("f2623", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you score a critical hit with a melee attack",
       on=Trigger(
           Hit,
           lambda w, me, ev: ev.attacker == me and ev.critical
           and _melee(ev.power),
           "you crit in melee",
       ))
def f2623(c: Cast) -> None:
    c.push(1, on=c.trigger.target)


@power("f2690", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit an enemy with a charm power",
       on=Trigger(
           Hit,
           lambda w, me, ev: ev.attacker == me
           and (p := get(ev.power)) is not None
           and Keyword.CHARM in p.keywords,
           "you hit with a charm power",
       ))
def f2690(c: Cast) -> None:
    """"Against you" narrows the penalty, and the attack context carries
    the target -- so the enemy swings at full strength at anybody else,
    which is the printed line."""
    me = c.me
    c.penalty(
        "attack", 2, on=c.trigger.target, until=When.EOTNT,
        when=lambda ctx: ctx.get("target") == me,
    )


@power("f2784", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit an enemy with an attack",
       on=Trigger(Hit, _i_hit, "you hit an enemy"))
def f2784(c: Cast) -> None:
    """`c.no_advantage` is laid on the creature that would be *granting*
    it -- `query.has_combat_advantage` reads the modifier off the target
    of the question -- and its gate is handed the attacker, which is how
    "that enemy" is said."""
    foe = c.trigger.target
    c.no_advantage(
        on=c.me, until=When.SONT,
        when=lambda ctx: ctx.get("attacker") == foe,
    )


@power("f2838", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET, once_per_round=True,
       trigger="you hit with an arcane daily attack power",
       on=Trigger(
           Hit,
           lambda w, me, ev: ev.attacker == me
           and (p := get(ev.power)) is not None
           and p.usage is Usage.DAILY
           and Keyword.ARCANE in p.keywords,
           "you hit with an arcane daily", at_once=True,
       ))
def f2838(c: Cast) -> None:
    """"One creature you hit" -- a `Hit` is announced per target, so a
    burst would otherwise mark all three. `once_per_round` is what says
    one, and a daily is not cast twice in a round."""
    victim = c.trigger.target

    def against(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") == victim

    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, when=against)
    if c.feat(PLAGUE_FEAT):
        with c.credit("f651"):
            c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, when=against)


@power("f2839", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with an encounter or daily attack power",
       on=Trigger(
           Hit,
           lambda w, me, ev: ev.attacker == me
           and (p := get(ev.power)) is not None
           and p.usage in (Usage.ENCOUNTER, Usage.DAILY),
           "you hit with an encounter or daily power",
       ))
def f2839(c: Cast) -> None:
    """"One defense you targeted" is the defence the power's own attack
    line names, which the header carries as data."""
    p = get(c.trigger.power)
    vs = p.attack.vs if p is not None and p.attack is not None else AC
    c.penalty(
        vs, 2 if c.feat(PLAGUE_FEAT) else 1, on=c.trigger.target,
        until=When.EONT,
    )


@power("f2844", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2844(c: Cast) -> None:
    """The extra point is fire and carries its own type. "Instead" is a
    replacement rather than a second modifier, so the feat settles the
    number once and lays one bonus."""
    c.bonus(
        "damage", 2 if c.feat(PLAGUE_FEAT) else 1,
        on=c.me, until=When.ENCOUNTER, dtype=DamageType.FIRE,
        when=lambda ctx: (p := get(ctx.get("power", ""))) is not None
        and p.usage in (Usage.ENCOUNTER, Usage.DAILY),
    )


@power("f2850", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2850(c: Cast) -> None:
    """Three necrotic points against a bloodied enemy, and with `f651`
    the same three as one blow that is fire *and* necrotic -- a
    sequence of types on `dtype=`, not a second bonus beside it."""
    c.bonus(
        "damage", 3, on=c.me, until=When.ENCOUNTER,
        dtype=(DamageType.FIRE, DamageType.NECROTIC)
        if c.feat(PLAGUE_FEAT) else DamageType.NECROTIC,
        when=lambda ctx: (t := ctx.get("target")) is not None
        and c.bloodied(on=t),
    )


@power("f2856", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a channel divinity power",
       on=Trigger(
           PowerUsed,
           lambda w, me, ev: ev.actor == me
           and (p := get(ev.power)) is not None
           and p.group == CHANNEL_DIVINITY,
           "you use a channelled power",
       ))
def f2856(c: Cast) -> None:
    """Both halves now. `Power.group` is what the card's own "one power
    per encounter" line is written as, so "a cf:avenger-f2 power" is a
    question the header answers.

    The ally half is a rider of two types at once -- four extra points
    that are fire *and* necrotic, which `c.bonus(dtype=)` carries as one
    part of the blow rather than as two. Printed as a choice, so it is
    offered as one; an option with nobody to aim it at is not, and with
    `f651` there is no choice left to offer.
    """
    foe = next((f for f in c.enemies() if c.adjacent(to=f)), None)
    friend = next((a for a in c.allies() if c.adjacent(to=a)), None)
    options = [w for w in ("the enemy", "the ally")
               if (foe if w == "the enemy" else friend) is not None]
    if not options:
        return
    both = c.feat(PLAGUE_FEAT)
    picked = "" if both else c.choose(options, "which half of the benefit")
    if (both or picked == "the enemy") and foe is not None:
        for defence in (AC, FORT, REF, WILL):
            c.penalty(defence, 2, on=foe, until=When.EONT)
    if (both or picked == "the ally") and friend is not None:
        c.bonus(
            "damage", 4, on=friend, until=When.EONT,
            dtype=(DamageType.FIRE, DamageType.NECROTIC),
        )


@power("f2881", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="a creature marked by you attacks without including you",
       on=Trigger(
           AttackDeclared,
           lambda w, me, ev: ev.attacker != me
           and ev.target != me
           and w.relations.holds(Relation.MARKED_BY, me, ev.attacker),
           "somebody you marked attacks elsewhere",
       ))
def f2881(c: Cast) -> None:
    """Declared on `AttackDeclared` rather than `Hit`, because the
    printed line turns on the attack being *made* and a miss is still an
    attack. The one point is fire and necrotic at once, so a creature
    resisting only one of them still takes it."""
    c.flat(
        1, dtypes=(DamageType.FIRE, DamageType.NECROTIC),
        on=c.trigger.attacker,
    )
    c.heal(c.con_mod if c.feat(PLAGUE_FEAT) else 1, on=c.me)


@power("f2852", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you save against a poison effect",
       on=Trigger(
           SavingThrow,
           lambda w, me, ev: ev.actor == me
           and ev.saved
           and "poison" in ev.against.lower(),
           "you save against poison",
       ))
def f2852(c: Cast) -> None:
    """`by_me` reads `attacker` then `source`, and `SavingThrow` names
    its subject `actor` -- so the predicate is written out. The `f651`
    bonus prints no type word in front of it, so it is untyped."""
    c.temp_hp(1 + c.level // 2, on=c.me)
    if c.feat(PLAGUE_FEAT):
        with c.credit("f651"):
            c.bonus("save", 2, on=c.me, until=When.EONT)


@power("f2853", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you target an ally with a healing power",
       on=Trigger(
           PowerUsed,
           lambda w, me, ev: ev.actor == me
           and (p := get(ev.power)) is not None
           and Keyword.HEALING in p.keywords
           and any(t != me for t in ev.targets),
           "you heal an ally",
       ))
def f2853(c: Cast) -> None:
    """`PowerUsed` is announced above the body, and targets are chosen
    before it runs -- so `ev.targets` is the one thing on that event
    worth reading. "Cannot be decreased in any way" is
    `unpreventable=True`: the necrotic is a price elected to heal an ally,
    and resisting it would buy the healing for nothing."""
    friends = [t for t in c.trigger.targets if t != c.me]
    if not friends or not c.may("take the necrotic damage", who=c.me):
        return
    c.flat(3 + c.level // 2, dtype=DamageType.NECROTIC, on=c.me,
           unpreventable=True)
    c.heal(c.level, on=friends[0])
    if c.feat(PLAGUE_FEAT):
        with c.credit("f651"):
            c.bonus("save", 2, on=friends[0], until=When.EONT, kind="power")


@power("f2876", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally within 10 squares regains hit points",
       on=Trigger(
           Healed,
           lambda w, me, ev: ev.source != me
           and ev.target != me
           and team(w, ev.target) == team(w, me)
           and distance_between(w, me, ev.target) <= 10,
           "an ally is healed nearby",
       ))
def f2876(c: Cast) -> None:
    """`ev.source != me` is load-bearing and not a tidiness: `c.heal`
    emits a `Healed` of its own, and without it this row answers itself
    and the stack goes."""
    c.heal(1, on=c.trigger.target)


@power("f2781", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2781(c: Cast) -> None:
    """One swing at **each** adjacent enemy at -2, in place of the single
    swing `rt:r24-t0` grants on dropping.

    **No new mechanism was needed and that is the finding.** This was filed
    under `c.pre_empt(watched=)` on the reading that Ferocity fires from a
    watcher. It does not: `rt:r24-t0` carries
    `on=Trigger(Dropped, about_me, ...)`, so the dispatcher offers it and
    lists this substitution beside "take it" and "decline" -- the variant
    machinery that landed with `#479`.

    So the row arms once and registers, rather than racing the trait on the
    same `Dropped` event. Racing it was the old shape and it swung
    *twice*: once here and once from the trait, which is one death throe
    more than the card prints.
    """
    def all_around(using: Cast) -> None:
        using.penalty("attack", 2, on=using.me, until=When.EOT)
        for foe in using.enemies():
            if using.adjacent(to=foe):
                using.basic(on=foe)

    c.pre_empt("rt:r24-t0", "swing", all_around)
@power("f2782", level=1, cls="", usage=AT_WILL, action=ActionType.OPPORTUNITY,
       reach=CloseBurst(1), target=NO_TARGET,
       trigger="an enemy provokes an opportunity attack from you",
       on=Trigger(
           OpportunityWindow,
           lambda w, me, ev: ev.actor == me,
           "an enemy provokes an opportunity attack from you",
       ))
def f2782(c: Cast) -> None:
    """`OpportunityWindow.actor` is the creature offered the swing, and
    `provoker` is the one who opened it -- the naming is the other way
    round from every attack event, which is worth saying once."""
    friend = next((a for a in c.allies() if c.adjacent(to=a)), None)
    taker = c.me
    if friend is not None:
        taker = c.choose([c.me, friend], "who gains the bonus") or c.me
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, on=taker, until=When.EONT, kind="power")


# -- the death-save rows ----------------------------------------------------


@power("f2568", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2568(c: Cast) -> None:
    """Both halves. **`Turns._death_saves` reads modifiers now** -- it
    used to write `bonus=0` straight in, which is why this row and three
    others were laying a death-save bonus into the void, and the
    docstring that said so is gone with the hold. `against="death"`
    arrives in the save context as `label`, so the gate is that word
    rather than a blanket save bonus.

    "A result of 15 or higher" is the result, not the die, so the +5 is
    part of what clears it -- `SavingThrow.bonus` carries what was
    added.

    "Since your last rest" is `Health.failures`, which a `World` that
    lives one fight never clears anyway.
    """
    me = c.me

    def failed_twice(ctx: dict[str, Any]) -> bool:
        health = c.world.get(me, Health)
        return (
            ctx.get("label") == "death"
            and health is not None
            and health.failures >= 2
        )

    c.bonus(
        "save", 5, on=me, until=When.ENCOUNTER, kind="feat",
        when=failed_twice,
    )

    def rolled(ev: Any) -> None:
        health = c.world.get(me, Health)
        if (
            ev.actor == me
            and ev.against == "death"
            and ev.natural + ev.bonus >= 15
            and health is not None
            and health.failures >= 2
        ):
            c.surge(on=me)

    c.watch(SavingThrow, rolled, on=me, until=When.ENCOUNTER)


@power("f2627", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2627(c: Cast) -> None:
    """A natural 20 already heals a surge's worth inside `_death_saves`,
    so this row covers 18 and 19 and leaves 20 alone rather than paying
    twice for it."""
    me = c.me

    def rolled(ev: Any) -> None:
        if ev.actor == me and ev.against == "death" and 18 <= ev.natural < 20:
            c.surge(on=me)

    c.watch(SavingThrow, rolled, on=me, until=When.ENCOUNTER)


@power("f2750", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you roll a natural 1 on an attack roll or a saving throw",
       on=(
           Trigger(
               AttackRolled,
               lambda w, me, ev: ev.attacker == me and ev.natural == 1,
               "you roll a 1 on an attack",
           ),
           Trigger(
               SavingThrow,
               lambda w, me, ev: ev.actor == me and ev.natural == 1,
               "you roll a 1 on a saving throw",
           ),
       ))
def f2750(c: Cast) -> None:
    """Both halves of the printed trigger, because `on=` takes a sequence
    and declaring one of two looks finished. "Your next attack roll **or**
    saving throw" is one bonus, not both, so it is a choice rather than
    two effects laid at once."""
    pick = c.choose(["attack", "save"], "which roll the bonus goes on")
    c.bonus(pick or "attack", 2, on=c.me, until=When.EONT, once=True)


@power("f2720", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you make your first attack roll of the encounter",
       on=Trigger(AttackRolled, _i_hit, "you make an attack roll"))
def f2720(c: Cast) -> None:
    """"Roll twice and use either" for a roll already thrown is
    `c.reroll_attack(keep="best")`, which reads the live `AttackResult`
    off the event.

    "First attack roll of the encounter" is **not** `usage=ENCOUNTER`,
    even though it sounds like it: the initiative test can fail, and an
    encounter budget would be spent by the attack that failed it rather
    than by the one the feat is for. So the row is at-will and takes
    itself away once it has actually paid out.
    """
    encounter = getattr(c.world, "encounter", None)
    order = getattr(encounter, "order", None) if encounter else None
    if not order or order[0] != c.me:
        return
    c.reroll_attack(keep="best")
    c.forbid(c.ref, on=c.me, until=When.ENCOUNTER)


@power("f2606", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you run",
       on=Trigger(
           MoveEnd,
           lambda w, me, ev: ev.actor == me and ev.kind_ == "run",
           "you run",
       ))
def f2606(c: Cast) -> None:
    """`MoveEnd` rather than `MoveStart`: the run is over by then, which
    is when the bonus is printed to begin.

    **The combat-advantage half is written now, and the old marker was
    wrong twice over.** A run *does* grant it -- `actions.perform` lays
    `GRANTS_CA_TO` on every enemy after the walk -- and the suppression is
    a negative `"run_exposed"`, read *after* the move, which `i3077p1` and
    the ranger's stance already use. So a penalty laid in this window is
    standing when the question is asked, and `When.SONT` is how long the
    grant it cancels would have lasted."""
    c.bonus(REF, 2, on=c.me, until=When.SONT)
    c.penalty("run_exposed", 1, on=c.me, until=When.SONT)


@power("f2620", level=1, cls="", usage=AT_WILL, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you stand up",
       on=Trigger(
           ConditionEnded,
           lambda w, me, ev: ev.target == me
           and ev.condition == Condition.PRONE
           and ev.why == "stood up",
           "you stand up",
       ))
def f2620(c: Cast) -> None:
    """Standing announces itself only as the prone condition ending, and
    `ConditionEnded` names its subject `target` -- `about_me` reads
    `actor` and would be false forever."""
    c.shift(1)


# -- the postures nothing models -------------------------------------------


@power("f2604", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2604(c: Cast) -> None:
    """Shifting while prone.

    **Written. The note below is the diagnosis it was written from and is
    kept verbatim**, because it got every step right and the only thing it
    was missing was somebody doing the three things it names.

    **Re-pointed, because the old premise has gone and with it the reason
    for a verb of its own.** It said `actions._movement` *"returns an
    empty list for a prone creature before it reaches the shift branch,
    so every kind of movement is off together and there is no door to
    open for one of them"*. Half of that is now false and the other half
    is the door: `#995` gave a prone creature the **crawl** -- half speed,
    priced and walked as an ordinary move -- so movement is no longer off
    as a block, and what withholds the shift specifically is
    `Condition.PRONE` carrying `no_shift=True`, one named field of the
    eighteen in `conditions.Rules`.

    So the gap is a **waiver on that one field**, and the mechanism for
    switching off part of what a condition costs already exists:
    `c.waive(Condition.SQUEEZING, "attack", "halve_speed")` is the twelve
    rows that print the squeezing version. It takes four words --
    `attack`, `halve_speed`, `grants_ca`, `speed_cap` -- raises `KeyError`
    on anything else, and its docstring argues that the rest *"are not
    things a card relaxes, and accepting them would invite a row to try"*.
    This card is the counter-example: a printed, one-sentence waiver of
    `no_shift` and nothing else.

    **Spelled `conditions.WAIVABLE` and not `c.waive(no_shift)`, because
    that spelling could never have gone green.** The reasoning above is
    unchanged and right -- the facility exists and the value it will not
    take is the gap -- but `c.waive(condition, *what: str, ...)` takes the
    word as a **positional string**, so `blocked._one` read `no_shift` as
    a missing *keyword* on the verb and classed it `parameter`. A keyword
    of that name will never be added, so the row would have waited for
    ever while the clause was writable the moment the word was accepted.
    Caught by a parallel agent two files away, which is the only way this
    gets found: the marker reads exactly like a correctly-parked one.

    And `conditions.Rules.no_shift` is not the spelling either -- that
    field **exists**, so naming it reports ARRIVED and reds `todo.py` on a
    row nobody can write. What is missing is the accepted-word set being
    public and holding this word: `conditions._NEUTRAL` is private, and
    `blocked._surface` indexes public names only, so no marker can name
    the thing that actually has to change. `conditions.WAIVABLE` is the
    public set it would become, which resolves as missing today and goes
    green when it arrives.

    **Two readers would have to learn to ask, and both read the global
    table rather than the creature's.** `query.can_shift` is
    `rules(c).no_shift` -- `rules`, not `rules_for`, so a waiver recorded
    in `Conditions.waived` is invisible to it -- and `actions._movement`'s
    prone branch returns after the crawl without consulting either. That
    is still **one** gap and not three: a waiver nothing reads is not a
    waiver, so those two are how it would be read, the same way
    `conditions._NEUTRAL` is how the other four words are.

    Not writable from a body in the meantime, and `c.shift()` is not the
    back door it used to be: `movement.shift` goes through `can_shift` and
    refuses outright. The printed benefit is a **permission in the action
    menu** in any case, so a body that moved the creature itself would
    never offer it the choice.

    ## What landed

    All three, exactly as named above:

    * `conditions.WAIVABLE` is the public set, with `no_shift` as its
      fifth word. `_NEUTRAL` stays as an alias, so `rules_for` and
      `c.waive` needed no change beyond reading the public name;
    * `query.can_shift` asks `rules_for` instead of `rules`, so a waiver
      recorded in `Conditions.waived` is visible to it -- and
      `movement.shift` goes through it, which is what made the refusal
      total;
    * `actions._shift_offers` is the menu half, lifted out of `_movement`
      so the prone branch can call it. The early return stays: a prone
      creature still may not walk or run, and falling through would have
      released both and the zone-repositioning block with them.

    **And the menu's own gate moved from `can_move` to `can_shift`**,
    which was a second fault in the same place and pointed the other way:
    nothing there consulted `no_shift` at all, so the prone branch's early
    return was the only thing withholding a shift from a prone creature,
    and any other condition barring the shift without barring movement had
    nothing stopping it. `#246`'s comment argues against `can_walk` there
    and is untouched -- `can_shift` is `can_move` plus this one field, so
    a rooted creature still gets its shift.

    `AT_WILL` rather than the `ENCOUNTER` the marked version carried: the
    card prints no limit, and this row now lays a standing waiver."""
    c.waive(Condition.PRONE, "no_shift", on=c.me, until=When.ENCOUNTER)


@power("f2622", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f2622(c: Cast) -> None:
    """One square of difficult ground per move.

    **The old note was right to refuse the blanket version.** It read:
    *"`c.ignores_difficult` is all of it or none, and writing the blanket
    version would hand the character a benefit several feats charge much
    more for."* It is a count now -- `Movement.free_difficult`, a budget
    on the **path** rather than a label on a square -- and the difference
    is exactly what that note was protecting: crossing two squares of
    rough ground costs 4 here and 2 with the blanket waiver.

    `c.ignores_difficult(squares=)` lays it; `step`, `reachable` and
    `costs` each spend it in their own terms. See that verb for why it
    could not be a term in `World.crossing`'s closure."""
    c.ignores_difficult(squares=1, on=c.me, until=When.ENCOUNTER)


@power("f2630", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger=_HUNKER + " while wielding a shield",
       on=Trigger(TotalDefence, about_me, _HUNKER))
def f2630(c: Cast) -> None:
    """Allies beside a shield get some of its benefit.

    **"Or until they are no longer adjacent to you" is written now**, and
    not as a duration: "while adjacent to you" is geometry, so it is an
    aura of radius 1 carrying the modifier. `c.grants_in` hangs the hold on
    the zone's own effect and `_while_inside` takes it back on
    `ZoneExited`, which is the ally walking away; the aura's own
    `until=When.SONT` is the other printed ending, and whichever comes
    first ends it.

    `side="ally"` leaves the wearer out, which is the printed "allies
    adjacent to you" -- the shield's own bonus is already on its sheet.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None or not gear.shield:
        return
    zone = c.aura(1, until=When.SONT)
    if not zone:
        return
    c.grants_in(zone, AC, 2, side="ally", kind="untyped")
    c.grants_in(zone, REF, 2, side="ally", kind="untyped")


@power("f2632", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger=_HUNKER,
       on=Trigger(TotalDefence, about_me, _HUNKER))
def f2632(c: Cast) -> None:
    """Hunkering down sharpens the next swing. The printed window is the
    **end** of the next turn, not the start the defences themselves use."""
    c.bonus("attack", 1, on=c.me, until=When.EONT, kind="untyped")


@power("f2723", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger=_HUNKER,
       on=Trigger(TotalDefence, about_me, _HUNKER))
def f2723(c: Cast) -> None:
    """"You **can** also shift", so it is offered rather than taken --
    `c.may` is the question and the shift is free of the action economy,
    because total defence has already spent the standard."""
    if c.may("shift 1 square"):
        c.shift(1)


@power("f2585", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2585(c: Cast) -> None:
    """"Whenever you push a target with a bull rush, you can also push one
    enemy adjacent to that target 1 square."

    **Written.** A bull rush is an action now, and `Hit` carries `as_`, so
    "whenever you push with one" is a watch on that rather than a new event.

    "Either before or after you resolve the bull rush" is why the second
    enemy is chosen from who is adjacent **now**, after the first target has
    moved: the later reading is the wider one, and the card explicitly
    allows it.
    """
    me = c.me

    def shoved(ev: Hit) -> None:
        if ev.attacker != me or getattr(ev, "as_", "") != "bull_rush":
            return
        beside = [f for f in c.enemies()
                  if f != ev.target and c.adjacent_to(ev.target, f)]
        if not beside:
            return
        also = c.choose(beside, "which enemy beside it to push") or beside[0]
        c.push(1, on=also)

    c.watch(Hit, shoved, until=When.ENCOUNTER, on=me, label=c.ref, waits=True)


@power("f2592", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2592(c: Cast) -> None:
    """"Whenever you hit a target with a bull rush, you can slide that target
    rather than push it."

    **Written**, and the same registration `f2280` makes -- `c.bull_rush`
    offers its push as a replaceable clause, so swapping it keeps the shift
    that follows. This one carries no form gate: the card gives it to
    anybody.
    """
    c.pre_empt("manoeuvre:bull_rush", "push",
               lambda using: using.slide(1, on=using.target))


@power("f2607", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2607(c: Cast) -> None:
    """A bull rush in place of an opportunity attack, and combat advantage.

    **Re-pointed off `c.opportunity_instead()`, which served two different
    needs.** `general_h.f1256` was on the same symbol and substitutes a
    *power*, which `c.as_basic(*refs, window="opportunity")` has always
    done -- so that row is written and this is not.
    `general_d.f942`'s note has the full reading; the short of it is that
    `policy._opportunity_options` builds only `Action(kind="power")`, and
    a bull rush is an `actions._manoeuvres` action of its own kind rather
    than a declared row.


    **Half written, and the remaining half is named more narrowly now.** The
    bull rush exists, so `c.bull_rush()` is no longer the gap -- what is left
    is electing one *inside the opportunity window*, which offers an attack
    and nothing else. That is `c.opportunity_instead()`, the hold
    `general_d.f942` already carries, and it is one symbol rather than two.

    `c.as_basic` is the near miss and does not fit: it files **refs** under a
    window, and a manoeuvre has no ref to file -- it is an action kind, not a
    row. Whatever closes `c.opportunity_instead` has to carry both.

    **Written, and the note above was right about `c.as_basic` and wrong
    about what was needed.** A manoeuvre has no ref to file, so nothing
    files one: the *window* learned to read a **granted action** instead.
    `c.grant_action("bull_rush", ActionType.OPPORTUNITY)` is the printed
    sentence, and `actions.granted_in_window` is the reader -- offered
    beside the melee basic, which is the printed *"you can"*.

    **`"bull_rush"` arrived in `actions.GRANTABLE` WITH that reader**,
    which is the rule that set exists to enforce: the word alone would be
    `#583` again -- carried, costing nothing, doing nothing, with this row
    auditing green for the whole life of the fight.

    The combat-advantage half watches the bull rush land.
    `cast.bull_rush` resolves as an attack labelled `bull_rush`, so the
    watch reads `ev.power` rather than guessing from the shape, and
    `When.SOTNT` is the printed *"until the start of your next turn"*.
    """
    from combat_engine.engine.types import ActionType as _AT

    me = c.me
    c.grant_action("bull_rush", _AT.OPPORTUNITY, on=me,
                   until=When.ENCOUNTER)

    def shoved(ev: Hit) -> None:
        if ev.attacker == me and ev.power == "bull_rush":
            c.grants_advantage(on=ev.target, to=me, until=When.SOTNT)

    c.watch(Hit, shoved, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f2609", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2609(c: Cast) -> None:
    """Flanking a target a reach weapon can touch and a body cannot.

    **The old marker asked for a verb and the question was already
    answerable.** It said flanking "wants a creature asked about from
    somewhere it is not standing, and `query.flanked_by` reads positions
    only" -- true of that function and not of the board: `Grid.flanks(a, b,
    space)` takes **two squares** and has never read a creature at all.

    **This row was then written the wrong way round, and the second marker
    is what found it.** The whole predicate lived here, in a
    `c.gains_advantage` gate -- which is a correct read of the board and
    reaches exactly one caller, `query.has_combat_advantage`. The card does
    not say "you gain combat advantage"; it says you are considered to
    occupy the square *"for the purpose of determining if you flank"*, and
    flanking is asked by `Target(flanked=True)`, by rows printing *"an
    enemy you flank"*, and by about thirty content rows that call
    `query.flanked_by` directly. All of those were still answering about a
    body two squares away.

    So the read moved into `query.flanked_by` -- `_flank_stand_ins`, read
    off a `flank_from_reach` modifier the way `flank_alone` already is --
    and the row is the one line that lays it. Every form of the question
    now gets the same answer, and the +2 falls out rather than being the
    only thing delivered.

    **Two of the four narrowings moved with it and two stayed.**

    *The weapon is a polearm, asked as `c.wielding` and not as a group,* and
    that is `when=`. Polearm membership is **not** one column: a weapon
    printed in two groups keeps the first in `Weapon.group` and the second
    among `Weapon.properties`, and of the 8 weapons that are polearms only
    4 answer `group == "polearm"`. `chargen.POLEARM` is one of the other
    four -- its group is a different one entirely -- so the weapon a
    character is actually dealt would have failed a `group ==` test and this
    feat would have paid out for nobody. `c.wielding` tests group, category
    and properties across every weapon held. #724.

    The gate is a closure rather than a context read, because the reader
    hands `when=` an empty context: it is asking about a pair of creatures
    and has no swing to describe. That re-asks the hand on every read,
    which is what a standing permission should do.

    *"A target that is not adjacent to you", the unoccupied square and the
    empty-passable test* all moved into `_flank_stand_ins`, where they
    belong -- they are what the lent square **is**, not conditions this
    feat adds, and leaving them here would have meant every other reader
    getting the lent square without them.

    *The melee-attack test is gone and nothing is lost.* It existed because
    a modifier gate on combat advantage fires per swing and a ranged attack
    would have taken the +2. Flanking is not a property of a swing, so
    there is no swing to test; `has_combat_advantage` reaching
    `flanked_by` at all already means the question was asked about this
    pair, and the printed rule that flanking is a melee arrangement is the
    adjacency the reader enforces.

    *The `unflankable` hand-patch is gone and that is a fix, not a loss.*
    The old gate had to read the key itself, because `has_combat_advantage`
    consults `gains_ca_when` **before** its `unflankable` branch -- so a
    creature whose card says enemies cannot gain combat advantage by
    flanking it would have been handed the +2 anyway, and 43 content rows
    lay that modifier. Coming through `flanked_by` instead, the branch is
    above this row rather than below it and the duplicate read is
    unnecessary.

    #724.
    """
    c.flanks_from_reach(
        within=1, on=c.me, until=When.ENCOUNTER,
        when=lambda _ctx: c.wielding("polearm"),
    )


@power("f2610", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2610(c: Cast) -> None:
    """"Take -2 to gain +2", elected per attack. Heroic tier, so 2 and 2.

    **The old note said nothing offers a per-attack choice. `c.may` does**,
    and from inside an `AttackDeclared` handler: `powers/artificer/
    level_2.py` asks the same question in the same window and lays a
    `once=True` modifier on the attack being declared. `Window.BEFORE`, so
    the penalty is standing when the roll is made.

    **The weapon half was never the gap either.** `weapon.properties`
    holds `heavy thrown` for nine entries (#226).

    **Read off the attack rather than off the hand.** `c.wielding("heavy
    thrown")` asks `Gear.main`, which is true for a character holding a
    thrown weapon *and* a bow -- so every bowshot would have taken the
    trade. `c.weapon_of(ev)` picks the weapon the way the attack did, and
    with a bow in hand it answers the bow, which carries no such property.

    **The damage half waits for the hit, and this is not fussiness.** The
    card gives the bonus "if the attack hits"; a `once=True` damage bonus
    is spent by `DamageRolled`, so laid at declaration it survives a clean
    miss and is collected by the *next* throw -- a -2 paid once buying a
    +2 twice. `elected` is the one blow the question was asked about, so
    the payout can tell that blow from any other.
    """
    me = c.me
    #: The (target, power) of the attack the trade was elected for. A list
    #: rather than a flag, because the payout has to tell this blow from
    #: another one declared in between.
    elected: list[tuple[int, str]] = []

    def heavy_throw(ev: Any) -> bool:
        arm = c.weapon_of(ev)
        return (
            _reach_kind(ev.power) == "ranged"
            and arm is not None
            and "heavy thrown" in arm.properties
        )

    def offer(ev: AttackDeclared) -> None:
        # Cleared on every declaration, elected or not: a blow nobody paid
        # for must not collect the previous one's bonus.
        elected.clear()
        if ev.attacker != me or not heavy_throw(ev):
            return
        if not c.may("take -2 to the attack for +2 damage", who=me,
                     default=False):
            return
        c.penalty("attack", 2, on=me, until=When.EOT, once=True)
        elected.append((ev.target, ev.power))

    def pay(ev: Any) -> None:
        if ev.attacker == me and (ev.target, ev.power) in elected:
            elected.clear()
            c.bonus("damage", 2, on=me, until=When.EOT, once=True)

    c.watch(AttackDeclared, offer, until=When.ENCOUNTER, window=Window.BEFORE)
    c.watch(Hit, pay, until=When.ENCOUNTER)


@power("f2629", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2629(c: Cast) -> None:
    """Combat advantage against anything immobilized or slowed.

    A *class* of creature rather than a named one, which is why this waited:
    every route `query.has_combat_advantage` had lived on the target, and
    there is no target to lay this on -- the set is whatever is immobilized
    at the moment of the swing. `c.gains_advantage` lays it on the attacker
    instead and the gate is asked per swing.

    Asked of the board rather than fixed at arming, for the same reason the
    class features ask: a creature saves against immobilized mid-fight."""
    c.gains_advantage(
        lambda ctx: c.is_(Condition.IMMOBILIZED, on=ctx["target"])
        or c.is_(Condition.SLOWED, on=ctx["target"]),
        on=c.me,
    )


@power("f2864", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2864(c: Cast) -> None:
    """Temporary hit points on hitting with a consumable alchemical item
    attack power.

    **Written.** The note below says what was missing and it was right:
    *"nobody is ever given a consumable, so no character can use one of
    these powers in the first place."* `#1233` deals two per character,
    puts their blocks in `Powers.known` and spends one when it is used, so
    the trigger this watches now happens.

    The recognition half -- which the note correctly placed inside the
    same gap rather than beside it -- is `alchemical.of_category`, over
    `query.block_categories`. One spelling, shared with `hands.i476x1` and
    `arms.i468x1`.

    **"Once per attack" needs no code, and the latch I wrote for it was
    dead.** The measurement that looked like it demanded one is real --
    **21 of the 77** declared alchemical blocks are a burst or a blast, so
    one attack genuinely raises three `Hit`s and a bare watch is called
    three times. What makes it harmless is one layer down:
    `resolve.temp_hp` is *"Temporary hit points do not stack -- the larger
    pool wins"* and returns **without emitting** when `amount <=
    health.temp`, so the second and third calls grant nothing and announce
    nothing. Measured: three hits of one burst, `1 TempHP` either way.

    Found by the plant staying green. The same finding and the same shape
    as `warlord_b.f2851`'s note -- *"'an ally can benefit from this feat
    only once per attack' needs no code ... which is the clause, and is
    why that reader was built to take a maximum"*.

    The latch was also keyed per *power* per turn, so it would not have
    stopped a second alchemical item in the same turn either -- it was
    dead rather than wrong, but it read as the clause being implemented.

    **`AT_WILL` rather than `ENCOUNTER`**, which is the change to the
    header. The card prints no once-per-fight limit and the row now has a
    declared watch, so `turns.arm_traits` does not spend it at arming --
    `content/CLAUDE.md` is explicit that `ENCOUNTER` on a trait that fires
    on a trigger is a real and silent narrowing to once a fight.

    **Re-pointed off `Keyword.ALCHEMICAL`, which named a keyword the
    compendium does not print and would not have unblocked the row
    anyway.** Measured: `item_block.keywords` says "alchemical" on **0**
    of its rows, and the fact lives in `item.category` instead, where
    **75** entries carry a category of their own. So there was never a
    keyword to import -- adding an enum member would have meant the ETL
    inventing one off a column -- and `items/hands.i476x1` and
    `general_k.f1983` had each already measured and written down this half.

    What actually stops the row is one step earlier and is shared: nobody
    is ever *given* a consumable, so no character can use one of these
    powers in the first place. `chargen.loadout` names neither category,
    and `c.consume_item()` is the symbol seven rows already wait on --
    `i468x1`'s own note is the same sentence as this one. A marker on the
    recognition would have reported this row ready while the thing it
    triggers on remained impossible.

    And the recognition is inside that symbol's scope rather than beside
    it: a carried consumable is what would have to carry its category
    across, which is `items/hands.i476x1`'s finding and not a second
    gap."""
    me = c.me
    worth = c.con_mod

    def landed(ev: Hit) -> None:
        if ev.attacker != me:
            return
        if not of_category(ALCHEMICAL)({"power": ev.power}):
            return
        c.temp_hp(worth, on=me)

    c.watch(Hit, landed, until=When.ENCOUNTER, on=me, label=c.ref)


#: `f2865`'s seven, in the order the card prints them. The order is the
#: tie-break, so it is the printed one rather than alphabetical.
_F2865_SEVEN = (
    Keyword.ACID,
    Keyword.COLD,
    Keyword.FIRE,
    Keyword.LIGHTNING,
    Keyword.NECROTIC,
    Keyword.POISON,
    Keyword.THUNDER,
)


def _f2865_choice(c: Cast) -> Keyword | None:
    """The damage type `f2865`'s taker chose, decided from its own hand.

    **The card says the player chooses and there is no player**, which is
    `#793`: `chargen` deals every character. So the choice has to be made
    for it, and the honest rule is the one a player would use -- the type
    this character already deals most, counted over the powers it holds.

    That is a *decision rule* rather than a *store*, which is why this row
    needed no new state. `feat.damage_choice()` named a place to keep the
    answer; what was missing was a way to reach one. `f2149`'s
    `feat.weapon_choice()` is the same shape and could be derived the same
    way -- from the weapon in hand -- which is its own work.

    Measured over all 26 dealt classes: **22 carry at least one of the
    seven**, and the picks read right -- the sorcerer takes fire (4 powers
    of 4), the warlock necrotic (6). The other four hold none, so the feat
    is inert for them; a fighter with no elemental power taking an
    elemental-damage feat is a bad pick rather than a bug, and
    `chargen`'s scorer picks feats by fit.

    Ties break on the **printed order** of the seven, which is stable
    across runs where a dict order or a `max` over a Counter is not.
    """
    from collections import Counter

    from combat_engine.engine.components import Powers

    known = c.world.get(c.me, Powers)
    if known is None:
        return None
    tally: Counter[Keyword] = Counter()
    for ref in known.known:
        row = get(ref)
        if row is None:
            continue
        for word in _F2865_SEVEN:
            if word in row.keywords:
                tally[word] += 1
    if not tally:
        return None
    best = max(tally.values())
    return next(w for w in _F2865_SEVEN if tally.get(w, 0) == best)


@power("f2865", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which kind of damage do you deal more of?",))
def f2865(c: Cast) -> None:
    """A chosen damage type is worth +1, and alchemical items more while
    you are running on temporary hit points.

    **Written.** The note below said the choice *"is chosen when the feat
    is taken"* and looked for somewhere to keep it. There is no player to
    choose -- `chargen` deals every character (`#793`) -- so what was
    needed was a **decision rule** and not a store: `_f2865_choice` takes
    the type this character already deals most, which is what a player
    would have picked. 22 of 26 dealt classes carry one of the seven.

    **The two bonuses must ADD, so only the first is a feat bonus.** The
    card prints *"a +1 feat bonus"* and then *"an additional +1 bonus"* --
    no type on the second -- and `Mods.total` collapses two bonuses of one
    `kind` to the larger. Writing both as `kind="feat"` would have paid +1
    where the card pays +2, silently.

    **The temporary hit points are read when the damage is rolled**, not
    when the trait is armed: *"while you have any temporary hit points"*
    is a live condition, and a trait arms at the top of the fight when
    nobody has any. `f2864` is often what grants them, which is the pair
    the two cards make.

    The tier steps are `c.level`, so one row covers 1st, 11th and 21st.

    `AT_WILL` rather than `ENCOUNTER`: these are standing modifiers with
    no printed once-a-fight limit, and `content/CLAUDE.md` records that
    `ENCOUNTER` on such a trait is spent by its own arming.

    Two things from the note this replaces are worth keeping. `c.element`
    was the near miss and answers only for a character whose class bound
    a type -- measured, **0 of 26** dealt classes have one, so a row
    built on it would have been inert for every character. And the
    alchemical half never wanted a `Keyword.ALCHEMICAL`: the compendium
    prints no such keyword (0 of the `item_block` rows carry the word,
    where 75 items carry the category), which is why it reads
    `alchemical.of_category` over `query.block_categories` like the
    other three rows in this family.
    """
    from combat_engine.engine.components import Health

    pick = c.pick(_F2865_SEVEN, ask=False, usual=_f2865_choice(c))
    if pick is None:
        return
    me = c.me
    step = 1 + (c.level >= 11) + (c.level >= 21)

    def chosen(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and pick in row.keywords

    def topped_up(ctx: dict[str, Any]) -> bool:
        health = c.world.get(me, Health)
        if health is None or health.temp <= 0:
            return False
        return of_category(ALCHEMICAL)({"power": ctx.get("power") or ""})

    c.bonus("damage", step, on=me, until=When.ENCOUNTER, kind="feat",
            when=chosen)
    c.bonus("damage", 1, on=me, until=When.ENCOUNTER, when=topped_up)


@power("f2624", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2624(c: Cast) -> None:
    """A superior implement, and **which one is the character's choice** -- that is
    the whole of what is missing.

    **Re-aimed off `chargen.proficiency()`, which arrived and is not the hold.**
    `proficiency=("w3593", "w3596")` is how a feat grants named arms and
    `cf:rogue-scoundrel-f1s3` uses it; what the header cannot express is "one of
    your choice", because the tuple is fixed when the row is written. The card even
    says it may be taken more than once for a different implement each time, so the
    grant is a *selection* among a category rather than a list.

    **Both of those readings are wrong, and the gap is a layer further
    out.** The sentence that stood here said *"nothing in `chargen`
    records a per-feat choice today"*, and `BUILD_OPTIONS` plus
    `c.chosen_options` is exactly that record -- `option:<feat>:<pick>`
    on `Build.choices` -- and that dict's own note says its values may
    be *"kind words rather than refs"*, so a pick that is not a row is
    already allowed. The choice machinery is not what is missing.

    **The pool is.** There are no superior implements in this tree to
    choose among: `IMPLEMENTS` holds the eight base types and nothing
    else, and the compendium has none -- 580 `Implement` items, every
    one of them magic, none mundane, and the printed phrase appears in
    exactly one row of the whole database, which is this feat.

    **And it is NOT `defect=`, which the compendium search alone would
    have argued for.** The page has the table: `resources/Players
    Handbook 3.pdf` page 196, seven type groups each with Price, Weight
    and Properties, and the page names this feat as what unlocks them.
    Calling a source absent off one empty query is the `#1021` mistake;
    the positive control here is that the same search *did* find the
    phrase in the one place it exists.

    **The table is filled and the pool exists, so the symbol has moved.**
    `chargen.SUPERIOR_IMPLEMENTS` holds all 39 entries,
    `SUPERIOR_BASE` says which of the eight base implements each one is,
    `chargen.SUPERIOR` derives a `Weapon` per ref, `BUILD_OPTIONS["f2624"]`
    offers the 35 armable ones, and `chargen.proficiency` arms whichever
    the draw records. So a character taking this feat really does come out
    holding a superior implement of its choice.

    **Transcribed from the printed pages, not parsed.** 27 entries from
    `resources/Players Handbook 3.pdf` p195 and 8 ki focuses from
    `resources/Psionic Power.pdf` p151, cross-checked against each row's
    own `item.spec` -- 39 of 39 refs matched and every property word and
    energized damage type confirmed. The paragraph above saying "roughly
    28 entries across seven types" was close: it is **27** across seven,
    plus 12 more from two other tables nobody had counted.

    A regex over the extracted text was tried first and was worse: it
    returned 10 property words with three of the printed ones **missing**
    and three that are not properties at all. Camille asked why a parser
    was being used where the cards are already being read, and for a
    closed 27-cell table the answer is that it should not be.

    **What is left is the properties, and none of the thirteen has a
    reader** -- grepped, 0 files mention any of them:

    | property | printed rule |
    |---|---|
    | accurate | +1 attack with it |
    | deadly | +1 damage, +2 at 11th, +3 at 21st |
    | distant | area and ranged range +2 |
    | empowered crit | +1d10 on a crit, 2d10 at 11th, 3d10 at 21st |
    | energized (type) | +2 damage when the power's keyword matches |
    | forceful | forced movement +1 square |
    | shielding | on a hit, +1 shield bonus to AC and Reflex to SONT |
    | undeniable / unerring / unstoppable | +1 attack vs Will / Reflex / Fortitude |
    | mobile | on a hit, shift as a minor before end of turn |
    | blinking | on hitting with a teleportation power, concealment to SONT |
    | reaching | +1 reach with melee attacks |

    So the implement is in hand and does nothing, which is why this stays
    marked.

    **`todo=` and not `dropped=`, which `todo.py` is what settled.** The
    first version of this marker was `dropped=` on the reasoning that the
    feat *plays* -- it arms the character with the thing it chose -- and
    only the properties are missing. The instrument refused it:
    *"`dropped=` means it plays with one clause missing. A row that cannot
    play is `todo=`"*, and this row's **body does nothing at all**,
    because its whole benefit is build-time and no `Cast` can express a
    proficiency. Nothing of it happens in a fight today, so `todo=` is the
    honest word even though the build-time half is done.
    
    PHB3 p195 is explicit that this feat is the clause that matters:
    *"If you wield a superior implement and don't have the feat for it, you
    don't gain the benefits of its properties."* So the properties are this
    feat's payout rather than the implements' own, which is why the marker
    is here and not only on `#1607`.

    **The symbol is `resolve.ctx(implement)` and not
    `equipment.superior_properties()`, which was one layer too shallow.**
    Ten of the thirteen properties are modifier keys the engine already
    consults -- `attack`, `damage`, `reach`, `range`, `forced` -- so they
    look like `c.bonus` one-liners with a `when=` gate. They are not,
    because the gate cannot be written.

    The printed scope is *"properties apply only to attacks made with the
    implement"*, and the attack context **carried no implement when this
    was written**. It does now -- `resolve._implement_for` fills an
    `implement` key beside `weapon`, landed for `#1609`, and `#1600` is
    the issue that counts what is left: 31 cards print *"through this
    <implement>"* and 30 of them are still wider than print, which is
    partitionable content work rather than a gap.

    So the paragraph below is history and not the current state. Kept
    because the reasoning it records is still why the `weapon` key could
    never have answered this, and that half has not changed: `weapon` is
    empty for an implement power **by design**, said twice in `resolve.py`
    and guarded by a control:

    > *"Set only by a weapon attack ... an implement power whose caster
    > happens to hold a sword stamps nothing here, so a rider inside that
    > attack inherits `""` rather than claiming the sword in the other
    > hand."*

    and `drivers.swung_weapon` asserts that negative from the other side.
    So a modifier gated on which implement was used can never fire for the
    only attacks these properties apply to.

    **Gating on "is an implement power" instead would be wrong, not
    approximate.** A character may carry two implements, and the ki focus
    table forbids the collapse outright -- *"you cannot channel properties
    from more than one superior ki focus during the same attack"*. So the
    loose gate would pay a superior implement's properties through a
    different implement, which is the kind of both-halves-legal
    over-generosity nothing reports.

    **That key landed (`#1609`) and ten of the thirteen are paid.**
    `resolve._implement_for` stamps an `implement` key on the attack
    context, the damage context, `dsl._stretched`'s and the
    forced-movement one, and as a plain attribute on `AttackResult`.
    `equipment.superior_properties` reads the words off
    `Weapon.properties` -- never a chargen table, since
    `engine -> chargen` is zero -- and lays one gated `Mod` each:

    | property | key |
    |---|---|
    | accurate | `attack` +1 |
    | deadly | `damage` +1 |
    | undeniable / unerring / unstoppable | `attack` +1, keyed on the defence |
    | energized (type) | `damage` +2, keyed on the damage type |
    | empowered crit | `crit_damage`, **rolled** 1d10 |
    | distant | `range` +2 |
    | reaching | `reach` +1 |
    | forceful | `forcing` +1 |

    `forcing` and not `forced`: the first is the shover's key read on
    `ev.source`, the second is the shoved creature resisting. Laid from
    `turns.arm_traits` after its passes and idempotent by label, because
    `#1182` measured 9 of 18 draws arming twice.

    **What is left is the three that fire on a hit** -- `shielding`
    (+1 shield bonus to AC and Reflex to SONT), `mobile` (shift as a minor
    before the end of your turn) and `blinking` (concealment to SONT after
    a teleportation power). They want a `Hit` subscription and a duration
    rather than a gated modifier, which is a different shape; the half
    they needed from the engine -- the implement on `AttackResult` -- is
    already there. Seven of the 35 armable implements carry one.

    `drivers.superior_properties` holds the arms, including the one the
    printed scope line is really about: the rider pays through **that**
    implement and not through another.

    **And the ki focuses are a second mechanism, not more of the same.**
    `Psionic Power` p151 prints *"You cannot use multiple properties at
    the same time ... Before you make an attack, you decide which superior
    ki focus property you will use"* -- one per attack, chosen, where a
    PHB3 implement's simply apply. `chargen.KI_FOCUS_ONE_AT_A_TIME` names
    the eight so whoever writes the readers does not flatten the two.
    #1561, #1581."""


@power("f2783", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True,
       proficiency=("w3603", "w3604", "w3607",
                    "w3606"))
def f2783(c: Cast) -> None:
    """Four named weapons and nothing else. The whole benefit is the
    grant, it lands when the character is built, and nothing is left for
    a fight -- which is what `out_of_combat` says."""


@power("f2870", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3607", "w3603", "w3608"))
def f2870(c: Cast) -> None:
    """All three groups now, and the grant is header data. `c.as_implement`
    writes the fact onto the weapon in hand, which is what the printed
    sentence is about."""
    gear = _gear(c)
    if gear is not None and any(
        w.group in ("axe", "hammer", "pick") for w in gear.held
    ):
        c.as_implement(on=c.me)


@power("f2725", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2725(c: Cast) -> None:
    """Standing as a minor action is the half `c.grant_action` actually
    understands -- it takes `shift` and `stand` and eats anything else.

    **The forced-movement half is written.** `c.resist_forced` takes a `when=`,
    and the gate is asked at the moment of the shove rather than at arming, which
    is the whole point: the companion's adjacency changes every round and writing
    it in when the feat armed would freeze it.

    **And the stand is gated now, by the same argument `f2242` records.**
    `c.grant_action("stand", MINOR)` is one `c.bonus` under the key
    `"stand as minor"`, and the reader is `query.granted_actions`, which
    totals that key through `Mods.total(m.what, {})`. An empty ctx is not
    an absent gate -- `Mod.applies` still calls the predicate with it -- so
    a `when=` that reads the **board** rather than the ctx is consulted
    every time the action menu is built, which is exactly when "if your
    companion is adjacent to you" has to be asked. Granting it for the
    whole fight paid while the companion was across the room.

    **The carrier is written out rather than reached through
    `c.grant_action`**, which takes no gate; `"stand"` is in
    `actions.GRANTABLE`, which is the half that verb raises over, and the
    key is built off `MINOR.value` so it tracks the enum `actions._granted`
    partitions on. The gate belongs on the `Mod` rather than the `Effect`,
    so there is no door here that does not go through `c.bonus`.

    **Only the reducing half.** The card offers "either increase or reduce", and a
    choice between two signs is not a modifier -- it is a decision somebody makes
    per shove, and `c.may` cannot be asked from inside a gate that `Mods.total`
    evaluates. Reducing is the half a creature always wants when it is being
    shoved, so it is the half that is right to take unasked."""
    me = c.me

    def beside_the_companion(ctx: dict[str, Any]) -> bool:
        pet = c.companion()
        return pet is not None and c.adjacent(pet)

    c.bonus(f"stand as {MINOR.value}", 1, on=me, until=When.ENCOUNTER,
            kind=c.ref, when=beside_the_companion)
    c.resist_forced(
        2, on=me, until=When.ENCOUNTER, when=beside_the_companion,
    )


@power("f2726", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2726(c: Cast) -> None:
    """The size test is `Size.order` -- `Size` is a `StrEnum`, so a bare
    `>` sorts the words.

    **What this card actually buys is the size exception, and the old note
    had it as the action.** Mounting is a move action by the general rule,
    so there was never a cost here to cheapen; `c.grant_action("mount")`
    would be close to a no-op. The printed gift is riding a companion of
    **your own size** where the rule demands strictly larger -- so the row
    lays `c.rideable` on the companion and `query.may_ride` reads it,
    which is the same facility the two monster rows write from the other
    end. #749.

    The ride stays, because the card says you can ride it; the standing
    permission is what makes the menu offer it again after a dismount."""
    beast = c.companion()
    if beast is None:
        return
    mine, theirs = c.size_of(c.me), c.size_of(beast)
    if theirs.order >= mine.order and theirs.order >= Size.MEDIUM.order:
        c.rideable(sizes=(mine,), on=beast)
        c.ride(on=beast)


@power("f2868", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, lambda w, me, ev: ev.actor == me,
                  "you take your second wind"))
def f2868(c: Cast) -> None:
    """Decline the hit points your second wind would restore; an ally
    within 5 squares regains that many instead.

    `SecondWind` was always the moment -- the note below has said so for
    as long as the row existed -- and the trade is now sayable.
    `c.forgo_second_wind_heal` records the refusal on the creature and
    `Cast.second_wind` asks before it heals, because the row that declines
    is a **standing trait** and the second wind is taken by the action
    menu: there is no call here for it to pass an argument to. #740.

    `ev.healed` is what the surge was **worth**, not what this creature
    kept, which is exactly the number the card hands over -- so the ally's
    half reads the announcement and needs no second arithmetic.

    **Not a choice per use, and that is a narrowing the row owns.** The
    card says "you *can* choose"; this declines for the whole encounter
    once armed. The per-use decision would mean a `c.choose` inside
    `Cast.second_wind`, which is the one implementation every door comes
    through, and that is a larger change than this card justifies.

    Why `c.pre_empt` was never the answer, kept from the old note: that
    verb keys on a **row ref** and the row being changed has to read the
    clause with `c.instead_of`. Second wind is not a row. #739 is the other
    half of the symbol this one was split from.

    **`AT_WILL`, not `ENCOUNTER`, and `lint` caught the difference.** A
    triggered trait declared `ENCOUNTER` is spent on its first firing, and
    this card prints no limit of its own -- the once-per-fight bound is
    the second wind's, counted in `Powers`. The row carried `ENCOUNTER`
    for as long as it carried a marker, where `lint` does not look;
    un-marking it is what audited the header."""
    me = c.me
    c.forgo_second_wind_heal(on=me)
    worth = getattr(c.trigger, "healed", 0)
    if worth <= 0:
        return
    friends = [a for a in c.within(5, side="ally") if a != me]
    if friends:
        c.heal(worth, on=c.choose(friends, f"{c.ref}: which ally is healed"))


@power("f2845", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2845(c: Cast) -> None:
    """Splash damage equal to the ongoing damage a failed save leaves
    standing.

    **The number was recoverable all along.** `SavingThrow` carries no
    `Effect`, but `against=str(eff)` and that rendering opens with
    `e<id>` (`durations.Effect.__str__`), so it names one live hold
    uniquely: matching it against the list on the roller hands the object
    back and `eff.ongoing[0]` is the burn. `f305b` reaches the effect it
    was saved against the same way. `Effects.save` announces the throw
    *before* it acts on the outcome, so the hold is still standing here.

    `eff.source` is what says "ongoing damage from one of **your**
    attacks" -- without it an ally's burn would splash too, which is the
    control this row would otherwise have none of.

    **`side="other"`, not `"any"`.** The circle is centred on the creature
    that failed, and `"any"` is every creature on the board -- so it would
    offer the roller as its own neighbour.

    The watcher is deliberately unscoped: the creature rolling the save is
    an enemy, not the character. `c.watch`'s `on=` names who holds the
    trait and never which events it hears.
    """
    me = c.me
    # Nobody takes a feat mid-fight, so the `f651` question is settled once
    # while the trait arms -- the convention this whole tail follows.
    extra = 5 if c.feat(PLAGUE_FEAT) else 0

    def splash(ev: SavingThrow) -> None:
        if ev.saved:
            return
        eff = next(
            (e for e in c.world.effects.of(ev.actor) if str(e) == ev.against),
            None,
        )
        if eff is None or eff.ongoing is None or eff.source != me:
            return
        near = c.within(1, of=ev.actor, side="other")
        # The card says "one creature", which includes the character and
        # its own allies -- so the pool stays wide and the *order* is what
        # answers for a headless run. Unsorted, the first option was the
        # caster standing next to the burning enemy, and the feat splashed
        # its own holder every time. Stable, so enemies keep board order.
        mine = set(c.enemies())
        who = c.choose(
            sorted(near, key=lambda n: n not in mine),
            f"{c.ref}: who the burn splashes onto",
        )
        if who is not None:
            c.flat(
                eff.ongoing[0] + extra,
                dtypes=(DamageType.FIRE, DamageType.NECROTIC),
                on=who,
            )

    c.watch(SavingThrow, splash, until=When.ENCOUNTER)


@power("f2858", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2858(c: Cast) -> None:
    """Your own half plays, read off the type the effect carries.

    **Re-pointed, and the old premise was half right in the direction
    that matters.** It said *"'When you grant an ally a saving throw' has
    no announcement: `c.save` rolls one and says nothing about who asked
    for it"*. It says which **row** now: `#672` put `granted_via` on
    `SavingThrow` and in the modifier context `durations.save` builds, so
    a `c.bonus("save", ..., when=)` laid on an ally can gate on the card
    that handed the throw over. There is an announcement, and a door into
    the roll before it is read.

    What is missing is **whose** doing it was. `granted_via` is a ref, and
    two creatures can hold the same row -- so the gate cannot tell a
    throw this character granted from the identical throw an ally granted
    with its own copy, and the +4 would be paid for both. `PowerUsed`
    carries `granted_by` beside `granted_via` for exactly this reason and
    says so in its own docstring: *"neither implies the other"*. The
    saving throw carries only the second half.

    So this names the field rather than a `c.on_granted_save()` watcher:
    the moment is announced, the modifier context is there, and one int
    is the whole of the gap. Laying the bonus is then ordinary -- on each
    ally at arming, the shape the `f651` clause below already has.

    The `f651` half is a penalty on *enemies adjacent to you*, and the
    adjacency is asked inside the gate rather than at arming, because a
    save is rolled at the end of a turn and by then everybody has moved.
    A creature that joins the fight later is not covered -- the list of
    enemies is read once -- which is the shape every standing aura in
    this file has.
    """
    me = c.me

    def burning(ctx: dict[str, Any]) -> bool:
        # **Reads `dtypes` and keeps `dtype` as the fallback**, which is a
        # correction to this clause rather than only a widening for the new
        # one. `ctx["dtype"]` is `eff.ongoing[1]`, a *single* type, so a
        # burn that deals fire **and** cold read False here whenever cold
        # was the one in that slot -- the row quietly narrower than its card
        # and nothing to say so. The plural key is built beside it by
        # `durations.save` for exactly this reason and its own comment warns
        # of this trap. The fallback stays because the three other save
        # contexts carry `dtype` too and one of them could be the caller.
        kinds = {
            str(getattr(d, "value", d)) for d in (ctx.get("dtypes") or ())
        }
        if not kinds:
            kinds = {str(getattr(ctx.get("dtype"), "value",
                                 ctx.get("dtype") or ""))}
        return bool(kinds & {"fire", "necrotic"})

    c.bonus("save", 4, on=me, until=When.ENCOUNTER, kind="feat", when=burning)

    # *"Whenever you grant an ally a saving throw against ongoing fire
    # damage or ongoing necrotic damage, your ally makes the saving throw
    # with a +4 power bonus."*
    #
    # **`granted_by` and not `granted_via`, which is the whole of what was
    # missing.** The ref cannot say whose grant it was -- an ally holding
    # its own copy of the granting row produces an identical
    # `granted_via`, so the +4 would be paid for a throw this character had
    # nothing to do with. `PowerUsed` has carried this pair for the same
    # reason since `#672` and the saving throw carried only half of it.
    #
    # `kind="power"` and not `"feat"`: the card prints two different bonus
    # words in two sentences, and they stack with each other.
    #
    # The gate asks at save time rather than at arming, the shape the
    # `f651` clause below already has -- the bonus sits on the ally all
    # fight and pays only on a throw this character handed over.
    def granted_by_me(ctx: dict[str, Any]) -> bool:
        return burning(ctx) and ctx["granted_by"] == me

    for ally in c.allies():
        c.bonus("save", 4, on=ally, until=When.ENCOUNTER, kind="power",
                when=granted_by_me)

    if not c.feat(PLAGUE_FEAT):
        return

    def near_me(ctx: dict[str, Any]) -> bool:
        who = ctx.get("actor")
        return burning(ctx) and who is not None and c.adjacent(to=who)

    with c.credit("f651"):
        for foe in c.enemies():
            c.penalty("save", 2, on=foe, until=When.ENCOUNTER, when=near_me)


@power("f2840", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2840(c: Cast) -> None:
    """The jump half is an Athletics check, and `f651` only lengthens
    the jump. The saving throw against a fall is a real one and is
    written, gated on the label -- and that is the half the feat
    raises."""
    c.bonus(
        "save", 6 if c.feat(PLAGUE_FEAT) else 4,
        on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: "fall" in str(ctx.get("label", "")).lower(),
    )


# -- not a fight ------------------------------------------------------------


@power("f2717", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2717(c: Cast) -> None:
    """A Stealth check made to stay hidden outdoors. A check."""


@power("f2718", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f2718(c: Cast) -> None:
    """The Perception bonus is written -- `skill:perception` is a key the
    engine really does consult, and `kind="feat"` is the word the card
    prints.

    **The opening hide is written too, and the marker's premise had
    lapsed.** It said *"`World.terrain` is initialised to an empty set in
    `ecs` and **nothing anywhere ever adds a word to it**"*, which was true
    of `terrain.dress` and is no longer true of the fight path:
    `story.run.ground` does `world.terrain |= set(scene.terrain)` and is
    called from `run.py`, which then tells the table *"riders that only
    apply in that sort of place are live"*. `"outdoors"` is one of
    `cast.TERRAIN_WORDS`' eighteen words.

    Both halves of the printed condition are asked, in the order the card
    states them: outdoors, and any cover or concealment. **Any** of either,
    which is looser than the ordinary hide action -- `actions._hiding`
    wants superior cover or total concealment -- and that laxity is what
    the feat is for, so `c.hide(check=True)` is handed the Stealth check
    rather than the action being borrowed.

    On `InitiativeRolled` because the card says *"when you make an
    initiative check"*, which is one moment per fight; `once=True` would be
    redundant against that and is left off so the watch reads as the event
    it is.
    """
    c.bonus("skill:perception", 2, on=c.me, until=When.ENCOUNTER, kind="feat")

    def sheltered() -> bool:
        """Any cover or concealment from any enemy, which is the degree
        the card names."""
        if query.concealment_of(c.world, c.me):
            return True
        return any(
            query.cover_between(c.world, foe, c.me)
            for foe in query.enemies(c.world, c.me)
        )

    def opening(ev: InitiativeRolled) -> None:
        if getattr(ev, "actor", 0) != c.me:
            return
        if c.terrain("outdoors") and sheltered():
            c.hide(check=True)

    c.watch(InitiativeRolled, opening, until=When.ENCOUNTER, on=c.me,
            label=c.ref)


@power("f2728", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2728(c: Cast) -> None:
    """One skill standing in for another, and a language."""


@power("f2835", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2835(c: Cast) -> None:
    """One skill standing in for another, on traps and locks."""


@power("f2836", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2836(c: Cast) -> None:
    """A skill bonus counted in languages known."""


@power("f2867", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2867(c: Cast) -> None:
    """Two rituals and the cost of performing them."""


@power("f2869", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2869(c: Cast) -> None:
    """Checks made to notice things. Not a fight."""


@power("f2878", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2878(c: Cast) -> None:
    """A ritual, and a skill standing in for another to perform it."""


@power("f2882", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2882(c: Cast) -> None:
    """Two social skills and a disguise. The `f651` clause only raises
    the same two skill bonuses, so it is as inert as the rest of the
    row -- a marker on it would have said a combat clause was missing
    when none was printed."""


@power("f2888", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2888(c: Cast) -> None:
    """A Diplomacy bonus that climbs and then collapses. All of it is a
    conversation."""
