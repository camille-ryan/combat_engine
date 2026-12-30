"""Weapon-slot magic items, heroic tier: the third wave of blocks.

Nothing here declares a weapon. The ladder, the enhancement bonus, the
critical rider and the base-item restriction are columns in `game.db` and
are laid on by `engine/equipment.py`; what is written here is only the part
that needs a body. A magic weapon is a longsword with extra properties, so
the group a card names -- spear, mace, hand crossbow -- is never checked
either: the item was dealt to whoever is holding it.

Four judgements run through the file.

* **The damage context *does* carry the weapon now, and this bullet said
  for a long time that it does not.** `#1276` added `ctx["weapon"]` -- the
  base ref of the weapon the blow came through -- and `ctx["group"]`, and
  `resolve.deal_damage` has stamped both since; `Cast._swung_weapon` writes
  it only for a row carrying the weapon keyword, so an implement power and
  a trait's flat payout arrive with `""`. So "using this weapon" **is**
  gatable, and `c.my_weapon()` is the other half: the weapon *this block
  sits on*, matched by `Weapon.item`, which is what tells a character's
  magic axe from their magic bow. `i1737x1` is written that way.

  The old reading is kept only as the fallback for the case that still
  cannot be resolved -- `c.my_weapon()` answering None, a block not laid on
  a carried weapon -- where the character holds the item for as long as the
  property is armed and every weapon swing is treated as the item's. Rows
  written before `#1276` are still armed always-on and are not being swept.
* **"Once per round" is written as "once per turn of mine"**: nothing
  counts rounds for a creature, and a flag cleared on the wielder's own
  `TurnStart` is the same window for every row that prints the phrase.
* **The item's own level** is `get(c.ref).level`, for the cards printing
  "the weapon's level + 3" as an attack bonus. `Attack(printed=)` is the
  wrong tool -- it takes the *character's* level term back out again.
* **A damage type a card changes is `c.deals`**, and it is a true
  override: `Cast._typed` beats the type the power printed, so "**all**
  damage is X" is said in full. The gate that is left is the keyword --
  the override speaks for `Keyword.WEAPON` rows, which is what every card
  in this file means, and `c.deals(implement=True)` is the other half for
  the implement files. A weapon *made* of something still only fills in
  what a row left untyped; that one is the gear, not this call.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.strikers import pay_extra
from combat_engine.content.items.weapon import _is_it, by_this, with_this
from combat_engine.engine import (
    AC,
    AT_WILL,
    CON,
    DAILY,
    DEX,
    EACH_ENEMY,
    EACH_OTHER,
    ENCOUNTER,
    EVERY_DIE,
    FORT,
    FREE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    STR,
    WILL,
    ActionType,
    Attack,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageApplied,
    DamageType,
    Defences,
    Dropped,
    Effect,
    EffectApplied,
    Forced,
    ForcedMove,
    Gear,
    Healed,
    Health,
    Hit,
    Keyword,
    Melee,
    Miss,
    Mods,
    Movement,
    PowerUsed,
    Ranged,
    Scenery,
    SecondWind,
    Trigger,
    TurnStart,
    When,
    Window,
    World,
    both,
    by_keyword,
    by_me,
    by_melee,
    by_melee_only,
    by_opportunity,
    by_ranged,
    get,
    power,
    query,
)
from combat_engine.engine.basic import RANGED

#: `PowerResolved` is the one event this file needs that the engine's
#: package does not re-export. It is the only place "you miss **every**
#: target" can be asked, so it is imported from the module it lives in
#: rather than approximated off a single `Miss`.
from combat_engine.engine.events import Boosted, DamageRolled, PowerResolved
from combat_engine.engine.query import shaped
from combat_engine.engine.resolve import _implement_for, retract_miss

ITEM = "item"

#: The four defences, for the cards printing "all defenses".
_DEFENCES = (AC, FORT, REF, WILL)

#: The rogue's extra damage, by the label `strikers.extra_damage` latches
#: and pays under -- which is what `i3096x1` lifts the cap on. `i1340x1`
#: raises the same feature's size through the `"<this> damage"` key.
_SNEAK = "cf:rogue-scoundrel-f4"


# -- gates on a context -----------------------------------------------------


def _against(c: Cast, *words: str):  # noqa: ANN202
    """Gate: the creature this is aimed at is one of these.

    Serves a **skill check** as well as damage and attacks, because
    `skills.modifier` puts the creature a check is about under the same
    `target` key -- see `i3555x1`.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return foe is not None and bool(c.kinds_of(on=foe) & set(words))

    return gate


def _dealt_by(c: Cast, *words: str):  # noqa: ANN202
    """Gate on a *resist* read: `c.resist`'s context carries `source`."""

    def gate(ctx: dict[str, Any]) -> bool:
        who = ctx.get("source")
        return who is not None and bool(c.kinds_of(on=who) & set(words))

    return gate


def _swung_by(c: Cast, *words: str):  # noqa: ANN202
    """Gate on a *defence* read: the attack context carries `attacker`."""

    def gate(ctx: dict[str, Any]) -> bool:
        who = ctx.get("attacker")
        return who is not None and bool(c.kinds_of(on=who) & set(words))

    return gate


def _charging(ctx: dict[str, Any]) -> bool:
    return bool(ctx.get("charge"))


def _opportunity(ctx: dict[str, Any]) -> bool:
    return bool(ctx.get("opportunity"))


def _aimed_at(who: int):  # noqa: ANN202
    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") == who

    return gate


# -- predicates -------------------------------------------------------------


def _type_words(world: World, who: int | None) -> frozenset[str]:
    """A creature's type words, asked from a predicate.

    `c.kinds_of` is the verb and a predicate is handed `(world, me, ev)`
    with no `Cast` to call it on, so one is built as a probe.
    """
    if who is None:
        return frozenset()
    return Cast(world=world, me=who, ref="").kinds_of(on=who)


def _struck_kind(*words: str, natural: int = 0):  # noqa: ANN202
    """Predicate: I hit a creature of one of these kinds.

    The kind belongs in the predicate rather than in the body: a triggered
    daily is expended when it fires, so a row that fires on every hit and
    then finds the target is not a demon has spent itself for nothing.

    `natural` is the same argument for "and the d20 roll is 15 or higher":
    the live `AttackResult` rides on the outcome as a plain attribute, so
    it is read with `getattr` rather than declared.
    """

    def pred(world: World, me: int, ev: Any) -> bool:
        if getattr(ev, "attacker", None) != me:
            return False
        if natural:
            result = getattr(ev, "result", None)
            if result is None or result.natural < natural:
                return False
        return bool(_type_words(world, getattr(ev, "target", None)) & set(words))

    return pred


def _by_class(cls_: str):  # noqa: ANN202
    """Predicate: the row that caused this is that class's.

    "A bard charm power", "a sorcerer attack power". Not a gap: the
    attack events carry `power`, and a row's class is a header field, so
    the question is `get(ev.power).cls`. An item's own blocks are
    `cls="item"` and answer False, which is right -- the card means the
    wielder's class power and not the weapon's.
    """

    def pred(world: World, me: int, ev: Any) -> bool:
        p = get(getattr(ev, "power", "") or "")
        return p is not None and p.cls == cls_

    return pred


def _bloodied_by_adjacent(world: World, me: int, ev: Any) -> bool:
    """An adjacent enemy bloodied me **with a melee attack**.

    `by_melee_only` and not `by_melee`: a close burst is a close attack,
    not a melee one, and the card says melee.
    """
    who = getattr(ev, "source", None)
    return (
        getattr(ev, "actor", None) == me
        and who is not None
        and query.team(world, who) is not query.team(world, me)
        and query.distance_between(world, who, me) <= 1
        and by_melee_only(world, me, ev)
    )


def _missed_ac(world: World, me: int, ev: Any) -> bool:
    """"You miss with an attack that targets AC."

    `resolve.attack` hangs `vs` on the `Hit`/`Miss` as a plain attribute --
    the comment there says it was added so "an attack against your AC
    misses you" had something to read -- so it is a `getattr`, like
    `opportunity` and `charge`.
    """
    return getattr(ev, "attacker", None) == me and getattr(ev, "vs", None) is AC


def _arcane_implement(c: Cast, who: int) -> list[str]:
    """That creature's arcane implement attack rows.

    `c.borrowed_rows` is the lister -- standard-action at-will attacks,
    melee on one call and ranged on the other -- and the two keywords are
    the whole of "an arcane implement attack".
    """
    refs = c.borrowed_rows(who) + c.borrowed_rows(who, melee=False)
    out = []
    for ref in refs:
        p = get(ref)
        if p is not None and {Keyword.ARCANE, Keyword.IMPLEMENT} <= set(p.keywords):
            out.append(ref)
    return out


def _my_shove(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "source", None) == me and getattr(ev, "how", None) in (
        Forced.PUSH,
        Forced.PULL,
    )


def _all_missed(world: World, me: int, ev: Any) -> bool:
    """Every roll this use made came up short -- "you miss every target".

    `PowerResolved` carries the whole set of `AttackResult`s, which is the
    only place the question can be asked: a `Miss` is one target's.
    """
    rolls = getattr(ev, "rolls", None) or []
    return (
        getattr(ev, "actor", None) == me
        and bool(rolls)
        and not any(r.hit for r in rolls)
    )


def _once_a_turn(c: Cast) -> dict[str, bool]:
    """A flag cleared at the start of the wielder's turn.

    "The first time each round" and "once per turn" both come to this, and
    nothing on the board counts rounds per creature.
    """
    flag = {"spent": False}

    def fresh(ev: TurnStart) -> None:
        if ev.actor == c.me:
            flag["spent"] = False

    c.watch(TurnStart, fresh, until=When.ENCOUNTER)
    return flag


# -- level 8 ----------------------------------------------------------------


def _my_second_wind(world: World, me: int, ev: Any) -> bool:
    """"You use your second wind **on your turn**." The clause matters: a
    leader row can hand you one in the middle of somebody else's."""
    return getattr(ev, "actor", None) == me and world.turn == me


