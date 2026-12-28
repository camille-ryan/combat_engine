"""General feats, offset 480: the implement and weapon-group tail, the
power strike riders, and the heroic multiclass run.

Five things decided nearly every row in this slice.

**An implement has no *group* of its own, but it has a ref.**
`Weapon.group` is `"implement"` for all of them, so `_holding` cannot
tell a wand from a totem -- and every card here names exactly one, so
`_wielding` asks by ref instead. The rows once marked
`chargen.HOLY_SYMBOL` and its family are written.

**Weapon groups are the printed table's**, and flail, hammer, pick and
polearm are all in it. `chargen` deals them, so the rows gated on one
ask `_holding` like any other and none of them is marked.

**Power strike is `p12668`, and it is a ref.** A rider on it is
therefore an ordinary trigger -- but `PowerUsed` announces before the
body and `p12668` declares `NO_TARGET`, so `ev.targets` is empty and
neither event names the creature being struck. `c.damage` stamps the
row's own ref onto the blow, so `detail == "p12668"` is the one place
the victim and the moment arrive together. Those rows hang on
**`DamageRolled` rather than `DamageApplied`**: the same `detail`, and
the total is still mutable there, which is what lets `c.reduce` charge
the printed price, "the extra damage is reduced by 1[W]".

**"Doing so expends <your racial power>" has two spellings here.**
`c.expend_row` is the exact one -- a use goes and the row never runs --
and `f3606`, `f3607`, `f3608` and `f3665` use it. Five older rows
(`f3602`, `f3649`, `f3654`, `f3659`, `f3663`) still say it with
`c.forbid` plus `_spend_once`, which takes the row away for the fight
instead. That is the same outcome for a racial power with one use and
not the same sentence; they are worth converting, and are left alone
here only because they play correctly as written. `c.expend_row`
refuses a row the creature has not got, which is the Requirement --
and is why `f3659`, whose `p15829` is declared nowhere, is the one that
cannot simply be swapped over.

**A trait may not hold a printed trigger and a standing modifier both**,
and eleven rows here print both -- a skill bonus and a rider, or two
riders with separate "once per encounter" limits. Those are traits that
arm `c.watch` in the body, which is what `AUTHORING.md` says to do, and
each limit is then a flag of its own rather than one shared budget.
"""

from __future__ import annotations

import re
from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.content.features.strikers_sb import (
    _undead_benefits,
    _vampire_feeding,
    _vampire_regeneration,
)
from combat_engine.content.powers.bard.level_0 import aura_of_healing
from combat_engine.content.powers.druid.forms import take_beast_form
from combat_engine.content.powers.druid.level_0 import summon_of_your_aspect
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_ALLY,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    MINOR,
    NO_TARGET,
    ONE_ALLY,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    ActionPointSpent,
    ActionType,
    AreaBurst,
    AttackDeclared,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    ConditionEnded,
    DamageApplied,
    DamageRolled,
    DamageType,
    Dropped,
    Forced,
    ForcedMove,
    Gear,
    Hit,
    Keyword,
    Melee,
    Miss,
    PowerResolved,
    PowerUsed,
    Ranged,
    Relation,
    SavingThrow,
    SecondWind,
    SkillCheck,
    Summon,
    Summoned,
    SurgeSpent,
    Swap,
    Trigger,
    TurnEnd,
    Usage,
    When,
    Window,
    about_me,
    get,
    power,
)
from combat_engine.engine.basic import MELEE as BASIC_MELEE
from combat_engine.engine.components import Health, Mods
from combat_engine.engine.dsl import PowerChoice
from combat_engine.engine.events import RowStored
from combat_engine.engine.query import (
    creatures,
    defence,
    swung,
    team,
    unseen_by,
)
from combat_engine.engine.query import squares as squares_of

#: The racial power `f3568` shares one encounter's use with -- the card
#: names it beside the one the feat grants: *"you can use either that
#: power or p8278, not both"*.
SECOND_WIND_LIKE = "p8278"

#: The thirteen racial powers of `r33`, one per elemental
#: manifestation. A character takes one of them.
R33 = (
    "p1766", "p1767", "p1769", "p1770", "p1828",
    "p10043", "p10044", "p10045", "p10046",
    "p14073", "p14074", "p14075", "p14076",
)
#: The three racial powers of `r44`, which the page offers as a choice.
R44 = ("p7441", "p7442", "p7443")
#: A class feature named in prose, and another class's feature likewise.
#: **Split off `c.class_feature()`, which was three gaps in one name.** That
#: symbol collected eleven rows tree-wide and no two of these four wanted
#: the same thing, so it could not go green or red correctly for any:
#:
#: * `f3621` and `f3626` name a feature of a class this project does not
#:   build. `chargen.CLASSES` holds 25 and the compendium holds 77; the ETL
#:   skips any class not in that set (`build._class_features`' own
#:   `wanted` gate), so the feature has no row, no ref and no printed name
#:   in the localisation. The parser is not at fault -- it finds 19
#:   sections and both headings on that page. Whether the class is in scope
#:   is a decision, not a verb, which is why this names the decision.
#: * `f3645` and `f3647` name `cf:barbarian-berserker-f0`, of a class that
#:   *is* in scope and whose feature row simply is not declared yet. Naming
#:   the ref is the tree's own convention for that -- `items/waist.i640x1`
#:   does it one line from a row that had this same wrong symbol.
#: **Re-pointed: the class is built now, and the gap moved rather than
#: closed.** `#599`, on Camille's ruling *"in scope, add it"*. One word in
#: `etl.build.CLASSES` and a rebuild: `chargen.CLASSES` holds 26,
#: `_from_the_book` derives the chassis (hp 12 + 5, 2 surges, cloth,
#: striker, `c817`), and `class_feature` carries **26** `cf:vampire-*`
#: rows.
#:
#: **None of the 26 is declared**, which is what these rows actually wait
#: on: each names a class feature in prose and wants a *declared* row to
#: read or unwind. So the symbol names the undeclared features rather
#: than the class.
#:
#: The old symbol could never have fired. `blocked._surface` resolves
#: module attributes, and `chargen.CLASSES.vampire` is a **key inside a
#: dict** -- measured, `_one("chargen.CLASSES.vampire", _surface())` is
#: False with the class present -- so `todo.py` would have gone on
#: reporting these as waiting for ever. Filed.
#: Named by its first member, the way `BERSERKER_FORM` directly below
#: names a class feature by ref: all **26** are undeclared, so the family
#: is one gap and `cf:vampire-f0` is what resolves when somebody starts
#: writing it.
BERSERKER_FORM = ("cf:barbarian-berserker-f0",)
# **Retired, twice over: `etl.build_sub_option()` and then
# `chargen.feature_choice()`. There is no constant here any more because no
# row in this file waits on either.**
#
# The first retirement: this note used to say that `game.db` had no school or
# domain table among its 24 and that "the taxonomy is absent, so there is no
# ref to resolve". Both halves are false -- #581's decision, imported as
# #584/#585/#586 and #589. Measured in the built database: **25** tables, and
# `class_feature` holds **342** refs of the form `-f<N>s<N>`, 88 of them under
# `cf:cleric-warpriest` and 24 under `cf:wizard-mage`. Tree-wide, 97 of the
# 342 are declared rows.
#
# Handing a declared feature over was already `c.grant_row` and picking one
# out of a printed list is `c.borrow_row(among=)`, so the borrowing was never
# the hold. With something to point at, each of the seven rows names what it
# is actually waiting on, because one symbol could not go green or red
# correctly for any of them:
#
# * `f3585`, `f3586` and `f3587` are **written**. All six
#   `cf:wizard-mage-f0s<N>` are declared and unmarked, so `among=` has
#   something to hold, and `#1085` found the readback the other two wanted.
# * The second retirement is that readback. `chargen.feature_choice()` was
#   minted for "the <option> you chose for your <earlier feat>", on the
#   premise that nothing records which option a `c.borrow_row` settled on --
#   `c.borrow_row`'s own docstring said the pick "is a build choice with
#   nowhere to live". It **is** recorded: the verb calls `c.store_row(...,
#   by=self.ref)` on the way out and `c.stored_row(of=<the earlier feat>)`
#   reads it back. `_chose_a_school` below is the worked shape, arming order
#   included. So `f3586`, `f3587`, `f3590` and `f3591` no longer wait on it,
#   and nothing else in this file does.
#
#   The facility `chargen.BUILD_OPTIONS` plus `c.chosen_option(ref)` is a
#   *second* answer to the same question and is the one a campaign carried
#   between fights would want. It is not needed here, and reaching for it
#   would mean an entry in `src/combat_engine/chargen/`, which is another
#   component.
# * `f3589` is written and `dropped=`; `f3590` and `f3591` wait on the nine
#   `cf:cleric-warpriest-f5s<N>` and `-f8s<N>`, which are in the database and
#   undeclared. Each names its family's **first option**, not the `-f5`/`-f8`
#   heading: a heading is in `class_feature` but carries only the group's
#   introductory sentence, so nothing declares it and a marker naming it
#   stays red for ever -- see `f3589`'s note, which is the worked example of
#   a marker that could not go green. `BERSERKER_FORM` above names a real
#   undeclared row and is a different case.
# * `f3583` is the one row still partly an ETL question, and a much narrower
#   one than this symbol was. Its card names the options of two builds. One
#   build's three are in the database and undeclared
#   (`cf:fighter-knight-f9s0`-`s2`); the other build's three are **not in the
#   database at all**, because `etl.build._section_rows` drops any feature
#   section whose own prose matches `_POWER_LIST` -- "choose ... of the
#   following" -- a guard meant for a printed power list that also catches a
#   real feature introducing its options that way. Measured across every
#   class page: 94 sections dropped by that guard, **7 of which carry
#   sub-options**, 25 rows in all, across six builds. A section with
#   sub-options is never a power list.
#
# The leak argument the old note ended on is unaffected and still holds:
# importing the taxonomy removes the cause rather than detecting the symptom,
# which is what #494's budget ceiling asks for. #581.
#
# **Not #548, which is the sibling it was briefly merged with.** That one is
# `racial_trait`: `rt:<race>-s<N>` sub-options, 18 of which have no row.
#: A suit of armour or a shield, which is not the same column as the
#: weapons and implements `chargen.proficiency` deals.
ARMOUR = ("chargen.armor_proficiency()",)
#: **Retired: the rows that shared it no longer share a gap.** `feat.trains`
#: read 14 of 69 printed trainings because the commonest form is "training
#: in **the** Nature skill" and the extractor dropped it to the article
#: (#574). With three columns -- granted, a choice of named skills, a choice
#: from a class list -- four of these rows are satisfied outright and three
#: are refused for a different reason, so one symbol cannot report for
#: either set. A marker names one gap.
#:
#: What is left is only the **build** case: `class_skill` is keyed by class,
#: and these three cards name a build whose list is a subset of its
#: parent's. `chargen._from_class_list` trains nothing rather than offering
#: the parent's wider list, which is the conservative direction and a
#: refusal rather than an approximation.
#: **Retired.** The three rows that carried this are unmarked now: `#1423`
#: put each printed build's own `Class Skills` line in `class_skill.build`,
#: and `chargen._class_skill_pool` resolves the two-word `"<build> <class>"`
#: form `feat.trains_from` holds.
#:
#: Kept as a note rather than deleted outright because the shape is worth
#: remembering: the symbol named a **column**, which is why it read as
#: unfixable from here -- no body in this file could have answered it, and
#: three rows correctly waited rather than approximating. `_from_class_list`
#: refused the build case outright on the ground that the parent's list is a
#: superset, and that refusal was right until the narrow list existed.
#:
#: `f3633` is the fourth row printing the same sentence and it carried **no
#: marker at all** -- its training clause resolved to the empty set while
#: the row reported complete, which is the silent half of this gap.
_BUILD_SKILLS_RETIRED = "class_skill.build"
#: Dim light and darkness are not states of a square this engine keeps.
#: Changing the dice another row rolls -- up, down, or maximised.
DICE = ("c.change_dice()",)

ALL_DEFENCES = (AC, FORT, REF, WILL)
NONE = ActionType.NONE


# -- reading a context ------------------------------------------------------


def _victim(ctx: dict[str, Any]) -> int | None:
    who = ctx.get("target")
    return who if isinstance(who, int) else None


def _holding(c: Cast, *groups: str) -> bool:
    """Any of these printed words, over every weapon in hand.

    **Group membership is not one column**, which `feats/general_l.py`'s
    header already records: 8 weapons are polearms and only **4** answer
    `group == "polearm"`, the other four carrying it among
    `Weapon.properties`. Its words for a bare `group ==` comparison are
    "a gate that is half dead and audits green", and that is what this
    was, for all ten of its callers.

    `c.wielding` is the reader it names -- group, category, properties,
    and a `counts_as` waiver -- so this delegates rather than keeping a
    second answer to one question.
    """
    return any(c.wielding(g) for g in groups)


def _group_of(c: Cast, ref: str) -> str:
    """The group of the weapon this ref names, from the wielder's own gear.

    **The ref is not enough on its own.** `Gear.weapons` holds `replace(w)`
    copies made per character, and a row may have rewritten the group on
    one of them -- so the group has to come off *this* character's weapon
    rather than the printed table. Empty when the wielder is not carrying
    it, which is the honest answer for a blow struck with something since
    dropped.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None or not ref:
        return ""
    for w in gear.weapons:
        if getattr(w, "ref", "") == ref:
            return str(getattr(w, "group", "") or "")
    return ""


def _held(c: Cast) -> list[Any]:
    """Every weapon in hand. The first that can be swung is the wrong
    question for "are you holding a two-handed one"."""
    gear = c.world.get(c.me, Gear)
    return list(gear.held) if gear is not None else []


def _wielding(c: Cast, *refs: str) -> bool:
    """Which implement, by ref. The seven share one group, so `_holding`
    cannot tell a wand from a totem and every one of these cards names
    exactly one."""
    gear = c.world.get(c.me, Gear)
    return gear is not None and any(w.ref in refs for w in gear.held)


# -- reading an event -------------------------------------------------------


def _used_any(*refs: str):  # noqa: ANN202
    """"A <race> racial power", where the race prints more than one."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power in refs

    return when


def _used(ref: str):  # noqa: ANN202
    def when(world: Any, me: int, ev: Any) -> bool:
        return ev.actor == me and ev.power == ref

    return when


def _my_check(*skills: str):  # noqa: ANN202
    def when(world: Any, me: int, ev: Any) -> bool:
        return ev.actor == me and ev.skill.lower() in skills

    return when


def _i_spent_a_point(world: Any, me: int, ev: Any) -> bool:
    return ev.actor == me


def _shadow_summoning(world: Any, me: int, ev: Any) -> bool:
    p = get(ev.power)
    return (
        ev.actor == me
        and p is not None
        and Keyword.SHADOW in p.keywords
        and Keyword.SUMMONING in p.keywords
    )


def _i_crit(world: Any, me: int, ev: Any) -> bool:
    return ev.attacker == me and ev.critical


def _i_dropped_a_foe(world: Any, me: int, ev: Any) -> bool:
    return ev.source == me and team(world, ev.actor) != team(world, me)


def _i_dropped_a_nonminion(world: Any, me: int, ev: Any) -> bool:
    """"You reduce a nonminion enemy to 0 hit points."

    `c.is_minion` is a `Cast` verb and a predicate is handed
    `(world, me, ev)`, so a bare cast is made to ask -- the same probe
    `weapon_c._type_words` uses for a type line.
    """
    return _i_dropped_a_foe(world, me, ev) and not Cast(
        world=world, me=me, ref=""
    ).is_minion(on=ev.actor)


def _a_foe_dropped(world: Any, me: int, ev: Any) -> bool:
    """The killing blow need not be mine -- the printed line only asks
    that the enemy go down while carrying my shrouds."""
    return team(world, ev.actor) != team(world, me)


def _i_hit_in_melee_with_a_weapon(world: Any, me: int, ev: Any) -> bool:
    p = get(ev.power)
    return (
        ev.attacker == me
        and p is not None
        and p.reach is not None
        and p.reach.kind == "melee"
        and Keyword.WEAPON in p.keywords
    )


def _i_hit_with_a_weapon_with_advantage(world: Any, me: int, ev: Any) -> bool:
    p = get(ev.power)
    result = getattr(ev, "result", None)
    return (
        ev.attacker == me
        and p is not None
        and Keyword.WEAPON in p.keywords
        and result is not None
        and bool(getattr(result, "advantage", False))
    )


def _i_missed_with_an_axe(world: Any, me: int, ev: Any) -> bool:
    p = get(ev.power)
    gear = world.get(me, Gear)
    return (
        ev.attacker == me
        and p is not None
        and Keyword.WEAPON in p.keywords
        and gear is not None
        and any(w.group == "axe" for w in gear.held)
    )


def _my_basic_against_ac(group: str):  # noqa: ANN202
    """"When you make a melee basic attack with a <group> against AC."

    `basic.MELEE` is the ref the engine gives a melee basic, which is what
    `AttackDeclared.power` carries for one.
    """

    def when(world: Any, me: int, ev: Any) -> bool:
        gear = world.get(me, Gear)
        return (
            ev.attacker == me
            and ev.power == BASIC_MELEE
            and ev.vs == AC
            and gear is not None
            and any(w.group == group for w in gear.held)
        )

    return when


