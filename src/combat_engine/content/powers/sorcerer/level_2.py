"""Sorcerer, level 2: utility.

**"Choose 1-10 or 11-20"** (p11832, and p11833 at level 6) takes the choice
blind and reads the face back off the log -- see `dice.py` for why waiting
for the roll is not on offer to a free action.

**A stance's rider** is `When.ENCOUNTER` and ended from the stance's own
`on_end`, because a second `When.STANCE` effect confuses `Effects.stance_of`
-- the arrangement `fighter/level_5_b.py` settled on.

Five rows of this level are left out; see the report and `docs/blocked.json`.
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
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    WILL,
    YOU_OR_ONE_ALLY,
    ActionType,
    AttackDeclared,
    Cast,
    CloseBurst,
    Condition,
    DamageType,
    Effect,
    Event,
    Hit,
    Keyword,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    World,
    ally_within,
    both,
    by_me,
    get,
    hits_me,
    power,
)
from combat_engine.engine.events import (
    AttackRolled,
    DamageApplied,
    Miss,
    PowerUsed,
    ZoneEntered,
    ZoneExited,
)
from combat_engine.engine.query import types_of
from combat_engine.engine.triggers import would_hit_me
from combat_engine.engine.types import Light

from . import has_familiar
from .dice import face_of

ARCANE = [Keyword.ARCANE]

_I_MISSED = "you miss with a sorcerer attack power"
_ALLY_ATTACKS = "an ally within 10 squares makes an attack"
_HIT_BY_ANYTHING = "you are hit by an attack"
_ELEMENTAL_HURT = "you take cold, lightning or thunder damage"

#: The three types p3055 answers, and the keyword each of them rides under.
_STORM = {
    DamageType.COLD: Keyword.COLD,
    DamageType.LIGHTNING: Keyword.LIGHTNING,
    DamageType.THUNDER: Keyword.THUNDER,
}


def _my_sorcerer_attack(world: World, me: int, ev: Event) -> bool:
    """"You miss a target with a sorcerer attack power"."""
    if not by_me(world, me, ev):
        return False
    p = get(getattr(ev, "power", ""))
    return p is not None and p.cls == "sorcerer" and p.attack is not None


def _elemental_hit_me(world: World, me: int, ev: Event) -> bool:
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "amount", 0) > 0
        and bool(types_of(ev, _STORM))
    )


@power(
    "p11831",
    level=2,
    cls="sorcerer",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    trigger=_I_MISSED,
    on=Trigger(Miss, when=_my_sorcerer_attack, text=_I_MISSED, at_once=True),
)
def p11831(c: Cast) -> None:
    """`Miss` carries the live `AttackResult` and is emitted before the body
    that rolled it reads the answer, so a reroll here still changes what
    that body does.
    """
    if not c.reroll_attack():
        return
    result = getattr(c.trigger, "result", None)
    if result is not None and not result.hit:
        c.flat(
            c.cha_mod,
            dtype=DamageType.PSYCHIC,
            on=c.me,
            from_attack=False,
        )

        def again(ev: TurnStart) -> None:
            if ev.actor == c.me and not ev.ghost:
                c.restore_use(c.ref)

        c.watch(TurnStart, again, until=When.ENCOUNTER, on=c.me, once=True)


@power(
    "p11832",
    level=2,
    cls="sorcerer",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    trigger=_ALLY_ATTACKS,
    on=Trigger(AttackDeclared, when=ally_within(10), text=_ALLY_ATTACKS),
)
def p11832(c: Cast) -> None:
    """Both halves land -- the bonus is +5 or +2, never nothing -- so this is
    one `bonus` call with two possible sizes rather than a +2 and a gated +3,
    which by the larger-wins rule would have come to +3.

    "Before the ally makes his or her first attack roll" cannot be honoured:
    a **free** action is offered in the `Window.AFTER` of the event it
    triggers on, and the whole attack -- roll, hit, damage -- resolves inside
    the `AttackDeclared` emit. So by the time this body runs the die is
    already down, and the face is read back off the log rather than waited
    for. The choice itself is still taken blind, which is the half of the
    sentence that is about this row.
    """
    swinger = getattr(c.trigger, "attacker", None)
    low = c.choose(["1-10", "11-20"], f"{c.ref}: which half of the die") == "1-10"
    face = face_of(c, swinger)
    if face is None:
        return
    inside = face <= 10 if low else face >= 11
    c.bonus("damage", 5 if inside else 2, on=c.me, until=When.EONT, kind="power")


@power(
    "p16236",
    level=2,
    cls="sorcerer",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.STANCE, Keyword.ELEMENTAL],
)
def p16236(c: Cast) -> None:
    held = c.stance(conditions=(Condition.SLOWED,), label=c.ref)
    shield = c.resist(c.cha_mod, on=c.me, until=When.ENCOUNTER)
    if shield is not None:
        held.on_end.append(lambda: c.world.effects.end(shield, "stance ended"))


@power(
    "p16237",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.ELEMENTAL],
)
def p16237(c: Cast) -> None:
    """**"You have partial concealment against enemies in the aura" is
    written now.** The old note said "concealment is not modelled", and
    `c.conceal` has been there all along -- with a `when=` handed the attack
    context, which is what makes *against enemies in the aura* sayable
    rather than approximated as concealment from everybody.

    Read against the aura's **current** occupants, so an enemy that steps
    out stops benefiting from being unable to see straight, which is what a
    one-square aura on a moving caster means. #1341.

    The latch is per creature per round, which is what "only once per turn"
    means when several creatures share a round.
    """
    aura = c.aura(1, label=c.ref, until=When.EONT)
    c.conceal(
        on=c.me,
        until=When.EONT,
        when=lambda ctx: ctx.get("attacker") in c.world.zones.occupants(aura),
    )
    me, bite = c.me, c.cha_mod
    struck: dict[int, int] = {}

    def burn(who: int) -> None:
        if who == me or struck.get(who) == c.world.round:
            return
        struck[who] = c.world.round
        c.flat(bite, dtype=DamageType.FIRE, on=who)

    def swung(ev: AttackDeclared) -> None:
        p = get(ev.power)
        if ev.target == me and p is not None and p.reach.kind == "melee":
            burn(ev.attacker)

    def stayed(ev: TurnEnd) -> None:
        if not ev.ghost and c.adjacent(ev.actor):
            burn(ev.actor)

    c.watch(AttackDeclared, swung, until=When.EONT, on=me, label=f"{c.ref} sears")
    c.watch(TurnEnd, stayed, until=When.EONT, on=me, label=f"{c.ref} lingers")


@power(
    "p16239",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.ZONE, Keyword.ELEMENTAL],
)
def p16239(c: Cast) -> None:
    """The extra square is charged to whoever is in the zone, for as long as it is."""
    area = c.area()
    if not area:
        return
    mist = c.zone(area, label=c.ref, until=When.EONT, obscured=Light.DIM)
    held: dict[int, Effect | None] = {}

    def wade(who: int) -> None:
        if who != c.me and who not in held:
            held[who] = c.movement_tax(1, toward=c.me, on=who, until=When.EONT)

    def entered(ev: ZoneEntered) -> None:
        if ev.zone == mist:
            wade(ev.actor)

    def left(ev: ZoneExited) -> None:
        if ev.zone == mist and (tax := held.pop(ev.actor, None)) is not None:
            c.world.effects.end(tax, "stepped out")

    for who in c.world.zones.occupants(mist):
        wade(who)
    c.watch(ZoneEntered, entered, until=When.EONT)
    c.watch(ZoneExited, left, until=When.EONT)


def _land_or_fall(c: Cast, who: int) -> None:
    """"Falls if he or she does not land by the end of the movement."

    `falling.height` is the altitude and `drop` is the fall; the audit
    board poses one the same way. Nothing happens for a creature that
    finished on the floor, which is the usual case and is why this is a
    question rather than a consequence.
    """
    from combat_engine.engine.falling import drop, height

    if height(c.world, who) > 0:
        drop(c.world, who)


@power(
    "p3053",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(10),
    target=YOU_OR_ONE_ALLY,
    keywords=ARCANE,
)
def p3053(c: Cast) -> None:
    """**The fall is written now.** The old note said "nothing drops a
    creature that ends a move in the air"; `falling.drop` is what the
    audit board itself uses to pose a fall, and `falling.height` says
    whether there is one to take. #1341.

    Asked **after** each move rather than once at the end, because the
    card gives each target its own movement and its own landing -- "falls
    if HE OR SHE does not land by the end of the movement".

    Granting the mode for the move is still what carries it; that half of
    the old note was right and is why the flight is laid first.

    **It does not fire on the audit board, and that is the board.** The
    floor there is flat, so a flying move ends at height 0 and there is
    nothing to fall from -- measured, no creature above the ground after
    the move and no `Fell`. The helper is verified on its own: a creature
    lifted to height 4 is dropped to 0 and `Fell` is announced.
    """
    if c.first:
        pace = c.speed_of() + 2
        c.mode("fly", pace, on=c.me, until=When.EOT)
        c.move(pace)
        _land_or_fall(c, c.me)
    friend = c.target
    if friend is None:
        return
    theirs = c.speed_of(friend) + 2
    c.mode("fly", theirs, on=friend, until=When.EOT)
    c.move(theirs, who=friend)
    _land_or_fall(c, friend)


@power(
    "p3055",
    level=2,
    cls="sorcerer",
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    trigger=_ELEMENTAL_HURT,
    on=Trigger(DamageApplied, when=_elemental_hit_me, text=_ELEMENTAL_HURT),
)
def p3055(c: Cast) -> None:
    """"Your next attack that deals the triggering damage type" is gated on
    the *power*, which is what the attack context carries -- there is no
    damage type in it, and the keyword is where a row's element lives."""
    kinds = types_of(c.trigger, _STORM)
    if not kinds:
        return
    for kind in kinds:
        c.resist(c.cha_mod, kind, on=c.me, until=When.ENCOUNTER)
    words = {_STORM[kind] for kind in kinds}

    def same_element(ctx: dict) -> bool:
        p = get(ctx.get("power", ""))
        return p is not None and bool(words & set(p.keywords))

    c.bonus(
        "attack", 2, on=c.me, until=When.ENCOUNTER, kind="untyped",
        when=same_element, once=True,
    )


