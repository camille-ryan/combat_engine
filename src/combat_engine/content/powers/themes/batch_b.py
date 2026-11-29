"""Fourteen themes: x7_642, x7_670, x7_872, x7_860, x7_874, x7_921, x7_923,
x7_941, x7_949, x7_980, x7_990, x7_997, x7_1003, x7_1015.

Two things recur across the batch and are decided once here.

**"Primary ability vs. X".** A theme does not know which class took it, so
the printed attack line names no ability and `Attack` has nowhere to put
one: `Attack.bonus_for` raises without either an ability or a printed
bonus, and `Power.hit_chance` calls it, so a header declared that way takes
the AI policy down. Every such row carries `c.ability_for(ref)` as a
`todo=` -- there is no ability to guess at and the whole row hangs off it.

**"Highest ability modifier vs. X"** is a different sentence and is
sayable. Half level, proficiency and enhancement are common to all six
abilities, so the largest of `c.str_ .. c.cha_` is the same number the
printed line means. Those rows roll in the body with `c.attack` and
declare no `attack=`; the header loses its data, which is the cost of the
engine having no way to spell the line.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    CHA,
    DAILY,
    EACH_CREATURE,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    OPPORTUNITY,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    WILL,
    YOU_AND_EACH_ALLY,
    YOU_OR_ONE_ALLY,
    ActionType,
    AdjacencyGained,
    AreaBurst,
    Attack,
    AttackDeclared,
    AttackRolled,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    ConditionEnded,
    DamageApplied,
    DamageRolled,
    DamageType,
    Dropped,
    ForcedMove,
    Hit,
    Initiative,
    InitiativeRolled,
    Keyword,
    Melee,
    MeleeOrRanged,
    Miss,
    Moved,
    MoveEnd,
    MoveStart,
    OpportunityWindow,
    Pick,
    PowerUsed,
    Ranged,
    Relation,
    SavingThrow,
    SkillCheck,
    Summoned,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    World,
    ZoneEntered,
    about_me,
    both,
    by_charge,
    by_keyword,
    by_me,
    by_melee,
    by_ranged,
    closed_on_me,
    either,
    get,
    power,
    targets_me,
)
from combat_engine.engine.components import Defences
from combat_engine.engine.grid import Square, spread
from combat_engine.engine.query import bloodied, holding, light_level
from combat_engine.engine.skills import SKILLS
from combat_engine.engine.types import Light

#: The unnamed attack ability. See the module docstring.
ABILITY = ("c.ability_for(ref)",)

#: Where `_enhanced` remembers its answer for the rest of one use.
_ENHANCED = "_x7_670_enhanced"

MARTIAL = [Keyword.MARTIAL]
ARCANE = [Keyword.ARCANE]
SHADOW = [Keyword.SHADOW]
DIVINE = [Keyword.DIVINE]


def _best(c: Cast) -> int:
    """"Highest ability modifier vs. X", as an attack bonus."""
    return max(c.str_, c.con_, c.dex_, c.int_, c.wis_, c.cha_)


def _best_mod(c: Cast) -> int:
    """"+ your highest ability modifier", on the damage line."""
    return max(c.str_mod, c.con_mod, c.dex_mod, c.int_mod, c.wis_mod, c.cha_mod)


def _half_speed(c: Cast, who: int) -> int:
    return max(1, c.speed_of(who) // 2)


def _bloodied(world: World, eid: int) -> bool:
    """"Requirement: You must be bloodied"."""
    return bloodied(world, eid)


def _rolled(world: World, eid: int) -> int:
    init = world.get(eid, Initiative)
    return 0 if init is None else init.rolled


def _hit_with_a_weapon_this_turn(world: World, eid: int) -> bool:
    """"Requirement: You must have hit an enemy with a weapon attack during
    this turn."

    `query.my_hits_this_turn` walks the log back to this creature's own
    `TurnStart`; the weapon half is each hit's **power header**, because
    `Keyword.WEAPON` is what the card names and not what is in hand -- an
    unarmed strike and a thrown rock are both held weapons by `Gear` and
    neither is a weapon attack.
    """
    from combat_engine.engine.dsl import get
    from combat_engine.engine.query import my_hits_this_turn

    for hit in my_hits_this_turn(world, eid):
        row = get(hit.power)
        if row is not None and Keyword.WEAPON in row.keywords:
            return True
    return False


def _enhanced(c: Cast) -> bool:
    """"Special: You can spend a minor action when you use this power to
    enhance it." Every x7_670 attack row prints one, each naming a different
    enhancement.

    Asked **once per use** rather than once per target. The minor is one
    action, and a close burst 5 would otherwise offer to buy it again for
    every enemy it caught. The answer is remembered on the cast, which works
    because `dsl.use` hands the *same* `Cast` to each target -- it rebinds
    `target` and `index` on one object, which is what makes `c.first` mean
    anything -- so an attribute set on the first pass is still there on the
    last.

    `default=True`: a minor spent on a strict upgrade is nearly always right,
    and `c.may`'s first option is the answer in every headless fight.
    """
    held = getattr(c, _ENHANCED, None)
    if held is not None:
        return bool(held)
    enc = c.world.encounter
    yes = bool(
        enc is not None
        and enc.can_spend(c.me, ActionType.MINOR)
        and c.may("spend a minor action to enhance it")
        and enc.spend(c.me, ActionType.MINOR)
    )
    setattr(c, _ENHANCED, yes)
    return yes


def _unless_adjacent(
    c: Cast, foe: int, who: int
) -> Callable[[dict[str, Any]], bool]:
    """"All creatures that are not adjacent to it have concealment against
    it."

    Concealment is laid on the creature that has it and gated on the attack
    context, which is the idiom `c.conceal`'s own docstring gives for
    "concealment from creatures more than 3 squares away". So this is one
    effect per creature, reading `attacker` to narrow it to the restrained
    one, and re-asking adjacency on every roll rather than closing over who
    was adjacent when the burst went off.

    Laid the other way round -- as a penalty on the restrained creature's
    own attacks -- it would be one effect covering anything that arrives
    later, but concealment and cover take the **larger** of the two and an
    attack penalty adds to both, so a target behind cover would be two
    points harder to hit than the card allows.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("attacker") == foe and who not in c.within(1, of=foe)

    return gate


#: The action kinds that make an attack an opportunity or an immediate one.
_ANSWERING = (
    ActionType.OPPORTUNITY,
    ActionType.IMMEDIATE_INTERRUPT,
    ActionType.IMMEDIATE_REACTION,
)


def _answering(ref: str) -> bool:
    """Is the row named by this ref printed as an opportunity or an
    immediate action?"""
    row = get(ref) if ref else None
    return row is not None and row.action in _ANSWERING


def _vs_opportunity_or_immediate(ctx: dict[str, Any]) -> bool:
    """"A penalty to opportunity action and immediate action attack rolls."

    **The immediate half needed no new key, and the old marker denied
    that.** It read: *"nothing on the context says an attack was an
    interrupt or a reaction, so the second half has no key to read"* --
    true of the keys the context mints itself, and beside the point. The
    context carries `power`, the header of that row carries the `action=`
    it is printed as, and nothing swings a row as an immediate interrupt
    or an immediate reaction except a row printed as one:
    `Encounter.can_spend` charges the immediate budget off exactly
    `p.action`, and `triggers._answers` is the only door. So the declared
    action **is** the answer, and
    `monsters/level_09/soldiers_sa._opp_or_immediate_melee` had been
    reading it for this same printed sentence.

    `opportunity` stays a context flag and is asked first, because that
    one genuinely cannot be derived from the header: an opportunity attack
    is routinely an ordinary standard-action basic attack swung through a
    provocation window, so the row's own `action=` says nothing about it.
    The two halves are asked two ways for that reason and not by accident.

    `granted_via` as well as `power`, which closes the one case reading
    the header alone would miss: a basic attack **handed over** by a row
    that is itself an immediate action. The swing's own ref is the basic
    attack, whose `action=` is standard, and the context says which row
    lent it.
    """
    if ctx.get("opportunity"):
        return True
    return _answering(str(ctx.get("power", ""))) or _answering(
        str(ctx.get("granted_via", ""))
    )


def _tagged(ref: str, kw: Keyword) -> bool:
    """Does the row named by a ref print that keyword?"""
    row = get(ref) if ref else None
    return row is not None and kw in row.keywords


def _one_shot_advantage(
    c: Cast, who: int, kw: Keyword, until: When, weapon: str = "",
) -> None:
    """"The target gains combat advantage on his or her next <kw> attack."

    `c.gains_advantage` is the half the two markers here said was absent:
    it lays the modifier on the **attacker**, so the grant needs no creature
    to be held against, and its gate is handed `power` -- which is how the
    keyword narrowing is asked.

    The one-shot is a latch rather than a parameter. `resolve.attack` sums
    the situational terms *between* the BEFORE and AFTER listeners on
    `AttackDeclared`, so the default AFTER window `c.on_attack` uses sees a
    swing that has already had its advantage -- which makes it the right
    place to spend the grant and the wrong place to lay one.

    **`weapon` narrows it to one weapon in hand**, which `p11750` prints:
    *"the first target you attack with a weapon affected by this power"*.

    **And this paragraph named the wrong context, which made the narrowing
    silently dead.** It read *"the attack context carries `weapon` ... so
    the gate can compare"*. The attack context does carry it; the gate is
    laid on `gains_ca_when`, which `query.has_combat_advantage` reads with
    **`ca_ctx`** -- a different and much smaller dict. Measured before the
    fix: the gate answered True on a context carrying the named weapon,
    False on another weapon, and **False on `ca_ctx` as built**, so the
    grant never paid on any swing. `#1245` is the issue about exactly this
    confusion, and `ca_ctx` carries `weapon` now. The spend reads the same
    key off the event's own `ctx`, which is the attack one and always did.

    Empty means any weapon of the keyword, which is what the other callers
    want.
    """
    spent: list[int] = []

    def mine(ctx: dict) -> bool:
        """The right keyword, and the right weapon if one was named."""
        if not _tagged(str(ctx.get("power", "")), kw):
            return False
        return not weapon or str(ctx.get("weapon", "")) == weapon

    held = c.gains_advantage(
        lambda ctx: not spent and mine(ctx), until=until, on=who,
    )

    def spend(ev: AttackDeclared) -> None:
        if spent or not mine({"power": ev.power,
                              **(getattr(ev, "ctx", None) or {})}):
            return
        spent.append(1)
        c.end_effect(held, on=who, why="spent")

    c.on_attack(spend, by=who, until=until)


def _baited(c: Cast, foe: int, punish: Callable[[], None]) -> None:
    """"Until the end of your next turn, if the target willingly moves more
    than 2 squares or makes an attack, ..." -- three rows of x7_642 print it
    and differ only in what follows.

    **"Willingly" is the `MoveStart` bracket, and `Moved` alone is not it.**
    `movement.forced` steps through `movement.step` like everything else, and
    `step` announces a `Moved` with `kind_` set to "push" -- so counting
    `Moved` by itself makes a shove count against the target, which is the
    one thing the word "willingly" is there to exclude. Only `walk`, `run`,
    `shift` and `teleport` announce a `MoveStart`, so the squares entered
    between one and its `MoveEnd` are the willing ones. `p7014` counts the
    same way and its module docstring is where this is written down.

    Counted **across the whole duration** rather than per move: the card says
    "moves more than 2 squares" and does not say "in a single move", which is
    the narrower reading two other rows in the tree take because their cards
    say "in a single move". It fires once either way.

    The attack half watches `PowerUsed` and not `AttackDeclared`, because an
    attack is announced once per *target*: a burst would otherwise be several
    attacks and the distinction never matters here, but `AttackDeclared`
    would also miss a row that declares an attack it never rolls.
    """
    hold = c.effect(f"{c.ref} bait", until=When.EONT, on=foe)
    if hold is None:
        return
    walking = [False]
    steps = [0]
    done = [False]

    def fire() -> None:
        if done[0]:
            return
        done[0] = True
        punish()

    def opened(ev: MoveStart) -> None:
        if ev.actor == foe:
            walking[0] = True

    def closed(ev: MoveEnd) -> None:
        if ev.actor == foe:
            walking[0] = False

    def stepped(ev: Moved) -> None:
        if ev.actor != foe or not walking[0]:
            return
        steps[0] += 1
        if steps[0] > 2:
            fire()

    def swung(ev: PowerUsed) -> None:
        row = get(ev.power) if ev.actor == foe else None
        if row is not None and row.is_attack:
            fire()

    bus = c.world.bus
    hold.subs.append(bus.on(MoveStart, opened, window=Window.BEFORE, owner=c.me))
    hold.subs.append(bus.on(Moved, stepped, owner=c.me))
    hold.subs.append(bus.on(MoveEnd, closed, owner=c.me))
    hold.subs.append(bus.on(PowerUsed, swung, owner=c.me))


