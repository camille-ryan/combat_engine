"""Sorcerer, level 9: dailies.

**"First Failed Saving Throw"** is `escalate`, which runs on the first
failed save and on no other -- p2383 chains three targets through it.

**A conjuration's bite** is a hand-written `TurnStart` watch rather than
`c.conjure(burn=...)`: the printed line catches a creature *starting* its
turn beside the thing, and `c.burns` also bites on arrival. `c.adjacent_to`
asks the question of a conjuration, which `c.adjacent` cannot.

One row of this level is left out; see the report and `docs/blocked.json`.
"""

from __future__ import annotations

from combat_engine.engine import (
    AC,
    CHA,
    DAILY,
    EACH_CREATURE,
    EACH_ENEMY,
    EACH_OTHER,
    FORT,
    FREE,
    MOVE,
    ONE_CREATURE,
    REF,
    STANDARD,
    WILL,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    CloseBurst,
    DamageType,
    Effect,
    Keyword,
    Ranged,
    TurnStart,
    UpTo,
    When,
    Window,
    power,
)
from combat_engine.engine.components import Conjuration
from combat_engine.engine.events import MoveEnd, OpportunityWindow
from combat_engine.engine.query import distance_between

from . import has_familiar, wild_even
from .knives import dagger

ARCANE_IMPLEMENT = [Keyword.ARCANE, Keyword.IMPLEMENT]


@power(
    "p13430",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_ENEMY,
    keywords=[Keyword.ARCANE, Keyword.WEAPON, Keyword.FORCE],
    attack=Attack(CHA, vs=AC),
    requires=dagger,
    requires_text="needs a dagger",
)
def p13430(c: Cast) -> None:
    """"If only one target was in the blast" is a question about the target
    list, not about how many were hit."""
    alone = len(c.targets) == 1
    if c.strike():
        c.damage(c.w(2), c.cha_mod, dtype=DamageType.FORCE)
        if alone:
            c.damage(c.w(3), dtype=DamageType.FORCE)
    else:
        c.half_damage(c.w(2), c.cha_mod, dtype=DamageType.FORCE)


@power(
    "p2383",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.LIGHTNING],
    attack=Attack(CHA, vs=REF),
)
def p2383(c: Cast) -> None:
    """Two links, and they are measured from different places: the secondary
    is "within 5 squares of **you**", the tertiary "within 5 squares of the
    secondary target". Each is hung on the one before with `escalate`, which
    runs on the first failed save and no other.
    """

    def tertiary(second: int) -> object:
        def worse(_eff: Effect) -> None:
            pool = sorted(
                f for f in c.within(5, of=second, side="enemy") if f != second
            )
            third = c.choose(pool, f"{c.ref}: where it runs next") if pool else None
            if third is not None:
                c.condition(
                    until=When.SAVE_ENDS, on=third,
                    ongoing=(5, DamageType.LIGHTNING),
                )

        return worse

    def secondary(_eff: Effect) -> None:
        pool = sorted(f for f in c.enemies() if c.distance(f) <= 5)
        second = c.choose(pool, f"{c.ref}: where it runs") if pool else None
        if second is not None:
            c.condition(
                until=When.SAVE_ENDS, on=second,
                ongoing=(5, DamageType.LIGHTNING),
                escalate=tertiary(second),
            )

    landed = bool(c.strike())
    c.damage("2d8", c.cha_mod, dtype=DamageType.LIGHTNING)
    if landed:
        c.condition(
            until=When.SAVE_ENDS,
            ongoing=(5, DamageType.LIGHTNING),
            escalate=secondary,
        )


@power(
    "p3039",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(3),
    target=EACH_ENEMY,
    keywords=ARCANE_IMPLEMENT,
    attack=Attack(CHA, vs=FORT),
)
def p3039(c: Cast) -> None:
    if c.strike():
        c.damage("3d8", c.cha_mod)
        c.push(3)
    else:
        c.half_damage("3d8", c.cha_mod)
        c.push(1)
    if c.first:
        c.mode("fly", c.speed_of(), on=c.me, until=When.EONT)


