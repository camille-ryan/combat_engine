"""Alchemical items, heroic tier: the blocks that need a body.

Nothing here declares an item. The level, the ladder and the price are
columns in `game.db`, and an alchemical item has no enhancement bonus to
hide behind, so what is written here is the whole of the mechanical part.

Six judgements run through the file.

* **A rung of the ladder is a column, not a body.** A card printing
  "level 1 (20 gp) / level 6 (75 gp)" is one row, and the row writes the
  first rung's numbers. The second heroic rung is the same sort of datum
  as the price, and paragon is out of scope outright.
* **"The item's level + 3" is `Attack(printed=)`.** Every attack in the
  slot is that number -- +4 at level 1, +8 at level 5, +13 at level 10 --
  and the printed form says exactly what the page says.
* **A coating is tied to the weapon it is on.** "Apply this to your weapon
  or one piece of ammunition, then make a secondary attack against the
  next creature you hit with it" is `c.apply_poison`, which coats one of
  the things in hand and checks the blow against it. The card offers two
  answers and the row takes the weapon, which is one of the printed
  readings rather than an approximation of both.

  **This used to add "ammunition is not modelled", and that is no longer
  true.** `Gear.quiver` holds `Ammo` pieces, `chargen._stock_quiver`
  deals them, and `engine/ammunition.fired_with` says which shot came
  from which piece. What a piece still cannot do is **carry a weapon
  property**: `Ammo` has no `properties` field and `c.weapon_of` reads
  the launcher. So the weapon branch stays the written one for a
  different reason than the file used to give -- see `i469p1`.
* **Poison in a meal has no combat consequence at all.** "The first
  creature to consume the food or drink within the next hour" is not a
  thing a fight contains, and the payout is measured in hours or in
  extended rests, so those rows are `out_of_combat=True` -- deliberately
  inert rather than unwritten.
* **A zone of smoke is two different sentences.** "Totally obscured" is
  `c.zone(blocks_sight=True)`; "lightly obscured" is concealment for
  whoever stands in it, which `_obscured` below hangs on the zone's
  geometry the way `c.cover_in` hangs cover on it.
* **The item being consumed is `usage=DAILY`.** Every row here is spent
  when it is used and the engine has one use of it to spend, so a printed
  "Effect: The item is consumed" asks for nothing the header has not
  already said.

Three readings that were written into this file as engine limits and are
not ones. They are recorded here because the docstrings asserting them
were believed for a while.

* **A creature-type pool is `c.is_kind`.** `Target` carries no `kind` and
  does not need to: the body asks, and skips the targets the card does not
  name. `Cast.kinds_of` is written for exactly this.
* **An aftereffect is `EffectExpired`.** The event carries `what` and a
  `why` -- `"saved"` for a hold shaken off, `"end of turn"` for a clocked
  one -- so "Aftereffect: ..." is a watcher on the hold this row laid,
  and the reason is what tells it apart from the creature dying.
* **A zone that answers whoever stands in it is `ZoneEntered`.** Both
  halves: an attack on entry, and a modifier taken back on `ZoneExited`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from combat_engine.engine import (
    AC,
    DAILY,
    EACH_CREATURE,
    EACH_OTHER,
    FORT,
    MINOR,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    YOU_OR_ONE_ALLY,
    ActionType,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    DamageApplied,
    DamageType,
    Dropped,
    Effect,
    EffectExpired,
    Gear,
    Hit,
    Keyword,
    Melee,
    Position,
    Ranged,
    SkillCheck,
    Square,
    Stats,
    TurnEnd,
    TurnStart,
    When,
    ZoneEntered,
    ZoneExited,
    get,
    power,
    query,
    spread,
)
from combat_engine.engine.components import Budget
from combat_engine.engine.zones import Zone

ITEM = "item"

#: "The alchemist chooses acid, cold, fire, lightning, or poison."
_ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.POISON,
)


def _element(c: Cast, *among: DamageType) -> DamageType:
    """The damage type an item was made with.

    Chosen when the item was crafted, and no column carries the answer, so
    it is asked of the decider each time the row runs rather than guessed
    at authoring time.
    """
    pool = list(among or _ELEMENTS)
    return c.choose(pool, "the item's damage type") or pool[0]


def _on_my_next_hit(c: Cast, fn: Callable[[Hit], None]) -> None:
    """"The next creature you hit with the coated weapon."

    `c.watch(once=True)` is the wrong tool: it spends itself on whichever
    `Hit` arrives first, including somebody else's, so the flag is kept
    here instead.
    """
    spent: list[bool] = []

    def seen(ev: Hit) -> None:
        if spent or ev.attacker != c.me:
            return
        spent.append(True)
        fn(ev)

    c.watch(Hit, seen, until=When.ENCOUNTER)


def _on_next_hit_on_me(c: Cast, fn: Callable[[Hit], None]) -> None:
    """"The next time a creature hits you."""
    spent: list[bool] = []

    def seen(ev: Hit) -> None:
        if spent or ev.target != c.me or ev.attacker == c.me:
            return
        spent.append(True)
        fn(ev)

    c.watch(Hit, seen, until=When.ENCOUNTER)


