"""Theme powers, fourteen themes.

`cls` is the theme's alias ref, the way a racial row is keyed by the race.

Two things run through the whole batch.

**"Primary ability vs. <defence>".** A theme never learns which class took
it, so its attack line names no ability and `Attack` needs one or a printed
bonus. Where the attack is the whole row that is a `todo=`; where the row
also has an Effect that stands on its own -- the conjurations, mostly -- the
Effect is written and the attack half is a `dropped=`. `c.best_ability()` is
the same hole for the rows that print "highest ability modifier", which is a
different sentence and already has its own group.

**Stances and conjurations.** A conjuration that pays out when dismissed is
`c.conjure` plus a holder effect made endable: `c.endable(hold, MINOR,
then=...)` is the printed "as a minor action you can dismiss it to ...", and
the aura around the conjuration is what "while adjacent to it" reads.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.powers.druid.forms import in_beast_form
from combat_engine.engine import (
    AC,
    ANY_CREATURE,
    AT_WILL,
    DAILY,
    DEFENCES,
    EACH_OTHER,
    ENCOUNTER,
    EVERY_DIE,
    FORT,
    FREE,
    INTERRUPT,
    MELEE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    RANGED,
    REACTION,
    REF,
    SELF,
    STANDARD,
    WILL,
    Ability,
    ActionType,
    Attack,
    Cast,
    CloseBurst,
    Condition,
    DamageType,
    Health,
    Keyword,
    Melee,
    Pick,
    Ranged,
    Target,
    Trigger,
    Usage,
    When,
    World,
    about_me,
    both,
    by_me,
    by_melee,
    by_ranged,
    check_failed,
    get,
    my_check,
    power,
    query,
    targets_me,
    would_hit_me,
)
from combat_engine.engine.components import (
    Companion,
    Conjuration,
    Defences,
    Position,
    Powers,
)
from combat_engine.engine.durations import Effect
from combat_engine.engine.events import (
    AdjacencyGained,
    AttackRolled,
    Bloodied,
    DamageApplied,
    DamageRolled,
    Fell,
    Hit,
    InitiativeRolled,
    Miss,
    PowerResolved,
    SavingThrow,
    SkillCheck,
    SurgeSpent,
    TurnEnd,
)
from combat_engine.engine.grid import spread
from combat_engine.engine.query import (
    adjacent,
    allies,
    began_turn_bloodied,
    in_the_shape_of,
    types_of,
)

X7_654 = "x7_654"
X7_676 = "x7_676"
X7_850 = "x7_850"
X7_855 = "x7_855"
X7_864 = "x7_864"
X7_887 = "x7_887"
X7_927 = "x7_927"
X7_945 = "x7_945"
X7_974 = "x7_974"
X7_986 = "x7_986"
X7_994 = "x7_994"
X7_1008 = "x7_1008"
X7_1010 = "x7_1010"
X7_1022 = "x7_1022"

PRIMAL_CONJ = [Keyword.PRIMAL, Keyword.CONJURATION]
PRIMAL_IMPL_CONJ = [Keyword.PRIMAL, Keyword.IMPLEMENT, Keyword.CONJURATION]

#: The theme's attack line is "Primary ability vs. X" and a theme does not
#: know which class took it.
PRIMARY = ("c.ability_for(ref)",)


def _bloodied(world: World, eid: int) -> bool:
    health = world.get(eid, Health)
    return health is not None and health.hp * 2 <= health.max_hp


def _minion_within(world: World, eid: int, reach: int) -> bool:
    """"Your animal minion must be within N squares of you." """
    for other in query.creatures(world):
        pet = world.get(other, Companion)
        if pet is not None and pet.owner == eid:
            return query.distance_between(world, eid, other) <= reach
    return False


def _at_will_weapon(ref: str) -> bool:
    """A basic attack, or an at-will weapon attack power."""
    if ref in (MELEE, RANGED):
        return True
    p = get(ref)
    return p is not None and p.usage is Usage.AT_WILL and Keyword.WEAPON in p.keywords


def _weapon_attack(ref: str) -> bool:
    """A melee or ranged weapon attack power."""
    if ref in (MELEE, RANGED):
        return True
    p = get(ref)
    if p is None or Keyword.WEAPON not in p.keywords or p.attack_of(0) is None:
        return False
    return p.reach_of(0).kind in ("melee", "ranged")


def _beast_form_power(ctx: dict[str, Any]) -> bool:
    """Is the power this modifier is being asked about a beast form power?

    "Your beast form attack powers deal 1d6 extra damage" is a gate on the
    keyword of the row being used, not on the shape the character is wearing
    -- and the two read alike in English, which is how the marker on
    `p16539` came to name the shape. A creature can be a beast and swing
    something that is not a beast form power.

    The damage context names the power as `power`, the same key the attack
    context uses, so one reader serves both sides.
    """
    p = get(str(ctx.get("power") or ""))
    return p is not None and Keyword.BEAST_FORM in p.keywords


def _by_attack(ref: str) -> bool:
    """Did an attack deal this, rather than a burn or an ongoing?"""
    p = get(ref)
    return p is not None and p.attack_of(0) is not None


def _defences(c: Cast, value: int, *, until: When, on: int | None = None) -> None:
    """"A +N power bonus to all defenses" -- all four, not just AC."""
    who = c.me if on is None else on
    for defence in DEFENCES:
        c.bonus(defence, value, kind="power", on=who, until=until)


def _primary(c: Cast) -> int:
    """"Primary ability vs. X" as an attack bonus, for a **secondary** attack.

    A row whose own action is the attack says this in its header --
    `Attack(Pick.PRIMARY, ...)`, and then `c.attack_mod` follows whatever it
    resolved to. The x7_654 rows print their attack inside an Effect, as
    something the caster spends a *later* standard action on, so there is no
    header line for it to be and the pair is joined up here: `c.primary` says
    which ability, and the per-ability property is the whole bonus with half
    level, proficiency and enhancement already in it.
    """
    return {
        Ability.STR: c.str_,
        Ability.CON: c.con_,
        Ability.DEX: c.dex_,
        Ability.INT: c.int_,
        Ability.WIS: c.wis_,
        Ability.CHA: c.cha_,
    }[c.primary]


# -- x7_654: conjured elementals ---------------------------------------------


@power(
    "p11804",
    level=0,
    cls=X7_654,
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=PRIMAL_IMPL_CONJ,
)
def p11804(c: Cast) -> None:
    """A spirit with a defence aura, and a standard action that spends it on
    one swing.

    The dismissal is `c.endable` with a `STANDARD` cost -- the same shape
    `p11807` uses for its minor -- so the option appears on the caster's card
    and the payout is the attack. `from_=spirit` is what makes it a melee 1
    from the spirit's square while the numbers stay the caster's.

    The -2 is untyped: the card prints "a -2 penalty" with no type word, so it
    must not go through `_defences`, which lays a *power* bonus.
    """
    spirit = c.conjure(until=When.ENCOUNTER, sustain=None)
    ring = c.aura(1, on=spirit, until=When.ENCOUNTER, label=c.ref)
    for defence in DEFENCES:
        c.grants_in(ring, defence, 1, side="team", kind="power")
    hold = c.effect(c.ref, until=When.ENCOUNTER, on=c.me)

    def dismiss() -> None:
        near = sorted(c.within(1, of=spirit, side="enemy"))
        foe = c.choose(near, "who to strike from it") if near else None
        if foe is not None and c.attack(_primary(c), REF, on=foe, from_=spirit):
            c.damage("1d10", c.primary_mod, on=foe)
            c.penalty("attack", 2, on=foe, until=When.EONT)
            for defence in DEFENCES:
                c.penalty(defence, 2, on=foe, until=When.EONT)
        c.dispel(spirit)

    c.endable(hold, STANDARD, then=dismiss)


@power(
    "p11807",
    level=2,
    cls=X7_654,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=PRIMAL_CONJ,
)
def p11807(c: Cast) -> None:
    """The dismissal is a holder effect made endable for a minor action --
    ending it is what pays the temporary hit points out and banishes the
    conjuration."""
    spirit = c.conjure(until=When.ENCOUNTER, sustain=None)
    ring = c.aura(1, on=spirit, until=When.ENCOUNTER, label=c.ref)
    for defence in DEFENCES:
        c.grants_in(ring, defence, 1, side="team", kind="power")
    hold = c.effect(c.ref, until=When.ENCOUNTER, on=c.me)

    def dismiss() -> None:
        amount = 5 + c.level // 2
        c.temp_hp(amount, on=c.me)
        for ally in c.within(1, of=spirit, side="ally"):
            c.temp_hp(amount, on=ally)
        c.dispel(spirit)

    c.endable(hold, MINOR, then=dismiss)


@power(
    "p11808",
    level=3,
    cls=X7_654,
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=PRIMAL_IMPL_CONJ,
)
def p11808(c: Cast) -> None:
    """"Enemies grant combat advantage while adjacent to it" is written now.

    It is geometry rather than a duration -- the question has to be re-asked
    as creatures move in and out -- and that is exactly what
    `c.grants_advantage(when=)` is: a gated modifier that
    `query.has_combat_advantage` reads with the attack context, rather than a
    relation, which carries no predicate. `ctx["target"]` is the creature
    being asked about, so the gate is `c.adjacent_to(spirit, that creature)`.

    Laid once per live enemy, which is what the relation's arity forces. An
    enemy that arrives *after* this is cast is not covered -- the card says
    "enemies", not "these enemies" -- and that is a smaller miss than the
    whole clause was.

    **And the dismissal is written.** "As a standard action, you can dismiss it
    and make a close burst 1 attack centred on its square" is `c.endable` with a
    `then=` -- the offer is `Effect.drop_cost`, which `actions.legal` hands to
    whoever conjured it, and `drop_then` is a payout that runs for a deliberate
    dismissal and for nothing else. Not for the clock, which is right: the card
    pays for *choosing*, and a spirit that simply expires attacks nobody.

    The burst is centred on the spirit's square, **captured when it is
    conjured**, and that is correct here rather than lazy: `drop_then` runs
    *after* the effect ends, the effect's `on_end` despawns the conjuration, so
    by the time the payout runs there is no entity left to measure from. This
    spirit is conjured with no `speed`, so it cannot be moved and its square at
    dismissal is the square it was made on.
    
    A conjuration that *can* be walked would need the live square and there is
    nowhere to read it from at that moment -- noted in #296 rather than worked
    around, because no row in the tree wants it yet.

    `c.ability_for()` is the damage line's "+ ability modifier", which is the
    thing `PRIMARY` was asking for and which exists. See #296.
    """
    spirit = c.conjure(until=When.EONT, sustain=None)
    c.aura(1, on=spirit, until=When.EONT, label=c.ref)

    seat = c.world.get(spirit, Position)
    if seat is None:
        return
    where = seat.square

    def dismissed() -> None:
        near = spread({where}, 1)
        for foe in sorted(f for f in c.enemies()
                          if (at := c.world.get(f, Position)) is not None
                          and at.squares & near):
            # Longhand, because this row declares no attack line and should not:
            # casting it conjures and attacks nobody, and the swing belongs to the
            # dismissal. `c.ability_for()` is the card's "Primary ability", which
            # falls back to the best modifier on the sheet for a row with no
            # declared line -- which is what Primary means.
            if c.attack(c.attack_with(c.ability_for()), REF, on=foe):
                c.damage("1d10", c.mod(c.ability_for()), on=foe)
                # `c.cannot_shift` bars a shift and leaves being shoved alone, which is
                # what "the target can't shift" says -- `c.immobilized` would stop
                # it walking too.
                c.cannot_shift(on=foe, until=When.EONT)

    conj = c.world.get(spirit, Conjuration)
    if conj is not None:
        c.endable(c.world.effects.live.get(conj.effect), STANDARD, then=dismissed)

    def beside(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        return who is not None and c.adjacent_to(spirit, who)

    for foe in c.enemies():
        c.grants_advantage(on=foe, until=When.EONT, to="team", when=beside)


@power(
    "p11811",
    level=5,
    cls=X7_654,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=PRIMAL_CONJ,
)
def p11811(c: Cast) -> None:
    """Four conjured elementals, each with an aura that helps whoever stands
    in it.

    **Both halves are written now.** The attack bonus always was; the "+1d6
    to damage rolls on melee attacks" half wanted a *rolled* modifier on a
    zone and `c.grants_in` carried only a flat one. The gate half had
    already arrived -- narrowing to melee is a lambda -- but a gate on a
    bonus that cannot be rolled buys nothing, which is why one marker
    covered the clause rather than two: this row would have reported ready
    when only the useless half landed.

    `kind="power"` on both, which is the word the card prints before
    "bonus"."""
    made: list[int] = []
    for _ in range(4):
        elemental = c.conjure(until=When.ENCOUNTER, sustain=None)
        if not elemental:
            continue
        made.append(elemental)
        ring = c.aura(1, on=elemental, until=When.ENCOUNTER, label=c.ref)
        c.grants_in(ring, "attack", 1, side="ally", kind="power")
        c.grants_in(
            ring, "damage", 0, side="ally", kind="power", dice="1d6",
            when=lambda ctx: not ctx.get("ranged"),
        )
    hold = c.effect(c.ref, until=When.ENCOUNTER, on=c.me)

    def dismiss() -> None:
        beside = {friend: elemental for elemental in made
                  for friend in c.within(1, of=elemental, side="ally")}
        friend = c.whom(beside, "who attacks", to="aid")
        if friend is not None:
            made.remove(beside[friend])
            c.dispel(beside[friend])
            c.grant_basic(friend)

    c.endable(hold, MINOR, then=dismiss)


@power(
    "p11814",
    level=6,
    cls=X7_654,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=PRIMAL_CONJ,
)
def p11814(c: Cast) -> None:
    """`speed=1` is the printed "you can move the elemental 1 square"; the
    engine spends a move action on it rather than the free window the card
    opens at the start of your turn, which is the only difference."""
    elemental = c.conjure(until=When.ENCOUNTER, sustain=None, speed=1)

    def shove(ev: TurnEnd) -> None:
        if ev.actor != elemental and c.adjacent_to(elemental, ev.actor):
            c.push(1, on=ev.actor, by=elemental)

    c.watch(TurnEnd, shove, until=When.ENCOUNTER, on=c.me)
    hold = c.effect(c.ref, until=When.ENCOUNTER, on=c.me)

    def dismiss() -> None:
        near = c.within(1, of=elemental, side="ally")
        friend = c.whom(near, "who may shift", to="guard")
        if friend is not None:
            c.shift(5, who=friend)
        c.dispel(elemental)

    c.endable(hold, MINOR, then=dismiss)


@power(
    "p11815",
    level=7,
    cls=X7_654,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=PRIMAL_IMPL_CONJ,
)
def p11815(c: Cast) -> None:
    """An elemental with an attack aura, spent on one swing that drags its
    target back to it.

    "2 damage for each bloodied ally with line of sight to the elemental" is
    counted at the moment the swing lands rather than when the elemental was
    conjured, which is what the card asks and is why it is inside `strike`.
    `query.sees_through` is the sight question asked of somebody other than
    the caster -- `c.can_see` only ever answers for the caster.

    The slide names its square rather than a distance, because "3 squares **to
    a square adjacent to the elemental**" is a destination and `c.slide`
    takes one.
    """
    elemental = c.conjure(until=When.EONT, sustain=None)
    ring = c.aura(1, on=elemental, until=When.EONT, label=c.ref)
    c.grants_in(ring, "attack", 1, side="team", kind="power")
    hold = c.effect(c.ref, until=When.EONT, on=c.me)

    def strike() -> None:
        near = sorted(c.within(1, of=elemental, side="enemy"))
        foe = c.whom(near, "who to strike from it", to="harm")
        if foe is not None and c.attack(_primary(c), WILL, on=foe, from_=elemental):
            watching = sum(
                1
                for ally in c.within(20, side="team")
                if c.bloodied(on=ally)
                and query.sees_through(c.world, ally, elemental)
            )
            c.damage("2d8", c.primary_mod + 2 * watching, on=foe)
            beside = sorted(
                sq
                for sq in spread(query.squares(c.world, elemental), 1)
                if sq not in query.squares(c.world, elemental)
            )
            to = c.choose(beside, f"{c.ref}: where to slide it")
            if to is not None:
                c.slide(3, on=foe, to=to)
        c.dispel(elemental)

    c.endable(hold, STANDARD, then=strike)


@power(
    "p11818",
    level=9,
    cls=X7_654,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=PRIMAL_IMPL_CONJ,
)
def p11818(c: Cast) -> None:
    """Four elementals, and one standard action that swings from every one of
    them still standing.

    **No damage on a hit at this level.** The card's Hit line is the restrain
    and the burn; the dice only arrive on the Level 19 and 29 lines, which are
    out of scope. Writing `2d6` here would be a paragon number in a heroic
    row.

    "One, two, three, or four creatures, each adjacent to at least one
    tortured elemental" is one target per elemental, chosen when the action is
    spent -- so it is a loop over the elementals rather than a `target=` on
    the header, which would have to name its creatures before any of them
    stood.

    An elemental is removed on a hit and stays on a miss, which is what makes
    this spendable four times over a fight.
    """
    standing = [c.conjure(until=When.ENCOUNTER, sustain=None) for _ in range(4)]
    hold = c.effect(c.ref, until=When.ENCOUNTER, on=c.me)

    def swing() -> None:
        for elemental in list(standing):
            near = sorted(c.within(1, of=elemental, side="enemy"))
            foe = c.choose(near, "who this one strikes") if near else None
            if foe is None:
                continue
            if c.attack(_primary(c), REF, on=foe, from_=elemental):
                c.condition(Condition.RESTRAINED, on=foe, until=When.SAVE_ENDS)
                c.ongoing(5, on=foe)
                standing.remove(elemental)
                c.dispel(elemental)
            else:
                c.slide(1, on=foe)
                c.slide(1, on=elemental)

    c.endable(hold, STANDARD, then=swing)


@power(
    "p11821",
    level=10,
    cls=X7_654,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL, Keyword.HEALING, Keyword.CONJURATION],
)
def p11821(c: Cast) -> None:
    """An elemental that pays extra on a surge spent beside it, and can be
    spent to catch a dying ally.

    `SurgeSpent` is the event, and its docstring says why it exists: three
    places decremented a surge silently, so "when a creature spends a healing
    surge in this aura" could never see it. Adjacency is asked when the surge
    is spent rather than when the elemental was conjured.

    "Regains additional hit points" is healing and not temporary hit points,
    so it is `c.heal` -- the surge itself has already been paid out by
    whatever spent it.
    """
    elemental = c.conjure(until=When.ENCOUNTER, sustain=None)
    c.aura(1, on=elemental, until=When.ENCOUNTER, label=c.ref)
    hold = c.effect(c.ref, until=When.ENCOUNTER, on=c.me)

    def extra(ev: SurgeSpent) -> None:
        if hold is None or hold.ended or c.primary_mod <= 0:
            return
        # `side="team"` is the caster **and** allies, which is exactly "you
        # and each ally"; `"ally"` leaves the caster out and the card does not.
        if ev.actor not in c.within(1, of=elemental, side="team"):
            return
        c.heal(c.primary_mod, on=ev.actor)

    c.watch(SurgeSpent, extra, until=When.ENCOUNTER, on=c.me)

    def rescue(ev: SavingThrow) -> None:
        if ev.saved or ev.actor == c.me or hold is None or hold.ended:
            return
        if not c.is_(Condition.DYING, on=ev.actor) or not c.can_see(ev.actor):
            return
        c.surge(on=ev.actor)
        _defences(c, 4, until=When.SOTNT, on=ev.actor)
        c.dispel(elemental)
        c.end_effect(hold)

    c.watch(SavingThrow, rescue, until=When.ENCOUNTER, on=c.me)


# -- x7_676: the critical-hit psion ------------------------------------------


@power(
    "p12375",
    level=0,
    cls=X7_676,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=REF),
)
def p12375(c: Cast) -> None:
    """Psychic damage, and a wider critical range against that creature.

    **The modifier sits on the caster, not the target.** "*Your* attacks
    against the target" is a fact about your rolls, and `resolve.attack` reads
    `crit_range` off the attacker -- laid on the target it would be consulted
    by nothing. The narrowing is the attack context's `target`.

    18-20 is `crit_range` 2: `resolve.attack` computes the floor as
    `20 - crit_range`.
    """
    if not c.strike():
        return
    c.damage("1d8", c.attack_mod, dtype=DamageType.PSYCHIC)
    foe = c.target
    if foe is None:
        return
    c.bonus(
        "crit_range",
        2,
        on=c.me,
        until=When.EONT,
        when=lambda ctx: ctx.get("target") == foe,
    )


@power(
    "p12376",
    level=2,
    cls=X7_676,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC],
)
def p12376(c: Cast) -> None:
    """Defences, and temporary hit points the first critical pays for.

    "If you score a critical hit" is one payment, not one per critical, so the
    watcher spends itself.
    """
    _defences(c, 2, until=When.EONT)
    paid = [False]

    def crit(ev: Hit) -> None:
        if paid[0] or ev.attacker != c.me or not ev.critical:
            return
        paid[0] = True
        c.temp_hp(5 + c.primary_mod, on=c.me)

    c.watch(Hit, crit, until=When.EONT, on=c.me)


@power(
    "p12377",
    level=3,
    cls=X7_676,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[
        Keyword.PSIONIC,
        Keyword.IMPLEMENT,
        Keyword.PSYCHIC,
        Keyword.FIRE,
    ],
    attack=Attack(Pick.PRIMARY, vs=REF),
)
def p12377(c: Cast) -> None:
    """Psychic damage, and a critical sets the target and its neighbours
    burning.

    Read off `c.result` rather than watched on `Hit`: the question is about
    *this* attack, which the cast is still holding, and a watcher would also
    answer for the next one.
    """
    if not c.strike():
        return
    c.damage("2d6", c.attack_mod, dtype=DamageType.PSYCHIC)
    foe = c.target
    if foe is None or not getattr(c.result, "critical", False):
        return
    c.ongoing(5, DamageType.FIRE, on=foe)
    for other in c.within(1, of=foe, side="enemy"):
        if other != foe:
            c.ongoing(5, DamageType.FIRE, on=other)


@power(
    "p12378",
    level=5,
    cls=X7_676,
    usage=DAILY,
    action=REACTION,
    reach=CloseBurst(2),
    target=EACH_OTHER,
    keywords=[
        Keyword.PSIONIC,
        Keyword.IMPLEMENT,
        Keyword.PSYCHIC,
        Keyword.FORCE,
    ],
    trigger="an enemy in the burst damages you with an attack",
    on=Trigger(DamageApplied, targets_me, "an enemy damages you with an attack"),
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12378(c: Cast) -> None:
    """A burst answering whoever hurt you, and a bonus each critical renews.

    Re-laying the bonus one point larger is what extends it: two power
    bonuses do not add and the larger wins, so the printed escalation is the
    same call with a bigger number rather than a delta.

    The Effect is under `c.first` now that the header declares targets -- the
    body runs once per creature in the burst, and the bonus is one bonus.
    """
    if c.first:
        step = [2]
        _defences(c, step[0], until=When.EONT)

        def sharpen(ev: Hit) -> None:
            if ev.attacker != c.me or not ev.critical:
                return
            step[0] += 1
            _defences(c, step[0], until=When.EONT)
            for foe in c.enemies():
                if c.distance(foe) <= 5:
                    c.flat(5, dtype=DamageType.PSYCHIC, on=foe)

        c.watch(Hit, sharpen, until=When.ENCOUNTER, on=c.me)
    if c.strike():
        c.damage("2d8", c.attack_mod, dtype=DamageType.FORCE)
        c.push(2)
    else:
        c.half_damage("2d8", c.attack_mod, dtype=DamageType.FORCE)


@power(
    "p12379",
    level=6,
    cls=X7_676,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC, Keyword.STANCE],
)
def p12379(c: Cast) -> None:
    """Resistance of one kind does not stack -- the highest applies -- so
    the escalation is the running total handed over again, not a delta."""
    c.stance(label=c.ref)
    held = [5]
    seen = [-1]
    c.resist(held[0], until=When.STANCE, on=c.me)

    def harden(ev: Hit) -> None:
        if ev.attacker != c.me or not ev.critical or held[0] >= 10:
            return
        if seen[0] == c.world.round:
            return
        seen[0] = c.world.round
        held[0] += 1
        c.resist(held[0], until=When.STANCE, on=c.me)

    c.watch(Hit, harden, until=When.STANCE, on=c.me)


@power(
    "p12380",
    level=7,
    cls=X7_676,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12380(c: Cast) -> None:
    """Psychic damage, and more of it plus a daze on a critical.

    `c.flat` and not a bigger `c.damage`: "takes 10 extra psychic damage" is a
    fixed amount, and `c.damage` maxes its dice on a critical -- which this
    roll already was.
    """
    if not c.strike():
        return
    c.damage("2d8", c.attack_mod, dtype=DamageType.PSYCHIC)
    if getattr(c.result, "critical", False):
        c.flat(10, dtype=DamageType.PSYCHIC)
        c.dazed(until=When.EONT)


@power(
    "p12381",
    level=9,
    cls=X7_676,
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12381(c: Cast) -> None:
    """A burn that punishes failing to shake it off, and a daze on any
    critical while it holds.

    The Effect applies whether or not the attack landed, so the strike is
    asked for the Hit line alone and the rest is laid either way.
    """
    victim = c.target
    if c.strike():
        c.damage("1d8", c.attack_mod, dtype=DamageType.PSYCHIC)
    burn = c.ongoing(5, DamageType.PSYCHIC, on=victim)

    def failed(ev: SavingThrow) -> None:
        if ev.actor != victim or ev.saved or burn is None or burn.ended:
            return
        c.flat(ev.natural + ev.bonus, dtype=DamageType.PSYCHIC, on=victim)

    def rattle(ev: Hit) -> None:
        if ev.attacker != c.me or not ev.critical or burn is None or burn.ended:
            return
        c.dazed(on=victim, until=When.EONT)

    c.watch(SavingThrow, failed, until=When.ENCOUNTER, on=c.me)
    c.watch(Hit, rattle, until=When.ENCOUNTER, on=c.me)


@power(
    "p12382",
    level=10,
    cls=X7_676,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC, Keyword.PSYCHIC, Keyword.STANCE],
)
def p12382(c: Cast) -> None:
    """"Damaged by an attack" is read off `DamageApplied.detail` -- the row
    that dealt it -- rather than off the source alone, so a burn or an
    ongoing does not pay the thorns out."""
    worn = c.stance(label=c.ref)

    def thorns(ev: DamageApplied) -> None:
        if ev.target != c.me or ev.source == c.me or ev.amount <= 0:
            return
        if not _by_attack(ev.detail):
            return
        c.flat(5, dtype=DamageType.PSYCHIC, on=ev.source)

    def spend(ev: Hit) -> None:
        if ev.attacker != c.me or not ev.critical or worn.ended:
            return
        c.end_effect(worn)
        c.flat(10, dtype=DamageType.PSYCHIC, on=ev.target, hit=ev)

    c.watch(DamageApplied, thorns, until=When.STANCE, on=c.me)
    c.watch(Hit, spend, until=When.STANCE, on=c.me)


# -- x7_850: the animal minion -----------------------------------------------


@power(
    "p14099",
    level=0,
    cls=X7_850,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL],
    requires=lambda world, eid: _minion_within(world, eid, 5),
    requires_text="your animal minion must be within 5 squares of you",
)
def p14099(c: Cast) -> None:
    """The Requirement is a board question asked afresh each round, so it is
    `requires=` rather than a gate inside the body."""
    c.grants_advantage(on=c.target, to="me", until=When.EOT)


@power(
    "p14100",
    level=2,
    cls=X7_850,
    usage=AT_WILL,
    action=STANDARD,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=lambda world, eid: _minion_within(world, eid, 10),
    requires_text="your animal minion must be in the burst",
)
def p14100(c: Cast) -> None:
    """"Any action it is physically capable of performing" is a DM ruling.
    The two the engine can spend are the move and the minion's own attack
    line, and `c.command` rolls the second from the minion's numbers."""
    pet = c.companion()
    if pet is None:
        return
    c.move_companion(c.speed_of(pet))
    near = c.within(1, of=pet, side="enemy")
    if near:
        c.command(pet, on=near[0])


