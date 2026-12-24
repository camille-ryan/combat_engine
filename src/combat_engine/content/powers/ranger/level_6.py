"""Ranger, level 6: utility.

`p748` is the one that lands on the board. Adjacency is derived in exactly
one place -- `movement.step` diffs who the mover is next to and announces it
-- so "an enemy moves adjacent to you" is `AdjacencyGained` with the enemy
as the mover, declared with `on=` rather than quoted.

`p925` hands an ally a bonus to a skill it is not trained in, ahead of any
check being called for, and there is no training model to read -- so it is
inert by declaration. `p10624` and `p4397` reroll a check that has already
been made, which is a `SkillCheck` on the bus, and both answer one.

The later books add two zones and a handful of steps. A zone that bites is
`c.zone` plus a watch rather than `c.hazard`, wherever the printed line says
*ends its turn there*: `c.hazard` also bites on entry and at the start of a
turn, which is a different and more generous card.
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
    MOVE,
    NO_TARGET,
    ONE_ALLY,
    PERSONAL,
    REF,
    SELF,
    WILL,
    AreaBurst,
    Cast,
    CloseBurst,
    Event,
    Keyword,
    Ranged,
    Relation,
    Target,
    Trigger,
    TurnEnd,
    When,
    World,
    my_check,
    power,
)
from combat_engine.engine.events import AdjacencyGained, Dropped, SkillCheck
from combat_engine.engine.query import distance_between, enemies, team

MARTIAL = [Keyword.MARTIAL]

_ENEMY_CLOSES = "an enemy moves adjacent to you"
_QUARRY_DROPS = "you reduce your quarry to 0 hit points"
_STEALTH_DISLIKED = "you make a Stealth check and dislike the result"
_ENDURANCE_DISLIKED = "you roll an Endurance check and dislike the result"


def _my_quarry_dropped(world: World, me: int, ev: Event) -> bool:
    """The creature that just went down was the one this ranger had named.

    Relational, like the warlock's curse: a second ranger's quarry is not
    this one's, so the question is asked of the relation rather than of a
    label anybody could be carrying.
    """
    who = getattr(ev, "actor", None)
    return who is not None and world.relations.holds(Relation.QUARRY_OF, me, who)


def _two_enemies_close(world: World, eid: int) -> bool:
    """"You must be within 2 squares of at least two enemies.\""""
    near = [f for f in enemies(world, eid) if distance_between(world, eid, f) <= 2]
    return len(near) >= 2


def _enemy_moved_next_to_me(world: World, me: int, ev: Event) -> bool:
    """The *mover* is the enemy and the one it reached is me.

    Every step emits the pair both ways round, so reading `actor` alone
    would also answer the ranger walking up to somebody -- which is not what
    the line says.
    """
    mover = getattr(ev, "actor", None)
    if mover is None or getattr(ev, "other", None) != me:
        return False
    return team(world, mover) is not team(world, me)


@power(
    "p748",
    level=6,
    cls="ranger",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_ENEMY_CLOSES,
    on=Trigger(AdjacencyGained, when=_enemy_moved_next_to_me, text=_ENEMY_CLOSES),
)
def p748(c: Cast) -> None:
    c.shift(c.wis_mod)


@power(
    "p925",
    level=6,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=ONE_ALLY,
    keywords=MARTIAL,
    out_of_combat=True,
)
def p925(c: Cast) -> None:
    c.note(f"p925: +{c.wis_mod} to one skill the ranger has and the ally does not")


@power(
    "p10621",
    level=6,
    cls="ranger",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(5),
    target=Target("team", 2, label="You and one ally in the burst"),
    keywords=MARTIAL,
)
def p10621(c: Cast) -> None:
    """`"team"` is the side including the caster, which is what "you and one
    ally" means -- the `"ally"` pool has not held the caster since #364.

    **The Beast line is written now.** The old note said the companion "is
    not modelled", and `c.beast()` has answered it all along -- returning
    None for a character who keeps none, so the gate is honest rather than
    silently true. #1341.

    The line is "**if** your beast companion is a target", so it is asked
    of each target rather than applied to the shift as a whole: this row
    moves two creatures and only one of them can be the beast.

    **The allowance is not observable on the audit board, and that is the
    board rather than the clause.** `c.shift(n)` moves exactly one square
    for every `n` here -- measured at 1, 3 and 5, all landing on the same
    adjacent square -- because the headless decider takes the nearest
    option and `c.shift` returns a bool rather than a count. So a row whose
    only effect is a larger shift *allowance* cannot be told apart from the
    base row by reading positions, and this one is asserted by the
    arithmetic it passes, not by a verdict.
    """
    squares = 1
    if c.target is not None and c.target == c.beast():
        squares += c.wis_mod
    c.shift(squares, who=c.target)


@power(
    "p10623",
    level=6,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL, Keyword.STANCE],
)
def p10623(c: Cast) -> None:
    """The +1 only. The second sentence raises it to +2 on any turn in which
    no off-hand attack was made, and nothing announces an off-hand attack --
    the hand is an argument to `c.w`, not anything the bus carries -- so
    there is no moment at which the larger bonus could be worked out.

    Written as a gate on the grip rather than as a plain +1: the printed
    bonus only applies while two melee weapons are held, and a stance is
    kept across a change of hands.
    """
    me = c.me
    stance = c.stance(label=c.ref)
    held = c.bonus(
        AC,
        1,
        on=me,
        until=When.ENCOUNTER,
        when=lambda _ctx: c.wielding("two-weapon"), kind="power")
    if held is not None:
        stance.on_end.append(lambda: c.world.effects.end(held, "stance ended"))


