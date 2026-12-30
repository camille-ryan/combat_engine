"""Implement-slot magic items, heroic tier, fourth wave: levels 8 to 10.

Nothing here declares an implement. The ladder, the enhancement bonus, the
price, the critical rider and the base-item restriction are columns in
`game.db` and are laid on by `engine/equipment.py`; what is written here is
only the part that needs a body.

The judgements that run through the whole file are the ones the earlier
implement waves settled, and they are repeated because they decide most of
these rows:

* **"Using this implement" cannot be gated.** The damage context carries
  `target`, `power`, `opportunity`, `charge`, `dtype` and `crit`; the
  attack context adds `attacker`, `advantage`, `ranged`, `branch` and
  `hand`. Neither carries the item, so a rider phrased that way is armed
  always-on, on the ground that the carrier is holding the item for as
  long as the property is.
* **The class half of a line is not enforced.** "A primal implement
  power", "an invoker attack power" -- the item was dealt to whoever is
  holding it. Where the *keyword* is the gate rather than the class
  ("a primal **cold** power", "an **arcane** implement power") the
  keyword is read, because that one the power does print.
* **Where the spec prints a ref** -- `p1400`, `p435`, `p1530` -- the whole
  content of "as the wizard's X power" is `c.grant_attack(c.me, ref=...)`,
  which lends the row for the one swing. Every such block in this batch
  prints its ref, so none of them carries a marker.
* **A `Level 13:`/`Level 19:` line is paragon and out of scope.** Only the
  heroic number is written.

**This file has no recurring gap left, and the list that said it had two
was stale in both entries.** It named `c.kill()` and `c.darkvision()`:
`c.darkvision` has existed for long enough that `i3188x1` calls it, and
`c.kill(dead=True)` is the outright death `i3188p1` was marked for.
`c.reshape_area()` was on the same list and landed on #614 -- `i2467p1`
and `i683p1` both call it.
"Ongoing 5 fire **and** necrotic damage" is one number of two types and
not two numbers, and `c.ongoing(dtypes=)` is it.

`c.no_teleport()` was on that list and was never the gap: "cannot use
teleportation powers" is `c.forbid(keyword=Keyword.TELEPORTATION)`, and
what remains unsayable is only being another power's *target*.

Three gaps this file recorded in an earlier wave have since closed, and
the rows that named them are written:
`c.ignore_resistance(insubstantial=True)` pierces the quality,
`c.resistances()` reads what a creature shrugs off so a resistance can be
swapped for a vulnerability, and `AttackResult.critical` is writable --
`Hit` is announced inside `c.strike()`, before the body rolls damage, so
a row promoting a hit still maxes the dice.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.racial import vs_bloodied
from combat_engine.content.items.weapon import (
    by_this,
    cast_with,
    recoloured,
    through_this,
    with_this,
)
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    EVERY_DIE,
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
    CloseBlast,
    CloseBurst,
    Condition,
    DamageApplied,
    DamageRolled,
    DamageType,
    Dropped,
    Gear,
    Health,
    Hit,
    Initiative,
    Keyword,
    Melee,
    Mods,
    Moved,
    Position,
    PowerResolved,
    PowerUsed,
    Ranged,
    Relation,
    RelationSet,
    SavingThrow,
    Size,
    SkillCheck,
    Summon,
    SustainDue,
    Trigger,
    TurnEnd,
    TurnStart,
    Wall,
    When,
    World,
    ZoneEntered,
    about_me,
    both,
    by_keyword,
    by_me,
    by_melee,
    get,
    power,
    query,
    spread,
    targets_me,
    would_hit_me,
)
from combat_engine.engine.dsl import keywords_of
from combat_engine.engine.events import WeaponHeld
from combat_engine.engine.query import (
    is_,
    types_in,
)

ITEM = "item"

#: "Fire, cold, acid or lightning" -- the four an elemental ward names.
_ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
)

#: The same four as keywords, for reading them off a power.
_ELEMENT_WORDS = frozenset(
    {Keyword.ACID, Keyword.COLD, Keyword.FIRE, Keyword.LIGHTNING}
)

#: The seven a tome's wielder picks one of.
_TOME_TYPES = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.NECROTIC,
    DamageType.PSYCHIC,
    DamageType.THUNDER,
)

#: "Fire, force, lightning, necrotic or radiant" -- one printed list.
_ENERGIES = frozenset(
    {
        Keyword.FIRE,
        Keyword.FORCE,
        Keyword.LIGHTNING,
        Keyword.NECROTIC,
        Keyword.RADIANT,
    }
)


def _struck(c: Cast) -> int | None:
    """The creature the triggering attack was aimed at.

    A row triggered by **your own** hit is aimed at `ev.attacker` -- you --
    by the auto-targeter, so it can pick a different enemy than the one
    just hit. Every "use this power when you hit" row reads the event.
    """
    foe = getattr(c.trigger, "target", None)
    return foe if foe is not None else c.target


def _item_level(c: Cast) -> int:
    """The item's own level, which two rows deal damage equal to."""
    p = get(c.ref)
    return p.level if p is not None else 0


def _reach_of(ref: str | None) -> str:
    p = get(ref or "")
    return p.reach.kind if p is not None and p.reach is not None else ""


def _keywords_of(ref: str | None) -> frozenset[Keyword]:
    p = get(ref or "")
    return frozenset(p.keywords) if p is not None else frozenset()


def _my_side(world: World, me: int, who: int | None) -> bool:
    return who is not None and query.team(world, who) is query.team(world, me)


def _is_melee(ctx: dict[str, Any]) -> bool:
    return _reach_of(ctx.get("power")) == "melee"


def _of_type(*types: DamageType):  # noqa: ANN202
    def gate(ctx: dict[str, Any]) -> bool:
        return any(d in types for d in types_in(ctx))

    return gate


def _save_keywords(*words: Keyword):  # noqa: ANN202
    """Save gate: the row that laid the effect printed one of these.
    `durations.keywords_of` reads them back off the effect's label."""
    wanted = set(words)

    def gate(ctx: dict[str, Any]) -> bool:
        return bool(wanted & set(ctx.get("keywords", ())))

    return gate


