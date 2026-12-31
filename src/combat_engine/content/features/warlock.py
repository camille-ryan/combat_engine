"""Warlock: the sub-options printed inside the class features.

`cf:warlock-f0` through `cf:warlock-f4` are in `features/strikers.py`, and
nothing here is a feature of its own: each row hangs off one of those.

**The pact, as a choice.** `cf:warlock-f1` is one feature with seven legs
printed under it, and each leg is a `-f1sN` ref. A leg names an at-will
the character simply *knows* and a boon that pays when a cursed enemy
falls. Only the first half is written here: the boons are already paid,
two of them by `cf:warlock-f1`'s own watch and two by rows of their own
(`p4311`, `p16254`), so arming any of them again would pay the printed
sentence twice. Granting the at-will is the half nothing else says --
`chargen.loadout` samples at-wills, so a warlock built here usually does
not have the one its leg says it always has. `cf:warlock-f0` grants its
card for that same reason.

**A boon can be traded away.** Four cards say "instead of your normal pact
boon" and name no pact, so each payout offers itself as the clause `BOON`
and the trading row registers against every ref in `BOONS` -- the shape
`f3232` already had against this leg's narrower `BOON_REGAIN`. The two
payouts in this file offer it; the two outside it do not yet, and `BOONS`
says which. #641.

All seven legs have an entry in `chargen.BUILDS["warlock"]` now and gate
on it with `c.build`. Three of them were written behind a gate no leg
answered and marked `todo=("chargen.BUILDS",)`; the legs landed, so the
marker came off and the bodies were already right.

**Ten of the refs in this batch are not here.** The importer mints a ref
for every card printed on the class page, and most of those cards already
have a compendium entry that is written -- a pact's at-will is printed in
both places, and so is the curse. Declaring the second printing would put
the same card in the menu twice. The skipped refs and the rows that
already carry them are in the report.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.builds import on_leg
from combat_engine.content.features.strikers import (
    PRIME_SHOT_BONUS,
    extra_damage,
    nearest_to_target,
    pay_extra,
)
from combat_engine.engine import (
    AT_WILL,
    CON,
    DEFENCES,
    ENCOUNTER,
    FORT,
    FREE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    SELF,
    STANDARD,
    WILL,
    ActionType,
    Attack,
    AttackRolled,
    Cast,
    Condition,
    DamageRolled,
    DamageType,
    Dropped,
    Health,
    Hit,
    Keyword,
    Miss,
    PowerUsed,
    Ranged,
    Relation,
    SavingThrow,
    SkillCheck,
    Trigger,
    When,
    cursed_by_me,
    get,
    power,
)

ARCANE_IMPLEMENT = [Keyword.ARCANE, Keyword.IMPLEMENT]

#: The row that lays the curse, and the label its extra damage is filed
#: under. A curse from anywhere else has to use the same one.
CURSE = "cf:warlock-f4"

#: The four types an elemental affinity replaces. *"Your elemental
#: affinity's damage type replaces each instance of force, necrotic,
#: poison, and psychic damage that the power deals."* -- `cf:warlock-f1s1`.
#: Named here because the card names four and a row written against one
#: would recolour everything the character casts.
_AFFINITY_REPLACES = (
    DamageType.FORCE,
    DamageType.NECROTIC,
    DamageType.POISON,
    DamageType.PSYCHIC,
)

#: The sorcerer-king boon's charge. A `c.spend_charge` key, **not** the
#: leg's own encounter use, and the distinction is #529: a trait is
#: `action=NONE` with no trigger, so `turns.arm_traits` spends its single
#: use at arming, before round 1. This row was written against that use and
#: the charge was gone before `p12887` could ever reach it -- driven, 0 -> 1
#: across `arm_traits` for all seven legs, with `c.expend_row` then False.
#:
#: Named here because three files spend or restore it and a second spelling
#: of the key would be two resources that look like one.
FELL = "cf:warlock-f1s4:boon"

#: How far from the target `cf:warlock-f1c11` may settle the curse, as a
#: raise an item may change. The printed 3 is a literal inside that row's
#: own body and `i1825x1` prints "can be within 5 squares of the target
#: instead of 3" -- so the laying row reads the raise rather than the item
#: reaching into a literal, which is what #715 settled and what
#: `controllers.IMPOSITION_RAISE` is beside it for.
#:
#: Named here rather than in the item file for that reason: this is the
#: reader, and a second spelling on the laying side would be a hold nobody
#: consults.
SPREAD = "warlock:f1c11-spread"

#: The clause name `cf:warlock-f1s4` offers its regain under, so a feat can
#: replace it. `f3232` is the one that does -- it takes a power point
#: instead of the charge coming back.
BOON_REGAIN = "boon_regain"

#: The clause name every leg offers its **whole** payout under, for a card
#: that trades the boon away and names no pact -- `f3444` is the one that
#: does. `BOON_REGAIN` above is narrower: one leg's half of the payout,
#: which is why both are offered and this one is offered outermost.
BOON = "boon"

#: Every ref a pact boon is paid at. A row trading the boon away registers
#: against each of them, because the card names no pact and cannot know
#: which leg the character took -- `c.pre_empt`'s own instruction, and a
#: registration against a row the character does not have never fires.
#:
#: **Four of the five offer `BOON` now.** The two that did not are the two
#: outside this file, and both were opened together: `cf:warlock-f1`, whose
#: three legs pay inline in `features/strikers.py`, and `p16254` in
#: `powers/warlock/pacts.py`. They took opposite readers and the reason is
#: the one `instead_of_now`'s docstring draws -- `cf:warlock-f1` pays inside
#: a watcher it installed itself, so `Cast.variant` is 0 for ever and only
#: `instead_of_now` can ask; `p16254` carries a declared trigger, so
#: `Triggers._ask` has already offered the substitution and plain
#: `instead_of` reads it.
#:
#: `cf:warlock-f1c12` **used to be the one left**, on the ground that it
#: "pays nothing at all until `c.active_vestige()` lands -- so there is no
#: payout to trade". That has landed: `cf:warlock-f1s6` offers the two
#: primary remnants and bargains with one, and the boon now pays whichever
#: clause the active remnant names. So it has a payout to trade like the
#: rest. Listing it here always cost nothing anyway: a registration against
#: a leg the character does not stand on never fires. #641, #1034.
BOONS = (
    "cf:warlock-f1",
    "p2094",
    "p2095",
    "cf:warlock-f1s4",
    "cf:warlock-f1c10",
    "cf:warlock-f1c12",
    "p16254",
    # **A feat, not a leg, and it belongs here for the same reason.**
    # `f2035` grants a remnant and pays that remnant's boon, so a card
    # trading "your pact boon" away has this to trade too. A registration
    # against a row the character does not hold never fires, so listing it
    # costs nothing and omitting it would make `f3444` silently miss the
    # one boon a feat pays. #1034.
    "f2035",
    # **The hexblade's own boon, added with the two rows that fire it.**
    # `cf:warlock-hexblade-f1` is *"you gain a power associated with your
    # pact"* and its body is a `c.grant_row` -- so on that chassis the
    # boon is this row being used, which is what `f2759` ("you can choose
    # to **gain** your [feature]") and `i698x1` ("your [feature]
    # **triggers**") both say. A card trading "your pact boon" away has
    # this to trade too, and a registration against a row the character
    # does not hold never fires. #1454.
    "cf:warlock-hexblade-f1",
)

_A_CURSED_ENEMY_FALLS = "an enemy under your curse drops to 0 hit points"


def pay_boon(c: Cast) -> bool:
    """Pay this warlock's pact boon **now**, from any trigger. Did it pay?

    The boon's payout, made callable. Two cards ask for it to fire from an
    event of their own rather than from the drop that normally causes it --
    `f2759` takes it early when a cursed enemy is first bloodied, `i698x1`
    adds that moment as a second trigger -- and both sat refused in play
    because there was nothing to call.

    **Why `c.use_power("cf:warlock-f1")` is not the answer**, which is the
    whole reason this exists: that row pays its three legs *inline, inside
    the watcher it installs*, so using it again installs a second watcher
    and pays nothing. Both markers had measured that. The other refs in
    `BOONS` are rows and `c.use_power` does reach those; this covers the
    one leg that is not, and dispatches to the rows for the rest so that
    one call is true for every pact.

    **The `BOON` clause is offered here**, so a card trading the boon away
    gets its substitution whatever caused the payout. That offer used to
    live in `features/strikers.py` beside the inline payout; it moved with
    the payout rather than being duplicated, which is what keeps `f3444`'s
    trade working from the new triggers too.

    `instead_of_now` and not `instead_of`, for the reason the old site
    gave: this runs inside a watcher, so there is no menu entry and
    `Cast.variant` is 0 for ever.
    """
    from combat_engine.content.powers.warlock.pacts import raise_tally

    me = c.me
    if c.build("dark"):
        c.instead_of_now(BOON, lambda: raise_tally(c), on=me)
        return True
    # The other pacts' boons are rows of their own, so the row is the
    # payout and offers `BOON` itself. `cf:warlock-f1` is skipped: it is
    # the one whose payout is the closure above.
    for ref in BOONS:
        if ref != "cf:warlock-f1" and c.knows(ref) is not None:
            return c.use_power(ref, who=me)
    return False


# -- the pacts ----------------------------------------------------------


def shadowed(world: Any, me: int) -> bool:
    """Concealed by the class feature, and not by a zone or the dark. It is printed on two
    pages under one name. Its watches are effects too, labelled with the bare ref. #2717."""
    return any(e.label.startswith(("cf:warlock-f3 concealment", "cf:warlock-binder-f5 concealment"))
               for e in world.effects.of(me))


