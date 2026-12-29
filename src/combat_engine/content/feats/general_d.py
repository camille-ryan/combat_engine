"""General feats, fourth batch: the martial ones and the borrowed class
features.

Two recurring shapes, and the second is the one to know about.

**"You gain class X's named class feature."** Five rows in this batch are
nothing but that sentence, and the feature is named in prose with no ref
-- `cf:` refs exist and the `class_feature` table was imported, but the
prerequisite parser could not resolve these names either, which is why
each of them also carries two opaque `q` terms. They are marked, not
guessed at.

**"Once per encounter, when ...".** An encounter-limited *trigger*, which
is a declared `on=` plus `usage=ENCOUNTER` -- the budget does the
limiting, so the body never counts anything itself.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.engine import (
    AC,
    AT_WILL,
    EACH_ENEMY,
    ENCOUNTER,
    FREE,
    MINOR,
    NO_TARGET,
    PERSONAL,
    REF,
    SELF,
    WILL,
    Ability,
    ActionPointSpent,
    ActionType,
    Attack,
    Cast,
    CloseBurst,
    Dropped,
    Hit,
    Keyword,
    MoveStart,
    Trigger,
    TurnStart,
    When,
    power,
)
from combat_engine.engine.actions import FEINT_PURPOSE
from combat_engine.engine.events import SkillCheck
from combat_engine.engine.query import team

DIVINE = [Keyword.DIVINE]


def _ally_spent_a_point(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor != me and team(world, ev.actor) == team(world, me)


def _attacks_past_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return (
        ev.attacker != me
        and team(world, ev.attacker) != team(world, me)
        and ev.target != me
    )


def _shifts_beside_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    from combat_engine.engine.query import distance_between

    return (
        ev.actor != me
        and getattr(ev, "kind_", "") == "shift"
        and team(world, ev.actor) != team(world, me)
        and distance_between(world, me, ev.actor) <= 1
    )


def _i_crit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and ev.critical


def _i_dropped_them(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return getattr(ev, "by", None) == me or getattr(ev, "source", None) == me


@power("f801", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f801(c: Cast) -> None:
    """Initiative, and a shift as a minor during your first turn.

    The shift half was dropped for wanting a duration that ends when
    that turn does. `c.shift_as` takes `until=` and `When.EOT` is
    exactly that duration; what it could not be given at arming time is
    *which* turn, because a trait is armed before anybody has had one
    and `EOT` would have resolved against the encounter's opening slot.

    So it is laid from inside the first `TurnStart` this character is
    the actor of. The latch is a flag rather than `once=True` on the
    watch, which would be spent by whoever is first in the order.
    """
    me = c.me
    c.initiative(2, on=me, kind="feat")
    started = False

    def first_turn(ev: TurnStart) -> None:
        nonlocal started
        if started or ev.actor != me:
            return
        started = True
        c.shift_as(MINOR, 1, on=me, until=When.EOT)

    c.watch(TurnStart, first_turn, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f802", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f802(c: Cast) -> None:
    """A plain "+5 bonus", so untyped, against two named conditions.

    **The save-modifier context has no `against`.** It carries `actor`,
    `effect`, `label`, `conditions`, `ongoing`, `dtype` and now
    `keywords`; `against` is on the *event*, not the context, so this
    gate was silently false in every fight. The conditions are what the
    card narrows on and `conditions` is the key that holds them.
    """
    c.bonus(
        "save", 5, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: any(
            str(x.value) in ("slowed", "immobilized")
            for x in ctx.get("conditions", ())
        ),
    )


@power("f911", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f911(c: Cast) -> None:
    c.grant_row("f911b", on=c.me, until=When.ENCOUNTER)


@power("f911b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=PERSONAL, target=NO_TARGET,
       keywords=[Keyword.WEAPON],
       trigger="an adjacent enemy shifts or attacks without including you",
       on=(
           Trigger(Hit, _attacks_past_me, "an adjacent enemy attacks somebody else"),
           Trigger(MoveStart, _shifts_beside_me, "an adjacent enemy shifts"),
       ))
def f911b(c: Cast) -> None:
    """Both halves of the printed trigger, because `on=` takes a sequence
    and declaring one of two looks finished.

    The shift half is on `MoveStart` and not `MoveEnd` deliberately: by
    the end of a shift the enemy has left, so "an **adjacent** enemy
    shifts" is false at exactly the moment the row should fire.
    """
    who = getattr(c.trigger, "attacker", None) or c.trigger.actor
    if c.adjacent(who):
        c.basic(on=who)


@power("f915", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally who can see you spends an action point",
       on=Trigger(ActionPointSpent, _ally_spent_a_point, "an ally spends a point"))
def f915(c: Cast) -> None:
    """Temporary hit points equal to 1 + half your level."""
    c.temp_hp(1 + c.stats.level // 2, on=c.trigger.actor)


@power("f918", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally you can see spends an action point to attack",
       on=Trigger(ActionPointSpent, _ally_spent_a_point, "an ally spends a point"))
def f918(c: Cast) -> None:
    """A plain "+1 bonus" to that ally's next attack roll, so untyped."""
    c.bonus("attack", 1, on=c.trigger.actor, until=When.EONT, once=True)