def _from_row(ref: str):  # noqa: ANN202
    """Attack gate: this roll belongs to that one row.

    The attack context carries `power`, so "+1 to attack rolls with <that
    spell>" is a gate the engine can read outright -- the spec prints the
    ref in the block's own Power beside it.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("power") == ref

    return gate


# -- predicates --------------------------------------------------------------


def _my_kill(world: World, me: int, ev: Dropped) -> bool:
    return ev.source == me


def _my_small_kill(world: World, me: int, ev: Dropped) -> bool:
    """"You drop a Small or Medium enemy" -- the footprint is on
    `Position`, and a victim already off the board is taken on trust."""
    if ev.source != me:
        return False
    pos = world.get(ev.actor, Position)
    return pos is None or pos.size in (Size.SMALL, Size.MEDIUM)


def _hits_me_and_an_ally(world: World, me: int, ev: AttackDeclared) -> bool:
    """`AttackDeclared` names one target per announcement, but `among`
    rides on it as a plain attribute and names everyone the one use is
    aimed at -- which is how "you and at least one ally" is asked."""
    if _my_side(world, me, ev.attacker):
        return False
    among = tuple(getattr(ev, "among", ()) or ())
    return me in among and any(
        w != me and _my_side(world, me, w) for w in among
    )


def _my_curse(world: World, me: int, ev: RelationSet) -> bool:
    return ev.kind_ is Relation.CURSED_BY and ev.source == me


def _used_by_me(ref: str):  # noqa: ANN202
    def gate(world: World, me: int, ev: PowerUsed) -> bool:
        return ev.actor == me and ev.power == ref

    return gate


def _hit_with(ref: str):  # noqa: ANN202
    def gate(world: World, me: int, ev: Hit) -> bool:
        return ev.attacker == me and ev.power == ref

    return gate


def _my_melee_lightning(world: World, me: int, ev: AttackDeclared) -> bool:
    return (
        ev.attacker == me
        and Keyword.LIGHTNING in _keywords_of(ev.power)
        and by_melee(world, me, ev)
    )


def _advantaged_hit_by_me(world: World, me: int, ev: Hit) -> bool:
    """`AttackResult` rides on the event as a plain attribute, which is the
    only place the advantage of a spent one-shot survives."""
    result = getattr(ev, "result", None)
    return ev.attacker == me and bool(getattr(result, "advantage", False))


def _crit_near_me(world: World, me: int, ev: Hit) -> bool:
    """You, or an ally within 5 squares, scores a critical hit."""
    if not ev.critical or not _my_side(world, me, ev.attacker):
        return False
    return ev.attacker == me or query.distance_between(world, me, ev.attacker) <= 5


def _ally_hit_in_sight(world: World, me: int, ev: Hit) -> bool:
    return ev.attacker != me and _my_side(world, me, ev.attacker)


def _ally_failed_check(world: World, me: int, ev: SkillCheck) -> bool:
    return (
        ev.actor != me
        and not ev.success
        and _my_side(world, me, ev.actor)
        and query.distance_between(world, me, ev.actor) <= 5
    )


def _elemental_at_me(world: World, me: int, ev: AttackDeclared) -> bool:
    return ev.target == me and bool(_keywords_of(ev.power) & _ELEMENT_WORDS)


def _energy_damage_at_me(world: World, me: int, ev: DamageRolled) -> bool:
    """The damage context names the power in `detail`, which is what
    `resolve._damage` puts there, so the keyword list is reachable from a
    roll that has not been applied yet -- the window `c.halve` needs."""
    return ev.target == me and bool(_keywords_of(ev.detail) & _ENERGIES)


def _fear_hit_on_me(world: World, me: int, ev: Hit) -> bool:
    return ev.target == me and Keyword.FEAR in _keywords_of(ev.power)


HIT_BY_ME = Trigger(Hit, by_me, "you hit an enemy with this implement", creature=True)
HIT_IN_MELEE = Trigger(
    Hit, both(by_me, by_melee), "you hit an enemy in melee with this implement",
    creature=True,
)


def _pick(c: Cast, radius: int) -> int:
    """"You or an ally within N squares" -- the caster is in the pool."""
    pool = [c.me, *c.within(radius, side="ally")]
    chosen = c.choose(pool, "who gains it")
    return chosen if chosen is not None else c.me


def _first_hit_crits(c: Cast) -> None:
    """"If your first attack roll with the power hits, you score a
    critical hit."

    `AttackResult.critical` is writable and the `Hit` is announced from
    inside `c.strike()`, before the row being lent rolls its damage -- so
    promoting it here pays the crit riders and maxes the dice, which is
    what the printed sentence is. Only the first, which is what the
    latch is for.
    """
    done: list[int] = []

    def promote(ev: Hit) -> None:
        result = getattr(ev, "result", None)
        if ev.attacker != c.me or done or result is None:
            return
        done.append(1)
        c.crit_becomes(True, ev=ev)

    c.watch(Hit, promote, until=When.EOT)


def _beside(c: Cast, who: int) -> Any:
    """An unoccupied square next to a creature, for a teleport that lands
    there. `c.teleport(to=)` names the square outright."""
    pos = c.world.get(who, Position)
    if pos is None:
        return None
    for sq in c.seen(sorted(spread({pos.square}, 1)), rest=True):
        if c.world.grid.passable(sq) and sq != pos.square and not c.in_squares([sq]):
            return sq
    return None


# -- level 8 ----------------------------------------------------------------


@power(
    "i2975p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2975p1(c: Cast) -> None:
    """Written as a standing gate rather than a snapshot, so an enemy that
    walks up to the companion later is caught and one that walks away is
    not. A wielder with no companion on the board is a board limitation,
    not a creature the row should refuse, so the gate stands open then --
    the same reading `i1583p1` took."""

    def beside_it(ctx: dict[str, Any], foe: int) -> bool:
        mine = c.companion()
        return mine is None or c.adjacent_to(mine, foe)

    for foe in c.enemies():
        c.penalty(
            "attack",
            2,
            on=foe,
            until=When.ENCOUNTER,
            when=lambda ctx, f=foe: beside_it(ctx, f),
        )


@power(
    "i3020p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
)
def i3020p1(c: Cast) -> None:
    """The spec prints the ref, so the row resolves it outright."""
    if c.target is not None:
        c.grant_attack(c.me, on=c.target, ref="p1400")


@power(
    "i3022p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.IMPLEMENT],
)
def i3022p1(c: Cast) -> None:
    if c.target is not None:
        c.grant_attack(c.me, on=c.target, ref="p1341")


@power(
    "i3024p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.COLD, Keyword.IMPLEMENT],
)
def i3024p1(c: Cast) -> None:
    if c.target is not None:
        c.grant_attack(c.me, on=c.target, ref="p435")


@power(
    "i3028p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.FORCE, Keyword.IMPLEMENT],
    trigger="you are hit by an attack",
    on=Trigger(AttackRolled, would_hit_me, "you are hit by an attack"),
)
def i3028p1(c: Cast) -> None:
    """The lent row is itself an interrupt, so the triggering event has to
    reach it -- `c.grant_attack` passes `c.trigger` through, and the
    trigger declared here is the one `p1235` declares."""
    c.grant_attack(c.me, on=c.me, ref="p1235")


@power(
    "i3166p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def i3166p1(c: Cast) -> None:
    """Bright light out to 4 squares, until extinguished or let go of.

    **"Bright light in a radius is the lamp case: no combat consequence of
    its own" was the reason and it stopped being true** -- bright light
    removes the concealment a dark square confers, which is a real
    consequence on any board that has one. #686.

    "Until you extinguish it as a minor action" is `c.endable`.

    **"Or until you are no longer holding it" is written now, and the old
    note named the wrong event.** `Dropped` is indeed a creature falling
    over; the moment wanted is `WeaponHeld`, which says that what is in a
    hand changed and carries `drawn=False` for putting away. This item sits
    in the implement slot, and an implement is a `Weapon` in `Gear` with
    `group == "implement"`, so `Gear.implement` is the thing in hand.

    The ref is **snapshotted at arming**, not read inside the handler: by
    the time the stow is announced `Gear.implement` already answers
    something else, or nothing.

    Two soft edges, stated rather than papered over. Nothing records that
    *this* item is the implement being held -- only that it occupies the
    implement slot -- so a character carrying two implements would have
    either of them end the light. And the holder the audit board deals has
    no implement in `Gear` at all, so the watch is not armed there: the
    light is what that board exercises, and the letting-go was measured by
    hand through `c.stow` instead.
    """
    held = c.light(4, on=c.me, until=When.ENCOUNTER)
    if held is None:
        return
    c.endable(held, ActionType.MINOR)
    gear = c.world.get(c.me, Gear)
    arm = gear.implement if gear is not None else None
    if arm is None:
        return
    mine, ref, light = c.me, arm.ref, held

    def let_go(ev: WeaponHeld) -> None:
        if ev.actor == mine and ev.ref == ref and not ev.drawn:
            c.end_effect(light, why="no longer held")

    c.watch(WeaponHeld, let_go, until=When.ENCOUNTER, on=c.me, label=c.ref)


@power(
    "i3166p2",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=Ranged(5),
    no_provoke=True,
    target=ONE_ALLY,
    trigger="an ally within 5 squares of you fails a skill check",
    on=Trigger(SkillCheck, _ally_failed_check, "a nearby ally fails a check"),
)
def i3166p2(c: Cast) -> None:
    """"While the candle is lit" is not asked: the light has no state the
    engine keeps, and the encounter usage is the once-a-fight the candle's
    own extinguishing enforced."""
    c.boost_check(2 + c.enhancement)


@power(
    "i3172p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a melee attack using this ki focus",
    on=HIT_IN_MELEE,
)
def i3172p1(c: Cast) -> None:
    """"Each of your enemies adjacent to it" is read after the push, which
    is what "at the end of the push" says."""
    foe = _struck(c)
    if foe is None:
        return
    c.push(c.enhancement, on=foe)
    c.prone(on=foe)
    for other in c.within(1, of=foe, side="enemy"):
        if other != foe:
            c.prone(on=other)


@power(
    "i3180x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3180x1(c: Cast) -> None:
    """A reroll of the whole damage roll, bought with a death saving throw
    failure. **Both halves, and paying for the second one is what moved the
    first one to another verb.**

    The marker said `c.death_save_failure()` and that the count "has no
    counter anywhere". The counter has always been there:
    `components.Health.failures`, incremented in `turns._death_saves`,
    cleared by `extended_rest` and by `resolve._revive`. `f2568` already
    reads it for the same printed phrase and its note is the precedent --
    *"'since your last rest' is `Health.failures`"*. So the gap was never a
    counter; it was that **a standing hold cannot tell whether the reroll
    happened**, and the price is owed only if it did.

    `c.reroll_ones(below=ANY_FACE, pick=EVERY_DIE)` was the old body, and it
    is a hold read inside `_roll_damage_dice` while the dice are in hand.
    Nothing announces that it fired -- `_rolled_pick` emits no event, where
    `_announce_reroll` covers only the three d20 rerolls -- so the body had
    no moment at which to charge for it. `c.reroll_faces` is the reactive
    sibling of the same operation and **returns how many dice it moved**,
    which is exactly the observation the price needs: 0 dice, no failure.
    Its own docstring names this case -- *"right for a no-action daily spent
    because you disliked the number, which is a decision nobody can make
    before seeing it"* -- and the card opens with "don't like the result".
    `i1761p1` and `i1756p1` are the written precedents for reading the live
    `Roll` off `DamageRolled`; `i3280p1` is the precedent for doing it from
    a `c.watch` rather than a declared trigger, which is what a Property
    has to do.

    `c.reroll_damage` was never the verb either: it rolls the whole
    expression twice and keeps the higher, where this card makes you keep
    the new result whatever it is.

    **The third clause needs no code, and saying why is the point.** "If
    this is your third failure since your last rest, the failure does not
    cause you to die until you are dying" -- the failure is written into the
    field directly rather than through the engine's death path, which is
    where the exemption comes from: `turns._death_saves` is the only place
    that reads `failures >= 3` and kills, and it runs only on a creature
    already DYING. So three failures never kill a creature that is on its
    feet, which is the exemption, and they do count once it is dying, which
    is the rest of the sentence. "You cannot use this property again until
    you have fewer than three failures" is the `>= 3` gate.

    Two honest limits, both wider than print and both named rather than
    left. **The count is per board, not per rest**: a `World` lives one
    fight, nothing carries `failures` onto a sheet between them, and
    `f2568`'s note records the same reading. And **"for an attack with this
    rod" is not gated**, which is this file's standing convention -- the
    damage context carries no item. It costs less here than it reads,
    because a roll with no dice behind it returns 0 from `c.reroll_faces`
    and is charged nothing, so an ongoing tick or a flat payout cannot spend
    a failure.

    `c.may` because "you can" is a printed choice and the new result may be
    worse; `default=True` so a headless board takes it, which is what
    `world.decide` does with no decider installed."""
    me = c.me

    def disliked(ev: DamageRolled) -> None:
        if not by_this("i3180x1")(c.world, c.me, ev):
            return
        if ev.source != me:
            return
        roll = getattr(ev, "roll", None)
        if roll is None or not roll.dice:
            return
        # **Read the counter to gate, charge it only once the dice moved.**
        # Three failures is this card's own "you cannot use it again", and
        # the order matters: the price must not be paid for an offer the
        # player declines or for a reroll that moved nothing.
        health = c.world.get(me, Health)
        if health is None or health.failures >= 3:
            return
        if not c.may("reroll the damage, and count a failed death save"):
            return
        if not c.reroll_faces(ev=ev, pick=EVERY_DIE):
            return
        # **`c.death_save_failure`, not a write to `Health.failures`.** The
        # marker asked for a `Cast` door and it exists now: this counter is
        # the one field a reader kills on, so a row raising it by hand
        # would be a fourth writer of a kill condition with nothing naming
        # the ceiling. Reading it above is fine and has precedent; writing
        # it is what wanted the door. #1222.
        c.death_save_failure(on=me)

    c.watch(DamageRolled, disliked, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "i3191x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3191x1(c: Cast) -> None:
    """`c.ignore_resistance(insubstantial=True)` is the piercing half and
    `amount=0` is the rest of it: the card pierces the quality and no
    resistance. The chosen keyword is read off the damage context's
    `dtype` and the arcane half off the row that rolled."""
    pick = c.choose(list(_TOME_TYPES), "which damage type")
    chosen = pick if pick is not None else DamageType.FIRE

    def gate(ctx: dict[str, Any]) -> bool:
        return chosen in types_in(ctx) and Keyword.ARCANE in _keywords_of(
            ctx.get("power")
        )

    c.ignore_resistance(
        0, on=c.me, until=When.ENCOUNTER, when=with_this(c, gate), insubstantial=True
    )


@power(
    "i3196p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Wall(5, 10),
    no_provoke=True,
    target=NO_TARGET,
    keywords=[Keyword.ZONE, Keyword.VARIES],
)
def i3196p1(c: Cast) -> None:
    """`c.wall(solid=False)` is a zone in the shape of a wall, which is
    what the printed "a zone in a wall 5" is. Heavy obscurement is
    `blocks_sight`; light obscurement is concealment held on whoever
    stands inside, which is `c.grants_in` with the key `c.conceal` uses
    and `side="any"` because the card shelters everybody. The frost wall
    bites and slows together, so it is written as its own pair of
    watchers rather than as `c.burns` -- once per turn, like `c.burns`,
    and on entering or at the start of a turn, which is the approximation
    every zone in this file makes for "ends its turn there"."""
    pick = c.choose(["flame", "frost", "darkness", "venom"], "which wall")
    pick = pick or "flame"
    zone = c.wall(
        5, solid=False, blocks_sight=pick == "darkness", until=When.EONT
    )
    if not zone:
        return
    if pick == "flame":
        c.burns(zone, 5, DamageType.FIRE)
    elif pick == "venom":
        c.burns(zone, 2, DamageType.POISON)
        c.grants_in(zone, "concealment", 2, side="any", kind="concealment")
    elif pick == "frost":
        bitten: dict[int, int] = {}

        def nip(who: int) -> None:
            if bitten.get(who) == c.world.round:
                return
            bitten[who] = c.world.round
            c.flat(2, dtype=DamageType.COLD, on=who)
            c.slowed(on=who, until=When.SAVE_ENDS)

        def entered(ev: ZoneEntered) -> None:
            if ev.zone == zone:
                nip(ev.actor)

        def began(ev: TurnStart) -> None:
            if not ev.ghost and ev.actor in c.world.zones.occupants(zone):
                nip(ev.actor)

        c.watch(ZoneEntered, entered, until=When.EONT)
        c.watch(TurnStart, began, until=When.EONT)


@power(
    "i3201x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3201x1(c: Cast) -> None:
    """The window is armed by the lightning attack and expires at the start
    of your next turn, so the inner watch carries the duration and the
    outer one only opens it."""

    def charged(ev: AttackDeclared) -> None:
        if not by_this("i3201x1")(c.world, c.me, ev):
            return
        if ev.attacker != c.me or Keyword.LIGHTNING not in _keywords_of(ev.power):
            return

        def sting(hit: Hit) -> None:
            if hit.target != c.me or hit.attacker == c.me:
                return
            if c.adjacent(hit.attacker):
                c.flat(
                    2 + c.enhancement,
                    dtype=DamageType.LIGHTNING,
                    on=hit.attacker,
                )

        c.watch(Hit, sting, until=When.SONT)

    c.watch(AttackDeclared, charged, until=When.ENCOUNTER)


@power(
    "i3201p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.LIGHTNING],
    trigger="you hit a target with a lightning attack using this wand",
    on=Trigger(
        Hit, through_this("i3201p1", Keyword.LIGHTNING),
        "you hit with a lightning power using this wand", creature=True),
)
def i3201p1(c: Cast) -> None:
    """"Each creature adjacent to the target" is everybody, not only your
    enemies. Paragon numbers are out of scope."""
    foe = _struck(c)
    if foe is None:
        return
    for other in c.within(1, of=foe):
        if other != foe:
            c.flat(10, dtype=DamageType.LIGHTNING, on=other)


@power(
    "i3201p2",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=Melee(1),
    target=NO_TARGET,
    keywords=[Keyword.LIGHTNING],
    out_of_combat=True,
)
def i3201p2(c: Cast) -> None:
    """A trap laid on an unattended object for whoever touches it within
    five minutes. Nothing in a fight touches scenery, and the duration is
    longer than any encounter."""


@power(
    "i3461x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3461x1(c: Cast) -> None:
    """`AttackRolled` carries the die itself, which is the only place a
    natural 1 can be read. "Cold and lightning damage" is one number that
    is both, so the wielder's own cold resistance alone does not stop
    it."""

    def fumble(ev: AttackRolled) -> None:
        if ev.attacker == c.me and ev.natural == 1:
            c.flat(
                _item_level(c),
                dtypes=(DamageType.COLD, DamageType.LIGHTNING),
                on=c.me,
            )

    c.watch(AttackRolled, fumble, until=When.ENCOUNTER)


@power(
    "i3461p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3461p1(c: Cast) -> None:
    """"Extra damage" with no type word in front of it is an untyped
    *bonus*, so the modifier carries no `kind` -- which is a different
    thing from its damage type. "Cold and lightning" is one die of two
    types, written as a sequence, and a creature shrugs it off only if
    it resists both."""
    c.bonus("damage", 0, dice="1d6", on=c.me, until=When.EONT, when=_is_melee,
            dtype=(DamageType.COLD, DamageType.LIGHTNING))


@power(
    "i668p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.COLD],
    trigger="you reduce a target to 0 hit points with this holy symbol",
    on=Trigger(
        Dropped, through_this("i668p1"),
        "you drop an enemy with this holy symbol", creature=True),
)
def i668p1(c: Cast) -> None:
    """The creature that fell is measured from while its square is still
    on the board; if it has already been cleared away, the second creature
    is picked from around the caster instead."""
    victim = getattr(c.trigger, "actor", None)
    near = [
        e
        for e in (c.within(5, of=victim, side="enemy") if victim else [])
        if e != victim
    ]
    foe = c.whom(near or c.within(5, side="enemy"), "who is hurt and held", to="harm",
                 hp=c.cha_mod)
    if foe is None:
        return
    c.flat(c.cha_mod, dtype=DamageType.COLD, on=foe)
    c.immobilized(on=foe, until=When.SAVE_ENDS)


@power(
    "i738p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an implement attack using this symbol",
    on=Trigger(
        Hit, through_this("i738p1", Keyword.IMPLEMENT),
        "you hit with an implement power using this holy symbol", creature=True),
)
def i738p1(c: Cast) -> None:
    foe = _struck(c)
    pool = c.within(5, of=foe, side="ally") if foe is not None else c.allies()
    mate = next((m for m in pool if m != c.me), None)
    if mate is not None:
        c.shift(c.enhancement, who=mate)


@power(
    "i929p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with an attack using this holy symbol",
    on=Trigger(Hit, through_this("i929p1"), "you hit with this holy symbol", creature=True),
)
def i929p1(c: Cast) -> None:
    """"Move his place in the initiative order to directly after your own"
    is `c.initiative`, which is the only thing that moves a creature in the
    order once the d20s are down: `Initiative.rolled` is the sort key, so
    one below mine puts him in the next slot."""
    mate = c.whom(c.within(10, side="ally"), "who goes next", to="aid")
    if mate is None:
        return
    mine = c.world.get(c.me, Initiative)
    his = c.world.get(mate, Initiative)
    if mine is None or his is None:
        return
    c.initiative(mine.rolled - 1 - his.rolled, on=mate)


@power(
    "i967p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a melee attack using this ki focus",
    on=HIT_IN_MELEE,
)
def i967p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is None:
        return
    c.push(c.enhancement, on=foe)
    c.prone(on=foe)
    c.shift(c.enhancement)


# -- level 9 ----------------------------------------------------------------


@power(
    "i1280x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i1280x1(c: Cast) -> None:
    """Two skill-check bonuses and nothing else."""


@power(
    "i1280p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
    trigger="you hit an enemy with a primal implement power using this totem",
    on=Trigger(
        Hit, through_this("i1280p1", Keyword.PRIMAL, Keyword.IMPLEMENT),
        "you hit with a primal implement power using this totem", creature=True),
)
def i1280p1(c: Cast) -> None:
    c.teleport(c.enhancement)


@power(
    "i1350p1",
    level=9,
    cls=ITEM,
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.LIGHTNING],
    trigger="you make a melee attack using this ki focus",
    on=Trigger(AttackDeclared, both(by_me, by_melee), "you attack in melee"),
)
def i1350p1(c: Cast) -> None:
    c.deals(DamageType.LIGHTNING, until=When.EOT, on=c.me, implement=True)


@power(
    "i1350p2",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.LIGHTNING, Keyword.TELEPORTATION],
    trigger="you make a melee attack that deals lightning damage",
    on=Trigger(
        AttackDeclared, _my_melee_lightning, "you attack in melee with lightning"
    ),
)
def i1350p2(c: Cast) -> None:
    """"An unoccupied square adjacent to that enemy" is named outright --
    `c.teleport(to=)` takes the square, so the destination is not left to
    the decider, which would happily have put the caster out of reach of
    the creature it is about to hit.

    And when there is no such square the whole Effect fails. The swing used
    to be made outside the guard, so a ring of occupied squares meant no
    teleport and a melee basic attack landing from wherever the caster
    already stood -- up to five squares off, since that is how far the enemy
    was allowed to be from the triggering attack's target."""
    victim = getattr(c.trigger, "target", None)
    pool = (
        [e for e in c.within(5, of=victim, side="enemy") if e != victim]
        if victim is not None
        else c.enemies()
    )
    foe = c.whom([e for e in pool if _beside(c, e) is not None], "who to appear beside",
                 to="swing")
    if foe is None:
        return
    square = _beside(c, foe)
    if square is None:
        return
    c.teleport(0, to=square)
    c.deals(DamageType.LIGHTNING, until=When.EOT, on=c.me, implement=True)
    c.basic(on=foe)