@power(
    "cf:warlock-f1s0",
    level=0,
    cls="warlock",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    requires=on_leg("dark"),
    requires_text="needs the pact that prints it",
)
def warlock_f1s0(c: Cast) -> None:
    """This leg's boon is spent through a row, so the row is granted along
    with the at-will. Raising the tally it spends is `cf:warlock-f1`'s, and
    is not armed again here."""
    if not c.build("dark"):
        return
    c.grant_row("p3403")
    c.grant_row("p4311")


@power(
    "cf:warlock-f1s1",
    level=0,
    cls="warlock",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.ELEMENTAL],
    requires=on_leg("elemental"),
    requires_text="needs the pact that prints it",
)
def warlock_f1s1(c: Cast) -> None:
    """The affinity itself is `Build.element`, rolled once at chargen rather
    than after each rest -- nothing on a character survives a rest to be
    re-rolled -- and `c.element` reads the one the leg carries. This leg's
    boon is a row too, so it is granted rather than armed.

    The dropped clause is the substitution: on your own turn an arcane
    power's force, necrotic, poison or psychic damage may be dealt as the
    affinity's type instead. `c.deals` changes every type a creature deals
    rather than four named ones on one named row, so taking it would
    recolour the whole character.

    **Re-pointed twice, and the second time most of it landed.** The first
    re-point was off `c.deals(ref=)`: this card names no row, it names "an
    arcane attack power", a *class*. What it wanted instead was a narrowing
    by **keyword** and a narrowing on **four source types**, since the
    affinity "replaces each instance of force, necrotic, poison, and
    psychic damage" -- and without the second it would recolour every type
    the character deals, which is the widening the paragraph above
    describes.

    **Both of those are parameters now** (#711): `through=Keyword.ARCANE`
    and `from_` taking the set. The printed **may** is written too, and
    the moment to ask was there all along. Camille, asked directly,
    2026-11-11:

      > *"Make the decision when using the power."*

    So the offer is a `PowerUsed` watch. `dsl.use` announces that event
    **before the body runs** -- its own comment says so, *"`PowerUsed` was
    announced before the body ran"* -- so a retype laid in the handler is
    in place by the time any damage is rolled. `ref=ev.power` scopes it to
    the power being used, which is what makes this the card rather than a
    narrowing: my own note here proposed a choice made once per turn off
    `TurnStart`, and that would have recoloured a second, unasked-about
    power in the same turn.

    `ref=` rather than `once=True`: the card says the affinity *"replaces
    each instance"* the power deals, and `once=` is spent by the first
    blow -- which is wrong for anything hitting two creatures.

    **The question is asked a little more often than it can matter.** The
    gate is "an arcane attack power", not "an arcane attack power that
    deals one of the four", because only **14** of the 995 arcane attack
    rows declare one of those types in a header -- the other 964 set it in
    their bodies, and 242 do. `from_` makes the retype a no-op where the
    damage turns out to be something else, so the cost is a question, not
    a wrong number. A warlock uses its own handful of attacks, so in a
    fight that is a few offers rather than 995.

    "On your own turn" is **not** part of the gap: that same `TurnStart`
    watch scopes it, the way `f3225` brackets a hold around one power.

    The symbol is `c.deals(may=)` and not `c.deals(optional=)` or a bare
    `may`, for the reason the last one was chosen this way: `blocked.py`
    resolves a parameter name it can see on the signature as **existing**
    and does not read the value word, so a spelling already present would
    have reported this row READY on a facility nobody had built. Checked
    with `blocked._exists` before choosing, the same way
    `warlock.boon_instead_of()` was.
    """
    if not c.build("elemental"):
        return
    c.grant_row("p16256")
    c.grant_row("p16254")

    affinity = c.element()
    if affinity is None:
        return
    me = c.me

    def offer(ev: PowerUsed) -> None:
        """"When you use an arcane attack power ... you can change the
        damage type to match that of your current elemental affinity."""
        if ev.actor != me:
            return
        row = get(ev.power)
        if row is None or not row.is_attack:
            return
        if Keyword.ARCANE not in (row.keywords or ()):
            return
        if c.choose([affinity], f"{c.ref}: recolour it {affinity.value}",
                    optional=True) is None:
            return
        c.deals(affinity, from_=_AFFINITY_REPLACES, ref=ev.power,
                on=me, until=When.EOT)

    c.watch(PowerUsed, offer, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:warlock-f1s2",
    level=0,
    cls="warlock",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    requires=on_leg("fey"),
    requires_text="needs the pact that prints it",
)
def warlock_f1s2(c: Cast) -> None:
    """The at-will and the boon are both rows. The boon was paid by
    `cf:warlock-f1` with no row used, so `f293` and `f1358`, which wait for
    "you use p2094", never paid. #2442."""
    if not c.build("fey"):
        return
    c.grant_row("p1456")
    c.grant_row("p2094")


