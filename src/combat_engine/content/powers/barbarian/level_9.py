"""Barbarian, level 9: daily attacks.

Eleven of the fourteen are rages, and they are all the one shape: swing,
half on a miss, and then -- once, on the first target -- `enter(c)` and a
watcher handed to `held_by`. The watcher is clocked on the encounter and
never on `When.STANCE`, because a second stance-clocked effect confuses
`Effects.stance_of` and that is what decides what the next rage replaces.
`rage.py` is where both halves live.

**"Until the rage ends, you can ... as a minor action"** is a row of its own
that `rage.lends` hands over, so it is on the menu all turn. `_each_turn` is
only for "as the first action of each of your turns".

**Durations.** "Until the end of your turn" laid on at the start of that
same turn is `When.EOT`, not `When.EONT` -- and "until the end of its turn"
laid on an enemy at the start of *its* turn is `When.EOT` too, because
`When.EOTNT` latches when it is applied during the holder's own turn and
would run a whole turn long.

**`c.resist` takes `on=c.me`.** It reads `_who(on) or self.me`, so with a
target on the board it falls to the *target* -- "you gain resist 5" written
bare hands the resistance to the creature being hit. `docs/AUTHORING.md`
lists it among the methods that default to the caster; they do not. In the
report.

Two rows are not rages. `p14427` is an Effect, so its push and its fall come
whether the blow landed or not. `p14426`'s entire printed Effect is a
defender aura and a named class feature, neither of which the engine models;
the attack is written and the clause is a note -- see the report.
"""

from __future__ import annotations

from collections.abc import Callable

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    FREE,
    MINOR,
    MOVE,
    ONE_CREATURE,
    REACTION,
    STANDARD,
    STR,
    ActionType,
    Attack,
    AttackDeclared,
    Cast,
    Condition,
    DamageApplied,
    DamageType,
    Effect,
    Hit,
    Keyword,
    Melee,
    Trigger,
    TurnStart,
    When,
    Window,
    both,
    by_charge,
    by_keyword,
    by_melee,
    power,
    targets_my_side,
)
from combat_engine.engine.grid import distance
from combat_engine.engine.query import distance_between, team
from combat_engine.engine.query import squares as squares_of

from .rage import enter, held_by, lends

PRIMAL_WEAPON = [Keyword.PRIMAL, Keyword.WEAPON]
MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]

_CHARGED_US = "an enemy charges you or an ally"


def _each_turn(
    c: Cast,
    cost: ActionType,
    what: str,
    fn: Callable[[], None],
    ready: Callable[[], bool] | None = None,
) -> Effect:
    """"As the first action of each of your turns, you can use a <cost>
    action to ..." -- asked at the top of the turn, and really spent."""
    me = c.me

    def offer(ev: TurnStart) -> None:
        if ev.ghost or ev.actor != me or c.world.encounter is None:
            return
        if ready is not None and not ready():
            return
        if not c.may(what, who=me):
            return
        if c.world.encounter.spend(me, cost):
            fn()

    return c.watch(TurnStart, offer, until=When.ENCOUNTER, on=me, label=f"{c.ref} {what}")


def _mine(c: Cast, who: int) -> bool:
    """On my side. `query.enemies` drops the dead, which is false exactly
    when a row wants to know who just went down."""
    return team(c.world, who) is team(c.world, c.me)


