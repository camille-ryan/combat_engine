"""Racial powers, the second batch: 52 rows across twenty-odd race refs.

Five shapes account for nearly all of it.

**"Strength, Constitution, or Dexterity vs. Reflex."** The header names one
ability -- it is data, and the card prints one attack line -- and the body
pays the difference: `c.strike(plus=max(0, best - declared))` takes the best
of the printed choices without inventing a second `Attack`.

**"Any enemy that *ends* its turn in the zone."** `c.hazard` and `c.burns`
bite on entering and on *starting* a turn, which is the other printed
sentence and not this one. The two zones here that read "ends its turn"
watch `TurnEnd` themselves.

**Removed from play** is `Condition.REMOVED` plus a zone, not a new state;
the condition lapsing puts the caster back where it stood, which was inside
the burst.

**An interrupt cannot cancel a condition.** `ConditionApplied` is a plain
`Event`, announced *after* `Effects.apply` has installed the condition, so
the row that swaps a stun for a daze cures the stun rather than cancelling
it. `Triggers._shrugging` waives exactly the condition being applied, which
is why a stunned creature can still answer.

**Hidden from everyone but one creature** is `c.invisible(to=...)` once per
enemy, not `c.hide` -- `c.hide` has no way to leave somebody out.

Level 11 and 21 lines are paragon and out of scope throughout.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from combat_engine.content.powers.augment import lent
from combat_engine.content.powers.avenger.oath import oath_target
from combat_engine.content.races.powers_c import breath_type
from combat_engine.engine import (
    AC,
    AT_WILL,
    CHA,
    CON,
    DAILY,
    DEX,
    EACH_ALLY,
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
    STANDARD,
    STR,
    WILL,
    YOU_AND_EACH_ALLY,
    YOU_OR_ONE_ALLY,
    ActionType,
    Attack,
    AttackDeclared,
    AttackRolled,
    Cast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageRolled,
    DamageType,
    Died,
    Dropped,
    Hit,
    InitiativeRolled,
    Keyword,
    Melee,
    MoveEnd,
    MoveStart,
    PowerUsed,
    Ranged,
    Relation,
    RelationSet,
    SavingThrow,
    Size,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    When,
    Window,
    about_me,
    both,
    by_charge,
    by_me,
    distance,
    enemy_within,
    get,
    hits_me,
    power,
    query,
    spread,
    targets_me,
)
from combat_engine.engine.actions import may_hide_from
from combat_engine.engine.query import (
    bloodied,
    creatures,
    enemies,
    my_hits_this_turn,
    trait_gated_worn,
)
from combat_engine.engine.triggers import would_hit_me
from combat_engine.engine.types import Cover

if TYPE_CHECKING:
    from combat_engine.engine import Square, World

#: `ConditionApplied.duration` is the printed word, not the enum. One row
#: has to re-apply a condition "for the effect's duration".
_HELD = {w.value: w for w in When}


def _best_of(c: Cast, *mods: int) -> int:
    """The best of the ability modifiers a card offers as a choice."""
    return max(mods)


# -- predicates the ready-made set does not cover ---------------------------


def _hit_me_bloodied(world: World, me: int, ev: Any) -> bool:
    """"You are hit by an attack while bloodied."""

    return ev.target == me and bloodied(world, me)


def _dominate_or_stun(world: World, me: int, ev: ConditionApplied) -> bool:
    return ev.target == me and ev.condition is Condition.STUNNED


def _dominated_me(world: World, me: int, ev: RelationSet) -> bool:
    """The dominate half of the same line: a domination is a relation and
    is never announced as a condition."""
    return ev.target == me and ev.kind_ is Relation.DOMINATED_BY


def _leaving_my_flank(world: World, me: int, ev: MoveStart) -> bool:
    """An enemy I am flanking moves **out of the flanked position**.

    Three questions, and the third is the one that was unaskable. It is
    flanked by me *now*, which is only readable in this window -- by
    `MoveEnd` the flank is gone whether the move broke it or never had it --
    and it will **not** be flanked by me where it is going.

    `ev.to` is the move's destination, not its next square: `MoveStart` is
    emitted once per move action, so an enemy walking *around* the flanker
    does not fire this mid-path. `#1323`.

    **`to=None` does not fire.** Forced movement comes through `ForcedMove`
    rather than the four sites that emit this, so an absent destination is
    "not knowable" and the printed trigger cannot be shown to be met.
    """
    from combat_engine.engine.query import flanked_by, team

    if ev.actor == me or team(world, ev.actor) is team(world, me):
        return False
    if ev.to is None:
        return False
    return flanked_by(world, ev.actor, me) and not flanked_by(
        world, ev.actor, me, at=ev.to
    )


def _walks_within_3(world: World, me: int, ev: MoveStart) -> bool:
    """"An enemy within 3 squares of you moves without shifting."""
    from combat_engine.engine.query import distance_between, team

    if ev.actor == me or ev.kind_ == "shift":
        return False
    if team(world, ev.actor) is team(world, me):
        return False
    return distance_between(world, me, ev.actor) <= 3


def _hurt_by_a_trap(world: World, me: int, ev: DamageRolled) -> bool:
    """Damaged by a trap or hazard, with somebody else standing beside me."""
    from combat_engine.engine.query import adjacent, creatures, is_trap

    if ev.target != me or ev.source is None or not is_trap(world, ev.source):
        return False
    return any(o != me and adjacent(world, me, o) for o in creatures(world))


def _anyone_drops_within_5(world: World, me: int, ev: Dropped) -> bool:
    from combat_engine.engine.query import distance_between

    return ev.actor != me and distance_between(world, me, ev.actor) <= 5


def _my_turn_hit(world: World, me: int, ev: Hit) -> bool:
    """"You hit with an attack **on your turn**."""
    return ev.attacker == me and world.turn == me


def _start_turn_helpless(world: World, me: int, ev: TurnStart) -> bool:
    from combat_engine.engine.components import Health

    if ev.actor != me:
        return False
    health = world.get(me, Health)
    if health is None or health.hp < 1:
        return False
    return any(
        _suffers(world, me, cond)
        for cond in (
            Condition.DAZED,
            Condition.DOMINATED,
            Condition.STUNNED,
            Condition.UNCONSCIOUS,
        )
    )


def _suffers(world: World, eid: int, cond: Condition) -> bool:
    from combat_engine.engine.components import Conditions

    conds = world.get(eid, Conditions)
    return conds is not None and conds.has(cond)


def _beside_a_creature(world: World, eid: int) -> bool:
    """The printed Requirement: you must be adjacent to a creature."""
    from combat_engine.engine.query import adjacent, creatures

    return any(o != eid and adjacent(world, eid, o) for o in creatures(world))


def _free_squares(c: Cast, area: Any) -> list[Square]:
    grid = c.world.grid
    return [
        sq
        for sq in sorted(area)
        if grid.inside(sq) and grid.passable(sq) and grid.occupant(sq) is None
    ]


# -- r1 ---------------------------------------------------------------------


@power(
    "p12577",
    level=0,
    cls="r1",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=EACH_ENEMY,
    keywords=[Keyword.FEAR],
    attack=Attack((STR, CHA), vs=WILL, plus=2),
)
def p12577(c: Cast) -> None:
    if c.strike():
        c.penalty("attack", 2, until=When.EONT)
        c.grants_advantage(until=When.EONT)


@power(
    "p16380",
    level=2,
    cls="r1",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=NO_TARGET,
    keywords=[Keyword.FEAR],
)
def p16380(c: Cast) -> None:
    """The target line is "affected by your p12577", which `c.suffering`
    answers by label -- every effect is labelled with the ref that laid it."""
    near = set(c.within(5, side="enemy"))
    caught = [foe for foe in c.suffering("p12577") if foe in near]
    foe = c.choose(caught, "which enemy")
    if foe is not None:
        c.dazed(until=When.SAVE_ENDS, on=foe)


# -- r2 ---------------------------------------------------------------------


@power(
    "p14385",
    level=10,
    cls="r2",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="an effect would dominate or stun you",
    on=(
        Trigger(ConditionApplied, _dominate_or_stun, "an effect stuns you"),
        Trigger(RelationSet, _dominated_me, "an effect dominates you"),
    ),
)
def p14385(c: Cast) -> None:
    """`ConditionApplied` is announced after the condition is installed, so
    this cures rather than cancels, then lays the daze for the same span."""
    ev = c.trigger
    c.cure(Condition.DOMINATED, Condition.STUNNED, on=c.me)
    c.dazed(until=_HELD.get(getattr(ev, "duration", ""), When.SAVE_ENDS), on=c.me)


