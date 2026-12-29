"""Avenger, level 6: utility, first half.

Every row in this file prints an entry requirement naming something the
engine does not model. That is an entry requirement and not a rider: without
it the row still has its whole printed Effect, so each is written ungated and
the requirement is in the report.

Two shapes repeat.

**Stances.** `c.stance(on=c.me, label=c.ref)` -- taking one ends the last.
Anything that has to stop when the stance does is clocked on the *encounter*
and taken down from `stance.on_end`: a second effect carrying `When.STANCE`
confuses `Effects.stance_of`, which is `fighter/level_5.py`'s finding.

**Printed triggers.** Declared with `on=Trigger(...)` and a predicate written
here when no ready-made one says the printed sentence. A trigger naming the
oath asks `sworn`, which reads the hold rather than any relation.
"""

from __future__ import annotations

from typing import Any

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
    REACTION,
    REF,
    SELF,
    STANDARD,
    WILL,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageType,
    Event,
    Hit,
    Keyword,
    MoveEnd,
    MoveStart,
    Position,
    Trigger,
    TurnStart,
    Usage,
    When,
    World,
    about_me,
    by_melee,
    distance,
    get,
    power,
)
from combat_engine.engine.query import team

from .oath import sworn

DIVINE = [Keyword.DIVINE]

_DEFENCES = (AC, FORT, REF, WILL)

#: What "the condition ends" reaches for on `p11671`.
_STUCK = (Condition.SLOWED, Condition.IMMOBILIZED, Condition.RESTRAINED)

#: What `p11676` answers. Three conditions, one printed line.
_BROKEN = (Condition.DAZED, Condition.STUNNED, Condition.WEAKENED)


@power(
    "p11671",
    level=6,
    cls="avenger",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=DIVINE,
)
def p11671(c: Cast) -> None:
    """A condition is held up by the effect carrying it, so ending it is
    ending those effects -- whatever their duration, since the printed line
    does not ask for a saving throw.
    """
    me = c.me
    for effect in list(c.world.effects.of(me)):
        if any(card in _STUCK for card in effect.conditions):
            c.world.effects.end(effect, c.ref)
    c.shift(c.speed_of(), who=me)


@power(
    "p11672",
    level=6,
    cls="avenger",
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[*DIVINE, Keyword.STANCE],
)
def p11672(c: Cast) -> None:
    """Who is sworn against is read at the moment the defence is looked up,
    not when the stance is taken: the oath moves, and the four bonuses have
    to move with it.
    """
    me = c.me
    stance = c.stance(on=me, label=c.ref)

    def stranger(ctx: dict[str, Any]) -> bool:
        attacker = ctx.get("attacker")
        return attacker is not None and not sworn(c.world, me, attacker)

    for d in _DEFENCES:
        held = c.bonus(
            d, 2, on=me, until=When.ENCOUNTER, kind="power", when=stranger
        )
        if held is not None:
            stance.on_end.append(
                lambda h=held: c.world.effects.end(h, "the stance ended")
            )


_MY_OATH_MELEE_HIT = "you hit your oath of enmity target with a melee attack"


def _oath_melee_hit(world: World, me: int, ev: Event) -> bool:
    return (
        getattr(ev, "attacker", None) == me
        and sworn(world, me, getattr(ev, "target", None))
        and by_melee(world, me, ev)
    )


@power(
    "p11674",
    level=6,
    cls="avenger",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=ONE_ALLY,
    keywords=[*DIVINE, Keyword.RADIANT],
    trigger=_MY_OATH_MELEE_HIT,
    on=Trigger(Hit, _oath_melee_hit, _MY_OATH_MELEE_HIT),
)
def p11674(c: Cast) -> None:
    """"Against the target" is the creature the avenger just hit, which is
    read off the event rather than asked of the oath again -- the oath can
    be re-sworn before the ally ever swings.
    """
    friend, foe = c.target, getattr(c.trigger, "target", None)
    if friend is None or foe is None:
        return
    c.bonus(
        "attack", 2, on=friend, until=When.EONT, kind="power", once=True,
        when=lambda ctx: ctx.get("target") == foe,
    )

    def sear(ev: Hit) -> None:
        if ev.attacker == friend and ev.target == foe:
            c.flat(5, dtype=DamageType.RADIANT, on=foe, hit=ev)

    c.watch(
        Hit, sear, until=When.EONT, on=c.me, once=True, label=f"{c.ref} light",
    )


