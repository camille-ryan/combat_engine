"""Warlock, level 10: utility. Four personal rows, no attack.

`p1328` is declared on `DamageRolled` rather than on the printed `Hit`, the
same seam `fighter/level_6.py` uses: the amount is on the event and mutable,
and the emitter reads it back once the window closes, so a reaction can
empty it. `targets_me` alone would also answer ongoing damage and a hazard,
and the line says "by an attack".

`p95` is the level's polymorph. "Can't take standard actions" is
`Condition.SHAPED`, the one card in the table that means exactly that, and
`revert=MINOR` is the printed way out.

`p1296` is a message carried a hundred miles and brought back. The board has
no distance like that and no conversation, so it is declared inert.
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
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    WILL,
    Cast,
    CloseBurst,
    Condition,
    DamageType,
    Dropped,
    Effect,
    Event,
    Healed,
    Hit,
    Keyword,
    Miss,
    Mod,
    Movement,
    Ranged,
    Trigger,
    TurnStart,
    When,
    World,
    ZoneEntered,
    by_me,
    cursed_by_me,
    distance,
    get,
    power,
    spread,
    targets_me,
)
from combat_engine.engine.events import DamageRolled, MoveEnd, SurgeSpent, ZoneExited
from combat_engine.engine.query import distance_between, team
from combat_engine.engine.types import Light

ARCANE = [Keyword.ARCANE]

_HURT_BY_AN_ATTACK = "you are hit and damaged by an attack"
_MISSED_ME = "an enemy misses you with an attack"
_I_MISSED = "you miss an enemy with an attack"
_ALLY_SPENDS_A_SURGE = "an ally within 10 squares spends a healing surge"
_AN_ALLY_HEALS_ME = "an ally grants you the use of a healing surge"
_CURSED_DROPS = "an enemy you have cursed drops to 0 hit points or fewer"


def _attack_damaged_me(world: World, me: int, ev: Event) -> bool:
    """Damage aimed at me that a declared row dealt."""
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "amount", 0) > 0
        and get(getattr(ev, "detail", "")) is not None
    )


def _ally_surge_near(world: World, me: int, ev: Event) -> bool:
    who = getattr(ev, "actor", None)
    return (
        who is not None
        and who != me
        and team(world, who) is team(world, me)
        and distance_between(world, who, me) <= 10
    )


def _ally_healed_me(world: World, me: int, ev: Event) -> bool:
    source = getattr(ev, "source", None)
    return (
        getattr(ev, "target", None) == me
        and source is not None
        and source != me
        and getattr(ev, "amount", 0) > 0
    )


@power(
    "p1296",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(100),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.CONJURATION],
    out_of_combat=True,
)
def p1296(c: Cast) -> None:
    c.note("p1296: a spoken message delivered far off, and the reply brought back")


@power(
    "p1328",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    trigger=_HURT_BY_AN_ATTACK,
    on=Trigger(DamageRolled, when=_attack_damaged_me, text=_HURT_BY_AN_ATTACK),
)
def p1328(c: Cast) -> None:
    ev = c.trigger
    if ev is None:
        return
    spared = c.spare_damage(ev=ev)
    c.note(f"p1328: {spared} damage comes to nothing")


@power(
    "p662",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.TELEPORTATION],
)
def p662(c: Cast) -> None:
    """"You do not need line of sight" needs no saying: `c.teleport` offers
    every square within range that the warlock would fit in, and checks
    nothing about seeing it. "If you attempt to teleport to a space you
    can't occupy, you don't move" is the same filter from the other side."""
    c.teleport(6)


@power(
    "p95",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.POLYMORPH],
)
def p95(c: Cast) -> None:
    """"Until the end of the encounter or for 5 minutes" is one duration on
    this board: the encounter is the only clock there is."""
    c.form(
        conditions=(Condition.INSUBSTANTIAL, Condition.SHAPED),
        modes={"fly": 6},
        until=When.ENCOUNTER,
        revert=MINOR,
        label=c.ref,
    )


