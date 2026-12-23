"""General feats: the no-class slice, offset 120.

Four shapes carry the batch.

**Racial and psionic riders.** There is still no race, and it does not
matter for the benefit -- the prerequisite is a column `chargen.meets`
enforces at build time. What decides a row is whether the power it rides
on arrives as a **ref**. `p11052`, `p2482`, `p2483`, `p2484`, `p12577`
and `p1747` are refs, so a rider on one is an ordinary `PowerUsed`
trigger. `m4421a6` and `m5139a3` are printed as refs and are **declared
nowhere in the tree**, so a rider on either is written out whole and
marked with the ref it waits for -- f3112 and f3160. Dilettante,
Ferocity, `cf:artificer-f0s0` and the r44 racial powers are named in prose
and carry the usual markers.

**The granted pair.** A feat whose printed benefit is "you gain the
fNNNb power" is a trait that hands the card over. Nine of these are
printed as a *swap* -- "you can swap one 1st-level at-will attack power
for ..." -- and giving a power up is `chargen`'s business, so those hand
the card over and drop the exchange.

**The untiered weapon and defence ladder**, f3119 through f3157. Each
prints "+1 feat bonus to weapon attack rolls you make with an X", and
whether it can be written at all comes down to whether X is one of this
engine's ten weapon groups. Axe, bow, crossbow, heavy blade, implement,
light blade, mace, spear, staff and unarmed are; hammer, orb, sling and
wand are not, and a gate on `group == "orb"` is false in every fight
rather than wrong in an interesting way. Those four carry a marker
naming the group, the way `general_f.f69` does for the hammer.

**Second wind.** Five rows here ride on it and it is an action rather
than a power, so it announces nothing but the surge it spends. That is
the single commonest gap in the batch.
"""

from __future__ import annotations

from typing import Any

from combat_engine.armour import ARMOUR_SPEED
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    DEX,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    ActionPointSpent,
    ActionType,
    AreaBurst,
    Attack,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBurst,
    Condition,
    DamageRolled,
    DamageType,
    Escaped,
    ForcedMove,
    Gear,
    Hit,
    Keyword,
    Melee,
    MeleeOrRanged,
    Miss,
    Moved,
    OpportunityWindow,
    PowerResolved,
    PowerUsed,
    Ranged,
    SavingThrow,
    SecondWind,
    Size,
    SkillCheck,
    SurgeSpent,
    Swap,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    Usage,
    When,
    Window,
    World,
    about_me,
    get,
    power,
)
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.grid import neighbours, spread
from combat_engine.engine.query import (
    Light,
    allies,
    distance_between,
    flankers,
    has_combat_advantage,
    light_level,
    squares,
    team,
)

#: "You can swap one N-level power you know for this one." The card is
#: handed over; giving a power *up* is a build-time exchange.
SWAP = ("chargen.power_swap()",)
#: Which weapons a character may pick up is settled when it is built.
PROFICIENCY = ("chargen.proficiency()",)
#: A racial power or trait the benefit names in prose rather than by ref.
RACIAL = ("c.on_racial_power()",)
#: The three racial powers of `r44`, which the page offers as a choice.
R44 = ("p7441", "p7442", "p7443")
MELEE_REACH = ("melee", "close_burst", "close_blast")
ALL_DEFENCES = (AC, FORT, REF, WILL)
FORCED = ("push", "pull", "slide")


def _best(c: Cast) -> int:
    """"Your highest ability modifier". The header names one ability, so
    the roll carries the difference as `plus=`."""
    return max(c.str_mod, c.con_mod, c.dex_mod, c.int_mod, c.wis_mod, c.cha_mod)


def _used_any(*refs: str):  # noqa: ANN202
    """"A <race> racial power", where the race prints more than one."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power in refs

    return when


def _used(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


def _used_racial(race: str):  # noqa: ANN202
    """"When you use a <race> racial power", without hand-listing the refs.

    Which rows belong to a race is header data: a racial power is declared
    with the race's ref as its class, exactly as a theme row holds a theme's.
    So the question is asked of the registry and a fourth racial power is
    covered the day it lands.
    """

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        row = get(getattr(ev, "power", "") or "")
        return ev.actor == me and row is not None and row.cls == race

    return when


def _in_dim_light(c: Cast):  # noqa: ANN202
    """Is this creature standing in dim light?

    Asked of the board rather than of the attack context the gate is handed,
    which carries nothing about light: `Grid.light` is the painted map and
    `query.light_level` is the reader, worst-wins over a zone that darkens
    the square.
    """

    def dim(_ctx: dict[str, Any]) -> bool:
        return any(
            light_level(c.world, sq) is Light.DIM
            for sq in squares(c.world, c.me)
        )

    return dim


def _group(c: Cast, *groups: str) -> bool:
    """Is the caster holding a weapon of one of those groups?"""
    gear = c.world.get(c.me, Gear)
    return gear is not None and any(w.group in groups for w in gear.held)


def _keyworded(ctx: dict[str, Any], *words: Keyword) -> bool:
    p = get(ctx.get("power", ""))
    return p is not None and all(k in p.keywords for k in words)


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


def _implement(c: Cast, *refs: str) -> bool:
    """Which implement, by ref. The seven share one group, so `_group`
    cannot tell a wand from an orb and these cards name exactly one."""
    gear = c.world.get(c.me, Gear)
    return gear is not None and any(w.ref in refs for w in gear.held)


def _weapon_attack(c: Cast, *groups: str):  # noqa: ANN202
    """"Weapon attack rolls you make with an X", as an attack-context gate."""

    def gate(ctx: dict[str, Any]) -> bool:
        gear = c.world.get(c.me, Gear)
        if gear is not None and gear.barehanded(ctx.get("power") or ""):
            return False
        return _keyworded(ctx, Keyword.WEAPON) and _group(c, *groups)

    return gate


def _laid_by(c: Cast, who: int, *refs: str) -> Any:
    """The live effect one of those rows laid on that creature, or None.

    An effect's label starts with the ref of the row that laid it, which
    `durations.keywords_of` leans on too -- so "while you benefit from
    pNNNN" and "the hold your infusion left" are both readable without a
    verb of their own.
    """
    for eff in c.world.effects.of(who):
        if eff.label.split()[:1] and eff.label.split()[0] in refs:
            return eff
    return None


def _own_ranged_use(c: Cast, ev: Any, *groups: str) -> bool:
    """A window this creature's own ranged or area attack opened.

    `dsl._survive_provoking` stamps the row's ref into `why`; a window
    opened by movement names no row, so a declared ref is the whole test
    of "for doing so". Which weapon is in hand answers the rest.
    """
    first = ev.why.split()[0] if ev.why else ""
    return (
        ev.provoker == c.me
        and get(first) is not None
        and _group(c, *groups)
    )


# -- the r7 batch: a granted card and a swapped at-will, four times ---------


_granted("f2901", "f2901b")


def _melee_weapon(ctx: dict[str, Any]) -> bool:
    """A melee weapon attack, read off the row the damage context names."""
    p = get(ctx.get("power", ""))
    return (p is not None and p.reach.kind == "melee"
            and Keyword.WEAPON in p.keywords)


@power("f2901b", level=1, cls="", usage=DAILY, action=MINOR,
       reach=Melee(1), target=SELF, keywords=[Keyword.POISON])
def f2901b(c: Cast) -> None:
    """"One weapon" is `c.apply_poison`, which is the printed target line
    itself: the hold names the weapon that was coated and checks the blow
    against it, so the burn rides that blade rather than whatever is
    swung next. `escalate` is the "each failed saving throw" clause: it
    is handed the live effect and rewrites its burn."""

    def worse(eff: Any) -> None:
        amount, dtype = eff.ongoing
        eff.ongoing = (min(20, amount + 5), dtype)

    def envenom(ev: Any) -> None:
        c.condition(
            on=ev.target, until=When.SAVE_ENDS,
            ongoing=(5, DamageType.POISON), escalate=worse,
        )

    c.apply_poison(envenom, until=When.ENCOUNTER)


@power("f2902", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3662",), swap=Swap(1, Usage.AT_WILL))
def f2902(c: Cast) -> None:
    """The card is handed over here, and the weapon it is fired from rolls a
    d6 rather than a d4.

    The two build-time clauses are header data: the blowgun `chargen` deals,
    and the at-will it is traded for. The die was the dropped clause, and it
    is a field on the `Weapon` rather than on any row -- so `c.weapon_dice`
    rather than `c.change_dice`, edited on the character's own copy. The ref
    is the one the header already names, so there is nothing to guess."""
    c.grant_row("f2902b", on=c.me, until=When.ENCOUNTER)
    c.weapon_dice("1d6", ref="w3662", on=c.me)


@power("f2902b", level=1, cls="", usage=AT_WILL, action=STANDARD,
       reach=Ranged(10), target=ONE_CREATURE,
       keywords=[Keyword.POISON, Keyword.WEAPON], attack=Attack(DEX, vs=AC))
def f2902b(c: Cast) -> None:
    """"If the target is already slowed it is immobilized instead" is
    asked before the slow lands, or the row would always immobilise."""
    best = _best(c)
    if not c.strike(plus=best - c.attack_mod):
        return
    already = c.is_(Condition.SLOWED)
    c.damage(c.w(), 0)
    c.damage(0, best, dtype=DamageType.POISON)
    if already:
        c.immobilized(until=When.EONT)
    else:
        c.slowed(until=When.EONT)


_granted("f2903", "f2903b")


@power("f2903b", level=1, cls="", usage=AT_WILL, action=MOVE,
       reach=PERSONAL, target=SELF)
def f2903b(c: Cast) -> None:
    """A swim the length of your speed, and the waiver.

    *"Until the end of your next turn, you take no penalties to attack
    rolls during aquatic combat for using a weapon other than a spear or
    crossbow."*

    **Written, and the note it replaces was stale.** It read: *"`c.terrain`
    only answers whether the fight is aquatic -- there is no penalty
    attached to it to waive."* `#949` attached one:
    `resolve._underwater` charges the printed DMG p.45 modifiers, the
    weapon -2 among them, so there is something to take off now.

    **No `ref=`, which is the width this card prints.** It waives the
    penalty for *any* weapon other than a spear or crossbow, where
    `i3050x1` waives it for one weapon and passes its own ref. One verb,
    two widths, and the gate is open here because the sentence names no
    weapon.

    `When.EONT` because the card says *"until the end of your next
    turn"* -- the swim is the move action and the waiver outlasts it."""
    c.move(c.speed_of(), at="swim")
    c.no_underwater_penalty(on=c.me, until=When.EONT)


@power("f2904", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3660",), swap=Swap(1, Usage.AT_WILL))
def f2904(c: Cast) -> None:
    """All three clauses. The weapon table keys on the ref, so the +1 is
    narrowed to the net rather than widened to the flail group it is
    filed under -- which would have paid a spiked chain as well."""
    me = c.me
    c.grant_row("f2904b", on=me, until=When.ENCOUNTER)
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER,
            when=lambda ctx: _keyworded(ctx, Keyword.WEAPON)
            and _implement(c, "w3660"))


@power("f2904b", level=1, cls="", usage=AT_WILL, action=STANDARD,
       reach=MeleeOrRanged(1, 10), target=ONE_CREATURE,
       keywords=[Keyword.WEAPON], attack=Attack(DEX, vs=AC))
def f2904b(c: Cast) -> None:
    """The two halves of the rider differ by branch, which is what
    `c.ranged` is for -- the keywords say nothing, because the same row
    is thrown and swung."""
    best = _best(c)
    if not c.strike(plus=best - c.attack_mod):
        return
    victim = c.target
    c.damage(c.w())
    c.grab()
    if c.ranged:
        c.pull(1, on=victim)
    else:
        c.slide(1, on=victim)


_granted("f2905", "f2905b")


@power("f2905b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=PERSONAL,
       target=NO_TARGET, keywords=[Keyword.HEALING],
       trigger="an enemy would deal fire or radiant damage to you",
       on=Trigger(DamageRolled, lambda w, me, ev: (
           ev.target == me
           and ev.dtype in (DamageType.FIRE, DamageType.RADIANT)
           and ev.source is not None and ev.source != me
           and team(w, ev.source) != team(w, me)
       ), "an enemy would deal fire or radiant damage to you"))
