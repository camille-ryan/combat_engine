"""Fighter, level 1: the rows the later books added, second half.

See `level_1_b.py` for the four conventions this batch follows.

One more shows up here. **A printed Target line that narrows *which* creature
may be chosen** -- "one creature you're flanking", "one creature marked by
you" -- has no header field: `Target` carries a side and a count and a label
that is prose. Those rows take one enemy the ordinary way and the narrowing
is in the report.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    ONE_CREATURE,
    STANDARD,
    STR,
    WILL,
    Attack,
    Cast,
    Condition,
    Health,
    Keyword,
    Melee,
    Miss,
    MoveEnd,
    Position,
    Relation,
    Target,
    UpTo,
    When,
    power,
    spread,
)
from combat_engine.engine.events import AttackDeclared
from combat_engine.engine.query import squares as squares_of
from combat_engine.engine.query import unseen_by
from combat_engine.engine.types import ActionType

from .grips import heavy_rider, two_handed, two_melee

MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]

#: The four creature types `f1298`'s clause on `p2099` names together.
#: Copied with the clause, for the reason `p997`'s `_HELD_FAST` gives.
_NAMED_KINDS = ("demon", "drow", "orc", "spider")


def _shift_beside(c: Cast, squares_: int, *whom: int) -> bool:
    """Shift up to `squares_` and finish next to one of `whom`.

    `f988`'s clause on `p2104` names **two** creatures -- "a square
    adjacent to either target" -- so the wanted set is the union of their
    rings rather than one creature's. `c.shift(squares_, toward=...)` only
    *offers* the near squares first and would still allow a step that ends
    out of reach, which is not "you must end the shift adjacent".

    Squares already stood in are excluded: standing still satisfies the
    sentence when we are already beside somebody, and is never what the
    clause is for.

    Copied in from `feats/exploits` with the clause it serves, for the
    reason `_NAMED_KINDS` above gives.
    """
    wanted: set[Any] = set()
    for who in whom:
        wanted |= spread(squares_of(c.world, who), 1)
    here = squares_of(c.world, c.me)
    options = sorted(
        sq for sq in c.world.reachable_squares(c.me, squares_)
        if sq in wanted and sq not in here
    )
    where = c.choose(options, f"{c.ref}: where to end up") if options else None
    return where is not None and c.shift(squares_, to=where)


def _reroll_against_the_unsighted(c: Cast) -> Any:
    """"Against a target that cannot see you, you can reroll one attack roll
    for this exploit, but you must use the second result." `f982` on `p2104`.

    **A `Miss` watcher armed before the swing, because that is the only
    window from which the roll can still be changed.** `resolve.attack`
    re-announces while the outcome keeps moving, so a die changed from
    inside that loop is the one judged; a body that has already returned
    from `c.strike()` is too late and nothing recomputes.

    Hung on the miss, which is the only outcome where a reroll is worth
    taking: the card allows it either way and "you must use the second
    result" makes rerolling a hit strictly a loss.

    **`ev=` is the half the rider could not do.** Out in
    `exploits._riders` the clause called `c.reroll_attack()` bare, which
    defaults to `c.trigger` -- and the `Cast` there belongs to a trait
    armed at the start of the fight, which is answering nothing. So
    `result` was None and the verb returned False every time.

    `query.unseen_by(world, watcher, who)` asks it from the target's side;
    `c.can_see` is our own sight and answers the opposite question.

    **One reroll per use, which is the printed "one attack roll", and the
    watch has to carry that rather than a flag.** It must outlive the first
    swing -- the primary may miss a target that can see the character and
    the off-hand hit one that cannot -- so it ends itself on the reroll and
    the body ends it at the bottom either way. A flag would leave an
    unspent watcher live, and an action point buys a second standard
    action: two watchers would both answer one miss and reroll it twice.
    The rider had neither, and offered a reroll on every qualifying miss
    the row ever made.
    """
    me, ref = c.me, c.ref
    held: list[Any] = []

    def again(ev: Any) -> None:
        if ev.attacker != me or getattr(ev, "power", "") != ref:
            return
        if ev.target is None or not unseen_by(c.world, ev.target, me):
            return
        if held:
            c.end_effect(held.pop(), why="the one reroll is spent")
        with c.credit("f982"):
            c.reroll_attack(keep="new", ev=ev)

    held.append(c.watch(Miss, again, until=When.EOT, on=me,
                        label=f"{ref} reroll"))
    return held[0]


@power(
    "p2099",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.INVIGORATING],
    attack=Attack(STR, vs=AC),
)
def p2099(c: Cast) -> None:
    """Three Arena Fighting feats hang a clause here, and one applies.

    #550's convention, and `p704` carries the grouping rule. The chain is
    `f992`, `f973` and `f3245`; `f1298` carries no bracket and is a plain
    `if` beside it, which was an `elif` once and was wrong.

    **The docstring here used to say `f973` and `f3245` were "not written
    yet" and that was false** -- both were written, as *riders*:
    `f973` registered `used={"p2099": …}` in `feats/exploits.py` and
    `f3245` reached it through `_on_hit_with`. So this row's remaining work
    was never authoring, it was the **migration** #550 is about, and the
    stale sentence cost a reader the measurement twice over.

    **`f973` is laid before `c.strike()` and the other two after, which is
    one chain and not two.** Its clause is a bonus to *this* row's attack
    roll, so a `Hit` rider is announced after the roll is already made --
    the note its rider helper carried, kept here because the reason
    outlives the helper. `c.declare` runs first either way, so the choice
    between the three is made before anything reads it, which is what the
    card means by declaring before the attack.

    Each feat keeps its other powers as riders and its own standing
    bonuses: `f3245` prints a Heal bonus that is not about this row, and
    neither feat is fully migrated, so neither takes `implemented_in=`.

    `f1317` and `f2363` are Lesser Style and want a second chain.
    """
    arena = c.declare("Arena Fighting", "f992", "f973", "f3245")
    # **Each clause wrapped in `c.credit`**, which this chain predated: it
    # was migrated before Camille's call on the attribution fork, so what
    # it laid was credited to this row and `audit._claimed` lost each
    # feat's only evidence. #1089.
    if arena == "f973":
        with c.credit("f973"):
            # "If you have no temporary hit points when you use this
            # exploit."
            health = c.world.get(c.me, Health)
            if health is not None and health.temp == 0:
                c.bonus("attack", 1, on=c.me, until=When.EOT, once=True)
    if not c.strike():
        return
    c.damage(c.w(2 if c.level >= 21 else 1), c.str_mod)

    if arena == "f992":
        with c.credit("f992"):
            c.bonus(FORT, 1, on=c.me, until=When.SONT, kind="feat")
    elif arena == "f3245":
        with c.credit("f3245"):
            # "The next saving throw you make" -- `once=True`, or the bonus
            # is paid on every save until the duration lapses. The feat's
            # own docstring records that and it travels with the clause.
            c.bonus("save", 2, on=c.me, until=When.SONT, once=True)
    # f1298 carries no bracket and stacks with the arena feat above. This
    # was an `elif` and was wrong.
    if (c.feat("f1298") and c.int_mod > 0
            and any(c.is_kind(word, on=c.target) for word in _NAMED_KINDS)):
        with c.credit("f1298"):
            c.temp_hp(c.int_mod, on=c.me)


@power(
    "p2104",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=two_melee,
    requires_text="needs two melee weapons",
)
def p2104(c: Cast) -> None:
    """The errata'd text, which drops the level 21 line from both halves.

    **Three feats' clauses are written in here** (#550): a feat naming one
    power has its clause in that power rather than registering a rider
    against it from its own file, with `c.credit` naming the feat for what
    this body does. All three are `[Arena Fighting]`, so they are one
    `c.declare` chain and exactly one pays per use -- read off the
    declaration and never off `c.feat`, which is true of every feat held
    and cannot say which is being applied.

    `f974` also prints a clause on this row and is **not** in the chain: it
    is a `swaps=` entry, registered with `c.pre_empt` against the
    `off_damage` word below, and substitutes the off-hand's damage rather
    than paying beside it.

    Both of this row's swings happen in one body call -- its target line is
    one creature and the off-hand picks its own victim -- so "if both
    attacks hit" is readable here and needs no `PowerResolved`. The
    declaration comes first, which is the printed rule, and `f982`'s
    clause has to arm before the roll as well: see
    `_reroll_against_the_unsighted`.
    """
    arena = c.declare("Arena Fighting", "f982", "f988", "f989")
    offered = _reroll_against_the_unsighted(c) if arena == "f982" else None
    # **`f1237`'s shift, offered in all three printed windows and taken at
    # most once** (#550). *"You can shift 1 square before, between, or
    # after the two attacks."* The latch is what makes it one shift rather
    # than three: `c.may` is consent and not a resource test, so a bare
    # offer at each window would hand out three squares of movement.
    #
    # `c.feat`, not `c.declare`: `f1237` prints no bracketed category, so
    # it is never a chain member and must not be read off `arena`. Its own
    # marker named `c.declare(f1237)`, which could not have come true.
    #
    # The two-weapon half of the same card is in `f1237`'s own body --
    # `c.split_weapon` -- because this row's `requires=two_melee` is read
    # *before* any body runs, so a split laid here would come too late to
    # let the row be used at all.
    chained = c.feat("f1237") and any(
        w.ref == "w3623" for w in c.held(on=c.me))

    def chain_shift() -> None:
        # **The latch lives on the creature, not in this closure.** `p87`
        # and `p2104` can have their bodies run **once per swing** --
        # `c.first`/`c.last`/`c.branch` are what tell one call from the
        # next -- so a `shifted = [False]` local is re-created each time
        # and the card's one shift became two. Measured: 2 squares on
        # `p87`, 1 on `p2104`, which is why the driver rule asserts the
        # distance and not merely that something moved.
        #
        # `strikers.extra_damage` records the same correction in its own
        # words: the latch moved out of a closure so it could be asked
        # from outside.
        if not chained or c.latched("f1237 shift", per_turn=True):
            return
        if not c.may("shift 1 square (f1237)"):
            return
        c.latch("f1237 shift", per_turn=True)
        with c.credit("f1237"):
            c.shift(1)

    chain_shift()                       # before
    primary = c.target
    first_landed = c.strike()
    if first_landed:
        c.damage(c.w(1))
    chain_shift()                       # between
    others = sorted(e for e in c.within(1, side="enemy") if e != c.target)
    second = c.choose(others, "who the off-hand catches") if others else None
    second_landed = second is not None and c.attack(c.str_, AC, on=second)
    if second_landed:
        # `on=second` because the clause is about the off-hand's victim and
        # not the primary target, which is what `c.target` still holds.
        c.instead_of("off_damage",
                     lambda: c.damage(c.w(1, hand="off"), on=second),
                     on=second)
    chain_shift()                       # after
    # Both swings are over, so the one reroll this use offered is spent or
    # declined either way.
    if offered is not None:
        c.end_effect(offered, why="this use is over")
    if not (first_landed and second_landed) or primary is None:
        return
    if arena == "f988":
        with c.credit("f988"):
            # "Shift 1 square to a square adjacent to either target."
            _shift_beside(c, 1, primary, second)
    # **`on=c.me`, and it was missing.** `c.held` follows `c.target` --
    # `docs/AUTHORING.md` lists it among the verbs that do and
    # `c.my_weapon`'s docstring says so outright -- so a bare call asked
    # what the *creature being hit* was holding. A monster is spawned with
    # an empty `Gear()`, so this gate answered False in every fight and
    # `f989`'s clause here could never pay. Driven on a board:
    # `c.held()` returns 0 for a caster holding two weapons. The same fault
    # was in four places in `powers/ranger/level_1.py`.
    elif arena == "f989" and len(c.held(what="light blade", on=c.me)) > 1:
        with c.credit("f989"):
            # "+2 feat bonus to attack rolls and damage rolls with
            # opportunity attacks" -- the damage context carries
            # `opportunity`, so both halves are gated modifiers.
            for what in ("attack", "damage"):
                c.bonus(what, 2, on=c.me, until=When.SONT, kind="feat",
                        when=lambda ctx: bool(ctx.get("opportunity")))


@power(
    "p2105",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p2105(c: Cast) -> None:
    """The slide is into the square the fighter just left, so the square is
    read before the step and named to `c.slide` afterwards.

    **`f990`'s clause is written in here**, which is #550's convention: a
    feat naming one power has its clause in that power rather than
    registering a rider against it, with `c.credit` naming the feat for the
    step this body takes.

    Read off `c.declare` and not `c.feat`: `f990` is `[Arena Fighting]`, so
    one feat of that bracket applies to one use and `c.feat` is true of
    every feat held. The chain is one branch long, and the two other Arena
    Fighting feats naming this row are not candidates for it -- both are
    `swaps=` entries, which **substitute** the printed shift below rather
    than paying beside it.

    **It goes above `c.strike()`, and that window is the half the rider had
    wrong.** The printed clause is "you can shift 1 square *before* the
    attack" and it was registered in `_riders`' default table, which is a
    `Hit` watcher -- so out there it paid after the swing, which is the one
    moment the step cannot be taken at. Moving the clause is what fixes it.
    """
    arena = c.declare("Arena Fighting", "f990")
    if arena == "f990":
        with c.credit("f990"):
            c.shift(1)
    if not c.strike():
        return
    c.damage(c.w(2 if c.level >= 21 else 1), c.str_mod)
    def step_and_drag() -> None:
        vacated = c.here
        if c.shift(1) and vacated is not None:
            c.slide(1, to=vacated)

    # The shift and the slide into the vacated square are one printed
    # clause, so they are replaced together: a feat that forgoes the shift
    # has nothing left for the slide to aim at.
    c.instead_of("shift", step_and_drag)


@power(
    "p2620",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC, plus=2),
)
def p2620(c: Cast) -> None:
    """The Effect line is the price: the opening is handed to the target
    whether the swing landed or not.

    **`f983`'s clause is written in here**, which is #550's convention: a
    feat naming one power has its clause in that power rather than
    registering a rider against it from its own file. `c.credit` is
    Camille's call on the attribution fork, so the effect this body lays
    is reported as the feat's.

    **Read off `c.declare` and never off `c.feat`.** `f983` is
    `[Arena Fighting]`, and one feat of that bracket applies to one use of
    a power -- `c.feat` is true of every feat the character holds and
    cannot say which one is being applied. The chain is one branch long:
    the other Arena Fighting feats naming this row are still riders in
    their own files, so they still stack with this one, which the printed
    rule forbids. That is the migration being partway through rather than
    a reading of the cards.

    It sits **inside the hit branch**, which is the window its rider was
    registered in -- `_riders`' default table is a `Hit` watcher.
    """
    arena = c.declare("Arena Fighting", "f983")
    victim = c.target
    if c.strike():
        c.damage(c.w(2 if c.level >= 21 else 1), c.str_mod + heavy_rider(c))
        if arena == "f983" and victim is not None:
            with c.credit("f983"):
                # A -1 penalty to the target's Will defence until the end
                # of the character's next turn, which is the whole of the
                # clause the rider laid.
                c.penalty(WILL, 1, on=victim, until=When.EONT)
    if victim is not None:
        c.grants_advantage(on=c.me, to=victim, until=When.SONT)


@power(
    "p7400",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=FORT),
    instead_of_basic="charge",
)
def p7400(c: Cast) -> None:
    if c.strike():
        c.flat(c.str_mod)
        c.prone()


@power(
    "p9993",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=Target("enemy", 1, label="creature marked by you", relation=Relation.MARKED_BY),
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC, plus=-2),
    requires=two_handed,
    requires_text="needs a two-handed weapon",
    instead_of_basic="*",
)
def p9993(c: Cast) -> None:
    if c.strike():
        extra = 2 * c.con_mod if c.level >= 21 else c.con_mod
        c.damage(c.w(2 if c.level >= 21 else 1), c.str_mod + extra)


# -- encounter --------------------------------------------------------------


@power(
    "p2102",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.INVIGORATING],
    attack=Attack(STR, vs=FORT),
)
def p2102(c: Cast) -> None:
    """No weapon dice at all: the daze is the whole of the hit, and the
    heavy groups add a flat modifier on top."""
    if not c.strike():
        return
    c.dazed(until=When.EONT)
    # **No heavy weapon, no damage at all.** The Hit line prints only the
    # condition; the damage is the `Weapon:` clause, conditional on an axe,
    # a hammer or a mace. `heavy_rider` answers 0 for anything else -- and
    # `c.damage(0, 0)` still adds `_enhancement()`, so the row dealt 1 at
    # heroic and would deal 6 at epic where the card prints nothing. #1225.
    #
    # Guarded rather than switched to `c.flat`: the heavy branch reads
    # *"the attack deals damage equal to your Constitution modifier"*, and
    # "the attack deals" is a damage line, so the enhancement belongs
    # there. Only the zero case was unarguable.
    heavy = heavy_rider(c)
    if heavy:
        c.damage(0, heavy)


@power(
    "p2107",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=UpTo(2),
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=two_melee,
    requires_text="needs two melee weapons",
)
def p2107(c: Cast) -> None:
    """One attack per target, and the second target takes the off-hand's
    dice -- which `c.first` is what tells them apart."""
    if c.strike():
        c.damage(c.w(1, hand="main" if c.first else "off"), c.str_mod)
        c.slide(1)


@power(
    "p2108",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p2108(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod + (c.dex_mod if c.wielding("two-weapon") else 0))
        c.grants_advantage(until=When.EONT)


@power(
    "p4312",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p4312(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod + (c.wis_mod if c.bloodied() else 0))


@power(
    "p4313",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC, plus=-1),
)
def p4313(c: Cast) -> None:
    """"Melee weapon +1 reach" is a reach of 2 for everything the fighter
    can hold -- every one of its weapon groups is reach 1."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)


