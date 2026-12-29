"""Wizard feats, the second batch.

`wizard.py` holds the first and the same observation runs through this
one: a keyword gate is cheap and a class feature named in prose is not.
Four rows here turn on the fire keyword and are one lambda each; the
three that turn on a feature the spec never numbers carry a marker.

Two families are new.

**Preparation is writable.** `Powers.owned` is the book, `Powers.known`
is what is prepared and `c.prepare(ref, instead_of=)` moves a row
between them, so the two rows whose whole benefit is a swap are
ordinary rows with an action rather than narrative ones. Only the row
whose benefit is "your book is bigger" is `out_of_combat`, because that
number is settled by `chargen` and never in a fight.

**Ignoring a resistance has a verb**, and three rows here use it.
`c.ignore_resistance(amount, dtype, immunity=, when=)` reads past a
creature's resistance and its immunity both, gated on the damage
context, which is what the two racial fire rows and f3068 print.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    NO_TARGET,
    PERSONAL,
    SELF,
    ActionType,
    AreaBurst,
    AttackRolled,
    Cast,
    DamageType,
    Dropped,
    Hit,
    Keyword,
    Miss,
    PowerUsed,
    SavingThrow,
    Trigger,
    Usage,
    When,
    power,
)
from combat_engine.engine.components import Powers
from combat_engine.engine.dsl import get
from combat_engine.engine.events import PowerResolved, ZoneEntered


def _keyword(ref: str, *words: Keyword) -> bool:
    p = get(ref)
    return p is not None and any(w in p.keywords for w in words)


def _hit_with(*words: Keyword):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.attacker == me and _keyword(ev.power, *words)

    return when


def _shook_off(word: Keyword):  # noqa: ANN202
    """"An enemy saves against an effect bestowed by your <word> attack."

    Three questions and none of them is on the event. `against` is
    `str(eff)`, so the effect is found by matching that string over the
    saver's own live effects -- `items.arms._my_save_against_hold` is the
    same lookup and `i3556p1` ships on it. `Effect.source` is whoever laid
    it and `Effect.label` is the ref of the row that did, which
    `durations.keywords_of` turns into that row's keywords.

    `p.attack is not None` is the word "attack": a utility of mine with the
    same keyword bestows effects too and the card does not pay for those.
    """

    def saved(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        from combat_engine.engine.durations import keywords_of
        from combat_engine.engine.query import team

        saver = ev.actor
        if saver == me or not ev.saved:
            return False
        if team(world, saver) is team(world, me):
            return False
        for eff in world.effects.of(saver):
            if str(eff) != ev.against or eff.source != me:
                continue
            # `eff.by` is the laying row, where the label is only
            # sometimes -- a burn's label is its printed amount. #580
            laid_by = getattr(eff, "by", "") or (eff.label or "")
            p = get(laid_by.split()[0]) if laid_by else None
            if p is not None and p.attack is not None and word in keywords_of(eff):
                return True
        return False

    return saved


def _wizard_hit_with(*words: Keyword):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        p = get(ev.power)
        return (
            ev.attacker == me
            and p is not None
            and p.cls == "wizard"
            and any(w in p.keywords for w in words)
        )

    return when


# -- keyword gates ---------------------------------------------------------


@power("f1994", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a cold wizard power",
       on=Trigger(Hit, _wizard_hit_with(Keyword.COLD), "you hit with cold"))
def f1994(c: Cast) -> None:
    """`c.penalty` takes no `kind` and that is the rule, so the printed
    -2 is simply a -2."""
    c.penalty(FORT, 2, on=c.trigger.target, until=When.EONT)


@power("f1996", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a wizard illusion power",
       on=Trigger(Hit, _wizard_hit_with(Keyword.ILLUSION),
                  "you hit with an illusion"))
def f1996(c: Cast) -> None:
    """A skill bonus with a duration, which is an ordinary modifier --
    the flag that makes a row narrative is about the *whole* benefit,
    and this one is triggered by a hit in a fight."""
    c.bonus(
        "skill:stealth", c.int_mod, on=c.me, until=When.EONT, kind="feat",
    )


@power("f2133", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2133(c: Cast) -> None:
    """Both clauses land. `c.forces` is handed `how` and `power`, so
    "with a fear attack" is a gate on the shove rather than a standing
    two squares on everything. The tier steps are out of scope."""
    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: _keyword(ctx.get("power", ""), Keyword.FIRE),
    )
    c.forces(
        2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: _keyword(ctx.get("power", ""), Keyword.FEAR),
    )


@power("f3069", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a fire attack",
       on=Trigger(Hit, _hit_with(Keyword.FIRE), "you hit with fire", at_once=True))
def f3069(c: Cast) -> None:
    """"Your next damage roll against that target" -- so the bonus is
    gated on the creature as well as on the keyword, and `once=True`
    spends it on the first roll that qualifies."""
    foe = c.trigger.target
    c.bonus(
        "damage", 2, on=c.me, until=When.EONT, kind="power", once=True,
        when=lambda ctx: (
            ctx.get("target") == foe
            and _keyword(ctx.get("power", ""), Keyword.FIRE)
        ),
    )


@power("f1997", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1997(c: Cast) -> None:
    """Counted as they fall and paid once, on `PowerResolved`.

    Temporary hit points do not add -- the larger stands -- so paying a
    single point per minion as each dropped would have come to one for
    a power that killed six. `Dropped` carries `source`, so the count
    is this wizard's own, and `PowerResolved` is the end of the row that
    did it.
    """
    me, tally = c.me, {"n": 0}

    def fell(ev: Dropped) -> None:
        if ev.source == me and c.is_minion(on=ev.actor):
            tally["n"] += 1

    def paid(ev: PowerResolved) -> None:
        if ev.actor != me:
            return
        p = get(ev.power)
        if tally["n"] and p is not None and p.cls == "wizard":
            c.temp_hp(tally["n"], on=me)
        tally["n"] = 0

    c.watch(Dropped, fell, until=When.ENCOUNTER, on=me, label=f"{c.ref} count")
    c.watch(PowerResolved, paid, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f1995", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1995(c: Cast) -> None:
    """Every wizard power reaches further, on a sliding scale. Same symbol
    f986 names for the melee side of it.

    **The ranged half is written, and the note saying it could not be was
    stale rather than wrong.** It was written against an engine where
    `area_of` added `dsl._stretched` to `Range.size` and `_within_reach`
    read `p.reach_of(...)` raw -- so the longer range was offered and then
    refused by the very next question. #533 moved the stretch down into
    `dsl._reach_of`, which `_within_reach`, `Cast.reach_of` and the three
    policy readers all call, and the four now agree. Measured: a foe at
    distance 6 is out of a `Ranged 5` row's reach and inside it once a
    `+2` is standing.

    Two modifiers rather than one, because the card prints two bands and
    the wider one is not the sum: a `Ranged 20` row gets 5 and not 7. The
    band is read off the row being measured -- 98 wizard ranged rows print
    10 or less, 20 print 11 to 20 -- and the kind off `ctx["range_kind"]`
    rather than the row's own header, because `dsl.switched` has already
    resolved an alt range by the time the question is asked.

    **The area half is written too, on `"within"` -- a third modifier kind,
    not `"blast_size"`.** The card lengthens where an area line may be
    *placed*; the radius is a different number, and laying `+2` there turns
    a `burst 1 within 10` from 9 squares into 49. 56 wizard rows print an
    area burst within 10 or 20, so the clause is not theoretical. #737 was
    the ranged half; #738 is this one, and it put the field behind
    `dsl.within_of` so the three readers that ask where an area line may go
    cannot disagree.

    **The area band is read off `within`, not `size`, and the card settles
    it rather than this row guessing.** It says "if a c9 power has a range
    of 10 squares or fewer" and then works the example itself: `burst 1
    within 10` becomes `burst 1 within 12`. A burst of radius 1 is in the
    first band on its `within` of 10 and would be in it on any reading of
    `size`; the 20s are what tell the two apart, and `within` is the number
    the printed word "range" means for an area line.

    **Both area kinds, because the card says "area powers" and not "area
    bursts".** A wall is the other one. The example is a burst because a
    burst is the common case, not because a wall is excluded."""
    me = c.me

    def band(lo: int, hi: int):  # noqa: ANN202
        """"A c9 power whose printed range falls in this band."""

        def gate(ctx: dict[str, Any]) -> bool:
            if ctx.get("range_kind") != "ranged":
                return False
            p = get(ctx.get("power", ""))
            return (
                p is not None
                and p.cls == "wizard"
                and lo <= p.reach_of().size <= hi
            )

        return gate

    def area_band(lo: int, hi: int):  # noqa: ANN202
        """"A c9 area power whose printed `within` falls in this band."""

        def gate(ctx: dict[str, Any]) -> bool:
            if ctx.get("range_kind") not in ("area_burst", "wall"):
                return False
            p = get(ctx.get("power", ""))
            return (
                p is not None
                and p.cls == "wizard"
                and lo <= p.reach_of().within <= hi
            )

        return gate

    c.bonus("range", 2, on=me, until=When.ENCOUNTER, when=band(0, 10))
    c.bonus("range", 5, on=me, until=When.ENCOUNTER, when=band(11, 20))
    c.bonus("within", 2, on=me, until=When.ENCOUNTER, when=area_band(0, 10))
    c.bonus("within", 5, on=me, until=When.ENCOUNTER, when=area_band(11, 20))


# -- the racial fire family ------------------------------------------------


@power("f2134", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an enemy saves against an effect your fire attack bestowed",
       on=Trigger(SavingThrow, _shook_off(Keyword.FIRE),
                  "an enemy saves against a fire effect of yours"))
def f2134(c: Cast) -> None:
    """Fire damage when an enemy shakes off something a fire attack of
    yours laid.

    **The effect is reachable after all, off the saver rather than off the
    event.** `SavingThrow.against` is `str(eff)`, so the effect it names is
    found by matching that string across `world.effects.of(ev.actor)` --
    the route `items.arms._my_save_against_hold` takes and `i3556p1` ships
    on. `Effect.source` then answers "*yours*" and `durations.keywords_of`
    answers "fire", off the ref the label holds. Nothing is split out of
    the rendered string.

    At-will, because the card prints no limit; an encounter usage would
    have fired this once a fight.
    """
    c.flat(5 + c.cha_mod, dtype=DamageType.FIRE, on=c.trigger.actor)


@power("f2135", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an enemy saves against an effect your fear attack bestowed",
       on=Trigger(SavingThrow, _shook_off(Keyword.FEAR),
                  "an enemy saves against a fear effect of yours"))
def f2135(c: Cast) -> None:
    """Same route as f2134 -- see `_shook_off` -- knocking the saver prone
    instead.

    The keyword is read off the laying row's header, which is where
    `keywords_of` reads it, so a feat that *grants* the keyword to an
    attack is invisible here. That is the shape `keywords_of` records
    against `f1538` and it is that row's marker to carry, not this one's.
    """
    c.prone(on=c.trigger.actor)


@power("f2136", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2136(c: Cast) -> None:
    """Both printed clauses, and the swap with them.

    The half that takes the old row away was dropped for want of a ref;
    the spec names `p1628` outright now, so it is `c.forbid`. That is an
    in-fight removal standing in for a build-time replacement, which is
    the same thing from the board's side: the racial power is not in the
    menu and the card is.

    The fire clause is blanket -- no number, and the immunity with it --
    and gated on the target being bloodied, which the damage context
    names.
    """
    c.forbid("p1628", on=c.me, until=When.ENCOUNTER)
    c.grant_row("f2136b", on=c.me, until=When.ENCOUNTER)
    c.ignore_resistance(
        None, DamageType.FIRE, on=c.me, until=When.ENCOUNTER, immunity=True,
        when=lambda ctx: (t := ctx.get("target")) is not None
        and c.bloodied(on=t),
    )


@power("f2136b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=AreaBurst(1, within=10), target=NO_TARGET,
       keywords=[Keyword.ARCANE, Keyword.ZONE])
def f2136b(c: Cast) -> None:
    """The card of f2136: a zone that hands you combat advantage.

    `NO_TARGET` rather than `EACH_ENEMY` because the zone is the whole
    printed Effect and has to land on an empty patch of ground too.
    Combat advantage is granted to whoever is standing in the burst and
    to whoever walks in afterwards, which is the two halves of "targets
    in the zone" a one-shot pass over the squares would miss.

    "They lose all immunities and resistances **against your attacks**"
    is the attacker's own ignore rather than anything taken off them, so
    it is laid once on the caster and gated on the creature being hit
    standing in the zone -- which answers for whoever walks in later too,
    and for nobody once they walk out.
    """
    area = c.area()
    zone = c.zone(area, until=When.EONT, label=c.ref)
    c.ignore_resistance(
        None, on=c.me, until=When.EONT, immunity=True,
        when=lambda ctx: (t := ctx.get("target")) is not None
        and t in c.world.zones.occupants(zone),
    )
    for foe in c.in_squares(area, side="enemy"):
        c.grants_advantage(on=foe, until=When.EONT)

    def arrived(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            c.grants_advantage(on=ev.actor, until=When.EONT)

    c.watch(
        ZoneEntered, arrived, until=When.EONT, on=c.me, label=f"{c.ref} entry"
    )


@power("f3068", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3068(c: Cast) -> None:
    """Fire resistance worth the wizard's Intelligence modifier, walked
    through, and immunity treated as resist 25 for the same points to
    come off. Heroic, so no tier step.

    "Arcane fire powers" is the power the damage context names read back
    through `get`, not the damage type: a wizard's fire spell against
    something it cannot burn still deals its damage, and the card is
    about which power was used."""

    def arcane_fire(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power", ""))
        return (
            p is not None
            and Keyword.ARCANE in p.keywords
            and Keyword.FIRE in p.keywords
        )

    c.ignore_resistance(
        max(0, c.int_mod), DamageType.FIRE, on=c.me, until=When.ENCOUNTER,
        immunity=25, when=arcane_fire,
    )


# -- the spellbook ---------------------------------------------------------


def _dailies(refs: list[str], *, attack: bool, keywords: tuple = ()) -> list[str]:
    """Wizard dailies out of a list of refs, optionally keyword-filtered."""
    out = []
    for ref in refs:
        p = get(ref)
        if p is None or p.cls != "wizard" or p.usage is not Usage.DAILY:
            continue
        if (p.attack is not None) is not attack:
            continue
        if keywords and not any(w in p.keywords for w in keywords):
            continue
        out.append(ref)
    return out


def _prepared(c: Cast) -> list[str]:
    known = c.world.get(c.me, Powers)
    return list(known.known) if known is not None else []


@power("f1154", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1154(c: Cast) -> None:
    """More rows in the book and none of them prepared, which is a
    build-time number: `chargen.spellbook` fills `Powers.owned` and the
    printed line says outright that the prepared count is unchanged.
    Same shape as f276."""


@power("f2047", level=1, cls="", usage=DAILY, action=FREE,
       reach=PERSONAL, target=SELF)
def f2047(c: Cast) -> None:
    """Two swaps -- an attack spell and a utility -- in one firing.

    The page prints them as two separate once-a-day allowances and the
    engine counts uses per row, so splitting them would want two refs.
    Doing both here is the compression: each is independent, each is
    refused when the book has nothing of that shape to offer, and the
    slot count never changes because `Powers.prepare` puts the outgoing
    row back.
    """
    book, prepared = c.spellbook(), _prepared(c)
    for attack in (True, False):
        fresh = _dailies(book, attack=attack)
        stale = _dailies(prepared, attack=attack)
        if not fresh or not stale:
            continue
        chosen = c.choose(fresh, "prepare which spell instead?")
        drop = c.choose(stale, "and put which one back?")
        if chosen is not None and drop is not None:
            c.prepare(chosen, instead_of=drop)


@power("f2292", level=1, cls="", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF)
def f2292(c: Cast) -> None:
    """The narrower swap: one chosen fire-or-fear daily, in place of an
    uncast one of at least its level.

    "Chosen at each extended rest" is not modelled -- there is no rest
    between fights here -- so the choice is made at the moment of the
    swap out of whatever the book holds, which is the same set the rest
    would have chosen from.
    """
    fresh = _dailies(
        c.spellbook(), attack=True, keywords=(Keyword.FIRE, Keyword.FEAR)
    )
    if not fresh:
        return
    chosen = c.choose(fresh, "swap which spell in?")
    if chosen is None:
        return
    level = getattr(get(chosen), "level", 0)
    spent = set(c.expended())
    stale = [
        ref
        for ref in _dailies(_prepared(c), attack=True)
        if ref not in spent and getattr(get(ref), "level", 0) >= level
    ]
    if stale:
        drop = c.choose(stale, "and which one out?")
        if drop is not None:
            c.prepare(chosen, instead_of=drop)


# -- the two that ride on an arcanist mastery -------------------------------
#
# This read "the class feature with no ref" and both halves of that have
# expired: `#642`'s wave declared the options, so each one announces its
# own use and each of the two rows below is written against it. Neither
# needs the feature to grow a field.