# ==========================================================================
# x7_642 -- a martial theme; its rows deal poison
# ==========================================================================


@power(
    "p11749",
    level=0,
    cls="x7_642",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL, Keyword.WEAPON, Keyword.POISON],
    attack=Attack(Pick.PRIMARY, vs=AC),
)
def p11749(c: Cast) -> None:
    """1[W] plus 5 poison, and a trip that waits for the target to move or
    swing.

    **No ability modifier on the damage line**, which is the card and not an
    omission: this one prints "1[W] damage plus 5 poison damage" while the
    level 9 row of the same theme prints "2[W] + ability modifier", so the
    absence is deliberate where it appears.

    The two amounts are dealt as two blows because the card prints them as
    two amounts of two types -- poison resistance takes the second and has
    no claim on the first.
    """
    if not c.strike():
        return
    c.damage(c.w(1))
    c.flat(5, dtype=DamageType.POISON)
    foe = c.target
    if foe is None:
        return

    def trip() -> None:
        c.prone(on=foe)
        c.immobilized(until=When.EOTNT, on=foe)

    _baited(c, foe, trip)


@power(
    "p11750",
    level=2,
    cls="x7_642",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
)
def p11750(c: Cast) -> None:
    """An invisible weapon has no combat consequence of its own, so the row
    is the combat advantage it buys on one future weapon attack -- and
    `c.gains_advantage` does hold that, which the old marker denied.

    **The weapon narrowing is written, and the marker named the right
    thing: the key, not the verb.** It said the attack context "is built
    without it -- 23 keys and no weapon". It has 35 now and `weapon` is
    among them, beside `group`.

    **But the attack context is not the one this gate is handed**, and
    reading the marker as being about it is what left the clause dead for
    as long as it looked finished. `c.gains_advantage` lays a
    `gains_ca_when` modifier, which `query.has_combat_advantage` reads
    with `ca_ctx` -- four keys, not 35. Measured: the gate answered False
    on every real swing. `ca_ctx` carries `weapon` now and the clause
    pays, with the narrowing intact: on this row's board the caster has
    no advantage against foe 3, gains it swinging the named weapon, and
    does not swinging another. `#1245`.

    So the row names the weapon it was cast on: `query.holding` is what the
    printed target line comes to -- *"one weapon you're holding"* -- and
    `c.choose` picks when there is more than one, which is the only case
    where the two readings part company at all.

    The invisibility has no combat consequence of its own, which is why
    this row is the combat advantage it buys. `resolve.ctx(origin=)` on
    `p16653` and `resolve.ctx(from_attack=)` on `m115743a0` still want
    their own keys; those two are not this one.
    """
    arms = [w for w in holding(c.world, c.me) if getattr(w, "ref", "")]
    if not arms:
        return
    picked = (arms[0] if len(arms) == 1
              else c.choose(arms, f"{c.ref}: which weapon goes unseen"))
    if picked is None:
        return
    _one_shot_advantage(
        c, c.me, Keyword.WEAPON, When.ENCOUNTER,
        weapon=str(getattr(picked, "ref", "")),
    )


@power(
    "p11751",
    level=3,
    cls="x7_642",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL, Keyword.WEAPON, Keyword.POISON],
    attack=Attack(Pick.PRIMARY, vs=AC),
)
def p11751(c: Cast) -> None:
    """The level 0 row one step up: 2[W], and the bait pays a daze."""
    if not c.strike():
        return
    c.damage(c.w(2))
    c.flat(5, dtype=DamageType.POISON)
    foe = c.target
    if foe is None:
        return
    _baited(c, foe, lambda: c.dazed(until=When.EOTNT, on=foe))


@power(
    "p11754",
    level=5,
    cls="x7_642",
    usage=DAILY,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[
        Keyword.MARTIAL, Keyword.WEAPON, Keyword.POISON, Keyword.RELIABLE,
    ],
    attack=Attack(Pick.PRIMARY, vs=AC),
)
def p11754(c: Cast) -> None:
    """A poison burn, and a -4 on the one saving throw that follows its first
    tick.

    **The penalty goes on the burn's own `save_mod`, not on a `"save"`
    modifier.** The printed line narrows it to saves *against the ongoing
    damage*, and a modifier under that key applies to every save the creature
    makes -- including the one that would end an unrelated hold.

    It is handed back inside the `SavingThrow` listener. `Effects._on_turn_end`
    computes `bonus` before it announces the event, so the roll being
    announced has already had the -4 and the next one has not.

    Tied to the tick rather than laid up front. The two are equivalent today
    because ongoing damage is dealt at the start of a turn and the save is
    made at its end, so the first save always follows the first tick -- but
    that is an ordering, not the sentence the card prints.
    """
    if not c.strike():
        return
    c.damage(c.w(2))
    foe = c.target
    if foe is None:
        return
    c.slowed(until=When.SOTNT)
    burn = c.ongoing(5, DamageType.POISON)
    if burn is None:
        return
    burned = [False]
    spent = [False]

    def ticked(ev: DamageApplied) -> None:
        if burned[0] or ev.target != foe or ev.detail != str(burn):
            return
        burned[0] = True
        burn.save_mod -= 4

    def rolled(ev: SavingThrow) -> None:
        if not burned[0] or spent[0] or ev.actor != foe:
            return
        if ev.against != str(burn):
            return
        spent[0] = True
        burn.save_mod += 4

    bus = c.world.bus
    burn.subs.append(bus.on(DamageApplied, ticked, owner=c.me))
    burn.subs.append(bus.on(SavingThrow, rolled, owner=c.me))


@power(
    "p11762",
    level=6,
    cls="x7_642",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
)
def p11762(c: Cast) -> None:
    """Coat the weapon; the next creature hit by a *melee* attack with it
    takes the vulnerability.

    `c.apply_poison(once=True)` would spend the coating on a thrown hit
    with the same weapon, which the printed line does not, so the hold is
    kept open and the melee test is made inside the bite.
    """
    spent: list[int] = []

    def bite(ev: Hit) -> None:
        if spent or not by_melee(c.world, c.me, ev):
            return
        spent.append(1)
        c.vulnerable(5, DamageType.POISON, on=ev.target, until=When.EONT)

    c.apply_poison(bite, until=When.ENCOUNTER, once=False)


@power(
    "p11763",
    level=7,
    cls="x7_642",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL, Keyword.WEAPON, Keyword.POISON],
    attack=Attack(Pick.PRIMARY, vs=AC),
)
def p11763(c: Cast) -> None:
    """The same bait again, paying weakened."""
    if not c.strike():
        return
    c.damage(c.w(2))
    c.flat(5, dtype=DamageType.POISON)
    foe = c.target
    if foe is None:
        return
    _baited(c, foe, lambda: c.weakened(until=When.EOTNT, on=foe))


@power(
    "p11766",
    level=9,
    cls="x7_642",
    usage=DAILY,
    action=STANDARD,
    reach=MeleeOrRanged(1, 20, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[
        Keyword.MARTIAL, Keyword.WEAPON, Keyword.POISON, Keyword.RELIABLE,
    ],
    attack=Attack(Pick.PRIMARY, vs=AC),
)
def p11766(c: Cast) -> None:
    """A poison burn that cannot be shrugged off on the turn it first bites.

    **`c.unsave` is the wrong verb.** It makes the save *fail*, and a failed
    save is what runs an effect's `escalate`; "cannot make a saving throw" is
    the save not happening at all. `Effects._on_turn_end` reads
    `rolled.cancelled` and leaves the effect exactly as it was, which is the
    printed outcome, so this cancels the `SavingThrow` instead.
    """
    if not c.strike():
        return
    c.damage(c.w(2), c.attack_mod)
    foe = c.target
    if foe is None:
        return
    burn = c.ongoing(5, DamageType.POISON)
    if burn is None:
        return
    burned = [False]
    blocked = [False]

    def ticked(ev: DamageApplied) -> None:
        if burned[0] or ev.target != foe or ev.detail != str(burn):
            return
        burned[0] = True

    def rolled(ev: SavingThrow) -> None:
        if not burned[0] or blocked[0] or ev.actor != foe:
            return
        if ev.against != str(burn):
            return
        blocked[0] = True
        ev.cancel("cannot save against it this turn")

    bus = c.world.bus
    burn.subs.append(bus.on(DamageApplied, ticked, owner=c.me))
    burn.subs.append(bus.on(SavingThrow, rolled, owner=c.me))


@power(
    "p11769",
    level=10,
    cls="x7_642",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.MARTIAL, Keyword.STANCE],
)
def p11769(c: Cast) -> None:
    """The stance's whole content is moving the square a weapon attack is
    measured from: an adjacent enemy's square, for as long as the stance
    stands.

    **Re-pointed off `c.area_origin()`, which is other rows' gap and not
    this one.** That symbol means "move where a declared *area* is
    centred", and the two rows carrying it -- `i1531p1` and `x2_117` --
    both say so in their own words. This row declares no area: it moves
    the square a melee or ranged weapon line is *measured* from, which is
    a different reader. `items/implement_a.py` already spells out why
    these do not share a symbol -- a verb that moved an area's centre
    would leave this row exactly as refused while reporting it ready.

    **And "nothing holds it for a duration" was wrong.** `c.cast_from`
    holds exactly that, by borrowing another creature's square through
    `Relation.CASTS_FROM`, which is right here because the square the card
    names is the one an enemy is standing in. What refuses this row is one
    line in `dsl.measured_from`: the borrowed square is honoured only for
    `ranged`, `area_burst` and `wall` lines, and this theme's weapon
    attacks are `MeleeOrRanged(..., by_weapon=True)`, whose `kind` is
    `melee`. So the melee line never borrows.

    It is a parameter on the verb rather than a widening of the reader
    because the restriction is *correct* for the rows already calling it:
    both of their printed lines say "your **ranged and area** attacks", so
    opening melee lines to every caller would make those rows stronger
    than print.

    **Both halves are written now, and the paragraph above is the
    specification they were written to.** It said the row was left
    `todo=` for two measured reasons and that the adjacency proviso was
    "the row's to write, on the day the melee half exists". That day is
    this commit.

    `melee=True` is the parameter this docstring asked for by name:
    `dsl._lenders` allows `ranged`, `area_burst` and `wall` by default
    because both rows already borrowing print *"your ranged and area
    attacks"*, and the word on the relation opens the melee line for this
    caster alone.

    `optional=True` because the card says *"you **can** use"*: the stance
    offers the enemy's square, it does not impose it, and a fighter forced
    to measure from the creature it is standing next to would sometimes be
    worse off than the card leaves them.

    **The adjacency proviso is the `TurnStart` refresh**, which is the
    half `c.cast_from` cannot carry: the borrow lapses only when the
    lender leaves the board or goes out of line of effect, where this card
    wants the enemy *adjacent*. So every borrow is dropped and re-laid on
    whoever is adjacent now, at the top of each of the caster's turns. An
    enemy that walks away stops lending at the next refresh rather than
    the instant it moves, which is the honest limit of a turn-grained
    hook and is said here rather than left to be discovered.

    `c.stance` holds it, so taking another stance ends this one -- which
    is what makes a stance a stance, and is why the borrows hang off the
    stance's own effect rather than an encounter clock.
    """
    from combat_engine.engine.types import Relation

    held = c.stance()

    def lend() -> None:
        """Drop every borrow and re-lay it on whoever is adjacent now."""
        for was in list(c.world.relations.targets(Relation.CASTS_FROM, c.me)):
            c.world.relations.clear(Relation.CASTS_FROM, c.me, was, "not adjacent")
        for foe in sorted(c.enemies()):
            if c.distance(foe) <= 1:
                c.cast_from(foe, until=When.STANCE, optional=True, melee=True)

    lend()

    def refresh(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor == c.me:
            lend()

    c.watch(TurnStart, refresh, until=When.STANCE, on=c.me, label=c.ref)
    return held


# ==========================================================================
# x7_670 -- an arcane misdirector
# ==========================================================================


@power(
    "p12338",
    level=0,
    cls="x7_670",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=WILL),
)
def p12338(c: Cast) -> None:
    """Psychic damage, and somebody on your side drops out of that
    creature's sight.

    `side="team"` and not `"ally"`: the card says "you **or** one ally", and
    `"ally"` deliberately leaves the caster out.

    The Special's slide is bought before the attack is rolled and paid for
    either way, which is what "when you use this power" says -- the minor
    buys the enhanced version of the card, not a hit.
    """
    better = _enhanced(c)
    if not c.strike():
        return
    c.damage("1d10", c.attack_mod, dtype=DamageType.PSYCHIC)
    foe = c.target
    if foe is None:
        return
    if better:
        c.slide(1)
    who = c.choose(c.within(10, side="team"), "who it cannot see")
    if who is not None:
        c.invisible(to=foe, on=who, until=When.EONT)