@power(
    "i1516x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1516x1(c: Cast) -> None:
    """A reroll of a low save, when one of your own arcane powers is what
    put the bonus on it.

    **The old note's two halves were right and wrong in that order.** The
    hook half was already true and is now used: `SavingThrow` is announced
    before it is acted on, `c.reroll_save(ev=)` writes the new result back
    into it, and `i3280p1` and `m5878a0` both drive one from a `c.watch`
    rather than a declared trigger -- which is what a Property has to do.
    `keep="best"` is "use either result" exactly.

    The gate half said the save cannot say which row put the bonus there.
    **It cannot, and it does not have to.** There is no `SavingThrow.power`
    -- the event carries `granted_via`, which is who granted the *throw*,
    a different question. What answers this one is the modifier itself:
    `c.bonus` defaults `Mod.label` to the laying row's ref, so a save bonus
    on the saver names the row that laid it. Pair that with a `PowerUsed`
    watch recording the arcane refs **this** creature used, and the printed
    sentence is read off the two together rather than guessed. Measured
    over the whole registry: 188 rows lay a `"save"` bonus, 6 of them carry
    `Keyword.ARCANE`, and all 6 pass no `label=` -- so the match is the bare
    ref. Two of the six land on an ally and four on the user, which is
    "yourself or an ally".

    Without the `PowerUsed` half the label alone would also catch an ally's
    own arcane save bonus, since `Mod` records no owner. With it the row
    fires only for a power this holder used, which is what the card says.

    "Lower than this wand's enhancement bonus" is `ev.natural <
    c.enhancement`, read off the item rather than written down. It is a
    narrow window at +2 and that is the printed window; the paragon and
    epic pluses are out of scope and raise it by themselves.

    One honest limit, stated rather than left for the next reader. A save
    modifier may carry a `when=` gate, and the save context it would be
    asked with is built inside `Effects.roll_saves` and is not on the
    event -- so this asks whether the modifier **exists**, not whether it
    applied to this particular throw. One of the six, `p5858`, is gated
    that way. Reconstructing the context from the event would be a second,
    partial copy of the engine's own, which is the shape that drifts.

    No `c.may`: `keep="best"` can only improve the throw, so there is
    nothing a player could want to decline."""
    me = c.me
    arcane: set[str] = set()

    def used(ev: PowerUsed) -> None:
        # **"Through this wand", which `PowerUsed` can answer.** It carries
        # `power`, so `c.through_implement(ev=)` reads the implement off
        # the event -- `#1646`. Before that the row collected every arcane
        # power this holder used, so a save bonus laid by a power cast
        # through a *staff* was rerolled off the wand: print's case for a
        # wizard carrying one implement and wider for one carrying two.
        if (ev.actor == me and Keyword.ARCANE in _keywords_of(ev.power)
                and c.through_implement("i1516", ev=ev)):
            arcane.add(ev.power)

    def granted(who: int) -> bool:
        mods = c.world.get(who, Mods)
        return mods is not None and any(
            m.what == "save" and m.label in arcane for m in mods.items
        )

    def low(ev: SavingThrow) -> None:
        if not _my_side(c.world, me, ev.actor) or ev.natural >= c.enhancement:
            return
        if granted(ev.actor):
            c.reroll_save(ev=ev, keep="best")

    c.watch(PowerUsed, used, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(SavingThrow, low, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} save")


@power(
    "i1516p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
)
def i1516p1(c: Cast) -> None:
    """The spec prints the ref, so the row resolves it outright."""
    if c.target is not None:
        c.grant_attack(c.me, on=c.target, ref="p4138")


@power(
    "i1733p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you place your curse on a target",
    on=Trigger(RelationSet, _my_curse, "you curse a creature"),
)
def i1733p1(c: Cast) -> None:
    """The ongoing tick announces itself as ordinary damage whose `detail`
    is the effect's own description, which is where "ongoing" can be read;
    there is no separate event for a burn coming off. Paragon numbers are
    out of scope."""
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    c.ongoing(3, on=foe)
    mate = _pick(c, 5)

    def bleed(ev: DamageApplied) -> None:
        if ev.target == foe and ev.source == c.me and "ongoing" in ev.detail:
            c.heal(ev.amount, on=mate)

    c.watch(DamageApplied, bleed, until=When.ENCOUNTER)


@power(
    "i1894x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1894x1(c: Cast) -> None:
    """The damage context carries the victim, so the two conditions are a
    gate the engine can read. Paragon numbers are out of scope."""

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        if foe is None:
            return False
        return c.is_(Condition.PRONE, on=foe) or c.is_(
            Condition.IMMOBILIZED, on=foe
        )

    c.bonus("damage", 2, kind="item", on=c.me, until=When.ENCOUNTER, when=gate)


@power(
    "i1894p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a melee attack using this ki focus",
    on=HIT_IN_MELEE,
)
def i1894p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.immobilized(on=foe, until=When.SAVE_ENDS)


@power(
    "i1953x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1953x1(c: Cast) -> None:
    """`c.points` asks the power-point half as a gate on the damage
    context, and `c.ignore_resistance(insubstantial=True)` is the
    piercing half -- `amount=0` because the card pierces the quality and
    no resistance."""
    c.ignore_resistance(
        0,
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: c.points() >= 1),
        insubstantial=True,
    )


@power(
    "i1953p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an insubstantial enemy with an attack using this orb",
    on=Trigger(
        Hit,
        both(through_this("i1953p1"),
             lambda w, me, ev: is_(w, ev.target, Condition.INSUBSTANTIAL)),
        "you hit with this orb", creature=True),
    keywords=[Keyword.AUGMENTABLE],
)
def i1953p1(c: Cast) -> None:
    """Two halves: the quality standing now is taken off, and `c.immune`
    keeps it off for the printed duration -- which is also what makes the
    augment mean something, since a bare removal has no duration to
    lengthen."""
    foe = _struck(c)
    if foe is None:
        return
    c.cure(Condition.INSUBSTANTIAL, on=foe)
    held = When.SAVE_ENDS if c.spend_points(1) else When.SONT
    c.immune(Condition.INSUBSTANTIAL, on=foe, until=held)


@power(
    "i1977p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1977p1(c: Cast) -> None:
    """**"Your attacks" is narrowed now, and both halves changed to do it.**

    The old row stripped each enemy's resistance with a negative
    `c.resist(on=foe)` and laid an ungated `c.vulnerable`, which is a
    different sentence: it took the resistance away from everybody, so an
    ally swinging in the same round got the swap too. The note blamed the
    damage context for carrying no attacker, which has not been true since
    #302.

    `c.ignore_resistance` is the printed sentence -- its own docstring names
    `c.resist(-n, on=foe)` as the other one -- and it is a property of the
    *attacker*, so it needs no gate at all. The vulnerability has to stay on
    the target, since that is who carries a save-ends-style hold, so it is
    scoped on `source`: a gated `c.vulnerable` is kept as a triple and read
    in `resolve.deal_damage` beside immunity and resistance.

    `c.resistances` is still what says *which* types to lay it on -- the
    card only pays where there was resistance to reverse. Paragon numbers
    are out of scope.
    """
    me = c.me

    def mine(ctx: dict[str, Any]) -> bool:
        return ctx.get("source") == me

    c.ignore_resistance(on=me, until=When.EONT)
    for foe in c.enemies():
        for dtype, amount in c.resistances(on=foe).items():
            if amount > 0:
                c.vulnerable(5, dtype, on=foe, until=When.EONT, when=mine)


@power(
    "i2015p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ILLUSION],
)
def i2015p1(c: Cast) -> None:
    """Unseen by whoever is more than 5 squares off, re-asked as they move.

    **Re-aimed off `c.invisible(when=)`, which was never the shape.** The
    old note here said the clause needed a gate re-asked at every look. It
    does not, and `m1653a3` (`monsters/level_02/lurkers_sa.py`) is the
    worked case: `c.invisible(to=)` holds a `HIDDEN_FROM` relation *per
    watcher*, so this is one relation laid when a creature is far enough
    off and taken away when it is not. The per-watcher `held` is kept for
    that reason -- ending the whole label would un-hide the caster from
    everybody still at range.

    **`Moved` and not `MoveEnd`, which is where this differs from the
    obvious reading.** `MoveEnd` is the event a row answering "an adjacent
    enemy shifts" wants, but `movement.forced` emits none -- it steps the
    victim and announces `ForcedMove` and `Moved`, and never reaches the
    `MoveEnd` that `walk`, `shift` and `teleport` each emit. So a shove
    into range would have left the caster hidden from a creature standing
    next to it. `Moved` fires once per square for every kind of going, so
    the recheck costs more and is asked of every move there is.

    The asymmetry is the other half: when the caster moves, every enemy's
    distance changed; when anybody else does, only that one's did -- and it
    is rechecked only if it is an enemy, since the relation is laid against
    enemies alone."""
    me, ref = c.me, c.ref
    held: dict[int, Any] = {}

    def recheck(who: int) -> None:
        if c.distance(who) > 5:
            if who not in held:
                eff = c.invisible(to=who, on=me, until=When.EONT)
                if eff is not None:
                    held[who] = eff
            return
        eff = held.pop(who, None)
        if eff is not None:
            c.end_effect(eff, on=me)

    def stepped(ev: Moved) -> None:
        foes = c.enemies()
        if ev.actor == me:
            for foe in foes:
                recheck(foe)
        elif ev.actor in foes:
            recheck(ev.actor)

    for foe in c.enemies():
        recheck(foe)
    c.watch(Moved, stepped, until=When.EONT, on=me, label=ref)


@power(
    "i2294x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2294x1(c: Cast) -> None:
    """Rerolls a 1 on the dice `cf:warlock-f4` pays out.

    **The old note was true of the die string and false of the roll**, and
    that is the whole correction. `strikers.extra_damage` closes over
    `"1d6"` and asks `c.dice_for` for it, so the *expression* does live
    inside the class feature -- but the payout itself goes through
    `strikers.pay_extra`, which calls `c.damage` on `cf:warlock-f4`'s own
    `Cast`. `Cast._reroll_floor` is read from there, with the dice in hand,
    and it looks up `reroll_damage_below@<the rolling row's ref>`. So
    `ref=` reaches it.

    `c.reroll_ones`' own docstring names this exact narrowing -- *"`keyword`
    and `ref` narrow it to what the card names -- the curse damage"* -- and
    `f2760` is the written precedent for the identical printed sentence:
    one line, `ref=` the curse. `f3749` is the same shape one striker over.

    Default `below=2` is "all 1s" and nothing more, which is what the
    heroic line prints. The `Level 19 or 24:` and `Level 29:` lines raise
    the threshold and are out of the heroic band, so they are not written
    and not marked -- this file's standing rule.

    **There is no once-a-round latch owed here.** The curse pays once a
    round, and that limit is `cf:warlock-f4`'s: `pay_extra` holds it with
    `c.latched`. This property does not pay anything, it changes how a
    payout is rolled, so it inherits the limit rather than needing one."""
    c.reroll_ones(ref="cf:warlock-f4", on=c.me, until=When.ENCOUNTER)


@power(
    "i2303x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2303x1(c: Cast) -> None:
    """"Since the end of your last turn" is a set emptied by your own turn
    ending, and the attack context carries the victim, so the gate reads
    the set directly. Paragon numbers are out of scope."""
    hitters: set[int] = set()

    def struck(ev: Hit) -> None:
        if ev.target == c.me and ev.attacker != c.me:
            hitters.add(ev.attacker)

    def forget(ev: TurnEnd) -> None:
        if ev.actor == c.me:
            hitters.clear()

    c.watch(Hit, struck, until=When.ENCOUNTER)
    c.watch(TurnEnd, forget, until=When.ENCOUNTER)
    c.bonus(
        "attack",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: ctx.get("target") in hitters),
    )


@power(
    "i2303p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a target that has attacked you since your last turn",
    on=HIT_BY_ME,
)
def i2303p1(c: Cast) -> None:
    """The gate is written, and the old note's premise was false.

    It read "nothing asks the world who has attacked whom since when", and
    **the bus log has kept it all along**: every event of the fight with a
    monotonic `seq`, and `TurnEnd` carrying the actor, so "since the end of
    your last turn" is a boundary rather than a history somebody has to
    remember. `query.attacked_since` is that read and `#757` is where the
    other row with the same premise is written.

    `c.attacked_me_since` and not the property beside this one, which keeps
    its own set of recent attackers in a closure -- correct for itself and
    unreadable from here, which is what the note was right about.

    `AttackDeclared`, so a **miss** counts: the card says "a target that
    has attacked you", and whether the swing landed is not part of it."""
    foe = _struck(c)
    if foe is not None and c.attacked_me_since(foe):
        c.stunned(on=foe, until=When.EONT)


@power(
    "i2317x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2317x1(c: Cast) -> None:
    """`DamageApplied.resisted` is what the target's resistance took off
    before any of the blow reached hit points, which is the printed
    trigger exactly. The payout is a negative `c.resist`, clamped to what
    is standing so the rod cannot drive a resistance below zero, and the
    class is read off `detail` -- the ref of the row that rolled it."""
    me, plus = c.me, c.enhancement

    def blunted(ev: DamageApplied) -> None:
        if ev.resisted <= 0 or not through_this("i2317x1")(c.world, me, ev):
            return
        p = get(ev.detail)
        if p is None or p.cls != "invoker":
            return
        for kind in ev.types():
            standing = c.resistances(on=ev.target).get(kind, 0)
            if standing > 0:
                c.resist(-min(plus, standing), kind, on=ev.target, until=When.EONT)

    c.watch(DamageApplied, blunted, until=When.ENCOUNTER)


@power(
    "i2317p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2317p1(c: Cast) -> None:
    """"The next power you use" is `once=True`: the bonus is spent by
    whichever attack roll comes first.

    **Both printed narrowings are written now and the row had neither.**
    `#1600`: the card is *"a +2 power bonus to attack rolls with the
    next **c127 attack power** you use **through this rod**"*, and the
    bonus was laid for the next attack of any kind made with anything in
    hand.

    `c127` is a **class ref**, and `game.db`'s `class` table resolves
    it: Controller, Player's Handbook 2, divine power source, *"Rods,
    staffs"* -- the invoker. Content carries the slug rather than the
    ref, which is `#339`'s gap, and `i2317x1` on this same rod already
    reads `p.cls != "invoker"` -- so the two blocks of one item now
    agree about which class the card means.

    `once=True` is unchanged: a bonus narrowed to one class through one
    implement is still spent by the first blow that matches it."""
    from combat_engine.content.items.implement_b import _through_this

    def invoker_power(ctx: dict[str, Any]) -> bool:
        row = get(str(ctx.get("power") or ""))
        return row is not None and row.cls == "invoker"

    c.bonus(
        "attack", 2, kind="power", on=c.me, until=When.ENCOUNTER,
        once=True,
        when=_through_this("i2317", invoker_power),
    )


@power(
    "i2604x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2604x1(c: Cast) -> None:
    """The damage context carries `dtype`, so the four energies are a gate
    the engine can read. Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _of_type(*_ELEMENTS)),
    )


@power(
    "i2604p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=INTERRUPT,
    reach=CloseBurst(2),
    target=SELF,
    trigger="you are attacked by a fire, cold, acid or lightning power",
    on=Trigger(AttackDeclared, _elemental_at_me, "an energy attack targets you"),
)
def i2604p1(c: Cast) -> None:
    """Paragon radii and numbers are out of scope; this is the heroic 2
    squares and resist 10."""
    kind = c.choose(list(_ELEMENTS), "which energy") or DamageType.FIRE
    c.resist(10, kind, on=c.me, until=When.EONT)
    for mate in c.within(2, side="team"):
        c.resist(10, kind, on=mate, until=When.EONT)


@power(
    "i2615x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i2615x1(c: Cast) -> None:
    """Overland speed, and the printed line says outright that it does not
    affect speed in combat."""


@power(
    "i2615p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=CloseBurst(1),
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
    trigger="you take damage from an attack",
    on=Trigger(DamageApplied, targets_me, "you take damage"),
)
def i2615p1(c: Cast) -> None:
    c.teleport(c.enhancement)
    for mate in c.within(1, side="team"):
        c.teleport(c.enhancement, who=mate)


@power(
    "i2763x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2763x1(c: Cast) -> None:
    """The save context carries the keywords of the row that laid the
    effect, so "against fear effects" is one gate. Counted once, when the
    trait arms, like the other allies-within-N properties here."""
    gate = _save_keywords(Keyword.FEAR)
    for who in [c.me, *c.within(5, side="ally")]:
        c.bonus(
            "save", c.enhancement, kind="item", on=who,
            until=When.ENCOUNTER, when=gate,
        )


@power(
    "i2763p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy hits you with a power that has the fear keyword",
    on=Trigger(Hit, _fear_hit_on_me, "a fear power hits you"),
)
def i2763p1(c: Cast) -> None:
    """"An immediate saving throw against the effect" is `c.save`, which
    rolls against one standing save-ends hold."""
    c.save(on=c.me)


@power(
    "i2774x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2774x1(c: Cast) -> None:
    """"Or 1d10 while you're bloodied" is one die or the other, not a
    second bonus, so it is chosen at the moment the blow lands. Paragon
    numbers are out of scope."""

    def burn(ev: Hit) -> None:
        if not by_this("i2774x1")(c.world, c.me, ev):
            return
        if ev.attacker != c.me or Keyword.DIVINE not in _keywords_of(ev.power):
            return
        if not c.marked(on=ev.target):
            return
        dice = "1d10" if c.bloodied(on=c.me) else "1d6"
        c.damage(dice, dtype=DamageType.FIRE, on=ev.target, hit=ev)

    c.watch(Hit, burn, until=When.ENCOUNTER)


@power(
    "i2783p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.RADIANT],
    trigger="you hit with a radiant attack delivered by this holy symbol",
    on=Trigger(
        Hit, both(by_me, by_keyword(Keyword.RADIANT)), "you hit with radiant"
    ),
)
def i2783p1(c: Cast) -> None:
    """"When it uses a standard action to attack" is readable: the declared
    attack names its power, and the power's own header says what action it
    costs. Paragon numbers are out of scope."""
    foe = _struck(c)
    if foe is None:
        return

    def punish(ev: AttackDeclared) -> None:
        if ev.attacker != foe:
            return
        p = get(ev.power)
        if p is not None and p.action is ActionType.STANDARD:
            c.flat(5, dtype=DamageType.RADIANT, on=foe)

    c.watch(AttackDeclared, punish, until=When.SAVE_ENDS, on=foe)


@power(
    "i2802p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy targets you and at least one ally with an attack",
    on=Trigger(
        AttackDeclared,
        _hits_me_and_an_ally,
        "an enemy targets you and at least one ally",
    ),
)
def i2802p1(c: Cast) -> None:
    """`AttackDeclared` names one target per announcement, but `among`
    rides on it and names the whole use, so the pool is readable after
    all. `query.defence` reads each score with the level term in it and
    the gap is laid as a plain modifier, which the roll callback reads
    after the interrupt window -- so it lands on the announcement being
    answered as well as on the ones still to come. It holds to the end of
    the turn rather than to the one attack, because a modifier has no way
    to name a single roll."""
    ev = c.trigger
    vs = getattr(ev, "vs", None)
    among = [
        w for w in getattr(ev, "among", ()) if _my_side(c.world, c.me, w)
    ]
    if vs is None or not among:
        return
    scores = {w: query.defence(c.world, w, vs) for w in among}
    best = max(scores.values())
    for who, score in scores.items():
        if best > score:
            c.bonus(vs, best - score, on=who, until=When.EOT)


@power(
    "i2804p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(5),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you or an ally within 5 squares scores a critical hit",
    on=Trigger(Hit, _crit_near_me, "somebody nearby scores a critical hit"),
)
def i2804p1(c: Cast) -> None:
    """`c.grant_action_point` hands one out beyond the encounter's own
    limit, which is what "gains an action point" means."""
    who = getattr(c.trigger, "attacker", None)
    if who is not None:
        c.grant_action_point(1, on=who)


@power(
    "i2807p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with an attack using this holy symbol",
    on=Trigger(Hit, through_this("i2807p1"), "you hit with this holy symbol", creature=True),
)
def i2807p1(c: Cast) -> None:
    """"Cannot make opportunity attacks" is `c.threatens(0)`: how far a
    creature reaches for an opening, taken down to nothing."""
    foe = _struck(c)
    if foe is None:
        return
    c.immobilized(on=foe, until=When.SAVE_ENDS)
    c.threatens(0, on=foe, until=When.SAVE_ENDS)
    c.penalty("attack", 2, on=foe, until=When.SAVE_ENDS)


@power(
    "i2895x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2895x1(c: Cast) -> None:
    """A force power sent through this tome may attack Fortitude instead of
    Reflex.

    `from_=REF` is the printed narrowing and is load-bearing: without it the
    swap would move a power that declared AC, which the card never mentions.
    The keyword gate is asked per attack, because the tome is held rather
    than worn and can be put down. #509.
    """
    def wizard_force(ctx: dict[str, Any]) -> bool:
        row = get(str(ctx.get("power") or ""))
        return (row is not None and row.cls == "wizard" and Keyword.FORCE in c.keywords_of(row)
                and c.through_implement("i2895", ref=row.ref))

    c.attacks_defence(
        FORT, from_=REF, on=c.me, until=When.ENCOUNTER,
        # `keywords_of` takes the Power, not its ref -- and reads the
        # keywords *for this creature*, which is what picks up a keyword a
        # feat declared rather than only the printed ones.
        when=wizard_force,
    )


@power(
    "i2895p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i2895p1(c: Cast) -> None:
    """"The powers contained in the tome" is a set the card names by
    description rather than by ref, which is exactly what `c.borrow_row`
    reads off the registry and records the pick of -- wizard dailies with
    the force keyword, of a level the tome's own level allows, highest
    first.

    **The price is charged now.** The marker said "`c.expend_row` takes
    one ref rather than a set", which was true and was not the gap:
    `implement_c._spend_unused` had read the set off the bearer's own
    `Powers.all` since `i744p1` was written (it still does, for the two
    rows that grant a *named* power rather than borrowing from a set). `c.unspent` is where that
    read lives now and `implement_b._tome_trade` is the whole sentence,
    which matters most on this row of the seven: the tome is level 9 and
    the ladder is walked downwards, so charging at the tome's rung instead
    of the lent card's refused the most uses here."""
    from combat_engine.content.items.implement_b import _tome_trade

    _tome_trade(c, _item_level(c), Keyword.FORCE)


@power(
    "i2908x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2908x1(c: Cast) -> None:
    """`engine/skills.py` totals `skill:<name>` and `skill` off the
    creature's modifiers, so the two check bonuses do have a key to hang
    on. Paragon numbers are out of scope."""
    for skill in ("arcana", "perception"):
        c.bonus(
            f"skill:{skill}", 1, kind="item", on=c.me, until=When.ENCOUNTER
        )
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: Keyword.PRIMAL in _keywords_of(ctx.get("power"))
        and ctx.get("target") is not None
        and c.is_kind("aberrant", on=ctx["target"])),
    )


@power(
    "i2908p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with a primal implement power using this totem",
    on=Trigger(
        Hit, through_this("i2908p1", Keyword.PRIMAL, Keyword.IMPLEMENT),
        "you hit with a primal implement power using this totem", creature=True),
)
def i2908p1(c: Cast) -> None:
    """*"The enemy cannot use teleportation powers or be the target of
    teleportation powers (save ends)."*

    **Two sentences and two calls, which the old note had right.**
    `c.forbid(keyword=)` refuses every row *the creature itself* has that
    carries the keyword -- *"cannot use"* exactly -- and cannot touch an
    ally's power that names this creature, because the row being refused
    is not the creature's own.

    `c.untargetable(keyword=)` is the other half and is a property of the
    target: `dsl.candidates` does not offer a creature holding it to a
    row carrying the keyword. Both are `save ends`, which is the one
    duration the card gives the pair."""
    foe = _struck(c)
    if foe is None:
        return
    c.forbid(keyword=Keyword.TELEPORTATION, on=foe, until=When.SAVE_ENDS)
    c.untargetable(keyword=Keyword.TELEPORTATION, on=foe,
                   until=When.SAVE_ENDS)


@power(
    "i2913p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with a primal cold power using this totem",
    on=Trigger(
        Hit, through_this("i2913p1", Keyword.PRIMAL, Keyword.COLD),
        "you hit with a primal cold power using this totem", creature=True),
)
def i2913p1(c: Cast) -> None:
    """"Grants combat advantage" with nobody named is the whole side, which
    is `to="team"`."""
    foe = _struck(c)
    if foe is None:
        return
    c.immobilized(on=foe, until=When.SAVE_ENDS)
    c.grants_advantage(on=foe, until=When.SAVE_ENDS, to="team")


@power(
    "i2920p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you reduce an enemy to 0 hit points with this totem",
    on=Trigger(
        Dropped, through_this("i2920p1", Keyword.PRIMAL),
        "you drop an enemy with a primal power using this totem", creature=True),
)
def i2920p1(c: Cast) -> None:
    c.extra_action(MOVE, on=c.me)


@power(
    "i2923x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2923x1(c: Cast) -> None:
    """"You can see any invisible creatures adjacent to your spirit
    companion."

    `c.see_invisible` was all or nothing, so the clause could only be
    written as seeing **every** invisible creature on the board --
    strictly more than the card gives, and silently.

    `within=1, of=<the companion>` is the narrowing. The radius is around
    a *third* creature, which is why neither existing key could say it:
    `truesight` measures from the watcher and `truesight:<eid>` names one
    creature. `query.sees_through` reads the anchor out of the key.

    **Nothing is laid without a companion**, which is the honest
    direction: `c.companion()` answers None for a shaman who has not
    called one, and the printed sentence has no region then. Granting the
    unqualified sight instead is exactly the over-reach this row was
    marked for."""
    spirit = c.companion()
    if spirit is None:
        return
    c.see_invisible(on=c.me, until=When.ENCOUNTER, within=1, of=spirit)


@power(
    "i3171x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3171x1(c: Cast) -> None:
    """Five points of any resistance, so no type and a cap. The paragon
    and epic steps are out of scope."""
    c.ignore_resistance(5, on=c.me, until=When.ENCOUNTER)


@power(
    "i3190x1",
    level=9,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i3190x1(c: Cast) -> None:
    """A skill-check bonus and nothing else."""


@power(
    "i3190p1",
    level=9,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make a skill check and dislike the result",
    on=Trigger(SkillCheck, about_me, "you make a skill check"),
)
def i3190p1(c: Cast) -> None:
    """Not flagged narrative: `SkillCheck` is a first-class event and
    `c.reroll_check` a real verb, so the row is written rather than
    declared inert -- a check rolled in a fight is rerolled here."""
    c.reroll_check()


@power(
    "i3190p2",
    level=9,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3190p2(c: Cast) -> None:
    """"Before the end of the current turn" is `When.EOT`, and `once=True`
    spends the bonus on the first roll."""
    c.bonus("attack", 2, kind="item", on=c.me, until=When.EOT, once=True)


# -- level 10 ---------------------------------------------------------------


@power(
    "i1093p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use your p5032 power to assume beast form",
    on=Trigger(PowerUsed, _used_by_me("p5032"), "you assume beast form"),
)
def i1093p1(c: Cast) -> None:
    """The trigger is declared against the ref the spec prints.

    **The damage bonus is narrowed now, and it was paying against
    everything.** The card gives "a power bonus to damage rolls **using beast
    form powers** through this totem equal to the totem's enhancement
    bonus", and the bonus was laid unconditionally -- so every attack the
    character made while the totem was live got it, not only the beast form
    ones. That is the direction of error this component's notes keep warning
    about: a modifier too wide is a wrong number in every fight, where a
    modifier nothing consults is merely absent.

    `Keyword.BEAST_FORM` and the 67 headers declaring it are what make the
    gate writable; `_keywords_of` was already in this file for the identical
    job on three other items, so the clause is one lambda and no new helper.

    "While you are in beast form" is carried by the trigger and the duration
    rather than by a second gate: the row only fires on using `p5032`, which
    *is* assuming the form, and ends with the encounter. A character who
    leaves the form early keeps the bonus, which is the one way this is
    looser than the card -- `p16535`'s `name=` now makes that gateable and
    it is a separate sentence on a separate item.
    """
    from combat_engine.content.items.implement_b import _through_this

    c.resize(Size.LARGE, on=c.me, until=When.ENCOUNTER)
    # **And through this totem**, which is the other narrowing the card
    # prints: *"a power bonus to damage rolls using beast form powers
    # through this totem"*. `#1600`. Composed with the beast-form test
    # rather than replacing it -- the sentence names both -- and the
    # damage context carries the key (`resolve.py:1903`).
    c.bonus(
        "damage", c.enhancement, kind="power", on=c.me, until=When.ENCOUNTER,
        when=_through_this(
            "i1093",
            lambda ctx: Keyword.BEAST_FORM in _keywords_of(ctx.get("power")),
        ),
    )


@power(
    "i1104p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_ALLY,
    trigger="an ally within your line of sight hits with an attack",
    on=Trigger(Hit, _ally_hit_in_sight, "an ally hits with an attack", at_once=True),
)
def i1104p1(c: Cast) -> None:
    """The ally's die is read off the `AttackResult` riding on the event,
    which is the only place it survives, and `critical` on that same
    result is writable. A reaction answers inside the `Hit`, before the
    ally's body rolls its damage, so promoting it there maxes the dice
    and pays the crit riders. A tie does neither, as printed."""
    result = getattr(c.trigger, "result", None)
    theirs = getattr(result, "natural", 0)
    mine = c.roll("1d20")
    if mine > theirs and result is not None:
        c.crit_becomes(True)
    elif mine < theirs:
        c.penalty("attack", 2, on=c.me, until=When.EONT)


@power(
    "i1303x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1303x1(c: Cast) -> None:
    """"Granting combat advantage to you" is asked of the blow that landed,
    not of the creature afterwards: a one-shot grant has already been spent
    by then."""
    from combat_engine.content.items.implement_b import _hit_through


    def burn(ev: Hit) -> None:
        if ev.attacker != c.me:
            return
        if not getattr(getattr(ev, "result", None), "advantage", False):
            return
        # **And through this totem.** `#1600`: the fire was paid on every
        # qualifying hit while the totem was held. The event half of the
        # gate, because the clause is laid inside a `Hit` handler and so
        # never sees a `Mods` context -- `ev.result.implement` is what
        # stays true for the whole blow.
        if not _hit_through("i1303", ev):
            return
        c.damage("1d6", dtype=DamageType.FIRE, on=ev.target, hit=ev)

    c.watch(Hit, burn, until=When.ENCOUNTER)


@power(
    "i1303p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE],
)
def i1303p1(c: Cast) -> None:
    """"The next power ... during this turn" is latched on the first ref
    seen, so the burn rides every target of that one power and nothing
    after it. Paragon numbers are out of scope."""
    latch: list[str] = []

    def kindle(ev: Hit) -> None:
        if not through_this("i1303", Keyword.PRIMAL)(c.world, c.me, ev):
            return
        if not latch:
            latch.append(ev.power)
        if ev.power == latch[0]:
            c.ongoing(5, DamageType.FIRE, on=ev.target)

    c.watch(Hit, kindle, until=When.EOT)


@power(
    "i1899p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a target that is granting combat advantage to you",
    on=Trigger(Hit, _advantaged_hit_by_me, "you hit with combat advantage", at_once=True,
               creature=True),
)
def i1899p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.damage("2d6", on=foe)


@power(
    "i2091x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2091x1(c: Cast) -> None:
    """The named power is the one the block beside this one prints a ref
    for, and the attack context carries `power`, so the gate is exact."""
    c.bonus(
        "attack",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _from_row("p173")),
    )


@power(
    "i2091p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(5),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.RADIANT],
)
def i2091p1(c: Cast) -> None:
    """The latch is armed before the row is lent, so the first hit of the
    lent power is the one promoted."""
    if c.target is not None:
        _first_hit_crits(c)
        c.grant_attack(c.me, on=c.target, ref="p173")


@power(
    "i2093x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2093x1(c: Cast) -> None:
    c.bonus(
        "attack",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _from_row("p1530")),
    )


@power(
    "i2093p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
)
def i2093p1(c: Cast) -> None:
    if c.target is not None:
        _first_hit_crits(c)
        c.grant_attack(c.me, on=c.target, ref="p1530")


#: The race whose trait this rod raises, by ref, and by how much.
#:
#: The card says the trait's bonus *"increases by 1"*, so this is the
#: increase and not a total -- the trait keeps printing its own 1 and the
#: two add, which is why this is laid `kind="item"` where the trait's is
#: `kind="racial"`. A total would have to be kept in step with the
#: trait's number by hand. #1543.
_I2301_RACE = "r8"
#: What `rt:r8-t0`'s racial attack bonus becomes while this rod is held:
#: the trait's printed 1 raised by the card's 1. Laid as a **second
#: `kind="racial"` bonus of the whole total**, not as a bonus of the
#: difference -- `Mods.total` buckets typed bonuses and the larger of a
#: kind applies, so this reads +2 while the gate holds and the trait's +1
#: otherwise, and never +3. `f1455`'s row in `shaman_b.py` works the same
#: identical card out at length.
_I2301_TOTAL = 2

#: The rod this block sits on. The **item** ref, because that is what
#: `resolve._implement_for` stamps when the implement in hand is a magic
#: one -- the base rod's own ref is what it reports for a mundane
#: implement.
_I2301_ROD = "i2301"


def _through_this_rod(gate):  # noqa: ANN001,ANN202
    """`vs_bloodied`'s gate, narrowed to a blow made **through the rod**.

    *"When you use an attack power through this rod"* -- the clause this
    row carried `dropped=("resolve.attack(implement)",)` for, and the
    marker was exact: the attack context had no implement, so the
    narrowing could not be written and the raise was laid for the whole
    encounter while the rod was held. Print's case for a character
    wielding one implement, and wider than print for one wielding two.

    `#1609` added the key. It names the magic item where the implement in
    hand is one, which is this case, so the test is against the rod's own
    ref.

    Composed with the trait's imported gate rather than replacing it, so
    the two halves of the printed sentence still cannot disagree about
    when they apply.
    """

    def when(ctx: dict) -> bool:
        return ctx.get("implement") == _I2301_ROD and gate(ctx)

    return when


@power(
    "i2301x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2301x1(c: Cast) -> None:
    """The fire half is written as a watch rather than a damage modifier so
    that the extra really is fire rather than a nameless addition to
    whatever the blow deals.

    **The racial half is written, and its marker's first premise was
    false.** It read *"names a trait the spec gives no ref for"* -- the
    spec names `rt:r8-t0` outright, so the ETL resolved it and there was
    nothing to match by word. The second half was true of the tree as it
    stood: that trait wrote its printed 1 down, so there was no number
    to change. It reads `c.amount_for(c.ref, 1)` now, which is
    `c.change_amount`'s read half and the pattern `f3788` and the three
    warlord rows already use.

    **The raise is a typed bonus of its own and not `c.change_amount`,
    and that is an arming-race decision rather than a shortcut.** The
    pair works -- the trait reading `c.amount_for(c.ref, 1)` and this row
    raising it to 2 measured 2 against a control's 1 -- and `c.bonus`
    takes a plain `int`, so the trait's amount is fixed when it arms and
    `turns.arm_traits` runs the two in an order no card states.
    `cf:vampire-f2` records the same choice for `f3621`: withholding
    cannot lose that race. So this adds `kind="item"` under the trait's
    own imported gate, and no order can break it.

    **`dropped=`, and the clause it names is the narrowing rather than
    the raise.** The card says *"when you use an attack power **through
    this rod**"*, and that is not askable for an **implement**:
    `AttackResult.weapon` is stamped only by a weapon attack -- its own
    comment says so, and it is what keeps an implement power from
    claiming the sword in the other hand -- and the 60-key attack context
    has no `implement`. So the raise is laid for the encounter while the
    rod is held, which is print's case for a character wielding one
    implement and wider than print for one wielding two. Said plainly
    rather than left for a reader: the direction of the error is the
    wrong one, and it is why this keeps a marker.

    Gated on the race by ref, not by the printed word -- `#1542`'s
    division. #1543.
    """

    def scorch(ev: Hit) -> None:
        if ev.attacker != c.me:
            return
        if c.cursed(on=ev.target) and c.bloodied(on=ev.target):
            c.flat(c.enhancement, dtype=DamageType.FIRE, on=ev.target, hit=ev)

    c.watch(Hit, scorch, until=When.ENCOUNTER)
    # **The racial half**, gated on the wielder's race by ref. `r8` is
    # the race the card names; resolving the printed word to the ref is
    # the main session's job and the ref is what a tracked file may
    # carry. #1542.
    # **`on=c.me` explicitly.** `c.race_of` follows `c.target` like
    # almost everything on `Cast`, and this row's target line is SELF
    # with no target on the board -- so a bare `c.race_of()` answered
    # `""` for every character and the condition was dead.
    if c.race_of(on=c.me) == _I2301_RACE:
        # **`kind="racial"` carrying the whole total, which is a
        # correction.** This laid `kind="item"` of 1 so it would ADD to
        # the trait's racial 1 rather than collide with it -- and that
        # reached the printed +2 by STACKING two kinds, which is a
        # coincidence of the numbers rather than the printed sentence.
        # The card raises *the racial bonus*; `Mods.total` applies the
        # larger of a kind, so a second racial bonus of 2 is exactly
        # that, and it cannot collide with an unrelated item bonus the
        # way the old shape could. `bonuses.py` is what caught it.
        # #1553.
        #
        # `vs_bloodied` is the trait's own gate, imported rather than
        # copied, so the two halves of the printed sentence cannot
        # disagree about when they apply.
        c.bonus("attack", _I2301_TOTAL, kind="racial", on=c.me,
                until=When.ENCOUNTER,
                when=_through_this_rod(vs_bloodied(c)))


@power(
    "i2316x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2316x1(c: Cast) -> None:
    """`relations.set` announces the curse being laid, so "when you place
    your curse" is a readable event."""

    def laid(ev: RelationSet) -> None:
        if ev.kind_ is not Relation.CURSED_BY or ev.source != c.me:
            return
        c.vulnerable(
            c.enhancement, DamageType.PSYCHIC, on=ev.target, until=When.EONT
        )

    c.watch(RelationSet, laid, until=When.ENCOUNTER)


@power(
    "i2329x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2329x1(c: Cast) -> None:
    def laid(ev: RelationSet) -> None:
        if ev.kind_ is not Relation.CURSED_BY or ev.source != c.me:
            return
        c.vulnerable(
            c.enhancement, DamageType.RADIANT, on=ev.target, until=When.EONT
        )

    c.watch(RelationSet, laid, until=When.ENCOUNTER)


@power(
    "i2346p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    trigger="you place your curse on a target",
    on=Trigger(RelationSet, _my_curse, "you curse a creature"),
)
def i2346p1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    foe = getattr(c.trigger, "target", None)
    if foe is not None:
        c.vulnerable(2, DamageType.FIRE, on=foe, until=When.EONT)


@power(
    "i2411p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.FORCE],
    trigger="you are hit by an attack",
    on=Trigger(AttackRolled, would_hit_me, "you are hit by an attack"),
)
def i2411p1(c: Cast) -> None:
    c.grant_attack(c.me, on=c.me, ref="p1235")


@power(
    "i2411p2",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.COLD, Keyword.IMPLEMENT],
)
def i2411p2(c: Cast) -> None:
    if c.target is not None:
        c.grant_attack(c.me, on=c.target, ref="p435")


@power(
    "i2467p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2467p1(c: Cast) -> None:
    """The next area burst through this wand becomes one square, and hits harder.

    Both halves are the same "next one" and have to end together, which is
    the whole shape of this row. `c.bonus(once=True)` already spends itself
    on the first roll it modifies; the reshape has to be told, because
    `dsl.area_of` is a **query** -- the renderer calls it to highlight
    squares and `_aimings` calls it once per candidate origin -- so a
    one-shot that ended on being *measured* would be gone before the power
    was ever used. It ends on the `PowerUsed` it was waiting for instead.

    `size=0` is one square: `area_of` returns 1 for an `area_burst` of size
    0 against 9 for size 1, checked rather than assumed. `replace` keeps
    `within`, which is the card's "(within the same range)" -- the distance
    the origin may be placed at is the power's and not the wand's, and that
    is why `c.reshape_area` takes a callable on the printed range rather
    than a replacement `Range`.

    Narrowed to `area_burst` because the card says so. A close burst
    through the same wand is untouched. #614.
    """
    from dataclasses import replace

    c.bonus(
        "attack", 2, kind="power", on=c.me, until=When.ENCOUNTER, once=True,
        when=cast_with(c, also=lambda ctx: _reach_of(ctx.get("power")) == "area_burst"),
    )
    held = c.reshape_area(
        lambda r: replace(r, size=0),
        kinds=("area_burst",),
        # **"through this wand", which this row could not say until
        # `#1650`.** Without it the reshape caught any area burst,
        # which is print's case for a character holding one implement
        # and wider for one holding two.
        implement="i2467",
        on=c.me,
        until=When.ENCOUNTER,
    )

    def spent(ev: Any) -> None:
        """End it on the use it was bought for, not on being measured."""
        if getattr(ev, "actor", None) != c.me:
            return
        row = get(getattr(ev, "power", ""))
        if row is None or row.reach_of().kind != "area_burst":
            return
        if held is not None:
            c.world.effects.end(held, "spent")

    c.watch(PowerUsed, spent, until=When.ENCOUNTER, on=c.me, label=c.ref)


@power(
    "i2467p2",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.LIGHTNING],
)
def i2467p2(c: Cast) -> None:
    if c.target is not None:
        c.grant_attack(c.me, on=c.target, ref="p1530")


@power(
    "i2595p1",
    level=10,
    cls=ITEM,
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ACID],
)
def i2595p1(c: Cast) -> None:
    """"All fire damage dealt using this staff as an implement is acid
    damage" -- a swap, which is `from_=`.

    An override has no `from` to name, so this converted every blow rather
    than only the fire ones. #613 split that out as `c.recolour(from_, to)`
    and it did not need a second verb: naming the type being replaced is
    one argument, and leaving it unnamed is the unconditional override every
    other card of this family prints.

    "A free action returns the damage to normal" needed nothing either. It
    is `c.endable` over the effect, the same sentence seen from the other
    side: the effect is the caster's, so the drop is offered to the caster
    for a free action. `i2595p2` is this card the other way round, and
    because `c.deals` ends any standing retype before laying a new one,
    using one of the pair replaces the other -- which is what a staff with
    two free actions on it means.
    """
    c.endable(
        recoloured(c, DamageType.ACID, implement=True, from_=DamageType.FIRE),
        FREE,
    )


@power(
    "i2595p2",
    level=10,
    cls=ITEM,
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE],
)
def i2595p2(c: Cast) -> None:
    """The same swap the other way; see `i2595p1`."""
    c.endable(
        recoloured(c, DamageType.FIRE, implement=True, from_=DamageType.ACID),
        FREE,
    )


@power(
    "i2608p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="you take damage from a fire, force, lightning, necrotic or "
    "radiant attack",
    on=Trigger(
        DamageRolled, _energy_damage_at_me, "you take energy damage"
    ),
)
def i2608p1(c: Cast) -> None:
    """Declared on the roll rather than on the hit: `c.halve` takes a
    number off damage that has been rolled and not yet dealt, and `Hit`
    carries no amount to halve. `DamageRolled.detail` is the power, which
    is where the keyword list is read."""
    c.halve()
    c.bonus(
        "attack", 2, kind="power", on=c.me, until=When.ENCOUNTER, once=True
    )
    c.bonus(
        "damage", 10, kind="power", on=c.me, until=When.ENCOUNTER, once=True
    )


@power(
    "i2674p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING],
    trigger="you hit with a primal attack power using this totem",
    on=Trigger(
        Hit, through_this("i2674p1", Keyword.PRIMAL),
        "you hit with a primal power using this totem", creature=True),
)
def i2674p1(c: Cast) -> None:
    """"As if you had spent a healing surge" costs no surge, so this is the
    surge's value healed rather than `c.surge`."""
    c.heal(c.surge_value(), on=c.me)


@power(
    "i2787p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with a divine attack power using this symbol",
    on=Trigger(
        Hit, through_this("i2787p1", Keyword.DIVINE),
        "you hit with a divine power using this holy symbol", creature=True),
)
def i2787p1(c: Cast) -> None:
    """`c.cannot_attack(against=)` bars one creature rather than all of
    them, which is the printed line."""
    foe = _struck(c)
    mate = c.whom(c.within(5, side="ally"), "who it can't attack", to="guard")
    if foe is None or mate is None:
        return
    c.cannot_attack(on=foe, against=mate, until=When.EONT)


@power(
    "i2905x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2905x1(c: Cast) -> None:
    """"On your next attack against it" is `once=True`, so the opening is
    spent by whichever swing comes first."""

    def mark(ev: Hit) -> None:
        if not by_this("i2905x1")(c.world, c.me, ev):
            return
        if ev.attacker != c.me:
            return
        if not _keywords_of(ev.power) & {Keyword.FIRE, Keyword.RADIANT}:
            return
        c.grants_advantage(on=ev.target, until=When.EONT, to="me", once=True)

    c.watch(Hit, mark, until=When.ENCOUNTER)


@power(
    "i2905p1",
    level=10,
    cls=ITEM,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i2905p1(c: Cast) -> None:
    """A torch, and nothing else."""


@power(
    "i2909p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with a primal attack power using this totem",
    on=Trigger(
        Hit, through_this("i2909p1", Keyword.PRIMAL),
        "you hit with a primal power using this totem", creature=True),
)
def i2909p1(c: Cast) -> None:
    """The companion is measured from as well as the caster, which is the
    printed "within 2 squares of you or your spirit companion"."""
    mine = c.companion()
    pool = set(c.within(2, side="ally"))
    if mine is not None:
        pool |= set(c.within(2, of=mine, side="ally"))
    for mate in sorted(pool):
        c.save(on=mate, bonus=c.enhancement)


@power(
    "i2917p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    no_provoke=True,
    target=NO_TARGET,
    keywords=[Keyword.TELEPORTATION, Keyword.ZONE],
)
def i2917p1(c: Cast) -> None:
    """The zone is centred on the ally rather than on the caster, so its
    squares are spread from where that ally stands. `c.burns` bites on
    entering as well as at the start of a turn and the printed line bites
    only at the start of one, so the damage goes in the same watcher as
    the slow rather than in a burn."""
    mate = c.whom(c.within(10, side="ally"), "who the zone is laid round, and teleports",
                  to="guard")
    if mate is None:
        return
    pos = c.world.get(mate, Position)
    if pos is None:
        return
    area = spread({pos.square}, 5)
    c.zone(area, until=When.EONT)
    c.teleport(5, who=mate)

    def drag(ev: TurnStart) -> None:
        if ev.ghost or ev.actor not in c.in_squares(area):
            return
        c.flat(5, on=ev.actor)
        c.slowed(on=ev.actor, until=When.EOT)

    c.watch(TurnStart, drag, until=When.EONT)


@power(
    "i3018x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i3018x1(c: Cast) -> None:
    """A skill-check bonus laid on top of another power's benefit, and
    nothing else."""


@power(
    "i3018p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(5),
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def i3018p1(c: Cast) -> None:
    """The spec prints the ref. The lent row is a close burst on its
    caster, so the caster is the creature it is resolved against."""
    c.grant_attack(c.me, on=c.me, ref="p4990")


@power(
    "i3167p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=SELF,
)
def i3167p1(c: Cast) -> None:
    """"Choose one of the following benefits", and two of the three can now
    be said.

    **It is a choice and was not written as one.** The row used to do the
    first benefit unconditionally, because it was the only one sayable --
    which is a reasonable thing to do with one option and the wrong thing
    to do with two. `c.choose` is the card's own word.

    The reroll arrived with `c.reroll_attack(ev=)`: the benefit is armed a
    turn earlier and spent on a later roll, so it is a `c.watch`, and a
    watch handler sees the row's `c.trigger` rather than the roll it was
    handed. Narrowed exactly as printed -- **a miss**, with **a divine
    attack power**, **mine**, **once** -- and `When.EONT` is "before the end
    of your next turn".

    **All three are written now.** The last was *"until the end of this
    turn, your healing powers restore the maximum number of hit points
    possible"*, and nothing maximised a heal: `c.maximise` is about a
    damage roll and is read in `_roll_damage_dice`, where a heal's dice
    are rolled in a **body** through `c.roll` and announced on no event
    at all.

    `c.maximise(heals=True)` is that window -- not spent on first use and
    uncapped, because the card's limit is the turn it names -- and it is
    gated on the rolling row carrying `Keyword.HEALING`, so a creature
    under it does not also maximise an attack it makes in the same turn.
    """
    def missed_divine(ev: Any) -> None:
        if getattr(ev, "attacker", None) != c.me:
            return
        row = get(getattr(ev, "power", ""))
        if row is None or Keyword.DIVINE not in row.keywords:
            return
        result = getattr(ev, "result", None)
        if result is None or getattr(result, "hit", True):
            return
        if c.may("reroll the attack, and keep the second result"):
            c.reroll_attack(ev=ev, keep="new")

    def saves() -> None:
        c.save(on=c.me)
        for mate in c.within(5, side="team"):
            c.save(on=mate)

    def bank_reroll() -> None:
        c.watch(AttackRolled, missed_divine, until=When.EONT, on=c.me,
                once=True, label=c.ref)

    def maximum_healing() -> None:
        c.maximise(on=c.me, until=When.EOT, heals=True)

    picked = c.choose(["a saving throw for you and each ally within 5",
                       "maximum healing from your powers this turn",
                       "a reroll of your next miss with a divine power"],
                      "which benefit")
    if picked is None or picked.startswith("a saving throw"):
        # The default is the first benefit, which is what the row did
        # before there was anything to choose between.
        saves()
    elif picked.startswith("maximum healing"):
        maximum_healing()
    else:
        bank_reroll()


@power(
    "i3179x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i3179x1(c: Cast) -> None:
    """Three skill-check bonuses and nothing else."""


@power(
    "i3179p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.CHARM],
)
def i3179p1(c: Cast) -> None:
    """An enemy already marked by the caster is skipped outright; "if you
    attack it" is the same exception arriving later, so each hold is kept
    and `c.end_effect` takes that one back when the caster declares an
    attack on its holder. The third exception names a zone the spec gives
    a ref for and no such zone is standing, so nobody is in it."""
    holds: dict[int, Any] = {}
    for foe in c.enemies():
        if c.marked(on=foe):
            continue
        held = c.cannot_attack(on=foe, against=c.me, until=When.EONT)
        if held is not None:
            holds[foe] = held

    def released(ev: AttackDeclared) -> None:
        if ev.attacker != c.me:
            return
        held = holds.pop(ev.target, None)
        if held is not None:
            c.end_effect(held, why="attacked by its holder")

    c.watch(AttackDeclared, released, until=When.EONT)


@power(
    "i3188x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3188x1(c: Cast) -> None:
    """`c.see_invisible` and `c.truesight` are different senses. The rest of
    the block is skill bonuses, which no fight reads."""
    c.darkvision()


@power(
    "i3188p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3188p1(c: Cast) -> None:
    """The reckoning falls at the **second** turn ending the caster sees,
    because the row is used on his own turn and the first one is that
    turn's.

    **The old marker was false: the tally it asked for is in this body.**
    It said nothing records whether the wielder killed anything, and the
    `Dropped` watcher below has been appending to `killed` the whole
    time -- an encounter-clocked watch on the row's own use, which is
    narrower and more exact than a general "did this creature kill this
    turn" reader would be. Nothing had to be written and nothing is owed
    for that clause.

    **The death clause is written, and the marker that refused it named a
    verb that already does exactly this.** The old note read "`c.kill`
    sets hit points to 0 and routes through `resolve._check_down`, which
    consults `Health.dying_at` ... and it refuses outright for a creature
    already at or below 0". Both halves are answered by `dead=`:
    `c.kill(dead=True)` sets `Health.hp` to `Health.dying_at` rather than
    to 0, so `resolve._die` is reached by the one existing path and
    `Dropped(dead=...)` comes out right for free, and the refusal guard is
    `hp <= (dying_at if dead else 0)` -- relaxed, in the verb's own words,
    "because the verb was refusing exactly the state its one caller
    needs". Still refused on a creature genuinely past `dying_at`, which
    is the second `Died` the guard was protecting against.

    So the hand-written `Health.hp` the old note (rightly) refused is not
    needed either: the component is only *read* here, to ask whether the
    surge-value blow left the wielder below 1 hit point, which is the
    card's condition. `diseases/high_heroic.py` reads it the same way for
    the same sentence.
    """
    c.bonus("attack", 2, kind="item", on=c.me, until=When.EONT, once=True)
    c.bonus(
        "damage",
        4 + c.enhancement,
        kind="item",
        on=c.me,
        until=When.EONT,
        once=True,
    )
    killed: list[int] = []
    turns: list[int] = []

    def felled(ev: Dropped) -> None:
        if ev.source == c.me:
            killed.append(1)

    def reckon(ev: TurnEnd) -> None:
        if ev.actor != c.me or len(turns) >= 2:
            return
        turns.append(1)
        if len(turns) == 2 and not killed:
            c.flat(c.surge_value(), on=c.me)
            # "If this damage drops you below 1 hit point, you die" --
            # below 1 is `hp <= 0`, asked after the blow has landed so the
            # gate is about the damage rather than about the hit points
            # before it.
            health = c.world.get(c.me, Health)
            if health is not None and health.hp <= 0:
                c.kill(on=c.me, dead=True)

    c.watch(Dropped, felled, until=When.ENCOUNTER)
    c.watch(TurnEnd, reckon, until=When.ENCOUNTER)
@power(
    "i3343x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3343x1(c: Cast) -> None:
    """Written, and it is the card that argued for the two changes behind
    it. The clause is not a replacement in either direction: fire dealt by
    this implement **is also** necrotic, and necrotic **is also** fire. So
    each half is a `from_` naming the type that triggers it and a `dtypes`
    carrying both -- an addition rather than a swap, which is what the
    pair `(from_=FIRE, dtypes=(FIRE, NECROTIC))` says.

    **Two holds standing at once**, one per direction, which `c.deals`
    refused: it ended every `deals:` hold before laying a new one, so the
    second call silently cancelled the first and only necrotic-becomes-fire
    would have played. It now ends only a hold whose narrowings match, and
    these two narrow on different `from_`, so no blow can match both and
    neither cancels the other. `Cast._retyped` has skipped a non-covering
    hold rather than stopping the search since it was written, precisely
    for this.

    `implement=True` because the thing is an implement, not a weapon; the
    card says "attacks using this"."""
    c.deals(
        dtypes=(DamageType.FIRE, DamageType.NECROTIC),
        from_=DamageType.FIRE, implement=True,
        on=c.me, until=When.ENCOUNTER,
    )
    c.deals(
        dtypes=(DamageType.NECROTIC, DamageType.FIRE),
        from_=DamageType.NECROTIC, implement=True,
        on=c.me, until=When.ENCOUNTER,
    )


def _my_shadow_attack(world: World, me: int, ev: Hit) -> bool:
    """This creature hit with a power carrying the shadow keyword."""
    return ev.attacker == me and Keyword.SHADOW in _keywords_of(ev.power)


@power(
    "i3343p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE, Keyword.NECROTIC],
    trigger="you hit with a shadow attack power using this implement",
    on=Trigger(Hit, _my_shadow_attack, "you hit with a shadow power"),
)
def i3343p1(c: Cast) -> None:
    """"A shadow attack power" is the **keyword**, and this was declared
    against a monster ability.

    **The old note said "the trigger is declared against the ref the spec
    prints", and the spec prints no ref here.** It reads *"a shadow
    attack power"* in lower case -- a keyword and a category, not a title
    -- and somebody resolved those words to `m880a0`, whose printed name
    is that phrase and which is a monster ability. `ev.power` is a
    character's power on every firing this row can see, so the gate was
    false in every fight.

    The same mistake as `#1632`'s weapon gates and with the same tell:
    the phrase is the printed name of **two** refs, both monster
    abilities, and neither is a thing a character can use. `Keyword.SHADOW`
    exists and 257 declared rows carry it.

    **The trigger says "this implement" and not the base item's ref**, and
    the reason has changed from "pending a ruling" to "settled". Citing the
    base item's ref turns four pre-existing uses of the implement's
    category word in this file -- all of them in `trigger=` strings the
    page renders -- into `leaks.py --cited` findings. Camille ruled on
    whether that word is a name, `#1633`, asked directly 2026-11-28:

    > *"mechanical words. they are fine."*

    So they are the engine's own vocabulary, not a printed title, and
    `leaks._implement_words` seats all eight off `chargen.IMPLEMENTS` --
    only `ki` was not already in the dictionary. The wording here stays
    generic because it is accurate and is this file's majority convention
    (`i738p1`, `i929p1`), not because a gate forbids the alternative.

    **"Using this implement" is deliberately not asked**, which is the
    majority convention in this file -- `i738p1` and `i929p1` print the
    same narrowing and use the bare `HIT_BY_ME`. `AttackResult.implement`
    is the key that could ask it (`#1609`, and `implement_b`'s
    `_through_this_rod` does), and the reason not to is `f734`'s: a
    character carries one implement, so the narrowing collapses. Said
    out loud rather than left as an omission.

    "Ongoing 5 fire and necrotic damage" is one number of two types,
    which is one burn and one save. Paragon numbers are out of scope.
    `#1412`."""
    foe = _struck(c)
    if foe is None:
        return
    c.ongoing(5, dtypes=(DamageType.FIRE, DamageType.NECROTIC), on=foe)
    c.no_healing(on=foe, until=When.SAVE_ENDS)


@power(
    "i3489x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3489x1(c: Cast) -> None:
    """A drawback, and `AttackRolled` carries the die, so it is writable in
    full. Who does the dominating is not a field the condition keeps."""

    def malfunction(ev: AttackRolled) -> None:
        if not by_this("i3489x1")(c.world, c.me, ev):
            return
        if ev.attacker == c.me and ev.natural == 1:
            c.condition(Condition.DOMINATED, on=c.me, until=When.EONT)

    c.watch(AttackRolled, malfunction, until=When.ENCOUNTER)


@power(
    "i3489p1",
    level=10,
    cls=ITEM,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[Keyword.CHARM, Keyword.PSYCHIC],
    attack=Attack(vs=WILL, printed=13),
)
def i3489p1(c: Cast) -> None:
    """"The wand's level + 3" is 13 at level 10, printed as the page prints
    it. The free-action slide is armed as a watch on the caster's own turn
    start rather than offered as a row, because it is the same effect's
    second half and lasts exactly as long as the daze. Paragon dice are out
    of scope."""
    if not c.strike():
        return
    c.damage("2d6", dtype=DamageType.PSYCHIC)
    c.dazed(until=When.SAVE_ENDS)
    foe = c.target
    if foe is None:
        return

    def herd(ev: TurnStart) -> None:
        if ev.actor != c.me or not c.is_(Condition.DAZED, on=foe):
            return
        if c.may("slide the dazed target", who=c.me):
            c.slide(5, on=foe)

    c.watch(TurnStart, herd, until=When.ENCOUNTER, action=ActionType.FREE)


@power(
    "i3553x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3553x1(c: Cast) -> None:
    """The ritual half is out of combat; the AC is a plain item bonus."""
    c.bonus(AC, 2, kind="item", on=c.me, until=When.ENCOUNTER)


@power(
    "i3553p1",
    level=10,
    cls=ITEM,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def i3553p1(c: Cast) -> None:
    """Bright light out to 10 squares.

    **"Bright light, and nothing else" was the whole docstring and it
    stopped being true** (#686). The simplest row of the family: one call,
    no choice, no clock beyond the encounter."""
    c.light(10, on=c.me, until=When.ENCOUNTER)


def _arcane_sustain_lapsing(world: World, me: int, ev: Any) -> bool:
    """A hold of mine, from an **arcane** row, about to lapse unsustained.

    `_my_sustain_lapsing` in `items/neck.py` is the same predicate without
    the keyword, for `i2740p1`, which prints no narrowing. Kept separate
    rather than parameterised: a predicate is handed to `Trigger` by
    reference and the two cards differ by one clause, so a shared factory
    would be a closure per row to save one line.
    """
    hold = getattr(ev, "hold", None)
    if getattr(ev, "who", None) != me or hold is None:
        return False
    if hold.sustain_cost is None:
        return False
    row = get(getattr(hold, "by", "") or "")
    return row is not None and Keyword.ARCANE in row.keywords


@power(
    "i3553p2",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you fail to sustain an arcane implement power you could sustain",
    on=Trigger(SustainDue, _arcane_sustain_lapsing,
               "an arcane hold of mine is about to lapse unsustained"),
)
def i3553p2(c: Cast) -> None:
    """**Both halves the old note called absent now exist.** It read:
    *"`c.on_sustain` is what happens when an effect this row made is
    sustained; sustaining somebody else's standing effect from outside
    it, and noticing that it was not sustained, are both absent."*

    `events.SustainDue` is the noticing -- emitted by
    `Effects._on_turn_end` immediately before `end(eff, "not
    sustained")`, which is the only moment this card's sentence can act
    in -- and `Effects.sustain` is the doing, reached off the live
    `Effect` the event carries as `ev.hold`. `i2740p1` is written on
    exactly those two and is the row to read beside this one. #1490.

    **"Until the end of your next turn" needs no duration work**, which
    is the part worth saying rather than building. `Effects.sustain`
    stamps `sustained = world.round`, so `_on_turn_end` leaves the hold
    alone and it rides to its own next boundary -- which is what a paid
    sustain does and what the printed sentence describes. Re-stamping a
    `When` here would be a second mechanism for the duration the hold
    already has.

    **"You can still sustain the effect as normal" is true by
    construction.** The event fires *because* the sustain was not paid,
    so there is no spent action for this to hand back and no second use
    to protect -- the normal sustain is still on the menu next round,
    untouched.

    The narrowing to **arcane** is read off the hold's own `by` ref
    rather than guessed from the wearer: `Effect.by` is the row that laid
    it, so the keyword is that row's. The implement half is the wearer
    holding this item, which is what lets the power be used at all."""
    hold = getattr(c.trigger, "hold", None)
    if hold is None or hold.ended:
        return
    c.world.effects.sustain(hold)


@power(
    "i3553p3",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you hit with an arcane implement attack and do not score a "
    "critical hit",
    on=Trigger(
        Hit,
        both(through_this("i3553p3", Keyword.ARCANE, Keyword.IMPLEMENT),
             lambda w, me, ev: not ev.critical),
        "you hit with an arcane implement power using this staff", at_once=True, creature=True),
)
def i3553p3(c: Cast) -> None:
    """`c.maximise` is the next damage rolled coming out maximum, which is
    the damage of the hit being answered: the free action lands between the
    hit and its damage roll."""
    c.maximise(on=c.me, until=When.EOT)


@power(
    "i3554x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3554x1(c: Cast) -> None:
    """The ritual half is out of combat. "Can also be used as a holy symbol
    implement" is `c.as_implement`."""
    c.as_implement(only=("divine", "vampire"), on=c.me)


@power(
    "i3554p1",
    level=10,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_ALLY,
    keywords=[Keyword.HEALING],
)
def i3554p1(c: Cast) -> None:
    """"As if it had spent a healing surge" costs the target no surge, so
    it is that creature's surge value healed."""
    if c.target is not None:
        c.heal(c.surge_value(of=c.target), on=c.target)


@power(
    "i3554p2",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(5),
    target=SELF,
    keywords=[Keyword.HEALING],
)
def i3554p2(c: Cast) -> None:
    c.heal(c.surge_value(), on=c.me)
    for mate in c.within(5, side="team"):
        c.heal(c.surge_value(of=mate), on=mate)


@power(
    "i3554p3",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=NO_TARGET,
    keywords=[Keyword.HEALING],
    out_of_combat=True,
)
def i3554p3(c: Cast) -> None:
    """The printed Requirement is that it be used at the end of a rest, so
    the raising never happens inside an encounter. `c.reanimate` exists and
    is deliberately not called: a row that can only be used between fights
    has no combat consequence to audit."""


@power(
    "i509x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i509x1(c: Cast) -> None:
    """**Both printed clauses are written, and the facility the marker
    asked for was never needed.** This carried
    `dropped=("c.deals(chosen=)",)` on the reading that an opt-in
    recolour which also writes a keyword is one missing engine verb. It
    is three verbs that already existed, on the window the card names:

    * `c.may` asks, so the recolour is the *option* the card prints
      rather than a standing conversion of every blow;
    * `c.deals(ref=)` scopes it to the spell actually being cast;
    * `c.counts_as_keyword` writes the keyword, which `dsl.keywords_of`
      is the single reader of across 22 sites.

    Hung on `PowerUsed`, which `dsl.use` announces **before** running the
    body -- measured: without the watch `p1167` deals `cold`, with it
    `necrotic`. So a hold laid in that window reaches the same power's
    damage, which is the one thing the shape depended on.

    Measured on the audit board, all four cases:

        p1166   wizard area burst     ['necrotic', 'necrotic']
        p10137  wizard area burst     ['necrotic', 'necrotic', 'necrotic']
        p1167   wizard ranged         ['necrotic']
        p10188  artificer implement   ['cold']

    The last is the arm that matters: *"a wizard spell"* is a narrowing,
    and an artificer's implement attack goes through the same tome and
    keeps its printed type. The keyword is gone again once the spell
    resolves, so the clause is per use as printed.

    Everything below this paragraph is the older note, kept because its
    second half -- the drawback clause and the summon -- is unchanged.
    What it says about `c.deals` over-applying was true and is what this
    rewrite fixed; the old body laid one standing conversion for the
    whole encounter.
    the gate the old symbol named. #613.

    **The drawback is written now, and "nothing moves a creature between
    sides" was wrong about the layer.** `Team` has had a third value --
    `NEUTRAL` -- the whole time, and `query.allies` and `query.enemies`
    both derive from `query.team`, which is the one read of `Side`. So
    the drawback is a side change for a duration: `c.sides_with_nobody`,
    which writes the field and restores it on `Effect.on_end` the way
    `c.decay` restores an enhancement. Measured on a board: allies 2 ->
    0, enemies 5 -> 7, and both back when the hold ends.

    **Written rather than read, and the number is why.** The tempting
    shape was an override inside `query.team`, as `kinds_of` does with
    effects -- but building one action menu calls `query.team` **863**
    times, so that scan would price every targeting decision in the game
    against this one row. The verb's own note carries the measurement.

    It is also **symmetric**, which the old symbol's name hid: `query.
    team` takes one creature and cannot answer "whose ally is it", so a
    one-directional version needs the scan above. `NEUTRAL` makes the
    wielder hostile to both sides and both sides hostile to it -- the
    printed drawback and then some, stated rather than papered over.

    **The entry is no longer defective, and this note said it was.** It
    read *"the remaining symbol is moot while this entry is defective"* --
    `i509p1` carried `defect=`, and `dsl.entry_defect` drops the **whole
    item**, so neither block was ever offered. That is fixed; the marker
    is gone and both blocks play:

        dsl.entry_defect("i509x1")   ""
        dsl.entry_defect("i509p1")   ""
        audit i509x1 i509p1          2 of 2 rows fire and do something

    So the sentence a reader most needs from this paragraph has inverted:
    `c.deals(chosen=)` **does** serve a live row now, and the old
    "building it would not make this row reachable" is no longer an
    argument against it. `i509p1` is still short of print in three places
    -- `Summon.hp(bloodied)`, `Summon.immune`, `content.m509c0a0` -- but
    short of print and *defective* are different states, and only the
    second hid the item. #1573, #1616."""
    def _through_this_tome(ev: PowerUsed) -> None:
        """Both printed clauses, on the one window they share."""
        if ev.actor != c.me:
            return
        row = get(ev.power)
        if row is None:
            return
        if Keyword.IMPLEMENT not in keywords_of(c.world, c.me, row):
            return
        # *"When you use this tome as an implement, you treat all allies
        # as enemies until the end of your next turn."* Not optional and
        # not limited to a wizard spell -- any use as an implement.
        c.sides_with_nobody(on=c.me, until=When.EONT)
        # *"When you use a wizard spell with this tome as its implement,
        # you can change the damage type to necrotic. If you do so, the
        # spell gains the necrotic keyword."*
        if getattr(row, "cls", "") != "wizard":
            return
        if not c.may("change the damage type to necrotic"):
            return
        # **Scoped to THIS spell by `ref=`, not `once=True`.** `once=`
        # is spent by the blow it recolours, so an area burst came out
        # `['necrotic', 'fire']` -- the first creature necrotic and the
        # rest the printed type. The card changes the *spell's* damage
        # type, so every blow it deals is necrotic.
        #
        # `_retyped` reads `ref` as its own narrowing and lets `through`
        # step aside for it, so naming the row is both narrower and
        # cheaper than `implement=True` here.
        recolour = c.deals(DamageType.NECROTIC, until=When.EONT,
                           on=c.me, ref=ev.power)
        gained = c.counts_as_keyword(ev.power, Keyword.NECROTIC,
                                     on=c.me, until=When.EONT)

        def _finished(done: PowerResolved) -> None:
            """Lift both the moment the spell resolves.

            The clause is **per use** -- the choice is offered each time
            a wizard spell goes through the tome -- and `When.EONT` is
            the shortest duration a hold can carry. Without this, the
            same spell cast twice before the end of the next turn would
            be recoloured the second time without being asked.
            """
            if done.actor != c.me or done.power != ev.power:
                return
            c.end_effect(recolour, on=c.me)
            c.end_effect(gained, on=c.me)

        c.watch(PowerResolved, _finished, until=When.EONT, on=c.me)

    c.watch(PowerUsed, _through_this_tome, until=When.ENCOUNTER, on=c.me)


@power(
    "i509p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.SUMMONING],
    trigger="you drop a Small or Medium enemy with an implement attack",
    on=Trigger(
        Dropped, both(through_this("i509p1", Keyword.IMPLEMENT), _my_small_kill),
        "you drop a small or medium enemy with an implement power using this tome", creature=True),
    summon=Summon(speed=4, defences=0),
    dropped=("Summon.hp(bloodied)", "Summon.immune", "content.m509c0a0"),
)
def i509p1(c: Cast) -> None:
    """**The third marker was wrong too, and this one is mine as well: the
    derivation IS printed, in the rules glossary.**

    The `defect=` this carried read *"the summoned block's defences are
    zeroes and the entry prints no derivation for them anywhere"*, and the
    searches behind it were careful and all ran over the **item's own
    entry**:

        'your bloodied value'  PRESENT      in this entry
        'as conjurer'          PRESENT      in this entry
        'your defenses'        absent       in this entry
        'your defences'        absent       in this entry
        'equal to yours'       absent       in this entry

    `compendium.Glossary` entry 85, *Summoning*, prints it:

        Summoner's Defenses: The summoned creature's defenses equal the
        summoner's, not including any temporary bonuses or penalties.
        Hit Points: The summoned creature's maximum hit points equal the
        summoner's bloodied value.

    So "anywhere" was the wrong word for "in this entry", which is the
    glossary mistake `CLAUDE.md` already records about rules tables,
    arriving through a stat line instead.

    **And the engine has implemented that rule all along.**
    `dsl.Summon`'s own docstring says so -- *"the numbers default to the
    summoner's ... and `defences` is an offset from them rather than an
    absolute"* -- and `Cast.summon_inline` spawns with
    `Defenses(values={k: v + offset for k, v in mine.values.items()})`.
    So the printed `AC 0, Fortitude 0, Reflex 0, Will 0` is an offset of
    **zero**, which is exactly "equal to the summoner's". The zeroes were
    never missing numbers; `_AS_ABS` yielding `(0, 0, 0, 0)` was the right
    answer read as an empty one.

    `summon_inline` is also the right shape for the rest of the printed
    sentence without anything being added: it spawns a `Companion`, which
    takes no turn, and this card prints *"the zombie lacks actions of its
    own. Instead, you spend your own actions"*. And it copies the
    summoner's `Stats`, which is the card's *"you make the roll using
    your modifiers and scores"*.

    ## What is dropped, and why each is a facility rather than a clause

    * `Summon.hp(bloodied)` -- the printed HP is the summoner's
      **bloodied** value and `Summon.hp = 0` means its **surge** value,
      which is half as much. The field is an `int`, so the expression
      cannot be said;
    * `Summon.immune` -- the block prints *Immune disease, poison* and
      `Summon` carries no field for it;
    * `content.m509c0a0` -- its four printed commands (two attacks, a
      move, a triggered follow) are imported as `monster_power` rows and
      declared by nobody, so `Summon.commands` has nothing to name. The
      facility exists; the rows do not.

    The item is back in play with its main clause working, where
    `defect=` was dropping a level-10 rare tome over a reading of its
    stat line.
    """
    victim = getattr(c.trigger, "actor", None)
    if victim is None:
        return
    stood = c.world.get(victim, Position)
    c.summon_inline(get(c.ref).summon,
                    at=stood.square if stood is not None else None)


@power(
    "i683x1",
    level=10,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i683x1(c: Cast) -> None:
    """`Hit` is announced once per target, so "at least three targets with
    one power" is counted per ref rather than read off a list -- `Hit` has
    no `targets`. "You gain combat advantage" names nobody, so it is laid
    against every enemy and spent on the first swing."""
    tally: dict[str, int] = {}

    def counted(ev: Hit) -> None:
        if not by_this("i683x1")(c.world, c.me, ev):
            return
        if ev.attacker != c.me:
            return
        if _reach_of(ev.power) not in ("close_blast", "close_burst"):
            return
        tally[ev.power] = tally.get(ev.power, 0) + 1
        if tally[ev.power] != 3:
            return
        for foe in c.enemies():
            c.grants_advantage(on=foe, until=When.EONT, to="me", once=True)

    c.watch(Hit, counted, until=When.ENCOUNTER)


@power(
    "i683p1",
    level=10,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use an arcane close blast attack power through this staff",
)
def i683p1(c: Cast) -> None:
    """The blast becomes a burst two squares smaller, minimum 1.

    **"A row's reach is header data nothing rewrites at use time" was the
    hold and #614 answered it.** `c.reshape_area` lays the new shape on the
    creature and `dsl.reach_of` resolves it per caster per use, so the
    printed line stays the print and this staff's wielder throws a burst.
    `i2467p1` is the shape this follows and sits in this file.

    **`into` derives the burst from the blast it replaces**, which is why
    `c.reshape_area` takes a callable: the card prints "2 squares smaller
    than the blast", so the number belongs to whichever power is thrown and
    cannot be a literal. `from_` is carried across for the same reason --
    a blast measured from somewhere other than the caster stays measured
    from there.

    **No `on=Trigger`, and the printed Trigger line is why this is the
    honest shape rather than the literal one.** Targets and the area are
    chosen in `dsl.use` *before* `cast.used()` announces `PowerUsed`
    (dsl.py:3517-3566), so a reshape laid in answer to that event would
    reach the blast after it had already been aimed -- the next one, not
    this one. A free action with no declared trigger is on the action menu,
    because `dsl.usable`'s trait gate reads `p.triggers` and not the prose
    (dsl.py:2932); so the wielder spends the staff and then throws, which
    arrives at the printed shape one declaration earlier than the card
    words it.

    **Replacing, not `optional=True`.** The eleven rows that offer a second
    aiming print "you can choose X instead of Y" and must keep both; here
    the activation *is* the choice, so forcing it for that one attack is
    right. `drivers.offered_aiming` names `i2467p1` for exactly this.

    It ends on the use it was bought for rather than on being measured:
    `dsl.area_of` is a query the renderer and `_aimings` both call, so a
    one-shot would be gone before the power was thrown."""
    held = c.reshape_area(
        lambda r: CloseBurst(max(r.size - 2, 1), from_=r.from_),
        kinds=("close_blast",),
        keyword=Keyword.ARCANE,
        # **"through this staff" -- `#1650`.** It composes with the
        # keyword above rather than replacing it: the card prints *"an
        # arcane close blast attack power through this staff"*, so all
        # three narrowings have to hold.
        implement="i683",
        on=c.me,
        until=When.ENCOUNTER,
    )

    def spent(ev: Any) -> None:
        if getattr(ev, "actor", None) != c.me:
            return
        row = get(getattr(ev, "power", ""))
        # The printed line, so still a blast: `Power.reach_of` answers the
        # header and only `dsl.reach_of` sees the reshape.
        if row is None or row.reach_of().kind != "close_blast":
            return
        if Keyword.ARCANE not in row.keywords:
            return
        if held is not None:
            c.world.effects.end(held, "spent")

    c.watch(PowerUsed, spent, until=When.ENCOUNTER, on=c.me, label=c.ref)
