"""Ranger, level 0: the class features -- the shots and the stances.

A stance hangs everything it grants on the single `When.STANCE` effect
`c.stance()` returns. A second effect carrying that duration confuses
`Effects.stance_of`, so taking the next stance would end only one of them
and leave the rest standing for the fight. `_hold` is the modifier half of
that arrangement and `held.subs` is the trigger half.

Every "+N when you make a **basic attack**" gate reads `ctx["power"]`
against the two engine basics rather than the keywords: a creature whose
basic attack has been replaced still makes one, and a weapon power is not a
basic attack however much it looks like one.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DEX,
    ENCOUNTER,
    FORT,
    FREE,
    MELEE,
    MINOR,
    MOVE,
    ONE_CREATURE,
    PERSONAL,
    RANGED,
    REF,
    SELF,
    STANDARD,
    WILL,
    AreaBurst,
    Attack,
    Cast,
    DamageRolled,
    Defense,
    Effect,
    Gear,
    Hit,
    InitiativeRolled,
    Keyword,
    Melee,
    Miss,
    Mod,
    Mods,
    Pick,
    Ranged,
    Trigger,
    TurnEnd,
    When,
    World,
    power,
)
from combat_engine.engine.dsl import EACH_OTHER, REGISTRY, swung
from combat_engine.engine.grid import spread
from combat_engine.engine.query import line_of_effect
from combat_engine.engine.query import squares as squares_of


def _a_bloodied_enemy(world: World, eid: int) -> bool:
    """"to a square adjacent to a bloodied enemy" -- there has to be one.

    `p13621c0`'s Requirement. Declared rather than left to the body so the
    row is not offered as a move action that does nothing, and paired with
    a `requires_text` so the audit board can pose it.
    """
    from combat_engine.engine.query import bloodied as _bloodied
    from combat_engine.engine.query import enemies as _enemies

    return any(_bloodied(world, f) for f in _enemies(world, eid))


MARTIAL = [Keyword.MARTIAL]
MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]
PRIMAL_STANCE = [Keyword.PRIMAL, Keyword.STANCE]

_BASICS = (MELEE, RANGED)


def _hold(
    c: Cast,
    held: Effect,
    what: str | Defense,
    value: int,
    *,
    when: Any = None,
) -> None:
    """Hang a modifier on the stance itself, so it goes when the stance does."""
    key = what.value if isinstance(what, Defense) else what
    mod = Mod(what=key, value=value, kind="power", when=when, label=c.ref)
    holder = c.world.get(c.me, Mods) or c.world.add(c.me, Mods())
    holder.items.append(mod)
    held.mods.append((c.me, mod))


def _is_basic(ctx: dict[str, Any]) -> bool:
    return ctx.get("power") in _BASICS


def _helpers(c: Cast, ctx: dict[str, Any]) -> int:
    """How many of my allies are standing next to the creature being hit."""
    foe = ctx.get("target")
    if foe is None:
        return 0
    return len([a for a in c.within(1, of=foe, side="ally") if a != c.me])


def _alone(c: Cast, ctx: dict[str, Any]) -> bool:
    foe = ctx.get("target")
    return foe is not None and not [
        e for e in c.within(1, of=foe, side="enemy") if e != foe
    ]


def _a_shot_to_make(world: World, eid: int) -> bool:
    """"A ranged basic attack **with a weapon**": something to shoot or throw, ready."""
    gear = world.get(eid, Gear)
    return (gear is not None and (gear.ranged or gear.thrown) is not None
            and swung(world, eid, REGISTRY["p13585"]).can_branch(world, eid))


def _two_weapons(world: World, eid: int) -> bool:
    gear = world.get(eid, Gear)
    return gear is not None and gear.two_weapon


def _own_melee_basic(world: World, me: int, ev: Hit) -> bool:
    return ev.attacker == me and ev.power == MELEE and world.turn == me


# -- the shots ---------------------------------------------------------------


# Personal on the card, since what they do is "you make a ranged basic attack". Declared
# with that attack's aim, so that its target is picked as any other shot's is; `swings`
# keeps the roll, and the opening it leaves, the basic attack's own. #2335.


@power(
    "p13585",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL,
    attack=Attack(Pick.BY_WEAPON, vs=AC, past=2),
    swings="ranged",
    requires=_a_shot_to_make,
    requires_text="needs a ranged weapon ready to use",
)
def p13585(c: Cast) -> None:
    """Both clauses about cover and concealment are the header's `past`."""
    c.basic(on=c.target, ranged=True)


