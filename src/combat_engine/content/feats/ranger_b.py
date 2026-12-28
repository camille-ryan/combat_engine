"""Ranger feats, the second batch.

`ranger.py` holds the first, and the split that used to run through
this one has closed on both sides. The quarry is nameable --
`cf:ranger-f1` is in these prerequisites and `c.quarry` lays the
relation -- and the beast companion is a creature on the board now, so
the eight rows that talk to one read it with `c.beast()`.

What is new here is the **weapon-style family**, which the ranger shares
with the fighter and the warlord. A style feat's benefit is gated on "a
power associated with this feat", and that list now resolves into refs
-- see `styles.py` and `etl/build._associated_refs`. It was never an
engine gap; the printed list was reaching authors as prose. The greater
feats' second benefit -- standing in for a basic attack -- is
`c.as_basic`, filed under the window the card names. One real gap is
left behind it: `c.rolls_with(ref, ability)`, for the ones that swap
Dexterity in for Strength on named rows. That is **not**
`c.ability_for`, which arrived and answers the different question of
which ability a row's *own* line rolls -- these feats reach into a row
they do not own and change its answer.

`f2384` is the one to read. "It takes damage if it shifts before the end
of your next turn" is a watch laid on the creature that was hit, and
`c.watch` plus `Moved.kind_` say it exactly.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.features.strikers import (
    QUARRY_DICE,
    QUARRY_LABEL,
    pay_extra,
)
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    PERSONAL,
    REF,
    SELF,
    Ability,
    ActionPointSpent,
    ActionType,
    Cast,
    Condition,
    DamageApplied,
    Dropped,
    Gear,
    Hit,
    Keyword,
    Miss,
    Moved,
    PowerResolved,
    PowerUsed,
    Relation,
    Trigger,
    When,
    Window,
    World,
    power,
)
from combat_engine.engine.dsl import get
from combat_engine.engine.events import AttackDeclared
from combat_engine.engine.grid import spread
from combat_engine.engine.query import (
    allies,
    distance_between,
    enemies,
    flanked_by,
    struck_with,
    swung_by,
)

from .styles import (
    among,
    hit_with_one_of,
    longer_shift_on_a_martial_hit,
    used_one_of,
)

# The warlord prints f2325's cover sentence with Strength in it, and the
# trace is the same one. Shared rather than copied: `query.cover_between`
# answers *how much* cover and never *whose*, so the walk that asks the
# second question has to agree with the first call for call.
from .warlord_b import _covering

#: **A standing clause and a triggered one on the same card.** The
#: dispatcher only reaches a no-action row when its declared trigger
#: fires, so a row that also has to be *true* from the start of the
#: fight -- "you can use this in place of a melee basic attack" is --
#: is never armed. Those rows keep the printed Trigger as text and
#: answer it with `c.watch`, the shape `p7419` already uses.
#: …nor change which ability a named row rolls.
ABILITY = ("c.rolls_with(ref, ability)",)
#: **Not an announcement, and this said it was.** It read "nothing
#: announces that the class's extra damage was about to be paid" --
#: `features/strikers.extra_damage` pays with `detail=label` and both
#: damage events carry `detail` and `amount`, so the announcement has
#: always been there. #569 separates what the rows under this symbol
#: actually want; `f807` and `f1232` wanted the once-a-round **latch**,
#: which was private and is `Powers.latched` now. `f1722` is the last
#: row here that needs it, and wants the payout as well as the latch.

#: The conditions f2367 narrows its save penalty to.
_STUNNING = ("dazed", "stunned")


def _is_my_quarry(c: Cast, who: int | None) -> bool:
    """The same question `ranger.py` asks, and the same way -- the
    relation table is the only thing that remembers a quarry."""
    return who is not None and c.world.relations.holds(
        Relation.QUARRY_OF, c.me, who
    )


def _quarry_hurt_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """Did this ranger's quarry just take hit points off it?

    `DamageApplied` rather than `Hit`, because the card says "damages
    you" -- an attack that hits for nothing did not.
    """
    return (
        ev.target == me
        and ev.amount > 0
        and world.relations.holds(Relation.QUARRY_OF, me, ev.source)
    )


def _holding(c: Cast, *groups: str) -> bool:
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    return any(w.group in groups for w in (*gear.melee, *([gear.ranged] if gear.ranged else [])))


def _wields(
    *groups: str, versatile: bool = False, hands: int = 0
) -> Callable[[World, int], bool]:
    """`_holding` as a `(world, eid)` predicate, which is what
    `c.rolls_with(when=)` is handed.

    The style feats gate their whole benefit on what is in hand, and the swap
    has to be re-asked on every roll rather than settled when the feat armed:
    a ranger who sheathes the axe stops having the feat's benefit, and
    `c.rolls_with` is laid once at the start of the fight.
    """

    def holds(world: World, eid: int) -> bool:
        gear = world.get(eid, Gear)
        if gear is None:
            return False
        carried = (*gear.melee, *([gear.ranged] if gear.ranged else []))
        return any(
            w.group in groups
            and (not versatile or "versatile" in w.properties)
            and (not hands or w.two_handed == (hands == 2))
            for w in carried
        )

    return holds


def _martial(p, *, usage=None) -> bool:  # noqa: ANN001
    if p is None or Keyword.MARTIAL not in p.keywords:
        return False
    return usage is None or p.usage in usage


def _my_martial_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and _martial(get(ev.power))


def _my_martial_encounter_miss(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and _martial(get(ev.power), usage=(ENCOUNTER,))


def _my_martial_encounter_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and _martial(get(ev.power), usage=(ENCOUNTER,))


def _i_crit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and ev.critical


def _my_point(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor == me


def _my_ranger_daily_missed_quarry(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """"Whenever you miss with a daily ranger attack against your quarry".

    All three clauses are the card's and none is redundant: a *daily*, a
    *ranger* power, and the quarry as the target. The sibling predicates
    above test the martial keyword instead, which is the wrong question
    here -- this card names the class, not the power source.
    """
    p = get(ev.power)
    return (
        ev.attacker == me
        and p is not None
        and p.cls == "ranger"
        and p.usage is DAILY
        and world.relations.holds(Relation.QUARRY_OF, me, ev.target)
    )


def _hit_quarry_with(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return (
            ev.attacker == me
            and ev.power == ref
            and world.relations.holds(Relation.QUARRY_OF, me, ev.target)
        )

    return when


# -- the quarry half --------------------------------------------------------


@power("f787", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f787(c: Cast) -> None:
    """Cancels the cover and concealment penalty against the quarry.

    **`cover` and `concealment` are not keys the attack context has.**
    `resolve.attack` builds it with `attacker, target, power, advantage,
    opportunity, charge, action_point, ranged, branch, hand` -- so a
    gate reading either was silently false and this waiver never once
    applied. `c.ignore_cover` is the verb, and it writes into the
    `ignore_cover` modifier that `query.cover_waived` actually reads.

    Read off the relation per attack rather than fixed at arming,
    because the quarry moves from creature to creature over a fight.
    """
    c.ignore_cover(
        on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _is_my_quarry(c, ctx.get("target")),
    )


@power("f808", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f808(c: Cast) -> None:
    """"No other creatures within 3 squares of it" -- allies of the
    target and of the caster alike, and the caster itself does not
    count, since the printed line is about the target standing alone
    rather than about who is beside you."""
    from combat_engine.engine.query import distance_between

    me = c.me

    def alone(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        if foe is None or ctx.get("ranged", False):
            return False
        return not any(
            other not in (foe, me)
            and distance_between(c.world, foe, other) <= 3
            for other in (*enemies(c.world, me), *allies(c.world, me))
        )

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, when=alone)


@power("f1232", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you reduce your quarry to 0 hit points",
       on=Trigger(Dropped, lambda w, me, ev: (
           getattr(ev, "source", None) == me
           and w.relations.holds(Relation.QUARRY_OF, me, ev.actor)
       ), "you drop your quarry"))
def f1232(c: Cast) -> None:
    """A new quarry the moment the old one falls, and the class's extra
    damage allowed again against it.

    The nearest enemy, as `cf:ranger-f1` names it, and asked of the player where two
    are as near or a feat lets another count.

    **The second sentence was dropped on a premise that was wrong twice.**
    It read "nothing announces that the extra damage was paid, so 'even if
    you already used it' has no counter to override". The announcement was
    never the question -- and the counter is `Powers.latched` now, so
    `c.unlatch` is the override. #569.

    It had also been filed as "not that gap at all", on the strength of
    this docstring's own first line: the card's *first* sentence is the new
    quarry, and the second is the latch override, word for word what
    `f807` does off an action point.

    **`Window.BEFORE`, and the row is wrong without it.** The card says the
    damage applies on *that* hit, and the striker's own payout is a `Hit`
    watcher -- `features/strikers.extra_damage`, registered on the default
    `Window.AFTER`. An unlatch in the AFTER window arrives after the
    payout has already declined to pay, so the permission would land one
    hit late: spent on whatever the ranger hit next instead of the new
    quarry. The same ordering `p14462` was silently losing.

    Scoped to the new quarry by identity rather than by asking who the
    quarry is at the time: the printed sentence is about *that* creature,
    and a third quarry taken in between must not inherit the permission.

    **`AT_WILL`, and the marker was hiding that.** `lint.py`'s check for a
    triggered trait spent on its first firing skips a row while
    `p.unfinished` -- rightly, since a marked row is refused in play -- so
    taking the marker off is what surfaced the header fault underneath.
    `f807` had the identical one. The card prints no limit of its own: how
    often this can happen is bounded by quarries dying, not by a use.
    """
    from combat_engine.engine.query import nearest_enemy

    me = c.me
    standing = [f for f in enemies(c.world, me) if not _is_my_quarry(c, f)]
    if not standing:
        return
    near = [f for f in nearest_enemy(c.world, me, seen=True) if f in standing]
    fresh = c.whom(near, "who is the new quarry", to="mark", optional=True)
    if fresh is None:
        return
    c.quarry(on=fresh)

    def struck_the_new_one(ev: Any) -> None:
        if ev.attacker == me and ev.target == fresh:
            c.unlatch("cf:ranger-f1")

    c.watch(Hit, struck_the_new_one, until=When.SONT, on=me,
            window=Window.BEFORE, label=f"{c.ref} again")


@power("f2183", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit your quarry with p1448",
       on=Trigger(Hit, _hit_quarry_with("p1448"), "you breathe on your quarry"))
def f2183(c: Cast) -> None:
    foe = c.trigger.target
    c.bonus(
        "attack", 2, on=c.me, until=When.EONT,
        when=lambda ctx: ctx.get("target") == foe,
    )


@power("f1665", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("p8278",))
def f1665(c: Cast) -> None:
    """"When you deal the necrotic damage from your p8278 racial power to
    a target that is also your quarry, each attack that hits that target
    before the end of your next turn also deals extra necrotic damage
    equal to your Constitution modifier."

    **The clause was already right and the trigger could never fire.**
    It read `Trigger(Hit, _hit_quarry_with("p8278"))`, and no `Hit` ever
    carries that ref -- `p8278` is a free action answering a creature
    dropping to 0 hit points and has no attack line. So the body, which
    is a correct `when=`-gated necrotic damage bonus, ran on nothing.

    It is in `p8278`'s body now, armed on the blow that **spends** that
    power's rider: the rider is `once=True`, and `cast.spend_damage`
    ends it on the first `DamageRolled` the holder causes, so that blow
    is the one that "dealt the necrotic damage". `#550`, `#1409`.
    """


@power("f2389", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you spend an action point",
       on=Trigger(ActionPointSpent, _my_point, "you spend an action point"))
def f2389(c: Cast) -> None:
    """"Before or after" is a choice with no way to express the ordering,
    and the point has already been spent by the time this is offered --
    so the shift happens now, which is "before"."""
    c.shift(2)


@power("f815", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f815(c: Cast) -> None:
    """Perception and Stealth during an extended rest. Not a fight."""


# -- the greater style feats whose first benefit is ordinary ----------------


@power("f1309", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit with a two-handed axe")
def f1309(c: Cast) -> None:
    """Splash damage on a crit, and Dexterity in place of Strength on the
    two rows the card names.

    **The declared trigger had to go for the second benefit to exist.** A row
    with `on=Trigger(...)` runs its body only when the trigger fires, so a
    standing swap laid there would arrive after the first critical -- which is
    every roll too late. `turns.arm_traits_of` arms an `action=NONE` row with
    no `on=`, so the row becomes a trait that lays a watch for the crit half
    and the swap for the standing half. `f2328` in this file is the same shape.
    The `trigger=` string stays as the card's own words.

    The swap is gated with `when=` rather than checked once, because it is laid
    at the start of the fight and the axe can be put down later.
    """
    for ref in ("p10609", "p10629"):
        c.rolls_with(ref, Ability.DEX, when=_wields("axe", hands=2))

    def splash(ev: Any) -> None:
        if not _i_crit(c.world, c.me, ev) or not _wields("axe", hands=2)(
            c.world, c.me
        ):
            return
        for foe in enemies(c.world, c.me):
            if c.adjacent(to=foe):
                c.flat(c.dex_mod, on=foe)

    c.watch(Hit, splash, until=When.ENCOUNTER, on=c.me)


@power("f2328", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you miss with a martial encounter power")
def f2328(c: Cast) -> None:
    if not _holding(c, "heavy blade"):
        return
    c.as_basic("p1419", window="charge")

    def on_miss(ev: Any) -> None:
        if not _my_martial_encounter_miss(c.world, c.me, ev):
            return
        if not _holding(c, "heavy blade"):
            return
        foe = ev.target
        c.bonus(
            "attack", 2, on=c.me, until=When.EONT, once=True,
            when=lambda ctx: ctx.get("target") == foe,
        )

    c.watch(Miss, on_miss, on=c.me, until=When.ENCOUNTER)


@power("f2341", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2341(c: Cast) -> None:
    """"Larger than you", so `Size.order` and not `>`: `Size` is a
    `StrEnum` and a bare comparison sorts the words alphabetically."""
    me = c.me
    if _holding(c, "spear"):
        c.as_basic("p4403", "p4386", window="charge")
    mine = c.size_of(me)
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            _holding(c, "spear")
            and ctx.get("target") is not None
            and c.size_of(ctx["target"]).order > mine.order
        ),
    )


@power("f2346", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit")
def f2346(c: Cast) -> None:
    if not _holding(c, "flail", "mace"):
        return
    c.as_basic("p10627", "p10611", window="charge")

    def on_crit(ev: Any) -> None:
        if _i_crit(c.world, c.me, ev) and _holding(c, "flail", "mace"):
            c.push(1, on=ev.target)

    c.watch(Hit, on_crit, on=c.me, until=When.ENCOUNTER, waits=True)


@power("f2349", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a martial encounter power")
def f2349(c: Cast) -> None:
    me = c.me
    gear = c.world.get(me, Gear)
    if gear is not None and any(
        w.group in ("axe", "hammer", "mace") and "versatile" in w.properties
        for w in gear.melee
    ):
        c.as_basic("p4404", "p855", window="charge")

    def on_hit(ev: Any) -> None:
        if not _my_martial_encounter_hit(c.world, me, ev) or not struck_with(
                c.world, me, ev, "axe", "hammer", "mace", prop="versatile"):
            return
        for friend in [a for a in allies(c.world, me) if a != me]:
            c.bonus(
                AC, 2, on=friend, until=When.EONT, kind="feat",
                when=lambda ctx, f=friend: c.adjacent_to(f, me),
            )

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@power("f2367", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, trigger="you hit with a martial power",
       on=Trigger(Hit, _my_martial_hit, "you hit"))
def f2367(c: Cast) -> None:
    """A save penalty narrowed to two conditions. The saving throw's
    context carries the conditions the effect holds, which is what makes
    the narrowing sayable rather than a blanket penalty."""
    if not struck_with(c.world, c.me, c.trigger, "hammer", "flail", "mace", hands=1):
        return
    c.penalty(
        "save", 2, on=c.trigger.target, until=When.EONT,
        when=lambda ctx: any(
            str(x.value) in _STUNNING for x in ctx.get("conditions", ())
        ),
    )


@power("f2373", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2373(c: Cast) -> None:
    """Takes the combat-advantage bonus away from adjacent enemies.

    Written as a penalty that exactly cancels it rather than as a
    suppression, because combat advantage is worked out inside
    `resolve.attack` and reaches the modifiers only as the `advantage`
    key -- so the place to answer it is the same context that carries
    it.

    The second benefit is the ability swap on the two rows the card names, and
    this row needed no restructuring for it: it declares no trigger, so it is
    armed as a trait and its body runs once at the start of the fight.
    """
    for ref in ("p848", "p4387"):
        c.rolls_with(
            ref, Ability.DEX, when=_wields("heavy blade", versatile=True)
        )
    me = c.me
    gear = c.world.get(me, Gear)
    if gear is None or not any(
        w.of_group("heavy blade") and "versatile" in w.properties
        for w in gear.melee
    ):
        return
    for foe in enemies(c.world, me):
        c.penalty(
            "attack", 2, on=foe, until=When.ENCOUNTER,
            when=lambda ctx, f=foe: (
                ctx.get("advantage", False)
                and ctx.get("target") == me
                and c.adjacent(to=f)
            ),
        )


@power("f2384", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a martial power")
def f2384(c: Cast) -> None:
    """Punishes the target for shifting, and swaps the ability on two rows.

    A watch on the creature rather than a standing modifier: the printed line
    pays out on a *move*, and `Moved.kind_` is what separates a shift from a
    walk. `once=True` because "it takes damage" is one payment, not one per
    square.

    The declared trigger became an outer watch so the row could also hold its
    standing half -- see `f1309` for why that is forced rather than chosen.
    """
    for ref in ("p848", "p4385"):
        c.rolls_with(ref, Ability.DEX, when=_wields("flail"))
    # **One debt per creature, not one per hit.** `p848` is one of this
    # feat's own associated rows and it makes *two* attacks, so two `Hit`
    # events named the same enemy and the shift was paid for twice -- three
    # points became six. The declared trigger this replaced had the same
    # shape, so the doubling is older than the rewrite.
    owed: set[int] = set()

    def punish(ev: Any) -> None:
        if not _my_martial_hit(c.world, c.me, ev) or not _holding(c, "flail"):
            return
        foe = ev.target
        if foe in owed:
            return
        owed.add(foe)
        hurt = c.wis_mod

        def on_shift(moved: Any) -> None:
            if moved.actor == foe and getattr(moved, "kind_", "") == "shift":
                c.flat(hurt, on=foe)

        held = c.watch(Moved, on_shift, on=foe, until=When.EONT, once=True)
        if held is not None:
            held.on_end.append(lambda f=foe: owed.discard(f))

    c.watch(Hit, punish, until=When.ENCOUNTER, on=c.me)


@power("f2337", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you attack with a bow or crossbow")
def f2337(c: Cast) -> None:
    """No opportunity attack from what you are shooting at, and a bow in place
    of a thrown weapon on two rows.

    The watch is registered `BEFORE` the attack, because the provocation
    happens as the shot is taken -- an `AFTER` window would grant the exemption
    once the reprisal had already been made. `c.no_provoke(from_=)` names the
    one creature the printed line exempts, which is not the same as not
    provoking at all.

    Of the second benefit's two clauses only the ability half is a swap: "you
    can use your bow or crossbow instead of a thrown weapon" is what
    `c.rolls_with(when=)` gates on, so the Dexterity holds only while one is in
    hand -- which is the printed "if you do so".
    """
    for ref in ("p10628", "p10614"):
        c.rolls_with(ref, Ability.DEX, when=_wields("bow", "crossbow"))

    def exempt(ev: Any) -> None:
        if (ev.attacker != c.me or not _holding(c, "bow", "crossbow")
                or swung_by(c.world, ev) is None):
            return
        c.no_provoke(from_=ev.target, on=c.me, until=When.EOT)

    c.watch(
        AttackDeclared, exempt, until=When.ENCOUNTER, on=c.me,
        window=Window.BEFORE,
    )


# -- the style feats, now that the lists resolve ---------------------------


@power("f2069", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with an associated power",
       on=Trigger(Hit, hit_with_one_of("p919", "p10890"),
                  "you hit with an associated power"))
def f2069(c: Cast) -> None:
    if _holding(c, "bow"):
        c.push(1, on=c.trigger.target)


@power("f2352", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with an associated power",
       on=Trigger(Hit, hit_with_one_of("p971", "p919", "p10890"),
                  "you hit with an associated power"))
def f2352(c: Cast) -> None:
    """"Until the end of your turn", so `When.EOYT` and not `EONT` -- a
    speed bonus that outlived the turn it was bought for would be worth
    twice what the card prints."""
    if _holding(c, "crossbow", "bow", "sling"):
        c.bonus("speed", 1, on=c.me, until=When.EOYT)


@power("f2386", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2386(c: Cast) -> None:
    """Extra damage with two named rows against anything you are hidden
    from. `query.hidden_from` answers the hiding, and a damage bonus is
    the right shape because the printed extra is a flat modifier."""
    from combat_engine.engine.query import hidden_from

    me = c.me
    picked = among("p917", "p10733")
    c.bonus(
        "damage", c.int_mod, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            picked(ctx)
            and _holding(c, "bow", "crossbow")
            and ctx.get("target") in hidden_from(c.world, me)
        ),
    )


@power("f2355", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2355(c: Cast) -> None:
    """Shoots past cover, and mostly past total cover.

    **The groups are a closed set.** `chargen` only ever sets `group`
    to axe, bow, crossbow, heavy blade, implement, light blade, mace,
    spear, staff or unarmed -- "hand crossbow" and "shortbow" are
    *weapons*, not groups, so gating on them was silently false
    forever and the row was narrower than the card in a way nothing
    would have noticed.

    **`cover` and `concealment` are not keys the attack context has.**
    `resolve.attack` builds it with `attacker, target, power, advantage,
    opportunity, charge, action_point, ranged, branch, hand` -- so a
    gate reading either was silently false and this waiver never once
    applied. `c.ignore_cover` is the verb, and it writes into the
    `ignore_cover` modifier that `query.cover_waived` actually reads.

    `partial=True` is the card's two numbers in one call.
    Ordinary cover and concealment are a -2 the attack context applies,
    so +2 cancels them exactly. Superior cover and total concealment are
    -5, and the card leaves a -2 standing, so the bonus there is +3 --
    written as the difference rather than as a suppression, because
    that is how the penalty reaches the roll.
    """
    me = c.me
    picked = among("p529", "p1521")

    def mine(ctx: dict) -> bool:
        return picked(ctx) and _holding(c, "crossbow", "bow", "sling")

    # `partial=True` waives the ordinary -2 and leaves superior cover
    # standing, which is the card's two numbers said in one call --
    # `ignore_cover` is a modifier `query.cover_waived` reads, so the
    # two rungs do not need writing out.
    c.ignore_cover(on=me, until=When.ENCOUNTER, partial=True, when=mine)


def _shift_before(ref: str, squares: int, groups: tuple[str, ...],
                  refs: tuple[str, ...], what: str) -> None:
    """"You can shift N squares **before** the attack."

    `PowerUsed` fires before the body, which is the only reason this
    clause is sayable at all -- by the time a `Hit` is announced the
    attack has happened and "before" has gone.
    """

    # `AT_WILL`, not `ENCOUNTER`: a triggered trait spends a use every
    # time it fires, and the card prints no limit. Written inside a
    # helper, so the tree-wide sweep could not see it.
    @power(ref, level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
           reach=PERSONAL, target=SELF,
           trigger="you attack with an associated power",
           on=Trigger(PowerUsed, used_one_of(*refs),
                      "you use an associated power"))
    def feat(c: Cast) -> None:
        if _holding(c, *groups):
            c.shift(squares)

    feat.__name__ = ref
    feat.__doc__ = what


_shift_before(
    "f2387", 2, ("bow", "crossbow"), ("p529", "p1521"),
    """Shift before the shot. The feat's other clause is a Perception
    penalty, which is a check rather than a fight and so is not a
    dropped mechanic.""",
)
@power("f2334", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an adjacent marked enemy shifts away from you, or you use "
               "an associated power")
def f2334(c: Cast) -> None:
    """Both printed clauses, so this is a trait with two watchers rather
    than `_shift_before`'s declared trigger: a row with an `on=` only runs
    when that one fires, and the second clause would never arm.

    "Shifts away from you" is asked of `Moved`, the only movement event
    carrying `from_` -- the enemy has already gone by the time it is
    announced, so adjacency has to be measured at the square it started
    in. `Moved.kind_` separates the shift from a walk, and "away" is "was
    beside you and is not now", which for a shift is the whole of it.
    """
    me = c.me

    def before_the_swing(ev: Any) -> None:
        if (
            ev.actor == me
            and ev.power in ("p4405", "p10614")
            and _holding(c, "hammer", "pick")
        ):
            c.shift(2)

    def away(ev: Any) -> None:
        foe = ev.actor
        if getattr(ev, "kind_", "") != "shift" or foe == me:
            return
        if foe not in enemies(c.world, me) or not _holding(c, "hammer", "pick"):
            return
        beside = spread({c.here}, 1)
        if ev.from_ not in beside or ev.to in beside:
            return
        if any(c.marked(on=foe, by=w) for w in allies(c.world, me)):
            c.shift(1)

    c.watch(PowerUsed, before_the_swing, on=me, until=When.ENCOUNTER,
            label=f"{c.ref} before")
    c.watch(
        Moved, away, on=me, until=When.ENCOUNTER, label=f"{c.ref} away",
        action=ActionType.IMMEDIATE_REACTION,
    )


@power("f2325", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2325(c: Cast) -> None:
    """Both halves play. The cover one was re-read: the attack context
    carries how *much* cover and never whose, but cover is stored
    nowhere -- `query.cover_between` traces it corner to corner at the
    moment of the attack -- so "which enemy is giving it" is asked by
    tracing the line again with one candidate as the only blocker.
    `_covering` is that walk and `Grid.cover` is the call both make, so
    the two cannot disagree.

    A `c.watch` rather than a declared trigger, because the row also has
    to be *true* from the start of the fight for the substitution and
    the dispatcher only reaches a no-action row when its trigger fires.
    The weapon is re-asked inside the watch instead of snapshotted: the
    card gates both benefits on what is in hand, and that changes.

    `window="ranged"` and not the default: this is the only one of the
    family printed against a *ranged* basic, and the windowless key is
    deliberately not folded into that one."""
    me = c.me

    def spill(ev: Hit) -> None:
        if ev.attacker != me or not _holding(c, "bow"):
            return
        blockers = _covering(c, ev.target)
        if blockers:
            c.flat(c.dex_mod, on=blockers[0])

    c.watch(Hit, spill, until=When.ENCOUNTER, on=me, label=c.ref)
    if _holding(c, "bow"):
        c.as_basic("p529", "p4389", window="ranged")


@power("f2335", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2335(c: Cast) -> None:
    """A skill bonus, and the rattling keyword on three named rows.

    `Power.keywords` is header data and nothing adds to it, but
    `c._rattle` falls back to a `rattling` **modifier** on the attacker
    when the power does not carry the word -- so the keyword is said by
    holding that modifier for exactly as long as the named row is
    resolving. `PowerUsed` is announced above the body and
    `PowerResolved` below it, which is that window precisely; a gated
    `c.bonus` would not do, because `_rattle` reads the modifier with
    `c.total("rattling")` and no context, so a `when=` there is silently
    false.
    """
    me = c.me
    c.bonus("skill:nature", 2, on=me, until=When.ENCOUNTER, kind="feat")
    refs = ("p919", "p10890", "p970")
    held: dict[str, Any] = {}

    def mine(ev: Any) -> bool:
        return ev.actor == me and ev.power in refs

    def on_used(ev: Any) -> None:
        if mine(ev) and _holding(c, "bow", "crossbow"):
            held[ev.power] = c.rattling(on=me, until=When.EOT)

    def on_done(ev: Any) -> None:
        effect = held.pop(ev.power, None) if mine(ev) else None
        if effect is not None:
            c.end_effect(effect)

    c.watch(PowerUsed, on_used, on=me, until=When.ENCOUNTER,
            label=f"{c.ref} rattles")
    c.watch(PowerResolved, on_done, on=me, until=When.ENCOUNTER,
            label=f"{c.ref} stops")


@power("f2361", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2361(c: Cast) -> None:
    """Dexterity in place of Strength on the two rows the card names, and
    every shift a square longer until the end of a turn in which a
    martial encounter or daily power of yours hit.

    The shift clause is `styles.longer_shift_on_a_martial_hit`, shared
    with `fighter_c.f2360` and `rogue_b.f2362` -- the same sentence
    printed once per class. It is **triggered and expires**, not a
    standing extension; the note here previously called it "the shift
    clause" with no more detail and `f2360`'s called it a standing
    lengthening, which the card does not say.

    The same shape as `f1309` above: the swap is gated with `when=` rather
    than checked once, because it is laid when the feat arms and the blade
    can be sheathed later. `melee light blade` is the printed gate; the
    proficiency half of "and you have proficiency with that weapon" is
    `Gear.trained`'s business and `_attack_bonus` already withholds the
    bonus without it.

    **`todo` became `dropped`.** The row plays now -- one of its two
    benefits is missing rather than all of it -- and that is the whole
    difference between the two markers.

    The card says "attack rolls and damage rolls" and only the attack half
    lands here. The swap is recorded against the creature and
    `Attack.ability_for` reads it, so the roll is right; a damage line that
    names its modifier outright belongs to the associated row and cannot be
    rewritten from here. Not claimed as this row's gap, because this row has
    said everything it can say.

    The card prints four more associated refs at paragon and epic. The build
    imports none of them, so naming them would record refs resolving to
    nothing -- #281.
    """
    for ref in ("p4387", "p1418"):
        c.rolls_with(ref, Ability.DEX, when=_wields("light blade"))
    longer_shift_on_a_martial_hit(c, lambda: _holding(c, "light blade"))


# -- the beast companion ----------------------------------------------------
#
# Read `c.beast()` inside the gate, never above it: the beast can be
# killed and called again and a captured id goes quietly stale.

#: The printed categories two of these rows pay out for, by ref. A
#: category is what the beast was called with, so this is the same
#: question `chargen` answered when the style was taken.
_BOAR = "comp:2"
_WOLF = "comp:8"


@power("f804", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f804(c: Cast) -> None:
    """The beast is harder to catch on the way past, and you can spend
    your own racial power when something lands a blow on it.

    The defence side of the attack context is the rich one -- it is handed
    `opportunity` -- so this is a gate that answers rather than a bonus
    that is always on.

    The card prints a standing modifier **and** a triggered clause, so
    the row is the trait and `c.watch` is the trigger: a declared
    `on=Trigger` here would mean the bonus was never laid.

    "On the beast's behalf" is `who=` left alone -- p1452 is the
    character's power and the character uses it -- and using it spends
    it, which is the limit the card leans on.
    """
    pet = c.beast()
    if pet is None:
        return
    c.bonus(AC, 2, on=pet, until=When.ENCOUNTER,
            when=lambda ctx: bool(ctx.get("opportunity")))

    def answer(ev: Any) -> None:
        if ev.target == pet:
            c.use_power("p1452")

    c.watch(Hit, answer, until=When.ENCOUNTER, on=c.me, waits=True)


@power("f824", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f824(c: Cast) -> None:
    """Hit points for one category of beast, and only that one.

    **`c.max_hp` is the verb, and this row said there was none.** The old
    note read *"there is no modifier for a maximum, so this moves
    `Health` itself"* -- and `c.max_hp` has existed since `f171` and
    `f3313` printed the same sentence about a character. Moving `Health`
    directly is also why the row reported SILENT while working: nothing
    in the log, so `audit` had nothing to find. `#1628`.

    What the verb gives beyond the announcement, and what the hand-rolled
    version had to do instead:

    * **it lays an `Effect`**, so the increase is announced
      (`EffectApplied`) and is attributable to this ref;
    * **arming twice is handled by the clock rather than by a guard.**
      The effect is `until=When.ENCOUNTER`, so the first fight's
      increase is given back at its end and the next arming starts from
      the base again -- which is what the old comparison against the
      printed total was reconstructing by hand, and it needed the
      companion block read back out of the database to do it;
    * **the current total goes up with the maximum**, which the card's
      *"its maximum hit points increase"* leaves implied and which the
      verb's own note argues for: a beast at full stays at full.

    `Health.bloodied`, `surge_value` and `dying_at` are all properties
    over `max_hp`, so none of the three has to be told.
    """
    pet = c.beast(category=_BOAR)
    if pet is None:
        return
    c.max_hp(c.level, on=pet)


@power("f828", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="your quarry damages you with an attack",
       on=Trigger(DamageApplied, _quarry_hurt_me, "your quarry damages you"))
def f828(c: Cast) -> None:
    """The beast answers whatever hurt its ranger.

    Two bonuses rather than one: `attack` and `damage` are separate keys,
    and a row writing only the first is half a card. Both untyped -- the
    text prints no word in front of "bonus".
    """
    pet = c.beast()
    if pet is None:
        return
    foe = c.trigger.source
    for what in ("attack", "damage"):
        c.bonus(what, 1, on=pet, until=When.EONT,
                when=lambda ctx, f=foe: ctx.get("target") == f)


@power("f1240", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1240(c: Cast) -> None:
    """All of it, the death saving throw included.

    The saving-throw context carries the conditions being saved against,
    so "against the unconscious condition" is a real gate. The origin is
    a swap rather than an addition -- the companion's stat block prints
    one already -- which is what `instead_of` is for. The Stealth bonus
    is a skill and belongs to no fight.

    The rider hangs on `PowerResolved` rather than `PowerUsed`, and the
    choice is why: `p2482` lays its own caster's insubstantiality inside
    its body, so on `PowerUsed` there is nothing yet to take away.
    Choosing the beast ends the ranger's hold -- an effect's label is the
    ref of the row that laid it -- and writes the same one on the
    companion, which is what "you choose which one of you" asks for.

    The death throw was said to be unreachable and is not: `turns.py`
    rolls it and asks `Mods.total("save", ...)` with `label="death"` in
    the context, put there for exactly this sentence. So the two printed
    gates are one `+2` with an `or` between them, and deliberately not
    two bonuses: a dying creature is also unconscious, and two holds on
    the same key would pay +4 on every death save.
    """
    pet = c.beast()
    if pet is None:
        return
    c.set_origin("shadow", on=pet, until=When.ENCOUNTER, instead_of="natural")
    c.bonus(
        "save", 2, on=pet, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("label") == "death"
            or Condition.UNCONSCIOUS in ctx.get("conditions", ())
        ),
    )

    def along(ev: Any) -> None:
        if ev.power != "p2482" or ev.actor != c.me:
            return
        with_me = c.beast()
        if with_me is None:
            return
        c.teleport(3, who=with_me)
        if c.choose([c.me, with_me], f"{c.ref}: which of you is insubstantial") \
                != with_me:
            return
        for hold in list(c.world.effects.of(c.me)):
            if hold.label == "p2482":
                c.end_effect(hold)
        c.insubstantial(on=with_me, until=When.SONT)

    c.watch(PowerResolved, along, on=c.me, until=When.ENCOUNTER,
            label=f"{c.ref} along")


@power("f1381", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1381(c: Cast) -> None:
    """`p2483` and `p2484` are declared, so "the benefit of the power's
    effect" is a known pair of holds rather than a name.

    Restated rather than borrowed: `c.as_though_hit_by` runs the
    borrowed body with its own caster as the subject, so it would buff
    the ranger a second time and never the beast. The numbers here are
    the two rows', repeated for the one creature the card adds.

    A trait with a `c.watch`, because two racial rows have to be told
    apart and either may be the one the character owns.
    """
    def share(ev: Any) -> None:
        pet = c.beast()
        if pet is None:
            return
        if ev.power == "p2483":
            c.bonus("damage", 2, on=pet, until=When.ENCOUNTER)
            c.regeneration(c.amount_for("p2483", 2), until=When.ENCOUNTER,
                           on=pet, while_bloodied=True)
        elif ev.power == "p2484":
            c.bonus("speed", 2, on=pet, until=When.ENCOUNTER)
            c.bonus(AC, 1, on=pet, until=When.ENCOUNTER)
            c.bonus(REF, 1, on=pet, until=When.ENCOUNTER)

    c.watch(PowerUsed, share, on=c.me, until=When.ENCOUNTER,
            label=f"{c.ref} share")


@power("f1718", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1718(c: Cast) -> None:
    """Neither of you squints at anything standing next to the beast.

    Wider than the card by one word: `c.ignore_cover` waives cover and
    concealment together -- `query.cover_waived` is asked once for both --
    and the printed sentence names only concealment. There is no
    concealment-only form, and the alternative is to say nothing at all.
    """
    def beside_the_beast(ctx: dict[str, Any]) -> bool:
        pet = c.beast()
        victim = ctx.get("target")
        return pet is not None and victim is not None and c.adjacent_to(pet, victim)

    pet = c.beast()
    for who in [c.me, *([pet] if pet is not None else [])]:
        c.ignore_cover(on=who, until=When.ENCOUNTER, when=beside_the_beast)


@power("f2031", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2031(c: Cast) -> None:
    """Combat advantage for one category of beast, while its ranger flanks.

    "While you are flanking" is a state that changes every time anybody
    moves, and `c.grants_advantage` lays a relation with a duration and
    takes no gate. So the question is asked at the only moment it decides
    anything -- as the beast declares its attack, in the interrupt window
    before the roll -- and the grant is spent by that one swing.
    """
    def about_to_swing(ev: AttackDeclared) -> None:
        pet = c.beast(category=_WOLF)
        if pet is None or ev.attacker != pet:
            return
        if flanked_by(c.world, ev.target, c.me):
            c.grants_advantage(on=ev.target, to=pet, until=When.EONT, once=True)

    c.watch(AttackDeclared, about_to_swing, on=c.me, until=When.ENCOUNTER,
            window=Window.BEFORE)


@power("f2100", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2100(c: Cast) -> None:
    """Prime shot, measured from whichever of the two of you is closer.

    The errata'd text, which is the one the database carries: the class
    feature it used to require is the one this style gives up, so the
    bonus is this row's own and applies to melee as well as ranged.
    A companion is left out of `c.allies` on purpose, so the beast cannot
    be the ally that spoils it.
    """
    def nobody_nearer(ctx: dict[str, Any]) -> bool:
        victim = ctx.get("target")
        if victim is None:
            return False
        pet = c.beast()
        ours = distance_between(c.world, c.me, victim)
        if pet is not None:
            ours = min(ours, distance_between(c.world, pet, victim))
        return not any(
            distance_between(c.world, mate, victim) < ours
            for mate in c.allies()
            if mate != c.me
        )

    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, when=nobody_nearer)


# -- the class's extra damage, which announces nothing ----------------------


@power("f807", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you spend an action point",
       on=Trigger(ActionPointSpent, _my_point, "you spend an action point"))
def f807(c: Cast) -> None:
    """A second helping of the class's extra damage after an action point.

    **The old note blamed the wrong half.** It said "nothing announces the
    extra damage was paid, so there is no once-a-round counter to
    override" -- and the announcement was never missing:
    `features/strikers.extra_damage` pays out with `detail=label` and both
    damage events carry it. What was missing is the *counter*, which lived
    in a closure inside that helper and so could not be overridden by
    anybody. It is `Powers.latched` now and `c.unlatch` is the override.
    #569.

    **`AT_WILL`, and it was `ENCOUNTER` until `lint.py` said so**: a
    triggered trait declared for the encounter is spent on its first
    firing, and this card prints no limit of its own. The limit is the
    action points -- a character has one or two a day -- so the row must
    be allowed to answer each of them. My first docstring here claimed a
    `once=True` that was not written and would have been wrong for the
    same reason.

    `c.unlatch` answering False is what distinguishes a real refund from a
    no-op, so a second point spent in a window the striker has not paid in
    announces nothing rather than implying a helping that was never owed.
    """
    if c.unlatch("cf:ranger-f1"):
        c.note(f"{c.ref}: the quarry damage may be dealt again this round")


@power("f1722", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you miss your quarry with a daily ranger attack",
       on=Trigger(Miss, _my_ranger_daily_missed_quarry,
                  "you miss your quarry with a daily ranger attack"))
def f1722(c: Cast) -> None:
    """Pays the class's extra damage on a *miss*.

    **Same latch as `f807` and `f1232`, spent rather than handed back.**
    The old note said "nothing counts it", and the counter is
    `Powers.latched` now -- so this row asks it the ordinary way, through
    `strikers.pay_extra`, which is the same payout the feature itself
    makes. The printed "you can still deal it only once per round" *is*
    that latch and not a second limit of its own, which is why the row
    adds no counter of its own.

    `pay_extra` answering False is the already-spent case, and the card
    offers a choice -- "you can choose to apply" -- so a round where the
    damage has already been dealt declines quietly rather than announcing
    a payout of nothing.

    `AT_WILL`: the limit is the once-a-round damage and the daily powers
    themselves, not a use of this trait, and a triggered trait declared
    `ENCOUNTER` is spent on its first firing. `lint.py` refuses the other
    spelling, as it did for both sibling rows the moment their markers
    came off.
    """
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    if c.may("apply the quarry damage on this miss") and pay_extra(
        c, QUARRY_LABEL, QUARRY_DICE, on=foe
    ):
        c.note(f"{c.ref}: the quarry damage is dealt on the miss")
