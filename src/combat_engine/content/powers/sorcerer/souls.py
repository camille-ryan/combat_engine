"""Sorcerer: the fork the class page draws, and the utility that rewrites it.

The class's two builds are a choice of *source*, and the page gives each of
them four clauses. Two are written here: the damage every arcane power of
this sorcerer's gains, and the resistance -- chosen and kept on one leg,
rolled for each fight on the other. That is a class-page feature with no
compendium row, so it carries a `cf:` ref like every other one.

**The numbers are now transcribed and were previously guessed.** The
feature was written before the class features were imported, when nothing
could print them: the ladder was read off `p3763`'s own tier line and the
roll was a d6 over six types. The ladder turns out to be right -- 5, then
10 at 11th and 15 at 21st, on both legs. The roll was wrong: one leg picks
from six types and the other rolls a **d10** over ten.

**One printed clause is not here**, and it is in `docs/blocked.json`.
`cf:sorcerer-soul-pierce` is the sentence each source ends on -- the
caster's arcane powers ignore a target's resistance to the sworn type up
to the value of this one -- which `resolve.damage` has no way to be told.
The page prints two further sources, and `cf:sorcerer-soul-rest` says why
neither has a leg in `chargen.BUILDS`; nothing is invented for them here.

**It used to be two, and the second was the wild leg's Unfettered Power**
-- the riders on a natural 20 and a natural 1, held back on the reading
that they land *after* the attack's other effects and nothing announces
that moment. `PowerResolved` does, and carries every `AttackResult` with
its own `natural`, so `_unfettered` is written. That entry also said
*"each source ends with a rider on a natural 20"*: only one does. The
dragon leg's four printed clauses are Draconic Power, Draconic
Resilience, Dragon Soul and Scales of the Dragon, and all four are here.
#1533.

The type is held twice over: once in `c.resist`, which has nowhere to
record which type it covered, and once in a marker effect whose label names
it. `p3763` reads the marker, and ending the marker ends the resistance
with it -- so "change the resistance to one of the other damage types"
is one call rather than a search.
"""

from __future__ import annotations

from combat_engine.content.features.builds import on_leg
from combat_engine.engine import (
    AC,
    DAILY,
    ENCOUNTER,
    MINOR,
    NO_TARGET,
    PERSONAL,
    SELF,
    ActionType,
    Cast,
    DamageType,
    Effect,
    Gear,
    Keyword,
    When,
    power,
)
from combat_engine.engine.events import (
    AttackRolled,
    Bloodied,
    PowerResolved,
)

#: The armours the resilience clause rules out. Named rather than inverted
#: from the light list, because "not heavy" is the printed wording.
_HEAVY = ("chain", "scale", "plate")

#: The feature's ref, and the stem of both holds it lays.
SOUL = "cf:sorcerer-f0"

#: The source row each leg of the fork is, keyed by the leg `c.build`
#: answers. Two live here and two in `features/sorcerer.py`; the mapping is
#: by ref rather than by import, because the direction only ever needs the
#: string.
#:
#: Each is dealt on its own leg by `chargen.loadout` and gates itself off
#: the other three, so a sorcerer holds exactly one source.
#:
#: **These refs were landed on a false premise and the premise is worth
#: recording here, because it is the kind that reads as obvious.** `#1593`
#: held that an undeclared source made the feats its page prints
#: undealable, since `chargen.meets` answers a `{"ref": ...}` prerequisite
#: out of the hand and will not grant a leg from a parent. The second half
#: is true and the conclusion was not: `chargen.spawn` runs a **pre-feat
#: option pass** that puts the chosen `BUILD_OPTIONS` arm into the hand
#: whether or not a row declares it -- `#1427`'s wiring, which
#: `drivers.leg_feat_dealable` asserts for an arm that is undeclared to
#: this day. The measurement behind the claim called
#: `legal_feats(taken=loadout(...))`, and `loadout` carries declared rows
#: and not dealt options.
#:
#: The split below is still the right shape -- it is
#: `cf:sorcerer-elementalist-f2`'s, and `drivers.chassis` now reads one
#: parent and exactly one source on each of the four legs rather than two
#: legs whose count was one because nothing was declared -- but it bought
#: symmetry, not dealability.
_SOURCE_ROWS = {
    "cosmic": "cf:sorcerer-f0s0",
    "dragon": "cf:sorcerer-f0s1",
    "storm": "cf:sorcerer-f0s2",
    "wild": "cf:sorcerer-f0s3",
}

#: The six the leg that *chooses* may swear to. Untyped and force are not
#: on the printed list, and neither are necrotic, psychic or radiant.
SOUL_TYPES = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.POISON,
    DamageType.THUNDER,
)