def _flanking_arrival(world: World, me: int, ev: object) -> bool:
    """An enemy steps into a square from which it flanks me, with my minion
    beside me. `AdjacencyGained` is where the mover has arrived, so the
    flank is a real question by the time this is asked."""
    mover = getattr(ev, "mover", 0)
    if mover in (0, me) or getattr(ev, "other", None) not in (me, mover):
        return False
    if not query.flanked_by(world, me, mover):
        return False
    return _minion_within(world, me, 1)


@power(
    "p14102",
    level=6,
    cls=X7_850,
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PRIMAL],
    trigger=(
        "an enemy enters a square adjacent to you where it flanks you, "
        "and your animal minion is adjacent to you"
    ),
    on=Trigger(
        AdjacencyGained,
        _flanking_arrival,
        "an enemy moves adjacent to you and flanks you",
    ),
)
def p14102(c: Cast) -> None:
    c.cannot_be_flanked(on=c.me, until=When.EONT)
    _defences(c, 2, until=When.EONT)


@power(
    "p14103",
    level=10,
    cls=X7_850,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(100),
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
    requires=lambda world, eid: _minion_within(world, eid, 100),
    requires_text="you must have an animal minion",
    narrative=("skill:perception",),
)
def p14103(c: Cast) -> None:
    """Directing the minion is the combat half and is written, sustained.
    Sharing its senses is the other clause: the narrowing is "what the
    minion can see from where it stands", and a board rolls Perception only
    from the creature whose turn it is, so there is nowhere for a borrowed
    set of senses to be read and nothing is missing. Ranged 1 mile is off
    any board; 100 squares is the same thing in practice."""
    pet = c.companion()
    if pet is None:
        return
    hold = c.effect(c.ref, until=When.SUSTAIN, sustain=STANDARD, on=c.me)

    def direct() -> None:
        standing = c.companion()
        if standing is None:
            return
        c.move_companion(c.speed_of(standing))
        near = c.within(1, of=standing, side="enemy")
        if near:
            c.command(standing, on=near[0])

    direct()
    c.on_sustain(hold, direct)


