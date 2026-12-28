"""Class-page sub-options that the tree does not already carry elsewhere.

Every ref here is a **sub-option**: one arm of a fork the class page prints,
or a power card printed under a feature rather than in the power lists. They
became extractable only now, which is why four classes that already have
`cf:` rows in `defenders.py`, `strikers_sb.py` and `controllers_sd.py` get a
second file rather than an edit.

**Ten of the batch's twenty-six refs are not here, on purpose.** The
extraction over-reached: some `-fNcM` refs are verbatim a card the tree
already declares under its own `p` ref, and some `-fNsM` refs restate a
branch their parent feature already lays. Declaring either would put the
same encounter card in the menu twice, or -- worse, because it is invisible
-- stack a second copy of an untyped bonus. They are skipped rather than
stubbed, so that the count still says they are absent:

* `cf:avenger-f1s0`, `cf:avenger-f1s1` -- `cf:avenger-f1`
* `cf:avenger-f3c0` -- `p3069`
* `cf:druid-f1s0`, `cf:druid-f1s1` -- `cf:druid-f1`
* `cf:druid-f3c0` -- `p5032`
* `cf:fighter-weaponmaster-f0c0` -- `p10469`
* `cf:fighter-weaponmaster-f3s3`, `-f3s5` -- `cf:fighter-weaponmaster-f3`

**`cf:invoker-f1s1` was on that list and is now declared below, and the
difference is what the list's own reasoning turns on.** The reason to skip
these is that declaring a *restatement* stacks a second copy. That row is
not a restatement any more: the parent's two manifestation branches were
**moved out** rather than copied, so there is exactly one of each and the
parent lays none.

The risk the list names is real and had already happened on the other
branch: `cf:invoker-f1s0` was declared while `cf:invoker-f1` went on laying
the same push, and both watches arm on the malediction leg -- two
`ForcedMove` per manifestation, measured, where the card prints one.
`drivers.covenant_once` is the gate for it now. So the entries left above
are a warning about **copying** a branch, not about declaring an arm.
`#1656`.

**`cf:fighter-weaponmaster-f3s1` was on that list and has come off it.** It
is not a restatement: it has three clauses and the parent lays the first
only. The other two -- the damage bonus the parent names as unwritten, and
the temporary hit points a missed invigorating power pays -- are nowhere in
the tree, so the row is here and the first clause is written out with it.
Repeating that one clause is free, which is measured rather than assumed:
`resolve.temp_hp` keeps the larger pool, so two handlers offering the same
number leave one pool of that size. The parent's copy is redundant now.

What is left is what is genuinely new: the arms of each fork that the parent
reads no leg for and leaves out, and the two covenant cards, which are not
`p5186` or `p7150` and are not anywhere else either.

**the channelled feature is already sayable.** "You can use only one such ability
per encounter" is a budget across a set of rows, which is exactly
`group=CHANNEL_DIVINITY` plus `dsl._group_spent`: `usable` refuses a row
whose group sibling has been used this fight. So `cf:avenger-f2` and
`cf:invoker-f0` have nothing of their own left to lay, and the two covenant
cards declare the group like every other channelled row.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.content.features.builds import on_leg
from combat_engine.content.features.controllers_sd import out_of_heavy_armour
from combat_engine.content.powers.avenger.oath import sworn
from combat_engine.content.powers.druid.forms import in_beast_form
from combat_engine.engine import (
    AC,
    ENCOUNTER,
    FORT,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    ActionType,
    Cast,
    CloseBurst,
    DamageType,
    Gear,
    Health,
    Keyword,
    Trigger,
    Usage,
    When,
    World,
    get,
    power,
)
from combat_engine.engine.dsl import keywords_of
from combat_engine.engine.events import Hit, PowerResolved, PowerUsed
from combat_engine.engine.query import alive, allies, distance_between, team

#: The reach kinds "a melee or a close attack" names, as `Range.kind` spells
#: them. Same tuple `defenders.py` keeps for the same sentence.
_MELEE_OR_CLOSE = ("melee", "close_burst", "close_blast")

#: "A melee attack or a ranged attack", for the damage side, where the only
#: thing the context carries about the attack is which row rolled it.
_MELEE_OR_RANGED = ("melee", "ranged")

#: The armours "light armor or chainmail" names. Chain is heavy for every
#: *other* sentence in the tree, so this cannot be `chargen.LIGHT`.
_LIGHT_OR_CHAIN = ("", "cloth", "leather", "hide", "chain")

#: "The offhand property", as `Weapon.properties` spells it.
_OFF_HAND = "off-hand"

#: What a `-fNsM` row says when the leg it belongs to is not the one taken.
_NOT_MY_OPTION = "needs the option this belongs to"

#: `Weapon.group` for a strike made with the body. Three rows of the
#: `weapon` table carry it -- `w3635`, `w3678`, `w3724` -- and so does
#: `chargen.UNARMED`, which is what makes the group the right question for
#: *"the attack rolls of unarmed attacks"* rather than any one ref.
_UNARMED_GROUP = "unarmed"


def _tier(level: int) -> int:
    """0, 1 or 2 -- the step these ladders climb at 11 and at 21."""
    return (level >= 11) + (level >= 21)


def _row(ctx: dict[str, Any]) -> Any:
    """Whatever row is rolling, off either the attack or the damage context.

    Both spell it `power` and both carry a ref rather than a `Power`, so one
    reader serves the two sides and a gate cannot silently read a key its
    context does not have.
    """
    return get(ctx.get("power") or "")


def _weapon_row(ctx: dict[str, Any]) -> bool:
    """"A weapon attack roll"."""
    p = _row(ctx)
    return p is not None and Keyword.WEAPON in p.keywords


def _light_or_chain(c: Cast) -> bool:
    """"When wearing light armor or chainmail"."""
    gear = c.world.get(c.me, Gear)
    return gear is None or gear.armour in _LIGHT_OR_CHAIN


# ----------------------------------------------------------------- avenger

#: How many allies can stand next to one creature. Eight squares touch a
#: Medium one, and the bonus below is laid once per square rather than once
#: because `c.bonus` takes a fixed number and the count is only known when
#: the damage is rolled.
_CROWD = 8


@power(
    "cf:avenger-f1s2",
    requires=on_leg("unity"),
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
)
def avenger_censure_crowd(c: Cast) -> None:
    """The third arm of the censure: the sworn enemy is worth more when it
    is surrounded.

    This is the arm `cf:avenger-f1` names in its docstring and leaves out.
    The other two are told apart by the ability each reads, and this one
    reads no ability at all -- so it needed a leg of its own rather than a
    secondary to share, and `chargen.BUILDS["avenger"]` now has one. Until
    it did, this armed for every avenger alongside whichever arm the leg
    took, which is two censures on one character.

    "For each ally adjacent to that target" is a count taken when the damage
    is rolled, and `c.bonus` takes a number decided when it is laid. So the
    bonus is laid eight times -- once per square that can touch a Medium
    creature -- and the *k*th copy is gated on there being at least *k*
    allies there. Untyped, so they add, and the total is the count.

    The gate asks who is sworn at the moment the damage is rolled rather
    than closing over a creature, because half a dozen rows in the class
    re-swear mid-fight and a closure would keep paying out against whoever
    was sworn first.
    """
    if not c.build("unity"):
        return
    me, world = c.me, c.world
    each = 1 + _tier(c.level)

    def crowd(ctx: dict[str, Any]) -> int:
        victim = ctx.get("target")
        if victim is None or not sworn(world, me, victim):
            return 0
        return sum(
            1
            for friend in allies(world, me)
            if friend != me and distance_between(world, friend, victim) <= 1
        )

    for k in range(1, _CROWD + 1):
        c.bonus(
            "damage", each, until=When.ENCOUNTER, on=me,
            when=lambda ctx, k=k: crowd(ctx) >= k,
        )


@power(
    "cf:avenger-f2",
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
    out_of_combat=True,
)
def avenger_channel(c: Cast) -> None:
    """The channelled-power allowance, which is a header field and not a body.

    The feature prints one mechanical sentence -- "regardless of how many
    different uses you know, you can use only one per encounter" -- and that
    sentence is a budget shared across a set of rows. `group=` is the field
    that says so and `dsl._group_spent` is what enforces it: `usable`
    refuses a row whose group sibling has already been spent this fight.
    Every channelled row in the tree declares `group=CHANNEL_DIVINITY`,
    including the two covenant cards below.

    So there is nothing left for this row to lay, and it is inert on purpose
    rather than unwritten. It is **not** `todo`: a marker here would refuse
    a row that has no work to do and would go red against a symbol that
    already exists.
    """


@power(
    "cf:avenger-f3",
    level=0,
    cls="avenger",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
)
def avenger_oath_grant(c: Cast) -> None:
    """One sentence: the avenger gains `p3069`.

    Not a second copy of that card -- the card itself is `p3069` and stays
    there; this is the feature that hands it over. `chargen.loadout` deals a
    class every level 0 row it has, so the grant is a no-op for an avenger
    the generator built, and it is written anyway because a creature
    assembled any other way has the feature and would not have the row.

    Nothing is taken away from anybody here: unlike
    `cf:fighter-weaponmaster-f0`, this is not one of a mutually exclusive
    set, so there is no leg that should be without it.
    """
    c.grant_row("p3069")


# ------------------------------------------------------------------- druid


@power(
    "cf:druid-f0",
    level=0,
    cls="druid",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    out_of_combat=True,
)
def druid_balance(c: Cast) -> None:
    """A rule about which at-wills may be chosen, and nothing else.

    "One of your three, and no more than two, must be a beast form power"
    is a constraint on the loadout, so it belongs to `chargen` and there is
    nothing for a trait armed at the start of a fight to do. Inert on
    purpose, like `cf:druid-f2`.

    Worth saying because it could not be written even if somebody wanted to:
    there is no beast form keyword. `forms.beast_row` reads the printed
    keyword off a row's `requires` gate instead, which is a fight-time
    question and not a selection-time one.
    """


@power(
    "cf:druid-f1s2",
    requires=on_leg("f1s2"),
    level=0,
    cls="druid",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def druid_aspect_thick(c: Cast) -> None:
    """Melee and ranged attacks land softer while this druid is a beast.

    One of the two arms `cf:druid-f1` leaves out, and **the leg exists after
    all**. This row went in ungated, arming for every druid, on the reading
    that the two arms are told apart only by the ability each reads -- and
    this one reads Constitution just as one of those does, so no *derived*
    leg separates them. True, and beside the point: `BUILDS["druid"]`
    carries four real sub-option legs, `f1s0`-`f1s3`, and `Build.choices`
    puts `leg.name` on the character verbatim. So `c.build("f1s2")` names
    this aspect exactly, whatever ability pair it shares with a sibling.

    The idiom was already in the tree when this was written --
    `powers/bard/level_7_b.py:231` is `c.build("f1s2") and c.con_mod > 0`,
    which is this row's gate to the letter.

    Reduction rather than a condition, so `c.resist` with no damage type:
    the printed line takes a number off the damage whatever the damage is.
    It is gated instead of filtered, because "from either type of attack"
    is about the *attack* and not about the harm.

    **The gate reads the row, because the damage context has nothing else.**
    That context carries `target`, `power`, `opportunity` and `charge` --
    no attacker and no `ranged` flag -- so "a melee attack or a ranged
    attack" has to be asked as `reach.kind`, which is what `power` is there
    for. Anything that is neither, an area or a close burst, is not reduced,
    and that is the printed sentence rather than an approximation of it.

    Beast form and the armour are asked inside the gate rather than outside
    it: the trait is armed at the start of the fight and the druid changes
    shape all through it, so a check at arming time would answer for the
    wrong shape.
    """
    me, world = c.me, c.world
    if not c.build("f1s2") or c.con_mod <= 0:
        return

    def softened(ctx: dict[str, Any]) -> bool:
        p = _row(ctx)
        if p is None or p.reach.kind not in _MELEE_OR_RANGED:
            return False
        return in_beast_form(world, me) and out_of_heavy_armour(c)

    c.resist(c.con_mod, until=When.ENCOUNTER, on=me, when=softened, more=True)


#: The four elements the last aspect sharpens. Read off the row's keywords,
#: which is where a printed keyword lives.
_ELEMENTS = (Keyword.COLD, Keyword.FIRE, Keyword.LIGHTNING, Keyword.THUNDER)


@power(
    "cf:druid-f1s3",
    requires=on_leg("f1s3"),
    level=0,
    cls="druid",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def druid_aspect_storm(c: Cast) -> None:
    """A square of accuracy with the elemental half of the class's list.

    The other arm `cf:druid-f1` leaves out, and the one that reads no
    ability at all. That was taken to mean nothing in
    `chargen.BUILDS["druid"]` distinguishes it, and it is the same mistake
    `cf:druid-f1s2` made: an aspect is a **named** sub-option leg, not an
    ability pair, and `c.build("f1s3")` asks for it directly. Reading no
    ability is exactly why the derived fork cannot see it and exactly why
    the leg name has to be the gate.

    "Druid attack powers and druid paragon path attack powers" is `cls` and
    `is_attack` on the row that is rolling; the project stops at 10, so the
    paragon clause is the same test and adds nothing to write.

    Untyped: the card prints "+1 bonus" with no type word in front of it.
    """
    me = c.me

    def elemental(ctx: dict[str, Any]) -> bool:
        p = _row(ctx)
        if p is None or p.cls != "druid" or not p.is_attack:
            return False
        return any(word in p.keywords for word in _ELEMENTS)

    if c.build("f1s3") and out_of_heavy_armour(c):
        c.bonus("attack", 1, until=When.ENCOUNTER, on=me, when=elemental)


@power(
    "cf:druid-f3",
    level=0,
    cls="druid",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def druid_shape_grant(c: Cast) -> None:
    """One sentence: the druid gains `p5032`.

    The feature, not the card -- the card is `p5032` and stays there. A
    no-op for a druid `chargen` built, and written for the same reason
    `cf:avenger-f3` is. The rest of the printed paragraph describes what the
    form looks like, which the card itself says has no effect on the
    statistics, so there is nothing else in it.
    """
    c.grant_row("p5032")


# ----------------------------------------------------------------- fighter


@power(
    "cf:fighter-weaponmaster-f3s0",
    level=0,
    cls="fighter",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    requires=on_leg("arena"),
    requires_text=_NOT_MY_OPTION,
)
def fighter_talent_arena(c: Cast) -> None:
    """The talent that fights with whatever is to hand.

    One of the three `cf:fighter-weaponmaster-f3` leaves out, and its leg
    already exists -- `chargen.BUILDS["fighter"]` has all six -- so the
    header asks for it and the parent never fires for this leg.

    **Written in full.** All four clauses land, and each of the three that
    were once dropped is written up below with what its marker got wrong
    -- in every case the symbol named a facility that existed, or was one
    reader short of existing:

    * **The improvised clause is written, and "there is no improvised
      weapon" was the wrong frame.** It said so: *"there is no improvised
      weapon at all"*, which is true of the `weapon` table and of the
      compendium -- `x_m6475a0` is a glossary ref and there is no glossary
      table. But the printed sentence does not want a row. "Improvised" is
      a **state of a weapon relative to a character** -- the thing in your
      hand you were never trained for -- and the engine already records
      exactly that, in `Gear.trained` and `Gear.bands`, because
      `Cast._trained_with` reads them to decide whether a weapon's
      proficiency bonus reaches the swing at all.

      So `c.improvised()` is three existing setters behind one door:
      `c.weapon_dice` for the grip-dependent die, `c.weapon_proficiency`
      for the figure, and the ref into `Gear.trained`, which is what makes
      the figure **reach** -- without that last step `_trained_with` goes
      on withholding it and the proficiency set above is inert.

      **`Weapon.proficiency` is no longer one of them**, and the sentence
      that used to sit here -- *"a column, not something a feature can
      raise"* -- is false: `c.weapon_proficiency` sets it per character and
      the figure reaches the swing, measured. One gap, not two, so the
      marker names only the one that is real.
    * **The two chosen weapons are written, and the marker's premise was
      out of date.** It said *"`Build.choices` is an open string set ... the
      only things written into it are the leg's name, `primary:`,
      `element:`, `beast:` and `race:`"*. `chargen.spawn` writes a
      `chose:<ref>` token for **every weapon the character was dealt**, and
      `Cast.chosen_weapons` is its reader -- with
      `Cast.with_a_chosen_weapon` already reconstructing the grip from a
      damage context for exactly this family of clauses. So the selection
      *is* recorded, and *"you gain proficiency with them"* is
      `c.gains_proficiency`.

      Honest about the approximation: the card says you pick **two** and
      `chose:` covers the whole dealt hand, which for a fighter is two or
      three. Narrower than the card in no direction a player would notice,
      and wider by at most one weapon the character is carrying anyway.
    * **Feat bonuses earned for one of the two apply to the other**, and
      it is written. The symbol went through two wrong homes first --
      `feat.associated_powers`, which this card prints no list for, and
      then the chargen one -- before `c.shares_feat_bonus(weapon=)` named
      the real difficulty: a feat bonus gated on one weapon has its gate
      written as a `when=` predicate inside **that feat's** body, closed
      over the group it was earned for, and nothing can reach into
      another row's predicate to widen it.

      So the sharing is done where the predicate is **read**, not where
      it is written. `Gear.arena` records the selection, `resolve` puts a
      substitution on the attack and the damage context when the swing
      was with one of the pair, and `Mod.applies` asks a *failed*
      feat-kind gate again as though the other arena weapon had swung.
      One door serves `Mods.total` and `Mods.split`, so the attack half
      and the damage half of the printed sentence are the same code.

      **Three narrowings, all printed**: feat-kind bonuses only, to
      attack and damage rolls only, and only gates that already failed.
      A power's untyped rider is not shared and neither is a feat bonus
      to AC.

      **The damage half needed two context keys that did not exist.**
      `resolve.deal_damage` has taken a `weapon` parameter all along and
      never put it on the context, so a card naming a weapon had an
      exact attack clause and nothing to read on the damage side -- the
      same gap `hand` had, and `-f3s4` is where that one was found.
      `drivers.arena_feat_sharing` measures both halves and plants both.

    The AC bonus is untyped -- the card prints "+1 bonus" with no type word
    -- and climbs the usual ladder. A fighter's chassis wears scale, so the
    gate is false today; it is asked anyway because it is the card's own
    sentence and another row can change what is worn.
    """
    # *"You treat all weapons with which you are not proficient as
    # improvised ... a +2 proficiency bonus ... one-handed deal 1d8 and
    # two-handed 1d10."* One call, and the numbers are the card's.
    c.improvised(one_handed="1d8", two_handed="1d10", proficiency=2,
                 on=c.me)
    # *"You select two weapons as your arena weapons. If you are not
    # already proficient with these weapons, you gain proficiency with
    # them."* `c.chosen_weapons` is what `chargen` records of the
    # selection -- a `chose:<ref>` token per weapon the character was
    # dealt -- and `c.gains_proficiency` is the permission half, which is
    # what `_trained_with` asks for. The figure stays each weapon's own,
    # which is what *"you gain proficiency"* means as against the
    # improvised +2 above.
    c.gains_proficiency(*sorted(c.chosen_weapons()), on=c.me)
    # *"Any of your feats that grant feat bonuses to attack rolls or
    # damage rolls with one of your arena weapons apply to your other
    # arena weapon as well."* The same selection, which is why it reads
    # `c.chosen_weapons` again rather than being folded into the call
    # above: those are two printed sentences doing two different things,
    # and only this one reaches other rows' predicates.
    c.shares_feat_bonus(*sorted(c.chosen_weapons()), on=c.me)
    if out_of_heavy_armour(c):
        c.bonus(AC, 1 + _tier(c.level), until=When.ENCOUNTER, on=c.me)


#: "An axe, a hammer, a mace, or a pick", as `Weapon.group` spells them.
_BATTLERAGER_GROUPS = ("axe", "hammer", "mace", "pick")


@power(
    "cf:fighter-weaponmaster-f3s1",
    level=0,
    cls="fighter",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    requires=on_leg("battlerager"),
    requires_text=_NOT_MY_OPTION,
)
def fighter_talent_battlerager(c: Cast) -> None:
    """The talent that feeds on landing a blow.

    Three clauses. `cf:fighter-weaponmaster-f3` lays the first of them on
    this same leg and names the third as unwritten, so this row is not a
    restatement of it -- see the note at the top of the file for why
    repeating the first one is free.

    **The pool is laid after the blow, which is the printed "only after the
    attack is resolved".** A `Hit` watch at the default window is already
    past the swing it answers.

    **The damage half is two mutually exclusive bonuses, not a +1 and a
    gated +1.** Written as two that can both be true they would come to +1
    forever, because the larger of two same-kind bonuses wins; written as a
    +1 and a gated +2 the engine would have to be trusted to prefer the
    second. Gating one on the four weapon groups and the other on *not*
    them makes the question moot, and "wielding" is read off either hand
    because that is the word the card uses rather than "attacking with".

    "Whenever you have temporary hit points" is asked inside the gate, when
    the damage is rolled, rather than latched when the trait arms -- the
    pool comes and goes several times in a fight. A fighter's chassis wears
    scale, so `_light_or_chain` is false for every fighter in the tree today
    and this half lays nothing; it is asked anyway, the way
    `cf:fighter-weaponmaster-f3s0`'s armour gate is, because another row can
    change what is worn.

    **"Plus any temporary hit points normally granted by the power" is the
    `"temp_hp"` term**, which `resolve.temp_hp` reads off the receiver and
    adds *before* its non-stacking comparison -- so a power granting 5 beside
    a Constitution modifier of 3 now leaves 8 rather than 5. The term is
    gated on the row that just landed, so only the swinging power's own grant
    is raised; the direct grant below carries this row's ref and is therefore
    not raised twice.

    The latch keeps every melee or close power this creature has hit with
    rather than only the last, which is wider than the card by any such row
    granting a pool on a *miss* later in the fight. Nothing in the tree
    prints that, and the alternative is a second watch to clear it.

    **The miss clause lands now.** It was dropped because the invigorating
    keyword did not exist, so "you use an invigorating attack power and miss
    every target" had no first half to test. `Keyword.INVIGORATING` is on
    the enum and the 13 powers that print it declare it, so the test is
    real.

    Asked of `PowerResolved`, the only event carrying **every** roll a use
    made -- `Miss` is announced once per target and knows nothing about the
    others, which is `_missed_everything`'s reason in `items/misc.py` and
    the same shape. An empty `rolls` is not missing everything: a power that
    rolled nothing did not miss, it did not attack.

    **No usage filter, unlike that precedent.** `i1908p1` prints "an
    encounter or daily power" and so excludes at-wills; this card prints
    only "an invigorating <class> attack power", so an at-will counts. The
    class is printed too and is asked.

    Read through `dsl.keywords_of` rather than the header, because `f2370`
    grants this keyword to two powers that do not print it -- and a
    battlerager who took that feat should feed on missing with them.

    The pool is laid directly rather than through the `"temp_hp"` term
    above: that term is gated on `fed_by`, which only a *hit* adds to, so a
    miss cannot raise itself.
    """
    me, world = c.me, c.world
    fed_by: set[str] = set()

    def on_hit(ev: Hit) -> None:
        if ev.attacker != me:
            return
        dealt = get(ev.power)
        if dealt is not None and dealt.reach.kind in _MELEE_OR_CLOSE:
            fed_by.add(ev.power)
            c.temp_hp(c.con_mod, on=me)

    c.watch(Hit, on_hit, until=When.ENCOUNTER, on=me, label=c.ref)

    def missed_all(ev: PowerResolved) -> None:
        if ev.actor != me or not ev.rolls:
            return
        row = get(ev.power)
        if row is None or row.cls != "fighter":
            return
        if Keyword.INVIGORATING not in keywords_of(world, me, row):
            return
        if all(not getattr(roll, "hit", False) for roll in ev.rolls):
            c.temp_hp(c.con_mod, on=me)

    c.watch(PowerResolved, missed_all, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} miss")
    c.bonus(
        "temp_hp", c.con_mod, on=me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") in fed_by,
    )

    if not _light_or_chain(c):
        return

    def fed_and_in_close(ctx: dict[str, Any]) -> bool:
        p = _row(ctx)
        if p is None or Keyword.WEAPON not in p.keywords:
            return False
        if p.reach.kind not in _MELEE_OR_CLOSE:
            return False
        health = world.get(me, Health)
        return health is not None and health.temp > 0

    def heavy_grip() -> bool:
        gear = world.get(me, Gear)
        if gear is None:
            return False
        return any(
            held is not None and held.group in _BATTLERAGER_GROUPS
            for held in (gear.main, gear.off)
        )

    c.bonus(
        "damage", 2, until=When.ENCOUNTER, on=me,
        when=lambda ctx: fed_and_in_close(ctx) and heavy_grip(),
    )
    c.bonus(
        "damage", 1, until=When.ENCOUNTER, on=me,
        when=lambda ctx: fed_and_in_close(ctx) and not heavy_grip(),
    )


@power(
    "cf:fighter-weaponmaster-f3s2",
    level=0,
    cls="fighter",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    requires=on_leg("brawling"),
    requires_text=_NOT_MY_OPTION,
)
def fighter_talent_brawling(c: Cast) -> None:
    """The talent that keeps one hand empty for grabbing people.

    The second of the three `cf:fighter-weaponmaster-f3` leaves out.

    The two defences and the grab bonus are written. **`c.grab_attempt`
    rolls with `as_="grab"` and `resolve.attack` stamps that into the attack
    context** (#501), so "the attack rolls of grab attacks" is an ordinary
    gate; the card prints no type word, so untyped.

    **Written in full.** Both remaining symbols were re-pointed, because
    each named a facility that either existed already or was one verb
    short:

    * **The unarmed bonus is written, and it took one context key.** This
      carried `c.off_hand()` saying off-hand-ness is *"what no attack
      context carries"*; it has carried `"hand"` since `#501`, and the
      worked gate is `swung_off_hand(ctx)` twenty lines below. But
      `ctx["hand"]` means **which of two held weapons swung**, and this
      trait requires the off hand to be *empty*, so `Gear.off` is `None`
      and no swing is ever stamped `"off"`. The question the clause asks is
      *"was this swing unarmed"*, and the context carried no weapon and no
      group at all.

      `#1276` added `ctx["weapon"]` and `ctx["group"]` -- the ref was
      already on `AttackResult.weapon` and simply never reached the
      context. The gate is the **group**, which `w3635`, `w3678`, `w3724`
      and `chargen.UNARMED` all share, so it is about a body and not about
      one ref.

      Two traps avoided. `f3784` prints the same sentence and gates it with
      `_holding(c, "unarmed")`, which asks whether an unarmed-group weapon
      is *in hand* -- `chargen.UNARMED` is attached to nobody, so a fighter
      with a sword and a free hand fails it. And `c.as_weapon(group=
      "unarmed")` would make `Gear.off` the fist and `Gear.two_weapon`
      true, breaking this row's own *"off hand is free"* requirement and
      `-f3s4`'s gate.

    * `c.on_grab_attack()` named a hold that `c.grab_attempt` already
      provides -- it rolls with `as_="grab"` and `resolve` stamps it, which
      is why the grab bonus above is written.

    * **`c.on_forced_move_attack()` was the last, and the honest reason it
      stood was that there was no attack to gate on.** *"Attacks to move a
      creature you're grabbing"* is the other half of the printed sentence,
      and `actions.perform`'s `pull_grabbed` branch went straight to
      `movement.forced` -- so dragging a held creature succeeded
      unconditionally, cost no roll, and nothing reported it. Strictly more
      generous than print, and invisible because both halves were
      individually correct.

      `c.move_grabbed` is that roll now: Strength vs **Fortitude**, where a
      grab is vs Reflex, because dodging a grasp is reflexes and resisting
      being hauled is not. It stamps `as_="move_grabbed"`, so this clause
      is the same ordinary gate the grab half already was, and the two are
      one `c.bonus` because the card prints one number for both.
      `drivers.pull_what_you_hold` measures both arms -- a forced hit drags,
      a forced miss does not -- and used to assert the free move, pinning
      the bug in place. `#1276`.

    The Requirement is read once, when the trait is armed, so a fighter who
    puts a second weapon in hand mid-fight keeps the bonus. That is the same
    limitation every armour gate in this tree has, and is recorded rather
    than worked around.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None or gear.main is None:
        return
    # "Your off hand is free or grabbing a creature." A shield occupies it
    # just as a second weapon does.
    free = gear.off is None and not gear.shield
    if not free and not c.grabbing():
        return
    c.keep_a_hand_free()
    c.bonus(AC, 1, until=When.ENCOUNTER, on=c.me)
    c.bonus(FORT, 2, until=When.ENCOUNTER, on=c.me)
    # *"A +2 bonus to the attack rolls of grab attacks and attacks to move
    # a creature you're grabbing."* **One bonus over two manoeuvres**, which
    # is why this is a single `c.bonus` with a two-way gate rather than two:
    # the card prints one number for both, and a swing cannot be both at
    # once, so laying two would read as a stacking question that print does
    # not ask.
    c.bonus(
        "attack", 2, until=When.ENCOUNTER, on=c.me,
        when=lambda ctx: ctx.get("as_") in ("grab", "move_grabbed"),
    )
    # *"A +2 enhancement bonus to the attack rolls of unarmed attacks."*
    # `ctx["group"]` is what `#1276` added to the attack context for this
    # clause: the group tells an unarmed swing from an armed one, where
    # `ctx["hand"]` answers which of two **held** weapons swung and so is
    # always `"main"` for a fighter whose off hand this trait requires to
    # be empty.
    #
    # `kind="enhancement"` because the card prints the word, which matters
    # here: a magic weapon's own enhancement does not stack with it, and an
    # untyped bonus would have paid on top.
    c.bonus(
        "attack", 2 + 2 * _tier(c.level), until=When.ENCOUNTER, on=c.me,
        kind="enhancement",
        when=lambda ctx: ctx.get("group") == _UNARMED_GROUP,
    )


@power(
    "cf:fighter-weaponmaster-f3s4",
    level=0,
    cls="fighter",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    requires=on_leg("tempest"),
    requires_text=_NOT_MY_OPTION,
)
def fighter_talent_two_weapon(c: Cast) -> None:
    """The talent for fighting with a weapon in each hand.

    The last of the three `cf:fighter-weaponmaster-f3` leaves out.

    **Written. The damage step was dropped on one missing context key and
    the key is there now.** The old note was right about the cause: the
    attack context carried `hand` and the damage context did not, so
    *"this bonus increases to +2 with weapons that have the off-hand
    property"* had nothing to gate on, and it refused to approximate the
    step off `Gear.main` because that pays the larger number on main-hand
    swings of a fighter whose main weapon happens to carry the property.
    That refusal was the right call and it is what made the gap findable.

    `resolve.dmg_ctx` carries `hand` now, off `c.attack`'s own record of
    the swing -- **not** off `AttackResult`, which does not have it:
    `resolve.attack` sets `hand` on the Hit/Miss *event*, so reading it
    back from the result answers `""` for every blow.

    **The two damage gates are mutually exclusive rather than stacked**,
    because the card says the bonus *increases* to 2. Two untyped `+1`s
    would have come to 2 as well -- `Mods.total` adds untyped bonuses
    freely -- so this is about the row printing the number the page
    prints, not about a stacking rule.

    The bonus feat is `c.feat`, which is the verb for "you gain <feat> even
    if you don't meet the prerequisites": it does not consult
    `chargen.meets`, which is the printed exception.
    """
    me, world = c.me, c.world
    gear = world.get(me, Gear)
    if gear is None or not gear.two_weapon:
        return

    c.feat("f172", on=me)

    def swung_off_hand(ctx: dict[str, Any]) -> bool:
        if not _weapon_row(ctx) or ctx.get("hand") != "off":
            return False
        held = world.get(me, Gear)
        spare = held.off if held is not None else None
        return spare is not None and _OFF_HAND in spare.properties

    c.bonus("attack", 1, until=When.ENCOUNTER, on=me, when=swung_off_hand)

    if not _light_or_chain(c):
        return

    def melee_weapon(ctx: dict[str, Any]) -> bool:
        p = _row(ctx)
        return (
            p is not None
            and Keyword.WEAPON in p.keywords
            and p.reach.kind in _MELEE_OR_CLOSE
        )

    # **Two mutually exclusive gates, not a second bonus laid on top.**
    # The printed word is *"this bonus increases to +2"*, which is one
    # bonus changing value rather than two adding. A pair of untyped `+1`s
    # would in fact total 2 -- `Mods.total` says untyped bonuses "add
    # freely" -- so this is about saying what the card says, not about
    # dodging a stacking rule. What it buys is that the number here is the
    # printed number: a reader checking the row against the page sees a 2
    # where the page prints 2, instead of having to know the stacking rule
    # to work out that 1 and 1 come to it.
    def plain_melee(ctx: dict[str, Any]) -> bool:
        return melee_weapon(ctx) and not swung_off_hand(ctx)

    def off_hand_melee(ctx: dict[str, Any]) -> bool:
        return melee_weapon(ctx) and swung_off_hand(ctx)

    c.bonus("damage", 1, until=When.ENCOUNTER, on=me, when=plain_melee)
    c.bonus("damage", 2, until=When.ENCOUNTER, on=me, when=off_hand_melee)


# ----------------------------------------------------------------- invoker


@power(
    "cf:invoker-f0",
    level=0,
    cls="invoker",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
    out_of_combat=True,
)
def invoker_channel(c: Cast) -> None:
    """The same allowance `cf:avenger-f2` prints, word for word.

    A separate row because it is a separate class's feature, not a second
    copy of one: neither class page's feature is declared anywhere else.
    Inert for the same reason -- the one mechanical sentence is
    `group=CHANNEL_DIVINITY` on each channelled row, which
    `dsl._group_spent` enforces, and the two covenant cards below declare
    it.
    """


_ALLY_STRUCK = "an enemy within 10 squares of you hits your ally"


def _ally_struck_near_me(world: World, me: int, ev: Hit) -> bool:
    if ev.target == me or ev.attacker == me:
        return False
    if team(world, ev.target) is not team(world, me):
        return False
    if team(world, ev.attacker) is team(world, me):
        return False
    return distance_between(world, me, ev.attacker) <= 10


@power(
    "cf:invoker-f1c0",
    level=0,
    cls="invoker",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
    group=CHANNEL_DIVINITY,
    trigger=_ALLY_STRUCK,
    on=Trigger(Hit, _ally_struck_near_me, _ALLY_STRUCK),
)
def invoker_covenant_card_a(c: Cast) -> None:
    """The channelled card one covenant hands over: an answer to seeing a
    friend hit.

    New, not a second spelling of anything: the two channelled invocations
    the class list already carries are `p5186` and `p7150`, and neither is
    an immediate reaction, neither is personal, and neither reads
    Intelligence.

    `Hit` and not `AttackDeclared`: the printed trigger is the blow landing,
    and a declaration that an interrupt cancels never hits anybody.

    "Your next attack roll against the triggering enemy" is `once=True`,
    which spends the bonus on the first roll that satisfies the gate rather
    than on the first roll of any kind. The window is `When.EONT`, which is
    the printed "before the end of your next turn" exactly.
    """
    foe = getattr(c.trigger, "attacker", None)
    if foe is None or c.int_mod <= 0:
        return
    c.bonus(
        "attack", c.int_mod, until=When.EONT, on=c.me, once=True,
        when=lambda ctx: ctx.get("target") == foe,
    )


_STRUCK_ME = "an enemy within 5 squares of you hits you"


def _struck_me_near(world: World, me: int, ev: Hit) -> bool:
    if ev.target != me or ev.attacker == me:
        return False
    if team(world, ev.attacker) is team(world, me):
        return False
    return distance_between(world, me, ev.attacker) <= 5


@power(
    "cf:invoker-f1c1",
    level=0,
    cls="invoker",
    usage=ENCOUNTER,
    action=REACTION,
    reach=CloseBurst(5),
    target=ONE_CREATURE,
    keywords=[Keyword.DIVINE, Keyword.RADIANT],
    group=CHANNEL_DIVINITY,
    trigger=_STRUCK_ME,
    on=Trigger(Hit, _struck_me_near, _STRUCK_ME),
)
def invoker_covenant_card_b(c: Cast) -> None:
    """The channelled card the other covenant hands over: a burn for whoever
    landed the blow. New for the reason the first one is.

    "The triggering enemy in the burst" is not something the targeting layer
    can pick, so the row reads the creature off its own trigger and aims
    there with `on=`, guarded by `c.first` so a second target in the burst
    does not burn it twice. Aiming at `c.target` and returning otherwise
    would have made the row silently do nothing whenever the engine chose
    somebody else.

    `c.flat` rather than `c.damage`: the printed line is a modifier and not
    a die, so there is nothing for a critical to maximise.

    The Level 11 and Level 21 lines add dice and are paragon; the project
    stops at 10, so they are out of scope rather than missing.
    """
    foe = getattr(c.trigger, "attacker", None)
    if foe is None or not c.first:
        return
    c.flat(c.con_mod, dtype=DamageType.RADIANT, on=foe)
    c.push(2, on=foe)


#: "A divine encounter or daily **attack** power", as the header fields that
#: say so. The same test `cf:invoker-f1` makes, restated here because this
#: file must not reach into that one for a private.
_MANIFESTING = (Usage.ENCOUNTER, Usage.DAILY)


def _manifests(c: Cast, ref: str) -> bool:
    """Is this a row the covenant manifestation answers?

    **Asks the creature, not the header.** `f2983` makes one invoker's
    `p1448` count as a divine encounter attack power *for this purpose*,
    and a keyword a feat granted is invisible to `Power.keywords` --
    `dsl.keywords_of` is where the grant and the declaration are merged.
    """
    from combat_engine.engine.dsl import keywords_of

    p = get(ref)
    return (
        p is not None
        and Keyword.DIVINE in keywords_of(c.world, c.me, p)
        and p.usage in _MANIFESTING
        and p.is_attack
    )


@power(
    "cf:invoker-f1s0",
    level=0,
    cls="invoker",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
    requires=on_leg("malediction"),
    requires_text=_NOT_MY_OPTION,
)
def invoker_covenant_curse(c: Cast) -> None:
    """The covenant whose manifestation shoves whoever was hit.

    Not a restatement of `cf:invoker-f1`: that row reads two legs and
    returns for this one, so the third covenant has never manifested. It
    does lay *this* push on the leg named for the other covenant, which is
    the wrong arm of the fork -- reported, not fixed here.

    **`PowerResolved`, not `PowerUsed`.** The printed line is "after the
    power's effect is resolved", and `PowerUsed` is announced before the
    body runs -- a push hung there would land before the damage it is meant
    to follow. `PowerResolved.rolls` is also the only place that says which
    targets were *hit*, which this half needs and which no other event
    carries for a whole use at once.

    "On your turn" is `c.turn_of`: an invocation used off an immediate
    action in somebody else's turn does not manifest.

    **The channelled power is `p7150`, and the old note here was wrong about
    it.** It said `p5186` and `p7150` "belong to neither of the two covenants
    below", so reaching for one would be granting the wrong row. In fact
    `p7150` is this covenant's own channelled invocation -- the names line up
    and the ref was there all along -- so it is granted, and the row no longer
    carries a marker for a ref it had.
    """
    me = c.me
    c.grant_row("p7150", on=me, until=When.ENCOUNTER)

    def after(ev: PowerResolved) -> None:
        if ev.actor != me or c.turn_of() != me or not _manifests(c, ev.power):
            return
        struck = [
            r.target
            for r in ev.rolls
            if getattr(r, "hit", False) and alive(c.world, r.target)
        ]
        who = c.choose(
            sorted(dict.fromkeys(struck)),
            f"{c.ref}: which target is pushed",
            optional=True,
        )
        if who is not None:
            # The manifestation itself, so a feat may stand something else
            # here. Read at the clause rather than from a menu entry: this
            # fires inside a watcher and no `Action` reached it.
            c.instead_of_now("manifest", lambda: c.push(1, on=who), on=who)

    c.watch(PowerResolved, after, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:invoker-f1s1",
    level=0,
    cls="invoker",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
    requires=on_leg("preservation"),
    requires_text=_NOT_MY_OPTION,
)
def invoker_covenant_preservation(c: Cast) -> None:
    """The covenant whose manifestation moves an ally out of the way.

    *"You can slide an ally within 10 squares of you 1 square."*

    **The third of the three, and declaring it fixes two faults rather
    than filling a hole.** `cf:invoker-f1` read two legs and laid this
    slide on one of them, so the clause did play -- which is why nothing
    reported a gap. What it also did:

    * **a malediction invoker pushed twice.** The parent laid that
      covenant's push on its `else` branch while `cf:invoker-f1s0` laid
      the same push from its own row, and both watches arm on that leg.
      Measured on a board for `cf:invoker-f1s0`: two `ForcedMove` events
      per manifestation, one credited to each row, where the card prints
      *"you can push one target"*. The wrath leg was the control and had
      none.
    * **three feats could not substitute on this leg.** `f1548`, `f2285`
      and `f2751` each print *"instead of the normal benefit"* and arm
      themselves with `c.pre_empt(covenant, "manifest", ...)` over the
      two declared covenants. The parent's slide reached no
      `instead_of_now`, so even naming this ref would not have helped:
      there was no clause to pre-empt. It is written through
      `instead_of_now` here, as `cf:invoker-f1s0`'s push is.

    **`#1656` also claimed this row unblocked the 13 feats this
    covenant's page names, and that was wrong.** `chargen.spawn` runs a
    pre-feat option pass that puts the chosen `BUILD_OPTIONS` arm into
    the hand whether a row declares it or not, so those feats were
    already being offered -- `drivers.leg_feat_dealable` asserts exactly
    that, for an arm still undeclared today. The two faults above were
    measured directly and stand; the prerequisite one was an artefact of
    measuring with `legal_feats(taken=loadout(...))`, which carries
    declared rows and not dealt options.

    **`PowerResolved`, not `PowerUsed`**, for `cf:invoker-f1s0`'s reason:
    the printed line is *"after the power's effect is resolved"*. Unlike
    the wrath covenant this manifestation is not a bonus to the
    invocation's own damage, so there is nothing to lay before the roll.

    *"An ally"* excludes the invoker, and `optional=True` is the printed
    *"can"*. The channelled card for this leg stays with
    `cf:invoker-f1`, which grants `cf:invoker-f1c0` and forbids the
    other -- the one half of that row the covenants do not each own.
    """
    me = c.me

    def after(ev: PowerResolved) -> None:
        if ev.actor != me or c.turn_of() != me or not _manifests(c, ev.power):
            return
        friends = [a for a in c.within(10, side="ally") if a != me]
        who = c.choose(friends, f"{c.ref}: which ally is moved", optional=True)
        if who is not None:
            # The manifestation itself, so a feat may stand something else
            # here -- `cf:invoker-f1s0` carries the same line and the same
            # reason, and the three feats that print "instead of the normal
            # benefit" reach both covenants through it.
            c.instead_of_now("manifest", lambda: c.slide(1, on=who), on=who)

    c.watch(PowerResolved, after, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:invoker-f1s2",
    level=0,
    cls="invoker",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE],
    requires=on_leg("wrath"),
    requires_text=_NOT_MY_OPTION,
)
def invoker_covenant_wrath(c: Cast) -> None:
    """The covenant whose manifestation pays for hitting a crowd.

    Not a restatement either, and this is the one worth checking twice:
    `cf:invoker-f1` does fire for this leg, but what it lays there is the
    *other* covenant's push. This manifestation -- a damage bonus counting
    the enemies the invocation caught -- is written nowhere. The parent's
    mis-mapping is in the report.

    **`PowerUsed` here, and `PowerResolved` on the other covenant.** This
    manifestation is a bonus to the invocation's *own* damage roll, so it
    has to be laid before the body rolls it; `PowerResolved` is announced
    after, and a bonus laid there would pay out on the next power instead.
    `PowerUsed` fires above `p.body(cast)` and its targets are chosen before
    the body, so the count is trustworthy in that window even though
    nothing the body *does* is.

    The bonus is gated on the ref that is rolling and expires at the end of
    the turn, rather than `once=True`: the printed line is one bonus for the
    whole power, and a power that hits three creatures rolls damage three
    times.

    The channelled card this covenant hands over is `cf:invoker-f1c1`, which
    the spec labels with this covenant's own name -- the first thing in the
    tree to say which channelled invocation belongs to which covenant.
    `cf:invoker-f1` had to leave the pairing out for want of exactly that.
    """
    me = c.me
    # The other covenant's card is in every invoker's loadout already --
    # both are level-0 rows of the class -- so what this leg has to say is
    # that it does not have that one. `cf:invoker-f1` says the mirror of it.
    c.grant_row("cf:invoker-f1c1")
    c.forbid("cf:invoker-f1c0", until=When.ENCOUNTER, on=me)

    def before(ev: PowerUsed) -> None:
        if ev.actor != me or c.turn_of() != me or not _manifests(c, ev.power):
            return
        count = sum(1 for who in ev.targets if who in c.enemies())
        if count <= 0:
            return
        ref = ev.power

        def manifest() -> None:
            c.bonus(
                "damage", count, until=When.EOT, on=me,
                when=lambda ctx: ctx.get("power") == ref,
            )

        c.instead_of_now("manifest", manifest)

    c.watch(PowerUsed, before, until=When.ENCOUNTER, on=me, label=c.ref)
