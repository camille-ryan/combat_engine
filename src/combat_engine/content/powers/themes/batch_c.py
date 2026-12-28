"""Theme powers, batch C: fourteen themes.

Two phrases run through the whole batch and neither is in the engine.

**"Primary ability vs. AC."** A theme does not know which class took it, so
its attack line names no ability at all. `Attack` needs one or a printed
number, so the header names Strength and the roll carries the difference to
the character's largest modifier as `plus=` -- the shape `general_k` settled
on for "your highest ability modifier". For *primary* that stand-in is right
for most builds and generous for a few, so those rows carry
`c.attack_ability()` the way `f3248` does.

**"Highest ability modifier"** is exact, not a stand-in: `_best` is what the
card says. Those rows carry no marker for it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from combat_engine.content.monsters.level_11.skirmishers_sc import _through_them
from combat_engine.engine import (
    AC,
    AREA_OR_CLOSE,
    AT_WILL,
    DAILY,
    DEFENCES,
    EACH_ALLY,
    EACH_CREATURE,
    EACH_ENEMY,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    STR,
    WILL,
    YOU_OR_ONE_ALLY,
    ActionType,
    AreaBurst,
    Attack,
    AttackDeclared,
    AttackRolled,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageRolled,
    DamageType,
    Dropped,
    EffectApplied,
    Healed,
    Health,
    Hit,
    Keyword,
    Melee,
    MeleeOrRanged,
    Miss,
    Moved,
    Pick,
    PowerUsed,
    Ranged,
    SavingThrow,
    SkillCheck,
    SurgeSpent,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    ally_within,
    both,
    by_me,
    by_melee,
    by_ranged,
    check_failed,
    either,
    enemy_within,
    leaves_me_out,
    my_check,
    power,
    query,
    targets_me,
)
from combat_engine.engine.components import Companion
from combat_engine.engine.dsl import Range

if TYPE_CHECKING:
    from combat_engine.engine.ecs import World

ONE_ALLY = Target("ally", 1)
ANY_CREATURE = Target("any", 1)


def _best(c: Cast) -> int:
    """The character's largest ability modifier. The header names one
    ability, so the roll carries the difference as `plus=`."""
    return max(
        c.str_mod, c.con_mod, c.dex_mod, c.int_mod, c.wis_mod, c.cha_mod
    )


def _familiar_placed(world: World, eid: int) -> bool:
    """Is `p16566`'s alternate origin the familiar, and is it standing?

    A `requires_alt` gate, so it gets `(world, eid)` and no `Cast` and reads
    the component rather than calling `c.familiar`.

    **Not `query.familiar_of`, and that is the whole of this function.**
    That reader prefers a companion whose `kind` is a familiar and *falls
    back to whatever single companion the creature has*, which is right for
    the classes it was written for and wrong for a theme: a shaman taking
    x7_999 keeps a spirit, and `familiar_of` hands the spirit back. So does
    `dsl.measured_from`, which takes the **first** owned companion with a
    square and cannot be told a kind -- so a reach aimed from "the
    familiar" would be aimed from the spirit instead, which is a square the
    card does not offer. Caught on `audit.board`, which puts a spirit on
    every caster.

    Hence "exactly one, and it is a familiar": that is the condition under
    which `measured_from` is guaranteed to return the body the card names.
    Two placed companions close the branch rather than guess, which is the
    clause `dsl.measured_from(kind=)` is marked for.
    """
    mine = [
        e for e in world.having(Companion)
        if world.get(e, Companion).owner == eid and query.squares(world, e)
    ]
    return len(mine) == 1 and world.get(mine[0], Companion).kind == "familiar"


def _lonely(c: Cast) -> bool:
    """"While you are not adjacent to any of your allies." `side="ally"`
    leaves the caster out, which is what the sentence asks about."""
    return not c.within(1, side="ally")


def _lonely_now(world: World, eid: int) -> bool:
    """The same question from a trigger or a `requires=`, which get no
    `Cast`."""
    return not any(
        query.adjacent(world, eid, friend) for friend in query.allies(world, eid)
    )


_SOCIAL = my_check("bluff", "diplomacy", "intimidate", "streetwise")


def _is_social(world: World, me: int, ev: Any) -> bool:
    """One of the four skills the card names, whoever rolled it."""
    return getattr(ev, "skill", "") in (
        "bluff", "diplomacy", "intimidate", "streetwise",
    )


def _ally_i_enabled(world: World, me: int, ev: Any) -> bool:
    """An ally spending a surge that **I** caused -- p16053's printed half.

    `SurgeSpent.source` is who caused the spend and `actor` is who paid it
    (#386). A creature paying on its own account is its own source, so "I
    enabled it" is a source of me and a spender who is not me.
    """
    from combat_engine.engine.query import allies

    spender = getattr(ev, "actor", None)
    return (
        getattr(ev, "source", 0) == me
        and spender is not None
        and spender != me
        and spender in allies(world, me)
    )


def _power_bonus_i_gave(world: World, me: int, ev: Any) -> bool:
    """"You grant an ally a power bonus" -- p16053's other printed half.

    `EffectApplied` says who laid the hold, on whom and under what label, and
    nothing about what it carries. It does not have to: `Effects.apply` files
    the effect and installs its modifiers **before** it announces, so the
    hold being announced is already in `world.effects.of(ev.target)` and
    `Mod.kind` is the word the card prints in front of "bonus".

    Matched by label, which is the only thing tying the announcement to one
    of the target's live effects -- without it a standing power bonus laid
    three rounds ago would answer for every effect that lands afterwards.
    """
    from combat_engine.engine.query import allies

    who = getattr(ev, "target", None)
    if getattr(ev, "source", None) != me or who is None or who == me:
        return False
    if who not in allies(world, me):
        return False
    label = getattr(ev, "label", "")
    return any(
        eff.label == label
        and any(mod.kind == "power" and mod.value > 0 for _on, mod in eff.mods)
        for eff in world.effects.of(who)
    )


# ---------------------------------------------------------------- x7_643 --
# Every attack prints "either you do this, or your allies do that". The
# choice is a real one and `c.choose` is where it goes; a headless run takes
# the first option, which is the half that acts on the caster.


@power("p11778", level=0, cls="x7_643", usage=ENCOUNTER, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.MARTIAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p11778(c: Cast) -> None:
    if not c.strike(plus=_best(c) - c.attack_mod):
        return
    c.damage(c.w(), _best(c))
    if c.choose(["you shift 4", "each ally within 5 shifts 2"]) == "you shift 4":
        c.shift(4, who=c.me)
        return
    for friend in c.within(5, side="ally"):
        c.shift(2, who=friend)


@power("p11781", level=2, cls="x7_643", usage=ENCOUNTER, action=FREE,
       reach=CloseBurst(5), target=NO_TARGET, keywords=[Keyword.MARTIAL],
       trigger="you or an ally in the burst dislikes a social skill check",
       on=Trigger(
           SkillCheck,
           both(either(_SOCIAL, ally_within(5)), _is_social),
           "you or an ally in the burst makes a social check",
       ))
def p11781(c: Cast) -> None:
    """Two printings of one clause: your own check is raised after the die
    is down, an ally's is rolled again. `c.boost_check` is the first and
    `c.reroll_check` the second, and which applies is who rolled.

    `ally_within` leaves the caster out by design, so it cannot carry "you
    or an ally" on its own -- the caster's own half is `my_check`, and
    without it the `c.me` branch below would never have run."""
    if getattr(c.trigger, "actor", None) == c.me:
        c.boost_check(3)
    else:
        c.reroll_check(keep="best")


@power("p11782", level=3, cls="x7_643", usage=ENCOUNTER, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.MARTIAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p11782(c: Cast) -> None:
    """The Effect line runs whether or not the attack landed."""
    if c.strike(plus=_best(c) - c.attack_mod):
        c.damage(c.w(2), _best(c))
        c.slowed()
    if c.choose(["you shift your speed", "each ally within 2 shifts half"]) \
            == "you shift your speed":
        c.shift(c.speed_of(c.me), who=c.me)
        return
    for friend in c.within(2, side="ally"):
        c.shift(c.speed_of(friend) // 2, who=friend)


@power("p11786", level=5, cls="x7_643", usage=DAILY, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.MARTIAL, Keyword.WEAPON, Keyword.RELIABLE],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p11786(c: Cast) -> None:
    foe = c.target
    if not c.strike(plus=_best(c) - c.attack_mod):
        return
    c.damage(c.w(2), _best(c))
    c.dazed(until=When.SAVE_ENDS)
    if c.choose(["you attack it", "two allies each attack"]) == "you attack it":
        c.basic(on=foe)
        return
    others = [e for e in c.enemies() if e != foe]
    for friend in c.within(5, side="ally")[:2]:
        if others:
            c.grant_attack(friend, on=others.pop(0))


@power("p11789", level=6, cls="x7_643", usage=ENCOUNTER, action=REACTION,
       reach=CloseBurst(2), target=NO_TARGET, keywords=[Keyword.MARTIAL],
       trigger="an enemy in the burst you can see misses you with a melee attack",
       on=Trigger(Miss, both(targets_me, enemy_within(2), by_melee),
                  "an enemy within 2 misses you with a melee attack"))
def p11789(c: Cast) -> None:
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    c.grants_advantage(on=foe, to="team", until=When.EOTNT)
    if c.choose(["you shift 2", "each ally in the burst shifts 1"]) == "you shift 2":
        c.shift(2, who=c.me)
        return
    for friend in c.within(2, side="ally"):
        c.shift(1, who=friend)


@power("p11790", level=7, cls="x7_643", usage=ENCOUNTER, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.MARTIAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p11790(c: Cast) -> None:
    """**Both branches of the either/or play, and the choice is offered.**
    The second -- *"the target provokes opportunity attacks when shifting
    or making melee attacks"* -- is `c.provokes`, the inverse of
    `c.no_provoke(when=)`.

    **`c.provoke` was checked and does not cover it**, which is the note
    worth keeping. That verb opens a window for a **named** attacker and
    30-odd rows use it, `p5340` with this exact pair of occasions. But
    every one of those prints *who* gets the opening, and this card prints
    nobody: "provokes opportunity attacks" means from whatever threatens
    it. That set is `query.threatened_by` now -- public for this, because
    `movement._threat` and `_reachers` are not, and because adjacency is
    no substitute: `c.threatens(2)` exists and a reach-2 creature covering
    the square would be left out.

    `movement._SAFE` is the other half of why this is an addition rather
    than a widening: a shift is in it, so the engine opens no window for
    one and there is nothing to narrow.

    The guard is offered first, which is `content.powers.augment`'s rule
    about option order: a +4 to AC is worth something on every board,
    where the openings are worth nothing if nothing threatens the target.
    """
    foe = c.target
    if not c.strike(plus=_best(c) - c.attack_mod):
        return
    c.damage(c.w(), _best(c))
    victims = [w for w in c.within(1, of=foe) if w != foe]
    if victims:
        c.grant_attack(foe, on=c.choose(victims, "whom it swings at"))
    # **The printed either/or is a choice now.** The second branch had no
    # verb, so the row laid the +4 unconditionally -- right about one half
    # of the card and silent about the other.
    #
    # The guard is offered first, which is `content.powers.augment`'s rule
    # about option order: `World.decide` takes the first with nobody
    # installed, and a +4 to AC is worth something on every board where
    # the openings are worth nothing if nothing threatens the target.
    guard = "a +4 to your AC"
    if c.choose([guard, "it provokes while shifting or swinging"],
                f"{c.ref}: which half of the either/or") == guard:
        c.bonus(AC, 4, kind="power", on=c.me, until=When.EONT)
    elif foe is not None:
        c.provokes("shift", "melee", on=foe, until=When.EONT)


@power("p11793", level=9, cls="x7_643", usage=DAILY, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.MARTIAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p11793(c: Cast) -> None:
    """"Cannot shift" is `c.cannot_shift`, not `c.immobilized` -- it still walks.

    The Effect is geometry rather than a clock, so the +4 is laid for the
    encounter behind a gate that asks the board whether the caster is still
    adjacent when the blow lands."""
    foe = c.target
    if c.strike(plus=_best(c) - c.attack_mod):
        c.damage(c.w(2), _best(c))
        c.cannot_shift(until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), _best(c))
    if c.choose(["you gain +4 to defences", "it grants combat advantage"]) \
            == "you gain +4 to defences":
        for d in (AC, FORT, REF, WILL):
            c.bonus(d, 4, kind="power", on=c.me, until=When.ENCOUNTER,
                    when=lambda ctx: c.adjacent(foe))
        return
    c.grants_advantage(on=foe, to="me", until=When.ENCOUNTER)


@power("p11796", level=10, cls="x7_643", usage=ENCOUNTER, action=INTERRUPT,
       reach=CloseBurst(1), target=YOU_OR_ONE_ALLY, keywords=[Keyword.MARTIAL],
       trigger="you are hit by an attack",
       on=Trigger(Hit, targets_me, "you are hit by an attack"))
def p11796(c: Cast) -> None:
    """`YOU_OR_ONE_ALLY` is "you or one ally" -- one target out of the
    caster and the allies together -- so the two printed halves are one
    target line and a test on who was picked."""
    if c.target == c.me:
        c.spend_surge(on=c.me)
        c.temp_hp(c.surge_value(of=c.me), on=c.me)
    else:
        c.redirect(to=c.target)


# ---------------------------------------------------------------- x7_673 --
# Everything here turns on standing apart from the party.


@power("p12360", level=0, cls="x7_673", usage=ENCOUNTER, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.PRIMAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p12360(c: Cast) -> None:
    """"Before or after the attack" is a choice with no consequence the
    board can tell apart once the swing is at melee reach, so the shift is
    taken first. The extra damage reads the roll's own `advantage`; asking
    the board again would be too late."""
    if _lonely(c):
        c.shift(1, who=c.me)
    res = c.strike(plus=_best(c) - c.attack_mod)
    if res:
        c.damage(c.w(), _best(c) * (2 if res.advantage else 1))


@power("p12361", level=2, cls="x7_673", usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL],
       trigger="you start your turn while not adjacent to any of your allies",
       on=Trigger(
           TurnStart,
           both(lambda w, me, ev: getattr(ev, "actor", None) == me,
                lambda w, me, ev: _lonely_now(w, me)),
           "you start your turn away from your allies",
       ))
def p12361(c: Cast) -> None:
    """"You do not expend this power" is `c.restore_use`: the use has
    already been spent by the time the body runs."""
    if not c.save(on=c.me, bonus=c.primary_mod):
        c.restore_use(c.ref)


@power("p12362", level=3, cls="x7_673", usage=ENCOUNTER, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.PRIMAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p12362(c: Cast) -> None:
    foe = c.target
    apart = _lonely(c) and not c.within(1, of=foe, side="ally")
    if c.strike(plus=_best(c) - c.attack_mod,
                advantage=True if apart else None):
        c.damage(c.w(2), _best(c))
        c.grants_advantage(on=foe, to="me")


@power("p12363", level=5, cls="x7_673", usage=DAILY, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.PRIMAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p12363(c: Cast) -> None:
    """A free shift toward a distant quarry each turn, over rough ground.

    "You must end this shift closer to the target" is `toward=`, and "this
    movement ignores difficult terrain" is the exemption laid for the
    instant of the shift and taken off again -- which is exact, where
    holding it for the turn would have exempted every other shift the
    caster made.
    """
    foe = c.target
    if c.strike(plus=_best(c) - c.attack_mod):
        c.damage(c.w(2), _best(c))
    else:
        c.half_damage(c.w(2), _best(c))

    def prowl(ev: Any) -> None:
        if ev.actor != c.me or c.adjacent(foe) or not _lonely(c):
            return
        free = c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="shift")
        c.shift(c.primary_mod, who=c.me, toward=foe)
        if free is not None:
            c.world.effects.end(free, "the granted shift is over")

    c.watch(TurnStart, prowl, until=When.ENCOUNTER, on=c.me, action=ActionType.FREE)


@power("p12364", level=6, cls="x7_673", usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.PRIMAL],
       trigger="an enemy hits you while you are not adjacent to any ally",
       on=Trigger(
           Hit,
           both(targets_me, lambda w, me, ev: _lonely_now(w, me)),
           "an enemy hits you while you stand apart",
       ))
def p12364(c: Cast) -> None:
    foe = getattr(c.trigger, "attacker", None)
    c.shift(c.primary_mod, who=c.me)
    if foe is not None:
        c.grants_advantage(on=foe, to="me")


@power("p12365", level=7, cls="x7_673", usage=ENCOUNTER, action=STANDARD,
       reach=MeleeOrRanged(1, by_weapon=True), target=ONE_CREATURE,
       keywords=[Keyword.PRIMAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p12365(c: Cast) -> None:
    """"Doesn't move at least 2 squares" is counted off `Moved`, which is
    the only one of the three movement events carrying `from_`; the
    distance is the length of the line between the two squares. The payout
    is hung on the target's `TurnEnd` and fires once."""
    foe = c.target
    if not c.strike(plus=_best(c) - c.attack_mod):
        return
    c.damage(c.w(), _best(c))
    walked = [0]
    spent = []

    def step(ev: Any) -> None:
        if ev.actor == foe:
            walked[0] += max(1, len(c.line(ev.from_, ev.to)) - 1)

    def settle(ev: Any) -> None:
        if ev.actor != foe or spent:
            return
        spent.append(1)
        if walked[0] < 2:
            c.flat(5 + _best(c), on=foe)

    c.watch(Moved, step, until=When.ENCOUNTER, on=c.me)
    c.watch(TurnEnd, settle, until=When.ENCOUNTER, on=c.me)


@power("p12366", level=9, cls="x7_673", usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       keywords=[Keyword.PRIMAL, Keyword.WEAPON],
       attack=Attack(Pick.PRIMARY, vs=AC))
def p12366(c: Cast) -> None:
    """The penalty is the number of hits, so it is counted and laid once
    rather than stacked per swing -- two of a kind would not add anyway."""
    swings = 3 if _lonely(c) else 2
    landed = 0
    for _ in range(swings):
        if c.strike(plus=_best(c) - c.attack_mod):
            landed += 1
            c.damage(0, 5 + _best(c))
        else:
            c.half_damage(0, 5 + _best(c))
    if landed:
        c.penalty("attack", landed, until=When.SAVE_ENDS)


@power("p12367", level=10, cls="x7_673", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.PRIMAL, Keyword.STANCE])
def p12367(c: Cast) -> None:
    """The stance ends itself from a watch on the caster's own turn end,
    which is where the printed condition is checked."""
    held = c.stance(on=c.me)
    c.resist(7, until=When.STANCE, on=c.me)

    def check(ev: Any) -> None:
        if ev.actor == c.me and not _lonely(c):
            c.end_effect(held, on=c.me)

    c.watch(TurnEnd, check, until=When.STANCE, on=c.me)