@power(
    "p12339",
    level=2,
    cls="x7_670",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=YOU_OR_ONE_ALLY,
    keywords=ARCANE,
)
def p12339(c: Cast) -> None:
    """Combat advantage held for one future arcane attack. The old marker
    read `c.grants_advantage`, which is about a creature *granting* it;
    `c.gains_advantage` is the mirror and lays it on the attacker, so there
    is no creature to name. See `_one_shot_advantage`."""
    who = c.target
    if who is None:
        return
    _one_shot_advantage(c, who, Keyword.ARCANE, When.EONT)


@power(
    "p12340",
    level=3,
    cls="x7_670",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(5),
    target=EACH_ENEMY,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.RADIANT],
    attack=Attack(Pick.PRIMARY, vs=FORT),
)
def p12340(c: Cast) -> None:
    """A shift either side of the blast, then slowed and clumsy out of turn.

    "Before or after the attack" is a choice with nowhere to be offered: the
    body runs once the blast's targets are already chosen, so after is the
    half that survives, and `c.first` keeps it to one shift for the whole
    blast rather than one per enemy caught.

    **The printed penalty is whole now** -- both the opportunity half and
    the immediate half. See `_vs_opportunity_or_immediate` for why the
    second one needed nothing built, and for what the old marker on this
    row got wrong.

    **The Special is written, and its marker had gone stale under it.** The
    marker read `c.no_reactions()` and the note under it said the immediate
    half could not be said, because `query.can_react` reads *conditions and
    nothing else*. That stopped being true when `#1285` landed
    `c.no_immediate`, which files an ordinary modifier that `can_react`
    reads beside the conditions -- and `c.no_immediate`'s own docstring
    names **this row** as the case its `attacks=True` was built for. So the
    verb arrived for this clause and nothing came back to spend it.

    *"The target cannot make opportunity attacks or immediate action
    attacks until the end of your next turn **instead of** taking a penalty
    to attack rolls"* is two calls and a fork:

    * the **opportunity** half cancels the `OpportunityWindow` whose
      `actor` is the target, in `Window.BEFORE`, before it opens;
    * the **immediate** half is `c.no_immediate(attacks=True)`, and the
      `attacks=` is load-bearing. A bare `c.no_immediate` denies every
      immediate action, where this card stops only the *attacks* -- a row
      stronger than its printed line, which three other rows record
      rejecting the verb over.

    **"Instead of" is a fork and not an addition**, which is the half worth
    asserting: the enhanced version must *not* also carry the -4, or the
    minor buys a strictly better card than the page prints.
    `f2029` is the written sibling and carries the same two calls for the
    same printed sentence.
    """
    # Bought before the roll and paid for either way -- "when you use this
    # power" buys the enhanced card, not a hit. Asked once per use, which
    # a close blast 5 needs: see `_enhanced`.
    better = _enhanced(c)
    if c.first:
        c.shift(3)
    if not c.strike():
        return
    c.damage("1d8", c.attack_mod, dtype=DamageType.RADIANT)
    c.slowed(until=When.EONT)
    victim = c.target
    if not better or victim is None:
        c.penalty("attack", 4, until=When.EONT,
                  when=_vs_opportunity_or_immediate)
        return

    # **The Special, which is a trade: the refusal replaces the penalty.**
    # Returning above rather than laying both is the whole of "instead of".
    def refuse(ev: OpportunityWindow) -> None:
        if ev.actor == victim:
            ev.cancel(f"{c.ref}: cannot make opportunity attacks")

    c.watch(OpportunityWindow, refuse, until=When.EONT,
            window=Window.BEFORE, on=victim,
            label=f"{c.ref} refuses openings")
    c.no_immediate(on=victim, until=When.EONT, attacks=True)


@power(
    "p12341",
    level=5,
    cls="x7_670",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(5),
    target=EACH_ENEMY,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=WILL),
    narrative=("skill:arcana",),
)
def p12341(c: Cast) -> None:
    """Psychic damage and a deafening, with the attack penalty on the same
    saving throw.

    **"Save ends both" is one roll, so it has to be one clock.** The penalty
    is laid `until=When.ENCOUNTER` -- where a save-ends effect ends up anyway
    if nothing ever saves -- and the deafening's `on_end` takes it away, so
    the single save clears the pair. Two save-ends effects would be two rolls
    and the card prints one.

    The Special -- 5 psychic each time it fails a saving throw against this
    power -- is `Effect.escalate`, which is run by `Effects._on_turn_end` on
    exactly a failed save and not on a cancelled one.

    The Miss clause's other half is a -2 to any check made to work out what
    you did. That is an arcana check about a circumstance, and nothing on a
    board rolls one, so the penalty has nowhere to go and nothing is missing.

    **The marker is gone and the row is whole.** It named
    `resolve.attack(immediate=)`, for the "and immediate action attack
    rolls" half of the penalty; that half is read off the attacking row's
    declared `action=` instead, which is how every other row in the tree
    printing this sentence reads it. See `_vs_opportunity_or_immediate`.
    """
    better = _enhanced(c)
    if not c.strike():
        c.half_damage("1d10", c.attack_mod, dtype=DamageType.PSYCHIC)
        return
    c.damage("1d10", c.attack_mod, dtype=DamageType.PSYCHIC)
    foe = c.target
    if foe is None:
        return
    hold = c.condition(
        Condition.DEAFENED,
        until=When.SAVE_ENDS,
        escalate=(
            (lambda _eff: c.flat(5, dtype=DamageType.PSYCHIC, on=foe))
            if better
            else None
        ),
    )
    pen = c.penalty(
        "attack", 2, until=When.ENCOUNTER, when=_vs_opportunity_or_immediate
    )
    if hold is not None and pen is not None:
        hold.on_end.append(lambda: c.end_effect(pen))


@power(
    "p12342",
    level=6,
    cls="x7_670",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=YOU_OR_ONE_ALLY,
    keywords=ARCANE,
)
def p12342(c: Cast) -> None:
    """Two extra squares on the target's next shift, and concealment for
    taking it.

    **`on=who`, and that is the whole reason `c.extend_every` reads the
    *mover's* squares rather than the caster's.** The target is an ally,
    so a store keyed to `c.me` -- which is what `c.squares_for` reads --
    would lengthen the wrong creature's shift. `Cast._who` defaulting to
    the target is the commonest mistake in this tree; here the default is
    what the card wants and it is passed explicitly anyway, because the
    distinction is the point.

    **"The next time" is spent in the watcher, not in the engine.** The
    extension is ended inside the same `Moved` callback that pays the
    concealment, so it needs no one-shot in `Powers.extra_squares`: the
    shift has already resolved by the time an `AFTER` watch runs, so the
    squares were available for it and are gone before a second one. The
    existing `done` guard was already the right shape -- it only had
    nothing to spend.

    Laid `until=When.EONT` as well, so an ally who never shifts does not
    carry the squares into the next turn."""
    who = c.target
    if who is None:
        return
    longer = c.extend_every("shift", 2, on=who, until=When.EONT)
    done: list[int] = []

    def shifted(ev: Moved) -> None:
        if done or ev.actor != who or getattr(ev, "kind_", "") != "shift":
            return
        done.append(1)
        c.conceal(on=who, until=When.EOTNT)
        if longer is not None:
            c.end_effect(longer)

    c.watch(Moved, shifted, until=When.EONT)


@power(
    "p12343",
    level=7,
    cls="x7_670",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_ENEMY,
    keywords=[
        Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.PSYCHIC,
        Keyword.TELEPORTATION,
    ],
    attack=Attack(Pick.PRIMARY, vs=REF),
)
def p12343(c: Cast) -> None:
    """Psychic damage, and the target cannot see past two squares.

    The move is `c.first` for the same reason as `p12340`'s, and after the
    attack for the same reason. The Special turns it into a teleport, which
    is the whole of the enhancement.
    """
    better = _enhanced(c)
    if c.first:
        c.teleport(2) if better else c.shift(2)
    if not c.strike():
        return
    c.damage("1d10", c.attack_mod, dtype=DamageType.PSYCHIC)
    c.sight_range(2, until=When.EONT)


@power(
    "p12344",
    level=9,
    cls="x7_670",
    usage=DAILY,
    action=STANDARD,
    reach=AreaBurst(1, 10),
    target=EACH_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(Pick.PRIMARY, vs=FORT),
)
def p12344(c: Cast) -> None:
    """Restrained, and half-blind while it is.

    The concealment hangs off the restraint's `on_end` so that the one save
    the card prints clears all of it -- see `p12341` for why, and
    `_unless_adjacent` for why it is laid one creature at a time.

    The Special is a -2 to saving throws against this power, which is the
    hold's own `save_mod` -- narrowed to this effect, where a `"save"`
    modifier would apply to every roll the creature made.

    "The target cannot teleport" is written now, as
    `c.forbid(keyword=Keyword.TELEPORTATION)`. The note here said `c.forbid`
    "takes one row's ref, and this forbids every row carrying a keyword" --
    which was the gap, and is the reading `#487` built. It rides the same
    `save_mod`-bearing hold, so the one printed save clears the restraint,
    the concealment and this together.
    """
    better = _enhanced(c)
    if not c.strike():
        c.half_damage("2d6", c.attack_mod, dtype=DamageType.PSYCHIC)
        c.immobilized(until=When.SAVE_ENDS)
        return
    c.damage("2d6", c.attack_mod, dtype=DamageType.PSYCHIC)
    foe = c.target
    if foe is None:
        return
    hold = c.condition(
        Condition.RESTRAINED, until=When.SAVE_ENDS, save_mod=-2 if better else 0
    )
    if hold is None:
        return
    c.forbid(keyword=Keyword.TELEPORTATION, on=foe, until=When.SAVE_ENDS)
    for other in c.within(30, of=foe, side="other"):
        veil = c.conceal(
            on=other, until=When.ENCOUNTER, when=_unless_adjacent(c, foe, other)
        )
        if veil is not None:
            hold.on_end.append(lambda v=veil: c.end_effect(v))


