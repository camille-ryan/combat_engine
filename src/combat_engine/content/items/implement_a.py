"""Implement-slot magic items, heroic tier: their Properties and Powers.

Nothing here declares an implement. The ladder, the enhancement bonus, the
price, the critical rider and the base-item restriction are columns in
`game.db` and are laid on by `engine/equipment.py`; what is written here is
only the part that needs a body.

Three things shape the whole file.

* **"using this implement" cannot be gated *from a modifier context*.**
  Neither context carries the item. Since the character is holding the
  implement for as long as the property is armed, every such rider is
  written always-on. That over-applies only for somebody carrying two
  implements of which one is magical.

  **The three words at the front of that sentence are new, and leaving
  them off has already cost a wrong note.** It read as a blanket "cannot
  be gated", and `i1986p1` wrote a premise off it that is false twice
  over: that a wizard carries no implement in `Gear`, and that nothing can
  ask whether a blow came through one. Measured on a dealt wizard --
  `chargen.CLASSES["wizard"].weapons` arms `w:orb`, `equipment._base_for`
  sends an `implement`-slot item to `gear.implement`, and `_onto_weapon`
  writes the item's ref there as **`Weapon.item`**. On a spawned level-3
  wizard that field already reads `i510` before anything is handed over.

  So a row holding an **event** can gate it exactly: `c.my_weapon()` is
  the `Weapon` this block's item sits on, matched by `Weapon.item`, and
  `c.struck_with(ev)` is the one an attack was made with. `c.weapon_of` is
  the one that cannot, and that is deliberate rather than an oversight --
  it reads `Gear.main`, which skips implements so that "a wizard holding
  nothing but an orb" does not read as armed.

  What does not change is the conclusion for a **standing** rider: a
  `when=` gate is handed a ctx with no item in it, so those stay always-on
  and the over-application above stands. And `c.struck_with` takes the
  *first* magic thing in hand, so it is exact for one magic implement and
  approximate for two -- the same tolerance, named rather than assumed.

  What the contexts *do* carry has grown, and the list that stood here was
  a season out of date. The damage context is `target`, `power`, `dtype`,
  `dtypes`, `crit`, `opportunity`, `charge`, `granted_by`, `granted_via`
  and -- both added since -- `advantage` and `ranged`; the attack context
  is that plus `attacker`, `branch`, `action_point` and `hand`. The old
  note said the damage side was thin and that `ranged` lived only on the
  attack side, and two rows in this file were written around a gate that
  is now perfectly readable.
* **"Class X can use this as a Y implement"** is `c.as_implement`, and
  `only=` is the class half.
* **`c.enhancement`** is the item's own plus, which a great many of these
  lines are equal to.

**An item's blocks name one another's rows.** A wand's Property and its
Power are separate refs on one page and, for the whole wand family here,
they are about the same row: `i1832x1` and `i1832p1` both resolved to
`p1166`, `i1836` to `p1169`, `i1822` to `p1457`. So where the Power block
resolved and the Property block did not, the Property's ref is the
Power's -- `i1821x1` is `i1821p1`'s `p1164`, `i1823x1` is `i1823p1`'s
`p1333`, `i1831x1` is `i1831p1`'s `p1167`, and `i2614p1` is `i2614x1`'s
`p463`. Four blocks were written off this join rather than waiting for the
ETL. Check the sibling block before believing a `spec.power_ref()`.

Four gaps account for most of the markers, and each is named with the
symbol it wants rather than approximated:

* **`spec.power_ref()`** -- the brief prints a prose power name where a ref
  belongs, and a name is the one thing this project may not go and look up.
  Nine blocks, down from twenty-six: the label matcher now reads a
  bracketed class, so most of "as the <class>'s <name> power" resolves and
  `_as_row` says the rest. The example that used to stand here was itself a
  printed name and has been taken out.
* **`c.as_weapon()`** -- the mirror of `c.as_implement`: a rod that is also
  a mace.
* **`c.power_range()`** -- lengthen another power's printed range.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.content.features.arcanist import STAFF_DEFENCE_RAISE
from combat_engine.content.features.builds import on_leg
from combat_engine.content.features.controllers import IMPOSITION_RAISE
from combat_engine.content.features.strikers import extra_damage
from combat_engine.content.features.warlock import BOON, BOONS, CURSE
from combat_engine.content.items.weapon import (
    by_this,
    cast_with,
    struck_at,
    struck_within,
    through_this,
    with_this,
)
from combat_engine.engine import (
    AC,
    ANY_FACE,
    AREA_OR_CLOSE,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    WILL,
    ActionPointSpent,
    ActionType,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageApplied,
    DamageType,
    Dropped,
    EffectApplied,
    Event,
    Healed,
    Hit,
    Initiative,
    InitiativeRolled,
    Keyword,
    Melee,
    Miss,
    MoveEnd,
    Position,
    Power,
    Powers,
    PowerUsed,
    Ranged,
    Relation,
    RelationSet,
    SavingThrow,
    SkillCheck,
    Summoned,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    World,
    about_me,
    both,
    by_keyword,
    by_me,
    by_melee,
    by_ranged,
    cursed_by_me,
    get,
    power,
    query,
    spread,
    targets_me,
)
from combat_engine.engine.components import Companion
from combat_engine.engine.query import (
    adjacent,
    alive,
    saving_from,
    types_in,
    types_of,
)

ITEM = "item"

#: The printed allowance `cf:paladin-f0` is: `dsl._group_spent` refuses a
#: row of this group once any sibling has been used, so restoring that
#: sibling is what "regain the use of the feature" comes to. Written out
#: in each body rather than shared, because `audit._wants_expended` reads
#: the body's own source to decide whether to spend a sibling for it.
_CHANNEL = CHANNEL_DIVINITY

#: The five energy keywords a resistance can be named against, and the
#: damage type each one means.
_ELEMENTS = {
    Keyword.ACID: DamageType.ACID,
    Keyword.COLD: DamageType.COLD,
    Keyword.FIRE: DamageType.FIRE,
    Keyword.LIGHTNING: DamageType.LIGHTNING,
    Keyword.THUNDER: DamageType.THUNDER,
}

#: "Immobilize, petrify, slow or restrain" -- one printed list.
_HOLDS = (
    Condition.IMMOBILIZED,
    Condition.PETRIFIED,
    Condition.SLOWED,
    Condition.RESTRAINED,
)


def _struck(c: Cast) -> int | None:
    """The creature the triggering attack was aimed at.

    A row triggered by **your own** hit is aimed at `ev.attacker`, which is
    you, so it falls through to the auto-targeter and can pick a different
    enemy than the one just hit. Every "use this power when you hit" row
    reads the event instead.
    """
    foe = getattr(c.trigger, "target", None)
    return foe if foe is not None else c.target


def _reach_of(ref: str | None) -> str:
    p = get(ref or "")
    return p.reach.kind if p is not None and p.reach is not None else ""


def _keywords_of(ref: str | None) -> frozenset[Keyword]:
    p = get(ref or "")
    return frozenset(p.keywords) if p is not None else frozenset()


def _laid_by(eff: Any) -> Power | None:
    """Which row laid this hold, for a hold that may be a **zone**.

    `Effect.by` is the ref for every site that labels with its own ref, and
    `durations.keywords_of` reads exactly that -- #580. It does not answer
    for a zone: `engine/zones.py` labels the keeper `f"zone {ref}"`, `by`
    is defaulted to the label's **first** word, and so `by` is the literal
    `"zone"` and resolves to nothing. Measured on `p13993`, a wizard zone:
    `by` comes back `"zone"` and `keywords_of` the empty set, so a rider
    narrowed on a keyword sees no zone in the tree at all.

    `c.dispel` reads the same two shapes off the label -- `eff.label in
    (name, f"zone {name}")` -- so this is a format the engine already
    depends on rather than one guessed here.

    So: `by` when it resolves, else the first word of the label that does.
    A hold labelled by content resolves on neither -- `c.ongoing` writes
    `"ongoing 5"` and `c.deals` writes `"deals:fire:weapon"` -- and answers
    `None`, which is the honest answer rather than a wrong row.
    """
    row = get(getattr(eff, "by", "") or "")
    if row is not None:
        return row
    for word in str(getattr(eff, "label", "") or "").split():
        row = get(word)
        if row is not None:
            return row
    return None


def _of_type(dtype: DamageType):  # noqa: ANN202
    def gate(ctx: dict[str, Any]) -> bool:
        return dtype in types_in(ctx)

    return gate


def _with_keywords(*words: Keyword):  # noqa: ANN202
    """Damage gate: the power that dealt this printed all of `words`."""

    def gate(ctx: dict[str, Any]) -> bool:
        kw = _keywords_of(ctx.get("power"))
        return all(w in kw for w in words)

    return gate


def _save_keywords(*words: Keyword):  # noqa: ANN202
    """Save gate: the row that laid the effect printed one of these.
    `durations.keywords_of` reads them back off the effect's label."""
    wanted = set(words)

    def gate(ctx: dict[str, Any]) -> bool:
        return bool(wanted & set(ctx.get("keywords", ())))

    return gate


def _crit_by_me(c: Cast, ev: Any) -> bool:
    return getattr(ev, "attacker", None) == c.me and getattr(ev, "critical", False)


def _my_side(world: World, me: int, who: int | None) -> bool:
    return who is not None and query.team(world, who) is query.team(world, me)


def _ally_crit(world: World, me: int, ev: Event) -> bool:
    who = getattr(ev, "attacker", None)
    return (
        who is not None
        and who != me
        and bool(getattr(ev, "critical", False))
        and _my_side(world, me, who)
    )


def _fire_by_me(world: World, me: int, ev: Event) -> bool:
    return (
        getattr(ev, "source", None) == me
        and DamageType.FIRE in types_of(ev)
    )


def _psychic_on_me(world: World, me: int, ev: Event) -> bool:
    return (
        getattr(ev, "target", None) == me
        and DamageType.PSYCHIC in types_of(ev)
    )


def _melee_on_my_side(world: World, me: int, ev: Event) -> bool:
    """An enemy hits an ally of yours -- or your companion -- in melee."""
    who = getattr(ev, "target", None)
    return who is not None and who != me and _my_side(world, me, who) and by_melee(
        world, me, ev
    )


def _i_bloodied_one(world: World, me: int, ev: Event) -> bool:
    who = getattr(ev, "actor", None)
    return (
        getattr(ev, "source", None) == me
        and who is not None
        and not _my_side(world, me, who)
    )


def _enemy_burning_save(world: World, me: int, ev: Event) -> bool:
    """"An enemy within 5 squares of you saves against ongoing damage."

    Three narrowings, and the middle one is the clause `i1952p1` carried a
    marker for:

    * **"saves"**, not "makes a saving throw". A throw that already failed
      has nothing for "instead fails the saving throw" to do, and the row is
      a daily -- offered on a failed throw it would be spent for nothing.
    * **"against ongoing damage"** is readable off the **live effect**. The
      event's `against` is `str(effect)`, which opens with `e<id>`, so it
      pins one effect and nothing has to be parsed out of the display text;
      `durations.save` emits this **before** it calls `end(eff, "saved")`,
      so the hold being saved against is still in `effects.live` while a
      listener runs. That is the same reading `f2294` makes, and it is what
      retired the `SavingThrow.source` marker on its sibling.
      `Effect.ongoing` is the field, so no keyword or label guess is
      involved.
    * **"within 5 squares"**, here rather than in the body, for the same
      reason as the first: the offer is what spends the daily.

    Walked over `effects.live` rather than `effects.of(ev.actor)`, which is
    `f2294`'s reasoning too -- `Effect.saver` lets a creature other than the
    owner roll the throw, and the event names the roller.
    """
    who = getattr(ev, "actor", None)
    if who is None or who == me or _my_side(world, me, who):
        return False
    if not getattr(ev, "saved", False):
        return False
    if query.distance_between(world, me, who) > 5:
        return False
    against = getattr(ev, "against", "")
    return any(
        eff.ongoing is not None and str(eff) == against
        for eff in world.effects.live.values()
    )


def _vs_will(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "vs", None) == WILL


def _vs_ac_or_fort(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "vs", None) in (AC, FORT)


def _immobilising(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "condition", None) is Condition.IMMOBILIZED


def _my_area_power(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "actor", None) == me and _reach_of(
        getattr(ev, "power", "")
    ) in AREA_OR_CLOSE


def _my_summoning(world: World, me: int, ev: Event) -> bool:
    return getattr(ev, "actor", None) == me and Keyword.SUMMONING in _keywords_of(
        getattr(ev, "power", "")
    )


def _a_summon_stands(c: Cast) -> bool:
    """Is a creature this one summoned still on the board and up?

    *"While the summoned creature exists."* `query.is_summoned` is the
    reader and `Summon` is the fact, recorded on **both** summon paths --
    `Companion.kind == "summon"` is true only of `c.summon_inline` and
    silently False for `c.summon`, which is the path every row uses.
    #1218.

    `query.alive` as well as the component, because nothing despawns a
    summon that drops: `query.creatures` is everything with hit points and
    a square, so a dead hand would go on paying out for the rest of the
    fight.
    """
    return any(
        query.is_summoned(c.world, who, c.me) and query.alive(c.world, who)
        for who in query.creatures(c.world)
    )


def _elemental_on_ally(world: World, me: int, ev: Event) -> bool:
    who = getattr(ev, "target", None)
    if who is None or who == me or not _my_side(world, me, who):
        return False
    return bool(_keywords_of(getattr(ev, "power", "")) & frozenset(_ELEMENTS))


def _attacking_with(ref: str):  # noqa: ANN202
    """`AttackDeclared` gate: the swing being declared is that row's."""

    def gate(world: World, me: int, ev: Event) -> bool:
        return getattr(ev, "attacker", None) == me and getattr(ev, "power", "") == ref

    return gate


def _damage_from(ref: str):  # noqa: ANN202
    """`DamageApplied` gate: you dealt it and that row is what dealt it.

    `detail` is the ref for anything a body deals -- it is the same string
    the damage context hands over as `power`.
    """

    def gate(world: World, me: int, ev: Event) -> bool:
        return getattr(ev, "source", None) == me and getattr(ev, "detail", "") == ref

    return gate


def _is_row(ref: str):  # noqa: ANN202
    """Damage or attack gate: the blow came from that exact row."""

    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("power") == ref

    return gate


def _beside_my_companion(world: World, me: int, ev: Hit) -> bool:
    """Somebody with no companion on the board is not held to it."""
    mine = [e for e in world.having(Companion) if world.need(e, Companion).owner == me]
    return not mine or adjacent(world, mine[0], ev.target)


HIT_BY_ME = Trigger(Hit, by_me, "you hit an enemy with this implement", creature=True)
#: For extra damage on that same hit, which cannot wait until it is over.
HARDER_HIT = replace(HIT_BY_ME, at_once=True)


def _as_row(c: Cast, ref: str) -> None:
    """"As the <class>'s <name> power": hand the swing to that row.

    `dsl.usable` refuses a row the creature does not know, so
    `c.grant_attack(ref=)` alone is silent for every one of these. The row
    is lent for the length of the one swing and given straight back --
    `c.grant_row` returns None for a row the character already has, so a
    wizard's own copy is never touched.
    """
    borrowed = c.grant_row(ref, until=When.ENCOUNTER)
    try:
        c.grant_attack(c.me, ref=ref)
    finally:
        if borrowed is not None:
            c.world.effects.end(borrowed, "the lent row is given back")


def _pick(c: Cast, radius: int) -> int:
    """"You or an ally within N squares" -- the caster is in the pool."""
    pool = [c.me, *c.within(radius, side="ally")]
    chosen = c.choose(pool, "who gains it")
    return chosen if chosen is not None else c.me


# -- level 2 ----------------------------------------------------------------


