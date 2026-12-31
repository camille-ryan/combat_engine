"""Ranger, level 1, beyond the first book: the second half.

`level_1_b.py` sets out the three shapes this level keeps returning to --
the absent beast companion, the thrown weapon with no flag to check, and the
melee row that moves before it swings. The rows here follow them.

Two more things are settled here. **A dual-range row** prints two attack
lines and two damage lines at once; the header carries `attack` and
`attack_alt`, and the damage reads `c.attack_mod`, which is the modifier of
whichever ability *this branch* attacked with. That is how both printed
damage lines get said with one expression. **Two swings** is `c.strike()`
twice, with `hand=` telling the second one which fist it came from.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    DEX,
    ENCOUNTER,
    MINOR,
    ONE_CREATURE,
    STANDARD,
    STR,
    Attack,
    AttackRolled,
    Cast,
    Gear,
    Hit,
    Keyword,
    Melee,
    MeleeOrRanged,
    Moved,
    Ranged,
    Target,
    UpTo,
    When,
    World,
    distance,
    power,
)
from combat_engine.engine.query import flanked_by
from combat_engine.engine.query import squares as squares_of

MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]
MARTIAL_RANGED = [Keyword.MARTIAL, Keyword.WEAPON, Keyword.RANGED]

_QUARRY = Target("enemy", 1, label="One creature designated as your quarry")
_BLOODIED = Target("enemy", 1, label="One bloodied creature")


def _has_ranged(world: World, eid: int) -> bool:
    gear = world.get(eid, Gear)
    return gear is not None and gear.ranged is not None


def _two_melee(world: World, eid: int) -> bool:
    """"You must be wielding two melee weapons" -- two that are not fired."""
    gear = world.get(eid, Gear)
    if gear is None:
        return False
    return len([w for w in gear.weapons if w.ranged is None]) >= 2


def _step_beside(c: Cast, who: int, squares_: int) -> None:
    """Aim a shift at a square next to `who`, for the swing that follows."""
    beside = squares_of(c.world, who)
    steps = [
        s
        for s in c.world.reachable_squares(c.me, squares_)
        if any(distance(s, f) <= 1 for f in beside)
    ]
    if steps:
        c.shift(squares_, to=steps[0])


def _reroll_next_attack(c: Cast) -> None:
    """"You can reroll the attack roll but must use the second result."

    `c.reroll_attack` reads the roll off `c.trigger`, so it only means
    anything inside a row the dispatcher offered, and this is a standard
    action. The live `AttackResult` rides on `AttackRolled` as a plain
    attribute for exactly this purpose, and `resolve.attack` reads the
    defence again once that window closes -- so a die changed here is the
    one judged.
    """
    mine, ref = c.me, c.ref
    spent = [False]

    def again(ev: AttackRolled) -> None:
        result = getattr(ev, "result", None)
        if spent[0] or result is None or ev.attacker != mine or ev.power != ref:
            return
        spent[0] = True
        face = c.world.rng.d20().total
        result.total += face - result.natural
        result.natural = face

    c.watch(AttackRolled, again, until=When.EOT, on=mine)


@power(
    "p12501",
    level=1,
    cls="ranger",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p12501(c: Cast) -> None:
    """The Effect -- a second row the beast companion may be commanded to
    use -- is `p12501b`, and the hold left here under this ref is the
    printed Requirement that row asks for."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)
    else:
        c.half_damage(c.w(2), c.str_mod)
    if c.first:
        c.effect(c.ref, on=c.me, until=When.ENCOUNTER)


@power(
    "p2595",
    level=1,
    cls="ranger",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=_two_melee,
    requires_text="needs two melee weapons",
)
def p2595(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(1, hand="off"), c.str_mod)


@power(
    "p2602",
    level=1,
    cls="ranger",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=UpTo(2),
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_has_ranged,
    requires_text="needs a ranged weapon",
)
def p2602(c: Cast) -> None:
    """One target buys a fatter damage roll, two cost accuracy. `c.first and
    c.last` is how a per-target body asks how many there are."""
    alone = c.first and c.last
    if c.strike(plus=0 if alone else -2):
        c.damage(c.w(1), c.dex_mod + (2 if alone else 0))


