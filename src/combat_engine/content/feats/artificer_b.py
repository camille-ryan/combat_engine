"""Artificer feats.

`content/powers/artificer/level_0.py` holds the three rows the class's
infusion feature hands out, and most of this list rides on one of them.
The spec names them in prose only, so each is matched to its ref by
**mechanic** and nothing else: `p7635` is the one whose whole payload is
a +1 power bonus to AC, `p10187` the one that grants resistance to a
damage type the target picks, `p4128` the heal. Three rows in this batch
quote those numbers straight back -- f3037 the +1 power bonus to AC,
f2111 the resistance, f3024 and f3026 the heal -- which is what fixes
the match.

`docs/blocked.json`'s `cf:artificer-items` is **out of date** and this
file no longer rides on it: `Gear.worn` records the magic items a
creature wears, `Magic.powers` lists their rows and `ItemPowerUsed`
announces one firing, so `cf:artificer-f1` is written and the rows that
read an item's daily power (f3035) are written with it. Nothing here
carries `c.class_feature()` any more. What is genuinely left is the
allowance half of the other three features, which is granted and spent
inside a short rest -- `events.ShortRested`, which nothing emits.

The next commonest shape is the cash-in all three infusions print --
"the target can end the effect as a free action to ..." -- which
`level_0.py` still leaves out of the infusions themselves. `c.end_effect`
is the trade and its `None` is the guard: without it the ally would keep
the bonus *and* take the payout, which is the one reading of the clause
that is certainly wrong. Where the card gives **no moment** for the
trade, `c.give` hands the ally a one-shot with its own cost instead of
`c.endable`, which would need an `Effect` nothing reports.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.martial_leaders import BANKED_LABEL
from combat_engine.content.races.powers_c import breath_type
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    MINOR,
    PERSONAL,
    REF,
    SELF,
    WILL,
    ActionPointSpent,
    ActionType,
    AttackRolled,
    Cast,
    CheckDeclared,
    Condition,
    DamageApplied,
    DamageType,
    Gear,
    Healed,
    Hit,
    Keyword,
    Moved,
    PowerResolved,
    Powers,
    PowerUsed,
    SavingThrow,
    Size,
    Summoned,
    TempHP,
    Trigger,
    When,
    Window,
    power,
)
from combat_engine.engine.dsl import get
from combat_engine.engine.grid import distance

#: The heal.
HEAL_INFUSION = "p4128"
#: The +1 power bonus to AC.
AC_INFUSION = "p7635"
#: Resistance to a damage type the target chooses.
RESIST_INFUSION = "p10187"
INFUSIONS = (HEAL_INFUSION, AC_INFUSION, RESIST_INFUSION)
#: The two of the three that lay an effect with a duration. `p4128` is a
#: heal and resolves on the spot, so a rider printed as lasting "until the
#: effect ends" has nothing to hang on there.
WARDS = (AC_INFUSION, RESIST_INFUSION)



def _ladder(level: int) -> int:
    """The 5/10/15 resistance `p10187` pays, mirrored from its own body.

    Duplicated rather than imported because it is a private helper over
    there and one number either way is cheaper than a cross-file hook.
    """
    return 5 + 5 * (0 if level < 11 else (1 if level < 21 else 2))


def _used(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


def _used_infusion(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor == me and ev.power in INFUSIONS


def _used_ward(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor == me and ev.power in WARDS


def _familiar_active(c: Cast) -> int | None:
    """The familiar, if there is one and it is in its active mode.

    `c.familiar_active` now, which asks the whole printed question. This
    read `Companion.passive` by hand and was **one condition short**: a
    destroyed familiar keeps its `Companion` row, death does not touch
    `passive`, so the three rows below paid out on a corpse. Kept as a
    name rather than inlined because the rows read better for it. #620.
    """
    return c.familiar_active()


def _item_dailies(c: Cast, who: int) -> list[str]:
    """The **spent** daily rows of the magic items that creature wears.

    `Gear.worn` is every magic item on the creature and `Magic.powers`
    lists its own rows, so "a magic item's daily power" is a declared row
    of `DAILY` usage named by one of those slots. `docs/blocked.json`
    still records this as having no subject; it has had one since
    `Gear.worn` landed.
    """
    gear = c.world.get(who, Gear)
    if gear is None:
        return []
    spent = set(c.expended(on=who))
    out = []
    for magic in gear.worn.values():
        for ref in magic.powers:
            row = get(ref)
            if ref in spent and row is not None and row.usage is DAILY:
                out.append(ref)
    return out


# -- riders on a power the engine has ---------------------------------------


def _enchants_gear(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """Did the caster just use a class power whose Target line names gear?

    **This read `p.target.holding` and was False for every event in the
    game.** Measured over the whole registry: **exactly 1 row of 23,883
    populates `Target.holding`**, and it is `m3064a2` -- a monster ability,
    `cls=""`. So `bool(p.target.holding) and p.cls == "artificer"` could not
    both be true of anything, and `f1370` never fired once.

    The signal that does exist is the printed **Target line**, which four
    class rows carry -- `p7639`, `p7649`, `p7656`, `p7659`, reading "one
    weapon" or "one weapon or implement". That is what the card means by
    *"a power that targets a weapon or an implement"*.

    Matched on the label rather than on structure because there is no
    structure to match: `Target.holding` is populated by nothing the ETL
    builds, so it is a field waiting for a writer rather than a reader. Said
    here so the next person to find it does not take its emptiness for a
    content gap. #1412.
    """
    p = get(ev.power)
    if p is None or ev.actor != me or p.cls != "artificer":
        return False
    label = (getattr(p.target, "label", "") or "").lower()
    return "weapon" in label or "implement" in label


@power("f1370", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use an artificer power that targets a weapon or implement",
       on=Trigger(PowerUsed, _enchants_gear, "you enchant a weapon"))
def f1370(c: Cast) -> None:
    """"Targets a weapon or an implement" is the printed **Target line**,
    which `_enchants_gear` above matches and whose docstring records why
    the structural read it replaced was dead. A row that targets a weapon
    targets the creature holding it, so the bonus lands on whoever
    `PowerUsed.targets` names -- which is the wielder, and the wielder is
    who makes "the next attack roll with that weapon".

    **This said the signal was `Target.holding`, "which the engine writes
    as the wielder being the target".** Nothing writes that field:
    exactly 1 row of 23,883 populates it and it is a monster ability. The
    predicate was corrected and this sentence was left behind, which is
    the same staleness one layer up. `#1412`.

    "The next attack roll before the end of the encounter" is `once=True`
    on an encounter-long bonus, and the narrowing to that particular
    weapon collapses the way `f734`'s implement types do: a character
    carries one."""
    for who in c.trigger.targets:
        c.bonus("attack", 1, on=who, until=When.ENCOUNTER, once=True)


def _my_summoning(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    p = get(ev.ref)
    return (
        ev.actor == me
        and p is not None
        and p.cls == "artificer"
        and Keyword.SUMMONING in p.keywords
    )


@power("f1380", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you summon a creature with an artificer summoning power",
       on=Trigger(Summoned, _my_summoning, "you summon a creature"))
def f1380(c: Cast) -> None:
    """`Summoned.ref` is the *power's* ref, not the creature's -- `c.summon`
    passes `self.ref` -- so "an artificer summoning power" is readable
    here, which is what f677 could not ask of a standing modifier."""
    for defence in (AC, FORT, REF, WILL):
        c.bonus(defence, 2, on=c.trigger.summon, until=When.ENCOUNTER,
                kind="feat")


def _force_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    p = get(ev.power)
    return ev.attacker == me and p is not None and Keyword.FORCE in p.keywords


@power("f1382", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit an enemy with a force power",
       on=Trigger(Hit, _force_hit, "you hit with a force power", creature=True))
def f1382(c: Cast) -> None:
    """One ally, so the first adjacent one takes it and the row stops.
    A plain "+1 bonus to AC" with no type word, so untyped."""
    foe = c.trigger.target
    for friend in c.allies():
        if friend != c.me and c.adjacent_to(friend, foe):
            c.bonus(AC, 1, on=friend, until=When.EONT)
            return


@power("f1399", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1399(c: Cast) -> None:
    """Raises the level of item a ritual may make. Ritual only."""


@power("f1400", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1400(c: Cast) -> None:
    """Raises the level of alchemical item you can make between fights.
    The Special line swaps it for a bonus feat, which is chargen's."""


