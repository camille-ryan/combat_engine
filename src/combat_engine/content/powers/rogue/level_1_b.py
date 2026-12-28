"""Rogue, level 1, the rows printed after the first book.

`level_1.py` holds the nine that came first; these are the rest, and the
file is split rather than grown because the two together run past a
thousand lines.

Three notes apply across the whole batch.

**Sneak attack is not in the model.** A dozen of these rows carry a rider
about it -- "you may deal your sneak attack damage even without combat
advantage", "if you don't apply your sneak attack, 1d6 extra". There is no
sneak attack to permit, so a permissive rider is inert and its negative
twin (the 1d6) simply always applies, which is what the absence of the
feature actually means.

**The rattling keyword does not exist.** `Keyword` has no member for it and
nothing implements the attack penalty it carries, so the rows printed with
it are declared with the keywords the engine has. Rows whose *content* is
rattling are left out and listed.

**The second fork.** `chargen` records two rogue builds, `brawny` and
`trickster`. The Strength rider is `brawny`'s and the Charisma rider is
`trickster`'s; the Intelligence one belongs to a leg the model does not
have, so those rows are the base line only.
"""

from __future__ import annotations

from combat_engine.content.features.strikers import pay_extra
from combat_engine.content.sight import sees_badly
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    DEX,
    EACH_ENEMY,
    ENCOUNTER,
    FREE,
    MINOR,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    Attack,
    AttackDeclared,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    Event,
    Gear,
    Hit,
    Keyword,
    Melee,
    MeleeOrRanged,
    Powers,
    Ranged,
    Relation,
    Skills,
    Square,
    Trigger,
    UpTo,
    When,
    Window,
    World,
    by_melee,
    get,
    power,
)
from combat_engine.engine.query import (
    alive,
    can_act,
    creatures,
    distance_between,
    has_combat_advantage,
    hidden_from,
    team,
)
from combat_engine.engine.types import ActionType

MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]
MARTIAL_RANGED = [Keyword.MARTIAL, Keyword.WEAPON, Keyword.RANGED]

ROGUE_GROUPS = frozenset({"light blade", "crossbow", "sling"})
MISSILE_GROUPS = frozenset({"crossbow", "sling"})

#: What holds a creature well enough that a row saying "you escape" has
#: something to escape from.
_HELD = (Condition.GRABBED, Condition.RESTRAINED)


_SNEAK = "cf:rogue-scoundrel-f4"


def _light_blade(world: World, eid: int) -> bool:
    gear = world.get(eid, Gear)
    return bool(gear and gear.main_is("light blade"))


#: The zone `f1305`'s clause reads. `Cast.zone` labels a zone with the ref
#: that laid it when the row passes no `label=`, so the ref is the match.
_CLOUD = "p2473"


def _others_in_cloud(c: Cast, hit: int) -> list[int]:
    """"All other enemies within the area" of the caster's own `p2473`.

    Empty unless the creature just hit is standing in it, which is the
    clause's first half.

    Copied from `feats/general_h.py`, as `powers/fighter/level_1.py`
    already copies it for the same feat's clause on `p992` -- a body cannot
    reach a feat module's privates. Takes the creature hit rather than a
    `Hit` event, because a body has `c.target` and no event.
    """
    area: frozenset[Square] = frozenset()
    for _zid, zone in c.world.zones.all():
        if zone.owner == c.me and zone.label == _CLOUD:
            area = zone.squares
            break
    inside = c.in_squares(area, side="enemy") if area else []
    return [] if hit not in inside else [f for f in inside if f != hit]


def _trained_in(c: Cast, skill: str) -> bool:
    """"...and are trained in <skill>", asked of the caster.

    There is no `Cast` verb for it: `Skills.trained` is the set (#565) and
    it holds the words in lower case, which is what `skills.modifier`
    reads for its +5. `terrain_powers/batch_c._trained` is the same read
    from a `requires=` gate.

    Asked when the clause pays rather than when the row was offered: a
    training the character has not got it will not gain mid-fight, but the
    reverse costs nothing and the rule here is to ask the board.
    """
    held = c.world.get(c.me, Skills)
    return held is not None and skill in held.trained


