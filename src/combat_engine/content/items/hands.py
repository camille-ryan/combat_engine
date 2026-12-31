"""Hands-slot magic items, heroic tier: their Properties and their Powers.

Nothing here declares an item. The level, the price and the slot are
columns in `game.db`; no hands item carries an enhancement bonus, so every
number below is the heroic one the card prints and a `Level 16:` line is
paragon and out of scope.

Five judgements run through the file, and the count said four while five
were listed -- the same drift the bullets themselves keep catching.

* **The damage context is not as thin as this file used to say.** It
  carries `target`, `power`, `opportunity`, `charge`, `dtype`, `dtypes`,
  `crit`, `advantage`, `ranged`, `granted_by` and `granted_via`. It has no
  attacker -- the caster is `c.me`, which is who the modifier hangs on --
  and no reach of its own, so "melee attacks deal 2 extra" is still asked
  of `get(ctx["power"]).reach.kind`. "Against an enemy granting combat
  advantage to you" **is** askable, on `ctx["advantage"]`, with the
  engine's own caveat that a one-shot grant is already spent by the time
  damage is rolled.
* **Five items in this slot print the same elemental daily**: use it when
  you make an attack of some shape, that attack changes damage type and
  gains a rider, and every attack of that shape deals 1 extra for the rest
  of the fight. They share `_infusion` and `_on_next_hit`, and each reads
  `c.milestone()` for the second printed number.

  **This said they *drop* it, because "nothing counts a day's
  milestones".** That premise was falsified by `#666`: `api/day.py:215`
  sets `world.milestones` before `encounter.start()` arms anything, on
  Camille's ruling of every two completed encounters, and `c.milestone()`
  reads it. `_infusion` has read it since -- `c.milestone() >= 1` picks
  between the two printed extras for all five rows -- so the bullet
  described a gap that had been closed underneath it. Found while
  measuring `#978`, which is a different issue about the same reader.
* **A skill modifier is real** and its context is `{actor, skill}` only,
  so "+2 to Athletics checks" is exact and "+2 to Athletics checks **to
  climb**" is the same flat modifier plus
  `narrative=("skill:athletics",)`. Not a `dropped=`: nothing on a board
  climbs, so the narrowing is not a gap waiting on a verb.
* **Stowing, drawing and applying a consumable are not modelled.** Four
  rows here turn on one -- `i465p1`, `i476x1`, `i2061p2` and the two
  Properties beside them -- and the reason is narrower than this bullet
  used to say. It said an alchemical item and a dose of poison "have no
  engine object". They have refs: 75 alchemical items declared in
  `items/alchemical.py`, 19 poisons imported into `game.db`. What no
  character has is one **in hand** -- `chargen.loadout` deals no
  expendables at all -- so the markers name the carrying and the spending
  (`c.consume_item()`, `c.stored_dose()`) rather than the thing.
* **A race is asked for by one of its trait refs.** Nothing carries a
  creature's race, but a racial trait is an ordinary row in `Powers.known`
  and `c.feat(ref, on=)` reads that, so "your r3 allies" is exact where
  `c.is_kind` would have answered for every fey creature on the board.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.items.alchemical import ALCHEMICAL, of_category
from combat_engine.content.powers.barbarian.rage import in_rage
from combat_engine.content.powers.druid.forms import in_beast_form
from combat_engine.content.terrain import put as _put_object
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    DEX,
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
    STR,
    WILL,
    Ability,
    ActionType,
    Attack,
    AttackRolled,
    Bloodied,
    Cast,
    Condition,
    DamageApplied,
    DamageRolled,
    DamageType,
    Dropped,
    Forced,
    Hit,
    Keyword,
    Melee,
    Miss,
    PowerResolved,
    PowerUsed,
    Ranged,
    Relation,
    SecondWind,
    Size,
    SkillCheck,
    SurgeSpent,
    TempHP,
    TotalDefence,
    Trigger,
    When,
    Window,
    World,
    ZoneEntered,
    about_me,
    both,
    by_me,
    by_melee,
    by_melee_only,
    by_ranged,
    cursed_by_me,
    get,
    granted_via,
    power,
    query,
    targets_me,
)
from combat_engine.engine.components import Ident as _Ident
from combat_engine.engine.components import Powers as _Powers
from combat_engine.engine.components import Scenery as _Scenery
from combat_engine.engine.grid import neighbours as _neighbours
from combat_engine.engine.query import (
    deals_damage,
    saving_from_row,
    struck_with,
    types_in,
)
from combat_engine.engine.query import scenery as _scenery
from combat_engine.engine.query import squares as _squares_of

ITEM = "item"

#: `cf:barbarian-f3` hands its free swing over with `c.basic`, which files
#: the feature's own ref under `granted_via` -- on the `Hit` and in the
#: damage context alike. That is what "attacks from your X class feature"
#: is a set of.
RAMPAGE = "cf:barbarian-f3"

#: One of r3's racial traits, which only an r3 character carries.
R3 = "rt:r3-t5"

#: The curse `cf:warlock-f4` lays, and the `detail` its extra damage is dealt
#: under -- `features.strikers.extra_damage` passes the label straight through
#: to `c.damage`, so it arrives on `DamageRolled` as the thing to recognise.
CURSE = "cf:warlock-f4"


# -- shared reading of the board --------------------------------------------


def _skills(c: Cast, value: int, *names: str, kind: str = "item") -> None:
    """Lay one item bonus per named skill. There is no key for a set."""
    for name in names:
        c.bonus(f"skill:{name}", value, on=c.me, until=When.ENCOUNTER, kind=kind)


def _keyword_gate(*words: Keyword) -> Callable[[dict[str, Any]], bool]:
    """Gate on the keywords of the power in the context."""

    def gate(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and any(w in row.keywords for w in words)

    return gate


def _reach_gate(*kinds: str) -> Callable[[dict[str, Any]], bool]:
    """"Melee attacks": the damage context has no reach, so the row's has
    to be read back off the power the context names."""

    def gate(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and row.reach is not None and any(
            row.reach.kind.startswith(k) for k in kinds
        )

    return gate


def _defence_gate(defence: Any) -> Callable[[dict[str, Any]], bool]:
    """"An attack power that targets Will" -- which defence a row goes
    after is on the row, not in either context."""

    def gate(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return (
            row is not None
            and row.attack is not None
            and row.attack.vs is defence
        )

    return gate


def _dtype_gate(*types: DamageType) -> Callable[[dict[str, Any]], bool]:
    def gate(ctx: dict[str, Any]) -> bool:
        return any(d in types for d in types_in(ctx))

    return gate


def _is_thrown(weapon: Any) -> bool:
    """A thrown weapon, by the property the table prints.

    The word comes in two grades -- "light thrown" and "heavy thrown" --
    and no card in this slot distinguishes them.
    """
    return weapon is not None and any("thrown" in p for p in weapon.properties)


def _throwing(c: Cast) -> bool:
    """Is a ranged attack by this creature a *thrown* one?

    The same rule `Cast.weapon_of` uses, said with what a body can reach:
    a real ranged weapon is what a ranged power fires if one is in hand,
    and otherwise the thing being thrown is the thing being held. A bow
    answers False, a held dagger answers True.
    """
    held = c.held(on=c.me)
    fired = next((w for w in held if w.ranged), None)
    if fired is not None:
        return _is_thrown(fired)
    return any(_is_thrown(w) for w in held)


def _has_keyword(ref: str, *words: Keyword) -> bool:
    row = get(ref)
    return row is not None and any(w in row.keywords for w in words)


def _foe(c: Cast) -> int | None:
    """The other creature in whatever event this row is answering.

    **`target` is in the list and used not to be**, which made every row
    here that answers "when *you* hit" silently wrong: on a `Hit` of mine
    the attacker is me and is skipped, and with nothing left to read the
    fallback was `c.target` -- None on the `NO_TARGET` rows and the
    caster itself on the `SELF` one, so a row printing "make a basic
    attack against it" swung at its own bearer. Attacker first, so a row
    answering a blow aimed *at* the bearer still names the striker.
    """
    ev = c.trigger
    for name in ("attacker", "source", "actor", "target"):
        who = getattr(ev, name, None)
        if who is not None and who != c.me:
            return who
    return c.target


def _bloodied_by_a_foe(world: World, me: int, ev: Any) -> bool:
    """An enemy bloodied me **with a melee attack**.

    Both cards reading this print the melee narrowing, and `Bloodied` now
    carries the row that struck -- so `by_melee_only` can answer it.
    **Not `by_melee`**: that counts a close burst as melee and these cards
    do not, so a blast would pay them out.
    """
    who = getattr(ev, "source", None)
    return (
        getattr(ev, "actor", None) == me
        and who is not None
        and query.team(world, who) is not query.team(world, me)
        and by_melee_only(world, me, ev)
    )


def _steadied_somebody(world: World, me: int, ev: Any) -> bool:
    """Did this creature just succeed on a Heal check to steady somebody?

    **Every Heal check this engine rolls is that one**, measured: the two
    callers are `actions`' standard action and `story/run.py`'s after-fight
    pass, both against the same printed DC. So the skill and the verdict
    are nearly the whole question -- and `dc > 0` is the narrowing that
    keeps it honest the day a second sort of Heal check lands, since
    `skills.check` treats a DC of nought as "a check with no number to
    beat" that always succeeds.

    `success` is readable here only because a `FREE` action's trigger is
    asked in `Window.AFTER`; see the row's own docstring.
    """
    return (
        getattr(ev, "actor", None) == me
        and getattr(ev, "skill", "") == "heal"
        and getattr(ev, "dc", 0) > 0
        and bool(getattr(ev, "success", False))
    )


def _grabbing(world: World, eid: int) -> list[int]:
    """What this creature is holding in a grab, for a `requires=` gate --
    which is handed `(world, eid)` and has no `Cast` to ask."""
    return world.relations.targets(Relation.GRABBED_BY, eid)


def _on_next_hit(c: Cast, fn: Callable[[Any], None]) -> None:
    """Answer the next blow this creature lands.

    `PowerUsed` fires *before* the body, so a row triggered on "when you
    make an attack" cannot know who it hit. The rider waits for the `Hit`
    instead, which is the same turn and the right creature."""

    def seen(ev: Hit) -> None:
        if ev.attacker == c.me:
            fn(ev)

    c.watch(Hit, seen, until=When.EOT, on=c.me, once=True)


#: What the standing extra is worth before and after a milestone. All five
#: cards print the same pair -- "an extra 1", and "if you've reached at least
#: one milestone today, instead ... an extra 2". Read from the compendium for
#: each of i825, i843, i1362, i1560 and i2691 rather than assumed from one.
INFUSION_EXTRA = 1
INFUSION_EXTRA_AFTER_MILESTONE = 2


def _infusion(c: Cast, dtype: DamageType,
              gate: Callable[[dict[str, Any]], bool],
              *, until: When = When.ENCOUNTER) -> None:
    """The half these five dailies share: the weapon deals the new type
    from now until the attack is over, and every later attack of the same
    shape deals 1 extra -- **or 2, after a milestone**.

    The milestone branch is **binary** on all five, not a count: "if you've
    reached at least one milestone today ... instead deal an extra 2". So
    `c.milestone() >= 1`, never the number itself. `cf:artificer-f0` is the
    one row in the family that wants the count, which is why `c.milestone()`
    returns one and this asks a question of it. #666.

    Read **once, here, at use time** rather than through a `when=` gate. The
    card says "if you've reached at least one milestone today *before using
    this power*" (i825 prints that clause in full; the others are the same
    shape), so the figure is fixed when the daily is spent and does not
    change if a milestone arrives later in the encounter. A gate would have
    re-asked on every attack and quietly paid 2 for blows struck before the
    milestone.
    """
    extra = (INFUSION_EXTRA_AFTER_MILESTONE if c.milestone() >= 1
             else INFUSION_EXTRA)
    c.deals(dtype, on=c.me, until=When.EOT)
    c.bonus("damage", extra, on=c.me, until=until, when=gate)


# -- level 1 ----------------------------------------------------------------


@power("i824x1", level=1, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i824x1(c: Cast) -> None:
    _skills(c, 1, "thievery")


# -- level 2 ----------------------------------------------------------------


@power("i3098x1", level=2, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3098x1(c: Cast) -> None:
    """`grab_defence` is read off the *grabber* when somebody rolls to get
    out, which is what "your defences when preventing an escape from your
    grab" means and is not the same as raising Reflex generally.

    The first clause was marked as an attack the engine does not label.
    It labels it: `c.grab_attempt` passes `as_="grab"` and the attack
    context carries `as_`, so the bonus lands on the grab swing alone.

    **The third clause is written, and the marker's premise was false.**
    It said catching yourself on the way down is "a saving throw nothing
    rolls" -- `falling.catches_itself` rolls exactly that one, from
    `movement.forced`, and it totals the modifiers through
    `_mods(world, eid, "save", ...)` like any other throw. So an ordinary
    `c.bonus("save", ...)` is read by it; nothing new was needed.

    **The gate is `when_ == "edge"`, which is the one key that separates
    this throw from every other.** `falling.catches_itself`'s own
    docstring says that field exists for the printed distinction -- the
    throw is taken the moment the creature reaches the edge rather than at
    the end of its turn -- so a card narrowing to it has a key to read and
    a card about end-of-turn throws is not paid out here. Gating on
    `label == "falling"` instead would have been the same set today and
    the wrong question: that is what the throw is *about*, and an
    end-of-turn save against a fall would carry it too.

    **Scoped to forced movement, which is the card's own scope**, and not
    this row's doing: the engine offers the throw only when a power or a
    bull rush pushes you over, never when you walk off a ledge of your own
    accord. So the bonus is unreachable on a board with no drop and no
    shove, which is most of them -- rare, not dead."""
    c.bonus("grab_defence", 1, on=c.me, until=When.ENCOUNTER, kind="item")
    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: ctx.get("as_") == "grab")
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: ctx.get("when_") == "edge")


# -- level 3 ----------------------------------------------------------------


@power("i1378x1", level=3, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1378x1(c: Cast) -> None:
    def landed(ev: Hit) -> None:
        if ev.attacker != c.me or not _has_keyword(ev.power, Keyword.ARCANE):
            return
        if c.marked(on=ev.target):
            c.temp_hp(2, on=c.me)

    c.watch(Hit, landed, until=When.ENCOUNTER, on=c.me)


@power("i1436p1", level=3, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1436p1(c: Cast) -> None:
    """"Any resistance of 10 or lower" is a threshold and `amount=` is a
    cap, and the two part company above ten: a cap walks through resist 10
    entirely and then shaves resist 15 down to 5, where the card leaves
    resist 15 alone. The row shipped as the cap, so it was stronger than
    print by exactly that much -- measured, a 20-point blow against
    resist 15 landed 15 points where the card lands 5.

    **It is a question about the creature in front of you, so it is one
    typed ignore per damage type, each gated on what that creature
    resists.** The old note here said a gate "could only ever ask about
    `ctx['dtype']`", and that is the one key this does not need:
    `resolve._ignored_resist` looks a typed modifier up by its own name,
    `ignore resist <type>`, once per typed part of the blow, so the type
    is fixed by the **modifier** and the gate has only to read
    `ctx["target"]`. Both halves are house style already -- `i3103p1`
    gates on that key, and `i3103x1` writes one call per type because the
    number differs per type.

    Measured on one arming and two creatures: resist 10 is walked through
    whole (10 of 10 points land, against 0 with no row) and resist 15
    beside it is untouched (5 of 20, which is what no row at all gives).
    A blanket resist 5 is pierced too -- `c.resist` with no type writes
    every entry, so the per-type read sees it -- and an immunity is left
    alone, which is right: this sentence is about resistance.

    **`0 <` rather than a bare `<= 10`, and it is load-bearing.** A gated
    resistance (`c.resist(when=)`) is a modifier rather than a `Defences`
    entry, so `c.resistances` cannot see it and a creature carrying
    resist 15 that way reads as 0 here. Requiring a resistance to be
    *there* before claiming to walk through it keeps that case on the
    printed answer: measured, 5 of 20 points land, exactly as with no
    row.

    Two residual inexactnesses, neither of them this row's own:

    * A part of **two** types is walked through only as far as both are,
      which is `_ignored_resist`'s stated convention and the same `min`
      the resistance itself is read with. So resist 5 beside resist 20 on
      one creature pierces neither, where the card would pierce the 5.
    * A flat resistance of ten or lower **and** a gated one above it, on
      the same creature and the same type, has both ignored -- the one
      modifier is read in both arms of `deal_damage` and cannot tell them
      apart. Every `c.ignore_resistance` row in the tree shares that.
    """
    for kind in DamageType:
        def shallow(ctx: dict[str, Any], kind: DamageType = kind) -> bool:
            who = ctx.get("target")
            if who is None:
                return False
            return 0 < c.resistances(on=who).get(kind, 0) <= 10

        c.ignore_resistance(None, kind, on=c.me, until=When.ENCOUNTER,
                            when=shallow)


# -- level 4 ----------------------------------------------------------------


@power("i1313p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with a light blade and have combat advantage",
       on=Trigger(Hit, by_me, "you hit a creature", at_once=True, creature=True))
def i1313p1(c: Cast) -> None:
    """"If the attack already deals ongoing damage of any type" is a
    question about the attack, not about the target, and it is asked
    **after** the attack finishes: a triggered free action resolves inside
    the `Hit` emit, which is above the line of the attacking body that
    lays its own burn, so asking now would always answer "no".

    So the burns on the target are counted with `c.world.effects.of` here
    and counted again on the attacking row's `PowerResolved`, and this
    power pays out only if the attack added none. Counted by effect id
    rather than by damage type, because the card bars any type, and rather
    than by label, because the burn may be laid by a rider rather than by
    the row that swung. A burn the target was already carrying does not
    bar the item -- the printed sentence is about this attack."""
    ev = c.trigger
    foe = _foe(c)
    if (foe is None or not c.had_advantage(ev) or not by_melee_only(c.world, c.me, ev)
            or not struck_with(c.world, c.me, ev, "light blade")):
        return
    swung = ev.power
    before = {eff.id for eff in c.world.effects.of(foe) if eff.ongoing is not None}
    spent: list[bool] = []

    def finished(done: Any) -> None:
        if spent or done.actor != c.me or done.power != swung:
            return
        spent.append(True)
        burning = {
            eff.id
            for eff in c.world.effects.of(foe)
            if eff.ongoing is not None and not eff.ended
        }
        if burning - before:
            return
        c.ongoing(5, on=foe)

    c.watch(PowerResolved, finished, until=When.EONT, on=c.me,
            label=f"{c.ref} after the swing")


@power("i1379x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1379x1(c: Cast) -> None:
    """No type word on the card, so the bonus is untyped."""

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return foe is not None and c.bloodied(on=foe)

    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, when=gate)


@power("i1407p1", level=4, cls=ITEM, usage=AT_WILL, action=STANDARD,
       reach=Ranged(6, long=12), target=ONE_CREATURE, attack=Attack(STR, vs=AC, plus=2))
def i1407p1(c: Cast) -> None:
    """The thrown object is flavour; what it does is the attack line."""
    if c.strike():
        c.damage("2d6", c.str_mod)


@power("i1407p2", level=4, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a melee attack",
       on=Trigger(Hit, both(by_me, by_melee), "you hit with a melee attack", at_once=True))
def i1407p2(c: Cast) -> None:
    """`Hit` is announced before the damage is rolled, so a modifier laid
    here still reaches the roll it is meant to."""
    c.bonus("damage", 2, on=c.me, until=When.EOT, kind="power", once=True)


@power("i1532p1", level=4, cls=ITEM, usage=AT_WILL, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET,
       keywords=[Keyword.ARCANE, Keyword.CONJURATION])
def i1532p1(c: Cast) -> None:
    """The whole block is "this row is that other row". p1227 is lent
    for the one use and not spent -- the item's use is the price."""
    c.use_power("p1227", spend=False)