@power(
    "cf:warlock-f1s3",
    level=0,
    cls="warlock",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    requires=on_leg("infernal"),
    requires_text="needs the pact that prints it",
)
def warlock_f1s3(c: Cast) -> None:
    """As the leg above, for `f291` and `f2081`."""
    if not c.build("infernal"):
        return
    c.grant_row("p1458")
    c.grant_row("p2095")


@power(
    "cf:warlock-f1s4",
    level=0,
    cls="warlock",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    requires=on_leg("sorcerer-king"),
    requires_text="needs the pact that prints it",
)
def warlock_f1s4(c: Cast) -> None:
    """The at-will, and the pact boon that enhances a power.

    **The charge is its own state, and the first version of this row was
    wrong about that.** It read "the boon is a row with `usage=ENCOUNTER`,
    so its charge *is* a use of this feature" -- and a trait's single use is
    spent by `turns.arm_traits` at the start of the fight, so the charge was
    gone before `p12887` could reach it. Driven: `Powers.used` goes 0 -> 1
    across `arm_traits` for all seven legs, and `c.expend_row` then returns
    False every time. `c.times` does not exist either; that note named a
    verb that was never in the surface. #529.

    So the charge is `FELL`, a `c.spend_charge` key. Arming is free,
    spending is explicit, and both rests clear it -- which is what "you
    start each encounter with your boon unspent" needs.

    "When a creature affected by your cf:warlock-f4 drops to 0 hit points,
    your pact boon triggers" -- the regain is watched here rather than
    declared, because this row is also the thing that grants the at-will
    and a row holds a trigger **or** standing work, not both.
    """
    if not c.build("sorcerer-king"):
        return
    c.grant_row("p12887")

    def fell(ev: Any) -> None:
        if cursed_by_me(c.world, c.me, ev):
            # **Offered as a named clause, because a feat replaces it.**
            # `f3232` trades this regain for a power point, and "instead"
            # cannot be said from outside a row that does not offer the
            # clause. `instead_of_now` rather than `instead_of`: this fires
            # inside a watcher this row installed, so there was never a
            # menu entry and `c.variant` is 0 for ever -- the case that
            # verb's own docstring describes.
            #
            # `BOON` wraps `BOON_REGAIN` rather than replacing it. A card
            # saying "instead of your normal pact boon" names no pact and
            # registers against every leg, where `f3232` replaces this
            # leg's regain in particular -- two different trades, so two
            # clauses. Outermost, because taking the whole boon away leaves
            # no regain for the narrower clause to stand in for.
            c.instead_of_now(
                BOON,
                lambda: c.instead_of_now(
                    BOON_REGAIN, lambda: c.restore_charge(FELL)
                ),
            )

    c.watch(Dropped, fell, until=When.ENCOUNTER, on=c.me,
            label=f"{c.ref} regain")


@power(
    "cf:warlock-f1s5",
    level=0,
    cls="warlock",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    requires=on_leg("star"),
    requires_text="needs the pact that prints it",
)
def warlock_f1s5(c: Cast) -> None:
    """Both halves are rows and both are written -- the at-will has a
    compendium entry and the boon is below -- and the leg that says which
    warlock has them now exists."""
    if not c.build("star"):
        return
    c.grant_row("p1457")
    c.grant_row("cf:warlock-f1c10")


#: The two remnants the boon card names as **primary**, as its own clause
#: refs. `cf:warlock-f1c12`'s spec labels one boon clause with each, so this
#: is the printed list rather than a reading of it -- and refs, not names, so
#: `leaks.py` stays honest. Other remnants arrive from daily attack powers,
#: which the card says plainly ("other pact boons are described in the daily
#: attack powers that give you access to new vestiges") and which is why
#: `c.offer_vestige` takes `primary=` rather than owning the whole set.
_PRIMARY_REMNANTS = ("cf:warlock-f1c12s0", "cf:warlock-f1c12s1")