@power("f1404", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1404(c: Cast) -> None:
    """Extra hit points on every artificer healing power.

    The old marker read `Mods` not being consulted for healing as the
    wall. It is not one: `Healed` is a `Decision` announced with a
    mutable `amount` **before** the hit points go on, which is the seam
    "the target regains half the normal hit points" already uses.

    `Healed` naming no power is true and not a wall either. The heal
    happens inside the power's body, between its `PowerUsed` and its
    `PowerResolved`, so holding both ends says which row is healing --
    and "artificer healing power" is that row's `cls` and keyword.
    """
    me = c.me
    step = 2 + sum(c.level >= n for n in (6, 11, 16, 21, 26))
    open_: list[str] = []

    def opened(ev: PowerUsed) -> None:
        row = get(ev.power)
        if (ev.actor == me and row is not None and row.cls == "artificer"
                and Keyword.HEALING in row.keywords):
            open_.append(ev.power)

    def closed(ev: PowerResolved) -> None:
        if ev.actor == me and ev.power in open_:
            open_.remove(ev.power)

    def topped(ev: Healed) -> None:
        if open_ and ev.source == me and ev.amount > 0:
            ev.amount += step

    c.watch(PowerUsed, opened, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(PowerResolved, closed, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(Healed, topped, until=When.ENCOUNTER, on=me, label=c.ref,
            window=Window.BEFORE)


# -- the familiar chain, which hangs off f738 -------------------------------


@power("f1707", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1707(c: Cast) -> None:
    """The printed benefit is that `f1707b` replaces a utility power --
    a swap made when the character is built. On the board the whole of
    it is having the card, which `c.grant_row` says."""
    c.grant_row("f1707b", on=c.me, until=When.ENCOUNTER)


@power("f1707b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.ARCANE, Keyword.TELEPORTATION],
)
def f1707b(c: Cast) -> None:
    """The card of f1707: the familiar swells into a Small creature that
    can flank, then teleports home and goes passive when the effect ends.

    The Requirement was the hold and it is not one -- `Companion.passive`
    holds the state `c.familiar_mode` sets, so "must be in its active
    state" is asked in full before anything is laid.

    "When this effect ends" is the resize's own `on_end`, which is what
    makes the teleport and the passive mode part of the same effect
    rather than a second clock that could outlive it.

    **Written: hit points equal to your healing surge value.**
    `c.surge_value` always knew the number and nothing *set* a maximum to
    it -- `c.max_hp` raises one by a delta, which is every other card's
    sentence. `absolute=True` is this one's: *"with* hit points equal to"
    states the pool outright.

    The familiar arrives whole at that number rather than clamped to it,
    which is what *"with N hit points"* says, and gets its own maximum
    back when the effect ends -- clamped, because it may have been hurt
    while it wore the borrowed pool.

    **The surge value is the CASTER's**, not the familiar's: *"your
    healing surge value"*. `c.surge_value()` with no argument reads the
    caster -- it defaults there rather than to `c.target`, which its own
    docstring records paying for once -- and a familiar's own
    quarter-of-max would be a different and much smaller number.

    It is a **method**, so the bound one read as an `int` would have gone
    in as a truthy object and `max_hp` would have set the pool to
    something that is not a number. Caught before it landed; said here
    because `Health.surge_value` beside it really is a property and the
    two spellings sit one layer apart.
    """
    fam = _familiar_active(c)
    if fam is None:
        return
    grown = c.resize(Size.SMALL, on=fam, until=When.SONT)
    c.max_hp(c.surge_value(), on=fam, until=When.SONT, absolute=True)
    c.can_flank(on=fam, until=When.SONT)
    c.cannot_attack(on=fam, until=When.SONT)
    if grown is None:
        return

    def home() -> None:
        c.teleport(0, who=fam, to=c.here, share=True)
        c.familiar_mode("passive", of=c.me)

    grown.on_end.append(home)


@power("f1708", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1708(c: Cast) -> None:
    """Twenty squares more leash while the familiar is active.

    Re-aimed twice. The mode is held (`Companion.passive`), and the thing
    the feat relaxes is a **printed default**: a familiar may not get more
    than 20 squares from its owner. So the feat's radius is 40, and
    `c.leash` is what holds it.

    **"While in active mode" needs no gate.** A passive familiar is off the
    board with no `Position` at all, and a leash is only ever read by
    `movement.reachable` deciding where a creature may walk. A radius laid
    on a stowed familiar restricts nothing, and the moment it comes back
    out the restriction is the right one -- which is better than watching
    for a mode switch that emits no event.

    The 20-square default itself is not laid here. It belongs to whatever
    puts a familiar into active mode, not to one feat that widens it; this
    row would be wrong to make its own radius the only one in the game.
    """
    pet = c.familiar()
    if pet is None:
        return
    c.leash(20 + 20, to=c.me, on=pet, until=When.ENCOUNTER)


@power("f1709", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1709(c: Cast) -> None:
    """Same shape as f1707: the swap is chargen's, the card is the row."""
    c.grant_row("f1709b", on=c.me, until=When.ENCOUNTER)


#: The three cards `cf:artificer-f2` offers, by the refs they are declared
#: under. The feature's own sub-option refs -- `cf:artificer-f2c0`, `c1`,
#: `c2` -- are aliases of exactly these through
#: `class_feature.duplicate_of`, which is how `f1709b` stopped being
#: blocked: the rows were written and the note was reading the wrong
#: identity. #1447, #1450.
_INFUSIONS = ("p4128", "p7635", "p10187")


@power("f1709b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.ARCANE])
def f1709b(c: Cast) -> None:
    """Fires an infusion from the familiar's square instead of your own.

    *"You use `cf:artificer-f2`, but your familiar is the origin square
    for the effect."*

    **Written, and both halves of the old marker were wrong.** It read
    `c.use_power(origin=)` across three re-pointings, and the last note
    said the forward *"was built, found to have no caller, and reverted"*
    because the three infusion cards were undeclared. Two corrections:

    * **They are declared.** `cf:artificer-f2c0`, `c1` and `c2` each
      carry `class_feature.duplicate_of` pointing at a declared,
      unmarked power row -- `p4128`, `p7635`, `p10187`. They are the
      other half of one printed card's identity, which is the
      relationship `#1447` is about.
    * **The forward would not have helped.** Measured rather than
      argued, because this is the part three passes believed:

          dsl.candidates, close burst 5, allies 9 and 10 squares off
            no lender               -> [caster]
            origin=familiar         -> [caster]
            c.cast_from(familiar)   -> [caster]
            c.cast_from(burst=True) -> [the two allies]

      `dsl.use` honours an `origin` square only for `area_burst` and
      `close_blast`; `area_of` builds a `close_burst` from `origins()`
      instead. All three infusions are Close burst 5, so the parameter
      the marker named is inert for every row that wanted it.

    What moves a close burst is a `CASTS_FROM` lender carrying the
    **`burst`** word, which is a sixth range kind added for `blast`'s
    reason exactly -- `i2339p1`'s borrow was *"laid, stored and never
    consulted"* before `blast` existed, and this was the same bug one
    kind over. `#1450`.

    **`rows=` and `once=`, so the borrow is as narrow as the card.**
    Without the first it would move the origin of every ranged and area
    attack the artificer makes in the window; without the second it
    would outlast the one use the card buys. `until=When.EONT` is the
    backstop for a use that never happens.

    **`cast_from` and emphatically not `who=familiar`.** The card moves
    one burst's *centre*; making the familiar the caster would roll the
    borrowed row off the familiar's ability modifiers, and these three
    are a heal, a defence bonus and a resistance -- every number would
    come out wrong. The old note had this right and it is kept.

    **The feature is a menu, so the row asks.** `cf:artificer-f2` is the
    parent, a build-option gate with `reach=Personal, target=None`; what
    a character uses is one of the three cards. Only the ones this
    character holds are offered, and a character holding one is not
    asked.
    """
    from combat_engine.engine.components import Position, Powers

    pal = c.familiar_active()
    if pal is None:
        return
    # **`Position`, not `grid.squares_of`.** `c.call_companion` gives a
    # familiar a `Position` without placing it in the grid index, so the
    # index answers an empty set for a familiar plainly on the board --
    # measured, and the first draft returned early on a correctly staged
    # one. The printed line says "the origin square", which is the field
    # `Position` holds.
    if c.world.get(pal, Position) is None:
        return
    # **The caster's own list, not `c.knows`.** That one answers "who on
    # the board has this row" and would find an infusion on an ally's
    # sheet, so a character who took none of the three would fire a
    # stranger's card.
    mine = c.world.get(c.me, Powers)
    held = [ref for ref in _INFUSIONS
            if mine is not None and ref in mine.all]
    if not held:
        return
    pick = held[0] if len(held) == 1 else c.choose(
        held, f"{c.ref}: which infusion to fire from the familiar")
    if not pick:
        return
    # Laid before the use, because `dsl.candidates` consults the borrow
    # while it is deciding what the burst may reach.
    c.cast_from(pal, burst=True, rows=(pick,), once=True, until=When.EONT)
    c.use_power(pick)

@power("f1710", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1710(c: Cast) -> None:
    """Both halves are plain numbers on the familiar, and `c.familiar`
    finds it whichever mode it is in -- no state question to answer."""
    fam = c.familiar()
    if fam is None:
        return
    c.bonus("speed", 2, on=fam, until=When.ENCOUNTER, kind="feat")
    c.bonus(AC, 1, on=fam, until=When.ENCOUNTER, kind="feat")


# -- what counts as an implement --------------------------------------------


@power("f2109", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2109(c: Cast) -> None:
    """`c.as_implement` rewrites the group of what is in hand, so the
    printed weapon group is asked first: without the guard this would
    turn a mace into an implement for an artificer who took the feat and
    carries something else."""
    if c.wielding("crossbow"):
        c.as_implement(on=c.me)


@power("f3025", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3025(c: Cast) -> None:
    """The same row for the other ranged group."""
    if c.wielding("bow"):
        c.as_implement(on=c.me)


# -- riders on the infusion that grants resistance --------------------------


@power("f2111", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2111(c: Cast) -> None:
    """Two more points of the resistance p10187 grants.

    The type is chosen inside that body and the number is a literal
    there, which the old marker read as a wall. Neither has to be
    guessed: `c.resistances` reports what a creature resists, and
    `PowerResolved` is the moment **after** the infusion has laid its
    own -- so the type is whichever one went up, and the amount is what
    it went up to. `c.resist` takes the highest rather than adding, so
    two points more of the same type replaces it instead of stacking.
    """
    me = c.me
    before: dict[int, dict[DamageType, int]] = {}

    def opened(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power != RESIST_INFUSION:
            return
        before.clear()
        for who in ev.targets:
            before[who] = dict(c.resistances(on=who))

    def closed(ev: PowerResolved) -> None:
        if ev.actor != me or ev.power != RESIST_INFUSION:
            return
        for who, was in before.items():
            for dtype, now in c.resistances(on=who).items():
                if now > was.get(dtype, 0):
                    c.resist(now + 2, dtype, until=When.ENCOUNTER, on=who)
        before.clear()

    c.watch(PowerUsed, opened, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(PowerResolved, closed, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f3023", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p10187",
       on=Trigger(PowerUsed, _used(RESIST_INFUSION), "you use that infusion"))
def f3023(c: Cast) -> None:
    """A second resistance beside the one the power grants, "equal to the
    resistance ordinarily granted" -- so the same ladder, read off level.

    The saving-throw clause trades the infusion away for a 1d6 on the
    roll. `SavingThrow` is announced before it is acted on and `saved` is
    read back, so the extra die is applied there rather than by rolling
    again. Offered only on a save that is failing: adding to one that has
    already succeeded spends the infusion for nothing, and the printed
    "can" is a choice rather than a reflex.
    """
    for who in c.trigger.targets:
        c.resist(_ladder(c.level), DamageType.RADIANT,
                 until=When.ENCOUNTER, on=who)

        def steady(ev: SavingThrow, who: int = who) -> None:
            if ev.actor != who or ev.saved:
                return
            if not c.may("spend the infusion for 1d6", who=who, default=False):
                return
            if c.end_effect(on=who, against=RESIST_INFUSION) is None:
                return
            ev.saved = ev.natural + ev.bonus + c.roll("1d6") >= 10

        c.watch(SavingThrow, steady, until=When.ENCOUNTER,
                window=Window.BEFORE)


@power("f3033", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3033(c: Cast) -> None:
    """An ally trades the infusion in for 1d8 on a melee hit.

    The printed moment is the hit, so this is a watch rather than a
    granted free action, and the trade is `c.end_effect` -- its `None`
    is the ally not being under either infusion, which is what stops the
    1d8 being free on every melee hit for the rest of the fight.

    Melee is read off the row that made the hit: the damage context
    carries no reach and `Hit` carries no branch."""
    me = c.me

    def cash_in(ev: Hit) -> None:
        if ev.attacker == me or ev.attacker not in c.allies():
            return
        p = get(ev.power)
        if p is None or p.reach.kind != "melee":
            return
        if not c.may("spend the infusion for 1d8", who=ev.attacker,
                     default=False):
            return
        for infusion in (AC_INFUSION, RESIST_INFUSION):
            if c.end_effect(on=ev.attacker, against=infusion) is not None:
                c.damage("1d8", on=ev.target, hit=ev)
                return

    c.watch(Hit, cash_in, until=When.ENCOUNTER, on=me)


@power("f3034", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3034(c: Cast) -> None:
    """The card prints no moment for this trade: the ally may take it as
    a free action whenever it likes.

    Written the other way round from the old marker. `c.endable` wants
    the `Effect` object and nothing hands one over -- but it is not the
    only route to a free action somebody else spends. `c.give` puts a
    one-shot in the ally's hands with its own cost, `actions.legal`
    offers it to whoever is carrying it, and the payout closes over this
    caster. The trade itself is `c.end_effect`, whose `None` is the ally
    not being under either infusion after all, so the benefit cannot be
    taken twice or taken for free.

    The gate on p2482 is asked when the one-shot is **spent** rather
    than when it is handed over, which is where the card asks it.
    """
    me = c.me

    def trade(spender: int) -> None:
        if "p2482" in c.expended(on=me):
            return
        for infusion in (AC_INFUSION, RESIST_INFUSION):
            if c.end_effect(on=spender, against=infusion) is not None:
                c.insubstantial(on=spender, until=When.SOTNT)
                return

    def offered(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power not in (AC_INFUSION, RESIST_INFUSION):
            return
        for who in ev.targets:
            if who != me:
                c.give(fn=trade, on=who, uses=1, cost=ActionType.FREE)

    c.watch(PowerUsed, offered, until=When.ENCOUNTER, on=me, label=c.ref)


def _melee_landing(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """A melee attack that is about to be a hit, on somebody else.

    Read off the live `AttackResult` the event carries: the outcome is
    recomputed **after** `AttackRolled` is announced, so what the result
    says here is provisional and what a listener changes is what lands.
    """
    row = get(ev.power)
    result = getattr(ev, "result", None)
    return (
        ev.attacker != me
        and result is not None
        and result.hit
        and row is not None
        and row.reach is not None
        and row.reach.kind == "melee"
    )


@power("f3038", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an ally under one of your infusions is hit by a melee attack",
       on=Trigger(AttackRolled, _melee_landing, "a melee attack would hit"))
def f3038(c: Cast) -> None:
    """The old marker was stale in both halves. `c.reroll_attack` does
    not reroll "the caster's own" attack -- it reads the roll off
    `c.trigger` and changes whichever attack that is, so it needs no
    `on=`; and the roll is still open, because `resolve.attack` announces
    `AttackRolled` and then recomputes hit, critical and defence from the
    result afterwards. That window is the printed interrupt.

    So the moment is `AttackRolled` rather than `Hit`: by the time a hit
    is announced the damage rider has nothing left to undo. The trade is
    `c.end_effect`, and its `None` is the ally not being under either
    infusion, which is what keeps the reroll from being free.
    """
    ev = c.trigger
    who = ev.target
    if who == c.me or who not in c.allies():
        return
    for infusion in (AC_INFUSION, RESIST_INFUSION):
        if who not in c.suffering(infusion, include_self=True):
            continue
        if not c.may("end the infusion to force a reroll", who=who,
                     default=False):
            return
        if c.end_effect(on=who, against=infusion) is not None:
            c.reroll_attack()
        return


# -- riders on the infusion that heals --------------------------------------


@power("f3024", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p4128",
       on=Trigger(PowerUsed, _used(HEAL_INFUSION), "you use that infusion"))
def f3024(c: Cast) -> None:
    """A free saving throw on top of the heal. `PowerUsed` fires before
    the body, which does not matter here: the save is against something
    already standing."""
    for who in c.trigger.targets:
        c.save(on=who)


@power("f3026", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p4128",
       on=Trigger(PowerUsed, _used(HEAL_INFUSION), "you use that infusion"))
def f3026(c: Cast) -> None:
    """The damage context carries `charge`, so the gate is readable on the
    thin side. A plain "+2 bonus to damage rolls", so untyped."""
    step = 2 + (c.level >= 11) + (c.level >= 21)
    for who in c.trigger.targets:
        c.bonus("damage", step, on=who, until=When.EONT,
                when=lambda ctx: bool(ctx.get("charge")))


# -- riders on any infusion -------------------------------------------------


@power("f3027", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use an infusion",
       on=Trigger(PowerUsed, _used_infusion, "you use an infusion"))
def f3027(c: Cast) -> None:
    """A saving throw only for a target actually carrying one of the two
    named conditions, so the row does nothing to anybody else.

    **Which effect the save is rolled against is said now, and the old
    marker's reading of `against=` stopped being true.** It matched only a
    fragment of the effect's *label* -- which is the laying row's ref, so
    a condition word could never match one -- and it matches a condition
    **by name** as well since `#1408`: `Condition` is a `str` enum, so
    `.value` is the printed word, which is the spelling `items/alchemical`,
    `powers/seeker/level_6` and `powers/themes/batch_g` already pass. So
    a target carrying both a daze and a burn no longer risks shaking off
    the burn.

    The card offers *"a dazed or dominated condition"*, so a target
    carrying both is asked which -- the target's own choice, since it is
    the one making the throw.

    **`AT_WILL`, which un-marking the row exposed.** `lint.py` skips this
    header check on an unfinished row, so the `ENCOUNTER` this carried was
    hidden behind the old marker: a *declared* trigger is not armed by
    `turns.arm_traits`, so an encounter usage would spend on the first
    firing, and the card prints no such limit -- the infusion it answers
    is where the per-day limit lives.

    One honest gap, and it is a layer below this row: `c.dominate` files
    `Relation.DOMINATED_BY` and no `conditions=` at all -- `IMPLIES`
    mirrors the condition into the count rather than onto the effect -- so
    `against="dominated"` cannot see a domination laid that way. Eight
    content rows lay one with that verb against 93 through
    `c.condition(Condition.DOMINATED, ...)`, which this does see.
    """
    for who in c.trigger.targets:
        carried = [
            word.value
            for word in (Condition.DAZED, Condition.DOMINATED)
            if c.is_(word, on=who)
        ]
        if not carried:
            continue
        picked = (
            carried[0] if len(carried) == 1
            else c.choose(carried, "which condition to shake off", who=who)
        )
        if picked:
            c.save(on=who, against=picked)


#: The nine legs this card prints, in the order the race offers them, by
#: the racial power `RaceLine.granted` deals for each -- which **is** the
#: whole record of the choice, and is what `rt:r33-t0` forks on. Seven of
#: the nine are a resistance; `p1767` and `p1770` are the saving-throw
#: pair and are branched on by name below. The race has four more legs and
#: this card prints none of them.
_WARD_LEGS = ("p1766", "p1767", "p1769", "p1770", "p1828",
              "p10043", "p10044", "p10045", "p10046")
_WARD_RESIST = {
    "p1766": DamageType.FIRE,
    "p1769": DamageType.LIGHTNING,
    "p1828": DamageType.COLD,
    "p10043": DamageType.ACID,
    "p10044": DamageType.FIRE,
    "p10045": DamageType.POISON,
    "p10046": DamageType.PSYCHIC,
}


def _ongoing_save(ctx: dict[str, Any]) -> bool:
    """A save context's "against ongoing damage".

    The same gate `features/racial.py` builds for the race's own legs,
    duplicated for the reason `_ladder` above is: it is private over
    there, and one predicate either way is cheaper than a cross-file hook.
    """
    return bool(ctx.get("ongoing"))


@power("f3032", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p7635 or p10187",
       on=Trigger(PowerUsed, _used_ward, "you use one of those infusions"))
def f3032(c: Cast) -> None:
    """Nine legs, one per racial manifestation, seven of them a
    resistance and two a saving-throw bonus.

    The old marker said a race printing a choice has nowhere to record
    one. It has: the choice **is** which of the race's thirteen racial
    powers `RaceLine.granted` dealt, and `rt:r33-t0` already forks on
    exactly that. So no new chargen field was needed.

    The read is `Powers.all` and deliberately **not** `c.knows`, which
    answers who *on the board* holds a row -- true for an artificer
    standing next to somebody else's manifestation, and so the wrong
    question here. `rt:r33-t0`'s own helper says why.

    Only the two infusions that lay a lasting effect can carry this, and
    both lay theirs `until=When.ENCOUNTER` -- so the rider ends with them
    rather than approximating the printed "until that effect ends".
    """
    known = c.world.get(c.me, Powers)
    held = known.all if known is not None else ()
    taken = next((ref for ref in _WARD_LEGS if ref in held), "")
    if not taken:
        return
    for who in c.trigger.targets:
        if taken in _WARD_RESIST:
            c.resist(_ladder(c.level), _WARD_RESIST[taken],
                     until=When.ENCOUNTER, on=who)
        elif taken == "p1767":
            c.bonus("save", 1, until=When.ENCOUNTER, on=who)
        else:
            c.bonus("save", 2, until=When.ENCOUNTER, on=who,
                    when=_ongoing_save)


def _wields_infusion(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.actor == me and ev.power == "p8278"


@power("f3042", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3042(c: Cast) -> None:
    """"An ally benefiting from" one of two named infusions, which needs
    a list nothing keeps -- so the row keeps its own, filled from
    `PowerUsed.targets` as the infusions go out.

    A trait rather than a declared trigger because it has to be watching
    before the racial power fires. The die is necrotic and carries its
    own type.
    """
    me = c.me
    warded: list[int] = []

    def noted(ev: PowerUsed) -> None:
        if ev.actor == me and ev.power in (AC_INFUSION, RESIST_INFUSION):
            warded.extend(w for w in ev.targets if w != me and w not in warded)

    def paid(ev: PowerUsed) -> None:
        if not _wields_infusion(c.world, me, ev):
            return
        for who in warded:
            c.bonus("damage", 0, dice="1d6", on=who, until=When.EONT,
                    once=True, dtype=DamageType.NECROTIC)
            return

    c.watch(PowerUsed, noted, until=When.ENCOUNTER, on=me, label="f3042")
    c.watch(PowerUsed, paid, until=When.ENCOUNTER, on=me, label="f3042")


# -- the rest of the racial batch -------------------------------------------


@power("f3028", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3028(c: Cast) -> None:
    """Two printed clauses, one of them standing, so this is a trait with
    two watchers rather than a declared trigger -- a row with `on=` runs
    only when that event fires, and the substitution has to be in place
    before the racial power rolls anything.

    "Grants combat advantage to all attackers" is `to="team"`, which is
    you and your side -- everyone who will attack it in practice.
    Advantage is read off the blow rather than asked again, because a
    one-shot grant has been spent by then.

    The arcana-for-bluff half is `c.substitute_check`, answering
    `CheckDeclared` -- the moment before the d20, so the modifier follows
    the swap without this row having to reason about which window it is
    heard in. It was a hand-rolled `ev.skill = "arcana"` on a `SkillCheck`
    with an explicit `Window.BEFORE`: correct, and announcing nothing, so
    the substitution half was never creditable. #1212.

    It is narrowed to a check made inside p7546 by holding that power's two
    ends, the way f1404 holds a heal's. `CheckDeclared` fires inside the
    same span as the `SkillCheck` did -- `PowerUsed` before the body that
    rolls, `PowerResolved` after it -- so the latch is unaffected by the
    move.
    """
    me = c.me
    inside: list[str] = []

    def hit(ev: Hit) -> None:
        if ev.attacker != me:
            return
        row = get(ev.power)
        if row is None or row.cls != "artificer" or row.reach is None:
            return
        if row.reach.kind != "melee" or not c.had_advantage(ev):
            return
        c.grants_advantage(on=ev.target, until=When.SONT, to="team")

    def opened(ev: PowerUsed) -> None:
        if ev.actor == me and ev.power == "p7546":
            inside.append(ev.power)

    def closed(ev: PowerResolved) -> None:
        if ev.actor == me and ev.power in inside:
            inside.remove(ev.power)

    def instead(ev: CheckDeclared) -> None:
        if inside and ev.actor == me and ev.skill == "bluff":
            c.substitute_check("arcana", ev=ev)

    c.watch(Hit, hit, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(PowerUsed, opened, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(PowerResolved, closed, until=When.ENCOUNTER, on=me, label=c.ref)
    c.watch(CheckDeclared, instead, until=When.ENCOUNTER, on=me,
            label=c.ref)


@power("f3035", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3035(c: Cast) -> None:
    """Spending an action point also hands an adjacent ally back a magic
    item's daily power.

    "Nothing asks a creature which of its rows that is" was true when
    this was marked and is not now: `Gear.worn` records the items and
    `Magic.powers` their rows, so `_item_dailies` is the list, and the
    ally picks which. One ally and one row, so the loop stops on the
    first hand-back that took.

    **The second sentence lands now.** "This counts as a use of
    cf:artificer-f0s1 for the purpose of determining the number of times
    per day an item can be recharged" is two allowances, and the card means
    the *item's*: that feature limits one item to one recharge a day, and
    this feat is another way to take it. So the item's own per-day count is
    spent and the empowerment pool is **not** -- "counts as a use of
    cf:artificer-f0s1" is about what the item has had done to it, not about
    the day's budget, and the trigger here is an action point rather than a
    rest.

    Spent **before** the hand-back, so an item already recharged today is
    skipped and the loop goes on to the next ally -- `continue`, not
    `return`. Written the other way first, which would have let one
    exhausted item stop the feat for the whole party.
    """
    me = c.me

    def spent(ev: ActionPointSpent) -> None:
        if ev.actor != me:
            return
        for who in c.within(1, of=me, side="ally"):
            rows = _item_dailies(c, who)
            if not rows:
                continue
            pick = c.choose(rows, "item daily power to hand back")
            if pick is None:
                continue
            if not c.spend_per_day(pick, 1):
                continue
            if c.restore_use(pick, on=who):
                return

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f3037", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p7635 with p2475 unspent",
       on=Trigger(PowerUsed, _used(AC_INFUSION), "you use that infusion"))
def f3037(c: Cast) -> None:
    """"In place of the +1 power bonus to AC" needs no subtraction: the
    infusion lays that bonus itself a moment later, and the other three
    defences laid here bring it to +1 across the board. Same `kind`, so
    a second copy of the AC one could not double it either way."""
    if "p2475" in c.expended(on=c.me):
        return
    for who in c.trigger.targets:
        for defence in (FORT, REF, WILL):
            c.bonus(defence, 1, on=who, until=When.ENCOUNTER, kind="power")


def _hurt(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.amount > 0 and ev.target != ev.source


@power("f3041", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you or an ally under p10187 takes damage",
       on=Trigger(DamageApplied, _hurt, "somebody takes damage"))
def f3041(c: Cast) -> None:
    """Widens the trigger of a racial power to an ally taking damage, and
    makes both of you invisible when it goes off that way.

    The old marker said the infusion arrives as a name with no ref. It
    does not have to: this file matches the three infusions to their refs
    by mechanic, and f2111's own card quotes the resistance that `p10187`
    grants. So "affected by your <that infusion>" is
    `c.suffering(p10187)`, which is the gate the row was missing.

    "Until you attack" is not a duration the engine holds, so it is
    written as what it is -- the clock plus a watcher that ends the
    effect on that creature's first attack roll.
    """
    ev = c.trigger
    who = ev.target
    warded = c.suffering(RESIST_INFUSION, include_self=True)
    if who != c.me and who not in warded:
        return
    if who == c.me and c.me not in warded:
        return
    if not c.use_power("p377"):
        return
    if who == c.me:
        return
    for one in (c.me, who):
        unseen = c.invisible(on=one, until=When.EONT)
        if unseen is None:
            continue

        def swung(rolled: AttackRolled, one: int = one,
                  unseen: Any = unseen) -> None:
            if rolled.attacker == one and not unseen.ended:
                c.world.effects.end(unseen, "attacked")

        c.watch(AttackRolled, swung, until=When.EONT, on=one, label=c.ref)


@power("f3043", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3043(c: Cast) -> None:
    """"An equal number of squares" is the distance the racial teleport
    actually covered, which only `Moved` knows -- it carries `from_` and
    `to` and the `kind_` that says it was a teleport.

    `PowerUsed` arms it so that only *that* power's teleport pays out;
    on its own, `Moved` would fire for every teleport the artificer
    makes. The summons are kept in a list of the row's own, because
    `Summoned.ref` is readable when it happens and nothing keeps it
    afterwards.
    """
    me = c.me
    mine: list[int] = []
    armed: list[bool] = []

    def made(ev: Summoned) -> None:
        if _my_summoning(c.world, me, ev):
            mine.append(ev.summon)

    def declared(ev: PowerUsed) -> None:
        if ev.actor == me and ev.power == "p1449":
            armed.append(True)

    def stepped(ev: Moved) -> None:
        if not armed or ev.actor != me:
            return
        if getattr(ev, "kind_", "") != "teleport":
            return
        armed.clear()
        gap = distance(ev.from_, ev.to)
        for who in mine:
            c.teleport(gap, who=who)

    c.watch(Summoned, made, until=When.ENCOUNTER, on=me, label="f3043")
    c.watch(PowerUsed, declared, until=When.ENCOUNTER, on=me, label="f3043")
    c.watch(Moved, stepped, until=When.ENCOUNTER, on=me, label="f3043")


# -- riders on the feature that pays an ally temporary hit points -----------


def _paid_an_ally(c: Cast, ev: TempHP) -> int | None:
    """The ally `cf:artificer-f1` has just handed temporary hit points to.

    That feature is the artificer's one route from itself to an ally's
    temporary hit points -- it watches `ItemPowerUsed` and pays the ally
    that used the item -- so source, side and "not me" is the printed
    sentence rather than an approximation of it. `TempHP` names no row,
    which is the one thing this cannot ask.
    """
    # **A grant the standing pool swallowed is not a GAIN**, and all
    # four of these cards say *"when an ally **gains** temporary hit
    # points"*. `resolve.temp_hp` announces every grant now -- it used
    # to return in silence when the new pool was no bigger, which left
    # `f3781`'s bard virtue paying nothing at all -- so the four rows
    # whose trigger is the gain read the flag and the ones whose trigger
    # is the *granting* (`f470`, `i2466x1`) do not.
    if getattr(ev, "swallowed", False):
        return None
    if ev.source != c.me or ev.target == c.me:
        return None
    return ev.target if ev.target in c.allies() else None


@power("f3030", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3030(c: Cast) -> None:
    """A trait armed once, watching the feature pay out.

    Untyped: the card prints no word in front of "bonus". "Until the
    start of his or her next turn" is `When.SOTNT` held on the ally, so
    the window is the ally's turn and not the artificer's.
    """
    def paid(ev: TempHP) -> None:
        who = _paid_an_ally(c, ev)
        if who is None:
            return
        for defence in (AC, FORT, REF, WILL):
            c.bonus(defence, 2, on=who, until=When.SOTNT)

    c.watch(TempHP, paid, until=When.ENCOUNTER, on=c.me, label="f3030")


@power("f3031", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3031(c: Cast) -> None:
    """The payout is the artificer's, not the ally's: `c.resist` follows
    the caster already, and `on=c.me` says so anyway."""
    def paid(ev: TempHP) -> None:
        if _paid_an_ally(c, ev) is not None:
            c.resist(2, on=c.me, until=When.EONT)

    c.watch(TempHP, paid, until=When.ENCOUNTER, on=c.me, label="f3031")


@power("f3039", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3039(c: Cast) -> None:
    """"As a free action" is the ally's to spend and nothing bills it, so
    the step is simply taken -- `c.shift` takes `who`, not `on`."""
    def paid(ev: TempHP) -> None:
        who = _paid_an_ally(c, ev)
        if who is not None:
            c.shift(1, who=who)

    c.watch(TempHP, paid, until=When.ENCOUNTER, on=c.me, label="f3039")


@power("f3040", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3040(c: Cast) -> None:
    """The bonus rides on the **ally**, not on the artificer, and it is
    fire: a creature that resists fire shrugs those points off and takes
    the rest of the ally's blow.
    """
    def paid(ev: TempHP) -> None:
        who = _paid_an_ally(c, ev)
        if who is None or c.cha_mod <= 0:
            return
        c.bonus("damage", c.cha_mod, on=who, until=When.EOTNT,
                dtype=DamageType.FIRE)

    c.watch(TempHP, paid, until=When.ENCOUNTER, on=c.me, label="f3040")


# -- the four that ride on the charge banked in a weapon --------------------
#
# **Three of the four are written and the fourth is inert on a moment that
# does not occur** -- see `f3036` below. The `BANKED` symbol they shared is
# gone with them: it named "nothing announces a short rest", which stopped
# being true, and then `c.empower(on=ally)` replaced it, which stopped being
# true in #679. Four separate blockers landed over the three issues and the
# group's own docstring was the last thing describing any of them.

#: What `cf:artificer-f0s0` banks, printed on its card as +2. A constant
#: because `f2110` doubles it and two rows writing `2` would drift.
_BANKED_BONUS = 2

#: The option that banks the reservoir. Named once here because three rows
#: in this file compare an event's `by` against it.
EMPOWER_RESERVOIR = "cf:artificer-f0s0"

#: The key `f2110` adds to and `cf:artificer-f0s0` reads. A modifier rather
#: than an override, so a second feat touching the same number would add
#: rather than overwrite -- which is what `Mods.total` is for.
#: Must match `features.martial_leaders.BANKED_CHARGE_KEY`.
_BANKED_KEY = "artificer:banked-charge"


#: `cf:artificer-f0` is a declared row, so this is not a naming gap -- the
#: +2 it banks is the thing nothing lays, which is what its own sub-option
#: waits on too.
@power("f2110", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2110(c: Cast) -> None:
    """Doubles the attack bonus `cf:artificer-f0s0` banks in a weapon.

    **Written long before its three siblings, and for a reason worth
    keeping.** They all asked *who carries the charge*, which was narrower
    than the cards until #679; this one only changes how big the bonus is,
    and the artificer carrying its own charge was enough for that. The
    `_banked` helper that grouped the other three is gone -- two of them
    are written and `f3036` is inert on a moment that does not occur.

    A modifier on a named key, which `cf:artificer-f0s0` reads when it
    spends the charge. **Not `c.change_dice`**: that store holds dice
    strings and the banked bonus is a plain number, so putting "4" in it
    would be a misuse that happened to work.

    "Doubles" is written as `+_BANKED_BONUS` on top of the printed one
    rather than as a 4, so the two stay in step if the card's number is ever
    read off the page instead of written here.
    """
    c.bonus(_BANKED_KEY, _BANKED_BONUS, on=c.me, until=When.ENCOUNTER,
            kind="untyped")


@power("f3036", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3036(c: Cast) -> None:
    """"A creature wielding an implement or weapon benefiting from
    cf:artificer-f0s0 gains a +2 power bonus to initiative checks."

    **Inert, and the reason is a circumstance rather than a missing
    facility** -- which is the distinction #691 was about. Four of this
    family's five blockers landed in #679: the charge is banked at a rest
    (`events.ShortRested`), a landed roll can be added to (`c.boost_roll`,
    #495) and says so (`events.Boosted`), the reservoir can be banked in
    somebody else's hand, and the hold that is one carries `BANKED_LABEL`
    so a row can ask who holds it. Its three siblings are written.

    What this one needs is **a moment that does not occur**. An initiative
    check happens once, at the top of a fight, and the reservoir is banked
    at a rest -- which in this engine is an event *inside* an encounter,
    after initiative is settled. So the wielder is never carrying a charge
    at the one instant the bonus could apply, whoever the wielder is. The
    card's benefit is really about the fight *after* the rest, and
    `chargen` says persistence does not exist.

    Not a gap in `c.initiative`, which does exist and moves a creature in
    the order -- that would be a different sentence, and `m790a5` waits on
    a different member of it again. `RaceLine.initiative`'s own note is the
    same shape from the other side: a race's +2 is laid in `spawn` because
    a trait armed after the roll cannot reach it.

    `out_of_combat=True` rather than a symbol, so `audit.py`'s AWAKE gate
    (#633) goes red the day this row does anything -- which is what the
    claim above should be checked by."""



@power("f3029", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3029(c: Cast) -> None:
    """"When an ally hits with an attack benefiting from your
    cf:artificer-f0s0 class feature, one enemy adjacent to that ally takes
    damage equal to your Constitution modifier of a damage type matching
    the type you chose for your p1448 power."

    **Written**, and `f3046` three files over is the shape: `events.Boosted`
    is what "benefiting from" reads, `by` is the ref that paid so another
    row's boost is ignored, and `kind` tells a boosted attack from a boosted
    save -- the same feature pays for both.

    **The damage hangs on the `Hit` that follows, not on the `Boosted`.**
    The boost lands on a roll and the card pays out on a hit, which are two
    moments, and a roll boosted into a miss must pay nothing.

    *An ally*, so a boost the artificer spent on its own attack pays
    nothing. That half could not be reached at all until #679: the feature
    banked every charge in the artificer's own weapon, so the only creature
    this could ever have fired for was the one it excludes.

    **One enemy adjacent to that ally, chosen.** The card says "one", and
    an ally with two enemies beside it is the common case, so a real choice
    rather than the first by entity id. Nothing happens when nobody is
    adjacent -- which is the printed reading and not a shortfall.

    The damage type is read the way `p1448` reads its own, which is what
    keeps the two from disagreeing: `breath_type`, and untyped for a
    character who never bound one.

    **The reading moved, and the sentence above it used to name the wrong
    store.** The breath's chosen type is `option:p1448:<type>`, read with
    `c.chosen_option`; `c.element` reads `element:<type>`, written from
    `leg.element` on 5 of 107 build legs and **never from a race**. So
    this asked a question that is `None` for every `r1` character who is not
    also an elemental sorcerer. `#1325` repointed `p1448` itself and
    `breath_type` is where that reading now lives. `#1630`.
    """
    from combat_engine.engine.events import Boosted

    me = c.me

    def boosted(ev: Any) -> None:
        if getattr(ev, "by", "") != EMPOWER_RESERVOIR:
            return
        if getattr(ev, "roll_kind", "") != "attack":
            return

        # That very attack: a boosted miss pays nothing, and nor does the next hit. #2685
        blow = getattr(ev, "result", None)
        mate = ev.rolled_by
        if mate == me or mate not in c.allies():
            return

        def landed(hit: Any) -> None:
            if hit.result is not blow:
                return
            beside = [e for e in c.enemies() if c.adjacent_to(mate, e)]
            victim = c.choose(beside, f"{c.ref}: which enemy beside the ally")
            if victim is None:
                return
            # `c.flat`, not `c.damage`: the card's amount is a modifier and
            # no dice, and this is a rider on somebody else's blow rather
            # than a blow of its own.
            c.flat(c.con_mod,
                   dtype=breath_type(c, on=me) or DamageType.UNTYPED,
                   on=victim)

        c.watch(Hit, landed, until=When.EOT, once=True)

    c.watch(Boosted, boosted, until=When.ENCOUNTER)


#: The shifter's two racial powers, either of which this character has one
#: of. Both are declared and both lay their benefits as named modifiers, so
#: "the power's benefits" is a list rather than a facility.
_SHIFTINGS = ("p2483", "p2484")


def _shifted(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """This character used its own shifter racial power."""
    return ev.actor == me and ev.power in _SHIFTINGS


@power("f3044", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your shifter racial power",
       on=Trigger(PowerUsed, _shifted, "you use your shifter racial power"))
def f3044(c: Cast) -> None:
    """"When you use your shifter racial power, the power's benefits extend
    to one ally wielding a weapon or implement affected by your
    cf:artificer-f0s0. The effect ends when the ally uses the +2 bonus to
    the attack roll."

    **Written, and the two things it needed both landed in #679**: the
    reservoir can be banked in an ally's hand, and the hold that *is* a
    reservoir carries `BANKED_LABEL`, so "an ally wielding a weapon
    affected by" is one `c.lingers_label` per ally.

    **"The power's benefits" is written out, not borrowed.** Both candidate
    powers are declared and both lay their whole benefit as named
    modifiers -- `p2483` is +2 damage and regeneration 2 while bloodied,
    `p2484` is speed +2 and +1 to AC and Reflex -- so this re-lays the same
    modifiers on the ally rather than re-running the power's body on it.
    Re-running would be wrong twice over: those rows are `target=SELF` with
    a bloodied Requirement, so the ally would have to be bloodied too, and
    `p2483`'s healing keyword would attach to a second creature's hold.

    `c.trigger.power` decides which set, read off the event rather than
    off `c.knows`, because a character holding both -- which no printed
    race does, but nothing forbids -- must get the one it actually used.

    **"Ends when the ally uses the +2" is the reservoir's own spending.**
    The lent hold is given the same `until` as the powers' own
    (`When.ENCOUNTER`) and then ended early by a watch on `events.Boosted`
    for that ally, which is the moment `cf:artificer-f0s0` pays out. Any
    other reading would leave the loan standing after the thing it was
    attached to was gone.

    **`AT_WILL`, not `ENCOUNTER`, and `lint.py` was right to say so.** With
    a declared trigger `arm_traits` leaves the row alone and the usage is a
    real limit on firing, so `ENCOUNTER` asserts a once-per-fight cap this
    card does not print. The cap happens to be unobservable here -- the
    racial power that triggers it is itself an encounter power -- but a
    header that is accidentally harmless still says the wrong thing, and
    nothing guarantees the next shifter power is an encounter one.
    """
    from combat_engine.engine.events import Boosted

    used = getattr(c.trigger, "power", "")
    # **Which power, asked of the event, and refused when there is none.**
    # The first draft fell through to `p2484`'s branch on an empty string,
    # so a body run with no trigger lent the wrong power's benefits -- and
    # a declared-trigger row *is* run without one by anything that calls it
    # directly. Neither branch is a safe default when the card says "the
    # power's benefits" and there are two powers.
    if used not in _SHIFTINGS:
        return
    mine = [
        mate for mate in c.allies()
        if c.lingers_label(BANKED_LABEL, on=mate)
    ]
    mate = c.choose(mine, f"{c.ref}: which ally carrying your charge")
    if mate is None:
        return
    lent = [
        c.effect(f"{c.ref} lends {used}", until=When.ENCOUNTER, on=mate),
    ]
    if used == "p2483":
        lent.append(c.bonus("damage", 2, on=mate, until=When.ENCOUNTER))
        # Collected like the rest: the regeneration is part of the loan and
        # ends with it. Left out of the list first, and the probe showed
        # `f3044 regeneration` still standing after the ally had spent the
        # charge -- half a loan that never comes back.
        lent.append(
            c.regeneration(2, on=mate, until=When.ENCOUNTER,
                           while_bloodied=True)
        )
    else:
        lent.append(c.bonus("speed", 2, on=mate, until=When.ENCOUNTER))
        lent.append(c.bonus(AC, 1, on=mate, until=When.ENCOUNTER))
        lent.append(c.bonus(REF, 1, on=mate, until=When.ENCOUNTER))

    def spent(ev: Any) -> None:
        if getattr(ev, "by", "") != EMPOWER_RESERVOIR:
            return
        # `rolled_by`, not `actor`: `actor` on this event is whoever
        # *paid* for the boost, which is the artificer. The card ends the
        # loan when the **ally** uses the bonus. #679.
        if getattr(ev, "rolled_by", -1) != mate:
            return
        for hold in lent:
            if hold is not None and not hold.ended:
                c.world.effects.end(hold, f"{c.ref}: the charge was spent")

    c.watch(Boosted, spent, until=When.ENCOUNTER, once=True)
