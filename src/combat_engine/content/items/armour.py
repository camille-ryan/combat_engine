"""Armour-slot magic items, heroic tier: their Properties and their Powers.

Nothing here declares a suit of armour. The ladder, the enhancement bonus,
the price and the base-item restriction are columns in `game.db`, and the
enhancement reaches the defence as a `Mod` laid by `engine/equipment.py` --
so an item whose whole printed content is "+N AC" has no block at all.

Three judgements run through the file.

* **`kind="enhancement"` is spoken for on AC.** `equipment._defence_mods`
  writes the armour's own plus as an `enhancement` mod, and two of a kind
  do not stack, so a second one here would silently eat the armour. Every
  AC bonus below is `item`, `power` or untyped, as the card prints it.
* **The damage context carries `target`, `power`, `opportunity`, `charge`,
  `dtype` and `crit` -- and no attacker.** `Cast.resist`'s docstring
  promises `source`; `resolve.deal_damage` does not build it. So "resist 5
  against damage from swarms" and "resistance against attacks by your oath
  target" cannot be gated and are marked, not approximated.
* **The saving-throw context is `actor`, `effect`, `label`, `conditions`,
  `ongoing`, `dtype`, `keywords`, `when_` and `granted_via`.** That is
  enough for "against ongoing necrotic damage" (the effect carries its
  burn), for "against effects that daze, dominate or stun" (it carries its
  conditions) and for "against fear effects" too: `durations.keywords_of`
  reads the keywords back off the label, which is the ref of the row that
  laid the hold.

  The last two were added by #671 and #672 and this list did not mention
  them, which is why `i2494x1` sat refused in play. **`when_` says which
  throw this is** -- `"end"` for the ordinary one, `"early"` for one moved
  or granted, and `"edge"` for `falling.catches_itself`, the save against
  being forced over a drop. A clause naming one kind of throw is a gate on
  that word and nothing narrower is needed.

Two absences this file asserted and no longer has. **`c.escape(on=,
bonus=)` exists**, `escape.attempt` makes a real check, and it sums an
`"escape"` modifier key off the struggling creature -- five blocks below lay
one and `i1111p1` calls the verb, so "an escape attempt is not modelled at
all, no action, no check" was being contradicted by the rows under it.
"The ongoing damage ends", which used to be marked beside it, is `_burn_on`
plus `c.end_effect`: the burn lives on the hold, so having the hold is
having the number and the way to end it.

**And a death save reads `c.bonus("save", ...)` now.** This said it was
rolled with `bonus=0`, which was true and was fixed: `turns._death_saves`
sums the modifier with `label="death"` in its context, so a standing bonus
reaches it and is gated on that word rather than helping every throw. The
three blocks that print one still ride the `SavingThrow` read-back, which
is how the two blocks that bargain over a *later* throw are written -- the
throw is announced before it is acted on, so its answer can be changed.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.content.monsters.level_11.skirmishers_sc import _through_them
from combat_engine.content.powers.avenger.oath import oath_target
from combat_engine.content.powers.druid.forms import in_beast_form
from combat_engine.dc import dc
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    FREE,
    INT,
    INTERRUPT,
    MELEE,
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
    Ability,
    ActionPointSpent,
    ActionType,
    Attack,
    AttackDeclared,
    AttackRolled,
    Augment,
    Cast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageApplied,
    DamageRolled,
    DamageType,
    Dropped,
    Effect,
    EffectApplied,
    EffectExpired,
    Healed,
    Hit,
    InitiativeRolled,
    Keyword,
    Melee,
    Miss,
    MoveEnd,
    MoveStart,
    OpportunityWindow,
    PowerResolved,
    Powers,
    PowerUsed,
    Ranged,
    Relation,
    RelationSet,
    SavingThrow,
    SecondWind,
    SkillCheck,
    SurgeSpent,
    TempHP,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    World,
    about_me,
    both,
    by_bull_rush,
    by_charge,
    by_keyword,
    by_me,
    by_melee,
    by_ranged,
    get,
    power,
    query,
    targets_me,
)
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.events import Bloodied, Event, ForcedMove
from combat_engine.engine.grid import spread
from combat_engine.engine.zones import Zone

ITEM = "item"

_ALL_DEFENCES = (AC, FORT, REF, WILL)

_RESIST_LIST = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.FORCE,
    DamageType.LIGHTNING,
    DamageType.NECROTIC,
    DamageType.POISON,
    DamageType.PSYCHIC,
    DamageType.THUNDER,
)


def _defences(c: Cast, value: int, **kw: Any) -> None:
    """"A bonus to all defences" is four modifiers; there is no key for
    the set, and writing one would not be read by `query.defence`."""
    for d in _ALL_DEFENCES:
        c.bonus(d, value, **kw)


def _item_dc(ref: str, band: str = "hard") -> int:
    """What a card means by "a hard DC of the item's level".

    The level is read off the declared row rather than written again here,
    so the number cannot drift from the header; `combat_engine.dc` is the
    printed table, read out of `rules_dc` and never derived. Level 1 for a
    ref that is somehow not declared, which is the gentlest DC the table
    holds rather than a refusal.
    """
    declared = get(ref)
    return dc(declared.level if declared is not None else 1, band)


def _shift_through(c: Cast, squares_: int) -> None:
    """A shift of a printed length that may cross occupied squares.

    `c.shift` cannot be told to do this, and the reason narrowed rather than
    went away. `share=True` on a bare `c.shift` was inert until #527 and now
    works -- but what it does is land *in* somebody's square, and this card
    says cross it. The waiver is at the stop as well as along the path, so a
    shared shift may end on top of a creature and this row must not.
    `movement.overrun` is the one op that walks through them,
    and `kind="shift"` is what keeps it a shift -- `step` opens no
    opportunity window for a kind in `movement._SAFE`. `_through_them` is
    the settled wrapper for the pair.

    The one thing it leaves out is `query.can_shift`, which `movement.shift`
    asks and `overrun` does not, so a creature barred from shifting is
    refused here instead.
    """
    if query.can_shift(c.world, c.me):
        _through_them(c, squares_, kind="shift")


def _foe(c: Cast) -> int | None:
    """The other creature in the event this row is answering.

    `Triggers._at` aims a single-target enemy row at `ev.attacker`, which
    is the wrong creature for half the shapes in this slot -- a row
    answering your own `Dropped` has no attacker at all. Reading the event
    is the only thing that is right every time.

    **`target` is last in the walk and used not to be.** On a `Hit` of the
    wearer's own the attacker *is* the wearer and is skipped, `Hit` carries
    neither `source` nor `actor`, and `c.target` is `None` on a `NO_TARGET`
    row -- so the clause acted on nobody. Attacker stays first, so a row
    answering a blow aimed *at* the wearer still names the striker, and the
    `who != c.me` guard is what makes appending this safe. This file has
    **24 call sites**, the most of the six copies. Proven on the `arms.py`
    copy, where seven rows went from emitting only `ItemPowerUsed` to
    landing their printed clause. #1407.
    """
    ev = c.trigger
    for name in ("attacker", "source", "actor", "target"):
        who = getattr(ev, name, None)
        if who is not None and who != c.me:
            return who
    return c.target


def _also_at_an_ally(c: Cast, attacker: int) -> bool:
    """Was the attack that rolled this damage aimed at an ally of mine too?

    "Targets you **and at least one of your allies**" is printed on the
    trigger of a row that answers `DamageRolled`, and that event carries
    `source`, `target` and `amount` and nothing about the use's other
    targets. The list is reachable all the same: `resolve.attack` hangs
    `among` -- everybody the one power use was aimed at -- on the
    `AttackRolled` it emits, and sets it **before** the emit, so the logged
    event carries it. A target's roll is announced before that target's own
    damage, so the nearest earlier roll by the same attacker at the same
    victim is this blow's.

    Reading the log back is the settled way to ask a question of an earlier
    event here -- twenty content files do it -- and it is what makes the
    clause writable without touching `engine/`.

    **`among` is a plain attribute and not a field**, set after construction
    beside `result`, `branch` and `opportunity` so that it stays off the
    wire and out of a replay fixture. So `dataclasses.fields` cannot see it
    and no `DamageRolled.among` marker could ever have gone green, however
    the field arrived -- which is the second half of why this is written
    rather than waited for.
    """
    victim = getattr(c.trigger, "target", c.me)
    friends = set(c.allies())
    for past in reversed(c.world.bus.log):
        if (isinstance(past, AttackRolled)
                and past.attacker == attacker
                and past.target == victim):
            return bool(set(getattr(past, "among", ())) & friends)
    return False


def _melee_or_ranged(world: World, ev: Event) -> bool:
    """"A melee or a ranged attack" -- those two words and nothing wider.

    Neither stock predicate says this pair. `by_melee` is "melee or close"
    and `by_ranged` is "ranged or area", each deliberately wide because the
    cards they were written for name both halves; together they take in a
    close blast and an area burst, and a card naming melee and ranged
    excludes both.

    The reach is read through `dsl.reach_of` with the attacker in hand,
    which is `triggers._reach_as_made`'s rule and the reason that helper
    exists: a reshaping effect can turn a printed area into a close attack
    for one creature, so the kind on the header is the wrong answer for
    anybody holding one.
    """
    from combat_engine.engine.dsl import reach_of

    p = get(getattr(ev, "power", "") or "")
    who = getattr(ev, "attacker", None)
    if p is None or who is None:
        return False
    return reach_of(world, who, p, getattr(ev, "branch", 0)).kind in (
        "melee", "ranged",
    )


def _auto_save(c: Cast, *words: str) -> None:
    """"You automatically succeed on saving throws against X."

    `c.unsave` says the opposite line and nothing says this one, but
    `SavingThrow` is a `Decision` that `Effects.save` reads back, and its
    `against` is `str(effect)` -- which spells out "ongoing N <type>".
    """

    def rider(ev: SavingThrow) -> None:
        if ev.actor != c.me or not all(w in ev.against for w in words):
            return
        ev.saved = True

    c.watch(SavingThrow, rider, until=When.ENCOUNTER, on=c.me)


def _death_save(c: Cast, value: int, *, per_failure: int = 0) -> None:
    """A standing bonus to death saving throws.

    `turns._death_saves` rolls with `bonus=0` and consults no modifier, so
    `c.bonus("save", ...)` cannot reach it. It does announce the throw and
    read the answer back, which is where this goes. The failures are
    counted here rather than read off `Health`, so the count is per-fight
    the way the card says.
    """
    failed = [0]

    def rider(ev: SavingThrow) -> None:
        if ev.actor != c.me or ev.against != "death":
            return
        ev.bonus += value + per_failure * failed[0]
        ev.saved = ev.natural + ev.bonus >= 10
        if not ev.saved:
            failed[0] += 1

    c.watch(SavingThrow, rider, until=When.ENCOUNTER, on=c.me)


def _burning(dtype: DamageType | None = None):  # noqa: ANN202
    """Save gate: the effect being saved against carries ongoing damage."""

    def gate(ctx: dict[str, Any]) -> bool:
        burn = getattr(ctx.get("effect"), "ongoing", None)
        return burn is not None and (dtype is None or burn[1] == dtype)

    return gate


def _holding(*conditions: Condition):  # noqa: ANN202
    """Save gate: the effect being saved against imposes one of these."""
    wanted = set(conditions)

    def gate(ctx: dict[str, Any]) -> bool:
        held = getattr(ctx.get("effect"), "conditions", ())
        return bool(wanted & set(held))

    return gate


def _keyworded(*words: Keyword):  # noqa: ANN202
    """Attack or damage gate: the power in the context prints one of these."""
    wanted = set(words)

    def gate(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power") or "")
        return p is not None and bool(wanted & set(p.keywords))

    return gate


def _from(who: int | None):  # noqa: ANN202
    """Attack gate: this attack is the named creature's."""

    def gate(ctx: dict[str, Any]) -> bool:
        return who is not None and ctx.get("attacker") == who

    return gate


def _against(who: int | None):  # noqa: ANN202
    """Attack or damage gate: this one is aimed at the named creature."""

    def gate(ctx: dict[str, Any]) -> bool:
        return who is not None and ctx.get("target") == who

    return gate


def _enemy(world: World, me: int, who: int | None) -> bool:
    if who is None or who == me:
        return False
    return query.team(world, who) is not query.team(world, me)


def _we_bloodied_one(world: World, me: int, ev: Event) -> bool:
    """The wearer or an ally within 5 put an enemy past the line."""
    who = getattr(ev, "source", None)
    return (
        _enemy(world, me, getattr(ev, "actor", None))
        and who is not None
        and query.team(world, who) is query.team(world, me)
        and query.distance_between(world, me, who) <= 5
    )


def _crit_on_me(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "target", None) == me and getattr(ev, "critical", False)


def _rolled_on_me(world: World, me: int, ev: Event) -> bool:
    """An attack roll that landed on me. `Hit` carries no `vs`."""
    return getattr(ev, "target", None) == me and getattr(
        ev, "total", 0
    ) >= getattr(ev, "defence", 1)


def _missed_by_me_vs_will(world: World, me: int, ev: Event) -> bool:
    return (
        getattr(ev, "attacker", None) == me
        and getattr(ev, "vs", None) == WILL
        and getattr(ev, "total", 0) < getattr(ev, "defence", 1)
    )


def _hit_my_will(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "vs", None) == WILL and _rolled_on_me(world, me, ev)


def _hit_my_ac(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "target", None) == me and getattr(ev, "vs", None) == AC


def _declared_on_my_ref(world: World, me: int, ev: Event) -> bool:
    """An attack aimed at my Reflex, read off the declaration.

    `AttackDeclared`, not `AttackRolled`: the defence has to be moved before
    `resolve.roll` reads it, and the roll *is* that read.
    """
    return getattr(ev, "target", None) == me and getattr(ev, "vs", None) == REF


def _relation_on_me(kind: Relation):  # noqa: ANN202
    """A mark, a grab or a domination landing on me.

    Those three arrive as relations and are only mirrored into
    `Conditions`, so `ConditionApplied` never names one.
    """

    def check(world: World, me: int, ev: Event) -> bool:
        return (
            getattr(ev, "kind_", None) is kind
            and getattr(ev, "target", None) == me
        )

    return check


def _condition_on_me(*conditions: Condition):  # noqa: ANN202
    wanted = set(conditions)

    def check(world: World, me: int, ev: Event) -> bool:
        return (
            getattr(ev, "target", None) == me
            and getattr(ev, "condition", None) in wanted
        )

    return check


def _adjacent_enemy_moves(*kinds: str):  # noqa: ANN202
    """An enemy standing next to me starts a move of one of these kinds.

    `MoveStart`, not `MoveEnd`: by the end of a shift the enemy is no
    longer adjacent, which is precisely when the row should have fired.
    """

    def check(world: World, me: int, ev: Event) -> bool:
        who = getattr(ev, "actor", None)
        if not _enemy(world, me, who):
            return False
        if kinds and getattr(ev, "kind_", "") not in kinds:
            return False
        if who is None:
            return False
        return query.distance_between(world, me, who) <= 1

    return check


def _ally_beside_me_attacked(world: World, me: int, ev: Event) -> bool:
    foe = getattr(ev, "target", None)
    if foe is None or foe == me:
        return False
    if query.team(world, foe) is not query.team(world, me):
        return False
    return query.distance_between(world, me, foe) <= 1


def _my_power_with(*words: Keyword, other_than: str = ""):  # noqa: ANN202
    """One of my powers printing one of these keywords.

    `other_than` keeps a row off its own trigger. A healing row answering
    "you use a healing power" prints the keyword itself, so `PowerUsed`
    from its own use re-offered it and the dispatcher recursed until the
    stack ran out.
    """
    wanted = set(words)

    def check(world: World, me: int, ev: Event) -> bool:
        if getattr(ev, "actor", getattr(ev, "attacker", None)) != me:
            return False
        ref = getattr(ev, "power", "") or ""
        if other_than and ref == other_than:
            return False
        p = get(ref)
        return p is not None and bool(wanted & set(p.keywords))

    return check


def _typed_damage_on_me(*types: DamageType):  # noqa: ANN202
    wanted = set(types)

    def check(world: World, me: int, ev: Event) -> bool:
        return getattr(ev, "target", None) == me and (
            getattr(ev, "dtype", None) in wanted if wanted else True
        )

    return check


def _ally_hits(world: World, me: int, ev: Event) -> bool:
    who = getattr(ev, "attacker", None)
    if who is None or who == me:
        return False
    return query.team(world, who) is query.team(world, me)


def _save_ends_on_me(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "target", None) == me and getattr(ev, "save_ends", False)


def _fear_save_ends_on_me(world: World, me: int, ev: Event) -> bool:
    """A save-ends hold laid on me by a row printing the fear keyword.
    `EffectApplied.label` is that row's ref, which is what `keywords_of`
    reads."""
    return _save_ends_on_me(world, me, ev) and Keyword.FEAR in keywords_of(
        getattr(ev, "label", "") or ""
    )


def _save_keywords(*words: Keyword) -> Any:
    """Save gate: the row that laid the hold printed one of these words.
    The saving-throw context carries them via `durations.keywords_of`."""
    wanted = set(words)

    def gate(ctx: dict[str, Any]) -> bool:
        return bool(wanted & set(ctx.get("keywords", ())))

    return gate


def _forced_on_me(world: World, me: int, ev: Event) -> bool:
    who = getattr(ev, "target", getattr(ev, "actor", None))
    return who == me


def _opportunity_on_me(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "target", None) == me and getattr(
        ev, "opportunity", False
    )


def _my_death_save(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "actor", None) == me and getattr(ev, "against", "") == "death"


def _spikes(c: Cast, dice: str, bonus: int, dtype: DamageType, until: When) -> None:
    """"Any creature that hits you with a melee attack takes ..." -- six
    blocks, all the same watch."""

    def sting(ev: Hit) -> None:
        if ev.target != c.me or not by_melee(c.world, c.me, ev):
            return
        c.damage(dice, bonus, dtype=dtype, on=ev.attacker)

    c.watch(Hit, sting, until=until, on=c.me)


def _channel_divinity(world: World, me: int, ev: Event) -> bool:
    """"You use a Channel Divinity power."

    `Keyword` has no member for it and gating on `Keyword.DIVINE` would
    fire on every cleric at-will. What the four class features share is
    the `group=` that makes them one use an encounter, which is the same
    fact the printed line names.
    """
    if getattr(ev, "actor", None) != me:
        return False
    p = get(getattr(ev, "power", "") or "")
    return p is not None and p.group == CHANNEL_DIVINITY


def _in_beast_form(c: Cast):  # noqa: ANN202
    """Gate: the wearer is wearing a shape. The printed Beast Form keyword
    is written as `in_beast_form` everywhere else in the tree."""
    return lambda ctx: in_beast_form(c.world, c.me)


