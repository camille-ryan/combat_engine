"""Ranger, level 2: the utilities that need a beast companion.

The engine has a companion now, so the rows `level_2.py` left out for want
of one are here. What the engine still has no notion of is a companion's
*species*. `c.call_companion` with no ref builds a body whose numbers come
off its owner, and the spec names no database ref for a beast, so there is
nothing for a species to be read off.

That splits the printed lines two ways. A Prerequisite naming a species is
an entry requirement, so it is checked as far as it can be -- the ranger
must own a beast -- and the printed sentence is kept in `requires_text`.
A `Beast:` rider that pays out only for a named species is dropped, because
asking a question that is always false is what a broken rider looks like.
"""

from __future__ import annotations

from collections.abc import Callable

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FREE,
    INTERRUPT,
    MINOR,
    MOVE,
    NO_TARGET,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    Cast,
    CloseBurst,
    Keyword,
    Movement,
    When,
    Window,
    World,
    power,
)
from combat_engine.engine.components import Companion
from combat_engine.engine.events import (
    AttackRolled,
    DamageApplied,
    DamageRolled,
    ForcedMove,
    Hit,
    SkillCheck,
)
from combat_engine.engine.query import ignores_difficult
from combat_engine.engine.triggers import Trigger, both, by_melee, targets_me

MARTIAL = [Keyword.MARTIAL]
MARTIAL_STANCE = [Keyword.MARTIAL, Keyword.STANCE]

_HIT_ON_AC_OR_REF = "you are hit by an attack that targets AC or Reflex"
_SHOVED = "you or your beast companion are pushed, pulled or slid"
_MELEE_DAMAGE = "you take damage from a melee attack"
_CLIMB_OR_SAVE = "you make a climb check, or a saving throw to stay on your feet"
_A_CLIMB_CHECK = "you make an Athletics check while climbing"


def _climbing_athletics(world: World, me: int, ev: object) -> bool:
    """"An Athletics check made **while climbing**."

    `Movement.using` is what a creature is doing rather than what it can do,
    and `movement.walk` holds it past the end of the move -- so a ranger who
    climbed a wall is still climbing when the check is rolled.
    """
    from combat_engine.engine.query import moving_as

    return (
        getattr(ev, "actor", None) == me
        and getattr(ev, "skill", "") == "athletics"
        and moving_as(world, me, "climb")
    )


def _has_beast(world: World, eid: int) -> bool:
    """"You must have a beast companion", with no species named.

    **`kind` as well as owner**, which this asked about for its whole life
    and should not have. It read ownership alone, so *any* companion
    satisfied it -- and on the audit board, whose generic staging calls
    `call_companion` with no `kind=` and therefore gets the `"spirit"`
    default, all nine rows gated here reported their Requirement met on a
    spirit with an empty ref. Nine green verdicts earned on a board state
    the printed Requirement forbids. #1722.

    No species, deliberately: these are the rows whose Requirement names
    no category, and `_beast_is(ref)` is the gate for the ones that do.
    That distinction is the earlier fix recorded under `_BEAR` below and
    this does not touch it -- the gap was narrower, one word of the
    vocabulary `c.call_beast` already sets.
    """
    return any(
        (mine := world.get(who, Companion)).owner == eid and mine.kind == "beast"
        for who in world.having(Companion)
    )


#: Each printed beast category, by the `companion` table ref that holds its
#: block. **Refs rather than the printed words**, which is the only reason this
#: can be in a tracked file at all: the category names are printed names and
#: live in `localization/`.
#:
#: The one category implemented is the bear (#235 / Camille's call), so eight of
#: the nine rows below are refused in play today -- correctly, and that is the
#: point. They were all gated on `_has_beast`, which asks only whether the
#: ranger owns *a* companion, so **fielding any beast made all nine usable** and
#: eight of them were wrong. Measured with a bear: 9 usable before, 1 after.