@power(
    "p10624",
    level=6,
    cls="ranger",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_STEALTH_DISLIKED,
    on=Trigger(SkillCheck, my_check("stealth"), _STEALTH_DISLIKED),
)
def p10624(c: Cast) -> None:
    """"If the second result is lower than the first, you do not expend this."

    Which is why `c.reroll_check` hands back the **face of the second die**
    rather than a flag: `keep="best"` has already thrown the worse roll
    away by the time the settled event is read, so nothing on it can say
    which of the two won.

    The Prerequisite -- trained in Stealth -- is not asked. There is no
    training model; see `engine/skills.py`.
    """
    ev = c.trigger
    was = getattr(ev, "natural", 0)
    fresh = c.reroll_check(keep="best", bonus=c.wis_mod)
    if fresh and fresh < was:
        c.restore_use(c.ref)


@power(
    "p13607",
    level=6,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(5),
    target=Target("team", 1, label="You or one ally in the burst"),
    keywords=[Keyword.PRIMAL, Keyword.HEALING],
)
def p13607(c: Cast) -> None:
    # `c.may` asks the target, which is the creature whose surge it is.
    if c.may("spend a healing surge"):
        c.surge()


@power(
    "p13609",
    level=6,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=AreaBurst(1, 10),
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL, Keyword.ZONE],
)
def p13609(c: Cast) -> None:
    """A zone plus a watch, not `c.hazard`: the printed line bites only on an
    enemy *ending* its turn there, and `c.hazard` bites on entry and at the
    start of a turn as well.

    **"Move Action: You move the zone up to 5 squares" is written now.**
    The old note said "nothing moves a zone once it is placed", and that was
    already false: `"move_zone"` has been in
    `actions.GRANTABLE` and read by the action menu all along, and several
    monster rows grant it this way. #1342.
    """
    zone = c.zone(c.area(), until=When.ENCOUNTER, label=c.ref)
    c.grant_action("move_zone", MOVE, squares_=5, on=c.me,
                   until=When.ENCOUNTER)
    me = c.me

    def scour(ev: TurnEnd) -> None:
        if ev.ghost or ev.actor == me:
            return
        if ev.actor in c.enemies() and ev.actor in c.world.zones.occupants(zone):
            c.flat(c.wis_mod, on=ev.actor, from_attack=False)

    c.watch(TurnEnd, scour, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "p13626",
    level=6,
    cls="ranger",
    usage=DAILY,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PRIMAL, Keyword.TELEPORTATION],
)
def p13626(c: Cast) -> None:
    c.teleport(5)
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 5, on=c.me, until=When.EONT, kind="power")


@power(
    "p4397",
    level=6,
    cls="ranger",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_ENDURANCE_DISLIKED,
    on=Trigger(SkillCheck, my_check("endurance"), _ENDURANCE_DISLIKED),
)
def p4397(c: Cast) -> None:
    """"You decide whether to make the reroll before the result is announced"
    is the offer itself, so the second roll is the one that stands -- there
    is no keeping the better of the two."""
    c.reroll_check()


@power(
    "p4400",
    level=6,
    cls="ranger",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    requires=_two_enemies_close,
    requires_text="must be within 2 squares of at least two enemies",
)
def p4400(c: Cast) -> None:
    """"Adjacent to at any time during this shift" is counted at the two ends
    of it. The squares in between are not walked one at a time here -- the
    decider picks a destination and `c.shift` goes there -- so the union of
    who was in reach before and after is the whole of what can be counted.
    """
    touched = {f for f in c.enemies() if c.adjacent(f)}
    c.shift(1 + c.wis_mod)
    touched |= {f for f in c.enemies() if c.adjacent(f)}
    if not touched:
        return
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, len(touched), on=c.me, until=When.EONT, kind="power")


@power(
    "p9354",
    level=6,
    cls="ranger",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_QUARRY_DROPS,
    on=Trigger(Dropped, when=_my_quarry_dropped, text=_QUARRY_DROPS),
)
def p9354(c: Cast) -> None:
    """The new quarry is chosen from the enemies still standing within 5.

    `c.quarry` is what makes `c.is_quarry` true for the rows that ask, and
    the advantage is a separate hold, as the printed line has it.
    """
    pool = [f for f in c.within(5, side="enemy") if c.can_see(f)]
    chosen = c.choose(pool, f"{c.ref}: the next quarry") if pool else None
    if chosen is None:
        return
    c.quarry(on=chosen)
    c.grants_advantage(on=chosen, until=When.EONT)


@power(
    "p4396",
    level=6,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL, Keyword.STANCE],
)
def p4396(c: Cast) -> None:
    """`actions._moves` offers a run at speed + 2 + `c.bonus("run")`, so the
    printed speed + 4 is a +2 laid there. The combat advantage a run gives
    away is asked of `"run_exposed"` after the move and suppressed by a
    negative, which is exactly the second clause."""
    c.stance()
    c.bonus("run", 2, on=c.me, until=When.STANCE)
    c.penalty("run_exposed", 1, on=c.me, until=When.STANCE)
