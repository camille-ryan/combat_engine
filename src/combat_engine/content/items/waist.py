"""Waist-, ring- and ammunition-slot magic items, heroic tier.

Nothing here declares an item. The level, the price, the slot, the ladder
and the enhancement bonus are columns in `game.db` and are laid on by
`engine/equipment.py` -- which writes a worn item's modifiers straight into
`Mods` so they survive the end of a fight. What is written here is only the
part that needs a body, and a property's *own* bonus is an ordinary
`c.bonus` with an encounter duration, because a trait is re-armed at the
start of every fight.

Four judgements run through the file.

* **Ammunition is drawn and spent by `engine/ammunition`.** A piece goes
  from `Gear.quiver` when a ranged weapon attack is declared and the
  item's ref rides all four attack events, so `_ammo_hit` is the cheap
  filter -- a shot of mine that drew *something* -- and `c.ammunition()`
  in the body is the exact one, because only the body knows which item
  its row belongs to. Each declares `no_provoke=True`: the rider needs a
  ranged reach to name the creature that was shot, and without it every
  such rider opened a second opportunity window for the one shot.
* **A property that answers a printed trigger is `action=ActionType.NONE`
  with the trigger declared**, not a trait holding a `c.watch`. The
  dispatcher costs nothing for a no-action row and `Triggers._at` aims a
  single-target enemy row answering your own `Hit` at the creature you hit,
  which is what "that enemy" means. A trait is kept for the properties that
  are standing modifiers, and for the two that are both.
* **A saving throw and a skill check are announced before they are acted
  on**, so "+2 to the saving throw" and "treat the check as a natural 20"
  are written onto the event. `SavingThrow` carries no damage type, so
  "against ongoing *poison*" cannot be told from any other save.
* **A healing surge value is a quarter of maximum hit points plus
  modifiers**, read through `query.surge_value`. A card raising one is
  `c.bonus("surge_value", n)` like any other standing number.
* **A defence is read again once an interrupt window closes**, so "use X in
  place of your Fortitude" is the difference between the two written as a
  modifier to Fortitude, gated on the one attacker. `AttackRolled.defence`
  is the Fortitude the attack was actually measured against, so the
  difference is exact rather than recomputed without the attack's context.

Paragon and epic lines (`Level 11:`, `Level 15 or 20:`) are out of scope;
the heroic number is the one written.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    WILL,
    ActionType,
    Attack,
    AttackDeclared,
    AttackRolled,
    Cast,
    CloseBurst,
    Condition,
    DamageRolled,
    DamageType,
    Defense,
    Dropped,
    ForcedMove,
    Health,
    Hit,
    Ident,
    InitiativeRolled,
    Keyword,
    Melee,
    Miss,
    MoveStart,
    Position,
    Ranged,
    SavingThrow,
    SecondWind,
    SkillCheck,
    Square,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    World,
    both,
    by_me,
    by_melee,
    by_ranged,
    get,
    my_check,
    power,
    spread,
    targets_me,
    would_hit_me,
)
from combat_engine.engine.components import Conjuration
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.grid import STEPS
from combat_engine.engine.query import squares, struck_with

ITEM = "item"


# -- shared reading of the board --------------------------------------------


def _free_near(c: Cast, of: int) -> Square | None:
    """An unoccupied square beside somebody, for a "to" clause."""
    pos = c.world.get(of, Position)
    if pos is None:
        return None
    for sq in sorted(spread({pos.square}, 1)):
        if sq != pos.square and c.world.grid.occupant(sq) is None:
            return sq
    return None


def _boost_save(c: Cast, amount: int) -> bool:
    """Add to the saving throw being answered, and read the outcome back.

    `c.reroll_save` is the only saving-throw verb and it replaces the die;
    a printed "+2 bonus to the saving throw" wants the die kept. The event
    is announced before it is acted on, so the total is rewritten here the
    way `SkillCheck` is rewritten by `c.boost_check`.
    """
    ev = c.trigger
    if not isinstance(ev, SavingThrow):
        return False
    ev.bonus += amount
    ev.saved = ev.natural + ev.bonus >= 10
    return True


def _weapon_damage(ctx: dict[str, Any]) -> bool:
    """Gate: this damage came from a weapon power."""
    row = get(ctx.get("power") or "")
    return row is not None and Keyword.WEAPON in row.keywords


def _typed_nonweapon(ctx: dict[str, Any]) -> bool:
    """Gate: typed damage from something that is not a weapon attack."""
    if ctx.get("dtype") in (None, DamageType.UNTYPED):
        return False
    row = get(ctx.get("power") or "")
    return row is None or Keyword.WEAPON not in row.keywords


def _poison_save(ctx: dict[str, Any]) -> bool:
    """Gate: the effect this save is against is ongoing poison damage."""
    return ctx.get("dtype") is DamageType.POISON


def _took_typed_nonweapon(world: World, me: int, ev: Any) -> bool:
    if getattr(ev, "target", None) != me:
        return False
    if getattr(ev, "dtype", DamageType.UNTYPED) is DamageType.UNTYPED:
        return False
    row = get(getattr(ev, "detail", "") or "")
    return row is None or Keyword.WEAPON not in row.keywords


def _hurt_by_enemy(world: World, me: int, ev: Any) -> bool:
    from combat_engine.engine import query

    who = getattr(ev, "source", None)
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "amount", 0) > 0
        and who is not None
        and who != me
        and query.team(world, who) is not query.team(world, me)
    )


def _would_drop_me(world: World, me: int, ev: Any) -> bool:
    """This blow, as rolled, takes me to 0 hit points or fewer."""
    health = world.get(me, Health)
    return (
        getattr(ev, "target", None) == me
        and health is not None
        and health.hp - getattr(ev, "amount", 0) <= 0
    )


def _my_poison(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "dtype", None) is DamageType.POISON
    )


def _natural_20_initiative(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "actor", None) == me and getattr(ev, "rolled", 0) == 20


def _ammo_hit(world: World, me: int, ev: Any) -> bool:
    """A ranged attack of mine that drew a piece of magic ammunition.

    Loose on purpose: the dispatcher hands a predicate `(world, me, ev)`
    and never the ref of the row being offered, so *which* quiver the
    shot came out of cannot be asked here. `c.ammunition()` asks it in
    the body, where the row knows what item it is -- so this is the
    cheap filter and that is the exact one, and a wielder carrying two
    kinds of magic arrow has each property answering only its own.
    """
    return (
        by_me(world, me, ev)
        and by_ranged(world, me, ev)
        and bool(getattr(ev, "ammo", ""))
    )


def _at_target(foe: int) -> Any:
    """Gate a modifier on which creature is being attacked."""

    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") == foe

    return gate


#: Minion-ness by stat-block ref. `load` goes to sqlite every call and these
#: are read from a modifier gate, which is once per defence.
_MINION: dict[str, bool] = {}


def _minion(c: Cast, who: int | None) -> bool:
    """Is that creature a minion?

    `c.is_kind` reads the `keywords`, `kind` and `origin` columns and
    minion-ness is none of those -- it is its own column, and 383 stat
    blocks carry it while only some of them also print it as their role.
    So the block is read the way `c.kinds_of` reads one.
    """
    ident = c.world.get(who, Ident) if who is not None else None
    ref = ident.ref if ident is not None else ""
    if not ref.startswith("m"):
        return False
    if ref not in _MINION:
        from combat_engine.content.loader import load

        try:
            _MINION[ref] = bool(load(ref).row["minion"])
        except Exception:  # a ref with no stat block is nobody's minion
            _MINION[ref] = False
    return _MINION[ref]


def _flanker_hits_me(world: World, me: int, ev: Any) -> bool:
    from combat_engine.engine import query

    foe = getattr(ev, "attacker", None)
    return (
        getattr(ev, "target", None) == me
        and foe is not None
        and query.flanked_by(world, me, foe)
    )


def _ongoing_poison_save(world: World, me: int, ev: Any) -> bool:
    """A save against ongoing poison damage.

    `SavingThrow.against` is `str(effect)`, and an effect carrying a burn
    prints "ongoing N <type>" inside it -- so the damage type is on the
    event after all, spelled rather than typed.
    """
    against = getattr(ev, "against", "")
    return (
        getattr(ev, "actor", None) == me
        and "ongoing" in against
        and DamageType.POISON.value in against
    )


def _would_hit_my_fort(world: World, me: int, ev: Any) -> bool:
    result = getattr(ev, "result", None)
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "vs", None) is Defense.FORT
        and bool(result and result.hit)
    )


def _stand_in_for_fort(c: Cast, value: int) -> None:
    """Put `value` in place of Fortitude for the attack being interrupted.

    The defence is re-read once this window closes, so the swap is the
    difference written as a modifier -- gated on the one attacker and gone
    at the end of the turn, because a modifier is the only thing that
    reaches the second reading. Untyped: the card prints no bonus at all.
    """
    ev = c.trigger
    foe = getattr(ev, "attacker", None)
    was = getattr(ev, "defence", None)
    if foe is None or was is None:
        return
    c.bonus(FORT, value - was, on=c.me, until=When.EOT,
            when=lambda ctx: ctx.get("attacker") == foe)


def _plus(c: Cast) -> int:
    """The item's enhancement, never below 1: "1d6 per plus" on a piece of
    ammunition whose plus has been decayed away still rolls something."""
    return max(1, c.enhancement)


# == waist ==================================================================


@power("i650x1", level=1, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i650x1(c: Cast) -> None:
    """"Heal checks made to aid you gain a +2 item bonus."

    **The bonus rides on somebody else's check**, and only when that check
    is aimed at the wearer -- which is why it is `AID_RECEIVED` rather than
    `AID_CHECK`. The two symbols are the same number read from opposite
    ends: `AID_CHECK` is what the aider brings, this is what the creature
    being helped brings, and `c.aid_another` adds them because a feat's
    untyped +5 and an item's +2 are different printed types.

    Gated on the skill, because the card names one. The `Level 11:` and
    `Level 21:` lines are out of scope.
    """
    from combat_engine.engine.cast import AID_RECEIVED

    c.change_amount(AID_RECEIVED, 2, on=c.me, until=When.ENCOUNTER,
                    when=lambda ctx: ctx.get("skill") == "heal")


@power("i1897x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1897x1(c: Cast) -> None:
    """Carrying capacity: normal load, heavy load and drag load are not
    weighed anywhere on a board."""


def _raging(c: Cast, who: int) -> bool:
    """Is a rage standing on this creature?

    An effect's label is the ref of the row that laid it, so
    `durations.keywords_of` reads that row's keywords back -- and the rage
    rows do carry `Keyword.RAGE`. The older note here said they had no word
    for it, which was the reason the gate was left out.
    """
    return any(
        Keyword.RAGE in keywords_of(eff.label)
        for eff in c.world.effects.of(who)
        if not eff.ended
    )


@power("i2131x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2131x1(c: Cast) -> None:
    """A death save is an ordinary `SavingThrow` with `against="death"`,
    announced before it is read back, so the bonus is written onto it.

    **Both halves of the gate are written now.** The old marker named an
    event that does not exist; the drop is `Dropped`, which does, and
    "while raging" is `keywords_of` off the holds standing on the wearer --
    asked at the drop, because that is the moment the card names.

    `once=` on the watch is not the "first death saving throw": it spends a
    watch only when the handler *did* something the log or the effect list
    can see, and this handler rewrites a field on the event and emits
    nothing -- so the hold was never spent and the bonus was paid on every
    death save. The latch is explicit instead."""
    me = c.me
    armed: list[str] = []

    def went_down(ev: Dropped) -> None:
        if ev.actor == me and not armed and _raging(c, me):
            armed.append("armed")

    def death_save(ev: SavingThrow) -> None:
        if ev.actor != me or ev.against != "death" or armed != ["armed"]:
            return
        armed.append("spent")
        ev.bonus += 4
        ev.saved = ev.natural + ev.bonus >= 10

    c.watch(Dropped, went_down, until=When.ENCOUNTER)
    c.watch(SavingThrow, death_save, until=When.ENCOUNTER)


@power("i654x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i654x1(c: Cast) -> None:
    """`query.surge_value` reads `Mods.total`. Paragon steps are out of
    scope; this is the heroic +1."""
    c.bonus("surge_value", 1, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i3523x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3523x1(c: Cast) -> None:
    """Raises the regeneration a class feature hands out.

    **Re-pointed twice, and the second obstacle is now the only one.** This
    waited on `c.class_feature()`, then on `chargen.CLASSES.vampire`
    because the class was out of scope. `#599` put the class in scope on
    Camille's ruling -- `chargen.CLASSES` holds 26 and `class_feature`
    carries 26 `cf:vampire-*` rows -- so that premise is gone.

    **Re-pointed a third time, and the obstacle it had been kept on is not
    one.** The symbol was `c.regeneration(adds_to=)`, on the ground that
    *"`c.regeneration` lays a second, separate heal rather than adding to
    an existing feature's number"*. That sentence is true about
    `c.regeneration` -- its seven parameters are `amount`, `until`, `on`,
    `while_bloodied`, `unless`, `unless_struck_by`, `unless_damaged_by`,
    and none of them reaches a regeneration already standing -- and it is
    **the wrong verb to be asking**. "The number another row hands out,
    raised from outside" is `c.change_amount` with `c.amount_for` as its
    read half, which is the tree's one answer to this whole shape: seven
    rows raise `MANOEUVRE_AID` that way, and `f3788` in `feats/general_s.py`
    records the same conclusion for an altitude ceiling -- *"this is the
    `c.change_amount` / `c.amount_for` pair and not a facility gap"*.

    The relative form is sayable too, which was the one thing left to
    doubt: `c.change_amount` takes an `int`, so "increases by 1" needs the
    printed default to add to -- and `feats/general_s.f3791` writes exactly
    that, `EMPOWERMENTS + 1` off the constant the feature itself passes to
    `c.per_day_left`. A feature publishing its printed number as a
    constant is the arrangement, not a gap.

    So **nothing in the engine is missing and the wait is the row**:
    `cf:vampire-f3` is a ref in `game.db` and no content row declares it.
    Grepped tree-wide -- the only mention of a `cf:vampire-*` ref anywhere
    in `content/` was a constant in `feats/general_r.py` for this same
    absence, which was the tree's own convention for naming it.

    **Both halves of that are now out of date, which the paragraph below
    says for this row and this says for the other.** The constant is
    gone: it was `UNDECLARED_CLASS_FEATURE`, it held `cf:vampire-f0` --
    a ref `f3626`'s card never mentions -- and `f3626` now carries an
    inline `dropped=("cf:vampire-f1", "chargen.class_surges")` instead.
    Two of its three named features are declared, so "the family is one
    gap" stopped being true of it. #1577.

    **Named as this feature and not as the family.** That constant pointed
    at the family because all 26 were undeclared and "the family is one
    gap" for them. It is not one gap for this row: there is
    nothing here to raise until *this* feature's regeneration exists, and
    pointing at a sibling would report the item ready the day an unrelated
    one lands -- which is `_one`'s own doctrine ("a declared row is not a
    written one... there is nothing to take a chunk out of until the
    sibling is written"), read the other way round. It resolves in both
    directions today: a `cf:`-prefixed token goes through `declared()` and
    counts as arrived only when the row is declared **and** finished.

    What the author who writes `cf:vampire-f3` owes this row is one line:
    its regeneration amount read through `c.amount_for`, not written as a
    literal. A `c.change_amount` against a body that hard-codes its number
    is a modifier nothing consults, which the verb's own docstring calls
    this component's commonest bug.

    ## Written

    `cf:vampire-f3` is declared now, in `features/strikers_sb.py`, and it
    does owe exactly that line -- its amount is
    `c.amount_for(c.ref, c.cha_mod)`. So this row is the
    `c.change_amount` half the paragraphs above predicted, and no verb
    was ever missing. `#1509`.

    1, 2 from 13th and 3 from 23rd: the page prints three numbers, so it
    is a flat read of the level rather than a scaling table -- the same
    arithmetic `rt:r67-t0` beside it uses, and the reason it is written
    as the card's own sum rather than as three branches.

    **"Increases by" has to be written as the total, because
    `c.change_amount` sets the amount TO its argument.** Measured: with
    a Charisma modifier of 2, `c.change_amount(ref, 1)` makes the
    feature heal **1** and not 3. So the printed default is added to
    here -- which is what this row's own note predicted ("'increases by
    1' needs the printed default to add to") and what
    `feats/general_s.f3791` does off a constant. The default is
    `c.cha_mod`, the same read the feature makes, and the wearer is the
    same character.

    **`compute=` and not a number**, so the sum is taken when the
    feature pays rather than when this trait armed. Both of these are
    `action=NONE` traits and `arm_traits` runs them in an order no card
    states; a number settled here would lose that race, and a Charisma
    that moved mid-fight would be read from the wrong moment.

    Only the **one** feature, by ref. The vampire's other 25 features are
    still undeclared and this row does not care: it raises a number that
    exists."""
    step = 1 + (c.level >= 13) + (c.level >= 23)
    c.change_amount(
        "cf:vampire-f3", on=c.me, until=When.ENCOUNTER,
        compute=lambda: c.cha_mod + step,
    )


@power("i640x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i640x1(c: Cast) -> None:
    """Adds a modifier to the temporary hit points one class-feature
    option pays.

    **Both of the blockers this row used to state have landed.** `TempHP`
    carries the granting row as a ref now, so the pool *can* be told from
    any other; and `resolve.temp_hp` adds a `temp_hp` term off the
    receiver **before** the non-stacking comparison, so this raises the
    feature's pool instead of laying a second one that would have to beat
    it. `f1855` is the same shape on a racial trait and `f1009` on this
    same pool.

    **The gate names `cf:barbarian-f1`, not the option the card prints.**
    No row carries `cf:barbarian-f1s0` -- the option is written inline on
    `cf:barbarian-f1`'s `rageblood` leg -- so `cf:barbarian-f1` is the ref
    that rides the `TempHP`. Exact, not merely close: the other leg
    `c.forbid`s and returns before reaching that row's only `c.temp_hp`.

    "You *can* add" is written as a standing modifier rather than an
    offered choice, because a larger pool is never worse and there is
    nothing to weigh.

    Untyped, not an item bonus: the card prints no word in front of a
    bonus at all, unlike `i654x1` two rows up, which says item and is
    written that way."""
    c.bonus("temp_hp", c.str_mod, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("power") == "cf:barbarian-f1")


@power("i657x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i657x1(c: Cast) -> None:
    """There is no improvised attack to tag, so the profile *is* the row.
    An empty hand rolls `1d4` through `c.w` with no proficiency and nothing
    records that as a weapon, so "as if you were armed with a club" has
    nothing to modify -- and `c.as_weapon` mints the profile instead. The
    numbers are the `weapon` row `w3593`: 1d6, proficiency 2, mace group,
    simple, one-handed, no properties.

    It goes to the belt, as the four other rows printing a weapon profile on
    something that is not a weapon do, which is what keeps it from being
    strictly better than the card: a character holding a real weapon keeps
    swinging it, `Gear.main` is unchanged, and `actions._wielding` offers
    the draw to one that has nothing."""
    c.as_weapon(damage="1d6", group="mace", proficiency=2,
                hands="one-handed")


@power("i2993x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2993x1(c: Cast) -> None:
    c.resist(5, DamageType.POISON, on=c.me, until=When.ENCOUNTER)


@power("i2993p1", level=4, cls=ITEM, usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you make a saving throw against ongoing poison damage",
       on=Trigger(SavingThrow, _ongoing_poison_save,
                  "you make a saving throw against ongoing poison damage"))
def i2993p1(c: Cast) -> None:
    """"No action" is `ActionType.NONE` with the trigger declared. The save
    *can* be told to be against ongoing poison: `against` is the effect
    rendered, and an effect carrying a burn spells its amount and type
    inside that string."""
    _boost_save(c, 2)


@power("i1415x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1415x1(c: Cast) -> None:
    """"When you bull rush a target, you push it 1 additional square."

    **Written, and it stops over-granting.** The square used to be paid on
    *every* push the wearer made, because a bull rush was not its own action
    -- declared in the old docstring rather than hidden, but wider than the
    card by every other push in the game.

    `c.bull_rush` reads its distance off `Powers.extra_squares` through
    `c.squares_for`, keyed on the manoeuvre's own ref, so this is
    `c.extend_move` and lands on that one manoeuvre.
    """
    from combat_engine.engine.cast import MANOEUVRE_BULL_RUSH

    c.extend_move(MANOEUVRE_BULL_RUSH, 1, on=c.me, until=When.ENCOUNTER)


@power("i1657p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1657p1(c: Cast) -> None:
    """"Weapon damage" is not a damage type; it is damage from a power with
    the weapon keyword, which the damage context can be asked about."""
    c.resist(5, on=c.me, until=When.EONT, when=_weapon_damage)


@power("i600x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i600x1(c: Cast) -> None:
    """"Grabbing you" is the relation read from the grabber's side:
    `c.grabbing(of=foe)` is everything that foe holds."""

    def mine(ev: TurnStart) -> None:
        if ev.actor != c.me:
            return
        for foe in c.enemies():
            if c.me in c.grabbing(of=foe):
                c.damage("1d8", on=foe)

    c.watch(TurnStart, mine, until=When.ENCOUNTER)


@power("i2659x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2659x1(c: Cast) -> None:
    def crit(ev: Hit) -> None:
        if ev.attacker == c.me and ev.critical:
            c.temp_hp(c.con_mod, on=c.me)

    c.watch(Hit, crit, until=When.ENCOUNTER)


@power("i467x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i467x1(c: Cast) -> None:
    """Storage. Consumables are not carried as objects, so stowing one is a
    line about the pack rather than about the fight.

    **The first sentence of that is false since `#1233`.** `Gear.carried`
    holds entry refs, a dealt character has two, and `dsl.use` spends one
    when its block is used -- so a consumable *is* carried as an object
    and there is something to stow.

    This row and `i467p1` are **writable content work now, not blocked on
    the engine**: `c.store_row(ref, by=c.ref)` stores, `c.stored_row(of=)`
    reads back, and `feats/general_l.py` already reads one and acts on it.
    `i467p1`'s remaining clause is the printed *"as part of the same
    action"* on a second wind, which is a trigger rather than a facility.

    So `i467p1`'s marker is **stale rather than correct**, and it is left
    in place rather than re-pointed at an invented symbol -- a marker
    naming the wrong gap is worse than one naming a satisfied premise,
    and `#1233` carries the measurement either way.

    **The second sentence does not carry `out_of_combat=True`, which it
    was being used to justify.** *"Stowing a thing is a line about the
    pack"* is true about the flavour and false about the mechanics: the
    stow is the state `i467p1` reads during a second wind, which happens
    in a fight, so the row has something to say there. `audit` reported it
    AWAKE on `RowStored` -- `by=entry_of("i467x1")`, at the row's own
    depth, so the attribution is exact. Not the `ItemConsumed` case
    `#1233` excused either: that event is the price of using a thing, this
    one is the effect. #633.
    **Correction to the paragraph above, which over-claimed.** It said
    this pair is *"writable content work, not blocked on the engine"*,
    on the ground that `c.store_row` stores, `c.stored_row(of=)` reads
    back and `feats/general_l.py` *"already reads one and acts on it"*.
    The first two are true and the third is not the thing needed: all
    three existing readers use the stored ref as a **gate** -- "when you
    hit with *that* power" -- and none of them **fires** the row. No
    content row calls `dsl.use` at all.

    So the remaining gap is real, shared by both halves of this item and
    by `waist.i467`, and now named: **a way to use the row an object is
    holding, for free.** `i465p1` is a free action that spends the stowed
    coating on the weapon in hand; `i467p1` spends a stowed consumable as
    part of a second wind. Both are "use the stowed row now, paying
    nothing", which is one verb and not two.

    **Written.** `c.store_row(ref, by=entry_of(c.ref))` keys the stow on
    the item, which is what `i467p1` reads. Any carried `Alchemical Item`
    qualifies -- the card says *"one consumable alchemical item"* with no
    further test, unlike `hands.i465x1`, whose own card narrows to the
    ones that go on a weapon.

    The level gate is `i467p1`'s and not this one's: *"if you have a
    consumable alchemical item stowed **that is 10th level or lower**"*
    is a condition on using it, so a higher-level item can be stowed and
    simply cannot be spent this way.
    """
    from combat_engine.engine import query as _q
    from combat_engine.engine.components import Gear as _Gear
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.dsl import entry_of as _entry_of

    gear = c.world.get(c.me, _Gear)
    powers = c.world.get(c.me, _Powers)
    if gear is None or powers is None:
        return
    cats = _q.block_categories()
    held = set(gear.carried)
    block = next(
        (b for b in powers.known
         if _entry_of(b) in held and cats.get(b, "") == "Alchemical Item"),
        "",
    )
    if block:
        c.store_row(block, by=_entry_of(c.ref))


@power("i467p1", level=6, cls=ITEM, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, lambda w, me, ev: ev.actor == me,
                  "you use your second wind"))
def i467p1(c: Cast) -> None:
    """The stowed alchemical item, spent as part of the second wind.

    **Written.** The old note said *"the stowed alchemical item is the
    whole benefit and there is no consumable to spend"* -- `#1233` deals
    two per character and `i467x1` stows one, so there is.

    `c.use_stored` is the verb and it did not exist: `c.store_row` has
    stored a row since `#720` and nothing ever fired what it stored. Its
    docstring has the argument.

    **The trigger is declared rather than left to the menu.** *"When you
    use your second wind"* is a printed Trigger, so the row is offered by
    `engine/triggers.py` when `SecondWind` fires and never from the list
    of what a creature may do on its turn -- which is also what makes
    *"as a part of the same action"* true without a cost of its own.

    **The level gate is read from the database, not from the row** --
    *"10th level or lower"* is `item_step.level`, and the test is the
    lowest rung, the one the item is bought at.

    **And it cannot refuse anything today, which is said rather than
    discovered.** Measured over every declared `Alchemical Item`: levels
    run 1 to **10**, so **0 of them** are above the printed bound. This is
    the heroic-tier corpus and the bound is a paragon one -- the card's
    own next lines raise it to 20th at 16th level and to any item at
    26th, which are out of scope like every other paragon line in this
    file.

    So the gate is a correct reading of a printed condition that nothing
    in the tree exercises, kept because the paragon import is what makes
    it bite and a missing bound would then be silent. No plant can redden
    it; the same honest state `general_l.f2864`'s once-per-attack
    assertion carries.
    """
    from combat_engine.db import game as _game
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.dsl import entry_of as _entry_of

    powers = c.world.get(c.me, _Powers)
    if powers is None:
        return
    key = _entry_of(c.ref)
    stowed = powers.stored.get(key, "")
    if not stowed:
        return
    row = _game().execute(
        "SELECT MIN(level) AS lvl FROM item_step WHERE ref = ?",
        (_entry_of(stowed),),
    ).fetchone()
    if row is None or row["lvl"] is None or row["lvl"] > 10:
        return
    c.use_stored(by=key)


@power("i594x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you roll a 20 on your initiative check",
       on=Trigger(InitiativeRolled, _natural_20_initiative,
                  "you roll a 20 on initiative"))
def i594x1(c: Cast) -> None:
    """Declared rather than armed as a plain trait: traits are armed *after*
    initiative is rolled, so a `c.watch(InitiativeRolled)` laid by one would
    never hear the opening roll. The action is banked on the first turn
    rather than now, because the budget it goes into is the turn's."""

    def first_turn(ev: TurnStart) -> None:
        if ev.actor == c.me:
            c.extra_action(MOVE, on=c.me)

    c.watch(TurnStart, first_turn, until=When.ENCOUNTER, once=True)