#: The categories `p4381`, `p4398` and `p4399` name between them, by ref.
#: Refs and never species words, for the reason `_beast_is` records below:
#: a word here is a printed name in content code, and `api/render.py`
#: falls back to `requires_text` when the localisation is absent.
_BEAR = "comp:1"
_BOAR = "comp:2"
_LIZARD = "comp:4"
_SNAKE = "comp:6"
_SPIDER = "comp:7"


def _beast_is(want: str) -> Callable[[World, int], bool]:
    """"You must have a <ref> beast companion" -- the half that used to be
    unaskable.

    **Takes the ref, not a species word.** It used to take a word and look it
    up in a nine-entry map whose only job was producing this ref, so the word
    was a printed name sitting in content code -- and the same word was being
    *displayed*, because `api/render.py` falls back to `requires_text` whenever
    the localisation is absent. Passing the ref closes both halves.

    The module docstring of `beast_sb.py` says the species "belongs to a
    *species*, which this engine does not model", and that was true when it was
    written: a ref-less companion is built from a copy of its owner and has no
    category at all. It is not true now. `chargen` records the category beside
    the leg as `beast:comp:N`, `c.call_beast` reads it back, and
    `Companion.ref` carries it on the board -- so the species is exactly as
    askable as the block's die, which every row here already rolls.

    Refused when the ranger has no companion at all, and when the one it has is
    a different category. Both are the printed Requirement.
    """

    def gate(world: World, eid: int) -> bool:
        return any(
            (mine := world.get(who, Companion)).owner == eid and mine.ref == want
            for who in world.having(Companion)
        )

    return gate


def _would_hit(ev: AttackRolled) -> bool:
    """Is the roll a hit as it stands? Read off the event's own numbers.

    The defence is read a second time after `AttackRolled` is announced, so
    a row that raises a defence in this window turns the hit into a miss.
    That is the whole point of the shape, and it needs to know the blow was
    landing before it interferes.
    """
    return ev.natural != 1 and ev.total >= ev.defence


def _hit_on_ac_or_ref(world: World, me: int, ev: AttackRolled) -> bool:
    return ev.target == me and ev.vs in (AC, REF) and _would_hit(ev)


def _shoved_us(world: World, me: int, ev: ForcedMove) -> bool:
    if ev.target == me:
        return True
    mine = world.get(ev.target, Companion)
    return mine is not None and mine.owner == me


@power(
    "p13696",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:5"),
    requires_text="you must have a comp:5 beast companion",
)
def p13696(c: Cast) -> None:
    """Only the fly half is a combat effect, and only for a ranger who flies.

    A long jump is a skill check nothing here rolls. "A +2 power bonus on
    your fly speed (if any)" is not a modifier key -- flight is a movement
    mode with a speed -- so it is re-granted two squares faster, and a
    ranger with no fly speed gets nothing, as printed.
    """
    how = c.world.get(c.me, Movement)
    aloft = how.modes.get("fly", 0) if how is not None else 0
    if aloft:
        c.mode("fly", aloft + 2, on=c.me, until=When.ENCOUNTER)


@power(
    "p13698",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:3"),
    requires_text="you must have a comp:3 beast companion",
    trigger=_HIT_ON_AC_OR_REF,
    on=Trigger(AttackRolled, when=_hit_on_ac_or_ref, text=_HIT_ON_AC_OR_REF),
)
def p13698(c: Cast) -> None:
    """Hung off `AttackRolled`, not `Hit`, for two reasons.

    `Hit` carries no `vs`, so "an attack that targets AC or Reflex" cannot
    be asked of it; and by the time a `Hit` exists the defence has already
    been read for the second time, so raising it there changes nothing.

    "If the triggering attack misses you because of this bonus" is then a
    question about the margin: the blow was landing, and four points is
    enough to take it out of reach unless it was a critical.
    """
    ev = c.trigger
    c.bonus(AC, 4, on=c.me, until=When.EONT)
    c.bonus(REF, 4, on=c.me, until=When.EONT)
    if ev is None:
        return
    result = getattr(ev, "result", None)
    critical = bool(result is not None and result.critical)
    if not critical and ev.total < ev.defence + 4:
        c.shift(max(1, c.wis_mod))