# -- x7_855: the fortune teller ----------------------------------------------


def _p14141_arm(c: Cast, mate: int) -> None:
    """Hang the three watches over whatever faces are left on `mate`.

    **Shared by the body and by `resume`**, which is the whole point: the
    body records the faces and arms, and `resume` arms again at the start
    of the next fight without recording anything. One function, so the two
    cannot drift in what they spend or in what order.

    The store is `Powers.kept_rolls[ref]` on the **ally**, not a closure
    and not the caster's: a closure dies with the `World`, and the card
    ends on an extended rest rather than on the encounter.

    The empty list is still the end of the effect -- an exhausted list
    makes every handler a no-op -- and `story.harvest` drops an emptied key
    so nothing is carried forward for a spent row.
    """
    ref = c.ref
    # **Armed once per creature, which `resume` makes necessary.** The
    # watches run `until=When.ENCOUNTER` and a second `Encounter` over the
    # same `World` does not expire them, so arming again would hang a
    # second set and one roll would spend TWO faces -- measured, [7, 4]
    # emptied on a single swing.
    #
    # In production each fight builds a fresh `World` and the sheets are
    # mirrored in and out, so the duplicate cannot arise; this is the guard
    # that makes that an assumption rather than a dependency.
    watching = f"{ref} recorded"
    if any(e.label == watching for e in c.world.effects.of(mate)):
        return

    def left() -> list[int]:
        known = c.world.get(mate, Powers)
        return known.kept_rolls.get(ref, []) if known is not None else []

    def spend(ev: Any, kind: str, *, whose: int) -> None:
        if whose != mate:
            return
        faces = left()
        if not faces:
            return
        if not c.may("use a recorded result", who=mate):
            return
        if c.replace_roll(faces[0], kind=kind, ev=ev):
            faces.pop(0)

    def on_attack(ev: AttackRolled) -> None:
        spend(ev, "attack", whose=ev.attacker)

    def on_save(ev: SavingThrow) -> None:
        spend(ev, "save", whose=ev.actor)

    def on_check(ev: SkillCheck) -> None:
        spend(ev, "check", whose=getattr(ev, "actor", mate))

    c.watch(AttackRolled, on_attack, until=When.ENCOUNTER, on=mate,
            label=watching)
    c.watch(SavingThrow, on_save, until=When.ENCOUNTER, on=mate)
    c.watch(SkillCheck, on_check, until=When.ENCOUNTER, on=mate)