@power(
    "p12345",
    level=10,
    cls="x7_670",
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=ARCANE,
)
def p12345(c: Cast) -> None:
    """Seeing and hearing from another creature's square is not narrative
    -- line of sight is what an attack is measured with -- and nothing
    moves where a creature's senses sit. `c.sight_range` changes how far,
    not from where.

    **`c.cast_from` is the near-miss and this row was right to refuse
    it.** That verb borrows another creature's square through
    `Relation.CASTS_FROM`, read in `dsl.measured_from` -- so the borrowed
    square decides the line *and the range* of a ranged or area attack.
    This card moves the senses and says nothing about where an attack
    comes from, so laying that verb would have measured this character's
    ranged attacks from a creature ten squares away: stronger than print,
    in the direction the card is careful about.

    `c.see_from` is the verb that fits. It writes `Senses.sight_from_who`,
    which `query.sight_squares` reads ahead of the square-valued
    `sight_from`, and `query.squares` still answers what a power may
    reach -- so the eye travels and the firing position does not.

    **A body rather than a square, because this one is save-ends.**
    `c.line_of_sight_from` already lent a bare square and would have been
    right for one turn: a lent square stays where it was put, and this
    card's eye is in a creature that walks. Freezing it at the moment of
    the cast would have gone quietly wrong from the second turn on.

    **The target rolls the save, not the caster.** The sense sits on the
    caster -- they are the one seeing -- and the card targets a creature
    and prints "(save ends)", so the creature being looked through is what
    shakes it off. `Effect.saver` is the split, and without it the caster
    would be saving against their own power.

    The Aftereffect is the same sight again on a turn clock, which is what
    `c.aftereffect` is for."""
    held = c.see_from(c.target, until=When.SAVE_ENDS)
    c.aftereffect(held, lambda: c.see_from(c.target, until=When.EONT))


# ==========================================================================
# x7_872 -- a martial survivor
# ==========================================================================


@power(
    "p14209",
    level=2,
    cls="x7_872",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger="you would make an Intelligence- or Wisdom-based check",
    out_of_combat=True,
)
def p14209(c: Cast) -> None:
    """Substituting one skill for another changes which check is rolled and
    never whether anything on a board happens."""


@power(
    "p14210",
    level=6,
    cls="x7_872",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger="you are subjected to a pull, a push or a slide",
    on=Trigger(ForcedMove, targets_me, "you are pushed, pulled or slid"),
)
def p14210(c: Cast) -> None:
    """The surge is spent whether or not the shift finds anywhere to go --
    the card charges for the negation, not for the movement."""
    c.spend_surge(on=c.me)
    c.cancel()
    c.shift(3, who=c.me)


def _my_save_failed(world: World, me: int, ev: SavingThrow) -> bool:
    return ev.actor == me and not ev.saved


@power(
    "p14211",
    level=10,
    cls="x7_872",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger="you fail a saving throw",
    on=Trigger(SavingThrow, _my_save_failed, "you fail a saving throw"),
)
def p14211(c: Cast) -> None:
    """The surge buys the success, and the write is `c.unsave`'s own door
    read the other way.

    **"Nothing anywhere writes `saved = True`" was false when it was
    written.** `durations.save` announces the throw and then reads it back
    -- `saved = rolled.saved`, and the effect ends if it is True -- which
    is the whole of what `c.unsave` sets `ev.saved = False` through. Ten
    content rows already write the success direction; `p4063` is the
    nearest.

    A declared `on=Trigger(...)` reaches it as surely as a `c.watch` does.
    `triggers.WINDOW_OF` puts an `action=NONE` row with a printed Trigger
    in `Window.AFTER`, and `Bus.emit` runs that window before it returns
    the event -- so the body runs inside the emit `durations.save` is
    still waiting on, and `c.trigger` is that live event.

    **The surge is paid first and the success only follows if it was.**
    Flipping first would hand a character with no surges left a free save.
    Nothing refuses the *offer* for want of one -- the card prints no
    Requirement -- so that is the one way this can cost its encounter use
    and pay nothing, and it is what the page says.
    """
    ev = c.trigger
    if ev is None or not c.spend_surge(on=c.me):
        return
    ev.saved = True


# ==========================================================================
# x7_860 -- a martial rallier
# ==========================================================================


@power(
    "p14159",
    level=0,
    cls="x7_860",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(3),
    target=Target("ally", 2),
    keywords=MARTIAL,
)
def p14159(c: Cast) -> None:
    c.shift(2, who=c.target)
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 2, kind="power", until=When.EONT)


@power(
    "p14160",
    level=2,
    cls="x7_860",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
)
def p14160(c: Cast) -> None:
    """+5 to an Intimidate check until the end of the encounter.

    **"The bonus is laid because it can be, but the row is inert: no
    Intimidate check is rolled on a board" -- and one is.** `p16414`
    triggers on exactly that check, so the bonus has a reader and the reader
    can fire in a fight. Found by #633's gate, which caught this row laying
    an effect while declaring it had nothing to say.

    Standing in for a Bluff or a Diplomacy check is still the narrative part
    and is still not written: the card offers the substitution and nothing
    in a fight asks for either, so there is no moment to hang it on."""
    c.bonus("skill:intimidate", 5, kind="power", on=c.me, until=When.ENCOUNTER)


def _my_save_succeeded(world: World, me: int, ev: SavingThrow) -> bool:
    return ev.actor == me and bool(ev.saved)


@power(
    "p14161",
    level=6,
    cls="x7_860",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=ONE_ALLY,
    keywords=MARTIAL,
    trigger="you succeed on a saving throw",
    on=Trigger(SavingThrow, _my_save_succeeded, "you succeed on a saving throw"),
)
def p14161(c: Cast) -> None:
    c.save(on=c.target, bonus=2)


def _ally_rolled_lower(world: World, me: int, ev: InitiativeRolled) -> bool:
    from combat_engine.engine.query import distance_between, team

    who = ev.actor
    if who == me or team(world, who) is not team(world, me):
        return False
    if distance_between(world, me, who) > 5:
        return False
    return _rolled(world, who) < _rolled(world, me)


@power(
    "p14162",
    level=10,
    cls="x7_860",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=ONE_ALLY,
    keywords=MARTIAL,
    trigger="an ally rolls a lower initiative check than yours",
    on=Trigger(InitiativeRolled, _ally_rolled_lower, "an ally rolls lower"),
)
def p14162(c: Cast) -> None:
    """"Improves to" is a set, and `c.initiative` adds, so the row hands
    over exactly the gap between the two counts."""
    who = c.target
    if who is None:
        return
    gap = _rolled(c.world, c.me) - _rolled(c.world, who)
    if gap > 0:
        c.initiative(gap, on=who)


# ==========================================================================
# x7_874 -- a shadow blinker
# ==========================================================================


@power(
    "p14212",
    level=0,
    cls="x7_874",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=SHADOW,
    )
def p14212(c: Cast) -> None:
    """Blindsight 10 is the whole row, until the end of your next turn.
    `c.truesight` is a different sense and `c.see_invisible` is narrower
    than either, which is why neither was used as a stand-in."""
    c.blindsight(10, until=When.EONT)


@power(
    "p14213",
    level=2,
    cls="x7_874",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=SHADOW,
    trigger="you reappear after using any teleportation power",
    on=Trigger(
        PowerUsed,
        both(about_me, by_keyword(Keyword.TELEPORTATION)),
        "you use a teleportation power",
    ),
)
def p14213(c: Cast) -> None:
    """The three states and their "until you attack" end are exact.

    **Both hiding clauses are written now, and the history is worth
    keeping because this note has been wrong in both directions.** It once
    said the any-cover half "needs nothing", reading a version of
    `actions._hiding` that no longer existed; the symbol was then put
    back. It claimed the hide is offered to anybody
    with "any cover and any concealment, partial included, with no
    superior-cover test anywhere". `_hiding` has required
    `cover_between(...) is Cover.SUPERIOR or concealment_of(...) is
    Cover.SUPERIOR` since `#997`, and its own docstring quotes the printed
    rule it is enforcing -- *"you can make a Stealth check against an
    enemy only if you have superior cover or total concealment"*. So *"you
    can make Stealth checks to become hidden if you have **any** cover or
    concealment"* is a real relaxation of a real threshold, and it is the
    **same** gap `cf:rogue-scoundrel-f1s2` carries, which is why this row
    now shares that card's symbol rather than minting a synonym.

    A stale docstring and not a stale marker: the row was marked, both
    cards had found the gap, and this one talked itself out of half of it.

    **"To remain hidden" does need nothing**, and that half of the old
    note survives: `c.hide` runs until the creature attacks and
    re-measures no cover in between.

    **The ally half is a second symbol, and the direction matters.**
    `cover_between` counts creature bodies only on a ranged attack and
    only the target's own allies -- its docstring says so -- and `_hiding`
    asks it with `ranged` left False, so an ally standing in the way is no
    cover for hiding. This card wants that to **count** (*"you can use
    cover granted by your allies both to become hidden and to remain
    hidden"*); `cf:rogue-scoundrel-f1s2` prints the opposite and wants it
    **excluded**. One parameter carrying both is fine -- they are two
    values of it -- but it is not the same gap as the threshold, so it is
    not the same symbol: lowering the threshold would report this row
    ready with the ally clause still unsayable.

    **Re-pointed off `c.stay_hidden()` before this.** That symbol was doing
    duty for three different needs and one of them -- re-hiding after a
    missed attack -- is met by the `AttackDeclared` AFTER window and never
    wanted a verb at all (`f1396`). One symbol for three needs cannot go
    green correctly for any of them. #390."""
    held = [
        c.insubstantial(on=c.me, until=When.EONT),
        c.phasing(on=c.me, until=When.EONT),
        c.vulnerable(5, DamageType.RADIANT, on=c.me, until=When.EONT),
    ]

    def ends(ev: object) -> None:
        for eff in held:
            c.end_effect(eff, on=c.me, why="attacked")

    # **Both hiding clauses, and they are two keys.** The threshold --
    # "Stealth checks to become hidden if you have any cover or
    # concealment" -- and the ally clause, which `query.cover_between`
    # could not say at all: it counts creature bodies only for a ranged
    # attack, so an ally standing in the line was never cover for a hide.
    held.append(c.hides_with_cover(ally=True, on=c.me, until=When.EONT))

    c.on_attack(ends, by=c.me, once=True, until=When.EONT)


@power(
    "p14214",
    level=6,
    cls="x7_874",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=SHADOW,
    trigger="you hit an enemy with an attack",
    on=Trigger(Hit, by_me, "you hit an enemy with an attack"),
)
def p14214(c: Cast) -> None:
    """Partial concealment is `c.conceal` untotalled."""
    c.conceal(on=c.me, until=When.EONT)
    who = getattr(c.trigger, "target", None)
    if who is not None:
        c.grants_advantage(on=who, to=c.me, until=When.EONT)


@power(
    "p14216",
    level=10,
    cls="x7_874",
    usage=DAILY,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.SHADOW, Keyword.TELEPORTATION],
)
def p14216(c: Cast) -> None:
    """The opening teleport, with the printed requirement on it.

    **"The dim-light restriction has no lighting to read" was the note and
    is wrong**: `query.light_level` reads `Grid.light` and any darkening
    zone. `c.teleport(into=)` carries it. #685.

    The standing once-a-round 3-square teleport is the clause that stays
    dropped. It is an action `actions.legal` does not know, and
    `c.grant_action` changes the *cost* of an ordinary thing rather than
    adding a kind -- `actions.GRANTABLE` is the authority and its twelve
    words are `shift`, `stand`, `mount`, `escape` and the like, with no
    teleport among them, and the verb raises on a word with no reader
    (#762). When it lands it will want the same dim-light restriction,
    which is the half of this clause the printed "each time you teleport
    using this power" is "on both" of.

    **Re-pointed off `actions.teleport_at_will()`, because that symbol
    could never go green.** `blocked._surface` walks the public names of
    every engine module, and the thing that would satisfy the old marker
    is a private lister beside `actions._hiding` -- so on the day the
    clause became writable nothing would have said so, which is the one
    job `todo.py` has. `c.teleport_as()` is the name a row would call, in
    the shape `c.shift_as` already has for the one granted word nearest
    this, and it resolves as missing today. No other row carried the old
    symbol.

    **Not written as a second card.** A `p14216b` would be a move-action
    at-will with a once-per-round latch and would play -- but the `b`
    suffix is for a *printed* second card and the ETL mints those refs
    itself: `p2623b`, `p10493b` and `p11603b` are all in `game.db` and
    `p14216b` is not. Declaring one here would be inventing a row the
    compendium does not print."""
    from combat_engine.engine.types import ActionType as _AT

    c.teleport(
        6, who=c.me,
        into=lambda sq: light_level(c.world, sq) is not Light.BRIGHT,
    )
    # **The standing half, which is what the marker named.** "Until the
    # end of the encounter, you can teleport up to 3 squares as a move
    # action" is `c.teleport_as` -- `c.shift_as`'s sibling, landed with
    # `actions._teleports` as its reader.
    #
    # **Two printed narrowings are NOT here and both are said out loud.**
    # *"Once per round"* is a limit on the granted action and nothing in
    # `actions.GRANTABLE` carries one: the carrier is `"<what> as <cost>"`
    # with a square count and no room for a rate. And *"the destination
    # must be dim light or darkness"* reaches the opening teleport above,
    # which carries it through `into=`, but not the granted one, which the
    # menu offers rather than this row. So the stance is broader than
    # print in those two respects -- written rather than held, because the
    # clause the marker named is the grant.
    c.teleport_as(_AT.MOVE, 3, on=c.me, until=When.ENCOUNTER)


