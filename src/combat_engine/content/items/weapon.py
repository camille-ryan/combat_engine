"""Weapon-slot magic items, heroic tier: their Properties and their Powers.

Nothing here declares a weapon. The ladder, the enhancement bonus, the
critical rider and the base-item restriction are columns in `game.db` and
are laid on by `engine/equipment.py`; what is written here is only the part
that needs a body.

"Class X can use this weapon as an implement" is the commonest property in
the slot -- eleven blocks in the first sixty -- and `c.as_implement` is the
verb for it.

A change to the **weapon's own columns** -- "this weapon can be used as a
heavy thrown weapon, range N/M", "increase this weapon's range" -- used to
be the one thing here that could not be said, marked `c.make_thrown()` and
`c.weapon_range()`. It is written now; see `_make_thrown` and
`_longer_range`. The objection this said -- that clearing `ranged` takes a
weapon out of `Gear.melee`, so hanging a thrown range on a hammer would
stop it being a hammer -- was aimed at the wrong field. `Weapon.thrown` is
a separate column *because* of that, and it is the one a printed thrown
range belongs in; `c.weapon_dice` is the standing precedent that a body may
write a `Weapon` at all, because `Gear.weapons` holds per-character copies.

"The damage ignores resistance" **is** sayable -- `c.ignore_resistance`
landed and two rows here use it.

A great many lines read "using this weapon". `with_this` is the gate for a
bonus and `by_this` the predicate for a hit, a miss or a kill. **Rows without
them pay on every attack, any spell too**: they were written before the damage
step knew the weapon, and only those of #2284 have been put right.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from combat_engine.content.feats.warlord_b import _covering
from combat_engine.engine import (
    AC,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    NO_TARGET,
    ONE_ALLY,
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
    DamageType,
    Defense,
    EffectApplied,
    Forced,
    Gear,
    Healed,
    Hit,
    Keyword,
    Melee,
    Miss,
    Moved,
    Position,
    Powers,
    PowerUsed,
    Ranged,
    SecondWind,
    Size,
    TotalDefence,
    Trigger,
    When,
    Window,
    World,
    about_me,
    both,
    by_me,
    by_melee,
    cursed_by_me,
    get,
    power,
    query,
)
from combat_engine.engine.dsl import keywords_of
from combat_engine.engine.events import Targeting
from combat_engine.engine.query import swung, types_in
from combat_engine.engine.resolve import _implement_for, forecast_ctx

ITEM = "item"


def _make_thrown(c: Cast, short: int, long: int) -> bool:
    """Give this weapon the heavy thrown property and a range, in hand.

    `c.weapon_dice` is the precedent that a body may rewrite a `Weapon`:
    `Gear.weapons` holds `replace(w)` copies made per character, so the
    write reaches every reader and needs none of its own.

    **`thrown`, never `ranged`.** The two are separate fields on purpose --
    `ranged` is "can be fired", and clearing or setting it is what moves a
    weapon in and out of `Gear.melee`, which is the objection this file's
    docstring used to raise against the whole clause. `Weapon.thrown` is
    "how far it goes when thrown", it is what `dsl._reach_of` falls back to
    for a ranged line, and the six ranges it was built for are exactly the
    ones these blocks print.

    Both writes are absolute, so arming the trait twice says the same thing
    twice.

    **Re-pointed onto the engine verbs, which did not exist when this was
    written.** `c.gains_property` and `c.weapon_range` do the same two
    writes through `replace` and announce each on `WeaponChanged`, which the
    hand-roll never did -- so the three rows that share this helper were
    invisible to anything watching that event. What the re-point needed
    first was a selector: both verbs offered `held=`, which is *every*
    weapon in hand, and these cards are about the weapon the block is
    printed on. `mine=` is that selector. #843.
    """
    laid = c.gains_property("heavy thrown", mine=True)
    c.weapon_range(thrown=(short, long), mine=True)
    return bool(laid)


def _longer_range(c: Cast, *, normal: int = 0, long: int = 0) -> bool:
    """Push this weapon's own range out. A step, so it latches.

    Unlike `_make_thrown` above this one adds to what is there, so arming
    the trait a second time on the same board would say it twice. The latch
    is an attribute on the world, which cannot outlive the board -- a module
    dict keyed on `id(world)` is the reuse hazard #262 was.

    `thrown` as well as `ranged`, because the base-item restriction on these
    blocks is "any ranged **or any thrown**" and the field a thrown weapon
    answers with is the other one.

    **This one stays hand-rolled, deliberately, and #843 is where the
    decision is.** Its sibling `_make_thrown` above was re-pointed onto
    `c.gains_property` and `c.weapon_range`; this one cannot be, because
    `c.weapon_range` is **absolute** -- it takes the figures to set -- and
    these two cards print a *relative* push, "+2 to both ranges". A
    `push=` mode on the verb is the obvious shape and it is not obviously
    right: a relative write has to answer what happens when two of them
    land, and the engine's answer to that question everywhere else is
    `c.bonus`, which takes a `max` rather than a sum and so would get this
    wrong in the other direction. Two rows do not buy that decision.

    So the latch below is the residue, and the thing to know about it is
    that it is **per-row and per-weapon**, keyed `(id(weapon), c.ref)`: it
    stops this row saying its own push twice, and does not stop the other
    row saying its own. `feats.general.f139` and `f140` print the same
    shape and are not on this helper.
    """
    weapon = c.my_weapon()
    if weapon is None:
        return False
    done: set[tuple[int, str]] = getattr(c.world, "_range_pushed", None) or set()
    # A plain attribute on `World` is not declared, so `ty` refuses it;
    # `setattr` is the same store without the false claim of a field.
    setattr(c.world, "_range_pushed", done)  # noqa: B010
    key = (id(weapon), c.ref)
    if key in done:
        return False
    # **Latched only once the write has actually happened.** Latching first
    # spent the one chance on a weapon that had neither field filled, so the
    # row did nothing ever after -- driven on a board, with the weapon given
    # a range afterwards and the push still refused.
    if weapon.ranged is not None:
        weapon.ranged = (weapon.ranged[0] + normal, weapon.ranged[1] + long)
    elif weapon.thrown is not None:
        weapon.thrown = (weapon.thrown[0] + normal, weapon.thrown[1] + long)
    else:
        return False
    done.add(key)
    return True


#: Size order, for "a creature larger than you". `Size` is a `StrEnum`, so
#: its members do not compare by rank on their own.
_SIZES = (
    Size.TINY,
    Size.SMALL,
    Size.MEDIUM,
    Size.LARGE,
    Size.HUGE,
    Size.GARGANTUAN,
)


def _rank(size: Size) -> int:
    return _SIZES.index(size)


def _is_it(world: World, me: int, item: str, swung: str, through: str) -> bool:
    """Did the blow come through the weapon this item is on? #2284.

    `swung` is the weapon's ref, or `""` for a spell. If nothing in hand is known to be
    the item, any weapon counts: the character has it for as long as the row is armed.

    `through` is what a spell was cast through. A blade used as an implement "works like a
    normal implement", and loses only its nonmagical properties.
    """
    if through == item:
        return True
    gear = world.get(me, Gear)
    mine = {w.ref for w in gear.weapons if w.item == item} if gear is not None else set()
    return bool(swung) and (not mine or swung in mine)


def by_this(ref: str) -> Callable[[World, int, Any], bool]:
    """Predicate: I did it, with this weapon. For a hit, a miss or a kill. `ref` is the row's."""
    item = ref.split("x")[0].split("p")[0]

    def check(world: World, me: int, ev: Any) -> bool:
        if not by_me(world, me, ev):
            return False
        ctx = getattr(ev, "ctx", None) or {}
        if isinstance(ev, AttackDeclared):  # nothing has been rolled, so it says nothing yet
            row = get(ev.power)
            ctx = {} if row is None else forecast_ctx(world, me, ev.target, row, ev.vs, ev.branch)
        swung = getattr(ev, "weapon", "") or ctx.get("weapon") or ""
        # A kill carries the power and not the implement.
        through = ctx.get("implement") or _implement_for(world, me, getattr(ev, "power", ""))
        return _is_it(world, me, item, swung, through)

    return check


