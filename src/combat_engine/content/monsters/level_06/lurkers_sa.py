"""Monster abilities, level 6 lurkers, second wave.

Seventeen stat blocks, sixty-eight rows. `lurkers.py` does not exist at this
level -- this is the first pass. Five blocks print no abilities at all and
have nothing to decorate: m102, m2929, m405, m5008, m674.

Conventions, inherited from the level-1 to level-5 sweeps:

* numbers load from `game.db` -- the attack line is written exactly as
  printed and the damage line goes in the header as data;
* a **trait** costs no action, has no target, and arms the watches that
  hold it, whatever the compendium's column claims;
* a printed range band such as "5/10" takes the normal (first) number;
* a close burst or blast whose card names no target set takes **enemies**,
  except where it says "creatures in the burst" outright;
* `half_on_miss=True` is card data only -- a Miss line is also written as
  `else: c.hit(half=True)`.

Lurkers lean on concealment, invisibility and combat-advantage riders, and
this file leans hard on `level_02..05/lurkers_sa.py`: `_edge_damage`,
`_recharge_when_using`, `_triggering_enemy`, `_vanish_until_it_swings`,
`_blind_to_me`, `_cannot_see_me_in_reach`, `_is_bloodied`, `_crit_line`,
`_disliked_my_roll`/`_DISLIKED_ROLL` and `_ridden_by`.

One name leak in the raw text, written around rather than copied, per
report: m999a2's species word is m999's own name. It is
never written; the immunity it describes is matched by this row's own ref
instead.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.monsters.level_01.brutes_sa import _crit_line
from combat_engine.content.monsters.level_02.lurkers_sa import (
    _edge_damage,
    _recharge_when_using,
    _triggering_enemy,
)
from combat_engine.content.monsters.level_02.skirmishers_sa import _melee_only
from combat_engine.content.monsters.level_02.soldiers_sa import _ref_of
from combat_engine.content.monsters.level_03.skirmishers import (
    _is_bloodied,
    _vanish_until_it_swings,
)
from combat_engine.content.monsters.level_04.lurkers_sa import _ridden_by
from combat_engine.content.monsters.level_05.lurkers_sa import (
    _DISLIKED_ROLL,
    _disliked_my_roll,
)
from combat_engine.content.monsters.veil import until_its_attack_is_over
from combat_engine.engine import (
    AC,
    AT_WILL,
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
    WILL,
    ActionType,
    AreaBurst,
    Attack,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    Cover,
    Damage,
    DamageType,
    Effect,
    Keyword,
    Melee,
    MeleeOrRanged,
    Ranged,
    Size,
    Target,
    UpTo,
    Usage,
    When,
    Window,
    World,
    power,
    spread,
)
from combat_engine.engine.events import (
    AdjacencyGained,
    AttackRolled,
    Bloodied,
    DamageRolled,
    Dropped,
    Hit,
    Moved,
    PowerUsed,
    TurnStart,
)
from combat_engine.engine.grid import distance
from combat_engine.engine.monster_math import LIMITED
from combat_engine.engine.query import adjacent, creatures, has_sense, team
from combat_engine.engine.triggers import Trigger, about_me, both, by_power, targets_me

# --------------------------------------------------------------------------
# Shared shapes
# --------------------------------------------------------------------------


def _physical(ctx: dict[str, Any]) -> bool:
    """"On melee and ranged attacks" -- a burst or blast does not qualify.
    For `c.bonus(when=)`, which hands the gate a context dict."""
    from combat_engine.engine import get

    row = get(ctx.get("power") or "")
    return row is not None and row.reach.kind in ("melee", "ranged")


def _physical_hit(world: World, me: int, ev: Any) -> bool:
    """The same question, shaped for a declared `Trigger`, which hands its
    predicate `(world, me, ev)` rather than a context dict."""
    from combat_engine.engine import get

    row = get(getattr(ev, "power", "") or "")
    return row is not None and row.reach.kind in ("melee", "ranged")


def _enemy_ended_adjacent(world: World, me: int, ev: Any) -> bool:
    """"Ends its movement adjacent to it." -- the same event two levels down
    uses for "an enemy moves adjacent"."""
    actor = getattr(ev, "actor", None)
    if actor is None or actor == me or team(world, actor) is team(world, me):
        return False
    return adjacent(world, actor, me)


def _splash_adjacent(c: Cast, amount: int, dtype: DamageType) -> None:
    """Everybody standing next to this creature, itself left out."""
    me = c.me
    for who in c.within(1, of=me, side="any"):
        if who != me:
            c.flat(amount, dtype=dtype, on=who)


# ==========================================================================
# m1504
# ==========================================================================


@power(
    "m1504a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("1d8", 3),
)
def m1504a0(c: Cast) -> None:
    if c.strike():
        _crit_line(c, "1d8", 11)


@power(
    "m1504a1",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("1d4", 3),
)
def m1504a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m1504a2",
    level=6,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=AreaBurst(4, 10),
    target=NO_TARGET,
    keywords=[Keyword.ZONE],
    uses=1,
)
def m1504a2(c: Cast) -> None:
    """The zone was exact and the waiver is written now.

    **The old note said "there is no darkvision concept in this engine"**,
    and there are two: `c.darkvision` grants the sense and
    `query.has_sense(world, eid, "darkvision")` asks whether a creature has
    it -- whose own docstring quotes the sibling of this very clause,
    *"creatures without darkvision are blinded while in the area"*, as one of
    the three rows it was built for. This is the fourth and was not counted,
    because it declared no marker: the gap lived in prose, and prose does not
    reach `blocked.py`. #729.

    `c.zone(exempt=)` is the other half and needed no finding either -- it is
    *"who the sight-blocking does not apply to"*, written for the eight cards
    that exempt their own caster. Here it is everybody who can see in the
    dark.

    **The set is frozen when the zone is laid**, which is what `Zone.exempt`
    is: a creature that gains darkvision afterwards is not exempt. The card
    reads as a property of the creature rather than a moment, so this is a
    simplification -- an acceptable one for a sustained encounter zone, and
    named rather than left to be discovered."""
    area = spread({c.here}, 4)
    seers = frozenset(
        eid for eid in creatures(c.world)
        if has_sense(c.world, eid, "darkvision")
    )
    c.zone(area, blocks_sight=True, until=When.SUSTAIN,
           sustain=ActionType.MINOR, label=c.ref, exempt=seers)


@power(
    "m1504a3",
    level=6,
    usage=AT_WILL,
    action=FREE,
    reach=CloseBurst(1),
    target=Target(side="enemy", everyone=True, label="enemies in the burst"),
    trigger="it is reduced to 0 hit points",
    on=Trigger(Dropped, about_me, "it is reduced to 0 hit points"),
)
def m1504a3(c: Cast) -> None:
    c.blinded(until=When.SAVE_ENDS)


@power(
    "m1504a4",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m1504a4(c: Cast) -> None:
    _edge_damage(c)


@power(
    "m1504a5",
    level=6,
    usage=AT_WILL,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m1504a5(c: Cast) -> None:
    me = c.me
    c.bonus(AC, 4, on=me, until=When.EOT, when=lambda ctx: bool(ctx.get("opportunity")))
    c.move(4)
    for foe in c.enemies():
        if c.adjacent_to(foe, me):
            c.gains_advantage(lambda _ctx: True, until=When.EONT, on=foe)


@power(
    "m1504a6",
    level=6,
    usage=Usage.RECHARGE,
    recharge=3,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ILLUSION],
)
def m1504a6(c: Cast) -> None:
    c.invisible(until=When.EONT)


# ==========================================================================
# m1507
# ==========================================================================


@power(
    "m1507a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d6", 4),
)
def m1507a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m1507a1",
    level=6,
    usage=ENCOUNTER,
    action=REACTION,
    reach=Melee(1),
    target=NO_TARGET,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("1d6", 1, kind=LIMITED),
    trigger="an enemy moves or shifts into a square adjacent to it",
    on=Trigger(
        AdjacencyGained, _enemy_ended_adjacent,
        "an enemy moves or shifts into a square adjacent to it",
    ),
)
def m1507a1(c: Cast) -> None:
    foe = _triggering_enemy(c)
    if foe is not None and c.strike(on=foe):
        c.hit(on=foe)


@power(
    "m1507a2",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m1507a2(c: Cast) -> None:
    c.bonus(
        "damage", 0, dice="2d6", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: bool(ctx.get("advantage")),
    )


@power(
    "m1507a3",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ILLUSION],
    requires=lambda world, eid: any(
        eff.label == "m1507a4" for eff in world.effects.of(eid)
    ),
    requires_text="it must be insubstantial from m1507a4",
)
def m1507a3(c: Cast) -> None:
    """"Can end this effect on its turn as a free action" is a minor manual
    off-switch and is left to the invisibility's own natural expiry, the
    same simplification several other self-dismissed veils already take."""
    _vanish_until_it_swings(c, When.EONT)


@power(
    "m1507a4",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    narrative=("skill:stealth",),
)
def m1507a4(c: Cast) -> None:
    """The +5 bonus to Stealth checks is a circumstance with no roll to
    attach to -- hiding here is checked off cover and concealment, never
    rolled, so a stealth check never happens for it to improve.

    `c.insubstantial` already halves damage *taken*, which is the
    ordinary meaning of the word and is unaffected by this card's own extra
    clause: half damage *dealt* as well, which needs its own watch over the
    creature's outgoing `DamageRolled`. A second, named hold marks that the
    form is up, for m1507a3's Requirement to read."""
    me = c.me
    c.insubstantial(on=me, until=When.EONT)
    held = c.effect("m1507a4", until=When.EONT, on=me)
    if held is None:
        return

    def halved(ev: DamageRolled) -> None:
        if ev.attacker == me:
            c.halve(ev)

    watch = c.watch(
        DamageRolled, halved, until=When.EONT, on=me, window=Window.BEFORE,
        label=f"{c.ref} half",
    )
    held.on_end.append(lambda: c.world.effects.end(watch, "form ended"))