def _keyword_gate(*words: Keyword) -> Callable[[dict[str, Any]], bool]:
    """Gate a modifier on the keywords of the attack coming in."""

    def gate(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and any(w in row.keywords for w in words)

    return gate


ALCHEMICAL = "Alchemical Item"
CONSUMABLE = "Consumable"


def of_category(*wanted: str) -> Callable[[dict[str, Any]], bool]:
    """Gate a modifier on the **category** of the attack coming in.

    `_keyword_gate`'s sibling, one level out: that one asks what the
    incoming row is *keyworded*, this asks what kind of thing it came off.
    Four cards outside this file want it and none could ask --
    `hands.i476x1` is *"attack rolls with alchemical items"*,
    `arms.i468x1` is *"consumable alchemical item powers"*, and two feats
    turn on using one.

    `i476x1`'s own note recorded the gap and is worth quoting because it is
    exactly what was missing: *"nothing tells a `when=` gate that the power
    in the context belongs to an alchemical item. `item.category` is a
    column in `game.db`, `dsl.get` returns the declared row and not the
    item, and no reader in `query.py` bridges the two."* `block_categories`
    is that bridge now, keyed by block ref because `ctx["power"]` is a
    block.

    **Public, and it lives here**, because this is the file that owns the
    category -- the alternative was four rows in four files hand-rolling
    the same join, which is the synonym fault `content/CLAUDE.md` is
    about.

    Takes several categories because the cards distinguish `Consumable`
    from `Alchemical Item` and two of them mean either.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        return query.block_categories().get(ctx.get("power") or "", "") in wanted

    return gate


def _entry_of(ref: str) -> str:
    """This block's own item. `dsl.entry_of`, imported where it is used."""
    from combat_engine.engine.dsl import entry_of

    return entry_of(ref)


def _level_of(item: str) -> int:
    """An item's level -- the rung it is bought at, which is its lowest.

    `item_step` holds one row per rung, so the level a card means by *"a
    level 5 item"* is the minimum. Read here rather than written down,
    because two cards in this file gate on it and a copied number is a
    number that goes stale on a rebuild.

    A very large number for an item the table does not price, so a level
    gate **refuses** rather than letting an unpriced item through.
    """
    from combat_engine.db import game

    row = game().execute(
        "SELECT MIN(level) AS lvl FROM item_step WHERE ref = ?", (item,)
    ).fetchone()
    if row is None or row["lvl"] is None:
        return 99
    return int(row["lvl"])


def _carried_alchemical(c: Cast) -> list[str]:
    """The alchemical items on this creature's person, by entry ref.

    **The thing three rows in this file said did not exist.** Each
    carried a note that *"nothing enumerates the items a character
    carries"* -- true while `Gear.worn` held slot names and nothing else
    did. `#1233` made `Gear.carried` a list of entry refs and deals two
    per character.

    Filtered to the category, because every card here means an
    *alchemical* item rather than any consumable, and ordered as carried
    so a pick is reproducible from the hand.
    """
    from combat_engine.engine.components import Gear

    gear = c.world.get(c.me, Gear)
    if gear is None:
        return []
    cats = query.block_categories()
    out = []
    for item in gear.carried:
        block = _block_of(c, item)
        if block and cats.get(block, "") == ALCHEMICAL:
            out.append(item)
    return out


def _block_of(c: Cast, item: str) -> str:
    """The first row of that item the creature actually knows.

    `Powers.known` is what `dsl.use` can fire, so a block absent from it
    is not a thing this character can be made to use -- which is why the
    lookup goes through the creature rather than through `item_block`.
    """
    from combat_engine.engine.components import Powers

    powers = c.world.get(c.me, Powers)
    if powers is None:
        return ""
    return next(
        (r for r in powers.known if _entry_of(r) == item), ""
    )


def _free_near(c: Cast, of: int | None = None) -> Square | None:
    """An unoccupied square beside somebody, for "an adjacent square"."""
    pos = c.world.get(c.me if of is None else of, Position)
    if pos is None:
        return None
    for sq in sorted(spread({pos.square}, 1)):
        if sq != pos.square and c.world.grid.occupant(sq) is None:
            return sq
    return None


def _square_of(c: Cast, who: int) -> Square | None:
    pos = c.world.get(who, Position)
    return None if pos is None else pos.square


def _after(c: Cast, held: Effect | None, fn: Callable[[], None]) -> None:
    """"Aftereffect: ..." -- what a hold pays out once it lets go.

    `Effect.on_end` is handed no reason and fires for every ending there
    is, including the creature dying. `EffectExpired` carries the reason,
    and `Effects` writes exactly three that mean the hold ran its course:
    `"saved"` for a save-ends one shaken off, and `"start of turn"` or
    `"end of turn"` for a clocked one reaching its boundary. Death,
    "removed", "encounter over" and a deliberate `c.end_effect` are all
    endings the printed word does not cover, which is why the reasons are
    listed rather than negated.

    Armed on the encounter rather than on the hold, because an effect's
    own subscriptions are torn down before it announces its end.
    """
    if held is None:
        return
    tag = str(held)
    owner = held.owner
    ran_out = ("saved", "start of turn", "end of turn")

    def ended(ev: EffectExpired) -> None:
        if ev.actor == owner and ev.what == tag and ev.why in ran_out:
            fn()

    c.watch(EffectExpired, ended, until=When.ENCOUNTER, on=owner,
            label=f"{c.ref} aftereffect")


def _while_in(
    c: Cast,
    zone: int,
    area: Iterable[Square],
    give: Callable[[int], Effect | None],
    *,
    until: When,
) -> None:
    """Hold something on whoever stands in a zone, and take it back.

    `Cast` has `grants_in`, `resist_in`, `cover_in` and
    `ignores_difficult_in` on exactly this shape and no way to reach the
    private helper under them, so the geometry is kept here. Whoever is
    already inside when the zone is laid gets it too, since the printed
    line is about being there rather than about arriving.
    """
    held: dict[int, Effect] = {}

    def take(who: int) -> None:
        got = held.pop(who, None)
        if got is not None:
            c.end_effect(got, why="left the zone")

    def offer(who: int) -> None:
        if who in held:
            return
        got = give(who)
        if got is not None:
            held[who] = got

    def entered(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            offer(ev.actor)

    def exited(ev: ZoneExited) -> None:
        if ev.zone == zone:
            take(ev.actor)

    for who in c.in_squares(area):
        offer(who)
    c.watch(ZoneEntered, entered, until=until, label=f"{c.ref} in")
    c.watch(ZoneExited, exited, until=until, label=f"{c.ref} out")


def _obscured(c: Cast, zone: int, area: Iterable[Square], *, until: When) -> None:
    """"All squares within the zone are lightly obscured."

    Concealment for whoever stands in it. Not `c.zone(blocks_sight=True)`:
    that is the *totally* obscured reading, it is terrain rather than a
    thing the creature carries, and it blinds both sides.
    """
    _while_in(c, zone, area, lambda who: c.conceal(on=who, until=until),
              until=until)


def _in_zone(c: Cast, zone: int, who: int) -> bool:
    return who in c.world.zones.occupants(zone)


def _weeding(c: Cast, kind: str, bonus: int = 10) -> None:
    """A burst that clears one sort of creature and leaves a zone doing it.

    The zone is laid on `c.first`; its watchers are armed after, because
    `Zones._spawn` refreshes on creation and so the creatures caught by
    the burst have already announced their `ZoneEntered` by then -- arming
    first would attack each of them twice.
    """
    area = c.area()
    if c.first:
        zone = c.zone(area, until=When.ENCOUNTER)

        def bite(who: int) -> None:
            if c.is_kind(kind, on=who) and c.attack(bonus, FORT, on=who):
                c.slide(2, on=who, anchor=c.origin)

        def walked_in(ev: ZoneEntered) -> None:
            if ev.zone == zone:
                bite(ev.actor)

        def woke_in_it(ev: TurnStart) -> None:
            if not ev.ghost and _in_zone(c, zone, ev.actor):
                bite(ev.actor)

        c.watch(ZoneEntered, walked_in, until=When.ENCOUNTER)
        c.watch(TurnStart, woke_in_it, until=When.ENCOUNTER)
    if c.is_kind(kind) and c.strike():
        c.slide(2, anchor=c.origin)


# -- level 1 ----------------------------------------------------------------


@power("i1564p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(3), target=ONE_CREATURE, keywords=[Keyword.RADIANT],
       attack=Attack(vs=REF, printed=4))
def i1564p1(c: Cast) -> None:
    """"One undead creature or demon" is a pool the body draws. `Target`
    carries no creature type and does not need to: `c.kinds_of` reads the
    stat block's type line and its keywords, so "demon" is asked the same
    way "undead" is, and anything else the decider aims this at is left
    alone."""
    if not (c.is_kind("undead") or c.is_kind("demon")):
        return
    if c.strike():
        c.damage("1d10", dtype=DamageType.RADIANT)


@power("i3309p1", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.VARIES],
       attack=Attack(vs=REF, printed=4))
def i3309p1(c: Cast) -> None:
    dtype = _element(c)
    if c.strike():
        c.damage("1d6", dtype=dtype)
    else:
        c.half_damage("1d6", dtype=dtype)


@power("i3314p1", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i3314p1(c: Cast) -> None:
    """An impression of a key in wet plaster."""


@power("i3323p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i3323p1(c: Cast) -> None:
    """Poison taken out of a meal, on a one-minute clock."""


@power("i3482p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET)
def i3482p1(c: Cast) -> None:
    """Bright light in a 5-square radius.

    **"Light only" was the whole docstring and it stopped being true**
    (#686).

    "The light lasts up to 4 hours" is past this engine's horizon, so it
    holds for the encounter -- the same substitution `c.contract` documents
    for a disease stage and `cf:artificer-f0s0` for an extended rest."""
    c.light(5, on=c.me, until=When.ENCOUNTER)


@power("i470p1", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE, keywords=[Keyword.ACID],
       attack=Attack(vs=REF, printed=4))
def i470p1(c: Cast) -> None:
    """"5/10" is a normal range and a long one; `Ranged` carries the
    normal range and the long-range penalty is the engine's business."""
    if c.strike():
        c.damage("1d10", dtype=DamageType.ACID)
        c.ongoing(5, DamageType.ACID)
    else:
        c.half_damage("1d10", dtype=DamageType.ACID)


@power("i471p1", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.FIRE], attack=Attack(vs=REF, printed=4))
def i471p1(c: Cast) -> None:
    if c.strike():
        c.damage("1d6", dtype=DamageType.FIRE)
    else:
        c.half_damage("1d6", dtype=DamageType.FIRE)


@power("i472p1", level=1, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE, keywords=[Keyword.COLD],
       attack=Attack(vs=REF, printed=4))
def i472p1(c: Cast) -> None:
    if c.strike():
        c.damage("1d10", dtype=DamageType.COLD)
        c.slowed(until=When.EONT)
    else:
        c.half_damage("1d10", dtype=DamageType.COLD)


@power("i521p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i521p1(c: Cast) -> None:
    """"Against poisons" is the keywords of the row that laid the hold,
    which the save context carries.

    "From a source of 10th level or lower" is the other half, and the gate
    is not handed the world -- but it does not need to be, because `c` is
    in scope and `ctx["effect"]` is the `Effect` itself, whose `source` is
    the creature that laid it. Its level is read off `Stats` the way every
    other row that wants a level reads it.

    The keyword is tested first and short-circuits, which is what keeps
    this safe on the death-save context in `turns.py`: that one carries an
    empty `keywords` and no `effect` at all, so the `.get` is never
    reached. An unknown source counts as *not* under the cap rather than
    over it -- the wrong default here would pay the bonus against every
    poison in the game, which is more than the card prints, not less.

    Level 11 and level 21 raise the cap to 20 and 30. Those are rungs of
    the ladder, and a rung is a column."""
    cap = 10

    def weak_poison(ctx: dict[str, Any]) -> bool:
        if Keyword.POISON not in ctx["keywords"]:
            return False
        effect = ctx.get("effect")
        source = getattr(effect, "source", None)
        stats = c.world.get(source, Stats) if source is not None else None
        return stats is not None and stats.level <= cap

    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, when=weak_poison)


@power("i898p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=YOU_OR_ONE_ALLY)
def i898p1(c: Cast) -> None:
    """`YOU_OR_ONE_ALLY` is one target out of the caster and the allies
    together, which is "you or an adjacent ally" exactly. The source's level
    is not a gate the save can ask."""
    if c.save(against="blinded"):
        return
    c.save(against="deafened")


@power("i899p1", level=1, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i899p1(c: Cast) -> None:
    """A cubic square of water made safe to drink."""


# -- level 2 ----------------------------------------------------------------


@power("i2014p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2014p1(c: Cast) -> None:
    """Low-light vision until the end of your next turn."""
    c.low_light(until=When.EONT)


@power("i2099p1", level=2, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(3), target=ONE_CREATURE,
       attack=Attack(vs=REF, printed=5))
def i2099p1(c: Cast) -> None:
    """Both halves are sayable and neither was written.

    The pool is five type words, which is `c.is_kind` five times.

    "The target doesn't benefit from resistances" is `c.resistances` --
    which reads back what the creature shrugs off, by type -- and then a
    **negative** `c.resist` for each, which is the printed "the target
    loses resist 10 to fire" and stays arithmetic where a positive one
    takes the highest. It strips for everybody rather than for the
    thrower, which is what the card says; the hold puts back exactly what
    it took when it lapses."""
    if not any(c.is_kind(w) for w in
               ("aberrant", "elemental", "fey", "immortal", "undead")):
        return
    if not c.strike():
        return
    c.damage("1d8")
    victim = c.target
    for dtype, amount in c.resistances(on=victim).items():
        c.resist(-amount, dtype, on=victim, until=When.EONT)


@power("i2820p1", level=2, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       attack=Attack(vs=REF, printed=5))
def i2820p1(c: Cast) -> None:
    """"At which point the creature is then slowed" is an aftereffect off
    a clocked hold rather than off a save, and `EffectExpired` announces
    both -- see `_after`."""
    if not c.strike():
        return
    victim = c.target
    held = c.immobilized(until=When.EONT)
    _after(c, held, lambda: c.slowed(on=victim, until=When.EOTNT))


@power("i3480p1", level=2, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i3480p1(c: Cast) -> None:
    """Ink that glows by firelight, for a day."""


# -- level 3 ----------------------------------------------------------------


@power("i1113p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE, keywords=[Keyword.FIRE],
       attack=Attack(vs=REF, printed=6))
def i1113p1(c: Cast) -> None:
    if c.strike():
        c.ongoing(5, DamageType.FIRE)


@power("i1299p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=NO_TARGET)
def i1299p1(c: Cast) -> None:
    """All four printed clauses are written.

    **The zone clause was three times stronger than the card and all three
    were silent.** `c.conjurations()` is every zone, aura and conjuration
    **on the whole board** -- `within=0` is "anywhere", which is the
    default -- so the loop here rolled one attack per standing effect in
    the fight and destroyed every one it beat. The card says "any fire
    zone **in the area**". So:

    * **In the area.** `Zone.squares` intersected with `c.area()`. There is
      no reader for another row's zone geometry, so this goes through
      `c.world.get(thing, Zone)`, which is how the wizard and fighter zone
      rows already reach a zone they are holding.
    * **Fire.** Nothing on `Zone` says what element it is, so this asks the
      row that laid it: `Zone.label` defaults to the maker's own ref, which
      `get` resolves to a header carrying `Keyword.FIRE`. `hindering_type`
      is the second door, for a zone that burns without the keyword. A
      zone whose label is not a ref falls through and is left alone, which
      is the safe direction: this row destroys things.
    * **Not an aura.** An aura *is* a `Zone` -- `Zone.aura` is its radius
      and `Zones.refresh` re-cuts the squares as the owner walks -- so the
      old loop was paying the aura clause as well, by permanently
      destroying what the card only switches off. Auras are skipped here
      and belong to the marker below.

    **"Natural fires in the area are extinguished" is written**, and the
    old note did not mention it. A fire the room came with is `Scenery`,
    `c.scenery("fire")` is the pool and `c.douse` is the verb -- "the other
    half of `c.grow`: a fire that is put out is gone", which is exactly
    "extinguished" and in the right direction. No attack and no roll: the
    card does not ask for one on this line.

    **`c.suppress_aura()` is written now, and here is what it had to
    be.** The clause is "the target's fire aura is deactivated and can't
    be reactivated until the end of the target's next turn" -- a
    suspension on **somebody else's** aura, and none of the three things
    that look like it would do:

    * `c.resize_aura` and `c.my_aura` both resolve through
      `self.my_aura(label)`, which is the **caster's own** aura. Neither
      can name a target's.
    * `c.dispel` is the opposite direction: it destroys the zone and
      unwinds every hold its maker laid, and nothing puts it back. A
      monster aura is armed once by `Encounter.start`, so destroying it is
      permanent -- strictly stronger than a card that gives it back next
      turn.
    * `c.aura` only makes a new one, at a radius this row does not know.

    So it is a suspension and not a teardown. `Zone.asleep` is the lever
    and it is reversible by construction: an aura's footprint is
    recomputed from its owner on every `Zones.refresh`, so clearing the
    flag draws it again. A sleeping region gets no squares at all, which
    is what "deactivated" comes to for every reader, and everybody
    standing in it is announced out of it so a row paying "while you are
    in the aura" stops.

    **"Can't be reactivated" turned out to be the duration rather than a
    second lock.** Nothing here lets a creature re-light its own aura
    mid-fight -- an aura is armed once -- so the only thing that could
    bring it back is the hold ending, and `When.EOTNT` is when the card
    says. A lock on top would be a second mechanism for one fact. That is
    the one thing this note had wrong about the shape of the gap. #1516.

    **And the row now reads SILENT on the audit board, which is the
    instrument and not the row.** Proven: on `audit.board` seed 1 the
    body douses the fire standing at the burst's edge and announces
    `i1299p1: 13 is put out`. `c.douse` emits only a `Note`, and `Note` is
    deliberately outside `DID_SOMETHING` -- it carries no `by`, and over a
    300-row sample 13 rows were credited by one alone and 11 of those did
    nothing. The green this row used to show came from the over-reach
    above: the board's two zones are labelled `audit:setup zone` and
    `audit:setup foe zone`, neither is fire, neither is an aura and
    **neither is inside the burst**, so every attack and dispel it was
    credited for was work the card does not license. `c.douse` wanting a
    second, attributable event is the same shape as the fix `c.restore_use`
    and `c.expend_row` got, and it is engine work, not a row's."""
    area = c.area()
    for who in c.in_squares(area):
        c.save(on=who, bonus=2, against="fire")
    for fire in c.scenery("fire"):
        sq = _square_of(c, fire)
        if sq is not None and sq in area:
            c.douse(on=fire)
    def is_fire(zone: Zone) -> bool:
        """Is this region a fire one? Factored out for the two loops.

        `Zone` carries no element, so this asks the row that laid it:
        `Zone.label` defaults to the maker's own ref, which `get`
        resolves to a header carrying `Keyword.FIRE`. `hindering_type` is
        the second door, for a region that burns without the keyword. A
        label that is not a ref falls through and is left alone, which is
        the safe direction -- this row destroys things.
        """
        if zone.hindering_type == DamageType.FIRE.value:
            return True
        made = get(zone.label)
        return made is not None and Keyword.FIRE in made.keywords

    for thing in c.conjurations():
        zone = c.world.get(thing, Zone)
        if zone is None or zone.aura is not None:
            continue
        if not zone.squares & area:
            continue
        if not is_fire(zone):
            continue
        owner = c.made_by(thing)
        if owner is None or owner == c.me:
            continue
        if c.attack(6, REF, on=owner):
            c.dispel(thing)

    # **The aura clause, which used to be the dropped one.** "You make an
    # attack against any creature with a fire aura in the area: +6 vs.
    # Reflex; on a hit, the target's fire aura is deactivated and can't be
    # reactivated until the end of the target's next turn."
    #
    # `c.suppress_aura` is the verb and `Zone.asleep` the lever: the
    # region keeps existing and gets no squares, so it is switched off
    # rather than destroyed. `c.dispel` above is the other clause and is
    # the right verb for it -- that one says "the zone is destroyed" --
    # and using it here would have been permanent, since a monster aura
    # is armed once by `Encounter.start`. #1516.
    #
    # `zone.owner` rather than `c.made_by`: an aura belongs to the
    # creature it hangs on, which is the creature the card attacks.
    for thing in c.conjurations():
        halo = c.world.get(thing, Zone)
        if halo is None or not halo.aura:
            continue
        if not halo.squares & area:
            continue
        if not is_fire(halo):
            continue
        owner = halo.owner
        if not owner or owner == c.me:
            continue
        if c.attack(6, REF, on=owner):
            c.suppress_aura(
                on=owner, until=When.EOTNT,
                which=lambda z, _it=halo: z is _it,
            )


@power("i1403p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF,
       )
def i1403p1(c: Cast) -> None:
    """`c.ignore_resistance(insubstantial=True)` is the printed clause, and
    the old docstring here said it did not exist.

    It is a property of the attacker, so it is laid `on=c.me` and gated on
    the one creature, which is what "when determining damage for the
    attack" narrows to. `Hit` is announced before the body deals its
    damage, so a hold taken here is read by the blow that triggered it."""

    def coated(ev: Hit) -> None:
        victim = ev.target
        if not c.is_kind("undead", on=victim):
            return
        if not c.is_(Condition.INSUBSTANTIAL, on=victim):
            return
        if c.attack(6, FORT, on=victim):
            c.ignore_resistance(
                insubstantial=True, on=c.me, until=When.EOT,
                when=lambda ctx: ctx["target"] == victim,
            )

    c.apply_poison(coated)


@power("i1530p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       out_of_combat=True)
def i1530p1(c: Cast) -> None:
    """Poison in a meal. Deliberately inert: the attack is made on
    whoever eats it, against a Perception check, and no creature on a
    board eats anything. There is no combat clause here to write."""


@power("i1551p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.HEALING],
       out_of_combat=True)
def i1551p1(c: Cast) -> None:
    """The extra hit points are paid at the end of a short rest, which is
    not a moment an encounter has."""


@power("i2539p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i2539p1(c: Cast) -> None:
    """The secondary attack fires on the next hit made with the coated
    weapon. The card offers a weapon or a piece of ammunition; the row
    takes the weapon, which is one of the two printed answers."""

    def coated(ev: Hit) -> None:
        if c.attack(6, FORT, on=ev.target):
            c.slowed(on=ev.target, until=When.SAVE_ENDS)

    c.apply_poison(coated)


@power("i2854p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       attack=Attack(vs=REF, printed=6))
def i2854p1(c: Cast) -> None:
    """"Cannot move more than 3 squares from the space it occupies when it
    is hit" is a tether, not a stop -- `c.immobilized` and `c.no_walk` are
    both too much.

    No anchor argument: the body runs on the hit, so where the target
    stands *is* "the space it occupies when it is hit", and that is the
    default. `save ends` is also the default, so the radius is the only
    thing this row has to say.
    """
    if c.strike():
        c.leash(3)


@power("i3093p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1), target=YOU_OR_ONE_ALLY, keywords=[Keyword.HEALING])
def i3093p1(c: Cast) -> None:
    """`SurgeSpent` is announced after the surge has paid out, so the
    extra hit points are simply healed on top of it."""
    from combat_engine.engine import SurgeSpent

    who = c.target if c.target is not None else c.me
    spent: list[bool] = []

    def seen(ev: SurgeSpent) -> None:
        if spent or ev.actor != who:
            return
        spent.append(True)
        c.heal(5, on=who)

    c.watch(SurgeSpent, seen, until=When.ENCOUNTER)


@power("i3311p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3311p1(c: Cast) -> None:
    """`c.deals` rewrites what the wielder's weapon attacks come out as,
    which is the whole printed line."""
    c.deals(_element(c), on=c.me, until=When.EONT)


@power("i3313p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=NO_TARGET, keywords=[Keyword.ZONE],
       )
def i3313p1(c: Cast) -> None:
    """A zone armed by a damage type nobody has dealt yet.

    A zone carries no trigger of its own, but a watcher outlives the body
    and can ask whether the creature that was hurt is standing in it, so
    the arming is `DamageApplied` and nothing else is needed.

    "Attacks against creatures in the zone gain +2 to damage rolls that
    include the triggering type" is `c.vulnerable` on the occupants: it is
    the same arithmetic aimed from the other end, and `c.grants_in` --
    which pays whoever stands inside -- is the wrong way round for a line
    that pays whoever is shooting in.

    The save penalty reads `ctx["dtypes"]`, which the saving-throw context
    carries for exactly this: "against ongoing damage **of that type**".

    Everything lasts until the end of the triggering creature's next turn,
    so the clock is one `When.EOTNT` hold on that creature and the rest
    hang off its ending."""
    area = c.area()
    zone = c.zone(area, until=When.ENCOUNTER)
    armed: list[bool] = []
    hot = (DamageType.COLD, DamageType.FIRE, DamageType.LIGHTNING,
           DamageType.RADIANT, DamageType.THUNDER)

    def burnt(ev: DamageApplied) -> None:
        if armed or not _in_zone(c, zone, ev.target):
            return
        types = ev.dtypes or (ev.dtype,)
        dtype = next((t for t in types if t in hot), None)
        if dtype is None:
            return
        armed.append(True)
        clock = c.effect(f"{c.ref} charged", until=When.EOTNT, on=ev.target)
        laid: list[Effect] = []
        for who in c.world.zones.occupants(zone):
            laid += [e for e in (
                c.vulnerable(2, dtype, on=who, until=When.ENCOUNTER),
                c.penalty(
                    "save", 2, on=who, until=When.ENCOUNTER,
                    when=lambda ctx, d=dtype: ctx["ongoing"] and d in ctx["dtypes"],
                ),
            ) if e is not None]

        def done() -> None:
            for eff in laid:
                c.end_effect(eff, why="the zone went out")
            c.world.zones.end(zone, "the zone went out")

        if clock is None:
            done()
        else:
            clock.on_end.append(done)

    c.watch(DamageApplied, burnt, until=When.ENCOUNTER)


@power("i3315p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       attack=Attack(vs=REF, printed=6))
def i3315p1(c: Cast) -> None:
    """"Effect: The item is consumed" is printed as a clause of its own
    here and buys nothing over the header: `usage=DAILY` is one use and
    using the row spends it, so there is no second spending left to say.
    `c.expend_row` is the other sentence -- spending a *different* row's
    use as a price -- and would double-charge this one."""
    if c.strike():
        c.slowed(until=When.SAVE_ENDS)


@power("i3315p2", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i3315p2(c: Cast) -> None:
    """Two objects glued together, and a Strength check to part them."""


@power("i473p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.LIGHTNING], attack=Attack(vs=REF, printed=6))
def i473p1(c: Cast) -> None:
    if c.strike():
        c.damage("1d6", dtype=DamageType.LIGHTNING)
        c.penalty("attack", 1, until=When.SONT)


@power("i687p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       attack=Attack(vs=FORT, printed=6))
def i687p1(c: Cast) -> None:
    """"The target treats all nonadjacent creatures as having concealment"
    is concealment pointed the wrong way, and what concealment *does* is a
    -2 on whoever is swinging at it. Aimed back at the target and gated on
    the reach, that is the printed sentence and not an approximation of
    it: the attack context carries `target`, so "nonadjacent" is asked of
    the board at the moment of the swing.

    "Creatures that do not rely on sight are immune" is written now:
    `c.has_sense` asks the target whether it sees without eyes, and such a
    creature takes nothing from a cloud of dust."""
    if not c.strike():
        return
    victim = c.target
    if c.has_sense("blindsight", on=victim) or c.has_sense("tremorsense", on=victim):
        return
    c.penalty(
        "attack", 2, on=victim, until=When.EONT,
        when=lambda ctx: not c.adjacent_to(victim, ctx["target"]),
    )


@power("i715p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i715p1(c: Cast) -> None:

    def coated(ev: Hit) -> None:
        if c.attack(6, FORT, on=ev.target):
            c.ongoing(5, DamageType.POISON, on=ev.target)

    c.apply_poison(coated)


@power("i803p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=YOU_OR_ONE_ALLY)
def i803p1(c: Cast) -> None:
    c.save(against="fear")


@power("i959p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i959p1(c: Cast) -> None:
    """The armour answers the next blow that lands on it, and the weaker
    hold that follows the first being shaken off is `_after`.

    "(save ends both)" is one saving throw and `c.penalty` lays one hold
    per call, so the aftereffect hangs on the first of the two: one of
    them ending is the moment the card is talking about, and hanging it on
    both would pay twice."""

    def struck(ev: Hit) -> None:
        attacker = ev.attacker
        if not c.attack(6, REF, on=attacker):
            return
        held = c.penalty("attack", 1, on=attacker, until=When.SAVE_ENDS)
        c.penalty("damage", 2, on=attacker, until=When.SAVE_ENDS)
        _after(c, held, lambda: c.penalty(
            "damage", 2, on=attacker, until=When.SAVE_ENDS))

    _on_next_hit_on_me(c, struck)


# -- level 4 ----------------------------------------------------------------


@power("i1134p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(2), target=ONE_CREATURE, keywords=[Keyword.POISON],
       attack=Attack(vs=FORT, printed=7))
def i1134p1(c: Cast) -> None:
    """"A -2 penalty to defenses" is four penalties: the engine has no
    word that means all of them at once."""
    if c.strike():
        for defence in (AC, FORT, REF, WILL):
            c.penalty(defence, 2, until=When.SAVE_ENDS)
        c.penalty("skill:perception", 5, until=When.SAVE_ENDS)


@power("i1243p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(2), target=ONE_CREATURE, keywords=[Keyword.POISON],
       attack=Attack(vs=FORT, printed=7))
def i1243p1(c: Cast) -> None:
    """The aftereffect is `_after` off the blinding, which is a clocked hold
    rather than a save-ends one.

    The sight clause is written: a creature that sees without eyes is not
    blinded, and takes the aftereffect as its initial effect instead -- which
    is both halves of the printed exemption, not just the immunity."""
    if not c.strike():
        return
    victim = c.target
    eyeless = (c.has_sense("blindsight", on=victim)
               or c.has_sense("tremorsense", on=victim))
    if eyeless:
        c.penalty("attack", 2, on=victim, until=When.SAVE_ENDS)
        return
    held = c.blinded(until=When.EONT)
    _after(c, held, lambda: c.penalty(
        "attack", 2, on=victim, until=When.SAVE_ENDS))


@power("i1482p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(1), target=EACH_OTHER, keywords=[Keyword.ZONE],
       attack=Attack(vs=FORT, printed=10),
       )
def i1482p1(c: Cast) -> None:
    """Both halves were called missing and neither is.

    "Targets plants only" is `c.is_kind`, asked of each creature the burst
    covers.

    "Plants that move into an affected square or begin their turn in an
    affected square are subject to the same attack" is the zone's standing
    bite: `ZoneEntered` for the first half and `TurnStart` for the second,
    which is the pair every "enters or starts its turn in" line needs. The
    watchers outlive the body, so the zone goes on biting for the whole
    encounter."""
    _weeding(c, "plant")


@power("i1752p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i1752p1(c: Cast) -> None:
    """A lock destroyed on a Thievery check that replaces your own."""


@power("i2174p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(10), target=ONE_CREATURE,
       attack=Attack(vs=FORT, printed=7))
def i2174p1(c: Cast) -> None:
    if c.strike():
        c.vulnerable(5, DamageType.THUNDER, until=When.EONT)


@power("i2728p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2728p1(c: Cast) -> None:
    """The printed immediate interrupt "occurs automatically", so it is
    armed here rather than declared: a row cannot be both the minor action
    that readies it and the interrupt that spends it."""
    spent: list[bool] = []

    def struck(ev: Hit) -> None:
        row = get(ev.power)
        hot = row is not None and (
            Keyword.THUNDER in row.keywords or Keyword.LIGHTNING in row.keywords
        )
        if spent or ev.target != c.me or not hot:
            return
        spent.append(True)
        c.resist(5, DamageType.THUNDER, on=c.me, until=When.EONT)
        c.resist(5, DamageType.LIGHTNING, on=c.me, until=When.EONT)

    c.watch(Hit, struck, until=When.ENCOUNTER)


@power("i2851p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2851p1(c: Cast) -> None:
    """The printed Requirement names a crossbow; the item was dealt to
    whoever is holding it, so the group is not checked, as everywhere else
    in the item tree."""
    c.bonus("range", 2, on=c.me, until=When.ENCOUNTER, once=True)
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, once=True)


@power("i2930p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.ZONE],
       out_of_combat=True)
def i2930p1(c: Cast) -> None:
    """A tracking bonus laid over five squares, on an hour's clock."""


@power("i3310p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(2), target=ONE_CREATURE, keywords=[Keyword.POISON],
       attack=Attack(vs=WILL, printed=7))
def i3310p1(c: Cast) -> None:
    """The Insight penalty and "is not aware of the attack" are both
    narrative; the daze is the whole of the combat clause."""
    if c.strike():
        c.dazed(until=When.EONT)


def _against_suffocation(ctx: dict[str, Any]) -> bool:
    """An Endurance check made **to avoid suffocation**, and not any other.

    `engine/suffocation.py` is the printed in-fight rule (`#1115`) and rolls
    with `purpose="suffocation"`, so an ordinary Endurance check reads `""`
    and the bonus stands down. Same gate as `i589p1`'s `_holding_breath`.
    """
    return ctx.get("purpose") == "suffocation"


@power("i3478p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3478p1(c: Cast) -> None:
    """A +5 to Endurance against suffocation, which something rolls now.

    **This said "and nothing else" and was right when written.** `#1115`
    built `engine/suffocation.py` -- DMG p159's DC 20 at the end of a turn
    in a round the creature took damage -- and it rolls with
    `purpose="suffocation"`, so there is a check for the bonus to narrow
    against. The row was declared inert on a premise that expired and
    carried no marker, so nothing could report it.

    **`out_of_combat` had to go**, and `audit.py` is what said so: the
    flag means the row is **inert on a board** and the audit checks it,
    reporting *"N declared out of combat, N of them silent on a board as
    claimed"*. A row laying a standing bonus is not silent. Whether the AI
    should ever spend a minor action on it is a *policy* question --
    `expect.expected` prices it at 0 damage -- not a declaration one.

    `kind="item"`, because the card says *"item bonus"* -- and that is
    load-bearing rather than bookkeeping: two item bonuses do not stack, so
    the kind is what stops a second air flask doubling it.

    The Level 14 and 24 steps are out of scope, as elsewhere in this file.
    """
    c.bonus("skill:endurance", 5, kind="item", on=c.me,
            until=When.ENCOUNTER, when=_against_suffocation)


@power("i633p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(1), target=EACH_OTHER, keywords=[Keyword.ZONE],
       attack=Attack(vs=FORT, printed=10),
       )
def i633p1(c: Cast) -> None:
    """As i1482p1, for beasts rather than plants."""
    _weeding(c, "beast")


@power("i682p1", level=4, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET,
       keywords=[Keyword.COLD, Keyword.FIRE, Keyword.LIGHTNING],
       )
def i682p1(c: Cast) -> None:
    """A patch that answers whoever walks onto it.

    Not `c.hazard`, which was the old reading and is a looser one: a
    hazard burns whoever *starts a turn* there as well, and it burns
    without rolling. The card prints one immediate reaction on entering
    and an attack roll for it, which is a `ZoneEntered` watcher and
    `c.attack` -- and once the attack is written out by hand the condition
    each variant adds costs nothing, which is what the marker was for.

    Each variant is its own dice as well as its own type."""
    sq = _free_near(c)
    if sq is None:
        return
    dtype = _element(c, DamageType.FIRE, DamageType.COLD, DamageType.LIGHTNING)
    zone = c.zone({sq}, until=When.ENCOUNTER)

    def stepped_on(ev: ZoneEntered) -> None:
        if ev.zone != zone or not c.attack(7, REF, on=ev.actor):
            return
        if dtype is DamageType.FIRE:
            c.damage("2d8", dtype=dtype, on=ev.actor)
            return
        c.damage("1d8", dtype=dtype, on=ev.actor)
        if dtype is DamageType.COLD:
            c.immobilized(on=ev.actor, until=When.SOTNT)
        else:
            c.grants_advantage(on=ev.actor, until=When.EOTNT, to="team")

    c.watch(ZoneEntered, stepped_on, until=When.ENCOUNTER)


@power("i891p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1), target=ONE_ALLY)
def i891p1(c: Cast) -> None:
    """"Even if it does not normally allow a saving throw" is not askable:
    `c.save` rolls against a save-ends hold and there is nothing else for
    it to roll against."""
    if c.save(against="dazed"):
        return
    c.save(against="stunned")


@power("i925p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1), target=NO_TARGET, keywords=[Keyword.FIRE])
def i925p1(c: Cast) -> None:
    """A bomb on a fuse of up to six rounds.

    "Nothing schedules a power to go off later" was the old reading and it
    is not so: `c.watch(TurnStart)` outlives the body and is a clock, the
    fuse is a counter in its closure, and `c.roll` is the d6 the card asks
    for each round. A delayed power is a watcher that counts.

    **"If the bomb is hit by an attack it also explodes" is written now,
    and the old note was wrong that nothing can be aimed at it.**
    `c.wall(hp=)` spawns a `Barrier` carrying `Health` and a `Position`, so
    it is a legitimate target, and `c.barrier` hands the entity back from
    the zone. `solid=False` keeps the square out of `Grid.blocking`, which
    matters: a bomb is not a wall and must not stop anybody walking past
    it. "The same defenses as its user" is the user's own `Defenses`
    copied over the nothing-defences `c.wall` gives a wall.

    One square, so the body moves with the bomb: `c.move_zone` carries the
    zone and the `Position` is set alongside it, because the barrier is its
    own entity and the zone mover does not reach it.

    **In the caster's own space the bomb has no body**, which is a reading
    and not a gap: a square already holds a creature, so there is nothing
    for the bomb to be aimed at separately from the person standing on it.
    The adjacent square is preferred, which is what the row already did.
    """
    here = _free_near(c) or _square_of(c, c.me)
    if here is None:
        return
    at = [here]
    fuse = [c.world.decide(c.me, "amount", list(range(1, 7)),
                           f"{c.ref}: rounds before it goes off")]
    hold: list[Effect] = []
    spent: list[bool] = []

    # **The wall's defences are deliberately zero and stay that way.** This
    # copied the caster's onto the bomb's body, which undoes the thing
    # `c.wall` sets them for -- `cast.py`'s comment there says it outright:
    # "Attacks against it hit automatically, which is a defence of nothing
    # rather than a special case in the attack." A thrown bomb sitting in a
    # square is hit by anyone who swings at it, and giving it the thrower's
    # AC made it as hard to break as the thrower. #825.
    zone = c.wall(1, at=here, hp=1, solid=False, until=When.ENCOUNTER)
    body = c.barrier(zone) if zone else None

    def detonate() -> None:
        if spent:
            return
        spent.append(True)
        for who in c.in_squares(spread({at[0]}, 1)):
            if c.attack(7, REF, on=who):
                c.damage("1d10", dtype=DamageType.FIRE, on=who)
        if zone:
            c.world.zones.end(zone, "the bomb went off")
        if hold:
            c.end_effect(hold[0], why="the bomb went off")

    def rolls_to(to: Square) -> None:
        at[0] = to
        if body is None or not zone:
            return
        c.move_zone(zone, 1, to=to)
        spot = c.world.get(body, Position)
        if spot is not None:
            spot.square = to
            spot.spans = frozenset({to})

    def tick(ev: TurnStart) -> None:
        if ev.actor != c.me or ev.ghost:
            return
        near = sorted(sq for sq in spread({at[0]}, 1) if sq != at[0])
        rolls_to(c.choose(near, f"{c.ref}: where the bomb rolls") or at[0])
        fuse[0] -= 1
        if fuse[0] <= 0 or c.roll(6) == 6:
            detonate()

    def struck(ev: Hit) -> None:
        if body is not None and ev.target == body:
            detonate()

    hold.append(c.watch(TurnStart, tick, until=When.ENCOUNTER))
    c.watch(Hit, struck, until=When.ENCOUNTER)


# -- level 5 ----------------------------------------------------------------


@power("i1622p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i1622p1(c: Cast) -> None:

    def coated(ev: Hit) -> None:
        if c.attack(8, REF, on=ev.target):
            c.vulnerable(5, DamageType.FIRE, on=ev.target,
                         until=When.SAVE_ENDS)

    c.apply_poison(coated)


@power("i1753p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1753p1(c: Cast) -> None:
    """The attack context carries the power, so "against attacks made by
    diseases" is a keyword gate rather than a dropped clause."""
    c.bonus(FORT, 2, on=c.me, until=When.ENCOUNTER,
            when=_keyword_gate(Keyword.DISEASE))


@power("i2370p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       attack=Attack(vs=REF, printed=8))
def i2370p1(c: Cast) -> None:
    """"A target wearing metal armor" is `Gear.armour`, which every
    character carries and which half the feat tree already reads -- chain,
    scale and plate are the three metal weights in `chargen.ARMOUR`.

    "Or that has a metallic body" is the same question asked of something
    with no wardrobe, and `c.is_kind("construct")` is where a stat block
    says it. Neither is an engine gap; the old docstring said nothing
    reports what a creature is wearing, and something does."""
    if not c.strike():
        return
    gear = c.world.get(c.target, Gear)
    metal = gear is not None and gear.armour in ("chain", "scale", "plate")
    if metal or c.is_kind("construct"):
        c.penalty(AC, 1, until=When.ENCOUNTER)


@power("i2883p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.THUNDER], attack=Attack(vs=FORT, printed=8))
def i2883p1(c: Cast) -> None:
    if c.strike():
        c.damage("1d4", dtype=DamageType.THUNDER)
        c.push(1, anchor=c.origin)
        c.condition(Condition.DEAFENED, until=When.SAVE_ENDS)


@power("i3014p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       out_of_combat=True)
def i3014p1(c: Cast) -> None:
    """Poison in a meal, and the attack it makes is 1d6 hours later.
    Deliberately inert: nothing of it lands inside a fight."""


@power("i3312p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       keywords=[Keyword.NECROTIC, Keyword.POISON],
       attack=Attack(vs=FORT, printed=8))
def i3312p1(c: Cast) -> None:
    """The secondary burst is armed off `Dropped`, which names the
    creature that fell and is the only announcement of it. The weaker
    burn that follows the first being shaken off is `_after`."""
    if not c.strike():
        return
    victim = c.target
    burn = c.ongoing(5, DamageType.POISON)
    _after(c, burn, lambda: c.ongoing(1, DamageType.POISON, on=victim))

    def fell(ev: Dropped) -> None:
        if ev.actor != victim:
            return
        here = _square_of(c, victim)
        if here is None:
            return
        for who in c.in_squares(spread({here}, 1)):
            if who != victim and c.attack(8, REF, on=who):
                c.damage("1d8", dtype=DamageType.NECROTIC, on=who)

    c.watch(Dropped, fell, until=When.ENCOUNTER)


@power("i3316p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.ZONE], attack=Attack(vs=FORT, printed=8))
def i3316p1(c: Cast) -> None:
    """"Each creature at least partially submerged in water" is
    `c.terrain("aquatic")`, which is a property of the encounter rather
    than of a square -- and that is enough, because nobody is submerged in
    a dry fight. A card that only works on water doing nothing on land is
    the printed behaviour, not an approximation of it.

    "If no creatures are in the zone, water in the zone turns to solid
    ice": solid ice is not difficult going, so the same call lays the zone
    both ways and the occupancy decides which."""
    if not c.terrain("aquatic"):
        return
    if c.first:
        area = c.area()
        c.zone(area, difficult=bool(c.in_squares(area)), until=When.ENCOUNTER)
    if c.strike():
        c.immobilized(until=When.EOTNT)


#: The printed category a crystal's payload must come from.
_VOLATILE = "Alchemical Item"


def _volatile_beside(c: Cast) -> str:
    """The block of a carried alchemical item the crystal may set off.

    *"A volatile alchemical item that the crystal will activate. The
    level of that item must be the same as or lower than the crystal's
    level."* So the pool is `Gear.carried` narrowed to that category and
    that level, and **both levels are read** from `item.base_level`
    rather than written here -- the crystal's own included, so a reprint
    at another level needs no edit.

    Offered through `c.choose`, because the card has the **wielder**
    place the item and a dealt character carries two. `""` when it is
    carrying nothing that qualifies, which is a real outcome rather than
    a failure: the trap then flashes and sets nothing off.

    Returns the item's **block** ref and not the item's, because that is
    what `dsl.use` takes. #1548.
    """
    from combat_engine.db import game
    from combat_engine.engine.dsl import REGISTRY

    gear = c.world.get(c.me, Gear)
    held = list(getattr(gear, "carried", ()) or ()) if gear else []
    if not held:
        return ""
    con = game()
    # **`c._my_item`, which is the tree's one derivation of "the item
    # this row belongs to"** -- every block of one item gives the same
    # answer, so a Power and a Property read one level. `c.enhancement`
    # and `c.gains_property(mine=)` read the same property, and its own
    # docstring says why a second copy is wrong: two questions that only
    # look like one.
    mine = con.execute(
        "SELECT base_level FROM item WHERE ref = ?", (c._my_item,)
    ).fetchone()
    ceiling = int(mine["base_level"] or 0) if mine else 0
    options: list[str] = []
    for ref in held:
        row = con.execute(
            "SELECT category, base_level FROM item WHERE ref = ?", (ref,)
        ).fetchone()
        if row is None or (row["category"] or "") != _VOLATILE:
            continue
        if int(row["base_level"] or 0) > ceiling:
            continue
        options += [b["ref"] for b in con.execute(
            "SELECT ref FROM item_block WHERE item_ref = ? ORDER BY idx",
            (ref,),
        ) if b["ref"] in REGISTRY]
    if not options:
        return ""
    picked = c.choose(sorted(options), f"{c.ref}: which item to set off")
    return str(picked or "")


@power("i3320p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, keywords=[Keyword.ZONE])
def i3320p1(c: Cast) -> None:
    """Re-aimed twice, and the row plays. The missing clause is an
    inventory, not a slot.

    **Re-marked off `c.stored_row()`, which now exists and does not help.**
    The slot landed in #720 and this row still cannot be finished: the card
    has the wielder place *"a volatile alchemical item"* beside the crystal,
    and nothing records which items a character carries. `Gear.worn` holds
    **slot names** -- `alchemical`, `armor`, `neck`, `weapon` -- not refs,
    so there is no set to choose the second item from and nothing to put in
    the slot.

    **Re-pointed, and it is not the same gap as the trap-kit rows'.** Those
    want adventuring gear, which the ETL never imported at all. An
    alchemical item is different: `game.db` carries **75** of them, in a
    category of their own, so the refs exist and a list could hold them.
    What does not happen is anybody being given one -- `chargen.loadout`
    mentions neither "consumable" nor "alchemical" anywhere, so a dealt
    character carries weapons, armour and a shield and no expendables. The
    candidate set is empty for want of a dealer, not for want of a field.
    #877.

    The delay is not the gap -- `c.watch(TurnEnd)` counting one turn is
    "at the end of your next turn", the same clock i925p1 uses -- so the
    crystal lays its zone and the zone goes out on the first creature to
    walk in, which is the whole of the printed trap.

    What is missing is the payload: the card has the wielder put a second
    alchemical item down with the crystal and nothing records which, so
    there is no ref for `c.use_power` to set off. That is the gap i3324p1
    names and the same one.

    **Written, and the premise expired: a dealt character carries them
    now.** Every paragraph above is about one thing -- *"nothing records
    which items a character carries"*, *"nobody being given one"*,
    *"`chargen.loadout` mentions neither consumable nor alchemical"* --
    and `Gear.carried` is that record. `chargen._stock_consumables`
    fills it and `chargen.deal_consumables` is its public half, which
    `story.Party.of` pins onto a sheet so a party holds the same
    potions all day.

    Measured on this row's own audit board: the wielder carries
    `['i3316', 'i2564']`, the first of which is an **Alchemical Item**
    at the crystal's own level. So the candidate set is no longer empty
    and the payload has a ref.

    The pool is the printed one: a carried item of that category whose
    level is *"the same as or lower than the crystal's"*. Both levels
    are read from `item.base_level` rather than written down -- 56 of
    the 75 alchemical items qualify at this crystal's level and all 56
    carry a declared block, so there is always something to set off.

    `dsl.use` sets it off, which `powers/monk/level_2.py` and
    `powers/seeker/level_6.py` already do from a body. Spent through
    `c.choose` because the card has the **wielder** place it, and a
    character may be carrying two. #1548."""
    sq = _free_near(c) or _square_of(c, c.me)
    if sq is None:
        return
    mine = [False]
    payload = _volatile_beside(c)

    def armed(ev: TurnEnd) -> None:
        if ev.actor != c.me or ev.ghost:
            return
        if not mine[0]:
            mine[0] = True
            return
        area = spread({sq}, 1)
        zone = c.zone(area, until=When.ENCOUNTER)

        def walked_in(e: ZoneEntered) -> None:
            if e.zone != zone:
                return
            c.world.zones.end(zone, "the crystal flashed")
            # **The payload, and `dsl.use` rather than a verb of its
            # own.** `powers/monk/level_2.py` and
            # `powers/seeker/level_6.py` already set a row off this way
            # from a body. The wielder is the user because the card gives
            # the item no actor of its own and the crystal is not a
            # creature.
            if payload:
                from combat_engine.engine.dsl import use

                use(c.world, c.me, payload)

        c.watch(ZoneEntered, walked_in, until=When.ENCOUNTER)

    # `once` is "fire once and do something": the turn it merely counts
    # changes nothing and does not spend the hold, the turn it lays the
    # zone does.
    c.watch(TurnEnd, armed, until=When.ENCOUNTER, once=True)


@power("i3479p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.POISON], attack=Attack(vs=FORT, printed=8))
def i3479p1(c: Cast) -> None:
    """**The bar is real now, and the marker is gone.**

    It said nothing takes one kind of action away, and `Budget.standard` is
    that: `Encounter.can_spend` reads the slot, so zeroing it at the top of
    the victim's turn is exactly "cannot take a standard action" -- not
    dazed, which leaves one action of any kind, and not `Condition.SHAPED`,
    whose rules say the same thing under a label that would read wrongly on
    a poisoned creature. `m193a3` already writes a `Budget` field from
    content for the mirror-image reason.

    Stamped on `TurnStart` and not once: `_begin` refreshes the budget and
    *then* emits the event, so anything set before the turn is overwritten.
    The labelled hold stays, because it is what the aftereffect hangs on --
    `_after` fires when it ends."""
    if not c.strike():
        return
    victim = c.target
    held = c.effect(f"{c.ref} cannot take a standard action", until=When.EONT)

    def barred(ev: TurnStart) -> None:
        if ev.ghost or ev.actor != victim:
            return
        budget = c.world.get(victim, Budget)
        if budget is not None:
            budget.standard = 0

    c.watch(TurnStart, barred, until=When.EONT, on=victim, label=c.ref)
    _after(c, held, lambda: c.slowed(on=victim, until=When.EOTNT))


@power("i446p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.ACID, Keyword.FIRE],
       attack=Attack(vs=REF, printed=8))
def i446p1(c: Cast) -> None:
    if c.strike():
        c.damage("1d6", dtype=DamageType.FIRE)
        c.ongoing(2, DamageType.ACID)


@power("i469p1", level=5, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF,
       )
def i469p1(c: Cast) -> None:
    """**Written, and the old marker's premise was false in both halves.**

    It said `todo=("chargen.ammunition()",)` -- refused in play, because
    "nothing holds a group of ammunition" and because silver "is a
    material a base weapon does not record and nothing reads". Measured:

    * **A dealt character is handed ammunition.** `Gear.quiver` holds
      `Ammo(ref, kind, plus, count)` and `chargen._stock_quiver` fills it
      with mundane pieces for every launcher the character owns, so a
      dealt character with a crossbow walks onto the board with bolts in
      hand. `engine/ammunition.fired_with` then says which shot came from
      which piece. So the symbol this row waited on names a dealer that
      already deals.
    * **Silver is a weapon property and has been since `c.gains_property`
      landed.** Three rows in the item tree print the same sentence and
      write it the same way, and fifteen monster traits read it back
      through `regeneration(unless_struck_by=)`. The second paragraph of
      the old note had already been overtaken; the first had never been
      measured.

    **`held=True`'s other door is what this row needs rather than
    `c.my_weapon`.** This is an oil, not a weapon block, so `_my_item` is
    an alchemical item and `c.my_weapon()` returns None -- which is the
    trap `c.gains_property`'s own docstring names. The pick goes through
    `c.choose` over what is in hand, because the card says "your weapon",
    one of them, and a character can be holding two.

    **The card offers two answers and the row takes the weapon**, which is
    this file's own stated judgement and `c.apply_poison`'s, written into
    both docstrings rather than invented here: a printed "A or B" answered
    with A is one of the printed readings, where answering it with a
    blanket is an approximation of neither.

    So the marker is `dropped=`, and the gap moves one layer -- **twice,
    and the second time is why the symbol changed.**

    The first reading was *"a piece of ammunition cannot carry a weapon
    property"*: `Ammo` has four fields (`ref`, `kind`, `plus`, `count`)
    and no `properties`, and the reader is on the wrong side of it too --
    `struck_by_property` resolves through `c.weapon_of`, which returns the
    launcher, never the piece that was loosed. All of
    `c.gains_property`'s selectors name weapons, so a sixth naming the
    quiver looked like the fix and `c.gains_property(ammunition=)` was the
    symbol.

    **That field would be unreadable, which is the finding.** A shot
    identifies its piece by ref: `ammunition.nock` returns `piece.ref` and
    `resolve` stamps it as `ev.ammo`, which `ammunition.fired_with` then
    matches. **Mundane ammunition has `ref=""`** --
    `chargen._stock_quiver` builds `Ammo(ref="", kind=kind,
    count=MUNDANE)` -- so `ev.ammo` is empty for every shot from the very
    stack this oil is applied to, and `fired_with` opens with
    `bool(item)`. A property laid on that stack could never be matched to
    a shot.

    And `kind` is not the missing key either, which is what makes this a
    design question rather than a line: the card treats **one group** --
    30 arrows out of the 50 a character carries -- so oiling a group must
    not silver the rest. What is wanted is an identity for a *stack*, so
    a split group can be loosed and recognised. `#1437` holds it, and
    the marker names that rather than the field, because a `properties`
    field landing first would read as unblocking this row and would not.

    No clock, for the reason the three siblings lay it with none: the
    write goes onto the per-character `Gear.weapons` copy and the world is
    fresh each encounter, so "until the end of the encounter" needs no
    rung to expire on.

    Not modelled and not marked: "can be applied to nonmagical weapons and
    to magic weapons of 14th level or lower" is a restriction on *applying
    the oil*, which happens before a fight. `Weapon` carries no level, and
    a creature fights with what it already has, so the sentence has no
    reading on a board."""
    # **The ammunition half is written now, and `#1437` is what made it
    # writable.** The card is *"your weapon **or** one group of
    # ammunition (30 arrows, 10 crossbow bolts, 20 sling bullets, or 5
    # shuriken)"*, and this row used to take the weapon and drop the rest
    # -- one of the two printed readings, which is this file's stated
    # judgement for an "A or B" that cannot be asked.
    #
    # It can be asked now: `ammunition.split` carves the printed group
    # out of the fifty plain pieces `MUNDANE` deals, `Ammo.tag` gives the
    # carved stack an identity, `nock` reports that tag on `ev.ammo`, and
    # `Cast.struck_by_property` asks the stack that fired. So both arms
    # of the printed "or" are offerable and the choice is the player's,
    # which is what the card says.
    #
    # **Shuriken are not here and that is the card's own shape**, not an
    # omission: `ammunition.FIRES` maps a *launcher* to what it fires --
    # bow, crossbow, sling -- and a shuriken is thrown by hand, which
    # `ammunition.hurl` spends rather than `nock`. The printed group size
    # is listed for it anyway, so it is written down below for whoever
    # gives thrown weapons a stack.
    from combat_engine.engine import ammunition as _ammo

    weapons = list(c.held(on=c.me))
    # The printed group per launcher. Not derived: these are four
    # different numbers the card states outright.
    sizes = {"bow": 30, "crossbow": 10, "sling": 20}
    launchers = [w for w in weapons if w.group in sizes]
    options: list[object] = [*weapons, *[("group", w) for w in launchers]]
    picked = c.choose(options, f"{c.ref}: what to coat")
    if picked is None:
        return
    if isinstance(picked, tuple):
        _kind, launcher = picked
        tag = _ammo.split(c.world, c.me, launcher.group,
                          sizes[launcher.group])
        if tag:
            c.gains_property("silvered", ammunition=tag, on=c.me)
        return
    c.gains_property("silvered", ref=picked.ref, on=c.me)


# -- level 6 ----------------------------------------------------------------


@power("i1456p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i1456p1(c: Cast) -> None:
    """Poison in a meal, on a one-minute fuse and paying out an hour of
    unconsciousness. Deliberately inert: both clocks are longer than any
    fight and the eating is not an action a board has."""


@power("i2540p1", level=6, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 5), target=NO_TARGET, keywords=[Keyword.ZONE])
def i2540p1(c: Cast) -> None:
    """Lightly obscured is concealment for whoever stands in it, which
    `_obscured` hangs on the zone's geometry."""
    area = c.area()
    _obscured(c, c.zone(area, until=When.EONT), area, until=When.EONT)


@power("i3321p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i3321p1(c: Cast) -> None:
    """A silk strand that becomes a rope and then nothing."""


# -- level 8 ----------------------------------------------------------------


@power("i1311p1", level=8, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(1), target=EACH_OTHER, keywords=[Keyword.ZONE],
       attack=Attack(vs=FORT, printed=10),
       )
def i1311p1(c: Cast) -> None:
    """The free Stealth check is `c.hide(from_=)`, which is what being
    hidden from one enemy is. The smoke is the zone and `_obscured` is the
    light obscuring of it.

    **Written: the immunity was never a gap.** The marker said blindsight
    and tremorsense are not senses the board keeps. They are -- both are
    granted as `Mods` keys with working ranges, `query.sees_in` answers for
    either, and `c.has_sense` asks after one on somebody *else*, which is
    the direction this clause needs. "Creatures that do not rely on sight
    to detect other creatures" is those two, asked per target, so the
    smoke still obscures and only the hiding is skipped."""
    if c.first:
        area = c.area()
        _obscured(c, c.zone(area, until=When.EONT), area, until=When.EONT)
    if c.strike() and c.target is not None:
        if c.has_sense("blindsight", on=c.target) or c.has_sense(
            "tremorsense", on=c.target
        ):
            return
        c.hide(from_=c.target, until=When.EOT)


@power("i1691p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1691p1(c: Cast) -> None:
    """Two watchers, because the printed line is two: the first hit charges
    the weapon, and every hit after that until the end of the next turn
    gets the free attack."""

    def charged(ev: Hit) -> None:

        def while_charged(later: Hit) -> None:
            if later.attacker != c.me:
                return
            was = _square_of(c, later.target)
            if c.attack(11, FORT, on=later.target):
                c.push(1, on=later.target)
                if was is not None:
                    c.shift(1, to=was)

        while_charged(ev)
        c.watch(Hit, while_charged, until=When.EONT)

    _on_my_next_hit(c, charged)


@power("i2382p1", level=8, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=YOU_OR_ONE_ALLY)
def i2382p1(c: Cast) -> None:
    """A **replacement**, not a bonus: "use this modifier instead of your
    normal check modifiers".

    **No new verb was needed, and the marker's premise was the near-miss
    list rather than the arithmetic.** It is true that `c.boost_check`
    *adds* -- but it adds to a `SkillCheck` whose `bonus` has already been
    summed, because `skills.check` runs `finish` as the resolve callback
    and only then builds its `CheckResult` from the event. So answering in
    the default after-window with `14 - ev.bonus` leaves `bonus` at
    exactly 14 and `total` at `natural + 14`, which is the printed
    sentence and not an approximation of it. `c.boost_check(ev=)` then
    re-derives `bonus`, `total` and `success` on that same object.
    `powers/skills/athletics.py`'s `p13690` does the same arithmetic for
    the same reason.

    The other two near-misses stay near-misses: `c.replace_roll` replaces
    the **die face** and leaves every modifier standing, and
    `c.substitute_check` swaps **which skill** is rolled.

    Narrowed to the printed circumstance, which is `purpose="escape"` --
    stamped by `escape.attempt` and kept by `skills.check` -- and that one
    gate covers both of the card's DCs, a restraint's printed number and a
    grabber's Reflex, because `escape.attempt` is the one path that rolls
    either.

    **The skill half is deliberately not gated**, though the card says
    Acrobatics. `escape._best` picks between acrobatics and athletics by
    raw modifier and cannot see this override, so gating on the word would
    make the item inert for every character whose athletics is higher --
    an engine artefact deciding whether a printed clause pays. The wider
    reading is the lesser error and is the same judgement the row's
    `"escape"` key already carried."""
    who = c.target
    if who is None:
        return

    def instead(ev: SkillCheck) -> None:
        if ev.actor != who or getattr(ev, "purpose", "") != "escape":
            return
        c.boost_check(14 - ev.bonus, ev=ev)

    c.watch(SkillCheck, instead, until=When.ENCOUNTER, on=who)


@power("i2568p1", level=8, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i2568p1(c: Cast) -> None:
    """Two objects glued together and a DC 29 Strength check to part
    them."""


#: *"That forced movement increases by 1 square."* Named beside the
#: penalty below because both are printed numbers of this one card.
_I3318_STRETCH = 1
#: The printed penalty on a throw to avoid entering hindering terrain.
#: Named rather than inline because the gate below reads the label and
#: the two belong together. #1545.
_I3318_PENALTY = 2


@power("i3318p1", level=8, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=NO_TARGET, keywords=[Keyword.ZONE])
def i3318p1(c: Cast) -> None:
    """The zone answers whoever walks in. Two things were wrong with how
    it did it, and the marker named a parameter that already exists.

    **The -2 is out of the body.** The card gives it to "saving throws
    **to avoid entering hindering terrain**", one narrow printed throw,
    and the old line laid `c.penalty("save", 2)` with no gate and
    `until=When.ENCOUNTER` -- every saving throw that creature makes for
    the rest of the fight, carried out of the zone with it. Worse, it was
    laid one statement **before** this row's own prone throw, and
    `c.save(bare=True)` reads the `"save"` modifiers through `c.total`, so
    the penalty applied to the card's own save and the zone knocked down
    creatures the card lets up. Measured over 400 boards: the row's own
    throw failed **219 times with the line and 185 without**, 54.8%
    against 46.2%, which is the two faces of a d20 the `>= 10` in
    `c.save`'s bare branch gives away. And a probe reading the `"save"`
    key off a creature that had walked in and out read **-2** with the
    line and **0** without, so it was leaving the zone with it.

    **That throw exists now, so the -2 is written.** `movement`'s
    `_into_hindering` is the printed rule, read off DMG page 43: *"Targets
    forced into hindering terrain receive a saving throw immediately
    before entering the unsafe square they are forced into. Success
    leaves the target prone at the edge of the square before entering the
    unsafe square."* It is announced as `SavingThrow(against="hindering
    terrain", when_="edge")`, so this card's penalty is a `"save"`
    modifier gated on that label and reaches **only** that throw -- which
    is the narrowing the old line could not make and is why it used to
    sit on every save the creature rolled. `#1545`.

    **The last clause is written, and the marker named the wrong side of
    it.** That note read: *"what the context does not carry is where the
    shove ends ... a `"forcing"` modifier is no use either, because it is
    laid on whoever does the shoving and a zone does not know in advance
    who that will be."* Both halves are right and they argue against the
    symbol the row was asking for: `c.forces(destination=)` puts the
    answer on the shover, and the question is about the **destination**,
    which is the zone's own business exactly as `hindering` is.

    So it is `Zone.extends_forced`, read by `movement.forced`, which
    grows the shove's budget **once** and only on an entry -- a creature
    already in the region and shoved further along it is not being moved
    *into* anything, which is the same reading of "enters" `i3320p1`
    turns on. Two overlapping zones give the larger rather than the sum,
    for the reason `Zone.extra_cost` takes the larger of two prices.

    `c.extend_move(destination=)` is still open and is a different want:
    a creature's **own** move, on two feats.

    **"A creature on the ground" is checked now.** `query.on_the_ground`
    is the reader five target lines ask for -- height and movement mode
    together, so a hoverer at height 0 is not touching the floor -- and
    without it this zone tripped fliers. **Height is the half that bites
    here, not the mode**: `Movement.using` is already back to `""` by the
    time `ZoneEntered` is announced, so `airborne` can never be true at
    this event and only the altitude distinguishes the two. Proven on 40
    boards each: a creature at height 0 walking in has the row roll it a
    saving throw **40 times**, one at height 3 **0 times**, counted off
    `SavingThrow.granted_via` so the falls a drop causes cannot be
    mistaken for the row's."""
    zone = c.zone(c.area(), until=When.ENCOUNTER,
                  extends_forced=_I3318_STRETCH)

    def entered(ev: ZoneEntered) -> None:
        if ev.zone != zone or not query.on_the_ground(c.world, ev.actor):
            return
        if not c.save(on=ev.actor, bare=True):
            c.prone(on=ev.actor)

    c.watch(ZoneEntered, entered, until=When.ENCOUNTER)
    # **The printed -2, on the creatures the card names and the one throw
    # it is about.** Two narrowings, and the old line had neither.
    #
    # *"**Creatures in the zone** take a -2 penalty to saving throws to
    # avoid entering hindering terrain."* So it is `c.grants_in`, which
    # runs on the geometry and ends when the creature leaves -- the old
    # line was a plain `c.penalty` that left the zone with whoever had
    # been in it. `side="any"` because the sentence names creatures and
    # not a side.
    #
    # And the throw exists now: `movement._into_hindering`, DMG p43,
    # announced as `SavingThrow(against="hindering terrain")` with
    # `label="hindering"` in its modifier context. Gated on that label,
    # so it reaches that throw and nothing else -- where the old line sat
    # on every save for the rest of the fight, including this row's own
    # prone throw. #1545.
    c.grants_in(zone, "save", -_I3318_PENALTY, side="any",
                kind="item",
                when=lambda ctx: ctx.get("label") == "hindering")


@power("i896p1", level=8, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBlast(3), target=EACH_OTHER,
       keywords=[Keyword.POISON], attack=Attack(vs=REF, printed=11))
def i896p1(c: Cast) -> None:
    """"Targets plants" is `c.is_kind`.

    "You remove any difficult terrain created by flora within the area" is
    `c.floor`, which is the one verb that *takes away* rough going rather
    than adding it -- the old docstring said the blast had no hold on it.
    The map underneath is untouched and comes back when the overlay
    lapses, so it is laid for the encounter."""
    if c.first:
        c.floor(c.area(), until=When.ENCOUNTER, sustain=None)
    if not c.is_kind("plant"):
        return
    if c.strike():
        c.damage("1d4", dtype=DamageType.POISON)
        c.ongoing(5, DamageType.POISON)


# -- level 9 ----------------------------------------------------------------


@power("i1412p1", level=9, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.ZONE], attack=Attack(vs=FORT, printed=12))
def i1412p1(c: Cast) -> None:
    """The block carries the zone keyword and prints no zone."""
    if c.strike():
        c.dazed(until=When.SOTNT)
        c.slowed(until=When.SOTNT)


# -- level 10 ---------------------------------------------------------------


@power("i1470p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1470p1(c: Cast) -> None:
    """**Written: blindsight is a sense the board keeps.**

    `c.blindsight` grants it as a `Mods` key with a range and
    `query.sees_in` answers for it, so `c.has_sense("blindsight", on=foe)`
    is the printed "creatures that see using blindsight" asked of each
    enemy. `c.invisible(to=foe)` is unseen by one creature and not by
    everybody, which is the narrowing this card prints; its default
    duration is already the printed "until the start of your next turn".

    It does nothing against an enemy without the sense, which is the card
    being odd rather than the row being wrong -- the oil hides you from the
    one thing ordinary concealment does not."""
    for foe in c.enemies():
        if c.has_sense("blindsight", on=foe):
            c.invisible(to=foe, on=c.me, until=When.SONT)


@power("i1671p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       attack=Attack(vs=FORT, printed=13))
def i1671p1(c: Cast) -> None:
    if c.strike():
        c.dazed(until=When.EONT)


@power("i1681p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1681p1(c: Cast) -> None:
    """"19-20" is one square of crit range. The weapon groups the card
    names are not checked: the oil was dealt to whoever is holding it."""
    c.bonus("crit_range", 1, on=c.me, until=When.EONT)


@power("i2591p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i2591p1(c: Cast) -> None:

    def coated(ev: Hit) -> None:
        if c.attack(13, FORT, on=ev.target):
            c.weakened(on=ev.target, until=When.EONT)

    c.apply_poison(coated)


@power("i2958p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_ALLY)
def i2958p1(c: Cast) -> None:
    """The mundane-agent clause is the only combat one: a creature glued
    down gets its save at once. Which agent held it is not recorded, so
    any immobilisation is shaken off."""
    c.save(against="immobilized")


@power("i3319p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i3319p1(c: Cast) -> None:
    """Five hundred pounds taken off an object's weight."""


@power("i3322p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=AreaBurst(1, 10), target=NO_TARGET, keywords=[Keyword.ZONE])
def i3322p1(c: Cast) -> None:
    """A zone of lightly obscured squares and nothing else."""
    area = c.area()
    _obscured(c, c.zone(area, until=When.ENCOUNTER), area,
              until=When.ENCOUNTER)


@power("i3324x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3324x1(c: Cast) -> None:
    """**Written: the other item exists now.**

    This row's own note named the blocker exactly -- *"nothing enumerates
    the items a character carries. `Gear.worn` is a set of **slot
    names**, so the candidate set for the link is empty on every
    board."* `#1233` made `Gear.carried` a list of entry refs and deals
    two per character, so the candidate set is no longer empty.

    `c.store_row(ref, by=entry_of(c.ref))` keys the link on this item,
    which is what `i3324p1` reads back. The level gate is the card's --
    *"the level of the linked item must be the same as or lower than the
    level of the i3324"* -- read off `item_step` rather than written
    down, and this item is level 10, which is the top of the heroic
    alchemical range -- so **the gate cannot refuse anything today**,
    exactly as `waist.i467p1`'s does: every declared alchemical item is
    level 1 to 10. Kept because it is a correct reading of a printed
    condition and the paragon import is what would make it bite, and
    said here rather than left for somebody to find a dead branch.

    **"In hand or in an adjacent square" is read as carried.** The engine
    has one notion of having a thing on you and none of an item lying in
    a square, so the narrower half of that phrase is not expressible --
    said rather than left as a missing clause.

    **The link has somewhere to live now; what is missing is the other
    item.**

    `c.store_row(ref)` landed in #720 -- an item can remember a second
    item's row, which is what this was marked for. It is still unwritable,
    one step further on: the card links to *"another alchemical item in
    hand or in an adjacent square"*, and nothing enumerates the items a
    character carries. `Gear.worn` is a set of **slot names**, so the
    candidate set for the link is empty on every board. Re-marked at the
    real blocker rather than left on a symbol that now exists.

    Confirmed and left: no consumable or alchemical item carries an
    `enh_to`, and `chargen.treasure` draws on `ac`, `attack_damage` and
    `defences` only, so the dealer cannot reach one. `#1233` holds the
    ruling this waits on -- see `i3320p1` for the measurement."""
    mine = _entry_of(c.ref)
    ours = _level_of(mine)
    for item in _carried_alchemical(c):
        if _level_of(item) > ours:
            continue
        block = _block_of(c, item)
        if block:
            c.store_row(block, by=mine)
            return


@power("i3324p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET)
def i3324p1(c: Cast) -> None:
    """**Written: `c.use_stored` is what this was waiting for.**

    The note below is right that `c.stored_row()` landed in `#720` and
    gave the link a place to live -- and that was never enough, because
    **nothing fired what was stored**. `#1233` built `c.use_stored`, and
    the other half of the wait (`i3324x1` having a second item to link
    to) is closed by `Gear.carried`.

    *"You do not need line of effect, but you must be within 1 mile"* is
    one clause the board cannot fail: every square on it is inside a
    mile, and line of effect is not consulted because nothing here aims.
    So the remote half is true by construction rather than unwritten.

    **`on=c.me`, and this docstring argued the opposite.** It said *"`on=`
    is not needed ... the inner use is aimed at the caster, which is what
    `use_stored` defaults to"*. Every clause of that is wrong:
    `use_stored` resolves `on` through `Cast._who`, which returns
    `self.target`, and a `NO_TARGET` row has none -- so `who is None` and
    the verb returned False before reading the slot. The row fired, did
    nothing, and said so to nobody. `lint.py`'s `NO_TARGET` check named it
    on the first wide run after it was written.

    `by=` really does read the holder, which is what made the wrong claim
    plausible: the *key* needs no target, but the creature to use the
    stored row **as** does. The two sibling callers are `target=SELF`, so
    their bare calls resolve to the caster and are correct -- which is why
    this was the only one of the three that lint named."""
    c.use_stored(by=_entry_of(c.ref), on=c.me)


@power("i3481p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=NO_TARGET, keywords=[Keyword.ACID],
       out_of_combat=True)
def i3481p1(c: Cast) -> None:
    """Forty acid damage to a stone wall, five minutes later. Walls the
    board carries are raised by a power and have no five-minute clock."""
