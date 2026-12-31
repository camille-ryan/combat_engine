"""What themes give at levels 5 and 10. Every page prints these as prose.

A row is named after its theme and the level: `x7_872f5` is what `x7_872` gives at
level 5. Nobody picks these, so each is a level 0 row like the first feature, and
`chargen.themes.comes_at` reads the level off the ref. Where the page gives a power
card instead, the card's own row is it (`CARDS_AT` there) and none is here. #2011.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from combat_engine.content.items.alchemical import ALCHEMICAL, of_category
from combat_engine.content.items.wondrous import BLESSINGS
from combat_engine.engine import (
    AC,
    AT_WILL,
    FORT,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    REF,
    WILL,
    Ability,
    ActionPoints,
    ActionPointSpent,
    ActionType,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Build,
    Cast,
    CheckDeclared,
    Companion,
    Condition,
    Cover,
    DamageApplied,
    DamageType,
    Dropped,
    Gear,
    Health,
    Hit,
    Initiative,
    Keyword,
    Melee,
    Miss,
    Movement,
    PowerResolved,
    Powers,
    PowerUsed,
    Ranged,
    SavingThrow,
    SkillCheck,
    Skills,
    SurgeSpent,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    World,
    get,
    power,
    query,
)
from combat_engine.engine.actions import (
    DIVERSION_PURPOSE,
    DIVERSION_USE,
    FEINT_PURPOSE,
    FEINT_USE,
    FIRST_AID_SAVE_DC,
    FIRST_AID_WIND_DC,
    SPOT_PURPOSE,
    _bluff_beneficiary,
)
from combat_engine.engine.events import SecondWind
from combat_engine.engine.skills import check as roll_check
from combat_engine.engine.skills import modifier

DEFENCES = (AC, FORT, REF, WILL)


def _feature(ref: str, **marks: Any) -> Any:
    """The header, which is the same on every row here that is always on.

    At-will: a party that fights again without a rest has its encounter rows spent,
    and one of these would then not be laid at all.
    """
    return power(ref, level=0, cls=ref.partition("f")[0], usage=AT_WILL,
                 action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET, **marks)


def _skills(ref: str, amount: int, *skills: str, why: str = "") -> None:
    """*"You gain a +2 power bonus to X checks and Y checks."*"""

    @_feature(ref)
    def row(c: Cast) -> None:
        for skill in skills:
            c.bonus(f"skill:{skill}", amount, on=c.me, until=When.ENCOUNTER, kind="power")

    row.__name__ = ref
    row.__doc__ = why or f"+{amount} to {' and '.join(skills)}."


# -- a bonus to skills, level 5 ---------------------------------------------

_skills("x7_853f5", 2, "religion", "insight")
_skills("x7_855f5", 2, "bluff", "insight")
_skills("x7_856f5", 2, "diplomacy", "intimidate")
_skills("x7_857f5", 2, "insight", "perception")
_skills("x7_863f5", 2, "intimidate", "streetwise")
_skills("x7_868f5", 2, "bluff", "stealth")
_skills("x7_869f5", 2, "history", "nature")
_skills("x7_885f5", 2, "nature", "perception")
_skills("x7_887f5", 2, "diplomacy", "streetwise")
_skills("x7_897f5", 2, "stealth", "thievery")
_skills("x7_898f5", 2, "perception")
_skills("x7_921f5", 2, "insight", "perception")
_skills("x7_924f5", 2, "bluff", "streetwise")
_skills("x7_935f5", 2, "diplomacy", "intimidate")
_skills("x7_938f5", 2, "bluff", "intimidate")
_skills("x7_940f5", 2, "diplomacy", "intimidate")
_skills("x7_943f5", 2, "intimidate", why="The language is for the story to tell.")
_skills("x7_974f5", 2, "history", "religion")
_skills("x7_977f5", 2, "insight", "perception")
_skills("x7_979f5", 2, "arcana", "endurance")
_skills("x7_987f5", 2, "dungeoneering", why="The language is for the story to tell.")
_skills("x7_988f5", 2, "perception", "thievery")
_skills("x7_990f5", 2, "bluff", "diplomacy")
_skills("x7_991f5", 2, "dungeoneering", "endurance")
_skills("x7_998f5", 2, "diplomacy", "intimidate")
_skills("x7_1005f5", 2, "bluff", "stealth")
_skills("x7_1006f5", 2, "acrobatics", "stealth")
_skills("x7_1008f5", 2, "endurance", "perception")
_skills("x7_1009f5", 2, "acrobatics", "athletics")
_skills("x7_1010f5", 2, "arcana", "bluff")
_skills("x7_1012f5", 2, "athletics", "acrobatics")
_skills("x7_1014f5", 2, "arcana", "stealth")
_skills("x7_1015f5", 2, "arcana", "religion")
_skills("x7_1018f5", 2, "bluff", "perception")


# -- a bonus to skills, level 10 --------------------------------------------

_skills("x7_852f10", 3, "arcana", why="The language is for the story to tell.")
_skills("x7_860f10", 2, "diplomacy", "insight")
_skills("x7_862f10", 5, "streetwise",
        why="A check for free once a day costs a story nothing to begin with.")
_skills("x7_864f10", 2, "intimidate", "streetwise")
_skills("x7_870f10", 3, "intimidate")
_skills("x7_871f10", 2, "athletics", "intimidate")
_skills("x7_874f10", 2, "bluff", "stealth")
_skills("x7_990f10", 2, "streetwise", why="The language is for the story to tell.")


# -- defences ----------------------------------------------------------------


@_feature("x7_851f10")
def x7_851f10(c: Cast) -> None:
    """The +4 is the level 5 bonus grown. Both are power bonuses, so the larger counts."""
    c.bonus(WILL, 2, on=c.me, until=When.ENCOUNTER, kind="power")
    c.bonus("skill:arcana", 4, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_939f10")
def x7_939f10(c: Cast) -> None:
    c.bonus(FORT, 1, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_945f10")
def x7_945f10(c: Cast) -> None:
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_987f10")
def x7_987f10(c: Cast) -> None:
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_1019f10")
def x7_1019f10(c: Cast) -> None:
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_863f10")
def x7_863f10(c: Cast) -> None:
    for defence in DEFENCES:
        c.bonus(defence, 1, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: c.bloodied(on=c.me))


@_feature("x7_923f5")
def x7_923f5(c: Cast) -> None:
    for defence in (FORT, WILL):
        c.bonus(defence, 1, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: c.bloodied(on=c.me))


@_feature("x7_925f5")
def x7_925f5(c: Cast) -> None:
    """A bonus while not bloodied, and a penalty of the same size while bloodied."""
    for defence in (FORT, REF, WILL):
        c.bonus(defence, 1, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: not c.bloodied(on=c.me))
        c.penalty(defence, 1, on=c.me, until=When.ENCOUNTER,
                  when=lambda ctx: c.bloodied(on=c.me))


# -- saving throws -----------------------------------------------------------


def _ongoing_poison(ctx: dict[str, Any]) -> bool:
    return bool(ctx.get("ongoing")) and DamageType.POISON in ctx.get("dtypes", ())


@_feature("x7_856f10")
def x7_856f10(c: Cast) -> None:
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_861f10")
def x7_861f10(c: Cast) -> None:
    c.bonus(FORT, 1, on=c.me, until=When.ENCOUNTER, kind="power")
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="untyped", when=_ongoing_poison)


@_feature("x7_921f10")
def x7_921f10(c: Cast) -> None:
    held = {Condition.DAZED, Condition.DOMINATED, Condition.STUNNED}
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: Keyword.FEAR in ctx.get("keywords", ())
            or bool(held & set(ctx.get("conditions", ()))))


@_feature("x7_937f10")
def x7_937f10(c: Cast) -> None:
    held = {Condition.IMMOBILIZED, Condition.RESTRAINED, Condition.SLOWED}
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: bool(held & set(ctx.get("conditions", ()))))


@_feature("x7_948f10")
def x7_948f10(c: Cast) -> None:
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: bool(
                {Keyword.CHARM, Keyword.FEAR} & set(ctx.get("keywords", ()))))


# -- initiative --------------------------------------------------------------


@_feature("x7_982f10")
def x7_982f10(c: Cast) -> None:
    c.initiative(4, on=c.me, kind="power")


@_feature("x7_985f10")
def x7_985f10(c: Cast) -> None:
    c.initiative(2, on=c.me, kind="power")
    c.bonus("skill:intimidate", 2, on=c.me, until=When.ENCOUNTER, kind="power")


# -- resistance, and one more surge ------------------------------------------


@_feature("x7_872f5")
def x7_872f5(c: Cast) -> None:
    """The most a hero can hold goes up. The surge itself comes only to a hero who
    has not spent one: every fight of a day lays this again, and a story hands the
    spent count back first."""
    if not c.once_per_board(c.me):
        return
    health = c.world.need(c.me, Health)
    full = health.surges >= health.max_surges
    c.ceiling("surges", 1, on=c.me)
    if full:
        c.regain_surge(1, on=c.me)


@_feature("x7_875f10")
def x7_875f10(c: Cast) -> None:
    """10, or 5 more than the race gives. `rt:r8-t1` is 5 plus half the level, and
    the other race with one has 5, which comes to 10 again."""
    racial = "rt:r8-t1" in c.world.need(c.me, Powers).known
    c.resist(10 + (c.level // 2 if racial else 0), DamageType.FIRE,
             on=c.me, until=When.ENCOUNTER)


@_feature("x7_1001f5")
def x7_1001f5(c: Cast) -> None:
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="power", when=_ongoing_poison)
    c.resist(5 + c.level // 2, DamageType.POISON, on=c.me, until=When.ENCOUNTER)


# -- a bonus to skills with a condition on it --------------------------------


def _toward(ref: str, amount: int, *skills: str, whom: Callable[[Cast, int], bool],
            why: str) -> None:
    """*"A +2 bonus to X checks against creatures of a kind."* No bonus word printed."""

    @_feature(ref)
    def row(c: Cast) -> None:
        def about(ctx: dict[str, Any]) -> bool:
            who = ctx.get("target")
            return who is not None and whom(c, who)

        for skill in skills:
            c.bonus(f"skill:{skill}", amount, on=c.me, until=When.ENCOUNTER,
                    kind="untyped", when=about)

    row.__name__ = ref
    row.__doc__ = why


def _of(*kinds: str) -> Callable[[Cast, int], bool]:
    return lambda c, who: any(c.is_kind(k, on=who) for k in kinds)


_toward("x7_850f10", 2, "bluff", "diplomacy", "insight", "intimidate",
        whom=lambda c, who: c.is_kind("natural", on=who) and c.is_kind("beast", on=who),
        why="A natural beast is both words at once.")
_toward("x7_870f5", 4, "insight", whom=_of("beast"),
        why="Nobody tracks anybody in a fight, and a people is not a kind a creature has.")
_toward("x7_872f10", 4, "bluff", "diplomacy", "intimidate",
        whom=lambda c, who: c.is_kind("dwarf", on=who) or c.race_of(who) == "r2",
        why="A creature has the word on its type line, and a hero has a race.")
_toward("x7_875f5", 4, "diplomacy", whom=_of("devil", "duergar"),
        why="The two that are a kind. Whom a creature serves is on no type line.")
_toward("x7_948f5", 2, "bluff", "diplomacy", "insight", whom=_of("elemental"),
        why="Three skills. `x7_950f5` has four.")
_toward("x7_950f5", 2, "bluff", "diplomacy", "insight", "intimidate",
        whom=_of("elemental"), why="Four skills. `x7_948f5` has three.")


@_feature("x7_861f5")
def x7_861f5(c: Cast) -> None:
    """The faster march and the bonus lent on it are both about the road."""
    c.bonus("skill:endurance", 2, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_939f5")
def x7_939f5(c: Cast) -> None:
    """The ritual is for the story."""
    c.bonus("skill:nature", 2, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_866f10")
def x7_866f10(c: Cast) -> None:
    """A search is what a hero does with an action to find a hidden creature."""
    c.bonus("skill:perception", 4, on=c.me, until=When.ENCOUNTER, kind="untyped",
            when=lambda ctx: ctx.get("purpose") == SPOT_PURPOSE)


@_feature("x7_1008f10")
def x7_1008f10(c: Cast) -> None:
    c.bonus("skill", 3, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: c.world.need(c.me, Health).temp > 0)


KNOWLEDGE = ("arcana", "dungeoneering", "history", "nature", "religion")


@_feature("x7_927f5")
def x7_927f5(c: Cast) -> None:
    """In a fight a knowledge check is one that asks what a creature is. On a board
    with no enemy the story is asking what the hero knows."""

    def asks(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        if who is not None:
            return ctx.get("skill") == query.knowledge_skill(c.world, who)
        return not c.enemies() and not ctx.get("purpose")

    for skill in KNOWLEDGE:
        c.bonus(f"skill:{skill}", 2, on=c.me, until=When.ENCOUNTER, kind="power",
                when=asks)


@_feature("x7_1003f10")
def x7_1003f10(c: Cast) -> None:
    """Intelligence for Wisdom is the difference between them, when it is better. The
    quicker ritual is for the story."""
    c.bonus("skill:dungeoneering", max(0, c.int_mod - c.wis_mod), on=c.me,
            until=When.ENCOUNTER, kind="untyped")


# -- a check rolled twice, or again ------------------------------------------


def _twice(ref: str, skill: str) -> None:
    """*"Whenever you make an X check, you can roll twice and use either result."*"""

    @_feature(ref)
    def row(c: Cast) -> None:
        c.roll_twice(skill, on=c.me)

    row.__name__ = ref
    row.__doc__ = f"The better of two rolls on {skill}."


_twice("x7_855f10", "perception")
_twice("x7_918f10", "intimidate")
_twice("x7_1004f5", "dungeoneering")
_twice("x7_1013f5", "intimidate")
_twice("x7_1016f5", "insight")
_twice("x7_1016f10", "perception")


def _again(c: Cast, *skills: str, against: Callable[[int], bool] | None = None,
           most: int = 20, pay: Callable[[], bool]) -> None:
    """Roll a failed check again and keep the second result. `pay` is how often."""

    def failed(ev: SkillCheck) -> None:
        if ev.actor != c.me or ev.skill not in skills or ev.success or ev.natural > most:
            return
        if against is not None and (ev.target is None or not against(ev.target)):
            return
        if c.may(f"roll the {ev.skill} check again", who=c.me) and pay():
            c.reroll_check(ev=ev)

    c.watch(SkillCheck, failed, until=When.ENCOUNTER, on=c.me)


@_feature("x7_887f10")
def x7_887f10(c: Cast) -> None:
    _again(c, "bluff", "diplomacy", "intimidate",
           pay=lambda: c.spend_per_day(c.ref, 1))


@_feature("x7_942f5")
def x7_942f5(c: Cast) -> None:
    for skill in ("bluff", "diplomacy"):
        c.bonus(f"skill:{skill}", 2, on=c.me, until=When.ENCOUNTER, kind="power")
    _again(c, "bluff", "diplomacy", most=5,
           against=lambda who: c.is_kind("natural", on=who) and c.is_kind("humanoid", on=who),
           pay=lambda: c.spend_charge(c.ref))


@_feature("x7_978f5")
def x7_978f5(c: Cast) -> None:
    _again(c, "bluff", against=lambda who: c.is_kind("elemental", on=who),
           pay=lambda: c.spend_charge(c.ref))


# -- one skill in place of another -------------------------------------------


def _instead(c: Cast, use: Sequence[str], of: Sequence[str], *, less: int = 0,
             when: Callable[[CheckDeclared], bool] | None = None) -> None:
    """Roll the best of `use` when a check of `of` is about to be rolled and it is
    the better number. `less` is a penalty that comes with the swap."""
    swapped = [False]

    def about_to(ev: CheckDeclared) -> None:
        if ev.actor != c.me:
            return
        swapped[0] = False
        if ev.skill not in of or (when is not None and not when(ev)):
            return

        def worth(skill: str) -> int:
            return modifier(c.world, c.me, skill, ev.target, purpose=ev.purpose)

        best = max(use, key=worth)
        if worth(best) - less > worth(ev.skill) and c.may(
                f"roll {best} in place of {ev.skill}", who=c.me):
            swapped[0] = c.substitute_check(best, ev=ev)

    def rolled(ev: SkillCheck) -> None:
        if ev.actor == c.me:
            swapped[0] = False

    c.watch(CheckDeclared, about_to, until=When.ENCOUNTER, on=c.me)
    if less:
        for skill in use:
            c.penalty(f"skill:{skill}", less, on=c.me, until=When.ENCOUNTER,
                      when=lambda ctx: swapped[0])
        c.watch(SkillCheck, rolled, until=When.ENCOUNTER, on=c.me)


@_feature("x7_920f5")
def x7_920f5(c: Cast) -> None:
    """The check it stands in for is the one that asks what a creature is. Sensing
    magic is for the story."""
    c.bonus("skill:nature", 2, on=c.me, until=When.ENCOUNTER, kind="power")
    _instead(c, ("nature",), ("arcana",),
             when=lambda ev: ev.target is not None and any(
                 c.is_kind(k, on=ev.target) for k in ("elemental", "fey", "shadow")))


@_feature("x7_941f5")
def x7_941f5(c: Cast) -> None:
    _instead(c, ("bluff",), ("diplomacy", "intimidate"), less=2)


@_feature("x7_1015f10")
def x7_1015f10(c: Cast) -> None:
    """Whom the check is made at has to be known, and not be natural. The ritual is
    for the story."""
    _instead(c, ("arcana", "religion"), ("diplomacy", "intimidate"),
             when=lambda ev: ev.target is not None and any(
                 c.is_kind(k, on=ev.target)
                 for k in ("aberrant", "elemental", "fey", "immortal", "shadow")))


@_feature("x7_1017f5")
def x7_1017f5(c: Cast) -> None:
    _instead(c, ("diplomacy",), ("bluff",))


@_feature("x7_1017f10")
def x7_1017f10(c: Cast) -> None:
    """Asking around a settlement is what a Streetwise check is."""
    _instead(c, ("diplomacy",), ("streetwise",))


@_feature("x7_1018f10")
def x7_1018f10(c: Cast) -> None:
    """A knowledge check does not say whether the hero was talking to somebody, so
    only the Diplomacy half is here."""
    _instead(c, ("bluff",), ("diplomacy",))


# -- what only a story can use -----------------------------------------------


def _story(ref: str, why: str) -> None:
    """Nothing on a board asks about it."""

    @_feature(ref, out_of_combat=True)
    def row(c: Cast) -> None:
        pass

    row.__name__ = ref
    row.__doc__ = why


_story("x7_854f10", "Languages, and reading a code.")
_story("x7_859f5", "Food and a bed.")
_story("x7_865f10", "How two sorts of townsfolk take the hero, which no check names.")
_story("x7_886f5", "A bonus on checks about three subjects, which no check names, and a ritual.")
_story("x7_915f10", "Talking to a beast.")
_story("x7_916f5", "A bed for eight, and servants.")
_story("x7_918f5", "A secret language.")
_story("x7_937f5", "A ritual, free once a day.")
_story("x7_949f5", "Finding and working a portal.")
_story("x7_983f5", "A safe house, and a ride.")


@_feature("x7_862f5", todo=("story.market_rate()",))
def x7_862f5(c: Cast) -> None:
    """Buy at nine tenths, sell for a tenth more. `story.market` has one price for
    everybody."""


# -- a bonus while something is true, level 5 --------------------------------


def _each(c: Cast, side: str, lay: Callable[[int], Any]) -> None:
    """Lay it on every ally or every enemy, and on one who joins the fight later when
    its first turn comes."""
    laid: set[int] = set()

    def reach(who: int) -> None:
        if who not in laid:
            laid.add(who)
            lay(who)

    def others() -> list[int]:
        return c.allies() if side == "ally" else c.enemies()

    def late(ev: TurnStart) -> None:
        if ev.actor in others():
            reach(ev.actor)

    for who in others():
        reach(who)
    c.watch(TurnStart, late, until=When.ENCOUNTER, on=c.me)


def _melee(ctx: dict[str, Any]) -> bool:
    return ctx.get("reach") == "melee"


def _has(ref: str, c: Cast, word: Keyword) -> bool:
    row = get(ref)
    return row is not None and word in c.keywords_of(row)


@_feature("x7_865f5")
def x7_865f5(c: Cast) -> None:
    _each(c, "ally", lambda ally: c.bonus(
        "attack", 1, on=ally, until=When.ENCOUNTER, kind="power",
        when=lambda ctx: query.flanked_by(c.world, ctx["target"], c.me)))


def _crowd(c: Cast, one_only: bool = False) -> None:
    """Combat advantage for the hero and for each ally beside the same enemy as the
    hero. `one_only` is for a page that says flanking, which melee attacks alone use."""

    def beside(who: int, foe: int) -> bool:
        return query.adjacent(c.world, who, foe)

    def crowded(who: int, ctx: dict[str, Any]) -> bool:
        foe = ctx["target"]
        if foe not in c.enemies() or not beside(who, foe) or not beside(c.me, foe):
            return False
        if one_only and ctx.get("power"):
            row = get(ctx["power"])
            if row is not None and row.reach.kind != "melee":
                return False
        return who != c.me or any(beside(ally, foe) for ally in c.allies())

    def lay(who: int) -> None:
        c.gains_advantage(lambda ctx: crowded(who, ctx), on=who, until=When.ENCOUNTER)

    lay(c.me)
    _each(c, "ally", lay)


@_feature("x7_871f5")
def x7_871f5(c: Cast) -> None:
    _crowd(c)


@_feature("x7_874f5")
def x7_874f5(c: Cast) -> None:
    c.bonus("surge_value", 4, on=c.me, until=When.ENCOUNTER, kind="untyped",
            when=lambda ctx: c.unlit(on=c.me))


@_feature("x7_926f5")
def x7_926f5(c: Cast) -> None:
    def felled(ev: Dropped) -> None:
        # `c.enemies()` has already left out the one that fell.
        if ev.source == c.me and query.team(c.world, ev.actor) is not query.team(
                c.world, c.me) and not c.is_minion(ev.actor):
            c.bonus("attack", 1, on=c.me, until=When.EONT, stacks=False, when=_melee)

    c.watch(Dropped, felled, until=When.ENCOUNTER, on=c.me)


@_feature("x7_936f5")
def x7_936f5(c: Cast) -> None:
    """A second hit in a round renews the bonus and does not double it."""

    def opened(ev: Hit) -> None:
        if ev.attacker != c.me or not c.had_advantage(ev):
            return
        foe = ev.target
        for what in ("attack", "damage"):
            c.bonus(what, c.cha_mod, on=c.me, until=When.SONT, stacks=False,
                    when=lambda ctx: bool(ctx.get("opportunity")) and ctx["target"] == foe)

    c.watch(Hit, opened, until=When.ENCOUNTER, on=c.me)


@_feature("x7_947f5")
def x7_947f5(c: Cast) -> None:
    """The two larger numbers are at levels 11 and 21."""
    amount = 6 if c.level >= 21 else 4 if c.level >= 11 else 2
    c.resist(amount, on=c.me, until=When.ENCOUNTER, when=lambda ctx: c.bloodied(on=c.me))


@_feature("x7_980f5")
def x7_980f5(c: Cast) -> None:
    c.initiative(2, on=c.me, kind="power")

    def ahead(ctx: dict[str, Any]) -> bool:
        if c.world.round > 1 or c.turn_of() != c.me:
            return False
        mine = c.world.need(c.me, Initiative).rolled
        row = get(ctx.get("power", ""))
        return (row is not None and row.reach.kind == "melee"
                and all(mine > c.world.need(foe, Initiative).rolled for foe in c.enemies()))

    c.reroll_ones(on=c.me, until=When.ENCOUNTER, when=ahead)


@_feature("x7_986f5")
def x7_986f5(c: Cast) -> None:
    """The printed -5 becomes -2, which is 3 back."""
    c.bonus("skill:dungeoneering", 4, on=c.me, until=When.ENCOUNTER, kind="power")
    c.waive(Condition.SQUEEZING, "halve_speed", on=c.me)
    c.bonus("attack", 3, on=c.me, until=When.ENCOUNTER, kind="untyped",
            when=lambda ctx: c.is_(Condition.SQUEEZING, on=c.me))


@_feature("x7_999f5")
def x7_999f5(c: Cast) -> None:
    def tended(ctx: dict[str, Any]) -> bool:
        return c.familiar_active() is not None or any(
            c.is_kind("spider", on=ally) for ally in c.within(10, side="ally"))

    c.resist(5 + c.level // 2, DamageType.POISON, on=c.me, until=When.ENCOUNTER)
    for defence in DEFENCES:
        c.bonus(defence, 1, on=c.me, until=When.ENCOUNTER, kind="untyped", when=tended)


@_feature("x7_1002f5")
def x7_1002f5(c: Cast) -> None:
    """The turn it lasts to the end of is the one that opened the attack."""

    def caught(ev: Hit) -> None:
        if ev.attacker == c.me and ev.opportunity and ev.target in c.enemies():
            c.slowed(on=ev.target, until=When.EOT)

    c.watch(Hit, caught, until=When.ENCOUNTER, on=c.me)


# -- with a second wind ------------------------------------------------------


def _with_second_wind(c: Cast, then: Callable[[], Any]) -> None:
    def rallied(ev: SecondWind) -> None:
        if ev.actor == c.me:
            then()

    c.watch(SecondWind, rallied, until=When.ENCOUNTER, on=c.me)


@_feature("x7_946f5")
def x7_946f5(c: Cast) -> None:
    c.bonus("skill:acrobatics", 2, on=c.me, until=When.ENCOUNTER, kind="power")
    _with_second_wind(c, lambda: c.bonus(
        "attack", 1, on=c.me, until=When.EONT, kind="power",
        when=lambda ctx: _has(ctx["power"], c, Keyword.FIRE)))


@_feature("x7_951f5")
def x7_951f5(c: Cast) -> None:
    for skill in ("insight", "heal"):
        c.bonus(f"skill:{skill}", 2, on=c.me, until=When.ENCOUNTER, kind="power")

    def bolster() -> None:
        ally = c.choose(c.within(5, side="ally"), "who gains temporary hit points")
        if ally is not None:
            c.temp_hp(max(c.mod(a) for a in Ability), on=ally)

    _with_second_wind(c, bolster)


@_feature("x7_985f5")
def x7_985f5(c: Cast) -> None:
    _with_second_wind(c, lambda: c.bonus(
        "attack", 2, on=c.me, until=When.EONT, kind="power"))


# -- a bonus while something is true, level 10 -------------------------------


@_feature("x7_853f10")
def x7_853f10(c: Cast) -> None:
    _each(c, "ally", lambda ally: c.bonus(
        "save", 1, on=ally, until=When.ENCOUNTER, kind="power",
        when=lambda ctx: c.adjacent(ally)))


@_feature("x7_924f10")
def x7_924f10(c: Cast) -> None:
    for skill in ("bluff", "streetwise"):
        c.bonus(f"skill:{skill}", 4, on=c.me, until=When.ENCOUNTER, kind="power")

    def heartened(ally: int) -> bool:
        return (not c.bloodied(on=c.me) and ally in c.within(2, side="ally")
                and (c.can_hear(ally) or not query.unseen_by(c.world, ally, c.me)))

    _each(c, "ally", lambda ally: c.bonus(
        "save", 1, on=ally, until=When.ENCOUNTER, kind="power",
        when=lambda ctx: heartened(ally)))


@_feature("x7_920f10")
def x7_920f10(c: Cast) -> None:
    """A throw to stay up is rolled before the fall, so it is against no effect yet."""
    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="power")
    c.bonus("save", 5, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: ctx.get("effect") is None and c.mount() is not None
            and Condition.PRONE in ctx.get("conditions", ()))


@_feature("x7_977f10")
def x7_977f10(c: Cast) -> None:
    def imposed(ctx: dict[str, Any]) -> bool:
        held = ctx.get("effect")
        return held is not None and held.source != c.me and c.is_quarry(on=held.source)

    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="untyped", when=imposed)


def _harder_to_hit(ref: str) -> None:
    """*"When you grant combat advantage, enemies do not gain the bonus to attack
    rolls against you."* They still have the advantage, for whatever else reads it."""

    @_feature(ref)
    def row(c: Cast) -> None:
        for defence in DEFENCES:
            c.bonus(defence, 2, on=c.me, until=When.ENCOUNTER, kind="untyped",
                    when=lambda ctx: bool(ctx.get("advantage"))
                    and ctx.get("attacker") in c.enemies())

    row.__name__ = ref
    row.__doc__ = "The +2 an enemy adds is taken back on the defence it is rolled at."