# ==========================================================================
# x7_921 -- a divine weapon-bearer
# ==========================================================================


@power(
    "p15928",
    level=0,
    cls="x7_921",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.DIVINE, Keyword.WEAPON],
    requires=_hit_with_a_weapon_this_turn,
    requires_text="it must have hit an enemy with a weapon attack this turn",
)
def p15928(c: Cast) -> None:
    """Highest ability modifier vs. AC, rolled in the body -- see the
    module docstring.

    **The Requirement is written now, and the note it replaces was wrong
    about the engine.** It read: *"nothing records that a weapon attack
    landed earlier this turn, and `requires=` is handed a world and an eid
    with no turn history in it."* Both halves are false. `requires=` is
    handed exactly `(world, eid)`, and `world.bus.log` **is** the turn
    history -- `monsters/level_05/lurkers_sa._landed_with` had been reading
    it as a `requires=` gate for this creature's whole life.

    `query.my_hits_this_turn` is that walk, shared. The weapon half is the
    hit's own power header, since `Keyword.WEAPON` is what the card names
    rather than what is in hand."""
    c.attack(_best(c), vs=AC)
    if c.landed:
        c.damage(c.w())


@power(
    "p15929",
    level=2,
    cls="x7_921",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=DIVINE,
    trigger="you are hit by a melee or ranged attack while holding a weapon",
    on=Trigger(
        Hit, both(targets_me, either(by_melee, by_ranged)), "you are hit"
    ),
)
def p15929(c: Cast) -> None:
    """Declared on `Hit` rather than `AttackDeclared`, because the printed
    trigger is the hit and not the swing; the bonus therefore lands on the
    defence for the rest of its printed duration rather than turning the
    triggering hit into a miss."""
    # **`on=c.me`, because `c.held` follows `c.target`.** The printed
    # trigger is *"you are hit ... while you are holding a weapon"* and the
    # row is Personal, so the hands are the caster's. Bare, it read the
    # target's -- `None` on a Personal row -- so `c.held()` answered `[]`
    # and this returned on **every** use: the row was dead in every fight.
    #
    # Measured on an `audit.board`: a caster holding two weapons gives
    # `c.held()` 0 and `c.held(on=c.me)` 2. Found by the `#550` wave, which
    # hit the same fault six times in the rows it was migrating.
    if not c.held(on=c.me):
        return
    defence = getattr(c.trigger, "vs", None)
    if defence is not None:
        c.bonus(defence, 2, kind="power", on=c.me, until=When.EONT)


def _my_turn(world: World, me: int, ev: TurnStart) -> bool:
    return ev.actor == me and not ev.ghost


@power(
    "p15930",
    level=6,
    cls="x7_921",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=DIVINE,
    trigger="you start your turn dominated or stunned, save ends",
    on=Trigger(TurnStart, _my_turn, "you start your turn"),
)
def p15930(c: Cast) -> None:
    for cond in (Condition.DOMINATED, Condition.STUNNED):
        if c.is_(cond, on=c.me):
            c.save(on=c.me, against=cond.value)
            return


def _imposing(c: Cast, cond: Condition) -> Any:
    """The live hold putting this condition on the caster, or None.

    `c.world.effects.of` is the list of holds standing on a creature and
    `Effect.conditions` is what each imposes. Domination is held as a
    relation and only mirrored into the condition count -- the same trap
    `c.end_effect(carrying=)` has -- so it is asked for by its relation.
    """
    for eff in c.world.effects.of(c.me):
        if eff.ended:
            continue
        if cond in eff.conditions:
            return eff
        if cond is Condition.DOMINATED and any(
            kind is Relation.DOMINATED_BY for kind, _by, _who in eff.relations
        ):
            return eff
    return None


@power(
    "p15931",
    level=10,
    cls="x7_921",
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    keywords=DIVINE,
    trigger="you start your turn dominated, stunned or unconscious",
    on=Trigger(TurnStart, _my_turn, "you start your turn"),
)
def p15931(c: Cast) -> None:
    """"For the same duration as the triggering condition" is the hold
    imposing it, read off the creature with `c.world.effects.of`:
    `Effect.conditions` is what each hold imposes, and domination is the
    exception -- `relations.IMPLIES` maps `DOMINATED_BY` to the condition,
    so a dominating hold names the relation and lists no condition at all.

    Both halves are then held to the end of the encounter and ended by
    `c.aftereffect` when that hold goes, so the printed duration is *the
    same* one rather than a second save-ends clock of its own. Giving them
    their own was two extra saving throws, and the daze could outlive the
    stun it replaced or lapse while it still stood.

    The suppression and the hold are separate on purpose:
    `c.ignore_condition` hushes the condition and leaves the effect
    standing, so the saving throw the card is waiting on still comes.

    With no hold to find -- a condition from an aura -- save-ends is the
    duration all three print in practice and is the fallback."""
    if c.dying:
        return
    cond = next(
        (
            x
            for x in (Condition.DOMINATED, Condition.STUNNED, Condition.UNCONSCIOUS)
            if c.is_(x, on=c.me)
        ),
        None,
    )
    if cond is None:
        return
    held = _imposing(c, cond)
    if held is None:
        c.ignore_condition(cond, on=c.me, until=When.SAVE_ENDS)
        c.dazed(on=c.me, until=When.SAVE_ENDS)
        return
    hushed = c.ignore_condition(cond, on=c.me, until=When.ENCOUNTER)
    daze = c.dazed(on=c.me, until=When.ENCOUNTER)

    def lapse() -> None:
        for eff in (hushed, daze):
            if eff is not None and not eff.ended:
                c.end_effect(eff, why=f"{c.ref}: the hold it replaced ended")

    c.aftereffect(held, lapse)


@power(
    "p15932",
    level=3,
    cls="x7_921",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.DIVINE, Keyword.WEAPON],
    instead_of_basic="charge",
)
def p15932(c: Cast) -> None:
    """"You can draw a weapon before making the attack."

    The draw costs nothing here: the standard action is already bought by
    using this row, which is exactly the case `c.draw` exists for -- the
    taking-up on its own, with `actions._wielding` charging the minor at
    the other door.

    **The printed Special is `instead_of_basic="charge"`, and the old reason
    was wrong twice.** `c.as_basic` *can* narrow to one window --
    `window="charge"` has always been one of the four it lists -- and the
    parameter was never the gap. What was wrong was the **door**: that verb
    files the substitution from a *body*, which runs when the row is used,
    after `Cast.charge_at` has already built the menu off
    `dsl.basic_options`. A clause the row's own card prints about itself is
    header data, the same shape `basic=` is in. #677.

    The second half of the Special -- "if you have actions remaining, you
    can use your flurry power after the charge" -- is a different clause
    and is not written; it needs the flurry row, which this theme does not
    declare.
    """
    c.draw()
    c.attack(_best(c), vs=AC)
    if c.landed:
        c.damage(c.w(2), _best_mod(c))
# ==========================================================================
# x7_923 -- a shadow bargainer
# ==========================================================================


def _grant_ca_to_all(c: Cast, until: When) -> None:
    """"You grant combat advantage." `c.grants_advantage` names one
    beneficiary or one side of the board, and the side that wants it here
    is the enemy side, which is not one of its words."""
    for foe in c.enemies():
        c.grants_advantage(on=c.me, to=foe, until=until)


@power(
    "p15935",
    level=0,
    cls="x7_923",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=SHADOW,
)
def p15935(c: Cast) -> None:
    """A bet on the first attack roll of the turn. The penalty half also
    pays out when no attack is made at all, so it is hung on the end of the
    turn as well as on a miss."""
    settled: list[int] = []

    def win(ev: Hit) -> None:
        if settled or ev.attacker != c.me:
            return
        settled.append(1)
        c.flat(c.roll("1d8"), on=ev.target)
        c.temp_hp(5, on=c.me)

    def lose(ev: object = None) -> None:
        if settled:
            return
        settled.append(1)
        _grant_ca_to_all(c, When.EONT)
        c.condition(Condition.DEAFENED, on=c.me, until=When.EONT)

    def missed(ev: Miss) -> None:
        if ev.attacker == c.me:
            lose()

    def ended(ev: TurnEnd) -> None:
        if ev.actor == c.me:
            lose()

    c.watch(Hit, win, until=When.EONT)
    c.watch(Miss, missed, until=When.EONT)
    c.watch(TurnEnd, ended, until=When.EONT)


@power(
    "p15936",
    level=2,
    cls="x7_923",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.SHADOW, Keyword.STANCE],
)
def p15936(c: Cast) -> None:
    c.stance()
    _grant_ca_to_all(c, When.STANCE)
    c.bonus("damage", 4, kind="power", on=c.me, until=When.STANCE)


def _i_killed_something(world: World, me: int, ev: object) -> bool:
    """"You kill a nonminion creature". `c.is_minion` is a `Cast` method and
    a predicate is handed a world and an eid, so the block is read the way
    `Cast._stat_block` reads it."""
    from combat_engine.content.loader import load
    from combat_engine.engine.components import Ident

    actor = getattr(ev, "actor", None)
    if getattr(ev, "source", None) != me or actor is None:
        return False
    ident = world.get(actor, Ident)
    if ident is None or not ident.ref.startswith("m"):
        return True
    try:
        return not load(ident.ref).row.get("minion")
    except Exception:
        return True


@power(
    "p15937",
    level=6,
    cls="x7_923",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.SHADOW, Keyword.HEALING],
    trigger="you kill a nonminion creature",
    on=Trigger(
        Dropped,
        _i_killed_something,
        "you drop a nonminion enemy",
    ),
    narrative=(
        "skill:arcana", "skill:dungeoneering", "skill:nature", "skill:religion",
    ),
)
def p15937(c: Cast) -> None:
    """The third printed option is a bonus to four knowledge skills held
    until the next extended rest. Nothing in a fight rolls Arcana,
    Dungeoneering, Nature or Religion to recall lore, so the option is
    offered and the other two are the ones with anything to do."""
    picked = c.choose(["surge", "attack"], "which boon")
    if picked == "surge":
        c.spend_surge(on=c.me)
    else:
        c.bonus("attack", 1, kind="power", on=c.me, until=When.ENCOUNTER)


@power(
    "p15938",
    level=10,
    cls="x7_923",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_ALLY,
    keywords=SHADOW,
    trigger="you make an attack roll and dislike the result",
    on=Trigger(
        AttackRolled,
        by_me,
        "you make an attack roll",
    ),
)
def p15938(c: Cast) -> None:
    """"Must use the second result" is `keep="new"`, not `"best"`."""
    c.flat(c.level, on=c.me, from_attack=False)
    if c.target is not None:
        c.flat(c.level, on=c.target)
    c.reroll_attack(keep="new", bonus=2)


# ==========================================================================
# x7_941 -- a martial bodyguard
# ==========================================================================


def _ally_hit_near(world: World, me: int, ev: Hit) -> bool:
    from combat_engine.engine.query import distance_between, team

    who = getattr(ev, "target", None)
    if who is None or who == me or team(world, who) is not team(world, me):
        return False
    return distance_between(world, me, who) <= 5


@power(
    "p16047",
    level=2,
    cls="x7_941",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger="an ally within 5 squares of you is hit by an attack",
    on=Trigger(Hit, _ally_hit_near, "an ally within 5 squares is hit"),
)
def p16047(c: Cast) -> None:
    """`ally_within` reads the creature the event is *about*, which on a
    `Hit` is the attacker, so the printed sentence needs its own test."""
    c.shift(_half_speed(c, c.me), who=c.me)


