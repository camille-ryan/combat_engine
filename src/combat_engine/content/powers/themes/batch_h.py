"""Fourteen themes, level 0 to 10.

Three things recur across the batch and are worth reading once.

**"Primary ability vs. Will."** A theme does not know which class took it,
so five of the `x7_664` rows print an attack line that names no ability.
`Attack` takes one named ability or a printed number and refuses to be
built with neither, so each of those rows names one and carries
`c.ability_for(ref)` -- the symbol nineteen warlock and ranger rows
already wait on for the same reason. "Highest ability modifier" is a
different sentence and is not a gap: `_best` computes it and the roll
carries the difference as `plus=`, which is the house answer.

**"The next ally who hits and damages the target."** Eight `x7_664` rows
end on it. `_next_ally` is the one watcher, on `DamageApplied` rather
than `Hit` because the printed line wants both and damage is the later of
the two.

**Zones that only hold some of who is in them.** `Cast._while_inside` is
private and holds one effect chosen by a side word; three rows here hand
out several at once and pick by what the creature *is* -- its origin, or
whether it is an enemy. `_while_in` is that, and it ends what it gave
when the creature leaves.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_CREATURE,
    EACH_ENEMY,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MELEE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    STR,
    WILL,
    YOU_AND_EACH_ALLY,
    ActionType,
    AreaBurst,
    Attack,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    DamageApplied,
    DamageType,
    Dropped,
    Hit,
    InitiativeRolled,
    Keyword,
    Melee,
    Miss,
    MoveStart,
    Pick,
    Position,
    Powers,
    PowerUsed,
    Ranged,
    SavingThrow,
    Size,
    SkillCheck,
    Square,
    Stats,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    Usage,
    When,
    Window,
    ZoneEntered,
    ZoneExited,
    about_me,
    ally_within,
    both,
    by_me,
    by_melee,
    check_succeeded,
    distance,
    enemy_target_within,
    enemy_within,
    get,
    my_check,
    power,
    query,
    spread,
    targets_me,
)
from combat_engine.engine.movement import walk
from combat_engine.engine.skills import SKILLS

# -- the themes, by alias ref ------------------------------------------------

X7_664 = "x7_664"
X7_917 = "x7_917"
X7_866 = "x7_866"
X7_854 = "x7_854"
X7_863 = "x7_863"
X7_886 = "x7_886"
X7_926 = "x7_926"
X7_944 = "x7_944"
X7_973 = "x7_973"
X7_985 = "x7_985"
X7_993 = "x7_993"
X7_1006 = "x7_1006"
X7_1021 = "x7_1021"
X7_939 = "x7_939"

ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.NECROTIC,
    DamageType.RADIANT,
    DamageType.THUNDER,
)
ORIGINS = ("aberrant", "fey", "elemental", "immortal", "natural", "shadow")
DEFENCES = (AC, FORT, REF, WILL)

#: "Each ally in the burst", which leaves the caster out. `EACH_ALLY` is
#: `side="ally"`, and a `Target`'s "ally" pool puts the actor back in -- the
#: word does not mean here what it means on `c.within`.
EACH_ALLY = Target(side="ally", count=99, everyone=True)


# -- the vocabulary this file needs ------------------------------------------


def _best(c: Cast) -> int:
    """"Your highest ability modifier". The header names one ability, so the
    roll carries the difference as `plus=` and the damage line reads this."""
    return max(c.str_mod, c.con_mod, c.dex_mod, c.int_mod, c.wis_mod, c.cha_mod)


def _mod_of(c: Cast, ref: str) -> int:
    """"The ability modifier used in the triggering attack", read off the row
    that rolled it. A monster's line names no ability and answers 0."""
    row = get(ref) if ref else None
    ability = getattr(getattr(row, "attack", None), "ability", None)
    if ability is None:
        return 0
    stats = c.world.get(c.me, Stats)
    return stats.mod(ability) if stats is not None else 0


def _next_ally(
    c: Cast,
    hits: Callable[[int], bool],
    reward: Callable[[int], None],
    *,
    until: When = When.EONT,
) -> None:
    """"The next ally who hits and damages the target gains ..."

    Watched on `DamageApplied`: the printed line asks for both halves and
    the damage is the later of the two, so one watcher says it. It spends
    itself on the first ally it credits, which is what "the next" means.
    """
    spent = [False]

    def landed(ev: DamageApplied) -> None:
        if spent[0] or ev.amount <= 0 or ev.source == c.me:
            return
        if ev.source not in c.allies() or not hits(ev.target):
            return
        spent[0] = True
        reward(ev.source)

    c.watch(DamageApplied, landed, until=until)


