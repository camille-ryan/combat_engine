"""Druid feats, the second batch.

`druid.py` holds the first six and this one runs on the same rail:
`in_beast_form` is imported from `content/powers/druid/forms.py` rather
than re-derived, because that is the version the form itself uses.

Two shapes recur. The first is a standing modifier gated on the shape,
asked per roll -- a druid changes shape mid-fight, so arming the gate
once would freeze it. The second is a rider on one of the three beast
form at-wills, `p5036`, `p5037` and `p5038`, each of which is a ref.

Those three want care about *when*. `Hit` is announced from inside
`c.strike`, so a row answering it resolves before the rider the power
itself applies -- before the slow, before the slide. Two rows here
therefore answer the hit by arming a one-shot watch on what the body
goes on to emit, which is the only order in which "instead of slowing"
and "after you slide it" mean what they print.

The gaps are mostly the printed second sentence of a skill feat: an
escape attempt, a bull rush, crawling, low-light vision and reach are
each one method the tree does not have, and the skill bonus beside them
is a build-time number.

`usage=AT_WILL` throughout. Nothing here prints a once-per-encounter
limit, and `triggers._answers` asks `usable` every time it offers a row,
so `ENCOUNTER` would turn "whenever you hit with p5036" into "once a
fight" -- which is what these rows did before they were driven by hand.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.feats.general_l import _borrowed
from combat_engine.content.powers.druid.forms import in_beast_form
from combat_engine.engine import (
    AT_WILL,
    PERSONAL,
    SELF,
    ActionType,
    Cast,
    Condition,
    Escaped,
    Hit,
    Keyword,
    SecondWind,
    TotalDefence,
    Trigger,
    When,
    about_me,
    power,
)
from combat_engine.engine.events import (
    AttackRolled,
    ConditionApplied,
    DamageApplied,
    Moved,
    PowerUsed,
    RoundStart,
    Summoned,
)
from combat_engine.engine.query import allies, team
from combat_engine.engine.triggers import both, by_charge, by_me, by_melee, targets_me


def _hit_with(ref: str):  # noqa: ANN202
    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.attacker == me and ev.power == ref

    return when


def _again_this_round(c: Cast) -> bool:
    """Has this row already answered something this round?

    `once_per_round=` is read by the action menu and not by the trigger
    dispatcher, so a printed "once per round" on a reaction is counted
    here. `dsl.use` stamps a `PowerUsed` above the body, so this firing
    is already in the log and a second one means there was an earlier.
    """
    seen = 0
    for ev in reversed(c.world.bus.log):
        if isinstance(ev, RoundStart):
            break
        if isinstance(ev, PowerUsed) and ev.actor == c.me and ev.power == c.ref:
            seen += 1
    return seen > 1


# -- standing modifiers, gated on the shape ---------------------------------


@power("f1829", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1829(c: Cast) -> None:
    """The same printed sentence as f555 on a different prerequisite,
    and written the same way now that the damage context carries
    `advantage`."""
    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            in_beast_form(c.world, me) and ctx.get("advantage", False)
        ),
    )


@power("f1852", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1852(c: Cast) -> None:
    """The speed half is a real modifier, not decoration: `query.speed`
    is handed `{"charge": True}` by the three places that measure a
    charge's run and nothing else, which is exactly this gate."""
    me = c.me

    def charging(ctx: dict[str, Any]) -> bool:
        return in_beast_form(c.world, me) and bool(ctx.get("charge", False))

    c.bonus("speed", 2, on=me, until=When.ENCOUNTER, when=charging)
    c.bonus("damage", 1, on=me, until=When.ENCOUNTER, when=charging)


