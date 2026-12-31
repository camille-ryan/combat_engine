"""The striker class-page features nothing in the tree recorded at all.

Five classes here, and each one is a feature that had no implementation, no
`Feature` power row and no `docs/blocked.json` entry -- so nothing anywhere
counted it as absent and every class read as finished. They are written from
the imported class pages, which `scripts/spec.py --class <name> --features`
prints for the first time.

Three shapes recur:

* **Armour as a gate.** Three of the eight classes pay a standing defence
  bonus for wearing little or nothing. `chargen.defences` works out the
  armour's own contribution and knows nothing about class features, so each
  of these is a real number the character was missing.
* **A fork read off the secondary ability.** `chargen.BUILDS` derives a
  leg per secondary for the classes phase C brought in, and the printed
  fork for the assassin and the monk *is* a choice of which secondary the
  class leans on -- each option's benefit reads the ability its leg is
  named for. The avenger's legs are hand-written and named, and the same
  correspondence picks which named leg each option is. It is a judgement
  either way, recorded in each docstring.
* **"You gain <power>".** `chargen.loadout` deals every level-0 row of a
  class, so the grant is a no-op and only the exclusivity is worth saying.
  Where the printed page does not say which option a leg took, nothing is
  taken away -- see `cf:barbarian-f1` and `docs/blocked.json`.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.builds import on_leg

#: The label `p12660` lays its aura under, imported rather than repeated.
#: Two berserker rows ask about that aura -- `-f0` ends it and `-f2` reads
#: it live -- and a copy of the string here would go stale the day the
#: fighter's row renames it.
from combat_engine.content.powers.fighter.level_0 import AURA as DEFENDER_AURA
from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    FORT,
    NO_TARGET,
    PERSONAL,
    REF,
    WILL,
    ActionType,
    Cast,
    DamageType,
    Gear,
    Keyword,
    When,
    distance,
    get,
    power,
)
from combat_engine.engine.basic import MELEE
from combat_engine.engine.ecs import World
from combat_engine.engine.events import (
    AttackDeclared,
    Dropped,
    Hit,
    Moved,
    ShortRested,
    TurnEnd,
)
from combat_engine.engine.query import distance_between, feats_of, on_build, swung, team

#: The armours "while you are not wearing heavy armor" rules out. Named
#: rather than inverted from `chargen.LIGHT`, because that is the printed
#: wording and the two lists are maintained on different pages.
HEAVY = ("chain", "scale", "plate")

#: "While you are wearing cloth armor or no armor": the empty string is what
#: a creature with no `Gear` armour field set is wearing.
BARE = ("", "cloth")

#: The `Moved.kind_` words that are somebody else doing the moving. A
#: teleport is not here: a creature that teleports away did it itself.
FORCED = ("push", "pull", "slide")


def _in_a_robe(c: Cast) -> bool:
    """"Wearing cloth armor or no armor and not using a shield"."""
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return True
    return not gear.shield and gear.armour in BARE


def _tier(level: int) -> int:
    """0, 1 or 2 -- the step every one of these ladders climbs at 11 and 21."""
    return (level >= 11) + (level >= 21)


# --------------------------------------------------------------- barbarian


@power(
    "cf:barbarian-f0",
    level=0,
    cls="barbarian",
    # A trait: it is simply true of a barbarian who is not in heavy plate,
    # and `Encounter._arm_traits` turns it on when the fight starts.
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def barbarian_agility(c: Cast) -> None:
    """Out of heavy armour, a barbarian is harder to hit and harder to catch.

    Two bonuses rather than one, because AC and Reflex are separate keys and
    a single call would have paid only one of them. Untyped: the card prints
    no type word, and `c.bonus` unspecified is untyped anyway -- it is
    written out because the other half of the pair is, and a reader
    comparing the two should not have to check.

    The armour is read once, when the trait arms. Nothing in a fight changes
    what a character is wearing, so a gate re-asked on every roll would cost
    the same answer every time.
    """
    gear = c.world.get(c.me, Gear)
    if gear is not None and gear.armour in HEAVY:
        return
    step = 1 + _tier(c.level)
    c.bonus(AC, step, until=When.ENCOUNTER, on=c.me, kind="untyped")
    c.bonus(REF, step, until=When.ENCOUNTER, on=c.me, kind="untyped")


#: The row the one printed option of the barbarian's fork hands over: the
#: free action, on dropping an enemy, whose whole Effect is a charge.
_RAGEBLOOD_ROW = "p4809"


@power(
    "cf:barbarian-f1",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def barbarian_might(c: Cast) -> None:
    """The class's fork, of which the compendium imported exactly one option.

    That option is a granted row and a rider. The row is the free action
    that charges when an enemy goes down -- `chargen.loadout` has already
    dealt it, so `c.grant_row` returns `None` and the sentence is only worth
    writing on the *other* leg, which loses it. The rider is the half with
    content: vitality off every kill.

    **The other three options are not taken away from this leg**, and that
    is deliberate rather than an oversight. Four rows on this class answer
    the same printed trigger and are plainly the four options' granted
    powers, but only one option's text is on the imported page, so which of
    the remaining three belongs to the other leg cannot be said. Forbidding
    all three here would take three working rows off the board to express
    half a sentence. `docs/blocked.json` carries it.
    """
    me = c.me
    if not c.build("rageblood"):
        # `c.forbid` follows `c.target` and a trait has none.
        c.forbid(_RAGEBLOOD_ROW, until=When.ENCOUNTER, on=me)
        return
    c.grant_row(_RAGEBLOOD_ROW)


@power(
    "cf:barbarian-f1s0",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("rageblood"),
    requires_text="needs the option this belongs to",
)
def barbarian_might_rageblood(c: Cast) -> None:
    """Vitality off every kill: the one printed option's own rider.

    **The clause is unchanged and only its home moved.** It was written
    into `cf:barbarian-f1`'s `rageblood` branch and played correctly from
    there; what this row adds is that the printed option is a row, like
    the fork's other three, so the parent is left saying only which
    option the character has.

    **It buys nothing for the feats, and `#1656` said it would.** That
    issue held that an undeclared arm made its feats undealable;
    `chargen.spawn`'s pre-feat option pass supplies the arm ref with or
    without a declared row, which is what `drivers.leg_feat_dealable`
    asserts -- `f1009`, one of this option's own five, is in its `FIVE`
    and was passing before this change.

    The split follows the invoker's covenants: the parent says **which**
    option the character has -- granting the free-action row on this leg
    and forbidding it on the others, which is the exclusivity only a
    parent can express -- and the option says what it *does*.

    `ev.source` is who dealt the killing blow and `ev.actor` is who
    dropped, so both tests are the printed *"when you drop an enemy"*:
    mine, and not mine.
    """
    me = c.me
    amount = c.con_mod + 5 * _tier(c.level)

    def on_drop(ev: Dropped) -> None:
        if ev.source != me or ev.actor == me:
            return
        if team(c.world, ev.actor) is team(c.world, me):
            return
        c.temp_hp(amount, on=me)

    c.watch(Dropped, on_drop, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:barbarian-f3",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def barbarian_rampage(c: Cast) -> None:
    """A critical hit with one of this class's attacks buys a free swing.

    `Hit.critical` is a declared field, so the condition is read off the
    event rather than asked of the result afterwards. The row that caused it
    has to be one of this class's -- which keeps the free swing from
    triggering itself, since a basic attack is classless.

    "You do not have to attack the same target": the choice is offered over
    everyone in reach, and declining is one of the answers, because the card
    says *can*. Once a round, latched before the swing is made so a critical
    basic attack cannot re-enter.
    """
    me = c.me
    paid: dict[int, int] = {}

    def on_hit(ev: Hit) -> None:
        if ev.attacker != me or not ev.critical:
            return
        declared = get(ev.power)
        if declared is None or declared.cls != "barbarian" or not declared.is_attack:
            return
        if paid.get(me) == c.world.round:
            return
        rage = c.world.effects.stance_of(me)
        if rage is not None and rage.by == "p9570":
            # "Shift a number of squares equal to your Dexterity modifier and then make a
            # melee basic attack against each enemy adjacent to you, instead."
            paid[me] = c.world.round
            near = min(c.enemies(), key=lambda foe: distance_between(c.world, me, foe),
                       default=None)
            if c.dex_mod > 0 and c.may("shift first"):
                c.shift(c.dex_mod, toward=near)
            for foe in [foe for foe in c.enemies() if c.adjacent(foe)]:
                c.basic(on=foe)
            return
        reachable = [foe for foe in c.enemies() if c.adjacent(foe)]
        if not reachable:
            return
        paid[me] = c.world.round
        victim = c.choose(reachable, f"{c.ref}: who to swing at", optional=True)
        if victim is not None:
            c.basic(on=victim)

    c.watch(Hit, on_hit, until=When.ENCOUNTER, on=me, label=c.ref, waits=True)


# ----------------------------------------------- barbarian: the berserker
#
# The second chassis this class prints, and the one the four rows above are
# the `original` of. It is a defender that stops being one: the chassis
# carries `p12660`'s aura and the opportunity row that guards it, and the
# fury trades both away for damage. So two of its six rows exist only to
# turn the other two off, which is why the fury does the forbidding rather
# than each aura row refusing itself.
#
# Every row carries `on_leg("berserker")`. `chargen.BUILDS["barbarian"]`
# already held a leg of that name before any of this was written, so the
# chassis and the leg are the same choice -- and the header is what
# `chargen.legs_for` reads to keep the other four legs off this chassis.

#: The label the fury stands under. Public, because the printed *"some of
#: your powers ... gain additional benefits, as noted in those powers"*
#: puts the reading half in those powers rather than here -- `#550`'s
#: arrangement for a feat that names a power, applied to a chassis.
FURY = "cf:barbarian-berserker-fury"

#: The two rows the fury takes off the board for as long as it stands: the
#: aura `-f1` grants and the opportunity row `-f3` names.
_FURY_FORBIDS = ("p12660", "p15848")

#: The at-wills that say "this attack gains the primal keyword" while it stands. Each
#: asks `in_fury` for its extra damage. #2695.
_FURY_FEEDS = ("p14408", "p14409", "p14410", "p14411")


def in_fury(c: Cast) -> bool:
    return c.lingers_label(FURY, on=c.me)


def _fury_is_open(world: World, eid: int) -> bool:
    """`requires=` for the fury: the berserker leg, **or** `f3645`.

    `on_leg("berserker")` alone was right while the feature could only come
    from the chassis. `f3645` is a Multiclass Barbarian feat -- *"you also
    gain the berserker barbarian's `cf:barbarian-berserker-f0` feature, but
    you can use it only once per day"* -- so a character who is not on that
    leg can hold the row, and `Power.open_to` would have refused it.

    A row that refuses itself after being handed over looks like the
    granting verb is broken, which is the fault `on_leg`'s own docstring
    records for five swordmage and invoker options. Widening the gate is
    the same fix.
    """
    return on_build(world, eid, "berserker") or "f3645" in feats_of(world, eid)


def _enter_fury(c: Cast, dice: int) -> bool:
    """Start the fury, or say it was already standing.

    Factored out because the printed card has **two** ways in and they
    must do the same thing: *"when you use a barbarian primal attack
    power"*, and *"alternatively, you can use a minor action while you are
    bloodied"*. Two copies of this body is how the second way comes to
    forbid one row and not the other.

    The label guard is the whole reason it returns a bool: the fury stands
    until the end of the encounter, so a later primal attack re-enters it
    and without the guard each one lays another `1d8` and forbids the same
    two rows again. The minor-action door wants the same answer, to tell a
    wasted action from a spent one.

    **Two feats are written in here rather than in their own bodies**,
    which is `content/CLAUDE.md`'s rule: *"a feat that names one power
    writes its clause into that power, gated on `c.feat`"*. Both name this
    feature in prose and both carry `implemented_in=`:

    * `f3647` -- *"when you enter your fury, you gain temporary hit points
      equal to your healing surge value."* Inside `c.credit`, so the
      temporary hit points are the **feat's** doing and not the feature's;
      without the block the effect's `by` says this row and `f3647`
      reports SILENT while working perfectly.
    * `f3645` -- *"you can use it only once per day."* Gated on **not**
      being on the berserker leg, because a real berserker's fury carries
      no such limit and this character has the feature twice over if it
      multiclassed into its own chassis. `c.spend_per_day` is the hold,
      and a refusal returns False so the caller can tell a spent day from
      a fury already standing.

    The day limit is checked **before** anything is laid, so a refused
    entry costs nothing and leaves the two forbidden rows alone.
    """
    me = c.me
    if c.lingers_label(FURY, on=me):
        return False
    # **The refs are literals, not constants named above.** `lint.py`
    # greps the *source* of a row named by an `implemented_in=` pointer
    # for `c.feat("<the feat>")`, so a constant reads as no reader at all
    # and `f3647` would be reported finished with nothing holding it up.
    # That gate is #553 and it caught this.
    multiclass = (not on_build(c.world, me, "berserker")
                  and c.feat("f3645"))
    if multiclass and not c.spend_per_day("f3645", 1):
        return False
    c.effect(FURY, until=When.ENCOUNTER, on=me)
    c.end_effect(against=DEFENDER_AURA, on=me)
    for ref in _FURY_FORBIDS:
        c.forbid(ref, on=me, until=When.ENCOUNTER)
    c.bonus("damage", 0, dice=f"{dice}d8", on=me, until=When.ENCOUNTER,
            when=_a_melee_basic)
    for ref in _FURY_FEEDS:
        c.counts_as_keyword(ref, Keyword.PRIMAL, on=me)
    if c.feat("f3647"):
        with c.credit("f3647"):
            c.temp_hp(c.surge_value(), on=me)
    return True


def _a_melee_basic(ctx: dict[str, Any]) -> bool:
    """"Your melee basic attacks deal 1d8 extra damage."

    `MELEE` and not a literal, and melee only: `basic.RANGED` is its own
    word, so a ranged basic attack asks a different question and this
    clause is not about it.
    """
    return ctx.get("power") == MELEE


def _a_weapon_attack(ctx: dict[str, Any]) -> bool:
    """"Any weapon attack you make" -- the keyword on the row that is
    rolling, read off the damage context.

    Written locally rather than imported from `primal_divine._weapon_row`,
    which is the same three lines: that file imports `on_leg` and this one
    now does too, and a sideways import between two feature modules for a
    keyword test is a cycle waiting to be introduced by the next reader.
    """
    rolling = get(ctx.get("power") or "")
    return rolling is not None and Keyword.WEAPON in rolling.keywords


def _heartland_resist(c: Cast, dtype: DamageType) -> None:
    """"At 4th level, you gain resist 5 <element>. The resistance increases
    to 10 at 14th level and 15 at 24th level."

    Two of the three heartlands print this ladder and it is **not**
    `_tier`'s: that one steps at 11 and 21, this one at 4, 14 and 24. They
    were written as the same function for one draft, which paid a level-11
    berserker 10 where the card says 5.
    """
    if c.level < 4:
        return
    amount = 5 * (1 + (c.level >= 14) + (c.level >= 24))
    c.resist(amount, dtype, until=When.ENCOUNTER, on=c.me)


@power(
    "cf:barbarian-berserker-f0",
    level=0,
    cls="barbarian",
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=_fury_is_open,
)
def berserker_fury(c: Cast) -> None:
    """The fury, which a berserker enters by attacking and cannot leave.

    A trait that lays a **watch**, not a trait that lays modifiers: the
    printed fury starts at a moment and the whole card is what happens
    then. `AttackDeclared` is the event -- *"when you use a barbarian
    primal attack power"* is asked of the row being used, so the gate reads
    `get(ev.power)` for the class, the keyword and `is_attack` rather than
    guessing from the name.

    **Latched on its own label rather than on a dict.** The fury stands
    until the end of the encounter, so every later primal attack re-enters
    it; without the guard each one would lay another `1d8` and forbid the
    same two rows again. `c.lingers_label` reads the hold off the world,
    which is the rule `content/CLAUDE.md` gives for exactly this and the
    reason ten rows keyed on `id(c.world)` were wrong.

    **The forbidding lives here, not in the two rows it silences.** Both
    of those are legitimate until the fury starts, and a row that refuses
    itself cannot say *"until the fury ends"*; `c.forbid` with the fury's
    own duration can. `c.end_effect(against=DEFENDER_AURA)` is the
    *"ends, if it was active"* half -- the aura is a labelled hold, so
    naming the label is how it is found, and `against=` matching nothing
    is the "if it was active" the card prints.

    **The second way in is `c.recast` on this row's own ref**, and the
    marker that stood here said no such facility existed.
    *"Alternatively, you can use a minor action while you are bloodied"*
    is not redundant with the first way: the berserker's martial at-will
    attacks are **not** primal, so a berserker who swings only those never
    enters the fury automatically -- and the choice is a real one, since
    entering it costs the aura and the guardian row.

    `c.recast(c.ref, action=MINOR)` is the offer. That verb is documented
    for *"a power you already know for a cheaper action"* and reads as
    though it were for attack rows, but `actions._recasts` asks only that
    the ref be known, that the cost differ from the row's declared action,
    and that `usable` allow it -- all three of which an `action=NONE` trait
    satisfies. The entry comes out of `_aimings` as an ordinary
    `kind="power"` at the minor cost, so nothing in `perform` or the policy
    needed a new branch. Measured before writing it.

    **`usage=AT_WILL`, and this row cannot be `ENCOUNTER` any more.**
    `turns.arm_traits` arms with `use(..., spend=True)`, so on an
    `ENCOUNTER` trait the arming expends the row -- and `_recasts` then
    asks `usable`, gets `expended`, and offers nothing. Measured: the entry
    is there before `arm_traits` and gone after it. `content/CLAUDE.md`
    prefers `AT_WILL` on a trait precisely because `ENCOUNTER` "becomes
    wrong the day the row grows a trigger"; a row growing an **offer** is
    the same hazard through a second door, and the card prints no limit on
    the minor action.

    **`c.once_per_board` tells the arming from the use.** `arm_traits`
    runs a trait's body exactly once per creature per encounter, so the
    first call is the arming and any later one is the player having picked
    the entry. There is no field on the `Cast` that says which, and a
    second variant through `c.instead_of` would be a clause substitution
    rather than a second door -- so the board latch is the honest
    discriminator, and it is what `once_per_board` is for.

    **The bloodied test is in the body, not in `requires=`.** That column
    is read by `chargen.meets` for a build, so it cannot ask a question
    about a live fight; `c.bloodied` can, and the printed condition is
    checked where the action is taken. A berserker who picks the entry
    unbloodied is told so rather than silently entering the fury.

    The *"some of your powers ... gain additional benefits"* sentence owes
    this row nothing: it is a pointer, and `FURY` above is what those
    powers read. Whether they do is `#1260`.
    """
    me = c.me
    dice = 1 + _tier(c.level)

    if not c.once_per_board(me):
        # Picked off the action menu: the "alternatively" door.
        if not c.bloodied(on=me):
            c.note(f"{c.ref}: not bloodied, so the fury cannot be entered")
        elif not _enter_fury(c, dice):
            c.note(f"{c.ref}: the fury is already standing")
        return

    def enter(ev: AttackDeclared) -> None:
        if ev.attacker != me:
            return
        declared = get(ev.power)
        if declared is None or declared.cls != "barbarian":
            return
        if not declared.is_attack or Keyword.PRIMAL not in declared.keywords:
            return
        _enter_fury(c, dice)

    c.watch(AttackDeclared, enter, until=When.ENCOUNTER, on=me, label=c.ref)
    c.recast(c.ref, action=ActionType.MINOR, until=When.ENCOUNTER, on=me)


@power(
    "cf:barbarian-berserker-f1",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("berserker"),
)
def berserker_defender_aura(c: Cast) -> None:
    """"You gain the p12660 power."

    **This grant is load-bearing, which most of its kind are not.**
    `chargen.loadout` hands a character every level-0 row of *its own
    class*, and `p12660` is declared `cls="fighter"` -- the Essentials
    defenders share one aura and the fighter's page printed it first. So a
    barbarian is not dealt it and `c.grant_row` is the only thing that
    puts it in reach. Compare `-f3` below, which grants a barbarian row and
    is therefore the no-op the file's header describes.
    """
    c.grant_row("p12660", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:barbarian-berserker-f2",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("berserker"),
)
def berserker_defender_ac(c: Cast) -> None:
    """"While your p12660 is active and you're not wearing heavy armor, you
    gain a +2 bonus to AC."

    **Two gates read at two different times, deliberately.** The armour is
    read once when the trait arms, as every other row in this file does and
    for the same reason -- nothing in a fight changes what is worn. The
    aura is read **live**, in a `when=`, because it is a minor-action power
    that goes up and down and the fury takes it away mid-fight; measuring
    it at arming would pay a berserker the +2 for a whole encounter in
    which the aura never went up.
    """
    gear = c.world.get(c.me, Gear)
    if gear is not None and gear.armour in HEAVY:
        return
    me = c.me
    c.bonus(AC, 2, on=me, until=When.ENCOUNTER, kind="untyped",
            when=lambda ctx: c.lingers_label(DEFENDER_AURA, on=me))


@power(
    "cf:barbarian-berserker-f3",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("berserker"),
)
def berserker_guardian(c: Cast) -> None:
    """"You gain the p15848 power."

    A no-op grant: `p15848` is declared `cls="barbarian"` at level 0, so
    `chargen.loadout` has already dealt it and `c.grant_row` returns
    `None`. Written out anyway, because the row is what `-f0` forbids and a
    reader following that `c.forbid` needs to land somewhere.
    """
    c.grant_row("p15848", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:barbarian-berserker-f4",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("berserker"),
)
def berserker_heartland(c: Cast) -> None:
    """*"You choose one of the following terrain types that best represents
    your heartland and gain its benefit."*

    A **parent**, so `chargen.ladder_row` deals it and it picks among its
    own three options -- `chargen.BUILD_OPTIONS` and not a leg, because the
    leg is already spent: `berserker` *is* this chassis. The same split the
    witch's coven records, arrived at from the other direction.

    All three options are declared below, so this grants rather than
    repeating what they say.
    """
    land = c.chosen_option("cf:barbarian-berserker-f4") or "cf:barbarian-berserker-f4s0"
    c.grant_row(land, on=c.me, until=When.ENCOUNTER)


@power(
    "cf:barbarian-berserker-f4s0",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("berserker"),
)
def berserker_heartland_robed(c: Cast) -> None:
    """One heartland: +3 AC and +2 Reflex out of armour, and fire resistance
    from 4th level.

    `_in_a_robe` is the file's own reading of *"wearing cloth armor or no
    armor and not using a shield"*, shared with the monk's defence row.
    Two calls rather than one, because AC and Reflex are separate keys and a
    single `c.bonus` would have paid only one of them -- the mistake
    `cf:barbarian-f0` records at the top of this file.

    The resistance is **not** gated on the robe. The card prints the armour
    requirement in front of the two bonuses and starts a new sentence for
    the resistance, so a berserker of this heartland in plate keeps it.
    """
    if _in_a_robe(c):
        c.bonus(AC, 3, on=c.me, until=When.ENCOUNTER, kind="untyped")
        c.bonus(REF, 2, on=c.me, until=When.ENCOUNTER, kind="untyped")
    _heartland_resist(c, DamageType.FIRE)


@power(
    "cf:barbarian-berserker-f4s1",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("berserker"),
)
def berserker_heartland_hardy(c: Cast) -> None:
    """One heartland: +1 Fortitude and Will, and cold resistance from 4th.

    The one option of the three that gates on nothing -- no armour clause,
    no weapon clause -- so it is the control for the other two: if the
    heartland fork itself ever stopped being dealt, this row is the one
    that would go silent with no gate to blame.
    """
    c.bonus(FORT, 1, on=c.me, until=When.ENCOUNTER, kind="untyped")
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER, kind="untyped")
    _heartland_resist(c, DamageType.COLD)


@power(
    "cf:barbarian-berserker-f4s2",
    level=0,
    cls="barbarian",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=on_leg("berserker"),
)
def berserker_heartland_shielded(c: Cast) -> None:
    """One heartland: +2 damage with a one-handed weapon behind a shield, and
    a charging bonus from 4th level.

    *"The damage rolls of any weapon attack you make with that weapon"* --
    "that weapon" is the one-handed one in the main hand, and the shield is
    what makes the off hand unavailable, so every weapon attack this
    character makes is with it. The gate is therefore the weapon test and
    not a hand test; `primal_divine.py` needs `ctx["hand"]` because a
    two-weapon fighter has a choice and this berserker does not.

    The speed bonus reads `ctx["charge"]`, which is `p4887`'s gate and the
    only thing that distinguishes a charge from a walk -- `query.charging`
    answers about the creature and is the wrong half here, because a
    modifier is asked about the move being priced.
    """
    gear = c.world.get(c.me, Gear)
    main = gear.main if gear is not None else None
    if gear is None or not gear.shield or main is None:
        return
    if "one-handed" not in main.properties:
        return
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, kind="untyped",
            when=lambda ctx: _a_weapon_attack(ctx)
            and swung(c.world, c.me, ctx) is not None)
    if c.level >= 4:
        c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER, kind="untyped",
                when=lambda ctx: bool(ctx.get("charge")))


# ----------------------------------------------------------------- avenger


@power(
    "cf:avenger-f0",
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
)
def avenger_faith(c: Cast) -> None:
    """Three points of AC for going into a fight in a robe and no shield.

    `chargen.defences` already gives cloth the better of Dexterity and
    Intelligence, which is the *armour's* contribution; this is the class's,
    and the chassis was carrying neither half of the page until now.
    """
    if _in_a_robe(c):
        c.bonus(AC, 3, until=When.ENCOUNTER, on=c.me, kind="untyped")


@power(
    "cf:avenger-f1",
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
)
def avenger_censure(c: Cast) -> None:
    """Which way this avenger punishes the enemy it has sworn against.

    Three are printed and two are written, one per leg of
    `chargen.BUILDS["avenger"]`. This asked `c.build("second-dex")` and
    `c.build("second-int")` -- the derived legs the class no longer has --
    so both halves were false for every avenger and no avenger had a
    censure at all. The named legs answer it: the one whose secondary is
    Dexterity is the option whose bonus is worked out from Dexterity, and
    likewise for Intelligence. That correspondence is a judgement and not a
    printed sentence, which is why it is said here.

    The third option counts allies standing next to the sworn enemy and
    reads no ability at all, which is why it could not be told apart from
    either of the other two while the legs were derived. It has a leg of
    its own now, and `cf:avenger-f1s2` in `features/primal_divine.py`
    gates on it.

    Both bonuses are untyped and so both stack, which is what the second
    one's "this bonus is cumulative" says outright. The gate asks who the
    oath is on at the moment the damage is rolled rather than closing over
    a creature, because half a dozen rows in the class re-swear mid-fight.
    """
    from combat_engine.content.powers.avenger.oath import sworn

    me, world = c.me, c.world

    def against_the_sworn(ctx: dict[str, Any]) -> bool:
        return sworn(world, me, ctx.get("target"))

    if c.build("pursuit"):
        step = 2 + 2 * _tier(c.level) + c.dex_mod

        def fled(ev: Moved) -> None:
            if ev.actor == me or not sworn(world, me, ev.actor):
                return
            if getattr(ev, "kind_", "") in FORCED:
                return
            # "Moves away from you": measured, because a sworn enemy
            # circling at the same distance has not moved away.
            if distance(c.here, ev.to) <= distance(c.here, ev.from_):
                return
            # `stacks=False`, and it is the difference between +4 and +12:
            # a walk emits one `Moved` per square, and this option -- unlike
            # the other, which says "cumulative" outright -- grants one
            # bonus for moving away, however far.
            c.bonus(
                "damage", step, until=When.EONT, on=me,
                stacks=False, when=against_the_sworn,
            )

        c.watch(Moved, fled, until=When.ENCOUNTER, on=me, label=c.ref)
        return

    if not c.build("retribution") or c.int_mod <= 0:
        return

    def struck(ev: Hit) -> None:
        if ev.target != me or ev.attacker == me:
            return
        if team(world, ev.attacker) is team(world, me):
            return
        # "Any enemy **other than** your sworn target" -- `cf:avenger-f3`.
        if sworn(world, me, ev.attacker):
            return
        c.bonus(
            "damage", c.int_mod, until=When.EONT, on=me, kind="untyped",
            when=against_the_sworn,
        )

    c.watch(Hit, struck, until=When.ENCOUNTER, on=me, label=c.ref)


# ---------------------------------------------------------------- assassin

#: The row the second of the two printed methods hands over: the free
#: encounter rider that adds a die to a weapon hit within 5 squares.
_EXECUTIONER_ROW = "p14372"


@power(
    "cf:assassin-f1",
    level=0,
    cls="assassin",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.SHADOW],
)
def assassin_training(c: Cast) -> None:
    """Hitting somebody who is still whole feeds the assassin.

    Two methods are printed and the class has exactly two legs, so each is
    identified. This one reads Constitution and rides the leg named for
    that secondary -- the same correspondence `cf:avenger-f1`
    explains. The other's first clause is a granted row, which
    `chargen.loadout` has already dealt, so the half worth writing is that
    *this* leg does not have it. Its second clause -- the loss of every
    encounter attack power in the class -- is not sayable a ref at a time
    and `docs/blocked.json` carries it.

    `Hit` is announced before the damage lands, so "an unbloodied target" is
    the state the sentence means -- the blow that bloodies a creature still
    pays. Temporary hit points do not stack, so a second hit in the same
    round renews rather than adds, which is the printed rule and not a
    limitation of this row.
    """
    me = c.me
    if not c.build("f1s0"):
        return
    # `c.forbid` follows `c.target`, and a trait has none.
    c.forbid(_EXECUTIONER_ROW, until=When.ENCOUNTER, on=me)
    amount = c.con_mod + 2 * _tier(c.level)
    if amount <= 0:
        return

    def on_hit(ev: Hit) -> None:
        if ev.attacker != me or ev.target == me:
            return
        if c.bloodied(on=ev.target):
            return
        c.temp_hp(amount, on=me)

    c.watch(Hit, on_hit, until=When.ENCOUNTER, on=me, label=c.ref)


# -------------------------------------------------------------------- monk


@power(
    "cf:monk-f2",
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PSIONIC],
)
def monk_defence(c: Cast) -> None:
    """Two points of AC for fighting in a robe with both hands free.

    The rest of the printed section is the one-full-discipline-power-a-round
    budget, which is a per-*round* allowance across a set of rows where
    `group=` is per encounter. It is in `docs/blocked.json`.
    """
    if _in_a_robe(c):
        c.bonus(AC, 2, until=When.ENCOUNTER, on=c.me, kind="untyped")


@power(
    "cf:monk-f0",
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PSIONIC],
)
def monk_tradition(c: Cast) -> None:
    """The tradition's defensive half, for the one tradition the page prints.

    A tradition is a granted attack row and a standing defence bonus. Only
    one of the two named traditions has its benefit on the imported page --
    a step of Fortitude -- and it belongs to the leg that leans on Wisdom.

    The granted rows are the harder half and are not touched here: the class
    has five of them in the tree and two named traditions, so four of the
    five cannot be assigned to a leg at all. `docs/blocked.json` carries it.
    """
    if c.build("f0s0"):
        c.bonus(FORT, 1 + _tier(c.level), until=When.ENCOUNTER, on=c.me, kind="untyped")


# ==========================================================================
# the vampire -- the one striker class whose features are not in this file
# yet, and this is the first of them
# ==========================================================================


def _vampire_regeneration(c: Cast) -> None:
    """`cf:vampire-f3`'s regeneration, extracted so `f3626` cannot drift.

    `f3626` grants this feature outright, so the two must stay one
    clause. `c.ref` is the calling row's, which is what
    `c.amount_for` wants -- the amount is attributed to whichever row
    laid it.

    The callable, the `while_bloodied` and the radiant suppression are
    all the printed sentence and the comment above the call says why
    the amount is read at the tick rather than settled here. #1577.
    """
    c.regeneration(
        lambda: c.amount_for(c.ref, c.cha_mod),
        on=c.me,
        until=When.ENCOUNTER,
        while_bloodied=True,
        unless_damaged_by=(DamageType.RADIANT,),
    )


@power(
    "cf:vampire-f3",
    level=0,
    cls="vampire",
    # A trait: simply true of a vampire, switched on when the fight starts.
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f3(c: Cast) -> None:
    """*"While you are bloodied, you gain regeneration equal to your
    Charisma modifier. If you take radiant damage, your regeneration does
    not function until the end of your next turn."*

    **Both printed conditions are parameters `c.regeneration` already
    has**, which is the whole of why this row is three lines: the verb
    takes `while_bloodied=` for the first sentence and
    `unless_damaged_by=` for the second, and its own docstring is where
    the until-the-end-of-your-next-turn window lives.

    **The amount goes through `c.amount_for`, and that is not
    decoration.** `i3523x1` prints *"the regeneration you gain from your
    cf:vampire-f3 feature increases by 1"*, and that row's own note
    records the trap: a `c.change_amount` aimed at a body that hard-codes
    its number is a modifier nothing consults, which this component's
    notes call its commonest bug. So the number is asked for by ref, with
    the printed Charisma modifier as the default.

    First of the vampire's features in the tree. The other 25 are still
    undeclared; this one is written because `i3523x1` could not be
    finished without it, and declaring one feature of a class is how
    every other class here grew. #1509.
    """
    # **A callable, not a number.** Read at each tick, so a raise laid
    # after this trait armed still applies -- `i3523x1` is another
    # `action=NONE` trait and `arm_traits` runs them in an order no card
    # states, so a number settled here would lose a race nobody can see.
    # `c.regeneration` reads a callable at the tick for this reason.
    _vampire_regeneration(c)


def _undead_benefits(c: Cast, *, darkvision: bool = True,
                     necrotic: bool = True) -> None:
    """`cf:vampire-f2`'s benefits and weaknesses, with two of them optional.

    A helper because **`f3626` grants this feature less exactly those
    two**: *"you gain the benefit of the cf:vampire-f2 class feature,
    except that you do not gain darkvision or necrotic resistance"*.
    Writing the other four clauses a second time there would put the
    sunlight rule and its `c.uncovered` gate in two places, and that
    gate has already been got wrong once -- see the row's note.

    `c.ref` inside here is the **calling** row's ref, which is what
    the watch label and `c.feat("f3621")` both want: the feat that
    removes the radiant vulnerability names the feature, so it applies
    however the character came by it.

    The two flags are keyword-only and default to the printed
    feature, so the class feature reads as it did and only the feat
    passes anything. #1577.
    """
    me = c.me
    c.set_origin("undead", on=me, until=When.ENCOUNTER)
    if darkvision:
        c.darkvision(on=me, until=When.ENCOUNTER)
    if necrotic:
        c.resist(5, DamageType.NECROTIC, on=me,
                 until=When.ENCOUNTER)
    # **`f3621` takes both of these away, and it is written HERE.** *"You
    # lose the vulnerable 5 radiant granted by the cf:vampire-f2 class
    # feature, and you do not take damage from direct sunlight"* -- a
    # feat naming one power writes its clause into that power, gated on
    # `c.feat`, which is this file's charter per `#550`.
    #
    # **Gated rather than removed, deliberately.** Ending the effect from
    # the feat's own body would be a race: both are `action=NONE` traits
    # and `arm_traits` runs them in an order no card states, so a feat
    # arming first would find nothing to remove. Withholding cannot lose
    # that race.
    #
    # Nothing is laid when the feat is held, so there is no `c.credit`
    # block to open -- `drivers.UNCREDITED_GATE` carries this pair for
    # the same reason it carries `p1448`'s.
    sunproof = c.feat("f3621")
    if not sunproof:
        c.vulnerable(5, DamageType.RADIANT, on=me, until=When.ENCOUNTER)

    def burned(ev: TurnEnd) -> None:
        if ev.actor != me or sunproof or not c.terrain("sunlight"):
            return
        # The printed conjunct, read every turn rather than once: a
        # covering could be lost between one turn and the next.
        #
        # **`me`, explicitly.** `c.uncovered()` defaults to `c.target`
        # like almost everything on `Cast`, and this row's target line is
        # `NO_TARGET` -- so the bare call asked about nobody and answered
        # False for every vampire, covered or not. Caught by the rule's
        # second arm reading 0 damage on an uncovered one.
        if not c.uncovered(me):
            return
        # The radiant vulnerability this feature itself granted adds to
        # this, which is the card's own parenthetical -- and is why the
        # damage is typed rather than flat.
        c.damage(0, 5, dtype=DamageType.RADIANT, on=me)
        c.weakened(on=me, until=When.SAVE_ENDS)

    c.watch(TurnEnd, burned, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:vampire-f2",
    level=0,
    cls="vampire",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f2(c: Cast) -> None:
    """The vampire's five printed benefits and weaknesses.

    Three are a line each and were never the difficulty: darkvision,
    resist 5 necrotic, vulnerable 5 radiant. `c.vulnerable` is passed
    `until=When.ENCOUNTER` **explicitly**, because its default is
    `SAVE_ENDS` -- right for a power that inflicts one and wrong for a
    standing feature, which would otherwise be saved off on the
    vampire's first turn.

    **The sunlight clause is written and its covering waiver is settled
    by ruling.** *"If you end your turn in direct sunlight and lack a
    protective covering such as a cloak or other heavy clothing"* --
    `sunlight` is one of the eighteen words in `cast.TERRAIN_WORDS`, so
    the first half asks `c.terrain("sunlight")`. Nothing on a board said
    whether a character is covered up, and the two obvious readings were
    each wrong in a measurable direction: the **neck** slot also holds
    amulets, so reading it makes the clause a uniformly dead gate, while
    ignoring the conjunct invents damage against a player.

    Camille, asked on `#1511`:

        "This is primarily narrative. I would treat the character as
         covered by default unless the story engine fabricates a reason
         for the character to be uncovered."

    So the gate is `c.uncovered()`, **False by default**, and the clause
    does not fire for an ordinary vampire standing in the sun. That is
    weaker than print for a vampire who has lost its cloak and exactly
    print for every other -- the safe direction for a penalty, and the
    opposite of the error the marker used to name. `c.uncover()` is the
    door, and it is the story engine's to call: a covering is lost to a
    scene, not to anything a fight does.

    `Scene.exposure` was considered as the carrier and refused:
    `story.module.DANGERS` is a printed table of nine environmental
    dangers with Endurance DCs, and a tenth word would corrupt it.

    **The undead half is written, and the verb I marked as missing
    already existed.** *"You are an undead creature. You are unaffected
    by anything that affects only living creatures."* `c.is_kind` and
    `kinds_of` read the **stat block**, which a character does not have
    -- so this looked unwritable, and the marker `c.becomes_kind()` was
    filed for it. `c.set_origin` is the writer, and
    `features/racial.py`'s `_origin` factory has used it for nineteen
    races: *"`c.kinds_of` reads the `kind` and `origin` columns of a
    compendium row and a character's row is its class, so
    `c.set_origin` writes the word onto the creature instead and
    `kinds_of` unions the two."*

    No `instead_of=`, and that same docstring is the authority: *"a
    keyword is additive and passes nothing here: `undead`, `reptile` and
    `shapechanger` sit beside `natural` quite correctly"*. A vampire is
    an undead **natural humanoid**, so displacing anything would be
    wrong.

    Found by searching for the writer rather than the word: `vocab.py
    --find undead` returns readers, because the verb is named for what it
    sets and not for what it sets it to.

    The rest of the first bullet -- not breathing, not ageing, still
    needing to sleep -- has no combat reading and wants nothing.

    Second of the vampire's features in the tree; the other 24 are still
    undeclared. Written because `f3621` *removes* the radiant
    vulnerability this grants and `f3626` grants this feature, and
    neither could be finished against a feature that did not exist.
    #1510.
    """
    _undead_benefits(c)


def _vampire_feeding(c: Cast) -> None:
    """`cf:vampire-f1`'s two rest clauses, extracted so `f3626` cannot
    drift.

    `f3626` grants this feature outright, so the two must stay one
    clause -- the same argument `_vampire_regeneration` carries, and the
    same shape: `c.ref` is the calling row's, so the surge spend and the
    heal are attributed to whichever row laid them.
    """
    from combat_engine.engine.components import Health

    me = c.me

    def rested(ev: Any) -> None:
        if getattr(ev, "actor", None) != me:
            return
        health = c.world.get(me, Health)
        if health is None:
            return
        # **The ally's surge, and only while there is something to
        # regain.** See the docstring on the ordering inside
        # `turns.short_rest`.
        if health.hp < health.max_hp:
            worth = max(1, health.max_hp // 2)
            for mate in c.within(1, side="ally"):
                if mate == me:
                    continue
                lender = c.world.get(mate, Health)
                if lender is None or lender.surges <= 0:
                    continue
                # "Willingly", which is the ally's call and not the
                # vampire's -- so the consent is asked of the lender.
                if not c.may("lose a healing surge", who=mate):
                    continue
                if c.spend_surge(on=mate):
                    c.heal(worth, on=me)
                break
        # **The ceiling, after the drain.** A surge taken from an ally
        # does not raise the vampire's pool, so the two clauses do not
        # interact -- but the card prints them in this order and the
        # second is about what the rest *ends* with.
        if health.surges > health.max_surges:
            while health.surges > health.max_surges:
                if not c.spend_surge(on=me):
                    break
            c.heal(health.max_hp, on=me)

    # **`once=True` is the printed "once during a short rest".** One
    # arming sees one `ShortRested` for this creature, so the limit is
    # satisfied by construction today -- `short_rest` emits one event per
    # rested creature and the handler drops the other seven. The keyword
    # is here because the sentence prints it and because `once=` reads
    # the log to see whether the handler *did* anything, so a rest where
    # no ally could pay does not spend the limit.
    c.watch(ShortRested, rested, until=When.ENCOUNTER, on=me, once=True,
            label=c.ref)


@power(
    "cf:vampire-f1",
    level=0,
    cls="vampire",
    # A trait, armed with the rest window -- see the body. `ENCOUNTER` is
    # this file's convention for a standing feature and is inert either
    # way: `turns.arm_traits` spends it after it has done its work.
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f1(c: Cast) -> None:
    """Two clauses, and both of them are about a **short rest**.

    *"Once during a short rest, an ally adjacent to you can willingly
    lose one healing surge to allow you to regain hit points equal to
    your bloodied value ... If you end a short rest with more healing
    surges than your usual number of healing surges for the day, you
    lose any healing surges beyond that number but regain all your hit
    points."*

    Its moment is `events.ShortRested`. `turns._rest_window` arms every
    resting creature's traits and *then* emits it, so a watch laid by
    this body during the arming catches the event it was armed for;
    inside an encounter nothing emits it, which is the printed
    restriction got for free. `mage_recall` is the written precedent and
    `#498` is why the moment exists at all.

    **`out_of_combat=True` is NOT on this row, and `#1620` expected it
    to be.** The flag claims the row has nothing to say in a fight, and
    `audit` reports `AWAKE` for one that does -- which this does, by
    laying its watcher. Arming a watch is an `EffectApplied` on any
    board, so the marker and a `c.watch` cannot both be right (`#633`).
    A rest row's *payout* is unreachable in a fight; its arming is not,
    and the flag is about the row rather than about the clause.

    **`audit` reaches the arming and not the clause.** `#498`'s own
    docstring: three class features and five feats were written against
    this event, *"all audited green, and every one of them was dead"*,
    because the board arms traits and then provokes rather than resting
    -- and `audit._pose_rest` opens `World.resting` without emitting the
    event, so that is still true. `drivers.vampire_rest` plays a real
    `turns.short_rest`, which is the only thing that can see either
    clause pay out.

    **The order inside `short_rest` decides what the first clause can
    do**, and it is worth writing down rather than discovering. The rest
    arms traits, then spends surges to full, then emits `ShortRested` --
    so by the time this fires the vampire has already healed as far as
    its own pool reaches. An ally who pays when there is nothing left to
    regain has paid for nothing, which is not what *"to allow you to
    regain hit points"* describes, so the drain is gated on the vampire
    still being hurt. That is weaker than print for a vampire who would
    rather bank the surge, and exactly print otherwise.

    **`c.spend_surge` and not `c.surge`**, for both clauses and for
    opposite reasons. In the first the ally pays and *somebody else* is
    healed, which is the paladin-touch shape that verb exists for. In the
    second the surplus is **lost** rather than cashed -- the card says
    "you lose any healing surges beyond that number" -- and spending for
    nothing is what losing one is.

    The bloodied value is `max(1, max_hp // 2)`, which is the expression
    `content/loader.py` already maps the printed phrase to.
    """
    _vampire_feeding(c)


#: The vampire's at-will attack powers, which `cf:vampire-f6` grants as a
#: set rather than a choice. Named here so the row below reads as the
#: printed sentence and so a later reader can see the three are one thing.
_VAMPIRE_AT_WILLS = ("p13850", "p13851", "p13852")


@power(
    "cf:vampire-f0",
    level=0,
    cls="vampire",
    # A trait: handing the card over is all it does, and it does it at the
    # start of the fight like every other granted row on this class.
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f0(c: Cast) -> None:
    """*"You gain the p13853 power."*

    **Nothing else in the game can deal `p13853`**, which is what makes a
    three-line pointer row worth writing. Measured on a dealt vampire at
    levels 1, 5 and 10: it is in `Powers.all` at none of them. Its header
    says why --

        p13853   level=0   cls=''   usage=ENCOUNTER   action=NONE

    -- a level-0 row belonging to no class is outside every draw, so the
    only route onto a character is this feature. Before this row, the
    card was declared, audited and unreachable.

    And it is the class's signature: `cf:vampire-f13` prints *"one more
    use of p13853 per encounter"* and `cf:vampire-f23` *"when you use your
    p13853"*, so two further features read a power no character held.

    `until=When.ENCOUNTER` rather than a longer window for the reason
    every granted row here uses it: the grant is re-made when the trait
    arms at the start of each fight, so it cannot outlive a board.
    """
    c.grant_row("p13853", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:vampire-f6",
    level=0,
    cls="vampire",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f6(c: Cast) -> None:
    """*"You gain the p13850, p13851, and p13852 powers."*

    **All three, and that is the printed sentence rather than a
    simplification.** This class is granted its at-wills as a set where
    most classes choose among a pool, so the draw's picking some of them
    is not the same thing. Measured on a dealt vampire: `p13851` and
    `p13852` arrive from the ordinary draw and **`p13850` does not**, at
    any of levels 1, 5 and 10 -- so two thirds of the printed sentence was
    true by coincidence of the draw and the third was simply missing.

    `c.grant_row` is the right verb for all three even so: it returns
    `None` for a card the character already holds, which
    `barbarian_might` above records, so granting a dealt card costs
    nothing and the row does not have to ask which two the draw took.
    Asking would make the row's behaviour depend on the hand, which is
    the thing that makes a clause silently wrong when the draw moves.
    """
    for card in _VAMPIRE_AT_WILLS:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)


def _vampire_grant(ref: str, card: str):  # noqa: ANN202
    """A vampire feature whose whole printed text is *"you gain <card>"*.

    **A helper for a run of rows that share one shape**, which is the
    exception the root `CLAUDE.md` allows -- seven of this class's
    features print that one sentence and nothing else, and seven
    near-identical hand-written bodies would differ only in a ref.
    `feats/general_o._granted` is the precedent and this is the same
    three lines.

    `level=0` on every one, like the rest of this class: the rung's real
    printed level lives in `levels.FEATURE_LEVEL`, which is what gates the
    deal, and a number here would be a second place for it to disagree.

    **These seven are a granted progression, not a choice**, which is the
    half worth knowing before reading the measurement below. Most classes
    name a pool and let the character pick; each of these features names
    exactly one card at one level. So the draw dealing some of them is a
    coincidence of the draw rather than the sentence being honoured --
    measured at level 10, three of the seven were in hand and four were
    not.

    `c.grant_row` returns `None` for a card already held, so the three the
    draw happens to take cost nothing and the row never asks which.
    """

    @power(ref, level=0, cls="vampire", usage=ENCOUNTER,
           action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
    def feature(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    feature.__name__ = ref.replace(":", "_").replace("-", "_")
    feature.__doc__ = (
        f'*"You gain the {card} power."* Hands it over, which is the whole'
        f" of the feature. See `_vampire_grant` for why these seven are a"
        f" granted progression rather than a pool to choose from."
    )
    return feature


#: The seven features that each grant one named card, with the printed
#: level each is gained at beside it -- read off `levels.FEATURE_LEVEL`
#: rather than set here, and written in this comment only so a reader can
#: see the progression without opening that file.
#:
#:     f5  level 1    f9  level 3    f10 level 4    f11 level 5
#:     f12 level 6    f15 level 9    f16 level 10
cf_vampire_f5 = _vampire_grant("cf:vampire-f5", "p13854")
cf_vampire_f9 = _vampire_grant("cf:vampire-f9", "p13857")
cf_vampire_f10 = _vampire_grant("cf:vampire-f10", "p13858")
cf_vampire_f11 = _vampire_grant("cf:vampire-f11", "p13859")
cf_vampire_f12 = _vampire_grant("cf:vampire-f12", "p13860")
cf_vampire_f15 = _vampire_grant("cf:vampire-f15", "p13861")
cf_vampire_f16 = _vampire_grant("cf:vampire-f16", "p13862")


@power(
    "cf:vampire-f7",
    level=0,
    cls="vampire",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f7(c: Cast) -> None:
    """*"You gain a +2 shield bonus to AC while you are wearing cloth
    armor or no armor and aren't using a shield."*

    `_in_a_robe` is this file's own reading of that exact printed clause,
    already shared by the barbarian's heartland row and the monk's
    defence row, so this is the fourth reader of one sentence rather than
    a fourth spelling of it.

    **`kind="shield"` because the card says shield**, and a kind is not
    decoration here: two bonuses of one kind do not stack, so the kind is
    what decides whether this and a real shield add up. They cannot both
    apply in any case -- the clause requires no shield -- but a wrong
    kind would silently collide with something else, which this
    component's notes call its commonest bug.

    One `c.bonus` and not two, unlike `berserker_heartland_robed` beside
    it: that card prints AC **and** Reflex and this one prints AC alone.
    """
    if _in_a_robe(c):
        c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER, kind="shield")


@power(
    "cf:vampire-f14",
    level=0,
    cls="vampire",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    narrative=("story:falling",),
)
def cf_vampire_f14(c: Cast) -> None:
    """*"You gain a climb speed equal to your speed. You can climb across
    a ceiling or similar surface. However, if you end your turn on such a
    surface, you fall."*

    **The first sentence plays; the other two are one gap.** `c.mode`
    grants a named way of moving and `query.speed` is what "equal to your
    speed" reads -- asked at arming rather than hard-coded, so a creature
    whose speed has been changed grants the speed it actually has.

    **Camille's ruling on `#1713` settles both of the other two**, and
    the marker is `narrative=("story:falling",)` rather than a symbol:

    > *"For ceiling, let's just treat it as narrative. No combat
    > application but it should be exposed to the story engine as a
    > movement mode."*

    So the ceiling is a **movement mode** -- `c.mode("ceiling", ...)`
    below, beside the climb -- which is what the story engine reads, and
    the fall clause has no combat meaning.

    **And `story:falling` already existed for exactly this reason.** Its
    entry in `dsl.STORY_CLAUSES` reads *"a grid square is a floor by
    construction and walking on walls is a climb speed, so there is no
    square the grid calls vertical and no moment this could fire"* --
    written for `i3016x1` and `p13061`, and this row's third sentence is
    literally *"you fall"*. So no new vocabulary was needed, which is the
    tell that the reading is right rather than convenient.

    What the old marker said instead: `dropped=("Grid.ceiling",)`, which
    promised a grid facility was coming. Under the ruling none is, so the
    symbol would have had `todo.py` reporting this row ready the day
    somebody built a ceiling for another reason.

    Deliberately **not** `c.altitude_limit` or anything in `falling.py`:
    those are about how high a flier may go and what happens on the way
    down, where this is about being attached to a surface that is not the
    floor. Greening this on a flight verb would be the wrong clause.
    """
    from combat_engine.engine.query import speed

    c.mode("climb", speed(c.world, c.me), on=c.me, until=When.ENCOUNTER)
    # **The ceiling, as a mode rather than as a surface.** Camille's
    # ruling: exposed to the story engine, no combat application. A mode
    # is a word in `Movement.modes`, so the story side can ask and
    # nothing in a fight reads it -- which is the whole of what was
    # asked. `#1713`.
    c.mode("ceiling", speed(c.world, c.me), on=c.me, until=When.ENCOUNTER)


@power(
    "cf:vampire-f4",
    level=0,
    cls="vampire",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f4(c: Cast) -> None:
    """*"You gain a bonus to the damage rolls of your vampire powers and
    vampire paragon path powers. The bonus equals your Charisma modifier.
    The bonus increases to 2 + your Charisma modifier at 5th level, 4 + ...
    at 15th level, and 6 + ... at 25th level."*

    **The paragon clause adds nothing to write**, which is
    `primal_divine`'s reading of the same sentence shape and the reason
    this row carries no marker: *"the project stops at 10, so the paragon
    clause is the same test"*. A paragon path power's `cls` is not this
    class's line, and `game.db` carries no paragon path, so the gate that
    is written is the whole of what is reachable. `hexblade` says the same
    about its own card.

    **Gated on the rolling row's `cls`, not on a keyword.** The class's
    cards carry Shadow and several other words, and so do rows belonging
    to nobody here, so a keyword test would pay on another class's card.
    `_my_vampire_power` reads the power out of the damage context the way
    `bard/level_10._my_row` does.

    **The whole printed ladder, including the two rungs out of scope.**
    They cost one expression and the alternative is a number that silently
    stops being the printed one if the project's ceiling ever moves --
    which is the shape `levels.py` was built to stop. The step is `2` per
    rung from 5th, so `(level >= 5) + (level >= 15) + (level >= 25)` times
    two is the printed table rather than a transcription of it.

    Untyped: the card prints "a bonus" with no type word in front of it,
    which is `primal_divine`'s note again and the safe reading -- a kind
    that collides is worth nothing at all.
    """
    from combat_engine.engine.dsl import REGISTRY

    def _my_vampire_power(ctx: dict[str, Any]) -> bool:
        row = REGISTRY.get(str(ctx.get("power") or ""))
        return row is not None and row.cls == "vampire"

    rungs = (c.level >= 5) + (c.level >= 15) + (c.level >= 25)
    c.bonus(
        "damage",
        c.cha_mod + 2 * rungs,
        on=c.me,
        until=When.ENCOUNTER,
        when=_my_vampire_power,
    )


@power(
    "cf:vampire-f8",
    level=0,
    cls="vampire",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    # A pure gain is a slot in the hand the dealer builds, so there is
    # nothing for this to do in a fight -- `binder._pick` records the same
    # thing about the same printed sentence.
    out_of_combat=True,
)
def cf_vampire_f8(c: Cast) -> None:
    """*"You gain a 2nd-level c817 utility power of your choice."*

    **A `chargen.EXTRA_GAINS` entry**, which is where the work is. The
    card states the level the gain happens at, so the entry is read rather
    than guessed: `loadout` deals the extra power to a character holding
    this row and to nobody else, which is `#1112`'s mechanism.

    `((None, 2, 2),)`, identical to `cf:warlock-binder-f6` and
    `cf:assassin-executioner-f6` -- those two print this sentence word for
    word, and measured over the corpus exactly three features do, of which
    this was the one with no entry. `usage=None` rather than a slot for
    the reason that table gives: the card says *utility* rather than
    naming one, and at level 2 the pool answers for itself.

    The body hands over whatever the dealer recorded, which is the swap
    rows' half of `binder._pick`; a pure gain usually has nothing to pass
    through it, and the loop costs nothing when it does not.
    """
    for took in c.chosen_options(c.ref):
        c.grant_row(took, on=c.me, until=When.ENCOUNTER)


@power(
    "cf:vampire-f13",
    level=0,
    cls="vampire",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def cf_vampire_f13(c: Cast) -> None:
    """*"You gain one more use of p13853 per encounter, but you can use it
    only once per turn."*

    **The first half is `c.more_uses`, whose docstring quotes this exact
    sentence shape.** A row's allowance is header data and a feature
    cannot edit it, so the raise is written onto `Powers.extra_uses` and
    read at the one site in `dsl.usable` that compares `Power.uses`
    against what has been spent.

    **The second half does NOT come free here, and `c.more_uses`' own
    note says it does.** It reads: *"The printed 'but you can still use
    it only once per turn' needs nothing. That is `Power.once_per_round`,
    a different header field [...] Every one of the seventeen cards
    prints both halves and only this half was missing."* True of those
    seventeen and **false of this one**, measured:

        p13853   once_per_round = False   uses = 1   usage = ENCOUNTER

    `p13853`'s own card prints no per-turn limit -- the limit is printed
    on *this* feature, not on the power -- so there is no header field
    already set for the raise to be safe against. With the allowance at 2
    and no cap, a character who hits twice in a turn (an action point is
    enough) can spend both uses in it, which is stronger than print.

    So the gap is a **per-character** `once_per_round`, exactly mirroring
    the `Powers.extra_uses` that `c.more_uses` had to invent for the other
    half of the same sentence, and for the same stated reason: a header
    field is fixed at import and shared by everybody holding the row.

    Written anyway rather than withheld, because the raise is the half
    with the mechanism and refusing the row would take a printed benefit
    away entirely. The marker says which half is missing.
    """
    c.more_uses("p13853", on=c.me)
    # **And the cap, which is the other half of the printed sentence.**
    # *"...but you can use it only once per turn."* `p13853` prints no such
    # rider of its own -- `p13853.once_per_round` is `False` -- because the
    # limit is printed on **this feature**, so the allowance above was
    # raised with nothing holding it down and a character with an action
    # point could spend both uses in one turn. `#1713`.
    #
    # On the character and not on the row: `p13853` is shared, and only a
    # vampire with this feature has the restriction.
    # **`once_per_turn`, because the card says turn.** `#1713`: this
    # called `c.once_per_round`, whose own docstring admitted it was
    # *"stricter than the card"* and called that *"the direction to be
    # wrong in"*. Camille's ruling overrules that -- a vampire triggering
    # this on another creature's turn may use it again, and the round key
    # refused that.
    c.once_per_turn("p13853", on=c.me)