_harder_to_hit("x7_877f10")
_harder_to_hit("x7_1022f10")


@_feature("x7_886f10")
def x7_886f10(c: Cast) -> None:
    """The skill half is about three subjects, which no check names."""
    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: c.world.round <= 1 and c.turn_of() == c.me
            and _has(ctx["power"], c, Keyword.SHADOW))


def _alert(c: Cast, *, asleep: bool = False) -> None:
    """*"You cannot be surprised"*. `asleep` is for the page that does not add "while
    you are conscious"."""
    c.immune(Condition.SURPRISED, on=c.me, until=When.ENCOUNTER,
             when=None if asleep else
             lambda ctx: not c.is_(Condition.UNCONSCIOUS, on=c.me))


@_feature("x7_974f10")
def x7_974f10(c: Cast) -> None:
    _alert(c, asleep=True)


@_feature("x7_898f10")
def x7_898f10(c: Cast) -> None:
    _alert(c)
    for defence in DEFENCES:
        c.bonus(defence, 2, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: c.world.round <= 1)


@_feature("x7_1010f10")
def x7_1010f10(c: Cast) -> None:
    _alert(c)
    for defence in DEFENCES:
        c.bonus(defence, 2, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: bool(ctx.get("opportunity")))


@_feature("x7_1001f10")
def x7_1001f10(c: Cast) -> None:
    c.initiative(1, on=c.me, kind="power")
    for defence in DEFENCES:
        c.bonus(defence, 2, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: ctx.get("attacker") in c.allies())


