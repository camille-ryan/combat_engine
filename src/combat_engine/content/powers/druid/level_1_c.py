"""Druid, level 1: the encounter attacks.

Two shapes here are new to the package.

**An area wall is not a `Range`.** `p14502` declares the printed ten squares
as its distance and lays the run of squares in the body, which is what
`cleric/level_9.py:p60` does; its targets are then found inside the wall and
struck one at a time with `c.strike(on=...)`, since a `target=` line cannot
name squares that do not exist until the body runs.

**Four rows print a build rider** -- and the premise this paragraph used
to rest on was false. It said `chargen.BUILDS["druid"]` has one build,
`standard`; it has **four** -- `f1s0`, `f1s1`, `f1s2`, `f1s3` -- and none
is named `standard`, so `c.build("standard")` answered False for every
druid ever dealt. #1349.

The "Constitution or Dexterity" fork is fixed (`forms.fork_mod`): the
legs encode it, `f1s0`/`f1s2` carrying Constitution and `f1s1`/`f1s3`
Dexterity. The riders that name a build **in words** are still left off each
of them rather than folded into the base line. The base line is what is
written; each docstring says which rider is missing, and the report lists
them.
"""

from __future__ import annotations

from combat_engine.engine import (
    AC,
    EACH_CREATURE,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    NO_TARGET,
    ONE_CREATURE,
    REF,
    STANDARD,
    WILL,
    WIS,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    CloseBurst,
    DamageRolled,
    DamageType,
    Keyword,
    Melee,
    Ranged,
    UpTo,
    When,
    Window,
    get,
    power,
    spread,
)
from combat_engine.engine.query import squares

from .forms import burns_at_end, hit_anybody, in_beast_form

PRIMAL_IMPLEMENT = [Keyword.PRIMAL, Keyword.IMPLEMENT]
BEAST_FORM = "you must be in beast form"


@power(
    "p14500",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.CLOSE],
    attack=Attack(WIS, vs=FORT),
)
def p14500(c: Cast) -> None:
    """The push is an Effect line, so it happens to a target the blast missed
    as well as to one it caught."""
    if c.strike():
        c.damage("1d8", c.wis_mod)
        c.prone()
    c.push(2)


@power(
    "p14501",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_OTHER,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.CLOSE],
    attack=Attack(WIS, vs=FORT),
)
def p14501(c: Cast) -> None:
    """"Lightly obscured for your enemies only" -- a dim zone with a side.

    Lightly obscured is partial concealment, which the light model carries
    as `obscured="dim"`: `query.light_concealment` grades dim at -2 and
    cancels it for whoever can see in that light. The **side** is the part
    a grade alone cannot say, and setting it unconditionally would conceal
    the caster's own allies from each other inside her fog. So the zone
    names who it obscures and `Zones.obscuring_for` answers per looker.

    Not `blocks_sight`: that is a wall nobody sees through, binary and
    symmetric, which is a different thing and the wrong one here.
    """
    if c.strike():
        c.damage("2d8", c.wis_mod)
    if not c.first:
        return
    area = c.area()
    if area:
        c.zone(area, label=c.ref, until=When.EONT,
               obscured="dim", obscured_for="enemies")


