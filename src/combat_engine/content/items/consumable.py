"""Consumable items, heroic tier: potions, poisons, reagents, whetstones.

Nothing here declares an item. The level, the ladder and the price are
columns in `game.db`; what is written here is the part that needs a body,
and in this slot that is nearly all of it.

Seven judgements run through the file.

* **There is no consumption model.** Every row here is spent when it is
  used and nothing tracks that; `usage=DAILY` is the closest the engine
  comes. Only the rows whose printed text makes the spending a clause of
  its own -- "using this power turns it to dust" -- carry
  `dropped=("c.consume_item()",)`.

  **Named `c.expend()` until #418, then `c.consume()`.** The first collided
  with `c.expend_row`, which exists and spends a *power's* use -- a
  different thing from an item being destroyed -- so the marker read as
  waiting on a verb the engine already had, and `todo.py` could not see the
  collision because it fires on the string. The second was a synonym of a
  symbol five rows in four other item files already carried, so the group
  it belonged to could not be read off `blocked.py --group`. The spelling
  is `c.consume_item()` now, which is where `wondrous.i3466p2` already
  waits on this exact clause.
* **A coating cannot be tied to a weapon.** "Apply this to your weapon or
  one piece of ammunition; the next creature you hit with it..." has no
  way to ask which weapon a swing came from, so those rows fire on the
  wielder's next hit whatever it was made with and carry
  `dropped=("c.apply_poison()",)`.
* **Poison in a meal is refused outright**: "the first creature to consume
  the food or drink within the next hour" is not a moment a fight has.
  Those rows carry `todo=("c.apply_poison()",)` and never play.
* **A reagent is a declared trigger on `PowerUsed`.** "Expend this reagent
  when you use a power with the fire keyword of up to 5th level" is
  exactly that, and `_reagent` is the predicate. It excludes every item
  row -- a reagent modifies a class power -- which is also what keeps the
  row from answering its own use and going round for ever.
  `PowerUsed` fires *before* the body, so a reagent that pays out on a
  target **hit** watches `Hit` from inside the body rather than reading
  anything off the declaration; `ev.targets` is trustworthy there and is
  used where the printed line is about targets rather than hits.
* **A soulfang is a bargain**: a standing benefit and half a healing
  surge's worth of damage at the start of each of your turns. `_soulfang`
  is the price, and "damage caused by this soulfang cannot be reduced by
  any means" is `c.ignore_resistance` gated on this row -- read off the
  wearer, who is the source of their own bite. "Until you remove this
  soulfang" is written as the end of the encounter.
* **"Drink this and spend a healing surge"** is `c.spend_surge`, which
  spends one and pays out nothing -- which is the printed line. `c.surge`
  would heal as well and make every one of these potions strictly better
  than the rules say.
* **A rung of the ladder is a column.** A card printing level 5 and level
  10 is one row and the row writes the first rung. Paragon is out of
  scope outright.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.powers.barbarian.rage import RAGE, raging
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    DEX,
    EACH_ENEMY,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    YOU_OR_ONE_ALLY,
    ActionPointSpent,
    ActionType,
    AreaBurst,
    Attack,
    AttackRolled,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageApplied,
    DamageType,
    Defense,
    Event,
    Forced,
    ForcedMove,
    Gear,
    Healed,
    Hit,
    InitiativeRolled,
    Keyword,
    Melee,
    Moved,
    MoveEnd,
    Position,
    PowerResolved,
    PowerUsed,
    Ranged,
    Relation,
    SavingThrow,
    SkillCheck,
    Square,
    SurgeSpent,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    World,
    ZoneEntered,
    about_me,
    by_me,
    get,
    power,
    targets_me,
)
from combat_engine.engine.components import PowerPoints
from combat_engine.engine.grid import distance as squares_apart
from combat_engine.engine.grid import neighbours, spread
from combat_engine.engine.query import allies, distance_between, squares
from combat_engine.engine.types import Light

ITEM = "item"

#: "The damage type is determined when the item is made."
_ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.NECROTIC,
    DamageType.POISON,
    DamageType.PSYCHIC,
    DamageType.THUNDER,
)


#: What `i3576p1` leaves on its drinker for `i3576p2` to read back.
_CHARGED = "i3576 charged"

#: "Tied to a creature type of the creator's choice."
_SCROLL_KINDS = ("angel", "demon", "devil", "dragon", "elemental", "undead")
#: The move kinds a creature chooses to make, which is what *"cannot
#: enter ... willingly"* refuses. Forced movement is deliberately absent:
#: a shove may still put an affected creature in the aura, and the
#: printed word is the one that draws that line.
_WILLINGLY = frozenset({"walk", "shift", "charge", "run"})


def _element(c: Cast, *among: DamageType) -> DamageType:
    """The damage type an item was made with.

    Fixed when the item was made and carried by no column, so it is asked
    of the decider each time the row runs rather than guessed at authoring
    time.
    """
    pool = list(among or _ELEMENTS)
    return c.choose(pool, "the item's damage type") or pool[0]


def _wards(c: Cast, d: Defense, to: int) -> None:
    """"Once this encounter, your <defence> equals N against one attack."

    **Two moments, so the row arms rather than acts**, exactly as `i1186p1`
    does: drinking is the minor action this power spends, and the interrupt
    is bought later, off a roll the drinker does not like the look of.

    **A replaced defence is a delta, not a set.** `AttackRolled` carries the
    number the die was judged against, and `resolve.attack` then reads the
    defence *again* after announcing the roll -- that second read is there
    precisely so an interrupt can raise a guard and turn a hit into a miss
    -- so a modifier of `N - ev.defence` laid in that window makes the
    comparison come out at N exactly, whether the creature's own defence is
    lower than N or higher. Nothing needs a field that sets one outright.

    "When you would be hit" is `ev.result.hit`, the provisional outcome the
    roll announces for this window, and `once=True` on the modifier is
    "against a single attack": a one-shot on a defence is spent by the
    `Hit` or `Miss` that follows, not by the next roll.

    The interrupt's own action cost is not charged, which is the standing
    judgement for every banked one-shot in this file.
    """

    def guard(ev: Any) -> None:
        if ev.target != c.me or ev.vs is not d or not ev.result.hit:
            return
        if not c.may("replace that defence", who=c.me):
            return
        c.bonus(d, to - ev.defence, on=c.me, until=When.EOT, once=True)

    c.watch(AttackRolled, guard, until=When.ENCOUNTER, on=c.me,
            once=True, label=f"{c.ref} ward")


def _ending_after_one_blow(c: Cast, who: int, held: Any) -> None:
    """"Against a single attack": take the hold off after the first blow.

    `DamageApplied` is announced *after* resistance has come off, so the
    blow that spent the one-shot keeps its benefit and the next one does
    not. `c.watch(once=True)` is spent only when the handler did something,
    so damage landing on somebody else leaves the watch armed.
    """
    if held is None:
        return

    def spent(ev: Any) -> None:
        if ev.target == who:
            c.end_effect(held, why="one attack")

    c.watch(DamageApplied, spent, until=When.EOT, on=who, once=True,
            label=f"{c.ref} spent")


def _missed_all_augmented(world: World, me: int, ev: Event) -> bool:
    """"You miss all targets with an augmented psionic attack power."

    `PowerResolved` is the only event carrying every roll one use made, so
    "all targets" is a question about the set rather than about one `Miss`;
    an empty set is a use that did not attack, which did not miss either.

    `PowerPoints.last` is what *this* use was bought with, which is the
    question the card asks -- `augmented` is the encounter's running total
    and would read as augmented for the rest of the fight. Unlike
    `items/misc.py:_missed_everything` there is no usage filter here: an
    augmentable row is an at-will, so filtering those out would refuse
    every use this row is about.
    """
    if getattr(ev, "actor", None) != me or not getattr(ev, "rolls", ()):
        return False
    pool = world.get(me, PowerPoints)
    if pool is None or pool.last.get(getattr(ev, "power", ""), 0) <= 0:
        return False
    return all(not getattr(roll, "hit", False)
               for roll in getattr(ev, "rolls", ()))


def _on_my_next_hit(c: Cast, fn: Callable[[Hit], None],
                    *, until: When = When.ENCOUNTER) -> None:
    """"The next creature you hit."

    The flag is kept here rather than passed to `c.watch(once=True)`
    because the hold has to go on the hit that *counts*, and a guard that
    returns without announcing anything is indistinguishable from one that
    did nothing at all -- which is how `c.watch` decides whether a
    once-only trigger was spent.
    """
    spent: list[bool] = []

    def seen(ev: Hit) -> None:
        if spent or ev.attacker != c.me:
            return
        spent.append(True)
        fn(ev)

    c.watch(Hit, seen, until=until)


def _on_each_hit(c: Cast, fn: Callable[[Hit], None]) -> None:
    """"Whenever you hit a creature", for the rest of the fight."""

    def seen(ev: Hit) -> None:
        if ev.attacker == c.me:
            fn(ev)

    c.watch(Hit, seen, until=When.ENCOUNTER)


def _soulfang(c: Cast) -> None:
    """The price every soulfang prints: half a healing surge's worth of
    damage at the start of each of your turns, for as long as it is in.

    "Damage caused by this soulfang cannot be reduced by any means" is
    read off the **source** of the blow, which is the wearer, so
    `c.ignore_resistance` is the verb and the gate is what keeps it from
    stripping the wearer's resistances against everything else: it fires
    only for damage whose context names this row.
    """
    c.ignore_resistance(
        on=c.me, until=When.ENCOUNTER, when=_is_row(c.ref),
        immunity=True, insubstantial=True,
    )

    def bite(ev: TurnStart) -> None:
        if ev.actor == c.me:
            c.flat(max(1, c.surge_value() // 2), on=c.me)

    c.watch(TurnStart, bite, until=When.ENCOUNTER)


def _ends_when_you_attack(c: Cast, effect: Any, who: int) -> None:
    """"...or until you attack."

    `AttackRolled` rather than `AttackDeclared`: the printed line is bought
    so that the attack itself is made from behind the effect, and the hold
    comes off once the die is down. The flag is kept here for the reason
    `_on_my_next_hit` keeps one.
    """
    if effect is None:
        return
    spent: list[bool] = []

    def swung(ev: AttackRolled) -> None:
        if spent or ev.attacker != who:
            return
        spent.append(True)
        c.end_effect(effect)

    c.watch(AttackRolled, swung, until=When.ENCOUNTER)


def _is_row(ref: str) -> Callable[[dict[str, Any]], bool]:
    """Gate a modifier on which row is in the context."""

    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("power") == ref

    return gate


def _beast_form_power(ctx: dict[str, Any]) -> bool:
    """Is the power this modifier is being asked about a beast form power?

    "A +1 power bonus to damage rolls with beast form powers" asks about the
    row being used, not about the shape the wearer is in -- a character can
    be a beast and swing something that is not a beast form power. Reads the
    same `power` key `_is_row` above does.
    """
    p = get(str(ctx.get("power") or ""))
    return p is not None and Keyword.BEAST_FORM in p.keywords


def _keyword_gate(*words: Keyword) -> Callable[[dict[str, Any]], bool]:
    """Gate a modifier on the keywords of the power in the context."""

    def gate(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and any(w in row.keywords for w in words)

    return gate


def _weapon_attack(ctx: dict[str, Any]) -> bool:
    row = get(ctx.get("power") or "")
    return row is not None and Keyword.WEAPON in row.keywords


def _reagent(cap: int, *words: Keyword) -> Callable[[World, int, Event], bool]:
    """"When you use a <keyword> power of up to Nth level."

    Declared on `PowerUsed`, which is announced before the body runs. Item
    rows are excluded: a reagent is spent on a class power, and without
    that clause the row would answer its own use and go round for ever.
    """

    def gate(world: World, me: int, ev: Event) -> bool:
        if getattr(ev, "actor", None) != me:
            return False
        row = get(getattr(ev, "power", ""))
        if row is None or row.cls == ITEM or row.level > cap:
            return False
        return not words or any(w in row.keywords for w in words)

    return gate


def _reagent_targets(c: Cast) -> list[int]:
    """The targets of the power the reagent was spent on.

    Chosen before the body runs, so this is the one thing a `PowerUsed`
    watcher may trust.
    """
    return list(getattr(c.trigger, "targets", ()) or ())


# -- level 1 ----------------------------------------------------------------


@power("i1483p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i1483p1(c: Cast) -> None:
    """The card offers a melee weapon or a piece of ammunition; the row
    coats the weapon, which is one of the two printed answers."""

    def coated(ev: Hit) -> None:
        c.flat(10, dtype=DamageType.POISON, on=ev.target)
        c.no_healing(on=ev.target, until=When.SAVE_ENDS)

    c.apply_poison(coated)


@power("i1483p2", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       out_of_combat=True)
def i1483p2(c: Cast) -> None:
    """Poison in a meal, paid out an hour later and for a rest.
    Deliberately inert: no clause of it lands inside a fight."""


@power("i1595p1", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       keywords=[Keyword.IMPLEMENT, Keyword.POISON, Keyword.PSYCHIC],
       attack=Attack(DEX, vs=REF))
def i1595p1(c: Cast) -> None:
    """"Each Failed Saving Throw" is `escalate`, which `durations` runs on
    a failed save and on nothing else -- so the burn hangs on
    `c.condition`, which takes the hook, rather than on `c.ongoing`, which
    does not. The insanity clause is the DM's.

    `c.within(side="ally")` is the wrong tool for "its nearest ally": the
    pool is read off the caster whatever `of=` says, so the victim's own
    side is asked for directly."""
    if c.strike():
        c.damage("2d10", c.dex_mod, dtype=DamageType.POISON)
    else:
        c.half_damage("2d10", c.dex_mod, dtype=DamageType.POISON)

    def turns_on_a_friend(eff: Any) -> None:
        victim = eff.owner
        friends = allies(c.world, victim)
        if friends:
            c.basic(who=victim, on=min(
                friends, key=lambda a: distance_between(c.world, victim, a)
            ))

    c.condition(ongoing=(5, DamageType.PSYCHIC), until=When.SAVE_ENDS,
                escalate=turns_on_a_friend)


@power("i1595p2", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i1595p2(c: Cast) -> None:
    """A trapped container, sprung within the hour. Deliberately inert:
    a board has no containers and no hour."""


@power("i1919p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i1919p1(c: Cast) -> None:
    """Five pieces of ammunition is every hit for the fight, not one, so
    the coating is `once=False`. "First Failed Saving Throw: ongoing 5
    instead" is `escalate`, which `c.condition` takes and `c.ongoing` does
    not; set rather than added, so a second failed save changes nothing,
    which is what "first" means."""

    def coated(ev: Hit) -> None:
        def worsens(eff: Any) -> None:
            eff.ongoing = (5, DamageType.POISON)

        c.condition(ongoing=(2, DamageType.POISON), until=When.SAVE_ENDS,
                    on=ev.target, escalate=worsens)

    c.apply_poison(coated, once=False)


@power("i1919p2", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       out_of_combat=True)
def i1919p2(c: Cast) -> None:
    """A poisoned doorhandle, on an hour's clock and paying out until an
    extended rest. Deliberately inert."""


@power("i2955p1", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       keywords=[Keyword.ACID, Keyword.IMPLEMENT, Keyword.POISON],
       attack=Attack(DEX, vs=REF))
def i2955p1(c: Cast) -> None:
    if c.strike():
        c.damage("3d8", c.dex_mod, dtype=DamageType.POISON)
    else:
        c.half_damage("3d8", c.dex_mod, dtype=DamageType.POISON)
    c.ongoing(5, DamageType.ACID)


@power("i2955p2", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i2955p2(c: Cast) -> None:
    """A trapped container, sprung within the hour. Deliberately inert:
    a board has no containers and no hour."""


@power("i3288p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i3288p1(c: Cast) -> None:
    """"If you are bloodied and have no surges you still regain the hit
    points" -- so the surge is spent when there is one and the healing
    happens whenever either half is true."""
    if c.spend_surge(on=c.me) or c.bloodied(on=c.me):
        c.heal("1d8", plus=1, on=c.me)


@power("i710p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i710p1(c: Cast) -> None:

    def coated(ev: Hit) -> None:
        c.flat(6, dtype=DamageType.POISON, on=ev.target)
        c.dazed(on=ev.target, until=When.SAVE_ENDS)

    c.apply_poison(coated)


@power("i710p2", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       out_of_combat=True)
def i710p2(c: Cast) -> None:
    """Poison in a meal, paying out until an extended rest.
    Deliberately inert."""


@power("i835p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i835p1(c: Cast) -> None:
    """Five pieces of ammunition is every hit for the fight, so the
    coating is `once=False`."""

    def coated(ev: Hit) -> None:
        c.flat(4, dtype=DamageType.POISON, on=ev.target)
        c.slowed(on=ev.target, until=When.EONT)

    c.apply_poison(coated, once=False)


@power("i835p2", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       out_of_combat=True)
def i835p2(c: Cast) -> None:
    """A poisoned handheld object, on an hour's clock and paying out
    until an extended rest. Deliberately inert."""


# -- level 2 ----------------------------------------------------------------


@power("i2069p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2069p1(c: Cast) -> None:
    """A guise and a Bluff bonus for an hour."""


@power("i2356p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2356p1(c: Cast) -> None:
    """Both powers the card names have refs now, so the whole benefit
    attaches. It used to be half a row: `p5389` resolved and the second was
    prose, so a character holding only that one paid for the soulfang and
    got nothing."""
    rows = ("p5389", "p5388")
    for what in ("attack", "damage"):
        c.bonus(what, 2, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: ctx.get("power") in rows)
    _soulfang(c)


@power("i2749p1", level=2, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you roll for initiative",
       on=Trigger(InitiativeRolled, about_me, "you roll for initiative"))
def i2749p1(c: Cast) -> None:
    c.initiative(2, on=c.me)


@power("i2749p2", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2749p2(c: Cast) -> None:
    """"This power is lost when you use the consumable power" is written
    from this side: `c.forbid` takes the other row away."""
    c.bonus(AC, 3, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: bool(ctx.get("opportunity")))
    c.bonus("speed", 3, on=c.me, kind="item", until=When.ENCOUNTER)
    c.forbid("i2749p1", on=c.me, until=When.ENCOUNTER)


@power("i3298x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3298x1(c: Cast) -> None:
    """A fire that burns for eight hours on its own fuel."""


# -- level 3 ----------------------------------------------------------------


@power("i1420p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
)
def i1420p1(c: Cast) -> None:
    """Both halves. `_soulfang` is the price every soulfang prints -- half
    a surge's worth at the start of each turn -- and the payout is the
    rider, which needed to know *which* row healed. `Healed.power` says
    so now.

    An **ally**, not the wielder: the card pays the creature the power
    healed, and a wielder healing itself is not that. +2 is the heroic
    number; the Level 8 and later lines are out of scope as every item's
    are.

    The soulfang's own damage is `unpreventable=True` inside `_soulfang`
    -- "damage caused by this soulfang cannot be reduced by any means".
    """
    _soulfang(c)

    def mended(ev: Healed) -> None:
        if (ev.source == c.me and ev.target != c.me
                and c.healed_by(ev, keyword=Keyword.PRIMAL)):
            ev.amount += 2

    c.watch(Healed, mended, until=When.ENCOUNTER, window=Window.BEFORE,
            on=c.me, label=c.ref)


@power("i2561p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2561p1(c: Cast) -> None:
    """The +1 is gated on the power being a form power, not on the shape --
    and that gate is writable now.

    The card says "a +1 power bonus to damage rolls **with beast form
    powers**", which asks about the row being used rather than about the
    shape the wearer is wearing. The marker was right that this is a keyword
    on the power and wrong about what was missing: `Keyword.BEAST_FORM` is
    in `Keyword` now and 67 headers declare it, so `_keyword` on the damage
    context's power is the whole clause.

    The note this replaces said the bonus was withheld because "a damage
    bonus that pays against everything is worse than one that pays against
    nothing." That was the right call to make while the gate was
    unwritable, and it is why this row was `dropped=` rather than written
    wrong.

    "Level 8: +2" and the three above it are the tier lines and out of scope.
    """
    _soulfang(c)
    c.bonus(
        "damage", 1, kind="power", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _beast_form_power(ctx),
    )


@power("i2685x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2685x1(c: Cast) -> None:
    """A day's food that weighs a tenth of a pound."""


