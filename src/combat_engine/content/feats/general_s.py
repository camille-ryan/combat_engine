"""General feats, the tail of the list: channel divinity cards, the monk
and runepriest stragglers, the ritual categories, and a long run of racial
feats.

Four shapes account for most of this file.

**The ritual category.** Nine rows here (`f3704` through `f3713`) are a
ritual category and a skill substitution and nothing else. Those are
`out_of_combat=True` -- finished rows that deliberately do nothing -- and
not gaps. `f3708` is the exception: it also prints a bonus to initiative
checks, which is `c.initiative` and a real combat consequence, so that
one is an ordinary trait.

**The channel divinity pair.** Eight feats here print nothing but "you
gain the power `fNNNb`", and the card beside them is the work. The parent
is `c.grant_row`; the card carries `group=CHANNEL_DIVINITY`, which is
what the printed "only one of these per encounter" Special line means.

**Elemental companions.** `f3724` through `f3727b` all turn on a
companion creature with an active and a passive mode. The engine now has
companions -- a shaman's spirit, a ranger's beast, a familiar -- and this
is none of them: the creature is granted by the feat itself and its page
prints no defences, no hit points and no ref, so there is nothing to put
on the board. `c.elemental_companion()` is that gap and
`c.companion_mode()` is the mode -- **not** the familiar's
`c.familiar_state()`, which these four carried until 2026-10-15 and which
said they were the same question. `Companion.passive` is documented as
"which only a familiar prints", so whether an elemental carries the flag at
all is part of the gap rather than settled. `general_c._familiar_in` shows
what the read looks like once the creature exists. The family is marked
rather than approximated. The ranger's beast, which these used to share a
symbol with, exists now. #620.

**Weapon groups are a closed set**: axe, bow, crossbow, heavy blade,
implement, light blade, mace, spear, staff, unarmed. Sickles, scythes,
flails, tomes, wands, holy symbols, glaives and halberds are all printed
here and none of them is a group this engine carries, so a bonus narrowed
to one of them is `spec.weapon_ref()` or the named family constant --
`chargen.POLEARM`, `chargen.FLAIL`. Where the printed line names a group
the engine *does* have alongside one it does not -- crossbow and wand,
spear and flail -- the half that can be said is said and the other half
is `dropped`.

**A printed Trigger keeps a row out of the action menu**, and a triggered
`action=NONE` row spends a use every time it fires, so the standing
riders here are `AT_WILL` unless the card prints a limit.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.content.powers.druid.forms import beast_row
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    DEFENCES,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_ALLY,
    PERSONAL,
    REF,
    SELF,
    WILL,
    YOU_OR_ONE_ALLY,
    Ability,
    ActionPointSpent,
    ActionType,
    AttackDeclared,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageApplied,
    DamageType,
    Dropped,
    EffectApplied,
    Gear,
    Healed,
    Hit,
    Keyword,
    MoveEnd,
    PowerResolved,
    Powers,
    PowerUsed,
    SavingThrow,
    SecondWind,
    Size,
    SkillCheck,
    SurgeSpent,
    Swap,
    TempHP,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    World,
    about_me,
    distance,
    get,
    hits_me,
    power,
)
from combat_engine.engine.components import Health, Mods, PowerPoints
from combat_engine.engine.dsl import Power
from combat_engine.engine.grid import spread
from combat_engine.engine.query import has_combat_advantage, immune_to, team
from combat_engine.engine.query import squares as squares_of

#: The barbarian card this feat pairs with. **`p4807` is the compendium's
#: other id for it and nothing declares that one**, so a gate naming it can
#: never be true -- which is what this predicate did, silently, on a row
#: carrying no marker. `feats/barbarian_b.py` and
#: `features/primal_shadow.py` both record the same decision: the ref that
#: stayed is the positional one.
_BURN_A_RAGE = "cf:barbarian-f2c0"


def _furious_on_burn(world, me: int, ev) -> bool:  # noqa: ANN001
    """`p6189`, used in answer to a hit `cf:barbarian-f2c0` landed.

    The pairing is the event the racial power was answering: it is a
    free action off a `Hit`, and `Hit` names the row that made it.
    """
    return (
        ev.actor == me
        and ev.power == "p6189"
        and getattr(getattr(ev, "trigger", None), "power", "") == _BURN_A_RAGE
    )

#: The monk's flurry, which the class page prints as a power and the
#: importer gave no ref. Four rows here trigger on it or add a use of it.
FLURRY = ("c.flurry_of_blows()",)
#: Which weapons a character may pick up is settled when it is built.
PROFICIENCY = ("chargen.proficiency()",)
#: **Retired: this was never an import gap, so it was never a `c.*` want.**
#: The note here said "the importer never captured a stat block", which
#: reads as something the ETL could fix. Checked against the compendium
#: directly: this feat's own entry carries no stat-block marker at all --
#: no hit points, no initiative, no defences -- and its plain text is the
#: prerequisite and the benefit and nothing else.
#:
#: The compendium's `Companion` table **is** imported, all 105 rows of it,
#: and its only elemental creatures are two *familiars* -- which this
#: chain's printed prerequisite forbids outright.
#:
#: So the compendium has nothing to capture, which is `defect=` by its own
#: definition rather than a verb waiting to be written. #620.
#:
#: `MODE` went with it, and for a sharper reason. Splitting these rows off
#: the familiar's symbol was right -- an elemental companion is a different
#: `Companion.kind` and may not carry the flag at all -- but naming a
#: *reader* kept them pointed at a verb that would have unblocked none of
#: them: the mode of a creature that cannot exist is unreadable whatever
#: the verb is called.
#:
#: And they were not one group. `f3725`'s remaining clause is a bonus to
#: two **skills**, which this engine does not model, so that row is
#: `narrative=` and finished -- an answer that does not depend on the
#: companion at all, and the reason it was worth reading six cards instead
#: of inheriting one marker.
NO_COMPANION_CARD = (
    "the compendium prints no stat block for the companion this feat "
    "grants: no defences, no hit points, no entry of its own, and the two "
    "elemental creatures in the Companion table are familiars this chain's "
    "prerequisite forbids"
)
#: A printed weapon the engine has no group and no ref for.
WEAPON_REF = ("spec.weapon_ref()",)
#: Lengthening somebody else's printed shift.
#: Folded into `c.extend_move(any_of=)` -- see `rogue_b.EXTEND_SHIFT`. #502.
EXTEND = ("c.extend_move(any_of=)",)


def _concealed_by(c: Cast, ref: str) -> bool:
    """Concealment laid by one named row, not concealment from anywhere.

    `query.concealment_of` answers the wide question. `c.conceal` is a
    modifier and `c.bonus` labels what it lays `"<ref> <key><amount>"`, so
    the one row's concealment is the effect on the caster whose label opens
    that way. The bare ref will not do: a row arms watches too, and those
    are effects carrying the ref as their whole label.
    """
    return any(
        eff.label.startswith(f"{ref} concealment")
        for eff in c.world.effects.of(c.me)
    )

#: The five the two spellscarred riders name.
ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.THUNDER,
)
#: What the engine's armour strings call the heavy band.
HEAVY = ("chain", "scale", "plate")
#: The two basic attacks, by the refs `engine/basic.py` declares them under.
BASICS = ("mba", "rba")

DIVINE = [Keyword.DIVINE]


# -- small shared questions -------------------------------------------------


def _gear(c: Cast) -> Gear | None:
    return c.world.get(c.me, Gear)


def _armour(c: Cast) -> str:
    gear = _gear(c)
    return gear.armour if gear is not None else ""


def _holding(c: Cast, *groups: str) -> bool:
    gear = _gear(c)
    return gear is not None and any(w.group in groups for w in gear.held)


def _implement_attack(ctx: dict[str, Any]) -> bool:
    """Is the roll being modified an implement attack?

    The four feats that narrow to one implement all gate on this *and* on
    what is in hand, because the card names both: "implement attack rolls
    that you make with a tome" is a kind of attack and a thing held. #517.
    """
    row = get(str(ctx.get("power", "") or ""))
    return row is not None and Keyword.IMPLEMENT in row.keywords


def _holding_ref(c: Cast, *refs: str) -> bool:
    gear = _gear(c)
    return gear is not None and any(w.ref in refs for w in gear.held)


def _provoking_row(ctx: dict[str, Any]) -> Power | None:
    """The row that opened this opportunity window, from `c.no_provoke(when=)`.

    `ctx["why"]` is the window's own reason and reads `"<ref> is a ranged power"`,
    so the row is its first token. **"Ranged or area" needs no test of its own**:
    `Power.provokes_on` opens this window for `ranged`, `area_burst` and `wall`
    and nothing else, so a window that exists is already one of those -- and
    re-checking the shape here would be a second copy of that rule.
    """
    return get(str(ctx.get("why", "")).split(" ", 1)[0])


def _wielding_ref(*refs: str) -> Callable[[World, int], bool]:
    """`_holding_ref` as a `(world, eid)` predicate, which is what
    `c.rolls_with(when=)` takes.

    Asked on every roll rather than once when the feat armed, because the
    swap is laid at the start of the fight and a hand can be filled with
    something else later. The ranger's style feats have the same helper for
    the same reason -- `ranger_b._wields` -- gating on a weapon *group*; this
    one gates on the ref, because the monk's strike is the only member of its
    group today and a plain unarmed attack joining it later (#282) must not
    silently inherit the feat.
    """

    def holds(world: World, eid: int) -> bool:
        gear = world.get(eid, Gear)
        return bool(gear) and any(w.ref in refs for w in gear.melee)

    return holds


def _keyword(ref: str, word: Keyword) -> bool:
    p = get(ref)
    return p is not None and word in p.keywords


def _ally_dropped(squares: int):  # noqa: ANN202
    """An ally within `squares` drops a creature.

    `Dropped` carries `actor` -- the creature going down -- and `source`,
    whoever put it there. There is no `target`, and `by_me` would read the
    `source` and answer for the wrong half of the sentence.
    """

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        who = ev.source
        if who is None or who == me or team(world, who) is not team(world, me):
            return False
        return distance(_at(world, me), _at(world, who)) <= squares

    return when


def _at(world, eid: int):  # noqa: ANN001, ANN202
    from combat_engine.engine.components import Position

    pos = world.get(eid, Position)
    return pos.square if pos is not None else (0, 0)


def _grants_ca(c: Cast, who: int, until: When) -> None:
    """"The target grants combat advantage" -- to everyone, not to me.

    `c.grants_advantage` names one beneficiary at a time and `to="team"`
    means *my* side, which is the wrong side for a creature on it. One
    relation per enemy is what the printed sentence actually says.
    """
    for foe in c.enemies():
        c.grants_advantage(on=who, to=foe, until=until)


def _grants(ref: str, card: str):  # noqa: ANN202
    """The parent half of a feat whose whole benefit is the card beside it."""

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF)
    def parent(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    parent.__name__ = ref
    parent.__doc__ = f"Hands over {card}, which is the whole of the feat."
    return parent


# -- combat advantage, second wind and the first turn -----------------------


def _melee_or_ranged(ctx: dict[str, Any]) -> bool:
    """"Your melee and ranged attacks", read off the row that made them.

    The damage context carries no `ranged` flag, so the reach of the row
    is the only place to ask.
    """
    p = get(ctx.get("power", ""))
    return p is not None and p.reach.kind in ("melee", "ranged")


@power("f3684", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3684(c: Cast) -> None:
    """"While subject to" is a window, not a duration, so the grant is held
    to the end of the encounter and taken off when the last of this
    character's save-ends holds on that enemy goes.

    `c.world.effects.of` is what makes it sayable, twice over.
    `EffectApplied` carries a label and no effect, so the hold just laid
    is picked back out of the list standing on the creature -- and when
    that hold ends, the same list answers whether another one of mine is
    still on it. One grant per enemy for the same reason: two holds are
    one window.

    The old row gave the grant its own save-ends duration instead, so an
    enemy carrying one hold rolled two saving throws and could shake the
    advantage off while still held.
    """
    me = c.me
    # **The grant must not answer itself.** What this watches for is "a
    # save-ends effect from this character on somebody else", and the grant it
    # used to lay *was* one -- so it re-answered its own application until the
    # interpreter ran out of stack. Not a slow row: unbounded, 1000 frames
    # deep, and it took three unrelated rows down with it in the wide audit
    # (p180, p3667, p7099) for no more than applying ongoing damage while
    # somebody nearby held this feat. An encounter-long grant is no longer a
    # hold of the shape this answers; the label guard is kept anyway, since
    # `c.grants_advantage` writes a fixed one and the test costs nothing.
    mine = f"{c.ref} advantage"
    grants: dict[int, Any] = {}

    def still_held(foe: int) -> bool:
        return any(
            eff.source == me
            and eff.when is When.SAVE_ENDS
            and eff.label != mine
            and not eff.ended
            for eff in c.world.effects.of(foe)
        )

    def lapsed(foe: int) -> None:
        grant = grants.pop(foe, None)
        if grant is None or grant.ended:
            return
        if still_held(foe):
            grants[foe] = grant
            return
        c.end_effect(grant, why=f"{c.ref}: nothing of mine holds it now")

    def granted(ev: Any) -> None:
        if ev.label == mine or ev.source != me or not ev.save_ends or ev.target == me:
            return
        foe = ev.target
        held = next(
            (eff for eff in sorted(c.world.effects.of(foe), key=lambda e: -e.id)
             if eff.label == ev.label
             and eff.source == me
             and eff.when is When.SAVE_ENDS
             and not eff.ended),
            None,
        )
        grant = grants.get(foe)
        if grant is None or grant.ended:
            grant = c.grants_advantage(on=foe, to="team", until=When.ENCOUNTER)
            if grant is None:
                return
            grants[foe] = grant
        c.aftereffect(held, lambda: lapsed(foe))

    c.watch(EffectApplied, granted, until=When.ENCOUNTER)


@power("f3685", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind on your turn",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3685(c: Cast) -> None:
    """"On your turn" is printed, and an ally's row can hand you a second
    wind off-turn, so the turn is asked."""
    if c.turn_of() != c.me:
        return
    for foe in [f for f in c.enemies() if c.can_see(f)][:2]:
        c.grants_advantage(on=foe, to=c.me, until=When.EONT)


@power("f3686", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind on your turn",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3686(c: Cast) -> None:
    """The ally has to be able to hear the shout, which `c.can_hear` answers.

    Written from all allies before, on the note that hearing was not
    modelled. It is now: `query.can_hear` composes `Condition.DEAFENED` --
    which seven content rows lay and nothing read until now -- with
    `query.sealed` asked of both parties.
    """
    if c.turn_of() != c.me:
        return
    mate = c.choose([a for a in c.allies() if c.can_hear(a)])
    if mate is not None:
        c.shift(3, who=mate)


@power("f3688", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3688(c: Cast) -> None:
    """`resolve.spend_surge` is the only place a surge is decremented and it
    announces every one of them -- including `c.spend_surge`, a surge paid
    for no hit points at all, which this card does **not** name.

    `SurgeSpent.healed` is what tells the two apart (#386): it carries what
    the surge paid out, and is 0 for a surge spent for nothing. So the gate
    is that it actually healed."""

    def spent(ev: Any) -> None:
        if ev.actor == c.me and ev.healed > 0:
            c.bonus("attack", 1, on=c.me, until=When.EONT)

    c.watch(SurgeSpent, spent, until=When.ENCOUNTER)


@power("f3689", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3689(c: Cast) -> None:
    """The bonus is laid at the start of the first of *my* turns rather
    than when the trait is armed: a trait is armed before initiative, and
    `until=When.EOT` measured from there expires before the turn it is
    about. Heroic tier, so the extra damage is 2.
    """
    armed = False

    def mine(ev: Any) -> None:
        nonlocal armed
        if armed or ev.actor != c.me:
            return
        armed = True
        c.bonus("attack", 1, on=c.me, until=When.EOT, once=True,
                when=lambda ctx: _keyword(ctx.get("power", ""), Keyword.WEAPON))
        c.bonus("damage", 2, on=c.me, until=When.EOT, once=True)

    c.watch(TurnStart, mine, until=When.ENCOUNTER)


# -- channel divinity: the drop-triggered pair ------------------------------


f3690 = _grants("f3690", "f3690b")


@power("f3690b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=CloseBurst(3), target=ONE_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="an ally within 3 squares of you drops a creature",
       on=Trigger(Dropped, _ally_dropped(3), "an ally drops a creature", creature=True))
def f3690b(c: Cast) -> None:
    """"Charge or make a basic attack" is the ally's pick: a
    swing at whoever is in reach, or a charge when nobody is."""
    friend = c.trigger.source
    if c.grant_basic(friend) is None:
        c.charge_one(friend)
    _grants_ca(c, friend, When.EOTNT)


f3691 = _grants("f3691", "f3691b")


@power("f3691b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=CloseBurst(3),
       target=ONE_ALLY, keywords=[Keyword.DIVINE, Keyword.HEALING,
                                  Keyword.TELEPORTATION],
       group=CHANNEL_DIVINITY,
       trigger="an enemy hits you with an attack",
       on=Trigger(Hit, hits_me, "an enemy hits you"))
def f3691b(c: Cast) -> None:
    """The swap has to happen before the redirect, because `c.redirect`
    moves the live result onto whoever is standing in the blow -- and the
    printed order is that the ally arrives in your square first.

    "You or one ally adjacent to you (other than the target)" -- the
    caster is the one the policy can answer for, so the surge is offered
    to the caster.
    """
    ally = c.target
    c.swap(ally)
    c.redirect(to=ally)
    if c.may("spend a healing surge", who=c.me):
        c.surge(on=c.me)


f3692 = _grants("f3692", "f3692b")


@power("f3692b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_REACTION, reach=PERSONAL, target=SELF,
       keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="an enemy hits you with an attack",
       on=Trigger(Hit, hits_me, "an enemy hits you"))
def f3692b(c: Cast) -> None:
    """Heroic tier, so 2 extra damage. The rider is a watch rather than a
    `c.vulnerable`, because it is "each time you or an ally hits" -- a
    thing that happens on the blow, not a property of the creature, and
    vulnerability would pay out for a hit by anybody at all."""
    foe = c.trigger.attacker
    c.shift(3)
    friends = {c.me, *c.allies()}

    def struck(ev: Any) -> None:
        if ev.target == foe and ev.attacker in friends:
            c.flat(2, on=foe, hit=ev)

    c.watch(Hit, struck, until=When.EONT)


f3693 = _grants("f3693", "f3693b")


def _melee_hit_adjacent(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    from combat_engine.engine.triggers import by_melee

    return (
        ev.attacker == me
        and by_melee(world, me, ev)
        and distance(_at(world, me), _at(world, ev.target)) <= 1
    )


@power("f3693b", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="you hit an adjacent enemy with a melee attack",
       on=Trigger(Hit, _melee_hit_adjacent, "you hit an adjacent enemy", creature=True))
def f3693b(c: Cast) -> None:
    """The escape clause is a hold the creature buys its way out of:
    `c.endable` puts the free action on the target's own menu, because
    the hold sits on the target, and `then=` is the five damage it costs
    to take it. Heroic number only -- the two tiers above are out of
    scope."""
    foe = c.trigger.target
    c.endable(
        c.immobilized(on=foe, until=When.SAVE_ENDS),
        ActionType.FREE,
        then=lambda: c.flat(5, on=foe),
    )


@power("f3695", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3695(c: Cast) -> None:
    """Heroic tier, so +2. And the interrupt half is written: the retarget
    the old note was waiting for had already landed.

    **`resolve.attack` reads the target back off the event**, and says so
    in a comment that is this row's whole answer -- *"an immediate
    interrupt may have moved the attack... the closure captured the
    parameters instead, so assigning `ev.target` did nothing at all and
    failed silently."* It does not any more, so setting
    `AttackDeclared.target` moves the blow.

    Armed as a watch rather than declared with `on=`, because the row holds
    a standing modifier **and** a printed trigger and a declared trigger
    would mean the Will bonus is never laid. `Window.BEFORE` is what makes
    it an interrupt: the handler runs before `resolve`'s own callback picks
    the target up.

    The cost is not written on its own -- it buys the retarget, and a
    character paying hit points for nothing is not the card. So it is
    taken inside the branch, after an ally has been chosen, and
    `unpreventable=True` is the printed "you cannot reduce this damage in
    any way"."""
    c.bonus(WILL, 2, kind="feat", on=c.me, until=When.ENCOUNTER)

    def interrupt(ev: AttackDeclared) -> None:
        if ev.target != c.me or ev.vs is not WILL:
            return
        if ev.attacker in (c.me, *c.allies()):
            return
        beside = [mate for mate in c.allies() if c.adjacent(to=mate)]
        if not beside:
            return
        if not c.may("take 5 damage to put the attack on an ally"):
            return
        mate = c.choose(sorted(beside), c.ref)
        if mate is None:
            return
        c.flat(5, on=c.me, unpreventable=True)
        ev.target = mate

    c.watch(
        AttackDeclared, interrupt, until=When.ENCOUNTER, on=c.me,
        window=Window.BEFORE, label=c.ref,
        action=ActionType.IMMEDIATE_INTERRUPT,
    )


f3696 = _grants("f3696", "f3696b")


def _ally_dropped_one_open(world: World, me: int, ev: Any) -> bool:
    """... "a creature granting combat advantage to him or her". The blow that did it says
    so, since the creature is down by now."""
    if not _ally_dropped(5)(world, me, ev):
        return False
    blow = next((e for e in reversed(world.bus.log) if isinstance(e, Hit)
                 and e.attacker == ev.source and e.target == ev.actor), None)
    result = getattr(blow, "result", None)
    return bool(result is not None and result.advantage)


@power("f3696b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=CloseBurst(5), target=ONE_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="an ally within 5 squares of you drops a creature",
       on=Trigger(Dropped, _ally_dropped_one_open, "an ally drops a creature", creature=True))
def f3696b(c: Cast) -> None:
    """Heroic tier, so 5 temporary hit points.

    `c.conceal` with `total` left off is the printed partial kind, and
    `When.EOTNT` is "his or her next turn" -- the ally's, not mine.
    """
    friend = c.trigger.source
    c.temp_hp(5, on=friend)
    c.conceal(on=friend, until=When.EOTNT)


# -- monk -------------------------------------------------------------------


@power("f3697", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f3697(c: Cast) -> None:
    """A second use of the monk's flurry in a turn the action point bought.

    **Written: the body was already right and wanted one keyword.** The
    measurement below is what it was marked on, and it was exact --
    `c.restore_use` could not hand back a `once_per_round` row because it
    guards on `times(ref) == 0` and an at-will never increments `used`.
    `once_per_round=True` clears the round mark in `Powers.last_round`
    instead, which is the budget `dsl.usable` actually refuses on. Nothing
    else here changed.

    It clears only the mark and not a use, which matters for a row that is
    once-per-round *and* limited: the card grants a second use this turn
    and says nothing about the daily budget.

    The original probe, kept because it is the evidence:

        times(ref)                           0
        usable, after the round is noted     (False, 'already used this round')
        c.restore_use(ref)                   False
        usable, after restore_use            (False, 'already used this round')

    Both printed conditions were read correctly, the watch armed, and then
    nothing happened -- the "drawable and inert" fault rather than a clause
    missing, which is why it was `todo=` and not `dropped=`: the restore
    **is** the whole effect.

    **353** rows in the tree are once-per-round, so the keyword is not a
    one-row convenience. The note said 317 and the count has grown; it is
    one query over `dsl.REGISTRY` rather than a number to carry.

    `items/implement_c.i724x1` wanted the
    same thing for the same reason and carried the same symbol, found by
    the agent reading that file -- this row was its side finding, and it
    is the kind only a neighbour notices, because an unmarked inert feat
    looks finished from every angle `todo.py` and `audit.py` can see.

    **The flurry has a ref now.** `c.flurry_of_blows()` names whichever of the five
    the tradition granted (#277), so "your flurry of blows power" is a row this can
    hand a use back to.

    Both printed conditions are checked, and in the order the card states them: the
    point must have been spent, and the flurry must **already** have been used this
    turn -- `Powers.last_round` records the round a row was last used, which is that
    question on the creature's own turn. Without the second test this would hand out
    a use to a monk that had not spent one, which is a different and better feat.

    `c.restore_use` rather than a second grant: the flurry is a class feature with a
    budget, and giving the budget back is what "you can use it a second time" means.
    """
    me = c.me

    def spent(ev: ActionPointSpent) -> None:
        if ev.actor != me:
            return
        flurry = c.flurry_of_blows()
        known = c.world.get(me, Powers)
        if not flurry or known is None:
            return
        if known.last_round.get(flurry) != c.world.round:
            return
        c.restore_use(flurry, on=me, once_per_round=True)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f3698", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f3698(c: Cast) -> None:
    """Dexterity in place of Strength on a basic attack made with the monk's
    strike, and the flurry retriggered off an opportunity attack with it.

    `mba` is the ref to swap, not the monk's weapon: the card says "when
    making a melee basic attack **with** your `w3678`", so the
    row being rolled is the basic attack and the strike is the gate on it.
    Gated with `when=` rather than checked once, because the swap is laid
    when the feat arms and a hand can be filled later.

    **`todo` became `dropped`**: the row plays, with one of its two
    sentences missing.

    Only the attack half of "attack rolls and damage rolls" lands.
    `Attack.ability_for` reads the swap, so the roll is right; `mba`'s damage
    names its modifier in its own body and is not this row's to rewrite.
    """
    c.rolls_with("mba", Ability.DEX, when=_wielding_ref("w3678"))

    # **"Your flurry of blows power" is whichever one the tradition granted**, and
    # `c.flurry_of_blows()` names it -- there are five and a row naming any single
    # ref would be right for a fifth of the monks holding it. #277.
    #
    # Asked inside the watch rather than once when the feat arms: a monk could in
    # principle gain the feature later, and the ref costs a registry scan over
    # what it knows rather than a board query.
    me = c.me

    def struck(ev: Hit) -> None:
        if ev.attacker != me or not getattr(ev, "opportunity", False):
            return
        if not _wielding_ref("w3678")(c.world, me):
            return
        flurry = c.flurry_of_blows()
        if flurry:
            c.use_power(flurry, on=ev.target)

    c.watch(Hit, struck, until=When.ENCOUNTER, on=me, label=c.ref, waits=True)


@power("f3699", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:ki-focus", "w3678"))
def f3699(c: Cast) -> None:
    """*"You gain training in Athletics or Acrobatics. You also gain the
    monk's `cf:monk-f1` feature and gain proficiency with ki focuses."*

    Three clauses and each lands somewhere different, which is why the
    body is one line.

    * **The training is a column.** `feat.trains_choice` holds
      `acrobatics,athletics` and `chargen._trained_skills` draws one, which
      is where training belongs: the sheet is made before there is a board.
    * **The ki focus is the header.** `chargen.proficiency` reads
      `Power.proficiency` and resolves `w:ki-focus` out of
      `chargen.IMPLEMENTS`, so the permission and the object both arrive at
      build time.
    * **The feature is the grant**, and it was the wait. This carried
      `todo=("cf:monk-f1",)` -- a ref rather than a symbol, which is
      `blocked._one`'s form for *"that row being written"* -- and the note
      was exact about why: granting it then *"would hand over a card
      refused in play"*. `cf:monk-f1` is finished now, so the grant is the
      sentence.

    **`w3678` joins the header, because the feature IS a weapon.** The
    monk's own strike reaches a monk through
    `chargen.CLASSES["monk"].weapons`, and a swordmage taking this feat is
    on no such line -- so without the ref the character would hold the
    feature and nothing to swing with it. `PRINTED` carries `w3678`, and
    `chargen.proficiency` feeds `outfit`, which is what puts it in the
    hand.

    That ref also carries `natural=True`, so the printed *"you must have a
    hand free"* comes with it: `Gear.melee` withholds it when both hands
    are full and `Gear.wield` never stows it. One field, and the feat
    inherits the rule rather than restating it.
    """
    c.grant_row("cf:monk-f1", on=c.me, until=When.ENCOUNTER)


@power("f3700", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, )
def f3700(c: Cast) -> None:
    """An unarmed strike where the rows ask for a light blade.

    `w3678` is the monk's unarmed strike and its group is `unarmed`, so the
    waiver is keyed on that group: there is one weapon in it and naming the
    group and the slug come to the same thing.
    """
    c.counts_as("light blade", holding="unarmed")
@power("f3701", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f3701(c: Cast) -> None:
    """Written. The cover half was the last of it and the read site took a
    context.

    The trigger was already here -- `c.flurry_of_blows()` names whichever
    flurry the tradition granted (#277), so the watch is `PowerUsed` with
    two equalities -- and the flanking half already paid out. What was
    missing was downstream of the row entirely: `query._carried_cover` asked
    the carried `"cover"` modifier with `{}`, so any narrowing read false.
    `query.cover_between` passes the attack context down now. #644.

    **"Ranged and area" is two kinds, not four.** `Range.kind` separates
    `area_burst` and `wall` -- which are area attacks -- from `close_burst`
    and `close_blast`, which are not, and this card covers the holder
    against the first pair only. `dsl.AREA_OR_CLOSE` holds all four and is
    the wrong set for this line; using it would shelter a monk from the
    dragon breathing on it.
    """
    me = c.me

    def _from_a_distance(ctx: dict[str, Any]) -> bool:
        return bool(ctx.get("ranged")) or ctx.get("reach") in ("area_burst", "wall")

    def flurried(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power != c.flurry_of_blows():
            return
        if not _holding(c, "staff"):
            return
        c.cannot_be_flanked(on=me, until=When.EONT)
        c.cover(on=me, until=When.EONT, when=_from_a_distance)

    c.watch(PowerUsed, flurried, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f3702", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3597",),
       implemented_in=("p7448", "p11207", "p13123", "p16131", "p16132"))
def f3702(c: Cast) -> None:
    """**Both of this row's old markers were false.** It claimed the sickle
    could not be asked for and that the flurry had no ref. Neither holds:

    * `_holding_ref(c, "w3597")` is in this file and the weapon table
      carries `w3597` -- `query.holding` matches a ref as well as a group,
      precisely so a card naming one weapon has something to ask. A sickle not
      being one of the ten groups was never the obstacle.
    * `c.flurry_of_blows()` arrived with #277 and f3701, directly above, uses
      it for the identical trigger.

    The proficiency half is a **column, read by chargen**, and a
    proficiency is not a thing that happens in a round -- which is why this
    row sat marked for play while that half worked.

    **The swap half is written now, in the five bodies**, and the route is
    the one the old note worked out and could not take. The clause is a
    **replacement**: the chosen target *"instead takes ongoing damage equal
    to the damage that you would have dealt"*. `PowerUsed` is announced
    before the body runs, so there is nothing to read yet, and by the time
    the damage lands it is already paid -- a watch hung here could only
    *add* the burn on top, which is stronger than the card.

    `c.pre_empt` is not the route either, and `drivers.flurry_traded` rules
    on it in as many words: this card names the monk's *feature*, a monk
    holds whichever of the five `FLURRIES` its tradition granted, and five
    is a finite list, so `content/CLAUDE.md`'s rule applies and the clause
    goes into each body behind `c.feat`. `c.pre_empt` is for a feat naming
    a *class* of powers with no list to edit. `f3171` is the worked twin
    and `powers/monk/level_0._forgo_for_necrotic` was the shape to copy:
    one helper, five call sites, each gating the body's own `c.flat`.

    So `powers/monk/level_0._burn_instead` is that sibling -- gated on
    `c.feat("f3702")`, `query.holding(..., "w3597")` and the printed
    adjacency, taking the amount the body was about to deal and returning
    True so the body skips its damage line. The amount is computed inside
    each flurry off a different ability, which is why the five bodies carry
    the clause and this row carries only the pointer.

    **`implemented_in=` and no marker, which is what `#550` requires and
    what no symbol was ever going to announce.** The old `todo` could not
    resolve by construction -- `blocked._surface` indexes `engine/`,
    `chargen/`, `etl/` and `spec` and nothing else, so an owner of `monk`
    is a hard False for ever -- and a ref-shaped spelling would have been
    worse, resolving True against five declared rows and reporting this
    feat ARRIVED with nothing written.

    **One note the old text got wrong**, and it is why the helper asks
    about adjacency at all: it said *"choose one target of the power that
    is adjacent to you needs no choosing: all five flurries are
    `target=ONE_CREATURE` over `Melee(1)`"*. The choosing half is right and
    the adjacency half is not. `p16132` is `Melee(2)`, and `f3319` lays a
    `"reach"` stretch that puts any of the five at ten squares -- so the
    one target is not always next to the monk and the printed word has to
    be asked."""


# -- runepriest -------------------------------------------------------------


@power("f3703", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3614", "w3615"))
def f3703(c: Cast) -> None:
    """Both halves. Polearm is a printed group the weapon table carries
    and `chargen` now deals, so the slide has something to hang on. It
    rides on a `Hit` rather than a declared trigger because a row with a
    printed Trigger is kept out of the action menu, and this one has no
    per-fight limit to spend."""
    me = c.me

    def struck(ev: Any) -> None:
        row = get(ev.power)
        if (
            ev.attacker == me
            and row is not None
            and row.usage.name == "AT_WILL"
            and _holding(c, "polearm")
        ):
            c.slide(1, on=ev.target)

    c.watch(Hit, struck, until=When.ENCOUNTER, waits=True)


@power("f3704", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3704(c: Cast) -> None:
    """Ritual mastery and scroll scribing. No combat consequence at all."""


# -- the ritual categories --------------------------------------------------


@power("f3705", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3705(c: Cast) -> None:
    """Skill substitution when talking to things, and a binding ritual."""


@power("f3706", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3706(c: Cast) -> None:
    """Performing rituals faster, and making alchemical items."""


@power("f3707", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3707(c: Cast) -> None:
    """A Bluff bonus and a deception ritual's components."""


@power("f3708", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3708(c: Cast) -> None:
    """The one in this run with a combat half. `c.bonus("initiative", ...)`
    is read by nothing -- `c.initiative` is the only door to the order --
    and the divination clauses beside it are ritual mastery, which is
    not a dropped clause but a thing outside a fight entirely."""
    c.initiative(2, on=c.me, kind="feat")


@power("f3709", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3709(c: Cast) -> None:
    """Substituting a knowledge skill for Endurance, out of a fight."""


def _my_heal_check(purpose: str):  # noqa: ANN202
    """A Heal check of mine, for that printed purpose, that SUCCEEDED.

    `skills.check` stamps `purpose` on both `CheckDeclared` and
    `SkillCheck` -- added for a card reading "a Bluff check to gain combat
    advantage" -- and `actions._first_aid` passes `"second wind"` and
    `"saving throw"` for its two uses. So "a Heal check to grant second
    wind" is askable without reading a DC back out of the event, which is
    the fragile shape that would have been the alternative.
    """

    def mine(world, me: int, ev) -> bool:  # noqa: ANN001
        return (getattr(ev, "actor", None) == me
                and getattr(ev, "skill", "") == "heal"
                and getattr(ev, "purpose", "") == purpose
                and bool(getattr(ev, "success", False)))

    return mine


@power("f3710", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3710(c: Cast) -> None:
    """**Written, and the engine half is what it was waiting for.** The
    note below is the diagnosis, kept verbatim; what landed is at the end.

    Re-aimed twice over. `events.SkillCheck` exists and is declarable,
    so "when you succeed on a check" is not the gap; `c.second_wind` is
    the one door to a second wind and already lays the defence bonus the
    first clause is about, so `c.grant_action('second wind')` is not it
    either.

    **Two of the three things that note went on to say are false now, and
    the gap is narrower than any of them.** It read "nothing offers one, so
    no `SkillCheck` with that skill is ever announced, and the event names
    an `actor` and no patient".

    * A Heal check **is** rolled in a fight: `actions.take`'s `stabilise`
      calls `skills.check(world, actor, "heal", STABILISE_DC)`, so the
      event is announced with that skill.
    * `SkillCheck` carries a patient. `skills.check` takes `target=` and
      puts it on the event, and it also stamps a `purpose` attribute --
      added for exactly this shape of card, "a Bluff check to gain combat
      advantage", so "a Heal check **to grant second wind**" has somewhere
      to be said.

    What is genuinely missing is the *other* first-aid actions. The engine
    offers one use of first aid -- stabilising a dying ally -- and this card
    is about the two it does not: granting an adjacent ally its second wind,
    and granting a save. Neither is an `Action` kind, so neither check is
    ever rolled and there is no success to ride on.

    The symbol is kept rather than re-spelled: `f1390` and `i650x1` wait on
    the same absence, and `f1390`'s own note -- "nothing says a Heal check
    is what allowed [a second wind]" -- is this gap from the other side.
    A new action kind also owes a policy term, which is a second component
    and not something a marker here should name.

    ## What landed

    `actions._first_aid` offers the two uses the engine was missing, off
    the printed block on PHB Deluxe page 186 -- *Use Second Wind* at DC 10
    and *Grant a Saving Throw* at DC 15, both a standard action on an
    **adjacent** ally. `FIRST_AID_WIND_DC` and `FIRST_AID_SAVE_DC` carry
    the quotes. The policy terms landed with them, which is what
    `drivers.kinds_named` exists to force.

    **This card's first clause only means anything because the base use
    withholds the bonus.** The page says the granted second wind gives
    *"no defense bonuses"*; this card says *"the subject gains the defense
    bonus that second wind normally grants"*. So `c.second_wind` grew
    `defences=False`, `_first_aid` passes it, and this row hands it back.
    The two interlock, and writing either without the other would have
    been wrong in opposite directions.

    **Both clauses ride the `purpose` field rather than a DC.**
    `skills.check` stamps it and `_first_aid` passes `"second wind"` and
    `"saving throw"`, so "a Heal check to grant second wind" is a gate and
    not an inference from the number it beat.

    The save clause is a `+2` spent by the next throw, which is the throw
    `_first_aid` rolls immediately after the check it is gated on --
    `Effects.save` reads `holder.total("save", ctx)`, so the bonus has a
    reader. `once=True` so it pays for that throw and not every later one.

    The ritual clause is out of combat and carries no marker, like the
    three rows below it.

    **A standing trait with two watches, not a declared trigger**, because
    the card prints **two** different moments -- one Heal check to grant a
    second wind, another to grant a save -- and a row holds one `on=`.
    Writing it with a declared trigger would have made the second clause
    unreachable: the body only runs when the declared one fires."""
    me = c.me

    def gave_a_wind(ev: SkillCheck) -> None:
        if not _my_heal_check("second wind")(c.world, me, ev):
            return
        subject = getattr(ev, "target", None)
        if subject is None:
            return
        # The bonus the granted second wind withheld, in the shape
        # `c.second_wind` lays it: all four defences, untyped, until the
        # start of the subject's next turn.
        for defence in DEFENCES:
            c.bonus(defence, 2, until=When.SONT, on=subject, kind="untyped")

    def gave_a_save(ev: SkillCheck) -> None:
        if not _my_heal_check("saving throw")(c.world, me, ev):
            return
        subject = getattr(ev, "target", None)
        if subject is None:
            return
        # Spent by the throw `_first_aid` rolls immediately after the
        # check this is gated on. `once=True` so it pays for that one and
        # not every save for the rest of the fight.
        c.bonus("save", 2, once=True, on=subject, kind="power")

    # **Gated inside each handler, because `c.watch` takes no `when=`.**
    # `_my_heal_check` is a `(world, me, ev)` predicate so it reads the
    # same whether a `Trigger` asks it or a handler does -- which is what
    # lets the two clauses share one spelling of "a Heal check of mine,
    # for that purpose, that succeeded".
    for purpose, clause in (("second wind", gave_a_wind),
                            ("saving throw", gave_a_save)):
        c.watch(SkillCheck, clause, until=When.ENCOUNTER, on=me,
                label=f"{c.ref} {purpose}")


@power("f3711", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3711(c: Cast) -> None:
    """Scrying rituals and the DC to notice a sensor."""


@power("f3712", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3712(c: Cast) -> None:
    """Travel rituals and overland speed."""


@power("f3713", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3713(c: Cast) -> None:
    """Finding and disabling traps, and warding rituals."""


# -- the elemental line -----------------------------------------------------


@power("f3716", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3716(c: Cast) -> None:
    """Two skill bonuses and a language."""


@power("f3718", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3718(c: Cast) -> None:
    """Two triggers for one payout. `Bloodied` carries `actor` and nothing
    else, and being knocked unconscious arrives as a `ConditionApplied`,
    whose subject is `target` -- `about_me` is false on that one forever.
    """

    def burn(_ev: Any) -> None:
        near = [e for e in c.enemies() if c.distance(e) <= 2]
        if not near:
            return
        victim = c.choose(near, "who takes the fire")
        if victim is not None:
            c.flat(c.con_mod, dtype=DamageType.FIRE, on=victim)

    def bloodied(ev: Any) -> None:
        if ev.actor == c.me:
            burn(ev)

    def out(ev: Any) -> None:
        if ev.target == c.me and ev.condition is Condition.UNCONSCIOUS:
            burn(ev)

    c.watch(Bloodied, bloodied, until=When.ENCOUNTER, once=True)
    c.watch(ConditionApplied, out, until=When.ENCOUNTER)


@power("f3719", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind while on an earthen or stone surface",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3719(c: Cast) -> None:
    """Resist 5 to everything for a turn, for taking a second wind with
    the right stuff underfoot.

    **The old note diagnosed the gap exactly and `Grid.material` is it.**
    It said *"the gap is a per-square material, independent of whether
    that square is hard going"*, and that is what was built -- a map of
    what a square is made of, with `Grid.ground` for the board where no
    square differs, read through `c.surface`.

    **It also correctly refused the near-miss, which is why this row is
    worth reading before writing another one like it.**
    `DIFFICULT_LABELS` holds `earth`, `earthen construction`, `stone` and
    `uneven stone`, so a gate keyed on it would have compiled and looked
    right -- and it labels *rough going*, written only by
    `c.zone(difficult=)`. A plain stone floor carries no entry, so the
    gate would have been False on every board and True only where some
    other row had laid a difficult patch and happened to name it the same
    word: `#598`'s dead-gate shape, in the direction that is hardest to
    notice. The two sets stay separate for that reason.

    **All four spellings, because the card says "earthen or stone".**
    Uneven stone is still stone and an earthen construction is still
    earthen; asking for the two bare words would make the row weaker than
    its card on a floor some other row had described more precisely.

    `c.resist` with no damage type is resist-all, which is the printed
    line. The 21st-level rung is carried because it costs one comparison
    and the alternative is a row that is wrong above heroic tier.
    """
    if not c.surface("earth", "earthen construction", "stone",
                     "uneven stone"):
        return
    c.resist(10 if c.level >= 21 else 5, until=When.EONT)


@power("f3720", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3720(c: Cast) -> None:
    """"Your next saving throw" is `once=True` on a bonus that lasts the
    encounter: the modifier is read by `durations` when a save is rolled
    and spent by the first one."""

    def hurt(ev: Any) -> None:
        if (
            ev.target == c.me
            and any(d in ELEMENTS for d in ev.types())
            and ev.source is not None
            and ev.source != c.me
            and team(c.world, ev.source) is not team(c.world, c.me)
        ):
            c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, once=True)

    c.watch(DamageApplied, hurt, until=When.ENCOUNTER)


@power("f3721", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3721(c: Cast) -> None:
    """All three halves. "You count as having the aquatic keyword" is a
    type word laid on the creature, and `c.set_origin` is where a word a
    character's row cannot carry is written: `c.kinds_of` reads it back
    for character and monster alike, which is what `c.is_kind("aquatic")`
    asks below.

    The bonus is gated rather than skipped outside water because
    `c.terrain` is a fact about the fight and is true or false for all of
    it -- so asking once, when the trait is armed, is the same answer.
    """
    c.mode("swim", c.speed_of(), on=c.me, until=When.ENCOUNTER)
    c.set_origin("aquatic", on=c.me, until=When.ENCOUNTER)
    if c.terrain("aquatic"):
        c.bonus(
            "attack", 2, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: not c.is_kind("aquatic", ctx.get("target")),
        )


@power("f3722", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3722(c: Cast) -> None:
    """Rough ground is ignored on a charge or a run, out of heavy armour.

    Two kinds, so two calls: the scope is keyed on the move kind and a
    charge and a run are different kinds, which is right -- this feat says
    nothing about an ordinary walk and the previous version granted one.

    The armour half is asked once, when the trait is armed, which is the
    same reading it had before: a creature does not change armour mid-fight.
    """
    if _armour(c) not in HEAVY:
        c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="charge")
        c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="run")


@power("f3724", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, defect=NO_COMPANION_CARD)
def f3724(c: Cast) -> None:
    """The companion itself, and the companion has no card.

    **Defect, not a verb.** Checked against the compendium rather than
    inferred: this feat's own entry carries no stat-block marker at all --
    no hit points, no initiative, no defences -- and the `Companion`
    table's only elemental creatures are two familiars, which this chain's
    printed prerequisite forbids. So there is nothing for `c.summon_inline`
    to be handed and nothing an importer could capture. See
    `NO_COMPANION_CARD`. #620.

    The per-feat defence bonus is the second half and is unreachable for
    the same reason: a bonus on a creature that cannot be put on the board.
    """


@power("f3725", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       swap=Swap(2, utility=True),
       narrative=("skill:insight", "skill:perception"))
def f3725(c: Cast) -> None:
    """A power swap, done, and a bonus to two skills.

    **Finished, and the one of these rows that is not blocked on the
    companion.** The swap is the header's `Swap(2, utility=True)`, read by
    `chargen.power_swap` through `getattr(REGISTRY.get(ref), "swap", None)`.
    The other clause is "+2 power bonus to Insight checks and Perception
    checks": there are no skill checks on this board, so neither bonus has
    anything to apply to and the row has no combat meaning left to write.
    `narrative=` rather than `dropped=`, because nothing is missing from
    the engine -- a skill bonus is not a clause this engine is merely
    lacking, it is one with no board state to touch.

    **It reports quiet rather than inert, and the reason is a gap in the
    marker grammar, not in this row.** Of 56 rows carrying `swap=`, this is
    the only one whose body is empty -- every other one has a clause that
    fires -- so the row went SILENT the moment it stopped being refused.
    `out_of_combat=True` is the field that would answer for that and
    `power()` refuses it beside `narrative=`; it would also be the wrong
    home, because `audit.py` `continue`s an inert row without running it,
    so the claim could never go red. `KNOWN_SILENT` keeps the row
    *executed* and records why it says nothing. #633.

    Worth stating because inheriting the group's `c.companion_mode()`
    marker said the opposite. Even with the creature on the board, this
    clause would still be two skill bonuses. #620.
    """


@power("f3725b", level=1, cls="", usage=DAILY, action=MOVE,
       reach=CloseBurst(10), target=SELF, keywords=[Keyword.TELEPORTATION],
       defect=NO_COMPANION_CARD)
def f3725b(c: Cast) -> None:
    """Swap places with the companion, which has no card.

    Blocked on `f3724`'s defect: the teleport is `c.swap_places`-shaped and
    sayable, but there is no creature to swap with. See
    `NO_COMPANION_CARD`. #620.
    """


@power("f3726", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, defect=NO_COMPANION_CARD)
def f3726(c: Cast) -> None:
    """A surge pays out to everyone standing next to the companion.

    Blocked on the same defect as `f3724`: every clause measures from a
    creature the compendium gives no card for. Both halves are otherwise
    sayable -- `Healed` carries the surge and `c.within(1, of=)` the ring --
    so if the companion ever arrives this is a short row. #620.
    """


@power("f3727", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       swap=Swap(6, utility=True),
       defect=NO_COMPANION_CARD)
def f3727(c: Cast) -> None:
    """A power swap, done, and an attack bonus measured from the companion.

    **The swap is the header's** `Swap(6, utility=True)`, which chargen
    honours. What is left -- "+1 to attack rolls against bloodied creatures
    that are adjacent to it, while it is in active mode" -- measures from
    the companion, so it is blocked on `f3724`'s defect and not on a
    reader. A `c.companion_mode()` would have left this row exactly as
    dead. #620.
    """


@power("f3727b", level=1, cls="", usage=DAILY,
       action=ActionType.IMMEDIATE_REACTION, reach=CloseBurst(1),
       target=NO_TARGET, defect=NO_COMPANION_CARD)
def f3727b(c: Cast) -> None:
    """Blocked on `f3724`'s defect: it is about the companion, and the
    compendium prints no card for it. See `NO_COMPANION_CARD`. #620.
    """


@power("f3729", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3729(c: Cast) -> None:
    """`c.resist` adds to whatever is already stored for the type, which
    is exactly the printed "if you already have fire resistance, it
    instead increases by 5" -- so one call says both sentences. Heroic
    tier, so 5.

    A watcher rather than a declared trigger: the resistance has to be
    standing from the start of the fight, and a triggered row is not armed
    until its trigger fires. The extra die is fire and carries that type
    of its own."""
    me = c.me
    c.resist(5, DamageType.FIRE, on=me, until=When.ENCOUNTER)

    def winded(ev: SecondWind) -> None:
        if ev.actor != me:
            return
        c.bonus("damage", 0, dice="1d6", on=me, until=When.EONT,
                when=_melee_or_ranged, dtype=DamageType.FIRE)

    c.watch(SecondWind, winded, on=me, until=When.ENCOUNTER)


@power("f3733", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3733(c: Cast) -> None:
    """The damage half of the same spellscarred pair as `f3720`."""

    def hurt(ev: Any) -> None:
        if (
            ev.target == c.me
            and any(d in ELEMENTS for d in ev.types())
            and ev.source is not None
            and ev.source != c.me
            and team(c.world, ev.source) is not team(c.world, c.me)
        ):
            c.bonus("damage", 2, on=c.me, until=When.EONT)

    c.watch(DamageApplied, hurt, until=When.ENCOUNTER)


# -- implement and weapon accuracy ------------------------------------------


@power("f3736", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3736(c: Cast) -> None:
    """A tome is one implement among many and the engine's only implement
    group is "implement", so the accuracy half cannot be narrowed to it.

    The conjuration half is re-laid at the start of each of my turns
    rather than once: a conjuration put down on round three has to start
    granting then, and enemies walk in and out of the ring.

    **"Immune to fear is immune to this" is written now.** The note here
    said the gap was "keyword immunity on the creature and not a reader",
    which was the right diagnosis: `Defences.immune_keywords` is that
    field, and the facts were already in `game.db` -- `monster.immune`
    holds the printed token and `loader` was filtering the column to
    damage types, dropping **Immune fear on 61 monsters**.
    `query.immune_to` answers a `Keyword` beside a `Condition`. #560.
    """

    # The accuracy half, which was not written: "a tome" had nothing to name,
    # so the row carried only its conjuration clause. `w:tome` exists now.
    c.bonus("attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: (_implement_attack(ctx)
                              and _holding_ref(c, "w:tome")))

    def ring(ev: Any) -> None:
        if ev.actor != c.me:
            return
        things = [*c.my_zones(), *c.servants()]
        for foe in c.enemies():
            # "An enemy immune to fear is immune to this." The ring is a
            # fear effect, so a creature that cannot be frightened does not
            # start granting combat advantage for standing beside it. #560.
            if immune_to(c.world, foe, Keyword.FEAR):
                continue
            if any(c.adjacent_to(thing, foe) for thing in things):
                c.grants_advantage(on=foe, to="team", until=When.EONT)

    c.watch(TurnStart, ring, until=When.ENCOUNTER)


@power("f3738", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:orb", "w:rod", "w:staff", "w:wand"))
def f3738(c: Cast) -> None:
    """Heroic tier, so +1. "Any weapon or implement with which you have
    proficiency" is everything the creature can actually swing, so the
    gate is on the power rather than on the gear: arcane, or one of the
    two basic attacks."""

    def arcane_or_basic(ctx: dict[str, Any]) -> bool:
        ref = ctx.get("power", "")
        return ref in BASICS or _keyword(ref, Keyword.ARCANE)

    c.bonus("attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=arcane_or_basic)


@power("f3739", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3739(c: Cast) -> None:
    """Crossbow is a group; a wand is not.

    **Drawing is charged, so the wand half lands.** The old note said gear
    handling costs no action and there was nothing to make cheaper;
    `actions._wielding` has offered a draw at the printed minor since a
    ranger who sheathed a bow could otherwise never pick it up, and
    `c.draws_free` is the verb that lowers that price. `only=` narrows the
    cheap rate to the one weapon the card names, which is why the rest of
    the character's gear still costs a minor.

    **The reload clause lands now, so nothing is dropped.** The old note
    said "there is no load at all, so there is no cost to reduce", and it
    was right: firing left a crossbow loaded forever. A `load minor`
    weapon is empty after it fires and `actions._loading` offers the
    reload at the printed minor, which is what `c.loads_free` lowers.
    #675, #725."""
    c.loads_free(only="crossbow", on=c.me, until=When.ENCOUNTER)
    c.draws_free(per_turn=1, only="w:wand", stows=True, on=c.me, until=When.ENCOUNTER)
    # "with a crossbow **or a wand**". The wand half had no way to be said:
    # crossbow is a group and a wand is one implement among eight, so this
    # asks the group for one and the ref for the other.
    c.bonus("attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: (_holding(c, "crossbow")
                              or _holding_ref(c, "w:wand")))


@power("f3740", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3740(c: Cast) -> None:
    """"Any weapon with which you have proficiency, and a wand or another
    bard implement" is everything in hand, so the accuracy half is
    ungated. The forced-movement half is `c.forces`, which takes the
    gate the damage side does not."""
    c.bonus("attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER)
    c.forces(1, on=c.me, until=When.ENCOUNTER,
             when=lambda ctx: _cls_of(ctx.get("power", "")) == "bard")


def _cls_of(ref: str) -> str:
    p = get(ref)
    return p.cls if p is not None else ""


def _one_handed_melee(c: Cast) -> bool:
    gear = _gear(c)
    if gear is None:
        return False
    return any(not w.two_handed and not w.ranged for w in gear.held)


@power("f3741", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f3741(c: Cast) -> None:
    """The shield half is a bonus laid on everybody else and typed
    `shield`, so a second source of one does not stack with it -- which
    is the printed rule and the reason the word matters.

    A holy symbol is one implement among many and the engine carries only
    the group, so the implement half of the accuracy cannot be narrowed.
    Named `spec.weapon_ref()` with the tomes and the sickles rather than
    a second spelling of its own: it is the same absence.
    """
    c.bonus("attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: _one_handed_melee(c))
    # The second half of the same sentence, and a separate bonus: the card
    # gives one for a one-handed melee weapon **and** one for implement
    # attacks with a holy symbol. Narrowed now rather than being laid on
    # every implement attack, which over-granted on a staff.
    c.bonus("attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: (_implement_attack(ctx)
                              and _holding_ref(c, "w:holy-symbol")))
    gear = _gear(c)
    if gear is not None and gear.shield:
        for friend in c.allies():
            c.bonus(AC, 1, kind="shield", on=friend, until=When.ENCOUNTER)


@power("f3742", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f3742(c: Cast) -> None:
    """The second clause is written: `c.no_provoke` takes a `when=` now, so
    "ranged and area attacks do not provoke" has somewhere to go.

    Gated on an **implement** attack rather than on the holy symbol by ref,
    which is the `spec.weapon_ref()` half still missing: an implement attack
    made while holding a symbol is made *with* it, and naming the symbol is
    what cannot be done. The narrower reading would refuse a symbol-wielding
    character's other implements; this one is wrong only for a character
    holding two kinds, which `chargen` does not build.

    The two-handed-melee gate is the printed one and is the same predicate the
    bonus above already uses."""
    c.bonus(
        "attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _holding_two_handed(c),
    )

    c.bonus("attack", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: (_implement_attack(ctx)
                              and _holding_ref(c, "w:holy-symbol")))

    def with_a_symbol(ctx: dict[str, Any]) -> bool:
        # "a holy symbol" exactly, where this read `Keyword.IMPLEMENT` as a
        # stand-in for it -- so an orb bought the same exemption.
        row = _provoking_row(ctx)
        return (row is not None and Keyword.IMPLEMENT in row.keywords
                and _holding_ref(c, "w:holy-symbol")
                and _holding_two_handed(c))

    c.no_provoke(on=c.me, until=When.ENCOUNTER, when=with_a_symbol)


def _holding_two_handed(c: Cast) -> bool:
    gear = _gear(c)
    return gear is not None and any(
        w.two_handed and not w.ranged for w in gear.held
    )


@power("f3743", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3743(c: Cast) -> None:
    """Both halves. Light blade and heavy blade are both groups, so the
    accuracy half is exact -- and it is "arcane powers **and basic
    attacks**", which the gate had lost: a basic attack carries no
    keywords, so asking for `Keyword.ARCANE` alone answered false for
    half the printed sentence.

    The -5 is a gate on the attack context, which carries `target`; it is
    the damage side that is thin. Penalties take no `kind`, and the
    narrower "arcane attack power" is the printed wording of that clause
    -- a basic attack does not carry it.
    """
    me = c.me

    def blade(ctx: dict[str, Any]) -> bool:
        return _holding(c, "light blade", "heavy blade")

    def arcane_or_basic(ctx: dict[str, Any]) -> bool:
        ref = ctx.get("power", "")
        return (ref in BASICS or _keyword(ref, Keyword.ARCANE)) and blade(ctx)

    def at_a_friend(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        return (
            _keyword(ctx.get("power", ""), Keyword.ARCANE)
            and blade(ctx)
            and who is not None
            and who != me
            and team(c.world, who) is team(c.world, me)
        )

    c.bonus("attack", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=arcane_or_basic)
    c.penalty("attack", 5, on=me, until=When.ENCOUNTER, when=at_a_friend)


# -- the goblin run ---------------------------------------------------------


def _bigger_than_me(c: Cast):  # noqa: ANN202
    mine = c.size_of(c.me).order

    def when(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        return who is not None and c.size_of(who).order > mine

    return when


@power("f3745", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3745(c: Cast) -> None:
    """The damage context carries `target`, so "against creatures larger
    than you" is a gate rather than a marker. `Size.order` is the
    sequence; the raw value is a word.

    The critical rider is `c.flat(c.roll(...))` and not `c.damage`: a
    critical maxes dice, and 1d6 rolled inside the crit branch would come
    out 6 every time.
    """
    c.bonus("damage", 1, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=_bigger_than_me(c))
    mine = c.size_of(c.me).order

    def crit(ev: Any) -> None:
        if ev.attacker == c.me and ev.critical and c.size_of(ev.target).order > mine:
            c.damage("1d6", on=ev.target, hit=ev)

    c.watch(Hit, crit, until=When.ENCOUNTER)


@power("f3746", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3746(c: Cast) -> None:
    """**Written, and the old note had the wrong diagnosis.** It blamed
    `PowerUsed` firing before the body, which is true and irrelevant:
    nothing watches an event here. `c.extend_move` lays a standing
    modifier against the ref, and the *moved row* reads it -- so the only
    thing missing was the read, and `p1489` hard-coded `c.shift(1)`
    instead of `c.squares_for(c.ref, 1)`. Fixed there; this row is one
    line.

    "While bloodied" is asked at read time rather than at lay time, so a
    character who becomes bloodied mid-fight gains it and one who heals
    out of it loses it. The gate ignores the ctx and reads the board,
    because `p1489` consults `squares_for` with no ctx to carry one."""
    me = c.me
    c.extend_move("p1489", 2, on=me, when=lambda _ctx: c.bloodied(on=me))


@power("f3747", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3747(c: Cast) -> None:
    """"The enemy that missed you" is the creature p1489 was itself a
    reaction to, and `PowerUsed.trigger` is that event now -- a `Miss`,
    whose `attacker` is the enemy. `ev.targets` would be no use: p1489
    is `target=SELF` and never names the creature it answers."""
    me = c.me

    def used(ev: Any) -> None:
        if ev.actor != me or ev.power != "p1489":
            return
        foe = getattr(getattr(ev, "trigger", None), "attacker", None)
        if foe is not None:
            c.grants_advantage(on=foe, to=me, until=When.EONT)

    c.watch(PowerUsed, used, until=When.ENCOUNTER)


@power("f3748", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3748(c: Cast) -> None:
    """**Both halves now.** The concealment lands as it did: `c.conceal`
    with `total` left off is the printed partial kind.

    The extra square was dropped on a wrong diagnosis -- the timing of
    `PowerUsed` does not matter, because `c.extend_move` is a standing
    modifier the moved row reads, not a watcher. **One** square, which is
    what this card prints where `f3746` prints two."""
    me = c.me
    c.extend_move("p1489", 1, on=me)

    def used(ev: Any) -> None:
        if ev.actor == me and ev.power == "p1489":
            c.conceal(on=me, until=When.EONT)

    c.watch(PowerUsed, used, until=When.ENCOUNTER)


@power("f3749", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3749(c: Cast) -> None:
    """Both halves. `ref=` picks the dice and `when=` picks the victim.

    `c.reroll_ones` is the verb and `ref=` is the narrowing the card
    prints: `cf:rogue-scoundrel-f4` rolls its own dice through its own
    `Cast`, so `reroll_damage_below@<ref>` is the key that matches --
    `f1661` is the worked example and `strikers.extra_damage` is why it
    works.

    **"To a creature adjacent to you" is the clause that was dropped, and
    the reason it could not be written is gone.** That note read:
    *"`_reroll_floor` reads the hold with `c.total(key)` and no context, so
    a `when=` on the modifier is false for ever"*. Correct when written --
    and a parameter alone would not have fixed it, because a gate nothing
    passes a context to does not narrow, it **widens**: every bonus with an
    unasked gate counts, which `c.total`'s docstring states outright. So
    the read site passes one now (`Cast._reroll_ctx`), and the gate reads
    the `target` key out of it.

    Unqualified was a *widening* -- a ranged sneak attack rerolling a 1 the
    card leaves standing -- which is why this was `dropped=` rather than
    finished."""
    me = c.me
    c.reroll_ones(
        ref="cf:rogue-scoundrel-f4", on=me, until=When.ENCOUNTER,
        when=lambda ctx: (ctx.get("target") is not None
                          and c.adjacent(to=ctx["target"])),
    )


@power("f3750", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3750(c: Cast) -> None:
    """"Right before you shift" is the one place `PowerUsed` firing ahead
    of the body is the wanted order rather than the trap: the
    announcement is made above `p.body`, so the damage lands while p1489
    has not moved yet. `PowerUsed.trigger` is the `Miss` it answered and
    `attacker` is the enemy; heroic tier, so 1d4.

    Adjacency is asked with `c.adjacent_to`, which names both creatures:
    the bare `c.adjacent` measures from `c.target`, which a watcher has
    not got."""
    me = c.me

    def used(ev: Any) -> None:
        if ev.actor != me or ev.power != "p1489":
            return
        foe = getattr(getattr(ev, "trigger", None), "attacker", None)
        if foe is not None and c.adjacent_to(foe, me):
            c.damage("1d4", on=foe)

    c.watch(PowerUsed, used, until=When.ENCOUNTER)


_DAZE_OR_STUN = frozenset({Condition.DAZED, Condition.STUNNED})


def _my_save_against_daze_or_stun(world: World, me: int, ev: Any) -> bool:
    """Is this save against an effect carrying one of the two conditions?

    `SavingThrow.against` is `str(eff)` and carries no conditions -- but the
    effect it names is still standing on the saver, so the narrowing is read
    off `Effect.conditions` there. `items.arms._my_save_against_hold` settled
    this shape and `i3556p1` ships on it.
    """
    if getattr(ev, "actor", None) != me:
        return False
    against = getattr(ev, "against", "")
    return any(
        str(eff) == against and _DAZE_OR_STUN & set(eff.conditions)
        for eff in world.effects.of(me)
    )


@power("f3751", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you make a saving throw against an effect that dazes or stuns you",
       on=Trigger(SavingThrow, _my_save_against_daze_or_stun,
                  "you save against a daze or a stun"))
def f3751(c: Cast) -> None:
    """Two dice, and the better kept, which is what `keep="best"` is for.

    The old note was right that the *event* cannot be asked which
    conditions it is about, and wrong that this made the row unwritable: the
    effect is still on the saver, which is where the predicate above reads
    it. And `c.reroll_save` reads `c.trigger`, which a `c.watch` handler
    does not have -- so this is a **declared** trigger rather than a watch,
    the way `i3556p1` is. The card prints no limit, so `AT_WILL`."""
    c.reroll_save(keep="best")


@power("f3752", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3752(c: Cast) -> None:
    """Measured from the square the turn started in, not from squares
    walked: "at least 3 squares away from where you started" is a
    distance and a creature that walks a loop has moved none of it.

    `MoveEnd` rather than `MoveStart`, because the question is where the
    creature has arrived.
    """
    start: list[tuple[int, int]] = []

    def began(ev: Any) -> None:
        if ev.actor == c.me:
            start[:] = [_at(c.world, c.me)]

    def landed(ev: Any) -> None:
        if ev.actor != c.me or not start or distance(start[0], ev.at) < 3:
            return
        for foe in c.enemies():
            if c.cursed(on=foe):
                c.grants_advantage(on=foe, to="me", until=When.SONT)

    c.watch(TurnStart, began, until=When.ENCOUNTER)
    c.watch(MoveEnd, landed, until=When.ENCOUNTER)


@power("f3753", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3753(c: Cast) -> None:
    """A plain "+1 bonus", so untyped. The question is asked of the
    creature being hit as the *attacker* -- does it have combat advantage
    against me -- which is the reverse of the usual direction."""
    c.bonus(
        "damage", 1, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("target") is not None
            and has_combat_advantage(c.world, ctx["target"], c.me)
        ),
    )


@power("f3754", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3754(c: Cast) -> None:
    """*"When you use `p2479`, one target of the power can shift up to 2
    extra squares."*

    **Written. The note below is the diagnosis and it was exactly right
    about why a `when=` could not do this**; what landed is at the end.

    **The distance is written; the narrowing is not, and it is a
    different gap.** The old note blamed timing, which was wrong for
    `f3746`'s reason -- `c.extend_move` lays a standing modifier and the
    moved row reads it.

    What this card prints and the others do not is "**one target** of the
    power can shift up to 2 extra squares". `p2479` shifts every ally, and
    a modifier laid against its ref is read once per target -- so this
    lengthens the shift for all of them. Over-delivering rather than
    inert, and named as its own symbol instead of sharing `EXTEND` with
    the two rows above, which are now finished.

    **Measured, which settles why the `when=` the verb already takes is no
    use here.** `p2479` reads its distance as `c.squares_for(c.ref, 1)`
    and passes **no context**, so the gate an entry carries is called with
    `{}` and cannot be told which target is being asked about. The body
    runs once per target and `squares_for` reads the *caster's* `Powers`,
    so an entry laid `on=` one ally would be read for nobody. That is what
    makes this a parameter on `extend_move` rather than a predicate a row
    could write: the verb has to spend the entry on one read, because the
    read site is the only thing that knows a target at all.

    **It is stronger than its card until that lands**, which is the
    honest statement of the cost: the page gives +2 to one target of a
    close burst 2 and this gives it to every ally and to the caster. Left
    `dropped=` rather than demoted to `todo=`, because demoting it would
    refuse a drawable feat and move every `chargen` draw -- a baseline
    write, which is not an authoring agent's call. Whoever owns the gate
    can make it instead.

    ## What landed

    `c.extend_move(..., one_target=True)`, and the note's reasoning is
    what chose the shape. A `when=` gate is no use because `p2479` reads
    `c.squares_for(c.ref, 1)` and passes **no context**, and
    `squares_for` reads the *caster's* `Powers` -- so an entry laid on one
    ally would be read for nobody and a gate would be called with `{}`.

    So the entry is **spent on one read**: `squares_for` removes it after
    it has paid, by identity, which is the same care `_drop_squares`
    takes. The read site is the only thing that knows a target is being
    asked about at all, because the body runs once per target and the read
    happens inside it.

    That makes the first target of the burst the one that gets the two
    squares. The card says *"one target"* and names no way to choose,
    and the engine has no door to offer the choice at this point -- the
    distance is read inside the moved row's body, which the decider does
    not reach. Taking the first is a pick, and it is a narrower one than
    the row was making: it was giving the two squares to every ally and
    to the caster."""
    c.extend_move("p2479", 2, on=c.me, one_target=True)


@power("f3755", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3755(c: Cast) -> None:
    """Spotting and disarming traps, which is skill work."""


@power("f3756", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3756(c: Cast) -> None:
    """*"You gain a +3 feat bonus to Athletics checks to climb."*

    **Written now, and `#1300` is why.** `movement.climbs` rolls an
    Athletics check against a surface's DC and stamps `purpose="climb"`,
    so the printed narrowing is sayable; before it there was no climb check
    in a fight and `out_of_combat=True` was the truth. `lint.py` reds a row
    that declares itself inert while naming a check the tree now rolls, and
    that is what found this.

    **The lent half is written too, and all three of the things its old
    marker called missing were already here.** That note said a trigger on
    *having made* a check, a bonus keyed to the same purpose, and a "next
    time" spent by one roll were one gap waiting on `c.lend_check(purpose=)`:

    * `SkillCheck` is announced for every check and carries `purpose` as a
      plain attribute, so the trigger is `c.watch(SkillCheck, ...)`;
    * the clause above already gates a modifier on that purpose, so the
      same `when=` lends it -- `skills.modifier` is handed the purpose on
      the recipient's roll exactly as it is on this one;
    * `once=True` on a `skill:` key is spent on a `SkillCheck` rather than
      on the owner's next swing, which is the branch `cast.py` added for
      precisely this shape.

    `c.lend_checks`, which the old note named as the near miss, has no
    definition anywhere in the tree -- it was a marker, not a facility.

    **The residue, which is an engine fault and not this clause's.**
    `Cast.bonus`'s `spend_check` ends the hold on **any** `SkillCheck` by
    the recipient without asking `mod.applies(ctx)`, where the damage
    branch beside it does -- so an ally who rolls something unrelated first
    loses the lent +2 before the check it was lent for. That is weaker than
    print, never stronger, it is shared by every `once=True` check bonus in
    the tree, and it is one line in `engine/cast.py`. Reported rather than
    worked around here, because a hand-rolled latch in this row would leave
    the other sites broken and this one unlike them.

    "One ally adjacent to you" is a real choice, so it is `c.choose` over
    the adjacent allies rather than the first in sort order."""
    me = c.me
    c.bonus(
        "skill:athletics", 3, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: ctx.get("purpose") == "climb",
    )

    def lent(ev: SkillCheck) -> None:
        if ev.actor != me:
            return
        climbing = getattr(ev, "purpose", "") == "climb"
        if ev.skill == "athletics":
            if not climbing:
                return
        elif ev.skill != "dungeoneering":
            return
        beside = [a for a in c.allies() if c.adjacent(a)]
        if not beside:
            return
        who = c.choose(beside, f"{c.ref}: who is lent the check")
        if who is None:
            return
        c.bonus(
            f"skill:{ev.skill}", 2, on=who, until=When.EONT, kind="feat",
            once=True,
            # "The same sort of check": the key carries the skill, so only
            # the climb half needs the purpose said again.
            when=(lambda ctx: ctx.get("purpose") == "climb") if climbing
            else None,
        )

    c.watch(SkillCheck, lent, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f3757", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3757(c: Cast) -> None:
    """Watched on `PowerResolved` rather than `PowerUsed`, and this is the
    reason for the rule: temporary hit points do not stack -- the larger
    pool wins -- so a top-up announced *before* p16469's own body would be
    silently thrown away by the pool the body then lays. The addition is
    made on top of whatever is standing once the power has finished.

    Heroic tier, so 3 a head.
    """

    def after(ev: Any) -> None:
        marked = sum(1 for foe in c.enemies() if c.marked(on=foe))
        if not marked:
            return
        health = c.world.get(c.me, Health)
        standing = health.temp if health is not None else 0
        c.temp_hp(standing + 3 * marked, on=c.me)

    def resolved(ev: Any) -> None:
        if ev.actor == c.me and ev.power == "p16469":
            after(ev)

    c.watch(PowerResolved, resolved, until=When.ENCOUNTER)


@power("f3758", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3758(c: Cast) -> None:
    """p1455 chooses its own target and announces it on `PowerResolved`,
    so the temporary hit points follow whoever was actually healed."""

    def after(ev: Any) -> None:
        if ev.actor != c.me or ev.power != "p1455":
            return
        for who in ev.targets:
            c.temp_hp(c.con_mod, on=who)

    c.watch(PowerResolved, after, until=When.ENCOUNTER)


@power("f3759", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3759(c: Cast) -> None:
    """p16469 lays its concealment with `c.conceal`, so the narrow
    question -- concealment *from that row* rather than from anywhere --
    is the label `c.bonus` wrote, which is what `_concealed_by` reads.
    `query.concealment_of` would answer the wider one and pay out for
    dim light the card says nothing about.

    "Or until you attack" is a second end, so the hold is kept and ended
    on the first swing rather than left to run its duration."""
    me = c.me

    def struck(ev: Any) -> None:
        if ev.target != me or not _concealed_by(c, "p16469"):
            return
        hidden = c.invisible(on=me, until=When.EONT)
        if hidden is None:
            return

        def swung(attack: Any) -> None:
            if attack.attacker == me:
                c.end_effect(hidden)

        c.watch(AttackDeclared, swung, until=When.EONT, once=True)

    c.watch(Hit, struck, until=When.ENCOUNTER)


@power("f3761", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f3761(c: Cast) -> None:
    """"Which enemy p16541 made grant combat advantage" is `c.suffering`:
    `c.grants_advantage` labels the effect it lays `"<ref> advantage"`,
    so the relation's cause is readable after all and the first half
    lands. Watched on `PowerResolved`, because p16541 chooses inside its
    body and there is nothing to find before it runs.

    Filtered to enemies because p16541's other branch lays a +3 on an
    ally under the same label, and `c.suffering` matches by substring.

    **The aid half lands now.** p16541's second branch takes the real aid
    attack action rather than laying a bonus by hand, and `Aided` is what
    says so -- `actor`, `ally` and the `enemy` the aid was aimed at, which
    is exactly "the chosen enemy" the card names.

    Not gated on p16541 by ref, and that is deliberate: `Aided` carries the
    action, not the row that took it, and this character has no other way to
    aid as a minor. Gating on the power would mean reading two events to
    answer one sentence.

    The advantage is scoped to the one enemy and spent on one attack, which
    are both the card's words -- "on his or her next attack against the
    chosen enemy" -- and `until=When.EONT` is the aider's clock, matching
    what `c.aid_attack` itself lays.
    """
    from combat_engine.engine import Aided

    me = c.me

    def aided(ev: Any) -> None:
        if ev.actor != me or ev.kind_ != "aid_attack" or ev.enemy is None:
            return
        c.grants_advantage(on=ev.enemy, to=ev.ally, until=When.EONT)

    c.watch(Aided, aided, until=When.ENCOUNTER)

    def resolved(ev: Any) -> None:
        if ev.actor != me or ev.power != "p16541":
            return
        foes = set(c.enemies())
        for foe in c.suffering("p16541"):
            if foe not in foes:
                continue
            c.bonus(
                "damage", 3, kind="feat", on=me, until=When.SONT,
                when=lambda ctx, foe=foe: ctx.get("target") == foe,
            )

    c.watch(PowerResolved, resolved, until=When.ENCOUNTER)


@power("f3762", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3762(c: Cast) -> None:
    """Throwing a mimicked sound, settled by a Bluff check."""


@power("f3763", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3763(c: Cast) -> None:
    """Blindsight 1 is written as truesight at that radius, which is the
    nearest thing the engine has: both see what cannot be seen inside a
    radius, and truesight also refuses invisibility, which blindsight
    does at this range anyway. The skill bonuses and the sense of
    direction are outside a fight."""
    c.truesight(1, on=c.me, until=When.ENCOUNTER)


@power("f3764", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3764(c: Cast) -> None:
    """**Written. The note below is the diagnosis it was written from**,
    kept because every step of it holds and the only thing missing was the
    three changes it names. What landed is at the end.

    **Re-pointed: the premise was refuted.** This said "crawling is not
    an action this engine has, so there is no half speed to raise to a full
    one", and `#995` gave a prone creature the crawl -- `actions._movement`
    builds an `Action(kind="crawl")` per destination, priced as a move and
    walked like one, and `movement`, the policy and `drivers` all carry the
    word. So there *is* a half speed now, and it is the thing this card
    raises.

    **Where the half lives is the gap, and it is not where it looks.**
    `query.speed` is "the one place speed resolves" by its own docstring
    and the halving is **not** in it: `Condition.PRONE` carries
    `grants_ca`, `attack`, `no_shift` and the ranged defences and no
    `halve_speed`, so the `// 2` is a literal in `_movement`'s crawl branch
    and no modifier is consulted on the way past it. A
    `c.bonus("speed", ...)` is read by `speed` for every kind of movement
    at once, which is not this card's sentence; `c.extend_every("crawl",
    n)` is read by `c.shift` and `c.teleport` and never by an action the
    menu builds, so it would be a modifier nothing consults -- this
    component's commonest bug.

    So the gap is that **one named field**, and the mechanism for switching
    off part of what a condition costs already exists:
    `c.waive(Condition.PRONE, "halve_crawl")` is this printed sentence
    exactly, once the word is in `conditions._NEUTRAL` and `_movement`
    asks `rules_for` instead of halving by hand. That is `f2604`'s
    reasoning for the sibling clause on the same condition -- a waiver
    nothing reads is not a waiver, so the reader is part of the one gap and
    not a second one.

    Named as the field rather than as `c.crawl_at_full_speed()` for the
    file's usual reason, and `conditions.Rules.wake_on_damage` is the
    precedent for the spelling: the facility is there and the knob it has
    no entry for is what is missing. It resolves in both directions --
    `conditions.Rules.no_shift` answers True through the same branch
    today.

    Not shared with `f2282`'s `c.crawl()` any more either, which wants the
    crawl not to **provoke**: one symbol for two cards cannot go green
    correctly for either.

    ## What landed

    * `conditions.Rules.halve_crawl`, with `Condition.PRONE` carrying it.
      The halving is a cost of being **prone** rather than a property of
      crawling, which is why it belongs beside `no_shift` and not in the
      menu;
    * `"halve_crawl"` in `conditions.WAIVABLE`, which `f2604` had just
      made public for exactly this kind of word;
    * `actions._movement`'s crawl branch reads `rules_for` instead of
      halving by hand, so the waiver is honoured per creature.

    The refactor is behaviour-neutral for everybody else, and
    `drivers.crawl`'s existing *"the furthest one is half its speed"*
    assertion is what says so -- it passed unchanged across the change,
    which is the only reason to trust that moving a literal into a table
    moved nothing."""
    c.waive(Condition.PRONE, "halve_crawl", on=c.me, until=When.ENCOUNTER)


def _ranged_while_armed(c: Cast, *refs: str) -> Callable[[dict[str, Any]], bool]:
    """"Ranged attacks made with that weapon do not provoke, while you also
    hold a melee one."

    The limbs are not modelled and do not need to be: `Gear` already lets two
    one-handers be held at once, and the printed clause's effect is that the
    ranged attack costs no opening. Gated on a **weapon** attack rather than an
    implement one, because that is what these two cards hand over.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        row = _provoking_row(ctx)
        gear = _gear(c)
        if row is None or gear is None or Keyword.WEAPON not in row.keywords:
            return False
        return (any(w.ref in refs for w in gear.held)
                and any(not w.ranged and w.group != "implement" for w in gear.held))

    return gate


@power("f3766", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3766(c: Cast) -> None:
    """`Gear` has hands, not limbs, and already lets two one-handers be held at
    once -- so the limbs were never the gap. What was left of the printed line
    is the ranged attacks not provoking, and `c.no_provoke` takes a gate now."""
    c.no_provoke(on=c.me, until=When.ENCOUNTER,
                 when=_ranged_while_armed(c, "w3627"))


@power("f3767", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3767(c: Cast) -> None:
    """The thrown-weapon twin of `f3766`. A light thrown weapon is a thrown one
    in the light-blade group, which is the dagger and its superior cousin."""
    c.no_provoke(on=c.me, until=When.ENCOUNTER,
                 when=_ranged_while_armed(c, "w3594", "w3727"))


@power("f3768", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3720", "w3714"))
def f3768(c: Cast) -> None:
    """Proficiency with two printed weapons, and a +2 feat bonus to damage
    with them.

    **Written. The note here claimed twice that the weapons do not exist
    and both claims were false.** It said *"the two things it names are
    not weapons in the tree"* and *"the ETL does not extract them"*.
    They are `w3720` and `w3714` in the `weapon` table, carrying their
    printed damage, proficiency, group and properties, and both are in
    `chargen.PRINTED` -- so `proficiency=` had something to point at all
    along and the header grants them the way `f3699` grants its own.

    **What was really wrong is one layer over: the spec's citations.**
    The card names the weapons by name and `build._cross_reference`
    resolved both to **monster abilities** that share those names -- a
    creature's attack *with* the weapon, `m5495a1` and `m5732a1`. The
    body gated on those, so `_holding_ref` compared a `Weapon.ref`
    against a monster-ability ref and answered False for every character
    `chargen` can build. That is why the row read UNUSED rather than
    wrong, and why "the weapon is missing" was the wrong diagnosis: the
    weapon was never missing, the citation pointed elsewhere.

    So this needed no ETL and no rebuild, which the old note's closing
    paragraph had it waiting for. The mis-resolution is worth its own
    look -- a name that is both a weapon and a creature's attack line
    resolves to whichever the index reaches first -- and is filed rather
    than fixed here, since this row no longer depends on the answer.
    #1586.

    **`drivers.prereq_term` shrank with it.** `q188` means `w3720`, and
    that term was in `SANS_OPENER` -- the list of weapon terms no feat's
    `proficiency=` header opens. This header opens it, so the waiver went
    with it. Proved by planting: dropping a term the list still needs
    (`q189`) reds the arm and names it.

    Heroic tier, so +2: the card's +3 at 11th and +4 at 21st are out of
    scope like every other paragon line.
    """
    c.bonus(
        "damage", 2, kind="feat", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _holding_ref(c, "w3720", "w3714"),
    )


@power("f3769", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def f3769(c: Cast) -> None:
    """A use of `p11739` traded for a power point.

    The payout was the half said to be missing, and it is the write
    `Cast.transfer_points` already makes on a pool (`theirs.points += gone`)
    -- clamped by the printed maximum, since a regained point is one that
    was spent. The price is `c.expend_row`, which spends a use and never
    runs the row.

    **The header is the printed action rather than a trait**: "once per
    encounter, as a minor action" is `usage=ENCOUNTER` with `action=MINOR`,
    which gives the limit for free and puts the trade in the action menu
    where the card puts it. The pool is checked **before** the price is
    paid, or a full pool would cost a use of the row for nothing.

    The cantrip the feat also grants has no combat meaning of its own --
    the wild talent cantrips are inert in a fight the way every other
    cantrip in the tree is."""
    pool = c.world.get(c.me, PowerPoints)
    if pool is None or pool.points >= pool.most:
        return
    if c.expend_row("p11739"):
        pool.points += 1


@power("f3770", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3770(c: Cast) -> None:
    """"When you use a power that allows an ally to spend a healing surge to
    regain hit points, you **can** lose a healing surge on that ally's
    behalf, so the ally benefits from the healing but does not spend one."

    Three things had to be true and `SurgeSpent` now carries all three
    (#386): who is spending (`actor`), that **I** caused it (`source`, so
    this never pays for an enemy's second wind), and that the surge actually
    heals (`healed`, which is 0 for `c.spend_surge` -- a surge paid for
    nothing, which this card does not cover).

    The swap is the awkward half and is why the refusal alone will not do:
    cancelling the ally's `SurgeSpent` also stops `Cast.surge`'s heal, which
    returns 0 on a refusal. So the heal is paid out here instead, by the
    amount the event was about to grant -- the ally gets the hit points and
    keeps the surge, which is exactly what the sentence says.

    A printed **can**, so `c.may`. And only while this creature has a surge
    of its own to lose.
    """
    me = c.me

    def instead(ev: SurgeSpent) -> None:
        health = c.world.get(me, Health)
        if ev.source != me or ev.actor == me or ev.healed <= 0:
            return
        if health is None or health.surges <= 0:
            return
        if not c.may("lose a surge on the ally's behalf", who=me):
            return
        ally = ev.actor
        worth = ev.healed
        ev.cancel("paid on the ally's behalf")
        if c.spend_surge(on=me):
            c.heal(worth, on=ally)

    c.watch(
        SurgeSpent, instead, until=When.ENCOUNTER, on=me,
        window=Window.BEFORE, label=c.ref,
    )


f3771 = _grants("f3771", "f3771b")


def _beside_a_big_plant(c: Cast, who: int) -> list[tuple[int, int]]:
    """Where a move by `who` could start *and* end next to a Large plant.

    Empty when the map holds none of them, or when the mover is not already
    standing beside one -- which is the printed "can start and end". No
    `size=` filter was needed: `c.scenery` answers with entity ids and each
    one carries a `Position`, so `c.size_of` reads the size off it.
    """
    big = [
        thing
        for thing in c.scenery("plant")
        if c.size_of(thing).order >= Size.LARGE.order
    ]
    if not any(c.adjacent_to(thing, who) for thing in big):
        return []
    beside: set[tuple[int, int]] = set()
    for thing in big:
        stands = squares_of(c.world, thing)
        beside |= spread(stands, 1) - stands
    return sorted(beside & spread(squares_of(c.world, who), 5))


def _f3771_move(c: Cast, who: int) -> None:
    """Shift 5, or teleport it instead where the plants allow that.

    The arrival square is chosen from the qualifying ones rather than from
    everything within 5, because the printed condition is about where the
    move *ends*; `c.teleport` then refuses a square it cannot stand in.
    """
    arrivals = _beside_a_big_plant(c, who)
    arrivals = c.seen(arrivals)
    if arrivals and c.may("teleport instead of shifting", who=who):
        where = c.choose(arrivals, f"{c.ref}: where to arrive")
        if where is not None and c.teleport(5, who=who, to=where):
            return
    c.shift(5, who=who)


@power("f3771b", level=1, cls="", usage=ENCOUNTER, action=MOVE,
       reach=CloseBurst(1), target=YOU_OR_ONE_ALLY,
       keywords=[Keyword.DIVINE, Keyword.TELEPORTATION],
       group=CHANNEL_DIVINITY)
def f3771b(c: Cast) -> None:
    """"You and one ally", so the caster moves once on the first target
    and the ally moves on its own call. Each one gets the teleport
    alternative on its own footing, which is what "this movement" means for
    a card whose two targets stand in different places."""
    if c.first:
        _f3771_move(c, c.me)
    victim = c.target
    if victim is not None:
        _f3771_move(c, victim)


@power("f3773", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3773(c: Cast) -> None:
    """`c.resist` adds, so the "if you already have fire resistance"
    clause is the same call. The damage half reads both keys the damage
    context does carry -- the power, for its keywords, and the target,
    for its type words."""
    c.resist(5, DamageType.FIRE, on=c.me, until=When.ENCOUNTER)

    def against_fire(ctx: dict[str, Any]) -> bool:
        ref = ctx.get("power", "")
        who = ctx.get("target")
        return (
            who is not None
            and c.is_kind("fire", who)
            and (_keyword(ref, Keyword.DIVINE) or _keyword(ref, Keyword.PRIMAL))
        )

    c.bonus("damage", c.wis_mod, on=c.me, until=When.ENCOUNTER,
            when=against_fire)


@power("f3774", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3774(c: Cast) -> None:
    """+2 to the damage of the shape rows, which is the heroic number.

    `forms.beast_row` is the reading those rows are recognised by, and it
    reads `ctx["power"]` -- the ref of whatever is rolling, which the attack
    and the damage context both carry.

    An earlier note here said there is no keyword to wait for. There is:
    `Keyword.BEAST_FORM`, declared on 68 rows, and `beast_row` reads it now
    as well as the Requirement -- which moved three printed beast form
    attacks from paying nothing to paying this. #744.

    "Feat bonus", printed, so `kind="feat"`. Not a companion: the word means
    the druid's own shape-changing rows and no creature is involved."""
    c.bonus("damage", 2, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=beast_row)


@power("f3775", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3775(c: Cast) -> None:
    """A ritual performed during a short rest. Nothing in a fight."""


f3776 = _grants("f3776", "f3776b")


def _divine_or_primal_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and (
        _keyword(ev.power, Keyword.DIVINE) or _keyword(ev.power, Keyword.PRIMAL)
    )


@power("f3776b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="you hit a creature with a divine or primal attack power",
       on=Trigger(Hit, _divine_or_primal_hit, "you hit with a divine power", creature=True))
def f3776b(c: Cast) -> None:
    """The printed range is "Special" -- it reaches whatever the
    triggering attack reached -- so the row takes no target of its own and
    works on the creature the trigger names."""
    who = c.trigger.target
    c.prone(on=who)
    c.slowed(on=who, until=When.SAVE_ENDS)


@power("f3777", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f3777(c: Cast) -> None:
    """*"When you ride a friendly mount, the creature can use your
    defenses in place of its own (not including any temporary bonuses or
    penalties). In addition, the mount can make Acrobatics, Athletics,
    Endurance, or Stealth checks using your modifier ... in place of its
    own."*

    **Both halves are substitutions now, and the skills half was a
    difference.** The old body laid `skill:<name>` bonuses worth the gap
    between the two creatures' modifiers, and its own note recorded the
    approximation: a modifier laid by a power and one printed on a stat
    block both live in `Mods` and cannot be told apart, so the gap was
    taken whole and the reading was exact only at the moment the trait
    armed.

    `Relation.LENDS_NUMBERS` replaces it. `skills.modifier` takes the
    lender's half level, ability and training in place of the mount's,
    and `query.defence` does the same with the printed defence and its
    level term -- which is what *"in place of its own"* says and what the
    defences half had no way to express at all.

    The borrower's own modifiers still apply on top of either, which is
    the printed parenthetical read the only way that keeps a penalty laid
    on the mount counting.

    The mount is read when the trait arms, the way `f3778` below reads
    the beast: nothing announces mounting, so a character that climbs on
    later in the fight is not covered."""
    beast = c.mount()
    if beast is None:
        return
    c.lend_defences(to=beast, until=When.ENCOUNTER)
    c.lend_checks(
        "acrobatics", "athletics", "endurance", "stealth",
        to=beast, until=When.ENCOUNTER,
    )


@power("f3778", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3778(c: Cast) -> None:
    """A point of everything for the beast while it stands beside you,
    and a second effect shaken off the beast when p2478 fires.

    The card prints standing modifiers *and* a rider on another row, so
    the modifiers are the trait and the rider is a `c.watch`: declaring
    `on=Trigger(...)` would mean the bonuses were never laid at all.

    "Feat bonus", printed, so `kind="feat"`. Read `c.beast()` inside the
    gate rather than capturing it: the beast can be killed and called
    again and a captured id goes quietly stale. The watcher reads it
    afresh for the same reason."""
    pet = c.beast()
    if pet is None:
        return

    def at_heel(ctx: dict[str, Any]) -> bool:
        return c.adjacent_to(pet, c.me)

    for where in (AC, FORT, REF, WILL):
        c.bonus(where, 1, on=pet, until=When.ENCOUNTER, kind="feat",
                when=at_heel)

    def alongside(ev: PowerUsed) -> None:
        if ev.actor != c.me or ev.power != "p2478":
            return
        beast = c.beast()
        if beast is not None and c.adjacent_to(beast, c.me):
            c.end_effect(on=beast, save_ends=True)

    c.watch(PowerUsed, alongside, until=When.ENCOUNTER, on=c.me)


@power("f3779", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("a7", "a8"))
def f3779(c: Cast) -> None:
    """Both halves play now. `#568`.

    **"Proficiency with all shields" is `proficiency=("a7", "a8")`** --
    both printed shields, light and heavy, because *all* is what the card
    says and `a8` alone would be the heavy one only.
    `chargen.armour_opened` turns them into a weight and `spawn` takes the
    better of the chassis's and the feats'. It goes through `_shield_for`
    on a widened line rather than past it, so this cannot hand a shield to
    a character whose hands are full -- that rule stays in one place.

    A build-time sentence, so header data: the shield is strapped on
    before initiative.

    **Half of this was marked unwritable and is not.** The old note said
    the penalty "is settled when the character is built", and it is not:
    `skills._armour_penalty` computes it per check off `Gear.armour` and
    `Gear.shield` -- #452 gave it a reader, and before that "hide,
    chainmail, plate and a heavy shield were all free". So the shield's
    share is a live number, and a live number can be given back.

    Given back rather than suppressed, because `_armour_penalty` consults
    no modifier and adding a waiver key there would be an engine change for
    one feat. `SkillCheck` is announced **before** its modifiers are
    totalled -- `skills.check` says so outright, "a row firing in that
    window is heard before the number is settled" -- so `Window.BEFORE`
    plus `ev.bonus` is the printed sentence exactly. `artificer_b.f3034`
    is the same shape on the same event.

    Only a **heavy** shield costs anything: `SHIELD_CHECK` is `-2` for
    heavy and `0` for light, so a light shield waives to no change, which
    is right rather than a special case.

    What stays dropped is proficiency itself. A shield is a different
    column from a weapon -- `ClassLine.shield` is a number -- so there is
    nowhere for a shield a character merely *may* carry to be written.
    """
    from combat_engine.armour import SHIELD_CHECK
    from combat_engine.engine.skills import ENCUMBERED

    me = c.me

    def waive(ev: SkillCheck) -> None:
        if ev.actor != me or ev.skill.lower() not in ENCUMBERED:
            return
        gear = c.world.get(me, Gear)
        if gear is None or not gear.shield:
            return
        # The table is negative and `skills.modifier` adds it, so giving
        # it back is a subtraction.
        ev.bonus -= SHIELD_CHECK.get(
            "heavy" if gear.shield == 2 else "light", 0)

    c.watch(SkillCheck, waive, until=When.ENCOUNTER, on=me, label=c.ref,
            window=Window.BEFORE)


@power("f3780", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("w3605", "w3598"))
def f3780(c: Cast) -> None:
    """Both groups now: flail is one the weapon table carries and
    `chargen` deals. Heroic tier, so +2."""
    c.bonus("damage", 2, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: _holding(c, "spear", "flail"))


@power("f3781", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3781(c: Cast) -> None:
    """A shift for the bard and for everybody standing next to it.

    **Re-pointed, and the old marker named a row that does not exist and
    will not.** It said `cf:bard-f1s2`. Measured today: that ref is not in
    `declared()` at all -- the sub-option is a `c.build("f1s2")` branch
    inside `cf:bard-f1`'s body, which is why the gate below reads the
    parent's ref -- so a ref-shaped marker on it was a hard False for ever,
    silent in both directions and reading exactly like a row correctly
    waiting. `#581` is the shape where a sub-option genuinely has no ref;
    the difference here is that **this row is written and plays**, so what
    the marker should name is the one clause that does not pay.

    **That clause is written and the fix was entirely upstream.**
    `resolve.temp_hp` returned at `amount <= health.temp` *without
    emitting*, so a use of the virtue swallowed by a standing pool spent
    the round and announced nothing. The emit is unconditional now and
    `TempHP.swallowed` is the flag that tells the two cases apart. This
    row's body did not change: its handler was already right and simply
    never heard.

    **Which watchers that moves is the cost of the change, and it was
    checked row by row.** Ten rows watch `TempHP`. The four artificer
    feats say *"when an ally **gains** temporary hit points"*, so a
    swallowed grant is not their trigger and `_paid_an_ally` reads the
    flag for all four. `f470` and `i2466x1` say *"grant"*, which
    happened either way. `f2936`'s own comment already reasoned about
    the case, and `f2912` and `i2168x1` key on the granted number
    rather than on the pool moving.

    **The gate names the holder, and "it would catch every virtue it
    writes" was the wrong half.** `features/leaders_sb.py`'s `bard_virtue`
    returns at the end of its `f1s0` leg and returns again unless
    `c.build("f1s2")`, so its only `c.temp_hp` is inside the `f1s2`
    branch: a `TempHP` whose `power` is `cf:bard-f1` is this option and no
    other. `f1009` and `f470` bank the same argument.

    **"Using the feature" is the moment it pays, and that identification
    is the one load-bearing reading here.** The old note wanted a
    `PowerUsed` on the sub-option. There is no such use: the virtue is a
    printed "you can" asked inside `reward`, capped by `once_this_round`,
    and its whole observable act is the pool -- which is exactly why the
    silent emit above was fatal to this row and merely invisible to the
    other nine watchers. Reading the pool is the only way to hear the
    feature, so a grant that announced nothing was a round spent for
    nothing.

    **The eligible allies are collected before anybody moves** -- "each
    ally adjacent to you" is the board at the moment the virtue pays --
    and the bard goes first, so the allies finish beside wherever it ended
    up. That is the reading that makes the two sentences agree; nothing on
    the card orders them.

    "Your allies must end the shift in a square adjacent to you" is a hard
    filter and not a preference: `c.shift(toward=)` only offers the near
    squares first and would still allow a step out of reach, which is
    `exploits._shift_beside`'s own note. Squares the ally already stands
    in are excluded for its other reason -- standing still satisfies
    adjacency and is never what a granted shift is for.
    """

    def paid(ev: TempHP) -> None:
        if ev.source != c.me or ev.power != "cf:bard-f1":
            return
        beside = [f for f in c.within(1, side="ally") if f != c.me]
        if c.may("shift 1 square"):
            c.shift(1)
        mine = squares_of(c.world, c.me)
        for friend in beside:
            if not c.may("shift 1 square", who=friend):
                continue
            theirs = squares_of(c.world, friend)
            spots = sorted(
                sq
                for sq in c.world.reachable_squares(friend, 1)
                if sq not in theirs
                and min(distance(sq, t) for t in mine) <= 1
            )
            # Asked of the bard: `c.choose` has no `who=`, and the square
            # has to be computed here because the printed line narrows it.
            where = c.choose(spots, f"{c.ref}: where that ally ends up")
            if where is not None:
                c.shift(1, who=friend, to=where)

    c.watch(TempHP, paid, until=When.ENCOUNTER, on=c.me, label=c.ref)


@power("f3782", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3782(c: Cast) -> None:
    """*"You can omit one square adjacent to you from the area of effect
    of any arcane close blast or burst power you use."*

    **The old note had the gap located exactly and it is closed by
    adding the square, not a verb.** It said `c.reshape_area` already
    narrows by the two axes this card prints and that what it could not
    say was the square -- `into` is a callable on a `Range`, a `Range` is
    a kind and a size, and `dsl.area_of` works the squares out from it
    afterwards. `c.spare_squares` is that one missing thing and takes the
    same four narrowing axes from the same context.

    `adjacent=True` is the printed restriction, and it is the half that
    keeps this feat the size of its card: without it the square spared is
    any square in the burst.

    **Which square is decided rather than chosen.** `dsl._without_spared`
    spares a square holding an ally, which is what the feat is for, and
    returns the area whole when no friend is standing in it. The limit is
    stated in the verb's own docstring; `area_of` has a renderer and a
    targeting loop for callers and neither can put a menu up."""
    c.spare_squares(
        1, adjacent=True, keyword=Keyword.ARCANE,
        kinds=("close_blast", "close_burst"), until=When.ENCOUNTER,
    )


@power("f3783", level=1, cls="", usage=AT_WILL, action=FREE,
       reach=CloseBurst(1), target=ONE_ALLY)
def f3783(c: Cast) -> None:
    """`c.expend_row` charges the printed price, so the cap is p2478's
    own use rather than the stand-in `ENCOUNTER` this row carried while
    the cost could not be said. Same budget, said by the right row."""
    if c.expend_row("p2478"):
        c.save(on=c.target)


# -- the unarmed run --------------------------------------------------------


@power("f3784", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3784(c: Cast) -> None:
    """Unarmed *is* one of the ten groups, so the accuracy half is exact and
    the word the card prints is "proficiency".

    **The die is written now.** It was waiting on `c.change_dice()` -- the
    wrong verb, since a weapon's die is a field on the `Weapon` and
    `c.weapon_dice` is what edits that -- and then on there being a plain fist
    to raise at all. `w:unarmed` is a d4 one since #282, so "your unarmed
    attack deals 1d6" aims at that ref.

    **By ref and not by group**, which is the trap this row and `f2400` both
    fell into: the group holds a monk's d8 strike, and raising the group would
    lower it. The accuracy half above *is* by group, correctly -- the card says
    "unarmed attacks", plural and general, and a bonus cannot lower
    anything."""
    c.bonus("attack", 2, kind="proficiency", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: _holding(c, "unarmed"))
    c.weapon_dice("1d6", ref="w3678", on=c.me)


@power("f3785", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3785(c: Cast) -> None:
    """High crit laid on this character's own unarmed weapon.

    The writer was never missing: `c.weapon_dice` edits the per-character
    `replace(w)` copies in `Gear.weapons` and `c.gains_property` is the
    same write on the same object, which `Cast._high_crit` reads (#240).

    **By group, where f3784's die had to be by ref.** Raising the group's die
    would have lowered the monk strike's d8; a property only adds, so the
    group is the honest read of "your unarmed attack" for whichever unarmed
    weapon the character is actually holding. The ref is named too, for the
    plain fist -- and `w3678` is the plain fist. This said `"w:unarmed"`, which is what
    somebody expected it to be called and which no weapon carries -- so
    the call walked `Gear.weapons`, matched nothing and fired for nobody.
    Two other rows already named `w3678` correctly. `lint.py` refuses a
    dead weapon ref now, which is how these three were found. #664.
    """
    c.gains_property("high crit", group="unarmed", ref="w3678")


@power("f3786", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f3786(c: Cast) -> None:
    """The racial burst rolls d8s, and the unarmed attack gains a property.
    Both halves now.

    The dice half was already written -- `p5599` asks `c.dice_for` for its
    die.

    **The property half was dropped on a premise that had stopped being
    true.** The note read "a weapon's properties are columns on the row the
    character is holding, shared by every copy of that weapon, so 'this
    character's counts as off-hand' has nowhere to be recorded".
    `Gear.weapons` holds per-character `replace(w)` copies, which is the
    guarantee `c.gains_property` is built on and which #652's `replace(arm)`
    extended to the arms a feat grants. So there is somewhere to record it
    and the verb to do it is not `counts_as` -- that one waives a printed
    Requirement and changes no weapon. #676.

    By group and not by ref, which is the opposite of `f3784` beside it and
    is right for the opposite reason: the card says "your unarmed attack"
    generally, and a *property* only ever adds where a *die* set across a
    group would lower a monk's."""
    c.change_dice("p5599", "1d8")
    c.gains_property("off-hand", group="unarmed", on=c.me)


@power("f3787", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3787(c: Cast) -> None:
    """The critical half, and the doubling.

    **"Double your racial bonus" needs no handle on the bonus.** The old
    note asked for one -- a stored modifier is a number nothing can reach
    back into -- and the stacking rule makes the question go away:
    `Mods.split` buckets a damage modifier by `(type, kind)` and takes the
    **max** within a bucket, so a second `kind="racial"` bonus of twice the
    printed amount *is* the doubled total. It reads the same whether or not
    `rt:r67-t0` is on the creature, which matters because nothing declares
    that trait yet (`f3788` records the same debt for `rt:r67-t1`).
    `ranger_c.f2398` is the precedent and argues it on the attack side.

    The printed amount is read off `racial_trait` in `game.db` rather than
    guessed: +1, rising at 11th and at 21st. Doubled, that is 2/4/6.

    "Arcane attack powers" is two keys, not one: `ARCANE` off the row, and
    `from_attack`, which is what keeps a zone's burn or an ongoing tick
    from counting. "While you are bloodied" is `c.bloodied(me)` and not a
    bare call -- the damage context's subject is whoever is being hit.
    """
    me = c.me

    def crit(ev: Any) -> None:
        if ev.attacker == me and ev.critical and _keyword(ev.power, Keyword.ARCANE):
            c.prone(on=ev.target)

    c.watch(Hit, crit, until=When.ENCOUNTER, waits=True)

    doubled = 2 * (1 + (c.level >= 11) + (c.level >= 21))
    c.bonus(
        "damage", doubled, kind="racial", on=me, until=When.ENCOUNTER,
        when=lambda ctx: bool(
            ctx.get("from_attack")
            and _keyword(ctx.get("power", ""), Keyword.ARCANE)
            and c.bloodied(me)
        ),
    )


@power("f3788", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3788(c: Cast) -> None:
    """`engine/equipment.py` puts no speed penalty on heavy armour, so the
    first clause has nothing to cancel. What is left is an altitude limit
    on a *racial* trait.

    **Re-aimed again, and the previous aim was wrong about the data.** It
    said "the thing this raises a ceiling on has no ref". It has two:
    `rt:r67-t1` and `rt:r68-t0`, and **both are in `game.db` with their
    full text**. What is missing is that no content row declares either --
    ordinary authoring, the same shape `f789` and `f791` turned out to be
    once their presence was written.

    So once the trait exists, this is the `c.change_amount` /
    `c.amount_for` pair and not a facility gap: the trait reads its
    altitude ceiling with a default, this feat raises it to 2. That is how
    the three warlord rows were written, and `c.amplify_bonus()` was not
    needed for any of them either.

    One marker, one gap: the undeclared trait. #581 is the sibling where
    the sub-option has no ref at all, which this is **not**.

    ## Re-pointed a third time, and the second aim was wrong in both halves

    It said the hold was *"no content row declares either"* trait and
    that *"once the trait exists, this is the `c.change_amount` /
    `c.amount_for` pair and not a facility gap"*. Measured, both halves
    are false:

    * **The fly speed is deliberately NOT a row.** `features/racial.py`'s
      own section header says so for these two races in as many words --
      *"a fly speed (twice) ... belong on the sheet or in
      `RaceLine.granted`, which is this file's charter"*. Declaring
      `rt:r68-t0` would have put in a row what that file had already
      ruled out.
    * **And there was no altitude to limit.** Nothing capped a height at
      all -- `c.leash` bounds distance from a creature or a square, not
      altitude -- so declaring the trait would have given this feat a
      number nothing read. That half is built now:
      `c.altitude_limit`, read by `falling.lift`, `#1507`.

    **What is actually missing is measured and is one spelling.** The fly
    speed never reaches a character, so there is no ceiling on them to
    raise. `chargen._MODE` matches the four mode words followed by a
    number and the word "squares", and reads the race block:

        r61  "Fly 6 squares (altitude limit 1)"              -> {'fly': 6}
        r67  "flight speed of 6 squares (altitude limit 1)"  -> {}
        r68  the same sentence                               -> {}

    One printed mechanic, two spellings, one read -- and **1 of the races
    in the book comes out with any movement mode at all**, which is the
    size of it. So this row waits on the sheet carrying the speed and its
    printed limit, not on a row and not on a verb.

    `#1508`.

    **Re-spelled twice, and the first spelling could never have gone
    green.** The symbol was `content.rt_r68_t0`, which names a gap in a
    form nothing can resolve: `blocked._surface` indexes `engine/`, `chargen/`,
    `etl/` and `spec`, there is no `content` key in it at all, and the
    wrong-module fallback below that demands the owner be an engine module
    -- so `_one("content.rt_r68_t0", _surface())` is a hard **False for
    ever**, measured. That is the worse failure of the two this file warns
    about: the marker is silent in both directions and reads exactly like a
    row legitimately still waiting, so the day somebody writes the trait
    nothing would say so. The same mistake `#1118` found on
    `chargen.CLASSES.vampire`, one directory further out.

    A **ref** is the form that resolves. `_one`'s first branch matches
    `rt:`-prefixed tokens and looks them up in `declared()`, counting a
    sibling as arrived only when it is declared *and not itself
    unfinished* -- which is precisely this wait, because there is nothing
    to raise a ceiling on until that row is written rather than merely
    headed. Measured today: `rt:r68-t0` resolves False, and the already
    declared `rt:r69-t1` resolves True through the same branch, so the
    spelling is live in both directions.

    `rt:r68-t0` and not `rt:r67-t1`: this card's printed line names one
    trait and it is that one. `rt:r67-t1` is the other half of the data
    finding above -- both refs are in `game.db` and neither is declared --
    and **what wants it was not re-checked here**, so it is recorded as a
    fact about the database rather than as a second wait on this row.

    ## Written: the sheet carries the speed and its ceiling now

    Which is what every re-aim above was waiting for. `_MODE` read one of
    the two printed spellings, so `r67` and `r68` -- which print *"a
    flight speed of 6 squares (altitude limit 1)"* on their own trait's
    Benefits line -- came out of `_races_from_the_book` as ordinary
    walkers; and a variant inherited its parent's empty `modes`
    wholesale, which was the second half nobody had looked at. Both are
    fixed, `RaceLine.altitude` carries the printed `1`, and `spawn` lays
    it as a `Mods` item. #1508.

    **`max`, written in place, and not a second `c.altitude_limit`.**
    `falling._altitude_limit` takes the **lowest** standing cap rather
    than the sum -- deliberately, so two cards each capping a height both
    apply and the stricter binds -- so laying a 2 beside the racial 1
    would leave `min(1, 2) == 1` and the feat would be worth nothing.
    The printed word is *"increases to 2"*, so the race's own number is
    what moves.

    Idempotent, which a trait has to be: this body runs at the top of
    every encounter and `max` sets rather than adds. Gated on the racial
    cap existing, so a character holding the feat without the trait
    raises nothing rather than minting a ceiling the page never gave
    it."""
    held = c.world.get(c.me, Mods)
    if held is None:
        return
    for mod in held.items:
        if mod.what == "altitude_limit" and mod.kind == "racial":
            mod.value = max(mod.value, 2)


@power("f3789", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3789(c: Cast) -> None:
    """Heroic tier, so 5 of each."""
    c.resist(5, DamageType.ACID, on=c.me, until=When.ENCOUNTER)
    c.resist(5, DamageType.POISON, on=c.me, until=When.ENCOUNTER)


@power("f3790", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3790(c: Cast) -> None:
    """A rider on a racial power the spec names by ref, so it can be
    watched. `PowerResolved` rather than `PowerUsed`: the save is "also",
    after the power has done its own work."""
    def resolved(ev: Any) -> None:
        if ev.actor == c.me and ev.power == "p16657":
            c.save(on=c.me)

    c.watch(PowerResolved, resolved, until=When.ENCOUNTER)


@power("f3791", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3791(c: Cast) -> None:
    """"You gain one additional use of the cf:artificer-f0 class feature per
    day."

    **Written.** The docstring this replaces said the pool was one nothing
    fills -- true when it was written, and the three things it waited on have
    all landed: `turns.short_rest` announces itself, "per day" means until a
    long rest (Camille's answer), and `Powers.per_day` holds the count
    between fights.

    What was still missing is smaller and was the actual obstacle: the
    allowance was a **module constant** that three rows handed to
    `c.per_day_left` by name, so a feat printing "one additional use" had
    nothing to raise. `features.martial_leaders.empowerments` is the reader
    now and this writes through it.

    `+ 1` off the printed constant rather than a literal 2, so the two move
    together if the page is ever read again.
    """
    from combat_engine.content.features.martial_leaders import (
        EMPOWERMENTS,
        EMPOWERMENTS_REF,
    )

    c.change_amount(EMPOWERMENTS_REF, EMPOWERMENTS + 1, on=c.me,
                    until=When.ENCOUNTER)


@power("f3792", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3792(c: Cast) -> None:
    """A cantrip making skill checks at a distance."""


@power("f3793", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3793(c: Cast) -> None:
    """The first clause has nothing to cancel. `rt:r69-t1` is
    declared and declared deliberately inert -- the checks it covers are
    not made in a fight and cost no action there -- so the -4 this feat
    lifts is never laid.

    What is left is widening `p16660`'s target line, and that is written
    here rather than in `p16660`'s body.

    **The verb exists and it is not `c.add_target`.** Both target verbs
    reach the power running *below* the caller through `dsl.running_below`,
    so neither can reach a use that has not started -- and neither can
    reach `p16660`'s own use from inside `p16660`, where `running_below`
    answers None. `c.extra_target(n, ref=)` is the one built for exactly
    this printed sentence: it lays an effect carrying **that row's own
    printed target line** with the count raised, so the side, the
    conditions and the 34 other `Target` fields survive, where a fresh
    `UpTo(count + 1)` would keep the number and silently drop them.

    So this is **not** a `#550` clause, and a body edit would have been the
    wrong place: the widening is a standing modifier on the character,
    asked when the targets are settled, not a line the body runs. `p7462`
    is the written precedent -- the same verb against
    `monk.level_0.FLURRIES` -- and `drivers.extra_target` drives it.

    **The row's last gap was the offer path, and it has landed.** The
    clause always moved `p16660`'s per-creature door from 1 to 2 and
    `dsl._auto_targets` always landed on two allies; what did not move was
    the **menu**. `p16660` is a standard action, so it is offered through
    `actions.legal`, and both of that path's readers -- `_aiming_branch`
    and `dsl.candidates` -- read `Power.target_of`, the printed line. The
    door said two and the menu offered one.

    They read `dsl.target_of` now, the per-creature door, which
    `dsl.target_of`'s own note had called *"a fair next step"*. Measured
    on this row, with the second ally brought into its Melee 1 reach so
    that two candidates exist at all:

        without the feat   door 1, two candidates, TWO offers of one ally
        with it            door 2, two candidates, ONE offer of two

    which is the printed sentence. `drivers.offer_reads_the_door` holds
    it, and the engine half is proven on a row this feat does not touch.

    Said at this length because the measurement is the whole argument:
    the clause had been written and correct for some time, and only the
    thing reading it was missing. #1369."""
    # `until=When.ENCOUNTER` and not a use-scoped hold: the card says
    # "whenever you use it", and this row is armed once at the start of the
    # fight by `turns.arm_traits`.
    c.extra_target(1, ref="p16660", on=c.me, until=When.ENCOUNTER)


@power("f3794", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3597", "w3602"))
def f3794(c: Cast) -> None:
    """Neither is a group, but both are rows in the weapon table, so the
    bonus is gated on the ref. Heroic tier, so +2.

    The property clause is written now: `c.gains_property` adds it to this
    character's own copy of the two-handed one of the pair, which is the
    weapon the sentence names, and `Cast._high_crit` reads it off the weapon
    in hand."""
    c.bonus("damage", 2, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: _holding_ref(c, "w3597", "w3602"))
    c.gains_property("high crit", ref="w3602")


f3795 = _grants("f3795", "f3795b")


def _a_drop_near_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """"You drop an enemy, or an enemy adjacent to you drops."

    `Dropped` names the creature going down `actor` and its killer
    `source`, so the two halves read different fields of the same event.
    """
    if ev.source == me:
        return True
    return distance(_at(world, me), _at(world, ev.actor)) <= 1


@power("f3795b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_REACTION, reach=PERSONAL, target=SELF,
       keywords=[Keyword.DIVINE, Keyword.NECROTIC], group=CHANNEL_DIVINITY,
       trigger="you drop an enemy, or an enemy adjacent to you drops",
       on=Trigger(Dropped, _a_drop_near_me, "a creature near you drops", creature=True))
def f3795b(c: Cast) -> None:
    """"Only once per turn" is a set cleared at the start of each turn
    rather than a `once=True`, because the limit is per creature and per
    turn, not per aura.

    Both payouts are hung on the aura's own duration, so when it lapses
    the watchers go with it.

    "Partial concealment against enemies in the aura" is `c.conceal` with
    a gate: the *attack* context carries `attacker`, which the damage one
    does not, and `query.concealment_of` is handed that context -- so the
    narrowing the card prints is sayable rather than a blanket -2.
    """
    ring = c.aura(1, label=c.ref, until=When.EONT)
    paid: set[int] = set()

    def in_the_ring(ctx: dict[str, Any]) -> bool:
        who = ctx.get("attacker")
        return who is not None and c.in_my_aura(who, label=c.ref)

    def bite(who: int) -> None:
        if who in paid or who == c.me or not c.in_my_aura(who, label=c.ref):
            return
        paid.add(who)
        c.flat(c.wis_mod, dtype=DamageType.NECROTIC, on=who)

    def turn_ended(ev: Any) -> None:
        paid.discard(ev.actor)
        bite(ev.actor)

    def swung(ev: Any) -> None:
        from combat_engine.engine.triggers import by_melee

        if ev.target == c.me and by_melee(c.world, c.me, ev):
            bite(ev.attacker)

    if ring:
        c.conceal(on=c.me, until=When.EONT, when=in_the_ring)
        c.watch(TurnEnd, turn_ended, until=When.EONT)
        c.watch(AttackDeclared, swung, until=When.EONT)


@power("f3796", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p6189",
       on=Trigger(PowerUsed,
                  lambda w, me, ev: ev.actor == me and ev.power == "p6189",
                  "you use that racial power"))
def f3796(c: Cast) -> None:
    """A window after the racial power: every heal from `f3668b` until the
    end of the next turn pays more.

    **The last piece was telling that heal from any other.** `Healed` now
    carries the row that paid out, and `f3668b` heals through `c.surge`,
    which passes its own ref -- so `c.healed_by(ev, ref="f3668b")` is the
    narrowing the card prints. Written without it the top-up would have
    ridden on every heal this caster sourced for the round, which is more
    than the card grants.
    """
    extra = c.cha_mod

    def more(ev: Healed) -> None:
        if ev.source == c.me and c.healed_by(ev, ref="f3668b"):
            ev.amount += c.roll("1d8") + extra

    c.watch(Healed, more, until=When.EONT, window=Window.BEFORE,
            on=c.me, label=c.ref)


@power("f3797", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, implemented_in=("p13506",))
def f3797(c: Cast) -> None:
    """A combined attack -- the character and its creature swinging as one
    row -- and the right to use a second row off the back of that hit.

    Not the ranger's beast, which now exists: this is the animal a
    different class feature grants, and what the row turns on is the
    pairing of the two attacks rather than the creature.

    **Written, as the `#550` clause in `p13506`'s body.** That row
    (`powers/druid/level_0.py`) makes both swings in one body and both
    return a bool, so the pairing the old marker named was already there
    and no facility was owed. `powers/druid/level_0._both_hit_for_f3797`
    is the clause: gated on `c.feat("f3797")`, priced with
    `c.expend_row("p6189")`, wrapped in `c.credit("f3797")` and paying
    `p6189`'s own die to each of the two targets. `implemented_in=` rather
    than a rider hung here, which would be the pre-`#550` shape the
    convention exists to retire.

    **The judgement that edit had to make, and what it chose.** *"The
    extra damage from your `p6189` power"* is a die that row picks off the
    attack that triggered it -- the weapon die for a weapon attack, a flat
    `1d8` otherwise -- and the two hits are not the same kind of attack.
    `p13506` carries `Keyword.WEAPON`; the companion's basic is
    `engine/basic.BEAST`, whose header deliberately omits it because the
    creature has no hands. So the die is asked **per hit**: the character's
    half pays the weapon die and the animal's half pays the flat one. The
    alternative -- one amount settled by the character's own attack and
    paid twice -- would hand the animal a weapon die off a trigger it does
    not satisfy, and `p6189`'s own test is what already rules on that.
    `_racial_die` restates the test rather than firing the row, because
    `p6189` also hands its damage type on to a lent clause and this clause
    wants the number only.

    **The old symbol was this row's own and is retired by being written.**
    It had been split off `c.combined_attack()`, which it shared with
    `m3842a3` (level 13) whose want really *is* a facility -- one attack
    rolled on behalf of several creatures. That half stays where it is;
    one symbol serving two needs can go green correctly for neither."""


@power("f3798", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p6189 with cf:barbarian-f2c0's attack",
       on=Trigger(PowerResolved, _furious_on_burn, "you use it with that"))
def f3798(c: Cast) -> None:
    """"With that attack" is the `Hit` the racial power answered, and the
    event names it now.

    On the resolution rather than the use, because `dsl.use` marks the
    row spent between the two -- handing the use back any earlier gives
    it back before it is taken.

    **This row could never fire until today.** The predicate asked for
    `p4807`, which is the compendium's second id for the card and is
    declared by nothing, so the comparison was False for every event the
    row ever saw and the use was never handed back. It carried no marker,
    so it reported finished. `lint.py` now refuses an unmarked row that
    gates on a ref no row declares, which is the check that would have
    caught it.
    """
    c.restore_use("p6189")
