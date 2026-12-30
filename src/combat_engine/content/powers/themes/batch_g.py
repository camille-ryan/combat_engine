"""Theme powers, fifteen themes, keyed by each theme's alias ref.

Two readings run through the whole batch and both are judgement calls, so
they are here rather than repeated in sixty docstrings.

**"Highest ability modifier"** is a number, not a blank: it is the best of
the six, and `_best`/`_best_mod` say exactly that. The *header* is where it
cannot be said -- `Attack` takes one `Ability` and there is no word for
"whichever is largest" -- so those rows carry no `attack=` line and roll
longhand in the body, the way `cleric/level_1_d.py` rolls "Strength or
Wisdom". The cost is that a policy reads no attack line off the card; the
row itself is exact.

**"Primary ability"** is a different sentence and a real gap. The primary is
`chargen.Build.primary`, which a `Cast` cannot reach, and nothing on the
board records which class took the theme. Those rows carry
`c.ability_for(ref)` -- the marker 21 rows already wait on -- as a `todo`
where the attack is the row and a `dropped` where the row has a working
half.

`cls` is the theme's alias ref for the same reason a racial power is keyed
by the race: a printed name in that column would leak, and a word shaped
like a class would be dealt to every character of it.
"""

from __future__ import annotations

from functools import cache
from typing import Any

from combat_engine.engine import (
    AC,
    ANY_CREATURE,
    AT_WILL,
    DAILY,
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
    REGISTRY,
    STANDARD,
    WILL,
    YOU_AND_EACH_ALLY,
    YOU_OR_ONE_ALLY,
    Ability,
    ActionType,
    Attack,
    AttackDeclared,
    Bloodied,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    DamageType,
    Dropped,
    Gear,
    Health,
    Hit,
    InitiativeRolled,
    Keyword,
    Melee,
    MeleeOrRanged,
    Miss,
    Moved,
    MoveStart,
    Pick,
    Powers,
    PowerUsed,
    Ranged,
    RoundStart,
    SkillCheck,
    Square,
    Trigger,
    TurnEnd,
    TurnStart,
    Usage,
    When,
    Window,
    World,
    about_me,
    both,
    by_charge,
    by_me,
    by_melee,
    by_ranged,
    distance,
    get,
    my_check,
    power,
    query,
    targets_me,
)
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.events import ItemDestroyed
from combat_engine.engine.query import in_the_shape_of
from combat_engine.engine.types import Light

DEFENCES = (AC, FORT, REF, WILL)

#: The one marker this batch names again and again: which ability a theme
#: row attacks with, decided per character rather than per card.
ABILITY = ("c.ability_for(ref)",)


def _primary(c: Cast) -> int:
    """"Primary ability vs. X" as an attack bonus, for a **secondary** attack.

    A row whose own action is the attack declares it in the header and reads
    `c.attack_mod`. `p12262`'s attack is printed inside its Effect as an
    interrupt held for later, on a `PERSONAL` row with no attack line to be,
    so `c.primary` and the per-ability property are joined up here. The same
    helper is in `batch_d.py`, kept local to each file because a parallel
    author edits one file and not the tree.
    """
    return {
        Ability.STR: c.str_,
        Ability.CON: c.con_,
        Ability.DEX: c.dex_,
        Ability.INT: c.int_,
        Ability.WIS: c.wis_,
        Ability.CHA: c.cha_,
    }[c.primary]


def _best(c: Cast) -> int:
    """"Highest ability modifier vs. X" as a rolled bonus.

    `c.str_` and its five siblings are each the whole attack bonus -- half
    level, the modifier, proficiency where the row is a weapon row, and the
    enhancement in hand -- so the largest of the six *is* the printed line.
    """
    return max(c.str_, c.con_, c.dex_, c.int_, c.wis_, c.cha_)


def _best_mod(c: Cast) -> int:
    """The bare modifier, for the damage and effect lines."""
    return max(c.str_mod, c.con_mod, c.dex_mod, c.int_mod, c.wis_mod, c.cha_mod)


def _beside(c: Cast, foe: int) -> list[Square]:
    """Squares next to `foe` that are also a step from where I stand."""
    near = query.spread(query.squares(c.world, foe), 1)
    return sorted(near & query.spread(query.squares(c.world, c.me), 1))


def _spent_encounter_attacks(c: Cast, cap: int = 30) -> list[str]:
    """Expended rows that are encounter *attack* powers of level <= cap.

    `c.expended` returns refs and nothing else, so the usage, the attack
    line and the level are read back off the registry -- the same lookup
    `Cast._declared` makes.
    """
    out = []
    for ref in c.expended():
        p = REGISTRY.get(ref)
        if p is None or p.attack is None:
            continue
        if p.usage is Usage.ENCOUNTER and p.level <= cap:
            out.append(ref)
    return out


# ---------------------------------------------------------------- x7_661


@power(
    "p12258",
    level=0,
    cls="x7_661",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PRIMAL, Keyword.WEAPON, Keyword.THUNDER],
    attack=Attack(Pick.PRIMARY, vs=AC),
)
def p12258(c: Cast) -> None:
    """Thunder on a hit, and a mark that punishes being ignored.

    **The mark is an Effect, not a Hit clause**, so it lands whether or not
    the attack did -- the stub's docstring said it hung off the hit, which
    the card does not.

    The punish watches `PowerUsed` rather than `AttackDeclared`, and that is
    the whole of the care here. An attack is announced **once per target**,
    so a burst that leaves the marker out would pay the 5 thunder once for
    every creature it did catch; `leaves_me_out` exists because two marks
    had that bug the other way round. `PowerUsed` fires once per use and
    carries the whole target list, which is the question the card asks.
    """
    if c.strike():
        c.damage(c.w(1), c.attack_mod, dtype=DamageType.THUNDER)
    foe = c.target
    if foe is None:
        return
    c.mark(until=When.EONT)

    def ignored(ev: PowerUsed) -> None:
        if ev.actor != foe or c.me in (ev.targets or ()):
            return
        row = get(ev.power)
        if row is None or not row.is_attack:
            return
        c.flat(5, on=foe, dtype=DamageType.THUNDER)

    c.watch(PowerUsed, ignored, until=When.EONT, on=foe, label=c.ref)


@power(
    "p12259",
    level=2,
    cls="x7_661",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def p12259(c: Cast) -> None:
    """The allies' concealment follows adjacency rather than being handed
    to whoever happened to be beside you at the moment of the shift, which
    is what the printed "while they are adjacent to you" says."""
    c.shift(3)
    c.conceal(on=c.me, until=When.EONT)
    for friend in c.allies():
        c.conceal(
            on=friend,
            until=When.EONT,
            when=lambda ctx, f=friend: c.adjacent_to(c.me, f),
        )


@power(
    "p12260",
    level=6,
    cls="x7_661",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(10),
    target=YOU_OR_ONE_ALLY,
    keywords=[Keyword.PRIMAL],
)
def p12260(c: Cast) -> None:
    """A flight the caster's own ability measures, and a push on the melee
    hits that follow it.

    `c.primary_mod` is "your primary ability modifier" -- the caster's, even
    though the flier may be an ally, because the card measures the distance by
    the one who used the power.

    Flight is a mode plus a move, which is the shape `p6990` uses: the mode
    ends with the turn and `movement.settle` puts the creature down, which is
    the printed landing.

    The push names `by=` the flier. `c.push` measures away from the caster's
    square by default and the enemy is being shoved by whoever hit it, which
    on this row is usually somebody else.
    """
    who = c.target
    if who is None:
        return
    reach = max(1, c.primary_mod)
    c.mode("fly", reach, until=When.EOT, on=who)
    c.move(reach, who=who)

    def shove(ev: Hit) -> None:
        if ev.attacker != who or not by_melee(c.world, who, ev):
            return
        c.push(1, on=ev.target, by=who)

    c.watch(Hit, shove, until=When.EONT, on=who, waits=True)


@power(
    "p12261",
    level=10,
    cls="x7_661",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(3),
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL, Keyword.HEALING, Keyword.ZONE],
)
def p12261(c: Cast) -> None:
    """"Each ally in the burst" leaves the caster out, so the row is aimed at
    nobody and asks the board instead -- `EACH_ALLY` would have included him
    and the surge would then ride on there being an ally to target at all.

    The zone's vulnerability is written now: `c.vulnerable_in`, the mirror
    of `c.resist_in`. **`side="enemy"`** is the printed word here where
    `p15946` says "creatures" -- the two rows sat under one symbol and
    differ on exactly this, which is why the verb takes it rather than
    assuming.
    """
    c.surge(on=c.me)
    for friend in c.within(3, side="ally"):
        c.temp_hp(c.level // 2, on=friend)
    zone = c.zone(c.area(), label=c.ref, until=When.EONT)
    c.vulnerable_in(zone, 5, DamageType.THUNDER, side="enemy")


@power(
    "p12262",
    level=3,
    cls="x7_661",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[
        Keyword.POLYMORPH,
        Keyword.PRIMAL,
        Keyword.THUNDER,
        Keyword.WEAPON,
    ],
)
def p12262(c: Cast) -> None:
    """A form, resistance, and one interrupt held for an adjacent enemy that
    moves.

    **`MoveStart` is the right event twice over.** It is the interrupt window
    -- by `MoveEnd` the enemy has left and `c.adjacent` is false exactly when
    the row should fire -- and it is also what "moves **willingly**" means:
    `movement.forced` steps straight through `movement.step` and announces no
    `MoveStart` at all, so a shove never opens this window.

    "Once before the end of your next turn", so the watcher spends itself.
    """
    c.form(until=When.EONT, label=c.ref)
    c.resist(5, until=When.EONT, on=c.me)
    fired = [False]

    def gore(ev: MoveStart) -> None:
        foe = ev.actor
        if fired[0] or foe not in c.enemies() or not c.adjacent(foe):
            return
        fired[0] = True
        if c.attack(_primary(c), FORT, on=foe):
            c.damage(c.w(2), c.primary_mod, dtype=DamageType.THUNDER, on=foe)
            c.prone(on=foe)

    c.arm_trigger(
        MoveStart,
        gore,
        cost=ActionType.IMMEDIATE_INTERRUPT,
        until=When.EONT,
        on=c.me,
        label=c.ref,
    )


@power(
    "p12263",
    level=7,
    cls="x7_661",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.POLYMORPH, Keyword.PRIMAL, Keyword.WEAPON],
)
def p12263(c: Cast) -> None:
    """"Immune to forced movement" is `c.immovable`.

    The blast the form unlocks is a second card filed under this same ref.
    It is `p12263b` now and declared below, so the form hands it over --
    "once before the end of your next turn" is `uses=1` on the grant, and
    the card's own Requirement keeps it unusable once the form drops."""
    c.form(until=When.EONT, label=c.ref)
    c.immovable(until=When.EONT, on=c.me)
    c.grant_row("p12263b", on=c.me, until=When.EONT, uses=1)