def through_this(ref: str, *words: Keyword, of: tuple[Keyword, ...] = (),
                 ) -> Callable[[World, int, Any], bool]:
    """Predicate: I attacked with this implement. For a declaration, a hit, a miss, damage,
    a condition laid, a kill, or a power used. #1986.

    Cast through it, or, for a staff, struck with it. The power has every one of `words`
    and, where given, one `of` those: "a **primal implement** power using this totem". A
    swing has no `Keyword.IMPLEMENT`.
    """
    item = ref.split("x")[0].split("p")[0]

    def check(world: World, me: int, ev: Any) -> bool:
        who = getattr(ev, "attacker", getattr(ev, "source", None))
        if who is None and isinstance(ev, (PowerUsed, Targeting)):
            who = ev.actor
        used = getattr(ev, "power", "") or getattr(ev, "detail", "") or ""
        return who == me and _through(world, me, item, used, getattr(ev, "ctx", None) or {},
                                      words, of)

    return check


def cast_with(c: Cast, *words: Keyword, also: Callable[[dict[str, Any]], bool] | None = None,
              ) -> Callable[[dict[str, Any]], bool]:
    """`through_this`, as a gate on a bonus: the context names the power. #1986."""
    world, me, item = c.world, c.me, c._my_item

    def gate(ctx: dict[str, Any]) -> bool:
        return (_through(world, me, item, str(ctx.get("power") or ""), ctx, words, ())
                and (also is None or also(ctx)))

    return gate


def laid_with_this(c: Cast, ev: EffectApplied) -> bool:
    """Was this effect laid by an attack with this item? "Ongoing 5 fire" names no power
    on the event, so the effect is asked, and it knows the weapon as well. #1986."""
    laid = [e for e in c.world.effects.of(ev.target)
            if e.source == ev.source and e.label == ev.label]
    if not laid:
        return False
    ctx = {"weapon": laid[-1].weapon} if laid[-1].weapon else {}
    return _through(c.world, c.me, c._my_item, laid[-1].by or "", ctx, (), ())


def recoloured(c: Cast, dtype: DamageType, *, implement: bool = False,
               from_: DamageType | None = None,
               also: Callable[[dict[str, Any]], bool] | None = None) -> Any:
    """`c.deals` for this item's own blows, in place of this row's last use.

    Two holds with a gate stand side by side, so a second use would outlive the free
    action that "returns the damage to normal".
    """
    for eff in list(c.world.effects.of(c.me)):
        if eff.by == c.ref and eff.label.startswith("deals:"):
            c.end_effect(eff)
    return c.deals(dtype, on=c.me, until=When.ENCOUNTER, implement=implement, from_=from_,
                   when=cast_with(c, also=also))


def _through(world: World, me: int, item: str, used: str, ctx: dict[str, Any],
             words: tuple[Keyword, ...], of: tuple[Keyword, ...]) -> bool:
    """Is `used` a power with those words, made with that implement?"""
    row = get(used)
    if row is None:
        return False
    has = keywords_of(world, me, row)
    if not all(w in has for w in words) or (of and not any(w in has for w in of)):
        return False
    through = ctx.get("implement") or _implement_for(world, me, used)
    if through == item:
        return True
    arm = None if through else swung(world, me, {**ctx, "power": used})
    gear = world.get(me, Gear)
    if gear is None or not any(w.item == item for w in gear.weapons):
        return bool(through) or arm is not None  # nothing known to be it, as in `_is_it`
    return arm is not None and arm.item == item


def struck_at(vs: Defense) -> Callable[[World, int, Any], bool]:
    """Predicate: "an attack that hits the target's Will"."""
    return lambda world, me, ev: getattr(ev, "vs", None) == vs


def struck_within(far: int) -> Callable[[World, int, Any], bool]:
    """Predicate: "you hit an enemy within 3 squares of you"."""
    return lambda world, me, ev: query.distance_between(world, me, ev.target) <= far


def struck_kind(kind: str) -> Callable[[World, int, Any], bool]:
    """Predicate: "you hit an aberrant creature"."""
    return lambda world, me, ev: kind in query.kinds_of(world, ev.target)


def with_this(
    c: Cast, also: Callable[[dict[str, Any]], bool] | None = None,
) -> Callable[[dict[str, Any]], bool]:
    """Gate on a bonus: only a blow made with this weapon, and `also` where given."""
    world, me, item = c.world, c.me, c._my_item

    def gate(ctx: dict[str, Any]) -> bool:
        return (_is_it(world, me, item, ctx.get("weapon") or "", ctx.get("implement") or "")
                and (also is None or also(ctx)))

    return gate


def _struck(c: Cast) -> int | None:
    """The creature the triggering attack was aimed at.

    `Triggers._at` aims a single-target enemy row at `ev.attacker`, which
    for a row triggered by **your own** hit is you -- so it falls through
    to the auto-targeter and can pick a different enemy than the one you
    just hit. Every "use this power when you hit" row reads the event.
    """
    foe = getattr(c.trigger, "target", None)
    return foe if foe is not None else c.target


def _bigger(c: Cast):  # noqa: ANN202
    """Gate: the creature taking this damage is larger than the wielder."""

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return foe is not None and _rank(c.size_of(on=foe)) > _rank(
            c.size_of(on=c.me)
        )

    return gate


def _of_type(dtype: DamageType):  # noqa: ANN202
    def gate(ctx: dict[str, Any]) -> bool:
        return dtype in types_in(ctx)

    return gate


def _weapon_damage(ctx: dict[str, Any]) -> bool:
    """The blow being resolved came out of a weapon power."""
    p = get(ctx.get("power", ""))
    return p is not None and Keyword.WEAPON in p.keywords


def _melee_spirit(ctx: dict[str, Any]) -> bool:
    """The row being measured takes its range from the spirit companion.

    `dsl.area_of` hands `_stretched` a context of `power` and `kind`, so a
    reach modifier can be narrowed to "Melee spirit" rows -- which is
    `Range.from_ == "companion"`, the same column `measured_from` reads.
    """
    p = get(ctx.get("power", ""))
    return p is not None and p.reach is not None and p.reach.from_ == "companion"


def _hit_already(world: World, me: int, foe: int) -> bool:
    """Has this creature already landed a blow on that one this fight?

    `world.bus.log` is the tally, which is the only record of what has
    happened: nothing on a creature counts who it has hit.
    """
    return any(
        isinstance(past, Hit) and past.attacker == me and past.target == foe
        for past in world.bus.log
    )


def _bard_power(world: World, me: int, ev: Any) -> bool:
    """Was the row that caused this a bard attack power?

    `Hit` carries `power` and `Power.cls` is the column, the same lookup
    `by_melee` and `by_keyword` make for the reach and the keywords. A
    `Hit` is already an attack landing, so the class is the whole gate.
    """
    p = get(getattr(ev, "power", ""))
    return p is not None and p.cls == "bard"


def _crit_by_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "attacker", None) == me and getattr(ev, "critical", False)


def _vs_ac_by_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "attacker", None) == me and getattr(ev, "vs", None) == AC


def _hit_big(world: World, me: int, ev: Any) -> bool:
    """You hit a Large or larger creature."""
    if getattr(ev, "attacker", None) != me:
        return False
    foe = getattr(ev, "target", None)
    pos = world.get(foe, Position) if foe is not None else None
    return pos is not None and _rank(pos.size) > _rank(Size.MEDIUM)


# -- level 1 ----------------------------------------------------------------


