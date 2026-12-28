"""Swordmage, monk, seeker and runepriest feats: the second batch.

Four short lists in one file because three of them are four or five rows
long. Two gaps run through the whole thing and neither is new:

* **The class feature that announces nothing**, which turned out to block
  far less than it looked. The swordmage's aegis punishes an attacker from
  inside a `c.watch` callback, so a feat hanging off it has nothing to
  declare a trigger *against* -- and a clause written **inside** that
  closure needs no trigger at all, which is `#550`'s convention and how
  `f1156` and `f1234` are written. The monk's feature is five declared
  rows, one per tradition, and `FLURRY` below names them -- so the monk
  feats here are held by what they do to that use, not by finding it. And
  the runepriest no longer "counts its own feats by a category the engine
  has no column for": the column was always in `game.db`,
  `c.feats(category=)` reads it, and the four rune feats at the foot of
  this file are written. #692.
* **The distance written into somebody else's body.** A teleport's range
  and the five squares `p9501` measures are constants inside those rows;
  nothing reaches in to add one.

What is new is that the swordmage's field is readable. `warding()` is
public for `p3369`'s sake and f1143 is the second row to want it, which is
why that feat is written rather than marked.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.feats.defenders import _monk_shift
from combat_engine.content.features.defenders_sa import warding
from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    FORT,
    NO_TARGET,
    PERSONAL,
    REF,
    SELF,
    WILL,
    ActionType,
    Bloodied,
    Cast,
    Condition,
    DamageType,
    Gear,
    Hit,
    Keyword,
    MoveEnd,
    PowerUsed,
    SavingThrow,
    SecondWind,
    Trigger,
    When,
    World,
    about_me,
    power,
)
from combat_engine.engine.basic import RANGED
from combat_engine.engine.dsl import get
from combat_engine.engine.events import PowerResolved
from combat_engine.engine.types import Usage

#: The five the swordmage's own damage feat names. `Keyword.FORCE` is not
#: among them, which is the one worth saying out loud: the class's signature
#: damage type is not on the printed list.
_ELEMENTAL = (
    Keyword.ACID,
    Keyword.COLD,
    Keyword.FIRE,
    Keyword.LIGHTNING,
    Keyword.THUNDER,
)


def _used(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


# -- swordmage --------------------------------------------------------------


@power("f1129", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1449 and land beside an enemy",
       on=Trigger(PowerResolved, _used("p1449"), "you use that racial power"))
def f1129(c: Cast) -> None:
    """`PowerResolved` and not `PowerUsed`: the printed condition is about
    where the teleport *ended*, and `PowerUsed` is announced above the body
    that does the moving. Whoever is adjacent once the power has resolved
    is standing beside the destination the card asks about."""
    beside = [foe for foe in c.enemies() if c.adjacent(to=foe)]
    foe = c.whom(beside, "who to swing at", to="swing", optional=True)
    if foe is not None:
        c.basic(on=foe)


@power("f1130", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1130(c: Cast) -> None:
    """The damage context carries the power's ref and nothing else about
    it, so both halves of "a swordmage power with one of these keywords"
    are read back off the header. The 11th- and 21st-level steps are
    paragon and epic and out of scope."""

    def elemental(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        return (
            p is not None
            and p.cls == "swordmage"
            and any(k in p.keywords for k in _ELEMENTAL)
        )

    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, kind="feat",
            when=elemental)


def _ensnared(c: Cast, who: int) -> bool:
    """Is that creature under *this* swordmage's p5736 aegis?

    Marks are a relation, so `c.marked` cannot tell the three aegis rows
    apart -- and the feat is about one of them. The effect the mark rides
    on is labelled with the ref that laid it, which is the only thing on
    the board that distinguishes them; `_release` in that file reads the
    same label for the same reason.
    """
    return any(
        e.source == c.me and e.label.startswith("p5736")
        for e in c.world.effects.of(who)
    )


@power("f1141", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1141(c: Cast) -> None:
    """`MoveEnd` rather than `Moved`: `kind_` is a declared field there and
    a plain attribute on the other, and the slow wants the creature where
    it landed. Which power did the hauling is not on the event, so the
    aegis label stands in for it -- nothing else teleports a creature this
    swordmage has ensnared."""
    me = c.me

    def landed(ev: MoveEnd) -> None:
        if ev.kind_ != "teleport" or ev.actor == me or not _ensnared(c, ev.actor):
            return
        c.slowed(on=ev.actor, until=When.EONT)

    c.watch(MoveEnd, landed, on=me, until=When.ENCOUNTER)


#: The field's worth with the consciousness clause taken out -- 0, 1 or 3.
#: `warding` folds that clause in and returns 0 while unconscious, which is
#: exactly the sentence `f1142` deletes, so the two-line grip rule is
#: restated here rather than asked for. `f650b` and `i3036p1` restate it
#: too, for the same reason: it is a rule, not a stored number.
def _grip(world: Any, eid: int) -> int:
    gear = world.get(eid, Gear)
    if gear is None:
        return 0
    held = gear.in_hand
    # `of_group`, not `.group ==`: `w3637` is a heavy blade by printed
    # property while its group is axe, so the group test alone refused
    # the field to a character holding one. #1222.
    if not any(w.is_light_blade or w.of_group("heavy blade") for w in held):
        return 0
    spare = len(held) == 1 and not held[0].two_handed and not gear.shield
    return 3 if spare else 1


@power("f1142", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1142(c: Cast) -> None:
    """Neither half needed what the marker named.

    The field is the grip rule and `_grip` is it; the feature's own two
    modifiers are gated on `warding`, which is 0 while unconscious, so
    the readings laid here cover exactly the span the feature drops and
    the two never both apply. `stacks=False` buckets them under this
    row's ref so +1 and +3 pick the larger rather than adding.

    "Add the bonus to the resistance" is the second half, and a gated
    `c.resist` is exactly an addition: given a `when=` it lays a modifier
    that `resolve.damage` reads on top of the flat number
    `rt:r35-t1` wrote, rather than competing with it. So
    the amount handed over is the field's own worth and the trait's
    number never has to be known -- and the two readings bucket under one
    kind, so +1 and +3 pick the larger here too.
    """
    me, world = c.me, c.world

    def wielded(size: int) -> Any:
        return lambda _ctx: _grip(world, me) >= size

    def out_cold(size: int) -> Any:
        return lambda _ctx: (
            c.is_(Condition.UNCONSCIOUS, on=me) and _grip(world, me) >= size
        )

    for size in (1, 3):
        c.bonus(AC, size, on=me, until=When.ENCOUNTER, stacks=False,
                when=out_cold(size))
        for dtype in (DamageType.NECROTIC, DamageType.RADIANT):
            c.resist(size, dtype, on=me, until=When.ENCOUNTER,
                     when=wielded(size))


@power("f1143", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1143(c: Cast) -> None:
    """An extra point on top of the field rather than a rewrite of it: the
    feature buckets its own two readings under its ref with `stacks=False`
    so the larger wins, and a third reading in the same bucket would be
    swallowed. Untyped, and gated on the field being up at all -- "the
    bonus increases" says nothing when there is no bonus."""
    me, world = c.me, c.world

    def lightly_armoured(_ctx: dict[str, Any]) -> bool:
        gear = world.get(me, Gear)
        return (
            gear is not None
            and gear.armour in ("cloth", "leather", "")
            and warding(world, me) > 0
        )

    c.bonus(AC, 1, on=me, until=When.ENCOUNTER, when=lightly_armoured)


