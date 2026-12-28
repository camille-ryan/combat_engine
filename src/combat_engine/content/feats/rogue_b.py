"""Rogue feats, the second batch.

`rogue.py` holds the first, and the split it describes runs through this
one twice as hard. Most of these ride on the class's extra damage or on
a weapon the catalogue does not carry, and those are two different gaps
that look alike from the outside.

**The extra damage announces itself after all.** It used to be written
here that it did not: `cf:rogue-scoundrel-f4` pays out inside a closure
in `content/features/strikers.py`, so nothing could see the payout. But
that closure pays through `c.damage(..., detail=label)`, and
`DamageRolled` carries `source`, `target`, `amount` and `detail` -- and
is a `Decision`, so a `Window.BEFORE` listener may change the number.
That is the announcement, and five rows here were waiting on a verb for
something they could already read. What is still shut is narrower and
worth keeping apart:

* the **latch**, which is no longer shut and was the premise of the two
  bullets this list used to open with. It was a dict inside
  `extra_damage` keyed on the turn; it is `Powers.latched` on the
  creature now, `c.latched`/`c.latch`/`c.unlatch` reach it, and
  `strikers.pay_extra` is the shared payout that asks it before paying.
  #569.

  So "this use does not count" is a `c.unlatch` and a widening of the
  condition is a second `Hit` watcher paying through `pay_extra` --
  whichever watcher reaches a hit first pays and the other declines, in
  either order, which is why no second counter is needed. f2076 is
  written off exactly that. What is still here is the workaround built
  on the dead premise: `_window`, `_round_of`, `_watch_payout`, `_pay`
  and `_spare_use` below hand out a spare payout for later because "the
  latch itself cannot be reset", and f818 and f2426 still read them.
  They play correctly and can be replaced by the verbs.
* the **dice**, which are rolled inside `c.damage` and gone *by the time
  `DamageRolled` carries them*. `c.bonus` reaches the total --
  `c.bonus("cf:rogue-scoundrel-f4 damage", n)` is what `extra_damage`
  adds on top, and `dice=` puts a whole die there -- and rerolling a low
  one is no longer missing: `c.reroll_ones` is a floor read *before* the
  roll, inside `Cast._roll_damage`, narrowed by the ref of the row doing
  the rolling. f1661 is written against that. What is still shut is
  taking a die back **out**, which f952 wants: a `DamageRolled` listener
  has one summed number and no die to decline.

**The weapon gate is a ref, not a group, wherever the group is wider
than the card.** `chargen` carries ten weapons. A card reading "while
wielding a rapier" cannot be written as the `light blade` group, because
the dagger every rogue starts with is a light blade and is not a rapier
-- so the benefit would be paid in a fight the card never paid it in.
Those rows ask `Weapon.ref` instead, which is exact, and is inert on a
board until `chargen` grows a rapier. Where the group genuinely covers
the printed list -- bows and crossbows -- the group is used, which is
the reading `strikers._SNEAK_GROUPS` already settled on.

The style family is here too, and behaves as it does in `fighter_b.py`
and `ranger_b.py`: the `Associated Powers:` list resolves to refs, so
the clause is one `ev.power in ...` read, and the second benefit is
`c.as_basic`, filed under the window the card names.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.features.strikers import pay_extra
from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    PERSONAL,
    REF,
    SELF,
    ActionType,
    Cast,
    DamageType,
    Gear,
    Hit,
    Keyword,
    Miss,
    PowerUsed,
    Trigger,
    When,
    Window,
    power,
)
from combat_engine.engine.actions import FEINT_PURPOSE
from combat_engine.engine.dsl import get
from combat_engine.engine.events import (
    ActionPointSpent,
    AttackDeclared,
    DamageApplied,
    DamageRolled,
    Moved,
    PowerResolved,
    SkillCheck,
)
from combat_engine.engine.query import allies, has_combat_advantage, struck_with
from combat_engine.engine.triggers import by_ranged

from .styles import (
    among,
    longer_shift_on_a_martial_hit,
    used_one_of,
)

#: **Retired.** It named "*when* the extra damage applies is a callable
#: closed over inside `strikers.extra_damage`, and a feat that widens it
#: has nothing to widen". The latch that made a second watcher unsafe is
#: `Powers.latched` on the creature now and `strikers.pay_extra` is the
#: shared payout that asks it, so a widening is a second `Hit` watcher
#: paying through the same door -- `f2076` is written off that. #569.
#: One weapon group standing in for another, for named rows only.
#: Nothing adds to the distance somebody else's shift covers.
#: **Retired: the two rows that shared it want different things.**
#: `c.extend_every` landed the class form -- lengthen every move of a
#: kind, not one named row -- and `f1393`, `f2263`, `f2360`, `f2361` and
#: `f2469` are written off it. What is left on the two rows here is not
#: the extension at all, and it is not the *same* leftover on both, so
#: one symbol cannot go red or green correctly for either. A marker names
#: one gap. See `f2362` and `f2459` below.

#: The class feature whose payout half this file keeps reaching for.
_SNEAK = "cf:rogue-scoundrel-f4"

#: The two conditions f2369 narrows its save penalty to. Compared by
#: value, as `ranger_b.f2367` does -- the saving throw's context hands
#: over `Condition` members and the card names words.
_STUNNING = ("dazed", "stunned")
#: The four f813 narrows its own to, read the same way.
_SOFTENING = ("blinded", "immobilized", "slowed", "weakened")

#: The printed weapons that `chargen` has no entry for. Asking by ref
#: keeps the row exact; see the module docstring for why the group is
#: not good enough.
_RAPIER = ("w3620",)
_SWORDS = ("w3610", "w3611", "w3620")
_CLUBS = ("w3593", "w3596")


def _holding(c: Cast, *groups: str) -> bool:
    """Is the caster holding one of these weapon groups, in either hand?

    The same helper `ranger_b.py` defines. Repeated rather than imported
    for the reason the class files are separate at all.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    ranged = [gear.ranged] if gear.ranged is not None else []
    return any(w.group in groups for w in (*gear.melee, *ranged))