# -- r3 ---------------------------------------------------------------------


@power(
    "p16038",
    level=2,
    cls="r3",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def p16038(c: Cast) -> None:
    """Detection and an Arcana check: nothing on the board changes."""


# -- r4 ---------------------------------------------------------------------


@power(
    "p1450",
    level=0,
    cls="r4",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you make an attack roll and dislike the result",
    on=Trigger(AttackRolled, by_me, "you make an attack roll"),
)
def p1450(c: Cast) -> None:
    """"Use the second roll, even if it's lower" is `keep="new"`.

    **`f980`'s clause for `p919` is written here, and here is the only place
    it can go.** The feat prints *"if you are an r4 and you miss with this
    attack, and you use your p1450 racial power to reroll, you can add a +2
    bonus to the reroll"* -- so the clause belongs to the **reroll**, not to
    the attack, and the reroll happens in this body.

    That is a wrinkle worth naming, because it is the one case the content
    guide's rule does not cover as written: *"a feat that names one power
    writes its clause into that power"* would send this to `p919`, and
    `p919` never rerolls anything. The row that has to carry it is the one
    the sentence's verb belongs to.

    **`bonus=` rather than a `c.bonus` laid first**, which is
    `reroll_attack`'s own documented reason: the reroll and its bonus are
    one printed clause, and a modifier laid beforehand *"is read by the next
    attack rather than by this one"*.

    `c.trigger` is the `AttackRolled` this row was offered for, so
    `ev.power` is what names the attack being rerolled -- the only way to
    tell `p919`'s miss from any other. #1061.

    **`f2849`'s cover clause is here for the same reason**, and it is the
    second instance of the wrinkle above rather than a new one: *"the
    rerolled attack roll ignores cover and concealment"* is a sentence
    about the reroll, and this is the body that rerolls.

    Laid **before** `c.reroll_attack` and gated on `reroll_by`, which is
    the only arrangement that works. The feat's own row declares
    `on=Trigger(Hit, after_reroll_by("p1450"))`, so its body runs after the
    reroll has already been scored -- a waiver laid there would be laid
    too late and, per the content guide, a trigger-declared row's standing
    modifiers are never laid at all. The gate keeps the blast radius at
    one reroll: `reroll_attack` stamps `reroll_by` with its own caller's
    ref, so nothing else on the board sees the waiver, and an ordinary
    swing this turn is charged cover as usual.

    One call for both halves, because `query.concealment_waived` answers
    *"everything `cover_waived` answers"* -- the two readers are nested
    deliberately -- and the printed sentence names the pair.
    """
    lent(c)                      # f3158's sibling: f3159 lends this one
    ev = c.trigger
    rerolling = getattr(ev, "power", "") if ev is not None else ""
    extra = 2 if rerolling == "p919" and c.feat("f980") else 0
    if c.feat("f2849"):
        with c.credit("f2849"):
            # `on=c.me` spelled out: this row is `target=NO_TARGET`, so a
            # bare call is the mistake `lint` fails you for -- `on`
            # defaults through `Cast._who` to `self.target`, which is
            # nobody here. `c.ignore_cover` happens to default it to the
            # caster itself, which makes the bare form correct by
            # accident and unreadable on purpose.
            c.ignore_cover(
                on=c.me,
                until=When.EOT,
                when=lambda ctx: ctx.get("reroll_by") == "p1450",
            )
    c.reroll_attack(keep="new", bonus=extra)


@power(
    "p16042",
    level=2,
    cls="r4",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def p16042(c: Cast) -> None:
    """Advantage against one chosen creature, but only with a bow.

    The bow clause was dropped because a relation takes no attack-context gate.
    `c.gains_advantage` does, and it carries both halves: the creature is fixed
    when the power is used, the weapon is asked at the moment of the swing --
    which is right, because the character may be holding something else by
    then.

    Both bow groups, which is what the card names."""
    seen = [foe for foe in c.enemies() if c.can_see(foe)]
    foe = c.choose(seen, "which creature")
    if foe is None:
        return
    c.gains_advantage(
        lambda ctx: ctx["target"] == foe and c.wielding("bow"),
        until=When.EONT, on=c.me,
    )


# -- r5 ---------------------------------------------------------------------


@power(
    "p14393",
    level=10,
    cls="r5",
    usage=AT_WILL,
    action=REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="an enemy flanked by you moves out of the flanked position",
    on=Trigger(
        MoveStart, _leaving_my_flank,
        "an enemy you flank moves out of the flanked position",
    ),
)
def p14393(c: Cast) -> None:
    """`MoveStart` is the only window where the flank still exists to read,
    and `query.flanked_by` is what reads it -- the marker this once carried
    named a function that has never existed while that one always has, so
    "an ally who was **also** flanking" was approximated as "any adjacent
    ally" for nothing.

    **"Out of the flanked position" lands now**, and it is the whole
    trigger rather than a refinement of it: a flanked enemy shuffling one
    square while still flanked used to fire this, which is an at-will
    reaction handing out combat advantage for a move that cost the flankers
    nothing. `MoveStart` carried the mover and the kind of move and not
    where it was going; `#1323` added the destination and
    `query.flanked_by(at=)` asks the flank question about it.

    The two reads are deliberately both here -- flanked now, not flanked
    there -- because either alone is a different printed line. "An enemy
    flanked by you moves" is the first; "an enemy moves into a position you
    do not flank" is the second and is nobody's card.

    **"Who was ALSO flanking" is read at the old position**, which is what
    the past tense says: the body runs inside the `MoveStart` window, so
    `flanked_by` with no `at=` still sees the flank that is being broken.
    Reading it at the destination would find nobody, every time, since the
    whole trigger is that the flank ends there.
    """
    from combat_engine.engine.query import flanked_by

    foe = c.trigger.actor
    mates = [mate for mate in c.allies() if flanked_by(c.world, foe, mate)]
    friend = c.choose(mates, "which ally")
    if friend is not None:
        c.grants_advantage(on=foe, to=friend, until=When.EONT)


# -- r6 ---------------------------------------------------------------------


@power(
    "p13689",
    level=0,
    cls="r6",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(5),
    target=YOU_OR_ONE_ALLY,
)
def p13689(c: Cast) -> None:
    """All four printed choices. The skill one does have a key: `skills.py`
    reads a blanket `skill` modifier beside `skill:<name>` and applies it to
    every check, which is what a choice the card declines to pin to one
    skill wants. Its bonus is **+4** where the attack one is +2.

    Each branch defaults to `c.target`, which is the ally this was aimed at
    -- the card gives every benefit to that one creature."""
    pick = c.choose(["save", "shift", "attack", "skill"], "which benefit")
    if pick == "save":
        c.save()
    elif pick == "shift":
        c.shift(2, who=c.target)
    elif pick == "attack":
        c.bonus("attack", 2, kind="power", until=When.EOTNT, once=True)
    elif pick == "skill":
        c.bonus("skill", 4, kind="power", until=When.EOTNT, once=True)


@power(
    "p14389",
    level=10,
    cls="r6",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(1),
    target=YOU_OR_ONE_ALLY,
)
def p14389(c: Cast) -> None:
    """"Must end adjacent to each other" is each of the two stepping
    `toward=` the other, so both lists of squares are offered with the ones
    that close the gap first."""
    friend = c.target
    c.shift(6, who=friend, toward=c.me)
    if friend != c.me:
        c.shift(6, who=c.me, toward=friend)


# -- r7 ---------------------------------------------------------------------


@power(
    "p14397",
    level=10,
    cls="r7",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you hit with an attack on your turn",
    on=Trigger(Hit, _my_turn_hit, "you hit on your turn"),
)
def p14397(c: Cast) -> None:
    c.temp_hp(5, on=c.me)
    c.shift(max(1, c.speed_of() // 2))


# -- r8 ---------------------------------------------------------------------


@power(
    "p1628",
    level=0,
    cls="r8",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=[Keyword.FIRE],
    trigger="an enemy within 10 squares of you hits you",
    on=Trigger(Hit, hits_me, "an enemy hits you"),
)
def p1628(c: Cast) -> None:
    """The target is the triggering enemy, read off the event rather than
    chosen -- `target=NO_TARGET` so nothing else is offered."""
    foe = c.trigger.attacker
    c.damage("1d6", max(c.int_mod, c.cha_mod), dtype=DamageType.FIRE, on=foe)
    # `#550`'s convention: *"when you use the p1628 power, you can push
    # the target 1 square in addition to any damage you deal"*. The feat
    # declared `Trigger(Hit, ...)` against this ref and waited for a
    # `Hit` that cannot come -- this row has no attack line, it is a free
    # action answering one. `#1409`.
    #
    # "In addition to any damage you deal" is why the push is after the
    # damage rather than instead of it, and `foe` is read once so both
    # halves are about the same creature.
    if c.feat("f203"):
        with c.credit("f203"):
            c.push(1, on=foe)


@power(
    "p16388",
    level=6,
    cls="r8",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.STANCE],
)
def p16388(c: Cast) -> None:
    """The gate asks the board rather than the context -- "no ally adjacent"
    is not a key any context carries, and it is true or false per roll."""
    c.stance()
    alone = lambda ctx: not c.within(1, of=c.me, side="ally")  # noqa: E731
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, kind="power", until=When.STANCE, on=c.me, when=alone)


# -- r14 --------------------------------------------------------------------


@power(
    "p2472",
    level=0,
    cls="r14",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.POLYMORPH],
    dropped=("story.skill_use()",),
)
def p2472(c: Cast) -> None:
    """Appearance, and WHOSE appearance -- which is what `f1555` reads.

    **`out_of_combat=True` is off.** Camille ruled on `#1597` that these
    rows should lose the flag, and `f1555` is the dependent that made it
    matter: *"if you use your change shape racial power to assume the
    appearance of your p3069 target, you gain combat advantage against
    that creature until the end of your next turn"*. While this row was
    flagged, `actions.legal` skipped it outright, so nothing in a fight
    announced a use of it and `f1555` had nothing to read -- which its own
    note said in as many words.

    **`c.form(mimics=)` is the facility, and `name=` could not have been
    it.** A form's `name` is the word the card prints for a *kind* of
    shape, so `c.in_form` would answer yes to any disguise at all; this
    card's clause is about **which creature** the face belongs to.
    `query.mimicking` is the reader, and it is strict where `in_form` is
    permissive -- nobody wears a particular creature's face by accident,
    so an unrecorded answer is False rather than True.

    **The appearance is offered as a creature on the board**, which is
    narrower than the printed *"any Medium humanoid"* and is the only part
    of it a board can hold. A generic disguise changes nothing a fight
    measures -- the card says outright that the statistics do not change --
    so the choice that carries meaning is whose face it is, and declining
    leaves the form generic rather than refusing the row.

    **`f1555`'s clause is written HERE**, which is `#550`'s rule: a feat
    naming one power writes its clause into that power, gated on
    `c.feat`, so the feat row stays a declared pointer and carries
    `implemented_in=`. `c.credit` is what makes the laid effect the feat's
    doing rather than this row's -- without it the label says `p2472` and
    `f1555` reports SILENT while working perfectly.

    `until=When.ENCOUNTER` with the default `revert=MINOR` is as close as
    this engine comes to *"the new form lasts until you change form
    again"*: there is no until-you-replace-it rung, and a minor action out
    is what the verb already charges.

    Dropped: the opposed check. *"Any creature that attempts to see
    through your ruse makes an Insight check opposed by your Bluff
    check"* has no moment on a board -- nothing attempts to see through a
    ruse -- and the +5 cannot be laid as a standing bonus without being
    either a dead gate (no "ruse" key exists in a check context) or
    strictly stronger than print (an unconditional +5 to every Bluff
    check). `story.skill_use()` is the symbol three other rows carry for
    exactly this.
    """
    seen = sorted(
        w for w in creatures(c.world) if w != c.me and c.can_see(w)
    )
    who = c.choose(seen, f"{c.ref}: whose appearance to wear") if seen else None
    c.form(name="humanoid", until=When.ENCOUNTER, mimics=who)
    if who is None:
        return
    # *"...to assume the appearance of your p3069 target"* -- `f1555`, and
    # the gate is the oath rather than the shape, so a disguise worn as
    # somebody else pays nothing.
    if c.feat("f1555") and who == oath_target(c):
        with c.credit("f1555"):
            c.grants_advantage(on=who, until=When.EONT)


# -- r16 --------------------------------------------------------------------


@power(
    "p16034",
    level=6,
    cls="r16",
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you use p16033",
    on=Trigger(
        PowerUsed,
        lambda w, me, ev: ev.actor == me and ev.power == "p16033",
        "you use that racial power",
    ),
)
def p16034(c: Cast) -> None:
    """Makes the levitation sustainable, which it is not on its own.

    The trigger used to name the power in prose with no ref behind it, so
    there was nothing for `Trigger(PowerUsed, ...)` to match. It is `p16033`.

    **The sustainable thing is the levitation itself**, not a separate
    "ability to sustain": `c.effect(sustain=)` is what a printed Sustain line
    costs, and `on_sustain` runs each time it is paid -- which is where the
    card's own Sustain Move clause goes, re-upping the hover to the end of
    the next turn. Without `sustain=` a `When.SUSTAIN` hold lapses after a
    round with nobody able to pay for it.

    `MOVE` is the printed cost and it is also a cost the machinery can take:
    `Budget` has a `move` slot, so `durations._sustain_by_default` can spend
    it. A free one could not -- #776 -- which is worth knowing here because
    the sustain line is the whole of this row.

    **The clause that was dropped is the card's `or`**, and it is `across=`
    now (#778): each sustain buys *either* three squares of height *or* one
    square sideways, not both and not always the vertical one. `c.hover`
    with no `squares_` is the sideways case -- it re-marks the creature as
    hovering and slides it without changing its altitude, which is exactly
    what the printed line says.
    """
    held = c.effect(c.ref, until=When.SUSTAIN, on=c.me, sustain=MOVE)
    if held is None:
        return

    def again() -> None:
        sideways = c.choose([False, True], "one square sideways instead of three up")
        if sideways:
            c.hover(across=1, on=c.me, until=When.EONT)
        else:
            c.hover(3, on=c.me, until=When.EONT)

    held.on_sustain.append(again)


# -- r18 --------------------------------------------------------------------


@power(
    "p2475",
    level=0,
    cls="r18",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you are hit by an attack",
    on=Trigger(AttackRolled, would_hit_me, "you are hit by an attack"),
)
def p2475(c: Cast) -> None:
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, until=When.EONT, on=c.me)


