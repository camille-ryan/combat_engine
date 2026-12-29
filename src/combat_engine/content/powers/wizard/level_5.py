"""Wizard, level 5: the daily attacks.

Three of the four leave something on the board -- a conjuration and two
zones -- and all three of those are built from `c.area()`, which reads the
aim point off the `Cast`. The caveat in `level_1.py` still holds: a caller
that lets the engine pick the aim gets a burst centred near the caster.

`c.hazard` cannot say "blocks line of sight", so the obscuring zone is made
with `c.zone(..., blocks_sight=True)` and given its teeth separately with
`c.burns` -- the two halves `c.hazard` is.

The rows printed in the later books follow. Three things recur in them:

* **Teeth that are not `c.burns`.** That method is "enters, or starts its
  turn there, once per turn". A row printing "enters or **ends** its turn
  there", or one biting enemies only, writes the latch out and hangs the
  listeners on the zone's own effect.
* **A secondary attack on a different line.** `c.strike` rolls the header's
  one attack, so a secondary against another defence goes through
  `c.attack(c.int_, <defence>)`.
* **The four summoning rows of this level.** Three are written on
  `Summon` in the header and `c.summon_inline` in the body; each prints a
  command spent on a later standard action, and nothing offers one, so
  the header declares the line and the body cannot spend it. The fourth
  is absent -- see the report.

`p10071`'s printed Requirement is a staff, and the wizard build carries no
weapon at all, so the row is refused on this board for a reason that says
nothing about the row.
"""

from __future__ import annotations

from combat_engine.content.powers.druid.summons import close_on
from combat_engine.content.powers.wizard.level_1_d import (
    _at_will_or_basic,
    _commands_on_opportunity,
    _reach_is,
)
from combat_engine.engine import (
    AT_WILL,
    DAILY,
    EACH_CREATURE,
    EACH_ENEMY,
    FORT,
    INT,
    INTERRUPT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    REF,
    STANDARD,
    WILL,
    AreaBurst,
    Attack,
    AttackDeclared,
    AttackRolled,
    Cast,
    Condition,
    ConditionApplied,
    Damage,
    DamageApplied,
    DamageType,
    Gear,
    Hit,
    Keyword,
    Melee,
    MoveEnd,
    Ranged,
    Relation,
    Summon,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    World,
    enemy_within,
    get,
    power,
    spread,
)
from combat_engine.engine.components import Conjuration, Powers
from combat_engine.engine.events import (
    Dropped,
    OpportunityWindow,
    RelationSet,
    ZoneEntered,
)
from combat_engine.engine.query import alive, has_combat_advantage, nearest_creature
from combat_engine.engine.types import Light, Size
from combat_engine.engine.zones import Zone

ARCANE_IMPLEMENT = [Keyword.ARCANE, Keyword.IMPLEMENT]


# ==========================================================================
# Intrinsic Nature -- `#1728`
# ==========================================================================
#
# **`Summon.instinctive` is the slot and `turns._uncommanded` is the
# trigger.** `#1728` measured that the word *intrinsic* appears nowhere in
# the tree and read that as the mechanism being absent. It is not: that
# function runs at the owner's turn end for every `Companion` whose
# `commanded` is not this round, and calls `Cast.instinctive` -- which is
# the printed condition word for word, *"if you haven't given it any
# commands by the end of your turn"*. So the clause wanted a body and not
# a facility.
#
# **The slot is free on all six of these rows**, measured: each prints
# `Intrinsic Nature` and **none** prints an `Instinctive Effect`, so there
# is nothing here to collide with. A block printing both would need the
# two told apart, and none of these does.
#
# **`nearest_creature` and not `nearest_enemy`**, because four of the six
# say *creature* -- the summoner's own allies are creatures, and the
# narrower reader would have made these politely avoid them. That reader's
# own docstring is about exactly this family. The two that say *enemy* use
# `c.within(side="enemy")`, and `p11843` prints both in one clause.
#
# **Defined above the headers that name them**, because `instinctive=` is
# evaluated when the decorator runs: the first draft put the whole block at
# the end of the file and every one of the six raised `F821` at import.