#: The ten the other leg rolls a d10 across, in the printed order of the
#: table -- the order is the die, so it is not sorted or deduplicated.
ROLLED_TYPES = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.FORCE,
    DamageType.LIGHTNING,
    DamageType.NECROTIC,
    DamageType.POISON,
    DamageType.PSYCHIC,
    DamageType.RADIANT,
    DamageType.THUNDER,
)

ARCANE = [Keyword.ARCANE]


def soul_resist(level: int) -> int:
    return 5 + 5 * ((level >= 11) + (level >= 21))


def soul_damage(level: int) -> int:
    """What the source adds to an arcane power's damage, over the modifier.

    Both legs print the same ladder and differ only in which ability the
    modifier comes off, so the step is written once here.
    """
    return 2 * (level >= 11) + 2 * (level >= 21)


def _arcane_power(ctx: dict[str, object]) -> bool:
    """"The damage rolls of arcane powers", as a modifier gate.

    Asked of the row being used rather than laid flat, because a sorcerer
    swinging a mace is not casting and the printed line says arcane.
    """
    from combat_engine.engine.dsl import get

    declared = get(str(ctx.get("power") or ""))
    return declared is not None and Keyword.ARCANE in declared.keywords


def soul_of(c: Cast) -> DamageType | None:
    """Which type this sorcerer's soul currently resists, if any."""
    by_value = {d.value: d for d in DamageType}
    for effect in c.world.effects.of(c.me):
        if effect.label.startswith(_SWORN_TO):
            return by_value.get(effect.label.rsplit(" ", 1)[1])
    return None


#: The stem of the marker alone. **Not** `SOUL`: every modifier and watch
#: this feature lays is labelled with the ref, so a swap that swept up
#: everything starting with it took the damage bonus and the riders down
#: with the resistance -- and then found no marker to read, which left
#: `p3763` doing nothing at all.
_SWORN_TO = f"{SOUL} is "


def wear_soul(c: Cast, kind: DamageType) -> Effect | None:
    """Swear the soul to a type, dropping whatever it was sworn to before.

    Only the marker is ended here. The resistance goes with it: the marker
    carries an `on_end` that takes it down, which is the one place the
    pairing is written.
    """
    for effect in list(c.world.effects.of(c.me)):
        if effect.label.startswith(_SWORN_TO):
            c.world.effects.end(effect, "the soul changed")
    guard = c.resist(soul_resist(c.level), kind, until=When.ENCOUNTER)
    mark = c.effect(f"{SOUL} is {kind.value}", until=When.ENCOUNTER, on=c.me)
    if mark is not None and guard is not None:
        mark.on_end.append(lambda: c.world.effects.end(guard, "the soul changed"))
    return mark


def _scales(c: Cast) -> None:
    """"The first time you become bloodied during an encounter, you gain a
    +2 bonus to AC until the end of the encounter."

    Once, and the latch is here rather than `once=True` on the watch --
    `c.watch(once=True)` spends itself on the first event of the class
    whoever it is about, and a bloodied ally is not this sentence.
    """
    me = c.me
    done: list[bool] = []

    def on_blood(ev: Bloodied) -> None:
        if ev.actor != me or done:
            return
        done.append(True)
        c.bonus(AC, 2, until=When.ENCOUNTER, on=me, kind="untyped")

    c.watch(Bloodied, on_blood, until=When.ENCOUNTER, on=me, label=SOUL)


def _chaos_burst(c: Cast) -> None:
    """"Your first attack roll during each of your turns determines a
    benefit you gain in that round."

    Even buys a point of AC to the start of the next turn; odd buys a
    saving throw. The throw is a real one against whatever the sorcerer is
    carrying, and `bare=False` is deliberate -- with nothing to shake off
    there is nothing for the clause to do, which is what the sentence
    comes to.

    "The first during each of your turns" is latched on the round and the
    initiative slot together, because a creature with two turns in a round
    gets the benefit on each.
    """
    me = c.me
    seen: dict[int, object] = {}

    def on_roll(ev: AttackRolled) -> None:
        if ev.attacker != me:
            return
        fight = c.world.encounter
        if fight is None or c.world.turn != me:
            return
        now = (c.world.round, fight.index)
        if seen.get(me) == now:
            return
        seen[me] = now
        if ev.natural % 2 == 0:
            c.bonus(AC, 1, until=When.SONT, on=me, kind="untyped")
        else:
            c.save(on=me)

    c.watch(AttackRolled, on_roll, until=When.ENCOUNTER, on=me, label=SOUL)


