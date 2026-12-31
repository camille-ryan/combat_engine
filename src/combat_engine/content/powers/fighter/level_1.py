"""Fighter, level 1."""

from __future__ import annotations

from typing import Any

from combat_engine.content.poisons import secondary_poison
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    ONE_CREATURE,
    STANDARD,
    STR,
    Attack,
    Cast,
    Condition,
    Gear,
    Keyword,
    Melee,
    Moved,
    When,
    power,
)
from combat_engine.engine.grid import Square, distance
from combat_engine.engine.query import squares as squares_of

MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]

#: The four holds `f1300`'s clause on `p997` names together.
#:
#: **Copied rather than shared, and that is the convention's stated cost.**
#: `f1300` names four rows and its clause goes into each of their bodies
#: (#550), so this tuple follows it. A shared home was considered and
#: rejected twice over: `content/powers/` importing from `content/feats/`
#: would reverse the import direction the tree already has in eight places,
#: and a general `c.held_fast()` would be one symbol serving several needs --
#: three other files in the tree name *different* held sets for different
#: printed lines, which is why there is no general one.
_HELD_FAST = (
    Condition.IMMOBILIZED,
    Condition.RESTRAINED,
    Condition.STUNNED,
    Condition.UNCONSCIOUS,
)

#: The zone `f1305`'s clause on `p992` reads -- the caster's own `p2473`.
_CLOUD = "p2473"


def _others_in_cloud(c: Cast, hit: int) -> list[int]:
    """"All other enemies within the area" of the caster's own `p2473`.

    Empty unless the creature just hit is standing in it, which is the
    clause's first half. `Cast.zone` labels a zone with the ref that laid
    it when the row passes no `label=`, so that ref is the whole match.

    Copied from `feats/general_h.py`, where `f1305`'s clause on `p87` still
    uses it. **The heaviest duplication this migration has cost so far**,
    and the first one big enough to argue about: fifteen lines of reader,
    not three lines of clause. It takes the creature hit rather than the
    `Hit` event, because a body has `c.target` and no event.
    """
    area: frozenset[Square] = frozenset()
    for _zid, zone in c.world.zones.all():
        if zone.owner == c.me and zone.label == _CLOUD:
            area = zone.squares
            break
    inside = c.in_squares(area, side="enemy") if area else []
    return [] if hit not in inside else [f for f in inside if f != hit]


