"""Warlock, level 3: the encounter attacks.

The first four each print a pact line -- Infernal, Fey or Star -- adding the
caster's Intelligence modifier to something. The class carries two legs,
`infernal` and `fey`, so those two are asked for with `c.build`; a star,
dark, vestige, sorcerer-king or gloom rider has nothing to ask and the base
number stands, named in a comment rather than guessed at.

The rows from the later books follow, in their own order. Two recurring
readings, both settled in `level_1_b.py`: a line printing two damage types
at once is one amount and one `dtype`, and "reroll your own attack roll" is
written as one more swing, since `c.reroll_attack` reads the roll off
`c.trigger` and a row fired as an action is handed none.
"""

from __future__ import annotations

from combat_engine.content.features.warlock import FELL
from combat_engine.content.powers.warlock.shared import augmenting
from combat_engine.content.powers.warlock.shared import rally as _rally
from combat_engine.content.powers.warlock.shared import riposte as _riposte
from combat_engine.content.powers.warlock.shared import thunderclap as _thunderclap
from combat_engine.content.powers.warlock.shared import unnerve as _dismay
from combat_engine.engine import (
    AT_WILL,
    CHA,
    CON,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    INTERRUPT,
    MINOR,
    NO_TARGET,
    ONE_CREATURE,
    REF,
    STANDARD,
    WILL,
    Attack,
    AttackDeclared,
    Cast,
    CloseBlast,
    CloseBurst,
    DamageRolled,
    DamageType,
    Defences,
    Hit,
    Keyword,
    MeleeOrRanged,
    Ranged,
    Relation,
    Target,
    Trigger,
    When,
    both,
    by_melee,
    get,
    power,
    targets_me,
)

ARCANE_IMPLEMENT = [Keyword.ARCANE, Keyword.IMPLEMENT]

_HIT_BY_MELEE = "an enemy hits you with a melee attack"


@power(
    "p1341",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.FIRE],
    attack=Attack(CON, vs=REF),
)
def p1341(c: Cast) -> None:
    """**Carries `f3427`'s augment**, under #550's convention: the clause is
    the feat's and the attack is this row's, so it is written here and
    gated on the feat. `augmenting` settles the spend above the roll, which
    the pact boon's card requires. #630."""
    pact = augmenting(c, "f3427")
    if not c.strike():
        return
    c.damage("3d6", c.con_mod, dtype=DamageType.FIRE)
    if pact:
        c.prone()
    # The splash is printed as "creatures adjacent to the target", which is
    # everybody standing there, not only enemies -- and not the target, who
    # has already been hit. The Infernal Pact line would add Intelligence
    # modifier to it.
    for other in c.within(1, of=c.target):
        if other != c.target:
            c.damage("1d6", c.con_mod, dtype=DamageType.FIRE, on=other)


@power(
    "p1400",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    # "or two creatures no more than 5 squares apart from each other" -- the
    # spacing between two targets cannot be asked for, so it is only written.
    target=Target("enemy", 2, label="One creature, or two no more than 5 squares apart"),
    keywords=ARCANE_IMPLEMENT,
    attack=Attack(CHA, vs=REF),
)
def p1400(c: Cast) -> None:
    # One attack per target, which is what a body called per target already
    # does. The Fey Pact line would add Intelligence modifier to each damage
    # roll.
    #
    # **Carries `f3421`'s augment** -- `shared.riposte`. #630.
    pact = augmenting(c, "f3421")
    if c.strike():
        c.damage("2d8", c.cha_mod)
        if pact:
            _riposte(c)