@power(
    "p3201",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.TELEPORTATION],
)
def p3201(c: Cast) -> None:
    c.teleport(max(1, c.speed_of() // 2))


@power(
    "p3207",
    level=2,
    cls="sorcerer",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(1),
    target=NO_TARGET,
    keywords=ARCANE,
)
def p3207(c: Cast) -> None:
    """Heavily obscured is a zone that blocks line of sight. It is laid where
    the sorcerer stands and does not travel -- a zone has no anchor, and an
    aura cannot say it blocks sight."""
    area = c.area()
    if area:
        c.zone(
            area, label=c.ref, until=When.SUSTAIN,
            blocks_sight=True, sustain=MINOR,
        )


@power(
    "p3741",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.FIRE],
    trigger=_HIT_BY_ANYTHING,
    on=Trigger(AttackRolled, when=both(hits_me, would_hit_me), text=_HIT_BY_ANYTHING),
)
def p3741(c: Cast) -> None:
    """Declared on the announcement rather than on the landing: an interrupt
    runs before the roll is judged, which is the only window in which a
    defence bonus can affect the attack that provoked it."""
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 1, on=c.me, until=When.EONT, kind="power")
    me = c.me

    def scorch(ev: Hit) -> None:
        p = get(ev.power)
        if ev.target == me and p is not None and p.reach.kind == "melee":
            c.flat(c.roll("1d6"), dtype=DamageType.FIRE, on=ev.attacker)

    c.watch(Hit, scorch, until=When.EONT, on=me, label=f"{c.ref} flares")


