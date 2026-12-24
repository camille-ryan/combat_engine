"""What themes give at levels 5 and 10. Every page prints these as prose.

A row is named after its theme and the level: `x7_872f5` is what `x7_872` gives at
level 5. Nobody picks these, so each is a level 0 row like the first feature, and
`chargen.themes.comes_at` reads the level off the ref. Where the page gives a power
card instead, the card's own row is it (`CARDS_AT` there) and none is here. #2011.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    FORT,
    NO_TARGET,
    PERSONAL,
    REF,
    WILL,
    Ability,
    ActionType,
    AttackRolled,
    Bloodied,
    Cast,
    CheckDeclared,
    Condition,
    DamageApplied,
    DamageType,
    Dropped,
    Health,
    Hit,
    Initiative,
    Keyword,
    PowerResolved,
    Powers,
    PowerUsed,
    SkillCheck,
    SurgeSpent,
    TurnStart,
    When,
    get,
    power,
    query,
)
from combat_engine.engine.actions import SPOT_PURPOSE
from combat_engine.engine.events import SecondWind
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
    c.initiative(4, on=c.me)


@_feature("x7_985f10")
def x7_985f10(c: Cast) -> None:
    c.initiative(2, on=c.me)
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
    c.initiative(2, on=c.me)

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
    c.initiative(1, on=c.me)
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
    """A race's own sight is on its page and not on the board, so it is asked there."""
    from combat_engine.chargen import RACES

    line = RACES.get(c.race_of(c.me))
    born = line is not None and line.vision.lower().startswith("low")
    if born or c.has_sense("low_light", on=c.me):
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
