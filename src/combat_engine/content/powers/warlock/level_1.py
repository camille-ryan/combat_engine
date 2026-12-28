"""Warlock, level 1.

Implement powers throughout: no Weapon keyword, so no proficiency rides
along with the attack.

**The pacts are readable now and the pact lines are written.** Four rows
print "if you have one of `cf:warlock-f1s2`, `cf:warlock-f1s3` or
`cf:warlock-f1s5`, this number is different",
and each used to stand at the base number under a comment saying pacts
were not modelled. `chargen.BUILDS["warlock"]` carries a leg for every
one of them, so `c.build("fey")` is the gate and the printed number goes
in. A pact *Prerequisite* on a whole row is still chargen's, not
`Power.requires`: that one is asked mid-fight and a build choice does not
change between rounds.

The curse itself is `cf:warlock-f4`, and `c.cursed(...)` reads it -- and
`cursed_by_me` is the same question asked of a trigger, which is what
arms the three pact boons.

Clauses this file cannot say now carry `dropped=` rather than a comment.
A prose note is invisible to `todo.py`, `audit.py` and `issues.py`, so a
row that has quietly lost a printed sentence reads as finished; four
rows here were in exactly that state, and one of them -- the
invisibility on `p1456` -- was waiting on a verb that already existed.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.warlock import BOON
from combat_engine.engine import (
    AT_WILL,
    CHA,
    CON,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    Attack,
    Cast,
    DamageType,
    Effect,
    Keyword,
    Ranged,
    Relation,
    Target,
    When,
    distance,
    power,
)
from combat_engine.engine.events import (
    AttackRolled,
    DamageApplied,
    Dropped,
    ForcedMove,
    Moved,
    SavingThrow,
    SkillCheck,
    TurnStart,
)
from combat_engine.engine.triggers import Trigger, cursed_by_me

ARCANE_IMPLEMENT = [Keyword.ARCANE, Keyword.IMPLEMENT]

#: The three pact boons all pay out on the same line, so it is written once.
_CURSED_DROPS = "an enemy you have cursed drops to 0 hit points or fewer"
_ON_CURSED_DROPS = Trigger(Dropped, when=cursed_by_me, text=_CURSED_DROPS)


@power(
    "p1319",
    level=1,
    cls="warlock",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.RADIANT, Keyword.FEAR],
    attack=Attack(CHA, vs=WILL),
)
def p1319(c: Cast) -> None:
    if c.strike():
        c.damage("3d6", c.cha_mod, dtype=DamageType.RADIANT)
        c.immobilized()
    else:
        c.half_damage("3d6", c.cha_mod, dtype=DamageType.RADIANT)
        c.slowed()
    # The Effect line lands whatever the attack did.
    c.penalty(WILL, 2, until=When.SAVE_ENDS)


@power(
    "p1323",
    level=1,
    cls="warlock",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE],
    attack=Attack(CON, vs=REF),
)
def p1323(c: Cast) -> None:
    if c.strike():
        c.damage("3d10", c.con_mod, dtype=DamageType.FIRE)
    c.ongoing(5, DamageType.FIRE)


@power(
    "p1333",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=ARCANE_IMPLEMENT,
    attack=Attack((CHA, CON), vs=REF),
    basic="ranged",
)
def p1333(c: Cast) -> None:
    # Printed as "Charisma or Constitution", fixed once at 1st level. The
    # header now holds both and `Attack.ability_for` takes whichever this
    # warlock is better at, which is the pick a player makes. The damage
    # line follows it through `c.attack_mod` rather than naming Charisma:
    # the printed line is "+ your attacking ability modifier", so a
    # Constitution warlock added the wrong modifier to every hit.
    if c.strike():
        c.damage("1d10", c.attack_mod)


@power(
    "p1334",
    level=1,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC, Keyword.FEAR],
    attack=Attack(CHA, vs=WILL),
)
def p1334(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.cha_mod, dtype=DamageType.PSYCHIC)
        # The `cf:warlock-f1s5` line: `c.build("star")`
        # answers whether this character took that pact, so the pact
        # number is written rather than dropped.
        c.penalty(WILL, 1 + c.int_mod if c.build("star") else 1)


@power(
    "p1376",
    level=1,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.NECROTIC],
    attack=Attack(CON, vs=WILL),
)
def p1376(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.con_mod, dtype=DamageType.NECROTIC)
        # The `cf:warlock-f1s3` line, `cf:warlock-f1s3`, adds Intelligence.
        c.temp_hp(5 + (c.int_mod if c.build("infernal") else 0), on=c.me)


@power(
    "p1456",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC, Keyword.CHARM],
    attack=Attack(CHA, vs=WILL),
)
def p1456(c: Cast) -> None:
    if c.strike():
        c.damage("1d6", c.cha_mod, dtype=DamageType.PSYCHIC)
        # "You are invisible to the target until the start of your next
        # turn." `c.invisible(to=)` is the one-watcher form and its
        # default duration is the printed one. The note that used to
        # stand here said the engine had no invisibility; it has, and the
        # clause had been silently gone with no `dropped=` to show it.
        c.invisible(to=c.target, on=c.me, until=When.SONT)


@power(
    "p1457",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.RADIANT, Keyword.FEAR],
    attack=Attack((CHA, CON), vs=FORT),
)
def p1457(c: Cast) -> None:
    # Printed as "Charisma or Constitution", fixed at 1st level. See p1333
    # for why the header holds both and the damage reads `c.attack_mod`.
    if not c.strike():
        return
    c.damage("1d6", c.attack_mod, dtype=DamageType.RADIANT)

    victim = c.target
    mine = c.here
    fired = False

    def closing(ev: Moved) -> None:
        # "The first time the target moves closer to you on its next turn."
        nonlocal fired
        if fired or ev.actor != victim:
            return
        if distance(ev.to, mine) >= distance(ev.from_, mine):
            return
        fired = True
        # The extra damage is printed untyped, unlike the hit line.
        c.flat(c.world.rng.roll("1d6").total + c.attack_mod, on=victim, from_attack=False)

    c.watch(Moved, closing, until=When.EOTNT)


@power(
    "p1458",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE],
    attack=Attack(CON, vs=REF),
)
def p1458(c: Cast) -> None:
    if not c.strike():
        return
    c.damage("1d6", c.con_mod, dtype=DamageType.FIRE)

    victim = c.target
    fired = False

    def scorch(ev: DamageApplied) -> None:
        # "The first time you take damage before the end of your next turn."
        nonlocal fired
        if fired or ev.target != c.me or ev.amount <= 0:
            return
        fired = True
        c.flat(
            c.world.rng.roll("1d6").total + c.con_mod,
            dtype=DamageType.FIRE,
            on=victim, from_attack=False)

    c.watch(DamageApplied, scorch, until=When.EONT, on=c.me)


@power(
    "p1459",
    level=1,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE],
    attack=Attack(CHA, vs=REF),
)
def p1459(c: Cast) -> None:
    if c.strike():
        c.damage("2d6", c.cha_mod, dtype=DamageType.FIRE)
        # The `cf:warlock-f1s2` line, `cf:warlock-f1s2`.
        c.penalty("attack", 2 + c.int_mod if c.build("fey") else 2)


@power(
    "p1460",
    level=1,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    # Printed target is "one creature of size Large or smaller". Targets
    # cannot be filtered by size, so the restriction is only written down.
    target=Target("enemy", 1, label="One creature of size Large or smaller"),
    keywords=ARCANE_IMPLEMENT,
    attack=Attack(CON, vs=FORT),
)
def p1460(c: Cast) -> None:
    if c.strike():
        c.damage("2d8", c.con_mod)
        # The `cf:warlock-f1s3` line, `cf:warlock-f1s3`. It replaces the
        # distance rather than adding to it, so it is the smaller number
        # for a warlock with no Intelligence to speak of -- written as
        # printed, not as the better of the two.
        c.slide(1 + c.int_mod if c.build("infernal") else 2)


@power(
    "p1471",
    level=1,
    cls="warlock",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC, Keyword.CHARM],
    attack=Attack(CHA, vs=WILL),
)
def p1471(c: Cast) -> None:
    """The whole Effect line is written now, and its marker was one of four
    different gaps sharing a symbol -- see `#1305`.

    The hold is `c.effect`, a labelled save-ends effect: the label is this
    row's ref, so `c.suffering("p1471")` names who is under it and the
    target owes a save every round until it is out.

    **"You can slide the target 1 square as a minor action" is a line in
    the caster's action menu**, so the menu has to know who the target is.
    `Relation.SUBJECT_OF` is laid *on the hold* rather than set directly,
    which is what makes it come off when the hold does -- a relation set by
    hand outlives the effect and the grant would go on offering a slide of
    a creature that saved out.

    `slide_subject` is the granted word and `actions._movement` builds one
    entry per destination, which is the same shape `pull_grabbed` has had
    since `#888`: the victim comes off a relation and the square is the
    caster's choice.

    **Two timing clauses, and neither is free.** *"Starting on your next
    turn"* is why the grant is not laid here -- it is laid at the caster's
    next `TurnStart`. *"Once per round"* has no per-round store to live in,
    so the grant is taken away when it is spent and put back at the start
    of the caster's next turn; `actions.perform` stamps the word on the
    `ForcedMove` so this watches for its own grant being used rather than
    for any slide of the victim. A minor action is already once a turn, so
    this only shows itself when an action point buys a second one -- which
    is exactly the case the printed words are there for."""
    victim = c.target
    if c.strike():
        c.damage("3d10", c.cha_mod, dtype=DamageType.PSYCHIC)
        c.slide(3)
    else:
        c.half_damage("3d10", c.cha_mod, dtype=DamageType.PSYCHIC)
    if victim is None:
        return
    hold = c.world.effects.apply(
        victim, c.me, When.SAVE_ENDS, label=c.ref, by=c.ref,
        relations=[(Relation.SUBJECT_OF, c.me, victim)],
    )
    if hold is None:
        return
    granted: list[Effect] = []

    def offer() -> None:
        if hold.ended or granted:
            return
        # **`on=c.me`, and this is the second verb in two rows to need
        # it.** `c.grant_action` follows `c.target` -- its docstring says
        # so, because the printed lines of that shape grant an action to
        # somebody -- so the bare call handed the GRANT TO THE VICTIM and
        # the caster's menu stayed empty. `When.ENCOUNTER` rather than
        # `SAVE_ENDS`, because the clock belongs to the hold on the victim
        # and this sits on the caster; the hold's `on_end` revokes it.
        got = c.grant_action(
            "slide_subject", MINOR, on=c.me, until=When.ENCOUNTER,
        )
        if got is not None:
            granted.append(got)

    def spent(ev: ForcedMove) -> None:
        if ev.power != "slide_subject" or ev.source != c.me:
            return
        while granted:
            c.world.effects.end(granted.pop(), "spent for the round")

    def new_round(ev: TurnStart) -> None:
        if ev.ghost or ev.actor != c.me:
            return
        offer()

    hold.subs.append(c.world.bus.on(ForcedMove, spent, owner=c.me))
    hold.subs.append(c.world.bus.on(TurnStart, new_round, owner=c.me))
    hold.on_end.append(lambda: [
        c.world.effects.end(granted.pop(), "the dream ended")
        for _ in list(granted)
    ])


@power(
    "p2094",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    # Prerequisite: `cf:warlock-f1s2` -- `cf:warlock-f1s2`, the build leg
    # `c.build("fey")` reads. It is expressible now, and it is still not
    # written as `requires=`: a Prerequisite is settled when the
    # character is built and `Power.requires` is asked of a creature on
    # a board mid-fight. Whether a warlock holds this row at all is
    # chargen's answer, the same as a feat's gate.
    trigger=_CURSED_DROPS,
    on=_ON_CURSED_DROPS,
)
def p2094(c: Cast) -> None:
    c.instead_of(BOON, lambda: c.teleport(3, who=c.me))


@power(
    "p2095",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    # Prerequisite: `cf:warlock-f1s3`. See p2094.
    trigger=_CURSED_DROPS,
    on=_ON_CURSED_DROPS,
)
def p2095(c: Cast) -> None:
    c.instead_of(BOON, lambda: c.instead_of(
        "temp_hp", lambda: c.temp_hp(c.level, on=c.me)))


@power(
    "p222",
    level=1,
    cls="warlock",
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.COLD],
)
def p222(c: Cast) -> None:
    c.temp_hp(10 + c.int_mod, on=c.me)
    # An aura 1 for the board to draw, and the bite hung off turn starts --
    # the printed line only fires for an enemy *starting* its turn adjacent,
    # so `hazard`, which also bites on entry, would be too generous.
    c.aura(1, until=When.ENCOUNTER)
    mine = c.me

    def chill(ev: TurnStart) -> None:
        if ev.ghost or ev.actor == mine:
            return
        if ev.actor in c.enemies() and c.adjacent(ev.actor):
            c.flat(
                c.world.rng.roll("1d6").total + c.con_mod,
                dtype=DamageType.COLD,
                on=ev.actor, from_attack=False)

    c.watch(TurnStart, chill, until=When.ENCOUNTER, on=c.me)


def one_d20_bonus(c: Cast) -> None:
    """"A +1 bonus to any single d20 roll you make during your next turn."

    Shared with `f292`, which prints the same sentence again on top of this
    one, so the shape lives here rather than twice.

    **Four holds and one shared ender**, which is the whole of the
    difficulty. Each key already spends itself at the moment it is *read*:
    `c.bonus(once=True)` watches `AttackRolled` for `attack`, `SavingThrow`
    for `save` and `SkillCheck` for `skill` and `ability_check`, and its own
    comment records that getting that pairing wrong six times is why an
    unrecognised key now refuses rather than guesses. But `once=` is per
    hold, so four of them are four bonuses where the card gives one. The
    ender is what makes them a single roll's worth, and `c.end_effect`'s
    docstring names this as the sanctioned shape.

    **Four keys because there are four readers**, and a single key would
    reach only one of them: `skills.modifier` totals `skill:<name>` plus
    `skill`, `skills.ability_check` totals the ability's own word plus
    `ability_check`, `Effects.roll_saves` totals `save`, and none of those
    sees `attack`.

    Every one of the four is read **before** the ender can fire, which is
    what makes the roll that spends the bonus the roll that got it: the
    attack and save totals are summed before their events are announced,
    and both check paths total inside the resolve callback `Bus.emit` runs
    between the two windows. `Effects.end` is idempotent, so a key firing
    its own spend before the shared ender reaches it costs nothing.

    Untyped and stacking, which is the printed "cumulative": three drops in
    one window lay three sets and the roll that spends them all adds +3.
    """
    me = c.me
    holds = [
        hold
        for key in ("attack", "save", "skill", "ability_check")
        if (hold := c.bonus(key, 1, on=me, until=When.EONT, once=True))
        is not None
    ]
    if not holds:
        return

    def spend(ev: Any) -> None:
        # `attacker` on an attack roll, `actor` on a save or a check. Both
        # asked, because somebody else's roll must not spend this.
        if (getattr(ev, "attacker", None) != me
                and getattr(ev, "actor", None) != me):
            return
        for hold in holds:
            c.end_effect(hold, why="spent on a d20 roll")

    for event in (AttackRolled, SavingThrow, SkillCheck):
        c.watch(event, spend, until=When.EONT, on=me, label=c.ref)


# `p2263` is **the same printed card** as `cf:warlock-f1c10`, and is declared
# in `features/warlock.py` -- the leg's own ref, which the star pact grants.
# Camille's call, 2026-11-01: *"Declare one side only"*. 78 of the 80 cards
# reachable under two refs already do, so declaring both was the anomaly.
# `#1043`.
#
# The comment that used to sit in this header is the whole reason the issue
# existed: it read `# Prerequisite: `cf:warlock-f1s5`. See p2094.` -- the printed
# prerequisite recorded where nothing reads it. The twin says the same thing
# in the one place that is enforced, `requires=on_leg("star")`, and a
# `requires=` here could not have helped: `chargen.meets` is build-time and
# `Power.requires` is asked mid-fight, so the card would have been dealt and
# then refused. `#1044` is the missing column.
#
# The twin is also the richer body, which is why this is the side that goes.
# It lays all four keys a d20 modifier is read under, reads `amount_for` so
# an item can raise the bonus, and offers the payout under `BOON` so a card
# can trade it away. This row laid `one_d20_bonus` and nothing else -- that
# helper stays, because `feats/warlock.py` calls it too.