def _p11842_nature(c: Cast, who: int) -> None:
    """"It attacks an adjacent enemy that grants it combat advantage. If it
    can't do that, it turns invisible and moves its speed to a square
    adjacent to an enemy. In addition, you grant combat advantage to all
    enemies until the end of your next turn."

    **The gate is the CREATURE's advantage, not the summoner's.**
    `has_combat_advantage(world, who, foe)` asks it of the thing swinging;
    `c.advantage` would ask it of the caster, who is not swinging.

    **`to="enemies"` and not `to="team"`**, which is the printed direction:
    the summoner takes the drawback and *its* enemies gain.
    `c.grants_advantage`'s own note records rows written `to="team"` for
    want of that word, handing the benefit to their own side.
    """
    able = [f for f in c.within(1, of=who, side="enemy")
            if has_combat_advantage(c.world, who, f)]
    if not (able and c.command(who, on=able[0])):
        c.invisible(on=who, until=When.SONT)
        close_on(c, who)
    c.grants_advantage(on=c.me, to="enemies", until=When.EONT)



def _p11843_nature(c: Cast, who: int) -> None:
    """"It attacks an adjacent creature or charges the nearest creature it
    can charge and makes its listed attack in place of a melee basic
    attack. Otherwise, it moves its speed toward the nearest enemy. In
    addition, you are slowed until the end of your next turn."

    **The two halves narrow differently and the card says so**: it attacks
    or charges the nearest *creature*, and when it can do neither it walks
    toward the nearest *enemy*. Two readers, because one of them would have
    erased a distinction the printed line draws.
    """
    near = nearest_creature(c.world, of=who)
    beside = [f for f in near if f in c.within(1, of=who)]
    if (not (beside and c.command(who, on=beside[0]))
            and not (near and c.command(who, on=near[0], charge=True))):
        close_on(c, who)
    c.slowed(on=c.me, until=When.EONT)



def _staff(world: World, eid: int) -> bool:
    gear = world.get(eid, Gear)
    main = gear.main if gear else None
    return bool(main and ("staff" in main.properties or main.group == "staff"))


@power(
    "p1195",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20),
    # "One creature adjacent to the hand" -- the hand is placed next to
    # whoever was picked, which is the same thing said from the other end.
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD, Keyword.CONJURATION, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p1195(c: Cast) -> None:
    """The hand occupies a square, swings with its maker's numbers from its
    own position, and is walked six squares with a move action -- all of
    which `c.conjure` is.

    The grab is the caster's rather than the hand's. A conjuration holds no
    relations of its own, and the printed escape line already rolls against
    the caster's defences, so this is where the clause was pointing anyway.

    Two clauses have no vocabulary and are left off rather than guessed at:
    that commanding it again is barred while it has hold of somebody, and
    that the caster may let go as a free action.
    """
    if not c.first:
        return
    victim = c.target
    room = [
        sq
        for sq in sorted(spread({c.there}, 1) - {c.there})
        if c.world.grid.passable(sq) and c.world.grid.occupant(sq) is None
    ]
    hand = c.conjure(
        c.choose(room, "where the hand stands"),
        label="p1195",
        until=When.SUSTAIN,
        sustain=MINOR,
        speed=6,
    )
    if not hand:
        return
    # It appears swinging.
    if victim is not None and c.strike(from_=hand):
        c.damage("2d8", c.int_mod, dtype=DamageType.COLD)
        c.grab()

    def squeeze() -> None:
        for caught in c.world.relations.targets(Relation.GRABBED_BY, c.me):
            c.damage("1d8", c.int_mod, dtype=DamageType.COLD, on=caught)

    conj = c.world.get(hand, Conjuration)
    c.on_sustain(c.world.effects.live.get(conj.effect) if conj else None, squeeze)