# --------------------------------------------------------------- x7_1000 --


@power("p16569", level=0, cls="x7_1000", usage=ENCOUNTER, action=MINOR,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.MARTIAL])
def p16569(c: Cast) -> None:
    """A bare "grants combat advantage" names no beneficiary, so it is the
    whole side -- `to="team"`, which puts the caster in."""
    c.grants_advantage(to="team", until=When.EOT)


@power("p16570", level=0, cls="x7_1000", usage=ENCOUNTER, action=STANDARD,
       reach=Ranged(10), target=ONE_CREATURE,
       keywords=[Keyword.MARTIAL, Keyword.FEAR])
def p16570(c: Cast) -> None:
    """The hold ends itself when the caster attacks the target, watched on
    `AttackDeclared` so it is gone before that attack resolves."""
    foe = c.target
    held = c.cannot_attack(against=c.me, until=When.EONT)

    def broken(ev: Any) -> None:
        if ev.attacker == c.me and ev.target == foe:
            c.end_effect(held, on=foe)

    c.watch(AttackDeclared, broken, until=When.EONT, on=c.me)


@power("p16571", level=2, cls="x7_1000", usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE, Keyword.TRANSMUTATION],
       out_of_combat=True)
def p16571(c: Cast) -> None:
    """Folding a carried object into a ring and back. Nothing on a board
    reads what a creature is carrying for this, and the ring has no combat
    consequence of its own -- a finished row that does nothing."""