@power(
    "p3041",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=UpTo(3),
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD, Keyword.CONJURATION],
    attack=Attack(CHA, vs=REF),
)
def p3041(c: Cast) -> None:
    """The stalagmite's own numbers are written: AC 5, Reflex 5, Fortitude
    21, resist cold 10, 40 hit points.

    **The marker's premise had stopped being true.** It said *"a
    conjuration is an entity with a position and no health or defences, so
    there is nothing for an attack against it to read"*, and `c.conjure`
    has taken `defences=`/`defences_of=` -- with a hit point and
    `dies_at_zero` -- since the four rows its own docstring names. What was
    missing here was narrower: this card gives the four defences
    **different** numbers, where the verb took one value for all of them.
    `defences_each=` is that, and the rest of the gap was never a gap.

    **The Will defence is not printed and is not invented.** PHB2 p221's
    Appendix entry for CONJURATION governs what a card does not say: *"If a
    conjuration can be attacked or physically affected, it uses your
    defenses."* So `defences_of=c.me` sets all four and `defences_each`
    overrides the three the card prints, leaving Will the sorcerer's own.
    Filling it with 5 or 21 to match a neighbour would be the fabrication
    this repo keeps warning about.

    `resist cold 10` is `c.resist` laid on the spike rather than a
    parameter: the verb already takes `on=`, and a conjuration is an entity
    like any other once it has defences.

    `Zone` still has the same gap under its own name -- `Zone.defences` and
    `Zone.breach_hp` are two rows waiting on the zone half of it, which is
    a different component and a different symbol.

    **Dismissing it as a free action is written now, and "has no door" was
    wrong.** `c.endable` is the door -- "let whoever holds this effect end
    it deliberately, for an action" -- and a conjuration's hold is reached
    through `Conjuration.effect`, which is an **id to look up** where
    `Zone.effect` is the `Effect` itself. `p1195` takes the same route to
    sustain its hand.

    `FREE` because that is what the card prints; the verb defaults to a
    minor. Measured: all three stalagmites come out carrying
    `drop_cost=free`.
    """
    if not c.strike():
        return
    c.damage("1d12", c.cha_mod, dtype=DamageType.COLD)
    was = c.there
    c.slide(1)
    if c.world.grid.occupant(was) is not None:
        return

    spike = c.conjure(
        at=was, label=c.ref, until=When.ENCOUNTER, sustain=None, aura=1,
        defences_of=c.me, defences_each={AC: 5, REF: 5, FORT: 21}, hp=40,
    )
    c.resist(10, DamageType.COLD, on=spike, until=When.ENCOUNTER)
    bite = c.cha_mod

    def chill(ev: TurnStart) -> None:
        if not ev.ghost and c.adjacent_to(spike, ev.actor):
            c.flat(bite, dtype=DamageType.COLD, on=ev.actor)

    c.watch(
        TurnStart, chill, until=When.ENCOUNTER, on=c.me, label=f"{c.ref} rime"
    )
    standing = c.world.get(spike, Conjuration)
    if standing is not None:
        c.endable(c.world.effects.live.get(standing.effect), FREE)


@power(
    "p3769",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[*ARCANE_IMPLEMENT, Keyword.THUNDER],
    attack=Attack(CHA, vs=FORT),
)
def p3769(c: Cast) -> None:
    """The burn lands on both branches; only the damage is lost on a miss.
    The `cf:sorcerer-f0s1` clause that sizes the AC bonus off Strength goes with
    the fork."""
    if c.strike():
        c.damage("2d6", c.cha_mod, dtype=DamageType.THUNDER)
    c.ongoing(5, DamageType.THUNDER)
    if c.first:
        c.bonus(AC, 2, on=c.me, until=When.ENCOUNTER, kind="power")


@power(
    "p3771",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE],
    attack=Attack(CHA, vs=FORT),
)
def p3771(c: Cast) -> None:
    """The Effect line is per target and lands whether or not the attack
    did, so the trap is armed outside the branch."""
    victim = c.target
    if c.strike():
        c.damage("2d8", c.cha_mod, dtype=DamageType.FIRE)
    if victim is None:
        return

    def flares(_ev: object) -> None:
        c.damage("2d8", dtype=DamageType.FIRE, on=victim)

    c.on_attack(
        flares, by=victim, until=When.SONT, once=True, label=f"{c.ref} punishes"
    )


@power(
    "p5279",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.POISON],
    attack=Attack(CHA, vs=FORT),
    reads_parity=True,
)
def p5279(c: Cast) -> None:
    """The hold is `until=When.SAVE_ENDS` **on the target**, so the target's
    own saving throw is what takes the watch away with it.

    **The `cf:sorcerer-f0s3` clause widens the reach rather than adding a second
    one**, which is the thing to get right here: the base sentence is *"any
    enemy that starts its turn **adjacent** to the target"* and the even-roll
    one is the same sentence at *"within 2 squares"*. Two watchers would
    deal the damage twice to an adjacent enemy. So it is one watcher and one
    radius, chosen before it is armed. See `wild_even`. `#1303`."""
    victim = c.target
    shot = c.strike()
    if shot:
        c.damage("2d10", c.cha_mod, dtype=DamageType.POISON)
    if victim is None:
        return
    c.slide(c.cha_mod)
    reach = 2 if wild_even(c, shot) else 1

    def reeks(ev: TurnStart) -> None:
        if ev.ghost or ev.actor == victim or ev.actor not in c.enemies():
            return
        if distance_between(c.world, ev.actor, victim) <= reach:
            c.damage("1d10", dtype=DamageType.POISON, on=ev.actor)

    c.watch(
        TurnStart, reeks, until=When.SAVE_ENDS, on=victim, label=f"{c.ref} reeks"
    )