# ==========================================================================
# m2779
# ==========================================================================


@power(
    "m2779a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d4", 3),
)
def m2779a0(c: Cast) -> None:
    if c.strike():
        _crit_line(c, "2d4", 11)


@power(
    "m2779a1",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d4"),
)
def m2779a1(c: Cast) -> None:
    """*"...ongoing 5 poison damage and a -5 penalty to Perception checks
    (save ends both)."*

    "Requires falchion" is an equipment prerequisite this engine does not
    track. The Perception penalty and the burn are one printed sentence and
    one saving throw, so they are one held effect.

    **The penalty was laid on a dead key and never applied**, found by
    `#1326`'s conversion. It read `Mod(what="perception", ...)`, and
    `skills.modifier` builds its key as `f"skill:{skill}"` -- so nothing
    ever consulted it and the printed -5 did nothing in any fight.
    `lint.UNREAD_MODIFIER_KEYS` names every bare skill word for exactly
    this, and it could not see the fault while the modifier was a raw
    `Mod` handed to `effects.apply`: that walk only reads `c.bonus` and
    `c.penalty` calls. Going through the door is what surfaced it.

    This docstring also said *"the attack penalty"*, which the card does
    not print. Corrected rather than left: it is the sentence a reader
    would check the code against."""
    if c.strike():
        c.damage("2d4", 0)
        victim = c.target
        if victim is not None:
            # The burn and the penalty are one printed sentence under
            # one save, which the docstring above already argues; `#1326`
            # is what lets it be said without reaching past `Cast`.
            hold = c.ongoing(5, DamageType.POISON, on=victim,
                             until=When.SAVE_ENDS,
                             label=f"{c.ref} hold")
            c.penalty("skill:perception", 5, on=victim, onto=hold)