def _p14141_resume(c: Cast) -> None:
    """Re-arm at the start of a later fight. Records nothing.

    `Encounter._resume_carried` builds the `Cast` with `me` set to the
    creature **carrying** the faces, which for this row is the ally rather
    than the caster -- so `mate` is `c.me` here and `c.target` is None.
    """
    _p14141_arm(c, c.me)


@power(
    "p14141",
    level=0,
    cls=X7_855,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=Target("ally", 1, day_locked_by="p14141"),
    keywords=[Keyword.ARCANE],
    resume=_p14141_resume,
)
def p14141(c: Cast) -> None:
    """Three recorded results standing in for the next three d20 rolls of
    three different kinds -- attack, save, skill -- spent in the order they
    come.

    `c.replace_roll` is the verb this waited on and now exists: the roll is
    not made at all, a recorded face is used instead, which is why
    `c.boost_roll` was the wrong neighbour (#495 re-pointed it once already)
    and `c.treat_roll_as` the wrong one too -- that dictates only parity.

    **In order, which is the whole of the bookkeeping.** The three faces are
    kept in a list and popped from the front, so the first d20 the ally
    makes of *any* of the three kinds takes the first recorded result. The
    watches come off when the list empties, so the effect ends when all
    three have been used exactly as printed.

    Asked, not imposed: the card gives the recorded results to the ally and
    the DM's discretion clause is explicitly about declining trivial rolls,
    so `c.may` is put to the creature whose roll it is.

    **The Special is built and it is the clause that makes the row weaker,
    so it is the half worth having.** *"Once anyone has used this power on
    an ally, that ally cannot be targeted by the power again until after he
    or she finishes an extended rest."*

    The note here used to say `Powers.per_day` "counts *uses of a row*,
    which is not this: this is a mark on the target". Both halves of that
    were wrong. The key is an **arbitrary string**, not a ref the holder
    must know -- `story._wear`'s own note says so, because a class
    feature's allowance is keyed on a row that is not in `powers.known` at
    all. And the store is **per creature**: `_wear` and `story.harvest`
    mirror `Powers.per_day` inside a per-party-member loop, so a count
    written on the *ally* travels on the ally's sheet. `sheet.per_day`
    is emptied only by `sheet.per_day.clear()`, which sits inside the
    `if extended` fork -- so the clock is an extended rest and nothing
    else, which is the clause verbatim.

    So the lock is `c.spend_per_day(c.ref, 1, on=mate)` -- the `on=` is the
    only new thing, a kwarg on a verb that was already here -- and
    `Target(day_locked_by=)` is the refusal. **A header field rather than a
    body check**, for the reason `affected_by` gives: a body refusing a
    locked ally would have spent the power to do it.

    "Once **anyone**" needs no bookkeeping about who cast it, because the
    count is on the ally: three different casters read the same number.

    **`dropped=` is now one clause, not two**, and it is a duration rather
    than a lock: *"when you next take an extended rest, the effect ends"*
    implies the recorded faces survive the fight, and `When.ENCOUNTER` is
    the longest duration this engine has -- `durations._UNREACHABLE`'s own
    note says nothing routine ends it, and the encounter ending does. So
    the watches are bounded **tighter** than printed.

    That is a real narrowing and not pedantry, because the DM-discretion
    sentence is only about rolls *"in nondangerous or nonstressful
    situations"* -- it presumes the faces are still there out of combat.
    Carrying them needs a `When` past the encounter and effect state on the
    `Sheet`, which is a subsystem and not a kwarg: `Sheet` persists a fixed
    field per mechanism (`afflictions`, `withheld`, `per_day`) and has no
    general effect store.

    The residue is small and bounded in the generous direction: an ally
    makes several d20 rolls in a fight, so the common case spends all three
    faces inside the encounter that bought them."""
    mate = c.target
    if mate is None:
        return
    # The day-lock, on the ally. `Target(day_locked_by=)` refuses an ally
    # already carrying it on **both** arms -- the offered menu and the
    # explicit-target one -- so a False here would mean the row landed on a
    # target neither arm could have given it, and there is no such path.
    c.spend_per_day(c.ref, 1, on=mate)
    # **Recorded on the ALLY's sheet, not in a closure.** A closure dies
    # with the `World`; the card ends these on an extended rest.
    holder = c.world.get(mate, Powers)
    if holder is None:
        return
    holder.kept_rolls[c.ref] = [c.roll("1d20") for _ in range(3)]
    _p14141_arm(c, mate)


@power(
    "p14142",
    level=2,
    cls=X7_855,
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def p14142(c: Cast) -> None:
    """The darkvision is written now and lasts as long as the card says.

    **The second vantage is written, and the note had the shape of it
    exactly right: a second one, not a different one.** That is why
    `c.line_of_sight_from` was not the answer -- it *replaces* the
    creature's vantage, which is what `p12407` prints ("determine your line
    of sight from that square") and would be a different card here. So
    `Senses.sight_also` is its own field and `query.sight_squares` unions it
    with the creature's own squares.

    The note was wrong on one clause: "every sight question in the engine
    measures from the creature's own squares". They all measure from
    `sight_squares`, which has been the one door since `#1283` and already
    knew how to answer something other than the body.

    *"You need not have line of sight or line of effect to the spot you
    choose"* needs no code, and is why the pool below is unfiltered:
    nothing is traced **to** the spot, it is added to the set sight is
    traced **from**."""
    dark = c.darkvision(until=When.EONT)
    # "Choose any spot within 20 squares of you."
    mine = c.world.get(c.me, Position)
    if mine is None:
        c.sustained(dark, cost=STANDARD)
        return
    spots = sorted(
        sq for sq in spread(mine.squares, 20)
        if c.world.grid.inside(sq) and sq not in mine.squares
    )
    spot = c.choose(spots, f"{c.ref}: where the second eye looks from")
    eye = c.see_from_as_well(spot, until=When.EONT) if spot is not None else None
    c.sustained(dark, eye, cost=STANDARD)


@power(
    "p14143",
    level=6,
    cls=X7_855,
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
    trigger="you are hit by an attack",
    on=Trigger(AttackRolled, would_hit_me, "you are hit by an attack"),
)
def p14143(c: Cast) -> None:
    """An interrupt on `AttackRolled`: the defence is read again once this
    window closes, so the bonus can still turn the blow aside, which is what
    an interrupt against a hit is for. The shift is "after the attack is
    resolved", so it is granted rather than taken here."""
    _defences(c, 2, until=When.EONT)
    c.grant_action("shift", FREE, on=c.me, until=When.EOT)


@power(
    "p14144",
    level=10,
    cls=X7_855,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def p14144(c: Cast) -> None:
    hold = c.effect(c.ref, until=When.SUSTAIN, sustain=MINOR, on=c.me)

    def look() -> None:
        c.see_invisible(on=c.me, until=When.EONT)
        c.bonus("skill:insight", 5, kind="power", on=c.me, until=When.EONT)
        c.bonus("skill:perception", 5, kind="power", on=c.me, until=When.EONT)

    look()
    c.on_sustain(hold, look)


# -- x7_864: the scout -------------------------------------------------------


@power(
    "p14175",
    level=0,
    cls=X7_864,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    trigger=(
        "when using a basic attack or an at-will weapon attack power, "
        "you hit an enemy that is granting combat advantage to you"
    ),
    on=Trigger(Hit, by_me, "you hit an enemy", creature=True),
)
def p14175(c: Cast) -> None:
    """"Granting combat advantage to you" is `ev.result.advantage` read off
    the hit -- asking the board again is too late, a one-shot grant has
    already been spent."""
    ev = c.trigger
    if not c.had_advantage(ev) or not _at_will_weapon(ev.power):
        return
    c.dazed(on=ev.target, until=When.EONT)


@power(
    "p14176",
    level=2,
    cls=X7_864,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL],
)
def p14176(c: Cast) -> None:
    """The speed is exact, and the run clause is written.

    **It was never `c.no_advantage`.** `actions.py` gates the run's combat
    advantage grant on a `"run_exposed"` modifier, so a *negative* one
    turns off that grant and nothing else -- five rows in the tree already
    do it and the key exists for them. `c.no_advantage` was the wrong
    neighbour: it shuts every branch, which is a much larger sentence.

    The attack-penalty half needs nothing, and that is a fact about the
    engine rather than a gap: the run action applies no attack penalty
    anywhere, so there is none to waive."""
    c.bonus("speed", 2, kind="power", on=c.me, until=When.EOT)
    c.penalty("run_exposed", 1, on=c.me, until=When.SONT)


@power(
    "p14177",
    level=6,
    cls=X7_864,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL],
)
def p14177(c: Cast) -> None:
    """The gate is asked per enemy rather than per square, because every one
    of its three halves is a fact about who is looking: `query.cover_between`
    traces corner to corner from the attacker, `query.light_concealment` is
    cancelled by that attacker's own senses, and `query.concealment_of` reads
    the attack context. So "a square with partial cover or partial
    concealment" is asked of each nonadjacent enemy and `c.hide(from_=)`
    lays the hide against the ones it is true of -- which is also the
    printed narrowing to nonadjacent enemies."""
    from combat_engine.engine.types import Cover

    c.shift(1, who=c.me)
    c.move(c.speed_of(c.me), who=c.me)
    for foe in c.enemies():
        if c.distance(foe) <= 1:
            continue
        hidden = (
            query.cover_between(c.world, foe, c.me) >= Cover.PARTIAL
            or query.light_concealment(c.world, foe, c.me) >= Cover.PARTIAL
            or query.concealment_of(c.world, c.me, {"attacker": foe})
            >= Cover.PARTIAL
        )
        if hidden:
            c.hide(from_=foe)


