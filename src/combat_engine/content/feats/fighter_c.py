"""Fighter feats, the third batch.

`fighter.py` and `fighter_b.py` hold the first two. This one finishes the
class, and it is three families again.

**The rest of the weapon-style pairs.** Ten more of the lesser/greater
rows `fighter_b.py` started, and the `Associated Powers:` lists resolve
to refs now, so `among`, `hit_with_one_of` and `used_one_of` from
`styles.py` say the clause outright. Every lesser one also prints a
skill bonus that is *not* gated on the weapon, so those rows are traits
with a `c.watch` for the triggered half rather than declared triggers --
a body under `on=Trigger(...)` never lays a standing modifier at all.
The greater ones mostly end in "in place of a melee basic attack",
which is still `c.as_basic(ref)`.

**The racial riders.** Eleven rows keyed to a race. Where the racial
power arrives as a ref -- `p2483`, `p2484`, `p1448`, `p1831` -- it is
ordinary; where the page names it in prose it is not ours to find, and
`c.racial_row()` is the gap. Two of these rows were marked for a name
the spec now carries, so trust the spec over the note beside the row:
`f2409` waited on a breath the ETL had already resolved to `p1448`.

**`c.expend_row()` is no longer half of that pair**, which this
paragraph used to say: it exists, and `f2472` is re-aimed off it. What
is left in that row is the row to charge, not the charging.

**The mark.** Three rows change the number a marked creature pays for
leaving you out of its attack, and **the symbol this paragraph named is
spent.** It said `resolve._mark_penalty` returns a hard-coded -2 that
nothing reaches, so the deepening rows were a second stacking modifier
waiting on `c.mark_penalty()`. `_mark_penalty` reads the number off each
marker through `query.granted_amount` now, so `f2411` and `f2456` say
what the mark is worth with `c.change_amount` and name nothing. `f2440`
is the one still refused, for the half that never moved: its number is
counted afresh at each swing and a granted amount is decided when it is
laid.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DEX,
    ENCOUNTER,
    FORT,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    WILL,
    ActionType,
    Cast,
    Condition,
    Gear,
    Hit,
    Keyword,
    Miss,
    Ranged,
    Relation,
    RelationSet,
    SecondWind,
    Trigger,
    When,
    World,
    about_me,
    power,
)
from combat_engine.engine.components import Position
from combat_engine.engine.dsl import get
from combat_engine.engine.events import Moved, PowerResolved, PowerUsed
from combat_engine.engine.grid import distance, neighbours
from combat_engine.engine.query import (
    enemies,
    has_combat_advantage,
    moved_this_action,
    power_moves,
    swung,
)
from combat_engine.engine.resolve import MARK_PENALTY as MARK_KEY

from .styles import among, longer_shift_on_a_martial_hit

#: **A standing clause and a triggered one on the same card.** The
#: dispatcher only reaches a no-action row when its declared trigger
#: fires, so a row that also has to be *true* from the start of the
#: fight -- "you can use this in place of a melee basic attack" is --
#: is never armed. Those rows keep the printed Trigger as text and
#: answer it with `c.watch`, the shape `p7419` already uses.
#: A racial power the page names in prose rather than by ref, and the
#: paying half -- `c.expended` reads what has gone and nothing spends.
RACIAL = ("c.racial_row()", "c.expend_row()")
#: **Retired.** `resolve._mark_penalty` read a hard-coded -2 and took no
#: modifier; it asks each marker what its mark is worth now, through
#: `query.granted_amount`, so `f2411` and `f2456` say 3 and `f1398`'s mark
#: half is written. Kept as a comment rather than deleted because three
#: rows' docstrings argue against the shape it stood for.
#:
#: The key those rows name is `resolve.MARK_PENALTY`, imported at the top
#: of this file as `MARK_KEY` so a content row spells it one way.

_STUNNING = ("dazed", "stunned")

#: The three conditions `f2364` and `f2365` buy a defence against, as
#: `Condition` members, because that is what `resolve`'s attack context
#: carries under `"conditions"` -- `query.power_conditions` reads them off
#: the attacking row's own body.
#:
#: The printed sentence is *"any attack that would immobilize, restrain,
#: or slow you"*, and these are the three members for exactly those words.
_WOULD_HOLD = frozenset({
    Condition.IMMOBILIZED, Condition.RESTRAINED, Condition.SLOWED,
})


# -- reading the grip -------------------------------------------------------
#
# The same two helpers `fighter_b.py` defines, repeated for the reason the
# files are separate at all, plus a third: half of this batch names a
# weapon rather than a group, and a weapon is its `ref`.


def _holding(c: Cast, *groups: str) -> bool:
    """Is the caster swinging one of these weapon groups?"""
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    return any(w.group in groups for w in gear.melee)


def _grip(c: Cast, *groups: str, hands: int) -> bool:
    """One of those groups, held in that many hands."""
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    return any(
        w.group in groups and w.two_handed == (hands == 2)
        for w in gear.melee
    )


def _named(c: Cast, *refs: str) -> bool:
    """One of these weapons by ref.

    "A longsword, a rapier, or a short sword" is not a group and not a
    property -- it is three rows of the weapon table -- so `c.wielding`,
    which asks the group, the category and the properties, cannot answer
    it. `Weapon.ref` can, and `chargen` spells them `w:<slug>`.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    return any(w.ref in refs for w in gear.melee)


def _with_property(c: Cast, group: str, prop: str) -> bool:
    """A weapon of that group carrying that printed property."""
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    return any(
        w.group == group and prop in w.properties for w in gear.melee
    )


