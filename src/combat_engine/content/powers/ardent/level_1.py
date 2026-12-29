"""Ardent, level 1.

Every at-will here prints an Augment 1 and an Augment 2 line, bought with
power points through `augment`. A clause that rewrites the **header** -- the
burst two of these turn into -- is not written in a body either, because
targets are picked before the body runs. Those clauses are declared in the
header as `augments=`, which settles the spend above targeting; the ones
that only change a die or add a rider stay in the body where they were.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.powers.augment import augment
from combat_engine.engine import (
    AC,
    AT_WILL,
    CHA,
    DAILY,
    EACH_OTHER,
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
    AttackDeclared,
    Augment,
    Cast,
    CloseBurst,
    Condition,
    DamageRolled,
    DamageType,
    Hit,
    Keyword,
    Melee,
    Miss,
    MoveEnd,
    Position,
    SavingThrow,
    TurnStart,
    When,
    by_melee,
    power,
    spread,
)
from combat_engine.engine.types import ActionType

PSIONIC_WEAPON = [Keyword.PSIONIC, Keyword.WEAPON]
DEFENCES = (AC, FORT, REF, WILL)


def _friends(c: Cast, radius: int, *, of: int | None = None, mine: bool = False) -> list[int]:
    """Allies within `radius` of `of` (the caster by default).

    `side="ally"` leaves the caster out, which is "one ally"; `mine=True`
    is the half of the fork printing "you or one ally", and `"team"` is the
    same pool with the caster in it.
    """
    return c.within(radius, of=of, side="team" if mine else "ally")


def _pick(c: Cast, pool: list[int], prompt: str) -> int | None:
    return c.choose(sorted(pool), prompt) if pool else None


def _vs_opportunity(ctx: dict[str, Any]) -> bool:
    """"To opportunity attack rolls and damage rolls". Both contexts carry the
    flag, which is what lets one predicate gate both halves."""
    return bool(ctx.get("opportunity"))


@power(
    "p10274",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.HEALING, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
)
def p10274(c: Cast) -> None:
    """Augment 1 pulls a *dying* ally back instead of handing out temporary
    hit points, so with nobody down it heals nobody -- that is the clause, not
    a hole. Augment 2 is 2[W] and a healing surge, whosever it is."""
    spent = augment(c)
    if not c.strike():
        return
    c.damage(c.w(2) if spent == 2 else c.w(), c.cha_mod)
    if spent == 2:
        who = _pick(c, _friends(c, 5, mine=True), "who spends a healing surge")
        if who is not None and c.may("spend a healing surge", who=who):
            c.surge(on=who)
    elif spent == 1:
        down = [a for a in _friends(c, 5) if c.is_(Condition.DYING, on=a)]
        ally = _pick(c, down, "which dying ally is pulled back")
        if ally is not None:
            c.heal(c.cha_mod, on=ally)
    else:
        ally = _pick(c, _friends(c, 5), "who gains temporary hit points")
        if ally is not None:
            c.temp_hp(c.level // 2 + c.cha_mod, on=ally)


@power(
    "p10275",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
)
def p10275(c: Cast) -> None:
    """Augment 2 is 2[W] and a save for everybody within 5.

    Augment 1 is not offered: its bonus applies only when the save is against
    a charm or a fear effect, and an `Effect` carries a label and no keywords
    -- `c.save(against=)` matches the label by substring, which for every one
    of these is the ref of the row that laid it. The gate would be false for
    every charm in the game."""
    spent = augment(c, 2)
    if not c.strike():
        return
    c.damage(c.w(2) if spent else c.w(), c.cha_mod)
    if spent:
        for who in _friends(c, 5, mine=True):
            c.save(on=who)
        return
    who = _pick(c, _friends(c, 5, mine=True), "who makes a saving throw")
    if who is not None:
        c.save(on=who)


@power(
    "p10276",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
)
def p10276(c: Cast) -> None:
    """Augment 1 swaps the +1 on everything for a Wisdom-sized bonus to Will
    alone; Augment 2 is 2[W] and +2 to every ally within 5."""
    spent = augment(c)
    if not c.strike():
        return
    c.damage(c.w(2) if spent == 2 else c.w(), c.cha_mod)
    if spent == 2:
        for ally in _friends(c, 5):
            for d in DEFENCES:
                c.bonus(d, 2, on=ally, until=When.EONT, kind="power")
        return
    ally = _pick(c, _friends(c, 5), "who is shielded")
    if ally is None:
        return
    if spent:
        c.bonus(WILL, c.wis_mod, on=ally, until=When.EONT, kind="power")
    else:
        for d in DEFENCES:
            c.bonus(d, 1, on=ally, until=When.EONT, kind="power")


@power(
    "p10277",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.CHARM],
    attack=Attack(CHA, vs=WILL),
)
def p10277(c: Cast) -> None:
    """The hold is the watch itself, owned by the target so the target rolls the
    save. The swing is offered after the trigger's own attack has resolved,
    which is what the `AFTER` window on `AttackDeclared` is."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(2), c.cha_mod)
        c.dazed(until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), c.cha_mod)

    def riposte(ev: AttackDeclared) -> None:
        if ev.attacker != victim:
            return
        ally = _pick(c, _friends(c, 1, of=victim), "who strikes back")
        if ally is not None:
            c.grant_attack(ally, on=victim)

    c.watch(AttackDeclared, riposte, on=victim, until=When.SAVE_ENDS)


