"""Ranger, level 2.

Three immediate reactions, each answering something the bus emits and each
declaring its printed Trigger line with `on=` rather than only quoting it.
The third of them rerolls an ally's skill check, which is a real event --
though two clauses of its Trigger line are not askable; see the row.

The later rows are the utilities from the books after the first. Ten of that
level's rows are gated on owning a particular beast companion, which this
engine has no notion of at all, and are absent rather than approximated --
see `level_1_b.py`'s docstring.

Two of them print "No Action" and a Trigger. There is an `ActionType.NONE`,
but `triggers.WINDOW_OF` does not map it to a bus window, so a row declared
with it is never offered; `FREE` is the nearest thing that dispatches and it
costs nothing, which is what "no action" means.
"""

from __future__ import annotations

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    WILL,
    YOU_AND_EACH_ALLY,
    AreaBurst,
    Cast,
    CloseBurst,
    Gear,
    Keyword,
    Melee,
    Ranged,
    Relation,
    When,
    World,
    distance,
    power,
)
from combat_engine.engine.events import (
    ForcedMove,
    Hit,
    InitiativeRolled,
    Miss,
    SkillCheck,
)
from combat_engine.engine.query import allies, enemies, flanked_by
from combat_engine.engine.query import squares as squares_of
from combat_engine.engine.triggers import (
    Trigger,
    about_me,
    ally_within,
    both,
    by_melee,
    targets_me,
)

MARTIAL = [Keyword.MARTIAL]
MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]
PRIMAL = [Keyword.PRIMAL]
PRIMAL_ZONE = [Keyword.PRIMAL, Keyword.ZONE]

_DAMAGED_BY_MELEE = "an enemy damages you with a melee attack"
_MISSED_BY_MELEE = "an enemy misses you with a melee attack"
_ROLLED_INITIATIVE = "you roll initiative"
_SHOVED = "you are pushed, pulled or slid"
_HIT_A_MARK = "you hit an enemy an ally has marked, with a melee attack"
_ALLY_CHECKS = "an ally you can see or hear makes a check you are trained for"


def _has_ranged(world: World, eid: int) -> bool:
    gear = world.get(eid, Gear)
    return gear is not None and gear.ranged is not None


def _is_flanking(world: World, eid: int) -> bool:
    """"You must be flanking an enemy." """
    return any(flanked_by(world, foe, eid) for foe in enemies(world, eid))


def _hit_an_allys_mark(world: World, me: int, ev: Hit) -> bool:
    """"You hit a target with a melee attack and the target is marked by an
    ally." The mark is a relation and names who laid it, so "by an ally" is
    asked of each of them rather than of the condition."""
    if getattr(ev, "attacker", None) != me or not by_melee(world, me, ev):
        return False
    victim = getattr(ev, "target", None)
    if victim is None:
        return False
    return any(
        world.relations.holds(Relation.MARKED_BY, mate, victim)
        for mate in allies(world, me)
    )


def _step_clear(c: Cast, squares_: int) -> None:
    """Shift, ending somewhere adjacent to no enemy at all.

    "Must not end the shift adjacent to any enemy" is a condition on the
    square, and `c.shift` hands the choice to the mover's decider, which
    knows nothing about it.
    """
    if squares_ <= 0:
        return
    held = {sq for foe in c.enemies() for sq in squares_of(c.world, foe)}
    away = sorted(
        s
        for s in c.world.reachable_squares(c.me, squares_)
        if not any(distance(s, at) <= 1 for at in held)
    )
    if away:
        c.shift(squares_, to=away[0])


def _second_wind(c: Cast) -> None:
    """"You can use your second wind."

    `c.second_wind` is the one implementation now; this used to spell it
    out again to match `actions.perform`, and so did two other helpers.
    """
    c.second_wind()