@power(
    "p10385",
    level=10,
    cls="warlock",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(10),
    target=ONE_ALLY,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.TELEPORTATION],
)
def p10385(c: Cast) -> None:
    # The infernal rider is concealment, which the board does not model.
    friend = c.target
    if friend is None:
        return
    c.flat(c.level // 2, dtype=DamageType.FIRE, on=friend)
    c.teleport(5, who=friend)


@power(
    "p12896",
    level=10,
    cls="warlock",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    trigger=_MISSED_ME,
    on=Trigger(Miss, when=targets_me, text=_MISSED_ME),
)
def p12896(c: Cast) -> None:
    """The flight is a granted mode and an ordinary move: `mode_of` picks the
    way a creature travels and nothing forces it into the air, so what is
    guaranteed here is the speed and the insubstantiality, not the altitude.
    """
    pace = c.speed_of()
    c.mode("fly", pace, on=c.me, until=When.EOT)
    c.insubstantial(on=c.me, until=When.EOT)
    c.move(pace)
    foe = getattr(c.trigger, "attacker", None)
    if foe is not None:
        c.curse(on=foe)


@power(
    "p13650",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def p13650(c: Cast) -> None:
    """The secondary is `p13650b`, so all this leaves is the hold its
    Requirement reads. `Encounter.can_spend` is what keeps it to once a
    round, which is what an immediate action costs however at-will it is.

    **`Keyword.TELEPORTATION` came off.** This card prints `Arcane`
    alone and this body teleports nobody -- it lays a hold. The
    teleport is `p13650b`, whose own card prints
    `Arcane, Teleportation`. #590.
    """
    c.effect(c.ref, until=When.ENCOUNTER, on=c.me)


@power(
    "p13652",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(1),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.ZONE],
)
def p13652(c: Cast) -> None:
    """**"For all creatures except you" is written now.** The old note said
    a zone "blocks sight for everybody or for nobody"; `c.zone(exempt=)` is
    who the sight-blocking does not apply to, and its docstring calls this
    the common case -- "`exempt={c.me}` for the eight cards printing a
    cloud that blinds everybody except the creature that made it". #1341,
    and the same fix `p13804` took.

    The darkvision stays unwritten and the old note's reason for it
    stands: with the warlock exempt there is nothing left for it to see
    through. It is the printed redundancy, not a dropped clause -- the
    card grants darkvision so that "except you" works, and `exempt` is
    that sentence said directly.
    """
    area = c.area()
    if area:
        c.zone(
            area, label=c.ref, until=When.SUSTAIN, blocks_sight=True,
            exempt={c.me}, sustain=MINOR,
        )


@power(
    "p13653",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
)
def p13653(c: Cast) -> None:
    """The reach is read off the row that hit, because a damage context
    carries no such thing."""
    c.mode("fly", 6, on=c.me, until=When.ENCOUNTER)

    def sting(ev: Hit) -> None:
        if ev.target != c.me:
            return
        p = get(ev.power)
        if p is not None and p.reach.kind == "melee":
            c.flat(5, on=ev.attacker)

    c.watch(Hit, sting, until=When.ENCOUNTER)


@power(
    "p13888",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.TELEPORTATION, Keyword.SHADOW],
)
def p13888(c: Cast) -> None:
    """The way out is `drop_cost`, and what follows it hangs on `on_end`.

    Going unseen is `c.hide` rather than `c.invisible`: the printed line ends
    it on the next attack roll as well as on a clock, and being hidden is
    the state that attacking breaks.
    """

    def slip() -> None:
        c.teleport(5)
        c.hide(until=When.EONT)

    c.condition(
        on=c.me, until=When.ENCOUNTER,
        mods=[
            (c.me, Mod(what=d.value, value=2, kind="power", label=c.ref))
            for d in (AC, FORT, REF, WILL)
        ],
        drop_cost=MINOR,
        on_end=[slip],
    )
    c.note(f"{c.ref}: a +2 power bonus to going unnoticed, which nothing rolls")