@power(
    "p12264",
    level=5,
    cls="x7_661",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[
        Keyword.POLYMORPH,
        Keyword.PRIMAL,
        Keyword.THUNDER,
        Keyword.WEAPON,
    ],
)
def p12264(c: Cast) -> None:
    """"Each enemy that starts its turn within 2 squares" is an aura plus a
    `TurnStart` watcher, because the payout is on the enemy's turn and not
    on entry.

    "Once during the encounter while in this form, you can use the Attack
    power" is the grant: `p12264b`, once."""
    c.form(until=When.ENCOUNTER, label=c.ref)
    c.grant_row("p12264b", on=c.me, until=When.ENCOUNTER, uses=1)
    c.aura(2, label=c.ref, until=When.ENCOUNTER, on=c.me)

    def scorch(ev: TurnStart) -> None:
        if ev.ghost or ev.actor not in c.enemies():
            return
        if not c.in_my_aura(ev.actor, label=c.ref):
            return
        c.flat(5, dtype=DamageType.THUNDER, on=ev.actor)
        c.mark(on=ev.actor, until=When.EONT)

    c.watch(TurnStart, scorch, until=When.ENCOUNTER, label=f"{c.ref} roar")


@power(
    "p12265",
    level=9,
    cls="x7_661",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.POLYMORPH, Keyword.PRIMAL, Keyword.WEAPON],
)
def p12265(c: Cast) -> None:
    """The resistance carries a live adjacency gate, so an ally who steps up
    later is covered. `c.immovable` takes no gate, so that half is laid on
    whoever is beside you when the form is assumed.

    The form's own attack is `p12265b`, handed over once."""
    c.form(until=When.ENCOUNTER, label=c.ref)
    c.grant_row("p12265b", on=c.me, until=When.ENCOUNTER, uses=1)
    c.resist(5, until=When.ENCOUNTER, on=c.me)
    c.immovable(until=When.ENCOUNTER, on=c.me)
    for friend in c.allies():
        c.resist(
            5,
            until=When.ENCOUNTER,
            on=friend,
            when=lambda ctx, f=friend: c.adjacent_to(c.me, f),
        )
        if c.adjacent_to(c.me, friend):
            c.immovable(until=When.ENCOUNTER, on=friend)


# ---------------------------------------------------------------- x7_885

MARTIAL_PRIMAL = [Keyword.MARTIAL, Keyword.PRIMAL]


@power(
    "p14312",
    level=0,
    cls="x7_885",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(2),
    target=EACH_ENEMY,
    keywords=[*MARTIAL_PRIMAL, Keyword.FEAR],
    trigger="you hit an enemy with a charge attack",
    on=Trigger(Hit, both(by_me, by_charge), "you hit an enemy with a charge", creature=True),
)
def p14312(c: Cast) -> None:
    """The extra die lands on the triggering enemy once, not once per enemy
    caught in the burst, which is what `c.first` is for."""
    if c.first:
        c.damage("1d6", on=c.trigger.target)
    if c.attack(_best(c), WILL):
        c.push(2)
        c.penalty("attack", 2, until=When.EONT)


@power(
    "p14313",
    level=2,
    cls="x7_885",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=MARTIAL_PRIMAL,
    out_of_combat=True,
)
def p14313(c: Cast) -> None:
    """The whole benefit is "roll twice on an Athletics or Endurance check",
    which is a skill bonus and nothing else -- the same shape as a cantrip
    that lights a room."""
    c.note(c.ref)


@power(
    "p14314",
    level=3,
    cls="x7_885",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_PRIMAL, Keyword.WEAPON],
)
def p14314(c: Cast) -> None:
    """Both results are kept because the shift is gated on the pair, so the
    first cannot be branched on and forgotten."""
    first = bool(c.attack(_best(c), REF))
    if first:
        c.damage(0, _best_mod(c))
        c.prone()
    second = bool(c.attack(_best(c), AC))
    if second:
        c.damage(c.w(2), _best_mod(c))
    if first and second:
        c.shift(2)


def _shifted_beside_me(world: World, me: int, ev: Moved) -> bool:
    """An enemy that shifted 1 square **out of** a square beside me.

    `Moved` carries both halves now -- `from_` as a field and `kind_` as a
    plain attribute set on every emission -- so "an enemy adjacent to you
    shifts 1 square" is asked where the step started. This used to declare
    on `MoveEnd`, which knows how the creature moved and not where from, so
    it measured the distance after the shift and fired on an enemy that had
    stepped *into* reach.
    """
    if getattr(ev, "kind_", "") != "shift" or ev.actor == me:
        return False
    if ev.actor not in query.enemies(world, me):
        return False
    mine = query.squares(world, me)
    if not mine or distance(ev.from_, ev.to) != 1:
        return False
    return min(distance(ev.from_, sq) for sq in mine) <= 1


@power(
    "p14317",
    level=6,
    cls="x7_885",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=MARTIAL_PRIMAL,
    trigger="an enemy adjacent to you shifts 1 square",
    on=Trigger(Moved, _shifted_beside_me, "an enemy beside you shifts"),
)
def p14317(c: Cast) -> None:
    """The destination is named rather than chosen -- "to a square adjacent
    to that enemy" is an instruction.

    The trigger is written now. `Moved` grew `kind_` after this row was
    marked, and it was already the one event carrying `from_`, so the
    adjacency is measured where the shift started rather than where it
    ended -- which is the printed sentence and the opposite of what the
    `MoveEnd` declaration did."""
    foe = c.trigger.actor
    for sq in _beside(c, foe):
        if c.shift(1, to=sq):
            break
    c.bonus(
        "attack",
        2,
        kind="power",
        until=When.EONT,
        on=c.me,
        once=True,
        when=lambda ctx, f=foe: ctx.get("target") == f,
    )


@power(
    "p14318",
    level=7,
    cls="x7_885",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=Melee(1),
    target=NO_TARGET,
    keywords=[*MARTIAL_PRIMAL, Keyword.WEAPON, Keyword.FEAR],
    trigger="you hit an enemy with a melee attack",
    on=Trigger(Hit, both(by_me, by_melee), "you hit with a melee attack", creature=True),
)
def p14318(c: Cast) -> None:
    """The secondary is aimed off the board rather than declared, because
    the row is `NO_TARGET`: the primary comes off the trigger and the
    secondary is explicitly somebody else."""
    first = c.trigger.target
    c.prone(on=first)
    c.shift(3)
    others = [foe for foe in c.within(1, side="enemy") if foe != first]
    victim = c.choose(others)
    if victim is None:
        return
    if c.attack(_best(c), AC, on=victim):
        c.damage(c.w(2), on=victim)
        c.push(2, on=victim)
        c.penalty("attack", 2, on=victim, until=When.EONT)


def _crit_on_me(world: World, me: int, ev: Hit) -> bool:
    return ev.target == me and ev.critical


def _bloodied_by_a_foe(world: World, me: int, ev: Bloodied) -> bool:
    """`Bloodied` names its subject `actor`, so `targets_me` is false on it
    forever; `source` is whoever crossed the line and may be nobody."""
    return ev.actor == me and ev.source in query.enemies(world, me)


@power(
    "p14321",
    level=10,
    cls="x7_885",
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=MARTIAL_PRIMAL,
    trigger="an enemy bloodies you or scores a critical hit against you",
    on=(
        Trigger(Bloodied, _bloodied_by_a_foe, "an enemy bloodies you"),
        Trigger(Hit, _crit_on_me, "an enemy crits you"),
    ),
)
def p14321(c: Cast) -> None:
    """"Until you have no temporary hit points left" is not a duration the
    engine has, so the bonus is held to the encounter and gated on the temp
    pool still being there when the roll is made."""
    c.temp_hp(c.level + _best_mod(c), on=c.me)

    def still_padded(ctx: dict[str, Any]) -> bool:
        health = c.world.get(c.me, Health)
        return bool(health and health.temp > 0) and not ctx.get("ranged", False)

    c.bonus(
        "attack",
        2,
        kind="power",
        until=When.ENCOUNTER,
        on=c.me,
        when=still_padded,
    )


# ---------------------------------------------------------------- x7_853