@power(
    "p749",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_DAMAGED_BY_MELEE,
    on=Trigger(Hit, when=both(targets_me, by_melee), text=_DAMAGED_BY_MELEE),
)
def p749(c: Cast) -> None:
    """Hung off the melee hit rather than off the damage it deals.

    `DamageApplied` carries no power, so `by_melee` -- which looks the reach
    up off the power -- cannot read it. `Hit` is the nearest event that
    knows the attack was a melee one, and the two differ only for a hit that
    happens to deal nothing.
    """
    c.shift(c.wis_mod)
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, on=c.me, until=When.EONT, kind="power")


@power(
    "p923",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    trigger=_MISSED_BY_MELEE,
    on=Trigger(Miss, when=both(targets_me, by_melee), text=_MISSED_BY_MELEE),
)
def p923(c: Cast) -> None:
    """**The slide's destination is written now.** The old note said
    `c.slide` "takes no `to`, and an anchor does nothing to a slide". It
    takes `to`, `anchor` **and** `toward`, and `toward` "names a creature
    to slide somebody at" -- which is "into a square adjacent to you"
    exactly. Its own docstring records why rows kept getting this wrong:
    the verb was missed when the other movement verbs were given a
    destination bias, so rows that slide a creature *at* something were
    sliding it away. #1341.

    The three squares and the advantage afterwards were already as printed.
    """
    c.slide(3, toward=c.me)
    c.grants_advantage()


@power(
    "p922",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=REACTION,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=MARTIAL,
    trigger=_ALLY_CHECKS,
    on=Trigger(SkillCheck, ally_within(5), _ALLY_CHECKS),
)
def p922(c: Cast) -> None:
    """Two clauses of the printed Trigger go unasked, and both widen it.

    **"A skill in which you're trained."** `engine/skills.py` has no
    training model at all -- no class carries a skill list -- so there is
    nothing to compare the ally's skill against.

    **"You can see or hear."** Sight is answerable and hearing is not, so
    gating on sight alone would refuse the half of the line the engine
    cannot check rather than the half it can.
    """
    c.reroll_check(bonus=c.wis_mod)


@power(
    "p10605",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_ROLLED_INITIATIVE,
    on=Trigger(InitiativeRolled, when=about_me, text=_ROLLED_INITIATIVE),
)
def p10605(c: Cast) -> None:
    """All three clauses play.

    **The initiative bonus is written and the marker's premise was false.**
    It said *"the roll has already been made and placed in the order by the
    time the event carrying it is announced, and nothing re-reads a modifier
    afterwards"* -- the first half is true and the conclusion is not.
    `c.initiative` hands the amount to `Encounter.adjust_initiative`, which
    **moves the creature in the order**, so a bonus laid after the roll is
    the only thing the number is for. `p9329` in this tree does exactly
    this, and `lint.py`'s `UNREAD_MODIFIER_KEYS` already names
    `c.initiative(amount, on=)` as the replacement for the unread
    `"initiative"` modifier key -- which is the mistake the marker was
    avoiding and not the one it described.

    So `c.bonus("initiative", 2)` would have been the trap; the verb is
    not.

    "Until it is no longer your quarry" is the rest of the fight, which is
    what `c.quarry` holds for.
    """
    c.initiative(2, on=c.me)
    foe = c.choose(c.enemies(), "p10605: which enemy is named quarry")
    if foe is None:
        return
    c.quarry(on=foe)
    c.bonus(
        "attack",
        2,
        on=c.me,
        until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("target") == foe, kind="power")


@power(
    "p10606",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL, Keyword.HEALING],
)
def p10606(c: Cast) -> None:
    _step_clear(c, max(0, c.wis_mod))
    if c.may("take a second wind", who=c.me):
        _second_wind(c)


@power(
    "p10607",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
)
def p10607(c: Cast) -> None:
    """The gate is re-asked every time a defence is read, so stepping out of
    the rough ground drops the bonus and stepping back in restores it --
    which is what "while you occupy" says."""
    for defence in (AC, FORT, REF, WILL):
        c.bonus(
            defence,
            4,
            on=c.me,
            until=When.EONT,
            when=lambda ctx: c.here in c.world.difficult(c.me), kind="power")