#: Remnants a row **grants**, beside the augment each adds to
#: `cf:warlock-f1c11`. Keyed by the remnant, which is the granting row's own
#: ref -- those remnants are named in prose and print no card, so the row
#: that hands one over is the only thing with a ref.
#:
#: **A table rather than a branch per ref**, because the pact page says the
#: set is open: *"you can gain temporary access to other vestiges by using
#: certain daily attack powers"*. One entry in the imported heroic tier,
#: which `c.bargain`'s docstring already measured ("the 2 printed clauses
#: plus 1 power that grants access"). The value is the clause's shape, not
#: a callable, because every such line so far is one slide.
_GRANTED_AUGMENTS = {"f2035": "f2035"}

#: **The remnants a daily attack power grants access to.** The leg prints
#: two primary ones and then says the rest are elsewhere: *"other pact
#: boons are described in the daily attack powers that give you access to
#: new vestiges"*. These are those powers, and the ref of the granting row
#: **is** the remnant's name here -- the same convention
#: `_GRANTED_AUGMENTS` already uses, and the reason there is no separate
#: vocabulary to keep in step.
#:
#: Each is offered only to a warlock who actually **knows** the row, which
#: is what `c.knows` is asked below: the card grants the vestige by
#: granting the power, so a warlock without the power has no bargain to
#: strike with that remnant.
_GRANTED_VESTIGES = (
    "p11303", "p6856", "p6857", "p6858",
    "p11304", "p11305", "p6860", "p6861",
)


def _granted_boon(c: Cast, active: str) -> None:
    """The pact boon of a remnant a daily attack power granted. #1346.

    Eight of these, one per row in `_GRANTED_VESTIGES`, and they were all
    dropped on the same false premise -- that the class carried two pact
    legs and so there was nothing to ask. It carries eight, and the
    machinery for exactly this was already built: `c.bargain`'s own
    docstring says its exclusivity is *"what makes the eight waiting rows
    writable"*.

    They sit together rather than in their eight files because they are
    one card's worth of dispatch -- `cf:warlock-f1c12` asks which remnant
    is active and pays that one -- and because a boon fires at a moment
    the granting row's body is long finished.

    **"One creature/ally within 5 squares" is a choice**, so it is
    `c.choose`n rather than taken as the first body found, which is the
    reading `cf:warlock-f1c12` already uses for its own adjacent ally.
    """
    def one(side: str, label: str, needs_curse: bool = False) -> int | None:
        pool = [w for w in c.within(5, side=side) if w != c.me]
        if needs_curse:
            pool = [w for w in pool if c.cursed(w)]
        if not pool:
            return None
        return pool[0] if len(pool) == 1 else c.choose(pool, label)

    if active == "p11303":
        # "A +2 power bonus to his or her NEXT attack roll": once=True is
        # the word "next", and the clock is how long it waits for one.
        mate = one("ally", "which ally gains the bonus to its next attack")
        if mate is not None:
            c.bonus("attack", 2, on=mate, kind="power",
                    until=When.EONT, once=True)
    elif active == "p6856":
        mate = one("ally", "which ally gains the temporary hit points")
        if mate is not None:
            c.temp_hp(max(0, c.int_mod), on=mate)
    elif active == "p6857":
        # "Cursed by you AND within 5 squares" -- both, and the curse half
        # is relational, so `c.cursed` asks about this warlock's own curse.
        who = one("enemy", "which cursed creature turns brittle", True)
        if who is not None:
            c.vulnerable(5, DamageType.THUNDER, on=who, until=When.EONT)
    elif active == "p6858":
        # The zone this remnant's own row left behind, found by the label
        # that row laid it under -- the boon fires long after that body.
        for zone, held in c.world.zones.all():
            if getattr(held, "label", "") == "p6858":
                c.move_zone(zone, 3)
                break
    elif active == "p11304":
        # Two clauses, two holds: nothing says both at once, and
        # `c.no_charge` is deliberately narrower than `c.no_walk` -- the
        # card takes the charge and the shift and leaves walking alone.
        who = one("enemy", "which cursed creature is pinned", True)
        if who is not None:
            c.no_charge(on=who, until=When.EONT)
            c.cannot_shift(on=who, until=When.EONT)
    elif active == "p11305":
        who = one("enemy", "whose Fortitude gives way")
        if who is not None:
            c.penalty(FORT, 2, on=who, until=When.EONT)
    elif active == "p6860":
        mate = one("ally", "which ally changes places with you")
        if mate is not None:
            c.swap(mate)
    elif active == "p6861":
        # "You **or** an ally", so the caster is a candidate -- which is
        # why this one does not use `one()`, whose pool leaves it out.
        catching = (Condition.DAZED, Condition.STUNNED,
                    Condition.IMMOBILIZED, Condition.RESTRAINED)
        pool = [c.me, *(w for w in c.within(5, side="ally") if w != c.me)]
        stuck = [w for w in pool if any(c.is_(cond, w) for cond in catching)]
        if stuck:
            who = stuck[0] if len(stuck) == 1 else c.choose(
                stuck, "who shakes a condition off")
            if who is not None:
                c.cure(*catching, on=who)


