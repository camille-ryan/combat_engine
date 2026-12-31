"""Druid, level 6: the utilities, first half.

Three rows of this level are absent and all three want the same missing
thing in different words -- a row for wild shape to extend, an object to
step inside, a named row to hand back a use of. See the report.

**"+1 to Charisma attack rolls" is a gate on the row that is rolling**, read
off its printed attack line: the attack context carries the ref and nothing
else about which ability is being used.
"""

from __future__ import annotations

from collections.abc import Callable

from combat_engine.engine import (
    DAILY,
    EACH_ALLY,
    ENCOUNTER,
    FREE,
    MINOR,
    MOVE,
    PERSONAL,
    REACTION,
    SELF,
    STANDARD,
    WILL,
    YOU_OR_ONE_ALLY,
    Ability,
    Cast,
    CloseBurst,
    Event,
    Hit,
    Keyword,
    Melee,
    MoveEnd,
    Powers,
    Ranged,
    Trigger,
    When,
    World,
    power,
    spread,
)
from combat_engine.engine.query import distance_between, rolled_with, team
from combat_engine.engine.skills import SKILLS

from .forms import ends_with, in_beast_form

PRIMAL = [Keyword.PRIMAL]
BEAST_FORM = "you must be in beast form"


def _good_at(c: Cast, ability: Ability) -> None:
    """"Charisma attack rolls", and the checks that go by it, for whoever is touched."""
    who = c.target
    if who is None:
        return
    c.bonus("attack", 1, on=who, until=When.ENCOUNTER, kind="power",
            when=lambda ctx: rolled_with(c.world, who, ctx, ability))
    for skill, by in SKILLS.items():
        if by is ability:
            c.bonus(f"skill:{skill}", 2, on=who, until=When.ENCOUNTER, kind="power")
    c.bonus(f"ability:{ability.value}", 2, on=who, until=When.ENCOUNTER, kind="power")


def _ally_crit_within_10(world: World, me: int, ev: Event) -> bool:
    """An ally -- not you -- within 10 squares scored a critical hit."""
    who = getattr(ev, "attacker", None)
    if who is None or who == me or not getattr(ev, "critical", False):
        return False
    if team(world, who) is not team(world, me):
        return False
    return distance_between(world, me, who) <= 10


@power(
    "p10371",
    level=6,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*PRIMAL, Keyword.POLYMORPH],
)
def p10371(c: Cast) -> None:
    """A polymorph rather than a beast form, so it wears its own label and
    the beast form rows stay shut while it is on. Stealth is a check and
    nothing in this engine falls.
    """
    shape = c.form(modes={"climb": c.speed_of()}, until=When.ENCOUNTER, revert=FREE,
                   label=c.ref)
    ends_with(c, shape, c.cannot_attack(on=c.me, until=When.ENCOUNTER))
    c.note(f"{c.ref}: +5 to Stealth, and twenty feet off any fall")