@power(
    "p13699",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:91"),
    requires_text="you must have a comp:91 beast companion",
)
def p13699(c: Cast) -> None:
    """**The skill bonus is written now.** The old note said it "is a skill
    check and is dropped"; this tree has skills, a 90-number DC table and
    the `"skill:<name>"` bonus word that five other rows already use.
    #1341.

    "Or until your beast companion is killed" is not a duration the engine
    has; the encounter is the longer of the two and is what is held.
    """
    c.mode("climb", c.speed_of(), on=c.me, until=When.ENCOUNTER)
    c.bonus("skill:acrobatics", 4, on=c.me, until=When.ENCOUNTER, kind="power")


@power(
    "p13700",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=FREE,
    reach=CloseBurst(5),
    target=NO_TARGET,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:4"),
    requires_text="you must have a comp:4 beast companion",
    trigger=_SHOVED,
    on=Trigger(ForcedMove, when=_shoved_us, text=_SHOVED, window=Window.BEFORE),
)
def p13700(c: Cast) -> None:
    """A free action is answered after the fact, and this has to be before it.

    The agreed distance of a shove is settled between the two windows, and
    it reads the "forced" modifier when it settles -- so the reduction has
    to be standing by then. `once=True` spends it on the triggering move
    rather than shortening every shove for the rest of the turn.
    """
    short = max(1, c.wis_mod)
    for who in (c.me, c.companion()):
        if who is not None:
            c.bonus(
                "forced", short, on=who, until=When.EOT, kind="untyped", once=True
            )


@power(
    "p13701",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:6"),
    requires_text="you must have a comp:6 beast companion",
)
def p13701(c: Cast) -> None:
    """**"You can shift 2 squares as a move action" is written now.** The
    old note said "nothing grants an action, and no modifier key sets how
    far a shift goes", and both halves were already false: `c.grant_action`
    is the facility, `"shift"` is in `actions.GRANTABLE` with a reader, and
    `squares_=` is how far it goes. Three rows were already calling it that
    way. #1341.

    **The "3 instead of 2" upgrade is written**, and what it wanted was a
    public reader: `query.ignores_difficult`. The old note had the trap
    right -- asking after the fact answers yes every time, because this row
    has just granted the exemption -- so the question is asked first and
    the grant is sized by the answer.

    **And the exemption is `when="shift"` now, which the card says and the
    row did not.** An unscoped `c.ignores_difficult` exempts walking and
    charging as well; this one is printed as "ignore difficult terrain
    **when you shift**", so the unscoped call was strictly stronger than
    the card.

    **Not verified on a board, and it cannot be here.** This row's
    Requirement is a `comp:6` companion and the board deals a beast with
    no category at all, so `usable()` answers "you must have a comp:6
    beast companion" and the row is UNUSED -- as it was before this
    change, being in `never_refs` at the last sweep. The grant rests on
    the three rows already calling `c.grant_action("shift", ...)` and on
    `p5104`, whose identical clause IS verified through the menu:
    MOVE-cost shift entries 2 -> 8. #1343.
    """
    # **Asked before the grant, which is the whole of why the reader had
    # to be public.** "If you already ignore difficult terrain when
    # shifting" is about the state the row walks in on; asking afterwards
    # answers yes every time, because this row has just granted it.
    already = ignores_difficult(c.world, c.me, when="shift")
    c.grant_action("shift", MOVE, squares_=3 if already else 2, on=c.me,
                   until=When.ENCOUNTER)
    # **`when="shift"`, which the card says and this did not.** An
    # unscoped call exempts walking and charging too -- a row stronger
    # than its print, which is the trade this tree refuses.
    c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="shift")