def _while_in(
    c: Cast, zone: int, give: Callable[[int], list[Any]]
) -> None:
    """Hold things on whoever stands in a zone and take them back on the way
    out. `Cast._while_inside` is private, holds a single effect and picks by
    a side word; these rows hand out several and pick by what the creature
    is."""
    held: dict[int, list[Any]] = {}

    def arrive(who: int) -> None:
        if who in held:
            return
        got = [eff for eff in give(who) if eff is not None]
        if got:
            held[who] = got

    def leave(who: int) -> None:
        for eff in held.pop(who, []):
            c.world.effects.end(eff, "left the zone")

    def entered(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            arrive(ev.actor)

    def exited(ev: ZoneExited) -> None:
        if ev.zone == zone:
            leave(ev.actor)

    c.watch(ZoneEntered, entered, until=When.ENCOUNTER)
    c.watch(ZoneExited, exited, until=When.ENCOUNTER)
    for who in c.world.zones.occupants(zone):
        arrive(who)


def _zone_effect(c: Cast, zone: int) -> Any:
    """The effect a zone's duration lives on, which is what `c.on_sustain`
    needs and what `c.aura` -- which hands back an id -- does not give."""
    standing = dict(c.world.zones.all()).get(zone)
    return getattr(standing, "effect", None)


def _free_beside(c: Cast, who: int) -> Square | None:
    """An unoccupied square next to a creature, for a move that names its
    destination rather than leaving it to the decider."""
    pos = c.world.get(who, Position)
    if pos is None:
        return None
    for sq in sorted(spread({pos.square}, 1)):
        if c.world.grid.passable(sq) and sq != pos.square and not c.in_squares([sq]):
            return sq
    return None


def _beside_enemy(c: Cast, sq: Square) -> bool:
    return any(
        (pos := c.world.get(foe, Position)) is not None
        and distance(sq, pos.square) == 1
        for foe in c.enemies()
    )


def _step_beside_enemy(c: Cast, squares_: int) -> bool:
    """"Shift up to N squares to a square adjacent to an enemy." The
    destination is constrained, so the reachable set is filtered before the
    decider ever sees it."""
    good = [sq for sq in c.world.reachable_squares(c.me, squares_) if _beside_enemy(c, sq)]
    if not good:
        return False
    dest = c.world.decide(c.me, "shift", sorted(good), f"{c.ref}: shift {squares_}")
    return c.shift(squares_, to=dest)


def _walk_beside_enemy(c: Cast, who: int) -> bool:
    """"Move your speed, as long as the movement ends adjacent to an enemy."
    Same filter, one step lower: a walk keeps its path, so the paths are
    filtered by where they end."""
    paths = c.world.reachable_paths(who, c.speed_of(who))
    good = {sq: path for sq, path in paths.items() if _beside_enemy(c, sq)}
    if not good:
        return False
    dest = c.world.decide(who, "move", sorted(good), f"{c.ref}: move")
    walk(c.world, who, good[dest])
    return True


def _auto_save(c: Cast, who: int) -> None:
    """"Automatically succeeds on any one saving throw."

    `SavingThrow` is announced before it is acted on and `saved` is read
    back afterwards -- the door `c.reroll_save` goes through -- so setting
    it in the before window is the printed line. A bonus large enough to be
    certain would be a different rule wearing its clothes.
    """
    spent = [False]

    def pass_it(ev: SavingThrow) -> None:
        if spent[0] or ev.actor != who:
            return
        spent[0] = True
        ev.saved = True

    c.watch(SavingThrow, pass_it, until=When.EOTNT, window=Window.BEFORE, on=who)


def _on_the_ground(world: Any, eid: int) -> bool:
    """"Requirement: You must be on the ground."" """
    return not query.moving_as(world, eid, "fly")


def _adjacent_attacker(world: Any, me: int, ev: Any) -> bool:
    """"An adjacent creature makes an attack roll against you" -- any
    creature, so `enemy_within` is the wrong side of the question."""
    who = getattr(ev, "attacker", None)
    return who is not None and who != me and query.distance_between(world, me, who) <= 1


def _with_advantage(world: Any, me: int, ev: Any) -> bool:
    """"An enemy attacks you while it has combat advantage against you."

    Asked of the board at the interrupt window rather than off the event:
    `AttackDeclared` carries no `advantage` -- only `AttackRolled` does --
    and by the time it did the grant might already be spent."""
    who = getattr(ev, "attacker", None)
    return who is not None and query.has_combat_advantage(world, who, me)


def _self_moving(world: Any, me: int, ev: Any) -> bool:
    """A move the creature made, not one done to it."""
    return getattr(ev, "kind_", "") in ("walk", "shift", "run", "teleport")


def _at_will_and_bloodied(world: Any, me: int, ev: Any) -> bool:
    row = get(getattr(ev, "power", "") or "")
    if row is None or row.usage is not Usage.AT_WILL or row.attack is None:
        return False
    return query.is_(world, me, Condition.DYING) is False and _bloodied(world, me)


def _bloodied(world: Any, eid: int) -> bool:
    from combat_engine.engine import Health

    health = world.get(eid, Health)
    return health is not None and health.hp * 2 <= health.max_hp


def _bloodied_me(world: Any, me: int, ev: Any) -> bool:
    return _bloodied(world, me)


def _save_failed(world: Any, me: int, ev: Any) -> bool:
    return not getattr(ev, "saved", False)


def _used(ref: str) -> Callable[[Any, int, Any], bool]:
    def when(world: Any, me: int, ev: Any) -> bool:
        return getattr(ev, "actor", None) == me and getattr(ev, "power", "") == ref

    return when


def _is_mba(ctx: dict[str, Any]) -> bool:
    """"A melee basic attack", as a modifier gate."""
    return ctx.get("power") == MELEE


def _weapon_ctx(ctx: dict[str, Any]) -> bool:
    row = get(ctx.get("power") or "")
    return row is not None and Keyword.WEAPON in row.keywords


# ===========================================================================
# x7_664 -- a leader that hands the next ally the payout
# ===========================================================================


@power(
    "p12315", level=0, cls=X7_664, usage=ENCOUNTER, action=STANDARD,
    reach=CloseBurst(5), target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12315(c: Cast) -> None:
    """The Effect line is unconditional -- it is not hung on the hit -- so
    the watcher is laid whether or not the attack landed."""
    foe = c.target
    if c.strike():
        c.damage("1d10", c.int_mod, dtype=DamageType.PSYCHIC)
        c.slowed(until=When.EONT)
    if foe is None:
        return
    _next_ally(
        c,
        lambda who: who == foe,
        lambda ally: c.bonus(
            "attack", 3, on=ally, until=When.EOTNT, kind="power"
        ),
    )


@power(
    "p12316", level=2, cls=X7_664, usage=ENCOUNTER, action=STANDARD,
    reach=CloseBurst(5), target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.HEALING],
)
def p12316(c: Cast) -> None:
    """"Ends his or her turn adjacent to the target" is a `TurnEnd` and an
    adjacency between two other creatures, which is `c.adjacent_to` rather
    than `c.adjacent` -- neither of them is the caster."""
    foe = c.target
    if foe is None:
        return
    spent = [False]

    def ended(ev: TurnEnd) -> None:
        who = ev.actor
        if spent[0] or ev.ghost or who == c.me or who not in c.allies():
            return
        if not c.adjacent_to(foe, who):
            return
        spent[0] = True
        if c.may("spend a healing surge", who=who):
            c.surge(on=who)
        c.save(on=who)

    c.watch(TurnEnd, ended, until=When.EONT)


@power(
    "p12318", level=3, cls=X7_664, usage=ENCOUNTER, action=STANDARD,
    reach=AreaBurst(2, 10), target=EACH_CREATURE,
    keywords=[
        Keyword.ARCANE, Keyword.FEAR, Keyword.IMPLEMENT, Keyword.PSYCHIC
    ],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12318(c: Cast) -> None:
    if c.strike():
        c.damage("2d6", c.int_mod, dtype=DamageType.PSYCHIC)
        c.slowed(until=When.EONT)
    if not c.last:
        return
    caught = set(c.targets)
    _next_ally(c, caught.__contains__, lambda ally: _auto_save(c, ally))


@power(
    "p12319", level=5, cls=X7_664, usage=DAILY, action=STANDARD,
    reach=AreaBurst(2, 10), target=EACH_ENEMY,
    keywords=[
        Keyword.ARCANE, Keyword.HEALING, Keyword.IMPLEMENT, Keyword.RADIANT
    ],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12319(c: Cast) -> None:
    if c.strike():
        c.damage("2d10", c.int_mod, dtype=DamageType.RADIANT)
        c.immobilized(until=When.SAVE_ENDS)
    else:
        c.half_damage("2d10", c.int_mod, dtype=DamageType.RADIANT)
        c.slowed(until=When.EONT)
    if not c.last:
        return
    caught = set(c.targets)
    _next_ally(
        c,
        caught.__contains__,
        lambda ally: c.regeneration(3, until=When.ENCOUNTER, on=ally),
    )


@power(
    "p12320", level=6, cls=X7_664, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE, Keyword.FEAR],
)
def p12320(c: Cast) -> None:
    """"While adjacent to you" is geometry, not a clock, so the two holds go
    on an aura 1 and come off when the enemy steps out -- an enemy that
    closes after the power is used is caught by the same line.

    The -4 is gated on the attack naming *you*: a blanket -4 would follow
    the enemy into every other fight it picks this round.
    """
    aura = c.aura(1, until=When.EONT)

    def hold(who: int) -> list[Any]:
        return [
            c.penalty(
                "attack", 4, on=who, until=When.EONT,
                when=lambda ctx: ctx.get("target") == c.me,
            ),
            c.grants_advantage(on=who, to="team", until=When.EONT),
        ]

    _while_in(c, aura, lambda who: hold(who) if who in c.enemies() else [])

    def beside_me(victim: int) -> bool:
        return victim in c.enemies() and c.adjacent(victim)

    _next_ally(
        c,
        beside_me,
        lambda ally: c.grant_action_point(1, on=ally),
        until=When.ENCOUNTER,
    )


@power(
    "p12321", level=7, cls=X7_664, usage=ENCOUNTER, action=STANDARD,
    reach=CloseBurst(2), target=EACH_ENEMY,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12321(c: Cast) -> None:
    """The payout reaches an attack somebody else is making.

    **`ev=` is what was missing and it has arrived.** `c.reroll_attack`
    read `c.trigger`, which inside a watcher is the dispatcher's event and
    not the roll in hand -- so "rolls twice on any one attack roll" had no
    way to name the ally's roll. Now the handler names it.

    Two stages, and the card writes them as two sentences:

    * `_next_ally` beside this is the first, unchanged -- the next ally who
      **hits and damages** one of the targets, which is why it watches
      `DamageApplied` rather than `Hit`;
    * then that ally, and only that ally, gets one roll-twice.

    `keep="best"` is *"using either result"* -- the holder picks, and best
    is what picking means. Not `"new"`, which is the other printed line and
    the distinction `c.reroll_attack` exists to keep.

    `When.EOTNT` on the **ally** is "before the end of *his or her* next
    turn" -- a target-clocked duration, so it runs on the ally's turn
    order rather than the caster's. The caster's own clock is the first
    sentence's and is `_next_ally`'s default.
    """
    if c.strike():
        c.damage("2d8", c.int_mod, dtype=DamageType.PSYCHIC)
        c.prone()
    if not c.last:
        return
    caught = set(c.targets)

    def reward(ally: int) -> None:
        def twice(ev: Any) -> None:
            if getattr(ev, "attacker", None) != ally:
                return
            c.reroll_attack(ev=ev, keep="best")

        c.watch(AttackRolled, twice, until=When.EOTNT, on=ally,
                once=True, label=c.ref)

    _next_ally(c, lambda who: who in caught, reward)


@power(
    "p12322", level=9, cls=X7_664, usage=DAILY, action=STANDARD,
    reach=CloseBurst(2), target=EACH_ENEMY,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12322(c: Cast) -> None:
    if c.strike():
        c.damage("2d10", c.int_mod, dtype=DamageType.PSYCHIC)
        c.dazed(until=When.SAVE_ENDS)
    if not c.last:
        return
    caught = set(c.targets)

    def regain(ally: int) -> None:
        gone = [
            ref
            for ref in c.expended(on=ally)
            if (row := get(ref)) is not None
            and row.usage is Usage.ENCOUNTER
            and row.attack is not None
            and row.level <= 9
        ]
        if not gone:
            return
        pick = c.choose(sorted(gone), "regain which power")
        if pick:
            c.restore_use(pick, on=ally)

    _next_ally(c, caught.__contains__, regain, until=When.ENCOUNTER)


@power(
    "p12323", level=10, cls=X7_664, usage=DAILY, action=MINOR,
    reach=CloseBurst(5), target=EACH_ALLY,
    keywords=[Keyword.ARCANE, Keyword.HEALING],
)
def p12323(c: Cast) -> None:
    """The target list is narrowed in the body: `Target` says "each ally" and
    the card says which allies, and that is a condition read off the board at
    the moment of use rather than a shape the header can hold."""
    who = c.target
    if who is None:
        return
    shaken = c.is_(Condition.DAZED, who) or c.is_(Condition.STUNNED, who)
    if not (c.bloodied(who) or shaken or c.is_(Condition.PRONE, who)):
        return
    picks = ["spend a healing surge"]
    if shaken:
        picks.append("shrug it off")
    if c.is_(Condition.PRONE, who):
        picks.append("stand up")
    pick = c.choose(picks, "which benefit")
    if pick == "stand up":
        c.cure(Condition.PRONE, on=who)
    elif pick == "shrug it off":
        c.cure(Condition.DAZED, Condition.STUNNED, on=who)
    elif c.may("spend a healing surge", who=who):
        c.surge(on=who)
    _walk_beside_enemy(c, who)


# ===========================================================================
# x7_917 -- a shape-changer
# ===========================================================================


@power(
    "p15889", level=2, cls=X7_917, usage=ENCOUNTER, action=ActionType.NONE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE],
)
def p15889(c: Cast) -> None:
    """A d20 rolled at the start of the fight and kept for a later one.

    `c.replace_roll` is the verb the old marker asked for and did not
    exist: the three reroll verbs all throw a fresh die and none takes a
    *number* to use instead. The die really moves, so a kept 20 put on an
    attack is a genuine 20 -- automatic hit and critical included -- which
    is the printed reading, because the result *is* the recorded roll.

    **The face lives in this closure and the "once" lives in a charge.**
    `Powers.charges` counts, and what has to be remembered here is a value;
    the row is `action=NONE` so `turns.arm_traits` runs it once at the start
    of the encounter, which is exactly where the card says to roll. So the
    closure keeps the number and `c.spend_charge` keeps the allowance, which
    needs no new storage on either side.

    All three kinds of d20 are watched, because the card says "instead of
    rolling a d20" and names none. `c.may` asks before spending: it is a
    printed *can*, and whether a kept 11 is worth using on this roll is the
    policy's judgement and not this row's."""
    kept = c.roll("1d20")

    def spend(ev: Any, kind: str, *, mine: int) -> None:
        if mine != c.me or not c.charge_left(f"{c.ref}:kept"):
            return
        if not c.may("use the kept d20"):
            return
        if c.spend_charge(f"{c.ref}:kept"):
            c.replace_roll(kept, kind=kind, ev=ev)

    def on_attack(ev: AttackRolled) -> None:
        spend(ev, "attack", mine=ev.attacker)

    def on_save(ev: SavingThrow) -> None:
        spend(ev, "save", mine=ev.actor)

    def on_check(ev: SkillCheck) -> None:
        spend(ev, "check", mine=getattr(ev, "actor", c.me))

    c.watch(AttackRolled, on_attack, until=When.ENCOUNTER, on=c.me)
    c.watch(SavingThrow, on_save, until=When.ENCOUNTER, on=c.me)
    c.watch(SkillCheck, on_check, until=When.ENCOUNTER, on=c.me)


@power(
    "p15890", level=2, cls=X7_917, usage=AT_WILL, action=MINOR,
    reach=PERSONAL, target=SELF, once_per_round=True,
    keywords=[Keyword.ARCANE, Keyword.POLYMORPH],
    narrative=("skill:stealth",),
)
def p15890(c: Cast) -> None:
    """The combat half is real and is a drawback: while you wear the form you
    cannot attack. So the row is not narrative whole -- only the Stealth
    clause is. Hiding behind cover from your own allies, and moving your
    speed without the usual penalty, are circumstances on a check no fight
    rolls, and there is no verb waiting to be built for either.

    `revert=None` and an explicit `c.endable`, because the way out has to
    take the attack ban and the size with it. `c.form`'s own revert ends the
    form alone, which would have left a character able to step back into
    humanoid shape and still unable to swing.
    """
    beast = c.form(until=When.ENCOUNTER, revert=None, label=c.ref)
    barred = c.cannot_attack(on=c.me, until=When.ENCOUNTER)
    small = c.resize(Size.TINY, until=When.ENCOUNTER)

    # `x7_917f10a` lets it be a shape that flies.
    fast = c.amount_for(c.ref, 0)
    wings = (c.mode("fly", fast, until=When.ENCOUNTER, on=c.me)
             if fast and c.may("take a shape that flies", who=c.me) else None)

    def back(*_: Any) -> None:
        for hold in (barred, small, wings):
            if hold is not None:
                c.end_effect(hold, on=c.me, why="left the form")

    c.endable(beast, MINOR, then=back)


@power(
    "p15891", level=6, cls=X7_917, usage=DAILY, action=MINOR,
    reach=CloseBurst(5), target=ONE_CREATURE, keywords=[Keyword.ARCANE],
    out_of_combat=True,
)
def p15891(c: Cast) -> None:
    """The whole printed Effect turns on somebody knowingly lying, and a
    board never has anyone speak. The restrained-and-weakened half is real
    but it has no trigger a fight can produce, so this is a finished row that
    deliberately does nothing rather than an unwritten one."""


@power(
    "p15892", level=6, cls=X7_917, usage=DAILY, action=MINOR,
    reach=CloseBurst(5), target=ONE_CREATURE, keywords=[Keyword.ARCANE],
)
def p15892(c: Cast) -> None:
    """The mark, the payout and the sustain are all written.

    A sustain cost is stored beside an effect and `c.mark` takes no such
    argument -- and does not need to. A "Sustain Minor" mark is a
    *sustained effect whose payout re-lays the mark*, which is the shape
    `m958a3` already uses to re-roll an attack every time its hold is
    sustained: `c.effect(sustain=)` holds the cost, `c.on_sustain` holds
    what paying it buys. The temp hit points are gated on the live mark
    rather than on a clock of their own, so they last exactly as long as it
    is kept up and stop the round it is not.
    """
    foe = c.target
    if foe is None:
        return
    marked = [c.mark(until=When.EONT, on=foe)]
    gain = 3 + _best(c)

    def landed(ev: Hit) -> None:
        hold = marked[0]
        if hold is None or hold.ended:
            return
        if ev.attacker == c.me and ev.target == foe:
            c.temp_hp(gain, on=c.me)

    def again() -> None:
        marked[0] = c.mark(until=When.EONT, on=foe)

    kept = c.effect(f"{c.ref} sustained", until=When.SUSTAIN, sustain=MINOR, on=c.me)
    c.on_sustain(kept, again)
    c.watch(Hit, landed, until=When.ENCOUNTER, label=f"{c.ref} drain")


@power(
    "p15893", level=10, cls=X7_917, usage=ENCOUNTER, action=INTERRUPT,
    reach=CloseBurst(5), target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.CHARM],
    trigger="an enemy within 5 squares targets you with a melee or ranged attack",
    on=Trigger(
        AttackDeclared, both(targets_me, enemy_within(5)),
        "an enemy within 5 squares attacks you",
    ),
)
def p15893(c: Cast) -> None:
    """"In range" is read as "at least as close to it as you are": the attack
    reached you, so anything nearer is reachable by the same swing. Its own
    enemies first, its allies second, and nothing at all leaves the attack
    where it was -- which is the printed "expended with no effect"."""
    ev = c.trigger
    foe = getattr(ev, "attacker", None)
    if foe is None:
        return
    reach = max(1, c.distance(foe))
    near = [
        who
        for who in c.within(reach, of=foe, side="any")
        if who not in (c.me, foe)
    ]
    mine = [who for who in near if who in c.allies()]
    if mine:
        c.redirect(to=sorted(mine)[0])
    elif near:
        c.redirect(to=sorted(near)[0])


@power(
    "p15894", level=10, cls=X7_917, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE],
    dropped=("story.rest(hours=)",),
)
def p15894(c: Cast) -> None:
    """The slow is written and is gated on the aura rather than on a clock,
    so a sustained aura keeps slowing and a lapsed one stops.

    **Brutal 2 is written.** The note below was right that the verb existed
    and right about what was missing -- the narrowing -- and that is what
    `c.reroll_ones(when=)` plus `Cast._reroll_ctx` added. Kept because the
    reasoning is the record of why a parameter alone would not have done:
    the
    floor is read by `Cast._reroll_floor`, which asks
    `Mods.total("reroll_damage_below")` with no context at all, so a `when=`
    gate is false forever and "against enemies in the aura" has nowhere to
    sit. Laid ungated it would reroll against every enemy on the board, which
    is a stronger power than the card. Re-aimed off `Weapon.brutal`: that
    symbol is the missing *column* `f2099` and `i1467x1` want, where a weapon
    carries brutal as a standing property, and it arriving would not finish
    this row.

    **`events.ExtendedRested` was the wrong symbol and I replaced it with a
    worse one first.** That event landed and does not help: the Special line
    is *"you require only 4 hours to gain the benefits of an extended
    rest"*, which is a **duration** rather than a moment. I then wrote that
    off as having no combat meaning, and Camille's correction is that it has
    meaning in the **story engine** -- where a day is the unit and how long
    a rest takes decides how many fit in one.

    `story.Party.rest(extended=)` is where it belongs, and that method's own
    docstring already says "five minutes, or six hours" -- so the length is
    known in prose and is not data. `story.rest(hours=)` is the gap.
    """
    me = c.me
    c.aura(1, until=When.EONT, sustain=MINOR)
    # **"Against those enemies"**, which is the narrowing the brutal clause
    # was dropped for. The old note had the verb right -- `below=3` with
    # `keyword=WEAPON` *is* "reroll any weapon damage die that shows 1 or
    # 2", and `_rolled_above` replaces each low die individually -- and the
    # gap was that the floor is read where the dice are rolled, with nothing
    # there to say who was being hit. `Cast._reroll_ctx` says it now, and
    # `c.in_my_aura` is the same reader the slow below already uses, so a
    # sustained aura keeps rerolling and a lapsed one stops.
    c.reroll_ones(
        below=3, keyword=Keyword.WEAPON, on=me, until=When.EONT,
        when=lambda ctx: (ctx.get("target") is not None
                          and c.in_my_aura(ctx["target"], label=c.ref)),
    )

    def starts(ev: TurnStart) -> None:
        who = ev.actor
        if ev.ghost or who == c.me or who not in c.enemies():
            return
        if c.in_my_aura(who, label=c.ref):
            c.slowed(on=who, until=When.EONT)

    c.watch(TurnStart, starts, until=When.ENCOUNTER)


# ===========================================================================
# x7_866 -- a wanderer
# ===========================================================================


@power(
    "p14184", level=0, cls=X7_866, usage=ENCOUNTER, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.DIVINE],
    out_of_combat=True,
)
def p14184(c: Cast) -> None:
    """Reading a language. There is nothing on a board to understand."""