@power(
    "cf:warlock-f1s6",
    level=0,
    cls="warlock",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
    requires=on_leg("vestige"),
    requires_text="needs the pact that prints it",
)
def warlock_f1s6(c: Cast) -> None:
    """The leg, and the remnant it bargains with this fight.

    Printed: *"you can choose from between two or more vestige pacts to fuel
    your arcane power"*, and *"you have a pact boon associated with your
    active vestige"*. So a warlock on this pact always has one active, and
    which one is a per-fight choice -- which is exactly `c.bargain`'s
    shape and why it is state rather than a `Build` token.

    **The two primary remnants are the boon card's own clause refs.**
    `cf:warlock-f1c12`'s spec reads *"The pact boons associated with the
    primary vestiges are given below"* and then labels one clause with each,
    so `_PRIMARY_REMNANTS` is not a choice I made -- it is the card's own
    list, and `c.vestiges(primary=True)` hands it to any row that needs the
    subset.

    `c.bargain` does the choosing: it offers a `c.choose` over more than
    one, ends any standing bargain first, and is idempotent on re-arming.
    `usage=ENCOUNTER` is what re-establishes it each fight.

    **Was `dropped=("c.active_vestige()",)`**, and the clause it was missing
    is this one. The verb it named existed; what did not was anybody
    *offering* a remnant for it to be active among, so `c.active_vestige()`
    answered `""` for every reader. #1034 is where that was measured across
    the three rows waiting on it.
    """
    if not c.build("vestige"):
        return
    c.grant_row("cf:warlock-f1c11")
    c.grant_row("cf:warlock-f1c12")
    c.offer_vestige(*_PRIMARY_REMNANTS, primary=True)
    # **And the remnants this warlock's own dailies grant**, which nothing
    # offered before -- so eight printed pact boons had no remnant to be
    # active and could never pay. Offered without `primary=`, which is the
    # printed distinction: a card naming "one of your primary vestiges"
    # must not find these. #1346.
    c.offer_vestige(*(r for r in _GRANTED_VESTIGES if c.knows(r)))
    # `c.vestiges()` and not `c.vestiges(primary=True)`: the bargain is
    # among everything on offer, which is what "you can choose from
    # between two or more vestige pacts" says. With one it is taken; with
    # several `c.bargain` asks.
    c.bargain(*c.vestiges())


# -- the cards only a pact above prints ---------------------------------


@power(
    "cf:warlock-f1c10",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
    trigger=_A_CURSED_ENEMY_FALLS,
    on=Trigger(Dropped, cursed_by_me, _A_CURSED_ENEMY_FALLS),
    requires=on_leg("star"),
    requires_text="needs the pact that prints it",
)
def warlock_f1c10(c: Cast) -> None:
    """A bonus to one roll, kept until the end of your turn or until spent.

    The printed Prerequisite is the pact, and it is a leg now, so it is
    asked in the header like the other boons'.

    **All four rolls are written.** The old note said a modifier is laid
    against one named roll, which left the saving throw, the skill check
    and the ability check out -- but every one of those has a wide key that
    is already read: `durations` reads `"save"`, `skills.modifier` reads
    `"skill"` beside the narrow `skill:<name>`, and `skills.ability_check`
    reads `"ability_check"`.

    What `once=` cannot do is spend one bonus across four keys -- its
    branches are attack, damage and defence, and a check is none of them --
    so the latch is hand-rolled over the three events that announce a d20
    this creature rolled. Each drop lays its own untyped set, so three
    drops are the printed +3 on one roll rather than three separate +1s,
    and the first roll ends every set at once.

    The whole payout is offered under `BOON`, for a card that trades the
    boon away without naming a pact. **Plain `c.instead_of` here and not
    `instead_of_now`**: this row carries a declared trigger, so
    `Triggers._ask` has already offered each registered substitution as a
    way of taking the trigger and `c.variant` names the one chosen -- the
    distinction `instead_of_now`'s own docstring draws with `rt:r24-t0`."""
    me = c.me
    # **Read, not hard-coded, so an item can add to it.** `i2343p2` prints
    # "add the enhancement bonus of this rod to the bonus your pact gives
    # you", and there was no bonus to add to: the number lived inside this
    # body, which is the `change_amount` family's whole argument. One line,
    # and the row that wanted it had been marked for it in as many words --
    # "the one content line that would close this is in that file and not in
    # this one". #551's recorded verdict.
    #
    # The default stays the printed 1, so a warlock with no such item is
    # unchanged, and `amount_for` takes the largest rather than summing --
    # two items raising one boon is not two raises.
    def payout() -> None:
        boon = c.amount_for("cf:warlock-f1c10", 1)
        laid = [
            c.bonus(what, boon, until=When.EONT, on=me)
            for what in ("attack", "save", "skill", "ability_check")
        ]

        def spend(ev: Any) -> None:
            who = getattr(ev, "attacker", None)
            if who is None:
                who = getattr(ev, "actor", None)
            if who != me:
                return
            for eff in laid:
                c.end_effect(eff, on=me, why="used")

        for event in (AttackRolled, SavingThrow, SkillCheck):
            c.watch(event, spend, until=When.EONT, on=me)

    c.instead_of(BOON, payout)


