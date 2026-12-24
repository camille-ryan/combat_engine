"""m9000001, the last boss of `pyramid`. Its helpers are m9000002, in
`level_10/minions_sa.py`. Read off the adventure's own page. #2001.

A blast or a burst that names no targets takes `EACH_ENEMY`, as every other
stat block here does.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    STANDARD,
    WILL,
    ActionType,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    Condition,
    Damage,
    DamageType,
    Health,
    Ident,
    Keyword,
    Melee,
    Position,
    Powers,
    Ranged,
    Target,
    When,
    Window,
    World,
    power,
)
from combat_engine.engine.events import (
    DamageApplied,
    Dropped,
    Hit,
    Miss,
    PowerResolved,
    TurnEnd,
    TurnStart,
)
from combat_engine.engine.grid import distance
from combat_engine.engine.monster_math import LIMITED
from combat_engine.engine.query import alive, can_act, line_of_effect

_HELPER = "m9000002"

#: Under this many hit points, with no helper left, it goes to the middle to channel.
_CHANNELS_UNDER = 40


def _a_helper_lives(world: World) -> bool:
    return any(
        (who := world.get(eid, Ident)) is not None
        and who.ref == _HELPER and alive(world, eid)
        for eid in world.having(Ident)
    )


def _hit_me_since_last_turn(c: Cast) -> set[int]:
    """Who has hit it since its last turn ended.

    From the end of that turn and not from its latest `TurnStart`: asked on its
    own turn, that one is this turn's, and nobody has hit it yet.
    """
    found: set[int] = set()
    for ev in reversed(c.world.bus.log):
        if isinstance(ev, TurnEnd) and ev.actor == c.me:
            break
        if isinstance(ev, Hit) and ev.target == c.me:
            found.add(ev.attacker)
    return found


def _middle_of_the_room(world: World) -> set[tuple[int, int]]:
    """The raised floor, or the middle of the room on a map that has none.

    No map here marks a raised floor yet, so on those it is the open squares
    within 1 of the centre of the open floor.
    """
    grid = world.grid
    floor = [
        (x, y)
        for x in range(grid.width)
        for y in range(grid.height)
        if (x, y) not in grid.blocking
    ]
    raised = {sq for sq in floor if grid.floor(sq) > 0}
    if raised or not floor:
        return raised
    cx = sum(x for x, _ in floor) / len(floor)
    cy = sum(y for _, y in floor) / len(floor)
    centre = min(floor, key=lambda sq: ((sq[0] - cx) ** 2 + (sq[1] - cy) ** 2, sq))
    return {sq for sq in floor if distance(sq, centre) <= 1}


@power(
    "m9000001a0",
    level=15,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=18),
    damage=Damage("1d4", 0),
)
def m9000001a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m9000001a1",
    level=15,
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_ENEMY,
    keywords=[Keyword.FIRE, Keyword.IMPLEMENT],
    attack=Attack(vs=REF, printed=18),
    damage=Damage("1d6", 11, dtype=DamageType.FIRE),
)
def m9000001a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m9000001a2",
    level=15,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_ENEMY,
    keywords=[Keyword.IMPLEMENT, Keyword.THUNDER],
    attack=Attack(vs=FORT, printed=18),
    damage=Damage("4d6", 11, dtype=DamageType.THUNDER, kind=LIMITED),
)
def m9000001a2(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(4)


@power(
    "m9000001a3",
    level=15,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_ENEMY,
    keywords=[Keyword.ARCANE, Keyword.COLD, Keyword.IMPLEMENT],
    attack=Attack(vs=REF, printed=20),
    damage=Damage("6d6", 11, dtype=DamageType.COLD, kind=LIMITED, half_on_miss=True),
)
def m9000001a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.condition(Condition.IMMOBILIZED, until=When.SAVE_ENDS)
    else:
        c.hit(half=True)
        c.condition(Condition.SLOWED, until=When.SAVE_ENDS)


def _something_to_dispel(world: World, eid: int) -> bool:
    return bool(Cast(world=world, me=eid, ref="m9000001a4").conjurations(within=10, side="enemy"))


@power(
    "m9000001a4",
    level=15,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    attack=Attack(vs=WILL, printed=18),
    requires=_something_to_dispel,
    requires_text="an enemy's zone or conjuration must be within 10 squares",
)
def m9000001a4(c: Cast) -> None:
    """The range is to the zone, so the roll goes at whoever made it, wherever
    they stand. Only an enemy's is offered: the page does not say whose, and
    nobody rolls to end their own side's."""
    pick = c.choose(c.conjurations(within=10, side="enemy"), "which zone or conjuration")
    if pick is None:
        return
    maker = c.made_by(pick)
    if maker is not None and c.strike(on=maker):
        c.dispel(pick)