@power(
    "p14185", level=0, cls=X7_866, usage=ENCOUNTER, action=ActionType.NONE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.DIVINE],
    trigger="you make a skill check and dislike the result",
    on=Trigger(SkillCheck, my_check(), "you make a skill check"),
)
def p14185(c: Cast) -> None:
    """"Use the second roll, even if it's lower" is `keep="new"` and not
    `keep="best"` -- the difference is the whole of the printed clause."""
    c.reroll_check(keep="new")


@power(
    "p14186", level=2, cls=X7_866, usage=DAILY, action=FREE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.DIVINE],
    trigger="you roll initiative",
    on=Trigger(InitiativeRolled, about_me, "you roll initiative"),
)
def p14186(c: Cast) -> None:
    """`c.initiative` moves the creature in the order by a delta, so the
    second result is expressed as the difference between the two."""
    ev = c.trigger
    rolled = getattr(ev, "rolled", 0)
    got = c.check("insight")
    if got.total > rolled:
        c.initiative(got.total - rolled, on=c.me)


@power(
    "p14187", level=6, cls=X7_866, usage=ENCOUNTER, action=INTERRUPT,
    reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.DIVINE],
    trigger="an adjacent creature makes an attack roll against you",
    on=Trigger(
        AttackDeclared, both(targets_me, _adjacent_attacker),
        "an adjacent creature attacks you",
    ),
)
def p14187(c: Cast) -> None:
    """The slide names its destination: "to a square adjacent to you" is an
    instruction and not a choice, so it goes through `to=`."""
    ev = c.trigger
    foe = getattr(ev, "attacker", None)
    if foe is None:
        return
    sq = _free_beside(c, c.me)
    if sq is not None:
        c.slide(2, on=foe, to=sq)
    c.penalty("attack", 2, on=foe, until=When.EONT)
    c.penalty("save", 2, on=foe, until=When.EONT)