@power(
    "p14178",
    level=10,
    cls=X7_864,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL],
    trigger="you roll initiative at the start of an encounter and are not surprised",
    on=Trigger(InitiativeRolled, about_me, "you roll initiative"),
)
def p14178(c: Cast) -> None:
    """`c.bonus` cannot say this: the initiative bonus is read before the
    d20 and this row answers a roll that has already happened, so it moves
    the creatures in the order instead."""
    if c.is_(Condition.SURPRISED, on=c.me):
        return
    c.initiative(5, on=c.me, kind="power")
    for ally in c.allies():
        c.initiative(5, on=ally, kind="power")


# -- x7_887: the shadow ------------------------------------------------------


@power(
    "p14326",
    level=0,
    cls=X7_887,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.SHADOW],
    trigger=(
        "when using a melee or ranged weapon attack power, you hit a "
        "creature that is granting combat advantage to you"
    ),
    on=Trigger(Hit, by_me, "you hit a creature", creature=True),
)
def p14326(c: Cast) -> None:
    ev = c.trigger
    if not c.had_advantage(ev) or not _weapon_attack(ev.power):
        return
    c.weakened(on=ev.target, until=When.EONT)
    c.shift(2, who=c.me)


@power(
    "p14327",
    level=2,
    cls=X7_887,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=ONE_CREATURE,
    keywords=[Keyword.CHARM],
)
def p14327(c: Cast) -> None:
    """"The next creature to attack the target" is `once=True`, which spends
    the grant on the first attack roll against it rather than on the first
    time a policy thinks about one."""
    c.grants_advantage(on=c.target, to="team", until=When.EONT, once=True)


@power(
    "p14328",
    level=6,
    cls=X7_887,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.SHADOW],
)
def p14328(c: Cast) -> None:
    c.insubstantial(on=c.me, until=When.SONT)
    speed = c.speed_of(c.me)
    c.mode("fly", speed, until=When.EOT, on=c.me)
    c.move(speed, who=c.me)


@power(
    "p14329",
    level=10,
    cls=X7_887,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.CHARM],
    trigger="you make a Diplomacy check or an Intimidate check",
    out_of_combat=True,
)
def p14329(c: Cast) -> None:
    """Neither Diplomacy nor Intimidate is rolled on a board, so the whole
    printed Effect is inert in a fight -- finished, not unwritten."""


# -- x7_927: the flesh warper ------------------------------------------------


def _also_hits(c: Cast, res: Any, defence: Any) -> bool:
    """The roll already made, compared with a second defence.

    A natural 20 hits whatever the number is and a natural 1 misses whatever
    it is, which is the rule the resolver applies to the defence it rolled
    against; anything else is the total against `query.defence`.
    """
    if res.natural == 20:
        return True
    if res.natural == 1:
        return False
    return res.total >= query.defence(c.world, c.target, defence)


@power(
    "p15953",
    level=0,
    cls=X7_927,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ANY_CREATURE,
    keywords=[Keyword.SHADOW, Keyword.IMPLEMENT, Keyword.FEAR],
    attack=Attack((Ability.INT, Ability.WIS, Ability.CHA), vs=FORT),
)
def p15953(c: Cast) -> None:
    """"You make a single attack roll and use it against each defense", so
    there is one roll and three comparisons -- not three attacks. Fortitude
    is the one the header declares and the resolver announces; `_also_hits`
    compares the same total with the other two through `query.defence`,
    which reads the live value including level, modifiers and conditions.

    The printed choice of Intelligence, Wisdom or Charisma is the tuple
    branch of `Attack.ability_for`, which resolves it per caster to whichever
    the holder is best at -- the pick a player would make, and the only one
    makeable without asking mid-roll.
    """
    res = c.strike()
    if res:
        c.prone()
    if _also_hits(c, res, REF):
        c.grants_advantage(until=When.EONT)
    if _also_hits(c, res, WILL):
        c.push(c.speed_of(c.target))


@power(
    "p15954",
    level=2,
    cls=X7_927,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=ONE_ALLY,
    keywords=[Keyword.SHADOW, Keyword.STANCE],
)
def p15954(c: Cast) -> None:
    """The stance is the *target's*, so everything here is aimed with `on=`.
    "Grants combat advantage" names no beneficiary, and the relation names
    one creature at a time, so it is laid once per enemy."""
    ally = c.target
    c.stance(on=ally, conditions=(Condition.SLOWED,), label=c.ref)
    c.bonus("attack", 2, kind="power", on=ally, until=When.STANCE)
    c.bonus("damage", 4, kind="power", on=ally, until=When.STANCE)
    for foe in c.enemies():
        c.grants_advantage(on=ally, to=foe, until=When.STANCE)


_ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.THUNDER,
)


def _ally_burned_nearby(world: World, me: int, ev: object) -> bool:
    """An ally -- not me -- within 5 takes damage of one of five types.
    `DamageRolled` names its subject `target`, so `ally_within` is false on
    it forever: that one reads `actor` and falls through to the attacker."""
    who = getattr(ev, "target", None)
    if who is None or who == me:
        return False
    if query.team(world, who) is not query.team(world, me):
        return False
    if not types_of(ev, _ELEMENTS):
        return False
    return query.distance_between(world, me, who) <= 5


@power(
    "p15955",
    level=6,
    cls=X7_927,
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=CloseBurst(5),
    target=NO_TARGET,
    keywords=[Keyword.SHADOW],
    trigger=(
        "an ally within 5 squares of you takes acid, cold, fire, lightning, "
        "or thunder damage"
    ),
    on=Trigger(DamageRolled, _ally_burned_nearby, "an ally nearby takes elemental damage"),
)
def p15955(c: Cast) -> None:
    """`DamageRolled` and not `DamageApplied`: an interrupt has to lay the
    resistance while the number is still rolled and unspent."""
    ev = c.trigger
    who = ev.target
    for kind in types_of(ev, _ELEMENTS):
        c.resist(10, kind, on=who, until=When.EONT)
    for near in c.within(1, of=who):
        if near != who:
            c.flat(5, dtypes=ev.types(), on=near)


def _it_resists_my_blow(world: World, me: int, ev: Any) -> bool:
    held = world.get(ev.target, Defences)
    return ev.source == me and held is not None and any(
        held.resist.get(k, 0) > 0 for k in types_of(ev))


@power(
    "p15956",
    level=10,
    cls=X7_927,
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.SHADOW],
    trigger="you hit an enemy that has resistance to your attack's damage type",
    on=Trigger(DamageRolled, _it_resists_my_blow, "you damage an enemy that resists it",
               creature=True),
)
def p15956(c: Cast) -> None:
    """The vulnerability equals the resistance that was lost, so that is read first. A
    negative `c.resist` takes it off. "Save ends both" is one save: the vulnerability is
    the hold, and its end puts everything back."""
    foe = c.trigger.target
    lost = {k: n for k in types_of(c.trigger) if (n := c.resistances(on=foe).get(k, 0)) > 0}
    hold = None
    rest: list[Effect] = []
    for kind, amount in lost.items():
        until = When.SAVE_ENDS if hold is None else When.ENCOUNTER
        weak = c.vulnerable(amount, kind, on=foe, until=until)
        bare = c.resist(-amount, kind, on=foe, until=When.ENCOUNTER)
        rest += [e for e in (weak if hold is not None else None, bare) if e is not None]
        hold = hold or weak

    def restored() -> None:
        for eff in rest:
            c.end_effect(eff, why="saved")

    if hold is not None:
        hold.on_end.append(restored)


@power(
    "p16065",
    level=0,
    cls=X7_945,
    usage=ENCOUNTER,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.ELEMENTAL, Keyword.WEAPON],
    trigger="an adjacent enemy misses you with a melee attack",
    on=Trigger(Miss, both(targets_me, by_melee), "an adjacent enemy misses you"),
    attack=Attack(Pick.HIGHEST, vs=REF),
)
def p16065(c: Cast) -> None:
    """"Highest ability modifier vs. Reflex" is `Pick.HIGHEST`, resolved per
    caster in `Attack.ability_for` -- the theme spelling, since a theme does
    not know which class took it. The damage line prints no ability modifier
    beside the weapon dice, so none is added."""
    if c.strike():
        c.damage(c.w())
        c.slide(2)
        c.grants_advantage(until=When.EONT)


@power(
    "p16066",
    level=2,
    cls=X7_945,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC, Keyword.ELEMENTAL],
)
def p16066(c: Cast) -> None:
    """The shift and the defences are exact.

    **Re-pointed, and the third spelling is the first one with a subject.**
    The clause is *"climbing or balancing doesn't cause you to grant combat
    advantage"*, and the marker read `c.grants_advantage(when=)`, then
    `c.no_advantage(cause=)`. Both describe a waiver, and **there is
    nothing here to waive**: measured over `query.has_combat_advantage`,
    its routes are a condition, the `GRANTS_CA_TO` relation, three
    modifier keys and a flank. Climbing and balancing are not among them,
    and nothing in `movement.py` or `skills.py` grants one -- so a waiver
    aimed at that cause would have been a no-op dressed as a fix, and
    `c.no_advantage(cause=)` would have been a parameter nobody could
    demonstrate.

    What was missing is the **printed rule underneath**: a climbing
    creature grants combat advantage in the first place. That is landed now
    rather than filed, because the change earns itself twice over --
    `m6371a0` prints *"can climb at full speed and does not grant combat
    advantage while doing so"*, a card that **waives** the rule, and it had
    been marked `out_of_combat=True` on the very same reasoning as this
    note: "there is no rule here to lift". Two rows, from opposite sides,
    each having written down that the baseline was absent.

    `query._has_combat_advantage` carries it, reading `Movement.using` so
    it asks what the creature is *doing* rather than what it could do --
    `c.moving_as`'s distinction. `c.climbs_steadily` is the waiver, and it
    is narrow on purpose: `c.no_advantage` would also shut off flanking,
    being unseen and an outright grant, which this card does not take away.

    **The balancing half is vacuous rather than dropped.** Nothing in the
    engine models balancing -- grep finds the word twice and neither is a
    state -- so nothing can put a creature in it and nothing can make one
    grant for it. That is measured, not assumed, and it is why the clause
    reads as fully written with only the climbing half implemented.

    See `a-marker-may-name-a-verb-when-the-gap-is-a-layer-below`: read the
    verb first, then what the verb would read.
    """
    c.ignores_difficult(on=c.me, until=When.EOT)
    c.shift(3, who=c.me)
    _defences(c, 2, until=When.EONT)
    # *"...and climbing or balancing doesn't cause you to grant combat
    # advantage."* The rule it waives exists now, so this is a real
    # suppression rather than a no-op. Narrow deliberately: a climbing
    # creature that is also flanked still grants, which is what the page
    # leaves standing.
    c.climbs_steadily(on=c.me, until=When.EONT)