@power("p16572", level=6, cls="x7_1000", usage=ENCOUNTER, action=INTERRUPT,
       reach=CloseBurst(5), target=NO_TARGET, keywords=[Keyword.ARCANE],
       trigger="a creature hits you with a melee or a ranged attack",
       on=Trigger(Hit, both(targets_me, either(by_melee, by_ranged)),
                  "a creature hits you with a melee or ranged attack"))
def p16572(c: Cast) -> None:
    """Both halves now. The penalty is -2 against the caster only, and
    **against everything the attacker swings at** if it can see in the dark
    -- which is `c.has_sense`, the reader this row wanted rather than a
    grant."""
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    if c.has_sense("darkvision", on=foe):
        c.penalty("attack", 2, on=foe, until=When.EONT)
    else:
        c.penalty("attack", 2, on=foe, until=When.EONT,
                  when=lambda ctx: ctx["target"] == c.me)


@power("p16573", level=10, cls="x7_1000", usage=ENCOUNTER, action=MOVE,
       reach=Ranged(5),
       target=Target(count=1, side="any", max_size_relative=0,
                     label="One creature of your size or smaller"),
       keywords=[Keyword.ARCANE, Keyword.TELEPORTATION])
def p16573(c: Cast) -> None:
    """"Of your size or smaller" is declared, as `max_size_relative=0`.

    **Re-pointed off a catch-all before it was written**, and that is the
    half worth keeping. The marker was `Target.filter()`, shared with two
    rows whose target lines have nothing to do with size -- one wanted
    "granting combat advantage to you", which `Target.grants_ca` already
    said, and the other a second reach origin, which `Range.alt` plus
    `from_` already said. Both were already written, so the catch-all
    would have reported all three ready the day a size field landed.

    `max_size` holds an absolute band and could not say this, because the
    answer depends on who is using the row and a header is read before any
    caster is known. The field beside it compares against the actor's own
    size, and it is an **offset** rather than a flag: this row is `0` and
    `p13437` prints *"or one size category larger"*, which is `1`.

    Not in the body, which is `Target.ident`'s ruling: a body check runs
    after the targeter has chosen, so the row would be offered creatures
    the card never allowed.
    """
    foe = c.target
    c.swap(foe)
    if foe in c.enemies():
        c.grants_advantage(on=foe, to="team", until=When.EOT)


# ---------------------------------------------------------------- x7_861 --


@power("p14163", level=0, cls="x7_861", usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL])
def p14163(c: Cast) -> None:
    """"+2 bonus" with no type word is untyped. Every gate here asks the board
    each time rather than snapshotting where anybody was standing -- this row
    is about who is in rough ground, and that changes on everybody's turn.

    The combat-advantage clause reads the **target's** square, which is why it
    waited: it is not a condition on any one enemy, so there was nowhere to lay
    it. `c.gains_advantage` holds it on the caster and is asked per swing."""
    c.ignores_difficult(on=c.me, until=When.EONT)
    c.move(c.speed_of(c.me), who=c.me)
    for d in (AC, REF):
        c.bonus(d, 2, on=c.me, until=When.EONT,
                when=lambda ctx: c.here in c.world.difficult())
    c.gains_advantage(
        lambda ctx: bool(query.squares(c.world, ctx["target"]) & c.world.difficult()),
        until=When.EONT, on=c.me,
    )


@power("p14164", level=2, cls="x7_861", usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL],
       narrative=("skill:athletics", "skill:acrobatics"))
def p14164(c: Cast) -> None:
    """The move is the combat half. The rest is a bonus to Athletics
    *to jump* and Acrobatics *to balance or reduce falling damage*, plus a
    running start on a jump -- none of which is rolled on a board, so an
    unnarrowed bonus would be wider than the card and a marker would name a
    mechanism nobody would ever build."""
    c.move(c.speed_of(c.me) + 2, who=c.me)


@power("p14165", level=6, cls="x7_861", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL],
       narrative=("skill:perception",))
def p14165(c: Cast) -> None:
    """The long-range clause is exact, and the advantage is narrowed by the
    *shape* of the power rather than by anything about the target.

    That narrowing is what waited: combat advantage was computed from the pair
    of creatures with no power in it at all. `ca_ctx` carries the ref now.
    "Area attack powers" is `area_burst` and `wall` -- the two kinds the card's
    word covers. Spelt out rather than matched on a prefix, because `Range`'s
    kinds are `close_burst` and `area_burst` and a test for "area" would be
    exactly as wrong either way round.

    The Perception bonus stays narrative -- it is narrowed to spotting hidden
    things, which a board never asks for."""
    c.ignores_long_range(on=c.me, until=When.EONT)

    from combat_engine.engine.dsl import get

    def shot_or_area(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power", ""))
        return row is not None and row.reach.kind in ("ranged", "area_burst", "wall")

    c.gains_advantage(shot_or_area, until=When.EONT, on=c.me)


@power("p14166", level=10, cls="x7_861", usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.PRIMAL],
       trigger="a trap attacks you",
       on=Trigger(
           AttackDeclared,
           both(targets_me,
                lambda w, me, ev: query.is_trap(w, ev.attacker)),
           "a trap attacks you",
       ))