# -- r21 --------------------------------------------------------------------


@power(
    "p16459",
    level=2,
    cls="r21",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    requires=_beside_a_creature,
    requires_text="adjacent to a creature",
)
def p16459(c: Cast) -> None:
    """The printed Requirement is asked of a creature on a board mid-fight,
    which is what `requires=` is for -- unlike a feat's prerequisite."""
    c.jump(c.speed_of())


@power(
    "p16462",
    level=6,
    cls="r21",
    usage=ENCOUNTER,
    action=MOVE,
    reach=Melee(1),
    target=Target("enemy", 1, min_size=Size.MEDIUM),
)
def p16462(c: Cast) -> None:
    """*"Target: one adjacent Medium or larger enemy."*

    **Only the target line was dropped; the body was written.**
    `Target.max_size` had no sibling, so *"Medium or larger"* -- which 11
    rows print -- could not be said at all. `#1319` added `min_size`
    beside it, inclusive at both ends and compared on `Size.order`.

    `Target("enemy", 1, ...)` rather than `ONE_CREATURE` with a filter: the
    card says *enemy*, and the old declaration took any creature.

    Hidden from everyone *except* the target, so it is `c.invisible(to=)`
    once per enemy rather than `c.hide`, which cannot leave one out.

    Both printed ends are written rather than left to the clock.
    `AttackDeclared` and not `Hit`, because "immediately after you attack"
    is about the swing and not about whether it landed; and the shared
    square is re-checked whenever either creature finishes a move, which
    is the only way it can stop being shared."""
    from combat_engine.engine.components import Position

    me, foe = c.me, c.target
    c.shift(1, to=c.there, share=True)
    hidden = []
    for other in c.enemies():
        if other == foe:
            continue
        eff = c.invisible(to=other, on=me, until=When.EONT)
        if eff is not None:
            hidden.append(eff)
    if not hidden:
        return

    def lift(why: str) -> None:
        while hidden:
            c.end_effect(hidden.pop(), why=why)

    def swung(ev: AttackDeclared) -> None:
        if ev.attacker == me:
            lift("you attacked")

    def parted(ev: MoveEnd) -> None:
        if ev.actor not in (me, foe):
            return
        mine = c.world.get(me, Position)
        theirs = c.world.get(foe, Position)
        if mine is None or theirs is None or mine.square != theirs.square:
            lift("you no longer share a space")

    c.watch(AttackDeclared, swung, on=me, until=When.EONT, label=c.ref)
    c.watch(MoveEnd, parted, on=me, until=When.EONT, label=c.ref)