@power(
    "p14188", level=10, cls=X7_866, usage=ENCOUNTER, action=MOVE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.DIVINE],
)
def p14188(c: Cast) -> None:
    _step_beside_enemy(c, 3)
    friends = c.within(5, side="ally")
    if not friends:
        return
    mate = c.choose(sorted(friends), "who shifts")
    if mate is not None:
        c.shift(3, who=mate)


# ===========================================================================
# x7_854 -- a scholar
# ===========================================================================


def _about_a_creature_i_can_sense(world: Any, me: int, ev: Any) -> bool:
    """The check was about a monster this character can see or hear.

    **The printed Trigger's own narrowing, which the declaration dropped.**
    It read any successful knowledge-skill check of mine, so a check about
    nobody -- `SkillCheck.target` is 0 for every ordinary skill roll --
    would have fired the row and its body would then have had no monster to
    talk about.

    `can_hear` is the "or hear" half and answers for a creature in earshot
    whatever the light is doing; sight is `can_see`. Either is enough, which
    is what "or" means.
    """
    from combat_engine.engine.query import (
        can_hear,
        line_of_sight,
        unseen_by,
    )

    quarry = getattr(ev, "target", None)
    if not quarry or quarry == me:
        return False
    # Sight is line of sight and not being invisible to me -- there is no
    # single `can_see`, and `query.unseen_by` is the invisibility half.
    seen = line_of_sight(world, me, quarry) and not unseen_by(world, me, quarry)
    return seen or can_hear(world, me, quarry)


@power(
    "p14137", level=0, cls=X7_854, usage=ENCOUNTER, action=FREE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE],
    trigger="you succeed on a monster knowledge check against a monster",
    on=Trigger(
        SkillCheck,
        both(
            my_check("arcana", "dungeoneering", "history", "nature", "religion"),
            both(check_succeeded, _about_a_creature_i_can_sense),
        ),
        "you succeed on a monster knowledge check",
    ),
)
def p14137(c: Cast) -> None:
    """Two of the three clauses are written; the third shares `p14140`'s
    symbol.

    **The old note was right that nothing rolled a monster knowledge
    check, and the page is what decided the shape of the fix.** PHB p181:
    *"Monster Knowledge: **No action required** -- either you know the
    answer or you don't."* So it is `c.knowledge_check`, a verb, and not an
    action kind -- there is no action to offer, nothing for
    `actions.options` to put in a menu and no term `policy/` owes.
    `query.knowledge_skill` holds the skill-per-origin mapping the four
    printed sentences give, and `query.knowledge_dc` the printed
    monster-knowledge table.

    **The trigger is narrowed to a monster this character can see or
    hear**, which the printed Trigger says and the declaration did not: it
    fired on any successful knowledge-skill check of mine, including one
    about nobody. `ev.target` is the subject, which `c.check(against=)`
    tags.

    **"Meets or exceeds the hard DC for the monster's level" is a different
    yardstick from the check's own DC**, and both are printed. The check is
    rolled against the monster-knowledge table (15 for name and type); this
    clause compares the *result* against `dc(level, "hard")`, the banded
    ladder. Reading one for the other would have made a level-5 monster's
    threshold 15 instead of 22.

    **"But not when you deal damage that the target resists"** is read off
    `Defences.resist` for the damage type in the context. A gated
    resistance -- `c.resist(when=)` -- is not seen by that flat read, which
    is an approximation and is said here rather than discovered: the card's
    narrowing is honoured for every printed resistance and missed for a
    conditional one.

    The failure branch is written. *"Your attacks against the target deal
    only half damage"* is `c.deals_half(when=)` gated on the target, which
    the damage context carries -- `query.deals_half` is the read, derived
    from being weakened and taking no context, and `c.weakened` would have
    halved this character's damage against everybody.

    One facility, three rows: `p14140` lays it ungated on the creatures its
    zone picks, `p12947` gates it on the power not being a basic attack,
    and this one gates it on the target.
    """
    ev = c.trigger
    monster = getattr(ev, "target", None)
    if monster is None:
        return
    from combat_engine.dc import dc

    hard = dc(c.level_of(monster), "hard")
    if int(getattr(ev, "total", 0)) < hard:
        # "If your check result does not meet or exceed the hard DC, your
        # attacks against the target deal only half damage until the end of
        # your next turn." Gated on the target, which the damage context
        # carries.
        c.deals_half(
            on=c.me, until=When.EONT,
            when=lambda ctx, foe=monster: ctx.get("target") == foe,
        )
        return
    for defence in (AC, FORT, REF, WILL):
        c.bonus(
            defence, 4, on=c.me, until=When.EONT, kind="power",
            when=lambda ctx, foe=monster: ctx.get("attacker") == foe,
        )

    from combat_engine.engine.components import Defences as _Defences

    def unresisted(ctx: dict[str, Any], foe: int = monster) -> bool:
        if ctx.get("target") != foe:
            return False
        shields = c.world.get(foe, _Defences)
        if shields is None:
            return True
        kind = ctx.get("dtype")
        return not (kind is not None and shields.resist.get(kind, 0) > 0)

    c.bonus(
        "damage", c.int_mod, on=c.me, until=When.EONT, kind="power",
        when=unresisted,
    )


@power(
    "p14138", level=2, cls=X7_854, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE],
)
def p14138(c: Cast) -> None:
    """A skill bonus is not narrative here: `skill:<name>` is a modifier key
    `skills.modifier` reads, so the printed line is sayable and is said."""
    pick = c.choose(sorted(SKILLS), "which skill")
    if pick:
        c.bonus(f"skill:{pick}", 5, on=c.me, until=When.ENCOUNTER, kind="power")


@power(
    "p14139", level=6, cls=X7_854, usage=ENCOUNTER, action=MINOR,
    reach=CloseBurst(1), target=YOU_AND_EACH_ALLY, keywords=[Keyword.ARCANE],
)
def p14139(c: Cast) -> None:
    """One choice for the whole use, so it is made on the first target and
    applied across `c.targets` rather than asked once per creature."""
    if not c.first:
        return
    pick = c.choose(list(ELEMENTS), "which damage type")
    if pick is None:
        return
    for who in c.targets:
        c.deals(pick, until=When.EONT, on=who)


@power(
    "p14140", level=10, cls=X7_854, usage=DAILY, action=MINOR,
    reach=CloseBurst(2), target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.ZONE],
)
def p14140(c: Cast) -> None:
    """The penalties are held on the geometry and on what the creature is --
    `c.grants_in` carries neither the origin test nor five effects at once,
    so `_while_in` does it.

    The half-damage clause is written now, and the symbol it waited on was
    the right ask: `query.deals_half` is the **read**, derived from being
    weakened, taking `(world, eid)` and no context -- so it could not say
    "only while standing in the zone" -- and `c.weakened` would have halved
    the creature's damage everywhere instead.

    `c.deals_half(when=)` is a *modifier* rather than a condition, read in
    `resolve` beside the condition at the one site that halves, with the
    damage context in hand. Here it needs no gate at all: `hold` is only
    called for a creature of the chosen origin standing in the zone, which
    is the whole of the printed condition, and `_while_in` lifts it on the
    way out. `p14137` and `p12947` are the two rows that do need gates, on
    the target and on the power.
    """
    word = c.choose(list(ORIGINS), "which origin")
    zone = c.zone(c.area(), until=When.EONT, sustain=MINOR)
    if word is None:
        return

    def hold(who: int) -> list[Any]:
        if not c.is_kind(word, who):
            return []
        held = [c.penalty("attack", 2, on=who, until=When.EONT)]
        held += [
            c.penalty(defence, 2, on=who, until=When.EONT)
            for defence in DEFENCES
        ]
        # "and deal half damage" -- ungated, because `hold` is only called
        # for a creature of the chosen origin standing in the zone, which
        # is the whole of the printed condition.
        held.append(c.deals_half(on=who, until=When.EONT))
        return [eff for eff in held if eff is not None]

    _while_in(c, zone, hold)


# ===========================================================================
# x7_863 -- a brawler
# ===========================================================================


@power(
    "p14171", level=0, cls=X7_863, usage=ENCOUNTER, action=ActionType.NONE,
    reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.MARTIAL],
    trigger="you hit an enemy adjacent to you with an attack",
    on=Trigger(
        Hit, both(by_me, enemy_target_within(1)), "you hit an adjacent enemy"
    ),
)
def p14171(c: Cast) -> None:
    """"The ability modifier used in the triggering attack" is read off the
    row that rolled it, through `Hit.power`, rather than guessed from the
    character. `c.flat` and not `c.damage`, because the number is already
    settled and a crit must not maximise it."""
    ev = c.trigger
    foe = getattr(ev, "target", None)
    if foe is None:
        return
    c.flat(_mod_of(c, getattr(ev, "power", "")), on=foe, from_attack=False)
    c.prone(on=foe)