def _granted_augment(c: Cast, victim: int, active: str) -> None:
    """The `p6855` augment of a remnant a daily attack power granted. #1348.

    The mirror of `_granted_boon`: that one is the pact boon and this is
    the augment, and the eight cards print both. `p6855` is the same card
    as `cf:warlock-f1c11` under a second compendium id -- byte-identical
    `spec` in `game.db` -- so these attach to the row that is already
    declared and nothing is missing from the import.

    **On a hit**, like every other branch here, because the leg says so
    and this card does not: *"you gain an additional effect, referred to
    as an augment, associated with your active vestige when you make a
    successful attack with this power"*.

    **All eight are written now**, and the order they fell is worth
    keeping, because each of the last four was called unsayable by a
    comment here and three of those four were wrong about why:

    * `p11303` and `p11304` -- the same verb pointed at opposite
      creatures, landed together in `ef92402a`;
    * `p6858` -- *"fire instead of psychic"* plus a concealment deny,
      landed in `ce3a3380`. Both halves were sayable; this docstring had
      said neither was, quoting a note that was already stale;
    * `p6856` -- an offered **damage transfer of an amount the player
      chooses**, and the only one of the four that really did want a new
      facility. `c.may` is yes or no and `c.choose` picks among things,
      so `c.choose_amount` was built for it on Camille's ruling (#1348:
      *"B. Do it right"*) rather than narrowing the card to
      all-or-nothing.

    So the pattern across the four: three were a bare call read as the
    verb's limit, and one was a genuine gap. #1348.
    """
    if active == "p11303":
        # *"whenever your p6855 target misses you or an ally with an
        # attack, the character it misses can shift 1 square as a free
        # action"* -- the shift is **granted to whoever was missed**, not
        # taken by the caster, so `on=` names `ev.target` and not `c.me`.
        # `c.grant_action` follows `c.target`, which the sibling row in
        # `powers/warlock/level_1.py` records costing it a whole clause:
        # a bare call hands the grant to the wrong creature and the
        # intended one's menu stays empty.
        #
        # `shift` is in `actions.GRANTABLE`, so the word has a reader --
        # the `#583` trap this verb now raises on.
        #
        # No `once=`: the card says *"whenever"*, and each miss is its own
        # offer.
        mine = {c.me, *c.allies()}

        def missed(ev: Miss) -> None:
            if ev.attacker != victim or ev.target not in mine:
                return
            c.grant_action("shift", FREE, squares_=1, on=ev.target,
                           until=When.EONT)

        c.watch(Miss, missed, until=When.EONT, on=c.me, label=c.ref)
    elif active == "p11304":
        # *"you can slide your p6855 target 1 square as a free action
        # whenever an ally hits it"* -- the caster's action this time, so
        # `on=c.me`, and the thing slid comes off a relation rather than
        # being passed: `actions._movement` builds one `slide_subject`
        # entry per destination for whatever the caster is `SUBJECT_OF`.
        #
        # **The relation is laid on a hold rather than set by hand**, for
        # the reason `p2094`'s version gives: a relation set directly
        # outlives the effect, and the grant would go on offering a slide
        # of a creature whose augment has expired.
        mates = set(c.allies())
        hold = c.world.effects.apply(
            victim, c.me, When.EONT, label=c.ref, by=c.ref,
            relations=[(Relation.SUBJECT_OF, c.me, victim)],
        )
        if hold is None:
            return

        def ally_hit(ev: Hit) -> None:
            if ev.target != victim or ev.attacker not in mates:
                return
            c.grant_action("slide_subject", FREE, on=c.me, until=When.EONT)

        hold.subs.append(c.world.bus.on(Hit, ally_hit, owner=c.me))
    elif active == "p6858":
        # *"Your p6855 attack deals fire damage instead of psychic damage.
        # The target loses concealment and cannot regain it until the end
        # of your next turn."*
        #
        # **Both halves, and `#1348` said neither was sayable.** It wrote
        # that *"nothing retypes one attack's damage; `c.deals` is
        # standing and class-wide, which is strictly wider than the
        # card"* -- true of a bare `c.deals` and false of the two
        # narrowings it already takes:
        #
        # * `ref="p6855"` is the one row the card names, which is the
        #   same selector `i2452p1` and `i1440p1` use for an arcane
        #   power and `#1460` added `from_=` beside;
        # * `once=True` is *"your p6855 attack"* -- one blow, spent by
        #   the one it recolours, which is `i2400p1`'s shape and what
        #   `todo.py` reddened on the moment `once=` landed.
        #
        # `from_=PSYCHIC` is the printed *"instead of psychic"*: a
        # p6855 attack that is somehow dealing something else is not
        # recoloured, which a blanket override would not have said.
        c.deals(
            DamageType.FIRE, from_=DamageType.PSYCHIC, ref="p6855",
            once=True, on=c.me, until=When.EONT,
        )
        # And the second half, whose own note in `p6858` was stale:
        # it said *"concealment is not denied -- nothing suppresses
        # it"*, and `c.no_conceal` is the deny verb the root
        # `CLAUDE.md` records as such.
        c.no_conceal(on=victim, until=When.EONT)
    elif active == "p6856":
        # *"The first time your p6855 target deals damage to an ally
        # before the end of your next turn, you can reduce that damage by
        # any amount and take damage equal to the amount of the
        # reduction. The damage has no type."*
        #
        # **The amount is `c.choose_amount`**, built for this row on
        # `#1348` -- Camille's ruling was *"B. Do it right"* over the
        # all-or-nothing reading this row was going to be written as.
        # `low=0` is the printed *"you can"*, so there is no `c.may`
        # above it: picking 0 reduces nothing and takes nothing.
        #
        # `prefer` is a judgement rather than a default for the reason
        # the verb's docstring argues -- this is a **paid** amount, so
        # the top of the range bleeds the warlock for an ally who may not
        # need it and the bottom makes the clause decoration. Soak what
        # would drop the ally and no more, and never more than would drop
        # the warlock: `c.missing` is how far down each one is, so
        # `hp - 1` is what each can take and stay up.
        #
        # `DamageRolled` and not `Hit`, because the number is what the
        # clause is about and `Hit` carries none -- `c.reduce` mutates
        # the rolled amount before it lands, which is the same event
        # `c.absorb` and the other 35 reducers answer.
        mine = set(c.allies())

        def soak(ev: Any) -> None:
            if ev.source != victim or ev.target not in mine:
                return
            if ev.amount <= 0:
                return

            def worth() -> int:
                # What it takes to keep the ally standing, capped at what
                # the warlock can take and stay standing himself.
                #
                # `Health` read directly, which is what the content rows
                # wanting an exact number already do: `c.missing` is the
                # distance **from maximum**, not what is left, and there
                # is no `c.hp`. Either creature missing its component is
                # a spawned thing with no hit points, so the clause has
                # nothing to judge and declines to the bottom.
                theirs = c.world.get(ev.target, Health)
                ours = c.world.get(c.me, Health)
                if theirs is None or ours is None:
                    return 0
                spare = max(0, ev.amount - max(0, theirs.hp - 1))
                return min(spare, max(0, ours.hp - 1))

            take = c.choose_amount(ev.amount, prefer=worth,
                                   prompt="how much of the blow to soak")
            spared = c.reduce(take, ev)
            if spared > 0:
                # *"The damage has no type"* -- untyped, and not from an
                # attack: it is the transfer, not a second blow.
                c.flat(spared, dtype=DamageType.UNTYPED,
                       from_attack=False, on=c.me)

        # `once=True` is the printed *"the first time"*, and it is spent
        # by the handler **doing** something -- a blow this clause
        # declined to soak has not used the one offer up.
        c.watch(DamageRolled, soak, until=When.EONT, on=c.me, once=True,
                label=c.ref)
    elif active == "p6857":
        c.damage("1d6", dtype=DamageType.THUNDER, on=victim)
    elif active == "p11305":
        c.damage("1d10", dtype=DamageType.POISON, on=victim)
    elif active == "p6860":
        c.penalty("attack", 2, on=victim, until=When.EONT)
    elif active == "p6861":
        c.push(max(0, c.int_mod), on=victim)