def _unfettered(c: Cast) -> None:
    """"When you roll a natural 20 on an attack roll for an arcane power,
    you slide the target 1 square and knock it prone after applying the
    attack's other effects. When you roll a natural 1 ... you must push
    each creature within 5 squares of you 1 square."

    **`PowerResolved`, which is the whole of why this is writable now.**
    `docs/blocked.json` carried this clause as `cf:sorcerer-soul-nat20`,
    wanting *"an event announcing a power use's finished effects, carrying
    the natural roll"* -- on the reading that `AttackRolled` is the only
    event carrying the natural and fires before the damage, while `Hit`
    carries none at all. Both halves of that are still true and the
    conclusion no longer is: `PowerResolved` is emitted after the body has
    run and carries **every** `AttackResult` the use produced, each with
    its own `natural` and `target`. So the printed *"after applying the
    attack's other effects"* is the event's own moment rather than
    something to arrange.

    **`natural`, not `critical`.** The card names the face. A row that
    widens the critical range -- or a `crit_becomes` -- makes a 19 a crit
    and does not make it a natural 20, and reading `critical` here would
    pay the slide on it.

    **No latch, and that is measured rather than assumed.** A rider is a
    `use` of its own and announces its own `PowerResolved` with its own
    result object, so one swing's roll is never carried by two events --
    checked on `p3162` under a loaded die: one event, one roll. Each
    attack roll therefore counts once, which is what the card says.

    `side="other"` for the natural 1: *"each creature within 5 squares of
    you"* is everybody but the sorcerer, allies included, and the card
    says **must**, so nothing is offered.
    """
    me = c.me

    def done(ev: PowerResolved) -> None:
        from combat_engine.engine.dsl import get

        if ev.actor != me:
            return
        row = get(ev.power)
        if row is None or Keyword.ARCANE not in (row.keywords or ()):
            return
        for res in ev.rolls:
            if res.natural == 20 and res.target:
                c.slide(1, on=res.target)
                c.prone(on=res.target)
        if any(res.natural == 1 for res in ev.rolls):
            for who in c.within(5, side="other"):
                c.push(1, on=who)

    c.watch(PowerResolved, done, until=When.ENCOUNTER, on=me, label=SOUL)


def _resilience(c: Cast) -> None:
    """"While you are not wearing heavy armor, you can use your Strength
    modifier in place of your Dexterity or Intelligence modifier to
    determine your AC."

    `chargen.defences` has already put the better of Dexterity and
    Intelligence into the number, so what this is worth is the difference
    and nothing else. A swap written as a replacement would have to reach
    into a component the feature does not own.
    """
    gear = c.world.get(c.me, Gear)
    if gear is not None and gear.armour in _HEAVY:
        return
    step = c.str_mod - max(c.dex_mod, c.int_mod)
    if step > 0:
        c.bonus(AC, step, until=When.ENCOUNTER, on=c.me, kind="untyped")


def _rolled_soul(c: Cast) -> int:
    """The d10 the wild soul rolls, after `f2806`'s call if it is held.

    *"When you roll for your Wild Soul resistance, choose 1-5 or 6-10. If
    the result of your first die roll is within the range selected, you
    can choose any result to replace that die roll."*

    **The clause lives here rather than in the feat**, which is this
    tree's convention for a feat naming one power: *"a feat that names
    one power writes its clause into that power, gated on
    `c.feat(...)`"*. The feat's own note called the gap "the moment" --
    the roll happens while the trait arms and is announced to nobody, so
    a call made from the feat could only come after the answer was known
    and would be free every time. Written here, the call is taken
    **before** `c.roll`, which is the only place that moment exists.
    #1532.

    So no engine change: `c.on_feature_roll()` named a facility for
    reaching into this roll from outside, and the convention says the
    clause comes inside instead.

    **No `c.credit("f2806")` block, deliberately.** That was the first
    draft and it was decorative: `credit` stamps whatever
    `Effects.apply` lays inside the block, and this clause lays nothing
    -- it changes which *number* comes back, and the resistance is
    `wear_soul`'s a step later. Crediting that to the feat would say the
    feat granted the resistance, which it does not; the feat only chose
    its type. `implemented_in=` on `f2806` is what stops it reporting
    SILENT.

    Ten types for ten faces, so *"any result"* is any of them.
    """
    if not c.feat("f2806"):
        return c.roll("1d10")
    half = c.choose(["1-5", "6-10"], f"{SOUL}: call a half of the die")
    rolled = c.roll("1d10")
    low = rolled <= 5
    if half is None or (half == "1-5") is not low:
        return rolled
    picked = c.choose(
        list(range(1, len(ROLLED_TYPES) + 1)),
        f"{SOUL}: the call landed -- choose any result",
    )
    return picked if picked is not None else rolled


