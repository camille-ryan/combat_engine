"""The heroic item blocks the slot-by-slot waves did not reach.

Everything here is a category with no wearable slot: boons, gifts, mounts,
companions, familiars, brands and training. Nothing declares an item --
the level, the price, the ladder and the base-item restriction are columns
in `game.db` -- and a `Level 11:` or `Level 21:` line is paragon, so only
the heroic number is written.

Six judgements run through the file.

* **A mount item is written on whichever end of the relation holds it.**
  Barding sits on the animal and a saddle's power belongs to the rider, so
  `_the_mount` reads `c.mount()` first and falls back to "I am the thing
  being ridden". Rows whose whole content is the animal's carrying
  capacity are `out_of_combat=True`; there is no encumbrance model and
  inventing one would be inventing a rule.
* **Fortune Cards are a deck the engine does not have.** Every block whose
  benefit is drawing, discarding or choosing one carries `c.draw()`. Where
  a card clause sits beside a plain skill bonus the bonus is written and
  the card half is `dropped=`.
* **"While X" is a gate, not a duration.** `Mod.applies` is asked every
  time a modifier is read, so a closure that ignores the context and
  looks at the board answers "while you are bloodied", "while you are not
  bloodied" and "while you are within 5 squares of your companion" at the
  moment the question is put. These rows used to read the condition once,
  when the trait armed, and carried `When.UNBLOODIED` and
  `c.bonus(compute=)` for a duration and a recompute that are not what is
  wanted. `_bloodied_gate` and `_near_companion` are the two shapes.
* **A skill bonus is a real modifier where it is unconditional** --
  `armour.py` set that -- and is left unwritten where the card gates it on
  a circumstance, which is `narrative=("skill:athletics",)` and not a
  marker: no check is rolled for jumping, so there is no verb to wait on.
  Over-applying "+5 to jump" to every Athletics check is worse than not
  writing it. "Skill
  checks", with no skill named, is the blanket `skill` key rather than
  seventeen guesses: `skills.modifier` adds it to every check.
* **A saving throw can be asked what it is against.** `Effects.save`
  builds the modifier context out of the hold's own label, keywords,
  `conditions` and `ongoing`, so "against fear or charm effects" is
  `_save_keywords` and "against the slowed, immobilized and restrained
  conditions" is `_save_conditions`. The *event* carries `keywords`,
  `when_` and `granted_via` and **not** the burn, which is why a row
  answering a save rather than modifying one cannot narrow. The answer
  itself is not missing: `c.reroll_save(keep="best")` is "roll twice and
  use either result", so what `i3455x1` waits on is `SavingThrow.dtypes`
  -- empty exactly when the effect deals no ongoing damage, so one field
  settles both "ongoing" and "fire or radiant".
* **`Bloodied` carries `actor` and `source`**, so "an enemy bloodies you,
  but does not reduce you to 0" is exact: `_bloodied_by_a_foe` asks the
  first half, and `resolve.deal_damage` emits the event only while
  `hp > 0`, which is the second.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.powers.druid.summons import close_on, nearest
from combat_engine.engine import (
    AC,
    ANY_FACE,
    AT_WILL,
    DAILY,
    EACH_ALLY,
    EACH_OTHER,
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
    REGISTRY,
    SELF,
    STANDARD,
    WILL,
    YOU_AND_EACH_ALLY,
    ActionPointSpent,
    ActionSpent,
    ActionType,
    AdjacencyGained,
    Attack,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    ConditionApplied,
    Damage,
    DamageApplied,
    DamageRolled,
    DamageType,
    Dropped,
    EffectApplied,
    Forced,
    ForcedMove,
    Health,
    Hit,
    InitiativeRolled,
    Keyword,
    Melee,
    Miss,
    MoveEnd,
    Pick,
    Position,
    PowerResolved,
    PowerUsed,
    Ranged,
    Relation,
    RelationSet,
    RoundStart,
    SavingThrow,
    SecondWind,
    Size,
    SkillCheck,
    Square,
    Summon,
    Summoned,
    SurgeSpent,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    Usage,
    When,
    World,
    about_me,
    both,
    by_me,
    by_melee,
    closed_on_me,
    get,
    my_check,
    power,
    query,
    spread,
    targets_me,
)
from combat_engine.engine.components import Defences, Powers
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.movement import overrun
from combat_engine.engine.movement import stand as get_up
from combat_engine.engine.query import concealment_of, unseen_by
from combat_engine.engine.types import Cover

ITEM = "item"

#: The four conditions a save-bonus clause in this file names, kept in one
#: place so the rows that lay the bonus and the rows that answer the
#: condition read the same list.
_HELD = (
    Condition.SLOWED,
    Condition.IMMOBILIZED,
    Condition.RESTRAINED,
)


# -- shared reading of the board --------------------------------------------


def _skills(c: Cast, value: int, *names: str, kind: str = "item") -> None:
    """Lay one bonus per named skill. There is no key for a set of them."""
    for name in names:
        c.bonus(f"skill:{name}", value, on=c.me, until=When.ENCOUNTER, kind=kind)


#: The minor-action attack `i2980p1` offers once a round, printed inside
#: its own card with no id of its own. Coined by rule from the parent --
#: Camille's call on `#1484`, with `#1494` the worked example -- and named
#: for the mechanic so no printed word reaches a tracked file.
_BLESSING_ATTACK = "i2980p1:attack"


@power(_BLESSING_ATTACK, level=5, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=NO_TARGET)
def i2980p1_attack(c: Cast) -> None:
    """*"On each of your turns, you can take a minor action once per round
    to make the following attack against an enemy in the zone. Attack:
    level + 5 vs. Reflex. Hit: the target is immobilized until the start
    of your next turn."* -- printed inside `i2980p1` with no id of its
    own. #1484, #1496.

    **"Once per round" is a latch, because `Usage` has no such member.**
    The four are at-will, encounter, daily and recharge, and none caps a
    thing that is not a power -- so the header is `AT_WILL` and
    `c.latched` carries the cadence. `per_turn=False` is the round
    window, which is what the card says; `per_turn=True` would be the
    initiative slot and would let a second use through on an action
    point.

    **"On each of your turns" needs nothing**: the cost is a minor
    action, and a creature only spends those on its own turn.

    The bonus is read, not written: `_item_level(c) + 5` is the printed
    *"level + 5"*, and `c.attack` rather than a header `printed=` for the
    reason `i3037x1`'s note gives -- `world.scaling.trim` would re-level
    a `printed=` against the holder, where this number is the item's.
    """
    found = next(((zid, z) for zid, z in c.world.zones.all()
                  if z.owner == c.me and z.label == "i2980p1"), None)
    if found is None:
        return
    zid, _zone = found
    spent = f"{_BLESSING_ATTACK} this round"
    if c.latched(spent):
        return
    inside = [e for e in sorted(c.enemies())
              if e in c.world.zones.occupants(zid)]
    if not inside:
        return
    victim = c.choose(inside, "which enemy in the zone") or inside[0]
    c.latch(spent)
    if c.attack(_item_level(c) + 5, REF, on=victim).hit:
        c.immobilized(on=victim, until=When.SOTNT)


def _item_level(c: Cast) -> int:
    """"Equal to this boon's level" -- the row's own level, not the wearer's."""
    row = get(c.ref)
    return row.level if row is not None else c.level


def _surges(c: Cast) -> int:
    """How many healing surges the caster has left."""
    health = c.world.get(c.me, Health)
    return 0 if health is None else health.surges


def _the_mount(c: Cast) -> int | None:
    """The animal a mount item is about.

    Barding and a saddle sit on the beast; a rider's item names the beast
    it is riding. Whichever end of the relation the board hung the item
    on, this is the animal.
    """
    ridden = c.mount()
    if ridden is not None:
        return ridden
    return c.me if c.rider() is not None else None


def _keep_better_initiative(c: Cast) -> int:
    """"Roll twice and use the higher result", for want of `keep=`.

    `c.reroll_initiative` always takes the new number, so the second roll is
    made and then undone when it is worse: `Encounter.adjust_initiative` --
    which is what `c.initiative` calls -- writes `Initiative.rolled` back by
    the delta and re-splices the order, so the undo restores both halves of
    what the first roll had. The cost is a reroll announced and then
    reversed, which `keep=` on `c.reroll_initiative` would not pay.
    """
    from combat_engine.engine.components import Initiative

    held = c.world.get(c.me, Initiative)
    before = held.rolled if held is not None else 0
    after = c.reroll_initiative()
    if after < before:
        c.initiative(before - after, on=c.me)
        return before
    return after


def _square_of(c: Cast, eid: int) -> Square | None:
    pos = c.world.get(eid, Position)
    return None if pos is None else pos.square


def _free_near(c: Cast, of: int, radius: int = 1) -> Square | None:
    """An unoccupied square within `radius` of somebody, for a "to" clause."""
    here = _square_of(c, of)
    if here is None:
        return None
    grid = c.world.grid
    for sq in sorted(spread({here}, radius)):
        if sq != here and grid.occupant(sq) is None:
            return sq
    return None


def _melee_ctx(ctx: dict[str, Any]) -> bool:
    """"Melee attacks" from a damage context, which carries no `attacker`
    and no `ranged` -- so the reach has to come off the power."""
    row = get(ctx.get("power") or "")
    return row is not None and row.reach is not None and row.reach.kind == "melee"


def _dtype_gate(*types: DamageType) -> Callable[[dict[str, Any]], bool]:
    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("dtype") in types

    return gate


def _keyword_gate(*words: Keyword) -> Callable[[dict[str, Any]], bool]:
    def gate(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and any(w in row.keywords for w in words)

    return gate


def _against(foe: int) -> Callable[[dict[str, Any]], bool]:
    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") == foe

    return gate


def _opportunity(ctx: dict[str, Any]) -> bool:
    return bool(ctx.get("opportunity"))


def _crit_ctx(ctx: dict[str, Any]) -> bool:
    return bool(ctx.get("crit"))


def _ranged_weapon_ctx(ctx: dict[str, Any]) -> bool:
    """"Ranged weapon attacks" -- two keys, and only one of them was read.

    `ctx["ranged"]` is the shape and says nothing about what the attack was
    made with, so on its own it pays out against an implement attack and a
    monster's breath as well: 2,819 rows are ranged and **650** of them
    carry `Keyword.WEAPON`. The keyword comes off the power, the way
    `_keyword_gate` and nine rows elsewhere in the tree read it, and the
    gate is live rather than dead -- 512 of the 1,642 ranged monster rows
    carry it.
    """
    return bool(ctx.get("ranged")) and _keyword_gate(Keyword.WEAPON)(ctx)


def _save_keywords(*words: Keyword) -> Callable[[dict[str, Any]], bool]:
    """Save gate: the row that laid the hold printed one of these words.
    `Effects.save` builds the context with `durations.keywords_of`, which
    reads them off the label -- that row's ref."""
    wanted = set(words)

    def gate(ctx: dict[str, Any]) -> bool:
        return bool(wanted & set(ctx.get("keywords", ())))

    return gate


def _on_second_wind(c: Cast, fn: Callable[[], None]) -> None:
    """Arm "when you use your second wind" for the rest of the fight.

    `SecondWind` is the announcement. This used to sniff `EffectApplied`
    for a label beginning "second-wind", which only matched when the
    action menu ran it: `c.second_wind(on=ally)` labels the effect with
    the *calling row's* ref, so a leader row handing somebody a second
    wind was silently invisible here.
    """

    def seen(ev: SecondWind) -> None:
        if ev.actor == c.me:
            fn()

    c.watch(SecondWind, seen, until=When.ENCOUNTER, on=c.me)


def _bloodied_gate(c: Cast, wanted: bool) -> Callable[[dict[str, Any]], bool]:
    """"While you are bloodied", and its other half, as a live gate.

    `Mod.applies` is asked every time a modifier is read, so a closure
    that ignores the context and looks at the wearer answers the question
    at the moment it is put -- which is what "while" means. These rows
    used to read it once, when the trait armed, and carried
    `When.UNBLOODIED` for the duration they wanted instead; there is no
    duration to want, because the gate is not a duration.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        return c.bloodied(on=c.me) is wanted

    return gate


def _near_companion(c: Cast, beast: int, radius: int) -> Callable[..., bool]:
    """"While you are within N squares of your companion", read live."""

    def gate(ctx: dict[str, Any]) -> bool:
        return c.distance(beast) <= radius

    return gate


def _vulnerable_to(c: Cast, eid: int, dtype: DamageType) -> bool:
    """Does this creature take extra from that type right now?

    `Defences.vulnerable` is the store `c.vulnerable` writes to, and
    `c.resistances` reads the other half of the same component; there is
    no reader for this half yet.
    """
    held = c.world.get(eid, Defences)
    return bool(held and held.vulnerable.get(dtype, 0))


def _flanking_with(c: Cast, mate: int, foe: int) -> bool:
    """Do the wearer and one named creature hold opposite sides of `foe`?

    `query.flanked_by` asks whether *anybody* holds the other side, and
    the card names which creature it has to be, so the pairing is made
    here out of the same two pieces that function uses. `can_flank` is
    deliberately not asked: that permission is what a beast needs before
    it counts as *an ally* holding a side, and this card is the printed
    line granting it.
    """
    from combat_engine.engine import query

    if not (
        query.adjacent(c.world, c.me, foe)
        and query.adjacent(c.world, mate, foe)
        and query.can_act(c.world, c.me)
        and query.can_act(c.world, mate)
    ):
        return False
    space = query.squares(c.world, foe)
    return any(
        c.world.grid.flanks(a, b, space)
        for a in query.squares(c.world, c.me)
        for b in query.squares(c.world, mate)
    )


def _save_conditions(*conditions: Condition) -> Callable[[dict[str, Any]], bool]:
    """Save gate: the hold being saved against carries one of these.

    `Effects.save` puts the effect's own `conditions` in the context, so
    "a +2 bonus to saves against being slowed, immobilized or restrained"
    is a gate rather than a bonus to every save in the fight.
    """
    wanted = set(conditions)

    def gate(ctx: dict[str, Any]) -> bool:
        return bool(wanted & set(ctx.get("conditions", ())))

    return gate


def _bloodied_by_a_foe(world: World, me: int, ev: Any) -> bool:
    """An enemy put the wearer past the half-hit-point line.

    `resolve.deal_damage` emits `Bloodied` only while `hp > 0`, so the
    printed "but does not reduce you to 0 hit points" needs nothing here.
    """
    who = getattr(ev, "source", None)
    return (
        getattr(ev, "actor", None) == me
        and who is not None
        and query.team(world, who) is not query.team(world, me)
    )


def _my_crit(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "attacker", None) == me and getattr(ev, "critical", False)


def _crit_on_me(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "critical", False)
        and getattr(ev, "attacker", None) != me
    )


def _my_crit_with(*words: Keyword) -> Callable[[World, int, Any], bool]:
    def gate(world: World, me: int, ev: Any) -> bool:
        if not _my_crit(world, me, ev):
            return False
        row = get(getattr(ev, "power", "") or "")
        return row is not None and any(w in row.keywords for w in words)

    return gate


def _hit_by_me_with(*words: Keyword) -> Callable[[World, int, Any], bool]:
    def gate(world: World, me: int, ev: Any) -> bool:
        if getattr(ev, "attacker", None) != me:
            return False
        row = get(getattr(ev, "power", "") or "")
        return row is not None and any(w in row.keywords for w in words)

    return gate


def _used_with(*words: Keyword) -> Callable[[World, int, Any], bool]:
    """"You use an arcane power" -- read off `PowerUsed`, whose subject is
    `actor` and whose row is `power`."""

    def gate(world: World, me: int, ev: Any) -> bool:
        if getattr(ev, "actor", None) != me:
            return False
        row = get(getattr(ev, "power", "") or "")
        return row is not None and any(w in row.keywords for w in words)

    return gate


def _at_will_hit(world: World, me: int, ev: Any) -> bool:
    """"You hit an enemy with an unaugmented at-will attack power."

    A predicate is handed `(world, me, event)` and no `Cast`, so the
    augment half is asked in the body instead, where `c.points_spent` is.
    """
    if getattr(ev, "attacker", None) != me:
        return False
    row = get(getattr(ev, "power", "") or "")
    return row is not None and row.usage is Usage.AT_WILL


def _unaugmented(c: Cast) -> bool:
    return c.points_spent(getattr(c.trigger, "power", "") or "") == 0


def _had_advantage(world: World, me: int, ev: Any) -> bool:
    """"The attacker has combat advantage against you."

    The live `AttackResult` rides on the attack events as a plain
    attribute; asking `has_combat_advantage` again is too late, because a
    one-shot grant has already been spent by then.
    """
    if getattr(ev, "target", None) != me:
        return False
    return bool(getattr(getattr(ev, "result", None), "advantage", False))


def _held_condition(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "condition", None) in _HELD
    )


def _prone_on_me(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "condition", None) is Condition.PRONE
    )


def _marked_on_me(world: World, me: int, ev: Any) -> bool:
    """`RelationSet`, not `ConditionApplied`: a mark is a relation and is
    only mirrored into `Conditions`, so nothing announces it as a
    condition and a trigger declared on that one is silently false."""
    return (
        getattr(ev, "kind_", None) is Relation.MARKED_BY
        and getattr(ev, "target", None) == me
        and getattr(ev, "source", None) in query.enemies(world, me)
    )


def _dominated_on_me(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "kind_", None) is Relation.DOMINATED_BY
        and getattr(ev, "target", None) == me
    )


def _forced_on_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "target", None) == me and getattr(ev, "source", None) != me


def _bears(label: str) -> Callable[[World, int], bool]:
    """"The creature subject to your X" as a `requires=` gate.

    A row whose only target is the bearer of another row's hold is not
    usable until that hold exists, and saying so is better than offering
    it and having it do nothing.
    """

    def gate(world: World, eid: int) -> bool:
        from combat_engine.engine import query

        for other in query.creatures(world):
            if other == eid:
                continue
            for eff in world.effects.of(other):
                if eff.source == eid and label in eff.label:
                    return True
        return False

    return gate


def _something_tiny(world: World, eid: int) -> bool:
    """A Tiny creature within 5 squares, for the polymorph's entry gate."""
    from combat_engine.engine import query

    for other in query.creatures(world):
        pos = world.get(other, Position)
        if other == eid or pos is None or pos.size is not Size.TINY:
            continue
        if query.distance_between(world, eid, other) <= 5:
            return True
    return False