def _one_hand_free(c: Cast) -> bool:
    """A weapon in one hand and nothing in the other.

    `Gear` has no hands, but it has everything a hand is made of: a
    shield or a second weapon fills the other one, and a two-handed
    weapon fills both. "Or grabbing a creature" needs no separate test --
    a grab occupies a hand that was already empty.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None or gear.shield or gear.two_weapon:
        return False
    main = gear.main
    return main is not None and not main.two_handed


def _beside_me(c: Cast, foe: int) -> Any:
    """A free square next to the caster that `foe` can reach in one step.

    "Slide that enemy 1 square to a square adjacent to you" names the
    destination, and a slide with no `to=` is the decider's free choice
    -- which duly slides things away. `c.slide` takes `to=`; this is
    what to hand it.
    """
    mine = c.world.get(c.me, Position)
    his = c.world.get(foe, Position)
    if mine is None or his is None:
        return None
    for sq in neighbours(mine.square):
        if (
            distance(sq, his.square) <= 1
            and c.world.grid.passable(sq)
            and c.world.grid.occupant(sq) is None
        ):
            return sq
    return None


# -- predicates -------------------------------------------------------------


def _i_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me


def _i_crit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and ev.critical


def _i_hit_with_martial(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    p = get(ev.power)
    return ev.attacker == me and p is not None and Keyword.MARTIAL in p.keywords


def _i_hit_with_martial_encounter(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    p = get(ev.power)
    return (
        ev.attacker == me
        and p is not None
        and p.usage is ENCOUNTER
        and Keyword.MARTIAL in p.keywords
    )


def _i_used(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


def _i_crit_with_a_fighter_attack(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """"A critical hit with a c3 attack power" -- c3 is this file's class,
    which the feat's own gate reads as "class fighter".

    `p.attack is not None` is the "attack power" half and it is not
    redundant: `p.cls == "fighter"` is true of the utility rows too, and
    one of them could in principle be the power a crit is credited to
    through a grant."""
    p = get(ev.power)
    return (
        ev.attacker == me
        and ev.critical
        and p is not None
        and p.cls == "fighter"
        and p.attack is not None
    )


def _missed_me_in_melee(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    p = get(ev.power)
    return ev.target == me and p is not None and p.reach.kind == "melee"


# -- the style pairs --------------------------------------------------------
#
# Each associated list is written out beside the row that uses it, as
# `styles.py` asks: two feats printed as a pair almost never share one.


@power("f2356", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2356(c: Cast) -> None:
    """The skill bonus is not gated on the weapon and the push is, so
    this is a trait with a watch rather than a declared trigger: a body
    under `on=` runs only when the trigger fires, and the skill bonus
    would never be laid at all."""
    me = c.me
    c.bonus("skill:intimidate", 2, kind="feat", on=me, until=When.ENCOUNTER)

    def on_hit(ev: Any) -> None:
        if (
            ev.attacker == me
            and ev.power in ("p992", "p1063")
            and _grip(c, "polearm", "spear", hands=2)
        ):
            c.push(1, on=ev.target)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER, waits=True)


@power("f2358", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit an enemy with an attack power")
def f2358(c: Cast) -> None:
    """Any attack power for the AC bonus, not the associated ones --
    that list belongs to the second benefit, the substitution."""
    if not _grip(c, "polearm", "spear", hands=2):
        return
    c.as_basic("p608", "p4320", window="challenge")

    def on_hit(ev: Any) -> None:
        if _i_hit(c.world, c.me, ev) and _grip(c, "polearm", "spear", hands=2):
            c.bonus(AC, 1, kind="feat", on=c.me, until=When.EONT)

    c.watch(Hit, on_hit, on=c.me, until=When.ENCOUNTER)


@power("f2359", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2359(c: Cast) -> None:
    """A skill bonus, and three named rows that may hit Reflex instead of
    AC.
    **The defence was never header-only.** `resolve.roll` reads
    `vs = declared.vs`, so an interrupt may move it -- what cannot is an
    *ordinary* listener, which runs after the resolve callback has read the
    field. That distinction is the whole of `c.attacks_defence`, and is
    almost certainly how twelve rows concluded the engine could not do
    this. #509.
    """
    c.bonus("skill:acrobatics", 2, kind="feat", on=c.me, until=When.ENCOUNTER)
    c.attacks_defence(
        REF, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") in ("p2104", "p10733", "p10593"),
    )


@power("f2360", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2360(c: Cast) -> None:
    """The damage half is a standing modifier with two named rows. The
    other clause lengthens every shift by 1 until the end of a turn in
    which a martial encounter or daily power of yours hit.

    **The note this replaces said "lengthens a shift by 1", and that is
    not what the card says.** It reads as a standing extension, and the
    printed clause is triggered -- by a hit, during your turn, expiring
    at the end of it. Writing the standing version would have been a
    strictly better feat than the one on the page. The marker named a
    missing verb and the docstring beside it had the mechanic wrong,
    which is the pattern worth noticing: the symbol was honest, the prose
    was the stale part.

    `styles.longer_shift_on_a_martial_hit` holds it, because the same
    sentence is printed on `ranger_b.f2361` and `rogue_b.f2362` -- one
    card per class. The weapon gate is this file's `_holding` and is
    passed in, since each file rewrites that one on purpose."""
    picked = among("p2109", "p1018")
    c.bonus(
        "damage", 2, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: picked(ctx) and _holding(c, "light blade"),
    )
    longer_shift_on_a_martial_hit(c, lambda: _holding(c, "light blade"))


@power("f2363", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2363(c: Cast) -> None:
    """A blanket -1 to the target's saving throws: the card narrows it to
    nothing, so no `when=` gate on the save's conditions."""
    me = c.me
    c.bonus("skill:intimidate", 2, kind="feat", on=me, until=When.ENCOUNTER)

    def on_hit(ev: Any) -> None:
        if (
            ev.attacker == me
            and ev.power in ("p2099", "p315")
            and _grip(c, "axe", "hammer", "pick", hands=2)
        ):
            c.penalty("save", 1, on=ev.target, until=When.EONT)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@power("f2364", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2364(c: Cast) -> None:
    """Both clauses play. The defence bonus is the one that was owed.

    *"A +2 bonus to all defences ... against any attack that **would**
    immobilize, restrain or slow you"* -- a defence is settled before the
    attacking body has run, so there is nothing on the board to test. The
    marker named that precisely: the **saving-throw** context has carried
    a `conditions` frozenset all along and the attack context did not.

    `query.power_conditions` is the answer and it is read off the
    attacking row's **body** with an `ast` walk, which is
    `query.power_moves`' technique and `#1093`'s: no `Power` field says
    which conditions a row imposes, because they are all applied from the
    body. `resolve`'s attack context carries it under the same key and
    type the saving-throw one uses. 3,300 of the declared rows name a
    condition that way, 532 of them immobilising and 668 slowing, so the
    gate has a real set to match.

    **A floor rather than an answer, and that is the safe direction
    here.** A body applying a condition through a *helper* is invisible
    to the walk, so this can say a row immobilises and cannot prove one
    does not -- a missed row loses a bonus it should have had, where the
    other direction would hand one out against an attack that was never
    going to immobilise anybody.

    The grip is re-checked **in the gate** rather than only at arming:
    the card reads *"when you are attacking with a two-handed axe..."*,
    and a character who swaps weapons mid-fight should stop getting it.
    That is also why the hold is `When.ENCOUNTER` rather than the printed
    *"until the end of your next turn"* -- that window is relative to an
    attack this trait cannot see from arming, and the grip gate is the
    narrowing a standing trait can actually express. The substitution
    below is laid standing under the same gate, so the two halves agree.

    `f2365` in `feats/warlord_c.py` is the same printed clause one class
    over and is written the same way; the two go green or red together,
    which is what sharing the symbol was for."""
    if _grip(c, "axe", "hammer", "pick", hands=2):
        for defence in (AC, FORT, REF, WILL):
            c.bonus(defence, 2, on=c.me, until=When.ENCOUNTER,
                    when=lambda ctx: bool(
                        _WOULD_HOLD & ctx.get("conditions", frozenset()))
                    and _grip(c, "axe", "hammer", "pick", hands=2))
        c.as_basic("p622", "p608", window="challenge")


@power("f2366", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2366(c: Cast) -> None:
    """A skill bonus, and four named rows that may hit Fortitude instead of
    AC.
    **The defence was never header-only.** `resolve.roll` reads
    `vs = declared.vs`, so an interrupt may move it -- what cannot is an
    *ordinary* listener, which runs after the resolve callback has read the
    field. That distinction is the whole of `c.attacks_defence`, and is
    almost certainly how twelve rows concluded the engine could not do
    this. #509.
    """
    c.bonus("skill:endurance", 2, kind="feat", on=c.me, until=When.ENCOUNTER)
    c.attacks_defence(
        FORT, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power")
        in ("p4541", "p2248", "p10592", "p10472"),
    )


@power("f2370", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit an enemy with a martial power",
       on=Trigger(Hit, _i_hit_with_martial, "you hit with a martial power", creature=True))
def f2370(c: Cast) -> None:
    """The saving throw's context carries the conditions the effect it is
    against holds, which is what makes "effects that daze or stun" a
    narrowing rather than a blanket penalty -- the same read `f364`
    makes.

    **The keyword half is written, in the two powers rather than here.**
    `Keyword.INVIGORATING` reached the enum with the 13 powers that print
    it, and "the power gains the invigorating keyword" is a grant on *this
    creature's* copy of a named row -- which a header cannot say, because
    a row's keywords are one tuple shared by everybody who holds it. So
    `p622` and `p1428` each ask `c.feat("f2370")` and call
    `c.counts_as_keyword` on themselves, which is #550's convention and
    puts the grant at the moment it has to be true: before the roll, where
    `f758`'s +1 reads it.

    Laid from here it could not have worked at all. This row carries a
    declared trigger, so its body runs only *after* a hit -- too late for
    the attack that just happened, and `c.watch` instead would have meant
    giving up the trigger. The four powers above heroic on the same
    Associated Powers line are not imported and get nothing, which is
    `_associated_refs`' own rule about never gating on an absent row.

    `AT_WILL`: the card says "whenever" and prints no limit, and a
    triggered row declared `ENCOUNTER` is refused after its first
    firing (#210), so this laid one penalty a fight."""
    if not _grip(c, "hammer", "flail", "mace", hands=1):
        return
    c.penalty(
        "save", 2, on=c.trigger.target, until=When.EONT,
        when=lambda ctx: any(
            str(x.value) in _STUNNING for x in ctx.get("conditions", ())
        ),
    )


@power("f2371", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2371(c: Cast) -> None:
    """"+1 to damage for each enemy adjacent to you", counted per swing.

    A modifier carries a number decided when it is laid, which is why
    this was marked -- but it also carries a gate that is asked afresh
    at every roll, and **untyped bonuses add**. So the count is eight
    +1s, the k-th of them gated on "at least k enemies beside you", and
    their sum is the count. Eight because eight squares touch a medium
    creature and each adjacent enemy stands in one of them, so the
    ladder cannot be short.
    """
    me = c.me
    c.bonus("skill:endurance", 2, kind="feat", on=me, until=When.ENCOUNTER)
    picked = among("p1505", "p10472", "p1063")

    def at_least(k: int):  # noqa: ANN202
        def gate(ctx: dict[str, Any]) -> bool:
            if not picked(ctx) or not _with_property(c, "heavy blade", "versatile"):
                return False
            beside = [f for f in enemies(c.world, me) if c.adjacent_to(me, f)]
            return len(beside) >= k

        return gate

    for k in range(1, 9):
        c.bonus("damage", 1, on=me, until=When.ENCOUNTER, when=at_least(k))


@power("f2374", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2374(c: Cast) -> None:
    """"They don't gain the +2 for having combat advantage" is the
    printed sentence `c.no_advantage` says, narrowed to the enemies
    standing next to you -- and its `when=` is handed the attacker,
    which is the creature the narrowing is about."""
    me = c.me
    if not _with_property(c, "heavy blade", "versatile"):
        return
    c.as_basic("p200", "p1019", window="challenge")
    c.no_advantage(
        on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("attacker") is not None
            and c.adjacent_to(me, ctx["attacker"])
        ),
    )


@power("f2375", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2375(c: Cast) -> None:
    """"All defenses", so all four, and a penalty takes no `kind`."""
    me = c.me
    c.bonus("skill:intimidate", 2, kind="feat", on=me, until=When.ENCOUNTER)

    def on_hit(ev: Any) -> None:
        if (
            ev.attacker == me
            and ev.power in ("p4541", "p2620")
            and _grip(c, "hammer", "mace", hands=2)
        ):
            for defence in (AC, FORT, REF, WILL):
                c.penalty(defence, 1, on=ev.target, until=When.EONT)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@power("f2376", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2376(c: Cast) -> None:
    """"A critical hit on a roll of 19-20" is one off the crit floor, and
    `resolve.attack` reads `crit_range` off the attacker's modifiers with
    the attack context -- so the charge is an ordinary gate."""
    if not _grip(c, "hammer", "mace", hands=2):
        return
    c.as_basic("p622", "p1428", window="charge")
    c.bonus(
        "crit_range", 1, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("charge", False),
    )


@power("f2379", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2379(c: Cast) -> None:
    """"When you **use** a power to attack an enemy granting combat
    advantage" -- so `PowerUsed`, which fires before the body and carries
    the targets it has already chosen, and the board is asked for the
    advantage while the grant is still standing."""
    me = c.me
    c.bonus("skill:acrobatics", 2, kind="feat", on=me, until=When.ENCOUNTER)
    blades = ("w3610", "w3620", "w3611")

    def on_use(ev: Any) -> None:
        if ev.actor != me or ev.power not in ("p2105", "p653"):
            return
        if not _named(c, *blades):
            return
        if any(has_combat_advantage(c.world, me, t) for t in ev.targets):
            for defence in (AC, REF):
                c.bonus(defence, 1, on=me, until=When.SONT)

    c.watch(PowerUsed, on_use, on=me, until=When.ENCOUNTER)


@power("f2381", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit against an enemy")
def f2381(c: Cast) -> None:
    """Every enemy beside the one you crit, and not that one: the card
    says "each enemy adjacent to that enemy"."""
    if not _named(c, "w3610", "w3620", "w3611"):
        return
    c.as_basic("p634", "p1428", window="opportunity")

    def on_crit(ev: Any) -> None:
        if not _i_crit(c.world, c.me, ev):
            return
        foe = ev.target
        for other in enemies(c.world, c.me):
            if other != foe and c.adjacent_to(foe, other):
                c.mark(on=other, until=When.EONT)

    c.watch(Hit, on_crit, on=c.me, until=When.ENCOUNTER)


@power("f2382", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2382(c: Cast) -> None:
    """The destination is named, so the slide is given `to=`; a slide
    with a free choice of square drags enemies away from you, which is
    the opposite of what a flail is printed as doing."""
    me = c.me
    c.bonus("skill:intimidate", 2, kind="feat", on=me, until=When.ENCOUNTER)

    def on_hit(ev: Any) -> None:
        if (
            ev.attacker != me
            or ev.power not in ("p1505", "p997", "p1063")
            or not _holding(c, "flail")
        ):
            return
        square = _beside_me(c, ev.target)
        if square is not None:
            c.slide(1, on=ev.target, to=square)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER, waits=True)


@power("f2383", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit an enemy with a martial power",
       on=Trigger(Hit, _i_hit, "you hit", creature=True))
def f2383(c: Cast) -> None:
    """Two clauses off one hit, and they are gated differently -- the
    first on any martial power, the second on the two associated rows.

    The shift is watched on `Moved` rather than `MoveStart`, because the
    payment is for having shifted and `Moved` is the event that carries
    `kind_` *and* has happened. `once=True`: one payment, however often
    it moves.
    """
    if not _holding(c, "flail"):
        return
    foe = c.trigger.target
    p = get(c.trigger.power)
    hurt = c.dex_mod
    if p is not None and Keyword.MARTIAL in p.keywords:

        def on_move(ev: Any) -> None:
            if ev.actor == foe and getattr(ev, "kind_", "") == "shift":
                c.flat(hurt, on=foe)

        c.watch(Moved, on_move, on=foe, until=When.EONT, once=True)
    if c.trigger.power in ("p2176", "p1428"):
        c.slowed(on=foe, until=When.EONT)


# -- the grip, the shield and the grab --------------------------------------


@power("f2399", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2399(c: Cast) -> None:
    """A **shield** bonus without a shield, which is the printed type and
    therefore what it has to be -- it does not stack with a real one.
    Asked per attack rather than latched, because a hand that fills ends
    it the moment it matters."""
    me = c.me
    for defence in (AC, REF):
        c.bonus(
            defence, 1, kind="shield", on=me, until=When.ENCOUNTER,
            when=lambda ctx: _one_hand_free(c),
        )


@power("f2400", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2400(c: Cast) -> None:
    """Raises two damage dice: one named weapon to a d8, and a bare fist to a
    d6. **Both are written now.**

    The fist was the dropped clause and the reason is worth keeping, because
    the clause looked writable and the first attempt was wrong: the `unarmed`
    group holds three weapons and every one is a *better* fist than a bare
    one, so raising the **group** to a d6 lowered a monk's strike from its d8
    -- the opposite of what the card says.

    `w:unarmed` is a d4 fist now rather than the monk's strike under a generic
    ref (#282), so the clause aims at that one ref and leaves the monk's
    strike and the gauntlet alone. By ref, never by group, for exactly the
    reason above."""
    c.weapon_dice("1d8", ref="w3635", on=c.me)
    c.weapon_dice("1d6", ref="w3678", on=c.me)


@power("f2427", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2427(c: Cast) -> None:
    """The two halves of the printed line are read at two different
    moments, and the old note that "there is no roll to crit with" was
    stale: `c.grab_attempt` rolls Strength against Reflex as_ `"grab"`
    and `resolve` stamps that onto the `Hit`, so the manoeuvre is asked
    outright.

    The other half -- a martial power that *allows* a grab -- is data
    nowhere: no header field says a row's attack can grab. So it is read
    off the consequence instead. `c.grab` is applied from the body after
    the `Hit` is announced, so the crit is already remembered when the
    `GRABBED_BY` relation lands, and the effect's label names the row
    that laid it -- which is what keeps a crit in round 1 from paying out
    on an unrelated grab in round 5.

    The narrowing that buys: a power permitting a grab nobody takes pays
    nothing. `Power.grabs` is what would close that, and `f2478` carries
    it -- a miss has no consequence to read.
    """
    me = c.me
    crit: dict[int, str] = {}

    def on_crit(ev: Any) -> None:
        if not _i_crit(c.world, me, ev):
            return
        if getattr(ev, "as_", "") == "grab":
            c.prone(on=ev.target)
        elif _i_hit_with_martial(c.world, me, ev):
            crit[ev.target] = ev.power

    def on_grab(ev: Any) -> None:
        ref = crit.get(ev.target)
        if ref is None or ev.kind_ is not Relation.GRABBED_BY or ev.source != me:
            return
        for effect in c.world.effects.of(ev.target):
            held = any(
                k is Relation.GRABBED_BY and s == me for k, s, _t in effect.relations
            )
            if held and effect.label.startswith(ref):
                del crit[ev.target]
                c.prone(on=ev.target)
                return

    c.watch(Hit, on_crit, on=me, until=When.ENCOUNTER, waits=True)
    c.watch(RelationSet, on_grab, on=me, until=When.ENCOUNTER)


@power("f2432", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2432(c: Cast) -> None:
    """`grab_vs_fort` is read off the *grabber* by `escape.attempt`, which
    is the only creature the printed line is about: any positive value
    measures every attempt against this fighter's Fortitude whichever
    skill the grabbed creature rolls."""
    c.bonus("grab_vs_fort", 1, on=c.me, until=When.ENCOUNTER)


@power("f2478", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2478(c: Cast) -> None:
    """Damage on a **missed** grab. The manoeuvre half is written: a grab
    attempt rolls as_ `"grab"` and `resolve` stamps that onto the `Miss`,
    which is the one attack that is only ever a grab.

    Dropped is the rest of the phrase -- a martial power that would have
    grabbed on a hit. `f2427` reads that off the grab landing, and here
    nothing lands, so there is no consequence to read the permission
    from; no header field declares that a row's attack can grab, which
    is the symbol.

    **`c.flat`, not `c.damage(0, ...)`, and that was a live overpayment.**
    `c.damage` adds `_enhancement()` to its flat argument, which is right
    for a card's own damage line and wrong for a named number: measured on
    an `audit.board` caster with a +3 weapon and a Dexterity modifier of 3,
    a missed grab paid **6**. The printed clause is "damage equal to your
    Dexterity modifier", so it is 3 at any enhancement -- and `c.flat` is
    the verb for a figure the page names. A miss that is not a grab still
    pays nothing, which is the control.
    """
    me = c.me

    def on_miss(ev: Any) -> None:
        """*"Whenever you miss an enemy with an attack that would allow
        you to grab it."*

        **Two ways an attack allows a grab, and only one was asked.** A
        grab *manoeuvre* is stamped `as_="grab"` by `resolve` and is the
        attack that is only ever a grab. The other is a **power whose hit
        line grabs** -- the rest of the printed phrase, and the half that
        carried the marker: nothing landed, so there is no grab to read
        the permission from.
        `Power.grabs` is that reader, derived from the body rather than
        declared, and 274 declared attack rows answer it. #1526.
        """
        if ev.attacker != me or ev.target not in enemies(c.world, me):
            return
        declared = get(getattr(ev, "power", "") or "")
        if (getattr(ev, "as_", "") != "grab"
                and not (declared is not None and declared.grabs)):
            return
        c.flat(c.dex_mod, on=ev.target)

    c.watch(Miss, on_miss, on=me, until=When.ENCOUNTER)


# -- the mark ---------------------------------------------------------------


@power("f2411", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2411(c: Cast) -> None:
    """-3 for being marked instead of -2, said as the number and not as a
    difference beside it.

    **The old shape was an approximation and its note said so.** It laid an
    extra 1 on every enemy, gated on being marked, because
    `resolve._mark_penalty` "charges the 2 already and returns a constant".
    Two things that could not say:

    * **"instead".** The engine *waives* its 2 when the marker is caught in
      the same attack -- the mark is for leaving your marker out, not for
      being marked -- and a separate 1 laid on the victim knows nothing
      about that, so a burst that included the marker still charged the 1
      on its other targets;
    * and a second marker's mark would have added a second 1.

    The number is readable now. `_mark_penalty` asks each marker what its
    mark is worth, through `query.granted_amount`, so this says 3 once and
    the waiver and the "worse of two markers" rule both keep working.

    One hold on the **marker**, not one per enemy, which is what "enemies
    marked by you" means: the fact is about who did the marking.

    The grip is read in the gate rather than at arming, because a fighter
    may draw or sheathe mid-fight and the card says "while you are
    wielding"."""
    c.change_amount(
        MARK_KEY, 3, on=c.me, until=When.ENCOUNTER,
        when=lambda _ctx: _named(c, "w3610") or _holding(c, "spear"),
    )


@power("f2440", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f2440(c: Cast) -> None:
    """"-2 or the number of enemies adjacent to you, whichever is worse."

    **Half the old marker is spent and the other half is re-aimed.** It
    named two gaps:

    * *"the penalty replaces the engine's constant 2 rather than adding to
      it"* -- not a gap any more. `resolve._mark_penalty` reads the number
      off the marker through `query.granted_amount`, so a feat says what
      the mark is worth and "replaces" is what saying it means.
      `f1398`, `f2411` and `f2456` are written against that;
    * *"the number is counted afresh at each swing where a modifier carries
      one decided when it is laid"* -- still true, and still the whole of
      what is left. `c.change_amount` takes an `int`.

    So the symbol is `c.change_amount(compute=)` rather than
    `c.bonus(compute=)`: the number this row wants is the *granted amount*
    the mark hands out, not a modifier on a roll, and those are two
    different stores with two different readers. `Mod.roll` is the
    precedent for a figure decided at read time -- "roll a d6 and add it as
    a power bonus" -- so the shape exists one store over.

    The rest is writable and waiting on only that: `_mark_penalty` passes
    `{"attacker": <the creature swinging>}` now, which is the key a gate
    needs for "an **adjacent** enemy that is marked by you".

    **And there is a route that needs no new parameter, left untaken
    twice over.** `query.granted_amount` returns `max(laid)` over every
    entry whose gate passes, and its default is *a fallback, not a
    floor* -- so a run of entries at 3, 4, 5 ... each gated on "the
    attacker is adjacent to me **and** at least that many enemies are
    adjacent to me" comes out as the printed `max(2, N)` exactly, with the
    un-gated default 2 covering N of 0, 1 and 2.

    It is not taken because of what it costs and who owns it:

    * it is one effect per rung on the fighter for the whole encounter,
      six where the card means one number -- so the effect list, the
      wire and every audit verdict read as six modifiers rather than a
      penalty that was looked up;
    * it is a table in a body, and the rung set is bounded only by the
      8 squares around a Medium creature, which is a fact about the grid
      and not about this card;
    * **`scripts/drivers.py` pins this marker.** `aid_grants` asserts
      `REGISTRY["f2440"].unfinished == ("c.change_amount(compute=)",)`
      outright, so clearing it here reds an instrument, and `scripts/`
      belongs to no component and is not an authoring agent's to edit.

    So the symbol stood and the ladder was recorded rather than written.
    **`compute=` is the one that landed**, for the reason the note gives
    above: the count changes as the fight moves, and six rungs would each
    be a number fixed when the trait went up.

    `query.granted_amount` resolves the callable at each read, the way
    `Mods.total` resolves `Mod.roll` -- one store and one reader, so the
    two kinds cannot drift. The "whichever is worse" is done **here**,
    not by the reader: `granted_amount` takes the maximum of what is
    laid and would otherwise return the bare count, so a single enemy
    adjacent would read 1 where the card prints 2."""
    me = c.me

    def worse_of_two() -> int:
        # "-2 or the number of enemies adjacent to you, whichever is
        # worse." Counted at the swing rather than at arming, which is
        # the whole of what `compute=` is for.
        return max(2, len(c.within(1, of=me, side="enemy")))

    c.change_amount(MARK_KEY, compute=worse_of_two, on=me)


@power("f2412", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2412(c: Cast) -> None:
    """"Does not provoke from enemies **you have marked**", and only on "the
    **first square**" of the move. Both halves are askable.

    The marked half is a question about `ctx["actor"]`, the creature that would
    swing, and the mark is a relation this `Cast` can read -- `c.marked`
    defaults `by=` to the caster, which is the printed "you have marked".

    **The square is `query.moved_this_action`, which already counts it.** The
    old note here said the step "is not on the context at all" and asked for a
    field on the window; neither was needed. `movement.walk` zeroes
    `Movement.went` at the top of every move action and increments it *after*
    `step` returns, and `step` opens the opportunity window while the mover is
    still standing in the square it is leaving -- so `went == 0` inside the
    veto is exactly "this is the first square of the movement". The counter was
    built for the printed Stealth rule (#784) and `turns` also clears it at the
    top of a turn, so a creature that has not moved reads 0 rather than last
    turn's number.

    Measured on an `audit.board` walk: leaving the marked enemy's reach on the
    first square reads `went=0` and is waived; staying beside it and leaving on
    the second reads `went=1` and is not. Two unmarked enemies on the same walk
    are never waived.

    Only the three provoking kinds reach this -- `movement._SAFE` exempts
    shifts, teleports and every forced move -- and walks, charges and runs all
    go through `movement.walk`, so the counter they read is their own."""
    c.no_provoke(
        on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: str(ctx.get("why", "")) == "moved away"
        and moved_this_action(c.world, c.me) == 0
        and c.marked(on=ctx.get("actor")),
    )


@power("f2421", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2421(c: Cast) -> None:
    """High crit is an extra weapon die on a critical, and at heroic that
    is the whole of it -- `crit_damage` is the rolled modifier
    `resolve.deal_damage` reads in the crit branch, which is where a
    magic weapon's "+1d6 per plus" already lives.

    The mace is read once, when the trait arms; the mark is read per
    blow, because that is the half that changes.
    """
    me = c.me
    gear = c.world.get(me, Gear)
    mace = next((w for w in gear.melee if w.ref == "w3596"), None) if gear else None
    if mace is None:
        return
    c.bonus(
        "crit_damage", 0, dice=mace.damage, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("target") is not None and c.marked(on=ctx["target"], by=me)
        ),
    )


@power("f2470", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit with a c3 attack power",
       on=Trigger(Hit, _i_crit_with_a_fighter_attack, "you crit with c3"))
def f2470(c: Cast) -> None:
    """Marks every enemy within the range of a racial telepathy.

    The marker said "the radius is a racial trait the engine does not
    carry, and guessing a number would be a feat of whatever size I
    picked" -- right not to guess, and the radius is carried now:
    `rt:r46-t2` lays it and `c.in_telepathy` reads it. The gate is race
    r46, which is the race that prints it, so the number always arrives
    from the trait rather than from here. #665.

    `usage=AT_WILL` rather than the `ENCOUNTER` the row was declared
    with: the card puts no budget on it and `ENCOUNTER` would have
    refused every crit after the first. The row was never fired before,
    so the wrong usage cost nothing until now.

    "You can mark" is taken as marking. A mark on an enemy is never
    worse for the fighter, and the alternative is a decision point the
    AI policy has no question to ask at."""
    for foe in c.in_telepathy(side="enemy"):
        c.mark(on=foe, until=When.EONT)


@power("f2476", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit a creature with an opportunity attack",
       on=Trigger(Hit, _i_hit, "you hit", creature=True))
def f2476(c: Cast) -> None:
    """`getattr` on `opportunity`: `resolve.attack` sets it after the
    fact as a plain attribute rather than as a field of `Hit`."""
    if getattr(c.trigger, "opportunity", False):
        c.prone(on=c.trigger.target)


# -- the racial riders ------------------------------------------------------


@power("f2401", level=1, cls="", usage=AT_WILL, action=ActionType.FREE,
       reach=PERSONAL, target=SELF)
def f2401(c: Cast) -> None:
    """Spends `p7546` to mark your neighbours instead. Both halves are
    sayable now: the spec gives the ref, and `c.expend_row` takes the
    use without running the row -- which *is* the printed "this effect
    replaces the power's normal effect".

    The enemies are gathered by hand rather than declared as the
    header's targets, because the payment has to happen once for the
    whole row and a target-shaped header runs the body once each."""
    if not c.expend_row("p7546"):
        return
    for foe in c.within(1, side="enemy"):
        c.mark(on=foe, until=When.EONT)


@power("f2404", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit a creature marked by you with a melee attack",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.attacker == me and w.relations.holds(Relation.MARKED_BY, me, ev.target)
       ), "you hit a creature marked by you", creature=True))
def f2404(c: Cast) -> None:
    """Uses `p1831` as a free action after hitting a marked creature.

    "Melee" is asked in the body: `Hit` carries only the ref, so the reach
    comes off the row in the registry.

    "Using p1831 in this way doesn't provoke opportunity attacks" is written:
    `c.no_provoke` takes a `when=` now, so the waiver is an equality on the ref
    `ctx["why"]` carries rather than the blanket one, which would have covered
    every use of the power instead of this one.

    Laid for `When.EOT` rather than the encounter, which is as close as the
    context gets to "in this way": the waiver is armed at the moment the free
    use is about to happen and expires with the turn, so an ordinary use of
    `p1831` on a later turn provokes as it should."""
    from combat_engine.engine import get as _get

    ev = c.trigger
    row = _get(getattr(ev, "power", ""))
    if row is None or row.reach_of(0).kind != "melee":
        return
    victim = getattr(ev, "target", None)
    if victim is None:
        return
    # Armed immediately before the free use and gone with the turn, which is as
    # close as the context gets to "in this way": an ordinary use of the row on a
    # later turn still provokes.
    c.no_provoke(
        on=c.me, until=When.EOT,
        when=lambda ctx: str(ctx.get("why", "")).split(" ", 1)[0] == "p1831",
    )
    c.use_power("p1831", on=victim)


@power("f2409", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2409(c: Cast) -> None:
    """Extra damage on `p1448` against creatures marked by you.

    The row was marked for a racial power named in prose; the spec
    carries the ref now, and with it the whole benefit is one gated
    modifier -- the damage context holds both the power and the target,
    which is all the printed sentence asks about.
    """
    me = c.me
    c.bonus(
        "damage", c.str_mod, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("power") == "p1448"
            and ctx.get("target") is not None
            and c.marked(on=ctx["target"], by=me)
        ),
    )


@power("f2438", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p2483",
       on=Trigger(PowerUsed, _i_used("p2483"), "you use p2483"))
def f2438(c: Cast) -> None:
    """"+4 instead of +2", written as the difference for the same reason
    `f2411` is: `p2483` lays its own +2 and this raises it against the
    creatures you marked. Both are untyped and untyped bonuses add, so
    the two come to the printed 4.

    "While you are under the effect of" is read as the encounter the
    power was used in -- `p2483`'s own line lasts until the end of it.
    """
    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("target") is not None and c.marked(on=ctx["target"], by=me)
        ),
    )


def _rerolled(result: object) -> object:
    """`Cast.reroll_attack` reads `.result` off an event; here the result is
    what we have.

    `PowerResolved.rolls` is a list of `AttackResult` where every other
    caller is answering an `AttackRolled` and passes that. So this wraps one
    result in the smallest thing carrying the attribute the verb reads,
    rather than widening `reroll_attack` to take a result directly and
    giving it two ways to be called. `ctx` comes along because the verb
    reads it for the reroll-gated modifiers three rows print, and an absent
    one silently skips them. #1314.
    """
    from types import SimpleNamespace

    return SimpleNamespace(result=result, ctx=getattr(result, "ctx", None))


def _reliable_whiff(world: World, me: int, ev: PowerResolved) -> bool:
    """"When you miss every target with a reliable power."

    Both halves off the event: `PowerResolved.rolls` is every
    `AttackResult` the use made, so *"miss every target"* is no roll having
    hit, and `Keyword.RELIABLE` is on the power's header -- the same
    keyword `dsl.use` already reads to refund a missed daily.

    `bool(ev.rolls)` first, because a use that rolled nothing missed
    nothing: an Effect-only power resolving would otherwise satisfy
    "every roll missed" vacuously and spend the racial power for it.
    """
    from combat_engine.engine.dsl import get

    if ev.actor != me or not ev.rolls:
        return False
    if any(getattr(roll, "hit", False) for roll in ev.rolls):
        return False
    row = get(getattr(ev, "power", ""))
    return row is not None and Keyword.RELIABLE in (row.keywords or ())


@power("f2448", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you miss every target with a reliable power",
       on=Trigger(PowerResolved, _reliable_whiff,
                  "you miss every target with a reliable power"))
def f2448(c: Cast) -> None:
    """Spends the racial power to reroll every attack roll of a use that
    missed everything. Two of the three holds had already gone, and the
    third was named wrong: **the condition is askable.** `PowerResolved`
    carries every `AttackResult`, so "missed every target" is
    `bool(ev.rolls) and not any(r.hit for r in ev.rolls)` -- written
    three times over in the tree.

    It is the reroll that cannot move there. By `PowerResolved` every
    miss has resolved, so a roll turned into a hit lands no damage and
    no rider, and `c.reroll_attack` reaches only the single attack on
    `c.trigger`. Re-aimed at the symbol `i1675p1` and `p10354` already
    carry. Written on `Miss` instead it would spend a daily racial power
    on the first roll of a use whose other rolls may yet hit, so the row
    stays refused rather than wrong.

    **Re-pointed: this was never a parameter.** `c.reroll_attack(rolls=)`
    read as "let it take a set of rolls", and taking the set is the easy
    half. All three rows that wore it trigger on `PowerResolved`, by which
    point every miss has already been resolved -- so a roll turned into a
    hit buys **no damage and no rider**, and the row would have reported
    finished while paying nothing. What is wanted is to *replay* what each
    new number lands, which is a re-resolution and belongs in `resolve`.
    #775.

    **Re-checked against the three rows now sharing the symbol.** `i1676p1`
    wants the narrowest version -- the miss half of a resolved use
    *un-applied* -- and this row wants the widest: new numbers for every
    attack roll and whatever those land. They are the same facility at two
    settings, reaching back into a use that has finished resolving, so one
    symbol is right and splitting it would give four rows two markers that
    could never go green independently.

    Nothing else is owed. "Reliable" is `Keyword.RELIABLE`, which
    `dsl.use` already reads to refund a missed power, and "missed every
    target" is `PowerResolved`'s roll list -- so the trigger is writable
    the day the replay exists.

    **Written, and one claim above is wrong.** `#1314`'s triage had this
    row needing an *undo* as well as the redo, on the ground that it
    rerolls hits where `p10354` and `i1675p1` reroll only misses. Read the
    trigger again: *"when you miss **every** target"*. Every roll it
    rerolls is a miss, because that is the condition for the row firing at
    all -- so there is nothing landed to take back and the redo alone
    finishes it, exactly as it finishes the other two. The paragraph above
    was right that the three are one facility at one setting.

    So: `c.expend_row` pays the printed cost, `c.reroll_attack(ev=)`
    rewrites each number, and `resolve.replay` applies the ones that now
    hit. `#1314`.

    **`AT_WILL`, not `ENCOUNTER`, and the linter caught me.** A triggered
    trait declared `ENCOUNTER` is spent on its first firing, and this card
    prints no such limit -- the only thing it costs is the racial power,
    which `c.expend_row("p6186")` spends and which has its own usage. So a
    per-encounter cap here would be a second limit the page does not give,
    and it would silently stop the feat working for the rest of the fight.

    Found by `lint.py`'s whole-tree structural walk on a wide sweep, not by
    `lint.py <file>` -- which passed. Worth knowing: a per-file lint does
    not ask this question.

    **The cost is paid first and only once**, before any rerolling: the
    card spends the racial power *to* reroll, so a row that rerolled and
    then failed to pay would be a free reroll, and one that paid per roll
    would charge a burst several times for one printed sentence."""
    ev = c.trigger
    if ev is None:
        return
    from combat_engine.engine.resolve import replay

    if not c.expend_row("p6186"):
        return
    ref = getattr(ev, "power", "")
    for roll in list(getattr(ev, "rolls", ())):
        if not c.reroll_attack(keep="new", ev=_rerolled(roll)):
            continue
        if roll.hit and roll.target:
            replay(c.world, c.me, ref, roll.target, roll)


@power("f2456", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p2484",
       on=Trigger(PowerUsed, _i_used("p2484"), "you use p2484"))
def f2456(c: Cast) -> None:
    """-3 while the racial power is up, said as the number. `f2411`'s note
    has the argument; this is the same change for the same reason.

    The duration is the card's: "while you are under the effect of your
    `p2484`" is the power's own hold, so this runs to the end of the
    encounter and the gate reads whether that hold still stands rather
    than racing it."""
    me = c.me
    c.change_amount(
        MARK_KEY, 3, on=me, until=When.ENCOUNTER,
        when=lambda _ctx: bool(c.suffering("p2484", by=me, include_self=True)),
    )


@power("f2472", level=1, cls="", usage=ENCOUNTER, action=ActionType.MINOR,
       reach=Ranged(10), target=ONE_CREATURE, no_provoke=True)
def f2472(c: Cast) -> None:
    """A minor action rather than a trait, which is what the card prints.
    The mark and the range are ordinary; `c.expend_row` charges the price.

    **The marker said there was no ref to expend, and there is.** It read
    *"the cantrip is granted by `rt:r20-t2` and the grant names it in
    prose, so there is no ref to expend"*. The ref is **`p1217`** -- a
    declared `power` row, *Wizard Utility, At-Will, Ranged 10* -- and what
    was actually true is the narrower thing: the *grant* did not cite it.
    Found by reading `rt:r20-t2`'s spec against the localisation rather
    than by trusting this note, which is how the three specs on `#1604`
    turned up in the same pass.

    **Two premises had to go stale together, and today both did.** The old
    note's reasoning was sound: `rt:r20-t2` was `_inert` because every
    cantrip in the tree was `out_of_combat`, so no use existed to spend and
    the bookkeeping had nothing to stop. `p1217` lost that flag when
    `c.aim_at` landed (`#1597`), the trait now really grants a counted use
    with `grant_row(uses=1)`, and `c.expend_row` spends it.

    **No facility was needed, and `c.expend_row`'s own docstring says
    why.** It already handles exactly this collision: *"a row held through
    a counted grant spends the GRANT's use"*, checked before the at-will
    refusal, because `rt:r6-t3` borrows an at-will under a printed
    *"as an encounter power"* and `f3045` pays with that allowance. `p1217`
    is at-will and its allowance here is the grant's, which is the same
    case by the same route -- so `c.racial_row()` was a symbol for a tie
    two existing verbs make.

    **The `False` return is the printed Requirement and is checked.** A
    wizard of this race already knows `p1217`, so `c.grant_row` returns
    `None` for it, no allowance exists, and `c.expend_row` returns False --
    the feat then refuses rather than marking for free. That is right: the
    card buys the mark with *"the use granted by your racial trait"*, and a
    wizard's own at-will copy is not that use.

    **"This use does not provoke opportunity attacks" is `no_provoke=True`,
    a header field.** `dsl.provokes_for` reads it ahead of `reach_of`, so a
    `Ranged(10)` minor opens no window at all -- which is the printed line
    and is also what the cantrip would have done.

    Marked until the end of your next turn, which is `When.EONT`, and
    `ONE_CREATURE` is already `Target("enemy", 1)` -- the card's "one
    enemy" needs no narrowing."""
    if not c.expend_row("p1217"):
        return
    c.mark(until=When.EONT)


@power("f2475", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2475(c: Cast) -> None:
    """The grip talent pays in either hand.

    `cf:fighter-weaponmaster-f3` is declared now, and two of its six
    legs are the +1 this widens: it asks whether the weapon in hand
    matches the build's handedness and pays only then. So the whole of
    this feat is the same +1 laid for the *other* handedness -- untyped
    like the feature's own, and gated the same way, so the two can
    never both pay on one swing and the fighter is +1 either way round.

    The build is asked rather than assumed: the four legs that are not
    a grip talent have no +1 to widen, and laying one would be inventing
    a feature this character does not have.
    """
    me = c.me
    if not (c.build("great-weapon") or c.build("guardian")):
        return
    two_handed = c.build("great-weapon")

    def other_hand(ctx: dict[str, Any]) -> bool:
        declared = get(str(ctx.get("power", "")))
        if declared is None or Keyword.WEAPON not in declared.keywords:
            return False
        held = swung(c.world, me, ctx)
        return held is not None and held.two_handed != two_handed

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="untyped",
            when=other_hand)


def _i_used_a_moving_fighter_attack(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """`f2791`'s moment: a fighter ATTACK power of mine that moves me.

    Three tests where the row used to make one, and the two it was missing
    are the two the card prints.

    **"Attack power"** -- `_i_used_a_fighter_row` checks `p.cls ==
    "fighter"` alone, and the sibling `_i_crit_with_a_fighter_attack`'s own
    note says why that is not enough: *"`p.cls == 'fighter'` is true of the
    utility rows too"*.

    **"That allows you to move"** -- `query.power_moves`, which reads the
    row's body as an `ast` for a bare `c.shift`, `c.move` or `c.teleport`.
    That is the clause this row carried as `dropped`.
    """
    p = get(ev.power)
    return (ev.actor == me
            and p is not None
            and p.cls == "fighter"
            and p.attack is not None
            and power_moves(ev.power))


@power("f2791", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use a fighter attack power that allows you to move",
       on=Trigger(PowerUsed, _i_used_a_moving_fighter_attack,
                  "you use a fighter attack power that moves you"))
def f2791(c: Cast) -> None:
    """`PowerUsed` fires before the body, which is what makes this
    reachable at all -- the movement the card is about happens inside
    that body, so the waiver has to be standing before it runs.

    **"A power that allows you to move" is written now, and the note that
    argued against writing it was right about the tree and wrong about
    the date.** It read: `Power` carries 44 declared fields and none says
    a row moves its user -- still true -- and then ruled out reading the
    body, because `chargen._does_more_than_damage` *"splits on the
    substring `"c."` and misclassifies 460 of 23,068 bodies (#1093)"*.

    `#1093` is what **fixed** that reader. It walks an `ast` now, and its
    docstring records all three bugs the substring version had. So the
    objection was about an implementation that no longer exists, and the
    technique it rejected is the one this clause wanted.

    `query.power_moves` is that read: a bare `c.shift`, `c.move` or
    `c.teleport` in the row's body, which are the three verbs defaulting
    `who=` to the caster. **476 of 4,412 power rows** answer True, so the
    gate is discriminating rather than decorative.

    Its limit is the one the reader states: a row that moves its user
    through a *helper* is invisible, so this is a floor. That is the right
    direction here -- a missed row loses a waiver it should have had,
    where a false positive hands one out.

    **The other half of the over-reach is still here and is the smaller
    one**: the waiver covers movement later in the turn that is not the
    power's. Narrowing it needs an effect ended off `PowerResolved`, and
    the row is no further from the card for it, so it is left whole and
    the `until=When.EOT` says how long.

    And the predicate gained the **"attack power"** test it never had:
    `p.cls == "fighter"` is true of the utility rows too, which this
    file's own `_i_crit_with_a_fighter_attack` says in as many words.
    """
    c.ignores_difficult(on=c.me, until=When.EOT)


# -- the last of the style pairs --------------------------------------------


@power("f2709", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an enemy misses you with a melee attack")
def f2709(c: Cast) -> None:
    """"High crit" is a printed property and `Weapon.properties` is
    where the printed properties live, so the weapon question is the
    same read `versatile` gets."""
    if not _with_property(c, "heavy blade", "high crit"):
        return
    c.as_basic("p200", "p1018", window="challenge")

    def on_miss(ev: Any) -> None:
        if _missed_me_in_melee(c.world, c.me, ev) and _with_property(
            c, "heavy blade", "high crit"
        ):
            c.shift(1)

    c.watch(Miss, on_miss, on=c.me, until=When.ENCOUNTER, waits=True)


@power("f2714", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2714(c: Cast) -> None:
    """Both halves are standing, so this is a plain trait -- no watch."""
    me = c.me
    c.bonus("skill:athletics", 2, kind="feat", on=me, until=When.ENCOUNTER)
    picked = among("p992", "p1063")
    c.bonus(
        "crit_range", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: picked(ctx) and _grip(c, "heavy blade", hands=2),
    )


@power("f2715", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2715(c: Cast) -> None:
    """The greater feat of the pair prints only the one benefit, and it
    is the same one over a different list -- so it is a second
    `crit_range` modifier rather than a wider one. Untyped, and they add,
    which is the reading that makes the greater feat worth taking with
    the lesser."""
    picked = among("p1019", "p2106")
    c.bonus(
        "crit_range", 1, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: picked(ctx) and _grip(c, "heavy blade", hands=2),
    )


@power("f2801", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2801(c: Cast) -> None:
    """"Hit **or** miss", so both events are watched; watching one of
    them would look finished and fire half as often."""
    me = c.me
    c.bonus("skill:acrobatics", 2, kind="feat", on=me, until=When.ENCOUNTER)
    blades = ("w3609", "w3668")

    def on_swing(ev: Any) -> None:
        if (
            ev.attacker == me
            and ev.power in ("p2104", "p10592")
            and _named(c, *blades)
        ):
            c.shift(1)

    c.watch(Hit, on_swing, on=me, until=When.ENCOUNTER, waits=True)
    c.watch(Miss, on_swing, on=me, until=When.ENCOUNTER, waits=True)


@power("f2802", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a martial encounter attack power",
       on=Trigger(Hit, _i_hit_with_martial_encounter,
                  "you hit with a martial encounter power"))
def f2802(c: Cast) -> None:
    """Step away, then drag the target back to your side.

    The order is the printed one and it matters: the shift is taken
    first, so the square the slide aims at is read after it.

    Declared on `Hit` rather than on the end of the power, which nothing
    announces -- so a power that hits two creatures runs this twice
    where the card says "one target you hit".

    **The other benefit -- slide instead of push -- is written into the
    two associated powers**, `p10492` and `p2466`, gated on `c.feat` there
    exactly as #550 says. Both hard-coded `c.push`, which is what the old
    `c.forgo_push()` marker was really naming, and both now read the shove
    through `c.instead_of` as well, so the door the marker wanted is open
    for anything that registers against those refs.

    **Not `c.pre_empt` from here, and the old note that asked for it was
    wrong about where this body runs.** It proposed a registration per ref
    in this body. This row declares a trigger, so `turns.arm_traits` skips
    it -- deliberately: *"arming it at the start would fire it once, out of
    nowhere, and never again"* -- and the body therefore first runs on a
    `Hit`, after the attack that would have consulted the registration.
    `instead_of` settles on `c.variant`, which `dsl.use` picked before the
    body started, so a registration laid mid-attack is read by nothing.
    Both associated rows are encounter powers, so there is no later use to
    catch it either.

    **And no `implemented_in=`, which is the second trap here.** It would
    be true of one clause and fatal to the other: `audit.py` buckets such a
    row as ELSEWHERE and does not fire it at all, on the reasoning that a
    pointing row "has no part left here to fire". This one does -- the
    shift-and-slide below is its own -- so the pointer would silence a
    working clause. The pair is kept honest by this docstring and by the
    `c.feat("f2802")` gate in each host, not by `lint.py`'s pointer check.

    The second half of the printed sentence -- "1 additional square if the
    power already allows you to slide" -- is moot for both heroic refs:
    neither slides. It is live only for the three above-heroic rows, and
    none of those three is declared in this tree yet.
    """
    if not _named(c, "w3609", "w3668"):
        return
    foe = c.trigger.target
    c.shift(2)
    square = _beside_me(c, foe)
    if square is not None:
        c.slide(2, on=foe, to=square)


# -- the shield ------------------------------------------------------------


@power("f2860", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2860(c: Cast) -> None:
    """"Your shield bonus also applies to Will." `f1741` is the same line
    for Fortitude and the reasoning for `kind="shield"` is there."""
    held = c.shield_bonus()
    if held:
        c.bonus(WILL, held, on=c.me, until=When.ENCOUNTER, kind="shield")


@power("f2861", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with an opportunity attack while using a shield",
       on=Trigger(Hit, _i_hit, "you hit"))
def f2861(c: Cast) -> None:
    """The shield is asked when the blow lands rather than when the trait
    arms, because a shield can be put down mid-fight and this is the
    moment it counts."""
    if getattr(c.trigger, "opportunity", False) and c.wielding("shield"):
        c.grants_advantage(on=c.trigger.target, until=When.EONT)


# -- the arena ---------------------------------------------------------------


@power("f3181", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3181(c: Cast) -> None:
    """`SecondWind` is the moment and the set is stored now.

    **The set was the gap and it is a `chargen` record, not a verb.** What
    the build settled on is `chose:<ref>` on `Build.choices`, written where
    `element:` and `beast:` are written, and `c.with_a_chosen_weapon` asks
    whether *this blow* was struck with one. The old note called it
    `c.chosen_weapon_group()`, which is wrong twice: the card says two
    weapons rather than a group, and the choice cannot be made in a fight.

    **The gate is the weapon actually swung, not the one in hand when the
    trait armed.** `c.draw` takes a stowed weapon up mid-round, so a bonus
    installed on the strength of the opening grip would follow the character
    onto a weapon the build never chose -- and that is also what makes this
    gate falsifiable rather than a condition that cannot be false.

    `AT_WILL` because the row is triggered: this file's own note is that a
    triggered `action=NONE` row spends a use every time it fires, so an
    `ENCOUNTER` one answers once and is inert afterwards. The printed limit
    is on the second wind, not on this.

    The 11th and 21st steps the card prints are paragon and epic."""
    # **Untyped, and `bonuses.py` is what said so.** This carried
    # `kind="feat"` and the card prints no type word at all -- so the bonus
    # would not have stacked with another feat bonus to damage, which is
    # strictly weaker than print. `kind=` is the word the card prints before
    # "bonus" and nothing else.
    c.bonus(
        "damage", c.mod(DEX), on=c.me, until=When.EONT,
        when=lambda ctx: c.with_a_chosen_weapon(ctx),
    )


@power("f3202", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True,
       proficiency=("w3621", "w3650"))
def f3202(c: Cast) -> None:
    """Both clauses are header data, and `f2783` is the template -- *"the
    whole benefit is the grant, it lands when the character is built, and
    nothing is left for a fight."*

    **The grant.** `proficiency=` is read by `chargen.proficiency`, which
    hands the arms over at build time; "you gain proficiency with two
    weapons" has no other moment to happen in. Two superior weapons of the
    group the chassis already swings, because a fighter is proficient with
    every simple and military weapon already and a grant of one of those
    would be a feat that changes nothing. `outfit` then scores them against
    what is in hand, which is how a selected feat reaches the board.

    **"Which become additional arena weapons for you"** follows with no
    second mechanism: the set is the arms held when the character is built,
    so a granted weapon that wins a hand is in it and `f3181` pays out on
    it. One that loses and goes to the belt is not -- and *nothing can
    observe the difference*, because every clause the set feeds pays on
    attacks **with** the weapon and a belt weapon is not swung. The model is
    observationally complete rather than literally complete, which is the
    honest way to put it.

    No body: the row is its header, and `out_of_combat=True` says there is
    nothing left for a fight."""