@power("i1532p2", level=4, cls=ITEM, usage=AT_WILL, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.ARCANE])
def i1532p2(c: Cast) -> None:
    """As above, with p1930."""
    c.use_power("p1930", spend=False)


@power("i2061p1", level=4, cls=ITEM, usage=AT_WILL, action=STANDARD,
       reach=PERSONAL, target=NO_TARGET, out_of_combat=True)
def i2061p1(c: Cast) -> None:
    """*"You store one dose of poison that can be applied to a weapon in
    these gloves. The gloves can hold only one dose of poison at a
    time."*

    Loading happens before a fight -- `out_of_combat=True` -- and the
    body is written anyway, because the **record** is what `i2061p2` reads
    and a story-layer caller needs somewhere to put it. `c.store_dose`
    moves the dose out of the pack and puts whatever was loaded back, so
    "only one dose at a time" is the field's own shape rather than a check
    here. #1452.

    Only a dose that has a row is offered: a vial holding one of the
    twelve undeclared doses would make `i2061p2` refuse, so offering it
    here would be a choice that silently does nothing.
    """
    from combat_engine.engine.dsl import get as _get

    pack = [d for d in c.doses() if _get(d) is not None]
    if not pack:
        return
    pick = pack[0] if len(pack) == 1 else c.choose(
        pack, f"{c.ref}: which dose goes in the gloves")
    if pick:
        c.store_dose(pick)


@power("i2061p2", level=4, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF)
def i2061p2(c: Cast) -> None:
    """*"You apply the stored poison to a weapon you're holding; doing so
    consumes that dose of poison."*

    **Written, and both halves the old note named have landed.** It said
    the doses were nameable but *"0 of them are declared, so there is no
    body for `c.apply_poison`'s rider to borrow, and nothing records which
    of the 19 is in the gloves"*. `content/poisons` declares the seven
    heroic doses that can go on a weapon, and `Gear.vial` is the record.
    #1452.

    `c.apply_poison` coats the weapon and runs the bite on the next hit
    with **that** weapon -- its own docstring records what the tie cost
    before it existed, a ranger coating a blade and getting the poison
    free off a bow.

    **The dose is spent when the coat goes on, not when it bites.** The
    printed sentence is *"doing so consumes that dose"*, where "doing so"
    is the applying; a dose spent on the bite instead would come back if
    the character never connected.

    **An undeclared dose is refused rather than silently coating
    nothing.** Twelve of the nineteen printed doses have no row -- four
    heroic ones cannot be put on a weapon at all and eight are out of
    band -- so a vial holding one of those must not produce a coat that
    bites for nothing. The dose stays in the vial in that case, which is
    the honest outcome: nothing was applied.
    """
    from combat_engine.engine.dsl import get as _get

    dose = c.stored_dose()
    if not dose or _get(dose) is None:
        return

    def bite(ev: Any) -> None:
        """The dose's own row, against whoever the coated weapon hit.

        **The body is called directly, which is how a row that is not a
        power is run.** `turns.arm_afflictions` does the same for a
        disease, and `c.use_power` is wrong here twice over: it refuses
        outright -- measured, `usable` answers *"not known"* and the lend
        does not get past it -- and even if it did not, a poison is not
        something the character *uses*. The dose makes its own attack with
        its own printed bonus.

        The `Cast` carries the dose's ref so `c.strike` reads the dose's
        `Attack(printed=)` rather than the character's, and the victim is
        set as the target because the poison's header target line is
        `NO_TARGET` -- a bare call would land on nobody.
        """
        victim = getattr(ev, "target", None)
        row = _get(dose)
        if victim is None or row is None:
            return
        shot = Cast(world=c.world, me=c.me, ref=dose)
        shot.target = victim
        row.body(shot)

    if c.apply_poison(bite) is not None:
        c.spend_dose()


@power("i2673x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i2673x1(c: Cast) -> None:
    """+1 to a Nature check to handle an animal.

    Inert on the **circumstance** and not on the skill, which is the
    correction #691 made: nature is watched by two triggers in this tree, so
    "no fight rolls Nature" was false. Handling an animal is what a board
    never asks."""


@power("i2673p1", level=4, cls=ITEM, usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you become bloodied from a melee attack",
       on=Trigger(Bloodied, _bloodied_by_a_foe, "an enemy bloodies you"))
def i2673p1(c: Cast) -> None:
    """`Bloodied.source` is the enemy that bloodied you, so the shove goes
    where the card puts it. "From a melee attack" is the dropped half --
    the event carries no attack, so the shape of the blow cannot be
    asked.

    **"From a melee attack" is written now.** `Bloodied` gained a `power`
    field, so the shape of the blow is askable -- and the predicate is
    `by_melee_only` rather than `by_melee`, because that one counts a close
    burst as melee and this card does not. A close attack is not a melee
    attack, and paying out on a blast would be wider than the page.
    """
    c.push(3, on=c.trigger.source)


@power("i2947x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2947x1(c: Cast) -> None:
    """A rage is a stance and `rage.in_rage` is the standing question the
    class already asks of it, so the marker here was naming something that
    had existed all along."""
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: in_rage(c))


@power("i2947p1", level=4, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF)
def i2947p1(c: Cast) -> None:
    """The spec names the row, so the gate is the ref itself.

    The spec's `p4807` is declared nowhere; the card is declared under
    `cf:barbarian-f2c0`, the feature ref that prints it. Gated on the
    printed id this was false in every fight.
    """
    c.bonus("attack", 4, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("power") == "cf:barbarian-f2c0")


@power("i673p1", level=4, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION],
       trigger="your pact boon triggers",
       on=Trigger(Dropped, cursed_by_me,
                  "a creature you cursed drops to 0 hit points"))