@power(
    "p1401",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD, Keyword.FEAR],
    attack=Attack(CON, vs=FORT),
)
def p1401(c: Cast) -> None:
    """The advantage is printed for the whole side, not just the caster.

    `c.grants_advantage` hands it to the attacker alone, so the relation is
    applied once per ally on a single effect instead -- the same shape the
    monster rows that open an enemy up to everybody use.
    """
    # Two feats name this row and both print `[Greater Pact]`, so the
    # body asks `c.declare` through `augmenting` rather than `c.feat`,
    # which is true for every feat held and cannot say which applies.
    # #554.
    pact = augmenting(c, "f3419", "f3429")
    if not c.strike():
        return
    c.damage("2d8", c.con_mod, dtype=DamageType.COLD)
    if pact == "f3419":
        _dismay(c)
    elif pact == "f3429":
        _thunderclap(c)
    victim = c.target
    c.world.effects.apply(
        victim,
        c.me,
        When.EONT,
        label="p1401",
        relations=[
            (Relation.GRANTS_CA_TO, victim, friend) for friend in (c.me, *c.allies())
        ],
    )
    # The Star Pact line would add a penalty to AC equal to Intelligence
    # modifier for the same duration.


@power(
    "p661",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_OTHER,
    keywords=[*ARCANE_IMPLEMENT, Keyword.TELEPORTATION],
    attack=Attack(CHA, vs=FORT),
)
def p661(c: Cast) -> None:
    pact = augmenting(c, "f3425")
    if c.target is not None and c.strike():
        c.damage("1d8", c.cha_mod)
        c.immobilized()
        if pact:
            with c.credit(pact):
                c.cannot_attack(against=c.me, until=When.SONT)
    # The Effect line lands whether anything was hit or not, and after the
    # burst rather than before it -- so it goes on the last target, which is
    # also the one call the body gets when the burst catches nobody.
    if c.last:
        c.teleport(5)


