"""Ranger feats.

The class's two halves split this list almost exactly in two.

**The quarry half is writable.** `cf:ranger-f1` is named by ref in every
one of their prerequisites, `c.quarry` lays the relation and
`world.relations.holds` reads it back, so "against the target of your
quarry" is a real question.

**The beast half is written now.** The class feature exists: the
fighting-style fork carries a leg for it, `cf:ranger-f0` calls the
creature with `c.call_beast`, and its numbers -- scores, defences, hit
points, attack bonus, damage die -- load out of the `companion` table
rather than being written down here. `c.beast()` is the reader.

**The racial half is written now too.** The four rows here that name a
racial power by ref -- `p1448`, `p2473`, `p1450`, `p1449` -- have one:
the races and their powers are declared, so a resistance keyed to one
reads its type off `c.element`, an exemption from one knows what the
effect is, and a rider on one is an ordinary `PowerUsed` trigger.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.races.powers_c import breath_type
from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    FORT,
    PERSONAL,
    REF,
    SELF,
    WILL,
    ActionType,
    AttackDeclared,
    AttackRolled,
    Cast,
    Condition,
    DamageType,
    Hit,
    Keyword,
    PowerUsed,
    Relation,
    Trigger,
    When,
    World,
    after_reroll_by,
    power,
)
from combat_engine.engine.components import Skills
from combat_engine.engine.dsl import get
from combat_engine.engine.query import team
from combat_engine.engine.skills import SKILLS


def _swings_at_beast(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """A melee attack on this ranger's beast, by somebody standing next to
    one of them. The second clause is the card's own widening: "if you are
    adjacent to your beast companion, you can make this attack even if you
    can't reach the attacker"."""
    from combat_engine.engine.components import Companion
    from combat_engine.engine.query import adjacent

    mine = world.get(ev.target, Companion)
    p = get(ev.power)
    if mine is None or mine.owner != me or p is None or p.reach.kind != "melee":
        return False
    return adjacent(world, me, ev.attacker) or adjacent(world, me, ev.target)


def _is_my_quarry(c: Cast, who: int | None) -> bool:
    """Is that creature the one this ranger has marked as its quarry?

    `c.quarry` lays `Relation.QUARRY_OF` from the ranger to the target,
    and the relation table is the only thing that remembers it -- there
    is no condition and no effect label to match on.
    """
    return who is not None and c.world.relations.holds(
        Relation.QUARRY_OF, c.me, who
    )