@power(
    "m2779a2",
    level=6,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=NO_TARGET,
    keywords=[Keyword.HEALING, Keyword.WEAPON],
    requires=_is_bloodied,
    requires_text="it must be bloodied",
)
def m2779a2(c: Cast) -> None:
    c.grant_basic(c.me, melee=True)
    c.heal(14, on=c.me)


@power(
    "m2779a3",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m2779a3(c: Cast) -> None:
    """**Written: the engine has always allowed this.**

    `c.attacks_defence` moves a creature's attacks onto another defence,
    `from_=` narrows to the ones that started on a named one, and `when=`
    reads the attack context -- which carries `advantage`. Its docstring is
    written against exactly the conclusion this row had reached: a plain
    `c.watch` rewriting `AttackDeclared.vs` is too late, because `resolve
    .roll` runs before ordinary listeners, and the verb registers in
    `Window.BEFORE` instead.

    `from_=AC` because the card says "instead of AC" and not "instead of
    whatever it was aiming at": a row of its own that already targets
    Reflex is untouched.
    """
    c.attacks_defence(
        REF, from_=AC, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: bool(ctx.get("advantage")),
    )


@power(
    "m2779a4",
    level=6,
    usage=AT_WILL,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="it is hit by a melee or a ranged attack",
    on=Trigger(Hit, both(targets_me, _physical_hit), "it is hit by a melee or a ranged attack"),
)
def m2779a4(c: Cast) -> None:
    """The swap and the combat-advantage half are exact.

    "Superior cover **against the triggering attack**" is the roll already
    made, not a hold for the next one, so it is `c.boost_roll` by the
    cover's own grade rather than the carried `"cover"` modifier
    `c.cover_in` lays: that one is read with an empty context by
    `query._carried_cover`, has no way to mean one attack, and shelters
    this creature from everything afterwards too. Taking the grade off the
    total is what the interrupt window is for -- `resolve.attack` re-judges
    `result.hit` after it and re-announces, so a hit this undoes becomes a
    miss, which is the printed answer for an interrupt that changes the
    circumstances of the attack it answers.
    """
    me = c.me
    attacker = getattr(c.trigger, "attacker", None)
    other = next(
        (a for a in c.allies() if a != me and c.adjacent(a) and a != attacker), None,
    )
    if other is None:
        return
    c.swap(other)
    c.boost_roll(-int(Cover.SUPERIOR))
    c.gains_advantage(lambda _ctx: True, until=When.EONT, on=other)


# ==========================================================================
# m3312
# ==========================================================================


def _has_an_opening(world: World, eid: int) -> bool:
    from combat_engine.engine.query import enemies, has_combat_advantage

    return any(has_combat_advantage(world, eid, foe) for foe in enemies(world, eid))


@power(
    "m3312a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("1d4", 5),
    moves_first=("shift", 1),
)
def m3312a0(c: Cast) -> None:
    with c.either_side("shift 1 square", lambda: c.shift(1), early=False):
        if c.strike():
            c.hit()


@power(
    "m3312a1",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=REF, printed=9),
    damage=Damage("3d4", 5),
    requires=_has_an_opening,
    requires_text="it must have combat advantage against a target",
)
def m3312a1(c: Cast) -> None:
    """"Requires dagger" is equipment, not tracked."""
    victim = c.target
    if c.strike():
        c.hit()
        if victim is not None:
            c.condition(
                Condition.SLOWED, until=When.SAVE_ENDS, on=victim,
                ongoing=(5, DamageType.NECROTIC),
            )
    c.restore_use("m3312a2", on=c.me)