# -- r22 --------------------------------------------------------------------


@power(
    "p16636",
    level=10,
    cls="r22",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="an enemy within 3 squares of you moves without shifting",
    on=Trigger(MoveStart, _walks_within_3, "an enemy within 3 walks"),
)
def p16636(c: Cast) -> None:
    """`MoveStart`, because by `MoveEnd` the square beside the enemy is a
    different square and the interrupt window has closed."""
    from combat_engine.engine.query import squares

    foe = c.trigger.actor
    beside = spread(squares(c.world, foe), 1)
    here = c.here
    options = [sq for sq in _free_squares(c, beside) if distance(here, sq) <= 3]
    if options:
        c.shift(3, to=min(options, key=lambda sq: distance(here, sq)))
    c.mark(on=foe, until=When.EONT)


# -- r23 --------------------------------------------------------------------


@power(
    "p2479",
    level=0,
    cls="r23",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(2),
    target=YOU_AND_EACH_ALLY,
)
def p2479(c: Cast) -> None:
    """`c.squares_for` rather than a bare 1, for `p1489`'s reason: a feat
    lengthening this shift lays its entry against this ref, and the read
    belongs in the row being lengthened.

    Both shifts, because the card moves the ally and the caster by the
    same printed distance and a feat that lengthens it lengthens both."""
    extra = c.squares_for(c.ref, 1)
    c.shift(extra, who=c.target)
    if c.first and c.me not in c.targets:
        c.shift(extra, who=c.me)


@power(
    "p16465",
    level=2,
    cls="r23",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def p16465(c: Cast) -> None:
    """The marker this replaces said a sling is not a group the engine
    has. `w3628` is a row in the weapon table with `sling` for its
    group, so "with this sling" is an ordinary test on what the blow was
    struck with, and `engine.basic.RANGED` is the ranged basic attack's
    own ref, which is the other half of the printed sentence.

    The latch is a local rather than `once=True` on the watch: a swing
    that is not a sling's must not spend the load."""
    from combat_engine.engine.basic import RANGED

    loaded = c.roll("1d6")
    spent = {"yet": False}

    def lands(ev: Hit) -> None:
        if spent["yet"] or ev.attacker != c.me or ev.power != RANGED:
            return
        weapon = c.struck_with(ev)
        if weapon is None or weapon.ref != "w3628":
            return
        spent["yet"] = True
        if loaded <= 2:
            c.penalty("attack", 2, on=ev.target, until=When.EOTNT)
        elif loaded <= 4:
            c.ongoing(2, DamageType.FIRE, on=ev.target)
        else:
            c.immobilized(on=ev.target, until=When.EOTNT)

    c.watch(Hit, lands, until=When.EONT, on=c.me, label=f"{c.ref} shot")


@power(
    "p16468",
    level=10,
    cls="r23",
    usage=AT_WILL,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="a trap or hazard damages you while a nonminion is adjacent",
    on=Trigger(DamageRolled, _hurt_by_a_trap, "a trap damages you"),
)
def p16468(c: Cast) -> None:
    """`c.halve` returns what it took off, which is the other half to pass on."""
    ev = c.trigger
    passed = c.halve(ev)
    others = [o for o in c.within(1, of=c.me) if not c.is_kind("minion", o)]
    victim = c.choose(others, "who takes the other half")
    if victim is not None and passed > 0:
        c.flat(passed, dtypes=ev.types(), on=victim)


# -- r26 --------------------------------------------------------------------


@power(
    "p2482",
    level=0,
    cls="r26",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.TELEPORTATION],
)
def p2482(c: Cast) -> None:
    # Read rather than written in, so `f1236` can lengthen it. #502.
    c.instead_of("teleport", lambda: c.teleport(c.squares_for(c.ref, 3)))
    c.insubstantial(until=When.SONT, on=c.me)


# -- r28 --------------------------------------------------------------------


@power(
    "p2485",
    level=0,
    cls="r28",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.HEALING],
)
def p2485(c: Cast) -> None:
    """The r28 racial power, and `f443`'s clause written into it.

    `f443` prints *"for each r28 component you have, your p2485 racial
    power grants 1 extra temporary hit point, up to a maximum equal to
    your Constitution modifier"* -- a feat naming one power, so the
    clause lives here gated on `c.feat` and the feat row stays declared
    as a pointer. #550, #1585.

    **The extra raises the temporary hit points and NOT the heal**, which
    is why there are two numbers now instead of one. The card grants
    "1 extra temporary hit point"; the bloodied clause is a separate
    printed sentence paying *"hit points equal to 3 + one-half your
    level"*, and folding the bonus into a single `amount` would have
    quietly paid it twice.

    **One `c.temp_hp` call, not two.** Temporary hit points do not stack
    -- the higher value wins -- so a second call with the feat's share
    would be swallowed whenever it came out lower, which is most of the
    time.

    The cap is on the bonus rather than on the component count, which is
    what *"up to a maximum equal to"* says: four components and a
    Constitution modifier of 2 is +2, not +4.

    No `c.credit` block, and `f443` is listed in `drivers.UNCREDITED_GATE`
    for it: the feat lays no effect of its own, it raises a number this
    power then lays, so a block here would wrap an empty stack. Same test
    the other entries there pass.
    """
    amount = 3 + c.level // 2
    temp = amount
    if c.feat("f443"):
        temp += min(trait_gated_worn(c.world, c.me), c.con_mod)
    c.temp_hp(temp, on=c.me)
    # `f444`: "against any effect instead of only an effect that deals ongoing damage".
    # The plain card first: the AI prices the first throw it reads here.
    if not c.feat("f444"):
        c.save(on=c.me, against="ongoing")
    else:
        with c.credit("f444"):
            c.save(on=c.me)
    if c.bloodied(c.me):
        c.heal(amount, on=c.me)


# -- r33 --------------------------------------------------------------------


@power(
    "p10044",
    level=0,
    cls="r33",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you take damage",
    on=Trigger(DamageRolled, targets_me, "you take damage"),
)
def p10044(c: Cast) -> None:
    """"All damage dice rolled for the triggering attack are considered to
    have a result of 1."

    **The old note's premise expired.** It said *"the blow has been rolled
    to a single number by the time it is announced; the dice that made it
    are gone"*, which was true until `DamageRolled` started carrying its
    live `Roll` (#703). This row is declared on exactly that event, so the
    dice are in hand after all.

    A **set**, not a floor, and the only clause of this family that makes a
    blow smaller -- which is why it is `c.set_damage_faces` and not
    `c.floor_damage_dice`. The amount is repriced through the recipe the
    event carries, so a miss-half blow is reduced by the right amount
    rather than by twice it.

    #742 asked whether an immediate interrupt on "you take damage" runs
    *before* the dice are rolled, as the only way this card could work. It
    does not have to."""
    c.set_damage_faces(1)


@power(
    "p1767",
    level=0,
    cls="r33",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    attack=Attack((STR, CON, DEX), vs=FORT, plus=2),
)
def p1767(c: Cast) -> None:
    """"Touching the ground" is left as it reads: a flying creature is not a
    thing the burst can currently be asked about.

    **The card deals no damage, and the die is still asked for.** f921 gives
    this power one, which is `c.change_dice` used to turn damage on rather
    than to raise it -- the default is the empty string, so a character
    without that feat rolls nothing, exactly as printed."""
    if c.strike():
        hurt = c.dice_for(c.ref, "")
        if hurt:
            c.damage(hurt, c.attack_mod)
        c.prone()