def p14166(c: Cast) -> None:
    """The bonus is against that trap's attack and nothing else, so it is
    gated on the attacker in the context rather than spent with `once`."""
    trap = getattr(c.trigger, "attacker", None)
    c.shift(2, who=c.me)
    for d in (AC, REF):
        c.bonus(d, 4, kind="power", on=c.me, until=When.EOT,
                when=lambda ctx: ctx["attacker"] == trap)


# ---------------------------------------------------------------- x7_875 --


@power("p14217", level=0, cls="x7_875", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(2), target=EACH_OTHER,
       keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.ZONE])
def p14217(c: Cast) -> None:
    """No attack roll: the damage is dealt outright. The zone is one thing
    for the whole power, so it is laid on the first target."""
    c.flat(5, dtype=DamageType.FIRE)
    if not c.first:
        return
    zone = c.zone(c.area(), until=When.EONT)
    c.grants_in(zone, "attack", -2, side="enemy", kind="untyped")
    for d in (AC, FORT, REF, WILL):
        c.grants_in(zone, d, -2, side="enemy", kind="untyped")


@power("p14218", level=2, cls="x7_875", usage=DAILY, action=REACTION,
       reach=CloseBurst(5), target=NO_TARGET,
       keywords=[Keyword.ARCANE, Keyword.FIRE],
       trigger="an enemy within 5 squares of you hits you",
       on=Trigger(Hit, both(targets_me, enemy_within(5)),
                  "an enemy within 5 squares hits you"))
def p14218(c: Cast) -> None:
    """The die is rolled once for the effect, not once per creature. The
    class-feature clause is asked with `c.knows`, so a character without
    it simply adds nothing."""
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    extra = c.int_mod if c.knows("cf:warlock-f1s3") == c.me else 0
    burn = c.roll("1d6") + extra
    for who in c.within(1, of=foe):
        if who != foe:
            c.flat(burn, dtype=DamageType.FIRE, on=who)


@power("p14219", level=6, cls="x7_875", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.STANCE],
       narrative=("skill:stealth",))
def p14219(c: Cast) -> None:
    """"If you already have fire resistance, increase it by 5" is a delta,
    because resistances of one type do not stack -- the larger wins -- so
    the row hands over the finished number.

    The Stealth half is a bonus while concealed, and no board rolls a
    Stealth check for hiding in shadow, so it has nowhere to go."""
    c.stance(on=c.me)
    have = c.resistances(on=c.me).get(DamageType.FIRE, 0)
    c.resist(have + 5 if have else 5, DamageType.FIRE, until=When.STANCE,
             on=c.me,
             when=lambda ctx: int(query.concealment_of(c.world, c.me, ctx)) > 0)
    if c.knows("cf:warlock-f1s3") != c.me:
        return

    def boon(ev: Any) -> None:
        if ev.actor == c.me and ev.power == "cf:warlock-f4":
            c.bonus("damage", 4, kind="power", on=c.me, until=When.EONT,
                    dtype=DamageType.FIRE)

    c.watch(PowerUsed, boon, until=When.STANCE, on=c.me)


@power("p14220", level=10, cls="x7_875", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ARCANE, Keyword.POLYMORPH])
def p14220(c: Cast) -> None:
    """Everything hangs on one sustained hold so the whole form ends
    together -- **including the surge refusal**, which is what "while this
    effect persists" means: `When.SUSTAIN`, the same clock as the AC bonus,
    the fly speed and the fire resistance, so dropping the form restores the
    surges along with everything else. `c.no_surges` exists now (#386) and is
    deliberately not `c.no_healing`: the card bars *your own surges* and says
    nothing about a cleric healing you.

    The self-damage is printed as unpreventable, and the row says so --
    which matters on this card more than most, since the form *grants fire
    resistance* and the damage it charges for would otherwise be reduced by
    the very resistance it just handed out."""
    held = c.effect(c.ref, until=When.SUSTAIN, on=c.me, sustain=MINOR)
    c.bonus(AC, 2, kind="power", on=c.me, until=When.SUSTAIN)
    c.mode("fly", c.speed_of(c.me), until=When.SUSTAIN, on=c.me)
    have = c.resistances(on=c.me).get(DamageType.FIRE, 0)
    c.resist(have + 5 if have else 5 + c.level, DamageType.FIRE,
             until=When.SUSTAIN, on=c.me)
    c.no_surges(on=c.me, until=When.SUSTAIN)
    swung: list[int] = []

    def saw(ev: Any) -> None:
        if ev.attacker == c.me:
            swung.append(1)

    def settle(ev: Any) -> None:
        if ev.actor != c.me:
            return
        if not swung:
            c.flat(c.level, on=c.me, unpreventable=True)
        swung.clear()

    c.watch(AttackDeclared, saw, until=When.SUSTAIN, on=c.me)
    c.watch(TurnEnd, settle, until=When.SUSTAIN, on=c.me)
    if c.knows("cf:warlock-f1s3") == c.me:
        c.on_sustain(held, lambda: c.temp_hp(10, on=c.me))


# ---------------------------------------------------------------- x7_924 --


@power("p15940", level=0, cls="x7_924", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1),
       target=Target(side="enemy", count=1,
                     label="granting you combat advantage", grants_ca=True),
       keywords=[Keyword.MARTIAL],
       attack=Attack(STR, vs=REF, plus=3))
def p15940(c: Cast) -> None:
    """"Highest ability modifier" is exact rather than a stand-in, and the
    target line is written now: the marker claimed `Target` has no filter
    for "granting combat advantage to you" and `Target.grants_ca` is
    exactly that, enforced in `_stands_right` and named in `candidates`'
    relational guard. `f2106b` and `f2108b` already carry the identical
    printed line the identical way, label and all, so this was a general
    absence that was never absent.

    `grants_ca` rather than a `relation`: the stored `GRANTS_CA_TO` is only
    part of the answer, since flanking is computed and never stored, and the
    field routes through `query.has_combat_advantage`, which folds the
    grant, the geometry and whatever suppresses either."""
    foe = c.target
    if c.strike(plus=_best(c) - c.attack_mod):
        c.prone()
    friends = [a for a in c.within(1, of=foe, side="ally") if a != c.me]
    if friends:
        c.grant_attack(c.choose(friends, "who swings"), on=foe)


@power("p15941", level=2, cls="x7_924", usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
       trigger="an ally within 5 squares of you falls unconscious",
       on=Trigger(Dropped, ally_within(5),
                  "an ally within 5 squares falls unconscious"))
def p15941(c: Cast) -> None:
    """"You must end the move farther from your ally" is `away_from=`, and
    the ally it names is the trigger's own subject -- `Dropped.actor` is the
    one that fell, not whatever struck it.

    Both halves carry it. The printed leash is on the move alone, but the
    shift is a square taken on the way out of the same retreat, and ranking
    is not a veto: a decider that wants the other square still sees it."""
    fallen = getattr(c.trigger, "actor", None)
    c.shift(1, who=c.me, away_from=fallen)
    c.move(c.speed_of(c.me) + 2, who=c.me, away_from=fallen)


@power("p15942", level=6, cls="x7_924", usage=ENCOUNTER, action=INTERRUPT,
       reach=Melee(1), target=ONE_ALLY, keywords=[Keyword.MARTIAL],
       trigger="an enemy hits you with a melee or a ranged attack",
       on=Trigger(Hit, both(targets_me, either(by_melee, by_ranged)),
                  "an enemy hits you with a melee or ranged attack"))
def p15942(c: Cast) -> None:
    """`to=` names one beneficiary, so "you and the target" is two grants."""
    ally = c.target
    c.redirect(to=ally)
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    c.grants_advantage(on=foe, to="me")
    c.grants_advantage(on=foe, to=ally)


@power("p15943", level=10, cls="x7_924", usage=ENCOUNTER, action=MINOR,
       reach=Melee(1), target=ONE_ALLY,
       keywords=[Keyword.MARTIAL, Keyword.HEALING])
def p15943(c: Cast) -> None:
    """The ally *loses* the surge rather than spending it, so it is
    `c.spend_surge` and not `c.surge`; nobody is healed by it. The caster's
    own hit points come back from the caster's own surge value."""
    ally = c.target
    if not c.spend_surge(on=ally):
        c.flat(c.surge_value(of=ally), on=ally)
    c.heal(c.surge_value(of=c.me), on=c.me)


# ---------------------------------------------------------------- x7_942 --