@power(
    "i2886x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2886x1(c: Cast) -> None:
    """`query.speed` is handed `{"charge": True}` by the three places that
    measure a charge's run and nothing at any other call site, so the gate
    is exact rather than a bonus to all movement."""
    c.bonus("speed", 2, kind="item", on=c.me, until=When.ENCOUNTER, when=_charging)


@power(
    "i2886p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    is_charge=True,
)
def i2886p1(c: Cast) -> None:
    """`charges=True` or the engine measures reach before the run and
    refuses the row wherever a charge is worth making. Only the first swing
    is the charge's; the second is an ordinary basic at the same creature,
    and `c.landed` is what each of them hit on."""
    foe = c.target
    if foe is None:
        return
    if not c.charge_at(foe):
        return
    first = c.landed
    c.basic(on=foe)
    if first and c.landed:
        c.flat(c.roll("1d6"), on=foe)


@power(
    "i2950x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2950x1(c: Cast) -> None:
    def on_crit(ev: Hit) -> None:
        if ev.attacker == c.me and ev.critical:
            c.prone(on=ev.target)

    c.watch(Hit, on_crit, until=When.ENCOUNTER, waits=True)


@power(
    "i2950p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2950p1(c: Cast) -> None:
    """"Per plus" is the enhancement as a die count, and the four printed
    conditions are asked of whoever is taking the damage."""
    dice = f"{max(1, c.enhancement)}d6"
    helpless = (
        Condition.BLINDED,
        Condition.PRONE,
        Condition.RESTRAINED,
        Condition.HELPLESS,
    )

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return foe is not None and any(c.is_(x, on=foe) for x in helpless)

    c.bonus("damage", 0, dice=dice, on=c.me, until=When.EONT, when=with_this(c, gate))


@power(
    "i2954x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2954x1(c: Cast) -> None:
    """The wider crit is for divine melee attack powers made with it, as a weapon or an
    implement."""
    def divine_melee(ctx: dict[str, Any]) -> bool:
        row = get(str(ctx.get("power") or ""))
        return (row is not None and ctx.get("reach") == "melee"
                and Keyword.DIVINE in c.keywords_of(row))

    c.as_implement(only=("divine",), on=c.me)
    c.bonus("crit_range", 1, on=c.me, until=When.ENCOUNTER, when=with_this(c, divine_melee))


@power(
    "i2989p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    attack=Attack(STR, vs=WILL),
    trigger="you reduce an enemy to 0 hit points with this weapon",
    on=Trigger(Dropped, by_this("i2989p1"), "you drop an enemy with this weapon", creature=True),
)
def i2989p1(c: Cast) -> None:
    """`Dropped` carries `source`, so `by_me` is the whole predicate. A
    burst picks its own targets, so the dispatcher does not aim this at
    the creature that just fell."""
    if c.strike():
        c.blinded(until=When.EONT)


@power(
    "i3037x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3037x1(c: Cast) -> None:
    """**Which hand a weapon is in CAN be asked, and the old marker said it
    could not.** `Gear.off` is a live property -- the second melee weapon,
    with a shield counting as occupying that hand -- and
    `cf:fighter-weaponmaster-f3s2` reads `gear.off is None` as its printed
    Requirement, so "records what is held and not where" was false.

    `c.off_hand()` was also doing duty for a second and different need. The
    two `cf:fighter-weaponmaster-f3` rows that carry it want the hand that
    *swung*, off a damage context that has no such key; this row wants
    which hand the item's own weapon is in, which `c.my_weapon()` and
    `Gear.off` answer between them.

    **The gate is still not written, because it could never be true.**
    `equipment._base_for` lays a weapon item on `gear.main or
    gear.implement` unless the caller passes `onto=`, and **nothing
    anywhere passes it**: `chargen.spawn` is the only path that deals a
    kit and it calls `equip(world, eid, magic)` bare. So `c.my_weapon()`
    is the main-hand weapon in every fight that can be built today, and a
    gate comparing it against `gear.off` would be False forever -- which
    is worse than the over-application below, because it reads as a
    working restriction. Measured on the audit board at five seeds: the
    wielder holds one weapon and `gear.off` is None at every one. Driven
    both ways on a dealt character holding two: without `onto=` the item
    is on `gear.main` and the gate is False, with it named the gate is
    True -- so the symbol names the thing that would pay the clause.

    ## Written, and the gate is live

    Camille's ruling, `#1492`:

    > *"Yeah, we should be tracking what hand items are in. But for this
    > specific item, it should only be dealt for `f173`
    > loadouts, so that it is in the offhand."*

    So `chargen.spawn` passes `onto="off"` for the items in
    `chargen.OFF_HAND_ONLY`, and `equipment._base_for` takes `"off"` as a
    **reserved selector** rather than a weapon ref. That second half is
    what the paragraph above had right and is why naming a ref was not
    enough: the match is on `Weapon.ref` and the commonest two-weapon
    hand here is **two of the same ref**, where it takes the main hand
    every time. Measured both ways on a hand of two identical refs --
    `onto=""` lays the item on `weapons[0]`, `onto="off"` on
    `weapons[1]` and `gear.off.item` reads it.

    The gate is therefore `c.my_weapon()` against `gear.off`: which hand
    the **item's own** weapon is in, which is the question this row asks
    and not the one `c.off_hand()` answers.

    **The dealing half of her ruling needed no code, which a plant
    proved.** A pool filter was written -- keep this item out of a
    one-weapon character's pool -- and removing it changed nothing:
    `i3037` comes out 2 times to two-weapon loadouts and **0 times to
    one-weapon ones either way**, because `_fits_base` already matches
    the printed base against what the character carries. Reverted; a
    code path with no effect is worse than none.

    The attack context carries `opportunity`, which was always the exact
    half."""
    mine = c.my_weapon()
    gear = c.world.get(c.me, Gear)
    off = gear.off if gear is not None else None
    if mine is None or off is None or off is not mine:
        return
    c.bonus(
        AC, c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER,
        when=_opportunity,
    )


@power(
    "i3050x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3050x1(c: Cast) -> None:
    """*"You take no attack penalty when using this weapon underwater."*

    **Written. The note below is the diagnosis and its last step was
    overtaken**; what landed is at the end.

    **Re-pointed: `c.underwater_penalty()` was a synonym nobody else used.**
    `f2903b` prints the same clause and already names the gap
    `c.terrain(penalty=)` -- `c.terrain` answers only *whether* the fight is
    aquatic, and nothing in `engine/` charges anything for it, so a waiver
    would have nothing to take off. One symbol for the two rows printing
    the sentence, rather than one each.

    **`story.terrain_words` is dropped from the marker, because that half
    arrived.** It said *"`World.terrain` is empty in every fight and every
    `c.terrain(...)` gate is False"*, and that has stopped being true:
    `story.run.ground` does `world.terrain |= set(scene.terrain)` and is
    called in the fight path, and `"aquatic"` is one of
    `cast.TERRAIN_WORDS`' eighteen words. So the engine can be told the
    fight is underwater.

    What is still absent is the thing to waive: `c.terrain` answers
    *whether* the fight is aquatic and **nothing in `engine/` charges an
    attack penalty for it**, so a waiver would have nothing to take off.
    One symbol, named by the two rows printing the sentence -- `f2903b`
    prints the same clause. Naming both was right when both were missing
    and over-states the gap now.

    ## What landed

    **The penalty exists**, and that is the step the note above got wrong
    by being written before `#949`. `resolve._underwater` charges the DMG
    p.45 aquatic modifiers -- the fire-keyword -2, the wrong-weapon -2 and
    the aquatic creature's +2 -- and quotes the page for each. So there is
    something to waive.

    `c.no_underwater_penalty(ref=)` is the waiver, read by `_underwater`
    through `_mods` with the attack's own context.

    **`ref=` is the width and this card is the narrow one.** It says *"this
    weapon"*, so it passes the weapon the item sits on and the gate reads
    `ctx["weapon"]`; `f2903b` says *"a weapon other than a spear or
    crossbow"* and passes nothing. A flag on the creature could not have
    told the two apart, which is why the waiver is a gated modifier.

    `c.my_weapon()` is the weapon, not `held=`: this is a **weapon** block,
    so the clause is about the weapon the block is printed on -- the
    distinction `c.gains_property`'s own note draws, where `held=True`
    would lend the waiver to a second weapon in the other hand.

    And it waives the **weapon** bullet only. The fire-keyword -2 and the
    aquatic +2 are different printed sentences and this card names
    neither."""
    own = c.my_weapon()
    if own is None:
        return
    c.no_underwater_penalty(ref=own.ref, on=c.me, until=When.ENCOUNTER)


@power(
    "i3050p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3050p1(c: Cast) -> None:
    """Two power bonuses do not add and the larger wins, which is exactly
    what the printed "or" means where both halves are true."""
    if c.terrain("aquatic"):
        c.bonus("attack", 2, kind="power", on=c.me, until=When.EONT, once=True,
                when=with_this(c))
    c.bonus(
        "attack", 5, kind="power", on=c.me, until=When.EONT, once=True,
        when=with_this(c, _against(c, "water", "aquatic")),
    )


@power(
    "i3057x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3057x1(c: Cast) -> None:
    """Healing is not read through `Mods`, but it does not have to be:
    `resolve.heal` announces `Healed` **before** the hit points go on and
    `amount` is negotiable there -- the seam `c.half_healing` uses -- so
    the item bonus is added to the offer.

    "To an ally" leaves the wielder's own healing out, which is the one
    word that makes this narrower than every heal the character rolls."""
    plus = c.enhancement

    def restored(ev: Healed) -> None:
        if ev.source == c.me and ev.target != c.me:
            ev.amount += plus

    c.watch(Healed, restored, until=When.ENCOUNTER, window=Window.BEFORE)


@power(
    "i3099x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3099x1(c: Cast) -> None:
    """Both halves now: a melee attack, and **this** weapon.

    The note said `ConditionApplied` "names the source and the condition and
    not the row that applied it, so 'with a melee attack' cannot be asked".
    It names the row, and `by_melee_only` reads the shape off the ref --
    close attacks excluded, because the card says melee.

    **"Using this weapon" is answered by `ConditionApplied.weapon`** (#653),
    which `c.condition` stamps from the `Cast` that laid the hold -- the
    only thing that knows which arm swung. Before it, an immobilisation
    through anything the wielder held armed this, which was wider than the
    card.

    `c.my_weapon()` is the weapon this row's item sits on, so the comparison
    is "the hold came through my blade" and not "I was holding my blade"."""

    def held(ev: ConditionApplied) -> None:
        mine = c.my_weapon()
        if mine is None or getattr(ev, "weapon", "") != mine.ref:
            return
        if (ev.source == c.me
                and ev.condition == Condition.IMMOBILIZED
                and by_melee_only(c.world, c.me, ev)):
            c.grants_advantage(on=ev.target, until=When.EONT)

    c.watch(ConditionApplied, held, until=When.ENCOUNTER)


@power(
    "i3099p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(3),
    target=ONE_CREATURE,
    attack=Attack(CON, vs=FORT),
)
def i3099p1(c: Cast) -> None:
    """"Constitution + this weapon's enhancement bonus" is the header's
    ability with `c.strike(plus=)`, the one door for a flat add to a
    declared attack roll."""
    if c.strike(plus=c.enhancement):
        c.pull(3)


@power(
    "i3135x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3135x1(c: Cast) -> None:
    """Untyped damage only: a blow that is already fire stays fire."""
    c.resist(3 + 2 * c.enhancement, DamageType.FIRE, on=c.me)
    c.deals(DamageType.COLD, on=c.me, from_=DamageType.UNTYPED, when=with_this(c))


@power(
    "i3135p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[Keyword.COLD],
)
def i3135p1(c: Cast) -> None:
    """"The weapon's level + 3" is a flat number rather than an ability, so
    the roll is made in the body off the item's own declared level."""
    if c.attack(get(c.ref).level + 3, REF).hit:
        c.damage("1d10", dtype=DamageType.COLD)
        c.immobilized(until=When.SAVE_ENDS)


@power(
    "i3135p2",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=NO_TARGET,
)
def i3135p2(c: Cast) -> None:
    """A fire on the map is scenery, and putting one out is `c.douse`. The
    saving throw is named so it finds the burn rather than whatever else
    an ally happens to be carrying."""
    for fire in c.scenery("fire", within=5):
        c.douse(on=fire)
    for ally in c.within(5, side="ally"):
        c.save(on=ally, against="fire")


@power(
    "i3145x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3145x1(c: Cast) -> None:
    """Each wound is its own modifier, laid with `stacks=True` because the
    card says cumulative and two power bonuses would otherwise collapse to
    the largest. Striking somebody else ends the set, which is the printed
    way out of it."""
    plus = c.enhancement // 2
    if plus < 1:
        return
    flag = _once_a_turn(c)
    state: dict[str, Any] = {"foe": None, "mods": []}

    def wound(ev: Hit) -> None:
        if not by_this("i3145x1")(c.world, c.me, ev) or flag["spent"]:
            return
        flag["spent"] = True
        if ev.target != state["foe"]:
            for eff in state["mods"]:
                c.world.effects.end(eff, "another enemy was struck")
            state["mods"] = []
            state["foe"] = ev.target
        state["mods"].append(
            c.bonus(
                "damage", plus, kind="power", on=c.me, until=When.ENCOUNTER,
                stacks=True, when=with_this(c, _aimed_at(ev.target)),
            )
        )

    c.watch(Hit, wound, until=When.ENCOUNTER)


def _bonded_wielder(world: World, eid: int, item: str) -> bool:
    """Is this creature the item's bonded wielder?

    *"During an extended rest, a creature possessing a sword of Tyr can
    bond with the weapon, becoming its bonded wielder."* -- the gate on
    both of the sword's rows, read off `Gear.bonded`.

    A `requires=` rather than a body guard, so the page can say why the
    row is refused and `usable` answers before the action is spent.
    """
    from combat_engine.engine.components import Gear

    gear = world.get(eid, Gear)
    return gear is not None and item in gear.bonded


@power(
    "i3411x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    requires=lambda world, eid: _bonded_wielder(world, eid, "i3411"),
    requires_text="you must be the sword's bonded wielder",
)
def i3411x1(c: Cast) -> None:
    """*"When you damage a creature with a weapon attack using this
    weapon, that creature cannot regain hit points until the end of its
    next turn."*

    **The bond is recorded now.** `Gear.bonded` holds the item refs a
    creature is the bonded wielder of -- a persisted field rather than
    an `Effect`, because *"during an extended rest, a creature
    possessing a sword of Tyr can bond with the weapon"* is not a board
    event and a hold would expire with the encounter.

    A `requires=` rather than a guard in the body, so the page can say
    why the row is refused and `usable` answers before the action is
    spent. `c.bonded` is the same question asked from inside a body and
    `c.bond` is the writer.

    The scrying and the rest-time temporary hit points stay out of
    scope: they have no combat meaning, which is what the old note said
    and is still true.

    **What `c.bonded()` needs, stated here once for both rows that carry
    it.** A bond is formed during an extended rest, is held by one creature
    at a time per weapon, and gates the item's *powers* -- so it is a
    persisted fact about a character and an item, not a board effect:
    `story/save.py`'s sheet is where it would live and `usable` is what
    would read it. `i3412x1` is the second row and says the same thing;
    `chargen` deals the item to a character and records nothing linking the
    two beyond possession.

    Worth knowing when that is built: `i2359x1` waits on
    `c.bonded_to(penalty=)` for a different printed clause -- the penalty
    for swinging a weapon you are *not* bonded to -- over the same absence.
    Three rows, two symbols, because the two cards want opposite sides of
    it; whoever lands the record should close both groups."""

    def hurt(ev: DamageApplied) -> None:
        if by_this("i3411x1")(c.world, c.me, ev) and ev.target != c.me:
            c.no_healing(on=ev.target, until=When.EOTNT)

    c.watch(DamageApplied, hurt, until=When.ENCOUNTER)


@power(
    "i3411p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i3411p1(c: Cast) -> None:
    """Two of these weapons melt into one, which is a fact about the
    treasure and not about a fight. Deliberately inert."""
    c.note("i3411p1: two of these weapons meld into one, keeping the greater plus")


@power(
    "i3411p2",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
)
def i3411p2(c: Cast) -> None:
    """The extra [W] is laid as a one-shot damage modifier before the swing
    rather than dealt after it: `c.basic` rolls its own damage and there is
    no second packet to add to.

    "An arcane implement attack" is not a class gate at all -- it is two
    keywords -- so the ally's own rows are listed and the arcane implement
    ones offered to `c.grant_attack(ref=)`. An ally holding none makes no
    attack, which is the card: it names the kind of attack, not a basic
    one."""
    foe = c.target
    if foe is None:
        return
    c.bonus("damage", 0, dice=c.w(), on=c.me, until=When.EOT, once=True)
    c.basic(on=foe)
    allies = c.within(10, side="ally")
    if not allies:
        return
    who = c.choose(allies, "who strikes after you")
    if who is None:
        return
    rows = _arcane_implement(c, who)
    if rows:
        pick = c.choose(rows, "which arcane implement attack") or rows[0]
        c.grant_attack(who, on=foe, ref=pick)


@power(
    "i3411p3",
    level=8,
    cls=ITEM,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
    out_of_combat=True,
)
def i3411p3(c: Cast) -> None:
    """The weapon comes back to hand from a mile off. Nothing on the board
    is a mile away and nothing takes a weapon that far, so this is inert by
    choice rather than unfinished."""
    c.note("i3411p3: the weapon returns to the wielder's hand from up to a mile")


@power(
    "i3451p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    is_charge=True,
)
def i3451p1(c: Cast) -> None:
    """The flight is granted for the turn and the charge then uses it:
    `c.charge_at` runs on whatever modes the creature has when it moves."""
    foe = c.target
    if foe is None:
        return
    c.mode("fly", c.enhancement, on=c.me, until=When.EOT)
    c.charge_at(foe)


@power(
    "i453x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i453x1(c: Cast) -> None:
    """Untyped damage only, which is a damage type like any other here --
    `DamageType.UNTYPED` is a member, and a resistance to it is what
    "resist 5 all" writes for a sword. Twice the enhancement, read off
    the item's own column."""
    c.ignore_resistance(
        2 * c.enhancement, DamageType.UNTYPED, on=c.me, until=When.ENCOUNTER,
        when=with_this(c),
    )


@power(
    "i460x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i460x1(c: Cast) -> None:
    """The point is counted when the modifier is read, which is the moment
    the card means -- not when the property was armed."""
    c.bonus(
        "damage", 1, kind="item", on=c.me, until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: c.points() >= 1),
    )


@power(
    "i556p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    trigger="you hit with this weapon",
    on=Trigger(Hit, by_this("i556p1"), "you hit with this weapon"),
)
def i556p1(c: Cast) -> None:
    """"Save ends both" is one effect with the ongoing damage hung on it,
    or the victim gets two throws and shakes off half of one sentence."""
    c.condition(
        Condition.SLOWED, until=When.SAVE_ENDS, ongoing=(5, DamageType.POISON)
    )


@power(
    "i678p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="an adjacent enemy bloodies you with a melee attack",
    on=Trigger(Bloodied, _bloodied_by_adjacent, "an adjacent enemy bloodies you"),
)
def i678p1(c: Cast) -> None:
    """`Bloodied.source` names the striker, so the swing goes back at it.
    "With a melee attack" is the dropped half -- the event carries no
    attack, so the shape of the blow cannot be asked. `c.run_at` is the
    printed "you must end your movement adjacent to that enemy".

    **"With a melee attack" is written now.** `Bloodied` gained a `power`
    field, so the blow's shape is askable, and the predicate is
    `by_melee_only` rather than `by_melee` -- that one counts a close burst
    as melee and this card does not.
    """
    foe = getattr(c.trigger, "source", None)
    if foe is None:
        return
    c.basic(on=foe)
    if c.landed:
        c.push(5, on=foe)
        c.run_at(foe)


@power(
    "i692p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FEAR],
    trigger="you reduce an enemy to 0 hit points with this weapon",
    on=Trigger(Dropped, by_this("i692p1"), "you drop an enemy with this weapon", creature=True),
)
def i692p1(c: Cast) -> None:
    comp = c.companion()
    if comp is None:
        return
    for foe in c.within(1, of=comp, side="enemy"):
        c.grants_advantage(on=foe, until=When.EONT)


@power(
    "i820p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i820p1"), "you hit with the weapon"),
)
def i820p1(c: Cast) -> None:
    """`partial=True` is the line the card draws: ordinary cover and
    concealment stop helping, total concealment and superior cover go on
    working, which is the second printed sentence."""
    foe = c.target
    if foe is None:
        return
    c.no_cover(on=foe, until=When.SAVE_ENDS, partial=True)
    if "shadow" in c.kinds_of(on=foe):
        c.penalty("attack", 2, on=foe, until=When.SAVE_ENDS)


@power(
    "i924x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i924x1(c: Cast) -> None:
    """The weapon's invisibility has no reader; what it buys does.

    **Two things the old shape got wrong, both fixed by holding this on the
    wielder instead of on the enemies.** It laid a grant per enemy, so the
    advantage applied to *any* attack rather than a melee one -- combat
    advantage was a fact about the pair of creatures with no attack in it --
    and an enemy that walked onto the board afterwards never got one. Asked per
    swing, both go away: the shape comes off the row and the set of enemies is
    never fixed at all.

    "Until you successfully hit" ends the whole thing on the first landed blow,
    which is still a watcher, and now there is one effect to end rather than a
    list."""
    from combat_engine.engine.dsl import get

    def swung(ctx: dict[str, Any]) -> bool:
        """A melee attack. "Using the weapon" is not asked and cannot be.

        The context carries the row, the attacker and the target, and no
        weapon -- so which of two held things a melee row swung is not a
        question here. It is left implicit the way the old shape left it:
        this property belongs to the weapon in hand, and a melee row swings
        what is in hand. A character wielding this *and* something else in
        the off hand is where that reading goes wrong, and it is narrower
        than the grant-per-enemy it replaces either way.
        """
        row = get(ctx.get("power", ""))
        return row is not None and row.reach.kind == "melee"

    granted = c.gains_advantage(with_this(c, swung), until=When.ENCOUNTER, on=c.me)

    def seen(ev: Hit) -> None:
        if by_this("i924x1")(c.world, c.me, ev) and granted is not None:
            c.world.effects.end(granted, "the weapon became visible")

    c.watch(Hit, seen, until=When.ENCOUNTER, once=True)


@power(
    "i936p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i936p1"), "you hit with the weapon"),
)
def i936p1(c: Cast) -> None:
    c.immobilized(until=When.SAVE_ENDS)
    if "fey" in c.kinds_of():
        c.damage("1d10")


@power(
    "i951x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i951x1(c: Cast) -> None:
    """`c.forces` is handed `how`, so the card's two kinds of shove are
    lengthened and a slide -- which this weapon does not grant -- is
    not."""
    c.forces(
        1, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("how") in (Forced.PUSH, Forced.PULL),
    )


@power(
    "i951p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you would pull or push a target with this weapon",
    on=Trigger(
        ForcedMove, _my_shove, "you would push or pull a target",
        window=Window.BEFORE,
    ),
)
def i951p1(c: Cast) -> None:
    """Declared in the interrupt window: `ForcedMove` is a `Decision`, so
    the printed shove can be refused and replaced, and by the reaction
    window the target has already gone."""
    ev = c.trigger
    foe = getattr(ev, "target", None)
    if foe is None:
        return
    squares = getattr(ev, "squares", 0)
    c.cancel()
    c.slide(squares, on=foe)


@power(
    "i997x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i997x1(c: Cast) -> None:
    """`durations` sums a `"save"` modifier on whoever is rolling, so this
    is an ordinary penalty, and `once=True` spends it on the first throw --
    which is the printed clause. `EffectApplied` is the event rather than
    `ConditionApplied`, because an effect that carries nothing but ongoing
    damage is still one a save can end."""

    def landed(ev: EffectApplied) -> None:
        if ev.source == c.me and ev.save_ends and ev.target != c.me:
            c.penalty("save", 2, on=ev.target, until=When.ENCOUNTER, once=True)

    c.watch(EffectApplied, landed, until=When.ENCOUNTER)


# -- level 9 ----------------------------------------------------------------


@power(
    "i1065x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1065x1(c: Cast) -> None:
    """`c.resist`'s gate is handed the damage context, which carries
    `source` -- so "damage dealt by demons" is a real gate rather than a
    flat resistance to everything."""
    c.resist(c.enhancement, on=c.me, when=_dealt_by(c, "demon"))


@power(
    "i1065p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you attack a demon with this weapon",
    on=Trigger(
        AttackDeclared, both(by_this("i1065p1"), _struck_kind("demon")), "you attack a demon",
        window=Window.BEFORE,
    ),
)
def i1065p1(c: Cast) -> None:
    """Declared in the `BEFORE` window so the modifier is in place for the
    roll it was used on, and `once=True` spends it there.

    "Ignore any resist value the demon has" is the wielder's, gated on
    what is being hit rather than spent on one blow -- a damage rider
    cannot be spent by the attack roll the way the attack bonus is, and
    the hold runs out at the end of the turn either way."""
    c.bonus("attack", 5, kind="power", on=c.me, until=When.EOT, once=True,
            when=with_this(c))
    c.ignore_resistance(
        None, on=c.me, until=When.EOT, when=with_this(c, _against(c, "demon"))
    )


@power(
    "i1069p1",
    level=9,
    cls=ITEM,
    usage=AT_WILL,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit a demon with this weapon",
    on=Trigger(Hit, _struck_kind("demon"), "you hit a demon", at_once=True),
)
def i1069p1(c: Cast) -> None:
    """"Does not benefit from variable resistance" is the resistance going
    away for everybody, and `c.resist` does remove: a **negative** amount
    is arithmetic rather than a highest-wins hold, and the duration puts
    back exactly what this call moved. `c.resistances` reads the standing
    number so the delta is exact.

    Which of a demon's resistances is the *variable* one is not recorded
    anywhere, so all of them go. That over-applies only for a demon
    carrying a fixed resistance beside the variable one."""
    foe = getattr(c.trigger, "target", None) or c.target
    if foe is None:
        return
    for dtype, amount in c.resistances(on=foe).items():
        c.resist(-amount, dtype, on=foe, until=When.SONT)


@power(
    "i1069p2",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1069p2(c: Cast) -> None:
    c.bonus(
        "attack", 5, kind="power", on=c.me, until=When.EONT, once=True,
        when=with_this(c, _against(c, "demon")),
    )


@power(
    "i1123x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1123x1(c: Cast) -> None:
    """Resistance to one named row: the damage context carries `power`, so
    the gate is the ref itself."""
    c.resist(10, on=c.me, when=lambda ctx: ctx.get("power") == "m43a4")


@power(
    "i1123p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1123p1(c: Cast) -> None:
    """The attack bonus is spent by the roll it is printed for; the
    resistance clause is gated on the target being a dragon instead and
    runs out with the turn, because a damage rider has no roll to spend
    it."""
    c.bonus(
        "attack", 5, kind="power", on=c.me, until=When.EOT, once=True,
        when=with_this(c, _against(c, "dragon")),
    )
    c.ignore_resistance(
        None, on=c.me, until=When.EOT, when=with_this(c, _against(c, "dragon"))
    )


@power(
    "i1185p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(2),
    target=EACH_ENEMY,
    attack=Attack(STR, vs=REF),
)
def i1185p1(c: Cast) -> None:
    """1[W] and no ability modifier, as printed: the weapon's dice are the
    whole damage line."""
    if c.strike(plus=c.enhancement):
        c.damage(c.w())
        if "elemental" in c.kinds_of():
            c.blinded(until=When.SAVE_ENDS)


@power(
    "i1275x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1275x1(c: Cast) -> None:
    """"Cannot teleport" is `c.forbid(keyword=Keyword.TELEPORTATION)` -- the
    verb's own docstring names this sentence, and the half it wants is
    `keyword=`, which bars the rows that *have* the keyword. `lacking=` is
    the opposite reading and belongs to the form powers.

    A trait with a `c.watch`, like the rest of this file's hit riders: the
    property is standing, and only the hit it sees names the creature.

    One hold per creature, refreshed rather than stacked -- and **the
    reason has changed**. It was that `Powers.forbidden_keywords` was a set
    with no count, so a second hold expiring would lift a bar the later hit
    was still owed. It counts now (#526), so stacking would be safe. The
    refresh stays because it is what the card means: each hit's bar runs to
    the end of *that* hit's turn, and a later hit moves the clock rather
    than adding a second one behind it."""

    def struck(ev: Hit) -> None:
        if not by_this("i1275x1")(c.world, c.me, ev):
            return
        for eff in list(c.world.effects.of(ev.target)):
            if eff.source == c.me and eff.label.startswith(f"{c.ref} forbids"):
                c.world.effects.end(eff, "a later hit replaces it")
        c.forbid(keyword=Keyword.TELEPORTATION, on=ev.target, until=When.EONT)

    c.watch(Hit, struck, until=When.ENCOUNTER)


@power(
    "i1419p1",
    level=9,
    cls=ITEM,
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSYCHIC],
)
def i1419p1(c: Cast) -> None:
    """The way back is `c.endable`: "another free action returns the damage
    to normal" is `Effect.drop_cost`, and `actions.legal` offers the drop
    to whoever holds the effect -- which for `c.deals` is the wielder.

    The conversion itself is whole: `c.deals` overrides the type a power
    printed, which is the card's **all** damage."""
    c.endable(c.deals(DamageType.PSYCHIC, on=c.me), FREE)


@power(
    "i1419p2",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.TELEPORTATION],
    trigger="you hit with this weapon",
    on=Trigger(Hit, by_this("i1419p2"), "you hit with this weapon"),
)
def i1419p2(c: Cast) -> None:
    """Out of sight, unable to act and untargetable is `Condition.REMOVED`
    in one word, and the save puts the creature back where it stood."""
    c.condition(Condition.REMOVED, until=When.SAVE_ENDS)


@power(
    "i1616x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1616x1(c: Cast) -> None:
    """Lengthens **every** teleport the wielder makes, by the enhancement.

    **"Any teleport you make" is `c.extend_every`, and the old note was
    stale.** It said `c.extend_move` keys on one row's ref so a blanket line
    has nothing to aim at -- true of that verb, and `c.extend_every` is the
    other one: `Cast.teleport` reads `_extra_every(mover, "teleport")`
    unconditionally, so the row needs no cooperation from the teleporting
    power at all. The verb knows the kind because the row called
    `c.teleport`; the row never has to say. #551's recorded verdict, which
    had been sitting unapplied.

    The old note's last line -- *"`c.teleport` reads no modifier of its own,
    where a reach and a range both do through `dsl._stretched`"* -- was true
    when written and is the exact sentence that stopped being true.

    **The distance is the enhancement bonus, read not written.**
    `c.enhancement` is the wielded item's own, which is what "equal to the
    dagger's enhancement bonus" means and is why this row has no number in
    it: the `+2` and the `+3` versions are one row.

    The ritual half is out of the fight either way -- a travel ritual and a
    skill bonus to performing it, neither of which has a combat moment."""
    c.extend_every("teleport", c.enhancement)


@power(
    "i1616p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
)
def i1616p1(c: Cast) -> None:
    c.teleport(5)


@power(
    "i1676x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1676x1(c: Cast) -> None:
    c.ignores_long_range(on=c.me, until=When.ENCOUNTER)


@power(
    "i1676p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you miss every target with an attack using this crossbow",
    on=Trigger(PowerResolved, _all_missed, "you missed with every shot"),
)
def i1676p1(c: Cast) -> None:
    """`c.restore_use` is the "you don't expend the use" half.

    **Re-pointed: the old symbol named a verb this row could not have
    called.** `c.no_miss_effect()` reads as a `Cast` door, and by the time
    this free action is taken -- `PowerResolved`, which is where "missed
    **every** target" is first knowable -- the missed power's Miss lines
    have already been applied. A verb arriving under that name would have
    turned the marker green and left the row exactly as unwritable, which
    is the one thing a marker must not do.

    What is missing is the ability to reach back into a use that has
    finished resolving and take its **miss half** off. This row wants the
    narrowest thing of the four that shared `resolve.replay()`: not a
    re-roll, but the miss half of a resolved use *un-applied*.

    **Re-aimed again, and this time by triaging the four rather than the
    name.** `#1314` asked whether its four rows were one gap and they are
    **two**. The other three -- `i1675p1`, `p10354`, `f2448` -- reroll and
    need the **new** outcome applied, so a miss that becomes a hit deals
    the hit's damage; an undo *and* a redo. This row rerolls nothing and
    wants only the undo, and its first clause is already written. So it is
    one verb from done where they are a mechanism, and under a shared
    symbol neither could ever go green honestly. `#1332` is this half,
    `#1314` keeps the other three.

    `c.no_miss_damage` is the near miss and is the other side of the card:
    it is laid on a victim before the blow, where this is the attacker
    afterwards."""
    ref = getattr(c.trigger, "power", "")
    if not ref:
        return
    c.restore_use(ref, on=c.me)
    # **"The power also has no effect on a miss, even if it normally
    # does."** `resolve.retract_miss` walks back to that use's own
    # `PowerUsed` and reverses the effects and the damage it announced.
    #
    # Affordable because of the trigger rather than in spite of it: the
    # card fires only when EVERY target was missed, so there is no hit
    # half to preserve and nothing has to be recorded on every attack in
    # the game -- `#1332` raised both of those as decisions and the
    # printed trigger answers them. #1525.
    retract_miss(c.world, c.me, ref)


@power(
    "i1702p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE, Keyword.THUNDER],
    trigger="you deal damage using this weapon",
    on=Trigger(Hit, by_this("i1702p1"), "you hit with this weapon", at_once=True),
)
def i1702p1(c: Cast) -> None:
    """Declared on the `Hit` rather than on `DamageRolled`: the body of the
    attack rolls its damage after the hit is announced, so a one-shot
    modifier laid here is read by the roll it is meant for.

    The retype is the same one-shot, written on the roll itself --
    `DamageRolled.dtypes` is the blow being two types at once rather than
    one instead of another, which is what "to fire and thunder" means.
    "You **can**" is a real choice, so it is offered.
    """
    me = c.me
    c.bonus(
        "damage", 2 * c.enhancement, kind="item", on=me, until=When.EOT, once=True
    )
    if not c.may("make the damage fire and thunder", who=me):
        return
    spent: list[bool] = []

    def recolour(ev: DamageRolled) -> None:
        if ev.source != me or spent:
            return
        ev.dtypes = (DamageType.FIRE, DamageType.THUNDER)
        spent.append(True)

    c.watch(
        DamageRolled, recolour, until=When.EOT, on=me,
        window=Window.BEFORE, label=c.ref,
    )


@power(
    "i1761x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1761x1(c: Cast) -> None:
    """A character's race *is* askable: `chargen.Character.choices` writes
    `race:<ref>` into `Build.choices` beside the build's own name, so
    `c.build` reads it. `c.kinds_of` was the wrong door, not a missing one.

    The race is named by ref and found by ref: `chargen.RACES` has exactly
    one line whose racial power is the p1452 this card names.

    Two item bonuses do not add and the larger wins, so the raised number
    is laid as a 2 rather than as a second 1."""
    if not c.build("race:r5"):
        return
    c.bonus("damage", 1, kind="item", on=c.me, until=When.ENCOUNTER, when=with_this(c))

    def racial(ev: PowerUsed) -> None:
        if ev.actor == c.me and ev.power == "p1452":
            c.bonus("damage", 2, kind="item", on=c.me, until=When.ENCOUNTER,
                    when=with_this(c))

    c.watch(PowerUsed, racial, until=When.ENCOUNTER)


@power(
    "i1761p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make a damage roll and dislike the result",
    on=Trigger(DamageRolled, by_me, "you roll damage"),
)
def i1761p1(c: Cast) -> None:
    """Rerolls the weapon dice of a roll already made, and keeps the second.

    `c.reroll_faces` is the reactive door and `p16373` is the precedent:
    the live `Roll` rides on `DamageRolled` as a plain attribute, so a
    no-action daily spent *because* the number was disliked can answer it.
    `c.reroll_damage` -- roll the whole expression twice, keep the higher --
    is a different and strictly better card and was what this row did.

    **The marker's premise was false and that is why this is written now.**
    It said `roll.dice` "cannot say which of them were the `[W]` dice,
    which were the critical rider's, and which came from a `dice=` bonus".
    Measured instead of believed:

        c.w(1) = '1d12'   ->   roll.expr='1d12' dice=[11] bonus=0, amount 16

    The bonus and the enhancement are **not** in `roll.dice`; they are flat
    terms the reprice closure holds. And the only way a non-weapon die
    could get in is a row concatenating one into the expression it hands
    `c.damage`: **0 rows in the tree do that**, against **1,655** that pass
    a bare `c.w(...)`. So `roll.dice` already *is* the `[W]` dice, and a
    reroll confined to it is confined to them.

    So no field was needed, which also means no replay re-record: the
    emit site's own note is explicit that a *field* on `DamageRolled` would
    reach the page and move all 290 of its lines across seven fixtures,
    and that is exactly why `#703` made `roll` an attribute.

    **What is still short.** The card also rerolls the critical dice. On a
    critical `_roll_damage_dice` returns `None` -- every face is maximised,
    so no die was rolled and there is no second result -- and the critical
    rider's own "+1d6 per plus" is rolled inside the modifier pass, never
    reaching the event. `c.reroll_faces` returns 0 and changes nothing
    there, by its own docstring.

    **Re-pointed off `events.DamageRolled.crit_rider_dice`, which was the
    wrong surface twice over and could never have gone green.** A field is
    the one thing that emit site refuses -- the paragraph above quotes its
    note, so this row was naming the thing that refuses it -- and under
    `blocked._one` the symbol is a class attribute, which a plain attribute
    is not, so only a field could have flipped it.

    And there is nothing to put on the event anyway. `i2299x1` measured
    this for the same clause: the rider is a `Mod` on `crit_damage`,
    `equipment._crit_rider`'s `roll()` closure sums per plus and hands back
    an `int`, and `Mod.amount()` is `value + roll()` -- so the faces are
    destroyed inside the closure, before `resolve.deal_damage` adds the
    number and long before anything is announced. `Mods.split` returns
    `dict[types, int]` for the same reason.

    **It no longer shares `i2299x1`'s symbol, and the reason is the one
    thing the two cards do not have in common.** That row is now written:
    `c.reroll_ones(crit_dice=True)` lays a hold that
    `equipment._crit_rider` reads, and the rider keeps its faces instead
    of summing them away. So the dice are reachable after all, and the
    paragraph above is out of date about *where* they go.

    What that does not do is serve **this** card. The hold is read at the
    moment the rider rolls, and it rerolls unconditionally; this is a
    **daily**, spent at the holder's choice *after* seeing a result it
    dislikes. A standing hold would reroll a crit die in every fight and
    spend nothing, which is a strictly better card than the printed one,
    and the daily would never be consumed.

    So the gap here is the **reactive** door, not the dice:
    `c.reroll_faces` is what this row already calls for its `[W]` half,
    and the crit rider's faces do not reach it -- they live inside a
    `Mod.roll()` closure that runs during the modifier pass, with nothing
    announced and nothing to rewrite afterwards. `c.reroll_faces
    (crit_dice=)` is that one gap, named for the verb this row actually
    uses rather than for a hold that cannot be spent.

    `i2299x1`'s note has the rest of the measurement, including why a
    `when=` gate on the crit is unreachable by construction.

    **The crit half is written now, and the measurement that was missing
    is why.** The note above is exact that the rider's faces never reach
    `DamageRolled` -- `_roll_damage_dice` returns `None` on a critical and
    the "+1d6 per plus" is summed inside a `Mod.roll()` closure. What it
    did not say is that the closure is **not speculative**: its own
    docstring records that `Mod.roll` is called once per read, which is
    once per critical hit. So the faces can be kept for the blow, which
    `components.CritFaces` does, and a reactive reroll can reach them.

    **And the arithmetic needed one fact before it could be right.** The
    rider's sum is inside `resolve`'s `whole`, and `_priced` halves that
    with everything else -- so adding the difference to `ev.amount` is
    wrong whenever the blow is halved, and `ev.amount` is then `got // 2`
    and not invertible. `ev.recrit` carries the pre-halving total and
    applies the halving itself. Checked in `deal_damage` rather than
    assumed: `extra = whole - reprice(roll.total)` is where the rider
    already sits.

    So one call per half of the printed sentence, and neither is a
    standing hold: both are spent by this daily at the holder's choice,
    after the number they dislike.

    `pick=EVERY_DIE` is "as many as you like", and `_rolled_pick`'s floor
    means a die already at its break-even is left alone rather than thrown
    away. #835."""
    c.reroll_faces(pick=EVERY_DIE)
    c.reroll_faces(pick=EVERY_DIE, crit_dice=True)


@power(
    "i1880x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1880x1(c: Cast) -> None:
    """**Written: silver is a weapon property.** The marker said
    `compendium.silvered`, and the page prints "this weapon is silvered"
    in full -- what was missing was anywhere to put it.
    `c.gains_property` writes onto the per-character `Gear.weapons` copy,
    which `_high_crit` and `_weapon_is` already read, and fifteen monster
    traits read through `regeneration(unless_struck_by=)`.

    `c.my_weapon()` is the read for "this weapon" that the other item
    property rows in this tree use. The defence bonus gates on the attack
    context's `attacker`."""
    own = c.my_weapon()
    if own is not None:
        c.gains_property("silvered", ref=own.ref, on=c.me)
    for d in _DEFENCES:
        c.bonus(
            d, 1, kind="item", on=c.me, until=When.ENCOUNTER,
            when=_swung_by(c, "shapechanger"),
        )


@power(
    "i1880p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with a melee attack using this weapon",
    on=Trigger(Hit, both(by_this("i1880p1"), by_melee), "you hit with a melee attack"),
)
def i1880p1(c: Cast) -> None:
    """Dazed **and** barred from polymorph powers, on the one save the card
    prints for both.

    The note here said "`c.forbid` takes one ref away and the card takes a
    keyword away, so the polymorph half is dropped". `c.forbid(keyword=)`
    takes the keyword away now, which is the whole of it."""
    c.dazed(until=When.SAVE_ENDS)
    c.forbid(keyword=Keyword.POLYMORPH, until=When.SAVE_ENDS)


@power(
    "i2459x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2459x1(c: Cast) -> None:
    """+1 to every defence, but only against an attacker wearing a shape.

    `shaped` rather than `in_form`: the card names no shape, it asks whether
    the attacker is in its own one or not. A creature that has never changed
    shape answers no, which is the right way round here -- a bonus must not
    pay against everything merely because nothing was recorded.

    The attacker is read off the attack's context, not off the board, so the
    answer is taken at the moment the attack lands rather than when the
    bonus was laid.
    """
    for d in _DEFENCES:
        c.bonus(d, 1, on=c.me, until=When.ENCOUNTER,
                when=lambda ctx: shaped(c.world, ctx.get("attacker", -1)))
@power(
    "i2459p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2459p1"), "you hit with the weapon"),
)
def i2459p1(c: Cast) -> None:
    """"Reverts to its natural form **and** cannot use powers that have the
    polymorph keyword (save ends)."

    **Both halves are written.** The first waited on ending a form from
    *outside* it -- `c.form` is laid by the creature changing shape and
    there was no verb for a third party stripping one. `c.end_forms(on=)`
    is that verb. #1456.

    **The near miss, read so the next pass does not have to.**
    `c.end_effect` does take `on=` and does pick out of another creature's
    standing effects, so the shape of the call exists; what it cannot do is
    find *the form* among them. Its three narrowings are `save_ends`,
    `carrying=` a condition, and `against=` a fragment of the label -- and
    `c.form` labels the hold `label or self.ref`, the ref of whichever row
    changed shape, so there is no fragment this card could pass. The one
    thing that is askable is the shape **word**: `c.form(name=)` writes it
    into `Shapes.live` and `query.in_form` reads it back, but a word is not
    a hold, and `in_form` answers True for a creature that has recorded
    nothing at all -- deliberately, by its own note -- so it cannot even
    say whether there is a form to end. Hence a verb and not a parameter.

    The two halves are not redundant. Barring the keyword stops it shifting
    *again*; it does not undo the shape it is already wearing."""
    # **The revert first, then the refusal.** Both halves are one printed
    # sentence -- *"reverts to its natural form **and** cannot use powers
    # that have the polymorph keyword (save ends)"* -- and in this order,
    # because a creature that may not use a polymorph power must not be
    # left standing in a shape it can no longer step out of by the printed
    # minor action.
    c.end_forms(on=c.target)
    c.forbid(keyword=Keyword.POLYMORPH, until=When.SAVE_ENDS)


@power(
    "i2498x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i2498x1(c: Cast) -> None:
    """Hands and ammunition are both outside what the engine counts: a
    weapon is wielded or it is not, and nothing is ever reloaded. Inert by
    choice rather than unfinished."""
    c.note("i2498x1: fired by mental command, with no hands and no ammunition")


@power(
    "i2498p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(DEX, vs=AC),
)
def i2498p1(c: Cast) -> None:
    """Declared as a ranged attack with the weapon's own dice rather than
    routed through `c.basic(ranged=True)`, which looks for a ranged weapon
    in the wielder's hands: the crossbow is this item, and the base weapon
    the character is carrying may be anything."""
    if c.strike():
        c.damage(c.w(), c.dex_mod)


@power(
    "i2516x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2516x1(c: Cast) -> None:
    """Skill modifiers are read under `skill:<name>`. The deafening is a
    rider of the row's own rather than the `crit_damage` column, which
    carries numbers and not conditions."""
    c.bonus(
        "skill:diplomacy", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER
    )

    def on_crit(ev: Hit) -> None:
        if ev.attacker == c.me and ev.critical:
            c.condition(Condition.DEAFENED, until=When.EONT, on=ev.target)

    c.watch(Hit, on_crit, until=When.ENCOUNTER)


@power(
    "i2516p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.THUNDER],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2516p1"), "you hit with the weapon", at_once=True),
)
def i2516p1(c: Cast) -> None:
    """A separate packet of thunder damage, so it carries its own type --
    unlike a bonus riding on somebody else's roll."""
    c.damage("1d6", dtype=DamageType.THUNDER)
    c.dazed(until=When.EONT)


@power(
    "i2531x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2531x1(c: Cast) -> None:
    """A fly speed is halved by granting the mode again at half what it
    was: `Movement.modes` is where it lives and nothing reduces one. The
    critical dice are rolled with `c.flat` -- `c.damage` maxes its dice on
    a critical, which would hand out 24 every time."""

    def struck(ev: Hit) -> None:
        if not by_this("i2531x1")(c.world, c.me, ev):
            return
        mv = c.world.get(ev.target, Movement)
        fly = mv.modes.get("fly", 0) if mv is not None else 0
        if fly <= 0:
            return
        c.mode("fly", fly // 2, on=ev.target, until=When.EONT)
        if ev.critical:
            c.flat(c.roll("2d12"), on=ev.target)

    c.watch(Hit, struck, until=When.ENCOUNTER)


@power(
    "i2531p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an airborne target using this weapon",
    on=Trigger(Hit, by_this("i2531p1"), "you hit with this weapon", creature=True),
)
def i2531p1(c: Cast) -> None:
    """`safe=True` is "takes no damage from the fall"; the card keeps the
    prone, so it is laid back on by hand."""
    foe = c.target
    if foe is None or c.height(on=foe) <= 0:
        return
    c.fall(10, on=foe, safe=True)
    c.prone(on=foe)


@power(
    "i2552x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2552x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i2552p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.CHARM],
    trigger="you hit an enemy with a charm power using this weapon",
    on=Trigger(
        Hit,
        both(by_this("i2552p1"), by_keyword(Keyword.CHARM), _by_class("bard")),
        "you hit with a bard charm power",
        creature=True,
    ),
)
def i2552p1(c: Cast) -> None:
    """Two failed saves, each worse than the last, is `escalate` twice: the
    second hold carries the callback again so the third can be reached.

    "A bard charm power" is not a gap: `Hit` carries `power` and a row's
    class is a header field, so the predicate asks `get(ev.power).cls`."""
    foe = c.target
    if foe is None:
        return

    def worse(_eff: Effect) -> None:
        if c.is_(Condition.IMMOBILIZED, on=foe):
            c.unconscious(on=foe, until=When.SAVE_ENDS)
        else:
            c.condition(
                Condition.IMMOBILIZED, until=When.SAVE_ENDS, on=foe, escalate=worse
            )

    c.condition(Condition.SLOWED, until=When.SAVE_ENDS, on=foe, escalate=worse)


@power(
    "i2872p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i2872p1(c: Cast) -> None:
    """The attack's whole payout is an answer to a yes-or-no question,
    which is knowledge and not a combat effect. Deliberately inert."""
    c.note("i2872p1: a hit answers one yes-or-no question the target knows")


@power(
    "i2964x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2964x1(c: Cast) -> None:
    """The retype is whole, and the heal reads the critical rider itself.

    `crit_damage` is an ordinary `Mods` key -- `resolve.deal_damage` sums it
    inside the critical branch with `_split_mods` -- and the rider this
    item's column laid is one `Mod` in that list, found by its own label.
    `Mod.amount()` rolls it, which is how the engine reads it too.

    **It is a second sample of the same dice rather than the share the blow
    dealt.** Nothing announces that share: every part of a crit is folded
    into one number before `DamageApplied`, so the dealt figure exists only
    inside `deal_damage`'s locals. Same dice and same ladder, and the
    difference cannot be seen from the board.

    By label rather than through `c.total("crit_damage")`, because that one
    adds every crit rider the character is carrying and the card says "this
    weapon's".
    """
    c.deals(DamageType.NECROTIC, on=c.me)

    def paid_out(ev: Hit) -> None:
        if ev.attacker != c.me or not ev.critical:
            return
        mods = c.world.get(c.me, Mods)
        if mods is None:
            return
        rider = sum(
            m.amount()
            for m in mods.items
            if m.what == "crit_damage" and m.label.endswith(":i2964")
        )
        if rider:
            c.heal(rider, on=c.me)

    c.watch(Hit, paid_out, until=When.ENCOUNTER, on=c.me, label=c.ref)


@power(
    "i2964p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.HEALING, Keyword.NECROTIC],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2964p1"), "you hit with the weapon", at_once=True),
)
def i2964p1(c: Cast) -> None:
    """The die is rolled once and spent twice, because "an equal amount" is
    the same number and not a second roll."""
    n = c.roll("1d8")
    c.flat(n, dtype=DamageType.NECROTIC)
    c.heal(n, on=c.me)


@power(
    "i3091x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    narrative=("skill:perception",),
)
def i3091x1(c: Cast) -> None:
    """The +2 is a real modifier with a reader and is exact.

    **The page settles the second clause, and it is narrative.** Two
    re-pointings guessed at where *"the Perception penalty while
    sleeping"* lives -- first that nothing records sleeping, then that a
    condition ought to charge a skill and none does. Both were reasoning
    from the engine. The printed rule is in neither place, PHB p264:

      > *"If your entire group sleeps at the same time without setting a
      > watch, the DM uses your individual passive Perception scores,
      > counting the -5 penalty for being asleep, to determine whether
      > you hear approaching danger and wake up."*

    So it is a **-5 to passive Perception during a rest**, and the
    sentence it appears in is about hearing danger and waking up. There is
    no combat moment: nothing in a fight makes a sleeping creature's
    passive Perception check, and the penalty is a number the DM applies
    while narrating a watch. That is what `narrative=` is for.

    **The condition half of the old note was wrong in the useful
    direction, and it is filed rather than dropped.** `Rules` really
    carries nothing that touches a skill -- but two printed conditions
    charge one. BLINDED and DEAFENED each print *"you take a -10 penalty
    to Perception checks"*, `Condition.BLINDED` carries no such term and
    `Condition.DEAFENED` is a bare `Rules()`, and 62 and 70 content sites
    apply them. That is a real engine gap over 132 sites and it is **not**
    this row's: no marked row waits on it, and this clause would still be
    narrative after it landed. #1440."""
    c.bonus("skill:perception", 2, on=c.me, until=When.ENCOUNTER)


@power(
    "i3091p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=CloseBurst(5),
    target=SELF,
)
def i3091p1(c: Cast) -> None:
    """Being surprised is a condition, so ending it is `c.cure`. Written as
    a self row with the allies gathered in the body: aimed at each ally it
    would do nothing at all for a wielder standing alone, which is the one
    creature the card names first."""
    c.cure(Condition.SURPRISED, on=c.me)
    for ally in c.within(5, side="team"):
        c.cure(Condition.SURPRISED, on=ally)


@power(
    "i3148p1",
    level=9,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3148p1(c: Cast) -> None:
    """Until the end of the turn, attacks with this weapon against AC may be
    made against Reflex instead.

    `from_=AC` is the printed narrowing -- the card moves attacks that
    declared AC and says nothing about the rest. `When.EOT` is the printed
    duration. #509.
    """
    c.attacks_defence(REF, from_=AC, on=c.me, until=When.EOT)


@power(
    "i3149x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3149x1(c: Cast) -> None:
    """"The DM chooses" is `c.choose`, which is the world's decider and is
    exactly who that is. The second sentence is the wielder walking
    through a dragon's resistances, with no number printed and so no
    cap."""
    c.ignore_resistance(
        None, on=c.me, until=When.ENCOUNTER, when=_against(c, "dragon")
    )
    pick = c.choose(
        [
            DamageType.ACID,
            DamageType.COLD,
            DamageType.FIRE,
            DamageType.LIGHTNING,
            DamageType.POISON,
        ],
        "which damage type this weapon turns aside",
    )
    if pick is not None:
        c.resist(5, pick, on=c.me)


@power(
    "i3149p1",
    level=9,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3149p1(c: Cast) -> None:
    """The prone rides on the same attack, so it is a watch armed for the
    turn rather than a second line in this body -- the attack has not
    happened yet when the minor action is spent."""
    c.bonus(
        "damage", 3, kind="power", on=c.me, until=When.EOT, once=True,
        when=with_this(c, _against(c, "dragon")),
    )

    def down(ev: Hit) -> None:
        if (
            by_this("i3149p1")(c.world, c.me, ev)
            and "dragon" in c.kinds_of(on=ev.target)
            and c.may("knock the dragon prone")
        ):
            c.prone(on=ev.target)

    c.watch(Hit, down, until=When.EOT, once=True, waits=True)


@power(
    "i3429x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3429x1(c: Cast) -> None:
    """Half the enhancement, so a +2 weapon slides 1 and a +1 weapon slides
    nobody -- the row arms nothing rather than rounding up."""
    squares = c.enhancement // 2
    if squares < 1:
        return
    flag = _once_a_turn(c)

    def zap(ev: Hit) -> None:
        if not by_this("i3429x1")(c.world, c.me, ev) or flag["spent"]:
            return
        p = get(ev.power)
        if p is None or not ({Keyword.LIGHTNING, Keyword.THUNDER} & set(p.keywords)):
            return
        near = [w for w in c.within(1) if w != c.me]
        if not near:
            return
        flag["spent"] = True
        who = c.choose(near, "who the weapon shoves")
        if who is not None:
            c.slide(squares, on=who)

    c.watch(Hit, zap, until=When.ENCOUNTER, waits=True)


@power(
    "i3429p1",
    level=9,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use your second wind on your turn",
    on=Trigger(SecondWind, _my_second_wind, "you use your second wind"),
)
def i3429p1(c: Cast) -> None:
    """The defence bonus is gated on `opportunity`, which the attack
    context carries. It is held to the end of the turn rather than only
    for the flight: nothing brackets a move, and the printed line is about
    the attacks this one provokes."""
    far = c.speed_of()
    c.mode("fly", far, on=c.me, until=When.EOT)
    for d in _DEFENCES:
        c.bonus(
            d, c.enhancement, kind="power", on=c.me, until=When.EOT,
            when=_opportunity,
        )
    c.move(far, at="fly")


@power(
    "i3450p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.RADIANT],
    trigger="you hit a creature with a melee attack using this weapon",
    on=Trigger(Hit, both(by_this("i3450p1"), by_melee), "you hit with a melee attack",
               creature=True),
)
def i3450p1(c: Cast) -> None:
    c.damage("1d6", dtype=DamageType.RADIANT)
    c.blinded(until=When.EONT)


@power(
    "i3485x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3485x1(c: Cast) -> None:
    """The ammunition clause has nothing to read it. The malfunction does:
    a natural 1 is on `AttackRolled`, the only event carrying the die
    rather than its verdict."""
    hurt = 2 * get(c.ref).level

    def fumble(ev: AttackRolled) -> None:
        if ev.attacker == c.me and ev.natural == 1:
            c.flat(hurt, dtype=DamageType.NECROTIC, on=c.me)
            c.dazed(on=c.me, until=When.SAVE_ENDS)

    c.watch(AttackRolled, fumble, until=When.ENCOUNTER)


@power(
    "i3485p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
)
def i3485p1(c: Cast) -> None:
    if c.attack(get(c.ref).level + 3, REF).hit:
        c.damage("2d8", dtype=DamageType.NECROTIC)
        c.stunned(until=When.EONT)


@power(
    "i3485p2",
    level=9,
    cls=ITEM,
    usage=AT_WILL,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[Keyword.FIRE],
)
def i3485p2(c: Cast) -> None:
    if c.attack(get(c.ref).level + 3, REF).hit:
        c.damage("2d8", dtype=DamageType.FIRE)


@power(
    "i690x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i690x1(c: Cast) -> None:
    """"Miss all targets" is a fact about the whole use, and `PowerResolved`
    is the only event that carries every roll one made -- a `Miss` knows
    about one creature."""

    def whiffed(ev: PowerResolved) -> None:
        if not _all_missed(c.world, c.me, ev) or not _is_it(
                c.world, c.me, c._my_item, ev.rolls[0].weapon,
                _implement_for(c.world, c.me, ev.power)):
            return
        c.flat(5, on=c.me)
        c.bonus("damage", 0, dice="2d6", on=c.me, until=When.EONT, once=True)

    c.watch(PowerResolved, whiffed, until=When.ENCOUNTER)


@power(
    "i968x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i968x1(c: Cast) -> None:
    """The line goes on the character's own copy of the weapon.

    `Gear.weapons` holds per-character `replace(w)` copies, so writing
    `Weapon.thrown` and the property onto the one this item is laid on
    needs no reader of its own: `Gear.thrown` is what `dsl.area_of` asks
    how far a thrown weapon flies, and `Pick.BY_WEAPON` reads "heavy
    thrown" to roll Strength rather than Dexterity. Same write as
    `c.weapon_dice` makes, on the same object.

    **Written inline here, and that was the bug worth fixing.** The loop
    this replaces mutated `properties` in place, which skips the `replace`
    that re-runs `Weapon.__post_init__`, and announced nothing -- so the row
    was invisible to every reader of `WeaponChanged`. `weapon.item ==
    "i968"` is what `mine=` on both verbs now says, and this row is where it
    was first spelled by hand. #843.

    `c.as_ranged` was the wrong half and is why this looked blocked: it is
    one attack's worth of reach, spent on the next swing, where this is a
    standing line on the weapon.
    """
    c.gains_property("heavy thrown", mine=True)
    c.weapon_range(thrown=(5, 10), mine=True)


@power(
    "i968p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with a ranged weapon attack using this weapon",
    on=Trigger(Hit, both(by_this("i968p1"), by_ranged), "you hit with a ranged attack"),
)
def i968p1(c: Cast) -> None:
    foe = c.target
    if foe is None:
        return
    c.prone(on=foe)
    for other in c.within(1, of=foe):
        if other != foe:
            c.prone(on=other)


@power(
    "i991x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i991x1(c: Cast) -> None:
    """*"Half the damage dealt with this weapon is radiant damage. You can
    use this weapon as a holy symbol."*

    **The split is written.** A blow carries one `DamageType`, or a set of
    types that are all of it at once, and neither is a split -- so the
    old note was right that this could not be said, and right that
    `c.deals` was not the near miss: an override recolours the **whole**
    blow, which here would be strictly stronger than the page.

    `c.deals(half=True)` is a split on the same hold: half the amount
    comes out radiant and the rest stays whatever it was, so the target
    shrugs off only the half it resists. `resolve.deal_damage` partitions
    after every modifier and after any halving, so it is half of what the
    blow actually comes to rather than half of the dice -- and an odd
    blow puts the extra point in the ORIGINAL type, which is the
    conservative reading. #1522.

    `ref=` is not passed, because the card is about the **weapon** rather
    than one row: every blow dealt with it splits, which is what
    `c.deals`'s default scope already means.

    The holy-symbol half is `c.as_implement` and was already written."""
    c.deals(DamageType.RADIANT, half=True, on=c.me)
    c.as_implement(only=("divine", "vampire"), on=c.me)


@power(
    "i991p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
)
def i991p1(c: Cast) -> None:
    """The engine does group them. 115 rows carry
    `group="channel divinity"`, `dsl._group_spent` is what holds the
    allowance to one a fight, and `c.expended(group=)` exists for exactly
    this card -- its own docstring names it.

    So "an additional use" is handing one back. If one has already gone it
    is restored now; if none has, the next one is restored as it resolves,
    which is the same allowance and keeps the row from being a standard
    action that did nothing because the order was inconvenient.
    `PowerResolved` rather than `PowerUsed`, because the use is not spent
    until the row has run."""
    gone = c.expended(group="channel divinity")
    if gone:
        pick = c.choose(gone, "which channel divinity use comes back")
        if pick is not None:
            c.restore_use(pick)
        return
    done: list[bool] = []

    def again(ev: PowerResolved) -> None:
        p = get(ev.power)
        if done or ev.actor != c.me or p is None or p.group != "channel divinity":
            return
        done.append(True)
        c.restore_use(ev.power)

    c.watch(PowerResolved, again, until=When.ENCOUNTER)


# -- level 10 ---------------------------------------------------------------


@power(
    "i1051p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a melee weapon attack using this weapon",
    on=Trigger(Hit, both(by_this("i1051p1"), by_melee), "you hit with a melee attack",
               creature=True),
)
def i1051p1(c: Cast) -> None:
    """It *is* on the `Hit`. `resolve.attack` hangs `action_point` on the
    outcome from `resolve.spent_action_point`, as a plain attribute like
    `opportunity` -- so the gate is a `getattr` and not a gap. It is true
    for the whole of the turn the point was spent on, which that helper's
    docstring says outright: wider than the printed sentence by that
    turn's other attacks, and the four rows keyed off it accept the same
    reading.

    The penalty goes on the burn's own effect rather than on the creature,
    so it narrows to the save the card names instead of every save."""
    burn = c.ongoing(10)
    if burn is not None and getattr(c.trigger, "action_point", False):
        burn.save_mod -= 5


@power(
    "i1184x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1184x1(c: Cast) -> None:
    """**`DamageApplied.resisted` is the printed sentence.** It counts what
    resistance and immunity took off before anything reached hit points,
    which is both halves of "resistances or immunities reduce the damage".
    `absorbed` is temporary hit points and always was, so the old gate
    asked a different question; the pair of announcements this row used to
    difference is no longer needed.

    **"A sorcerer attack power" is askable.** `detail` is the ref of the
    row that rolled the blow, which `Cast.maximise` already reads back
    that way, so the class is a header field away. A miss's half damage
    carries `"<ref> (half)"` and answers no, which is right: the card is
    about a hit."""

    def blunted(ev: DamageApplied) -> None:
        if ev.source != c.me or ev.resisted <= 0:
            return
        p = get(ev.detail)
        if p is not None and p.cls == "sorcerer":
            c.temp_hp(5, on=c.me)

    c.watch(DamageApplied, blunted, until=When.ENCOUNTER)


@power(
    "i1184p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a sorcerer attack power using this dagger",
    on=Trigger(
        Hit, both(by_me, _by_class("sorcerer")), "you hit with a sorcerer power", at_once=True,
        creature=True,
    ),
)
def i1184p1(c: Cast) -> None:
    """`c.resist` does remove: a **negative** amount is arithmetic rather
    than a highest-wins hold, and `c.resistances` reads the standing
    number so the delta is exact and the duration puts it back. The choice
    is offered among the resistances the creature actually has, because
    naming a type it does not resist is a use of a daily for nothing.

    Immunity is the dropped half. `Defences.immune` is a separate set and
    nothing takes anything out of it -- `c.ignore_resistance(immunity=)`
    is the attacker's side of that sentence, not the target's.

    **The premise above is right and the symbol's NAME is wrong**, which
    `#1224` surfaced: `blocked.py` asked `hasattr` to decide whether a
    dataclass field existed, and a field only becomes a class attribute if
    it has a default -- so `Defences.immune` read as absent for the whole
    life of this marker. It is not absent. What is absent is a **door onto
    it**: no verb adds to or takes out of that set, where `c.resist` does
    exactly that for the dict beside it, writing it and registering an
    `undo` in `on_end`. So the accurate symbol is `c.resist(immunity=)` --
    the mirror of `c.ignore_resistance(immunity=)` on the target's side,
    in the function that already owns the subtractive write.

    **It was pinned by an instrument and is now re-pointed.**
    `drivers.resistance_taken_off_the_target` asserted the literal string
    `"Defences.immune"` in `p16259.unfinished`, and `p16259` prints this
    same sentence -- so renaming the symbol redded a rule in `scripts/`,
    and renaming it on this row alone would have minted a synonym for half
    of a two-row group. Referred up with the plant that proved it, and the
    main session moved both rows and the rule together; the rule reads the
    symbol off one constant now, so the next rename is one edit."""
    foe = getattr(c.trigger, "target", None) or c.target
    if foe is None:
        return
    # **The pool is resistances AND immunities, which is a second bug the
    # immunity half exposed.** The card says *"choose a damage type. The
    # triggering enemy loses resistance **or** immunity to that damage
    # type"* -- so a foe that is *immune* to fire and resists nothing was
    # not offerable at all, and the row returned early having done
    # nothing. `c.immunities` is the reader beside `c.resistances`. #1284.
    from combat_engine.engine.components import Defences as _Defences

    standing = c.resistances(on=foe)
    held = c.world.get(foe, _Defences)
    immune = sorted(held.immune, key=lambda t: t.value) if held else []
    pool = list(dict.fromkeys([*standing, *immune]))
    if not pool:
        return
    pick = c.choose(pool, "which resistance the dagger takes away")
    if pick is not None:
        if standing.get(pick, 0):
            c.resist(-standing[pick], pick, on=foe, until=When.ENCOUNTER)
        c.lose_immunity(pick, on=foe, until=When.ENCOUNTER)


@power(
    "i1340x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1340x1(c: Cast) -> None:
    """`cf:rogue-scoundrel-f4` is declared, and it pays out through
    `features.strikers.extra_damage`, which adds `c.total("<the feature's
    ref> damage")` on top of its dice. That modifier key exists precisely
    so a build feature can raise the number -- the helper's own docstring
    says closing over the dice alone left nothing for one to reach -- so
    an item that raises it says the printed sentence exactly, and says it
    only on the hit the feature actually pays out on.

    Untyped: the card prints no word before "add".

    "With this weapon" is not a gate, which is this file's standing
    reading -- the damage context carries no weapon and the character
    holds the item for as long as the property is armed.
    """
    c.bonus(
        "cf:rogue-scoundrel-f4 damage", c.cha_mod,
        on=c.me, until=When.ENCOUNTER, kind="untyped",
    )


@power(
    "i1494x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1494x1(c: Cast) -> None:
    """An aura of one square is "while adjacent to you", and `c.grants_in` hangs the
    bonus on whoever stands in it.

    **Narrowed to opportunity attacks**, which the card says and this did not: it
    gave +2 AC against everything, and an aura that blunts every attack on every
    adjacent ally is a much larger item than the printed one. `resolve`'s attack
    context has carried `opportunity` all along, so the gate is one key."""
    zone = c.aura(1, on=c.me, until=When.ENCOUNTER)
    c.grants_in(zone, AC, 2, side="ally", kind="untyped",
                when=lambda ctx: bool(ctx.get("opportunity")))


@power(
    "i1494p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with an opportunity attack using this weapon",
    on=Trigger(
        Hit, both(by_this("i1494p1"), by_opportunity), "you hit with an opportunity attack",
        creature=True,
    ),
    keywords=[Keyword.AUGMENTABLE],
)
def i1494p1(c: Cast) -> None:
    """The augment is read back off how many points were spent on this
    row, and it replaces the daze rather than adding to it."""
    if c.points_spent(c.ref) >= 4:
        c.stunned(until=When.EONT)
    else:
        c.dazed(until=When.EONT)


@power(
    "i1536x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,

)
def i1536x1(c: Cast) -> None:
    """The increase is written as an increase: `c.resist` adds to whatever
    `Defences` already holds, so a wielder with no fire resistance is given
    none, which is the printed "if you have".

    The type word is written now. `c.counts_as_kind()` named a reader that
    exists under another name: `c.set_origin` lays `origin:<word>` as a
    labelled effect and `query.kinds_of` reads it back for character and
    monster alike -- which is also the reader `dsl.candidates` narrows a
    target line with, so "one devil" finds the wielder.

    **Written, and the old note's diagnosis stands as the reason for the
    shape.** It read: *"the word is written unconditionally, where the
    card gives it only 'for the purpose of any beneficial effect'.
    Nothing grades an effect that way, so a row that picks a devil out
    to hurt it now finds the wielder too."* Both halves are true -- the
    engine marks no effect as helping or hurting, and that was the harm.

    `beneficial_only=True` lays the word under `kindorigin:`, which
    `query.kinds_of` reads back only when asked with `friendly=True`,
    and `dsl.candidates` asks that way for a target line looking for an
    ally, a team-mate or itself. So an anti-devil attack no longer finds
    the wielder and an ally's devil-helping line still does.

    **A proxy rather than the printed grading, and the gap is named in
    `c.set_origin`.** An ally's harmful line aimed at a devil would
    still find the wielder; an enemy's beneficial one would not. No card
    in this tree prints either shape, so this is closer to print than
    the unconditional word in every printed case and wrong only where
    nothing prints."""
    c.set_origin("devil", on=c.me, until=When.ENCOUNTER,
                 beneficial_only=True)
    d = c.world.get(c.me, Defences)
    if d is not None and d.resist.get(DamageType.FIRE, 0) > 0:
        c.resist(5, DamageType.FIRE, on=c.me)


@power(
    "i1536p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE],
    trigger="you miss with an attack that targets AC",
    on=Trigger(Miss, _missed_ac, "you miss with an attack against AC"),
)
def i1536p1(c: Cast) -> None:
    """`Miss` does carry the defence: not as a field, but as the plain
    attribute `resolve.attack` hangs on it -- the comment there says it
    was added because "an attack against your AC misses you" had nothing
    to read. So the AC half is declared rather than dropped.

    `c.grant_attack`'s own `damage_bonus` is a bare number, so the fire
    is laid on the devil as a one-shot typed rider aimed at the target
    the attack is granted against, and the granted attack spends it."""
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    devils = [a for a in c.within(1, of=foe, side="ally") if "devil" in c.kinds_of(on=a)]
    if not devils:
        return
    who = c.choose(devils, "which devil strikes")
    if who is not None:
        c.bonus("damage", 2 * c.enhancement, on=who, until=When.EONT,
                once=True, dtype=DamageType.FIRE,
                when=lambda ctx: ctx.get("target") == foe)
        c.grant_attack(who, on=foe)


@power(
    "i1737x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1737x1(c: Cast) -> None:
    """Doubling is `DamageRolled` in the interrupt window, which is
    `m307a0`'s mechanism and its measurement: *"the event carries the
    number, `deal_damage` reads it back, and nothing else in the engine
    multiplies"*. `ev.amount *= 2` in a `Window.BEFORE` watch, and
    `resolve.deal_damage` reads `rolled.amount` straight back off the emit
    and `_rescale`s the typed parts to it, so the split by type stays
    consistent with the doubled total.

    **The marker this row carried was refuted by its own next paragraph,
    which is the whole finding.** It gave the recipe above in full and then
    declined to write it, on the premise that the watch "would need the
    blow's target to be a `Scenery`, which no damage roll in any buildable
    fight has" -- and the paragraph immediately below it recorded the
    opposite: the printed defences had arrived, `put()` lays them, and an
    attack on an object had been *measured* rolling 19 against a Medium
    object's AC of 5. A thing with defences and hit points is a thing a
    damage roll can reach. So the clause was writable and the row was
    refused in play for nothing.

    Both halves of "double damage **to objects**" read off what is already
    on the event:

    * **the target.** `world.get(ev.target, Scenery)` is the question, and
      it is sufficient on its own rather than needing a kind: `Health` is
      optional on a `Scenery` and only the ones carrying it can be aimed at
      or damaged at all, so anything that reaches a damage roll *and* is
      scenery is the card's object. A campfire has no hit points and never
      gets here.
    * **the weapon.** `ctx["weapon"]` is the base ref of the weapon the blow
      came through, stamped only for a row carrying the weapon keyword -- so
      an implement power and a trait's flat payout both arrive with `""` and
      are correctly left alone. Matched against `c.my_weapon()`, the weapon
      *this block sits on*, so a character carrying this and a second magic
      weapon does not double the other one's swings.

    **That second gate is this file's header going stale rather than a new
    convention, and the header is corrected.** It read "the damage context
    carries no weapon, so using this weapon is never a gate" -- true when
    it was written and false since `#1276`. Its reasoning survives as the
    fallback for the one case that still cannot be resolved,
    `c.my_weapon()` answering None, where any weapon blow counts because
    the character holds the item for as long as the property is armed.

    Nothing needed building: `c.multiply_damage(against=)` was asking for a
    verb where one watch and two reads off the context were the whole
    clause. #1233.
    """
    me = c.me
    mine = c.my_weapon()

    def double(ev: DamageRolled) -> None:
        if ev.source != me or ev.amount <= 0:
            return
        if c.world.get(ev.target, Scenery) is None:
            return
        swung = ev.ctx.get("weapon") or ""
        if not swung or (mine is not None and swung != mine.ref):
            return
        ev.amount *= 2

    c.watch(
        DamageRolled, double, until=When.ENCOUNTER, on=me,
        window=Window.BEFORE, label=c.ref,
    )


@power(
    "i1737p1",
    level=10,
    cls=ITEM,
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.LIGHTNING],
)
def i1737p1(c: Cast) -> None:
    """`c.endable` is the free action back, as on `i1419p1`."""
    c.endable(c.deals(DamageType.LIGHTNING, on=c.me), FREE)


@power(
    "i2195p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2195p1"), "you hit with the weapon"),
)
def i2195p1(c: Cast) -> None:
    """*"The target is dazed until the end of your next turn. If the target
    is evil or chaotic evil, the target is instead dazed (save ends)."*

    Written: `#1421` put the printed word on `monster` and `c.is_evil` reads
    it. The old note was exactly right that nothing carried one, and right
    to re-measure rather than inherit the claim.

    **`c.is_evil` and not `c.alignment`, which corrects something I wrote on
    `#1421`.** That issue argued this row needed the *word* rather than a
    boolean, "because it prints evil or chaotic evil". It prints both
    because 4e lists them as two of its five alignments, and the card gives
    the **same** longer daze for either -- so the shade is not what this
    sentence turns on and the boolean is the honest reading. The column
    still holds the word, for `unaligned`, `good` and `any`; this row is
    simply not the reason.

    `instead`, so the two dazes are exclusive rather than stacked."""
    if c.is_evil():
        c.dazed(until=When.SAVE_ENDS)
    else:
        c.dazed(until=When.EONT)


@power(
    "i2405x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2405x1(c: Cast) -> None:
    """A separate packet of fire, so it carries its own type; the scarring
    is flavour and has nothing to read it."""
    flag = _once_a_turn(c)

    def burn(ev: Hit) -> None:
        if not by_this("i2405x1")(c.world, c.me, ev) or flag["spent"]:
            return
        flag["spent"] = True
        c.damage("1d6", dtype=DamageType.FIRE, on=ev.target, hit=ev)

    c.watch(Hit, burn, until=When.ENCOUNTER)


@power(
    "i2405p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(5),
    target=NO_TARGET,
)
def i2405p1(c: Cast) -> None:
    """The printed shape is one square wide and five long, which is a line
    and not the blast the header has to declare, so the squares are taken
    from `c.line` between the wielder and the square struck. `c.terraform`
    is what sinks ground."""
    aim = c.origin
    if aim is None:
        return
    run = [sq for sq in c.line(c.here, aim) if sq != c.here][:5]
    for sq in run:
        c.terraform(sq, sink=2)
    for who in c.in_squares(run):
        if who != c.me and not c.save(on=who):
            c.fall(2, on=who)


@power(
    "i2730p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make a ranged basic attack using this weapon",
)
def i2730p1(c: Cast) -> None:
    """Swaps a basic attack that is already happening for a different row
    of the wielder's. `c.use_power` fires the at-will and `c.borrowed_rows`
    is the choice among them, so neither of those is the hold. What is
    missing is the word **instead**.

    **`c.as_basic` is not it, which the old note already said -- so the
    old marker named the verb its own docstring had ruled out.** That verb
    files a standing offer read where a swing is *handed out*, which is why
    `f987` can use it: a feat is a trait and has nowhere else to put the
    offer. This row prints a Free Action with a Trigger, and
    `actions._powers` refuses to offer any row carrying a printed trigger,
    so the body that would lay the offer never runs. `c.as_basic(at_will=)`
    arriving would have turned this green and left the row exactly as
    unwritable.

    **The interrupt road is shut by the printed rule, not by a gap.**
    `AttackDeclared` is a `Decision` and `resolve.attack` honours
    `declared.cancelled`, so the moment exists -- but `c.cancel` refuses
    unless the row's own card prints an immediate interrupt, and its note
    has the census: every row in the tree refusing an attack event is an
    interrupt, 13 of 13. This card prints a **free action**. So a symbol
    aimed at an interrupt facility would be waiting on something the engine
    deliberately withholds from this row.

    **That leaves clause substitution, and the gap is one constant.**
    `c.pre_empt(weapon=<ref>, ...)` is already keyed on the weapon in hand
    rather than on a row -- literally "using this weapon", `_clause_keys`
    adds one key per held weapon -- and the clause it registers becomes its
    own action-menu entry, so the choice among at-wills is a menu entry and
    not a mid-body prompt. What the basic attacks do not offer is the swing
    itself: `engine/basic.py`'s `_ranged_basic` wraps only its damage,
    `c.instead_of("damage", ...)`, inside an `if c.strike()`. `"swing"` is
    already a clause name in the tree -- `features/racial.py` reads
    `c.instead_of("swing", lambda: c.basic(...))` -- so the fix is the key
    the basics read, and the once-per-encounter limit comes free with it:
    the clause closure can end its own registration as it is taken.

    One symbol, because the limit is not a second gap. Nothing announces
    that a swing was taken in place of a granted basic (`ctx["basic"]`
    leaves the `instead` list out deliberately, #522), which is why
    charging the use from outside is not an option.

    ## Written

    `basic._ranged_basic` reads `c.instead_of("swing", ...)` now, so the
    swing is a clause a card can replace -- additive, because the variant
    names one clause and every other clause of the row stays printed.
    `#1502`.

    The registration is keyed on the **weapon in hand** and becomes its
    own action-menu entry, which is what makes the choice among at-wills
    a menu entry rather than a prompt halfway through a body. It ends
    itself as it is taken, so the free action buys exactly one swapped
    swing and not a standing licence -- the limit the old note said would
    come free.

    Two honest limits, neither introduced here. `pre_empt(weapon=)` keys
    the **base** weapon, so a character holding two bows carries the
    clause on both; that is the facility's documented behaviour. And
    `i2730`'s printed base is the bow *group* rather than one weapon, so
    "this weapon" can only ever mean "the bow being shot"."""
    bow = c.my_weapon()
    if bow is None:
        return
    # The character's own ranged at-wills, minus the basic this is
    # replacing -- offering `rba` here would swap a basic for itself.
    mine = [r for r in c.borrowed_rows(c.me, at_will=True, melee=False)
            if r != RANGED]
    if not mine:
        return
    laid: list[Effect] = []

    def instead(using: Cast) -> None:
        # **Ends its own registration first**, so the free action buys one
        # swapped swing. Before the at-will runs, because that row may make
        # a basic attack of its own and would otherwise find this clause
        # still standing.
        for effect in laid:
            using.end_effect(effect)
        laid.clear()
        pick = using.choose(mine, f"{c.ref}: which ranged at-will")
        if pick is not None:
            using.use_power(pick)

    held = c.pre_empt("", "swing", instead, weapon=bow.ref,
                      until=When.ENCOUNTER)
    if held is not None:
        laid.append(held)


@power(
    "i3001x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3001x1(c: Cast) -> None:
    def felled(ev: Dropped) -> None:
        if by_this("i3001x1")(c.world, c.me, ev):
            c.temp_hp(5, on=c.me)

    c.watch(Dropped, felled, until=When.ENCOUNTER)


@power(
    "i3001p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.HEALING, Keyword.NECROTIC],
    trigger="you hit an enemy with a melee weapon attack using this weapon",
    on=Trigger(Hit, both(by_this("i3001p1"), by_melee), "you hit with a melee attack",
               creature=True),
)
def i3001p1(c: Cast) -> None:
    """"Save ends both" is one effect carrying both conditions."""
    c.condition(Condition.IMMOBILIZED, Condition.WEAKENED, until=When.SAVE_ENDS)


@power(
    "i3055x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3055x1(c: Cast) -> None:
    """The bonus is "equal to the result of the 1d6 roll", and that number
    is on the record rather than lost.

    **`events.Boosted` is the record the old marker said did not exist.**
    `p6186` pays its die through `c.boost_roll`, which routes all three of
    its paths through `Cast._boosted`, so `by` is the ref that paid and
    `amount` is the number after the row decided it. `PowerUsed` carries
    no result -- that much of the old note was true -- but it was the
    wrong event to be reading. `f1490` takes the same number off the same
    row.

    **And the old watcher was armed on the wrong power**, so it had never
    fired once: it waited on `m4421a6`, which the ETL writes as
    `x_m4421a6` -- its mark for a ref it could not resolve -- and which is
    declared nowhere in the tree. The item's own spec names `p6186`.

    No `kind=` filter, unlike `f1490`. That row's card is about a boosted
    *attack*; this one says "when you use your racial power", and the
    power boosts a skill check or a saving throw just as readily. What the
    item hands back is an attack bonus either way.
    """
    c.as_implement(only=("divine",), on=c.me)

    def paid(ev: Boosted) -> None:
        # `actor` is the payer, which for this card is the wearer. See
        # `Cast._boosted`: `rolled_by` is whose roll it was, and the two
        # differ for a row that boosts somebody else's die.
        if ev.actor != c.me or ev.by != "p6186":
            return
        c.bonus(
            "attack", ev.amount, kind="item", on=c.me, until=When.EONT,
            once=True,
        )

    c.watch(Boosted, paid, until=When.ENCOUNTER)


@power(
    "i3055p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with this weapon",
    on=Trigger(Hit, by_this("i3055p1"), "you hit with this weapon", creature=True),
)
def i3055p1(c: Cast) -> None:
    """`c.on_attack` is "whenever that creature attacks", which is the
    printed trigger, and the dice are chosen once when the hold is laid."""
    foe = c.target
    if foe is None:
        return
    dice = "3d10" if "rakshasa" in c.kinds_of(on=foe) else "2d10"
    c.on_attack(lambda _ev: c.damage(dice, on=foe), by=foe, until=When.EONT)


@power(
    "i3096x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3096x1(c: Cast) -> None:
    """Lifts the once-a-turn cap on `cf:rogue-scoundrel-f4` for a critical.

    **The latch is reachable now and the old note's premise is gone.** It
    was a `paid` dict inside `features.strikers.extra_damage`'s closure;
    it is `Powers.latched` on the creature, and `c.latched`, `c.unlatch`
    and the shared `strikers.pay_extra` are the three doors. #569.

    **The double-pay the old note feared is real, and the gate against it
    is the log and not the latch.** On a critical the feature's own `Hit`
    watcher fires too, and which of the two runs first is not ordered --
    so asking `c.latched` here cannot tell "the rogue already paid earlier
    this turn" from "the feature just paid, on this very hit". The log
    can: anything after the `Hit`'s own `seq` happened inside this hit, so
    a payout found there means the feature got its ordinary use and the
    card adds nothing. If instead this row pays first, `pay_extra` latches
    and the feature then declines. Either order, exactly one payout.

    `c.unlatch` before paying is what makes "even if you have already done
    so this round or this encounter" true, and `pay_extra` re-latching is
    what makes "does not count toward its use restriction" true: the cap
    ends the fight in the state it was already in, so the ordinary use the
    rogue had already spent is not handed back.

    Paid through `pay_extra` rather than a bare `c.damage` so the feats
    that raise the striker's dice and the one that forgoes a die are read
    here as well -- that helper is where both live.

    `cf:rogue-thief-f2` is the card's other build and is declared nowhere
    in the tree, so there is no second label to pay; a rogue holding this
    one is the whole of what can be asked.
    """
    me = c.me

    def crit(ev: Hit) -> None:
        if ev.attacker != me or not ev.critical or not c.feat(_SNEAK, on=me):
            return
        if any(
            later.kind == "DamageRolled"
            and later.source == me
            and later.detail == _SNEAK
            for later in c.world.bus.log[ev.seq:]
        ):
            return
        c.unlatch(_SNEAK, on=me)
        pay_extra(c, _SNEAK, c.sneak_damage(), on=ev.target, per_turn=True, hit=ev)

    c.watch(Hit, crit, on=me, until=When.ENCOUNTER, label=c.ref)


@power(
    "i3134x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3134x1(c: Cast) -> None:
    """`Cast._typed` recolours only what a card left untyped and only on a
    `Keyword.WEAPON` row, which is this card's sentence exactly -- see
    `i3135x1`, where the same marker was wrong for the same reason. The
    splash is dealt flat: it is the weapon's own damage and not a rider on
    any roll."""
    c.resist(3 + 2 * c.enhancement, DamageType.FIRE, on=c.me)
    c.deals(DamageType.FIRE, on=c.me, from_=DamageType.UNTYPED, when=with_this(c))
    splash = 5 + c.enhancement
    flag = _once_a_turn(c)

    def burst(ev: Dropped) -> None:
        if not by_this("i3134x1")(c.world, c.me, ev) or flag["spent"]:
            return
        flag["spent"] = True
        for foe in c.within(1, of=ev.actor, side="enemy"):
            if foe != ev.actor:
                c.flat(splash, dtype=DamageType.FIRE, on=foe)

    c.watch(Dropped, burst, until=When.ENCOUNTER)


@power(
    "i3134p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[Keyword.FIRE],
)
def i3134p1(c: Cast) -> None:
    if c.attack(get(c.ref).level + 3, REF).hit:
        c.damage("1d10", dtype=DamageType.FIRE)
        c.ongoing(5, DamageType.FIRE)


@power(
    "i3142x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3142x1(c: Cast) -> None:
    """The middle clause is writable now that `c.is_minion` reads the stat
    block's own column.

    "Whether the attack hits or misses" is both outcomes, so it is a watch
    on `Hit` and one on `Miss` rather than a rider on either: an
    `AttackDeclared` fires before the roll and would take the target off
    the board underneath the attack resolving against it. A minion has one
    hit point, so a point of it is the destruction.

    **The first clause is written now.** *"An evil creature that uses this
    weapon to make an attack takes radiant damage equal to 5 + this
    weapon's level"* -- `#1421` put the printed alignment on `monster` and
    `c.is_evil(on=c.me)` asks about the **wielder**, which is who the
    sentence is about rather than the target.

    Honest about its reach: a player character has no stat block and so no
    printed alignment, which `query.alignment` returns as `""` rather than
    guessing -- so this clause pays out only when an evil creature is the
    one holding the weapon. Nothing in this engine hands player gear to a
    monster today, so the clause is correct and currently unexercised. That
    is a dealer question and not a gap in the row, and the row's other
    clauses fire, so it is not a silent one.

    **"Traits triggered by its destruction are not triggered" is written
    now**, and the shape it took is the one the note below argued for:
    `Dropped.silent`, read once in `triggers._offer` rather than by each
    listener. So the destruction is `c.kill(silent=True)` and not a
    point of damage -- the card destroys the minion outright, and a blow
    that happens to be lethal would announce an ordinary death.

    **The tree's usual way of saying this would not have worked, which
    is why it went where it did.** The convention for "an
    event that happened but should not pay out" is a flag on the event
    that each listener checks: `TurnStart.ghost` and `TurnEnd.ghost`
    are exactly that, and five content rows read `ev.ghost` by hand.
    Copying it -- a `triggers=False` on `Dropped` -- fails in the
    dangerous direction: every row already listening for a death would
    go on firing until it was taught the new field, and a row that was
    never taught is silently wrong rather than visibly unfinished.

    So the suppression sits in the **trigger machinery**, where no row
    needs to know: one guard in `triggers._offer`, which is the single
    door a header's `on=Trigger(...)` comes through. A `c.watch`
    subscriber still hears the death, and that is stated rather than
    hidden -- the printed sentence is about *powers and traits*, which
    are declared rows, and suppressing the bus as well would silence
    listeners that may be bookkeeping rather than payouts. #1567.
    """
    c.bonus(
        "damage", c.enhancement, kind="power", on=c.me, until=When.ENCOUNTER,
        when=with_this(c, _against(c, "undead")),
    )
    if c.is_evil(on=c.me):
        c.damage(5 + c.level, dtype=DamageType.RADIANT, on=c.me)

    def crumble(ev: Any) -> None:
        foe = getattr(ev, "target", None)
        if (
            by_this("i3142x1")(c.world, c.me, ev)
            and foe is not None
            and c.is_minion(on=foe)
            and c.is_kind("undead", on=foe)
        ):
            # **`c.kill(silent=True)`, not a point of damage.** The card
            # destroys the minion "whether the attack hits or misses", and
            # the second half of the sentence is that its death triggers
            # nothing -- so this is a destruction with the offers
            # suppressed rather than a blow that happens to be lethal.
            # `#1567`.
            c.kill(on=foe, silent=True)

    c.watch(Hit, crumble, until=When.ENCOUNTER)
    c.watch(Miss, crumble, until=When.ENCOUNTER)


@power(
    "i3142p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an undead creature with this weapon",
    on=Trigger(Hit, both(_struck_kind("undead"), by_this("i3142p1")), "you hit an undead creature",
               creature=True),
)
def i3142p1(c: Cast) -> None:
    c.push(3)
    c.immobilized(until=When.SAVE_ENDS)


@power(
    "i3412x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    requires=lambda world, eid: _bonded_wielder(world, eid, "i3412"),
    requires_text="you must be the sword's bonded wielder",
)
def i3412x1(c: Cast) -> None:
    """*"You gain psychic resistance equal to 3 + twice the weapon's
    enhancement bonus."*

    Gated on the bond, which `Gear.bonded` records -- see `i3411x1`
    above, which holds the reasoning for both rows.

    **Possession and not wielding**, which is why `c.bond` asks for the
    first: this clause is resistance, and a sheathed sword still gives
    it."""
    c.resist(3 + 2 * c.enhancement, DamageType.PSYCHIC, on=c.me)


@power(
    "i3412p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i3412p1(c: Cast) -> None:
    """Two of these weapons melt into one, which is a fact about the
    treasure and not about a fight. Deliberately inert."""
    c.note("i3412p1: two of these weapons meld into one, keeping the greater plus")


@power(
    "i3412p2",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
)
def i3412p2(c: Cast) -> None:
    """As `i3411p2`: the extra [W] is laid before the swing, and "an arcane
    implement attack" is two keywords off the ally's own rows rather than a
    class gate."""
    foe = c.target
    if foe is None:
        return
    c.bonus("damage", 0, dice=c.w(), on=c.me, until=When.EOT, once=True)
    c.basic(on=foe)
    allies = c.within(10, side="ally")
    if not allies:
        return
    who = c.choose(allies, "who strikes after you")
    if who is None:
        return
    rows = _arcane_implement(c, who)
    if rows:
        pick = c.choose(rows, "which arcane implement attack") or rows[0]
        c.grant_attack(who, on=foe, ref=pick)


@power(
    "i3412p3",
    level=10,
    cls=ITEM,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
    out_of_combat=True,
)
def i3412p3(c: Cast) -> None:
    """The weapon comes back to hand from a mile off. Nothing on the board
    is a mile away, so this is inert by choice rather than unfinished."""
    c.note("i3412p3: the weapon returns to the wielder's hand from up to a mile")


@power(
    "i3510x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3510x1(c: Cast) -> None:
    """"Full damage to insubstantial creatures" is already a verb:
    `c.ignore_resistance(insubstantial=True)`, written for this exact line
    because insubstantial is a halving rather than a resistance and lives
    in its own line of `deal_damage`. `amount=0` rather than the default
    `None`, or the blanket "ignore every resistance" rides along with it
    and the weapon walks through things the card never mentions.

    **And the silver is written now.** It is a weapon property, laid onto
    the per-character `Gear.weapons` copy, where fifteen monster traits
    read it through `regeneration(unless_struck_by=)`. The marker named
    the compendium, which prints the sentence in full."""
    c.ignore_resistance(
        0, on=c.me, until=When.ENCOUNTER, insubstantial=True
    )
    own = c.my_weapon()
    if own is not None:
        c.gains_property("silvered", ref=own.ref, on=c.me)


@power(
    "i3510p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
)
def i3510p1(c: Cast) -> None:
    """"Each creature adjacent to your destination" is asked after the
    teleport, which is what makes the destination the destination."""
    c.teleport(5)
    for who in c.within(1):
        if who != c.me:
            c.flat(5, dtype=DamageType.RADIANT, on=who)


@power(
    "i3555x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3555x1(c: Cast) -> None:
    """The resistance gates on `source`, which the damage context carries.

    **"A skill check has no target" was false, and `_against` already
    reads the key.** `skills.modifier` puts `target` -- who the check is
    *about* -- into the modifier context expressly so a gate can be hung
    on it, and `c.check(..., against=foe)` is the door a row uses to say
    who it is intimidating. So the same helper that narrows a damage or
    attack gate here narrows this one, on the same dictionary key.

    A check about a fact leaves `target` None, and `_against` is false
    there -- which is the right way round: the bonus is printed "against
    draconians and dragons" and a check about nobody is not that.

    **The third clause is written now.** *"A m4197's stone dead power
    cannot stop this weapon"* -- that power is declared, fires when the
    creature drops to 0, and makes an attack that **disarms whoever
    felled it with a weapon**. So "cannot stop this weapon" is exactly
    that attack not happening to this wielder, and
    `c.immune_power("m4197a2")` is the door: `resolve.attack` cancels an
    attack whose power the target is proof against. Neither `c.immune`
    nor `c.resist` could say it -- one takes conditions, the other damage
    types, and a card naming a *power* is neither. #1517.

    **The ref and not a description.** The clause names one printed power
    on one printed creature, so there is nothing to generalise: a second
    statue with the same trick would be a second ref.
    """
    c.immune_power("m4197a2", on=c.me)
    c.resist(5, on=c.me, when=_dealt_by(c, "dragon", "draconian"))
    c.bonus(
        "skill:intimidate", c.enhancement, kind="item", on=c.me,
        until=When.ENCOUNTER, when=_against(c, "dragon", "draconian"),
    )


@power(
    "i3555p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.RADIANT],
    trigger="you hit a dragon or draconian with a melee attack using this weapon",
    on=Trigger(
        Hit, _struck_kind("dragon", "draconian"), "you hit a dragon or draconian"
    ),
)
def i3555p1(c: Cast) -> None:
    """"You do not expend this power" is `c.restore_use` on the row's own
    ref, asked after the damage because whether the target dropped is only
    knowable then."""
    foe = c.target
    if foe is None:
        return
    c.damage("3d12", dtype=DamageType.RADIANT)
    c.dazed(until=When.EONT)
    h = c.world.get(foe, Health)
    if h is not None and h.hp <= 0:
        c.restore_use(c.ref, on=c.me)


@power(
    "i3555p2",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit a dragon or draconian and the d20 roll is 15 or higher",
    on=Trigger(
        Hit,
        both(by_this("i3555p2"), _struck_kind("dragon", "draconian", natural=15)),
        "you hit a dragon or draconian on a 15 or better", at_once=True,
    ),
)
def i3555p2(c: Cast) -> None:
    """It can be said, and `c.maximise(critical=True)` is where the engine
    says it: "treated as a critical hit" is more than maximum damage, so
    that branch sets `critical` on the live `AttackResult` rather than
    topping the number up. Here the hit being answered is the one in hand,
    so its own result is the thing to set -- the same line, aimed at the
    event instead of at the next one. `resolve.attack` announces the `Hit`
    before the attacking body rolls its damage, so the maximum dice, the
    crit riders and the weapon's critical column are all still ahead of
    it.

    The d20 clause is in the predicate rather than in the body: this is a
    daily, and a row that fires on every hit and only then looks at the
    die has spent itself for nothing.

    "You do not expend this power" turns on whether the target drops,
    which is knowable only after that damage."""
    result = getattr(c.trigger, "result", None)
    if result is None:
        return
    c.crit_becomes(True)
    foe = getattr(c.trigger, "target", None)

    def felled(ev: Dropped) -> None:
        if ev.actor == foe and ev.source == c.me:
            c.restore_use(c.ref, on=c.me)

    c.watch(Dropped, felled, until=When.EOT)


@power(
    "i553x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i553x1(c: Cast) -> None:
    for d in _DEFENCES:
        c.bonus(
            d, 1, kind="item", on=c.me, until=When.ENCOUNTER,
            when=_swung_by(c, "aberrant"),
        )


#: The five shapes `i553p1` prints, by ref -- refs because a weapon's
#: printed word is a name, however mechanical `Weapon.slug` is allowed to
#: be in a *field*. Hand-written because the card lists them; a filter
#: would be inventing the set.
_I553_SHAPES = ("w3594", "w3610", "w3611", "w3632", "w3636")


@power(
    "i553p1",
    level=10,
    cls=ITEM,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i553p1(c: Cast) -> None:
    """Becomes one of five printed base weapons and takes its statistics.

    **The diagnosis in the old marker was right and is now the
    implementation**, so it is worth keeping: `c.as_weapon` existed and
    was close, and two things stopped it saying this card. Its numbers
    were literals, which is correct for the four rows it was written for
    -- shields and rods, which have **no row in the `weapon` table** --
    and wrong here, because these five are printed base items whose dice
    and group are data. And it does not arm what it builds, because a
    shield used as a pick is a *second* weapon; a shape change is not.

    `base=` is both halves: it reads the columns through
    `combat_engine.weapons` and **replaces** the profile of the weapon
    this block's item already is, keeping the `item` and the
    `enhancement`, so a +2 weapon is still +2 in its new shape.

    **"Until it changes shape into another weapon" needs nothing here.**
    `_reshape` ends any shape this row is already holding before laying a
    new one, which is that sentence -- and is also what keeps the
    *original* profile as the thing a shape reverts to. Without it a
    weapon reshaped twice would revert to its first new form.

    `c.counts_as` is the near miss and is a different sentence: it lets a
    power written for one group accept another, and changes no dice.

    `i1153p1` is the same mechanism over a wider set and landed with
    this.
    """
    pick = c.choose(list(_I553_SHAPES), "which shape")
    if pick:
        c.as_weapon(base=pick, until=When.ENCOUNTER)


@power(
    "i553p2",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with an attack using the weapon",
    on=Trigger(Hit, by_this("i553p2"), "you hit with the weapon"),
)
def i553p2(c: Cast) -> None:
    """The aberrant half's "cannot teleport" is `c.forbid(keyword=)`, which
    bars every row carrying the keyword; it rides the same end-of-next-turn
    clock as the restraint rather than a save, as printed."""
    c.dazed(until=When.EONT)
    if "aberrant" in c.kinds_of():
        c.condition(Condition.RESTRAINED, until=When.EONT)
        c.forbid(keyword=Keyword.TELEPORTATION, until=When.EONT)


@power(
    "i662p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i662p1(c: Cast) -> None:
    """"Until you fall unconscious" wanted no new duration after all.

    Falling unconscious is going to 0 hit points, which is announced as
    `Dropped` -- `i674x1` below already watches its own -- so the holds run
    to the end of the encounter and come off early when that lands. Ended
    rather than timed, the way every other printed "or until" in this file
    is: `c.end_effect` takes the hold the laying call handed back."""
    holds = [
        c.bonus("attack", 2, kind="power", on=c.me, until=When.ENCOUNTER,
                when=with_this(c)),
        c.bonus("damage", 2, kind="power", on=c.me, until=When.ENCOUNTER,
                when=with_this(c)),
        *(c.penalty(d, 5, on=c.me, until=When.ENCOUNTER) for d in _DEFENCES),
        c.resist(5, on=c.me, until=When.ENCOUNTER),
    ]

    def felled(ev: Dropped) -> None:
        if ev.actor != c.me:
            return
        for hold in holds:
            c.end_effect(hold, why=f"{c.ref}: the wielder is down")

    c.watch(Dropped, felled, until=When.ENCOUNTER, once=True)


@power(
    "i674x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i674x1(c: Cast) -> None:
    def felled(ev: Dropped) -> None:
        if by_this("i674x1")(c.world, c.me, ev):
            c.conceal(on=c.me, until=When.EONT)

    c.watch(Dropped, felled, until=When.ENCOUNTER)