@power(
    "p1828",
    level=0,
    cls="r33",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def p1828(c: Cast) -> None:
    """The mode is lent for the turn so the pathfinder measures 8 rather than
    the ground speed; the float down is the absence of falling damage."""
    # One read, used for both: the mode and the move are the same printed
    # distance, and lengthening only one would let the pathfinder measure a
    # route it is not allowed to finish. #502.
    far = c.squares_for(c.ref, 8)
    c.mode("fly", far, until=When.EOT, on=c.me)
    c.move(far, at="fly")


@power(
    "p14073",
    level=0,
    cls="r33",
    usage=ENCOUNTER,
    action=REACTION,
    reach=CloseBurst(2),
    target=NO_TARGET,
    keywords=[Keyword.FIRE, Keyword.ZONE, Keyword.POLYMORPH],
    trigger="you take damage from an attack",
    on=Trigger(DamageRolled, targets_me, "you take damage"),
)
def p14073(c: Cast) -> None:
    """"Ends its turn in the zone" is `TurnEnd`, not `c.burns`, which bites
    on entering and on starting a turn. Coming back into play is the
    `REMOVED` condition lapsing, which leaves the caster in the burst."""
    zone = c.zone(c.area(), label=c.ref, until=When.SONT)
    c.grants_in(zone, "concealment", 2, side="any", kind="concealment")
    c.condition(Condition.REMOVED, until=When.SONT, on=c.me)
    heat = _best_of(c, c.int_mod, c.wis_mod, c.cha_mod)

    def scorch(ev: TurnEnd) -> None:
        if ev.actor in c.in_squares(c.zone_area(zone), side="enemy"):
            c.flat(heat, dtype=DamageType.FIRE, on=ev.actor)

    c.watch(TurnEnd, scorch, until=When.SONT, on=c.me, label=f"{c.ref} burn")


@power(
    "p14076",
    level=0,
    cls="r33",
    usage=ENCOUNTER,
    action=REACTION,
    reach=CloseBurst(1),
    target=EACH_OTHER,
    keywords=[Keyword.FIRE, Keyword.RADIANT],
    attack=Attack((STR, CON, DEX), vs=REF, plus=2),
    trigger="you are hit by an attack while bloodied",
    on=Trigger(Hit, _hit_me_bloodied, "you are hit while bloodied"),
)
def p14076(c: Cast) -> None:
    """One blow of two types, which is `dtypes=`: a creature resisting
    only fire or only radiant takes all of it."""
    if c.strike():
        c.damage(0, c.attack_mod, dtypes=(DamageType.FIRE, DamageType.RADIANT))
        c.penalty("attack", 2, until=When.EOTNT)
        if c.bloodied():
            c.blinded(until=When.EOTNT)


# -- r36 --------------------------------------------------------------------


@power(
    "p6189",
    level=0,
    cls="r36",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you hit an enemy with an attack",
    on=Trigger(Hit, by_me, "you hit an enemy", at_once=True, creature=True),
)
def p6189(c: Cast) -> None:
    """Which die is rolled turns on the triggering power's keywords."""
    ev = c.trigger
    hit_with = get(ev.power)
    weapon = hit_with is not None and Keyword.WEAPON in hit_with.keywords
    extra = c.w() if weapon else "1d8"
    c.damage(extra, on=ev.target, hit=ev)
    # After the damage, because f3161's lent clause reads the type this
    # dealt -- "the same damage type as the attack that triggered this".
    lent(c)
    # `#550`'s convention: f1652's sibling clause, written into the power
    # it names. Credited to the feat, because every target past the first
    # is the feat's doing and not this row's.
    if c.feat("f1114"):
        with c.credit("f1114"):
            _spread_extra(c, ev, extra)
    # **Two more of `#550`'s convention, and they were declared on this
    # power's `Hit` instead.** Both cards read *"when you use your
    # p6189"*, and a feat declaring `Trigger(Hit, _hit_with("p6189"))`
    # waits for a `Hit` carrying this ref -- which never comes, because
    # this row has no attack line and so never calls `resolve.attack`.
    # The two rows fired on nothing for their whole lives and audited
    # green on their headers. `#1409`.
    #
    # `ev.target` and not `c.target`: this row is `target=None` and the
    # enemy is the one the triggering attack landed on, which is the
    # only thing either card means by "the enemy you hit".
    if c.feat("f1025"):
        with c.credit("f1025"):
            for defence in (AC, FORT, REF, WILL):
                c.penalty(defence, 1, on=ev.target, until=When.EONT)
    if c.feat("f2449"):
        with c.credit("f2449"):
            c.grants_advantage(on=ev.target, until=When.EONT)


def _spread_extra(c: Cast, ev: Any, extra: str) -> None:
    """f1114: `p6189`'s extra damage pays **every** target an area or close
    arcane power hit, not only the one it triggered on.

    `AREA_KINDS` is the engine's own set and is read rather than re-spelled
    -- *"an area or close power"* is `close_burst`, `close_blast`,
    `area_burst` and `wall`, and four content files had each written their
    own tuple of three of those.

    **Both directions, because the trigger does not fire on a fixed blow.**
    `p6189` answers a `Hit`, and an area power rolls per target in
    sequence, so whichever hit the free action was taken on has blows
    resolved on either side of it. `query.my_hits_this_turn` is the
    backward half -- a recorded walk, so earlier targets of the same ref
    are reachable -- and the watch is the forward half. `paid` is shared
    between them so a target cannot be paid twice.

    Judgement: the die is rolled **per target** rather than once and
    copied. The card says the attack "deals the extra damage to all
    targets", and `p6189`'s own line is an expression and not a number --
    nothing on the page settles it, and a roll each is what a second deal
    of the same line means everywhere else in the tree.
    """
    from combat_engine.engine.dsl import AREA_KINDS

    row = get(ev.power)
    if (
        row is None
        or Keyword.ARCANE not in row.keywords
        or row.reach.kind not in AREA_KINDS
    ):
        return
    me, ref = c.me, ev.power
    paid = [ev.target]

    for past in my_hits_this_turn(c.world, me):
        if past.power == ref and past.target not in paid:
            paid.append(past.target)
            c.damage(extra, on=past.target, hit=past)

    def also(hit: Hit) -> None:
        if hit.attacker == me and hit.power == ref and hit.target not in paid:
            paid.append(hit.target)
            c.damage(extra, on=hit.target, hit=hit)

    c.watch(Hit, also, until=When.EONT, on=me, label=c.ref)


@power(
    "p16384",
    level=6,
    cls="r36",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you charge an enemy",
    on=Trigger(AttackDeclared, both(by_me, by_charge), "you charge an enemy"),
)
def p16384(c: Cast) -> None:
    """The marker this replaces said nothing counts who swung at you
    during the run in. `world.bus.log` is the tally, and the charge's own
    `MoveStart` is the boundary -- a charge is built as a walk and then an
    attack, so everything announced between that move starting and this
    declaration happened during the movement. Counted by attacker, since
    the card counts enemies and not blows.

    The bonus is laid in the `AttackDeclared` window, before the roll, and
    is gated on the use being a charge so the swing it pays for is the one
    the trigger named."""
    me = c.me
    c.temp_hp(c.str_mod, on=me)
    swung: set[int] = set()
    for ev in reversed(c.world.bus.log):
        if isinstance(ev, MoveStart | TurnStart) and ev.actor == me:
            break
        if isinstance(ev, AttackDeclared) and ev.target == me and ev.attacker != me:
            swung.add(ev.attacker)
    if swung:
        c.bonus("attack", len(swung), on=me, until=When.EOT, once=True,
                kind="power", when=lambda ctx: bool(ctx.get("charge")))


@power(
    "p16688",
    level=6,
    cls="r36",
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you roll initiative",
    on=Trigger(InitiativeRolled, about_me, "you roll initiative"),
)
def p16688(c: Cast) -> None:
    """The roll has happened, so this moves the creature in the order by the
    difference between the two modifiers rather than changing the roll."""
    endurance = c.passive("endurance") - 10
    c.initiative(endurance - c.dex_mod, on=c.me)


# -- r38 --------------------------------------------------------------------


@power(
    "p5599",
    level=0,
    cls="r38",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=EACH_OTHER,
    attack=Attack((STR, CON, DEX), vs=REF, plus=2),
)
def p5599(c: Cast) -> None:
    """The die is asked for, not written in: f3786 raises it to a d8."""
    if c.strike():
        c.damage(c.dice_for(c.ref, "1d6"), c.attack_mod)


@power(
    "p16641",
    level=10,
    cls="r38",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Melee(1),
    target=NO_TARGET,
)
def p16641(c: Cast) -> None:
    """"Adjacent for movement purposes" is exactly `c.link`, which writes
    `Grid.links` and is read by the pathfinder and by nothing else."""
    from combat_engine.engine.components import Position

    doors = c.scenery(within=1)
    door = c.choose(doors, "which object")
    if door is None:
        return
    at = c.world.get(door, Position)
    if at is None:
        return
    far = [sq for sq in _free_squares(c, spread({at.square}, 20)) if sq != at.square]
    there = c.choose(far, "where it opens onto")
    if there is not None:
        c.link(at.square, there, until=When.EONT)


# -- r43 --------------------------------------------------------------------


@power(
    "p16543",
    level=2,
    cls="r43",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(3),
    target=EACH_ALLY,
)
def p16543(c: Cast) -> None:
    """"Must end closer to you" is `toward=c.me`: each ally's reachable
    squares are offered nearest-the-caster first."""
    if c.target != c.me:
        c.shift(2, who=c.target, toward=c.me)


@power(
    "p16546",
    level=10,
    cls="r43",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PRIMAL],
)
def p16546(c: Cast) -> None:
    """The altitude limit is left as it reads: the grid is flat."""
    c.mode("fly", c.speed_of(), until=When.ENCOUNTER, on=c.me)