def _arcane_rows(usage: Usage, level: int) -> list[str]:
    """The attack rows an arcane character class prints, by ref.

    "A power from an arcane class" is `Power.cls` and `Keyword.ARCANE`
    together. There is no power-source column to read, and the keyword on
    its own lets in the handful of martial rows that print it; the two
    together come to the six classes and nothing else.

    The `p` is load-bearing: `cf:` rows carry a class, a usage and a
    keyword list too, and the first pass here offered a warlock's class
    feature as an at-will power to choose from. Attack rows only, which
    is exactly what two of the three cards say and the useful reading of
    the third.
    """
    return sorted(
        ref
        for ref, row in REGISTRY.items()
        if ref.startswith("p")
        and row.cls
        and row.cls != ITEM
        and row.usage is usage
        and row.level <= level
        and row.attack is not None
        and Keyword.ARCANE in row.keywords
    )


def _restorable(c: Cast, usage: Usage) -> list[str]:
    """Spent rows of one usage, for a row that hands a use back."""
    out = []
    for ref in c.expended(on=c.me):
        row = get(ref)
        if row is not None and row.usage is usage:
            out.append(ref)
    return out


def _item_dailies(c: Cast, who: int, *, unspent: bool) -> list[str]:
    """That creature's daily **item** blocks, spent or still in hand.

    `c.expended` reads only the spent half and only ever for one creature
    at a time, which is what the old marker asked a new argument for. The
    complement is already a method: `Powers.available(ref)` is "known and
    not used up", so one pass over `Powers.all` answers either side of
    the question for any creature on the board.

    `cls == ITEM` is what makes it an item power rather than a class one,
    which is the narrowing the printed line carries and `_restorable`
    does not make.
    """
    held = c.world.get(who, Powers)
    if held is None:
        return []
    out = []
    for ref in held.all:
        row = get(ref)
        if row is None or row.usage is not Usage.DAILY or row.cls != ITEM:
            continue
        if held.available(ref) is unspent:
            out.append(ref)
    return out


# -- level 1 ----------------------------------------------------------------