@power("f1156", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("p3322", "p3323", "p5736"))
def f1156(c: Cast) -> None:
    """A rider on "the immediate action effect" of the aegis, and it wanted
    no event after all.

    The old marker asked for one: each of `p3322`, `p5736` and `p3323`
    rolls its punishment inside a closure the minor-action body arms, so
    nothing a feat could watch from outside is emitted. True, and beside
    the point -- a clause written *inside* that closure needs no event, and
    the creature the aegis is on is a local there. `#550`'s convention, the
    same route `f619` took into `p3323`.

    Three hosts because the card says "the immediate action effect of
    cf:swordmage-f1" and all three legs have one."""


@power("f1234", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, implemented_in=("p3323",))
def f1234(c: Cast) -> None:
    """Hangs on `p3323` softening a blow. `c.reduce` announces nothing, so
    there is no event to watch -- but the clause does not need one: written
    into the closure that calls `c.reduce`, "the same target" is the
    struck creature it already has and the printed 5/10/15 ladder is the
    reduction's own."""


def _left_me_out(c: Cast, ev: Any) -> bool:
    """A creature this swordmage has marked attacked, and left me out.

    `PowerUsed` rather than `AttackDeclared`, which is announced once per
    target: a burst that caught three allies would otherwise pay this feat
    three times for one attack. `p.attack` is what tells an attack from a
    minor-action buff; every monster row declares one.
    """
    p = get(ev.power)
    return (
        ev.actor != c.me
        and c.marked(on=ev.actor)
        and p is not None
        and p.attack is not None
        and c.me not in ev.targets
    )