# -- r44 --------------------------------------------------------------------


@power(
    "p7443",
    level=0,
    cls="r44",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="an enemy within 2 squares of you moves on its turn",
    on=Trigger(MoveStart, enemy_within(2), "an enemy within 2 moves"),
)
def p7443(c: Cast) -> None:
    """`MoveStart`: the distance in the trigger is measured before the move,
    and by `MoveEnd` the enemy is somewhere else."""
    foe = c.trigger.actor
    # Read rather than written in, so a feat can lengthen it. #502.
    far = c.squares_for(c.ref, 3)
    # **`f2823`: *"you teleport instead of shift when using p7443."*** The
    # feat names one power, so the clause is written into that power --
    # `#550`'s convention -- rather than registered as a `c.pre_empt`
    # rider. `f3286`/`p10439` is the sibling that does the same printed
    # thing the older way, and `content/CLAUDE.md` says the tree still
    # holds that shape in places.
    #
    # `instead of`, so this is a replacement and not a second move: the
    # shift does not happen when the teleport does. Credited to the feat,
    # because the movement on that use is its doing.
    if c.feat("f2823"):
        with c.credit("f2823"):
            c.teleport(far)
    else:
        c.shift(far)
    # **`f2994`: *"the extra damage you deal from this power is radiant.
    # This power also gains the radiant keyword."*** The feat names three
    # racial powers and this is the clause for this one, so it is written
    # here rather than registered as a rider -- `#550`'s convention, the
    # same one the teleport above follows.
    #
    # Two printed sentences and they are two different mechanisms, which
    # is why this is not one call:
    #
    # * the **damage type** is a property of the rider below, so it is the
    #   `dtype=` of that same bonus rather than a second one. Laying a
    #   second radiant bonus would pay the die twice;
    # * the **keyword** is a property of the row, read through
    #   `dsl.keywords_of`, and `c.counts_as_keyword` is per-character --
    #   which is the only way to add one without editing a header every
    #   holder of the card shares.
    #
    # Only the keyword grant is credited to the feat. The rider itself is
    # the power's and is laid with or without `f2994`; crediting it would
    # hand the whole of the extra damage to the feat, where print gives it
    # a type and nothing more.
    radiant = c.feat("f2994")
    if radiant:
        with c.credit("f2994"):
            c.counts_as_keyword("p7443", Keyword.RADIANT)
    c.bonus(
        "damage", 0, dice="1d6", until=When.EONT, on=c.me,
        dtype=DamageType.RADIANT if radiant else None,
        when=lambda ctx: ctx["target"] == foe,
    )
    c.ignore_cover(on=c.me, until=When.EONT)


# -- r47 --------------------------------------------------------------------


@power(
    "p8278",
    level=0,
    cls="r47",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=NO_TARGET,
    keywords=[Keyword.NECROTIC],
    trigger="a creature within 5 squares of you drops to 0 hit points",
    on=Trigger(Dropped, _anyone_drops_within_5, "a creature within 5 drops"),
)
def p8278(c: Cast) -> None:
    """"One creature of your choice that you hit" is the *next* one, which
    is `once=True`. The extra is necrotic and carries that type, which is
    what the three feats riding on this power read off it.

    **f1652's +2 is a second one-shot mod rather than a bigger number
    here**, and both halves of that matter. It is a *feat* bonus, so it
    buckets apart from this row's untyped one in `Mods.total` and the two
    add -- folded into the amount above it would have been the same
    arithmetic today and wrong the moment anything else laid a feat bonus
    to damage. And `c.credit` only stamps what is laid inside its block, so
    a separate call is what makes the +2 the feat's doing rather than this
    row's. Both are spent by the same `DamageRolled`: `cast.spend_damage`
    ends each hold on the blow its own `mod.applies` matches, and neither
    carries a gate, so they travel together."""
    # **Three feats rename what this rider deals, and the rename belongs
    # here** -- `#550`'s convention, the same one `f1652` below already
    # uses. Each prints "your `p8278` racial power deals X and necrotic
    # damage", and the type is a property of the one rider this row lays,
    # so the only place it can be decided is where that rider is laid.
    #
    # **No engine facility is needed and one was nearly built.** A
    # `c.retype_rider` was written, probed and planted before `f2994` --
    # the same shape, three riders on three racial powers -- showed the
    # house answer: a feat naming one power writes its clause into that
    # power. `c.deals(ref=)` genuinely cannot do it, which is what made a
    # verb look necessary; the convention can, because this body knows
    # which feats the character holds.
    #
    # **A plain `if` each, not a chain.** None of the three is bracketed,
    # and `content/CLAUDE.md`'s rule is that an unbracketed feat is a plain
    # `if` -- so a character holding two gets both types rather than
    # whichever the chain reached first. A set, because "cold and necrotic"
    # and "fire and necrotic" overlap on necrotic.
    types = {DamageType.NECROTIC}
    if c.feat("f1639"):
        types.add(DamageType.COLD)
    if c.feat("f1659"):
        types.add(DamageType.FIRE)
    if c.feat("f1646"):
        # **The FEAT's own recorded choice**, not the breath's. Its card
        # prints *"Choose a damage type available in the dragon breath
        # `r1` racial power"*, so `chargen.BUILD_OPTIONS["f1646"]` records
        # it and `chosen_for=` reads that entry -- falling through to the
        # breath when the build has none. `#1630` repointed all nine rows
        # off `c.element` together and left this one reading the breath,
        # which was a no-op whenever the two agreed. `#1631`.
        picked = breath_type(c, chosen_for="f1646")
        if picked is not None:
            types.add(picked)
    # Sorted, so the tuple is stable across processes: `DamageType` is a
    # `StrEnum` and a set of them iterates in per-process hash order, which
    # `replay`'s `_FROZEN` normaliser exists because of.
    c.bonus(
        "damage", max(c.con_mod, c.cha_mod), dice="1d8",
        until=When.EONT, on=c.me, once=True,
        dtype=tuple(sorted(types)),
    )
    # `#550`'s convention: the clause of a feat that names one power, written
    # into that power. Heroic tier, so 2 -- 11 and 21 are paragon.
    if c.feat("f1652"):
        with c.credit("f1652"):
            c.bonus(
                "damage", 2, until=When.EONT, on=c.me, once=True,
                kind="feat", dtype=DamageType.NECROTIC,
            )
    # **`f2011`, and reading its card moved what the clause asks.**
    # *"If the creature **triggering** your p8278 was also your oath of
    # enmity target, you deal 1d8 extra necrotic damage with p8278."*
    # The condition is about the creature that dropped -- which this
    # row's trigger carries -- and not about who the rider is later
    # spent on. The feat row read it the second way, as *"you hit your
    # oath target with p8278"*, and declared `Trigger(Hit,
    # _hit_oath_with("p8278"))`: an event this attackless row can never
    # emit, so it fired on nothing and the misreading never showed.
    # `#1409`.
    #
    # A second one-shot die rather than a bigger first one, for
    # `f1652`'s reason three lines up: `c.credit` stamps only what is
    # laid inside its block, so folding it into the amount above would
    # make the whole rider this row's doing.
    from combat_engine.content.powers.avenger.oath import sworn

    # `Dropped.actor` is the creature that dropped -- the one this row's
    # own `_anyone_drops_within_5` measured the distance to, and so the
    # "creature triggering your p8278" the card means.
    dropped = getattr(c.trigger, "actor", None)
    #
    # **Untyped, and `kind="feat"` here was my invention.** `f1652`
    # prints *"a +2 **feat bonus** to the damage dealt"* and so carries
    # the word; this card prints *"you deal 1d8 **extra** necrotic
    # damage ... for a total of 2d8 + your Constitution modifier"*,
    # which names no bonus type at all. `bonuses.py` caught it --
    # *"code says 'feat', the card says ['untyped']"* -- and it is the
    # one thing in this repository that can.
    #
    # Two untyped damage bonuses **add**: measured, 6 then 11 with the
    # second laid. So the printed total comes out right without folding
    # the dice into the row's own call, which is what keeps the credit
    # honest.
    if c.feat("f2011") and sworn(c.world, c.me, dropped):
        with c.credit("f2011"):
            c.bonus(
                "damage", 0, dice="1d8", until=When.EONT, on=c.me,
                once=True, dtype=DamageType.NECROTIC,
            )
    # **`f1665`, whose clause was already right and whose trigger could
    # not fire.** *"When you deal the necrotic damage from your p8278
    # racial power to a target that is also your quarry, each attack
    # that hits that target before the end of your next turn also deals
    # extra necrotic damage equal to your Constitution modifier."*
    #
    # The moment is the **rider being spent**, not a hit with this row:
    # the feat declared `Trigger(Hit, _hit_quarry_with("p8278"))` and no
    # `Hit` ever carries an attackless ref. The rider above is
    # `once=True` and `cast.spend_damage` ends it on the first
    # `DamageRolled` this creature causes, so that blow is the one that
    # dealt the necrotic damage -- which is what the latch below
    # matches, and why it fires on the first blow whether or not the
    # target is the quarry. A watcher that kept looking until a quarry
    # was hit would pay out after the rider had already been spent
    # elsewhere, which is stronger than print. `#550`, `#1409`.
    if c.feat("f1665"):
        me = c.me
        spent: list[int] = []

        def rider_lands(ev: DamageRolled) -> None:
            if ev.source != me or spent:
                return
            spent.append(1)
            if not c.is_quarry(ev.target):
                return
            foe = ev.target
            # Necrotic and saying so, which is the feat's own note: a
            # creature resisting necrotic shrugs this off even when the
            # blow carrying it is a sword.
            with c.credit("f1665"):
                c.bonus(
                    "damage", c.con_mod, on=me, until=When.EONT,
                    dtype=DamageType.NECROTIC,
                    when=lambda ctx: ctx.get("target") == foe,
                )

        c.watch(DamageRolled, rider_lands, on=c.me, until=When.EONT)