@power(
    "p5268",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    out_of_combat=True,
)
def p5268(c: Cast) -> None:
    c.note(f"{c.ref}: +2 to one skill check this turn, which nothing rolls")


@power(
    "p12468",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
    requires=has_familiar,
    requires_text="your familiar must be in its active mode",
)
def p12468(c: Cast) -> None:
    """"Against any creature adjacent to your familiar" gates on the attack
    context's `target`, which it carries -- it is the damage side that is thin."""
    fam = c.companion()
    if fam is None:
        return
    c.bonus(
        "attack",
        2,
        on=c.me,
        until=When.EONT,
        when=lambda ctx: ctx.get("target") in c.within(1, of=fam), kind="power")


def _sorcerer_attack(world: World, me: int, ev: PowerUsed) -> bool:
    """"You use a sorcerer power that works differently depending on whether
    the attack roll is odd or even."

    **The printed narrowing, asked rather than widened.** This used to
    return true for every sorcerer attack power, because nothing on a
    `Power` recorded that its outcome turns on parity -- so `p5845` was
    offered on cards where the choice changes nothing and spent an
    encounter power for it. `Power.reads_parity` is that record. `#1302`.

    Still gated on `cls` as well, and not only on the flag: the printed
    trigger says a *sorcerer* power, and a row of some other class could
    grow the flag.
    """
    if ev.actor != me:
        return False
    p = get(ev.power)
    return (
        p is not None
        and p.cls == "sorcerer"
        and p.attack is not None
        and p.reads_parity
    )


@power(
    "p5845",
    level=2,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
    trigger="you use a sorcerer power that works differently depending on "
    "whether the attack roll is odd or even",
    on=Trigger(
        PowerUsed, _sorcerer_attack,
        "you use a sorcerer attack power whose outcome turns on the roll's"
        " parity",
    ),
)
def p5845(c: Cast) -> None:
    """`PowerUsed` is announced above the body, which is the one window where
    the roll has not been made yet, and `c.treat_roll_as` is spent on the
    first attack after it -- that power's."""
    chosen = c.choose(["odd", "even"], f"{c.ref}: how the roll counts")
    if chosen is not None:
        c.treat_roll_as(chosen)