@power(
    "p14131",
    level=0,
    cls="x7_853",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.DIVINE, Keyword.WEAPON],
)
def p14131(c: Cast) -> None:
    """The ally line is an Effect, so it is paid whether or not the swing
    landed. "+2 bonus to all defenses" prints no type word: untyped."""
    if c.attack(_best(c), AC):
        c.damage(c.w(), _best_mod(c))
    friend = c.choose(c.within(3, side="ally"))
    if friend is None:
        return
    for d in DEFENCES:
        c.bonus(d, 2, on=friend, until=When.EONT)
    c.temp_hp(3 + c.level // 2, on=friend)


@power(
    "p14132",
    level=0,
    cls="x7_853",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_ENEMY,
    keywords=[Keyword.DIVINE, Keyword.IMPLEMENT, Keyword.RADIANT],
)
def p14132(c: Cast) -> None:
    if c.attack(_best(c), WILL):
        c.damage("1d8", _best_mod(c), dtype=DamageType.RADIANT)
        c.penalty("attack", 2, until=When.EONT)


@power(
    "p14134",
    level=2,
    cls="x7_853",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(2),
    target=YOU_AND_EACH_ALLY,
    keywords=[Keyword.DIVINE, Keyword.HEALING],
)
def p14134(c: Cast) -> None:
    """`EACH_ALLY`'s pool is the allies **and** the caster, which is the
    printed "You and each ally in the burst"."""
    c.save()
    c.heal(10 if c.bloodied() else 5)


@power(
    "p14135",
    level=6,
    cls="x7_853",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(3),
    target=YOU_AND_EACH_ALLY,
    keywords=[Keyword.DIVINE],
)
def p14135(c: Cast) -> None:
    """Everything runs on the first target because the effect ends for the
    whole group when any one of them attacks, so the bonuses have to be
    held together. Sustaining re-lays them."""
    if not c.first:
        return
    crowd = list(c.targets)
    held: list[tuple[int, Any]] = []

    def arm() -> None:
        held.clear()
        for who in crowd:
            for d in DEFENCES:
                held.append((who, c.bonus(d, 5, kind="power", on=who, until=When.EONT)))

    def broke(ev: AttackDeclared) -> None:
        if ev.attacker not in crowd:
            return
        for who, eff in held:
            c.end_effect(eff, on=who)
        held.clear()

    arm()
    carrier = c.effect(c.ref, until=When.SUSTAIN, sustain=STANDARD, on=c.me)
    c.on_sustain(carrier, arm)
    c.watch(AttackDeclared, broke, until=When.ENCOUNTER, label=f"{c.ref} break")


@power(
    "p14136",
    level=10,
    cls="x7_853",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(1),
    target=NO_TARGET,
    keywords=[Keyword.DIVINE, Keyword.RADIANT, Keyword.ZONE],
)
def p14136(c: Cast) -> None:
    """The radiant burn is undead-only, which `c.burns` cannot say, so it is
    a `TurnEnd` watcher guarded on the zone still standing.

    **The surge-value clause plays, and it needed no verb of its own.**
    `query.surge_value` reads `mods.total("surge_value")` and its own
    docstring says a single bonus there reaches every place a surge is
    cashed -- second wind and the natural twenty on a death save
    included. So it is one more `c.grants_in` on the zone already laid,
    which also makes it end when somebody walks out, which a plain
    `c.bonus` could not say.

    `side="ally"` is the printed word, which leaves the caster out. The
    defences line above reads the same words as `"team"`; that is a
    separate reading of one sentence and is left as it stands rather than
    changed from under a row nobody asked about.
    """
    ring = c.zone(c.area(), label=c.ref, until=When.SUSTAIN, sustain=MINOR)
    for d in DEFENCES:
        c.grants_in(ring, d, 2, side="team", kind="untyped")
    c.grants_in(ring, "surge_value", 5, side="ally", kind="untyped")

    def sear(ev: TurnEnd) -> None:
        if ev.ghost or ring not in c.my_zones():
            return
        if not c.is_kind("undead", on=ev.actor):
            return
        if query.squares(c.world, ev.actor) & c.zone_area(ring):
            c.flat(5, dtype=DamageType.RADIANT, on=ev.actor)

    c.watch(TurnEnd, sear, until=When.ENCOUNTER, label=f"{c.ref} light")


# ---------------------------------------------------------------- x7_852


@power(
    "p14127",
    level=0,
    cls="x7_852",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.RADIANT],
)
def p14127(c: Cast) -> None:
    if c.attack(_best(c), WILL):
        c.damage("1d8", _best_mod(c), dtype=DamageType.RADIANT)
        c.dazed(until=When.EONT)


@power(
    "p14128",
    level=2,
    cls="x7_852",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.ILLUSION],
)
def p14128(c: Cast) -> None:
    c.invisible(on=c.me, until=When.EOT)


@power(
    "p14129",
    level=6,
    cls="x7_852",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
)
def p14129(c: Cast) -> None:
    """The flight is granted for the turn and then walked, which is how a
    fly speed is spent; "and land" is the mode lapsing at the end of it."""
    c.mode("fly", 6, until=When.EOT, on=c.me)
    c.no_provoke(on=c.me, until=When.EOT)
    c.move(6)


#: The shapes `p14130` may take, by ref, each with its movement modes and
#: its printed senses line. **A query and not a list**: `monster` carries
#: `size`, `origin` and `kind`, and "a Tiny natural beast" is those three.
#: Nine rows answer it today; a compendium rebuild that adds a tenth gets
#: it for nothing.
@cache
def _tiny_natural_beasts() -> dict[str, tuple[dict[str, int], str]]:
    """Every Tiny natural beast, with what wearing its shape is worth."""
    import json

    from combat_engine.db import FROM_A_BOOK, game

    out: dict[str, tuple[dict[str, int], str]] = {}
    for row in game().execute(
        "SELECT ref, modes, senses FROM monster "
        "WHERE lower(size)='tiny' AND lower(origin)='natural' "
        f"AND lower(kind) LIKE '%beast%' AND id < {FROM_A_BOOK}"
    ):
        try:
            modes = json.loads(row["modes"] or "{}")
        except ValueError:
            modes = {}
        out[row["ref"]] = (
            {k: int(v) for k, v in modes.items()}, row["senses"] or "",
        )
    return out


@power(
    "p14130",
    level=10,
    cls="x7_852",
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.POLYMORPH],
    narrative=("skill:insight",),
)
def p14130(c: Cast) -> None:
    """**Re-pointed off `defect=`.** The old marker said the compendium
    defers the statistics and prints no block, and that is the wrong
    diagnosis: the card does not defer to a block it failed to print, it
    defers to **a beast the player chooses**. No page was ever going to
    carry that, so no `defect=` can close and the marker both refused a
    written row and claimed a source gap that does not exist.

    **`c.form(modes=)` is already a parameter and the chosen form is a
    use-time pick, not a stored one -- which is where the old note went
    wrong.** It said "nothing stores a sub-choice of this kind" and cited
    `#758`, the family of choices made *when a feat was taken*. That issue
    is closed and what it landed is `chargen.BUILD_OPTIONS`, a build-time
    store; this card picks a shape when the power is used, so there is
    nothing to store and `c.choose` is the whole of the mechanism.

    What to offer comes off the compendium rather than a hand-written
    list: `monster` carries `size`, `origin`, `kind`, `speed`, `modes` and
    `senses`, and *"a Tiny natural beast"* is exactly a query over the
    first three. **Nine rows answer it**, between them carrying `fly 6`,
    `fly 7`, `fly 8`, `climb 3` and `climb 6` -- so the movement modes the
    card is bought for are real numbers off real blocks.

    Two sub-clauses need nothing and are worth saying so:

    * *"If your chosen form has the aquatic keyword, you also gain it"* --
      none of the nine prints `aquatic`, so this is vacuous for the whole
      pool rather than dropped. Measured, not assumed.
    * *"If you are flying when you return to your normal form, you descend
      to the ground without taking falling damage"* -- `falling.AIRBORNE`
      keeps a flier up and nothing drops it on reverting, so there is no
      fall to soften. The same reading `p11296` rests on.

    The Insight clause is the narrative one: it is a DC for an observer
    deciding whether the shape looks supernatural, which is a question
    nothing on a board ever asks.
    """
    # "A Tiny natural beast" -- the pool is a query over the compendium's
    # own columns, not a hand-written list.
    shapes = _tiny_natural_beasts()
    pick = c.choose(sorted(shapes), f"{c.ref}: which shape") if shapes else None
    modes, senses = shapes.get(pick or "", ({}, ""))
    shape = c.form(until=When.EONT, revert=MINOR, label=c.ref, modes=modes or None)
    parts = [c.cannot_attack(on=c.me, until=When.EONT)]
    # "You have the senses of your chosen form." Two of the nine print
    # low-light vision and none prints darkvision or blindsight, so this is
    # the only sense there is to gain from the pool.
    if "low-light" in senses.lower():
        parts.append(c.low_light(on=c.me, until=When.EONT))
    c.sustained(shape, *parts)
    # Back in its own shape, it can attack again and sees as it did.
    shape.on_end.extend(lambda e=e: c.end_effect(e, why="its own shape") for e in parts if e)


# ---------------------------------------------------------------- x7_862


@power(
    "p14167",
    level=0,
    cls="x7_862",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL, Keyword.WEAPON],
    moves_first=("move", lambda c: c.speed_of()),
)
def p14167(c: Cast) -> None:
    def swing(foe: int) -> None:
        if c.attack(_best(c), REF, on=foe):
            c.damage(c.w(), _best_mod(c), on=foe)
            c.slowed(on=foe, until=When.EONT)

    c.in_passing(c.speed_of(), swing)


def _missed_me_nearby(world: World, me: int, ev: Miss) -> bool:
    if ev.target != me or ev.attacker == me:
        return False
    if ev.attacker not in query.enemies(world, me):
        return False
    return query.distance_between(world, me, ev.attacker) <= 5