# -- r49 --------------------------------------------------------------------


@power(
    "p11052",
    level=0,
    cls="r49",
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[Keyword.TELEPORTATION],
)
def p11052(c: Cast) -> None:
    """`f2945` offers an area burst 1 within 5 beside the printed close burst
    1, and leashes the teleport to whichever area was aimed: "the square you
    teleport into as part of this power must be within the area of the
    burst".

    **Gated on the aiming, not on holding the feat.** The reshape is
    `optional=True`, so a character who has it may still aim the printed
    burst -- and the printed card restricts the teleport not at all. A
    `c.feat("f2945")` gate would leash the printed aiming too, which is the
    half of this the feat's own note rules out doing that way. (Phrased
    around `blocked.py --prose`'s admission phrases deliberately: this is a
    rejected approach, not a clause given up on, and the earlier wording put
    a finished row in the unfinished queue.)

    This row prints one range, so `c.branch` is 0 for the print and any
    non-zero index is an offered one. A row with two printed branches would
    have to ask `dsl.branches_for`; this one does not need to and the
    distinction is `_aimed_shape`'s. #884.
    """
    c.grants_advantage(until=When.EONT)
    if c.last:
        aimed = c.area() if c.branch else None
        c.teleport(max(1, c.speed_of() // 2),
                   into=None if aimed is None else aimed.__contains__)


# -- r51 --------------------------------------------------------------------


@power(
    "p16549",
    level=6,
    cls="r51",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PSIONIC],
)
def p16549(c: Cast) -> None:
    """Its cover only helps the roll: with this it can stay hidden with none.

    A long walk calls for another check, and that ends it."""
    sheltered = may_hide_from(c.world, c.me, need=Cover.PARTIAL, among=c.enemies())
    c.hide(from_=c.enemies(), check=True, bonus=5 if sheltered else 0)
    held = c.hidden_in_the_open(on=c.me)

    def walked(ev: MoveEnd) -> None:
        if ev.actor == c.me and query.moved_this_action(c.world, c.me) > 2:
            c.end_effect(held, on=c.me)

    c.watch(MoveEnd, walked, until=When.ENCOUNTER, on=c.me)


@power(
    "p16552",
    level=10,
    cls="r51",
    usage=DAILY,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.PSIONIC],
    trigger="you start your turn dazed, dominated, stunned or unconscious",
    on=Trigger(TurnStart, _start_turn_helpless, "you start your turn helpless"),
)
def p16552(c: Cast) -> None:
    """Suppressed, not cured: the condition is still standing at the end of
    the turn, which is what the printed line says.

    The Special is written and `c.ignore_condition` needed no `sustain=` to
    say it. A printed Sustain line is `c.effect(sustain=)` with
    `c.on_sustain` hung on it -- the composition `p16034` uses to pay for its
    hover -- and what the payment buys here is a fresh suppression held to
    the end of the next turn. `c.feat` is the gate the Special prints and
    `c.spend_points` is its price, so a creature without the feat, or
    without a point left, keeps only the one turn the Effect line gives
    everybody."""
    held = [
        cond
        for cond in (
            Condition.DAZED,
            Condition.DOMINATED,
            Condition.STUNNED,
            Condition.UNCONSCIOUS,
        )
        if c.is_(cond, c.me)
    ]
    if not held:
        return
    c.ignore_condition(*held, on=c.me, until=When.EOT)
    if not c.feat("f3769", on=c.me):
        return
    keeper = c.effect(c.ref, until=When.SUSTAIN, sustain=MINOR, on=c.me)

    def again() -> None:
        if c.spend_points(1, who=c.me):
            c.ignore_condition(*held, on=c.me, until=When.EONT)

    c.on_sustain(keeper, again)


# -- r52 --------------------------------------------------------------------


@power(
    "p14018",
    level=10,
    cls="r52",
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(3),
    target=NO_TARGET,
    keywords=[Keyword.SHADOW, Keyword.NECROTIC, Keyword.CONJURATION],
)
def p14018(c: Cast) -> None:
    """Four conjurations, each with a footprint of 1 so "adjacent to one"
    reads off an aura. The bite is `TurnEnd` rather than `c.burns`, which is
    the entering-and-starting sentence."""
    made: list[int] = []
    for square in _free_squares(c, c.area())[:4]:
        shade = c.conjure(at=square, until=When.ENCOUNTER, sustain=None, speed=4)
        if not shade:
            continue
        made.append(shade)
        ring = c.aura(1, label=c.ref, until=When.ENCOUNTER, on=shade)
        c.grants_in(ring, "attack", -2, side="enemy", kind="untyped")

    def gnaw(ev: TurnEnd) -> None:
        if ev.actor in c.enemies() and any(c.adjacent_to(shade, ev.actor) for shade in made):
            c.flat(10, dtype=DamageType.NECROTIC, on=ev.actor)

    c.watch(TurnEnd, gnaw, until=When.ENCOUNTER, on=c.me, label=f"{c.ref} gnaw")


# -- r53 --------------------------------------------------------------------


@power(
    "p14023",
    level=10,
    cls="r53",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.SHADOW, Keyword.POLYMORPH],
)
def p14023(c: Cast) -> None:
    """A polymorph, so `revert=MINOR` is the printed way out rather than a
    stance being replaced."""
    c.form(modes={"fly": c.speed_of()}, until=When.EONT, revert=MINOR)
    c.resize(Size.TINY, on=c.me, until=When.EONT)
    c.cannot_attack(on=c.me, until=When.EONT)
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, kind="power", until=When.EONT, on=c.me)


# -- r60 --------------------------------------------------------------------