@power(
    "p13957",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*ARCANE, Keyword.SHADOW],
)
def p13957(c: Cast) -> None:
    """"A move of at least 3 squares" is measured from where the turn began.

    `MoveEnd` says where the creature stopped and not how far it came, so
    the mark is reset at the start of each turn and again every time the
    offer is taken -- which is what makes a second move on the same turn
    have to cover the ground again.
    """
    mark = {"at": c.here}

    def began(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor == c.me:
            mark["at"] = c.here

    def stepped(ev: MoveEnd) -> None:
        if ev.actor != c.me or c.turn_of() != c.me:
            return
        if distance(ev.at, mark["at"]) >= 3 and c.may("fade", who=c.me):
            c.insubstantial(on=c.me, until=When.SONT)
            mark["at"] = ev.at

    c.watch(TurnStart, began, until=When.ENCOUNTER)
    c.watch(MoveEnd, stepped, until=When.ENCOUNTER)


@power(
    "p16266",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(3),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.ZONE, Keyword.ELEMENTAL],
)
def p16266(c: Cast) -> None:
    """The longer shift is laid while you stand in the zone, and ends in it. A
    swimmer is exempt, which is a question about `Movement.modes` rather than about
    how it happens to be travelling.
    """
    area = c.area()
    if not area:
        return
    mist = c.zone(area, label=c.ref, until=When.SUSTAIN, sustain=MINOR, obscured=Light.DIM)
    at_home: list[Effect | None] = []

    def settle() -> None:
        if not at_home and c.me in c.world.zones.occupants(mist):
            at_home.append(c.grant_action("shift", MOVE, squares_=3, in_zone=mist, on=c.me,
                                          until=When.ENCOUNTER))

    def gone(ev: ZoneExited) -> None:
        if ev.zone == mist and ev.actor == c.me and at_home:
            c.world.effects.end(at_home.pop(), "left the zone")

    settle()
    c.watch(ZoneExited, gone, until=When.ENCOUNTER)

    def clings(who: int) -> None:
        swim = c.world.get(who, Movement)
        if swim is not None and swim.modes.get("swim"):
            return
        c.slowed(on=who, until=When.SOTNT)

    for foe in c.in_squares(c.zone_area(mist), side="enemy"):
        clings(foe)

    def entered(ev: ZoneEntered) -> None:
        if ev.zone != mist:
            return
        settle()
        if ev.actor in c.enemies():
            clings(ev.actor)

    def began(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor in c.enemies() and ev.actor in c.world.zones.occupants(mist):
            clings(ev.actor)

    c.watch(ZoneEntered, entered, until=When.ENCOUNTER)
    c.watch(TurnStart, began, until=When.ENCOUNTER)


@power(
    "p4120",
    level=10,
    cls="warlock",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    trigger=_HURT_BY_AN_ATTACK,
    on=Trigger(DamageRolled, when=_attack_damaged_me, text=_HURT_BY_AN_ATTACK),
)
def p4120(c: Cast) -> None:
    """The same seam `p1328` uses: the amount rides the event and is still
    mutable, so the blow is emptied and half of it comes back slowly."""
    ev = c.trigger
    if ev is None:
        return
    spared = getattr(ev, "amount", 0)
    if spared <= 0:
        return
    ev.amount = 0
    c.ongoing(
        max(1, spared // 2), getattr(ev, "dtype", DamageType.UNTYPED), on=c.me
    )


@power(
    "p4125",
    level=10,
    cls="warlock",
    usage=ENCOUNTER,
    action=FREE,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=ARCANE,
    trigger=_I_MISSED,
    on=Trigger(Miss, when=by_me, text=_I_MISSED, creature=True),
)
def p4125(c: Cast) -> None:
    """The one that was missed, off the event -- the header's target line is
    what the card prints and the dispatcher aims this wherever it likes."""
    foe = getattr(c.trigger, "target", None) or c.target
    if foe is not None:
        c.penalty("save", 5, on=foe, until=When.EONT)


@power(
    "p4126",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.HEALING],
    trigger=_ALLY_SPENDS_A_SURGE,
    on=Trigger(SurgeSpent, when=_ally_surge_near, text=_ALLY_SPENDS_A_SURGE),
)
def p4126(c: Cast) -> None:
    """"The amount the triggering ally regains" is that ally's surge value:
    `SurgeSpent` carries who spent it and how many are left, not what it
    healed, and a surge is a quarter of a maximum either way."""
    who = getattr(c.trigger, "actor", None)
    c.heal(c.surge_value(of=who) if who is not None else c.surge_value(), on=c.me)


@power(
    "p4288",
    level=10,
    cls="warlock",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=Ranged(10),
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
    trigger=_AN_ALLY_HEALS_ME,
    on=Trigger(Healed, when=_ally_healed_me, text=_AN_ALLY_HEALS_ME),
)
def p4288(c: Cast) -> None:
    """Both halves are written: the extra surge-worth of hit points, and
    the drawback that pays for it.

    **The old note's diagnosis was right and its count was wrong, which is
    what made this a field rather than an edit.** The near miss it named is
    real -- `Health.dies_at_zero` sits one line above, so a per-creature
    death rule is a shape this component already has -- but it said the
    literal `3` was read "in `Cast`, in the one place that reads it, and
    nothing else in `engine/` reads the field at all". `turns._death_save`
    reads it too, and that is the read that **kills**; `Cast` only caps the
    counter. A threshold honoured by the cap and not by the killer would
    have left this row's whole drawback inert while reporting finished.

    Both engine readers take it from `Health.dies_at_failures` now, so this
    is `c.dies_at_failures(2)`. `items/implement_d.py` keeps its own literal
    deliberately: that 3 is a limit printed on that item rather than the
    death rule, and moving it with this field would retune the card.

    `When.ENCOUNTER` is the printed "until the end of the encounter", and
    the hold restores whatever the threshold was rather than the default 3
    -- two such holds must not have the inner one hand back print.
    """
    c.heal(c.surge_value(), on=c.me)
    c.dies_at_failures(2, on=c.me, until=When.ENCOUNTER)


@power(
    "p5922",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
)
def p5922(c: Cast) -> None:
    step = max(1, c.int_mod)
    c.bonus("speed", step, on=c.me, until=When.ENCOUNTER)
    c.bonus("save", step, on=c.me, until=When.ENCOUNTER)


@power(
    "p6956",
    level=10,
    cls="warlock",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.NECROTIC],
    trigger=_CURSED_DROPS,
    on=Trigger(Dropped, when=cursed_by_me, text=_CURSED_DROPS),
)
def p6956(c: Cast) -> None:
    """The standing effect begins now; the drop that armed it is the trigger
    and is not paid out twice."""

    def wash(ev: Dropped) -> None:
        if not c.cursed(ev.actor):
            return
        for foe in c.within(1, of=ev.actor, side="enemy"):
            if foe != ev.actor:
                c.flat(10, dtype=DamageType.NECROTIC, on=foe)

    c.watch(Dropped, wash, until=When.ENCOUNTER)