@power(
    "p16048",
    level=6,
    cls="x7_941",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=Melee(1),
    target=ONE_ALLY,
    keywords=MARTIAL,
    trigger="a creature hits or misses you with a melee or a ranged attack",
    on=(
        Trigger(Hit, both(targets_me, either(by_melee, by_ranged)), "you are hit"),
        Trigger(Miss, both(targets_me, either(by_melee, by_ranged)), "you are missed"),
    ),
)
def p16048(c: Cast) -> None:
    """Both halves of "hits or misses" are declared; half of it would look
    finished and fire on half the attacks."""
    if c.target is None:
        return
    c.swap(c.target)
    c.redirect(to=c.target)


@power(
    "p16049",
    level=10,
    cls="x7_941",
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger="an enemy attacks you while you are adjacent to another creature",
    on=Trigger(
        AttackDeclared,
        both(targets_me, either(by_melee, by_ranged)),
        "an enemy attacks you",
    ),
)
def p16049(c: Cast) -> None:
    """Declared on `AttackDeclared` so the four points are in before the
    roll, which is what an interrupt buys. The second half waits for the
    outcome and is hung on `Miss`.

    **Written, and the marker it carried was wrong about the tree.** It said
    `c.pass_on(after_the_roll=)`, on the reading that handing a miss on is a
    *re-aim of an attack already resolved* and that nothing in the tree does
    that. The card does not ask for a re-aim: it says the enemy **repeats
    the attack** against the creature you swapped with -- a fresh swing, not
    the old one pointed elsewhere.

    That is `c.grant_attack(..., reentrant=True)`, whose own docstring calls
    `reentrant` *"the target repeats the attack"*, and two rows already say
    this sentence -- `p12198` and `p11725`, both handing the swing on with
    `ref=getattr(ev, "power", "")`. So the only thing missing was the
    pairing: lay the bonus in the interrupt, then catch the miss of that
    same attack.

    `once=True` and the two identity gates are what keep it to the
    triggering attack: without them the watcher would hand on the next miss
    of the encounter, by anybody, against anybody. #845."""
    if not [who for who in c.within(1, of=c.me) if who != c.me]:
        return
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 4, kind="power", on=c.me, until=When.EOT)

    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return

    def handed(ev: Any) -> None:
        # The *triggering* attack, and no other: this creature's swing, at
        # me. `c.watch` cannot say "that one", so the handler says it.
        if getattr(ev, "attacker", None) != foe:
            return
        if getattr(ev, "target", None) != c.me:
            return
        # "Other than the triggering enemy" is printed, and the foe would
        # not be adjacent to me by accident -- a reach weapon puts it
        # further out, so the exclusion is doing real work only sometimes
        # and is written because the card writes it.
        pool = [
            who for who in c.within(1, of=c.me)
            if who != c.me and who != foe
        ]
        mate = c.choose(pool, "who you trade places with")
        if mate is None or not c.swap(mate):
            return
        c.grant_attack(
            foe, on=mate, ref=getattr(ev, "power", ""), reentrant=True)

    c.watch(Miss, handed, until=When.EOT, once=True)


@power(
    "p16050",
    level=0,
    cls="x7_941",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_ALLY,
    keywords=[Keyword.MARTIAL, Keyword.WEAPON],
)
def p16050(c: Cast) -> None:
    """One card, two blocks: the ally is shoved into place and then the
    swing goes at whoever is in reach after the shift. Highest ability
    modifier, rolled in the body."""
    if c.target is not None:
        c.push(2, on=c.target)
        c.grants_advantage(on=c.target, to="team", until=When.SONT)
    c.shift(_half_speed(c, c.me), who=c.me)
    foes = c.within(1, of=c.me, side="enemy")
    if not foes:
        return
    foe = c.choose(foes, "the secondary target")
    if foe is None:
        return
    c.attack(_best(c), vs=AC, on=foe)
    if c.landed:
        c.damage(c.w(2), _best_mod(c), on=foe)
        c.grants_advantage(on=foe, to="team", until=When.EONT)


# ==========================================================================
# x7_949 -- an elementalist
# ==========================================================================


@power(
    "p16089",
    level=0,
    cls="x7_949",
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL, Keyword.SUMMONING],
)
def p16089(c: Cast) -> None:
    """**Off `defect=`: the block is `x10_62` and it is in the table.** The
    old marker said the card defers the statistics and the entry prints no
    block, and both halves were wrong -- `associate` carries the whole line,
    small elemental, hit points the summoner's bloodied value, defences the
    summoner's, speed 6. `loader.spawn_associate` is handed the creature the
    block derives from, which is why `of=` is required rather than defaulted.
    Same correction as `p16026` and `p16476`.

    **`spawn_associate` directly rather than `c.summon`**, and that is the
    printed "it lacks actions of its own". `c.summon`'s own docstring says
    the two halves are spawn *and* join the initiative order, and the join
    is the half this card refuses: a creature with a turn of its own would
    act, where this one only ever moves on actions its summoner spends. So
    nothing has to take a turn away afterwards. Its own action lines stay
    where they are printed, on the block, exactly as `x10_57`'s do.

    `Summoned` is announced by hand because `c.summon` was the only path
    that emitted it, and the summon is this row's entire Effect -- without
    it the row leaves no trace in the log at all.

    The square is searched rather than taken from `c.origin`: the printed
    line is "an unoccupied square in range", and an aimed point may hold
    somebody.

    The drop cost and the dismissal are one hold, which is `p16026`'s
    arrangement for the same two printed sentences. `c.flat(c.surge_value())`
    is "or hit points equal to your healing surge value if you have no
    surges left", the fallback when `c.spend_surge` comes back False, and
    `c.endable` hangs the minor action on the same effect so dismissing the
    creature also retires the clause about it falling. End of the encounter
    is the duration.

    **Not `c.dismiss_companion`.** `spawn_associate` gives the creature no
    `Companion`, so `c.companion()` would answer with whatever companion the
    character already had; the despawn names the entity this row made.

    **The clause is `dropped=` still, and the marker is re-pointed one
    layer down.** It read `c.ignore_line_of_effect()`, which exists now --
    `i3146p1` and `i660x1` use it, and `dsl.candidates` reads it. It is
    not what this row wants.

    *"You don't need line of effect to the zephyr to command it"* is a
    waiver, and the note here used to say there was nothing to waive --
    measured, and true of the engine at the time: `Cast.command` checked no
    line of effect, and the only `query.line_of_effect` call in
    `actions.py` was the one that finds hidden traps.

    **What it got wrong was calling the missing rule "an engine-wide change
    touching every summon".** It is not a general rule at all -- it is
    printed, per card, on **nine** of them: *"You must have line of effect
    to the creature to command it."* Two waive it, this one and `p4106`.
    Counted over `power`, `feat`, `item_block` and `associate`.

    So the requirement is the printed default and this is the exception,
    which is the way round it is built. `Cast.command` enforces it and
    `c.commanded_unseen` is the waiver, laid on the **creature** because
    that is what the card is about: this summon is reachable by thought
    where others are not.

    That also means the change was never only for this row. The other eight
    printed the requirement and **dropped it in silence** -- no marker and
    no note between them -- so they are correct now without being touched.

    The rest of that sentence -- "you share knowledge but not senses" --
    wants nothing laid, and `c.cast_from` in particular would be wrong: it
    lends the summoner's square for line of sight and effect, which is the
    senses the card withholds.
    """
    from combat_engine.content.loader import spawn_associate
    from combat_engine.engine.query import squares as squares_of

    me = c.me
    here = squares_of(c.world, me)
    free = [
        sq
        for sq in sorted(spread(here, 10) - here)
        if c.world.grid.passable(sq) and c.world.grid.occupant(sq) is None
    ]
    if not free:
        return
    made = spawn_associate(c.world, "x10_62", free[0], of=me)
    c.world.bus.emit(Summoned(actor=me, summon=made, ref=c.ref))
    # *"You don't need line of effect to the zephyr to command it."* The
    # requirement that waives is real now -- `Cast.command` enforces it,
    # printed on nine cards against the two that waive -- so this is a
    # suppression rather than a no-op.
    c.commanded_unseen(on=made, until=When.ENCOUNTER)

    def fell(ev: Dropped) -> None:
        if ev.actor == made and not c.spend_surge(on=me):
            c.flat(c.surge_value(of=me), on=me)

    watching = c.watch(Dropped, fell, until=When.ENCOUNTER)
    c.endable(watching, MINOR, then=lambda: c.world.despawn(made))


@power(
    "p16090",
    level=2,
    cls="x7_949",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ELEMENTAL],
)
def p16090(c: Cast) -> None:
    kinds = [
        DamageType.ACID,
        DamageType.COLD,
        DamageType.FIRE,
        DamageType.LIGHTNING,
        DamageType.THUNDER,
    ]
    picked = c.choose(kinds, "which damage type") or DamageType.FIRE
    c.resist(5, picked, on=c.me, until=When.ENCOUNTER)
    c.bonus("skill:endurance", 5, kind="power", on=c.me, until=When.ENCOUNTER)


@power(
    "p16091",
    level=6,
    cls="x7_949",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(5),
    target=NO_TARGET,
    keywords=[Keyword.CONJURATION, Keyword.ELEMENTAL],
    out_of_combat=True,
)
def p16091(c: Cast) -> None:
    """An errand-runner that fetches, carries and manipulates over an hour
    and a mile. It has no attack, no defences and leaves before a round
    could be counted."""


@power(
    "p16092",
    level=10,
    cls="x7_949",
    usage=ENCOUNTER,
    action=MINOR,
    reach=AreaBurst(0, 10),
    target=NO_TARGET,
    keywords=[Keyword.ELEMENTAL, Keyword.ZONE],
    narrative=("skill:perception",),
)
def p16092(c: Cast) -> None:
    """A single-square trap. The Perception DC is the narrative clause:
    the engine consults Perception, but never to ask whether a creature has
    noticed a zone, so there is nothing for the DC to be rolled against.

    "Each creature adjacent to the zone" takes in the one that stepped in,
    which is adjacent to its own square, and the list is taken before the
    damage so a creature dropping out of it mid-sweep is still caught.
    """
    area = c.area()
    zone = c.zone(area, label=f"{c.ref} trap", until=When.ENCOUNTER)

    def sprung(ev: ZoneEntered) -> None:
        if ev.zone != zone or ev.actor not in c.enemies():
            return
        caught = set(c.in_squares(spread(frozenset(area), 1)))
        c.dispel(zone)
        for who in sorted(caught):
            c.flat(5, on=who)
            c.prone(on=who)

    c.watch(ZoneEntered, sprung, until=When.ENCOUNTER, once=True)


# ==========================================================================
# x7_980 -- a martial charger
# ==========================================================================


@power(
    "p16402",
    level=0,
    cls="x7_980",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=MARTIAL,
    trigger="you hit a creature with a charge attack",
    on=Trigger(Hit, both(by_me, by_charge), "you hit with a charge"),
)
def p16402(c: Cast) -> None:
    """"On a natural 20" is read off `Hit.critical`. The two part company
    only for a character carrying an extended critical range, which is the
    nearest the event gets to the printed number."""
    who = getattr(c.trigger, "target", None)
    if who is None:
        return
    c.push(1, on=who)
    if getattr(c.trigger, "critical", False):
        c.prone(on=who)


@power(
    "p16403",
    level=2,
    cls="x7_980",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger="you are subjected to a push, a pull or a slide from an attack",
    on=Trigger(ForcedMove, targets_me, "you are pushed, pulled or slid"),
)
def p16403(c: Cast) -> None:
    """The follow-up bonus is gated on the enemies that are adjacent after
    the shift, which is what "if you end the shift adjacent to an enemy"
    names, and on the blow being a melee one."""
    c.cancel()
    c.shift(1, who=c.me)
    foes = c.within(1, of=c.me, side="enemy")
    if foes:
        c.bonus(
            "attack", 2, kind="power", on=c.me, until=When.EONT, once=True,
            when=lambda ctx: ctx.get("target") in foes and not ctx.get("ranged"),
        )


