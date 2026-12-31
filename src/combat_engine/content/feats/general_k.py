"""General feats: the no-class slice, offset 400.

Three shapes carry most of this batch.

**Racial riders.** There is still no race and it does not matter for the
benefit -- the prerequisite is a column `chargen.meets` enforces at build
time. What decides a row is whether the racial power it rides on arrives
as a **ref** or as a **name**. `p2475`, `p2483`, `p2484`, `p1448`,
`p1449`, `p1452` and `p1628` are refs, so a rider on one is an ordinary
`PowerUsed` trigger. `m5139a3` and `m4421a6` were listed here as refs
and are **not in the registry** -- the spec prints them as `x_m5139a3`
and `x_m4421a6`, which is the ETL saying "a name, unresolved". A trigger
declared on one is silently inert forever, so both rows hold
`spec.power_ref()`. What is still a name is a racial *trait* rather than
a power, and those keep `c.on_racial_power()` -- there is nothing for a
trigger to watch.

**The granted pair.** A feat whose printed benefit is "you gain the fNNNb
power" is a trait that hands over the card beside it. Six of these are
printed as a *swap* -- "you can swap one 9th-level or higher daily attack
power you know for ..." -- and the swap half is `chargen`'s business, so
those hand the card over and drop the exchange.

**The f2023b family.** Eleven rows hang off one encounter attack. So
`f2023b` lays a named hold, `c.effect(c.ref)`, on everything it hits;
`c.suffering("f2023b")` is then how f2037 and f2041 find
"a target currently affected by your f2023b". Without the hold neither of
the two has a question it can ask. The rows whose printed trigger is the
*hit* rather than the standing hold -- f2024 and f2029 -- declare a `Hit`
trigger on the ref instead, and need no hold.

"Your highest ability modifier" is eight cards in this batch and the
header can only name one ability, so `_best` computes it and the roll
carries the difference as `plus=`.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.content.races.powers_c import breath_type
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    INT,
    INTERRUPT,
    MINOR,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    REF,
    SELF,
    STANDARD,
    STR,
    WILL,
    WIS,
    ActionPointSpent,
    ActionType,
    Attack,
    AttackDeclared,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    ConditionApplied,
    DamageApplied,
    DamageRolled,
    DamageType,
    Dropped,
    EffectApplied,
    Fell,
    Gear,
    Health,
    Hit,
    Keyword,
    Melee,
    Miss,
    Moved,
    PowerResolved,
    PowerUsed,
    Ranged,
    Rerolled,
    SavingThrow,
    SecondWind,
    SkillCheck,
    Swap,
    Trigger,
    TurnStart,
    Usage,
    Wall,
    When,
    Window,
    World,
    about_me,
    get,
    power,
)
from combat_engine.engine.basic import MELEE as BASIC_MELEE
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.events import AttackRolled
from combat_engine.engine.grid import distance as square_distance
from combat_engine.engine.grid import neighbours
from combat_engine.engine.query import (
    allies,
    distance_between,
    enemies,
    struck_with,
    team,
    types_in,
)
from combat_engine.engine.triggers import under_my, would_land

#: A racial power or trait the benefit names in prose rather than by ref.
RACIAL = ("c.on_racial_power()",)
#: The thirteen racial powers of `r33`, one per elemental
#: manifestation. A character takes one of them.
R33 = (
    "p1766", "p1767", "p1769", "p1770", "p1828",
    "p10043", "p10044", "p10045", "p10046",
    "p14073", "p14074", "p14075", "p14076",
)
#: Which weapons a character may pick up is settled when it is built.
PROFICIENCY = ("chargen.proficiency()",)
#: "You can swap one N-level power you know for this one." The card is
#: handed over; giving a power *up* is a build-time exchange.
SWAP = ("chargen.power_swap()",)

DIVINE = [Keyword.DIVINE]
ALL_DEFENCES = (AC, FORT, REF, WILL)
MELEE_REACH = ("melee", "close_burst", "close_blast")


def _best(c: Cast) -> int:
    """"Your highest ability modifier". The header names one ability, so
    the roll carries the difference as `plus=` and the damage line reads
    this directly."""
    return max(
        c.str_mod, c.con_mod, c.dex_mod, c.int_mod, c.wis_mod, c.cha_mod
    )


def _used(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


def _used_any(*refs: str):  # noqa: ANN202
    """"A <race> racial power", where the race prints more than one."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power in refs

    return when