@power("p16052", level=0, cls="x7_942", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       keywords=[Keyword.DIVINE, Keyword.FIRE, Keyword.FEAR],
       trigger="you hit an enemy with an attack",
       on=Trigger(Hit, by_me, "you hit an enemy with an attack"))
def p16052(c: Cast) -> None:
    """The penalty is only against attacks that include the caster, which
    is a gate on the attack context's `target`."""
    foe = getattr(c.trigger, "target", None)
    if foe is None or foe not in c.enemies():
        return
    # `x7_942f10` adds to it.
    more = c.amount_for(c.ref, 0, {"target": foe})
    c.flat(1 + _best(c) + more, dtype=DamageType.FIRE, on=foe)
    c.penalty("attack", 2, on=foe, until=When.SONT,
              when=lambda ctx: ctx["target"] == c.me)


@power("p16053", level=2, cls="x7_942", usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.DIVINE],
       trigger="you grant an ally a power bonus or a healing surge",
       on=(Trigger(SurgeSpent, _ally_i_enabled,
                   "you enable an ally to spend a healing surge"),
           Trigger(EffectApplied, _power_bonus_i_gave,
                   "you grant an ally a power bonus")))
def p16053(c: Cast) -> None:
    """The printed trigger is an **or**, and both halves are declared.

    `SurgeSpent.source` is who caused the spend (#386), so "an ally I
    enabled" is a spender on my side whose surge I am the source of. A surge
    somebody pays on their own account has itself as the source.

    **The other half reads the live effect, not the announcement.**
    `EffectApplied` carries a source, a target, a duration and a label and
    nothing about the modifiers -- but `Effects.apply` files the effect and
    installs its mods *before* it announces, so `world.effects.of(ev.target)`
    holds the thing being announced and `Mod.kind == "power"` is the printed
    word. See `_power_bonus_i_gave`. (An earlier marker named
    `EffectApplied.kind`, which resolves against `Event.kind` -- a property
    on the base class returning the event's own type name -- so it read as
    arrived on every event there is.)

    All three Effect clauses are sayable. The third -- "the ally's healing
    surge value is reduced by one-half your level" -- is a modifier on
    `surge_value`, which `query.surge_value` reads for every place a surge
    is cashed, so it reaches the ally's second wind and its death-save
    twenty as well as the next surge a leader hands it."""
    ev = c.trigger
    # `SurgeSpent` names the spender in `actor`; `EffectApplied` names who
    # the hold landed on in `target`. Either way it is the ally.
    ally = getattr(ev, "actor", None)
    if ally is None:
        ally = getattr(ev, "target", None)
    for defence in DEFENCES:
        c.bonus(defence, 2, kind="power", on=c.me, until=When.ENCOUNTER)
    c.temp_hp(c.surge_value(), on=c.me)
    if ally is not None:
        c.penalty("surge_value", c.level // 2, on=ally, until=When.ENCOUNTER)


@power("p16054", level=6, cls="x7_942", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(1), target=EACH_ENEMY,
       keywords=[Keyword.DIVINE, Keyword.CHARM])
def p16054(c: Cast) -> None:
    """"A single Bluff check" compared against every target, so the whole
    power is resolved on the first call rather than rolled once each."""
    if not c.first:
        return
    told = c.check("bluff")
    for foe in c.targets:
        if told.total > c.passive("insight", of=foe):
            c.grants_advantage(on=foe, to="me")


@power("p16055", level=10, cls="x7_942", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.DIVINE, Keyword.FEAR, Keyword.POLYMORPH])
def p16055(c: Cast) -> None:
    """The form lasts the encounter and the darkvision lasts with it."""
    c.form(until=When.ENCOUNTER, label=c.ref)
    c.darkvision(until=When.ENCOUNTER)
    c.resist(10, DamageType.FIRE, until=When.ENCOUNTER, on=c.me)
    for d in (FORT, WILL):
        c.bonus(d, 2, kind="power", on=c.me, until=When.ENCOUNTER)
    for foe in c.enemies():
        if c.can_see(foe):
            c.penalty("attack", 2, on=foe, until=When.EONT)


# ---------------------------------------------------------------- x7_951 --


@power("p16109", level=0, cls="x7_951", usage=ENCOUNTER, action=STANDARD,
       reach=CloseBlast(3), target=EACH_OTHER,
       keywords=[Keyword.ELEMENTAL], attack=Attack(STR, vs=FORT, plus=2))
def p16109(c: Cast) -> None:
    """The printed +2 is in the header; `plus=` carries only the step from
    the named ability to the largest one."""
    if c.strike(plus=_best(c) - c.attack_mod):
        c.damage("1d6", _best(c))
        c.prone()


@power("p16110", level=2, cls="x7_951", usage=DAILY, action=MINOR,
       reach=Melee(1), target=YOU_OR_ONE_ALLY,
       keywords=[Keyword.ELEMENTAL, Keyword.HEALING],
       )
def p16110(c: Cast) -> None:
    """The rough ground follows the target, so it is an aura rather than a
    patch of zone -- and `c.aura` takes no terrain. A static `c.zone` would
    be right only until the target moved.
    **The difficult ground lands now**, and "for enemies" is the pair rather
    than a scoped flag. `Zone.difficult` applies to whoever stands there, so
    the printed narrowing is the aura laid difficult for everybody and then
    waived for the caster's own side -- `c.ignores_difficult_in(zone)`, which
    is bounded by the zone's squares where `c.ignores_difficult` would exempt
    the party everywhere. The idiom is the one
    `monsters/level_10/soldiers_sa._difficult_aura` records.

    `Zones.aura` not passing `difficult` on was the whole gap, and
    `triage.py` found it on its first calibration run.
    """
    who = c.target
    if c.may("spend a healing surge", who=who):
        c.surge(on=who)
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 2, kind="power", on=who, until=When.EONT)
    # **"Squares adjacent to the target are difficult terrain for
    # enemies"** -- an aura 1 on the *ally*, not on the caster, which
    # `c.aura(on=)` has always allowed. Difficult for everybody and
    # then waived for that creature's own side, because the flag
    # applies to whoever stands there.
    ring = c.aura(1, label=c.ref, until=When.EONT, on=who,
                  difficult=True)
    c.ignores_difficult_in(ring)


@power("p16111", level=6, cls="x7_951", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ELEMENTAL, Keyword.POLYMORPH], out_of_combat=True)
def p16111(c: Cast) -> None:
    """A disguise the card says outright changes no statistic.

    Inert because **the card states the absence itself**, which is the
    strongest kind of reason a row can carry. The Insight check against the
    ruse is rollable -- insight is rolled in this tree and contested against
    a bluff in eight rows -- and succeeding at it changes nothing the card
    names either. #691."""


@power("p16112", level=10, cls="x7_951", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ELEMENTAL],
       )
def p16112(c: Cast) -> None:
    """"You and each ally in the aura grant combat advantage for being
    flanked **only if** you and every ally in the aura are flanked" is
    `c.cannot_be_flanked(when=)`, whose own docstring offers "unless both of
    you are flanked" as the printed shape it exists for. It suppresses the
    flanking branch and leaves hiding and an outright grant alone, which is
    what the card narrows.

    "Is this creature flanked" is `any(query.flanked_by(w, foe) for foe in
    enemies)` -- the pair function asked once per enemy, which is what was
    taken for a missing `query.flanked()`.

    The gate is live rather than latched, on both counts: the aura's
    membership changes as people walk, and so does who is flanked. It is laid
    on every ally and not only the ones standing inside at the moment of
    casting, and `ctx["target"]` -- the creature being asked to grant -- is
    tested for membership there.

    **The second clause is written**, and the note that stood here had the
    diagnosis exactly right: *"when one enemy in the aura grants combat
    advantage to you or an ally, that enemy grants it to you and each
    ally"* does not narrow a grant, it **copies** one -- and
    `c.grants_advantage` writes the same `grants_ca_to` bucket
    `_has_combat_advantage` reads, so a gate asking "does this enemy
    already grant it to a member" reads the copy it is deciding whether to
    lay. `world.weighing_advantage` made it worse: it answers False for a pair
    already being asked, so the result depended on **which member asked
    first**.

    The note's conclusion was that the question cannot be asked *excluding
    one effect*, and **that turned out not to be needed**. `world.weighing_advantage`
    already prevents the loop: a member asking about its own grant answers
    on the relation branch before any gate runs, a member asking about
    another's finds that other's real reason because the pair is different
    and not in flight, and where no member has any other reason the
    recursion bottoms out False. Measured in all three directions.

    So no engine capability was added for this in the end. I built a
    `has_combat_advantage(without=<ref>)`, could not make a plant red it
    either as a relation filter or as a modifier filter, and took it out --
    a parameter nothing consults is the bug this component produces most.
    `query.has_combat_advantage` carries the measurement.

    So the copy is `c.spread_advantage(ring)`: one gated grant per enemy in
    the aura, read at ask time because membership and flanking both move,
    narrowed to a member as the asker because the card gives the copy to
    this side only."""
    ring = c.aura(5, until=When.ENCOUNTER, on=c.me)
    world, me = c.world, c.me

    def flanked(who: int) -> bool:
        return any(query.flanked_by(world, who, foe) for foe in c.enemies())

    def only_if_all_are(ctx: dict[str, Any]) -> bool:
        inside = set(world.zones.occupants(ring))
        if ctx.get("target") not in inside:
            return False
        members = [w for w in (me, *c.allies()) if w in inside]
        return not all(flanked(w) for w in members)

    for member in (me, *c.allies()):
        c.cannot_be_flanked(
            on=member, until=When.ENCOUNTER, when=only_if_all_are
        )
    # The copy. Laid after the flanking narrowing above and independent of
    # it: the two clauses are different sentences on the same card.
    c.spread_advantage(ring, side="team", until=When.ENCOUNTER)


