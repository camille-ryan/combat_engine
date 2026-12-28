"""Class-page features and their printed sub-options: warlord, artificer,
bard, swordmage.

Everything here whose ref ends in `-fNsM` is a **sub-option**: a build
choice printed under the feature. They were only extractable today.

**Thirteen of the refs dealt with this file are not declared here, on
purpose.** The extraction over-reached: a `-fNcM` ref is the feature
section's reprint of a card the compendium also gives a `p` ref, and four
`-fNsM` refs restate a branch their parent feature already implements.
Declaring either would put the same card in the menu twice -- two separate
uses of an encounter power -- or, for a modifier, silently double an
untyped number. They are listed in this batch's report so the extraction
can be fixed at the source, and there is no placeholder for them here
because a do-nothing row would hide the fault rather than record it.

What that leaves is the features themselves, the sub-options with no
sibling already in the tree, and one recurring gap: four artificer rows and
the bard's rest song happen *during* a rest.

**The rest itself is not the gap.** `turns.short_rest` and
`turns.extended_rest` both exist and both have callers now, so a marker
saying "there is no rest" would be a row refused in play for nothing.
What is missing is narrower and is what these rows name: nothing
**announces** a rest, so no row can run inside one -- `events.ShortRested` -- and
`turns.short_rest` does not spend healing surges, which is the only moment
the bard's song has to pay out at.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    NO_TARGET,
    ONE_ALLY,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    Ability,
    ActionPointSpent,
    ActionType,
    Cast,
    CloseBurst,
    Keyword,
    Trigger,
    When,
    World,
    get,
    power,
)
from combat_engine.engine.components import Powers
from combat_engine.engine.events import (
    Hit,
    ItemPowerUsed,
    Miss,
    PowerResolved,
    SurgeSpent,
)
from combat_engine.engine.query import distance_between, holding, team

from .builds import on_leg

ARCANE = [Keyword.ARCANE]
ARCANE_HEAL = [Keyword.ARCANE, Keyword.HEALING]
MARTIAL = [Keyword.MARTIAL]

#: The four defences, for the one option that lays a modifier on all of them.
_DEFENCES = (AC, FORT, REF, WILL)

#: **Gone, and the note it carried was false by the time it was read.**
#: `events.ShortRested` exists and `turns.short_rest` emits it per creature,
#: so "a row whose printed effect happens during a rest has nowhere to hang"
#: stopped being true -- and three rows went on naming it, which is what
#: made `todo.py` red: a symbol that has arrived is a stale marker, not a
#: leftover. Each of those rows now names what it actually waits on, and two
#: of them turned out to wait on nothing and are written.

#: The artificer's daily empowerments, and the ref the count is keyed on.
#: One at the start of a day; the card adds one per milestone and nothing
#: counts those (`c.milestone()`, six rows). A constant rather than a number
#: written twice, because `cf:artificer-f0` owns the allowance and the two
#: `-f0s*` options spend from it.
EMPOWERMENTS = 1
EMPOWERMENTS_REF = "cf:artificer-f0"


def empowerments(c: Cast) -> int:
    """How many empowerments this artificer gets today, after any feat.

    **Read, not the constant.** f3791 prints "you gain one additional use of
    the cf:artificer-f0 class feature per day", and the limit was a module
    constant three rows passed to `c.per_day_left` by hand -- so the feat had
    nothing to raise. `c.change_amount` is the write and this is the read,
    which is the same arrangement the aid grant uses.

    Named without a leading underscore because `f3791` is in another file and
    reads it. The constant stays as the printed number.

    **Plus one per milestone**, which is the second half of the printed
    sentence: "You begin each day with the ability to empower a magic item,
    and you gain one additional arcane empowerment for each milestone you
    reach." A *count*, not a yes -- this is the one row of
    `c.milestone()`'s seven that needs the number rather than
    `>= 1`, and it is why the reader returns an int. #666.

    Added **outside** `c.amount_for` on purpose. That door is `f3791`'s, and
    a feat that raises the allowance and a day that has reached two
    milestones are two separate reasons to get more: folded into one
    `amount_for` the feat could not tell its own grant from the day's, and
    whichever was read second would overwrite the first.
    """
    return c.amount_for(EMPOWERMENTS_REF, EMPOWERMENTS) + c.milestone()

#: What the reservoir is worth, and the key a feat adds to it on. `f2110`
#: doubles the bonus and writes the difference there; this row reads it when
#: it spends, so the feat may arrive after the charge was banked.
BANKED_CHARGE = 2
BANKED_CHARGE_KEY = "artificer:banked-charge"

#: The infusions crafted at an extended rest, and the ref the count is keyed
#: on. **The ref is this feature's own, not each card's**, which is the whole
#: of what `cf:artificer-f2` was missing: `p4128`, `p7635` and `p10187` each
#: counted their own `usage=ENCOUNTER` use, so one printed pool was three
#: separate allowances.
#:
#: Spelled `..._CRAFTED` and not `INFUSIONS`, because `feats/artificer_b`
#: already has an `INFUSIONS` and it is the **tuple of the three refs** --
#: two names differing only in which file they are in, meaning a count in
#: one and a card list in the other, is the near-collision `#719` records.
INFUSIONS_CRAFTED = 2
#: "At 16th level, you instead create three." The one tier line on this card
#: that moves the count rather than a number inside one of the three cards.
INFUSIONS_TIER = 16
INFUSIONS_TIER_CRAFTED = 3
INFUSIONS_REF = "cf:artificer-f2"

#: The other half of the same printed sentence: "but only one per round".
#: `once_per_round` is per row, so three rows carrying it allow three uses in
#: one round -- and on a one-use encounter power it is decoration anyway,
#: since `dsl.usable` already refuses a second use as expended. One label on
#: `Powers.latched` is the single hold the page describes.
INFUSION_ROUND = "cf:artificer-f2 this round"


def infusions(c: Cast) -> int:
    """How many infusions this artificer holds today, after anything raising it.

    `c.amount_for` rather than the constant, for the reason `empowerments`
    above reads one: `f3045` prints "use a cf:artificer-f2 power one extra
    time during the encounter", so the allowance has to be raisable from
    outside. That feat is refused in play on a gap of its own, so nothing
    writes through this door yet -- but a limit written twice is a limit a
    feat cannot reach, which is exactly what `#666` found here.

    Named without a leading underscore because the three cards are in
    another file and read it.
    """
    printed = (INFUSIONS_TIER_CRAFTED if c.level >= INFUSIONS_TIER
               else INFUSIONS_CRAFTED)
    return c.amount_for(INFUSIONS_REF, printed)


#: The label on the hold that **is** a banked reservoir, so a row can ask who
#: is carrying one. `c.lingers_label(BANKED_LABEL, on=ally)`.
#:
#: Both of `cf:artificer-f0s0`'s watches took `c.watch`'s default label --
#: `"<ref> trigger"` -- so the outer watch for the rest and the inner one for
#: the charge were indistinguishable, and an artificer with no charge at all
#: looked exactly like one carrying it. Three feats read this. #679.
BANKED_LABEL = "cf:artificer-f0s0 charge"


# -- artificer --------------------------------------------------------------


@power(
    "cf:artificer-f0",
    level=0,
    cls="artificer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
)
def artificer_empower(c: Cast) -> None:
    """The per-day allowance the two `-f0s*` options spend.

    **Written.** Three things had to exist and now all three do: a rest that
    announces itself (`events.ShortRested`), a day for "per day" to mean --
    Camille's answer, a long rest -- and somewhere for the count to live
    between fights.

    That last one existed already and could not be reached. `story.Sheet`
    has carried `per_day: dict[str, int]` and `per_day_left(ref, limit)` for
    a while, and its own note says "this is the counter they wanted; the rows
    still have to read it". A row runs on a board and has a `Cast`, not a
    sheet -- so the gap was the bridge, not the counter. `Powers.per_day`
    mirrors it in and out the way `Sheet.spent`/`Powers.used` already did,
    and `c.per_day_left`/`c.spend_per_day` are the reading.

    **The allowance is 1, plus one per milestone.** "You begin each day with
    the ability to empower a magic item, and you gain one additional arcane
    empowerment for each milestone you reach" -- and `c.milestone()` now
    counts them, so `empowerments` is the whole sentence rather than its
    first clause. This was the row that needed the *count* where the six
    item rows need only "at least one"; #666 read all seven and a count
    answers both.

    This row holds the count and spends nothing. The spending is
    `cf:artificer-f0s0`'s and `-f0s1`'s, each of which asks this allowance
    first -- which is why the limit is a module constant rather than a
    number written twice.
    """
    # Nothing to do at encounter start: the allowance is a count read at the
    # rest, and `Powers.per_day` already holds whatever the day has spent.
    # Declared so the count has an owner and a ref to be keyed on.
    limit = empowerments(c)
    c.note(f"{c.ref}: {c.per_day_left(EMPOWERMENTS_REF, limit)}"
           f" of {limit} empowerment(s) left today")


@power(
    "cf:artificer-f0s0",
    level=0,
    cls="artificer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
)
def artificer_empower_reservoir(c: Cast) -> None:
    """A reservoir banked in a weapon at a rest, worth +2 on one roll.

    **Written.** Both halves exist now: `c.boost_roll` (#495) adds to a roll
    already made, which is what the printed free action does, and
    `events.ShortRested` is the moment the reservoir is filled at.

    "The **wielder** of the implement or the weapon" -- not the artificer.
    The charge is laid on whoever is holding the empowered thing, which for
    a party is usually somebody else, so the watch is on the holder's own
    attack roll rather than on this caster's.

    "Or until it is expended" is why the hold ends with its own spending:
    one roll, not one per attack. `once=True` is the whole of that rule.

    **The wielder is chosen, and it was not.** This read `holder = me` with
    a comment saying somebody else's weapon "would want
    `cf:artificer-f0`'s allowance to say which item was chosen" -- which
    was wrong about where the decision lives: that row holds the day's
    *count* and knows nothing about hands. So every artificer banked the
    charge in its own weapon, the feature audited green, and it was
    narrower than its card in a way nothing reported. Worse, it made
    `f3046` -- written, and whose whole subject is *an ally* hitting with a
    boosted attack -- unable to pay out once. #679.

    `c.choose` over the artificer and its allies is the offer. **A creature
    and not an item**, which is a simplification worth stating: the card
    empowers "an implement or a weapon", and this engine banks the charge
    against a *roll* rather than against a thing in a hand, so there is no
    finer grain to choose at. The holder is the whole of what any reader of
    this needs.

    `until=When.ENCOUNTER` where the page says "until the end of your next
    extended rest". That is this engine's horizon rather than a reading of
    the card -- `chargen` says persistence does not exist -- and it is the
    same substitution `c.contract` documents for a disease stage.
    """
    me = c.me

    def bank(ev: Any) -> None:
        if getattr(ev, "actor", None) != me:
            return
        # **The reservoir costs an empowerment.** `cf:artificer-f0` holds the
        # day's allowance and this is one of the two things it pays for, so
        # banking without spending would make the feature free. The spend
        # answers False when the day is out, and then nothing is banked.
        if not c.spend_per_day(EMPOWERMENTS_REF, empowerments(c)):
            return
        # **Who is holding the empowered thing.** The artificer by
        # default, because `c.choose` falls back to the first option when
        # nothing is deciding -- so a board with no decider behaves as it
        # always did, and a party with one can put the charge in an ally's
        # hand, which is what the card says.
        holder = c.choose([me, *c.allies()],
                          f"{c.ref}: whose weapon to empower")
        if holder is None:
            return

        def spend(roll: Any) -> None:
            # **`attacker`, not `actor`, and the reservoir had never paid
            # out once.** `AttackRolled` names its subject `attacker` -- the
            # same trap `triggers.about_me` warns about from the other side
            # -- so `getattr(roll, "actor", None)` was `None` on every
            # event, never equalled the holder, and the charge was banked
            # and never spent. On *anybody*: this was not the ally bug, it
            # was underneath it, and it is why `f3046` could not have paid
            # out even with the holder fixed. #679.
            if getattr(roll, "attacker", None) != holder:
                return
            # The printed +2, plus whatever a feat has added to it -- `f2110`
            # doubles it and lays the difference on this key. Read here
            # rather than closed over, so the feat can arrive after the
            # charge is banked.
            extra = c.total(BANKED_CHARGE_KEY, holder, {"actor": holder})
            # **`ev=roll`, because this is a watcher and not a declared
            # trigger.** `c.boost_roll` read `c.trigger` only, which a
            # `c.watch` handler never has, so every call from here returned
            # False and the reservoir paid out nothing -- on the artificer
            # or on anybody. #679.
            c.boost_roll(BANKED_CHARGE + extra, ev=roll)

        from combat_engine.engine.events import AttackRolled

        # **Labelled**, so `c.lingers_label(BANKED_LABEL, on=who)` answers
        # "is this creature carrying a reservoir". Three feats ask it.
        c.watch(AttackRolled, spend, until=When.ENCOUNTER, on=holder,
                once=True, label=BANKED_LABEL)

    from combat_engine.engine.events import ShortRested

    c.watch(ShortRested, bank, until=When.ENCOUNTER, on=me)


@power(
    "cf:artificer-f0s1",
    level=0,
    cls="artificer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
)
def artificer_empower_recharge(c: Cast) -> None:
    """"You recharge the daily power of a magic item. An item can be
    recharged only once per day in this way."

    **Written.** Both halves of the old marker were answered elsewhere in
    the tree and the docstring had not caught up: `events.ShortRested` is
    the moment, and picking an item's daily out of the slots is
    `artificer_b._item_dailies`, which reads `Gear.worn` and `Magic.powers`
    and has worked since `Gear.worn` landed. `c.restore_use` takes the ref
    that function returns.

    The sibling of `cf:artificer-f0s0` and the second thing
    `cf:artificer-f0`'s allowance pays for, so it spends from the same pool
    and does nothing when the day is out.

    **"Only once per day in this way" is a second allowance, keyed on the
    item's own row** -- `c.spend_per_day(pick, 1)`, not on this feature,
    which the empowerment pool already limits. Two different sentences: the
    artificer gets N empowerments a day, and any one item takes only one
    recharge. Folding them would let a single item soak every empowerment
    once a milestone raised the pool.

    The item's own limit is asked **first**, because it is the cheaper
    refusal: asking the pool first would burn one of the day's allowance on
    an item that cannot take a second recharge.

    This recharges **this artificer's own** items. "You must spend a short
    rest with an item in order to empower it" names no other creature, and
    f3035 is the feat that extends it to an adjacent ally -- handing it out
    party-wide here would make that feat print nothing.
    """
    from combat_engine.content.feats.artificer_b import _item_dailies
    from combat_engine.engine.events import ShortRested

    me = c.me

    def recharge(ev: Any) -> None:
        if getattr(ev, "actor", None) != me:
            return
        rows = _item_dailies(c, me)
        if not rows:
            return
        pick = c.choose(rows, "item daily power to recharge")
        if pick is None:
            return
        if not c.spend_per_day(pick, 1):
            return
        if not c.spend_per_day(EMPOWERMENTS_REF, empowerments(c)):
            return
        c.restore_use(pick, on=me)

    c.watch(ShortRested, recharge, until=When.ENCOUNTER, on=me)


@power(
    "cf:artificer-f1",
    level=0,
    cls="artificer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE_HEAL,
)
def artificer_transfer(c: Cast) -> None:
    """`ItemPowerUsed` is what makes this writable, and it is new.

    `docs/blocked.json` records this feature as having no subject at all;
    the event exists now, `Cast.used` emits it beside every `PowerUsed` off
    a worn item, and "a magic item's **daily** power" is the declared row's
    own usage read back off the ref. Nothing in the tree fires it yet -- no
    chassis wears an item with a power -- but the hook is the printed one
    rather than an approximation of it.

    The artificer's own item powers are left out: the card says "one of the
    artificer's allies".
    """
    me = c.me
    amount = c.level // 2 + c.int_mod

    def used(ev: ItemPowerUsed) -> None:
        if ev.actor == me or team(c.world, ev.actor) is not team(c.world, me):
            return
        declared = get(ev.power)
        if declared is None or declared.usage is not DAILY:
            return
        c.temp_hp(amount, on=ev.actor)

    c.watch(ItemPowerUsed, used, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:artificer-f2",
    level=0,
    cls="artificer",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE_HEAL,
)
def artificer_infusions(c: Cast) -> None:
    """The budget the class's three infusion cards draw on, and the swap
    offered when the character is made.

    **The budget is written and has left this row**, which is why the
    marker is narrower than it was and why the body is still empty. It was
    `todo=("chargen.power_choice()",)` -- a symbol serving five different
    needs across ten claimants, `#1112` -- and neither half of what this
    row wants was among them.

    **The budget, in `powers/artificer/level_0.py`.** Two infusions crafted
    at an extended rest, three from 16th level, one expended per card used,
    one per round. `c.spend_per_day` keyed on **this row's ref** is what
    makes it one pool rather than three, and `c.latch` on one shared label
    is the single use per round: the three cards each asked their own
    `usage=ENCOUNTER` use before, which is three allowances where the page
    prints one, and `once_per_round` on each of them is per row, so three
    could be spent in a single round.

    It is keyed on the ref and not on the row, so it works while this row
    is refused -- `Powers.per_day` is a dict of strings. That counter is the
    printed clock because an extended rest clears it and nothing else does;
    `Powers.used` is cleared by **both** rests and `Powers.charges` does not
    outlive the board.

    `group=` is the header field this wanted and it still will not do:
    `dsl._group_spent` asks whether a sibling has been used *at all*, so a
    group is one use shared where the page gives two.

    **Missing: the replenishment** -- *"during a short rest, you or an ally
    can spend a healing surge to replenish one of the infusions expended"*.
    Both ends of that exist, `events.ShortRested` for the moment and
    `c.spend_surge` for the price, and nothing hands a spent
    `Powers.per_day` use back: `c.restore_charge` is the per-encounter
    store and `c.restore_use` is a row's own use, so neither is this
    counter. The day's two are therefore all an artificer gets, which is
    tighter than print rather than looser.

    **Missing: a build that can take the alternative.** *"You can choose to
    take `p10187` in place of `p7635` ... if you choose it you cannot create
    `p7635` at all"* is a pick from a named pair made when the character is
    built, which is exactly what `chargen.BUILD_OPTIONS` holds, and
    `_build_options` reads the hand as well as the feats now so a `cf:` row
    reaches it. Both of those were driven and both work: with
    `("p7635", "p10187")` in the table a dealt artificer carries
    `option:cf:artificer-f2:p7635` and `c.chosen_option` reads it back, and
    a build forced to the other value reads that back instead.

    **What does not work is anything acting on it, and the measurement is
    the reason this row is not written.** `_build_options` records the
    **first** option unconditionally and by design, so an exclusion written
    in either direction fires for *every* dealt artificer and the other card
    of the pair becomes unreachable by anybody: `audit.py` moves `p10187`
    **and** `f3023` -- the feat whose whole subject is that card -- from
    "fires and does something" to UNUSED, and neither is in
    `audited.json`'s `never_refs`. Suppressing the one line puts both back.
    The verb is not the cause either: dealing one card of the pair instead
    of forbidding the other reads the same, because the deadness comes from
    the dealer being deterministic and not from how the row says it.

    Written the other way round -- only the direction the card prints, so
    nothing is forbidden until a build takes the alternative -- the row
    plays and does **nothing** on any board, and `audit.py` reports it
    newly silent. Both readings were driven; `chargen.deal_build_option()`
    is what either of them needs first, and `#314` is where choosing well
    lives.

    **Written now, because `chargen.deal_build_option` landed.** The
    paragraph above says what it was waiting for in as many words --
    *"`chargen.deal_build_option()` is what either of them needs first"* --
    and the sentence after it, pointing at `#314` for *choosing well*, was
    one issue too far: choosing well is not needed here, choosing at all
    is. `BUILD_OPTIONS["cf:artificer-f2"]` is `("p7635", "p10187")` and
    the draw answers both over seeds, so neither card is dead.

    The exclusion is **mutual**, which is the card read whole: *"you can
    choose to take `p10187` **in place of** `p7635`"* makes `p7635` the one
    a character has unless it swaps, and *"if you choose the [other] you
    cannot create [`p7635`] at all"* takes the first away when it does. So
    each build forbids the card it did not take, and a character holds one
    of the pair rather than both -- which is the "one card more than print"
    the old note recorded as inherited.

    `until=ENCOUNTER` because a build-time choice is not a condition that
    wears off; `forbid`'s own default is `SAVE_ENDS`, which is right for
    *"loses the ability to use"* and wrong for this.
    """
    chosen = c.chosen_option("cf:artificer-f2")
    # No answer means no build recorded one -- a pinned character or a
    # board that spawned without `_build_options` -- and the printed
    # default is the first of the pair, so nothing is forbidden rather
    # than guessing that the swap was taken.
    if chosen == "p10187":
        c.forbid("p7635", on=c.me, until=When.ENCOUNTER)
    elif chosen == "p7635":
        c.forbid("p10187", on=c.me, until=When.ENCOUNTER)


# -- bard -------------------------------------------------------------------


def _enemy_hits_nearby_ally(world: World, me: int, ev: Any) -> bool:
    """"An enemy hits one ally within 5 squares of you" -- and not you."""
    victim, attacker = ev.target, ev.attacker
    if victim == me or attacker == me:
        return False
    if team(world, victim) is not team(world, me):
        return False
    if team(world, attacker) is team(world, me):
        return False
    return distance_between(world, me, victim) <= 5


@power(
    "cf:bard-f1s1",
    requires=on_leg("f1s1"),
    level=0,
    cls="bard",
    usage=ENCOUNTER,
    action=ActionType.IMMEDIATE_REACTION,
    reach=CloseBurst(5),
    target=ONE_ALLY,
    keywords=ARCANE,
    trigger="an enemy hits one ally within 5 squares of you",
    on=Trigger(Hit, _enemy_hits_nearby_ally, "an enemy hits a nearby ally"),
)
def bard_virtue_valour(c: Cast) -> None:
    """The third of the three printed virtues, and the only one `cf:bard-f1`
    does not already write -- that row takes the other two.

    It is also the only one of the three that is a card rather than a
    standing trait: an immediate action with a printed once-per-encounter
    limit, which is what `usage=ENCOUNTER` says here honestly rather than
    by the accident issue #210 is about.

    **A reaction, not an interrupt.** The bonus runs to the end of the
    triggering enemy's turn, so it is for that creature's *remaining*
    attacks; cancelling the blow that caused it is not what the card says.

    "The defence targeted by the triggering enemy" is read off the declared
    row -- `Hit` carries `power` but no `vs`, while the header does. The
    triggering ally is read off the event rather than chosen, because the
    card names it; `c.target` is the fallback when there is no trigger.

    `chargen.BUILDS["bard"]` carries a leg per virtue now, named for the
    option's own ref, so the choose-one is enforced: a bard on either of
    the other two legs never holds this card. It is asked in the body
    rather than as `requires=`, because a trigger's predicate runs before
    `requires` is consulted and a row that can never fire should say so in
    the one place the audit reads.
    """
    if not c.build("f1s1"):
        return
    ev = c.trigger
    who = getattr(ev, "target", None) or c.target
    if who is None:
        return
    declared = get(getattr(ev, "power", "") or "")
    defence = declared.attack.vs if declared is not None and declared.attack else AC
    c.bonus(defence, max(c.wis_mod, 1), kind="power", until=When.EOT, on=who)


#: The bard's class heal, already a level 0 bard row of its own.
_BARD_HEAL = "p2339"

#: The bard's class-feature minor action, already a level 0 bard row.
_BARD_WORD = "p2887"


@power(
    "cf:bard-f2",
    level=0,
    cls="bard",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE_HEAL,
)
def bard_heal_feature(c: Cast) -> None:
    """Whose entire printed benefit is the row it names.

    `chargen.loadout` deals a class every level 0 row it has, so the grant
    is already true and this re-states it rather than inventing anything --
    the same shape, and the same reasoning, as `cf:warlord-marshal-f1`.
    """
    c.grant_row(_BARD_HEAL)


@power(
    "cf:bard-f5",
    level=0,
    cls="bard",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE_HEAL,
)
def bard_rest_surges(c: Cast) -> None:
    """The bard's song, and every word of it is about a short rest.

    *"When you play an instrument or sing during a short rest, you and
    each ally who can hear you are affected... when an affected
    character spends healing surges at the end of the rest, that
    character regains additional hit points equal to your Charisma
    modifier with each healing surge. A character can be affected by
    only one at a time."*

    **Both halves of the hold have landed.** `events.ShortRested`
    announces the rest and `turns._rest_window` arms a trait so this
    body runs at one, which is why the watch below can exist at all.
    And `turns.short_rest` spends surges now -- through
    `resolve.spend_surge`, the only thing that announces one -- where it
    used to restore powers and say *"that is `Cast.surge`, not this"*.
    So there is spending to add to.

    **A watch on `SurgeSpent` and not a sum at the end**, because the
    card pays *with each healing surge*: a character that spends three
    gets the modifier three times, and a total worked out afterwards
    would pay it once.

    **The one-at-a-time rule is a latch on the TARGET**, which is what
    "a character can be affected by only one" means -- two bards in a
    party do not stack, and the first song to reach a character is the
    one it is under. `c.once_per_board` keys on the row's own ref, so it
    could not tell one bard's song from another's.
    """
    mine = [c.me, *c.allies()]

    def extra(ev: SurgeSpent) -> None:
        if ev.actor not in mine or c.cha_mod <= 0:
            return
        # **One payment per SURGE, latched on the target and keyed on
        # the event.** That is what *"a character can be affected by
        # only one at a time"* comes to: the character is paid once for
        # each surge it spends, however many songs are running. Two
        # measurements made the shape:
        #
        # * claiming the character for the whole rest pays once and the
        #   card pays *with each healing surge*, so a character spending
        #   three would be short twice over;
        # * not claiming at all double-pays -- the board's bard holds
        #   three song rows between `cf:bard-f5` and its skald twin, and
        #   one surge paid the modifier twice.
        #
        # `c.latch(on=)` stores on the **target**, keyed by the label
        # alone, so a second song reads the first one's claim. `ev.seq`
        # is what makes it per surge rather than per rest.
        tag = f"song-of-rest:{ev.seq}"
        if c.latched(tag, on=ev.actor):
            return
        c.latch(tag, on=ev.actor)
        c.heal(c.cha_mod, on=ev.actor)

    c.watch(SurgeSpent, extra, until=When.ENCOUNTER, on=c.me, label=c.ref)


@power(
    "cf:bard-f6",
    level=0,
    cls="bard",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
)
def bard_word_feature(c: Cast) -> None:
    """A grant and nothing else, like `cf:bard-f2`. The row it hands over is
    itself deliberately inert -- its whole Effect is a social check -- but
    that is that row's call to have made, not this one's."""
    c.grant_row(_BARD_WORD)


# -- swordmage --------------------------------------------------------------


@power(
    "cf:swordmage-f0",
    level=0,
    cls="swordmage",
    usage=AT_WILL,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
    keywords=ARCANE,
)
def swordmage_bond(c: Cast) -> None:
    """Calling the bonded blade back to hand, which is the card's one
    clause with a reading inside a fight.

    > *"As a standard action, you can call your bonded weapon to your hand
    > from up to 10 squares away."*

    **Written, and both symbols it waited on had been answered
    elsewhere.** The old note said *"there is no `Cast` verb, so a body
    cannot reach that path at all ... the retrieval wants the same three
    lines without the adjacency test, which is an engine door and not a
    row"*. That door was built: `c.recall_weapon(within=)` is exactly it,
    `Item.was` is the record of whose the weapon was, and `#736` is where
    both landed. The marker outlived its own gap.

    The second want, `Gear.owned`, is answered by the sibling rather than
    built. `f612` prints the same sentence at twenty squares and its note
    settles it: *"No second record is needed either way: the only weapon
    on the floor that `was` this creature's is the one it lost, and a
    swordmage with two on the ground gets the nearer."*

    **Declared as the standard action the card prints**, not as a trait --
    `f612`'s reasoning, for the same reason: this is a thing the swordmage
    *does*, so it belongs on the action menu rather than being laid at the
    top of the fight. `AT_WILL` because the card prints no limit on calling
    the blade back.

    The rest of the card is an hour of meditation between fights -- forging
    the bond, moving it to another blade, remaking a broken one from a
    fragment. None of that has a combat reading, and none of it is a
    symbol anybody could land.
    """
    c.recall_weapon(within=10)


#: The three aegis rows, by the leg that takes each.
_AEGIS_ASSAULT = "p3322"
_AEGIS_ENSNARE = "p5736"
_AEGIS_SHIELD = "p3323"
_AEGIS_BY_LEG = {
    "assault": _AEGIS_ASSAULT,
    "ensnarement": _AEGIS_ENSNARE,
    "shielding": _AEGIS_SHIELD,
}


@power(
    "cf:swordmage-f1",
    level=0,
    cls="swordmage",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
)
def swordmage_aegis(c: Cast) -> None:
    """The parent of the fork, and what it carries is the half that is true
    whichever branch was taken: **choose one**.

    The grant is the children's -- `cf:swordmage-f1s0` and its two siblings
    each hand over the row their own leg names -- so this does the other
    side of the exclusivity and takes away the two that were not chosen.
    `chargen.loadout` deals a swordmage all three, and `requires=` on each
    only refuses the *use*; `c.forbid` is the removal, and it is what the
    printed "choose one" actually says. Splitting it this way is why parent
    and children do not restate each other.

    `c.forbid` follows `c.target` and a trait has none, so `on=c.me` is not
    optional here -- without it this takes the rows away from nobody, which
    is the bug `cf:warlord-marshal-f1` was fixed for.
    """
    taken = next((leg for leg in _AEGIS_BY_LEG if c.build(leg)), "")
    mine = _AEGIS_BY_LEG.get(taken, "")
    for ref in _AEGIS_BY_LEG.values():
        if ref != mine:
            c.forbid(ref, until=When.ENCOUNTER, on=c.me)


@power(
    "cf:swordmage-f1s0",
    level=0,
    cls="swordmage",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
    requires=on_leg("assault"),
    requires_text="needs the aegis that answers with an attack",
)
def swordmage_aegis_assault_choice(c: Cast) -> None:
    """One of the three build choices under `cf:swordmage-f1`. What the
    choice adds is the row; the exclusivity is the parent's."""
    c.grant_row(_AEGIS_ASSAULT)


@power(
    "cf:swordmage-f1s1",
    level=0,
    cls="swordmage",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
    requires=on_leg("ensnarement"),
    requires_text="needs the aegis that hauls the foe back",
)
def swordmage_aegis_ensnare_choice(c: Cast) -> None:
    """The second of the three; see `cf:swordmage-f1s0`."""
    c.grant_row(_AEGIS_ENSNARE)


@power(
    "cf:swordmage-f1s2",
    level=0,
    cls="swordmage",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=ARCANE,
    requires=on_leg("shielding"),
    requires_text="needs the aegis that blunts the blow",
)
def swordmage_aegis_shield_choice(c: Cast) -> None:
    """The third of the three; see `cf:swordmage-f1s0`."""
    c.grant_row(_AEGIS_SHIELD)


# -- warlord ----------------------------------------------------------------


@power(
    "cf:warlord-marshal-f0",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=MARTIAL,
)
def warlord_archer(c: Cast) -> None:
    """The bow swap and the proficiency loss both land.

    **"You lose proficiency with chainmail and light shields" is a
    narrowing of the CLASS GRANT, not a subtraction from the total**, and
    that distinction is Camille's. Asked directly, 2026-11-15:

        "warlord armor proficiency is maybe the wrong approach. For
        example, if you take this optionn, then later take a feat to gain
        that armor proficiency, the option doesn't *remove* it again. It
        just modifies the armor proficiency granted by the class."

    So `chargen.NARROWS_LINE` rewrites the warlord's own `ClassLine` for a
    character that drew this option -- `armour="chain"` becomes `"hide"`
    and `shield=1` becomes `0` -- and `spawn` applies it **before**
    `armour_opened` widens from feats. Both widenings are monotonic
    (`_heaviest`, `max`), so a feat taken later simply wins and nothing has
    to special-case the re-acquisition. Measured:

        archer, no feat    hide, shield 0
        archer + f162      hide, shield 1     the light-shield feat wins
        archer + f3601     hide, shield 2     the heavy-shield feat wins
        plain  + f162      chain, shield 1

    The subtraction this replaced would have left all three archer rows at
    `shield 0`, which no printed line says. The marker named that
    subtraction, which is why it is gone rather than re-aimed. `#1310`.

    **`armour="hide"` and not a list, because `ClassLine.armour` is the
    HEAVIEST word rather than a set.** `trains_in` then answers yes to
    cloth, leather and hide and no to chain, which is the printed sentence
    -- so taking chainmail off a warlord is spelled as the next word down.

    **One thing this does NOT reach, and it is ordering rather than
    plumbing.** `meets`'s `armour_prof` atom still reads the unnarrowed
    line, so an archer marshal can satisfy a feat prerequisite reading
    *"proficient with chainmail"*. `spawn` chooses feats forty lines
    **before** it draws build options, so when that atom runs the option
    does not exist yet, and `Character` carries no options field. Fixing it
    means drawing options before feats, which moves the draw for every
    character in the game. Filed rather than smuggled in.


    **The gate was the hold and Camille settled it.** `#1296` asked whether
    the marshal's four leader-ish features are one choice of four or two
    independent ones, and the answer was:

        Camille, #1296: "Do A."

    -- two separate choices: one leader feature, plus archer yes or no. So
    `chargen.BUILD_OPTIONS` carries `("plain", "archer")` under this row's
    own ref, independent of the three-way leader fork under
    `cf:warlord-marshal-f3`. `"plain"` leads, so the fixed answer leaves a
    marshal exactly as it was and only a drawn character becomes an archer.

    **`chosen_options`, plural, and that is not interchangeable with the
    singular here.** `audit.board` records *both* options for the row it is
    testing -- fielding whatever lets the row be used is its job -- and
    `chosen_option` answers the first of the recorded set, so this clause
    was silent on the one board that audits it. Asking whether `"archer"`
    is **among** them is exact on a real character, which records exactly
    one.

    That is what the old `chargen.second_fork()` symbol named, and the row's
    own note had already worked out where it would live: *"`BUILD_OPTIONS`
    **is** a second fork per class and needs only a parent ref"*. The parent
    ref is this row.

    **The ability swap**, now that it has a subject:
    `c.rolls_with("rba", Ability.STR, when=...)` is the printed sentence --
    `Attack.ability_for` reads the swap *before* the header, so the attack
    roll and the damage roll both move -- and the gate is
    `query.holding(world, eid, "bow")`, a printed weapon group. The card
    says *"with a bow"* and names no crossbow, so a crossbow is excluded;
    the Requirement of the class's own ranged rows is the wider *"bow or
    crossbow"* and this is not that sentence.

    **Military ranged weapons** are granted through `proficiency=`, which
    `chargen.proficiency` already reads for weapons -- the half of the
    armour pair that does work today.

    **Still dropped: the loss.** *"You lose proficiency with chainmail and
    light shields."* `chargen.armour_opened` reads a row's `proficiency=`
    as a set of **gains** and there is no opposite: a `forgoes=` header and
    a subtraction at the three sites that derive armour. Writing the loss
    as a negative gain is not available -- `armour_opened` returns a set of
    category words and a shield ceiling, and both are maxima. `#1296`,
    `#1287`.

    `dropped=` and not `todo=`, which is the change the ruling bought: the
    row **plays** now -- an archer marshal rolls Strength with its bow --
    and one clause of it is missing, where before the whole row was refused
    for want of a subject.
    """
    if "archer" not in c.chosen_options("cf:warlord-marshal-f0"):
        return
    # **`on=c.me`, and this is the third verb in a day to need it.**
    # `c.rolls_with` follows `c.target` through `Cast._who`, and a trait
    # declares `target=NO_TARGET` -- so the bare call returned None before
    # laying anything and the clause was silent while the row fired.
    # `c.regain_surge` and `c.grant_action` both did the same thing, for
    # the same documented reason: the printed lines of those shapes are
    # about somebody else, and a trait is about its holder.
    c.rolls_with(
        "rba", Ability.STR, on=c.me,
        when=lambda world, eid: holding(world, eid, "bow"),
    )

def _paying_ally(c: Cast, ev: ActionPointSpent) -> int | None:
    """The ally this feature answers for, or None.

    All six printed options share a first half -- "an ally who can see you
    spends an action point" -- so it is asked once. The warlord is never
    the ally; every one of the six says so.
    """
    who = ev.actor
    if who == c.me or who not in c.allies() or not c.can_see(who):
        return None
    return who


def _picked_presence(c: Cast, ev: ActionPointSpent) -> int | None:
    """The ally this answers for, when two warlords have this very presence.

    "From only one of them (the ally's choice)" is on two of the six cards and
    speaks of the one presence, so a warlord with another still pays. #2450.
    """
    ally = _paying_ally(c, ev)
    if ally is None:
        return None
    if c.ref not in ev.answered_by:
        others = [
            one for one in sorted(c.allies())
            if one not in (c.me, ally)
            and (known := c.world.get(one, Powers)) is not None
            and c.ref in known.all
            and Cast(world=c.world, me=one, ref=c.ref).can_see(ally)
        ]
        ev.answered_by[c.ref] = c.me if not others else c.choose(
            [c.me, *others], "whose presence helps you", who=ally)
    return ally if ev.answered_by[c.ref] == c.me else None


def _bought_with_a_point(ev: Any) -> bool:
    """"Uses the action to make an attack", read off the attack itself.

    `resolve.attack` rides this flag on all four attack events and puts it
    in the attack context, the way it does `charge`, so the narrower half
    of the printed trigger is answerable -- `ActionPointSpent` alone cannot
    say what the extra action was spent on.
    """
    return bool(getattr(ev, "action_point", False))


def _gamble_sharpened(c: Cast, ally: int) -> None:
    """The two feats that ride on the gamble being taken up. #550.

    Both print the same sentence with a different number: the ally gains
    either a bonus to the attack roll or a bonus to speed for the move
    action, the ally's choice. **The moment they name is the opt-in, not
    the point spend** -- which is why they were blocked: watching
    `ActionPointSpent` on its own would pay out for every ally who
    declined the gamble, and the line above is where one is accepted.

    "The attack roll" is the one the presence's own trigger is about --
    the swing bought with the point -- so the bonus is gated on the same
    `action_point` flag `_bought_with_a_point` reads off the event, and
    `once=True` spends it on that swing rather than on the ally's whole
    turn. "The move action" is the one the presence hands out below.

    Neither card prints a bracketed category, so these are plain `if`s
    and both can apply to one use; untyped bonuses add, which is what
    `kind` defaults to. Each asks its own choice, because each card gives
    the ally one.

    The choice is offered attack-first: an engine with nobody playing
    takes the first option, so that is the answer in every headless
    fight, and it is the half with a narrowing to get wrong.
    """
    def pick(ref: str, amount: int) -> None:
        with c.credit(ref):
            if c.choose(["the attack roll", "the move action"],
                        f"{ref}: what {ally} takes", who=ally) \
                    == "the move action":
                c.bonus("speed", amount, on=ally, until=When.EOT)
                return
            c.bonus("attack", amount, on=ally, until=When.EOT, once=True,
                    when=lambda ctx: bool(ctx.get("action_point")))

    if c.feat("f788"):
        pick("f788", 1)
    # "When a **bloodied** ally uses your presence", asked of the ally and
    # asked here, where the opt-in is taken -- the gate is about the ally's
    # state at that moment. `on=` because a trait has no target and the bare
    # call would ask about nobody.
    if c.feat("f759") and c.bloodied(on=ally):
        pick("f759", 2)


@power(
    "cf:warlord-marshal-f4s0",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=MARTIAL,
    requires=on_leg("bravura"),
    requires_text="needs the leg whose presence is a gamble",
)
def warlord_presence_gamble(c: Cast) -> None:
    """The one option of the six that can go wrong, so the opt-in is real
    and is asked of the **ally**, before the roll -- "the ally can choose to
    take advantage of this feature before the attack roll".

    The latch is per action point rather than per round: a second point in
    the same turn is a second offer, which is what the card says.

    "Grants combat advantage to all enemies" is one relation per enemy --
    `c.grants_advantage(to=)` names a single beneficiary, and `"team"`
    would be the warlord's own side, which is the wrong one.

    With nobody in reach to attack, or that turned down, the move action is what
    is left.

    `f788` and `f759` are written into this body under #550's convention --
    `_gamble_sharpened` below the opt-in -- because the moment they print is
    the ally accepting the gamble and nothing else announces it.
    """
    me = c.me

    def spent(ev: ActionPointSpent) -> None:
        ally = _paying_ally(c, ev)
        if ally is None or not c.may("gamble on the presence", who=ally):
            return
        # Taken up, which is the moment two feats print. See the helper.
        _gamble_sharpened(c, ally)
        done = {"yet": False}

        def landed(hit: Hit) -> None:
            if done["yet"] or hit.attacker != ally or not _bought_with_a_point(hit):
                return
            done["yet"] = True
            if c.grant_basic(ally) is None:
                c.extra_action(ActionType.MOVE, on=ally)

        def whiffed(miss: Miss) -> None:
            if done["yet"] or miss.attacker != ally or not _bought_with_a_point(miss):
                return
            done["yet"] = True
            for foe in c.enemies():
                c.grants_advantage(on=ally, to=foe, until=When.EOTNT)

        c.watch(Hit, landed, until=When.EOT, on=me, label=c.ref, waits=True)
        c.watch(Miss, whiffed, until=When.EOT, on=me, label=c.ref)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:warlord-marshal-f4s1",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=MARTIAL,
    requires=on_leg("shielding"),
    requires_text="needs the leg whose presence is a guard",
)
def warlord_presence_guard(c: Cast) -> None:
    """The only one of the six that does not care what the extra action is
    spent on -- "spends an action point to take an extra action" and
    nothing further -- so the bare `ActionPointSpent` is the whole trigger.

    "Half your Wisdom modifier **or** half your Charisma modifier" is a
    choice between two numbers, and the better of the two is what anybody
    would take. Untyped: the card prints no word before "bonus".
    """
    me = c.me
    amount = max(c.wis_mod, c.cha_mod) // 2

    def spent(ev: ActionPointSpent) -> None:
        ally = _paying_ally(c, ev)
        if ally is None or amount <= 0:
            return
        def all_defences() -> None:
            for defence in _DEFENCES:
                c.bonus(defence, amount, until=When.SOTNT, on=ally)

        # "That ally can forgo the normal bonus to all defences to instead
        # gain a bonus to a single defence" -- the ally's choice and not the
        # marshal's. Read at the clause because this fires inside a watcher
        # on `ActionPointSpent`, which no menu entry reached.
        c.instead_of_now("all_defences", all_defences, on=ally)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:warlord-marshal-f4s3",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=MARTIAL,
    requires=on_leg("resourceful"),
    requires_text="needs the leg whose presence pays either way",
)
def warlord_presence_resource(c: Cast) -> None:
    """Two payouts, and the second is the interesting one: "if the attack
    hits no target".

    `PowerResolved` is what can answer that and `Hit`/`Miss` cannot -- a
    burst that missed two and hit one is three events, and only the
    finished use knows the whole set. `rolls` is every `AttackResult` it
    produced, so "hit nothing" is no roll that landed; a use that rolled
    nothing at all is not an attack and is skipped.

    The damage bonus is laid for the turn with `once=True` rather than
    gated on the attack: the damage context carries `charge` and
    `opportunity` and **no** `action_point`, so a gate there would read a
    key it does not have, which is silently false.
    """
    me = c.me
    hurt = c.level // 2 + c.int_mod + c.amount_for(PRESENCE_HURT_RAISE, 0)
    cushion = c.level // 2 + c.cha_mod + c.amount_for(PRESENCE_CUSHION_RAISE, 0)

    def spent(ev: ActionPointSpent) -> None:
        ally = _paying_ally(c, ev)
        if ally is None:
            return
        c.bonus("damage", hurt, until=When.EOT, on=ally, once=True)
        done = {"yet": False}

        def finished(resolved: PowerResolved) -> None:
            if done["yet"] or resolved.actor != ally or not resolved.rolls:
                return
            done["yet"] = True
            if not any(getattr(roll, "hit", False) for roll in resolved.rolls):
                c.temp_hp(cushion, on=ally)

        c.watch(PowerResolved, finished, until=When.EOT, on=me, label=c.ref)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:warlord-marshal-f4s4",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=MARTIAL,
    requires=on_leg("insightful"),
    requires_text="needs the leg whose presence buys a step",
)
def warlord_presence_step(c: Cast) -> None:
    """"A free action to shift, before or after the attack" is a line in the
    action menu rather than a movement this row performs, which is what
    `c.grant_action("shift", ...)` is for -- and `shift` is one of the
    three words it actually reads rather than silently carries.

    "Your Intelligence **or** Wisdom modifier" is a choice, so the larger.
    Held to the end of the turn the point was spent on, which is the window
    "before or after the attack" lives in.
    """
    me = c.me
    squares = max(c.int_mod, c.wis_mod)

    def spent(ev: ActionPointSpent) -> None:
        ally = _paying_ally(c, ev)
        if ally is None or squares <= 0:
            return
        c.grant_action(
            "shift", ActionType.FREE, squares_=squares, on=ally, until=When.EOT
        )

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