@_feature("x7_1005f10")
def x7_1005f10(c: Cast) -> None:
    def charming(ref: str) -> bool:
        return _has(ref, c, Keyword.CHARM)

    def drow(who: int | None) -> bool:
        return who is not None and (c.is_kind("drow", on=who) or c.race_of(who) == "r16")

    def rolled(ev: AttackRolled) -> None:
        if ev.target == c.me and charming(ev.power):
            c.reroll_attack(keep="worst", ev=ev)

    c.watch(AttackRolled, rolled, until=When.ENCOUNTER, on=c.me)
    for defence in DEFENCES:
        c.bonus(defence, 2, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: charming(ctx.get("power", "")) and drow(ctx.get("attacker")))


@_feature("x7_923f10")
def x7_923f10(c: Cast) -> None:
    c.bonus("skill:intimidate", 2, on=c.me, until=When.ENCOUNTER, kind="power")
    _each(c, "enemy", lambda foe: c.penalty(
        "attack", 2, on=foe, until=When.ENCOUNTER,
        when=lambda ctx: c.world.round <= 1 and ctx["target"] == c.me))


@_feature("x7_998f10")
def x7_998f10(c: Cast) -> None:
    _each(c, "enemy", lambda foe: c.penalty(
        "attack", 2, on=foe, until=When.ENCOUNTER,
        when=lambda ctx: ctx["target"] == c.me and not c.bloodied(on=c.me)
        and (c.is_minion(foe) or c.bloodied(on=foe))))