@power(
    "m3312a2",
    level=6,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def m3312a2(c: Cast) -> None:
    c.conceal(total=True, until=When.EONT)
    c.insubstantial(until=When.EONT)


@power(
    "m3312a3",
    level=6,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ILLUSION],
    out_of_combat=True,
)
def m3312a3(c: Cast) -> None:
    """Deliberately inert: a disguise with no combat reading."""


@power(
    "m3312a4",
    level=6,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger=_DISLIKED_ROLL,
    on=Trigger(AttackRolled, _disliked_my_roll, _DISLIKED_ROLL),
)
def m3312a4(c: Cast) -> None:
    c.reroll_attack(keep="new")


@power(
    "m3312a5",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m3312a5(c: Cast) -> None:
    """Rough ground costs it nothing while it shifts, and nothing else.

    `when="shift"` is the narrowing every one of these cards prints and this
    verb could not say. It is spent in the *search*: a square of difficult
    terrain costs two, a shift is one, so without the exemption the square is
    never offered as a shift destination at all.
    """
    c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="shift")


# ==========================================================================
# m3557
# ==========================================================================


@power(
    "m3557a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE, Keyword.NECROTIC],
    attack=Attack(vs=FORT, printed=10),
    damage=Damage("2d6", 0, dtype=[DamageType.FIRE, DamageType.NECROTIC]),
)
def m3557a0(c: Cast) -> None:
    """Both types in the header, with the keywords the card prints.

    **The keyword list was empty**, which is the #423 half of #420 and the
    reason this row was one of three the type tally could not derive from
    keywords: nothing carried either word, so `policy/threat.py` -- which
    prices a row by unioning them -- saw an untyped blow.
    """
    if c.strike():
        c.hit()


@power(
    "m3557a1",
    level=6,
    usage=Usage.RECHARGE,
    recharge=6,
    action=STANDARD,
    reach=Ranged(10),
    target=Target(
        side="enemy", count=1,
        label="a living humanoid",
        kinds=frozenset({"humanoid"}),
        # `living=` is the exact test #411 wrote down and nothing could
        # say: not undead, and not construct unless it carries living.
        # `kinds_without={"undead"}` stood here as the faithful half,
        # with the construct exception carried as a marker.
        living=True,
    ),
    attack=Attack(vs=WILL, printed=10),
    dropped=("c.leaves_the_grid()",),
)
def m3557a1(c: Cast) -> None:
    """"Enters the target's space and is removed from the map, reappearing
    adjacent when the domination ends" has no verb -- there is nothing to
    take a creature off the grid while it stays alive. The domination and
    the periodic burn are exact.

    The target line is two fields, not one: the type word is required and
    "living" is the absence of the two that deny it, so a humanoid of either
    is refused.

    **`Target.living` was the right symbol after all**, and the two
    re-points away from it were each correct at the time. It first went to
    `chargen.kind_words()` because `query.kinds_of` was empty for a player
    character, so a positive word aimed at the party yielded an empty pool
    -- true then, fixed by #542, which gives every character `natural` and
    `humanoid`. What remained was #411's exception, and that was never a
    field on `Target` nor anything `chargen` could store: it is one `if` in
    `query.living`.

    Both halves landed. #542 gives every character `natural` and
    `humanoid`, so there are words to read; `query.living` is the test
    itself, and it is the word-wins-where-present spelling rather than a
    plain absence, because two races print "both living and undead" and
    twenty-five stat blocks print both living and construct.
    """
    victim = c.target
    if victim is None or not c.strike(on=victim):
        return
    held = c.condition(Condition.DOMINATED, until=When.SAVE_ENDS, on=victim)
    if held is None:
        return

    def toll(ev: TurnStart) -> None:
        if ev.actor == victim and not ev.ghost and held in c.world.effects.of(victim):
            c.flat(5, dtypes=(DamageType.FIRE, DamageType.NECROTIC), on=victim)

    watch = c.watch(TurnStart, toll, until=When.SAVE_ENDS, on=c.me, label=f"{c.ref} grip")
    held.on_end.append(lambda: c.world.effects.end(watch, "no longer dominated"))