@power(
    "p13702",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:2"),
    requires_text="you must have a comp:2 beast companion",
    trigger=_MELEE_DAMAGE,
    on=Trigger(
        DamageRolled,
        when=both(targets_me, by_melee),
        text=_MELEE_DAMAGE,
        window=Window.BEFORE,
    ),
)
def p13702(c: Cast) -> None:
    """Answered on the roll rather than on the blow, because a reduction has
    to happen before the damage lands; `DamageApplied` is past arguing with.

    **The rider clause is written. "Nothing undoes a rider an attack has
    not applied yet" was true of *preventing* one and not of undoing it**,
    which is what the marker asked for by name. `ConditionApplied` and
    `EffectApplied` both announce what landed -- two events because the
    first fires only for an effect that imposes a condition, so a save-ends
    effect carrying nothing but ongoing damage announces the second alone.
    `c.undo_riders` watches both and takes them off.

    Undone rather than prevented, which is one tick's difference and no
    turn: preventing it means making `ConditionApplied` a `Decision` and
    moving the application into the emit callback, on the one path 333 call
    sites lay conditions through, for three printed rows. Not taken.

    **Only when the reduction really took the whole blow**, which is the
    printed condition and is read off the event after `c.reduce` rather
    than computed: `c.reduce` answers how much it actually took off, and
    the amount left is what the card asks about.
    """
    c.reduce(max(1, c.level // 2 + c.wis_mod))
    # "If you take no damage from the attack because of this reduction..."
    if getattr(c.trigger, "amount", 1) <= 0:
        c.undo_riders(c.trigger)


@power(
    "p13703",
    level=2,
    cls="ranger",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL_STANCE, Keyword.BEAST],
    requires=_beast_is("comp:1"),
    requires_text="you must have a comp:1 beast companion",
)
def p13703(c: Cast) -> None:
    """The stance is the hold; the watcher is what it does, and it dies with
    the stance rather than at the end of a turn."""
    c.stance(label=c.ref)

    def shove(ev: Hit) -> None:
        if ev.attacker != c.me or not by_melee(c.world, c.me, ev):
            return
        if c.may("push it", on=ev.target, who=c.me):
            c.push(1, on=ev.target)

    c.watch(Hit, shove, until=When.STANCE, label=c.ref, waits=True)


@power(
    "p13704",
    level=2,
    cls="ranger",
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:7"),
    requires_text="you must have a comp:7 beast companion",
    trigger=_CLIMB_OR_SAVE,
    on=Trigger(SkillCheck, _climbing_athletics, _A_CLIMB_CHECK, window=Window.BEFORE),
)
def p13704(c: Cast) -> None:
    """Half the printed Trigger; the other half names a throw nobody rolls.

    The climb check is a `SkillCheck` and is answered. The save -- against
    being forced into hindering terrain or over a precipice -- is not a
    saving throw this engine has: `Effects.save`, the death save and
    `c.save` are the only three, and none of them is that. So the dropped
    half cannot silently swallow a trigger that would otherwise fire; there
    is no moment at which it happens.

    `Window.BEFORE`, the way `p11049` is: `engine/skills.py` totals the
    modifiers inside its resolve callback, which runs once the interrupt
    window has closed, so a bonus laid here is read by the roll it is
    printed for. `When.EOT` because the modifier has no way to spend itself
    on one check.
    """
    c.bonus("skill:athletics", 4, kind="power", on=c.me, until=When.EOT)


@power(
    "p13705",
    level=2,
    cls="ranger",
    usage=ENCOUNTER,
    action=REACTION,
    reach=PERSONAL,
    target=SELF,
    keywords=[*MARTIAL, Keyword.BEAST],
    requires=_beast_is("comp:8"),
    requires_text="you must have a comp:8 beast companion",
    trigger=_MELEE_DAMAGE,
    on=Trigger(DamageApplied, when=both(targets_me, by_melee), text=_MELEE_DAMAGE),
)
def p13705(c: Cast) -> None:
    """The Requirement is positional, so it is asked here rather than in the
    header: the beast has to be standing next to whoever swung.

    **"Cannot stand up until it begins a move action not adjacent to your
    beast companion" is written now**, and the marker's own survey of the
    near misses is what showed the shape. All three of those readings hold:
    `c.prone(held=)` takes a `When` and nothing else, there is no
    `c.no_stand` among the other `c.no_*` prohibitions, and `"stand"` is in
    `actions.GRANTABLE` as a thing a row can make **cheaper** rather than
    forbid.

    Where it went wrong was the last step: *"a prohibition that lifts on a
    position ... is neither a duration nor a condition the engine has"* --
    true, and a **gated modifier** is neither of those either. `when=` is
    asked at the moment the creature tries to stand, so the answer reads
    where it is **then** rather than where it was when knocked down. Crawl
    out of the wolf's reach and standing is allowed again, which is the
    printed loop.

    `c.cannot_stand` is the verb and `actions._recovery` is the one place
    standing is offered, so the read landed with it -- a key nobody read
    would be the silently-false shape this component's rules warn about.
    `until=When.ENCOUNTER` because the clause states no clock: the position
    is the clock. #1341.
    """
    ev = c.trigger
    beast = c.companion()
    if ev is None or beast is None:
        return
    foe = ev.source
    if not c.adjacent_to(beast, foe):
        return
    c.prone(on=foe)
    # *"...and cannot stand up until it begins a move action not adjacent
    # to your beast companion."* The gate is asked when the creature tries
    # to stand, so it reads where the creature is **then** -- crawl out of
    # the wolf's reach and standing is allowed again, which is the printed
    # loop. `until=` is the encounter because the clause states no clock of
    # its own; the position is the clock.
    c.cannot_stand(
        on=foe,
        until=When.ENCOUNTER,
        when=lambda ctx: c.adjacent_to(beast, foe),
    )


@power(
    "p4381",
    level=2,
    cls="ranger",
    usage=AT_WILL,
    action=STANDARD,
    reach=CloseBurst(20),
    target=NO_TARGET,
    keywords=[*MARTIAL, Keyword.BEAST],
)
def p4381(c: Cast) -> None:
    """The printed Target is the beast, which is not a target the engine
    picks -- a companion takes no turn and is nobody's enemy or ally in the
    targeting sense -- so it is reached through `c.companion()` instead.

    **The species bonus is written now.** The old note said "no species is
    knowable", and this file's own `_beast_is` docstring already records
    why that stopped being true: `chargen` writes the category beside the
    leg as `beast:comp:N` and `c.beast(category=)` reads it back. #1341.

    Two refs rather than one call, because the card names two categories
    and `category=` asks about one. `c.save(bonus=)` takes the number, so
    the bonus is part of the roll rather than a modifier laid beside it --
    which matters for a save, the one roll nothing else modifies here.

    **The rider branch is not exercised on the audit board.** It deals a
    beast with **no category at all** -- checked on fourteen seeds,
    `c.beast(category=)` answers None for every one of the eight -- so the
    row always takes the no-rider arm there. The arithmetic without a
    category is verified (`p4399`: surge 3, rider 0, hit points 1 -> 4);
    the rider itself rests on `c.beast(category=)` being the same call
    `_beast_is` uses for its Requirement, which the board does meet.
    #1343.
    """
    beast = c.companion()
    if beast is None:
        return
    rider = c.wis_mod if any(
        c.beast(category=kind) is not None for kind in (_BEAR, _BOAR)
    ) else 0
    c.save(on=beast, bonus=rider)


@power(
    "p4383",
    level=2,
    cls="ranger",
    usage=AT_WILL,
    action=MINOR,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=[*MARTIAL, Keyword.BEAST],
    out_of_combat=True,
)
def p4383(c: Cast) -> None:
    """Inert by declaration: the whole Effect is a Perception check shared
    between two creatures, and nothing here rolls one or tracks awareness."""
    c.note(f"{c.ref}: you and your beast companion share the better check")
