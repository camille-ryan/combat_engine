"""What themes give at levels 5 and 10. Every page prints these as prose.

A row is named after its theme and the level: `x7_872f5` is what `x7_872` gives at
level 5. Nobody picks these, so each is a level 0 row like the first feature, and
`chargen.themes.comes_at` reads the level off the ref. Where the page gives a power
card instead, the card's own row is it (`CARDS_AT` there) and none is here. #2011.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    FORT,
    NO_TARGET,
    PERSONAL,
    REF,
    WILL,
    ActionType,
    Cast,
    Condition,
    DamageType,
    Health,
    Keyword,
    Powers,
    When,
    power,
)

DEFENCES = (AC, FORT, REF, WILL)


def _feature(ref: str) -> Any:
    """The header, which is the same on every row here that is always on.

    At-will: a party that fights again without a rest has its encounter rows spent,
    and one of these would then not be laid at all.
    """
    return power(ref, level=0, cls=ref.partition("f")[0], usage=AT_WILL,
                 action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)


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