@power(
    "p9991",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=two_handed,
    requires_text="needs a two-handed weapon and a charge",
    is_charge=True,
)
def p9991(c: Cast) -> None:
    """A row whose printed Requirement *is* the charge.

    `c.charge_at` reaches its swing through `use`, which refuses to re-enter
    a row already in flight, so the flag goes up by hand and `c.run_at`
    walks. The riposte is armed only for the run: the opportunity attacks it
    punishes are the ones the charge provoked, so the watcher comes down
    before the swing.
    """
    victim = c.target
    if victim is None:
        return
    me = c.me

    def answer(ev: AttackDeclared) -> None:
        if ev.target == me and getattr(ev, "opportunity", False):
            c.flat(c.con_mod, on=ev.attacker, from_attack=False)

    guard = c.watch(AttackDeclared, answer, until=When.EOT, on=me, label=f"{c.ref} spines")
    ran = c.run_in(victim)
    c.world.effects.end(guard, "the run is over")
    if ran and c.strike(on=victim):
        c.damage(c.w(1), c.str_mod + c.con_mod, on=victim)


# -- daily ------------------------------------------------------------------


@power(
    "p2119",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p2119(c: Cast) -> None:
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(3), c.str_mod)
    me = c.me
    steps = max(0, c.dex_mod)

    def keep_up(ev: MoveEnd) -> None:
        if ev.actor == victim and steps and c.may("keep pace", who=me):
            c.shift(steps)

    c.watch(
        MoveEnd, keep_up, until=When.ENCOUNTER, on=me, label=c.ref,
        action=ActionType.IMMEDIATE_REACTION,
    )