# ---------------------------------------------------------------- x7_982 --


@power("p16407", level=0, cls="x7_982", usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE])
def p16407(c: Cast) -> None:
    """Adjacency is read *after* the caster's move, which is what "at the
    end of this movement" means."""
    c.move(c.speed_of(c.me), who=c.me)
    for friend in c.within(1, side="ally"):
        c.move(c.speed_of(friend), who=friend)


@power("p16408", level=2, cls="x7_982", usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE],
       trigger="you are stunned or dominated while you have a healing surge",
       on=Trigger(
           ConditionApplied,
           both(targets_me,
                lambda w, me, ev: ev.condition in
                (Condition.STUNNED, Condition.DOMINATED),
                lambda w, me, ev: getattr(
                    w.get(me, Health), "surges", 0) > 0),
           "you are stunned or dominated and have a surge left",
       ))
def p16408(c: Cast) -> None:
    """*"Instead of suffering the triggering effect, you lose a healing
    surge, and you are dazed (save ends)."*

    **`c.cancel` says it now, where the row used to undo it.**
    `ConditionApplied` was a plain announcement, so an interrupt had
    nothing to refuse and the clause was approximated by curing the
    condition on the spot -- which plays almost the same and is not the
    same: a rider reading "when you become stunned" still fired, because
    the stun had genuinely happened and been announced.

    `#1384` made the event a `Decision`. Two things about that are worth
    knowing here, because they are why the fix is small:

    * **The announce did not move.** `Effects.apply` installs mods and
      relations before any announce, and the condition before this event,
      and both orderings are load-bearing -- the first for a listener that
      ends the effect mid-announce, the second for
      `query.can_react(ignoring=)`, which exists precisely so a row
      answering *"when you are stunned"* can be offered while already
      stunned. So a refusal is honoured by **backing the condition out**
      in `Effects._install_conditions`, not by holding the install back.
      Every other listener sees exactly what it saw before.
    * **Both emit sites honour it.** The second is the escalation a *failed
      save* imposes, which is the same printed moment; refusing at one
      only would have refused a stun laid by a power and not the same stun
      laid by a worsening save.

    `c.cancel` is reachable from here because this card is an immediate
    interrupt and `ConditionApplied` is not one of the four attack
    decisions the printed interrupt-only rule covers.

    **The surge is spent first, deliberately.** It is the price of the
    refusal rather than a consequence of it, and `c.spend_surge` answering
    False -- no surges left -- must not leave the condition refused for
    free. The trigger already requires one, so this is the belt on a
    declared gate rather than a second gate.

    `m1937a3` prints the other half of the same sentence and was waiting on
    the same symbol."""
    if not c.spend_surge(on=c.me):
        return
    c.cancel()
    c.dazed(until=When.SAVE_ENDS, on=c.me)


@power("p16409", level=6, cls="x7_982", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE])
def p16409(c: Cast) -> None:
    c.extra_action(MOVE, on=c.me)


@power("p16410", level=10, cls="x7_982", usage=DAILY, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE],
       trigger="you are damaged by an attack",
       on=Trigger(DamageRolled, targets_me, "you are damaged by an attack"))
def p16410(c: Cast) -> None:
    """"Your next turn" counts one turn end forward when the blow lands on
    the caster's own turn, and fires on the very next one otherwise."""
    held = getattr(c.trigger, "amount", 0)
    kind = getattr(c.trigger, "dtype", DamageType.UNTYPED)
    c.reduce(held)
    skip = [1 if c.turn_of() == c.me else 0]
    spent: list[int] = []

    def later(ev: Any) -> None:
        if ev.actor != c.me or spent:
            return
        if skip[0]:
            skip[0] = 0
            return
        spent.append(1)
        c.flat(held, dtype=kind, on=c.me)

    c.watch(TurnEnd, later, until=When.ENCOUNTER, on=c.me)


# ---------------------------------------------------------------- x7_991 --


def _far_from_allies(world: World, eid: int) -> bool:
    """"You must be at least 5 squares away from your allies." A character
    with no allies on the board meets it."""
    return all(
        query.distance_between(world, eid, friend) >= 5
        for friend in query.allies(world, eid)
    )


@power("p16454", level=0, cls="x7_991", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
       requires=_far_from_allies,
       requires_text="must be at least 5 squares away from your allies")
def p16454(c: Cast) -> None:
    c.bonus("attack", 2, kind="power", on=c.me, until=When.EONT)
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 2, kind="power", on=c.me, until=When.EONT)


@power("p16455", level=2, cls="x7_991", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=SELF,
       keywords=[Keyword.MARTIAL],
       trigger="you miss with an attack or fail a check or a saving throw",
       on=(Trigger(Miss, by_me, "you miss with an attack roll"),
           Trigger(SkillCheck, both(my_check(), check_failed),
                   "you fail a skill check"),
           Trigger(SavingThrow,
                   both(lambda w, me, ev: getattr(ev, "actor", None) == me,
                        lambda w, me, ev: not ev.saved),
                   "you fail a saving throw")))
def p16455(c: Cast) -> None:
    """One reroll, banked, spent on whichever of three rolls comes first.

    **Written: `ev=` is the stored unspent reroll the old note asked for.**
    That note was right that every reroll verb acts on the roll being
    *answered* off `c.trigger`; `c.reroll_attack(ev=)`'s own docstring names
    this card's shape as the reason the parameter exists -- a watch handler
    closes over the `Cast` the **row** was built with, so `c.trigger` there
    is the roll the row was offered on and not the one being watched. All
    three verbs take it now.

    `i3280p1` is the worked shape and
    `drivers.each_banked_reroll_names_its_own_roll` holds it: three watches
    sharing **one** latch, because `once=True` is per `c.watch` and three of
    them are three rerolls rather than one. The flag is passed as well, so
    no single kind can fire twice if the shared latch were ever removed.

    **"But not the triggering one."** Excluded twice over, deliberately.
    `Bus._run` builds its subscriber list before it dispatches, so a watch
    armed inside an event's own window never sees that event -- and for the
    attack half the triggering `AttackRolled` has settled before `Miss`
    offers this row at all. The identity check against the roll this use
    answered is the clause said in the row rather than inferred from the
    dispatcher, and it is the control that has to stay quiet: without it the
    failed save that fires this row is a candidate for its own reroll.

    **The skill-check watch sits in `Window.BEFORE` and the other two do
    not**, which is not a style choice. `skills.check` rolls the die,
    announces it, and totals the modifiers **inside the resolve callback**
    that `Bus.emit` runs between the two windows; `c.reroll_check` rewrites
    `ev.natural` but recomputes the total through `c.boost_check`, which
    reads `self.trigger` rather than the handed event. So a reroll in the
    AFTER window moves the face and leaves `total` and `success` behind --
    22 of 40 checks came out inconsistent that way, none in BEFORE. An
    attack is the opposite case, since `resolve.attack` re-reads its result
    after the emit, and `c.reroll_save` writes `ev.saved` itself.

    "You must use the new result" is `keep="new"` on all three.
    """
    fired = c.trigger
    spent: list[int] = []
    mine = c.me

    def ready(ev: Any) -> bool:
        return not spent and ev is not fired

    def bank_attack(ev: AttackRolled) -> None:
        if not ready(ev) or ev.attacker != mine:
            return
        if c.may("reroll that attack roll, keeping the second result"):
            spent.append(1)
            c.reroll_attack(ev=ev, keep="new")

    def bank_check(ev: SkillCheck) -> None:
        if not ready(ev) or getattr(ev, "actor", None) != mine:
            return
        if c.may("reroll that check, keeping the second result"):
            spent.append(1)
            c.reroll_check(ev=ev, keep="new")

    def bank_save(ev: SavingThrow) -> None:
        if not ready(ev) or getattr(ev, "actor", None) != mine:
            return
        if c.may("reroll that saving throw, keeping the second result"):
            spent.append(1)
            c.reroll_save(ev=ev, keep="new")

    c.watch(AttackRolled, bank_attack, until=When.EONT, on=mine, once=True,
            label=c.ref)
    c.watch(SkillCheck, bank_check, until=When.EONT, on=mine, once=True,
            window=Window.BEFORE, label=c.ref)
    c.watch(SavingThrow, bank_save, until=When.EONT, on=mine, once=True,
            label=c.ref)


