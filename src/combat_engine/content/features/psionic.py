"""The three psionic class pages: battlemind, monk and psion.

Only the class-page rows. **The cards these pages print inline are already
in the tree under their own `p` refs** -- `powers/battlemind/level_0.py`,
`powers/monk/level_0.py` and `powers/psion/level_0.py` carry all fifteen of
them -- so nothing here re-declares one. A sub-option that reads "you gain
<card>" hands over the `p` ref that already exists.

Two of the three pages print the same power-point paragraph, and it used
to be the one thing on either page the engine could not say.
`chargen.CLASSES[...].power_points` was already a column, so a character
*had* the points; what was missing was the spend. `dsl.use(augment=)` is
that spend -- it settles how many points buy a use **before** the targets
are chosen, which is the only moment an augment that widens a target line
can be honoured -- so both parent rows are now `out_of_combat=True`: their
printed content is a resource and a rule, and neither is a body.

The other shape that recurs here is a **choice**, and it now has legs to
stand on. The monk prints five traditions, the psion three disciplines and
the battlemind four options; `chargen.BUILDS` carries one leg per option,
named for that option's own ref, so each sub-option row opens by asking
`c.build` whether this character took it. That is the *exclusivity* the
three pages print and that every one of these rows used to drop: taking
one option now takes the other four away.

The two parent rows are left holding nothing. Their whole printed content
was the word *one*, which the children's gates say between them, so both
are `out_of_combat=True` -- deliberately inert, in the sense
`docs/AUTHORING.md` gives the flag, rather than unwritten.

`chargen.loadout` deals a class every level 0 row it has, so `c.grant_row`
on a card the character already knows is a no-op in practice. It is still
what the printed sentence says, it adds no second copy to the menu, and it
is what will start mattering the day the legs exist.
"""

from __future__ import annotations

from combat_engine.content.features.builds import on_leg
from combat_engine.engine import (
    AC,
    ENCOUNTER,
    NO_TARGET,
    PERSONAL,
    WILL,
    ActionType,
    Cast,
    DamageType,
    Keyword,
    Moved,
    When,
    power,
)
from combat_engine.engine.components import Defences

PSIONIC = [Keyword.PSIONIC]

# -- battlemind -------------------------------------------------------------


@power(
    "cf:battlemind-f0",
    level=0,
    cls="battlemind",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
    out_of_combat=True,
)
def battlemind_augment(c: Cast) -> None:
    """Power points and the augmentable keyword, and both are now real.

    The pool was always data -- `chargen.CLASSES[...].power_points` --
    and what was missing was the door a *use* goes through. It exists:
    `dsl.use(augment=)` settles the spend **before** targets are chosen,
    `dsl.Augment` is how a row declares the forms that spend buys, and
    `actions.legal` offers each affordable one as its own entry so that
    picking an augment is something the player does.

    Which leaves this row holding nothing to run. Its whole printed
    content is a resource the character is built with and a rule the
    engine now keeps, exactly as `cf:battlemind-f2`'s content is the word
    *one* and its children say it. `out_of_combat=True` is the flag for
    that -- deliberately inert rather than unwritten -- and it is the
    honest end of issue #170 for this row.
    """