@power(
    "m3557a2",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    dropped=("c.leash(anchor_ref=)",),
)
def m3557a2(c: Cast) -> None:
    """A 5-square tether, laid where the creature is fielded, and the state
    it falls into when something drags it out.

    **"Cannot *voluntarily* move"** is the word that makes `c.leash` the
    right verb rather than a penalty on arrival: the leash is read in
    `movement.reachable`, so a square beyond it is never offered, and a
    push or a slide -- which do not consult that menu -- carry it out
    regardless, exactly as the card allows.

    **Written: the second half.** The row's own note said the state
    "depends on *being* outside the radius, which nothing re-asks once the
    leash stops offering the squares" -- which is the diagnosis and not a
    gap, because `Moved` is emitted for every step including a forced one.
    So it is re-asked here, on arrival, in both directions: out of the
    radius lays the pair, back inside takes them off again, which is the
    printed "until it moves back within range".

    **Asked of the square, not of `Moved.kind_`.** The card says "if it is
    forced" because a voluntary step out is already impossible, so any
    arrival beyond the tether was not voluntary; reading the word instead
    would leave the creature healthy after a teleport, which the leash does
    not govern either.

    Still dropped on the anchor: it is the trap, no ref names one, so this
    anchors where the haunt stands when the trait arms. Right whenever it
    is fielded at its trap, which is how the block reads, and wrong by
    however far it is fielded away from one.
    """
    if c.leash(5, on=c.me, until=When.ENCOUNTER) is None:
        return
    me = c.me
    # The square the leash just anchored itself to. Given neither `to=` nor
    # `square=` it anchors where the creature stands, so the row already
    # knows the point and never has to read the `Leash` component back --
    # which is what the triage of this row had down as the open question.
    anchor = c.here
    held: list[Effect] = []

    def dragged(ev: Moved) -> None:
        if ev.actor != me:
            return
        out = distance(ev.to, anchor) > 5
        if out and not held:
            held.extend(
                hold
                for hold in (c.weakened(on=me, until=When.ENCOUNTER),
                             c.forbid("m3557a1", on=me, until=When.ENCOUNTER))
                if hold is not None
            )
        elif not out and held:
            for hold in held:
                c.end_effect(hold, why="back inside the tether")
            held.clear()

    c.watch(Moved, dragged, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} tether")


# ==========================================================================
# m4156
# ==========================================================================


@power(
    "m4156a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("1d10", 6),
)
def m4156a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m4156a1",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("1d8", 6),
)
def m4156a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m4156a2",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(2),
    target=UpTo(3),
)
def m4156a2(c: Cast) -> None:
    """Two claws, one bite -- the three attacks share this row's target
    list in the order the card prints them."""
    ref = "m4156a0" if c.index < 2 else "m4156a1"
    c.use_power(ref, on=c.target)


@power(
    "m4156a3",
    level=6,
    usage=AT_WILL,
    action=INTERRUPT,
    reach=Melee(2),
    target=NO_TARGET,
    trigger="an enemy moves adjacent to it",
    on=Trigger(AdjacencyGained, _enemy_ended_adjacent, "an enemy moves adjacent to it"),
)
def m4156a3(c: Cast) -> None:
    foe = _triggering_enemy(c)
    if foe is None:
        return
    if c.use_power("m4156a1", on=foe) and c.landed:
        c.grants_advantage(on=foe, until=When.SAVE_ENDS)


@power(
    "m4156a4",
    level=6,
    usage=Usage.RECHARGE,
    recharge=5,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_ENEMY,
    keywords=[Keyword.POISON],
    attack=Attack(vs=FORT, printed=9),
    damage=Damage("1d12", 4, dtype=DamageType.POISON, kind=LIMITED, half_on_miss=True),
)
def m4156a4(c: Cast) -> None:
    """"Save ends both" is approximated as two independent save-ends holds
    rather than one roll clearing both -- the custom-mod machinery for that
    bundles a numeric modifier with an ongoing burn, not an invisibility."""
    victim = c.target
    if c.strike():
        c.hit()
        if victim is not None:
            c.ongoing(5, DamageType.POISON, on=victim)
            c.invisible(to=victim, on=c.me, until=When.SAVE_ENDS)
    else:
        c.hit(half=True)


@power(
    "m4156a5",
    level=6,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="it is first bloodied",
    on=Trigger(Bloodied, about_me, "it is first bloodied"),
)
def m4156a5(c: Cast) -> None:
    from combat_engine.engine import Powers, use

    known = c.world.get(c.me, Powers)
    if known is None:
        return
    known.restore("m4156a4")
    use(c.world, c.me, "m4156a4")


@power(
    "m4156a6",
    level=6,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(5),
    target=EACH_ENEMY,
    keywords=[Keyword.FEAR],
    attack=Attack(vs=WILL, printed=9),
)
def m4156a6(c: Cast) -> None:
    victim = c.target
    if c.strike():
        held = c.stunned(until=When.EONT)
        if held is not None and victim is not None:
            held.on_end.append(
                lambda v=victim: c.penalty("attack", 2, on=v, until=When.SAVE_ENDS)
            )


@power(
    "m4156a7",
    level=6,
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.POLYMORPH],
    dropped=("c.mode(suspend=)",),
)
def m4156a7(c: Cast) -> None:
    """"Can't attack or fly" while in this form -- the fly half has no
    verb: `c.mode` only ever adds a speed, nothing suspends one already on
    the block. The rest of the form is exact, bounded to this creature's
    next turn rather than the card's own open-ended "until it returns"."""
    me, ref = c.me, c.ref
    held = [
        h
        for h in (
            c.no_basic(on=me, until=When.EONT),
            c.ignores_difficult(on=me, until=When.EONT),
            c.no_provoke(on=me, until=When.EONT),
            c.mode("climb", 6, on=me, until=When.EONT),
        )
        if h is not None
    ]
    c.shift(4)

    def returned() -> None:
        for foe in c.within(2, of=me, side="any"):
            if foe != me:
                c.gains_advantage(lambda _ctx: True, until=When.EONT, on=foe)

    anchor = c.effect(f"{ref} liquid", until=When.EONT, on=me)
    if anchor is not None:
        for h in held:
            anchor.on_end.append(lambda h=h: c.world.effects.end(h, "form ended"))
        anchor.on_end.append(returned)


