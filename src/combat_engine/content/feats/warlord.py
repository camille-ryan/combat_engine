"""Warlord feats.

Almost the whole list is a rider on something the warlord already has,
and which of those things it is decides whether the row is writable.

**"When an ally spends an action point" is writable and there are five
of them.** `ActionPointSpent` is a real event and action points are
really spent now, so these are ordinary triggers.

**The class heal the cards name is `p1590`**, which is a ref and a
declared row, so the two feats riding on it are ordinary watches on
`PowerUsed`. That was never a class-feature gap: the warlord's heal is a
card. (This paragraph used to open by quoting the printed name of
`p1590`, which is exactly the leak the one rule forbids and which
`leaks.py --cited` did not catch -- a two-word name is the gate's
documented blind spot.)

**The leader presences used to split three ways and now do not: no row
in this file carries a marker.** `cf:warlord-marshal-f4s0`, `-f4s2`,
`-f4s3` and `-f4s5` are all reachable. The last two had no declared row
and got one; `-f4s3`'s feats were re-pointed off `c.amplify_bonus()` onto
`c.change_amount` / `c.amount_for`, which is the note below; and
`-f4s0`'s two were written into that row's own body under #550, where the
ally's opt-in is an ordinary line of content rather than a moment needing
to be announced.

So `BORROW` and `AMPLIFY` below are unused here. They are left because
other files still name those symbols and `blocked.py --group` reads them
there, not because anything in this file waits on either.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.martial_leaders import (
    PRESENCE_AIM_RAISE,
    PRESENCE_CUSHION_RAISE,
    PRESENCE_HEAL_RAISE,
    PRESENCE_HURT_RAISE,
)
from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    FORT,
    FREE,
    NO_TARGET,
    PERSONAL,
    REF,
    SELF,
    WILL,
    ActionPointSpent,
    ActionType,
    Cast,
    Healed,
    Hit,
    Keyword,
    Miss,
    PowerUsed,
    Trigger,
    When,
    Window,
    both,
    by_melee,
    power,
    targets_me,
)
from combat_engine.engine.dsl import get
from combat_engine.engine.query import allies, distance_between, team

#: A `cf:` ref the prerequisite prints and no row in the tree declares.
#: Not a borrowing -- these are the character's own class's features --
#: and the two that still carry it are waiting only for the option to
#: be declared, which is what the symbol says now.
BORROW = ("spec.feature_ref()",)
#: Raising a number a row somebody else wrote already handed out.
AMPLIFY = ("c.amplify_bonus()",)
#: The warlord's class heal, and the row six of these feats ride on.
_THE_WORD = "p1590"


def _ally_point(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor != me and team(world, ev.actor) == team(world, me)


def _bow_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    from combat_engine.engine.components import Gear

    gear = world.get(me, Gear)
    p = get(ev.power)
    return (
        ev.attacker == me
        and gear is not None
        and gear.ranged is not None
        and gear.ranged.group == "bow"
        and p is not None
        and Keyword.WEAPON in p.keywords
    )


@power("f294", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally who can see you spends an action point",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f294(c: Cast) -> None:
    """A saving throw for the ally, at your Charisma rather than theirs --
    `c.save` follows `c.target`, and the row is declared with none, so
    the ally is named outright."""
    c.save(on=c.trigger.actor, bonus=c.cha_mod)


@power("f308", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally who can see you spends an action point to attack",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f308(c: Cast) -> None:
    """The bonus is to the damage of the attack the point bought, so it
    is spent on the first roll rather than left standing."""
    c.bonus("damage", c.int_mod, on=c.trigger.actor, until=When.EONT, once=True)


@power("f794", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally who can see you spends an action point to attack",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f794(c: Cast) -> None:
    """A plain "+1 bonus", so untyped."""
    c.bonus("attack", 1, on=c.trigger.actor, until=When.EONT, once=True)


@power("f779", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an ally you can see spends an action point to attack",
       on=Trigger(ActionPointSpent, _ally_point, "an ally spends a point"))
def f779(c: Cast) -> None:
    """"Before or after the attack" is a choice with no way to express
    the ordering, and the point has already been spent by the time this
    is offered -- so the teleport happens now, which is "before"."""
    c.teleport(1, who=c.trigger.actor)


@power("f796", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit an enemy with a bow attack",
       on=Trigger(Hit, _bow_hit, "you hit with a bow", creature=True))
def f796(c: Cast) -> None:
    """Allies within 10 who can see and hear you, against that one
    target, until the start of your next turn.

    `query.allies` and not `query.team`: the latter returns the side's
    *name*, so the loop this used to run walked the letters of "pc" and
    laid every bonus on a creature that does not exist."""
    me, foe = c.me, c.trigger.target
    for friend in allies(c.world, me):
        if distance_between(c.world, me, friend) > 10:
            continue
        c.bonus(
            "attack", 1, on=friend, until=When.SONT,
            when=lambda ctx: (
                ctx.get("target") == foe and ctx.get("ranged", False)
            ),
        )


@power("f756", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an enemy with combat advantage against you misses you with a "
               "melee attack",
       on=Trigger(Miss, both(targets_me, by_melee), "an enemy misses you"))
def f756(c: Cast) -> None:
    """The marker this replaces said the live `AttackResult` rides on
    `Hit` alone. It does not: `resolve.attack` builds one event or the
    other and hangs the result on whichever it built, and the reading
    has to come off there, since a one-shot grant is already spent by
    the time an answer runs.

    Read off the event by hand rather than through `c.had_advantage`,
    which is `bool(result and result.advantage)` while `AttackResult`
    defines `__bool__` as `self.hit` -- so that helper is False on every
    miss, which is the only case this row has. Reported as an engine
    bug; the field itself is there.

    A plain "+1 bonus", so untyped, and against that enemy only.
    `AT_WILL` because a triggered `action=NONE` row spends a use every
    firing and the card prints no limit (#210)."""
    ev = c.trigger
    result = getattr(ev, "result", None)
    if result is None or not result.advantage:
        return
    foe = ev.attacker
    for friend in allies(c.world, c.me):
        c.bonus("attack", 1, on=friend, until=When.SONT,
                when=lambda ctx: ctx.get("target") == foe)


@power("f797", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f797(c: Cast) -> None:
    """An attack bonus on a swing one of *my warlord powers* handed an
    ally.

    Three separate narrowings and each is now a field: `granted_by` is
    whose grant it was, `granted_via` is the row that made it -- asked
    for its declared class, which is what "one of your warlord powers"
    means -- and the target adjacency is asked of the board when the
    grant is announced.

    A one-shot, so it pays for the granted attack and not for the
    ally's own turn afterwards. No type word is printed.
    """
    def granted(ev: Any) -> None:
        source = get(ev.granted_via)
        if ev.granted_by != c.me or ev.actor == c.me:
            return
        if source is None or source.cls != "warlord":
            return
        if not any(c.adjacent(foe) for foe in ev.targets):
            return
        c.bonus(
            "attack", 1, on=ev.actor, until=When.EOT, once=True,
            when=lambda ctx: ctx.get("granted_by") == c.me,
        )

    c.watch(PowerUsed, granted, until=When.ENCOUNTER, on=c.me,
            label=f"{c.ref} granted attack")


# **`_feature()` is gone with its two callers.** It minted a `todo=` row
# for a feat riding on a class feature that announces nothing, and both of
# the rows it made -- `f788` and `f759` -- are now written into
# `cf:warlord-marshal-f4s0` itself under #550. The helper's own note, that
# its `FEATURE` default was dead because both callers passed `ON_FEATURE`
# (#814), outlived the thing it described.


# **Both written, and `spec.feature_ref()` was never the gap on either.**
# The notes said the prerequisite "names" the feature and it does: the ref
# resolved all along and `game.db` carried the text. What was missing was
# that no row *declared* the presence -- so the fix was two rows of
# ordinary authoring in `features/martial_leaders.py`, not a facility.
#
# And `c.amplify_bonus()` was not needed either. `c.change_amount` /
# `c.amount_for` is exactly "raise a number another row hands out", and the
# artificer's `empowerments()` two files over had already used that pair
# for the same shape. Each presence reads its raise with a default of 0;
# each feat writes it. One source of truth per number.


@power("f789", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f789(c: Cast) -> None:
    """Two more hit points from the presence that heals the ally who spent.

    **The raise, not the total.** `c.amount_for` is largest-wins, so these
    keys hold what the feat adds rather than what the presence pays: the
    card says "an **additional** 2" and this row cannot compute the printed
    amount, which is `level // 2 + cha_mod` and differs per character.
    `cf:warlord-marshal-f4s2` adds whatever it finds here to its own
    number.
    """
    c.change_amount(PRESENCE_HEAL_RAISE, 2, on=c.me, until=When.ENCOUNTER)


@power("f791", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f791(c: Cast) -> None:
    """One more on the attack roll the tactical presence sharpens.

    Same pair as `f789` above and the same reason for keying the raise
    rather than the total. `cf:warlord-marshal-f4s5` pays half an
    Intelligence modifier and reads this on top.
    """
    c.change_amount(PRESENCE_AIM_RAISE, 1, on=c.me, until=When.ENCOUNTER)
@power("f790", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f790(c: Cast) -> None:
    """Two more on both numbers the resourceful presence pays.

    **`c.amplify_bonus()` was never needed, and this row's note said why it
    seemed to be**: "both numbers it hands out are locals in its closure;
    adding 2 to each means editing a modifier somebody else laid". True of
    the closure, and the wrong conclusion -- the answer is for the laying
    row to *read* a raise rather than for this one to reach into it, which
    is what `c.change_amount` / `c.amount_for` has always been for. The
    artificer's `empowerments()` in the same file had used that pair for
    the same shape.

    Two keys, because the presence pays two different numbers. One key
    would have made a feat raising only one of them unwritable, and this
    card raising both is a coincidence of this card.
    """
    c.change_amount(PRESENCE_HURT_RAISE, 2, on=c.me, until=When.ENCOUNTER)
    c.change_amount(PRESENCE_CUSHION_RAISE, 2, on=c.me, until=When.ENCOUNTER)
@power("f788", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("cf:warlord-marshal-f4s0",))
def f788(c: Cast) -> None:
    """A choice of two bonuses when `cf:warlord-marshal-f4s0` is taken up.

    **Written into that row, not laid from here, and the old marker was
    aimed one layer too high.** It wanted the feature's firing
    *announced* -- `c.on_feature_power()` -- on the reasoning that the
    opt-in "happens inside its `ActionPointSpent` handler and nothing
    announces it". The handler is three lines of content in a file any
    author can open, and the line that asks the ally whether to gamble is
    itself the moment the card names. So the row holding the opt-in is the
    one that can ask, which is #550's whole argument; `p704` is the worked
    example and `f1817` is the same shape.

    `c.pre_empt` is not the answer either: it registers an *instead-of*
    with its own action-menu entry, and this clause adds to what the
    presence already does rather than replacing any part of it.

    Declared as a pointer so the feat is drawable and `audit.py` buckets
    it as ELSEWHERE rather than reporting it silent."""


@power("f759", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("cf:warlord-marshal-f4s0",))
def f759(c: Cast) -> None:
    """The same presence, larger and gated on the ally being bloodied.

    Both halves of the difference are readable where `f788`'s clause is
    written -- the amount is a literal and `c.bloodied(on=ally)` answers
    at the opt-in -- so this needed nothing `f788` did not. Neither card
    prints a bracketed category, so a warlord holding both pays both to a
    bloodied ally and the two untyped bonuses add.

    See `f788` above for why the marker both rows carried was wrong."""


@power("f757", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f757(c: Cast) -> None:
    """A rider on `p1590`, which is a ref and a declared row.

    `PowerUsed` announces before the body runs, so the choice is made
    while the heal is still ahead: the extra hit points are claimed by
    the **next** `Healed` that row produces on that ally, which is the
    seam `cf:cleric-templar-f1` uses from the same side -- `Healed` is a
    `Decision` and its `amount` is still negotiable in the BEFORE window.

    "Adjacent" is measured when the word is spoken, not when it lands.
    A trait, so `AT_WILL` rather than `ENCOUNTER`: the card prints no
    limit and an `action=NONE` row spends a use every firing (#210).
    """
    me = c.me

    def spoken(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power != _THE_WORD:
            return
        for friend in ev.targets:
            if distance_between(c.world, me, friend) > 1:
                continue
            if c.choose(["hit points", "a saving throw"],
                        f"f757: what {friend} takes") == "a saving throw":
                c.save(on=friend)
                continue
            extra = c.wis_mod
            if extra <= 0:
                continue
            done: dict[str, bool] = {"yet": False}

            def more(healed: Healed, who: int = friend, n: int = extra,
                     paid: dict[str, bool] = done) -> None:
                if paid["yet"] or healed.target != who or healed.source != me:
                    return
                paid["yet"] = True
                healed.amount += n

            c.watch(Healed, more, until=When.EOT, window=Window.BEFORE, on=me)

    c.watch(PowerUsed, spoken, until=When.ENCOUNTER, on=me, label="f757")


@power("f218", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f218(c: Cast) -> None:
    """Charisma on top of what `p1590` restores.

    The feature is named in prose, but `p1590` is the row six feats in this
    file already ride on, so there is a ref to watch for after all --
    `PowerUsed` names the targets and `Healed` is negotiable in the BEFORE
    window, which is the seam f757 uses for the same sentence.

    One bump per target per use: the latch is what stops a second heal
    later in the same turn taking it again.

    A trait, so `AT_WILL` -- the card prints no limit and an
    `action=NONE` row spends a use every firing (#210).
    """
    me = c.me

    def spoken(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power != _THE_WORD or c.cha_mod <= 0:
            return
        for friend in ev.targets:
            done: dict[str, bool] = {"yet": False}

            def more(healed: Healed, who: int = friend, n: int = c.cha_mod,
                     paid: dict[str, bool] = done) -> None:
                if paid["yet"] or healed.target != who or healed.source != me:
                    return
                paid["yet"] = True
                healed.amount += n

            c.watch(Healed, more, until=When.EOT, window=Window.BEFORE, on=me)

    c.watch(PowerUsed, spoken, until=When.ENCOUNTER, on=me, label="f218")


@power("f793", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f793(c: Cast) -> None:
    """The same rider on `p1590`, and the card prints the word "power"
    before "bonus". `PowerUsed` names the targets; `Healed` would name
    only whoever the hit points reached."""
    me = c.me

    def spoken(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power != _THE_WORD:
            return
        for friend in ev.targets:
            for defence in (AC, FORT, REF, WILL):
                c.bonus(defence, 1, on=friend, until=When.SONT, kind="power")

    c.watch(PowerUsed, spoken, until=When.ENCOUNTER, on=me, label="f793")


@power("f765", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, implemented_in=("p2473",))
def f765(c: Cast) -> None:
    """Written into `p2473`, the one power it names.

    The marker said *"nothing reaches into a standing zone and changes how
    thick it is"*, and that is true and was the wrong thing to want: the
    card does not thin a zone already laid, it chooses what grade to lay
    in the first place. So there is nothing to reach into and no verb to
    add -- the choice goes where the zone is made.

    The grades exist. "Lightly obscured" is `c.zone(obscured="dim")` and
    "heavily obscured" is `"dark"`, both from the light model (#424), and
    "totally obscuring" is `blocks_sight`. `c.obscure(level=)` was one
    symbol for a verb that is not needed."""