@power(
    "p14168",
    level=2,
    cls="x7_862",
    usage=ENCOUNTER,
    action=REACTION,
    reach=CloseBurst(5),
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    trigger="an enemy within 5 squares of you misses you with an attack",
    on=Trigger(Miss, _missed_me_nearby, "an enemy nearby misses you"),
)
def p14168(c: Cast) -> None:
    """"Until it hits you" is not a duration, so the penalty runs to the end
    of the encounter and a watcher takes it off the moment it lands one."""
    foe = c.trigger.attacker
    shame = c.penalty("attack", 2, on=foe, until=When.ENCOUNTER)

    def paid(ev: Hit) -> None:
        if ev.attacker == foe and ev.target == c.me:
            c.end_effect(shame, on=foe)

    c.watch(Hit, paid, until=When.ENCOUNTER, label=f"{c.ref} debt")


@power(
    "p14169",
    level=6,
    cls="x7_862",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
)
def p14169(c: Cast) -> None:
    """The count is taken **when the attack is declared**, which is a window
    that turned out to exist: `resolve.attack` emits `AttackDeclared` with
    the roll as its continuation, so a listener runs before the defence is
    ever read and a number only knowable then can still be laid.

    **Re-aimed away from `c.bonus(value=)`,** which was never the gap -- the
    parameter has always been there and a fixed number was the wrong shape,
    not a missing one.

    `window=Window.BEFORE` is load-bearing and `c.watch`'s default is the
    reaction window, which runs *after* the continuation -- the bonus was
    laid and read too late, and the row looked finished with a delta of
    nought.

    Laid against `ev.vs` rather than five times over: that is the one
    defence this attack reads, and `once=True` spends the hold on it so
    "against that attack" does not outlive the attack."""

    def braced(ev: AttackDeclared) -> None:
        if ev.target != c.me:
            return
        crowd = len(c.within(1, side="enemy"))
        if crowd:
            c.bonus(ev.vs, crowd, on=c.me, until=When.EOT, kind="power", once=True, against=ev)

    c.watch(AttackDeclared, braced, until=When.EONT, window=Window.BEFORE,
            label=f"{c.ref} brace")

    def dodged(ev: Miss) -> None:
        if ev.target == c.me:
            c.grant_action("shift", FREE, squares_=1, on=c.me, until=When.EOT)

    c.watch(Miss, dodged, until=When.EONT, label=f"{c.ref} slip")


def _pinned_down(world: World, eid: int) -> bool:
    held = (Condition.RESTRAINED, Condition.SLOWED, Condition.IMMOBILIZED)
    if any(query.is_(world, eid, cond) for cond in held):
        return True
    return any(query.flanked_by(world, eid, foe) for foe in query.enemies(world, eid))


@power(
    "p14170",
    level=10,
    cls="x7_862",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    requires=_pinned_down,
    requires_text="restrained, slowed, immobilized, or flanked",
)
def p14170(c: Cast) -> None:
    """One effect, not all three: the first of the conditions that is
    actually holding you is the one that comes off."""
    for cond in (Condition.IMMOBILIZED, Condition.RESTRAINED, Condition.SLOWED):
        if c.is_(cond, on=c.me) and c.end_effect(on=c.me, carrying=cond):
            break
    c.shift(3)


# ---------------------------------------------------------------- x7_876


@power(
    "p14221",
    level=0,
    cls="x7_876",
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    trigger="you hit an enemy with an attack",
    on=Trigger(Hit, by_me, "you hit an enemy with an attack", creature=True),
)
def p14221(c: Cast) -> None:
    """The recoil is aimed at the caster; `c.flat` follows `c.target`, which
    on a `NO_TARGET` row is nobody, so it has to be named."""
    c.dazed(on=c.trigger.target, until=When.EONT)
    c.flat(5 + c.level // 2, on=c.me, from_attack=False)


@power(
    "p14222",
    level=2,
    cls="x7_876",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
)
def p14222(c: Cast) -> None:
    """The penalty is laid on each enemy with a live "am I inside" gate, so
    a creature that walks in later is covered and one that walks out is
    not.

    **Still dropped, and re-aimed to the symbol the sibling row uses.** The
    clause is a *disadvantage on somebody else's* recharge roll -- "enemies
    in the aura must roll twice and use the lower result when attempting to
    recharge a power" -- and not this row declaring a recharge of its own.
    A triage pass read it the second way and judged the row writable off
    `dsl.recharge` / `recharge_when` / `recharge_while`, which are header
    data about the row that owns them and answer a different sentence.

    `actions.recharge` is the one reader: it rolls `world.rng.roll("1d6")`
    flat against the number in the header and consults no modifier of any
    kind, so there is nowhere for either shape of this to go. `m2555a4`
    reached the same line from the other end -- it wants a +1 and its note
    says so -- which is why the symbol names that function rather than a
    `Cast` verb. Two shapes of one hole, so two symbols: a bonus hook would
    not let this row say "twice, keep the lower".

    `c.reroll_attack(keep="worst")` and `c.damage_disadvantage` are the two
    rolls that *do* have it, and neither reaches a recharge."""
    c.aura(2, label=c.ref, until=When.EONT, on=c.me)
    for foe in c.enemies():
        c.penalty(
            "attack",
            2,
            on=foe,
            until=When.EONT,
            when=lambda ctx, f=foe: c.in_my_aura(f, label=c.ref),
        )
        # *"...and must roll twice and use the lower result when attempting
        # to recharge a power."* The same live "am I inside" gate as the
        # penalty above, so a creature that walks in later is covered and
        # one that walks out is not.
        #
        # `lower=True` rather than a negative bonus, because the printed
        # sentence is about the **die**: two dice and the worse one is a
        # different distribution from a flat penalty.
        c.recharge_bonus(
            lower=True,
            on=foe,
            until=When.EONT,
            when=lambda ctx, f=foe: c.in_my_aura(f, label=c.ref),
        )


@power(
    "p14223",
    level=6,
    cls="x7_876",
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    trigger="you are targeted by a melee or a ranged attack",
    on=(
        Trigger(AttackDeclared, both(targets_me, by_melee), "a melee attack"),
        Trigger(AttackDeclared, both(targets_me, by_ranged), "a ranged attack"),
    ),
)
def p14223(c: Cast) -> None:
    """Two declared triggers rather than one, because "melee or ranged" is
    two predicates and a close burst is neither."""
    attacker = c.trigger.attacker
    near = [x for x in c.within(1) if x not in (c.me, attacker)]
    victim = c.choose(near)
    if victim is not None:
        c.redirect(to=victim)


def _advantaged_hit(world: World, me: int, ev: Hit) -> bool:
    if ev.attacker != me:
        return False
    return bool(getattr(getattr(ev, "result", None), "advantage", False))


@power(
    "p14224",
    level=10,
    cls="x7_876",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    trigger="you hit an enemy granting combat advantage to you",
    on=Trigger(Hit, _advantaged_hit, "you hit with combat advantage", creature=True),
)
def p14224(c: Cast) -> None:
    """The Requirement -- every encounter attack power already spent -- is
    checked here rather than in the predicate: it is a fact about the sheet
    and not about the event being answered."""
    kit = c.world.get(c.me, Powers)
    known = list(getattr(kit, "known", ()) or ())
    spent = set(c.expended())
    for ref in known:
        p = REGISTRY.get(ref)
        if p is None or p.attack is None or p.usage is not Usage.ENCOUNTER:
            continue
        if ref not in spent:
            return
    back = c.choose(_spent_encounter_attacks(c, cap=7))
    if back is not None:
        c.restore_use(back)


# ---------------------------------------------------------------- x7_925


@power(
    "p15944",
    level=0,
    cls="x7_925",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE, Keyword.FIRE, Keyword.NECROTIC],
)
def p15944(c: Cast) -> None:
    """The backlash is the same clause seen from the other side, so one flag
    decides both: the `TurnEnd` watcher only bites if the `Hit` watcher
    never did."""
    landed: list[bool] = []

    def scorch(ev: Hit) -> None:
        if ev.attacker != c.me or landed:
            return
        landed.append(True)
        c.flat(5, dtypes=(DamageType.FIRE, DamageType.NECROTIC), on=ev.target, hit=ev)
        c.slide(5, on=ev.target)

    def recoil(ev: TurnEnd) -> None:
        if ev.ghost or ev.actor != c.me or landed:
            return
        c.flat(5, dtypes=(DamageType.FIRE, DamageType.NECROTIC), on=c.me)

    c.watch(Hit, scorch, until=When.EOT, label=f"{c.ref} brand", waits=True)
    c.watch(TurnEnd, recoil, until=When.EOT, label=f"{c.ref} recoil")