@power(
    SOUL,
    level=0,
    cls="sorcerer",
    # A trait: the soul is simply what the sorcerer is, and nobody spends
    # an action on it.
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
)


def sorcerer_soul(c: Cast) -> None:
    """Everything the chosen source is, bar the clause nothing can hear.

    One leg picks its resisted type from six and keeps it; the other rolls
    a d10 across ten. The roll is taken here rather than at an extended
    rest for the reason the wizard's book is prepared here: arming a trait
    is the only moment the engine has, and it is the same moment for
    everything that reads it.

    The damage is the same ladder on both legs and differs only in the
    ability, so it is laid here and each source row below carries only the
    two clauses its own page adds. That is `cf:sorcerer-elementalist-f2`'s
    arrangement and the reason is the same one its docstring gives: written
    into both arms it would be two rows that mostly repeated each other.

    **The handing-over is a no-op for a dealt sorcerer** -- `c.grant_row`
    returns `None` for a row the character already knows, and
    `chargen.loadout` deals every level-0 row of the class, leaving each
    arm to refuse itself on the three legs it is not for. It is written for
    the creature assembled by hand, which would otherwise hold the leg and
    none of what it buys.
    """
    for leg, ref in _SOURCE_ROWS.items():
        if c.build(leg):
            c.grant_row(ref)
    if c.build("dragon"):
        ability = c.str_mod
        kind = c.choose(list(SOUL_TYPES), f"{SOUL}: which damage type")
    elif c.build("wild"):
        ability = c.dex_mod
        kind = ROLLED_TYPES[(_rolled_soul(c) - 1) % len(ROLLED_TYPES)]
    else:
        return
    c.bonus(
        "damage",
        ability + soul_damage(c.level),
        until=When.ENCOUNTER,
        on=c.me,
        kind="untyped",
        when=_arcane_power,
    )
    if kind is not None:
        wear_soul(c, kind)


@power(
    "cf:sorcerer-f0s1",
    level=0,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
    requires=on_leg("dragon"),
    requires_text="needs the dragon source",
)
def sorcerer_f0s1(c: Cast) -> None:
    """The source sworn to a type it keeps, and the two clauses only it has.

    Its other two -- the damage over Strength and the resistance itself --
    are printed identically by the wild source and are laid by the parent,
    which is why this body is two calls rather than four.

    **It was not declared at all until `#1593`.** The clauses were
    written, in the parent, and played; what this row adds is that the
    source is a row of its own, like the other three, so nothing has to
    read a branch to find out what the dragon soul does.

    `#1593` also claimed it unblocked the three feats this page prints.
    That was wrong -- see `_SOURCE_ROWS` above for why, and
    `drivers.leg_feat_dealable` for the wiring that was already doing it.
    """
    _resilience(c)
    _scales(c)


@power(
    "cf:sorcerer-f0s3",
    level=0,
    cls="sorcerer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
    requires=on_leg("wild"),
    requires_text="needs the wild source",
)
def sorcerer_f0s3(c: Cast) -> None:
    """The source that rolls its type, and the two clauses only it has.

    The roll stays in the parent rather than moving here, and that is not
    arbitrary: `f2806`'s clause is written into `_rolled_soul` and that
    feat carries `implemented_in=("cf:sorcerer-f0",)`, so moving the roll
    would move where its clause lives and leave the pointer naming a row
    that no longer holds it -- `#553`'s gate, which is the one `lint.py`
    reads. The type and the ladder are the parent's half either way.

    `#1593` claimed this row unblocked the thirteen feats this page
    prints. It did not: `spawn`'s pre-feat option pass was already
    supplying the ref. See `_SOURCE_ROWS` above.
    """
    _chaos_burst(c)
    _unfettered(c)


@power(
    "p3763",
    level=2,
    cls="sorcerer",
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
)
def p3763(c: Cast) -> None:
    """"One of the **other** damage types" -- the one it already resists is
    not on offer, which is what makes this a change rather than a renewal.

    The ally's share is a separate resistance of its own rather than the
    sorcerer's stretched over two creatures, because the printed amount is
    5 and the sorcerer's is not.
    """
    was = soul_of(c)
    if was is None:
        return
    # "One of the **other** damage types" is read off the list the soul was
    # sworn from, which is six on one leg and ten on the other -- offering
    # the six to a sorcerer whose soul is one of the other four would have
    # left the row unable to name the type it already has.
    pool = ROLLED_TYPES if c.build("wild") else SOUL_TYPES
    kind = c.choose(
        [k for k in pool if k is not was], f"{c.ref}: which damage type now"
    )
    if kind is None:
        return
    wear_soul(c, kind)
    mates = [a for a in c.allies() if c.adjacent(a)]
    if mates:
        mate = c.choose(mates, f"{c.ref}: who shares the resistance")
        if mate is not None:
            c.resist(soul_resist(c.level), kind, on=mate, until=When.ENCOUNTER)