@power(
    "p14172", level=2, cls=X7_863, usage=DAILY, action=INTERRUPT,
    reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
    trigger="an enemy attacks you while it has combat advantage against you",
    on=Trigger(
        AttackDeclared, both(targets_me, _with_advantage),
        "an enemy with combat advantage attacks you",
    ),
)
def p14172(c: Cast) -> None:
    """"You do not grant combat advantage to the triggering enemy" is one
    enemy and not all of them, so the suppression is gated on the attacker
    in the modifier's context."""
    ev = c.trigger
    c.temp_hp(3 + c.level // 2, on=c.me)
    foe = getattr(ev, "attacker", None)
    if foe is None:
        return
    c.no_advantage(
        on=c.me, until=When.EONT, when=lambda ctx: ctx.get("attacker") == foe
    )
    c.grants_advantage(on=foe, to="me", until=When.EONT)


@power(
    "p14173", level=6, cls=X7_863, usage=ENCOUNTER, action=REACTION,
    reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
    trigger="an enemy adjacent to you moves away from you",
    on=Trigger(
        MoveStart, both(enemy_within(1), _self_moving),
        "an adjacent enemy moves away",
    ),
)
def p14173(c: Cast) -> None:
    """Declared on `MoveStart`, because the adjacency the card asks about is
    true before the enemy goes and false after it. The reaction resolves once
    the move has happened, which is where the shift is aimed."""
    ev = c.trigger
    foe = getattr(ev, "actor", None)
    if foe is None:
        return
    pos = c.world.get(foe, Position)
    if pos is None:
        return
    good = sorted(
        sq
        for sq in c.world.reachable_squares(c.me, 2)
        if distance(sq, pos.square) == 1
    )
    if good:
        c.shift(2, to=good[0])


@power(
    "p14174", level=10, cls=X7_863, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
)
def p14174(c: Cast) -> None:
    """`Dropped` carries `source`, so "you reduce an enemy to 0 hit points"
    is read there rather than rebuilt from the damage that did it."""
    gain = 3 + c.level // 2

    def felled(ev: Dropped) -> None:
        if ev.source == c.me:
            c.temp_hp(gain, on=c.me)

    def crit(ev: Hit) -> None:
        if ev.attacker == c.me and ev.critical:
            c.temp_hp(gain, on=c.me)

    c.watch(Dropped, felled, until=When.ENCOUNTER)
    c.watch(Hit, crit, until=When.ENCOUNTER)


# ===========================================================================
# x7_886 -- one that pays in hit points and surges
# ===========================================================================


@power(
    "p14322", level=0, cls=X7_886, usage=ENCOUNTER, action=ActionType.NONE,
    reach=Melee(1), target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.NECROTIC, Keyword.SHADOW],
    trigger="you hit a creature adjacent to you with an attack",
    on=Trigger(Hit, by_me, "you hit a creature with an attack"),
)
def p14322(c: Cast) -> None:
    ev = c.trigger
    foe = getattr(ev, "target", None)
    if foe is None or not c.adjacent(foe):
        return
    c.damage("1d6", dtype=DamageType.NECROTIC, on=c.me)
    c.damage("1d12", dtype=DamageType.NECROTIC, on=foe)


@power(
    "p14323", level=2, cls=X7_886, usage=DAILY, action=FREE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE, Keyword.SHADOW],
    trigger="you make a d20 roll and dislike the result",
    on=(
        Trigger(AttackRolled, by_me, "you make an attack roll"),
        Trigger(SkillCheck, my_check(), "you make a skill check"),
        Trigger(SavingThrow, about_me, "you make a saving throw"),
    ),
)
def p14323(c: Cast) -> None:
    """"A d20 roll" is three events, so it is three declared triggers rather
    than one that reads a field none of them share. The fourth kind, a bare
    ability check, used to be given up here as unrollable on a board.

    **The ability-check arm is covered, and the sentence above is only
    history.** `skills
    .ability_check` announces the same `SkillCheck` event under an
    `ability:<name>` key, and this row's trigger is unnamed -- so it
    hears an ability check without a second entry. Driven in
    `drivers.ability_checks`: `my_check()` matches it and
    `my_check("athletics")` does not.
    """
    ev = c.trigger
    c.spend_surge(on=c.me)
    if isinstance(ev, AttackRolled):
        c.reroll_attack(keep="new")
    elif isinstance(ev, SkillCheck):
        c.reroll_check(keep="new")
    elif isinstance(ev, SavingThrow):
        c.reroll_save(keep="new")


@power(
    "p14324", level=6, cls=X7_886, usage=ENCOUNTER, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE, Keyword.SHADOW],
    )
def p14324(c: Cast) -> None:
    """The whole printed Effect is darkvision, until the end of your next
    turn."""
    c.darkvision(until=When.EONT)


@power(
    "p14325", level=10, cls=X7_886, usage=DAILY, action=INTERRUPT,
    reach=CloseBurst(5), target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.SHADOW],
    trigger="an ally within 5 squares misses or fails a saving throw",
    on=(
        Trigger(Miss, ally_within(5), "an ally within 5 squares misses"),
        Trigger(
            SavingThrow, both(ally_within(5), _save_failed),
            "an ally within 5 squares fails a saving throw",
        ),
    ),
)
def p14325(c: Cast) -> None:
    """"This power is not expended" is `c.restore_use` on the row's own ref,
    and the second outcome is read off the live `AttackResult` riding on the
    event rather than from `c.landed` -- the attack is the ally's."""
    ev = c.trigger
    c.spend_surge(on=c.me)
    if isinstance(ev, SavingThrow):
        if not c.reroll_save(bonus=4):
            c.restore_use(c.ref, on=c.me)
        return
    c.reroll_attack(keep="new", bonus=4)
    result = getattr(ev, "result", None)
    if result is not None and not result.hit:
        c.restore_use(c.ref, on=c.me)


# ===========================================================================
# x7_926 -- one that fights harder for being hurt
# ===========================================================================


@power(
    "p15949", level=0, cls=X7_926, usage=ENCOUNTER, action=ActionType.NONE,
    reach=PERSONAL, target=NO_TARGET,
    keywords=[Keyword.PRIMAL, Keyword.WEAPON, Keyword.FEAR],
    trigger="you hit an adjacent enemy with a melee weapon attack",
    on=Trigger(
        Hit, both(by_me, by_melee, enemy_target_within(1)),
        "you hit an adjacent enemy in melee",
    ),
)
def p15949(c: Cast) -> None:
    """"You grant combat advantage" has no side word: `c.grants_advantage`
    names one beneficiary or one of your own sides, so granting it to the
    creatures you are fighting is that relation once per enemy."""
    ev = c.trigger
    foe = getattr(ev, "target", None)
    if foe is not None:
        for who in c.within(1, of=foe, side="any"):
            if who not in (c.me, foe):
                c.damage(c.w(), on=who)
    for enemy in c.enemies():
        c.grants_advantage(on=c.me, to=enemy, until=When.EONT)
    for near in c.within(2, side="enemy"):
        c.grants_advantage(on=near, to="team", until=When.EONT)


@power(
    "p15950", level=2, cls=X7_926, usage=ENCOUNTER, action=FREE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL],
    trigger="you drop a creature below 1 hit point",
    on=Trigger(Dropped, by_me, "you drop a creature"),
)
def p15950(c: Cast) -> None:
    """`by_me` reads `Dropped.source`, which is who crossed the line --
    `query.enemies` filters the dead out, so asking whether the corpse is
    still an enemy of yours is false every time."""
    c.shift(c.speed_of() + 2)


@power(
    "p15951", level=6, cls=X7_926, usage=DAILY, action=REACTION,
    reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL, Keyword.FEAR],
    trigger="an attack bloodies you, or damages you while you are bloodied",
    on=(
        Trigger(Bloodied, about_me, "an attack bloodies you"),
        Trigger(
            DamageApplied, both(targets_me, _bloodied_me),
            "an attack damages you while you are bloodied",
        ),
    ),
)
def p15951(c: Cast) -> None:
    """"Vulnerable 3 to weapon attacks", on everybody in the aura.

    **The old note said "there is no gate on it", and that predates
    #471.** `c.vulnerable(when=)` keeps the entry as a
    `(dtype, amount, when)` triple on `Defences.vulnerable_when`, which
    `resolve.deal_damage` reads beside immunity and resistance -- and that
    function's own docstring names *this clause* as one of the eleven it
    was built for. So the scope was sayable before the note was written.

    `dtype=None` and the gate instead, because "weapon attacks" is not a
    damage type: it is a question about the row that is swinging, and the
    context carries `power`. `features.sorcerer` scopes "your elemental
    attacks" the same way, by keyword rather than by a list of refs.

    `side="any"` -- the card says *creatures* in the aura, and this one
    triggers off being bloodied, so it is deliberately indiscriminate.
    """
    aura = c.aura(1, until=When.ENCOUNTER)
    if not aura:
        return

    def by_weapon(ctx: dict[str, Any]) -> bool:
        rolled = get(str(ctx.get("power") or ""))
        return rolled is not None and Keyword.WEAPON in rolled.keywords

    c.vulnerable_in(aura, 3, side="any", when=by_weapon)


@power(
    "p15952", level=10, cls=X7_926, usage=DAILY, action=ActionType.NONE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL],
    trigger="you are bloodied and start your turn dazed, dominated or stunned",
    on=Trigger(
        TurnStart, both(about_me, _bloodied_me),
        "you start your turn bloodied",
    ),
)
def p15952(c: Cast) -> None:
    """The trigger narrows to "bloodied and starting your turn"; which of the
    three conditions is on you is asked in the body, because `c.end_effect`
    has to name the one it is taking off."""
    holds = (Condition.DAZED, Condition.DOMINATED, Condition.STUNNED)
    ended = False
    for condition in holds:
        if c.is_(condition, c.me):
            c.end_effect(on=c.me, carrying=condition, why=c.ref)
            ended = True
    if ended:
        c.bonus("attack", 2, on=c.me, until=When.EONT, kind="power")


# ===========================================================================
# x7_944 -- one that stands on the ground
# ===========================================================================