@power(
    "p13586",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL,
    attack=Attack(Pick.BY_WEAPON, vs=AC),
    swings="ranged",
    requires=_a_shot_to_make,
    requires_text="needs a ranged weapon ready to use",
)
def p13586(c: Cast) -> None:
    if not c.basic(on=c.target, ranged=True) or not c.landed:
        return
    pick = c.choose(["slide", "prone", "slow"], "the rider on the shot")
    if pick == "slide":
        c.slide(2)
    elif pick == "prone":
        c.prone()
    else:
        c.slowed(until=When.SAVE_ENDS)


@power(
    "p13587",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=STANDARD,
    reach=AreaBurst(1, 20, by_weapon=True),
    target=EACH_OTHER,
    keywords=MARTIAL,
    attack=Attack(Pick.BY_WEAPON, vs=AC, plus=-2),
    swings="ranged",
    requires=_a_shot_to_make,
    requires_text="needs a ranged weapon ready to use",
)
def p13587(c: Cast) -> None:
    """Several ranged attacks, and not an area one: the square is only where they are
    aimed. "Each creature" is friends too. The penalty is held for each shot and taken
    off again; the header's `plus` says it for the chance shown beforehand."""
    if c.target is None or not line_of_effect(c.world, c.me, c.target):
        return
    hurt = c.penalty("attack", 2, on=c.me, until=When.EOT)
    try:
        c.basic(on=c.target, ranged=True)
    finally:
        if hurt is not None:
            c.world.effects.end(hurt, "shot over")


@power(
    "p13588",
    level=0,
    cls="ranger",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10, by_weapon=True),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
)
def p13588(c: Cast) -> None:
    """The hunter's third answer is written here, not on its own row.

    `cf:ranger-hunter-f11` reads *"you can blind the target until the end
    of your next turn, **instead of** immobilizing or dazing it"* -- a
    third answer to the question this body already asks, and no modifier
    can reach into another row's `c.choose`. So it is offered here, gated
    on holding that feature, which is `content/CLAUDE.md`'s `#550`
    arrangement (*"a feat that names one power writes its clause into that
    power"*) applied to a class feature.

    `c.feat(ref)` is the reader for the same reason it is there: it asks
    whether a ref is in `Powers.known`, and a class feature is an ordinary
    row there. The feature row stays declared as the pointer.

    **The blind's clock is the card's and not this row's.** The hold and
    the daze are `SAVE_ENDS`; the hunter's blind is *"until the end of
    your next turn"*, which is `When.EONT`.

    **And it is laid inside `c.credit`**, which is the other half of that
    `#550` arrangement and the half this row shipped without:
    `drivers.every_held_gate_is_credited` caught it. A clause written into
    somebody else's body is attributed to the body unless a credit block
    says otherwise, so without it the effect's `by` reads `p13588` and the
    feature audits SILENT while working perfectly.
    """
    if c.strike():
        c.damage(c.w(), c.dex_mod)
        riders = ["hold", "daze"]
        if c.feat("cf:ranger-hunter-f11"):
            riders.append("blind")
        chose = c.choose(riders, "the rider on the hit")
        if chose == "blind":
            # The blind is the feature's clause, not this row's, so it is
            # laid inside the feature's credit -- without the block the
            # effect's `by` says `p13588` and `cf:ranger-hunter-f11`
            # reports SILENT while working perfectly.
            with c.credit("cf:ranger-hunter-f11"):
                c.blinded(until=When.EONT)
        elif chose == "daze":
            c.dazed(until=When.SAVE_ENDS)
        else:
            c.immobilized(until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(), c.dex_mod)
        c.slowed(until=When.EONT)


@power(
    "p13619",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(DEX, vs=AC),
    once_per_round=True,
    requires=_two_weapons,
    requires_text="must be wielding two melee weapons",
    trigger="you hit with a melee basic attack on your turn",
    on=Trigger(Hit, _own_melee_basic, "you hit with a melee basic attack"),
)
def p13619(c: Cast) -> None:
    """The off hand's dice, which is what the printed parenthesis means."""
    if c.strike():
        c.damage(c.w(hand="off"), c.dex_mod)


# -- the stances -------------------------------------------------------------