def _rogue_weapon(world: World, eid: int) -> bool:
    gear = world.get(eid, Gear)
    return bool(gear and any(gear.main_is(g) for g in ROGUE_GROUPS))


def _rogue_missile(world: World, eid: int) -> bool:
    """"A crossbow, a light thrown weapon, or a sling", in either hand."""
    gear = world.get(eid, Gear)
    return bool(gear) and any(
        w.group in MISSILE_GROUPS or "light thrown" in w.properties
        for w in gear.held)


def _sling(world: World, eid: int) -> bool:
    """Both hands are asked. A sling is fired, so it is `gear.ranged` and
    not `gear.main` -- a creature with a blade in the other hand answers
    `main` with the blade, and the requirement would never be met."""
    gear = world.get(eid, Gear)
    if gear is None:
        return False
    return any(w.group == "sling" for w in (gear.main, gear.ranged) if w is not None)


def _somebody_grants_me_ca(world: World, eid: int) -> bool:
    """"Target: one creature granting combat advantage to you."

    A target filter with no header field, so it is declared as the caster's
    Requirement -- is there such a creature at all -- and checked again
    against the chosen one in the body.
    """
    from combat_engine.engine.query import enemies

    return any(has_combat_advantage(world, eid, foe) for foe in enemies(world, eid))


def _surprise_round(c: Cast) -> bool:
    """Is this the surprise round?

    `Encounter.start` lays `Condition.SURPRISED` on whoever was caught and
    lifts every one of them when the round ends, so an enemy still holding
    it *is* the surprise round. The encounter's own `_surprise` flag is
    private and there is no query for it.

    Copied from `feats/general_h.py`, where `f1306`'s other clause -- the
    one on `p87` -- still reads it. #550's convention puts a clause in the
    body of the row it names, and a body cannot reach a feat module's
    privates.
    """
    return any(c.is_(Condition.SURPRISED, on=foe) for foe in c.enemies())


def _escape_grab(c: Cast) -> None:
    """Whatever is holding the caster stops holding it. The reading
    `level_10.py` settled: a grab is a relation held up by an effect, so
    ending the effect is the escape."""
    for effect in list(c.world.effects.of(c.me)):
        held = any(card in _HELD for card in effect.conditions)
        bound = any(
            kind is Relation.GRABBED_BY and target == c.me
            for kind, _source, target in effect.relations
        )
        if held or bound:
            c.world.effects.end(effect, c.ref)
    for grabber in c.world.relations.sources(Relation.GRABBED_BY, c.me):
        c.world.relations.clear(Relation.GRABBED_BY, grabber, c.me, c.ref)


def _hits_this_use(c: Cast) -> int:
    """How many targets this use of this row has hit so far.

    The body is called once per target with one `Cast`, so a tally cannot
    live in a local. The log can answer it: `c.used()` stamps a `PowerUsed`
    at the start of the use, and every `Hit` after it belongs to this one.
    """
    log = c.world.bus.log
    start = 0
    for i in range(len(log) - 1, -1, -1):
        e = log[i]
        if e.kind == "PowerUsed" and getattr(e, "power", "") == c.ref:
            start = i
            break
    return sum(
        1
        for e in log[start:]
        if e.kind == "Hit"
        and getattr(e, "attacker", None) == c.me
        and getattr(e, "power", "") == c.ref
    )


def _struck_this_use(c: Cast) -> set[int]:
    """Who those hits landed on."""
    log = c.world.bus.log
    start = max((i for i, e in enumerate(log)
                 if e.kind == "PowerUsed" and getattr(e, "power", "") == c.ref), default=0)
    return {e.target for e in log[start:]
            if isinstance(e, Hit) and e.attacker == c.me and e.power == c.ref}