@_feature("x7_927f10")
def x7_927f10(c: Cast) -> None:
    """Held until the power is done: another one may answer a miss in the middle."""
    using: set[str] = set()

    def used(ev: PowerUsed) -> None:
        if ev.actor != c.me:
            return
        row = get(ev.power)
        if row is not None and row.reach.kind.startswith(("close", "area")) and any(
                ally in ev.targets for ally in c.allies()):
            using.add(ev.power)

    def done(ev: PowerResolved) -> None:
        if ev.actor == c.me:
            using.discard(ev.power)

    c.watch(PowerUsed, used, until=When.ENCOUNTER, on=c.me)
    c.watch(PowerResolved, done, until=When.ENCOUNTER, on=c.me)
    c.bonus("attack", 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: ctx["power"] in using)


@_feature("x7_980f10", dropped=("c.counts_as_flanking()",))
def x7_980f10(c: Cast) -> None:
    """The advantage is here. A row that asks whether an enemy is flanked is still
    told no."""
    _crowd(c, one_only=True)


@_feature("x7_1012f10")
def x7_1012f10(c: Cast) -> None:
    def shoving(ctx: dict[str, Any]) -> bool:
        row = get(ctx["power"])
        return (row is not None and row.reach.kind == "melee" and row.is_attack
                and ctx["target"] in c.enemies())

    c.forces(1, on=c.me, until=When.ENCOUNTER, when=shoving)


@_feature("x7_944f10")
def x7_944f10(c: Cast) -> None:
    """Shorter is always better here, so nobody is asked."""
    c.resist_forced(1, on=c.me, until=When.ENCOUNTER,
                    when=lambda ctx: not query.moving_as(c.world, c.me, "fly"))


