"""Ardent, level 10: the utilities.

One printed row is absent: the one whose whole effect is knowing an enemy's
location and ignoring its cover and concealment for the rest of the encounter.
"""

from __future__ import annotations

from combat_engine.engine import (
    AC,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MINOR,
    ONE_ALLY,
    REACTION,
    REF,
    SELF,
    WILL,
    YOU_AND_EACH_ALLY,
    YOU_OR_ONE_ALLY,
    ActionType,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    DamageRolled,
    DamageType,
    Dropped,
    Hit,
    Keyword,
    Position,
    Ranged,
    SavingThrow,
    SkillCheck,
    Trigger,
    TurnStart,
    When,
    ally_within,
    both,
    by_melee,
    check_succeeded,
    either,
    get,
    power,
    spread,
    targets_me,
    targets_my_side,
)

PSIONIC = [Keyword.PSIONIC]
DEFENCES = (AC, FORT, REF, WILL)
_ALLY_SUCCEEDS = "an ally you can see succeeds on a skill check"


def _friends(c: Cast, radius: int, *, mine: bool = False) -> list[int]:
    return [a for a in c.within(radius, side="ally") if mine or a != c.me]


def _pick(c: Cast, pool: list[int], prompt: str) -> int | None:
    return c.choose(sorted(pool), prompt) if pool else None


def _saved(world: object, me: int, ev: object) -> bool:
    """You, and only on a success. `about_me` alone answers failures too."""
    return getattr(ev, "actor", None) == me and bool(getattr(ev, "saved", False))


def _in_sight(world: object, me: int, ev: object) -> bool:
    """"An ally **you can see**." `Cast.can_see` asks the same two questions,
    but a predicate is handed a world and an id and no `Cast` exists yet."""
    from combat_engine.engine.query import line_of_effect, unseen_by

    who = getattr(ev, "actor", None)
    return (
        who is not None
        and line_of_effect(world, me, who)
        and not unseen_by(world, me, who)
    )


@power(
    "p10291",
    level=10,
    cls="ardent",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(10),
    target=ONE_ALLY,
    keywords=[Keyword.PSIONIC, Keyword.HEALING],
)
def p10291(c: Cast) -> None:
    """**"The target can stand up as a free action" is written**, and the
    old wording made it read as though it were not.

    There is no `c.stand_up`, and there does not need to be: standing up
    *is* the prone hold ending, so the hold is ended directly. `"stand"` is
    in `actions.GRANTABLE` as a thing a row can offer for a cheaper
    action, which is a different sentence -- this card does the standing
    rather than offering it.

    Reworded once already because the old sentence used one of
    `blocked.py --prose`'s sixteen admission phrases, so a finished row was
    sitting in the queue of unfinished ones.

    **And reworded a second time, because the first attempt quoted the
    phrase in order to explain it** -- which trips the same detector just
    as a live admission would. The check matches a substring and cannot
    tell a row admitting a gap from a row explaining that it has none, so
    the phrase is now described rather than reproduced. The same correction
    `p13126b` needed, for the same reason. #1341.
    """
    who = c.target
    if who is None:
        return
    was_dying = c.is_(Condition.DYING, on=who)
    c.heal(c.surge_value(who), on=who)
    if was_dying:
        c.heal("2d10", plus=c.cha_mod, on=who)
    for eff in list(c.world.effects.of(who)):
        if Condition.PRONE in eff.conditions:
            c.world.effects.end(eff, "stands up")


@power(
    "p10292",
    level=10,
    cls="ardent",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=YOU_AND_EACH_ALLY,
    keywords=PSIONIC,
)
def p10292(c: Cast) -> None:
    """"Against fear effects" is read off the row that laid the effect being
    saved against: the label starts with its ref, and the keywords are data."""

    def fearful(ctx: dict) -> bool:
        label = str(getattr(ctx.get("effect"), "label", ""))
        p = get(label.split()[0]) if label else None
        return p is not None and Keyword.FEAR in p.keywords

    c.bonus("attack", 2, until=When.EONT, kind="power")
    c.bonus("save", 2, until=When.EONT, when=fearful, kind="power")


@power(
    "p11121",
    level=10,
    cls="ardent",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=CloseBurst(10),
    target=YOU_OR_ONE_ALLY,
    keywords=PSIONIC,
    trigger="an attack damages you or an ally",
    on=Trigger(
        DamageRolled,
        either(targets_me, targets_my_side),
        "an attack damages you or an ally",
    ),
)
def p11121(c: Cast) -> None:
    """`DamageRolled` is a decision, answered before the damage lands, which is
    the only window in which reducing it means anything."""
    ev = c.trigger
    if ev is None or not c.first:
        return
    c.spare_damage(c.level, ev=ev)