def _burn_on(world: World, me: int, dtype: DamageType | None = None) -> Effect | None:
    """The live hold carrying ongoing damage, of one type or any.

    `EffectApplied` names a label and a duration and not the burn, and
    `c.save` rolls where the card does not. The number and the way to end
    it are both on the hold, so the rows that print "the ongoing damage
    ends" want the hold itself.
    """
    for eff in sorted(world.effects.of(me), key=lambda e: e.id):
        if eff.ended or not eff.ongoing:
            continue
        types = set(eff.ongoing_types or (eff.ongoing[1],))
        if dtype is None or dtype in types:
            return eff
    return None


def _gains_burn(dtype: DamageType | None = None):  # noqa: ANN202
    """Trigger: a hold carrying ongoing damage has just landed on me.
    Read off the creature, because the event does not carry it."""

    def check(world: World, me: int, ev: Event) -> bool:
        return (
            getattr(ev, "target", None) == me
            and _burn_on(world, me, dtype) is not None
        )

    return check


def _enemy_attacks_me(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "target", None) == me and _enemy(
        world, me, getattr(ev, "attacker", None)
    )


def _erode(c: Cast, held: Effect | None, event: type, when) -> None:  # noqa: ANN001
    """A bonus that comes down by 1 each time something happens, and ends
    at 0.

    The live `Mod` is mutated rather than relaid: two bonuses of a kind do
    not stack and the larger wins, so a fresh smaller one would be ignored
    in favour of the one it was meant to replace -- which is a bonus that
    never wears off at all.
    """
    if held is None:
        return

    def wear(ev: Event) -> None:
        if held.ended or not when(c.world, c.me, ev):
            return
        # `Effect.mods` is a list of `(holder, Mod)`, not of modifiers.
        for _holder, mod in held.mods:
            mod.value -= 1
        if all(mod.value <= 0 for _holder, mod in held.mods):
            c.end_effect(held)

    c.watch(event, wear, until=When.ENCOUNTER, on=c.me)


def _no_provoke_for_attacks(c: Cast) -> None:
    """"Your ranged and area attacks do not provoke opportunity attacks."

    `c.no_provoke` shuts every window this creature opens, walking away
    included, which is a wider rule than the card prints. The window a
    ranged or area power opens is `dsl._survive_provoking`'s, and it says
    so in `why` -- so the narrow sentence is that one window and no other.
    """

    def veto(ev: OpportunityWindow) -> None:
        if ev.provoker == c.me and str(ev.why).endswith("is a ranged power"):
            ev.cancel("this armour's ranged attacks do not provoke")

    c.watch(
        OpportunityWindow, veto, until=When.ENCOUNTER, on=c.me,
        window=Window.BEFORE,
    )


def _no_armour_penalty(c: Cast, *, check: bool = False, speed: bool = False) -> None:
    """"This armor has no armor check penalty" / "no penalty to speed".

    Both penalties are real and are charged in two different places, which
    is why waiving them takes two different levers:

    * the **check** penalty is added by `skills._armour_penalty` *after*
      `skills.modifier` has summed the modifiers, so cancelling it is a
      positive `skill` modifier of the same size. It has to be gated to
      `skills.ENCUMBERED`: ungated it would also pay for Diplomacy, which
      the penalty never charged.
    * the **speed** penalty is folded into `Movement.speed` by `chargen`
      when the character is built, so there is nothing on the creature
      saying what it cost. The size is read back off the same table and
      handed to the `speed` modifier `query.speed` sums.

    **The armour's share only.** These cards say "this armor has no ...
    penalty", so a heavy shield's -2 goes on being charged; `_armour_penalty`
    adds the two and this cancels one of them.
    """
    from combat_engine.armour import ARMOUR_CHECK, ARMOUR_SPEED
    from combat_engine.engine.components import Gear
    from combat_engine.engine.skills import ENCUMBERED

    gear = c.world.get(c.me, Gear)
    if gear is None:
        return
    if check and (cost := ARMOUR_CHECK.get(gear.armour, 0)):
        c.bonus(
            "skill", -cost, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("skill") in ENCUMBERED,
        )
    if speed and (cost := ARMOUR_SPEED.get(gear.armour, 0)):
        c.bonus("speed", -cost, on=c.me, until=When.ENCOUNTER)


def _is_swarm(world: World, who: int | None) -> bool:
    """A swarm, off the stat block's own keyword line.

    `query.kinds_of` reads the `keywords` column, which is where the word
    lives for the 60 stat blocks that print it -- so "a swarm" is a
    question about the creature and not about the attack.
    """
    return who is not None and "swarm" in query.kinds_of(world, who)


def _ally_flanking_melee_hit(world: World, me: int, ev: Event) -> bool:
    """"An ally within 5 squares hits an enemy with a melee attack and is
    flanking it" -- asked off the damage rather than off the hit.

    `DamageApplied` is the event carrying the number this row pays out, and
    `by_melee` reads a damage event's `detail` for the reach, so the whole
    printed trigger is askable here. On `Hit` it would be askable and the
    payout would not.
    """
    who = getattr(ev, "source", None)
    if who is None or who == me:
        return False
    victim = getattr(ev, "target", None)
    if victim is None or query.team(world, who) is not query.team(world, me):
        return False
    return (
        query.distance_between(world, me, who) <= 5
        and by_melee(world, me, ev)
        and query.flanked_by(world, victim, who)
    )


# -- level 2 ----------------------------------------------------------------


def _arcane_power(ctx: dict[str, Any]) -> bool:
    """"With arcane attack powers": read off the row the context names."""
    p = get(ctx.get("power", ""))
    return p is not None and Keyword.ARCANE in p.keywords


@power("i1044x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1044x1(c: Cast) -> None:
    """The save half reads the effect out of the context rather than its
    label: `c.ongoing` labels a burn "ongoing N" with no type in it."""
    c.resist(5, DamageType.NECROTIC)
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_burning(DamageType.NECROTIC))