@_feature("x7_1013f10")
def x7_1013f10(c: Cast) -> None:
    c.initiative(max(0, c.cha_mod - c.dex_mod), on=c.me)


@_feature("x7_938f10")
def x7_938f10(c: Cast) -> None:
    if c.has_sense("low_light", on=c.me):
        c.darkvision(on=c.me)
    else:
        c.low_light(on=c.me)


@_feature("x7_986f10")
def x7_986f10(c: Cast) -> None:
    c.blindsight(2, on=c.me)


@_feature("x7_989f10")
def x7_989f10(c: Cast) -> None:
    c.waive(Condition.SQUEEZING, "attack", on=c.me)
    c.waive(Condition.PRONE, "attack", on=c.me)


# -- when something happens, level 10 ----------------------------------------


@_feature("x7_897f10")
def x7_897f10(c: Cast) -> None:
    def hurt(ev: Bloodied) -> None:
        if ev.actor == c.me and c.spend_charge(c.ref):
            c.temp_hp(2 + c.level // 2, on=c.me)

    c.watch(Bloodied, hurt, until=When.ENCOUNTER, on=c.me)


@_feature("x7_991f10")
def x7_991f10(c: Cast) -> None:
    """Only a surge that heals. A row may spend one for something else."""

    def mended(ev: SurgeSpent) -> None:
        if ev.actor == c.me and ev.healed > 0:
            c.temp_hp((5 if c.level >= 21 else 2) + c.con_mod, on=c.me)

    c.watch(SurgeSpent, mended, until=When.ENCOUNTER, on=c.me)


@_feature("x7_1004f10")
def x7_1004f10(c: Cast) -> None:
    def burned(ev: Hit) -> None:
        if ev.attacker == c.me and _has(ev.power, c, Keyword.ACID):
            c.grants_advantage(on=ev.target, until=When.EONT, to="team")

    c.resist(5 + c.level // 2, DamageType.ACID, on=c.me, until=When.ENCOUNTER)
    c.watch(Hit, burned, until=When.ENCOUNTER, on=c.me)


@_feature("x7_1006f10")
def x7_1006f10(c: Cast) -> None:
    """Being immune to poison is being dealt none, so nothing more is asked."""

    def sickened(ev: DamageApplied) -> None:
        kinds = ev.dtypes or (ev.dtype,)
        if ev.source == c.me and ev.target != c.me and ev.amount > 0 \
                and DamageType.POISON in kinds:
            c.penalty("attack", 2, on=ev.target, until=When.EOTNT, once=True)

    c.watch(DamageApplied, sickened, until=When.ENCOUNTER, on=c.me)


# -- what changes one of the theme's own powers ------------------------------


def _on_resolved(c: Cast, ref: str, then: Callable[[PowerResolved], Any]) -> None:
    """Each time the hero has used that power, once it is over."""

    def over(ev: PowerResolved) -> None:
        if ev.actor == c.me and ev.power == ref:
            then(ev)

    c.watch(PowerResolved, over, until=When.ENCOUNTER, on=c.me)


def _on_used(c: Cast, ref: str, then: Callable[[PowerUsed], Any]) -> None:
    def used(ev: PowerUsed) -> None:
        if ev.actor == c.me and ev.power == ref:
            then(ev)

    c.watch(PowerUsed, used, until=When.ENCOUNTER, on=c.me)


def _best(c: Cast) -> int:
    return max(c.mod(a) for a in Ability)


def _expended(c: Cast, ref: str) -> bool:
    return c.world.need(c.me, Powers).times(ref) > 0


def _once_more(ref: str, own: str) -> None:
    """*"You can use X twice per encounter."* Counted once for a hero, not once a
    fight."""

    @_feature(ref)
    def row(c: Cast) -> None:
        if c.once_per_board(c.me):
            c.more_uses(own, 1, on=c.me)

    row.__name__ = ref
    row.__doc__ = f"One more use of `{own}`."


_once_more("x7_859f10", "p14154")
_once_more("x7_979f10", "p16397")


@_feature("x7_949f10")
def x7_949f10(c: Cast) -> None:
    """Twice a day, and once a fight."""
    if c.once_per_board(c.me):
        c.more_uses("p16089", 1, on=c.me)
    _on_resolved(c, "p16089", lambda ev: c.forbid("p16089", on=c.me, until=When.ENCOUNTER))


@_feature("x7_869f10")
def x7_869f10(c: Cast) -> None:
    c.recast("p1449", action=ActionType.MINOR, on=c.me)


@_feature("x7_926f10")
def x7_926f10(c: Cast) -> None:
    def struck(ev: Hit) -> None:
        if ev.attacker == c.me and ev.critical:
            c.temp_hp(10, on=c.me)

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me)
    _on_used(c, "p15949", lambda ev: c.temp_hp(10, on=c.me))


@_feature("x7_942f10")
def x7_942f10(c: Cast) -> None:
    """The 5 is for the next use alone, and only on the one that bloodied the hero."""
    held: list[Any] = []

    def hurt(ev: Bloodied) -> None:
        if ev.actor != c.me or not c.spend_charge(c.ref):
            return
        c.restore_use("p16052", on=c.me)
        foe = ev.source
        if foe is not None:
            held.append(c.change_amount(
                "p16052", 5, on=c.me, until=When.ENCOUNTER,
                when=lambda ctx: ctx.get("target") == foe))

    def spent(ev: PowerResolved) -> None:
        while held:
            c.end_effect(held.pop(), on=c.me)

    c.watch(Bloodied, hurt, until=When.ENCOUNTER, on=c.me)
    _on_resolved(c, "p16052", spent)


@_feature("x7_946f10")
def x7_946f10(c: Cast) -> None:
    def quick(ev: PowerResolved) -> None:
        if c.may("shift up to 3 squares", who=c.me):
            c.shift(3, who=c.me)

    _on_resolved(c, "p16069", quick)


@_feature("x7_947f10")
def x7_947f10(c: Cast) -> None:
    _on_resolved(c, "p16081", lambda ev: c.bonus(
        "attack", 1, on=c.me, until=When.EONT, kind="power",
        when=lambda ctx: _melee(ctx) and _has(ctx["power"], c, Keyword.WEAPON)))


@_feature("x7_950f10")
def x7_950f10(c: Cast) -> None:
    """Which of the two powers the hero took says which two kinds of power."""
    known = c.world.need(c.me, Powers).known
    words = {Keyword.THUNDER,
             *([Keyword.COLD] if "p16093" in known else []),
             *([Keyword.FIRE] if "p16094" in known else [])}
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: any(_has(ctx.get("power", ""), c, w) for w in words))


def _rough(c: Cast, ev: PowerUsed, until: When, *, walked: bool = False) -> None:
    """Ground that is difficult for enemies. Ground has no side, so everybody else is
    let off this sort of it. `walked` lets off an enemy with earth walk too, which is a
    creature that ignores rubble."""
    c.zone(ev.area, label=c.ref, until=until, difficult=ev.power)
    freed = [c.me, *c.allies()]
    if walked:
        freed += [foe for foe in c.enemies()
                  if "rubble" in c.world.need(foe, Movement).ignores]
    for who in freed:
        c.ignores_difficult(ev.power, on=who, until=until)


@_feature("x7_944f5")
def x7_944f5(c: Cast) -> None:
    c.bonus("skill:endurance", 2, on=c.me, until=When.ENCOUNTER, kind="power")
    _on_used(c, "p16061", lambda ev: _rough(c, ev, When.ENCOUNTER, walked=True))


@_feature("x7_951f10")
def x7_951f10(c: Cast) -> None:
    _on_used(c, "p16109", lambda ev: _rough(c, ev, When.EONT))


@_feature("x7_955f5", dropped=('c.extend_every("fly")',))
def x7_955f5(c: Cast) -> None:
    """The push is here. Nothing makes a flight one square longer from outside the row
    that grants it."""

    def gust() -> None:
        for who in c.within(1, side="any"):
            if who != c.me and c.may(f"push {who}", who=c.me):
                c.push(1, on=who)

    _with_second_wind(c, gust)


@_feature("x7_955f10")
def x7_955f10(c: Cast) -> None:
    c.extend_move("p16113", max(0, _best(c) - 1), on=c.me, until=When.ENCOUNTER)


@_feature("x7_973f10")
def x7_973f10(c: Cast) -> None:
    """The stance asks at the start of each turn, so it asks for the second one too."""
    c.change_amount("p16366", 2, on=c.me, until=When.ENCOUNTER)