@power(
    "p16404",
    level=6,
    cls="x7_980",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
)
def p16404(c: Cast) -> None:
    c.shift(_half_speed(c, c.me), who=c.me)
    c.bonus(AC, 2, kind="power", on=c.me, until=When.EONT)
    c.bonus(REF, 2, kind="power", on=c.me, until=When.EONT)


@power(
    "p16405",
    level=10,
    cls="x7_980",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(2),
    target=Target("ally", 99, everyone=True),
    keywords=MARTIAL,
    requires=_bloodied,
    requires_text="you must be bloodied",
)
def p16405(c: Cast) -> None:
    """`c.can_flank` is the exception `query.flankers` reads, which is
    exactly what "is considered to be flanking" asks for."""
    who = c.target
    if who is None:
        return
    c.shift(_half_speed(c, who), who=who)
    c.can_flank(on=who, until=When.SONT)


# ==========================================================================
# x7_990 -- a martial charmer
# ==========================================================================


@power(
    "p16450",
    level=0,
    cls="x7_990",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=MARTIAL,
    attack=Attack(CHA, vs=WILL, plus=2),
)
def p16450(c: Cast) -> None:
    """The extra die is untyped and rides only the next attack this turn
    against this creature, so it is a `once=True` bonus gated on the
    target rather than a rider on the row."""
    foe = c.target
    if c.strike() and foe is not None:
        c.grants_advantage(to="team", until=When.EONT)
        c.bonus(
            "damage", 0, dice="1d6", on=c.me, until=When.EOT, once=True,
            when=lambda ctx: ctx.get("target") == foe,
        )


@power(
    "p16451",
    level=2,
    cls="x7_990",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=YOU_AND_EACH_ALLY,
    keywords=MARTIAL,
)
def p16451(c: Cast) -> None:
    for what in ("attack", "damage", "save"):
        c.bonus(what, 1, kind="power", until=When.EONT)


@power(
    "p16452",
    level=6,
    cls="x7_990",
    usage=DAILY,
    action=MOVE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.ILLUSION],
)
def p16452(c: Cast) -> None:
    """All three clauses. The sustain needed no parameter on `c.invisible`:
    it is a plain field on the effect that verb hands back.

    `Effect.sustain_cost` (durations.py:135) is what `actions._sustaining`
    offers as an action and what `_sustain_by_default` spends, and an
    `Effect` is a mutable dataclass that rows already rewrite -- `m4448a5`
    rewrites `when`/`clock`/`latch` on a live hold. So the hold is laid
    `When.SUSTAIN` and the cost written on afterwards.

    **One wart, said out loud rather than left to be found.** `apply` runs
    `_warn_sustainless` before this line can set the field, so the log
    carries one `Note` saying this hold costs nothing to sustain. It is
    false by the next statement. A `sustain=` pass-through on `c.invisible`
    -- which `c.aura`, `c.zone` and `c.effect` all take -- would remove it,
    and that is an engine line rather than a content one.

    **`When.SUSTAIN` gives the printed base duration for free, which it
    looked as though it would not.** The card is "until the end of your
    next turn", with the sustain extending it, and a sustained hold lapses
    at a turn end -- so this reads one turn short. It is not:
    `Effects.apply` stamps `sustained` with the current round, and
    `_on_turn_end` only considers a hold whose `sustained < round`. So the
    round it is cast in is free and `_sustaining` offers the minor from the
    next round on. Driven over two turn ends rather than reasoned about,
    because the first reading of it was wrong.

    **"If you move, you cannot sustain it" is the cost coming off**, not a
    clause of its own: with no `sustain_cost` nothing can keep the hold
    going, `_sustain_by_default` refuses it and `_sustaining` offers
    nothing, so it runs out at the end of the next turn and not before --
    which is the printed sentence exactly. Forced movement is excluded: the
    card is about the character moving, and being pushed is not that."""
    held = c.invisible(on=c.me, until=When.SUSTAIN)
    if held is None:
        return
    held.sustain_cost = MINOR

    def seen(ev: Any) -> None:
        if not held.ended:
            c.end_effect(held, on=c.me, why="attacked")

    def grounded(ev: Any) -> None:
        if ev.actor != c.me or ev.kind_ == "forced" or held.ended:
            return
        held.sustain_cost = None
        c.note(f"{c.ref}: moved, so the hold can no longer be sustained")

    # **Both watchers are `When.ENCOUNTER` and guard on `held.ended`
    # instead.** A `When.SUSTAIN` watcher is the trap `_warn_sustainless`
    # names: `c.watch` and `c.on_attack` take no `sustain_cost`, so the
    # watcher would lapse after a round and the hold would outlive the
    # thing that is supposed to end it.
    c.on_attack(seen, by=c.me, once=True, until=When.ENCOUNTER)
    c.watch(MoveEnd, grounded, on=c.me, until=When.ENCOUNTER)


def _i_rolled_initiative(world: World, me: int, ev: InitiativeRolled) -> bool:
    return ev.actor == me


@power(
    "p16453",
    level=10,
    cls="x7_990",
    usage=DAILY,
    action=FREE,
    reach=CloseBurst(10),
    target=EACH_ENEMY,
    keywords=[Keyword.CHARM],
    trigger="you and your enemies roll initiative",
    on=Trigger(InitiativeRolled, _i_rolled_initiative, "you roll initiative"),
)
def p16453(c: Cast) -> None:
    """`c.bonus` cannot say this: an initiative bonus is added before the
    d20 and the row is answering a roll that has happened."""
    c.initiative(-10)


# ==========================================================================
# x7_1003 -- an infernal bargainer
# ==========================================================================


@power(
    "p16582",
    level=0,
    cls="x7_1003",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=Target("any", 1),
    keywords=ARCANE,
)
def p16582(c: Cast) -> None:
    """The blood price, and the banked reroll it bought.

    **The old note was wrong that the method "only answers a trigger".**
    `c.reroll_attack` takes `ev=` for exactly this -- a roll that is not
    the trigger -- and its own docstring names the case: a row that fires
    now so a reroll can happen later is written as a `c.watch`, because a
    handler closes over the `Cast` the *row* was built with and `c.trigger`
    there is this minor action, not the swing. `keep="best"` is "roll twice
    and use the higher result". `p14463` (bard/level_5_b.py:102) is the
    worked sibling.

    **`until=When.EOT` is the printed "one attack roll you make this
    turn"**, and `once=True` is the "one". The hold is spent by the handler
    doing something, so a declined offer leaves it armed for a later roll
    this turn -- which is what lets the player choose *which* attack, the
    choice the card is about. `c.reroll_attack` emits `Rerolled` (#496), so
    the bus moves and the hold spends itself; `p14463`'s note about needing
    a `c.note` to spend it predates that announcement.

    `on=c.me` on the watch and a gate on the attacker, because this row has
    a target and it is not necessarily the caster -- the damage is paid by
    somebody willing, the reroll is the caster's."""
    c.flat(c.level)

    def twice(ev: Any) -> None:
        if ev.attacker != c.me:
            return
        if c.may(f"{c.ref}: roll this attack twice and keep the higher"):
            c.reroll_attack(keep="best", ev=ev)

    c.watch(AttackRolled, twice, on=c.me, until=When.EOT, once=True)


@power(
    "p16584",
    level=2,
    cls="x7_1003",
    usage=DAILY,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE, Keyword.ELEMENTAL],
    trigger="you take acid, cold, fire or lightning damage",
    on=Trigger(DamageRolled, targets_me, "you take damage"),
)
def p16584(c: Cast) -> None:
    """Declared on `DamageRolled` rather than `DamageApplied`: only the
    former is a Decision, and only there is the resistance in before the
    blow it is answering is measured."""
    wanted = (
        DamageType.ACID, DamageType.COLD, DamageType.FIRE, DamageType.LIGHTNING,
    )
    hurts = [d for d in c.trigger.types() if d in wanted]
    if not hurts:
        return
    picked = c.choose(hurts, "which type to resist") or hurts[0]
    c.resist(5 + c.level // 2, picked, on=c.me, until=When.ENCOUNTER)


@power(
    "p16585",
    level=5,
    cls="x7_1003",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.NECROTIC],
)
def p16585(c: Cast) -> None:
    """"Intelligence or Charisma" is a choice the card gives the caster, so
    the row takes the better of the two rather than hard-coding one."""
    c.attack(max(c.int_, c.cha_), vs=FORT)
    mod = max(c.int_mod, c.cha_mod)
    if c.landed:
        c.damage("2d10", mod, dtype=DamageType.NECROTIC)
        c.dazed(until=When.SAVE_ENDS)
        c.ongoing(5, DamageType.NECROTIC)
    else:
        c.half_damage("2d10", mod, dtype=DamageType.NECROTIC)
        c.slowed(until=When.SAVE_ENDS)


@power(
    "p16586",
    level=9,
    cls="x7_1003",
    usage=DAILY,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
)
def p16586(c: Cast) -> None:
    """Both aftereffects are hung on the condition ending, which is the one
    announcement a save makes.

    "Nothing takes a creature's resistances away" is stale twice over:
    `Defences.resist` is a plain dict that `resolve.deal_damage` reads and
    `Mods` never consults, so taking entries out of it and handing them
    back on the hold's own `on_end` is how both
    `monsters/level_12/controllers_sa._strips_resistance` and
    `level_11/brutes._take_resistances` say it. All of them rather than one
    type here, and on the `escalate` hook, because the clause is the Hit
    branch's First Failed Saving Throw and nothing else."""
    who = c.target
    if who is None:
        return
    held = Condition.PETRIFIED if c.attack(max(c.int_, c.cha_), vs=FORT) and c.landed \
        else Condition.IMMOBILIZED

    def lose_resistance(_: Any) -> None:
        shell = c.world.get(who, Defences)
        if shell is None or not shell.resist:
            return
        had = dict(shell.resist)
        shell.resist.clear()

        def give_back() -> None:
            shell.resist.update(had)

        c.world.effects.apply(
            who, c.me, When.SAVE_ENDS, label=c.ref, on_end=[give_back]
        )

    # Only the Hit branch prints a First Failed Saving Throw line.
    c.condition(
        held, on=who, until=When.SAVE_ENDS,
        escalate=lose_resistance if held is Condition.PETRIFIED else None,
    )

    def after(ev: ConditionEnded) -> None:
        if ev.target == who and ev.condition is held:
            c.slowed(on=who, until=When.SAVE_ENDS)

    c.watch(ConditionEnded, after, until=When.ENCOUNTER, once=True)


# ==========================================================================
# x7_1015 -- a fiend-caller
# ==========================================================================


def _x1015_zone(world: World, eid: int) -> int | None:
    """The zone `p16649` leaves standing, by the label `c.zone` stamps on it.

    `c.zone` falls back to `label or self.ref`, so the zone is already
    findable without the parent having asked for a name.
    """
    from combat_engine.engine.zones import Zone

    for who, zone in world.each(Zone):
        if zone.owner == eid and zone.label == "p16649":
            return who
    return None


def _x1015_zoned(world: World, eid: int) -> bool:
    """"The p16649 power must be active", as a `requires=` gate."""
    return _x1015_zone(world, eid) is not None