@power(
    "p1553",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(3, within=20),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p1553(c: Cast) -> None:
    if c.strike():
        c.damage("4d6", c.int_mod, dtype=DamageType.FIRE)
    else:
        c.half_damage("4d6", c.int_mod, dtype=DamageType.FIRE)


@power(
    "p259",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(2, within=20),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.ZONE],
    attack=Attack(INT, vs=REF),
)
def p259(c: Cast) -> None:
    """No damage anywhere on the row: the hit line is the condition, and the
    ground it leaves behind keeps applying the same one.

    A creature already held is not held twice -- stacking a second save-ends
    copy on every step it finishes in the mud would need two saves to undo
    one effect, and the printed line reads as one condition, reapplied. Both
    conditions count for that, not only the one this use lays.

    **`i1461x1` is written here**, which is `#550`'s arrangement: the
    property swaps the *zone* clause alone -- restrained rather than
    immobilized for a creature that ends its move in it -- and leaves the
    hit line above as printed. `c.credit` so the harder condition is the
    property's doing and not this row's.

    **`c.feat` is the reader, and it is not a misuse.** That verb asks
    whether a ref is in `Powers.known`, and `equipment.equip` is what puts
    an item's rows there -- so for an item property it answers "is this
    item equipped on the caster", which is as close as the engine gets to
    the printed "through this tome": `equipment._base_for` only binds an
    implement item to an implement that was **in hand**. It is also the
    one spelling `lint.py` accepts as the reader behind this row's
    `implemented_in=` pointer (`#553`).

    The looseness, said rather than hidden: stowing the tome mid-fight does
    not take the row back out of `Powers.known`, so the swap would outlive
    the hand. `c.held(what="magic")` plus `Weapon.item` is the narrower
    question and would answer that one; it is the same answer for every
    character `chargen` builds, since `item=` is set nowhere but `equip`.

    Read once, in the body, because "through this tome" is a fact about the
    use and not about each later move.
    """
    # **And through that tome**, which is the other half of the printed
    # clause and was missing. `#1600`: `i1461x1` says *"when you use the
    # p259 power **through this tome**, any creature that ends its move
    # in the zone of webs is restrained instead of immobilized"*, and
    # holding the tome was the whole test -- so a wizard with the tome
    # in a pack and a staff in hand still restrained.
    #
    # `c.through_implement` is the **cast-time** reader, which is what
    # this clause needs and the other two gates cannot give: the choice
    # of condition is made here, while the zone is laid, so by the time
    # an attack context or a `Hit` exists the decision is over.
    tome = c.feat("i1461x1") and c.through_implement("i1461")
    if c.strike():
        c.immobilized(until=When.SAVE_ENDS)
    if not c.first:
        return
    area = c.area()
    if not area:
        return
    c.zone(area, label="p259", until=When.ENCOUNTER, difficult=True)

    def caught(ev: MoveEnd) -> None:
        if ev.actor not in c.in_squares(area):
            return
        if c.is_(Condition.IMMOBILIZED, on=ev.actor) or c.is_(
            Condition.RESTRAINED, on=ev.actor
        ):
            return
        if tome:
            with c.credit("i1461x1"):
                c.condition(Condition.RESTRAINED, until=When.SAVE_ENDS, on=ev.actor)
        else:
            c.immobilized(until=When.SAVE_ENDS, on=ev.actor)

    c.watch(MoveEnd, caught, until=When.ENCOUNTER, label="p259")


@power(
    "p67",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(2, within=20),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.POISON, Keyword.ZONE],
    attack=Attack(INT, vs=FORT),
)
def p67(c: Cast) -> None:
    """"Heavily obscured" is line of sight, which is a zone's business and
    not a hazard's, so the cloud and its teeth are built in two steps.
    """
    if c.strike():
        c.damage("1d10", c.int_mod, dtype=DamageType.POISON)
    if not c.first:
        return
    area = c.area()
    if not area:
        return
    cloud = c.zone(area, label="p67", until=When.SUSTAIN, sustain=MINOR, obscured=Light.DARK)
    c.grant_action("move_zone", MOVE, squares_=6, on=c.me, until=When.ENCOUNTER)
    c.burns(cloud, 5 + c.int_mod, DamageType.POISON)


@power(
    "p10071",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=INTERRUPT,
    reach=Melee(2),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.THUNDER, Keyword.EVOCATION],
    attack=Attack(INT, vs=FORT),
    requires=_staff,
    requires_text="needs a staff in hand",
    trigger="an enemy moves to within 2 squares of you",
    on=Trigger(
        MoveEnd,
        when=enemy_within(2),
        text="an enemy moves to within 2 squares of you",
    ),
)
def p10071(c: Cast) -> None:
    """The shove is an Effect line and happens either way. The trigger is read
    off the finished move rather than the start of it: `MoveStart` fires before
    a step has been taken, so nothing is within two squares yet."""
    if c.strike():
        c.damage("2d6", c.int_mod, dtype=DamageType.THUNDER)
        c.condition(Condition.DEAFENED, Condition.DAZED, until=When.EONT)
    else:
        c.half_damage("2d6", c.int_mod, dtype=DamageType.THUNDER)
        c.condition(Condition.DEAFENED, until=When.EONT)
    c.push(5)