@power(
    "m4156a8",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m4156a8(c: Cast) -> None:
    _edge_damage(c)


# ==========================================================================
# m5942
# ==========================================================================


@power(
    "m5942a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d6", 2),
)
def m5942a0(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(2)


@power(
    "m5942a1",
    level=6,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=CloseBurst(2),
    target=EACH_OTHER,
    keywords=[Keyword.FIRE, Keyword.FORCE, Keyword.IMPLEMENT],
    attack=Attack(vs=REF, printed=9),
    damage=Damage("2d6", 6, dtype=[DamageType.FIRE, DamageType.FORCE], kind=LIMITED),
    recharge_when=Trigger(PowerUsed, by_power("m5942a2"),
                          "when it uses m5942a2"),
)
def m5942a1(c: Cast) -> None:
    _recharge_when_using(c, "m5942a2")
    if c.strike():
        c.hit()
        c.ongoing(5, DamageType.FIRE)


@power(
    "m5942a2",
    level=6,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE, Keyword.TELEPORTATION],
    recharge_when=Trigger(PowerUsed, by_power("m5942a1"),
                          "when it uses m5942a1"),
)
def m5942a2(c: Cast) -> None:
    _recharge_when_using(c, "m5942a1")
    _splash_adjacent(c, 5, DamageType.FIRE)
    _vanish_until_it_swings(c, When.EONT)
    c.teleport(5)


# ==========================================================================
# m5955
# ==========================================================================


@power(
    "m5955a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d4", 9),
)
def m5955a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m5955a1",
    level=6,
    usage=Usage.RECHARGE,
    recharge=4,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
)
def m5955a1(c: Cast) -> None:
    me = c.me
    _vanish_until_it_swings(c, When.EONT)
    c.shift(3)

    def ambush(ev: Hit) -> None:
        if ev.attacker == me and ev.target is not None:
            c.damage("2d8", on=ev.target, hit=ev)
            c.dazed(on=ev.target, until=When.EONT)

    c.watch(Hit, ambush, until=When.EONT, on=me, once=True, label=f"{c.ref} ambush")


@power(
    "m5955a2",
    level=6,
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=NO_TARGET,
    keywords=[Keyword.ZONE],
)
def m5955a2(c: Cast) -> None:
    from combat_engine.content.monsters.level_02.skirmishers_sa import _aura_holds

    me = c.me
    area = spread({c.here}, 1)
    zone = c.zone(area, blocks_sight=True, until=When.SONT, label=c.ref)

    def blind(who: int) -> Effect | None:
        return None if who == me else c.blinded(on=who, until=When.ENCOUNTER)

    _aura_holds(c, zone, blind)


# ==========================================================================
# m6408
# ==========================================================================


@power(
    "m6408a0",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m6408a0(c: Cast) -> None:
    """"Lightly obscured to creatures outside the aura" is read as this
    creature having concealment against anyone attacking from outside it --
    the combat-relevant half of a sightline rule that otherwise touches
    every pair of squares through the aura, not only this one."""
    c.conceal(
        on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: not c.adjacent(ctx.get("attacker")),
    )


@power(
    "m6408a1",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m6408a1(c: Cast) -> None:
    c.bonus(
        "damage", 0, dice="2d6", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: bool(ctx.get("advantage")),
    )


@power(
    "m6408a2",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("3d6", 8),
)
def m6408a2(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m6408a3",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    attack=Attack(vs=REF, printed=9),
    damage=Damage("2d8", 5, dtype=DamageType.FIRE),
)
def m6408a3(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.ongoing(5, DamageType.FIRE)


@power(
    "m6408a4",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=UpTo(2),
)
def m6408a4(c: Cast) -> None:
    c.basic(on=c.target)


@power(
    "m6408a5",
    level=6,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(3),
    target=EACH_OTHER,
    keywords=[Keyword.FIRE],
    attack=Attack(vs=FORT, printed=9),
    damage=Damage("2d8", 6, dtype=DamageType.FIRE, kind=LIMITED, half_on_miss=True),
    requires=_is_bloodied,
    requires_text="it must be bloodied",
)
def m6408a5(c: Cast) -> None:
    if c.strike():
        c.hit()
        c.push(4)
    else:
        c.hit(half=True)
        c.push(1)


@power(
    "m6408a6",
    level=6,
    usage=Usage.RECHARGE,
    recharge=4,
    action=ActionType.MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE, Keyword.ILLUSION, Keyword.TELEPORTATION],
)
def m6408a6(c: Cast) -> None:
    _splash_adjacent(c, 5, DamageType.FIRE)
    going = c.effect(f"{c.ref} unseen", until=When.SUSTAIN, sustain=STANDARD, on=c.me)
    veil = c.invisible(until=When.ENCOUNTER)
    if going is not None and veil is not None:
        going.on_end.append(lambda: c.end_effect(veil))
    until_its_attack_is_over(c, going, veil, listen=When.ENCOUNTER)
    c.teleport(10)

@power(
    "m6408a7",
    level=6,
    usage=AT_WILL,
    action=REACTION,
    reach=Ranged(20),
    target=NO_TARGET,
    trigger="an enemy within 20 squares hits it with an attack",
    on=Trigger(Hit, targets_me, "an enemy within 20 squares hits it with an attack"),
)
def m6408a7(c: Cast) -> None:
    foe = _triggering_enemy(c)
    if foe is None:
        return
    c.vulnerable(5, None, on=foe, until=When.EONT)
    c.basic(on=foe)


@power(
    "m6408a8",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PSYCHIC],
)
def m6408a8(c: Cast) -> None:
    me = c.me

    def dawn(ev: TurnStart) -> None:
        if ev.actor != me or ev.ghost:
            return
        bad = [e for e in list(c.world.effects.of(me)) if e.conditions or e.ongoing]
        if not bad:
            return
        for e in bad:
            c.world.effects.end(e, "m6408a8")
        c.flat(20, dtype=DamageType.PSYCHIC, on=me)

    c.watch(TurnStart, dawn, until=When.ENCOUNTER, on=me, label=f"{c.ref} purge")


# ==========================================================================
# m6500
# ==========================================================================


@power(
    "m6500a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d6", 7),
)
def m6500a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m6500a1",
    level=6,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d6", 10, kind=LIMITED),
    recharge_when=Trigger(PowerUsed, by_power("m6500a2"),
                          "when it uses m6500a2"),
)
def m6500a1(c: Cast) -> None:
    _recharge_when_using(c, "m6500a2")
    if c.strike():
        c.hit()
        c.weakened(until=When.SAVE_ENDS)


