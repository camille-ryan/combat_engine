"""Warlord, level 1: the rows printed outside the first book.

`c.grant_attack` and `c.charge_at` exist now, so the shape `level_1.py`
wrote down as a note -- "an ally can make a basic attack as a free action"
-- is written here rather than described. `c.charge_at(victim, who=friend)`
is the one to reach for where the printed word is *charge*: it walks the
ally in and flags the swing, which `c.grant_attack` alone does not.

Two riders name builds this chargen does not offer -- the Charisma pools on
`p2328` and `p4543`. They are gated on `c.build(...)` all the same, which is
the printed sentence and is right the moment the build exists; the ungated
half is what a warlord without it gets.

`p2328`'s extra 1[W] is the *ally's* weapon, not yours, so the die is read
off that creature's gear and rolled when the bonus is handed over rather
than when it is spent. A modifier is a number and there is nowhere to put a
die, so the alternative was rolling your own weapon for somebody else.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    INTERRUPT,
    ONE_ALLY,
    ONE_CREATURE,
    REACTION,
    REF,
    STANDARD,
    STR,
    Attack,
    Cast,
    CloseBurst,
    DamageType,
    Event,
    Gear,
    Keyword,
    Melee,
    MeleeOrRanged,
    Ranged,
    Trigger,
    Usage,
    When,
    Window,
    World,
    by_melee,
    power,
)
from combat_engine.engine.components import Powers
from combat_engine.engine.dsl import get
from combat_engine.engine.events import (
    AttackDeclared,
    Dropped,
    Healed,
    Hit,
    OpportunityWindow,
    TurnStart,
)
from combat_engine.engine.query import distance_between, team

MARTIAL = [Keyword.MARTIAL]
MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]

_ALLY_SWINGS_BASIC = "an ally within 3 squares makes a melee basic attack"
_ENEMY_FELLED_AN_ALLY = "an enemy within 5 squares reduces an ally to 0 hit points"


def _friends_within(c: Cast, radius: int) -> list[int]:
    """`side="ally"` is allies and not the caster, which is what every
    printed line here says."""
    return sorted(a for a in c.within(radius, side="ally") if a != c.me)


def _their_w(c: Cast, who: int, count: int = 1) -> str:
    """`count`[W] of somebody else's weapon. `c.w` only ever reads yours."""
    gear = c.world.get(who, Gear)
    weapon = gear.main if gear else None
    if weapon is None:
        return f"{count}d4"
    faces = weapon.damage.split("d")[-1]
    return f"{count}d{faces}"


def _is_weapon_attack(ctx: dict[str, Any]) -> bool:
    p = get(ctx.get("power", "") or "")
    return p is not None and Keyword.WEAPON in p.keywords


def _granted_hit(c: Cast, who: int, foe: int, ref: str = "") -> bool:
    """Did the swing somebody else was handed land? `c.grant_attack` reports
    that a row went off, not that it connected."""
    landed: list[int] = []

    def tally(ev: Hit) -> None:
        if ev.attacker == who and ev.target == foe:
            landed.append(ev.target)

    sub = c.world.bus.on(Hit, tally, owner=c.me)
    try:
        c.grant_attack(who, on=foe, ref=ref)
    finally:
        c.world.bus.off(sub)
    return bool(landed)


def _granted_crit(c: Cast, who: int, foe: int) -> bool:
    """Did the swing somebody else was handed come up a **critical**?

    `_granted_hit` above is the same subscription for the hit alone; kept
    separate because `f984`'s clause on `p4542` turns on the crit and
    nothing else, and one helper answering both would make each caller
    carry the other's reading.

    **Read off `ev.result`, not `ev.critical`.** The field on the event is
    a copy taken before the interrupt window opened, so a swing promoted
    by something else -- `c.maximise(critical=True)` is in the tree and
    sets only the result -- carries `False` on a blow that crits.
    """
    crit: list[int] = []

    def tally(ev: Hit) -> None:
        if ev.attacker != who or ev.target != foe:
            return
        result = getattr(ev, "result", None)
        if result.critical if result is not None else ev.critical:
            crit.append(ev.target)

    sub = c.world.bus.on(Hit, tally, owner=c.me)
    try:
        c.grant_attack(who, on=foe)
    finally:
        c.world.bus.off(sub)
    return bool(crit)