@power(
    "p12834",
    level=6,
    cls="druid",
    usage=ENCOUNTER,
    action=REACTION,
    reach=CloseBurst(10),
    target=EACH_ALLY,
    keywords=[*PRIMAL, Keyword.BEAST_FORM],
    trigger="an ally in the burst scores a critical hit",
    on=Trigger(
        Hit, when=_ally_crit_within_10, text="an ally scores a critical hit"
    ),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p12834(c: Cast) -> None:
    """The critical is read off the event -- `Hit.critical` -- rather than
    asked about afterwards, which is too late to know."""
    c.temp_hp(5 + max(0, c.con_mod))


@power(
    "p13520",
    level=6,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=Melee(1),
    target=YOU_OR_ONE_ALLY,
    keywords=PRIMAL,
)
def p13520(c: Cast) -> None:
    _good_at(c, Ability.CHA)
    c.bonus(WILL, 1, until=When.ENCOUNTER, kind="power")


@power(
    "p13521",
    level=6,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=Melee(1),
    target=YOU_OR_ONE_ALLY,
    keywords=PRIMAL,
)
def p13521(c: Cast) -> None:
    c.low_light(on=c.target, until=When.ENCOUNTER)
    c.bonus(WILL, 1, until=When.ENCOUNTER, kind="power")
    for skill, ability in SKILLS.items():
        if ability is Ability.WIS:
            c.bonus(f"skill:{skill}", 2, on=c.target, until=When.ENCOUNTER, kind="power")
    c.bonus("ability:wis", 2, on=c.target, until=When.ENCOUNTER, kind="power")


@power(
    "p13522",
    level=6,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=Melee(1),
    target=YOU_OR_ONE_ALLY,
    keywords=PRIMAL,
)
def p13522(c: Cast) -> None:
    _good_at(c, Ability.INT)
    c.note(f"{c.ref}: training in one skill")


@power(
    "p14509",
    level=6,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=Melee(1),
    target=YOU_OR_ONE_ALLY,
    keywords=PRIMAL,
)
def p14509(c: Cast) -> None:
    who = c.target
    if who is None:
        return
    c.bonus("speed", 2, until=When.ENCOUNTER, kind="power")
    c.ignores_difficult(on=who, until=When.ENCOUNTER)


@power(
    "p16121",
    level=6,
    cls="druid",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(10),
    target=SELF,
    keywords=[*PRIMAL, Keyword.ELEMENTAL],
)
def p16121(c: Cast) -> None:
    """Six pillars, as conjurations: a conjuration occupies its square and
    nothing walks through it, which is what blocking terrain means here.

    Their defences and hit points have nowhere to go -- a conjuration is not
    a creature and cannot be attacked -- so neither has the rubble that a
    felled one would leave. The squares they stand in are the whole of what
    a board can say.
    """
    room = [
        sq
        for sq in spread({c.here}, 10)
        if c.world.grid.passable(sq)
        and c.world.grid.occupant(sq) is None
        and sq != c.here
    ]
    if not room:
        return
    # Ranked by what each square would pen in. With nobody playing, the
    # first option is the answer, and sorted plainly that is the low corner
    # of the board ten squares away.
    room.sort(key=lambda sq: (-len(c.in_squares(spread({sq}, 1), side="enemy")), sq))
    for where in room[:6]:
        c.conjure(where, label=c.ref, until=When.ENCOUNTER, sustain=None)
    c.note(f"{c.ref}: each pillar has 30 hit points, and nothing here can attack one")


@power(
    "p2730",
    level=6,
    cls="druid",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=YOU_OR_ONE_ALLY,
    keywords=PRIMAL,
)
def p2730(c: Cast) -> None:
    """"Until he or she moves" is the shorter of the two clocks and has to be
    watched for; `c.invisible` holds only the longer one."""
    who = c.target
    if who is None:
        return
    hidden = c.invisible(on=who, until=When.EONT)
    if hidden is None:
        return

    def stirred(ev: MoveEnd) -> None:
        if ev.actor == who and not hidden.ended:
            c.world.effects.end(hidden, "the target moved")

    c.watch(MoveEnd, stirred, until=When.EONT, on=c.me, once=True, label=c.ref)


@power(
    "p14508",
    level=6,
    cls="druid",
    usage=DAILY,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL,
)
def p14508(c: Cast) -> None:
    """The object is an adjacent blocking square. There are no objects in
    this engine, and a blocking square is what one leaves behind: a wall, a
    pillar, a boulder are all the same thing to the grid, all of them at
    least Medium, and no creature can be standing in one.

    The printed clause that cannot arise is "until the object is
    destroyed": terrain here is not attackable, so there is nothing the
    condition could ever become true of. The other two ways out are both
    held -- the encounter, and the minor action `c.merge` hangs on the
    effect.
    """
    c.merge()


def _expended(ref: str) -> Callable[[World, int], bool]:
    """"Requirement: your <ref> must be expended."""

    def check(world: World, eid: int) -> bool:
        powers = world.get(eid, Powers)
        return powers is not None and ref in powers.all and powers.times(ref) > 0

    return check


@power(
    "p14510",
    level=6,
    cls="druid",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PRIMAL],
    requires=_expended("p15852"),
    requires_text="the p15852 power must be expended",
)
def p14510(c: Cast) -> None:
    """Two clauses, two verbs. `c.recast` rather than `c.grant_row` for the
    second: the druid already has the row and what the line changes is what
    using it costs.

    The cheaper cost is held to the end of the encounter rather than to this
    turn, because p15852 is an encounter power -- the use handed back is the
    only one there is, and once it is spent again there is nothing for the
    discount to apply to."""
    c.restore_use("p15852")
    c.recast("p15852", action=FREE, until=When.ENCOUNTER)