@power(
    "p11034",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(3, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.AREA, Keyword.LIGHTNING, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p11034(c: Cast) -> None:
    """The primary rolls Fortitude and the secondary Reflex, so only one of
    them can be the header's line; the secondary is the one that deals the
    damage and a policy should be able to read it, so it is the header's and
    the sliding half goes through `c.attack`.

    The secondary waits until the burst has finished shoving everybody about,
    which is the printed order.
    """
    if c.attack(c.int_, FORT):
        c.slide(2)
    if not c.last:
        return
    foes = sorted(x for x in c.targets if x in c.enemies())
    mark = c.choose(foes, f"{c.ref}: where the bolt lands") if foes else None
    if mark is None:
        return
    for who in sorted(c.within(1, of=mark)):
        if c.strike(on=who):
            c.damage("2d8", c.int_mod, dtype=DamageType.LIGHTNING, on=who)
        else:
            c.half_damage("2d8", c.int_mod, dtype=DamageType.LIGHTNING, on=who)


@power(
    "p12744",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.CHARM, Keyword.ENCHANTMENT],
    attack=Attack(INT, vs=WILL),
)
def p12744(c: Cast) -> None:
    """"This effect also ends if the target is attacked" is a watch hung on the
    hold itself, so one thing ends both. The Aftereffect follows the hold going,
    whichever way it went -- which is what `on_end` is, and is why a target
    shaken awake early still swings.
    """
    victim = c.target
    if victim is None:
        return
    landed = c.strike()
    held = c.stunned(until=When.SONT) if landed else c.dazed(until=When.EONT)
    if held is None:
        return

    if landed:

        def afterwards() -> None:
            foes = sorted(x for x in c.enemies() if x != victim)
            mark = c.choose(foes, f"{c.ref}: who the target swings at") if foes else None
            if mark is not None:
                c.grant_attack(victim, on=mark)

        held.on_end.append(afterwards)

    def struck(ev: AttackDeclared) -> None:
        if ev.target == victim and not held.ended:
            c.world.effects.end(held, "the target was attacked")

    held.subs.append(c.world.bus.on(AttackDeclared, struck, owner=c.me))


@power(
    "p14551",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.POLYMORPH, Keyword.TRANSMUTATION],
    attack=Attack(INT, vs=FORT),
)
def p14551(c: Cast) -> None:
    """A daze, and moving and shifting are the only actions left, which is
    `c.only_action`. It goes when the shape does. The equipment coming with
    it is fiction the board has no use for.
    Any damage at all ends it, which is a watch hung on the same hold.
    """
    victim = c.target
    if victim is None:
        return
    until = When.SAVE_ENDS if c.strike() else When.EOTNT
    held = c.form(on=victim, conditions=(Condition.DAZED, Condition.SHAPED), until=until,
                  revert=None, size=Size.TINY)
    if held is None:
        return
    only = c.only_action("move", "shift", on=victim)
    if only is not None:
        held.on_end.append(lambda: c.world.effects.end(only, "the shape ended"))

    def hurt(ev: DamageApplied) -> None:
        if ev.target == victim and ev.amount > 0 and not held.ended:
            c.world.effects.end(held, "the shape was broken")

    held.subs.append(c.world.bus.on(DamageApplied, hurt, owner=c.me))


@power(
    "p14552",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.POLYMORPH, Keyword.TRANSMUTATION],
    attack=Attack(INT, vs=FORT),
)
def p14552(c: Cast) -> None:
    """"Must make an opportunity attack" is the engine making the swing: the
    window is opened by whoever walks off and nothing in the engine ever
    decides what goes in one, so the compulsion is a listener that grants the
    attack when the window opens against this creature.
    """
    victim = c.target
    if victim is None:
        return
    landed = c.strike()
    if landed:
        c.damage("2d8", c.int_mod)
    else:
        c.half_damage("2d8", c.int_mod)
    held = c.effect(
        f"{c.ref} savagery", until=When.SAVE_ENDS if landed else When.EONT
    )
    if held is None:
        return

    def lash(ev: OpportunityWindow) -> None:
        if ev.actor == victim:
            c.grant_attack(victim, on=ev.provoker)

    held.subs.append(c.world.bus.on(OpportunityWindow, lash, owner=c.me))
    if not landed:
        return

    def dusk(ev: TurnEnd) -> None:
        if ev.ghost or ev.actor == victim:
            return
        if c.adjacent_to(victim, ev.actor):
            c.flat(5 + c.int_mod, on=ev.actor, from_attack=False)

    held.subs.append(c.world.bus.on(TurnEnd, dusk, owner=c.me))