@power(
    "i1101x1",
    level=1,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1101x1(c: Cast) -> None:
    """"`Weapon.ranged` is a column no body can reach" is stale --
    `c.weapon_dice` rewrites a `Weapon` field from a body and needs no
    reader, because `Gear.weapons` holds per-character copies, and
    `c.my_weapon` says which weapon this block is. See `_longer_range`."""
    _longer_range(c, normal=5, long=10)


@power(
    "i1166x1",
    level=1,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1166x1(c: Cast) -> None:
    """The damage context carries `target`, so the victim's type words are
    the gate. Paragon numbers are out of scope; this is the heroic +1."""
    c.bonus(
        "damage",
        1,
        on=c.me,
        until=When.ENCOUNTER,
        when=lambda ctx: bool(
            c.kinds_of(on=ctx.get("target")) & {"elemental", "immortal"}
        )
        if ctx.get("target") is not None
        else False,
    )


@power(
    "i1169x1",
    level=1,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1169x1(c: Cast) -> None:
    """"An object" is whatever is on the map and is not a creature, which
    is exactly what `c.scenery` answers."""
    c.bonus(
        "damage",
        1,
        on=c.me,
        until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("target") in c.scenery(),
    )


@power(
    "i3391x1",
    level=1,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3391x1(c: Cast) -> None:
    """"Until the enemy drops to 0 hit points" is free: `c.enemies` filters
    out the dead, so the gate stops being true the moment it falls. The
    printed clause is "powers that do not include the enemy as a target",
    and the attack context is per-target, which is the same thing for
    every power that has one target and close enough for the rest."""

    def first_hit(ev: Hit) -> None:
        if not by_this("i3391x1")(c.world, c.me, ev):
            return
        foe = ev.target
        c.penalty(
            "attack",
            2,
            on=c.me,
            until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("target") != foe and foe in c.enemies(),
        )

    c.watch(Hit, first_hit, until=When.ENCOUNTER, once=True)


@power(
    "i601x1",
    level=1,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i601x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i602x1",
    level=1,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i602x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i849x1",
    level=1,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i849x1(c: Cast) -> None:
    """"At maximum hit points" is `c.wounded` inverted. The extra die is a
    rolled modifier rather than a body line, because the damage is not this
    row's to deal -- it rides on whatever attack lands."""
    # One die at +1 and +2, two at +3 and +4, three from +5.
    dice = f"{(max(1, c.enhancement) + 1) // 2}d6"
    c.bonus(
        "damage",
        0,
        dice=dice,
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: ctx.get("target") is not None
                       and not c.wounded(on=ctx["target"])),
    )


# -- level 2 ----------------------------------------------------------------


@power(
    "i1028p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a melee weapon attack using this weapon",
    on=Trigger(Hit, both(by_this("i1028p1"), by_melee), "you hit with this weapon", creature=True),
    defect=(
        "the player's arcane defiling power is not in the"
        " compendium: 0 Power or ClassFeature rows name it,"
        " and the 2 Power rows whose names mention defiling"
        " are paragon powers that consume it (#878)"
    ),
)
def i1028p1(c: Cast) -> None:
    """The weapon banks the damage dealt and pays it back as temporary hit
    points the first time one particular kind of self-inflicted damage
    happens. Neither the store nor that damage source exists.

    **`defect=` rather than `todo=`, and it swallows a verb want.** `dsl`
    refuses the two markers together -- `defect=` says no symbol will ever
    finish the row -- and that is the true statement here: the damage source
    is the player's arcane defiling power, which is not in the compendium at
    all. `c.store_damage()` would still be needed if it were, so the want is
    recorded here rather than lost: this row is blocked on the source first
    and on that verb second. #878."""


@power(
    "i1045x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1045x1(c: Cast) -> None:
    """Necrotic resistance, walked through entirely -- no number printed,
    so no cap. Laid on the wielder, which is where an ignore lives."""
    c.ignore_resistance(
        None, DamageType.NECROTIC, on=c.me, until=When.ENCOUNTER,
        when=_weapon_damage,
    )


@power(
    "i1057x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    trigger="you take the total defence or second wind action",
    on=[Trigger(SecondWind, about_me, "you take your second wind"),
        Trigger(TotalDefence, about_me, "you take the total defence action")],
)
def i1057x1(c: Cast) -> None:
    """"All your defenses" is the four of them, and the card names the bonus
    an item bonus.

    Both printed actions, as two declared triggers -- `Power.on` takes a
    sequence. Total defence announces itself now, so the dropped half is
    written, and the two payouts are identical so the body need not ask
    which fired."""
    plus = c.enhancement
    for what in (AC, FORT, REF, WILL):
        c.bonus(what, plus, on=c.me, until=When.SONT, kind="item")


@power(
    "i1138x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1138x1(c: Cast) -> None:
    """The penalty lands on the enemy and gates on *its* attack. The attack
    context carries `ranged`; an area attack is read off the power's
    reach, since `ranged` is false for a close burst."""

    def gate(ctx: dict[str, Any]) -> bool:
        if ctx.get("ranged"):
            return True
        p = get(ctx.get("power") or "")
        return p is not None and p.reach is not None and p.reach.kind == "area_burst"

    def on_hit(ev: Hit) -> None:
        if not by_this("i1138x1")(c.world, c.me, ev):
            return
        c.penalty("attack", 2, on=ev.target, until=When.EONT, when=gate)

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i1150x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1150x1(c: Cast) -> None:
    """`c.as_ranged` is the wrong lever and f1841 measured why: it is a
    one-shot reach bonus, and standing it would stretch every melee swing
    with any weapon. The property is a write onto the weapon's own
    `thrown` and `properties`. See `_make_thrown`."""
    _make_thrown(c, 6, 12)


@power(
    "i1150p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you hit a Large or larger creature with an attack using this weapon",
    on=Trigger(Hit, _hit_big, "you hit a Large or larger creature", at_once=True, creature=True),
)
def i1150p1(c: Cast) -> None:
    """A free action after the blow has landed, so the extra damage is a
    second, flat application rather than a rider on the roll. Heroic
    number only."""
    foe = _struck(c)
    if foe is not None:
        c.flat(2, on=foe)


@power(
    "i1168x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1168x1(c: Cast) -> None:
    """`dtype` is resolved before the damage modifiers are summed, so the
    gate sees the type the blow actually comes out as."""
    c.bonus(
        "damage", 1, on=c.me, until=When.ENCOUNTER,
        when=_of_type(DamageType.LIGHTNING),
    )


@power(
    "i1252x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1252x1(c: Cast) -> None:
    """The thrown half is a write onto the weapon's own columns -- see
    `_make_thrown` -- and the recall is written.

    The old note stated the gap exactly and both halves of it are closed:
    `Item.was` records whose the weapon was, where `Item.by` is the creature
    that did the disarming, and `c.recall_weapon(within=)` reaches past the
    square `actions._picking_up` tests. #736.

    **`within=0`, which is any distance.** The card says "from up to a mile
    away"; the board is 24 squares wide, so a mile and no limit are the same
    thing here and inventing a number the card does not print would be
    worse. `f612`'s twenty is a real number and stays one.

    Gated on the class feature the card names, which `c.feat` answers --
    without it the item is a thrown weapon and nothing more. A **free
    action** rather than the minor `f612` prints: this is the item's own
    sentence and it names no cost, and `c.recall_weapon` is the same call
    either way."""
    _make_thrown(c, 5, 10)
    if c.feat("cf:swordmage-f0"):
        c.recall_weapon(within=0)


@power(
    "i1319p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with this weapon",
    on=Trigger(Hit, by_this("i1319p1"), "you hit an enemy with this weapon", creature=True),
)
def i1319p1(c: Cast) -> None:
    """`once=True` is "your next attack": a one-shot attack bonus is spent
    on the roll, which is the moment it is read."""
    foe = _struck(c)
    if foe is None:
        return
    c.bonus(
        "attack", 1, kind="power", on=c.me, until=When.ENCOUNTER, once=True,
        when=with_this(c, lambda ctx: ctx.get("target") == foe),
    )


@power(
    "i1348p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(3),
    target=NO_TARGET,
)
def i1348p1(c: Cast) -> None:
    """Turning difficult ground into normal ground is `c.floor` -- the one
    verb that lays passable footing over what is there. Sustain is dropped:
    the vegetation is destroyed, not held down."""
    c.floor(c.area(), until=When.ENCOUNTER, sustain=None)


@power(
    "i1359x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1359x1(c: Cast) -> None:
    """A skill bonus, but a real modifier rather than an inert row: skill
    mods are read under `skill:<name>`."""
    c.bonus(
        "skill:intimidate", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER
    )


@power(
    "i1376x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1376x1(c: Cast) -> None:
    """"You can" -- so it is offered, not forced."""

    def on_crit(ev: Hit) -> None:
        if ev.attacker == c.me and ev.critical and c.may("shift 1", who=c.me):
            c.shift(1)

    c.watch(Hit, on_crit, until=When.ENCOUNTER, waits=True)


@power(
    "i1376p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i1376p1(c: Cast) -> None:
    """1d6-3 is as often a penalty as a bonus, and the two are different
    calls: a penalty takes no kind, by the rule. `once=True` spends it on
    the roll it was declared before."""
    n = c.roll("1d6") - 3
    if n >= 0:
        c.bonus("attack", n, kind="power", on=c.me, until=When.EOT, once=True)
    else:
        c.penalty("attack", -n, on=c.me, until=When.EOT, once=True)


@power(
    "i1446x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1446x1(c: Cast) -> None:
    """An item bonus, so `kind="item"` -- and it therefore does not stack
    with another item bonus to damage, which is the printed rule."""
    c.bonus(
        "damage", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER,
        when=with_this(c, _bigger(c)),
    )


@power(
    "i1490x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1490x1(c: Cast) -> None:
    """Both halves are readable and the marker was stale.

    A guardian form is a **stance** -- `powers/warden/__init__.assume`
    writes it, labelled with the form row's own ref -- and `EffectApplied`
    announces every effect that lands, its `label` included. So the form
    going on is an event, and "while you're in *that* form" is the stance
    object itself: the bonus is hung on its `on_end`, which is how the
    class's own rows bind a modifier to a form.

    `PowerUsed` is the wrong seam here even though a feat uses it: it
    fires **before** the body, so the stance is not up yet and there is
    nothing to hang the bonus on."""

    def took_form(ev: EffectApplied) -> None:
        if ev.target != c.me:
            return
        row = get(ev.label)
        if row is None or row.cls != "warden" or Keyword.POLYMORPH not in row.keywords:
            return
        # Found by **label**, not by `Effects.stance_of`: that one returns
        # the first stance it happens to find, and the form is only
        # reliably the only one because `c.stance` ends the previous
        # first. Hanging the bonus on the wrong stance is silent, and the
        # bonus then outlives the form it was printed for.
        form = next(
            (e for e in c.world.effects.of(c.me) if e.label == ev.label), None
        )
        which = c.choose([FORT, REF, WILL], "which defence the form guards")
        if form is None or which is None:
            return
        held = c.bonus(which, 2, on=c.me, until=When.ENCOUNTER)
        if held is not None:
            form.on_end.append(
                lambda: c.world.effects.end(held, "the form ended")
            )

    c.watch(EffectApplied, took_form, until=When.ENCOUNTER)


@power(
    "i1505x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1505x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i1505p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(5),
    no_provoke=True,
    target=ONE_ALLY,
)
def i1505p1(c: Cast) -> None:
    c.bonus("attack", 2, kind="power", until=When.SONT)
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 2, kind="power", until=When.SONT)


@power(
    "i1561x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1561x1(c: Cast) -> None:
    """Adds to the amount one **named** healing row restores.

    Both halves now. `resolve.heal` announces `Healed` *before* the hit
    points go on and reads `amount` back off the event, so a listener may
    raise it; and `Healed.power` says which row healed, so the rise is
    narrowed to the one the card names. Ungated it would have fattened
    every heal the wielder ever gave.

    `window=Window.BEFORE`, like every other rider that changes a heal's
    amount: the resolve callback reads the number after the window.
    """
    plus = max(1, c.enhancement)

    def more(ev: Healed) -> None:
        if ev.source == c.me and c.healed_by(ev, ref="p1455"):
            ev.amount += plus

    c.watch(Healed, more, until=When.ENCOUNTER, window=Window.BEFORE,
            on=c.me, label=c.ref)


@power(
    "i1561p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(5),
    no_provoke=True,
    target=ONE_ALLY,
    keywords=[Keyword.HEALING],
)
def i1561p1(c: Cast) -> None:
    """The surge is spent but the amount is printed, so this is not
    `c.surge`: the ally spends and then regains a flat number. Heroic
    number only."""
    if c.may("spend a healing surge"):
        c.spend_surge(on=c.target)
        c.heal(5 + c.wis_mod)


@power(
    "i1568x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1568x1(c: Cast) -> None:
    """"An additional +1" and no type named, so untyped -- which is the
    difference between this and the item bonus two rows up."""
    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, when=with_this(c, _bigger(c)))


@power(
    "i1580x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1580x1(c: Cast) -> None:
    """"Never who is giving it" is stale. Cover is stored nowhere -- it is
    traced corner to corner at the moment of the attack -- so *which*
    creature casts it is asked the same way, by tracing the line once per
    candidate with that candidate as the only blocker. `_covering` is that
    walk and `f2070` already ships on it.

    Written as though every swing is this weapon's, which is this file's
    standing judgement: the attack context carries no weapon."""
    c.as_implement(only=("bard",), on=c.me)
    me = c.me

    def punish(ev: Any) -> None:
        if not by_this("i1580x1")(c.world, c.me, ev):
            return
        plus = c.enhancement
        if plus <= 0:
            return
        for blocker in _covering(c, ev.target):
            c.flat(plus, on=blocker, dtype=DamageType.THUNDER)

    c.watch(Hit, punish, on=me, until=When.ENCOUNTER, label=f"{c.ref} cover punished")


@power(
    "i1582x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1582x1(c: Cast) -> None:
    """Heavy thrown with a range, as a standing property of the weapon --
    two absolute writes onto the weapon in hand. See `_make_thrown`."""
    _make_thrown(c, 10, 20)


@power(
    "i1582p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(STR, vs=AC),
    thrown_by_hand=True,
)
def i1582p1(c: Cast) -> None:
    """Declared as a ranged attack with the weapon's own dice rather than
    routed through `c.basic(ranged=True)`, which would look for a ranged
    weapon the wielder does not have -- the whole point of the item. The
    spear staying in the target until the hold ends is bookkeeping with no
    mechanical consequence here."""
    if c.strike():
        c.damage(c.w(), c.str_mod)
        c.immobilized(until=When.SAVE_ENDS)


@power(
    "i1689x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1689x1(c: Cast) -> None:
    c.bonus(
        "damage", 1, on=c.me, until=When.ENCOUNTER,
        when=_of_type(DamageType.FIRE),
    )


@power(
    "i1771x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i1771x1(c: Cast) -> None:
    """Who is proficient with the weapon is a character-build fact, like a
    feat's prerequisite: `Weapon.proficiency` is already a column and the
    engine never asks whether the wielder was allowed to pick it up. So
    this is deliberately inert rather than unfinished."""
    c.note("i1771x1: proficiency with a simple weapon carries to this one")


@power(
    "i1771p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1771p1(c: Cast) -> None:
    """The marker was stale: `c.expend_row` is the half that was missing.

    A use is spent and the row never runs, which is exactly the price this
    card charges. The pair it buys back is chosen before anything is paid
    -- `c.expend_row` returns False when there is no use to spend, and a
    trade with nothing on the other side is not one the card offers.

    "Of up to the same level" is read off the row that was burned. An
    *attack* power is one with a printed `Attack` line, which is the
    column; `Power.is_attack` is a different question -- it asks whether
    the row aims at anybody, and a utility that buffs an ally does."""
    known = c.world.get(c.me, Powers)
    if known is None:
        return

    def encounter_attacks(word: Keyword) -> list[str]:
        out = []
        for ref in known.all:
            p = get(ref)
            if (
                p is not None
                and p.usage is ENCOUNTER
                and p.attack is not None
                and word in p.keywords
            ):
                out.append(ref)
        return out

    spendable = [r for r in encounter_attacks(Keyword.ARCANE) if not known.times(r)]
    spent = [r for r in encounter_attacks(Keyword.MARTIAL) if known.times(r)]
    if not spendable or not spent:
        return
    paid = c.choose(spendable, "which arcane power is given up")
    if paid is None:
        return
    priced = get(paid)
    if priced is None:
        return
    cap = priced.level
    back = [r for r in spent if (p := get(r)) is not None and p.level <= cap]
    if not back or not c.expend_row(paid):
        return
    chosen = c.choose(back, "which martial power comes back")
    if chosen is not None:
        c.restore_use(chosen)


@power(
    "i1793p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1793p1(c: Cast) -> None:
    """A power point out of nowhere, held until the end of your next turn.

    **Written on `c.gain_points(expiring=)`**, which is what the two
    previous markers were each reaching for. The note that asked for it
    had the shape exactly right: a regain refills what was spent and caps
    at the pool's maximum, where this point is created *over* the ceiling
    and ends on a named beat -- so a regain would give a character with a
    full pool nothing and one with a spent pool a permanent point, wrong
    in both directions. `expiring=` grants above the cap and takes back
    whatever is unspent when the clock runs out.

    `When.EONT` is the printed "until the end of your next turn", and
    `PowerPoints.spend` takes expiring points before pool points, so a
    character who augments anything at all spends this one first rather
    than letting it lapse beside a full pool.

    **The earmark is written.** The card says the point may be spent
    *only* to augment a psionic **attack** power, and a point in the
    pool carried no such tag -- `spend` took a count.
    `PowerPoints.temporary_for` is the word, `c.gain_points(only_for=)`
    writes it, `spend(purpose=)` consults it, and `dsl.affordable` --
    the reader that decides which augments are **offered** -- counts the
    point only for what it is for. Without that last half the menu would
    offer a utility augment the spend then reaches into the pool to pay
    for, which is the quieter half of the same error.

    One word for the whole temporary bucket rather than a mapping: one
    card narrows, and a dict would be a store with one key. `f3625`
    prints the same mechanism and takes the same word.
    """
    c.gain_points(1, expiring=When.EONT, who=c.me, only_for="attack")


@power(
    "i2008x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2008x1(c: Cast) -> None:
    if c.race_of(on=c.me) == "r4":
        c.as_implement(only=("warlock",), on=c.me)


@power(
    "i2008p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i2008p1(c: Cast) -> None:
    """The range half of casting a warlock spell through this bow.

    *"Use this power when you cast a ranged or area warlock attack spell.
    You cast the spell through your bow, replacing the spell's range with
    the range of your bow and gaining the bow's proficiency bonus to the
    attack roll."*

    **`c.cast_through()` was never the gap.** `dsl.reach_of` is "this
    row's range for this creature, reshape applied", and its own
    docstring names *"a bow feat making a melee power ranged"* among the
    cards it was built for. `c.reshape_area` is the writer.

    **The callable branches on the kind, which is why a literal could not
    say it.** `Ranged(n)` is `Range("ranged", n)`, so the distance is
    `size`; `AreaBurst(n, within)` puts the radius in `size` and the
    placement range in `within`. A ranged spell wants `size` replaced, an
    area spell wants `within`, and the burst's own radius has to survive
    either way.

    **`attack_only=True` is the printed word, and it is new.** The card
    says *"attack spell"*, and `cls` plus `kinds` do not say it --
    measured, 107 warlock rows of a ranged or area shape carry an attack
    and **12 do not**. Without it this row would reshape a warlock
    utility its card never mentions. #1580.

    Ended on the use it was bought for rather than at the encounter's
    end, which is `i2467p1`'s shape: the reshape is laid `ENCOUNTER` and
    a `PowerUsed` watch ends it on the first qualifying cast, so the
    daily pays once.

    **The proficiency half is written too**, through
    `c.lends_proficiency()`. `Cast._attack_bonus` adds
    `Weapon.proficiency` only when the row carries `Keyword.WEAPON`, so
    an implement spell never gets it -- which is right for every other
    card, and `Gear.lends_enhancement`'s note says the inverse case
    *"holds by construction"*. This card is the exception, so it is the
    same shape one field over, keyed by **ref** rather than group because
    the card names one object.

    Not gated on training, deliberately: the card *grants* the bonus, and
    a warlock casting through a bow is unlikely to be trained with bows,
    so gating it would make the clause inert for the very character the
    card is written for.

    **The audit board cannot pose this**, which is worth writing down
    before somebody reads the silence as a fault: it lays this item onto
    whatever weapon the character already carries -- a greataxe on the
    board measured -- so `c.my_weapon().ranged` is `None` and the row
    returns early. `chargen.treasure` honours the base through
    `_fits_base`; the audit board does not. `drivers.cast_through_a_bow`
    stages a bow instead.
    """
    bow = c.my_weapon()
    if bow is None or bow.ranged is None:
        return
    far = bow.ranged[0]

    def through_the_bow(r: Any) -> Any:
        if r.kind == "area_burst":
            return replace(r, within=far)
        return replace(r, size=far)

    held = c.reshape_area(
        through_the_bow,
        cls="warlock",
        kinds=("ranged", "area_burst"),
        attack_only=True,
        on=c.me,
        until=When.ENCOUNTER,
    )
    if held is None:
        return

    def spent(ev: Any) -> None:
        """End it on the cast it was bought for, not on being measured."""
        if getattr(ev, "actor", None) != c.me:
            return
        row = get(str(getattr(ev, "power", "")))
        if row is None or row.cls != "warlock" or row.attack is None:
            return
        if row.reach_of().kind not in ("ranged", "area_burst"):
            return
        # **Both halves, not only the reshape.** The card gives the range
        # and the proficiency to the same one spell, so a `spent` that
        # ended the reshape alone would leave the bow lending its
        # proficiency to every later implement attack of the encounter --
        # strictly better than print, and silent.
        for hold in (held, lent):
            if hold is not None:
                c.world.effects.end(hold, f"{c.ref}: spent")

    lent = c.lends_proficiency(bow.ref, on=c.me, until=When.ENCOUNTER)
    c.watch(PowerUsed, spent, until=When.ENCOUNTER, on=c.me, label=c.ref)



@power(
    "i2009x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2009x1(c: Cast) -> None:
    if c.race_of(on=c.me) == "r2":
        c.as_implement(only=("warlock",), on=c.me)


@power(
    "i2010x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2010x1(c: Cast) -> None:
    if c.race_of(on=c.me) == "r3":
        c.as_implement(only=("warlock",), on=c.me)


@power(
    "i2010p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.TELEPORTATION],
    trigger="you hit a target affected by your curse with this weapon",
    on=Trigger(Hit, both(by_this("i2010p1"), cursed_by_me), "you hit a cursed enemy",
               creature=True),
)
def i2010p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.teleport(1 + c.enhancement, who=foe)


def _melee_at_me(world: World, me: int, ev: Any) -> bool:
    """A melee attack aimed at this creature, by somebody else.

    Read off the rolling row's own range rather than off a keyword: a
    melee attack is one whose `Range.kind` is melee, and the card says
    nothing about what kind of power it is.
    """
    if getattr(ev, "target", None) != me:
        return False
    if getattr(ev, "attacker", None) == me:
        return False
    row = get(getattr(ev, "power", "") or "")
    reach = row.reach_of(getattr(ev, "branch", 0)) if row is not None else None
    return reach is not None and reach.kind == "melee"


@power(
    "i2019p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="an enemy makes a melee attack against you",
    on=Trigger(AttackRolled, _melee_at_me,
               "an enemy makes a melee attack against you"),
)
def i2019p1(c: Cast) -> None:
    """*"Make a melee basic attack against that enemy, with a power bonus
    on your attack roll equal to this weapon's enhancement bonus; if your
    result exceeds that of the attack roll against you, the enemy's
    attack misses. The melee basic attack you make to block your enemy's
    attack has no other effect and does not deal damage."*

    **Two of the three things the old note called missing were already
    here.** It said *"nothing compares one attack roll with another"* --
    `AttackRolled` carries `total` and `Cast.result` is the swing this
    row just made, so the comparison is two reads. And it said *"`c.cancel`
    is an interrupt's verb and the printed action is a reaction, so even
    the miss cannot be spelled"*: `c.hit_becomes(False)` is the verb for
    that and its own docstring is explicit that it works in **both**
    windows -- a row answering `AttackRolled` is earlier than the
    recompute, and `AttackResult.turned` is the flag `settle` reads so
    the write is not thrown away.

    What was genuinely missing is `c.basic(harmless=)`: the blow is
    rolled and lands and must deal nothing.

    **Declared on `AttackRolled`, which is the window that makes the card
    work.** `resolve.attack` announces it *before* `settle`, so a blow
    turned aside here never becomes a hit; a row answering the `Hit`
    would be turning a landed blow into a miss after the fact, which is a
    different sentence and a different set of riders.

    The bonus is a **power bonus**, which is the printed word and the
    one that decides whether it stacks with the enhancement already on
    the roll."""
    blow = c.trigger
    foe = getattr(blow, "attacker", None)
    if foe is None:
        return
    c.bonus("attack", c.enhancement, on=c.me, until=When.EOT,
            kind="power", once=True)
    c.basic(on=foe, harmless=True)
    # **The swing's result off the LOG, not off `c.result`.** `c.basic`
    # goes through `dsl.use`, which builds its own `Cast` -- so the
    # result of the blow this row just made is never written back here
    # and `c.result` is None. `AttackRolled` is the only event carrying
    # both the roller and the total.
    mine = next(
        (e for e in reversed(c.world.bus.log)
         if isinstance(e, AttackRolled) and e.attacker == c.me),
        None,
    )
    theirs = getattr(blow, "total", None)
    if mine is None or theirs is None:
        return
    if mine.total > theirs:
        c.hit_becomes(False, ev=blow)



@power(
    "i2054p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with this weapon",
    on=Trigger(Hit, by_this("i2054p1"), "you hit an enemy with this weapon", creature=True),
)
def i2054p1(c: Cast) -> None:
    """"Until you are no longer adjacent to it" is not a `When`, so the
    hold is laid for the encounter and a watch on movement ends it. Either
    creature moving can break the adjacency, which is why the watch is on
    `Moved` rather than on the target."""
    foe = _struck(c)
    if foe is None:
        return
    held = c.immobilized(on=foe, until=When.ENCOUNTER)
    if held is None:
        return

    def apart(ev: Moved) -> None:
        if not c.adjacent(foe):
            c.world.effects.end(held, "no longer adjacent")

    c.watch(Moved, apart, until=When.ENCOUNTER)


@power(
    "i2100x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2100x1(c: Cast) -> None:
    """"No ally is closer" is measured between two creatures, which
    `c.distance` cannot do -- it always starts at the caster."""

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        if foe is None:
            return False
        mine = query.distance_between(c.world, c.me, foe)
        return all(
            query.distance_between(c.world, a, foe) >= mine for a in c.allies()
        )

    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, when=gate)


@power(
    "i2108p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5, by_weapon=True, long=10),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(STR, vs=AC),
    thrown_by_hand=True,
)
def i2108p1(c: Cast) -> None:
    """Declared as a ranged attack rather than routed through
    `c.basic(ranged=True)`: the item exists precisely because the weapon
    has no thrown property, so looking for a ranged weapon finds nothing.
    The augment is read back off how many points were spent on this row."""
    extra = 1 if c.points_spent(c.ref) >= 2 else 0
    if c.strike():
        c.damage(c.w(1 + extra), c.str_mod)


@power(
    "i2125x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2125x1(c: Cast) -> None:
    """The card says *item* bonus and `c.initiative` carries no kind, so
    this one cannot be typed -- it would stack with another item bonus to
    initiative where the printed rule says the larger wins. Nothing reads
    an `"initiative"` modifier, so a typed `c.bonus` would be worse: it
    would be silently ignored rather than slightly too generous."""
    c.initiative(c.enhancement, on=c.me, kind="item")


@power(
    "i2125p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you score a critical hit with this weapon",
    on=Trigger(Hit, both(by_this("i2125p1"), _crit_by_me), "you score a critical hit"),
)
def i2125p1(c: Cast) -> None:
    """"Before the end of your turn" is what an extra action already
    means, so there is nothing further to hold."""
    c.extra_action(ActionType.MOVE, on=c.me)


@power(
    "i2150p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you attack an enemy with this weapon and miss",
    on=Trigger(Miss, by_this("i2150p1"), "you attack an enemy with this weapon and miss",
               creature=True),
)
def i2150p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    others = [e for e in c.within(5, of=foe, side="enemy") if e != foe]
    if others:
        c.basic(on=c.choose(others, "who the second shot goes to"), ranged=True)


@power(
    "i2169p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2169p1"), "you hit with the weapon"),
)
def i2169p1(c: Cast) -> None:
    c.penalty("attack", 2, on=_struck(c), until=When.SAVE_ENDS)


@power(
    "i2175p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2175p1"), "you hit with the weapon"),
)
def i2175p1(c: Cast) -> None:
    c.dazed(on=_struck(c), until=When.EONT)


@power(
    "i2503x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2503x1(c: Cast) -> None:
    c.bonus(
        "damage", 1, on=c.me, until=When.ENCOUNTER,
        when=_of_type(DamageType.COLD),
    )


@power(
    "i2528x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2528x1(c: Cast) -> None:
    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, when=with_this(c, _bigger(c)))


@power(
    "i2657x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2657x1(c: Cast) -> None:
    """`c.forces` lengthens every shove this creature makes, and its gate
    is handed `how` -- so "a power that slides" is sayable without also
    lengthening pushes and pulls, which the card does not grant."""
    c.forces(
        c.enhancement, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("how") == Forced.SLIDE,
    )

    def on_crit(ev: Hit) -> None:
        if by_this("i2657x1")(c.world, c.me, ev) and ev.critical:
            c.prone(on=ev.target)

    c.watch(Hit, on_crit, until=When.ENCOUNTER, waits=True)


@power(
    "i2657p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2657p1"), "you hit with the weapon"),
)
def i2657p1(c: Cast) -> None:
    c.slide(c.enhancement, on=_struck(c))


@power(
    "i2926x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2926x1(c: Cast) -> None:
    """The reach *can* be widened, and the dropped marker was wrong.

    `dsl.area_of` stretches a melee range by `Mods.total("reach", ctx)`
    and hands the gate a context carrying the row being measured, so an
    ordinary `c.bonus("reach", ...)` narrowed to rows whose `Range.from_`
    is the companion says this and only this -- the wielder's own reach is
    untouched.

    A printed "Melee spirit" is reach 1, so "within 2 squares of your
    spirit" is +1. The card states a distance rather than an increase, so
    a hypothetical Melee spirit 2 row would come out at 3; there is no
    such row, and a bonus is the only shape the modifier has."""
    c.as_implement(only=("shaman",), on=c.me)
    c.bonus("reach", 1, on=c.me, until=When.ENCOUNTER, when=_melee_spirit)


@power(
    "i2927x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2927x1(c: Cast) -> None:
    """*"When you use this weapon as an implement for a power that has a
    range of 'Melee spirit', you can choose to use your square as the
    origin square of the power."*

    **The gap was in `dsl.measured_from`, not in a missing verb.** A
    "Melee spirit" line is `Melee(1, from_="companion")`, and that
    function short-circuited on `from_` before it ever asked whether
    anything had been lent -- so a borrow filed against such a line was
    stored and never read. `c.cast_from(companion=True)` is the word that
    reaches it.

    **It filters both ways, which is the half the card depends on.** A
    borrow carrying `companion` answers a companion-measured line and
    **nothing else**, so this does not quietly move the origin of every
    ordinary melee swing its holder makes. `melee=True` is still wanted
    beside it: the printed range is a melee one, and which kinds may
    borrow is a separate question from whose square the line starts in.

    **`optional`, because the card says *"you can choose"*.** The spirit
    stays the default -- `measured_from` still answers it -- and
    `dsl.origins` offers the shaman's own square as a second entry, so
    the choice is made per attack at the menu rather than taken once by
    the item. A plain borrow would have replaced the spirit for as long
    as it was held, which is a different and stronger sentence.

    The lender is the **caster itself**, which is the unusual shape here
    and the exact one the card names: the relation is filed from the
    holder to the holder, and the board-and-sight proviso in
    `dsl._lenders` is trivially true of one's own square.

    `c.as_implement` is the other printed half and is unchanged."""
    c.as_implement(only=("shaman",), on=c.me)
    c.cast_from(
        c.me, optional=True, companion=True, melee=True,
        until=When.ENCOUNTER,
    )


@power(
    "i3011x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3011x1(c: Cast) -> None:
    """Skill modifiers are read under `skill:<name>`, so the Stealth
    penalty is an ordinary one."""
    c.as_implement(only=("bard",), on=c.me)
    plus = c.enhancement

    def on_hit(ev: Hit) -> None:
        if by_this("i3011x1")(c.world, c.me, ev):
            c.penalty("skill:stealth", plus, on=ev.target, until=When.EONT)

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i3011p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3011p1(c: Cast) -> None:
    """The entry condition is back: the bus log is the tally.

    The clause was dropped as a fact about a creature the row does not
    name, and that is the wrong way round -- the row need not name the
    target, because `c.ignore_cover` takes a `when` and the attack
    context carries `target`. So the question is asked when the modifier
    is read, against whoever is actually being shot at, which is the
    moment the card means.

    `once=True` is "your next attack roll"; `c.ignore_cover` waives cover
    as well as concealment, which is wider than printed and the only
    shape the verb has."""
    me = c.me
    c.ignore_cover(
        on=me, until=When.EONT, once=True,
        when=lambda ctx: ctx.get("target") is not None
        and _hit_already(c.world, me, ctx["target"]),
    )


@power(
    "i3060p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy bloodies you",
    on=Trigger(Bloodied, about_me, "an enemy bloodies you"),
)
def i3060p1(c: Cast) -> None:
    """`Bloodied` names its subject `actor`, so the predicate reads that
    and nothing else."""
    allies = c.within(5, side="ally")
    if not allies:
        return
    helper = c.choose(allies, "who takes the free attack")
    if helper is None:
        return
    # `on=` too -- see `#1404`. This is a `target=SELF` row, so `on=`
    # defaults to the bearer and the granted attack landed on the very
    # creature the trigger just bloodied. Adjacency is the helper's, not
    # the bearer's.
    beside = c.within(1, of=helper, side="enemy")
    if not beside:
        return
    c.grant_attack(helper,
                   on=c.choose(beside, f"{c.ref}: who they hit"))


@power(
    "i3069x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3069x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i3069p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you attack an enemy with a bard attack power using this weapon",
    on=Trigger(Hit, both(by_this("i3069p1"), _bard_power), "you attack with a bard power",
               creature=True),
)
def i3069p1(c: Cast) -> None:
    """The class gate is back: `Hit` carries `power`.

    It was dropped as a question no predicate could ask, and the event has
    named the row that landed it all along -- `by_melee` and `by_keyword`
    read the same field. `Power.cls` is the column, so "a bard attack
    power" is one lookup.

    The bonus is aimed at one enemy, which the attack context carries as
    `target`."""
    foe = _struck(c)
    if foe is None:
        return
    for ally in c.within(5, of=foe, side="ally"):
        c.bonus(
            "attack", 2, kind="power", on=ally, until=When.EONT,
            when=lambda ctx: ctx.get("target") == foe,
        )


def _my_odd_roll(world: World, me: int, ev: Any) -> bool:
    """An odd natural on this creature's own attack roll.

    The card's trigger is *"your chaos burst feature would give you a
    saving throw"*, and that feature's own condition is this: it watches
    `AttackRolled` and branches on `natural % 2`. Read here rather than
    waited for, because the throw is what is being declined -- a refusal
    armed after it has been rolled is too late.
    """
    return (getattr(ev, "attacker", None) == me
            and getattr(ev, "natural", 0) % 2 == 1)


@power(
    "i3074p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="your chaos burst feature would give you a saving throw "
            "because of an odd attack roll",
    on=Trigger(AttackRolled, _my_odd_roll,
               "you roll an odd number on an attack roll"),
)
def i3074p1(c: Cast) -> None:
    """*"Use this power when your chaos sorcerer chaos burst feature
    would give you a saving throw because of an odd attack roll. You can
    forgo the saving throw to deal extra damage equal to the weapon's
    enhancement bonus to the first target of the attack."*

    **The feature is modelled and the refusal is where the gap was.**
    `powers/sorcerer/souls._chaos_burst` watches `AttackRolled` and, on
    an odd natural, calls `c.save(on=me)`.

    `c.forgo_save` is that refusal: a one-shot interrupt on
    `SavingThrow`, which is a `Decision` whose cancel `durations.save`
    already honours -- *"a cancelled save never happened: the effect
    stays and nothing escalates, where a failed one worsens"*. That is
    the distinction the card turns on, and `c.unsave` is the wrong verb
    for it: failing a throw spends the effect's chance.

    **The trigger is the attack roll, not the throw**, because the throw
    is what is being declined: the refusal has to be standing before the
    feature rolls it. `AttackRolled` in the `BEFORE` window is the one
    moment that is true, and the odd natural is the card's own
    condition.

    **`c.damage(0, c.enhancement)`, and the bare call this used to make
    was right until `#1226`.** The note read: *"That verb adds
    `self._enhancement()` to every blow it deals, so
    `c.damage(c.enhancement)` pays the bonus twice -- measured: a +1
    weapon dealt 2, and raising it to +3 dealt 6 where the card says 3.
    The floor of a bare call is exactly the enhancement."* Every word of
    that was true of the engine it was written against.

    Camille's ruling on `#1226` removed the implicit half: *"If using a
    weapon with a weapon power, apply the bonus ... Otherwise, no
    bonus!"*, and this row declares **no keywords at all**, so
    `_enhancement_of` now answers 0 for it. A bare call therefore dealt
    **nothing** -- caught by `drivers.save_declined_not_failed`, which
    read `0 -> 0` where it wanted a difference.

    **And `c.flat`, not a zero-dice `c.damage`.** `lint.py`'s `#1225`
    gate refuses the latter and is right about why: a `c.damage` with no
    dice pays its bonus *plus* the wielder's enhancement, so the verb
    carries an implicit term this clause does not print. `c.flat` is the
    verb for a bare quantity, which is exactly what *"extra damage equal
    to the weapon's enhancement bonus"* is -- and `#1225`'s content
    question, asked of this very row, is answered *bare quantity*.

    So the number has to be asked for, and `c.enhancement` is the right
    reader rather than a second spelling of the old behaviour: it is *"the
    plus of the magic item **this row belongs to**"*, matched on
    `Weapon.item`, where the implicit bonus took whatever was in hand. A
    character carrying this axe and a magic bow gets the axe's plus, which
    is what *"the weapon's enhancement bonus"* means on a weapon's own
    card.

    `c.target` is the first target of the attack -- the one this row's
    trigger carries, which is what *"the first target"* comes to on a row
    used in answer to a single roll."""
    roll = c.trigger
    foe = getattr(roll, "target", None)
    if foe is None or getattr(roll, "natural", 0) % 2 == 0:
        return
    c.forgo_save(on=c.me, until=When.EOT)
    c.flat(c.enhancement, on=foe)


@power(
    "i3103x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3103x1(c: Cast) -> None:
    """A critical takes the target's resistances away until it saves.

    The marker was stale twice over. `c.resistances` reads back what a
    creature shrugs off, by type -- its own docstring says it exists for
    "the target loses that resistance" -- and a **negative** amount to
    `c.resist` stays arithmetic rather than taking the highest, which is
    the subtraction. The hold puts back exactly what it took when the
    save lands.

    One call per type it actually has, because the delta differs per
    type; a blanket negative would drive every other type below zero and
    turn a resistance into a vulnerability."""

    def on_crit(ev: Hit) -> None:
        if ev.attacker != c.me or not ev.critical:
            return
        taken = [c.resist(-amount, dtype, on=ev.target)
                 for dtype, amount in c.resistances(on=ev.target).items()]
        if not taken:
            return
        # One hold and one save, however many kinds went.
        bare = c.effect(f"{c.ref}: resistances lost", on=ev.target)
        for hold in taken:
            if bare is not None and hold is not None:
                bare.on_end.append(lambda e=hold: c.end_effect(e, why="saved"))

    c.watch(Hit, on_crit, until=When.ENCOUNTER)


@power(
    "i3103p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3103p1(c: Cast) -> None:
    """Sorcerer powers ignore every resistance for the rest of the fight,
    within 10 squares. The distance is asked per blow rather than once,
    because the enemy moves."""

    def near_sorcery(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        foe = ctx.get("target")
        return (
            p is not None and p.cls == "sorcerer"
            and foe is not None and c.distance(foe) <= 10
        )

    c.ignore_resistance(
        None, on=c.me, until=When.ENCOUNTER, when=near_sorcery
    )


@power(
    "i3140x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i3140x1(c: Cast) -> None:
    """Stowing, a command word and a weapon that cannot be found on a
    search. Nothing here touches a fight, so it is inert by choice."""
    c.note("i3140x1: stowed, the weapon cannot be found or taken, and comes back to hand on a word")


@power(
    "i3156x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3156x1(c: Cast) -> None:
    """Both halves land. Waiving the long-range penalty is a verb; the +10
    is a write onto this weapon's own column, which `c.weapon_dice` is the
    precedent for. The base item here may be thrown rather than fired, so
    `_longer_range` pushes whichever of the two fields is filled."""
    c.ignores_long_range(on=c.me, until=When.ENCOUNTER)
    _longer_range(c, long=10)


@power(
    "i528x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i528x1(c: Cast) -> None:
    """The attack context carries `opportunity`, so this is one gate and
    not a guess at which row an opportunity attack happens to be."""
    c.bonus(
        "attack", 2, kind="item", on=c.me, until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: bool(ctx.get("opportunity"))),
    )


@power(
    "i581x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i581x1(c: Cast) -> None:
    """Both halves land, and the gate `c.maximise` lacks is not needed.

    It was dropped because `c.maximise` takes no `when` and an ungated
    one maximises every swing. But `c.maximise` is already a **one-shot**
    -- it tops up the next roll and spends itself -- so arming it at the
    moment the swing is declared at an object is the same sentence with
    no gate at all. `AttackDeclared` carries `target` and is announced
    before the roll; "an object" is `c.scenery`, as it is one row up.

    `until=When.EOT` is the cleanup for a swing that misses and rolls no
    damage to top up."""

    def at_an_object(ev: AttackDeclared) -> None:
        if by_this("i581x1")(c.world, c.me, ev) and ev.target in c.scenery():
            c.maximise(on=c.me, until=When.EOT)

    c.watch(AttackDeclared, at_an_object, until=When.ENCOUNTER, window=Window.BEFORE)
    c.bonus(
        "damage", 2, kind="item", on=c.me, until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: ctx.get("target") is not None
                       and "animate" in c.kinds_of(on=ctx["target"])),
    )


@power(
    "i696p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with this weapon",
    on=Trigger(Hit, by_this("i696p1"), "you hit with this weapon", at_once=True),

)
def i696p1(c: Cast) -> None:
    """The wielder pays the whole allowance rather than choosing a smaller
    one: the trade is always worth at least double. The self-damage is
    dealt flat and resistance still eats it, so a resistant wielder gets
    the payout cheap -- which is the clause that could not be written."""
    foe = _struck(c)
    if foe is None:
        return
    cost = c.enhancement
    held = c.held(on=c.me)
    two_handed = bool(held) and held[0].two_handed
    # **Only the wielder's half.** "This damage cannot be reduced or
    # prevented in any way" is printed about the price, not about what the
    # target takes -- and the target takes double what the wielder paid, so
    # resisting the cost would double the profit.
    c.flat(cost, on=c.me, unpreventable=True)
    c.flat(cost * (3 if two_handed else 2), on=foe)


# -- level 3 ----------------------------------------------------------------


@power(
    "i1120x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1120x1(c: Cast) -> None:
    """Rides on a class feature firing -- and the feature's own trigger is
    an event, so the row does not need the feature to announce itself.

    The marker was right that nothing says "a trait became true". It was
    wrong that this row needed one: the feature it names is the dragon
    soul's half of `cf:sorcerer-f0`, whose printed trigger is *the first
    time you are bloodied in an encounter*, and `Bloodied` names its
    subject `actor`. So the condition is "the wielder has that feature on
    that build" plus the same event, with the same once-a-fight latch the
    feature keeps -- kept here rather than `once=True` on the watch,
    because a bloodied ally is not this sentence.

    "Melee and close attacks" is read off the row's range line, the way
    `by_melee` reads it: the attack context's `ranged` is false for a
    close burst as well as for a swing, so it cannot tell the two
    from an area attack on its own."""
    me = c.me
    # `c.feat`, not `c.knows`: a feature is an ordinary row in
    # `Powers.known` and `c.feat` asks the caster's own list, where
    # `c.knows` answers with whoever on the board has it first -- an ally
    # sorcerer would have armed this dagger for a fighter.
    if not (c.build("dragon") and c.feat("cf:sorcerer-f0")):
        return
    done: list[bool] = []

    def in_reach(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power") or "")
        return p is not None and p.reach_of(ctx.get("branch", 0)).kind in (
            "melee", "close_burst", "close_blast",
        )

    def on_blood(ev: Bloodied) -> None:
        if ev.actor != me or done:
            return
        done.append(True)
        c.bonus("attack", 1, kind="item", on=me, until=When.EONT, when=in_reach)

    c.watch(Bloodied, on_blood, until=When.ENCOUNTER, on=me)


@power(
    "i1139p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1139p1(c: Cast) -> None:
    """Whoever this weapon attacks next, so nobody is picked when the action is spent."""
    first: list[int] = []

    def swung(ev: AttackRolled) -> None:
        if not first and by_this("i1139p1")(c.world, c.me, ev):
            first.append(ev.target)

    c.gains_advantage(
        with_this(c, lambda ctx: not first or ctx.get("target") == first[0]),
        until=When.EOT, on=c.me,
    )
    c.watch(AttackRolled, swung, until=When.EOT, on=c.me)


@power(
    "i1155x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1155x1(c: Cast) -> None:
    """Two conditions in one gate: the attack has to be an opportunity one
    and the wielder has to still have a point. The second is asked when
    the modifier is read, which is the moment the card means."""
    c.bonus(
        "attack", 2, kind="item", on=c.me, until=When.ENCOUNTER,
        when=with_this(
            c, lambda ctx: bool(ctx.get("opportunity")) and c.points() >= 1),
    )


@power(
    "i1295x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1295x1(c: Cast) -> None:
    """"Any forced movement effect", so no gate: pushes, pulls and slides
    alike."""
    c.forces(1, on=c.me, until=When.ENCOUNTER)


@power(
    "i1300p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE],
)
def i1300p1(c: Cast) -> None:
    """Rewrites the next ranged basic attack into a burst 1 centred on the
    target, against Reflex, dealing ongoing fire instead of its normal
    damage. `c.widen_areas` grows an area a power already **has** and
    returns 0 for a single-target row; `c.area_origin` moves where an area
    is centred, which is only useful once there is one.

    **Re-pointed off `c.next_attack_becomes()`, which was two mechanisms.**
    Three rows sharing that symbol wanted a *retype* narrowed by keyword,
    source and one use, and those landed in #711. This row and `i2878p1`
    want an edit to the shape, the defence and the damage of an attack not
    yet declared -- one symbol for the three together, because they are one
    printed sentence and splitting them would be the same mistake again.

    **Written on `c.becomes_burst`, which is that one symbol.** The three
    edits go through the three doors that already existed --
    `c.reshape_area`, `c.attacks_defence` and `c.pre_empt` -- and what the
    verb adds is the shared gate (this creature's own ranged basic attack
    ref, not the engine's generic one) and the one-shot that lifts all three
    on the use rather than only on the clock.

    The burst stays 1: the card's `burst 2` and `burst 3` lines are Level 14
    and 24, which is out of band.

    `c.ongoing` defaults to `When.SAVE_ENDS`, which is what the card prints,
    so the duration is not restated here. It replaces the damage rather than
    adding to it -- the whole of "instead of normal damage" -- and that is
    what the `damage=` callable is: the clause `_ranged_basic` now reads
    through `c.instead_of("damage", ...)`. #712."""
    c.becomes_burst(
        1,
        vs=Defense.REF,
        damage=lambda using: using.ongoing(5, DamageType.FIRE),
    )


@power(
    "i1318p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make an attack with this weapon that targets AC",
    on=Trigger(
        AttackDeclared, both(by_this("i1318p1"), _vs_ac_by_me),
        "you attack with this weapon against AC",
        window=Window.BEFORE,
    ),
)
def i1318p1(c: Cast) -> None:
    """Moves the triggering attack onto Fortitude and adds 1d6.

    **The window is the whole of it.** This row's trigger already
    declares `window=Window.BEFORE`, so its body runs before
    `resolve.roll` reads `vs` off the event -- which is why setting the
    field here lands where an ordinary listener's would not. #509.
    """
    c.retarget_defence(FORT)
    c.bonus("damage", 0, dice="1d6", on=c.me, until=When.EOT, once=True)