def _wand_mastery(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor == me and ev.power == "cf:wizard-arcanist-f0c3"


@power("f2030", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your cf:wizard-arcanist-f0c3 class feature",
       on=Trigger(PowerUsed, _wand_mastery,
                  "you use your cf:wizard-arcanist-f0c3"))
def f2030(c: Cast) -> None:
    """A free `f2023b` on a miss with an attack the wand mastery modified.

    Printed: *"If you miss with an attack roll modified by your
    `cf:wizard-arcanist-f0c3` class feature, you can use `f2023b`, if
    available, as a free action against the target you missed."*

    **Written, and no new event was needed.** The old marker asked for
    `events.Boosted(from=c.bonus)` on the reasoning that *"a `once=`
    modifier is spent silently"*, so *"the attack roll this feature
    modified"* named no moment. It does: `cf:wizard-arcanist-f0c3` is a
    declared row, so `dsl.use` announces its use, and its body lays
    `c.bonus("attack", c.dex_mod, once=True)` with **no `when=` gate**.
    `c.bonus`'s one-shot branch ends the hold on the first `AttackRolled`
    where the attacker is the holder and the gate applies -- and an
    ungated modifier applies to every roll -- so *the roll this feature
    modified* is simply the holder's **first** attack roll after that
    announcement. Nothing has to be told; it is derivable from what the
    two rows already are.

    That is also why this reads the first roll rather than asking which
    hold was spent: an announcement would have to be matched back to a
    row anyway, and the arithmetic is the same.

    **`result` identity is what pairs the miss to that roll.**
    `resolve.attack` hangs the live `AttackResult` on `AttackRolled` and
    on the `Hit`/`Miss` that follows it, as the same object -- so
    `ev.result is first.result` is the one test that cannot be fooled by
    a later swing with the same power at the same creature. Comparing
    `(power, target)` alone would have paid out on the second shot at a
    target the first one hit.

    `c.use_power` charges no action -- *"its own header has already
    declared what it costs"* -- which is the printed *"as a free
    action"*, and it returns False when the card is spent, which is *"if
    available"*. `c.may` is the printed *"you can"*.

    The one-shot half needs no latch: `rolled` takes the first roll only,
    and no second `Miss` can carry that roll's `result`.

    **`AT_WILL` and not `ENCOUNTER`.** On a triggered trait `ENCOUNTER`
    means once per fight, and this card prints no limit -- the limits are
    the mastery's own usage and `f2023b`'s, and a third here would be a
    budget nothing printed. `lint.py` names exactly this and the old
    `todo=` was hiding it.
    """
    me = c.me
    rolled: list[Any] = []

    def roll(ev: AttackRolled) -> None:
        if ev.attacker == me and not rolled:
            rolled.append(ev)

    def missed(ev: Miss) -> None:
        if not rolled or ev.attacker != me:
            return
        if getattr(ev, "result", None) is not getattr(rolled[0], "result", None):
            return
        if c.may("use the wand's card against the target", on=ev.target, who=me):
            c.use_power("f2023b", on=ev.target)

    c.watch(AttackRolled, roll, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(Miss, missed, until=When.ENCOUNTER, on=me, label=c.ref, waits=True)


@power("f2034", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("cf:wizard-arcanist-f0c1",))
def f2034(c: Cast) -> None:
    """Treats `f2023b` as an at-will wizard spell for one arcanist option.

    *"You treat `f2023b` as though it were an at-will wizard spell for the
    purposes of your `cf:wizard-arcanist-f0c1`."*

    **Written into the card it names, which is `#550`'s arrangement, and
    both old symbols are gone.** The first -- `cf:wizard-arcanist-f0c1` --
    said *"that option has a ref and no row"*; it has a row now, and its
    second printed option offers whichever of this caster's effects was
    laid by a wizard at-will spell. The second -- `c.counts_as(usage=)` --
    asked for a general facility making one row count as a different sort,
    and this sentence needs no such thing: it widens **one filter**, which
    is a list of refs that filter accepts.

    So `mage_ladder._a_wizard_at_will` takes an `also=` of refs a feat has
    made count, and `cf:wizard-arcanist-f0c1`'s body asks
    `c.feat("f2034")` for it. The literal lives in that body rather than
    in the filter so `lint.py` can see this pointer has a reader -- the
    `#553` guard, which caught the same mistake on
    `cf:wizard-bladesinger-f16` in this batch.

    The row stays declared as the pointer, as `#550` says a feat-side row
    does, and `audit.py` buckets `implemented_in=` as ELSEWHERE rather
    than firing it."""