def _shot_range(c: Cast, *groups: str) -> int:
    """How far the thing in hand actually shoots, in squares. 0 if nothing.

    The **normal** range and not the long one: a long shot is legal and
    takes the -2 `resolve._long_range` charges, and that penalty is read
    off the row's own printed range line -- which a melee row stretched
    by a `"reach"` modifier has not got. So the conservative half of the
    two is the only one that can be charged correctly.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return 0
    for w in gear.held:
        if w.group in groups and w.ranged is not None:
            return w.ranged[0]
    return 0


def _holding_ref(c: Cast, *refs: str) -> bool:
    """The same question asked of the weapon itself rather than its group."""
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    return any(w.ref in refs for w in gear.held)


def _martial(p, *, usage=None) -> bool:  # noqa: ANN001
    if p is None or Keyword.MARTIAL not in p.keywords:
        return False
    return usage is None or p.usage in usage


def _my_martial_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and _martial(get(ev.power))


def _my_martial_encounter_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and _martial(get(ev.power), usage=(ENCOUNTER,))


def _my_rogue_encounter_miss(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    p = get(ev.power)
    return (
        ev.attacker == me
        and p is not None
        and p.cls == "rogue"
        and p.usage is ENCOUNTER
    )


def _i_crit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me and ev.critical


def _i_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.attacker == me


def _at_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    return ev.target == me


def _was_opportunity(ev: Any) -> bool:
    """`getattr`, because `resolve.attack` hangs `opportunity` on the
    outcome as a plain attribute rather than declaring it a field.

    Asked in the body rather than in the predicate for the same reason
    `fighter_b.f1971` asks it there: a declared trigger is matched
    against the event class and its fields, and a gate on an attribute
    the dataclass does not carry belongs on the other side of the offer.
    """
    return bool(getattr(ev, "opportunity", False))


def _slip_away(c: Cast, squares: int) -> None:
    """"Shift N squares and make a Stealth check to become hidden."

    The DC is the best passive Perception in the room, rolled against
    once for the whole room.
    """
    c.shift(squares)
    watching = [c.passive("perception", of=foe) for foe in c.enemies()]
    if c.check("stealth", max(watching) if watching else 10):
        c.hide()


# -- reading the class's extra damage from outside --------------------------


def _window(c: Cast) -> object:
    """The slot `strikers.extra_damage` latches the rogue's payout in.

    Written the same way as the closure's own `window()`, because a row
    asking "has it paid this turn?" and the latch deciding it must not
    be able to disagree. The rogue's card says *turn*, so the initiative
    slot is part of the answer and the round alone is not.
    """
    fight = c.world.encounter
    if fight is None:
        return c.world.round
    return (c.world.round, fight.index)


def _round_of(slot: object) -> int:
    return slot[0] if isinstance(slot, tuple) else int(slot)


def _watch_payout(c: Cast) -> Callable[[], object]:
    """Remember the slot the class's extra damage was last paid in.

    The payout goes out through `c.damage(..., detail=label)`, so
    `DamageRolled.detail` names it. Returns a reader rather than a
    number because every caller asks later, from inside a trigger.
    """
    seen: list[object] = []

    def note(ev: DamageRolled) -> None:
        if ev.source == c.me and ev.detail == _SNEAK:
            seen.append(_window(c))

    c.watch(
        DamageRolled, note, on=c.me, until=When.ENCOUNTER,
        label=f"{c.ref} watched the payout",
    )
    return lambda: seen[-1] if seen else None


def _pay(c: Cast, hit: Hit) -> int:
    """Pay the extra damage once, dice and modifier both.

    `c.sneak_damage` is the dice and `c.total` is what `extra_damage`
    adds on top, so a build feature that raises one raises this too.
    """
    return c.damage(
        c.sneak_damage(), c.total(f"{_SNEAK} damage"), on=hit.target,
        detail=_SNEAK, hit=hit,
    )


def _spare_use(c: Cast, paid: Callable[[], object]) -> None:
    """Hand out one extra payout, spent on a later hit this turn.

    The latch itself cannot be reset -- it is a dict inside a closure --
    so "that use does not count" is written as a second payout rather
    than as a use given back. **It is spent only once the class has
    already paid in this slot**, which is what makes it safe: if this
    watcher runs ahead of the feature's on the same `Hit` it simply
    declines and catches the next one, and there is no order of the two
    in which the rogue is paid twice for one use.
    """

    def spend(ev: Hit) -> None:
        if ev.attacker != c.me or paid() != _window(c):
            return
        if has_combat_advantage(c.world, c.me, ev.target):
            _pay(c, ev)

    c.watch(
        Hit, spend, on=c.me, until=When.EOT, once=True,
        label=f"{c.ref} spare payout",
    )


# -- the rows that play -----------------------------------------------------


@power("f2075", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2075(c: Cast) -> None:
    """Charisma on two skills, as a feat bonus after the errata.

    Not `out_of_combat`: `skills.modifier` reads a `skill:<name>`
    modifier like any other, so this is an ordinary standing bonus and
    an Athletics check inside a fight sees it.
    """
    for skill in ("acrobatics", "athletics"):
        c.bonus(f"skill:{skill}", c.cha_mod, on=c.me, until=When.ENCOUNTER,
                kind="feat")


@power("f820", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="an opportunity attack hits you while you are moving",
       on=Trigger(Hit, _at_me, "you are hit"))
def f820(c: Cast) -> None:
    """*"If you are hit by an opportunity attack while moving, you gain a
    +1 bonus to speed for that move. This benefit is cumulative if you
    are hit multiple times."*

    `AT_WILL`, because a triggered row declared `ENCOUNTER` fires once a
    fight and "cumulative" is the card saying outright that it does not.
    That was the bug: the second hit laid nothing.

    **"For that move", which it now is.** This used to lay
    `c.bonus("speed", 1, until=When.EOT)` and say the retroactive half
    was dropped because "the move in flight has already had its budget
    measured". That was true of `walk`, not of the card: the budget is a
    path chosen before the first step, so a speed bonus arriving
    mid-walk reached nothing -- and `When.EOT` then paid it over the
    *rest of the turn*, which is wider than print in exchange. Two
    wrongs, not a narrowing.

    `c.extend_move(mid_move=True)` is the door: the square goes to
    `Movement.lengthened_in_flight` and `walk` picks a further
    destination when the leg it is on finishes. Cumulative by
    construction, since the field is added to rather than set. And a hit
    taken while **not** moving grants nothing that can be spent --
    `walk` zeroes the field at `MoveStart`, so there is no move for it to
    leak into, which is what "while moving" comes to here. #1514.
    """
    if _was_opportunity(c.trigger):
        c.extend_move(c.ref, 1, mid_move=True)


@power("f2077", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you miss with a rogue encounter attack",
       on=Trigger(Miss, _my_rogue_encounter_miss, "you miss"))
def f2077(c: Cast) -> None:
    """Consolation damage on a miss.

    `c.flat` rather than `c.damage`, because the printed number is a
    modifier and not dice -- and a flat number is not maxed by anything.
    """
    if _holding_ref(c, *_RAPIER):
        c.flat(c.cha_mod, on=c.trigger.target)


@power("f2380", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you score a critical hit")
def f2380(c: Cast) -> None:
    """A crit leaves the target open; `p4477` stands in for the melee
    basic on an opportunity attack. Only `p4477` of the printed pair is
    heroic, so the list is one long here."""
    if not _holding_ref(c, *_SWORDS):
        return
    c.as_basic("p4477", window="opportunity")

    def on_crit(ev: Any) -> None:
        if _i_crit(c.world, c.me, ev) and _holding_ref(c, *_SWORDS):
            c.grants_advantage(on=ev.target, until=When.EONT)

    c.watch(Hit, on_crit, on=c.me, until=When.ENCOUNTER)


@power("f2451", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with an opportunity attack, or one misses you",
       on=(Trigger(Hit, _i_hit, "you hit"),
           Trigger(Miss, _at_me, "an attack misses you")))
def f2451(c: Cast) -> None:
    """Two printed triggers, so two declared ones -- and the creature
    that grants the advantage is on the other end of the swing in each
    case, which is what the branch picks out."""
    ev = c.trigger
    if not _was_opportunity(ev):
        return
    c.grants_advantage(
        on=ev.target if isinstance(ev, Hit) else ev.attacker, until=When.EONT
    )


@power("f2350", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a martial encounter power")
def f2350(c: Cast) -> None:
    """"Any ally, while adjacent to you", so the adjacency is asked per
    attack: the ally walks in and out of it while the bonus stands."""
    me = c.me
    gear = c.world.get(me, Gear)
    if gear is not None and any(
        w.group in ("axe", "hammer", "mace") and "versatile" in w.properties
        for w in gear.melee
    ):
        c.as_basic("p4488", "p2284", window="opportunity")

    def on_hit(ev: Any) -> None:
        if not _my_martial_encounter_hit(c.world, me, ev) or not struck_with(
                c.world, me, ev, "axe", "hammer", "mace", prop="versatile"):
            return
        for friend in [a for a in allies(c.world, me) if a != me]:
            c.bonus(
                AC, 2, on=friend, until=When.EONT, kind="feat",
                when=lambda ctx, f=friend: c.adjacent_to(f, me),
            )

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@power("f2369", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a martial power, or use an associated power",
       on=(Trigger(Hit, _my_martial_hit, "you hit with a martial power"),
           Trigger(PowerUsed, used_one_of("p10769", "p1387"),
                   "you attack with an associated power")))
def f2369(c: Cast) -> None:
    """Both printed benefits, and they answer different events.

    The save penalty is narrowed by the saving throw's own context,
    which carries the conditions the effect holds -- the same reading
    `ranger_b.f2367` uses.

    The rattling half is laid on `PowerUsed`, which fires *before* the
    body: `c.rattling` is a modifier `c.damage` reads beside the header,
    so it has to be standing by the time the blow lands. `When.EOT`
    rather than the instant, because there is no duration shorter than
    the turn and the row is the only attack being made inside it.
    """
    if not struck_with(c.world, c.me, c.trigger, "hammer", "flail", "mace", hands=1):
        return
    if isinstance(c.trigger, PowerUsed):
        c.rattling(on=c.me, until=When.EOT)
        return
    c.penalty(
        "save", 2, on=c.trigger.target, until=When.EONT,
        when=lambda ctx: any(
            str(x.value) in _STUNNING for x in ctx.get("conditions", ())
        ),
    )


@power("f2388", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with a martial power, or use an associated power",
       on=(Trigger(Hit, _my_martial_hit, "you hit with a martial power"),
           Trigger(PowerUsed, used_one_of("p982"),
                   "you attack with an associated power")))
def f2388(c: Cast) -> None:
    """A Perception penalty, and a vanishing act before the shot.

    `skill:perception` is a modifier key `skills.modifier` reads, so the
    first benefit is an ordinary penalty rather than a narrative one --
    and it is what a passive Perception is measured from, which is the
    number the second benefit rolls against.

    "Before the attack" is only sayable on `PowerUsed`, which is
    announced above the body.
    """
    if not _holding(c, "bow", "crossbow"):
        return
    if isinstance(c.trigger, PowerUsed):
        _slip_away(c, 2)
        return
    c.penalty("skill:perception", 2, on=c.trigger.target, until=When.EONT)


@power("f2362", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2362(c: Cast) -> None:
    """Both printed benefits, as two watches armed when the feat arms.

    **`Power.second_trigger` was not the gap, and a second trigger would
    not have closed it.** The old note was right that this row's declared
    `on=` made its body run only when `p4488` resolved, and right that the
    other clause answers a hit with any martial encounter or daily power.
    It was wrong about the remedy twice over:

    * a header may **already** declare several triggers -- `on=` takes a
      sequence, `Power.triggers` is the one accessor every reader goes
      through, and **195 rows in the tree do it**. So the named symbol
      described something that exists;
    * and it still would not have helped, because
      `styles.longer_shift_on_a_martial_hit` *arms a watch*
      (`c.watch(Hit, …, until=When.ENCOUNTER)`). It needs the body to run
      **once at the start of the fight**, and a row with any declared
      trigger never does -- `turns.arm_traits` skips those deliberately,
      since arming a triggered row would fire it out of nowhere.

    So this is the `f1395` shape that `content/CLAUDE.md` already names for
    "a standing clause and a triggered one on the same card", and it is
    what `ranger_b.f2361` and `fighter_c.f2360` -- the same card printed
    once per class -- have been doing all along. This row was the odd one
    out.

    **"After the attack" is still `PowerResolved` and not `PowerUsed`**:
    the two are the same row's bookends and picking the wrong one puts the
    shift on the far side of the swing from where the card prints it. Only
    the *route* to that event changed, from a declared trigger to a watch.

    **`c.may` is new and is not decoration.** The card says "you **can**
    use a free action to shift", and under a declared trigger the choice
    was the dispatcher's -- it offers the row and the player declines. A
    watch has nobody to decline to, so the ask has to be explicit or the
    shift becomes compulsory.
    """
    def after(ev: Any) -> None:
        if getattr(ev, "actor", None) != c.me:
            return
        if getattr(ev, "power", "") != "p4488" or not _holding(c, "light blade"):
            return
        if c.may("shift 2 squares and try to go unseen"):
            _slip_away(c, 2)

    c.watch(PowerResolved, after, until=When.ENCOUNTER, on=c.me, label=c.ref)
    longer_shift_on_a_martial_hit(c, lambda: _holding(c, "light blade"))


@power("f2338", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you attack with a bow or a crossbow")
def f2338(c: Cast) -> None:
    """No reprisal from the creature you are shooting at, and the named
    melee rows carry to the bow's range.

    A trait with a watcher in it rather than a declared trigger, which is
    the shape `ranger_b.f2337` already has and which the second benefit
    forces. A melee row's reach is read where the *area* is worked out --
    `dsl.area_of` asks `_stretched` before anybody has chosen a target --
    so a modifier laid from an `AttackDeclared` body arrives after the one
    question it answers, and the row could never be aimed past a square.
    Armed at the start of the fight, it stands while the area is offered.

    The watch is `Window.BEFORE` for the reason `f2337`'s is: the
    provocation happens as the shot is taken, and an `AFTER` window hands
    over the exemption once the reprisal has been made. `from_=` names
    the one creature the card exempts, which is not the same as not
    provoking at all.

    `c.as_ranged` *is* the second benefit -- a `"reach"` bonus -- and the
    one thing it cannot do is narrow to a list of rows. `_stretched` is
    handed a context carrying `power`, so `styles.among` is that filter,
    and the holding question is asked in the same gate rather than at
    arming, for the reason `ranger_b._wields` exists: a rogue who sheathes
    the bow stops having the benefit.

    No melee gate, unlike `c.as_ranged`'s own: `_stretched` reads
    `"reach"` **only** when the range kind is melee -- a ranged line reads
    `"range"` and a spread reads `"blast_size"` -- so the kind test there
    can never be false and is not copied here.

    **The crossbow half is written now**, and the two objections the old
    note raised are exactly the two properties `c.ignore_requirement`
    (`#1424`) was built with -- so they are recorded as satisfied rather
    than deleted:

    * it is **per-ref**, so the waiver named here opens `p4488` and
      `p1387` and no other light-blade Requirement the rogue holds;
    * it is read in `Power.can_branch`, which is the one place
      `requires_of` is asked -- so it does not matter that both rows
      hand-roll `requires=_light_blade` and never consult
      `Cast.wielding`. That was the "read hand-rolled in N files" half, and
      waiving at the gate rather than at the reader steps around it.

    The condition is asked at use time, not at arming, for `_holding`'s own
    reason three paragraphs up: a rogue who sheathes the bow stops having
    the benefit.

    **The marker's older reason was false and is kept for the record.** It
    read "`Power.requires` is asked by `dsl.usable` and nothing standing
    on the creature relaxes it", and something does: `c.counts_as` writes
    a `(holding, satisfies)` waiver onto `Gear` and `Cast.wielding` reads
    it, which is the printed sentence of sixteen other feats and of
    `_counts_as` further down this file. Two things keep it from being
    this row's answer, and they are what `c.ignore_requirement(ref)`
    names:

    * **The card narrows to named rows and the waiver cannot.**
      `c.counts_as` takes no `when=` and no ref, so one call here would
      let a crossbow satisfy *every* light-blade Requirement a rogue
      holds. The card gives it for the two on the Associated Powers line,
      and a waiver wider than the card is the shape #735 is about.
    * **Neither row asks through `Cast.wielding` anyway.** `p4488` and
      `p1387` both carry `requires=_light_blade`, a hand-rolled predicate
      defined once in each of `powers/rogue/level_3.py` and `level_7.py`
      and reading `gear.main.is_light_blade` directly, where
      `Gear.counts_as` is consulted in exactly one place and this is not
      it.
      So the waiver is not merely too wide for this card, it is invisible
      to the two rows it is printed for -- which is the "read hand-rolled
      in N files" fault rather than a missing writer.

    `assassin_c.f2931` and `f2933` printed the same sentence with different
    conditions and are written with it too.
    """
    me = c.me

    def _shooting(world: Any, eid: int) -> bool:
        """The printed *"attacking with a bow or a crossbow"*, as a
        `(world, eid)` gate -- which is `requires=`'s own shape and what
        `c.ignore_requirement` wants. `_holding` takes a `Cast`, so the
        question is asked of the gear directly here.
        """
        gear = world.get(eid, Gear)
        if gear is None:
            return False
        ranged = [gear.ranged] if gear.ranged is not None else []
        return any(w.group in ("bow", "crossbow")
                   for w in (*gear.melee, *ranged))

    # The two rows on the Associated Powers line, and only those two.
    for shot in ("p4488", "p1387"):
        c.ignore_requirement(shot, on=me, until=When.ENCOUNTER,
                             when=_shooting)

    far = _shot_range(c, "bow", "crossbow")
    if far:
        c.bonus(
            "reach", far - 1, on=me, until=When.ENCOUNTER, stacks=False,
            when=lambda ctx: (
                among("p4488", "p1387")(ctx)
                and _holding(c, "bow", "crossbow")
            ),
        )

    def exempt(ev: Any) -> None:
        # Nothing is rolled yet, so whether it is a shot is asked of the power.
        shot = {"power": ev.power, "ranged": by_ranged(c.world, me, ev)}
        if ev.attacker != me or not struck_with(c.world, me, shot, "bow", "crossbow"):
            return
        c.no_provoke(from_=ev.target, on=me, until=When.EOT)

    c.watch(
        AttackDeclared, exempt, until=When.ENCOUNTER, on=me,
        window=Window.BEFORE,
    )


@power("f2354", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f2354(c: Cast) -> None:
    """Cover and concealment do not count on the two shots this names.

    The associated list used to be missing from the spec -- an errata
    block sat between it and the benefit -- and it is there now, so the
    row is a gated `c.ignore_cover` and nothing more.

    **Both halves now, and the old note's diagnosis was exact.** It read:
    *"`partial=True` rather than the full waiver ... turning the -5 into
    a -2 is not sayable, because `query.cover_waived` is a threshold ...
    so the only numbers available are 'all of it' and 'none of it', and
    the full waiver would beat superior cover outright."*

    All of that is true of the waiver, and the missing word is a **cap**
    rather than a reduction: the card says *"take only a -2 penalty"*,
    which is a ceiling on what is left after the ordinary grades go.
    `c.ignore_cover(cap=2)` lays it, `query.cover_capped` reads it, and
    `resolve._situational` applies it after the threshold -- so partial
    cover is ignored outright and superior cover costs 2 instead of 5.

    The marker named `reduce=`, which would have been the same number by
    arithmetic on this card and a different rule on any other: a
    reduction of 3 turns a -2 into nothing and a -5 into -2, where the
    cap leaves a -2 alone. The card prints the ceiling.
    """
    if not _holding(c, "crossbow", "bow", "sling"):
        return
    c.ignore_cover(
        partial=True, cap=2, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("power") in ("p10766", "p10755") and bool(ctx.get("ranged"))
        ),
    )


@power("f1775", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p2475",
       on=Trigger(PowerUsed, used_one_of("p2475"), "you use p2475"))
def f1775(c: Cast) -> None:
    """Combat advantage against whoever provoked `p2475`.

    `PowerUsed.trigger` is the event the row was used in answer to, and
    `p2475` answers a `Hit` on itself -- so "the triggering attacker" is
    one read off it. `ev.targets` is not that creature: `p2475` is an
    interrupt and does not target the one that swung.
    """
    attacker = getattr(c.trigger.trigger, "attacker", None)
    if attacker is not None:
        c.grants_advantage(on=attacker, until=When.EONT)


@power("f810", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1628",
       on=Trigger(PowerUsed, used_one_of("p1628"), "you use p1628"))
def f810(c: Cast) -> None:
    """Deepens the rattling penalty against `p1628`'s victim, -2 to -4.

    `Cast._rattle` lays a flat -2 and nothing raises it, but penalties
    bucket by the **label** of the row that laid them and only two from
    one source refuse to add -- so a second -2 of this row's own comes
    to the printed -4. Laid on `DamageApplied`, which is emitted from
    inside `c.damage` just before `_rattle` runs, so it lands exactly
    when the rattle does and never on a blow that dealt nothing.

    `p1628` is `NO_TARGET` and aims off its own trigger, so the victim
    is read there rather than from `ev.targets`, which is empty.

    The narrower "rattling melee" modifier is not asked: `DamageApplied`
    does not say whether the blow was a melee one, and the two rows that
    grant that modifier are not in reach of this feat's prerequisite.
    """
    me = c.me
    victim = getattr(c.trigger.trigger, "attacker", None)
    if victim is None:
        return

    def deepen(blow: DamageApplied) -> None:
        if blow.source != me or blow.target != victim:
            return
        p = get(blow.detail)
        rattles = (p is not None and Keyword.RATTLING in p.keywords) or bool(
            c.total("rattling")
        )
        if rattles:
            c.penalty("attack", 2, on=victim, until=When.EONT)

    c.watch(DamageApplied, deepen, on=me, until=When.EONT)


@power("f2449", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("p6189",))
def f2449(c: Cast) -> None:
    """"Whenever you use your p6189 racial power, the enemy you hit
    grants combat advantage to you until the end of your next turn."

    **In `p6189`'s body now; the declared trigger could never fire.**
    The old note said *"the blow rather than the declaration, so this
    hangs on `Hit` and not on `PowerUsed` -- the racial power can
    miss"*. `p6189` cannot miss: it has no attack line at all, which is
    also why no `Hit` ever carries its ref. The blow is the *triggering*
    attack's, and `p6189`'s body already holds it as `c.trigger`.

    `#550`'s convention, beside `f1025` and `f1114` on the same power.
    `#1409`.
    """


@power("f819", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you reroll an attack with p1450 and the second roll misses",
       on=Trigger(PowerResolved, used_one_of("p1450"), "you use p1450"))
def f819(c: Cast) -> None:
    """Refunds `p1450` when the reroll it bought misses anyway.

    Nothing announces that a roll *was* a reroll, but nothing has to:
    `p1450` is an interrupt on `AttackRolled` whose whole body is the
    reroll, so the attack that event names is the rerolled one by
    construction. `PowerResolved.trigger` hands it over, and the
    `advantage` field on it is "an enemy granting you combat advantage"
    asked at the moment of the roll rather than afterwards.

    The outcome is recomputed after the interrupt window, so the miss is
    waited for rather than read: one `Miss` against the same creature,
    this turn.
    """
    rolled = c.trigger.trigger
    if rolled is None or not getattr(rolled, "advantage", False):
        return
    victim = rolled.target

    def refund(ev: Miss) -> None:
        if ev.attacker == c.me and ev.target == victim:
            c.restore_use("p1450")

    c.watch(Miss, refund, on=c.me, until=When.EOT, once=True)


@power("f829", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f829(c: Cast) -> None:
    """`p1766` burns through fire resistance and immunity while you have
    combat advantage against its target.

    `advantage` is a key the damage context carries, asked of the board
    at damage time -- which is right for a standing grant and blind to a
    one-shot that the attack roll already spent. The narrower reading
    would need the rolled result threaded down to here."""
    c.ignore_resistance(
        None, DamageType.FIRE, on=c.me, until=When.ENCOUNTER, immunity=True,
        when=lambda ctx: ctx.get("power") == "p1766"
        and bool(ctx.get("advantage")),
    )


# -- the extra damage, read off `DamageRolled` ------------------------------


@power("f809", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f809(c: Cast) -> None:
    """Trades combat advantage to every enemy for a bigger payout.

    The offer is made at the one moment the card makes it: the payout is
    announced as a `DamageRolled` carrying the feature's label, and that
    event is a `Decision`, so a `Window.BEFORE` listener changes the
    number that is about to land. `c.bonus` on the feature's own
    modifier key would have added the +2 to every payout instead, which
    is not a choice and would charge the price once for the whole fight.
    """
    me = c.me

    def offer(ev: DamageRolled) -> None:
        if ev.source != me or ev.detail != _SNEAK:
            return
        if not c.may("add 2 damage and grant combat advantage to every enemy"):
            return
        ev.amount += 2
        for foe in c.enemies():
            c.grants_advantage(on=me, to=foe, until=When.EONT)

    c.watch(
        DamageRolled, offer, on=me, until=When.ENCOUNTER, window=Window.BEFORE
    )


@power("f813", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f813(c: Cast) -> None:
    """A save penalty on the four conditions, after a club or mace payout.

    Both halves are readable now. "You dealt the extra damage" is the
    `DamageRolled` the feature pays it with, and "against any of those
    conditions" is the saving throw's own context, which carries the
    conditions the effect holds -- the reading f2369 uses.

    What is approximated is "that causes the target to become": the
    conditions a power applies land in its body *after* the `Hit` the
    payout rides on, so there is nothing to read at this moment. The
    penalty is therefore laid on the target and narrowed to those four
    words, which is wider than the card by any of them the target picks
    up later in the fight from somebody else.
    """
    me = c.me

    def on_payout(ev: DamageRolled) -> None:
        if ev.source != me or ev.detail != _SNEAK:
            return
        if not _holding_ref(c, *_CLUBS):
            return
        c.penalty(
            "save", 2, on=ev.target, until=When.ENCOUNTER,
            when=lambda ctx: any(
                str(x.value) in _SOFTENING for x in ctx.get("conditions", ())
            ),
        )

    c.watch(DamageRolled, on_payout, on=me, until=When.ENCOUNTER)


@power("f818", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f818(c: Cast) -> None:
    """A second helping of the extra damage after an action point.

    `ActionPointSpent` is the trigger and `DamageRolled` answers "have
    you already dealt it this round". The latch cannot be reset, so the
    second helping is a spare payout spent on a later hit this turn --
    see `_spare_use` for why that can never come to two payouts where
    the card grants one.
    """
    paid = _watch_payout(c)

    def spend(ev: ActionPointSpent) -> None:
        last = paid()
        if ev.actor == c.me and last is not None and _round_of(last) == c.world.round:
            _spare_use(c, paid)

    c.watch(ActionPointSpent, spend, on=c.me, until=When.ENCOUNTER)


@power("f2426", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2426(c: Cast) -> None:
    """The racial power's target pays, and the use does not count.

    The first printed clause is already true of a rogue with the
    feature: its condition -- combat advantage against the target -- is
    exactly the feature's own, so a hit with `p1766` pays whenever the
    latch is free. The clause that is this feat's is the second one, and
    it is written as one spare payout for later rather than as a use
    handed back, because the latch is a dict inside a closure.

    So the total over a turn is the printed total; which attack carries
    the second helping is a square the engine cannot place it on.
    """
    paid = _watch_payout(c)

    def on_hit(ev: Hit) -> None:
        if ev.attacker != c.me or ev.power != "p1766":
            return
        if has_combat_advantage(c.world, c.me, ev.target):
            _spare_use(c, paid)

    c.watch(Hit, on_hit, on=c.me, until=When.ENCOUNTER)


@power("f952", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("cf:rogue-scoundrel-f4",))
def f952(c: Cast) -> None:
    """Forgoes one die of the extra damage to lay an attack penalty. The
    payout is announced -- `DamageRolled` carries the label and the
    amount, and a `BEFORE` listener may change it -- but the dice are
    already summed into that number, so there is no die to decline.
    Subtracting a fresh roll instead would be a different distribution
    dressed up as the printed one."""


@power("f1661", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p8278",
       on=Trigger(PowerUsed, used_one_of("p8278"), "you use p8278"))
def f1661(c: Cast) -> None:
    """Re-read: the old note was looking at the wrong event.

    `DamageRolled` does carry one total with the faces gone -- but
    `c.reroll_ones` is not read there. It records a floor that
    `Cast._roll_damage` consults *before* rolling, where the dice are in
    hand, and `_reroll_floor` narrows by `@<ref>` against the ref of the
    row doing the rolling. `strikers.extra_damage` rolls through the
    feature's own `Cast`, so that ref is `_SNEAK` and the floor lands on
    the extra dice alone. `below=3` is the card's "a 1 or a 2", and
    `_rolled_above` loops per die, which is its "reroll until a given die
    has a result greater than 2".

    `p8278` carries the necrotic keyword itself, so the printed damage
    type needs no second gate. The hold is opened above the body and
    shut on `PowerResolved` rather than left to the end of the turn:
    the rogue may pay its extra damage again on somebody else's turn,
    and only this power's swing is meant to reroll."""
    me = c.me
    held = c.reroll_ones(below=3, ref=_SNEAK, on=me, until=When.EOT)
    if held is None:
        return

    def shut(ev: PowerResolved) -> None:
        if ev.actor == me and ev.power == "p8278":
            c.end_effect(held)

    c.watch(PowerResolved, shut, until=When.EOT, on=me, label=c.ref)