@power(
    "p10060",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p10060(c: Cast) -> None:
    """"Whenever you reduce any enemy to 0 hit points" is read off
    `DamageApplied`, which names both who dealt it and what the hit points
    came to. `Dropped` says neither."""
    if c.strike():
        c.damage(c.w(3), c.str_mod)
    else:
        c.half_damage(c.w(3), c.str_mod)
    if not c.first:
        return
    me = c.me
    stance = enter(c)

    def bank(ev: DamageApplied) -> None:
        if ev.source != me or ev.hp > 0 or _mine(c, ev.target):
            return
        c.bonus("damage", 5, on=me, until=When.ENCOUNTER, once=True)

    watcher = c.watch(
        DamageApplied, bank, until=When.ENCOUNTER, on=me, label=f"{c.ref} rage"
    )
    held_by(c, stance, watcher)


@power(
    "p10061",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p10061(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(3), c.str_mod)
        c.slowed(until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(3), c.str_mod)
    if not c.first:
        return
    stance = enter(c)
    held_by(c, stance, c.resist(5, on=c.me, until=When.ENCOUNTER))


@power(
    "p14426",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p14426(c: Cast) -> None:
    """"Your `p12660` expands to an aura 2, and you can shift 1 square as a free action
    before making a melee basic attack granted by your `p15848` power."

    The hold laid here is what those two rows read, so an aura turned on later is wide too.
    """
    if c.strike():
        c.damage(c.w(3), c.str_mod)
    else:
        c.half_damage(c.w(3), c.str_mod)
    if c.first:
        c.effect(c.ref, on=c.me, until=When.ENCOUNTER)
        c.resize_aura("p12660", to=2)


@power(
    "p14427",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=PRIMAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p14427(c: Cast) -> None:
    """The shove and the fall are an Effect, so they come on a miss too."""
    if c.strike():
        c.damage(c.w(4), c.str_mod)
    else:
        c.half_damage(c.w(4), c.str_mod)
    c.push(4)
    c.prone()


@power(
    "p4837",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p4837(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(3), c.str_mod)
        c.prone()
    else:
        c.half_damage(c.w(3), c.str_mod)
    if not c.first:
        return
    me = c.me
    stance = enter(c)

    def hurt_it(ev: Hit, down: bool) -> bool:
        """A foe I hit in melee, who was already on the ground or was not."""
        return (
            ev.attacker == me
            and not _mine(c, ev.target)
            and by_melee(c.world, me, ev)
            and c.is_(Condition.PRONE, on=ev.target) == down
        )

    def floor_it(ev: Hit) -> None:
        c.prone(on=ev.target)

    def stamp(ev: Hit) -> None:
        c.flat(c.con_mod, on=ev.target, from_attack=False)

    for down, fn in ((False, floor_it), (True, stamp)):
        held_by(c, stance, c.watch(
            Hit, fn, until=When.ENCOUNTER, on=me, label=f"{c.ref} rage",
            waits=lambda ev, down=down: hurt_it(ev, down)))


@power(
    "p4838",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p4838(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(3), c.str_mod)
    else:
        c.half_damage(c.w(3), c.str_mod)
    if not c.first:
        return
    stance = enter(c)
    held_by(c, stance, c.resist(c.con_mod, on=c.me, until=When.ENCOUNTER))


@power(
    "p4875",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
    trigger=_CHARGED_US,
    on=Trigger(AttackDeclared, both(by_charge, targets_my_side), _CHARGED_US),
    moves_first=("shift", 6),
)
def p4875(c: Cast) -> None:
    """The printed shift is six squares and does not say where; the charger
    is the only reason to spend it, so the destination is the nearest square
    in reach of it. "You can take further actions after a charge" is already
    true of the engine -- a charge spends a standard and ends nothing -- so
    that half is a note rather than a change.
    """
    victim = c.target
    if victim is None:
        return
    if c.first and not c.adjacent(victim):
        theirs = squares_of(c.world, victim)
        spots = [
            sq
            for sq in c.world.reachable_squares(c.me, 6)
            if min(distance(sq, t) for t in theirs) <= 1
        ]
        if spots:
            c.shift(6, to=min(spots))
        else:
            c.shift(6)
    if c.strike():
        c.damage(c.w(3), c.str_mod)
    else:
        c.half_damage(c.w(3), c.str_mod)
    if not c.first:
        return
    stance = enter(c)
    held_by(c, stance, c.shift_as(MOVE, 2, on=c.me, until=When.ENCOUNTER))
    c.note(f"{c.ref}: a charge on your own turn no longer ends it")


@power(
    "p4924",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.POISON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p4924(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod, dtype=DamageType.POISON)
        c.ongoing(5, DamageType.POISON)
    else:
        c.half_damage(c.w(2), c.str_mod, dtype=DamageType.POISON)
    if not c.first:
        return
    me = c.me
    stance = enter(c)

    def expose(ev: Hit) -> None:
        if ev.attacker != me or _mine(c, ev.target):
            return
        c.grants_advantage(on=ev.target, until=When.EONT, to="team")

    watcher = c.watch(Hit, expose, until=When.ENCOUNTER, on=me, label=f"{c.ref} rage")
    held_by(c, stance, watcher)


@power(
    "p4949",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.ACID, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p4949(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod, dtype=DamageType.ACID)
        c.ongoing(5, DamageType.ACID)
    else:
        c.half_damage(c.w(2), c.str_mod, dtype=DamageType.ACID)
    if not c.first:
        return
    me = c.me
    stance = enter(c)

    def sting(ev: TurnStart) -> None:
        if ev.ghost or ev.actor != me:
            return
        for foe in sorted(c.within(1, side="enemy")):
            c.blinded(on=foe, until=When.EOT)

    watcher = c.watch(
        TurnStart, sting, until=When.ENCOUNTER, on=me, label=f"{c.ref} rage"
    )
    held_by(c, stance, watcher)


@power(
    "p4950",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.COLD, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p4950(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod, dtype=DamageType.COLD)
        c.immobilized(until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), c.str_mod, dtype=DamageType.COLD)
        c.slowed(until=When.SAVE_ENDS)
    if not c.first:
        return
    me = c.me
    stance = enter(c)

    def chill(ev: TurnStart) -> None:
        if ev.ghost or ev.actor == me or _mine(c, ev.actor):
            return
        if c.adjacent(ev.actor):
            c.slowed(on=ev.actor, until=When.EOT)

    watcher = c.watch(
        TurnStart, chill, until=When.ENCOUNTER, on=me, label=f"{c.ref} rage"
    )
    held_by(c, stance, watcher)


@power(
    "p7392",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p7392(c: Cast) -> None:
    """The minor action is `p7392:damage`, lent while the rage runs."""
    if c.strike():
        c.damage(c.w(3), c.str_mod)
    else:
        c.half_damage(c.w(3), c.str_mod)
    if not c.first:
        return
    lends(c, enter(c), "p7392:damage")


@power(
    "p7392:damage",
    level=9,
    cls="",
    usage=AT_WILL,
    action=MINOR,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PRIMAL],
    once_per_round=True,
)
def p7392_damage(c: Cast) -> None:
    """"Once per round as a minor action you can take 5 damage to deal 5 + your
    Constitution modifier damage to an enemy adjacent to you.\""""
    # "The damage you take cannot be reduced or negated."
    c.flat(5, on=c.me, unpreventable=True, from_attack=False)
    c.flat(5 + c.con_mod, from_attack=False)


@power(
    "p9576",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p9576(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.vulnerable(5, until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), c.str_mod)
    if not c.first:
        return
    me = c.me
    stance = enter(c)
    is_primal = by_keyword(Keyword.PRIMAL)

    def spur(ev: Hit) -> None:
        if ev.attacker != me or _mine(c, ev.target) or not is_primal(c.world, me, ev):
            return
        friends = sorted(f for f in c.within(2, of=ev.target, side="ally") if f != me)
        friend = c.choose(friends, f"{c.ref}: who slips a square") if friends else None
        if friend is not None and c.may("slip a square", who=friend):
            c.shift(1, who=friend)

    watcher = c.watch(Hit, spur, until=When.ENCOUNTER, on=me, label=f"{c.ref} rage", waits=True)
    held_by(c, stance, watcher)


@power(
    "p9577",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.RAGE],
    attack=Attack(STR, vs=AC),
)
def p9577(c: Cast) -> None:
    """The bonus is gated on the mark rather than dated with it: "enemies
    marked by you" is asked when the attack is rolled, so a mark laid three
    turns later pays it too."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.weakened(until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), c.str_mod)
        c.weakened(until=When.EONT)
    if not c.first:
        return
    me = c.me
    stance = enter(c)

    def call_them_out() -> None:
        for foe in sorted(c.within(2, side="enemy")):
            c.mark(on=foe, until=When.EONT)

    offer = _each_turn(
        c, FREE, "call out every enemy within 2 squares", call_them_out,
        ready=lambda: bool(c.within(2, side="enemy")),
    )
    edge = c.bonus(
        "attack",
        2,
        on=me,
        until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("target") is not None and c.marked(on=ctx["target"]),
    )
    held_by(c, stance, offer, edge)


@power(
    "p9578",
    level=9,
    cls="barbarian",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_WEAPON, Keyword.FEAR],
    attack=Attack(STR, vs=AC),
)
def p9578(c: Cast) -> None:
    """"Cannot charge" is the charge's own attack refused as it is declared
    -- `AttackDeclared` is a `Decision` and carries the charge flag, and
    there is no other seam between the run-up and the swing."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.push(3)
    else:
        c.half_damage(c.w(2), c.str_mod)
        c.push(1)
    if not c.first:
        return
    me = c.me
    stance = enter(c)
    guarded = max(0, c.cha_mod)

    def wave_off(ev: AttackDeclared) -> None:
        if not getattr(ev, "charge", False) or _mine(c, ev.attacker):
            return
        friend = ev.target
        if friend == me or not _mine(c, friend):
            return
        if distance_between(c.world, me, friend) <= guarded:
            ev.cancel(f"{c.ref}: they cannot be charged")

    watcher = c.watch(
        AttackDeclared, wave_off, until=When.ENCOUNTER, window=Window.BEFORE, on=me,
        label=f"{c.ref} rage",
    )
    held_by(c, stance, watcher)