def _crit_on_quarry(kind: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        p = get(ev.power)
        return (
            ev.attacker == me
            and ev.critical
            and p is not None
            and (p.reach.kind == kind or (kind == "ranged" and p.reach.alt))
            and world.relations.holds(Relation.QUARRY_OF, me, ev.target)
        )

    return when


@power("f280", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you crit your quarry with a melee attack",
       on=Trigger(Hit, _crit_on_quarry("melee"), "you crit your quarry"))
def f280(c: Cast) -> None:
    """A free shift and a penalty on that enemy's attacks **against
    you**, which the attack context reaches through `attacker`."""
    me = c.me
    c.shift(1)
    c.penalty(
        "attack", 2, on=c.trigger.target, until=When.EONT,
        when=lambda ctx: ctx.get("target") == me,
    )


@power("f301", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you crit your quarry with a ranged attack",
       on=Trigger(Hit, _crit_on_quarry("ranged"), "you crit your quarry"))
def f301(c: Cast) -> None:
    """Your **allies**, not you."""
    me = c.me
    foe = c.trigger.target
    for friend in [a for a in team(c.world, me) if a != me]:
        c.bonus(
            "attack", 1, on=friend, until=When.SONT,
            when=lambda ctx: ctx.get("target") == foe,
        )


@power("f783", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f783(c: Cast) -> None:
    """Allies deal more to whatever this ranger has marked. Read off the
    relation each time rather than fixed at arming, because the quarry
    moves from creature to creature over a fight."""
    me = c.me
    for friend in [a for a in team(c.world, me) if a != me]:
        c.bonus(
            "damage", 1, on=friend, until=When.ENCOUNTER,
            when=lambda ctx: _is_my_quarry(c, ctx.get("target")),
        )


def _reroll_hit_my_quarry(world: World, me: int, ev: Any) -> bool:
    """`p1450` rolled my attack again and it landed on my quarry."""
    return after_reroll_by("p1450")(world, me, ev) and _is_my_quarry(
        Cast(world=world, me=me, ref="f761"), getattr(ev, "target", None)
    )


@power("f761", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="p1450 rerolls an attack of yours and it hits your quarry",
       on=Trigger(Hit, _reroll_hit_my_quarry,
                  "your rerolled attack hit your quarry", at_once=True))
def f761(c: Cast) -> None:
    """1d6 + Wisdom extra damage when `p1450`'s reroll lands on the quarry.

    **Written as a triggered payout rather than a gated damage bonus, and
    `lint.py` is why.** The row used to be `c.bonus("damage", ...)` gated on
    the quarry, with the narrowing to *rerolled* attacks dropped. Adding
    `ctx["reroll_by"]` to that gate went red: the damage context does not
    carry it and cannot, because `resolve.deal_damage` is never handed the
    `AttackResult` -- so the gate would have been silently false, which is
    the exact fault that walk exists to catch.

    So it pays out on the settled `Hit` with `c.flat`, which is the shape
    `invoker_b.f3001` uses for the same sentence. The Wisdom modifier was
    missing before as well: the card prints "1d6 + your Wisdom modifier" and
    only the die was here. #496.
    """
    c.damage("1d6", c.wis_mod, on=getattr(c.trigger, "target", None), hit=c.trigger)


@power("f273", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f273(c: Cast) -> None:
    """The class feature's extra damage rolls d8s instead of d6s.

    One die at every level this build imports, so "1d8" says the whole
    sentence -- see f185, which is the same row for the other striker and
    carries the note about what 11th level does to both.

    The gate names a second ref that is not declared, so there is nothing to
    change for it; `cf:ranger-f1` is the only quarry in the tree."""
    c.change_dice("cf:ranger-f1", "1d8")


@power("f786", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f786(c: Cast) -> None:
    """Two squares on each of two named racial powers.

    Both were named by ref already, so this was never a naming gap -- what
    was missing is that the distance a row moves you is an argument inside
    its own body. Both of them read `c.squares_for` now. #502.
    """
    c.extend_move("p1770", 2)
    c.extend_move("p1828", 2)


@power("f764", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f764(c: Cast) -> None:
    """A Stealth bonus with cover outdoors. The engine has no outdoors."""


@power("f777", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f777(c: Cast) -> None:
    """Finding and hiding tracks. Not a fight."""


# -- the beast companion ----------------------------------------------------
#
# `c.beast()` is read fresh inside every gate rather than captured at
# arming: the beast can be killed and called again, and a lambda holding
# the old id goes silently false the moment it is.


@power("f752", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f752(c: Cast) -> None:
    """The beast is better at whatever its owner is trained in. A foe that hides
    from it is up against its Perception. #2716."""
    pet, mine = c.beast(), c.world.get(c.me, Skills)
    if pet is not None and mine is not None:
        c.bonus("skill", 2, on=pet, until=When.ENCOUNTER, kind="feat",
                when=lambda ctx: ctx.get("skill") in mine.trained)


@power("f753", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an adjacent enemy makes a melee attack against your beast",
       on=Trigger(AttackDeclared, _swings_at_beast,
                  "an enemy makes a melee attack against your beast"))
def f753(c: Cast) -> None:
    """The window, opened for the ranger against whoever swung at the beast.

    **The second sentence is written and wanted no new keyword.** It was
    marked `c.provoke(ignore_reach=)`, and `"reach"` is already a
    first-class modifier key: `dsl._stretched` reads it when
    `dsl._reach_of` decides what a melee row may touch, and
    `_opportunity_options` asks `dsl.candidates` -- which comes through
    that same door -- freshly inside the window. So lending the exact
    number of squares short *before* the window opens is the clause, and a
    keyword on the door would have been a second spelling of it.

    Three things keep the loan the size of the printed sentence rather
    than a standing reach increase:

    * it is only lent when the ranger is beside the companion, which is
      the condition the card states;
    * the amount is the shortfall against the ranger's own basic reach, so
      a glaive is lent nothing and a dagger exactly what it needs;
    * `once=True` puts `"reach"` in `cast._SPENT_ON_ATTACK`, so the first
      attack roll ends it, and the hold is taken off by hand the moment
      `c.provoke` returns -- the window is emitted synchronously, so after
      that line there is no swing left for a longer reach to help. A
      declined window therefore leaves nothing behind.
    """
    from combat_engine.engine.components import Powers

    attacker = c.trigger.attacker
    pet = c.beast()
    known = c.world.get(c.me, Powers)
    basic = (known.basic if known is not None else "") or "mba"
    short = c.distance(attacker) - c.reach(basic)
    lent = None
    if short > 0 and pet is not None and c.adjacent(pet):
        lent = c.bonus("reach", short, on=c.me, until=When.EOT, once=True)
    c.provoke(c.me, on=attacker, why=c.ref)
    if lent is not None:
        c.end_effect(lent)


@power("f754", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which skill does your beast learn?",))
def f754(c: Cast) -> None:
    """One more trained skill for the beast. Nothing for a hero nobody asked. #2448."""
    pet = c.beast()
    has = c.world.get(pet, Skills) if pet is not None else None
    pick = c.pick([s for s in sorted(SKILLS) if has is None or s not in has.trained],
                  ask=False)
    if has is not None and pick is not None:
        has.trained |= {pick}


@power("f760", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f760(c: Cast) -> None:
    """`p1448` is declared and the damage type it deals is the build
    choice `breath_type` reads -- the same reader `p1448`'s own body
    uses. No type recorded is no resistance rather than resistance to
    everything, which is what `dtype=None` would have meant.

    **The reading moved, and the sentence above it used to name the wrong
    store.** The breath's chosen type is `option:p1448:<type>`, read with
    `c.chosen_option`; `c.element` reads `element:<type>`, written from
    `leg.element` on 5 of 107 build legs and **never from a race**. So
    this asked a question that is `None` for every `r1` character who is not
    also an elemental sorcerer. `#1325` repointed `p1448` itself and
    `breath_type` is where that reading now lives. `#1630`."""
    pet = c.beast()
    dtype = breath_type(c)
    if pet is not None and dtype is not None:
        c.resist(5 + c.level // 2, dtype, on=pet, until=When.ENCOUNTER)


@power("f766", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f766(c: Cast) -> None:
    """A damage bonus on an opportunity attack the beast is standing beside.

    Both halves live in the damage context -- it carries `opportunity` and
    `target` -- which is the thin one, so this is a gate it can actually
    answer. Untyped: the card prints no word in front of "bonus".
    """
    def beside_the_beast(ctx: dict[str, Any]) -> bool:
        pet = c.beast()
        victim = ctx.get("target")
        return (
            bool(ctx.get("opportunity"))
            and pet is not None
            and victim is not None
            and c.adjacent_to(pet, victim)
        )

    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, when=beside_the_beast)


@power("f773", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f773(c: Cast) -> None:
    """`p2473` is declared, so "the effect of that power" is a thing
    with a name: it blinds whoever is standing in the cloud as it forms.
    `PowerUsed` is announced above the body, which is the one window in
    which the immunity can be laid before the blinding lands.

    `c.immune` takes no gate, so the hold is kept to the turn the cloud
    goes up rather than the encounter -- wider than "that power" by any
    other blinding in the same turn, and narrower than a standing
    immunity would have been.
    """
    me = c.me

    def shelter(ev: Any) -> None:
        if ev.power != "p2473":
            return
        pet = c.beast()
        if pet is not None:
            c.immune(Condition.BLINDED, on=pet, until=When.EOT)

    c.watch(PowerUsed, shelter, on=me, until=When.ENCOUNTER,
            label=f"{c.ref} shelter")


@power("f776", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f776(c: Cast) -> None:
    """The beast shifts over rough ground, and the racial reroll reaches it.

    The terrain half is exact -- `when="shift"`, which is what the card says
    and what the beast previously had on every kind of move.

    **The reroll half is written, and `c.reroll_attack(on=)` was never the
    gap.** The marker said "`c.reroll_attack` rerolls the caster's own roll
    with nothing to turn it on an ally's or a companion's", and `ev=` is
    exactly that turn: it names the roll when the roll is not `c.trigger`,
    which is what a watcher over somebody else's attack has. The parameter
    landed for banked rerolls and reaches another creature's roll for free.
    #677 is the report that made this findable; the marker outlived its
    reason.

    **Only the beast's roll, and the first draft watched both.** The card
    reads "to reroll an attack roll you made **or** one your beast companion
    made", and the first half is already `p1450`'s own job: that row is
    declared with `trigger="you make an attack roll and dislike the result"`
    and the dispatcher offers it. What this feat adds is the companion, and
    that is all it adds.

    **Measured, because the obvious claim about the wide version is false.**
    Watching the caster here as well does *not* reroll one miss twice: the
    dispatcher offers `p1450` first, that use is then gone, and this row's
    `c.expend_row` answers False. One reroll either way. So the narrow
    reading is preferred not because the wide one misbehaves but because it
    is only correct **by accident of the price** -- and a clause that is
    right because something else happened to spend first is the shape this
    repo keeps finding broken later. The plant that showed it is in
    `drivers.lent_reroll`.

    **Watched rather than triggered**, because the roll belongs to another
    creature: a declared `Trigger` is offered to whoever holds the row, and
    the beast does not hold this feat.

    `c.expend_row("p1450")` is the price and it comes **first**: the card
    spends the racial power to buy the reroll, so a reroll that happened and
    then found nothing to spend would be free. `keep="new"` is the card's own
    words -- "use the second roll, even if it's lower".

    `AT_WILL`, not the `ENCOUNTER` it carried while marked: the limit is
    `p1450`'s single use, which `c.expend_row` enforces, and declaring a
    second one here would make the feat fire once a fight where the card
    allows it as often as the racial power is available.
    """
    pet = c.beast()
    if pet is not None:
        c.ignores_difficult(on=pet, until=When.ENCOUNTER, when="shift")
    me = c.me

    def dislike(roll: Any) -> None:
        beast = c.beast()
        if beast is None or roll.attacker != beast:
            return
        result = getattr(roll, "result", None)
        if result is None or result.hit:
            return
        if c.expend_row("p1450"):
            c.reroll_attack(ev=roll, keep="new")

    c.watch(AttackRolled, dislike, on=me, until=When.ENCOUNTER,
            label=f"{c.ref} reroll")


@power("f780", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f780(c: Cast) -> None:
    """An origin, a save bonus against charms, and the teleport rider.

    The saving-throw context carries the keywords of whatever is being
    saved against, so "against charm effects" is a real gate rather than a
    flat bonus that would be too good.

    The origin is printed as a swap and the companion's stat block prints
    one already, which is what `instead_of` is for.

    A trait with a `c.watch` rather than a declared trigger: the row
    holds standing modifiers as well, and declared `on=Trigger(...)`
    those would never be laid. "The same distance that you teleport" is
    `p1449`'s own 5, which is on the card rather than on the event.
    """
    pet = c.beast()
    if pet is None:
        return
    c.set_origin("fey", on=pet, until=When.ENCOUNTER, instead_of="natural")
    c.bonus(
        "save", 5, on=pet, until=When.ENCOUNTER,
        when=lambda ctx: Keyword.CHARM in ctx.get("keywords", ()),
    )

    def along(ev: Any) -> None:
        if ev.power != "p1449":
            return
        with_me = c.beast()
        if with_me is not None:
            c.teleport(5, who=with_me)

    c.watch(PowerUsed, along, on=c.me, until=When.ENCOUNTER,
            label=f"{c.ref} along")


@power("f781", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f781(c: Cast) -> None:
    """Fire resistance for the beast, scaling with the ranger's level."""
    pet = c.beast()
    if pet is not None:
        c.resist(5 + c.level // 2, DamageType.FIRE, on=pet, until=When.ENCOUNTER)


@power("f785", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f785(c: Cast) -> None:
    """A point of everything for the beast. No type word printed, so
    untyped, which is the one that stacks."""
    pet = c.beast()
    if pet is None:
        return
    for where in (AC, FORT, REF, WILL):
        c.bonus(where, 1, on=pet, until=When.ENCOUNTER)