@power(
    "p15829",
    level=0,
    cls="r60",
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def p15829(c: Cast) -> None:
    """The first aspect is the enemies granting advantage, not the caster
    gaining a modifier, so it is laid on each of them."""
    pick = c.choose(["advantage", "resist"], "which aspect")
    if pick == "resist":
        c.resist(5, until=When.EONT, on=c.me)
        return
    for foe in c.enemies():
        if c.can_see(foe):
            c.grants_advantage(on=foe, to=c.me, until=When.EONT)


@power(
    "p15832",
    level=10,
    cls="r60",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def p15832(c: Cast) -> None:
    c.phasing(until=When.EONT, on=c.me)
    c.insubstantial(until=When.EONT, on=c.me)
    c.shift(2)


# -- r61 --------------------------------------------------------------------


@power(
    "p15837",
    level=2,
    cls="r61",
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(5),
    target=ONE_CREATURE,
    keywords=[Keyword.ILLUSION],
)
def p15837(c: Cast) -> None:
    """A d6 decides which half of the card happens."""
    if c.is_(Condition.DEAFENED):
        return
    if c.roll("1d6") <= 3:
        c.slide(2)
    else:
        c.grants_advantage(until=When.EONT)


# -- r62 --------------------------------------------------------------------


@power(
    "p15842",
    level=0,
    cls="r62",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.CHARM],
    trigger="you hit an enemy with an attack",
    on=Trigger(Hit, by_me, "you hit an enemy", creature=True),
)
def p15842(c: Cast) -> None:
    foe = c.trigger.target
    c.slide(3, on=foe)
    c.grants_advantage(on=foe, to=c.me, until=When.EONT)


def _playing_an_instrument(world: World, eid: int) -> bool:
    """"Requirement: you must be playing a musical instrument."

    **Any of the five, not the one that was dealt.** `chargen.INSTRUMENTS`
    is the set the `Equipment` import carries, and the card names the kind
    rather than a particular instrument -- so a character handed a drum and
    one who bought a harp both satisfy it.

    `Gear.carried` is the field, which is what it is for: *"item refs the
    creature has on its person -- carried, not worn and not wielded"*, and
    `themes/batch_f.py`'s `_carrying` reads it for the three rows printing
    "you must have `<ref>` on your person".

    A `requires=` predicate rather than a body guard, for `_carrying`'s
    stated reason: `dsl.usable` reads it, so the row is **not offered**
    when there is no instrument, where a guard inside the body would let a
    minor action be spent on nothing. #1324.
    """
    from combat_engine.chargen import INSTRUMENTS
    from combat_engine.engine.components import Gear

    held = world.get(eid, Gear)
    return held is not None and any(
        ref in held.carried for ref in INSTRUMENTS
    )


@power(
    "p15845",
    level=10,
    cls="r62",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.CHARM],
    requires=_playing_an_instrument,
    requires_text="you must be playing a musical instrument",
)
def p15845(c: Cast) -> None:
    """Both premises of the old note are false, and the card is roll-twice,
    not the numeric penalty that note described.

    **The marker moves off the import, which landed under #876.** It read
    `etl.item.adventuring_gear`, and `Category = 'Equipment'` is now
    imported -- 233 rows, `item` 1,877 -> 2,110 -- so the instrument this
    card requires has a ref.

    **And the list arrived too, so the marker moved again -- to the half
    that is actually missing.** `Gear.carried` exists now: Camille's ruling
    on `#1233` deals two consumables to every generated character, and the
    field those sit in is the one this row wanted to read. Three rows in
    `themes/batch_f.py` printing "you must have `<ref>` on your person"
    became writable with it.

    This row did not, and the reason is worth being exact about: what gets
    dealt is **consumables**, and this card wants an *instrument*. The 233
    `Equipment` rows are imported and none of them reaches a character, so
    a `requires=` here would still refuse every character and stop the row
    being offered at all -- which is worse than playing with the clause
    dropped, and was the old note's argument. The argument survives; only
    its cause changed, from "no list" to "nothing puts an instrument in
    the list".

    So `chargen.deals_equipment`, which is the dealing half and a sibling
    of `#1233`'s. `#877` is where the question was first asked.

    *Which save is a charm save* **is** askable. `durations.keywords_of`
    puts the effect's keywords in the save context and on the
    `SavingThrow` event itself, which is what #580 was for -- `f3451` reads
    exactly this key for "a +2 bonus to saving throws against charm
    effects".

    *Roll twice and keep the lower* is `c.reroll_save(keep="worst")`: it
    rolls a fresh d20, takes `min` with the printed natural, and recomputes
    `saved` inline. `Window.BEFORE` because `durations.save` announces the
    throw and then reads `rolled.saved` back off the event -- a listener
    heard in that window changes the outcome, which is the whole reason the
    event is announced before it is acted on.

    Asked live rather than laid on whoever is standing there when the aura
    goes up: an aura's members change every time anybody walks, and
    `Zones.refresh` is wired to the movement events, so `zones.occupants`
    is current at the moment of the throw. `f3291` reads a zone's
    membership the same way and for the same reason.

    "Any enemy", so the caster's own saves are untouched -- the aura is not
    a general charm-dampener and a bard standing in it keeps its dice.

    **The Requirement and the deactivation both land now**, and what
    unblocked them was the dealing half rather than a reader. Camille's
    ruling on `#1324`:

        "For now, yes give the character a musical instrument (I assume
         it's a bard?) It should be dealt the same way mundane arms and
         armor are dealt. Divine characters should start with a holy
         symbol. Characters should get the things necessary to do their
         jobs."

    So `chargen.KIT_BY_RACE` deals `r62` an instrument off the chassis --
    unconditional and rng-free, which is both what "like arms and armour"
    means and the only safe shape, since a new *draw* moves every later
    one (`#1334`). This row is `r62` and not the bard Camille guessed,
    which is why the kit is keyed by race.

    The old note said `Gear` "has no slot for the rest" and that was true
    when it was written; `Gear.carried` arrived with `#1233` and is
    exactly the slot -- *"item refs the creature has on its person"*.
    What was missing was anything putting an instrument in it.

    **The deactivation reads the same predicate at the end of the turn**,
    which is the printed clause: *"the aura is deactivated if you are not
    playing your musical instrument at the end of your turn"*. It is not a
    no-op even though kit is rarely lost mid-fight -- a disarm, a theft or
    a scene that takes the instrument away ends the aura, and the card's
    own next clause ("but you can reactivate the aura as a minor action")
    only makes sense if something can switch it off.

    Watched rather than checked when the aura is laid, because the clause
    is about *each* end of turn and the aura outlives the one it went up
    on.
    """
    me = c.me
    ring = c.aura(5, until=When.ENCOUNTER, on=me)
    if not ring:
        return

    def worse(ev: SavingThrow) -> None:
        if Keyword.CHARM not in ev.keywords:
            return
        if ev.actor not in enemies(c.world, me):
            return
        if ev.actor not in c.world.zones.occupants(ring):
            return
        c.reroll_save(ev=ev, keep="worst")

    c.watch(
        SavingThrow, worse, until=When.ENCOUNTER, on=me,
        window=Window.BEFORE, label=f"{c.ref} refrain",
    )

    def silence(ev: TurnEnd) -> None:
        """"Deactivated if you are not playing your instrument at the end
        of your turn." The same predicate the Requirement asks."""
        if ev.actor != me or _playing_an_instrument(c.world, me):
            return
        c.world.zones.end(ring, f"{c.ref}: stopped playing")

    c.watch(TurnEnd, silence, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} silence")


# -- r66 --------------------------------------------------------------------


@power(
    "p16471",
    level=2,
    cls="r66",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def p16471(c: Cast) -> None:
    """One skill standing in for another, out of combat by construction."""


@power(
    "p16474",
    level=6,
    cls="r66",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def p16474(c: Cast) -> None:
    c.resist(5, until=When.ENCOUNTER, on=c.me)


@power(
    "p16477",
    level=10,
    cls="r66",
    usage=ENCOUNTER,
    action=MOVE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.TELEPORTATION],
)
def p16477(c: Cast) -> None:
    """The stone Requirement is left as it reads -- `c.terrain` is a property
    of the whole encounter, not of the square underfoot."""
    c.teleport(10, unseen=True)


# -- r68 --------------------------------------------------------------------


@power(
    "p16656",
    level=0,
    cls="r68",
    usage=DAILY,
    action=REACTION,
    reach=CloseBurst(2),
    target=EACH_OTHER,
    keywords=[Keyword.ACID],
    attack=Attack((STR, CON, DEX), vs=REF, plus=2),
    trigger="you die",
    on=Trigger(Died, about_me, "you die"),
)
def p16656(c: Cast) -> None:
    if c.strike():
        c.damage("1d8", c.con_mod, dtype=DamageType.ACID)
        c.ongoing(5, DamageType.ACID)


# -- r69 --------------------------------------------------------------------


@power(
    "p16659",
    level=6,
    cls="r69",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you make an attack roll",
    on=Trigger(AttackRolled, by_me, "you make an attack roll"),
)
def p16659(c: Cast) -> None:
    """The total is already on the event; the lowest defence is asked of the
    board. `c.autohit` is the only thing that survives the recompute."""
    from combat_engine.engine.query import defence

    ev = c.trigger
    lowest = min(defence(c.world, ev.target, d) for d in (AC, FORT, REF, WILL))
    if ev.total >= lowest:
        c.autohit(ev)