@power(
    "p997",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p997(c: Cast) -> None:
    """Two feats pay their clause on this row's **miss**, and they stack.

    #550's convention. See `p704` for the grouping rule; in short, the
    compendium brackets a feat's category after its name and Camille's
    rule is one `[Arena Fighting]`, one `[Lesser Style]`, any number of
    unbracketed.

    `f994` and `f972` are Arena Fighting and are read off `c.declare`,
    which is called before the attack, so only one of them pays.
    `f1300` carries no bracket and is a plain `c.feat` test that stacks
    with either. **The first version chained the two**, on a family split
    inferred from the books instead of read from the bracket.

    All three hang on the miss and not the hit, which is unusual and is
    why they sit after the early return: one pays "damage equal to your
    Strength modifier **+2**" where the printed row already pays the
    modifier, one pays against a held target whether the blow landed or
    not, and `f972` trades the miss away entirely. Six of this row's
    eight printed feat clauses are miss-clauses, which is unusual enough
    to be worth saying.

    **`f972` is "in lieu of dealing damage on a miss", so it returns and
    pays nothing else.** The plainer reading -- skip only the printed
    line and let `f1300` still pay -- leaves the character dealing damage
    on a miss, which is the thing the card traded away. The declaration
    already keeps `f994` out of the same use; `f1300` is unbracketed and
    would otherwise stack.

    **Two more Arena Fighting feats and three Lesser Style feats name this
    row and are not written yet**, and the Lesser Style chain does not
    exist.

    **`f3230` still cannot come here, and the reason this note gave was
    the wrong one.** It said the clause "is once per encounter, which a
    body has no latch for" -- that half was falsified by `c38c0cd2`, which
    added `c.once_per_board` ("True the first time this row asks on this
    board, False ever after"), the sentence exactly.

    The real blocker is **whose** latch. `f3230`'s limit is once per
    encounter across the **four** powers its Associated Powers line names,
    and `once_per_board` keys on `(self.ref, *key)` -- the calling row's
    own ref. So a body here would hold `("p997", "f3230")` while the watch
    covering the other three holds its own, and a character would get the
    advantage **twice** in an encounter where the card gives it once.

    So this clause wants a once-per-board latch keyed to the *feat* rather
    than the row, or all four powers migrated together. Until then the
    rider is the only place the limit can be counted once.

    `f979` is the one that genuinely cannot come: it is `todo=` on
    `c.in_vehicle()` and nothing here works, so there is no clause to move.
    """
    arena = c.declare("Arena Fighting", "f994", "f972", "f971")
    if c.strike():
        c.damage(c.w(1), c.str_mod)
        return
    # **`on=c.me`.** `c.race_of` falls through to `c.target`, which here is
    # the enemy -- a bare call asks the victim's race and is False for every
    # character in the game.
    #
    # `c.use_power` returns False when the row is spent, which is the card's
    # "if it is available" read from the other side: the trade is only taken
    # when the free action can really be had, so a spent racial power leaves
    # the printed miss damage standing.
    if (arena == "f972" and c.race_of(on=c.me) == "r1"
            and c.may("use the racial power instead of the miss damage",
                      who=c.me, default=False)
            and c.use_power("p1448")):
        return
    # A miss still does something, and a two-handed weapon does more.
    figure = c.str_mod if c.wielding("two-handed") else c.str_mod // 2
    if arena == "f971" and c.target is not None:
        # f971: "deal damage to the target **or** one enemy adjacent to the
        # target". An *or*, so the figure is paid once and the only question
        # is where -- written as a rider it would pay both, which is a row
        # stronger than its card. It is this row's own printed miss damage
        # being redirected, so it has to be decided here and not registered
        # from outside, which is what the feat's old marker was asking for.
        #
        # `side="enemy"` is read from the caster, so this is "an enemy of
        # mine standing next to my target" and not the target's own side.
        #
        # **No `c.credit` here, deliberately, and it is the one branch of
        # this row that must not have one.** The other two clauses pay
        # something extra and are the feat's, so #1089 wraps them. This one
        # pays nothing extra: it *relocates* the row's own printed miss
        # damage, as the paragraph above says. Crediting `f971` would hand
        # the row's own damage to the feat -- `audit._dealt_by` would report
        # the feat dealing it and the row dealing nothing -- which is the
        # redirect trap: a row credited for damage it only moved.
        beside = [
            foe for foe in c.within(1, of=c.target, side="enemy")
            if foe != c.target
        ]
        picked = c.choose([c.target, *beside],
                          "f971: who takes the miss damage")
        c.flat(figure, on=picked if picked is not None else c.target)
    else:
        c.flat(figure)
    # **Two, not Strength modifier + 2.** The line above already pays the
    # modifier on a two-handed miss, so the full printed figure would pay
    # it twice. #299's trap, and the reason this row was read before the
    # clause was written.
    if arena == "f994" and c.wielding("two-handed"):
        with c.credit("f994"):
            c.flat(2, on=c.target)
    # f1300 carries no bracket, so it stacks with the arena feat above
    # rather than being chained to it. This was an `elif` and was wrong.
    if (c.feat("f1300") and c.con_mod > 0
            and any(c.is_(hold, on=c.target) for hold in _HELD_FAST)):
        with c.credit("f1300"):
            c.flat(c.con_mod, on=c.target)


def _a_ranged_row(ctx: dict[str, Any]) -> bool:
    """Any opportunity window a ranged power opened.

    `ctx["why"]` reads `"<ref> is a ranged power"`. The shape needs no
    second test: `Power.provokes_on` opens this window for `ranged`,
    `area_burst` and `wall` and nothing else, so re-checking it here
    would be a second copy of that rule.
    """
    return str(ctx.get("why", "")).endswith("is a ranged power")


def _thrown_instead_of_the_splash(c: Cast, arena: str) -> bool:
    """`f977`'s clause on `p992`. True when the splash was traded away.

    The caller reads the return rather than this laying the damage
    itself, because what the card forgoes is a line in `p992`'s body and
    the body is the only thing that can decline to run it.

    The swing is the character's own ranged basic attack, which rolls
    `Pick.BY_WEAPON` -- Strength for a heavy thrown weapon, Dexterity for
    a bow -- so the weapon the card names is tested in the gate and not
    forced at the swing.

    **"Does not provoke opportunity attacks" is held for the one throw
    and ended straight after.** Left standing it would exempt every
    ranged power for the rest of the turn, which is a different and much
    stronger card.

    The reach is `c.within(10)` because that is the printed range of the
    ranged basic attack: a creature further off is not a legal target for
    the swing, so offering it would be a menu entry that cannot be taken.

    **The throw names its weapon, and that is what made the clause
    fire.** `engine/basic.py`'s `rba` declares `reach=Ranged(10)` and no
    `thrown_by_hand=True`, so `Power.can_branch` asked for `gear.ranged`
    and refused the swing to a character carrying only a thrown melee
    weapon -- which is every character this clause is printed for.
    Measured then: `c.basic(ranged=True)` returned False and emitted
    nothing, which is `f977`'s `dropped=("c.basic(with_=)",)` showing up
    in the code.

    `c.basic(with_=)` gates on the **named** weapon instead of on what is
    in hand, and rolls its dice and its enhancement -- so the heavy thrown
    weapon the card names is both what passes the gate and what is
    thrown.

    The ordering is unchanged and still deliberate: the throw happens
    before the trade is counted, so the printed splash lands whenever the
    throw could not be made. Written the obvious way round -- forgo, then
    throw -- it would cost the splash and give nothing back, and a row
    that takes a price for no benefit is worse than one that does not
    fire.
    """
    if arena != "f977" or not c.wielding("heavy thrown"):
        return False
    far = [e for e in c.within(10, side="enemy") if e != c.target]
    if not far:
        return False
    if not c.may("forgo the splash to throw at another creature",
                 who=c.me, default=False):
        return False
    who = c.choose(far, f"{c.ref}: who to throw at")
    if who is None:
        return False
    # **The swing names the weapon it throws**, which is what makes this
    # clause fire at all: `basic.rba` declares `Ranged(10)` and no
    # `thrown_by_hand`, so `Power.can_branch` asks for `gear.ranged` and
    # refuses every character this is printed for -- each carrying a
    # thrown *melee* weapon and no bow. `c.basic(with_=)` gates on the
    # named weapon instead, and rolls its dice and its enhancement.
    #
    # The heaviest thrown weapon held, so a character carrying two throws
    # the one the card means rather than whichever sorts first.
    gear = c.world.get(c.me, Gear)
    arm = max(
        (w for w in (gear.melee if gear is not None else [])
         if w.thrown is not None and "heavy thrown" in w.properties),
        key=lambda w: (w.damage, w.ref), default=None,
    )
    if arm is None:
        return False
    quiet = c.no_provoke(on=c.me, until=When.EOT, when=_a_ranged_row)
    try:
        return c.basic(ranged=True, on=who, with_=arm.ref)
    finally:
        if quiet is not None:
            c.end_effect(quiet, why="the throw is over")


@power(
    "p992",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p992(c: Cast) -> None:
    """Three feats hang a clause on this hit and **none of them conflict**.

    #550's convention. `f1299`, `f1304` and `f1305` carry no category
    bracket in the compendium, so nothing limits how many of them apply
    to one use: three plain `if`s.

    **This row was the clearest casualty of my own mistake.** It shipped
    as a three-way `if`/`elif` chain, on the reasoning that all three
    printed names end in the same word -- and the word is not the
    category. The bracket is. A character holding all three was being
    given one clause of the three it is entitled to.

    `f3188`, `f977`, `f987` and `f993` are Arena Fighting and `f2356` and
    `f2714` are Lesser Style. **`f993` (#780) and `f977` are written** and
    are the whole of the Arena Fighting chain; the other two and both
    Lesser Styles still want theirs.

    **`f977` forgoes the *splash*, not the attack's own damage, and that
    is the one reading in this body that differs from `f993`'s.** Its card
    says "forgo dealing damage to the adjacent enemy" and then names "one
    creature other than the target" as what it throws at -- so the
    sentence distinguishes the two creatures itself, and the one it calls
    adjacent is the second enemy this row catches. `f993`'s card says
    "an adjacent enemy" with no such second half, which is why that one
    reads the other way.

    **`f993` trades this row's damage for temporary hit points, and the
    trade needed no new verb.** Its marker said a row cannot decline its
    own damage. `c.strike()` rolls and does not pay -- the body pays, with
    `c.damage` -- so declining is not calling it. Only `f3188`, `f977` and
    `f987` are left off the `c.declare` list, because their clauses are
    not written and a declaration that picks a feat paying nothing is
    worse than no declaration.

    **Which damage.** The card says "forgo dealing damage to an adjacent
    enemy", and on a Melee 1 row both the creature struck *and* the second
    one caught by the splash are adjacent, so the phrase does not settle
    it on its own. Read as the damage dealt to the creature this use hit --
    the attack's own damage, which is what "forgo dealing damage" means
    everywhere else it is printed. The splash is a separate printed clause
    of this power rather than anything the feat speaks to, so it still
    lands. Said out loud because it is a reading and not a transcription.

    **The board cannot see the traded branch.** `c.choose` takes its first
    option here, and the first option is dealing the damage -- the printed
    behaviour with no feat applied, which is the right default. So the
    audit exercises the ordinary path and `drivers.damage_forgone_for_a_rider`
    is what exercises the trade.
    """
    arena = c.declare("Arena Fighting", "f993", "f977")
    if not c.strike():
        return
    traded = (arena == "f993" and c.adjacent()
              and c.choose([False, True],
                           "forgo the damage for temporary hit points"))
    if traded:
        c.temp_hp(c.con_mod, on=c.me)
    else:
        c.damage(c.w(1), c.str_mod)
    # And a second enemy beside you takes the modifier on its own.
    others = [e for e in c.within(1, side="enemy") if e != c.target]
    if others:
        beside = c.choose(others, "who else does it catch")
        if not _thrown_instead_of_the_splash(c, arena):
            c.flat(c.str_mod, on=beside, from_attack=False)

    foe = c.target
    if foe is None:
        return
    # **All three carry no bracket, so all three stack.** This was written
    # as one chain and that was wrong: the compendium tags a feat's category
    # in brackets after its name, and these have none, so nothing limits
    # how many of them apply to one use.
    if (c.feat("f1299") and c.wis_mod > 0
            and not any(o != foe for o in c.within(1, of=foe, side="enemy"))):
        with c.credit("f1299"):
            c.ongoing(c.wis_mod, on=foe)
    if c.feat("f1304"):
        with c.credit("f1304"):
            c.mark(on=foe)
    if c.feat("f1305") and c.str_mod > 0:
        with c.credit("f1305"):
            for other in _others_in_cloud(c, foe):
                c.flat(c.str_mod, on=other, from_attack=False)


@power(
    "p1000",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
    requires=lambda world, eid: _has_shield(world, eid),
    requires_text="needs a shield",
)
def p1000(c: Cast) -> None:
    """**`f995`'s second clause is written in here**, which completes that
    feat under #550's convention: a feat naming one power has its clause in
    that power rather than registering a rider against it from its own
    file. `p4542` carries the other half, and `f995` is an
    `implemented_in=` pointer now with no rider left.

    **Read off `c.declare` and not off `c.feat`.** `f995` is
    `[Arena Fighting]` and one feat of that bracket applies to one use of a
    power, so the choice is made before the attack -- the printed rule is
    that the declaration cannot depend on the roll. The chain is one branch
    long: `f984`, `f986` and `f3199` also name this row and are still
    riders in their own files, so they still stack with this one, which the
    printed rule forbids. That is the migration being partway through.

    **It sits at the top of the hit branch**, which is where its rider
    fired: `_riders`' default table is a `Hit` watcher and `Hit` is
    announced inside `c.strike()`, before this body pays the damage and
    before the push below moves anybody. Both of those matter to this
    clause, which reads where the target is standing and who is standing
    beside it.

    **The `Moved` watcher is the second of the two printed endings** --
    *"until the end of your next turn or until the target leaves its
    square, whichever comes first"* -- and it has to survive the move
    intact: `until=` carries one ending and the closure carries the other,
    with `held=held` binding the effect it is about. `Moved` carries both
    ends of the step, so "left its square" is one comparison rather than a
    remembered position.

    `break` rather than the rider's `return`: the printed line is "an
    ally", one of them, and this body has work after it.

    **This row's own push usually ends the bonus it just laid, and that is
    the two printed clauses meeting rather than a bug.** Driven on `f995`'s
    board: the body lays `p1000 ac+1` and `p1000 shield held`, then the
    push below moves the target out of its square, the watcher reads that
    `Moved` and `EffectExpired` fires -- inside the same use. The rider
    behaved identically, because its `Hit` watcher fired at the same point
    in the sequence; nothing changed in the move. The bonus survives
    whenever the push is declined or fails, which is what `c.instead_of`
    makes an option.

    **`f1297`'s clause is written in here too** (#550), and it is the one
    that **replaces** this row's push rather than adding to it: "you can
    slow the target until the end of your next turn instead of pushing
    it". It is unbracketed (`feat.category` is empty in `game.db`), so a
    plain `if` and not a `c.declare` chain.

    Out in `exploits._riders` it was a `Hit` rider that armed a one-shot
    `Window.BEFORE` veto of this row's own `ForcedMove` and slowed in its
    place, because by the time a rider runs the push has already happened.
    In the body the substitution is simply the other arm of an `if`: the
    push is skipped, so there is nothing to cancel and nothing to get
    wrong about the window.

    **It skips `c.instead_of` as well as the push, deliberately.** That
    read is where `f984`'s and `f986`'s registered substitutions for this
    same clause arrive, and only one card can replace one clause -- so
    taking this one forecloses those, which is what the printed sentences
    say. The choice is the same mid-body `c.choose` the rider made, with
    the same two options in the same order, so a headless fight behaves as
    it did.
    """
    arena = c.declare("Arena Fighting", "f995")
    if c.strike():
        foe = c.target
        if arena == "f995" and foe is not None:
            with c.credit("f995"):
                # "If you hit with this exploit, an ally adjacent to the
                # target gains a +1 shield bonus to AC until the end of
                # your next turn or until the target leaves its square --
                # whichever comes first."
                where = squares_of(c.world, foe)
                for friend in c.allies():
                    if friend == c.me or not c.adjacent_to(foe, friend):
                        continue
                    held = c.bonus(AC, 1, on=friend, until=When.EONT,
                                   kind="shield")

                    def moved(mv: Any, held: Any = held) -> None:
                        if mv.actor == foe and mv.to not in where:
                            c.end_effect(held, why=f"{c.ref} target moved")

                    c.watch(Moved, moved, on=c.me, until=When.EONT,
                            label=f"{c.ref} shield held")
                    break
        c.damage(c.w(1), c.str_mod)
        def push_and_follow() -> None:
            vacated = c.there
            if c.push(1):
                # step into the space it was driven out of
                c.shift(to=vacated)

        if (foe is not None and c.feat("f1297")
                and c.choose(["slow", "push"], f"{c.ref}:instead") == "slow"):
            with c.credit("f1297"):
                c.slowed(on=foe, until=When.EONT)
        else:
            c.instead_of("push", push_and_follow)


@power(
    "p1758",
    level=1,
    cls="fighter",
    usage=AT_WILL,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC, plus=2),
)
def p1758(c: Cast) -> None:
    """No ability modifier on the damage: the +2 to hit is what it buys.

    **Three feats of the exclusive category name this row and only two of
    them could come here**, which is the first time #550's convention has
    failed to deliver its main promise. `f978` and `f985` are the chain;
    `f981` is still a rider in `feats/exploits.py` and **stacks with
    whichever of these pays**, which the printed rule does not allow.

    Why it could not move: `f981`'s clause asks whether the target has
    damaged the character *since the end of their last turn*. That is a
    memory, not a question about the board, and it has to be armed before
    the blow it remembers -- `_riders` arms it through `setup=` when the
    trait arms at the start of the fight. A body runs far too late: the
    damage happened already, so a set built here is empty by construction
    and the clause would silently pay nothing. `_hurt_me_since`'s own
    docstring records that as how the first attempt at it failed.

    So this row's exclusivity is **partial and the instrument says so** --
    `drivers.py at_most_one_applies` carries `f981` as a known rider and
    skips rather than claiming the chain is complete. #556 is the fix:
    promote that memory into the engine, where nothing has to arm it.

    The two that did move are read off `c.declare`, called before the
    attack, so the choice between them cannot depend on the roll.

    `f1102` and six others also name this row in other categories and
    stack legitimately. **`f1102`'s clause is written in now** (#550),
    below the Arena chain and outside it: it is **unbracketed**
    (`feat.category` is empty in `game.db`), so it is a plain `if` rather
    than a fourth arm of the `c.declare` -- adding it to the chain would
    have made it exclude the Arena feats, which the printed rule does not.

    The clause needs the die, not just the outcome, so `c.strike()`'s
    `AttackResult` is kept: `result.natural` is the same field the `Hit`
    rider read off `ev.result`. It is paid before `c.damage` because that
    is where the rider fired -- `c.flat` is a separate blow, so paying it
    after the swing would land it on a creature this row may just have
    dropped.
    """
    arena = c.declare("Arena Fighting", "f978", "f985", "f981")
    if c.feat("f1307"):
        with c.credit("f1307"):
            # *"If you hit with this exploit, you also gain a +2 bonus to
            # the attack roll for any secondary poison attack."*
            #
            # **Laid BEFORE the strike, and that is not style.** A coated
            # weapon's `bite` is a watch on `Hit`, so it fires *during*
            # `c.strike()` and makes its secondary attack there -- a bonus
            # laid after the strike returns is already too late and would
            # pay nothing, silently. The "if you hit" half costs nothing
            # here: the bite only runs on a hit, so on a miss this is laid
            # and never read.
            #
            # Untyped, because the card prints "a +2 bonus" with no type
            # word. `once=True` so one hit buys one secondary attack.
            c.bonus("attack", 2, on=c.me, when=secondary_poison,
                    once=True, until=When.EONT)
    swing = c.strike()
    if not swing:
        return
    if (c.feat("f1102") and swing.natural >= 15
            and c.is_kind("undead")):
        with c.credit("f1102"):
            # "If you roll a natural 15 or higher when using this exploit
            # against an undead enemy, your attack deals extra damage
            # equal to your Strength modifier."
            c.flat(c.str_mod, on=c.target, hit=c.result)
    c.damage(c.w(2 if c.level >= 21 else 1))

    # **The gear read sits INSIDE the branch, and that is not tidiness.**
    # `chargen._does_more_than_damage` asks whether a body does anything
    # beyond rolling damage by reading the source, so a `c.world` read above
    # the gate counts -- and this row, whose card is a plain "+2 to hit, no
    # ability modifier on the damage", scored as a rider row and the draw
    # moved. A line that only one feat's clause needs belongs in that clause.
    #
    # **This used to say the function "skips clauses gated on `c.feat`".
    # It does not, and the claim was backwards.** It collects every `c.X`
    # off every source line holding `c.` and subtracts a 16-name whitelist;
    # `feat` is not in that whitelist, so a feat gate pushes a body *into*
    # the rider bucket rather than being skipped. The conclusion above is
    # unaffected -- the read still belongs in the branch -- but the reason
    # given for it was false, and a migrator trusting it would expect
    # moving a clause into a damage-only body to be free. It is not: the
    # first clause to land flips `has_a_rider` and owes a replay re-record.
    # #1092, and the reader's own faults are #1093.
    #
    # `c.my_weapon()` is the wrong verb here and was my first try: it
    # means "the weapon *this row's item* sits on", which a class power
    # has none of, so it answered None and this branch could never pay.
    # The row is melee-only, so the main hand is the weapon swung, which
    # is what `c.weapon_of` picked off the event before the clause moved.
    # **Each branch wrapped in `c.credit`**, which this chain predated: it
    # was migrated before Camille's call on the attribution fork, so what it
    # laid was credited to this row and `audit._claimed` lost the feat's only
    # evidence. #1089.
    if arena == "f978" and c.wielding("superior"):
        with c.credit("f978"):
            gear = c.world.get(c.me, Gear)
            weapon = gear.main if gear is not None else None
            if weapon is not None:
                c.flat(weapon.proficiency, on=c.target, hit=c.result)
    elif arena == "f985" and c.wielding("shield"):
        with c.credit("f985"):
            c.bonus(AC, 1, on=c.me, until=When.EONT, kind="feat")
    elif arena == "f981" and c.hurt_me_since():
        with c.credit("f981"):
            # "If the target dealt you damage since the end of your last
            # turn." `c.hurt_me_since` with no argument asks about
            # `c.target`, and reads the bus log rather than a remembered
            # set -- which is why this branch can live here at all. See the
            # docstring.
            c.flat(c.wis_mod, on=c.target, hit=c.result)


def _has_shield(world: object, eid: int) -> bool:
    from combat_engine.engine import Gear

    gear = world.get(eid, Gear)
    return bool(gear and gear.shield)


# -- encounter --------------------------------------------------------------


@power(
    "p1004",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p1004(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(1), c.str_mod)
        c.prone()


@power(
    "p1008",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p1008(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.slowed()
        # Slowed leaves shifting alone, so the second half of the line is a
        # real extra. Immobilised would stop walking too and is the wrong card.
        c.note(f"p1008: {c.target} also could not shift until the end of your next turn")


@power(
    "p1015",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p1015(c: Cast) -> None:
    """Two swings at two creatures, and the step is what joins them.

    The header carries the primary line, which is what a policy reads; the
    secondary rolls longhand because it has its own bonus.

    The shift is aimed rather than handed to the world's shift decider, which
    knows nothing about the swing that follows and will happily walk out of
    reach of it. The second creature is picked first, from anything a single
    step can reach, and the step goes to a square beside it. The shift is
    printed as optional, so standing still is allowed when the follow-up is
    already in reach.
    """
    if not c.strike():
        return
    c.damage(c.w(1), c.str_mod)
    primary = c.target
    pool = [e for e in c.within(2, side="enemy") if e != primary]
    second = c.choose(pool, "who the follow-up catches") if pool else None
    if second is None:
        c.shift(1)  # the step is granted whether or not there is a second swing
        return
    if not c.adjacent(second):
        beside = squares_of(c.world, second)
        steps = [
            s
            for s in c.world.reachable_squares(c.me, 1)
            if any(distance(s, f) <= 1 for f in beside)
        ]
        if steps:
            c.shift(1, to=steps[0])
    if c.attack(c.str_ + 2, AC, on=second):
        c.damage(c.w(1), c.str_mod, on=second)


@power(
    "p1427",
    level=1,
    cls="fighter",
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=MARTIAL_WEAPON,
    attack=Attack(STR, vs=AC),
)
def p1427(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        # "An ally of yours": the caster is not one of them.
        friends = [a for a in c.within(1, of=c.target, side="ally") if a != c.me]
        if friends:
            c.shift(2, who=c.choose(friends, "who gets clear"))


# -- daily ------------------------------------------------------------------


@power(
    "p1431",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.HEALING, Keyword.RELIABLE],
    attack=Attack(STR, vs=AC),
)
def p1431(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.surge(on=c.me)


@power(
    "p1524",
    level=1,
    cls="fighter",
    usage=DAILY,
    action=STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[*MARTIAL_WEAPON, Keyword.RELIABLE],
    attack=Attack(STR, vs=AC),
)
def p1524(c: Cast) -> None:
    if c.strike():
        c.damage(c.w(3), c.str_mod)