@power("f2261", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2261(c: Cast) -> None:
    """Against **that** creature only. A plain "+1 bonus" with no type word
    printed in front of it, so no `kind=`."""

    def swung(ev: PowerUsed) -> None:
        if not _left_me_out(c, ev):
            return
        foe = ev.actor
        c.bonus("attack", 1, on=c.me, until=When.EONT,
                when=lambda ctx: ctx.get("target") == foe)

    c.watch(PowerUsed, swung, on=c.me, until=When.ENCOUNTER)


@power("f2262", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2262(c: Cast) -> None:
    """The same trigger as f2261 paying temporary hit points instead. The
    11th- and 21st-level steps are out of scope."""

    def swung(ev: PowerUsed) -> None:
        if _left_me_out(c, ev):
            c.temp_hp(3, on=c.me)

    c.watch(PowerUsed, swung, on=c.me, until=When.ENCOUNTER)


@power("f2263", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, dropped=("etl.paragon_path",))
def f2263(c: Cast) -> None:
    """One more square on every teleport a swordmage power grants.

    `c.extend_every` reads the squares inside `c.teleport`, so the gate
    is asked with the **moving row's own ref** -- `ctx["power"]`, which
    is `Cast.ref` at the call site. That is what makes this card sayable
    where the old ref-keyed `c.extend_move` could not: the clause names a
    class of powers and no finite list of them.

    Gated per teleport rather than checked once, for the reason `f2264`
    below gives about stances: the class of the row being used is not a
    property of the creature, so the question has to be asked each time.

    **`todo` became `dropped`.** The printed clause has two halves and
    only the paragon path half is missing -- `game.db` carries no paragon
    path, so a paragon path power's `cls` is not the swordmage line and
    cannot be recognised. The row plays, one named clause short, which is
    exactly the difference between the two markers. The class gate itself
    is a column (`requires: class swordmage`) and `chargen.meets`
    enforces it, so this body does not re-ask it."""

    def a_swordmage_power(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        return p is not None and p.cls == "swordmage"

    c.extend_every("teleport", 1, when=a_swordmage_power)


@power("f2264", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2264(c: Cast) -> None:
    """The marker this replaces said a surge consults no modifiers.
    `query.surge_value` totals `Mods` and exists precisely so that one
    `c.bonus("surge_value", n)` reaches every place a surge is cashed,
    the second wind and a natural twenty on a death save included.

    "While in a stance" is `Effects.stance_of`, whose label is the ref of
    the row that took it, so the class is read off that row's header. The
    question is asked per surge and not once: a stance is dropped by
    taking another, and the context a surge is totalled with is empty, so
    the gate goes to the board rather than to a key."""
    me, world = c.me, c.world

    def in_a_swordmage_stance(_ctx: dict[str, Any]) -> bool:
        held = world.effects.stance_of(me)
        if held is None:
            return False
        row = get(held.label)
        return row is not None and row.cls == "swordmage"

    c.bonus("surge_value", c.str_mod, on=me, until=When.ENCOUNTER,
            when=in_a_swordmage_stance)


#: The two arms the card names. The secondary end is the same weapon's
#: other blade and is held as a row of its own.
_RAISES_THE_FIELD = (
    "w3633",
    "w3668",
    "w3677",
)


@power("f2795", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("w3633",))
def f2795(c: Cast) -> None:
    """Both arms are rows in the weapon table, so the grip test is real,
    and the benefit is written the way `f1143` writes its own: an extra
    untyped point on top of the field rather than an edit of the
    feature's `stacks=False` bucket, where a third reading would be
    swallowed. Gated on the field being up at all -- "increase the AC
    bonus" says nothing where there is no bonus -- and both of these are
    two-handed, so the reading being raised is the +1."""
    me, world = c.me, c.world

    def raised(_ctx: dict[str, Any]) -> bool:
        gear = world.get(me, Gear)
        return (
            gear is not None
            and any(w.ref in _RAISES_THE_FIELD for w in gear.held)
            and warding(world, me) > 0
        )

    c.bonus(AC, 1, on=me, until=When.ENCOUNTER, when=raised)


# -- monk -------------------------------------------------------------------
#
# **The feature these hang on is five rows and all five are written.** The
# class prints one card per tradition and a monk carries whichever its
# tradition dealt, so a row about "the feature" is declared against the
# set -- which is what `powers/monk/level_6_b.py` already does, and where
# this tuple comes from.

FLURRY = ("p7448", "p11207", "p13123", "p16131", "p16132")

_USED_FLURRY = "you use your class's level 0 feature row"


#: The racial free action `f3326` pairs the flurry with.
_FURIOUS = "p6189"


def _used_paired(world, me: int, ev: PowerUsed) -> bool:  # noqa: ANN001
    return ev.actor == me and (ev.power == _FURIOUS or ev.power in FLURRY)


def _used_my_flurry(world, me: int, ev: PowerUsed) -> bool:  # noqa: ANN001
    return ev.actor == me and ev.power in FLURRY


@power("f3171", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("p7448", "p11207", "p13123", "p16131", "p16132"))
def f3171(c: Cast) -> None:
    """**Written into the five flurries, so this row is a pointer.** The card
    names the *feature*, and a monk holds whichever of the five its tradition
    granted -- `c.flurry_of_blows` is the verb for that -- so the clause lives
    in `powers/monk/level_0.py::_forgo_for_necrotic`, behind `c.feat("f3171")`
    in each body. Five is a finite list, which is the rule in
    `content/CLAUDE.md`; the `c.pre_empt` route is for a feat naming a class
    of powers with no list to edit.

    **The premise that held this was false.** The note here said "a row
    cannot decline its own damage". `c.strike()` rolls and does not pay --
    the body pays, and these five pay with `c.flat` -- so declining is not
    calling it. There was no verb to wait for. #780.

    The other half was already writable and the old note said so:
    `c.resistances` reads what is standing and a negative `c.resist` takes
    that much away. The amount matters, because "negate" removes what is
    there rather than imposing a floor.

    Only the damage is given up. Three of the five also shift, pull, slide,
    slow or bar a shift, and the card forgoes "dealing damage" and nothing
    else."""


@power("f3205", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger=_USED_FLURRY,
       on=Trigger(PowerUsed, _used_my_flurry, _USED_FLURRY))
def f3205(c: Cast) -> None:
    """`c.flat` and not a damage bonus: two points that arrive whatever
    the feature rolls, and a modifier on "damage" would also be picked up
    by every other attack in the turn.

    `PowerUsed` is announced before the body runs, and that is safe here
    -- targets are chosen first, so `ev.targets` is trustworthy, and
    nothing about the feature's own damage is read. At heroic the card
    has one target; "one of the power's targets" takes the first of
    however many there are.
    """
    aimed = [t for t in (getattr(c.trigger, "targets", ()) or ()) if t is not None]
    if aimed:
        c.flat(2, on=aimed[0])


def _my_daily_power(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    p = get(ev.power)
    return (
        ev.actor == me
        and p is not None
        and p.usage is Usage.DAILY
        and p.attack is not None
    )


@power("f3282", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit an enemy with a daily attack power",
       on=Trigger(PowerResolved, _my_daily_power, "you use a daily attack"))
def f3282(c: Cast) -> None:
    """`PowerResolved` and not `Hit`, and the branch is the whole reason:
    "if the attack already slows the enemy" is only true once the power's
    own rider has landed, and a `Hit` reaction runs before the body that
    lays it. The resolved event also carries every roll the use made, so
    the creatures that were *hit* can be told from the ones aimed at."""
    for roll in getattr(c.trigger, "rolls", ()):
        foe = roll.target
        if not roll.hit or not foe:
            continue
        if c.is_(Condition.SLOWED, on=foe):
            c.slide(2, on=foe)
        else:
            c.condition(Condition.SLOWED, on=foe, until=When.SAVE_ENDS)


@power("f3287", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3287(c: Cast) -> None:
    """`query.speed` totals modifiers to "speed", so this is one line. The
    11th-level step is paragon."""
    c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f3293", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3293(c: Cast) -> None:
    """Every damage roll: no weapon, keyword or reach narrowing is
    printed, so none is written."""
    c.bonus("damage", c.wis_mod, on=c.me, until=When.EONT)


@power("f3298", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3298(c: Cast) -> None:
    """"A weapon other than your `w3678`" is readable: the
    chassis deals that one as `w:unarmed` with a group of its own, so the
    test is a held weapon that is neither it nor an implement. Asked per
    roll rather than once, because the grip changes mid-fight."""
    me, world = c.me, c.world

    def armed_and_unarmoured(_ctx: dict[str, Any]) -> bool:
        gear = world.get(me, Gear)
        if gear is None or gear.shield or gear.armour not in ("cloth", ""):
            return False
        return any(w.group not in ("unarmed", "implement") for w in gear.held)

    c.bonus(AC, 1, on=me, until=When.ENCOUNTER, when=armed_and_unarmoured)


def _my_prone_save(world: World, me: int, ev: Any) -> bool:
    """`f3318`'s moment: a throw this character makes to avoid falling prone.

    Reads `SavingThrow.conditions`, which is declared since `#1391` and is
    the whole reason this row could not be written. The twelve fields before
    it were `seq`, `depth`, `cancelled`, `reason`, `actor`, `against`,
    `natural`, `bonus`, `saved`, `when_`, `granted_via` and `keywords` --
    `against` is `str(eff)`, a display string, so which save this was could
    not be asked.

    **Not gated on `saved`**, because the card is not: *"when you make a
    save to avoid being knocked prone"* pays on the attempt. The shift is
    worth having either way -- a failed save leaves the character prone and
    a successful one does not, and neither is what the sentence turns on.

    **A plain `(world, me, ev)` predicate and not a closure factory.**
    `triggers._answers` calls `t.when(self.world, eid, ev)`, so a factory
    raises `TypeError` on the first saving throw in the fight rather than
    failing a gate -- which is how the first draft of this was caught.
    `items.arms._my_save_against_hold` is the same shape and was the
    precedent to have copied.
    """
    return (getattr(ev, "actor", None) == me
            and Condition.PRONE in getattr(ev, "conditions", ()))


@power("f3318", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you make a saving throw to avoid being knocked prone",
       on=Trigger(SavingThrow, _my_prone_save,
                  "you save against being knocked prone"))
def f3318(c: Cast) -> None:
    """*"When you make a save to avoid being knocked prone, you can also
    shift a number of squares equal to your Wisdom modifier as a free
    action."*

    **`AT_WILL` and not `ENCOUNTER`, which the marked version carried.** The
    card prints no once-per-encounter limit, and a declared trigger is the
    case where the difference is real rather than cosmetic:
    `turns.arm_traits` skips a row with an `on=`, so the usage is not spent
    by the arming and `ENCOUNTER` would genuinely mean once a fight. See
    `content/CLAUDE.md`, which names this as the silent narrowing.

    The marker was `c.on_save()` and the gap was a **field, not a verb** --
    the hook already existed, declared by `items.arms.i3556p1`, and the
    predicate had nothing to look at. `SavingThrow.conditions` is the fix
    and the row's own previous docstring had diagnosed it correctly.

    **The raiser had to be told too**, which is the half a field alone does
    not buy. A save-ends throw reads its conditions off the effect it is
    ending, but this throw happens *before* the prone lands -- it is the
    `bare=True` branch -- so `c.save` grew an `avoiding=` and
    `monsters/level_10/soldiers_sa._saves_off_prone` passes
    `avoiding=(Condition.PRONE,)`. That helper used to spell the word into
    the label by hand as `against=f"{c.ref} prone"`, which no gate could
    read.

    One correction to that old note: it said this *"owes a `replay`
    re-record because `SavingThrow` is in `wire()`"*. It does not. A fixture
    records an event's repr and a repr omits a field still holding its
    default, so the 38 `SavingThrow` lines across the eight fixtures are
    byte-identical. Un-refusing the feat moves the chargen draw, which is a
    different reason to expect one. #1391."""
    c.shift(c.wis_mod)


def _flurry_with_a_sling(c: Cast, ref: str) -> Callable[[dict[str, Any]], bool]:
    """`f3319`'s gate: this one flurry, while a sling is in hand.

    `dsl._stretched` is handed a `ctx` carrying the row being measured, so
    the ref test is what keeps the stretch off the monk's other melee
    lines. The hand is read off the world rather than out of the `ctx`
    because the two call sites supply different keys -- `dsl.area` passes
    `{"power", "range_kind"}` and `_reach_of` adds `"weapon"` -- and
    because a sling can be put away mid-fight.

    A group and not a ref: a sling *is* one of the printed weapon groups,
    unlike the sickle `f3702` has to name by ref.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("power") == ref and c.wielding("sling")

    return gate


@power("f3319", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3319(c: Cast) -> None:
    """*"When you use your flurry and you have a sling in hand, you can
    replace one normal target of that power with one creature within 10
    squares of you. This does not provoke opportunity attacks."*

    **Written as a reach, because the target line it was going to edit has
    exactly one entry.** All five of `monk.level_0.FLURRIES` are
    `target=ONE_CREATURE` on a fixed melee line, so *"replace one normal
    target with one creature within 10 squares"* is not a list edit at all
    -- it is **this use reaching ten**. The set before and the set after
    differ in nothing but how far the one target may stand, and that is a
    number `Mods` already carries.

    `dsl._reach_of` folds a `"reach"` stretch into a fixed-number melee
    line, and `dsl._stretched`'s `ctx` carries the row being measured --
    so the widening is gated to the five refs rather than lengthening
    every melee line the monk has. `feats/barbarian.py`'s `f1010` is the
    written precedent for narrowing such a modifier to one named row, and
    its own note is the ruling: *"`c.bonus` has always taken a gate"*.

    **Per ref and not a flat +9**, because `p16132` prints `Melee(2)`: the
    card says ten squares, so each entry is `10 - <that row's printed
    reach>` and all five come out at ten rather than four at ten and one
    at eleven. Read off the header at arming, since the printed number is
    data.

    **Asked per read.** The sling can leave the monk's hand mid-fight and
    `dsl._reach_of` is consulted every time the reach is measured -- by the
    targeting, by `_within_reach` and by the three policy readers, which
    `_reach_of`'s own note says is the point of computing the stretch in
    one place.

    **The old symbol named a window that this spelling does not need**, and
    its diagnosis was accurate: `c.add_target` and `c.drop_target` both
    reach the power running *below* the caller through `dsl.running_below`,
    and `dsl.use` pushes the cast onto `world.running` after it announces
    `PowerUsed` -- so a handler on that event, the one moment between the
    targets being chosen and the list being walked, cannot reach the cast
    whose list it must edit. True, probed, and not load-bearing once the
    clause stops being a list edit.

    **No marker, and the two things that look like residues are not.**

    * **The printed "you can" becomes always-on, and that is faithful.** A
      reach is an option set rather than an action: reaching ten includes
      reaching one, so the decider gets exactly the choice the card offers
      and takes the better target. There is no second branch for a
      `c.choose` to put, only a nearer target it may still pick.
    * **"This does not provoke opportunity attacks" is already true.**
      `Power.provokes_on` opens the window for `ranged`, `area_burst` and
      `wall` and nothing else, so a melee line reaching ten squares never
      provokes -- the clause is honoured by construction and there is no
      gap to name.

    **And the stretch does not leak into the threat zone**, which is the
    one thing a bare `"reach"` bonus could have got wrong. `movement._threat`
    is the only other reader of the key and it is doubly closed here: it
    consults `"reach"` only for a creature carrying `threatening_reach`,
    which nothing sets, and the `ctx` it passes is
    `{"attacker", "target"}` with no `"power"` -- so the gate above answers
    False there whatever happens to that flag. 4e's printed rule is that
    reach does not threaten, and this clause does not make it."""
    from combat_engine.content.powers.monk.level_0 import FLURRIES

    me = c.me
    for ref in FLURRIES:
        row = get(ref)
        if row is None or row.reach is None:
            continue
        further = 10 - row.reach.size
        if further <= 0:
            continue
        c.bonus("reach", further, on=me, until=When.ENCOUNTER,
                when=_flurry_with_a_sling(c, ref))


@power("f3320", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3320(c: Cast) -> None:
    """"When you use a c362 power or monk paragon path power to shift 3 or
    more squares, you can shift through enemies' spaces."

    **Written on `c.may_enter(when=)`.** The marker's diagnosis was exact
    and is worth keeping: the row makes no call to pass an argument to,
    there is no finite list of bodies to edit because `c362` is a whole
    class, and the gate's context "carries `mover` and `occupant` and
    nothing about the move: not its kind, not the row that called for it,
    not how far it is going", while this card narrows on all three.

    It carries all three now. `movement.reachable` already took `kind`
    and owns the distance as its own budget; `by` is threaded from
    `c.shift`, which knows the row. So the three clauses are three terms
    of one predicate, and `_monk_shift(least=3)` is shared with `f3116`.

    **Not written as `c.may_enter(side="enemy")` with the narrowing
    dropped**, which the marker also called out: that is standing
    permission to walk through every enemy all fight, on any move,
    strictly better than the card.

    The paragon half costs nothing to say and is said by the same test:
    `Power.cls` is `monk` for a monk paragon path row too, and the
    project stops at 10 so none is dealt anyway.
    """
    c.may_enter(side="enemy", on=c.me, until=When.ENCOUNTER,
                when=lambda ctx: _monk_shift(ctx, least=3))


@power("f3326", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p6189 or your class's level 0 feature row",
       on=Trigger(PowerUsed, _used_paired, "you use one of the pair"))
def f3326(c: Cast) -> None:
    """Both halves have to fire off **one** hit, and the event says which
    hit each answered, so "the same hit" is an identity test.

    Declared on either of the pair rather than on one of them, because
    the order they answer a blow in is not fixed and only the second can
    see the first in the log. That is also what keeps it to one payout:
    exactly one of the two firings finds the other already there.
    """
    ev = c.trigger
    hit = getattr(ev, "trigger", None)
    if hit is None:
        return
    want = FLURRY if ev.power == _FURIOUS else (_FURIOUS,)
    other = next(
        (e for e in c.world.bus.log
         if isinstance(e, PowerUsed) and e.actor == c.me and e.power in want
         and getattr(e, "trigger", None) is hit),
        None,
    )
    if other is None:
        return
    flurry = ev if ev.power in FLURRY else other
    foe = c.whom(flurry.targets, "who is hurt more", to="harm", hp=c.str_mod)
    if foe is not None:
        c.flat(c.str_mod, on=foe)


def _crit_unarmed(world: Any, me: int, ev: Any) -> bool:
    """A critical of mine with the chassis's own `w:unarmed`.

    `Hit.critical` is a field; the weapon comes off `Gear.main`, which is
    what the unarmed strike is held as when nothing else is.
    """
    from combat_engine.engine.components import Gear

    if ev.attacker != me or not ev.critical:
        return False
    gear = world.get(me, Gear)
    return gear is not None and gear.main is not None and gear.main.group == "unarmed"


@power("f3327", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit with your w3678",
       on=Trigger(Hit, _crit_unarmed, "a critical hit with an unarmed strike", at_once=True))
def f3327(c: Cast) -> None:
    """The payout is the target's own resistance taken away rather than
    one attacker walking through it, which is what the card says: it
    loses it, for everybody, until the end of your next turn.
    `c.resistances` reads what is standing and a negative `c.resist` is
    the one arithmetic case left in it, so the hold puts back exactly
    what this took when it ends.

    AT_WILL because a triggered `action=NONE` row spends a use every
    firing and the card prints no limit."""
    foe = c.trigger.target
    for dtype, amount in c.resistances(on=foe).items():
        c.resist(-amount, dtype, on=foe, until=When.EONT)


@power("f3401", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, implemented_in=("p7448", "p11207",
                                                   "p13123", "p16131",
                                                   "p16132"))
def f3401(c: Cast) -> None:
    """Trades the feature's normal effect for a penalty on the target.

    **Written, into the five flurries.** This row's own note worked out
    both halves and then said the helper was *"not written here"*;
    `monk.level_0._forgo_for_attack_penalty` is it, a sibling of
    `_forgo_for_necrotic` that `#780` built for `f3171`.

    **The structural difference between the two is the printed word.**
    `f3171` gives up *"dealing damage"*, so it gates one line and the
    shift, pull, slide and slow of three flurries stand. This gives up
    *"the normal effect"* -- the whole of what the power does -- so the
    body returns, and it is checked first, because a trade that forgoes
    everything cannot be followed by one that forgoes part of it.

    `implemented_in=` rather than a body: `content/CLAUDE.md`'s rule is
    that a feat naming one power writes its clause into that power and
    stays declared as a pointer, and `audit.py` buckets such a row
    separately rather than firing it. Five refs because the feature is
    `monk.level_0.FLURRIES`, the canonical list the stale symbol claimed
    was missing.

    **`spec.power_ref()` is stale on both of its claims and the row is
    writable.** The ref was never missing: the feature is the five rows
    `monk.level_0.FLURRIES` names, which is the canonical list. And
    "nothing suppresses the effect of a row that is being used" stopped
    being true with #780 -- `monk.level_0._forgo_for_necrotic` is `f3171`'s
    trade, written into all five flurry bodies behind `c.feat` and driven
    by `drivers.a_flurry_traded_for_a_resistance`.

    **What it wants is a sibling of that helper, and it is not written
    here.** Five is a finite list, so `content/CLAUDE.md`'s rule puts the
    clause in each of the five bodies rather than on `c.pre_empt` -- and
    `c.pre_empt` could not reach them anyway, since it only fires for a row
    whose own body calls `c.instead_of`, which none of the five does. So
    the edit is in `powers/monk/level_0.py`, which this wave did not own.

    Two things for whoever writes it, both learned the expensive way by the
    helper next door:

    * **The whole effect goes, not the damage line.** `f3171` gives up
      "dealing damage" and `_forgo_for_necrotic` is therefore a gate on one
      `c.flat`; this card gives up "the normal effect", so it is an early
      return and three of the five lose their shift, pull or slow with it.
    * **It collides with `f3171` and nothing stops that.** This row carries
      a bracketed `feat.category` -- the one `f3396` heads -- and `f3171`
      carries none, so by the one-per-category rule a character may hold
      both and be offered both trades on one flurry, and the effect can
      only be given up once. The two choices have to be one question, and
      neither `c.choose` call knows about the other."""


# -- seeker -----------------------------------------------------------------


@power("f1816", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you are bloodied by an attack",
       on=Trigger(Bloodied, about_me, "you are bloodied"))
def f1816(c: Cast) -> None:
    """`Bloodied` names its subject `actor`, so `about_me` is right here
    where it is wrong on a condition. "By any attack" is not narrowed:
    the event is emitted from damage and carries no source, and a seeker
    bloodied by its own ongoing burn is the only false positive."""
    c.shift(1)


@power("f1817", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, implemented_in=("p9501",))
def f1817(c: Cast) -> None:
    """Widens the ring p9501 picks its second target out of, from 5 to 10.

    **Written into `p9501`, not laid from here.** The old marker wanted
    something that could "rewrite the distance one named row measures",
    which was a true description of a facility that should not exist: the
    five squares are a literal in that row's body, and the row holding the
    literal is the one that can ask. `p9501` reads `c.feat("f1817")` and
    picks its ring. #550, and `p704` is the worked example.

    The row stays declared as a pointer so the feat is drawable and
    `audit.py` buckets it by `implemented_in=` rather than reporting it
    silent."""


#: The two rows the class-page bond hands over, one per leg. Named here
#: rather than guessed at because `controllers_sd` already pairs them with
#: `cf:seeker-f1`, and a seeker has used at most one of the two.
_BOND_ROWS = ("p9500", "p11462")


@power("f1818", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="the first time you are bloodied in an encounter",
       on=Trigger(Bloodied, about_me, "you are bloodied"))
def f1818(c: Cast) -> None:
    """"The first time" is the row's own `usage`: an encounter power with
    one use cannot answer the trigger twice, so no latch is needed.
    `c.restore_use` returns False when the row was not spent, which is the
    printed "if it is expended" -- so the pair is walked until one takes."""
    for ref in _BOND_ROWS:
        if c.restore_use(ref, on=c.me):
            return


@power("f2601", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p9501",
       on=Trigger(PowerUsed, _used("p9501"), "you use that power"))
def f2601(c: Cast) -> None:
    """`PowerUsed` is announced before the body runs, which is exactly
    what this needs: the modifier has to be standing before p9501 grants
    its swing. Gated on the granted row so it does not also cover the
    seeker's next attack this turn, and `partial=True` is the narrower
    line -- superior cover and total concealment still count."""
    c.ignore_cover(on=c.me, until=When.EOT, partial=True,
                   when=lambda ctx: ctx.get("power") == RANGED)


@power("f2619", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f2619(c: Cast) -> None:
    """"All defenses" is the four of them, and the card prints no type
    word in front of the bonus, so it is untyped."""
    mate = c.choose([a for a in c.allies() if c.adjacent(a)])
    if mate is None:
        return
    for what in (AC, FORT, REF, WILL):
        c.bonus(what, 2, on=mate, until=When.SONT)


# -- runepriest -------------------------------------------------------------


@power("f2613", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2613(c: Cast) -> None:
    """A feat bonus to two social checks, the size of it being how many rune
    feats you have.

    **The count is `c.feats(category=)` and it exists now** -- #692, written
    against the spelling these four rows had already agreed on. It reads
    `feat.category` out of the built database, so "how many of this
    character's feats are of that category" is one question and not a
    hand-kept list that would go stale the moment the ETL parsed one more
    feat.

    `AT_WILL`, not the `ENCOUNTER` this header carried while it was marked
    -- **and the earlier claim that `ENCOUNTER` was *wrong* here was too
    strong.** `content/CLAUDE.md` measured it: 2,326 rows are `action=NONE`
    with `usage=ENCOUNTER` and no declared trigger, which is the tree's
    majority, and on a row with no trigger `arm_traits` spends the use
    *after* the trait has done its work, so either value plays identically.
    `AT_WILL` is the *preferable* one, because it cannot become wrong the
    day the row grows a trigger. `f2614` below is where it stops being a
    preference: that row does have a trigger, and `ENCOUNTER` there would
    be a once-per-fight limit its card does not print.

    **This feat counts itself**, which is the printed reading: a character
    holding only this one has one rune feat and a +1. So no zero guard --
    `n` is never 0 on a character who has the row."""
    n = len(c.feats(category="Rune"))
    c.bonus("skill:bluff", n, on=c.me, until=When.ENCOUNTER, kind="feat")
    c.bonus("skill:diplomacy", n, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f2614", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p11353",
       on=Trigger(PowerUsed, _used("p11353"), "you use p11353"))
def f2614(c: Cast) -> None:
    """Temporary hit points riding on the class feature's target.

    `PowerUsed` rather than `PowerResolved`, and the difference is real
    here: `p11353` heals only if the ally agrees to spend a surge, and this
    clause is not conditional on the healing -- the card says *the target*
    gains them, not *the healed target*. `PowerUsed` is announced with the
    targets already picked and before the body runs, so `c.trigger.targets`
    is the ally either way. `f2143` in `ardent_b.py` makes the same choice
    for the same reason.

    `AT_WILL`, and here that is not a preference. A declared trigger means
    `arm_traits` deliberately leaves the row alone and it fires on its
    trigger instead -- so `ENCOUNTER` would be a once-per-fight limit, and
    the card prints none: the rider applies to every use of a feature that
    already limits itself."""
    n = len(c.feats(category="Rune"))
    for who in c.trigger.targets:
        c.temp_hp(n, on=who)


@power("f2615", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="the first time you are bloodied during an encounter",
       on=Trigger(Bloodied, about_me, "you are bloodied"))
def f2615(c: Cast) -> None:
    """*"The first time"* is carried by `ENCOUNTER`, not by a counter in
    the body: a once-per-encounter triggered row answers its trigger once
    and is spent, which is the same bargain `f1818` above makes, in this
    file, against this event.

    The card prints no type word in front of the bonus, so it is untyped.
    `When.EONT` is the printed duration."""
    n = len(c.feats(category="Rune"))
    c.bonus("damage", n, on=c.me, until=When.EONT, kind="untyped")


@power("f2616", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2616(c: Cast) -> None:
    """The other pair of skills, on the same terms as f2613.

    **`out_of_combat=True` came off it.** One of these two skills is rolled
    in a fight: `escape.py` maps athletics to a Fortitude defence, so the
    bonus is spent every time this character tries to get out of a grab.
    Endurance is the half that never comes up, and half a clause mattering
    is not a row with no combat meaning."""
    n = len(c.feats(category="Rune"))
    c.bonus("skill:athletics", n, on=c.me, until=When.ENCOUNTER, kind="feat")
    c.bonus("skill:endurance", n, on=c.me, until=When.ENCOUNTER, kind="feat")