def _my_charge(world: Any, me: int, ev: Any) -> bool:
    return ev.attacker == me and getattr(ev, "charge", False)


def _power_strike_landed(world: Any, me: int, ev: Any) -> bool:
    """`p12668` prints `NO_TARGET` and `PowerUsed` fires above the body,
    so neither use event names the creature being struck. `c.damage`
    stamps the row's ref onto the blow, and this is where it arrives."""
    return ev.source == me and ev.detail == "p12668"


def _the_aura_bit(world: Any, me: int, ev: Any) -> bool:
    """`x6_679` is the aura the brief names; `c.damage` stamps the ref of
    whatever row deals the damage onto `detail`, so this is the hook the
    day that aura lands."""
    return ev.source == me and ev.detail == "x6_679"


def _i_bloodied_them(world: Any, me: int, ev: Any) -> bool:
    """`Bloodied` carries `actor` and no source, so "whenever **you**
    bloody an enemy" cannot be read off it. The crossing is read off the
    blow instead: hit points before the hit above half, after it not."""
    health = world.get(ev.target, Health)
    if health is None or ev.source != me or ev.amount <= 0:
        return False
    if team(world, ev.target) == team(world, me):
        return False
    half = health.max_hp // 2
    return ev.hp <= half < ev.hp + ev.amount


# -- the shapes several rows share ------------------------------------------


def _proficiency(ref: str, wears: str):  # noqa: ANN202
    """A feat whose entire printed benefit is an armour proficiency.

    **The place to write it down now exists**, and this helper's own
    docstring said it did not: *"`ClassLine.armour` is one string and
    `ClassLine.shield` is a number, so there is nowhere for a second suit a
    character may wear to be written down"*. True until `045878ee`, which
    added `chargen.armour_opened` -- it reads this row's `proficiency=`
    header for any `a...` ref, resolves it with `armour.category_of`, and
    `spawn` folds it into the line it builds. `#568`.

    `wears` is the printed suit's own armour ref, so the row states what the
    card states and the category is a lookup rather than a word written
    here. A shield ref works through the same header -- `armour_opened`
    tells them apart by category and takes the heavier.

    **The marker named a symbol that never existed.** These rows carried
    `todo=("chargen.armor_proficiency()",)`, and the facility shipped as
    `proficiency=` plus `armour_opened`, so `todo.py` could never have
    reported them ready however finished it got. That is the stale-marker
    failure found by its premise rather than its name.
    """

    # **`out_of_combat=True`, because the whole benefit is build-time.**
    # The body is `pass` by construction -- what a character may wear is
    # settled before initiative -- so without this the row audits SILENT
    # ("fired 48/8 times and did nothing"), which is the bucket for a row
    # that should have paid and did not. `rt:r2-t2` and `rt:r3-t1` are the
    # precedent: same `proficiency=` header, same empty body, declared out
    # of combat and reported *"silent on a board as claimed"*.
    @power(ref, level=1, cls="", usage=ENCOUNTER, action=NONE,
           reach=PERSONAL, target=SELF, proficiency=(wears,),
           out_of_combat=True)
    def row(c: Cast) -> None:
        pass

    row.__name__ = ref
    row.__doc__ = (
        "What a character may wear is settled by `chargen` when it is "
        "built, and the benefit is nothing else."
    )
    return row


def _granted(ref: str, card: str, **kw: Any):  # noqa: ANN202
    """The parent half of a feat whose benefit is "you gain <card>"."""

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=NONE,
           reach=PERSONAL, target=SELF, **kw)
    def parent(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    parent.__name__ = ref
    parent.__doc__ = f"Hands over {card}, which is the whole of the feat."
    return parent


def _spend_once(c: Cast, label: str) -> bool:
    """A per-encounter limit a **triggered** row has to hold itself to.

    `AT_WILL` is the only honest header on a triggered `action=NONE` row
    that prints no limit of its own -- an `ENCOUNTER` one is spent on the
    first firing whether or not the body did anything. The rows below
    whose printed price is "one use of <a racial power>" therefore keep
    the count here: `c.effect` lays the flag and `c.suffering` reads it
    back, which is the only way to ask what is standing on me.
    """
    if c.me in c.suffering(label, include_self=True):
        return False
    c.effect(label, until=When.ENCOUNTER, on=c.me)
    return True


def _surge_when_it_lands(c: Cast, ok: Any) -> None:
    """"Once per encounter, when your <stripe> encounter attack power hits
    at least one enemy, you gain a healing surge."

    The limit is kept on a flag rather than on `c.watch(once=True)`:
    `once` spends the hold only when the handler is seen to have *done*
    something, and `c.regain_surge` moves a number on a component and
    announces nothing at all.
    """
    spent: list[bool] = []

    def landed(ev: Any) -> None:
        p = get(ev.power)
        if spent or ev.attacker != c.me or p is None or not ok(p):
            return
        spent.append(True)
        c.regain_surge(on=c.me)

    c.watch(Hit, landed, until=When.ENCOUNTER)


def _aura_printing(ref: str, *, per_day: int = 0):  # noqa: ANN202
    """The two feat printings of `p15849`'s aura are the same card twice.

    **Named by ref, because the word this was named after is half of a
    printed name.** It was named for `p15849`'s build -- one of the two
    words that card prints -- so the helper's own name, and its docstring,
    were a **tier 2** leak: a name in the code.

    The tree-wide `leaks.py` walk passed it on every run, which is the
    two-ordinary-words blind spot `#494` records. What found it was
    `leaks.py --cited`, the moment this file began citing `p15849` --
    because that pass asks the narrow question (does a file print the name
    of a ref it also cites) and needs no waiver to answer it.

    So the citation did not create the leak; it revealed one that had been
    sitting here. Recorded because the fix looks like "remove the
    citation" and that would have hidden it again.

    `per_day` is the day's allowance one of the two printings carries and
    the other does not, so it is a parameter rather than a line in the
    shared body.
    """

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=MINOR,
           reach=PERSONAL, target=SELF,
           keywords=[Keyword.MARTIAL, Keyword.HEALING])
    def card(c: Cast) -> None:
        # **The body lives with the class power now, which is Camille's
        # ruling A on `#1045`**: *"The class feature should grant the power
        # and point at it."* `p15849` is that power -- the bard's own
        # printing of this aura -- and it had the card's two other thirds
        # missing while its docstring argued they were unwritable, which
        # this helper had been disproving all along.
        #
        # What stays here is the only thing that differs between the three
        # printings: the allowance. This one's `per_day` is the clause
        # `f3664b` prints and `f3668b` does not.
        aura_of_healing(c, label=ref, uses=2, per_day=per_day)

    card.__name__ = ref
    card.__doc__ = (
        "The aura plus the two uses it carries, held on one shared count so "
        "that handing the option to five allies does not hand out ten heals. "
        "The membership is written now: `c.aura` makes a zone, so "
        "`ZoneEntered` is what an ally walking in emits, and the option is "
        "handed over then. Standing inside is asked again at the moment of "
        "spending, through `c.in_my_aura`, so an ally who walks back out "
        "still holding the option cannot spend it. "
        "\"Only once per turn\" is not marked: the pair of uses is already "
        "the tighter half of the printed limit."
    )
    return card


# -- cold, sight and the types that pass through ----------------------------