@power(
    "p4368",
    level=1,
    cls="ranger",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.BEAST],
    attack=Attack(STR, vs=AC),
)
def p4368(c: Cast) -> None:
    """**The Effect -- "before or after the attack, your beast companion
    can shift 1 square" -- is written now.**

    It was never missing for want of a facility. `c.beast()` and
    `c.shift(who=)` are both here and this body already called them; the
    bug was that `beast` was looked up **only when a feat applied**
    (`c.beast() if arena else None`), so the row's own printed Effect ran
    for a character holding `f971` and for nobody else. #1341.

    The step is before or after the attack, whichever the player says. `f971`
    is what widens "before **or** after" to "before **and**
    after", so its branch takes the extra one in front -- that is the
    feat's whole content and it must not be what buys the base step.

    **`f971`'s and `f983`'s clauses are written in here** (#550), as one
    `c.declare` chain because both are `[Arena Fighting]` and one feat of
    that bracket applies per use. `c.credit` names the feat for what this
    body does.

    `f971`'s card widens this row's own "before **or** after" to "before
    **and** after", so the gated branch takes both steps. It was two
    registrations -- `used=` and `resolved=` -- which is `PowerUsed` above
    the body and `PowerResolved` below it; in a body those are simply the
    two sides of the attack. #1091 settled that the pair is the printed
    sentence rather than a double registration.

    `f983`'s turns on the target moving afterwards, so it is a `Moved`
    watcher with its own latch and its own `c.credit` block -- the outer
    one is popped when this body returns.

    `c.beast()` answers None for a character that keeps none, so the gate
    is honest rather than silently true.
    """
    arena = c.declare("Arena Fighting", "f971", "f983")
    beast = c.beast()
    # `f971`'s extra step, in front of the attack. The row's own is below.
    early = False
    if arena == "f971" and beast is not None:
        with c.credit("f971"):
            c.shift(1, who=beast)
    elif beast is not None:
        early = c.may("have the beast shift before the attack, not after it",
                      who=c.me, default=False)
        if early:
            c.shift(1, who=beast)
    landed = c.strike()
    if landed:
        c.damage(c.w(1), c.str_mod)
    if beast is not None and not early:
        c.shift(1, who=beast)
    if arena == "f983" and landed and beast is not None and c.target is not None:
        victim, companion = c.target, beast
        spent: list[bool] = []

        def moved(ev: Any) -> None:
            if spent or ev.actor != victim:
                return
            spent.append(True)
            with c.credit("f983"):
                c.shift(1, who=companion)

        c.watch(Moved, moved, until=When.EONT, on=c.me,
                label=f"{c.ref} beast follows", waits=True)


@power(
    "p4370",
    level=1,
    cls="ranger",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=_QUARRY,
    keywords=[*MARTIAL_WEAPON, Keyword.BEAST],
    attack=Attack(STR, vs=AC),
    moves_first=("shift", 2),
)
def p4370(c: Cast) -> None:
    """Half of the opening shift, and none of the Beast rider: the
    companion's step and its extra damage both need a companion."""
    if c.target is not None and not c.adjacent():
        _step_beside(c, c.target, 2)
    if c.strike():
        c.damage(c.w(2), c.str_mod)