@_feature("x7_978f10")
def x7_978f10(c: Cast) -> None:
    def lasting(ev: PowerResolved) -> None:
        for held in c.world.effects.of(c.me):
            if held.label == "p16391" and held.source == c.me:
                held.when = When.SUSTAIN
                held.sustain_cost = ActionType.STANDARD
                held.sustained = c.world.round

    _on_resolved(c, "p16391", lasting)


@_feature("x7_988f10")
def x7_988f10(c: Cast) -> None:
    """The power rolls one die until level 11, so the dearer trade has no dice to pay
    with at any level this game reaches."""

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me or ev.power != "p16442" or not c.may(
                "forgo the die to knock it prone", on=ev.target, who=c.me):
            return
        c.change_dice("p16442", "0d6", on=c.me, until=When.EOT)
        c.prone(on=ev.target)

    c.watch(Hit, landed, until=When.ENCOUNTER, on=c.me, waits=False)


@_feature("x7_1002f10")
def x7_1002f10(c: Cast) -> None:
    def bite(ev: PowerResolved) -> None:
        foe = getattr(ev.trigger, "attacker", None)
        if foe is not None and c.may("make a melee basic attack", who=c.me):
            c.basic(on=foe)

    _on_resolved(c, "p16578", bite)


@_feature("x7_1021f5")
def x7_1021f5(c: Cast) -> None:
    def kept(ev: PowerResolved) -> None:
        if isinstance(ev.trigger, SkillCheck) and ev.trigger.skill == "history" \
                and c.spend_charge(c.ref):
            c.restore_use("p16691", on=c.me)

    _on_resolved(c, "p16691", kept)


@_feature("x7_1021f10")
def x7_1021f10(c: Cast) -> None:
    """A spent power is lent back when the point is spent, and is spent again once the
    action with a roll in it is over, used or not."""
    lent = [False]

    def bought(ev: ActionPointSpent) -> None:
        if ev.actor == c.me and _expended(c, "p16691"):
            lent[0] = c.restore_use("p16691", on=c.me)

    def back() -> None:
        if lent[0]:
            lent[0] = False
            if not _expended(c, "p16691"):
                c.expend_row("p16691", on=c.me)

    def acted(ev: PowerResolved) -> None:
        if ev.actor == c.me and ev.rolls:
            back()

    def turn_over(ev: TurnEnd) -> None:
        if ev.actor == c.me:
            back()

    c.watch(ActionPointSpent, bought, until=When.ENCOUNTER, on=c.me)
    c.watch(PowerResolved, acted, until=When.ENCOUNTER, on=c.me)
    c.watch(TurnEnd, turn_over, until=When.ENCOUNTER, on=c.me)


@_feature("x7_1022f5")
def x7_1022f5(c: Cast) -> None:
    """The power borrows a row to attack with, so the roll is that row's."""
    for skill in ("streetwise", "bluff"):
        c.bonus(f"skill:{skill}", 2, on=c.me, until=When.ENCOUNTER, kind="power")
    out: list[bool] = []

    def rolled(ev: Hit | Miss) -> None:
        if ev.attacker == c.me:
            out.append(isinstance(ev, Hit))

    def over(ev: PowerResolved) -> None:
        if out and not any(out):
            c.restore_use("p16695", on=c.me)

    _on_used(c, "p16695", lambda ev: out.clear())
    c.watch(Hit, rolled, until=When.ENCOUNTER, on=c.me)
    c.watch(Miss, rolled, until=When.ENCOUNTER, on=c.me)
    _on_resolved(c, "p16695", over)


# -- in a beast's shape ------------------------------------------------------


def _shaped(c: Cast, ref: str) -> bool:
    return query.in_the_shape_of(ref)(c.world, c.me)


_TALK = ("skill:bluff", "skill:diplomacy", "skill:intimidate")


@_feature("x7_992f5", narrative=_TALK)
def x7_992f5(c: Cast) -> None:
    """Bluff, Diplomacy and Intimidate are eased toward one sort of animal, which no
    type line names."""
    for defence in (AC, FORT):
        c.bonus(defence, 1, on=c.me, until=When.ENCOUNTER, kind="power",
                when=lambda ctx: _shaped(c, "p16525"))


@_feature("x7_993f5", narrative=_TALK)
def x7_993f5(c: Cast) -> None:
    """Bluff, Diplomacy and Intimidate as `x7_992f5` has them."""
    c.bonus(REF, 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: _shaped(c, "p16530"))


@_feature("x7_994f5", narrative=_TALK)
def x7_994f5(c: Cast) -> None:
    """Bluff, Diplomacy and Intimidate as `x7_992f5` has them."""
    c.bonus("speed", 2, on=c.me, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: _shaped(c, "p16535"))


def _half_shape(ref: str, own: str) -> None:
    """*"You can assume the form of a hybrid instead."* It bars nothing. What the
    hero holds stays in hand in either shape here."""

    @_feature(ref)
    def row(c: Cast) -> None:
        c.pre_empt(own, "beast", lambda using: None, on=c.me)

    row.__name__ = ref
    row.__doc__ = f"`{own}` with no power barred."


_half_shape("x7_992f10", "p16525")
_half_shape("x7_993f10", "p16530")
_half_shape("x7_994f10", "p16535")


# -- when something happens to the hero --------------------------------------


@_feature("x7_915f5")
def x7_915f5(c: Cast) -> None:
    def prowled(ctx: dict[str, Any]) -> bool:
        return any(
            held.owner == c.me and held.kind == "beast" and query.alive(c.world, pet)
            and query.adjacent(c.world, pet, ctx["target"])
            for pet, held in c.world.each(Companion)) and ctx["target"] in c.enemies()

    c.gains_advantage(prowled, on=c.me, until=When.ENCOUNTER)


@_feature("x7_849f10")
def x7_849f10(c: Cast) -> None:
    """Whoever made an item is not written on it, so any the hero throws counts. The
    recipe is for the story."""
    c.bonus("attack", 2, on=c.me, until=When.ENCOUNTER, kind="untyped",
            when=of_category(ALCHEMICAL))


@_feature("x7_857f10")
def x7_857f10(c: Cast) -> None:
    """The one to guard is picked when the fight starts, and the easiest to fell is
    offered first. Knowing where they are is for the story."""
    friends = sorted(c.allies(), key=lambda a: c.world.need(a, Health).max_hp)
    ward = c.choose(friends, "who you guard") if friends else None
    if ward is None:
        return
    riled: dict[int, Any] = {}

    def threatened(ev: AttackDeclared) -> None:
        foe = ev.attacker
        if ev.target == ward and foe in c.enemies() and foe not in riled:
            riled[foe] = c.bonus(
                "attack", 1, on=c.me, until=When.ENCOUNTER, kind="untyped",
                when=lambda ctx: ctx["target"] == foe)

    def calmed(ev: TurnStart) -> None:
        if ev.actor in riled:
            c.end_effect(riled.pop(ev.actor), on=c.me)

    c.watch(AttackDeclared, threatened, until=When.ENCOUNTER, on=c.me)
    c.watch(TurnStart, calmed, until=When.ENCOUNTER, on=c.me)


def _felled_by_enemy(world: World, me: int, ev: Dropped) -> bool:
    return ev.actor == me and ev.source is not None and ev.source in query.enemies(world, me)


@power("x7_885f10", level=0, cls="x7_885", usage=AT_WILL, action=ActionType.FREE,
       reach=PERSONAL, target=NO_TARGET, trigger="an enemy drops you below 1 hit point",
       on=Trigger(Dropped, _felled_by_enemy, "an enemy drops you below 1 hit point"))
def x7_885f10(c: Cast) -> None:
    foe = c.trigger.source
    if not c.basic(on=foe):
        c.basic(on=foe, ranged=True)


@_feature("x7_925f10")
def x7_925f10(c: Cast) -> None:
    def fell(ev: Dropped) -> None:
        if ev.actor != c.me or c.latched(c.ref, per_turn=True):
            return
        c.latch(c.ref, per_turn=True)
        for who in c.within(1, side="any"):
            if who != c.me:
                c.flat(2 + c.level, dtypes=(DamageType.FIRE, DamageType.NECROTIC), on=who)

    c.watch(Dropped, fell, until=When.ENCOUNTER, on=c.me)