@power(
    "p13589",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13589(c: Cast) -> None:
    """`DamageRolled` names no attacker, so "from attacks made against you"
    is narrowed only as far as "damage taken on your own turn". The free
    action to shift is taken as part of the hit rather than offered."""
    held = c.stance()

    def soften(ev: DamageRolled) -> None:
        if ev.target == c.me and c.turn_of() == c.me:
            ev.amount //= 2

    def step(ev: Hit | Miss) -> None:
        if ev.attacker == c.me and c.turn_of() == c.me:
            c.shift(2)

    held.subs.append(c.world.bus.on(DamageRolled, soften, owner=c.me))
    for kind in (Hit, Miss):
        held.subs.append(c.world.bus.on(kind, step, owner=c.me))


@power(
    "p13590",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13590(c: Cast) -> None:
    held = c.stance()

    def lonely(ctx: dict[str, Any]) -> bool:
        return _is_basic(ctx) and _alone(c, ctx)

    _hold(c, held, "attack", 1, when=lonely)
    _hold(c, held, "damage", 1, when=lonely)

    def step(ev: TurnEnd) -> None:
        if ev.actor == c.me:
            c.shift(1)

    held.subs.append(c.world.bus.on(TurnEnd, step, owner=c.me))


@power(
    "p13591",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13591(c: Cast) -> None:
    """Two judgements, and the initiative marker is re-pointed.

    **"Nothing reads an initiative modifier" was the wrong reason.**
    `c.initiative` hands its amount to `Encounter.adjust_initiative`, which
    moves the creature in the order -- `p10605` and `p9329` both write an
    initiative bonus that way, and `lint.py`'s `UNREAD_MODIFIER_KEYS`
    names that verb as the replacement for the unread `"initiative"` key.
    So the verb exists and `c.initiative_bonus()` named nothing missing.

    **And an at-will stance IS assumed before the fight**, which is
    Camille's ruling and is what makes the clause mean anything. Asked
    directly, 2026-11-17:

      > *"as a rule, I think we can assume that characters can activate
      > at-will abilities before combat, but not encounter/daily ones."*

    This one is at-will and costs a minor, and its second benefit reads
    "during your first turn in an encounter" -- so the card expects it
    carried in, which is when a +4 to *initiative checks* applies.

    **So the bonus is laid on `InitiativeRolled` rather than at stance
    time, and that is what keeps it from being stronger than print.**
    `c.initiative` takes effect the moment it is called, so laying it in
    the body would re-splice the order for a stance assumed on turn one --
    where the card modifies a check that is already over. Hung on the event
    instead, it pays out exactly when the stance precedes the roll (the
    ruling's case) and does nothing when it does not (print's case). One
    mechanism, both readings correct, and no gate on which it was.

    "During your first turn" is read as the first round, and "opportunity
    attacks you provoke by moving" as any opportunity attack -- the attack
    context says whether a swing is one, not what caused it."""
    held = c.stance()
    if c.wis_mod > 0:
        for defence in (AC, FORT, REF, WILL):
            _hold(
                c,
                held,
                defence,
                c.wis_mod,
                when=lambda ctx: bool(ctx.get("opportunity")),
            )
    _hold(c, held, "attack", 2, when=lambda ctx: c.world.round <= 1)

    def rolled(ev: InitiativeRolled) -> None:
        if getattr(ev, "actor", 0) == c.me:
            c.initiative(4, on=c.me, kind="power")

    c.watch(InitiativeRolled, rolled, until=When.STANCE, on=c.me,
            label=c.ref)


@power(
    "p13592",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13592(c: Cast) -> None:
    """Learning where hidden bloodied enemies are is knowledge rather than a
    combat effect, and nothing gives one creature another's position."""
    held = c.stance()

    def hurt(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return _is_basic(ctx) and foe is not None and c.bloodied(on=foe)

    _hold(c, held, "attack", 2, when=hurt)


@power(
    "p13593",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13593(c: Cast) -> None:
    """Combat advantage is read off the `Hit` rather than asked again: by
    damage time a one-shot grant has been spent, and the damage context
    carries no advantage flag at all. The two skill bonuses are not combat
    effects."""
    held = c.stance()

    def edge(ev: Hit) -> None:
        result = getattr(ev, "result", None)
        if ev.attacker == c.me and result is not None and result.advantage:
            c.bonus("damage", 2, on=c.me, until=When.EOT, once=True, kind="power")

    held.subs.append(c.world.bus.on(Hit, edge, owner=c.me))


@power(
    "p13594",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13594(c: Cast) -> None:
    held = c.stance()

    def big_foe(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return _is_basic(ctx) and foe is not None and c.size_of(on=foe).squares > 1

    def big_attacker(ctx: dict[str, Any]) -> bool:
        who = ctx.get("attacker")
        return who is not None and c.size_of(on=who).squares > 1

    _hold(c, held, "attack", 2, when=big_foe)
    for defence in (AC, FORT, REF, WILL):
        _hold(c, held, defence, 2, when=big_attacker)


@power(
    "p13595",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13595(c: Cast) -> None:
    """Only the speed is mechanical. There is no long-range band in the
    attack maths to ignore a penalty from, and Perception is a skill."""
    _hold(c, c.stance(), "speed", 2)


@power(
    "p13596",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13596(c: Cast) -> None:
    """A modifier's value is a fixed number, so "the bonus equals the number
    of your allies adjacent to it" is one gated modifier per count."""
    held = c.stance()
    # Whoever would swing: the line is about the square being left. #2390.
    c.no_provoke(until=When.STANCE, when=lambda ctx: bool(
        any(spread(squares_of(c.world, a), 1) & ctx["left"] for a in c.allies())))

    def helped(ctx: dict[str, Any]) -> bool:
        return _is_basic(ctx) and _helpers(c, ctx) >= 2

    _hold(c, held, "attack", 1, when=helped)
    for count in range(2, 9):
        _hold(
            c,
            held,
            "damage",
            count,
            when=lambda ctx, n=count: _is_basic(ctx) and _helpers(c, ctx) == n,
        )


@power(
    "p13620",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13620(c: Cast) -> None:
    """**"Your movement during a charge doesn't provoke" is written now.**
    The old note said `c.no_provoke` "takes a creature and a duration and
    cannot be gated on what you are doing at the time". It takes `when=`
    as well -- and this row was already reading `ctx["charge"]` two lines
    below for its damage bonus, so the key it needed was in use in its own
    body. #1341.

    **`move_kind`, not `charge`.** `c.no_provoke` builds its own context
    for the veto -- `actor`, `provoker`, `why` and `move_kind`, "how and by
    what means the provoker moved" -- and its note records why that key is
    not called `kind`: "one key carried four unrelated vocabularies and a
    gate could not say which it meant", which cost "a wrong bug report and
    three hours". The damage bonus below reads `ctx["charge"]` because the
    **damage** context is a different dictionary, and writing the same
    spelling in both places is the trap that note is about.

    `from_=None`, because the card excuses the movement rather than one
    creature's opening: everything the charge runs past is covered.
    """
    held = c.stance()
    c.no_provoke(
        on=c.me, until=When.STANCE,
        when=lambda ctx: ctx.get("move_kind") == "charge",
    )
    _hold(c, held, "damage", 2, when=lambda ctx: bool(ctx.get("charge")))

    def flatten(ev: Hit) -> None:
        if ev.attacker == c.me and getattr(ev, "charge", False):
            c.prone(on=ev.target)

    held.subs.append(c.world.bus.on(Hit, flatten, owner=c.me))


@power(
    "p13621",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13621(c: Cast) -> None:
    """The move action that shifts you to a bloodied enemy is `p13621c0`,
    declared below and granted while the stance stands.

    **The old note had the diagnosis right and stopped one step short.** It
    said "only `c.grant_row` can, and there is no row to grant" -- so the
    missing thing was the row, not a verb, and the `c<n>` suffix convention
    `Summon.commands` established is what lets one be declared without a
    second entry in the compendium.

    Swimming is a skill.
    """
    held = c.stance()

    def hurt(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        return _is_basic(ctx) and foe is not None and c.bloodied(on=foe)

    _hold(c, held, "attack", 2, when=hurt)
    c.grant_row("p13621c0", on=c.me, until=When.STANCE)


@power(
    "p13622",
    level=0,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
)
def p13622(c: Cast) -> None:
    """The cover and concealment clause wants a standing "ignore cover" on
    the creature; cover is worked out inside `resolve.attack` from the
    board, and only a power's own `ignore_cover` argument turns it off."""
    _hold(c, c.stance(), "speed", 2)


@power(
    "p13621c0",
    level=0,
    cls="",
    usage=AT_WILL,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL_STANCE,
    requires=_a_bloodied_enemy,
    requires_text="a bloodied enemy is standing",
)
def p13621c0(c: Cast) -> None:
    """"You can take a move action to shift up to 3 squares to a square
    adjacent to a bloodied enemy."

    `p13621`'s second bullet, declared as its own row because an extra
    action on the turn is what a row is. `cls=""` so it joins no ranger
    draw -- it is reachable only through the stance's `c.grant_row`.

    **The destination is the constraint and `toward=` is how it is said.**
    `c.shift` ranks destinations by nearness to the named creature, so the
    step ends beside the bloodied enemy when three squares are enough and
    as near as they reach when they are not. Writing it as a square list
    instead would refuse the row outright whenever nothing is in range,
    and the printed line says *up to* 3.

    **The requirement is declared and not only tested in the body**, and
    both halves are load-bearing. `requires=` refuses the row in the menu
    when there is nothing to close on, so it is not offered as an action
    that does nothing. `requires_text=` is what `audit.board`'s
    `bloodied_foe` pose matches on -- every board knob reads text, so a
    `requires=` with no sentence beside it is invisible to all of them and
    the row would report silent while being correct.
    """
    hurt = [f for f in c.enemies() if c.bloodied(on=f)]
    if not hurt:
        return
    quarry = c.choose(hurt, f"{c.ref}: which bloodied enemy to close on")
    if quarry is not None:
        c.shift(3, who=c.me, toward=quarry)