@power("i2685p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i2685p1(c: Cast) -> None:
    """`SurgeSpent` is announced after the surge has paid out, so the
    extra hit point is healed on top of it."""
    c.bonus("skill:endurance", 1, on=c.me, kind="power", until=When.ENCOUNTER)
    spent: list[bool] = []

    def seen(ev: SurgeSpent) -> None:
        if spent or ev.actor != c.me:
            return
        spent.append(True)
        c.heal(1, on=c.me)

    c.watch(SurgeSpent, seen, until=When.ENCOUNTER)


@power("i2815p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2815p1(c: Cast) -> None:
    """Untyped: the card prints a bare "+1 bonus". `"skill"` is the key
    for a bonus to whichever skill the character chose."""
    c.bonus("skill", 1, on=c.me, until=When.ENCOUNTER)


@power("i2868p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2868p1(c: Cast) -> None:
    """`p5094` is a ref now. `ForcedMove` is where a slide is announced
    and it is the only event carrying the ref of the row doing the
    shoving -- `Moved` knows the kind but not what caused it."""
    me = c.me

    def bites(ev: ForcedMove) -> None:
        if ev.source == me and ev.power == "p5094" and ev.how is Forced.SLIDE:
            c.flat(5, on=ev.target)

    c.watch(ForcedMove, bites, until=When.ENCOUNTER)
    _soulfang(c)


@power("i3512p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3512p1(c: Cast) -> None:
    """Five minutes of talking to fey beasts."""


@power("i3531p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=AreaBurst(1, 5), target=NO_TARGET, keywords=[Keyword.ZONE])
def i3531p1(c: Cast) -> None:
    """"Enters or starts its turn there" is two announcements, and a zone
    makes only the first -- so the turn half is watched separately."""
    zone = c.zone(c.area(), until=When.ENCOUNTER)
    squares = frozenset(c.area())

    def entered(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            c.slowed(on=ev.actor, until=When.SAVE_ENDS)

    def began(ev: TurnStart) -> None:
        if ev.actor in c.in_squares(squares):
            c.slowed(on=ev.actor, until=When.SAVE_ENDS)

    c.watch(ZoneEntered, entered, until=When.ENCOUNTER)
    c.watch(TurnStart, began, until=When.ENCOUNTER)


# -- level 4 ----------------------------------------------------------------


@power("i1726x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1726x1(c: Cast) -> None:
    """A corpse that will not rot and cannot be raised."""


@power("i1901p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i1901p1(c: Cast) -> None:
    """A door sealed as though by a ritual."""


@power("i2078p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2078p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.resist(5, _element(c), on=c.me, until=When.ENCOUNTER)


@power("i2083p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2083p1(c: Cast) -> None:
    """Walking on water, which the board has no water to walk on."""


@power("i2536p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2536p1(c: Cast) -> None:
    """A gem that tells you a history."""


@power("i2753p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i2753p1(c: Cast) -> None:
    c.no_advantage(on=c.me, until=When.ENCOUNTER)
    c.bonus("attack", 2, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: bool(ctx.get("opportunity")))


@power("i930p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you miss all targets with an augmented psionic power",
       on=Trigger(PowerResolved, _missed_all_augmented,
                  "you miss every target of an augmented power"))
def i930p1(c: Cast) -> None:
    """The payout is a write to the pool the engine already keeps.

    `PowerPoints.points` is what is left and `maximum` is the ceiling, so
    handing one back is that write clamped to the ceiling -- the same reach
    into a component `c.transfer_points` makes for somebody else's pool,
    and the same shape `feats/paladin.py` uses for a surge ceiling. The
    old note said nothing hands a point back; nothing *named* one.

    The ladder's 2 and 4 points are paragon and out of scope."""
    pool = c.world.get(c.me, PowerPoints)
    if pool is None:
        return
    pool.points = min(pool.maximum, pool.points + 1)


# -- level 5 ----------------------------------------------------------------


@power("i1187p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1187p1(c: Cast) -> None:
    c.bonus("skill", 1, on=c.me, kind="power", until=When.ENCOUNTER)


@power("i1469p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1469p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.resist(5, DamageType.NECROTIC, on=c.me, until=When.ENCOUNTER)
    c.resist(5, DamageType.POISON, on=c.me, until=When.ENCOUNTER)
    c.bonus("skill:endurance", 5, on=c.me, kind="power",
            until=When.ENCOUNTER, once=True)


@power("i1658p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1658p1(c: Cast) -> None:
    c.resist(3, on=c.me, until=When.ENCOUNTER)
    _soulfang(c)


@power("i2068p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2068p1(c: Cast) -> None:
    """A reroll banked for later, spent on the first roll you dislike.

    **Why it was marked and what the marker was right about.**
    `c.reroll_attack` rolled the attack *being answered* -- `c.trigger` --
    and a one-shot drunk on your own turn is answering nothing. The fix is
    `ev=`: the row arms a `c.watch` and the handler names the roll it was
    handed, because a watch handler closes over the `Cast` the **row** was
    built with and `c.trigger` there is still the drink.

    Three conditions off the card, and each one of them excludes something:

    * **mine.** `ev.attacker == c.me`, or an ally's bad roll would spend it.
    * **an encounter or daily attack power.** `AT_WILL` is the common case
      on any turn, so without this the potion is spent on the first basic
      swing and never reaches the roll it was bought for. `row.attack is
      not None` as well, since the card says *attack* power and a utility
      with an attack roll is not one.
    * **level at most the potion's.** The printed restriction, and `ITEM`
      rows are excluded for `_reagent_gate`'s reason one file over: a potion
      answering another item's roll has no printed basis.

    `once=True` is "once before the end of the encounter" and `keep="new"`
    is "you must use the second result" -- not `best`, which is the line a
    different card prints and the distinction `c.reroll_attack` keeps.
    """
    def spend(ev: Any) -> None:
        if getattr(ev, "attacker", None) != c.me:
            return
        row = get(getattr(ev, "power", ""))
        if row is None or row.cls == ITEM or row.attack is None:
            return
        if row.usage not in (ENCOUNTER, DAILY) or row.level > 5:
            return
        if c.may("reroll the attack, and keep the second result"):
            c.reroll_attack(ev=ev, keep="new")

    c.watch(AttackRolled, spend, until=When.ENCOUNTER, on=c.me,
            once=True, label=c.ref)


@power("i2070p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2070p1(c: Cast) -> None:
    """A draught that lets the drinker shift through rough ground.

    `When.ENCOUNTER` is the card's own duration -- "for the duration of the
    encounter or for 5 minutes, whichever comes first", and nothing here
    counts minutes outside a fight.
    """
    c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="shift")


@power("i2071p1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2071p1(c: Cast) -> None:
    """An attitude and an Insight penalty, for an hour."""


@power("i2072p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i2072p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.heal(10, on=c.me)


@power("i2079p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2079p1(c: Cast) -> None:
    """A death save *is* reachable: `turns._death_saves` reads the `save`
    modifier with `label="death"` in the context, which is the gate that
    keeps this off every other saving throw. "You do not regain hit points
    as normal" is `c.spend_surge`, which pays out nothing."""
    c.spend_surge(on=c.me)
    c.bonus("save", 1, on=c.me, kind="power", until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("label") == "death")


@power("i2563p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2563p1(c: Cast) -> None:
    c.resist(10, _element(c), on=c.me, until=When.ENCOUNTER)
    _soulfang(c)


@power("i2564p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2564p1(c: Cast) -> None:

    def struck(ev: Hit) -> None:
        if ev.target == c.me and ev.attacker != c.me:
            c.flat(4, dtype=DamageType.NECROTIC, on=ev.attacker)

    c.watch(Hit, struck, until=When.ENCOUNTER)
    _soulfang(c)


@power("i2698p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2698p1(c: Cast) -> None:
    """The extra point is lightning and carries that type, so it meets a
    lightning resistance the weapon's own damage does not."""
    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, when=_weapon_attack,
            dtype=DamageType.LIGHTNING)
    _soulfang(c)


@power("i3274p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION],
       out_of_combat=True)
def i3274p1(c: Cast) -> None:
    """Seeing from somewhere else. Sight is not measured from a square a
    creature is not standing in."""


@power("i3282p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3282p1(c: Cast) -> None:
    """*"+1 power bonus to damage rolls against evil creatures and to all
    defenses against evil creatures' attacks."*

    **Written, and the old note was right about where the gap was.** It
    said the symbol named a verb where the hole was really in the ETL, and
    that `monster` had 34 columns with no alignment among them. `#1421`
    added the column; `c.is_evil` reads it.

    It was also right to refuse the near-miss it measured -- 57 of 3,142
    monsters carry "evil" in `keywords`, 2% of the corpus, which would have
    read as "almost nothing is evil". The column gives 1,621 of 3,142.

    **Two gates, not one, because the two sentences ask about different
    creatures.** The damage half asks about the `target` -- who is being
    hit -- and the defence half about the `attacker`, whose attack is
    coming in. Both keys are in their respective modifier contexts, and
    gating both on the same one would have been the silent half of this
    row: a defence bonus that pays when *you* attack somebody evil."""
    def evil_target(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        return who is not None and c.is_evil(on=who)

    def evil_attacker(ctx: dict[str, Any]) -> bool:
        who = ctx.get("attacker")
        return who is not None and c.is_evil(on=who)

    c.bonus("damage", 1, on=c.me, kind="power", until=When.EONT,
            when=evil_target)
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 1, on=c.me, kind="power", until=When.EONT,
                when=evil_attacker)


@power("i3283p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3283p1(c: Cast) -> None:
    """A sense of where the treasure is."""


@power("i3305p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(2), target=NO_TARGET)
def i3305p1(c: Cast) -> None:
    """The creature type is fixed when the scroll is made and carried by
    no column, so it is asked of the decider the way `_element` asks for a
    damage type.

    The -4 is not `c.grants_in`: that one is about who is standing inside,
    and this penalty rides the *attacker* wherever it is, gated on where
    its target is. The attack context carries `target`, so the gate reads
    the aura's occupants each time rather than a list frozen now. A
    creature that joins the fight later is missed, which is the honest
    limit of laying a modifier per enemy.

    **"Nothing bars a creature from walking into a zone" was the claim
    here and it is false.** `Zone.closed_to` is exactly that refusal --
    a frozenset of movement kinds out of `movement.PRICED_KINDS`, read by
    `World.barred`, which **both** `movement.reachable` and
    `movement.step` consult, so the square is never offered and a
    scripted move cannot sneak through it either. `c.zone` has taken
    `closed_to=` and `closed_to_for=` for as long as that field has
    existed.

    The old note's "re-checked against the two things that look like it"
    list is what went wrong: it ruled out `c.blocks_entry` (a `Mods` key
    about one creature's own space) and the movement *warning* that
    `policy.doctrine` prices at -0.6, and never reached the field that
    does the job.

    Both narrow gaps that were left are now built, so **the refusal
    itself is written**:

    * `c.aura(closed_to=, closed_to_for=)` passes them through, which
      `c.zone` always did and this did not;
    * `closed_to_for` takes `"kind:<word>"` beside `"enemies"`, read
      through `kinds_of` in `World.barred`, because this card refuses
      *"an affected creature"* -- the type chosen when the scroll was
      made, which cuts across both sides.

    `_WILLINGLY` is the voluntary move kinds and **forced movement is
    deliberately absent**: a shove may still put an affected creature
    inside, which is the line the printed word draws.

    What is still missing is the card's **second** clause: *"must use its
    first action to leave the aura by the shortest route possible, unless
    no route exists."* It was never separately marked, so this row was
    under-marked rather than over.

    **It is written now, and `c.must_leave(zone)` turned out to name a
    verb that already existed under another name.** The marker was right
    that this is a compulsion to *move away* and not
    `c.must_attack(on=, against=)` -- that symbol's five other rows all
    compel an *attack*, and one symbol serving both needs could not go
    red or green correctly for either. Where it was wrong is in implying
    something had to be built: `c.walk_toward` is exactly a compelled
    walk with no vote for the mover, and `flee` below composes the whole
    printed clause out of it. #1564, #1580.

    The near-miss is worth keeping: putting this on
    `c.must_attack(on=, against=)` was mine for about ten minutes, and
    reading the other five rows is what caught it."""
    from combat_engine.engine.components import Stats

    kind = c.choose(list(_SCROLL_KINDS), "the scroll's creature type")
    # **"Cannot enter the aura willingly" is the ground's refusal**, so it
    # names the voluntary move kinds and not a creature. Forced movement
    # is not among them, which is the printed word: a shove may still put
    # an affected creature inside. `kind:<word>` narrows it to the type
    # the scroll was made with, which cuts across both sides where
    # `"enemies"` could not.
    aura = c.aura(2, on=c.me, until=When.ENCOUNTER,
                  closed_to=_WILLINGLY, closed_to_for=f"kind:{kind}")
    spent: list[bool] = []

    def in_the_aura(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") in c.world.zones.occupants(aura)

    for foe in c.enemies():
        stats = c.world.get(foe, Stats)
        if not c.is_kind(kind or "", on=foe) or (stats and stats.level > 5):
            continue
        c.penalty("attack", 4, on=foe, until=When.ENCOUNTER, when=in_the_aura)

    def affected(who: int) -> bool:
        """Is this creature one the scroll's aura touches?

        The same two tests the penalty loop above applies, factored out
        so the two clauses cannot drift: the printed type, and a level no
        higher than the scroll's.
        """
        stats = c.world.get(who, Stats)
        return bool(c.is_kind(kind or "", on=who)) and not (
            stats is not None and stats.level > 5
        )

    def flee(ev: TurnStart) -> None:
        """"If the creature starts its turn in the aura, it must use its
        first action to leave the aura by the shortest route possible,
        unless no route exists."

        **`c.walk_toward` is the whole clause and `c.must_leave(zone)`
        was never needed.** That marker read as though a compulsion to
        exit a region had to be built; this verb already is one -- *"the
        creature walks the most direct route, no choice"* -- and its own
        note draws the distinction the card needs: `c.move(toward=)`
        ranks destinations and lets a real decider pick, where a
        compulsion gives the mover no vote.

        Three of the printed clause's four parts come free with it. It is
        the creature's **own** move, so "must use its first action" is
        paid by the mover rather than the scroll. It picks the nearest
        square itself and never asks, which is "by the shortest route
        possible". And it provokes on the way out, which forced movement
        would not -- the card compels a walk, not a shove.

        The fourth, *"unless no route exists"*, is the early return: with
        no reachable square outside the aura there is nothing to walk
        toward and the creature stays put. `reachable_paths` answers both
        halves at once -- which squares are reachable, and by how long a
        path -- so the nearest one outside is the shortest route by
        construction rather than by a second search.

        Gated on `affected`, not merely on standing inside: the aura
        touches one creature type at or below the scroll's level, and a
        bystander of another type that wandered in is not compelled.
        """
        who = ev.actor
        if who not in c.world.zones.occupants(aura) or not affected(who):
            return
        here = next((z for i, z in c.world.zones.all() if i == aura), None)
        if here is None:
            return
        paths = c.world.reachable_paths(who, c.speed_of(who))
        out = [sq for sq in paths if sq not in here.squares]
        if not out:
            return
        c.walk_toward(min(out, key=lambda sq: len(paths[sq])), on=who)

    c.watch(TurnStart, flee, until=When.ENCOUNTER)

    def swung(ev: AttackRolled) -> None:
        if spent or ev.attacker != c.me:
            return
        spent.append(True)
        c.dispel(aura)

    c.watch(AttackRolled, swung, until=When.ENCOUNTER)


@power("i3307x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3307x1(c: Cast) -> None:
    """Ink only its reader can see."""


@power("i3308p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=NO_TARGET, keywords=[Keyword.ZONE])
def i3308p1(c: Cast) -> None:
    """"Totally obscured" is the one obscurity the engine has a word
    for."""
    c.zone(c.area(), blocks_sight=True, until=When.EONT)


@power("i3392p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3392p1(c: Cast) -> None:
    """"Toward the nearest enemy" is the neighbouring square that shortens
    the gap most, handed to `c.shift(to=)`. A shift the board refuses --
    rough ground, an occupied square -- falls back to letting the decider
    place it, which is what the row did before it could aim."""
    c.spend_surge(on=c.me)
    c.temp_hp(10, on=c.me)
    foes = c.enemies()
    if not foes:
        c.shift(1)
        return
    nearest = min(foes, key=c.distance)
    theirs = squares(c.world, nearest)
    here = sorted(squares(c.world, c.me))[0]
    step = min(
        neighbours(here),
        key=lambda s: min(squares_apart(s, t) for t in theirs),
    )
    if not c.shift(1, to=step):
        c.shift(1)


@power("i3468x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3468x1(c: Cast) -> None:
    """A coin that always lands the same way up."""


@power("i3468p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="a roll you just made",
       on=(
           Trigger(AttackRolled, by_me, "you make an attack roll"),
           Trigger(SavingThrow, about_me, "you make a saving throw"),
           Trigger(SkillCheck, about_me, "you make a skill check"),
       ))
def i3468p1(c: Cast) -> None:
    """A +1 item bonus on an attack roll, skill check or saving throw you
    just made -- all three kinds, which is why one third of it was not the
    line. `c.boost_roll` dispatches on whichever triggered. #495."""
    c.boost_roll(1)


@power("i3548p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3548p1(c: Cast) -> None:
    """Insubstantial halves what you take. The printed drawback -- your own
    attacks deal half damage too -- is `Condition.WEAKENED`: its whole rule
    is `weakened=True`, which `resolve.deal_damage` reads to halve what the
    creature deals, so the condition is the clause rather than a name for
    something else.

    "Except those that deal force or psychic damage" is said of both halves
    and is carried by neither: `Rules.insubstantial` and `Rules.weakened`
    are both flat, so the exception is out at the same fidelity on the way
    in as on the way out."""
    c.insubstantial(on=c.me, until=When.EONT)
    c.phasing(on=c.me, until=When.EONT)
    c.weakened(on=c.me, until=When.EONT)


@power("i3576p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i3576p1(c: Cast) -> None:
    """Where the surge goes is a charge on the item, and nothing holds
    state on an item -- but the twelve hours are longer than any fight, so
    inside one the charge is a named hold on the drinker and `i3576p2`
    reads it back. Nothing is charged if there was no surge to lose."""
    if c.spend_surge(on=c.me):
        c.effect(_CHARGED, on=c.me, until=When.ENCOUNTER)


@power("i3576p2", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i3576p2(c: Cast) -> None:
    """Charged, the surge pays out as normal *and* the dice on top, and
    the charge goes. Uncharged, the surge is lost for the dice alone,
    which is `c.spend_surge` rather than `c.surge`."""
    if c.me in c.suffering(_CHARGED, include_self=True):
        c.end_effect(on=c.me, against=_CHARGED)
        c.surge(on=c.me)
    else:
        c.spend_surge(on=c.me)
    c.heal("2d8", on=c.me)


@power("i992p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i992p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.resist(5, DamageType.NECROTIC, on=c.me, until=When.ENCOUNTER)
    c.resist(5, DamageType.POISON, on=c.me, until=When.ENCOUNTER)
    c.bonus("skill:endurance", 5, on=c.me, kind="power",
            until=When.ENCOUNTER, once=True)


# -- level 6 ----------------------------------------------------------------


@power("i1191p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION])
def i1191p1(c: Cast) -> None:
    """"Or until you attack" is not a `When`, so it is the hold ended by
    hand on the first attack roll the drinker makes. Level 16 is paragon
    and out of scope."""
    _ends_when_you_attack(c, c.invisible(on=c.me, until=When.EONT), c.me)


@power("i1285p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1285p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.temp_hp(5, on=c.me)
    c.resist(5, DamageType.FIRE, on=c.me, until=When.ENCOUNTER)


@power("i1910p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use an encounter or daily attack power of 5th level "
               "or lower that has a damage keyword",
       on=Trigger(PowerUsed, _reagent(5),
                  "you use a low-level attack power"))
def i1910p1(c: Cast) -> None:
    """The payout is on a target **hit**, which the declaration does not
    know yet -- `PowerUsed` is announced above the body -- so the hit is
    watched for instead."""

    def landed(ev: Hit) -> None:
        c.no_healing(on=ev.target, until=When.ENCOUNTER)

    _on_my_next_hit(c, landed, until=When.EOT)


@power("i2697p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a lightning or thunder power of 5th level or "
               "lower and damage a target",
       on=Trigger(PowerUsed, _reagent(5, Keyword.LIGHTNING, Keyword.THUNDER),
                  "you use a lightning or thunder power"))
def i2697p1(c: Cast) -> None:
    """"If the target cannot be pushed, it falls prone" is what `c.push`
    returning nothing means."""

    def landed(ev: Hit) -> None:
        if not c.push(2, on=ev.target):
            c.prone(on=ev.target)

    _on_my_next_hit(c, landed, until=When.EOT)


@power("i2994x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2994x1(c: Cast) -> None:
    """A component that helps a divination ritual."""


@power("i3275p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3275p1(c: Cast) -> None:
    c.bonus("skill:athletics", 4, on=c.me, kind="power",
            until=When.ENCOUNTER)


@power("i3285p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.VARIES])
def i3285p1(c: Cast) -> None:
    """"Once before the end of the encounter, as a minor action" is
    `c.give`: a one-shot put in the drinker's hands. The blast is walked
    as everything within 3 squares, which is a burst's pool rather than a
    blast's wedge."""
    dtype = _element(c, DamageType.ACID, DamageType.COLD, DamageType.FIRE,
                     DamageType.LIGHTNING, DamageType.POISON)

    def swallow(who: int) -> None:
        for foe in c.within(3, of=who, side="enemy"):
            if c.attack(11, REF, on=foe):
                c.damage("2d6", 3, dtype=dtype, on=foe)

    c.give(fn=swallow, on=c.me, cost=MINOR)


@power("i3306p1", level=6, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i3306p1(c: Cast) -> None:
    """A camp and its tracks gone, five minutes later."""


@power("i3355p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3355p1(c: Cast) -> None:
    """A vehicle is not a thing the board carries; a mount is, and it is
    the same printed sentence."""
    mount = c.mount()
    if mount is not None:
        c.extra_action(MOVE, on=mount)


@power("i3473p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3473p1(c: Cast) -> None:
    """One ranged attack, so both halves are `once=True`."""
    c.bonus("attack", 4, on=c.me, kind="enhancement",
            until=When.ENCOUNTER, once=True)
    c.bonus("damage", 4, on=c.me, kind="enhancement",
            until=When.ENCOUNTER, once=True)


@power("i566p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i566p1(c: Cast) -> None:
    """An enhancement bonus, which does not stack with the weapon's own --
    the larger wins, which is the printed rule and the intended one."""
    c.bonus("attack", 2, on=c.me, kind="enhancement", until=When.ENCOUNTER)
    c.bonus("damage", 2, on=c.me, kind="enhancement", until=When.ENCOUNTER)


# -- level 7 ----------------------------------------------------------------


@power("i1071p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use an arcane or divine power of 5th level or lower",
       on=Trigger(PowerUsed, _reagent(5, Keyword.ARCANE, Keyword.DIVINE),
                  "you use an arcane or divine power"))
def i1071p1(c: Cast) -> None:
    """One round of sustaining, free, on whatever the triggering power put
    down.

    **The old marker's premise was the engine as it stood before #776 and
    is now false in the one place it mattered.** It argued that
    `durations._sustain_by_default` "reads `getattr(budget, cost.value)`",
    that `Budget` has no `free`, and that a free cost therefore reads as a
    slot already at zero. That read is gone: `_sustain_by_default` asks
    `Encounter.spend` now, which knows the five `ActionType` members that
    name no `Budget` field *and* the downgrades, and its own docstring
    records the measurement -- `sustain=free kept by default: False ->
    True`. `monsters.level_11.controllers_sa.m4460a4` carries the same
    stale paragraph and should be re-read against that code; it was never
    this row's mechanism anyway, because the effect being waived is not one
    this row laid.

    **`Effects.sustain` is the waiver, and it is a round rather than a
    cost.** The turn-end sweep only consults `_sustain_by_default` when
    `eff.sustained < world.round`, so marking the effect sustained on the
    holder's next turn start carries it through that turn's end whatever
    the actions went on -- which is the printed sentence, and nothing more:
    "sustaining it for subsequent rounds does require the appropriate
    action" falls out of the watch lapsing. Measured on a board with the
    sustainer's standard, move and minor all spent: without the free
    sustain the effect ends "not sustained", with it the effect lives.

    **Which effect** is read off `PowerResolved` rather than off a ref or a
    label. `PowerUsed` is announced *before* the triggering power's body,
    so at the moment this row runs that power has laid nothing yet -- and
    the ref cannot be recovered afterwards either, since a zone's sustained
    effect is labelled by `zones._spawn` and carries no `by`. So the set of
    sustained effects is snapshotted here and diffed when that one power
    finishes, which names exactly what it put down and nothing a later row
    in the same round adds.

    **It audits UNUSED, for the board's reason and not its own.** The audit
    board deals a fighter -- 36 to 39 known powers on three seeds, **none**
    of them arcane or divine -- so no provocation it can stage satisfies
    `_reagent(5, ARCANE, DIVINE)` and the row is never offered. Driven by
    hand instead, on `p4201`, `p2358` and `p4137`, each laying a sustained
    effect: the effect lapses without this reagent and lives with it, on a
    board whose sustainer has spent every action. Both negative controls
    hold -- a power that is neither arcane nor divine (`p11064`) and an
    arcane one above the printed cap (`p4143`, level 6) buy no waiver -- and
    the waiver lasts one round, surviving the following round and lapsing
    the one after."""
    spent = getattr(c.trigger, "power", "")
    if not spent:
        return
    before = {e.id for e in c.world.effects.sustaining(c.me)}
    waived: set[int] = set()

    def laid(ev: PowerResolved) -> None:
        if ev.actor != c.me or ev.power != spent or waived:
            return
        waived.update(
            e.id for e in c.world.effects.sustaining(c.me) if e.id not in before
        )

    def free_round(ev: TurnStart) -> None:
        if ev.actor != c.me or ev.ghost or not waived:
            return
        for eff in c.world.effects.sustaining(c.me):
            if eff.id in waived:
                c.world.effects.sustain(eff)
        # **One turn start, and the watch's own duration is not what
        # bounds it.** `When.EONT` latches, so the watcher is still live
        # at the start of the round *after* the following one and paid a
        # second free sustain -- measured, two rounds survived a drained
        # budget where the card gives one.
        waived.clear()

    c.watch(PowerResolved, laid, until=When.EONT)
    c.watch(TurnStart, free_round, until=When.EONT)


#: **A card printed inside another, with a coined ref.** Camille's call on
#: `#1484`, 2026-11-23, asked whether these should be minted, coined or
#: done without a ref at all:
#:
#:     "I doubt they have names in the book. I would prefer it just be
#:      more formulaic. <item> -> <item> Granted Power."
#:
#: So the ref is derived from the parent by rule, and the **colon** is
#: what makes it unmistakable: an item's blocks are `iNNNpN`/`iNNNxN`
#: read straight off columns, so a coined second `p` block would read as
#: one the database is missing -- which is the objection these rows
#: raised. No importer can mint a colon, and no declared ref outside the
#: `cf:`/`rt:`/`skill:` prefixes carries one.
#:
#: **And `refs.py` already agrees, by construction rather than by
#: exemption.** Its `_MINTED` patterns are the shapes the importer mints
#: and every one is `$`-anchored -- `i\d+[px]\d+$` for an item block --
#: so a colon suffix cannot match one and the ref is classed hand-coined
#: without anything being added to a waiver list. Measured: `refs.py`
#: reports `0 declared row(s) have no database row` with this row
#: declared. That gate's own vocabulary separates coined from minted, and
#: this spelling lands on the right side of it.
#:
#: The **name** half is the other end of the same ruling and is ETL:
#: the parent's printed name plus a fixed suffix, built in the sanitiser
#: where every other name is built. Deferred with the rest of the ETL
#: this round, so until it lands the page renders the ref -- which is
#: `#467`'s surface and deferred too, on Camille's own call.
_GRANTED = "i1188p1:granted"


@power(_GRANTED, level=7, cls=ITEM, usage=AT_WILL, action=STANDARD,
       reach=CloseBlast(3), target=EACH_OTHER,
       keywords=[Keyword.ACID, Keyword.COLD, Keyword.FIRE,
                 Keyword.LIGHTNING, Keyword.POISON])
def i1188p1_granted(c: Cast) -> None:
    """The at-will `i1188p1` hands over, printed in full inside its card.

    *"Close blast 3; +10 vs. Reflex; on a hit, deal 2d6 + Constitution
    modifier damage of a type determined when the elixir is made."*

    **`c.attack(10, REF)` and not `printed=`**, which is the convention
    `i3037x1`'s note states for an item printing a flat bonus:
    `world.scaling.trim` re-levels a `printed=` against the **holder**,
    and this number is the elixir's. The 10 is copied rather than
    derived, per the rule against deriving a number the page prints.

    The damage type goes through `_element`, which is this file's answer
    for *"determined when the item was made"*: fixed by an object the
    engine does not model, so asked of the decider each time rather than
    guessed at authoring time. See that helper's own note -- using it
    here keeps this row consistent with the nine others in the file that
    print the same sentence.

    `Level 17:` and `Level 27:` are paragon rungs and out of scope.
    """
    if c.attack(10, REF).hit:
        c.damage("2d6", c.con_mod, dtype=_element(c))


@power("i1188p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ACID, Keyword.COLD, Keyword.FIRE,
                 Keyword.LIGHTNING, Keyword.POISON])
def i1188p1(c: Cast) -> None:
    """**Written now that the ref convention is settled.** The note below
    is kept because its reasoning is what the ruling answered, and only
    its conclusion has moved: the card above *is* declared, with a
    coined ref, so `c.grant_row` has a row that exists. #1484, #1494.

    An at-will attack power granted for the encounter, printed in full
    and with no ref of its own: `c.grant_row` needs a row that exists and
    `c.give` is a one-shot, not an at-will.

    **The second-card convention was the obvious way out and it is not
    available here.** A `…b` ref is what this tree uses for a card printed
    inside another with no id of its own -- and those refs are **in
    `game.db`**, minted by the ETL: the `feat` and `power` tables both
    carry hundreds, `f960b` among them, and `item_block` carries **none**.
    So declaring an `i1188p1b` would be a row against a card the database
    does not have, which is a gap in the import rather than a thing a body
    may invent. `c.grant_attack` is not it either: it makes a creature
    swing *now*, out of turn, and it raises outright on a `ref=` that is
    not declared.

    **Measured and filed as `#1438`.** The claim above is exact, counted
    off `game.db`: `feat` carries **227** second-card refs and `power`
    **154**, and `item_block` carries **0 of 2,491**. So the convention is
    used 381 times and stops at the table these rows live in.

    Four rows wait on it -- `i1188p1`, `i3569p1`, `i2980p1`, `f3625` --
    and it is **ETL work**, so it is queued for the deferred batch rather
    than worked around here.

    And the symbol is likely to move with the fix: `c.grant_inline()`
    names a `Cast` verb, but if the importer mints the ref then
    `c.grant_row` already *is* the verb and nothing new is wanted. Left as
    it is only because re-pointing it to an importer symbol belongs in
    that batch."""
    c.grant_row(_GRANTED, on=c.me, until=When.ENCOUNTER)


@power("i1368p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.COLD])
def i1368p1(c: Cast) -> None:
    """The extra 2 is cold and carries that type, so it meets a cold
    resistance the weapon's own damage does not."""
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, when=_weapon_attack,
            dtype=DamageType.COLD)


@power("i1422p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a force power of 7th level or lower",
       on=Trigger(PowerUsed, _reagent(7, Keyword.FORCE),
                  "you use a force power"))
def i1422p1(c: Cast) -> None:
    """"Slide each target" is about targets, not hits, and targets are
    chosen before the body runs -- so the declaration may be read."""
    for who in _reagent_targets(c):
        c.slide(1, on=who)


@power("i1720p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1720p1(c: Cast) -> None:
    """"The effect ends if you make an attack roll" names the event
    outright, which is why the helper watches `AttackRolled`."""
    _ends_when_you_attack(c, c.invisible(on=c.me, until=When.EONT), c.me)


@power("i2074p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2074p1(c: Cast) -> None:
    """The interrupt is banked as a one-shot, and "against a single attack"
    is that hold ending itself on the first blow it could shrug off:
    `c.resist` hands back the effect it laid, and `DamageApplied` is
    announced after the resistance has already come off, so the one blow
    the card pays for is resisted and the next one is not.

    **Not `c.bonus(once=True)`.** A one-shot modifier is spent by its
    *owner's* next attack roll, and the owner of a resistance is the
    creature being hit, so a one-shot resist would never be spent at all --
    the same shape the defence and damage branches of that method were each
    wrong in once. `_ending_after_one_blow` is the content-side answer."""
    c.spend_surge(on=c.me)

    def brace(who: int) -> None:
        _ending_after_one_blow(
            c, who, c.resist(15, DamageType.NECROTIC, on=who, until=When.EOT)
        )

    c.give(fn=brace, on=c.me, cost=ActionType.IMMEDIATE_INTERRUPT)


@power("i2075p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION],
       out_of_combat=True)
def i2075p1(c: Cast) -> None:
    """A disguise and a Bluff bonus, bought with a healing surge."""


@power("i2537p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2537p1(c: Cast) -> None:
    c.bonus("save", 2, on=c.me, kind="power", until=When.ENCOUNTER,
            once=True)


@power("i3297p1", level=7, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i3297p1(c: Cast) -> None:
    """An object conjured out of nothing, which cannot be stood on, hidden
    behind or thrown."""


@power("i3357p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3357p1(c: Cast) -> None:
    """The light is narrative; the candle showing up the invisible is not.
    `c.truesight` is `c.see_invisible` with the range the card prints, and
    the candle is carried, so the radius is measured from the bearer."""
    c.truesight(1, on=c.me, until=When.ENCOUNTER)


@power("i3474p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3474p1(c: Cast) -> None:
    """Nothing shrinks a live modifier, so the walk down a point a turn is
    the hold ended and a smaller one laid in its place. At zero nothing is
    laid, which is the stone spent."""
    hold = [c.bonus(AC, 6, on=c.me, kind="enhancement", until=When.ENCOUNTER)]
    left = [6]

    def wanes(ev: TurnStart) -> None:
        if ev.actor != c.me or hold[0] is None:
            return
        c.end_effect(hold[0])
        left[0] -= 1
        hold[0] = c.bonus(
            AC, left[0], on=c.me, kind="enhancement", until=When.ENCOUNTER
        ) if left[0] > 0 else None

    c.watch(TurnStart, wanes, until=When.ENCOUNTER)


@power("i894p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a summoning power of 5th level or lower",
       on=Trigger(PowerUsed, _reagent(5, Keyword.SUMMONING),
                  "you use a summoning power"))
def i894p1(c: Cast) -> None:
    """Temporary hit points for the summoned creature, and its first miss
    rerolled.

    **The second half is written and `c.reroll_attack(on=)` was never the
    gap.** `ev=` names the roll when the roll is not `c.trigger`, which is
    what a watcher over the servant's own attack has. The parameter landed
    for banked rerolls and reaches another creature's roll unchanged. #677.

    *"The first time it misses"* is a latch and not `once=`: `c.watch(...,
    once=True)` is spent by the first **event**, and the first attack a
    summoned creature makes is usually a hit. So the watch sees every roll
    and the list below is what spends it, which is the difference between
    "its first miss" and "its first attack".

    **Read off `roll.result` at `AttackRolled`, before the miss resolves.**
    That is the only moment a reroll buys anything -- `p10354`'s own marker
    records why `PowerResolved` is too late -- and `resolve` attaches the
    live `AttackResult` to that event for exactly this.

    `keep="new"` is the card: *"you reroll that attack roll but must use the
    second result."* Not `"best"`, which is the commoner printed wording and
    would make this item strictly better than it is.
    """
    spent: list[int] = []
    mine = list(c.servants())
    for who in mine:
        c.temp_hp(5, on=who)

    def first_miss(roll: Any) -> None:
        if spent or roll.attacker not in mine:
            return
        result = getattr(roll, "result", None)
        if result is None or result.hit:
            return
        spent.append(1)
        c.reroll_attack(ev=roll, keep="new")

    c.watch(AttackRolled, first_miss, until=When.ENCOUNTER,
            label=f"{c.ref} reroll")


# -- level 8 ----------------------------------------------------------------


@power("i1008p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a necrotic power of 5th level or lower",
       on=Trigger(PowerUsed, _reagent(5, Keyword.NECROTIC),
                  "you use a necrotic power"))
def i1008p1(c: Cast) -> None:

    def landed(ev: Hit) -> None:
        c.vulnerable(5, DamageType.NECROTIC, on=ev.target, until=When.EONT)

    _on_my_next_hit(c, landed, until=When.EOT)


@power("i1186p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1186p1(c: Cast) -> None:
    """"You drink the elixir. Once before the end of the encounter, you can
    use a free action when you make an attack roll and dislike the result.
    You gain a +2 bonus to that attack roll."

    **Two moments, so the row arms rather than acts.** Drinking is the
    minor action this power spends; the +2 is bought later, on a roll the
    drinker dislikes. `once=True` is "once before the end of the
    encounter" and `until=When.ENCOUNTER` is the rest of that sentence.

    "Dislikes the result" is `c.may`: the holder is asked, because a +2 on
    a roll that already hit is wasted and the card gives the choice.

    `c.boost_roll` is the verb the old note said did not exist -- it
    reaches into a roll that has landed and recomputes the outcome from
    the untouched natural, so a 1 stays a miss.
    """
    def dislikes(ev: Any) -> None:
        if ev.attacker == c.me and c.may("add 2 to that attack roll"):
            c.boost_roll(2, kind="attack")

    c.watch(AttackRolled, dislikes, until=When.ENCOUNTER, on=c.me,
            once=True, label=f"{c.ref} regret")


@power("i1190p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1190p1(c: Cast) -> None:
    """A replaced defence is a delta laid in the window the roll is
    re-judged in -- `_wards` has the argument. The old note said a modifier
    cannot say "equals 25"; one laid at the right moment says exactly that.

    25 is this rung; the paragon numbers are out of scope."""
    _wards(c, FORT, 25)


@power("i1192p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1192p1(c: Cast) -> None:
    """As i1190p1, for Reflex."""
    _wards(c, REF, 25)


@power("i1194p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1194p1(c: Cast) -> None:
    """As i1190p1, for Will."""
    _wards(c, WILL, 25)


@power("i1770p1", level=8, cls=ITEM, usage=DAILY,
       action=ActionType.IMMEDIATE_REACTION, reach=PERSONAL, target=SELF,
       trigger="you are damaged by an attack",
       on=Trigger(DamageApplied, targets_me, "you are damaged"))
def i1770p1(c: Cast) -> None:
    """"You can no longer shift" is `c.cannot_shift`, which is exactly that and
    not `c.immobilized`."""
    if c.may("spend a healing surge", who=c.me):
        c.spend_surge(on=c.me)
    else:
        c.save(on=c.me)
    c.cannot_shift(on=c.me, until=When.ENCOUNTER)


@power("i2043p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2043p1(c: Cast) -> None:
    """A dream at the next extended rest."""


@power("i2080p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2080p1(c: Cast) -> None:
    """The choice of lightning or thunder is made when the one-shot is
    spent, not when the potion is drunk. "Against a single attack" is the
    hold ending on the first blow -- see i2074p1."""
    c.spend_surge(on=c.me)

    def brace(who: int) -> None:
        _ending_after_one_blow(
            c, who,
            c.resist(15, _element(c, DamageType.LIGHTNING, DamageType.THUNDER),
                     on=who, until=When.EOT),
        )

    c.give(fn=brace, on=c.me, cost=ActionType.IMMEDIATE_INTERRUPT)


@power("i2513p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you use a healing power of 6th level or lower",
       on=Trigger(PowerUsed, _reagent(6, Keyword.HEALING),
                  "you use a healing power"))
def i2513p1(c: Cast) -> None:
    """"The target of the power" is a target, not a hit, so the
    declaration may be read for it."""
    for who in _reagent_targets(c):
        c.heal(5, on=who)


@power("i3010p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a conjuration power of 6th level or lower",
       on=Trigger(PowerUsed, _reagent(6, Keyword.CONJURATION),
                  "you use a conjuration power"))
def i3010p1(c: Cast) -> None:
    """Two traps in one row. `PowerUsed` is announced **above** the body
    of the power it answers, so the conjuration does not exist yet and
    looking for it here finds nothing -- the whole row was silent. It is
    `PowerResolved` for the same use that says it is on the board, and the
    reagent's own resolution arrives first, which is what the ref check
    is for.

    "Enemies adjacent to it" is then an aura 1 hung on the conjuration --
    `c.aura(on=)` follows anything with a position -- carrying the penalty
    through `c.grants_in`, so a creature that walks up afterwards takes it
    and one that walks away stops. Untyped: the card prints a bare -2."""
    spent_on = getattr(c.trigger, "power", "")
    before = set(c.conjurations())

    def arrived(ev: PowerResolved) -> None:
        if getattr(ev, "power", "") != spent_on:
            return
        for thing in c.conjurations():
            if thing in before or c.made_by(thing) != c.me:
                continue
            ring = c.aura(1, on=thing, until=When.ENCOUNTER)
            c.grants_in(ring, "attack", -2, side="enemy", kind="untyped")

    c.watch(PowerResolved, arrived, until=When.EOT)


def _against_something_big(c: Cast, who: int) -> bool:
    """Is `who` standing beside a wall, or beside an object its own size?

    Two readers, because the card names two things. The map's own walls are
    `world.grid.blocking` -- the question `powers/fighter/level_1_b.py` and
    `powers/ranger/level_6_sb.py` each write out -- and the furniture is
    `c.scenery`, whose entity ids carry a `Position` that `c.size_of`
    reads. `c.scenery` alone was the wrong half: it sees no walls, so a
    board with no furniture in it answered no.
    """
    theirs = squares(c.world, who)
    if any(sq in c.world.grid.blocking for sq in spread(theirs, 1) - theirs):
        return True
    mine = c.size_of(who).order
    return any(
        c.size_of(thing).order >= mine
        for thing in c.scenery(within=1, of=who)
    )


@power("i3273p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION])
def i3273p1(c: Cast) -> None:
    """The minor action is banked, and "until you attack" ends the hold
    the one-shot lays.

    The third end is written now, and it is checked on each *step* rather
    than once at the end of a move: a push and a teleport strand the
    drinker as surely as a walk does. The same check runs the moment the
    hold is laid, because "until you are not adjacent" is already false for
    somebody who spends the banked minor out in the open.
    """

    def blend(who: int) -> None:
        held = c.conceal(on=who, total=True, until=When.ENCOUNTER)
        if held is None:
            return
        _ends_when_you_attack(c, held, who)

        def strand() -> None:
            if not _against_something_big(c, who):
                c.end_effect(held, why=f"{c.ref}: nothing to blend against")

        def strayed(ev: Moved) -> None:
            if ev.actor == who:
                strand()

        c.watch(Moved, strayed, until=When.ENCOUNTER, on=who,
                label=f"{c.ref} cover")
        strand()

    c.give(fn=blend, on=c.me, cost=MINOR)


@power("i3276p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3276p1(c: Cast) -> None:
    """A defence set to a number, as i1190p1.

    *Which* defence is fixed when the elixir is made and is carried by no
    column, so it is asked of the decider each time the row runs, the way
    `_element` asks for a damage type rather than guessing one here.

    The card prints 17 plus the item's level, which is 25 at this rung."""
    _wards(c, c.choose([FORT, REF, WILL, AC], "the warded defence") or FORT, 25)


@power("i3279p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3279p1(c: Cast) -> None:
    """Levitation is a fly speed of 1: the four squares are vertical and
    a move's worth of height is what `c.mode` grants."""
    c.mode("fly", 1, on=c.me, until=When.ENCOUNTER)


@power("i3284p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3284p1(c: Cast) -> None:
    """An hour of breathing underwater."""


@power("i3296p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1), target=YOU_OR_ONE_ALLY, keywords=[Keyword.ILLUSION])
def i3296p1(c: Cast) -> None:
    """"Until he or she moves or attacks" is two ends and neither is a
    `When`, so the encounter clock is the outer bound and both are taken
    off by hand. `Moved` rather than `MoveStart`: the printed line is
    about having moved, and the dust should survive a move that is
    refused.

    `c.invisible` is one of the methods that defaults to the **caster**,
    so "yourself or an adjacent ally" has to name who: without `on=` this
    row hid the drinker and left the ally plainly visible."""
    who = c.target
    hold = c.invisible(on=who, until=When.ENCOUNTER)
    if hold is None or who is None:
        return
    _ends_when_you_attack(c, hold, who)
    spent: list[bool] = []

    def stirred(ev: Moved) -> None:
        if spent or ev.actor != who:
            return
        spent.append(True)
        c.end_effect(hold)

    c.watch(Moved, stirred, until=When.ENCOUNTER)


@power("i3299p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE])
def i3299p1(c: Cast) -> None:

    def coated(ev: Hit) -> None:
        c.ongoing(5, DamageType.FIRE, on=ev.target)

    c.apply_poison(coated)


@power("i3300p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBlast(3), target=EACH_OTHER)
def i3300p1(c: Cast) -> None:
    """Barring both is `c.no_cover`, which takes the benefit away from
    whoever is being looked at.

    Losing what is already up reads the holds rather than their labels:
    `c.world.effects.of` lists what is standing on the target,
    invisibility is a `HIDDEN_FROM` relation naming it and concealment is
    a modifier called `"concealment"`, so a hold from any row comes off.
    The label match this replaces reached only the two spellings
    `c.invisible` and `c.conceal` happen to stamp, which left a monster's
    own hiding trait alone.

    A hold that hides *and* does something else goes entirely, which is
    the coarseness `c.end_effect` has always had; stripping one relation
    off a live effect is `durations.remove` and is not what the printed
    line says. Concealment from terrain is untouched either way -- that
    is the ground, not a hold on the creature."""
    foe = c.target
    if foe is None:
        return
    c.no_cover(until=When.SAVE_ENDS)
    for held in list(c.world.effects.of(foe)):
        hidden = any(
            kind is Relation.HIDDEN_FROM and who == foe
            for kind, who, _watcher in held.relations
        )
        concealed = any(mod.what == "concealment" for _eid, mod in held.mods)
        if hidden or concealed:
            c.end_effect(held, why=f"{c.ref} stripped it")


#: The seven eggs, as what each one's zone deals and how much it obscures.
#: Keyed by the damage because that is what tells them apart without
#: printing a word of any of their headings -- six signatures over seven
#: eggs, the two untyped ones sharing their damage *and* their rider and
#: differing only in a clause nothing here can say.
#: Each egg as `(damage types, how obscured, what the rough ground is)`.
#:
#: **The third element is the exemption, said as a kind of going.** Two of
#: the varieties print "creatures that have earth walk ignore the zone's
#: difficult terrain" and one prints the same of ice walk -- and that is not
#: a predicate on the zone: earth walk *is* three `c.ignores_difficult`
#: words and ice walk is one, and `World.difficult(for_=)` drops a square
#: whose kind the mover ignores. So naming the going exempts every earth
#: walker on the board without naming one, which is the correction `p16097`
#: made about this very ability and `p16470` and `batch_h.p16064` make about
#: earth walk. #703-adjacent; the marker was `c.zone(exempt_if=)`.
#:
#: `True` for the four varieties that print **no** exemption, which is the
#: honest label there: nobody is at home in that ground and nobody is meant
#: to be.
#: **The two varieties that print a granted minor action of their own**,
#: as coined refs. The fourth element on `_EGGS` is what the table's own
#: comment predicted: *"a fourth element on this tuple is what would tell
#: two otherwise identical signatures apart."*
#:
#: **Named for the mechanic, not the variety.** The obvious formulaic ref
#: here is the printed variety name, and all seven of those are printed
#: names -- so `i3569p1:<variety>` would put one in a tracked file.
#: "slide" and "pull" are rules words and carry the same information.
#: The ref convention is `#1484`'s and `#1494` is the worked example.
_EGG_SLIDE = "i3569p1:slide"
_EGG_PULL = "i3569p1:pull"

_EGGS: tuple[
    tuple[tuple[DamageType, ...], str, bool | str, str], ...
] = (
    # **One entry for the two untyped varieties, and what it now means has
    # narrowed.** Both print the same damage, the same save-or-fall-prone
    # and the same earth-walk exemption; they differ in one clause each,
    # and this entry used to carry *neither* of those. It now carries the
    # first -- the owner's opportunity-action slide of whatever falls prone
    # inside the zone, armed in the body because only the body has the
    # zone -- so the entry reads as that variety outright and the other is
    # simply not offered. Splitting the pair is a content change rather
    # than an engine gap and so takes no symbol: `c.cannot_stand` already
    # says the other one's clause exactly, and a fourth element on this
    # tuple is what would tell two otherwise identical signatures apart.
    ((DamageType.UNTYPED,), "", "rubble", ""),
    ((DamageType.COLD,), Light.DARK, "ice", ""),
    ((DamageType.COLD, DamageType.LIGHTNING), Light.DIM, True, _EGG_SLIDE),
    ((DamageType.LIGHTNING, DamageType.THUNDER), "", True, _EGG_PULL),
    ((DamageType.FIRE, DamageType.POISON), Light.DIM, True, ""),
    ((DamageType.FIRE,), "", True, ""),
)


def _egg_zone(c: Cast):  # noqa: ANN202
    """The zone this egg laid, or `None`.

    Found by **owner and label**, which is what the parent gives it:
    `c.zone(..., label=c.ref)`. A granted row runs later and in its own
    `Cast`, so it cannot be handed the zone object -- and reading
    `zones.all()` is the idiom content already uses for this.
    """
    for zid, zone in c.world.zones.all():
        if zone.owner == c.me and zone.label == "i3569p1":
            return zid, zone
    return None


@power(_EGG_SLIDE, level=8, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=NO_TARGET)
def i3569p1_slide(c: Cast) -> None:
    """*"As a minor action, you slide each slowed creature in the zone up
    to 3 squares."* One of the two varieties' granted actions, printed
    inside `i3569p1` with no id of its own. #1484, #1495.

    **Every slowed creature, not a chosen one**, which is the printed
    word: the card says *each*. So no `c.choose` and no target line --
    the pool is the zone's occupants filtered by the condition.

    `at-will` because the card prints no limit on it, and the grant's own
    `When.ENCOUNTER` is what ends it. The sibling `_EGG_PULL` is the
    other variety's and they are deliberately two rows: the two clauses
    differ in verb, distance and rider, so one row with a branch would
    have to ask which variety laid the zone.
    """
    found = _egg_zone(c)
    if found is None:
        return
    zid, _zone = found
    for who in sorted(c.world.zones.occupants(zid)):
        if c.is_(Condition.SLOWED, on=who):
            c.slide(3, on=who)


@power(_EGG_PULL, level=8, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=NO_TARGET)
def i3569p1_pull(c: Cast) -> None:
    """*"As a minor action, you pull each creature in the zone up to 2
    squares toward the zone's central square. A creature that would be
    pulled into the zone's central square falls prone instead."* #1495.

    **The rider is a substitution, not an addition** -- *"falls prone
    **instead**"* -- so a creature whose pull would land it on the centre
    is knocked down where it stands rather than moved and then knocked
    down. Read before the pull, because afterwards the two are
    indistinguishable.

    The centre is the zone's own, which `Zone.squares` gives: the burst
    was laid from one square and that square is the one the card means.
    Taken as the median of the footprint rather than remembered
    separately, so a zone that has been moved still answers.

    **`anchor=` and not `to=`**, which is the near miss worth naming:
    `to=` means *land exactly here*, so a creature four squares out was
    asked to cross four on a pull of two and simply did not move --
    measured, it stayed put with no error. `anchor=` is the point being
    pulled toward, which is what *"toward the zone's central square"*
    says.
    """
    found = _egg_zone(c)
    if found is None:
        return
    zid, zone = found
    squares = sorted(zone.squares)
    if not squares:
        return
    centre = squares[len(squares) // 2]
    for who in sorted(c.world.zones.occupants(zid)):
        here = c.world.get(who, Position)
        if here is None:
            continue
        if _toward(here.square, centre) == centre:
            c.prone(on=who)
            continue
        c.pull(2, on=who, anchor=centre)


def _toward(here: Square, centre: Square) -> Square:
    """Where one square of pull from `here` lands, going to `centre`.

    One step on each axis, which is how a pull moves: a creature two
    squares diagonal of the centre reaches it in two, so "would be pulled
    into the central square" is asked of the step rather than of the
    distance.
    """
    dx = (centre[0] > here[0]) - (centre[0] < here[0])
    dy = (centre[1] > here[1]) - (centre[1] < here[1])
    return (here[0] + dx, here[1] + dy)


def _egg_rider(c: Cast, kinds: tuple[DamageType, ...], who: int) -> None:
    """What the egg lays on top of its 5 damage, by variety.

    The untyped pair is the save-or-fall, the two cold ones are the slow,
    and the two fire ones burn -- as **one** hold of both types, which is
    what `dtypes=` is for and what the printed "ongoing fire and poison
    damage" means. The lightning-and-thunder egg adds no condition at all,
    so it falls off the end rather than taking somebody else's branch.
    """
    if kinds == (DamageType.UNTYPED,):
        if not c.save(on=who, bare=True, against=c.ref):
            c.prone(on=who)
    elif DamageType.COLD in kinds:
        c.slowed(on=who, until=When.SOTNT)
    elif DamageType.FIRE in kinds:
        c.ongoing(5, dtypes=kinds, on=who)


@power("i3569p1", level=8, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(5, 10), no_provoke=True, target=NO_TARGET, keywords=[Keyword.ZONE])
def i3569p1(c: Cast) -> None:
    """Seven eggs on one card, asked of the decider the way `_element`
    asks for a damage type -- the choice *is* the variety.

    **Not `c.hazard`, and that is the point of the rewrite.** A hazard
    bites on entering the zone as well as on starting a turn there, and
    this card says only the second; `c.burns` carries one damage type where
    three of these eggs deal two; and neither can lay the condition the
    variety adds. One `TurnStart` watcher says all three, and needs no
    once-per-turn latch because a turn starts once.

    **The exemptions are written and `c.zone(exempt_if=)` was not the
    gap.** "Creatures that have earth walk ignore the zone's difficult
    terrain" is the `difficult=` **label**, not a predicate: earth walk is
    three `c.ignores_difficult` words, ice walk is one, and
    `World.difficult(for_=)` drops a square whose kind the mover ignores.
    `p16097` made this correction about ice walk and `p16470` about earth
    walk -- *"naming the going is what exempts them, and it exempts every
    other earth walker on the board too."* `_EGGS` carries the going per
    variety.

    **The prone-slide is written and `c.on_prone_in(zone)` was never an
    engine gap.** The old note had the shape of it right -- *"as an
    opportunity action, you slide a creature that falls prone in the zone
    up to 2 squares"* "is not a line in the action menu at all; it is a
    trigger with a slide as its payout" -- and then marked the trigger as
    missing. Every piece of it was already here:

    * falling prone is announced as a `ConditionApplied` carrying
      `Condition.PRONE`, and ending or answering a hold from inside that
      window is the tree's settled arrangement -- `Effects.apply` installs
      before it announces, so nothing gets a turn in between
      (`powers/fighter.p2230`, `powers/warlord.p10128`,
      `monsters/level_02/misc_sa._shrug_off_prone`);
    * *"in the zone"* is `c.world.zones.occupants`, which the `TurnStart`
      watcher above already asks and which `Zones.refresh` keeps current on
      every square a creature leaves or enters -- so a creature knocked
      down where it stands is answered for correctly;
    * and this row **lays most of that prone itself**, in `_egg_rider`'s
      save-or-fall branch. A watch rather than a line appended there,
      because the card says *"a creature that falls prone in the zone"* and
      not "a creature this zone knocks down": a shove, a feat or another
      card putting somebody down inside the region is the same sentence.
      One watch covers both and cannot double-pay -- `_egg_rider`'s own
      prone arrives through the same announcement.

    **The opportunity action is modelled as the once-per-turn bound and
    nothing else**, which is `c.latched(..., per_turn=True)`: the window is
    `(round, initiative slot)`, so a second creature falling in the same
    region on the same turn is not slid and one falling on the next turn
    is. What that does not model is the other half of an opportunity
    action -- that it is not available on your own turn -- and the only way
    to reach that here is for the owner to be standing in its own zone and
    fall down in it.

    **The untyped variety is now one printed variety rather than two.**
    See `_EGGS`: the entry pays this slide, so it reads as the variety that
    prints it, and the sibling that prints a standing-up clause instead is
    not offered. That is a content split -- `c.cannot_stand` says the other
    clause exactly -- so it takes no symbol here, because a symbol would
    claim an engine gap that does not exist.

    **The two granted minor actions land now.** Two varieties print one
    of their own -- a slide of every slowed creature in the zone, and a
    pull of every creature toward its central square with a fall for
    anything pulled into it -- printed in full with no id of their own.
    Camille's ruling on `#1484` settled how such a card gets a ref, so
    they are `_EGG_SLIDE` and `_EGG_PULL`, declared above and handed over
    by `c.grant_row` for the encounter. `#1494` is the worked example and
    `#1495` is this.

    The **fourth element** on `_EGGS` names which -- and that is the
    element the table's own comment predicted it would need, *"to tell
    two otherwise identical signatures apart."* Four of the six entries
    carry `""`, because five of the seven printed varieties grant
    nothing.
    """
    kinds, dark, rough, granted = (
        c.choose(list(_EGGS), "the egg's element") or _EGGS[0])
    zone = c.zone(c.area(), label=c.ref, until=When.ENCOUNTER,
                  difficult=rough, obscured=dark)
    # **The variety's own minor action, handed over for the encounter.**
    # Printed in full inside this card with no id of its own, so it is
    # declared under a coined ref -- `#1484`'s ruling, `#1494`'s shape.
    # Two of the seven varieties print one and the rest print none, which
    # is the `""` on four of the `_EGGS` rows.
    if granted:
        c.grant_row(granted, on=c.me, until=When.ENCOUNTER)

    def at_dawn(ev: TurnStart) -> None:
        who = ev.actor
        if ev.ghost or who not in c.world.zones.occupants(zone):
            return
        c.world.damage(c.me, who, 5, kinds[0], detail=f"{c.ref} zone",
                       dtypes=kinds)
        _egg_rider(c, kinds, who)

    c.watch(TurnStart, at_dawn, until=When.ENCOUNTER, label=f"{c.ref} bite")

    if kinds != (DamageType.UNTYPED,):
        return

    spent = f"{c.ref} footing"

    def fell(ev: ConditionApplied) -> None:
        if ev.condition is not Condition.PRONE:
            return
        if ev.target not in c.world.zones.occupants(zone):
            return
        if c.latched(spent, per_turn=True):
            return
        c.latch(spent, per_turn=True)
        c.slide(2, on=ev.target)

    c.watch(ConditionApplied, fell, until=When.ENCOUNTER, label=spent)


@power("i3577p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i3577p1(c: Cast) -> None:
    c.resist(5, DamageType.FIRE, on=c.me, until=When.ENCOUNTER)
    c.bonus("damage", 2, on=c.me, kind="power", until=When.ENCOUNTER,
            when=_keyword_gate(Keyword.FIRE))

    def spent(ev: ActionPointSpent) -> None:
        if ev.actor == c.me:
            c.heal(5, on=c.me)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, once=True)


@power("i3578p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       narrative=("skill:endurance",),
       despite_cannot_act=True)
def i3578p1(c: Cast) -> None:
    """The note below said *"being inside something that ate you is not a
    state the board has"*, and now it is: `Relation.SWALLOWED_BY`, which
    `c.inside` reads and `c.disgorge` undoes. #1489.

    **Two branches and the card chooses between them, so this is an
    `if`.** *"If you are inside a creature that has swallowed you"* is the
    first; *"if you swallow the seed"* is the second, and a character
    inside something is plainly taking the first. The daze lands on
    different creatures in each -- the swallower in one, the caster in the
    other -- which is the whole reason they cannot be collapsed.

    `When.SOTNT` in both arms reads correctly for each: the card says
    *"until the start of its next turn"* for the swallower and *"until
    the start of your next turn"* for the caster, and the hold is laid on
    whoever is dazed, so the clock is theirs.

    **Measured both branches.** Inside a host, the seed disgorges the
    caster and dazes the **host**, not the caster; swallowed as a seed, it
    dazes the caster and nobody else.

    **And one of the two kinds of swallow in this tree puts the row out
    of reach, which is the `dropped=`.** `m412a2` and `m6109a3` impose
    `Condition.REMOVED`, which is `cannot_act`, so `dsl.use` refuses this
    row before the body runs -- measured: the victim stays inside and the
    host is not dazed. The card plainly allows it: *"if you are inside a
    creature that has swallowed you, and you release the seed"*. The
    other three swallows grab or stun instead, the victim can act, and
    the clause pays exactly as printed.

    **The symbol is `m6109a3`'s, not a new one.** That row -- one of the
    two swallows that removes its victim -- already carries
    `dropped=("c.waive(cannot_act)",)` for the identical sentence:
    *"the card lets the swallowed creature act and hit this creature
    back, where `Condition.REMOVED` is `cannot_act`"*. Minting a second
    name for one gap is what makes `todo.py` report half a family ready,
    so this waits on the same word. `c.waive`'s vocabulary is closed and
    `cannot_act` is not in it. See `#1473` for why widening `can_act`
    instead is not the fix: every sub-offer gates on it independently.

    Carries `narrative=("skill:endurance",)` for the one clause with no
    combat meaning: *"ending or preventing the effect of any ingested
    substance you consumed by swallowing within the last minute"*. A
    minute is ten rounds, nothing in a fight is an ingested substance
    with a lingering effect, and the engine holds no record of what a
    character swallowed before the encounter began."""
    host = c.disgorge(on=c.me)
    if host >= 0:
        c.dazed(on=host, until=When.SOTNT)
        return
    c.dazed(on=c.me, until=When.SOTNT)


@power("i813p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a radiant power of 5th level or lower",
       on=Trigger(PowerUsed, _reagent(5, Keyword.RADIANT),
                  "you use a radiant power"))
def i813p1(c: Cast) -> None:

    def landed(ev: Hit) -> None:
        c.vulnerable(5, DamageType.RADIANT, on=ev.target, until=When.EONT)

    _on_my_next_hit(c, landed, until=When.EOT)


# -- level 9 ----------------------------------------------------------------


@power("i2077p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i2077p1(c: Cast) -> None:
    """The spec prints the amount as a monster's ref; the ladder above it
    -- 15 at level 29, a step of 5 a tier -- puts the heroic rung at 5."""
    c.spend_surge(on=c.me)
    c.regeneration(5, on=c.me, until=When.ENCOUNTER, while_bloodied=True)


@power("i2081p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2081p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.temp_hp(15, on=c.me)


@power("i2852p1", level=9, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a fear power of 5th level or lower",
       on=Trigger(PowerUsed, _reagent(5, Keyword.FEAR),
                  "you use a fear power"))
def i2852p1(c: Cast) -> None:
    """"To end any effect of the power" is the save context's `label`,
    which is the ref of the row that laid the hold -- so the penalty
    bites only on saves against this power's own effects and not on
    every save the target makes."""
    spent_on = getattr(c.trigger, "power", "")

    def laid_by_it(ctx: dict[str, Any]) -> bool:
        return ctx["label"].split()[:1] == [spent_on]

    for who in _reagent_targets(c):
        c.penalty("save", 2, on=who, until=When.ENCOUNTER, when=laid_by_it)


@power("i3064p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i3064p1(c: Cast) -> None:

    def coated(ev: Hit) -> None:
        c.ongoing(5, DamageType.POISON, on=ev.target)

    c.apply_poison(coated)


@power("i3278p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3278p1(c: Cast) -> None:
    """The draught ends itself on a natural 1 or 2, which is read off
    `AttackRolled.natural` -- both bonuses go together.

    **Re-pointed, and the damage bonus is narrowed twice.**
    `query.is_basic_attack()` named a reader for something the context
    already says: `power` on the damage side is the ref of the row that
    rolled the blow, and the engine's own two basics are `basic.MELEE` and
    `basic.RANGED` -- two string constants. So "of melee basic attacks and
    of ranged basic attacks" is one membership test, and the bonus used to
    apply to every attack in the fight.

    "**With thrown weapons**" is the second narrowing and the context does
    reach it after all: `ctx["ranged"]` says which branch is rolling and
    `Gear` says what is in hand, which is how
    `features.strikers._weapon_attack` picks a weapon off the same two keys.
    A thrown blade is not `Gear.ranged` -- that property answers "can this
    be *fired*" -- so the ranged basic's weapon is `Gear.main`, and
    `Weapon.thrown` is a field on it."""
    from combat_engine.engine.basic import MELEE, RANGED

    def paid(ctx: dict[str, Any]) -> bool:
        row = ctx.get("power")
        if row == MELEE:
            return True
        if row != RANGED:
            return False
        gear = c.world.get(c.me, Gear)
        if gear is None:
            return False
        arm = gear.ranged if ctx.get("ranged") and gear.ranged else gear.main
        return arm is not None and arm.thrown is not None

    holds = [
        c.bonus("skill:athletics", 2, on=c.me, kind="power",
                until=When.ENCOUNTER),
        c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, when=paid),
    ]

    def fumbled(ev: AttackRolled) -> None:
        if ev.attacker != c.me or ev.natural > 2:
            return
        for hold in holds:
            c.end_effect(hold)

    c.watch(AttackRolled, fumbled, until=When.ENCOUNTER, on=c.me, once=True)


@power("i463p1", level=9, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       attack=Attack(DEX, vs=REF, plus=3))
def i463p1(c: Cast) -> None:
    if c.strike():
        c.immobilized(until=When.SAVE_ENDS)
        c.grants_advantage(until=When.SAVE_ENDS, to="team")
        c.penalty("attack", 2, until=When.SAVE_ENDS)


@power("i667p1", level=9, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use an acid power of 5th level or lower",
       on=Trigger(PowerUsed, _reagent(5, Keyword.ACID),
                  "you use an acid power"))
def i667p1(c: Cast) -> None:

    def landed(ev: Hit) -> None:
        c.vulnerable(5, DamageType.ACID, on=ev.target, until=When.EONT)

    _on_my_next_hit(c, landed, until=When.EOT)


# -- level 10 ---------------------------------------------------------------


@power("i1265p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION])
def i1265p1(c: Cast) -> None:
    """A draught that buys a move action's worth of teleporting.

    **Written.** The note below is the symbol's own history and it was
    right: `c.grant_action` knew `shift` and `stand` and nothing else, so
    there was no word for this and no reader behind one. `c.teleport_as`
    is `c.shift_as`'s sibling now and `actions._teleports` is the reader.

    `until=When.EONT` is the printed *"before the end of your next
    turn"*, which is what makes this a draught rather than a stance --
    every other caller of this family takes the `When.STANCE` default.

    **The second-dose clause is unreachable and that is measured, not
    assumed.** *"If you consume another before the end of the encounter,
    you teleport 2 fewer squares"* needs a second copy of this item, and
    `chargen` deals two consumables sampled **without replacement** from
    a pool of 193 -- so no character is ever dealt two of these. It is the
    same unreachable shape `#1238` records for a second potion of any
    kind: a block's budget is its printed `usage=`, so even given one the
    row is `expended`. Written down rather than carried as a marker,
    because a marker names a symbol and there is none to name -- what is
    missing is a second copy of an object.

    "You can use a move action to teleport 5 squares" is a way of
    moving granted for a while; `c.grant_action` knows shift and stand
    and silently eats anything else."""
    from combat_engine.engine.types import ActionType as _AT

    c.teleport_as(_AT.MOVE, 5, on=c.me, until=When.EONT)


@power("i1297p1", level=10, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE],
       trigger="you use a fire power of 7th level or lower",
       on=Trigger(PowerUsed, _reagent(7, Keyword.FIRE),
                  "you use a fire power"))
def i1297p1(c: Cast) -> None:
    """"Each target" is about targets rather than hits."""
    for who in _reagent_targets(c):
        c.ongoing(5, DamageType.FIRE, on=who)


@power("i1370p1", level=10, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a cold power of 7th level or lower",
       on=Trigger(PowerUsed, _reagent(7, Keyword.COLD),
                  "you use a cold power"))
def i1370p1(c: Cast) -> None:
    """"No effect if the power already immobilizes the target" is what
    the engine does anyway: the second hold is the same hold."""

    def landed(ev: Hit) -> None:
        c.immobilized(on=ev.target, until=When.SAVE_ENDS)

    _on_my_next_hit(c, landed, until=When.EOT)


@power("i1444x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1444x1(c: Cast) -> None:
    """Dim light, two squares out -- and dim light is an attack penalty.

    **The one-line docstring was the whole reason this was `out_of_combat`,
    and it describes a combat fact.** `query.light_concealment` turns a
    light level into a `Cover` that `resolve.attack_mods` takes the larger
    of, so a stone that dims its own two squares conceals whoever is
    standing in them -- its carrier included. #686.

    `c.dim` and not `c.light`: this *lowers* the level where that one
    raises it, and the two are different operations rather than a signed
    radius. #687."""
    c.dim(2, on=c.me, until=When.ENCOUNTER)


@power("i1444p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(2, 5), target=NO_TARGET,
       keywords=[Keyword.RADIANT, Keyword.ZONE])
def i1444p1(c: Cast) -> None:
    """The zone stands. What it pays out is "as if it had taken radiant
    damage", which is the creature's own vulnerability read back at it.

    **The marker is gone and the body did not change, which is the whole
    of this.** `c.consume_item()` named the spending of the object, and
    `#1233` put that in the engine rather than in a verb: `i1444` is a
    `Consumable`, a dealt character carries two, and `dsl.use` takes the
    entry out of `Gear.carried` when the used row's own entry is one the
    creature holds. Measured on this row -- `carried` goes `['i1444']` to
    `[]` and the use announces `ItemConsumed(item='i1444', by='i1444p1')`.

    So the clause the marker named is paid, by the engine, for every
    consumable at once rather than row by row. The note below about "one
    gap, one symbol, six rows" was right about the gap and wrong about
    where it would be closed.

    **The payout is written now.** The previous note said it was writable
    once `c.vulnerabilities()` landed and then left the body a bare zone, so
    the row had a stale marker *and* a missing clause its own docstring had
    already cleared.

    **Untyped on purpose.** The number *is* the creature's radiant
    vulnerability, so dealing it as radiant damage would have the resolver
    add the vulnerability on top and pay double. "Affected as if it had
    taken radiant damage" is the amount, not the type.

    **Re-pointed off `c.consume()`, which was a one-row synonym.**
    `wondrous.i3466p2` carries `c.consume_item()` for the identical clause
    -- *"an item cannot take itself off its own wearer"* -- and three more
    rows in `hands.py`, `arms.py` and `waist.py` carry it for the step
    before that, which is the same hole seen from the other side: nothing
    in the tree holds an expendable, so nothing can spend or destroy one.
    One gap, one symbol, six rows, rather than this file minting its own
    word for the slot. The rename history above is now two hops --
    `c.expend()` to `c.consume()` to this -- and the second hop is the one
    worth keeping, since `c.expend_row` spends a *use* and not the
    thing."""
    zone = c.zone(c.area(), until=When.ENCOUNTER)

    def scorch(who: int) -> None:
        if not c.is_kind("undead", on=who):
            return
        worth = c.vulnerabilities(on=who).get(DamageType.RADIANT, 0)
        if worth > 0:
            c.flat(worth, on=who)

    def arriving(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            scorch(ev.actor)

    def dawning(ev: TurnStart) -> None:
        if ev.actor in c.world.zones.occupants(zone):
            scorch(ev.actor)

    c.watch(ZoneEntered, arriving, until=When.ENCOUNTER, on=c.me)
    c.watch(TurnStart, dawning, until=When.ENCOUNTER, on=c.me)


@power("i1703p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1703p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.temp_hp(15, on=c.me)
    c.resist(5, DamageType.ACID, on=c.me, until=When.ENCOUNTER)


@power("i1928p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1), target=ONE_ALLY)
def i1928p1(c: Cast) -> None:
    """"Or take damage equal to your healing surge value instead" is the
    branch for a creature with no surges left."""
    who = c.target if c.target is not None else c.me
    if not c.spend_surge(on=who):
        c.flat(c.surge_value(of=who), on=who)
    c.cure(Condition.PETRIFIED, on=who)


@power("i2562p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2562p1(c: Cast) -> None:
    """"You are considered to be raging", which is a `When.STANCE` effect
    whose label carries `RAGE`.

    **The marker's premise was the wrong half of the question.** It said
    rage "is a barbarian's own state and nothing else reads it" -- but a
    row wanting to be *considered* raging does not need a reader, it needs
    a writer, and `powers.barbarian.rage` is both: `enter` lays the stance
    and `raging` answers off `Effects.stance_of` plus the word in the
    label. So a stance laid here is what two dozen "while raging" riders
    in that class ask about, `f593` and `f1720` among them. That file
    records the same correction twice over rows that called the *gate*
    missing when it had answered all along.

    **Gated on not already raging**, which is the one judgement in the
    row: a wearer in a real rage is already everything this clause makes
    them, and replacing that rage with a blank one would take its mods and
    its watchers away. Anything else standing *is* displaced, because
    `c.stance` ends what it replaces -- which the card does not say and is
    the price of modelling rage as a stance at all. `rage.py` made that
    call ("a stance in everything but the printed keyword") and every rage
    power in the class already pays it; a special case here would instead
    drop the clause silently on any wearer who happens to hold one. Worth
    knowing that the audit board's caster holds a stance, so a guard on
    "no stance at all" would have left this clause unexercised."""
    if not raging(c.world, c.me):
        c.stance(on=c.me, label=f"{c.ref} {RAGE}")
    _soulfang(c)


@power("i2565p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2565p1(c: Cast) -> None:
    c.bonus("speed", 2, on=c.me, kind="power", until=When.ENCOUNTER)
    _soulfang(c)


@power("i2752p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i2752p1(c: Cast) -> None:
    c.bonus("damage", 6, on=c.me, kind="power", until=When.ENCOUNTER)


@power("i2845p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.LIGHTNING])
def i2845p1(c: Cast) -> None:
    """"Each enemy within 2 squares of the target; the target does not
    take this damage" -- so the creature that was hit is left out."""

    def struck(ev: Hit) -> None:
        for foe in c.within(2, of=ev.target, side="enemy"):
            if foe != ev.target:
                c.flat(2, dtype=DamageType.LIGHTNING, on=foe)

    _on_each_hit(c, struck)


@power("i3063p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3063p1(c: Cast) -> None:
    """"Against the next attack that deals fire damage to it" is one
    blow's worth, and the order is what makes it sayable: `deal_damage`
    reads the vulnerability and announces `DamageApplied` afterwards, so
    the blow that spends the hold still gets it. No saving throw -- the
    card gives none -- so the encounter clock is the outer bound."""

    def struck(ev: Hit) -> None:
        victim = ev.target
        hold = c.vulnerable(5, DamageType.FIRE, on=victim,
                            until=When.ENCOUNTER)
        if hold is None:
            return
        spent: list[bool] = []

        def burnt(hurt: DamageApplied) -> None:
            if spent or hurt.target != victim or hurt.dtype is not DamageType.FIRE:
                return
            spent.append(True)
            c.end_effect(hold)

        c.watch(DamageApplied, burnt, until=When.ENCOUNTER)

    _on_each_hit(c, struck)


@power("i3280p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3280p1(c: Cast) -> None:
    """One reroll banked for whichever of three rolls comes first.

    `i2068p1`'s shape with the net cast wider: the card says *"a failed
    skill check, attack roll, or saving throw"*, so it is three watches
    sharing one use rather than three uses. `spent` is that sharing, and
    without it the elixir pays out three times -- once per kind -- which is
    the easy way to write this and is wrong.

    **`once=True` cannot do the sharing**, which is why the flag is here:
    that argument is per `c.watch`, and three watches each hold their own.
    It is still passed, so each kind also cannot fire twice if the shared
    flag were ever removed.

    "Failed" is read off each roll rather than assumed, and the three
    events say it three different ways:

    * an attack that missed -- `result.hit`, recomputed when the roll
      settles;
    * a skill check's `success`, **not** `passed`, which is what the first
      draft of this row guessed and which would have been
      `getattr(..., True)` for ever -- a clause that never fires, read as a
      clause that never fails;
    * a saving throw's `saved`, which its own docstring says exists so
      "reroll it" has somewhere to go.

    One honest limit on the skill-check half: `SkillCheck` is a `Decision`
    announced **before its modifiers are totalled**, so `success` is settled
    for a save and provisional for a check. Nothing on this board rolls a
    skill check in a fight, so the clause is untested rather than wrong --
    said here rather than left for the next reader to discover.

    The action point the card also costs is chargen's and not a clause
    this row is missing -- `c.spend_action_point` is the caster's own
    resource and the row is drunk on your turn.
    """
    spent: list[int] = []

    def ready() -> bool:
        return not spent

    def take() -> None:
        spent.append(1)

    def bad_attack(ev: Any) -> None:
        if not ready() or getattr(ev, "attacker", None) != c.me:
            return
        result = getattr(ev, "result", None)
        if result is None or getattr(result, "hit", True):
            return
        if c.may("reroll the attack, and keep the second result"):
            take()
            c.reroll_attack(ev=ev, keep="new")

    def bad_check(ev: Any) -> None:
        if not ready() or getattr(ev, "actor", None) != c.me:
            return
        if getattr(ev, "success", True):
            return
        if c.may("reroll the skill check, and keep the second result"):
            take()
            c.reroll_check(ev=ev, keep="new")

    def bad_save(ev: Any) -> None:
        if not ready() or getattr(ev, "actor", None) != c.me:
            return
        if getattr(ev, "saved", True):
            return
        if c.may("reroll the saving throw, and keep the second result"):
            take()
            c.reroll_save(ev=ev, keep="new")

    for event, fn in ((AttackRolled, bad_attack), (SkillCheck, bad_check),
                      (SavingThrow, bad_save)):
        c.watch(event, fn, until=When.ENCOUNTER, on=c.me, once=True,
                label=c.ref)


@power("i3286p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3286p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.bonus("speed", 2, on=c.me, kind="power", until=When.ENCOUNTER)


@power("i3289p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i3289p1(c: Cast) -> None:
    """As i3288p1: the surge is spent when there is one, and a bloodied
    drinker with none regains the hit points anyway."""
    if c.spend_surge(on=c.me) or c.bloodied(on=c.me):
        c.heal("2d8", plus=10, on=c.me)


@power("i3292p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3292p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.resist(25, on=c.me, until=When.EONT)


@power("i3293p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3293p1(c: Cast) -> None:
    c.spend_surge(on=c.me)
    c.extra_action(MOVE, on=c.me)


@power("i3337p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(1), target=EACH_ENEMY,
       keywords=[Keyword.COLD, Keyword.NECROTIC],
       attack=Attack(vs=WILL, printed=13))
def i3337p1(c: Cast) -> None:
    """Two damage types, so two burns: ongoing damage of one type does not
    stack but different types do, which is what the card wants. Barring
    *temporary* hit points is the clause with nothing to set.

    **The analysis below was right and the fix went the other way, which
    is worth keeping.** It said `TempHP` *"wants to be a `Decision`"*
    because `resolve.temp_hp` emits it after writing `health.temp`, so
    there is no moment to refuse -- all true. But the refusal does not
    need an event at all: `temp_hp` already reads a `Mods` term on the
    **receiver** two lines above, so the clause is a key on the same
    creature rather than a cancellable moment. `no_temp_hp`, checked
    before the non-stacking test so a refused grant cannot displace a pool
    the creature already holds.

    That also keeps the warning the note gives: nothing here puts a pool
    back by hand, which is the state-the-engine-derives shape it names.

    `c.no_healing(temp_hp=True)` lays both halves of the printed sentence
    on one hold, so they end together. `p14204` and `m5496a0` print the
    same clause."""
    if not c.strike():
        return
    victim = c.target
    c.ongoing(5, DamageType.COLD)
    c.ongoing(5, DamageType.NECROTIC)
    c.no_healing(until=When.SAVE_ENDS, temp_hp=True)
    c.grants_advantage(until=When.SAVE_ENDS)
    if victim is not None:
        c.on_attack(lambda ev: c.penalty("save", 2, on=victim, once=True),
                    by=victim, until=When.SAVE_ENDS)


@power("i3588p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(10), no_provoke=True, target=YOU_OR_ONE_ALLY)
def i3588p1(c: Cast) -> None:
    """"Until the end of 1d4 of its turns" is counted, not clocked, and
    `When` has no turn count -- so the hold runs on the encounter and a
    `TurnEnd` watcher takes it off on the right one. A creature that
    cannot act still takes its turn, which is what makes the count
    reachable; a ghost turn is not one of its turns."""
    who = c.target
    hold = c.condition(Condition.REMOVED, until=When.ENCOUNTER)
    if hold is None or who is None:
        return
    left = [c.roll("1d4")]

    def ticks(ev: TurnEnd) -> None:
        if ev.actor != who or ev.ghost or not left:
            return
        left[0] -= 1
        if left[0] <= 0:
            left.clear()
            c.end_effect(hold)

    c.watch(TurnEnd, ticks, until=When.ENCOUNTER)


@power("i844p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ACID])
def i844p1(c: Cast) -> None:

    def struck(ev: Hit) -> None:
        c.ongoing(2, DamageType.ACID, on=ev.target)

    _on_each_hit(c, struck)


@power("i969p1", level=10, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION],
       trigger="you use a teleport power of 10th level or lower")
def i969p1(c: Cast) -> None:
    """Two squares on the blink, spent as a free action before it.

    **The old note had the order backwards and that is why it was
    refused.** It said the teleport has already happened by the time
    anything is announced -- true of a *reaction* to the move, and this is
    not one. The card says "expend this reagent **when you use** a power
    with the teleport keyword", which is a free action the holder spends
    first; `Cast.teleport` then reads `_extra_every(mover, "teleport")`
    before it offers a square, so the two squares are there when the
    distance is computed. Nothing has to watch the move at all.

    **The one-shot is content-side, which is how this store already does
    it.** `c.extend_every` has no `once=` and does not need one: entries in
    `Powers.extra_squares` *add*, and the tree's answer for "grant once" is
    to hold the effect and let it go rather than to spend it inside the
    reader -- `feats/styles.py` says so in as many words, *"the live effect
    is held and re-checked rather than counted"*.

    So the grant is ended on the first teleport that uses it. `MoveEnd`
    carries `kind_` and fires **after** the move completes, which is the
    right edge: `Cast.teleport` has already read `_extra_every` and added
    the two squares by then, so this turn's blink keeps them and the next
    one does not. `MoveStart` would have been wrong in the obvious way --
    it fires before the first step, so ending there would cancel the very
    move the reagent was spent on.

    Watching `MoveEnd` rather than `Moved` for the same reason: `Moved`
    fires per square, so a two-square teleport would end the grant halfway
    through its own distance.

    **The printed level gate is not the gap and takes no marker.** "Of up to
    10th level" cannot narrow anything at heroic tier, where no power is
    higher, and the `Level 20` and `Level 30` lines are out of scope like
    every other item's."""
    me = c.me
    hold = c.extend_every("teleport", 2, until=When.EONT)
    if hold is None:
        return

    def blinked(ev: MoveEnd) -> None:
        """Give the two squares back once one teleport has had them."""
        if ev.actor != me or getattr(ev, "kind_", "") != "teleport":
            return
        c.end_effect(hold)

    c.watch(MoveEnd, blinked, until=When.EONT, on=me, label=c.ref)