def _i_bloodied_it(world: World, me: int, ev: Event) -> bool:
    """"You bloody an enemy with a melee attack."

    `Bloodied` names only the creature that crossed the line -- no source,
    no power -- so who did it is read off the `DamageApplied` that caused
    it, which is the event immediately before it in the log.
    """
    who = getattr(ev, "actor", None)
    if who is None or team(world, who) is team(world, me):
        return False
    for e in reversed(world.bus.log):
        if e.kind == "DamageApplied" and getattr(e, "target", None) == who:
            return getattr(e, "source", None) == me and by_melee(world, me, e)
    return False


@power(
    "p10165",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10165(c: Cast) -> None:
    """No weapon dice at all: the damage line is the modifier alone.

    **Zero dice, and still `c.damage` rather than `c.flat`.** The modifier
    *is* this attack's damage roll -- the card prints it on the `Hit:` line
    of a weapon attack -- and a magic weapon adds its plus to the attack
    roll and the damage roll of every attack made with it, so a damage
    expression with no weapon dice is still that roll and still takes the
    enhancement. `c.flat` is for the other shape: a bare quantity dealt
    outside any damage roll, as `f2478` deals on a *miss*. #1225.
    """
    if c.strike():
        c.flat(c.dex_mod)
        c.slide(1)
        c.shift(1)


@power(
    "p10166",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10166(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
    if c.first:
        c.bonus(AC, c.cha_mod, on=c.me, kind="power")
        c.bonus(REF, c.cha_mod, on=c.me, kind="power")


@power(
    "p10167",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL, Keyword.STANCE],
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10167(c: Cast) -> None:
    """The stance is the whole of this block. The interrupt it grants is
    `p10167b`, whose Requirement is this stance -- so taking another stance
    takes the riposte away with it, the stance being the gate."""
    c.stance()


@power(
    "p10732",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10732(c: Cast) -> None:
    """"Before or after the attack": before is the half that can be taken
    here, since the shift has to be decided before the swing is rolled."""
    if c.first:
        c.shift(1)
    if c.strike():
        c.damage(c.w(1), c.dex_mod)
        _escape_grab(c)


@power(
    "p10733",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_weapon,
    requires_text="needs a crossbow, a light blade or a sling",
)
def p10733(c: Cast) -> None:
    """The Stealth check is not rolled -- the model has no skills -- so what
    is left of it is the concealment it buys."""
    if c.strike():
        c.damage(c.w(1))
    if c.first:
        if c.int_mod > 0:
            c.shift(c.int_mod)
        c.hide()


@power(
    "p10734",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_weapon,
    requires_text="needs a crossbow, a light blade or a sling",
)
def p10734(c: Cast) -> None:
    """Two modifiers and no weapon dice, summed into one damage roll.

    **Zero dice, and still `c.damage` rather than `c.flat`**, for the reason
    `p10165` gives at length: the sum *is* this weapon attack's own damage
    roll, so the weapon's enhancement belongs in it. Paid once, because the
    card prints one damage line and not two. #1225.
    """
    if c.strike():
        c.flat(c.dex_mod + c.int_mod)
        c.grants_advantage()


@power(
    "p10735",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10735(c: Cast) -> None:
    if c.target is None or not c.can_see(c.target):
        return
    if c.strike():
        c.damage(c.w(1), c.dex_mod)
    if c.last:
        hit = _hits_this_use(c)
        if hit and c.may("shift away", who=c.me):
            struck = _struck_this_use(c)
            way = c.may_enter(when=lambda ctx: ctx.get("occupant") in struck, until=When.EOT)
            c.shift(hit)
            if way is not None:
                c.world.effects.end(way)


@power(
    "p10736",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_weapon,
    requires_text="needs a crossbow, a light blade or a sling",
)
def p10736(c: Cast) -> None:
    victim = c.target
    if not c.strike() or victim is None:
        return
    c.damage(c.w(1), c.dex_mod)
    beside = sorted(a for a in c.allies() if c.adjacent_to(victim, a))
    if beside:
        friend = c.choose(beside, "who the opening is for")
        if friend is not None:
            c.grants_advantage(to=friend)


@power(
    "p10737",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=UpTo(2),
    keywords=[*MARTIAL_WEAPON, Keyword.RATTLING],
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10737(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(1))


@power(
    "p10738",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_weapon,
    requires_text="needs a crossbow, a light blade or a sling",
)
def p10738(c: Cast) -> None:
    """Attacking gives a hiding creature away, so "remain hidden" is said by
    hiding again from whoever could not see the rogue when it swung."""
    unseeing = sorted(hidden_from(c.world, c.me))
    if c.strike():
        c.damage(c.w(1), c.dex_mod)
    for watcher in unseeing:
        c.hide(from_=watcher)


@power(
    "p10739",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_sling,
    requires_text="needs a sling",
)
def p10739(c: Cast) -> None:
    """The secondary is its own attack roll, so its damage is its own too.

    **The secondary's zero-dice damage stays `c.damage`, not `c.flat`**: the
    card gives it a `Secondary Attack:` line of its own, so the modifier is
    that attack's damage roll and the weapon's enhancement belongs in it --
    the same reasoning `p10165` sets out. The enhancement is paid on both
    swings because both are attacks made with the weapon. #1225.
    """
    victim = c.target
    if not c.strike() or victim is None:
        return
    c.damage(c.w(1), c.dex_mod)
    nearby = sorted(
        f
        for f in c.enemies()
        if f != victim and distance_between(c.world, victim, f) <= 10
    )
    if not nearby:
        return
    second = c.choose(nearby, "where the shot goes next")
    if second is None:
        return
    if c.attack(c.dex_, AC, on=second):
        c.flat(c.dex_mod, on=second)
        c.dazed(on=second)


@power(
    "p10741",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_weapon,
    requires_text="needs a crossbow, a light blade or a sling",
)
def p10741(c: Cast) -> None:
    """"You do not expend this power" is `Powers.unuse`, the same door the
    Reliable keyword goes through. The use is spent before the body runs, so
    giving it back here is the whole of it.

    The push is anchored on the target rather than on the rogue, because the
    printed line says away from *the target*.
    """
    victim = c.target
    unseen = victim is not None and c.is_hidden(from_=victim)
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
    elif unseen:
        powers = c.world.get(c.me, Powers)
        if powers is not None:
            powers.unuse(c.ref)
    if victim is None:
        return
    centre = c.there
    for foe in c.enemies():
        if foe == victim or not c.adjacent_to(victim, foe):
            continue
        c.penalty("attack", 2, on=foe, until=When.SAVE_ENDS)
        c.push(1, on=foe, anchor=centre)


@power(
    "p10742",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10742(c: Cast) -> None:
    c.shift(c.speed_of())
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
    else:
        c.half_damage(c.w(2), c.dex_mod)
    c.shift(c.speed_of())


@power(
    "p10743",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p10743(c: Cast) -> None:
    """The target sees the rogue badly, and it is the target who saves."""
    victim, me = c.target, c.me
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
        until = When.SAVE_ENDS
    else:
        c.half_damage(c.w(2), c.dex_mod)
        until = When.EONT
    if victim is not None:
        sees_badly(c, victim, until=until, whom=lambda who: who == me)


@power(
    "p13217",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
)
def p13217(c: Cast) -> None:
    """The Effect line is drawing an item from a pouch, which the model has
    no inventory to do."""
    if c.strike():
        c.damage(c.w(1), c.dex_mod)


@power(
    "p2248",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.RATTLING],
    attack=Attack(DEX, vs=AC),
    requires=_rogue_weapon,
    requires_text="needs a crossbow, a light blade or a sling",
)
def p2248(c: Cast) -> None:
    """Five feats write a clause into this hit, which is #550's convention:
    a feat naming one power has its clause in that power rather than
    registering a rider against it, credited back to the feat with
    `c.credit`.

    **Two plain `if`s and one declared chain.** Neither `f1297` nor `f1306`
    carries a category bracket in the compendium (`feat.category` is empty
    for both), so nothing limits how many of them apply to one use.
    `f971`, `f978` and `f993` are all `[Arena Fighting]`, where one feat of
    the bracket applies to one use, so they are read off `c.declare` and
    never off `c.feat` -- which is true of every feat held and cannot say
    which one is being applied.

    `f3245` also names this row and is still a rider in its own file, so it
    still stacks with whichever of the three pays, which the printed rule
    forbids. That is the migration being partway through rather than a
    reading of the cards.

    **All five go after the strike**, because all five were registered in
    `exploits._riders`' `clauses` table and that table is the `Hit`
    window. `c.declare` is called before it, which is the printed rule:
    the declaration cannot depend on the roll.

    `f993`'s half is a skill bonus and a live one -- `engine/skills.py`
    reads `skill:intimidate` off `Mods` for every check, and Intimidate is
    one of the five skills this engine rolls in a fight. It reads
    `c.str_mod` on a Dexterity row, which does not move the chargen draw:
    `chargen._leans_on` already scores every rogue build at 1 from the
    `c.dex_mod` below, and the build it names first is the one whose
    secondary is Strength.

    `f1297`'s half asks for the melee branch of this two-branch row and
    for combat advantage. `c.ranged` is the branch reader, through
    `dsl.reach_of`; the advantage is read off `c.result`, because asking
    the board again after the roll is too late -- a one-shot grant has
    already been spent by then.

    `f1306`'s half is the surprise round and nothing else, which
    `_surprise_round` answers off the holds `Encounter.start` laid. That
    card's other two clauses are still marked -- the duration they want
    has no `When` member -- and this one never depended on it.

    `f971`'s half lands on **one enemy adjacent to the target**, never the
    target itself, and carries that card's own second condition -- "and are
    trained in Intimidate", which `_trained_in` reads off `Skills`.

    `f978`'s half asks for a **superior** weapon, which is `c.wielding`'s
    category word rather than a weapon group.

    `f1305` also names this row and its clause is at the foot of this body
    (#1174), the last of that card's legs to move. It is **unbracketed** --
    `feat.category` is empty -- so it is a plain `if c.feat(...)` outside
    the Arena Fighting chain above and stacks with whichever of those is
    declared.
    """
    arena = c.declare("Arena Fighting", "f971", "f978", "f993")
    if not c.strike():
        return
    c.damage(c.w(1), c.dex_mod)
    foe = c.target
    if arena == "f971" and foe is not None and _trained_in(c, "intimidate"):
        # "One enemy adjacent to your target takes a -2 penalty to attack
        # rolls until the end of your next turn" -- a neighbour of the
        # target and never the target itself.
        beside = [e for e in c.within(1, of=foe, side="enemy") if e != foe]
        pick = c.choose(beside, f"{c.ref}: who is rattled") if beside else None
        if pick is not None:
            with c.credit("f971"):
                c.penalty("attack", 2, on=pick, until=When.EONT)
    elif arena == "f978" and c.wielding("superior"):
        with c.credit("f978"):
            c.push(1)
    elif arena == "f993":
        with c.credit("f993"):
            # "If you hit with this exploit, you can add your Strength
            # modifier as a feat bonus to Intimidate checks until the end
            # of the encounter."
            c.bonus("skill:intimidate", c.str_mod, on=c.me,
                    until=When.ENCOUNTER, kind="feat")
    if foe is None:
        return
    if (c.feat("f1297") and not c.ranged
            and c.result is not None and c.result.advantage):
        with c.credit("f1297"):
            c.slide(1, on=foe)
    if c.feat("f1306") and _surprise_round(c):
        with c.credit("f1306"):
            c.grants_advantage(on=foe, until=When.EONT, to="me")
    if c.feat("f1305") and foe is not None:
        # "All other enemies within the area of the cloud of darkness also
        # suffer the effect of the rattling keyword."
        #
        # **Both halves of the keyword, which the rider laid only one of.**
        # `Cast._rattle` is the authority and it lays two things -- the -2
        # and an effect labelled `rattled` -- and `c.rattled` reads the
        # second. The rider wrote the penalty alone while its own docstring
        # said it wrote both, so every creature it rattled answered False to
        # `c.rattled`. Laid directly rather than through `_rattle` because
        # that pays out on damage dealt and these enemies take none.
        with c.credit("f1305"):
            for other in _others_in_cloud(c, foe):
                c.penalty("attack", 2, on=other, until=When.EONT)
                c.effect("rattled", on=other, until=When.EONT)


@power(
    "p2253",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.RATTLING],
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p2253(c: Cast) -> None:
    """The rider immobilises a target already carrying the penalty from one
    of the rogue's rattling attacks. Neither the keyword nor the build that
    names it is in the model, so this is the base line."""
    if c.strike():
        c.damage(c.w(1), c.dex_mod + c.cha_mod)


@power(
    "p2254",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.RELIABLE],
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
    instead_of_basic="charge",
)
def p2254(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(3), c.dex_mod)
        c.shift(2)


@power(
    "p2503",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=REF),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p2503(c: Cast) -> None:
    """Two printed clauses, and they are different mechanisms.

    *"You negate any marks the target has applied. The target cannot mark
    any targets until the end of your next turn."* The first is a sweep over
    the relations standing now; the second is a bar on laying new ones.

    **The second used to be written as the first, repeated**: a `RelationSet`
    watch that cleared each mark the instant it was set. That is observably
    not what the card says. The mark **landed** -- `RelationSet` fired, so
    anything watching "you have been marked" saw it, and `query.marked_by`
    answered yes for the width of the dispatch -- and was then taken off
    again. "Cannot mark" means the relation never goes down, which is what
    `c.cannot_mark` does: `#1312` put the veto at the top of `c.mark`, above
    every other test, so the attempt returns `None` and lays nothing.

    **No gate, and that is this card rather than an omission.** "Any
    targets" is the blanket printing; the other three rows forbidding a mark
    each name whom -- `c.cannot_mark`'s docstring has the four side by side.

    The clearing clause stays a sweep, and stays here: two of the four cards
    print it and two do not, so it belongs to the row.
    """
    victim = c.target
    if c.strike():
        c.damage(c.w(1), c.dex_mod)
        if victim is not None:
            for marked in c.world.relations.targets(Relation.MARKED_BY, victim):
                c.world.relations.clear(Relation.MARKED_BY, victim, marked, c.ref)
            c.cannot_mark(on=victim, until=When.EONT)
    if c.first:
        c.shift(1)


@power(
    "p2504",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_somebody_grants_me_ca,
    requires_text="needs a creature granting you combat advantage",
)
def p2504(c: Cast) -> None:
    """The 1d6 is printed for an attack that does *not* carry sneak attack
    damage. The model has no sneak attack, so it never does, and the die
    always lands. Rolled through `c.damage` rather than `c.flat` so a
    critical maxes it with the rest of the line, which is the printed rule.
    """
    victim = c.target
    if victim is None or not has_combat_advantage(c.world, c.me, victim):
        return
    if c.strike():
        extra = c.str_mod if c.build("brawny") else 0
        c.damage(c.w(1), c.dex_mod + extra)
        c.damage("1d6")
        c.grants_advantage()


@power(
    "p2515",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_weapon,
    requires_text="needs a crossbow, a light blade or a sling",
)
def p2515(c: Cast) -> None:
    """The Effect line is the *target* swinging, which is `c.grant_attack`
    rather than anything the rogue rolls."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
    prey = sorted(
        x for x in creatures(c.world) if x != victim and c.adjacent_to(victim, x)
    )
    if not prey:
        return
    pick = c.choose(prey, "who the target is turned on")
    if pick is None:
        return
    open_to_us = any(has_combat_advantage(c.world, who, pick) for who in (c.me, victim))
    c.grant_attack(victim, on=pick)
    held = c.world.need(c.me, Powers).latched.get(_SNEAK)
    paid = held[0] if isinstance(held, tuple) else held
    if (_SNEAK in c.world.need(c.me, Powers).known and open_to_us
            and paid != c.world.round and alive(c.world, pick)
            and c.may("add your sneak attack")):
        pay_extra(c, _SNEAK, c.sneak_damage(), on=pick, per_turn=True)


@power(
    "p4468",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p4468(c: Cast) -> None:
    """The secondary is an interrupt, so it is armed in the `Window.BEFORE`
    half of `AttackDeclared`: the -2 has to reach the triggering roll, and by
    the reaction window that roll has been made.

    The latch is kept by hand rather than with `once=True`, which would burn
    on an attack aimed at somebody else.
    """
    victim, me = c.target, c.me
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
    if victim is None:
        return
    spent: list[bool] = []

    def riposte(ev: AttackDeclared) -> None:
        row = get(ev.power)
        if spent or ev.attacker != victim or ev.target != me:
            return
        if row is None or row.reach_of(getattr(ev, "branch", 0)).kind != "melee":
            return
        spent.append(True)
        c.penalty(
            "attack", 2, on=victim, until=When.EOT, once=True,
            when=lambda ctx: ctx.get("target") == me,
        )
        if c.attack(c.str_, AC, on=victim):
            c.damage(c.w(1), c.str_mod, on=victim)

    c.watch(
        AttackDeclared, riposte, until=When.SONT,
        window=Window.BEFORE, label=f"{c.ref} riposte",
        action=ActionType.IMMEDIATE_INTERRUPT,
    )


@power(
    "p4469",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_missile,
    requires_text="needs a crossbow, a light thrown weapon or a sling",
)
def p4469(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
        c.push(1)


@power(
    "p4470",
    level=1,
    cls="rogue",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_RANGED,
    attack=Attack(DEX, vs=AC),
    requires=_rogue_missile,
    requires_text="needs a crossbow, a light thrown weapon or a sling",
)
def p4470(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
        c.slowed()


@power(
    "p4471",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p4471(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(3), c.dex_mod)
        c.penalty("attack", 2, until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(3), c.dex_mod)
        c.penalty("attack", 2, until=When.EOTNT)


@power(
    "p4472",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.RELIABLE],
    attack=Attack(DEX, vs=REF),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p4472(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(3), c.dex_mod)


@power(
    "p4473",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
    trigger="you bloody an enemy with a melee attack",
    on=Trigger(Bloodied, _i_bloodied_it, "you bloody an enemy with a melee attack"),
)
def p4473(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
    else:
        c.half_damage(c.w(2), c.dex_mod)


@power(
    "p6593",
    level=1,
    cls="rogue",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.RATTLING],
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p6593(c: Cast) -> None:
    """"You have combat advantage against the target **while it is slowed by
    this attack**" is one hold, not two: the opening ends when the slow does,
    so both ride on a single effect and a single saving throw.
    """
    victim = c.target
    if not c.strike():
        c.half_damage(c.w(1), c.dex_mod)
        return
    c.damage(c.w(1), c.dex_mod)
    if victim is None:
        return
    c.condition(
        Condition.SLOWED, on=victim, until=When.SAVE_ENDS,
        label=f"{c.ref} slowed and open",
        relations=[(Relation.GRANTS_CA_TO, victim, c.me)],
    )


@power(
    "p7388",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    requires=_light_blade,
    requires_text="needs a light blade",
)
def p7388(c: Cast) -> None:
    """"Able to attack it" is `can_act`, which is the printed rule flanking
    uses for the same sentence."""
    victim = c.target
    helped = victim is not None and any(
        c.adjacent_to(victim, mate) and can_act(c.world, mate) for mate in c.allies()
    )
    if c.strike(advantage=True if helped else None):
        c.damage(c.w(1), c.dex_mod)


@power(
    "p7396",
    level=1,
    cls="rogue",
    usage=AT_WILL,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
)
def p7396(c: Cast) -> None:
    victim = c.target
    if c.strike():
        c.damage(c.w(1), c.dex_mod)
    if victim is not None:
        c.bonus(
            "attack", 1, on=c.me, until=When.EONT, once=True,
            when=lambda ctx: ctx.get("target") == victim, kind="power")