@power("f2076", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2076(c: Cast) -> None:
    """Pays the extra damage without combat advantage when you are the only
    creature beside the target.

    **The objection in the old note is spent, because the latch moved.** It
    read "widening it from out here means a second watcher with a latch of
    its own -- which pays twice in any turn that has one hit of each kind
    in it". `strikers.pay_extra` is the shared payout and opens by asking
    `c.latched`, so whichever of the two watchers reaches a hit first pays
    and the other declines -- in either order, which is `f1722`'s own
    reasoning for the ranger. The latch is `Powers.latched` on the
    creature rather than a dict inside `extra_damage`'s closure. #569.

    So this is a strictly disjoint widening of the feature's `applies=`:
    that gate is combat advantage and nothing else, and one hit satisfying
    both conditions still pays exactly once.

    `side="other"` and not `"any"`: the circle is centred on the target and
    `"any"` would count the target itself, so the comparison would never
    be true. `"other"` is the pool with the centre left out, which makes
    `== [me]` the printed "you are the only creature adjacent to it".

    The rapier is asked by ref rather than as the light-blade group, for
    the module docstring's reason -- the dagger every rogue starts with is
    a light blade and is not a rapier.
    """
    me = c.me

    def also(ev: Hit) -> None:
        if ev.attacker != me or not _holding_ref(c, *_RAPIER):
            return
        if c.within(1, of=ev.target, side="other") != [me]:
            return
        pay_extra(c, _SNEAK, c.sneak_damage(), on=ev.target, per_turn=True, hit=ev)

    c.watch(Hit, also, until=When.ENCOUNTER, on=me, label=c.ref)


# -- one weapon group standing in for another -------------------------------


def _counts_as(
    ref: str,
    what: str,
    *,
    waives: tuple[tuple[str, str], ...] = (),
    wants: tuple[str, ...] = (),
) -> None:
    """A feat whose whole benefit is one weapon standing in for another.

    `waives` is `(holding, satisfies)` pairs, matched the way a printed
    Requirement is -- by group, category, property or printed slug -- so a
    card naming a group waives it for every weapon in that group and a card
    naming one weapon waives it for that one.
    """

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF, todo=wants or ())
    def feat(c: Cast) -> None:
        for holding, satisfies in waives:
            c.counts_as(satisfies, holding=holding)

    feat.__name__ = ref
    feat.__doc__ = what