@power(
    "p16061", level=0, cls=X7_944, usage=ENCOUNTER, action=STANDARD,
    reach=CloseBurst(1), target=EACH_OTHER,
    keywords=[Keyword.ELEMENTAL, Keyword.WEAPON],
    attack=Attack(STR, vs=AC), requires=_on_the_ground,
    requires_text="you must be on the ground",
)
def p16061(c: Cast) -> None:
    """"Highest ability modifier" is not a gap: the header names one ability
    and the roll carries the difference as `plus=`, which is the house
    answer for the phrase."""
    if c.strike(plus=_best(c) - c.str_mod):
        c.damage(c.w(), _best(c))
    if not c.first:
        return
    c.slowed(on=c.me, until=When.EONT)
    c.resist(1 + c.level // 2, until=When.EONT, on=c.me)


@power(
    "p16062", level=2, cls=X7_944, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ELEMENTAL],
    requires=_on_the_ground, requires_text="you must be on the ground",
)
def p16062(c: Cast) -> None:
    """"Or until you are no longer on the ground" is asked of the board by
    the gate itself, so the bonus lapses the moment the character leaves it
    and comes back when he lands -- a duration could not say that.

    The Strength checks ride the same gate, on `ability:str` -- the key
    `skills.ability_check` reads. `skill:<name>` reaches the seventeen
    skills and could not say this one.
    """
    c.bonus(
        "damage", 2, on=c.me, until=When.ENCOUNTER, kind="power",
        when=lambda ctx: not ctx.get("ranged") and not c.moving_as("fly"),
    )
    c.bonus("ability:str", 2, on=c.me, until=When.ENCOUNTER, kind="power")


@power(
    "p16063", level=6, cls=X7_944, usage=ENCOUNTER, action=MOVE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ELEMENTAL],
)
def p16063(c: Cast) -> None:
    """Both holds end with the turn, because the card gives them "during this
    movement" and not for a round."""
    c.ignores_difficult("earth", until=When.EOT)
    c.phasing(until=When.EOT)
    c.move(c.speed_of())


@power(
    "p16064", level=10, cls=X7_944, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ELEMENTAL],
    requires=_on_the_ground, requires_text="you must be on the ground",
)
def p16064(c: Cast) -> None:
    """The sustain payout is written, hung on the aura's own effect --
    `c.aura` hands back an id and `c.on_sustain` wants the effect, which is
    what `_zone_effect` is for.

    **The difficult ground lands now.** `Zones.aura` not passing `difficult`
    on was the gap -- `Zone.difficult` has always been the field -- and
    "for enemies" is the aura laid difficult for everybody with the caster's
    own side waived inside it, bounded by the zone rather than board-wide.
    Found by `triage.py`'s first calibration run.

    **"Enemies that lack earth walk" lands too, and it is the label rather
    than a per-creature waiver.** Earth walk is three `c.ignores_difficult`
    words -- `rt:r66-t0` writes them -- and `World.difficult(for_=)` drops a
    square whose kind the mover ignores, so giving the ground one of those
    three names exempts every earth walker on the board without naming one.
    `p16470` is the same write. A string `difficult=` is what `Zone.difficult`
    carries through to `Zones.difficult_squares` as the terrain kind; `True`
    gave the squares an empty label nobody could be at home in.
    """
    aura = c.aura(2, until=When.EONT, sustain=MINOR, difficult="rubble")
    c.ignores_difficult_in(aura)

    def payout() -> None:
        inside = [
            who for who in c.world.zones.occupants(aura)
            if who == c.me or who in c.allies()
        ]
        if inside:
            c.temp_hp(c.level // 2, on=sorted(inside)[0])

    c.on_sustain(_zone_effect(c, aura), payout)


# ===========================================================================
# x7_973 -- a drill sergeant
# ===========================================================================


@power(
    "p16366", level=0, cls=X7_973, usage=AT_WILL, action=MINOR,
    reach=PERSONAL, target=SELF,
    keywords=[Keyword.MARTIAL, Keyword.STANCE],
)
def p16366(c: Cast) -> None:
    """The choice is made at the start of each of your turns, so it is a
    watcher on `TurnStart` held for the life of the stance -- not three
    modifiers laid once, which would run all three benefits at once."""
    c.stance(label=c.ref)

    def offence() -> None:
        c.bonus(
            "attack", 1, on=c.me, until=When.SONT, kind="power", when=_is_mba
        )

    def defence() -> None:
        def landed(ev: Hit) -> None:
            if ev.attacker != c.me or not _is_mba({"power": ev.power}):
                return
            beside = [who for who in c.within(1, side="ally")]
            if not beside:
                return
            mate = sorted(beside)[0]
            for defensive in DEFENCES:
                c.bonus(
                    defensive, 1, on=mate, until=When.SONT, kind="power"
                )

        c.watch(Hit, landed, until=When.SONT)

    def tactics() -> None:
        def landed(ev: Hit) -> None:
            if ev.attacker == c.me and _is_mba({"power": ev.power}):
                c.shift(1)

        c.watch(Hit, landed, until=When.SONT)

    def each_turn(ev: TurnStart) -> None:
        if ev.ghost or ev.actor != c.me:
            return
        left = {"offence": offence, "defence": defence, "tactics": tactics}
        pick = c.choose(list(left), "which benefit")
        if pick is None:
            return
        left.pop(pick)()
        # `x7_973f10` gives a second one, once an encounter.
        if c.amount_for(c.ref, 1) > 1 and c.charge_left(f"{c.ref}:second") \
                and c.may("take a second benefit", who=c.me) \
                and c.spend_charge(f"{c.ref}:second"):
            more = c.choose(list(left), "which second benefit")
            if more is not None:
                left[more]()

    c.watch(TurnStart, each_turn, until=When.STANCE)


@power(
    "p16367", level=2, cls=X7_973, usage=ENCOUNTER, action=FREE,
    reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.MARTIAL],
    trigger="you miss an enemy with a melee attack",
    on=Trigger(Miss, both(by_me, by_melee), "you miss with a melee attack"),
)
def p16367(c: Cast) -> None:
    ev = c.trigger
    foe = getattr(ev, "target", None)
    if foe is not None:
        c.grants_advantage(on=foe, to="team", until=When.SONT)


@power(
    "p16368", level=6, cls=X7_973, usage=ENCOUNTER, action=MOVE,
    reach=CloseBurst(5), target=EACH_ALLY, keywords=[Keyword.MARTIAL],
)
def p16368(c: Cast) -> None:
    """Your move happens once and before any of the shifts, which is what
    `c.first` is for -- the allies are shifting to where you ended up."""
    if c.first:
        c.move(c.speed_of() // 2)
    mate = c.target
    if mate is None:
        return
    pos = c.world.get(c.me, Position)
    if pos is None:
        return
    good = sorted(
        sq
        for sq in c.world.reachable_squares(mate, c.speed_of(mate))
        if distance(sq, pos.square) == 1
    )
    if good:
        c.shift(c.speed_of(mate), who=mate, to=good[0])


@power(
    "p16369", level=10, cls=X7_973, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
)
def p16369(c: Cast) -> None:
    """`side="ally"` and not `"team"`: the card says "each ally", and the
    caster is not in that pool. *"Who can hear you"* is filtered, where it
    once was not -- the resistance used to be handed out by geometry with
    nothing narrowing it by what a creature can perceive.

    **It is filtered now, and the reader existed.** `query.can_hear`
    answers *"who can hear you"* -- composed from `Condition.DEAFENED` and
    `query.sealed`, and its own docstring notes it was that condition's
    first reader. What was missing was a way to narrow the pool beyond a
    side, which `c.resist_in(when=)` is: `_while_inside` already gates per
    **arrival**, so the test rides beside the side word and a creature
    walking in deafened is refused while the same creature cured and
    walking in again is not."""
    aura = c.aura(1, until=When.ENCOUNTER)
    c.resist_in(
        aura, _best(c), side="ally",
        when=lambda who: query.can_hear(c.world, who, c.me),
    )


# ===========================================================================
# x7_985 -- one that fights best when it is losing
# ===========================================================================


@power(
    "p16429", level=0, cls=X7_985, usage=ENCOUNTER, action=FREE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
    trigger="you miss with an at-will attack power while you are bloodied",
    on=Trigger(
        Miss, both(by_me, _at_will_and_bloodied),
        "you miss with an at-will power while bloodied",
    ),
)
def p16429(c: Cast) -> None:
    c.reroll_attack(keep="new")


@power(
    "p16430", level=2, cls=X7_985, usage=ENCOUNTER, action=MINOR,
    reach=CloseBurst(5), target=ONE_CREATURE, keywords=[Keyword.MARTIAL],
)
def p16430(c: Cast) -> None:
    """The penalty is gated on the attack *not* naming the target. An area
    attack that catches the target and somebody else is announced once per
    creature, so this reads narrower than the printed "attacks that do not
    include the target" on exactly those."""
    foe = c.target
    if foe is None or not c.can_see(foe):
        return
    c.grants_advantage(on=foe, to="me", until=When.EONT)
    for defensive in DEFENCES:
        c.bonus(
            defensive, 2, on=c.me, until=When.EONT, kind="power",
            when=lambda ctx: ctx.get("attacker") == foe,
        )
    c.penalty(
        "attack", 2, on=c.me, until=When.EONT,
        when=lambda ctx: ctx.get("target") != foe,
    )


@power(
    "p16431", level=6, cls=X7_985, usage=DAILY, action=FREE,
    reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
    trigger="you roll initiative",
    on=Trigger(InitiativeRolled, about_me, "you roll initiative"),
)
def p16431(c: Cast) -> None:
    """`c.extra_action` drops an action into the budget the turn is already
    spending, and initiative is rolled before anybody has a turn -- so the
    grant waits for the first `TurnStart` rather than being made now and
    thrown away."""
    spent = [False]

    def first_turn(ev: TurnStart) -> None:
        if spent[0] or ev.ghost or ev.actor != c.me:
            return
        spent[0] = True
        c.extra_action(MOVE, on=c.me)

    c.watch(TurnStart, first_turn, until=When.ENCOUNTER)


@power(
    "p16432", level=10, cls=X7_985, usage=DAILY, action=INTERRUPT,
    reach=PERSONAL, target=SELF,
    keywords=[Keyword.MARTIAL, Keyword.HEALING],
    trigger="you drop below 1 hit point",
    on=Trigger(Dropped, about_me, "you drop below 1 hit point"),
)
def p16432(c: Cast) -> None:
    """"If the attack reduces its target to 0 hit points" is watched rather
    than read back: the row borrows one of your own at-wills and whether it
    felled anything is a `Dropped` of yours during that use."""
    powers = c.world.get(c.me, Powers)
    if powers is None:
        return
    mine = [
        ref
        for ref in powers.known
        if (row := get(ref)) is not None
        and row.usage is Usage.AT_WILL
        and row.attack is not None
    ]
    if not mine:
        return
    pick = c.choose(sorted(mine), "which at-will")
    if pick is None:
        return
    felled = [False]

    def down(ev: Dropped) -> None:
        if ev.source == c.me:
            felled[0] = True

    watching = c.watch(Dropped, down, until=When.EOT)
    c.use_power(pick, spend=False)
    c.end_effect(watching, on=c.me, why=c.ref)
    if felled[0] and c.may("spend a healing surge", who=c.me):
        c.surge(on=c.me)


# ===========================================================================
# x7_993 -- a beast form
# ===========================================================================


@power(
    "p16530", level=0, cls=X7_993, usage=ENCOUNTER, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.POLYMORPH],
)
def p16530(c: Cast) -> None:
    """The form itself is written: it holds until the encounter ends, it is
    Small, and it can be stepped out of as a minor action with a shift.

    `c.forbid(lacking=)` says "cannot use powers that lack the beast form
    keyword" -- the direction `c.forbid` could not express, since it names
    one row and the card names a keyword -- and `name=` makes the shape
    askable through `query.in_form` rather than only findable by its label.

    **The second block is written now too.** The page prints it under this
    same ref with no ref of its own, which is not a missing facility: the
    content rules document the `b` suffix for exactly that, and `p16070b`
    in `batch_e.py` is the worked example in this very directory. So the
    block is minted as `p16530b` below and handed over with `c.grant_row`
    -- "until the form ends, you can use the secondary power at will" is
    the grant's own lifetime -- with `c.as_basic` for the printed Special.
    Both are taken back when the form is stepped out of early, since
    possession is what gates the block and the form is what grants it.
    """
    beast = c.form(until=When.ENCOUNTER, revert=None, label=c.ref,
                   name="beast")
    # `x7_993f10` takes a shape that is not barred.
    barred = c.instead_of("beast", lambda: c.forbid(
        lacking=Keyword.BEAST_FORM, on=c.me, until=When.ENCOUNTER))
    eyes = c.low_light(until=When.ENCOUNTER)
    small = c.resize(Size.SMALL, until=When.ENCOUNTER)
    claws = c.grant_row("p16530b", on=c.me, until=When.ENCOUNTER)
    instead = c.as_basic("p16530b", until=When.ENCOUNTER)

    def back() -> None:
        if small is not None:
            c.end_effect(small, on=c.me, why="left the form")
        for held in (claws, instead, eyes, barred):
            if held is not None:
                c.end_effect(held, why="left the form")
        c.shift(1)

    c.endable(beast, MINOR, then=back)