#: **What a feat adds to a presence's payout**, read with `c.amount_for`
#: and written with `c.change_amount`. Reserved keys rather than the
#: presences' own refs, because `amount_for` is *largest wins* and these
#: hold the **raise** and not the total: the feat prints "an additional 2"
#: and cannot compute the printed amount, which is `level // 2 + cha_mod`
#: and differs per character.
#:
#: Largest-wins on a raise is indistinguishable from additive while one
#: feat raises each -- and one does. Two would be a real question and the
#: cards do not pose it.
PRESENCE_HEAL_RAISE = "presence:heal-raise"
PRESENCE_AIM_RAISE = "presence:aim-raise"
#: The resourceful presence pays two numbers and `f790` adds 2 to **both**,
#: so two keys rather than one: a single key would make a feat that raised
#: only one of them unwritable, and the cards here raise both together only
#: by coincidence of this one feat.
PRESENCE_HURT_RAISE = "presence:hurt-raise"
PRESENCE_CUSHION_RAISE = "presence:cushion-raise"


@power(
    "cf:warlord-marshal-f4s2",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=MARTIAL,
    requires=on_leg("inspiring"),
    requires_text="needs the leg whose presence heals the ally who spent",
)
def warlord_presence_heal(c: Cast) -> None:
    """The fifth of the six presences, and it was undeclared while two
    feats waited on it.

    **`f789` raises what this restores, and its marker blamed the wrong
    layer** -- `spec.feature_ref()`, as though the ref were unresolved. The
    ref resolved all along and `game.db` carried this text; the row simply
    was not written. Checked by reading the card rather than the note.

    The leg is `inspiring` by the ability the card names: the six presences
    map one-to-one onto the six legs, four were already claimed, and of the
    two left this one pays off **Charisma** where `f4s5` pays off
    Intelligence -- which is exactly how `inspiring` and `tactical` divide
    in `chargen.BUILDS`.

    `c.heal` and not `c.temp_hp`: the card says "regains hit points", and
    the sibling two rows up uses temporary ones for a different clause, so
    the two are deliberately distinguishable.

    "From only one of them" is `_picked_presence`: the ally says which.
    """
    me = c.me
    amount = c.level // 2 + c.cha_mod + c.amount_for(PRESENCE_HEAL_RAISE, 0)

    def spent(ev: ActionPointSpent) -> None:
        ally = _picked_presence(c, ev)
        if ally is None or amount <= 0:
            return
        c.heal(amount, on=ally)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