@power(
    "p16280",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=Target("any", 1, label="You or one ally"),
    keywords=[Keyword.ARCANE, Keyword.FIRE, Keyword.EVOCATION],
)
def p16280(c: Cast) -> None:
    """The aura follows whoever it was hung on, which is what `c.aura(on=)` is
    for. Its bite is entering or **ending** a turn there, which is not the
    sentence `c.burns` carries, so the once-per-turn latch is written out.

    The partial concealment is laid on the target beside the fire resist.
    "Until the target dismisses it as a minor action" is the clause left
    with nowhere to go. #860.
    """
    who = c.target
    if who is None:
        return
    ring = c.aura(1, label=c.ref, until=When.ENCOUNTER, on=who)
    c.conceal(on=who, until=When.ENCOUNTER)
    c.resist(10, DamageType.FIRE, until=When.ENCOUNTER, on=who)
    struck: dict[int, int] = {}

    def bite(victim: int) -> None:
        if struck.get(victim) == c.world.round or victim not in c.enemies():
            return
        struck[victim] = c.world.round
        c.flat(c.int_mod, dtype=DamageType.FIRE, on=victim, from_attack=False)

    def walked_in(ev: ZoneEntered) -> None:
        if ev.zone == ring:
            bite(ev.actor)

    def dusk(ev: TurnEnd) -> None:
        if not ev.ghost and ev.actor in c.world.zones.occupants(ring):
            bite(ev.actor)

    held = c.world.get(ring, Zone)
    if held is not None and held.effect is not None:
        held.effect.subs.extend(
            [
                c.world.bus.on(ZoneEntered, walked_in),
                c.world.bus.on(TurnEnd, dusk),
            ]
        )


@power(
    "p16281",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p16281(c: Cast) -> None:
    """The secondary is its own block, `p16281b`: a burst 2 on the primary
    rolling Fortitude where this one rolled Reflex. It is an Effect line, so
    it happens whether the first blow landed or not."""
    primary = c.target
    if primary is None:
        return
    if c.strike():
        c.damage("2d8", c.int_mod, dtype=DamageType.COLD)
        c.immobilized(until=When.SAVE_ENDS)
    else:
        c.half_damage("2d8", c.int_mod, dtype=DamageType.COLD)
    c.use_power("p16281b", on=primary, spend=False)


@power(
    "p192",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(1, within=10),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.AREA, Keyword.ACID, Keyword.ZONE, Keyword.EVOCATION],
    attack=Attack(INT, vs=FORT),
)
def p192(c: Cast) -> None:
    """Falling prone inside the slime is a `ConditionApplied`, which names its
    subject `target` rather than `actor` -- `about_me` would be false forever
    on it."""
    if c.strike():
        c.damage("3d6", c.int_mod, dtype=DamageType.ACID)
    else:
        c.half_damage("3d6", c.int_mod, dtype=DamageType.ACID)
    if not c.first:
        return
    area = c.area()
    if not area:
        return
    zone = c.hazard(
        area, 5, DamageType.ACID, label=c.ref, until=When.SUSTAIN,
        sustain=MINOR, difficult=True,
    )

    def stumbled(ev: ConditionApplied) -> None:
        if ev.condition is not Condition.PRONE:
            return
        if ev.target in c.world.zones.occupants(zone):
            c.flat(5, dtype=DamageType.ACID, on=ev.target)

    held = c.world.get(zone, Zone)
    if held is not None and held.effect is not None:
        held.effect.subs.append(c.world.bus.on(ConditionApplied, stumbled))