@power(
    "p16067",
    level=6,
    cls=X7_945,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ANY_CREATURE,
    keywords=[Keyword.PSIONIC, Keyword.ELEMENTAL, Keyword.HEALING],
)
def p16067(c: Cast) -> None:
    """"One poison, dazing, or stunning effect" is one of the three, so the
    poison is only looked for when neither condition was there to cure."""
    if c.may("spend a healing surge"):
        c.surge(on=c.target, bonus=c.roll("1d6"))
    if not c.cure(Condition.DAZED, Condition.STUNNED, on=c.target):
        c.end_effect(on=c.target, against="poison")


@power(
    "p16068",
    level=10,
    cls=X7_945,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PSIONIC, Keyword.ELEMENTAL, Keyword.STANCE],
)
def p16068(c: Cast) -> None:
    """The allies' half is geometry -- "while adjacent to you" -- so it is
    an aura carrying the modifier rather than a duration on each of them.
    `side="ally"` leaves the caster out, who has the bonus already."""
    c.stance(label=c.ref)
    c.shift_as(MINOR, 1, on=c.me, until=When.STANCE)
    _defences(c, 2, until=When.STANCE)
    ring = c.aura(1, on=c.me, until=When.STANCE, label=c.ref)
    for defence in DEFENCES:
        c.grants_in(ring, defence, 2, side="ally", kind="power")


# -- x7_974: the careful mage ------------------------------------------------


@power(
    "p16370",
    level=0,
    cls=X7_974,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def p16370(c: Cast) -> None:
    """Ranged and area **arcane** powers only, which is narrower than what this
    row used to lay.

    It laid the bare `c.no_provoke`, i.e. "you provoke nothing at all" -- a row
    **stronger than its card**, which is the one direction never to guess in.
    The verb takes a `when=` now.

    **The gate only has to test the keyword.** "Ranged and area" needs no test
    at all: `Power.provokes_on` opens this window for `ranged`, `area_burst` and
    `wall` and nothing else, so a window that exists is already one of those.
    Checking the shape again would be a second copy of that rule, free to drift.

    `ctx["why"]` is the window's own reason, `"<ref> is a ranged power"`, so the
    row that provoked is its first token.
    """
    def arcane_ranged(ctx: dict[str, Any]) -> bool:
        row = get(str(ctx.get("why", "")).split(" ", 1)[0])
        return row is not None and Keyword.ARCANE in row.keywords

    c.no_provoke(on=c.me, until=When.EONT, when=arcane_ranged)


@power(
    "p16371",
    level=2,
    cls=X7_974,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
)
def p16371(c: Cast) -> None:
    """Penalties carry no type, which is the rule, so `c.penalty` takes no
    `kind=`. The gate reads `target` off the attack context, which carries
    it."""
    friends = frozenset(c.allies())
    c.penalty(
        "attack",
        4,
        on=c.me,
        until=When.EONT,
        when=lambda ctx: ctx["target"] in friends,
    )


def _arcane_power(ref: str) -> bool:
    p = get(ref)
    return p is not None and Keyword.ARCANE in p.keywords


@power(
    "p16372",
    level=6,
    cls=X7_974,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(2),
    target=ONE_ALLY,
    keywords=[Keyword.ARCANE],
)
def p16372(c: Cast) -> None:
    """"**Your** arcane attack powers" is both halves of a gate on the damage
    context: `power` for the keyword and `source` for whose blow it is.
    `resolve` builds `resist_ctx` as `{**dmg_ctx, ...}`, and `dmg_ctx` has
    carried `source` since #302 -- so the ally is no longer spared a second
    caster's burst as well as this one's."""
    mine = c.me
    c.resist(
        1000,
        on=c.target,
        until=When.EONT,
        when=lambda ctx: ctx.get("source") == mine and _arcane_power(ctx["power"]),
    )


@power(
    "p16373",
    level=10,
    cls=X7_974,
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    trigger="you roll damage for an arcane attack power and dislike the result",
    on=Trigger(DamageRolled, by_me, "you roll damage"),
)
def p16373(c: Cast) -> None:
    """"As many of the damage dice as you like, and you must use the second
    result" -- `c.reroll_damage` is the other sentence, roll twice and keep
    the higher, and using it here would be a strictly better power.

    `c.reroll_ones(below=)` is not it either, for two reasons that are both
    about *when*: it is a standing hold read inside `_roll_damage_dice`, and
    this is a no-action daily answering a roll already made. What the row
    wanted was the faces on the event and a reactive door onto them, and
    `c.reroll_faces` is that door -- the dice now ride on `DamageRolled` as
    a plain attribute, the way a live `AttackResult` rides on `Hit`. #703.

    `pick=EVERY_DIE` is "as many as you like". It does not mean every die
    blindly: the floor is each die's own break-even, so a 6 on a d6 is left
    alone, because rerolling it would throw it away. `_rolled_pick` has the
    measurement that settled this.

    **The arcane gate is read off the blow, not off this row.** "Damage for
    an arcane attack power" is a property of whatever rolled, so the ref
    comes from the damage context -- the same `ctx["power"]` the file's own
    `p16372` already asks about two rows up. Gated here rather than in the
    `Trigger` because the predicate is handed the event and not the
    context."""
    ctx = getattr(c.trigger, "ctx", None) or {}
    if not _arcane_power(str(ctx.get("power", ""))):
        return
    c.reroll_faces(pick=EVERY_DIE)


# -- x7_986: the underdark hand ----------------------------------------------


@power(
    "p16433",
    level=0,
    cls=X7_986,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL],
    trigger="you make a Dungeoneering check and dislike the result",
    on=Trigger(SkillCheck, both(my_check("dungeoneering"), check_failed),
               "you make a Dungeoneering check and dislike the result"),
)
def p16433(c: Cast) -> None:
    """A story rolls this one, on a board of its own. #2116."""
    c.reroll_check()


@power(
    "p16434",
    level=2,
    cls=X7_986,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL],
)
def p16434(c: Cast) -> None:
    """Both halves, and the first one is what the second hung on.

    **The old note located the gap exactly**: "there is no modifier key a
    row can write to say 'you have partial cover', the way `c.conceal`
    writes one for concealment". `c.cover` is that key -- the self-side
    sibling of `c.cover_in`, as `c.conceal` is of `c.conceal_in` -- and
    `query._carried_cover` takes the larger of it and the traced cover
    rather than adding, so standing behind a pillar as well gains nothing.

    **The gate is a closure on the holder's own square**, which is what
    makes this row writable where its two siblings are not. `f3527` and
    `f3701` narrow their cover to *ranged* and *area* attacks -- a fact
    about the attack -- and `_carried_cover` reads
    `mods.total("cover", {})` with an empty context, so that narrowing
    cannot be expressed and they stay marked. This card says only "while
    you are adjacent to a square of blocking terrain", which the gate reads
    off the grid without any context at all.

    The second clause reads the cover back through `query.cover_between`
    rather than assuming it, because the pillar the holder is standing
    beside may be giving traced cover too and the card asks only whether
    there *is* partial cover."""
    from combat_engine.engine.query import Cover, cover_between

    me = c.me

    def beside_blocking(_ctx: dict[str, Any]) -> bool:
        """Is the holder standing next to a blocking square right now?

        Read live rather than at arming, because the card says "while you
        are adjacent" and the holder may step away and back inside the
        turn this lasts.
        """
        here = c.world.get(me, Position)
        if here is None:
            return False
        return c.world.grid.by_a_wall(here.squares)

    c.cover(on=me, until=When.EONT, when=beside_blocking)

    def swung_and_missed(ev: Miss) -> None:
        if ev.target != me or not by_melee(c.world, ev.attacker, ev):
            return
        if cover_between(c.world, ev.attacker, me) is Cover.NONE:
            return
        c.grants_advantage(on=ev.attacker, to="me", until=When.EONT)

    c.watch(Miss, swung_and_missed, until=When.EONT, on=me, label=c.ref)


@power(
    "p16435",
    level=6,
    cls=X7_986,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL],
    trigger=(
        "you fail an Acrobatics, Athletics, Endurance, or Perception check "
        "while underground"
    ),
    on=Trigger(
        SkillCheck,
        both(my_check("acrobatics", "athletics", "endurance", "perception"),
             check_failed,
             # **The "while underground" half, whose marker was stale.**
             # `story.terrain_words` named a pipeline that is complete:
             # `story.run.ground` does `world.terrain |= set(scene.terrain)`
             # and `"underground"` is one of `cast.TERRAIN_WORDS`' eighteen
             # words, so the gate is live in play rather than always false.
             lambda world, me, ev: query.terrain(world, "underground")),
        "you fail one of those checks while underground",
    ),
    requires_text="while underground",
)
def p16435(c: Cast) -> None:
    """*"You make a Dungeoneering check and use its result instead."*

    `keep="new"`, because the card says *instead* and not *either* --
    `p11538` is the same verb at `keep="best"` and the pair is why `keep`
    had to stay a parameter rather than be decided here.

    **Not `c.substitute_check`.** That answers `CheckDeclared`, before the
    die; this triggers on *"you fail a check"*, which is after it.

    **Dropped: the underground narrowing, and not for the reason the old
    note gave.** `c.terrain("underground")` is spellable -- the word is in
    `TERRAIN_WORDS` -- so a gate here would not crash. It would return
    **False in every fight**, because nothing declares terrain on a board:
    `World.terrain` is empty by decision, terrain living in modules and
    only in modules (#539). So writing the gate would refuse this row
    always, which is strictly worse than playing it unnarrowed. Same
    reading as `p9342`. #1213.
    """
    c.reroll_check(keep="new", skill="dungeoneering")