@power(
    "cf:warlord-marshal-f4s5",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=CloseBurst(10),
    target=NO_TARGET,
    keywords=MARTIAL,
    requires=on_leg("tactical"),
    requires_text="needs the leg whose presence sharpens the first swing",
)
def warlord_presence_aim(c: Cast) -> None:
    """The sixth presence, and `f791`'s dependency -- undeclared for the
    same reason `f4s2` was.

    **"The first attack roll of that attack" is `once=True`**, which is the
    same argument the `resourceful` presence above uses for its damage
    bonus: the modifier is laid for the turn and spends itself on the first
    roll that reads it. Gating on the action point instead would read a key
    the attack context does not carry, which is silently false and this
    component's named failure mode.

    "The ally **spends an action point to make an attack**" is narrower
    than the other five, which say "to take an extra action" -- but the
    narrowing is unobservable at the moment the point is spent, because
    what the extra action will be used for is not yet decided.
    `_bought_with_a_point` reads it off the attack itself, which is the
    only place it is knowable; here the bonus simply waits, and an ally who
    spends a point on something else never rolls an attack for it to apply
    to. Same answer, reached by not guessing.

    `tactical` by the ability: half an **Intelligence** modifier, where
    `f4s2` pays off Charisma.
    """
    me = c.me
    sharper = c.int_mod // 2 + c.amount_for(PRESENCE_AIM_RAISE, 0)

    def spent(ev: ActionPointSpent) -> None:
        ally = _picked_presence(c, ev)
        if ally is None or sharper <= 0:
            return
        c.bonus("attack", sharper, until=When.EOT, on=ally, once=True)

    c.watch(ActionPointSpent, spent, until=When.ENCOUNTER, on=me, label=c.ref)


#: The warlord's class heal, already a row of its own in `features/leaders.py`.
_WARLORD_WORD = "p1590"


@power(
    "cf:warlord-marshal-f5",
    level=0,
    cls="warlord",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.MARTIAL, Keyword.HEALING],
)
def warlord_word_feature(c: Cast) -> None:
    """A grant and nothing else, like `cf:warlord-marshal-f1`'s first half:
    `loadout` has already dealt the row, and this says so rather than
    inventing a second effect for it."""
    c.grant_row(_WARLORD_WORD)