@power(
    "cf:battlemind-f1",
    level=0,
    cls="battlemind",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def battlemind_three_powers(c: Cast) -> None:
    """Three named level 0 rows, handed over.

    `chargen.loadout` already deals all three to every battlemind, so this
    is the printed sentence rather than the thing that makes it true. It is
    written anyway because the sentence is the feature: strip the class of
    its dealt rows and this is what puts them back.
    """
    for ref in ("p10438", "p10439", "p10440"):
        c.grant_row(ref, on=c.me, until=When.ENCOUNTER)


@power(
    "cf:battlemind-f2",
    level=0,
    cls="battlemind",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
    out_of_combat=True,
)
def battlemind_option(c: Cast) -> None:
    """The header of a four-way choice, and the choice is all it is.

    Its four children carry the content, and each of them now refuses
    itself on the three legs it is not for, which is the word *one* said
    where it can be read. Nothing is left for the parent to do.
    """


@power(
    "cf:battlemind-f2s0",
    requires=on_leg("f2s0"),
    level=0,
    cls="battlemind",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def battlemind_option_resilience(c: Cast) -> None:
    """One of the four options, and its whole content is the card it names,
    which is already written in `powers/battlemind/level_0.py`."""
    if not c.build("f2s0"):
        return
    c.grant_row("p11155", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:battlemind-f2s1",
    requires=on_leg("f2s1"),
    level=0,
    cls="battlemind",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def battlemind_option_strike(c: Cast) -> None:
    if not c.build("f2s1"):
        return
    c.grant_row("p13024", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:battlemind-f2s2",
    requires=on_leg("f2s2"),
    level=0,
    cls="battlemind",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def battlemind_option_speed(c: Cast) -> None:
    if not c.build("f2s2"):
        return
    c.grant_row("p10441", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:battlemind-f2s3",
    requires=on_leg("f2s3"),
    level=0,
    cls="battlemind",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def battlemind_option_focus(c: Cast) -> None:
    if not c.build("f2s3"):
        return
    c.grant_row("p12418", on=c.me, until=When.ENCOUNTER)


# -- monk -------------------------------------------------------------------
#
# A tradition is one of the five level 0 cards plus one standing modifier.
# The cards are `FLURRIES` in `powers/monk/level_0.py` and are not touched
# here; only the modifier and the hand-over are.


@power(
    "cf:monk-f0s0",
    requires=on_leg("f0s0"),
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def monk_tradition_centred(c: Cast) -> None:
    """The hand-over, and only the hand-over.

    **The defence half belongs to `cf:monk-f0` and is not repeated here.**
    That row already lays this tradition's step of Fortitude -- it is the
    one tradition benefit the parent's page carries -- and an untyped bonus
    stacks, so writing it again is a silently doubled number rather than a
    visible duplicate. The parent carries what it carries; this row carries
    the card the parent explicitly does not assign.
    """
    if not c.build("f0s0"):
        return
    c.grant_row("p7448", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:monk-f0s1",
    requires=on_leg("f0s1"),
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL, Keyword.FIRE, Keyword.PSIONIC],
)
def monk_tradition_wind(c: Cast) -> None:
    """"If you already have fire resistance equal to or higher than this,
    increase it by 2" is the printed collision rule, and it is written.

    **`c.resist` adds rather than taking the highest**, which is the
    opposite of the printed stacking rule for resistances -- so the delta
    is computed here and handed over, not the card's number. A monk already
    resisting 10 gains 2 and ends on 12; one resisting 3 gains 2 and ends
    on 5, which is "you gain resist 5" and not 8.
    """
    if not c.build("f0s1"):
        return
    held = c.world.get(c.me, Defences)
    standing = held.resist.get(DamageType.FIRE, 0) if held is not None else 0
    c.resist(2 if standing >= 5 else 5 - standing, DamageType.FIRE, on=c.me)
    c.grant_row("p16131", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:monk-f0s2",
    requires=on_leg("f0s2"),
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL, Keyword.PSIONIC],
)
def monk_tradition_tide(c: Cast) -> None:
    """Two clauses about being shoved, and they need different tools.

    The first is a held modifier -- `c.resist_forced` shortens every push,
    pull and slide, wherever it comes from -- and the printed "an enemy" is
    not asked, because a forced move rides no attacker.

    The second waits for the move to finish, so it watches `Moved` and not
    `MoveStart`: the card says "after the forced movement is resolved", and
    on `MoveStart` nothing has happened yet. `Moved` carries `kind_` as a
    plain attribute, which is the only place the three forced kinds can be
    told from a walk.
    """
    if not c.build("f0s2"):
        return
    me = c.me
    c.grant_row("p16132", on=me, until=When.ENCOUNTER)
    c.resist_forced(1, on=me, until=When.ENCOUNTER)

    def shoved(ev: Moved) -> None:
        if ev.actor != me:
            return
        if getattr(ev, "kind_", "") not in ("push", "pull", "slide"):
            return
        c.shift(1)

    c.watch(Moved, shoved, until=When.ENCOUNTER, on=me, label="cf:monk-f0s2", waits=True)


@power(
    "cf:monk-f0s3",
    requires=on_leg("f0s3"),
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def monk_tradition_iron(c: Cast) -> None:
    """`kind="shield"` because that is the word the card prints in front of
    "bonus", which also makes it not stack with a real shield -- the printed
    consequence, and the reason the word is not a guess.

    The gate is live rather than measured once: `c.wielding` is asked inside
    the modifier, so a monk that swaps to its fists loses the bonus for as
    long as they are what it is holding. That is what "while wielding"
    says, and it is normally *off* -- `chargen` arms a monk with
    `w:unarmed`, which is the one weapon this excludes.
    """
    if not c.build("f0s3"):
        return
    c.bonus(
        AC, 1, on=c.me, until=When.ENCOUNTER, kind="shield",
        when=lambda _ctx: not c.wielding("unarmed"),
    )
    c.grant_row("p13123", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:monk-f0s4",
    requires=on_leg("f0s4"),
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def monk_tradition_stone(c: Cast) -> None:
    """Untyped: the card prints "+1 bonus" with no type word in front of it.
    The paragon steps are out of scope. `cf:monk-f0` lays a Fortitude step
    and no Will one, so unlike the first tradition this half is the child's
    to write."""
    if not c.build("f0s4"):
        return
    c.grant_row("p11207", on=c.me, until=When.ENCOUNTER)
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER)


@power(
    "cf:monk-f1",
    level=0,
    cls="monk",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
    out_of_combat=True,
)
def monk_unarmed_strike(c: Cast) -> None:
    """The feature is a weapon, and a weapon is not something a body can
    make.

    Most of it is already true by data: `chargen.CLASSES["monk"].weapons`
    carries `w3678`, a simple weapon in the unarmed group with a +3
    proficiency bonus and a d8, so every monk the tree deals is already
    swinging the printed thing.

    **And the off-hand property is there too, where this note said it was
    not.** It read *"the off-hand property, which `Weapon.properties` is
    empty for"*. Measured off the loaded weapon:

        Weapon(ref='w3678', slug=..., damage='1d8', proficiency=3,
               group='unarmed', category='simple', hands='one-handed',
               properties=frozenset({'one-handed', 'off-hand'}))

    So three of the four printed facts -- the group, the proficiency bonus,
    the damage die and the off-hand property -- are all carried. The spec
    names the weapon by ref as well, so `spec.weapon_ref()` is not a
    missing citation either.

    **What is actually left is two clauses, and neither is a modifier.**

    * *"You must have a hand free to use your `w3678`."* `query.can_wield`
      is the right home -- it is where the printed refusals live, three of
      them from the *Weapons and Size* glossary -- but the rule cannot be
      keyed on the **group**: `w3635` and `w3724` are unarmed-group weapons
      a character *buys and holds*, so refusing the group for a full hand
      would refuse those wrongly. It wants a field on the weapon saying
      this one is a natural strike, which is an ETL change.
    * *"Your `w3678` can benefit from an `i1775`."* **Not**
      `Weapon.as_implement`, which was my first answer and is a
      per-character *grant* -- its own docstring is about the printed
      *"you can use this weapon as an implement"* and records that it
      overwrites `group`. `i1775` is a **ki focus** (`base='["ki focus"]'`,
      `enh_to='attack_damage'`), so the clause is an implement's
      **enhancement** reaching this weapon, and that family is modelled:
      `Gear.implement` exists precisely because *"the moment a magic
      implement has an enhancement bonus, that bonus is read off the mace
      instead"*. The open question is whether an unarmed strike picks it
      up, given `Gear.main` and `Gear.implement` are separate for a
      documented reason -- an engine question, not a column.

    So the marker is right that this is *"a weapon, and a weapon is not
    something a body can make"*, and wrong about which facts are missing.
    `spec.weapon_ref()` is gone: the spec **does** name `w3678` by ref, and
    it names `i1775` too, both read straight out of `game.db`. The two
    symbols now are the two remaining halves, and both are weapon
    **fields**, so they wait on the ETL batch. #1229.

    **Both remaining halves are written now, and neither was a column.**

    * *"You must have a hand free to use your `w3678`."* `Weapon.natural`
      is the field, and the group could not be it -- `w3635` and `w3724`
      are unarmed-group weapons a character **buys and holds**, so
      refusing the group for a full hand would refuse those wrongly.
      Three readers fall out of the one fact: `Gear.hands_free` does not
      count a natural weapon as occupying a hand (it *is* the hand),
      `Gear.melee` withholds it when no hand is free, and `Gear.wield`
      never stows it.

      That last one is not tidiness. `wield`'s two-handed branch stows
      everything else, and `stowed` persists -- so a monk that took up a
      greataxe would have lost its own strike **for good**. Measured while
      the field was added.

      `query.can_wield` carries the refusal too, which is where this
      docstring used to say it belonged. It is not enough on its own:
      that function has **no production caller** -- only `drivers` -- so a
      rule written only there would be read by nobody. `Gear.melee` is
      the door `Gear.main` filters through and 86 callers reach.

    * *"Your `w3678` can benefit from an `i1775`."*
      `Cast._enhancement_of` falls back to the implement in hand when the
      swung weapon is natural and has no enhancement of its own -- which a
      body always has, since it cannot be enchanted.

      Narrowed by `Weapon.lends_natural`, not to implements generally: a
      rod's enhancement has no business reaching a fist. The flag is
      declared on `chargen.KI_FOCUS`, which is where the printed family is
      known, because `engine` must neither name an item nor import
      `chargen` -- the same arrangement `Weapon.natural` has.

      **This was written with a slug test first and `leaks.py --cited`
      refused it**: the slug *is* the item's printed name, and two files
      that cite `i1775` were printing it. The flag is the fix and it is
      also the better design, since one more member of the family needs a
      flag rather than a second literal.

      Honest limit: everything `chargen` deals is plain, so this pays
      nothing until a magic one is in play.

    **`out_of_combat=True`**, which is what the row is: every printed fact
    is now true of a dealt monk and none of them is a thing a body does in
    a fight. `cf:assassin-executioner-f3` is the same shape and carries no
    marker either.
    """


# -- psion ------------------------------------------------------------------


@power(
    "cf:psion-f0",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
    out_of_combat=True,
)
def psion_discipline(c: Cast) -> None:
    """"Choose one of these options", and the options are the children.
    Same shape as `cf:battlemind-f2`: the word *one* is the parent's whole
    content and each child says it now."""


@power(
    "cf:psion-f0s0",
    requires=on_leg("f0s0"),
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.CONJURATION, Keyword.PSIONIC],
)
def psion_discipline_shaper(c: Cast) -> None:
    """One of the three disciplines; each hands over two cards, both of
    which are already written in `powers/psion/level_0.py`."""
    if not c.build("f0s0"):
        return
    for ref in ("p13300", "p13301"):
        c.grant_row(ref, on=c.me, until=When.ENCOUNTER)


@power(
    "cf:psion-f0s1",
    requires=on_leg("f0s1"),
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def psion_discipline_telekinetic(c: Cast) -> None:
    if not c.build("f0s1"):
        return
    for ref in ("p11267", "p11268"):
        c.grant_row(ref, on=c.me, until=When.ENCOUNTER)


@power(
    "cf:psion-f0s2",
    requires=on_leg("f0s2"),
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
)
def psion_discipline_telepath(c: Cast) -> None:
    if not c.build("f0s2"):
        return
    for ref in ("p8224", "p8225"):
        c.grant_row(ref, on=c.me, until=When.ENCOUNTER)


@power(
    "cf:psion-f1",
    level=0,
    cls="psion",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=PSIONIC,
    out_of_combat=True,
)
def psion_augment(c: Cast) -> None:
    """The same paragraph the battlemind prints, and it is closed the same
    way. See `cf:battlemind-f0`: the pool is chargen's, the spend is
    `dsl.use(augment=)`, and nothing is left for a body. Issue #170.
    """