@power(
    "p11122",
    level=10,
    cls="ardent",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(3),
    target=SELF,
    keywords=[Keyword.PSIONIC, Keyword.ZONE],
)
def p11122(c: Cast) -> None:
    """Neither `c.resist` nor `c.bonus` takes a sustain cost, so the hold owns
    the sustain and re-lays them. `c.save` picks an effect by label fragment and
    labels are refs, so the extra save is against whatever is standing."""
    zone = c.zone(spread({c.here}, 3), until=When.SUSTAIN, sustain=MINOR)

    def shelter() -> None:
        for who in c.in_squares(c.zone_area(zone), side="ally"):
            c.resist(10, DamageType.PSYCHIC, on=who, until=When.EONT)
            c.bonus(WILL, 4, on=who, until=When.EONT, kind="power")
            for d in (AC, FORT, REF):
                c.bonus(d, 2, on=who, until=When.EONT, kind="power")

    shelter()
    hold = c.effect(c.ref, until=When.SUSTAIN, on=c.me, sustain=MINOR)
    c.on_sustain(hold, shelter)

    def tick(ev: TurnStart) -> None:
        if ev.actor != c.me and ev.actor in c.in_squares(c.zone_area(zone), side="ally"):
            c.save(on=ev.actor)

    c.watch(TurnStart, tick, until=When.ENCOUNTER)


@power(
    "p12964",
    level=10,
    cls="ardent",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(3),
    target=YOU_AND_EACH_ALLY,
    keywords=PSIONIC,
    trigger="you succeed on a saving throw",
    on=Trigger(SavingThrow, _saved, "you succeed on a saving throw"),
)
def p12964(c: Cast) -> None:
    for d in DEFENCES:
        c.bonus(d, 2, until=When.EONT, kind="power")


@power(
    "p12965",
    level=10,
    cls="ardent",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(10),
    target=YOU_AND_EACH_ALLY,
    keywords=PSIONIC,
    trigger=_ALLY_SUCCEEDS,
    on=Trigger(
        SkillCheck, both(ally_within(10), check_succeeded, _in_sight), _ALLY_SUCCEEDS
    ),
)
def p12965(c: Cast) -> None:
    """The triggering ally is excluded by the card's own Target line --
    "each ally in the burst **other than the triggering ally**" -- so
    leaving them out is the printed line rather than a dropped clause.

    **"His or her next skill check" is `once=True`, and the note saying it
    could not be was stale.** It read "`c.bonus(once=True)` is watched off
    an attack roll, a damage roll or a blow landing, and a check is none of
    the three". `c.bonus`'s own refusal message lists what `once=` knows,
    and the **check family** is in it -- `'skill'`, `'skill:<name>'` and
    `'ability_check'`. So the hand-rolled `SkillCheck` watch that spent it
    is gone and the engine spends it at the moment it is read.

    Worth the note because the hand-rolled version *worked*; what it cost
    was a second subscription and a comment explaining an ordering the
    engine already handles. #1341.
    """
    lucky = getattr(c.trigger, "actor", None)
    who = c.target
    if who is None or who == lucky:
        return
    c.bonus("skill", 2, kind="power", on=who, until=When.EONT, once=True)


@power(
    "p12966",
    level=10,
    cls="ardent",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=ONE_ALLY,
    keywords=PSIONIC,
    trigger="an ally within 5 squares of you hits with a melee attack",
    on=Trigger(
        Hit,
        both(ally_within(5), by_melee),
        "an ally within 5 squares hits with a melee attack",
    ),
)
def p12966(c: Cast) -> None:
    """On a `Hit`, `ally_within` reads the attacker -- which is the ally the
    printed line names."""
    who = getattr(c.trigger, "attacker", None)
    if who is not None and c.first:
        c.temp_hp(5 + c.cha_mod, on=who)


@power(
    "p12967",
    level=10,
    cls="ardent",
    usage=ENCOUNTER,
    action=REACTION,
    reach=Ranged(5),
    target=ONE_ALLY,
    keywords=[Keyword.PSIONIC, Keyword.TELEPORTATION],
    trigger="an ally within 5 squares becomes bloodied or drops to 0 hit points",
    on=[
        Trigger(Bloodied, ally_within(5), "an ally within 5 squares is bloodied"),
        Trigger(Dropped, ally_within(5), "an ally within 5 squares drops"),
    ],
)
def p12967(c: Cast) -> None:
    """Both printed halves of the trigger are declared: half of it would look
    finished. The destination is named outright, so the teleport is given a
    range wide enough to reach it."""
    hurt = getattr(c.trigger, "actor", None)
    pool = [a for a in _friends(c, 5) if a != hurt]
    who = _pick(c, pool, "who is pulled across")
    pos = c.world.get(hurt, Position) if hurt is not None else None
    if who is None or pos is None:
        return
    free = [
        sq
        for sq in sorted(spread({pos.square}, 1))
        if sq != pos.square and not c.in_squares([sq])
    ]
    free = c.seen(free)
    if free:
        c.teleport(40, who=who, to=free[0])