@power(
    "p14502",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.AREA, Keyword.POISON, Keyword.ZONE],
    attack=Attack(WIS, vs=FORT),
)
def p14502(c: Cast) -> None:
    """A wall of five squares, laid in the body; see the module note.

"Constitution or Dexterity modifier" is the guardian/predator
    fork, and `forms.fork_mod` asks the character's leg for it. It used
    to take the larger of the two on the ground that the class had no
    leg to ask; `BUILDS["druid"]` carries four. #1349.

    The poison it does is the ending-your-turn kind, which `c.burns`
    cannot say.
    """
    from .forms import fork_mod

    anchors = sorted(
        sq for sq in spread({c.here}, 10) if c.world.grid.inside(sq) and sq != c.here
    )
    anchor = c.choose(anchors, f"{c.ref}: where the wall stands")
    if anchor is None:
        return
    across, along = anchor[0] - c.here[0], anchor[1] - c.here[1]
    step = (1, 0) if abs(along) >= abs(across) else (0, 1)
    run = [(anchor[0] + step[0] * i, anchor[1] + step[1] * i) for i in range(-2, 3)]
    blades = [sq for sq in run if c.world.grid.inside(sq)]
    if not blades:
        return
    wall = c.zone(blades, label=c.ref, until=When.EONT)
    burns_at_end(c, wall, fork_mod(c), DamageType.POISON, until=When.EONT)
    c.note(f"{c.ref}: the wall's squares are lightly obscured, and there is no concealment here")
    for who in sorted(c.in_squares(blades)):
        if who == c.me:
            continue
        if c.strike(on=who):
            c.damage("1d10", c.wis_mod, dtype=DamageType.POISON, on=who)
            if c.may("slide the target", on=who, who=c.me):
                c.slide(1, on=who)