@power(
    "p12309",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC, Keyword.FEAR],
    attack=Attack(CHA, vs=WILL),
)
def p12309(c: Cast) -> None:
    """The secondary's swing deals half damage: a watch halves it, for that swing only."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage("1d10", c.cha_mod, dtype=DamageType.PSYCHIC)
        _turns_on_itself(c, victim)
        if c.build("infernal"):
            _spite(c)
        return
    c.flat(c.level, on=c.me, from_attack=False)
    pool = sorted(e for e in c.enemies() if e != victim and c.distance(e) <= 10)
    second = c.choose(pool, f"{c.ref}: who the backlash finds") if pool else None
    if second is None or not c.attack(c.cha_, WILL, on=second):
        return
    c.half_damage("1d10", c.cha_mod, dtype=DamageType.PSYCHIC, on=second)

    def weaker(ev: DamageRolled) -> None:
        if ev.source == second:
            c.halve(ev)

    held = c.watch(DamageRolled, weaker, until=When.EOT, on=second)
    _turns_on_itself(c, second)
    c.end_effect(held)


def _turns_on_itself(c: Cast, victim: int) -> None:
    """"A melee basic attack against itself or an adjacent creature"."""
    pool = sorted({victim, *c.within(1, of=victim)})
    mark = c.choose(pool, f"{c.ref}: who it swings at")
    if mark is not None:
        c.grant_attack(victim, on=mark)


def _spite(c: Cast) -> None:
    """The infernal rider: an attack on you scalds everything else beside you."""

    def lash(ev: AttackDeclared) -> None:
        if ev.target != c.me:
            return
        for foe in c.within(1, side="enemy"):
            if foe != ev.attacker:
                c.flat(c.cha_mod, dtype=DamageType.PSYCHIC, on=foe, from_attack=False)

    c.watch(AttackDeclared, lash, until=When.EONT)


@power(
    "p12891",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 5),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack((CHA, CON), vs=WILL),
)
def p12891(c: Cast) -> None:
    """**The sorcerer-king rider is written now** -- the leg was always
    there, `BUILDS` carries eight. #1346.

    It is unusual among this class's riders in **removing** a condition
    rather than adding an effect: the printed clause is "your ally's
    attack need not be a melee attack", so the spend widens which blows
    pay rather than paying more for them. That makes it a flag on the
    one test inside the watcher, not a second branch.

    Its resource is the pact boon, so it is `c.spend_charge(FELL)` and it
    is settled **above** the attack roll, which the boon's card requires:
    the decision comes before any roll of the power.
    """
    victim = c.target
    anywhere = (
        c.build("sorcerer-king")
        and c.may("spend the boon")
        and c.spend_charge(FELL)
    )
    if not c.strike() or victim is None:
        return
    c.damage("1d10", c.attack_mod, dtype=DamageType.PSYCHIC)
    paid = [False]
    friends = {c.me, *c.allies()}

    def reward(ev: Hit) -> None:
        if paid[0] or ev.target != victim or ev.attacker not in friends:
            return
        p = get(ev.power)
        if p is None or (not anywhere and p.reach.kind != "melee"):
            return
        paid[0] = True
        c.temp_hp(c.int_mod, on=ev.attacker)

    c.watch(Hit, reward, until=When.EONT)


@power(
    "p13905",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.NECROTIC, Keyword.SHADOW],
    attack=Attack(CHA, vs=REF),
)
def p13905(c: Cast) -> None:
    """**Marked rather than written, and the old reason was wrong.** "No
    leg" was false -- `c.build("gloom")` answers. #1346.

    The real obstacle is the clause's shape. It is a **repeatable
    granted action**: "until the end of your turn, you can use a minor
    action to deal necrotic damage equal to your Dexterity modifier to
    one creature adjacent to the target", so it has to appear in the
    action menu, be takeable more than once, and carry a target choice
    each time.

    `c.grant_action` is the near miss and will not do it: it lets a
    creature do an **ordinary** thing for a different action -- its own
    docstring is "allies within 3 squares can stand up as a minor" --
    and it raises on a word no reader looks for, which is the right
    answer here rather than a loophole.

    **The old note ended "what this wants is a granted *row*, which is
    `c.grant_row` plus a row to grant, and the row does not exist". That
    was the whole of the gap, and the row is written now** -- `p13905b`,
    below. Nothing else was missing: `c.grant_row` puts a ref into
    `Powers.known` for a duration, so the action menu offers it, the
    action economy limits it to the one minor a turn the card assumes, and
    the target choice is made afresh on each use.

    **The grant sits outside the hit**, because the pact clause is printed
    at the same level as `Hit:` rather than under it. So it is bought by
    *using* the power, not by landing it -- which is what decided how the
    granted row finds "the target": a slow laid on a hit cannot be the
    answer, since on a miss there is no slow.
    """
    if c.build("gloom"):
        # Before `c.strike()`, so the swing the granted row looks for is
        # already findable when a reader follows the order, and so the
        # grant cannot be lost to an early return.
        c.grant_row("p13905b", on=c.me, until=When.EOT)
    if c.strike():
        c.damage("2d8", c.cha_mod, dtype=DamageType.NECROTIC)
        c.slowed()


@power(
    "p13905b",
    level=3,
    cls="",
    usage=AT_WILL,
    action=MINOR,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[*ARCANE_IMPLEMENT, Keyword.NECROTIC, Keyword.SHADOW],
)
def p13905b(c: Cast) -> None:
    """*"Gloom Pact (Binder): Until the end of your turn, you can use a
    minor action to deal necrotic damage equal to your Dexterity modifier
    to one creature adjacent to the target."* -- the second half of
    `p13905`.

    Its own row because the clause is a **repeatable granted action**: it
    has to appear in the action menu, be takeable again, and carry a fresh
    target choice each time. A body cannot do any of those three.

    **"The target" is the creature this turn's swing was aimed at, hit or
    missed.** `query.my_hits_this_turn` and `my_misses_this_turn` are the
    readers -- the same records `Target.hit_by_me_this_turn` is tested
    against -- narrowed to `p13905` by the event's own `power`. The slow
    the parent lays would have been the easier handle and is the wrong
    one: the pact clause is printed beside `Hit:` rather than under it, so
    it is bought on a miss too, and on a miss nothing is slowed.

    `target=NO_TARGET` with the choice in the body, because the legal set
    is "adjacent to a creature I just swung at", which no `Target` field
    can say -- `affected_by` names a creature carrying an effect, not the
    ring around one, and 163 cards print *"adjacent to the target"* while
    every other one of them resolves it inside a body that still has
    `c.target` to hand. This one does not; it runs later.
    """
    from combat_engine.engine.query import (
        adjacent,
        my_hits_this_turn,
        my_misses_this_turn,
    )

    # Built with an explicit `isinstance` rather than a comprehension
    # minus `{None}`: subtracting the sentinel leaves the element type
    # `int | None`, so `adjacent` below is handed a maybe-None and
    # `types.py` says so. Narrowing here is also the honest shape -- an
    # event with no target is skipped rather than smuggled through.
    swung: set[int] = set()
    for ev in (*my_hits_this_turn(c.world, c.me),
               *my_misses_this_turn(c.world, c.me)):
        if getattr(ev, "power", "") != "p13905":
            continue
        who = getattr(ev, "target", None)
        if isinstance(who, int):
            swung.add(who)
    if not swung:
        return
    beside = sorted(
        foe for foe in c.enemies()
        if foe not in swung and any(adjacent(c.world, foe, v) for v in swung)
    )
    if not beside:
        return
    pick = c.choose(beside, f"{c.ref}: which creature beside the target")
    if pick is None:
        return
    c.flat(c.dex_mod, dtype=DamageType.NECROTIC, on=pick)


@power(
    "p13915",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC, Keyword.ZONE, Keyword.SHADOW],
    attack=Attack(CHA, vs=WILL),
)
def p13915(c: Cast) -> None:
    if c.target is not None and c.strike():
        c.damage("2d6", c.cha_mod, dtype=DamageType.PSYCHIC)
    if not c.last:
        return
    area = c.area()
    if area:
        # "Heavily obscured" and "blocks line of sight" are the same clause
        # here: a zone that blocks sight is the whole of what can be said.
        c.zone(area, label=c.ref, until=When.EONT, blocks_sight=True)


@power(
    "p15903",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.ACID, Keyword.HEALING],
    attack=Attack(CON, vs=FORT),
)
def p15903(c: Cast) -> None:
    # The star pact rider would add Intelligence to the hit points regained.
    if c.strike():
        c.damage("2d8", c.con_mod, dtype=DamageType.ACID)
        c.heal(3, on=c.me)


@power(
    "p16351",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.CHARM],
    attack=Attack(CHA, vs=WILL),
)
def p16351(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.pull(4)
        fetched = [False]

        def sics(ev: AttackDeclared) -> None:
            if fetched[0] or ev.target != c.me or ev.attacker == victim:
                return
            fetched[0] = True
            if c.build("fey"):
                c.slide(3, on=victim)
            if c.can_charge(ev.attacker, victim):
                c.charge_at(ev.attacker, who=victim)
            else:
                c.grant_attack(victim, on=ev.attacker)

        c.watch(AttackDeclared, sics, until=When.EONT)
    # The Effect line lands either way.
    c.cannot_attack(on=victim, against=c.me, until=When.EONT)


@power(
    "p1886",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=REF),
)
def p1886(c: Cast) -> None:
    """The damage changes type to whatever the target is weakest to, read off
    its own `Defences`. With more than one the choice is offered; with none
    it stays psychic, as printed.

    **The dark rider is written now** -- `c.build("dark")`, and the leg
    was always there. #1346. "If the target takes damage of a type it is
    vulnerable to" is already decided by the lines above: `soft` is
    non-empty exactly when this row found a weakness and struck it, so
    the condition is read off that rather than asked again of the
    `Defences` -- which would answer the same and could drift.

    The extra is **psychic**, which the card names outright, and not the
    weakness type the blow above was recoloured to.
    """
    victim = c.target
    if not c.strike() or victim is None:
        return
    weak = c.world.get(victim, Defences)
    soft = sorted((weak.vulnerable if weak else {}), key=lambda d: d.value)
    dtype = DamageType.PSYCHIC
    if soft:
        dtype = c.choose(soft, f"{c.ref}: which weakness to strike") or soft[0]
    c.damage("2d6", c.cha_mod, dtype=dtype)
    if soft and c.build("dark"):
        c.flat(max(0, c.int_mod), dtype=DamageType.PSYCHIC, on=victim, hit=c.result)


@power(
    "p3405",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT],
    attack=Attack(CHA, vs=WILL),
)
def p3405(c: Cast) -> None:
    """The way out is the target's own choice, which is what `c.may` asks --
    it puts the question to `c.target` and not to the caster. The dark pact
    rider would let the attack go against Fortitude instead.

    **Untyped, both blows, which is what the card prints.** The keyword
    line is `Arcane, Implement` and the hit line reads "1d8 + Charisma
    modifier damage" with no type at all, so the `PSYCHIC` this carried was
    invented -- and invented in a direction that matters: psychic
    resistance would have absorbed a blow the card types not at all, and
    psychic vulnerability would have raised it. The second blow was
    already untyped, so the two halves of one card disagreed with each
    other. #590.
    """
    if not c.strike():
        return
    c.damage("1d8", c.cha_mod)
    fog = c.dazed(until=When.EOTNT)
    if fog is not None and c.may("tear free of it"):
        c.damage("2d8")
        c.world.effects.end(fog, "it hurt itself clear")


@power(
    "p4068",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.ACID],
    attack=Attack(CON, vs=FORT),
)
def p4068(c: Cast) -> None:
    # The rider is printed for the infernal *or* the vestige pact; only the
    # first is a leg the class carries, so only that half is asked for.
    if c.strike():
        c.damage("2d6", c.con_mod, dtype=DamageType.ACID)
        c.grants_advantage(to="team")
    elif c.build("infernal"):
        c.grants_advantage()


@power(
    "p4069",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CON, vs=FORT),
)
def p4069(c: Cast) -> None:
    """**Carries `f3417`'s augment** -- `shared.rally`, gated through
    `shared.augmenting`. See `p1341` for the convention. #630.

    Handing an effect on is written as ending yours and laying its
    conditions and its burn on the target for a turn. The hold itself is a
    different object with a different clock, which is what the printed line
    means by "until the end of your next turn" replacing "save ends"."""
    pact = augmenting(c, "f3417")
    if not c.strike():
        return
    c.damage("2d8", c.con_mod, dtype=DamageType.PSYCHIC)
    if pact:
        _rally(c)
    mine = [e for e in c.world.effects.of(c.me) if e.when is When.SAVE_ENDS]
    if not mine:
        return
    passed = mine[0]
    c.world.effects.end(passed, "handed on")
    if passed.conditions or passed.ongoing:
        c.condition(*passed.conditions, until=When.EONT, ongoing=passed.ongoing)
    else:
        c.effect(passed.label, until=When.EONT)


@power(
    "p4070",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CHA, vs=WILL),
)
def p4070(c: Cast) -> None:
    """**Carries `f3423`'s augment** -- see `p1341` for the convention.

    Both hit branches pay it, because this card's second shot is a fresh
    roll after a miss: only one of the two can land, so writing the clause
    once in each is one payout and not two. #630.
    """
    pact = augmenting(c, "f3423")
    if c.strike():
        c.damage("2d12", c.cha_mod, dtype=DamageType.PSYCHIC)
        if pact:
            c.insubstantial(until=When.SONT, on=c.me)
        return
    if not c.may("pay for a second shot", who=c.me):
        return
    c.flat(10, dtype=DamageType.PSYCHIC, on=c.me)
    if c.strike():
        c.damage("2d12", c.cha_mod, dtype=DamageType.PSYCHIC)
        if pact:
            c.insubstantial(until=When.SONT, on=c.me)


@power(
    "p4281",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD],
    attack=Attack(CHA, vs=WILL),
)
def p4281(c: Cast) -> None:
    """**The star rider is written now, and BOTH halves of the old note
    were wrong.** "No leg" was false -- `c.build("star")` answers. So was
    "nothing lowers a resistance": `c.resist` takes a **negative**
    amount, and its own docstring names this exact sentence as the case
    -- *"`c.resist(-n, ..., on=foe)` is the other sentence, 'the target
    loses resist 10 to fire', and it strips the resistance for everybody
    rather than for you"*. #1346.

    So it is `on=` the target and not the caster, which is the one thing
    about this verb that is easy to get backwards -- the caster-facing
    sentence is `c.ignore_resistance`, and written that way the warlock
    would have gained something and the target lost nothing.

    "(save ends)" is `When.SAVE_ENDS`, and the amount is the caster's
    level as printed.
    """
    victim = c.target
    if not c.strike():
        return
    c.damage("2d12", c.cha_mod, dtype=DamageType.COLD)
    c.slowed()
    if c.build("star") and victim is not None:
        c.resist(
            -c.level,
            DamageType.COLD,
            on=victim,
            until=When.SAVE_ENDS,
        )


@power(
    "p5910",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=CloseBurst(4),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.NECROTIC],
    attack=Attack(CHA, vs=WILL),
    trigger=_HIT_BY_MELEE,
    on=Trigger(Hit, when=both(targets_me, by_melee), text=_HIT_BY_MELEE),
)
def p5910(c: Cast) -> None:
    """The choice is the target's, which is what `c.may` asks by default.

    Dealing half damage is `c.weakened` for the rest of the turn -- there is
    no way to halve one named blow -- and an interrupt resolves before the
    damage, so the weakness is in force when it lands.
    """
    if not c.strike():
        return
    c.damage("1d8", c.cha_mod, dtype=DamageType.NECROTIC)
    if c.may("pull the blow"):
        c.weakened(until=When.EOT)
    else:
        c.damage("1d8", dtype=DamageType.NECROTIC, hit=c.result)


@power(
    "p5911",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.COLD],
    attack=Attack(CHA, vs=FORT),
)
def p5911(c: Cast) -> None:
    victim = c.target
    if not c.strike() or victim is None:
        return
    c.damage("2d6", c.cha_mod, dtype=DamageType.COLD)
    c.immobilized()
    if c.build("fey"):
        for foe in c.within(1, of=victim, side="enemy"):
            if foe != victim:
                c.slowed(on=foe)


@power(
    "p5912",
    level=3,
    cls="warlock",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[
        *ARCANE_IMPLEMENT,
        Keyword.COLD,
        Keyword.FIRE,
        Keyword.LIGHTNING,
        Keyword.THUNDER,
    ],
    attack=Attack(CON, vs=REF),
)
def p5912(c: Cast) -> None:
    """**Two corrections, both #1346.**

    The rider is printed as all four types at once, and `c.flat` takes
    **`dtypes`** for exactly that -- "one blow of several types". The old
    note said `c.damage` carried one and dealt it as cold, which cost the
    clause three of its four types against anything resisting cold.

    And the vestige rider is written: the leg was always there. "The
    attack **also** deals the extra damage to each creature adjacent to
    the target" is the same packet repeated outward, so it is the same
    `dtypes` call aimed at the neighbours -- and it rides the same
    `c.cursed()` gate, because the printed sentence is a clause of that
    one and not a second condition.

    The neighbours exclude the target, which `c.within(1, of=...)`
    returns at distance 0.
    """
    victim = c.target
    if not c.strike():
        return
    c.damage("2d8", c.con_mod)
    if not c.cursed():
        return
    burn = (
        DamageType.COLD,
        DamageType.FIRE,
        DamageType.LIGHTNING,
        DamageType.THUNDER,
    )
    extra = max(0, c.int_mod)
    c.flat(extra, dtypes=burn, hit=c.result)
    if c.build("vestige") and victim is not None:
        for near in c.within(1, of=victim):
            if near != victim:
                c.flat(extra, dtypes=burn, on=near)