@power("f3562", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3562(c: Cast) -> None:
    """"A +1 feat bonus to Will", so `kind="feat"`. The paragon and epic
    steps are out of scope, as every tier line in this project is."""
    me = c.me
    c.resist(5, DamageType.COLD, on=me, until=When.ENCOUNTER)
    c.bonus(WILL, 1, on=me, until=When.ENCOUNTER, kind="feat")


@power("f3563", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3563(c: Cast) -> None:
    """"A +2 bonus to attack rolls" with no type word, so untyped; the
    Perception half prints "feat" and gets it. `query.unseen_by` is the
    one question that answers "invisible to me" -- there is no
    `Condition.INVISIBLE`, it is a relation plus what sees through it.
    The Perception half is laid flat because the only Perception this
    engine ever consults is a creature looking for a hider -- there is no
    other check for the circumstance to exclude."""
    me = c.me
    c.bonus(
        "attack", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            (who := _victim(ctx)) is not None and unseen_by(c.world, me, who)
        ),
    )
    c.bonus("skill:perception", 5, on=me, until=When.ENCOUNTER, kind="feat")


@power("f3564", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3564(c: Cast) -> None:
    """The halving is not a resistance and `deal_damage` reads a flag of
    its own for it, which `c.ignore_resistance(insubstantial=True)` sets.
    `amount=0` because the card waives the halving alone: the blanket
    form would also walk through every resistance in the game.

    Gated on the row's keywords rather than on the blow's type, which is
    what "your necrotic attack powers" says -- a necrotic power whose
    rider deals untyped damage is still one."""

    def necrotic_or_poison(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and bool(
            {Keyword.NECROTIC, Keyword.POISON}.intersection(row.keywords)
        )

    c.ignore_resistance(
        0, on=c.me, until=When.ENCOUNTER, insubstantial=True,
        when=necrotic_or_poison,
    )


@power("f3565", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:holy-symbol",))
def f3565(c: Cast) -> None:
    """The attack bonus plays -- heroic tier, so +1 -- and so does the
    rider: `c.no_advantage` is exactly "your enemies cannot gain combat
    advantage against you", laid on the swing. A standing modifier and a
    printed trigger on one card, so the trigger is a `c.watch`.

    **The carve-out is written, and the old note had the mechanism right
    and the shape wrong.** It said `c.no_advantage` shuts every branch at
    once and nothing reopens one -- true, and the clause does not want a
    branch reopened. "Unless you use a power or another ability that states
    that you grant combat advantage" wants the whole suppression to stand
    down while such a grant exists, which is what a `when=` gate says.
    `query.advantage` asks the `no_advantage` key **first** and returns on
    it, so a gate that answers False there drops straight through to the
    routes below and the grant wins.

    Which routes count is the load-bearing part. An explicit grant lands
    either as `Relation.GRANTS_CA_TO` or as the `grants_ca_to` mod, and both
    are read here. A **condition** -- prone, dazed, stunned -- goes through
    `query.grants_ca` instead and is untouched by the gate, so it stays
    suppressed. That is the card: the carve-out names powers and abilities,
    not conditions, and the printed line is otherwise absolute."""
    me = c.me

    def holding(ctx: dict[str, Any]) -> bool:
        return bool(ctx.get("implement")) and _wielding(c, "w:holy-symbol")

    def not_granted(ctx: dict[str, Any]) -> bool:
        """True while nothing has explicitly granted this attacker the
        advantage -- so the suppression stands.

        Both routes are asked of **me** as the granter and the swinging
        creature as the beneficiary, which is the direction
        `query.advantage` reads them. The mod gets the same context, since
        a gated grant narrows on `attacker`.
        """
        foe = ctx.get("attacker")
        if foe is None:
            return True
        if c.world.relations.holds(Relation.GRANTS_CA_TO, me, foe):
            return False
        mods = c.world.get(me, Mods)
        return not (mods is not None and mods.items
                    and mods.total("grants_ca_to", ctx) > 0)

    c.bonus("attack", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=holding)

    def swung(ev: Any) -> None:
        row = get(ev.power)
        if (
            ev.attacker == me
            and row is not None
            and Keyword.IMPLEMENT in row.keywords
            and _wielding(c, "w:holy-symbol")
        ):
            c.no_advantage(on=me, until=When.SONT, when=not_granted)

    c.watch(AttackDeclared, swung, until=When.ENCOUNTER)

@power("f3566", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:ki-focus",))
def f3566(c: Cast) -> None:
    """Both halves. Heroic tier, so +1 each, and the damage half is gated
    on the target being bloodied rather than on the caster."""
    me = c.me

    def bloodied_foe(ctx: dict[str, Any]) -> bool:
        who = _victim(ctx)
        return (
            _wielding(c, "w:ki-focus")
            and who is not None
            and c.bloodied(on=who)
        )

    c.bonus("attack", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=lambda ctx: _wielding(c, "w:ki-focus"))
    c.bonus("damage", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=bloodied_foe)

@power("f3567", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you summon a creature with a shadow summoning power",
       on=Trigger(PowerUsed, _shadow_summoning, "you use a shadow summoning power"))
def f3567(c: Cast) -> None:
    """`Summoned` says who arrived and names no power, and `PowerUsed`
    names the power and fires above the body -- so neither alone is the
    sentence. Declaring on the use and arming a watcher for the arrival
    puts them together: the watcher is in place before the body runs,
    which is the one thing `PowerUsed` firing early is good for."""

    def arrived(ev: Any) -> None:
        if ev.actor != c.me:
            return
        c.bonus("attack", 1, on=ev.summon, until=When.ENCOUNTER, kind="feat")
        for d in ALL_DEFENCES:
            c.bonus(d, 1, on=ev.summon, until=When.ENCOUNTER, kind="feat")

    c.watch(Summoned, arrived, until=When.EOT)


@power("f3568", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3568(c: Cast) -> None:
    """A second race's power, chosen at build time, and then a shared
    once-an-encounter budget with `p8278`.

    **Both halves are recorded now.** `#1029` built the first --
    `Character.race2` holds the race `rt:r47-t1` picked and
    `Build.choices` carries `race2:<ref>` -- and the marker moved to the
    card's parenthetical rather than the row landing:

        "(if that race has more than one racial power, choose one of the
         powers, and you gain only that one)"

    `Character.race2_power` is that second decision, drawn beside the
    race and out of the same stream, because it is conditional on the
    race rather than independent of it. Over the 46 races `deal_race`
    draws from, 39 print exactly one racial power so the choice is
    forced, 6 print more than one, and `r41` prints none -- which is why
    an empty pick returns rather than raising. A revenant whose second
    race has no racial power gains nothing, which is what the card says.

    **And `query.build_choice` is how a row reads it**, which is the
    piece that was missing from all of this. `Build.choices` held
    `race2:` and `multiclass:` *specifically* so this row and `f1120`
    could read them -- the comment beside each says so -- and nothing
    could read a prefix, only confirm a value it already knew. So the
    key existed, the value existed, and the question was unaskable.

    The shared budget is `c.forbid` rather than `c.expend_row`, which the
    old note named. The printed sentence is *"you can use either that
    power or p8278, not both"*: using one must take the OTHER away, and
    spending is the wrong verb for that -- `expend_row` would charge the
    card the character did not use. `once=` spends the hold on the first
    use, which is the whole of "during each encounter".

    **A symbol of its own and deliberately not `chargen.power_choice()`**
    (`#1112`'s, 9 rows): that one records a sub-choice a *feat* offers,
    this one a sub-choice a *race* offers, and one symbol serving two
    needs is the mistake `CLAUDE.md` opens on."""
    pick = c.build_choice("race2_power")
    if not pick:
        return
    me = c.me
    c.grant_row(pick, on=me, until=When.ENCOUNTER)

    def spent(ev: PowerUsed) -> None:
        if ev.actor != me:
            return
        if ev.power == pick:
            c.forbid(SECOND_WIND_LIKE, on=me, until=When.ENCOUNTER)
        elif ev.power == SECOND_WIND_LIKE:
            c.forbid(pick, on=me, until=When.ENCOUNTER)

    c.watch(PowerUsed, spent, until=When.ENCOUNTER, on=me, label=c.ref,
            once=True)


# -- the dim light family ---------------------------------------------------


@power("f3569", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3569(c: Cast) -> None:
    """Asked at the moment the second wind happens, not when the feat arms:
    the creature may have moved into shadow since. `c.unlit` reads the
    square it is standing in then."""
    me = c.me

    def extra(ev: SecondWind) -> None:
        if getattr(ev, "actor", None) == me and c.unlit(on=me):
            # `of=`, not `on=`: `Cast.surge_value(of=None)` asks WHOSE
            # maximum, and `on=` is not a parameter of it at all -- so
            # this raised `TypeError` every time the trait fired. Found
            # by `scripts/typecheck.py` naming it as an out-of-scope
            # diagnostic on a file that changed for another reason
            # (`#1155`), which is exactly what that report is for: the
            # whole-scope run never reads `content/`.
            c.heal(c.surge_value(of=me) // 2, on=me)

    c.watch(SecondWind, extra, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f3570", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3570(c: Cast) -> None:
    """+1 to all defences while standing in dim light or darkness. The gate
    is live rather than settled when the feat arms -- `c.unlit` is asked each
    time the modifier is consulted, so walking into shadow turns it on."""
    for which in ALL_DEFENCES:
        c.bonus(which, 1, on=c.me, until=When.ENCOUNTER,
                when=lambda ctx: c.unlit())


@power("f3571", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you score a critical hit or drop a nonminion enemy",
       on=(
           Trigger(Hit, _i_crit, "you score a critical hit"),
           Trigger(Dropped, _i_dropped_a_nonminion, "you drop an enemy"),
       ))
def f3571(c: Cast) -> None:
    """Two printed triggers, so two declared ones. "Nonminion" qualifies
    only the second: a critical hit is a critical hit on anything."""
    c.conceal(on=c.me, until=When.EONT)


@power("f3572", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you reduce a nonminion enemy to 0 hit points",
       on=Trigger(Dropped, _i_dropped_a_nonminion, "you drop an enemy"),
)
def f3572(c: Cast) -> None:
    """"With a melee basic attack" is askable now: `Dropped.power` names
    the row that struck and `c.struck_by(basic=True)` is the reading.
    Before it the row answered any killing blow, including ongoing
    damage. The nonminion clause is declared."""
    ev = c.trigger
    if not c.struck_by(ev, basic=True):
        return
    others = [e for e in c.within(2, side="enemy") if e != ev.actor]
    foe = c.whom(others, "who else is hurt", to="harm", hp=c.con_mod)
    if foe is not None:
        c.flat(c.con_mod, dtype=DamageType.NECROTIC, on=foe)


@power("f3573", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       )
def f3573(c: Cast) -> None:
    """"You ignore difficult terrain in squares of dim light or darkness."

    **Written on `c.ignores_difficult(unlit=True)`.** The marker's
    diagnosis was exact and is why the parameter has the shape it does:
    `when=` is a **move kind** (`movement.PRICED_KINDS`), `kind=` is a
    terrain label and `made_by=` a provenance, so none of the three could
    ask about the *square* -- and `Movement.ignores` is a set of labels
    with nowhere to hang a predicate. There is one now, and
    `World.difficult` asks `query.light_level` per rough square only when
    something laid it.

    **The parameter is `unlit=` and the marker said `in_light=`, which is
    the wrong way round.** The card frees the *dim and dark* squares, so a
    reader of the old name would have built the complement -- rough going
    free in the light, which is no card at all.

    Ungated this would be free movement over every sort of rough ground
    anywhere, which is the far bigger feat the marker warned about."""
    c.ignores_difficult(unlit=True, on=c.me)


@power("f3574", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a shadow summoning power",
       on=Trigger(PowerUsed, _shadow_summoning, "you use a shadow summoning power"))
def f3574(c: Cast) -> None:
    """No printed limit, so `AT_WILL`: a triggered `action=NONE` row
    spends a use every time it fires, and `ENCOUNTER` would answer the
    first summon of the fight and nothing after it."""
    c.temp_hp(5, on=c.me)


@power("f3575", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you spend an action point to take an extra action",
       on=Trigger(ActionPointSpent, _i_spent_a_point, "you spend an action point"))
def f3575(c: Cast) -> None:
    """"Until the end of your current turn" is `When.EOT`, which is the
    turn the point was spent in."""
    c.insubstantial(on=c.me, until=When.EOT)


@power("f3576", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit an enemy with a melee weapon attack",
       on=Trigger(Hit, _i_hit_in_melee_with_a_weapon, "you hit in melee"))
def f3576(c: Cast) -> None:
    c.no_healing(on=c.trigger.target, until=When.EONT)


@power("f3577", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       narrative=("skill:endurance", "skill:acrobatics"))
def f3577(c: Cast) -> None:
    """Ignoring icy ground is the half that plays -- `c.ignores_difficult`
    takes the sort of ground by name. The two circumstances are weather
    and footing: nothing rolls endurance against cold on a board that has
    no weather, and the acrobatics check is for staying upright while
    walking, which is not a thing a fight ever asks. Neither is a gap."""
    c.ignores_difficult("ice", on=c.me, until=When.ENCOUNTER)


# -- the r33 run, whose racial powers are refs the tree does not hold -------


@power("f3578", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you return to play after using p14073",
       on=Trigger(PowerUsed, _used("p14073"), "you use p14073"))
def f3578(c: Cast) -> None:
    """**Written: the moment is announced, and the marker was a general
    absence that is false.** It read `todo=("c.on_return_to_play()",)` on
    the ground that *"a creature that leaves the board and comes back does
    so through `World.spawn`, which emits `Summoned` only for a summon"*.
    That is true of a summon and irrelevant here, because this card names
    exactly one way of leaving: `p14073`, which does not despawn anybody.
    It lays `c.condition(Condition.REMOVED, until=When.SONT)`, so coming
    back is that hold lapsing -- `durations.end` lifts it through `_lift`,
    which emits `ConditionEnded`. `p14073`'s own docstring already said so
    in words: *"Coming back into play is the `REMOVED` condition lapsing"*.
    `_provokes_on_standing` below is the same reading of the same event for
    standing up out of prone.

    So the shape is `f3567`'s: declare on the use and arm the watcher the
    use's own effect will trip. `PowerUsed` is announced **above** the
    body, so the watch is standing before `p14073` removes anybody -- which
    is the one thing that early announcement is good for.

    `AT_WILL`, as `f3571`, `f3572` and `f3574` are: the card prints no
    limit of its own, and on a triggered `action=NONE` row an `ENCOUNTER`
    header is a narrowing the page did not print. `p14073` has one use a
    fight, so nothing is loosened by it either.

    The watch is not narrowed to `ev.why`: the hold can also be cured or
    dispelled early, and the card asks only that the character be back.
    `once=True` because the hold lapses once -- and because the handler
    lays an effect, so a firing that does nothing (some other condition
    ending) does not spend it.

    Partial rather than total concealment is `c.conceal`'s default, which
    is the -2 the page prints rather than the -5."""
    me = c.me

    def back(ev: Any) -> None:
        if ev.target == me and ev.condition is Condition.REMOVED:
            c.conceal(on=me, until=When.EONT)

    c.watch(ConditionEnded, back, until=When.ENCOUNTER, once=True,
            label=c.ref)


@power("f3579", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="a creature is damaged by your aura",
       on=Trigger(DamageApplied, _the_aura_bit, "your aura damages a creature"))
def f3579(c: Cast) -> None:
    """`p14074` and its aura `x6_679` are refs no file declares yet, so
    this fires the day they land and not before -- the same bet the tree
    already takes on a card handed over by ref before it is written."""
    c.weakened(on=c.trigger.target, until=When.EONT)


@power("f3580", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a r33 racial power",
       on=Trigger(PowerUsed, _used_any(*R33), "you use a r33 racial power"))
def f3580(c: Cast) -> None:
    """The race's thirteen powers are declared and a character takes one
    of them, so the manifestation the gate names is whichever of these
    it uses. The defence context is handed `power`, so "against melee
    and ranged attacks" is a gate on the shape of the row coming in."""

    def melee_or_ranged(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        kind = row.reach.kind if row is not None and row.reach is not None else ""
        return kind in ("melee", "ranged", "melee_or_ranged")

    for which in (AC, FORT, REF, WILL):
        c.bonus(which, 2, on=c.me, until=When.EONT, when=melee_or_ranged)


@power("f3581", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="immediately after you use p14075",
       on=Trigger(PowerResolved, _used("p14075"), "you use p14075"))
def f3581(c: Cast) -> None:
    """"Immediately after you use" is `PowerResolved`, not `PowerUsed`:
    the latter is announced above the body, where the power has not
    happened yet."""
    c.shift(2)


# -- swaps and borrowed class features --------------------------------------


def _loses_a_use_for_a_power(
    c: Cast, price: str, *, usage: object = None,
) -> str:
    """"You lose one use of <price>. In exchange, you gain a power of your
    choice" -- the shape `f3582` and `f3588` share.

    The pool is **this card's class at this character's level or lower**,
    which is why it is built here rather than passed as `cls=`:
    `c.borrow_row`'s own filter matches an exact level, and both cards say
    *"your level or lower"*.

    **The class is read off the priced row's header**, not written down and
    not looked up: `f3582` says *"from your class"* and the card it charges
    is one of that class's, and `f3588` names `c6`, whose power is the row
    it charges. One ref answers both, nothing in this file has to carry a
    class name, and the day the two disagree the pool comes back empty
    rather than wrong.

    **The price is charged only if something was taken.** *"In exchange"*
    is one transaction, and a character offered an empty pool has nothing
    to exchange -- which is also what keeps this from silently costing a
    use on a board that cannot serve it.
    """
    from combat_engine.engine.dsl import REGISTRY

    want = REGISTRY[price].cls
    mine = c.level
    among = [
        ref
        for ref, p in REGISTRY.items()
        if p.cls == want and p.attack is not None and not p.todo
        and re.fullmatch(r"p\d+", ref)
        and p.level is not None and 1 <= p.level <= mine
        and (usage is None or p.usage is usage)
        and ref != price
    ]
    taken = c.borrow_row(among=among, uses=0)
    if taken:
        with c.credit(c.ref):
            c.fewer_uses(price, 1)
    return taken


@power("f3582", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which encounter power do you take in exchange?",))
def f3582(c: Cast) -> None:
    """"You lose one use of p12668. In exchange, you gain an encounter
    attack power of your choice, from your class and your level or lower."

    **Written, and the marker named a facility that was already there.**
    It read *"not a swap: what goes back is one use of a row rather than
    the row, and what comes the other way is a power of your choice rather
    than a card. `Swap` names a card's price; this names neither end"* --
    correct about `Swap` and wrong that nothing else answers.

    Both ends exist. `c.borrow_row(among=)` is the choice, and its own
    docstring makes the argument for using it on a build-time pick:
    *"inside one encounter a choice made at arming and a choice made at
    character creation are the same choice"*. `c.fewer_uses` is the price,
    and it is new -- `c.more_uses` refused anything `<= 0`, so the printed
    direction of the one verb that writes an allowance was unwritable.

    At heroic tier `p12668` prints **one** use, so losing it refuses the
    row outright: `dsl.usable` reports *"used 0 of 0"*. That reads harshly
    and is what the sentence says."""
    _loses_a_use_for_a_power(c, "p12668", usage=ENCOUNTER)


@power("f3583", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which weapon training do you take?",))
def f3583(c: Cast) -> None:
    """One 7th-level class feature of either of two other builds, chosen
    from the six options the two of them print between them.

    Re-aimed off the multiclass symbol, and then off the taxonomy symbol:
    the verb is `c.borrow_row(among=...)` and the list is half there.

    **One gap now, not two, and the ETL half is already paid.** Both
    builds' options are in the database: one build's are
    `cf:fighter-knight-f9s0`-`s2` and the other's are
    `cf:fighter-slayer-f21s0`-`s2`. So the only thing left is that neither
    parent is **declared** in this tree, which is what the remaining symbol
    names.

    **Re-pointed off the heading, which is a marker that could never have
    gone green.** It named `cf:fighter-knight-f9`, and that ref's whole
    spec in `class_feature` is one introductory sentence -- "you gain one
    of the benefits of your choice" -- with no mechanics in it, so nothing
    will ever declare it and `todo.py` would have gone on reporting this
    row as waiting on the day the three real options landed. Exactly
    `f3589`'s fault, whose note is the worked example, and the convention
    `f3590` and `f3591` already follow: **the symbol names the family's
    first option, never the `-f<N>` heading.** Measured off the database
    rather than inferred -- the heading and its three `s<N>` options are
    all four present, and `-f9`'s spec is the sentence quoted above.

    Still **one** symbol for two builds' families, deliberately: the gap is
    "there is nothing for `among=` to hold", which is one condition and
    goes away when either family is written -- at which point the row can
    offer what exists. `cf:fighter-knight-f9s0` is what resolves when
    somebody starts on it, the way `BERSERKER_FORM` names its family by
    its first member.

    **The retired second symbol was `etl.build.keeps_sections_with_options`,
    and the behaviour it waited for exists.** The note here said the other
    build's three were "absent from the database altogether" because
    `_section_rows` skips the section on `_POWER_LIST`. That guard is real
    and it does fire -- but #812 added the half this row never saw: a
    skipped section **that carries sub-marks is deferred**, and the caller
    re-emits it after every section at an ordinal above the class's
    maximum. Hence ordinal 21 rather than ordinal 9, which is route (2)'s
    stated price -- "the ref order stops matching the printed order for
    these 94". Written out in words rather than backticked, because
    `scripts/refs.py` reads a backticked f-number in prose as a *feat* ref
    and that one resolves to nothing -- the first spelling of this note
    turned that instrument red, and the second did it again inside the
    sentence explaining the first.

    Measured on the rebuilt database rather than inferred: 3 sub-options
    under each build, named as the page prints them.

    Worth keeping about marker spelling: the symbol was
    `etl.build._POWER_LIST` for one commit and `todo.py` was right to go
    red, because that constant is present and a marker naming it can never
    be satisfied by arriving. Its replacement named a *behaviour*, which
    `todo.py` cannot detect either -- so it outlived the gap by silence
    rather than by being wrong on the day. A marker naming behaviour is a
    marker nothing can retire.

    **Written: all six options are declared, unmarked and `action=NONE`.**
    `#642`'s chassis wave landed both families, which is what the symbol
    was waiting for -- it named `cf:fighter-knight-f9s0` precisely so the
    day either family arrived would turn `todo.py` red, and it did. The
    body is `f3585`'s shape with a six-item `among=` and no cost: this
    card takes nothing away, where `f3585` trades a feature for the one it
    borrows.

    **`uses=0`, for `f3585`'s reason and measured on these six.** The
    default of 1 is the multiclass sentence -- a borrowed at-will capped
    at one use a fight -- enforced by forbidding the row after one
    `PowerUsed`. All six of these are standing traits that
    `turns.arm_traits` spends on arming, so the default would forbid the
    benefit at the moment it arrived.
    """
    c.borrow_row(
        among=(
            "cf:fighter-knight-f9s0",
            "cf:fighter-knight-f9s1",
            "cf:fighter-knight-f9s2",
            "cf:fighter-slayer-f21s0",
            "cf:fighter-slayer-f21s1",
            "cf:fighter-slayer-f21s2",
        ),
        uses=0,
        until=When.ENCOUNTER,
    )


@power("f3584", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, swap=Swap(1, Usage.ENCOUNTER))
def f3584(c: Cast) -> None:
    """Loses a known encounter power to gain `p12668`. `chargen` takes
    the one that goes back when the character is built; the body hands
    the card over."""
    c.grant_row("p12668", on=c.me, until=When.ENCOUNTER)


@power("f3585", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which school of magic do you take?",))
def f3585(c: Cast) -> None:
    """Trades `cf:wizard-arcanist-f0` for one of the six benefits printed
    under `cf:wizard-mage-f0`.

    Both halves, which is what the row was holding out for: writing the
    cost alone would leave a wizard strictly worse off than one who never
    took the feat. The cost is a declared row and `c.forbid` takes it away
    for the fight; the six benefits are declared in `features/arcanist.py`
    and unmarked, so `among=` has a list to pick from.

    **`uses=0`, against `c.borrow_row`'s default of 1.** That default is
    the multiclass sentence -- a borrowed at-will capped at one use per
    fight -- and it works by forbidding the row after one `PowerUsed`. A
    class feature prints no such cap, and these six are standing traits
    that `turns.arm_traits` spends on arming, so the default would forbid
    the benefit at the moment it arrived."""
    c.forbid("cf:wizard-arcanist-f0", on=c.me, until=When.ENCOUNTER)
    c.borrow_row(
        among=(
            "cf:wizard-mage-f0s0",
            "cf:wizard-mage-f0s1",
            "cf:wizard-mage-f0s2",
            "cf:wizard-mage-f0s3",
            "cf:wizard-mage-f0s4",
            "cf:wizard-mage-f0s5",
        ),
        uses=0,
        until=When.ENCOUNTER,
    )


#: The six schools `f3585` may borrow, in the order their refs number them.
#: Read as a **prefix plus index** rather than parsed, because the three
#: families are parallel by construction: the school chosen as
#: `cf:wizard-mage-f0sN` has its later benefits at `-f4sN` and `-f6sN`.
_MAGE_SCHOOL = "cf:wizard-mage-f0s"


def _chose_a_school(c: Cast, family: str) -> None:
    """Grant the `family` benefit for the school `f3585` borrowed.

    **The pick is recorded and this reads it**, which is the correction that
    unblocked `f3586` and `f3587`. Their marker said
    `chargen.feature_choice()` -- a per-character sub-choice store that did
    not exist -- and `f3585` is written, unmarked, and calls
    `c.borrow_row(among=(the six schools))`, which **stores** what it took.
    `c.stored_row(of="f3585")` is the reader. #1085.

    **Arming order is why this is a function and not one line in two
    bodies**, and it is `_borrowed`'s problem in `general_l.py` exactly:
    all three rows of this chain arm as traits, `turns.arm_traits` walks
    them in its own order, and on some orders `f3585` has not borrowed yet
    when these two arm. Reading the store at arming time is right for only
    half the orders and nothing says which this build got.

    So: lay now if the pick is recorded, and otherwise wait for the write.
    `c.borrow_row` announces `RowStored` at the end of its own arming, so
    the watch is armed in time in the first order and the event has already
    passed in the second.

    A school with no recorded pick lays nothing, which is the honest
    direction: a character on another build never took `f3585`, so there is
    no school and no benefit. **That comes from `lay` never being called,
    not from the `startswith` guard inside it** -- a plant that broke the
    guard stayed green, because with no pick neither branch reaches `lay`
    at all. The guard is defensive against a store holding something
    `f3585` never writes, and nothing exercises it today.
    """
    me = c.me

    def lay(pick: str) -> None:
        if not pick.startswith(_MAGE_SCHOOL):
            return
        c.grant_row(f"{family}{pick[len(_MAGE_SCHOOL):]}", on=me,
                    until=When.ENCOUNTER)

    held = c.stored_row(of="f3585")
    if held:
        lay(held)
        return

    def stored(ev: RowStored) -> None:
        if ev.actor == me and ev.holder == "f3585" and ev.row:
            lay(ev.row)

    c.watch(RowStored, stored, until=When.ENCOUNTER, on=me, label=c.ref,
            once=True)


#: The nine domains `f3589` may borrow, as a prefix plus index, for the same
#: reason `_MAGE_SCHOOL` is read that way: the three families are parallel by
#: construction, so the domain taken as `cf:cleric-warpriest-f1sN` has its
#: later benefits at `-f5sN` and `-f8sN`. Checked against the registry rather
#: than assumed -- all nine of each of the three families are declared.
_WARPRIEST_DOMAIN = "cf:cleric-warpriest-f1s"


def _chose_a_domain(c: Cast, family: str) -> None:
    """Grant the `family` benefit for the domain `f3589` borrowed.

    `_chose_a_school` above, one chain over, and deliberately the same
    shape: `f3589` calls `c.borrow_row(among=(the nine domains))`, which
    **stores** what it took, and `c.stored_row(of="f3589")` is the reader.
    Both of these rows' notes had already located the fix and named what
    was left -- *"the body stays unwritten until the nine exist; it is
    four lines once they do, by prefix and index exactly as
    `_chose_a_school` does it"* -- and the nine now exist, so this is
    those four lines.

    **Arming order is why this is a function rather than a line in two
    bodies.** All three rows of the chain arm as traits, `turns.arm_traits`
    walks them in its own order, and on some of those orders `f3589` has
    not borrowed yet when these two arm. Reading the store at arming time
    is right for only half the orders and nothing says which this build
    got, so the read happens now if the pick is recorded and on
    `RowStored` otherwise -- `c.borrow_row` announces it at the end of its
    own arming, which covers the other half.

    A character with no recorded pick lays nothing, which is the honest
    direction: it never took `f3589`, so there is no domain and no
    benefit. As with `_chose_a_school`, that falls out of `lay` never
    being called rather than out of the `startswith` guard, which is
    defensive against a store holding something `f3589` never writes.
    """
    me = c.me

    def lay(pick: str) -> None:
        if not pick.startswith(_WARPRIEST_DOMAIN):
            return
        c.grant_row(f"{family}{pick[len(_WARPRIEST_DOMAIN):]}", on=me,
                    until=When.ENCOUNTER)

    held = c.stored_row(of="f3589")
    if held:
        lay(held)
        return

    def stored(ev: RowStored) -> None:
        if ev.actor == me and ev.holder == "f3589" and ev.row:
            lay(ev.row)

    c.watch(RowStored, stored, until=When.ENCOUNTER, on=me, label=c.ref,
            once=True)


@power("f3586", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3586(c: Cast) -> None:
    """The second step of the `f3585` chain: no cost, and the one of the six
    benefits under `cf:wizard-mage-f4` that belongs to the chosen school.

    **Written, and the marker it carried was pointed at a facility that did
    not need to exist.** It said `chargen.feature_choice()` -- *"that
    choice is not recorded anywhere this row can read it"* -- and the
    choice **is** recorded: `f3585` takes its school with `c.borrow_row`,
    which stores the pick, and `c.stored_row(of="f3585")` reads it. #1085
    has the measurement.

    The old note's warning stands and is honoured: offering the six over
    again would let a character take a second school's benefit, which is a
    row stronger than its printed line. This grants exactly the one the
    school names, by index, so a second school is unreachable by
    construction rather than by a guard.

    `_chose_a_school` carries the arming-order half; see its note."""
    _chose_a_school(c, "cf:wizard-mage-f4s")


@power("f3587", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3587(c: Cast) -> None:
    """The third step of the `f3585` chain: `cf:wizard-mage-f6`'s benefit
    for the school `f3585` chose.

    Written, by the same reading as `f3586` -- the school is recorded and
    `_chose_a_school` grants the matching option.

    **Finished now, and the hold cleared from underneath it.** This carried
    `dropped=("cf:wizard-mage-f6s5",)` because one of the six options it
    may grant was itself unfinished, so a character who chose that school
    got a grant refused in play -- five of six schools played. `#1103` put
    the area on `events.PowerUsed`, `cf:wizard-mage-f6s5` is written, and
    **all six play**.

    Worth noting as a chain rather than a coincidence: an engine field
    unblocked a class feature, which unblocked this feat. `todo.py` is what
    said so -- it reported the feature arriving the moment the marker came
    off, and then reported this row still holding the feature's own ref.

    **This docstring carried a census of my own that was wrong, and
    correcting it is worth more than the census was.** It said the original
    note -- *"four of the six options are declared and two are not"* -- was
    wrong in both directions, on the strength of a count that read:

        s1 s2 s3 declared, s4 and s5 written now, s6 absent from the
        compendium, so the feature prints five options and not six

    Every option ref is **zero-based**: the family is `s0` through `s5`,
    which **is** six. So `s6` was never supposed to exist, "absent from the
    compendium" was a tautology rather than a finding, and the four that
    were declared before this chain was touched were `f6s0` through
    `f6s3` -- exactly four of six. **The original note was right and the
    correction was the error.** Measured off `dsl.REGISTRY` and against
    `064369be~1`, not reasoned about a second time.

    What is true and did come out of that pass: `f6s4` was filed on `#581`
    as an engine gap -- *"concealment as a state, not the penalty it
    confers"* -- and both readers it needed had existed since `#500`
    (`query.concealment_of` and `c.gains_advantage`), so it was writable
    and nothing had looked again. `f6s5` **was** the real hold, and its
    marker named an **event field** rather than a verb: the card turns the
    area of the attack into a zone and `events.PowerUsed` carried no area.
    It carries one now. #1103."""
    _chose_a_school(c, "cf:wizard-mage-f6s")


@power("f3588", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which power do you take in exchange?",))
def f3588(c: Cast) -> None:
    """`f3582` for the other class's row, and the same two ends.

    One difference, and it is in the card rather than in the code:
    `f3582` names *"an encounter attack power"* and this one names only
    *"a c6 attack power ... of your level or lower"*, with no usage at
    all. So the pool is every attack power of that class at or below the
    character's level, which is why `usage=` is left off here and passed
    on `f3582`.

    `c6` is `p12710`'s own class, so the helper reads it off the ref this
    card charges rather than carrying a class name."""
    _loses_a_use_for_a_power(c, "p12710")


@power("f3589", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       asks=("Which domain do you take?",))
def f3589(c: Cast) -> None:
    """Trades `cf:cleric-templar-f1` -- a declared row -- for one of the
    nine domain features printed under `cf:cleric-warpriest-f1`.

    **The same shape as `f3585` and now the same answer.** This said the
    nine options were "in the database and none of them is declared", so
    `among=` would be filtered empty; all nine `cf:cleric-warpriest-f1s0`
    through `-s8` are declared rows with bodies, four clean and five
    carrying `dropped=`, which plays. `c.borrow_row` filters `among` on
    `todo=` and on what the character already holds, and a dealt cleric
    holds the templar features rather than these, so the pool is the nine.

    **Measured on a dealt character, because the audit board cannot see
    this half.** `chargen.loadout("cleric", 1, who_chassis="templar")` deals
    the four `cf:cleric-templar-f<N>` and **none** of the nine -- the
    chassis filter is `_chassis_map`, and `class_feature.build` says
    `Warpriest` for all nine -- so on four seeds the borrow takes
    `cf:cleric-warpriest-f1s0` and `c.stored_row(of="f3589")` reads it back.
    On `audit.board` it takes **nothing**: that board deals *every* level-0
    row of the class (`p.cls == cls and p.level == 0`, deliberately, so a
    row can satisfy its own precondition), the cleric therefore holds all
    nine already, and `c.borrow_row`'s `ref not in held` filter empties the
    pool and returns `""`. So `audit.py`'s "fires and does something" for
    this row is earned by the `c.forbid` below alone, and a reader must not
    take it as evidence the borrow works. The dealt-character probe is what
    says that.

    `uses=0` for `f3585`'s reason: these are standing traits that
    `turns.arm_traits` spends on arming, and the default cap of one use
    would forbid the benefit at the moment it arrived.

    **Re-marked, and the marker it carried could never have gone green.** It
    read `todo=("cf:cleric-warpriest-f1",)`, and two separate things were
    wrong with that:

    * `todo=` means nothing works and the row is refused in play. The body
      below is written and plays -- the cost is paid and one of the nine is
      borrowed -- so two of the card's three sentences are honoured. That is
      `dropped=`, and while it said `todo=` the row was refused for a gap
      that is one clause rather than the whole of it.

      **The draw moves by one row and the dealt hand did not move**, which
      is the cost a `todo=` to `dropped=` change always owes --
      `choices._legal_feats` filters on `not REGISTRY[ref].todo`, so an
      un-refused feat becomes drawable and `choices.py` scores
      `carries_a_marker` at -3.0. Measured in **two processes**, because
      `_legal_feats` is `lru_cache`d and both arms in one process read the
      first arm's answer: a templar cleric's legal pool is **253** with
      `todo=` and **254** with `dropped=`, and `chargen.feats_for` drafts
      `f3589` in **0 of 25** seeded cleric draws. So nothing in the hand
      changed in that sample; a `replay` and `api_smoke` check still belong
      to whoever owns the gate, not here.
    * `cf:cleric-warpriest-f1` is **the heading, not the thing this row
      needs**. `scripts/leaks.py`'s own note on this ref says it: *"The
      group's ref names the heading; the nine sub-options under it are the
      rows a feat is gated on."* It does exist in `class_feature` -- so
      "absent from the database" would be the wrong argument -- and what it
      carries is the group's introductory sentence rather than any
      mechanics, which is why nothing has declared it and nothing needs to.
      Declaring it would not make this row writable; the nine options did.

      So the marker was blind in the only direction that matters. Measured:
      with all nine `-f1s<N>` declared, `todo.py` reports **0 ARRIVED** for
      a marker naming `cf:cleric-warpriest-f1`, and pointing the same marker
      at `cf:cleric-warpriest-f1s1` reports `ARRIVED` at once. Reporting the
      day a wanted thing lands is the one job `todo.py` has, so this row sat
      refused on a facility that had already arrived. Same shape as
      `chargen.CLASSES.vampire` in `#1118`: silent in both directions, and
      indistinguishable from a row legitimately still waiting.

    **The third printed sentence is written now, and the census that stood
    here was low.** It read *"five of the nine -- `s1`, `s2`, `s3`, `s6`,
    `s7` -- hand their domain's cards over"*. An `ast` walk over all nine
    bodies says **nine of nine** call `c.grant_row`, so the exposure was
    the whole list rather than a majority of it, and a cleric borrowing
    any domain got that domain's cards as well -- strictly better than
    print, and silent, because the borrow and the grant are each correct
    on their own. Counted with a walk and not a substring, which is
    `#1093`'s lesson: a docstring naming the verb is a `Constant` and not
    a `Call`.

    `c.borrow_row(powers=False)` is the hold, which is what the marker
    named. It writes `Powers.grants_blocked` and `c.grant_row` consults
    it, which is the only place that can work -- the grant happens when
    `turns.arm_traits` runs the borrowed trait, long after this body has
    returned -- and the borrow's own effect takes the entry away with it.

    The alternatives rejected before still read correctly and are kept,
    because each is a thing the next reader will reach for:

    * `c.forbid` is the wrong shape: it refuses a row the creature
      *has*, where the sentence stops the card arriving at all, and a
      cleric that already knew one would lose its own.
    * `c.grant_row` emits **no event** -- it applies an `Effect` labelled
      `"<ref> grants <ref>"` -- so this row cannot watch for what the
      borrowed feature handed over and take it back.
    * `vocab.py --find granted` and `--find grants row` turn up no reader
      asking which rows a feature grants.
    * Naming the domains' power refs here would read them out of the
      bodies in `features/warpriest.py` rather than off this card, and would
      go wrong the next time one of those bodies changed what it deals."""
    c.forbid("cf:cleric-templar-f1", on=c.me, until=When.ENCOUNTER)
    c.borrow_row(
        among=(
            "cf:cleric-warpriest-f1s0",
            "cf:cleric-warpriest-f1s1",
            "cf:cleric-warpriest-f1s2",
            "cf:cleric-warpriest-f1s3",
            "cf:cleric-warpriest-f1s4",
            "cf:cleric-warpriest-f1s5",
            "cf:cleric-warpriest-f1s6",
            "cf:cleric-warpriest-f1s7",
            "cf:cleric-warpriest-f1s8",
        ),
        uses=0,
        # The third printed sentence: the feature comes across, the cards
        # it deals do not. All nine call `c.grant_row` in their own
        # bodies, so without this a borrowed domain hands the cleric its
        # powers as well.
        powers=False,
        until=When.ENCOUNTER,
    )


@power("f3590", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3590(c: Cast) -> None:
    """The second step of the `f3589` chain: the `cf:cleric-warpriest-f5`
    feature of the domain `f3589` chose.

    **One gap now, not two, and the one that went was the readback.** This
    carried `chargen.feature_choice()` as well, on the premise that *"the
    domain `f3589` settled on is not recorded anywhere this row can read"*.
    That is the same premise `#1085` falsified for `f3586` and `f3587` one
    chain over: `c.borrow_row` **stores** what it took, and
    `c.stored_row(of=...)` is the reader. `f3589` now borrows among the nine
    `cf:cleric-warpriest-f1s<N>`, so `c.stored_row(of="f3589")` answers, and
    `_chose_a_school` above is the whole shape this row wants -- including
    the arming-order half, which is the part that is easy to get wrong:
    `turns.arm_traits` may reach this row before `f3589` has borrowed, so a
    bare read at arming time is right for only half the orders and the
    `RowStored` watch covers the rest.

    Measured rather than reasoned: on a templar cleric dealt by
    `chargen.loadout`, `f3589`'s `c.borrow_row` takes
    `cf:cleric-warpriest-f1s0` and `c.stored_row(of="f3589")` hands that ref
    back, on four seeds. Note that it answers `""` on an `audit.board`
    cleric, and for a reason that is the board's rather than this chain's --
    see `f3589`'s note.

    **And the nine now exist, so this is written.** The hold was that
    `class_feature` held all nine `cf:cleric-warpriest-f5s0` through `-s8`
    and none was declared, so the grant would have handed over a ref no row
    stands behind -- `c.grant_row` does not consult the registry, so it
    would have appended a dead ref to `Powers.known` and reported success.
    `#642`'s chassis wave declared all nine, and the body is the four lines
    this note predicted: `_chose_a_domain`, by prefix and index exactly as
    `_chose_a_school` does it.

    **The symbol named the first option and not the family heading**, which
    is the correction `f3589` above is the worked example of, and it is why
    `todo.py` went red the day the options landed rather than staying quiet.
    `cf:cleric-warpriest-f5` is in `class_feature` and carries only the
    group's introductory sentence, so nothing will ever declare it and a
    marker naming it could not have gone green."""
    _chose_a_domain(c, "cf:cleric-warpriest-f5s")


@power("f3591", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3591(c: Cast) -> None:
    """The third step of the `f3589` chain, and `f3590`'s remaining gap one
    tier up: the nine `cf:cleric-warpriest-f8s<N>` are in the database and
    none is declared.

    The choice half is answered here too -- the domain is still the one
    `f3589` chose, and `c.stored_row(of="f3589")` reads it back. See
    `f3590`'s note for both halves and for why the symbol named `-f8s0`
    rather than the `-f8` heading.

    **Written now that the nine `-f8sN` are declared**, by the same helper
    and for the same reason: one chain, one arming-order problem, one
    answer. The only difference between this row and `f3590` is which
    family it grants out of."""
    _chose_a_domain(c, "cf:cleric-warpriest-f8s")


@power("f3592", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, swap=Swap(1, Usage.ENCOUNTER))
def f3592(c: Cast) -> None:
    """Loses a known rogue encounter power to gain `p12710`."""
    c.grant_row("p12710", on=c.me, until=When.ENCOUNTER)


# -- the water, and the armour proficiencies --------------------------------


@power("f3594", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3594(c: Cast) -> None:
    """All of it now. `c.set_origin` writes onto `kinds_of`, which is
    what `c.is_kind` reads, so "you are considered an aquatic creature"
    is sayable and the gate below reads the same word back on the other
    side. Breathing underwater has no combat consequence, so there is
    nothing dropped with it."""
    me = c.me
    c.set_origin("aquatic", on=me, until=When.ENCOUNTER)
    c.mode("swim", 5, on=me, until=When.ENCOUNTER)
    c.bonus(
        "attack", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            c.terrain("aquatic")
            and (who := _victim(ctx)) is not None
            and not c.is_kind("aquatic", on=who)
        ),
    )


f3595 = _proficiency("f3595", "a95")
f3596 = _proficiency("f3596", "a98")
f3597 = _proficiency("f3597", "a94")
f3598 = _proficiency("f3598", "a97")
f3599 = _proficiency("f3599", "a96")
f3600 = _proficiency("f3600", "a93")
f3601 = _proficiency("f3601", "a99")


# -- power strike, and the weapon groups that ride on it --------------------


@power("f3602", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you miss with a weapon attack using an axe",
       on=Trigger(Miss, _i_missed_with_an_axe, "you miss with an axe"))
def f3602(c: Cast) -> None:
    """The price is a use of `p12668`, which has exactly one. `c.forbid`
    is how that use is spent -- nothing decrements another row's budget,
    and taking the row away for the fight is what spending its only use
    comes to -- and `_spend_once` is what keeps this row from doing it
    twice, since the header may not."""
    ev = c.trigger
    if not _spend_once(c, c.ref) or not c.may("expend p12668"):
        return
    c.forbid("p12668", on=c.me, until=When.ENCOUNTER)
    c.flat(5, on=ev.target)


@power("f3603", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3603(c: Cast) -> None:
    """Flail is a printed group the weapon table carries and `chargen`
    now deals, so the attack bonus plays. Heroic tier, so +1.

    **Both halves now, and the marker it carried was the shape that is
    most often wrong.** It read `dropped=("c.instead_of_slide()",)` and
    argued a general absence -- *"nothing offers a choice at the moment
    another row's slide is about to happen"*. `ForcedMove` is exactly
    that: a `Decision`, carrying `source`, `target`, `how` and the
    `power` doing the shoving, and `movement` reads the refusal back
    (`if world.bus.emit(shove, settle).cancelled`). `f2796` in
    `warden_b.py` is the worked sibling -- it refuses a named row's slide
    at `Window.BEFORE` and pulls instead -- so the facility was in the
    tree and in use before this marker was written. No name search could
    have found it: the verb it wanted is not called anything like a slide.

    The second clause is kept honest rather than widened, which is what
    the old note was really protecting:

    * **Instead of, not as well as.** `ev.cancel` is what makes the slide
      not happen, so the prone replaces it. Laying prone without the
      refusal would be the stronger row the old note warned about.
    * **The choice is offered.** `c.may`, as `f2796` has it, so a
      controller that would rather have the slide keeps it. `default=True`
      -- the trade costs this character nothing, unlike `f3621`'s, which
      spends an ally's surge and so declines by default.
    * **"When you hit with a melee weapon attack using a flail" is a gate
      on the blow, not on the shove.** `ForcedMove` says which power is
      shoving and nothing about how that power rolled, and plenty of rows
      slide off an Effect line with no hit at all. So the `Hit` is latched
      first -- `_i_hit_in_melee_with_a_weapon` plus the same `_holding`
      read the bonus above uses -- and a shove is only answered for the
      `(power, target)` pair that actually landed. A slide of somebody the
      flail did not hit goes through untouched.
    * **The latch is spent once and cleared at `PowerResolved`.** "Instead
      of sliding it" is one slide, and a use that is over cannot still be
      owed a prone -- otherwise a row sliding the same victim again on a
      later turn would collect this a second time. The store is a dict
      closed over by the handlers, so it belongs to this arming rather
      than to `id(c.world)`.

    `Window.BEFORE` because the refusal has to be in before `settle` runs.
    The bonus stays a standing modifier and the rider is armed with
    `c.watch` rather than declared, since a row may not hold a printed
    trigger and a standing modifier both."""
    me = c.me
    c.bonus("attack", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=lambda ctx: _holding(c, "flail"))

    # The victim of the most recent qualifying blow, by the power that
    # struck it. Read by `instead`, emptied the moment that use ends.
    landed: dict[str, int] = {}

    def hit(ev: Any) -> None:
        if _i_hit_in_melee_with_a_weapon(c.world, me, ev) and _holding(c, "flail"):
            landed[ev.power] = ev.target

    def instead(ev: Any) -> None:
        if ev.source != me or ev.how is not Forced.SLIDE:
            return
        if landed.get(ev.power) != ev.target:
            return
        if not c.may("knock the target prone instead of sliding it", on=ev.target):
            return
        del landed[ev.power]
        ev.cancel("knocked prone instead")
        c.prone(on=ev.target)

    def spent(ev: Any) -> None:
        if ev.actor == me:
            landed.pop(ev.power, None)

    c.watch(Hit, hit, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(ForcedMove, instead, until=When.ENCOUNTER, on=me,
            window=Window.BEFORE, label=f"{c.ref} slide")
    c.watch(PowerResolved, spent, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} done")


def _provokes_on_standing(c: Cast, victim: int) -> None:
    """"It provokes an opportunity attack from you if it stands up."

    Standing is not an event of its own: `actions.act` ends the prone
    hold with `why="stood up"`, so `ConditionEnded` is where the moment
    arrives, and `c.provoke` opens the window. Adjacency is asked when
    the creature rises rather than when the hold was laid, which is what
    "stands up adjacent to you" says.
    """

    def stood(ev: Any) -> None:
        if (
            ev.target == victim
            and ev.condition is Condition.PRONE
            and ev.why == "stood up"
            and c.adjacent(victim)
        ):
            c.provoke(c.me, on=victim)

    c.watch(ConditionEnded, stood, until=When.EONT, once=True)


def _power_strike_rider(ref: str, group: str, rider: Any):  # noqa: ANN202
    """"When you use p12668 with a <group>, you can <rider>, but the extra
    damage is reduced by 1[W]."

    Declared on `DamageRolled` rather than on `DamageApplied`, and that is
    what makes the printed price sayable: the blow's total rides on that
    event, it is mutable, `resolve.deal_damage` reads it back after the
    bus has finished, and `c.reduce` is the verb. `DamageRolled` carries
    `detail` too, so the hook that found the victim still finds it.

    "Reduced by 1[W]" is charged as a rolled weapon die rather than as a
    die struck off `p12668`'s own expression: the dice are gone by the
    time the ref arrives on the event and only the number is left, so the
    number is what the price comes off.
    """

    @power(ref, level=1, cls="", usage=AT_WILL, action=NONE,
           reach=PERSONAL, target=NO_TARGET,
           trigger=f"your power strike damages a target and you wield a {group}",
           on=Trigger(DamageRolled, _power_strike_landed, "power strike lands"))
    def row(c: Cast) -> None:
        ev = c.trigger
        if not _holding(c, group):
            return
        c.reduce(c.roll(c.w()), ev)
        rider(c, ev.target)

    row.__name__ = ref
    row.__doc__ = _power_strike_rider.__doc__
    return row


f3604 = _power_strike_rider(
    "f3604", "flail",
    lambda c, victim: (c.prone(on=victim), _provokes_on_standing(c, victim)),
)
f3605 = _power_strike_rider(
    "f3605", "hammer",
    lambda c, victim: c.condition(
        Condition.DAZED, on=victim, until=When.EONT
    ),
)
f3612 = _power_strike_rider(
    "f3612", "spear",
    lambda c, victim: c.immobilized(on=victim, until=When.EONT),
)


@power("f3606", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you drop an enemy with a heavy blade",
       on=Trigger(Dropped, _i_dropped_a_foe, "you drop an enemy"))
def f3606(c: Cast) -> None:
    """Heavy blade is a real group, and the blow now names its weapon.

    **Written off `Dropped.weapon`, which is the half this wanted.** It was
    re-pointed off `Dropped.power` because the event named the row that
    struck and the card asks what *weapon* struck -- a group, which lives
    on the `Weapon`. Reading the weapon **in hand** was the approximation
    standing here, and it is a different question: a character may hold
    two, so a kill with the off-hand mace paid out as a heavy blade.

    The group comes off this character's own copy of the weapon rather than
    the printed table, because a row may have rewritten it -- see
    `_group_of`. #698.

    `c.expend_row` is the printed price and the printed "instead of
    gaining the power's normal benefit" both: the use goes and `p12668`
    never runs. `AT_WILL` because that single use is the whole limit --
    an `ENCOUNTER` header would be a second budget on top of it, and the
    False `c.expend_row` returns is the Requirement."""
    ev = c.trigger
    if _group_of(c, str(getattr(ev, "weapon", "") or "")) != "heavy blade":
        return
    others = [e for e in c.within(1, side="enemy") if e != ev.actor]
    if not others or not c.expend_row("p12668"):
        return
    c.basic(on=c.whom(others, "who to swing at next", to="swing"))


def _retarget(ref: str, group: str, where: Any):  # noqa: ANN202
    """"You make the attack against <defence> rather than AC."

    `resolve.attack` reads the defence back off `AttackDeclared` inside
    its own `roll` -- `vs = declared.vs` -- precisely so that a row
    answering the declaration can move it, which is the same shape
    `c.reduce` takes on `DamageRolled`. So this is not blocked any more:
    the row fires at `Window.BEFORE`, spends the use with `c.expend_row`
    (the printed "instead of gaining the power's normal benefit") and
    assigns the defence.

    `action=NONE` rather than an immediate interrupt: the swing being
    answered is the character's own, and an immediate action cannot be
    taken on your own turn. `AT_WILL` for the same reason `f3606` is --
    `p12668`'s one use is the limit.
    """

    @power(ref, level=1, cls="", usage=AT_WILL, action=NONE,
           reach=PERSONAL, target=NO_TARGET,
           trigger=f"you make a melee basic attack with a {group} against AC",
           on=Trigger(
               AttackDeclared, _my_basic_against_ac(group),
               f"you swing a {group}", window=Window.BEFORE,
           ))
    def row(c: Cast) -> None:
        ev = c.trigger
        if not c.expend_row("p12668"):
            return
        ev.vs = where
        victim = ev.target
        c.bonus(
            "damage", 2, on=c.me, until=When.EOT, once=True,
            when=lambda ctx: ctx.get("target") == victim,
        )

    row.__name__ = ref
    row.__doc__ = _retarget.__doc__
    return row


f3607 = _retarget("f3607", "light blade", REF)
f3608 = _retarget("f3608", "mace", FORT)


@power("f3609", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3609(c: Cast) -> None:
    """Pick is a printed group the weapon table carries and `chargen` now
    deals. Heroic tier, so +1 each. The damage half is gated on the
    target being the larger creature, which is a comparison on `Size`.

    **`.order` on both sides, and a bare `>` here was wrong for every
    pair.** `Size` is a string enum, so `>` compared the words
    alphabetically -- and the alphabetical order is nearly the exact
    reverse of the size order, so this paid nothing against the Large foe
    the card is for and paid against a Small one. 30 of 30 ordered pairs
    compared wrongly. `general_f.py:112` and both `soldiers_sa.py` sites
    already use `.order`; this was the one that skipped it. #817."""
    me = c.me

    def bigger(ctx: dict[str, Any]) -> bool:
        who = _victim(ctx)
        return (
            _holding(c, "pick")
            and who is not None
            and c.size_of(who).order > c.size_of(me).order
        )

    c.bonus("attack", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=lambda ctx: _holding(c, "pick"))
    c.bonus("damage", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=bigger)


@power("f3610", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p12668 with a pick",
       on=Trigger(PowerUsed, _used("p12668"), "you use p12668"))
def f3610(c: Cast) -> None:
    """Re-read: the payout half was wrong about `c.maximise`.

    It lays **two** things, and the old note only saw the first. The
    `DamageRolled` listener does read the header's `damage=` line and
    does give up on `p12668`, which has none -- but the verb also
    appends a `maximise` modifier, and that one is consumed inside
    `_roll_damage`, "the one place the dice are actually in hand",
    written for exactly the case where a body rolls the expression.

    Declared on `PowerUsed` rather than on the `Hit`, because that
    modifier is one-shot: announced above `p12668`'s body, the next
    damage roll the character makes is that body's `1[W]`. The roll is
    read off `PowerUsed.trigger` -- the `Hit` that provoked the free
    action -- where the live `AttackResult` rides as a plain
    attribute."""
    ev = c.trigger
    landed = getattr(ev, "trigger", None) if ev is not None else None
    result = getattr(landed, "result", None)
    if result is None or result.natural < 18 or not _holding(c, "pick"):
        return
    c.maximise(on=c.me, ref="p12668", until=When.EOT)


@power("f3611", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3611(c: Cast) -> None:
    """Polearm is a printed group the weapon table carries and `chargen`
    now deals, so it is asked rather than folded into spear -- which
    would have widened the feat over every shortspear in the game. The
    defence half is a plain bonus gated on the attack being a charge,
    which the attack context does carry."""
    me = c.me

    def two_handed_polearm(ctx: dict[str, Any]) -> bool:
        # **Both halves of this row asked the same question two ways**, and
        # only one of them worked: the attack bonus below uses `_holding`
        # and this read `arm.group == "polearm"` off `gear.main`. A glaive
        # is a polearm by *property* and a heavy blade by group, so the
        # defence half never applied to the commonest polearm there is.
        return (
            _holding(c, "polearm")
            and any(w.two_handed for w in _held(c))
            and bool(ctx.get("charge"))
        )

    c.bonus("attack", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=lambda ctx: _holding(c, "polearm"))
    for where in ALL_DEFENCES:
        c.bonus(where, 2, on=me, until=When.ENCOUNTER, when=two_handed_polearm)


@power("f3613", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="your power strike damages a target and you wield a staff",
       on=Trigger(DamageApplied, _power_strike_landed, "power strike lands"))
def f3613(c: Cast) -> None:
    """Staff is a real group and this card charges nothing for the rider,
    so it is the one power strike feat with no marker at all. "Grants
    combat advantage" with nobody named is the whole of my side."""
    if _holding(c, "staff"):
        c.grants_advantage(on=c.trigger.target, to="team", until=When.EONT)


# -- the channel divinity pairs ---------------------------------------------


f3614 = _granted("f3614", "f3614b")


@power("f3614b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(5), target=EACH_ENEMY, keywords=[Keyword.DIVINE],
       group=CHANNEL_DIVINITY)
def f3614b(c: Cast) -> None:
    """The printed Target is a filter rather than a choice, so it is read
    in the body: unseen by me, and a Will of no more than 12 + my level.
    "Becomes visible to you" is one effect on the seer rather than one per
    creature seen, and it is laid on the **last** pass and not the first:
    `c.see_invisible` is exactly what `query.unseen_by` sees through, so
    granting it on the first target makes every target after it visible
    and therefore no longer a legal one."""
    who = c.target
    if (
        who is not None
        and unseen_by(c.world, c.me, who)
        and defence(c.world, who, WILL) <= 12 + c.level
    ):
        c.grants_advantage(on=who, to=c.me, until=When.EONT)
    if c.last:
        c.see_invisible(on=c.me, until=When.EONT)


f3677 = _granted("f3677", "f3677b")


@power("f3677b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(3), target=ONE_ALLY,
       keywords=[Keyword.DIVINE, Keyword.FIRE], group=CHANNEL_DIVINITY)
def f3677b(c: Cast) -> None:
    """A wager with two ends, so one flag and two watchers. The reckoning
    is hung on `TurnEnd` rather than on a duration: "at the end of his or
    her next turn" is a payout, and a `When` only takes things away."""
    ally = c.target
    if ally is None:
        return
    done: list[bool] = []

    def landed(ev: Any) -> None:
        if ev.attacker != ally or done:
            return
        done.append(True)
        c.temp_hp(5, on=ally)

    def reckoning(ev: Any) -> None:
        if ev.actor != ally or done:
            return
        done.append(True)
        c.flat(3, dtype=DamageType.FIRE, on=ally)
        for who in c.within(1, of=ally):
            c.flat(3, dtype=DamageType.FIRE, on=who)

    c.watch(Hit, landed, until=When.ENCOUNTER)
    c.watch(TurnEnd, reckoning, until=When.ENCOUNTER)


f3678 = _granted("f3678", "f3678b")


@power("f3678b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(3), target=EACH_ALLY, keywords=[Keyword.DIVINE],
       group=CHANNEL_DIVINITY)
def f3678b(c: Cast) -> None:
    """The bonus is printed "power", so `kind="power"`. "The target grants
    combat advantage" names no beneficiary, and `to="team"` would hand
    it to *my* side -- the ally is giving it away to the enemy, so the
    grant is laid once per enemy instead."""
    ally = c.target
    if ally is None:
        return
    c.bonus("attack", 1, on=ally, until=When.EONT, kind="power")
    done: list[bool] = []

    def landed(ev: Any) -> None:
        if ev.attacker != ally or done:
            return
        done.append(True)
        c.flat(3, on=ev.target)

    def missed(ev: Any) -> None:
        if ev.attacker != ally or done:
            return
        done.append(True)
        for foe in c.enemies():
            c.grants_advantage(on=ally, to=foe, until=When.EOTNT)

    c.watch(Hit, landed, until=When.ENCOUNTER)
    c.watch(Miss, missed, until=When.ENCOUNTER)


# -- the multiclass feats ---------------------------------------------------


@power("f3615", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:ki-focus",))
def f3615(c: Cast) -> None:
    """The extra damage plays, held to once a fight by `once=True`. All
    four arms of the gate can be asked now: one-handed is a property the
    weapon table carries, and the garrote, the blowgun and the shortbow
    are three rows in it."""
    me = c.me
    _NAMED_ARMS = ("w3663", "w3662", "w3630")

    def one_handed(ctx: dict[str, Any]) -> bool:
        if ctx.get("weapon") == "":
            return False  # a spell
        arm = swung(c.world, me, ctx)
        return arm is not None and (not arm.two_handed or arm.ref in _NAMED_ARMS)

    c.bonus(
        "damage", 0, dice="1d8", on=me, until=When.ENCOUNTER, once=True,
        when=one_handed,
    )


@power("f3616", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       power_choice=PowerChoice(cls="c466"))
def f3616(c: Cast) -> None:
    """*"Choose one `c466` attack power of your level or lower. You gain
    that power. You can prepare one fewer vial of assassin poison during
    an extended rest."*

    **The gain is written as a header field**, which is `SkillPowers`'
    shape and for its reason: the whole of it is settled when the
    character is built, so a body would have nothing to do on a board
    and `chargen.loadout` is the one reader. `f2618` and `f3548` are the
    precedent, and like them this row's body is a docstring.

    `c466` is the assassin, resolved by `chargen.class_word` -- the cards
    print the compendium ref and `PowerChoice.cls` takes either.

    **Dropped: the cost.** *"One fewer vial of assassin poison"* is a
    resource nothing counts. The assassin's vials are prepared at an
    extended rest and no component holds a number for them -- which is a
    different gap from `Gear.doses`, the pack of *printed* poisons that
    landed with `#1452`: those are bought and carried, where a vial is
    made at a rest and spent in a fight.

    So the row is **stronger than its card** until that number exists,
    which is the honest way round to say it.

    **No marker, and that is `lint.py`'s rule rather than a choice.**
    `dropped=` means *"plays, with one clause missing"* and the check
    refuses it on a row whose body does nothing -- this body is a
    docstring, because the whole effect is a header field. `f604` hit the
    same wall earlier and took the same answer: the marker comes off and
    the gap is recorded where a reader will find it, here and on `#1453`.
    `f2618` and `f3548` are the two rows already in this position and
    both are `KNOWN_SILENT` for it.
    """


@power("f3617", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3617(c: Cast) -> None:
    """Entirely a recipe learned and a vial made between fights, at the
    cost of a daily power the character chooses not to keep. Deliberately
    inert: every clause of it happens during an extended rest."""


@power("f3618", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       proficiency=("w:holy-symbol",))
def f3618(c: Cast) -> None:
    """`p13816` is a ref now, so the card's third clause is an ordinary
    `c.grant_row` -- and that turns the row into a trait.

    It prints a standing grant *and* a rider, and a row declared `on=`
    never lays the standing half, so the trigger moves into `c.watch`.
    "Once per encounter" is `once=True` on the watch, which is the limit
    the card prints; the row's own `ENCOUNTER` budget no longer stands in
    for it now that the row is armed rather than chosen.

    The advantage is read off the `Hit`'s live `AttackResult`; asking
    `has_combat_advantage` again would be too late, a one-shot grant
    having already been spent.
    """
    me = c.me
    c.grant_row("p13816", on=me, until=When.ENCOUNTER)

    def bite(ev: Hit) -> None:
        if _i_hit_with_a_weapon_with_advantage(c.world, me, ev):
            c.flat(c.cha_mod, on=ev.target, hit=ev)

    c.watch(Hit, bite, until=When.ENCOUNTER, once=True)


@power("f3619", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3619(c: Cast) -> None:
    """Both halves. The offer was said to be unsayable and is not:
    `c.may` is `world.decide`, which any watcher may ask, so the free
    action is a `PowerUsed` watcher that puts the trade to the player.
    `PowerUsed` announcing above the body is what makes it work -- the
    damage bonus is laid before the power rolls any.

    `default=False`, unlike almost everywhere else: a headless engine
    takes the first option, and a wizard who burns a surge on every
    encounter power he owns is out of surges by the third fight."""
    me = c.me
    _surge_when_it_lands(
        c, lambda p: Keyword.ARCANE in p.keywords and p.usage is ENCOUNTER
    )

    def offered(ev: Any) -> None:
        p = get(ev.power)
        if (
            ev.actor != me
            or p is None
            or p.attack is None
            or Keyword.ARCANE not in p.keywords
            or p.usage is not ENCOUNTER
        ):
            return
        if not c.may("lose a healing surge for extra damage", who=me,
                     default=False):
            return
        if c.spend_surge(on=me):
            c.bonus("damage", c.cha_mod, on=me, until=When.EOT, once=True)

    c.watch(PowerUsed, offered, until=When.ENCOUNTER)


def _melee_at_will(ref: str) -> bool:
    """Is this ref a melee at-will attack power?"""
    row = get(ref)
    if row is None or row.attack is None or row.reach is None:
        return False
    return row.usage is Usage.AT_WILL and row.reach.kind == "melee"


@power(
    "p13853",
    level=0,
    cls="",
    usage=ENCOUNTER,
    action=NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.SHADOW],
    trigger="you hit an enemy with a melee at-will attack power",
    on=Trigger(
        Hit,
        lambda w, me, ev: ev.attacker == me and _melee_at_will(getattr(ev, "power", "")),
        "you hit with a melee at-will attack power", at_once=True,
    ),
)
def p13853(c: Cast) -> None:
    """The card `f3620` below trades for, declared here because that feat is
    the only route to it.

    **Its own class is not imported**, so the row has no entry in `game.db`
    -- which is ordinary rather than novel: 120 declared rows are in that
    position, `mba` and every `rt:` trait among them. The numbers are
    hand-written off the printed card, as every row's are.

    The printed trigger narrows to *that class's* melee at-wills. That
    narrowing cannot be expressed and does not need to be: no row of that
    class exists to be the trigger, and the only character who can hold this
    card is one who took `f3620`, whose own clause widens the trigger to any
    melee at-will. So the gate is the wider sentence, which is the one that
    can ever be true.

    **The die is read rather than written, for `i3525x1`.** That block's
    whole printed Property is "you roll d12s instead of d10s for that
    power's damage", and `c.change_dice` is a modifier only a row calling
    `c.dice_for` obeys -- so a literal here would have made it a hold
    nobody consults. `"1d10"` is still what the card prints and is still
    what every character without that implement rolls.
    """
    ev = c.trigger
    victim = getattr(ev, "target", None)
    if victim is None:
        return
    c.flat(c.roll(c.dice_for(c.ref, "1d10")), on=victim)
    c.regain_surge(on=c.me)


@power("f3620", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       swap=Swap(1, Usage.ENCOUNTER))
def f3620(c: Cast) -> None:
    """Loses a known encounter power for the card above.

    The brief names that card in prose and gives no ref, because the class it
    belongs to is not imported -- so it is declared as `p13853` directly
    above, and this hands it over. `chargen` takes the power that goes back;
    that is the `Swap` in the header.

    The feat's own widening -- "also triggered if you hit an adjacent enemy
    with a melee at-will attack power" -- is `p13853`'s trigger as written, for
    the reason given there. The adjacency is implied by the melee reach.
    """
    c.grant_row("p13853", on=c.me, until=When.ENCOUNTER)


@power("f3621", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3621(c: Cast) -> None:
    """Both surge halves play, and the third clause is written now --
    inside the feature it unwinds.

    **It lives in `cf:vampire-f2`, which is this file's charter.** *"You
    lose the vulnerable 5 radiant granted by the cf:vampire-f2 class
    feature, and you do not take damage from direct sunlight"* -- a feat
    naming one power writes its clause into that power gated on
    `c.feat`, per `#550`, and that feature is declared now (`#1510`).

    **Gated there rather than removed from here**, which is the race
    this avoids: both rows are `action=NONE` traits and `arm_traits`
    runs them in an order no card states, so a body that ended the
    vulnerability would find nothing to end whenever it armed first.
    Withholding cannot lose that race. Nothing is laid when the feat is
    held, so there is no `c.credit` block to open and
    `drivers.UNCREDITED_GATE` carries the pair.

    The old note read "there is nothing to unwind", which was true of a
    feature that did not exist.

    The word *instead* was said to be unsayable because nothing lets a
    watcher stand in the way of another row's spend. It does:
    `SurgeSpent` is a `Decision`, so a `Window.BEFORE` watch refuses the
    spend the divine power was about to allow -- `c.surge` returns 0 and
    heals nobody -- and the printed trade is then paid out by hand, the
    ally losing the surge for nothing and this character gaining one.

    `ev.source` is the caster `c.surge` stamps, which is what narrows the
    watch to a surge one of this character's own powers offered. The
    keyword gate reads the stamped `ev.power`, not a ref: the clause
    names a class of powers, not one.

    `default=False`, as `f3619` has it and for the same reason: the choice
    is the ally's, giving up the healing costs the ally and buys this
    character a surge, and a headless engine takes the first option. So
    the clause is live and declined in an unattended fight -- which is
    the conservative half, not the inert one.
    """
    me = c.me
    _surge_when_it_lands(
        c, lambda p: Keyword.DIVINE in p.keywords and p.usage is ENCOUNTER
    )
    traded: list[bool] = []

    def offered(ev: Any) -> None:
        p = get(ev.power)
        if (
            traded
            or ev.source != me
            or ev.actor == me
            or p is None
            or Keyword.DIVINE not in p.keywords
        ):
            return
        if not c.may("lose the surge instead of spending it",
                     who=ev.actor, default=False):
            return
        traded.append(True)
        ev.cancel("lost instead of spent")
        c.spend_surge(on=ev.actor)
        c.regain_surge(on=me)

    c.watch(SurgeSpent, offered, until=When.ENCOUNTER, window=Window.BEFORE)


@power("f3622", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3622(c: Cast) -> None:
    """Two printed clauses with two separate "once" limits, so a trait
    with two watchers rather than a triggered row with one shared budget.

    No number has to be held on loan for the surge expiring unspent. The
    hold that notices the spending is a `When.ENCOUNTER` watch, and
    `on_end` fires for every end alike -- the fight finishing included --
    so the expiry is that hold's own teardown: nothing spent after the
    grant means the surge goes again. A surge is fungible, so *any* spend
    after the grant is the printed "spend the surge".

    "The first time you are bloodied" is a flag of its own, because a
    creature healed above half and bloodied again crosses the line twice.
    """
    me = c.me
    _surge_when_it_lands(
        c, lambda p: Keyword.MARTIAL in p.keywords and p.usage is ENCOUNTER
    )
    bloodied: list[bool] = []

    def bled(ev: Any) -> None:
        if ev.actor != me or bloodied:
            return
        bloodied.append(True)
        c.regain_surge(on=me)
        kept = [True]

        def spent(sev: Any) -> None:
            if sev.actor == me:
                kept[0] = False

        def expire() -> None:
            if kept[0]:
                c.spend_surge(on=me)

        hold = c.watch(SurgeSpent, spent, until=When.ENCOUNTER, on=me)
        hold.on_end.append(expire)

    c.watch(Bloodied, bled, until=When.ENCOUNTER)


@power("f3623", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3623(c: Cast) -> None:
    """Both halves play, so no marker. `SurgeSpent` is emitted from every
    place that decrements a surge, which is what makes the second clause
    writable at all; "against opportunity attacks" is a gate the attack
    context answers through `opportunity`."""
    me = c.me
    _surge_when_it_lands(
        c, lambda p: p.cls == "monk" and p.usage is ENCOUNTER
    )

    def surged(ev: Any) -> None:
        if ev.actor != me:
            return
        c.bonus("speed", 2, on=me, until=When.EONT)
        for d in ALL_DEFENCES:
            c.bonus(
                d, 4, on=me, until=When.EONT,
                when=lambda ctx: ctx.get("opportunity", False),
            )

    c.watch(SurgeSpent, surged, until=When.ENCOUNTER)


@power("f3624", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3624(c: Cast) -> None:
    """"Two bonus healing surges" is a pool the character carries into the
    fight, so it is handed over as the trait arms."""
    _surge_when_it_lands(
        c, lambda p: Keyword.PRIMAL in p.keywords and p.usage is ENCOUNTER
    )
    c.regain_surge(2, on=c.me)


@power("f3625", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3625(c: Cast) -> None:
    """The surge half plays; an augmented at-will is a psionic power like
    any other, so the keyword covers both arms of the printed trigger.

    **Re-pointed again, and the points half has now arrived.**
    `c.gain_points(expiring=)` exists and is exactly what the last note
    asked for -- a grant above the pool's ceiling, ending on a named
    beat -- and `i1793p1` is written on it. So the number is no longer
    the problem.

    **The second clause lands, and the marker's framing was the thing in
    the way.** It read *"a card the character may choose to use, printed
    inside the feat with no ref of its own"*, and called that
    `c.grant_inline()`. But the printed sentence -- *"once per encounter,
    as a minor action, you can lose a healing surge to gain 2 power points
    that expire at the end of your turn"* -- has no target line and no
    attack. It is a **minor action**, which `actions.py` offers, so
    nothing has to be coined and the ref convention that genuinely blocks
    the other three rows on that symbol was never this row's problem.
    `#1484` is that question; `#1485` is this.

    Both verbs already existed and neither needed widening:
    `c.spend_surge` is *"spend a surge and gain nothing for it"*, which is
    the card's "lose", and `c.gain_points(expiring=)` is the rest. What
    was missing was a place to be **offered** the exchange --
    `actions._surge_for_points_open` and the `perform` branch beside it.

    The cadence is `c.once_per_board` and not a header field, because
    `Usage` has exactly four members and none of them caps something that
    is not a power.

    The body stays the first clause alone: the second is not a thing a
    trait lays, it is a thing the menu has to hold out.
    """
    _surge_when_it_lands(c, lambda p: Keyword.PSIONIC in p.keywords)


@power("f3626", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, dropped=("chargen.class_surges",),
       proficiency=("w:holy-symbol", "w:ki-focus"))
def f3626(c: Cast) -> None:
    """Grants three class features, less two of one's sub-clauses, and
    reduces the surge pool.

    **The marker named a ref the card never mentions.** It said
    `cf:vampire-f0`; the card names `cf:vampire-f1`, `cf:vampire-f2` and
    `cf:vampire-f3`, and `cf:vampire-f0` is a power grant that has nothing
    to do with this feat. Re-pointed to `cf:vampire-f1`, which is the one of
    the three that is undeclared.

    **And *"nothing here is a thing a `Cast` can lay"* is false**, which
    is why this is a row to write rather than a row to wait on. Of the
    four printed clauses:

    * the `cf:vampire-f2` benefit, less darkvision and necrotic
      resistance -- **declared**;
    * `cf:vampire-f1` -- **declared and granted**, `#1620`. Its clause
      is two rest sentences and its moment is `events.ShortRested`, so
      the helper lays a watch exactly as the feature's own body does;
    * `cf:vampire-f3` -- **declared**, and `c.regeneration` and
      `c.regen_suppressed` are both there, the second being what its
      radiant clause needs;
    * reduce the class's granted surges to 2 -- `Surges.surges` and
      `Surges.max_surges`.

    Plus the proficiencies, which are already on this header.

    **Three of the four are written and the row plays**, so the marker is
    `dropped=` rather than `todo=`. It was two until `#1620` declared
    `cf:vampire-f1`.

    `_undead_benefits(c, darkvision=False, necrotic=False)` is the first
    clause including its exceptions -- the two flags exist for this row
    and this row only. The remaining four sub-clauses, the undead
    origin, the radiant vulnerability, the sunlight rule and its
    `c.uncovered` gate, come from one place rather than being written
    twice; that gate has already been got wrong once.
    `_vampire_regeneration(c)` is the third clause whole.

    **Both are reached through a helper rather than by granting the
    rows.** `c.grant_row` would put `cf:vampire-f2` and `cf:vampire-f3`
    into `Powers.known`, and both are `action=NONE` traits that
    `turns.arm_traits` arms **once**, at the start of the fight, before
    this row has run -- so a row granted here would sit in the list
    unarmed and never lay anything. `cf:vampire-f2`'s own note makes the
    same argument about `f3621` and calls it a race nobody can see.

    What is left, and what the one remaining symbol names:

    * `chargen.class_surges` -- *"reduce the healing surges granted by
      your class to 2"*. `Health.max_surges` is written once, at build
      time, as `line.surges + con + race.surges`, so the **class's**
      share is only separable where that sum is made. A row cannot
      reduce one addend of a number it is handed, and overwriting the
      total would silently eat the Constitution and racial shares. That
      is a chargen change, and it moves a recorded sheet, so it owes a
      baseline.

    #1577."""
    _undead_benefits(c, darkvision=False, necrotic=False)
    _vampire_regeneration(c)
    _vampire_feeding(c)


@power("f3627", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3627(c: Cast) -> None:
    """A wilderness knack is a knack for the wilderness: the whole benefit
    is exploration, so this is deliberately inert rather than unwritten."""


@power("f3628", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,        proficiency=("w:staff", "w:totem"))
def f3628(c: Cast) -> None:
    """`p1455` is a ref and the row is declared, so the power half is an
    ordinary `c.grant_row`. "Once per day" is not a fight's business --
    the row carries its own usage and the day is `chargen`'s clock."""
    c.grant_row("p1455", on=c.me, until=When.ENCOUNTER)


@power("f3629", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:holy-symbol",))
def f3629(c: Cast) -> None:
    """Both powers are refs now, so both are ordinary grants. `p13554` is
    printed as "you can use it as an encounter power" and carries its own
    usage, so there is nothing for this row to say about the budget."""
    c.grant_row("p12660", on=c.me, until=When.ENCOUNTER)
    c.grant_row("p13554", on=c.me, until=When.ENCOUNTER)


#: The three powers the ranger's archery feature grants.
#:
#: **Which rows belong to a feature is recorded nowhere in the tables** -- that
#: was this row's hold -- but the class page says it outright: "You gain the
#: following three powers", with all three cards printed underneath. Read off
#: the compendium rather than guessed, and only the refs are written here.
_ARCHER_GRANTS = ("p13585", "p13586", "p13587")


@power("f3630", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       swap=Swap(1, Usage.AT_WILL),
       asks=("Which of these powers do you take in exchange?",))
def f3630(c: Cast) -> None:
    """An at-will traded for one of the powers a class feature grants.

    `chargen` takes the one that goes back -- that is the `Swap` in the header
    -- and the body hands a card over, the way `f3631` below does. The choice
    among the three goes to the decider, since the sheet does not record it.

    The hold was that neither the feature's ref nor its grants' were in the
    brief, and that which rows a feature grants is recorded nowhere. The class
    page records it: see `_ARCHER_GRANTS`.
    """
    taken = c.pick(list(_ARCHER_GRANTS), c.ref)
    if taken:
        c.grant_row(taken, on=c.me, until=When.ENCOUNTER)


@power("f3631", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, swap=Swap(1, Usage.ENCOUNTER))
def f3631(c: Cast) -> None:
    """An encounter power traded for `p13588`. `chargen` takes the one
    that goes back when the character is built; the body hands the card
    over."""
    c.grant_row("p13588", on=c.me, until=When.ENCOUNTER)


@power("f3632", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, swap=Swap(1, Usage.ENCOUNTER))
def f3632(c: Cast) -> None:
    """An encounter power traded for `p12668`, the same way `f3584`
    trades the fighter's."""
    c.grant_row("p12668", on=c.me, until=When.ENCOUNTER)


@power("f3633", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:rod", "w:wand"))
def f3633(c: Cast) -> None:
    """The binder's pact boon, and the two rows it grants.

    `c.pact_boon` was never the hold -- a pact is a build leg and the
    warlock's legs are declared. The hold was that the brief names the boon in
    prose and its powers not at all.

    **Which boon is settled by the compendium rather than guessed.** The
    binder's own class page is entirely about vestiges -- it describes keeping
    one active, and names the two a beginning character has -- so "a binder
    pact boon" is `cf:warlock-f1s6`'s. Its at-will
    attack is `cf:warlock-f1c11` and the boon itself is `cf:warlock-f1c12`; both are
    declared.

    "As encounter powers" is `uses=1` on each, which is the only thing the
    feat changes about them: a pact warlock has them at will.
    """
    for ref in ("cf:warlock-f1c11", "cf:warlock-f1c12"):
        c.grant_row(ref, on=c.me, until=When.ENCOUNTER, uses=1)


# -- the assassin's shrouds -------------------------------------------------


@power("f3635", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3635(c: Cast) -> None:
    """Combat advantage is a relation rather than a modifier, so it cannot
    be laid as a standing `when=` gate -- it has to be laid on a named
    creature. The declaration is the last moment that is still early
    enough, so the grant goes on at `Window.BEFORE` and is spent by the
    roll it was laid for."""
    me = c.me

    def declared(ev: Any) -> None:
        if ev.attacker == me and c.shrouds(on=ev.target) > 0:
            c.grants_advantage(on=ev.target, to=me, until=When.EOT, once=True)

    c.watch(
        AttackDeclared, declared, until=When.ENCOUNTER, window=Window.BEFORE
    )


@power("f3636", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, implemented_in=("p9400",))
def f3636(c: Cast) -> None:
    """Written into `p9400`, per #550. A pointer, not a gap.

    **The old marker asked for an announcement and wanted a branch.** It
    reasoned from outside: `c.spend_shrouds` takes the whole count off in
    one step and tells nobody, so a *second* watcher has no moment to put
    the count back -- and a restore laid from another AFTER-window watch
    would be right or wrong depending on which order `turns.arm_traits`
    armed the two rows in. All of that is true of a watcher and none of it
    applies to the clause living in the body that does the spending:
    `p9400`'s own `invoke` already holds the `Hit`, so the spend is simply
    not taken. No ordering, no restore, no new event.

    Two corrections to what that marker said, both checked 2026-11-19:

    * `c.watch` **does** take `late=`, so the premise that the knob exists
      only on `Bus.on` was false. It is moot here -- the clause needs no
      watcher at all -- but it was being quoted as a blocker.
    * The second spend site is a helper in this tree with a `spend=`
      switch, reached from a row whose trigger is a creature *leaving a
      zone*. No attack, so no critical hit and no attack power to carry a
      keyword: this feat's printed sentence cannot reach it, and it is
      deliberately left alone.

    No `c.credit` block, and that is not an oversight: the clause lays no
    effect, it declines to end one, so there is nothing for a credit stamp
    to attach to. `implemented_in=` is what keeps this row out of the
    sweep."""


@power("f3637", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy carrying two or more of your shrouds drops",
       on=Trigger(Dropped, _a_foe_dropped, "an enemy drops"))
def f3637(c: Cast) -> None:
    """Moving a shroud is laying one: `c.shroud` is the only verb and the
    count on a dead creature is nobody's business, so the two shrouds are
    laid on the new victim and the old ones left where they fell."""
    ev = c.trigger
    if c.shrouds(on=ev.actor) < 2:
        return
    others = [e for e in c.within(5, side="enemy") if e != ev.actor]
    foe = c.whom(others, "who takes the shrouds", to="mark", optional=True)
    if foe is None:
        return
    c.shroud(on=foe)
    c.shroud(on=foe)


@power("f3638", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3638(c: Cast) -> None:
    """Each shroud is worth a d8 rather than a d6 when they are invoked.

    `p9400` reads the **face** off `c.dice_for` and keeps the count for
    itself, which is the shape the card asks for: "per shroud" means the feat
    chooses the die and the board chooses how many.

    The rest of the sentence raises a flat addition at 11th and 21st level.
    Out of scope rather than missing -- this build stops at 10, and the
    feature's own version of that addition is already written the same way."""
    c.change_dice("p9400", "1d8")


@power("f3639", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:ki-focus",))
def f3639(c: Cast) -> None:
    """Both halves of the gate are askable now: the ki focus is a weapon
    `chargen` deals, and the power source is a keyword on the row that is
    swinging. Heroic tier, so +2."""

    def shadow_through_the_focus(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power", ""))
        return (
            row is not None
            and Keyword.SHADOW in row.keywords
            and _wielding(c, "w:ki-focus")
        )

    c.bonus("damage", 2, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=shadow_through_the_focus)

@power("f3640", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3640(c: Cast) -> None:
    """Opening a lock and disabling a trap are not fought over, and no
    fight rolls Thievery or Arcana at all. Both halves are narrative, so
    the row is declared inert rather than left waiting on an ability swap
    no check would ever reach."""


@power("f3641", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3607",))
def f3641(c: Cast) -> None:
    """The implement half plays: `c.as_implement` writes the fact onto
    the weapon in hand, and hammer is a group the weapon table carries.

    Dropped: "treat the warhammer as a heavy thrown weapon with a range
    of 6/12". A weapon's range is a field on the `Weapon`, and nothing
    writes one onto the thing being held.
    **Re-pointed: a range *write* landed and is not what this card needs.**
    `c.weapon_range` sets `Weapon.thrown` on this character's own copy, and
    `f1841`'s note was substantially right that it buys nothing here: the
    clause these three print is "you may make a **ranged attack** with this
    melee weapon", and what decides that is not the weapon's field.

    Read down, since the old note had one detail wrong. `dsl.can_branch`
    *does* open a ranged branch off a melee weapon -- `return bool(gear.melee)
    if self.thrown_by_hand else gear.ranged is not None` -- so the gate is
    not unconditionally `gear.ranged`. But `thrown_by_hand` is a **header
    field on the power**, true for everybody holding that card, set by five
    declared rows. These feats change the *weapon*, not the card, so no row
    the character holds becomes throwable by writing the field.

    So the gap is the ranged basic attack accepting a thrown melee weapon --
    `Gear.ranged` is "can be fired", and its own comment is the argument
    against widening it: *"a dagger cannot be -- letting it answer that
    question hands a rogue a ranged basic attack it does not have."* That is
    the site, and it is a `Gear`/basic-attack change rather than a weapon
    field. #643.
    **Written now, on Camille's ruling.** `#838`, asked directly,
    2026-11-23:

    > *"the first"*

    -- open the gate and check with `replay` rather than the win rate.
    The blocker was never a weapon field: it was the ranged basic attack
    refusing a thrown melee weapon, which `#520` unblocked by making a
    throw cost a copy.

    Both halves are the printed sentence and both are selected by the
    weapon's own ref, which the header already names as the
    proficiency: `heavy thrown` so `Attack(Pick.BY_WEAPON)` rolls
    Strength -- `basic.py` reads light thrown as Dexterity -- and the
    6/12 range the card prints rather than the 5/10 of `f1841`, which is
    why the two rows cannot share a helper. #1493.
    """
    c.gains_property("heavy thrown", ref="w3607", on=c.me)
    c.weapon_range(thrown=(6, 12), ref="w3607", on=c.me,
                   until=When.ENCOUNTER)
    if _holding(c, "hammer"):
        c.as_implement(on=c.me)


# -- the familiar, the barbarian and the druid ------------------------------


@power("f3644", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3644(c: Cast) -> None:
    """Carrying an unattended five-pound object. There is no encumbrance
    and no inventory on the board, so this is deliberately inert."""


@power("f3645", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3645(c: Cast) -> None:
    """Multiclass Barbarian: a skill, and the berserker's fury once a day.

    *"You gain training in a skill of your choice from the barbarian's list
    of class skills. You also gain the berserker barbarian's
    `cf:barbarian-berserker-f0` feature, but you can use it only once per
    day."*

    **The skill half was already working and is not written here.**
    `feat.trains_from` holds `barbarian` for this ref and
    `chargen._trained_skills` reads it through `_from_class_list`, which is
    the right place: training is settled when the sheet is made, before
    there is a board. A body writing it would be the second writer of
    `Skills.trained` and would train the character twice.

    So the body is the grant. `c.grant_row` rather than a rider, because
    the benefit **is** that feature -- every clause of it, the extra melee
    damage and the two rows it takes away, all of which
    `cf:barbarian-berserker-f0` already does.

    **The day limit lives in the feature, not here**, which is
    `content/CLAUDE.md`'s rule for a feat naming one row and is also the
    only place it can work: the fury is entered either by a primal attack
    or by a minor action, and a limit written in this body would see
    neither. `strikers_sb._enter_fury` spends `c.spend_per_day` for a
    holder of this feat who is not on the berserker leg, and the leg test
    is what stops it limiting a real berserker.

    **And `cf:barbarian-berserker-f0`'s `requires=` had to widen for
    this.** It gated on `on_leg("berserker")`, so the row handed to a
    multiclass character would have refused itself --
    `strikers_sb._fury_is_open` is the two-sided gate.
    """
    c.grant_row("cf:barbarian-berserker-f0", on=c.me, until=When.ENCOUNTER)


@power("f3646", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       power_choice=PowerChoice(cls="c126", at=5))
def f3646(c: Cast) -> None:
    """*"You gain the `f3646b` power. Additionally, you can take a `c126`
    attack power at any level where you would normally gain an additional
    use of the `p15858` power. If you do so, you do not gain the
    additional use."*

    The card printed beside the feat is `f3646b`, and it is the same door
    `p5032` already is; the feat's own copy is what is handed over, so the
    card is reachable rather than orphaned.

    **The druid power is written as a header field** -- `PowerChoice`,
    read by `chargen.loadout`, the same shape `f3616` above takes and
    `f2618`/`f3548` set. `c126` is the druid.

    **The trade is written, and the note that said it could not be was
    wrong on every clause.** It read: *"`chargen.LADDER_SKIPS` is keyed
    on a ref whose printed gains are skipped [...] Nothing counts uses of
    `p15858` per level at all, so there is no rung to take away."*
    `LADDER_SKIPS` being the wrong key was right; the rest is false, and
    `#1603` was filed on it.

    **Something does count them.** `Powers.extra_uses` is the tally, and
    `cf:druid-protector-f3` fills it with a level-scaled `c.more_uses`.
    Measured on a dealt druid-protector:

        level 1   {}            level 5   {'p15858': 1}
        level 10  {'p15858': 2}

    So there is a rung, and two of them by 10th level.

    **And the verb for taking one away already existed.**
    `c.fewer_uses` -- *"the printed direction of `c.more_uses` and the
    same write"* -- which `f3582` and `f3583` already pay their own
    printed price with. This is the fourth card of that family and the
    only one whose gain is a header rather than a `c.borrow_row`.

    `with c.credit(c.ref)` for `_loses_a_use_for_a_power`'s reason: the
    loss is this feat's doing and not the power's, so the label and the
    `by` have to say so or the feat reports SILENT while working.

    **Gated on there being a use to lose**, which is the printed
    condition -- *"at any level where you would **normally gain** an
    additional use"*. This feat has `cls=""`, so a fighter may hold it,
    and a fighter has no `p15858`: ungated, the call would write a
    negative tally for a card that character cannot use. `c.fewer_uses`
    floors the total at 0 and would not misbehave, but a tally nobody
    reads is still noise in a component others diff.

    Read off `Powers.extra_uses` directly because there is no reader for
    it -- `c.more_uses` returns the new total but only after writing, and
    asking the question must not change the answer. #1453, #1603.
    """
    from combat_engine.engine.components import Powers

    c.grant_row("f3646b", on=c.me, until=When.ENCOUNTER)
    mine = c.world.get(c.me, Powers)
    if mine is not None and (mine.extra_uses or {}).get("p15858", 0) > 0:
        with c.credit(c.ref):
            c.fewer_uses("p15858", 1)


@power("f3646b", level=1, cls="", usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.PRIMAL, Keyword.POLYMORPH], once_per_round=True,
       )
def f3646b(c: Cast) -> None:
    """The printed form "normally doesn't change your game statistics", so
    `c.form` is taken bare -- no conditions, no modes -- with a minor
    action as the way back out, which is the "or vice versa".

    The shift on the way back is written now: `c.endable(then=)` is the
    payout for ending a hold *deliberately*, which is exactly what
    changing back is, and it runs for that and not for the clock.

    Re-aimed twice, and this note is the second time. It used to say the
    missing piece was "the keyword the restriction turns on: there is no
    `BEAST_FORM` in `Keyword`, so 'you can't use powers that lack it' has no
    set to test against." **The keyword arrived and the set is testable
    now** -- `Keyword.BEAST_FORM` is declared on 67 rows.

    **The refusal is written and this note said it could not be.** It read
    *"nothing can bar a character from using powers that lack a keyword.
    `c.forbid(keyword=)` is the symbol"* -- while the body two lines below
    was already calling `c.forbid(lacking=)`, which does exactly that and
    is read by `dsl.usable` through `Powers.required_keywords`. Stale by
    its own code, which is the shape `content/CLAUDE.md` names.

    **It calls `forms.take_beast_form` now, which is Camille's ruling A on
    `#1045`** -- *"the class feature should grant the power and point at
    it"* -- and it fixes a bug the duplication caused.

    This body laid its own form with `label="beast form"`. `forms.BEAST` is
    **`"druid beast form"`**, and `forms.in_beast_form` compares labels --
    so a character who gained the shape through this feat was **not in
    beast form** as far as every gated row was concerned. Measured: after
    `p5032`, `in_beast_form` is True; after this row it was **False**. The
    feat granted the shape and none of the powers requiring it worked.

    That is what two hand-written bodies for one printed card cost, and it
    is the second live fault the pair held -- the first being the
    restriction itself, `#1130`.

    Sharing the helper also brings the `c.forbid` tied to the shape through
    `ends_with`, so the *"while you are in beast form"* clause ends when
    the form does rather than running to the encounter.

    What stays here is the printed *"or vice versa"*: a minor action back
    out, and the shift on the way.

    The equipment clauses are bookkeeping with no combat consequence."""
    shape = take_beast_form(c)

    def _step_out() -> None:
        """`c.endable`'s `then=` wants `() -> None`, and `c.shift` answers
        a bool -- so the lambda this replaced was a type error `ty` named
        the moment the file came into scope. Named rather than silenced:
        whether the shift happened is not this clause's business, since the
        printed line is the minor action out of the form and the step is
        what it gives, taken if there is anywhere to take it."""
        c.shift(1)

    c.endable(shape, MINOR, then=_step_out)


@power("f3647", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("cf:barbarian-berserker-f0",))
def f3647(c: Cast) -> None:
    """Temporary hit points on entering the fury.

    *"When you enter your `cf:barbarian-berserker-f0`, you gain temporary
    hit points equal to your healing surge value."*

    **Written into the feature, which is why this row has a body of
    nothing.** `content/CLAUDE.md`: *"a feat that names one power writes
    its clause into that power, gated on `c.feat`"* -- so the clause is in
    `strikers_sb._enter_fury`, inside a `c.credit(ref)` block so the
    temporary hit points are recorded as **this feat's** doing rather than
    the feature's. `implemented_in=` says so in the header, and `audit.py`
    buckets that as ELSEWHERE rather than firing this row.

    Why there and not a watch here: the fury has **two** printed doors --
    a barbarian primal attack power, and a minor action while bloodied --
    and `_enter_fury` is the one body both go through. A watch in this row
    would need a moment to hang from, and the thing it would watch for is
    the effect that function lays.

    The prerequisite is a real berserker (`{"class": "barbarian"}` and
    holding the feature), so this never meets `f3645`'s multiclass route
    and needs no leg test of its own.
    """


@power("f3648", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, swap=Swap(1, Usage.DAILY))
def f3648(c: Cast) -> None:
    """Hands over the card printed beside it. Giving a known daily up in
    exchange is settled when the character is built."""
    c.grant_row("f3648b", on=c.me, until=When.ENCOUNTER)


@power("f3648b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Ranged(5), target=NO_TARGET,
       keywords=[Keyword.PRIMAL, Keyword.SUMMONING], summon=Summon())
def f3648b(c: Cast) -> None:
    """The feat printing of `p15858`, and the two specs are identical byte
    for byte -- so `summon_of_your_aspect` is the whole body and there is
    nothing to parameterise. `#1045` ruling A.

    **This was the complete one of the pair.** The dismissal the class
    printing dropped was written here all along, so folding them moved the
    clause the other way from the other two pairs: `p15858` gained a
    printed effect rather than this row losing anything. Worth saying
    because *"delete the duplicate"* would have deleted the better body.

    The `Dropped` watch also gains `on=`, `once=` and a `label=` from the
    class printing's version, which this one had without them."""
    summon_of_your_aspect(c)


# -- the racial powers a gate pins by ref -----------------------------------


@power("f3649", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you make a Stealth check",
       on=Trigger(SkillCheck, _my_check("stealth"), "you make a Stealth check"))
def f3649(c: Cast) -> None:
    """`p377` is pinned by the gate, so "expends fade away" has a ref.
    Nothing decrements another row's uses, but `c.forbid` for the rest of
    the fight is what spending the only use of an encounter power comes
    to, and `_spend_once` holds this row to the one the racial power can
    pay for."""
    if not _spend_once(c, c.ref) or not c.may("expend p377"):
        return
    c.forbid("p377", on=c.me, until=When.ENCOUNTER)
    c.reroll_check(keep="best")


@power("f3650", level=1, cls="", usage=AT_WILL,
       action=ActionType.IMMEDIATE_REACTION, reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy misses you with a melee attack",
       on=Trigger(
           Miss, lambda w, me, ev: ev.target == me and ev.attacker != me,
           "an enemy misses you",
       ))
def f3650(c: Cast) -> None:
    """The trigger is declared and real, and the benefit is entirely
    "you can use p377", which `c.use_power` now says. The use spends
    p377, so the once-a-fight limit is that row's -- which is why the
    header is `AT_WILL` rather than carrying a second one of its own."""
    c.use_power("p377")


@power("f3651", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3651(c: Cast) -> None:
    """Heroic tier, so 3."""
    pet = c.familiar()
    if pet is not None and c.distance(pet) <= 10:
        c.heal(3, on=c.me)


@power("f3652", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3652(c: Cast) -> None:
    """Both bonuses print "feat". The language clause is not a mechanic
    this engine has anywhere -- there is no speech, so there is nothing
    to drop rather than a clause that has been silently lost."""
    me = c.me
    c.bonus("skill:bluff", 2, on=me, until=When.ENCOUNTER, kind="feat")
    c.bonus("skill:diplomacy", 2, on=me, until=When.ENCOUNTER, kind="feat")


@power("f3653", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3653(c: Cast) -> None:
    """Deliberately inert rather than blocked on the missing refs. Every
    wizard cantrip in the tree is itself `out_of_combat=True` -- the
    whole level-0 file is -- so whichever one the character picks, the
    feat's entire benefit is a row that does nothing in a fight. Naming
    the list would not change that, which is why this is finished rather
    than waiting on `spec.power_ref`."""


@power("f3654", level=1, cls="", usage=ENCOUNTER, action=ActionType.FREE,
       reach=PERSONAL, target=SELF)
def f3654(c: Cast) -> None:
    """`p1449` is pinned by the gate. `c.forbid` spends it, as in `f3649`;
    the advantage is against "each enemy adjacent to you", so it is laid
    once per neighbour."""
    me = c.me
    beside = c.within(1, side="enemy")
    if not beside:
        return
    c.forbid("p1449", on=me, until=When.ENCOUNTER)
    for foe in beside:
        c.grants_advantage(on=foe, to=me, until=When.EONT)


@power("f3656", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3656(c: Cast) -> None:
    """A Thievery check at a distance, which is a lock or a trap and never
    an attack. Deliberately inert rather than unwritten."""


@power("f3658", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p1217",
       on=Trigger(PowerUsed, _used("p1217"), "you use p1217"))
def f3658(c: Cast) -> None:
    """"A +5 power bonus to your **next** Bluff check" is `once=True`,
    which spends the modifier on the first check that could read it."""
    c.bonus(
        "skill:bluff", 5, on=c.me, until=When.EONT, kind="power", once=True
    )


@power("f3659", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you make a Diplomacy or Intimidate check",
       on=Trigger(
           SkillCheck, _my_check("diplomacy", "intimidate"),
           "you make a Diplomacy or an Intimidate check",
       ))
def f3659(c: Cast) -> None:
    """`p15829` is pinned by the gate and is declared nowhere yet, which
    costs this row nothing: `c.forbid` names a ref and does not need the
    row to exist to keep the character off it."""
    if not _spend_once(c, c.ref) or not c.may("expend p15829"):
        return
    c.forbid("p15829", on=c.me, until=When.ENCOUNTER)
    c.reroll_check(keep="best")


@power("f3661", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,        proficiency=("w:staff", "w:totem"))
def f3661(c: Cast) -> None:
    """`f3628` with a different power, and the spec now prints that
    power's ref. `p15852` is declared, so the power half is the same
    `c.grant_row`. "Once per day" is not a fight's business -- the row
    carries its own usage and the day is `chargen`'s clock."""
    c.grant_row("p15852", on=c.me, until=When.ENCOUNTER)


@power("f3662", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3662(c: Cast) -> None:
    """A printed trigger and a standing modifier on one card, so the row
    is a trait and the triggered half is a `c.watch`. "Immediately after
    you use" is `PowerResolved`: `PowerUsed` fires above the body, and a
    teleport laid there would happen before the step it follows."""
    me = c.me
    c.bonus("skill:arcana", 2, on=me, until=When.ENCOUNTER, kind="feat")

    def stepped(ev: Any) -> None:
        if ev.actor == me and ev.power == "p1450":
            c.teleport(2)

    c.watch(PowerResolved, stepped, until=When.ENCOUNTER)


@power("f3663", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you make a Bluff or Diplomacy check",
       on=Trigger(
           SkillCheck, _my_check("bluff", "diplomacy"),
           "you make a Bluff or a Diplomacy check",
       ))
def f3663(c: Cast) -> None:
    """`f3659` with `p15842` and a different pair of skills."""
    if not _spend_once(c, c.ref) or not c.may("expend p15842"):
        return
    c.forbid("p15842", on=c.me, until=When.ENCOUNTER)
    c.reroll_check(keep="best")


# -- the bard's aura, printed twice -----------------------------------------


@power("f3664", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:wand",))
def f3664(c: Cast) -> None:
    """Hands over the card printed beside it rather than `f3668b`, which
    is the same card on the other feat's page.

    The day's limit on the healing is written now: `c.spend_per_day`
    counts against `Powers.per_day`, which both rests outlive, so
    `f3664b` carries `per_day=1` and `f3668b` -- whose page prints no
    such limit -- does not."""
    c.grant_row("f3664b", on=c.me, until=When.ENCOUNTER)


f3664b = _aura_printing("f3664b", per_day=1)


@power("f3668", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3668(c: Cast) -> None:
    """"You swap X for Y" is both halves and both are sayable: `c.forbid`
    takes the row away, `c.grant_row` hands the other over. The number of
    uses the aura's healing gets is `p2339`'s, which is one, and the card
    carries two -- so the count is trimmed rather than left wrong."""
    me = c.me
    c.forbid("p2339", on=me, until=When.ENCOUNTER)
    c.grant_row("f3668b", on=me, until=When.ENCOUNTER)


f3668b = _aura_printing("f3668b")


# -- the r44 and r61 runs ---------------------------------------------------


@power("f3665", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=AreaBurst(1, 5), target=NO_TARGET, no_provoke=True)
def f3665(c: Cast) -> None:
    """The terrain plays, and the price is charged now. `c.expend_row`
    is "lose one use of the power": it takes the use and never runs the
    row, which `c.forbid` -- taking the card away for the encounter --
    is a larger thing than.

    The page offers three racial powers and records nowhere which one a
    character took, so whichever of the three is still unspent pays.
    "For your enemies" is the zone plus `c.ignores_difficult_in`."""
    if not any(c.expend_row(ref) for ref in ("p7441", "p7442", "p7443")):
        return
    zone = c.zone(c.area(), label=c.ref, until=When.EONT, difficult=True)
    c.ignores_difficult_in(zone, side="team")


@power("f3666", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3666(c: Cast) -> None:
    """The saving throw bonus is the whole of the mechanics; not eating
    and not sleeping belong to the calendar. The save context carries
    `ongoing`, which is what "against ongoing damage" asks."""
    c.bonus(
        "save", 2, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: bool(ctx.get("ongoing")),
    )


@power("f3669", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you make a charge attack",
       on=Trigger(
           AttackDeclared, _my_charge, "you charge", window=Window.BEFORE
       ))
def f3669(c: Cast) -> None:
    """Combat advantage is a relation on a named creature, so it is laid
    at the declaration and spent by the roll it was laid for. `charge`
    rides on `AttackDeclared` as a plain attribute, hence the `getattr`
    in the predicate."""
    c.grants_advantage(on=c.trigger.target, to=c.me, until=When.EOT, once=True)


@power("f3670", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, )
def f3670(c: Cast) -> None:
    """Written. Both halves of the paragraph this row went through are now true.

    The gate was never the problem -- two creatures in one square is a thing
    the grid allows, and `query.squares` overlapping an ally's is the read.
    The payout was, and the fix was at the read site rather than at a door:
    `query.cover_between` passes the attack context down to
    `_carried_cover`, which until now asked the carried `"cover"` modifier
    with `{}`. So `ctx["reach"]` is readable inside the gate and the card's
    enumeration is sayable exactly as printed. #644.

    **The enumeration is the point, so it is spelled out rather than
    negated.** "Melee attacks and ranged attacks" is two of the six
    `Range.kind` words; writing it as "not a burst" would have quietly
    covered a `personal` row and a wall. `dsl.AREA_OR_CLOSE` exists for the
    opposite question and is deliberately not used here -- it lumps close
    and area together, and this card distinguishes them by not mentioning
    either.
    """
    me = c.me

    def shielded_by_an_ally(ctx: dict[str, Any]) -> bool:
        if ctx.get("reach") not in ("melee", "ranged"):
            return False
        mine = squares_of(c.world, me)
        if not mine:
            return False
        side = team(c.world, me)
        return any(
            other != me
            and team(c.world, other) is side
            and squares_of(c.world, other) & mine
            for other in creatures(c.world)
        )

    c.cover(on=me, until=When.ENCOUNTER, when=shielded_by_an_ally)



@power("f3671", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w:totem",))
def f3671(c: Cast) -> None:
    """Both halves -- heroic tier, so +1.

    Re-read: `c.ignore_cover` is "you ignore cover **and concealment**
    when attacking", and `partial=True` is the narrower printed line,
    waiving the ordinary -2 and leaving superior cover standing. So the
    concealment half was never missing and the marker was wrong. Both
    halves are gated on the implement attack rather than laid flat: the
    card pays for the totem, not for the character."""
    me = c.me

    def through_the_totem(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return (
            row is not None
            and Keyword.IMPLEMENT in row.keywords
            and _wielding(c, "w:totem")
        )

    c.bonus("attack", 1, kind="feat", on=me, until=When.ENCOUNTER,
            when=through_the_totem)
    c.ignore_cover(on=me, until=When.ENCOUNTER, partial=True,
                   when=through_the_totem)

@power("f3672", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3672(c: Cast) -> None:
    """"Two-handed melee weapon" is two properties the table does carry,
    so no marker. The damage half is gated on `charge`, which the damage
    context does hand out -- unlike `ranged`, which it does not."""
    me = c.me

    def two_handed_melee(ctx: dict[str, Any]) -> bool:
        arm = swung(c.world, me, ctx)
        return arm is not None and arm.two_handed and not arm.ranged

    c.bonus(
        "attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
        when=two_handed_melee,
    )
    c.bonus(
        "damage", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("charge", False) and two_handed_melee(ctx),
    )


@power("f3673", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3673(c: Cast) -> None:
    """Both halves.

    The old marker said `c.threatens` reached only opportunity attacks
    and that is no longer true: `dsl` measures a melee line as
    `1 + mods.total("reach")` and `movement` measures the opportunity
    ring the same way, so the one modifier lengthens both. `c.threatens`
    lays it, and its own docstring says "gains reach 2" can raise it.

    Written as a trait rather than a trigger because the skill bonus is
    a standing modifier: declared `on=Trigger(PowerUsed, ...)` the body
    would run only on the racial use and the +2 would never be laid.
    """
    me = c.me
    c.bonus("skill:acrobatics", 2, on=me, until=When.ENCOUNTER, kind="feat")

    def used_it(ev: Any) -> None:
        if ev.actor == me and ev.power in R44:
            c.threatens(2, on=me, until=When.EONT)

    c.watch(PowerUsed, used_it, until=When.ENCOUNTER)


@power("f3674", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3674(c: Cast) -> None:
    """A disguise assumed during a short rest and undone as a minor
    action. There is no recognition on the board, so it is inert."""


@power("f3675", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF,        proficiency=("w:orb", "w:staff", "w:wand"))
def f3675(c: Cast) -> None:
    """Hands over `p15850` itself, which is the card printed beside it.

    **`f3675b` used to exist and be handed over instead**, and deleting it
    is Camille's call on `#1045`: *"The class feature should grant the
    power and point at it."* One implementation per printed card.

    This pair is the one of the four where folding is **free**, measured
    rather than assumed: both declarations were `DAILY`/`STANDARD`,
    `out_of_combat=True` and narrative, and the only difference between
    the bodies was that `p15850` emits a `c.note` and `f3675b` emitted
    nothing at all. So pointing at the class power loses no clause and
    gains the note -- the granted card now says what it did.

    The other three pairs are **not** free and `#1045` carries the
    measurement: their bodies have already drifted, in both directions,
    and each needs reading against its printed card rather than deleting.
    """
    c.grant_row("p15850", on=c.me, until=When.ENCOUNTER)


@power("f3679", level=1, cls="", usage=AT_WILL, action=ActionType.FREE,
       reach=Melee(1), target=ONE_ALLY, once_per_round=True)
def f3679(c: Cast) -> None:
    """A free action the character takes, not a trait, so it is a row
    with a target rather than a `c.watch`.

    Re-aimed and then finished. The old marker said nothing lists the
    effects standing on me; `Effects.of` does, and `actions.act` already
    walks it to find the prone hold when a creature stands. So the burn
    is found there, `c.transfer` moves the hold intact, and the increase
    is a fresh `c.ongoing` of the same type -- which supersedes rather
    than stacks, the higher of two burns of one type being the printed
    rule, and the higher is the one this row just made."""
    ally = c.target
    if ally is None:
        return
    # **The tuple is carried beside the effect, not re-read off it.** The
    # filter proves `eff.ongoing is not None`, and that narrowing does not
    # survive into the `key=` lambda or the line after -- so `ty` reported
    # two `not-subscriptable` on `None` the moment this file came into
    # scope. Pairing them answers both and reads the field once.
    burns = [
        (eff, eff.ongoing) for eff in c.world.effects.of(c.me)
        if eff.ongoing is not None
        and eff.ongoing[1] is DamageType.UNTYPED
        and not eff.ongoing_types
    ]
    if not burns:
        return
    worst, hurt = max(burns, key=lambda pair: pair[1][0])
    amount = hurt[0]
    if c.transfer(worst, to=ally) is None:
        return
    c.ongoing(amount + 5, DamageType.UNTYPED, on=ally)


@power("f3680", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF, narrative=("skill:stealth",))
def f3680(c: Cast) -> None:
    """The Stealth half is a skill check and is why this carries
    `narrative=`: a +5 to hide is not a thing a fight rolls.

    What *is* written is the other half of the card, and it is gated on
    standing in darkness, which `c.unlit` now answers."""
    c.bonus("skill:stealth", 5, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: c.unlit())


@power("f3682", level=1, cls="", usage=AT_WILL, action=NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you bloody an enemy with an attack",
       on=Trigger(DamageApplied, _i_bloodied_them, "you bloody an enemy", at_once=True))
def f3682(c: Cast) -> None:
    """Declared on the blow rather than on `Bloodied`, which carries
    `actor` and no source and so cannot say whose attack did it. The
    extra five cannot loop: the second packet is dealt to a creature
    already under half, so the crossing is not made twice."""
    c.flat(5, on=c.trigger.target)


@power("f3683", level=1, cls="", usage=ENCOUNTER, action=NONE,
       reach=PERSONAL, target=SELF)
def f3683(c: Cast) -> None:
    """A standing bonus and a printed rider, so a trait with a `c.watch`.
    The save context carries the effect's `conditions`, which is how
    "dazing, stunning or dominating" is picked out, and its `ongoing`
    and `dtype` for the psychic burn. The payout half has only the
    effect's label to read -- `SavingThrow` carries `against` and no
    conditions -- so it matches on the same words by name."""
    me = c.me
    numbing = frozenset(
        {Condition.DAZED, Condition.STUNNED, Condition.DOMINATED}
    )

    def mine(ctx: dict[str, Any]) -> bool:
        if ctx.get("conditions", frozenset()) & numbing:
            return True
        return bool(ctx.get("ongoing")) and ctx.get("dtype") is DamageType.PSYCHIC

    c.bonus("save", 2, on=me, until=When.ENCOUNTER, kind="feat", when=mine)

    def shook_it_off(ev: Any) -> None:
        label = str(ev.against).lower()
        if ev.actor != me or not ev.saved:
            return
        if not any(w in label for w in ("dazed", "stunned", "dominated", "psychic")):
            return
        c.shift(1)
        for d in ALL_DEFENCES:
            c.bonus(d, 2, on=me, until=When.SONT)

    c.watch(SavingThrow, shook_it_off, until=When.ENCOUNTER)