@power(
    "p16530b", level=0, cls=X7_993, usage=AT_WILL, action=STANDARD,
    reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.BEAST_FORM],
    attack=Attack(Pick.HIGHEST, plus=3, vs=AC),
)
def p16530b(c: Cast) -> None:
    """The second block the page prints under p16530's entry.

    Melee touch is reach 1. "Highest ability modifier" is `Pick.HIGHEST`
    in the header, which is what a theme's attack line says instead of
    naming an ability, and the damage reads the same pick back through
    `c.ability_for`. The 11th- and 21st-level lines are out of scope.

    The ongoing damage is gated on the settled roll rather than asking the
    board again: `c.strike` hands back the `AttackResult` and a one-shot
    grant of combat advantage is already spent by the time a body could
    ask. No `requires=` -- possession is the gate, since p16530 is the only
    thing that hands this over and takes it back when the form ends.
    """
    shot = c.strike()
    if not shot:
        return
    c.damage("1d4", c.mod(c.ability_for()))
    if shot.advantage:
        c.ongoing(5, until=When.SAVE_ENDS)


@power(
    "p16532", level=2, cls=X7_993, usage=ENCOUNTER, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.HEALING, Keyword.BEAST_FORM],
    requires=lambda world, eid: _bloodied(world, eid),
    requires_text="you must have started this turn bloodied",
)
def p16532(c: Cast) -> None:
    """Both benefits are printed "while you are in beast form", and the form
    is a labelled hold, so `c.suffering` is the question -- with
    `include_self=True`, which it needs because the form is the caster's
    own."""
    if c.me not in c.suffering("p16530", include_self=True):
        return
    c.mode("climb", max(1, c.speed_of() // 2), until=When.ENCOUNTER)
    c.regeneration(2, until=When.ENCOUNTER, while_bloodied=True)


@power(
    "p16533",
    keywords=[Keyword.BEAST_FORM], level=6, cls=X7_993, usage=AT_WILL, action=MOVE,
    reach=PERSONAL, target=SELF,
)
def p16533(c: Cast) -> None:
    c.shift(2)


@power(
    "p16534",
    keywords=[Keyword.BEAST_FORM], level=10, cls=X7_993, usage=ENCOUNTER, action=FREE,
    reach=CloseBurst(2), target=EACH_ENEMY,
    trigger="you use the p16530 power",
    on=Trigger(PowerUsed, _used("p16530"), "you use the p16530 power"),
)
def p16534(c: Cast) -> None:
    """`PowerUsed` is announced before the body of the row it names runs, but
    nothing here reads what that body did -- only that it happened."""
    foe = c.target
    if foe is not None and c.can_see(foe):
        c.grants_advantage(on=foe, to="me", until=When.EONT)


# ===========================================================================
# x7_1006 -- a theme mixing divine, shadow and poison
# ===========================================================================


@power(
    "p16596", level=0, cls=X7_1006, usage=ENCOUNTER, action=MINOR,
    reach=PERSONAL, target=SELF,
    keywords=[Keyword.DIVINE, Keyword.POISON, Keyword.SHADOW],
)
def p16596(c: Cast) -> None:
    """"That enemy is granting combat advantage to you" is `advantage` on the
    damage context -- the settled answer for the blow that is landing.
    Asking the board again would be too late, since a one-shot grant is
    already spent by then."""
    c.bonus(
        "damage", 4, on=c.me, until=When.EONT, dtype=DamageType.POISON,
        when=lambda ctx: bool(ctx.get("advantage")) and _weapon_ctx(ctx),
    )


@power(
    "p16597", level=2, cls=X7_1006, usage=ENCOUNTER, action=MINOR,
    reach=CloseBurst(2), target=NO_TARGET,
    keywords=[Keyword.DIVINE, Keyword.SHADOW, Keyword.ZONE],
)
def p16597(c: Cast) -> None:
    """The defence bonus is exact: `c.is_trap` reads the attacker off the
    modifier's context, which is what the clause asks.

    **The free save is narrowed now, and it was wider than the card.**
    `c.save(against=)` matches an effect's *label*, which is the laying
    row's ref and cannot say "caused by a trap" -- so this handed each ally
    a save against whatever happened to be on them.
    `c.save(against_trap=True)` reads `Effect.source` instead, which is the
    trap entity, and rolls nothing when there is nothing trap-sourced.

    **Un-marked, and it had been clearable for a while.** This carried
    `dropped=("etl.trap_rider",)` on the reasoning that nothing in this
    engine lays a trap-sourced effect at all, so the free save had nothing
    to roll against. That stopped being true at `8f839123`, which landed
    the **ongoing damage** half of a trap's printed save-ends rider -- and
    the marker, and the paragraph arguing for it, stayed. `#1367` landed
    the **condition** half.

    Measured on a real board rather than a hand-applied effect, which is
    the distinction that kept this honest: a trap armed from the printed
    table lays a `When.SAVE_ENDS` effect whose `source` **is** the trap
    entity, and this clause rolls one throw against it and ends it.

    What is still owed is a smaller thing than the old paragraph claimed,
    and it is not this row's: of the 302 printed trap rows carrying a
    `(save ends` clause, 214 now lay it. The 88 that do not are a
    different printed *structure* -- 75 of them a secondary attack, which
    `traps.fire` has no shape for -- rather than a missing rider.
    """
    zone = c.zone(c.area(), until=When.EONT, sustain=MINOR)

    def hold(who: int) -> list[Any]:
        if who != c.me and who not in c.allies():
            return []
        return [
            c.bonus(
                defensive, 3, on=who, until=When.EONT, kind="power",
                when=lambda ctx: c.is_trap(ctx.get("attacker")),
            )
            for defensive in DEFENCES
        ]

    _while_in(c, zone, hold)

    def starts(ev: TurnStart) -> None:
        who = ev.actor
        if ev.ghost or who == c.me or who not in c.allies():
            return
        if who in c.world.zones.occupants(zone):
            c.save(on=who, against_trap=True)

    c.watch(TurnStart, starts, until=When.ENCOUNTER)


@power(
    "p16598", level=6, cls=X7_1006, usage=ENCOUNTER, action=MOVE,
    reach=PERSONAL, target=SELF,
    keywords=[
        Keyword.DIVINE, Keyword.POISON, Keyword.SHADOW, Keyword.TELEPORTATION
    ],
)
def p16598(c: Cast) -> None:
    """`c.burns` bites on entering a zone or starting a turn in it, and this
    card says *ends* its turn -- a different moment -- so the payout is its
    own `TurnEnd` watcher."""
    c.teleport(5)
    c.conceal(on=c.me, until=When.EONT)
    aura = c.aura(1, until=When.EONT)

    def ended(ev: TurnEnd) -> None:
        who = ev.actor
        if ev.ghost or who not in c.enemies():
            return
        if who in c.world.zones.occupants(aura):
            c.damage(0, 5, dtype=DamageType.POISON, on=who)

    c.watch(TurnEnd, ended, until=When.ENCOUNTER)


@power(
    "p16599", level=10, cls=X7_1006, usage=DAILY, action=MINOR,
    reach=CloseBurst(3), target=ONE_CREATURE,
    keywords=[Keyword.DIVINE, Keyword.ILLUSION, Keyword.SHADOW],
    out_of_combat=True,
)
def p16599(c: Cast) -> None:
    """A disguise that lasts an hour, unpicked by an Insight check against a
    Bluff check. Nothing on a board looks at anybody's face."""


# ===========================================================================
# x7_1021 -- one that rolls more dice
# ===========================================================================


@power(
    "p16691", level=0, cls=X7_1021, usage=ENCOUNTER, action=FREE,
    reach=PERSONAL, target=SELF,
    trigger="you make an attack roll, a skill check or an ability check",
    on=(
        Trigger(AttackRolled, by_me, "you make an attack roll"),
        Trigger(SkillCheck, my_check(), "you make a skill check"),
    ),
)
def p16691(c: Cast) -> None:
    """"Roll two d20s and use either" is one reroll keeping the better, which
    is the same distribution. The doubles clause is read off
    `AttackResult.rolls`, which keeps every face the attack has shown -- for
    a check `c.reroll_check` hands back the second face directly.

    **The ability-check arm is covered now, not dropped.** `skills
    .ability_check` announces the same `SkillCheck` event under an
    `ability:<name>` key, and this row's trigger is unnamed -- so it
    hears an ability check without a second entry. Driven in
    `drivers.ability_checks`: `my_check()` matches it and
    `my_check("athletics")` does not.
    """
    _two_dice(c, 1)


@power(
    "p16692", level=2, cls=X7_1021, usage=ENCOUNTER, action=MINOR,
    reach=PERSONAL, target=SELF,
)
def p16692(c: Cast) -> None:
    """The creature is named here rather than being read off a check, which
    is what makes this writable where `p14137` is not."""
    seen = [
        foe
        for foe in c.enemies()
        if c.can_see(foe)
        and any(c.is_kind(word, foe) for word in ("beast", "humanoid", "magical beast"))
    ]
    if not seen:
        return
    foe = c.choose(sorted(seen), "which creature")
    if foe is None:
        return
    if c.check("history", 20):
        c.grants_advantage(on=foe, to="me", until=When.EONT)


@power(
    "p16693", level=6, cls=X7_1021, usage=DAILY, action=FREE,
    reach=PERSONAL, target=SELF,
    trigger="you make an attack roll, a skill check or an ability check",
    on=(
        Trigger(AttackRolled, by_me, "you make an attack roll"),
        Trigger(SkillCheck, my_check(), "you make a skill check"),
    ),
)
def p16693(c: Cast) -> None:
    """Three dice is two rerolls keeping the best, and the doubles clause
    widens to "any two the same", which is what the set test says.

    **The ability-check arm is covered now, not dropped.** `skills
    .ability_check` announces the same `SkillCheck` event under an
    `ability:<name>` key, and this row's trigger is unnamed -- so it
    hears an ability check without a second entry. Driven in
    `drivers.ability_checks`: `my_check()` matches it and
    `my_check("athletics")` does not.
    """
    _two_dice(c, 2)


def _two_dice(c: Cast, extra: int) -> None:
    """"Roll N d20s and use any result", and the daze if two come up alike."""
    ev = c.trigger
    if isinstance(ev, AttackRolled):
        for _ in range(extra):
            c.reroll_attack(keep="best")
        result = getattr(ev, "result", None)
        faces = list(getattr(result, "rolls", []) or [])
    else:
        faces = [getattr(ev, "natural", 0)]
        for _ in range(extra):
            faces.append(c.reroll_check(keep="best"))
    if len(faces) > 1 and len(set(faces)) < len(faces):
        c.dazed(on=c.me, until=When.EONT)


@power(
    "p16694", level=10, cls=X7_1021, usage=DAILY, action=STANDARD,
    reach=PERSONAL, target=SELF,
)
def p16694(c: Cast) -> None:
    """"The next two turns, reappear at the start of the third" is counted in
    `TurnStart`s of the caster's own, because no duration word says "two of
    mine". The square is not restored: a removed creature keeps its position,
    so it comes back where it went."""
    gone = c.condition(Condition.REMOVED, on=c.me, until=When.ENCOUNTER)
    turns = [0]

    def starts(ev: TurnStart) -> None:
        if ev.ghost or ev.actor != c.me or gone is None or gone.ended:
            return
        turns[0] += 1
        if turns[0] < 3:
            return
        c.end_effect(gone, on=c.me, why=c.ref)
        if c.may("spend a healing surge", who=c.me):
            c.surge(on=c.me)
        c.grant_action_point(1, on=c.me)

    c.watch(TurnStart, starts, until=When.ENCOUNTER)


# ===========================================================================
# x7_939 -- one that lends its allies an edge
# ===========================================================================


@power(
    "p16046", level=0, cls=X7_939, usage=ENCOUNTER, action=MINOR,
    reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE, Keyword.PRIMAL],
)
def p16046(c: Cast) -> None:
    """Both halves, on the same chosen damage type, held on the geometry.

    **"`c.vulnerable` reads a damage type and nothing about who is
    swinging" was the whole of the hold, and it predates #471.** The
    context `resolve.deal_damage` reads a scoped entry against carries
    `source`, so "*your* attacks" is one lambda. The objection the old
    note raised -- that applied plainly this hands every attacker in the
    fight a +5 -- was right, and the gate is the answer to it rather than
    a reason to drop the clause.

    **Two scopes, two mechanisms, and they are not interchangeable.** The
    chosen damage type goes in `dtype`, where `deal_damage` matches it
    against what is actually landing; "your attacks" goes in the gate.
    Folding both into the lambda would work and would hide the type from
    the one place that knows which types a blow carries.

    `side="enemy"` is printed, and is the opposite of the resistance half
    two lines above -- the same aura helps the team and hurts the others,
    which is why the two verbs take the side rather than assuming one.

    Level 11 and 21 raise both numbers and are out of scope.
    """
    pick = c.choose(
        [
            DamageType.COLD,
            DamageType.FIRE,
            DamageType.LIGHTNING,
            DamageType.NECROTIC,
            DamageType.THUNDER,
        ],
        "which damage type",
    )
    aura = c.aura(2, until=When.EONT)
    if pick is None or not aura:
        return
    c.resist_in(aura, 5, pick, side="team")
    me = c.me
    c.vulnerable_in(
        aura, 5, pick, side="enemy",
        when=lambda ctx: ctx.get("source") == me,
    )


@power(
    "p16026", level=2, cls=X7_939, usage=DAILY, action=MINOR,
    reach=Ranged(5), target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.PRIMAL, Keyword.SUMMONING],
)
def p16026(c: Cast) -> None:
    """**The block exists and the old note was looking in the wrong
    table.** It said the spec carries the summon's behaviour and none of
    its numbers. #459 built `associate`, and `x10_60` is the full line:
    tiny fey, level 2, hit points equal to the summoner's healing surge
    value, defences the summoner's, speed 4. `c.summon` routes an `x10_`
    ref to `loader.spawn_associate`, which is handed the summoner the
    block derives from. `p16476` had the same `defect=` for the same
    reason and it came off at #766 with the same evidence.

    Why the note was believable: the extractor substituted **this row's
    own ref** into the summon sentence, because the creature is named
    after the power -- so the spec reads as though the card named nothing
    at all. `p16476`'s spec had the `x10_` ref in it; this one does not,
    and the block is in the table either way.

    Placed with no square, so `_free_square_near` picks one that is
    passable and empty -- the printed "an unoccupied square" -- rather
    than `at=c.origin`, which is a point the caster aimed at and may hold
    somebody.

    "It lacks actions of its own" is what a summon already is. The surge
    the drop costs and the minor action to dismiss are `p16031`'s
    arrangement, which prints the same two sentences: one watch, with
    `c.endable` hanging the dismissal on the same hold, so dismissing it
    also retires the clause about it falling.

    **Not `c.dismiss_companion`, and that would have been a live bug.**
    `spawn_associate` gives the creature no `Companion`, so `c.companion()`
    answers with whatever companion the character already had -- measured:
    it returned a different entity on a board where this row's summon was
    standing. The despawn names the entity this row made.
    """
    made = c.summon("x10_60")
    if not made:
        return

    def fell(ev: Dropped) -> None:
        if ev.actor == made and not c.spend_surge(on=c.me):
            c.flat(c.surge_value(of=c.me), on=c.me)

    watching = c.watch(Dropped, fell, until=When.ENCOUNTER)
    c.endable(watching, MINOR, then=lambda: c.world.despawn(made))


@power(
    "p16027", level=6, cls=X7_939, usage=DAILY, action=MINOR,
    reach=PERSONAL, target=SELF,
    keywords=[Keyword.ARCANE, Keyword.PRIMAL],
)
def p16027(c: Cast) -> None:
    """"Against creatures other than you" is a gate on the damage context's
    `target`, which is why this cannot be `c.grants_in` -- that carries a
    flat modifier and no condition."""
    aura = c.aura(3, until=When.EONT, sustain=MINOR)
    penalty = _best(c)

    def hold(who: int) -> list[Any]:
        if who not in c.enemies():
            return []
        return [
            c.penalty(
                "damage", penalty, on=who, until=When.EONT,
                when=lambda ctx: ctx.get("target") != c.me,
            )
        ]

    _while_in(c, aura, hold)