@power(
    "p4371",
    level=1,
    cls="ranger",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p4371(c: Cast) -> None:
    victim = c.target
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        if victim is not None and flanked_by(c.world, victim, c.me):
            c.flat(max(0, c.wis_mod), hit=c.result)


@power(
    "p4372",
    level=1,
    cls="ranger",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_has_ranged,
    requires_text="needs a ranged weapon",
)
def p4372(c: Cast) -> None:
    victim = c.target
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
        alone = victim is not None and not [
            x for x in c.within(1, of=victim) if x != victim
        ]
        if alone:
            c.flat(max(0, c.wis_mod), hit=c.result)


@power(
    "p4374",
    level=1,
    cls="ranger",
    usage=DAILY,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(STR, vs=AC),
    attack_alt=Attack(DEX, vs=AC),
)
def p4374(c: Cast) -> None:
    """"Until the target is reduced to 0 hit points" is held for the
    encounter: the watcher stops paying out once the creature is gone,
    because a dead one cannot be hit."""
    victim = c.target
    if c.strike():
        c.damage(c.w(2), c.attack_mod)
        c.temp_hp(max(0, c.wis_mod), on=c.me)
    else:
        c.half_damage(c.w(2), c.attack_mod)
    if victim is None:
        return
    mine, drink = c.me, max(0, c.wis_mod)

    def again(ev: Hit) -> None:
        if ev.attacker == mine and ev.target == victim:
            c.temp_hp(drink, on=mine)

    c.watch(Hit, again, until=When.ENCOUNTER, on=mine)


@power(
    "p4375",
    level=1,
    cls="ranger",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.BEAST],
    attack=Attack(STR, vs=AC),
)
def p4375(c: Cast) -> None:
    """Only the half of the Effect that moves the target: sliding the beast
    companion after it needs a companion to slide."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)
    else:
        c.half_damage(c.w(2), c.str_mod)
    if c.is_quarry():
        c.slide(2)


@power(
    "p4376",
    level=1,
    cls="ranger",
    usage=DAILY,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=_BLOODIED,
    keywords=MARTIAL_RANGED,
    attack=Attack(STR, vs=AC),
    attack_alt=Attack(DEX, vs=AC),
)
def p4376(c: Cast) -> None:
    """The wider critical range is a `crit_range` modifier laid down just
    before the roll -- `resolve.attack` reads it off the caster when it
    decides what counts as a critical."""
    if c.is_quarry():
        c.bonus("crit_range", 1, on=c.me, until=When.EOT)
    if c.strike():
        c.damage(c.w(3), c.attack_mod)
    else:
        c.half_damage(c.w(3), c.attack_mod)


@power(
    "p4377",
    level=1,
    cls="ranger",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=_two_melee,
    requires_text="needs two melee weapons",
)
def p4377(c: Cast) -> None:
    """*"Until the end of your next turn or until you attack with your
    off-hand weapon."*

    **The marker's premise was false and the information was already on the
    event.** It said *"an attack event says which power swung and never
    which fist"*, and `Swung.hand` is indeed not a field -- but
    `Swung.ctx` carries the attack context, and that has held `"hand"`
    since `#501`. Measured: a swing announces `AttackRolled` with
    `ctx["hand"]` reading `"main"`, and `c.strike(hand="off")` announces
    `"off"`. So the second ender wanted a read rather than a field.

    **Ended by hand rather than given a duration**, because "until X" is
    two enders and `When` holds one: the bonus carries `When.EONT` for the
    printed clock and the watch ends it early on the off-hand swing. The
    watch dies with the effect it ends, so a later off-hand attack after
    the bonus has lapsed costs nothing.

    `AttackRolled` and not `Hit`: the card says *attack with*, which is the
    swing and not its outcome -- an off-hand attack that misses still ends
    the bonus.

    The `max(1, ...)` on the bonus is the pre-existing reading for a
    character whose Wisdom modifier is 0 or less; the card prints a bonus
    "equal to your Wisdom modifier" and a non-positive one would be no
    bonus at all.
    """
    if c.strike():
        c.damage(c.w(2), c.str_mod)
    held = c.bonus(AC, max(1, c.wis_mod), on=c.me, until=When.EONT,
                   kind="power")
    if held is None:
        return

    def swung_off_hand(ev: AttackRolled) -> None:
        if getattr(ev, "ctx", None) is None:
            return
        if ev.ctx.get("hand") != "off":
            return
        c.world.effects.end(held, why=f"{c.ref}: the off-hand swung")

    watching = c.watch(AttackRolled, swung_off_hand, until=When.EONT, on=c.me)
    if watching is not None:
        held.on_end.append(
            lambda: c.world.effects.end(watching, why=f"{c.ref}: the bonus is over")
        )


@power(
    "p7390",
    level=1,
    cls="ranger",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=_two_melee,
    requires_text="needs two melee weapons",
)
def p7390(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(1), c.str_mod)
        c.bonus(AC, 2, on=c.me, until=When.EONT, kind="power")


@power(
    "p7397",
    level=1,
    cls="ranger",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_has_ranged,
    requires_text="needs a ranged weapon",
)
def p7397(c: Cast) -> None:
    """`advantage=None` is "ask the board", which is what the row wants when
    the crowd is not there -- passing False would deny a flank."""
    crowd = (
        [a for a in c.within(1, of=c.target, side="ally") if a != c.me]
        if c.target is not None
        else []
    )
    if c.strike(advantage=True if len(crowd) >= 2 else None):
        c.damage(c.w(1), c.dex_mod)


@power(
    "p883",
    level=1,
    cls="ranger",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_has_ranged,
    requires_text="needs a ranged weapon",
)
def p883(c: Cast) -> None:
    """The attack reroll is armed; the damage-die reroll is not. `c.damage`
    rolls its expression in one go and offers no handle on the individual
    dice, and "reroll each die, keeping the second" needs one choice per
    die."""
    _reroll_next_attack(c)
    if c.strike():
        c.damage(c.w(3), c.dex_mod)


@power(
    "p9350",
    level=1,
    cls="ranger",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=_two_melee,
    requires_text="needs two melee weapons",
)
def p9350(c: Cast) -> None:
    """**The slide's destination is written now.** The old note said
    `c.slide` "takes no `to`, and an anchor does nothing to a slide". It
    takes `to`, `anchor` **and** `toward`, and `toward` "names a creature
    to slide somebody at" -- which is "into a square adjacent to you"
    exactly. Its own docstring records why rows kept getting this wrong:
    the verb was missed when the other movement verbs were given a
    destination bias, so rows that slide a creature *at* something were
    sliding it away. #1341.

    Both slides take it, and the second is the longer one: "if both
    attacks hit, the second slide increases to 3 squares".
    """
    landed = 0
    for swing in range(2):
        if c.strike():
            landed += 1
            c.damage(c.w(1, hand="off" if swing else "main"), c.str_mod)
            c.slide(3 if landed == 2 else 1, toward=c.me)