@power("f917", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f917(c: Cast) -> None:
    """Charisma to AC against one opportunity attack a fight. The attack
    context carries `opportunity`, so the gate is a one-liner; `once`
    spends it on the first such attack, which is the printed limit."""
    c.bonus(
        AC, c.cha_mod, on=c.me, until=When.ENCOUNTER, once=True,
        when=lambda ctx: ctx.get("opportunity", False),
    )


@power("f919", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f919(c: Cast) -> None:
    """Both clauses are settled before the fight starts, so the body has
    nothing to do in one.

    The skill training is a column: `feat.trains_from` holds the class this
    card names and `chargen._from_class_list` takes the draw.

    **The off-hand clause was a stale marker, and its stated reason was
    false.** Letting any one-handed weapon count as an off-hand one is a
    permission `Gear.wield` already grants -- a second weapon that is not
    two-handed stays in hand -- and neither two-weapon reader consults the
    property: `Gear.off` is `melee[1]` and `Gear.two_weapon` counts melee
    weapons. `c.w(hand="off")` asks `Gear.off` and so tests nothing either.
    `cf:ranger-f0s4` and `cf:barbarian-f1s3` print the same sentence and are
    retired the same way.

    Writing the word with `c.gains_property` would also be the wrong answer
    rather than the missing one: nothing would read it, and the verb takes a
    group or a ref and no hand count, so "any one-handed weapon" could only
    be said as `every=True` -- which hands the word to two-handed weapons
    too."""


@power("f941", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f941(c: Cast) -> None:
    """A skill bonus after a critical hit. The trigger is in a fight; the
    benefit is not."""


@power("f942", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f942(c: Cast) -> None:
    """Shift instead of making the opportunity attack.

    **Written, and it needed no new verb.** The note below said the window
    *"offers an attack and nothing else can be put in it"*, and that was
    true of `policy._opportunity_options`, which built only
    `Action(kind="power")`. What it wanted was the *window* taught to read
    a granted action, not a way to file one: `c.grant_action("shift",
    ActionType.OPPORTUNITY)` is almost the printed sentence -- *"you can
    shift 1 square as an opportunity action"* -- and has existed since
    `#583`.

    `actions.granted_in_window` is the reader, and it offers the shift
    **beside** the melee basic rather than in place of it, which is the
    printed *"you can"* and the same call `dsl.basic_options` makes for
    the power case.

    One square, which is the number the card prints; `grant_action`'s
    `squares_` defaults to it.

    **Re-pointed off `c.opportunity_instead()`, which was serving two
    different needs.** That symbol also carried `general_h.f1256`, whose
    clause substitutes a *power* -- an alchemical item's own block -- and
    `c.as_basic(*refs, window="opportunity")` has always done that, so
    `f1256` is written and this is not. Read against the cards the three
    split two ways, and a symbol that cannot go red or green correctly
    for both is the fault `content/CLAUDE.md` names.

    What this row and `general_l.f2607` want is narrower and is shared:
    `policy._opportunity_options` builds only `Action(kind="power")`, so
    the window cannot offer a **shift** or a **bull rush** -- neither is
    a power ref, and `actions._manoeuvres` offers a bull rush as a
    *standard* action of its own kind. A keyword on the verb that already
    files the power case is the cheapest shape `blocked._shape_of`
    prices (#677).
    """
    from combat_engine.engine.types import ActionType as _AT

    c.grant_action("shift", _AT.OPPORTUNITY, squares_=1, on=c.me,
                   until=When.ENCOUNTER)



@power("f943", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f943(c: Cast) -> None:
    c.grant_row("f943b", on=c.me, until=When.ENCOUNTER)


@power("f943b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(1), target=EACH_ENEMY,
       keywords=[Keyword.DIVINE, Keyword.IMPLEMENT], group=CHANNEL_DIVINITY,
       attack=Attack(Ability.WIS, vs=WILL))
def f943b(c: Cast) -> None:
    """A push on a hit *and* on a miss -- the only difference is the
    penalty, so the push is written once outside the branch."""
    hit = c.strike().hit
    c.push(1)
    if hit:
        c.penalty("attack", 2, until=When.EONT)


@power("f945", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f945(c: Cast) -> None:
    """Two feat bonuses against the same two printed effect families.

    Charm and fear are *keywords*, not conditions, and the context now
    carries them -- derived by `durations.keywords_of` from the row
    that laid the effect. This used to read `ctx["against"]`, which the
    context has never had.
    """
    charm_or_fear = lambda ctx: bool(  # noqa: E731
        {Keyword.CHARM, Keyword.FEAR} & set(ctx.get("keywords", ()))
    )
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="feat",
            when=charm_or_fear)
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER, kind="feat",
            when=charm_or_fear)


def _my_feint_landed(world, me: int, ev) -> bool:  # noqa: ANN001
    """A successful Bluff check *this creature* made to gain combat advantage.

    Three narrowings and the card prints all three. `purpose` is what makes
    the middle one sayable: without it this fires on any successful Bluff
    check against anybody, which is wider than the printed line and is the
    shape `#735` is about in general.
    """
    return (
        ev.actor == me
        and ev.skill == "bluff"
        and ev.success
        and getattr(ev, "purpose", "") == FEINT_PURPOSE
        and ev.target is not None
    )


@power("f946", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you make a successful Bluff check to gain combat advantage "
               "while bloodied",
       on=Trigger(SkillCheck, _my_feint_landed,
                  "your feint lands while you are bloodied"))
def f946(c: Cast) -> None:
    """A slide on a successful Bluff check made in combat to gain combat
    advantage, while bloodied.

    The hook is not the gap -- `SkillCheck` is announced and carries
    `skill`, `total` and `success`, so "a successful Bluff check" is
    already askable, and `c.bloodied` answers the rest of the gate.

    **Re-pointed: only one thing is missing now, not two.** This note used
    to end "and **who it was made against**, with no target on the event
    there is nobody to slide". That half is stale -- `SkillCheck` carries a
    `target` field, and `skills.modifier(world, eid, skill, target=,
    natural=)` takes one too, so the creature the check was made against is
    on the event and in the reader. #735's body says to re-point this row
    "whatever is decided here", and this is that.

    **Re-pointed again, and "what the check was for" was never the gap.**
    4e makes this one *named action*: a standard action against an adjacent
    enemy, Bluff opposed by that enemy's Insight, once per encounter, combat
    advantage until the end of your next turn. So there is nothing for a
    check context to carry -- there is simply no feint in
    `engine/actions.py` for this trigger to answer.

    `f2092` is the worked example of the contest itself, rolling
    `c.check("bluff", c.passive("insight", of=foe))` -- it only gets to make
    the check because its own card hands it one off a trigger. `f1270` names
    the same absence from the other side. #785, Camille's call on #735.

    **Written: the feint is an action now.** `actions._feinting` offers it --
    standard action, adjacent enemy, once per encounter, Bluff against the
    target's **passive** Insight -- so this trigger has a check to answer.

    Two details the old note had slightly wrong, both read off the Bluff
    skill entry rather than remembered. The contest is against **passive**
    Insight, not "that enemy's Insight check": the general entry offers
    both and the GAIN COMBAT ADVANTAGE sub-entry picks passive, which is
    also what `f2092` above already does. And `usage` is **at-will**, not
    encounter: the once-per-encounter limit is on the *action*, where
    `actions` holds it on `Powers.charges`, so putting it here too would
    spend a use at arming and refuse the rider for the rest of the fight
    (the `#529` shape).

    `ev.target` is who was fooled, so the slide needs no search -- and
    `purpose` is what keeps this off every other Bluff check in the game."""
    if not c.bloodied(on=c.me):
        return
    c.slide(1, on=c.trigger.target)


@power("f947", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you score a critical hit",
       on=Trigger(Hit, _i_crit, "you score a critical hit"))
def f947(c: Cast) -> None:
    c.penalty("attack", 2, on=c.trigger.target, until=When.EONT)


@power("f949", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f949(c: Cast) -> None:
    """Trades the shield's bonus to AC and Reflex for damage.

    The old note had the whole shape right and was waiting on one number:
    a `c.penalty(AC, n)` and a `c.penalty(REF, n)` held until the start of
    the next turn say "forgo" exactly, and the `+1` is one more line.
    `n` is `c.shield_bonus()` now.

    **No shield means no trade**, which is why the penalties are gated:
    the printed Requirement is a shield being wielded, and paying nothing
    for the damage would make this a flat +1 for anybody.
    """
    held = c.shield_bonus()
    if not held:
        return
    c.penalty(AC, held, on=c.me, until=When.SONT)
    c.penalty(REF, held, on=c.me, until=When.SONT)
    # **Untyped, and it said `kind="feat"`.** The only type word on this
    # card is in the clause being *forgone* -- "you can forgo the shield
    # bonus to AC and Reflex" -- and what it hands over instead is a bare
    # "+1 bonus to damage rolls". `kind=` is the word the card prints
    # before the bonus it grants, which here is nothing. #567.
    c.bonus("damage", 1, on=c.me, until=When.SONT)


@power("f950", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you reduce an enemy to 0 hit points",
       on=Trigger(Dropped, _i_dropped_them, "you drop an enemy", creature=True))
def f950(c: Cast) -> None:
    for defence in (AC, WILL):
        c.bonus(defence, 1, on=c.me, until=When.EONT, kind="feat")
    c.bonus("fort", 1, on=c.me, until=When.EONT, kind="feat")
    c.bonus("ref", 1, on=c.me, until=When.EONT, kind="feat")


@power("f951", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f951(c: Cast) -> None:
    """"You can treat the quarterstaff as a double weapon", both ends at
    1d8, the primary gaining defensive and stout and the secondary the
    off-hand property.

    **Re-pointed off `etl.weapon_secondary_end`, which is satisfied.**
    `weapon.secondary_of` exists and is filled for **11** rows, and each
    printed double's off-hand end is its own `weapon` row with
    `priced=0` and a `-secondary-end` slug. `build.py:2528` writes the
    link. So the ETL half of this was done and both rows were parked on
    a symbol that had already landed -- which no gate can see, because
    the symbol is a name nobody re-checks.

    **And it was never quite the right gap for these two anyway.** A
    printed double already has its second end in the table; this card
    makes a weapon that has **no** printed second end behave like one,
    so the end has to be minted from the numbers the card itself gives.
    `f1252`'s own note had the direction right -- *"the owed work is in
    `Gear`/`chargen`, not on `Weapon`"* -- and named a symbol one layer
    off.

    What is actually missing, as one gap shared by both rows:

    * **nothing reads `secondary_of`.** Outside the ETL there are zero
      readers; `Weapon` carries no such field, so an object cannot say
      what its other end is;
    * **nothing puts a second end in a hand.** `Gear.held` is filled by
      the dealer from the primary row, which `general_l.f2794` measured
      and is why it declares only the primary end;
    * **and nothing mints one.** `c.as_weapon`'s literal form adds a
      weapon to the **belt**, and a double weapon's off-hand end is
      wielded, not stowed.

    `Weapon.hands` is not the problem and this is worth keeping written
    down: `_HAND_COUNTS` is `("two-handed", "one-handed", "double")` and
    `__post_init__` mirrors it into `properties`, so 22 table rows read
    as double today and `c.wielding("double")` answers them. The field
    can say it; nothing acts on it. #1587.

    Shares the symbol with `f1252`, which prints the same sentence about
    a different weapon, so it moves for both or for neither.
    """
    c.as_double_weapon(
        "w3601", damage="1d8",
        primary=frozenset({"defensive", "stout"}),
        secondary=frozenset({"off-hand"}),
    )



@power("f910", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f910(c: Cast) -> None:
    """Grants a class feature of another class, and the spec names it by
    ref. `cf:fighter-weaponmaster-f2` is declared now, so the whole
    printed benefit is one `c.grant_row`. The two opaque terms in the
    prerequisite are chargen's and not this row's."""
    c.grant_row("cf:fighter-weaponmaster-f2", on=c.me, until=When.ENCOUNTER)


@power("f913", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f913(c: Cast) -> None:
    """Same shape as f910, a different class feature.

    That one carries a `requires=` of its own -- it is lost to the
    fighting style that replaces it -- and the gate is asked of whoever
    holds the row, so a character from another class keeps it. Handing
    it over is still the right verb; the gate is the other class's
    business."""
    c.grant_row("cf:ranger-f2", on=c.me, until=When.ENCOUNTER)


@power("f914", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f914(c: Cast) -> None:
    """Same shape as f910, a different class feature."""
    c.grant_row("cf:rogue-scoundrel-f0", on=c.me, until=When.ENCOUNTER)


@power("f916", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f916(c: Cast) -> None:
    """Same shape as f910: a skill training, which is not a fight, and a
    class feature the spec names by ref. That feature carries a
    `dropped=` of its own, so half of it plays once handed over."""
    c.grant_row("cf:rogue-scoundrel-f1s3", on=c.me, until=When.ENCOUNTER)