_STRANGER_LANDS_ON_ME = "an enemy that is not your oath of enmity target hits you"


def _stranger_lands_on_me(world: World, me: int, ev: Event) -> bool:
    """Declared on the roll rather than on the hit.

    `resolve.attack` re-reads the defence once the `AttackRolled` window
    closes and decides from that, so a defence bonus raised on `Hit` is
    raised after the only comparison it exists for.
    """
    who = getattr(ev, "attacker", None)
    result = getattr(ev, "result", None)
    return (
        getattr(ev, "target", None) == me
        and who is not None
        and bool(result and result.hit)
        and team(world, who) is not team(world, me)
        and not sworn(world, me, who)
    )


@power(
    "p11675",
    level=6,
    cls="avenger",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=DIVINE,
    trigger=_STRANGER_LANDS_ON_ME,
    on=Trigger(AttackRolled, _stranger_lands_on_me, _STRANGER_LANDS_ON_ME),
)
def p11675(c: Cast) -> None:
    for d in _DEFENCES:
        c.bonus(d, 4, on=c.me, until=When.EONT, kind="power", once=True)


_BROKEN_BY_AN_ATTACK = "you are dazed, stunned or weakened by an attack"


def _broken_by_an_attack(world: World, me: int, ev: Event) -> bool:
    """`ConditionApplied` names its subject `target`, so `about_me` is
    false on it forever. It carries no power, so "by an attack" is read as
    "by somebody other than yourself" -- the only part of the sentence the
    event can answer.
    """
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "condition", None) in _BROKEN
        and getattr(ev, "source", None) != me
    )


@power(
    "p11676",
    level=6,
    cls="avenger",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=DIVINE,
    trigger=_BROKEN_BY_AN_ATTACK,
    on=Trigger(ConditionApplied, _broken_by_an_attack, _BROKEN_BY_AN_ATTACK),
)
def p11676(c: Cast) -> None:
    """`Effects.apply` installs everything before it announces the
    condition, so the effect being answered is already live here and ending
    it takes the condition with it. `c.save` would take whichever save-ends
    effect it found first, which need not be this one -- and this one need
    not be save-ends at all.
    """
    card = getattr(c.trigger, "condition", None)
    for effect in c.world.effects.of(c.me):
        if not effect.ended and card in effect.conditions:
            c.world.effects.save(effect)
            return


_BLOODIED_BY_AN_ATTACK = "you are bloodied by an attack"