@power("i1147x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1147x1(c: Cast) -> None:
    c.bonus("skill:endurance", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i1147p1", level=2, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i1147p1(c: Cast) -> None:
    """"As if you had spent a surge", so no surge leaves the pool."""
    c.heal(c.surge_value(), on=c.me)


@power("i1198x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1198x1(c: Cast) -> None:
    """Untyped: the card prints no word in front of "bonus"."""
    c.bonus("escape", 2, on=c.me, until=When.ENCOUNTER)


@power("i1198p1", level=2, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you are immobilized by an attack",
       on=Trigger(ConditionApplied, _condition_on_me(Condition.IMMOBILIZED),
                  "you are immobilized"),
       keywords=[Keyword.AUGMENTABLE])
def i1198p1(c: Cast) -> None:
    """Augment 1 buys half your speed instead of the printed square."""
    c.cure(Condition.IMMOBILIZED, on=c.me)
    c.shift(c.speed_of() // 2 if c.spend_points(1) else 1)


@power("i1212p1", level=2, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you use a channel divinity power",
       on=Trigger(PowerUsed, _channel_divinity,
                  "you use a channel divinity power"))
def i1212p1(c: Cast) -> None:
    """"A bonus to AC", with no type word, so it is untyped. The four
    class features the card names are one `group=` -- see
    `_channel_divinity`."""
    c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER)
    c.heal(5, on=c.me)


@power("i1423p1", level=2, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="you take damage from an attack",
       on=Trigger(DamageApplied, targets_me, "you take damage"),
       keywords=[Keyword.AUGMENTABLE])
def i1423p1(c: Cast) -> None:
    c.conceal(on=c.me, until=When.EONT)
    if c.spend_points(1):
        c.restore_use(c.ref)


@power("i1513x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1513x1(c: Cast) -> None:
    """A death save takes no modifier -- see `_death_save`."""
    _death_save(c, 2, per_failure=1)


@power("i1552x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1552x1(c: Cast) -> None:
    def spent(ev: ActionPointSpent) -> None:
        if ev.actor != c.me:
            return
        _defences(c, 2, on=c.me, until=When.EONT)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=c.me)


@power("i1552p1", level=2, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you spend an action point",
       on=Trigger(ActionPointSpent, about_me, "you spend an action point"))
def i1552p1(c: Cast) -> None:
    """Forgoing the property's bonus is `c.end_effect` against i1552x1's
    label, and it is done twice: both rows answer the same
    `ActionPointSpent` and nothing fixes which of the two the dispatcher
    reaches first, so the bonuses are taken off if they are already there
    and taken off again as they land."""
    def forgo() -> None:
        while c.end_effect(on=c.me, against="i1552x1") is not None:
            pass

    forgo()

    def landed(ev: EffectApplied) -> None:
        if ev.target == c.me and ev.label.startswith("i1552x1"):
            forgo()

    c.watch(EffectApplied, landed, until=When.EOT, on=c.me)
    mate = next(iter(c.within(5, side="ally")), None)
    if mate is not None:
        c.second_wind(on=mate)


@power("i1569p1", level=2, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy reduces you to 0 hit points or fewer",
       on=Trigger(Dropped, about_me, "you are dropped"))
def i1569p1(c: Cast) -> None:
    """"A bonus", with no type word, so both are untyped.

    A **melee** basic attack, and whoever put you down may have done it from
    anywhere -- an arrow, a spell, a burst. There is no ranged alternative on
    the card and no movement, so out of reach the row does nothing, bonuses
    included: they are the swing's bonuses and there is no swing. This is not
    the departure-reaction shape, which is out of reach by design; the
    trigger here says nothing about where the enemy is standing.
    """
    foe = _foe(c)
    if foe is None:
        return
    known = c.world.get(c.me, Powers)
    if c.distance(foe) > c.reach((known.basic if known else MELEE) or MELEE):
        return
    c.bonus("attack", c.enhancement, on=c.me, until=When.EOT)
    c.bonus("damage", c.enhancement, on=c.me, until=When.EOT)
    c.basic(on=foe)


@power("i1586x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1586x1(c: Cast) -> None:
    """A defence bonus takes a `when=`, so the shape is asked at the roll
    rather than once when the fight starts -- which is what a property
    that turns on a shape assumed later needs."""
    c.bonus(REF, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_in_beast_form(c))


@power("i1586p1", keywords=[Keyword.BEAST_FORM], level=2, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF, requires=in_beast_form)
def i1586p1(c: Cast) -> None:
    """The printed Beast Form keyword is a Requirement -- that is what the
    keyword means -- so the interface refuses the row out of shape rather
    than the body quietly doing nothing."""
    c.shift(2)


@power("i1600x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1600x1(c: Cast) -> None:
    _auto_save(c, "ongoing", "poison")


@power("i1600p1", level=2, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="you gain ongoing poison damage",
       on=Trigger(EffectApplied, _gains_burn(DamageType.POISON),
                  "you gain ongoing poison damage"))
def i1600p1(c: Cast) -> None:
    """Ending the burn is ending the hold that carries it. The predicate
    reads the hold off the creature rather than off `EffectApplied`, which
    announces a label and a duration and not the number."""
    c.end_effect(_burn_on(c.world, c.me, DamageType.POISON))


@power("i1617x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1617x1(c: Cast) -> None:
    c.bonus(WILL, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.bloodied(on=c.me))


@power("i1765p1", level=2, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy misses you with a melee attack",
       on=Trigger(Miss, both(targets_me, by_melee), "an enemy misses you"))
def i1765p1(c: Cast) -> None:
    foe = _foe(c)
    vacated = c.here
    c.shift(1)
    if foe is not None:
        c.slide(1, on=foe, to=vacated)


@power("i1808p1", level=2, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1808p1(c: Cast) -> None:
    c.penalty(AC, 1, on=c.me, until=When.EONT)
    for mate in c.within(1, side="ally"):
        c.bonus(AC, 1, on=mate, until=When.EONT, kind="power")


@power("i1808p2", level=2, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an adjacent ally is attacked",
       on=Trigger(AttackDeclared, _ally_beside_me_attacked,
                  "an adjacent ally is attacked"))
def i1808p2(c: Cast) -> None:
    mate = getattr(c.trigger, "target", None)
    c.penalty(AC, c.enhancement, on=c.me, until=When.EONT)
    if mate is not None:
        c.bonus(AC, c.enhancement, on=mate, until=When.EONT, kind="power")


@power("i1859x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1859x1(c: Cast) -> None:
    held = _holding(Condition.DAZED, Condition.DOMINATED, Condition.STUNNED)
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.points() >= 1 and held(ctx))


@power("i1872x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1872x1(c: Cast) -> None:
    """Both penalties are charged -- the check one by `skills._armour_penalty`
    and the speed one by `chargen` at build time -- so both have something to
    cancel. `_no_armour_penalty` says which lever each takes."""
    _no_armour_penalty(c, check=True, speed=True)


@power("i2137x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2137x1(c: Cast) -> None:
    """All three clauses turn on *who* rather than on the attack, and all
    three are askable: `dmg_ctx` has carried `source` since #302,
    `OpportunityWindow`'s context names whoever would swing, and
    `may_enter`'s names the occupant of the square being crossed. The
    creature being a swarm is `query.kinds_of`.

    **The move-through clause is written and the old note was two thirds
    right.** It refused `c.overrun`, correctly -- that is a stated move
    that tramples whoever is in the way, where this is a standing
    permission -- and it refused `c.shares_space`, also correctly, since
    that sits on the creature being *entered* and laying it on the swarm
    would open its square to everybody on the board. What it missed is the
    mover's side of the same question: `c.may_enter` (#626), narrowed by a
    `when=` gate since #673, which is the whole of this sentence.
    `items/waist.py`'s `i591p1` is the identical shape with minions in
    place of swarms.

    `ctx["occupant"]` is the key `movement.may_enter` passes, and
    `movement._clear` asks it for every square of a path -- so the
    permission covers moves other rows and the AI policy take, which is
    what a Property has to do. "You cannot end your move in an occupied
    space" needs nothing written: `movement._can_stop` refuses one whatever
    the permission says."""
    c.resist(
        5, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _is_swarm(c.world, ctx.get("source")),
    )
    c.no_provoke(
        on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _is_swarm(c.world, ctx.get("actor")),
    )
    c.may_enter(
        when=lambda ctx: _is_swarm(c.world, ctx.get("occupant")),
        on=c.me, until=When.ENCOUNTER,
    )


@power("i2140x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2140x1(c: Cast) -> None:
    def spike(ev: Hit) -> None:
        if not _crit_on_me(c.world, c.me, ev):
            return
        if not by_melee(c.world, c.me, ev):
            return
        c.damage("1d10", c.dex_mod, on=ev.attacker)

    c.watch(Hit, spike, until=When.ENCOUNTER, on=c.me)


@power("i2170p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2170p1(c: Cast) -> None:
    """The printed reaction is folded into the hold: the push is not a
    separate row, so there is nothing for a policy to be offered."""

    def stepped(ev: MoveEnd) -> None:
        who = getattr(ev, "actor", None)
        if not _enemy(c.world, c.me, who) or not c.adjacent(who):
            return
        c.push(1, on=who)

    c.watch(MoveEnd, stepped, until=When.ENCOUNTER, on=c.me)


@power("i2281x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2281x1(c: Cast) -> None:
    c.immune(Condition.BLINDED, on=c.me, until=When.ENCOUNTER)
    c.bonus("skill:perception", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i2285p1", level=2, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.RADIANT])
def i2285p1(c: Cast) -> None:
    """"Illuminating like a torch", ended as a free action.

    **"Light, and nothing else" was the whole docstring and it stopped
    being true** (#686).

    **A torch is bright light to a radius of 5**, which is the one number
    here that is not on the card: looked up rather than guessed, and it is
    the published equipment figure (`i189` prints the same 5 and `i386`
    20). So "like a torch" is `c.light(5)`.

    The free action to end it is `c.endable`."""
    held = c.light(5, on=c.me, until=When.ENCOUNTER)
    if held is not None:
        c.endable(held, ActionType.FREE)


@power("i2285p2", level=2, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(2), target=EACH_ENEMY, keywords=[Keyword.RADIANT],
       attack=Attack(INT, vs=WILL))
def i2285p2(c: Cast) -> None:
    """"Intelligence or Charisma" is one attack line with two abilities and
    the header holds one, so Intelligence is written and the difference to
    Charisma goes to `c.strike(plus=)` when Charisma is the better. `c.int_`
    and `c.cha_` are whole attack bonuses, so their difference is exactly
    what swapping the ability is worth. The printed enhancement bonus to
    the roll is the armour's own plus, laid on the attack rather than on
    AC, so `kind="enhancement"` is free here."""
    if c.first:
        c.bonus("attack", c.enhancement, on=c.me, until=When.EOT,
                kind="enhancement")
    if c.strike(plus=max(0, c.cha_ - c.int_)):
        c.dazed(until=When.SAVE_ENDS)


@power("i2397x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2397x1(c: Cast) -> None:
    c.bonus("skill:intimidate", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i2397p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=EACH_ENEMY)
def i2397p1(c: Cast) -> None:
    c.push(1)


@power("i2417x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2417x1(c: Cast) -> None:
    c.bonus("skill:intimidate", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i2417p1", level=2, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=Ranged(5), target=ONE_CREATURE, keywords=[Keyword.FEAR])
def i2417p1(c: Cast) -> None:
    c.penalty("attack", 2, until=When.EONT)


@power("i2441x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2441x1(c: Cast) -> None:
    """Lifts the Stealth penalty for moving fast while hiding.

    **The penalty is charged now**, so there is something to lift: the hide
    action rolls Stealth against passive Perception and takes -5 past two
    squares, -10 for a run. `+5` on `"stealth:moved"` nets it to nothing for
    the first and halves the second, and `c.hide` clamps the sum at 0 so a
    waiver can never become a bonus.

    **Its own key, not `skill:stealth`.** A bonus there would apply to every
    Stealth check this character ever makes, which is not what the card
    says and is the fault `f3447` refuses to commit. Only `c.hide` reads
    this key. #784."""
    c.bonus("stealth:moved", 5, on=c.me, until=When.ENCOUNTER)


@power("i2534x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2534x1(c: Cast) -> None:
    """The card narrows this to Acrobatics, and the gate says so.

    `escape.attempt` picks the skill it is rolling with and then asks
    `escape` for its modifiers with that choice in the context -- so the
    narrowing is `when=` on the one key, and the Athletics half of the
    choice correctly gets nothing. No new key needed."""
    # Untyped: the card prints no type word. "Twice the armour's
    # enhancement bonus" is where the *number* comes from, not what kind
    # of bonus this one is -- an item bonus here would refuse to stack
    # with the armour's own.
    c.bonus(
        "escape", 2 * c.enhancement, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("skill") == "acrobatics",
    )


@power("i2986x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2986x1(c: Cast) -> None:
    def spent(ev: ActionPointSpent) -> None:
        if ev.actor != c.me:
            return
        c.bonus("attack", 1, on=c.me, until=When.EONT, kind="item")
        _defences(c, 1, on=c.me, until=When.EONT, kind="item")

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=c.me)


@power("i2992x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2992x1(c: Cast) -> None:
    c.bonus(FORT, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.bloodied(on=c.me))


@power("i3040x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3040x1(c: Cast) -> None:
    """The attack context carries `opportunity`, so the whole line is one
    gate -- the companion is asked each time rather than at arming."""
    c.bonus(AC, 4, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: bool(ctx.get("opportunity"))
            and c.companion() is not None)


@power("i3117x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3117x1(c: Cast) -> None:
    """The second clause -- the armour cannot be taken off -- is not a
    combat effect and nothing on a board removes armour."""
    c.bonus("escape", 2 + c.enhancement, on=c.me, until=When.ENCOUNTER,
            kind="item")


@power("i3130p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i3130p1(c: Cast) -> None:
    """Producing a torch or a rope is shopping, not a fight."""


@power("i462x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i462x1(c: Cast) -> None:
    c.bonus(REF, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.bloodied(on=c.me))


@power("i531p1", level=2, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET,
       trigger="a creature you have marked targets you and an ally",
       on=Trigger(DamageRolled, targets_me, "a marked enemy hits you"))
def i531p1(c: Cast) -> None:
    """The mark is asked in the body because the predicate gets no `Cast`.

    **Finished, and both halves of the printed trigger are now asked.**
    Each was once marked as a gap and neither was one:

    * *"marked with your p3323 power"*. A mark used to be a bare
      `Relation.MARKED_BY` triple recording **who** marked whom and never
      which row laid it, so this could not tell the aegis from a fighter's
      combat challenge and paid on any mark. `Relations` keeps the laying
      ref in its value slot and `c.marked(via=)` asks for it. #875.
    * *"targets you and at least one of your allies"*. This fires on
      `DamageRolled`, which says nothing about the use's other targets --
      so the row carried `dropped=("DamageRolled.among",)` and was too
      generous, paying on any blow from the marked enemy. The list is on
      the `AttackRolled` for this same blow, which the bus has already
      logged; `_also_at_an_ally` above has the argument and the reason the
      marker could never have gone green.

    So the reduction is now owed exactly when the card says it is. The
    `Level 12 or 17:` and `Level 22 or 27:` lines are out of scope for an
    item block, as they are everywhere in this file."""
    foe = _foe(c)
    if foe is None or not c.marked(on=foe, via="p3323"):
        return
    if not _also_at_an_ally(c, foe):
        return
    c.reduce(5 + c.enhancement, c.trigger)


@power("i537p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i537p1(c: Cast) -> None:
    c.second_wind(on=c.me)
    c.heal(sum(c.roll("1d6") for _ in range(max(1, c.enhancement))), on=c.me)


@power("i541x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i541x1(c: Cast) -> None:
    c.bonus("skill:perception", 2, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i541p1", level=2, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy targets you while you grant it combat advantage",
       on=Trigger(AttackDeclared, targets_me, "an enemy attacks you"))
def i541p1(c: Cast) -> None:
    """"For this attack" is a gate on the attacker rather than a duration:
    the hold runs to the end of the turn and only answers that enemy."""
    c.no_advantage(on=c.me, until=When.EOT, when=_from(_foe(c)))


@power("i544x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i544x1(c: Cast) -> None:
    """"Chosen when the armour is created" is a build-time choice the
    engine has no column for, so it is asked once at arming."""
    dtype = c.choose(list(_RESIST_LIST), "the damage type this armour turns")
    if dtype is not None:
        c.resist(5, dtype)


@power("i561x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i561x1(c: Cast) -> None:
    """A property, so the rider is a watch rather than a declared trigger
    -- the row has standing content and a printed occasion both, and a
    declared trigger would keep the body from ever laying the modifiers."""

    def channelled(ev: PowerUsed) -> None:
        if not _channel_divinity(c.world, c.me, ev):
            return
        for d in (AC, FORT):
            c.bonus(d, 2, on=c.me, until=When.EONT, kind="item")

    c.watch(PowerUsed, channelled, until=When.ENCOUNTER, on=c.me)


@power("i579x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i579x1(c: Cast) -> None:
    """"A +1 bonus" with no type word, so untyped."""
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: c.bloodied(on=c.me))


@power("i579p1", level=2, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, trigger="you are surprised",
       on=Trigger(ConditionApplied, _condition_on_me(Condition.SURPRISED),
                  "you are surprised"))
def i579p1(c: Cast) -> None:
    c.cure(Condition.SURPRISED, on=c.me)


@power("i960p1", level=2, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i960p1(c: Cast) -> None:
    """"Does not end an existing grab" is what `c.immune` already does --
    it bars the condition landing and touches nothing standing."""
    c.no_provoke(on=c.me, until=When.EONT)
    c.immune(Condition.GRABBED, on=c.me, until=When.EONT)


# -- level 3 ----------------------------------------------------------------


@power("i1001p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, trigger="an enemy hits you",
       on=Trigger(Hit, targets_me, "an enemy hits you"))
def i1001p1(c: Cast) -> None:
    """`Effect.escalate` is the *failed* save, and this pays on the
    successful one -- which `SavingThrow` announces before it is acted on,
    with `against` spelling out the hold, label and all. Latched, because
    the weaker penalty wears the same label and would otherwise breed a
    third and a fourth."""
    foe = _foe(c)
    if foe is None:
        return
    c.penalty("attack", 2, on=foe, until=When.SAVE_ENDS)
    again = [False]

    def shrugged(ev: SavingThrow) -> None:
        if ev.actor != foe or not ev.saved or again[0]:
            return
        if c.ref not in ev.against:
            return
        again[0] = True
        c.penalty("attack", 1, on=foe, until=When.SAVE_ENDS)

    c.watch(SavingThrow, shrugged, until=When.ENCOUNTER, on=foe)


@power("i1055p1", level=3, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET, trigger="an enemy hits you",
       on=Trigger(AttackRolled, _rolled_on_me, "an enemy hits you"),
       keywords=[Keyword.AUGMENTABLE])
def i1055p1(c: Cast) -> None:
    """Declared on `AttackRolled` rather than `Hit` because the defence
    that was hit is the whole of the effect and only that event says
    which. Augment 1 raises the bonus to +5."""
    hit = getattr(c.trigger, "vs", AC)
    c.bonus(hit, 5 if c.spend_points(1) else 2, on=c.me, until=When.SONT)


@power("i1061p1", level=3, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, trigger="you roll a saving throw",
       on=Trigger(SavingThrow, about_me, "you roll a saving throw"))
def i1061p1(c: Cast) -> None:
    """"Use the new result" is the read-back `SavingThrow` exists for."""
    ev = c.trigger
    if ev is None:
        return
    ev.bonus += 2
    ev.saved = ev.natural + ev.bonus >= 10


@power("i1103p1", level=3, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy hits you with a melee or a close attack",
       on=Trigger(Hit, both(targets_me, by_melee), "an enemy hits you"))
def i1103p1(c: Cast) -> None:
    """`by_melee` counts close attacks, which is the printed pair."""
    c.bonus("damage", c.enhancement, on=c.me, until=When.EONT,
            when=_against(_foe(c)))


@power("i1176x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1176x1(c: Cast) -> None:
    """Both halves now.

    The penalty half always played: both are really charged, and
    `_no_armour_penalty` cancels this armour's share of each.

    **"Any teleport you make" is `c.extend_every`, and the old note was
    stale.** It said `c.extend_move` keys on one row's ref so a blanket line
    has nothing to aim at -- true of that verb, and `c.extend_every` is the
    other one: `Cast.teleport` reads `_extra_every(mover, "teleport")`
    unconditionally, so the row needs no cooperation from the teleporting
    power at all. The verb knows the kind because the row called
    `c.teleport`; the row never has to say. #551's recorded verdict, which
    had been sitting unapplied.

    The `Level 13 or 18` and `Level 23 or 28` lines are out of scope, like
    every other item's.

    The old note's reasoning was sound and ended one verb short: it said the
    line "would have to be written once per teleporting row in the game",
    which is exactly the cost `extend_every` exists to avoid."""
    _no_armour_penalty(c, check=True, speed=True)
    c.extend_every("teleport", 1)


@power("i1288x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1288x1(c: Cast) -> None:
    _auto_save(c, "ongoing", "fire")


@power("i1288p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE])
def i1288p1(c: Cast) -> None:
    _spikes(c, "1d8", c.cha_mod, DamageType.FIRE, When.EONT)


@power("i1529x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1529x1(c: Cast) -> None:
    """The save bonus is a gate on the keywords of the row that laid the
    hold; no type word on the card, so untyped.

    The second wind's half is a watcher rather than a declared trigger:
    the save bonus has to be standing from the start of the fight, and a
    triggered row is not armed until it fires."""
    me = c.me
    c.bonus("save", c.enhancement, on=me, until=When.ENCOUNTER,
            when=_save_keywords(Keyword.FEAR))

    def winded(ev: SecondWind) -> None:
        if ev.actor == me:
            c.temp_hp(3 * c.enhancement, on=me)

    c.watch(SecondWind, winded, on=me, until=When.ENCOUNTER)


@power("i1558p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1558p1(c: Cast) -> None:
    """The other half of the marker is gone too: `dmg_ctx` has carried
    `source` -- who is dealing it -- since #302, and `c.resist(when=)` reads
    that context, so "attacks by that one creature" is now a gate rather
    than resistance against everything.

    The oath is asked **inside** the predicate, not once here: the sworn
    enemy changes during an encounter, and the card says "your current"
    one."""
    c.resist(
        c.enhancement, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("source") is not None
        and ctx["source"] == oath_target(c),
    )


@power("i1654p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy misses you with a melee attack",
       on=Trigger(Miss, both(targets_me, by_melee), "an enemy misses you"),
       keywords=[Keyword.AUGMENTABLE])
def i1654p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None:
        c.damage("1d10" if c.spend_points(2) else "1d6", on=foe)


@power("i1727p1", level=3, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="an enemy scores a critical hit against you",
       on=Trigger(Hit, _crit_on_me, "an enemy crits you"))
def i1727p1(c: Cast) -> None:
    c.surge(on=c.me, bonus=c.enhancement)


@power("i1732x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1732x1(c: Cast) -> None:
    c.resist(5, DamageType.NECROTIC)


@power("i1732p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i1732p1(c: Cast) -> None:
    """"Usable only while bloodied" is asked here rather than as a
    `requires=`, which is a build-time shape. `c.regain_surge(0)` is the
    only reader of how many surges are left."""
    if not c.bloodied(on=c.me):
        return
    c.heal(max(0, 20 - c.regain_surge(0, on=c.me)), on=c.me)


@power("i1848x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1848x1(c: Cast) -> None:
    """A milestone is a thing that happens between fights."""


@power("i1877x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def i1877x1(c: Cast) -> None:
    """+1 to AC while in darkness or dim light, asked live."""
    # Untyped, which is what the card prints -- `bonuses.py` caught me
    # typing it "item" because the thing granting it is one.
    c.bonus(AC, 1, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: c.unlit())


@power("i1911x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1911x1(c: Cast) -> None:
    """The resistance stands, and the save bonus is now narrowed to the
    three printed keywords -- `keywords_of` reads them off the ref of the
    row that laid the hold. `c.resist` is the caster's by default."""
    c.resist(5, DamageType.PSYCHIC)
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_save_keywords(Keyword.CHARM, Keyword.FEAR, Keyword.PSYCHIC))


@power("i2094x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2094x1(c: Cast) -> None:
    """See `i1586x1`: the shape is asked at the roll, not at arming."""
    for d in (FORT, WILL):
        c.bonus(d, 1, on=c.me, until=When.ENCOUNTER, kind="item",
                when=_in_beast_form(c))


@power("i2094p1", keywords=[Keyword.BEAST_FORM], level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy adjacent to you shifts",
       on=Trigger(MoveStart, _adjacent_enemy_moves("shift"),
                  "an adjacent enemy shifts"),
       requires=in_beast_form)
def i2094p1(c: Cast) -> None:
    """`MoveStart`, because by the end of a shift the enemy is no longer
    adjacent and the trigger would be false exactly when it matters."""
    foe = _foe(c)
    if foe is None:
        return
    c.bonus("attack", c.enhancement, on=c.me, until=When.EONT,
            when=_against(foe))
    c.bonus("damage", c.enhancement, on=c.me, until=When.EONT,
            when=_against(foe))


@power("i2095x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2095x1(c: Cast) -> None:
    def struck(ev: Hit) -> None:
        if ev.attacker != c.me or not c.is_quarry(on=ev.target):
            return
        _defences(c, 1, on=c.me, until=When.EONT, when=_from(ev.target))

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me)


@power("i2275p1", level=3, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="an enemy misses you with a melee attack",
       on=Trigger(Miss, both(targets_me, by_melee), "an enemy misses you"))
def i2275p1(c: Cast) -> None:
    c.shift(1)


@power("i2283p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an adjacent enemy makes a melee attack against you",
       on=Trigger(AttackDeclared, both(targets_me, by_melee),
                  "an adjacent enemy swings at you"))
def i2283p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is None:
        return
    c.damage(f"{max(1, c.enhancement)}d6", on=foe)
    c.ongoing(c.enhancement, on=foe)


@power("i2366x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2366x1(c: Cast) -> None:
    """The Arcana half is an item bonus, which the card prints; the damage
    half prints no type word at all, so it is untyped. A watcher rather
    than a declared trigger, because the skill bonus has to be standing
    from the start of the fight."""
    me = c.me
    c.bonus("skill:arcana", c.enhancement, on=me, until=When.ENCOUNTER,
            kind="item")

    def winded(ev: SecondWind) -> None:
        if ev.actor == me:
            c.bonus("damage", c.enhancement, on=me, until=When.EONT,
                    when=_arcane_power)

    c.watch(SecondWind, winded, on=me, until=When.ENCOUNTER)


@power("i2391x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2391x1(c: Cast) -> None:
    """`oath_target` reads the sworn enemy back off the relation the oath
    lays, and who that is changes during the fight -- so the gate is a
    `when=` asked at the roll rather than a creature read once. "A +1
    bonus" prints no type word, so all four are untyped."""

    def sworn_bloodied(ctx: dict[str, Any]) -> bool:
        victim = oath_target(c)
        return victim is not None and c.bloodied(on=victim)

    _defences(c, 1, on=c.me, until=When.ENCOUNTER, when=sworn_bloodied)


@power("i2434p1", level=3, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF)
def i2434p1(c: Cast) -> None:
    """Whole card now: `_shift_through` is `movement.overrun` with
    `kind="shift"`, which crosses occupied squares without opening a
    window, and its shuffle into a free square at the end is the printed
    "you must end your move in a legal space".

    The walk is a straight line to the chosen square, so the three squares
    are spent exactly -- a line is as long as the distance to its end -- but
    a route that bends round a corner is not available. That is
    `overrun`'s shape, not this card's, and it is the same limit the five
    monster rows that print this line carry."""
    _shift_through(c, 3)


@power("i2460p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ILLUSION, Keyword.AUGMENTABLE])
def i2460p1(c: Cast) -> None:
    """See `_erode`. Augment 1 buys the larger starting number, and the
    hold ends itself when it reaches nothing."""
    _erode(
        c,
        c.bonus(AC, 4 if c.spend_points(1) else 2, on=c.me,
                until=When.ENCOUNTER),
        AttackDeclared,
        _enemy_attacks_me,
    )


@power("i2519x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2519x1(c: Cast) -> None:
    c.bonus("skill:bluff", 2, on=c.me, until=When.ENCOUNTER, kind="item")
    c.bonus("skill:diplomacy", 2, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i2519p1", level=3, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy targets you with a melee attack",
       on=Trigger(AttackDeclared, both(targets_me, by_melee),
                  "an enemy swings at you"))
def i2519p1(c: Cast) -> None:
    beside = [w for w in c.within(1) if w != c.me and w != _foe(c)]
    victim = c.choose(beside, "who the attack lands on instead")
    if victim is not None:
        c.redirect(to=victim)


@power("i2582p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i2582p1(c: Cast) -> None:
    """No check is printed. The Effect line is "you escape the grab", flat,
    so the grab is simply lifted -- the marker here was for the escape
    *action*, which this card does not ask anybody to attempt. The
    Requirement is asked in the body because a grab is a condition rather
    than something `requires=` would read."""
    if not c.is_(Condition.GRABBED, on=c.me):
        return
    holder = next((f for f in c.enemies() if c.me in c.grabbing(of=f)), None)
    c.cure(Condition.GRABBED, on=c.me)
    if holder is not None:
        c.damage(f"{max(1, c.enhancement)}d6", on=holder)


@power("i2660x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2660x1(c: Cast) -> None:
    c.bonus("save", c.enhancement, on=c.me, until=When.ENCOUNTER,
            kind="item", when=_burning(DamageType.UNTYPED))


@power("i2660p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i2660p1(c: Cast) -> None:
    c.surge(on=c.me, bonus=c.enhancement)


@power("i2684p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2684p1(c: Cast) -> None:
    c.temp_hp(10 + c.con_mod, on=c.me)


@power("i2688p1", level=3, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2688p1(c: Cast) -> None:
    c.temp_hp(5, on=c.me)


@power("i2754x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2754x1(c: Cast) -> None:
    c.bonus("skill:athletics", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")
    c.bonus("skill:stealth", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i2870x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2870x1(c: Cast) -> None:
    c.bonus("skill:stealth", 2, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i2870p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION, Keyword.AUGMENTABLE])
def i2870p1(c: Cast) -> None:
    """"Against enemies more than 2 squares away" is a gate on the
    attacker, which the attack context does carry."""
    c.conceal(
        on=c.me, until=When.EONT, total=bool(c.spend_points(1)),
        when=lambda ctx: ctx.get("attacker") is not None
        and c.distance(to=ctx["attacker"]) > 2,
    )


@power("i2983p1", level=3, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2983p1(c: Cast) -> None:
    """Both sides of the bargain are real now, so it is worth taking.

    **A toggle, not a switch**: the printed line ends it with a second
    minor action, so a standing hold is taken off rather than a second one
    laid. Without that an at-will that re-applies its own state is taken
    every single turn and the AC cost compounds."""
    standing = [e for e in c.world.effects.of(c.me) if e.label.startswith(c.ref)]
    if standing:
        for held in standing:
            c.end_effect(held)
        return
    c.penalty(AC, 1, on=c.me, until=When.ENCOUNTER)
    _no_armour_penalty(c, check=True, speed=True)


def _shoved_or_charged(world: World, me: int, ev: Any) -> bool:
    """A bull rush **or** a charge, which is one printed clause."""
    return by_bull_rush(world, me, ev) or by_charge(world, me, ev)


@power("i3015p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy hits or misses you with a bull rush or a charge",
       on=(Trigger(Hit, both(targets_me, _shoved_or_charged),
                   "an enemy hits or misses you with a bull rush or charge"),
           Trigger(Miss, both(targets_me, _shoved_or_charged),
                   "an enemy hits or misses you with a bull rush or charge")))
def i3015p1(c: Cast) -> None:
    """"An enemy hits or misses you with a bull rush or charge attack: the
    triggering enemy takes 1d6 damage per plus and is knocked prone."

    **Both halves of "hits or misses" and both halves of "bull rush or
    charge".** The charge half was already declared and the bull rush half
    was the whole of the `dropped=`; `by_bull_rush` reads `as_` off the
    outcome, which is what the manoeuvre puts there.

    Four `Trigger`s in two, because the two events are separate classes and
    the predicate is the same sentence for both -- a `Miss` on a card that
    pays out either way is the half rows of this shape usually forget.
    """
    foe = _foe(c)
    if foe is None:
        return
    c.damage(f"{max(1, c.enhancement)}d6", on=foe)
    c.prone(on=foe)


@power("i3042p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit an enemy with an arcane attack power",
       on=Trigger(Hit, _my_power_with(Keyword.ARCANE, other_than="i3042p1"),
                  "you hit with an arcane power"))
def i3042p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    mate = next(
        (a for a in c.allies() if a != c.me and c.distance(to=a) <= 10
         and query.distance_between(c.world, a, foe) <= 5),
        None,
    )
    if mate is not None:
        c.bonus("attack", c.enhancement, on=mate, until=When.EONT,
                kind="power", when=_against(foe))


@power("i3072x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3072x1(c: Cast) -> None:
    c.resist(5, DamageType.RADIANT)


@power("i3072p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3072p1(c: Cast) -> None:
    """"Change the type" is two operations. `c.resist` files an undo on
    the hold it lays, so ending `i3072x1`'s hold by label puts the radiant
    resistance back where it came from and the new one is laid on top of
    nothing."""
    dtype = c.choose(
        [DamageType.FIRE, DamageType.LIGHTNING, DamageType.THUNDER],
        "what this armour turns instead",
    )
    if dtype is None:
        return
    c.end_effect(on=c.me, against="i3072x1")
    c.resist(5, dtype, until=When.ENCOUNTER)


@power("i3123x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3123x1(c: Cast) -> None:
    """`c.enemies` drops the dead, so the team is compared directly --
    otherwise the creature that just fell is never an enemy."""
    c.resist(3 + 2 * c.enhancement, DamageType.NECROTIC)

    def fell(ev: Dropped) -> None:
        who = getattr(ev, "actor", None)
        if not _enemy(c.world, c.me, who) or c.distance(to=who) > 1:
            return
        c.temp_hp(3 + c.enhancement, on=c.me)

    c.watch(Dropped, fell, until=When.ENCOUNTER, on=c.me)


@power("i454p1", level=3, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       trigger="an enemy misses you with a melee attack",
       on=Trigger(Miss, both(targets_me, by_melee), "an enemy misses you"))
def i454p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None:
        c.ongoing(5, DamageType.POISON, on=foe)
    c.shift(c.enhancement)


@power("i533x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i533x1(c: Cast) -> None:
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_burning())


@power("i540x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i540x1(c: Cast) -> None:
    """One at-will or encounter martial power of the armour's level or
    lower, stored in the armour until `i540p1` spends it.

    **No `out_of_combat=True`, and carrying one contradicted the paragraph
    below it.** That marker claims the row has nothing to say in a fight;
    this one arms at the start of one and writes the state `i540p1` spends
    during it, and `audit` reported it AWAKE on `RowStored` -- correctly
    attributed, `by="i540x1"`, at the row's own depth. A stow is not the
    `ItemConsumed` case `#1233` excused: that event is the *price* of
    using a thing out of combat, where this is the effect itself and the
    other half of the card reads it. #633.

    **Settled when the Property arms, which is the start of the fight.**
    The card says the storing happens during a rest and there is no
    persistence between encounters, so a rest-time choice and an
    arming-time choice are the same choice -- the argument
    `c.borrow_row` already makes about a character-creation one.

    "That you or an ally has" is the candidate set, so allies' known rows
    count and not merely the wielder's: this armour's whole point is
    carrying somebody else's trick. Filtered by the three things the card
    names -- the martial keyword, at-will or encounter, and *"cannot store
    a power of higher level than the armor"*, which is this row's own
    level.

    `c.store_row` and not `c.grant_row`: the latter hands the row to the
    **creature**, which would let the wielder use it as its own power for
    free, where the print has the armour hold it and charge a standard
    action and -- for an encounter power -- an action point. #720.
    """
    mine = c.world.need(c.me, Powers)
    seen: dict[str, None] = {}
    for who in (c.me, *c.within(100, side="ally")):
        held = c.world.get(who, Powers)
        if held is None:
            continue
        for ref in held.known:
            seen.setdefault(ref, None)
    offered = sorted(
        ref for ref in seen
        if (row := get(ref)) is not None
        and not row.unfinished
        and row.usage in (AT_WILL, ENCOUNTER)
        and Keyword.MARTIAL in (row.keywords or ())
        and (row.level or 0) <= 3
        # **A power, which a passive class feature is not.** `Powers.known`
        # holds features and traits beside powers, and the first thing this
        # stored was `cf:fighter-weaponmaster-f0` -- encounter usage, the
        # martial keyword, level 0, and `action=NONE` with no attack, so
        # `c.use_power` had nothing to run and `i540p1` spent an action
        # point on nothing. The card says "power"; in this engine a power
        # is the thing that costs an action.
        and row.action is not ActionType.NONE
    )
    if not offered:
        c.note(f"{c.ref}: nothing martial of its level to store")
        return
    pick = c.choose(offered, f"{c.ref}: the power stored in the armour")
    if pick:
        c.store_row(pick)
    _ = mine


@power("i540p1", level=3, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def i540p1(c: Cast) -> None:
    """Use the power the armour is holding; an encounter power costs an
    action point as well.

    `of="i540x1"` because the two halves of this card are two rows and the
    Property is the one that stored it. Nothing stored is nothing to use --
    the armour was never armed, or had no legal power to hold -- and the
    row says so rather than inventing one.

    **The action point is a cost and not a rider**, so a wielder who has
    none cannot use the stored power at all: `c.action_point` returns False
    when the pool is empty or the encounter's one has been spent, and the
    row stops there. Reading the usage off the registry rather than
    recording it at store time, so that a row re-pointed between the two
    halves cannot disagree with itself. #720.
    """
    ref = c.stored_row(of="i540x1")
    if not ref:
        c.note(f"{c.ref}: the armour is holding nothing")
        return
    row = get(ref)
    if row is not None and row.usage is ENCOUNTER and not c.action_point():
        c.note(f"{c.ref}: no action point to spend on {ref}")
        return
    c.use_power(ref, spend=False)


@power("i549x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i549x1(c: Cast) -> None:
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_burning())


@power("i549p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i549p1(c: Cast) -> None:
    """Both halves come off the hold: the number is `Effect.ongoing` and
    ending it is `c.end_effect`. "You can use this power when you are
    taking ongoing damage" is left as a body check rather than a
    `requires=`, because the burn is a hold and not a condition."""
    burn = _burn_on(c.world, c.me)
    if burn is None:
        return
    amount = burn.ongoing[0]
    c.end_effect(burn)
    c.regeneration(amount, until=When.ENCOUNTER, on=c.me)


@power("i664p1", level=3, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit a target after a charge",
       on=Trigger(Hit, both(by_me, by_charge), "you hit with a charge"))
def i664p1(c: Cast) -> None:
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    c.bonus("attack", 2, on=c.me, until=When.EOT, kind="power", once=True)
    c.basic(on=foe)


@power("i805p1", level=3, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION])
def i805p1(c: Cast) -> None:
    """The wall is the fiction; three squares of sightless teleport is the
    rule, and `c.teleport` already needs no line of sight."""
    c.teleport(3)


# -- level 4 ----------------------------------------------------------------


@power("i1012x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1012x1(c: Cast) -> None:
    """"The first attack made against you" is `once=True`, which spends
    the hold when the blow lands or misses."""
    c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER, kind="item", once=True)


@power("i1024x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1024x1(c: Cast) -> None:
    """The attack context carries the power, so the printed keywords are
    a gate -- unlike the same sentence written about a saving throw."""
    _defences(c, 2, on=c.me, until=When.ENCOUNTER, kind="item",
              when=_keyworded(Keyword.CHARM, Keyword.FEAR, Keyword.PSYCHIC))


@power("i1024p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=CloseBurst(1), target=EACH_ENEMY)
def i1024p1(c: Cast) -> None:
    c.penalty("attack", 2, until=When.SAVE_ENDS)


def _grabbed_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """Somebody has taken hold of me.

    `RelationSet`, not `ConditionApplied`: `Relations._apply_condition`
    writes the condition straight onto the component, so nothing
    announces a grab, a mark or a domination as a condition and a trigger
    declared on that one is silently false forever.
    """
    return (
        getattr(ev, "kind_", None) is Relation.GRABBED_BY
        and getattr(ev, "target", None) == me
        and getattr(ev, "source", None) != me
    )


@power("i1111p1", level=4, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET, trigger="another creature grabs you",
       on=Trigger(RelationSet, _grabbed_me, "you are grabbed"))
def i1111p1(c: Cast) -> None:
    """"You immediately use the escape action with a +5 bonus" is an
    attempt that can fail, not a cure -- so the damage is dealt either
    way, which is how the two clauses are printed. The grabber is read
    before the attempt, because a successful one clears the relation."""
    foe = next(iter(c.grabbed_by(on=c.me)), None) or _foe(c)
    c.escape(on=c.me, bonus=5)
    if foe is not None:
        c.flat(5, on=foe)


@power("i1175x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1175x1(c: Cast) -> None:
    c.resist(5, DamageType.PSYCHIC)


@power("i1175p1", level=4, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, trigger="an enemy hits you",
       on=Trigger(Hit, targets_me, "an enemy hits you"),
       keywords=[Keyword.AUGMENTABLE])
def i1175p1(c: Cast) -> None:
    c.insubstantial(on=c.me, until=When.EONT)
    if c.spend_points(1):
        c.phasing(on=c.me, until=When.EONT)


@power("i1181x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1181x1(c: Cast) -> None:
    """Armour does cost speed -- `chargen` folds `ARMOUR_SPEED` into
    `Movement.speed` when the character is built -- so the penalty is real
    and waiving it is a `speed` modifier of the same size. This card prints
    the speed clause alone and no check clause."""
    _no_armour_penalty(c, speed=True)


@power("i1181p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1181p1(c: Cast) -> None:
    c.bonus("damage", c.enhancement, on=c.me, until=When.EOT,
            when=_keyworded(Keyword.ARCANE))


@power("i1258p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.PSYCHIC, Keyword.AUGMENTABLE],
       trigger="you use a psychic power",
       on=Trigger(PowerUsed, _my_power_with(Keyword.PSYCHIC, other_than="i1258p1"),
                  "you use a psychic power"))
def i1258p1(c: Cast) -> None:
    spent = c.spend_points(4) or c.spend_points(2)
    dice = "3d6" if spent >= 4 else "2d6" if spent >= 2 else "1d6"
    for who in c.within(1):
        if who == c.me:
            continue
        c.damage(dice, dtype=DamageType.PSYCHIC, on=who)
        c.push(1, on=who)


@power("i1324p1", level=4, cls=ITEM, usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=SELF,
       trigger="you are subjected to an effect that a save can end",
       on=Trigger(EffectApplied, _save_ends_on_me, "a save-ends effect lands"),
       keywords=[Keyword.AUGMENTABLE])
def i1324p1(c: Cast) -> None:
    """`EffectApplied` rather than `ConditionApplied`: a hold that carries
    only ongoing damage imposes no condition and would never announce."""
    c.save(on=c.me, bonus=c.enhancement if c.spend_points(1) else 0)


@power("i1352x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1352x1(c: Cast) -> None:
    """The live `AttackResult` rides on `Hit` as a plain attribute and
    `Cast.crit` reads the flag back off it, so clearing it in the window
    before the hit is acted on is exactly `c.maximise(critical=True)` run
    backwards. The event's own copy goes too, for anything reading that."""

    def soften(ev: Hit) -> None:
        result = getattr(ev, "result", None)
        if result is None or not _crit_on_me(c.world, c.me, ev):
            return
        if c.roll("1d20") >= 16:
            c.crit_becomes(False, ev=ev)

    c.watch(Hit, soften, until=When.ENCOUNTER, on=c.me, window=Window.BEFORE)


@power("i1366x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1366x1(c: Cast) -> None:
    c.resist(5, DamageType.COLD)


@power("i1366p1", level=4, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.COLD],
       trigger="you are struck by a melee attack",
       on=Trigger(Hit, both(targets_me, by_melee), "a melee attack hits you"))
def i1366p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is None:
        return
    c.damage(f"{max(1, c.enhancement)}d6", dtype=DamageType.COLD, on=foe)
    c.immobilized(on=foe, until=When.EONT)


@power("i1392x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1392x1(c: Cast) -> None:
    """Attunement is a choice made when the armour is made."""


@power("i1392p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1392p1(c: Cast) -> None:
    """**Re-pointed off `c.racial_row()`, which is a different gap.**

    That symbol -- three rows, `feats/fighter_c.py` defines it -- means
    *"the page names a racial power in prose and we have no ref for it"*.
    That is not true here: the manifestation powers of this armour's race
    are all declared, by ref, in `races/powers_a.py` under the heading for
    them, and `c.grant_row` takes a ref. So nothing about this row is
    waiting on a name.

    What is missing is one thing and it is readable the day it lands. The
    choice is build-time -- made when the armour is made, not during a
    fight -- which is exactly what `Build.choices` records as
    `option:<ref>:<value>` and what `c.chosen_option(ref)` reads back.
    `chargen._build_options` already fills it for an **item** power and not
    only for a feat (`#1112` widened it for that reason); it fills it from
    `BUILD_OPTIONS`, and this row has no entry there. An entry would be the
    manifestation powers as refs, which is the form `f2694`'s entry already
    takes.

    Then the body is two calls: `c.grant_row` on the chosen ref, and
    `c.restore_use` on it for the printed second sentence when the wearer's
    own race already granted it. The entry belongs to `chargen/`, so it is
    not this file's to add, and `todo=` rather than `dropped=` because
    without the choice there is no ref and nothing at all to hand over.

    ## Written

    `BUILD_OPTIONS["i1392p1"]` carries the five manifestation refs --
    a gated copy of `races.powers_a.MANIFESTATIONS`, since `chargen`
    cannot import `content` -- so `_build_options` puts
    `option:i1392p1:<ref>` on `Build.choices` and `c.chosen_option`
    reads it back. `#1506`.

    Two calls, which is what the paragraph above predicted:
    `c.grant_row` on the chosen ref, and `c.restore_use` for the printed
    second sentence. **In that order and both, not one or the other.**
    `c.grant_row` lends a row to somebody who does not have it; a genasi
    of that manifestation already **has** it, so for them the grant is
    the no-op and `restore_use` is the whole of the card -- *"if you
    already have that racial power, you can use it a second time"*. The
    row cannot know which case it is in without asking, and asking is
    `c.knows`.

    `until=When.ENCOUNTER` is the printed *"until the end of the
    encounter"*, and it is `c.grant_row`'s default; passed explicitly
    because the card says it."""
    chosen = c.chosen_option(c.ref)
    if not chosen:
        return
    if c.knows(chosen) is None:
        c.grant_row(chosen, on=c.me, until=When.ENCOUNTER)
    else:
        # Already a manifestation power of this wearer's: the grant would
        # hand back a row they hold, so the card's second sentence is the
        # one that pays.
        c.restore_use(chosen, on=c.me)


@power("i1674p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET, trigger="you spend a healing surge",
       on=Trigger(SurgeSpent, about_me, "you spend a healing surge"),
       keywords=[Keyword.AUGMENTABLE])
def i1674p1(c: Cast) -> None:
    times = 3 if c.spend_points(1) else 2
    for mate in c.within(1, side="ally"):
        c.temp_hp(times * c.enhancement, on=mate)


@power("i1731x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1731x1(c: Cast) -> None:
    """A +1 item bonus on the extra save `cf:warden-f0` rolls, and on no
    other save.

    The feature now comes through as a ref, so both halves of the
    sentence can be asked. "Have the class feature" is `Powers.known`,
    read in the gate rather than at the top: a property that returns
    early lays nothing, and a row that lays nothing is indistinguishable
    from one that was never written.

    "At the start of your turn" is a **window**, not a duration. The
    feature rolls its throw from a `TurnStart` watcher in the ordinary
    `AFTER` window, so this opens the window in `BEFORE` and shuts it
    with a `late=True` subscription in `AFTER` -- which `Bus._run` puts
    behind every ordinary listener of that window. Between those two the
    only saves rolled are the feature's, and the ordinary end-of-turn
    ones are out of reach: `Effects` clocks those off `TurnEnd`.

    Shutting it on `TurnEnd` instead would have been the obvious way and
    would have paid the bonus on any save taken during the warden's own
    turn as well. "Each saving throw" is why the window is not simply
    spent by the first one: the daily beside this property rolls several
    inside it.
    """
    me = c.me
    window = {"open": False}

    def has_font() -> bool:
        known = c.world.get(me, Powers)
        return known is not None and "cf:warden-f0" in known.known

    def opened(ev: TurnStart) -> None:
        window["open"] = ev.actor == me and not ev.ghost and has_font()

    def shut(ev: TurnStart) -> None:
        if ev.actor == me:
            window["open"] = False

    hold = c.watch(TurnStart, opened, until=When.ENCOUNTER,
                   window=Window.BEFORE, on=me, label=c.ref)
    hold.subs.append(
        c.world.bus.on(TurnStart, shut, owner=me, late=True)
    )
    c.bonus("save", 1, on=me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: window["open"] and ctx["actor"] == me)


@power("i1731p1", level=4, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, trigger="you start your turn",
       on=Trigger(TurnStart, about_me, "you start your turn"))
def i1731p1(c: Cast) -> None:
    """"Against each" is `c.save` once per hold, each named by its own
    label: with no `against` the call takes whichever save-ends hold it
    finds first, so a failed one would be found again and the loop would
    never reach the second. The holds are snapshotted before rolling,
    because a successful save takes one out from under the walk.

    `cf:warden-f0` is a ref with a row behind it, so "and have the class
    feature" is a look in `Powers.known`."""
    known = c.world.get(c.me, Powers)
    if known is None or "cf:warden-f0" not in known.known:
        return
    for eff in sorted(c.world.effects.of(c.me), key=lambda e: e.id):
        if not eff.ended and eff.when is When.SAVE_ENDS:
            c.save(on=c.me, against=eff.label)


@power("i1870p1", level=4, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="a melee or ranged attack hits you",
       on=Trigger(DamageRolled, targets_me, "an attack hits you"))
def i1870p1(c: Cast) -> None:
    """Declared on the damage rather than the hit: `c.halve` works on a
    number that has been rolled and not yet dealt."""
    c.halve(c.trigger)


@power("i2017x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2017x1(c: Cast) -> None:
    """A pool that refills on an extended rest and is spent by the power
    beside it."""


@power("i2017p1", level=4, cls=ITEM, usage=AT_WILL, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you use an arcane power and make an attack roll",
       on=Trigger(AttackRolled, both(by_me, by_keyword(Keyword.ARCANE)),
                  "you roll an attack for an arcane power"))
def i2017p1(c: Cast) -> None:
    """**Re-pointed: a counted pool keyed by a string already exists.** The
    old note said an item with a pool of its own was not a thing `Magic`
    carries, which is true and is not the question -- the pool is
    `Powers.per_day`, which `c.per_day_left` and `c.spend_per_day` reach by
    any key at all. The key is the **item's** ref rather than this block's,
    because the charges belong to the suit: `i2017x1` is the Property that
    declares them and this is the only thing that spends them.

    An extended rest is exactly what a per-day count refreshes on, so the
    cadence is the printed one and not the per-encounter `c.charge_left`.

    How many charges there are is a column and never a number to write
    down: `c.enhancement` finds the plus of the piece this row came off.

    "Any number of unused charges" is a real choice and is offered as one.
    The engine with nobody playing takes the first option, so the list runs
    upward from one -- the cheap answer is the headless default and spending
    the lot stays available to whoever asks.

    `c.boost_roll` and not `c.bonus("attack")`: the roll that triggered this
    has already been summed, so a modifier laid here would be read by the
    *next* attack. The declared trigger is what binds `c.trigger`, which is
    where `boost_roll` looks for the roll. The one thing it cannot carry is
    the printed bonus *type* -- it adds to `AttackResult.total` directly --
    which costs nothing unless a second power bonus reaches the same roll.
    """
    pool = "i2017"
    limit = c.enhancement
    left = c.per_day_left(pool, limit)
    if left <= 0:
        return
    wanted = c.world.decide(c.me, "amount", [*range(1, left + 1), 0], "charges to spend")
    if not wanted:
        return
    spent = 0
    while spent < wanted and c.spend_per_day(pool, limit):
        spent += 1
    c.boost_roll(spent, kind="attack")


@power("i2023x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2023x1(c: Cast) -> None:
    c.resist(5, DamageType.FIRE)
    c.resist(5, DamageType.RADIANT)


@power("i2046x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2046x1(c: Cast) -> None:
    c.resist(5, DamageType.PSYCHIC)


@power("i2046p1", level=4, cls=ITEM, usage=DAILY, action=REACTION,
       reach=CloseBurst(1), target=EACH_ENEMY, keywords=[Keyword.PSYCHIC, Keyword.AUGMENTABLE],
       trigger="an enemy attack hits your Will",
       on=Trigger(AttackRolled, _hit_my_will, "an attack hits your Will"),
       augments=(Augment(1, reach=CloseBurst(2)),))
def i2046p1(c: Cast) -> None:
    """**Re-pointed, and written in the header.** `c.augment_area()` named a
    body verb for something that is declared data: `Augment` carries
    `reach`, and `dsl.reach_of(branch, augment)` is what the aiming asks,
    so the wider burst is in place *before* targets are chosen rather than
    a step too late. `battlemind/level_7.py` already widens one this way."""
    c.flat(3 + c.enhancement, dtype=DamageType.PSYCHIC)
    c.penalty("attack", 2, until=When.EONT, when=_against(c.me))


@power("i2088p1", level=4, cls=ITEM, usage=AT_WILL, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, charges=True)
def i2088p1(c: Cast) -> None:
    """The jump covers the ground and the swing still carries the charge.

    No single verb replaces a charge's run, and none is needed: the jump
    goes first, aimed at the target, and `c.run_at` then walks nothing at
    all -- it looks for a path *to a square beside the victim* and finds
    none to take once the jumper is already standing there. So
    `c.charge_at` still stamps `charge=True` onto the attack, which is
    what every charge rider reads.

    `//10` is the running start, the same divisor `monk`'s own jump row
    uses, and the distance is not capped by speed because `c.jump` pays
    for the move itself rather than drawing on the turn."""
    foe = c.target
    if foe is None:
        return
    c.jump(c.check("athletics").total // 10, toward=foe)
    c.charge_at(foe)


def _my_at_will_attacks(c: Cast) -> list[str]:
    """The at-will attack *powers* this character owns.

    The card names a set rather than a row, so the set is read off
    `Powers.all` the way `c.unspent` reads its own.

    **The engine's own two basics are not powers and are left out.** `mba`
    and `rba` are at-will and carry an attack, so an unfiltered read picks
    them up -- and filing the melee basic as a stand-in for the melee basic
    is a no-op, while filing the *ranged* basic into the charge window
    offers a bow shot at the end of a charge, which is not what "instead of
    a melee basic attack" says. Driven: without this the row filed
    `("mba", "p10469", "rba")`.
    """
    from combat_engine.engine.basic import MELEE, RANGED

    known = c.world.get(c.me, Powers)
    if known is None:
        return []
    out = []
    for ref in sorted(known.all):
        if ref in (MELEE, RANGED):
            continue
        p = get(ref)
        if p is not None and p.usage is AT_WILL and p.attack is not None:
            out.append(ref)
    return out


@power("i2088p2", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF)
def i2088p2(c: Cast) -> None:
    """`c.as_basic` is the answer to the old note's objection, which was
    about *timing*: it files the stand-in under the window that hands the
    swing out, and `actions._charges` reads its swings from
    `basic_options(world, actor, "charge")` -- so the swap is in place when
    the charge offers the attack rather than after the charge has resolved,
    which is where `c.charge_at` arrived.

    Several refs because the card names a set, not a row. Nothing is
    checked here on purpose: `basic_options` drops a row the character turns
    out not to own at the moment the swing is offered, which is later than
    this and therefore righter.

    `When.EOT`, so a free action bought for this turn's charge does not
    still be standing for the next one."""
    refs = _my_at_will_attacks(c)
    if refs:
        c.as_basic(*refs, window="charge", until=When.EOT)


@power("i2089x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2089x1(c: Cast) -> None:
    """`PowerResolved`, not `PowerUsed`: the announcement comes *before*
    the body runs, so on the earlier event the new shape is not on yet and
    the shift would be taken out of the old one."""

    def changed(ev: PowerResolved) -> None:
        if ev.actor == c.me and ev.power == "p5032":
            c.shift(1)

    c.watch(PowerResolved, changed, until=When.ENCOUNTER, on=c.me)


@power("i2089p1", keywords=[Keyword.BEAST_FORM], level=4, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF, requires=in_beast_form)
def i2089p1(c: Cast) -> None:
    """"Must end adjacent to an enemy" is the destination, not advice, so
    the square is chosen here rather than left to the decider. With no
    such square reachable the printed move cannot be made at all."""
    beside = [
        sq for sq in c.world.reachable_squares(c.me, 5)
        if any(
            query.distance_between(c.world, c.me, foe) >= 0
            and max(abs(sq[0] - s[0]), abs(sq[1] - s[1])) <= 1
            for foe in c.enemies()
            for s in query.squares(c.world, foe)
        )
    ]
    if not beside:
        return
    c.shift(5, to=c.choose(sorted(beside), "where to land"))


@power("i2151x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2151x1(c: Cast) -> None:
    def struck(ev: Hit) -> None:
        if not _my_power_with(Keyword.DIVINE)(c.world, c.me, ev):
            return
        _defences(c, 1, on=c.me, until=When.EONT, when=_from(ev.target))

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me)


@power("i2158p1", level=4, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an attack targets your Reflex defence",
       on=Trigger(AttackDeclared, _declared_on_my_ref,
                  "an attack targets your Reflex"))
def i2158p1(c: Cast) -> None:
    """The **defender's** side of a defence swap, which is why
    `c.attacks_defence` is not the verb: that one moves *this creature's own
    attacks* and gates on `ev.attacker`, so laying it on the triggering
    enemy would move all of that enemy's attacks against everybody, and
    would still miss every other attacker the printed duration covers.

    So it is written as the watch that verb is built out of.
    `AttackDeclared` carries `vs` and `resolve.roll` reads
    `vs = declared.vs`, so rewriting the field is the whole mechanism --
    but only in `Window.BEFORE`: `roll` is the resolve callback and an
    ordinary listener sees the event once the defence has been read.

    The triggering attack is rewritten directly rather than left to the
    watch, which is not yet laid when this interrupt runs."""
    ev = c.trigger
    if getattr(ev, "vs", None) == REF:
        ev.vs = AC

    def onto_ac(later: AttackDeclared) -> None:
        if later.target == c.me and later.vs == REF:
            later.vs = AC

    c.watch(
        AttackDeclared, onto_ac, until=When.EONT, on=c.me,
        window=Window.BEFORE,
    )


@power("i2162x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2162x1(c: Cast) -> None:
    def hurt(ev: DamageApplied) -> None:
        if ev.target != c.me or not by_melee(c.world, c.me, ev):
            return
        _defences(c, 1, on=c.me, until=When.SONT, kind="item")

    c.watch(DamageApplied, hurt, until=When.ENCOUNTER, on=c.me)


@power("i2277p1", level=4, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.HEALING, Keyword.TELEPORTATION],
       trigger="an attack damages you while you are bloodied",
       on=Trigger(DamageApplied, targets_me, "an attack damages you"))
def i2277p1(c: Cast) -> None:
    if not c.bloodied(on=c.me):
        return
    c.teleport(6)
    if c.may("spend a healing surge", who=c.me):
        c.surge(on=c.me)


@power("i2380x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2380x1(c: Cast) -> None:
    def mended(ev: Healed) -> None:
        if ev.target != c.me:
            return
        c.bonus(AC, 1, on=c.me, until=When.EONT, kind="item")

    c.watch(Healed, mended, until=When.ENCOUNTER, on=c.me)


@power("i2401x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2401x1(c: Cast) -> None:
    c.bonus("escape", 5, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i2401p1", level=4, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="an effect dazes, immobilizes, slows or stuns you",
       on=Trigger(ConditionApplied,
                  _condition_on_me(Condition.DAZED, Condition.IMMOBILIZED,
                                   Condition.SLOWED, Condition.STUNNED),
                  "one of those conditions lands on you"))
def i2401p1(c: Cast) -> None:
    c.save(on=c.me)


@power("i2413x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2413x1(c: Cast) -> None:
    """No sight needed by a tremorsense creature to detect you -- which
    every creature on this board already needs, so the body is
    deliberately empty.

    **Unmarked, and the marker was the reachability bug rather than the
    record of a gap.** `todo=` means refused in play, so an armour
    property whose benefit nobody could lose was the one thing its
    wearer could not have. #1501, the third instance of #1499.

    `query.sees_through` is the one thing that finds a hidden creature,
    and it consults `sees_invisible` and three `truesight*` keys and
    nothing else. Tremorsense is read in exactly two places --
    `query.sees_in` and `query.has_sense` -- and neither is on that
    path, so a creature with tremorsense cannot detect a hidden wearer
    *with or without* this armour. There is no bypass for the card to
    take away.

    Measured rather than read off the source, wearer hidden, asking
    whether the foe is still in `hidden_from(world, wearer)`:

    | granted to the foe | still hidden |
    |---|---|
    | nothing | yes |
    | tremorsense | yes |
    | truesight 10 | no |
    | see_invisible | no |

    The last two are what keep it from being vacuous: something *can*
    see through a hide, and tremorsense is not it.

    **Why the symbol kept moving**, so the next reader does not move it
    again. It was `c.unseen_by(sense=)`, which arrived -- and `todo.py`
    was right to report an arrived symbol on an unfinished row, because
    that verb serves the **opposite** sentence. `p16491` prints
    *"creatures can't use darkvision, blindsight, or tremorsense to
    detect you"*, which takes a sense away and does something, since
    darkness conceals again once the sense stops answering. This card
    takes a *bypass* away. Two rows, one word, opposite needs.

    `drivers.tremorsense_does_not_see_through_a_hide` is the guarantee
    and the condition for the `KNOWN_SILENT` entry: the day tremorsense
    is added to `sees_through`, it reds and names this row."""


@power("i2413p1", level=4, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.POISON],
       attack=Attack(vs=REF, printed=4),
       trigger="an enemy adjacent to you willingly moves",
       on=Trigger(MoveStart, _adjacent_enemy_moves("walk", "shift", "run"),
                  "an adjacent enemy moves"))
def i2413p1(c: Cast) -> None:
    """"Your level + 4" is written as a printed 4: the engine adds the
    level term itself, which is the same arithmetic."""
    if c.strike():
        c.flat(5, dtype=DamageType.POISON)
        c.immobilized(until=When.EONT)


@power("i2431x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2431x1(c: Cast) -> None:
    c.resist(5, DamageType.POISON)


@power("i2431p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy adjacent to you shifts",
       on=Trigger(MoveStart, _adjacent_enemy_moves("shift"),
                  "an adjacent enemy shifts"))
def i2431p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None:
        c.flat(5 + c.enhancement, on=foe)


@power("i2491x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2491x1(c: Cast) -> None:
    """See `_no_provoke_for_attacks`: the narrow sentence is one window
    and not every window, which is what `c.no_provoke` would have shut."""
    _no_provoke_for_attacks(c)


@power("i2887x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2887x1(c: Cast) -> None:
    """Initiative is a place in the order rather than a modifier, so the
    bonus is applied rather than stored."""
    c.initiative(c.enhancement, on=c.me)


@power("i2887p1", level=4, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, trigger="you roll initiative",
       on=Trigger(InitiativeRolled, about_me, "you roll initiative"))
def i2887p1(c: Cast) -> None:
    c.reroll_initiative(on=c.me)


@power("i2985x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2985x1(c: Cast) -> None:
    _death_save(c, 2)


@power("i2985p1", level=4, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, trigger="you fail a saving throw",
       on=Trigger(SavingThrow, about_me, "you roll a saving throw"))
def i2985p1(c: Cast) -> None:
    ev = c.trigger
    if ev is None or ev.saved:
        return
    ev.natural = 20
    ev.saved = True


@power("i3132x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3132x1(c: Cast) -> None:
    """`c.terrain` is what "in snowy or icy environments" asks, so the
    Stealth half is armed only where the fight is being had."""
    c.resist(3 + 2 * c.enhancement, DamageType.COLD)
    if c.terrain("snow") or c.terrain("ice"):
        c.bonus("skill:stealth", c.enhancement, on=c.me,
                until=When.ENCOUNTER)


@power("i3132p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3132p1(c: Cast) -> None:
    """`c.aura` takes no `difficult`, but the `Zone` it spawns carries the
    flag and `Zones.difficult_squares` reads it off every zone, aura or
    not -- so the missing verb was a keyword argument and not a mechanism.
    "For creatures other than you" is the exemption rather than a second
    zone, and the printed minor action to switch it off is `c.endable` on
    the zone's own hold."""
    zid = c.aura(1, until=When.ENCOUNTER)
    zone = c.world.get(zid, Zone)
    if zone is None:
        return
    zone.difficult = True
    c.world.zones.refresh()
    c.ignores_difficult(on=c.me, until=When.ENCOUNTER)
    c.endable(zone.effect, MINOR)


@power("i451x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i451x1(c: Cast) -> None:
    c.resist(1)


@power("i507x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i507x1(c: Cast) -> None:
    """The save bonus is gated on the hold carrying one of the two
    conditions; the escape bonus is the armour's own plus."""
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_holding(Condition.RESTRAINED, Condition.IMMOBILIZED))
    c.bonus("escape", c.enhancement, on=c.me, until=When.ENCOUNTER,
            kind="item")


@power("i530x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i530x1(c: Cast) -> None:
    dtype = c.choose(
        [d for d in _RESIST_LIST if d is not DamageType.PSYCHIC],
        "the damage type this armour turns",
    )
    if dtype is not None:
        c.resist(5, dtype)


@power("i530p1", level=4, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="you take damage of a type this armour does not turn",
       on=Trigger(DamageApplied, targets_me, "you take damage"),
       keywords=[Keyword.AUGMENTABLE])
def i530p1(c: Cast) -> None:
    """"The armour's resistance changes" is two operations: `i530x1`'s
    hold goes -- `c.resist` files an undo on it, so ending it puts the old
    number back -- and the new one is laid in its place."""
    dtype = getattr(c.trigger, "dtype", None)
    if dtype is None:
        return
    c.end_effect(on=c.me, against="i530x1")
    c.resist(5, dtype, until=When.ENCOUNTER)
    if c.spend_points(1):
        c.resist(5, dtype, until=When.EONT)


@power("i535x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i535x1(c: Cast) -> None:
    c.bonus("skill:bluff", c.enhancement, on=c.me, until=When.ENCOUNTER,
            kind="item")
    c.bonus("skill:intimidate", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")
    _defences(c, 2, on=c.me, until=When.ENCOUNTER, kind="item",
              when=lambda ctx: c.cursed(on=ctx.get("attacker")))


@power("i535p1", level=4, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(10), target=ONE_CREATURE)
def i535p1(c: Cast) -> None:
    """The printed benefit is *which* enemy may be cursed, so the row is
    simply the curse aimed where the player wants it."""
    c.curse()


@power("i536x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i536x1(c: Cast) -> None:
    """`query.surge_value` reads `Mods.total`, so the raise is an ordinary
    modifier. The number is the armour's own enhancement bonus."""
    c.bonus("surge_value", c.enhancement, on=c.me, until=When.ENCOUNTER,
            kind="item")


@power("i610x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, )
def i610x1(c: Cast) -> None:
    """Initiative off the enhancement, and a free hand whenever you want.

    "As a free action, you can draw a sheathed weapon or retrieve a stowed
    item" is a cost reduction on an action the engine already offers --
    `actions._wielding` charges the printed minor -- so it is written
    against the creature rather than as something this row does.

    The old note here said the draw "costs no action the engine charges",
    which was simply wrong about `_wielding`.
    """
    c.initiative(c.enhancement, on=c.me)
    c.draws_free()
@power("i632p1", level=4, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally near your spirit companion hits an enemy",
       on=Trigger(Hit, _ally_hits, "an ally hits an enemy"),
       keywords=[Keyword.SPIRIT])
def i632p1(c: Cast) -> None:
    """The companion is the centre of both halves, so the distance is
    measured from it rather than from you."""
    spirit = c.companion()
    if spirit is None:
        return
    for mate in [c.me, *c.allies()]:
        if query.distance_between(c.world, spirit, mate) <= 5:
            c.temp_hp(5 + c.con_mod, on=mate)


@power("i669x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i669x1(c: Cast) -> None:
    c.resist(5, DamageType.FIRE)
    c.resist(5, DamageType.NECROTIC)


@power("i699p1", level=4, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF)
def i699p1(c: Cast) -> None:
    if c.bloodied(on=c.me):
        c.resist(10, until=When.EONT)


@power("i728p1", level=4, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you or an ally within 5 squares bloodies an enemy",
       on=Trigger(Bloodied, _we_bloodied_one, "you or an ally bloodies an enemy"))
def i728p1(c: Cast) -> None:
    """The payout goes to whoever struck the blow, which `Bloodied.source`
    names, and it runs on that creature's own clock -- `When.EOTNT`, not
    the wearer's `EONT`."""
    who = getattr(c.trigger, "source", None)
    if who is not None:
        c.bonus(AC, 2, on=who, until=When.EOTNT, kind="power")


@power("i993x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i993x1(c: Cast) -> None:
    c.bonus(WILL, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.bloodied(on=c.me))


# -- level 5 ----------------------------------------------------------------


@power("i1041x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1041x1(c: Cast) -> None:
    c.resist(5, DamageType.NECROTIC)
    c.resist(5, DamageType.POISON)


@power("i1041p1", level=5, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.NECROTIC],
       trigger="an enemy hits you with a melee attack",
       on=Trigger(Hit, both(targets_me, by_melee), "an enemy hits you"))
def i1041p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None:
        c.damage("1d10", c.cha_mod, dtype=DamageType.NECROTIC, on=foe)


@power("i1211x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1211x1(c: Cast) -> None:
    """`SurgeSpent` rather than `Healed`: the card pays on the surge, so a
    second wind and an ally's heal that spends one both count, and a heal
    that spends none does not."""

    def spent(ev: SurgeSpent) -> None:
        if ev.actor == c.me and in_beast_form(c.world, c.me):
            c.heal(2, on=c.me)

    c.watch(SurgeSpent, spent, until=When.ENCOUNTER, on=c.me)


@power("i1211p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING])
def i1211p1(c: Cast) -> None:
    c.surge(on=c.me)


@power("i1227p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
)
def i1227p1(c: Cast) -> None:
    """"By one of your encounter or daily powers" is dropped: `Healed`
    names the source and the number and not the row that did it, so the
    top-up pays out on any healing of mine."""

    def mended(ev: Healed) -> None:
        # "Healed by one of your encounter powers or daily powers", which
        # `Healed.power` makes askable.
        if ev.source != c.me or not c.healed_by(
            ev, usage=(ENCOUNTER, DAILY)
        ):
            return
        c.heal("1d10", plus=c.cha_mod, on=ev.target)

    c.watch(Healed, mended, until=When.EOT, on=c.me)


@power("i1522x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1522x1(c: Cast) -> None:
    """**Re-pointed off `Healed.surge`, and the row is exact now rather than
    wide.** The narrowing the old marker asked for is already announced
    under another name: `SurgeSpent` carries `source` -- whose power made
    the surge happen -- beside `actor`, whose surge it was. Watching
    `Healed` instead, which is what this did, paid the bonus out on every
    heal the wearer handed an ally, surge or no.

    The wearer is still left out, as before: a second wind spends a surge
    with `source` and `actor` both the wearer and is not a healing power,
    and the two cannot be told apart from here."""

    def spent(ev: Any) -> None:
        if ev.source != c.me or ev.actor == c.me:
            return
        c.heal(c.enhancement, on=ev.actor)

    c.watch(SurgeSpent, spent, until=When.ENCOUNTER, on=c.me)


@power("i2013p1", level=5, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.HEALING],
       trigger="an ally within 5 squares hits a flanked enemy with a melee attack",
       on=Trigger(DamageApplied, _ally_flanking_melee_hit,
                  "an ally hits a flanked enemy in melee"))
def i2013p1(c: Cast) -> None:
    """The last of the marker was "`DamageApplied` names no power", and it
    does: `detail` is the ref of whatever dealt the blow, and
    `triggers._power_of` reads exactly that field to look the reach up --
    which is how `by_melee` tells a melee swing from a burst or a burn on a
    damage event.

    So the whole trigger is askable on the event that also carries the
    number, and the row is declared there rather than on `Hit`, where the
    trigger would be askable and the payout would not."""
    ev = c.trigger
    c.heal(ev.amount // 2, on=ev.source)


@power("i2049p1", level=5, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF, trigger="an enemy hits you",
       on=Trigger(AttackDeclared, _hit_my_ac, "an enemy attacks your AC"))
def i2049p1(c: Cast) -> None:
    """An interrupt has to arrive before the roll, so this answers the
    declaration; `once=True` spends it on that one attack."""
    c.bonus(AC, 2, on=c.me, until=When.EOT, kind="power", once=True)


@power("i2124x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2124x1(c: Cast) -> None:
    c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.points() >= 1)


@power("i2124p1", level=5, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2124p1(c: Cast) -> None:
    c.shift(1)


@power("i2445p1", level=5, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you take damage from an attack",
       on=Trigger(DamageApplied, targets_me, "you take damage"),
       keywords=[Keyword.AUGMENTABLE])
def i2445p1(c: Cast) -> None:
    if c.spend_points(1):
        c.conceal(on=c.me, until=When.EONT, total=True)
        mate = next(iter(c.within(3, side="team")), None)
        if mate is not None:
            c.conceal(on=mate, until=When.EONT, total=True)
        return
    c.conceal(on=c.me, until=When.EONT)
    for mate in c.within(3, side="team"):
        c.conceal(on=mate, until=When.EONT)


@power("i2446x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2446x1(c: Cast) -> None:
    """See `_no_provoke_for_attacks`, and `i2491x1`, which prints the same
    sentence the other way round."""
    _no_provoke_for_attacks(c)


@power("i2446p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF)
def i2446p1(c: Cast) -> None:
    """"In bright light, your space and all adjacent squares become
    shrouded in dim light" -- so the shroud is a zone of dim light laid on
    the caster's own footprint and its neighbours, which conceals whoever
    stands in it from anyone without low-light vision.

    The "in bright light" condition is the card narrowing itself: shrouding
    an already-dim square buys nothing, and `query.light_level` returning
    anything but bright is exactly that case."""
    if c.unlit():
        return
    c.zone(spread({c.here}, 1), label=c.ref, until=When.EONT,
           obscured="dim")


@power("i2465p1", level=5, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an attack gives you ongoing damage",
       on=Trigger(EffectApplied, _gains_burn(), "you gain ongoing damage"))
def i2465p1(c: Cast) -> None:
    """"An equal amount" is read off the hold rather than off
    `EffectApplied`, which announces a label and a duration and not the
    number -- see `_burn_on`. Untyped going back, as the card prints."""
    burn = _burn_on(c.world, c.me)
    foe = _foe(c)
    if burn is None or foe is None:
        return
    c.ongoing(burn.ongoing[0], on=foe, until=When.SAVE_ENDS)


@power("i2497x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2497x1(c: Cast) -> None:
    c.resist(5, DamageType.LIGHTNING)


@power("i2497p1", level=5, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, trigger="you take lightning damage",
       on=Trigger(DamageApplied, _typed_damage_on_me(DamageType.LIGHTNING),
                  "you take lightning damage"))
def i2497p1(c: Cast) -> None:
    """Both contexts carry the power, so "this armour's daily" is a gate
    on the ref rather than a flag hung on the other row."""
    mine = "i2497p2"
    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("power") == mine)
    c.bonus("damage", 0, dice="1d10", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("power") == mine)


@power("i2497p2", level=5, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.LIGHTNING],
       attack=Attack(vs=FORT, printed=8),
       trigger="an enemy adjacent to you targets you with an attack",
       on=Trigger(AttackDeclared, both(targets_me, by_melee),
                  "an adjacent enemy attacks you"))
def i2497p2(c: Cast) -> None:
    if c.strike():
        c.damage("2d10", dtype=DamageType.LIGHTNING)
        c.dazed(until=When.EONT)


@power("i2529p1", level=5, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, trigger="you make a check to jump",
       on=Trigger(SkillCheck, about_me, "you make a skill check"))
def i2529p1(c: Cast) -> None:
    """A jump is its own verb rather than a check with a distance, so the
    extra squares are jumped rather than added to the roll."""
    c.jump(c.enhancement, on=c.me)


@power("i2727p1", level=5, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an effect dazes or stuns you",
       on=Trigger(ConditionApplied,
                  _condition_on_me(Condition.DAZED, Condition.STUNNED),
                  "you are dazed or stunned"))
def i2727p1(c: Cast) -> None:
    c.save(on=c.me)


@power("i2814x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2814x1(c: Cast) -> None:
    """*"When a power or class feature calls on your Intelligence modifier
    to determine a value other than your attack bonus, add 1 to that
    value. This does not change your Intelligence modifier for any other
    purpose."*

    **Written, and the marker's analysis was right about the shape.** An
    ability modifier was read straight off `Stats` wherever a row asked,
    and nothing in that read consulted a modifier. The card excepts the
    attack bonus, so what it needed was a read that could tell the two
    apart, and all three kinds of caller went to `Stats.mod` directly:

    * the six `c.str_mod` ... `c.cha_mod` properties, which is what
      content actually writes;
    * `c.mod(ability)`, for the row that names the ability at runtime;
    * `c._attack_bonus`, which is the one the card excludes.

    `Cast._raised_mod` is the one door the first two share and the third
    does not, so adding to it pays every `c.int_mod` in the tree and
    leaves the attack bonus alone. Adding to `Stats.mod` would have paid
    the excepted case; adding to `c.mod` alone would have missed most of
    the call sites. #1518.

    **The last printed sentence falls out of the shape.** The raise is a
    `Mod` under `ability:int`, not a field on `Stats`, so `c.score` --
    which a printed "Intelligence 15" Requirement reads -- is untouched.

    `kind="item"` is a real non-stacking category here rather than
    decoration: two such items would not add up."""
    c.ability_bonus(Ability.INT, 1, on=c.me)


def _starts_a_charge(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "actor", None) == me and getattr(ev, "kind_", "") == "charge"


@power("i3119p1", level=5, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION],
       trigger="you start a charge",
       on=Trigger(MoveStart, _starts_a_charge, "you start a charge"))
def i3119p1(c: Cast) -> None:
    """**Re-pointed, and the row fires at the printed moment now.**
    `MoveStart.charge` named a field that does not exist, and the one that
    does says it: `movement.walk` is passed `kind="charge"` by
    `actions.perform` (#301) and stamps `ev.kind_` on every emission. So the
    charge *is* knowable before the run, and this no longer waits for the
    swing to be declared -- which was strictly weaker than print, since the
    whole value of the clause is crossing the ground unseen."""
    c.invisible(on=c.me, until=When.EOT)


@power("i3122p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(5), target=ONE_CREATURE)
def i3122p1(c: Cast) -> None:
    """"Until that enemy drops below 1 hit point" is free: `c.enemies`
    leaves out the dead, so the gate stops holding when it falls."""
    foe = c.target
    if foe is None:
        return
    best = max(_ALL_DEFENCES, key=lambda d: query.defence(c.world, foe, d))
    c.bonus(best, 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: foe in c.enemies())


@power("i3125x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3125x1(c: Cast) -> None:
    c.bonus("skill:stealth", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i3125p1", level=5, cls=ITEM, usage=ENCOUNTER, action=STANDARD,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION])
def i3125p1(c: Cast) -> None:
    """"Until you attack" wants no watch: invisibility is `HIDDEN_FROM`
    and `resolve.attack` clears it for whoever swung, after the swing has
    had the benefit. "You can end this effect as a minor action" is
    `c.endable`, which puts a `drop` on the wearer's action menu."""
    c.endable(c.invisible(on=c.me, until=When.ENCOUNTER))


@power("i3424x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3424x1(c: Cast) -> None:
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_burning(DamageType.FIRE))


@power("i3424p1", level=5, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE],
       trigger="you take damage from an enemy attack",
       on=Trigger(DamageApplied, targets_me, "you take damage"))
def i3424p1(c: Cast) -> None:
    """`c.burns` is the once-a-turn payout the printed aura wants."""
    ring = c.aura(1, until=When.EONT)
    c.burns(ring, 3 + c.enhancement, DamageType.FIRE)


@power("i3425x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3425x1(c: Cast) -> None:
    """"Ongoing damage that has a type" is every burn but the untyped
    one, which the effect itself says."""

    def gate(ctx: dict[str, Any]) -> bool:
        burn = getattr(ctx.get("effect"), "ongoing", None)
        return burn is not None and burn[1] is not DamageType.UNTYPED

    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item", when=gate)


@power("i3425p1", level=5, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="you take damage that has a type",
       on=Trigger(DamageApplied, targets_me, "you take damage"))
def i3425p1(c: Cast) -> None:
    """**Re-pointed: `c.bonus` does carry a damage type.** `dtype=` is on the
    signature and is read for `"damage"` and `"crit_damage"`, so the extra
    die is of the triggering type rather than untyped -- which is the whole
    of what the card prints. `DamageApplied.dtype` is where that type comes
    from.

    The guard is the card's own Requirement: "damage that has a type", so an
    untyped blow gives nothing to copy and the row pays nothing. It is asked
    in the body because `targets_me` is shared with four other rows here.

    **The unspent half is written, and needed no new verb.** `Effects.end`
    emits `EffectExpired(what=str(eff), why=...)` for every non-instant
    effect, and the two endings this row has to tell apart carry different
    words: a spent `once=True` damage bonus is ended by `spend_damage` with
    `why="used"`, and the clock running out is ended by the turn-end sweep
    with `why="end of turn"`. So the test is for the sweep's word rather
    than merely "not used" -- any other ending (the fight finishing,
    somebody stripping the hold) is not the card's "you do not make an
    attack" and pays nothing.

    `str(eff)` is `e{id}[label, when]`, so the tag identifies this one hold
    and a leftover watcher can never fire for somebody else's.

    **The watcher is armed on the encounter and not on the hold.** An
    effect's own subscriptions are torn down in `end` *before* it announces
    its expiry, so a watch hung on the hold would never hear it -- `p10250`
    carries the same note for the same reason.

    "The power is not expended" is `c.restore_use`, which hands back the
    use this firing spent."""
    hurt = getattr(c.trigger, "dtype", None)
    if hurt is None or hurt is DamageType.UNTYPED:
        return
    me, ref = c.me, c.ref
    hold = c.bonus("damage", 0, dice="1d6", dtype=hurt, on=me,
                   until=When.EONT, once=True)
    if hold is None:
        return
    tag = str(hold)

    def unspent(ev: EffectExpired) -> None:
        if ev.what != tag or ev.why != "end of turn":
            return
        c.damage("1d6", dtype=hurt, on=me)
        c.restore_use(ref, on=me)

    c.watch(EffectExpired, unspent, until=When.ENCOUNTER, on=me,
            label=f"{ref} unspent")


@power("i461x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i461x1(c: Cast) -> None:
    """The cap is the heroic one; the paragon ceilings are out of scope."""
    value = max(0, min(c.dex_mod, 1))
    if value:
        c.bonus(AC, value, on=c.me, until=When.ENCOUNTER, kind="item",
                when=lambda ctx: not c.bloodied(on=c.me))


@power("i466x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i466x1(c: Cast) -> None:
    """What is stowed, and what that turns, is settled on an extended
    rest."""


@power("i545p1", level=5, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=Melee(1), target=ONE_CREATURE)
def i545p1(c: Cast) -> None:
    """`world.effects.of` is how the rest of the tree reads somebody
    else's holds, so the marker was asking for a reader that is already
    reachable; `c.transfer` then moves one intact -- conditions, burn and
    saving throw together.

    The last clause rides the `SavingThrow` read-back: the throw is
    announced before it is acted on, so refusing it until the end of my
    next turn is `ev.saved = False` and not a modifier, which could only
    make the throw harder and never impossible."""
    mate = c.target
    if mate is None or not c.adjacent(mate):
        return
    held = [
        eff for eff in sorted(c.world.effects.of(mate), key=lambda e: e.id)
        if not eff.ended and eff.when is When.SAVE_ENDS
    ]
    picked = c.choose(held, "which effect to take on")
    if picked is None:
        return
    moved = c.transfer(picked, to=c.me)
    if moved is None:
        return
    mine = f"e{moved.id}["

    def too_soon(ev: SavingThrow) -> None:
        if ev.actor == c.me and mine in ev.against:
            ev.saved = False

    c.watch(SavingThrow, too_soon, until=When.EONT, on=c.me)


@power("i545p2", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(5), target=ONE_ALLY, keywords=[Keyword.HEALING])
def i545p2(c: Cast) -> None:
    """You spend the surge; the ally heals "as though" one had been
    spent, so none leaves their pool.

    **`ONE_ALLY`, and it was `ONE_CREATURE` by default rather than by
    decision.** `#1139`. The card prints *"One ally within 5 squares of
    you regains hit points"* -- there is no enemy in it -- and a row with
    no `target=` line inherits `dsl.ONE_CREATURE`, whose pool is the
    **enemy** side. Measured: with every enemy down and two allies
    standing, `candidates` returned `[]`, so the one moment this item is
    most wanted was the one it could not be used in.

    The chosen ally is honoured now rather than discarded. The search
    stays as the fallback, because `c.target` is None on a body run
    without a pick -- which is how the audit board poses a row.
    """
    mate = c.target
    if mate is None:
        mate = next(iter(c.within(5, side="ally")), None)
    c.spend_surge(on=c.me)
    if mate is not None:
        c.heal(c.surge_value(of=mate), on=mate)


@power("i603p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i603p1(c: Cast) -> None:
    """See `_erode`. "Each time an attack hits your AC", so the trigger is
    the hit and the defence it was aimed at, not every attack."""
    _erode(
        c,
        c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER, kind="power"),
        Hit,
        _hit_my_ac,
    )


@power("i626x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind while you are bloodied",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def i626x1(c: Cast) -> None:
    """Bloodied is asked of the world before the hit points come back,
    which is what `SecondWind` being announced ahead of the healing is
    for. Heroic tier, so 1d10; the level steps are paragon and epic."""
    if c.bloodied(on=c.me):
        c.heal("1d10", on=c.me)


@power("i721x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i721x1(c: Cast) -> None:
    c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.bloodied(on=c.me))
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: c.bloodied(on=c.me))


# -- level 6 ----------------------------------------------------------------


@power("i1375x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1375x1(c: Cast) -> None:
    """The bargain is between the first throw of a turn and the second, so
    the count resets when the turn does. Written on the `SavingThrow`
    read-back for the same reason `_death_save` is: a standing modifier
    cannot tell one throw from the next, and this one has to pay the
    second throw back for what the first was lent.

    Death saves are left out. There is only ever one a turn, so the second
    half of the bargain could never be collected."""
    run = {"n": 0, "taken": False}

    def reset(ev: TurnStart) -> None:
        if ev.actor == c.me and not getattr(ev, "ghost", False):
            run["n"], run["taken"] = 0, False

    def rider(ev: SavingThrow) -> None:
        if ev.actor != c.me or ev.against == "death":
            return
        run["n"] += 1
        if run["n"] == 1:
            run["taken"] = c.may("gamble on the first saving throw", who=c.me)
            if not run["taken"]:
                return
            ev.bonus += 2
        elif run["n"] == 2 and run["taken"]:
            ev.bonus -= 2
        else:
            return
        ev.saved = ev.natural + ev.bonus >= 10

    c.watch(TurnStart, reset, until=When.ENCOUNTER, on=c.me)
    c.watch(SavingThrow, rider, until=When.ENCOUNTER, on=c.me)


@power("i1375p1", level=6, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, trigger="an enemy hits you",
       on=Trigger(AttackRolled, _rolled_on_me, "an enemy hits you"))
def i1375p1(c: Cast) -> None:
    """`c.reroll_attack` sets `critical` from the new face; the card says
    the second result crits whatever it shows, so the flag is set again
    afterwards. `AttackRolled` is the window for both: `Hit` is announced
    with the flag already copied off the result."""
    if not c.reroll_attack(keep="new"):
        return
    result = getattr(c.trigger, "result", None)
    if result is not None and result.hit:
        c.crit_becomes(True)


@power("i1615p1", level=6, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POLYMORPH],
       out_of_combat=True)
def i1615p1(c: Cast) -> None:
    """A disguise: the armour bonus it gives up is a column, and the
    Bluff check is not a fight."""


@power("i2715p1", level=6, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2715p1(c: Cast) -> None:
    """Putting the armour away and calling it back."""


# -- level 7 ----------------------------------------------------------------


@power("i1037x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1037x1(c: Cast) -> None:
    """**The 3 is not a literal**, which is what the old marker here
    assumed. `turns._death_save` kills on
    `health.failures >= health.dies_at_failures` and `c.dies_at_failures`
    is the one door to that field -- `p4288` moves it *down* to two off the
    same verb, so this is the same clause in the other direction.

    `When.ENCOUNTER` because a trait is re-armed at the start of every
    fight, and the hold puts back whatever the threshold was rather than
    the printed 3."""
    c.dies_at_failures(4, on=c.me, until=When.ENCOUNTER)


@power("i1037p1", level=7, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, trigger="you roll a death saving throw",
       on=Trigger(SavingThrow, _my_death_save, "you roll a death save"))
def i1037p1(c: Cast) -> None:
    """The throw is announced with `bonus=0` and read back, which is the
    only door a death-save modifier has."""
    ev = c.trigger
    if ev is None:
        return
    ev.bonus += 2
    ev.saved = ev.natural + ev.bonus >= 10


@power("i1039x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1039x1(c: Cast) -> None:
    _auto_save(c, "ongoing", "necrotic")


@power("i1039p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.NECROTIC])
def i1039p1(c: Cast) -> None:
    _spikes(c, "1d8", c.con_mod, DamageType.NECROTIC, When.EONT)


@power("i1261x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1261x1(c: Cast) -> None:
    """"Nothing adds one to `Gear.weapons` from a body" is stale --
    `c.as_weapon` does, and was written for the same shape, a shield that is
    also a weapon. It carries the item's own enhancement, which is this
    card's last sentence.

    Two approximations, both the verb's and both recorded in its docstring.
    It files the profile as a simple weapon where this card prints a
    military one and then grants proficiency anyway, so the outcome the card
    describes is the one that lands. And the claw arrives **stowed** rather
    than held, so `actions._wielding` offers it: laying it in hand would
    silently disarm whatever the wearer was already holding.

    **`hands="one-handed"`, and it was `1`.** `Weapon.hands` holds the
    printed phrase, not a count -- `Gear.proficient_with` builds a band key
    off `arm.hands.lower()`, so an `int` is an `AttributeError` on the first
    proficiency test any character with a band makes. `c.as_weapon`'s own
    docstring records that its annotation once said `int` "and one caller
    obliged"; this was that caller, still obliging after the annotation was
    corrected. #562, which found it by deriving the field in
    `Weapon.__post_init__` and turning a latent crash into an immediate
    one."""
    c.as_weapon(
        damage="1d8", group="light blade", proficiency=3, hands="one-handed",
        on=c.me, until=When.ENCOUNTER,
    )


@power("i1261p1", level=7, cls=ITEM, usage=ENCOUNTER, action=STANDARD,
       reach=CloseBurst(1), target=EACH_ENEMY)
def i1261p1(c: Cast) -> None:
    """Re-aimed, because the half it was waiting on landed and a narrower
    half did not. The claw now exists -- `i1261x1` above puts the profile in
    `Gear.weapons` -- so `c.grant_weapon()` is no longer what this wants.

    What is still missing is naming it in the swing. `c.basic` deliberately
    uses "whichever row that creature's basic attack *is*" and takes `on`,
    `who`, `ranged` and `window` but nothing saying *with what*, and `as_`
    on `c.attack` names which swing it is rather than which weapon. So the
    burst plays and each blow is struck with whatever the wearer holds.

    **Re-checked for a verb under another name, because that is what most
    of these turn out to be, and there is none.** The nearest thing is
    `hand=` on `c.attack`, which picks main or off hand out of what is
    already held -- and `i1261x1` files the claw **stowed** on purpose, so
    it is in neither. `c.as_weapon` has no way to put it in hand and laying
    it there would silently disarm the wearer. Rolling the burst longhand
    through `c.attack` would also stop it being a basic attack, which is
    the word the card prints and what every rider keyed on one reads.
    `i2122p1` waits on the same gap under `Cast.basic(hand=)`; `f977`
    shares this symbol, which is the larger group of the two."""
    c.basic(with_="i1261x1")


@power("i1598p1", level=7, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.FIRE],
       trigger="you are marked",
       on=Trigger(RelationSet, _relation_on_me(Relation.MARKED_BY),
                  "you are marked"))
def i1598p1(c: Cast) -> None:
    foe = _foe(c)
    c.cure(Condition.MARKED, on=c.me)
    if foe is not None:
        c.flat(5, dtype=DamageType.FIRE, on=foe)


@power("i1660p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you miss with an attack that targets Will",
       on=Trigger(AttackRolled, _missed_by_me_vs_will,
                  "you miss against Will"))
def i1660p1(c: Cast) -> None:
    """Declared on the roll, not on `Miss`, because only the roll says
    which defence was aimed at."""
    c.reroll_attack(keep="new", bonus=c.enhancement)


@power("i1803x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1803x1(c: Cast) -> None:
    def ran(ev: AttackDeclared) -> None:
        if getattr(ev, "attacker", None) != c.me:
            return
        if not by_charge(c.world, c.me, ev):
            return
        c.bonus(AC, 1, on=c.me, until=When.EONT)

    c.watch(AttackDeclared, ran, until=When.ENCOUNTER, on=c.me)


@power("i1803p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you hit with a charge attack",
       on=Trigger(Hit, both(by_me, by_charge), "you hit with a charge"))
def i1803p1(c: Cast) -> None:
    """"Or" is a choice, so it is asked."""
    if c.may("spend a healing surge", who=c.me):
        c.surge(on=c.me, bonus=c.enhancement)
    else:
        c.save(on=c.me, bonus=c.enhancement)


@power("i2127x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2127x1(c: Cast) -> None:
    c.bonus("skill:stealth", 2, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i2127p1", level=7, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, trigger="you shift one or more squares",
       on=Trigger(MoveEnd, about_me, "you finish a move"))
def i2127p1(c: Cast) -> None:
    """Half of a +1 is nothing, which is what the card says at heroic."""
    if getattr(c.trigger, "kind_", "") != "shift":
        return
    extra = c.enhancement // 2
    if extra:
        c.shift(extra)


@power("i2440p1", level=7, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF, trigger="you become bloodied",
       on=Trigger(Bloodied, about_me, "you become bloodied"))
def i2440p1(c: Cast) -> None:
    c.insubstantial(on=c.me, until=When.EONT)


def _at_the_edge(ctx: dict[str, Any]) -> bool:
    """The one throw in the game made to avoid forced movement.

    `falling.catches_itself` is PHB p284's "catching yourself" -- a save
    taken the instant a push, pull or slide would carry the creature over a
    drop -- and `when_="edge"` is on it for exactly this reason (#671): it
    is not the ordinary end-of-turn throw and must not be mistaken for one.
    `movement._over_an_edge` is its only caller, so the gate is true for
    forced movement and for nothing else; `Effects.save` and `Cast.save`
    write `"end"` and `"early"` and never this word."""
    return ctx.get("when_") == "edge"


@power("i2494x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2494x1(c: Cast) -> None:
    """The bonus half plays, and the premise it was refused on was wrong.
    This said "forced movement is ... never saved against, so there is no
    throw to add to"; `falling.catches_itself` is that throw, it has been
    there since #949, and it sums a `"save"` modifier out of `Mods` with
    `label="falling"` and `when_="edge"` in its context. So an item bonus
    to it is an ordinary standing modifier with a gate, which is why the
    row went from refused in play to playing.

    `_at_the_edge` rather than the label, because `when_` is the field that
    exists to tell this throw from the end-of-turn one and the label is a
    word about the hazard.

    **"On a save, you don't fall prone" is written now, and the marker
    said in advance what would make that possible.** It read: *"this
    engine lays nothing -- `catches_itself` returning True stops the step
    and no fall is announced, so there is no prone for the card to waive
    ... the day the prone lands this row goes red and gets its opt-out."*

    `#1545` is that day. It implemented DMG page 43, where a creature
    forced into **hindering terrain** gets this same edge save and
    *"success leaves the target prone at the edge of the square"* -- so
    the printed success now costs something and this card buys it back.
    `c.keeps_its_feet` is the opt-out the old note declined to invent
    before there was anything to waive, which is why it is one verb with
    one reader rather than a facility.

    Both halves ride `_at_the_edge`, so both reach **both** edge saves:
    the fall save in `falling.catches_itself` and the terrain save in
    `movement._into_hindering` pass the same `when_="edge"`, and the card
    says *"a saving throw to avoid forced movement"* without naming the
    hazard. Only the terrain one lays a prone, so the waiver is felt
    there and is harmless on the other.

    Not a prone immunity: the card waives one consequence of one save,
    and the forced movement still stops."""
    c.bonus("save", c.enhancement, on=c.me, until=When.ENCOUNTER,
            kind="item", when=_at_the_edge)
    c.keeps_its_feet(on=c.me, until=When.ENCOUNTER)


@power("i2541x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def i2541x1(c: Cast) -> None:
    """Neither grants combat advantage nor takes the attack penalty while
    squeezing.

    Both halves are one call now: `c.waive` switches off named parts of what
    a condition costs and leaves the condition itself in place -- which
    matters, because a creature that stopped squeezing would no longer fit
    where it squeezed to. The hand-rolled `c.no_advantage` gate went with
    it: the waiver says the same thing in the place the rule is read. #508.
    """
    c.waive(Condition.SQUEEZING, "attack", "grants_ca", on=c.me)


@power("i2541p1", level=7, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF)
def i2541p1(c: Cast) -> None:
    """Half the speed, crossing enemies' squares: see `_shift_through`. The
    floor of one square is this file's, not the card's -- half of a speed of
    1 is nothing to spend a daily on."""
    _shift_through(c, max(1, c.speed_of() // 2))


@power("i2725x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2725x1(c: Cast) -> None:
    c.resist(5, DamageType.RADIANT)


@power("i2725p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.RADIANT],
       trigger="an enemy hits you with an opportunity attack",
       on=Trigger(Hit, _opportunity_on_me, "an enemy takes an opening"))
def i2725p1(c: Cast) -> None:
    """`Hit` does not declare `opportunity`; `resolve.attack` hangs it on
    afterwards, so the predicate reads it with `getattr`."""
    foe = _foe(c)
    if foe is not None:
        c.damage("1d10", c.dex_mod, dtype=DamageType.RADIANT, on=foe)


@power("i3000x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3000x1(c: Cast) -> None:
    """"At the start of your next turn" is a second watch rather than an
    immediate payout, because the card holds it back."""

    def crit(ev: Hit) -> None:
        if not _crit_on_me(c.world, c.me, ev):
            return

        def later(_: TurnStart) -> None:
            c.temp_hp(5 + c.enhancement, on=c.me)

        c.watch(TurnStart, later, until=When.SONT, on=c.me, once=True)

    c.watch(Hit, crit, until=When.ENCOUNTER, on=c.me)


@power("i3116x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3116x1(c: Cast) -> None:
    def hurt(ev: DamageApplied) -> None:
        if ev.target != c.me or ev.amount < 20:
            return

        def later(_: TurnEnd) -> None:
            c.temp_hp(5, on=c.me)

        c.watch(TurnEnd, later, until=When.EOT, on=c.me, once=True)

    c.watch(DamageApplied, hurt, until=When.ENCOUNTER, on=c.me)


@power("i608p1", level=7, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=NO_TARGET)
def i608p1(c: Cast) -> None:
    """Either yourself or a neighbour, so it is asked."""
    marked = [
        w for w in [c.me, *c.within(1, side="ally")]
        if c.is_(Condition.MARKED, on=w)
    ]
    who = c.choose(marked, "whose mark ends")
    if who is not None:
        c.cure(Condition.MARKED, on=who)


# -- level 8 ----------------------------------------------------------------


@power("i1199x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1199x1(c: Cast) -> None:
    c.bonus("save", 5, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_holding(Condition.SLOWED, Condition.IMMOBILIZED))


@power("i1199p1", level=8, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1199p1(c: Cast) -> None:
    c.bonus("speed", 2, on=c.me, until=When.EONT, kind="power")


@power("i1684x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1684x1(c: Cast) -> None:
    _defences(c, 4, on=c.me, until=When.ENCOUNTER, kind="item",
              when=_keyworded(Keyword.POLYMORPH))


@power("i1892p1", level=8, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you are pushed, pulled or slid",
       on=Trigger(ForcedMove, _forced_on_me, "you are moved against your will"))
def i1892p1(c: Cast) -> None:
    c.resist_forced(1, on=c.me, until=When.EOT)


@power("i2136p1", level=8, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POLYMORPH])
def i2136p1(c: Cast) -> None:
    """Sustain standard, revert free: `c.form` holds the shape and the
    two bars are separate holds on the same clock."""
    c.form(until=When.SUSTAIN, revert=FREE)
    c.cannot_attack(on=c.me, until=When.SUSTAIN)
    c.bonus("skill:stealth", 5, on=c.me, until=When.SUSTAIN)


@power("i2172x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2172x1(c: Cast) -> None:
    c.resist_forced(1, on=c.me, until=When.ENCOUNTER)


@power("i2172p1", level=8, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an effect forces you to move",
       on=Trigger(ForcedMove, _forced_on_me, "you are moved against your will"))
def i2172p1(c: Cast) -> None:
    """`ForcedMove` is a `Decision`, so an interrupt can simply refuse
    it -- which is what "you ignore the forced movement" says."""
    foe = _foe(c)
    c.cancel()
    if foe is not None:
        c.prone(on=foe)


@power("i2412p1", level=8, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you take force, lightning, psychic or radiant damage",
       on=Trigger(DamageRolled,
                  _typed_damage_on_me(DamageType.FORCE, DamageType.LIGHTNING,
                                      DamageType.PSYCHIC, DamageType.RADIANT),
                  "you take damage of one of those types"))
def i2412p1(c: Cast) -> None:
    dtype = getattr(c.trigger, "dtype", None)
    if dtype is not None:
        c.resist(5, dtype, until=When.ENCOUNTER)


@power("i2466x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2466x1(c: Cast) -> None:
    def given(ev: TempHP) -> None:
        if getattr(ev, "source", None) != c.me or ev.target == c.me:
            return
        c.temp_hp(getattr(ev, "amount", 0) // 2, on=c.me)

    c.watch(TempHP, given, until=When.ENCOUNTER, on=c.me)


@power("i2535p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ACID])
def i2535p1(c: Cast) -> None:
    def sting(ev: Hit) -> None:
        if ev.target != c.me or not by_melee(c.world, c.me, ev):
            return
        c.ongoing(5, DamageType.ACID, on=ev.attacker)

    c.watch(Hit, sting, until=When.EONT, on=c.me)


@power("i2542x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2542x1(c: Cast) -> None:
    c.resist(5, DamageType.POISON)


@power("i2542p1", level=8, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       trigger="you take damage from a melee attack",
       on=Trigger(DamageApplied, both(targets_me, by_melee),
                  "a melee attack damages you"))
def i2542p1(c: Cast) -> None:
    """"This armour's poison resist value" is the number its property
    prints, which is 5 through heroic."""
    foe = _foe(c)
    if foe is not None:
        c.ongoing(5, DamageType.POISON, on=foe)


@power("i2581x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2581x1(c: Cast) -> None:
    c.resist(5, DamageType.POISON)


@power("i2581p1", level=8, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an adjacent enemy hits you with a melee attack",
       on=Trigger(Hit, both(targets_me, by_melee), "an enemy hits you"))
def i2581p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None:
        c.condition(Condition.RESTRAINED, until=When.EOTNT, on=foe)


@power("i2686p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2686p1(c: Cast) -> None:
    """`c.expend_row` is the verb the marker wanted: a use goes and the
    row never runs, which is exactly the price this card charges. The
    choice is optional, because the card's "you can" is, and declining
    leaves the base resistance standing."""
    resist = 5
    known = c.world.get(c.me, Powers)
    fuel = sorted(
        ref
        for ref in (known.known if known is not None else ())
        if (p := get(ref)) is not None
        and p.usage in (ENCOUNTER, DAILY)
        and Keyword.ARCANE in p.keywords
    )
    picked = c.choose(fuel, "a power to burn for resistance", optional=True)
    if picked is not None and c.expend_row(picked):
        resist += 5
    c.resist(resist, until=When.EONT)


@power("i3124x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3124x1(c: Cast) -> None:
    c.mode("swim", 3 + c.enhancement, on=c.me, until=When.ENCOUNTER)


@power("i634p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i634p1(c: Cast) -> None:
    """"Must make a saving throw to attack you, and once it saves it can
    attack normally" is exactly a save-ends bar against one creature."""
    for foe in c.enemies():
        if "beast" in c.kinds_of(on=foe):
            c.cannot_attack(on=foe, against=c.me, until=When.SAVE_ENDS)


@power("i689x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i689x1(c: Cast) -> None:
    c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: bool(ctx.get("opportunity")))


@power("i689p1", level=8, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION, Keyword.AUGMENTABLE],
       trigger="an enemy misses you with an attack",
       on=Trigger(Miss, targets_me, "an enemy misses you"))
def i689p1(c: Cast) -> None:
    c.teleport(2 + c.enhancement)
    if c.spend_points(1):
        c.restore_use(c.ref)


@power("i705x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i705x1(c: Cast) -> None:
    def struck(ev: Hit) -> None:
        if ev.attacker != c.me:
            return
        c.bonus(AC, 2, on=c.me, until=When.EONT, kind="item",
                when=_from(ev.target))

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me)


@power("i808p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i808p1(c: Cast) -> None:
    _spikes(c, 0, c.enhancement, DamageType.UNTYPED, When.ENCOUNTER)


# -- level 9 ----------------------------------------------------------------


@power("i1067p1", level=9, cls=ITEM, usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF,
       trigger="you take acid, cold, fire or lightning damage",
       on=Trigger(DamageRolled,
                  _typed_damage_on_me(DamageType.ACID, DamageType.COLD,
                                      DamageType.FIRE, DamageType.LIGHTNING),
                  "you take damage of one of those types"))
def i1067p1(c: Cast) -> None:
    dtype = getattr(c.trigger, "dtype", None)
    if dtype is not None:
        c.resist(5, dtype, until=When.ENCOUNTER)


@power("i1353x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1353x1(c: Cast) -> None:
    """"A bonus ... equal to the armor's enhancement bonus" prints no type
    word, so untyped. The narrowing is the keywords of the row that laid
    the hold, which the saving-throw context now carries."""
    c.bonus("save", c.enhancement, on=c.me, until=When.ENCOUNTER,
            when=_save_keywords(Keyword.FEAR))


@power("i1353p1", level=9, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF,
       trigger="a fear power hits you with a save-ends effect",
       on=Trigger(EffectApplied, _fear_save_ends_on_me,
                  "a fear effect a save can end lands on you"))
def i1353p1(c: Cast) -> None:
    """The save is rolled against the hold that triggered the row, by its
    label: without `against=` it takes whichever save-ends effect it finds
    first, which may be the burn rather than the fear."""
    c.save(on=c.me, bonus=5, against=getattr(c.trigger, "label", "") or "")
    _defences(c, 2, on=c.me, until=When.EONT, kind="power")


@power("i1401x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1401x1(c: Cast) -> None:
    c.resist(5, DamageType.NECROTIC)


@power("i1401p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1401p1(c: Cast) -> None:
    c.insubstantial(on=c.me, until=When.EONT)


@power("i1625x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1625x1(c: Cast) -> None:
    c.resist(5, DamageType.COLD)
    c.resist(5, DamageType.NECROTIC)


@power("i1625p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1625p1(c: Cast) -> None:
    """"Any ally adjacent to you" keeps being asked, so this is an aura
    with `c.resist_in` rather than a snapshot of who is standing near."""
    ring = c.aura(1, until=When.ENCOUNTER)
    c.resist_in(ring, 5, DamageType.COLD, side="ally")
    c.resist_in(ring, 5, DamageType.NECROTIC, side="ally")


@power("i1708x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1708x1(c: Cast) -> None:
    c.resist(5, DamageType.NECROTIC)


@power("i1708p1", level=9, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.NECROTIC],
       trigger="you are struck by a melee attack",
       on=Trigger(Hit, both(targets_me, by_melee), "a melee attack hits you"))
def i1708p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is None:
        return
    c.damage(f"{max(1, c.enhancement)}d6", dtype=DamageType.NECROTIC, on=foe)
    c.penalty(FORT, 2, on=foe, until=When.EONT)


@power("i1751p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(10), target=ONE_CREATURE,
       dropped=("story.terrain_words",))
def i1751p1(c: Cast) -> None:
    """"Standing on soil or sand" is a condition on using the power, and
    nothing in a fight says what the ground is. The restraint plays
    ungated, which is one clause too generous and is the `dropped=` shape.

    `query.ground` was the wrong name twice over: what exists is
    `falling.ground(world, eid)`, which settles a creature onto the floor
    of its square and answers how far it fell, and it is about a creature
    rather than a square. What the board carries per square is
    `Grid.blocking`, `Grid.elevation` and `Grid.difficult` -- and
    `difficult` is a word for rough going, so plain soil never appears in
    it and reading it here would gate the row on a map nothing draws.

    **Re-pointed off `query.footing(world, square)`, which minted a reader
    nobody else wants and would still have had nothing to read.** This
    engine already has a model of what sort of place a fight is in:
    `World.terrain` is a set of words and `c.terrain(word)` asks it, which
    is how the other 68 terrain gates in this tree are written. Nothing
    anywhere adds a word to it -- `terrain.dress` lays blocking squares,
    rough going and traps and no words at all -- so every one of those
    gates is False in every fight. Ten rows already name that gap and
    `f2718`'s note has the measurement.

    So the day a scene can declare its ground, this row's gate is
    `c.terrain("soil") or c.terrain("sand")` and no new reader is needed.
    That is coarser than the printed "standing on", which is per square
    where a terrain word is per fight -- said here because it is an
    approximation and not the card. A per-square material model would be
    the exact answer and nothing else in the tree asks for one, so it is
    not what this row should hold the queue open for."""
    c.condition(Condition.RESTRAINED, until=When.SAVE_ENDS)


@power("i1785p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Ranged(3), target=ONE_CREATURE)
def i1785p1(c: Cast) -> None:
    c.pull(3)
    if c.adjacent():
        c.immobilized(until=When.SAVE_ENDS)


@power("i1869x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1869x1(c: Cast) -> None:
    gaze = _keyworded(Keyword.RADIANT, Keyword.GAZE)
    _defences(c, 2, on=c.me, until=When.ENCOUNTER, kind="item", when=gaze)

    def struck(ev: Hit) -> None:
        if ev.target != c.me or not gaze({"power": ev.power}):
            return
        c.penalty("attack", 2, on=ev.attacker, until=When.EOTNT)

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me)


@power("i1869p1", level=9, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you are targeted by a ranged attack",
       on=Trigger(AttackDeclared, both(targets_me, by_ranged),
                  "a ranged attack is aimed at you"))
def i1869p1(c: Cast) -> None:
    foe = _foe(c)
    others = [w for w in c.within(5) if w not in (c.me, foe)]
    victim = c.choose(others, "who the shot finds instead")
    if victim is not None:
        c.redirect(to=victim)


@power("i2194x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2194x1(c: Cast) -> None:
    """The live `AttackResult` rides on the `Hit`; asking whether the
    enemy has combat advantage again is too late, because a one-shot
    grant has already been spent."""

    def struck(ev: Hit) -> None:
        if ev.target != c.me or not c.had_advantage(ev):
            return
        c.flat(c.enhancement, dtype=DamageType.RADIANT, on=ev.attacker)

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me)


@power("i2545p1", level=9, cls=ITEM, usage=AT_WILL, action=REACTION,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you take radiant damage",
       on=Trigger(DamageApplied, _typed_damage_on_me(DamageType.RADIANT),
                  "you take radiant damage"))
def i2545p1(c: Cast) -> None:
    c.surge(on=c.me, bonus=c.enhancement)


@power("i2545p2", level=9, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=CloseBurst(2), target=EACH_ENEMY, keywords=[Keyword.RADIANT])
def i2545p2(c: Cast) -> None:
    c.flat(2 * c.enhancement, dtype=DamageType.RADIANT)
    c.penalty("attack", 2, until=When.EONT)


@power("i2737p1", level=9, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET, trigger="you are hit by an attack",
       on=Trigger(DamageRolled, targets_me, "an attack hits you"))
def i2737p1(c: Cast) -> None:
    """`c.absorb` takes the number off the event and deals it elsewhere,
    which is the only way damage already rolled can change hands."""
    mate = c.choose(c.within(5, side="ally"), "who takes it instead")
    if mate is not None:
        c.absorb(c.trigger, on=mate)


@power("i2881p1", level=9, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       keywords=[Keyword.LIGHTNING, Keyword.THUNDER],
       trigger="you take lightning or thunder damage",
       on=Trigger(DamageApplied,
                  _typed_damage_on_me(DamageType.LIGHTNING,
                                      DamageType.THUNDER),
                  "you take lightning or thunder damage"))
def i2881p1(c: Cast) -> None:
    dtype = getattr(c.trigger, "dtype", DamageType.UNTYPED)
    for foe in c.within(2, side="enemy"):
        c.flat(5, dtype=dtype, on=foe)


@power("i3118x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3118x1(c: Cast) -> None:
    c.bonus("skill:diplomacy", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")
    c.bonus("skill:intimidate", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i3118p1", level=9, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.CHARM])
def i3118p1(c: Cast) -> None:
    """**Written, and `c.aura_effect()` was the wrong thing to wait for.**

    That symbol asked for an aura able to carry a *bar* the way
    `c.grants_in` carries a modifier and `c.burns` carries damage -- an
    effect laid on whoever walks in. The printed sentence is not laid on
    anybody: *"whenever an enemy in the aura targets you with a melee or a
    ranged attack, it must first succeed on a saving throw to make the
    attack against you"* is a question asked at the moment of the
    declaration, so the shape is a watch that asks it then. Every part was
    already here -- `AttackDeclared` is a `Decision`, which is how
    `c.cannot_attack` refuses a swing before anything is rolled, and
    `c.save(bare=True)` is a throw against nothing in particular that hands
    back whether it was made.

    What the old body did instead, and why it was wrong in three
    directions: it laid `c.cannot_attack(until=SAVE_ENDS)` on the enemies
    standing within 2 at the moment of the minor action. So an enemy that
    walked in afterwards was never barred, an enemy that walked out stayed
    barred, and the one throw it did roll came at the end of that enemy's
    own turn and freed it for the rest of the fight -- where the card makes
    it buy every attack separately.

    `c.distance` rather than the zone's occupant set, because the question
    is asked inside the declaration window and wants the live answer.
    `_melee_or_ranged` is the printed pair of words and nothing wider; its
    note has the reason neither stock predicate says them.

    *"Until you attack"* is the second clock, which `When` has no word for,
    so it is a watch of its own that ends both the gate and the aura --
    the shape `races/powers_a.py` and `items/consumable.py` already use.
    *"Until the armor is removed"* is scenery: nothing takes a worn item
    off mid-fight."""
    me = c.me
    ring = c.aura(2, until=When.ENCOUNTER)

    def first_a_save(ev: AttackDeclared) -> None:
        if ev.target != me or ev.attacker == me:
            return
        if ev.attacker not in c.enemies():
            return
        if c.distance(ev.attacker) > 2:
            return
        if not _melee_or_ranged(c.world, ev):
            return
        if not c.save(on=ev.attacker, bare=True):
            ev.cancel(c.ref)

    gate = c.watch(AttackDeclared, first_a_save, until=When.ENCOUNTER,
                   window=Window.BEFORE)

    def i_attacked(ev: AttackDeclared) -> None:
        if ev.attacker != me:
            return
        c.end_effect(gate)
        c.world.zones.end(ring, c.ref)

    c.watch(AttackDeclared, i_attacked, until=When.ENCOUNTER)


@power("i3120x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3120x1(c: Cast) -> None:
    c.bonus("skill:stealth", c.enhancement, on=c.me,
            until=When.ENCOUNTER, kind="item")


@power("i3120p1", level=9, cls=ITEM, usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ILLUSION])
def i3120p1(c: Cast) -> None:
    _defences(c, 2, on=c.me, until=When.EOT, kind="power")
    c.shift(3)


@power("i3131p1", level=9, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you start your turn while dying",
       on=Trigger(TurnStart, about_me, "your turn begins"))
def i3131p1(c: Cast) -> None:
    if not c.is_(Condition.DYING, on=c.me):
        return
    c.surge(on=c.me)
    c.cure(Condition.PRONE, on=c.me)
    c.resist(5 + c.enhancement, DamageType.NECROTIC)
    c.vulnerable(5 + c.enhancement, DamageType.RADIANT,
                 until=When.ENCOUNTER, on=c.me)


@power("i661p1", level=9, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING],
       trigger="you use a healing power",
       on=Trigger(PowerUsed, _my_power_with(Keyword.HEALING, other_than="i661p1"),
                  "you use a healing power"))
def i661p1(c: Cast) -> None:
    """`PowerUsed` is announced before the body runs, so the top-up is
    armed for the rest of the turn rather than paid out here."""

    topping_up = False

    def mended(ev: Healed) -> None:
        # The top-up is itself a heal from the same source, so without
        # the latch it answers its own `Healed` and recurses until the
        # stack runs out.
        nonlocal topping_up
        if topping_up or ev.source != c.me or ev.target == c.me:
            return
        topping_up = True
        try:
            c.heal(c.cha_mod, on=ev.target)
        finally:
            topping_up = False

    c.watch(Healed, mended, until=When.EOT, on=c.me)


@power("i661p2", level=9, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.HEALING],
       trigger="you use a healing power",
       on=Trigger(PowerUsed, _my_power_with(Keyword.HEALING, other_than="i661p2"),
                  "you use a healing power"))
def i661p2(c: Cast) -> None:
    mate = next(iter(c.within(1, side="ally")), None)
    if mate is not None:
        c.surge(on=mate, bonus=c.cha_mod)


@power("i852p1", level=9, cls=ITEM, usage=DAILY, action=REACTION,
       reach=PERSONAL, target=SELF, trigger="you are hit by an attack",
       on=Trigger(DamageRolled, targets_me, "an attack hits you"))
def i852p1(c: Cast) -> None:
    """Declared on the damage because the number is the payout."""
    c.temp_hp(max(0, getattr(c.trigger, "amount", 0)), on=c.me)


# -- level 10 ---------------------------------------------------------------


@power("i1223p1", level=10, cls=ITEM, usage=AT_WILL, action=STANDARD,
       reach=PERSONAL, target=SELF,
       requires=lambda world, eid: bool(query.hidden_from(world, eid)),
       requires_text="must be invisible")
def i1223p1(c: Cast) -> None:
    """The Requirement is an entry gate, not a guard in the body, so a
    creature nobody has lost sight of is never offered a row that would
    only re-lay what it has.

    `c.is_hidden` is not a different question after all -- `c.invisible`
    and `c.hide` both hold the same `Relation.HIDDEN_FROM`, so
    `query.hidden_from` is who cannot see you however you went unseen,
    which is what "you must be invisible" asks. Read as the free function
    because a `requires=` gate is handed `(world, eid)` and has no
    `Cast`."""
    c.invisible(on=c.me, until=When.EONT)


@power("i1729x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1729x1(c: Cast) -> None:
    """"After each rest" is the start of the fight, which is when a
    property is armed."""
    c.temp_hp(5, on=c.me)


@power("i2444x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2444x1(c: Cast) -> None:
    """The gate was thought unsayable and is not. `c.conceal` is
    `c.bonus`, so the concealment `cf:warlock-f3` grants is a hold wearing
    that feature's ref as its label -- which is what tells it from
    concealment out of a spell, a zone or the dark. The modifier itself
    records no source; the hold that carries it does.

    Laid on `AttackDeclared` rather than as a standing relation because
    both halves come and go within a turn and `c.grants_advantage` takes
    no `when=`. `once=True`, so the grant is spent on the attack that
    asked for it."""

    def shadowed(ev: AttackDeclared) -> None:
        if ev.attacker != c.me or not c.cursed(ev.target):
            return
        if not any(
            e.label.startswith("cf:warlock-f3") and not e.ended
            for e in c.world.effects.of(c.me)
        ):
            return
        c.grants_advantage(on=ev.target, to=c.me, until=When.EONT, once=True)

    c.watch(AttackDeclared, shadowed, until=When.ENCOUNTER, on=c.me,
            window=Window.BEFORE)


@power("i3043p1", level=10, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=NO_TARGET)
def i3043p1(c: Cast) -> None:
    """The range is the armour's own plus, so the burst is sized here
    rather than in the header."""
    for foe in c.within(c.enhancement, side="enemy"):
        c.pull(c.enhancement, on=foe, to=None)


@power("i3484x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3484x1(c: Cast) -> None:
    """Both senses, at a range equal to the armour's enhancement -- so the
    radius is read off the item rather than printed as a number. The
    malfunction fires too.

    Nothing new was needed for it: `AttackRolled` carries the die, which
    is the only place a natural 1 can be read, and `i3461x1` already
    watches it for exactly this and damages the roller. So the restraint
    is an ordinary watcher.

    Three sub-clauses have nothing behind them to switch and none is a
    gap in this engine: the air supply and the sealing are scenery,
    suffocation is not a rule here, and encumbrance is not modelled, so
    the Strength line reduces to nothing.

    **The way out is written now, and the note that said it could not be
    predates the parameter that says it.** The old marker named
    `c.condition(ends_with_check=)` and argued that "a drop cannot be
    *refused*, and `then` runs after the effect is already off" -- which
    is exactly what `c.endable(on_check=)` was built for: it is a test the
    ending has to pass, `actions.perform` charges the action **before**
    calling it, and a failure emits a Note and leaves the hold standing.
    So a standard action and an Athletics check against a hard DC is the
    printed sentence, said in the printed order. `p13878` is the
    precedent.

    The DC is the printed table's `hard` at the item's level, read through
    `_item_dc` rather than written here as a number.

    **Who may roll it is written, and the ally's half was the last
    clause.** `c.endable` takes `by=` and `also=`, and each of them is a
    **single** eid where the card says *"you or an adjacent ally"*: any
    one creature of a set that changes as people walk. The wearer's half
    came free, because the hold sits on the wearer.

    `by_any=` is a dropper named by a **test**. It is the collection
    gate in `actions._dropping` -- asked for every actor, where the two
    id fields are the other two ways in -- so an ally who steps up is
    offered the action and one who walks away stops being.

    It says *ally* rather than "anybody adjacent", which the card means
    and an enemy does not."""
    me = c.me
    reach = c.enhancement or 1
    c.blindsight(reach)
    c.tremorsense(reach)
    hard = _item_dc(c.ref)

    def shakes_free(world: Any, ender: int) -> bool:
        """The check the ending has to pass. Charged either way."""
        del world
        return bool(c.check("athletics", hard, who=ender))

    def fumble(ev: AttackRolled) -> None:
        if ev.attacker == me and ev.natural == 1:
            held = c.condition(
                Condition.RESTRAINED, on=me, until=When.ENCOUNTER
            )
            # **"You or an adjacent ally."** `by=` names one creature
            # and `also=` a second; this is any one of a set that
            # changes as people walk, so it is a test. The wearer's own
            # half comes free -- the hold sits on the wearer, which is
            # what `endable` offers by default -- so the predicate is
            # the ally's half, and it says ally rather than "anybody
            # adjacent" because an enemy is not who the card means.
            def or_an_adjacent_ally(world: Any, who: int) -> bool:
                from combat_engine.engine.query import (
                    distance_between,
                    team,
                )

                return (who != me and team(world, who) == team(world, me)
                        and distance_between(world, who, me) <= 1)

            c.endable(held, STANDARD, on_check=shakes_free,
                      by_any=or_an_adjacent_ally)

    c.watch(AttackRolled, fumble, until=When.ENCOUNTER)


@power("i3484p1", level=10, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3484p1(c: Cast) -> None:
    c.mode("fly", c.speed_of(), on=c.me, until=When.EONT)


@power("i550p1", level=10, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION, Keyword.AUGMENTABLE],
       trigger="an enemy hits you",
       on=Trigger(Hit, targets_me, "an enemy hits you"))
def i550p1(c: Cast) -> None:
    """The augment moves the neighbours too, and `share=True` is what
    carries them along."""
    if c.spend_points(1):
        c.teleport(5, share=True)
        return
    c.teleport(5)


@power("i962x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i962x1(c: Cast) -> None:
    """"The first enemy that hits you during an encounter" is `once`."""

    def struck(ev: Hit) -> None:
        if ev.target != c.me:
            return
        c.ongoing(5, on=ev.attacker)

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me, once=True)