@power(
    "p10699",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL_WEAPON,
    requires=_has_ranged,
    requires_text="needs a bow or a crossbow",
)
def p10699(c: Cast) -> None:
    """Five squares of wall become easier to climb, by twice Dexterity.

    The marker was re-pointed twice and the second pointing was right: a
    **climb DC painted on a square**. `Grid` held terrain, cover and light
    and nothing about how hard a surface is to go up, so there was no
    number to reduce and no square to reduce it on. `Grid.climb_dc` is
    that number and `movement.climbs` is what rolls against it. `#1300`.

    "Choose 5 contiguous squares of a vertical surface within your weapon
    range that you can see" is three narrowings and each is asked:
    `query.sight_squares` for what can be seen, the weapon's own range for
    how far, and `Grid.climb_dc` for what is a vertical surface at all --
    `c.climb_dc` quietly ignores a square that is not one, which is why
    the count it returns is worth reading back.

    Contiguity is taken along the surface rather than checked after the
    fact: the squares are walked outward from the nearest one, so five
    squares of two different walls cannot be picked. A surface shorter
    than five squares gives fewer, which the printed line does not forbid
    and the engine should not invent a rule about."""
    from combat_engine.engine.grid import distance
    from combat_engine.engine.query import sight_squares

    bow = c.world.need(c.me, Gear).ranged
    if bow is None or bow.ranged is None:
        return
    # **The long range**, which is what "within your weapon range" names: a
    # printed "range 15/30" reaches 30, and the short number is only where
    # the attack penalty starts. Nothing is being attacked here.
    far = bow.ranged[1]
    eyes = sight_squares(c.world, c.me)
    grid = c.world.grid
    surface = [
        sq
        for sq in grid.climb_dc
        if any(distance(src, sq) <= far and grid.line_of_effect(src, sq)
               for src in eyes)
    ]
    if not surface:
        return
    # Nearest first, then outward **along the surface**, so the five are
    # contiguous by construction rather than filtered for it afterwards.
    # Four-way, because a wall that turns a corner diagonally is two walls.
    start = min(surface, key=lambda sq: min(distance(src, sq) for src in eyes))
    reachable = set(surface)
    picked: list[tuple[int, int]] = []
    queue = [start]
    while queue and len(picked) < 5:
        here = queue.pop(0)
        if here not in reachable:
            continue
        reachable.discard(here)
        picked.append(here)
        x, y = here
        queue.extend(
            sq for sq in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
            if sq in reachable
        )
    moved = c.climb_dc(-2 * c.dex_mod, picked, until=When.ENCOUNTER)
    c.note(
        f"{c.ref}: {moved} square(s) of surface are {2 * c.dex_mod} easier to"
        " climb until the end of the encounter"
    )


@power(
    "p13598",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=AreaBurst(2, 10),
    target=NO_TARGET,
    keywords=PRIMAL_ZONE,
)
def p13598(c: Cast) -> None:
    """Difficult *for your enemies*: the zone's rough going is labelled with
    this row's ref, and everybody on the ranger's side is excused that one
    label. `world.difficult(for_=)` reads exactly that exemption.

    The second sentence is written too. The old note had the diagnosis
    right twice over: the charge *is* distinguishable -- `movement.
    PRICED_KINDS` holds `"charge"` beside `"walk"` and the costing path
    has been handed `kind="charge"` since `#301` -- and what was missing
    was on the **zone**, which could be difficult, hindering, sight-
    blocking or exempting and could not refuse one kind of move.
    `closed_to={"charge"}` is that refusal.

    **A refusal and not a price, which the card settles.** The zone is
    already difficult for these same enemies, and a charge could simply
    pay that; the printed sentence says its movement *cannot include* the
    square, so an enemy with twelve squares in hand must still go round.
    `extra_cost=` would have read as the same clause and played as a
    surchargeable one.

    **Not `c.may_enter`**, which is the mover's permission: it is granted
    per creature and cannot name a kind of move, so it would have barred
    the walk as well.
    """
    c.zone(
        c.area(), until=When.ENCOUNTER, difficult=c.ref, label=c.ref,
        closed_to={"charge"}, closed_to_for="enemies",
    )
    for friend in (c.me, *c.allies()):
        c.ignores_difficult(c.ref, on=friend, until=When.ENCOUNTER)