@power(
    "p10278",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[
        Keyword.PSIONIC,
        Keyword.WEAPON,
        Keyword.TELEPORTATION,
        Keyword.ZONE,
    ],
    attack=Attack(CHA, vs=AC),
)
def p10278(c: Cast) -> None:
    """The last printed sentence -- "once per round as a free action you can
    teleport a creature within the zone 3 squares" -- is `p10278c0`, declared
    below and granted for as long as the zone stands.

    **The old note called it "an untriggered free action with no event
    behind it", and that is a description of a ROW rather than of a gap.**
    `actions.legal` offers a free-action row with no trigger the same way
    it offers a standard one; what was missing was something to offer.
    The once-per-round is `c.latch`, which is where a cadence belongs --
    the zone's duration cannot say it, because the zone outlives the round.
    """
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(), c.cha_mod)
    else:
        c.half_damage(c.w(), c.cha_mod)

    vacated = c.there
    c.teleport(c.wis_mod, who=victim)
    ally = _pick(c, _friends(c, 1, of=victim), "who strikes the vacated flank")
    if ally is not None:
        c.grant_attack(ally, on=victim)

    # **Labelled, because the granted row has to find it.** A zone laid
    # with no label is anonymous and `p10278c0` could not tell this one
    # from any other standing on the board.
    c.zone({vacated}, label=c.ref, until=When.EONT)
    c.grant_row("p10278c0", on=c.me, until=When.EONT)
    pull_range = spread({vacated}, 3)

    def tug(ev: TurnStart) -> None:
        if ev.actor in c.in_squares(pull_range):
            c.pull(1, on=ev.actor, anchor=vacated)

    c.watch(TurnStart, tug, until=When.EONT)


@power(
    "p11061",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.FEAR, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
    augments=(
        Augment(1),
        Augment(2, reach=CloseBurst(1), target=EACH_OTHER),
    ),
)
def p11061(c: Cast) -> None:
    """Augment 1 narrows the penalty to Will and sizes it off Constitution.

    Augment 2 is the same Constitution-sized penalty across every defence,
    against each creature in a close burst -- a target line the base card
    has not got, so it is declared in the header and settled before the
    burst is aimed rather than chosen by a body that runs once per target
    already picked."""
    spent = augment(c, 1, 2)
    if c.strike():
        c.damage(c.w(), c.cha_mod)
        if spent == 1:
            c.penalty(WILL, 1 + c.con_mod, until=When.EONT)
        elif spent == 2:
            for d in DEFENCES:
                c.penalty(d, 1 + c.con_mod, until=When.EONT)
        else:
            for d in DEFENCES:
                c.penalty(d, 2, until=When.EONT)