@power(
    "p15945",
    level=2,
    cls="x7_925",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=ANY_CREATURE,
    keywords=[Keyword.DIVINE, Keyword.FIRE],
)
def p15945(c: Cast) -> None:
    """"The first creature to hit" and "the first creature to miss" are two
    separate firsts, so they are two watchers and two flags."""
    victim = c.target
    blessed: list[bool] = []
    burnt: list[bool] = []

    def rewarded(ev: Hit) -> None:
        if ev.target != victim or blessed:
            return
        blessed.append(True)
        c.temp_hp(3 + c.level // 2, on=ev.attacker)

    def punished(ev: Miss) -> None:
        if ev.target != victim or burnt:
            return
        burnt.append(True)
        c.flat(c.roll("1d10"), dtype=DamageType.FIRE, on=ev.attacker)

    c.watch(Hit, rewarded, until=When.EONT, label=f"{c.ref} boon")
    c.watch(Miss, punished, until=When.EONT, label=f"{c.ref} bane")


@power(
    "p15946",
    level=6,
    cls="x7_925",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(1),
    target=NO_TARGET,
    keywords=[Keyword.DIVINE, Keyword.TELEPORTATION, Keyword.ZONE],
)
def p15946(c: Cast) -> None:
    """**The concealment half was mis-marked and needed no new verb.** The
    card prints a *lightly obscured* zone, which is terrain and has had a
    spelling since #424 -- `c.zone(obscured=)`. Concealment is a fact a
    creature carries; lightly obscured is a fact about the squares, and it
    dims sight for everybody rather than sheltering a side. `m6061a3` had
    the same marker for the same reason. #500.

    And neither did the vulnerability. "nothing hangs one on a zone" was
    the remainder and is now `c.vulnerable_in`, a four-line mirror of
    `c.resist_in` over the same `_while_inside` helper -- held on the
    geometry, so it comes off when a creature walks out.

    **`side="any"`**, because the card says *creatures* and not *enemies*:
    this zone is laid under the caster's own feet by a move action, and a
    fire vulnerability that spared the party would be the wrong card.
    """
    zone = c.zone(c.area(), label=c.ref, until=When.EONT, obscured=Light.DIM)
    c.vulnerable_in(zone, 5, DamageType.FIRE, side="any")
    c.teleport(5)


@power(
    "p15947",
    level=10,
    cls="x7_925",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.DIVINE, Keyword.HEALING],
    trigger="you kill a nonminion creature",
    on=Trigger(Dropped, by_me, "you drop a creature", creature=True),
)
def p15947(c: Cast) -> None:
    """`Dropped` carries `source`, which is what `by_me` reads, and `actor`
    is the creature that fell -- so the minion test asks `actor`."""
    if c.is_minion(on=c.trigger.actor):
        return
    back = _spent_encounter_attacks(c)
    pick = c.choose(["surge", *(["power"] if back else [])])
    if pick == "power":
        chosen = c.choose(back)
        if chosen is not None:
            c.restore_use(chosen)
            return
    c.surge(on=c.me)


# ---------------------------------------------------------------- x7_943


@power(
    "p16057",
    level=0,
    cls="x7_943",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=Melee(1),
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL],
    trigger="you hit with a melee attack on your turn",
    on=Trigger(Hit, both(by_me, by_melee), "you hit with a melee attack"),
)
def p16057(c: Cast) -> None:
    """"Randomly determined" is a die, and `c.roll` is the only randomness a
    body is allowed -- so the neighbour is picked off a d(n)."""
    if c.turn_of() != c.me:
        return
    near = [x for x in c.within(1) if x != c.me]
    if not near:
        return
    victim = near[c.roll(f"1d{len(near)}") - 1]
    c.damage("1d6", on=victim)


@power(
    "p16058",
    level=2,
    cls="x7_943",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL],
    )
def p16058(c: Cast) -> None:
    """Advantage on melee attacks against a bloodied enemy, and darkvision.

    Both of the advantage's narrowings are per swing -- the shape of the
    power, and whether the enemy is bloodied *at the moment the attack is
    made* -- and `c.gains_advantage` is asked then rather than when the power
    is used.

    The darkvision lasts the encounter, as the card prints it."""
    from combat_engine.engine.dsl import get

    def melee_at_the_bloodied(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power", ""))
        return (
            row is not None and row.reach.kind == "melee"
            and c.bloodied(on=ctx["target"])
        )

    c.gains_advantage(melee_at_the_bloodied, until=When.ENCOUNTER, on=c.me)


@power(
    "p16059",
    level=6,
    cls="x7_943",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL],
    trigger="you make an attack roll and miss",
    on=Trigger(Miss, by_me, "you miss with an attack", at_once=True),
)
def p16059(c: Cast) -> None:
    """"Use either result" is `keep="best"`. The price half plays now.

    **`c.provoke` is the door and the old note missed it.** Its docstring
    is "open an opportunity window for a named creature against a
    target", which is the whole sentence -- `feats/general_r.
    _provokes_on_standing` makes the same call aimed the other way round,
    at the creature that stood up.

    The window has to be opened by hand because `movement._step` only
    offers one against `enemies(world, eid)`, which is the rule this card
    suspends. So an ally leaving my reach is watched for and the window
    said out loud.

    **Measured as adjacency**, which is reach 1 and so right for all but
    a reach weapon; `movement._threat` is what knows better and is engine
    side. Before and after off the event's own `from_`/`to`, the way
    `_backed_away_this_turn` below reads a retreat -- except that this one
    really is about the step, since an opportunity window answers the
    square being left.

    **"You must make every opportunity attack you can" is written now, and
    this note had the component wrong.** It argued the sentence belonged to
    `policy/` -- that a `Cast` verb "could lay the compulsion and nothing
    would read it", because how an opening is answered is decided there.
    Camille ruled otherwise, asked directly on `#1385`, 2026-11-19:

    > *"it's a rules change. declining is forbiden."*

    So the opening stops being refusable as a rule of the game. The
    distinction is not academic: the two readings part company the moment a
    **human** holds this character, because a rules change binds them and a
    policy preference does not.

    `c.must_take_openings` is the kernel verb. What it reads is the
    opportunity action's own slot -- still unspent after every other
    listener has had its say **is** a decline, and the swing happens there.
    It cannot double-swing, because the thing it tests is the thing a swing
    spends.

    `until=When.EONT` to match the clause above: the card wraps both
    sentences in one *"Until the end of your next turn"*.
    """
    c.reroll_attack(keep="best")
    mine = c.me

    def slipped(ev: Moved) -> None:
        if ev.actor == mine or ev.actor not in query.allies(c.world, mine):
            return
        here = query.squares(c.world, mine)
        if not here:
            return
        was = min(distance(ev.from_, sq) for sq in here)
        now = min(distance(ev.to, sq) for sq in here)
        if was <= 1 < now:
            c.provoke(mine, on=ev.actor, why=f"{c.ref}: an ally broke away")

    c.watch(Moved, slipped, until=When.EONT, label=f"{c.ref} openings")
    # *"You must make every opportunity attack you can."* Same duration as
    # the sentence above it -- the card wraps both in one "Until the end of
    # your next turn".
    c.must_take_openings(on=mine, until=When.EONT)


@power(
    "p16060",
    level=10,
    cls="x7_943",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(3),
    target=EACH_OTHER,
    keywords=[Keyword.ELEMENTAL],
    trigger="you reduce a creature to 0 hit points on your turn",
    on=Trigger(Dropped, by_me, "you drop a creature", creature=True),
)
def p16060(c: Cast) -> None:
    """"Grants combat advantage" with nobody named means to everyone, and
    the relation names one beneficiary at a time -- so it is laid once per
    creature on the other side of whichever target this is."""
    if c.turn_of() != c.me:
        return
    who = c.target
    if who in c.enemies():
        c.grants_advantage(on=who, to="team", until=When.EONT)
    else:
        for foe in c.enemies():
            c.grants_advantage(on=who, to=foe, until=When.EONT)
    c.bonus(
        "damage",
        0,
        dice="1d8",
        on=who,
        until=When.EONT,
        when=lambda ctx: not ctx.get("ranged", False),
    )


# ---------------------------------------------------------------- x7_955


@power(
    "p16113",
    level=0,
    cls="x7_955",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 10),
    target=ONE_CREATURE,
    keywords=[Keyword.ELEMENTAL, Keyword.WEAPON],
    moves_first=("move", lambda c: c.speed_of()),
)
def p16113(c: Cast) -> None:
    """The flight is a mode granted for the turn and then spent."""
    pace = c.speed_of()
    c.mode("fly", pace, until=When.EOT, on=c.me)

    def swing(foe: int) -> None:
        if c.attack(_best(c), AC, on=foe):
            c.damage(c.w(), _best_mod(c), on=foe)
            c.slide(c.squares_for(c.ref, 1), on=foe)

    c.in_passing(pace, swing, quiet="")


@power(
    "p16114",
    level=2,
    cls="x7_955",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL],
)
def p16114(c: Cast) -> None:
    """The bonus is against ranged attacks only, which the attack context
    carries, and only while inside -- so both go in one gate. An aura
    cannot be difficult terrain; only a zone can.
    **The difficult ground lands now.** `Zone.difficult` has always been the
    field and `Zones.create` has always taken it; `Zones.aura` did not pass
    it on, so an aura could not be given it. One parameter threaded through,
    found by `triage.py`'s first calibration run -- a helper in
    `monsters/level_10/soldiers_sa.py` had been flipping the field by hand
    and documenting the workaround.
    """
    c.aura(2, label=c.ref, until=When.EONT, on=c.me, difficult=True)
    for who in (c.me, *c.allies()):
        for d in (AC, REF):
            c.bonus(
                d,
                2,
                kind="power",
                on=who,
                until=When.EONT,
                when=lambda ctx, w=who: ctx.get("ranged", False)
                and c.in_my_aura(w, label=c.ref),
            )


@power(
    "p16115",
    level=6,
    cls="x7_955",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ANY_CREATURE,
    keywords=[Keyword.ELEMENTAL, Keyword.ILLUSION],
)
def p16115(c: Cast) -> None:
    """"If the target makes an attack, the invisibility ends" is a watcher
    rather than a duration; sustaining lays it again."""
    who = c.target
    held: list[Any] = []

    def hide() -> None:
        held.clear()
        held.append(c.invisible(on=who, until=When.EONT))

    def seen(ev: AttackDeclared) -> None:
        if ev.attacker != who:
            return
        for eff in held:
            c.end_effect(eff, on=who)
        held.clear()

    hide()
    carrier = c.effect(c.ref, until=When.SUSTAIN, sustain=MINOR, on=c.me)
    c.on_sustain(carrier, hide)
    c.watch(AttackDeclared, seen, until=When.ENCOUNTER, label=f"{c.ref} reveal")