@power(
    "p2375",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(1, within=20),
    target=EACH_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.AREA, Keyword.RADIANT, Keyword.EVOCATION],
    attack=Attack(INT, vs=REF),
)
def p2375(c: Cast) -> None:
    """"Gains no benefit from invisibility, nor can it become hidden" is the
    `HIDDEN_FROM` relations it is the hidden end of: cleared, and then kept
    clear -- a fresh one is undone as it is set.

    **And the concealment third is `c.no_cover(partial=True)`**, which this
    row said had no state in the engine. It does: `c.conceal` writes it,
    `query.concealment_of` reads it, and `c.no_cover` is the printed
    "gains no benefit from". #860.
    """
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage("1d10", c.int_mod, dtype=DamageType.RADIANT)
        c.blinded(until=When.EONT)
    c.no_cover(on=victim, until=When.SAVE_ENDS, partial=True)
    held = c.effect(f"{c.ref} exposed", until=When.SAVE_ENDS)
    if held is None:
        return
    c.world.relations.clear_source(Relation.HIDDEN_FROM, victim, c.ref)

    def spotted(ev: RelationSet) -> None:
        if ev.kind_ is Relation.HIDDEN_FROM and ev.source == victim:
            c.world.relations.clear(Relation.HIDDEN_FROM, victim, ev.target, c.ref)

    held.subs.append(c.world.bus.on(RelationSet, spotted, owner=c.me))