@power(
    "p16436",
    level=10,
    cls=X7_986,
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL],
    trigger="you take damage from a trap, a hazard, or a fall",
    on=(
        Trigger(DamageRolled, targets_me, "you take damage"),
        Trigger(Fell, about_me, "you fall"),
    ),
)
def p16436(c: Cast) -> None:
    """The trap third was written; the fall third is written now.

    **`Fell` carries no damage number and does not need to.** `squares` is
    what the damage is worked out from and `soften` is how much a listener
    has taken off -- read back after the window closes, which is how an
    interrupt answering a fall changes what landing costs without stopping
    it. `c.cushion(n)` is that one line, and `on=` takes a sequence, so the
    second printed source is a second `Trigger` rather than a second row.

    **The hazard third needs no third branch, and the marker claiming it did
    was wrong about what print means by a hazard.** It said the damage
    "arrives from whoever made the zone and is indistinguishable from an
    attack's" -- reasoning about `c.zone(hindering=)`, which is a caster's
    region. A printed hazard is not that. It is a row of the same 631-row
    `trap` table, told apart only by the `kind` column: 397 traps against
    **221 hazards** (hazard 213, minion hazard 5, elite hazard 3).

    `printed_trap` filters that table on **level alone**, so `terrain.arm`
    already arms hazards -- seed 0 at level 10 draws `t:516`, which is one
    -- and an armed hazard carries the same `Trap` component as any trap.
    So `c.is_trap(ev.source)`, already the gate below, answers for both.

    That is the card rather than a convenience: it names a trap and a
    hazard as two sources of **one** reduction, not as two questions. Driven
    three ways with 25 points incoming at level 10, softening 10:

        a printed hazard (t:516)    25 -> 15
        a printed trap   (t:269)    25 -> 15
        a creature's attack         25 -> 25

    the third being the control that keeps the first two about the source.

    **`trap.kind` is still unread, and that is a separate gap from this
    row.** Nothing in the tree can tell a trap from a hazard; no printed
    line here asks it to. The column is there when one does.
    """
    ev = c.trigger
    softened = 5 + c.level // 2
    if isinstance(ev, Fell):
        c.cushion(softened)
        return
    if not c.is_trap(ev.source):
        return
    c.reduce(softened, ev)


# -- x7_994: the beast form --------------------------------------------------


@power(
    "p16535",
    level=0,
    cls=X7_994,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.POLYMORPH],
)
def p16535(c: Cast) -> None:
    """The form and the printed alternative -- end it as a minor action and
    shift 1 -- are written as one way out, so `revert=None` and the shift
    rides on `c.endable`.

    **`name=` is what makes the form askable**, and it was missing. The card
    says "you change from your humanoid form to a beast form", and three rows
    in this theme -- `p16537`, `p16538`, `p16539` -- print "while you are in
    beast form". They had nothing to read: the hold was labelled with this
    ref, so `c.suffering` could find it but `query.in_form` could not, and
    only the second knows the *word*. One argument, and `p16537` is written.

    Re-aimed. The marker said `c.form(class_form=)` -- "nothing grants a
    class form" -- and this row *is* the grantor. What it actually cannot
    write is the restriction: "you can't use weapon or implement attack
    powers that lack the beast form keyword, although you can sustain such
    powers." That is `c.forbid(keyword=)`, which `p16525` has carried all
    along for the identical sentence on the sibling theme.

    The secondary at-will attack is `p16535b`, declared below: it had no ref
    of its own until `parse_extra` ran for theme powers, and "Highest ability
    modifier + 3 vs. AC" is `Pick.HIGHEST` in its header rather than the
    `c.best_ability()` this row was waiting on."""
    shape = c.form(until=When.ENCOUNTER, revert=None, label=c.ref, name="beast")
    eyes = c.low_light(until=When.ENCOUNTER)
    # `x7_994f10` takes a shape that is not barred.
    barred = c.instead_of("beast", lambda: c.forbid(
        lacking=Keyword.BEAST_FORM, on=c.me, until=When.ENCOUNTER))

    def back() -> None:
        for held in (eyes, barred):
            if held is not None:
                c.end_effect(held, on=c.me, why="left the form")
        c.shift(1, who=c.me)

    c.endable(shape, MINOR, then=back)


@power(
    "p16535b",
    keywords=[Keyword.BEAST_FORM],
    level=0,
    cls=X7_994,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(Pick.HIGHEST, plus=3, vs=AC),
    instead_of_basic="*",
    requires=in_the_shape_of("p16535"),
    requires_text="needs the shape p16535 gives",
)
def p16535b(c: Cast) -> None:
    """The attack the form unlocks -- the second card inside p16535's entry.

    Declared for the same reason as `p16525b`: p16538's trigger tests
    `ev.power == "p16535b"`, and until this row existed nothing could ever
    cast it, so the trigger was unreachable rather than merely unused.

    "Highest ability modifier + 3 vs. AC" is the printed line, which is
    `Pick.HIGHEST` and was the `c.best_ability()` marker on the parent.
    """
    if not c.strike():
        return
    c.damage("1d10", c.mod(c.ability_for()))


@power(
    "p16537",
    level=2,
    cls=X7_994,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING, Keyword.BEAST_FORM],
    requires=began_turn_bloodied,
    requires_text="you must have started this turn bloodied",
)
def p16537(c: Cast) -> None:
    """Both benefits are printed "while you are in beast form", and both are
    gated on it now.

    **This row's marker named the wrong half.** It said the gap was "whether
    a *power* belongs to a class's form, which is a keyword on the power
    rather than a state on the creature" -- and this card asks for the
    state, not the keyword. The speed and the regeneration apply while the
    character is a beast, whatever power is being used. What was missing was
    `p16535` passing `name=` to `c.form`, so `c.in_form` had a word to match.

    Two gates rather than one, because the two clauses are not gated alike:
    the speed is "while you are in beast form", and the regeneration is
    "while you are bloodied **and** in beast form". `while_bloodied` already
    says the first half of the second, so the form goes in `unless` -- which
    is inverted, hence `not`.

    The `unless` closure reads the form at the moment regeneration would pay
    rather than at the moment this row ran, which is the point: the card lets
    you leave the form and come back inside the same encounter.

    "Level 11: Regeneration 4" and "Level 21: Regeneration 6" are the tier
    lines and out of scope.
    """
    c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: in_beast_form(c.world, c.me))
    c.regeneration(2, until=When.ENCOUNTER, on=c.me, while_bloodied=True,
                   unless=lambda: not in_beast_form(c.world, c.me))


@power(
    "p16538",
    keywords=[Keyword.BEAST_FORM],
    level=6,
    cls=X7_994,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=(
        "you hit an enemy with p16535's secondary power, and the enemy is "
        "adjacent to at least one of your allies"
    ),
    on=Trigger(Hit, lambda w, me, ev: (
        by_me(w, me, ev) and ev.power == "p16535b"
        and any(adjacent(w, friend, ev.target) for friend in allies(w, me))
    ), "you hit an enemy beside an ally with p16535's second attack", creature=True),
)
def p16538(c: Cast) -> None:
    """The secondary card has a ref now, so the trigger has something to test.

    `p16535b` is the second card printed inside p16535's own entry. It was
    parsed all along and never reached the database, because only the class
    pass asked for extras and this is a theme power -- so `ev.power` had
    nothing to be compared against and the row could not be written."""
    c.prone(on=c.trigger.target)


def _hit_while_bloodied(world: World, me: int, ev: object) -> bool:
    if getattr(ev, "target", None) != me:
        return False
    return _bloodied(world, me)


@power(
    "p16539",
    level=10,
    cls=X7_994,
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.STANCE, Keyword.BEAST_FORM],
    trigger="an attack bloodies you, or you are hit while bloodied",
    on=(
        Trigger(Bloodied, about_me, "an attack bloodies you"),
        Trigger(Hit, _hit_while_bloodied, "you are hit while bloodied"),
    ),
)
def p16539(c: Cast) -> None:
    """Both printed triggers are declared -- half of an "or" declared looks
    finished and is not. The stance runs "until you are no longer bloodied",
    which no duration says; `When.STANCE` is the nearest, and it holds until
    something else replaces it.

    **"Your beast form attack powers deal 1d6 extra damage" is written now.**
    It is a gate on the *keyword of the power being used*, not on the
    creature's shape, and the gate had nothing to test: `Keyword.BEAST_FORM`
    did not exist and no header declared it. Both halves arrived, so the
    clause is `_keyword` on the context's power -- the shape
    `general_l.py`'s psychic feats have used all along.

    `dice=` rather than a flat number, because "1d6 extra damage" is rolled
    afresh per attack, and `c.bonus`'s `dice` is rolled every time the
    modifier applies.

    **"Your allies provoke opportunity attacks from you" is written now,
    and the old note had the diagnosis exactly right** -- it does turn the
    side test around, and there are **two** of them: `movement.step`
    filters an already side-agnostic `watchers` set with `if other not in
    foes`, and the ranged-power provocation in `dsl` iterates
    `enemies(world, actor)`. One condition at each, both reading
    `query.provoked_by_allies`, because a stance covering a walk and not a
    ranged power is half a clause reporting finished.

    `c.provoked_by_allies()` rather than the `c.provoke(allies=)` the
    marker named: `c.provoke` opens one window for one attacker a row
    names, now, and this is a standing change to a test -- so it punishes
    openings nobody enumerated, including ones made after the stance was
    assumed.

    **"...and you must make every opportunity attack that you can" is
    written now, and this row had the argument right before the ruling
    came.** This note said it is *"a **rules** compulsion and not an AI
    preference ... the window must stop being declinable, and what a
    chooser would have preferred does not come into it"*. Camille, asked
    directly on `#1385`, 2026-11-19:

    > *"it's a rules change. declining is forbiden."*

    So the reasoning here was correct and `p16059`'s was not -- it prints
    the same sentence and had been re-pointed to a `policy.` symbol on the
    opposite reading, which is how one gap came to be spelled three ways
    across the tree.

    `c.must_take_openings` is the kernel verb: it reads the opportunity
    action's own slot, and still-unspent after every other listener has had
    its say **is** a decline. `until=When.STANCE` because the card joins
    this to the clause above with an "and", inside the same *"Until your
    p16535 ends"*."""
    c.stance(label=c.ref)
    c.bonus("attack", 2, kind="power", on=c.me, until=When.STANCE)
    c.bonus("damage", 0, dice="1d6", on=c.me, until=When.STANCE,
            when=lambda ctx: _beast_form_power(ctx))
    # "Until your p16535 ends" -- the stance's own clock, which is what
    # `When.STANCE` holds to.
    c.provoked_by_allies(on=c.me, until=When.STANCE)
    # *"...and you must make every opportunity attack that you can."* The
    # card joins this to the sentence above with an "and", inside the same
    # "Until your p16535 ends", so it rides the same clock.
    c.must_take_openings(on=c.me, until=When.STANCE)


# -- x7_1010: the trickster --------------------------------------------------