@power(
    "p2124",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.INVIGORATING],
    attack=Attack(STR, vs=AC),
)
def p2124(c: Cast) -> None:
    """Already slowed, and it is pinned instead -- asked before the damage,
    because nothing here changes the answer and reading it after is a
    needless order dependency."""
    if not c.strike():
        c.half_damage(c.w(2), c.str_mod)
        return
    stuck = c.is_(Condition.SLOWED)
    c.damage(c.w(2), c.str_mod + heavy_rider(c))
    if stuck:
        c.immobilized(until=When.SAVE_ENDS)
    else:
        c.slowed(until=When.SAVE_ENDS)


@power(
    "p4314",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p4314(c: Cast) -> None:
    """"One creature you're flanking" is a narrowing of the Target line the
    header cannot hold; see the report. The damage rider counts allies
    beside the target, which is a different question and is asked here."""
    victim = c.target
    if victim is None:
        return
    beside = len([a for a in c.within(1, of=victim, side="ally") if a != c.me])
    if c.strike():
        c.damage(c.w(3), c.str_mod + beside * c.dex_mod)
    else:
        c.half_damage(c.w(3), c.str_mod + beside * c.dex_mod)


@power(
    "p4315",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.RELIABLE],
    attack=Attack(STR, vs=AC),
)
def p4315(c: Cast) -> None:
    """"No mark can supersede this one" has no expression -- `MARKED_BY`
    allows a creature one marker and the newest wins -- and the clause about
    being knocked unconscious is a second ending on a duration that already
    runs to the end of the fight. Both are in the report.
    """
    if c.strike():
        c.damage(c.w(3), c.str_mod)
        c.mark(until=When.ENCOUNTER)