#: The weapon `f1028` names, mirrored from `feats/general_u.py`.
#:
#: Duplicated deliberately rather than imported: nothing under
#: `content/powers/` imports from `content/feats/` anywhere in the tree,
#: and one ref constant is a smaller cost than opening that direction for
#: a single card. `leaks.py --cited` keeps both honest, since this is a
#: ref and not a name.
_F1028_WEAPON = "w3594"
_F1028 = "f1028"
_F3435 = "f3435"


def _aimed_through_f1028(c: Cast) -> bool:
    """Is this use being aimed in melee through the aiming `f1028` offers?

    The **pre-strike** form of `feats/general_u._through_an_offered_aiming`,
    which reads a `branch` off an attack event and so can only answer after
    the swing. A variable-energy row rolls its damage type *before*
    `c.strike()`, so the question has to be answerable first.

    `f1028` offers a **ranged** sorcerer power an extra melee aiming rather
    than replacing its printed one (`#614`), and `dsl.branches_for` appends
    contributed aimings after the printed ones -- so an index at or past
    the printed count is by definition an aiming some feat added. That is
    the same reasoning the event-side test uses; only the source of the
    index differs.
    """
    from combat_engine.engine.dsl import get

    row = get(c.ref)
    if row is None or row.reach is None or row.reach.kind != "ranged":
        return False
    if c.branch < len(row.branches):
        return False
    if not c.feat(_F1028):
        return False
    gear = c.world.get(c.me, Gear)
    return gear is not None and any(w.ref == _F1028_WEAPON for w in gear.held)


def rolled_face(c: Cast, among: tuple[DamageType, ...], *,
                twice: bool = False) -> int:
    """The printed d6 **face**, rolled twice and chosen when `f3435` applies.

    `rolled_energy` below is this with the face resolved to a type, and
    exists because most of these rows want only the type. `p1163` wants
    the face, because its card reads *"roll a d6 to determine the attack's
    damage type **and effect**"* -- the number carries a rider as well as
    an element.

    Camille's second ruling on `#1606`, asked directly, 2026-11-27:

    > *"the whole result moves"*

    So on that card choosing a roll brings its rider, not just its
    element. Returning the face is what makes that sayable: the row maps
    one number to a type and to an effect, exactly as the printed table
    does.

    The options offered are the two **types**, which is how a player
    recognises a result -- the rider follows from the face and is not a
    second choice.
    """
    first = c.roll("1d6")
    if not (twice and _aimed_through_f1028(c)):
        return first
    second = c.roll("1d6")
    if second == first:
        return first
    with c.credit(_F3435):
        picked = c.choose([among[first - 1], among[second - 1]],
                          f"{c.ref}: which energy type")
    if picked is None:
        return first
    return first if picked is among[first - 1] else second


def rolled_energy(c: Cast, among: tuple[DamageType, ...], *,
                  twice: bool = False) -> DamageType:
    """The printed d6 energy type -- rolled twice and chosen when `f3435`
    applies.

    `f3435`: *"when you use `f1028` to make a melee attack using a `c128`
    attack power that has a variable energy type, you can roll twice and
    choose either result for the energy type."*

    Camille's ruling on `#1606`, 2026-11-27:

    > *"Roll twice at the attack. This is for powers like `p10319` which
    > roll attack damage type at time of attack."*

    That settles the reading the row could not choose between. The Wild
    Soul's own d10 is rolled **once, at arming**, so a per-attack clause
    read against it would have been asking to re-roll something already
    spent. The ruling points instead at the rows that roll their type
    *in the body*, where there is a roll to double.

    **A printed "can" is a real choice**, so the second result is offered
    through `c.choose` rather than taken. Two equal rolls offer nothing and
    return at once, which keeps a pointless prompt off the page.

    The prerequisite is not re-checked here: `cf:sorcerer-f0s3` is a **column**
    enforced by `chargen.meets`, which is the convention for every
    printed prerequisite in this tree.
    """
    # Delegates to `rolled_face`, so one roll-and-choose exists rather
    # than two. `#1606`'s second ruling -- *"the whole result moves"* --
    # made the face the primitive and the type a read off it.
    return among[rolled_face(c, among, twice=twice) - 1]