# **These two have a body and the helper above cannot give them one.** Both
# print the swap *and* its price -- a die off the class's extra damage while the
# stand-in weapon is in hand -- and the price is writable now that
# `strikers.extra_damage` asks `c.dice_for` for its die. So they are written out
# rather than passed through `_counts_as`, which exists for the rows whose whole
# benefit is the swap.


def _price(c: Cast, groups: tuple[str, ...]) -> None:
    """A die off the class's extra damage while one of those is in hand.

    The feature prints 2d6 at every level this build imports, so one die fewer
    is 1d6 outright. The gate asks the board what is held at the moment of the
    hit rather than at arming, because a rogue draws and stows mid-fight and a
    flag set when the trait armed would still be saying "mace" afterwards.
    """
    c.change_dice(
        "cf:rogue-scoundrel-f4", "1d6", on=c.me,
        when=lambda ctx: any(c.wielding(g) for g in groups),
    )


@power("f821", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f821(c: Cast) -> None:
    """A mace where the rows ask for a light blade, at the cost of a die of
    the extra damage.

    The price is written. The swap is the dropped clause: `c.as_implement`
    rewrites a weapon's group outright, and the general form -- count as a
    light blade *for these rows only* -- has no verb. `rogue.py`'s f799 named
    it first.

    Both halves are written now. The swap is keyed on the **group**, which
    is `mace` for a mace and for a club both, and the price is a die off the
    class's extra damage while one is in hand."""
    c.counts_as("light blade", holding="mace")
    _price(c, ("mace",))


@power("f825", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f825(c: Cast) -> None:
    """An axe, a hammer or a pick where the rows ask for a light blade, at the
    cost of a die of the extra damage.

    `f821` with three groups instead of one, and both halves written. "With
    one hand" is on the card and is not expressed: the waiver is matched by
    one word, so a two-handed axe is let through as well."""
    for group in ("axe", "hammer", "pick"):
        c.counts_as("light blade", holding=group)
    _price(c, ("axe", "hammer", "pick"))


_counts_as(
    "f2078",
    """A one-handed heavy blade where the rows ask for a light blade, the
    extra damage included. The proficiency half is a column and not a body.

    Keyed on the **group**, so every heavy blade answers. "One-handed" and
    "military" narrow it on the card and are not expressed: the waiver is
    matched by one word, so a two-handed heavy blade is let through too.
    Named rather than left silent.
    """,
    waives=(("heavy blade", "light blade"),),
)
_counts_as(
    "f2437",
    """A hammer where the rows ask for a light blade.

    Keyed on the group rather than on the two printed weapons, which is
    both shorter and more correct here: the card names a warhammer and a
    throwing hammer, and **the throwing hammer has no row in the weapon
    table at all** -- the group covers it anyway.
    """,
    waives=(("hammer", "light blade"),),
)
_counts_as(
    "f2471",
    """A bow where the rows ask for a crossbow. The extra damage already
    takes a bow -- `strikers._SNEAK_GROUPS` has it -- so what this adds is
    the rogue powers.""",
    waives=(("bow", "crossbow"),),
)
_counts_as(
    "f2895",
    """A shortbow where the rows ask for a crossbow. The proficiency half
    is a column.

    By slug, not by group: `f2471` is the card that waives every bow, and
    this one names the short one only.
    """,
    waives=(("shortbow", "crossbow"),),
)


# -- the rest of the gaps, each named exactly -------------------------------


def _shooter_in_the_second_hand(c: Cast, ref: str) -> bool:
    """Is that shooter in the hand the main weapon is not in?

    **`Gear.off` cannot answer and the grip can.** The slot is `melee[1]`
    and `Gear.melee` drops anything with a range, so a shooter is never in
    it -- but "in your off hand" is a statement about *hands*, and a
    creature holding this weapon as well as a one-handed melee weapon has
    one in each. `general_g.f933` and `general_s._ranged_while_armed` ask
    the same question of the same weapon the same way, which is what makes
    this the established spelling here rather than a new one.

    The one-handed test is what the siblings leave out and it is the half
    that makes this exact: both hands are on a two-handed weapon, so there
    is no off hand for anything to be in. `Gear.wield` stows the rest when
    a two-hander is taken up, so in play the arrangement cannot arise --
    but a board assembled by hand can hold both, and this row would
    otherwise fire on it.
    """
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return False
    return (any(w.ref == ref for w in gear.held)
            and any(not w.two_handed for w in gear.melee))


@power("f826", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f826(c: Cast) -> None:
    """A hand crossbow held in the off hand and reloaded one-handed.

    **`c.reload()` is off this row's marker list, and it was never the
    blocker.** A reload is a cost the engine charges now (#725) -- but only
    for the three weapons printing `load minor`, and a hand crossbow
    prints `load free`. So there is no reload to cheapen here and never
    was: the one-handed reload this card mentions costs nothing by the
    printed rule, which is why the rule bothers to say it.

    **The free shot is written, and `todo=` was overstating the hold.**
    That marker said the shot had "two unaskable halves: which weapon is in
    the off hand, and whether it is loaded", and neither survives being
    looked at:

    * *Loaded* is not a question for this weapon at all.
      `ammunition.spend_load` records only a weapon `query.needs_loading`
      is true of -- the three printing `load minor` -- so `w3627` never
      enters `Gear.unloaded` and is loaded in every fight by the printed
      rule. A test for it could not come back False, so there is none:
      the argument is here instead.
    * *Which hand* is answered by `_shooter_in_the_second_hand` above, off
      the grip rather than off the slot, which is how three sibling rows
      already ask it.

    So what is left for the marker is the **first printed clause**, and it
    is a real `Gear` change rather than a reading of one: treating this
    weapon as an off-hand weapon is what would put it in `Gear.off` and
    make `Gear.two_weapon` true of a character carrying it, which is what
    every other two-weapon row in the tree reads.

    **That change is made and this row makes it.** `c.as_off_hand` adds
    the ref to `Gear.counts_as_off`, which `off` and `two_weapon` read
    and **nothing else** does -- `melee` stays "what can be swung at
    somebody", because a hand crossbow cannot be and admitting it there
    would hand every melee row a weapon nobody can hit with.

    So `Gear.off(ranged=)` is spent: the slot does not learn about
    ranges, it learns about one named weapon.

    `c.basic(ranged=True)` picks the shot up off `Powers.ranged`, and
    `Power.can_branch` asks for `gear.ranged` -- the **first** held weapon
    that can be fired, so "with that weapon" is exact only while this is
    the one shooter in hand. A second one in the other hand and the swing
    **That last half is written now**, and the note above is kept because
    it names the door: the shot is `c.basic(ranged=True, with_="w3627")`,
    so it comes from the hand crossbow rather than from whichever weapon
    `Gear.ranged` happens to answer. `f977` is the precedent.

    `Gear.off(ranged=)` -- the symbol this row carried -- is the wrong
    door and the helper above says why: `Gear.melee` drops anything with
    a range, so the off-hand **slot** can never hold a shooter. Naming
    the weapon needs no slot.
    `c.within(10, ...)` is
    the printed range of the ranged basic attack, so a creature further off
    is not a legal target and offering it would be a menu entry nobody can
    take. The same shape, and the same reasoning, as `f977`'s traded throw
    inside `p992`.

    Inert on a dealt board until `chargen` carries `w3627`, which is the
    module docstring's rule for the weapons the catalogue has not got: the
    gate asks the ref, which is exact, rather than a group that would pay
    the clause out on a weapon the card never named."""
    c.as_off_hand("w3627", on=c.me, until=When.ENCOUNTER)

    def crit(ev: Any) -> None:
        if getattr(ev, "attacker", None) != c.me:
            return
        if not getattr(ev, "critical", False):
            return
        if not _shooter_in_the_second_hand(c, "w3627"):
            return
        far = c.within(10, side="enemy")
        if not far:
            return
        if not c.may("fire the off-hand weapon as a free action"):
            return
        who = c.choose(far, f"{c.ref}: who to shoot")
        if who is not None:
            # **Named, so the shot comes from the hand crossbow and not
            # from whatever `Gear.ranged` happens to answer.** That was
            # the last of this row's marker and its own note already
            # pointed here: *"naming the weapon is `f977`'s
            # `c.basic(with_=)`"*.
            #
            # `Gear.off(ranged=)` is what the marker named and is the
            # wrong door: `Gear.melee` drops anything with a range, so
            # the off-hand SLOT can never hold a shooter -- which is
            # exactly why `_shooter_in_the_second_hand` asks about the
            # grip instead. Naming the weapon needs no slot at all.
            c.basic(ranged=True, on=who, with_="w3627")

    c.watch(Hit, crit, until=When.ENCOUNTER, on=c.me,
            label=f"{c.ref} on a critical", waits=True)


@power("f2073", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2073(c: Cast) -> None:
    """A light shield's bonus to defences rises to +2, which is +1 more.

    Both halves are answerable now: `Gear.shield` says *which* shield and
    `c.shield_bonus()` what it is worth. Gated on the light one, because a
    heavy shield already grants 2 and the card raises only the light.

    `kind="shield"` so it reads as the same bonus getting larger rather
    than a second one stacking on top.
    """
    if c.shield_bonus() != 1:
        return
    c.bonus(AC, 1, on=c.me, until=When.ENCOUNTER, kind="shield")
    c.bonus(REF, 1, on=c.me, until=When.ENCOUNTER, kind="shield")


@power("f2074", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2074(c: Cast) -> None:
    """Adds one to a power bonus to defences while a light shield is
    carried.

    **Written.** Which shield it is was already askable --
    `c.shield_bonus() == 1` is the light one -- and the half that was
    missing is now `c.raise_defence_bonus()`: a bonus being laid
    announces nothing, so the raise is read inside `c.bonus` at the
    moment one is laid rather than from an event. `#1503`.

    All four narrowings this card prints go in the gate, and all four are
    in the context the verb hands it:

    * a **rogue** power -- `Power.cls == "rogue"`, which is the printed
      class ref read as the slug the header carries;
    * a **power** bonus, which is the word the granting card prints
      before "bonus" and is `ctx["kind"]`;
    * **to you**, so a rogue power of this character's that buffs an
      ally's defence is not this feat;
    * and the shield, asked **in the gate** rather than at arming,
      because a shield can change hands mid-fight and a trait is armed
      once.

    `>= 1` and not `== 1` would be wrong here: `c.shield_bonus()` returns
    the printed figure, 1 for a light shield and 2 for a heavy one, so
    the equality is what "light shield" says.

    The sibling limit from the verb's note applies and does not bite: a
    raise does not reach a bonus already standing, and this is a trait
    armed before any power has granted anything."""
    def mine(ctx: dict[str, Any]) -> bool:
        p = get(str(ctx.get("power") or ""))
        return (
            p is not None
            and p.cls == "rogue"
            and ctx.get("kind") == "power"
            and ctx.get("on") == c.me
            and c.shield_bonus() == 1
        )

    c.raise_defence_bonus(1, when=mine, on=c.me, until=When.ENCOUNTER)


@power("f2405", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2405(c: Cast) -> None:
    """Slings gain the high crit property, and print a better proficiency
    bonus. Both halves are written.

    **"Any way to rewrite the weapon a character is holding" exists**, and
    the premise under that note -- `Weapon` being "read off the item rather
    than off the wielder" -- stopped holding when `Gear.weapons` started
    carrying `replace(w)` copies. `c.gains_property` is the writer and
    `_high_crit` is the reader. #676.

    **The proficiency half is a set and not a bonus**, which is the whole
    reason it waited for a writer rather than being spelled with
    `c.bonus`. The card says "treat slings as having a +3 proficiency
    bonus"; `w3628` prints **2**, and the held weapon's printed figure is
    already added to every swing. Measured again on `w3612`, forcing a
    natural 10: proficiency 0/2/3/5 gives totals 17/19/20/22, one point of
    attack per point. So `c.bonus("attack", 3, kind="proficiency")` would
    pay 3 on top of the 2 already there -- too generous rather than inert,
    which is the kind nothing notices. `c.weapon_proficiency` sets it.

    The old note here pointed at `cast.py:1748` for the reader. That line
    is in the middle of an unrelated docstring now; the measurement above
    is what establishes the reader, and it is the honest form of the
    claim.

    `f3784` lays a flat +2 for unarmed and is right, because unarmed prints
    0: there the delta and the printed figure coincide, which is why it
    does not settle this case."""
    c.gains_property("high crit", group="sling", on=c.me)
    c.weapon_proficiency(3, group="sling", on=c.me)


@power("f2429", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2429(c: Cast) -> None:
    """One square off the distance `cf:rogue-scoundrel-f1s2` asks a move to
    cover: *"at least 2 squares away from your starting position instead
    of 3"*.

    **The sibling is written now, which is what this was waiting for.**
    The old note said that row *"has an empty body"* and that marking a
    symbol here would report the feat ready one step early -- *"the
    feature has to be written before there is a 3 to take a square off"*.
    That was the right call and `todo.py` is what said the wait was over:
    it reds when a wanted symbol arrives, and the symbol here was the
    sibling's own ref.

    **`c.extend_move` is not the mechanism, and the old note's other
    candidate was closer than it looked.** That verb is "make a named row
    move you *further*", keyed by ref and read through `c.squares_for` --
    the right shape for a card that lengthens a power's own movement. This
    card changes a **precondition** on a different row's benefit, not a
    distance anything is moved, so it goes where that precondition is
    read: `actions.HIDE_DISPLACEMENT`, which
    `c.hides_with_cover(after_moving=)` consults live for exactly this.

    Stored as the reduction rather than the requirement, which is that
    key's own note: `Mods.total` sums, so two sources naming the
    requirement would ask for *more* distance. One square, because the
    card prints 3 to 2.
    """
    from combat_engine.engine.actions import HIDE_DISPLACEMENT

    c.bonus(HIDE_DISPLACEMENT, 1, on=c.me, until=When.ENCOUNTER)


@power("f2459", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2459(c: Cast) -> None:
    """Every shift is a square longer, at the price of combat advantage.

    **The word that was missing was "if".** The card reads "you *can* shift
    1 additional square. **If you do so**, you grant combat advantage until
    the start of your next turn." `c.extend_every` adds to the shift's
    *budget* and `World.decide` need not spend it, so whether the clause was
    taken was not observable -- and laying the +1 alone would have made this
    feat strictly better than the one on the page. That is why it kept
    `todo=` rather than taking `dropped=`: the missing clause was a **cost**,
    and a row that plays with its cost missing is not incomplete, it is
    wrong.

    `Moved.stretched_` is that observation -- how many squares beyond the
    printed distance were actually **spent**, as a plain attribute the way
    `kind_` rides, for the reason `kind_` is one: a field would reach the
    wire and every replay fixture, and this is not a change in how a fight
    resolves. #572.

    So the cost is charged on the move and not on the grant, which is what
    the card says: shift your printed distance and nothing happens; take the
    extra square and the advantage falls due. `kind_` is checked as well as
    `stretched_`, because a *walk* lengthened by something else is not this
    clause -- the card says "whenever you shift".

    `When.SONT` is "until the start of your next turn", printed.

    `AT_WILL`: the card prints no limit, and an `ENCOUNTER` triggered trait
    is spent by its first firing -- the correction `lint.py` made to `f807`
    and to `f2257`.
    """
    c.extend_every("shift", 1, until=When.ENCOUNTER)

    def paid(ev: Any) -> None:
        if getattr(ev, "actor", None) != c.me:
            return
        if getattr(ev, "kind_", "") != "shift":
            return
        if getattr(ev, "stretched_", 0) <= 0:
            return
        # **`to="enemies"`, and the default would have been wrong.**
        # `grants_advantage(on=X)` means *X grants it*, and `to=` names who
        # gains -- defaulting to `"me"`, the caster. On a row the caster
        # casts on itself that reads as "I grant combat advantage to
        # myself", which is nothing. The card says the square is paid for
        # with advantage to everyone swinging at me.
        c.grants_advantage(on=c.me, to="enemies", until=When.SONT)

    c.watch(Moved, paid, until=When.ENCOUNTER, on=c.me, label=c.ref)


@power("f2468", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1217 during your turn",
       on=Trigger(PowerUsed, used_one_of("p1217"), "you use p1217"))
def f2468(c: Cast) -> None:
    """Two rolls and the higher on every Stealth check for the rest of the
    turn, bought by using `p1217`.

    **"A different and worse bargain" was an argument and not a
    measurement, and it was wrong.** `c.reroll_check(keep="best")` rolls a
    second d20 and keeps `max(old, fresh)`, which is the same distribution
    as throwing two at once; `general_i.f1376b` settles the family in
    those words for the identical printed sentence.

    **A watch, not a modifier**, because the clause is about *how* a later
    roll is made rather than what it adds, and those rolls have not
    happened yet. `ev=` is required and is the whole reason the verb takes
    it: a handler closes over this row's `Cast`, whose `trigger` is the
    `PowerUsed` that armed the watch and not the check being watched.

    The default `Window.AFTER` is right -- `skills.check` totals inside its
    resolve callback, so a row answering afterwards still decides what the
    check came to.

    `When.EOT` is the printed "before the end of your turn" and every check
    inside it, so no `once=`.

    `AT_WILL`: the card prints no limit, and a triggered `action=NONE` row
    declared `ENCOUNTER` is spent on its first firing -- the correction
    `lint.py` made to `f1661` in this file.
    """
    def twice(ev: Any) -> None:
        if getattr(ev, "actor", None) != c.me:
            return
        if getattr(ev, "skill", "") != "stealth":
            return
        if c.may("roll twice and use the higher result"):
            c.reroll_check(keep="best", ev=ev)

    c.watch(SkillCheck, twice, on=c.me, until=When.EOT, label=c.ref)


def _made_to_feint(ctx: dict[str, Any]) -> bool:
    """Is the check being totalled one made to feint?

    `skills.modifier` puts `purpose` into the context it hands
    `Mods.total` -- line 149, `#1111` -- and the comment there says what
    the key is for: a *standing* bonus narrowed to what a check is for,
    where before only a row watching a resolved check could ask.
    Measured, on `audit.board("f2890", 1)`: the Bluff modifier reads 0
    plain, 0 for another purpose, and 2 for the feint.

    **Named rather than written inline, and that is worth a line here.**
    `lint._unknown_context_keys` reads `ctx.get` literals *inside* the
    `c.bonus(...)` call and checks them against keys it derives from the
    engine; its sweep walks `ast.Assign` only, and `skills.modifier`'s
    context is an **annotated** assignment, so every key unique to that
    dict is invisible to it and `purpose` is the only one. The inline
    spelling therefore reports a structural fault on a gate that works.
    The gate is not the thing to drop -- without it the +2 applies to
    every Bluff check in the game -- and the one-line fix belongs in
    `scripts/lint.py`, which an authoring agent may not touch. Said here
    so the next reader finds the instrument rather than the row.
    """
    return ctx.get("purpose") == FEINT_PURPOSE


@power("f2890", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f2890(c: Cast) -> None:
    """Feinting with Bluff, and a bigger payout against whoever fell for it.

    **Written, and the marker was stale.** It read `c.feint()` on the note
    that "there is none in the action menu -- neither a check to put the +2
    on nor a success to trigger the rest". `actions._feinting` offers one
    now: a standard action against an adjacent enemy, once per encounter,
    Bluff against that enemy's **passive** Insight. `general_d.f946` is the
    sibling already written off the same event, and `_my_feint_landed`
    there is the predicate this row's own gate repeats.

    The +2 is a **standing** bonus rather than a watcher, because it is read
    while the check is being totalled rather than afterwards:
    `skills.modifier` puts `purpose` into the context it hands `Mods.total`,
    so `FEINT_PURPOSE` is the printed "made to feint". Without that key the
    bonus would apply to every Bluff check in the game, which is the shape
    that comment in `skills.py` was written about. Untyped, because the card
    prints no type word in front of "bonus".

    **The payout is `c.change_dice` and not `c.bonus(f"{_SNEAK} damage", 0,
    dice="1d6")`**, which is what this note used to propose and which would
    have been wider than the card. `strikers.pay_extra` asks
    `c.dice_for(label, dice, {"target": on})` for its dice and
    `c.total(f"{label} damage")` for its modifier -- and the **second call
    passes no context at all**, so a `when=` gate on the modifier half is
    silently false and an ungated one would pay against every creature. The
    dice half is the only one the victim can be named in, and the card names
    one ("to that enemy").

    `"3d6"` written out, exactly as `_price` above writes `"1d6"`: the
    feature rolls 2d6 at every level this build imports, so one die more is
    3d6 outright. Another of the rows #281 has to revisit at 11th, where the
    feature's own count goes up.

    A trait carrying a watch rather than a declared trigger, because the row
    holds a standing modifier as well -- declared `on=` and the +2 would
    never be laid. `When.EONT` is the printed "until the end of your next
    turn"."""
    c.bonus("skill:bluff", 2, on=c.me, until=When.ENCOUNTER,
            when=_made_to_feint)

    def fooled(ev: Any) -> None:
        if (
            getattr(ev, "actor", None) != c.me
            or getattr(ev, "skill", "") != "bluff"
            or not getattr(ev, "success", False)
            or getattr(ev, "purpose", "") != FEINT_PURPOSE
        ):
            return
        victim = getattr(ev, "target", None)
        if victim is None:
            return
        c.change_dice(
            _SNEAK, "3d6", on=c.me, until=When.EONT,
            when=lambda ctx: ctx.get("target") == victim,
        )

    c.watch(SkillCheck, fooled, until=When.ENCOUNTER, on=c.me, label=c.ref)