def _x1015_origin(world: World, zone: int) -> Square | None:
    """"The zone's origin square" -- read back off the squares it covers.

    `Zone` records no origin, and the parent's own `c.origin` is gone by the
    time this fires. A close burst 2 from a Medium creature is a 5x5 block
    whose centre is exactly the square it was cast from, so the midpoint of
    the extents is that square and not an approximation of it.
    """
    from combat_engine.engine.zones import Zone

    held = world.get(zone, Zone)
    if held is None or not held.squares:
        return None
    xs = [square[0] for square in held.squares]
    ys = [square[1] for square in held.squares]
    return ((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)


def _x1015_foe(world: World, me: int, who: int | None) -> bool:
    from combat_engine.engine.query import team

    return who is not None and who != me and team(world, who) is not team(world, me)


def _x1015_entered(world: World, me: int, ev: Any) -> bool:
    zone = _x1015_zone(world, me)
    return (
        zone is not None
        and getattr(ev, "zone", None) == zone
        and _x1015_foe(world, me, getattr(ev, "actor", None))
    )


def _x1015_starts_there(world: World, me: int, ev: Any) -> bool:
    from combat_engine.engine.query import squares as squares_of
    from combat_engine.engine.zones import Zone

    zone = _x1015_zone(world, me)
    who = getattr(ev, "actor", None)
    if zone is None or getattr(ev, "ghost", False) or not _x1015_foe(world, me, who):
        return False
    held = world.get(zone, Zone)
    return held is not None and bool(squares_of(world, who) & held.squares)


@power(
    "p16649",
    level=0,
    cls="x7_1015",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=CloseBurst(2),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.ZONE],
)
def p16649(c: Cast) -> None:
    """Only the zone. The secondary block is `p16649b` now.

    It was armed here by hand, twice, while that stanza had no ref of its
    own; declaring it as well would have fired the attack twice for one
    enemy walking in. "Until the effect ends, you can use the secondary
    power" is the grant, and `requires=_x1015_zoned` on the other row is the
    Requirement it prints back.
    """
    area = c.area()
    c.zone(area, until=When.EONT)
    c.grant_row("p16649b", on=c.me, until=When.EONT)


@power(
    "p16649b",
    level=0,
    cls="x7_1015",
    usage=AT_WILL,
    action=OPPORTUNITY,
    reach=CloseBurst(2),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
    requires=_x1015_zoned,
    requires_text="the p16649 power must be active",
    trigger="an enemy enters the zone or starts its turn there",
    on=(
        Trigger(ZoneEntered, _x1015_entered, "an enemy enters the zone"),
        Trigger(TurnStart, _x1015_starts_there, "an enemy starts its turn in the zone"),
    ),
)
def p16649b(c: Cast) -> None:
    """The stanza `p16649` leaves standing, as an opportunity action.

    **At-will, against the block's own type line.** The extractor copies the
    parent's usage onto a second stanza, so this one reads "Encounter"; the
    parent's Effect says the secondary power can be used *at will* while the
    zone lasts, and that is the sentence that decides a cadence. Declared
    `ENCOUNTER` the zone would punish one creature per fight, which is
    neither reading of the card.

    The target is read off the trigger rather than declared: an opportunity
    action is handed its victim by the thing that set it off, and the reach
    is printed from the caster while the push is measured from the zone.

    No `attack=` -- "highest ability modifier" is rolled in the body for the
    reason the module docstring gives.
    """
    foe = getattr(c.trigger, "actor", None)
    if foe is None:
        return
    zone = _x1015_zone(c.world, c.me)
    origin = None if zone is None else _x1015_origin(c.world, zone)
    if c.attack(_best(c), vs=WILL, on=foe):
        c.damage(0, _best_mod(c), on=foe)
        if origin is not None:
            c.push(3, on=foe, anchor=origin)


@power(
    "p16650",
    level=2,
    cls="x7_1015",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
)
def p16650(c: Cast) -> None:
    """A standing offer to buy a triple reroll with a healing surge, on
    every roll for a turn.

    **`c.reroll_check(standing=)` was a stale marker.** It said every
    reroll verb answers one trigger and none can be left lying in wait.
    All three take `ev=` now -- `c.reroll_attack`, `c.reroll_check`,
    `c.reroll_save` -- and each docstring says that argument exists for
    exactly this: a banked reroll is a `c.watch`, and a watch handler
    closes over this row's `Cast`, whose `trigger` is not the roll being
    watched.

    **`Window.BEFORE` for all three, and the check branch is why.**
    `events.Bus.emit` runs BEFORE, then the resolve callback, then AFTER.
    `skills.check` passes `finish` as that callback and `finish` is what
    turns `natural` into `total` and `success`; `c.reroll_check` assigns
    `natural` and recomputes neither, so an AFTER-window reroll changes
    the die and leaves the old outcome standing. The attack and save
    branches work in either window -- both of those verbs recompute the
    outcome inline -- so one window for the three is correct rather than
    a compromise.

    **Three `keep="best"` calls, not one of something cleverer.** Each
    rolls a fresh die and keeps the larger, so three of them leave
    `max(printed, d1, d2, d3)` -- which is "reroll three times, taking
    the highest result", read literally.

    `c.spend_surge` is "spend a surge and gain nothing for it" in its own
    docstring, which is this card's "spend a healing surge but regain no
    hit points" exactly. It comes **before** the rerolls and its False
    stops them: a reroll that happened and then found no surge left would
    be free.

    One handler over three events rather than three handlers, because the
    three branches differ by one verb. `me not in (actor, attacker)` is
    how one gate reads both field names -- `AttackRolled` says attacker
    and the other two say actor.

    Offered with the printed roll as the default, like every other
    surge-priced option in the tree: a headless fight keeps its dice and
    its surges."""
    me = c.me

    def thrice(ev: Any) -> None:
        if me not in (getattr(ev, "actor", None),
                      getattr(ev, "attacker", None)):
            return
        if not c.may("spend a healing surge to reroll three times, taking"
                     " the highest", who=me, default=False):
            return
        if not c.spend_surge(on=me):
            return
        for _ in range(3):
            if isinstance(ev, AttackRolled):
                c.reroll_attack(ev=ev, keep="best")
            elif isinstance(ev, SkillCheck):
                c.reroll_check(ev=ev, keep="best")
            else:
                c.reroll_save(ev=ev, keep="best")

    for event in (AttackRolled, SkillCheck, SavingThrow):
        c.watch(event, thrice, on=me, until=When.EONT,
                window=Window.BEFORE, label=f"{c.ref} {event.__name__}")


@power(
    "p16652",
    level=6,
    cls="x7_1015",
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
    requires_text="you must use this power during a rest",
    out_of_combat=True,
)
def p16652(c: Cast) -> None:
    """Three questions put to a fiend during a rest, and a knowledge bonus
    that lasts until the next milestone. The Requirement puts it outside a
    fight by construction."""


@power(
    "p16653",
    level=10,
    cls="x7_1015",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(2),
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT, Keyword.ZONE],
)
def p16653(c: Cast) -> None:
    """**The narrowing is written: the context carries `origin` now.** The
    marker named the key and not the verb, and that was the right
    diagnosis -- `c.grants_in(when=)` was already there, and what the
    attack context lacked was where the swing came **from**. It has
    `attacker`, and the note was right that the attacker's square is not
    the same thing: a ranged attack's origin moves with `c.cast_from`, and
    an area burst's origin is a placed square with no creature in it.
    Measured on all three -- own square, lent square, placed origin -- in
    `drivers.attack_origin`.

    **Fails closed on an empty origin.** A caller that said nothing gets
    no bonus rather than one granted on a guess: the card is a narrowing,
    so withholding keeps the row no wider than print.

    The entry tax is written. Four extra squares is not difficult terrain -- that
    word is worth one -- so it is `extra_cost=4`, narrowed to `"enemies"` as the
    card narrows it: the caster's own side walks in for nothing, which is the point
    of a zone they are meant to stand in."""
    zone = c.zone(
        c.area(), until=When.SUSTAIN, sustain=MINOR,
        extra_cost=4, extra_cost_for="enemies",
    )
    inside = frozenset(c.area())

    def from_outside(ctx: dict[str, Any]) -> bool:
        """"Against attacks that originate outside the zone."

        The attack context carries `origin` now -- the squares the swing
        comes **from**, which is not the attacker's square whenever
        `c.cast_from` has moved it or an area power placed one. An empty
        set means the caller said nothing, and the bonus is withheld
        rather than granted on a guess: the card is a narrowing, so
        failing closed keeps the row no wider than print.
        """
        came = ctx.get("origin") or frozenset()
        return bool(came) and not (frozenset(came) & inside)

    for d in (AC, FORT, REF, WILL):
        c.grants_in(zone, d, 4, side="team", kind="power", when=from_outside)


# ==========================================================================
# x7_997 -- a martial sailor
# ==========================================================================


@power(
    "p16557",
    level=2,
    cls="x7_997",
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(5),
    target=YOU_AND_EACH_ALLY,
    keywords=MARTIAL,
    declined="the theme is built around a ship and nothing models"
             " a vehicle; deferred until ship combat exists, if"
             " ever -- Camille, 2026-11-19, #1387",
)
def p16557(c: Cast) -> None:
    """One skill for the whole party, so the choice is made once on the
    first target and laid on all of them. The ship's speed is the dropped
    half; nothing carries a vehicle.

    **Checked against `c.in_vehicle()`, which four other rows carry, and
    kept separate.** That symbol is a *predicate* -- `f979`'s three
    clauses all open "if you are in a moving vehicle", and
    `monsters/level_13/brutes_sa` wants to know who is riding inside a
    creature. This clause needs a vehicle that **has a speed a row can
    change**, and an 8-hour clock to hold the change on, neither of which
    a predicate provides. Pointing this row at `c.in_vehicle()` would
    report it ready the day the gate lands with the whole of its clause
    still unwritable, which is the one-symbol-two-needs fault.

    It is not `narrative=` either, for a mechanical reason rather than a
    judgement: that field is a closed vocabulary of `skill:<name>`
    (`dsl._NARRATIVE`), and no skill is being narrowed here."""
    if not c.first:
        return
    skill = c.choose(sorted(SKILLS), "which skill") or "athletics"
    for who in c.targets:
        c.bonus(f"skill:{skill}", 2, kind="power", on=who, until=When.ENCOUNTER)


def _enemy_closed(world: World, me: int, ev: AdjacencyGained) -> bool:
    from combat_engine.engine.query import team

    if not closed_on_me(world, me, ev):
        return False
    return team(world, ev.mover) is not team(world, me)


@power(
    "p16558",
    level=6,
    cls="x7_997",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=MARTIAL,
    trigger="an enemy enters a square adjacent to you",
    on=Trigger(AdjacencyGained, _enemy_closed, "an enemy moves adjacent to you"),
    declined="the theme is built around a ship and nothing models"
             " a vehicle; deferred until ship combat exists, if"
             " ever -- Camille, 2026-11-19, #1387",
)
def p16558(c: Cast) -> None:
    """**Written, working, and declined with its theme.** Nothing in this
    body waits on anything: it is declined because the *theme* is, which is
    the unit Camille named --

    > *"defer until we implement ship combat (if ever). Drop the whole
    > theme until that."*

    -- and a theme built around a ship is not worth dealing while nothing
    models a vehicle, however well two of its three rows play. Only
    `p16557` needed the missing facility; these two are collateral, and
    `declined=` says so without claiming they are unfinished.

    The same shape as the Fortune Card rows this tree already declined:
    decline the thing, not the lines that happen to mention it. Revisit
    with `#1387`.
    """
    foe = getattr(c.trigger, "mover", None)
    c.ignores_difficult(on=c.me, until=When.EOT)
    c.shift(_half_speed(c, c.me), who=c.me)
    if foe is None:
        return
    landed: list[int] = []

    def stuck(ev: Hit) -> None:
        if landed or ev.attacker != c.me or ev.target != foe:
            return
        landed.append(1)
        c.immobilized(on=foe, until=When.SAVE_ENDS)

    c.watch(Hit, stuck, until=When.EONT)


@power(
    "p16559",
    level=10,
    cls="x7_997",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=Target("ally", 99, everyone=True),
    keywords=MARTIAL,
    declined="the theme is built around a ship and nothing models"
             " a vehicle; deferred until ship combat exists, if"
             " ever -- Camille, 2026-11-19, #1387",
)
def p16559(c: Cast) -> None:
    """**Declined with its theme, not for want of anything.** This body
    is finished; the theme is deferred until ship combat exists, which is
    Camille's call and the unit she named -- *"drop the whole theme until
    that"*. `#1387`. The rest of this note is about how the row works.

    The slow is the price, so it is offered rather than imposed:
    `c.may` asks the creature whose turn it will spoil."""
    who = c.target
    if who is None or not c.may("be slowed", who=who):
        return
    c.slowed(on=who, until=When.EONT)
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 2, kind="power", on=who, until=When.EONT)
    c.resist_forced(2, on=who, until=When.EONT)