@power("p16456", level=6, cls="x7_991", usage=ENCOUNTER, action=REACTION,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.MARTIAL, Keyword.HEALING],
       trigger="an ally within 5 squares is healed and you are not",
       on=Trigger(Healed, both(ally_within(5), leaves_me_out),
                  "an ally within 5 squares is healed without you"))
def p16456(c: Cast) -> None:
    c.surge(on=c.me)


def _by_close_or_area(world: World, me: int, ev: Any) -> bool:
    """"A close or area attack" -- read off the row that swung, the way
    `by_melee` reads it."""
    from combat_engine.engine.dsl import get

    p = get(getattr(ev, "power", "") or "")
    if p is None:
        return False
    return p.reach_of(getattr(ev, "branch", 0)).kind in AREA_OR_CLOSE


@power("p16457", level=10, cls="x7_991", usage=ENCOUNTER, action=INTERRUPT,
       reach=PERSONAL, target=SELF, keywords=[Keyword.MARTIAL],
       trigger="you are hit by a close or area attack",
       on=Trigger(Hit, both(targets_me, _by_close_or_area),
                  "you are hit by a close or area attack"))
def p16457(c: Cast) -> None:
    c.shift(c.speed_of(c.me), who=c.me)


# --------------------------------------------------------------- x7_1004 --


@power("p16588", level=0, cls="x7_1004", usage=ENCOUNTER, action=MINOR,
       reach=AreaBurst(1, 10), target=EACH_CREATURE,
       keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.ACID, Keyword.EVOCATION],
       attack=Attack(STR, vs=FORT))
def p16588(c: Cast) -> None:
    if c.strike(plus=_best(c) - c.attack_mod):
        c.damage(0, _best(c), dtype=DamageType.ACID)
        c.slowed()


@power("p16589", level=2, cls="x7_1004", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE],
       out_of_combat=True)
def p16589(c: Cast) -> None:
    """Thievery, and Strength checks to force open or break wooden and
    metal objects. A board rolls neither -- doors and locks are not on it
    -- so the whole printed Effect is deliberately inert."""


@power("p16590", level=6, cls="x7_1004", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(2), target=NO_TARGET,
       keywords=[Keyword.ARCANE, Keyword.ZONE])
def p16590(c: Cast) -> None:
    """"Difficult for your enemies" is the zone being rough plus the
    caster's side exempted inside it; `c.ignores_difficult` alone would
    exempt them everywhere. The free hop between two squares of the zone is
    an action `actions.legal` does not know, and a word it does not know is
    carried, costs nothing and does nothing.

    **`c.move_zone` is the near-miss and it does the opposite.** It is in
    `actions.GRANTABLE` as `move_zone`, it has a reader, and a row can
    already grant it -- but it translates **the zone**, which is the
    monster line "as a minor action it can move the zone up to 3 squares".
    This card moves the **creature** and leaves the zone where it is, so
    the existing word is not a spelling of this one. `shift` is the other
    near-miss and is a square, not "any square in the zone".

    **The word and its reader are both in `actions.py` now**, which is what
    `GRANTABLE`'s own note asks for -- `move_in_zone`, the offer that draws
    it and the `perform` branch that runs it. `c.grant_action(in_zone=)`
    ties the grant to **this** zone rather than to any zone the character
    happens to stand in, on the same companion-modifier mechanism `toward`
    and `beside` use.

    **The reading was filed as a question and Camille settled it, `#1370`:**

    > *"yeah, walking. Speed doesn't matter really, because the free action
    > can be repeated. So I think the only relevant part is the opportunity
    > attack"*

    So it is the walk, which is what shipped: *"move from one square in the
    zone to another"* could have been an unbounded relocation inside the
    zone, and the phrasing is unique in the corpus, so nothing in the book
    settled it.

    The ruling's second sentence is the operative one and it named a clause
    nothing tested: **the hop provokes**. `drivers.zone_hop` asserts that
    now, with an enemy stood beside the caster and `OpportunityWindow`
    counted, and the plant swapping `movement.walk` for a placement -- the
    relocation reading -- reds it.

    **"Speed doesn't matter really" was measured, not acted on.** Dropping
    the offer's `speed` filter looked like the follow-through and is a
    change with nothing behind it: it excludes **zero** squares of the
    granted zone on the audit board, 17 priced either way, because a close
    burst is a few squares of cost against an ordinary speed. Where it
    could bind -- a slowed character -- it still denies no destination, for
    the reason the ruling gives: the free action repeats, so a capped hop
    is a shorter hop taken more often. Clicks, never an outcome.
    `actions._movement` carries that measurement beside the filter.

    The grant is laid on the turn start it is printed for and lasts that
    turn: "when you or an ally starts his or her turn in the zone, that
    character can..." is a per-turn permission, not a standing one, so
    `When.EOT` rather than the zone's own clock."""
    zone = c.zone(c.area(), difficult=True, until=When.EONT)
    c.ignores_difficult_in(zone, side="team")

    def repositions(ev: TurnStart) -> None:
        """Grant the free hop to whoever starts a turn standing in it."""
        who = getattr(ev, "actor", None)
        if who is None or who not in c.world.zones.occupants(zone):
            return
        if who != c.me and who not in c.allies():
            return
        c.grant_action("move_in_zone", ActionType.FREE, in_zone=zone,
                       on=who, until=When.EOT)

    c.watch(TurnStart, repositions, until=When.EONT)


@power("p16591", level=10, cls="x7_1004", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE])
def p16591(c: Cast) -> None:
    """The whole Effect is tremorsense 10 for the encounter. `c.truesight`
    and `c.see_invisible` answer a different question -- seeing what is
    hidden from sight -- which is why neither was used as a stand-in."""
    c.tremorsense(10, until=When.ENCOUNTER)


# --------------------------------------------------------------- x7_1018 --

#: p16677's second clause is a permission handed to p16675's shift for the
#: rest of the turn, so the two rows have to agree on one label. A bare
#: `c.effect` is how one row tells another something with no mechanical
#: content of its own, and `c.suffering` reads it back.
_THROUGH = "p16677:through"


@power("p16675", level=0, cls="x7_1018", usage=ENCOUNTER, action=MOVE,
       reach=PERSONAL, target=SELF)
def p16675(c: Cast) -> None:
    """The Stealth check is gated on actually having cover or concealment
    at the end of the shift, which is asked of the board rather than
    assumed -- `query.cover_between` needs somebody to measure from, so the
    check is against whoever can still see the caster.

    The shift reads p16677's hold, because that card's whole second clause
    is a permission granted to *this* row's movement for the rest of the
    turn. With the hold up the shift goes through `movement.overrun`, the
    only op that crosses an occupied square, at `kind="shift"` so no
    opportunity window opens; without it nothing changes.
    """
    if c.me in c.suffering(_THROUGH, include_self=True):
        if query.can_shift(c.world, c.me):
            _through_them(c, c.speed_of(c.me), kind="shift")
    else:
        c.shift(c.speed_of(c.me), who=c.me)
    watchers = c.enemies()
    if not watchers:
        return
    hidden = all(
        int(query.cover_between(c.world, foe, c.me)) > 0
        or int(query.concealment_of(c.world, c.me)) > 0
        for foe in watchers
    )
    if hidden and c.check("stealth"):
        c.hide(until=When.ENCOUNTER)


@power("p16676", level=2, cls="x7_1018", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you dislike a Bluff, Insight, Perception or Stealth check",
       on=Trigger(SkillCheck,
                  my_check("bluff", "insight", "perception", "stealth"),
                  "you make one of four checks and dislike the result"))
def p16676(c: Cast) -> None:
    c.reroll_check(keep="best")