@power(
    "p2671",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=UpTo(2),
    keywords=[*PRIMAL_IMPLEMENT, Keyword.MELEE, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p2671(c: Cast) -> None:
    """"If at least one of the attacks hits" is read off the log: the body
    runs once per target against one `Cast` and a local cannot count across
    the calls.

    **The `cf:druid-f1s1` rider is written now, and this paragraph said
    the build did not exist.** It read *"is a build the class table does
    not have"*. `chargen.BUILDS["druid"]` carries four legs and the ETL
    already resolves each printed aspect to its own ref -- this card's
    rider line is `cf:druid-f1s1 : The number of squares you can shift
    equals your Dexterity modifier`. So the leg is askable by ref and
    needs no printed name. #1349.
    """
    landed = bool(c.strike())
    if landed:
        c.damage("1d10", c.wis_mod)
    if c.last and (landed or hit_anybody(c)):
        c.shift(c.dex_mod if c.build("f1s1") else 2)


@power(
    "p2688",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.RANGED, Keyword.CHARM,
              Keyword.PSYCHIC, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=WILL),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p2688(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.wis_mod, dtype=DamageType.PSYCHIC)
        c.pull(3)


@power(
    "p2790",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.MELEE, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p2790(c: Cast) -> None:
    """Half the druid's level, which is nothing at all at this one -- printed,
    and not an omission. **The `cf:druid-f1s0` rider adds Constitution to
    it and is written now** -- this said *"there is no such build"* and
    there are four. #1349.

    "Reduced to 0 hit points by this attack" is asked after the damage: a
    creature that is down is no longer bloodied, so the two halves of the
    printed sentence have to be asked in that order.
    """
    if not c.strike():
        return
    c.damage("1d12", c.wis_mod)
    victim = c.target
    from combat_engine.engine.query import alive

    felled = victim is not None and not alive(c.world, victim)
    extra = c.con_mod if c.build("f1s0") else 0
    if (felled or (victim is not None and c.bloodied(victim))) and (
            c.level // 2 + extra):
        c.temp_hp(c.level // 2 + extra, on=c.me)


@power(
    "p4866",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=AreaBurst(1, within=5),
    target=EACH_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.AREA, Keyword.POISON, Keyword.ZONE],
    attack=Attack(WIS, vs=REF),
)
def p4866(c: Cast) -> None:
    if c.strike():
        c.damage("1d10", c.wis_mod, dtype=DamageType.POISON)
    if not c.first:
        return
    area = c.area()
    if area:
        zone = c.zone(area, label=c.ref, until=When.EONT)
        burns_at_end(c, zone, 5, DamageType.POISON, until=When.EONT)


@power(
    "p4870",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_OTHER,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.CLOSE, Keyword.BEAST_FORM],
    attack=Attack(WIS, vs=REF),
    requires=in_beast_form,
    requires_text=BEAST_FORM,
)
def p4870(c: Cast) -> None:
    """"Half damage from the **next** attack that damages you" is one blow,
    not a duration, so it is a watch on the roll that spends itself. It is
    not `c.insubstantial`: that halves everything, including the burst this
    row is meant to leave out.

    **The `cf:druid-f1s2` rider is written now**, and it is the *whole*
    clause rather than the one blow: *"half damage from all melee attacks
    and ranged attacks until the end of your next turn"*. So on that leg
    the watch is not one-shot and the hold runs to `EONT`, which is why
    the spend latch is skipped rather than the watch being laid twice.
    This paragraph said the leg did not exist; there are four. #1349.
    """
    if c.strike():
        c.damage("2d6", c.wis_mod)
    if not c.first:
        return
    me = c.me
    # **The leg widens the clause from one blow to every blow**, so the
    # latch is simply not armed there: the printed sentence is *"half
    # damage from all melee attacks and ranged attacks until the end of
    # your next turn"*, and `until=When.EONT` below is already that
    # window. One watch, two readings.
    every = c.build("f1s2")
    spent: list[bool] = []

    def soften(ev: DamageRolled) -> None:
        if ev.target != me or ev.amount <= 0 or (spent and not every):
            return
        p = get(ev.detail)
        if p is None or p.reach.kind not in ("melee", "ranged"):
            return
        spent.append(True)
        ev.amount //= 2

    c.watch(
        DamageRolled, soften, until=When.EONT, window=Window.BEFORE,
        on=me, label=f"{c.ref} half",
    )


@power(
    "p5041",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.RANGED, Keyword.COLD],
    attack=Attack(WIS, vs=FORT),
)
def p5041(c: Cast) -> None:
    """The `cf:druid-f1s0` rider adds Constitution to the damage, and is
    written now: this said *"a build the class table does not have"* and
    `chargen.BUILDS["druid"]` has four. The ETL already resolves the
    printed aspect to its ref, so the leg is askable without its name.
    #1349."""
    if c.strike():
        c.damage("1d6", c.wis_mod + (c.con_mod if c.build("f1s0") else 0),
                 dtype=DamageType.COLD)
        c.immobilized()


@power(
    "p5042",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.AREA],
    attack=Attack(WIS, vs=REF),
)
def p5042(c: Cast) -> None:
    """The rough ground is per target -- "each square adjacent to the target"
    -- so it is laid once for each creature the burst catches rather than
    once for the burst."""
    if not c.strike():
        return
    c.damage("1d8", c.wis_mod)
    victim = c.target
    if victim is None:
        return
    c.zone(
        spread(squares(c.world, victim), 1),
        label=c.ref, until=When.EONT, difficult=True,
    )


@power(
    "p9637",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(5),
    target=UpTo(2, "any"),
    keywords=[*PRIMAL_IMPLEMENT, Keyword.CLOSE],
    attack=Attack(WIS, vs=REF),
)
def p9637(c: Cast) -> None:
    """"Marked by one of your allies" asks the relation per ally: `c.marked`
    answers for the caster unless told whose mark to look for."""
    if not c.strike():
        return
    c.damage("1d6", c.wis_mod)
    c.prone()
    victim = c.target
    if victim is not None and any(
        c.marked(on=victim, by=friend) for friend in c.allies()
    ):
        c.damage("1d6", on=victim)


@power(
    "p9640",
    level=1,
    cls="druid",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_OTHER,
    keywords=[*PRIMAL_IMPLEMENT, Keyword.CLOSE],
    attack=Attack(WIS, vs=FORT),
)
def p9640(c: Cast) -> None:
    """The `cf:druid-f1s1` rider makes the penalty `1 + Dexterity`, and is
    written now: this said *"a build the class table does not have"* and
    there are four. #1349."""
    if not c.strike():
        return
    c.damage("1d6", c.wis_mod)
    size = 1 + c.dex_mod if c.build("f1s1") else 2
    for d in (AC, FORT, REF, WILL):
        c.penalty(d, size, until=When.EONT)