def _heavy_thrown(world: World, eid: int) -> bool:
    """A heavy thrown weapon, read off the printed property.

    **The inference this replaces was false, and both docstrings stated the
    premise outright**: "no weapon in the model carries a thrown flag -- what
    a thrown one has is a `ranged` band on something you also swing".
    `game.db`'s `weapon.properties` carries `heavy thrown` on exactly **9**
    weapons, which is what `warlord/level_5_b.py` has always read.

    Measured over all 117 weapons: the property is true for 9, `ranged and
    not a light blade` is true for 21, they agree on 105 and **disagree on
    12** -- every one the same way, the property saying no and the inference
    saying yes. All 12 are pure ranged weapons with no melee line at all:
    bows, crossbows and a sling. So the rows gated this way were offered to
    an archer holding a weapon nobody throws. #824.

    **And `gear.held` rather than `gear.main`, which is the second
    correction this predicate needed.** `main` is "the first weapon that
    can be swung", so a warlord holding a longsword and a javelin answers
    *longsword* -- and the printed "you must be wielding a heavy thrown
    weapon" came back false for a character wielding one. Measured on
    `p2328`'s own board: both in `held`, the javelin carrying the
    property, the Requirement refusing, and `p2328` and `p4571` both
    UNUSED for it. The card says "wielding", which is any hand.
    """
    gear = world.get(eid, Gear)
    if gear is None:
        return False
    return any("heavy thrown" in w.properties for w in gear.held)


def _shield(world: World, eid: int) -> bool:
    gear = world.get(eid, Gear)
    return bool(gear and gear.shield)


def _ally_swings_basic(radius: int) -> Callable[[World, int, Event], bool]:
    """"An ally in the burst makes a melee basic attack."

    Which row that is differs per creature -- a monster points `Powers.basic`
    at one of its own abilities -- so the event's power is compared against
    whatever that creature's basic actually is.
    """

    def check(world: World, me: int, ev: Event) -> bool:
        who = getattr(ev, "attacker", None)
        if who is None or who == me or team(world, who) is not team(world, me):
            return False
        if distance_between(world, me, who) > radius:
            return False
        known = world.get(who, Powers)
        basic = (known.basic if known else "mba") or "mba"
        return getattr(ev, "power", "") == basic and by_melee(world, me, ev)

    return check


def _killer_of(world: World, victim: int) -> int | None:
    """Who put that creature down. `Dropped` names only who went down."""
    for e in reversed(world.bus.log):
        if e.kind == "DamageApplied" and getattr(e, "target", None) == victim:
            return getattr(e, "source", None)
    return None


def _enemy_felled_an_ally(radius: int) -> Callable[[World, int, Event], bool]:
    def check(world: World, me: int, ev: Event) -> bool:
        who = getattr(ev, "actor", None)
        if who is None or who == me or team(world, who) is not team(world, me):
            return False
        killer = _killer_of(world, who)
        if killer is None or team(world, killer) is team(world, me):
            return False
        return distance_between(world, me, killer) <= radius

    return check