def f2905b(c: Cast) -> None:
    """The healing is the damage *before* it is reduced, so the amount is
    read off the event first and `c.reduce` zeroes it afterwards."""
    ev = c.trigger
    was = ev.amount
    c.reduce(was, ev)
    c.heal(was, on=c.me)


@power("f2906", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, swap=Swap(1, Usage.AT_WILL))
def f2906(c: Cast) -> None:
    """A standing modifier and a granted card on one row, which is fine:
    the grant is a line of the body, not a trigger. Being mounted is
    asked per blow -- a rider is unhorsed mid-fight."""
    me = c.me
    c.grant_row("f2906b", on=me, until=When.ENCOUNTER)
    c.bonus(
        "attack", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: c.mount() is not None,
    )


@power("f2906b", level=1, cls="", usage=AT_WILL, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       keywords=[Keyword.RADIANT, Keyword.WEAPON], attack=Attack(DEX, vs=AC))
def f2906b(c: Cast) -> None:
    best = _best(c)
    if c.strike(plus=best - c.attack_mod):
        c.damage(c.w(), best, dtype=DamageType.RADIANT)
        c.penalty("attack", 2, until=When.SONT)


_granted("f2907", "f2907b")


@power("f2907b", level=1, cls="", usage=DAILY, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=[Keyword.STANCE])
def f2907b(c: Cast) -> None:
    """All three clauses. The forced-movement one is unconditional; the other two
    are gated on being bloodied, so both are laid as gated modifiers rather than
    as flat resistance and a flat immunity.

    `c.immune` takes a `when=` now, and the gate is about the caster's own state
    rather than about what is arriving -- which is why this one is writable where
    `f924`'s "caused by cold powers" is not: the immunity context carries `cond`,
    `target` and `source`, and no power."""
    me = c.me
    c.stance(on=me, label=c.ref)
    c.resist_forced(2, on=me, until=When.STANCE)
    c.resist(5, on=me, until=When.STANCE, when=lambda ctx: c.bloodied(on=me))
    c.immune(Condition.PRONE, on=me, until=When.STANCE,
             when=lambda ctx: c.bloodied(on=me))


@power("f2908", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, swap=Swap(1, Usage.AT_WILL))
def f2908(c: Cast) -> None:
    """The extra die is hung on `ActionPointSpent` rather than declared,
    because the row also hands over a card -- a declared trigger would
    mean the grant only happened when a point was spent."""
    me = c.me
    c.grant_row("f2908b", on=me, until=When.ENCOUNTER)

    def paid(ev: Any) -> None:
        if ev.actor != me or not c.bloodied(on=me):
            return
        c.bonus(
            "damage", 0, dice="1d6", on=me, until=When.EOT, once=True,
            when=lambda ctx: (p := get(ctx.get("power", ""))) is not None
            and p.reach.kind in (*MELEE_REACH, "ranged"),
        )

    c.watch(ActionPointSpent, paid, on=me, until=When.ENCOUNTER)


@power("f2908b", level=1, cls="", usage=AT_WILL, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.WEAPON],
       attack=Attack(DEX, vs=AC))
def f2908b(c: Cast) -> None:
    best = _best(c)
    if c.strike(plus=best - c.attack_mod):
        c.damage(c.w(), best)
        for foe in c.within(1, side="enemy"):
            c.push(1, on=foe)


# -- the r37 batch ----------------------------------------------------------


@power("f2914", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit an enemy with a melee weapon daily attack",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.attacker == me
           and (p := get(ev.power)) is not None
           and p.usage.value == "daily"
           and Keyword.WEAPON in p.keywords
           and p.reach.kind == "melee"
       ), "you hit with a melee weapon daily attack"))
def f2914(c: Cast) -> None:
    """`Hit` fires partway through the attack's body, which is the right
    moment: the push and the knockdown are printed as part of the hit
    rather than after the whole power has resolved."""
    victim = c.trigger.target
    c.push(1, on=victim)
    c.prone(on=victim)


#: "Medium or smaller". `Size` is a string enum and its values sort
#: alphabetically, so comparing them reads as an ordering and is not one.
_MEDIUM_OR_SMALLER = (Size.TINY, Size.SMALL, Size.MEDIUM)