@power(
    "i1056x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1056x1(c: Cast) -> None:
    """Both halves. The gate is "if you have the `cf:wizard-arcanist-f0c2`
    class feature", and a feature is a row like any other: `Powers.known`
    is the list, so having one is an ordinary membership test rather than
    something only `chargen` could answer.

    Asked once, when the property arms, because a character does not
    acquire a class feature mid-fight."""
    for d in (FORT, REF, WILL):
        c.bonus(d, 1, kind="item", on=c.me, until=When.ENCOUNTER)
    known = c.world.get(c.me, Powers)
    if known is not None and "cf:wizard-arcanist-f0c2" in known.known:
        c.bonus(AC, 1, kind="item", on=c.me, until=When.ENCOUNTER)


@power(
    "i1203p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE],
    trigger="you are hit by an attack",
    on=Trigger(Hit, targets_me, "you are hit by an attack"),
)
def i1203p1(c: Cast) -> None:
    """Paragon numbers are out of scope; this is the heroic 5."""
    for foe in c.within(1, side="enemy"):
        c.flat(5, dtype=DamageType.FIRE, on=foe)
    c.shift(2)


@power(
    "i1216x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1216x1(c: Cast) -> None:
    """The damage context carries `dtype`, so "a poison damage roll" is a
    gate the engine can actually read."""
    c.bonus(
        "damage",
        c.enhancement,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=_of_type(DamageType.POISON),
    )


@power(
    "i1399x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1399x1(c: Cast) -> None:
    """`c.ignore_resistance(insubstantial=True)` is exactly the printed
    piercing, and the old marker was written before it existed.

    `amount=0` keeps it to that one clause: the blanket call waives every
    resistance as well, which this line does not say. The two halves of
    the gate are the power's own reach and the damage context's
    `advantage`, both readable there now. Being insubstantial needs no
    test of its own -- the mod is consulted nowhere but on the halving
    line, so a solid target never reaches it."""
    c.ignore_resistance(
        0,
        on=c.me,
        until=When.ENCOUNTER,
        insubstantial=True,
        when=lambda ctx: _reach_of(ctx.get("power")) == "melee"
        and bool(ctx.get("advantage")),
    )


@power(
    "i1583x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1583x1(c: Cast) -> None:
    """`c.call_companion(at=)` moves the companion you already have, which
    is the only way to put it in a named square."""

    def follow(ev: Hit) -> None:
        if not _crit_by_me(c, ev):
            return
        mine = c.companion()
        pos = c.world.get(ev.target, Position)
        # A spirit, and one that stands on the board: there is none to move else. #2784.
        if mine is None or pos is None or c.world.need(mine, Companion).kind != "spirit" \
                or c.world.get(mine, Position) is None or not alive(c.world, mine):
            return
        for sq in spread({pos.square}, 1):
            if sq != pos.square and not c.in_squares([sq]):
                c.call_companion(at=sq)
                return

    c.watch(Hit, follow, until=When.ENCOUNTER)


@power(
    "i1583p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.HEALING, Keyword.SPIRIT],
    trigger="you hit an enemy adjacent to your spirit companion",
    on=Trigger(
        Hit, both(through_this("i1583p1", Keyword.PRIMAL), _beside_my_companion),
        "you hit with a primal power using this totem", creature=True),
)
def i1583p1(c: Cast) -> None:
    """The adjacency gate is only applied when there *is* a companion on the
    board: the item is a totem, so a wielder without one is a board
    limitation rather than a creature the row should refuse."""
    foe = _struck(c)
    if foe is None:
        return
    c.surge(on=c.me)
    mates = [a for a in c.within(2, of=foe, side="ally") if a != c.me]
    if mates and c.may("spend a healing surge", who=mates[0]):
        c.surge(on=mates[0])


@power(
    "i1587p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack using this ki focus",
    on=HIT_BY_ME,
)
def i1587p1(c: Cast) -> None:
    """"Until it hits you" is not a duration the engine has, so it is the
    encounter clock plus a watch that ends the hold on the first blow the
    target lands on the wearer."""
    foe = _struck(c)
    if foe is None:
        return
    blind = c.no_cover(on=foe, until=When.ENCOUNTER)

    def repaid(ev: Hit) -> None:
        if ev.attacker == foe and ev.target == c.me:
            c.end_effect(blind)

    c.watch(Hit, repaid, until=When.ENCOUNTER, once=True)


@power(
    "i1647x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1647x1(c: Cast) -> None:
    c.as_implement(only=("arcane",), on=c.me)


@power(
    "i1875x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i1875x1(c: Cast) -> None:
    """A skill-check bonus and nothing else."""


@power(
    "i1875p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1875p1(c: Cast) -> None:
    """The level ceilings are chargen arithmetic; `c.prepare` does the swap
    and puts the displaced power back."""
    book = c.spellbook()
    if not book:
        return
    pick = c.choose(book, "which power to prepare")
    if pick:
        c.prepare(pick)


@power(
    "i1920p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING],
    trigger="an ally you can see scores a critical hit",
    on=Trigger(Hit, _ally_crit, "an ally you can see scores a critical hit", at_once=True),
)
def i1920p1(c: Cast) -> None:
    """The critical can be given back, which is the price of the surge. A
    `Hit` carries the live `AttackResult` and the outcome is recomputed from
    that object, so writing `critical` on the event **and** on the result
    demotes the blow -- `_next_blow_of_mine_crits` in
    `monsters/level_11/soldiers_sa.py` promotes one by the same two
    assignments, and for the same reason: `c.hit` and `c.damage` read
    `c.crit` off the result, so rigging the event alone would change the log
    and not the damage. The window is early enough because the attacker's
    body deals its damage after `Hit` has been announced.

    The ally is asked, since the card offers a trade rather than a gift."""
    ev = c.trigger
    mate = getattr(ev, "attacker", None)
    if ev is None or mate is None:
        return
    if not c.may("hit normally and spend a healing surge", who=mate):
        return
    c.crit_becomes(False, ev=ev)
    c.surge(on=mate)


@power(
    "i1923x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i1923x1(c: Cast) -> None:
    """Two skill-check bonuses and nothing else."""


@power(
    "i1923p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.HEALING],
    trigger="you hit an enemy with a primal implement power using this totem",
    on=Trigger(
        Hit, through_this("i1923p1", Keyword.PRIMAL, Keyword.IMPLEMENT),
        "you hit with a primal implement power using this totem", creature=True),
)
def i1923p1(c: Cast) -> None:
    """`c.surge(bonus=)` is the printed "and regain extra hit points equal
    to"."""
    foe = _struck(c)
    near = set(c.within(1, side="ally"))
    if foe is not None:
        near |= set(c.within(1, of=foe, side="ally"))
    mate = c.whom(near, "who may spend a healing surge", to="heal", optional=True)
    if mate is not None:
        c.surge(on=mate, bonus=c.enhancement)


@power(
    "i1930x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1930x1(c: Cast) -> None:
    """"The first ... during an encounter" is `once=True` on the watch."""

    def burn(ev: Hit) -> None:
        if not by_this("i1930x1")(c.world, c.me, ev):
            return
        if ev.attacker != c.me:
            return
        c.flat(c.wis_mod, dtype=DamageType.FIRE, on=ev.target, hit=ev)

    c.watch(Hit, burn, until=When.ENCOUNTER, once=True)


@power(
    "i1930p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1930p1(c: Cast) -> None:
    """A weapon is not a targetable thing, so the bonus goes on whoever is
    holding it -- the caster or an adjacent ally. Plain "a bonus", so
    untyped."""
    pool = [c.me, *c.within(1, side="ally")]
    who = c.choose(pool, "whose weapon")
    c.bonus(
        "damage",
        c.enhancement,
        on=who if who is not None else c.me,
        until=When.EONT,
        once=True,
    )


@power(
    "i1943p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="an attack with this orb hits the target's Fortitude",
    on=Trigger(
        Hit, both(through_this("i1943p1"), struck_at(FORT)),
        "you hit with this orb", creature=True),
)
def i1943p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is None:
        return
    c.slowed(on=foe, until=When.SAVE_ENDS)


@power(
    "i1951p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    trigger="you deal fire damage to an enemy",
    on=Trigger(DamageApplied, _fire_by_me, "you deal fire damage to an enemy", creature=True),
)
def i1951p1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    foe = getattr(c.trigger, "target", None) or c.target
    if foe is not None:
        c.ongoing(5, DamageType.FIRE, on=foe)


@power(
    "i1975p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1975p1(c: Cast) -> None:
    """"Until that effect ends", so every throw against it, and no throw against another."""
    borne = [e for a in (c.me, *c.within(5, side="ally"))
             for e in c.world.effects.of(a) if e.when is When.SAVE_ENDS]
    against = c.choose(borne, f"{c.ref}: which effect to shake off")
    if against is None:
        return
    c.bonus("save", c.enhancement, kind="power", on=against.owner,
            until=When.ENCOUNTER, when=saving_from(against))


@power(
    "i2118p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a creature with a power using this rod",
    on=Trigger(Hit, through_this("i2118p1"), "you hit with this rod", creature=True),
)
def i2118p1(c: Cast) -> None:
    foe = _struck(c)
    for other in c.enemies():
        if other != foe and c.can_see(other):
            c.curse(on=other)
            return


@power(
    "i2274p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with a primal attack power using this totem",
    on=Trigger(
        Hit, through_this("i2274p1", Keyword.PRIMAL),
        "you hit with a primal power using this totem", creature=True),
)
def i2274p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.prone(on=foe)


@power(
    "i2295x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2295x1(c: Cast) -> None:
    """Written, and it needs no modifier on the amount of another row's
    boost. `p6186` asks `c.dice_for` for the die it adds, and the expression
    it is handed may carry a flat term -- `rng.roll` parses `NdM+K` and the
    bonus rides in the `Roll` -- so "add +1 to the d6 roll" is
    `c.change_dice` with `"1d6+1"`, the same one line `f999` and `f1836`
    already write against this row with a bigger die.

    The context `p6186` hands over says which kind of roll it is and which
    power rolled it, so the narrowing is exact."""

    c.change_dice("p6186", "1d6+1", on=c.me, when=cast_with(
        c, Keyword.DIVINE, also=lambda ctx: ctx.get("roll_kind") == "attack"))


@power(
    "i2297x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2297x1(c: Cast) -> None:
    """`c.curse` hangs a relation, and `relations.set` announces it, so the
    curse being laid is a readable event."""

    def laid(ev: RelationSet) -> None:
        if ev.kind_ is not Relation.CURSED_BY or ev.source != c.me:
            return
        for d in (FORT, REF, WILL):
            c.bonus(d, 1, kind="power", on=c.me, until=When.EONT)

    c.watch(RelationSet, laid, until=When.ENCOUNTER)


@power(
    "i2298x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2298x1(c: Cast) -> None:
    def laid(ev: RelationSet) -> None:
        if ev.kind_ is not Relation.CURSED_BY or ev.source != c.me:
            return
        c.bonus(AC, 1, kind="power", on=c.me, until=When.SONT)

    c.watch(RelationSet, laid, until=When.ENCOUNTER)


@power(
    "i2299x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2299x1(c: Cast) -> None:
    """"Reroll one of the extra damage dice granted by a critical hit. You
    must use the second result, even if it's lower."

    **The marker's own analysis was right and is what this is written
    from.** It had worked out that `c.reroll_ones(below=ANY_FACE, pick=1)`
    is this printed sentence exactly -- `below=ANY_FACE` is the card that
    prints no threshold, `pick=1` is one die whose second result stands
    even if it is lower -- and that the only thing missing was the dice:
    the rider is a `Mod` on `crit_damage` whose faces never left
    `equipment._crit_rider`'s closure, and every reroll hold is read in
    `Cast._roll_damage_dice`, which the rider does not go through.

    So `crit_dice=True` is a third narrowing on that verb rather than a
    verb of its own, and `_crit_rider` keeps its faces and reads the hold.
    Nothing here needed a new sentence; it needed the rider to look.

    **`on=c.me` because the wearer is who holds it**, and this is a
    `target=SELF` property: the rider being rerolled is the one on this
    rod's own critical, paid when its wearer scores one.

    **"With this rod"** is the gate: `equipment._lay_crit` hands on the blow. #1986.

    The marker's second paragraph is still true: `_roll_damage_dice` opens with
    `_take_maximum()`, which a critical satisfies, and returns before any hold is read -- so a hold
    narrowed to `ctx["crit"]` is unreachable on the one roll it is about.
    The narrowing had to be on the hold's key, not on a predicate."""
    c.reroll_ones(below=ANY_FACE, pick=1, crit_dice=True, on=c.me, when=cast_with(c))


@power(
    "i2308p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an implement power using this rod",
    on=Trigger(
        Hit, through_this("i2308p1", Keyword.IMPLEMENT),
        "you hit with an implement power using this rod", creature=True),
)
def i2308p1(c: Cast) -> None:
    kind = c.choose(
        [DamageType.ACID, DamageType.COLD, DamageType.FIRE, DamageType.LIGHTNING],
        "which energy",
    )
    amount = 5 + c.con_mod
    c.resist(amount, kind or DamageType.FIRE, on=c.me, until=When.EONT)
    for mate in c.within(1, side="team"):
        c.resist(amount, kind or DamageType.FIRE, on=mate, until=When.EONT)


@power(
    "i2314x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2314x1(c: Cast) -> None:
    """`Dropped.source` is who struck the killing blow, which is the only
    event that says "you reduced it" rather than "it took damage"."""

    def felled(ev: Dropped) -> None:
        if not by_this("i2314x1")(c.world, c.me, ev):
            return
        if ev.source == c.me and Keyword.DIVINE in _keywords_of(ev.power):
            c.temp_hp(c.enhancement, on=c.me)

    c.watch(Dropped, felled, until=When.ENCOUNTER)


@power(
    "i2318p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2318p1(c: Cast) -> None:
    """Gives back a pact boon's once-per-encounter charge, and the charge
    was never a gap -- `cf:warlock-f1s4` has retracted its own note. That
    boon is a row with `usage=ENCOUNTER`, so its charge **is** a use of the
    row, and `c.restore_use` hands one back; the feature's own watch already
    does exactly this when a cursed enemy drops."""
    c.restore_use("cf:warlock-f1s4", on=c.me)


@power(
    "i2320p1",
    level=2,
    cls=ITEM,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an implement power using this rod",
    on=Trigger(
        Hit, through_this("i2320p1", Keyword.IMPLEMENT),
        "you hit with an implement power using this rod", creature=True),
)
def i2320p1(c: Cast) -> None:
    """"An artificer healing power on an ally" is read as any healing you
    do to somebody else: `Healed` carries a source and a target and no
    power, so that is as close as the event gets."""

    def paid(ev: Healed) -> None:
        if ev.source == c.me and ev.target != c.me:
            c.heal(c.enhancement, on=c.me)

    c.watch(Healed, paid, until=When.EONT)


@power(
    "i2341p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a cursed enemy with an attack power using this rod",
    on=Trigger(
        Hit, both(through_this("i2341p1"), cursed_by_me),
        "you hit with this rod", creature=True),
    requires=on_leg("vestige"),
    requires_text="needs the pact that prints primary vestiges",
)
def i2341p1(c: Cast) -> None:
    """Bargains afresh with one of the leg's own two remnants.

    Printed: *"You make one of your primary vestiges your active vestige."*
    One line, because `c.bargain` already ends any standing bargain, offers
    a `c.choose` over more than one, and returns `""` on an empty set.

    **`requires=on_leg("vestige")`, which is the printed requirement said
    in the column.** The card prints no Prerequisite line, but "your
    primary vestiges" is a thing only that pact has -- a warlock on any
    other leg has an empty set and this rod can do nothing. So the gate is
    the card's own sentence rather than an inference, and it is what makes
    the row refuse honestly in play instead of firing and declining.

    It is also what made the row **posable**, which is the longer half of
    the story. `audit.board` fields an item row on a fallback class, so
    this was posed on a striker with no pact: it fired 22 times, declined
    correctly every time, and reported SILENT for the board's reason rather
    than its own. The marker then described the instrument rather than the
    tree, which `todo` has no vocabulary for. `audit._class_of_leg` reads
    the leg off this gate and fields a warlock on it. #1042.

    The cursed gate is in the body rather than in the trigger because
    `HIT_BY_ME` is the file's shape for the printed "using this rod" and a
    second predicate would be a second place to keep the implement test.
    """
    c.bargain(*c.vestiges(primary=True))


@power(
    "i2407p1",
    level=2,
    cls=ITEM,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy",
    on=HIT_BY_ME,
)
def i2407p1(c: Cast) -> None:
    """Moves the whole count from the enemy struck to another one.

    **Lifting them off the old victim needs no verb, and that is the
    correction.** `Shrouds` is one `on` and one `count` on the *caster*,
    not an effect on the victim, and `c.shroud` zeroes the count whenever
    it is aimed at somebody new -- which is the printed rule that only one
    creature carries them at a time. So the first call of the loop below
    has already taken them off, and the old marker asked for a verb whose
    whole job was done by construction.

    Read before the loop, because the first `c.shroud` is what resets the
    count the loop is counting out. The cap is `c.shroud`'s own, which is
    the card's "up to the maximum number allowed"."""
    foe = _struck(c)
    if foe is None:
        return
    count = c.shrouds(on=foe)
    others = [e for e in c.within(10, side="enemy") if e != foe]
    other = c.whom(others if count else (), "who takes the shrouds", to="mark")
    if other is None:
        return
    for _ in range(count):
        c.shroud(on=other)


@power(
    "i2601x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2601x1(c: Cast) -> None:
    c.as_implement(only=("divine",), on=c.me)


@power(
    "i2605p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2605p1(c: Cast) -> None:
    """`c.widen_areas` is the wrong verb -- it grows the burst, catching a
    different set of squares -- but `c.add_target` is the right one, and
    the old marker predates it.

    A watcher's own `Cast` is long off the stack, so `dsl.running_below`
    falls through to whatever row is running *now*, which is exactly the
    burst being declared. `AttackDeclared` is announced from inside that
    row's target loop, so an appended creature is one its body is then
    called for.

    **The shape of the area is read now, and it needed no event field.**
    This used to be "adjacent to somebody in the burst", because the event
    names an attacker, a target, a power and a defence and not the square
    the area was centred on -- and that reading missed a creature standing
    beside an empty edge square. The centre was never missing: it is
    `Cast.origin`, and `running_below` already hands back the declaring
    `Cast` to reach it. So `dsl.area_of` gives the squares the burst or
    blast actually covers, the rim is one `spread` away, and "adjacent to
    the burst" is the printed sentence rather than an approximation of it.

    A close burst ignores the centre, which is right: `area_of` spreads it
    from the caster's own square, so this is one call for all three reach
    kinds.

    Enemies only, where the card says "1 creature". `c.add_target` appends
    to the outer power's list and that power then swings at whoever is on
    it, so offering an ally is a choice no side would make and the engine
    would make silently.

    Paragon's second and third creatures are out of scope."""
    from combat_engine.engine.dsl import area_of, running_below

    spent: list[int] = []

    def widen(ev: AttackDeclared) -> None:
        if spent or not through_this(c.ref)(c.world, c.me, ev):
            return
        aimed = get(ev.power or "")
        if aimed is None or aimed.reach is None:
            return
        if aimed.reach.kind not in AREA_OR_CLOSE:
            return
        below = running_below(c)
        covered = area_of(
            c.world, ev.attacker, aimed, getattr(below, "origin", None),
        )
        if not covered:
            return
        rim = spread(covered, 1) - covered
        for foe in c.enemies():
            if not (query.squares(c.world, foe) & rim):
                continue
            if c.add_target(foe):
                spent.append(1)
                return

    c.watch(AttackDeclared, widen, until=When.EONT)


@power(
    "i2606p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i2606p1(c: Cast) -> None:
    """"After rolling damage, you can reroll a number of damage dice equal
    to or less than the staff's enhancement bonus. You must keep the new
    results, and you can't reroll any die more than once."

    **`c.reroll_ones(below=ANY_FACE, pick=…)` is the verb**, and five
    symbols were filed for it across eight rows (#703). `c.reroll_damage`
    is a different and stronger rule -- the whole expression twice, keeping
    the higher -- and none of the eight prints that. What was in the way was
    one line: `_rolled_pick` carried `floor > faces`, copied from the
    looping case where it is necessary, so a floor above every face returned
    the roll untouched.

    **Both of the clauses the old reading gave away are back.** It used
    `c.reroll_damage`, which rolls the whole expression twice and keeps the
    higher -- a better deal than the card, which makes you keep the new
    result even when it is worse. And "you can't reroll any die more than
    once" is `_rolled_pick`'s own contract, where the loop's would reroll a
    low die until it stopped being low.

    The count is the **staff's own enhancement**, read off the thing in
    hand rather than written as a number: an item's bonus is a column and a
    character may be holding any tier of this staff.

    `until=When.EOT` stands, and the old note that it "stands for the rest
    of the turn rather than for the one power the free action answers" is
    still true -- the card ties the free action to one power's damage roll
    and the hold cannot be spent by one roll. Narrower than the turn would
    want `once=`, which `c.reroll_ones` does not take; wider than the card
    by one turn's worth of fire powers, and said rather than hidden."""
    held = c.my_weapon()
    reach = getattr(held, "enhancement", 0) if held is not None else 0
    c.reroll_ones(below=ANY_FACE, pick=max(1, reach), keyword=Keyword.FIRE,
                  on=c.me, until=When.EOT)


@power(
    "i2609x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i2609x1(c: Cast) -> None:
    """A skill-check bonus and nothing else."""


@power(
    "i2609p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2609p1(c: Cast) -> None:
    """The sustain is held on the caster and re-lays the concealment denial
    each time it is paid for, because `c.no_cover` is per-enemy and there
    is nothing board-wide to keep alive."""

    def deny() -> None:
        for foe in c.enemies():
            c.no_cover(on=foe, until=When.EONT)

    deny()
    c.on_sustain(
        c.effect(
            "ignores concealment", until=When.SUSTAIN, on=c.me, sustain=MINOR
        ),
        lambda: deny() if c.spend_points(1) else None,
    )


@power(
    "i2611p1",
    level=2,
    cls=ITEM,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    todo=("etl.item.second_base",),
)
def i2611p1(c: Cast) -> None:
    """The base item is a column. Nothing swaps one for another mid-fight,
    and the second critical rider printed in the header is that column's
    other half.

    **Measured, because the nearest verbs look like this and are not.**
    `item.base` for this ref is the one-element list `["staff"]`, so the
    other form the card prints is not in the data at all: a transform would
    have to write a base the column does not carry.

    **The crit half of this marker is gone, and this paragraph used to
    carry it.** It read *"the ETL takes one dice expression into
    `Magic.crit` ... so the 'when used as a melee weapon' half has nowhere
    to go even before anything swaps"*. There is somewhere now:
    `Magic.crit_more` carries the second printed expression with its type
    and its condition, and `equipment._CRIT_WHEN` turns 29 of the 43
    printed conditions into a `Mod.when` gate. `#1608`.

    This card's condition is one of the 13 with no gate, and the reason is
    **the other half of this same marker** rather than anything about the
    crit column: "used as a melee weapon" means this staff *after* the
    Power below transforms it, and the measurement two paragraphs down is
    that an implement is not a `Weapon` in the wearer's gear. A gate on
    `weapon and not ranged` was written and taken back out for exactly
    that -- it would pay on any melee swing the wearer made with an
    ordinary sword, which is strictly stronger than print.

    So the two gaps `#1608` identified under this one symbol collapse into
    one rather than splitting: the second base is the whole of what is
    missing, and `etl.item.second_base` names it correctly.

    **And the three writers that exist are all additive, where this card is
    exclusive.** `c.as_implement` sets a flag and its own note says why --
    "also serving as an implement, **while staying the weapon it is**".
    `c.weapon_group` re-files what a weapon is and *keeps the old group as
    a property*, because "every printed line here adds an identity rather
    than trading one". `c.as_weapon()`, the gap this file's header names,
    is the standing "a rod that is also a mace" line and is additive for
    the same reason. This is a minor action putting the item in one form
    **or** the other, and a verb that said "counts as both" would make it
    strictly better than print -- the dagger's crit die on every implement
    attack.

    **The object is NOT reachable, and this paragraph used to say it
    was.** It read *"`c.my_weapon()` hands back the `Weapon` this block's
    item sits on"*. Driven on this row's own board: the item sits in
    `Gear.worn` under the `implement` slot, `Gear.weapons` holds only the
    character's actual weapon, and `c.my_weapon()` answers **None**. An
    implement is not a `Weapon` in this engine.

    That matters because it closes the nearest-looking door. `c.as_weapon`
    takes a `base=` keyword whose own docstring is the opposite of the
    additive form this note rejects above -- it *"replaces the profile of
    the weapon this row's item already is, reversibly"*, which is exactly
    this card's exclusive toggle. But it returns `None` when the row's
    item is not a weapon in that creature's gear, and measured here it
    does: `c.as_weapon(base="w3594")` is `None` on the board. So the
    missing piece is not only a writer for what the object is -- it is the
    object.

    ## Which comes first: the base, and it is a DATA gap

    Read off the compendium entry, because the marker named a verb and
    the first blocker is not one. The structured field carries a single
    base:

        Implement: Staff
        Critical: +1d6 damage per plus, or +1d12 damage per plus when
                  used as a melee weapon

    So the second form lives in the **prose** only -- the entry's own
    sentence about transforming, and the Power's -- and in no column. The
    ETL did not drop it; the source does not carry it structurally. And
    the Critical line really is two values in one printed string, exactly
    as the paragraph above says.

    What is left is shaped like extraction rather than engine: a second
    base to import or declare. The crit column's half -- "a column that
    can hold a conditional second value" -- is built, so this is one gap
    and not two. #1570, #1608."""


@power(
    "i2614x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2614x1(c: Cast) -> None:
    """`p463` is a ref now, and the damage context carries `power`, so the
    gate is the ordinary one. This is an *item* bonus on top of the
    enhancement that row's own Special already adds -- two different
    kinds, so they stack."""
    c.bonus(
        "damage", c.enhancement, on=c.me, until=When.ENCOUNTER, kind="item",
        when=with_this(c, lambda ctx: ctx.get("power") == "p463"),
    )


@power(
    "i2614p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use p463",
    on=Trigger(DamageApplied, _damage_from("p463"), "p463 goes off"),
)
def i2614p1(c: Cast) -> None:
    """The ref is `p463`, read off this item's other block, which already
    names it. `c.add_target` is the verb.

    **`PowerUsed` is the wrong window for it, and looks like the right
    one.** `add_target` appends to whatever `dsl.running_below` finds,
    and `dsl.use` calls `cast.used()` *above* `world.running.append(cast)` --
    so during the announcement the row is not on the stack and there is
    nothing to append to. `PowerUsed.targets` is a `list(...)` copy, so
    reaching for it instead changes nothing either. The same reasoning
    `i1828x1` writes out: the consequence is readable where the
    declaration is not.

    So the window is the row going off. `p463` rolls no attack -- its
    whole body is one `c.flat` -- so its damage is the first thing it
    emits from inside the target loop, and a row answering that runs
    nested with the loop still walking. The appended creature is one the
    body is then called for.

    "No target can be more than 5 squares from any other" is, for the two
    the heroic tier allows, the pool within 5 of the one already hit.
    Paragon's third target is out of scope."""
    first = getattr(c.trigger, "target", None)
    if first is None:
        return
    for foe in c.within(5, of=first, side="enemy"):
        if foe != first and c.distance(foe) <= 20 and c.can_see(foe):
            c.add_target(foe)
            return


@power(
    "i2631x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i2631x1(c: Cast) -> None:
    """A skill bonus and a language."""


@power(
    "i2641p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you roll initiative",
    on=Trigger(InitiativeRolled, about_me, "you roll initiative"),
)
def i2641p1(c: Cast) -> None:
    """"Take 10" is not a bonus, so each creature's own roll is read back
    off `Initiative` and the difference handed to `c.initiative`, which is
    the one thing that moves a creature in the order after the roll."""

    def take_ten(who: int) -> None:
        ini = c.world.get(who, Initiative)
        rolled = ini.rolled if ini is not None else 0
        if rolled < 10:
            c.initiative(10 - rolled, on=who)

    take_ten(c.me)
    for mate in c.within(5, side="team"):
        take_ten(mate)


@power(
    "i2769p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with a divine attack power using this symbol",
    on=Trigger(
        Hit, through_this("i2769p1", Keyword.DIVINE),
        "you hit with a divine power using this holy symbol", creature=True),
)
def i2769p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.push(c.enhancement, on=foe)


@power(
    "i2772p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with an attack using this holy symbol",
    on=Trigger(Hit, through_this("i2772p1"), "you hit with this holy symbol"),
)
def i2772p1(c: Cast) -> None:
    """The twin of `i2304p1`, and the marker was aimed at the wrong thing.

    The printed line does not name a *row* at all: the allowance is the
    `CHANNEL_DIVINITY` group, refused by `dsl._group_spent` once any
    sibling has been used, so handing a use back is restoring whichever
    sibling spent it. No ref is wanted and none was ever missing.

    `c.first` because the importer gave this row a target and the effect
    is about the wielder, not about it."""
    if not c.first:
        return
    spent = c.expended(group=_CHANNEL)
    pick = c.choose(spent, f"{c.ref}: which expended row comes back") if spent else None
    if pick is not None:
        c.restore_use(pick)


@power(
    "i2773p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2773p1(c: Cast) -> None:
    """Written. The old marker said a check has no modifier key, and that
    was wrong twice over: `skills.modifier` reads `"skill"` beside the
    narrow `skill:<name>`, and `skills.ability_check` reads
    `"ability_check"` beside `ability:<name>`.

    What `once=` cannot do is share one spend across three keys -- its
    branches are attack, damage and defence, and a check is none of them --
    so the latch is hand-rolled. All three modifiers are laid plain and the
    first roll that could have used any of them ends all three; `SkillCheck`
    sums its modifiers in the resolve callback, so an after-window watch
    reads a roll the bonus has already paid for."""
    mate = c.whom(c.within(10, side="ally"), "who gains the bonus", to="aid")
    if mate is None:
        return
    laid = [
        c.bonus(what, c.enhancement, kind="power", on=mate, until=When.ENCOUNTER)
        for what in ("attack", "skill", "ability_check")
    ]

    def spend(ev: AttackRolled | SkillCheck) -> None:
        who = ev.actor if isinstance(ev, SkillCheck) else ev.attacker
        if who != mate:
            return
        for eff in laid:
            c.end_effect(eff, on=mate, why="used")

    for event in (AttackRolled, SkillCheck):
        c.watch(event, spend, until=When.ENCOUNTER)


@power(
    "i2778p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with an attack using this holy symbol",
    on=Trigger(Hit, through_this("i2778p1"), "you hit with this holy symbol"),
)
def i2778p1(c: Cast) -> None:
    c.bonus("attack", 2, kind="power", on=c.me, until=When.EONT, once=True)


@power(
    "i2780p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack made with this holy symbol",
    on=Trigger(Hit, through_this("i2780p1"), "you hit with this holy symbol", creature=True),
)
def i2780p1(c: Cast) -> None:
    """"By your encounter and daily powers" cannot be told from any other
    healing: `Healed` names a source and a target and no power. Paragon
    numbers are out of scope."""

    def extra(ev: Healed) -> None:
        # "By your encounter and daily powers" -- askable now that
        # `Healed` carries the row that did the healing.
        if ev.source == c.me and c.healed_by(
            ev, usage=(ENCOUNTER, DAILY)
        ):
            c.heal("1d6", on=ev.target)

    c.watch(Healed, extra, until=When.EOYT)


@power(
    "i2792p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a target with an attack delivered by this holy symbol",
    on=HIT_BY_ME,
)
def i2792p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is None:
        return
    c.penalty("save", 2, on=foe, until=When.EONT)
    c.no_healing(on=foe, until=When.EONT)


@power(
    "i2793p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with an attack delivered by this symbol",
    on=HIT_BY_ME,
)
def i2793p1(c: Cast) -> None:
    c.save(on=_pick(c, 10), bonus=c.enhancement)


@power(
    "i2809x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2809x1(c: Cast) -> None:
    c.as_implement(only=("primal",), on=c.me)


@power(
    "i2819x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2819x1(c: Cast) -> None:
    """"Charm and illusion effects" is the pair of keywords the row that
    laid the hold printed, which the save context carries."""
    c.bonus("save", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER,
            when=_save_keywords(Keyword.CHARM, Keyword.ILLUSION))


@power(
    "i2900x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2900x1(c: Cast) -> None:
    """The mend is written now, and `c.on_any_sustain()` was a general
    absence that is not there.

    That marker read "`c.on_sustain` answers the sustaining of an effect
    *this row* made, and this pays out when some other row is sustained",
    which is true about the verb and wrong about the reach. `c.on_sustain`
    takes **any** `Effect`, not one this row laid, so the only thing
    missing was a way to find somebody else's -- and `durations.apply`
    announces every effect it installs, `self.live[eff.id] = eff` happening
    **before** the emit, so a watcher is handed a hold that is already in
    the store. `EffectApplied` carries `source`, `target`, `duration` and
    `label` and no id, so the hold is pinned by those four and the newest
    id among them; there is no second effect with the same owner, maker,
    label and duration in the same instant.

    **"A wizard fire power" is read off `Effect.by`, not off the label.**
    `by` is the ref of the row that laid the hold -- defaulted from the
    label, so it is right for all 333 call sites and still right for the
    six in `cast.py` that label by content, which is the whole of #580.
    Reading `ev.label` and resolving *that* as a ref is the bug that issue
    fixed, so it is read from the effect rather than from the event.

    **"That can be sustained" is `When.SUSTAIN` and nothing else.** An
    effect carrying `When.SUSTAIN` with no `sustain_cost` is one nothing
    can keep going -- `durations._warn_sustainless` says so out loud -- and
    it lapses after a round, so it never reaches the callback either way.
    No test for the cost here: that would be asking the row to re-derive a
    refusal the clock already makes.

    **"Through this tome" is gated now, and this paragraph used to say it
    was unaskable.** It read *"neither context carries the item, so every
    such rider is written always-on"*, which was this file's first
    premise and was true of the two gates that existed -- a `when=` on an
    attack context and `_hit_through`'s `ev.result`. Neither reaches an
    `EffectApplied`.

    `#1646` is the third reader and it needed no new field: an effect's
    label **leads with the ref of the row that laid it** -- the convention
    `audit._claimed` already depends on -- so
    `c.through_implement(ev=)` resolves the power from the label and asks
    `resolve._implement_for`. The rider is no longer always-on, and the
    over-application this paragraph describes (a wizard carrying a second
    implement) is gone.

    **A green audit here is earned by the arming and not by the mend**, so
    do not read one as evidence. The board credits this row off
    `EffectApplied(label='i2900x1 trigger')` -- the watch itself -- which
    is in `DID_SOMETHING`, and the board's caster never uses a sustainable
    wizard fire power. The clause was proven by hand instead: `p1435`
    sustained while bloodied heals 1 (the `+1` tome's enhancement) credited
    to this ref, the same hold at full hit points heals nothing, and
    `p13993` -- wizard, sustained, *shadow* -- heals nothing while
    `_laid_by` still resolves it, so the refusal is the keyword and not a
    failed lookup.

    Still dropped: the tome holding two chosen daily powers. `c.borrow_row`
    is not that store -- it samples the set when a row is used and records
    no pick -- and `i2900p1` is written off that sampling. This clause is
    the pick surviving acquisition, which is `chargen`'s to hold.
    **And the two daily powers the tome contains.** *"Choose these
    powers when you acquire the tome; they cannot be changed later"* is
    a build-time pick: `chargen.BUILD_OPTIONS` records
    `option:<ref>:<power>` for each, `c.chosen_options` reads them back
    and `c.grant_row` hands them over. `f2441`'s shape, and the pool is
    a function in that table because *"wizard daily fire powers ... of a
    level equal to or lower than that of the tome"* is a set only the
    registry can answer -- see `chargen._dailies_of`.

    Two really are dealt here, where the cold tome beside this one gets
    one: at a base level of 2 the import holds two level-1 wizard fire
    dailies with an attack line. Measured.
    """

    def armed(ev: EffectApplied) -> None:
        if ev.source != c.me or ev.duration != When.SUSTAIN.value:
            return
        mine = [
            eff
            for eff in c.world.effects.live.values()
            if not eff.ended
            and eff.when is When.SUSTAIN
            and eff.source == c.me
            and eff.owner == ev.target
            and eff.label == ev.label
        ]
        if not mine:
            return
        held = max(mine, key=lambda eff: eff.id)
        row = _laid_by(held)
        if row is None or row.cls != "wizard":
            return
        if Keyword.FIRE not in _keywords_of(row.ref):
            return
        # **"Through this tome", and `ref=` rather than `ev=` here.**
        # `c.through_implement(ev=)` resolves an `EffectApplied`'s power
        # from the label's leading ref, and this handler has already done
        # better than that: `_laid_by(held)` reads `Effect.by`, which is
        # the source `#580` established is right for all 333 call sites
        # and still right for the six that label by content. Reading the
        # label when the effect is in hand would be the bug that issue
        # fixed, one layer out. `#1646`.
        if not c.through_implement("i2900", ref=row.ref):
            return

        def mend() -> None:
            if c.bloodied(on=c.me):
                c.heal(c.enhancement, on=c.me)

        c.on_sustain(held, mend)

    c.watch(EffectApplied, armed, until=When.ENCOUNTER)
    for got in c.chosen_options(c.ref):
        c.grant_row(got, on=c.me, until=When.ENCOUNTER)


@power(
    "i2900p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.IMPLEMENT],
)
def i2900p1(c: Cast) -> None:
    """The twin of `i2899p1` a tier down and in the other element, and
    written the same way: `c.borrow_row` reads the set the tome would have
    been stocked from off the registry, walking down from the tome's rung,
    and `uses=1` is "during this encounter".

    The price is charged too -- see `i2899p1` for the full note. "Nothing
    enumerates the bearer's unspent dailies" was the one thing the old
    marker got wrong; `c.unspent` is that enumeration and `_tome_trade`
    the whole printed sentence."""
    from combat_engine.content.items.implement_b import _tome_trade

    _tome_trade(c, 2, Keyword.FIRE)


@power(
    "i2911p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.THUNDER],
    trigger="an enemy hits your spirit companion or a nearby ally in melee",
    on=Trigger(Hit, _melee_on_my_side, "an enemy hits an ally in melee"),
)
def i2911p1(c: Cast) -> None:
    """A companion is on your side and in the target pool, so the one
    predicate covers both halves of the printed trigger."""
    ev = c.trigger
    foe = getattr(ev, "attacker", None)
    mate = getattr(ev, "target", None)
    if foe is None or mate is None or c.distance(mate) > 5:
        return
    c.flat(c.wis_mod, dtype=DamageType.THUNDER, on=foe)
    c.push(c.enhancement, on=foe)


@power(
    "i2962x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2962x1(c: Cast) -> None:
    """Written. The whole card is one ranged clause and no area one.

    **The note saying `dsl._stretched` was not the route was stale**, for
    the reason f1995 and i2771x1 now carry: #533 moved the stretch into
    `dsl._reach_of`, so `_within_reach` and `actions.perform` read the same
    number `area_of` does.

    **"Utility" is still not a column**, so the narrowing is the absence of
    an attack line, which is a reading and not a dropped clause -- there is
    no marker for it because there is nothing to wait for. It is right for
    every arcane row in the tree that prints no attack, and would miss a
    utility power that rolls one. 143 arcane rows print a ranged line and no
    attack. #737."""
    me = c.me
    plus = c.enhancement

    def an_arcane_utility(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        return (
            ctx.get("range_kind") == "ranged"
            and p is not None
            and p.attack is None
            and Keyword.ARCANE in p.keywords
        )

    c.bonus("range", plus, on=me, until=When.ENCOUNTER,
            when=an_arcane_utility)


@power(
    "i2982x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2982x1(c: Cast) -> None:
    c.as_implement(only=("primal",), on=c.me)


@power(
    "i3181p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy hits you",
    on=Trigger(Hit, targets_me, "an enemy hits you"),
)
def i3181p1(c: Cast) -> None:
    foe = getattr(c.trigger, "attacker", None)
    if foe is not None:
        c.grants_advantage(on=foe, until=When.EONT, to="me", when=cast_with(c))


@power(
    "i3182x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    
)
def i3182x1(c: Cast) -> None:
    """A rod usable as a melee weapon, functioning as a mace.

    `i1656x1`'s sibling, and the same mace profile for the same reason: the
    card names the weapon it functions as and prints no numbers of its own.
    """
    c.as_weapon(damage="1d8", group="mace", proficiency=2)
@power(
    "i3193x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i3193x1(c: Cast) -> None:
    """A skill-check bonus and nothing else."""


@power(
    "i3195x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i3195x1(c: Cast) -> None:
    """A skill-check bonus and a short-rest ritual."""


@power(
    "i3195p1",
    level=2,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i3195p1(c: Cast) -> None:
    """Recalling the item to your hand moves an object, not a creature, and
    has no consequence a fight can see."""


@power(
    "i3503x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3503x1(c: Cast) -> None:
    """Ranged or area **divine** powers only, which is narrower than what this
    laid.

    It vetoed the window whatever opened it, so it also covered walking away --
    which the printed line does not, and which made the property **stronger
    than its card**. `c.no_provoke` takes a `when=` now.

    **The gate tests only the keyword.** `Power.provokes_on` opens this window
    for `ranged`, `area_burst` and `wall` and nothing else, so a window that
    exists is already a ranged or area attack; re-checking the shape would be a
    second copy of that rule. `ctx["why"]` reads `"<ref> is a ranged power"`, so
    the provoking row is its first token.

    "With this implement" is not tested, for the reason `f3742` gives: the
    implement in hand is not on the context, and a divine implement attack made
    while holding this symbol is made with it."""
    def divine_ranged(ctx: dict[str, Any]) -> bool:
        row = get(str(ctx.get("why", "")).split(" ", 1)[0])
        return (row is not None and Keyword.DIVINE in row.keywords
                and c.through_implement("i3503", ref=row.ref))

    c.no_provoke(on=c.me, until=When.ENCOUNTER, when=divine_ranged)


@power(
    "i569x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i569x1(c: Cast) -> None:
    """Plain "extra damage", so untyped."""
    # Imported here as `_tome_trade` is in this file: the helper lives
    # beside `i2301x1`'s worked example rather than being copied.
    from combat_engine.content.items.implement_b import _through_this

    c.bonus(
        "damage",
        1 + c.enhancement // 2,
        on=c.me,
        until=When.ENCOUNTER,
        # **Narrowed to a blow made through this totem.** `#1600`: the
        # card says *"attacks made through this totem"* and the bonus was
        # laid for the whole encounter while the totem was held --
        # print's case for one implement in hand and wider than print for
        # two. `_through_this` is composed with the bloodied test rather
        # than replacing it, so the two halves of the sentence cannot
        # disagree.
        when=_through_this(
            "i569",
            lambda ctx: ctx.get("target") is not None
            and c.bloodied(on=ctx["target"]),
        ),
    )


@power(
    "i577x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i577x1(c: Cast) -> None:
    """The damage context carries `target`, so the victim's type words are
    the gate. Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: Keyword.PRIMAL in _keywords_of(str(ctx.get("power", "")))
        and ctx.get("target") is not None
        and "construct" in c.kinds_of(on=ctx["target"])),
    )


@power(
    "i577p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    trigger="you hit an enemy with a primal implement power using this totem",
    on=Trigger(
        Hit, through_this("i577p1", Keyword.PRIMAL, Keyword.IMPLEMENT),
        "you hit with a primal implement power using this totem", at_once=True, creature=True),
)
def i577p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.flat(5, dtype=DamageType.FIRE, on=foe, hit=c.trigger)


@power(
    "i578x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i578x1(c: Cast) -> None:
    """The attack context carries `attacker`, and `c.suffering` is exactly
    "subject to an effect caused by you"."""
    for d in (AC, FORT, REF, WILL):
        c.bonus(
            d,
            2,
            kind="item",
            on=c.me,
            until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("attacker") in c.suffering(),
        )


@power(
    "i928x1",
    level=2,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i928x1(c: Cast) -> None:
    """Poison by the laying row's keyword, with the burn's own type as
    the fallback for an ongoing poison laid by a row printing none."""
    c.bonus(
        "save", 2, kind="item", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: Keyword.POISON in ctx.get("keywords", ())
        or DamageType.POISON in types_in(ctx),
    )


@power(
    "i928p1",
    level=2,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    trigger="you hit an enemy with a melee attack using this ki focus",
    on=Trigger(Hit, both(by_me, by_melee), "you hit in melee with this focus", creature=True),
)
def i928p1(c: Cast) -> None:
    """"Your Strength or Wisdom modifier" is the wielder's choice, taken as
    the better of the two. Paragon numbers are out of scope."""
    foe = _struck(c)
    if foe is not None:
        c.ongoing(2 + max(c.str_mod, c.wis_mod), DamageType.POISON, on=foe)


# -- level 3 ----------------------------------------------------------------


@power(
    "i1029p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you bloody an enemy with an attack",
    on=Trigger(Bloodied, _i_bloodied_one, "you bloody an enemy", creature=True),
)
def i1029p1(c: Cast) -> None:
    foe = getattr(c.trigger, "actor", None)
    if foe is not None:
        c.grants_advantage(on=foe, until=When.SAVE_ENDS, to="me")


@power(
    "i1035p1",
    level=3,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.NECROTIC],
    trigger="you make a melee attack using this ki focus",
    on=Trigger(
        AttackDeclared, both(by_me, by_melee), "you make a melee attack"
    ),
)
def i1035p1(c: Cast) -> None:
    c.deals(DamageType.NECROTIC, until=When.EOT, on=c.me, implement=True)


@power(
    "i1162x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1162x1(c: Cast) -> None:
    """"The first saving throw it makes against that condition" is
    `once=True`: the penalty is spent by whichever save comes first."""

    def held(ev: ConditionApplied) -> None:
        if not c.through_implement("i1162", ev=ev):
            return
        if ev.source != c.me or ev.condition not in _HOLDS:
            return
        c.penalty("save", 2, on=ev.target, until=When.ENCOUNTER, once=True,
                  when=lambda ctx, held=ev.condition: held in ctx.get("conditions", ())
                  and getattr(ctx.get("effect"), "source", None) == c.me)

    c.watch(ConditionApplied, held, until=When.ENCOUNTER)


@power(
    "i1202p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you are first bloodied during an encounter",
    on=Trigger(Bloodied, about_me, "you are bloodied"),
)
def i1202p1(c: Cast) -> None:
    """"First bloodied" is the encounter usage: a creature is bloodied once
    on the way down and the row has one use."""
    c.bonus("damage", c.str_mod, kind="power", on=c.me, until=When.EONT,
            when=cast_with(c))


@power(
    "i1260p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.POISON],
)
def i1260p1(c: Cast) -> None:
    """"The next power ... during this turn" is latched on the first ref
    seen, so the rider rides every target of that one power and nothing
    after it. Paragon numbers are out of scope."""
    latch: list[str] = []

    def bite(ev: Hit) -> None:
        if not through_this("i1260", Keyword.PRIMAL)(c.world, c.me, ev):
            return
        if not latch:
            latch.append(ev.power)
        if ev.power == latch[0]:
            c.ongoing(5, DamageType.POISON, on=ev.target)

    c.watch(Hit, bite, until=When.EOT)


@power(
    "i1283x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1283x1(c: Cast) -> None:
    def felled(ev: Dropped) -> None:
        if ev.source == c.me:
            c.shift(1)

    c.watch(Dropped, felled, until=When.ENCOUNTER, waits=True)


@power(
    "i1298x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1298x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.FIRE, Keyword.IMPLEMENT)),
    )


@power(
    "i1298p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.IMPLEMENT],
)
def i1298p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1166")


@power(
    "i1344x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1344x1(c: Cast) -> None:
    def flatten(ev: Hit) -> None:
        if _crit_by_me(c, ev):
            c.prone(on=ev.target)

    c.watch(Hit, flatten, until=When.ENCOUNTER, waits=True)


@power(
    "i1344p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FORCE],
    trigger="you hit with a power that has the force keyword",
    on=Trigger(
        Hit, both(by_me, by_keyword(Keyword.FORCE)), "you hit with a force power"
    ),
)
def i1344p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.slide(c.enhancement, on=foe)


@power(
    "i1345x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1345x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.FORCE)),
    )


@power(
    "i1345p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FORCE, Keyword.IMPLEMENT],
)
def i1345p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p463")


@power(
    "i1355p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you hit an enemy with a melee attack using this ki focus",
    on=Trigger(Hit, both(by_me, by_melee), "you hit in melee with this focus", creature=True),
)
def i1355p1(c: Cast) -> None:
    """The flight is granted only for the move it pays for, so "you must
    land at the end of this movement" needs nothing said: the mode expires
    with the turn and the creature is back on the floor."""
    c.no_provoke(on=c.me, until=When.EOT)
    c.mode("fly", c.enhancement, on=c.me, until=When.EOT)
    c.move(c.enhancement, at="fly")


@power(
    "i1534x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1534x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.FIRE, Keyword.IMPLEMENT)),
    )


@power(
    "i1534p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FORCE, Keyword.IMPLEMENT],
)
def i1534p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1458")


@power(
    "i1555p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack power using this rod",
    on=Trigger(Hit, through_this("i1555p1"), "you hit with this rod", creature=True),
)
def i1555p1(c: Cast) -> None:
    """The reaction is armed rather than offered: the whole clause is "the
    next time that enemy misses you", which is one watch with its own
    latch. `c.conceal` is board-wide, so "against that enemy" over-applies
    for the one turn it lasts."""
    foe = _struck(c)
    if foe is None:
        return
    spent: list[int] = []

    def missed(ev: Miss) -> None:
        if spent or ev.attacker != foe or ev.target != c.me:
            return
        spent.append(1)
        c.shift(3)
        c.conceal(on=c.me, until=When.EONT)

    c.watch(Miss, missed, until=When.ENCOUNTER, waits=True)


@power(
    "i1612x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1612x1(c: Cast) -> None:
    """A plain "+2 bonus" with no type word, so untyped. "Melee attacks" is
    the power's reach, which the damage context does carry. Paragon
    numbers are out of scope."""

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        if foe is None or _reach_of(ctx.get("power")) != "melee":
            return False
        return c.is_(Condition.DAZED, on=foe) or c.is_(Condition.STUNNED, on=foe)

    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, when=gate)


#: The monk's Flurry of Blows, which is five rows and not one: each monastic
#: tradition grants its own, and a card saying "your flurry of blows power"
#: means whichever you have. All five are declared.
_FLURRIES = frozenset({"p7448", "p11207", "p13123", "p16131", "p16132"})


@power(
    "i1612p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use one of p7448, p11207, p13123, p16131, p16132",
    on=Trigger(
        PowerUsed,
        lambda w, me, ev: ev.actor == me and ev.power in _FLURRIES,
        "you use that class power",
    ),
)
def i1612p1(c: Cast) -> None:
    """Bloodied enemies the flurry damages stop healing for a round.

    **The trigger is a family, not a row**, which is why it had nothing to
    declare `on=` against: the monk's flurry is one of five, each granted by a
    different monastic tradition, and the card means whichever one you have.
    `_FLURRIES` is that set -- all five are declared -- and the predicate asks
    whether the power used is any of them.

    "During this turn ... you damage" is a second watcher rather than a
    clause on the trigger: the trigger is the *use*, and the damage lands
    once per target afterwards. Bloodied is read at the moment the blow
    lands, which is what the card asks.
    """
    me = c.me

    def stops_healing(ev: DamageApplied) -> None:
        # **`detail`, not `power`.** `DamageApplied` carries no `power` field
        # at all -- its own docstring says `detail` is "what dealt it, a power
        # ref where one did" -- so a gate on `ev.power` is false in every
        # fight and the row would look written and do nothing.
        if ev.source != me or getattr(ev, "detail", "") not in _FLURRIES:
            return
        if c.bloodied(on=ev.target):
            c.no_healing(on=ev.target, until=When.EONT)

    c.watch(DamageApplied, stops_healing, until=When.EOT, on=me, label=c.ref)


@power(
    "i1656x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    
)
def i1656x1(c: Cast) -> None:
    """A rod that is also a mace, as well as an implement.

    The card gives no die or proficiency of its own -- "functions as a
    mace" -- so it takes a mace's: a simple one-handed weapon, 1d8, +2
    proficiency. The enhancement is the rod's own, which is the printed
    "applies its enhancement bonus to attack and damage rolls".

    It stays an implement: `c.as_weapon` adds a profile and takes nothing
    away, so `c.as_implement`'s side of the item is untouched.
    """
    c.as_weapon(damage="1d8", group="mace", proficiency=2)
@power(
    "i1656p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.ACID],
    trigger="you hit a target with an attack using this rod",
    on=Trigger(
        Hit, through_this("i1656p1"),
        "you hit with this rod", at_once=True, creature=True),
)
def i1656p1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    foe = _struck(c)
    if foe is None:
        return
    c.damage("1d8", dtype=DamageType.ACID, on=foe, hit=c.trigger)
    c.penalty("attack", 2, on=foe, until=When.EONT)


@power(
    "i1712p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you spend an action point to take an extra action",
    on=Trigger(ActionPointSpent, about_me, "you spend an action point"),
)
def i1712p1(c: Cast) -> None:
    c.save(on=c.me, bonus=c.enhancement)


@power(
    "i1738x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1738x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.LIGHTNING)),
    )


@power(
    "i1738p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
)
def i1738p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p12732")


@power(
    "i1821x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1821x1(c: Cast) -> None:
    """The ref is `p1164`, read off this item's other block -- `i1821p1`
    is that row and the property is about the zone that row lays.

    Doubling a standing zone's bite is still not something anything does,
    but it does not have to be: `Cast.burns` deals the zone's damage with
    `detail=f"{ref} zone"`, so the bite is a readable `DamageApplied` and
    a second helping of the same size doubles it from outside. The
    printed minimum of 2 is the row's own `max(1, wis_mod)` paid twice."""

    def again(ev: DamageApplied) -> None:
        if ev.source == c.me and (
                ev.detail == "p1164 zone" and ev.amount > 0
                and c.through_implement("i1821", ref="p1164")):
            c.flat(max(1, c.wis_mod), dtype=DamageType.FORCE, on=ev.target)

    c.watch(DamageApplied, again, until=When.ENCOUNTER)


@power(
    "i1821p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.FORCE, Keyword.IMPLEMENT],
)
def i1821p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1164")


@power(
    "i1822x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1822x1(c: Cast) -> None:
    """Written: every square a creature under the wearer's `p1457` spends
    approaching costs it one extra.

    **The missing quarter was the word "toward", and the old note said
    exactly where the gap was.** `c.aura(1, difficult=c.ref)` and
    `c.difficult_for(zone=)` had the arithmetic right -- one extra square to
    enter is what difficult terrain costs, which `i520x1` settles -- and
    neither could carry a direction, because `World.difficult` answers with a
    set of squares and a square is never asked what was stepped off.
    `World.crossing` answers with a function of the crossing now, and
    `c.movement_tax` is the verb over it.

    **Hung on the hit rather than on a membership test**, which is what
    *"a target affected by your p1457"* comes to: that row's rider is laid on
    a hit and runs to the end of the target's next turn, so the tax is laid
    at the same moment with the same duration and the two cannot drift apart.
    A miss lays neither.

    `toward=c.me` is explicit even though it is the default, because the
    printed sentence is "toward **you**" and the wearer is the one creature
    this property is about."""

    def tagged(ev: Hit) -> None:
        if ev.attacker != c.me or ev.power != "p1457":
            return
        c.movement_tax(1, on=ev.target, toward=c.me, until=When.EOTNT)

    c.watch(Hit, tagged, until=When.ENCOUNTER, on=c.me, label=f"{c.ref} approach")


@power(
    "i1822p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FEAR, Keyword.IMPLEMENT, Keyword.RADIANT],
)
def i1822p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1457")


@power(
    "i1823x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1823x1(c: Cast) -> None:
    """The ref is `p1333`, read off this item's other block: `i1823p1`
    resolves to it and the property names the same row. The damage
    context carries `power`, so the gate is the one `i2614x1` uses.
    Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _is_row("p1333")),
    )


@power(
    "i1823p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
)
def i1823p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1333")


@power(
    "i1824x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1824x1(c: Cast) -> None:
    """The brief gives this one's ref, so the power can be named outright.
    "Your first attack next turn" is `once=True` on a grant that runs to
    the end of that turn."""

    def linger(ev: Hit) -> None:
        if not by_this("i1824x1")(c.world, c.me, ev):
            return
        if ev.attacker != c.me or ev.power != "p1456":
            return
        c.grants_advantage(on=ev.target, until=When.EONT, to="me", once=True)

    c.watch(Hit, linger, until=When.ENCOUNTER)


@power(
    "i1824p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.CHARM, Keyword.IMPLEMENT, Keyword.PSYCHIC],
)
def i1824p1(c: Cast) -> None:
    """"As the <name> power" with the ref given: the item's row hands the
    swing straight to the named row rather than restating it."""
    _as_row(c, "p1456")


@power(
    "i1826x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1826x1(c: Cast) -> None:
    """Re-aimed: the ref is `p1333`'s neighbour `p1458`, read off this
    item's other block, so the naming gap is closed and was never the
    hold.

    **What held it was telling that row's two blows apart, and the event
    says which now.** `p1458` deals its hit with `c.damage` and its
    rebound with `c.flat`, both as `DamageApplied(source=me,
    target=victim, dtype=FIRE, detail="p1458")` -- identical on every
    field the event used to carry. `c.by_attack()` is the field that
    differs: True for the hit's damage line, False for the rebound.

    Only the rebound is "damage from attacking you", and splashing both
    would give the at-will a second area it does not print -- which is
    what the old note said and is exactly what the gate now prevents.

    **Not `from_attack`.** That flag means "offered damage modifiers", is
    `True` by default, and is set for a `c.flat` payout as much as for an
    attack's -- so it could not have told these two blows apart either.
    #731.

    `f2195` is the feat side of the same pair and closes with it."""
    me = c.me

    def splash(ev: Any) -> None:
        if ev.source != me or ev.detail != "p1458" or ev.amount <= 0:
            return
        if c.by_attack(ev=ev):
            return      # the hit itself, not the "because you took damage" half
        pool = [
            foe for foe in c.within(5, of=ev.target, side="enemy")
            if foe != ev.target
        ]
        if not pool:
            return
        other = c.choose(pool, f"{c.ref}: who else catches the fire")
        if other is not None:
            c.flat(5, dtype=DamageType.FIRE, on=other)

    c.watch(DamageApplied, splash, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "i1826p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.IMPLEMENT],
)
def i1826p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1458")


@power(
    "i1828x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1828x1(c: Cast) -> None:
    """The ref is given now, so the push is writable.

    Hung on `Hit` rather than on `PowerUsed`: the use is announced before
    the body runs, so a push laid there would happen before the damage
    the printed line waits for. "Used through this wand" cannot be gated,
    as the file's opening note says, so it is written always-on."""
    from combat_engine.content.items.implement_b import _hit_through

    me = c.me

    def shove(ev: Hit) -> None:
        if (ev.attacker == me and ev.power == "p463"
                and _hit_through("i1828", ev)):
            c.push(1, on=ev.target)

    c.watch(Hit, shove, until=When.ENCOUNTER, waits=True)


@power(
    "i1828p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
)
def i1828p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p463")


@power(
    "i1831x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1831x1(c: Cast) -> None:
    """The ref is `p1167`, read off this item's other block. `query.
    cover_waived` is handed the whole attack context, `power` included,
    so `c.ignore_cover(when=)` narrows to the one row."""
    c.ignore_cover(
        on=c.me, until=When.ENCOUNTER, when=_is_row("p1167")
    )


@power(
    "i1831p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.COLD, Keyword.IMPLEMENT],
)
def i1831p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1167")


@power(
    "i1832x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1832x1(c: Cast) -> None:
    """The ref is given now; the origin square is not, and the earlier
    note on this row was wrong. `c.origin` is *this* row's own aim, and a
    watcher on another row's `Hit` is handed `attacker`, `target`,
    `power`, `critical`, `branch` and `among` -- the square the burst was
    centred on is nowhere on the event.

    **This row READS an origin, which is why the marker stays `Hit.origin`
    and is not re-pointed.** `c.origin_of()` was one symbol over two
    opposite needs and was split for it: `i2927x1` and `i3085p2` both want
    to **move** a power's origin, which is a writer, as do the three rows
    on `c.area_origin()` and `f1709b` on `c.use_power(origin=)`. A verb
    that sets an origin would leave this row exactly as refused while
    reporting it ready.
    Checked rather than assumed -- `Cast.origin` is a field on the live
    `Cast` and nothing copies it onto the world or onto any announcement,
    so no listener can reach another use's aim.

    **The event is the gap, not the verb, and the event decides the
    symbol.** The clause is a damage rider on a hit, so it is the
    `extra_damage` shape: a `Hit` watcher gated on `ev.power == "p1166"`
    and the target standing in the origin square. `m5440a4` and `m5441a6`
    want the same field off the same event and already share this symbol.
    The read-side siblings that are *not* this one are not interchangeable
    with it: `PowerResolved.origin` (`f2152b`) needs it on the resolution
    announcement, which fires once for the whole use rather than per
    target, and `resolve.ctx(origin=)` (`p16653`) needs it in the modifier
    context. Three events, three symbols, which is the one-gap-one-symbol
    rule rather than three names for one thing.

    **Written now that `Hit` carries it** -- `#1426` puts the attack's
    origin squares on the announcement, as a plain attribute for `#703`'s
    reason: `Cast._origin_squares` falls back to the swinger's own square,
    so an origin is set on essentially every attack and a declared field
    would have printed on all 487 `Hit`/`Miss` lines in the fixtures.

    `query.squares` for the target rather than its `Position.square`,
    because a Large creature occupies several and the card says
    *"occupying the origin square"* -- any of its squares being the origin
    is occupying it. The same reason `_origin_squares` returns a set.

    `getattr` with a default, deliberately: this reads a **plain
    attribute**, so a `Hit` raised by a path that sets none must leave the
    rider unpaid rather than raise. That is the honest cost of the
    attribute choice above, and it is stated rather than hidden.
    """
    me = c.me

    def in_the_origin(ev: Any) -> None:
        if ev.attacker != me or ev.power != "p1166":
            return
        origin = getattr(ev, "origin", ()) or ()
        if not origin:
            return
        from combat_engine.engine.query import squares as _squares

        if _squares(c.world, ev.target) & set(origin):
            c.damage("1d6", dtype=DamageType.FIRE, on=ev.target, hit=ev)

    c.watch(Hit, in_the_origin, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "i1832p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.IMPLEMENT],
)
def i1832p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1166")


@power(
    "i1836x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1836x1(c: Cast) -> None:
    """`p1169`'s close blast 3, offered as a close burst 1 instead.

    **"Nothing turns one shape into another" is stale.** `c.reshape_area`
    takes a callable on the printed `Range`, so a blast becomes a burst --
    and `c.reshape_area`'s own narrowing list names this row as the `ref`
    case. #614.

    **`optional=True` is the printed "you can make it".** Replacing would
    take the blast away from a wizard who still has it printed on the
    card; contributed, `dsl.branches_for` offers the burst beside it and
    `dsl.reach_of` resolves whichever index was aimed.

    `ref="p1169"` is the row the property names, and deliberately not
    `i1836p1` as well: that block is the item's own grant of the same
    power for somebody who does not have it, and the card's sentence is
    about the power this wand is named for."""
    c.reshape_area(
        lambda _r: CloseBurst(1),
        ref="p1169",
        optional=True,
        on=c.me,
        until=When.ENCOUNTER,
    )


@power(
    "i1836p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.THUNDER],
)
def i1836p1(c: Cast) -> None:
    _as_row(c, "p1169")


@power(
    "i1927p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1927p1(c: Cast) -> None:
    """`cf:paladin-f0` is declared now, and its own docstring says what
    "the use of it" means: the feature lays nothing and grants no power,
    and the once-a-fight allowance is `group=CHANNEL_DIVINITY` on the rows
    that spend it, refused by `dsl._group_spent` the moment any sibling
    has been used. So handing the use back is handing back whichever
    sibling was spent -- the idiom `c.expended`'s own docstring was
    written for, and `p11291` already uses.

    Returns without spending the item's day if nothing has been used,
    which is the Requirement the line implies. The old marker named the
    naming gap, which has closed; it had already."""
    spent = c.expended(group=_CHANNEL)
    pick = c.choose(spent, f"{c.ref}: which expended row comes back") if spent else None
    if pick is not None:
        c.restore_use(pick)


@power(
    "i1949p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
)
def i1949p1(c: Cast) -> None:
    """*"Choose a target within 10 squares of you. Until the end of the
    encounter, this target is considered half as far away for the purpose
    of ranged attacks made with this orb."*

    **The old note had the gap located exactly and refused the wrong
    shape for the right reason.** `_reach_of` asks `_stretched` with a
    context of `power` and `range_kind` and no room for a creature, and
    `_within_reach` resolves one number for the power before it loops
    over candidates -- so the nearest available hold said *"every enemy
    is nearer"*. On a row whose only clause this is, that doubles the
    orb's reach to everybody for the rest of the encounter.

    `c.range_to` is the narrowed form: held on the caster, gated on the
    `target` key the modifier context already carries, and read by
    `dsl._apparent` in **both** `_within_reach`, which enforces a range,
    and `candidates`, which offers one. A target the menu never offers
    is a clause nobody gets.

    Measured from the caster's own square only. A borrowed or a
    companion origin is a different creature's distance, and the card is
    about this one's."""
    foe = c.target
    if foe is None:
        return
    c.range_to(foe, on=c.me, until=When.ENCOUNTER,
               when=cast_with(c, also=lambda ctx: ctx["range_kind"] == "ranged"))


@power(
    "i1949p2",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make a ranged attack on the enemy this orb has marked out",
    on=Trigger(
        AttackDeclared, both(through_this("i1949p2"), by_ranged),
        "you make a ranged attack with this orb"),
)
def i1949p2(c: Cast) -> None:
    """The concealment and cover half is `c.ignore_cover`; line of sight
    and line of effect are geometry with no override. Which enemy the
    orb's encounter power marked out is not tracked, since that row is
    itself unwritten."""
    c.ignore_cover(on=c.me, until=When.EOT)


@power(
    "i1952p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(5),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="an enemy within 5 squares of you saves against ongoing damage",
    on=Trigger(
        SavingThrow,
        _enemy_burning_save,
        "an enemy within 5 saves against ongoing damage",
    ),
)
def i1952p1(c: Cast) -> None:
    """The whole printed trigger is in `_enemy_burning_save` now, and the
    marker it replaced was a general absence that was not there.

    `SavingThrow.ongoing` claimed the event cannot say what the throw was
    against, so the row answered the first save any enemy in range made --
    a daily spent on an immobilise, and the printed clause never honoured.
    The event does not carry the field and does not need to: `against` is
    `str(effect)`, the effect is still live when the event is announced,
    and `Effect.ongoing` answers. The predicate's docstring has the three
    reads and why each sits there rather than here.

    Nothing is re-checked in the body. A declared trigger that has already
    said yes has said yes about this event, and re-asking the distance here
    is how the old shape came to spend the daily before testing anything."""
    c.unsave()


@power(
    "i1960p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack made with this orb",
    on=Trigger(Hit, through_this("i1960p1"), "you hit with this orb", creature=True),
)
def i1960p1(c: Cast) -> None:
    """A live effect's duration is **not** fixed: `Effect` is a mutable
    dataclass and the clock is a field on it, which is how `p5052` holds a
    zone a turn longer. One due to end at the end of this turn is moved onto
    the end-of-next-turn clock, and `latch` is what carries it past the
    boundary it was about to die on -- without it the very next `TurnEnd`
    ends the thing this row just lengthened.

    Only effects this character laid and clocked on its own turn are
    offered, which is what "one of your powers" comes to."""
    mine = sorted(
        (
            eff
            for eff in c.world.effects.clocked_on(c.me)
            if eff.when in (When.EOT, When.EOYT) and eff.source == c.me
        ),
        key=lambda eff: eff.id,
    )
    held = c.choose(mine, "which of your powers lasts a turn longer")
    if held is None:
        return
    held.when = When.EONT
    held.clock = c.me
    held.latch = True
    c.note(f"{c.ref}: {held.label or held} lasts until the end of your next turn")


@power(
    "i1962p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with an arcane attack power using this orb",
    on=Trigger(
        Hit, through_this("i1962p1", Keyword.ARCANE),
        "you hit with an arcane power using this orb"),
)
def i1962p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.push(c.enhancement, on=foe)


@power(
    "i1964x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1964x1(c: Cast) -> None:
    """*"Add the enhancement bonus of this implement to your Will defense
    when dispel magic is used against one of your conjuration powers."*

    **Written, and the note below is wrong in its last step -- its own
    measurement refutes it.** What landed is at the end.

    **Re-pointed from `c.dispel_defence()`, which priced this as a
    facility nobody had started when the verb is already here and is
    missing one argument.** `blocked.py` draws exactly that line -- #677 --
    and reports `c.dispel(vs=)` as *one parameter* of work; the old symbol
    resolved on neither half, so the cheapest gap in this file was filed
    beside the dearest ones.

    The finding itself is unchanged and is now measured. `Cast.dispel` is
    `dispel(self, thing: int) -> bool`: it takes the entity, ends the holds
    that entity's label stamped, tears down the zone or despawns the
    conjuration, and returns whether there was anything there. No roll, no
    defence, no attacker. All 37 call sites in `content/` pass one entity
    and nothing else, and not one rolls -- `i3178p1` is the only row that
    dispels somebody *else's*, and it hangs off a hit it had already made.

    So there is no check for the Will bonus to be added to, and a
    `c.bonus(WILL, c.enhancement, when=...)` narrowed to a dispel would be
    a gate that can never be true, which this file's rules forbid outright.
    Written as always-on it would be a standing +1 to Will, which is a
    different item.

    **Counted, because I doubted this note and was wrong.** Parsed off the
    bodies rather than grepped, which is `#1093`'s lesson: **33** rows
    call `c.dispel` and **6** of them read `c.made_by` and dispel what
    somebody else made -- `i1097x1`, `i1299p1`, `i3178p1`, `p16036`,
    `p3056`, `p3782`. So a hostile dispel exists and this card's condition
    can occur; what none of the six does is **roll**, which is the whole
    of the gap and is exactly what `c.dispel(vs=)` names. `#1435` is the
    issue I filed against this note and closed as wrong.

    ## What landed, and the last claim above is false

    *"What none of the six does is **roll**"* -- two of them do, and they
    are the two that matter. **Dispel magic is `p2273`** (found by the
    printed body phrase *"the Will defense of the creator of the
    conjuration or the zone"*, since the name is stripped), its header
    carries `attack=Attack(INT, vs=WILL)`, and its body ends with `if not
    c.strike(on=owner): return`. `p3782` does the same with
    `c.strike(on=maker)`.

    So there **is** a check for the Will bonus to be added to, and the
    gate that *"can never be true"* is true whenever dispel magic is
    rolled. `c.dispel(vs=)` names nothing missing: a row that wants to
    roll strikes the creator and then dispels, which is what both of
    those do.

    The clause is therefore an ordinary gated defence bonus.
    `query.defence` takes the attack's `ctx` -- `defence(world, target,
    vs, ctx)` at both call sites in `resolve` -- so a `when=` on the
    defender's side is read with the attacker's context, which carries
    `"power"`.

    **Gated on `p2273` and nothing wider**, because the card names *dispel
    magic* rather than dispels in general: `p3782`, `p16036` and `p3056`
    print the same attack shape and this item does not mention them. The
    "one of **your** conjuration powers" half needs no test of its own --
    the attack is against the creator's Will, so a roll reaching this
    character's Will is already a roll against something it made.

    Read off the column with `c.enhancement`, never written down."""
    # **Untyped, and `kind="enhancement"` was measured wrong.** The card
    # says to add the implement's enhancement bonus *to Will*; it does not
    # say the result is an enhancement bonus, and the implement's own
    # enhancement already applies to attack and damage rather than to a
    # defence. Filed as `kind="enhancement"` it collided with the
    # character's existing +1 enhancement to Will -- same kind, so only
    # the better applies -- and the row laid a bonus worth nothing:
    # `Mods.total` read 1 before and 1 after.
    c.bonus(WILL, c.enhancement, on=c.me, until=When.ENCOUNTER,
            kind="untyped",
            when=lambda ctx: ctx.get("power") == "p2273")


@power(
    "i1964p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i1964p1(c: Cast) -> None:
    """The cost does not have to be paid off from outside -- the sustain can
    simply be performed from here. `Effects.sustaining` lists what this
    character is keeping going, which is the same reader
    `actions._sustaining` builds the menu from, and `Effects.sustain` is the
    payout half: it stamps the round the clock reads and runs the effect's
    `on_sustain`. So a free action doing that is the printed line, and the
    minor the effect asks for is never spent.

    Narrowed to the effects whose printed cost is a minor, which is what the
    card says."""
    minors = sorted(
        (
            eff
            for eff in c.world.effects.sustaining(c.me)
            if eff.sustain_cost is MINOR
        ),
        key=lambda eff: eff.id,
    )
    held = c.choose(minors, "which power is sustained for free")
    if held is None:
        return
    c.world.effects.sustain(held)
    c.note(f"{c.ref}: {held.label or held} is sustained without a minor action")


@power(
    "i1967x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i1967x1(c: Cast) -> None:
    """A skill-check bonus and nothing else."""


@power(
    "i1967p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy attack targets your AC or Fortitude",
    on=Trigger(
        AttackDeclared,
        both(targets_me, _vs_ac_or_fort),
        "an enemy attack targets your AC or Fortitude",
    ),
    keywords=[Keyword.AUGMENTABLE],
)
def i1967p1(c: Cast) -> None:
    """`AttackDeclared` is a `Decision` announced before the roll and the
    resolver reads the defence back off it, so redirecting the attack is
    an assignment rather than a new verb."""
    ev = c.trigger
    if ev is not None:
        ev.vs = WILL
    if c.augment_with(1):
        c.bonus(WILL, 4, on=c.me, until=When.EONT)


@power(
    "i1970x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1970x1(c: Cast) -> None:
    """Being armed after the rolls is exactly the case `adjust_initiative`
    was built for, and its own comment says so: `Encounter.started` is set
    *after* `_arm_traits`, so a trait bumping the count during the opening
    rolls re-splices the order rather than writing a number nothing reads --
    and the order is the only thing an initiative check is for. `lint.py`
    already names `c.initiative` as the replacement for the unread
    `"initiative"` modifier key.

    The printed type word has nowhere to go: moving a creature in the order
    is not a modifier, so two of these would both splice. One implement is
    the only case that arises."""
    c.initiative(c.enhancement, on=c.me, kind="item")


@power(
    "i1970p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.AUGMENTABLE],
)
def i1970p1(c: Cast) -> None:
    c.shift(c.int_mod)
    if c.augment_with(1):
        c.restore_use(c.ref)


@power(
    "i1973p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSYCHIC],
    trigger="you make an attack using this orb",
    on=Trigger(AttackDeclared, through_this("i1973p1"), "you make an attack with this orb"),
)
def i1973p1(c: Cast) -> None:
    c.deals(DamageType.PSYCHIC, until=When.EOT, on=c.me, implement=True)


@power(
    "i1973p2",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSYCHIC],
    trigger="you take psychic damage from an attack",
    on=Trigger(DamageApplied, _psychic_on_me, "you take psychic damage"),
)
def i1973p2(c: Cast) -> None:
    """Pays out to every enemy under one of my save-ends holds.

    **Narrowed now, and no verb was needed.** `c.suffering` answers "an
    effect of mine" and cannot be told to mean only the ones a save can
    end, so this row used to catch enemies under a shorter hold as well.
    But the duration is on the `Effect` itself -- `durations` derives its
    own `save_ends` flag as `when is When.SAVE_ENDS` -- so walking
    `world.effects.of` and reading `eff.when` answers the printed clause
    exactly, the same walk `i1341x1` makes over a creature's holds.

    `eff.source` is asked as well, because the card says *your* effects
    and a creature can be under two casters' holds at once."""
    me = c.me
    for who in c.enemies():
        if any(
            eff.source == me and eff.when is When.SAVE_ENDS
            for eff in c.world.effects.of(who)
        ):
            c.flat(5, dtype=DamageType.PSYCHIC, on=who)


@power(
    "i1982p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1982p1(c: Cast) -> None:
    """The reach of the power that landed is in the damage and attack
    contexts and on the ref itself, so "an arcane close blast" is a real
    gate rather than a guess."""

    def flatten(ev: Hit) -> None:
        if (_reach_of(ev.power) != "close_blast"
                or not through_this(c.ref, Keyword.ARCANE)(c.world, c.me, ev)):
            return
        c.prone(on=ev.target)

    c.watch(Hit, flatten, until=When.EOT, waits=True)


@power(
    "i1983p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
)
def i1983p1(c: Cast) -> None:
    """"Add 5 + the enhancement bonus of the orb" names a type in the
    *amount*, not in the bonus being granted, so this is untyped.
    Typing it after the phrase would be the one thing that must not be
    done: `equipment.armour` lays armour's AC bonus with exactly that
    kind, and the larger of two would win, swallowing the armour's."""
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 5 + c.enhancement, on=c.me, until=When.EONT)


def _arcanist_leg_by_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """This character used the class feature the orb deepens.

    The leg is written inline inside `cf:wizard-arcanist-f0` rather than as
    its own ref, so the feature's own ref is what `PowerUsed` carries.
    """
    return getattr(ev, "actor", None) == me and getattr(
        ev, "power", "") == "cf:wizard-arcanist-f0"


@power(
    "i1986p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you use cf:wizard-arcanist-f0 on a creature this orb hit",
    on=Trigger(PowerUsed, _arcanist_leg_by_me,
               "you use that class feature"),
)
def i1986p1(c: Cast) -> None:
    """Deepens a saving-throw penalty `cf:wizard-arcanist-f0` laid.

    The old note had the mechanics right and the conclusion wrong, as
    `i2633x1` did: the penalty and the effect it is gated on are both
    locals in the leg's closure, and the fix is for **the laying row to
    read a raise** rather than for this one to reach in. A second,
    separate penalty really would be gated on nothing and bite every save
    the creature made -- which is why the raise and not a second penalty.

    **The ordering is the whole of the difficulty, and it is why this is a
    declared trigger.** "Use this power when you use your class feature"
    means the raise has to be standing *before* the leg lays the penalty.
    `dsl.use` emits `PowerUsed` and then runs the body, so a handler on
    that event runs first and the raise is in place; laid afterwards it
    would be a modifier nothing reads, which `c.change_amount`'s own
    docstring names as the commonest bug in this pair.

    **"On a creature hit by an attack made through this implement" is
    written now, and `c.weapon_of` was never what it wanted.** Both
    halves of the reason the marker used to give are false, and the
    measurement is in `i2611p1`'s note and the file header. It said a
    wizard carries no implement in `Gear` at all: the chassis arms
    `w:orb`, and handing the character this item writes its ref onto that
    object as `Weapon.item`. And it said nothing can ask whether the blow
    came through: `c.my_weapon()` is the reader for *this* block's object,
    `c.struck_with(ev)` is the reader for the one an attack was made
    with, and comparing them is the whole question. `c.weapon_of` is the
    only one of the three that cannot help, because `Gear.main` skips
    implements deliberately -- which is where the old marker's `cf:`
    reading came from.

    **What held it was the ordering, and the fix was one file away.** The
    printed line is a *trigger* condition -- the feature used **on a
    creature** hit through this implement -- and `cf:wizard-arcanist-f0`
    chooses that creature with `c.choose` **inside its own body**, after
    the `PowerUsed` this row answers, so the victim is undecided when the
    trigger fires. Narrowing the raise was the answer, and it could not
    be written while the feature read it as
    `c.amount_for(IMPOSITION_RAISE, 0)` with no context:
    `query.granted_amount` calls a `when=` gate with `{}`, so any
    predicate about a creature was a gate that could never be true. That
    read site passes `{"target": who, "effect": against}` now, so the gate
    below is asked about the creature the leg designated. A **content**
    gap one file away, which is `i2627x1`'s shape exactly. #1512.

    `drivers.orb_raise_narrows` is the gate, on the throw rather than on
    the raise: five arms, the raise read as the printed +2 for the struck
    foe, the Wisdom penalty alone for a foe hit through the character's
    weapon instead, and the ordering asserted rather than taken from
    `dsl.py`'s comment."""
    me = c.me

    def through_my_implement(ctx: dict[str, Any]) -> bool:
        """Was that creature hit by an attack made through this orb?

        **Looked up in the log, because the card is in the past tense.**
        *"...on a creature hit by an attack made through this
        implement"* -- the hit has already happened when this free
        action is taken, so a watch armed at use time would miss every
        one of them. `Bus.log` is the record and this is read once per
        imposition, so the walk costs nothing worth saving.

        `c.struck_with(ev)` against `c.my_weapon()` is the comparison,
        which is what this row's note worked out: the first is the
        object an attack came through and the second is the object this
        block sits on. `c.weapon_of` is the one of the three that cannot
        help, because `Gear.main` skips implements deliberately.
        """
        victim = ctx.get("target")
        if victim is None:
            return False
        for ev in c.world.bus.log:
            if not isinstance(ev, Hit):
                continue
            if ev.target == victim and through_this(c.ref)(c.world, me, ev):
                return True
        return False

    c.change_amount(
        IMPOSITION_RAISE, 2, on=me, until=When.ENCOUNTER,
        when=through_my_implement,
    )


@power(
    "i1989p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a target with an attack with this implement",
    on=Trigger(Hit, through_this("i1989p1"), "you hit with this orb", creature=True),
)
def i1989p1(c: Cast) -> None:
    """`c.transfer` moves a live hold intact, ending it on the old
    subject and rebuilding it on the new one with its conditions, its
    burn and the saving throw it is still owed -- this line's verb
    exactly. The old marker said nothing hands back the effects standing
    on a creature; `world.effects.of` does, and this file already reaches
    the same object in `_as_row`.

    Narrowed to holds an enemy laid, because the printed line is about
    getting rid of something and a chooser offered the party's own buffs
    would hand one of them to the enemy. `c.transfer` refuses a hold
    carrying a relation or a subscription and says so in its own
    docstring, so those never reach the list."""
    foe = _struck(c)
    if foe is None:
        return
    live = [
        eff
        for who in (c.me, *c.within(5, side="ally"))
        for eff in c.world.effects.of(who)
        if not eff.ended
        and not eff.relations
        and not eff.subs
        and (eff.conditions or eff.ongoing)
        and not _my_side(c.world, c.me, eff.source)
    ]
    if not live:
        return
    by_label = {str(eff): eff for eff in live}
    pick = c.choose(sorted(by_label), f"{c.ref}: which effect moves")
    if pick is not None:
        c.transfer(by_label[pick], to=foe)


@power(
    "i2106x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i2106x1(c: Cast) -> None:
    """A skill-check bonus and nothing else."""


@power(
    "i2133x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2133x1(c: Cast) -> None:
    def spill(ev: Dropped) -> None:
        if ev.source != c.me:
            return
        for foe in c.within(1, side="enemy"):
            if foe != ev.actor:
                c.flat(2 + c.enhancement, on=foe)
                return

    c.watch(Dropped, spill, until=When.ENCOUNTER)


@power(
    "i2133p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=Melee(1),
    target=Target("enemy", 1, label="an enemy you already hit this turn",
                  hit_by_me_this_turn=True),
)
def i2133p1(c: Cast) -> None:
    """"An at-will attack" is taken as the basic, which is the one row
    every creature is certain to have. The target restriction is written
    now.

    "An enemy that you already hit with an attack during this turn" is a
    **target line**, so it narrows the pool rather than gating the power:
    a `requires=` would let the swing through and then let it land on
    anybody. `Target.hit_by_me_this_turn` reads
    `query.my_hits_this_turn`.

    "With an attack" and not a kind of attack, so no keyword or reach test
    -- unlike `m1097a3`, which says melee, and `p15928`, which says
    weapon. The card's breadth is the card's."""
    c.basic(on=c.target)


@power(
    "i2289x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2289x1(c: Cast) -> None:
    """The moment **is** announced. A pact boon pays out when an enemy under
    this character's curse drops, and that pair of facts is a `Dropped`
    guarded by `cursed_by_me` -- every boon row in `features/warlock.py` is
    declared on it, and `cf:warlock-f1s4` reads the same moment as a watch
    for its own regain. Watched rather than declared here because this row
    is a property and a row holds a trigger or standing work, not both.

    One choice for the whole slide rather than one per enemy: the card
    offers the clause once."""

    def boon(ev: Dropped) -> None:
        held = [foe for foe in c.enemies() if c.cursed(on=foe)]
        if not held or not c.may("slide each cursed enemy a square"):
            return
        for foe in held:
            c.slide(1, on=foe)

    c.watch(Dropped, boon, until=When.ENCOUNTER, on=c.me,
            waits=lambda ev: cursed_by_me(c.world, c.me, ev))


@power(
    "i2289p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2289p1(c: Cast) -> None:
    """`c.aura` marks out the squares but carries no teeth, so the bite is
    a watch on the turn ending. Paragon numbers are out of scope."""

    def sting(ev: TurnEnd) -> None:
        who = ev.actor
        if who != c.me and who in c.enemies() and c.adjacent(who):
            c.flat(5, dtype=DamageType.PSYCHIC, on=who)

    c.watch(TurnEnd, sting, until=When.ENCOUNTER)


@power(
    "i2291p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use p1333",
    on=Trigger(
        AttackDeclared, both(through_this("i2291p1"), _attacking_with("p1333")),
        "you use p1333 with this rod"),
)
def i2291p1(c: Cast) -> None:
    """The twin of `i2614p1`, with the same verb and the same reason for
    not using `PowerUsed`; only the ref took one more step to reach.

    This item has no second block to read it off. `i1823` does: its
    property and its power are one row between them, its power resolves
    to `p1333`, and the token its property prints for that row is the
    token this row's trigger prints. So the join is `i1823x1`'s, applied
    across two items rather than within one -- worth knowing, because if
    it is wrong this row is inert rather than wrong-headed, which is the
    same shape the marker left behind.

    `p1333` does roll an attack, so the nested window is the declaration
    rather than the damage: `resolve.attack` announces it from inside
    the target loop, which is where `c.add_target` needs to be standing.
    Paragon's third target is out of scope, and the printed line puts no
    distance between the targets -- only `p1333`'s own Ranged 10."""
    first = getattr(c.trigger, "target", None)
    if first is None:
        return
    for foe in c.within(10, side="enemy"):
        if foe != first and c.can_see(foe):
            c.add_target(foe)
            return


@power(
    "i2296x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2296x1(c: Cast) -> None:
    """"Instead of taking its normal benefit" is written now, and the row
    stopped being its own `Dropped` watcher to say it.

    **The old shape paid beside the boon, not in place of it**, because the
    only moment it had was the same `Dropped` the boon pays on -- so the
    trade was free where the card charges. `c.pre_empt` is the register-
    before-the-event half (#641) and each leg's payout offers itself as the
    clause `warlock.BOON`, so the substitution is registered here as a trait
    and the boon's own payout runs it. `f3444` (feats/general_u.py:644) is
    the worked twin and carries the same reshape for the same reason.

    **Registered against every ref in `BOONS`**, because the card's own
    words are "your pact boon" and name no pact -- the extractor resolved
    that phrase to a class-feature ref, which is why the brief reads as
    though one leg were named. A registration against a leg the character
    does not stand on never fires, which is `c.pre_empt`'s own instruction.

    **The creature that dropped comes off the bus log, not off `using`.**
    The two legs that offer `BOON` reach the clause by different routes --
    `cf:warlock-f1c10` through `c.instead_of` from a declared `Dropped`
    trigger, `cf:warlock-f1s4` through `c.instead_of_now` from inside a
    watcher of its own -- so the second has no `c.trigger` to read and
    `using.target` is the leg's own, which is the warlock. Both run inside
    the dispatch of the `Dropped`, so the newest one in the log *is* "the
    original target". `f1490` reads an `AttackRolled` the same way.

    `c.curse` only sets the state, so the curse's extra damage is armed
    here too, as `cf:warlock-f1c11` does -- **one** watch over the whole
    set under the shared `CURSE` label, because one per creature carries
    its own latch and would pay the printed once-a-turn damage several
    times in a turn.

    Nothing is asked in the body: `instead_of_now` puts the offer itself,
    and `instead_of` reads a menu entry already chosen. The `c.may` that
    stood here would have been a second question for one trade.

    **One residual of that shape, driven and left standing.** The offer is
    put before this clause runs, so a trade accepted when every enemy
    within 5 squares is already cursed forgoes the boon and gains nothing.
    `f3444` closes its version of this by only registering once there is
    something to regain; here the answer depends on the board at the moment
    the enemy drops, which registration cannot know. The question is asked
    first, so a player can see the board; the AI policy cannot, which is
    `instead_of_now`'s own recorded cost.

    **All six boon refs now, and the marker is gone.** The count went
    "two of the five", then "four of the five" with `cf:warlock-f1c12`
    named as the residual -- *"which pays nothing until
    `c.active_vestige()` lands"*. It pays: `cf:warlock-f1s6` offers the two
    primary remnants, `cf:warlock-f1c12` offers its payout as the `BOON`
    clause, and `f2035` is a sixth ref besides. Measured off the live
    store, every ref in `BOONS` is armed and none is missing.

    So the marker was never about this row's own text, which has not
    changed here: it named a gap in the row this one registers against.
    Same shape as `f3444`, and both fell to the same commit.

    Note the clause above about reading the dropped creature off the bus
    log is now true of **three** routes rather than two: `cf:warlock-f1`
    joins `cf:warlock-f1s4` in reaching this from inside a watcher, with no
    `c.trigger` to read. The log walk already covers it."""

    def transfer(using: Cast) -> None:
        fell = next(
            (e for e in reversed(c.world.bus.log) if isinstance(e, Dropped)),
            None,
        )
        if fell is None or not cursed_by_me(c.world, c.me, fell):
            return
        moved = [
            foe
            for foe in c.within(5, of=fell.actor, side="enemy")
            if not c.cursed(on=foe)
        ]
        if not moved:
            return
        for foe in moved:
            c.curse(on=foe)
        extra_damage(c, "1d6", applies=lambda who: who in moved, label=CURSE, per_turn=True)

    for boon in BOONS:
        c.pre_empt(boon, BOON, transfer, until=When.ENCOUNTER)


@power(
    "i2304p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with a divine attack power using this rod",
    on=Trigger(
        Hit, through_this("i2304p1", Keyword.DIVINE),
        "you hit with a divine power using this rod"),
)
def i2304p1(c: Cast) -> None:
    """"One extra use of `cf:paladin-f0` during this encounter" comes to
    the same thing `i1927p1` does and is written the same way: the
    allowance is the `CHANNEL_DIVINITY` group, and giving a use back is
    restoring the sibling that spent it.

    `c.first` because the header the importer gave this row carries a
    target and the effect is about the wielder, not about it."""
    if not c.first:
        return
    spent = c.expended(group=_CHANNEL)
    pick = c.choose(spent, f"{c.ref}: which expended row comes back") if spent else None
    if pick is not None:
        c.restore_use(pick)


@power(
    "i2315p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
)
def i2315p1(c: Cast) -> None:
    n = c.enhancement
    c.teleport(n)
    mate = c.whom(c.within(5, side="ally"), "which ally teleports", to="guard")
    if mate is not None:
        c.teleport(n, who=mate)
    foe = c.whom(c.within(5, side="enemy"), "which enemy teleports", to="mark")
    if foe is not None:
        c.teleport(n, who=foe)


@power(
    "i2332p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make a ranged attack using this implement",
    on=Trigger(
        AttackDeclared, both(through_this("i2332p1"), by_ranged),
        "you make a ranged attack with this rod"),
)
def i2332p1(c: Cast) -> None:
    """`c.no_provoke` vetoes the window whatever opened it, which for the
    length of one turn is the printed line."""
    c.no_provoke(on=c.me, until=When.EOT)


def _hit_one_unseeing_me(world: World, me: int, ev: Event) -> bool:
    """I hit an enemy that cannot see me.

    Asked inside the `Hit` emit, which is the only moment it can be asked:
    `resolve.attack` clears `Relation.HIDDEN_FROM` for the attacker
    immediately *after* that emit (resolve.py:553), so by the time the
    body's damage is rolled the answer is False for everybody.
    """
    foe = getattr(ev, "target", None)
    return (
        getattr(ev, "attacker", None) == me
        and foe is not None
        and foe in query.hidden_from(world, me)
    )


@power(
    "i2442x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    trigger="you hit an enemy from which you are hidden",
    on=Trigger(
        Hit, _hit_one_unseeing_me, "you hit an enemy that cannot see you", at_once=True,
        creature=True,
    ),
)
def i2442x1(c: Cast) -> None:
    """The latch landed, and finding it found that the standing form this
    replaces could never have paid at all.

    **The old shape was a modifier gated on `c.is_hidden(from_=target)`,
    and that gate is read when the damage is rolled** -- which is after
    `resolve.attack` has emitted the `Hit` and then cleared
    `Relation.HIDDEN_FROM` for the attacker (resolve.py:553, "attacking
    gives you away"). So the gate answered False on every blow the property
    was written for, and the row was inert rather than merely unlatched.
    The trigger is what puts the question back inside the window where it
    can be answered -- `#446`'s problem, solved here by asking early rather
    than by remembering.

    **A property with a printed trigger is a real shape, not a trait.**
    `triggers.WINDOW_OF` maps `ActionType.NONE` to `Window.AFTER`, so this
    body runs inside the `Hit` emit; `i1341x1` (items/waist.py:1550) is the
    same header. And `Hit` is announced before the damage is rolled, so a
    modifier laid here still reaches the roll it is meant to --
    `i1407p2` (items/hands.py:422) is that argument.

    "Only once per round" **per enemy**, which is why the latch is laid
    `on=foe` rather than on the wielder: `c.latch` stores
    `c.payment_window()` on that creature's own `Powers`, so one label
    across many enemies is one allowance each. A foe with no `Powers`
    component latches nothing and reads False, in which case the clause
    pays every hit -- no worse than the inert row it replaces.

    The target gate on the modifier is not redundant with `once=True`: a
    power hitting two enemies in one swing emits two `Hit`s, and without it
    the first payout could be spent on the second enemy's damage roll."""
    foe = c.trigger.target
    if foe is None or c.latched(c.ref, on=foe):
        return
    c.latch(c.ref, on=foe)
    c.bonus(
        "damage",
        4 + c.enhancement,
        dtype=DamageType.NECROTIC,
        on=c.me,
        until=When.EOT,
        once=True,
        when=lambda ctx: ctx.get("target") == foe,
    )


@power(
    "i2603x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2603x1(c: Cast) -> None:
    """Skill and ability checks, and the line says outright that it is not
    Strength-based attacks. What is underfoot is asked as each is rolled."""
    for what in ("skill:athletics", "ability:str"):
        c.bonus(what, 2, on=c.me, until=When.ENCOUNTER, kind="item",
                when=lambda _ctx: c.surface("earth", "stone"))


@power(
    "i2603p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="an attack with this implement hits",
    on=Trigger(Hit, through_this("i2603p1"), "you hit with this staff"),
)
def i2603p1(c: Cast) -> None:
    foe = _struck(c)
    if foe is not None:
        c.slowed(on=foe, until=When.EONT)


@power(
    "i2621p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(3),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a nearby enemy with a psychic attack using this staff",
    on=Trigger(
        Hit, both(through_this("i2621p1", Keyword.PSYCHIC), struck_within(3)),
        "you hit with a psychic power using this staff", creature=True),
    keywords=[Keyword.AUGMENTABLE],
)
def i2621p1(c: Cast) -> None:
    """The augment widens the radius rather than adding a second effect, so
    one loop covers both readings."""
    radius = 3 if c.augment_with(1) else 1
    for foe in c.within(radius, side="enemy"):
        c.grants_advantage(on=foe, until=When.SAVE_ENDS, to="me")


@power(
    "i2622p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2622p1(c: Cast) -> None:
    """`c.spend_surge` is the surge going with nothing gained for it, which
    is what "but regain no hit points" asks for."""
    c.spend_surge(on=c.me)
    c.temp_hp(2 * c.surge_value(), on=c.me)


@power(
    "i2623x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2623x1(c: Cast) -> None:
    c.bonus(
        "damage", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER, when=with_this(c)
    )


@power(
    "i2626x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2626x1(c: Cast) -> None:
    """The attack context carries the power's ref, so its keywords are
    readable. Paragon numbers are out of scope."""

    def gate(ctx: dict[str, Any]) -> bool:
        kw = _keywords_of(ctx.get("power"))
        return Keyword.ARCANE in kw and bool(kw & {Keyword.CHARM, Keyword.SLEEP})

    c.bonus("attack", 1, kind="item", on=c.me, until=When.ENCOUNTER, when=gate)


@power(
    "i2627x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    out_of_combat=True,
)
def i2627x1(c: Cast) -> None:
    """**`out_of_combat=True`, inherited from the power this multiplies
    rather than decided here.**

    This conjures more of `p1227` and folds their sustains into one minor
    action. `p1227` is itself `out_of_combat=True` -- its whole body is a
    `c.note`, because the hand's printed actions are object manipulation
    and nothing in this engine moves an object -- so more of them is more
    of nothing, and one sustain for several no-ops is a no-op. The row is
    complete and inert in a fight, which is what that flag says.

    **Not a scope decision of mine**: it is the call already made on
    `p1227`, and the two move together. The day object manipulation is
    modelled and that power gains a body, this flag comes off with it.
    Said here so the pairing is visible from this row and not only from
    the other file.

    The analysis that got it here is kept below, because both halves are
    measurements somebody would otherwise redo. The marker it argues for
    is gone: no symbol could carry "whether `p1227` has combat meaning",
    which is why the row sat refused in play with nothing able to resolve
    it.

    **The marker was left in place and it was the wrong shape. Both halves
    of the note that stood here were false**, so what is recorded now is
    where the hold actually is rather than a symbol to wait for.

    *"Folding their sustains into one minor action is not writable"* --
    **the engine already does it, and has since #819.**
    `durations._on_turn_end` carries a `paid` ledger for the sweep, keyed
    `(eff.source, eff.by or eff.label)`, and `_sustain_by_default` charges
    the budget once per key: *"one sustain action per power, not per thing
    it put on the board. The printed rule is one sustain for the power."*
    So several holds laid by one row are already kept for a single minor,
    and `c.on_sustain(group=)` asks for a facility that exists one layer
    down from the verb it names. It is a general absence, and this file's
    own traps list says that is the shape most often wrong.

    *"`c.use_power` runs the named row, so conjuring several hands is
    writable"* -- **there is nothing to conjure.** `p1227` is declared
    `out_of_combat=True` and its whole body is a `c.note`: it puts no
    conjuration on the board and lays no `When.SUSTAIN` hold, so running
    it N times emits N notes. A row written off that would multiply
    nothing and fold nothing, and would audit green on the note.

    So the real hold is a **content** decision one file away -- whether
    `p1227` has combat meaning at all -- and not an engine symbol. It is
    left marked rather than re-pointed because no symbol can say it:
    `p1227` is declared and finished, so `blocked._one` resolves it as
    **arrived** and `todo.py` would go red on a row nothing had written.
    Said here, where the next reader of this row looks, rather than parked
    in a symbol that cannot carry it."""


@power(
    "i2633x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2633x1(c: Cast) -> None:
    """Deepens one form of `cf:wizard-arcanist-f0`, and the answer was the
    other way round.

    The old note had the mechanics right and the conclusion wrong. It is
    true that `cf:wizard-arcanist-f0c2` reads the attacked defence off
    `AttackDeclared`, that the defence is a local in that body, and that a
    second bonus laid from here would have to cover all four and would be
    spent by whichever attack came next. The fix is not for this row to
    reach a stored modifier -- it is for **the laying row to read a
    raise**, which `c.change_amount` / `c.amount_for` has always been for.
    `f790` is the worked example in the same shape and says so in as many
    words.

    "An amount equal to the enhancement bonus of this staff" is
    `c.enhancement`, so the raise is that and not a printed constant.

    `until=When.ENCOUNTER` because a property is not spent: the staff is
    held for the fight and the leg is once per encounter anyway."""
    c.change_amount(
        STAFF_DEFENCE_RAISE, c.enhancement, on=c.me, until=When.ENCOUNTER,
    )


@power(
    "i2636p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you would use an area power",
    on=Trigger(PowerUsed, _my_area_power, "you use an area power"),
)
def i2636p1(c: Cast) -> None:
    """`PowerUsed` fires before the body runs, but targets are chosen
    before the body too, so `ev.targets` is the set of creatures in the
    area and is trustworthy here."""
    for who in getattr(c.trigger, "targets", ()):
        c.slowed(on=who, until=When.EONT)


@power(
    "i2642x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2642x1(c: Cast) -> None:
    """The old note was wrong: `durations` builds a context for the save
    and `holder.total("save", ctx)` is handed it, so the modifier is not
    contextless at all. It carries `conditions` -- the frozenset the
    effect holds -- alongside the `keywords` two other rows in this file
    already gate on, and "against being immobilized or slowed" is that
    set intersected."""
    c.bonus(
        "save", 2, kind="item", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: bool(
            ctx.get("conditions", frozenset())
            & {Condition.IMMOBILIZED, Condition.SLOWED}
        ),
    )


@power(
    "i2642p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.TELEPORTATION],
    trigger="you are immobilized by an attack",
    on=Trigger(
        ConditionApplied,
        both(targets_me, _immobilising),
        "you are immobilized",
    ),
)
def i2642p1(c: Cast) -> None:
    """`ConditionApplied` names its subject `target`, so `targets_me` is
    the predicate and `about_me` would be false forever."""
    c.cure(Condition.IMMOBILIZED, on=c.me)
    c.teleport(5)


@power(
    "i2645x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2645x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.resist(5, DamageType.PSYCHIC, on=c.me, until=When.ENCOUNTER)


@power(
    "i2645p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy targets you with an attack against Will",
    on=Trigger(
        AttackDeclared, both(targets_me, _vs_will), "an enemy attacks your Will"
    ),
    keywords=[Keyword.AUGMENTABLE],
)
def i2645p1(c: Cast) -> None:
    n = c.enhancement
    if c.augment_with(1):
        for d in (AC, FORT, REF, WILL):
            c.bonus(d, n, on=c.me, until=When.SONT)
    else:
        c.bonus(WILL, n, on=c.me, until=When.SONT)


@power(
    "i2655p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i2655p1(c: Cast) -> None:
    c.widen_areas(1, on=c.me, until=When.EOT)


@power(
    "i2713x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2713x1(c: Cast) -> None:
    def bind(ev: Hit) -> None:
        if _crit_by_me(c, ev):
            c.condition(Condition.RESTRAINED, until=When.EONT, on=ev.target)

    c.watch(Hit, bind, until=When.ENCOUNTER)


@power(
    "i2713p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2713p1(c: Cast) -> None:
    """"For your enemies" is the zone plus `c.ignores_difficult_in`, which
    hands your own side a way through the ground you just broke."""
    zone = c.zone(spread({c.here}, 5), difficult=True, until=When.EONT)
    c.ignores_difficult_in(zone, side="team")


@power(
    "i2759p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with a divine attack power using this holy symbol",
    on=Trigger(
        Hit, through_this("i2759p1", Keyword.DIVINE),
        "you hit with a divine power using this holy symbol"),
)
def i2759p1(c: Cast) -> None:
    """The basic attack is aimed at whoever the row is pointed at, not at
    the creature that triggered it -- the printed line does not say they
    are the same. Paragon numbers are out of scope."""
    foe = c.target
    if foe is None or not (c.basic(on=foe) and c.landed):
        return
    if c.marked(on=foe):
        c.flat(c.roll("1d10"), on=foe, hit=c.swing)


@power(
    "i2762p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with an attack using this holy symbol",
    on=Trigger(Hit, through_this("i2762p1"), "you hit with this holy symbol"),
)
def i2762p1(c: Cast) -> None:
    """Holds the mark the paladin already laid, instead of laying one.

    `c.mark(keeps=True)` adopts the standing mark rather than applying a
    second: `p805` arms its lapse in a closure over the effect it laid, so
    a fresh mark would leave that watcher holding a superseded effect and
    able to end the relation the new one established. One effect, one
    watcher, one relation.

    **Written once #859 landed, and it could not have been written before.**
    The two paragraphs below are kept because they were right when written
    and are the reason this row waited:

    > the hold is on the other side of the sentence: "even if it would
    > normally end" has nothing to prevent, because `p805` lays its mark
    > `until=When.ENCOUNTER` and nothing ends it early

    > The other half is a reading of `p805`'s card and a change to the
    > paladin's core feature, which is not this row's to make.

    Both are now false, and #859 is what falsified them: `p805` prints a
    second way for the mark to end -- end of your turn, if you neither
    attacked the target nor stand beside it -- and armed nothing for it, so
    a paladin's mark did hold for the encounter whatever the paladin did.
    It now arms `lapses=True, or_adjacent=True`. So this card's exception
    has something real to suppress, which is exactly what it prints.

    Recorded this way round because the row was *approximately right by
    omission* for its whole life -- no lapse existed, so nothing had to be
    suppressed -- and that is the most dangerous shape a correct-looking
    row can have. #834.

    What follows is the earlier history, still true.

    Re-aimed three times.

    The feature is `p805` and arrives as a ref, so the naming gap closed;
    lengthening a live effect is not the hold either -- `Effect` is a
    mutable dataclass and `i1960p1` writes the clock on one. The hold is on
    the other side of the sentence: "even if it would normally end" has
    nothing to prevent, because `p805` lays its mark `until=When.ENCOUNTER`
    and nothing ends it early. Moving that mark onto an end-of-next-turn
    clock would *shorten* it.

    **`c.mark(lapses=)` exists now and is not this row's answer.** #773
    built the lapse for `p16374`; `p805` does not use it, deliberately,
    because its own note reads the card as *"the mark lasts until the power
    is used again"*. So this clause needs two things and the marker names
    the nearer one: a way to **suppress** a lapse for a while, which is
    `c.mark(keeps=)` and does not exist.

    **It briefly carried `todo=("p805",)` and `todo.py` was right to go
    red.** `p805` is a declared row, so a marker naming it reported this
    row ready the moment it was written -- which is the trap
    `content/CLAUDE.md` describes for `todo=`: it means "nothing works
    yet", so `todo.py` calls the row finishable as soon as the thing it
    names exists. A marker must name something that does **not**.

    The other half is a reading of `p805`'s card and a change to the
    paladin's core feature, which is not this row's to make. Even with that
    settled, the clause still wants the suppression above."""
    foe = c.target
    if foe is None:
        return
    c.mark(on=foe, until=When.ENCOUNTER, keeps=True)


@power(
    "i2771x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2771x1(c: Cast) -> None:
    """The ranged half is written; the area half is the one clause in the
    tree that wants `Range.within` lengthened.

    **The note saying `dsl._stretched` was not the route was stale.** It
    described an engine where the modifier reached `area_of`, which decides
    what may be *aimed* at, and not `_within_reach`, which `actions.perform`
    re-asks before spending the action -- so the longer range was offered
    and then refused. #533 moved the stretch into `dsl._reach_of`, which
    every one of those readers calls.

    166 divine rows print a ranged line and the gate is the keyword, not the
    class: a prayer is a prayer whoever throws it. `c.enhancement` reads the
    plus of the item this row belongs to rather than whatever magic is in
    hand, which matters for a character carrying two.

    **The 32 divine rows printing an area burst are written now, on
    `"within"`.** The card lengthens the `within` an area line may be placed
    at; `"blast_size"` is the burst's own radius -- a different number, and
    laying the plus there would widen the blast instead of moving it. f1995
    is the other row printing this clause. #737 was the ranged half, #738
    this one.

    **The card's own example is a burst and its rule says "area", so both
    area kinds take it.** A wall is the other one, and p2860 is the divine
    wall that shows it. The example also settles that the plus goes on the
    placement distance rather than the radius: it moves a `burst 5 within
    10` to `burst 5 within 13` and leaves the 5 alone."""
    me = c.me
    plus = c.enhancement

    def a_ranged_prayer(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        return (
            ctx.get("range_kind") == "ranged"
            and p is not None
            and Keyword.DIVINE in p.keywords
        )

    def an_area_prayer(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        return (
            ctx.get("range_kind") in ("area_burst", "wall")
            and p is not None
            and Keyword.DIVINE in p.keywords
        )

    c.bonus("range", plus, on=me, until=When.ENCOUNTER, when=cast_with(c, also=a_ranged_prayer))
    c.bonus("within", plus, on=me, until=When.ENCOUNTER, when=cast_with(c, also=an_area_prayer))


@power(
    "i2779p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack made with this holy symbol",
    on=Trigger(Hit, through_this("i2779p1"), "you hit with this holy symbol", creature=True),
)
def i2779p1(c: Cast) -> None:
    c.save(on=_pick(c, 5), bonus=5)


@power(
    "i2808p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=INTERRUPT,
    reach=Ranged(5),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="an enemy attacks a nearby ally with an energy power",
    on=Trigger(
        AttackDeclared,
        _elemental_on_ally,
        "an enemy attacks an ally with an energy power",
    ),
)
def i2808p1(c: Cast) -> None:
    """"Against that keyword" is read off the declared attack's own row,
    which is where the keyword lives. Paragon numbers are out of scope."""
    ev = c.trigger
    mate = getattr(ev, "target", None)
    if mate is None or c.distance(mate) > 5:
        return
    for word in _keywords_of(getattr(ev, "power", "")):
        if word in _ELEMENTS:
            c.resist(5, _ELEMENTS[word], on=mate, until=When.ENCOUNTER)
            return


@power(
    "i2876x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2876x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.IMPLEMENT, Keyword.THUNDER)),
    )


@power(
    "i2876p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.THUNDER],
)
def i2876p1(c: Cast) -> None:
    _as_row(c, "p1169")


@power(
    "i2897x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2897x1(c: Cast) -> None:
    """The bonus is laid as each summon arrives rather than on the ones
    already standing, because a trait is armed before any of them exist."""

    def quicken(ev: Summoned) -> None:
        if ev.actor == c.me:
            c.bonus("speed", 1, kind="item", on=ev.summon, until=When.ENCOUNTER)

    c.watch(Summoned, quicken, until=When.ENCOUNTER)


@power(
    "i2897p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use a summoning power",
    on=Trigger(PowerUsed, _my_summoning, "you use a summoning power"),
)
def i2897p1(c: Cast) -> None:
    """The extra move action is handed out at the start of each of your
    turns; "that you can use only to command the creature" cannot be said,
    so it is an unrestricted move action.

    **"While the summoned creature exists" is now asked, and it was not.**
    The watch ran to the end of the encounter with no test at all, so a
    wizard whose hand was cut down on the round it arrived went on drawing
    a free move action every turn of the fight -- the daily paid in full
    for a creature that no longer existed. Measured before the fix: one
    `ActionGranted` on a board with no summon on it whatsoever.
    `_a_summon_stands` is the test, and its note says why the component and
    not `Companion.kind`.

    `dsl.use` emits `PowerUsed` and then runs the body, so this free action
    resolves **before** the summoning power has put anything on the board.
    That is why the test sits in the handler rather than beside the arming:
    asked once here it would be False every time.

    **The restriction is written now, and `#1569` had its price wrong.**
    `c.extra_action(cost, on=, what=)` takes the purpose, and `Budget`
    carries `earmarked` -- grants held by `"<purpose>:<cost>"` rather than
    in the flat counters, which really did have no record of what bought
    them.
    Checked rather than assumed: `c.grant_action(what, cost)` does take a
    `what`, and is the opposite sentence -- it reprices an *ordinary* thing
    ("allies can stand up as a minor action") and grants no extra action at
    all. Its one word that would fit is `command`, and `actions._commands`
    is the only reader of that word and deliberately skips a creature whose
    ref carries a `summon=` block, whose doors are `Cast.command` and
    `_instinctives`. `Condition.SHAPED` was the earlier near miss and is
    not it either: that bars **every** standard action and is a shape the
    creature is in, where this clause bars nothing and only narrows what
    one granted action may be spent on.

    **And the ENFORCEMENT door is `Encounter.spend`, which is worth
    writing down because the marker names the grant.** Three rows tonight
    turned out to be one chokepoint away from writable -- `i3318p1`,
    `i3142x1`, `f370` -- so the question asked of this one was the same:
    where does the restriction have to be read? `Encounter.spend(eid,
    what)` is the single place an action is taken, and it emits
    `ActionSpent`. What it does **not** carry is a *purpose*: it knows
    the action's type and not what the action is being spent on, so a
    budget holding one restricted action cannot tell a command from
    anything else asking for a move.

    The shape is a purpose on `spend` plus a tagged entry on `Budget`, and
    **there turned out to be nothing to thread.** `actions.perform` spends
    every action a menu offers at one generic site, so
    `purpose=action.kind` is a single line and gives every kind a purpose;
    the 22 direct `Encounter.spend` callers are rows paying for their own
    clauses and keep the empty default, which is correct -- an
    unrestricted spend must not be able to take a restricted grant.

    `can_spend` takes the purpose too, because otherwise the command is
    never *offered* when the ordinary budget is empty, and that is exactly
    the case this card exists to create. The two command offers in
    `actions._commands` ask with `purpose="command"`; the other 59
    `can_spend` sites pass nothing and cannot see an earmarked action.

    **Spent last, deliberately.** A character with a move still in hand
    spends that one on a command and keeps the narrower grant, which is
    the holder's interest -- checking the earmark first would burn the
    restricted resource while an ordinary one sat unused.

    `m5641a8` wants the same mechanism from the other side
    (`c.extra_action(must_attack=)`), so the facility is two rows' worth
    and its marker can be re-pointed at the word rather than the field.
    #1569."""

    def each_round(ev: TurnStart) -> None:
        if ev.actor == c.me and _a_summon_stands(c):
            # `what="command"` is the printed restriction, and the word is
            # an **action kind** rather than a label: `actions.perform`
            # spends every menu action with `purpose=action.kind`, and a
            # summon's commands are offered as `kind="command"`.
            c.extra_action(MOVE, on=c.me, what="command")

    c.watch(TurnStart, each_round, until=When.ENCOUNTER)


@power(
    "i2899x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2899x1(c: Cast) -> None:
    """Narrowed twice. **The reading that stood here paid out four times
    over, and both faults were in the same two lines.**

    *"A cold power through this tome is not in the movement event"* -- true
    about the event, and the keyword does not have to be in it. The slow is
    a live hold on the creature at the moment it moves, and `Effect.by` is
    the ref of the row that laid it: exactly how `i2900x1` reads "a wizard
    fire power", through the `_laid_by` reader the two tomes share, and the
    label format `c.dispel` already depends on. So `who in c.suffering()`
    -- *anybody* carrying *any* hold of mine -- was never the nearest
    readable thing. Measured on one board: the old body paid for a slow
    laid by `p1166` (wizard, fire) and by `p7639` (cold, not a wizard) as
    readily as for `p1167`, so three of its four payouts were ones the card
    does not print.

    **And `Moved` is one square, not one move.** `movement.step` emits it
    inside the walk loop -- "One step, with both ends of it" is its own
    docstring -- so "takes damage if it moves while slowed" was charged per
    square entered. `MoveEnd` is the per-move event, and it buys the other
    half of the sentence for nothing: `push`, `pull` and `slide` never emit
    one, so forced movement is excluded by construction rather than by a
    `kind_` list. A slowed creature cannot go far, but 2 squares was twice
    the printed damage and a teleport-and-walk turn was three times it.

    `c.is_` is asked as well as the hold, and is not the same question: a
    **suspended** condition is off `Conditions` while its effect still
    stands and still lists it, and "while slowed" is about the creature
    rather than about the paperwork.

    **Narrower than print in one named way, deliberately.** The card says
    the power's *target* is slowed, not that the power slowed it, so a cold
    power landing on a creature an ally had already slowed pays nothing
    here. Which creatures a use targeted is not recorded past the attack,
    and the only alternative is the old reading, which errs the other way.
    Weaker than the card rather than stronger, which is the direction this
    tree asks for.

    "Through this tome" is unaskable and is not gated -- this file's first
    premise, not a shortcut taken here.

    The old note said `c.borrow_row` is not that store -- it samples the
    set at the moment of use and records nothing -- and that was right:
    this clause is the pick surviving acquisition.

    **The two daily powers the tome contains are written now.**
    *"Choose these powers when you acquire the tome; they cannot be
    changed later"* is a build-time pick, which is what
    `chargen.BUILD_OPTIONS` records -- `option:<ref>:<power>`, two of
    them, read back with `c.chosen_options` and handed over with
    `c.grant_row`. That is `f2441`'s shape exactly.

    The pool is a **function** in that table rather than a literal:
    *"wizard daily cold powers ... of a level equal to or lower than
    that of the tome"* is a set only the registry can answer, and
    `chargen` cannot read content at module level. `_dailies_of`.

    **The cold pool holds ONE power at this tome's level and the card
    says two.** Wizard dailies land at levels 1, 5 and 9, the tome's
    base level is 3, and the import holds a single cold daily among the
    level-1 ones -- so `deal_build_options` caps the draw and the tome
    contains one. Weaker than print rather than stronger, which is the
    direction this tree asks for, and it is the import's shortfall
    rather than this row's."""

    def bleed(ev: MoveEnd) -> None:
        who = ev.actor
        if not c.is_(Condition.SLOWED, on=who):
            return
        for eff in c.world.effects.of(who):
            if eff.ended or eff.source != c.me:
                continue
            if Condition.SLOWED not in eff.conditions:
                continue
            row = _laid_by(eff)
            if (row is None or row.cls != "wizard"
                    or not c.through_implement("i2899", ref=row.ref)):
                continue
            if Keyword.COLD not in _keywords_of(row.ref):
                continue
            c.flat(c.con_mod, on=who)
            return

    c.watch(MoveEnd, bleed, until=When.ENCOUNTER)
    for got in c.chosen_options(c.ref):
        c.grant_row(got, on=c.me, until=When.ENCOUNTER)


@power(
    "i2899p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.COLD, Keyword.IMPLEMENT],
)
def i2899p1(c: Cast) -> None:
    """Written. `c.borrow_row` is the verb for "the card names a set and
    asks the character to take one of it", which is what a tome's two
    chosen powers are: it reads the set off the registry by class, level and
    usage -- the place that membership is written down -- and `uses=1` is
    the printed "during this encounter". The ladder is walked from the
    tome's own rung down, because the card says "equal to or lower than that
    of the tome".

    **The price is charged now, and `i744p1` had it all along.** This card
    is printed seven times; the level-5 one has paid it since it was
    written. The enumeration the old marker said did not exist is
    `c.unspent` -- the refs `c.expend_row` would accept, narrowed by
    class, a level floor and the attack line.

    **`_tome_trade` is the loan and the price as one walk**, which is not
    tidiness: the price's floor is the level of the card actually taken,
    the candidates have to be read before `c.borrow_row` grants anything,
    and a rung with nothing to lend must cost nothing. Three different
    faults, one of them live in the tree, and all three come from having
    the two halves as two statements. Its full note is on the helper.

    The borrowable set may still be empty in the tree -- that is a content
    gap in the powers, not in this row, and it fills itself the day such a
    power is written."""
    from combat_engine.content.items.implement_b import _tome_trade

    _tome_trade(c, 3, Keyword.COLD)


@power(
    "i2987x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2987x1(c: Cast) -> None:
    """The curse's dice are reachable: `features/strikers.extra_damage`
    asks `c.dice_for` for them under the label `cf:warlock-f4` rather than
    closing over the string, precisely so that a feat or an item can change
    it -- so `c.change_dice` against that label is the whole sentence.

    Heroic tier rolls one die; the paragon step is out of scope."""
    c.change_dice("cf:warlock-f4", "1d8", on=c.me, until=When.ENCOUNTER, when=cast_with(c))


@power(
    "i3019x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3019x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.COLD, Keyword.IMPLEMENT)),
    )


@power(
    "i3019p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.COLD, Keyword.IMPLEMENT],
)
def i3019p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1167")


@power(
    "i3025x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3025x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.IMPLEMENT, Keyword.PSYCHIC)),
    )


@power(
    "i3025p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.CHARM, Keyword.IMPLEMENT, Keyword.PSYCHIC],
)
def i3025p1(c: Cast) -> None:
    _as_row(c, "p1456")


@power(
    "i3026x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3026x1(c: Cast) -> None:
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.IMPLEMENT, Keyword.RADIANT)),
    )


@power(
    "i3026p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FEAR, Keyword.IMPLEMENT, Keyword.RADIANT],
)
def i3026p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1457")


@power(
    "i3027p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.NECROTIC],
)
def i3027p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p416")


@power(
    "i3030x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3030x1(c: Cast) -> None:
    """Paragon numbers are out of scope."""
    c.bonus(
        "damage",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _with_keywords(Keyword.FORCE, Keyword.IMPLEMENT)),
    )


@power(
    "i3030p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.FORCE, Keyword.IMPLEMENT],
)
def i3030p1(c: Cast) -> None:
    """"As the <class>'s <name> power" with the ref given: the item's
    row hands the swing straight to the named row rather than restating
    it."""
    _as_row(c, "p1164")


@power(
    "i3032p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.IMPLEMENT],
)
def i3032p1(c: Cast) -> None:
    _as_row(c, "p1459")