@power(
    "m6500a2",
    level=6,
    usage=Usage.RECHARGE,
    recharge=0,
    action=STANDARD,
    reach=CloseBurst(5),
    target=Target(side="enemy", count=1, label="one creature in the burst"),
    keywords=[Keyword.POLYMORPH, Keyword.TELEPORTATION],
    attack=Attack(vs=WILL, printed=9),
    narrative=("skill:insight",),
    recharge_when=Trigger(PowerUsed, by_power("m6500a1"),
                          "when it uses m6500a1"),
)
def m6500a2(c: Cast) -> None:
    """Assuming the target's likeness is a disguise with no combat reading
    of its own -- the DC 28 Insight check it names is never rolled on a
    board that already knows what stands on it. The position swap is the
    real, mechanical half."""
    _recharge_when_using(c, "m6500a1")
    victim = c.target
    if victim is not None and c.strike(on=victim):
        c.swap(victim)


@power(
    "m6500a3",
    level=6,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.POLYMORPH],
    out_of_combat=True,
)
def m6500a3(c: Cast) -> None:
    """Deliberately inert: a disguise with no combat reading."""


# ==========================================================================
# m6604
# ==========================================================================


@power(
    "m6604a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d6", 8),
)
def m6604a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m6604a1",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=MeleeOrRanged(1, 10),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d4", 8),
)
def m6604a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m6604a2",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=UpTo(2),
    keywords=[Keyword.WEAPON],
)
def m6604a2(c: Cast) -> None:
    c.basic(on=c.target)


@power(
    "m6604a3",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=Target(side="enemy", count=1, max_size=Size.MEDIUM, label="one Medium creature"),
    keywords=[Keyword.ILLUSION, Keyword.POLYMORPH],
)
def m6604a3(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    c.immobilized(on=victim, until=When.EONT)
    c.bonus(
        "damage", 0, dice="4d6", on=c.me, until=When.EONT, once=True,
        when=lambda ctx, v=victim: ctx.get("target") == v,
    )
    held = c.effect(f"{c.ref} disguise", until=When.EONT, on=c.me)
    if held is not None:
        held.victim = victim


@power(
    "m6604a4",
    level=6,
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.POLYMORPH],
    out_of_combat=True,
)
def m6604a4(c: Cast) -> None:
    """Deliberately inert: a disguise with no combat reading."""


@power(
    "m6604a5",
    level=6,
    usage=AT_WILL,
    once_per_round=True,
    action=MINOR,
    reach=CloseBurst(1),
    target=Target(side="enemy", count=1, label="one enemy in the burst"),
    keywords=[Keyword.FEAR],
    attack=Attack(vs=WILL, printed=8),
)
def m6604a5(c: Cast) -> None:
    if c.strike():
        c.push(2)


@power(
    "m6604a6",
    level=6,
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=Target(side="ally", count=2, label="one or two allies in the burst"),
    keywords=[Keyword.CHARM],
    trigger="it is first bloodied",
    on=Trigger(Bloodied, about_me, "it is first bloodied"),
)
def m6604a6(c: Cast) -> None:
    ally = c.target
    if ally is not None:
        c.shift(3, who=ally)
        c.grant_basic(ally)


def _wearing_a_disguise(world: World, eid: int) -> bool:
    from combat_engine.engine.query import adjacent as _adj

    for eff in world.effects.of(eid):
        if eff.label == "m6604a3 disguise":
            victim = getattr(eff, "victim", None)
            return victim is not None and _adj(world, eid, victim)
    return False