@power(
    "p13599",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=AreaBurst(1, 10),
    target=NO_TARGET,
    keywords=PRIMAL_ZONE,
)
def p13599(c: Cast) -> None:
    """**Both halves are written now, and neither needed anything built.**

    "Heavily obscured **to your enemies**" is one-sided and `blocks_sight`
    is not -- the old note had that exactly right, and then dropped the
    clause. `c.zone` takes `obscured=` with `obscured_for=`, whose own
    docstring says "four cards print" this and names the sided reading:
    the owner's side sees through it. So the ranger keeps his sight, which
    is the whole point of the printed line.

    The Move Action is the second half. The old note said "nothing moves a
    zone once it is placed"; `"move_zone"` has been in `actions.GRANTABLE`
    and read by the action menu all along. #1342.
    """
    c.zone(c.area(), until=When.ENCOUNTER, label=c.ref,
           obscured="dark", obscured_for="enemies")
    c.grant_action("move_zone", MOVE, squares_=5, on=c.me,
                   until=When.ENCOUNTER)


@power(
    "p13623",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL,
)
def p13623(c: Cast) -> None:
    c.resist(max(1, c.wis_mod), on=c.me, until=When.ENCOUNTER)


@power(
    "p13624",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL,
)
def p13624(c: Cast) -> None:
    """The speed only. `actions.legal` offers a shift from a ring fixed at
    one square and nothing reads a modifier there, so the extra square has
    no number to raise -- the same gap `level_10.py`'s `p926` reports."""
    c.bonus("speed", 2, on=c.me, until=When.ENCOUNTER, kind="power")


@power(
    "p13625",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(5),
    target=YOU_AND_EACH_ALLY,
    keywords=PRIMAL,
)
def p13625(c: Cast) -> None:
    """`YOU_AND_EACH_ALLY` is the caster and the allies together, which is
    "you and each ally" exactly."""
    c.ignores_difficult(on=c.target, until=When.ENCOUNTER)
    c.bonus("speed", 2, on=c.target, until=When.ENCOUNTER, kind="power")


@power(
    "p4379",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    requires=_is_flanking,
    requires_text="needs to be flanking an enemy",
)
def p4379(c: Cast) -> None:
    """Combat advantage held for a duration, rather than the board's own
    answer: flanking ends the moment the ally steps away and this does not,
    which is the whole point of the row."""
    flanked = [foe for foe in c.enemies() if flanked_by(c.world, foe, c.me)]
    who = c.choose(flanked, "p4379: which flanked enemy") if flanked else None
    if who is not None:
        c.grants_advantage(on=who, to=c.me, until=When.EONT)


@power(
    "p4380",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_HIT_A_MARK,
    on=Trigger(Hit, when=_hit_an_allys_mark, text=_HIT_A_MARK, creature=True),
)
def p4380(c: Cast) -> None:
    c.shift(1)
    foe = getattr(c.trigger, "target", None)
    for defence in (AC, FORT, REF, WILL):
        c.bonus(
            defence,
            2,
            on=c.me,
            until=When.EONT,
            when=lambda ctx, f=foe: f is None or ctx.get("attacker") == f, kind="power")


@power(
    "p9348",
    level=2,
    cls="ranger",
    usage=AT_WILL,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger=_SHOVED,
    on=Trigger(ForcedMove, when=targets_me, text=_SHOVED),
)
def p9348(c: Cast) -> None:
    """`ForcedMove` is one of the five cancellable events, so "you negate
    the forced movement" is `c.cancel()` and not a shove back.

    The spec prints no usage word for this row. Nothing limits it, so it is
    at-will; the once-per-round budget on an immediate action is what stops
    it answering every shove in a turn.
    """
    c.cancel()
    c.bonus(
        "attack",
        2,
        on=c.me,
        until=When.EONT,
        once=True,
        when=lambda ctx: not ctx.get("ranged", False),
    )