@power("f1883", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1883(c: Cast) -> None:
    """The attack context carries `opportunity`, so the gate is per
    attack; adjacency is asked there too, because both the druid and the
    ally move. The set of allies is fixed when the trait is armed, which
    is what every standing aura in the tree does."""
    me = c.me

    def opportune(ctx: dict[str, Any]) -> bool:
        return in_beast_form(c.world, me) and bool(ctx.get("opportunity", False))

    c.bonus("attack", 2, on=me, until=When.ENCOUNTER, kind="feat", when=opportune)
    for friend in [a for a in allies(c.world, me) if a != me]:
        c.bonus(
            "attack", 2, on=friend, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx, f=friend: opportune(ctx) and c.adjacent_to(me, f),
        )


@power("f2207", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2207(c: Cast) -> None:
    """Both gates are about the caster rather than the roll, so neither
    reads the context -- which is what lets the damage half work at all,
    the damage context being the thin one. No type word is printed."""
    me = c.me

    def hurt_and_shaped(ctx: dict[str, Any]) -> bool:
        return in_beast_form(c.world, me) and c.bloodied(on=me)

    c.bonus("attack", 1, on=me, until=When.ENCOUNTER, when=hurt_and_shaped)
    c.bonus("damage", 1, on=me, until=When.ENCOUNTER, when=hurt_and_shaped)


@power("f2278", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2278(c: Cast) -> None:
    """**The run half is written and the old note was stale.** There is a
    run action: `actions._movement` builds one at speed + 2 and
    `actions.perform` walks it as `kind="run"`. The lever is the `"run"`
    modifier key, which that menu reads before working out how far -- the
    ranger's stance and two item blocks already lengthen a run through it.

    So the two halves are two keys. A charge is measured through `"speed"`
    with `charge` in the context; a run is measured through `"run"`, which
    is the +2 the action adds, so +4 there is the same total as +4 on a
    speed the run then adds 2 to."""
    me = c.me

    def shifted(ctx: dict[str, Any]) -> bool:
        return in_beast_form(c.world, me) and c.bloodied(on=me)

    c.bonus(
        "speed", 4, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: shifted(ctx) and bool(ctx.get("charge", False)),
    )
    c.bonus("run", 4, on=me, until=When.ENCOUNTER, kind="feat", when=shifted)


# -- riders on the beast form at-wills --------------------------------------


@power("f2184", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with p5037",
       on=Trigger(Hit, _hit_with("p5037"), "you hit with that power"))
def f2184(c: Cast) -> None:
    """`p5037` already grants combat advantage to the druid's side, but
    only to the next attacker; this widens it to every attack for the
    duration, which is the same `to="team"` without `once`."""
    c.grants_advantage(on=c.trigger.target, until=When.EONT, to="team")


@power("f2185", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with p5036",
       on=Trigger(Hit, _hit_with("p5036"), "you hit with that power", at_once=True))
def f2185(c: Cast) -> None:
    """"Instead of slowing" has to wait for the slow.

    `Hit` is announced from inside `c.strike`, so this body runs before
    `p5036` reaches its own rider -- taking the slow off here would take
    off nothing and the power would then apply it. So the swap is armed
    as a one-shot watch on the condition landing.

    The ending clause is a watch of its own: nothing else notices that
    two creatures have stopped being adjacent, and either of them moving
    is the moment it can become true.
    """
    me, foe = c.me, c.trigger.target
    if foe is None or not c.may("immobilise instead of slowing"):
        return

    def swap(ev: ConditionApplied) -> None:
        if ev.target != foe or ev.source != me or ev.condition is not Condition.SLOWED:
            return
        c.cure(Condition.SLOWED, on=foe)
        held = c.immobilized(on=foe, until=When.EONT)
        if held is None:
            return

        def apart(moved: Moved) -> None:
            if moved.actor in (me, foe) and not held.ended and not c.adjacent_to(me, foe):
                c.world.effects.end(held, "no longer adjacent")

        c.watch(Moved, apart, until=When.EONT, on=me, label=f"{c.ref} apart")

    c.watch(ConditionApplied, swap, until=When.EOT, on=me, once=True, label=c.ref)


@power("f2186", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with p5038",
       on=Trigger(Hit, _hit_with("p5038"), "you hit with that power"))
def f2186(c: Cast) -> None:
    """"Into the space occupied by your target" means the square it has
    just left, and `Moved.from_` is the only place that is written down.
    Same ordering as f2185: the slide has not happened when the hit is
    announced, so the shift is armed rather than taken."""
    foe = c.trigger.target
    if foe is None:
        return

    def follow(ev: Moved) -> None:
        if ev.actor == foe:
            c.shift(1, to=ev.from_)

    c.watch(Moved, follow, until=When.EOT, on=c.me, once=True, label=c.ref, waits=True)


# -- answering what happens to you ------------------------------------------


@power("f1872", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an enemy damages you with a melee attack",
       on=Trigger(DamageApplied, both(targets_me, by_melee),
                  "an enemy damages you in melee"))
def f1872(c: Cast) -> None:
    """`DamageApplied.detail` carries the ref, which is what lets
    `by_melee` find a reach on a damage event at all. The printed "once
    per round" is counted rather than declared -- see
    `_again_this_round`."""
    me = c.me
    foe = c.trigger.source
    if foe == me or not in_beast_form(c.world, me):
        return
    if team(c.world, foe) is team(c.world, me) or _again_this_round(c):
        return
    c.grants_advantage(on=foe, until=When.EONT)


@power("f2283", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you make a charge attack",
       on=Trigger(AttackRolled, both(by_me, by_charge), "you charge"))
def f2283(c: Cast) -> None:
    """Declared on the roll rather than on the hit, because the printed
    line is "after making a charge attack" and a miss is one."""
    if in_beast_form(c.world, c.me):
        c.move(2, who=c.me)


# -- the inventory clause, which has no combat consequence ------------------


@power("f1857", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1857(c: Cast) -> None:
    """What happens to what the druid is carrying when the shape
    changes. `p5032`'s own docstring already says the equipment clauses
    are bookkeeping with no combat consequence, and this one only makes
    them kinder -- the sentence that would matter, that a shield's
    benefit is still lost, is what the engine does anyway."""


# -- the second sentence of a skill feat ------------------------------------


@power("f2276", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2276(c: Cast) -> None:
    """A square of extra reach on melee basic attacks while shaped and
    bloodied.

    The old marker was stale. `dsl._stretched` reads `Mods.total("reach")`
    wherever a melee row's area is worked out and hands it
    `{"power", "kind"}`, so an ordinary gated `c.bonus` says this -- and
    gating on the basic attack's own ref keeps it out of
    `movement.threat_range`, which asks the same modifier with an empty
    context for the opportunity window the card does not widen.

    No type word is printed in front of the reach, so it is untyped; the
    Athletics bonus beside it is a build-time number.
    """
    me = c.me
    c.bonus(
        "reach", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("power") == "mba"
            and in_beast_form(c.world, me)
            and c.bloodied(on=me)
        ),
    )


@power("f2277", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2277(c: Cast) -> None:
    """Low-light vision while shaped. The Perception bonus is not a fight."""
    c.low_light()


@power("f2279", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2279(c: Cast) -> None:
    """`Escaped` is emitted for a failure as well as a success, which is
    what the second half needs.

    The shape was dropped on the claim that nothing asks what form a
    druid is in; this file imports `in_beast_form` at the top and every
    other row here gates on it, so the clause is written. It is asked at
    the moment the grip holds rather than when the trait arms, because a
    druid changes shape mid-fight.
    """
    me = c.me
    c.bonus("escape", 2, on=me, until=When.ENCOUNTER, kind="feat")

    def held(ev: Escaped) -> None:
        if ev.holder == me and not ev.success and in_beast_form(c.world, me):
            c.flat(max(c.con_mod, c.dex_mod), on=ev.actor)

    c.watch(Escaped, held, until=When.ENCOUNTER, on=me)


@power("f2280", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2280(c: Cast) -> None:
    """+2 Athletics, and a bull rush in beast form slides instead of pushing.

    **Written.** `c.bull_rush` offers its push through `c.instead_of("push",
    ...)`, so a feat replaces that one clause and the manoeuvre keeps the
    shift that follows it -- the same bargain `p5330` makes for its own
    pull.

    Only the slide is gated on beast form. The Athletics bonus is not: the
    card prints it as its own sentence before the form clause, and reading
    the gate onto both would withhold a skill bonus the feat always gives.
    """
    c.bonus("skill:athletics", 2, kind="feat", on=c.me, until=When.ENCOUNTER)
    if not c.in_form("beast"):
        return
    c.pre_empt("manoeuvre:bull_rush", "push",
               lambda using: using.slide(1, on=using.target))


@power("f1884", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1884(c: Cast) -> None:
    """+2 to a bull rush attack roll, and a bull rush against any size.

    **Written**, and both halves are gated on beast form rather than one of
    them: the card says "while you are in beast form" once and the comma
    carries it to the second clause.

    The size waiver is `c.any_size_manoeuvre`, which `Cast._manoeuvrable`
    reads -- the printed rule on a bull rush is "smaller than you, the same
    size category, or one category larger", and this feat is one of two that
    waive it.
    """
    if not c.in_form("beast"):
        return
    c.bonus("attack", 2, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: ctx.get("as_") == "bull_rush")
    c.any_size_manoeuvre(on=c.me)


@power("f2282", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2282(c: Cast) -> None:
    """The Acrobatics half is written, so the row plays rather than being
    refused: `skill:acrobatics` is a key the engine consults and "feat" is
    the word the card prints in front of "bonus".

    **The crawl half is written too, and the note below was stale at both
    ends.** It said *"crawling is not a move the engine has"* and that
    `actions._movement` *"returns an empty list for a prone creature
    before it reaches any branch"*. `#995` gave a prone creature the
    crawl -- half speed, priced, walked as an ordinary move, emitted with
    `kind="crawl"` -- and `f2604`'s own note already recorded that this
    premise had gone. Two rows one file apart, one of them saying the
    other's blocker was dead.

    So the clause is three things that all existed:

    * the opportunity window carries `move_kind`, which is `"crawl"` for
      a crawl, and `c.no_provoke(when=)` reads it. Deliberately **not**
      `kind`: one key carrying four vocabularies cost a wrong bug report
      and three hours (`#547`, `#639`);
    * `in_beast_form` is the strict label test, which this file already
      imports for `f2207`;
    * and `c.no_provoke` has had a `when=` since 13 rows asked for one.

    **`in_beast_form` and not `c.in_form("beast")`**, which is the trap
    here. `query.in_form` is deliberately *permissive* about an
    unrecorded shape -- right for a Requirement, which should not refuse
    an attack, and wrong for a benefit, because it would hand this feat
    to a druid who never shifted. The label test answers False there.
    `#1476`."""
    c.bonus("skill:acrobatics", 2, on=c.me, until=When.ENCOUNTER, kind="feat")

    def crawling_as_a_beast(ctx: dict[str, Any]) -> bool:
        return (ctx.get("move_kind") == "crawl"
                and in_beast_form(c.world, c.me))

    c.no_provoke(on=c.me, until=When.ENCOUNTER, when=crawling_as_a_beast)


@power("f2281", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f2281(c: Cast) -> None:
    """Beast form is the printed gate and the druid's own file answers
    it."""
    if in_beast_form(c.world, c.me):
        c.shift(2)


@power("f2284", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind or take the total defence action",
       on=[Trigger(SecondWind, about_me, "you use your second wind"),
           Trigger(TotalDefence, about_me, "you take the total defence action")])
def f2284(c: Cast) -> None:
    """Heroic tier, so 5.

    **Two declared triggers rather than one**, which `Power.on` already
    accepts as a sequence: the card names both actions in one sentence and
    the payout is identical either way, so there is nothing to tell apart
    inside the body. Total defence announces itself now, so the half that
    was dropped is written."""
    if in_beast_form(c.world, c.me):
        c.resist(5, on=c.me, until=When.EONT)


# -- powers chosen somewhere else -------------------------------------------


@power("f1876", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1876(c: Cast) -> None:
    """An attack bonus for a summon acting on its own.

    Two halves, and only the second was ever missing. Whose summons are
    whose *is* recorded -- `Companion.owner` holds it and `Summoned`
    carries both ends -- so the bonus is laid at the **arrival**, which
    is also what makes it reach a creature summoned later in the fight.
    `f2998` and `f2984` collect their summons the same way and for the
    same reason.

    **The narrowing is `ctx["instinctive"]`, and the reader it is not is
    worth keeping written down.** `query.acting_independently` is the
    obvious candidate -- "is this companion acting on its own this
    round?", `Companion.commanded != world.round`, and
    `turns._uncommanded` reads exactly it to decide whether to run the
    instinctive effect at all. It is a **uniformly dead gate** here, and
    this was measured rather than argued: the instinctive effect reaches
    its attack through `Cast.command`, which stamps `commanded =
    world.round` *before* it rolls. Probed on an `m145a0` board with a
    `when=` gate recording what it saw -- independent `True` before
    `Cast.instinctive`, and `False` at the roll. A *commanded* swing
    stamps the same field by the same line, so the gate reads False for
    both kinds of attack, which is the one shape worse than no clause at
    all.

    Nothing else on the board separates them either: `power`,
    `granted_by` and `granted_via` are identical, both rolling the
    block's own `summon=` line under the block's ref. So
    `Cast.instinctive_action` is set by the rebinding that *starts* an
    instinctive effect, survives the `c.command` inside it -- which
    calls `self.attack` rather than rebinding again -- and arrives as
    `ctx["instinctive"]`. #1498."""
    me = c.me

    def arrived(ev: Summoned) -> None:
        if ev.actor != me:
            return
        c.bonus(
            "attack", 1, on=ev.summon, until=When.ENCOUNTER,
            when=lambda ctx: bool(ctx.get("instinctive")),
        )

    c.watch(Summoned, arrived, until=When.ENCOUNTER, on=me, label=f"{c.ref} host")


@power("f2033", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2033(c: Cast) -> None:
    """Uses another feat's granted card while shaped, for a cheaper
    action and without giving an opening.

    **Three printed halves, and only two of them are work.** The old
    note here read "`c.recast` says the cheaper action ... what is
    missing is the no-provoke, which `Power.no_provoke` is header data
    for and cannot be lent to one use". Both clauses of that are wrong:

    * `f2023b` is **already** `action=minor`, so the cheaper action is
      print's own cost and `c.recast` is not owed for it.
    * `c.no_provoke(when=)` reads `ctx["by"]` -- the row that opened the
      window, which `dsl.use` stamps on it for every ranged or area use
      -- so the waiver is lent to one card by a gate rather than by
      header data. `items/arms.py`'s `_alchemical_opening` is the live
      caller of the same shape.

    The half the old note did not mention is the one with teeth.
    *Being able to use it at all* while shaped is a real permission:
    `forms.take_beast_form` lays `c.forbid(lacking=Keyword.BEAST_FORM)`
    and `dsl.usable` reads it through `dsl.keywords_of`, so in beast
    form `f2023b` is refused outright. Measured on a `p5032` board:
    usable before the shape, `"needs the beast form keyword"` in it,
    and usable again once this row grants the keyword. `keywords_of` is
    per-character, so the grant is this druid's copy of the card and
    nobody else's.

    Granted for the encounter rather than gated on the shape, because
    the bar only exists while shaped -- the grant is inert out of it.
    `forms.beast_row` reads the printed header and not the grant, so no
    beast-form damage rider leaks onto the card either, which is right:
    the sentence is permission, not a retype.

    The no-provoke **is** gated on the shape, because that one is a
    standing waiver that would otherwise cover a humanoid's use of the
    same card."""
    me = c.me
    c.counts_as_keyword("f2023b", Keyword.BEAST_FORM, on=me,
                        until=When.ENCOUNTER)
    c.no_provoke(
        on=me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("by") == "f2023b" and in_beast_form(c.world, me)
        ),
    )


@power("f2880", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2880(c: Cast) -> None:
    """Gives a racial trait's chosen power the printed keyword this
    package gates on.

    **The marker was residue and the card settles it.** The old note's
    premise -- "nothing records which power the trait was pointed at,
    the same gap f604 named" -- is false: `rt:r6-t3` picks through
    `c.borrow_row`, which records the pick under the trait's own ref,
    and `c.stored_row(of="rt:r6-t3")` reads it back. So
    `chargen.RaceLine.granted(second=)` was never this row's gap; that
    is f604's, and the two readings the old note said could not both be
    right were indeed one marker doing duty for two needs.

    `general_l._borrowed` rather than a bare read, for its own measured
    reason: `turns.arm_traits` walks a creature's rows in its own
    order, and on the audit board a feat of this family arms *before*
    the trait -- so a read at arming time is `""` for half the orders
    and nothing says which this build has. It lays now if the pick is
    recorded and otherwise waits for the `RowStored` the trait's own
    arming emits.

    What the grant buys: `forms.take_beast_form` lays
    `c.forbid(lacking=Keyword.BEAST_FORM)` and `dsl.usable` reads it
    through `dsl.keywords_of`, which is per-character -- so the picked
    card stops being refused for lacking the keyword while shaped. That
    is the clause's whole working meaning in a fight today. Measured on
    an `f2880` board put on the borrowing leg of the trait's printed
    fork, asked with the grant and again with it cleared: the refusal
    `"needs the beast form keyword"` is present without it and gone
    with it, leaving only whatever the picked card requires on its own
    account.

    **The last clause landed, and it was the reader rather than this
    row.** The note here read: *"the card says treat it as though it has
    the keyword, which should also pick up the package's 'with beast form
    powers' riders. `forms.beast_row` takes a `ctx` holding only `power`
    and reads the printed header, so a per-character grant is invisible to
    it."* Correct, and the widening was smaller than "a `forms.py`
    change" suggests: **every caller already had the creature and the
    world to hand and simply was not passing them.**

    `beast_row(ctx, *, world=, who=)` consults `dsl.keywords_of` when it
    is given both, which is the per-character read -- and
    `keywords_of`'s own docstring had already named the fault: *"Read
    this, never `Power.keywords` directly."* Three call sites now pass
    them; the declared-keyword check stays first, so the 68 rows that
    print the keyword are answered without touching the world.

    So *treat it as though it has the keyword* now reaches the package's
    riders as well as `dsl.usable`'s refusal, which is the whole of what
    was dropped. #744, #1029, #1112."""
    me = c.me

    def retype(pick: str) -> None:
        c.counts_as_keyword(pick, Keyword.BEAST_FORM, on=me,
                            until=When.ENCOUNTER)

    _borrowed(c, retype)