@power(
    "m6604a7",
    level=6,
    usage=AT_WILL,
    action=ActionType.OPPORTUNITY,
    reach=PERSONAL,
    target=NO_TARGET,
    requires=_wearing_a_disguise,
    requires_text="it must be adjacent to an enemy affected by its m6604a3",
    trigger="a melee or ranged attack from an enemy unaffected by its m6604a3 targets it",
    on=Trigger(
        Hit, both(targets_me, _physical_hit),
        "a melee or ranged attack from an unaffected enemy targets it",
    ),
)
def m6604a7(c: Cast) -> None:
    for eff in c.world.effects.of(c.me):
        if eff.label == "m6604a3 disguise":
            victim = getattr(eff, "victim", None)
            if victim is not None:
                c.swap(victim)
                c.redirect(to=victim)
            return


# ==========================================================================
# m999
# ==========================================================================


#: The hold m999a4 puts on a rider, read by m999a2 beside its own species
#: test. A label rather than `c.immune`, which only ever takes conditions:
#: m999a2 imposes a defence penalty and poison damage and no condition at
#: all, so there is no `immune to <cond>` key for a gate to hang on.
_BREATH_PROOF = "m999a4 proof"


def _breath_proof(c: Cast, who: int) -> bool:
    """Is this creature exempt from m999a2's effects?

    Two printed sentences, one question. m999a2 says its own kind are
    immune, which is the ref match; m999a4 says the rider it carries is,
    which is the hold. Asked in one place so the blast and the zone's toll
    cannot answer it differently -- they already read two separate copies
    of the species half.
    """
    return _ref_of(c, who) == "m999" or c.lingers_label(_BREATH_PROOF, on=who)


@power(
    "m999a0",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("2d6", 5),
)
def m999a0(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m999a1",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    attack=Attack(vs=AC, printed=11),
    damage=Damage("1d6", 5),
)
def m999a1(c: Cast) -> None:
    if c.strike():
        c.hit()


@power(
    "m999a2",
    level=6,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(4),
    target=EACH_OTHER,
    keywords=[Keyword.POISON, Keyword.ZONE],
    attack=Attack(vs=FORT, printed=9),
    damage=Damage("2d6", 3, dtype=DamageType.POISON, kind=LIMITED),
)
def m999a2(c: Cast) -> None:
    """The brief's "<m999> are immune" names this creature's own species;
    written here as a ref match instead of the word, per the report. The
    rider m999a4 exempts is asked through `_breath_proof` beside it."""
    me = c.me
    victim = c.target
    if c.strike():
        c.hit()
        if victim is not None and not _breath_proof(c, victim):
            for defence in (AC, FORT, REF, WILL):
                c.penalty(defence, 2, on=victim, until=When.EONT)
    if c.first:
        area = spread({c.here}, 4)
        zone = c.zone(area, blocks_sight=True, until=When.ENCOUNTER, label=c.ref)

        def toll(ev: TurnStart) -> None:
            if ev.ghost or _breath_proof(c, ev.actor):
                return
            if ev.actor in c.world.zones.occupants(zone):
                c.flat(5, dtype=DamageType.POISON, on=ev.actor)

        c.watch(TurnStart, toll, until=When.ENCOUNTER, on=me, label=f"{c.ref} haze")


@power(
    "m999a3",
    level=6,
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    is_charge=True,
)
def m999a3(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    if not c.charge_at(victim, "m999a1"):
        return
    c.use_power("m999a1", on=victim)
    c.shift(1)


@power(
    "m999a4",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m999a4(c: Cast) -> None:
    """The resist half is exact, and so is the exemption now.

    "Immune to the effects of any m999's m999a2" is not `c.immune`: that
    verb takes conditions and reads an `immune to <cond>` key, and m999a2
    imposes a defence penalty and poison damage and no condition at all,
    so there is nothing for it to refuse. m999a2 already answers the
    identical printed sentence about its own kind by testing who the
    creature is before it lays the penalty, so the rider is handed a hold
    that same test reads -- `_breath_proof`, one question for the blast and
    for the zone's toll alike. The exemption covers exactly what that test
    already governs.

    `_ridden_by`'s gate is re-checked on every one of this creature's own
    turns rather than declared as `requires=`: this is an `action=NONE`
    trait, armed once at the start of the fight, and a Requirement false
    then would be refused for the rest of it even once a rider mounts up
    mid-fight."""
    me = c.me

    def dawn(ev: TurnStart) -> None:
        if ev.actor != me or ev.ghost:
            return
        rider = c.rider()
        if rider is not None and _ridden_by(6)(c.world, me):
            c.resist(5, DamageType.POISON, on=rider, until=When.ENCOUNTER)
            if not c.lingers_label(_BREATH_PROOF, on=rider):
                c.effect(_BREATH_PROOF, on=rider, until=When.ENCOUNTER)

    c.watch(TurnStart, dawn, until=When.ENCOUNTER, on=me, label=f"{c.ref} saddle")


@power(
    "m999a5",
    level=6,
    usage=AT_WILL,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def m999a5(c: Cast) -> None:
    c.bonus(
        "damage", 0, dice="1d6", on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: bool(ctx.get("advantage")) and _melee_only(ctx),
    )