def _vestige_augment(c: Cast, victim: int) -> None:
    """The extra effect `cf:warlock-f1c11` gains from the active remnant.

    The card prints one Augment line per primary remnant and a third line
    sending the reader elsewhere for the rest:

        cf:warlock-f1c12s0  one ally who hits the target before the end of
                            your next turn can roll a saving throw
        cf:warlock-f1c12s1  you gain your cf:warlock-f2 bonus against the
                            target until the end of your next turn
        other vestige       see the entry on the daily power that granted
                            access to the vestige

    **Which clause belongs to which remnant is read off the source, not
    guessed, and three things agree.** The leg's own spec names its two
    primary remnants in order; `cf:warlock-f1c12` labels its two boon
    clauses in that same order, which is where `_PRIMARY_REMNANTS` comes
    from; and the *subject* matches independently -- the first clause of
    each pair is about an ally and the second of each is about
    `cf:warlock-f2`. Order alone would have been one coincidence away from
    wrong.

    **On a hit, which the leg states and this card does not.** The at-will
    prints its Augment lines with no `Hit:` prefix, so they read as
    standing effects; the pact says *"you gain an additional effect,
    referred to as an augment, associated with your active vestige **when
    you make a successful attack with this power**"*. That settles it, and
    it is why this is called from inside the hit branch rather than at the
    top of the body.

    **The second clause carries no gate, where `cf:warlock-f1c12`'s does,
    and the difference is the printed verb.** The boon says the bonus
    *"increases to +3"* -- an operation on a standing bonus, so it keeps
    `cf:warlock-f2`'s own "no ally nearer" condition. This one says you
    *gain* that bonus against the target: a grant, scoped to one creature,
    and conditioning it would make the augment worth nothing to a warlock
    who already has the feature it names. The amount is
    `PRIME_SHOT_BONUS` rather than a literal, so the two cannot drift.

    The third line is `_granted_augment`'s: each daily's own entry, by its ref.
    """
    active = c.active_vestige()
    if active == _PRIMARY_REMNANTS[0]:
        mine = set(c.allies())

        def granted(ev: Any) -> None:
            # "One ally **who hits the target**": the ally is identified by
            # the blow, not chosen, so there is nothing to `c.choose`.
            if ev.target != victim or ev.attacker not in mine:
                return
            c.save(on=ev.attacker)

        # `once=True` is the printed "one ally", and it is measured by
        # whether the handler *did* something -- so an ally hitting
        # somebody else, or one with nothing to shake off, does not spend
        # it on a creature the clause never helped.
        c.watch(Hit, granted, until=When.EONT, on=c.me, once=True,
                label=c.ref)
    elif active == _GRANTED_AUGMENTS.get(active):
        # **The third printed line, which defers rather than prints.**
        # "See the entry for the daily power that grants access to the
        # vestige" -- so the clause belongs to the granting row, and the
        # table below is read rather than the ref hard-coded, because the
        # set of granting rows is open in principle. One entry today.
        #
        # The branch is keyed on the **active remnant**, not on
        # `c.feat(...)`: a character can only have this remnant active if
        # the row that grants it handed it over, so the feat check would be
        # a second gate saying the same thing.
        c.slide(1, on=victim)
    elif active in _GRANTED_VESTIGES:
        _granted_augment(c, victim, active)
    elif active == _PRIMARY_REMNANTS[1]:
        c.bonus("attack", PRIME_SHOT_BONUS, on=c.me, until=When.EONT,
                kind="untyped",
                # Scoped to this creature and to ranged attacks, which is
                # what "your cf:warlock-f2 bonus against the target" says:
                # that feature's bonus is a ranged one.
                when=lambda ctx: (ctx.get("target") == victim
                                  and bool(ctx.get("ranged"))))