@power(
    "p4316",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p4316(c: Cast) -> None:
    """Three swings with a step between them. The second and third are an
    Effect line, so they happen whether the first landed or not, and each
    step is aimed at whoever the next swing is for."""
    struck = {c.target}
    result = c.strike()
    if result:
        c.damage(c.w(1), c.str_mod + (c.dex_mod if result.advantage else 0))
    for prompt in ("who the second swing catches", "who the third swing catches"):
        c.shift(1)
        pool = sorted(e for e in c.within(1, side="enemy") if e not in struck)
        nxt = c.choose(pool, prompt) if pool else None
        if nxt is None:
            return
        struck.add(nxt)
        again = c.attack(c.str_, AC, on=nxt)
        if again:
            c.damage(c.w(1), c.str_mod + (c.dex_mod if again.advantage else 0), on=nxt)


@power(
    "p9364",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=two_melee,
    requires_text="needs two melee weapons",
)
def p9364(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(1), c.str_mod)
        c.ongoing(5)
    else:
        c.half_damage(c.w(1), c.str_mod)
    others = sorted(e for e in c.within(1, side="enemy") if e != c.target)
    second = c.choose(others, "who the off-hand catches") if others else None
    if second is None:
        return
    if c.attack(c.str_, AC, on=second):
        c.damage(c.w(1, hand="off"), c.str_mod, on=second)
        c.ongoing(5, on=second)
    else:
        c.half_damage(c.w(1, hand="off"), c.str_mod, on=second)


@power(
    "p9992",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC, plus=-2),
    requires=two_handed,
    requires_text="needs a two-handed weapon",
)
def p9992(c: Cast) -> None:
    """The slide and the step come *before* the roll, which is what makes
    the -2 worth taking: the fighter ends up where the swing is best."""
    victim = c.target
    if victim is None:
        return
    pos = c.world.get(victim, Position)
    theirs = pos.square if pos is not None else None
    if c.slide(1) and theirs is not None:
        c.shift(1, to=theirs)
    if c.strike():
        c.damage(c.w(3), c.str_mod + c.con_mod)
    else:
        c.half_damage(c.w(3), c.str_mod + c.con_mod)