@power(
    "p11062",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.AUGMENTABLE],
)
def p11062(c: Cast) -> None:
    """No attack line of its own -- the ally swings. The vulnerability hangs off
    a watch because `c.grant_attack` reports that the swing happened, not that
    it landed. Augment 1 narrows the vulnerability to psychic and sizes it off
    Charisma. Augment 2 takes the swing from anyone within 5 and shifts them
    in first: the printed shift names its destination rather than a distance,
    so it is allowed the ally's speed to get there."""
    spent = augment(c)
    victim = c.target
    ally = _pick(c, _friends(c, 5 if spent == 2 else 1), "who swings")
    if victim is None or ally is None:
        return
    if spent == 2:
        beside = c.world.get(victim, Position)
        if beside is not None:
            near = spread({beside.square}, 1)
            reach = c.world.reachable_squares(ally, c.speed_of(ally))
            spots = sorted(sq for sq in reach if sq in near)
            if spots:
                c.shift(c.speed_of(ally), who=ally, to=spots[0])

    def opening(ev: Hit) -> None:
        if ev.attacker != ally or ev.target != victim:
            return
        if spent == 1:
            c.vulnerable(1 + c.cha_mod, DamageType.PSYCHIC, on=victim, until=When.EONT)
        elif spent == 2:
            c.vulnerable(1 + c.cha_mod, on=victim, until=When.EONT)
        else:
            c.vulnerable(2, on=victim, until=When.EONT)

    c.watch(Hit, opening, until=When.EOT, once=True)
    c.grant_attack(ally, on=victim, damage_bonus=c.roll("1d8") if spent == 2 else 0)


@power(
    "p11063",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=PSIONIC_WEAPON,
    attack=Attack(CHA, vs=AC),
)
def p11063(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(2), c.cha_mod)
    else:
        c.half_damage(c.w(2), c.cha_mod)

    def reward(ev: Hit) -> None:
        if ev.target == victim and ev.attacker in (c.me, *c.allies()):
            c.shift(1, who=ev.attacker)

    c.watch(Hit, reward, until=When.ENCOUNTER, waits=True)


@power(
    "p11064",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=PSIONIC_WEAPON,
    attack=Attack(CHA, vs=AC),
)
def p11064(c: Cast) -> None:
    """"While adjacent to you" is a gate on the modifier rather than an aura,
    since an aura cannot carry a bonus. `c.bonus` takes no sustain cost, so the
    hold carries it and re-lays the bonuses each time it is sustained."""
    if c.strike():
        c.damage(c.w(2), c.cha_mod)
    else:
        c.half_damage(c.w(2), c.cha_mod)
    if not c.last:
        return

    def buff() -> None:
        for ally in c.allies():
            c.bonus(
                "attack", 1, on=ally, until=When.EONT,
                when=lambda _ctx, a=ally: c.adjacent(to=a), kind="power")
            if c.con_mod:
                c.bonus(
                    "damage", c.con_mod, on=ally, until=When.EONT,
                    when=lambda _ctx, a=ally: c.adjacent(to=a), kind="power")

    buff()
    hold = c.effect(c.ref, until=When.SUSTAIN, on=c.me, sustain=MINOR)
    c.on_sustain(hold, buff)