@power("f2915", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2915(c: Cast) -> None:
    """`Escaped.holder` is the grabber, so this gates on that and not on
    `actor`, which is the creature that got away. The slide is taken now
    rather than offered as an opportunity action: the engine has no
    window for one outside an attack, and the cost is the difference
    between this and a free action nobody would decline."""
    me = c.me

    def broke(ev: Escaped) -> None:
        if ev.holder != me or not ev.success:
            return
        if c.size_of(ev.actor) in _MEDIUM_OR_SMALLER:
            c.slide(3, on=ev.actor)

    c.watch(Escaped, broke, until=When.ENCOUNTER, on=me)


@power("f2916", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f2916(c: Cast) -> None:
    """"+3 instead of the normal +2", written as the *difference*: the
    normal one is four untyped +2s laid inside `Cast.second_wind`, and
    untyped bonuses add, so one more point on each is the printed total
    and a +3 laid on top would have come to +5. Same duration as the
    bonus it tops up."""
    for defence in ALL_DEFENCES:
        c.bonus(defence, 1, on=c.me, until=When.SONT)


@power("f2917", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2917(c: Cast) -> None:
    """An Intimidate bonus and a skill-challenge clause. Neither is a
    fight."""


# -- the r49 psionic batch --------------------------------------------------


@power("f2943", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2943(c: Cast) -> None:
    """Punches through the first 5 points of psychic resistance. Heroic
    tier, so 5."""
    c.ignore_resistance(5, DamageType.PSYCHIC, on=c.me, until=When.ENCOUNTER)


@power("f2944", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p11052",
       on=Trigger(PowerResolved, _used("p11052"), "you use that power"))
def f2944(c: Cast) -> None:
    """Declared on `PowerResolved` rather than `PowerUsed`: the mark is
    on "any creature you affect", and a use announces itself before its
    body has affected anybody."""
    for who in c.trigger.targets:
        c.mark(on=who, until=When.EONT)


@power("f2945", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2945(c: Cast) -> None:
    """Both clauses are written.

    "Reach is header data the action menu reads before anything runs" was
    the hold, and #614 answered it: `c.reshape_area(optional=True)`
    contributes an aiming and `dsl.branches_for` offers it, so the area
    burst 1 within 5 joins the printed close burst 1 rather than replacing
    it -- which is what "**instead of**" means on a card that also says
    "you can **choose**".

    **The second clause landed with #884.** "The square you teleport into as
    part of this power must be within the area of the burst" restricts a
    *destination set*, and it is written in `p11052` -- per the
    one-named-power convention -- gated on which aiming ran rather than on
    holding this feat, because the reshape is `optional=True` and the
    printed aiming restricts nothing.

    What the marker was waiting for was **not** the signature it named.
    `c.area()` grew no `branch=`; it reads `c.branch`, which is the shape
    the issue's own comment predicted and warned would leave this marker to
    be cleared by hand. `blocked._params_ok` can only ask about a
    signature, so nothing went red. #832.

    **Re-pointed off `c.teleport(within=)`, and the note that carried it
    was stale.** It said `c.teleport` takes `to=`, `toward=` and
    `away_from=` -- a named square or a direction -- and concluded that
    "the honest shape is a set the decider picks from" does not exist.
    `into=` landed in #685 and is exactly that: a `Callable[[Square],
    bool]` narrowing the destination list before the decider sees it. The
    enumeration was true when written and nothing connected the two, which
    is #832 and is what found this.

    Naming **which** squares was #884, and it was two faults stacked rather
    than a missing parameter: `c.area()` passed no branch, so it answered
    for the printed close burst 1 whatever aiming ran, and `area_of`
    resolved a branch through the header-only `Power.reach_of`, which
    *clamps* an offered index. Both read one aiming while another was in
    use, and `_aimed_shape` is now the one door that resolves it.

    A `c.feat` gate could not have stood in, which is why this waited on
    the engine rather than being written around: the reshape is
    `optional=True`, so a character holding this feat may still aim the
    printed burst, and the printed card restricts the teleport not at all.

    **Re-pointed off `c.recast(reach=)`, which was one symbol over two
    mechanisms.** This row rewrites a *named row's area* -- its size or
    its shape. `c.widen_areas` lays a `blast_size` modifier and
    `dsl._stretched` reads it, so growing every burst this caster throws
    is already sayable; what is not is naming **one** row, which is what
    all of these cards do. The other five rows on the old symbol wanted
    melee-as-ranged, which is a different rewrite -- see
    `c.recast(as_ranged=)`.
    """
    c.reshape_area(
        lambda _r: AreaBurst(1, within=5),
        ref="p11052",
        optional=True,
        on=c.me,
        until=When.ENCOUNTER,
    )


@power("f2946", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p11052",
       on=Trigger(PowerUsed, _used("p11052"), "you use that power"))
def f2946(c: Cast) -> None:
    c.temp_hp(5, on=c.me)


@power("f2947", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p11052",
       on=Trigger(PowerUsed, _used("p11052"), "you use that power"))
def f2947(c: Cast) -> None:
    """"No creature can benefit from concealment from you" is
    `c.ignore_cover` from the attacker's end. It waives cover as well,
    which is a shade wider than the printed line; the vocabulary has no
    concealment-only form and the narrower `partial=True` waives less
    than printed rather than more."""
    c.ignore_cover(on=c.me, until=When.EONT)


@power("f2948", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you spend a healing surge",
       on=Trigger(SurgeSpent, lambda w, me, ev: ev.actor == me,
                  "you spend a healing surge"))
def f2948(c: Cast) -> None:
    """`by_me` is no use on `SurgeSpent` -- it names its subject `actor`.

    **The reach was 10 and the races print 5.** This docstring said "the
    reach is written as the 10 squares the races printing it have", and
    they do not: `rt:r46-t2` prints "two-way speech within 5 squares",
    `rt:r49-t4` prints "speech within 5 squares", and `f3395` prints
    "telepathy 5". Three sources, all 5. So the row handed a free saving
    throw to allies twice as far out as the card allows -- a working row,
    wrong by a factor of two, which is the direction `m5808a0`'s rule says
    to err away from.

    **The 5 is no longer here.** It is on the two racial traits that
    print it, and `c.in_telepathy()` reads it back -- which is what the
    marker was waiting for. A number repeated in four rows is how this
    one came to say 10, and now it is written in one place.

    A character with no telepathy gets no allies out of that, which is
    the right answer: the feat's gate is a race that has it.
    """
    for friend in c.in_telepathy():
        c.save(on=friend)


# -- flanking, and a feat power that answers a miss -------------------------


@power("f2955", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="a creature flanking you hits you",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.target == me and ev.attacker in flankers(w, me)
       ), "a creature flanking you hits you"))
def f2955(c: Cast) -> None:
    """`flankers` is the standing question "who is flanking this
    creature", which is exactly the printed condition. The benefit is
    `c.cannot_be_flanked`, held for a turn rather than the fight."""
    c.cannot_be_flanked(on=c.me, until=When.EONT)


_granted("f2956", "f2956b", swap=Swap(6, utility=True))


@power("f2956b", level=6, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF,
       trigger="you miss with a melee or ranged attack roll",
       on=Trigger(Miss, lambda w, me, ev: (
           ev.attacker == me
           and (p := get(ev.power)) is not None
           and p.reach.kind in ("melee", "ranged", "melee_or_ranged")
       ), "you miss with a melee or ranged attack"))
def f2956b(c: Cast) -> None:
    """The bonus is against *that* target and nobody else, which is a
    gate on the attack context rather than a flat +3."""
    victim = c.trigger.target
    c.bonus("attack", 3, on=c.me, until=When.EONT, kind="power",
            when=lambda ctx: ctx.get("target") == victim)


# -- the beast companion batch ----------------------------------------------


@power("f2968", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2968(c: Cast) -> None:
    """+3 from combat advantage instead of +2 is one extra point, laid
    on top of the +2 `resolve.attack` already adds. The companion is
    looked up inside the gate, not at arming -- it is called onto the
    board mid-fight -- but the companion's own half of the bonus has to
    be hung on a creature that exists, so it is laid only if one is
    already out."""
    me = c.me

    def paired(who: int, ctx: dict[str, Any]) -> bool:
        victim = ctx.get("target")
        pet = c.companion(of=me)
        if victim is None or pet is None:
            return False
        crew = flankers(c.world, victim)
        return who in crew and pet in crew and me in crew

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER,
            when=lambda ctx: paired(me, ctx))
    pet = c.companion(of=me)
    if pet is not None:
        c.bonus("attack", 1, on=pet, until=When.ENCOUNTER,
                when=lambda ctx: paired(pet, ctx))


@power("f2969", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2969(c: Cast) -> None:
    """An Insight check rolled twice. A check, not a fight."""


@power("f2971", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2971(c: Cast) -> None:
    """An Intimidate bonus while the companion is beside you. A check,
    not a fight."""


# -- the q346 batch ---------------------------------------------------------


@power("f2975", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2975(c: Cast) -> None:
    """Difficult terrain is ignored while running, and two skill bonuses.

    The earlier note here had the diagnosis exactly right -- the cost of a
    square is settled in `reachable_squares`, before the move announces
    itself -- and drew the wrong conclusion from it. That is not a reason the
    exemption cannot be narrowed; it is the place to narrow it. The search
    now takes the move kind, so `when="run"` is read where the cost is spent
    rather than where the move is announced.
    """
    c.ignores_difficult(on=c.me, until=When.ENCOUNTER, when="run")
    c.bonus("skill:athletics", 2, on=c.me, until=When.ENCOUNTER, kind="feat")
    c.bonus("skill:acrobatics", 2, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f2976", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p2483 or p2484",
       on=Trigger(PowerUsed, lambda w, me, ev: (
           ev.actor == me and ev.power in ("p2483", "p2484")
       ), "you use either of those powers"))
def f2976(c: Cast) -> None:
    """"End one effect" -- so the daze goes first and the weakness only
    if there was no daze, rather than both."""
    if not c.cure(Condition.DAZED, on=c.me):
        c.cure(Condition.WEAKENED, on=c.me)


@power("f2977", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f2977(c: Cast) -> None:
    """A floor under two skill checks. Neither is a fight."""


# -- the r8 batch -----------------------------------------------------------


@power("f3014", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3014(c: Cast) -> None:
    """An Intimidate check rolled twice. A check, not a fight."""


_granted("f3015", "f3015b")


@power("f3015b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Ranged(10), target=Target("enemy", 1, objects=True))
def f3015b(c: Cast) -> None:
    """The weapon branch is written, on Camille's ruling, and the target
    line is **wider than the printed one** -- which is the first thing to
    know about this row.

    Print says `Target: One object`. Camille, asked directly on `#1664`:

    > *"I think this ties into monsters having gear. Objects on the
    > battlefield can be handled with the first clause. The equipment
    > ones - I don't see anything that says the equipment can't be in use.
    > I think the right way to handle this is that it applies the malus if
    > the target is using equipment. So you could use this on a `r21` to
    > reduce its AC or damage, but not to a dragon."*

    `r21` is substituted for the printed race name Camille typed. A name
    may not enter a tracked file even inside a quote, and the first draft
    of this docstring carried one -- `leaks.py --cited` passed it, because
    the file does not *cite* `r21` and that pass asks the narrow question.
    The wide walk is what owns this case.

    *"the target is using equipment"* and *"use this on a `r21`"* both
    make the **target a creature**, so the equipment branches are read off
    whoever is holding the thing rather than off a weapon lying on the
    floor. `objects=True` keeps the printed object case -- *"objects on
    the battlefield can be handled with the first clause"* -- by unioning
    the scenery pool in, so the row admits one creature **or** one object
    and neither clause is lost.

    **The reading that was rejected**, recorded because the quote admits
    it and one edit switches back: that *"the equipment can't be in use"*
    sentence is about whether carried gear may be **targeted**, which
    would keep `Target("object")` and need a board that stands a carried
    item up as scenery -- the writer the old note below waits on. The
    sentence that decides it is *"the target is using equipment"*: a
    thing that *uses* equipment is a creature.

    So this is a house reading of a printed Target line and not the line
    itself. Flagged here rather than buried because the root rules say the
    printed row wins, and this widens one on a ruling.

    **`carrying=True` is deliberately not used**, though it is exactly
    *"a creature using equipment"* and already exists. It is applied in
    `_stands_right` to **every** candidate, and an object has no `Gear`,
    so pairing it with `objects=True` would reject every object and
    silently delete the first clause. The branch belongs in the body,
    which is also where print puts it.

    ## What is reachable, measured over all 2,448 heroic stat blocks

        weapons in hand      635      the weapon branch, live
        stowed                 0
        shield                 0
        armour other than
          the "cloth" default  0

    So the weapon branch pays out on 26% of the monsters in the game, and
    **the armour branch has no reachable premise on any board** -- which
    is the same conclusion the archaeology below reached from the scenery
    side, re-measured from the creature side after the ruling moved the
    target.

    `loader.monster_armour()` is the marker, and it is **not**
    `loader.monster_shield()` even though that symbol exists and `m4622a2`
    waits on it. Different printed word and a different consequence: a
    shield is a bonus on top, where armour sets the base AC. One marker,
    one gap.

    Whether that branch is work owed at all is a real question and is
    asked on its own issue: a monster's AC is **printed**, so a stat block
    does not wear armour the way a character does, and `armour.py` is a
    character table. If that is by design rather than unfinished, the
    clause wants `declined_clause=` and a ruling, which no marker may
    award itself.

    ---

    The note below is the row's history from before the ruling, kept
    because its measurements are still true and its conclusion is now
    reached by a different route.

    Re-aimed. `Target("object")` is a real target line -- the pool is
    `query.scenery` and `query.targetable` lets a thing with no hit
    points be aimed at -- so the row no longer points at a creature,
    which handed a living target a vulnerability to all damage the card
    never grants.

    The two branches under it are still named: a weapon whose attacks
    lose damage and armour whose wearer loses AC are both about which
    *kind* of object this is, with no tie from a worn thing back to its
    wearer.

    **Re-pointed off `Scenery.kind`, which exists.** `components.Scenery`
    declares `kind: str = "object"`, so a marker naming the field reported
    arrived the moment `blocked._surface` could resolve a bare class name
    (#849).

    **The paragraph that stood here said a writer was the gap, and that
    is now false twice over.** It read *"nothing in the tree constructs a
    `Scenery` at all: zero `Scenery(` call sites outside its own
    definition"*. `content.terrain.put` constructs one -- `#988` built it
    for exactly this -- and it lays the thing's printed defences by size
    off DMG page 65 while it is at it. And it is **called**:
    `story/objective.py` stands one up for the destroy, carry and escort
    objectives. So a board really can hold scenery, and
    `triage.json` has recorded this verdict as STALE since `#988` without
    the row being told.

    So `c.place_scenery(kind=)` is the wrong symbol here on two counts:
    the writer exists, and **this row places nothing** -- its printed
    Effect aims at an object already standing there and branches on what
    that object *is*. Dropped from the marker.

    What is genuinely left is the **weapon** branch, and it is narrower
    than a writer: a `Scenery` of kind weapon carries no identity link to
    a `Weapon` in anybody's `Gear`, so *"attacks with it"* cannot be tied
    to the blow. Writing it off `Scenery.by` would green the row on the
    wrong clause -- `by` is who holds the thing, not which weapon it is.

    `query.wearer_of()` stays for the armour branch, and **one of the two
    reasons this note used to give for it is now stale.** It read
    *"`Scenery.by` is the tie it wants and nothing populates it today:
    `terrain.put(by=)` takes one and no caller passes it, so the clause
    would be unreachable on every board this engine builds."* A caller
    passes it: `i3221p1` floats its gauntlet with `terrain.put(..., by=c.me)`
    and `items.hands._floating` matches on `Scenery.by == eid` so a second
    wearer's object in the same room is not found. So `by` **is** populated
    on a board this engine builds.

    The verdict does not move, for the reason already given above: `by` is
    *who put the thing there*, not which weapon it is and not who wears it.
    The gauntlet's `by` is its wearer by coincidence of that one card, and
    a third row placing scenery on somebody else's behalf would make the
    coincidence visible -- so reading the armour branch off it would green
    the row on the wrong clause. What is left is one thing rather than two:
    the identity link. #1563, #1597.

    **And the identity link landed on 2026-11-29, three days after the
    paragraph above was written.** `Scenery.item_ref` is it -- `#1615`,
    `62dc7fa9`: `terrain.put(item_ref=)` records which item the thing on
    the floor is and spawns that item's own `Magic` beside it, the same
    component `Gear.worn` holds. So *"no identity link"* is no longer the
    state of the tree and this marker should not be read as it.

    What each branch would now need, measured rather than guessed, so
    whoever picks this up does not start from the sentence above:

    * **the armour branch** is a search and nothing more.
      `Gear.worn` is a `dict[str, Magic]`, so the wearer of item X is the
      creature any of whose `worn` values has `ref == X`. That is
      `query.wearer_of()` and it is writable today.
    * **the weapon branch does not line up yet**, and this is the part
      worth knowing: the damage context's `weapon` key carries the
      **weapon's** ref or its group -- its own comment says *"a card
      names one weapon as often as a family"* -- where `item_ref` is the
      **magic item's**. `Weapon.item` is the bridge between them, so the
      gate is a resolve step rather than a comparison, and that step is
      what is actually missing.

    Not re-pointed here, because the two branches now want different
    things and one marker cannot say both -- which is this tree's own
    rule about a symbol serving two needs.

    **And "the armour branch is a search and nothing more" is wrong,
    measured.** The search is writable; what it would search is empty.
    `Scenery.kind` is a free string and across the whole package exactly
    **two** values are ever passed to `terrain.put`:

        "object"    components.py, controllers_sa.py, lurkers_sa.py
        "plant"     terrain.py

    Nothing stands a **weapon** or a piece of **armour** up as scenery on
    any board this engine builds, and `Target("object")`'s pool is
    `query.scenery` -- *"what is standing on the map that is not a
    creature"*. Worn armour is in a creature's `Gear.worn` and is not on
    the map at all, so the printed *"if the target is armor, a creature
    wearing it"* has no reachable premise: the thing it narrows to cannot
    be in the pool the row aims into.

    So `#1615`'s identity link, real as it is, does not unblock this. What
    both branches now wait on is one thing and it is upstream of either
    search: **a board that stands a carried item up as scenery**, which
    is a writer nobody has needed yet rather than a reader. A
    `query.wearer_of()` written today would be correct, reachable by no
    row, and would pass its own plant for the reason
    `scripts/CLAUDE.md` names -- a plant that passes may be unreachable
    rather than the assertion being weak. #1589, #1664."""
    c.vulnerable(c.level // 2 + c.int_mod, until=When.EONT)
    import json

    from combat_engine.engine.query import holding, stat_block

    victim = c.target
    if victim is None:
        return
    # `holding(world, eid)` with no filter is *"everything held"* -- its
    # own docstring -- and the elements are `Weapon`s carrying a `.ref`.
    # The same `w…` ref the damage context's `weapon` key holds, which is
    # what lets the gate compare them without a resolve step. The magic
    # item's ref would **not** line up: that is `Weapon.item`, and it is
    # the mismatch the note above records for this very branch.
    # **The armour branch, on Camille's ruling.** `#1705` asked whether it
    # was unfinished or a scope decision, and the answer was neither:
    #
    # > *"The armor is shown in the monster's items but it's not
    # > designated as equipped."*
    #
    # Exactly so. `loader._in_hand` deliberately leaves `Gear.armour`
    # alone -- a stat block prints its AC with its armour already in it,
    # so setting the field would make the armour table add a bonus the
    # printed number already includes, a silent double-count. The armour
    # is therefore absent from `Gear` and present in the **printed line**,
    # which is what the ruling points at.
    #
    # So this reads the line rather than the component, and that is a read
    # rather than a set: it cannot double-count anything.
    # `query.stat_block` is the existing door -- `engine/CLAUDE.md` asks
    # that no sixth `query -> content` site be added and this adds none.
    #
    # Measured over all 2,448 heroic blocks: **799 print armour** and 135
    # print a shield, so the branch pays out on a third of the monsters in
    # the game where the old marker said no board could pose it.
    #
    # `kind == "armour"` only, because the card says *armor*. A shield is
    # not armour and its 135 blocks are a different printed word; a row
    # that took both would be wider than the sentence.
    block = stat_block(c.world, victim)
    try:
        carried = json.loads((block or {}).get("equipment") or "[]")
    except (TypeError, ValueError):
        carried = []
    if any(isinstance(e, dict) and e.get("kind") == "armour"
           for e in carried):
        c.penalty(AC, 2, on=victim, until=When.EONT)

    held = [w.ref for w in holding(c.world, victim) if getattr(w, "ref", "")]
    if not held:
        return
    # **Gated to attacks with the weapons it is actually holding**, which
    # is print -- *"attacks with it take a penalty"* -- rather than a flat
    # malus on everything the creature does. Camille's *"reduce its AC or
    # damage"* reads either way and the narrower one is the printed one.
    #
    # `min 1` is printed, and matters: a character with no Intelligence
    # bonus would otherwise lay a penalty of zero and the row would report
    # finished having done nothing on that half.
    c.penalty("damage", max(c.int_mod, 1), on=victim, until=When.EONT,
              when=lambda ctx: ctx.get("weapon") in held)


@power("f3016", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use f3015b",
       on=Trigger(PowerResolved, _used("f3015b"), "you use that power"))
def f3016(c: Cast) -> None:
    """Relays the vulnerability for the rest of the fight, or until sight
    of the target is lost. There is no event for losing sight of
    somebody, so it is asked at the end of every turn -- which is as
    often as anything on the board has moved."""
    for who in c.trigger.targets:
        hold = c.vulnerable(c.level // 2 + c.int_mod, on=who,
                            until=When.ENCOUNTER)

        def lost(ev: TurnEnd, who: int = who, hold: Any = hold) -> None:
            if not c.can_see(who):
                c.end_effect(hold)

        c.watch(TurnEnd, lost, until=When.ENCOUNTER, once=True)


# -- the q248 batch: what an ally beside you gets ---------------------------


@power("f3019", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3019(c: Cast) -> None:
    """Gated resistance, which is a modifier rather than flat resistance
    -- and the damage context it is handed carries `source`, so "from
    enemies marked by you" is a real question. Adjacency is asked per
    blow because an ally steps in and out of it."""
    me = c.me

    def mine(ctx: dict[str, Any], friend: int) -> bool:
        src = ctx.get("source")
        return (
            src is not None
            and c.adjacent_to(me, friend)
            and c.marked(on=src)
        )

    for ally in allies(c.world, me):
        if ally == me:
            continue
        c.resist(2, on=ally, until=When.ENCOUNTER,
                 when=lambda ctx, f=ally: mine(ctx, f))


@power("f3020", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3020(c: Cast) -> None:
    """"You *end* that movement adjacent to an ally", and neither event
    on its own says that.

    `ForcedMove` names the shover but is answered before a square has
    been crossed -- `movement._forced` emits it, reads the agreed
    distance back, and only then steps. `Moved` knows where the creature
    landed but not who pushed it, and fires once per square. So the
    shove is noted here and the steps counted down, and the row acts on
    the last one. A shove cut short by a wall leaves a stale count, which
    the next shove of that creature overwrites.
    """
    me = c.me
    pending: dict[int, int] = {}

    def shoved(ev: Any) -> None:
        if ev.source == me:
            pending[ev.target] = ev.squares

    def stepped(ev: Any) -> None:
        left = pending.get(ev.actor)
        if left is None or getattr(ev, "kind_", "") not in FORCED:
            return
        if left > 1:
            pending[ev.actor] = left - 1
            return
        pending.pop(ev.actor, None)
        beside = [
            a for a in allies(c.world, me)
            if a != me and c.adjacent_to(ev.actor, a)
        ]
        if beside:
            c.grants_advantage(on=ev.actor, to=beside[0], until=When.EONT)

    c.watch(ForcedMove, shoved, on=me, until=When.ENCOUNTER)
    c.watch(Moved, stepped, on=me, until=When.ENCOUNTER)


@power("f3021", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3021(c: Cast) -> None:
    """A bonus to an adjacent ally's healing surge value.
    `query.surge_value` totals a `"surge_value"` modifier now and every
    place a surge is cashed reads it, so the benefit lands.

    The gate is handed an empty context -- that read passes no `ctx` --
    which costs nothing here, because adjacency is a question about the
    board rather than about the blow, and it has to be asked when the
    surge is spent rather than when the trait is armed."""
    me = c.me
    for ally in allies(c.world, me):
        if ally == me:
            continue
        c.bonus("surge_value", 2, on=ally, until=When.ENCOUNTER, kind="feat",
                when=lambda ctx, f=ally: c.adjacent_to(me, f))


@power("f3022", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3022(c: Cast) -> None:
    """The damage context carries `target`, which is the enemy, so both
    halves of the sentence are askable: does that enemy grant combat
    advantage to *me*, and is the ally standing beside me."""
    me = c.me

    def gate(ctx: dict[str, Any], friend: int) -> bool:
        foe = ctx.get("target")
        return (
            foe is not None
            and c.adjacent_to(me, friend)
            and has_combat_advantage(c.world, me, foe)
        )

    for ally in allies(c.world, me):
        if ally == me:
            continue
        c.bonus("damage", 2, on=ally, until=When.ENCOUNTER,
                when=lambda ctx, f=ally: gate(ctx, f))


# -- the artificer batch ----------------------------------------------------
#
# All three name a feature that has a ref and a declared row now, so the
# feature is no longer what any of them is waiting for.


#: `cf:artificer-f2`'s three cards, which is what this feature deals and
#: what `f3045` buys an extra use of. Written out rather than read off the
#: feature's body: the card names the feature and the player picks one of
#: its powers, so the set is the printed list and not whatever that body
#: happens to grant today.
_ARTIFICER_F2 = ("p4128", "p7635", "p10187")


@power("f3045", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3045(c: Cast) -> None:
    """Spends a racial power to buy an extra use of a feature's power.

    **Written, and the marker was stale in the same way `f2442`'s was.**
    It read *"what is left is which row to charge: the racial power is
    whatever the character's dilettante choice took, and a build decision
    with nowhere to write it down"*. It has somewhere:
    `c.borrow_row` stores the pick and `c.stored_row(of="rt:r6-t3")` reads
    it back. Measured -- it returns the borrowed ref on a posed board.

    **What was genuinely missing was the price, and it was not a choice
    problem at all.** `c.expend_row` refuses an **at-will** outright, and
    `rt:r6-t3` borrows a 1st-level at-will and lays the printed *"as an
    encounter power"* over it with `grant_row(uses=1)`. So the row's own
    `usage` is at-will, its allowance is the *grant's*, and `expend_row`
    was refusing on the header: it returned False every time and this feat
    could not pay for anything. It spends the grant's use now, and `0 ->
    1` against a cap of 1 leaves the borrowed row refused as spent.

    **Two costs, so the payable one is checked first.** `c.grant_left`
    reads the grant's remaining uses without spending them, which is why
    it exists: charging the day's use and then finding the racial power
    already gone would cost a day for nothing.

    **On the caster's first turn rather than at arming.** This row is
    `action=NONE` with no printed trigger, so `turns.arm_traits` runs its
    body at the start of the fight -- and the pick it reads is made by
    *another* trait's body in the same pass. `Powers.all`'s order decides
    which goes first, so reading it at arming is a race. A `TurnStart`
    watch runs after every trait is armed, and it is also where a free
    action belongs.

    `once=True` on the watch reads the log for whether the handler *did*
    anything, so a player who declines is offered it again next turn
    rather than losing it, and `c.may` is what makes the decline real --
    the card says *can*."""
    me = c.me

    def offer(ev: Any) -> None:
        pick = c.stored_row(of="rt:r6-t3", on=me)
        mine = [ref for ref in _ARTIFICER_F2 if c.knows(ref) == me]
        if not pick or not mine or c.grant_left(pick, on=me) < 1:
            return
        if not c.may("expend your racial power for an extra use", who=me):
            return
        if not c.spend_per_day(c.ref, 1, on=me):
            return
        if not c.expend_row(pick, on=me):
            return
        chosen = c.choose(sorted(mine), "which power to use again", who=me)
        if chosen:
            with c.credit(c.ref):
                c.more_uses(chosen, 1, on=me)

    c.watch(TurnStart, offer, until=When.ENCOUNTER, on=me, once=True,
            label=c.ref)


@power("f3046", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3046(c: Cast) -> None:
    """"When an ally hits with an attack benefiting from the bonus granted
    by your cf:artificer-f0s0 class feature, the attack deals 1d6 extra
    poison damage." 2d6 at 11th, 3d6 at 21st.

    **Written.** The docstring this replaces named the two things in the
    way; both landed. `c.boost_roll` adds to a roll already made, which is
    what the feature's printed free action does, and `events.ShortRested` is
    the moment it banks the charge at -- so an attack *can* benefit from it
    now.

    **`events.Boosted` is what "benefiting from" reads.** `c.boost_roll`
    mutated the result in place and said nothing, which is why this feat had
    no subject even once the charge existed. `by` is the ref that paid, so a
    boost somebody else's row bought is ignored; `kind` tells an attack from
    a boosted save, which the same feature can also pay for.

    **The damage hangs on the `Hit` that follows, not on the `Boosted`.**
    The boost lands on the roll and the card pays out on a hit, which are
    two moments -- and a roll that is boosted into a miss must pay nothing.
    One shot, because it is one attack.
    """
    from combat_engine.engine.events import Boosted

    me = c.me
    dice = "3d6" if c.level >= 21 else "2d6" if c.level >= 11 else "1d6"

    def boosted(ev: Any) -> None:
        if getattr(ev, "by", "") != "cf:artificer-f0s0":
            return
        if getattr(ev, "roll_kind", "") != "attack":
            return

        def landed(hit: Any) -> None:
            if getattr(hit, "attacker", None) == me:
                return
            c.damage(dice, dtype=DamageType.POISON, on=hit.target)

        c.watch(Hit, landed, until=When.EOT, once=True)

    c.watch(Boosted, boosted, until=When.ENCOUNTER)


#: The two `cf:artificer-f2` infusions whose early end f3047 rewrites.
_INFUSIONS = ("p7635", "p10187")


@power("f3047", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p7635 or p10187",
       on=Trigger(PowerResolved, _used_any(*_INFUSIONS),
                  "you use either of those infusions"))
def f3047(c: Cast) -> None:
    """Rewrites what an ally gets for *ending* one of `cf:artificer-f2`'s
    infusions early. `c.endable(..., then=)` is that trade exactly -- a
    deliberate drop, for a free action, which pays out and which the
    clock and a saving throw do not.

    The hold it wants is found on the ally by label, since an effect
    carries the ref of the row that laid it. Declared on `PowerResolved`
    rather than armed as a trait: the infusion is laid mid-fight, so a
    trait armed before anybody has acted would find nothing to rewrite,
    and `PowerUsed` is announced before the infusion's body has laid
    anything."""
    hop = 2 + c.dex_mod
    for who in c.trigger.targets:
        held = _laid_by(c, who, *_INFUSIONS)
        if held is not None:
            c.endable(held, FREE, then=lambda w=who: c.teleport(hop, who=w))


# -- the shadow batch -------------------------------------------------------


@power("f3064", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3064(c: Cast) -> None:
    """Darkvision out to 5 squares, so the range is passed. The Stealth
    bonus is not a fight."""
    c.set_origin("shadow", until=When.ENCOUNTER)
    c.darkvision(5)


_granted("f3065", "f3065b", swap=Swap(3, Usage.ENCOUNTER))


@power("f3065b", level=3, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       keywords=[Keyword.COLD, Keyword.NECROTIC, Keyword.SHADOW,
                 Keyword.WEAPON],
       attack=Attack(DEX, vs=REF))
def f3065b(c: Cast) -> None:
    """"Dexterity or Charisma" is the higher of the two, carried as
    `plus=` because the header names one. The 1d6 is one roll that is
    cold *and* necrotic, so it is its own `c.damage` with both types
    rather than two rolls; the weapon damage keeps the weapon's own type.
    Paragon swaps are out of scope."""
    best = max(c.dex_mod, c.cha_mod)
    if c.strike(plus=best - c.attack_mod):
        c.damage(c.w(), best)
        c.damage("1d6", dtypes=(DamageType.COLD, DamageType.NECROTIC))
        c.insubstantial(on=c.me, until=When.EONT)


_granted("f3066", "f3066b", swap=Swap(6, utility=True))


@power("f3066b", level=6, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.SHADOW, Keyword.TELEPORTATION],
       )
def f3066b(c: Cast) -> None:
    """The destination must contain dim light or darkness, and it does.

    **"Lighting is not on the board" was the note and is not true** --
    `query.light_level` reads `Grid.light` and any darkening zone, and
    `_in_dim_light` a few hundred lines above this uses it. Another row in
    this same file already carries the correction ("lighting is on the
    board now"); this one did not get it. `c.teleport(into=)` is the door.
    #685.

    **An unlit board offers no destination and the teleport does not
    happen**, which is the printed requirement rather than a failure: every
    square is `BRIGHT` unless something says otherwise. `c.teleport`
    returns False and nothing moves."""
    c.teleport(10, into=lambda sq: light_level(c.world, sq) is not Light.BRIGHT)


_granted("f3067", "f3067b", swap=Swap(9, Usage.DAILY))


@power("f3067b", level=9, cls="", usage=DAILY, action=STANDARD,
       reach=CloseBurst(2), target=EACH_ENEMY,
       keywords=[Keyword.COLD, Keyword.NECROTIC, Keyword.SHADOW,
                 Keyword.WEAPON],
       attack=Attack(DEX, vs=FORT))
def f3067b(c: Cast) -> None:
    """The damage is one roll that is cold *and* necrotic, which is what
    `dtypes=` says: a creature resisting only one of them takes all of
    it. The Effect line happens whether or not anything is hit, so it sits
    outside the hit branch under `c.first`.

    **Lighting is on the board now**, so the last sentence is written: the
    engine already concedes concealment for standing in dim light, and
    "total concealment instead of normal" is a carried concealment of 5
    gated on the square being dim. Two of the same kind do not stack and
    the larger wins, which is exactly what "instead" means here."""
    best = max(c.dex_mod, c.cha_mod)
    if c.strike(plus=best - c.attack_mod):
        c.damage(c.w(), best, dtypes=(DamageType.COLD, DamageType.NECROTIC))
        c.dazed(until=When.SAVE_ENDS)
    if c.first:
        c.invisible(on=c.me, until=When.EONT)
        c.shift(1)
        c.conceal(total=True, on=c.me, until=When.ENCOUNTER,
                  when=_in_dim_light(c))


# -- single riders ----------------------------------------------------------


@power("f3070", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3070(c: Cast) -> None:
    """"Creatures taking ongoing fire damage" is read off the live
    effects rather than off any event -- an ongoing burn is an `Effect`
    with a `(amount, dtype)` pair on it, and that is the only place the
    state exists."""
    me = c.me

    def burning(ctx: dict[str, Any]) -> bool:
        victim = ctx.get("target")
        if victim is None or not _keyworded(ctx, Keyword.ARCANE, Keyword.FIRE):
            return False
        return any(
            eff.ongoing is not None and eff.ongoing[1] is DamageType.FIRE
            for eff in c.world.effects.of(victim)
        )

    c.bonus("damage", 2, on=me, until=When.ENCOUNTER, kind="feat",
            when=burning)


@power("f3073", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a r44 racial power",
       on=Trigger(PowerUsed, _used_any(*R44), "you use a r44 racial power"))
def f3073(c: Cast) -> None:
    """The race's three powers are declared, so "a r44 racial power" is
    a list of refs. `side="ally"` leaves the caster out, which is what
    "one ally within 10 squares of you" means; the free action is the
    shift itself and costs the ally nothing here."""
    mate = c.choose([a for a in c.within(10, side="ally")], "which ally")
    if mate is not None:
        c.shift(1, who=mate)


@power("f3074", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use a racial power",
       on=Trigger(PowerUsed, _used_racial("r44"), "you use a racial power"))
def f3074(c: Cast) -> None:
    """Using a racial power makes rough ground free to shift through.

    Both halves. The exemption is `when="shift"` until the end of the next
    turn, exactly as printed -- narrowed to the one kind of going, so the
    row is not stronger than its card. And "which refs belong to a race" is
    header data rather than a list to keep: every racial power is declared
    with the race as its class, so `_used_racial` asks the registry and a
    fourth racial power is covered the day it is written.

    `usage=AT_WILL` because the card prints no limit of its own; what limits
    it is that the racial powers it answers are themselves spent.
    """
    c.ignores_difficult(when="shift", on=c.me, until=When.EONT)


@power("f3091", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with an attack",
       on=Trigger(Hit, lambda w, me, ev: ev.attacker == me,
                  "you hit with an attack"))
def f3091(c: Cast) -> None:
    """`Hit` fires before the body rolls its damage, which is what makes
    "apply its damage bonus to the triggering hit" writable at all --
    the once-shot bonus is in place for the roll that follows.

    `c.expend_row` charges the p1747 use the card charges, and refuses
    the whole rider once that row is spent -- which is the limit, and
    the reason this row stays `AT_WILL`."""
    if not c.expend_row("p1747"):
        return
    c.bonus("damage", c.str_mod, on=c.me, until=When.EOT, once=True)


@power("f3101", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3101(c: Cast) -> None:
    """+2, or +4 against a dragon -- written as a +2 and a *second* +2
    under its own kind, because two bonuses of one kind do not add and
    a +2 plus a gated +2 of the same kind would come to +2 forever."""
    me = c.me
    fearful = lambda ctx: _keyworded(ctx, Keyword.FEAR)  # noqa: E731

    def draconic(ctx: dict[str, Any]) -> bool:
        who = ctx.get("attacker")
        return (
            fearful(ctx) and who is not None and c.is_kind("dragon", on=who)
        )

    for defence in ALL_DEFENCES:
        c.bonus(defence, 2, on=me, until=When.ENCOUNTER, when=fearful)
        c.bonus(defence, 2, on=me, until=When.ENCOUNTER,
                kind=f"{c.ref}:dragon", when=draconic)


@power("f3102", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit a creature with p12577",
       on=Trigger(Hit, lambda w, me, ev: (
           ev.attacker == me and ev.power == "p12577"
       ), "you hit with that racial power"))
def f3102(c: Cast) -> None:
    c.mark(on=c.trigger.target, until=When.EONT)


# -- four feats with no prerequisite at all ---------------------------------


@power("f3106", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3106(c: Cast) -> None:
    """"An effect you imposed" is `c.suffering`, which is the only thing
    that knows who laid what -- and it cannot be asked from a trigger
    predicate, which is handed `(world, me, event)` and no `Cast`. So
    this is a trait with a watch rather than a declared trigger."""
    me = c.me

    def failed(ev: Any) -> None:
        if ev.saved or ev.actor == me:
            return
        if ev.actor in c.suffering():
            c.temp_hp(5, on=me)

    c.watch(SavingThrow, failed, on=me, until=When.ENCOUNTER)


@power("f3107", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you spend an action point to take an extra action",
       on=Trigger(ActionPointSpent, lambda w, me, ev: ev.actor == me,
                  "you spend an action point"))
def f3107(c: Cast) -> None:
    for defence in ALL_DEFENCES:
        c.bonus(defence, 1, on=c.me, until=When.SONT)


@power("f3108", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you make a successful saving throw",
       on=Trigger(SavingThrow, lambda w, me, ev: ev.actor == me and ev.saved,
                  "you succeed at a saving throw"))
def f3108(c: Cast) -> None:
    """"The first time in an encounter" is the row's own usage: a
    triggered row spends a use every time it fires, so `ENCOUNTER` is
    the printed limit rather than a counter in the body. `"skill"` is
    the key `skills.check` totals for every check."""
    me = c.me
    c.bonus("attack", 2, on=me, until=When.EONT)
    c.bonus("skill", 2, on=me, until=When.EONT)
    c.bonus("save", 2, on=me, until=When.EONT)


@power("f3109", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you roll a natural 20",
       on=(
           Trigger(AttackRolled, lambda w, me, ev: (
               ev.attacker == me and ev.natural == 20
           ), "you roll a natural 20 on an attack roll"),
           Trigger(SkillCheck, lambda w, me, ev: (
               ev.actor == me and ev.natural == 20
           ), "you roll a natural 20 on a skill check"),
           Trigger(SavingThrow, lambda w, me, ev: (
               ev.actor == me and ev.natural == 20
           ), "you roll a natural 20 on a saving throw"),
       ))
def f3109(c: Cast) -> None:
    """Three printed sources for one trigger line, so all three are
    declared -- declaring only the attack roll would look finished and
    be two thirds wrong."""
    c.save(on=c.me)
    near = _near_allies(c, 5)
    if near:
        c.save(on=near[0])


# -- the psionic racial batch -----------------------------------------------


@power("f3111", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3111(c: Cast) -> None:
    """No opportunity attacks from enemies granting you combat advantage.

    `c.no_provoke` names one creature or all of them and takes no gate,
    and which enemies are granting advantage changes every time somebody
    moves -- so the refusal is written out instead. That is not a
    work-around: `OpportunityWindow` is a `Decision`, `c.no_provoke` is
    itself nothing but a `Window.BEFORE` listener that cancels it, and
    the only thing added here is the question asked at the moment the
    window opens."""
    me = c.me

    def veto(ev: OpportunityWindow) -> None:
        if ev.provoker == me and has_combat_advantage(c.world, me, ev.actor):
            ev.cancel(c.ref)

    c.watch(OpportunityWindow, veto, on=me, until=When.ENCOUNTER,
            window=Window.BEFORE, label=f"{c.ref} no provoke")


@power("f3112", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use m4421a6",
       on=Trigger(PowerUsed, _used("m4421a6"), "you use that racial power"))
def f3112(c: Cast) -> None:
    """Finished, and the second clause had to be re-aimed to make it so.

    `m4421a6` being declared nowhere was the long hold, so nothing ever
    emitted the use this row answers. A level-11 monster wave declared
    it. Driven by hand after that, the shift landed and the temporary hit
    points never did, which is the reason worth recording:

    **"if the triggering attack roll misses" cannot be asked of the
    triggering event.** That racial power answers `AttackRolled`, and
    `PowerUsed` is announced before the attack resolves -- the log order
    is `AttackRolled`, the use, this row, *then* `Miss`. So reading
    `isinstance(ev, Miss)` off `c.trigger.trigger` tested an
    `AttackRolled` and was false every time: a clause that read as
    written and never ran once.

    So the outcome is waited for instead, matched on the power and target
    the roll named. A saving throw and a skill check carry their result
    at emission, so those two are still read directly -- the racial power
    only ever answers an attack roll today, which is why they are the
    branch that cannot be exercised rather than the branch that is
    wrong.
    """
    c.shift(1)
    ev = getattr(c.trigger, "trigger", None)
    boon = max(c.int_mod, c.wis_mod)
    if (isinstance(ev, SavingThrow) and not ev.saved) or (
        isinstance(ev, SkillCheck) and not ev.success
    ):
        c.temp_hp(boon, on=c.me)
        return
    if not isinstance(ev, AttackRolled):
        return

    me = c.me
    power, victim = ev.power, ev.target
    done: list[bool] = []

    def missed(outcome: Any) -> None:
        if done or outcome.attacker != me:
            return
        if outcome.power != power or outcome.target != victim:
            return
        done.append(True)
        c.temp_hp(boon, on=me)

    c.watch(Miss, missed, until=When.EOT, on=me)


@power("f3113", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you are bloodied",
       on=Trigger(Bloodied, lambda w, me, ev: ev.actor == me,
                  "you are bloodied"))
def f3113(c: Cast) -> None:
    """`Bloodied` carries `actor` and nothing else, which is all this
    needs. "The first time in each encounter" is the row's usage."""
    for friend in _near_allies(c, 5):
        c.bonus("attack", 1, on=friend, until=When.EONT, kind="racial")


@power("f3114", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3114(c: Cast) -> None:
    """The printed constraint is on where the shift *ends*, so the square
    is picked first and `to=` is what says it."""
    grid = c.world.grid
    near = {s for foe in c.enemies() for s in spread(grid.squares_of(foe), 1)}
    good = sorted(
        sq for sq in neighbours(c.here)
        if sq in near and grid.passable(sq) and grid.occupant(sq) is None
    )
    if good:
        c.shift(1, to=good[0])


@power("f3117", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3117(c: Cast) -> None:
    """`c.bonus("initiative", ...)` is read by nothing -- `Initiative`
    holds its own number -- so the initiative half is `c.initiative`.
    Neither bonus prints a type word, so both are untyped."""
    me = c.me
    c.initiative(2, on=me)
    c.bonus("save", 1, on=me, until=When.ENCOUNTER,
            when=lambda ctx: c.bloodied(on=me))


@power("f3118", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3118(c: Cast) -> None:
    """A trait rather than a declared trigger, because the printed
    condition -- the effect saved against is one *I* laid, with a
    psychic attack -- needs `c.suffering` and `keywords_of`, and a
    predicate is handed no `Cast`."""
    me = c.me

    def shrugged(ev: Any) -> None:
        if not ev.saved or ev.actor == me:
            return
        if ev.actor not in c.suffering():
            return
        if Keyword.PSYCHIC not in keywords_of(ev.against):
            return
        c.slide(1, on=ev.actor)
        c.vulnerable(5, DamageType.PSYCHIC, on=ev.actor, until=When.EONT)

    c.watch(SavingThrow, shrugged, on=me, until=When.ENCOUNTER)


# -- the untiered ladder ----------------------------------------------------


@power("f3119", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3119(c: Cast) -> None:
    """A trait is armed before anybody has taken a turn, so "your first
    turn" is `When.EONT` -- the end of the next turn of mine, which is
    the first one."""
    for foe in c.enemies():
        c.grants_advantage(on=foe, to="me", until=When.EONT)


@power("f3121", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3121(c: Cast) -> None:
    """The armour check penalty falls on skills and nothing else, so
    waiving it is not a combat effect."""


@power("f3122", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3122(c: Cast) -> None:
    """Axe is a real group, so the attack bonus plays. The reroll plays too:
    the old note said the dice were unreachable, and `c.reroll_ones` is read
    inside `_roll_damage` where they are in hand.

    **`pick=1`, not the loop.** The card says "reroll **one** damage die
    that results in a 1, but you must use the second result" -- one die, one
    try, and a second 1 stands. `pick=0` is the stronger card, "until it
    shows a different number", and would be a free upgrade.

    **The gate is split in two and that is not a style choice.** The axe
    half rides on `when=`, which reads live `Gear` and never touches the
    context; the weapon half rides on `keyword=`, which the engine answers
    off the row being rolled. It cannot be one `_weapon_attack` gate:
    `_reroll_pick` asks the floor hold with `_reroll_ctx()` but asks the
    **count** hold (`#n`) with no context at all, so a gate reading
    `ctx["power"]` answers False there and the count comes back 0 -- which
    `_roll_damage` reads as no clause. Measured over 600 rolls of 1d6 with
    an axe in hand: this shape leaves 16 ones (one reroll of a 1 in 36, as
    printed), the single-gate shape leaves 102, and so does a mace."""
    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "axe"))
    c.reroll_ones(pick=1, keyword=Keyword.WEAPON, on=c.me,
                  until=When.ENCOUNTER, when=lambda ctx: _group(c, "axe"))


@power("f3123", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3123(c: Cast) -> None:
    """Hammer is a printed group the weapon table carries and `chargen`
    now deals, so both clauses pay on either weapon. `c.forces` is the
    printed "+1 to the number of squares you push or slide", and it is
    keyed on the shover."""
    me = c.me
    armed = lambda ctx: _group(c, "mace", "hammer")  # noqa: E731
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "mace", "hammer"))
    c.forces(1, on=me, until=When.ENCOUNTER, when=armed)


@power("f3124", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3124(c: Cast) -> None:
    """"A single creature that is not adjacent to any other creature" is
    geometry asked at the moment of the roll, which the damage context's
    `target` allows."""
    me = c.me

    def alone(ctx: dict[str, Any]) -> bool:
        victim = ctx.get("target")
        if victim is None or not _group(c, "bow"):
            return False
        return not [
            other for other in c.within(1, of=victim) if other != victim
        ]

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "bow"))
    c.bonus("damage", 1, on=me, until=When.ENCOUNTER, when=alone)


@power("f3125", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3125(c: Cast) -> None:
    c.resist(5, DamageType.COLD, on=c.me, until=When.ENCOUNTER)


@power("f3126", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3126(c: Cast) -> None:
    """Partial *and* superior cover, so the full waiver rather than
    `partial=True`, which leaves superior cover standing. It waives
    concealment too, which the vocabulary gives no way to keep."""
    me = c.me
    crossbow = lambda ctx: _group(c, "crossbow")  # noqa: E731
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "crossbow"))
    c.ignore_cover(on=me, until=When.ENCOUNTER, when=crossbow)


@power("f3127", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3127(c: Cast) -> None:
    """A death save reads `"save"` like any other now, and `turns.py`
    hands the total a context whose `label` is `"death"` -- so the
    printed narrowing is a gate rather than a blanket save bonus. No
    row can collide with it: the label of an ordinary save is the ref of
    the row that laid the effect."""
    c.bonus("save", 5, on=c.me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: ctx.get("label") == "death")


@power("f3128", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3128(c: Cast) -> None:
    """Both halves. The +5 goes on `escape` rather than on the two skills,
    because the card buys the attempt and not the tumbling."""
    me = c.me
    c.bonus("escape", 5, on=me, until=When.ENCOUNTER, kind="feat")
    held = (Condition.IMMOBILIZED, Condition.SLOWED, Condition.RESTRAINED)

    def early(ev: Any) -> None:
        if ev.actor != me or ev.ghost:
            return
        if any(c.is_(cond, on=me) for cond in held):
            c.save(on=me)

    c.watch(TurnStart, early, on=me, until=When.ENCOUNTER)


@power("f3129", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use an at-will attack power and miss every target",
       on=Trigger(PowerResolved, lambda w, me, ev: (
           ev.actor == me
           and (p := get(ev.power)) is not None
           and p.usage.value == "at-will"
           and bool(ev.rolls)
           and not any(r.hit for r in ev.rolls)
       ), "you miss every target with an at-will attack"))
def f3129(c: Cast) -> None:
    """`PowerResolved` is the only event that carries every roll a use
    made; `Miss` fires once per target and cannot say "every"."""
    c.bonus("attack", 1, on=c.me, until=When.EONT)


@power("f3130", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3130(c: Cast) -> None:
    """The hit points a second wind restores, handed to a neighbour instead.

    Nothing new was needed. `SecondWind` carries `healed` -- the surge value
    already clamped by what is missing -- for exactly this sentence, and
    `Healed` is a `Decision` read in the before window, which is how
    `c.half_healing` changes an amount rather than clawing it back
    afterwards. So the heal is zeroed on the way in and the same number is
    dealt to the ally.

    The surge is still spent, which is what the card says: it is the hit
    points that are forgone, not the second wind."""
    from combat_engine.engine.events import Healed

    me, pending = c.me, {}

    def traded(ev: SecondWind) -> None:
        if ev.actor != me or ev.healed <= 0:
            return
        beside = c.within(1, side="ally")
        ally = (
            c.choose(beside, "which ally regains the hit points instead",
                     optional=True)
            if beside
            else None
        )
        if ally is not None:
            pending["to"], pending["amount"] = ally, ev.healed

    def divert(ev: Healed) -> None:
        if ev.target != me or "to" not in pending:
            return
        ally, amount = pending.pop("to"), pending.pop("amount")
        ev.amount = 0
        c.heal(amount, on=ally)

    c.watch(SecondWind, traded, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} trade")
    c.watch(Healed, divert, until=When.ENCOUNTER, on=me, window=Window.BEFORE,
            label=c.ref)


@power("f3131", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3131(c: Cast) -> None:
    """"You gain a +5 bonus to checks you make to aid another. When you
    succeed at aiding another, you grant the target a +3 bonus instead of a
    +2 bonus."

    **Two numbers in one sentence, and they are two symbols.** `AID_CHECK`
    is the bonus to the roll the aider makes; `MANOEUVRE_AID` is the bonus
    the ally then receives. One symbol serving both could not have gone
    green for either half -- the mistake `c.ability_for` made once, where
    twelve rows reported ready when a third of it landed.

    The +5 applies only to the check version. `c.aid_attack` and
    `c.aid_defence` roll nothing, so there is no attempt for it to improve
    there and the card's "checks you make" is exact.
    """
    from combat_engine.engine.cast import AID_CHECK, MANOEUVRE_AID

    c.change_amount(AID_CHECK, 5, on=c.me, until=When.ENCOUNTER)
    c.change_amount(MANOEUVRE_AID, 3, on=c.me, until=When.ENCOUNTER)


@power("f3132", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3132(c: Cast) -> None:
    """A trait with a watch rather than a declared trigger, because the
    bloodied test has to be made at the moment the surge goes -- by the
    time the hit points arrive the creature may not be bloodied any
    more. `by_me` is no use on `SurgeSpent`; it names its subject
    `actor`."""
    me = c.me

    def spent(ev: Any) -> None:
        if ev.actor != me or not c.bloodied(on=me):
            return
        for friend in _near_allies(c, 5):
            c.temp_hp(3, on=friend)

    c.watch(SurgeSpent, spent, on=me, until=When.ENCOUNTER)


@power("f3133", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3133(c: Cast) -> None:
    """A bonus to trained skills and nothing else. Not a fight."""


@power("f3134", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you spend a healing surge",
       on=Trigger(SurgeSpent, lambda w, me, ev: ev.actor == me,
                  "you spend a healing surge"))
def f3134(c: Cast) -> None:
    c.temp_hp(5, on=c.me)


@power("f3135", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3135(c: Cast) -> None:
    """"Your next damage roll" is `once=True`; the damage context carries
    the row that made it, which is where melee and weapon are read."""
    c.bonus("damage", 5, on=c.me, until=When.EONT, kind="power", once=True,
            when=_melee_weapon)


@power("f3136", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f3136(c: Cast) -> None:
    """A free action answering the same moment."""
    c.shift(3)


@power("f3137", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3137(c: Cast) -> None:
    """Darkvision out to 2 squares -- a printed range, so it is passed, and
    `query.sees_in` stops answering past it."""
    c.darkvision(2)


@power("f3138", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3138(c: Cast) -> None:
    """Armed before anybody acts, so "your first turn" is the end of my
    next turn."""
    c.bonus("speed", 4, on=c.me, until=When.EONT, kind="feat")


@power("f3139", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3139(c: Cast) -> None:
    c.resist(5, DamageType.FIRE, on=c.me, until=When.ENCOUNTER)


@power("f3140", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3140(c: Cast) -> None:
    """Waives the speed penalty for heavy armour.

    **The old note said `Movement.speed` never looks at the armour, so
    there was no penalty to waive. It is levied once, at build time:**
    `chargen.spawn` writes `speed=speed + ARMOUR_SPEED.get(line.armour, 0)`,
    so giving it back is a square of speed rather than a rule about armour.
    `rt:r2-t3` is the same sentence and reads it the same way.

    Read off `ARMOUR_SPEED` rather than off a hand-kept tuple of the heavy
    weights, which is `rt:r2-t3`'s #713: only `chain`, `scale` and `plate`
    carry the -1 there and those are exactly heavy armour, so the table is
    the narrowing and a second list agreeing with it by hand is what got
    chain wrong once already. Laid only when there is a penalty to undo, or
    the same character in leather would walk a square too fast."""
    gear = c.world.get(c.me, Gear)
    cost = ARMOUR_SPEED.get(gear.armour, 0) if gear is not None else 0
    if cost:
        c.bonus("speed", -cost, on=c.me, until=When.ENCOUNTER)


@power("f3141", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3141(c: Cast) -> None:
    """The defence context is the attack context, and it carries
    `opportunity` -- so "against opportunity attacks" is a real gate on
    the defending side, which the damage side could not have said."""
    me = c.me

    def parrying(ctx: dict[str, Any]) -> bool:
        return bool(ctx.get("opportunity")) and _group(c, "heavy blade")

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "heavy blade"))
    for defence in ALL_DEFENCES:
        c.bonus(defence, 2, on=me, until=When.ENCOUNTER, when=parrying)


@power("f3142", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3142(c: Cast) -> None:
    """Printed as "choose an implement", and the choice is recorded now:
    `chargen.spawn` writes `chose:<ref>` for every arm the build settled
    on, and `c.with_a_chosen_weapon` asks whether this blow used one.

    **Narrowed rather than merely marked.** The gate was the keyword alone,
    and the note beside it admitted what that cost -- *"wider than print for
    a character holding two kinds, and exactly right for the one implement
    `chargen` actually hands out."* True of a character at spawn and false
    the moment one draws a second: `c.draw` takes a stowed implement up, and
    the old gate paid out on it. Both halves are asked for now, because the
    keyword is what makes it an implement attack and the record is which
    implement was chosen.

    The 11th and 21st steps are paragon and epic, and the Special line --
    take it again for another implement -- is a second copy of the same
    feat, which `chargen` deals or does not."""
    c.bonus(
        "damage", 1, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: (
            _keyworded(ctx, Keyword.IMPLEMENT) and c.with_a_chosen_weapon(ctx)
        ),
    )


@power("f3143", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3143(c: Cast) -> None:
    for defence in (FORT, REF, WILL):
        c.bonus(defence, 1, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f3144", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3144(c: Cast) -> None:
    """The damage context carries no `advantage`, unlike the attack one,
    so the second clause asks `has_combat_advantage` again at the moment
    the damage is rolled. A grant that was spent on the attack roll is
    gone by then -- see the report."""
    me = c.me

    def exposed(ctx: dict[str, Any]) -> bool:
        victim = ctx.get("target")
        return (
            victim is not None and _group(c, "light blade")
            and has_combat_advantage(c.world, me, victim)
        )

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "light blade"))
    c.bonus("damage", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=exposed)


@power("f3145", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, )
def f3145(c: Cast) -> None:
    """A feat bonus on every weapon attack, and a swap on one minor action.

    Every weapon group, so no group gate at all -- just the keyword.

    **The second clause was already the engine's behaviour and the marker
    was wrong.** "You can use a minor action to sheathe a weapon and then
    draw a weapon" is one minor for a swap, and `Gear.wield` has always
    stowed whatever cannot share a hand with what it takes up -- so
    `actions._wielding`'s single minor action already sheathes one weapon
    and draws another. Nothing to add; the marker came off.
    """
    c.bonus(
        "attack", 1, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: _keyworded(ctx, Keyword.WEAPON),
    )
@power("f3146", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("w:orb",))
def f3146(c: Cast) -> None:
    """Both clauses. The implements share one group, so the gate is on
    the ref -- gating on `"implement"` would pay every rod and wand as
    well. Heroic tier, so +1 each."""
    me = c.me
    orbed = lambda ctx: _implement(c, "w:orb")  # noqa: E731
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: _keyworded(ctx, Keyword.IMPLEMENT)
            and _implement(c, "w:orb"))
    c.forces(1, on=me, until=When.ENCOUNTER, when=orbed)


@power("f3147", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3147(c: Cast) -> None:
    c.bonus("save", 2, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f3148", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f3148(c: Cast) -> None:
    """A shield's check penalty falls on skills, as an armour's does."""


@power("f3149", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("w3628",))
def f3149(c: Cast) -> None:
    """Sling is a printed group the weapon table carries and `chargen`
    now deals, so the attack bonus plays. Heroic tier, so +1.

    The second clause too. `c.no_provoke` is all-or-nothing on the
    creature, but the window itself says why it opened: `dsl` stamps the
    ref of the ranged row into `why`, so the refusal can be narrowed to
    "for doing so" and leaves a shove or a walk provoking as printed."""
    me = c.me
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "sling"))

    def veto(ev: OpportunityWindow) -> None:
        if _own_ranged_use(c, ev, "sling"):
            ev.cancel(c.ref)

    c.watch(OpportunityWindow, veto, on=me, until=When.ENCOUNTER,
            window=Window.BEFORE, label=f"{c.ref} no provoke")


@power("f3150", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3150(c: Cast) -> None:
    """The damage context carries `charge`, which is what makes the
    second clause writable -- "when charging" would otherwise be a key
    the context does not have, and silently false."""
    me = c.me
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=_weapon_attack(c, "spear"))
    c.bonus(
        "damage", 1, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: bool(ctx.get("charge")) and _group(c, "spear"),
    )


@power("f3151", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3151(c: Cast) -> None:
    """Staff is a real group, and the bonus is printed for implement
    *and* weapon powers, so there is no keyword gate on top of it.

    All three clauses now. `dsl._stretched` reads a `"reach"` modifier
    where the area is worked out and hands the gate the row being
    measured, so "the weapon's reach for that attack increases by 1" is
    a gated bonus rather than `c.threatens`, which is the other
    question -- and because only a melee line reads that key, the
    printed narrowing needs nothing more than the weapon keyword. The
    opportunity clause is the veto f3149 writes, gated the same way."""
    me = c.me
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: _group(c, "staff"))
    c.bonus("reach", 1, on=me, until=When.ENCOUNTER,
            when=lambda ctx: _keyworded(ctx, Keyword.WEAPON)
            and _group(c, "staff"))

    def veto(ev: OpportunityWindow) -> None:
        if _own_ranged_use(c, ev, "staff"):
            ev.cancel(c.ref)

    c.watch(OpportunityWindow, veto, on=me, until=When.ENCOUNTER,
            window=Window.BEFORE, label=f"{c.ref} no provoke")


@power("f3152", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3152(c: Cast) -> None:
    """Ongoing damage arrives through `world.damage` with the effect's
    own description as its detail, so "resist 3 to ongoing damage" is
    read off that -- it is the only mark an ongoing tick leaves in the
    damage context."""
    me = c.me
    c.bonus(FORT, 2, on=me, until=When.ENCOUNTER, kind="feat")
    c.resist(
        3, on=me, until=When.ENCOUNTER,
        when=lambda ctx: "ongoing" in str(ctx.get("power", "")),
    )


@power("f3153", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3153(c: Cast) -> None:
    """Same first-turn reading as f3119: a trait is armed before anybody
    has acted, so the end of my next turn is the end of my first."""
    me = c.me
    c.bonus(REF, 2, on=me, until=When.ENCOUNTER, kind="feat")
    for foe in c.enemies():
        c.grants_advantage(on=foe, to="me", until=When.EONT)


@power("f3154", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3154(c: Cast) -> None:
    """"Even if the effect doesn't normally end on a save" is why this is
    not `c.save`: that one only finds save-ends effects and would never
    reach a daze clocked on a turn. The roll is `bare=True`, which still
    totals the caster's save modifiers, and what it ends is found by the
    condition rather than by the row that laid it."""
    me = c.me
    c.bonus(WILL, 2, on=me, until=When.ENCOUNTER, kind="feat")

    def early(ev: Any) -> None:
        if ev.actor != me or ev.ghost:
            return
        for cond in (Condition.DAZED, Condition.STUNNED):
            if not c.is_(cond, on=me):
                continue
            if c.save(on=me, bare=True, against=c.ref):
                c.end_effect(on=me, carrying=cond)
            return

    c.watch(TurnStart, early, on=me, until=When.ENCOUNTER)


@power("f3155", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3155(c: Cast) -> None:
    """A bonus to your own healing surge value, which `query.surge_value`
    reads a modifier for -- the same key f3021 pays an ally with."""
    c.bonus("surge_value", 3, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f3156", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3156(c: Cast) -> None:
    """The saving-throw context carries `ongoing` as a plain flag, which
    is exactly this printed narrowing."""
    c.bonus(
        "save", 5, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: bool(ctx.get("ongoing")),
    )


@power("f3157", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("w:wand",))
def f3157(c: Cast) -> None:
    """Both clauses, gated on the ref for the reason `f3146` is. Heroic
    tier, so +1, and `c.ignore_cover` is the second sentence whole --
    partial and superior are the only two kinds there are."""
    me = c.me
    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: _keyworded(ctx, Keyword.IMPLEMENT)
            and _implement(c, "w:wand"))
    c.ignore_cover(on=me, until=When.ENCOUNTER)


# -- the augmentable batch --------------------------------------------------


@power("f3158", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3158(c: Cast) -> None:
    """"Your p1831 power gains the augmentable keyword. When you would use
    this power, you can spend 1 power point to target Will instead of
    Reflex. In addition to the normal effects from a hit, the target treats
    creatures more than 5 squares away from it as having total concealment
    until the end of your next turn."

    **Written.** The old note was right that nothing added an augment from
    outside and wrong about where it would have to go: `c.lend_augment`
    records the clause against the character, and `p1831` asks for it with
    `augment.lent(c)` before it strikes. The header stays data, which is
    what #507 turned on.

    **Before the strike, which is why the lend is offered there.** "Target
    Will instead of Reflex" has to be in force when the roll happens, and
    `c.attacks_defence` is the verb for it -- scoped to this one row so the
    character's other attacks are untouched.

    The concealment half is laid on the *target* and is about what **it**
    can see: "the target treats creatures more than 5 squares away from it
    as having total concealment", so the grade is total and the gate is the
    distance from the target to whoever it is swinging at.
    """
    def clause(use: Cast) -> None:
        use.attacks_defence(WILL, on=use.me, until=When.INSTANT,
                            when=lambda ctx: ctx.get("power") == "p1831")
        foe = use.target
        if foe is None:
            return
        use.conceal(
            on=foe, until=When.EONT, total=True,
            # **Between the target and whoever it is swinging at**, which
            # is neither creature `c.distance` measures from -- that verb
            # is always from the caster. `query.distance_between` takes the
            # two outright.
            when=lambda ctx: (
                ctx.get("target") is not None
                and distance_between(use.world, foe, ctx["target"]) > 5
            ),
        )

    c.lend_augment("p1831", 1, clause, on=c.me, until=When.ENCOUNTER)


@power("f3159", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3159(c: Cast) -> None:
    """"Your p1450 power gains the augmentable keyword. When you use this
    power, you can spend 1 power point to gain combat advantage against the
    target until the end of your next turn."

    The simplest of the four: one clause, no header to rewrite.
    `c.grants_advantage(to=c.me)` is the target granting it to this
    character and nobody else -- "against the target" names one creature,
    and `to="team"` would hand the party an advantage the card does not
    print.

    `p1450` rerolls an attack and carries no target of its own, so the
    creature is read off the triggering roll.
    """
    def clause(use: Cast) -> None:
        foe = use.target or getattr(use.trigger, "target", None)
        if foe is not None:
            use.grants_advantage(on=foe, to=use.me, until=When.EONT)

    c.lend_augment("p1450", 1, clause, on=c.me, until=When.ENCOUNTER)


def _used_p6188(world: World, me: int, ev: PowerUsed) -> bool:
    """The racial power this feat answers, by ref.

    Spelled out rather than taken from a shared helper: the ref is the
    whole of what was missing here, and a reader looking for why this row
    was blocked should find it in one place.
    """
    return ev.actor == me and ev.power == "p6188"


@power("f3160", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p6188 while you have at least 1 power point",
       on=Trigger(PowerUsed, _used_p6188,
                  "you use p6188 while you have at least 1 power point"))
def f3160(c: Cast) -> None:
    """The Athletics substitution is a check rather than a fight; the
    Will bonus is the combat half, and it is gated on still holding a
    power point at the moment the racial power goes off.

    The benefit is whole. What is missing is the power it answers: the spec
    prints `x_m5139a3`, the ETL's mark for a ref it could not resolve, and no
    such row exists.

    **The declared trigger has been taken off, and that is the point of this
    note.** It was `Trigger(PowerUsed, _used("m5139a3"))`, and the marker was
    the bare ref too -- so when a level-13 wave declared an `m5139a3` that is a
    demon brute gaining temporary hit points on being bloodied, `todo.py` went
    red and called this row finishable. It is not: the ref now resolves to
    something unrelated, and leaving the trigger armed would have had the row
    waiting on a creature nobody playing it will ever be. One spelling for two
    unrelated needs. `f1541` carried the same mis-aimed marker and has the
    same correction.

    **Armed again, because the ref resolves now.** The spec printed
    `x_m5139a3` when that note was written; it reads `p6188` today -- a
    `r37` racial power, in the `power` table and declared -- so the
    trigger has something real to watch and the body below was already
    whole. `c.points()` is the power-point read the card gates on."""
    if c.points() >= 1:
        c.bonus(WILL, 2, on=c.me, until=When.EONT)


@power("f3161", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3161(c: Cast) -> None:
    """"Your p6189 power gains the augmentable keyword. When you would use
    p6189, you can spend 1 power point to deal damage to each enemy adjacent
    to you equal to the higher of your Strength or Dexterity modifier. This
    damage has the same damage type as the attack that triggered this power."

    **"The same damage type as the attack that triggered this power"** is
    why `p6189` asks for the lend *after* its own damage line rather than
    before: the triggering attack is on `c.trigger`, and the type is read
    off the row that dealt it.

    `max` of the two modifiers, which is the card's "higher of" and not a
    choice -- there is no board on which the smaller is wanted.
    """
    def clause(use: Cast) -> None:
        amount = max(use.str_mod, use.dex_mod)
        if amount <= 0:
            return
        hit_with = get(getattr(use.trigger, "power", ""))
        kinds = tuple(hit_with.damage.dtypes) if (
            hit_with is not None and hit_with.damage is not None
        ) else ()
        # `dtype` is not optional and `UNTYPED` is its default, which is the
        # right answer when the triggering row named no type at all.
        first = kinds[0] if kinds else DamageType.UNTYPED
        for foe in use.enemies():
            if use.adjacent(foe):
                use.flat(amount, dtype=first, dtypes=kinds, on=foe)

    c.lend_augment("p6189", 1, clause, on=c.me, until=When.ENCOUNTER)


@power("f3162", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use rt:r24-t0",
       on=Trigger(PowerUsed, _used("rt:r24-t0"),
                  "you use that racial trait"))
def f3162(c: Cast) -> None:
    """`rt:r24-t0` is a declared row and a triggered one, so its
    firing announces itself like any other use -- and `PowerUsed` is
    announced above the body, which is the one window in which a
    modifier can still reach the swing it is about to make.

    Not an augment after all: the point is spent by the feat rather
    than by the power, which `c.spend_points` says. The trait's blow is
    a melee basic, so the weapon branch is the only one that applies.
    """
    if c.points() >= 1 and c.spend_points(1):
        c.bonus("damage", 0, dice=c.w(), on=c.me, until=When.EOT, once=True)


@power("f3163", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3163(c: Cast) -> None:
    """`rt:r24-t2` is declared and lays +2 `kind="racial"`
    on the same gate. Two of a kind do not stack and the larger wins,
    so laying the modifier under the same kind *is* "the bonus is equal
    to" for any character whose better mod is 2 or more -- which the
    prerequisite's psionic class makes near-certain. Below that the
    trait's +2 stands, which is the one place this reads generously.

    **The narrowing is written now, and it was the clause that mattered.**
    The defence context carries `opportunity` and `attacker` and nothing
    about what the defender was doing -- but `OpportunityWindow` carries
    `kind_`, "movement.step's own kind", and names both the creature that
    may swing and the one that provoked it. So the window says which
    attackers this creature's *charge* opened, and the gate asks that.

    Gated on the round as well as on the attacker, because the window and
    the swing are two moments: a creature whose charge-window opened last
    round does not keep the bonus.

    Before this the bonus applied to **every** opportunity attack, which is
    wider than the card -- so the dropped clause was not a missing benefit
    but a missing restriction.
    """
    me = c.me
    #: Attacker -> the round this creature's charge opened a window for it.
    charged: dict[int, int] = {}

    def window(ev: OpportunityWindow) -> None:
        if ev.provoker == me and ev.kind_ == "charge":
            charged[ev.actor] = c.world.round

    def from_my_charge(ctx: dict[str, Any]) -> bool:
        if not ctx.get("opportunity"):
            return False
        return charged.get(ctx.get("attacker", -1)) == c.world.round

    c.watch(OpportunityWindow, window, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} charge window")
    c.bonus(AC, max(c.con_mod, c.wis_mod), kind="racial", on=me,
            until=When.ENCOUNTER, when=from_my_charge)


@power("f3164", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p2484",
       on=Trigger(PowerUsed, _used("p2484"), "you use that power"))
def f3164(c: Cast) -> None:
    """"While under the effects of" is held to the end of the fight,
    which is what that power's own hold lasts; the Insight bonus is a
    check rather than a fight."""
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER)


@power("f3165", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with an attack on your turn",
       on=Trigger(Hit, lambda w, me, ev: ev.attacker == me,
                  "you hit with an attack"))
def f3165(c: Cast) -> None:
    """"While you benefit from p2483" is answerable after all: that row
    lays its two holds on the caster and an effect carries the ref of
    the row that laid it, so the live effects are the state and no verb
    of its own is needed. `c.suffering` was the wrong place to look --
    it finds what *I* imposed on somebody else."""
    if c.turn_of() != c.me or _laid_by(c, c.me, "p2483") is None:
        return
    c.regeneration(2, on=c.me, until=When.EONT)


#: The thirteen racial powers of `r33`, one per elemental
#: manifestation. A character takes one, so "your racial power" is
#: whichever of these it has -- the same list `general_g` keeps.
_R33 = (
    "p1766", "p1767", "p1769", "p1770", "p1828",
    "p10043", "p10044", "p10045", "p10046",
    "p14073", "p14074", "p14075", "p14076",
)


@power("f3167", level=1, cls="", usage=AT_WILL,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=PERSONAL,
       target=NO_TARGET,
       trigger="you would take typed damage",
       on=Trigger(DamageRolled, lambda w, me, ev: (
           ev.target == me and ev.dtype is not DamageType.UNTYPED
       ), "you would take damage of a type"))
def f3167(c: Cast) -> None:
    """`DamageRolled` is announced above the resistance block in
    `resolve.damage`, so resistance laid from an interrupt on it covers
    the triggering blow as well as the rest of the round.

    Re-read, and the marker was aimed at the wrong verb: nothing here
    is *spent* except the power point, which `c.spend_points` already
    took. "You have not yet expended your racial power" is a **read**,
    and `c.expended` is the read -- the rows this creature has used up.
    `r33` prints thirteen racial powers, one per manifestation, and a
    character takes one, so the condition is that none of the ones it
    knows is among them.

    The point has to be there too: `c.spend_points` returns what it
    actually took, and a pool at zero buys nothing.
    """
    spent = c.expended(on=c.me)
    if any(ref in spent for ref in _R33):
        return
    if not c.spend_points(1):
        return
    c.resist(5, c.trigger.dtype, on=c.me, until=When.SONT)


@power("f3168", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3168(c: Cast) -> None:
    """"Your p377 power gains the augmentable and teleportation keywords.
    When you would use p377, you can spend 1 power point to also teleport 3
    squares as a free action after you become invisible."

    "**After** you become invisible" is the whole of why `p377` asks for the
    lend at the end of its body rather than the start -- the invisibility is
    laid first and the teleport follows it.

    The teleportation keyword the card also grants is `c.counts_as_keyword`,
    laid on the row rather than on this feat: a keyword is read off the row
    being used, so a feat that kept its own would answer for nothing. The
    verb was `c.grant_keyword` in the first draft, which does not exist --
    `types.py` caught it.
    """
    def clause(use: Cast) -> None:
        use.teleport(3, who=use.me)

    c.counts_as_keyword("p377", Keyword.TELEPORTATION, on=c.me,
                        until=When.ENCOUNTER)
    c.lend_augment("p377", 1, clause, on=c.me, until=When.ENCOUNTER)


@power("f3169", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p2482",
       on=Trigger(PowerUsed, _used("p2482"), "you use that power"))
def f3169(c: Cast) -> None:
    """Both halves now, and the lengthening reaches inside nothing.

    `p2482` does not hard-code its distance -- it reads
    `c.squares_for(c.ref, 3)` so that another row can stretch it -- so the
    two extra squares are an ordinary `c.extend_move`, the same write
    `f1236` makes on the same row. The old marker asked for a `choice=`
    on the spend; the choice is `c.may` and the spend is plain
    `c.spend_points`, both of which were already here.

    **The window is why this works.** `PowerUsed` is announced *before*
    the body runs, so the modifier is laid before `squares_for` is read.

    Held until the end of this turn rather than for the encounter: the
    offer is made per use, and a second use in the same fight -- the
    power's own charge handed back by something else -- must be paid for
    again rather than riding the first point.

    The point is asked for only if there is one, because `c.may` offering
    a spend that cannot happen is a question with one honest answer."""
    paying = c.points() and c.may("spend 1 power point", who=c.me)
    if paying and c.spend_points(1):
        c.extend_move("p2482", 2, on=c.me, until=When.EONT)
    c.insubstantial(on=c.me, until=When.EONT)


@power("f3174", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3174(c: Cast) -> None:
    """Trades the hit points `p2485` would restore for a power point.

    Both halves turned out to be sayable. Forgoing the healing is `Healed`
    answered in the before window, the way `c.half_healing` changes an
    amount rather than clawing it back -- the same hold `f3130` carries.
    Handing a point back is the write `Cast.transfer_points` already makes
    on somebody else's pool (`theirs.points += gone`), clamped by the
    printed maximum, because a regained point is one that was spent.

    `PowerUsed` is announced *before* the body runs, which is what makes the
    arming reliable here: the heal has not happened yet when the row is
    seen, so the window is still open."""
    from combat_engine.engine.components import PowerPoints
    from combat_engine.engine.events import Healed

    me, armed = c.me, {}

    def arming(ev: PowerUsed) -> None:
        if ev.actor == me and ev.power == "p2485":
            armed["on"] = True

    def forgo(ev: Healed) -> None:
        if ev.target != me or not armed.pop("on", False) or ev.amount <= 0:
            return
        if not c.may("regain a power point instead of the hit points", who=me):
            return
        ev.amount = 0
        pool = c.world.get(me, PowerPoints)
        if pool is not None and pool.points < pool.maximum:
            pool.points += 1

    c.watch(PowerUsed, arming, until=When.ENCOUNTER, on=me,
            label=f"{c.ref} arming")
    c.watch(Healed, forgo, until=When.ENCOUNTER, on=me, window=Window.BEFORE,
            label=c.ref)


@power("f3175", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f3175(c: Cast) -> None:
    """The saving-throw context carries the keywords of the row that laid
    the effect, so "against poison effects" is a real narrowing rather
    than a guess at a label."""
    me = c.me
    c.resist(5, DamageType.POISON, on=me, until=When.ENCOUNTER)
    c.bonus(
        "save", 2, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: Keyword.POISON in ctx.get("keywords", ()),
    )