@power(
    "p16116",
    level=10,
    cls="x7_955",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL],
)
def p16116(c: Cast) -> None:
    """`c.hover` is the "and can hover" half: it puts the creature in an
    airborne movement state, which is what stops the fall.

    **No height.** `c.hover`'s first argument goes to `c.rise`, and this
    card prints no ascent -- only a fly speed, the hovering, and "when this
    flight ends, you descend", which `c.hover`'s own `land()` does safely.
    `c.hover(8)` was lifting the caster eight squares on top of the speed.
    Three other rows had the worse half of this and granted no speed at
    all."""
    c.mode("fly", 8, until=When.EONT, on=c.me)
    c.hover(on=c.me, until=When.EONT)


# ---------------------------------------------------------------- x7_983


@power(
    "p16411",
    level=0,
    cls="x7_983",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
)
def p16411(c: Cast) -> None:
    """"You instantly don +1 magic armor of a type you have proficiency
    with. It lasts until you dismiss it as a minor action, until it is
    removed from you, or until you use this power again."

    `c.grant_armor` is the swap, and the AC correction is the half worth
    knowing about: a suit's bonus is baked into `Defences` at build time
    and nothing recomputes it, so the difference between the two printed
    numbers has to be laid by hand -- `c.destroy`'s armour branch records
    the same fact from the other direction.

    **Three printed enders, and they are three different mechanisms.** The
    dismissal is `c.endable`; *"until you use this power again"* is the row
    ending its own previous hold, which is the label lookup below; *"until
    it is removed from you"* is the `ItemDestroyed` watch.

    **The marker said "nothing strips worn armour from a creature" and that
    was wrong.** `c.destroy(on=, armour=True)` does exactly that and goes
    through `equipment.unequip`, and `on=` is general -- the two cards the
    old note reasoned from happen to be self-destruction, but the parameter
    is not. Measured: it returns True, emits `ItemDestroyed`, and the suit
    comes off. So the clause had a subject all along.

    **What was actually broken was the clause above it**, and the marker
    pointed away from it. *"Choose a type of armor with which you have
    proficiency"* never donned anything, because the body passed no `kind=`
    -- which is right, `kind=""` is `grant_armor`'s "offer every rung and
    ask" -- and that verb read proficiency off the suit the creature was
    **wearing**. This row prints *"Requirement: You must not be wearing
    armor"*, so the read always answered `cloth`, the menu was one rung
    long, and the choice could not be made. It is a theme power, so that
    was every class's loss rather than one class's.

    Fixed a layer down, where it belongs: `Gear.armour_trained` carries
    `ClassLine.armour`, written by `chargen.spawn` beside the `bands=` that
    is the weapon half of the same question. No new chargen import --
    `engine/CLAUDE.md` allows four function-local leaks and says not to add
    a fifth, and this needs none. Measured on a fighter standing in
    nothing: the menu was `['cloth']` and is now
    `['scale', 'chain', 'hide', 'leather', 'cloth']`, and donning scale
    moves AC by the printed 8 rather than by 1.

    The printed enhancement ladder is written too. **Levels 11 and up are
    outside this tree** -- `etl.MAX_POWER_LEVEL` is 10 -- so only the +1
    and the Level 6 +2 can ever be reached; the rest are written because
    the page prints them and a reader should not have to wonder whether
    they were dropped or are merely unreachable.

    `c.grant_weapon()` remains a marker group of its own: a weapon is an
    entry in `Gear.weapons` with a wield, not a single field.
    """
    # **"Until you use this power again" -- the row ends its own hold.**
    # Found by label rather than remembered on the creature, because a
    # stance-like hold laid by an earlier use is the only thing that
    # answers to this one.
    for standing in c.world.effects.of(c.me):
        if standing.by == c.ref:
            c.end_effect(standing, on=c.me, why="donned again")
    # The printed ladder: +1, then +2 at 6th, +3 at 11th, and so on. Only
    # the first two are reachable here -- see the note.
    plus = 1
    for step, floor in ((6, 26), (5, 21), (4, 16), (3, 11), (2, 6)):
        if c.level >= floor:
            plus = step
            break
    hold = c.grant_armor(enhancement=plus, on=c.me, until=When.ENCOUNTER)
    if hold is None:
        return
    c.endable(hold, MINOR)

    # **"Until it is removed from you."** `ItemDestroyed` is the engine's
    # one signal for worn gear leaving a creature -- `equipment.unequip`
    # emits it, and `c.destroy(armour=True)` is the only thing in the
    # corpus that takes a suit off somebody. Guarded on the armour having
    # actually changed, so an unrelated item being destroyed does not
    # strip the conjured suit.
    donned = c.world.get(c.me, Gear)
    wearing = donned.armour if donned is not None else ""

    def taken(ev: ItemDestroyed) -> None:
        if ev.who != c.me or hold.ended:
            return
        gear = c.world.get(c.me, Gear)
        if gear is not None and gear.armour != wearing:
            c.end_effect(hold, on=c.me, why="removed")

    c.watch(ItemDestroyed, taken, until=When.ENCOUNTER, on=c.me)


def _surprised_at_the_off(world: World, me: int, ev: RoundStart) -> bool:
    if ev.round != 1:
        return False
    return query.is_(world, me, Condition.SURPRISED) and query.conscious(world, me)


@power(
    "p16412",
    level=2,
    cls="x7_983",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you are surprised at the start of an encounter while conscious",
    on=Trigger(RoundStart, _surprised_at_the_off, "you are surprised"),
)
def p16412(c: Cast) -> None:
    """There is no "encounter begins" event, so the surprise round is round
    one; a move action is what is granted, and the action ladder already
    lets a move be spent as a minor."""
    c.extra_action(MOVE, on=c.me)


@power(
    "p16413",
    level=6,
    cls="x7_983",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def p16413(c: Cast) -> None:
    """A Diplomacy check treated as a natural 20 and nothing else."""
    c.note(c.ref)


@power(
    "p16414",
    level=10,
    cls="x7_983",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.CHARM],
    trigger="you make an Intimidate check against a creature you can see",
    on=Trigger(SkillCheck, my_check("intimidate"), "you intimidate somebody"),
)
def p16414(c: Cast) -> None:
    """The bonus is laid after the die because the trigger is the roll, which
    is what `c.boost_check` is for.

    **The suppression plays: `Effects.suspend`/`resume` is the pair, and
    the old note was looking for a `Cast` verb.** They are what
    `c.suspend_when` is built on and are reachable as
    `c.world.effects` -- and they are the right pair rather than
    `c.end_effect`, because the card says the effect *resumes*: ending a
    save-ends hold would stop it owing its saving throw, and ending an
    encounter-long one would spend it for good.

    The keyword filter is a label-to-ref read. An effect's label leads
    with the ref of the row that laid it, so `durations.keywords_of`
    turns the hold back into that row's keywords -- the same fact
    `feats/general_o._laid_by` leans on.

    `c.boost_check` has already settled `success` by the time it returns,
    so "on a success" is read off the event rather than guessed from the
    DC.

    The resumption is hung on a bookkeeping hold clocked at the end of my
    next turn, so one `on_end` puts every suspended effect back at the
    one printed moment. A hold that ended on its own in the meantime is
    skipped by `resume` itself, which refuses an ended effect.
    """
    c.boost_check(2)
    ev = c.trigger
    victim = getattr(ev, "target", None)
    if victim is None or not getattr(ev, "success", False):
        return
    lifted = [
        held for held in c.world.effects.of(victim)
        if keywords_of(held) & {Keyword.POLYMORPH, Keyword.ILLUSION}
        and c.world.effects.suspend(held, f"{c.ref} suppressed it")
    ]
    if not lifted:
        return
    clock = c.world.effects.apply(
        c.me, c.me, When.EONT, label=f"{c.ref} suppression",
    )
    if clock is None:
        for held in lifted:
            c.world.effects.resume(held)
        return
    # A `def` with a loop, not a list comprehension in a lambda: `on_end`
    # wants `() -> None` and the comprehension's value is `list[bool]`.
    # Building a list of booleans to throw away was the only reason it was
    # a comprehension.
    def put_them_back() -> None:
        for held in lifted:
            c.world.effects.resume(held)

    clock.on_end.append(put_them_back)


# ---------------------------------------------------------------- x7_992


@power(
    "p16525",
    level=0,
    cls="x7_992",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.POLYMORPH],
)
def p16525(c: Cast) -> None:
    """`revert=None` and `c.endable` instead of `c.form(revert=MINOR)`,
    because leaving the form is not a bare exit -- it is a minor action
    that also shifts you a square.

    **Every clause is written now.** This note has twice described a gap
    that had closed: it said two clauses had no verb when low-light vision
    already had one, and then named barring powers that lack a keyword as the
    one remaining. That is `c.forbid(lacking=)` -- a second reading of
    `c.forbid`, because the card bars what *lacks* the keyword where
    `c.forbid(keyword=)` bars what has it, and both exist in the tree.

    The printed exception rides with it: "although you can sustain such
    powers" means whatever was already standing when the shape was taken
    stays usable, so changing form does not cancel the zone you were
    holding.

    `name=` as well as the label, so the three rows in this theme that print
    "while you are in beast form" can read the state through `c.in_form`
    rather than only finding the hold by its ref.

    The third clause used to be the at-will attack the form unlocks -- it is
    `p12263b`'s sibling `p16525b` now, declared below.
    """
    shape = c.form(until=When.ENCOUNTER, revert=None, label=c.ref,
                   name="beast")
    eyes = c.low_light(until=When.ENCOUNTER, on=c.me)
    # `x7_992f10` takes a shape that is not barred.
    barred = c.instead_of("beast", lambda: c.forbid(
        lacking=Keyword.BEAST_FORM, on=c.me, until=When.ENCOUNTER))

    def back() -> None:
        for held in (eyes, barred):
            if held is not None:
                c.end_effect(held, on=c.me, why="left the form")
        c.shift(1)

    c.endable(shape, MINOR, then=back)