@power(
    "p11065",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=PSIONIC_WEAPON,
    attack=Attack(CHA, vs=AC),
)
def p11065(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(2), c.cha_mod)
        c.penalty("attack", c.wis_mod, until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), c.cha_mod)
        if c.wis_mod // 2:
            c.penalty("attack", c.wis_mod // 2, until=When.SAVE_ENDS)

    def console(ev: Miss) -> None:
        if ev.attacker != victim or not by_melee(c.world, c.me, ev):
            return
        who = _pick(c, _friends(c, 1, mine=True), "who gains temporary hit points")
        if who is not None:
            c.temp_hp(5 + c.level // 2, on=who)

    c.watch(Miss, console, until=When.ENCOUNTER)


@power(
    "p12933",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
)
def p12933(c: Cast) -> None:
    """Augment 1 hands an ally a save each time the target saves -- read off
    `SavingThrow.saved`, which is the only place a successful save is visible.
    Augment 2 is 2[W] and charges *every* hit rather than the next one, which
    is the same watch without the latch."""
    spent = augment(c)
    victim = c.target
    if victim is None or not c.strike():
        return
    c.damage(c.w(2) if spent == 2 else c.w(), c.cha_mod)

    def punish(ev: Hit) -> None:
        if ev.target == victim:
            c.flat(c.con_mod, on=victim, from_attack=False)

    def armed(ev: DamageRolled) -> None:
        if ev.source == victim:
            c.watch(Hit, punish, until=When.EONT, once=spent != 2)

    c.watch(DamageRolled, armed, until=When.SONT, once=True)
    if spent != 1:
        return

    def relieved(ev: SavingThrow) -> None:
        if ev.actor != victim or not ev.saved:
            return
        who = _pick(c, _friends(c, 5), "who else shakes something off")
        if who is not None:
            c.save(on=who, bonus=c.con_mod)

    c.watch(SavingThrow, relieved, until=When.SONT)


@power(
    "p12934",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
)
def p12934(c: Cast) -> None:
    """Augment 2 is written; Augment 1 is not, and only 2 is offered.

    **Augment 2 is written now that `c.reroll_attack` takes `ev=`.** The
    reroll is handed to the next ally who misses, which is a watcher, and a
    watcher has no `c.trigger` -- so the roll has to be named rather than
    inferred. `ev=` does that.

    **And the reroll buys something here, which is the part worth stating.**
    A reroll after the power has resolved pays nothing -- that is #775, and
    three rows are blocked on it. This one answers the **`Miss`**, which
    `resolve.attack` emits inside a loop that re-announces as a `Hit` when
    `result.hit` changes, so a new number that reaches the defence turns the
    miss into a real hit with its riders. The window is the whole
    difference.

    **Augment 2 replaces the ally's bonus rather than adding to it.**
    Augment 1 prints "As above, and ..."; Augment 2 restates the damage and
    gives a different second sentence, so the +2 is the un-augmented form's
    clause and does not apply at 2.

    Augment 1 is left out of the offer, which is what `augment`'s own
    docstring says to do: it strips concealment *and* invisibility, and the
    second half is a `HIDDEN_FROM` relation that only `c.see_invisible`
    answers -- and that sits on whoever is looking rather than on the
    creature being looked at, so half the clause has no subject. It stays
    in `docs/blocked.json`."""
    spent = augment(c, 2)
    victim = c.target
    if victim is None or not c.strike():
        return
    c.damage(c.w(), c.cha_mod)
    if spent == 2:
        me, taken = c.me, [False]

        def fumbled(ev: Miss) -> None:
            """The **next** ally within 5 to miss this target, once."""
            if taken[0] or ev.target != victim or ev.attacker == me:
                return
            if ev.attacker not in _friends(c, 5):
                return
            taken[0] = True
            c.reroll_attack(ev=ev)

        c.watch(Miss, fumbled, until=When.SONT, label=c.ref)
        return
    pool = set(_friends(c, 1)) | set(_friends(c, 1, of=victim))
    ally = _pick(c, list(pool), "who gains the opening")
    if ally is not None:
        c.bonus(
            "attack", 2, on=ally, until=When.SONT,
            when=lambda ctx: ctx.get("target") == victim, kind="power")


@power(
    "p12935",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
    augments=(
        Augment(1),
        Augment(2, reach=CloseBurst(1), target=EACH_OTHER),
    ),
)
def p12935(c: Cast) -> None:
    """Augment 1 adds -2 to the target's opportunity attack and damage rolls;
    both contexts carry `opportunity`, so both halves are a gate rather than
    an approximation.

    Augment 2 turns the swing into a close burst, which is a header line and
    is declared as one. Its second sentence -- anybody who *starts its turn*
    adjacent to you is slowed -- is a watcher rather than a rider on the
    hit, because the creatures it catches are not the ones the burst hit.

    Its first sentence is an aura, which is what "while adjacent to you"
    means: a radius-1 zone that follows the ardent, with `c.grants_in`
    hanging the penalty on whoever is standing in it and taking it back
    when they leave. That is the scoping a plain `c.penalty(until=)`
    cannot do -- a duration runs on the clock and this runs on the
    geometry -- and it catches the enemy who walks up next round, which a
    loop over whoever is adjacent now would not. Untyped, because the
    card prints no word in front of "penalty"."""
    spent = augment(c, 1, 2)
    if spent == 2 and c.first:
        me = c.me

        def crowding(ev: TurnStart) -> None:
            if ev.actor != me and c.adjacent_to(me, ev.actor):
                c.slowed(on=ev.actor, until=When.EOT)

        c.watch(TurnStart, crowding, until=When.EONT, label="p12935")
        crowd = c.aura(1, label=c.ref, until=When.EONT)
        c.grants_in(crowd, "damage", -c.con_mod, side="enemy", kind="untyped")
    if c.strike():
        c.damage(c.w(), c.cha_mod)
        c.slowed(until=When.EONT)
        if spent == 1:
            c.penalty("attack", 2, until=When.EONT, when=_vs_opportunity)
            c.penalty("damage", 2, until=When.EONT, when=_vs_opportunity)


@power(
    "p12936",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=PSIONIC_WEAPON,
    attack=Attack(CHA, vs=AC),
)
def p12936(c: Cast) -> None:
    """"Whenever the target takes a move action" is `ActionSpent`, which is the
    only event that announces a plain walk."""
    from combat_engine.engine.events import ActionSpent
    from combat_engine.engine.types import ActionType as _A

    victim = c.target
    if victim is None:
        return

    def nudge() -> None:
        who = _pick(c, _friends(c, 20, mine=True), "who shifts")
        if who is not None and c.can_see(who):
            c.shift(2, who=who)

    if c.strike():
        c.damage(c.w(2), c.cha_mod)
    else:
        c.half_damage(c.w(2), c.cha_mod)
    nudge()

    def on_move(ev: ActionSpent) -> None:
        if ev.actor == victim and ev.cost is _A.MOVE:
            nudge()

    c.watch(ActionSpent, on_move, on=victim, until=When.SAVE_ENDS)


@power(
    "p12937",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[
        Keyword.PSIONIC,
        Keyword.WEAPON,
        Keyword.PSYCHIC,
        Keyword.ILLUSION,
    ],
    attack=Attack(CHA, vs=AC),
)
def p12937(c: Cast) -> None:
    """All four printed clauses land, and two of them could not be said before.

    This note read "two of the four printed clauses are dropped" while the
    header declared **no marker at all**, so the row reported finished and
    `todo.py` had nothing to count. Both halves of that are fixed: the
    clauses are written and there is nothing left to mark.

    What they needed were the two sides nothing could express.
    `c.no_advantage(gains=True)` is "cannot gain combat advantage" -- the
    plain verb is about *granting* it, which is a different creature's
    problem. `c.cannot_flank` is "cannot flank with its allies", and it is
    genuinely not the first clause over again: flanking's only printed
    payout is the advantage, so denying the advantage looks like denying
    the flank, but "one creature you're flanking" narrows a Target line and
    "you must be flanked" is a Requirement, and a creature barred only from
    the advantage still satisfies both.

    The aftereffect rides on the hold's `on_end`. `#1299`."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(), c.cha_mod)
    hold = c.grants_advantage(until=When.SAVE_ENDS, to="team")
    # The two the hold's own duration has to carry: both run while the
    # effect does, so they take `When.SAVE_ENDS` beside it rather than the
    # end-of-turn default.
    c.no_advantage(gains=True, on=victim, until=When.SAVE_ENDS)
    c.cannot_flank(on=victim, until=When.SAVE_ENDS)
    if hold is not None:
        hold.on_end.append(lambda: c.flat(10, dtype=DamageType.PSYCHIC, on=victim))


@power(
    "p12938",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=AC),
)
def p12938(c: Cast) -> None:
    """The allies' bonuses run to the end of the encounter but read the hold,
    because a save-ends modifier parked on an ally would be the *ally's* save."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(2), c.cha_mod, dtype=DamageType.PSYCHIC)
        c.push(1)
    else:
        c.half_damage(c.w(2), c.cha_mod, dtype=DamageType.PSYCHIC)
    hold = c.effect(c.ref, until=When.SAVE_ENDS)

    def live(ally: int) -> bool:
        return hold is not None and not hold.ended and c.adjacent_to(victim, ally)

    for ally in c.allies():
        c.bonus(
            "attack", 1, on=ally, until=When.ENCOUNTER,
            when=lambda _ctx, a=ally: live(a), kind="power")
        c.bonus(
            "damage", 2, on=ally, until=When.ENCOUNTER,
            when=lambda _ctx, a=ally: live(a), kind="power")


@power(
    "p12939",
    level=1,
    cls="ardent",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.WEAPON, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=AC),
)
def p12939(c: Cast) -> None:
    """"Your Wisdom or Constitution modifier" is a standing choice the character
    made once; the better of the two is taken."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(), c.cha_mod, dtype=DamageType.PSYCHIC)
    else:
        c.half_damage(c.w(), c.cha_mod, dtype=DamageType.PSYCHIC)
    c.ongoing(5, DamageType.PSYCHIC)
    amount = max(c.wis_mod, c.con_mod)

    def payout(ev: SavingThrow) -> None:
        if ev.actor != victim or amount <= 0:
            return
        foe = _pick(c, c.enemies(), "who takes the backlash")
        if foe is not None:
            c.flat(amount, dtype=DamageType.PSYCHIC, on=foe)
        friend = _pick(c, _friends(c, 20, mine=True), "who is mended")
        if friend is not None:
            c.heal(amount, on=friend)

    c.watch(SavingThrow, payout, on=victim, until=When.SAVE_ENDS)


@power(
    "p13780",
    level=1,
    cls="ardent",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*PSIONIC_WEAPON, Keyword.AUGMENTABLE],
    attack=Attack(CHA, vs=AC),
    #: *"You can use this power unaugmented as a melee basic attack."*
    #: "As" and not "in place of", which 4e means differently -- see
    #: `Power.basic`, which carries Camille's wording -- so this row **is**
    #: a melee basic attack and collects a "with basic attacks" modifier.
    #: `basic_at` is the printed word *unaugmented*: augment it and it is
    #: an ordinary power again. #1298.
    basic="melee",
    basic_at=(0,),
)
def p13780(c: Cast) -> None:
    """"Cannot shift" is `c.cannot_shift`, not `c.immobilized`: the target still walks.
    Augment 1 adds -2 on any attack that includes you as a target, gated on
    the attack context's `target`. Augment 2 is 2[W] and pays somebody a shift
    each time the target moves."""
    spent = augment(c)
    me = c.me
    victim = c.target
    if c.strike():
        c.damage(c.w(2) if spent == 2 else c.w(), c.cha_mod)
        c.cannot_shift(until=When.EONT)
        if spent == 1:
            c.penalty(
                "attack", 2, until=When.EONT,
                when=lambda ctx: ctx.get("target") == me,
            )
        elif spent == 2 and victim is not None:

            def followed(ev: MoveEnd) -> None:
                if ev.actor != victim:
                    return
                who = _pick(c, _friends(c, 5, mine=c.able(ActionType.FREE)), "who slips a square")
                if who is not None:
                    c.shift(1, who=who)

            c.watch(MoveEnd, followed, until=When.EONT, on=victim, label=c.ref)
    if c.first:
        c.note(f"{c.ref}: telepathic contact with the target out to 5 squares")


@power(
    "p10278c0",
    level=1,
    cls="",
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC, Keyword.TELEPORTATION],
)
def p10278c0(c: Cast) -> None:
    """"Once per round as a free action, you can teleport a creature within
    the zone 3 squares."

    `p10278`'s last sentence -- as amended, the errata replaces *"as a free
    action"* with *"once per round as a free action"* and the row takes the
    amended wording. Granted while the zone stands, `cls=""` so it joins no
    ardent draw.

    **The cadence is a latch and not a duration.** The zone lasts until the
    end of the caster's next turn, which spans two rounds, so a grant with
    `uses=1` would have allowed one teleport for the whole zone and a bare
    grant unlimited ones. `c.latch` is keyed on the payment window, which
    is what "once per round" names.

    *Within the zone*, not within 3 squares of it -- that is the pull
    clause's range and a different sentence. The teleport is 3 squares and
    the creature may be anybody's: the card says "a creature".
    """
    if c.latched(c.ref):
        return
    mine = _zone_of(c)
    if mine < 0:
        return
    inside = [who for who in c.world.zones.occupants(mine) if who != c.me]
    if not inside:
        return
    victim = c.choose(inside, f"{c.ref}: who the zone throws")
    if victim is None:
        return
    c.latch(c.ref)
    c.teleport(3, who=victim)


def _zone_of(c: Cast) -> int:
    """The zone `p10278` laid, by entity id.

    `Zones.all` answers a list of `(eid, Zone)` and not a mapping, and
    `Zones.occupants` takes that **entity** id -- not the id of the effect
    carrying the zone, which is the mistake a reader makes once: keyed on
    the effect the set is always empty and the row refuses every teleport
    while looking finished.
    """
    for eid, zone in c.world.zones.all():
        if zone.owner == c.me and zone.label == "p10278":
            return eid
    return -1