def i673p1(c: Cast) -> None:
    """"Your pact boon triggers" is not announced as itself, but the moment
    it names is: every boon is the pair `Dropped` + `cursed_by_me`, which is
    what `cf:warlock-f1s4` already watches for the same sentence.

    No gate on *having* a boon is needed. The curse is laid by
    `cf:warlock-f4` and `cursed_by_me` reads the relation, so a wearer with
    no pact has nothing cursed and the trigger never fires.

    "In addition to the other effect" costs nothing to say: the boon is its
    own row and pays itself."""
    c.teleport(3)


@power("i893x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i893x1(c: Cast) -> None:
    """Both gates exist. `forms.in_beast_form` is the class's own reader,
    and the damage context does carry `advantage` -- with the engine's
    caveat that a *one-shot* grant is spent by the attack roll, so this
    pays on standing advantage and not on a grant used up to land the
    blow."""
    melee = _reach_gate("melee")

    def gate(ctx: dict[str, Any]) -> bool:
        return (
            in_beast_form(c.world, c.me)
            and bool(ctx.get("advantage"))
            and melee(ctx)
        )

    c.bonus("damage", 0, dice="1d10", on=c.me, until=When.ENCOUNTER,
            when=gate)


@power("i903x1", level=4, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, narrative=("skill:athletics",))
def i903x1(c: Cast) -> None:
    """The blade is `c.as_weapon` -- a printed profile on a thing the weapon
    table has no row for, which is the case that verb was written for. It
    lands in `Gear.weapons` stowed, so `actions._wielding` offers taking it
    up rather than silently emptying the main hand, and `Weapon.proficiency`
    is what "the wearer gains proficiency with this weapon" buys.

    One profile, not two. The pair is the same numbers twice and nothing
    records which hand a stowed weapon came off, so a second identical entry
    would only be the same weapon listed again.

    Climbing is the other clause and is not a gap: the flat athletics bonus
    is laid, and narrowing it to a climb would need a check nothing on a
    board ever calls for."""
    _skills(c, 1, "athletics")
    c.as_weapon(damage="1d4", group="light blade", proficiency=2,
                properties=frozenset({"off-hand"}))


# -- level 5 ----------------------------------------------------------------


@power("i1385x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1385x1(c: Cast) -> None:
    """Both halves. `ability:str` is the key `skills.ability_check` reads,
    so "+1 to Strength ability checks" is an ordinary bonus now.

    "(but not Strength attacks)" needs no code and is why the key is its
    own: an attack roll never consults it."""
    _skills(c, 1, "athletics")
    c.bonus("ability:str", 1, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i1385p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1385p1(c: Cast) -> None:
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=_reach_gate("melee"))


@power("i1427x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1427x1(c: Cast) -> None:
    """The two skills and the bare Dexterity check, which is its own key."""
    _skills(c, 1, "acrobatics", "stealth")
    c.bonus("ability:dex", 1, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i1432p1", level=5, cls=ITEM, usage=DAILY, action=MINOR,
       reach=Melee(1), target=ONE_ALLY)
def i1432p1(c: Cast) -> None:
    """`c.save` follows the target, which is the ally, as printed."""
    c.save()


@power("i1437p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you miss an enemy with a melee attack power",
       on=Trigger(Miss, both(by_me, by_melee), "you miss with a melee attack", creature=True))
def i1437p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None:
        c.basic(on=foe)


@power("i1743x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1743x1(c: Cast) -> None:
    """"When your attack roll is 20 or lower" is a condition on the die,
    and the old note was right that a modifier is decided before the die
    is read -- and wrong that nothing else can say it. `c.boost_roll`
    (#495) adds to a roll already made and `ev=` reaches it from inside a
    watcher (#679), so the cap is written rather than dropped. The row as
    shipped paid its +1 on **every** Fort attack, which is stronger than
    print.

    **"20 or lower" is the total, not the die.** A natural d20 is twenty
    or lower in every fight, so reading it as the face would make the
    clause a tautology and the whole sentence decoration. `result.total`
    rather than `ev.total` for the same reason `resolve.attack` re-reads
    it: an interrupt in this window may have moved the die, and the
    locals were summed before that.

    **`ev.vs` rather than `_defence_gate(FORT)`.** The event carries the
    defence the attack actually went after, so a row whose secondary
    attack goes after a different defence than its printed Attack line is
    exact here -- which is the one imprecision the gate ships with.

    **The bonus type is written now, and it was the marker.** A boost is
    a number added to the total and carried no *type*, so this +1 stacked
    with another item bonus to attack rolls where the printed rule gives
    the larger of the two. 23 rows in the tree lay one, across different
    slots, so the overlap is rare rather than impossible.

    `kind_of_bonus="item"` records the best of its type on the result and
    adds only the **difference**, so the larger wins whichever order the
    two arrive in and a smaller one after a larger adds nothing. Untyped
    boosts -- every other caller -- still stack, which is what the rule
    says about them.
    """
    me = c.me

    def cap(ev: AttackRolled) -> None:
        # `result` rides on the event as a plain attribute rather than a
        # field -- `resolve.attack` hangs it there to keep it off the wire
        # -- so it is read the way `c.boost_roll` reads it.
        result = getattr(ev, "result", None)
        if ev.attacker != me or result is None or result.total > 20:
            return
        if ev.vs is not FORT or not _has_keyword(ev.power, Keyword.WEAPON):
            return
        # **An item bonus, which the boost could not say.** Two of
        # these on one roll both landed where the rule gives the larger
        # alone -- 23 rows in the tree lay an item bonus to an attack.
        c.boost_roll(1, kind="attack", kind_of_bonus="item", ev=ev)

    c.watch(AttackRolled, cap, until=When.ENCOUNTER)


@power("i1895x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1895x1(c: Cast) -> None:
    """As `i1385x1`, which prints the same two lines."""
    _skills(c, 1, "athletics")
    c.bonus("ability:str", 1, on=c.me, until=When.ENCOUNTER, kind="item")


@power("i1895p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a melee attack",
       on=Trigger(Hit, both(by_me, by_melee), "you hit with a melee attack", at_once=True))
def i1895p1(c: Cast) -> None:
    c.bonus("damage", 5, on=c.me, until=When.EOT, kind="power", once=True)


@power("i2018x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you take the total defence or second wind action",
       on=[Trigger(SecondWind, about_me, "you take your second wind"),
           Trigger(TotalDefence, about_me, "you take the total defence action")])
def i2018x1(c: Cast) -> None:
    """Both printed actions, and the payout is the same either way.

    **The watch became two declared triggers.** It was a watch only because
    half the card could not be written: with total defence announcing itself
    there is nothing left for the body to arm, and a declared trigger is the
    right shape -- `triggers._ask` owns the window and the row stops having
    to re-arm itself every encounter. `Power.on` takes a sequence.
    """
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, on=c.me, until=When.SONT, kind="item")


@power("i2179x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2179x1(c: Cast) -> None:
    """Which defence a power goes after is on the row, so the damage half
    is exact; the illusion half waits for the blow to land."""
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER,
            when=_defence_gate(WILL))

    def landed(ev: Hit) -> None:
        if ev.attacker == c.me and _has_keyword(ev.power, Keyword.ILLUSION):
            c.grants_advantage(on=ev.target, to=c.me, until=When.EONT)

    c.watch(Hit, landed, until=When.ENCOUNTER, on=c.me)


@power("i839x1", level=5, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i839x1(c: Cast) -> None:
    """*"Gain a +2 item bonus to Athletics checks to climb."*

    **This note said there was no roll to reach and there is one now.**
    `#1300` built PHB p183's Climb entry -- `movement.climbs` rolls an
    Athletics check against the surface's DC, stamping `purpose="climb"` --
    so the old reason (*"`movement.walk` charges no Athletics check in any
    mode"*) is spent. `lint.py` reds a row declaring itself inert whose
    card names a check the tree now rolls, which is how this was found.

    **+2 and not +4 or +6.** The card's higher tiers are *"Level 15"* and
    *"Level 25"*, and `etl.item.MAX_ITEM_LEVEL` is 10, so the only printed
    figure a character in scope can hold is the first. Writing the ladder
    would be writing rows that cannot be dealt."""
    c.bonus(
        "skill:athletics", 2, on=c.me, until=When.ENCOUNTER, kind="item",
        when=lambda ctx: ctx.get("purpose") == "climb",
    )


@power("i839p1", level=5, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF)
def i839p1(c: Cast) -> None:
    """Climbing at full speed is a movement mode at that speed; doubling
    climb movement somebody *else* grants is the half that is missing.

    **Re-pointed off `c.extend_move(mode=)`, which would not have been
    enough.** That marker priced the gap as one keyword on a verb that
    exists, and the verb is two steps away rather than one: `extend_move`
    takes the moving row's **ref as a required positional** -- there is no
    wildcard, and "any power" is not a key -- and `squares_for` **adds**
    its entries, which its own docstring calls out as the one place it
    differs from `change_dice`. A `mode=` landing on top of both of those
    would have made `todo.py` report this row ready with the wildcard and
    the multiplier still to do, which is the "ready when a third of it
    landed" failure this tree keeps paying for.

    **The wildcard half exists and is unavailable here, which is narrower
    than "there is no wildcard" and says what to build.** `c.extend_every`
    is exactly it -- it keys on the move **kind** rather than a ref, so
    *"one extra square on every shift"* is sayable -- and it stores under
    `MOVE_KIND + kind`, read by `Cast._extra_every`. Measured 2026-11-25,
    the kinds any verb actually asks for are **five**:

        push   pull   slide   shift   teleport

    No `climb`, and no `walk` either. So `c.extend_every("climb", n)`
    would be stored and **never consulted** -- a modifier nothing reads,
    which `engine/CLAUDE.md` names as this component's commonest bug. The
    first piece is therefore making climbing a kind the movement path
    consults, not inventing a wildcard; the second is still the
    multiplier, since everything here **adds**.

    And a keyword there was the wrong house entirely, which a measurement
    settled rather than a reading. The clause could have meant either of
    two things a power grants -- a climb **speed**, which is `c.mode` and
    is a plain `max()` into `Movement.modes` with no modifier layer at
    all, or **squares** of climbing movement, which is `squares_for`'s
    territory. Counted 2026-11-25:

        a climb SPEED, through `c.mode("climb", ...)`      29 rows
        climbing SQUARES, through `squares_for`             0

    So *"climbing movement granted to you by powers"* has exactly **one**
    referent in this tree, the ambiguity is not one, and the clause is
    sayable at the grant. The `squares_for` half would have been a
    multiplier where everything adds, for nothing to multiply.

    So the symbol names a facility rather than a parameter, and it took
    the `mode=` with it because a verb that doubled every grant would be
    stronger than the printed sentence. Nothing else in the tree waited on the
    old spelling.

    **Not a singleton after all, and it had a prerequisite.** The clause
    doubles *climbing* movement, and nothing read a mode's own speed:
    `query.speed(world, eid, ctx)` took a context carrying
    `{"charge": True}` and nothing else, and `Movement.speed` is one
    int. So before anything could be doubled "for this mode", a mode's
    distance had to be readable -- named here as well as on `i1066p1` so
    `blocked --group` showed the two rows on one facility instead of two
    unrelated singletons.

    That ordering mattered: building the doubling first would have had
    nothing to double. #1572.

    **The prerequisite landed and is off the marker.**
    `query.mode_speed(world, eid, mode)` is the reader -- `#1591`, which
    came out of `query.speed` leaving 47 stat blocks unable to move -- so
    `c.mode_speed("climb")`'s worth of distance is readable now.

    **The doubling landed as `c.double_granted_move`, and it is smaller
    than this note priced it.** It meets the **grant** -- `Cast.mode`
    multiplies by whatever `mode_times:<mode>` stands at before writing
    into `Movement.modes` -- so it needs neither the wildcard nor the
    multiplier the paragraphs above were scoping. Those were both costs of
    aiming at the *move* instead, and the count above is what showed the
    move was the wrong place: nothing grants climbing squares, so there is
    nothing on the movement path for a `climb` kind to intercept.

    **Order is load-bearing here and is the card's own.** *"Climb at
    normal speed **and** double any climbing movement granted to you by
    powers"* is two clauses, so the doubling is laid **after** this row's
    own grant and does not touch it -- otherwise the first clause would
    read "climb at twice your speed", which is not what it says."""
    c.mode("climb", c.speed_of(), on=c.me, until=When.ENCOUNTER)
    c.double_granted_move("climb", on=c.me, until=When.ENCOUNTER)


# -- level 6 ----------------------------------------------------------------


@power("i1349x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1349x1(c: Cast) -> None:
    c.resist(5, DamageType.FIRE, on=c.me)


@power("i1349p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE])
def i1349p1(c: Cast) -> None:
    """`c.bonus(dtype=)` carries the rider as its own typed part of the
    blow, which is what "1d6 extra *fire* damage" on a power of any type
    means: the six points meet fire resistance on their own terms and the
    power's own damage is left alone."""
    c.bonus("damage", 0, dice="1d6", dtype=DamageType.FIRE, on=c.me,
            until=When.EOT, once=True)


@power("i1459p1", level=6, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       attack=Attack(STR, vs=FORT, plus=2),
       requires=lambda world, eid: bool(_grabbing(world, eid)),
       requires_text="must be holding a creature in a grab")
def i1459p1(c: Cast) -> None:
    """The grab is the entry requirement rather than a guard in the body,
    so a board with nobody held reports the row unusable instead of
    reporting one that fired and did nothing."""
    if c.strike():
        c.push(3)
        c.damage("2d10")
        c.prone()


@power("i1698x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, )
def i1698x1(c: Cast) -> None:
    """Draw and attack with the one weapon, on a single standard action.

    **Drawing was never free.** This row's note said "drawing a weapon
    costs nothing in the first place, so there is no minor action for this
    to fold into a standard" -- and `actions._wielding` has charged the
    printed minor since a ranger who put the bow away could otherwise never
    pick it up again. So there was a minor to fold in, and the card is a
    cost reduction rather than nothing.

    Narrowed to this item's own weapon with `only=`, because the printed
    line names one weapon and the rest of the belt still costs a minor.
    """
    arm = c.held(what="magic")
    c.draws_free(only=arm[0].ref if arm else "")
@power("i1698p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a thrown weapon attack",
       on=Trigger(Hit, both(by_me, by_ranged), "you hit at range", at_once=True))
def i1698p1(c: Cast) -> None:
    """`c.weapon_of` picks the weapon the triggering attack was actually
    made with, so "a thrown weapon attack" is exact and a bowshot is left
    out -- the event not carrying the weapon was never the whole story."""
    if not _is_thrown(c.weapon_of(c.trigger)):
        return
    c.bonus("damage", 5, on=c.me, until=When.EOT, kind="power", once=True)


@power("i1756p1", level=6, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       on=Trigger(DamageRolled, by_me, "after you make a damage roll"))
def i1756p1(c: Cast) -> None:
    """`c.reroll_damage` rolls the whole expression again and keeps the
    higher; this rerolls one die and keeps the second result **even if it is
    lower**, which is why it is not that verb.

    What stopped it was the moment rather than the dice: the clause answers
    a damage roll that has already happened, and `c.reroll_ones` lays a hold
    read *while* the dice are in hand. `c.reroll_faces` is the reactive
    sibling, reading the live `Roll` off the event -- the same split
    `c.boost_roll(ev=)` names for an attack roll. #703.

    **A declared trigger, which this row did not have.** "Use this power
    after you make a damage roll" is a printed trigger, and without one the
    body was armed at the start of the fight and ran against no roll at all.

    `pick=1` is "one damage die", and the melee-weapon gate is read off the
    damage context: `ranged` says which it was, and the keyword comes from
    the row that rolled. The `Level 16:` line raising it to two dice is out
    of the heroic band and is not marked."""
    ctx = getattr(c.trigger, "ctx", None) or {}
    if ctx.get("ranged", False):
        return
    rolled = get(str(ctx.get("power", "")))
    if rolled is None or Keyword.WEAPON not in rolled.keywords:
        return
    c.reroll_faces(pick=1)


@power("i2134x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2134x1(c: Cast) -> None:
    """The swing `cf:barbarian-f3` buys is announced by `c.basic`, which
    files the granting row's ref as `granted_via` -- in the damage context
    as well as on the event. So "attacks from your class feature" is a set
    a gate can test after all."""
    c.bonus("damage", 4, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: ctx.get("granted_via") == RAMPAGE)


@power("i2134p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with an attack that uses that class feature",
       on=Trigger(Hit, both(by_me, granted_via(RAMPAGE)),
                  "you hit with the swing that feature bought", at_once=True))
def i2134p1(c: Cast) -> None:
    """`Hit` is announced before the damage is rolled, so the extra dice
    laid here reach the roll they are printed for."""
    c.bonus("damage", 0, dice=c.w(2), on=c.me, until=When.EOT, once=True)


@power("i2168x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2168x1(c: Cast) -> None:
    """Two printed clauses, and the row had each of them on the other
    one's narrowing.

    **It carried `dropped=()` -- an empty marker.** Every instrument reads
    `todo + dropped`, so an empty tuple names no gap, counts as nothing
    owed and reports the row finished, while the header still reads to a
    human as a row with a clause missing. Whatever it was standing in for
    is not recoverable from it, so it is gone and the two clauses are
    written instead.

    **The surge clause is `SurgeSpent`, not `Healed`.** The card's first
    sentence is about using a power that lets the creature *spend a
    healing surge*, and the row asked `Healed` + `usage=(ENCOUNTER,
    DAILY)` -- a narrowing from the card's **second** sentence, laid on
    the first one, so an encounter heal that involved no surge paid out
    and an at-will power granting a surge did not. `SurgeSpent` is the
    event for it and carries all four of the things this needs: `source`
    (the row's caster, or the creature itself for a second wind, which is
    what keeps a construct's own breather out), `actor`, `power`, and
    `healed` -- 0 for the 80-odd rows that spend a surge for nothing,
    which is exactly the card's "to regain hit points". 159 content sites
    call `c.surge(on=)`, so the clause has plenty to see.

    **And the temp-hp clause asked no usage at all, which was stronger
    than print.** "An encounter power or a daily power" was the one
    narrowing the row *did* have and it was spent on the other sentence,
    so every at-will grant of temporary hit points on a construct paid an
    extra 2d6. `TempHP.power` carries the same contract as `Healed.power`
    and `c.healed_by` reads nothing but that field, so the one reader
    answers for this event too.

    Both halves keep `!= c.me`, which the row already did and which is
    weaker than the first sentence: that one says "a construct" and not "a
    construct ally", so a construct wielder surging off its own power
    would qualify. Left as it was rather than widened on my own reading --
    it is one clause, and the second sentence does print "ally"."""

    def surged(ev: SurgeSpent) -> None:
        if (ev.source == c.me and ev.actor != c.me and ev.healed
                and c.is_kind("construct", on=ev.actor)):
            c.heal("2d6", on=ev.actor)

    def temped(ev: TempHP) -> None:
        if (ev.source == c.me and ev.target != c.me
                and c.healed_by(ev, usage=(ENCOUNTER, DAILY))
                and c.is_kind("construct", on=ev.target)):
            c.temp_hp(c.roll("2d6"), on=ev.target)

    c.watch(SurgeSpent, surged, until=When.ENCOUNTER, on=c.me)
    c.watch(TempHP, temped, until=When.ENCOUNTER, on=c.me)


@power("i2452p1", level=6, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.NECROTIC])
def i2452p1(c: Cast) -> None:
    """Written. Both halves of "the next arcane power you use" are
    parameters now: `through=Keyword.ARCANE` is which powers it speaks for
    and `once=True` is how many of them.

    **The marker named neither.** It said `c.next_attack_becomes()`, a
    symbol five rows shared and which turned out to be two unrelated
    mechanisms -- this retype, and turning a single-target attack into a
    burst (#712). The old note's complaint was right about the shape and
    wrong about the fix: `implement=True` is not the nearest thing, it is
    the wrong thing in both directions, catching a non-arcane implement
    power and missing an arcane weapon one.

    **`When.ENCOUNTER`, not `When.EOT`, and that is a correction.** The
    card prints no duration at all -- it says *the next* arcane power, and
    a minor action spent on this one turn may well be followed by that
    power on the next. With `once=True` doing the limiting, a turn-long
    hold was only ever an approximation of a count.

    The die rides the same clause: one `once=True` bonus, spent by the same
    blow."""
    c.deals(DamageType.NECROTIC, on=c.me, until=When.ENCOUNTER,
            through=Keyword.ARCANE, once=True)
    c.bonus("damage", 0, dice="1d6", dtype=DamageType.NECROTIC, on=c.me,
            until=When.ENCOUNTER, once=True)


@power("i3223x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3223x1(c: Cast) -> None:
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=_dtype_gate(DamageType.NECROTIC))


@power("i3223p1", level=6, cls=ITEM, usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you deal necrotic damage with an attack",
       on=Trigger(DamageApplied,
                  lambda world, me, ev: (
                      ev.source == me
                      and DamageType.NECROTIC in ev.types()
                      and ev.target != me),
                  "you deal necrotic damage"))
def i3223p1(c: Cast) -> None:
    """"The gauntlets' level" is the item's own, which is this row's."""
    c.temp_hp(4 + get(c.ref).level, on=c.me)


@power("i476x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i476x1(c: Cast) -> None:
    """A bonus to attack rolls made with an alchemical item.

    **Written.** Both halves of what the note below says were missing have
    landed, and the note is kept because it is the record of what the gap
    actually was.

    The carrying half is `#1233`: a dealt character now has two
    consumables on its person, their blocks are in `Powers.known`, and
    using one spends it. The reading half is the one this row's own note
    identified -- *"nothing tells a `when=` gate that the power in the
    context belongs to an alchemical item"* -- and it is
    `query.block_categories()`, reached through `alchemical.of_category`
    so that this row, `arms.i468x1` and the two feats ask it in one
    spelling rather than four.

    `kind="item"` because the card prints *item bonus*, so a second item
    bonus to the same roll does not add. Until the end of the encounter,
    which is how a Property armed by `turns.arm_traits` lasts a fight.

    **Re-pointed off `c.alchemical()`, whose premise was false.** It said
    an alchemical item "is not a thing the engine carries, so there is no
    attack of that shape to add to". `game.db` carries **75** of them in a
    category of their own, `content/items/alchemical.py` declares the
    blocks, and every attack in that file is an ordinary
    `Attack(printed=)` -- so the attacks exist and are rolled.

    What is missing is one step earlier and is shared: nobody is ever
    *given* one. `chargen.loadout` names neither "consumable" nor
    "alchemical", so a dealt character carries weapons, armour and a
    shield and no expendables -- `items/alchemical.i3320p1` measured that
    and records it. `c.consume_item()` is the symbol `arms.i468x1` and
    `waist.i467p1` already carry for exactly this, and `i468x1` is the
    same clause as this one: *"consumable items are not carried, used or
    attacked with, so neither the attack bonus nor the waived opening has
    anything to attach to"*. One gap, one symbol, four rows -- rather than
    a synonym of my own for this slot.

    The second thing it would need, said here so the next reader does not
    have to find it twice: even with a consumable in hand, nothing tells a
    `when=` gate that the power in the context belongs to an alchemical
    item. `item.category` is a column in `game.db`, `dsl.get` returns the
    declared row and not the item, and no reader in `query.py` bridges the
    two. That is inside `c.consume_item()`'s scope rather than beside it,
    because a carried consumable is what would have to carry its category."""
    c.bonus("attack", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=of_category(ALCHEMICAL))


@power("i806x1", level=6, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i806x1(c: Cast) -> None:
    """One point off any resistance an enemy has against your attacks,
    which is one point of ignore. The tier steps are out of scope."""
    c.ignore_resistance(1, on=c.me, until=When.ENCOUNTER)


@power("i806p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with a weapon attack, before you deal damage",
       on=Trigger(Hit, by_me, "you hit with a weapon attack", at_once=True))
def i806p1(c: Cast) -> None:
    """Re-aimed, and now it plays. "Reduce the resistance the target has
    **against your attack**" is an ignore read off the attacker, and
    `c.ignore_resistance(when=)` is handed the damage context, so the
    five points are narrowed to the one creature.

    `c.resist(-5, on=foe)` is the other sentence and is not this one: it
    strips the resistance for everybody. A negative gated resist does
    nothing at all -- `deal_damage` clamps that term at zero.

    **The marker said `c.strip_resistance()` and that named the wrong
    gap.** Stripping resistance is written, twice over. What is still
    dropped is the clock: the printed hold is "(save ends)" on the target
    while the ignore is a `Mod` on the *attacker*, and
    `durations.save` reads `eff.owner` for all three of the saver, the
    save bonus and the `SavingThrow` it announces -- so a `SAVE_ENDS`
    duration here would have the attacker rolling to end its own benefit.
    `Effect.clock` can be reassigned to the target and that moves only
    *when* the throw is taken, not whose it is.

    `p2919` is the near miss worth not copying: it carries a save-ends
    hold for somebody else by laying a **relation** on the target, which
    works because a relation is directional. A `Mod` is not -- it is read
    off the creature it sits on -- so the ignore cannot move to the target
    and the trick does not transfer.

    So it runs to the end of the turn instead, which is the attack the
    power is used for.

    **Re-pointed off `c.ignore_resistance(save_ends_on=)`**, which named a
    parameter on this verb when the blocker is one level down and shared:
    `durations.save` reads `eff.owner` for *all three* of who saves, whose
    bonus applies, and who the `SavingThrow` is announced for. A parameter
    here would still hand the throw to the wrong creature. What is missing
    is a duration that can say **whose save ends it** separately from whose
    effect it is -- `durations.save(saver=)` -- and that is one change
    serving every verb with this shape rather than a kwarg per verb.

    A census of marked rows whose note names this mismatch found two, and
    the other (`m4014a1`) is blocked on a different symbol -- so it is
    effectively a singleton and stays marked under #468's >=3 threshold."""
    foe = _foe(c)
    if foe is None:
        return
    held = c.ignore_resistance(5, on=c.me, until=When.SAVE_ENDS,
                               when=lambda ctx: ctx.get("target") == foe)
    if held is not None:
        # **Both fields, because they are two questions.** `clock` is when
        # the throw is taken -- `eff.clock == ev.actor` at a turn's end --
        # and `saver` is whose throw it is. `apply` set both to the owner,
        # which here is the attacker carrying the `Mod`. Set on the
        # returned effect rather than through a kwarg on the verb: the
        # mismatch is not about resistance, so a `saver=` on
        # `c.ignore_resistance` would be the per-verb shape #874 argued
        # against, and `Gear`-style post-hoc writes onto a returned hold
        # are the existing idiom (`powers/paladin/marks.py`).
        held.clock = foe
        held.saver = foe


@power("i825p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.FIRE],
       trigger="you make an attack with the fire keyword",
       on=Trigger(PowerUsed,
                  lambda world, me, ev: (
                      ev.actor == me and _has_keyword(ev.power, Keyword.FIRE)),
                  "you make a fire attack"),
)
def i825p1(c: Cast) -> None:
    """Both printed numbers now apply: `_infusion` reads `c.milestone()`
    and pays 2 instead of 1 once the party has reached one. #666."""
    _infusion(c, DamageType.FIRE, _keyword_gate(Keyword.FIRE))
    _on_next_hit(c, lambda ev: c.ongoing(5, DamageType.FIRE, on=ev.target))


@power("i843p1", level=6, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ACID],
       trigger="you make a ranged attack",
       on=Trigger(PowerUsed,
                  lambda world, me, ev: (
                      ev.actor == me
                      and (row := get(ev.power)) is not None
                      and row.reach is not None
                      and row.reach.kind == "ranged"),
                  "you make a ranged attack"),
)
def i843p1(c: Cast) -> None:
    """"Hit or miss" is read off the targets the use announced, which are
    chosen before the body and are trustworthy on `PowerUsed`."""
    _infusion(c, DamageType.ACID,
              lambda ctx: bool(ctx.get("ranged")))
    for foe in getattr(c.trigger, "targets", []):
        for near in c.within(1, of=foe, side="enemy"):
            c.damage("1d6", dtype=DamageType.ACID, on=near)


@power("i1137p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1137p1(c: Cast) -> None:
    """`query.flanked_by` asks exactly this and has all along -- flanking
    is not buried inside `has_combat_advantage`.

    One modifier per creature on the team, gated on *both* the roller and
    the bearer flanking the creature being attacked. That is "you and the
    ally flanking with you" without having to know in advance which ally
    it will be; when the roller is the bearer the two halves collapse into
    one. Untyped, because the card prints "an additional +1 bonus" with no
    type word."""
    from combat_engine.engine import query

    me = c.me

    def gate(ctx: dict[str, Any]) -> bool:
        foe, roller = ctx.get("target"), ctx.get("attacker")
        return (
            foe is not None
            and roller is not None
            and query.flanked_by(c.world, foe, roller)
            and query.flanked_by(c.world, foe, me)
        )

    for mate in [me, *c.allies()]:
        c.bonus("attack", 1, on=mate, until=When.ENCOUNTER, when=gate)


# -- level 7 ----------------------------------------------------------------


@power("i1259x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1259x1(c: Cast) -> None:
    """Gaining combat advantage is the only thing this engine rolls a Bluff
    check for -- against a defender's passive Insight -- so the flat bonus
    is the printed one and the circumstance excludes nothing."""
    _skills(c, 2, "bluff")


@power("i1259p1", level=7, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1259p1(c: Cast) -> None:
    """One creature, chosen now, because "the next creature you attack"
    has no standing question and `once=True` spends the grant on use."""
    foe = c.choose(c.enemies(), "who to catch out")
    if foe is not None:
        c.grants_advantage(on=foe, to=c.me, until=When.EOT, once=True)


@power("i1362p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.COLD],
       trigger="you make a melee attack",
       on=Trigger(PowerUsed,
                  lambda world, me, ev: (
                      ev.actor == me
                      and (row := get(ev.power)) is not None
                      and row.reach is not None
                      and row.reach.kind == "melee"),
                  "you make a melee attack"),
)
def i1362p1(c: Cast) -> None:
    """The retype, the slow and the standing extra all play, and so does the
    milestone branch now.

    It is a **binary** one: the card pays 1 extra, and "if you've reached at
    least one milestone today" pays 2 instead. `_infusion` reads
    `c.milestone()` and chooses, for this row and its four siblings.

    #666 read all seven cards and settled the shape: `cf:artificer-f0` wants
    a *count* ("for each milestone"), these item rows want only *at least
    one*, and a count answers both -- so `c.milestone()` returns the number
    and this asks a question of it. The scope call it was waiting on is
    Camille's: an adventuring day is 4-5 encounters and a milestone is every
    two of them.
    """
    _infusion(c, DamageType.COLD, _reach_gate("melee"))
    _on_next_hit(c, lambda ev: c.slowed(on=ev.target, until=When.EONT))


@power("i1706x1", level=7, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1706x1(c: Cast) -> None:
    """`c.mount` is the standing question, so this needs no marker."""
    melee = _reach_gate("melee")
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: c.mount() is not None and melee(ctx))


@power("i2273p1", level=7, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you succeed on a Heal check to steady a dying creature",
       on=Trigger(SkillCheck, _steadied_somebody,
                  "you succeed on a Heal check to steady a dying creature"))
def i2273p1(c: Cast) -> None:
    """**The marker was false and the whole row is writable.** It said
    stabilising a dying creature "is not something the engine does, so the
    check that triggers this never happens": `actions._stabilising` offers
    it as a standard action to anybody adjacent to a dying ally, rolls
    `skills.check(world, actor, "heal", STABILISE_DC)` and lays the
    `STABLE` condition on a success. `story/run.py` rolls the same check
    after a fight. Both landed in `#1074`/`#1023`, after this note.

    **The trigger is the check, and `Window.AFTER` is what makes
    `ev.success` readable.** `SkillCheck` is announced *before* its
    modifiers are totalled -- the total and the verdict are filled in by
    the resolve callback -- so a predicate reading `success` in the
    interrupt window would be False every time. A `FREE` action's trigger
    is asked in `Window.AFTER`, which `Bus.emit` runs after the callback,
    so the verdict is final by then.

    **Who was steadied is not on the event, and is found rather than
    guessed.** Neither caller passes `target=` or `purpose=`, so
    `SkillCheck.target` is `None`; what is certain is the state at this
    moment. The check's own emit happens *before* `actions` lays the
    `STABLE` condition, so the creature is still dying and not yet steady
    -- and the action is only offered for an adjacent ally, so the pool is
    the adjacent, dying, unsteadied allies. More than one of those is a
    genuine ambiguity and `c.choose` is handed it rather than the first
    being taken silently.

    **No gate on having a surge**, and that is a reading rather than an
    oversight. `c.surge` pays nothing when there is none -- `spend_surge`
    returns False before any hit points are handed over -- and this card
    charges nothing for the attempt, so the printed "can spend a healing
    surge" is simply offered. `items/waist.i1083p1` does gate, because
    there the surge is what the item's fuel buys and a character out of
    surges would burn a stone for no hit points.

    5 hit points is the heroic printed figure; the `Level 17:` and
    `Level 27:` lines are paragon and out of scope. `c.heal` is the right
    verb for a creature below zero without help: `resolve.heal` starts the
    count at zero rather than at the deficit and revives on the way."""
    down = [
        who for who in c.allies()
        if c.adjacent(who)
        and c.is_(Condition.DYING, on=who)
        and not c.is_(Condition.STABLE, on=who)
    ]
    if not down:
        return
    who = down[0] if len(down) == 1 else c.choose(
        down, f"{c.ref}: who it steadies")
    if who is None:
        return
    c.heal(5, on=who)
    c.surge(on=who)


# -- level 8 ----------------------------------------------------------------


@power("i1388x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1388x1(c: Cast) -> None:
    """`c.forces`'s gate is handed `how`, so "any push effect you create"
    is exact and a pull or a slide is left alone."""
    c.forces(1, on=c.me, when=lambda ctx: ctx.get("how") is Forced.PUSH)


@power("i1431x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1431x1(c: Cast) -> None:
    """`DamageRolled.dtype` is writable and `deal_damage` reads it back off
    the event after the emit -- "setting `dtype` alone is the older and
    commoner sentence, *this weapon deals fire instead*" -- so retyping the
    curse's payout is a watch rather than a missing hook. The payout is a
    `DamageRolled` of its own with `detail` set to the feature's label, which
    is how it is told apart from the attack that carried it.

    Not `c.deals`: that is gated on the row being a weapon or an implement
    attack and `cf:warlock-f4` is neither, and it would recolour every blow
    rather than this one.

    The caveat `resolve` prints applies and is the card's own doing: the
    damage context was built before the retype, so a separate "+1 to your
    cold damage" rider reads the type the blow started as. Untyped is on the
    list because the card offers leaving it alone."""
    kinds = [DamageType.ACID, DamageType.COLD, DamageType.FIRE,
             DamageType.UNTYPED]

    def rolled(ev: DamageRolled) -> None:
        if ev.source != c.me or ev.detail != CURSE:
            return
        picked = c.choose(kinds, f"{c.ref}: which type the curse deals")
        if picked is not None:
            ev.dtype = picked

    c.watch(DamageRolled, rolled, until=When.ENCOUNTER, on=c.me)


#: The charges belong to the item rather than to either of its blocks, which
#: is the key convention `items/armour.i2017p1` and `items/waist.i1083p1`
#: set: `Powers.per_day` takes any key at all, and the item naming itself is
#: what makes two blocks share one pool.
_I1431_POOL = "i1431"
#: **How many the pool holds, and where the figure comes from.** It is the
#: compendium entry's own power usage header, which prints the pool and the
#: recharge together in the form every charged item uses. `game.db` carries
#: neither: `item_block.usage` for this row reads `encounter` and
#: `item.spec` for the item is its one-word Requirement, so the number is
#: unreadable from the built database and five sessions read it as absent.
#: Read out of the compendium by the session that can open one and recorded
#: in the 2026-11-19 triage; the ETL half -- three of 3,752 items print such
#: a header -- is `#1401`, and when it lands this constant should become
#: that column rather than stay a number.
_I1431_CHARGES = 5
#: What each printed step costs and buys, cheapest first, so the engine with
#: nobody playing takes the cheap one. Heroic figures: the `Level 18:` and
#: `Level 28:` lines move the die and are out of scope per the module
#: docstring.
_I1431_STEPS: tuple[tuple[int, str], ...] = ((1, "1d6"), (2, "2d6"), (5, "3d6"))


@power("i1431p1", level=8, cls=ITEM, usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ACID, Keyword.COLD, Keyword.FIRE])
def i1431p1(c: Cast) -> None:
    """Extra damage priced in charges: one buys 1d6, two buy 2d6, five buy
    3d6.

    **Re-pointed off `c.item_charges()`, whose premise was false.** It
    said "an item keeps no charge pool", and an item keeps one by naming
    itself: `Powers.per_day` is reached by `c.per_day_left` and
    `c.spend_per_day` under **any** key at all, and two rows in this tree
    are the worked precedent -- `items/armour.i2017p1` and
    `items/waist.i1083p1`, both re-pointed off this identical claim. The
    convention they set is to key on the **item** (`"i1431"`) rather than
    on the block, because the charges belong to the thing worn and not to
    either card.

    The clock is the printed one rather than a near miss. `story._rest`
    clears `Sheet.per_day` **only** on the extended fork, which is the
    cadence a charged item recharges on; the per-*encounter* store next
    door is the wrong one, since `turns.short_rest` empties
    `Powers.charges` whole and would hand the charges back after a
    breather.

    **The referral came back and the answer was the pool, so the row is
    written.** What this note said for five sessions -- *"there is no
    number here to read, and inventing a pool would be deriving the one
    figure the row turns on"* -- was true of everything an authoring
    agent can read and false of the compendium. The entry prints the pool
    and the recharge in its **power usage header**, which is where every
    charged item puts them and which the import does not carry: measured,
    `item_block.usage` for this row is `encounter` and `item.spec` for
    `i1431` is the one-word Requirement, so neither half of the header
    survives into `game.db`. `_I1431_CHARGES` holds the figure and names
    its provenance; the ETL half is `#1401`.

    **Which also settles the `defect=` question the other way**, and it
    was worth not guessing: a defect drops the **whole** `i1431` entry,
    `i1431x1` with it, and `i1431x1` is written and plays. The compendium
    has the page.

    **The per-use price and the per-day pool are two different numbers**
    and the card prints both, which is the one thing easy to conflate
    here: `5 charges` in the printed body is the price of the 3d6 step,
    not the size of the pool. They happen to be equal, so a reading that
    mixed them up would look right and would be wrong the moment the
    `Level 18:` lines or the ETL column moved one of them.

    **Only the steps the pool can still pay for are offered**, which is
    what makes a partly-spent pool behave: with two charges left the 3d6
    step is not in the list at all, rather than offered and then
    half-paid. Cheapest first, so the headless default is the cheap one
    and `i2017p1`'s reasoning carries over -- spending the lot stays
    available to whoever asks.

    *"The next attack you make this turn"* is `until=When.EOT` plus
    `once=True`, which is `powers/vampire/level_3`'s shape for the same
    sentence, and the type is a choice each use because the card offers
    three."""
    left = c.per_day_left(_I1431_POOL, _I1431_CHARGES)
    steps = [(cost, dice) for cost, dice in _I1431_STEPS if cost <= left]
    if not steps:
        return
    picked = c.choose(steps, f"{c.ref}: charges to spend", optional=True)
    if picked is None:
        return
    cost, dice = picked
    spent = 0
    while spent < cost and c.spend_per_day(_I1431_POOL, _I1431_CHARGES):
        spent += 1
    if spent < cost:
        return
    kind = c.choose([DamageType.ACID, DamageType.COLD, DamageType.FIRE],
                    f"{c.ref}: which type the extra damage is")
    if kind is None:
        return
    c.bonus("damage", 0, dice=dice, dtype=kind, on=c.me,
            until=When.EOT, once=True)


@power("i1440p1", level=8, cls=ITEM, usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POISON])
def i1440p1(c: Cast) -> None:
    """The same card as `i2452p1` two levels up and in the other type, and
    written the same way -- see it for why `through=` and `once=` are the
    two things the old marker was standing in for."""
    c.deals(DamageType.POISON, on=c.me, until=When.ENCOUNTER,
            through=Keyword.ARCANE, once=True)
    c.bonus("damage", 0, dice="1d6", dtype=DamageType.POISON, on=c.me,
            until=When.ENCOUNTER, once=True)


@power("i1441x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1441x1(c: Cast) -> None:
    """Which rest a knocked-out creature wakes after is not a fight."""


@power("i1486x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1486x1(c: Cast) -> None:
    """The escape half is `escape` rather than the two skill keys: the
    card narrows it to getting out of a grab, and raising Athletics and
    Acrobatics outright would raise every climb and tumble too.

    The grab half was marked as an ability check nothing rolls. It is an
    *attack*: `c.grab_attempt` swings Strength against Reflex with
    `as_="grab"`, and `as_` is a key the attack context carries, so the
    bonus narrows to that swing and to nothing else."""
    c.bonus("escape", 3, on=c.me, until=When.ENCOUNTER, kind="item")
    c.bonus("attack", 3, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: ctx.get("as_") == "grab")


@power("i1560p1", level=8, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.RADIANT],
       trigger="you use a divine power",
       on=Trigger(PowerUsed,
                  lambda world, me, ev: (
                      ev.actor == me and _has_keyword(ev.power, Keyword.DIVINE)),
                  "you use a divine power"))
def i1560p1(c: Cast) -> None:
    """Same shape as `i1362p1` and the same milestone clause: the branch is
    binary -- 1 extra becomes 2 "if you've reached at least one milestone
    today" -- and `_infusion` lays the 1, so that half under-pays a
    character mid-day rather than over-paying one at the start. #666 holds
    the family's reasoning and the scope call it waits on.

    **Two symbols, because this row has a second and opposite fault: it is
    over-paying.** The card ends "if the power doesn't normally deal damage,
    no extra damage is dealt", and nothing here asks. `_on_next_hit` watches
    `Hit` and fires on any blow the caster lands, so a damageless divine
    power that hits -- `p3069`, `p5330`, `p5331` -- is
    paid the 1d6 anyway. A row stronger than its card, which is the
    direction never to leave alone.

    **The gate reads both places damage comes from**, which is why it took a
    reader rather than a one-line check. This docstring used to warn that
    `get(ev.power).damage is None` "looks like the question and is not", and
    it was right: **3,518** declared rows carry `damage=None` in the header
    and deal damage in the body, `p992` among them, so a header-only gate
    would have suppressed the rider on most of the rows that should get it.
    `query.deals_damage` asks the header *or* the body and is now the
    question. 10,530 of 23,060 rows normally deal damage. #782.
    """
    _infusion(c, DamageType.RADIANT, _keyword_gate(Keyword.RADIANT))

    def extra(ev: Hit) -> None:
        # "If the power doesn't normally deal damage, no extra damage is
        # dealt" -- the card's own last sentence, which nothing asked.
        if deals_damage(ev.power):
            c.damage("1d6", dtype=DamageType.RADIANT, on=ev.target, hit=ev)

    _on_next_hit(c, extra)


#: The alchemical items `i465x1` can stow -- *"one alchemical item that
#: can be applied to a weapon (such as alchemical silver or inferno
#: oil)"*. Hand-written because **nothing declarative marks them**: all
#: six are `target=You` and `action=standard` like most of the slot, the
#: compendium prints no "coating" flag, and whether a block coats a weapon
#: lives in its body (`c.apply_poison`) rather than in its header.
#:
#: Found by reading every alchemical block that calls that verb -- six of
#: the 77 -- and `i469` is literally the first of the card's two named
#: examples, which is the check that the list is the right one.
_I465_COATINGS = ("i1403", "i1622", "i2539", "i2591", "i469", "i715")


@power("i465x1", level=8, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i465x1(c: Cast) -> None:
    """A place to keep something the engine does not carry.

    **That premise is false since `#1233` and this row is now writable.**
    The engine does carry one: `Gear.carried` holds entry refs, a dealt
    character has two, and `dsl.use` spends one when its block is used.

    What this row wants is `c.store_row(ref, by=c.ref)` over a carried
    alchemical item that can go on a weapon, and **both halves of that
    already exist** -- `c.store_row` puts a row into an object keyed by
    the holder, `c.stored_row(of=)` reads it back, and
    `feats/general_l.py` reads one and acts on it today. So neither this
    row nor `i465p1` is blocked on the engine any more.

    Left unwritten rather than guessed at: the pair wants the printed
    coating mechanism (`c.apply_poison` is what `items/alchemical.py`
    uses for *"apply this to your weapon"*), and `i465p1`'s marker is
    therefore **stale rather than correct**. Said here because the next
    author's first question is why a row with an empty body and no
    marker sits beside one that is refused. `#1233` has the measurement.

    `out_of_combat=True` stays right either way: stowing a thing is a
    line about the pack.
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
    """
    from combat_engine.engine.components import Gear as _Gear
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.dsl import entry_of as _entry_of

    gear = c.world.get(c.me, _Gear)
    powers = c.world.get(c.me, _Powers)
    if gear is None or powers is None:
        return
    for item in gear.carried:
        if item not in _I465_COATINGS:
            continue
        block = next(
            (b for b in powers.known if _entry_of(b) == item), ""
        )
        if block:
            c.store_row(block, by=_entry_of(c.ref))
            return



@power("i465p1", level=8, cls=ITEM, usage=AT_WILL, action=FREE,
       reach=PERSONAL, target=SELF)
def i465p1(c: Cast) -> None:
    """Spending the stowed alchemical item on the weapon in hand.

    **Written.** `c.use_stored` is the verb, and it did not exist:
    `c.store_row` has stored a row into an object since `#720` and
    **nothing ever fired what it stored** -- all three readers used the
    ref as a *gate*. Its docstring has the argument.

    The chain is `i465x1` stowing one of `_I465_COATINGS` off the
    character's person and this row spending it. `by=entry_of(c.ref)` is
    the item, which is the key the Property stored under -- an item's
    Power and its Property are different refs, so neither can default to
    its own.

    *"This consumes the item as usual"* needs no clause: the inner use
    goes through `dsl.use` with `spend=True`, which takes the entry out of
    `Gear.carried`. The coating itself is the stowed block's own body --
    `c.apply_poison` in `items/alchemical.py` -- so this row does not
    apply anything, it spends the row that does.

    **Nothing checks that a weapon attack is being made**, which is the
    printed Requirement and is the one clause not here. A `FREE` action
    with no declared trigger is offered on the creature's own turn, and
    the coating lasts until it is next used either way, so the printed
    timing changes nothing on this board -- said rather than left for
    somebody to find a missing gate.

    **Re-pointed off `c.alchemical()` for the reason `i476x1` carries**:
    alchemical items are declared, 75 of them, so the thing is not absent
    -- what is absent is anybody holding one to spend. `waist.i467p1` is
    the sibling card almost word for word, *"the stowed alchemical item is
    the whole benefit and there is no consumable to spend"*, and it is
    already on `c.consume_item()`.

    The old note said the Property beside this *"is correctly inert out of
    combat: `Gear.worn` holds slot names rather than refs, so there is
    nothing for it to put in the slot either."* The premise was about the
    wrong field -- the stow is `Powers.stored`, which is keyed by holder
    and has always taken a ref."""
    from combat_engine.engine.dsl import entry_of as _entry_of

    c.use_stored(by=_entry_of(c.ref))


# -- level 9 ----------------------------------------------------------------


@power("i1010x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1010x1(c: Cast) -> None:
    """The spec names the racial power, so the trigger is exact.

    Nothing carries a creature's race, but a racial trait is an ordinary
    row in `Powers.known` and `c.feat(ref, on=)` reads that -- so holding
    one of r3's traits *is* being r3. `c.is_kind("fey")` was the tempting
    answer and is the wrong one: r3's origin word is shared with r4 and
    with every other fey creature on the board."""

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me or ev.power != "p1831":
            return
        for ally in c.allies():
            if (c.race_of(on=ally) in ("r3", "r4")
                    or c.feat(R3, on=ally) or c.is_kind("elf", on=ally)):
                c.bonus("damage", 2, on=ally, until=When.EONT,
                        when=lambda ctx, foe=ev.target: ctx.get("target") == foe)

    c.watch(Hit, landed, until=When.ENCOUNTER, on=c.me)


@power("i1010p1", level=9, cls=ITEM, usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1010p1(c: Cast) -> None:
    """Both halves have verbs now: `c.expend_row` spends one of the two
    named racial powers without casting it, and `c.use_power` fires the
    third. Either is acceptable payment, so the first the bearer still
    has is taken; if neither is left the block does nothing, which is
    the Requirement the card prints.

    The ally must be of the named kind and is not the bearer, so
    `side="ally"` rather than `"team"`."""
    # Both, because either kind of ally satisfies the card: a character
    # answers `c.race_of()` and a monster of that race its own type line.
    # `c.is_kind` alone was False for every character ally. #411.
    if not any(c.race_of(on=a) == "r16" or c.is_kind("drow", on=a)
               for a in c.within(10, side="ally")):
        return
    for cost in ("p1450", "p1449"):
        if c.expend_row(cost):
            c.use_power("p1831", spend=False)
            return


@power("i1438p1", level=9, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=Melee(1), target=NO_TARGET, out_of_combat=True)
def i1438p1(c: Cast) -> None:
    """Putting an unattended object into a glove."""


@power("i1438p2", level=9, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def i1438p2(c: Cast) -> None:
    """Taking it back out again, ready to wield."""


@power("i1481p1", level=9, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(10), no_provoke=True, target=NO_TARGET, keywords=[Keyword.CONJURATION],
       )
def i1481p1(c: Cast) -> None:
    """A wall is raised and made difficult; the thorns are the gap.

    **`solid=False`, and the row shipped without it, which was stronger
    than print.** The card's whole sentence about the wall is that a
    creature *may* move through it and pays a check to do so -- so a
    creature that fails the check is the printed outcome and a creature
    that cannot try is not. `c.wall` defaults to `solid=True` and that
    puts the squares into `Grid.blocking`: measured, the shipped row made
    a 7-square wall of which a foe could enter **0**, where the card lets
    it attempt all 7. `feats/general_k` sets the same flag for the same
    reason -- "a wall that herds rather than blocks".

    `difficult=True` stays, and is **not** a printed line. It is a
    stand-in toll: the card charges a check and a restraint for pushing
    through, this charges two squares of movement for one, which is
    strictly less than print and is the weakest thing a zone can do to
    somebody crossing it. The faithful alternative is a zone that does
    nothing at all until the marker below is paid, so this is a judgement
    rather than a reading, and it is a one-word change if it is the wrong
    one.

    **Re-pointed off `c.zone_condition()`, which now exists and is the
    wrong verb for this.** That one holds a condition for exactly as long
    as the creature stands in the squares. This card prints a *toll* on
    attempting to enter -- a Strength check against a DC -- and on failing
    it a restraint that **outlives** being in the wall, ended by an escape
    check and not by stepping out. Writing it with the zone verb would give
    a creature that walks in a restraint it sheds by walking out, which is
    the opposite of the printed sentence.

    The three pieces that are missing: a gate on *attempting* to enter a
    zone's squares (`movement.may_enter` asks only about occupied squares,
    and `c.burns` is the only thing a zone does to an arrival -- damage),
    the check against a printed DC at that moment, and a restraint whose
    end condition is an escape attempt.

    A singleton: a census of every marked row whose note mentions moving
    through a wall or zone found four, and none of the other three wants
    this.

    **That used to be the reason it stayed marked, citing `#468`'s `>=3`
    threshold, and the threshold is retired.** `#468`'s own closing
    comment says so: the cut reached 62% of the rows when it was chosen
    and reaches 26% now, because the dense symbols have been cleared and
    **810 of the remaining 845 rows want exactly one symbol** -- so *"the
    ordering principle this issue supplied has been consumed by its own
    success ... finishing the rest means working the tail"*.

    So being a singleton is no longer a reason to leave this, and the
    marker means plainly what it says: owed, not out of scope. The three
    pieces above are what it is owed. #1565.

    **Written 2026-11-25, and two of the three pieces turned out not to be
    engine work at all.** The scope first derived was four files, two of
    them core; it is one engine addition and a watch.

    * **The gate on *attempting* to enter.** Not `movement.py`. The wall is
      `solid=False`, so a creature may walk into its squares and the zone
      laid over them emits `ZoneEntered`, which **431 content sites**
      already watch. A real move emits exactly one per entry, measured; an
      earlier probe that saw two had moved the creature through
      `Grid.place` and left `Zones.inside` unaware of it -- the
      `audit._stand_off` mistake one layer up.
    * **The check.** `c.ability_check(Ability.STR, 20)` -- a *Strength*
      check and not Athletics, which is what the card prints and what that
      verb exists to keep apart. `purpose="push through"` so a rule can
      tell this roll from any other the move provokes.
    * **The restraint.** The only engine piece, and **not a new `When`
      rung**, which was the first instinct and was wrong: the wall lasts to
      the end of the caster's next turn, so the restraint is bounded by the
      wall already and *"escape DC 20 ends"* is an **early out**.
      `c.condition(escape_dc=)` threads the number onto the hold, and
      `escape.fastened` reaches a hold that has one and names **no
      grabber** -- which is why this card cannot borrow the trick the six
      monster powers printing an escape-ends duration use, where a creature
      has swallowed you and `holders` finds the pair. `c.wall` returns the
      *zone*, and a `Barrier` entity stands there only when the wall has
      hit points; this one has none.

    `difficult=True` is **gone**. It was a stand-in toll -- two squares of
    movement for one, which the old note called "strictly less than print"
    and "a one-word change if it is the wrong one". The printed toll is a
    check, and charging both would charge twice for one sentence.

    **`drivers.wall_of_thorns` is two independent groups and that is a
    measurement, not tidiness.** The toll and the escape *offer* cannot be
    driven in one sequence here: reaching the victim's own turn takes five
    or more `advance` calls and the wall is one round long, so it expires
    before that creature is ever up. That is the card. So the toll is
    driven where the wall is live and the offer against a hold laid while
    the victim holds the clock."""
    zone = c.wall(8, solid=False, until=When.EONT, sustain=MINOR, height=4)

    def thorns(ev: ZoneEntered) -> None:
        if ev.zone != zone:
            return
        if c.ability_check(Ability.STR, 20, who=ev.actor, purpose="push through"):
            return
        c.condition(
            Condition.RESTRAINED, on=ev.actor, until=When.EONT, escape_dc=20,
        )

    c.sustained(zone, c.watch(ZoneEntered, thorns, until=When.EONT))


@power("i1597x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1597x1(c: Cast) -> None:
    """`c.had_advantage` reads the advantage off the blow; asking the
    board again would be too late, since a one-shot grant is spent."""

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me or not _has_keyword(ev.power, Keyword.ILLUSION):
            return
        if c.had_advantage(ev):
            c.penalty("save", 2, on=ev.target, until=When.ENCOUNTER,
                      when=saving_from_row(ev.power, c.me))

    c.watch(Hit, landed, until=When.ENCOUNTER, on=c.me)


@power("i1597p1", level=9, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you miss with an illusion attack power",
       on=Trigger(Miss,
                  lambda world, me, ev: (
                      ev.attacker == me
                      and _has_keyword(ev.power, Keyword.ILLUSION)),
                  "you miss with an illusion power", at_once=True))
def i1597p1(c: Cast) -> None:
    """"Must use the second result" is `keep="new"`."""
    c.reroll_attack(keep="new")


@power("i2573p1", level=9, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF)
def i2573p1(c: Cast) -> None:
    """`Effects.sustaining` lists what this creature is keeping going and
    `Effects.sustain` keeps one going, both without an action being
    spent -- `actions._sustaining` is only the menu that offers them. So
    the row is two lines of `c.world`, which the older claim that
    "nothing sustains one from outside" had missed."""
    held = [
        e for e in c.world.effects.sustaining(c.me) if e.sustain_cost is MINOR
    ]
    if not held:
        return
    chosen = c.choose(held, "which effect to sustain")
    if chosen is not None:
        c.world.effects.sustain(chosen)


@power("i2732x1", level=9, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2732x1(c: Cast) -> None:
    """`partial=True` is exactly "but not superior cover"."""
    c.ignore_cover(on=c.me, until=When.ENCOUNTER, partial=True,
                   when=lambda ctx: bool(ctx.get("ranged")))


#: The `Ident.ref` the placed object carries, so `i3221p2` can find the one
#: *this* row put down rather than any object in the room. Prefixed, because
#: a bare row ref in an `Ident` reads as a creature declared by that row.
_FLOATING = "scenery:i3221p1"


def _floating(world: World, eid: int) -> int | None:
    """The object `i3221p1` put down for this wearer, if it is still out.

    Matched on **both** the ident and `Scenery.by`, not either alone: the
    ident alone would find a second wearer's object in the same room, and
    `by` alone would find anything else this creature ever placed.
    """
    for obj in _scenery(world):
        named = world.get(obj, _Ident)
        thing = world.get(obj, _Scenery)
        if named is None or thing is None:
            continue
        if named.ref == _FLOATING and thing.by == eid:
            return obj
    return None


@power("i3221p1", level=9, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF)
def i3221p1(c: Cast) -> None:
    """The object lifts off and floats in a square beside you.

    **This row was `out_of_combat=True` and Camille took the flag off.**
    Asked on `#1597`, 2026-11-25:

    > *"The item in particular looks like the at will has combat
    > applications. It's possible to need to use thievery to disarm a trap
    > mid combat."*

    Which is the card's own case rather than an extension of it -- Thievery
    is one of the three things the printed Effect names you can do through
    the object.

    **The old docstring's reasoning was sound and its premise was not.** It
    read *"the printed text rules out attacking with it, which leaves
    nothing a fight can see"*, and the second clause was the mistake: the
    object itself is a thing on the board with a square, so placing it is
    visible whether or not it can attack. What was missing was a way for a
    row to put one down, and `#1594` measured that `content.terrain.put`
    already does -- mid-fight, with defences, correctly subtracted from
    `query.combatants`. The sibling note on `i2393p1` had found the same
    thing the same day.

    `solid=False` is *"the gauntlet does not occupy its square"*, which is
    the one printed line that would otherwise be wrong by default -- an
    object placed solid blocks the square it floats in, and the card says
    it does not. `Size.TINY` gives it the page-65 defences for its size
    rather than a hand-written number.

    **The return is an effect, which buys three printed lines at once.**
    The placement is wrapped in an `effects.apply` whose `on_end` despawns
    the object, so it goes away when the encounter does; `c.endable` gives
    *"if the gauntlet is adjacent to you, you can return it to your hand as
    a minor action"* -- a minor, gated on the adjacency the card asks for;
    and a `Dropped` watch gives *"if you drop below 1 hit point ... the
    floating gauntlet returns to your hand"*.

    **The two clauses this row carried markers for are built, and both
    cost less than the markers priced them at** -- the pattern six probed
    markers in a row have now shown.

    *Acting through the object* was marked *"wants a check whose origin is
    somewhere other than where the character stands, and nothing in this
    engine offers that"*. The finding was right and the conclusion was
    over-priced: the readers already existed and wanted one component.
    `c.act_from(spot)` writes `components.HandsAt`, `query.hand_squares`
    answers *"its own squares, unless something lent it one"*, and the two
    printed actions that are done with your hands -- `actions._disabling`,
    whose own note says *"the disarmer is adjacent. The printed move is
    done with your hands"*, and `actions._touching` -- measure from it
    rather than from the body. Camille named exactly this case:

    > *"It's possible to need to use thievery to disarm a trap mid
    > combat."*

    Both gates were `adjacent(world, a, b)`, which is byte-identical to
    `_near_space(squares(a), squares(b))`, so the change is a no-op for
    every creature that has not lent a hand away.

    **Deliberately not `c.cast_from`**, which borrows a square for ranged
    and area *attacks*: this card says outright *"you cannot use the
    floating gauntlet to make attacks"*, so lending it there would have
    granted the one thing the printed text forbids. That is why `HandsAt`
    is its own component beside `Senses.sight_from` rather than a third
    reader of either.

    *Moving it with a move action* -- `c.command_object(move=10,
    within=10)` writes `components.Commanded` and `actions._sending`
    offers it. Both printed numbers are carried because they are different
    limits: ten squares of travel **ending within** ten of you is a
    smaller set than either clause alone.

    The third clause, *"or remove the gauntlet that you're wearing"*, has
    **no moment**: checked 2026-11-25, there is no unequip, doff or stow
    action kind in `actions.py`, so nothing in a fight takes a worn item
    off. That is a circumstance rather than a missing row, which is the
    call `p2472`'s note already makes for its own language clause, and it
    takes no marker.

    At-will and `action=MINOR`, both printed, so the ruling in
    `content/CLAUDE.md` about an at-will being up before the fight starts
    applies to it for free.
    """
    if _floating(c.world, c.me) is not None:
        # One object off the hand at a time: the card says "one of the
        # gauntlets", and a second placement would give `_floating` two
        # answers and `i3221p2` an arbitrary one.
        return
    beside = sorted(
        sq for here in _squares_of(c.world, c.me)
        for sq in _neighbours(here)
        if c.world.grid.inside(sq)
    )
    # **A free square is preferred and an occupied one is still legal**, and
    # the card does not settle this -- it says only "a square adjacent to
    # you", and since the object does not occupy its square it can float in
    # somebody else's. What forces the preference is `i3221p2`: the wearer
    # teleports *into* that square, and a creature cannot share one, so an
    # object parked on a foe makes the daily unusable. Found by the driver
    # rule, where both its swap arms failed on one cause -- the object had
    # been placed on an occupant and the wearer then could not step in.
    #
    # The fallback keeps the at-will working when every neighbour is taken:
    # the object still floats, and only the daily is unavailable, which is
    # the printed behaviour rather than a refusal.
    spots = [sq for sq in beside if c.world.grid.occupant(sq) is None] or beside
    if not spots:
        return
    spot = c.choose(spots, f"{c.ref}: the square it floats in")
    if spot is None:
        return
    thing = _put_object(
        c.world, spot, kind="object", by=c.me, ref=_FLOATING,
        size=Size.TINY, solid=False,
    )

    # Filled in below, read by `recall`. A list because `recall` is the
    # `on_end` of the effect the two are created *after* -- and they have
    # to end with it rather than on their own `When.ENCOUNTER`, or a
    # recalled gauntlet would leave the hand lent to an empty square and
    # the object commandable after it had been despawned.
    through: list = []

    def recall() -> None:
        for eff in through:
            if eff is not None and not eff.ended:
                c.world.effects.end(eff, "returned")
        c.world.grid.lift(thing)
        c.world.despawn(thing)

    held = c.world.effects.apply(
        c.me, c.me, When.ENCOUNTER, label=f"{c.ref} floating",
        on_end=[recall], by=c.ref,
    )
    c.endable(
        held, MINOR,
        when=lambda world, who: (
            (found := _floating(world, who)) is not None
            and query.adjacent(world, who, found)
        ),
    )

    # *"While the gauntlet is floating, you can perform actions with it as
    # if your hand were still in it."* Ended by `recall` above, so the
    # hand goes back on the body and the object stops being commandable
    # the moment the gauntlet returns -- see `through`.
    through.append(c.act_from(spot))
    through.append(c.command_object(thing, move=10, within=10))

    def returns(ev: Dropped) -> None:
        if ev.actor != c.me or held is None:
            return
        c.world.effects.end(held, "returned")

    c.watch(Dropped, returns, until=When.ENCOUNTER)


@power("i3221p2", level=9, cls=ITEM, usage=DAILY, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION],
       requires=lambda world, eid: _floating(world, eid) is not None,
       requires_text="one of the objects must be floating")
def i3221p2(c: Cast) -> None:
    """Swapping places with the floating gauntlet needs the gauntlet to be
    somewhere.

    **"There is no object on the board" was too strong**, and the precise
    version is worth having: `components.Scenery` is exactly a thing on
    the map with a `Position` and no `Side`, so adjacency, line of effect
    and a teleport could all measure to it. Its only writer is
    `content.terrain.put`, which dresses a room before the fight -- **a
    row cannot put one down**, and that absence is shared:
    `c.place_scenery()` is the symbol `m4620a2`, `m5333a0` and `m6606a1`
    carry for it.

    Left on `c.floating_object()` rather than folded into that group,
    because this row needs a second thing those three do not: the
    gauntlet is placed by `i3221p1`, which is `out_of_combat=True` and
    would have to become a real combat action first. Re-pointing would
    make `todo.py` report this ready the day scenery can be placed, with
    half the work still to do -- the "twelve rows reported ready when a
    third of it landed" failure. The Requirement is the tell: this row is
    about a state the row beside it has no way to create.

    **The row beside it can create it now, so this one is written.**
    `i3221p1` places the object through `content.terrain.put` -- see its
    docstring, and `#1594` for the measurement that a row may call it
    mid-fight. The Requirement is therefore a real `requires=` reading the
    board rather than prose, which is what `requires_text` makes visible to
    the board knobs.

    **`c.swap(kind="teleport")`, and the `kind` is the whole of what this
    row needed from the engine.** `c.swap` lifts both before either lands,
    which is the "swapping positions" half and was already right; it
    hard-coded `kind="swap"`, so a printed teleport went down as a walk and
    would have been answered by anything watching for one. The parameter
    defaults to `"swap"`, so the 80 existing call sites are untouched.

    Not `c.teleport` plus a second move: a teleport that lands first and
    then moves the object has the character standing in an occupied square
    in between, and the card is one exchange."""
    thing = _floating(c.world, c.me)
    if thing is None:
        return
    c.swap(thing, kind="teleport")
    # **Lifted again, because the swap puts it back in the index.**
    # `terrain.put(solid=False)` sets `Position.square` *without* indexing
    # `grid.occupants` -- that is the whole of "the gauntlet does not
    # occupy its square" -- and `c.swap` routes through `movement.step`,
    # which places. So a swap would silently make the object solid and the
    # printed line false from the second use onward. `Grid.place` only
    # adds, so lifting is the inverse and the position survives it.
    c.world.grid.lift(thing)


# -- level 10 ---------------------------------------------------------------


@power("i1151x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i1151x1(c: Cast) -> None:
    """A thrown weapon is a *melee* weapon with a printed range --
    `chargen` deliberately leaves `Weapon.ranged` unset on one -- so the
    thing being thrown is what `c.wielding` answers for, and a bowshot is
    left out because a bow is not what is in hand to swing."""
    ranged = _reach_gate("ranged")
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: ranged(ctx) and _throwing(c))


@power("i1151p1", level=10, cls=ITEM, usage=ENCOUNTER, action=STANDARD,
       reach=Ranged(10), target=ONE_CREATURE, attack=Attack(STR, vs=AC))
def i1151p1(c: Cast) -> None:
    """Rolled here rather than through `c.basic(ranged=True)`, which asks
    for a ranged basic the wielder of a sword does not have -- the whole
    point of the row is that the melee weapon is the one being thrown.

    **Re-pointed twice, and the second marker was wrong about its own
    shape.** The first was `c.make_thrown()`, closed by `held=True` on all
    five weapon writers (#841) -- `ref=` and `group=` both name a *kind* of
    weapon and a hands-slot block has no weapon ref of its own. The second
    was `c.gains_property(until=)`, on the reading that "as if the weapon
    had the heavy thrown property" needs a duration.

    It does not. **The window is these three lines.** The card says the
    property holds for *this attack*, and this row rolls its own attack, so
    the window begins and ends inside the body -- no clock, and no `When`
    rung, which is as well since none of the eleven means "this attack"
    (`INSTANT` means resolved now and never held).

    The over-grant the old note feared was real and is why the pair is
    bracketed tightly: `i1151x1`'s `_throwing` gate and `i1756p1`'s
    `_is_thrown` both believe the word, so a sword left heavy thrown would
    pay those out for the rest of the fight. Both read it **lazily** --
    `i1151x1` gates on `when=lambda ctx: ranged(ctx) and _throwing(c)`,
    evaluated when the damage is rolled, which happens in `c.damage` below
    -- so they see it for exactly the attack the card means.

    #844, which is also where the argument against `until=` is written down
    beside `c.loses_property`."""
    c.gains_property("heavy thrown", held=True, on=c.me)
    if c.strike():
        c.damage(c.w(), c.str_mod)
    c.loses_property("heavy thrown", held=True, on=c.me)


@power("i1380p1", level=10, cls=ITEM, usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF)
def i1380p1(c: Cast) -> None:
    """The block is "this row is that other row", and `c.use_power` is
    that. p1225 picks its own square, which is the whole of it; the
    printed "cast on the gauntlets" is where the hand comes from and
    the engine has no notion of an origin for a row with no area."""
    c.use_power("p1225", spend=False)


@power("i1380p2", level=10, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with a weapon attack",
       on=Trigger(Hit, by_me, "you hit with a weapon attack", at_once=True))
def i1380p2(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None:
        c.flat(10, dtype=DamageType.RADIANT, on=foe, hit=c.trigger)


@power("i2691p1", level=10, cls=ITEM, usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.THUNDER],
       trigger="you make a melee attack",
       on=Trigger(PowerUsed,
                  lambda world, me, ev: (
                      ev.actor == me
                      and (row := get(ev.power)) is not None
                      and row.reach is not None
                      and row.reach.kind == "melee"),
                  "you make a melee attack"),
)
def i2691p1(c: Cast) -> None:
    """The standing extra lasts to the end of the next turn here, not to
    the end of the encounter, which is what this one prints.

    The milestone branch is `_infusion`'s and is shared with its four
    siblings. #666."""
    _infusion(c, DamageType.THUNDER, _reach_gate("melee"), until=When.EONT)
    _on_next_hit(
        c, lambda ev: c.damage("1d6", dtype=DamageType.THUNDER, on=ev.target))


@power("i2705x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i2705x1(c: Cast) -> None:
    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, kind="item",
            when=lambda ctx: bool(ctx.get("opportunity")))


@power("i2705p1", level=10, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an adjacent enemy hits you",
       on=Trigger(Hit, both(targets_me, by_melee), "an enemy hits you"))
def i2705p1(c: Cast) -> None:
    foe = _foe(c)
    if foe is not None and c.adjacent(foe):
        c.basic(on=foe)


@power("i3332x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3332x1(c: Cast) -> None:
    half = max(1, c.speed_of() // 2)
    c.mode("climb", half, on=c.me)
    c.mode("swim", half, on=c.me)


@power("i3460x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i3460x1(c: Cast) -> None:
    """`c.rolls_with` records the swap against the *creature* rather than
    against the row, which is the whole reason it exists -- a basic attack
    is one shared header and could not be edited for one wearer. The damage
    follows on its own: `basic._melee_basic` rolls `c.attack_mod` and not
    `c.str_mod`, precisely so a swapped ability moves both halves.

    "Once per turn" is counted off `PowerUsed`, which `dsl.use` announces
    **before** the body runs and therefore before `Attack.ability_for` is
    consulted -- so the count is already right when the swap is asked for.
    The stamp is the round plus whose turn it is, because the printed
    restriction resets on every turn and not only on the wearer's: an
    opportunity attack on somebody else's turn is a fresh one.

    Gated on Dexterity actually being the better modifier, which is what
    "you can" means for a choice nothing else in the fight turns on."""
    if c.dex_mod <= c.str_mod:
        return
    known = c.world.get(c.me, _Powers)
    basic = (known.basic if known is not None else "mba") or "mba"
    seen: list[Any] = [None, 0]

    def swung(ev: PowerUsed) -> None:
        if ev.actor != c.me or ev.power != basic:
            return
        stamp = (c.world.round, c.world.turn)
        seen[1] = seen[1] + 1 if seen[0] == stamp else 1
        seen[0] = stamp

    c.watch(PowerUsed, swung, until=When.ENCOUNTER, on=c.me,
            window=Window.BEFORE)
    c.rolls_with(basic, DEX, on=c.me, until=When.ENCOUNTER,
                 when=lambda _w, _e: seen[1] == 1)


@power("i3460p1", level=10, cls=ITEM, usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.ACID],
       trigger="you are bloodied by a melee attack, or hit while bloodied",
       on=(Trigger(Bloodied, _bloodied_by_a_foe, "an enemy bloodies you"),
           Trigger(Hit, both(targets_me, by_melee),
                   "you are hit while bloodied")))
def i3460p1(c: Cast) -> None:
    """Two printed triggers, so two declared ones. `_foe` reads
    `Bloodied.source` on the first and the attacker on the second, so both
    pay out against the creature that struck. "By a melee attack" is
    dropped on the bloodying half only -- that event carries no attack.

    **"From a melee attack" is written now.** `Bloodied` gained a `power`
    field, so the shape of the blow is askable -- and the predicate is
    `by_melee_only` rather than `by_melee`, because that one counts a close
    burst as melee and this card does not. A close attack is not a melee
    attack, and paying out on a blast would be wider than the page.
    """
    foe = _foe(c)
    if foe is not None and foe != c.me:
        c.flat(get(c.ref).level // 2, dtype=DamageType.ACID, on=foe)


@power("i520x1", level=10, cls=ITEM, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def i520x1(c: Cast) -> None:
    """One extra square to enter a square beside the wearer.

    **The marker's premise was exactly backwards.** It said difficult
    terrain "is a property of a square, not of who is next to it, so the
    clause has no shape the grid can hold" -- and an **aura** is a set of
    squares described relative to a creature, which is the shape. One
    extra square to enter is what difficult terrain costs, `Zones.refresh`
    re-centres an aura's squares as the wearer moves, and `c.aura` has
    taken `difficult=` since the parameter was threaded through.

    **The pair, not `difficult=True` alone.** `Zone.difficult` is terrain:
    it roughs the ground for everybody standing in it, so the bare flag
    would charge the wearer and the party for walking beside their own
    gloves. Labelling the going with this row's own ref and waiving that
    one label for the team is `cast.DIFFICULT_LABELS`' documented idiom
    -- twelve rows already say "difficult for everyone except us" this way
    -- and `_REF_LABEL` is why a ref is accepted where a word like "mud"
    would be. Scoped to the label rather than blanket, because
    `c.ignores_difficult_in(zone, side="team")` hands whoever stands
    inside a waiver against *all* rough ground, which would let an ally
    standing beside the wearer walk through real mud for nothing.

    **An aura 1 is "adjacent to you"**, and it follows: a snapshot of the
    eight squares would be right until the wearer moved. `f1341` works
    the same clause for a single named enemy and takes
    `c.difficult_for(zone=)` instead, because that card must leave the
    *other* enemies in its own aura on ordinary ground. This one says "an
    enemy", so the side-wide waiver is exact rather than wider than print.

    "An enemy that is pulled, pushed, or slid moves through those squares
    as normal" costs nothing to say: forced movement pays no terrain cost
    in this engine at all -- `movement.PRICED_KINDS` is walk, shift,
    charge and run -- which is why `c.ignores_difficult(when=)` refuses to
    scope a waiver to a slide: there is nothing there to waive.

    The one imprecision, said rather than hidden: the waiver is handed to
    the team as it stands when the trait arms, so an ally conjured or
    summoned later pays the extra square beside its own wearer. The
    alternative pays a wider waiver to everybody who steps in, and of the
    two this errs the way `m5808a0`'s rule asks -- weaker than the card
    rather than stronger."""
    c.aura(1, label=c.ref, on=c.me, until=When.ENCOUNTER, difficult=c.ref)
    for mate in (c.me, *c.allies()):
        c.ignores_difficult(c.ref, on=mate, until=When.ENCOUNTER)


@power("i520p1", level=10, cls=ITEM, usage=DAILY, action=STANDARD,
       reach=Ranged(10), target=ONE_CREATURE)
def i520p1(c: Cast) -> None:
    """A flat printed bonus, rolled in the body: `Attack(printed=)` would
    take the wearer's level term back out of a number that has none."""
    if c.attack(13, REF).hit:
        c.condition(Condition.RESTRAINED, until=When.SAVE_ENDS)