@power(
    "p11602",
    level=1,
    cls="warlord",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 10, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p11602(c: Cast) -> None:
    """"The next time an ally hits" is one watcher that spends itself on the
    first ally's hit that actually pays out -- `c.watch(once=True)` reads
    whether the body did anything, so a miss or your own hit leaves it up."""
    if not c.strike():
        return
    c.damage(c.w(2), c.str_mod)
    foe, me = c.target, c.me

    def cash_in(ev: Hit) -> None:
        if ev.target != foe or ev.attacker == me:
            return
        if team(c.world, ev.attacker) is not team(c.world, me):
            return
        pick = c.choose(
            ["deal 4 extra damage", "slide it 2 squares", "shift 2 squares"],
            "what that ally takes",
        )
        if pick == "slide it 2 squares":
            c.slide(2, on=foe)
        elif pick == "shift 2 squares":
            c.shift(2, who=ev.attacker)
        else:
            c.flat(4, on=foe, hit=ev)

    c.watch(Hit, cash_in, until=When.EONT, once=True, label=c.ref, waits=True)


@power(
    "p11719",
    level=1,
    cls="warlord",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=CloseBurst(3),
    target=ONE_ALLY,
    keywords=MARTIAL,
    trigger=_ALLY_SWINGS_BASIC,
    on=Trigger(AttackDeclared, when=_ally_swings_basic(3), text=_ALLY_SWINGS_BASIC),
)
def p11719(c: Cast) -> None:
    """"Instead of making a melee basic attack": the basic is interrupted
    away and the ally's own at-will goes in its place, at whoever the basic
    was aimed at. The ally picks which row out of the ones it has.

    The basic itself is out of that list. It is the row being replaced and
    it is still on the stack -- `dsl.use` refuses a row already in flight --
    so offering it is offering the one option that cannot work.
    """
    friend = getattr(c.trigger, "attacker", None)
    victim = getattr(c.trigger, "target", None)
    if friend is None or victim is None:
        return
    known = c.world.get(friend, Powers)
    basic = getattr(c.trigger, "power", "")
    options = sorted(
        ref for ref in (known.all if known else []) if ref != basic and _melee_at_will(ref)
    )
    chosen = c.choose(options, "which at-will the ally uses instead") if options else None
    if chosen is None:
        return
    c.cancel()
    if _granted_hit(c, friend, victim, ref=chosen):
        c.dazed(on=victim, until=When.EOTNT)


def _melee_at_will(ref: str) -> bool:
    """A melee at-will attack somebody can be handed. Triggered rows are out:
    they come with a printed trigger this does not supply."""
    p = get(ref)
    return (
        p is not None
        and p.is_attack
        and not p.triggers
        and p.usage is Usage.AT_WILL
        and p.reach.kind == "melee"
    )


@power(
    "p11720",
    level=1,
    cls="warlord",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p11720(c: Cast) -> None:
    """Two allies, each offered the three printed choices. The bar is a
    running set: the power's own target to begin with, and then whatever the
    first ally went for, so the second cannot pile on to the same creature.
    """
    if c.strike():
        c.damage(c.w(1), c.str_mod)
    barred = {c.target}
    picked: list[int] = []
    for _ in range(2):
        pool = [
            a for a in _friends_within(c, 5) if a not in picked and c.can_see(a)
        ]
        friend = c.choose(pool, "which ally you send in") if pool else None
        if friend is None:
            break
        picked.append(friend)
        _send_in(c, friend, barred)


def _send_in(c: Cast, friend: int, barred: set[int | None]) -> None:
    foes = sorted(f for f in c.enemies() if f not in barred)
    able = [f for f in c.chargeable(friend) if f in foes]
    ways = [*(["charge"] if able else []), *(["swing"] if foes else []), "run"]
    what = c.choose(ways, "what that ally does")
    if what == "run":
        c.move(c.speed_of(friend), who=friend)
        return
    victim = c.choose(able if what == "charge" else foes, "who that ally goes for")
    if victim is None:
        return
    barred.add(victim)
    if what == "charge":
        c.charge_at(victim, who=friend)
    else:
        c.grant_attack(friend, on=victim)


@power(
    "p2328",
    level=1,
    cls="warlord",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=_heavy_thrown,
    requires_text="needs a heavy thrown weapon",
    # **A thrown row, which it never said.** Its Requirement is a
    # heavy thrown weapon, and without this `Power.can_branch` takes
    # the fired branch -- `gear.ranged is None` -> False -- because a
    # javelin is thrown and not fired. So the row was refused to the
    # exact character its Requirement describes. `warlord/level_5_b`
    # and four ranger rows already declare it. #1341.
    thrown_by_hand=True,
)
def p2328(c: Cast) -> None:
    """The errata'd Hit line: a *weapon* attack, which the damage context can
    be asked about through the power it names."""
    if not c.strike():
        return
    c.damage(c.w(1), c.str_mod)
    radius = max(1, c.cha_mod) if c.build("resourceful") else 1
    for friend in _friends_within(c, radius):
        c.bonus(
            "damage",
            c.roll(_their_w(c, friend)),
            on=friend,
            until=When.SONT,
            when=_is_weapon_attack,
            once=True,
        )


@power(
    "p2443",
    level=1,
    cls="warlord",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=_shield,
    requires_text="needs a shield",
)
def p2443(c: Cast) -> None:
    """The temporary hit points arrive a turn late, and who is standing
    beside you then is asked then -- people move."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)
    me = c.me

    def rally(ev: TurnStart) -> None:
        if ev.actor != me or ev.ghost:
            return
        for friend in _friends_within(c, 1):
            c.temp_hp(5, on=friend)

    c.watch(TurnStart, rally, until=When.EONT, once=True, on=me, label=c.ref)


@power(
    "p4541",
    level=1,
    cls="warlord",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p4541(c: Cast) -> None:
    """You open yourself up and a friend takes the opening it makes.

    The combat advantage the target gets is against *you*, so it is a
    one-shot grant put on the caster; the ally's is the mirror of it. Both
    are spent by the swing they were printed for.

    **`f978`'s, `f983`'s and `f993`'s clauses are written in here**, which
    is #550's convention, with `c.credit` naming the feat for what this
    body lays. Read off `c.declare` and not `c.feat`: all three are
    `[Arena Fighting]` and one feat of that bracket applies to one use.

    `f976` also names this row and is still a rider in its own file, so it
    stacks with whichever branch pays.

    **`f993`'s was in the wrong window out in `exploits._riders` as well as
    in the wrong file**, which is why it reads differently from its rider.
    The card says "if your **ally** hits the target with the granted basic
    attack", and that table is a `Hit` watcher gated on `ev.attacker == me`
    -- so it paid on the character's own hit with this row and never once
    on the ally's. `_granted_hit` is the question the sentence asks, and
    the clause is in the ally's branch below rather than the hit branch.

    Its Constitution modifier needs no `> 0` gate: the feat's own printed
    prerequisite is Constitution 13, so a character holding it has one.

    They sit in two different windows and neither is a choice. `f978`'s is
    **inside the hit branch**, where its `Hit` rider fired. `f983`'s turns
    on the swing this row *hands the target* -- "if the target makes a
    melee basic attack against you" -- so it is asked where that grant is
    made and taken, which is `c.grant_attack`'s own return.

    **`f1304`'s clause is written in here too** (#550), off
    `feats/general_h.py`. It is unbracketed, so a plain `if` outside the
    chain that stacks with whichever branch pays.

    It is about the **second** of the two swings this row hands out -- "if
    your ally gains a basic attack due to this exploit and hits the
    target" -- so it goes through `_granted_hit` rather than
    `c.grant_attack`, for the reason that helper exists: the verb reports
    that a row went off and not that it connected. The grant is inside the
    helper, so it happens exactly once whether or not the swing lands.

    `f993` wants the same reading of the same swing, so the two share one
    `_granted_hit` call: two calls would be two granted attacks, which is
    one more swing than the card prints.
    """
    arena = c.declare("Arena Fighting", "f978", "f983", "f993")
    if c.strike():
        c.damage(c.w(1), c.str_mod)
        if arena == "f978" and c.wielding("superior"):
            with c.credit("f978"):
                # The target does not have combat advantage against the
                # character. A *gated* `no_advantage`, because the card is
                # about this one creature and not about everybody:
                # `ctx["attacker"]` is who is swinging, and `resolve` puts
                # it in the defence context for exactly this.
                c.no_advantage(
                    on=c.me, until=When.EONT,
                    when=lambda ctx, enemy=c.target: (
                        ctx.get("attacker") == enemy
                    ),
                )
    foe = c.target
    if foe is None or not c.may("swing at the warlord", who=foe):
        return
    c.grants_advantage(on=c.me, to=foe, once=True)
    # **`f1237`'s clause, and it has to watch the grant rather than ask
    # afterwards** (#550). *"If your target hits you with the attack
    # granted by this power and you are wielding a spiked chain, the
    # target takes necrotic damage equal to your Strength modifier."*
    # `c.grant_attack` reports that a swing went off, not that it
    # connected -- `_granted_hit` above exists for exactly that gap, and
    # cannot be reused here because it makes the grant itself and this
    # line already needs the return value to decide whether to go on.
    #
    # `c.feat`, not `c.declare`: `f1237` prints no bracketed category
    # (`feat.category` is `''`), so it is never a member of a chain --
    # the same shape as `f1304` below. Its old marker named
    # `c.declare(f1237)`, which could not have come true.
    chained = c.feat("f1237") and any(
        w.ref == "w3623" for w in c.held(on=c.me))
    bitten: list[int] = []

    def _bit(ev: Hit) -> None:
        if ev.attacker == foe and ev.target == c.me:
            bitten.append(ev.attacker)

    watch = c.world.bus.on(Hit, _bit, owner=c.me) if chained else None
    try:
        took = c.grant_attack(foe, on=c.me)
    finally:
        if watch is not None:
            c.world.bus.off(watch)
    if chained and bitten:
        with c.credit("f1237"):
            c.flat(c.str_mod, dtype=DamageType.NECROTIC, on=foe)
    if not took:
        return
    if arena == "f983":
        # "It grants combat advantage to one ally within 5 squares until
        # the end of your next turn." One named beneficiary, which is what
        # `c.grants_advantage(to=<id>)` says; `to="ally"` would be the
        # whole side. Within 5 of the warlord, as the rider measured it.
        near = c.within(5, side="ally")
        pick = c.choose(near, f"{c.ref}: who reads the opening") if near else None
        if pick is not None:
            with c.credit("f983"):
                c.grants_advantage(on=foe, to=pick, until=When.EONT)
    pool = sorted(a for a in c.within(5, of=foe, side="ally") if a != c.me)
    friend = c.choose(pool, "who takes the opening") if pool else None
    if friend is not None:
        c.grants_advantage(on=foe, to=friend, once=True)
        doom = c.feat("f1304")
        if doom or arena == "f993":
            if _granted_hit(c, friend, foe):
                if doom:
                    with c.credit("f1304"):
                        c.penalty("attack", 2, on=foe, until=When.EONT)
                if arena == "f993":
                    with c.credit("f993"):
                        c.temp_hp(c.con_mod, on=c.me)
        else:
            c.grant_attack(friend, on=foe)


@power(
    "p4542",
    level=1,
    cls="warlord",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=REF),
)
def p4542(c: Cast) -> None:
    """No weapon dice and no ability damage: the whole Hit line is a shove
    and then somebody else's move or swing.

    **`f995`'s clause is written in here**, which is #550's convention: a
    feat naming one power has its clause in that power rather than
    registering a rider against it. Camille's call on the attribution fork
    was `c.credit`, so the effect it lays is the feat's and
    `audit._claimed` says so even though this row laid it.

    It goes **before `c.strike()`** because it changes the attack roll --
    the rider lived in `_riders`' `used=` window for exactly that reason,
    and a bonus laid after the roll would be too late to have decided
    anything.

    **Read off `c.declare`, not `c.feat`.** All three are
    `[Arena Fighting]`, and the card's rule is one feat of a bracketed
    category per use -- so the branch asks which one *applies*, which
    `c.feat` cannot answer because it is true of every feat held. `f986`
    also prints a clause on this row and is hand-written in its own file,
    so it still stacks with whichever branch pays.

    **`f971`'s clause is about the ally that STEPS, and its rider had the
    wrong branch.** The printed sentence is "if the ally shifts and ends
    its movement in a space adjacent to you or your target"; out in
    `exploits._riders` it sat in the `granted=` table, which is keyed on
    the swing this row hands out -- the other half of the same choice. So
    it paid the ally that attacked and never the ally that moved. Written
    here it is read where the step happens.

    **`f984`'s is about the granted swing and needs the crit off it**, so
    the grant goes through `_granted_crit` rather than `c.grant_attack`
    directly: the verb reports that a row went off, not what it rolled.
    """
    arena = c.declare("Arena Fighting", "f971", "f984", "f995")
    if arena == "f995":
        with c.credit("f995"):
            # "Add your shield bonus as a feat bonus to your attack roll."
            # "You can" is `c.may`, and nothing is added without a shield --
            # the card's own Requirement.
            shield = c.shield_bonus()
            if shield and c.may("add your shield bonus to the attack"):
                c.bonus("attack", shield, on=c.me, until=When.EONT,
                        kind="feat", once=True)
    if not c.strike():
        return
    foe = c.target
    c.push(1)
    pool = sorted(a for a in c.allies() if c.can_see(a))
    friend = c.choose(pool, "who you direct") if pool else None
    if friend is None:
        return
    if c.choose(["swing at it", "step"], "what that ally does") == "step":
        # **`toward=` only when `f971` is declared**, and it is the
        # difference between a clause that can pay and one that cannot.
        # This row's step names no destination, so `c.shift` hands its
        # decider an unsorted list of reachable squares -- and the feat's
        # whole condition is *where the step ends*. Measured over 38 boards
        # with the step forced: the ally finished beside the caster or the
        # target on **none** of them, so the clause was drawable and inert.
        # `toward=` offers the near squares first rather than forcing one,
        # which is what a "you can" step wants.
        c.shift(c.int_mod, who=friend,
                toward=foe if arena == "f971" else None)
        if arena == "f971" and (c.adjacent(to=friend)
                                or (foe is not None
                                    and c.adjacent_to(foe, friend))):
            with c.credit("f971"):
                # "That ally gains a +1 power bonus to AC until the end of
                # your next turn."
                c.bonus(AC, 1, on=friend, until=When.EONT, kind="power")
    elif arena == "f984" and foe is not None:
        # The grant is inside the helper, so it happens exactly once
        # whether or not the swing crits.
        if _granted_crit(c, friend, foe):
            with c.credit("f984"):
                c.push(1, on=foe, by=friend)
    else:
        c.grant_attack(friend, on=foe)


@power(
    "p4543",
    level=1,
    cls="warlord",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=FORT),
    instead_of_basic="charge",
)
def p4543(c: Cast) -> None:
    if not c.strike():
        return
    c.damage(c.w(1), c.str_mod)
    foe = c.target
    squares_ = max(1, c.cha_mod) if c.build("bravura") else 1
    others = sorted(f for f in c.within(5, side="enemy") if f != foe)
    other = c.choose(others, "who else you drag in") if others else None
    if other is not None:
        c.pull(squares_, on=other)


@power(
    "p4544",
    level=1,
    cls="warlord",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p4544(c: Cast) -> None:
    """"After you shift" -- the ally pool is measured from where you end up,
    which is the point of the printed order."""
    if not c.strike():
        return
    c.damage(c.w(2), c.str_mod)
    if not (c.may("step a square", who=c.me) and c.shift(1)):
        return
    pool = _friends_within(c, 2)
    friend = c.choose(pool, "who steps with you") if pool else None
    if friend is not None:
        c.shift(1, who=friend)


@power(
    "p4545",
    level=1,
    cls="warlord",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL, Keyword.RELIABLE, Keyword.WEAPON],
    attack=Attack(STR, vs=AC),
)
def p4545(c: Cast) -> None:
    if not c.strike():
        return
    c.damage(c.w(1), c.str_mod)
    foe = c.target
    pool = _friends_within(c, 5)
    friend = c.choose(pool, "who is set on it") if pool else None
    if friend is None:
        return
    c.bonus(
        "damage",
        1 + c.int_mod,
        on=friend,
        until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("target") == foe, kind="power")
    # Moving a standing effect onto somebody else, on a later turn and for a
    # named action, is not something a body can arm.
    c.note(
        f"{c.ref}: as a minor action you could move that bonus to another ally within "
        "5 squares -- transferring a standing effect is not expressible"
    )


@power(
    "p4546",
    level=1,
    cls="warlord",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p4546(c: Cast) -> None:
    """The Effect line does not care whether your own blow landed."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)
    foe = c.target
    pool = _friends_within(c, 10)
    friend = c.choose(pool, "who takes the free swing") if pool else None
    if friend is not None and foe is not None:
        c.grant_attack(
            friend, on=foe, attack_bonus=c.int_mod, damage_bonus=c.int_mod
        )


@power(
    "p4547",
    level=1,
    cls="warlord",
    usage=DAILY,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.HEALING, Keyword.MARTIAL, Keyword.WEAPON],
    attack=Attack(STR, vs=AC, plus=1),
    trigger=_ENEMY_FELLED_AN_ALLY,
    on=Trigger(Dropped, when=_enemy_felled_an_ally(5), text=_ENEMY_FELLED_AN_ALLY),
    moves_first=("move", lambda c: c.speed_of()),
)
def p4547(c: Cast) -> None:
    """The 1d6 per opening is counted rather than guessed: the openings are
    tallied off `OpportunityWindow` while the run is happening, which is the
    only moment they exist.

    `Dropped` names only who went down, so the enemy the printed Target line
    means is read off the `DamageApplied` that put them there; the
    dispatcher's own aim is the fallback.
    """
    fallen = getattr(c.trigger, "actor", None)
    foe = (_killer_of(c.world, fallen) if fallen is not None else None) or c.target
    if foe is None:
        return
    openings: list[int] = []

    def tally(ev: OpportunityWindow) -> None:
        if ev.provoker == c.me:
            openings.append(ev.actor)

    sub = c.world.bus.on(OpportunityWindow, tally, owner=c.me)
    try:
        if c.must_close(foe) or c.may("close on it first", on=foe, who=c.me):
            c.run_at(foe)
    finally:
        c.world.bus.off(sub)
    if c.strike(on=foe):
        c.damage(c.w(2), c.str_mod, on=foe)
    if fallen is not None and c.may("spend a healing surge", who=fallen):
        c.surge(on=fallen, bonus=sum(c.roll("1d6") for _ in openings))


@power(
    "p4548",
    level=1,
    cls="warlord",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    moves_first=("shift", 1),
)
def p4548(c: Cast) -> None:
    """The miss line is the better half: two allies each step and swing."""
    if c.must_close() or c.may("step before the blow", who=c.me):
        c.shift(1)
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.grants_advantage(to="team", until=When.SONT)
        return
    picked: list[int] = []
    for _ in range(2):
        pool = [a for a in _friends_within(c, 5) if a not in picked]
        friend = c.choose(pool, "who steps up") if pool else None
        if friend is None:
            break
        picked.append(friend)
        c.shift(1, who=friend)
        foes = sorted(c.within(1, of=friend, side="enemy"))
        victim = c.choose(foes, "who that ally swings at") if foes else None
        if victim is not None:
            c.grant_attack(friend, on=victim)


@power(
    "p6006",
    level=1,
    cls="warlord",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=REF),
)
def p6006(c: Cast) -> None:
    """You stand in the open and it costs whatever takes the bait.

    The openings are given out in the `Window.BEFORE` half of the
    declaration: an opportunity attack interrupts the blow it answers, so a
    window opened afterwards would be one the printed line does not offer.
    """
    if c.strike():
        c.damage(c.w(1), c.str_mod)
        c.mark()
    foe, me = c.target, c.me
    if foe is None:
        return
    c.grants_advantage(on=c.me, to=foe, until=When.SONT)

    def opening(ev: AttackDeclared) -> None:
        if ev.attacker != foe or ev.target != me:
            return
        for who in (me, *c.allies()):
            c.provoke(who, on=foe, why=c.ref)

    c.watch(
        AttackDeclared,
        opening,
        until=When.SONT,
        once=True,
        window=Window.BEFORE,
        label=c.ref,
    )