@_feature("x7_943f10")
def x7_943f10(c: Cast) -> None:
    kinds = [DamageType.ACID, DamageType.COLD, DamageType.FIRE, DamageType.LIGHTNING,
             DamageType.THUNDER]

    def hurt(ev: Bloodied) -> None:
        if ev.actor != c.me or not c.spend_charge(c.ref):
            return
        c.resist(15 if c.level >= 21 else 10 if c.level >= 11 else 5,
                 c.choose(kinds, "which damage to resist") or DamageType.FIRE,
                 on=c.me, until=When.ENCOUNTER)
        c.provoked_by_allies(on=c.me, until=When.EONT)
        c.must_take_openings(on=c.me, until=When.EONT)

    c.watch(Bloodied, hurt, until=When.ENCOUNTER, on=c.me)


@_feature("x7_983f10")
def x7_983f10(c: Cast) -> None:
    def armoured(ctx: dict[str, Any]) -> bool:
        return any(held.by == "p16411" and held.mods for held in c.world.effects.of(c.me))

    c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="item", when=armoured)


@_feature("x7_999f10")
def x7_999f10(c: Cast) -> None:
    """Asked as the power is used, and the usual damage is offered first."""
    held: list[Any] = []

    def used(ev: PowerUsed) -> None:
        row = get(ev.power)
        if ev.actor != c.me or row is None or not row.is_attack \
                or not _has(ev.power, c, Keyword.DIVINE):
            return
        if c.choose(["usual", "poison"], "which damage this power deals") == "poison":
            held.append(c.deals(DamageType.POISON, through=Keyword.DIVINE, ref=ev.power,
                                on=c.me, until=When.EOT))

    def over(ev: PowerResolved) -> None:
        if ev.actor == c.me and _has(ev.power, c, Keyword.DIVINE):
            while held:
                c.end_effect(held.pop(), on=c.me)

    c.watch(PowerUsed, used, until=When.ENCOUNTER, on=c.me)
    c.watch(PowerResolved, over, until=When.ENCOUNTER, on=c.me)


@_feature("x7_1009f10")
def x7_1009f10(c: Cast) -> None:
    """The point itself has to be in hand. This lifts the limit of one a fight, and
    the day's allowance goes when the second is spent."""
    pool = c.world.get(c.me, ActionPoints)
    if pool is None or not c.per_day_left(c.ref, 1):
        return
    pool.limit = 2
    c.watch(ActionPointSpent, lambda ev: _second_point(c, ev), until=When.ENCOUNTER, on=c.me)


def _second_point(c: Cast, ev: ActionPointSpent) -> None:
    pool = c.world.need(c.me, ActionPoints)
    if ev.actor == c.me and not ev.free and pool.spent > 1 and pool.limit > 1:
        c.spend_per_day(c.ref, 1)
        pool.limit = 1


@_feature("x7_1014f10")
def x7_1014f10(c: Cast) -> None:
    """Read as the attack is made: the attack itself may give the hero away."""
    dim = [False]

    def veiled(foe: int) -> bool:
        return (query.unseen_by(c.world, foe, c.me)
                or query.concealment_of(c.world, c.me, {"attacker": foe, "target": c.me})
                is not Cover.NONE
                or query.light_concealment(c.world, foe, c.me) is not Cover.NONE)

    def about_to(ev: AttackDeclared) -> None:
        if ev.attacker == c.me:
            dim[0] = veiled(ev.target)

    def missed(ev: Miss) -> None:
        foe = ev.target
        if ev.attacker == c.me and dim[0] and foe in c.enemies() \
                and _has(ev.power, c, Keyword.ARCANE):
            c.bonus("attack", 2, on=c.me, until=When.EONT, kind="power", once=True,
                    when=lambda ctx: ctx["target"] == foe)

    c.watch(AttackDeclared, about_to, until=When.ENCOUNTER, on=c.me, window=Window.BEFORE)
    c.watch(Miss, missed, until=When.ENCOUNTER, on=c.me)


# -- one picked from a list, or a skill used in place of another -------------


_story("x7_849f5", "A recipe. What a hero carries is bought or found, never brewed.")
_story("x7_850f5", "Finding another animal, after a night's rest.")
_story("x7_1003f5", "Rituals, or two more in the book.")