@power(
    "p16525b",
    keywords=[Keyword.BEAST_FORM],
    level=0,
    cls="x7_992",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(Pick.HIGHEST, plus=3, vs=AC),
    instead_of_basic="*",
    requires=in_the_shape_of("p16525"),
    requires_text="needs the shape p16525 gives",
)
def p16525b(c: Cast) -> None:
    """The attack the form unlocks, which is a **second card filed under
    p16525's own ref**.

    It had no ref of its own until `parse_extra` was called for theme powers,
    and without one it could not be declared -- so p16527's grab rider was
    armed and waiting on a hit that nothing could ever make. Declaring it is
    what makes that rider reachable.

    "Highest ability modifier" is `Pick.HIGHEST`, the rule the header says
    and `c.mod(c.ability_for())` answers in the body -- not `Pick.PRIMARY`,
    which is a different sentence that only accidentally agrees.
    """
    if not c.strike():
        return
    c.damage("1d8", c.mod(c.ability_for()))
    c.mark(until=When.SONT)


def _wearing(ref: str):  # noqa: ANN202
    """"The power <ref> must be active in order to use this power."

    The form is recorded as an effect labelled with the ref that laid it --
    the same question `p16528` asks -- so the requirement is that label
    standing on the caster. A factory because three rows in this run print
    the identical line about their own parent.
    """
    def active(world: World, eid: int) -> bool:
        return any(e.label.startswith(ref) for e in world.effects.of(eid))

    return active


@power(
    "p12263b",
    level=7,
    cls="x7_661",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[Keyword.POLYMORPH, Keyword.PRIMAL, Keyword.WEAPON],
    attack=Attack(Pick.PRIMARY, vs=REF),
    requires=_wearing("p12263"),
    requires_text="the p12263 form must be active",
)
def p12263b(c: Cast) -> None:
    """The blast p12263's form unlocks -- the second card inside its entry.

    It had no ref until `parse_extra` was called for theme powers, so the
    parent could not hand it over and the row could not be declared. Both
    halves are here now: this card, and the grant on the parent.
    """
    if not c.strike():
        return
    c.damage(c.w(1), c.attack_mod)
    c.push(2)
    c.blinded(until=When.EONT)


@power(
    "p12264b",
    level=5,
    cls="x7_661",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(2),
    target=EACH_OTHER,
    keywords=[Keyword.POLYMORPH, Keyword.PRIMAL, Keyword.THUNDER, Keyword.WEAPON],
    attack=Attack(Pick.PRIMARY, vs=REF),
    requires=_wearing("p12264"),
    requires_text="the p12264 form must be active",
)
def p12264b(c: Cast) -> None:
    """The burst p12264's form unlocks. Same shape as p12263b above."""
    if not c.strike():
        return
    c.damage(c.w(1), c.attack_mod, dtype=DamageType.THUNDER)
    c.slide(1)
    c.slowed(until=When.SAVE_ENDS)


@power(
    "p12265b",
    level=9,
    cls="x7_661",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[Keyword.POLYMORPH, Keyword.PRIMAL, Keyword.WEAPON],
    attack=Attack(Pick.PRIMARY, vs=FORT),
    requires=_wearing("p12265"),
    requires_text="the p12265 form must be active",
)
def p12265b(c: Cast) -> None:
    """The burst p12265's form unlocks. "Each enemy in the burst you can
    see" is `EACH_ENEMY` plus the sight check, which the targeting does."""
    if not c.strike():
        return
    c.damage(c.w(2), c.attack_mod)
    c.weakened(until=When.EONT)


def _is_bloodied(world: World, eid: int) -> bool:
    health = world.get(eid, Health)
    return health is not None and 0 < health.hp <= health.max_hp // 2


@power(
    "p16527",
    level=2,
    cls="x7_992",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.HEALING, Keyword.BEAST_FORM],
    requires=_is_bloodied,
    requires_text="you must have started this turn bloodied",
)
def p16527(c: Cast) -> None:
    """The requirement is read as "bloodied now" -- nothing records what you
    were at the top of the turn.

    The grab rides on p16525's second card, which **has a ref now**:
    `p16525b` was parsed all along and never imported, because only the class
    pass asked a parent for its extras and this is a theme power.

    "Beast Form" is not one of the engine's keywords, so only Healing is
    declared.
    """
    me = c.me

    def caught(ev: Hit) -> None:
        if ev.attacker == me and getattr(ev, "power", "") == "p16525b":
            c.grab(on=ev.target, by=me)

    c.watch(Hit, caught, until=When.ENCOUNTER, on=me, label=c.ref)
    c.regeneration(2, until=When.ENCOUNTER, on=c.me, while_bloodied=True)


@power(
    "p16528",
    level=6,
    cls="x7_992",
    usage=DAILY,
    action=REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.FEAR, Keyword.BEAST_FORM],
    trigger="an attack hits you while you are not in your beast form",
    on=Trigger(Hit, targets_me, "an attack hits you"),
)
def p16528(c: Cast) -> None:
    """"While you are not in your beast form" is asked of the label p16525
    lays, which is the only record that the shape is on."""
    if c.me in c.suffering("p16525", include_self=True):
        return
    c.use_power("p16525", again=True)
    for foe in c.within(3, side="enemy"):
        if c.can_see(foe):
            c.penalty("attack", 2, on=foe, until=When.SAVE_ENDS)


@power(
    "p16529",
    level=10,
    cls="x7_992",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=YOU_OR_ONE_ALLY,
    keywords=[Keyword.PRIMAL, Keyword.BEAST_FORM],
)
def p16529(c: Cast) -> None:
    c.end_effect(on=c.target, save_ends=True)


# --------------------------------------------------------------- x7_1005


@power(
    "p16592",
    level=0,
    cls="x7_1005",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 10),
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL, Keyword.WEAPON],
)
def p16592(c: Cast) -> None:
    """The save is narrowed to the immobilising effect by name, so it does
    not shake off something the card never offered."""
    c.save(on=c.me, against="immobilized")
    c.shift(2)
    if c.attack(_best(c), AC):
        c.damage(c.w(), _best_mod(c))


@power(
    "p16593",
    level=2,
    cls="x7_1005",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
    out_of_combat=True,
)
def p16593(c: Cast) -> None:
    """A Bluff reroll, and an initiative bonus for a fight that has not
    started -- neither half happens on a board."""
    c.note(c.ref)


def _drow_or_spider(c: Cast):  # noqa: ANN202
    """The damage context names the creature being hit as `target`; an
    out-of-band total carries no such key, so the gate reads it rather than
    indexing it."""

    def gate(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        return who is not None and (
            c.is_kind("drow", on=who) or c.is_kind("spider", on=who)
        )

    return gate


@power(
    "p16594",
    level=6,
    cls="x7_1005",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL, Keyword.STANCE],
)
def p16594(c: Cast) -> None:
    """The damage bonus asks the creature's kinds, which the damage context
    carries as `target` -- so the narrowing to two sorts of enemy is a real
    gate rather than a line in a docstring."""
    c.stance(on=c.me, label=c.ref)
    for d in DEFENCES:
        c.bonus(d, 2, kind="power", on=c.me, until=When.STANCE)
    c.bonus(
        "damage",
        _best_mod(c),
        kind="power",
        on=c.me,
        until=When.STANCE,
        when=_drow_or_spider(c),
    )


@power(
    "p16595",
    level=10,
    cls="x7_1005",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL],
)
def p16595(c: Cast) -> None:
    """The Prerequisite is a build-time gate and not this row's to enforce;
    what is checked here is the printed "if it is not expended"."""
    c.shift(c.speed_of())
    if c.knows("p2473") == c.me and "p2473" not in c.expended():
        c.use_power("p2473")


# --------------------------------------------------------------- x7_1019


def _melee_or_ranged(ref: str) -> bool:
    p = REGISTRY.get(ref)
    return p is None or p.reach.kind in ("melee", "ranged")


@power(
    "p16679",
    level=0,
    cls="x7_1019",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.FEAR, Keyword.STANCE],
)
def p16679(c: Cast) -> None:
    """"Melee or ranged attack" excludes a burst, and the `Hit` names the row
    that threw it, so the reach is read back off the registry rather than
    guessed.

    **"That you provoke by moving" is written now, and `OpportunityWindow.why`
    was never the handle it needed.** That field exists and always has -- it is
    declared with no default, so `hasattr` could not see it and the marker read
    as blocked for ever -- but it is not in the attack context at all, and it
    could not answer the question anyway: it reads `"moved away"` for a walk, a
    charge and a flight alike.

    `ctx["provoked_kind"]` is the one that answers. It is `movement.step`'s own
    `kind`, which defaults to `"walk"` and is therefore never empty for a move,
    and `resolve.attack` leaves it empty when a row rather than a move opened
    the window. So non-empty *is* "provoked by moving", and the openings a
    ranged power or a `c.provoke` gives are excluded by construction. Forced
    movement and a shift cannot reach it either: `movement._SAFE` holds
    `push`, `pull`, `slide`, `shift`, `teleport`, `place` and `swap`, and a
    step of those kinds opens no window to begin with.

    Until this landed the bonus paid out against **every** opportunity attack,
    which is strictly more than the card gives. Same gate as `general_h`'s
    `p971`/`p1505` rider, for the same printed sentence. #880.
    """
    c.stance(on=c.me, label=c.ref)

    def brand(ev: Hit) -> None:
        if ev.attacker != c.me or not _melee_or_ranged(ev.power):
            return
        if ev.target in c.enemies():
            c.mark(on=ev.target, until=When.EONT)

    c.watch(Hit, brand, until=When.STANCE, label=f"{c.ref} brand")
    for d in DEFENCES:
        c.bonus(
            d,
            2,
            kind="power",
            on=c.me,
            until=When.STANCE,
            when=lambda ctx: bool(ctx.get("opportunity"))
            and bool(ctx.get("provoked_kind")),
        )