@power(
    "p7404",
    level=10,
    cls="warlock",
    usage=AT_WILL,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.TELEPORTATION],
)
def p7404(c: Cast) -> None:
    c.teleport(1)


def _apart(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


@power(
    "p13887",
    level=10,
    cls="warlock",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.SHADOW, Keyword.TELEPORTATION],
)
def p13887(c: Cast) -> None:
    """*"Until the end of your next turn, the two squares are considered to
    be adjacent to each other for the purpose of movement or making melee
    attacks."*

    **Both halves are written, and this row's marker was stale.** It said
    `c.link` is read by `movement.reachable` *"and by nothing else, so ...
    no melee reach is measured through them"*. That was true when written
    and `query.adjacent` reads links now -- its own docstring records the
    melee half having been *"silently dropped"* and closes it, for the
    cost of one `dict.get` on a mapping that is empty in every fight where
    nobody has made a link.

    So the printed sentence is covered end to end: `movement.reachable`
    walks it and `query.adjacent` measures melee through it. `c.link`'s own
    docstring still carries the old claim and is corrected with this.

    Not a burst or a line of effect, which the card does not mention: those
    go through `grid.line_of_effect` and `dsl.spread`, neither of which
    consults links, and widening them would be a rule no page prints.

    The options are ordered furthest-first, because a headless fight takes
    the first of them and two squares picked by grid order would be
    neighbours -- a rift joining a square to the one beside it.
    """
    here = c.here
    if here is None:
        return
    room = [sq for sq in spread({here}, 5) if c.world.grid.passable(sq)]
    if len(room) < 2:
        return
    room.sort(key=lambda sq: (-_apart(here, sq), sq))
    first = c.choose(room, f"{c.ref}: one end of the rift")
    if first is None:
        return
    rest = sorted((sq for sq in room if sq != first), key=lambda sq: (-_apart(first, sq), sq))
    second = c.choose(rest, f"{c.ref}: the other end")
    if second is not None:
        c.link(first, second, until=When.EONT)