@power(
    "p11677",
    level=6,
    cls="avenger",
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[*DIVINE, Keyword.STANCE],
    trigger=_BLOODIED_BY_AN_ATTACK,
    on=Trigger(Bloodied, about_me, _BLOODIED_BY_AN_ATTACK),
)
def p11677(c: Cast) -> None:
    """The damage context carries `power` as the ref that dealt it, which is
    where "your avenger encounter and daily attack powers" is read.
    """
    me = c.me
    stance = c.stance(on=me, label=c.ref)

    def mine(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power") or "")
        return (
            p is not None
            and p.cls == "avenger"
            and p.usage in (Usage.ENCOUNTER, Usage.DAILY)
            and p.attack is not None
        )

    held = c.bonus(
        "damage", c.wis_mod, on=me, until=When.ENCOUNTER, kind="untyped", when=mine
    )
    if held is not None:
        stance.on_end.append(
            lambda: c.world.effects.end(held, "the stance ended")
        )


@power(
    "p11678",
    level=6,
    cls="avenger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*DIVINE, Keyword.HEALING],
)
def p11678(c: Cast) -> None:
    """Hit points equal to a surge, without a surge being spent: the printed
    line names the value, not the expenditure.
    """
    c.heal(c.surge_value(), on=c.me)


@power(
    "p11679",
    level=6,
    cls="avenger",
    usage=DAILY,
    action=MINOR,
    reach=CloseBlast(5),
    target=NO_TARGET,
    keywords=[*DIVINE, Keyword.ZONE],
)
def p11679(c: Cast) -> None:
    """Both sentences land, and the old note had the mechanic backwards.

    It read *"concealment is not a state this engine holds -- cover is
    worked out from two positions at the moment of an attack"*. Concealment
    is held, by `c.conceal`, `query.concealment_of`, `Grid.light` and
    `query.light_concealment`, and `resolve` reads it on its own line
    beside cover. The marker said `c.no_cover_in()`, which is the wrong
    half: `c.no_cover` waives cover **and** concealment, so it would have
    stripped cover from every creature in a zone of light.

    `c.no_conceal_in` is the right one -- `#1301` -- and the two arguments
    are both printed. `side="any"` because the card says *"Creatures"* and
    not "you and your allies", which is what the three positive
    zone-bounded grants say and why their default is the other way round.
    `total=True` because the card names *"concealment or total
    concealment"*, so the waiver has to be large enough to cancel the
    larger one.

    Being bright light, it also cancels the concealment of standing in a
    badly lit square -- `resolve.situational_attack` folds
    `light_concealment` into the same waiver, so that falls out of one read
    rather than needing a second clause."""
    zone = c.zone(c.area(), until=When.ENCOUNTER)
    if zone is not None:
        c.no_conceal_in(zone, side="any", total=True)


@power(
    "p11680",
    level=6,
    cls="avenger",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=DIVINE,
)
def p11680(c: Cast) -> None:
    """Both printed halves, and the concealment was never the missing one.

    This row laid the insubstantial and told the player the rest had nowhere
    to go. `c.conceal` has existed throughout -- `resolve.attack` reads
    `query.concealment_of` on the line after cover, and takes the larger of
    the two. #860.
    """
    c.conceal(on=c.me, until=When.EONT)
    c.insubstantial(until=When.EONT, on=c.me)


@power(
    "p11681",
    level=6,
    cls="avenger",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*DIVINE, Keyword.ILLUSION],
)
def p11681(c: Cast) -> None:
    """"Or until you hit or miss" needs no writing: `resolve.attack` clears
    `HIDDEN_FROM` for whoever swung, which is the engine's own rule and ends
    this exactly where the printed line does.
    """
    c.invisible(on=c.me, until=When.EONT)


@power(
    "p12295",
    level=6,
    cls="avenger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*DIVINE, Keyword.STANCE],
)
def p12295(c: Cast) -> None:
    """"More than 2 squares on your turn" is the turn's total rather than one
    move action's, so the ground covered is accumulated and reset at the
    start of each of the caster's own turns, and the concealment is granted
    on the square that passes 2 and not again that turn.

    The watches are clocked on the encounter and taken down from
    `stance.on_end`, which is this file's shape: a second effect carrying
    `When.STANCE` confuses `Effects.stance_of`.
    """
    me, world = c.me, c.world
    stance = c.stance(on=me, label=c.ref)
    run: dict[str, Any] = {"from": None, "far": 0, "given": False}

    def on_turn(ev: TurnStart) -> None:
        if ev.actor == me and not getattr(ev, "ghost", False):
            run["far"], run["given"] = 0, False

    def on_start(ev: MoveStart) -> None:
        if ev.actor == me:
            pos = world.get(me, Position)
            run["from"] = pos.square if pos else None

    def on_end(ev: MoveEnd) -> None:
        if ev.actor != me:
            return
        began = run["from"]
        if began is not None:
            run["far"] += distance(began, ev.at)
        if run["far"] > 2 and not run["given"]:
            run["given"] = True
            c.conceal(on=me, until=When.SONT)

    for kind, fn in ((TurnStart, on_turn), (MoveStart, on_start), (MoveEnd, on_end)):
        held = c.watch(kind, fn, until=When.ENCOUNTER, on=me)
        stance.on_end.append(
            lambda h=held: world.effects.end(h, "the stance ended")
        )