@power("i1613x1", level=1, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1613x1(c: Cast) -> None:
    """"While ridden": the resistance is laid only when the relation is
    actually set, so barding on a loose animal does nothing."""
    beast = _the_mount(c)
    if beast is not None:
        c.resist(5, on=beast, until=When.ENCOUNTER)


@power("i3365p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(10), target=NO_TARGET, out_of_combat=True)
def i3365p1(c: Cast) -> None:
    """The printed bonus is to speed *outside combat* and lasts eight
    hours, so there is no fight in which it applies."""


@power("i3476x1", level=1, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3476x1(c: Cast) -> None:
    _skills(c, 1, "diplomacy")


@power("i3476p1", level=1, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you make a skill check and dislike the result",
       on=Trigger(SkillCheck, my_check(), "you make a skill check"))
def i3476p1(c: Cast) -> None:
    """Declared on the check itself; "even if it's lower" is `keep="new"`."""
    c.reroll_check(keep="new")


@power("i636x1", level=1, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i636x1(c: Cast) -> None:
    _skills(c, 1, "acrobatics", "bluff")


@power("i636p1", level=1, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="an enemy marks you",
       on=Trigger(RelationSet, _marked_on_me, "an enemy marks you"))
def i636p1(c: Cast) -> None:
    c.cure(Condition.MARKED, on=c.me)
    c.shift(1)


# -- level 2 ----------------------------------------------------------------


@power("i1330p1", level=2, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit with a psionic power",
       on=Trigger(Hit, _my_crit_with(Keyword.PSIONIC),
                  "you score a critical hit with a psionic power"))
def i1330p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is not None:
        c.penalty("attack", 2, on=foe, until=When.EONT)


@power("i1713p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(5), target=YOU_AND_EACH_ALLY)
def i1713p1(c: Cast) -> None:
    """"You and each ally": the caster is not in an ally burst, so the
    once-per-power line pays the caster separately."""
    left = _surges(c)
    if c.first:
        c.temp_hp(left, on=c.me)
    c.temp_hp(left)


@power("i1866x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1866x1(c: Cast) -> None:
    beast = _the_mount(c)
    if beast is not None:
        for d in (FORT, REF, WILL):
            c.bonus(d, 1, on=beast, until=When.ENCOUNTER, kind="item")


@power("i1866p1", level=2, cls=ITEM, usage=AT_WILL, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an area attack would target the mount you are riding",
       on=Trigger(AttackDeclared, lambda w, me, ev: (
           getattr(ev, "target", None) is not None
           and getattr(ev, "target", None) != me),
           "an area attack would target your mount"))
def i1866p1(c: Cast) -> None:
    """`AttackDeclared` is announced once per target, so cancelling the
    one aimed at the mount takes the mount out of the attack and leaves
    the rest of the burst standing. The area half is not asked: the
    predicate gets no reach it can trust before the branch is chosen."""
    beast = c.mount()
    if beast is not None and getattr(c.trigger, "target", None) == beast:
        c.cancel()


@power("i2403x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2403x1(c: Cast) -> None:
    """`Miss` carries no defence, but `AttackRolled` does and is announced
    for the same swing, so the two are matched on attacker and row rather
    than paying on every miss. Read off the settled `Miss` rather than
    comparing the roll to the defence in the earlier window, where a row
    answering the attack can still move either number."""
    aimed: dict[tuple[int, str], str] = {}

    def rolled(ev: AttackRolled) -> None:
        if ev.target == c.me:
            aimed[(ev.attacker, ev.power)] = str(ev.vs)

    def missed(ev: Miss) -> None:
        if ev.target != c.me or ev.attacker == c.me:
            return
        if aimed.pop((ev.attacker, ev.power), "") == "fort":
            c.temp_hp(5, on=c.me)

    c.watch(AttackRolled, rolled, until=When.ENCOUNTER)
    c.watch(Miss, missed, until=When.ENCOUNTER)


@power("i2588p1", level=2, cls=ITEM, usage=DAILY, action=FREE,
       reach=CloseBurst(1), target=NO_TARGET, keywords=[Keyword.ZONE],
       trigger="you hit an enemy with an attack",
       on=Trigger(Hit, by_me, "you hit an enemy with an attack", creature=True),
       no_provoke=True)
def i2588p1(c: Cast) -> None:
    """"Lightly obscured" is concealment, and `c.conceal` is a modifier
    with a gate the attack context is handed -- so it is laid on everybody
    once and asked, at each swing, whether that creature is standing in
    the zone then. Hanging it on the zone object would have been a second
    way of saying the same thing. The slide is armed on `TurnStart`
    because the printed line reads "starts its turn within the zone"."""
    area = c.area()
    c.zone(area, until=When.EONT)

    for who in {c.me, *c.allies(), *c.enemies()}:
        c.conceal(on=who, until=When.EONT,
                  when=lambda ctx, w=who: w in c.in_squares(area))

    def began(ev: TurnStart) -> None:
        if ev.actor in c.in_squares(area):
            c.slide(1, on=ev.actor)

    c.watch(TurnStart, began, until=When.EONT)


@power("i3380p1", level=2, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def i3380p1(c: Cast) -> None:
    c.move(max(1, c.speed_of() // 2))
    c.bonus("damage", 0, dice="1d6", on=c.me, until=When.EOT, once=True,
            when=_melee_ctx)


@power("i580x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       defect=(
           "the player-facing arcane defiling power this rides on is"
           " absent from the compendium, measured: 0 power rows name"
           " it and 0 power specs mention it, and no class_feature row"
           " does either, while 9 feat specs and this item's own text"
           " call for it by name -- so there is no entry to write the"
           " feature from and no symbol that could ever close (#878)"
       ))
def i580x1(c: Cast) -> None:
    """Re-aimed at the symbol `weapon.py` already uses for this feature:
    the whole property is a rider on a use of arcane defiling, which is
    not a declared row and announces nothing. `c.class_feature()` named
    a general reader nobody needs -- `cf:` refs exist and can be watched
    once this particular feature is one.

    **And the marker's own claim is now measured rather than asserted.**
    It used to say two paragon powers whose names mention defiling
    consume this one; there are none. 47 compendium entries carry the word
    in their printed name and they are 28 monsters, 10 paths and themes, 6
    feats, 2 traps and this item -- not one power row and not one class
    feature. The thing nine feats tell a character to use has no entry of
    its own, which is the gap and is not one this engine can close."""


# -- level 3 ----------------------------------------------------------------


@power("i1066x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1066x1(c: Cast) -> None:
    """The property is the permission to use `i1066p1`; the summon itself
    is that row and this one adds nothing to a fight."""


def _i1066_instinct(c: Cast, who: int) -> None:
    """*"It attacks a bloodied enemy if it can. Otherwise, it moves its
    speed to a square adjacent to the nearest enemy. If it can do neither
    of these and a bloodied ally is within its melee reach or charge
    distance, it attacks that ally instead."*

    Three choices in printed order, and the middle one is why this could
    not be written until now: the creature is `speed=0, modes={"fly": 6}`,
    and `query.speed` read `Movement.speed` alone, so every budget in
    `actions.py` offered it **0** squares. `close_on` would have returned
    `None` every time and the list would have collapsed onto the third
    branch -- the demon attacking a bloodied **ally** on any turn no
    bloodied enemy stood beside it, which is strictly worse than leaving
    the clause out. `query.speed` now falls back to a flier's own speed,
    measured over the corpus as **47 stat blocks** that were immobile.

    `close_on` and `nearest` come from the druid summon toolkit, which is
    where this printed tail was written once. Its module docstring carries
    the reason not to reach for `c.move` here: with no decider installed
    `c.move` takes the lowest-numbered reachable square, so a creature
    told to close on somebody *"reliably walked away from everybody"*. The
    helpers are generic despite their address -- nothing outside `druid/`
    imported them before this -- and duplicating them here would have
    meant re-deriving that trap.

    **`side="team"` and not `"ally"`** for the last branch, minus the
    creature itself. `c.within`'s `side` is read from the **caster**, and
    `"ally"` excludes the caster -- but the summoner is exactly who the
    demon turns on, so excluding them would have made the branch about
    everybody except its likeliest victim.

    Charge distance is its speed, so the last branch's radius is the
    larger of reach and that -- which for this block is the fly speed, the
    same number the middle branch now moves on.
    """
    reach = 1
    hurt_foes = [f for f in c.within(reach, of=who, side="enemy") if c.bloodied(f)]
    if hurt_foes:
        c.command(who, on=nearest(c, who, hurt_foes)[0])
        return
    if close_on(c, who) is not None:
        return
    run = max(reach, query.speed(c.world, who))
    hurt_friends = [
        a for a in c.within(run, of=who, side="team")
        if a != who and c.bloodied(a)
    ]
    if hurt_friends:
        c.command(who, on=nearest(c, who, hurt_friends)[0])


@power("i1066p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(10), no_provoke=True, target=NO_TARGET, keywords=[Keyword.SUMMONING],
       summon=Summon(
           per_defence={"ac": 2, "fort": 2}, speed=0, modes={"fly": 6},
           # *"your highest ability +4 vs. AC; 1d8 + your highest ability
           # modifier damage"*. **`Pick.HIGHEST` on both lines**, which is
           # what the card says and what a header can hold: the ability
           # depends on who read the scroll, so it is a rule here and
           # `Attack.ability_for` answers it per commander.
           #
           # The damage side was new in #1580 -- `Damage.bonus` took a flat
           # number or an ability named as a string, and this phrase is
           # neither, so written as a word it hit `_bonus_of`'s
           # `ValueError` and paid **0**.
           attack=Attack(Pick.HIGHEST, vs=AC, plus=4),
           damage=Damage("1d8", Pick.HIGHEST),
           instinctive=_i1066_instinct,
       ))
def i1066p1(c: Cast) -> None:
    """The block is printed in the power's own text and the spec carries
    all of it, so a missing block was the wrong hold: the defence
    offsets, the size and the hover are written.

    **Re-pointed off `c.best_ability()`, which this engine does not lack.**
    "Your highest ability" has two readers already and neither is a gap:
    `Pick.HIGHEST` says it in a header and `Attack.ability_for` resolves it
    per caster, and `c.ability_for()` says it in a body -- its documented
    fallback for a row with no attack line *is* the best modifier on the
    sheet. `p16535b` is the worked example and retired the same symbol for
    the same sentence: `c.damage("1d10", c.mod(c.ability_for()))`.

    **And "an inline block's attack line has nowhere to live" was false.**
    The header's `summon=` field is where it lives: `c.summon_inline` reads
    only hp, speed, defences, size and modes, and `c.command` reads the
    attack line off `get(c.ref).summon`. `p11840` declares the whole block
    in the header and spends it from the body, which is the convention.

    So what is left is **one** narrower thing, named above.

    * **`Damage.pick` has landed, and this bullet described it as missing
      for a day after it did.** `Damage.bonus` is `str | int | Pick` now
      and `Cast._bonus_of` resolves a `Pick` through
      `Attack(bonus).ability_for`, so the header's
      `damage=Damage("1d8", Pick.HIGHEST)` below pays the printed line
      instead of the old silent 0 -- `_bonus_of` had been running
      `Ability(bonus.lower())`, catching its own `ValueError` and
      returning nothing, so the line was the dice and no modifier on a
      row that audited green. `drivers.damage_pick` is the gate and
      asserts it on this ref.

      It was left in the `dropped=` tuple by the same change that fixed
      it, which is the stale-marker failure this tree keeps paying for --
      and `todo.py` could not catch it, because the symbol names
      `Damage.pick` while the field that grew the type is `Damage.bonus`.
      A symbol that names no real member can never be reported ARRIVED.
      Found by its **premise** rather than its name: the facility it
      describes is the one `Pick.HIGHEST` two lines below the decorator
      uses.
    * **`query.speed(mode=)`.** The Instinctive Effect is the *shape*
      `summons.hunt` already has -- a bloodied enemy beside it, otherwise
      close on the nearest, otherwise a bloodied ally within reach or
      charge distance -- and it must not be written yet, because this
      creature cannot move at all. The printed movement is a fly speed with
      hover, which is `speed=0, modes={"fly": 6}` by `Summon`'s own
      convention, and the budget every move is measured against is
      `query.speed`, which returns `Movement.speed`.

      **"Nothing reads a mode's number as a distance" was too strong and
      is corrected here.** `c.move(at=<mode>)` reads exactly that --
      `cast.py:5129` takes `mv.modes.get(at, 0)`, subtracts the ground
      speed and lends the difference for the length of the move -- and
      `c.mode`'s own docstring records "speed 0, fly 6" as a shape three
      blocks print and treats 0 as present-and-useless deliberately. So
      the engine does model this and the creature is not immobile in
      principle.

      What is true is narrower: **the default mover passes no mode.**
      Nothing in `actions` or the summon's own mover calls `c.move(at=)`,
      so the budget a summon is offered is `Movement.speed`, which is 0
      here. A row could reach the fly speed by naming it; the instinctive
      list cannot, because it does not ask.

      So the middle branch still cannot succeed and the list still
      collapses onto the last one -- the demon would attack a bloodied
      **ally** on every turn no bloodied enemy stood beside it, which is
      strictly worse than leaving the clause out. The conclusion holds;
      the reason given for it did not, and a false reason in a docstring
      is what sends the next reader to fix the wrong layer.

    Not markered, because the tree does not marker it and `p11840` and
    `p11841` say it in prose instead: **nothing offers a standard action to
    command a standing summon**, so `c.command` has no door but the
    Instinctive Effect. 36 inline blocks share that.

    **The Instinctive Effect is written now**, in `_i1066_instinct` above,
    and the marker is gone with it. What unblocked it was not a verb here
    but `query.speed` learning to read a flier's own speed: this creature
    is `speed=0, modes={"fly": 6}` and was one of **47 stat blocks** that
    could not move at all.

    **And the `Level 8:` line is out of reach rather than unimplemented**,
    which is worth saying because level 8 is inside the heroic band and so
    does not fall under the `Level 11:`/`21:` exemption. It upgrades the
    damage -- `1d10` and 5 extra against bloodied -- and `Summon.damage` is
    header data that cannot branch on the dealt plus. It never has to:
    `i1066`'s row is `base_level=3, scaling=1`, and `BUILD_OPTIONS`'
    own note records the rule -- *"the base level is what the engine
    deals"*. So the +2 copy is a higher-level item the dealer does not
    hand out, and the clause describes a rung no character reaches."""
    # **The block moved into the header, which is what makes the creature
    # usable at all.** Built here as an anonymous `Summon` it could be put
    # on the board and then neither commanded nor left to its own devices:
    # `c.command` *"reads the header's `summon=` line"* and
    # `Cast.instinctive` resolves a creature's block through
    # `get(Companion.ref).summon`, so both found `None` and returned
    # without doing anything. Measured on all three printed branches --
    # instinctive ran, and the demon neither moved nor hurt anybody.
    #
    # `p11840` is the convention and this is now the same two lines: the
    # whole block declared above, spent from the body through
    # `get(c.ref).summon`. The row's own docstring had already said so
    # before the header carried it.
    c.summon_inline(get(c.ref).summon)


@power("i1217x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1217x1(c: Cast) -> None:
    """"When you use the aid another action, you grant your ally a +4 bonus
    rather than +2."

    The granted amount is a knob now -- `MANOEUVRE_AID`, read by all three
    aid actions through `c.amount_for`. The card names only aid another and
    the symbol covers the three, which is right: a card raising "the bonus
    you grant" is raising one number the rules state once.
    """
    from combat_engine.engine.cast import MANOEUVRE_AID

    c.change_amount(MANOEUVRE_AID, 4, on=c.me, until=When.ENCOUNTER)


@power("i1217p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(5), no_provoke=True, target=ONE_ALLY, keywords=[Keyword.HEALING])
def i1217p1(c: Cast) -> None:
    if c.may("spend a healing surge"):
        c.surge()
    c.bonus("attack", 1, until=When.ENCOUNTER, once=True)


@power("i1247x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1247x1(c: Cast) -> None:
    fam = c.familiar()
    if fam is not None:
        for d in (AC, FORT, REF, WILL):
            c.bonus(d, 1, on=fam, until=When.ENCOUNTER, kind="item")


def _my_own_throw(world: World, me: int, ev: Any) -> bool:
    """A saving throw this creature just made. `SavingThrow.actor` rolls it."""
    return getattr(ev, "actor", None) == me


@power("i1354p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="a saving throw you have just rolled",
       on=Trigger(SavingThrow, _my_own_throw, "a throw you just rolled"))
def i1354p1(c: Cast) -> None:
    """"Gain a +2 power bonus to a saving throw you just rolled; use the
    new result."

    **Written.** The old note had the shape exactly right -- "`c.unsave`'s
    opposite, and nothing deeper" -- and `c.boost_roll` is that verb: it
    bumps `SavingThrow.bonus` and recomputes `saved` against the 10 the
    rules print once, which is the "use the new result" half.

    `kind="save"` because this card names the throw; the bare call would
    also answer an attack roll, which this one does not.
    """
    c.boost_roll(2, kind="save")


@power("i1579x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1579x1(c: Cast) -> None:
    """One speed key covers every movement mode, which is what the card
    says: the modes read the creature's speed.

    Untyped, because the card reads "increases by 1 square" and names
    no type. An item bonus and an untyped one are different numbers the
    moment anything else stacks with them.
    """
    beast = _the_mount(c)
    if beast is not None:
        c.bonus("speed", 1, on=beast, until=When.ENCOUNTER)


@power("i1646x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1646x1(c: Cast) -> None:
    """"Skill checks", with no skill named, is the blanket `skill` key:
    `skills.modifier` adds it to every check alongside the per-skill one,
    so there is nothing to enumerate."""
    c.bonus("skill", 2, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i1646p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(5), target=NO_TARGET)
def i1646p1(c: Cast) -> None:
    """"A single skill of your choice" -- the skill table is rules data,
    not flavour, so the choice is offered from it."""
    from combat_engine.engine.skills import SKILLS

    name = c.choose(sorted(SKILLS), "which skill")
    if name is None:
        return
    for who in (c.me, *c.within(5, side="team")):
        c.bonus(f"skill:{name}", 1, on=who, until=When.ENCOUNTER)


@power("i1697x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1697x1(c: Cast) -> None:
    _skills(c, 2, "intimidate", "perception")


@power("i1697p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you are knocked prone from an attack",
       on=Trigger(ConditionApplied, _prone_on_me, "you are knocked prone"))
def i1697p1(c: Cast) -> None:
    get_up(c.world, c.me)
    c.surge(on=c.me)


@power("i1700x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, dropped=("etl.rules_break",))
def i1700x1(c: Cast) -> None:
    """The Athletics half is unconditional and written.

    **"Strength checks made to break objects" was two absences and the
    marker named the smaller one. That half has landed, so the marker
    moves to the one that is left.** It used to read
    `c.ability_check(purpose=)`; `#1391` added that parameter, threaded it
    through `skills.ability_check` into the modifier context beside
    `#1111`'s skill-path key, and the +5 is now *gateable*:

        c.bonus("ability:str", 5, on=c.me, until=When.ENCOUNTER,
                kind="item",
                when=lambda ctx: ctx.get("purpose") == "break objects")

    **`"ability:str"` and not `"ability:strength"`**, which the first draft
    of this recipe had wrong. `skills.ability_check` builds its key as
    `f"ability:{ability.value}"` and `Ability.STR.value` is `"str"`, so the
    longer spelling is a modifier nothing ever reads -- dead on the key as
    well as on the purpose, and neither would have raised.

    **It is deliberately not written, and that is the point of the new
    marker.** Nothing in this engine rolls a check to break anything, so
    that gate is satisfiable by nothing -- a uniformly dead `when=`, which
    looks exactly like a working one and hides drift in the key it tests.
    Re-measured for `#1391`: the engine supplies four purposes
    (`"climb"`, `"swim"`, `"escape"`, `"suffocation"`) plus
    `actions.SPOT_PURPOSE` and `actions.FEINT_PURPOSE`, and a `Scenery` is
    broken by being **attacked** -- it carries `Health` and
    `query.combatants` subtracts it. There is no break action, so there is
    no check for a purpose to label.

    So the gap is an action, the marker names it, and the recipe above is
    left here so whoever lands it does not have to re-derive the gate.

    **The DC it would roll against is printed TWICE, differently, and
    `#1471` is RULED rather than parked -- `ETL-deferred`.** Camille,
    asked whether to let ETL run for these three, take them out of the
    tail, or decline them:

    > *"2"*

    Option 2 being *"take them out of the tail -- mark them ETL-deferred
    and treat 'tail done' as the other 55"*. So this row is **deferred,
    not owed**: it keeps `etl.rules_break` by that ruling, because the
    work is real and `blocked.py` should still report it, and it is
    counted with the ETL batch rather than against the feat/item tail.

    The paragraph below is kept because the *measurement* in it still
    holds and is why the ruling went that way; only its description of
    `#1471` as an open question was stale. Two books carry these
    tables and the compendium holds both: a wooden door is DC 16 in one
    and 13 in the other, and the glossary contains **two portcullis
    tables that disagree with each other** -- 23/28/33 against 21/28/35.
    So the number is not a transcription job, it is a ruling, and
    `CLAUDE.md`'s *"never a silent substitution"* is why it is a
    `question` rather than a pick.

    The first version of this note cited the PDF's numbers as *the*
    source and was wrong to: the compendium glossary has the tables
    structured, which is where `dc.py` gets its ninety numbers from, and
    reaching for the PDF skipped the check my own note demands.

    So the DC is a **second gap in a different component** -- an
    extracted `rules_break`-style column, the way `#1001` built
    `rules_dc`.

    **And it is the half the marker names, which leaves the other half
    unnamed.** Written out because the two are not equally far away and a
    reader of `blocked.py` cannot tell:

    * the **DC column** is `etl.rules_break`, deferred by the ruling
      above, and it is the easier of the two -- the tables are in the
      compendium glossary, structured, which is where `dc.py` already
      gets its ninety numbers;
    * the **break action** is not named by any symbol and is the one that
      actually gates this clause. There is no action to roll a check for,
      so the `when=` in the recipe above is satisfiable by nothing on
      every board -- a uniformly dead gate, which looks exactly like a
      working one.

    Not given a second symbol here, because the ruling says this row
    keeps the one it has and a row carrying two is the thing this tree
    forbids. If the action is ever built, that is the moment to split
    them.

    **The marker names THAT and no longer the action**, which is
    `#1471`'s recorded ruling: Camille picked the newer printing with the
    older behind a named opt-in switch, and said the first half is an
    extraction queued with the ETL batch. The action is not the gap --
    the table it would roll against is.

    And this paragraph has now caught a second session out, which is why
    it is worth the length. I read the note's first half, went to the
    PDF, hand-transcribed `DCS TO BREAK OR BURST COMMON ITEMS` off
    Player's Handbook Deluxe page 262, and landed it as `BREAK_DCS` with
    an action on top -- the exact move the paragraph above records as
    wrong, while `Glossary` entries 387 and 388 hold the same tables
    **structured**. Both are backed out. #1562.

    `grid.CLIMB_DC` is **not** part of any of it: it holds the PHB's
    generic Athletics surfaces, a different printed table, and neither
    column of the DMG wall table is in the tree.

    Still not `narrative=`: that field is a closed `skill:<name>`
    vocabulary and a raw Strength check is not one of the seventeen
    skills."""
    _skills(c, 2, "athletics")


@power("i1700p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1700p1(c: Cast) -> None:
    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_melee_ctx)


@power("i1849x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1849x1(c: Cast) -> None:
    """Watched after the window rather than inside it, because the printed
    line is "at the end of the forced movement"."""

    def shoved(ev: ForcedMove) -> None:
        if _forced_on_me(c.world, c.me, ev):
            c.shift(1)

    c.watch(ForcedMove, shoved, until=When.ENCOUNTER, action=ActionType.FREE)


@power("i1849p1", level=3, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def i1849p1(c: Cast) -> None:
    c.mode("fly", 5, on=c.me, until=When.EOT)
    c.move(5, at="fly")


@power("i1851x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1851x1(c: Cast) -> None:
    """`query.speed` reads its modifiers with a context, so the gate is
    asked at every move rather than once when the trait armed."""
    c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_bloodied_gate(c, False))


@power("i1851p1", level=3, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PSIONIC],
       trigger="you hit with an unaugmented at-will attack power",
       on=Trigger(Hit, _at_will_hit, "you hit with an at-will attack power"))
def i1851p1(c: Cast) -> None:
    if _unaugmented(c):
        c.shift(2)


@power("i1886x1", level=3, cls=ITEM, action=ActionType.NONE,
)
def i1886x1(c: Cast) -> None:
    """Shortens a **push** only, which is what the card says, and the gate says so
    now: `movement.settle` reads `"forced"` with `{"how", "power"}`, so
    `ctx["how"]` is the shove's own kind. It used to shorten every push, pull and
    slide -- and the pull half mattered, because the row's *other* clause pays out
    when a pull lands you adjacent, which a shortened pull is less likely to do.

    The opportunity attack on a pull is exact -- `ForcedMove` carries `how`."""
    c.resist_forced(2, on=c.me, until=When.ENCOUNTER,
                    when=lambda ctx: ctx.get("how") == Forced.PUSH.value)

    def hauled(ev: ForcedMove) -> None:
        if (
            ev.target == c.me
            and ev.how is Forced.PULL
            and ev.source != c.me
            and c.adjacent(ev.source)
        ):
            c.basic(on=ev.source)

    c.watch(ForcedMove, hauled, until=When.ENCOUNTER, action=ActionType.OPPORTUNITY)


@power("i1886p1", level=3, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you take damage",
       on=Trigger(DamageRolled, targets_me, "you take damage"))
def i1886p1(c: Cast) -> None:
    c.reduce(5)


@power("i1900x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1900x1(c: Cast) -> None:
    _skills(c, 1, "bluff")


@power("i1900p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION],
       trigger="you use an arcane power",
       on=Trigger(PowerUsed, _used_with(Keyword.ARCANE),
                  "you use an arcane power"))
def i1900p1(c: Cast) -> None:
    c.invisible(on=c.me, until=When.EONT)
    c.shift(1)


@power("i2026x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2026x1(c: Cast) -> None:
    """Untyped: the card prints no word before "damage". The vulnerability
    is read off the target each time the blow lands, not once, because a
    row can hand one out mid-fight."""
    extra = max(c.wis_mod, c.con_mod)
    if extra <= 0:
        return
    c.bonus("damage", extra, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: (
                ctx.get("target") is not None
                and _vulnerable_to(c, ctx["target"], DamageType.RADIANT)
            ))


@power("i2026p1", level=3, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=NO_TARGET)
def i2026p1(c: Cast) -> None:
    """Bright light in a 5-square radius, stoppable as a minor action.

    **"Light only" was the whole docstring and it stopped being true**
    (#686). Inert on a board nothing has darkened, which is what bright
    light is -- and it plays the moment a square goes dark, which is what
    `out_of_combat` denied.

    "As a minor action you can stop emitting light" is `c.endable`, the
    standing verb for a hold its owner may drop."""
    held = c.light(5, on=c.me, until=When.ENCOUNTER)
    if held is not None:
        c.endable(held, ActionType.MINOR)


@power("i2026p2", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(5), no_provoke=True, target=ONE_ALLY, keywords=[Keyword.HEALING])
def i2026p2(c: Cast) -> None:
    if c.may("spend a healing surge"):
        c.surge()
    c.bonus("save", 1, until=When.ENCOUNTER, kind="item")


@power("i2056p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.NECROTIC])
def i2056p1(c: Cast) -> None:
    """"Cannot be prevented in any way" is `unpreventable=True`, and this
    row is the one that shows the clause is not only about a cost a
    character elects: the five lands on an *enemy* and goes through its
    necrotic resistance, which is most of what such a resistance is for.
    The aura is what makes the adjacency visible to the UI."""
    c.aura(1, until=When.ENCOUNTER, on=c.me)

    def ended(ev: TurnEnd) -> None:
        if ev.actor in c.enemies() and c.adjacent(ev.actor):
            c.flat(5, dtype=DamageType.NECROTIC, on=ev.actor,
                   unpreventable=True)

    c.watch(TurnEnd, ended, until=When.ENCOUNTER)


@power("i2374x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2374x1(c: Cast) -> None:
    """Carrying capacity. There is no encumbrance model and a fight does
    not weigh anything."""


@power("i2426x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2426x1(c: Cast) -> None:
    """Both halves hang on "a creature that cannot see you", and both are
    written.

    The old note was right about where the fault was **not**: `dmg_ctx` has
    carried `source` since #302, so the attacker was always askable. What it
    was right about is that halving is not a resistance -- `query.takes_half`
    reads the condition off the creature and `c.insubstantial`'s only
    narrowing was `except_`, which is damage types. #747 gave it a `when=`,
    recorded in `Defences.half_when`, beside the `vulnerable_when` #471 added
    for the same reason one field up.

    **Two verbs, not one, and the second already existed.**
    `c.no_miss_damage` has been there for the minion clause; all it needed
    was the same gate and `source` in the context that reads it. Halving by
    hand on `DamageRolled` is what the old note warned against and it was
    right: a number standing in for a named trait misses `half_except` and
    the attacker's "ignores insubstantial" both.

    `query.unseen_by(world, watcher, who)` is the question, in that order --
    *is this creature invisible to that one*. Asked of the attacker as the
    watcher and the holder as the hidden one, which is the direction the card
    prints and the opposite of what `c.can_see` asks."""
    me = c.me

    def cannot_see_me(ctx: dict[str, Any]) -> bool:
        swinging = ctx.get("source")
        return (
            isinstance(swinging, int)
            and swinging != me
            and unseen_by(c.world, swinging, me)
        )

    c.insubstantial(on=me, until=When.ENCOUNTER, when=cannot_see_me)
    c.no_miss_damage(on=me, until=When.ENCOUNTER, when=cannot_see_me)


@power("i2426p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION],
       trigger="you take damage",
       on=Trigger(DamageApplied, targets_me, "you take damage"))
def i2426p1(c: Cast) -> None:
    c.teleport(2)


@power("i2858x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2858x1(c: Cast) -> None:
    c.bonus("skill:athletics", 5, on=c.me,
            when=lambda ctx: ctx.get("purpose") == "jump")
    c.running_start(on=c.me)


@power("i2858p1", level=3, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you spend an action point",
       on=Trigger(ActionPointSpent, about_me, "you spend an action point"))
def i2858p1(c: Cast) -> None:
    c.mode("fly", c.speed_of(), on=c.me, until=When.EOT)


@power("i2864p1", level=3, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=Ranged(10), no_provoke=True, target=ONE_CREATURE)
def i2864p1(c: Cast) -> None:
    """A mark, and one damage die rerolled against whoever carries it.

    **`c.reroll_ones(below=ANY_FACE, pick=…)` is the verb**, and five
    symbols were filed for it across eight rows (#703). `c.reroll_damage`
    is a different and stronger rule -- the whole expression twice, keeping
    the higher -- and none of the eight prints that. What was in the way was
    one line: `_rolled_pick` carried `floor > faces`, copied from the
    looping case where it is necessary, so a floor above every face returned
    the roll untouched.

    `pick=1` is the card's "one damage die", and the `when=` is what makes
    the last sentence true: *"this reroll does not alter the damage for
    other targets hit by an area or close attack."* `_reroll_ctx` carries
    `target`, so the hold is asked per creature the blow is landing on and
    an area attack's other victims keep their numbers -- which a hold
    without the gate would not have done, and the card says so outright.

    The mark stays a named hold so `i2864p2` can find its bearer."""
    foe = c.target
    if foe is None:
        return
    c.effect(c.ref, until=When.ENCOUNTER)
    c.reroll_ones(below=ANY_FACE, pick=1, on=c.me, until=When.ENCOUNTER,
                  when=lambda ctx: ctx.get("target") == foe)


@power("i2864p2", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION],
       requires=_bears("i2864p1"),
       requires_text="a creature must bear the mark")
def i2864p2(c: Cast) -> None:
    for foe in c.suffering("i2864p1"):
        square = _free_near(c, foe)
        if square is not None:
            c.teleport(20, to=square)
        return


@power("i2906x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2906x1(c: Cast) -> None:
    """The save context carries the hold's own conditions, so the three
    the card names are a gate rather than a bonus to every save."""
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_save_conditions(*_HELD))


@power("i2906p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="you become slowed, immobilized or restrained",
       on=Trigger(ConditionApplied, _held_condition,
                  "you become slowed, immobilized or restrained"))
def i2906p1(c: Cast) -> None:
    c.teleport(2)
    held = getattr(c.trigger, "condition", None)
    if held is not None:
        c.cure(held, on=c.me)


@power("i2944x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2944x1(c: Cast) -> None:
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_save_conditions(*_HELD, Condition.STUNNED))


@power("i2944p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.CHARM],
       trigger="you take damage from an attacker with combat advantage",
       on=Trigger(Hit, _had_advantage,
                  "an attacker with combat advantage hits you"))
def i2944p1(c: Cast) -> None:
    foe = getattr(c.trigger, "attacker", None)
    if foe is not None:
        c.dazed(on=foe, until=When.EONT)
    c.shift(1)


@power("i2969x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2969x1(c: Cast) -> None:
    beast = c.companion()
    if beast is None:
        return

    def paid() -> None:
        c.temp_hp(5, on=beast)

    _on_second_wind(c, paid)


@power("i3333x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3333x1(c: Cast) -> None:
    """The item's Bluff bonus, declined with the rest of the item.

    **The only one of the ten whose own line prints no Fortune Card clause**
    -- just the bonus and its two level steps. Worth saying, because a
    reader finding a plain skill bonus marked `declined=` will otherwise
    wonder what was declined about it.

    The answer is that **the unit is the item, not the row**: `i3333p1` is a
    Fortune Card power, so the item exists for Fortune Cards and its
    property line goes with it. Declining the power and keeping the property
    would leave a +1 to Bluff attached to an item nobody can otherwise use.

    Its old marker was separately wrong -- `dropped=("Fortune.deck",)`, with
    a docstring saying "the Fortune Card clause has no deck" -- because the
    sibling's clause had been attributed to this half. That is why it did
    not come up in the first sweep for rows mentioning the cards.
    """
    _skills(c, 1, "bluff")


@power("i3333p1", level=3, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3333p1(c: Cast) -> None:
    """Fortune Cards are not modelled: no deck, no hand, no draw."""


@power("i3362p1", level=3, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i3362p1(c: Cast) -> None:
    """Carrying a flame about, and the fire it picks up is scenery the
    printed effect explicitly cannot aim at a creature.

    **Still inert, and for a reason the light model does not touch.** The
    old note said "light only", which was the premise #686 corrected
    everywhere else -- but this card prints **no radius**. "It can be as
    large as a torch flame" is a size, not an illumination clause, and
    inventing a radius from it would be writing a number the page does not
    give. The rest is an object moved from one square to another with no
    combat consequence stated."""


@power("i3366p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3366p1(c: Cast) -> None:
    """Ten minutes of smelling out treasure."""


@power("i3378p1", level=3, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def i3378p1(c: Cast) -> None:
    """**Written. `c.redirect(recheck=)` is the argument, and the note
    below is kept because it is an exact account of why the bare verb was
    not enough.**

    `c.redirect` moves a *live* result -- `ev.target` and `result.target`
    -- and by the time a `Miss` is announced the comparison against a
    defence has already been made, so pointing a miss at a new creature
    moved the announcement and nothing else. That is not a small loss on
    this card: the whole point is the +4 it was carrying, so a roll that
    missed a boosted defence is exactly the roll that may clear an
    ordinary one. Without the re-judge the clause reads as written and
    can never land.

    `recheck=True` recomputes `result.target_defence` for the creature
    the blow was moved to and goes through `c.settle_attack`, which is
    the one home for re-judging an outcome. `resolve.attack`'s own loop
    then re-announces, because a reaction changed `result.hit` -- and
    that loop builds the new event from `result.target`, which is what
    puts it on the right creature.

    **The second half of the old note was also right and is handled
    here.** It is an immediate reaction, so the clause hangs off
    `c.watch(Miss, ...)` where `c.trigger` is None -- the watcher passes
    the event in by hand, which `c.redirect` reads off `self.trigger`.
    So the handler sets it, which is what `Cast(..., trigger=)` is for
    elsewhere; here the same thing is done by assigning it for the call
    and putting it back.

    The free-hand requirement is read off what is in hand, and the bonus is
    gated on a ranged **weapon** attack -- see `_ranged_weapon_ctx`, which
    is narrower than the `ctx["ranged"]` this used to read."""
    # **`on=c.me`, because `c.held` follows `c.target`.** The card says *"if
    # **you** keep one hand free"*, so the hands are the wielder's. Bare, it
    # read the target's -- `None` here -- so `c.held()` answered `[]`,
    # `len([]) < 2` was always True, and the +4 to every defence applied
    # whatever was in hand. Wrong in the generous direction, where
    # `p15929`'s identical fault was wrong in the strict one.
    if len(c.held(on=c.me)) < 2:
        for d in (AC, FORT, REF, WILL):
            c.bonus(d, 4, on=c.me, until=When.EONT, kind="power",
                    when=_ranged_weapon_ctx)

        # **"If such an attack misses you while you have this bonus, you
        # can redirect it to another creature within 5 squares."**
        #
        # Inside the `if`, because "while you have this bonus" is the
        # printed condition and the bonus is what the branch lays. Same
        # window -- `When.EONT` -- for the same reason.
        def deflect(ev: Any) -> None:
            if ev.target != c.me or not _ranged_weapon_ctx(
                    getattr(ev, "ctx", None) or {}):
                return
            # Somebody else within 5. The card says "another creature",
            # not "another enemy", and the choice is the holder's -- so
            # the nearest enemy is what optimal play picks and what the
            # engine offers without a prompt it has nowhere to put.
            near = c.within(5, side="enemy")
            away = [foe for foe in near if foe != ev.attacker]
            if not away:
                return
            was = c.trigger
            c.trigger = ev
            try:
                c.redirect(to=away[0], recheck=True)
            finally:
                c.trigger = was

        c.watch(Miss, deflect, on=c.me, until=When.EONT)
    c.move(c.speed_of())


@power("i3393p1", level=3, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=Ranged(10), target=ONE_CREATURE, keywords=[Keyword.CHARM],
       attack=Attack(vs=WILL, printed=8))
def i3393p1(c: Cast) -> None:
    """The hold is named with this row's ref so `i3393p2` can find its
    bearer; the slide is armed on the target's own turn start."""
    if not c.strike():
        return
    foe = c.target
    c.effect(c.ref, on=foe, until=When.SAVE_ENDS)

    def began(ev: TurnStart) -> None:
        if ev.actor == foe:
            c.slide(1, on=foe)

    c.watch(TurnStart, began, until=When.ENCOUNTER, action=ActionType.FREE)


@power("i3393p2", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(10), target=NO_TARGET, keywords=[Keyword.FIRE],
       requires=_bears("i3393p1"),
       requires_text="a creature must be held by i3393p1")
def i3393p2(c: Cast) -> None:
    """"The target chooses" -- `c.may` asks the creature that is choosing,
    which is the one being hit, not the caster."""
    for foe in c.suffering("i3393p1"):
        if c.may("fall prone rather than burn", who=foe):
            c.prone(on=foe)
        else:
            c.flat(5, dtype=DamageType.FIRE, on=foe)
        return


@power("i3394x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3394x1(c: Cast) -> None:
    """A natural 19 or 20 is read off `AttackRolled`, which is the only
    event carrying the die; `Hit` knows only that it landed."""

    def rolled(ev: AttackRolled) -> None:
        if ev.attacker != c.me or ev.natural < 19:
            return
        row = get(ev.power)
        if row is None or Keyword.WEAPON not in row.keywords:
            return
        friends = c.within(5, side="ally")
        if friends:
            c.shift(1, who=friends[0])

    c.watch(AttackRolled, rolled, until=When.ENCOUNTER)


@power("i3394p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=CloseBurst(5), target=EACH_ALLY, no_provoke=True,
       trigger="you roll initiative",
       on=Trigger(InitiativeRolled, about_me, "you roll initiative"))
def i3394p1(c: Cast) -> None:
    c.slide(1)


@power("i3395x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3395x1(c: Cast) -> None:
    """"The first time" is the watch's own `once`, and the number is this
    boon's level rather than the wearer's."""

    def felled(ev: Dropped) -> None:
        if ev.source == c.me:
            c.temp_hp(_item_level(c), on=c.me)

    c.watch(Dropped, felled, until=When.ENCOUNTER, once=True)


def _bloodied_req(world: World, eid: int) -> bool:
    h = world.get(eid, Health)
    return h is not None and h.hp <= h.max_hp // 2


@power("i3395p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       requires=_bloodied_req, requires_text="you must be bloodied",
       trigger="you hit an enemy with a melee attack",
       on=Trigger(Hit, both(by_me, by_melee),
                  "you hit an enemy with a melee attack", creature=True))
def i3395p1(c: Cast) -> None:
    """The surge is conditional on the swing landing, as printed."""
    near = c.within(1)
    if not near:
        return
    if c.basic(on=c.world.rng.choice(near)) and c.landed:
        c.surge(on=c.me)


@power("i3396x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3396x1(c: Cast) -> None:
    c.resist(5, DamageType.POISON, on=c.me, until=When.ENCOUNTER)
    _skills(c, 1, "stealth")


@power("i3396p1", level=3, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ILLUSION, Keyword.TELEPORTATION],
       trigger="an enemy bloodies you",
       on=Trigger(Bloodied, _bloodied_by_a_foe, "an enemy bloodies you"))
def i3396p1(c: Cast) -> None:
    roll = c.roll("1d8")
    if roll % 2:
        c.dazed(on=c.me, until=When.EONT)
    else:
        c.teleport(roll)
        c.invisible(on=c.me, until=When.EONT)


@power("i3447p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=NO_TARGET, keywords=[Keyword.ZONE])
def i3447p1(c: Cast) -> None:
    """"Any creature" is `side="any"`, which is the printed line: the zone
    shelters whoever stands in it, enemies included."""
    zone = c.zone(c.area(), until=When.EONT, difficult=True)
    for d in (AC, FORT, REF, WILL):
        c.grants_in(zone, d, 2, side="any", kind="power")


@power("i3467p1", level=3, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=CloseBurst(5), target=SELF, no_provoke=True,
       trigger="an attack hits you or an ally within 5 squares",
       on=Trigger(Hit, lambda w, me, ev: (
           getattr(ev, "target", None) is not None
           and getattr(ev, "attacker", None) != me),
           "an attack hits you or an ally within 5 squares"))
def i3467p1(c: Cast) -> None:
    hurt = getattr(c.trigger, "target", None)
    if hurt is None:
        return
    if hurt == c.me or (hurt in c.allies() and c.distance(hurt) <= 5):
        c.cancel()


@power("i3506x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3506x1(c: Cast) -> None:
    def paid() -> None:
        c.save(on=c.me)

    _on_second_wind(c, paid)


@power("i3506p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you drop an enemy to 0 hit points",
       on=Trigger(Dropped, by_me, "you drop an enemy to 0 hit points", creature=True))
def i3506p1(c: Cast) -> None:
    """"Or" becomes "both" for an aberrant or undead enemy, so the two
    clauses are asked separately rather than as a choice between them."""
    felled = getattr(c.trigger, "actor", None)
    both_of_them = felled is not None and (
        c.is_kind("aberrant", on=felled) or c.is_kind("undead", on=felled)
    )
    spent = _restorable(c, Usage.ENCOUNTER)
    if both_of_them or not spent or c.may("spend a healing surge"):
        c.surge(on=c.me)
    if (both_of_them or not c.wounded(c.me)) and spent:
        c.restore_use(spent[0], on=c.me)


@power("i573x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i573x1(c: Cast) -> None:
    """The damage context carries `opportunity` and the save context
    carries the hold's conditions, so both halves are exact."""
    c.resist(5, on=c.me, until=When.ENCOUNTER, when=_opportunity)
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_save_conditions(*_HELD, Condition.DAZED,
                                  Condition.DOMINATED, Condition.STUNNED))


@power("i574x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i574x1(c: Cast) -> None:
    """The count is taken at the start of the turn, which is when the card
    asks it, and the granted shift lasts that turn."""

    def began(ev: TurnStart) -> None:
        if ev.actor == c.me and len(c.within(1, side="enemy")) >= 2:
            c.shift_as(MOVE, 2, on=c.me, until=When.EOT)

    c.watch(TurnStart, began, until=When.ENCOUNTER)


@power("i574p1", level=3, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION])
def i574p1(c: Cast) -> None:
    c.teleport(2)


@power("i589x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i589x1(c: Cast) -> None:
    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_opportunity)


@power("i589p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i589p1(c: Cast) -> None:
    """The opening is made by hand: `c.provoke` is the only thing that
    opens a window outside the movement rules."""

    def swung(ev: AttackDeclared) -> None:
        if ev.attacker == c.me or ev.target == c.me:
            return
        if ev.attacker in c.enemies() and c.adjacent(ev.attacker):
            c.provoke(c.me, on=ev.attacker, why=c.ref)

    c.watch(AttackDeclared, swung, until=When.EONT)


@power("i624x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i624x1(c: Cast) -> None:
    """Paragon steps are out of scope; this is the heroic +1."""
    c.bonus("surge_value", 1, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i624p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="an enemy bloodies you but does not drop you",
       on=Trigger(Bloodied, _bloodied_by_a_foe, "an enemy bloodies you"))
def i624p1(c: Cast) -> None:
    """The swing goes back at the triggering enemy, which `Bloodied.source`
    names."""
    c.basic(on=c.trigger.source)


@power("i927x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i927x1(c: Cast) -> None:
    c.resist(5, DamageType.PSYCHIC, on=c.me, until=When.ENCOUNTER)


@power("i927p1", level=3, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an attack targets your Will",
       on=Trigger(AttackDeclared, lambda w, me, ev: (
           getattr(ev, "target", None) == me
           and str(getattr(ev, "vs", "")) == "will"),
           "an attack targets your Will"))
def i927p1(c: Cast) -> None:
    """Declared on `AttackDeclared` rather than `Hit`, because `Hit` does
    not carry the defence and the bonus has to be up before the roll."""
    c.bonus(WILL, 2, on=c.me, until=When.SONT, kind="power")


@power("i958x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i958x1(c: Cast) -> None:
    """"As an encounter power" is one use a fight, which is `uses=1`;
    `REGISTRY` is the index the marker here said did not exist."""
    ref = c.choose(_arcane_rows(Usage.AT_WILL, 1), "which arcane at-will")
    if ref is not None:
        c.grant_row(ref, on=c.me, uses=1)


@power("i958p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF)
def i958p1(c: Cast) -> None:
    """The same index, one usage band over: a single use of a 1st-level
    arcane encounter power, good until the fight ends."""
    ref = c.choose(_arcane_rows(Usage.ENCOUNTER, 1), "which arcane power")
    if ref is not None:
        c.grant_row(ref, on=c.me, uses=1)


# -- level 4 ----------------------------------------------------------------


@power("i1358x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1358x1(c: Cast) -> None:
    """`SurgeSpent` is emitted wherever a surge leaves a pool, so both
    printed cases -- the companion's own and one spent for it -- are the
    same event."""
    beast = c.companion()
    if beast is None:
        return

    def spent(ev: SurgeSpent) -> None:
        if ev.actor == beast:
            c.heal(5, on=beast)

    c.watch(SurgeSpent, spent, until=When.ENCOUNTER)


@power("i1395x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1395x1(c: Cast) -> None:
    beast = _the_mount(c)
    if beast is not None:
        c.resist(10, DamageType.NECROTIC, on=beast, until=When.ENCOUNTER)


@power("i1395p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1395p1(c: Cast) -> None:
    c.phasing(on=c.me, until=When.EONT)
    beast = c.mount()
    if beast is not None:
        c.phasing(on=beast, until=When.EONT)


@power("i1629x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1629x1(c: Cast) -> None:
    """The damage context carries `crit`, so this is a gated damage bonus
    rather than a `crit_damage` rider -- the card adds a modifier, not a
    die, and `crit_damage` is rolled."""
    if c.wis_mod:
        c.bonus("damage", c.wis_mod, on=c.me, until=When.ENCOUNTER,
                when=_crit_ctx)


@power("i1850x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1850x1(c: Cast) -> None:
    """Both halves are exact now: the saving-throw context carries the
    keywords of the row that laid the hold, so "fear or charm" is a gate
    rather than a bonus against everything."""
    c.resist(5, DamageType.PSYCHIC, on=c.me, until=When.ENCOUNTER)
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_save_keywords(Keyword.FEAR, Keyword.CHARM))


def _fear_or_charm_on_me(world: World, me: int, ev: EffectApplied) -> bool:
    """A hold laid on me by a row printing fear or charm. The label is that
    row's ref, which is what `keywords_of` reads."""
    return (
        ev.target == me
        and ev.save_ends
        and bool(
            {Keyword.FEAR, Keyword.CHARM} & set(keywords_of(ev.label or ""))
        )
    )


@power("i1850p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you are subject to a fear or charm effect",
       on=Trigger(EffectApplied, _fear_or_charm_on_me,
                  "a fear or charm effect lands on you"))
def i1850p1(c: Cast) -> None:
    """The save is rolled against the triggering hold by its label: without
    `against=` it takes whichever save-ends effect comes first, which may
    be a burn rather than the charm the card is answering."""
    c.save(on=c.me, against=getattr(c.trigger, "label", "") or "")


@power("i3039x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3039x1(c: Cast) -> None:
    c.bonus("skill:acrobatics", 4, on=c.me, until=When.ENCOUNTER,
            kind="item", when=_bloodied_gate(c, False))


@power("i3039p1", level=4, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PSIONIC],
       trigger="you hit with an unaugmented at-will attack power",
       on=Trigger(Hit, _at_will_hit, "you hit with an at-will attack power"))
def i3039p1(c: Cast) -> None:
    if not _unaugmented(c):
        return
    c.bonus(AC, 2, on=c.me, until=When.EONT, kind="item")
    c.bonus(REF, 2, on=c.me, until=When.EONT, kind="item")


@power("i3334x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3334x1(c: Cast) -> None:
    _skills(c, 1, "acrobatics")


@power("i3334p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3334p1(c: Cast) -> None:
    """Fortune Cards are not modelled."""


@power("i3335x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3335x1(c: Cast) -> None:
    _skills(c, 1, "intimidate")


@power("i3335p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3335p1(c: Cast) -> None:
    """Fortune Cards are not modelled."""


@power("i3336x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3336x1(c: Cast) -> None:
    _skills(c, 1, "insight")


@power("i3336p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def i3336p1(c: Cast) -> None:
    """Fortune Cards are not modelled."""


@power("i3364p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), no_provoke=True, target=Target(side="other", count=1,
                                      max_size=Size.TINY),
       requires=_something_tiny, requires_text="a Tiny beast within 5 squares",
       keywords=[Keyword.POLYMORPH])
def i3364p1(c: Cast) -> None:
    """**Re-pointed off `defect=`, and the old marker had the card
    backwards.** It read *"the card defers the statistics and the entry
    prints no block"*, which is the summoning diagnosis applied to a row
    that summons nothing: the thing this changes is a creature **already
    standing on the board**, chosen by the player, so there was never a
    block for the entry to print and no `defect=` could ever close. Same
    correction as `p14130`, for the same reason.

    "Tiny" is the target line's own `max_size`, so the body does not
    re-ask it. **"Nonhostile" stays `side="other"` rather than tightening
    to `"ally"`**, which is the narrowing that looks right and is not:
    `query.allies` leaves out anybody's companion by default, and a
    familiar is the commonest Tiny creature on a board that is not
    fighting you -- so the tighter side would bar the printed case while
    reading like a fix. `_nonhostile_enough` reaches for allies because
    its card is about a creature with an Intelligence score, which is a
    different pool.

    **The size change is most of the mount clause.** `query.may_ride` is the single legality test
    and it is the printed size rule -- the mount must be larger than its
    rider -- plus `rideable_by` for the cards that break it. Growing a
    Tiny beast to Large passes it for a Medium or Small rider outright.

    **"Acts as a willing mount for you" is `c.rideable`, for your size.** A
    nonhostile beast is on nobody's side, and `query.willing_mount` wants a
    card's word before it offers one of those. #2391.

    **`c.ride(on=beast)` was here and was wrong twice.** The card gives
    permission, not a seat: mounting is a printed move action, so riding
    from the body hands it over for free on top of the standard action
    this row already costs. And the target may be five squares off, where
    `c.ride` sets `Relation.RIDDEN_BY` across the gap -- a carried rider
    is deliberately absent from the occupancy index, so that leaves the
    character nowhere the grid can see.

    "Until your next extended rest" is longer than any clock this engine
    keeps, and the encounter ending takes the board with it either way --
    `p13516`'s reading.

**Written: the target's statistics become the printed mount's.**
    `c.transform("m115928", on=beast)` substitutes the block the card
    names, by ref -- the entity id does not change, so the creature keeps
    its square, its conditions and anything pointing at it. The old note
    had the diagnosis exactly right: *"a whole stat block substituted for
    the creature's"*, and that is what the verb does.

    **The size comes with the block** rather than being laid beside it.
    `m115928` is Large, so `c.resize` is gone from this body -- two
    sources for one printed fact is how they drift apart, and the card
    gives the size and the statistics in one sentence.

    `i2714p1` and `m5787a0` print the same substitution and share the
    verb; `c.kill` plus a fresh spawn is not the same sentence, because
    it pays out every rider hung on the creature dropping. #1455.
    """
    beast = c.target
    if beast is None:
        return
    # **The stat block is the whole clause and it carries the size.**
    # `c.transform` reads the printed block, so Large comes with it rather
    # than being laid separately -- see the note above for why `c.resize`
    # alone was the dropped half.
    #
    # `side=` is deliberately not passed: a beast grown into a mount is
    # still nonhostile, and the one card that changes allegiance is
    # `i2714p1`.
    if not c.transform("m115928", on=beast):
        # An unspawnable block refuses rather than half-changing the
        # creature, so the printed size change is not laid either.
        return
    c.rideable(sizes=(c.size_of(c.me),), on=beast)


@power("i3367p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3367p1(c: Cast) -> None:
    """Understanding animals. A language, and the card says outright that
    it makes nothing friendly or hostile."""


@power("i3382p1", level=4, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def i3382p1(c: Cast) -> None:
    """"During this movement" has no duration, so the two bonuses run to
    the end of the turn -- which is the window the opportunity attacks
    they are for happen in.

    "Use the attack result as your defense" needs no absolute-set field:
    `query.defence` returns the live value, level and conditions included,
    so the difference between it and the roll's total is a gated modifier --
    the shape `cf:ardent-f0` and `m3842a3` already use. It is laid per
    defence because the two numbers differ, and only where the roll is the
    *better* of the two, since the card says "you can".

    The latch is the part that needed writing rather than reusing.
    `once=True` is spent by the first `Hit` or `Miss` against the owner
    whatever defence it rolled against, so two one-shot bonuses would both
    be eaten by an intervening attack on Fortitude -- which the card does
    not spend them on. So the gate reads a flag of its own and a watch sets
    it, on an attack against AC or Reflex and nothing else. `vs` is a plain
    attribute on both events."""
    c.bonus(AC, 4, on=c.me, until=When.EOT, kind="power")
    c.bonus(REF, 4, on=c.me, until=When.EOT, kind="power")
    c.move(c.speed_of())

    spent = [False]
    taken = [False]
    guarded = (AC, REF)

    def gate(ctx: dict[str, Any]) -> bool:
        return not spent[0]

    def used(blow: Hit | Miss) -> None:
        if blow.target == c.me and getattr(blow, "vs", None) in guarded:
            spent[0] = True

    def shield(ev: Hit) -> None:
        # The *next* melee attack this turn, so the first one that lands
        # claims it -- `once=` on the watch cannot say that, because it
        # would be spent by somebody else's blow before this one swung.
        if taken[0] or not by_melee(c.world, c.me, ev) or ev.attacker != c.me:
            return
        result = getattr(ev, "result", None)
        if result is None:
            return
        taken[0] = True
        for defence in guarded:
            now = query.defence(c.world, c.me, defence)
            if result.total > now:
                c.bonus(defence, result.total - now, on=c.me,
                        until=When.EONT, when=gate)
        for kind in (Hit, Miss):
            c.watch(kind, used, until=When.EONT)

    c.watch(Hit, shield, until=When.EOT,
            label="the next melee attack you make this turn")


@power("i3388p1", level=4, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def i3388p1(c: Cast) -> None:
    """`"reach"` is a modifier key `dsl.extra_reach` consults when it
    works out what a melee row may be aimed at, which is the printed
    sentence; `c.threatens` writes the same key for the opportunity
    window and is the wrong half of it."""
    c.bonus("reach", 1, on=c.me, until=When.EONT)
    if c.may("shift instead of walking"):
        c.shift(max(1, c.speed_of() // 2))
    else:
        c.move(c.speed_of())


@power("i3399x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3399x1(c: Cast) -> None:
    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_bloodied_gate(c, True))


@power("i3399p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you hit an enemy with a melee attack",
       on=Trigger(Hit, both(by_me, by_melee),
                  "you hit an enemy with a melee attack", creature=True))
def i3399p1(c: Cast) -> None:
    for foe in c.within(1):
        c.condition(Condition.IMMOBILIZED, on=foe, until=When.SAVE_ENDS,
                    ongoing=(5, DamageType.POISON))


@power("i3454x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3454x1(c: Cast) -> None:
    """`Health.max_surges` is the pool an extended rest refills to and
    `turns` refills to it, so the sentence is a write on the component --
    which `feats/paladin.py` already makes by hand for this same printed
    line. The latch is that row's too, and it is the whole difficulty: a
    trait arms at the start of **every** fight and this is a fact about the
    sheet, so an unlatched `+= 1` would raise the ceiling once per
    encounter. The extra surge is handed over as well, or raising the
    ceiling does nothing in the fight the property armed in."""
    if not c.once_per_board(c.me):
        return
    c.ceiling("surges", 1)
    c.regain_surge(1, on=c.me)


@power("i3454p1", level=4, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you drop below 1 hit point but do not die",
       on=Trigger(Dropped, about_me, "you drop below 1 hit point"))
def i3454p1(c: Cast) -> None:
    roll = c.roll("1d6")
    if roll >= 3:
        c.surge(on=c.me, bonus=roll)


@power("i3518p1", level=4, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=Ranged(5),
       target=Target("enemy", 1, label="one beast",
                     kinds=frozenset({"beast"})),
       keywords=[Keyword.CHARM],
       attack=Attack(vs=WILL, printed=7))
def i3518p1(c: Cast) -> None:
    """"One beast" is the target line now, so the menu stops offering the row
    against anything that is not one. The positive form is right here where it
    is wrong for "living": a beast always carries the word, and a creature with
    no type line is never one. "Ends if the target is attacked" is
    `AttackDeclared` aimed at it and `c.end_effect`, which is a hook after
    all. #401."""
    foe = c.target
    if foe is None:
        return
    if not c.strike():
        return
    held = c.cannot_attack(until=When.SAVE_ENDS)

    def swung_at(ev: AttackDeclared) -> None:
        if ev.target == foe:
            c.end_effect(held)

    c.watch(AttackDeclared, swung_at, until=When.SAVE_ENDS, once=True)


@power("i686x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i686x1(c: Cast) -> None:
    """"You can choose to make this extra damage fire damage" is a choice
    with one interesting side, and the row takes it: an untyped rider is
    shrugged off by a creature resisting everything and a fire one is
    not, and the wearer is already standing in fire to have this at all."""

    def burned(ev: DamageApplied) -> None:
        if ev.target == c.me and ev.dtype is DamageType.FIRE:
            c.bonus("damage", 2, on=c.me, until=When.EONT,
                    dtype=DamageType.FIRE)

    c.watch(DamageApplied, burned, until=When.ENCOUNTER)


@power("i686p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE])
def i686p1(c: Cast) -> None:
    """The die is fire and carries that type, so the fire keyword on the
    card and the dice agree."""
    c.bonus("damage", 0, dice="1d12", on=c.me, until=When.EONT, once=True,
            dtype=DamageType.FIRE)


def _something_bigger(world: World, eid: int) -> int | None:
    """The adjacent creature of a larger size category, if there is one.

    `Size` is a `StrEnum`, so `>` on the values compares spelling; `.order`
    is the sequence. The row needs the creature and the gate needs only the
    answer, so the search is in one place and the gate reads it.
    """
    from combat_engine.engine import query

    mine = world.get(eid, Position)
    if mine is None:
        return None
    for other in query.creatures(world):
        theirs = world.get(other, Position)
        if other == eid or theirs is None:
            continue
        if query.adjacent(world, eid, other) and theirs.size.order > mine.size.order:
            return other
    return None


def _beside_something_bigger(world: World, eid: int) -> bool:
    """"Adjacent to a creature whose size category is larger than yours.\""""
    return _something_bigger(world, eid) is not None


@power("i901p1", level=4, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF,
       requires=_beside_something_bigger,
       requires_text="must be adjacent to a larger creature")
def i901p1(c: Cast) -> None:
    """Whole card now. `movement.overrun` is the only op that crosses an
    occupied square, which is the printed permission to enter the larger
    creature's space on the way, and `kind="shift"` keeps it a shift --
    `step` opens no opportunity window for a kind in `movement._SAFE`.

    The destination is *filtered* rather than ranked, because the card makes
    "a square adjacent to the larger creature" a condition and not a
    preference; `c.shift(toward=)` only sorts by it. Gathered off the grid
    rather than from `movement.reachable`, which routes around bodies and so
    would never offer the far side of the creature being stepped through --
    the same reason `_trample_to` does it this way. Occupied squares are left
    out, which is the move ending somewhere legal.
    """
    big = _something_bigger(c.world, c.me)
    if big is None or not query.can_shift(c.world, c.me):
        return
    here = query.squares(c.world, c.me)
    beside = spread(query.squares(c.world, big), 1)
    options = sorted(
        sq
        for sq in (spread(here, 5) - here) & beside
        if c.world.grid.passable(sq) and c.world.grid.occupant(sq) is None
    )
    if not options:
        return
    overrun(
        c.world, c.me,
        c.world.decide(c.me, "shift", options, f"{c.ref}: shift beside"),
        kind="shift",
    )


@power("i972x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i972x1(c: Cast) -> None:
    """Untyped: the card prints a bare "+2 bonus". The damage context
    carries `target`, which is the whole of the condition."""
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: (
                ctx.get("target") is not None
                and c.bloodied(on=ctx["target"])
            ))


# -- level 5 ----------------------------------------------------------------


@power("i1701x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1701x1(c: Cast) -> None:
    """A death save *is* reachable: `turns._death_saves` reads the `save`
    modifier with `label="death"` in the context, which is the gate that
    keeps the first half off every other saving throw. `i2079p1` is the
    sibling writing the same line. The second wind half is exact."""
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: ctx.get("label") == "death")

    def paid() -> None:
        c.bonus("damage", 2, on=c.me, until=When.EONT, once=True,
                kind="item", when=_melee_ctx)

    _on_second_wind(c, paid)


@power("i1701p1", level=5, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you spend a healing surge while prone",
       on=Trigger(SurgeSpent, about_me, "you spend a healing surge"))
def i1701p1(c: Cast) -> None:
    if c.is_(Condition.PRONE, on=c.me):
        get_up(c.world, c.me)


@power("i1701p2", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you succeed on a saving throw",
       on=Trigger(SavingThrow, about_me, "you make a saving throw"))
def i1701p2(c: Cast) -> None:
    """`saved` is read back after the window, so the reaction sees the
    settled result."""
    if getattr(c.trigger, "saved", True):
        c.heal(_item_level(c), on=c.me)


@power("i2408x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2408x1(c: Cast) -> None:
    _skills(c, 1, "bluff")


@power("i2408p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=Ranged(5), target=ONE_CREATURE, no_provoke=True,
       trigger="you complete your first move or attack in an encounter",
       on=Trigger(ActionSpent, lambda w, me, ev: (
           getattr(ev, "actor", None) == me
           and getattr(ev, "cost", None) in (ActionType.MOVE,
                                             ActionType.STANDARD)),
           "you complete your first move or attack"))
def i2408p1(c: Cast) -> None:
    """`ActionSpent` is the only announcement a plain walk makes; "first"
    is the row's own daily use."""
    c.mark(until=When.SAVE_ENDS)


@power("i2714p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(5), target=NO_TARGET, keywords=[Keyword.SUMMONING],
)
def i2714p1(c: Cast) -> None:
    """**Re-pointed off `defect=`, which was false about the source.** The
    old marker read *"the card defers the statistics and the entry prints
    no block"*; the block is `x10_18` and it is in `associate`, with its
    size, its origin, its speed, `HP your bloodied value` and
    `Defenses your defenses +2`. So nothing was deferred to a page that
    never printed it, and `c.summon_inline(Summon())` -- a creature with
    the engine's floor numbers -- was strictly worse than reading the row
    that exists. `spawn_associate` is what reads it, and `of=` is required
    because both of those lines derive from the summoner.

    **"The creature lacks actions of its own" is the spawn, not a verb.**
    `c.summon`'s own docstring says `loader.spawn` alone leaves an entity
    outside the initiative order and then joins the encounter -- and
    joining is the half this card does not want, because the character
    spends its own actions to command it. So the summon is
    `spawn_associate` directly, with no `join`, and nothing has to take a
    turn away afterwards. Same argument and same shape as `p15885`.

    **`Summoned` and the `Summon` component are both laid by hand, and the
    second is the one that is easy to miss.** `c.summon` is the only path
    that emits the event, so a row whose whole Effect is this would
    otherwise leave no trace in the log -- and both of `Cast`'s summon
    paths also `world.add(made, Summon(by=..., ref=...))`, which is the
    *fact* `query.is_summoned` reads. Spawning past them records neither,
    so the creature was summoned in the fiction and not in the data:
    measured on the audit board, `query.is_summoned` answered **False**
    for it, which silently excludes it from the four item rows printing
    "a creature you summoned".

    `c.cast_from` is the printed *"when it makes a check, you make the roll
    using your game statistics, including any temporary bonuses or
    penalties"* -- the reading `p15885` settled for the same sentence. The
    team is `spawn_associate`'s default, which is the summoner's, and that
    is the printed "ally to you and your allies".

    What is dropped is the last clause: each round the character gives it
    no commands it owes a saving throw at the end of its turn, and a
    failure ends the summon and **replaces** it with a hostile `m5584`.

    **The replacement half has landed and the marker is re-pointed to the
    half the old note got wrong.** `c.transform(into=)` is written -- it
    substitutes a stat block in place, keeping the entity id so every
    relation and effect pointing at the creature survives, which is why
    `c.kill` plus a fresh spawn is not the same sentence. `i3364p1` uses
    it and `m5787a0` prints the same substitution. `#1455`.

    The old note then said *"both halves of the question already exist --
    `Companion.commanded` records the round an owner last spent an action
    on a summon"*. **It does not exist for this summon.** Measured:
    `spawn_associate` gives the creature a `Summon` and no `Companion`
    at all, so `c.instinctive(..., fn=)` refuses it -- the loan is kept
    on `Companion.lent_instinctive` -- and `turns._uncommanded`, which
    walks `world.having(Companion)`, never sees it. There is nothing
    recording whether this creature was commanded, so there is no moment
    at which the saving throw is owed.

    **Adding a `Companion` here was not done blind**, and that is why
    this is marked rather than written: `_uncommanded` also pulls a
    companion towards its owner (`_follows_its_owner`) and runs a block's
    printed Instinctive Effect, neither of which this card prints. The
    change wants measuring against the eleven other `spawn_associate`
    callers rather than being made for one row.
    """
    from combat_engine.content.loader import spawn_associate
    from combat_engine.engine.components import Companion as Commanded
    from combat_engine.engine.components import Summon as SummonedFrom
    from combat_engine.engine.types import Team

    me = c.me
    here = query.squares(c.world, me)
    free = [
        sq
        for sq in sorted(spread(here, 5) - here)
        if c.world.grid.passable(sq) and c.world.grid.occupant(sq) is None
    ]
    if not free:
        return
    beast = spawn_associate(c.world, "x10_18", free[0], of=me)
    c.world.add(beast, SummonedFrom(by=me, ref=c.ref))
    # **A `Companion` so "if you do not give it any commands" is
    # answerable.** `spawn_associate` lays a `Summon` and no `Companion`,
    # and `Companion.commanded` is the only record of a command --
    # `Cast.command` stamps it, which is the verb the printed *"you spend
    # actions to command it mentally"* goes through.
    #
    # **`kind="summon"`, and the word is load-bearing.** `turns._uncommanded`
    # pulls an uncommanded companion toward its owner only when
    # `mine.kind == "beast"`, which is the beast companion's printed rule
    # and not this card's -- so the word is what keeps that default off.
    # The other half of that function runs a block's printed Instinctive
    # Effect, and `x10_18` prints none, so `Cast.instinctive` answers False
    # and nothing else happens. Both of the reasons this row's note gave
    # for not adding a `Companion` are gated by those two facts, measured
    # rather than assumed.
    c.world.add(beast, Commanded(owner=me, ref=c.ref, kind="summon"))
    c.world.bus.emit(Summoned(actor=me, summon=beast, ref=c.ref))
    c.dismissable(beast)
    c.cast_from(me, on=beast, until=When.ENCOUNTER)

    def unattended(ev: TurnEnd) -> None:
        """*"Each round, if you do not give the silt elemental any
        commands, you must make a saving throw at the end of your turn."*
        """
        if ev.actor != me:
            return
        mine = c.world.get(beast, Commanded)
        if mine is None or mine.commanded == c.world.round:
            return
        # The save is the **character's**, which the card says outright --
        # "you must make a saving throw" -- and it is bare rather than
        # against an effect: there is no save-ends hold to shake off, the
        # roll is the card's own condition.
        if c.save(on=me, bare=True):
            return
        # *"This effect ends, and you replace the summoned creature with a
        # hostile one."* `c.transform(side=)` is that in one call and its
        # own docstring names this row: the entity id survives, so every
        # relation and effect pointing at the creature follows it over.
        c.transform("m5584", on=beast, side=Team.ENEMY)

    c.watch(TurnEnd, unattended, until=When.ENCOUNTER, label=c.ref)


@power("i2966x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2966x1(c: Cast) -> None:
    """`skills.modifier` reads its modifiers with a context, so the
    distance is asked at every check rather than once when the trait
    armed."""
    beast = c.companion()
    if beast is not None:
        c.bonus("skill:perception", 2, on=c.me, until=When.ENCOUNTER,
                kind="item", when=_near_companion(c, beast, 5))


@power("i2966p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you would make an initiative check",
       on=Trigger(InitiativeRolled, about_me, "you roll initiative"))
def i2966p1(c: Cast) -> None:
    """"Roll twice and use the higher result" is `_keep_better_initiative`:
    `c.reroll_initiative` has no `keep=`, so the second roll is made and
    undone when it is worse.

    The printed Trigger is *before* the check and this answers the check
    itself, which is the same distribution and the only window there is --
    nothing announces a check about to be made. Safe against its own
    announcement, because `Encounter.reroll_initiative` emits
    `InitiativeRolled` again and a daily is spent by its first use.

    The Requirement is asked in the body rather than in `requires=`: a
    distance can become true later in a fight, and a trait refused once at
    arming is never armed again."""
    beast = c.companion()
    if beast is not None and c.distance(beast) <= 5:
        _keep_better_initiative(c)


@power("i2980p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=NO_TARGET, keywords=[Keyword.ZONE])
def i2980p1(c: Cast) -> None:
    """The zone is exact. The minor-action attack it offers once a round has
    no ref of its own, and the route round that is to coin one and hand it
    over with `c.grant_row` -- which is what `f1253b` and every `rt:`/`cf:`
    ref already do. Two things stop it being written here rather than one,
    and neither is `c.grant_inline`:

    * **there is no coined-ref convention for an item block.** A feat's
      second card is `fNNNb`; an item's blocks are `iNNNpN`/`iNNNxN` read
      straight off columns in `game.db`, so a coined second `p` block here
      would read as one the database is missing rather than as one content
      invented. (Spelled out rather than written as the ref it would be:
      `refs.py` holds every ref in prose to resolving, and cannot tell a
      spelling somebody is arguing *against* coining from a citation.)
      That is a spelling for Camille to settle, not for a row to assume.
    * **"once per round" has no `Usage`.** The four are at-will, encounter,
      daily and recharge, so the cadence is a `c.world.round` latch on the
      granted row and not a header field.

    The attack bonus itself is fine: it is the item's level plus 5, which is
    `_item_level(c)` through `c.attack(bonus, vs)` -- not `printed=`, which
    `world.scaling.trim` would re-level against the *holder*.

    **So the marker is knowingly wrong and is left alone deliberately.** The
    paragraph above says the hold is not `c.grant_inline`, and it is not:
    the live blocker is a **ref spelling** for Camille to settle, which is
    not a symbol and will never arrive as one, and the cadence is a latch
    rather than a header field. Re-pointing it here would split the symbol
    off `i1188p1`, which wears it for the same clause -- so the two move
    together, or the question goes on an issue. Not an authoring call.

    **Both obstacles are answered now.** The ref convention is Camille's
    ruling on `#1484` -- coined, formulaic, from the parent -- and
    `#1494` is the worked example. The cadence is what this note already
    said it was: *"a `c.world.round` latch on the granted row and not a
    header field"*. `Usage` genuinely has four members and none of them
    caps a thing that is not a power, so the latch is the answer rather
    than a workaround. #1496.

    **The explicit label is documentation, not a fix.** I wrote that the
    zone "had to" gain one so the granted row could find it, and that was
    wrong: `c.zone` already stores `label or self.ref`, so an unlabelled
    zone carries this row's ref anyway. The plant proved it -- removing
    the argument changes nothing and reds no arm, which is a passing
    plant that means *the change was unnecessary* rather than *the test
    is weak*. It stays because the granted row matches on that string and
    a reader should not have to know the default to see why."""
    c.zone(c.area(), label=c.ref, until=When.ENCOUNTER, difficult=True)
    c.grant_row(_BLESSING_ATTACK, on=c.me, until=When.ENCOUNTER)


@power("i3363p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3363p1(c: Cast) -> None:
    """A bearing on a place, held until an extended rest."""


@power("i3368p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3368p1(c: Cast) -> None:
    """Questioning statues about the last day."""


@power("i3370p1", level=5, cls=ITEM, usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i3370p1(c: Cast) -> None:
    """A message left in a tree for a day."""


@power("i3398x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3398x1(c: Cast) -> None:
    """"Since the end of your last turn" is kept by hand: a set filled on
    damage and emptied when the wearer's turn ends, read by the damage
    context's `target`."""
    seen: set[int] = set()

    def hurt(ev: DamageApplied) -> None:
        if ev.target == c.me and ev.source is not None and ev.source != c.me:
            seen.add(ev.source)

    def ended(ev: TurnEnd) -> None:
        if ev.actor == c.me:
            seen.clear()

    c.watch(DamageApplied, hurt, until=When.ENCOUNTER)
    c.watch(TurnEnd, ended, until=When.ENCOUNTER)
    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: ctx.get("target") in seen)


@power("i3398p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3398p1(c: Cast) -> None:
    """One ally pays a daily item use, and the wearer gets one back.

    **Both halves play. `c.expended(unspent=)` was never needed**:
    `Powers.available` is the complement already, per ref and for any
    creature, so `_item_dailies` answers "what has that ally still got"
    without a new argument on the verb that reads the spent set.
    `c.expend_row` takes the use off by ref, which is the price.

    The ally is chosen in the body rather than targeted, because the card
    prints no Target line -- and only allies who have something to lose
    are offered, so the row cannot be spent for nothing.

    "Of the same level or lower" is measured against the block the ally
    paid, which is the reading the sentence order gives: the cost is
    named first and the gain is bounded by it. A block's level is its
    item's, which is the row header's own number.
    """
    friends = [
        who for who in c.allies()
        if c.can_see(who) and _item_dailies(c, who, unspent=True)
    ]
    friend = c.choose(friends, "which ally loses a daily item use")
    if friend is None:
        return
    theirs = c.choose(
        _item_dailies(c, friend, unspent=True), "which of its daily item blocks"
    )
    if theirs is None or not c.expend_row(theirs, on=friend):
        return
    paid = get(theirs)
    cap = paid.level if paid is not None else c.level
    mine = [
        ref for ref in _item_dailies(c, c.me, unspent=False)
        if (row := get(ref)) is not None and row.level <= cap
    ]
    pick = c.choose(mine, "which of your daily item blocks comes back")
    if pick is not None:
        c.restore_use(pick, on=c.me)


def _brought_low_under_mark(world: World, me: int, ev: Any) -> bool:
    """"You reduce an enemy marked by your p5736 to 10 hit points or fewer."

    `DamageApplied` is the only event carrying what the creature has left,
    and the mark is that row's own hold, found by label.
    """
    if getattr(ev, "source", None) != me or getattr(ev, "hp", 99) > 10:
        return False
    target = getattr(ev, "target", None)
    if target is None:
        return False
    return any(
        eff.source == me and "p5736" in eff.label
        for eff in world.effects.of(target)
    )


@power("i3410p1", level=5, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you reduce an enemy marked by your p5736 to 10 hit points",
       on=Trigger(DamageApplied, _brought_low_under_mark,
                  "you bring a marked enemy to 10 hit points or fewer", creature=True))
def i3410p1(c: Cast) -> None:
    """Bring a marked enemy low enough and it drops outright.

    `p5736` is declared and its mark is an ordinary hold read by label, so
    the trigger is exact. `c.kill` goes out through the engine's one path
    from zero, so a character lands unconscious and dying -- which is what
    the card says -- and a monster dies.

    The printed threshold rises at level 15 and 25; the heroic one is 10 and
    the trigger already carries it.
    """
    victim = getattr(c.trigger, "target", None)
    if victim is not None:
        c.kill(on=victim)
@power("i3446x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3446x1(c: Cast) -> None:
    c.resist(3, DamageType.LIGHTNING, on=c.me, until=When.ENCOUNTER)
    c.resist(3, DamageType.THUNDER, on=c.me, until=When.ENCOUNTER)


@power("i3446p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.LIGHTNING, Keyword.THUNDER],
       trigger="you hit an enemy with a melee or ranged attack",
       on=Trigger(Hit, by_me, "you hit an enemy with an attack", at_once=True, creature=True))
def i3446p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    c.damage("1d6", dtype=DamageType.LIGHTNING, on=foe)
    for other in c.within(1, of=foe, side="enemy"):
        if other != foe:
            c.damage("1d6", dtype=DamageType.THUNDER, on=other)


@power("i811p1", level=5, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="the encounter begins, before you roll initiative",
       on=Trigger(InitiativeRolled, about_me, "you roll initiative"))
def i811p1(c: Cast) -> None:
    """The mount rolls with the rider's own modifier and the better of the
    two is kept, so it is two checks on one slot however the card phrases
    it -- which is `_keep_better_initiative`, as `i2966p1`. The animal
    never needs its own check made: using the rider's modifier is what
    makes the two rolls the same distribution, and only one creature holds
    the slot the result is for."""
    if _the_mount(c) is not None:
        _keep_better_initiative(c)


@power("i940x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i940x1(c: Cast) -> None:
    """"While adjacent to you" is asked of the board each time a defence
    is read; `query.defence` is handed the context that lets it."""
    beast = c.companion()
    if beast is not None:
        for d in (AC, FORT, REF, WILL):
            c.bonus(d, 1, on=beast, until=When.ENCOUNTER, kind="item",
                    when=_near_companion(c, beast, 1))


# -- level 6 ----------------------------------------------------------------


@power("i1226x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1226x1(c: Cast) -> None:
    """A language."""


@power("i1226p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE],
       trigger="you hit with a primal power using a weapon",
       on=Trigger(Hit, _hit_by_me_with(Keyword.PRIMAL),
                  "you hit with a primal power", at_once=True))
def i1226p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is not None:
        c.damage("1d6", dtype=DamageType.FIRE, on=foe)
        c.ongoing(5, DamageType.FIRE, on=foe)


@power("i1409x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1409x1(c: Cast) -> None:
    c.resist(5, DamageType.FIRE, on=c.me, until=When.ENCOUNTER)


@power("i1409p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE])
def i1409p1(c: Cast) -> None:
    """One weapon rather than all of them is not a distinction a damage
    bonus can draw, but the wearer swings one thing. The die is fire and
    carries that type."""
    c.bonus("damage", 0, dice="1d6", on=c.me, until=When.EONT,
            dtype=DamageType.FIRE)


@power("i1411p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you hit and damage an enemy with a melee attack",
       on=Trigger(Hit, both(by_me, by_melee),
                  "you hit an enemy with a melee attack", creature=True))
def i1411p1(c: Cast) -> None:
    c.heal(20 if getattr(c.trigger, "critical", False) else 10, on=c.me)


@power("i1500x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1500x1(c: Cast) -> None:
    """The extra square is laid on the hit rather than standing, so it
    only applies to the push the hit is about to make; the deafening is
    exact."""

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me:
            return
        c.forces(1, on=c.me, until=When.EOT)
        row = get(ev.power)
        if row is not None and Keyword.THUNDER in row.keywords:
            c.condition(Condition.DEAFENED, on=ev.target,
                        until=When.SAVE_ENDS)

    c.watch(Hit, landed, until=When.ENCOUNTER)


@power("i1500p1", level=6, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBlast(3), target=EACH_OTHER, keywords=[Keyword.THUNDER],
       attack=Attack(vs=FORT, printed=8),
       damage=Damage("1d6", 0, dtype=DamageType.THUNDER))
def i1500p1(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(1)
        c.condition(Condition.DEAFENED, until=When.SAVE_ENDS)


@power("i1805x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1805x1(c: Cast) -> None:
    """"When the item is visible" is not a state anything keeps; an item
    a character is wearing is worn, so the bonus stands."""
    _skills(c, 4, "intimidate")


@power("i1805p1", level=6, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i1805p1(c: Cast) -> None:
    """Marking an object."""


@power("i1805p2", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you roll a natural 1 on an attack roll or a saving throw",
       on=(
           Trigger(AttackRolled, lambda w, me, ev: (
               getattr(ev, "attacker", None) == me
               and getattr(ev, "natural", 0) == 1),
               "you roll a natural 1 on an attack roll"),
           Trigger(SavingThrow, lambda w, me, ev: (
               getattr(ev, "actor", None) == me
               and getattr(ev, "natural", 0) == 1),
               "you roll a natural 1 on a saving throw"),
       ))
def i1805p2(c: Cast) -> None:
    """Both printed rolls are declared, which is what a sequence of
    triggers is for.

    The second sentence is a banked reroll aimed at somebody else, and
    `c.reroll_attack(ev=)` is how that is written: it recomputes the
    outcome itself and re-totals the modifiers for `ctx["attacker"]`
    rather than for the caster, so the roll it mends or spoils is the
    enemy's. `keep="new"` is the printed *"use the second result"* and not
    `"worst"` -- the holder gets whatever comes up.

    "You **can** use a free action" is a choice, and a watch has no way to
    pass on one, so the hold is spent on the first landing blow from a foe
    in range and in sight. `result.hit` in the `AttackRolled` window is
    the engine's own provisional verdict -- `triggers.would_hit_me` reads
    it the same way -- and gating on it is what keeps the one use off a
    swing that was already missing."""
    if isinstance(c.trigger, SavingThrow):
        c.reroll_save(keep="new")
    else:
        c.reroll_attack(keep="new")

    def again(ev: AttackRolled) -> None:
        foe = getattr(ev, "attacker", None)
        result = getattr(ev, "result", None)
        if foe is None or foe not in c.enemies():
            return
        if c.distance(to=foe) > 10 or not c.can_see(foe):
            return
        if result is None or not result.hit:
            return
        c.reroll_attack(ev=ev, keep="new")

    c.watch(AttackRolled, again, until=When.ENCOUNTER, once=True)


@power("i1809x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1809x1(c: Cast) -> None:
    beast = _the_mount(c)
    if beast is not None:
        for d in (AC, FORT, REF, WILL):
            c.bonus(d, 1, on=beast, until=When.ENCOUNTER, kind="item")


@power("i1809p1", level=6, cls=ITEM, usage=AT_WILL, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an attack would damage the mount you are riding",
       on=Trigger(DamageRolled, lambda w, me, ev: (
           getattr(ev, "target", None) is not None
           and getattr(ev, "target", None) != me),
           "an attack would damage your mount"))
def i1809p1(c: Cast) -> None:
    """"Nothing can reduce or prevent" the rider's share is
    `unpreventable=True`. The rider elects to take the remainder off its
    mount, so its own resistances must not eat the part it volunteered
    for."""
    beast = c.mount()
    ev = c.trigger
    if beast is None or getattr(ev, "target", None) != beast:
        return
    was = max(0, getattr(ev, "amount", 0))
    c.halve(ev)
    c.flat(was // 2, on=c.me, unpreventable=True)


@power("i2421x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2421x1(c: Cast) -> None:
    c.bonus(FORT, 1, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i2421p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you make an Endurance or Nature check and dislike it",
       on=Trigger(SkillCheck, my_check("endurance", "nature"),
                  "you make an Endurance or Nature check"))
def i2421p1(c: Cast) -> None:
    """"Use either result" is `keep="best"`, which is the difference
    between this and the rerolls that must take the second number."""
    c.reroll_check(keep="best")


@power("i2506x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2506x1(c: Cast) -> None:
    """Untyped in neither direction: the card prints "item bonus". Both
    halves are one gate read off the damage context's `target`, which is
    the enemy the card means by "that enemy"."""
    beast = c.companion()
    if beast is None:
        return

    def flanked(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return foe is not None and _flanking_with(c, beast, foe)

    for who in (c.me, beast):
        c.bonus("damage", 1, on=who, until=When.ENCOUNTER, kind="item",
                when=flanked)


@power("i3097x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3097x1(c: Cast) -> None:
    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_bloodied_gate(c, True))


@power("i3097p1", level=6, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="an enemy bloodies you but does not drop you",
       on=Trigger(Bloodied, _bloodied_by_a_foe, "an enemy bloodies you"))
def i3097p1(c: Cast) -> None:
    c.reroll_damage(on=c.me, until=When.EONT)


@power("i3371x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3371x1(c: Cast) -> None:
    c.resist(5, DamageType.PSYCHIC, on=c.me, until=When.ENCOUNTER)


@power("i3371p1", level=6, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PSYCHIC],
       trigger="an enemy attack hits your Will",
       on=Trigger(AttackRolled, lambda w, me, ev: (
           getattr(ev, "target", None) == me
           and str(getattr(ev, "vs", "")) == "will"
           and getattr(ev, "total", 0) >= getattr(ev, "defence", 99)),
           "an attack hits your Will"))
def i3371p1(c: Cast) -> None:
    """Declared on `AttackRolled`: the die is down and the total known, but
    the defence is read again once this window closes, so turning the blow
    aside still works. `Hit` carries no defence to ask."""
    foe = getattr(c.trigger, "attacker", None)
    c.cancel()
    if foe is not None:
        c.damage("2d10", dtype=DamageType.PSYCHIC, on=foe)
        c.dazed(on=foe, until=When.EONT)


@power("i3376p1", level=6, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i3376p1(c: Cast) -> None:
    """The ally's five damage is optional and is offered to the ally rather
    than taken from them, and "cannot be prevented in any way" is
    `unpreventable=True` -- so an ally with resistance cannot volunteer a
    cheaper five and still buy the larger heal."""
    c.shift(2)

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me or not by_melee(c.world, c.me, ev):
            return
        friends = [a for a in c.within(5, side="ally")]
        if friends and c.may("take 5 damage", who=friends[0]):
            c.flat(5, on=friends[0], unpreventable=True)
            c.heal(10, on=c.me)
        else:
            c.heal(5, on=c.me)

    c.watch(Hit, landed, until=When.EOT, once=True)


# -- level 7 ----------------------------------------------------------------


@power("i1020x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1020x1(c: Cast) -> None:
    """`MoveEnd` carries `kind_` and fires where the creature has landed,
    which is the moment "when you shift" is asking about."""

    def moved(ev: MoveEnd) -> None:
        if ev.actor == c.me and ev.kind_ == "shift":
            c.bonus(AC, 1, on=c.me, until=When.EONT, kind="item")
            c.bonus(REF, 1, on=c.me, until=When.EONT, kind="item")

    c.watch(MoveEnd, moved, until=When.ENCOUNTER)


@power("i1020p1", level=7, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1020p1(c: Cast) -> None:
    c.shift(2)


@power("i1255x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1255x1(c: Cast) -> None:
    _skills(c, 1, "intimidate")


@power("i1255p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FEAR],
       trigger="you score a critical hit with a weapon attack",
       on=Trigger(Hit, _my_crit_with(Keyword.WEAPON),
                  "you score a critical hit with a weapon attack"))
def i1255p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    c.penalty("attack", 2, on=foe, until=When.EONT)
    for other in c.within(1, of=foe, side="enemy"):
        if other != foe:
            c.penalty("attack", 2, on=other, until=When.EONT)


@power("i1704x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1704x1(c: Cast) -> None:
    """"Obscured squares" is the square's own light, which
    `query.light_level` reads -- worst wins over the terrain map and any
    darkening zone standing on it. So the trait watches the start of the
    turn, asks the squares the wearer is standing on, and lays a *carried*
    concealment for the window, which is what "even if you leave the square"
    wants: `light_concealment` is recomputed from wherever the creature is
    and cannot follow it out.

    Gated on the looker rather than laid flat, because light conceals from
    whoever cannot see in it. `c.conceal(when=)` is handed the attack
    context and that carries `attacker`, so the gate asks `query.sees_in` of
    the creature swinging -- laid flat this would conceal from darkvision,
    which never had the penalty to keep. Cover and concealment take the
    larger, so while the wearer is still standing in the dark the carried
    one changes nothing."""
    def carry(ev: TurnStart) -> None:
        from combat_engine.engine.types import Light

        if ev.actor != c.me:
            return
        levels = {
            query.light_level(c.world, square)
            for square in query.squares(c.world, c.me)
        }
        if Light.DARK in levels:
            worst, total = Light.DARK, True
        elif Light.DIM in levels:
            worst, total = Light.DIM, False
        else:
            return

        def gate(ctx: dict[str, Any]) -> bool:
            foe = ctx.get("attacker")
            if foe is None:
                return True
            far = query.distance_between(c.world, foe, c.me)
            return not query.sees_in(c.world, foe, worst, far)

        c.conceal(on=c.me, until=When.EONT, total=total, when=gate)

    c.watch(TurnStart, carry, until=When.ENCOUNTER)


@power("i1704p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON],
       trigger="you hit an enemy with a weapon attack",
       on=Trigger(Hit, _hit_by_me_with(Keyword.WEAPON),
                  "you hit an enemy with a weapon attack", at_once=True, creature=True))
def i1704p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is not None:
        c.damage("1d6", dtype=DamageType.POISON, on=foe)


@power("i1742x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1742x1(c: Cast) -> None:
    """A ritual's skill check. Rituals are not a fight."""


@power("i1742p1", level=7, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you take damage of a specific type",
       on=Trigger(DamageRolled, lambda w, me, ev: (
           getattr(ev, "target", None) == me
           and getattr(ev, "dtype", None) is not None
           and str(getattr(ev, "dtype", "")) != "untyped"),
           "you take typed damage"))
def i1742p1(c: Cast) -> None:
    kind = getattr(c.trigger, "dtype", None)
    if kind is not None:
        c.resist(5, kind, on=c.me, until=When.ENCOUNTER)


@power("i1807x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1807x1(c: Cast) -> None:
    """The resistance is exact, and the conditional half is sayable now.

    "If an **enemy** causes you to lose a healing surge" needed to be told
    apart from spending one yourself, and `SurgeSpent.source` is who caused
    it (#386). A surge the creature pays on its own account has `source`
    equal to itself, so the test is that somebody else -- and an enemy --
    did it.
    """
    me = c.me

    def taken(ev: SurgeSpent) -> None:
        if ev.actor != me or ev.source in (0, me):
            return
        if ev.source in c.enemies():
            c.resist(5, DamageType.NECROTIC, on=me, until=When.ENCOUNTER)

    c.watch(SurgeSpent, taken, until=When.ENCOUNTER, on=me, label=c.ref)


@power("i2101p1", level=7, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use a primal power with the polymorph keyword",
       on=Trigger(PowerUsed, _used_with(Keyword.POLYMORPH),
                  "you use a polymorph power"))
def i2101p1(c: Cast) -> None:
    """Both keywords are printed; `_used_with` asks for the polymorph one,
    which is the narrower of the two and the one that names the moment."""
    c.temp_hp(2 + c.con_mod, on=c.me)


@power("i2159x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2159x1(c: Cast) -> None:
    _skills(c, 2, "stealth")


@power("i2159p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you roll initiative",
       on=Trigger(InitiativeRolled, about_me, "you roll initiative"))
def i2159p1(c: Cast) -> None:
    """The clause that beats blindsight and tremorsense asks for nothing
    the hide does not already have. `query.hidden_from` is the
    `HIDDEN_FROM` relation less `query.sees_through`, and `sees_through`
    consults see-invisible and truesight and nothing else -- neither sense
    is wired to defeat hiding, so a creature with one already cannot see a
    hidden creature. Both senses do exist on the board and have working
    ranges; they answer `query.sees_in`, which is the light model and not
    this.

    If `sees_through` ever learns them, this is the row the narrowing has
    to come back to."""
    c.hide(until=When.EONT)


@power("i2419x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2419x1(c: Cast) -> None:
    c.bonus("skill:athletics", 4, on=c.me, until=When.ENCOUNTER,
            kind="item", when=_bloodied_gate(c, False))


@power("i2419p1", level=7, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PSIONIC],
       trigger="you hit with an unaugmented at-will attack power",
       out_of_combat=True)
def i2419p1(c: Cast) -> None:
    """`c.jump` asks for no check and needs no running start, so the whole
    printed benefit is the removal of a cost the engine never charges.
    Inert by construction rather than unwritten: there is no jump action
    and no Athletics roll for a circumstance to be carved out of."""


@power("i2967p1", level=7, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.BEAST],
       is_charge=True)
def i2967p1(c: Cast) -> None:
    """`charges=True` or the engine measures the reach before the run and
    refuses the row whenever the target is further off than a sword."""
    foe = c.target
    if foe is None:
        return
    c.charge_at(foe)
    beast = c.companion()
    if beast is not None:
        c.charge_at(foe, who=beast)


@power("i3359p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3359p1(c: Cast) -> None:
    """A bearing on an object the wearer has held."""


@power("i3384p1", level=7, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def i3384p1(c: Cast) -> None:
    """`PowerResolved` rather than `Hit`: the shift is printed as
    happening *after* the attack, hit or miss, and `PowerUsed` announces
    before the body has run."""
    c.jump(c.speed_of())

    def finished(ev: PowerResolved) -> None:
        if ev.actor != c.me or ev.power == c.ref:
            return
        row = get(ev.power)
        if row is not None and row.reach is not None and row.reach.kind == "melee":
            c.shift(max(1, c.speed_of() // 2))

    c.watch(PowerResolved, finished, until=When.EOT, once=True)


@power("i3443x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3443x1(c: Cast) -> None:
    """Five points of fire resistance, and only on a fire attack -- which
    is the damage type the context carries, not the power's keywords:
    "your fire attacks" is about what the blow deals."""
    c.ignore_resistance(
        5, DamageType.FIRE, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("dtype") is DamageType.FIRE,
    )


@power("i3443p1", level=7, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.FIRE, Keyword.TELEPORTATION],
       trigger="a creature within 10 squares of you takes fire damage",
       on=Trigger(DamageApplied, lambda w, me, ev: (
           getattr(ev, "dtype", None) is DamageType.FIRE
           and getattr(ev, "target", None) is not None),
           "a creature within 10 squares takes fire damage"))
def i3443p1(c: Cast) -> None:
    """"Before and after the teleportation" is two separate reads of who
    is adjacent, taken either side of the move."""
    burned = getattr(c.trigger, "target", None)
    if burned is None or c.distance(burned) > 10:
        return
    before = set(c.within(1, side="enemy"))
    square = _free_near(c, burned)
    if square is not None:
        c.teleport(10, to=square)
    for foe in before | set(c.within(1, side="enemy")):
        c.flat(3, dtype=DamageType.FIRE, on=foe)


@power("i455x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i455x1(c: Cast) -> None:
    """+2 to disable a trap, +2 to forage or navigate underground.

    Inert, and **not** for the reason this said. "No fight rolls Thievery or
    Dungeoneering" is false -- thievery is rolled three times in this tree
    and `i455p1`, the very next row, is an encounter free action triggered by
    one. #691.

    The claim that holds is the one `dsl.narrative` states: *the circumstance,
    never the skill*. Both bonuses are gated on disabling a trap and on
    foraging or navigating, and a board presents neither."""


@power("i455p1", level=7, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you make a Thievery or Dungeoneering roll and dislike it",
       on=Trigger(SkillCheck, my_check("thievery", "dungeoneering"),
                  "you make a Thievery or Dungeoneering check"))
def i455p1(c: Cast) -> None:
    """"Whether it is higher or lower" is `keep="new"`."""
    c.reroll_check(keep="new")


# -- level 8 ----------------------------------------------------------------


@power("i1132p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1),
       target=Target("enemy", 1, label="an enemy you missed this turn",
                     missed_by_me_this_turn=True))
def i1132p1(c: Cast) -> None:
    """"The same enemy" is the one you **missed**, which is the whole point
    of this card and the thing two notes in a row got wrong.

    The printed Requirement is *"you must have **missed** an enemy with a
    melee attack during this turn"*, and the effect then swings at that
    same enemy. So `missed_by_me_this_turn`, not the hit-shaped field
    beside it: the two are not opposites, since a creature can be both hit
    and missed in one turn.

    **I mis-marked this row at `81e1e08`** -- re-pointed it to
    `Target.hit_by_me_this_turn` with the rest of its family, off a
    docstring that said "hit **or** missed" and was right. Reading the
    card is what caught it, one commit later. The original note's only
    real error was the claim that neither was recorded; both are, off the
    log.

    The Requirement is the target line rather than a `requires=`, because
    the card narrows *which enemy* and a Requirement would allow the swing
    and then let it land on anybody."""
    foe = c.target
    if foe is not None and c.basic(on=foe) and c.landed:
        c.grants_advantage(on=foe, until=When.EONT)


@power("i1205x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1205x1(c: Cast) -> None:
    c.bonus("skill:insight", 4, on=c.me, until=When.ENCOUNTER,
            kind="item", when=_bloodied_gate(c, False))


@power("i1205p1", level=8, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PSIONIC],
       trigger="you hit with an unaugmented at-will attack power",
       on=Trigger(Hit, _at_will_hit, "you hit with an at-will attack power"))
def i1205p1(c: Cast) -> None:
    if _unaugmented(c):
        c.temp_hp(10, on=c.me)


@power("i1614x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1614x1(c: Cast) -> None:
    _skills(c, 2, "diplomacy", "insight")


@power("i1614p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you roll a Diplomacy or Insight check",
       on=Trigger(SkillCheck, my_check("diplomacy", "insight"),
                  "you roll a Diplomacy or Insight check"))
def i1614p1(c: Cast) -> None:
    c.reroll_check(keep="new")


@power("i1695x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1695x1(c: Cast) -> None:
    """"Only a -2 penalty to attack rolls" when you run.

    **The old note said "running is not an action the engine takes, so
    there is no -5 to soften", and both halves of that were wrong by the
    end.** `actions._movement` builds a run and `actions.perform` walks it;
    what was missing was the -5 itself, which that branch never laid --
    it modelled the combat advantage and nothing else. #669.

    `c.run_penalty(2)` says the replacement rather than the difference, so
    the arithmetic from the printed 5 stays at the one site that lays the
    penalty and this row does not have to know what 5 is."""
    c.run_penalty(2, on=c.me, until=When.ENCOUNTER)


@power("i1695p1", level=8, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1695p1(c: Cast) -> None:
    c.bonus(FORT, 2, on=c.me, until=When.EONT, kind="power")


def _missed_everything(world: World, me: int, ev: PowerResolved) -> bool:
    """"You use an encounter or daily power and miss all targets."

    Asked of `PowerResolved` because that is the only event carrying every
    roll a use made -- `Miss` is announced once per target and knows nothing
    about the others, which is why this row read as "missed one of several"
    and was marked `Miss.all_targets` for a field that does not exist. The
    same shape `powers/wizard/level_10.py` uses for "miss with at least two".

    An empty `rolls` is **not** missing everything: a power that rolled
    nothing did not miss, it did not attack.
    """
    if ev.actor != me or not ev.rolls:
        return False
    row = get(ev.power)
    if row is None or row.usage is Usage.AT_WILL:
        return False
    return all(not getattr(roll, "hit", False) for roll in ev.rolls)


@power("i1908p1", level=8, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use an encounter or daily power and miss all targets",
       on=Trigger(PowerResolved, _missed_everything,
                  "you miss every target of one encounter or daily power"))
def i1908p1(c: Cast) -> None:
    """The trigger is exact now; the payout was always writable.

    `PowerResolved` carries every `AttackResult` the use produced, so "all
    targets" is a question about the set rather than about one `Miss`. The
    bonus lands after resolution, which is where the card puts it -- unlike
    a reroll, which `p10354` records as unwritable from here.
    """
    c.bonus("damage", 0, dice="1d6", on=c.me, until=When.EONT, once=True)


@power("i1908p2", level=8, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an enemy hits you while you are adjacent to an ally",
       on=Trigger(DamageRolled, targets_me, "an enemy damages you"))
def i1908p2(c: Cast) -> None:
    friends = c.within(1, side="ally")
    if not friends:
        return
    ally = friends[0]
    was = max(0, getattr(c.trigger, "amount", 0))
    c.halve()
    c.flat(was // 2, on=ally)
    foe = getattr(c.trigger, "source", None)
    if foe is not None:
        c.bonus("attack", 1, on=ally, until=When.EOTNT, kind="power",
                when=_against(foe))


@power("i2153p1", level=8, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an attack bloodies you or drops you to 0 hit points",
       on=(
           Trigger(Bloodied, about_me, "you are bloodied"),
           Trigger(Dropped, about_me, "you drop to 0 hit points"),
       ))
def i2153p1(c: Cast) -> None:
    beast = c.companion()
    if beast is not None:
        c.pull(10, on=beast)


@power("i2164x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2164x1(c: Cast) -> None:
    _on_second_wind(c, lambda: c.shift(1))


@power("i2164p1", level=8, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="an enemy bloodies you but does not drop you",
       on=Trigger(Bloodied, _bloodied_by_a_foe, "an enemy bloodies you"))
def i2164p1(c: Cast) -> None:
    c.temp_hp(c.surge_value(), on=c.me)


@power("i2383x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2383x1(c: Cast) -> None:
    _skills(c, 1, "arcana", "history", "nature", "religion")


@power("i2383p1", level=8, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION])
def i2383p1(c: Cast) -> None:
    c.teleport(1 + max(c.cha_mod, c.wis_mod))


@power("i2427p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="a critical hit is scored on you",
       on=Trigger(Hit, _crit_on_me, "a critical hit is scored on you"))
def i2427p1(c: Cast) -> None:
    c.surge(on=c.me)


@power("i2671p1", level=8, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="the mount you are riding would be pulled, pushed or slid",
       on=Trigger(ForcedMove, lambda w, me, ev: (
           getattr(ev, "target", None) is not None
           and getattr(ev, "target", None) != me),
           "your mount would be moved"))
def i2671p1(c: Cast) -> None:
    beast = c.mount()
    if beast is not None and getattr(c.trigger, "target", None) == beast:
        c.cancel()


@power("i2860x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2860x1(c: Cast) -> None:
    """Flying is a movement mode rather than a kind of move, so the second
    half asks `MoveEnd.kind_` for the shift and `c.moving_as` for the
    flight."""
    _skills(c, 2, "acrobatics", "athletics")

    def moved(ev: MoveEnd) -> None:
        if ev.actor != c.me:
            return
        if ev.kind_ == "shift" or c.moving_as("fly", on=c.me):
            c.bonus("attack", 1, on=c.me, until=When.EOT, kind="power",
                    once=True)

    c.watch(MoveEnd, moved, until=When.ENCOUNTER)


@power("i3386p1", level=8, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def i3386p1(c: Cast) -> None:
    c.move(max(1, c.speed_of() // 2))

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me or not by_melee(c.world, c.me, ev):
            return
        c.immobilized(on=ev.target, until=When.EONT)
        c.shift(1)

    c.watch(Hit, landed, until=When.EOT, once=True, waits=True)


@power("i3401x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3401x1(c: Cast) -> None:
    """Written. The old note had the whole of it except the verb, which #747
    added: insubstantial takes a `when=` now and records it in
    `Defences.half_when`.

    Total concealment was always readable -- `query.concealment_of` answers
    `Cover.SUPERIOR` for it -- and the one thing to be careful of is **which
    key**: concealment modifiers are gated on `attacker`, the attack
    context's word, while this gate is asked the *damage* context, whose
    word is `source`. So the ref is translated rather than passed through.

    Not the same question as `i2426x1`'s, and deliberately not sharing a
    helper with it: that card asks whether the attacker can see you at all,
    this one asks whether your concealment from it is total. A creature in
    deep shadow has the second without the first."""
    me = c.me

    def total_concealment_from(ctx: dict[str, Any]) -> bool:
        swinging = ctx.get("source")
        if not isinstance(swinging, int) or swinging == me:
            return False
        return (
            concealment_of(c.world, me, {"attacker": swinging})
            is Cover.SUPERIOR
        )

    c.insubstantial(on=me, until=When.ENCOUNTER, when=total_concealment_from)


@power("i3401p1", level=8, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON],
       trigger="you hit a creature with a melee or a ranged attack",
       on=Trigger(Hit, by_me, "you hit a creature with an attack", creature=True))
def i3401p1(c: Cast) -> None:
    """Ongoing damage is dealt with the creature that laid it as the
    source -- `durations` hands `eff.source` to `world.damage` -- so an
    ignore laid on the wearer reaches it. Gated on the burning creature
    rather than on the power, because the burn's `detail` is the effect's
    own description and not a ref."""
    foe = getattr(c.trigger, "target", None)
    if foe is not None:
        c.ongoing(5, DamageType.POISON, on=foe)
        c.ignore_resistance(
            None, DamageType.POISON, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("target") == foe,
        )


@power("i3445p1", level=8, cls=ITEM, usage=DAILY, action=REACTION,
       reach=CloseBurst(10), target=SELF, no_provoke=True,
       trigger="an enemy pulls, pushes, or slides you",
       on=Trigger(ForcedMove, _forced_on_me, "an enemy moves you"))
def i3445p1(c: Cast) -> None:
    ev = c.trigger
    foe = getattr(ev, "source", None)
    if foe is not None:
        c.push(max(1, getattr(ev, "squares", 1)), on=foe)


@power("i441p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=EACH_OTHER, keywords=[Keyword.FEAR])
def i441p1(c: Cast) -> None:
    c.penalty("attack", 2, until=When.EOTNT)


@power("i441p2", level=8, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=Ranged(3), target=ONE_ALLY, no_provoke=True,
       keywords=[Keyword.TELEPORTATION],
       trigger="an enemy hits you with an attack",
       on=Trigger(Hit, targets_me, "an enemy hits you"))
def i441p2(c: Cast) -> None:
    """`c.redirect` only works from inside the interrupt window of the
    attack being answered, which is exactly where this row is."""
    ally = c.target
    if ally is None:
        return
    c.swap(ally)
    c.redirect(to=ally)


@power("i740x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i740x1(c: Cast) -> None:
    _skills(c, 2, "insight", "perception")


@power("i865p1", level=8, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an attack hits your familiar",
       on=Trigger(Hit, lambda w, me, ev: (
           getattr(ev, "target", None) is not None
           and getattr(ev, "target", None) != me),
           "an attack hits your familiar"))
def i865p1(c: Cast) -> None:
    fam = c.familiar()
    if fam is None or getattr(c.trigger, "target", None) != fam:
        return
    c.bonus(AC, 4, on=fam, until=When.EONT, kind="power")
    c.bonus(REF, 4, on=fam, until=When.EONT, kind="power")


# -- level 9 ----------------------------------------------------------------


@power("i1021p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       requires=_bloodied_req, requires_text="you must be bloodied")
def i1021p1(c: Cast) -> None:
    c.temp_hp(c.surge_value(), on=c.me)


@power("i1716x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1716x1(c: Cast) -> None:
    c.initiative(1, on=c.me, kind="item")
    for friend in c.within(5, side="team"):
        c.initiative(1, on=friend, kind="item")


@power("i2173x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2173x1(c: Cast) -> None:
    """Untyped: the card prints a bare "+2 bonus". "Charm or fear" is the
    keywords of the row that laid the hold, which the saving-throw context
    now carries."""
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER,
            when=_save_keywords(Keyword.CHARM, Keyword.FEAR))


@power("i2173p1", level=9, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you are dominated",
       on=Trigger(RelationSet, _dominated_on_me, "you are dominated"))
def i2173p1(c: Cast) -> None:
    """`dsl.use` spends the use above the body, so the row can hand its
    own back: `c.restore_use` undoes exactly the `note_use` that was
    made on the way in."""
    if not c.save(on=c.me):
        c.restore_use(c.ref, on=c.me)


@power("i2968x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2968x1(c: Cast) -> None:
    beast = c.companion()
    if beast is not None:
        c.bonus("skill:intimidate", 2, on=c.me, until=When.ENCOUNTER,
                kind="item", when=_near_companion(c, beast, 5))


@power("i2968p1", level=9, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF, keywords=[Keyword.BEAST],
       trigger="an adjacent enemy targets you with a melee attack",
       on=Trigger(AttackDeclared, both(targets_me, by_melee),
                  "an adjacent enemy targets you with a melee attack"))
def i2968p1(c: Cast) -> None:
    """The slide is what creates the reach, so the swing is asked for only
    where it ended up. Written outside the guard, a beast that could not be
    slid -- every square around the enemy occupied, or two squares not far
    enough -- still bit it from wherever it was standing."""
    beast = c.companion()
    foe = getattr(c.trigger, "attacker", None)
    if beast is None or foe is None or not c.adjacent(beast):
        return
    square = _free_near(c, foe)
    if square is not None:
        c.slide(2, on=beast, to=square)
    if c.adjacent_to(foe, beast):
        c.basic(who=beast, on=foe)


@power("i3067x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3067x1(c: Cast) -> None:
    c.initiative(1, on=c.me, kind="item")
    _skills(c, 1, "perception")


@power("i3067p1", level=9, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=Melee(1), target=ONE_CREATURE,
       attack=Attack(vs=WILL, printed=12),
       trigger="an enemy enters a square adjacent to you",
       on=Trigger(AdjacencyGained, closed_on_me,
                  "an enemy moves adjacent to you"))
def i3067p1(c: Cast) -> None:
    """The penalty is gated on the attack context's `target`, which is
    what "attack rolls that include you as a target" means."""
    if not c.strike():
        return
    c.grants_advantage(until=When.EONT)
    c.penalty("attack", 2, until=When.EONT, when=_against(c.me))


@power("i3110x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3110x1(c: Cast) -> None:
    """*"The mount ignores the effect of difficult terrain and can cross
    liquid surfaces as if they were solid ground."*

    **Two permissions in one sentence, and they must not be one call.**
    The old note had the measurement right: every wet square this engine
    could build was `content.terrain._ROUGH`'s `"shallow water"`, a label
    on a difficult square, so the first clause already covered it and the
    second had nothing left to apply to. `Grid.liquid` is the layer that
    was missing -- deep liquid, which is not rough going but a surface you
    would go *through*.

    It is deliberately **not** a difficult label, and this row is why. If
    it were, the `c.ignores_difficult` above would waive it, the card's
    two sentences would collapse into one, and nothing could tell a row
    that wrote both from a row that wrote either. `Grid.liquid` carries
    the argument in full; `World._wet_squares` is the separate term it
    buys.

    **The third sentence needs nothing written.** *"Any adverse effect of
    that terrain, such as the damage from acid or magma, still affects the
    mount normally"* -- the permission waives the *going* and touches no
    damage, so a hazard laying harm over a liquid square goes on laying
    it. That is a negative, asserted rather than coded. `#1449`."""
    beast = _the_mount(c)
    if beast is not None:
        c.ignores_difficult(on=beast, until=When.ENCOUNTER)
        c.crosses_liquid(on=beast, until=When.ENCOUNTER)


@power("i3358p1", level=9, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(20), target=NO_TARGET, keywords=[Keyword.ZONE],
       out_of_combat=True)
def i3358p1(c: Cast) -> None:
    """Six hours of calmer weather. There is no weather."""


@power("i3369p1", level=9, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3369p1(c: Cast) -> None:
    c.bonus("skill:intimidate", 2, on=c.me, until=When.EONT, kind="power")


@power("i3400x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3400x1(c: Cast) -> None:
    """"Knowledge checks" is a named set of five skills, so it is five
    real modifiers rather than a missing key for "any"."""
    _skills(c, 2, "arcana", "dungeoneering", "history", "nature", "religion")


@power("i3400p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(5), no_provoke=True, target=ONE_ALLY)
def i3400p1(c: Cast) -> None:
    """The vulnerability and the resistance are exact, and the extra die
    is necrotic like the attacks it rides on."""
    c.vulnerable(5, DamageType.NECROTIC, until=When.ENCOUNTER)
    if not c.first:
        return
    c.resist(10, DamageType.NECROTIC, on=c.me, until=When.ENCOUNTER)
    c.bonus("damage", 0, dice="1d6", on=c.me, until=When.ENCOUNTER,
            dtype=DamageType.NECROTIC,
            when=_dtype_gate(DamageType.NECROTIC))


@power("i3455x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3455x1(c: Cast) -> None:
    """**The vision half is written, and "neither half can be said" was
    wrong about it.** This row was refused in play on the ground that
    low-light vision wants a light model `i1704x1` is also waiting for. The
    model landed: `query.light_level` reads a `dim_radius` modifier and the
    obscuring zones, `query.concealment_from` turns a dim square into
    `Cover.PARTIAL`, and `query.sees_in` waives exactly that for a creature
    with the `low_light` key. So `c.low_light` is the printed sentence, it
    is read, and 14 rows across the tree already write it. #686 records the
    same mistake -- five rows left `out_of_combat` on "light is not
    modelled" after the model existed -- which is what this note had
    repeated.

    **The save half is a narrowing, not a missing verb, and the marker
    named the wrong field.** `c.reroll_save(keep="best")` *is* "roll twice
    and use either result" -- it rerolls the triggering throw, takes the
    better natural and writes `saved` back, which is the half the old note
    said had to be "answered on the event". What cannot be said is *which*
    throws this applies to: "an ongoing damage effect that deals fire
    damage or radiant damage".

    **Re-pointed from `SavingThrow.ongoing` to `SavingThrow.dtypes`**,
    because the one field settles the whole clause and the other settles
    half of it. `durations.save` builds the modifier context with
    `"dtypes": eff.ongoing_types or ((eff.ongoing[1],) if eff.ongoing else
    ())` -- empty exactly when the effect deals no ongoing damage -- so a
    non-empty tuple is the `ongoing` flag and its members are the fire-or-
    radiant test. The event carries `keywords`, `when_` and `granted_via`
    and not this, and `keywords` is the laying row's, not the burn's, so it
    answers a different question. The shape is already house style:
    `DamageRolled.dtypes` is the same sorted serialisable tuple, and
    `SavingThrow.keywords` was added the same way for `#1120`.

    **Both halves are written now**, and the note above was right about
    where the gap was: `SavingThrow.dtypes` landed in `#1391`, mirroring
    the `ctx["dtypes"]` that `durations.save` had built all along, so the
    narrowing the clause needed is one membership test.

    A `c.watch` and not a declared trigger, because the row has a standing
    job too -- `on=` would mean the body runs only when a save happens and
    the low-light half would never be laid. That is the same reason `f2246`
    is written this way.

    `keep="best"` is the printed *"use either result"*, as against
    `"new"`, which is the other printed shape (*"even if it is worse"*).
    And the guard is `ev.actor == me`: `c.watch`'s `on=` names who holds
    the watch, not whose throws it hears, so without it the item would
    reroll an ally's burn saves as well."""
    me = c.me
    c.low_light(until=When.ENCOUNTER)

    def burned(ev: SavingThrow) -> None:
        # A non-empty `dtypes` **is** the "ongoing damage effect" half of
        # the sentence -- `durations` builds it from `eff.ongoing_types` or
        # the single `eff.ongoing` type and leaves it empty for an effect
        # that deals no ongoing damage -- so one test answers both halves.
        if ev.actor != me:
            return
        if {DamageType.FIRE, DamageType.RADIANT} & set(ev.dtypes):
            c.reroll_save(keep="best", ev=ev)

    c.watch(SavingThrow, burned, until=When.ENCOUNTER, on=me, label=c.ref)


@power("i3455p1", level=9, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.FIRE, Keyword.RADIANT],
       trigger="you use an at-will attack power and hit at least one target",
       on=Trigger(Hit, _at_will_hit, "you hit with an at-will attack power"))
def i3455p1(c: Cast) -> None:
    """"Ongoing 5 fire and radiant" is one burn of two types -- five a
    turn, one save, and shrugged off only as far as the creature resists
    both. The d6 is rolled per target hit, and the trigger fires once per
    hit, so it is rolled here."""
    foe = getattr(c.trigger, "target", None)
    if foe is not None and c.roll("1d6") >= 3:
        c.ongoing(5, dtypes=(DamageType.FIRE, DamageType.RADIANT), on=foe)


@power("i512x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i512x1(c: Cast) -> None:
    _skills(c, 2, "diplomacy", "intimidate")


@power("i512p1", level=9, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(3), target=NO_TARGET,
       keywords=[Keyword.PSYCHIC, Keyword.ZONE])
def i512p1(c: Cast) -> None:
    """"Each ally within the zone deals 1d6 extra psychic damage with any
    attack that does not include you as a target."

    **The die is on the zone now, not on whoever happened to be standing
    there.** This used to walk the squares once and lay the bonus per ally,
    because `c.grants_in` carried a flat number and not a rolled one -- and
    its own note said what that cost: *"an ally who walks in later does not
    pick it up."* A zone whose benefit is decided at the moment it is made
    is not a zone. `c.grants_in(dice=)` hands the die through to `c.bonus`,
    which has always taken one, and `_while_inside` lays it on whoever is
    inside now.

    The `when=` gate is the printed exception -- "any attack that does not
    include you as a target" -- and it was never the hold.

    The Level 19 line is epic and out of band."""
    area = c.area()
    zone = c.zone(area, until=When.EONT)
    c.grants_in(
        zone, "damage", 0, side="ally", dice="1d6",
        dtype=DamageType.PSYCHIC,
        when=lambda ctx: ctx.get("target") != c.me,
    )


# -- level 10 ---------------------------------------------------------------


@power("i1493x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1493x1(c: Cast) -> None:
    """Asked on the first `RoundStart` and not here: `Encounter.start`
    arms the traits *before* it applies `Condition.SURPRISED`, so the
    obvious read at arming time is false in every fight that has a
    surprise round -- which is the only fight this clause is about."""
    beast = c.companion()
    if beast is None:
        return
    c.bonus("skill:perception", 3, on=beast, until=When.ENCOUNTER,
            kind="item")

    def opened(ev: RoundStart) -> None:
        if not c.is_(Condition.SURPRISED, on=beast):
            c.cure(Condition.SURPRISED, on=c.me)

    c.watch(RoundStart, opened, until=When.ENCOUNTER, once=True)


@power("i1675x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1675x1(c: Cast) -> None:
    """The same shape as `i958x1`; the card's "level 1" is every at-will
    there is, so the two lists are the same list."""
    ref = c.choose(_arcane_rows(Usage.AT_WILL, 1), "which arcane at-will")
    if ref is not None:
        c.grant_row(ref, on=c.me, uses=1)


@power("i1675p1", level=10, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use an arcane attack power and miss all targets",
       on=Trigger(Miss, _hit_by_me_with(Keyword.ARCANE),
                  "you miss with an arcane attack power", at_once=True))
def i1675p1(c: Cast) -> None:
    """**Re-aimed off `Miss.all_targets`, which names no field.** The
    trigger half *is* writable: `PowerResolved` carries every
    `AttackResult`, so "miss all targets" is `all(not roll.hit for roll in
    ev.rolls)` -- `_missed_everything` above does exactly that.

    It is the **effect** that cannot move there. A reroll has to happen
    before the attack resolves to buy anything; from `PowerResolved` every
    miss is already resolved, so a roll turned into a hit lands no damage
    and no rider. `p10354` carries the same marker for the same reason and
    is the row to fix this alongside.

    So it stays on `Miss` and rerolls the one it is about.

    **That used to say "a narrower rule than the card's", and the trigger
    half is the opposite.** `Miss` carries `attacker`, `target` and `power`
    and nothing else -- no `among`, which `Hit` has as a plain attribute --
    so "miss **all** targets" cannot be asked at the moment of a miss, and
    this fires on the *first* arcane miss even when another target in the
    same burst was hit. That is a free daily reroll the card does not give.
    The effect half is narrower and the trigger half is wider; only the
    second is a fault.

    The one sound narrowing available without the engine is to refuse a
    power that can target more than one creature -- `get(ev.power).target`
    answers that off the header -- since for a single-target power one miss
    *is* missing every target. Not done here: `f2448`, `i1676p1` and
    `p10354` all carry this marker and this trigger shape, and narrowing one
    of the four alone makes the group disagree about what the rule is.

    **The effect half lands, and it is the reroll plus the replay.**
    `c.reroll_attack(keep="new")` rewrites the number; `resolve.replay`
    re-runs the triggering power's body for that target when the new number
    hits, so it buys the damage and the riders it should. Without the
    second call the roll changed and nothing read it -- which is what the
    paragraph this replaces described and what `#1314` is about.

    **One roll, which is this card and not a limit of the facility.**
    *"You reroll one attack roll of the triggering power"*; the Level 20
    and 30 lines raise it to two and three, and `#1278`'s level bands are
    where that belongs rather than here. `p10354` rerolls every missed one
    through the same two calls.

    **It stays on `Miss`**, per the paragraph above: `PowerResolved` would
    make the trigger exact and this row has the narrower one, which is the
    group disagreement that paragraph declines to introduce alone. So the
    roll it rerolls is the one it is answering -- `c.reroll_attack` with no
    `ev=` reads `c.trigger` -- and the replay is handed that same result.

    #775, #1314."""
    rolled = c.reroll_attack(keep="new")
    landed = getattr(c.trigger, "result", None)
    if rolled and landed is not None and landed.hit and landed.target:
        from combat_engine.engine.resolve import replay

        replay(c.world, c.me, getattr(c.trigger, "power", ""),
               landed.target, landed)


@power("i2838x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2838x1(c: Cast) -> None:
    """"A nonminion enemy" is `c.is_minion`, off the stat block's own
    column. `c.save` follows the target, so the saving throw the card
    gives *you* names you."""

    def felled(ev: Dropped) -> None:
        if ev.source == c.me and ev.actor != c.me and not c.is_minion(on=ev.actor):
            c.save(on=c.me)

    c.watch(Dropped, felled, until=When.ENCOUNTER)


@power("i2838p1", level=10, cls=ITEM, usage=DAILY, action=REACTION,
       reach=Ranged(10), target=SELF, no_provoke=True,
       trigger="an ally you can see reduces a creature to 0 hit points",
       on=Trigger(Dropped, lambda w, me, ev: (
           getattr(ev, "source", None) is not None
           and getattr(ev, "source", None) != me),
           "an ally reduces a creature to 0 hit points", creature=True))
def i2838p1(c: Cast) -> None:
    ally = getattr(c.trigger, "source", None)
    if ally is None or ally not in c.allies() or not c.can_see(ally):
        return
    c.shift(1, who=ally)
    # **`on=` as well as `who=`, which is the whole of `#1404`.** `who=`
    # says who swings and `on=` says who is hit, and `on=` defaults to
    # `c.target` -- which on this `target=SELF` row is the **bearer**. So
    # a bare `c.basic(who=ally)` had the ally attacking the person whose
    # item it is.
    #
    # Adjacency is measured from the **ally**, not from the bearer: the
    # ally is the one swinging, and a foe beside the bearer may be out of
    # the ally's reach entirely. `content/CLAUDE.md` records that exact
    # distinction.
    beside = c.within(1, of=ally, side="enemy")
    if not beside:
        return
    c.basic(who=ally, on=c.choose(beside, f"{c.ref}: who the ally hits"))