@power(
    "p5280",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=WILL),
)
def p5280(c: Cast) -> None:
    """Hung on `MoveEnd` rather than `MoveStart`: the printed line knocks the
    target down *during* the movement, and `MoveStart` fires where nothing
    has happened yet."""
    victim = c.target
    if not c.strike():
        c.half_damage("3d8", c.cha_mod, dtype=DamageType.PSYCHIC)
        c.prone()
        return
    c.damage("3d8", c.cha_mod, dtype=DamageType.PSYCHIC)

    def tripped(ev: MoveEnd) -> None:
        if ev.actor == victim and c.may("trip it", who=c.me):
            c.prone(on=victim)

    c.watch(
        MoveEnd, tripped, until=When.EONT, on=c.me, once=True,
        label=f"{c.ref} trips",
    )


@power(
    "p5856",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.THUNDER, Keyword.ZONE],
    attack=Attack(CHA, vs=FORT),
)
def p5856(c: Cast) -> None:
    """**"As a move action, you can move the zone 6 squares" is written
    now.** The old note said a zone "has no speed and nothing offers moving
    one" and pointed at p3034 and p5850 as sharing the gap. There was no
    gap: `"move_zone"` has been in
    `actions.GRANTABLE` and read by the action menu all along, and several
    monster rows grant it this way. #1342."""
    if c.strike():
        c.damage("3d8", c.cha_mod, dtype=DamageType.THUNDER)
        c.slide(c.dex_mod)
    if not c.first:
        return
    area = c.area()
    if not area:
        return
    swirl = c.zone(area, label=c.ref, until=When.EONT)
    c.grant_action("move_zone", MOVE, squares_=6, on=c.me,
                   until=When.ENCOUNTER)

    def whirl(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor in c.world.zones.occupants(swirl):
            c.slide(2, on=ev.actor)

    c.watch(TurnStart, whirl, until=When.EONT, on=c.me, label=f"{c.ref} whirls")


@power(
    "p5857",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=WILL),
)
def p5857(c: Cast) -> None:
    """*"Until the target saves against this damage, it cannot take
    immediate actions or opportunity actions."*

    **This note used to say the clause "is not written", with no marker to
    say so** -- which is the thing `content/CLAUDE.md` forbids outright: a
    row is finished or it carries a marker. The reason it gave was true when
    written and is not now: *"`Rules.no_reactions` is reachable only through
    DAZED and STUNNED, each of which carries a great deal else"*, and
    `c.no_immediate` is the writer `#1285` landed for exactly that.

    The two halves take two mechanisms, as they do everywhere in the tree:
    `c.no_immediate` for the immediate actions, and a cancelled
    `OpportunityWindow` for the opportunity ones -- which is what 33 other
    cards printing the opportunity half do.

    **One save ends both, which is why neither takes `When.SAVE_ENDS` of
    its own.** The printed clock is *"until the target saves against this
    damage"* -- the burn's save, not a second one. Two `SAVE_ENDS` holds
    would be two separate throws and the creature would shake the denial
    off while still burning. So both ride the burn's `on_end`.

    The burn is an Effect line and lands on a miss too, which is why it sits
    outside the `c.strike()` guard -- and so does the denial, for the same
    reason: the card hangs it on the damage, not on the hit."""
    if c.strike():
        c.damage("2d6", c.cha_mod, dtype=DamageType.PSYCHIC)
    burn = c.ongoing(5, DamageType.PSYCHIC)
    victim = c.target
    if burn is None or victim is None:
        return
    held = c.no_immediate(on=victim, until=When.ENCOUNTER)

    def refuse(ev: OpportunityWindow) -> None:
        if ev.actor == victim:
            ev.cancel(f"{c.ref}: cannot take opportunity actions")

    watching = c.watch(
        OpportunityWindow, refuse, until=When.ENCOUNTER,
        window=Window.BEFORE, on=victim, label=f"{c.ref} refuses openings",
    )

    def saved() -> None:
        for eff in (held, watching):
            if eff is not None and not eff.ended:
                c.world.effects.end(eff, "saved")

    burn.on_end.append(saved)


@power(
    "p12473",
    level=9,
    cls="sorcerer",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
    attack=Attack(CHA, vs=FORT),
    requires=has_familiar,
    requires_text="your familiar must be in its active mode",
)
def p12473(c: Cast) -> None:
    """"One creature adjacent to your familiar" has no header spelling -- target
    lines are sides, not relations -- so it is checked here.

    Dropped: the hit rider and the whole Sustain Minor, both of which are the
    familiar flanking with you; nothing sets who a creature flanks with."""
    fam = c.companion()
    if fam is None:
        return
    if c.first:
        for defence in (AC, FORT, REF, WILL):
            c.bonus(defence, c.cha_mod, on=fam, until=When.ENCOUNTER, kind="power")
        c.move(c.speed_of(fam), who=fam)
    if c.target not in c.within(1, of=fam):
        return
    if c.strike():
        c.damage("2d10", c.cha_mod)