@power("i639x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i639x1(c: Cast) -> None:
    c.bonus("skill:endurance", 2, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i639p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="before you make an Endurance check",
       on=Trigger(SkillCheck, my_check("endurance"),
                  "you make an Endurance check"))
def i639p1(c: Cast) -> None:
    """"As though you rolled a natural 20" is the die raised to 20, which
    `c.boost_check` says by adding the difference -- the bonus half of the
    check is kept, which is what treating the *roll* as a 20 means."""
    ev = c.trigger
    if isinstance(ev, SkillCheck):
        c.boost_check(max(0, 20 - ev.natural))


@power("i652x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i652x1(c: Cast) -> None:
    """Gated rather than applied: the resistance is only in force below 0,
    and the gate is read as each blow lands."""

    def down(ctx: dict[str, Any]) -> bool:
        health = c.world.get(c.me, Health)
        return health is not None and health.hp <= 0

    c.resist(10, on=c.me, until=When.ENCOUNTER, when=down)


@power("i652p1", level=6, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you would be reduced to 0 hit points by an attack",
       on=Trigger(DamageRolled, _would_drop_me,
                  "an attack would drop you"))
def i652p1(c: Cast) -> None:
    """Answered on `DamageRolled`, where the number is known and the hit
    points have not gone yet, so "the same amount of damage that you took"
    is the rolled amount."""
    ev = c.trigger
    foe = getattr(ev, "source", None)
    if foe is not None:
        c.flat(getattr(ev, "amount", 0), on=foe)


@power("i658p1", level=6, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=Melee(1), target=ONE_CREATURE,
       trigger="a flanking enemy makes an attack roll against you",
       on=Trigger(AttackDeclared, _flanker_hits_me,
                  "a flanking enemy attacks you"))
def i658p1(c: Cast) -> None:
    """`query.flanked_by` is the printed gate, asked of the attacker rather
    than of the attack; the slide is to a named square, which is what "to a
    square adjacent to you" is."""
    foe = c.target
    sq = _free_near(c, of=c.me)
    if foe is not None and sq is not None:
        c.slide(2, on=foe, to=sq)


@power("i875x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i875x1(c: Cast) -> None:
    """Which ability a skill check is rolled off is fixed in `skills`, and
    the whole printed benefit is that swap."""


@power("i2355x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2355x1(c: Cast) -> None:
    """Prone carries `attack=-2` in the condition rules, and nothing lifts
    part of a condition -- so the penalty is cancelled by an untyped +2 that
    is only in force while prone. The card prints no bonus type because it
    prints no bonus at all."""
    c.bonus("attack", 2, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: c.is_(Condition.PRONE, on=c.me))


@power("i3255x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3255x1(c: Cast) -> None:
    """Both halves are narrative: a skill bonus against one race, which is
    not a thing a creature carries, and a language."""


@power("i3255p1", level=7, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an attack pushes, pulls, or slides you",
       on=Trigger(ForcedMove, targets_me, "you are pushed, pulled or slid"))
def i3255p1(c: Cast) -> None:
    """The square is taken off the move being interrupted rather than laid
    as a standing `c.resist_forced`: the shove reads its modifier before
    this window opens, so a modifier laid here would shorten the *next*
    one."""
    ev = c.trigger
    if isinstance(ev, ForcedMove):
        ev.squares = max(0, ev.squares - 1)


@power("i3255p2", level=7, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="you take ongoing poison damage from an attack",
       on=Trigger(DamageRolled, _my_poison, "you take poison damage"))
def i3255p2(c: Cast) -> None:
    c.save(on=c.me, against="ongoing")


def _flight_blocked(c: Cast, square: Square) -> bool:
    """Is that square one a flight could not have **entered**?

    The question a shortfall cannot answer on its own. `movement.forced`
    returns the squares actually covered and breaks for four different
    reasons -- a `"forced"` modifier on the flier shortening the shove, an
    outright refusal, `_over_an_edge`, and `step` refusing the next square
    -- and only the last of those is a collision. So the square the run
    stopped short of is asked directly, with the same two tests `step`
    itself applies and that `monsters/level_02/misc_sa._step_into_vacated`
    reads for the same purpose. An off-board square is not `inside` the
    grid and so is not passable, which makes the edge of the map a thing
    to hit.
    """
    return (not c.world.grid.passable(square)
            or c.world.grid.occupant(square) is not None)


@power("i3491p1", level=7, cls=ITEM, action=MOVE,
       reach=PERSONAL, target=SELF)
def i3491p1(c: Cast) -> None:
    """Up and down, or -- once in a hundred -- sideways instead.

    **The malfunction branch is written now, and the docstring it replaces
    stated a rule the body did not implement.** It said the two `1d10`s
    were rolled "because the malfunction reads each of them", and nothing
    read them: on a 1 and a 1 the row rose two squares and fell, which is
    the Effect rather than the printed exception. Two dice are what makes
    "if you roll a 1 on each d10" sayable, and the branch **replaces** the
    Effect rather than adding to it -- `items/wondrous.i3493p1` prints the
    same two-part shape ("Effect: ... Malfunction: on a result of 1 ...")
    and reads it the same way, with a body and a `return`.

    **The collision is written, and getting there replaced both halves of
    the old note.** It said *"a random direction is the mover's own
    decider ... there is no way to name a direction, only a square"*, and
    then dropped the collision because `c.move` "picks from
    `World.reachable_paths`, so it routes around whatever is in the way
    and never arrives at a square it could not enter". The second
    sentence is exactly right about `c.move` and is why it is gone; the
    first is what had to change for the collision to be sayable at all.

    * **A direction is nameable.** `grid.STEPS` is the board's own eight,
      and `c.line` walks a straight run between two squares with
      diagonals costing one, so a `1d8` plus a multiply is a direction.
      That is also *more* random than the old reading rather than less:
      a decider is a player, and a player offered a ring of squares
      picks the useful one, where the card prints a direction nobody
      chose. The die goes in the log beside the two `1d10`s.
    * **A straight run can fall short, and `c.slide` says by how much.**
      `movement.forced`'s `to=` branch walks the line one square at a
      time, breaks on the first it cannot enter, and returns the squares
      actually covered -- which is the "stop moving" half of the printed
      sentence for nothing, since stopping is what breaking out of that
      loop is.

    **The shortfall is not asked to stand in for the collision**, which
    would have been wrong for three of the four ways that loop can end
    early -- an anti-shove modifier on the flier, an outright refusal, and
    the edge save. See `_flight_blocked`: the square the run stopped short
    of is tested directly, so a flight cut short by a hold deals nothing
    and a flight into a wall or a body deals the printed 2d10.

    `c.slide` rather than a move, because the flight is involuntary: the
    pack throws the wearer and forced movement is the engine's category
    for that. What that costs is a `ForcedMove` other rows can see, which
    is the correct announcement for this and not a false one.

    The `2d10` is the wearer's own and is written as such -- `c.damage(...,
    on=c.me)`, the tree's convention for a row hurting its caster."""
    first, second = c.roll("1d10"), c.roll("1d10")
    if first == 1 and second == 1:
        far = c.roll("1d10")
        step_x, step_y = STEPS[c.roll("1d8") - 1]
        here = c.here
        aim = (here[0] + step_x * far, here[1] + step_y * far)
        path = c.line(here, aim)
        flew = c.slide(far, to=aim, on=c.me)
        if flew < far and _flight_blocked(c, path[flew + 1]):
            c.damage("2d10", on=c.me, detail=c.ref)
        return
    c.rise(first + second)
    c.fall()


@power("i591x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i591x1(c: Cast) -> None:
    """The attack context carries `opportunity` and `attacker`, so both
    halves of the printed gate are real."""
    c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: bool(ctx.get("opportunity"))
            and _minion(c, ctx.get("attacker")))


@power("i591p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i591p1(c: Cast) -> None:
    """Move through squares occupied by minions, until the end of your next
    turn.

    **The narrowing is written now and `c.phasing` was the wrong verb.**
    The old note had it exactly: "phasing is broader than the printed line
    -- it walks through walls and through everybody, not only through
    minions". `c.may_enter` is the mover's own permission to cross an
    occupied square, which is the printed sentence, and it takes a `when=`
    gate since #673 -- so `c.is_minion` is the whole of the narrowing.

    The two clauses the card spells out need nothing written. "Your
    movement provokes opportunity attacks as normal" is the default, since
    this is not a shift; "you cannot end your move in an occupied space" is
    `movement._can_stop`, which refuses one whatever the permission says --
    the two halves #392 is about.

    The Level 27 line is out of scope."""
    c.may_enter(
        when=lambda ctx: c.is_minion(on=ctx.get("occupant")),
        on=c.me, until=When.EONT,
    )


@power("i642p1", level=7, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you would be hit by an attack against Fortitude",
       on=Trigger(AttackRolled, _would_hit_my_fort,
                  "an attack would hit your Fortitude"))
def i642p1(c: Cast) -> None:
    """The check's total stands in for Fortitude. `c.check` with no DC is a
    roll with nothing to beat, which is what a check made for its number
    rather than against a difficulty is."""
    _stand_in_for_fort(c, c.check("endurance").total)


@power("i647x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i647x1(c: Cast) -> None:
    """Not needing to eat is narrative, and so is the day of wear the
    property asks for; the Endurance bonus is the whole combat content."""
    c.bonus("skill:endurance", 3, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i649x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i649x1(c: Cast) -> None:
    def crit_on_me(ev: Hit) -> None:
        if ev.target == c.me and ev.critical and ev.attacker != c.me:
            c.bonus(AC, 2, on=c.me, until=When.EONT, kind="item")

    c.watch(Hit, crit_on_me, until=When.ENCOUNTER)


@power("i651x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i651x1(c: Cast) -> None:
    """The same line as `i654x1`, paid to allies instead of to the wearer.

    Laid on whoever is in range when the belt is armed and gated on still
    being there, because the printed line is a standing radius and a
    modifier is laid once. An ally who was outside it at the top of the
    fight never picks it up; nothing on a bonus watches a distance."""
    for mate in c.within(5, side="ally"):
        c.bonus("surge_value", 1, on=mate, until=When.ENCOUNTER, kind="item",
                when=lambda ctx, who=mate: c.distance(who) <= 5)


@power("i651p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(5), target=ONE_ALLY)
def i651p1(c: Cast) -> None:
    """Two surges spent for nothing and one handed over: `c.spend_surge` is
    the "lose a surge" half and `c.regain_surge` the other."""
    c.spend_surge(on=c.me)
    c.spend_surge(on=c.me)
    c.regain_surge(1)


@power("i942x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def i942x1(c: Cast) -> None:
    """Full speed and no attack penalty while squeezing -- **but you still
    grant combat advantage**, which the card says outright.

    The clearest case for waiving knobs one at a time rather than lifting
    the condition: two of squeezing's three costs go and the third stays.
    The old +5 counter-bonus is gone, which is the better change of the two
    -- cancelling a penalty with a matching bonus leaves both on the sheet
    and reads as a +5 to anyone inspecting the modifiers. #508.
    """
    c.waive(Condition.SQUEEZING, "attack", "halve_speed", on=c.me)


@power("i2067x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2067x1(c: Cast) -> None:
    """A belt that holds six of a thing, and a free action to take one out.

    **Finished and inert, which is a verdict rather than a wait.** The
    marker said `chargen.deals_consumables`, and `#1233` closed that --
    a dealt character carries two and `Gear.carried` enumerates them. The
    row still has nothing to do, and both printed clauses say why:

    * *"can hold up to six potions"* -- `Gear.carried` is a plain list
      with no cap, so there is no limit for the belt to raise. Capping it
      and then exempting this item would be inventing a restriction in
      order to lift it.
    * *"retrieve a potion as a free action"* -- already free. The note
      below has the measurement: drawing **is** priced, by
      `Gear.draw_cost`, and it is **weapon-only**. Nothing charges for
      reaching a carried consumable, so the clause removes a cost that
      does not exist.

    So `out_of_combat=True` rather than a marker: this is complete, and
    what it says about a fight is nothing. The day `Gear.carried` grows a
    cap, this is the row that lifts it.

    **Re-pointed one layer earlier than the verb, and the premise it
    carried was wrong on both halves.** The marker was
    `c.retrieve(consumable=)` and the note read "drawing and stowing are
    not actions the engine spends". Drawing *is* spent -- `Gear.draw_cost`
    prices it, `actions._wielding` offers it, and `c.draws_free` is the
    verb that makes one cheaper, with `only=` to name which -- so the
    absence asserted here does not exist. It is weapon-only, which is a
    narrower and truer statement, and it is still not this row's blocker.

    Nothing a character carries is one of these to retrieve.
    `chargen.treasure` deals exactly three records, all chosen by
    `item.enh_to` being `attack_damage`, `ac` or `defences`, so none of
    the 118 `Consumable` or 75 `Alchemical Item` rows in `game.db` ever
    reaches a sheet -- and `Gear.worn` is a set of **slot names** rather
    than a list of things held, so there is no pool for six slots to draw
    from even if one were dealt.

    `chargen.deals_consumables` is the symbol three rows in
    `items/alchemical.py` already wait on for this same measurement
    (`i3324x1` records the `Gear.worn` half of it), so it is reused rather
    than re-minted: the belt's capacity and its free action both wait
    behind one gap, not two."""


def _for_a_grab(ctx: dict[str, Any]) -> bool:
    """Is the roll being modified a grab attempt?

    `c.attack(as_="grab")` is what `c.grab_attempt` rolls through and
    `resolve` declares `as_` in the attack context, which is the same
    door the bull rush modifiers use. `items/feet.py` has the identical
    helper for its own file; kept local rather than shared because a
    one-line predicate imported across content files is the coupling the
    component rules warn about.
    """
    return ctx.get("as_") == "grab"


@power("i2393x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def i2393x1(c: Cast) -> None:
    """Reach 2 for a grab attempt, and no free hand needed to make one.

    **The old note is stale and `cast.py` quotes it back.** It read
    *"`c.grab` is applied, not rolled and not measured: there is no reach
    on it to lengthen and no free hand to do without"*, and
    `c.grab_attempt`'s docstring cites this row for the first clause of
    that. It was true of `c.grab`, which is still only the applying half
    -- "the target is grabbed" on a card. It is false of the **elective
    manoeuvre**, which arrived with #501/#510 and is what this card is
    about: a standard action, a Strength attack against Reflex, and a hit
    grabs. So there is a roll, there is a measurement, and there is a free
    hand -- all three of the things the note said were absent.

    **It is measured in the offer walk, not in the verb**, which is where
    the reach half has to be fixed. `actions._manoeuvres` offers a grab
    only for a foe at `distance_between(world, actor, foe) > 1`, a literal
    1 that consults nothing per-creature -- not `dsl._stretched("reach")`,
    which is the modifier every other reach increase is read through.
    `c._manoeuvrable` is **not** it and is the near miss worth naming: it
    reads `_MANOEUVRE_REACH`, which despite the word is the printed *size*
    ceiling and nothing to do with distance. `c.any_size_manoeuvre` is the
    shape the fix wants -- a labelled hold that the one reader checks --
    and `m5648a3` waits on the same symbol, so it is reused rather than
    re-minted.

    **The free hand is a second and different gap, so it is a second
    symbol.** `c.grab_attempt` refuses outright on `len(gear.held) >= 2`,
    read off `Gear` inline with no hold, no label and no waiver to lay --
    so no row can say "you do not need a free hand". One symbol could not
    go red or green correctly for both halves: the reach fix is in
    `actions.py`'s walk and the hand fix is in `cast.py`'s verb, and this
    card prints them as two sentences.

    Still `todo=` and not `dropped=`: with neither half written the
    **Both halves land, and the old note had already found both sites.**
    The reach is `actions._manoeuvres`' literal 1, which is now
    `dsl._stretched(world, actor, "melee", {"as_": "grab"}, printed=1)` --
    the door every other reach increase goes through, with the `as_` the
    attack context already carries for a grab. So the modifier is an
    ordinary gated `c.bonus("reach", ...)` and no vocabulary was minted
    for it. The free hand is `c.grab_attempt`'s `len(gear.held) >= 2`,
    waived by `"grab_handless"`, read in that one place. #1491.

    **Not `c.waive`**, whose four words raise on anything else by design:
    spending a closed set a gate depends on, for one clause, is the trade
    `c.waive(cannot_act)` is still correctly refusing elsewhere.

    The longer grab is offered as its own pass in `_manoeuvres` rather
    than by widening the adjacency loop, because `legal` promises a
    deterministic order and `policy/` walks it -- rewriting the gate
    reordered bull rush and grab for every adjacent foe in the game.
    Measured: `replay` 8 of 8 unmoved with the pass appended.

    `m5648a3` prints the reach half too and shares the modifier rather
    than a second key.
    """
    c.bonus("reach", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_for_a_grab)
    c.bonus("grab_handless", 1, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i2393p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=Melee(1), target=ONE_CREATURE,
       )
def i2393p1(c: Cast) -> None:
    """Relief from a cost the engine **now** charges, which is what made
    this writable.

    **The marker was right about the shape and the old note was measuring
    a different tree.** It read *"`c.grab` applies its hold at
    `When.ENCOUNTER` ... and `actions.py` offers no action for keeping one
    up. So a grab here costs no minor action to sustain"*, and concluded
    every clause this card pays out was already the default. True then.
    `c.grab(sustain=)` exists now, so a grabber really does pay a minor
    each round and really does lose the hold by not -- and the printed
    trigger, *"when you would spend a minor action to sustain a grab"*,
    can occur.

    So the two halves the card gives are both real relief and both are
    written:

    * **no longer needing to sustain it.** The hold's `sustain_cost` is
      cleared, which is `themes/batch_b`'s idiom for the same thing one
      clause over, so nothing asks for the minor again and the grab does
      not lapse unpaid.
    * **no longer needing to remain adjacent.** Nothing in this engine
      ends a grab on distance -- `engine/escape.py` is its only end -- so
      this half is the default and is said in prose rather than written,
      the one reading the old note got right.

    And the cost the card charges for it: *"during this time, you do not
    benefit from the sash's property"*. `i2393x1` is a `action=NONE`
    property, so `c.suspend_trait` is the wrong door -- that one lifts
    **conditions**. The property's own effects are what to suspend, and
    they are laid under its ref, so the hold is found by label and
    suspended for as long as this power is up.

    **`Scenery.holds_a_grab` was the wrong gap, and the reason is in the
    card's own wording.** The old note read: *"a `Scenery` standing in a
    square and holding a `Relation.GRABBED_BY`, which that component
    cannot do: the relation names two creatures, and `escape` reads the
    grabber's defences, so an object holding a grab has no defences to
    read."* Measured 2026-11-25, **every clause of that is false now**:

    * `Relations.set` takes plain ints and never asked for creatures. An
      object holds the relation: `c.grabbed_by(on=victim)` returns it.
    * a `terrain.put` object carries `Defenses` -- the DMG page-65 table
      by size, FORT 10 / REF 5 Medium -- so there is something to read.
    * `c.lend_defences` substitutes the owner's number through
      `query.defence`'s `lends` branch. Staged: the object's FORT went
      **8 -> 20**, the owner's base plus level term.
    * `escape.attempt` makes no creature assumption anywhere -- it reads
      the holder list and calls `defence()`.
    * and a row **can** place one mid-fight: `content.terrain.put` works
      during an encounter, `#1594`.

    So the mechanism exists. **It should not be used here**, which is the
    finding: *"the sash detaches from you and sustains the grab **for
    you**"*. It is still the wearer's grab and the sash takes over the
    **upkeep** -- which is exactly why the next sentence says *your*
    defences resist the escape. Leaving the wearer as the grabber is what
    makes that sentence true; it is not a shortfall.

    Moving the hold to the object would be **observable and wrong**. 178
    content sites read `c.grabbing`/`c.grabbed_by`, and `actions.py` and
    `dsl.py` read `GRABBED_BY` for the actor, so the wearer would stop
    counting as grabbing: every grab-dependent feat switched off and the
    pull and slide actions gone from the menu. The card grants relief and
    takes none of that away. `c.transfer` is the verb if a ruling ever
    says otherwise, and the 178 sites are the price.

    **The last clause landed, so this row carries no marker.** *"Until you
    command it to cease"* had no door at all: `escape` was a grab's only
    end in the whole engine, with no `release`/`let_go` action and no verb.
    Chasing that found the page giving **four** ends where this engine had
    one -- a free action, a release when a condition bars the grabber's
    opportunity actions, and a release on moving away, none of them built.
    `#1595`.

    `actions._releasing` is the free action now, offered per creature held,
    and it ends the hold rather than only its relation. So *"command it to
    cease"* is the wearer spending a free action, which is what the page
    says it is, and needs nothing from this row.

    **One clause is still relief from a cost the engine does not charge**,
    and that is the engine's shortfall rather than this row's: *"you no
    longer need to... remain adjacent"*. Moving away is supposed to end a
    grab (PHB page 290) and nothing here does it, so the adjacency half
    gives nothing. `#1595` holds it, and the day it lands this clause
    starts meaning something without this row changing.

    So what a player sees is the printed relief, bought at the printed
    cost, resisted with the wearer's own defences as printed, endable at
    will as printed, and ending on an escape.
    """
    victim = c.target
    if victim is None:
        return
    held = next(
        (
            e for e in c.world.effects.live.values()
            if str(e.label).endswith("grab")
            and e.owner == victim
            and e.source == c.me
        ),
        None,
    )
    if held is None:
        return
    held.sustain_cost = None
    for standing in list(c.world.effects.live.values()):
        if standing.by == "i2393x1" and not standing.ended:
            c.world.effects.suspend(standing, "the sash has detached")


@power("i2689p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2689p1(c: Cast) -> None:
    c.immovable(on=c.me, until=When.EONT)


def _swimming(ctx: dict[str, Any]) -> bool:
    """An Athletics check made **to swim**, and not any other.

    `movement.walk` is the one caller that says what its check is for --
    `check(world, eid, "athletics", dc, purpose="swim")` -- and the word is
    now in the modifier context, so the printed narrowing is sayable.
    """
    return ctx.get("purpose") == "swim"


def _holding_breath(ctx: dict[str, Any]) -> bool:
    """An Endurance check made **to hold your breath**, and not any other.

    One purpose and not three. The card names *"hold your breath, swim or
    tread water"*, and of those the engine rolls exactly one Endurance
    check: `engine.suffocation`'s, which is the printed in-fight rule. The
    other two are hour-long travel, which is `#971` and has no roll here --
    and swimming's own check is **Athletics**, so it is `_swimming` above
    rather than a second purpose for this one.

    So the narrowing is complete against what the engine asks, not against
    what the card lists, and a new purpose is what widens it later.
    """
    return ctx.get("purpose") == "suffocation"


@power("i2746x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2746x1(c: Cast) -> None:
    """+2 to Athletics made to swim, and to Endurance made to hold your
    breath, swim or tread water.

    **The Athletics half is written and the premise that blocked it was
    wrong twice over.** This note used to say so about its own two earlier
    re-pointings; here is the third and it was mine.

    *"A check context cannot be asked what the check was for"* was the
    second premise and was answered by `SkillCheck.purpose`, which landed
    with `#735`'s narrow half. I then filed `#1111` saying the clause was
    therefore writable. **It was not** -- `purpose` was *announced* on the
    event, so a row **watching** a resolved check could gate on it (`f946`
    does), and `skills.modifier`'s context did not carry it, so a
    **standing bonus** could not. The gap was one layer below the marker,
    which is this tree's commonest shape of wrong marker.

    So the engine change came with the row: `purpose` is in the context
    now, and `p13783`'s augment 1 is the second caller waiting on the same
    key -- its own note says *"a skill check carries no such purpose to
    gate on -- the bonus would apply to every Perception check"*.

    Laying the +2 flat would still be a row **stronger than its card** --
    every Athletics check rather than the swimming ones -- which is the
    direction `m5808a0`'s rule says never to guess in. `_swimming` is that
    narrowing, and `movement.walk` is the only caller that says `"swim"`,
    so an ordinary Athletics check reads `purpose == ""` and the bonus
    stands down.

    **And the Endurance half is written now, which retires the marker the
    row carried for its whole life.** It said `engine.suffocation()` and it
    was right: nothing rolled an Endurance check to hold your breath, so a
    bonus to one was a bonus to nothing. `engine/suffocation.py` is the
    printed DMG p159 rule -- DC 20 at the end of a turn in a round the
    creature took damage -- and it rolls with `purpose="suffocation"`, so
    `_holding_breath` has a check to narrow against. `#1115`.

    Three re-pointings and a fourth premise, all wrong in the same
    direction: each named a facility one layer away from the real gap.

    `kind="item"`, because the card says *"item bonus"* -- and that matters
    beyond bookkeeping: two item bonuses do not stack, so the kind is what
    stops a second swimming item doubling it. Both halves carry it, so a
    second water item cannot double either one.

    The Level 18 and 28 steps are out of scope."""
    c.bonus("skill:athletics", 2, kind="item", on=c.me,
            until=When.ENCOUNTER, when=_swimming)
    c.bonus("skill:endurance", 2, kind="item", on=c.me,
            until=When.ENCOUNTER, when=_holding_breath)


@power("i593p1", level=8, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(1), target=NO_TARGET)
def i593p1(c: Cast) -> None:
    """A phantom flanker is not a creature, so `query.flanked_by` can never
    find it -- but that is not the only route into combat advantage.
    `has_combat_advantage` reads a `gains_ca_when` modifier on the
    **attacker** with the pair in its context, and `c.gains_advantage` lays
    one: the gate asks `Grid.flanks` against the chosen square at the moment
    of the swing, so everybody keeps moving and the answer follows them.
    `Grid.flanks` already requires both squares to be adjacent to the
    victim, which is the whole of the printed rule.

    The square is offered best-first -- one that completes a flank right now
    -- because an engine with nobody playing takes the first option. Ranked
    for the whole side and not for the wearer, because the wearer can never
    be the one it helps: a square adjacent to you is adjacent to you, so the
    square opposite an enemy you are standing next to is two away. This is
    an item that sets a flank up for somebody else.

    Laid on the wearer and the allies on the board: the hold is one round,
    and there is no creature to lay a modifier on for an ally that arrives
    inside it."""
    options = sorted(spread({c.here}, 1) - {c.here})
    if not options:
        return

    def pairs(spot: Square, attacker: int, victim: int) -> bool:
        """Would somebody standing on `spot` flank `victim` with `attacker`?"""
        space = squares(c.world, victim)
        return any(c.world.grid.flanks(a, spot, space)
                   for a in squares(c.world, attacker))

    friends = sorted({c.me, *c.allies()})
    useful = [sq for sq in options
              if any(pairs(sq, who, foe) for who in friends for foe in c.enemies())]
    spot = c.choose(useful or options, "which square counts as an ally")
    if spot is None:
        return

    def flanking(ctx: dict[str, Any]) -> bool:
        who, foe = ctx.get("attacker"), ctx.get("target")
        return who is not None and foe is not None and pairs(spot, who, foe)

    for friend in friends:
        c.gains_advantage(flanking, on=friend, until=When.EOTNT)


@power("i645p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=Melee(1), target=ONE_CREATURE,
       trigger="you miss with a melee attack",
       on=Trigger(Miss, both(by_me, by_melee), "you miss with a melee attack"))
def i645p1(c: Cast) -> None:
    """`Triggers._at` aims the row at the creature the missed attack named,
    so "the same target" needs no digging out of the event."""
    foe = c.target
    if foe is not None:
        c.basic(on=foe)


@power("i655x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i655x1(c: Cast) -> None:
    """A bare "+1 bonus": no type word on the card, so untyped."""
    c.bonus(FORT, 1, on=c.me, until=When.ENCOUNTER)


@power("i846p1", level=8, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, trigger="you are hit by an attack",
       on=Trigger(AttackRolled, would_hit_me, "an attack would hit you"))
def i846p1(c: Cast) -> None:
    """Declared on `AttackRolled` rather than `Hit`: the defence is read
    again once the interrupt window closes, so a defence raised here can
    still turn the blow aside."""
    c.bonus(FORT, 4, on=c.me, until=When.EONT, kind="power")


@power("i1152x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1152x1(c: Cast) -> None:
    c.bonus("skill:acrobatics", 2, on=c.me, until=When.ENCOUNTER, kind="item")
    c.bonus("skill:athletics", 2, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i1152p1", level=9, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you make an Acrobatics check or an Athletics check",
       on=Trigger(SkillCheck, my_check("acrobatics", "athletics"),
                  "you make an Acrobatics or Athletics check"))
def i1152p1(c: Cast) -> None:
    """"Use the new result" is `keep="new"`, which is the default and is the
    opposite of the commoner "use the better"."""
    c.reroll_check(keep="new")


@power("i1455x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1455x1(c: Cast) -> None:
    """"+2 item bonus on Strength attacks to bull rush or grab a target."

    **Written.** Both manoeuvres roll a Strength attack now -- Fortitude for
    a bull rush, Reflex for a grab -- and `as_` names which, so the pair is
    one predicate.

    The old docstring was right at the time and is worth keeping the shape
    of: `c.grab` is applied outright, which is still true of the *applying*
    half, and `c.grab_attempt` is the elective one this bonus is about.

    **Re-aimed.** The old marker named an escape check, and this card has
    no escape clause at all. Its second sentence is the size allowance, and
    `c.any_size_manoeuvre` takes a bound now. The verb waived
    `_manoeuvrable`'s size rule outright, where the card raises the
    ceiling by two steps -- so writing the unbounded waiver would have
    let the wearer grab a Gargantuan creature its card does not reach,
    which is what kept the clause marked.

    `within=2` is read as a **ceiling** rather than a bonus on the
    printed one, so two such items do not reach four sizes up:
    `_manoeuvrable` takes the larger of the two.
    """
    c.bonus("attack", 2, kind="item", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("as_") in ("bull_rush", "grab"))
    c.any_size_manoeuvre(on=c.me, until=When.ENCOUNTER, within=2)


@power("i2163x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2163x1(c: Cast) -> None:
    """Enemies cannot finish the wearer while it is helpless.

    `c.no_coup_de_grace` is the prohibition, laid on the creature it
    protects and consulted by the *actor's* verb -- `c.no_provoke`'s shape,
    which #764 named as the precedent. `c.coup_de_grace` now asks before it
    finishes anybody.

    **A hold rather than an interrupt**, which is where it parts from
    `c.no_provoke`: that one hangs on the opportunity window and vetoes it,
    and finishing a helpless creature opens no window at all, so the verb
    itself is the only place to consult.

    No gate, because the card names none -- it is every enemy. Who may take
    a belt off a corpse is the other printed sentence and is not a fight."""
    c.no_coup_de_grace(on=c.me)


@power("i643p1", level=9, cls=ITEM, action=MINOR,
       reach=PERSONAL, target=SELF)
def i643p1(c: Cast) -> None:
    """An at-will with a price: the vulnerability is what stops the policy
    taking it every turn for free."""
    c.bonus(AC, 1, on=c.me, until=When.EONT, kind="power")
    c.vulnerable(c.level // 2, on=c.me, until=When.EONT)


@power("i648x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i648x1(c: Cast) -> None:
    """`c.ceiling` moves the number an extended rest refills to, and
    `feats/paladin.py` raises it for this exact sentence. The idempotence
    this row named as the gap is the latch above and not the verb:
    `c.regain_surge` then hands the extra surge over, which is the half
    that lifting the ceiling alone does not do."""
    if not c.once_per_board(c.me):
        return
    c.ceiling("surges", 1)
    c.regain_surge(1, on=c.me)


@power("i648p1", level=9, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an enemy hits you and causes damage",
       on=Trigger(DamageRolled, _hurt_by_enemy, "an enemy damages you"))
def i648p1(c: Cast) -> None:
    """"Resist 15 against that attack" is a reduction of the one blow rather
    than a standing resistance, so it is `c.reduce` on the damage being
    interrupted. The delayed 10 is paid at the first end-of-turn of the
    wearer's after this, which is "the end of your next turn" whenever the
    blow lands on somebody else's turn -- the usual case for an interrupt."""
    c.reduce(15)

    def later(ev: TurnEnd) -> None:
        if ev.actor == c.me:
            c.flat(10, on=c.me)

    c.watch(TurnEnd, later, until=When.ENCOUNTER, once=True)


#: The race family the belt's printed exclusion names, **by ref**.
#:
#: The card says *"nondwarf allies"*, and a printed word cannot enter a
#: tracked file. What the row needs is not the word but the refs the word
#: names, and resolving one to the other is the main session's job -- the
#: same division `chargen.TERM_MEANS` is built on. `r2` is the base race
#: and the other two are the variants whose `RaceLine.parent` is it.
#:
#: Hand-written rather than derived: `content` does not import `chargen`,
#: and deriving it would need the name anyway. `drivers`
#: `poison_belt_excludes_a_family` asserts this is the *whole* family, so
#: a variant imported later reds there rather than being silently
#: included in the benefit the card withholds. #1542.
_I895_EXCLUDED = frozenset({"r2", "r54", "r55"})

#: The type word a **monster** ally of that family carries on its stat
#: block. One word, in one place, read by `c.is_kind` -- which is the
#: half of the printed exclusion that always worked.
_I895_WORD = "dwarf"


@power("i895x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i895x1(c: Cast) -> None:
    """The saving-throw context carries the ongoing damage's type, so
    "against poison effects" is a real gate.

    **The exclusion is written now, and the marker's premise was the
    wrong way round.** It said a character's race is *"a **ref**, and
    the card prints a *word*. The `race` table carries no word at all
    [...] so there is nothing for content to match the word against"* --
    all true, and it does not follow that the clause is unwritable. The
    row does not need the word: it needs the **refs the word names**,
    and resolving a printed word to a ref is something the main session
    does out of band. A ref in a tracked file is not a name, which is
    the same move `chargen.TERM_MEANS` is built on (`#1537`).

    So `_EXCLUDED` is that family, by ref, and the word stays where it
    belongs. The two halves of the printed exclusion are then:

    * a **monster** ally carries the word on its type line, which
      `c.is_kind` reads off the stat block -- the half that already
      worked;
    * a **character** ally carries a race ref, which `c.race_of` reads
      off `Build.choices` (`#411`) -- the half that did not, and the one
      that matters in a party.

    `drivers.poison_belt_excludes_a_family` asserts the ref list is the
    *whole* family rather than taking the three on trust: a variant
    imported later has to appear there or the rule reds. #1542.
    """
    for friend in c.within(3, side="ally"):
        if c.is_kind(_I895_WORD, on=friend):
            continue
        if c.race_of(on=friend) in _I895_EXCLUDED:
            continue
        c.bonus("save", 5, on=friend, until=When.ENCOUNTER, kind="item",
                when=_poison_save)


#: The belt's pool, keyed on the **item** rather than on either block: the
#: stones belong to the belt, `i1083x1` is the Property that declares them
#: and `i1083p1` is the only thing that spends them. `items/armour.i2017x1`
#: and `i2017p1` are the worked pair and the same key convention.
_I1083_POOL = "i1083"
#: Both printed, and the card ties them: one stone and a +1 item bonus at
#: this tier, and the Power takes 1 off the bonus per stone expended to a
#: minimum of 0. So at one stone the bonus is on or it is gone, and neither
#: number is derived from the other. The `Level 20:`/`Level 30:` lines that
#: move both are out of scope, as the module docstring says.
_I1083_STONES = 1
_I1083_BONUS = 1


@power("i1083x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1083x1(c: Cast) -> None:
    """The stone is the power's fuel; the bonus is the whole property.

    **The fuel is declared here now and the bonus is gated on it**, which
    is the half of `i1083p1`'s printed Effect that belongs on this row:
    "each time a stone is expended the belt's item bonus is reduced by 1
    (to a minimum of 0)" is a standing fact about the property, not
    something the Power does once.

    A `when=` on the modifier rather than a number fixed at arming, and
    that is load-bearing in both directions. A trait arms at the start of
    every fight, so an amount read then would be right for the rest of
    *this* fight and would not drop when the Power is used mid-fight; and
    `Powers.per_day` is mirrored in from `story.Sheet.per_day` by
    `story._wear`, so the gate is also what carries the spend into the
    next fight and lets an extended rest give it back.

    The gate reads **board state and not the context**, which is why an
    empty `ctx` is safe here. `query.defence` passes `ctx or {}` into
    `Mods.total` and ~60 of its callers ask about a creature rather than
    about a swing -- so a gate wanting a *key* would be read as true by
    all of them (`c.total`'s own note: an unasked gate widens). This one
    asks the allowance, which every caller can answer.
    """
    c.bonus(FORT, _I1083_BONUS, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda _ctx: c.per_day_left(_I1083_POOL, _I1083_STONES) > 0)


@power("i1083p1", level=10, cls=ITEM, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i1083p1(c: Cast) -> None:
    """The surge, the fuel it costs, and the bonus that shrinks with it.

    **Written, and both of the old markers were false.** The note read
    *"nothing counts an item's charges, so the belt never runs out and its
    Fortitude bonus never shrinks"*, and `c.item_charges()` /
    `c.decay_bonus()` were minted off it. Neither gap exists:

    * the pool is `Powers.per_day`, which `c.per_day_left` and
      `c.spend_per_day` reach by **any key at all** -- so an item holds one
      by naming itself. `items/armour.i2017p1` was re-pointed off this
      identical premise (*"an item with a pool of its own was not a thing
      `Magic` carries"*) and is the worked precedent;
    * and the cadence is the printed one rather than a near miss.
      `story._rest` clears `Sheet.per_day` **only** on the extended fork,
      which is exactly "after an extended rest, each expended stone is
      restored". The per-*encounter* store next door is the wrong clock:
      `turns.short_rest` empties `Powers.charges` whole, so a short rest
      would hand the stones back. That is the one thing worth checking
      before reaching for `c.charge_left`, and it is why this does not;
    * the bonus shrinking needs no verb either. It is a `when=` on
      `i1083x1`'s own modifier reading this same allowance, so the decay is
      the property's and the spend is the Power's -- one store, two rows,
      nothing to keep in step by hand.

    **The Requirement is asked before anything is paid.** "If there are no
    unexpended stones on the belt, you can't use this power" is a refusal
    and not a cost, so it is read first and the body returns.

    **The stone is not cracked unless a surge was really there to spend,
    and that is a reading rather than a printed line.** The card's only
    Requirement is about stones; the surge half it states as Effect. But
    the stone is the *price* of the heal and nothing upstream refuses this
    -- `actions` gates only the second-wind action on `health.surges > 0`,
    not a healing item Power -- so without the test a character out of
    surges would burn the belt's whole daily fuel, and its Fortitude bonus
    with it, for no hit points. Strictly worse than print in a corner that
    is reachable late in any fight.

    `c.surge`'s **return cannot be that test**, although it reads like it.
    It hands back the hit points *gained*, and 0 means two opposite things
    -- no surge to spend, and a surge spent by a creature already at its
    maximum. Gating on it would let a healthy character pay nothing and
    keep the bonus. So the count is read first, the way
    `items/misc._surges` reads it, and the printed order is otherwise the
    one written: the surge is spent, then the stone cracks.
    """
    if c.per_day_left(_I1083_POOL, _I1083_STONES) <= 0:
        return
    health = c.world.get(c.me, Health)
    if health is None or health.surges <= 0:
        return
    c.surge(on=c.me)
    c.spend_per_day(_I1083_POOL, _I1083_STONES)


@power("i1766p1", level=10, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you are hit by an attack that deals typed nonweapon damage",
       on=Trigger(DamageRolled, _took_typed_nonweapon,
                  "you take typed nonweapon damage"))
def i1766p1(c: Cast) -> None:
    """Both the trigger and the resistance ask the same two questions of the
    damage -- that it has a type, and that the power dealing it is not a
    weapon power."""
    c.resist(5, on=c.me, until=When.EONT, when=_typed_nonweapon)


@power("i2488p1", level=10, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you would be hit by an attack",
       on=Trigger(AttackRolled, would_hit_me, "an attack would hit you"))
def i2488p1(c: Cast) -> None:
    c.bonus(AC, 4, on=c.me, until=When.EONT, kind="power")


@power("i637x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i637x1(c: Cast) -> None:
    """Gated rather than laid when the blooding happens: a property is
    armed once and bloodied comes and goes with healing. Untyped -- the
    card prints no word in front of it."""
    me = c.me
    c.bonus("surge_value", c.con_mod, on=me, until=When.ENCOUNTER,
            when=lambda ctx: c.bloodied(me))


@power("i876p1", level=10, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an attack would hit your Fortitude defence",
       on=Trigger(AttackRolled, _would_hit_my_fort,
                  "an attack would hit your Fortitude"))
def i876p1(c: Cast) -> None:
    """Which defence the attack is rolled *against* stays Fortitude -- what
    changes is the number it meets, and that is read again after this
    window. So Will is put in its place as the difference."""
    from combat_engine.engine import query

    _stand_in_for_fort(c, query.defence(c.world, c.me, WILL))


# == ring ===================================================================


@power("i3475x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       declined="campaign-specific item; Camille's call on #1610, 2026-11-27")
def i3475x1(c: Cast) -> None:
    """A standing defence bonus, and a daze for one creature in particular.

    The attack context carries `attacker`, so "against the attacks of
    constructs" is a gate on all four defences.

    **The daze is written now.** It was dropped because "the spec names the
    creature with an `x_` token, which `etl/build` makes deliberately
    opaque so that no row can point at it" -- true of the spec, and the
    creature is `m6273`, a declared level-4 soldier. `build.py` gives a
    monster name in a non-`monster_power` spec an opaque token because the
    103 rows that had one were ordinary nouns colliding with an ability
    name; this is the case the rule costs, and #610 is that. Resolving it
    needs the `monster` table read by name, which the main session may do
    and an author may not.

    A trait holding a `c.watch` rather than a declared trigger, which is
    the exception this file's header names: a property that is a standing
    modifier **and** answers a printed trigger is one of the two that are
    both.
    
    ## Declined, not unfinished

    Camille, asked directly on `#1610`, 2026-11-27:

    > *"i3475 should be declined. It looks like a campaign specific
    > item."*

    So this is a scope decision and not a gap. What had held the row was
    *"or another of its maker's creations"* -- a set the compendium
    defines only in prose, with nothing on a stat block recording who
    built a creature. Checked rather than assumed (`#611`): the `Monster`
    table has thirteen columns and not one could hold a maker, **zero**
    pages contain the word for such creations, and all 22 saying "created
    by" mean it *in a fight*, which is `c.made_by`'s sense and not this
    one.

    `declined=` rather than `dropped=`, because `dropped=` names a symbol
    and `todo.py` reports the row ready the day that symbol lands -- and
    no symbol can land here.

    **Both blocks carry it, because the unit is the thing and not the
    row.** `i3475x1` is written and works; it is declined anyway, for the
    same reason `i3333x1` is -- a bonus on an item nobody can otherwise
    use is not worth keeping, and the ruling is about the item.
    """
    me = c.me

    def dazed(ev: Hit) -> None:
        if ev.target != me:
            return
        who = c.world.get(ev.attacker, Ident)
        if who is not None and who.ref == "m6273":
            c.condition(Condition.DAZED, until=When.SAVE_ENDS, on=ev.attacker)

    c.watch(Hit, dazed, until=When.ENCOUNTER)
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 2, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: c.is_kind("construct", on=ctx.get("attacker")))


@power("i3475p1", level=5, cls=ITEM, usage=ENCOUNTER, action=STANDARD,
       reach=Ranged(10),
       target=Target("enemy", 1, label="one construct",
                     kinds=frozenset({"construct"})),
       attack=Attack(vs=WILL, printed=8),
       declined="campaign-specific item; Camille's call on #1610, 2026-11-27")
def i3475p1(c: Cast) -> None:
    """Domination that lasts longer against one named creature.

    "One construct" is the target line. The longer hold was dropped on "an
    opaque `x_` token, which is a name withheld rather than a ref" -- the
    token is opaque and the creature is `m6273`, declared, so the first half
    of the printed exception is written now. #610 is the token.

    **The marker is re-pointed and narrowed.** What is still missing is the
    *second* half: "or another of its maker's creations" is a set the
    compendium defines only in prose, and nothing on a stat block records
    who made a creature. `c.made_by` is a false friend here -- it answers
    who put a zone or a conjuration on the board, not who built a creature
    in the setting. So the row plays the exception for the one creature it
    can name and the ordinary hold for everything else, which is the printed
    rule minus one clause rather than the whole clause dropped.

    **And the symbol will never arrive, which was checked rather than
    assumed (#611, 2026-10-26).** The compendium's `Monster` table has
    thirteen columns and not one of them could hold a maker -- ID, Name,
    Level, Modifier, Role, IsNew, IsChanged, Source, Teaser, Txt, XP,
    Keywords, PlainTxt. **Zero** pages anywhere contain the word
    "creations", and all 22 that say "created by" mean it *in a fight* --
    "minions created by this power", "a nightmare prison created by the
    dragon's mind" -- which is precisely the `c.made_by` sense and not this
    one. `m6273`'s own page records an origin and a kind and nothing else.

    So the marker is a **permanent, accurate description** rather than a
    wait: `todo.py` reports a row ready the day its symbol lands and this
    one cannot, which is harmless and is why `dropped=` stays. Not
    `defect=`, because under #600 that drops the whole entry and would
    delete a working item to record one missing clause.

    **Re-pointed from `etl.monster.creator()`, which contradicted the
    paragraph above it.** The evidence here is that the *source* has no
    maker -- thirteen columns, none of them it, and zero pages carrying
    the word -- and an `etl.` symbol says the opposite: that an importer
    is failing to carry something. The two readings have opposite owners,
    a missing importer being work we can do and a missing page not, so
    the prefix is the whole of the claim. `compendium.` is the tree's
    existing word for it, beside `compendium.associated_powers(f3425)`
    and `compendium.shared_trait_ref`.
    
    ## Declined, not unfinished

    Camille, asked directly on `#1610`, 2026-11-27:

    > *"i3475 should be declined. It looks like a campaign specific
    > item."*

    So this is a scope decision and not a gap. What had held the row was
    *"or another of its maker's creations"* -- a set the compendium
    defines only in prose, with nothing on a stat block recording who
    built a creature. Checked rather than assumed (`#611`): the `Monster`
    table has thirteen columns and not one could hold a maker, **zero**
    pages contain the word for such creations, and all 22 saying "created
    by" mean it *in a fight*, which is `c.made_by`'s sense and not this
    one.

    `declined=` rather than `dropped=`, because `dropped=` names a symbol
    and `todo.py` reports the row ready the day that symbol lands -- and
    no symbol can land here.

    **Both blocks carry it, because the unit is the thing and not the
    row.** `i3475x1` is written and works; it is declined anyway, for the
    same reason `i3333x1` is -- a bonus on an item nobody can otherwise
    use is not worth keeping, and the ruling is about the item.
    """
    victim = c.target
    if not c.strike():
        return
    made = c.world.get(victim, Ident) if victim is not None else None
    longer = made is not None and made.ref == "m6273"
    c.condition(Condition.DOMINATED,
                until=When.SAVE_ENDS if longer else When.EONT)


@power("i2208x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2208x1(c: Cast) -> None:
    """A language and a conversation: neither is a fight."""


@power("i2208p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i2208p1(c: Cast) -> None:
    """A day's travel and twenty-four hours: nothing an encounter reaches."""


@power("i2208p2", level=7, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(40), no_provoke=True, target=NO_TARGET, keywords=[Keyword.ILLUSION],
)
def i2208p2(c: Cast) -> None:
    """The illusion stands on the board as a conjuration, sustained by a
    minor.

    **The sustain clause is written, and `c.on_sustain(conjuration)` was a
    false marker.** It is true that `c.on_sustain` takes an `Effect` and
    `c.conjure` hands back an entity -- and the bridge between them is a
    field: `c.conjure` applies the hold with the `sustain_cost` on it and
    writes its id to `Conjuration.effect`, so the hold is one `get` and one
    `live` lookup away. `p419` has been doing it that way.

    `c.move` takes the budget it is given rather than the mover's speed, so
    the ten squares are the sustain's alone. A `speed=` here would also put
    walking the thing into its creator's action menu, which this card does
    not grant -- the illusion "moves within its space" and otherwise only
    when sustained.

    **Its defences are written now, and one of the two ways it pops with
    them.** `defences=10` makes the illusion attackable -- four flat
    numbers, a side so the caster's enemies may aim at it, and one hit
    point, so an attack that hits and deals damage ends it. That is the
    first of the two printed pops, and it is the one that needed an engine
    change (#714).

    **The third pop is written, and `c.zone(ends_on=)` was a marker read
    off a stale component docstring.** The old note here said the illusion
    "occupies no square it could be entered through until a zone is laid
    over it". `c.conjure`'s own docstring says the opposite and says why:
    claiming the square always was the old behaviour, which made "when an
    enemy enters its space" permanently false, and `solid=True` is now
    what a wall of fire passes. This row conjures with the default, so its
    square is enterable, `EnterSquare` fires for whoever steps in, and no
    zone is wanted. `p13331` is the sibling doing exactly this, comparing
    `ev.square` to the conjuration's own `Position`.

    Ending it needs nothing new either: the hold whose id sits in
    `Conjuration.effect` is the thing's life, which is the same bridge the
    sustain half above already crosses.

    **The illusion is excluded from its own watch**, which is load-bearing
    rather than tidy: the sustain walks it ten squares, every step of that
    emits `EnterSquare` for the illusion into the square it is arriving in,
    and without the test the first sustain would pop the thing it was
    sustaining.

    The watch outlives the illusion and is inert once it is gone, rather
    than being hung on the conjuration's own `When.SUSTAIN` -- a second hold
    at that duration would print a second sustain cost the card does not.

    **"Until a creature touches it" is written now, and the old note was
    right about why it could not be.** It read: *"there is no action in the
    menu by which a creature touches a thing, and adjacency is not it --
    anything walking past would pop an illusion whose whole job is to be
    approached."* Both halves hold, and the second is the reason this is
    an **action** rather than a reading of where somebody stands.

    `actions._touching` is that action -- the printed minor for
    manipulating an object, narrowed to the conjurations and scenery
    adjacent to the actor, because those are the only things on a board
    there are to handle. It announces `Touched` and does nothing else:
    what handling a thing *does* belongs to the thing, which is this
    clause.

    **Not folded into the attack half.** This card already ends on *"an
    attack hits it"*, which `defences=10` and one hit point give it; a
    creature that handles the illusion without trying to break it is a
    different sentence, and one event meaning both would have made the
    four printed ends into three.

    The AI is not taught to want it, and `drivers.kinds_named` records a
    sharper reason than for its neighbours: the only motive for touching
    something is suspecting it is an illusion, and nothing tells a
    creature that. The card's own Insight check is that knowledge and the
    AI does not take it. So the clause is reachable by a chosen action
    rather than a scored one.
    """
    from combat_engine.engine.events import EnterSquare, Touched

    where = _free_near(c, of=c.me)
    if where is None:
        return
    illusion = c.conjure(at=where, label=c.ref, until=When.SUSTAIN,
                         sustain=MINOR, defences=10)
    if not illusion:
        return

    def drift() -> None:
        c.move(10, who=illusion)

    conj = c.world.get(illusion, Conjuration)
    hold = c.world.effects.live.get(conj.effect) if conj is not None else None
    c.on_sustain(hold, drift)

    def entered(ev: EnterSquare) -> None:
        if ev.actor == illusion or hold is None or hold.ended:
            return
        pos = c.world.get(illusion, Position)
        if pos is None or ev.square != pos.square:
            return
        c.world.effects.end(hold, f"{c.ref}: a creature entered its space")

    c.watch(EnterSquare, entered, until=When.ENCOUNTER, label=f"{c.ref} entered")

    def handled(ev: Touched) -> None:
        if ev.thing != illusion or hold is None or hold.ended:
            return
        c.world.effects.end(hold, f"{c.ref}: a creature touched it")

    c.watch(Touched, handled, until=When.ENCOUNTER, label=f"{c.ref} touched")


@power("i3469x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3469x1(c: Cast) -> None:
    """No sight needed to a space you have seen, and a teleport aimed at an
    occupied space fails and spends the power. **Both clauses already hold,
    so the body is deliberately empty.**

    **Re-pointed, because the old marker named a restriction that is not
    there.** It was `c.teleport(no_sight=)`, off a note reading
    "`c.teleport` picks its destination through the decider and asks no
    question about sight" -- and that second clause is the measurement,
    which refutes the first. `c.teleport`'s `fits` tests `Grid.passable`
    and occupancy and nothing else; `movement.teleport` emits `MoveStart`
    and calls `step`; neither path asks about sight, and `MoveStart`
    carries no destination for a listener to judge. Line of sight is not
    modelled at all -- `feats/warlord_b` records the same, and
    `query.line_of_effect` is the nearest thing to it. So the permission
    this card grants is already every creature's default and there is no
    waiver to write.

    What is genuinely unwritable is the **cost**. An occupied square is
    refused, so the attempt the penalty is about cannot be made:
    `share=True` is the only way into one and it belongs to the
    teleporting row, not to a property its wearer carries. A gate written
    on it would be a gate that can never be true.

    **Refused twice, and this paragraph used to name only the first.** It
    said "filtered out of `options` before the decider sees one", which
    is true and is not what carries it: loosening that filter alone left
    `drivers.a_teleport_asks_nothing_about_sight` entirely green, because
    `c.teleport` then calls `movement.teleport`, whose
    `step(..., through=share)` refuses the square again at `_clear`. Two
    independent guards, so breaking either is invisible -- found by the
    plant passing, which is the only way that shape shows up.

    So the wait is for `c.teleport` to consult a standing hold when it
    decides what counts as a destination. That is the same machinery
    `i1341x1`'s `c.no_teleport_within()` wants from the other side, and a
    separate symbol deliberately: a bar on where anybody may land and a
    permission that expends the power on failure are not one gap, and one
    symbol could not go green correctly for both.

    `todo=` rather than `dropped=`, because nothing is written here.

    ## Re-pointed a third time, and both halves of the old note were wrong

    `#1439` holds this. Measured rather than read:

    **The penalty already holds.** On a board, `c.teleport(to=<occupied>)`
    returns False and nobody moves, because `to in options` is False --
    and `dsl.use` spends the usage **after** the body whatever it
    returned, which the comment there states outright: *"the card spends
    the action and the use whether the check lands or not"*. So *"fails
    and spends the power"* is the behaviour today, and the claim above
    that the item is *"stronger than its card by the one clause it cannot
    pay"* is refuted -- the clause is paid.

    **And "line of sight is not modelled at all" is stale.**
    `query.line_of_sight` exists. What is true is narrower and is the real
    gap: **nothing in `movement.py` consults it for a destination** -- no
    reference to `line_of_sight` or `sight_squares` in that module -- so a
    teleport needs no sight to where it is going and the card's waiver
    grants every creature what it already has.

    ## Unmarked on the fourth pass, which is what the three before it
    ## were each circling

    Every previous marker named *the layer that would enforce the
    requirement* -- and that is not this row's gap. **528 rows call
    `c.teleport`**, so requiring sight is a behaviour change reaching
    every one of them and a balance decision as much as a rules one, with
    two more things to settle beside it: sight to a **square** rather than
    to a creature, and *"a space you have seen"* being a **memory** that
    nothing records. That is `#1439`, which is open and owns it.

    What the marker was doing meanwhile is the fault. `todo=` means
    refused in play, so an item whose two printed clauses **both already
    hold** was the one thing its wearer could not have, waiting on an
    engine-wide decision the row does not own and would not need to read
    the result of -- if sight ever is required, this card is the waiver
    and its body is written then, from print, with nothing lost by its
    being empty now.

    `drivers.a_teleport_asks_nothing_about_sight` is the guarantee and
    the condition for the `KNOWN_SILENT` entry: it asserts both printed
    clauses as properties of the engine, so the day either moves the rule
    reds and names this row. #1499."""


@power("i3469p1", level=8, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION],
       out_of_combat=True)
def i3469p1(c: Cast) -> None:
    """A journey to anywhere in a named dungeon, which is travel between
    encounters rather than movement on a board."""


# == ammunition =============================================================


@power("i1931x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i1931x1(c: Cast) -> None:
    """The bonus is laid on each ally who can see the target and gated on
    that target, so it is spent on that enemy and nobody else."""
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    for friend in c.allies():
        if c.can_see(friend):
            c.bonus("attack", 1, on=friend, until=When.EONT, kind="item",
                    when=_at_target(foe))


@power("i1292x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", at_once=True, creature=True))
def i1292x1(c: Cast) -> None:
    if not c.ammunition():
        return
    dice = f"{_plus(c)}d6"
    foe = c.target
    if foe is None:
        return
    c.damage(dice, dtype=DamageType.FIRE, on=foe)
    for other in c.within(1, of=foe):
        if other != foe:
            c.damage(dice, dtype=DamageType.FIRE, on=other)


@power("i1357x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", at_once=True, creature=True))
def i1357x1(c: Cast) -> None:
    if not c.ammunition():
        return
    c.damage(f"{_plus(c)}d6", dtype=DamageType.COLD)
    c.slowed(until=When.EOTNT)


@power("i1735x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", at_once=True, creature=True))
def i1735x1(c: Cast) -> None:
    if not c.ammunition():
        return
    c.damage(f"{_plus(c)}d6", dtype=DamageType.LIGHTNING)


@power("i2576x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i2576x1(c: Cast) -> None:
    """"Each creature adjacent to it" is everybody, not just enemies."""
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    c.slowed(on=foe, until=When.EONT)
    for other in c.within(1, of=foe):
        if other != foe:
            c.slowed(on=other, until=When.EONT)


@power("i2736x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you attack an enemy using this ammunition",
       on=Trigger(AttackDeclared, _ammo_hit, "you attack with this ammunition",
                  window=Window.BEFORE, creature=True))
def i2736x1(c: Cast) -> None:
    """Answered in the before-window, because the advantage has to be
    standing when the roll is made; `once=True` spends it on that attack."""
    if not c.ammunition():
        return
    c.grants_advantage(to="me", until=When.EOT, once=True)


@power("i565x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i565x1(c: Cast) -> None:
    """The mark's punishment is the arrow striking the marked enemy again,
    which is `c.on_attack` on that creature rather than a mark rider: the
    damage is the item's, not the wearer's."""
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    c.mark(on=foe, until=When.EOTNT)
    dice = f"{_plus(c)}d6"

    def ignored(ev: Any) -> None:
        if getattr(ev, "target", None) != c.me:
            c.damage(dice, on=foe)

    c.on_attack(ignored, by=foe, until=When.EOTNT)


@power("i3163x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you make an attack using this ammunition",
       on=Trigger(AttackRolled, _ammo_hit, "you attack with this ammunition"))
def i3163x1(c: Cast) -> None:
    """Declared on `AttackRolled` rather than `Hit`, because the zone is
    laid whether the shot lands or not. Heavily obscured is
    `blocks_sight=True`, which is the grade cover and concealment are read
    from."""
    if not c.ammunition():
        return
    c.zone(spread({c.there}, 1), label=c.ref, blocks_sight=True,
           until=When.ENCOUNTER)


@power("i3164x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i3164x1(c: Cast) -> None:
    """"Each other creature" includes the wearer's own allies, and the
    enemy that was hit is the one creature left out."""
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    for other in c.within(2, of=foe):
        if other != foe:
            c.flat(4, on=other)


@power("i3471x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with a bow or crossbow attack",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i3471x1(c: Cast) -> None:
    """Ongoing poison, and a last 5 points when the burn finally stops.

    The bow-or-crossbow half of the printed trigger is read off the weapon's
    group. The aftereffect used to be dropped for want of anything that
    fires when a save ends an effect; `c.aftereffect` is that.
    """
    victim = c.target
    if not c.ammunition():
        return
    if struck_with(c.world, c.me, c.trigger, "bow", "crossbow"):
        burn = c.ongoing(5, DamageType.POISON)
        c.aftereffect(
            burn, lambda: c.flat(5, dtype=DamageType.POISON, on=victim)
        )


@power("i660x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       )
def i660x1(c: Cast) -> None:
    """**The whole benefit is written now.** It was "being allowed to shoot
    a creature you have no line of effect to", and the note was right that
    line of effect is checked in targeting -- `dsl.candidates` -- and that
    nothing relaxed it. `c.ignore_line_of_effect` is that relaxation.

    **Conditional, which is why the waiver takes a `when=`.** The card
    allows the shot *"while you have line of effect to a square adjacent to
    an enemy"*, so the gate is asked per candidate and reads the target out
    of the context. `world.grid.line_of_effect` is the square-level form;
    `query.line_of_effect` takes two creatures and there is no creature in
    the square being traced to.

    Treating the enemy as having cover is the price rather than the
    benefit, and `c.cover` lays it on this shot alone.
    """
    foe = c.target
    if foe is None:
        return

    def round_the_corner(ctx: dict[str, Any]) -> bool:
        """Line of effect to any square beside that enemy."""
        aim = ctx.get("target")
        if aim is None:
            return False
        beside = spread(squares(c.world, aim), 1) - squares(c.world, aim)
        return any(
            c.world.grid.line_of_effect(mine, sq)
            for mine in squares(c.world, c.me)
            for sq in beside
        )

    c.ignore_line_of_effect(on=c.me, until=When.EOT, when=round_the_corner)
    c.cover(on=foe, until=When.EOT)


@power("i1097x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i1097x1(c: Cast) -> None:
    """"One conjuration or zone that enemy has" is `c.conjurations` filtered
    by who made it; `c.dispel` unwinds what it was holding."""
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    theirs = [z for z in c.conjurations() if c.made_by(z) == foe]
    if theirs:
        pick = c.choose(theirs, "which zone or conjuration to end")
        if pick is not None:
            c.dispel(pick)


@power("i2570x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i2570x1(c: Cast) -> None:
    if not c.ammunition():
        return
    foe = c.target
    if foe is not None:
        c.teleport(1, who=foe)


@power("i2718x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i2718x1(c: Cast) -> None:
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    near = [a for a in c.within(3, of=foe, side="ally") if a != c.me]
    sq = _free_near(c, of=foe)
    if near and sq is not None:
        who = c.choose(near, "which ally steps in")
        if who is not None:
            c.teleport(max(1, c.distance(foe)), who=who, to=sq)


@power("i3162x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i3162x1(c: Cast) -> None:
    """**The printed end condition is written, and `c.ongoing(ends_on=)` was
    a false marker.** `c.ongoing` does take a `until=`, so the save is a
    default and not the only thing it has: `When.ENCOUNTER` is "it does not
    go away on its own", which is what this card says.

    The other half is `c.endable`, which sets `Effect.drop_cost` so
    `actions.legal` offers the drop to the effect's **owner** -- the burning
    creature, since the hold sits on it -- for the action the card names. A
    move action spent on the drop is a move action spent not moving, which
    is the parenthesis.
    """
    if not c.ammunition():
        return
    c.endable(c.ongoing(5, until=When.ENCOUNTER), MOVE)


@power("i732x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i732x1(c: Cast) -> None:
    """"Cannot shift" on its own is `c.cannot_shift`, not `c.immobilized`: the
    enemy may still walk."""
    if not c.ammunition():
        return
    c.cannot_shift(until=When.EOTNT)


@power("i733x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i733x1(c: Cast) -> None:
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    sq = _free_near(c, of=foe)
    if sq is not None:
        c.teleport(max(1, c.distance(foe) + 1), to=sq)


@power("i1341x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i1341x1(c: Cast) -> None:
    """The enemy's own half is `c.forbid(keyword=Keyword.TELEPORTATION)` --
    the "powers that have the keyword" half of that verb -- on the target's
    own clock, because the printed duration is the end of *its* next turn.

    **The second half is written, and the marker's reason was false.**
    "Nothing refuses a teleport by where it lands" was the claim; unlike
    `walk` and `shift`, the teleport site announces its *destination* --
    `MoveStart` carries `kind_` and `to`, and `movement.teleport` reads the
    `.cancelled` back. So the fence is one `Window.BEFORE` watch refusing
    any teleport whose `to` falls within 2 of the target's footprint.

    Following the target as it moves costs nothing: the handler reads its
    squares at teleport time rather than snapshotting them.

    `to=None` means the destination is not knowable -- forced movement goes
    through `ForcedMove` -- so that case does not fire, which is what the
    field's own note asks for.

    The watch sits on the **target**, not the wearer: `When.EOTNT` is
    clocked by whoever carries the effect, and the printed duration is the
    end of the target's next turn. It also means the fence drops with the
    creature it surrounds.

    One hold per creature, refreshed rather than stacked -- both halves,
    which is why the sweep matches the row's own ref rather than one
    label. A quiver is shot round after round, and the original reason was
    that `Powers.forbidden_keywords` was an uncounted set, so an older hold
    expiring would lift the newer shot's bar. It counts now (#526). The
    refresh stays on its own merits: the printed duration is the end of the
    target's next turn, and the newest shot is the one that sets that
    clock."""
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    for eff in list(c.world.effects.of(foe)):
        if eff.source == c.me and eff.label.startswith(c.ref):
            c.world.effects.end(eff, "a later shot replaces it")
    c.forbid(keyword=Keyword.TELEPORTATION, on=foe, until=When.EOTNT)

    def refuse(ev: MoveStart) -> None:
        if ev.kind_ != "teleport" or ev.to is None:
            return
        if ev.to in spread(squares(c.world, foe), 2):
            ev.cancel("the space is fenced off")

    c.watch(MoveStart, refuse, until=When.EOTNT, on=foe,
            window=Window.BEFORE, label=f"{c.ref} fences")


@power("i551x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you hit an enemy with an attack using this ammunition",
       on=Trigger(Hit, _ammo_hit, "you hit with this ammunition", creature=True))
def i551x1(c: Cast) -> None:
    """Not benefiting from invisibility is written as truesight of that one
    creature, laid on the wearer and each ally -- `c.truesight` sits on
    whoever is looking, so the printed "against anybody" is paid out to the
    side that can use it."""
    if not c.ammunition():
        return
    foe = c.target
    if foe is None:
        return
    for who in [c.me, *c.allies()]:
        c.truesight(of=foe, on=who, until=When.EONT)


@power("i1136x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=Ranged(20), target=ONE_CREATURE, no_provoke=True,
       trigger="you attack an enemy using this ammunition",
       on=Trigger(AttackRolled, _ammo_hit, "you attack with this ammunition", creature=True))
def i1136x1(c: Cast) -> None:
    """"Roll twice and use either result" is a reroll keeping the better of
    the two: the choice is only ever worth making one way."""
    if not c.ammunition():
        return
    c.reroll_attack(keep="best")


@power("i3160x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3160x1(c: Cast) -> None:
    """Two printed halves with different triggers, so this one is a trait
    holding a watch rather than a declared trigger: the first clause is a
    standing modifier on the wearer and the second answers a hit. Both are
    gated on the shot having come from this quiver -- the waiver through
    the attack context's `ammo`, which is the same fact `c.ammunition`
    reads off the event."""
    mine = c.ref.split("x")[0]
    c.ignore_cover(on=c.me, until=When.ENCOUNTER,
                   when=lambda ctx: ctx.get("ammo") == mine)

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me or not c.ammunition(ev):
            return
        c.no_cover(on=ev.target, until=When.SAVE_ENDS)
        c.truesight(of=ev.target, on=c.me, until=When.SAVE_ENDS)

    c.watch(Hit, landed, until=When.ENCOUNTER)