@power(
    "p3219",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC, Keyword.ILLUSION],
    attack=Attack(INT, vs=WILL),
)
def p3219(c: Cast) -> None:
    """The burn and the opening ride one effect and one saving throw, which is
    what "save ends both" means. The printed deletion takes out "you and", so
    the advantage is the allies' and not the caster's."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage("2d10", c.int_mod, dtype=DamageType.PSYCHIC)
    c.world.effects.apply(
        victim,
        c.me,
        When.SAVE_ENDS,
        label=c.ref,
        ongoing=(5, DamageType.PSYCHIC),
        relations=[(Relation.GRANTS_CA_TO, victim, a) for a in c.allies()],
    )


@power(
    "p4074",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(5, within=10),
    target=EACH_ENEMY,
    keywords=[*ARCANE_IMPLEMENT, Keyword.AREA, Keyword.ILLUSION, Keyword.ZONE],
    attack=Attack(INT, vs=WILL),
)
def p4074(c: Cast) -> None:
    """The zone is the origin square alone and the pull is toward it. The
    second printed stanza -- the same pull made again -- is `p4074b` now, a
    minor action of its own gated on this zone standing, so sustaining does
    only what sustaining does.
    """
    heart = c.origin or c.here
    if c.first:
        c.zone({heart}, label=c.ref, until=When.SUSTAIN, sustain=MINOR)
    victim = c.target
    if victim is None or not c.strike():
        return
    c.pull(4, anchor=heart)
    if victim in c.in_squares(spread({heart}, 1)):
        c.immobilized(until=When.SAVE_ENDS)


@power(
    "p6958",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(2, within=20),
    target=EACH_ENEMY,
    keywords=[*ARCANE_IMPLEMENT, Keyword.AREA, Keyword.NECROTIC, Keyword.ZONE, Keyword.NECROMANCY],
    attack=Attack(INT, vs=REF),
)
def p6958(c: Cast) -> None:
    """The miss line deals the same damage as the hit, not half: what the roll
    is actually for is the daze. The zone bites enemies only, which is not what
    `c.burns` says, so the latch is written out here.
    """
    if c.strike():
        c.damage("1d10", c.int_mod, dtype=DamageType.NECROTIC)
        c.dazed(until=When.EONT)
    else:
        c.damage("1d10", c.int_mod, dtype=DamageType.NECROTIC)
    if not c.first:
        return
    area = c.area()
    if not area:
        return
    zone = c.zone(area, label=c.ref, until=When.ENCOUNTER)
    struck: dict[int, int] = {}

    def bite(victim: int) -> None:
        if struck.get(victim) == c.world.round or victim not in c.enemies():
            return
        struck[victim] = c.world.round
        c.flat(5, dtype=DamageType.NECROTIC, on=victim)

    def walked_in(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            bite(ev.actor)

    def dawn(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor in c.world.zones.occupants(zone):
            bite(ev.actor)

    held = c.world.get(zone, Zone)
    if held is not None and held.effect is not None:
        held.effect.subs.extend(
            [
                c.world.bus.on(ZoneEntered, walked_in),
                c.world.bus.on(TurnStart, dawn),
            ]
        )


@power(
    "p11842",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[*ARCANE_IMPLEMENT, Keyword.POISON, Keyword.SUMMONING],
    summon=Summon(
        instinctive=_p11842_nature,
        speed=4, modes=("fly",),
        attack=Attack(INT, vs=REF), damage=Damage("1d8", "int"),
        commands=((STANDARD, "p11842c1"),),
    ),
)
def p11842(c: Cast) -> None:
    """**The command is a row now and both riders are written.** The
    ongoing poison and the imp turning invisible are body code, which is
    exactly why a bundle of fields on `Summon` could never have said them
    -- `dsl.Summon.commands` names a row instead and content writes the
    clause the way it writes every other. #1360.

    **Hover is not a dropped clause and this used to say it was.**
    `falling.AIRBORNE` holds `"fly"`, and `falling.ground` returns early for
    anything airborne -- *"a flyer is not settled; it is where it means to
    be"* -- so a creature declaring `modes=("fly",)` already stays up and
    hovering adds nothing to it. `c.hover` exists and is for the other case,
    a creature that does **not** fly being levitated. Same reading
    `m3023a6` records: a printed qualifier on the mode, with no altitude for
    the engine to track.

    **And the symbiosis is gated on the imp now.** The old note admitted it
    was not, which was a real gap and a two-word one: `made` is in scope and
    `alive(c.world, ...)` is the tree's idiom for asking.
    """
    made = c.summon_inline(get(c.ref).summon, at=c.origin)
    if made:
        c.resist(5, DamageType.FIRE, on=made)

    def symbiosis(ev: Hit) -> None:
        if made is None or not alive(c.world, made):
            return
        if ev.attacker == c.me and c.had_advantage(ev):
            c.damage("1d6", dtype=DamageType.POISON, on=ev.target, hit=ev)

    c.watch(Hit, symbiosis, until=When.ENCOUNTER, label=f"{c.ref} symbiosis")


@power(
    "p11843",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE, Keyword.SUMMONING],
    summon=Summon(
        instinctive=_p11843_nature,
        speed=4, attack=Attack(INT, vs=REF),
        damage=Damage("1d10", "int", dtype=DamageType.FIRE),
    ),
)
def p11843(c: Cast) -> None:
    """Speed 8 while charging is a second speed there is nowhere to put, and
    the ongoing fire and the slow are riders on a command nothing offers.
    The move-action shift the symbiosis grants is an action the caster
    gains, and no header field or `Cast` method adds one.
    """
    made = c.summon_inline(get(c.ref).summon, at=c.origin)
    if made:
        c.resist(5, DamageType.FIRE, on=made)

    def symbiosis(ev: Hit) -> None:
        if ev.attacker == c.me and _at_will_or_basic(ev.power):
            c.cannot_shift(on=ev.target, until=When.EOTNT)

    c.watch(Hit, symbiosis, until=When.ENCOUNTER, label=f"{c.ref} symbiosis")


@power(
    "p4078",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[*ARCANE_IMPLEMENT, Keyword.SUMMONING],
    summon=Summon(speed=6, attack=Attack(INT, vs=REF), damage=Damage("2d6", "int")),
)
def p4078(c: Cast) -> None:
    """One `Summon` carries one attack line, so the header holds the standard
    action's 2d6 and the opportunity attack rolls that rather than its own
    1d8. The standard command has no door; both opportunity clauses do.
    """
    made = c.summon_inline(get(c.ref).summon, at=c.origin)
    if not made:
        return
    _commands_on_opportunity(c, made)

    answered: dict[int, int] = {}

    def retort(ev: AttackRolled) -> None:
        if ev.target == made or not _reach_is(ev.power, "melee"):
            return
        if not c.adjacent_to(made, ev.attacker) or ev.attacker not in c.enemies():
            return
        if answered.get(ev.attacker) == c.world.round:
            return
        answered[ev.attacker] = c.world.round
        c.command(made, on=ev.attacker)

    c.watch(AttackRolled, retort, until=When.ENCOUNTER, label=f"{c.ref} maw retort")


@power(
    "p13984",
    level=5,
    cls="wizard",
    usage=DAILY,
    action=MINOR,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.SHADOW, Keyword.SUMMONING],
)
def p13984(c: Cast) -> None:
    """Summons one of two creatures, decided by which school benefit the
    character took.

    **Camille's ruling, 2026-10-21, and it is the whole of what was
    blocked**: `cf:wizard-mage-f4s4` summons `x10_28` and
    `cf:wizard-mage-f4s3` summons `x10_27`. `x10_29` *"should become
    available at level 19"*, so it is not this row's and not this tier's.

    **Two earlier markers on this row were both wrong, and the second was
    mine.** The first said the feature the summon reads off is not in the
    tree -- all seven `cf:wizard-mage-f4*` rows are declared (#581, #584,
    #585). The second said the source prints no stat block and named
    `spec.summon_block()`; the blocks are in the `associate` table and in
    `game.db`, which is the blind spot that kept `p16476`'s marker alive
    through #459.

    **What was genuinely missing was the association, and reading the
    errata line is what got it wrong.** The card names no creature; its
    update note names two, and I took those for "the two it can summon".
    They are the two that *changed in that update* -- one of which belongs
    to a level-19 power. So the errata line is not a cast list, and the
    only association anywhere was the ruling above.

    `Powers.all` on the caster rather than `c.knows`, which is the near
    miss and is wrong here: it scans every creature on the board and
    returns whoever holds the row, so on a board with a second wizard it
    answers about them. `i3036p1` reads its own gate the same way.

    **Only the `f4` tier is asked, and that is not an omission.** The
    second school's Expert tier carries `f5s0`-`f5s2` and no more, so
    there is no necromancy or nethermancy secondary to hold -- the
    compendium prints three, which `features/arcanist.py` records as the
    page's own pattern rather than a truncation.

    The surge the drop costs and the minor action to dismiss are
    `p16026`'s arrangement, which prints the same two sentences: one
    watch, with `c.endable` hanging the dismissal on the same hold so
    dismissing it also retires the clause about it falling. Placed with no
    square, so a passable empty one is picked -- the printed "an
    unoccupied space".
    """
    me = c.me
    known = c.world.get(me, Powers)
    held = set(known.all) if known is not None else set()
    if "cf:wizard-mage-f4s3" in held:
        which = "x10_27"
    elif "cf:wizard-mage-f4s4" in held:
        which = "x10_28"
    else:
        return
    made = c.summon(which, after=me)
    if not made:
        return

    def fell(ev: Dropped) -> None:
        if ev.actor == made and not c.spend_surge(on=me):
            c.flat(c.surge_value(of=me), on=me)

    watching = c.watch(Dropped, fell, until=When.ENCOUNTER)
    c.endable(watching, MINOR, then=lambda: c.world.despawn(made))


@power(
    "p11842c1",
    level=5,
    # **`cls=""`, and this is load-bearing rather than tidiness.** A
    # command row declared with its class joins that class's power pool:
    # the nine declared here are `AT_WILL` at a character level, so with a
    # class on them they shifted the invoker draw and `f1491` -- which
    # triggers on an invoker class feature -- went from firing to UNUSED on
    # the wide sweep at `d2899ec7`. They are never dealt (measured: no
    # command ref reaches a dealt hand), so the cost was the *draw moving*,
    # not a bad card being offered. A summon's command is not a power a
    # character can take, so it belongs to no class.
    cls="",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.POISON],
    attack=Attack(INT, vs=REF),
)
def p11842c1(c: Cast) -> None:
    """*"Standard Action: Melee 1; targets one creature; Intelligence vs.
    Reflex; 1d8 + Intelligence modifier damage, and ongoing 5 poison damage
    (save ends). The imp becomes invisible until the start of your next
    turn."*

    Two riders, and they land on different creatures: the poison on the
    target, the invisibility on **the imp** -- which is `c.me` here,
    because this row is used *by* the imp. That is the pair no fixed field
    on `Summon` could have carried, and the reason a command is a row.

    **The invisibility is not inside the hit.** The card puts it in its own
    sentence after the Hit line, so the imp vanishes whether or not the
    swing landed -- reading it as part of the hit would have made a miss
    cost the imp its concealment.

    "Until the start of your next turn" is the **summoner's** next turn and
    `When.SONT` is read of the effect's owner, so the hold goes on the imp
    with the summoner as its source -- which `c.invisible(on=c.me)` does,
    since the cast's `me` is the imp and its source is the row's caster.
    """
    victim = c.target
    if c.strike():
        c.damage("1d8", c.int_mod)
        c.condition(until=When.SAVE_ENDS, on=victim,
                    ongoing=(5, DamageType.POISON))
    c.invisible(on=c.me, until=When.SONT)