@power(
    "p7389",
    level=1,
    cls="warlord",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    instead_of_basic="charge",
)
def p7389(c: Cast) -> None:
    """The damage context carries `charge` and `target`, which is the whole
    of the printed gate.
    """
    if not c.strike():
        return
    c.damage(c.w(1), c.str_mod)
    foe = c.target

    def charging_it(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") == foe and bool(ctx.get("charge"))

    for friend in c.allies():
        c.bonus("damage", c.int_mod, on=friend, until=When.EONT, when=charging_it)


@power(
    "p7398",
    level=1,
    cls="warlord",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p7398(c: Cast) -> None:
    """`Healed` is a `Decision` announced before the hit points go on, so
    the amount can still be raised.

    It names the healer and not the power, so the gate is "a heal of yours"
    rather than "a warlord healing power of yours" -- and for a warlord
    inside one turn those are the same set.
    """
    if not c.strike():
        return
    c.damage(c.w(1), c.str_mod)
    me, extra = c.me, c.cha_mod

    def more(ev: Healed) -> None:
        if ev.source == me:
            ev.amount += extra

    c.watch(Healed, more, until=When.EONT, window=Window.BEFORE, on=me, label=c.ref)


@power(
    "p11603",
    level=1,
    cls="warlord",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(10),
    target=ONE_ALLY,
    keywords=MARTIAL_WEAPON,
)
def p11603(c: Cast) -> None:
    """The whole printed Effect is handing a row over. The swing, the shift
    and the weapon all belong to `p11603b` and all of them are the ally's,
    so nothing here rolls anything.

    This was left out while the second stanza had no id of its own -- there
    was nothing for `c.grant_row` to name. `c.grant_row` is needed here
    where a second card usually does not need it: `chargen.loadout` deals
    one to whoever holds the parent, and the user is somebody else. The hold
    under this ref is what that row's Requirement reads, and it sits on the
    ally for the same reason.
    """
    friend = c.target
    if friend is None:
        return
    c.effect(c.ref, on=friend, until=When.EOT)
    c.grant_row(f"{c.ref}b", on=friend, until=When.EOT)
    near = sorted(f for f in c.within(1, of=friend, side="enemy"))
    pool = near or sorted(c.within(10, of=friend, side="enemy"))
    victim = c.choose(pool, "who that ally goes for") if pool else None
    if victim is not None:
        c.grant_attack(friend, on=victim, ref=f"{c.ref}b")
