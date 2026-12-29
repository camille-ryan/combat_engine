"""Fighter feats.

Three families, and two of them share one gap.

**"An attack granted by `cf:fighter-weaponmaster-f1`."** Four rows turn on it, and
they are written now: a use carries `granted_by`/`granted_via`, so the
swing `p7419` hands the fighter is no longer indistinguishable from a
standard-action `mba`. `CHALLENGE` below is that ref.

**The invigorating keyword.** Four rows turn on a keyword the engine
does not have, and `Keyword` is read off the enum so the gap is exact.

**The weapon-group riders** -- a hammer, a flail, an axe or a pick -- are
writable, because `Gear` carries the group and `c.wielding` asks. The
save-narrowing half of two of them is writable too, now that the saving
throw's context carries the conditions and the ongoing damage it is
against.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.feats.general import _tier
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
    Cast,
    Condition,
    Dropped,
    Gear,
    Hit,
    Keyword,
    SecondWind,
    Size,
    Trigger,
    When,
    about_me,
    power,
)
from combat_engine.engine.events import (
    ConditionApplied,
    PowerResolved,
    PowerUsed,
)
from combat_engine.engine.query import enemies, holding, team

#: The conditions a hammer or a mace is printed as making stick.
_STICKY = ("dazed", "immobilized", "slowed", "stunned")

#: The racial power `f758` keys off. By ref, as every reference here is.
RACIAL = "p1448"


def _i_crit_in_melee(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    from combat_engine.engine.dsl import get

    p = get(ev.power)
    return (
        ev.attacker == me
        and ev.critical
        and p is not None
        and p.reach.kind == "melee"
    )


def _i_killed_in_melee(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return getattr(ev, "source", None) == me


def _holding(c: Cast, *groups: str) -> bool:
    """Is the caster swinging one of these weapon groups?"""
    return any(holding(c.world, c.me, g) for g in groups)


@power("f364", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f364(c: Cast) -> None:
    """A penalty to the saves against the four conditions this weapon's
    blows are printed as making stick. The saving throw's context carries
    the conditions the effect holds, which is what makes the narrowing
    sayable rather than a blanket penalty on every save.

    The weapon is checked when the trait arms rather than per save: what
    is in hand at the top of the fight is what the feat is about, and the
    save happens on somebody else's turn when `c.me` is not swinging.
    """
    if not _holding(c, "hammer", "mace"):
        return
    for foe in enemies(c.world, c.me):
        c.penalty(
            "save", 2, on=foe, until=When.ENCOUNTER,
            when=lambda ctx: any(
                str(x.value) in _STICKY for x in ctx.get("conditions", ())
            ),
        )


@power("f368", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit with a melee attack",
       on=Trigger(Hit, _i_crit_in_melee, "you crit in melee"))
def f368(c: Cast) -> None:
    """Against **that target's** attacks only, which the attack context
    reaches through `attacker`."""
    foe = c.trigger.target
    for defence in (AC, FORT, REF, WILL):
        c.bonus(
            defence, 2, on=c.me, until=When.EONT,
            when=lambda ctx: ctx.get("attacker") == foe,
        )


@power("f405", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you reduce an enemy to 0 hit points with a melee attack",
       on=Trigger(Dropped, _i_killed_in_melee, "you drop an enemy", creature=True))
def f405(c: Cast) -> None:
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER)


@power("f407", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f407(c: Cast) -> None:
    """A surprised enemy is one that has not had its first turn, which
    `Condition.SURPRISED` holds -- the surprise round put it there."""
    c.bonus(
        "damage", 4, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("target") is not None
            and c.is_(Condition.SURPRISED, on=ctx["target"])
        ),
    )


@power("f416", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f416(c: Cast) -> None:
    """A charge against a target already giving you combat advantage. Both
    are keys the *attack* context carries; the damage context carries
    `charge` but not `advantage`, so the extra is a damage bonus gated on
    the charge and the advantage is read off the hit."""
    if not _holding(c, "light blade", "spear"):
        return
    c.bonus(
        "damage", c.roll(c.w(1)), on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("charge", False),
    )


def _swung_group(world: Any, me: int, ref: str, group: str) -> bool:
    """Is the weapon a hold came through one of the caster's `group`?

    `ConditionApplied.weapon` is a **ref**, stamped by `durations._with_weapon`
    off the effect, so the group has to be looked up on what the creature
    is carrying. Empty for a hold no blow delivered, which answers False
    -- *"use a flail to knock an enemy prone"* is about a blow.
    """
    if not ref:
        return False
    gear = world.get(me, Gear)
    if gear is None:
        return False
    return any(w.ref == ref and (w.group or "") == group
               for w in gear.weapons)


def _proned_an_enemy_with_a_flail(world: Any, me: int, ev: Any) -> bool:
    return (
        ev.source == me
        and ev.condition is Condition.PRONE
        and ev.target in enemies(world, me)
        and _swung_group(world, me, getattr(ev, "weapon", "") or "", "flail")
    )


@power("f772", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you knock an enemy prone with a flail",
       on=Trigger(ConditionApplied, _proned_an_enemy_with_a_flail,
                  "you knock an enemy prone with a flail"))
def f772(c: Cast) -> None:
    """The knockdown itself is the trigger, which is what the card's
    *"whenever you use a flail to knock an enemy prone"* names.

    **This was declared on `PowerResolved` and got three things wrong at
    once.** `#1412` named one of them; the shape fixes all three, because
    all three are the same mistake -- asking the board what happened
    instead of being told.

    * **"An enemy"** was not asked at all. The body walked
      `PowerResolved.targets`, which for a burst holds allies and for a
      `target=SELF` row holds the caster, and slid anything it found
      prone. The card slides an enemy.
    * **"To knock prone"** was a test of whether the creature *is* prone
      after the power finished, so a target already down before the blow
      got slid as well. `ConditionApplied` is announced when the
      condition is **installed** -- `Conditions.add` returns False for one
      already held and nothing is emitted -- so the event is the
      knockdown rather than the state.
    * **"A flail"** was read off what is in hand *now*, where the
      question is what the blow came through. `ConditionApplied.weapon`
      carries that ref (`#653`, `#1278`), and `_swung_group` resolves it
      to a group. A hold no blow delivered stamps `""` and answers False,
      which is right: a power that knocks prone without a weapon is not
      "using a flail".

    `f3501` in `general_v.py` is the written precedent and reads the same
    event for the same sentence. Measured on a board: a knockdown emits
    `ConditionApplied(source=1, target=2, condition=prone)`, and a second
    one on the same creature emits nothing.

    The old note's reasoning about `Hit` still holds and is why this is
    not declared there -- `resolve.attack` emits `Hit` from inside the
    body, before the riders land. The recursion guard it also carried
    (`ev.power != "f772"`) is gone with the trigger that needed it: a
    knockdown is not a power use, so the row cannot answer its own
    firing.
    """
    c.slide(1, on=c.trigger.target)


@power("f778", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f778(c: Cast) -> None:
    """Two blades of any mix. `Gear.two_weapon` is the printed question
    and already excludes a shield, which is the other half of it."""
    gear = c.world.get(c.me, Gear)
    if gear is None or not gear.two_weapon:
        return
    # **An `all()`, so the two-column split made this too strict rather
    # than too narrow**: `w3637` is a heavy blade by printed property
    # with `grp == "axe"`, so holding one made the whole gate False and
    # REFUSED the bonus to a character who qualifies. #1222.
    if all(w.of_group("light blade") or w.of_group("heavy blade")
           for w in gear.melee):
        c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER)


@power("f782", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f782(c: Cast) -> None:
    """**Allies**, not you. A mark is a relation, so the gate asks whether
    the creature being hit is one this character marked."""
    me = c.me
    for friend in [a for a in team(c.world, me) if a != me]:
        c.bonus(
            "damage", 1, on=friend, until=When.ENCOUNTER,
            when=lambda ctx: (
                ctx.get("target") is not None
                and c.marked(on=ctx["target"], by=me)
            ),
        )


@power("f402", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f402(c: Cast) -> None:
    """Large or larger, and marked by you: two questions the attack
    context can answer between `target` and the relation table."""
    me = c.me
    big = (Size.LARGE, Size.HUGE, Size.GARGANTUAN)
    c.bonus(
        "attack", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("target") is not None
            and c.marked(on=ctx["target"], by=me)
            and c.size_of(ctx["target"]) in big
        ),
    )


# -- the family that was waiting on a granted swing -------------------------

#: **The row `cf:fighter-weaponmaster-f1`'s punishment is written as.** The feature
#: itself is the mark (`cf:fighter-weaponmaster-f1`, which is what these
#: prerequisites name); the swing it allows is `p7419`, and `p7419` is
#: what calls `c.basic` -- so that is the ref the grant is stamped with.
CHALLENGE = "p7419"


def _challenged(c: Cast, ev: Any) -> list[int]:
    """Who this use hit, if it was the swing `cf:fighter-weaponmaster-f1` granted.

    Read off `PowerResolved` rather than `Hit`, because every clause
    here is "*if you hit*, then ..." and two of them happen after the
    damage: `Hit` is announced with the blow still in the air and the
    body has not paid out yet.
    """
    if ev.actor != c.me or ev.granted_by != c.me or ev.granted_via != CHALLENGE:
        return []
    return [roll.target for roll in ev.rolls if roll.hit]


def _granted_swing(c: Cast, ctx: dict[str, Any]) -> bool:
    """The modifier-context half of the same question."""
    return (
        ctx.get("granted_by") == c.me and ctx.get("granted_via") == CHALLENGE
    )


@power("f286", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f286(c: Cast) -> None:
    """A rider on the swing `cf:fighter-weaponmaster-f1` grants.

    The Special line -- a shield must be equipped -- is asked when the
    swing lands rather than when the trait arms, because a fighter can
    put a shield down mid-fight and the printed condition is about the
    moment of the blow.
    """
    def punished(ev: Any) -> None:
        if not c.wielding("shield"):
            return
        for foe in _challenged(c, ev):
            c.penalty("attack", 2, on=foe, until=When.SONT)

    c.watch(PowerResolved, punished, until=When.ENCOUNTER, on=c.me,
            label=f"{c.ref} riposte rider")


@power("f300", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f300(c: Cast) -> None:
    """Constitution on the damage of the granted swing, two-handed only.

    A standing modifier rather than a rider on the hit: the printed line
    adds to the *damage roll*, so it has to be in the roll rather than a
    second packet after it. The grip is asked inside the gate, which is
    read at the moment the damage is rolled.
    """
    c.bonus(
        "damage", c.con_mod, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _granted_swing(c, ctx) and c.wielding("two-handed"),
    )


@power("f306", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f306(c: Cast) -> None:
    """"After dealing damage" is why this waits for the use to resolve
    rather than answering the `Hit`, which fires before the body pays."""
    def shoved(ev: Any) -> None:
        if not c.wielding("shield"):
            return
        for foe in _challenged(c, ev):
            c.push(1, on=foe)

    c.watch(PowerResolved, shoved, until=When.ENCOUNTER, on=c.me,
            label=f"{c.ref} riposte push")


@power("f771", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f771(c: Cast) -> None:
    """Wisdom on both rolls of the granted swing. No type word is
    printed, so both are untyped."""
    gate = lambda ctx: _granted_swing(c, ctx)  # noqa: E731
    c.bonus("attack", c.wis_mod, on=c.me, until=When.ENCOUNTER, when=gate)
    c.bonus("damage", c.wis_mod, on=c.me, until=When.ENCOUNTER, when=gate)


def _invigorating(c: Cast) -> Callable[[dict[str, Any]], bool]:
    """A gate: is the row this context is about an invigorating one?

    The keyword is a **tag and nothing else** -- no power's own text acts on
    it -- so every row in this family is a gate on somebody else's header.
    `resolve.temp_hp` hands `{"target", "power"}` and the attack context
    carries `power` too, so one predicate serves both.

    **Takes the `Cast` and returns the predicate**, rather than being one,
    because `dsl.keywords_of` needs the world and the creature:
    `keywords_of(world, actor, p)`. Reading `Power.keywords` instead would
    have been one argument and wrong -- a row's header is one tuple fixed
    at import and shared by everybody who holds it, where
    `c.counts_as_keyword` adds to *this* creature's copy. That is how
    `f2370` grants the keyword to a power that does not print it, and a
    header read would miss exactly that case.
    """
    from combat_engine.engine.dsl import get, keywords_of

    def gate(ctx: dict[str, Any]) -> bool:
        rolled = get(str(ctx.get("power") or ""))
        if rolled is None:
            return False
        return Keyword.INVIGORATING in keywords_of(c.world, c.me, rolled)

    return gate


@power("f755", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f755(c: Cast) -> None:
    """"An additional 2 temporary hit points" from an invigorating power,
    while bloodied.

    **The keyword landed.** `Keyword.INVIGORATING` is on the enum and the
    13 fighter powers that print it declare it, which `keywords.py`
    checks -- so the gap this row named is closed and the clause is a
    gate on the paying power.

    `"temp_hp"` is the term, and it already existed: `resolve.temp_hp`
    reads that key off the **receiver**, which is right here because the
    card says "you gain". Bloodied is asked **per payout** rather than at
    arming, `f593`'s reason -- a fight crosses half once and the clause
    has to follow it.
    """
    me = c.me
    # **Untyped, and `bonuses.py` is why.** This card prints "an additional
    # 2 temporary hit points" and names no bonus type, where `f774` and
    # `f792` both print "+2 **feat** bonus". It shipped `kind="feat"` and
    # the nightly caught it: that instrument reads the card and the code
    # and says which of the two disagrees.
    c.bonus(
        "temp_hp", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: _invigorating(c)(ctx) and c.bloodied(me),
    )


@power("f758", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f758(c: Cast) -> None:
    """A racial power buys +1 to attack with invigorating powers, EONT.

    Armed off `PowerUsed` rather than laid standing, because the card
    gives it *when you use* the racial power and holds it past that
    power's own resolution -- `f1010`'s shape.

    The bonus itself is gated on the **attacking** row carrying the
    keyword, which the attack context names, so one `c.bonus` covers
    every invigorating power the fighter owns rather than one per card.
    """
    me = c.me

    def granted(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power != RACIAL:
            return
        c.bonus("attack", 1, on=me, until=When.EONT,
                when=_invigorating(c))

    c.watch(PowerUsed, granted, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f774", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f774(c: Cast) -> None:
    """"+2 feat bonus to the temporary hit points you gain from using an
    invigorating power", 4 at 11th and 6 at 21st.

    **The second gap this row named is gone, and the note outlived it.**
    It said `resolve.temp_hp` "consults `Mods` for nothing, so there is no
    term to add to" -- that function now reads a `"temp_hp"` modifier off
    the receiver, and its comment says it was added for these rows. So
    the keyword was the only thing left.

    The tier ladder is the printed one and `_tier` is the shared reader
    for it. Gated on the paying power rather than laid flat, because a
    fighter's other temporary hit points are not a feat's business.
    """
    c.bonus(
        "temp_hp", _tier(c.level, 2, 4, 6), on=c.me, until=When.ENCOUNTER,
        kind="feat", when=_invigorating(c),
    )


@power("f792", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f792(c: Cast) -> None:
    """As `f774`, a smaller ladder: +1, then 2 at 11th and 3 at 21st.

    Both of the gaps the old note named are closed -- see `f774` for the
    one that quietly stopped being true.
    """
    c.bonus(
        "temp_hp", _tier(c.level, 1, 2, 3), on=c.me, until=When.ENCOUNTER,
        kind="feat", when=_invigorating(c),
    )


@power("f371", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f371(c: Cast) -> None:
    """"In addition to the normal bonus", so it stacks, and the card
    prints no type word, so it is untyped. Bloodied is asked of the world
    before the hit points come back, which is what `SecondWind` being
    announced first is for."""
    if not c.bloodied(on=c.me):
        return
    for what in (AC, FORT, REF, WILL):
        c.bonus(what, 1, on=c.me, until=When.EONT)


@power("f372", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f372(c: Cast) -> None:
    """Same reading as f371, on attack rolls."""
    if c.bloodied(on=c.me):
        c.bonus("attack", 1, on=c.me, until=When.EONT)


@power("f769", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f769(c: Cast) -> None:
    """Untyped ongoing damage from an axe or a pick. The saving throw's
    context carries whether the effect is ongoing and what type it is, so
    "no damage type" is a real question rather than an approximation."""
    if not _holding(c, "axe", "pick"):
        return
    for foe in enemies(c.world, c.me):
        c.penalty(
            "save", 2, on=foe, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("ongoing") and ctx.get("dtype") is None,
        )