@power(
    "m9000001a5",
    level=15,
    usage=AT_WILL,
    action=MINOR,
    reach=Ranged(10),
    target=Target(side="ally", ident=_HELPER, label="one m9000002"),
)
def m9000001a5(c: Cast) -> None:
    """Goes down as a teleport, because neither of them walks: nobody gets an
    opportunity attack at either one for leaving its square."""
    if c.target is not None:
        c.swap(c.target, kind="teleport")


@power(
    "m9000001a6",
    level=15,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m9000001a6(c: Cast) -> None:
    """Two watches, because the page says "by any means". One stops damage at 1
    hit point. The other answers a drop to 0 that is not damage at all, which
    the engine lets a creature do: it reads the hit points again afterwards."""
    me, world = c.me, c.world

    def hold(ev: DamageApplied) -> None:
        health = world.get(me, Health)
        if ev.target != me or health is None or health.hp >= 1:
            return
        if _a_helper_lives(world):
            ev.amount = max(0, ev.amount - (1 - health.hp))
            health.hp = ev.hp = 1

    def stand(ev: Dropped) -> None:
        health = world.get(me, Health)
        if ev.actor == me and health is not None and _a_helper_lives(world):
            health.hp = 1

    c.watch(DamageApplied, hold, until=When.ENCOUNTER, window=Window.BEFORE, on=me,
            label=f"{c.ref} hold")
    c.watch(Dropped, stand, until=When.ENCOUNTER, window=Window.BEFORE, on=me,
            label=f"{c.ref} stand")


@power(
    "m9000001a7",
    level=15,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m9000001a7(c: Cast) -> None:
    """Its own next attack, on the page. Who has hit it is asked as that attack
    rolls. The +3 is for the same attack, so if that one misses it is lost."""
    me, world = c.me, c.world

    def paid_back(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") in _hit_me_since_last_turn(c)

    aim = c.bonus("attack", 1, on=me, until=When.ENCOUNTER, once=True, when=paid_back)
    blow = c.bonus("damage", 3, on=me, until=When.ENCOUNTER, once=True, when=paid_back)

    def over(ev: Miss | PowerResolved) -> None:
        mine = ev.attacker if isinstance(ev, Miss) else ev.actor
        if mine == me and aim is not None and aim.ended and blow is not None and not blow.ended:
            world.effects.end(blow, "that attack is over")

    c.watch(Miss, over, until=When.ENCOUNTER, on=me, label=f"{c.ref} missed")
    c.watch(PowerResolved, over, until=When.ENCOUNTER, on=me, label=f"{c.ref} over")


@power(
    "m9000001a8",
    level=15,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m9000001a8(c: Cast) -> None:
    def at_a_bloodied_one(ctx: dict[str, Any]) -> bool:
        victim = ctx.get("target")
        return victim is not None and c.bloodied(on=victim)

    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, when=at_a_bloodied_one)


@power(
    "m9000001a9",
    level=15,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m9000001a9(c: Cast) -> None:
    """It is told where to go and what to do there, so this spends its actions
    for it: the move as its turn starts, and the minor once it is there. What
    is left of the turn is its own.
    """
    me, world = c.me, c.world
    standing: list[int] = []

    def begin(ev: TurnStart) -> None:
        health = world.get(me, Health)
        if ev.actor != me or ev.ghost or standing or health is None:
            return
        if health.hp >= _CHANNELS_UNDER or _a_helper_lives(world):
            return
        middle = _middle_of_the_room(world)
        if not middle or not can_act(world, me):
            return
        if c.here not in middle:
            free = [sq for sq in middle if world.grid.occupant(sq) is None] or list(middle)
            goal = min(free, key=lambda sq: (distance(c.here, sq), sq))
            if world.reachable_paths(me, c.speed_of(me)) and c.spend_action(MOVE, on=me):
                c.walk_toward(goal, on=me)
        if world.get(me, Position) is None or not alive(world, me) or c.here not in middle:
            return
        if not can_act(world, me) or not c.spend_action(MINOR, on=me):
            return
        standing.append(1)
        c.bonus("attack", 5, on=me, until=When.ENCOUNTER)
        known = world.get(me, Powers)
        for ref in sorted(known.spent) if known is not None else ():
            c.restore_use(ref)
        c.regeneration(20, on=me)

    def burn(ev: TurnEnd) -> None:
        if ev.actor != me or ev.ghost or not standing or not alive(world, me):
            return
        if c.save(on=me, bare=True, against=f"{c.ref} channel"):
            return
        # The blast first: once it is dead it has no square to measure from.
        for foe in c.within(10, side="enemy"):
            if line_of_effect(world, me, foe):
                c.damage("5d6", dtype=DamageType.RADIANT, on=foe)
                c.condition(Condition.BLINDED, until=When.SAVE_ENDS, on=foe)
        c.kill(on=me)

    c.watch(TurnStart, begin, until=When.ENCOUNTER, on=me, label=f"{c.ref} heads there")
    c.watch(TurnEnd, burn, until=When.ENCOUNTER, on=me, label=f"{c.ref} channel")