@_feature("x7_851f5", dropped=("chargen.spellbook(add=)",))
def x7_851f5(c: Cast) -> None:
    """The bonus is here. The utility power is not: a hero's book holds only what
    their class deals, and no slot takes a power of another class."""
    c.bonus("skill:arcana", 2, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_852f5", todo=("chargen.gift(level=, slots=)",))
def x7_852f5(c: Cast) -> None:
    """An item of the player's choice, on top of the gear."""


@_feature("x7_860f5", todo=("chargen.gift(level=, slots=)",))
def x7_860f5(c: Cast) -> None:
    """The same gift as `x7_852f5`, off another list."""


@_feature("x7_864f5", todo=("c.terrain(desert, hills, marsh)",))
def x7_864f5(c: Cast) -> None:
    """Three of the five places it picks from are none a board can say it is."""


@_feature("x7_916f10", todo=("loader.associate_powers()",))
def x7_916f10(c: Cast) -> None:
    """It answers the teleport `x10_57` prints, and an associate's own powers are not
    rows."""


@_feature("x7_973f5", todo=("challenge.aid_of(helper)",))
def x7_973f5(c: Cast) -> None:
    """For a check alone. `MANOEUVRE_AID` would raise the help with an attack too, and
    a skill challenge gives every helper the same number."""


@_feature("x7_854f5", out_of_combat=True)
def x7_854f5(c: Cast) -> None:
    """The training is on the sheet, `themes.TRAINS`. A hero who knew all five has +2 to
    one of them in its place."""
    skill = c.chosen_option(c.ref)
    if skill:
        c.bonus(f"skill:{skill}", 2, on=c.me, until=When.ENCOUNTER, kind="untyped")


_story("x7_945f5", "One skill, which `themes.TRAINS` puts on the sheet.")


@_feature("x7_989f5")
def x7_989f5(c: Cast) -> None:
    """What `f165` gives, on one skill the hero is trained in."""
    known = c.world.get(c.me, Skills)
    skill = c.chosen_option(c.ref) or min(known.trained if known else (), default="")
    if skill:
        c.bonus(f"skill:{skill}", 3, on=c.me, until=When.ENCOUNTER, kind="feat")


@_feature("x7_936f10")
def x7_936f10(c: Cast) -> None:
    for skill in (c.chosen_option(c.ref) or "bluff", "streetwise"):
        c.bonus(f"skill:{skill}", 2, on=c.me, until=When.ENCOUNTER, kind="power")


@_feature("x7_935f10")
def x7_935f10(c: Cast) -> None:
    gear = c.world.get(c.me, Gear)
    main = gear.main if gear else None
    group = c.chosen_option(c.ref) or (main.group if main else "")

    def struck(ev: Hit) -> None:
        arm = c.struck_with(ev) if ev.attacker == c.me and ev.critical else None
        if arm is not None and arm.group == group and _has(ev.power, c, Keyword.WEAPON):
            c.flat(c.roll("1d6"), on=ev.target, hit=ev)     # rolled: printed for a critical

    c.watch(Hit, struck, until=When.ENCOUNTER, on=c.me)


@_feature("x7_867f5")
def x7_867f5(c: Cast) -> None:
    """*"You gain a second blessing to choose from at 5th level."* It is on the card of
    the item the theme gives. #2119."""
    c.grant_row(_blessings(c)[1], on=c.me)


@_feature("x7_867f10")
def x7_867f10(c: Cast) -> None:
    """*"And a third blessing at 10th level."*"""
    c.grant_row(_blessings(c)[2], on=c.me)


def _blessings(c: Cast) -> list[str]:
    """The three in the order this hero took them."""
    first = c.chosen_option("x7_867f0") or BLESSINGS[0]
    left = [b for b in BLESSINGS if b != first]
    second = c.chosen_option("x7_867f5")
    return [first, *sorted(left, key=lambda b: b != second)]


TRICKS = ("x7_876f0a", "x7_876f0b", "x7_876f0c")


@_feature("x7_876f10")
def x7_876f10(c: Cast) -> None:
    """A second of the three, and one of the two in a fight."""
    first = c.chosen_option("x7_876f0") or TRICKS[0]
    left = [t for t in TRICKS if t != first]
    said = c.chosen_option(c.ref)
    more = said if said in left else left[0]
    c.grant_row(more, on=c.me)
    for used, other in ((first, more), (more, first)):
        _on_used(c, used, lambda ev, other=other: c.forbid(
            other, on=c.me, until=When.ENCOUNTER))


@_feature("x7_917f5")
def x7_917f5(c: Cast) -> None:
    """One of two, each a card of its own below."""
    c.grant_row(c.chosen_option(c.ref) or "x7_917f5a", on=c.me)


def _card(ref: str, action: ActionType = ActionType.NONE, **header: Any) -> Any:
    """A card a feature hands over. No theme on it, so it is given by nothing else."""
    return power(ref, level=0, usage=AT_WILL, action=action, reach=header.pop("reach", PERSONAL),
                 target=header.pop("target", NO_TARGET), **header)


def _on_second_wind(c: Cast, then: Callable[[], Any]) -> None:
    c.watch(SecondWind, lambda ev: then() if ev.actor == c.me else None,
            until=When.ENCOUNTER, on=c.me)


@_card("x7_917f5a")
def x7_917f5a(c: Cast) -> None:
    foes = c.enemies
    _on_second_wind(c, lambda: [c.ignore_cover(on=c.me, until=When.EONT,
                                               when=lambda ctx: ctx["target"] in foes())])


@_card("x7_917f5b")
def x7_917f5b(c: Cast) -> None:
    def turned() -> None:
        c.cannot_be_flanked(on=c.me, until=When.EONT)
        c.gains_advantage(lambda ctx: query.flanked_by(c.world, c.me, ctx["target"]),
                          on=c.me, until=When.EONT)

    _on_second_wind(c, turned)


@_feature("x7_917f10")
def x7_917f10(c: Cast) -> None:
    c.grant_row(c.chosen_option(c.ref) or "x7_917f10a", on=c.me)


@_card("x7_917f10a")
def x7_917f10a(c: Cast) -> None:
    """`p15890` asks for this number and flies at it."""
    c.change_amount("p15890", 6, on=c.me, until=When.ENCOUNTER)


@_card("x7_917f10b")
def x7_917f10b(c: Cast) -> None:
    """A natural 20 already has its surge from the rules. This gives it to a lower roll
    that comes to 20."""
    def rallied(ev: SavingThrow) -> None:
        if ev.actor != c.me or ev.against != "death" or ev.natural + ev.bonus < 20:
            return
        foes = c.enemies()
        ill = [e for e in c.world.effects.of(c.me) if e.source in foes]
        if ill:
            c.end_effect(c.choose(ill, "which effect ends"), on=c.me)
        if ev.natural < 20 and (c.world.need(c.me, Health).surges < 1
                                or not c.may("spend a healing surge", who=c.me)):
            return
        if ev.natural < 20:
            c.surge(on=c.me)
        for down in [e for e in c.world.effects.of(c.me) if Condition.PRONE in e.conditions]:
            c.world.effects.end(down, f"{c.ref}: stands up")

    c.watch(SavingThrow, rallied, until=When.ENCOUNTER, on=c.me, window=Window.AFTER)


@_feature("x7_940f10")
def x7_940f10(c: Cast) -> None:
    for card in ("x7_940f10a", "x7_940f10b"):
        c.grant_row(card, on=c.me)


def _may_rally(world: World, me: int, friend: int) -> bool:
    health, known = world.get(friend, Health), world.get(friend, Powers)
    return (world.get(friend, Build) is not None and health is not None and health.surges > 0
            and known is not None and not known.times("second-wind"))


def _holds_on(world: World, me: int, friend: int) -> bool:
    return any(e.when is When.SAVE_ENDS for e in world.effects.of(friend))


def _aided(ref: str, dc: int, purpose: str, fits: Callable[[World, int, int], bool],
           then: Callable[[Cast, int], Any]) -> None:
    @_card(ref, ActionType.STANDARD, reach=Ranged(5), no_provoke=True, target=ONE_ALLY,
           requires=lambda world, me: any(
               fits(world, me, a) for a in query.allies(world, me)
               if a != me and query.distance_between(world, me, a) <= 5),
           requires_text="an ally within 5 squares it would help")
    def row(c: Cast) -> None:
        friend = c.target
        if friend is not None and fits(c.world, c.me, friend) and roll_check(
                c.world, c.me, "diplomacy", dc, target=friend, purpose=purpose).success:
            then(c, friend)

    row.__name__ = ref
    row.__doc__ = "First aid by another skill, and from further off."


_aided("x7_940f10a", FIRST_AID_WIND_DC, "second wind", _may_rally,
       lambda c, friend: c.second_wind(on=friend, cost=ActionType.NONE, defences=False))
_aided("x7_940f10b", FIRST_AID_SAVE_DC, "saving throw", _holds_on,
       lambda c, friend: c.save(on=friend))


def _unspent(world: World, me: int, key: str = FEINT_USE) -> bool:
    known = world.get(me, Powers)
    return known is None or not known.charges.get(key, 0)


def _watched(world: World, me: int) -> bool:
    """No diversion yet this fight, and somebody to draw away."""
    return _unspent(world, me, DIVERSION_USE) and any(
        query.alive(world, f) and Cast(world=world, me=f, ref=DIVERSION_USE).can_see(me)
        for f in query.enemies(world, me))


def _feint(ref: str) -> None:
    """The feint of `actions.perform`, for a minor action. One a fight between them."""
    @_card(ref, ActionType.MINOR, reach=Melee(1), target=ONE_CREATURE,
           requires=_unspent, requires_text="no feint yet this fight")
    def row(c: Cast) -> None:
        foe = c.target
        if foe is None or not c.spend_charge(FEINT_USE):
            return
        if roll_check(c.world, c.me, "bluff", c.passive("insight", of=foe),
                      target=foe, purpose=FEINT_PURPOSE).success:
            who = _bluff_beneficiary(c.world, c.me, c)
            c.gains_advantage(lambda ctx: ctx["target"] == foe, on=who, until=When.EONT)

    row.__name__ = ref


_feint("x7_941f10a")
_feint("x7_1000f10a")


@_card("x7_941f10b", ActionType.MINOR, requires=_watched,
       requires_text="an enemy who sees you, and no diversion yet this fight")
def x7_941f10b(c: Cast) -> None:
    """The diversion of `actions.perform`, for a minor action. One a fight between them."""
    seen = {foe: c.passive("insight", of=foe) for foe in c.enemies()
            if Cast(world=c.world, me=foe, ref=c.ref).can_see(c.me)}
    if not seen or not c.spend_charge(DIVERSION_USE):
        return
    told = roll_check(c.world, c.me, "bluff", min(seen.values()), purpose=DIVERSION_PURPOSE)
    fooled = [foe for foe, insight in seen.items() if told.total >= insight]
    if not fooled:
        return
    hider = Cast(world=c.world, me=_bluff_beneficiary(c.world, c.me, c), ref=c.ref)
    sharp = {foe: hider.passive("perception", of=foe) for foe in fooled}
    quiet = roll_check(c.world, hider.me, "stealth", min(sharp.values()),
                       purpose=DIVERSION_PURPOSE)
    for foe in fooled:
        if quiet.total >= sharp[foe]:
            hider.hide(from_=foe, until=When.EOT)


@_feature("x7_941f10")
def x7_941f10(c: Cast) -> None:
    for card in ("x7_941f10a", "x7_941f10b"):
        c.grant_row(card, on=c.me)


@_feature("x7_1000f10")
def x7_1000f10(c: Cast) -> None:
    """The creature `p16569` holds stands in the way of an arrow and across from a foe as
    a friend would, for as long as that lasts."""
    c.grant_row("x7_1000f10a", on=c.me)
    world, me = c.world, c.me

    def turned(ev: PowerResolved) -> None:
        for foe in ev.targets:
            c.cover(when=lambda ctx, foe=foe: shelters(foe, ctx), on=me, until=When.EOT)
            c.gains_advantage(lambda ctx, foe=foe: across(foe, ctx), on=me, until=When.EOT)

    def shelters(foe: int, ctx: dict[str, Any]) -> bool:
        shooter = ctx.get("attacker")
        if shooter is None or not ctx.get("ranged"):
            return False
        body = set(query.squares(world, foe))
        lines = [(a, b) for a in query.squares(world, shooter) for b in query.squares(world, me)]
        return (min(world.grid.cover(a, b, blockers=body) for a, b in lines)
                > min(world.grid.cover(a, b, blockers=set()) for a, b in lines))

    def across(foe: int, ctx: dict[str, Any]) -> bool:
        space = query.squares(world, ctx["target"])
        return foe != ctx["target"] and query.can_act(world, foe) and any(
            world.grid.flanks(a, b, space)
            for a in query.squares(world, me) for b in query.squares(world, foe))

    _on_resolved(c, "p16569", turned)