def _resolved(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


#: The armour groups a card means by "heavy armour". Spelled out here
#: rather than imported from a sibling feat file: content must not reach
#: across content, and a three-word tuple is not worth a shared module.
_HEAVY_ARMOUR = ("chain", "scale", "plate")


def _wielding_group(c: Cast, *groups: str) -> bool:
    gear = c.world.get(c.me, Gear)
    return gear is not None and any(w.group in groups for w in gear.melee)


def _wielding_ref(c: Cast, ref: str) -> bool:
    """One named base item rather than a whole weapon group."""
    gear = c.world.get(c.me, Gear)
    return gear is not None and any(w.ref == ref for w in gear.weapons)


def _beside(c: Cast, who: int, options: list[Any]) -> list[Any]:
    """"To a square adjacent to <somebody>", narrowed out of a set of
    destinations. `c.shift` and `c.teleport` take `to=` and the printed
    line names where it lands, so the square is computed rather than
    left to the world's decider."""
    theirs = c.world.grid.squares_of(who)
    return [
        sq for sq in options
        if any(square_distance(sq, t) <= 1 for t in theirs)
    ]


def _around(c: Cast, who: int) -> list[Any]:
    """The ring of squares beside a creature. `c.teleport(to=)` checks
    range and footprint itself, so a candidate it will not take simply
    comes back False."""
    theirs = c.world.grid.squares_of(who)
    ring = {n for sq in theirs for n in neighbours(sq)} - set(theirs)
    return sorted(sq for sq in ring if c.world.grid.passable(sq))


def _near_allies(c: Cast, radius: int) -> list[int]:
    me = c.me
    return [
        a for a in allies(c.world, me)
        if a != me and distance_between(c.world, me, a) <= radius
    ]


def _granted(ref: str, card: str, **kw: Any):  # noqa: ANN202
    """The parent half of a feat whose benefit is "you gain <card>"."""

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF, **kw)
    def parent(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    parent.__name__ = ref
    parent.__doc__ = f"Hands over {card}, which is the whole of the feat."
    return parent


def _melee_power(ctx: dict[str, Any]) -> bool:
    """The damage context carries no `ranged` key, so "melee or close"
    has to be asked of the row that is rolling."""
    p = get(ctx.get("power", ""))
    return p is not None and p.reach.kind in MELEE_REACH


# -- riders on a racial power that arrives as a ref -------------------------


def _primal(ctx: dict[str, Any]) -> bool:
    """A primal power, read off the row the attack context names."""
    p = get(ctx.get("power", ""))
    return p is not None and Keyword.PRIMAL in p.keywords


@power("f1675", level=1, cls="", usage=AT_WILL,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=PERSONAL, target=NO_TARGET,
       trigger="you are subjected to an effect that a save can end",
       on=Trigger(EffectApplied, lambda w, me, ev: (
           ev.target == me and ev.save_ends
       ), "you are subjected to a save-ends effect"))
def f1675(c: Cast) -> None:
    """Buys an immediate saving throw at +5 by spending p2475.
    `c.expend_row` charges it: the use goes and p2475's own body never
    runs, which is the printed "instead of gaining the normal effect".

    The cap is therefore p2475's single use rather than a stand-in on
    this row, so the header is `AT_WILL`."""
    if c.expend_row("p2475"):
        c.save(on=c.me, bonus=5)


@power("f1676", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1676(c: Cast) -> None:
    """Asked per throw: a power point pool is spent down mid-fight and
    the bonus is meant to go with it."""
    me = c.me
    c.bonus("save", 2, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: c.points(of=me) >= 1)


@power("f1677", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1677(c: Cast) -> None:
    """"A creature that has not yet acted" is not a state anything holds,
    so the row keeps its own roll of who has had a turn. `ev.ghost` is
    the guard: a ghost turn is the policy looking ahead, and counting one
    would retire the whole encounter's worth of victims before the first
    real turn."""
    me = c.me
    acted: set[int] = set()

    def note_turn(ev: Any) -> None:
        if not ev.ghost:
            acted.add(ev.actor)

    c.watch(TurnStart, note_turn, on=me, until=When.ENCOUNTER)

    def sting(ev: Any) -> None:
        if ev.attacker == me and ev.target not in acted:
            c.flat(1 + max(c.dex_mod, c.wis_mod),
                   dtype=DamageType.PSYCHIC, on=ev.target, hit=ev)

    c.watch(Hit, sting, on=me, until=When.ENCOUNTER, once=True)


@power("f1678", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1678(c: Cast) -> None:
    """A trait is armed before anybody has taken a turn, so every enemy
    on the board qualifies at arming and the grant is laid one enemy at a
    time. It expires with the caster's first turn, which is the round the
    card is about.

    "That have not yet acted" does not need a `when=` on the exemption:
    each enemy holds its own effect, so the one that acts has its ended
    where it stands. `ev.ghost` guards the policy's lookahead turns,
    which would otherwise retire every enemy before the fight began."""
    me = c.me
    held: dict[int, Any] = {}
    for foe in enemies(c.world, me):
        hold = c.no_provoke(from_=foe, on=me, until=When.EONT)
        if hold is not None:
            held[foe] = hold

    def has_acted(ev: Any) -> None:
        if ev.ghost:
            return
        hold = held.pop(ev.actor, None)
        if hold is not None:
            c.end_effect(hold)

    c.watch(TurnStart, has_acted, on=me, until=When.EONT)


@power("f1774", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p2475",
       on=Trigger(PowerUsed, _used("p2475"), "you use that racial power"))
def f1774(c: Cast) -> None:
    """The standing half is a shift each time an enemy connects, which is
    a watch rather than a grant: `c.shift_as` would hand over an action
    the printed line does not make the character spend."""
    me = c.me
    c.shift(2)

    def sidestep(ev: Any) -> None:
        if ev.target == me and ev.attacker != me:
            c.shift(1)

    c.watch(Hit, sidestep, on=me, until=When.EONT, waits=True)


@power("f1776", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p2475",
       on=Trigger(PowerUsed, _used("p2475"), "you use that racial power"))
def f1776(c: Cast) -> None:
    """A mark's own penalty already covers attacks that leave you out;
    this is a second, separate one, so it is laid on each marked enemy
    rather than folded into the mark."""
    me = c.me
    for foe in enemies(c.world, me):
        if c.marked(on=foe):
            c.penalty("attack", c.wis_mod, on=foe, until=When.EONT,
                      when=lambda ctx: ctx.get("target") != me)


@power("f1847", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p2483",
       on=Trigger(PowerResolved, _resolved("p2483"), "you use that power"))
def f1847(c: Cast) -> None:
    """Declared on `PowerResolved` rather than `PowerUsed`: the racial
    power's own regeneration is laid in its body, and `PowerUsed` is
    announced above it. A second regeneration effect is what "increases
    by 2" comes to.

    **Tied to the hold it rides on.** "While you are under the effect of"
    is a window, not a duration, and `c.world.effects.of` reads the holds
    standing on the creature -- an effect's label starts with the ref of
    the row that laid it, the fact f1849 below leans on too -- so p2483's
    own hold is found and `c.aftereffect` ends this one with it. Both of
    p2483's holds run to the end of the encounter, so the coupling only
    shows if something ends the racial power early; what it buys is that
    the row no longer outlives what it is a rider on.

    `while_bloodied` because the regeneration being increased has it: an
    ungated +2 would tick while unhurt, which the row it rides on does
    not."""
    held = next(
        (eff for eff in c.world.effects.of(c.me)
         if not eff.ended and eff.label.split()[:1] == ["p2483"]),
        None,
    )
    extra = c.regeneration(2, on=c.me, until=When.ENCOUNTER, while_bloodied=True)

    def lapse() -> None:
        if extra is not None and not extra.ended:
            c.end_effect(extra, why="p2483 ended")

    c.aftereffect(held, lapse)


#: The six types f1849 offers. The card lists them, so the row does too.
_TRADED = (
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.POISON,
    DamageType.RADIANT,
    DamageType.THUNDER,
)


@power("f1849", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p6188",
       on=Trigger(PowerUsed, _used("p6188"), "you use that racial power"))
def f1849(c: Cast) -> None:
    """Trades the racial power's resist-all for twice as much of one type.

    The trigger used to name `m5139a3` -- a stat block's ability that shares
    the name, never in the registry and never emitted -- so a predicate
    comparing a power ref to it was false in every fight and the row looked
    written while being unable to fire. It is `p6188` now.

    **`c.resist(replace=)` turned out to be unnecessary.** The old note
    wanted it because "trading the resist-all *for* the typed one needs the
    amount inside its effect, and nothing reads one back out" -- but the
    trade does not need the old amount, only the old effect gone, and
    `c.end_effect` ends it. The new figure is printed: 5 from p6188, "and
    the resistance increases by 5", so 10.
    """
    picked = c.choose(list(_TRADED), c.ref)
    if picked is None:
        return
    for held in list(c.world.effects.of(c.me)):
        if held.label.startswith("p6188"):
            c.end_effect(held, why="traded for one type")
    c.resist(10, picked, on=c.me, until=When.EONT)


@power("f1859", level=1, cls="", usage=AT_WILL, action=REACTION,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy damages you with an attack against AC or Reflex",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.target == me and ev.attacker != me
           and getattr(ev, "vs", None) in (AC, REF)
           and under_my("p2484")(w, me, ev)
       ), "an enemy hits you against AC or Reflex"))
def f1859(c: Cast) -> None:
    """Which defence the attack went against **is** askable: `resolve.attack`
    hangs `vs` on the `Hit` as a plain attribute, the way it hangs
    `opportunity` and `charge`, so it is read with `getattr`. This row
    carried `DamageApplied.vs` and that event genuinely has none -- so the
    question is asked of the `Hit` instead, which is also where "with an
    attack" is true and a fall or an ongoing burn is not."""
    c.shift(1)


# -- racial powers and traits named only in prose ---------------------------


@power("f1670", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your p8278 racial power",
       on=Trigger(PowerUsed,
                  lambda w, me, ev: ev.actor == me and ev.power == "p8278",
                  "you use that racial power"))
def f1670(c: Cast) -> None:
    """Insubstantial is the halving sibling of resistance, read a few
    lines above it and off the same attacker now.

    "An attack with which you deal the necrotic damage from p8278" is
    that power's own rider, which is a one-shot laid until the end of
    your next turn -- so this rides for the same window rather than
    trying to spot the blow it lands on. AT_WILL because a triggered
    trait spends a use each firing and no limit is printed."""
    c.ignore_resistance(0, on=c.me, until=When.EONT, insubstantial=True)


@power("f1674", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1674(c: Cast) -> None:
    """Shift your **speed** on `rt:r18-t3`, instead of its printed 3.

    The card replaces the distance where `c.extend_move` adds to it, so the
    addition is the difference -- `3 + (speed - 3)` is speed, and the row
    reads `c.squares_for` so the arithmetic lands in one move rather than
    two. `max(0, ...)` because a slowed character's speed can drop below the
    printed 3, and the card is a *benefit*: it must not shorten the shift.

    Written as an addition rather than asking for a `replaces=` because one
    verb that both adds and replaces could not say which a second feat
    should do, and nothing else in the tree needs the replacement. #502.
    """
    c.extend_move("rt:r18-t3", max(0, c.speed_of() - 3))


def _any_reroll_of_mine(world: World, me: int, ev: Any) -> bool:
    """Any reroll this creature made, of any kind and from any power.

    `f1697` narrows on nothing: "when you reroll an attack roll, skill check,
    or ability check". So it reads `Rerolled` bare, where the racial-power
    feats in this family narrow with `rerolled_by`. #496.
    """
    return getattr(ev, "actor", None) == me


@power("f1697", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you reroll an attack roll, a skill check or an ability check",
       on=Trigger(Rerolled, _any_reroll_of_mine, "you roll a d20 again"))
def f1697(c: Cast) -> None:
    """+2 on the reroll, and combat advantage to all attackers if it came
    out worse. Both clauses now.

    The bonus answers any reroll of this creature's, narrowing on neither a
    ref nor a power, which is what the card prints -- so it reads
    `Rerolled` bare where the racial-power feats use `rerolled_by`.

    "If the second result is less than the first" is `ev.die < ev.old`.
    Those are the **faces** and not the totals, which is what the card
    compares: a total carries modifiers the sentence does not mention.

    **Two reasons were given for dropping the rest and both had stopped
    being true.**

    * *"`c.grants_advantage(to=)` names one beneficiary, an ally, or your
      own side -- there is no word for the other side."* `to="enemies"` is
      that word, added for the eight monster rows printing "grants combat
      advantage to any enemy".
    * *"The ability check is a roll this engine does not have, with eleven
      other rows waiting on it."* `c.ability_check` exists, and
      `blocked.py --group` lists one row waiting on a *parameter* of it
      rather than eleven on the verb. Nothing here needs it anyway: the
      trigger is any reroll, so an ability-check reroll already arrives if
      one is ever made.

    The residual is smaller than the marker was and is written rather than
    carried: `to="enemies"` is the enemies standing there when the grant is
    laid, so a creature arriving later is not covered. That errs **against**
    this creature, which is the safe direction (`m5808a0`), where leaving
    the clause out errs against the whole card. #496, #667.
    """
    c.boost_roll(2)
    if c.trigger.die < c.trigger.old:
        c.grants_advantage(on=c.me, to="enemies", until=When.EONT)


@power("f1704", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3611",))
def f1704(c: Cast) -> None:
    """Re-aimed from `todo` to `dropped`. The grant is header data and the
    damage half is writable -- the weapon table keys on the ref -- so
    refusing the whole row in play threw a working sentence away.

    Untyped is wrong here for once -- the card prints the word "feat".

    **The advantage half is written, and the paragraph that stood here
    went stale under it.** It read: *"actions.py offers the Bluff feint
    and the Perception spot in combat and no Intimidate action, and
    `powers/skills/intimidate.py` says in its own first lines that
    nothing there rolls one either. So the event the trigger would hang
    on is never emitted."*

    All of that was true when it was written. `Cast.surrender` is the
    Intimidate action now -- built on Camille's `#1341` ruling about the
    surrendered condition -- and it rolls `c.check("intimidate", ...)`
    against the target's Will, so a `SkillCheck` carrying the skill, the
    outcome and the creature is emitted on every attempt.

    **The skill is the BARE word in the event, and this row gated on the
    prefixed one.** `#1399` moved `c.surrender` from
    `c.check("skill:intimidate", ...)` to the bare name, because
    `skills.modifier` prefixes it itself and the prefixed call resolved
    on the die alone -- `skill:skill:intimidate` is a key nothing
    writes. The event carries whatever was asked for, so this gate
    stopped matching and the feat went silently dead: the row fired, the
    watcher ran, and the `!=` returned early every time. `powers_c.py`
    already reads `ev.skill in ("diplomacy", "intimidate")`, which is
    the convention -- the `skill:` prefix belongs to a **bonus key**,
    not to an event's `skill` field.

    Caught by `drivers.an_intimidate_check_names_who_it_cowed`, whose
    own assertion had to move with it.

    The last piece was the creature: `c.surrender` rolled the check
    without `against=`, so `SkillCheck.target` was `None` and *"that
    enemy"* still had nobody behind it. One argument.

    **Combat advantage against THAT enemy and no other**, which is what
    makes this a trigger rather than a bonus: `c.gains_advantage` is
    read per swing with the pair in hand, so the gate compares
    `ctx["target"]` against the creature the check named.

    `When.EONT` is the printed clock, and the hold is laid per success --
    intimidating a second enemy gives advantage against that one too,
    which the card neither grants nor forbids and which falls out of
    laying one hold per check rather than one per character."""
    c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: _wielding_ref(c, "w3611"))

    def cowed(ev: Any) -> None:
        if (ev.actor != c.me or ev.skill != "intimidate"
                or not ev.success or ev.target is None):
            return
        quarry = ev.target
        c.gains_advantage(
            lambda ctx: ctx.get("target") == quarry,
            on=c.me, until=When.EONT,
        )

    c.watch(SkillCheck, cowed, on=c.me, until=When.ENCOUNTER)


@power("f1751", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f1751(c: Cast) -> None:
    """Adds radiant to whatever `p1448` already deals -- "as well as", not
    "instead of", which is `DamageRolled.dtypes` and not `c.deals`. The
    type chosen for the racial power is read off the blow rather than
    asked for: whatever it rolled out as, radiant joins it.

    The second sentence gives `p1448` the radiant keyword too. A row's
    keywords are its header and nothing rewrites one, so that half is
    named and dropped.
    """
    me = c.me

    def gild(ev: DamageRolled) -> None:
        if ev.source == me and ev.detail == "p1448":
            ev.dtypes = (*ev.types(), DamageType.RADIANT)

    c.watch(DamageRolled, gild, until=When.ENCOUNTER, on=me,
            window=Window.BEFORE, label=c.ref)
    # The keyword half. The damage type half is written above.
    c.counts_as_keyword("p1448", Keyword.RADIANT)
@power("f1773", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use rt:r18-t3 to shift",
       on=Trigger(PowerResolved, _resolved("rt:r18-t3"),
                  "you shift with that racial trait"))
def f1773(c: Cast) -> None:
    """The row is `rt:r18-t3` and it is declared, so
    `Moved.power` was the wrong question -- the shift does not have to be
    picked out of every other move, it is announced by the row that made
    it. `PowerResolved` and not `PowerUsed`: the trait's body is where the
    shift happens, and "at the end of your shift" is after it, which is
    also when the adjacency the mark is measured from is true.

    AT_WILL because a triggered trait spends a use each firing and the
    card prints no limit."""
    me = c.me
    for foe in enemies(c.world, me):
        if c.adjacent(to=foe):
            c.mark(on=foe)


@power("f1832", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, implemented_in=("rt:r4-t3",))
def f1832(c: Cast) -> None:
    """Written into `rt:r4-t3`, the row this feat names (#550).

    **The narrowing it waited for landed.** This note said `c.ignore_cover`
    "cannot be held to concealment alone, and a version that also waived
    cover is a strictly stronger feat than the one printed" -- exactly
    right, and `concealment_only=True` is that narrower key, with
    `query.concealment_waived` reading it separately from cover (#771).
    `p1831` wanted the same narrowing and was re-pointed when it landed;
    this row was missed.

    The clause reaches allies standing in the aura rather than the
    character, so it is `c.grants_in` on the aura `rt:r4-t3` already lays,
    not `c.ignore_cover` on one creature. The number is 2 and the reason it
    is not 5 is in the comment beside it."""


@power("f1835", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="the first time you are bloodied",
       on=Trigger(Bloodied, lambda w, me, ev: ev.actor == me,
                  "you are bloodied"))
def f1835(c: Cast) -> None:
    """Uses p1449 on being bloodied. `usage=ENCOUNTER` is the printed
    "first time during an encounter": a triggered trait spends a use
    each firing, so the limit is the header rather than a counter.

    `again=True` is the printed "even if you have already used it during
    this encounter" -- and it is a *use*, not a restore: the card lends
    one extra firing here and does not hand the power back for later,
    which `c.restore_use` would have done.
    """
    c.use_power("p1449", again=True)


@power("f1836", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1836(c: Cast) -> None:
    """Swaps the die a racial power adds to a roll: 1d10 rather than 1d6.

    Both holds are gone. The spec used to print the power as `x_m4421a6` --
    a stat block's ability that shares the name, not in the registry and
    nothing to hang a clause on -- and it is `p6186` now. And the die a row
    rolls used to be written into its body, which is what `c.change_dice`
    and the `c.dice_for` p6186 now reads were built for.

    The gate is the printed narrowing: a Nature check, or an attack roll
    with a beast form or spirit power.

    **The second half was written as "not a skill check at all" and that
    became wrong the day `p6186` could boost more than a check (#495).** It
    was correct while the row answered skill checks only -- there was no
    other roll for the gate to catch -- and the moment attack rolls and
    saving throws arrived, "not a skill check" meant *both*, so the feat
    improved a saving throw its card never mentions and every attack roll
    rather than two keywords' worth. `p6186` now says which kind of roll it
    is and which power rolled it, so the narrowing is exact.

    **The spirit half is written now, and the marker's last layer paid
    out.** It said `Keyword.SPIRIT` until #589 recorded the word on 66
    powers in the database; it then said the *headers*, because the gate
    reads `get(ref).keywords` -- `REGISTRY`, the content header -- and at
    that point 66 in the database stood against 0 in the tree, so a widened
    gate would have compiled, fired, and audited green off its Nature half
    while the spirit half could never match anything. #486 closed and the
    headers landed: `Keyword.SPIRIT` is now on 66 rows under
    `powers/shaman/`, which is the database's count exactly.

    Read off the row the context names rather than off this feat, for the
    same reason `f718` does: `ctx["power"]` is the power that made the
    attack roll, not the racial power adding to it, and the keyword is
    printed on the former.
    """

    def narrowed(ctx: dict[str, Any]) -> bool:
        if ctx.get("skill", "") == "nature":
            return True
        if ctx.get("roll_kind") != "attack":
            return False
        rolled = get(str(ctx.get("power", "")))
        return bool(
            rolled
            and {Keyword.BEAST_FORM, Keyword.SPIRIT} & set(rolled.keywords or ())
        )

    c.change_dice("p6186", "1d10", when=narrowed)


@power("f1848", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a r33 racial power",
       on=Trigger(PowerUsed, _used_any(*R33), "you use a r33 racial power"))
def f1848(c: Cast) -> None:
    """The race's thirteen powers are declared, so "a r33 racial power"
    is a list of refs. Dropped: the extra 5 for a second elemental
    manifestation. `chargen.RaceLine.manifestations` lists the thirteen
    "choose one" rows and `granted` picks exactly **one** of them, so a
    character holding two cannot be built and the row has nothing to ask;
    `f604` and `f2880` wait on the same thing.

    **The tier steps are written, and the note saying they were out of
    scope was wrong.** That rule is about an item's `Level 11:`/`21:`
    enchantment lines; a feat's printed steps are an ordinary clause and
    thirteen other feat files write them, `f1854` four rows above this one
    included. Leaving them out made the row quietly weaker than its card
    from 11th level on. The numbers are the printed ones rather than a
    multiple derived from 5."""
    gain = 15 if c.level >= 21 else 10 if c.level >= 11 else 5
    # **"The temporary hit points increase by 5 if you have two or more
    # elemental manifestations."** A character can hold two now --
    # `chargen.MORE_MANIFESTATIONS` counts `f604` and
    # `RaceLine.granted(extra=)` deals the extra pick -- so the clause
    # is readable: how many of the race's thirteen "choose one" rows
    # this creature knows.
    # **`Powers.all` on THIS creature, not `c.knows`.** That verb
    # answers who *on the board* has a row and is true for a character
    # standing next to somebody else's manifestation --
    # `features.racial._holds` draws the same distinction in the same
    # words.
    from combat_engine.engine.components import Powers as _Powers

    held = c.world.get(c.me, _Powers)
    mine = sum(1 for ref in R33 if held is not None and ref in held.all)
    if mine >= 2:
        gain += 5
    c.temp_hp(gain, on=c.me)


@power("f1854", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1452",
       on=Trigger(PowerUsed, _used("p1452"), "you use that racial power"))
def f1854(c: Cast) -> None:
    """"The creature that attacked you" is p1452's own target -- it
    answers an attack and is aimed at whoever made it -- which
    `PowerUsed.targets` carries, chosen before the body runs. Untyped:
    the card prints no word in front of "bonus"."""
    foes = list(c.trigger.targets)
    if not foes:
        return
    foe = foes[0]
    step = 4 + 2 * (c.level >= 11) + 2 * (c.level >= 21)
    c.bonus("damage", step, on=c.me, until=When.EONT,
            when=lambda ctx: ctx.get("target") == foe)


@power("f1855", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1855(c: Cast) -> None:
    """Adds to the temporary hit points one named racial trait hands out.

    Two things landed and this needed both. `resolve.temp_hp` reads a
    `temp_hp` term off the **receiver** now, so there is a number to add
    to; and `TempHP.power` names the row that paid, which the modifier's
    own gate reads out of the context -- so this raises that trait's
    batch and no other.

    A modifier rather than a watcher, because the non-stacking rule is
    applied after the term: a watcher raising `ev.amount` would already
    have lost to a standing pool by the time it ran.
    """
    c.bonus("temp_hp", c.con_mod, on=c.me, until=When.ENCOUNTER,
            kind="racial",
            when=lambda ctx: ctx.get("power") == "rt:r36-t1")


@power("f1863", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1863(c: Cast) -> None:
    """Both clauses, and the row had to stop being a declared trigger for
    the first one to exist at all.

    **The trait half.** `rt:r8-t0` is written and lays +1 `kind="racial"`
    to attack rolls, gated on the target being bloodied. Two bonuses of one
    kind do not add and the larger wins -- `Mods.total` buckets by `kind`
    and takes the max -- so "increases to +2" is a second racial bonus of
    2, not a second +1. `f2398` makes the same argument about the same
    trait and is the shape copied here; the one difference is that this
    card narrows to nothing, where that one narrows to a quarry. Gated on
    bloodied anyway, because the bonus this raises exists nowhere else: an
    unbloodied enemy never had the +1 for the card to increase.

    **It is a standing modifier, so it cannot live in a triggered body.**
    `turns.arm_traits` skips an `action=NONE` row that declares a
    `Trigger`, by design, so until now this row ran only when `p1628` went
    off and the trait clause had no moment to be laid in. The `p1628` half
    is a `c.watch` instead, which is what the rest of the file's standing
    riders do.

    **And that half had never fired.** It read `PowerUsed.targets` for "the
    target", and `p1628` is `target=NO_TARGET` -- it damages the enemy off
    its own trigger -- so `dsl._auto_targets` hands back an empty list and
    the body returned on its first line in every fight. `PowerUsed.trigger`
    is the event it was used *in answer to*, which the event's own docstring
    names as the thing `targets` is not a stand-in for: here that is the
    `Hit`, and its `attacker` is the creature `p1628` burned.
    """
    me = c.me
    c.bonus(
        "attack", 2, kind="racial", on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            (foe := ctx.get("target")) is not None and c.bloodied(foe)
        ),
    )

    def wrath(ev: Any) -> None:
        if ev.actor != me or ev.power != "p1628":
            return
        foe = getattr(ev.trigger, "attacker", None)
        if foe is None:
            return
        c.bonus("damage", 2, on=me, until=When.EONT, kind="power",
                when=lambda ctx: ctx.get("target") == foe)

    c.watch(PowerUsed, wrath, on=me, until=When.ENCOUNTER)


@power("f1869", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f1869(c: Cast) -> None:
    """"Your next attack roll" is `once=True`; the attack context carries
    the row, which is where the primal keyword is read."""
    c.bonus("attack", 2, on=c.me, until=When.EONT, once=True, when=_primal)


@power("f2092", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f2092(c: Cast) -> None:
    """Both halves of the printed choice, and the choice itself. Bluff
    against the watcher's passive Insight is the contest either way.

    The diversion half was dropped on the ground that "hiding wants a
    check against every watcher and `c.hide` takes one" -- but `c.hide`
    is `c.invisible(to=...)` and the loop is the check against every
    watcher, one enemy at a time, which is exactly how the printed
    contest reads. You go unseen by whoever you beat."""
    foes = c.enemies()
    if not foes:
        return
    if c.choose(["advantage", "hide"], "which the check is for") == "hide":
        for foe in foes:
            if c.check("bluff", c.passive("insight", of=foe)):
                c.hide(from_=foe)
        return
    foe = c.choose(foes)
    if foe is None:
        return
    if c.check("bluff", c.passive("insight", of=foe)):
        c.grants_advantage(on=foe, to=c.me, once=True, until=When.EONT)


@power("f1938", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1938(c: Cast) -> None:
    """The granted row, once per encounter rather than at will.

    The ref was the only thing missing -- this card prints no Associated
    Powers list, so it named its power in prose and nothing resolved it.
    `uses=1` is the whole of "but you can use it only once per encounter";
    `grant_row` counts the uses itself. Same shape as f1939 below."""
    c.grant_row("p3773", uses=1)


@power("f1939", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1939(c: Cast) -> None:
    """A trait handed to somebody who does not have it. Armed now that
    `turns.arm_traits_of` re-reads `Powers.all` between passes; same
    shape as f1628."""
    c.grant_row("cf:barbarian-f3")


@power("f1839", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1839(c: Cast) -> None:
    """**Written: the formula needs no reaching into.**

    The marker said AC is computed before any row runs and nothing reaches
    the ability term it is built from. True, and beside the point:
    `features/guardians._ability_for_ac` settled this shape for two class
    features by laying the **difference** as an untyped modifier --
    `instead - max(dex_mod, int_mod)` -- which is arithmetically the
    substitution, because `chargen.defences` already takes the better of
    Dexterity and Intelligence for light armour.

    Laid only when the difference is positive, which is the printed "you
    can": nobody chooses the worse number. Hide is read off `Gear.armour`,
    the same question `f1873` below asks about heavy armour, and
    `chargen.LIGHT` is where the word comes from."""
    gear = c.world.get(c.me, Gear)
    if gear is None or gear.armour != "hide":
        return
    gain = 2 - max(c.dex_mod, c.int_mod)
    if gain > 0:
        c.bonus(AC, gain, on=c.me, until=When.ENCOUNTER)


@power("f1873", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f1873(c: Cast) -> None:
    """All rough ground on a charge, out of heavy armour. One square of it
    on an ordinary move, which is the dropped half.

    The charge half is exact: `when="charge"` is read where the cost of a
    square is settled.

    **The other half is a partial exemption and is written now.** It is
    *"one square of difficult terrain and no more"*, and the old note was
    right that *"the holder is a set of terrain labels, so there is
    nowhere to put a count"* -- the count lives on
    `Movement.free_difficult` instead, which is a budget on the **path**.
    `c.ignores_difficult(squares=1)` lays it and `step`, `reachable` and
    `costs` each spend it in their own terms; see that verb.

    Two calls rather than one, because they are two sentences: the charge
    half waives **all** rough going for one kind of move, and this waives
    **one square** of it for any move. The verb refuses them together for
    that reason.
    """
    gear = c.world.get(c.me, Gear)
    if gear is not None and gear.armour in _HEAVY_ARMOUR:
        return
    c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="charge")
    c.ignores_difficult(squares=1, on=c.me, until=When.ENCOUNTER)


@power("f1983", level=1, cls="", usage=DAILY, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1983(c: Cast) -> None:
    """Hands back a consumable on a missed attack.

    **Written.** The note below was right about the ordering -- a restore
    verb landing first *"would have nothing to put back"* -- and `#1233`
    put the thing to put back on the character: `Gear.carried` holds entry
    refs, two per dealt character, and `dsl.use` spends one.

    So this is `c.restore_item`, the inverse of that spend, and the
    recognition half is `alchemical.of_category` over
    `query.block_categories` -- the one spelling `hands.i476x1`,
    `arms.i468x1` and `general_l.f2864` also use.

    **`c.once_per_board` rather than `once=True` on the watch, and the
    difference is the printed sentence.** *"Once per day, when you miss
    ... roll a d20"* -- the once-per-day governs the **attempt**, so a
    roll under 10 spends it. `once=` on a watch reads the log to see
    whether the handler *did* anything, which would hand the taker
    another go on every failed roll: strictly stronger than print, and
    silent, because both halves are individually correct.

    `usage=DAILY` on the header is this tree's word for "once per day" --
    `general_q.f3366`'s note records the convention. It is belt and
    braces beside the board latch, since a trait is armed once per
    encounter and its usage does not bound a watch laid inside it.

    The restored item is named off the `Miss` being answered rather than
    guessed, which is what keeps `c.restore_item` from minting one.

    **Re-pointed off `c.restore_use(item=)`, which named a facility one
    layer above the gap.** Restoring an expended item presupposes that an
    item can be expended, and nothing expends one: `c.consume_item()` is
    what five item blocks are already waiting on -- `i476x1` measured it,
    `chargen.loadout` names neither "consumable" nor "alchemical", so a
    dealt character carries weapons, armour and a shield and no
    expendables. A `restore` verb landing first would have nothing to put
    back, and the singleton symbol said the blocker was here when it is
    there.

    Not `Keyword.ALCHEMICAL` either, though `f2864` and `f2865` wait on
    it: the 75 alchemical blocks are declared with ordinary
    `Attack(printed=)` lines and sit in a category of their own in
    `game.db`, so recognising the attack is not what stops this row."""
    from combat_engine.content.items.alchemical import ALCHEMICAL, of_category
    from combat_engine.engine.dsl import entry_of

    me = c.me

    def missed(ev: Miss) -> None:
        if ev.attacker != me:
            return
        if not of_category(ALCHEMICAL)({"power": ev.power}):
            return
        if not c.once_per_board(me):
            return
        if c.roll("1d20") >= 10:
            c.restore_item(entry_of(ev.power), on=me)

    c.watch(Miss, missed, until=When.ENCOUNTER, on=me, label=c.ref)


@power("f1986", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="an enemy hits your Will or deals psychic damage to you",
       on=(Trigger(Hit, lambda w, me, ev: (
               ev.target == me and ev.attacker != me
               and getattr(ev, "vs", None) is WILL
           ), "an enemy hits your Will"),
           Trigger(DamageApplied, lambda w, me, ev: (
               ev.target == me and ev.source != me and ev.amount > 0
               and DamageType.PSYCHIC in (ev.dtypes or (ev.dtype,))
           ), "an enemy deals psychic damage to you")))
def f1986(c: Cast) -> None:
    """Both markers this row carried are gone. `c.resistances` reads a
    creature's resistances back as a dict, which is what
    `query.resistance()` wanted; and the defence an attack went against
    rides on the `Hit` as a plain attribute, so "targets your Will" is a
    predicate rather than a gap.

    Two declared triggers, because the card prints two and a sequence is
    what `on=` takes. The psychic half is asked of `DamageApplied` rather
    than the `Hit` -- "deals psychic damage" is about the blow, and a
    weapon that happens to be psychic does it as surely as a psychic
    power does. Nothing when the caster has no psychic resistance, which
    is the printed arithmetic and not a silent row."""
    ev = c.trigger
    foe = getattr(ev, "attacker", None)
    if foe is None:
        foe = getattr(ev, "source", None)
    back = c.resistances(on=c.me).get(DamageType.PSYCHIC, 0)
    if foe is not None and back > 0:
        c.flat(back, dtype=DamageType.PSYCHIC, on=foe)


@power("f1988", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1988(c: Cast) -> None:
    """Re-aimed from `c.low_light()`, which is the weaker sight this card
    does not print: the whole benefit is darkvision, and the light in the
    eyes is flavour. No printed range, so the sense has no limit."""
    c.darkvision()


@power("f2029", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
          trigger="you hit a target with f2023b",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.attacker == me and ev.power == "f2023b"
       ), "you hit with f2023b", creature=True))
def f2029(c: Cast) -> None:
    """Re-pointed off `c.cannot_attack(opportunity=)`, and the opportunity
    half is now written. That marker asserted a general absence and was
    wrong twice: `c.cannot_attack` cancels `AttackDeclared`, which carries
    no flag saying a swing *is* an opportunity attack, so the parameter
    could not be read even if it existed -- and the clause is already
    written elsewhere in the tree. `p13855` prints the same opportunity
    clause and cancels `OpportunityWindow` before it opens, which is what
    this does; 179 content sites read that event and a dozen of them
    refuse it this way.

    What is left is the immediate-action half, and `p13855` carries the
    argument for its symbol: `query.can_react` reads `Rules.no_reactions`,
    which only daze, domination and stun write, and each of those carries
    a great deal this card does not print. Naming the field would report
    ARRIVED, so the symbol names the writer that is missing. This card
    says "immediate action *attacks*" where `p13855` says "take immediate
    actions", which is narrower.

    **`c.no_immediate` is written now and this row still cannot use it**,
    which is the whole of what is left. That verb denies the reaction
    outright, through the one gate there is (`query.can_react`), and
    `p13855` prints exactly that sentence. This card prints less. Calling
    it here would stop the victim's immediate *interrupts and reactions of
    every kind* where the card stops only its attacks -- a row stronger
    than its printed line, which `m5808a0`'s note calls worse than an
    absent one.

    It was written that way for one commit and reverted on reading the two
    cards side by side. So the symbol is re-pointed to the parameter that
    would say it: telling an immediate *attack* from any other immediate
    action needs something the engine does not record. `can_react` is
    asked before the action is chosen, so the distinction is not available
    where the denial lives, and `AttackDeclared` carries no "this swing is
    an immediate action" flag -- the same reason the older
    `c.cannot_attack(opportunity=)` pointing was wrong. #1285.

    `When.EONT` is "the duration of the power" -- `f2023b`'s hit line runs
    until the end of the holder's next turn. `AT_WILL` because a declared
    trigger spends a use each firing and the card prints no limit, which
    is the shape `f2024` and `f2041` already carry in this family."""
    victim = c.trigger.target

    c.no_openings(on=victim, until=When.EONT)
    # And the immediate half, which `attacks=True` is for: a bare
    # `c.no_immediate` would also deny the non-attack immediates this card
    # never mentions, which is what three other rows record as the reason
    # they did not use it.
    c.no_immediate(on=victim, until=When.EONT, attacks=True)


# -- the standing bonuses ---------------------------------------------------


@power("f1698", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1698(c: Cast) -> None:
    """The ritual half is not a fight and is left alone; the resistance
    is the whole of the row in combat."""
    c.resist(2, DamageType.FIRE, on=c.me, until=When.ENCOUNTER)


@power("f1699", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f1699(c: Cast) -> None:
    """Full speed while squeezing, -2 to attacks instead of -5, and +2 to
    one skill.

    **The two squeezing clauses take different tools and that is correct.**
    The speed is a *waiver*: `query.speed` halves after it totals the speed
    modifiers, so no bonus a row lays survives the division, and the only
    way through is to switch the halving off. The attack penalty is a
    *partial* relaxation -- "-2 instead of -5" -- which is a +3 against the
    standing -5 rather than a waiver, because `c.waive` switches a knob off
    and cannot turn it down. #508.
    """
    me = c.me
    c.waive(Condition.SQUEEZING, "halve_speed", on=me)
    c.bonus("attack", 3, on=me, until=When.ENCOUNTER,
            when=lambda ctx: c.is_(Condition.SQUEEZING, on=me))
    c.bonus("skill:dungeoneering", 2, on=me, until=When.ENCOUNTER,
            kind="feat")


@power("f1702", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1702(c: Cast) -> None:
    """A trait with two watches, not a triggered row: the skill bonus is a
    standing modifier and would never be laid from inside a trigger.

    **`c.reroll_check(standing=)` was a stale marker.** The old note said
    the verb answers a check that has already been rolled and needs
    `c.trigger`, so a standing "reroll each such check once" has nowhere to
    live. It takes `ev=` now, and its own docstring says that argument is
    for exactly this -- a banked reroll armed as a `c.watch`, whose handler
    closes over this row's `Cast` and so has somebody else's `trigger`.

    **`Window.BEFORE`, and that is the whole of the care this row needs.**
    `events.Bus.emit` runs BEFORE, then the resolve callback, then AFTER,
    and `skills.check` passes `finish` as that callback -- `finish` is what
    computes `total` and `success` from `natural`. `c.reroll_check` assigns
    `natural` and recomputes nothing (its `boost_check` call reads
    `c.trigger`, not the `ev=` it was handed, so it is a no-op here). So a
    reroll in the AFTER window changes the die and leaves the outcome
    settled on the old one: the check is announced as rerolled and comes
    out the same. **A sibling in the tree does it that way and is inert for
    this reason** -- see the report against `items/consumable.py`'s
    `bad_check`. Rerolling here instead lets `finish` settle `success` from
    the new die.

    The two watchers then compose in the printed order without being
    sequenced: this one changes the die, `finish` settles the outcome, and
    `slip` below reads that settled value in the ordinary window.

    `keep="new"` is the card's "you must use the second result".

    **Offered rather than taken, with the printed die as the default.** In
    this window `success` is not settled yet, so the sibling's trick --
    reroll only a check that failed -- is not available, and choosing a
    threshold off `natural` would be inventing policy in a row. So it is a
    `c.may`, and a headless fight keeps the first die.

    **The card narrows to checks "made to gain combat advantage" and this
    does not.** That circumstance is #785, which nothing rolls yet;
    `SkillCheck.target` is the field intended for it. The `+3` and the
    `slip` handler have always been at the wide "any bluff check" grain, so
    the reroll joins them there rather than introducing the approximation.
    Narrowing all three is one change against #785, not three."""
    me = c.me
    c.bonus("skill:bluff", 3, on=me, until=When.ENCOUNTER)

    def retry(ev: Any) -> None:
        if ev.actor != me or ev.skill != "bluff":
            return
        if c.may("reroll the check, and use the second result",
                 who=me, default=False):
            # Once per check by construction: `c.watch` does not re-enter a
            # handler on an event it caused, and a reroll announces
            # `Rerolled` rather than a second `SkillCheck`.
            c.reroll_check(ev=ev, keep="new")

    c.watch(SkillCheck, retry, on=me, until=When.ENCOUNTER,
            window=Window.BEFORE, label=f"{c.ref} reroll")

    def slip(ev: Any) -> None:
        if ev.actor == me and ev.skill == "bluff" and ev.success:
            c.shift(1)

    c.watch(SkillCheck, slip, on=me, until=When.ENCOUNTER)


@power("f1715", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1715(c: Cast) -> None:
    """The damage context carries `opportunity`, which is the one thing
    it does carry about how the attack was made."""
    me = c.me

    def beside_a_hurt_friend(ctx: dict[str, Any]) -> bool:
        if not ctx.get("opportunity", False):
            return False
        return any(
            c.adjacent(to=a) and c.bloodied(on=a)
            for a in allies(c.world, me) if a != me
        )

    c.bonus("damage", c.cha_mod, on=me, until=When.ENCOUNTER,
            when=beside_a_hurt_friend)


@power("f1721", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1721(c: Cast) -> None:
    """*"When making a melee basic attack, you can choose to take a -2
    penalty to your attack roll to add the rattling keyword to your
    attack."*

    **The choice is per swing, and this row used to lay both halves for
    the whole encounter.** That was the clause the marker named -- "the
    trade is still taken rather than offered" -- and it was wider than
    print in both directions at once: every melee basic rattled, and
    every melee basic took the -2, whether the trade was worth paying on
    that swing or not.

    Two things had to arrive for the printed sentence, and both are
    #1513:

    * `c.may(worth_it=)`. A *paid* option has no safe default. The 12
      `default=False` sites are all "pay a real cost", and a headless
      `World.decide` takes the first option -- so declined by default a
      dealt feat is drawable and inert, and accepted by default the -2 is
      paid in every fight for a benefit nothing weighed. `worth_it` sets
      the **order** rather than the answer, so a real player is still
      offered both.
    * `c.rattling(when=)`. `c._rattle` read the modifier with no context,
      which this note had measured and taken as the end of the road. It
      carries `power` and `target` now, so the keyword can be held for
      the one swing it was bought for.

    **What judges it: whether the target is already rattled.** The whole
    of the word is -2 to that creature's attack rolls until the end of
    the attacker's next turn, so buying it twice on one victim pays the
    -2 for nothing. `c.rattled(on=)` is the existing reader and the
    judgement is that and nothing more -- deliberately, because anything
    weighing the two -2s against each other is AI policy and does not
    belong in a row.

    **The keyword is held to this swing's victim, not to the swing.** A
    melee basic has one target, so the two come to the same thing here,
    and `target` is what `_rattle`'s context can actually name -- there
    is no attack identity on the event to key it under.

    The -2 is `once=True`, spent on the roll it was bought for, and the
    penalty still names the melee basic by ref rather than `_melee_power`
    so the two halves cannot drift apart the way they used to."""
    me = c.me
    paid: set[int] = set()

    def bought_for(ctx: dict[str, Any]) -> bool:
        """Was the -2 paid for a blow on this creature?"""
        return ctx.get("power") == BASIC_MELEE and ctx.get("target") in paid

    def offer(ev: AttackDeclared) -> None:
        if ev.attacker != me or ev.power != BASIC_MELEE:
            return
        victim = ev.target
        if not c.may(
            "take -2 on this swing to rattle it", on=victim,
            worth_it=lambda: not c.rattled(on=victim),
        ):
            return
        paid.add(victim)
        # Spent on the roll this handler stands in front of.
        c.penalty("attack", 2, on=me, until=When.EONT, once=True)

    # **`Window.BEFORE`, and the default cost a wrong reading first.**
    # `AttackDeclared` is emitted with the roll as its continuation, and
    # the AFTER window runs once that continuation is done -- so a
    # penalty laid there is laid after the d20 and pays nothing. The
    # keyword half still worked, because `c._rattle` is reached from
    # `c.damage` later still, so the row looked finished from one side.
    # Caught by a plant: armed and unarmed read the same bonus.
    c.watch(AttackDeclared, offer, until=When.ENCOUNTER, on=me,
            window=Window.BEFORE, label=c.ref)
    c.rattling(melee=True, on=me, until=When.ENCOUNTER, when=bought_for)


@power("f1772", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("w3621",))
def f1772(c: Cast) -> None:
    """The damage half plays and the grant is header data. One superior
    heavy blade stands for the printed list, which is that group plus
    two weapons already in it."""
    me = c.me
    c.bonus("damage", 2, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: _wielding_group(c, "heavy blade"))


def _under_a_primal_shape_or_rage(c: Cast) -> bool:
    """Is a live effect on me one a rage or a primal polymorph laid?

    The reader the old marker asked for, and it needed no new engine
    symbol: `durations.keywords_of` turns an effect's label back into the
    keywords of the row that laid it -- the label leads with that ref --
    so the question is one pass over what is standing on the caster.

    **Wider than `Effects.stance_of`, deliberately.** A rage is a stance
    and a polymorph is not -- `c.form` lays an ordinary hold -- so asking
    only for the stance would have answered half the printed sentence.
    "Primal polymorph" is the two keywords together, which is why it is a
    subset test rather than either word alone.
    """
    for held in c.world.effects.of(c.me):
        words = keywords_of(held.label)
        if Keyword.RAGE in words or {Keyword.POLYMORPH, Keyword.PRIMAL} <= words:
            return True
    return False


@power("f1865", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1865(c: Cast) -> None:
    """The flat +1 plays. The increase to +2 turns on standing inside a
    primal polymorph or a rage.

    Laid as a second **feat** bonus rather than as an extra point on the
    first: same-kind bonuses do not add, the larger applies, so the pair
    reads 1 or 2 and never 3. That is what "the bonus increases to +2"
    says, and a `+1` stacked on a `+1` would have said something else."""
    c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER, kind="feat")
    c.bonus("speed", 2, on=c.me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: _under_a_primal_shape_or_rage(c))


@power("f1868", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1868(c: Cast) -> None:
    me = c.me

    def unseen_and_hurt(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        return (
            who is not None
            and c.bloodied(on=who)
            and c.is_hidden(from_=who)
        )

    c.bonus("damage", 3, on=me, until=When.ENCOUNTER, kind="feat",
            when=unseen_and_hurt)


@power("f1937", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1937(c: Cast) -> None:
    """Beast form is a live shape rather than a condition, so the gate is
    `forms.in_beast_form` -- the same question the druid's own rows are
    gated on. Imported inside the body: `content.feats` is loaded before
    `content.powers` and a module-level import would invert that."""
    from combat_engine.content.powers.druid.forms import in_beast_form

    me = c.me
    c.bonus("speed", 1, on=me, until=When.ENCOUNTER,
            when=lambda ctx: in_beast_form(c.world, me))


@power("f1973", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1973(c: Cast) -> None:
    """"In two hands" is not recorded, but it is implied: a versatile
    weapon is in two hands exactly when the other hand is free, so no
    shield and no second weapon is the same question asked from the
    only side `Gear` answers."""
    me = c.me
    c.bonus(
        "damage", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            c.wielding("versatile")
            and not c.wielding("shield")
            and not c.wielding("two-weapon")
        ),
    )


@power("f2012", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2012(c: Cast) -> None:
    """At or below 0 and still up, which only a character can be --
    `Health.dies_at_zero` is what keeps a monster from ever qualifying,
    so this reads the hit points directly rather than `c.bloodied`."""
    me = c.me

    def down_but_up(ctx: dict[str, Any]) -> bool:
        health = c.world.get(me, Health)
        return health is not None and health.hp <= 0

    c.bonus("attack", 2, on=me, until=When.ENCOUNTER, when=down_but_up)
    for defence in ALL_DEFENCES:
        c.bonus(defence, 2, on=me, until=When.ENCOUNTER, when=down_but_up)


@power("f2037", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2037(c: Cast) -> None:
    """"Currently affected by your f2023b" is the named hold that row
    lays, found through `c.suffering`. An untyped +4: the card prints no
    word in front of "bonus"."""
    me = c.me

    def charmed_and_bladed(ctx: dict[str, Any]) -> bool:
        who = ctx.get("target")
        if who is None or who not in c.suffering("f2023b"):
            return False
        if not _melee_power(ctx):
            return False
        return struck_with(c.world, me, ctx, "light blade", "heavy blade",
                           implement=True)

    c.bonus("damage", 4, on=me, until=When.ENCOUNTER,
            when=charmed_and_bladed)


@power("f2095", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2095(c: Cast) -> None:
    """The widening half is writable now: `rt:r5-t0` is declared
    and lays +5 `kind="racial"` on saves whose effect carries the fear
    keyword, so the same bonus under the same kind covers the two extra
    cases the card adds. Two of a kind do not stack and the larger wins,
    which is right -- one save is never both.

    The save context carries `keywords`, `ongoing` and `dtype`, which is
    the whole of "charm effects and ongoing psychic damage".
    """
    me = c.me
    c.bonus(WILL, 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: c.bloodied(on=me))

    def charm_or_psychic(ctx: dict[str, Any]) -> bool:
        if Keyword.CHARM in ctx.get("keywords", frozenset()):
            return True
        return bool(ctx.get("ongoing")) and DamageType.PSYCHIC in types_in(ctx)

    c.bonus("save", 5, on=me, until=When.ENCOUNTER, kind="racial",
            when=charm_or_psychic)


@power("f1771", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1771(c: Cast) -> None:
    """The saving throw context carries `conditions`, which is what the
    printed narrowing is actually about -- gating on the effect's label
    would match whatever string the row that laid it chose.

    The second wind's half is a watcher rather than a declared trigger,
    because the saving throw bonus has to be standing from the start of
    the fight and a triggered row is not armed until it fires."""
    me = c.me
    pet = c.companion()
    if pet is None:
        return
    guarded = {Condition.DAZED, Condition.DOMINATED, Condition.STUNNED}
    c.bonus(
        "save", 2, on=pet, until=When.ENCOUNTER,
        when=lambda ctx: bool(guarded & set(ctx.get("conditions", ()))),
    )

    def winded(ev: SecondWind) -> None:
        beast = c.companion()
        if ev.actor == me and beast is not None:
            c.shift(3, who=beast)

    c.watch(SecondWind, winded, on=me, until=When.ENCOUNTER)


@power("f1860", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1860(c: Cast) -> None:
    """A trait with a watch. The bonus has to be a standing modifier so
    it is in place when the charge is rolled; the penalty it is paid for
    can only be laid once a charge has been declared, and
    `AttackDeclared` carries `charge` as a plain attribute."""
    me = c.me
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("charge", False))

    def expose(ev: Any) -> None:
        if ev.attacker == me and getattr(ev, "charge", False):
            c.penalty(AC, 2, on=me, until=When.SONT)

    c.watch(AttackDeclared, expose, on=me, until=When.ENCOUNTER)


# -- triggered rows ---------------------------------------------------------


@power("f1703", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an ally within 3 squares drops to 0 hit points or fewer",
       on=Trigger(Dropped, lambda w, me, ev: (
           ev.actor != me
           and team(w, ev.actor) == team(w, me)
           and distance_between(w, me, ev.actor) <= 3
       ), "an ally within 3 squares drops"))
def f1703(c: Cast) -> None:
    """`team` directly rather than `query.allies`: a dropped creature is
    filtered out of the live lists, so the obvious spelling is false
    exactly when this row should fire."""
    c.temp_hp(5, on=c.me)


@power("f1714", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you succeed on a saving throw",
       on=Trigger(SavingThrow, lambda w, me, ev: (
           ev.actor == me and ev.saved
       ), "you succeed on a saving throw"))
def f1714(c: Cast) -> None:
    """"The next ally to make a saving throw" is one grant shared by the
    whole set, and `once=` is per effect -- so the bonus is laid on
    everybody in range and the set is closed by hand the moment one of
    them rolls.

    `SavingThrow` is announced after the throw, which is what makes this
    work: the roller has already had the bonus applied, and ending the
    rest afterwards is the printed "the next ally" and not a lookahead.
    `Effect.first_only` was the marker; `c.end_effect` is the answer."""
    held: dict[int, Any] = {}
    for friend in _near_allies(c, 5):
        hold = c.bonus("save", 4, on=friend, until=When.SONT, once=True)
        if hold is not None:
            held[friend] = hold

    def spent(ev: Any) -> None:
        if ev.actor not in held:
            return
        for hold in held.values():
            c.end_effect(hold)
        held.clear()

    c.watch(SavingThrow, spent, on=c.me, until=When.SONT)


@power("f1717", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you spend an action point",
       on=Trigger(ActionPointSpent, lambda w, me, ev: (
           ev.actor == me and ev.cost is ActionType.STANDARD
       ), "you spend an action point for a standard action"))
def f1717(c: Cast) -> None:
    """"To make an attack" is read as the standard action a point buys:
    `ActionPointSpent` carries the cost and nothing about what the extra
    action was then spent on."""
    c.temp_hp(3 + c.cha_mod, on=c.me)


@power("f1837", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1837(c: Cast) -> None:
    """A trait with a watch rather than a declared trigger. "The first
    time you are bloodied during an encounter" is `once=True` on the
    watch, which is spent only when the handler actually does something;
    a declared `ENCOUNTER` trigger would be spent by the first firing
    whether it paid out or not. The skill half is not a fight."""
    me = c.me

    def rally(ev: Any) -> None:
        if ev.actor != me:
            return
        for who in (me, *_near_allies(c, 10)):
            for defence in ALL_DEFENCES:
                c.bonus(defence, 1, on=who, until=When.EONT)

    c.watch(Bloodied, rally, on=me, until=When.ENCOUNTER, once=True)


@power("f1850", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you bloody a creature",
       on=Trigger(DamageApplied, lambda w, me, ev: (
           ev.source == me
           and (h := w.get(ev.target, Health)) is not None
           and ev.hp <= h.max_hp // 2 < ev.hp + ev.amount
       ), "you bloody a creature", creature=True))
def f1850(c: Cast) -> None:
    """`Bloodied` announces the crossing but not who caused it, so the
    question is asked of `DamageApplied`, which carries both the source
    and the hit points either side of the blow."""
    for defence in ALL_DEFENCES:
        c.bonus(defence, 1, on=c.me, until=When.EONT)


@power("f1870", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1870(c: Cast) -> None:
    """Same shape as f1837: a trait whose once-per-encounter half is
    `once=True` on the watch. `dice=` on a bonus is the extra-damage-die
    shape.

    "The type you initially chose for your p1448 racial power" is the
    build choice `breath_type` is the reader for. A character whose build
    recorded none leaves the die untyped, which is what it was before
    there was anywhere to put a type.

    **The reading moved, and the sentence above it used to name the wrong
    store.** The breath's chosen type is `option:p1448:<type>`, read with
    `c.chosen_option`; `c.element` reads `element:<type>`, written from
    `leg.element` on 5 of 107 build legs and **never from a race**. So
    this asked a question that is `None` for every `r1` character who is not
    also an elemental sorcerer. `#1325` repointed `p1448` itself and
    `breath_type` is where that reading now lives. `#1630`."""
    me = c.me
    element = breath_type(c, on=me)

    def flare(ev: Any) -> None:
        if ev.actor == me:
            c.bonus("damage", 0, dice="1d8", on=me, until=When.EONT,
                    dtype=element)

    c.watch(Bloodied, flare, on=me, until=When.ENCOUNTER, once=True)


@power("f1871", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you daze or stun an enemy",
       on=Trigger(ConditionApplied, lambda w, me, ev: (
           ev.source == me
           and ev.condition in (Condition.DAZED, Condition.STUNNED)
           and Keyword.PRIMAL in keywords_of(ev.power)
       ), "you daze or stun an enemy with a primal power"))
def f1871(c: Cast) -> None:
    """Written: the event names the row that applied the condition now.

    The note here said `ConditionApplied` "names the source, the target and
    the condition and never the row that applied it, so 'with a primal
    power' cannot be asked -- the push follows any daze or stun of the
    caster's". That was the state and it was too generous: a druid dazing
    with anything at all got the push.

    `ConditionApplied.power` is the ref, taken from `Effect.by` where the
    effect was laid, so the keyword is a lookup. Same shape as
    `Bloodied.power` and `Dropped.power` -- three events making the same
    argument.

    **`""` has to read as "no keyword" and does.** A grab imposes its
    condition through `relations.py`, which holds no effect and so knows no
    row, so a gate on a keyword must not fire there. `durations.keywords_of` already takes a
    ref string and answers the empty set for one it cannot resolve -- no new
    reader was needed, which is the third time today a reader I was about to
    write turned out to exist."""
    c.push(1, on=c.trigger.target)


@power("f1940", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="the start of your turn",
       on=Trigger(TurnStart, lambda w, me, ev: (
           ev.actor == me and not ev.ghost
       ), "your turn starts"))
def f1940(c: Cast) -> None:
    """An early saving throw. The end-of-turn throw the effect gets
    anyway is the durations clock's and is untouched, which is exactly
    the printed "you still make a saving throw at the end of your
    turn"."""
    c.save(on=c.me)


@power("f1979", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you fall",
       on=Trigger(Fell, lambda w, me, ev: ev.actor == me, "you fall"))
def f1979(c: Cast) -> None:
    """Ten feet is two squares, and `Fell.soften` is the field the rule
    is subtracted from -- `c.cushion` adds to it."""
    c.cushion(2)


# -- the granted pairs ------------------------------------------------------


_granted("f1706", "f1706b")


@power("f1706b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="you roll damage for a melee attack")
def f1706b(c: Cast) -> None:
    """The printed trigger is deliberately **not** declared. A damage
    reroll is read where the dice are rolled, not off `DamageRolled` --
    that event carries a total with no dice behind it, as
    `c.reroll_damage` says outright -- so a row declared on it would
    answer after the only moment it could act. Used as the free action
    it is, ahead of the swing, the effect is in place for the roll.

    **The melee narrowing is written, not dropped.** The old marker said
    `c.reroll_damage(melee=)`; the verb's `keyword=` is that narrowing
    under another name -- it hangs the hold on
    `damage_twice_higher:<word>` and `_rolls_twice` asks the *rolling*
    row whether it carries the word, and `Keyword.MELEE` is one of
    them."""
    c.reroll_damage(on=c.me, until=When.EOT, keyword=Keyword.MELEE)


_granted("f2010", "f2010b")


@power("f2010b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=CloseBurst(1), target=NO_TARGET,
       keywords=[Keyword.DIVINE, Keyword.ZONE], group=CHANNEL_DIVINITY,
       trigger="you hit an enemy with an attack",
       on=Trigger(Hit, lambda w, me, ev: ev.attacker == me,
                  "you hit an enemy", creature=True))
def f2010b(c: Cast) -> None:
    """"Heavily obscured" is `blocks_sight`: the squares stop sight
    through them, which is the whole mechanical content of the phrase."""
    c.zone(c.area(), until=When.SONT, blocks_sight=True)


_granted("f2014", "f2014b")


@power("f2014b", level=1, cls="", usage=ENCOUNTER, action=REACTION,
       reach=Ranged(10), target=ONE_ALLY,
       keywords=[Keyword.DIVINE, Keyword.TELEPORTATION],
       group=CHANNEL_DIVINITY,
       trigger="an attack bloodies an ally within range",
       on=Trigger(Bloodied, lambda w, me, ev: (
           ev.actor != me
           and team(w, ev.actor) == team(w, me)
           and distance_between(w, me, ev.actor) <= 10
       ), "an ally within range is bloodied"))
def f2014b(c: Cast) -> None:
    """The target is the triggering ally, read off the event rather than
    chosen: `Bloodied` carries `actor` and it is the only creature this
    row may aim at."""
    friend = c.trigger.actor
    pick = c.choose(["teleport", "insubstantial"], "which half")
    if pick == "insubstantial":
        c.insubstantial(on=friend, until=When.SONT)
    else:
        c.teleport(3, who=friend)


_granted("f1713", "f1713b", swap=Swap(16, utility=True))


@power("f1713b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Wall(8, 20), target=NO_TARGET,
       keywords=[Keyword.ARCANE, Keyword.CONJURATION])
def f1713b(c: Cast) -> None:
    """A wall that herds rather than blocks: `solid=False` because a
    creature may walk into it, `difficult=True` for the extra cost to
    enter.

    The price the card charges is paid: `c.dismiss_companion` takes the
    familiar off the board, which is what "your familiar is destroyed"
    comes to. It was dropped as `c.destroy(familiar=)` -- that verb
    destroys a carried *item* -- and the row was quietly free.

    Still dropped: the -2 for attacking through the wall. The geometry is
    not the problem and the note saying it was has been corrected twice
    now -- `resolve`'s attack context carries `attacker` and `target`,
    and `c.line` and `Barrier.zone` are both readable, so "inside or on
    the other side" is computable here.

    **And "every zone verb runs the other way" was wrong too.** That
    reading named `c.cover_in` beside `c.grants_in` as if both modified
    the occupant's own rolls. `c.grants_in` does; `c.cover_in` does the
    opposite -- it lays a `kind="cover"` modifier that
    `query._carried_cover` reads back, and `resolve` subtracts it from
    whoever is **shooting at** the occupant, which is the printed -2 to
    the square. So there is a near-miss where the note claimed an
    absence, and the honest reason for leaving it is narrower:

    * cover is taken as the **max** against traced cover and
      concealment, where a printed penalty adds -- a target already
      behind a pillar would get nothing from the wall;
    * `cover_waived` zeroes it, so a `c.ignore_cover` row walks past a
      penalty this card gives it no leave to waive;
    * it makes the occupant *have cover*, which other cards read as a
      target condition (`query.py`'s "cover or concealment" half), so
      granting it pays out sentences this one does not print.

    `c.grants_in` with +2 to the four defences is the other near-miss
    and fails the same way round: identical at the roll, but every other
    reader of a defence moves with it, and it shelters the caster's own
    enemies standing in the wall from the caster's team, which the card
    does not say. Both cover only the squares *inside*, never the half
    the printed sentence is distinctive for.

    So the symbol is re-pointed off `c.penalty(through_zone=)`, which
    asked for a keyword on a **per-creature** verb: `c.penalty` lands on
    one creature, so writing it that way means a modifier on each enemy
    standing about when the wall goes up -- what `c.grants_in`'s own
    docstring calls a zone that has stopped being a zone, missing every
    enemy that arrives later and outliving a wall that is destroyed
    early, since the wall has `Health`. The shape wanted is the mirror
    of the `_in` family: one modifier held on the zone that lands on
    whoever **aims into or through** it.

    **The penalty is written now, the `m238a3` way**, and the symbol
    above is kept for the one thing that shape still cannot do. A gated
    `c.penalty` on each enemy asks the board at *roll* time -- so a
    target that walks into the wall, and a wall destroyed early, are both
    answered without anybody watching the crowd. What it misses is an
    enemy that **joins the board after the wall goes up**: it was not in
    `c.enemies()` when the loop ran, so it carries no modifier. That is
    exactly the loss the zone-held form closes, and it is the same loss
    `m238a3` already accepts -- a Sustain Minor wall standing over
    several rounds is the row where it is most likely to show.

    One penalty and one label, unlike `m238a3`'s two: that card prints
    two sentences that both hold at once, and this prints one condition
    with an "or" in it. Two labels here would double a single printed -2.

    **"On the other side" is the line, not a half-plane.** `c.line` is
    the board's own straight run between two squares, so a shot whose
    path crosses a wall square is through it, and the arithmetic stays
    where diagonals are already counted properly.

    **`extra_cost=2` rather than `difficult=True`, which is a fix.** That
    word is worth exactly one extra square and the card charges two, so
    the row was understating a printed cost. The two are not laid
    together -- `World.crossing` takes the larger, and passing both reads
    as a row that meant to stack them. The same correction, with the same
    reasoning, as `m2090a4`, which was the whole of *its* dropped clause.
    And the card never prints the words for rough ground, so these squares
    are not that category -- which matters both ways round: a creature
    that crosses rough ground free still pays this, and a row asking
    whether its target stands in difficult terrain does not find it."""
    if c.familiar() is not None:
        c.dismiss_companion()
    barrier = c.wall(8, extra_cost=2, solid=False, until=When.EONT,
                     sustain=MINOR,
                     height=4,)

    # **Held on the ZONE now, which closes the one loss the per-enemy
    # shape had.** This was `c.penalty` in a loop over `c.enemies()` --
    # the `m238a3` shape -- and the gate above was its geometry. That
    # answered a target walking into the wall and a wall destroyed early,
    # because it asked at roll time; what it could not answer was an
    # enemy that **joins the board after the wall goes up**, since it was
    # not in `c.enemies()` when the loop ran.
    #
    # `c.penalty_into` is the mirror of the `_in` family: one modifier on
    # the region, landing on whoever aims into or through it, with no
    # horizon at all. `resolve._aimed_through` does the geometry the
    # closure above used to -- the target standing in the squares, or the
    # traced line crossing them -- so the closure goes with it.
    #
    # No duration to choose either, which the old comment had to reason
    # about: the zone *is* the duration, so a wall that ends or is
    # destroyed takes the penalty with it. #1463.
    # **`side="enemy"`, which the printed line says and the default does
    # not.** The card is *"**enemies** take a -2 penalty to attack rolls
    # against targets inside or on the other side of the wall"*, so the
    # caster's own party shoots through its wall unhindered. The
    # per-enemy loop this replaced got that for free by iterating
    # `c.enemies()`; a zone-held modifier has to be told, and landing it
    # on `"any"` was the one thing the move made WIDER than print.
    c.penalty_into(barrier, 2, side="enemy")

    def herd(ev: Any) -> None:
        if ev.ghost or team(c.world, ev.actor) == team(c.world, c.me):
            return
        if c.adjacent_to(barrier, ev.actor):
            c.slide(3, on=ev.actor)
            c.slowed(on=ev.actor, until=When.EOT)

    c.sustained(barrier, c.watch(TurnStart, herd, on=c.me, until=When.EONT))


# -- the divine multiclass family -------------------------------------------


@power("f1762", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1762(c: Cast) -> None:
    """`c.as_implement` is the printed "any weapon you are proficient
    with counts as an implement". The bonus it forgoes is the weapon's
    proficiency, which the implement path does not apply anyway."""
    c.grant_row("f1762b", on=c.me, until=When.ENCOUNTER)
    c.as_implement(on=c.me)


@power("f1762b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Ranged(5), target=ONE_CREATURE,
       keywords=[Keyword.DIVINE, Keyword.IMPLEMENT, Keyword.RADIANT],
       attack=Attack(WIS, vs=WILL))
def f1762b(c: Cast) -> None:
    """No damage line at all -- the whole Hit is two conditional riders,
    each armed as a one-shot watch. `once=True` on a watch is spent only
    when the handler actually does something, so the guard on the wrong
    creature does not burn either of them."""
    victim = c.target
    if victim is None:
        return
    if not c.strike(plus=_best(c) - c.attack_mod):
        return

    def if_it_moves(ev: Any) -> None:
        if ev.actor != victim:
            return
        mate = c.whom(_near_allies(c, 5), "who may shift", to="guard", optional=True)
        if mate is not None:
            c.shift(1, who=mate)

    def if_it_attacks(ev: Any) -> None:
        if ev.attacker != victim:
            return
        mate = c.whom(_near_allies(c, 5), "who strikes back better", to="aid")
        if mate is None:
            return
        aimed = lambda ctx: ctx.get("target") == victim  # noqa: E731
        c.bonus("attack", 2, on=mate, until=When.EONT, kind="power",
                when=aimed)
        c.bonus("damage", 2, on=mate, until=When.EONT, kind="power",
                when=aimed)

    c.watch(Moved, if_it_moves, on=c.me, until=When.EONT, once=True, waits=True)
    c.watch(AttackDeclared, if_it_attacks, on=c.me, until=When.EONT,
            once=True)


@power("f1763", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1763(c: Cast) -> None:
    """The training half is not a fight; the card is the row."""
    c.grant_row("f1763b", on=c.me, until=When.ENCOUNTER)


@power("f1763b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       keywords=[Keyword.DIVINE, Keyword.WEAPON], attack=Attack(STR, vs=AC))
def f1763b(c: Cast) -> None:
    """"Its next attack roll" is `once=True` on the penalty, which is
    spent by the first roll rather than every roll in the window."""
    best = _best(c)
    if c.strike(plus=best - c.attack_mod):
        c.damage(c.w(), best)
        c.penalty("attack", 2, until=When.EONT, once=True)


_granted("f1760", "f1760b", swap=Swap(3, Usage.ENCOUNTER))


@power("f1760b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       keywords=[Keyword.DIVINE, Keyword.WEAPON], attack=Attack(STR, vs=AC))
def f1760b(c: Cast) -> None:
    """The push answers the target's *declaration*, not its hit, which is
    what "makes an attack that does not include you as a target" means --
    it is paid whether the attack lands or not."""
    victim = c.target
    if victim is None:
        return
    best = _best(c)
    if not c.strike(plus=best - c.attack_mod):
        return
    c.damage(c.w(2), best)

    def riposte(ev: Any) -> None:
        if ev.attacker == victim and ev.target != c.me:
            c.push(2, on=victim)

    c.watch(
        AttackDeclared, riposte, on=c.me, until=When.EONT, once=True,
        action=ActionType.IMMEDIATE_REACTION,
    )


_granted("f1761", "f1761b", swap=Swap(3, Usage.ENCOUNTER))


@power("f1761b", level=1, cls="", usage=ENCOUNTER, action=REACTION,
       reach=Ranged(10), target=ONE_CREATURE,
       keywords=[Keyword.DIVINE, Keyword.IMPLEMENT],
       attack=Attack(WIS, vs=FORT),
       trigger="an enemy within range that you can see hits an ally",
       on=Trigger(Hit, lambda w, me, ev: (
           team(w, ev.attacker) != team(w, me)
           and team(w, ev.target) == team(w, me)
           and distance_between(w, me, ev.attacker) <= 10
       ), "an enemy within range hits an ally"))
def f1761b(c: Cast) -> None:
    """Both creatures come off the event: the target is the attacker and
    the surge goes to whoever it hit."""
    foe = c.trigger.attacker
    hurt = c.trigger.target
    best = _best(c)
    if c.strike(on=foe, plus=best - c.attack_mod):
        c.damage("1d12", best, on=foe)
        c.surge(on=hurt)


_granted("f1764", "f1764b", swap=Swap(9, Usage.DAILY))


@power("f1764b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       keywords=[Keyword.DIVINE, Keyword.RADIANT, Keyword.WEAPON],
       attack=Attack(STR, vs=AC))
def f1764b(c: Cast) -> None:
    """The Aftereffect hangs on the hold's `on_end`, so the daze follows
    the effect ending whichever way it ended. The payout watch runs on
    the encounter clock and checks the hold is still live instead of
    holding a save of its own -- two `SAVE_ENDS` effects would give the
    victim two throws for one printed sentence.

    The shift's destination is no longer dropped: `c.shift` takes `to=`,
    and `movement.shift` does not measure the distance itself, so the
    square is picked out of `reachable_squares` and the reach is honoured
    by the filtering rather than by the verb. No reachable square beside
    the ally means no shift, which is the printed line and not a plain
    shift somewhere else."""
    victim = c.target
    if victim is None:
        return
    best = _best(c)
    if not c.strike(plus=best - c.attack_mod):
        return
    c.damage(c.w(2), best, dtype=DamageType.RADIANT)

    def afterwards() -> None:
        c.dazed(on=victim, until=When.EONT)

    hold = c.world.effects.apply(
        victim, c.me, When.SAVE_ENDS, label=f"{c.ref} radiating",
        on_end=[afterwards],
    )

    def near_it(ev: Any) -> bool:
        return distance_between(c.world, victim, ev.target) <= 3

    def aid(ev: Any) -> None:
        if hold.id not in c.world.effects.live:
            return
        if ev.amount <= 0 or ev.target == victim:
            return
        if team(c.world, ev.target) != team(c.world, c.me):
            return
        c.temp_hp(best, on=ev.target)
        reach = c.speed_of()
        spots = _beside(c, ev.target, c.world.reachable_squares(c.me, reach))
        if spots:
            c.shift(reach, to=spots[0])

    c.watch(DamageApplied, aid, on=c.me, until=When.ENCOUNTER, waits=near_it)


_granted("f1765", "f1765b", swap=Swap(6, utility=True))


@power("f1765b", level=1, cls="", usage=ENCOUNTER, action=INTERRUPT,
       reach=Ranged(5), target=ONE_ALLY, keywords=DIVINE,
       trigger="an ally in range is hit by an attack",
       on=Trigger(AttackRolled, lambda w, me, ev: (
           would_land(w, me, ev)
           and ev.target != me
           and team(w, ev.target) == team(w, me)
           and distance_between(w, me, ev.target) <= 5
       ), "an ally in range is hit"))
def f1765b(c: Cast) -> None:
    """An interrupt, so the defences are up before the attack resolves.

    Landing the shift beside the ally was dropped on the ground that the
    decider picks the square -- it does, but only when `to=` is left off.
    The destination is computed out of `reachable_squares` instead, which
    is also what keeps the 5 honest: `movement.shift` does not measure."""
    friend = c.trigger.target
    spots = _beside(c, friend, c.world.reachable_squares(c.me, 5))
    if spots:
        c.shift(5, to=spots[0])
    for defence in ALL_DEFENCES:
        c.bonus(defence, 3, on=friend, until=When.SONT)


_granted("f1766", "f1766b", swap=Swap(9, Usage.DAILY))


@power("f1766b", level=1, cls="", usage=DAILY, action=FREE,
       reach=CloseBurst(3), target=ONE_ALLY,
       keywords=[Keyword.DIVINE, Keyword.HEALING, Keyword.RADIANT],
       trigger="you hit an enemy",
       on=Trigger(Hit, lambda w, me, ev: ev.attacker == me,
                  "you hit an enemy", creature=True))
def f1766b(c: Cast) -> None:
    """`c.grant_attack`'s own `damage_bonus` is a bare number with no type
    to it, so the extra die is laid as a one-shot typed damage modifier on
    the ally instead and the granted attack spends it. Same arithmetic,
    and the radiant meets a radiant resistance the way it is printed to.

    **The marker on this row was false and nothing had to be written.** It
    said `attack_bonus` was untyped and would stack where the printed
    power bonus would not. `c.grant_attack` lays it as
    `Mod(what="attack", value=attack_bonus, kind="power")` -- typed, and
    typed as the card prints it -- so the row has been getting the right
    bonus the whole time. The `damage_bonus` half of that paragraph is
    still true, which is why the die above is laid by hand."""
    friend = c.target
    if friend is None:
        return
    foe = c.trigger.target
    c.surge(on=friend)
    c.bonus("damage", 0, dice="1d10", on=friend, until=When.EONT, once=True,
            dtype=DamageType.RADIANT,
            when=lambda ctx: ctx.get("target") == foe)
    c.grant_attack(friend, on=foe, attack_bonus=2)


_granted("f1767", "f1767b", swap=Swap(6, utility=True))


@power("f1767b", level=1, cls="", usage=DAILY, action=REACTION,
       reach=Ranged(10), target=ONE_ALLY,
       keywords=[Keyword.DIVINE, Keyword.HEALING],
       trigger="an ally within range is hit by an attack",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.target != me
           and team(w, ev.target) == team(w, me)
           and distance_between(w, me, ev.target) <= 10
       ), "an ally within range is hit"))
def f1767b(c: Cast) -> None:
    """"Regains hit points as if it spent a healing surge" is the surge's
    *value* without the surge, so `c.heal` rather than `c.surge`. The
    mark hangs on a save rather than a turn, which is the printed
    duration and unusual for one.

    The arrival square was dropped as `c.teleport(toward=)`; `to=` says
    it outright, and that verb checks the square is within range and
    stands up under the mover's footprint, so a bad candidate simply
    returns False. The mark is laid whether or not the blink lands --
    the card joins the two with "and", not "and then"."""
    friend = c.trigger.target
    foe = c.trigger.attacker
    c.heal(c.surge_value(of=friend), on=friend)
    for spot in _around(c, foe):
        if c.teleport(10, to=spot):
            break
    c.mark(on=foe, until=When.SAVE_ENDS)


# -- the f2023b family ------------------------------------------------------


@power("f2023", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2023(c: Cast) -> None:
    """The Diplomacy bonus and the ritual are not a fight; the card is."""
    c.grant_row("f2023b", on=c.me, until=When.ENCOUNTER)


@power("f2023b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Ranged(10), target=ONE_CREATURE, keywords=[Keyword.CHARM],
       attack=Attack(INT, vs=WILL, plus=3))
def f2023b(c: Cast) -> None:
    """The named hold is load-bearing: `f2037` and `f2041` in this batch
    ask "a target currently affected by your f2023b", and `c.suffering`
    matches on the label, so without it neither has a question. `f2024`
    and `f2029` print the *hit* as their trigger and declare one on this
    ref instead, so they read the event and not the hold.

    **"Cannot willingly move closer to you" is written.** The old note was
    right that `c.cannot_shift` and `c.no_walk` bar a kind of movement
    rather than a direction; `c.cannot_approach` is the one that bars a
    direction, and it filters the voluntary menu, which is where the printed
    **"willingly"** lives. `When.EONT` because the card clocks both halves
    on the holder's next turn."""
    victim = c.target
    if victim is None:
        return
    best = max(c.int_mod, c.wis_mod, c.cha_mod)
    if not c.strike(plus=best - c.attack_mod):
        return
    c.grants_advantage(on=victim, until=When.EONT)
    c.cannot_approach(on=victim, until=When.EONT)
    c.effect(c.ref, on=victim, until=When.EONT)


@power("f2024", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit a target with f2023b",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.attacker == me and ev.power == "f2023b"
       ), "you hit with f2023b", creature=True))
def f2024(c: Cast) -> None:
    """`to="team"` is one relation per beneficiary held on a single
    effect, so they all end together with the power's own duration."""
    c.grants_advantage(on=c.trigger.target, to="team", until=When.EONT)


@power("f2025", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2025(c: Cast) -> None:
    """**The origin half is back, narrowed to the one row the card names.**

    It had been **deleted**, and the note below records why: `c.cast_from`
    applied to the creature and not to a row, so wherever a familiar
    exists every ranged and area power the character holds was measured
    from it for the whole encounter -- a benefit on every other row the
    character owns, none of which this card mentions. `m5808a0`'s rule
    applies, and a deletion was the right call at the time: a row stronger
    than its printed line is worse than an absent one.

    `rows=("f2023b",)` is the narrowing the marker asked for.
    `dsl._lenders` matches it against the row being measured and fails
    **closed** where no row can be named, which is the same bargain
    `only=` already strikes and for the same reason -- a borrow nobody can
    check is the wide reading.

    Two honest notes carried over from the deletion, because they still
    bound what this is worth. The audit board deals no familiar --
    `c.familiar()` is `None` there -- so the call does not run under the
    instrument; and `cf:wizard-familiar` is itself blocked on
    `chargen.BUILDS`, so a dealt character may have no familiar at all
    today. The clause is correct for anybody who has one and inert for
    everybody else, which is why it is written rather than left out.

    **The provoke waiver is written.** `c.no_provoke` takes a `when=`, and the
    row to be safe while using is named on the card, so the gate is an equality
    on the ref `ctx["why"]` carries."""
    pet = c.familiar()
    if pet is not None:
        c.cast_from(pet, on=c.me, until=When.ENCOUNTER, rows=("f2023b",))
    c.no_provoke(
        on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: str(ctx.get("why", "")).split(" ", 1)[0] == "f2023b",
    )


@power("f2027", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=DIVINE, group=CHANNEL_DIVINITY)
def f2027(c: Cast) -> None:
    """`group=` is what makes this cost a channel divinity use: the
    budget is shared across every such row a character holds, from any
    source, and `uses=1` would only limit this one."""
    c.restore_use("f2023b", on=c.me)


@power("f2041", level=1, cls="", usage=AT_WILL, action=FREE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you miss the target of f2023b",
       on=Trigger(Miss, lambda w, me, ev: ev.attacker == me,
                  "you miss with an attack"))
def f2041(c: Cast) -> None:
    """The narrowing is done in the body rather than the predicate: a
    trigger predicate is handed `(world, me, ev)` and `c.suffering` needs
    a `Cast` to know whose effects to look for."""
    ev = c.trigger
    if ev.target not in c.suffering("f2023b"):
        return
    p = get(ev.power)
    if p is None or p.reach.kind not in MELEE_REACH:
        return
    if not struck_with(c.world, c.me, ev, "light blade", implement=True):
        return
    if c.choose(["shift", "move"], "which") == "move":
        c.move(c.speed_of())
    else:
        c.shift(1)


# -- proficiency and other build-time grants --------------------------------


@power("f1815", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1815(c: Cast) -> None:
    """The grant plays and the twice-per-encounter cap plays with it:
    `c.grant_row` takes a budget now, counts the holder's uses off
    `PowerUsed` and forbids the row when they run out. It is exactly
    what this row needs -- the granted card is an at-will of its own,
    so lent bare it was a free action available every turn rather than
    twice a fight.

    The ref is the one the spec prints. It used to point at a monster
    ability, which was the nearest thing in the tree before the spec
    carried an id for this clause."""
    c.grant_row("p9400", on=c.me, until=When.ENCOUNTER, uses=2)


# -- not a fight ------------------------------------------------------------


@power("f1701", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1701(c: Cast) -> None:
    """Aiding somebody else's skill check, and a language."""


@power("f1828", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1828(c: Cast) -> None:
    """Knowledge checks and a language."""


@power("f1885", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1885(c: Cast) -> None:
    """Knowledge checks and a ritual."""


@power("f1980", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1980(c: Cast) -> None:
    """A sense for something the map does not hold, and a skill bonus."""


@power("f1982", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1982(c: Cast) -> None:
    """A knowledge-check reroll and a skill bonus."""


@power("f2038", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2038(c: Cast) -> None:
    """Ritual mastery and a component waiver."""


@power("f2039", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2039(c: Cast) -> None:
    """Ritual mastery and a component waiver."""


@power("f2040", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2040(c: Cast) -> None:
    """Ritual mastery and a component waiver."""


@power("f2042", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2042(c: Cast) -> None:
    """Ritual mastery and a component waiver."""


@power("f2043", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2043(c: Cast) -> None:
    """Ritual mastery and a component waiver."""


@power("f2044", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2044(c: Cast) -> None:
    """Ritual mastery and a component waiver."""


@power("f2050", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2050(c: Cast) -> None:
    """Martial practices are the out-of-combat half of the ritual
    system."""


@power("f2093", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2093(c: Cast) -> None:
    """A skill bonus and a reroll of that same skill check. Both halves
    are a check rather than a fight, which is what makes this a finished
    row rather than one holding a `dropped`."""