def _two_adjacent(world: World, eid: int) -> bool:
    """"At least two creatures must be within 1 square of you.\""""
    return sum(
        1
        for other in query.creatures(world)
        if other != eid and query.adjacent(world, eid, other)
    ) >= 2


@power("p16677", level=6, cls="x7_1018", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF, requires=_two_adjacent,
       requires_text="at least two creatures within 1 square that can see and hear you")
def p16677(c: Cast) -> None:
    """One Bluff check against the best passive Insight adjacent, because
    beating one creature beats all of them.

    The second clause is a rider on p16675, the theme's own move power and
    the only one of the four that shifts. It is laid as a hold until the end
    of this turn and read there -- "on the same turn after using this power"
    is a window, not an effect on anything -- and p16675 then shifts with
    `movement.overrun` instead of `c.shift`. The permission cannot live on
    this row: nothing a modifier could say reaches the destinations
    `movement.reachable` offers, so the row that moves is the row that has
    to ask.
    """
    near = [w for w in c.within(1) if w != c.me]
    if not near:
        return
    told = c.check("bluff")
    if any(told.total > c.passive("insight", of=w) for w in near):
        c.hide(until=When.ENCOUNTER)
    c.effect(_THROUGH, until=When.EOT, on=c.me)


#: The two skills this card names, as `SkillCheck.skill` spells them. An
#: ability check announces the same event under `ability:<name>`, so neither
#: of those can collide with these.
_SENSED = ("insight", "perception")


@power("p16678", level=10, cls="x7_1018", usage=DAILY, action=STANDARD,
       reach=PERSONAL, target=SELF)
def p16678(c: Cast) -> None:
    """Two named skill checks rolled twice for the fight, the higher kept.

    **Re-pointed again: it is neither a standing modifier nor every roll.**
    The old note argued that an encounter-long "roll twice and take the
    higher" belongs as its own modifier rather than as a watcher that
    rerolls everything -- but the card names *two skills*, so there is
    nothing blanket to guard against, and the tree has already settled the
    encounter-long case as a watcher four times over in `avenger/oath.py`
    and `bard/level_5_b.py`. `c.reroll_check(keep="best")` takes the max of
    the two faces, which is the printed sentence exactly.

    **`Window.BEFORE`, and that is the whole of this row.** `skills.check`
    rolls the die, announces it, and totals the modifiers **inside the
    resolve callback** that `Bus.emit` runs between the two windows.
    `c.reroll_check` rewrites `ev.natural` but recomputes the total through
    `c.boost_check`, which reads `self.trigger` rather than the handed
    event -- so from the AFTER window the face changes and `total` and
    `success` do not. Measured over 40 checks: 22 came out with
    `total != natural + bonus` in AFTER and none in BEFORE. The attack
    precedents above are the opposite case, because `resolve.attack`
    re-reads its result after the emit, so the window cannot be copied
    from them.

    Not asked with `c.may`: the better of two faces is never the worse
    outcome, so there is no choice for anybody to make -- the same call
    `better_of_two` makes for the oath rows.

    The other printed clause is a perfect memory of what was sensed, which
    has no combat meaning at all and nothing is written for it.
    """
    mine = c.me

    def twice(ev: SkillCheck) -> None:
        if getattr(ev, "actor", None) != mine or ev.skill not in _SENSED:
            return
        c.reroll_check(ev=ev, keep="best")

    c.watch(SkillCheck, twice, until=When.ENCOUNTER, on=mine,
            window=Window.BEFORE, label=c.ref)


# ---------------------------------------------------------------- x7_889 --
# All three are the Fortune Card deck, which the engine has no model of:
# no hand, no draw, no discard, and no card types to branch on.

#: Fortune Cards are a deck, a hand and three categories, and none of it
#: exists. `c.draw()` was the marker and it was the wrong one -- that verb
#: is weapons in hand, which is a different mechanism that happens to share
#: an English word. 11 rows across this file and `items/`. #482.
FORTUNE = ("Fortune.deck",)


@power("p14363", level=2, cls="x7_889", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def p14363(c: Cast) -> None:
    """Draw two, keep one. There is no deck to draw from."""


@power("p14364", level=6, cls="x7_889", usage=DAILY, action=MINOR,
       reach=CloseBurst(5), target=EACH_ALLY,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def p14364(c: Cast) -> None:
    """Three different effects depending on which sort of card was
    discarded, and nothing knows a card's sort -- or that one was
    discarded, which is also the Requirement."""


@power("p14365", level=10, cls="x7_889", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def p14365(c: Cast) -> None:
    """Draw three and raise the hand limit for the encounter."""


# ---------------------------------------------------------------- x7_999 --


@power("p16566", level=2, cls="x7_999", usage=ENCOUNTER, action=MINOR,
       reach=Range("melee", 1, alt=Range("melee", 1, from_="companion")),
       target=ONE_ALLY, keywords=[Keyword.DIVINE],
       requires_alt=_familiar_placed)
def p16566(c: Cast) -> None:
    """The temporary hit points arrive either way -- the card says so for
    the no-surge branch too.

    **The second origin is written now and the marker was wrong.** It said
    "a second reach the target line cannot hold", which is true and names
    the wrong half: the restriction is not on the target at all, it is a
    second square to measure the reach *from*, and `Range` holds both --
    `alt` is "the other half of a range line that prints two" and `from_`
    is "whose square the range is measured from, when it is not the
    caster's". A familiar is a `Companion`, which is what `from_` looks
    for, so branch 1 is melee 1 taken from the familiar's square.

    Driven both ways on one board, with the familiar stepped three squares
    clear of the caster: branch 0 offered the ally standing beside the
    caster and branch 1 offered the ally standing beside the familiar,
    neither offering the other's. The printed single-origin row offered only
    the first, which is the negative control.

    `requires_alt` rather than nothing, for two reasons, and `can_branch`
    reads it for branch 1 only. `dsl.measured_from` falls back to the
    **caster** when the named body is not on the board, which would put a
    second, identical aiming on the card for every character whose familiar
    is not out. And it takes the *first* owned companion with a square and
    cannot be told a kind, so a shaman taking this theme would have the
    reach measured from its spirit -- see `_familiar_placed`, which is why
    the gate is "exactly one placed companion, and it is a familiar".

    **No marker, and the reason is measured rather than assumed.** The one
    thing `measured_from` cannot do is pick between two bodies, and a
    creature cannot have two: `c.call_companion` dismisses whatever is
    standing unless the kind and ref both match, so the only way to hold a
    second is `second=True`, which exactly one printed line allows and no
    row in this tree passes. With one companion the gate above is the whole
    question -- is the single standing body a familiar -- and
    `measured_from` is then guaranteed to return it. Driven: a spirit-only
    caster refuses branch 1 and `c.call_companion(kind="familiar")` over
    that spirit leaves one companion, not two."""
    ally = c.target
    if not c.spend_surge(on=ally):
        c.flat(c.surge_value(of=ally), on=ally)
    c.temp_hp(c.surge_value(of=ally), on=c.me)


@power("p16567", level=6, cls="x7_999", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.DIVINE, Keyword.FEAR, Keyword.ILLUSION])
def p16567(c: Cast) -> None:
    """`c.cannot_attack` bars one named creature at a time, so the printed
    "enemies cannot attack you or your familiar" is a pair of holds per
    enemy."""
    pet = c.familiar()
    for foe in c.enemies():
        c.cannot_attack(on=foe, against=c.me, until=When.SONT)
        if pet is not None:
            c.cannot_attack(on=foe, against=pet, until=When.SONT)


@power("p16568", level=10, cls="x7_999", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.DIVINE, Keyword.POLYMORPH])
def p16568(c: Cast) -> None:
    """"Change between forms as a minor action" is `revert=`, which is what
    that argument is for.

    **The reach was never dropped and the marker was wrong.** `c.threatens(2)`
    lays *two* modifiers -- the `threatening_reach` flag and `reach` at
    `squares_ - 1` -- and `dsl._stretched` reads `reach` for a melee range and
    adds it to the range *before* the area is cut, so the extra square decides
    what may be aimed at and not merely what the opportunity window covers.
    Driven both ways: a melee 1 row offered a target two squares off with this
    standing and none without it. One call says both halves of the printed
    sentence, so a second `c.bonus("reach", 1)` would be a square too far."""
    c.form(until=When.ENCOUNTER, revert=MINOR, label=c.ref)
    c.bonus(WILL, 2, kind="power", on=c.me, until=When.ENCOUNTER)
    c.threatens(2, on=c.me, until=When.ENCOUNTER)