@power(
    "p16619",
    level=0,
    cls=X7_1010,
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[Keyword.CHARM],
    attack=Attack(Pick.HIGHEST, plus=2, vs=WILL),
)
def p16619(c: Cast) -> None:
    """"Highest ability modifier + 2 vs. Will" is `Pick.HIGHEST` with
    `plus=2`, resolved per caster.

    **The silence is `c.cannot_speak` now, which is the speaker's half of
    `query.can_hear`.** The old note said speech "is still not a condition
    the engine has, so the named hold stands in for it" -- true about a
    condition, and it looked one layer too high. Hearing already had a
    reader, and that reader asked only about the **listener**: it composes
    `Condition.DEAFENED` on the listener with `query.sealed` on both
    parties, so a creature struck silent was still heard by everybody.

    So the clause needed no new condition, only the missing side of a read
    that was already there. It has teeth because `can_hear` has callers:
    `skills/dungeoneering.py` filters its allies through `c.can_hear`, and
    `skills/perception.py` reads it directly -- so a silenced creature's own
    "allies who can hear you" rows now find nobody, which is *"or deliver
    any effect that relies on speech"*.

    A modifier on the hold rather than a second condition, and
    `Condition.DEAFENED` is the warning that argues for it: its `Rules`
    entry was entirely default, laid by seven rows and consulted by none,
    until `can_hear` became its first reader. The hold is still visible and
    still saves.

    **The hit-versus-effect question the old note asked to confirm is
    measured and still open, and the reading is unchanged.** The card prints
    `Attack:` and `Effect:` and **no `Hit:`** -- read literally, 4e's Effect
    line applies whether the attack hits or misses, which would make the
    attack roll decide nothing. 18 of the 2,353 cards with an Attack line
    have no Hit line, so the shape is rare but not an extraction artefact,
    and in every declared one of those the Effect is unconditional -- but
    each has its own reason for that (`p2880`, `p4016` and `p7641` are
    summons, whose Attack line belongs to the summoned creature; `p843`
    carries a Trigger). None of them is this shape, so they do not settle
    it.

    Left hung on the hit, which is the conservative reading: a save-ends
    silence landing off a minor action whatever the roll is the stronger of
    the two, and this is the half that can be corrected without taking
    anything away."""
    if c.strike():
        c.cannot_speak(on=c.target, until=When.SAVE_ENDS)


@power(
    "p16620",
    level=2,
    cls=X7_1010,
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="you are hit by a ranged attack",
    on=Trigger(
        AttackRolled, both(would_hit_me, by_ranged), "you are hit by a ranged attack"
    ),
)
def p16620(c: Cast) -> None:
    """"A random creature (including yourself)" -- the caster goes in the
    pool, so the row can and sometimes does do nothing at all."""
    pool = [c.me, *c.within(3, of=c.me)]
    if len(pool) < 2:
        return
    c.redirect(to=pool[c.roll(len(pool)) - 1])


@power(
    "p16621",
    level=6,
    cls=X7_1010,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you roll a d20 and dislike the result",
    on=(
        Trigger(AttackRolled, by_me, "you make an attack roll"),
        Trigger(SavingThrow, about_me, "you make a saving throw"),
        Trigger(SkillCheck, about_me, "you make a skill check"),
    ),
)
def p16621(c: Cast) -> None:
    """Add 1d10 to the roll, then subtract 1d4 from it.

    **One boost of the difference, not two calls.** Each `c.boost_roll`
    recomputes the outcome from the running total, so adding 1d10 and then
    subtracting 1d4 in two steps would announce a hit and take it back --
    `resolve` re-announces while the outcome keeps changing, so the
    intermediate number would reach every rider watching `Hit`. The card is
    one net adjustment and is written as one.

    "Any d20" is four kinds of roll and the engine has three. The ability
    check is `c.ability_check()`, with eleven other rows. #495.
    

    **The ability-check arm is covered now, not dropped.** `skills
    .ability_check` announces the same `SkillCheck` event under an
    `ability:<name>` key, and this row's trigger is unnamed -- so it
    hears an ability check without a second entry. Driven in
    `drivers.ability_checks`: `my_check()` matches it and
    `my_check("athletics")` does not.
    """
    c.boost_roll(c.roll("1d10") - c.roll("1d4"))


@power(
    "p16622",
    level=10,
    cls=X7_1010,
    usage=DAILY,
    action=FREE,
    reach=CloseBurst(20),
    target=NO_TARGET,
    trigger="you roll initiative and dislike the result",
    on=Trigger(InitiativeRolled, about_me, "you roll initiative"),
)
def p16622(c: Cast) -> None:
    """The reroll comes first and the two modifiers are applied to the new
    count, which is the printed order.

    The latch is load-bearing: `c.reroll_initiative` announces another
    `InitiativeRolled`, which is this row's own trigger, so without it the
    row answers itself once per creature it has just rerolled -- twenty-four
    firings on an eight-creature board."""
    if c.suffering(c.ref, include_self=True):
        return
    c.effect(c.ref, until=When.ENCOUNTER, on=c.me)
    mine = [c.me, *c.allies()]
    foes = c.enemies()
    for who in (*mine, *foes):
        c.reroll_initiative(on=who)
    for who in mine:
        c.initiative(4, on=who)
    for foe in foes:
        c.initiative(-4, on=foe)


# -- x7_1022: the bravo ------------------------------------------------------


@power(
    "p16695",
    level=0,
    cls=X7_1022,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    requires=_bloodied,
    requires_text="you must be bloodied",
)
def p16695(c: Cast) -> None:
    """`c.use_power` leaves the borrowed row's attack in `c.result`, so
    `c.landed` is the printed "if you hit" without re-rolling anything."""
    rows = c.borrowed_rows(c.me)
    if not rows:
        return
    ref = c.choose(rows)
    if ref is None:
        return
    c.use_power(ref, on=c.target)
    if c.landed:
        c.damage("2d6")
    else:
        c.damage("1d6", on=c.me)


@power(
    "p16696",
    level=2,
    cls=X7_1022,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.STANCE],
)
def p16696(c: Cast) -> None:
    """Advantage against any enemy standing next to one of your allies.

    **Asked per swing, not fixed when the stance is taken.** It used to lay the
    relation on whoever qualified at that moment, which is the printed line for
    one instant and wrong from the next -- allies and enemies both move, and a
    stance lasts until it ends. The relation has no gate to re-ask with;
    `c.gains_advantage` is asked every time advantage is computed.

    `c.allies()` is read inside the gate rather than closed over for the same
    reason: an ally can drop, and a corpse is nobody to stand beside."""
    c.stance(label=c.ref)
    c.gains_advantage(
        lambda ctx: any(c.adjacent_to(ctx["target"], ally) for ally in c.allies()),
        until=When.STANCE, on=c.me,
    )


@power(
    "p16697",
    level=6,
    cls=X7_1022,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=ONE_CREATURE,
)
def p16697(c: Cast) -> None:
    """The card prints no DC; the opposed number is the target's passive
    Insight, which is what `c.passive` is for rather than inventing one."""
    # `against=` names who is being deceived, which three feats read back
    # off the `SkillCheck` -- "the enemy you bluffed" had no referent
    # before. Opposed by that creature's passive Insight, as printed.
    if c.check("bluff", c.passive("insight", of=c.target), against=c.target):
        c.grants_advantage(on=c.target, to="me", until=When.EOT)
        c.no_provoke(from_=c.target, on=c.me, until=When.EONT)


@power(
    "p16698",
    level=10,
    cls=X7_1022,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you are bloodied by an attack",
    on=Trigger(Bloodied, about_me, "you are bloodied by an attack"),
)
def p16698(c: Cast) -> None:
    """This one names Charisma outright, so the temporary hit points are a
    number rather than a hole."""
    _defences(c, 1, until=When.ENCOUNTER)
    c.bonus("save", 1, kind="power", on=c.me, until=When.ENCOUNTER)
    amount = 3 + c.cha_mod

    def missed(ev: Miss) -> None:
        if ev.target == c.me:
            c.temp_hp(amount, on=c.me)

    def saved(ev: SavingThrow) -> None:
        if ev.actor == c.me and ev.saved:
            c.temp_hp(amount, on=c.me)

    c.watch(Miss, missed, until=When.ENCOUNTER, on=c.me)
    c.watch(SavingThrow, saved, until=When.ENCOUNTER, on=c.me)


# -- x7_1008: the stoic ------------------------------------------------------


@power(
    "p16613",
    level=2,
    cls=X7_1008,
    usage=ENCOUNTER,
    action=MINOR,
    reach=Melee(1),
    target=ONE_ALLY,
)
def p16613(c: Cast) -> None:
    """Picking the hold is `c.world.effects.of` plus `c.choose`: the list
    standing on the ally, narrowed to the ones a save can end --
    `c.end_effect(save_ends=True)` narrows the same way and then destroys
    what it finds, which is the wrong operation here. `c.transfer` moves
    it intact.

    Holds carrying a relation or a subscription are left out of the offer
    because `c.transfer` refuses one and answers None: whose mark it is
    now has no answer, and offering one would spend a minor action on
    nothing.

    The saving-throw bonus runs until the moved hold ends, which is the
    save the card names, so it is `c.aftereffect` on that hold rather than
    a duration of its own -- one save ends both."""
    ally = c.target
    if ally is None:
        return
    pool = [
        eff
        for eff in sorted(c.world.effects.of(ally), key=lambda e: e.id)
        if not eff.ended
        and eff.when is When.SAVE_ENDS
        and not eff.relations
        and not eff.subs
    ]
    moved = c.transfer(c.choose(pool, f"{c.ref}: which effect to take"), to=c.me)
    if moved is None:
        return
    held = c.bonus("save", 2, kind="power", on=c.me, until=When.ENCOUNTER)

    def lapse() -> None:
        if held is not None and not held.ended:
            c.end_effect(held, why=f"{c.ref}: saved against it")

    c.aftereffect(moved, lapse)


@power(
    "p16614",
    level=6,
    cls=X7_1008,
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy hits you with an attack",
    on=Trigger(AttackRolled, would_hit_me, "an enemy hits you with an attack"),
)
def p16614(c: Cast) -> None:
    """The gate reads `attacker`, which the attack context carries and the
    damage context does not -- a defence is read during the attack, so this
    is the right side of the line."""
    foe = c.trigger.attacker
    for defence in DEFENCES:
        c.bonus(
            defence,
            2,
            kind="power",
            on=c.me,
            until=When.EONT,
            when=lambda ctx: ctx["attacker"] == foe,
        )


@power(
    "p16615",
    level=10,
    cls=X7_1008,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.STANCE],
)
def p16615(c: Cast) -> None:
    """`PowerResolved` and not `PowerUsed`: the latter is announced above
    the body, so a row would already count as used by the time its own
    attack roll read this gate and the bonus would never apply once."""
    spent: set[str] = set()

    def note(ev: PowerResolved) -> None:
        if ev.actor == c.me:
            spent.add(ev.power)

    c.watch(PowerResolved, note, until=When.STANCE, on=c.me)
    c.bonus(
        "attack",
        2,
        kind="power",
        on=c.me,
        until=When.STANCE,
        when=lambda ctx: ctx["power"] not in spent,
    )