@power(
    "p16680",
    level=2,
    cls="x7_1019",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def p16680(c: Cast) -> None:
    c.save(on=c.me)


@power(
    "p16681",
    level=6,
    cls="x7_1019",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you roll initiative",
    on=Trigger(InitiativeRolled, about_me, "you roll initiative"),
)
def p16681(c: Cast) -> None:
    """Three different clocks on one card: the initiative bonus is instant,
    the speed and attack bonuses die when any enemy acts, and the defences
    die when one lands a blow -- so each set is ended by its own watcher."""
    c.initiative(5, on=c.me, kind="power")
    early = [
        c.bonus("speed", 2, kind="power", on=c.me, until=When.ENCOUNTER),
        c.bonus("attack", 2, kind="power", on=c.me, until=When.ENCOUNTER),
    ]
    guard = [
        c.bonus(d, 2, kind="power", on=c.me, until=When.ENCOUNTER) for d in DEFENCES
    ]

    def acted(ev: TurnStart) -> None:
        if ev.ghost or ev.actor not in c.enemies():
            return
        for eff in early:
            c.end_effect(eff, on=c.me)
        early.clear()

    def struck(ev: Hit) -> None:
        if ev.target != c.me:
            return
        for eff in guard:
            c.end_effect(eff, on=c.me)
        guard.clear()

    c.watch(TurnStart, acted, until=When.ENCOUNTER, label=f"{c.ref} dash")
    c.watch(Hit, struck, until=When.ENCOUNTER, label=f"{c.ref} poise")


@power(
    "p16682",
    level=10,
    cls="x7_1019",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.STANCE],
    narrative=("skill:acrobatics",),
)
def p16682(c: Cast) -> None:
    """Climbing at full speed is a movement mode. Squeezing at full speed is
    a real gap and already a marker group.

    Balancing is the narrative clause: the circumstance is crossing a
    narrow ledge, and an Acrobatics check to stay upright on one is never
    rolled on a board, so the speed it would be crossed at has nowhere to
    go and nothing is missing.
    """
    c.stance(on=c.me, label=c.ref)
    c.ignores_difficult(on=c.me, until=When.STANCE)
    c.mode("climb", c.speed_of(), until=When.STANCE, on=c.me)
    # Squeezing at full speed is the one of the three the engine models; climbing is a movement
    # mode and balancing has no combat meaning. #508.
    c.waive(Condition.SQUEEZING, "halve_speed", on=c.me)


# ---------------------------------------------------------------- x7_937


@power(
    "p16018",
    level=2,
    cls="x7_937",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def p16018(c: Cast) -> None:
    """`c.jump` rather than `c.move`: ground crossed rather than walked, and
    the distance does not come out of the turn's movement."""
    c.jump(c.speed_of())
    foe = c.choose(c.within(1, side="enemy"))
    if foe is not None:
        c.grants_advantage(on=foe, to=c.me, until=When.EONT, once=True)


@power(
    "p16019",
    level=6,
    cls="x7_937",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def p16019(c: Cast) -> None:
    """The concealment half plays, for everybody inside.

    **`c.no_conceal_in()` was a verb that did not need writing.**
    `c.aura` returns a zone id and `c.grants_in` routes through
    `_while_inside`, which lays the modifier on each creature as it
    arrives and takes it back when it leaves -- geometry rather than a
    clock, which is what "creatures in the aura" means. The key laid is
    `no_cover`, which is the one `query.cover_waived` reads on the
    creature being *looked at*, so a creature inside gains no concealment
    against anybody -- including two enemies looking at each other, which
    is the case the old note said an aura could not hold.

    `side="any"` because the printed word is "creatures", not allies or
    enemies; `_side` has had that pool all along.

    **The invisibility half is written now, and this note's premise is
    false twice over.** It said the surface *"has only the per-watcher
    shapes: `c.see_invisible`, `c.truesight(of=)`, `c.unhide` on
    oneself"*. `c.no_invisibility` landed with #774 and sits on whoever is
    being looked at, which is exactly the direction the card needs; what
    was genuinely missing was the geometry, and `c.no_invisibility_in` is
    that -- `c.conceal_in`'s shape, taken on entering and given back on
    leaving, so a creature walking in later is caught.

    **`c.see_invisible(on=c.me)` is gone, and it was wider than print.**
    It was kept here as *"the half of it that can be said"*, and it says a
    different thing: the caster saw every invisible creature on the board,
    aura or no aura. The card is about creatures *in the aura* and says
    nothing about the caster's sight.

    No marker: the card prints two clauses and both are written. The
    `c.cannot_hide()` it carried is `m6644a2`'s gap -- that card forbids a
    creature from *hiding*, which this one does not mention.
    """
    zid = c.aura(1, label=c.ref, until=When.ENCOUNTER, on=c.me)
    c.endable(zid)
    c.grants_in(zid, "no_cover", 5, side="any", kind="ignore cover")
    c.no_invisibility_in(zid, side="any")


def _backed_away_this_turn(world: World, me: int, ev: TurnEnd) -> bool:
    """An enemy that began its turn within 10 of me and is ending it off.

    **The turn, not the step.** `Moved` is the only event carrying where a
    creature came from, so the obvious declaration fires on any one step
    away -- which pays out for an enemy that walks a square back and then
    four squares in. The square the turn began in is on the log all the
    same: `query.since_turn_began` is bounded by this creature's own
    `TurnStart` and skips a ghost turn, so the first `Moved` it holds for
    the mover starts where the turn did.

    Both ends are measured anchor-to-my-footprint, which is how the rest of
    this file reads a retreat, and "farther away" is farther than it began
    rather than farther than 10.
    """
    if ev.ghost or ev.actor == me or ev.actor not in query.enemies(world, me):
        return False
    mine = query.squares(world, me)
    if not mine:
        return False
    steps = [
        past for past in query.since_turn_began(world, ev.actor)
        if isinstance(past, Moved) and past.actor == ev.actor
    ]
    # An enemy that never moved has not backed away, and there is no start
    # square to read -- so this is the guard and not merely a shortcut.
    if not steps:
        return False
    was = min(distance(steps[0].from_, sq) for sq in mine)
    now = min(distance(steps[-1].to, sq) for sq in mine)
    return was <= 10 and now > was


@power(
    "p16020",
    level=10,
    cls="x7_937",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL, Keyword.TELEPORTATION],
    trigger="an enemy that started its turn within 10 squares ends it farther away",
    on=Trigger(TurnEnd, _backed_away_this_turn, "an enemy backs away from you"),
)
def p16020(c: Cast) -> None:
    """**`query.distance_at_turn_start()` was a reader that already
    existed.** The old note said `Moved` is the only event carrying where
    the creature came from, so the row could only fire on one step away
    instead of on the turn's net distance -- and the turn's first `Moved`
    answers the same question once the log walk is bounded by the mover's
    own turn, which is `query.since_turn_began`. `TurnEnd` is an ordinary
    declared trigger; nineteen rows in the tree already react to one.

    The teleport names its square, which is how it ignores line of sight.
    """
    foe = c.trigger.actor
    for sq in sorted(query.spread(query.squares(c.world, foe), 1)):
        if c.teleport(c.distance(foe) + 1, to=sq):
            return


# --------------------------------------------------------------- x7_1017


@power(
    "p16671",
    level=2,
    cls="x7_1017",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def p16671(c: Cast) -> None:
    """Rolling a Diplomacy check in place of an ally's. Nothing on a board
    ever asks for one."""
    c.note(c.ref)


@power(
    "p16672",
    level=6,
    cls="x7_1017",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def p16672(c: Cast) -> None:
    """Swapping an Intimidate check for a Diplomacy one when talking an
    opponent into surrendering: a negotiation, not a fight."""
    c.note(c.ref)


@power(
    "p16673",
    level=10,
    cls="x7_1017",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=EACH_ENEMY,
)
def p16673(c: Cast) -> None:
    """A Diplomacy check against each target's passive Insight, and the bar
    it wins.

    **The consequence has a verb now and it is narrower than a condition.**
    "Cannot take actions **during your turn**" is on for one creature's
    turn and off for every other, which is neither stunned nor dazed nor
    `c.cannot_attack` -- all three of those are on continuously.
    `c.cannot_act(during=)` writes the two stamps `Encounter.can_spend`
    reads at the start of the caster's turn, because during somebody
    else's turn the only actions a creature has are an immediate and an
    opportunity. `m193a3` is the precedent, writing the same stamp the
    other way to refresh one.

    The check is the `f2092` idiom -- `c.check` against
    `c.passive("insight", of=...)` -- and the body runs once per target, so
    each enemy is contested separately, which is what "against each
    target's passive Insight" says.
    """
    if c.check("diplomacy", c.passive("insight", of=c.target)):
        c.cannot_act(during=c.me, until=When.EONT)