@power(
    "cf:warlock-f1c11",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=STANDARD,
    reach=Ranged(10),
    target=ONE_CREATURE,
    keywords=[*ARCANE_IMPLEMENT, Keyword.PSYCHIC],
    attack=Attack(CON, vs=WILL),
    # **The pact that prints it, which this row declared and this one did
    # not.** Its sibling `cf:warlock-f1c10` carries the same gate for the
    # same reason; this one carried none, and the draw dealt it to 56% of
    # infernal and 55% of dark hands -- both Constitution legs, which is
    # why the ability test let it through -- and 0% of vestige ones, the
    # only leg whose remnant its augment lines key off. So a warlock on
    # the wrong pact held a working at-will with three clauses that could
    # never fire, and the pact it belongs to got it by `c.grant_row`
    # above rather than from the pool. #1051, and #1043 is where the
    # 56/55 was first measured on its retired twin.
    requires=on_leg("vestige"),
    requires_text="needs the pact that prints it",
)
def warlock_f1c11(c: Cast) -> None:
    """The one at-will that moves the curse around: it lands on the target
    or on somebody standing near it.

    "Within the target's line of sight" is the target's question and
    `c.can_see` asks the caster's, so distance is what is checked. Placing
    the curse has to lay its extra damage too -- `c.curse` only sets the
    state -- so the rider `cf:warlock-f4` arms is armed here under the same
    label, which is what a curse from any second source needs.

    **The remnant's augment is written** -- `_vestige_augment` above, which
    carries the reading of which clause belongs to which remnant and why it
    lands on a hit.

    **The last clause is written, and the symbol it waited on was the wrong
    shape of question.** It was `dropped=("c.curse_damage()",)`, described
    as wanting the curse's damage *"payable on demand rather than on the
    next hit"* -- and that facility already existed. `strikers.pay_extra`
    is the payout half `extra_damage` arms, factored out of it because
    `f1722` pays the same sentence on a miss, and its own docstring
    anticipates this caller: *"answers whether it paid, so a row offering
    the choice can tell 'you had already used it' from 'there was nothing
    to add'."*

    What actually blocked the clause was one line of this body: the pool
    filtered out every creature already cursed, so the printed branch
    `if the creature is already cursed by you` could never be reached. The
    pool is everybody in reach now, which is what the card offers.
    """
    victim = c.target
    if not c.strike() or victim is None:
        return
    c.damage("1d6", c.con_mod, dtype=DamageType.PSYCHIC)
    # **Before the curse-placement block, which can return early.** The
    # augment is owed to a successful attack, and a hit that finds nobody
    # left to curse is still a successful attack.
    _vestige_augment(c, victim)
    # **`c.amount_for(SPREAD, 3)` rather than the literal 3**, so
    # `i1825x1` -- which prints "can be within 5 squares of the target
    # instead of 3" -- has something to raise. The printed 3 is the
    # default, so a warlock holding nothing stays at 3; `amount_for` takes
    # the largest, so the raise wins when it is standing. #715.
    reach = c.amount_for(SPREAD, 3)
    near = [victim, *(e for e in c.within(reach, of=victim, side="enemy") if e != victim)]
    # **Everybody in reach, cursed or not.** This filtered the cursed ones
    # out, and that is why the printed "if the creature is already cursed
    # by you" branch could never arise: the pool it reads could not hold
    # one. The choice itself is printed -- *"choose the target or a
    # creature within 3 squares"* -- so an already-cursed creature being
    # offered is the card, not a widening.
    pool = sorted(near)
    pick = c.choose(pool, f"{c.ref}: who the curse settles on") if pool else None
    if pick is None:
        return
    # Read before placing, because placing is what would make it true.
    already = c.cursed(on=pick)
    c.curse(on=pick)
    if already:
        # *"...if the creature is already cursed by you, you can deal your
        # cf:warlock-f4 extra damage to that creature instead of to the
        # target."* A printed **may**, so it is offered rather than taken,
        # and `pay_extra` answers whether the once-per-turn window was
        # still open -- which is how "declined" is told from "already
        # spent" without this row keeping a latch of its own.
        #
        # **No rider in this branch**, which is the "instead of" doing its
        # work: a creature already cursed by this warlock already carries
        # one, and arming a second would pay the curse twice from one
        # placement.
        if c.choose([pick], f"{c.ref}: deal the curse's damage to it now",
                    optional=True) is not None:
            pay_extra(c, CURSE, "1d6", on=pick, per_turn=True)
        return
    extra_damage(c, "1d6", applies=lambda t: t == pick, label=CURSE, per_turn=True)


@power(
    "cf:warlock-f1c12",
    level=1,
    cls="warlock",
    usage=AT_WILL,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ARCANE],
    requires=on_leg("vestige"),
    requires_text="needs the pact that prints it",
)
def warlock_f1c12(c: Cast) -> None:
    """One boon per remnant, and which one pays is whichever is active.

    The card prints both clauses and labels each with its remnant:

        cf:warlock-f1c12s0  one ally adjacent to you gains a +2 bonus to
                            all defenses until the end of your next turn
        cf:warlock-f1c12s1  the bonus to attack rolls from your
                            cf:warlock-f2 increases to +3 until the end of
                            your next turn

    **A row that paid both would be twice the card**, which is why this
    waited: both halves were sayable on their own and nothing said which
    fires. `c.active_vestige()` is that, now that `cf:warlock-f1s6` offers
    the two and bargains with one.

    **All four defences, not AC.** The card says *"all defenses"*, and
    `Cast.second_wind` records what that costs when only AC is laid: every
    creature two points easier to hit on the other three.

    **`+2` on top of `cf:warlock-f2`'s `+1`, with that row's own gate.**
    The printed line is *"increases to +3"* -- a replacement -- and this
    adds 2 to a standing 1, which is the same number by a different route.
    The route matters because the gate has to match: `cf:warlock-f2` only
    pays when no ally stands nearer the target, so a flat +2 would pay in
    cases the thing it is raising does not. `nearest_to_target` is
    `prime_shot`'s own predicate, shared rather than copied so the two
    cannot drift.

    Where the two readings would differ is if something *else* also moved
    `cf:warlock-f2`'s bonus -- then "+2 more" and "becomes 3" part company.
    Nothing in the tree does today; said here rather than silently assumed.

    The ally is `c.choose`n, because *"one ally adjacent to you"* is a
    choice and the first adjacent body is not an answer to it.
    """
    def pay() -> None:
        active = c.active_vestige()
        if active == _PRIMARY_REMNANTS[0]:
            mates = [a for a in c.within(1, side="ally") if a != c.me]
            if not mates:
                return
            mate = mates[0] if len(mates) == 1 else c.choose(
                mates, "which adjacent ally gains the defences")
            if mate is None:
                return
            for defence in DEFENCES:
                c.bonus(defence, 2, on=mate, until=When.EONT, kind="untyped")
        elif active == _PRIMARY_REMNANTS[1]:
            c.bonus("attack", 2, on=c.me, until=When.EONT, kind="untyped",
                    when=nearest_to_target(c))
        elif active in _GRANTED_VESTIGES:
            # The leg's third printed line: *"other pact boons are
            # described in the daily attack powers that give you access to
            # new vestiges"*. Those eight live in `_granted_boon`. #1346.
            _granted_boon(c, active)

    # **Offered as the named `BOON` clause, so a card saying "instead of
    # gaining your normal pact boon" can replace it.** That is `#641`, and
    # the note above `BOONS` records why this row was the one left out: it
    # paid nothing, so there was no payout to trade. It pays now.
    #
    # **`instead_of_now`, and the first draft got this wrong.** I reasoned
    # that a standard action with a menu entry means `Triggers._ask` has
    # already offered the substitution, so plain `instead_of` would read it.
    # The note above `BOONS` says the distinction is a **declared trigger**,
    # not a menu entry: `p16254` carries one, so `_ask` runs and
    # `instead_of` works; `cf:warlock-f1` pays inside a watcher it installed
    # and needs `_now`. This row has no `on=` at all, so `Cast.variant` is 0
    # for ever and it is the second case.
    #
    # Caught by the assertion that the clause is tradeable, which failed on
    # both halves -- the trade did not take and the payout still paid. A
    # wrap nothing tries to replace looks identical either way.
    c.instead_of_now(BOON, pay)
