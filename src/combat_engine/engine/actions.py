"""Everything a creature could legally do right now, as concrete choices.

Two callers need exactly this list and must never disagree about it: the
interface, which draws it, and a policy, which picks from it. So it is
computed once, here, and both read the same answer. A policy that could
choose something the interface would not offer is a policy that cheats.

An `Action` is fully determined -- power, targets, destination square, all of
it. Nothing is left to be resolved later, which is what lets a policy be
scored on the choice it actually made.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .components import (
    Budget,
    Build,
    Health,
    Mod,
    Mods,
    Position,
    Powers,
    Side,
    Stats,
    Trap,
    Undying,
)
from .dsl import (
    _stretched,
    affordable,
    aim_points,
    arms_for,
    candidates,
    get,
    pick_targets,
    reach_of,
    usable,
)
from .dsl import target_of as _target_of
from .durations import When
from .grid import Door, Square, distance, spread
from .query import (
    action_barred,
    alive,
    can_act,
    distance_between,
    enemies,
    hand_for_a_grab,
    is_,
    mind,
    quarry,
    team,
)
from .resolve import _mods
from .types import Ability, ActionType, Condition, Cover, Relation, Usage

if TYPE_CHECKING:
    from collections.abc import Callable

    from .ecs import World
    from .turns import Encounter


#: What running costs the runner on every attack roll until the start of
#: its next turn. The printed action is three things -- speed + 2, this,
#: and granting combat advantage -- and for a long time only the third was
#: here, so running was cheaper in this engine than on the page and the AI
#: policy was scoring it that way.
#:
#: A constant because two rows change it and neither should have to know
#: the number: `c.run_penalty(2)` says the replacement and the arithmetic
#: from 5 happens here. The rule gives no higher figure at any tier, so
#: unlike the high-crit dice this needs no level band. #669.
RUN_PENALTY = 5


@dataclass(frozen=True)
class Action:
    #: power | move | jump | run | shift | charge | stand | escape | second_wind |
    #: total_defence | coup_de_grace |
    #: bull_rush | grab | aid_attack | aid_defence |
    #: sustain | move_zone | drop | wield | item | instinctive | command |
    #: terrain | end
    kind: str
    cost: ActionType
    ref: str = ""
    targets: tuple[int, ...] = ()
    dest: Square | None = None
    origin: Square | None = None
    #: **The squares the power comes out of, when that is not the actor.**
    #: `#1127`. A terrain feature's printed area is centred on the feature,
    #: and `origin` cannot say that -- it is the *aim point*, and
    #: `area_of` builds a close blast from the actor's squares whatever it
    #: holds. Empty means the actor, which is every action but a terrain
    #: one.
    source: frozenset[Square] = frozenset()
    #: Which half of a two-branch range line this option uses. 0 for
    #: everything that prints one range, which is almost everything.
    branch: int = 0
    #: How many power points this option spends to augment the row. 0 for
    #: everything that prints no Augment line, which is almost everything.
    #:
    #: An augment that rewrites the header -- a close burst where the base
    #: is a melee swing -- is a different set of targets, so it cannot be
    #: a decision the body takes afterwards. It is its own entry here, the
    #: same way each half of a "Melee or Ranged" line is, which is what
    #: makes both reachable by clicking and both weighable by a policy.
    augment: int = 0
    #: Which registered clause substitution this option uses. 0 is the card
    #: as printed, and is always offered -- a feat saying "you can X instead
    #: of Y" does not take Y away.
    #:
    #: The third discriminator beside `branch` and `augment`, and here for
    #: the reason given above them: a substitution has to be reachable by
    #: clicking and weighable by a policy, and a question asked halfway
    #: through the body is neither. `Powers.pre_empts` holds the clauses and
    #: `c.instead_of` is what reads this.
    variant: int = 0
    #: The ref of the held weapon a ranged attack is made with, when more than one
    #: could make it: one entry for each. `""` is no choice, which is nearly every
    #: action. #2160.
    weapon: str = ""
    #: What this acts on, when that is not the actor and not a square: a live
    #: effect for `sustain`, and later a conjuration to walk or command.
    #:
    #: Everything here used to be a thing the actor did to a target or a
    #: square, so "spend a minor to sustain e17" had no shape. Kept as a bare
    #: int rather than a union because the `kind` already says which of the
    #: two it is, and an Action is read far more often than it is built.
    subject: int | None = None
    #: Only for a rejected option: why the interface should grey it out.
    blocked: str = ""
    path: tuple[Square, ...] = field(default=(), repr=False)
    #: The side of a square a door hangs on, when it fills none. #2416.
    side: tuple[Square, Square] | None = None

    @property
    def available(self) -> bool:
        return not self.blocked

    def __str__(self) -> str:
        bits = [self.kind]
        if self.ref:
            bits.append(self.ref)
        if self.targets:
            bits.append("-> " + ",".join(str(t) for t in self.targets))
        if self.subject is not None:
            bits.append(f"on e{self.subject}")
        if self.dest:
            bits.append(f"@{self.dest}")
        if self.augment:
            bits.append(f"+{self.augment}pp")
        if self.variant:
            bits.append(f"instead#{self.variant}")
        if self.weapon:
            bits.append(f"with {self.weapon}")
        if self.blocked:
            bits.append(f"({self.blocked})")
        return " ".join(bits)


def legal(
    world: World, encounter: Encounter, actor: int, *, include_blocked: bool = False
) -> list[Action]:
    """Every action `actor` may take. Deterministic order.

    With `include_blocked`, unusable powers come back carrying the reason, so
    the interface can grey a card and say why rather than hiding it.
    """
    out: list[Action] = []
    if not can_act(world, actor):
        return [*_coming_back(world, encounter, actor),
                Action(kind="end", cost=ActionType.NONE)]

    out.extend(_powers(world, encounter, actor, include_blocked))
    out.extend(_recasts(world, encounter, actor))
    out.extend(_instinctives(world, encounter, actor))
    out.extend(_commands(world, encounter, actor))
    out.extend(_movement(world, encounter, actor))
    out.extend(_teleports(world, encounter, actor))
    out.extend(_charges(world, encounter, actor))
    out.extend(_recovery(world, encounter, actor))
    out.extend(_trading(world, encounter, actor))
    out.extend(_mounting(world, encounter, actor))
    out.extend(_picking(world, encounter, actor))
    out.extend(_doors(world, encounter, actor))
    out.extend(_releasing(world, encounter, actor))
    out.extend(_sustaining(world, encounter, actor))
    out.extend(_dropping(world, encounter, actor))
    out.extend(_wielding(world, encounter, actor))
    out.extend(_letting_go(world, encounter, actor))
    out.extend(_strapping(world, encounter, actor))
    out.extend(_sheathing(world, encounter, actor))
    out.extend(_loading(world, encounter, actor))
    out.extend(_picking_up(world, encounter, actor))
    out.extend(_terrain(world, encounter, actor))
    out.extend(_spending(world, encounter, actor))
    out.extend(_action_points(world, encounter, actor))
    out.extend(_manoeuvres(world, encounter, actor))
    out.extend(_drags(world, encounter, actor))
    out.extend(_stabilising(world, encounter, actor))
    out.extend(_first_aid(world, encounter, actor))
    out.extend(_burning(world, encounter, actor))
    out.extend(_ally_unlocks(world, encounter, actor))
    out.extend(_cowing(world, encounter, actor))
    out.extend(_hiding(world, encounter, actor))
    out.extend(_searching(world, encounter, actor))
    out.extend(_spotting(world, encounter, actor))
    out.extend(_disabling(world, encounter, actor))
    out.extend(_readying(world, encounter, actor))
    out.extend(_feinting(world, encounter, actor))
    out.extend(_diverting(world, encounter, actor))
    out.extend(_touching(world, encounter, actor))
    out.extend(_sending(world, encounter, actor))
    out.extend(_delaying(world, encounter, actor))
    out.append(Action(kind="end", cost=ActionType.NONE))
    # **An allowance keeps only the costs it names.** `query.can_act`
    # answers True for a creature holding `Powers.acts_despite`, which is
    # the only way this menu gets built at all -- so the restriction is
    # applied here, after everything has offered what it would. A free
    # action stays available because every printed allowance is "you may
    # take a <cost> action", which does not take away what costs nothing;
    # `end` is kept for the same reason and because a turn must be able
    # to finish. `#1473`.
    # **Only while something is imposing `cannot_act`.** The allowance is
    # a cap, and every content caller lays it unconditionally for the
    # encounter -- so applying it whenever the set is non-empty caged two
    # brute stat blocks (six of seven rows refused, both printed attacks
    # among them) and capped a character wearing one head item to minor
    # actions. `query.action_barred` is the condition, lifted out of
    # `can_act` so the three readers cannot disagree. `#1686`.
    # **The condition key is not read here either**, for `dsl.usable`'s
    # reason: a non-matching key makes `query.can_act` refuse, and this
    # function returns a bare `end` before it offers anything in that
    # case. So the test would be unreachable. `#1676`.
    allowed = world.get(actor, Powers)
    if (allowed is not None and allowed.acts_despite
            and action_barred(world, actor)):
        keep = set(allowed.acts_despite) | {ActionType.NONE, ActionType.FREE}
        out = [a for a in out if a.cost in keep]
    # **A whitelist by identity**, where the line above is one by cost.
    # `i3560p1` allows exactly two things -- the second wind and the
    # minor that ends the form -- and a bar per cost cannot leave one
    # minor action open and close the rest. See `Powers.only_actions`.
    #
    # Matched on the kind OR the ref, so `"statue"` passes the `drop`
    # entry that ends that one hold and not the `drop` entries for every
    # other hold the creature carries. The same NONE/FREE exemption as
    # above, which is also what keeps `kind="end"` available. #1529.
    if allowed is not None and allowed.only_actions:
        words = allowed.only_actions
        out = [
            a for a in out
            if a.cost in (ActionType.NONE, ActionType.FREE)
            or a.kind in words or (a.ref and a.ref in words)
        ]
    if (master := mind(world, actor)) != actor:
        out = _bidden(world, encounter, actor, master, out)
    return out


#: What a creature can't be made to do: what comes once a fight or once a day, and what
#: is a choice about its turn and no action. #2587.
_NOT_AT_WILL = frozenset({
    "action_point", "second_wind", "use_second_wind", "surge_for_points", "delay", "ready"})


def _bidden(world: World, encounter: Encounter, actor: int, master: int,
            menu: list[Action]) -> list[Action]:
    """*"The dominator chooses a single action ... The only powers and other game features
    that the dominator can make the creature use are ones that can be used at will."* #2587.

    A free action counts as the one. A dominator who is out cold chooses nothing.
    """
    from .query import conscious

    if not (encounter.can_spend(actor, ActionType.MINOR) and conscious(world, master)):
        return [a for a in menu if a.kind == "end"]
    return [a for a in menu if a.kind not in _NOT_AT_WILL and not a.augment and (
        (row := get(a.ref)) is None or row.usage is Usage.AT_WILL)]


def _powers(world: World, encounter: Encounter, actor: int, include_blocked: bool) -> list[Action]:
    known = world.get(actor, Powers)
    if known is None:
        return []
    out: list[Action] = []
    for ref in known.all:
        p = get(ref)
        if p is None:
            continue
        if p.action is ActionType.NONE:
            continue  # a trait; armed at the start of the fight, never chosen
        if (p.trigger or p.triggers) and not p.also_chosen:
            # **A printed Trigger means the row is not yours to choose.**
            # It is offered by `engine/triggers.py`, when the thing it names
            # happens, and never from the list of what a creature may do on
            # its turn. This used to refuse only the rows whose Trigger was
            # prose with no `on=` -- a condition nothing can check is not a
            # condition -- and a free at-will of that shape was taken every
            # iteration of `take_turn`: one brute cast the same row 22 times
            # in a fight, walking itself across the map a square at a time,
            # and only the turn cap stopped it.
            #
            # Which left the fix exactly half done. Writing the `on=` that
            # makes such a row work took it straight back out of this branch
            # and into the offered list, so the same brute did the same 22
            # shifts the moment its trigger was declared -- now with a
            # working trigger as well. The Trigger line is what disqualifies
            # it, not the absence of a machine-readable one.
            #
            # **Unless the row prints BOTH**, which `Power.also_chosen`
            # says and exactly one row does: `p16654` is an ordinary Daily
            # standard action whose *Special* line adds a second door --
            # "if it has not been used for the day, this power
            # automatically triggers when you die". For that row the
            # Trigger line does not replace the action line, so refusing
            # it here would take away the printed standard action. #1320.
            continue
        if p.out_of_combat:
            # Declared on rows that light a torch or mend a cloak. The field
            # existed and only `audit.py` read it, so the four wizard
            # cantrips were offered as combat actions like anything else --
            # and got taken, because a policy picks from what it is given.
            continue
        ok, why = usable(world, actor, p)
        if not ok and p.augments:
            # An augment can reach where the base card cannot -- a close
            # burst over a melee swing, one more square of reach -- so a
            # row refused at its printed form may still have a form that
            # lands. Asking only the base hid every one of those.
            ok = any(
                usable(world, actor, p, augment=n)[0]
                for n in affordable(world, actor, p)
                if n
            )
        # **Any branch it can pay for**, not the base line's cost. A card
        # printing two action costs -- `m1171a1`'s "standard or opportunity
        # action" -- is usable when either is affordable, and asking only
        # `p.action` refused the whole row on a turn when the alternative
        # was the affordable one.
        if not any(
            encounter.can_spend(actor, p.action_of(b)) for b in p.branches
        ):
            ok, why = False, ("You get one action in a surprise round"
                              if encounter.surprise_round else "no action left")
        if not ok:
            if include_blocked:
                out.append(Action(kind="power", cost=p.action, ref=ref, blocked=why))
            continue
        out.extend(_aimings(world, actor, ref))
    return out





def _delaying(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Waiting for a better moment. Offered only before anything else.

    "This option must be taken before any other actions in a turn", so
    the budget has to be untouched -- and a creature that has already
    swung cannot un-swing to go later. Delaying past somebody is a whole
    turn rather than a position, which is why the slot travels.
    """
    from .components import Budget

    budget = world.get(actor, Budget)
    if budget is None or world.turn != actor:
        return []
    if (budget.standard, budget.move, budget.minor) != (1, 1, 1):
        return []
    later = [
        e
        for e in encounter.order[encounter.index + 1:]
        if e != actor and alive(world, e)
    ]
    return [
        Action(kind="delay", cost=ActionType.NONE, subject=e, targets=(e,))
        for e in later
    ]

#: What a Heal check has to beat to stabilise a dying ally. **Static, not a
#: level band** -- read off the page rather than taken from the issue:
#: *"Make a DC 15 Heal check to stabilize an adjacent dying character."*
#: Camille's ruling on `#1023` gave the same figure and asked for it to be
#: checked; it is exact.
#:
#: `dc.py` scales with level because a skill challenge is pitched at the
#: party. This is not -- the page prints one number, and reading it off the
#: band would make saving a friend harder for a stronger party.
STABILISE_DC = 15

#: The other two uses of First Aid, read off the same printed block as
#: `STABILISE_DC` -- PHB Deluxe page 186, *Heal (Wisdom) / First Aid*,
#: which is one standard action with three bullets. Paraphrased rather
#: than quoted, because `leaks.py --modules` flagged the verbatim version
#: -- four lines of printed prose in a tracked file is the thing the one
#: rule forbids, and it was mine:
#:
#:     bullet two, DC 10 -- an adjacent character may spend its second
#:     wind without spending an action for it, and does NOT get the
#:     defence bonuses the second wind normally carries;
#:
#:     bullet three, DC 15 -- an adjacent ally either saves at once, or
#:     takes +2 to its save at the end of its next turn.
#:
#: Static numbers for `STABILISE_DC`'s reason: the page prints one figure
#: each, so reading them off `dc.py`'s band would make helping a friend
#: harder for a stronger party.
#:
#: **The withheld defence bonus is load-bearing rather than a detail.**
#: `f3710` prints *"when you succeed on a Heal check to grant second wind,
#: the subject gains the defense bonus that second wind normally grants"*
#: -- a card that has nothing to grant back unless the base use withholds
#: it. `c.second_wind(defences=False)` is how, and three rows waited on
#: this whole block: `f3710`, `f1390` and `i650x1`.
FIRST_AID_WIND_DC = 10
FIRST_AID_SAVE_DC = 15


def _stabilising(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """The Heal check that stops an adjacent dying ally's death saves. #1074.

    Nothing in the tree could stabilise anybody, so a character who went
    down simply ran out of death saving throws -- which `#1023` made
    visible by fielding a dying character dying instead of standing them
    up at zero.

    **Adjacent only**, which is the page's word and not an inference, and
    **not offered for an ally who is already stabilised** -- a second check
    on the same character buys nothing and would read as a useful option.

    One per turn falls out of the action economy rather than needing a
    counter of its own: it costs a standard action, and a turn has one.
    Camille's *"each character can only attempt to stabilize one ally per
    turn"* is therefore already true, and an action point buying a second
    standard is the printed economy rather than a hole in this.
    """
    from .query import allies as _friends

    out: list[Action] = []
    if not encounter.can_spend(actor, ActionType.STANDARD):
        return out
    for friend in _friends(world, actor):
        if friend == actor:
            continue
        if not is_(world, friend, Condition.DYING):
            continue
        if is_(world, friend, Condition.STABLE):
            continue
        if distance_between(world, actor, friend) > 1:
            continue
        out.append(Action(kind="stabilise", cost=ActionType.STANDARD,
                          targets=(friend,)))
    return out


def _first_aid(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """The two uses of First Aid besides stabilising. PHB Deluxe p186.

    `_stabilising` above is the third bullet of the same printed block and
    was written first, so this is deliberately shaped like it: a standard
    action, an **adjacent** ally, and the offer withheld when there is
    nothing for the check to achieve.

    * **Use Second Wind**, DC 10 -- offered only for an ally that could
      actually take one. The test is `_second_winding`'s own, minus the
      action economy: a `Build` (so a character), a surge left, and
      `second-wind` not already used. Offering it otherwise would put a
      standard action on the menu that buys nothing, which is the shape
      `_stabilising` refuses for an already-stable ally.
    * **Grant a Saving Throw**, DC 15 -- offered only when the ally has a
      save-ends effect on it. Without that test the action is always
      available and always useless, and `policy/` would be scoring a
      choice with no outcome.

    Both are the healer's standard action, so one per turn falls out of the
    economy rather than needing a counter, which is the argument
    `_stabilising` makes and it carries over unchanged.
    """
    from .query import allies as _friends

    out: list[Action] = []
    if not encounter.can_spend(actor, ActionType.STANDARD):
        return out
    for friend in _friends(world, actor):
        if friend == actor or distance_between(world, actor, friend) > 1:
            continue
        if not alive(world, friend):
            continue        # nothing here helps the dead. #2656
        health = world.get(friend, Health)
        known = world.get(friend, Powers)
        if (
            world.get(friend, Build) is not None
            and health is not None
            and health.surges > 0
            and known is not None
            and known.times("second-wind") == 0
        ):
            out.append(Action(kind="use_second_wind",
                              cost=ActionType.STANDARD, targets=(friend,)))
        if any(e.when is When.SAVE_ENDS for e in world.effects.of(friend)):
            out.append(Action(kind="grant_save",
                              cost=ActionType.STANDARD, targets=(friend,)))
    return out


def _burning(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Burn a fallen body that would get up again. No roll, and no power needed. #2690.

    House rule: without fire or acid a party could never end such a fight. Heroes only.
    """
    if world.get(actor, Build) is None or not encounter.can_spend(actor, ActionType.STANDARD):
        return []
    return [Action(kind="burn_body", cost=ActionType.STANDARD, targets=(body,))
            for body in enemies(world, actor) if can_burn(world, actor, body)]


def can_burn(world: World, actor: int, body: int) -> bool:
    mark = world.get(body, Undying)
    return (mark is not None and mark.burnable is not None and mark.burnable()
            and distance_between(world, actor, body) <= 1)


def _cowing(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """The Intimidate attempt that makes a bloodied enemy give up.

    **A skill use every character has, not a power.** Camille's call,
    2026-11-19:

    > *"make sure you build the intimidate to surrender thing as its own
    > functionality rather than just part of the power. It's something all
    > characters can do, the [x7_936] power just grants special timing"*
    (the ref is substituted into the quote; Camille named the theme)

    So the offer is here, beside `_stabilising` and `_hiding` -- the two
    other things anybody may do with an action and a skill -- and `p16005`
    grants only the *moment*, which is its own clause and not this one.

    **A standard action**, which is what the compendium prints for the
    skill. The DC is the target's Will and the refusals are the printed
    ones; both live in `Cast.surrender`, so the menu and the power ask the
    same question and cannot disagree about the answer.

    Offered only where it could do something: a bloodied enemy, not one
    already surrendered, and not one that has refused or been broken out
    of it this fight. Advertising an attempt that is certain to do nothing
    is the thing `_stabilising`'s own note refuses for the same reason.

    **No reach test**, deliberately: the printed skill names no range, and
    Intimidate is a thing you do to somebody who can hear you rather than
    somebody you can touch. `query.can_hear` is the narrowing if one is
    ever wanted; the card does not ask for it.
    """
    from .components import Mods
    from .query import bloodied as _bloodied
    from .query import enemies as _foes
    from .query import is_ as _is

    out: list[Action] = []
    if not encounter.can_spend(actor, ActionType.STANDARD):
        return out
    for foe in _foes(world, actor):
        if not _bloodied(world, foe):
            continue
        if _is(world, foe, Condition.SURRENDERED):
            continue
        refused = world.get(foe, Mods)
        if refused is not None and refused.items and refused.total(
                "no_surrender", {}) > 0:
            continue
        out.append(Action(kind="cow", cost=ActionType.STANDARD,
                          targets=(foe,)))
    return out


def _ally_unlocks(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """A check this creature can spend an action on to free an ally's row.

    *"As a standard action, an adjacent ally can make a DC 10 Heal check to
    allow you to use this power without spending an action yourself."* --
    `p11546`, and `Power.by_ally_check` is where the skill and the DC live.

    **Shaped on `_stabilising` above, which is the same kind of offer**: an
    adjacent ally spends its own action on a check aimed at somebody else.
    That is the pattern this reuses rather than inventing, and it is why
    the clause needed no `Cast` verb -- a body cannot reach it, because the
    body runs once the row has already been used and this is about who
    *pays* for using it.

    **Adjacent only**, which is the card's word. Offered only while the
    owner could actually use the row -- `usable` is asked -- so a spent
    daily or a creature with no surge left does not advertise a check that
    would do nothing.

    One offer per (ally, row), so a creature standing between two allies
    who both carry such a row is shown both.
    """
    from .dsl import get as _get
    from .dsl import usable as _usable
    from .query import allies as _friends

    out: list[Action] = []
    if not encounter.can_spend(actor, ActionType.STANDARD):
        return out
    for friend in _friends(world, actor):
        if friend == actor:
            continue
        if distance_between(world, actor, friend) > 1:
            continue
        known = world.get(friend, Powers)
        if known is None:
            continue
        for ref in known.all:
            p = _get(ref)
            if p is None or p.by_ally_check is None:
                continue
            if not _usable(world, friend, p)[0]:
                continue
            out.append(Action(kind="ally_check", cost=ActionType.STANDARD,
                              ref=ref, targets=(friend,)))
    return out


def _hiding(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Going unseen. A minor action, and only where you could be missed.

    Everything under this already existed -- `Relation.HIDDEN_FROM`,
    `Cast.hide`, `query.hidden_from`, `resolve.attack` breaking it for
    whoever swung, and a `skill:stealth` modifier read like any other.
    What did not exist was any way to *choose* it, so the only creatures
    that ever hid were the ones whose own rows hid them.

    **Becoming hidden takes superior cover or total concealment**, not any
    cover at all, and that is the degree this gated on:

    > ✦ **Becoming Hidden:** You can make a Stealth check against an enemy
    > only if you have **superior cover or total concealment** against the
    > enemy or if you're outside the enemy's line of sight.
    >
    > ✦ **Remaining Hidden:** [...] You don't need superior cover, total
    > concealment, or to stay outside line of sight to remain hidden.

    Ordinary cover is what keeps you hidden once you are; it is not what
    lets you become hidden. Reading "any cover" for both made every
    creature standing behind a low wall able to vanish as a minor action,
    which is the looser direction.

    Both degrees were already computed and neither was consulted:
    `query.cover_between` traces cover and returns a `Cover`, and
    `concealment_of` reads concealment off the creature and returns one
    too, where `Cover.SUPERIOR` **is** total concealment -- its own
    docstring says so (*"`SUPERIOR` is total concealment at -5, which is
    what `c.conceal(total=True)` sets"*). So this is a comparison that was
    a truthiness test, not a missing mechanism.

    **The third alternative -- "outside the enemy's line of sight" -- is
    not modelled separately, deliberately.** The engine has no
    line-of-sight reader distinct from cover: an enemy with no line to the
    actor is what `cover_between` already reports as superior, so the
    geometric case arrives through the first clause rather than being
    missed. `query.unseen_by` is the *invisibility* question and is
    already handled one line down by `hidden_from`. Said here because the
    printed clause has three limbs and this code has two.

    The rest of the Stealth update is implemented and faithful --
    `Cast._hide_checked` cites the printed reasoning for the passive
    opposition and the two movement penalties -- so this is a narrow gap in
    an updated subsystem, not a stale one. #997.
    """
    if not encounter.can_spend(actor, ActionType.MINOR):
        return []
    hideable = may_hide_from(world, actor)
    if not hideable:
        return []
    return [Action(kind="hide", cost=ActionType.MINOR, targets=tuple(hideable))]


def may_hide_from(
    world: World, actor: int, *, need: Cover | None = None, cover: bool = True,
    among: Iterable[int] | None = None,
) -> list[int]:
    """The enemies this creature has enough between it and them to hide from. #2671.

    Superior cover or total concealment, or what its own cards ask instead. `need` is a
    card that says how much this once, and `cover=False` one that asks for concealment
    alone. `among` asks about those, also where they can't see it already.

    Standing in the dark is concealment like any other.
    """
    from .query import (
        concealment_of,
        cover_between,
        enemies,
        hidden_from,
        light_concealment,
        squares,
    )
    from .resolve import _mods

    # **The degree is a creature's own, defaulting to the printed one.**
    # One card lowers it -- *"You can make a Stealth check to become hidden
    # if you have any concealment or any cover"* -- and the threshold was a
    # literal `Cover.SUPERIOR` here, so the clause had nowhere to go. The
    # row waiting on it named `c.hide(cover=)`, which is two layers up:
    # `Cast.hide` either lays the held state or defers to `_stealth_hide`
    # and neither consults a degree. This line is the only gate on
    # *becoming* hidden in the tree. #1250.
    #
    # Subtractive, which is `"stealth:moved"`'s idiom one function over:
    # `Mods.total` sums, so a key holding the required degree outright
    # would add two sources together and ask for *more* cover. What is
    # stored is how much less is needed, and `Cover` is an `IntEnum` whose
    # values are the attack penalties -- NONE 0, PARTIAL 2, SUPERIOR 5 --
    # so the arithmetic is in the printed grades rather than invented.
    #
    # **Floored at `PARTIAL`, deliberately.** The printed loosening reaches
    # "any cover", and no card prints "with no cover at all" -- a creature
    # standing in the open may not vanish. A row that did print that wants
    # its own clause, not a bigger number here.
    if need is None:
        blocked = max(int(Cover.PARTIAL),
                      Cover.SUPERIOR - _mods(world, actor, HIDE_COVER, {}))
        veiled = max(int(Cover.PARTIAL), blocked - _mods(world, actor, HIDE_CONCEAL, {}))
    else:
        blocked = veiled = int(need)
    # **"You can use cover granted by your allies to become hidden."**
    # `cover_between` counts creature bodies only for a *ranged* attack --
    # its own note says somebody in your way is cover your side gave you --
    # so an ally's body could never contribute to a hide check and there
    # was no knob that made it. Two rows print the clause and a third
    # prints the opposite and gets today's behaviour for free, which is why
    # this is a key rather than a change to the default.
    #
    # It is **not** the same gap as the threshold, and lowering that alone
    # would have reported both rows ready with this still unsayable.
    bodies = _mods(world, actor, HIDE_ALLY_COVER, {}) > 0
    #: "As long as one square it occupies has superior cover."
    spots = (sorted(squares(world, actor))
             if _mods(world, actor, HIDE_ONE_SQUARE, {}) > 0 else [None])
    if among is None:
        unseeing = hidden_from(world, actor)
        among = [e for e in enemies(world, actor) if e not in unseeing]

    def behind(foe: int) -> bool:
        ctx = {"attacker": foe, "target": actor}
        return (
            concealment_of(world, actor, ctx) >= veiled
            or any(light_concealment(world, foe, actor, target_at=at) >= veiled
                   for at in spots)
            or (cover and any(
                cover_between(world, foe, actor, ranged=bodies, target_at=at) >= blocked
                for at in spots))
        )

    return [e for e in sorted(among) if alive(world, e) and behind(e)]

#: How many grades of cover a creature needs **less** than the printed
#: rule, to make a Stealth check and become hidden.
#:
#: The printed gate is *"superior cover or total concealment"*; one card
#: lowers it to *"any concealment or any cover"*, which is `Cover.PARTIAL`
#: -- 3 grades down, since `Cover` is an `IntEnum` of the printed attack
#: penalties. `_hiding` is the only reader and the only gate on becoming
#: hidden. #1250.
#:
#: **Not a parameter on `Cast.hide`**, which is where the row waiting on
#: this pointed: that verb lays the held state or rolls the check, and
#: neither consults a degree.
HIDE_COVER = "hide:cover"

#: The same for concealment alone: *"when it has concealment instead of needing total
#: concealment"*. Cover is asked in full. #2671.
HIDE_CONCEAL = "hide:concealment"

#: A big creature hides if **one** of its squares is covered enough. #2671.
HIDE_ONE_SQUARE = "hide:one square"

#: It stays hidden from this watcher with nothing between them. Read by `still_hidden`,
#: with `attacker` for the watcher and `walked` for whoever just moved. #2671.
HIDE_OPEN = "hide:in the open"

#: Whether an **ally's body** counts as cover for becoming hidden.
#:
#: `query.cover_between` counts creature bodies only for a ranged attack,
#: and only the target's own side -- *"somebody in your way is cover your
#: side gave you"*. So a hide check, which asks with `ranged=False`, never
#: saw an ally in the way. Two rows print *"you can use cover granted by
#: your allies both to become hidden and to remain hidden"*; one prints
#: *"except for cover provided by intervening allies"* and wants the
#: default.
#:
#: A separate key from `HIDE_COVER` because they are separate clauses:
#: both of the rows printing this print the lowered threshold too, and one
#: key would have reported them finished with half of each written. #1331.
HIDE_ALLY_COVER = "hide:ally-cover"

#: How many squares **less** than printed a creature must end its move
#: away from where it started, to use a lowered hide threshold.
#:
#: `cf:rogue-scoundrel-f1s2` prints 3 and `f2429` lowers it to 2, so this
#: is stored as the reduction rather than the requirement: `Mods.total`
#: sums, and a key naming the requirement would make two sources ask for
#: *more* distance. The same shape as `HIDE_COVER` above and as
#: `"stealth:moved"` in `Cast._stealth_hide`.
#:
#: **Not `c.amount_for`**, which was the first thing to reach for: that
#: takes the **largest** of what is stored, which is right for a grant
#: being raised and backwards for a requirement being lowered.
HIDE_DISPLACEMENT = "hide:displacement"

#: The feint's once-per-encounter use, held on `Powers.charges`.
#:
#: **Not a row's use**, because the feint is not a row -- it is a printed
#: action like a bull rush, so there is no ref whose `usage` could say
#: "encounter". `charges` is for exactly this: per-encounter resources that
#: are not a row's use, cleared with `used` by both rests, which is the
#: right clock for "only once per encounter".
FEINT_USE = "feint:used"

#: What a spot's Perception check is **for**, carried on `SkillCheck.purpose`.
#:
#: `#1088`. One card gates on it -- *"+5 to Perception checks made to find
#: hidden creatures"* -- and without it that bonus would apply to every
#: Perception check the character makes, which is wider than the printed
#: line. `#1111` put `purpose` into the modifier context for exactly this
#: pair of markers; this is the half that makes the druid's one reachable.
SPOT_PURPOSE = "find-hidden"

#: A spot that failed against one creature, held on `Powers.charges`.
#:
#: The printed failure clause is *"You can't try again unless circumstances
#: change"* -- so a failed spot is not a once-per-turn cost but a standing
#: refusal against **that creature**, which is why the key carries the
#: target's id. Without it a minor action could be spent every round for a
#: fresh roll, which the page denies.
#:
#: What changes is that it hides anew: `Effects._new_hiding` forgets the failure then, and
#: a rest clears it with the rest of `charges`. #2676.
def spot_failed(victim: int) -> str:
    return f"spot:failed:{victim}"


#: What the feint's Bluff check is **for**, carried on `SkillCheck.purpose`.
#:
#: One card keys off it -- "a successful Bluff check in combat to gain combat
#: advantage" -- and without it that row fires on any successful Bluff check
#: against anybody, which is wider than its printed line.
FEINT_PURPOSE = "combat-advantage"

#: Once per encounter, the same clock and for the same reason as
#: `FEINT_USE`: *"CREATE A DIVERSION TO HIDE ... Action: Standard action. A
#: creature can take this action only once per encounter."* Nothing declares
#: the action, so there is no row whose `usage` could say it.
DIVERSION_USE = "diversion:used"

#: What the diversion's Bluff check is **for**, on `SkillCheck.purpose`,
#: beside `FEINT_PURPOSE`. The two printed Bluff actions are different
#: things and a card naming one must not read the other: `f946` pays on *"a
#: successful Bluff check in combat to gain combat advantage"*, which is the
#: feint and not this.
DIVERSION_PURPOSE = "create-a-diversion"

#: How far a printed Bluff action's benefit may be handed to an **ally**, in
#: squares. `0` -- the default -- means it lands on whoever took the action.
#:
#: `f1270` is the one card: *"You can use Bluff to gain combat advantage or
#: create a diversion to hide for one ally who has this feat and is within 5
#: squares of you, instead of for yourself."* It carried two symbols,
#: `actions.feint(for_ally=)` and `actions.bluff_to_hide()`, and this is one
#: key because it is one printed sentence covering both actions.
#:
#: **"Who has this feat" is read as "carries this key", not as a ref.** The
#: engine must not name a feat, and it does not have to: the card's
#: eligibility test is exactly "holds the thing that grants this", so an
#: ally carrying the key is an ally with the feat. That also means a second
#: card granting the same ability would compose rather than needing a
#: second list.
BLUFF_FOR_ALLY = "bluff:for-ally"


def _bluff_beneficiary(world: World, actor: int, cast: Any) -> int:
    """Who a printed Bluff action's benefit lands on. The actor, normally.

    `f1270`'s *"instead of for yourself"*. The actor is offered alongside
    the eligible allies rather than replaced by them, because the card
    grants an **option** -- a holder may still feint for itself, and which
    is better is `policy/`'s business.

    An ally qualifies by carrying `BLUFF_FOR_ALLY` itself, which is the
    card's own "who has this feat", and by being within the radius the
    key holds. Both are the holder's numbers rather than literals here, so
    a card printing a different distance needs no change to this.
    """
    from .query import allies, distance_between
    from .resolve import _mods

    reach = _mods(world, actor, BLUFF_FOR_ALLY, {})
    if reach <= 0:
        return actor
    pool = sorted(
        a
        for a in allies(world, actor)
        if a != actor
        and alive(world, a)
        and distance_between(world, actor, a) <= reach
        and _mods(world, a, BLUFF_FOR_ALLY, {}) > 0
    )
    if not pool:
        return actor
    picked = cast.choose([actor, *pool], "who gains the benefit of the bluff")
    return picked if picked in (actor, *pool) else actor


def _touching(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Reach out and handle something standing next to you. A minor action.

    **The printed action is manipulating an object**, which is a minor, and
    this is the narrow case of it: there is nothing on a board to
    manipulate *except* the things rows put there, so the pool is the
    conjurations and scenery adjacent to the actor.

    `i2208p2` is the card that wanted it -- *"the illusion lasts ... until
    a creature touches it or enters its space"* -- and its note is exact
    that adjacency is **not** the moment: *"anything walking past would
    pop an illusion whose whole job is to be approached."* So this is a
    deliberate act, offered and taken, rather than a fact about where
    somebody is standing.

    **Not an attack, and that distinction is the whole reason it is a
    separate kind.** The same card already ends on *"an attack hits it"*,
    which `defences=10` and one hit point give it; a creature that handles
    a thing without trying to break it is a different sentence, and
    folding the two together would have made one of them mean both.

    Offered for a creature's own **conjurations and scenery alike**: both
    are things on the board with a `Position` and neither is a creature,
    which is what "an object" means here. A creature is excluded -- there
    is no printed minor action for touching a person, and inventing one
    would put a menu entry on every pair of adjacent creatures in the
    game.
    """
    from .components import Conjuration, Position, Scenery
    from .query import _near_space, hand_squares, squares

    if not encounter.can_spend(actor, ActionType.MINOR):
        return []
    handled = sorted(
        {eid for eid, _c in world.each(Conjuration)}
        | {eid for eid, _s in world.each(Scenery)}
    )
    return [
        Action(kind="touch", cost=ActionType.MINOR, targets=(thing,))
        for thing in handled
        if thing != actor
        and world.get(thing, Position) is not None
        # **From the HAND, not the body.** `i3221p1` sends a gauntlet off
        # to reach things its owner cannot: *"you can perform actions with
        # it as if your hand were still in it"*. `query.hand_squares`
        # answers the body's own squares for everybody else, so this is
        # the same test it was for every creature without a lent hand.
        and _near_space(world, hand_squares(world, actor), squares(world, thing))
    ]


def _sending(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Move a thing you command, with your own move action.

    *"You can take a move action to move the gauntlet up to 10 squares,
    ending the move within 10 squares of you"* -- `i3221p1`, and the
    generic shape of it. `components.Commanded` is what a row writes
    through `Cast.command_object`; this offers the action over anything
    carrying one that names this creature.

    **Straight-line distance, not a path, and that is a reading of the
    card rather than a shortcut.** The gauntlet *floats* -- it is placed
    `solid=False` and does not occupy its square -- so difficult terrain,
    occupancy and walls-as-cost mean nothing to it. `reachable_paths`
    would charge it for all three. A thing that walks wants that function
    and should not use this offer; `Commanded` carries no mode, so if a
    second card ever commands something that must walk, the honest move
    is to add the distinction rather than to reuse this.

    **The tether is measured from where the commander is standing now**,
    which is the printed *"within 10 squares of you"*. It is checked
    against every square the commander occupies, through `_near_space`'s
    neighbour -- a large creature tethers from any of its squares, the
    same way everything else here measures to a creature.

    A square holding a creature is still legal, for the reason the object
    is `solid=False` at all: a thing that does not occupy its square can
    float in somebody else's. `Grid.place` is left to say otherwise for a
    solid one.
    """
    from .components import Commanded
    from .query import squares

    if not encounter.can_spend(actor, ActionType.MOVE):
        return []
    out: list[Action] = []
    mine = squares(world, actor)
    for thing, cmd in sorted(world.each(Commanded), key=lambda pair: pair[0]):
        if cmd.by != actor:
            continue
        spot = world.get(thing, Position)
        if spot is None:
            continue
        here = squares(world, thing)
        for dest in sorted(spread(here, cmd.speed)):
            if dest in here or not world.grid.inside(dest):
                continue
            if cmd.within and not _within(mine, dest, cmd.within):
                continue
            out.append(Action(
                kind="send", cost=ActionType.MOVE, targets=(thing,), dest=dest,
            ))
    return out


def _within(mine: frozenset[Square], dest: Square, reach: int) -> bool:
    """Is that square within `reach` of any square this creature occupies?

    Through `grid.distance` rather than the arithmetic, which that
    function's own docstring asks for: it is *"the only place the engine
    measures a distance"*, and a hand-rolled `max(abs(...))` here would be
    a second one -- written against `.x`/`.y`, which a `Square` does not
    even have.
    """
    return any(distance(sq, dest) <= reach for sq in mine)


def _diverting(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """CREATE A DIVERSION TO HIDE, which the engine did not offer at all.

    Printed in the Bluff skill entry beside the feint, read off the page
    rather than remembered:

        CREATE A DIVERSION TO HIDE
        Make a Bluff check to create a diversion and become hidden using
        the Stealth skill.
        Action: Standard action. A creature can take this action only once
                per encounter.
        Opposed Check: Against a target's passive Insight. The target must
                be able to see the creature creating the diversion. A
                creature can make the check against multiple targets at
                once, opposing the passive Insight of each target with a
                single Bluff check.
        Success: The creature can immediately make a Stealth check opposed
                by the passive Perception of any target that failed the
                opposed Bluff check. If the Stealth check succeeds against
                a target, the creature becomes hidden from that target
                until the end of the current turn or until immediately
                after the hidden creature makes an attack.

    **One entry, not one per enemy**, which is where this differs from the
    feint beside it: the page says a single Bluff check opposes every
    target at once, so the targets are the whole visible set and the menu
    has one item. Offering one per enemy would have let a creature divert
    against each in turn for one standard action each, which is not what
    the page grants.

    **The diversion is what replaces cover**, which is the whole reason
    this is a separate action from `_hiding`. That one gates on superior
    cover or total concealment -- the printed requirement for *becoming*
    hidden -- and this page grants a route that needs neither, at the price
    of a standard action and a once-per-encounter limit. So the gate here
    is being *seen*, which is the opposite condition, and `_hiding`'s
    threshold is deliberately not consulted.

    Sight is asked of the **target**, through that creature's own
    `Cast.can_see`: *"the target must be able to see the creature creating
    the diversion"*, which is a fact about the watcher and not about the
    actor.
    """
    from .cast import Cast
    from .components import Powers
    from .query import enemies

    if not encounter.can_spend(actor, ActionType.STANDARD):
        return []
    known = world.get(actor, Powers)
    if known is not None and known.charges.get(DIVERSION_USE, 0):
        return []
    watching = tuple(
        foe
        for foe in sorted(enemies(world, actor))
        if alive(world, foe)
        and Cast(world=world, me=foe, ref="diversion").can_see(actor)
    )
    if not watching:
        return []
    return [
        Action(kind="diversion", cost=ActionType.STANDARD, targets=watching)
    ]


def _searching(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Looking for a trap, rather than noticing one in passing. A minor action.

    The passive half was already built and careful: `render._noticed`
    compares every living character's passive Perception against the trap's
    printed DC on each render, so it needs no stored state and cannot drift.
    What it cannot do is give a party whose best passive is **under** the DC
    any way forward -- that party could not find the trap by any means,
    however long it spent. This is the move that answers it.

    Offered only where it could do something, which is four conditions and
    each rules out a real case:

    * the trap is not already sprung -- a trap that has gone off is on the
      board anyway and there is nothing left to discover;
    * it is not already `found`, so a party cannot spend minors re-finding
      what it has found;
    * it prints a Perception DC. A block printing none cannot be found in
      advance at all, which is `render._noticed`'s reading and the one this
      must not undo -- 275 of the 631 rows print no DC;
    * and the searcher has line of effect to it, so a trap behind a wall or
      in another room is not findable from here.

    A trap the party sees without looking is `found` already: `traps.notice`,
    as each turn begins. #2301.
    """
    from .components import Trap
    from .query import line_of_effect

    if not encounter.can_spend(actor, ActionType.MINOR):
        return []
    # **Only the party looks.** Camille's ruling on #1064, verbatim:
    #
    #   > "For now, opposition just doesn't bother looking for traps. They
    #   > should know they exist. If the party has an option to place traps,
    #   > we can reopen that question."
    #
    # Measured before this, across 48 boards at levels 1, 5 and 10: the
    # opposition was offered the search **18** times against the party's
    # **7** -- two and a half times as often, because the four conditions
    # below are all about whether a trap is *findable* and none of them asks
    # whether the searcher has any reason not to know already. A creature
    # fielded in an encounter with traps plausibly placed them.
    #
    # Read off `Side`, not off a monster/character distinction, so a
    # PC-side ally that is not a character (#961) looks and a dominated
    # character does not stop looking. The ruling's own condition for
    # reopening -- the party being able to place traps -- is a party
    # capability, so `Team.PC` is the axis it would turn on too.
    from .components import Side
    from .types import Team

    side = world.get(actor, Side)
    if side is None or side.team is not Team.PC:
        return []
    hidden = [
        eid
        for eid, trap in world.each(Trap)
        if not trap.sprung
        and not trap.found
        and trap.perception_dc is not None
        and line_of_effect(world, actor, eid)
    ]
    if not hidden:
        return []
    # One action over every candidate rather than one each: the printed move
    # is to look around, not to look at a particular trap you cannot see.
    return [Action(kind="search", cost=ActionType.MINOR,
                   targets=tuple(sorted(hidden)))]


def _spotting(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Finding a creature that is hidden from you. A **minor** action.

    `#1088`, on Camille's correction -- *"the minor action is to try and
    spot a creature; the minute long thing is to search an area for hidden
    traps, items, etc."* Read off the page afterwards, and every clause is
    printed:

    > *"If you want to use the skill actively, you need to take a minor
    > action or spend 1 minute listening or searching, depending on the
    > task."* (Perception, PHB p186)
    >
    > *"Opposed Check: Perception vs. Stealth when trying to spot or hear a
    > creature using Stealth."*
    >
    > *"An enemy can try to find you on its turn. If an enemy makes an
    > active Perception check and beats your Stealth check result (**don't
    > make a new check**), you don't remain hidden from that enemy."*
    > (Stealth, PHB p188)
    >
    > *"Failure: You can't try again unless circumstances change."*

    So: minor, opposed against the number the hider **already rolled**, and
    a failure stands against that creature.

    **Offered to both sides**, which is the difference from `_searching`.
    That one is PC-only by Camille's `#1064` ruling about traps, and the
    reasoning does not carry: the printed clause is about an *enemy* trying
    to find you, and a monster hunting a hidden rogue is the case this
    exists for.

    Offered only where it could do something -- a creature actually hidden
    from this one, not already failed against, with a recorded result to
    beat.
    """
    from .components import Powers
    from .query import enemies, hidden_from

    if not encounter.can_spend(actor, ActionType.MINOR):
        return []
    known = world.get(actor, Powers)
    tried = known.charges if known is not None else {}
    lurking = [
        e
        for e in sorted(enemies(world, actor))
        if alive(world, e)
        # `hidden_from(world, e)` is who **e** is hidden from, which is the
        # direction `_hiding` reads it in too.
        and actor in hidden_from(world, e)
        and spot_failed(e) not in tried
    ]
    if not lurking:
        return []
    # One action per creature, unlike the trap search's one-over-all. A trap
    # is something you cannot see and so cannot name; a hidden creature you
    # are trying to locate is a specific enemy, and the printed failure
    # clause is **per creature** -- so they cannot share an action.
    return [
        Action(kind="spot", cost=ActionType.MINOR, targets=(who,))
        for who in lurking
    ]


def _disabling(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Disarm a trap you are standing next to. A standard action. #955.

    `_searching` above answers *where is it*; this answers *make it stop*.
    The state it sets was already built -- `traps.disable` and
    `Trap.disabled` -- and `#989` gave the numbers
    (`disable_skill`/`disable_dc`, 130 rows printing one clause). Nothing
    offered it, so both halves sat unreachable.

    Five conditions, each ruling out a real case:

    * the trap is **found**. You cannot disarm what nobody has located, and
      this is the one that makes the search action worth taking;
    * it is not **sprung** -- a trap that has gone off has nothing left to
      disarm;
    * it is not already **disabled**, so a party cannot spend standards
      re-disarming it;
    * it prints **both** a skill and a DC. A block naming a skill with no
      number is as unusable as one naming neither, and inventing the
      missing half is the fabrication `perception_dc`'s own note warns
      about -- 477 rows genuinely print no countermeasure and 24 are
      ambiguous and NULL on purpose;
    * and the disarmer is **adjacent**. The printed move is done with your
      hands -- so it is measured from `query.hand_squares` rather than
      from the body, which is the body's own squares for every creature
      but the one holding `i3221p1`'s floating gauntlet. Camille named
      this case on `#1597`: *"it's possible to need to use thievery to
      disarm a trap mid combat."*

    **One action per trap, which is where this parts company with
    `_searching`.** That one offers a single action over every candidate
    because looking around the room is not aimed at a particular trap you
    cannot see. This is aimed: the DCs differ, the skills differ, and a
    character next to two traps is choosing which to work on.

    **Party only**, on Camille's #1064 ruling about the search -- *"For now,
    opposition just doesn't bother looking for traps. They should know they
    exist."* A creature that knows where the trap is has no reason to
    disarm it either, and the same `Team.PC` axis the ruling turns on
    applies unchanged.
    """
    from .components import Side, Trap
    from .query import _near_space, hand_squares, squares
    from .types import Team

    if not encounter.can_spend(actor, ActionType.STANDARD):
        return []
    side = world.get(actor, Side)
    if side is None or side.team is not Team.PC:
        return []
    return [
        Action(kind="disable", cost=ActionType.STANDARD, targets=(eid,))
        for eid, trap in world.each(Trap)
        if trap.found
        and not trap.sprung
        and not trap.disabled
        and trap.disable_skill
        and trap.disable_dc is not None
        and _near_space(world, hand_squares(world, actor), squares(world, eid))
    ]


def _readying(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Hold a basic attack for an enemy that comes into reach. #996.

    One of the twenty printed actions, and the printed answer to a failure
    mode DMG2 names and this engine has -- monsters win initiative, each
    walks up and attacks, and nothing is ever fought anywhere but the
    doorway. The book's advice is to *"delay some of the monsters' turns or
    **ready their attacks for when the characters move closer**"*, and delay
    was the half already built.

    **One trigger, deliberately.** The printed action lets a creature choose
    any trigger and any of three action types; this offers the one the book
    itself highlights -- *"if you want to use a readied action to attack
    before an enemy attacks, you should ready your action in response to the
    enemy's movement"* -- because that is the interrupting case and the one
    that means holding a line. A free-text trigger would be the open
    vocabulary `objective.KINDS` and `Scene.terrain` both avoid.

    Three conditions, each ruling out an offer that could not pay:

    * the standard action is affordable -- *"whichever action you choose,
      the act of readying it is a standard action"*;
    * the creature has a basic attack to hold. `Powers.basic` is a monster's
      own printed row rather than the generic one, so this is asked of the
      component and not assumed;
    * a live enemy exists. Readying against an empty board is a standard
      action that can never trigger, which is the "never offer what cannot
      pay out" rule the trap search above follows.

    **Not gated on an enemy being out of reach**, which was tempting and is
    wrong: an enemy already adjacent may still *leave and re-enter*, and
    more to the point a creature holding a line wants the attack armed
    before anything approaches. Gating on distance would make the action
    unavailable in exactly the position it is for.
    """
    if not encounter.can_spend(actor, ActionType.STANDARD):
        return []
    if not can_act(world, actor) or not alive(world, actor):
        return []
    known = world.get(actor, Powers)
    if not (known and known.basic):
        return []
    if not any(alive(world, f) for f in enemies(world, actor)):
        return []
    return [Action(kind="ready", cost=ActionType.STANDARD)]


def _feinting(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Feinting: a Bluff check to gain combat advantage. Once per encounter.

    The printed action, read off the Bluff skill entry rather than
    remembered:

        GAIN COMBAT ADVANTAGE
        Action: Standard action. A creature can take this action only once
                per encounter.
        Opposed Check: Against an adjacent target's passive Insight.
        Success: The feinting creature gains combat advantage against the
                 target until the end of the feinting creature's next turn.

    **Passive Insight, not an Insight check**, which is the one detail #785
    had wrong -- it said "opposed by that enemy's Insight check". The
    general Bluff entry offers both and this sub-entry picks passive, which
    is also what `c.passive` exists for and what the hide action was
    corrected to in #784.

    One entry per adjacent enemy, the way `_manoeuvres` offers a bull rush,
    so the choice of victim is a menu entry rather than a prompt inside the
    execution -- which is what makes it clickable on the page.

    **The AI is deliberately not taught to want this, on Camille's call:**

        *"feint is generally not a good option. It has very niche use.
        Rogues who can't sneak attack this turn might be the only ones who'd
        want to use it."*

    Which is right -- it spends a **standard** action, the most expensive
    one, for combat advantage against a single target until the end of your
    next turn, and simply attacking is usually better. So there is no
    `is_feint` feature in `policy/`, and that is a decision rather than an
    omission.

    Measured before asking, which is how the question came up: adding the
    feature at `is_hide`'s weight of 2.0 cost the `rated` policy **10
    points of win rate at level 10** (+27% -> +17%) with every other row
    unchanged, and 0.5 cost `scored` 3 points at level 5. Tuning a weight
    until the harness stopped complaining would have been fitting to the
    harness rather than to the game.

    `drivers.feint` proves the action by **forcing** it --
    `actions.perform(world, encounter, actor, action)` takes a chosen
    `Action` and bypasses the policy entirely -- so nothing about the
    evidence depends on the AI ever choosing to feint.
    """
    from .components import Powers
    from .query import distance_between, enemies

    if not encounter.can_spend(actor, ActionType.STANDARD):
        return []
    known = world.get(actor, Powers)
    if known is not None and known.charges.get(FEINT_USE, 0):
        return []
    return [
        Action(kind="feint", cost=ActionType.STANDARD, targets=(foe,))
        for foe in sorted(enemies(world, actor))
        if alive(world, foe) and distance_between(world, actor, foe) <= 1
    ]


def _action_points(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Spending an action point for an extra action.

    **The rule, checked rather than remembered:** a free action, once per
    encounter, buying one additional action, and the spender chooses
    whether that is a standard, a move or a minor.

    Everything below this was already built -- the pool, the two separate
    limits, the round stamp `resolve.attack` reads so that "an attack made
    with an action point" is a gate, and `Cast.action_point` itself. What
    did not exist was any way to reach it, so in a whole fight not one
    point had ever been spent. The third mechanic found this session
    modelled end to end with no menu entry.
    """
    from .components import ActionPoints
    from .query import no_action_points

    pool = world.get(actor, ActionPoints)
    if (pool is None or pool.available <= 0 or encounter.surprise_round
            or no_action_points(world, actor)):
        return []
    # **One a round, whoever you are**, a creature with two points included.
    if pool.spent_round == world.round:
        return []
    # Offered whenever there is one to spend. Holding it back until the
    # turn is otherwise empty is a judgement about *when* it is worth
    # using, and that belongs to the policy -- `legal` says what the
    # rules allow, and the rules allow it at any point in your turn.
    return [
        Action(kind="action_point", cost=ActionType.FREE, subject=i, ref=which.value)
        for i, which in enumerate((ActionType.STANDARD, ActionType.MOVE, ActionType.MINOR))
    ]

def _recast_key(ref: str, cost: ActionType) -> str:
    return f"{ref} as {cost.value}"


def _recast_used(world: World, known: Powers, key: str) -> int:
    """How many of this turn's granted casts have already gone."""
    return known.times(key) if known.last_round.get(key) == world.round else 0


def _recasts(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Rows a standing effect lets this creature use for a cheaper action.

    `c.recast` is the writer, on the same "<what> as <cost>" carrier
    `c.shift_as` uses, with a ref as the what and how many times a turn as
    the value. Offered *on top of* the row's own entry rather than instead
    of it: the printed line adds a way to use the power and takes none away.

    Anything whose what is not a ref belongs to somebody else's reader --
    `shift` to `_movement` -- and falls out on the `get`.
    """
    known = world.get(actor, Powers)
    if known is None:
        return []
    out: list[Action] = []
    for (ref, cost), per_turn in sorted(
        _granted(world, actor).items(), key=lambda kv: (kv[0][0], kv[0][1].value)
    ):
        p = get(ref)
        if p is None or cost is p.action or ref not in known.all:
            continue
        if _recast_used(world, known, _recast_key(ref, cost)) >= per_turn:
            continue
        ok, _why = usable(world, actor, p)
        if not ok or not encounter.can_spend(actor, cost):
            continue
        out.extend(_aimings(world, actor, ref, cost=cost))
    return out


def _instinctives(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Summons this creature may set going without commanding them.

    "Once per round you can use a minor action to command one of your
    summoned creatures to use its instinctive effect" is a line in the
    menu and nothing else, so it rides the same "<what> as <cost>" carrier
    `c.shift_as` and `c.recast` use, with `instinctive` as the what and
    how many times a round as the value. This is its reader, and without
    one the word would be carried and never looked at.

    Counted per round rather than per turn, which is what the carrier's
    `last_round` already measures -- the value is a cap on the whole
    round, not one per creature.
    """
    from .components import Companion

    known = world.get(actor, Powers)
    if known is None:
        return []
    offers = {
        cost: n
        for (what, cost), n in _granted(world, actor).items()
        if what == "instinctive"
    }
    out: list[Action] = []
    for cost in sorted(offers, key=lambda a: a.value):
        if _recast_used(world, known, _recast_key("instinctive", cost)) >= offers[cost]:
            continue
        if not encounter.can_spend(actor, cost):
            continue
        for eid in sorted(world.having(Companion)):
            # `need`: `world.having(Companion)` yielded this entity, so
            # the component is there by the store's own index.
            mine = world.need(eid, Companion)
            if mine.owner != actor or not alive(world, eid):
                continue
            p = get(mine.ref)
            spec = getattr(p, "summon", None) if p else None
            if spec is None or spec.instinctive is None:
                continue
            out.append(
                Action(kind="instinctive", cost=cost, ref=mine.ref, subject=eid)
            )
    return out


def _commands(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """The swing a companion takes only because its owner paid for one.

    "Using your actions in combat, you control your beast companion by
    issuing it commands", and commanding one to attack costs a **standard**
    action. So the companion holding no initiative slot was never the missing
    half -- `query.combatants` subtracts `Companion` and
    `components.Companion` states it as doctrine, and both are right. The
    missing half was this reader. Without it a beast swung only when
    something else handed it a swing: an opportunity window,
    `c.grant_attack`, or a row calling `c.basic(who=)`. A ranger on the
    companion leg fielded a creature that soaked, flanked and took every buff
    written for it, and never once attacked on its own.

    A cheaper cost is offered too when something grants one, on the same
    "<what> as <cost>" carrier `_instinctives` and `c.recast` read, with
    `command` as the what. A 21st-level feat reprices this swing to a minor
    and will not be the last thing that does.

    Two creatures are deliberately not offered anything here:

    * A **summon**, whose ref carries a `summon=` block. `Cast.command` and
      `_instinctives` are its doors, and it is the reason a beast was offered
      nothing -- `_instinctives` gates on that block and a companion's ref is
      a `comp:` row without one.
    * A companion with **no attack line of its own**, which `Companion.damage`
      says outright: "empty for a spirit, which has no attack of its own:
      every attack it makes is a row its owner used." Commanding one would
      roll a basic attack for a creature whose page prints none.
    """
    from .components import Companion

    own = world.get(actor, Powers)
    granted = {
        cost: n
        for (what, cost), n in _granted(world, actor).items()
        if what == "command"
    }
    costs = [ActionType.STANDARD, *sorted(granted, key=lambda a: a.value)]
    out: list[Action] = []
    for eid in sorted(world.having(Companion)):
        mine = world.get(eid, Companion)
        if mine is None or mine.owner != actor or not mine.damage:
            continue
        if not alive(world, eid) or not can_act(world, eid):
            continue
        held = get(mine.ref)
        if held is not None and getattr(held, "summon", None) is not None:
            continue
        known = world.get(eid, Powers)
        ref = (known.basic if known is not None else "") or ""
        p = get(ref) if ref else None
        if p is None or not usable(world, eid, p)[0]:
            continue
        for cost in costs:
            if cost in granted:
                if own is None:
                    continue
                key = _recast_key("command", cost)
                if _recast_used(world, own, key) >= granted[cost]:
                    continue
            if not encounter.can_spend(actor, cost, purpose="command"):
                continue
            # Aimed from the **beast**: reach, cover and flanking are all
            # measured from its square, and `_aimings` already does that for
            # whichever actor it is handed. Only the payer changes.
            for aim in _aimings(world, eid, ref, cost=cost):
                out.append(
                    Action(
                        kind="command",
                        cost=cost,
                        ref=ref,
                        targets=aim.targets,
                        subject=eid,
                    )
                )

    # **A summon's own printed commands.** The loop above skips a summon
    # deliberately -- its door is `Cast.command`, which rolls the one
    # shared `summon=` attack line -- and six power rows print commands
    # that differ from each other in shape, target count and rider, which
    # one line cannot say. `dsl.Summon.commands` names them as rows.
    #
    # Offered here rather than through `Cast.command` because each is a
    # *menu entry at its own printed cost*: `p3314`'s standard is a close
    # burst 1 and its opportunity is melee 1, and `_aimings` reads the
    # named row's reach and target line, so each is aimed as what it is.
    #
    # A summon declaring none is untouched and still falls to
    # `Cast.command`. #1360.
    for eid in sorted(world.having(Companion)):
        mine = world.get(eid, Companion)
        if mine is None or mine.owner != actor:
            continue
        if not alive(world, eid) or not can_act(world, eid):
            continue
        block = getattr(get(mine.ref), "summon", None)
        for cost, ref in getattr(block, "commands", ()) or ():
            row = get(ref)
            if row is None or not usable(world, eid, row)[0]:
                continue
            # **With the purpose**, so a grant earmarked for commanding
            # makes the command appear even when the ordinary budget is
            # empty -- which is the whole of what `i2897p1` prints.
            if not encounter.can_spend(actor, cost, purpose="command"):
                continue
            for aim in _aimings(world, eid, ref, cost=cost):
                out.append(
                    Action(
                        kind="command",
                        cost=cost,
                        ref=ref,
                        targets=aim.targets,
                        subject=eid,
                    )
                )
    # **Switching a familiar between active and passive, moved here from
    # `_movement`.** `#1486`. It sat beside the light offers and
    # `_movement` returns early for a prone creature, so a prone
    # character was never offered it -- and changing a familiar's mode is
    # not a movement. Here beside the other companion commands, which is
    # the home its subject already has.
    cheap_switch = next(
        (cost for (what, cost) in _granted(world, actor)
         if what == "familiar_switch" and cost is not ActionType.MINOR),
        None,
    )
    # **The cheaper cost FALLS BACK to the minor rather than replacing
    # it, which is the opposite of the aid manoeuvres above and the bug
    # a probe caught.** `f2258` grants a free switch *once per turn*; it
    # does not take the printed minor away. Written as a replacement, the
    # menu offered the free one, the turn's use was spent, and then
    # **nothing** was offered -- a character strictly worse off for
    # holding the feat.
    #
    # Aid differs because its grant carries no per-turn cap: there the
    # cheap cost is always available, so a second entry at the standard
    # would be a choice nobody makes the expensive way round.
    pick = (cheap_switch
            if cheap_switch is not None
            and _switch_open(world, actor, cheap_switch)
            else ActionType.MINOR)
    from .cast import Cast as _CastFor
    pet = _CastFor(world=world, me=actor, ref="actions:familiar_switch").familiar()
    if (pet is not None and world.need(pet, Companion).kind == "familiar"
            and encounter.can_spend(actor, pick)):
        out.append(Action(kind="familiar_switch", cost=pick))

    # **Picking your own object back up, which one printed recharge
    # condition is entirely about.** *"m4620 can recharge this power by
    # picking them up"* -- the shackles that power dropped, lying
    # adjacent. Two rows print it (`m4620a2`, `m6606a1`) and both had
    # `dropped=("Scenery.recharges",)`: placement already worked, and
    # what was missing was a way to take the thing back and an event
    # saying so. #1641.
    #
    # **Narrow on purpose, and this is NOT the general "pick up an
    # object" action.** That is `#1642`, a different question -- an
    # arbitrary creature taking something it did not place and then
    # using it, which needs the object to become an `Item` in somebody's
    # hands. This offers only the placer taking back a thing its own
    # expended row left, so there is nothing to carry afterwards: the
    # object is gone and the row comes back.
    #
    # Offered only while the row is actually **spent**, because a
    # recharge of a row that is not expended is not a move anybody would
    # make and a menu entry for it is noise.
    from .components import Item as _Item
    from .components import Position as _Pos
    from .components import Scenery as _Scenery

    # **And refused while the placing row still has anything standing**,
    # which is the printed condition on the harder of the two cards:
    # *"recharge when the net has no creatures restrained and the m6606
    # moves adjacent to the net and takes a standard action to retrieve
    # it"*. `query.lingers` is that question and already exists for
    # `recharge_while`. It is applied generally rather than per row
    # because it is also the right reading of the easier card -- shackles
    # still binding somebody are not lying on the floor to be picked up
    # -- and because gating the *recharge* instead would let the monster
    # take the net early and lose the row for the rest of the fight.
    from .query import lingers as _lingers

    mine = world.get(actor, Powers)
    spent = set(mine.spent) if mine is not None else set()
    if spent:
        here = world.get(actor, _Pos)
        for thing, prop in sorted(world.each(_Scenery), key=lambda p: p[0]):
            if prop.by != actor or prop.from_power not in spent:
                continue
            if prop.fastened:
                # Bolted down: the printed sentence is about something
                # lying on the floor, and a thing that cannot be moved
                # cannot be picked up either.
                continue
            where = world.get(thing, _Pos)
            if here is None or where is None:
                continue
            if distance_between(world, actor, thing) > 1:
                continue
            if _lingers(world, prop.from_power, by=actor):
                continue
            cost = (ActionType.STANDARD if prop.take_cost == "standard"
                    else ActionType.MINOR)
            if not encounter.can_spend(actor, cost):
                continue
            out.append(Action(kind="take_object", cost=cost,
                              targets=(thing,), ref=prop.from_power))

    # **And the other kind of taking, which is anybody's.** The pass above
    # is `#1641`'s: the creature that *placed* a thing retrieving it to
    # recharge the power. `Scenery.takeable` is `#1642`'s and asks neither
    # question -- *"fruit anybody at all can take"* -- so it is a second
    # walk rather than a widening of the first, which would have had to
    # drop both of that one's gates and with them its printed condition.
    here = world.get(actor, _Pos)
    for thing, prop in sorted(world.each(_Scenery), key=lambda p: p[0]):
        if not prop.takeable or prop.fastened:
            continue
        loose = world.get(thing, _Item)
        # Already in somebody's hands, or not a thing with a one-shot in
        # it. An unowned `Item` is what taking moves; without one there is
        # nothing for the taker to end up holding.
        if loose is None or loose.owner or loose.uses <= 0:
            continue
        where = world.get(thing, _Pos)
        if here is None or where is None:
            continue
        if distance_between(world, actor, thing) > 1:
            continue
        cost = (ActionType.STANDARD if prop.take_cost == "standard"
                else ActionType.MINOR)
        if not encounter.can_spend(actor, cost):
            continue
        out.append(Action(kind="take_object", cost=cost, targets=(thing,),
                          ref=loose.ref))

    return out


def _variants(world: World, actor: int, ref: str) -> list[int]:
    """0, then one index per clause substitution registered against this row.

    0 leads, because the note in `basic_options` applies here too: a
    headless run takes the first, and the first should be the printed card
    rather than whichever feat happened to register.
    """
    from .components import Powers

    known = world.get(actor, Powers)
    if known is None:
        return [0]
    # **Counted over `Cast._clause_keys`, not over `ref` alone.** A
    # `c.pre_empt(weapon=...)` registration is keyed `"weapon:<ref>"` --
    # the "class of powers" case, where the card names a weapon and no
    # row at all -- so `on_ref == ref` never matched one and **no variant
    # was ever offered for it**. The clause was stored, `c.damage`'s
    # central read would have found it, and nothing could elect it.
    #
    # `_clause_keys` is the helper that already exists for exactly this
    # and its own docstring says why sharing it is the point: it is "its
    # own ref first, then one per weapon in hand", and "the menu has to
    # agree with the body about what position means what". Counting a
    # different set here is how the two would disagree about which
    # variant means which clause.
    #
    # `f959` is the row -- *"when you make a weapon attack with your bola
    # and hit, you can forgo dealing damage to immobilize it"*. #1530.
    from .cast import Cast

    keys = Cast(world=world, me=actor, ref=ref)._clause_keys()
    found = sum(
        len(entries)
        for (on_ref, _what), entries in sorted(known.pre_empts.items())
        if on_ref in keys
    )
    return list(range(found + 1))


def _conjuration_swing(label: str) -> str:
    """The coined `<parent>:attack` row for a conjuration, or `""`. `#1396`.

    **`Conjuration.ref` holds the LABEL, not the conjuring row's ref**, and
    that is the trap here. `Cast.conjure` sets `name = label or self.ref`,
    so a row passing `label=` -- which several do, to name the aura and the
    watch it also lays -- stores that instead. Measured: `m1105a6` passes
    `label=c.ref` and comes out `"m1105a6"`; `m2295a1` passes a module
    constant and comes out `"m2295a1 sphere"`.

    So the first token is tried as well as the whole string. A label in
    this tree is written `f"{c.ref} ..."` by convention, which is a
    convention and said so rather than relied on silently: a label that
    does not begin with its row's ref simply finds no swing, and a
    conjuration with no coined row is not offered the action -- the honest
    answer for one nobody has written.
    """
    if not label:
        return ""
    for stem in (label, label.split()[0]):
        if get(f"{stem}:attack") is not None:
            return f"{stem}:attack"
    return ""


def _aimings(world: World, actor: int, ref: str, *, cost: ActionType | None = None) -> list[Action]:
    """One action per distinct way of aiming this power.

    A row printing "Melee or Ranged weapon" is two ways of using it that
    disagree about reach, provoking, weapon and often ability, so each
    branch is enumerated separately. That is what makes both of them
    reachable by clicking, and what lets a policy weigh one against the
    other instead of being handed whichever was declared first.
    """
    from .components import Gear as _Gear

    p = get(ref)
    if p is None:
        return []
    open_branches = [b for b in p.branches if p.can_branch(world, actor, b)]
    if not open_branches:
        open_branches = [0]
    # Each affordable augment is its own way of using the row, exactly as
    # each open branch is. `affordable` answers `(0,)` for every row that
    # prints no Augment line, so nothing outside the three psionic classes
    # gains an entry here.
    forms = affordable(world, actor, p)
    gear = world.get(actor, _Gear)
    out: list[Action] = []
    for spend in forms:
        if spend and not usable(world, actor, p, augment=spend)[0]:
            continue
        # **A form that only buys a stand-in permission is not an ordinary
        # action.** `p2621` and `p11169` print an Augment 1 whose whole
        # content is "when making an opportunity attack, you can use this
        # power in place of a melee basic attack": it rewrites no header
        # line, so offered here it is the base card at the price of a power
        # point, and a policy picking from what it is given would buy it.
        #
        # The opportunity window reaches it anyway -- `dsl.use` resolves
        # the form from `basic_at` on a granted swing -- so nothing printed
        # is lost by leaving it out of this menu. #1298.
        if spend and spend in p.basic_at:
            form = p.augment_at(spend)
            if form is not None and form.rewrites_nothing:
                continue
        for b in open_branches:
            arms = arms_for(world, actor, p, b, spend)
            # And each registered substitution, for the third time and the
            # same argument.
            for v in _variants(world, actor, ref):
                for arm in arms:
                    with gear.taking(arm) if arm and gear else nullcontext():
                        out.extend(_aiming_branch(
                            world, actor, ref, p, b, cost, spend, v, arm))
    return out


def _aiming_branch(world: World, actor: int, ref: str, p, branch: int, cost: ActionType | None = None, augment: int = 0, variant: int = 0, weapon: str = "") -> list[Action]:  # noqa: ANN001, E501
    cost = cost or p.action_of(branch)
    reach = p.reach_of(branch, augment)
    # **The per-creature door, not the printed line.** `dsl.target_of`
    # applies a `retarget` effect -- `c.becomes_burst` and
    # `c.extra_target(ref=)` are what lay one -- and it used to be read in
    # `_auto_targets` and nowhere else, so a widened target line was
    # invisible to any power the player is *offered*. `f3304` and `f3793`
    # each widen an offered row by one creature, the effect landed, the
    # door moved from 1 to 2, and the menu went on showing one. #1369.
    #
    # Safe in the direction it matters: a widened line is strictly more
    # permissive -- a bigger `count`, or `everyone` -- so this offers what
    # the card offers where the print offered less, and never the reverse.
    aim_at = _target_of(world, actor, p, augment)

    def act(**kw) -> Action:  # noqa: ANN003
        return Action(
            kind="power", cost=cost, ref=ref, branch=branch, augment=augment,
            variant=variant, weapon=weapon, **kw
        )

    if not p.is_attack_at(augment):
        return [act()]

    def aimed(origins: list[Square]) -> list[Action]:
        """One option per place the area can be laid down, honouring its target line.

        **The target line used to be ignored here**, so a blast or burst whose printed
        target is "one creature" hit *everyone* in its footprint. 19 attack rows declare an
        area with a capped target line -- 14 at one creature, three at two, two at three --
        and the path below for non-area rows has always honoured both `everyone` and
        `count`. #322.

        The worked case: `m493a7` is `Close blast 10, Target: one creature`, an at-will
        minor whose whole hit line is a slide -- its own docstring says "No damage at all".
        Offered against a four-character party it became a four-target power, and one solo
        used it **28 times across 9 turns, 72 of its 77 attack rolls, for 0 damage**. The
        inflated target count is also what made it win the comparison, so this and the
        policy's per-body terms were feeding each other.

        `count == 1` **enumerates** rather than capping, which is what the non-area path
        does and for the same reason: capping to `hit[:1]` would silently pick the first
        creature in sort order on the caster's behalf, and which one is hit is the
        interesting half of the choice.
        """
        out = []
        for origin in origins:
            hit = candidates(world, actor, p, origin, branch, augment)
            if not hit:
                continue
            if aim_at.everyone:
                out.append(act(targets=tuple(hit), origin=origin))
            elif aim_at.count == 1:
                out.extend(act(targets=(t,), origin=origin) for t in hit)
            else:
                out.append(act(targets=tuple(pick_targets(world, hit, aim_at)),
                               origin=origin))
        return out

    if reach.kind == "close_blast":
        # Keyed by the square it is aimed at -- for a blast 3 that is the ring two out.
        return aimed(aim_points(world, actor, p, augment))

    if reach.kind == "area_burst":
        return aimed(_burst_origins(world, actor, p, branch, augment))

    pool = candidates(world, actor, p, None, branch, augment)
    if aim_at.everyone:
        return [act(targets=tuple(pool))] if pool else []
    if aim_at.count == 1:
        return [act(targets=(t,)) for t in pool]
    # "Up to N creatures": offer the whole pool, capped. A policy that wants a
    # subset asks for one; the interface lets the player click them.
    #
    # **Through `pick_targets`, which is the one door.** A printed pair that
    # must stand together -- "two creatures adjacent to each other" -- is a
    # constraint between the chosen, so slicing here would honour it in
    # `dsl` and not in the action menu. #1294.
    return [act(targets=tuple(pick_targets(world, pool, aim_at)))]


def _burst_origins(world: World, actor: int, p, branch: int = 0, augment: int = 0) -> list[Square]:  # noqa: ANN001
    """Candidate origin squares for an area burst, capped to ones that land.

    `aim_points` is the authority on where the power may be centred -- it
    knows the range off the printed line -- and this keeps the squares
    a creature is standing in. Offering every square within ten would swamp
    the interface and any policy alike, so empty ground is offered only by
    `_clear_origins`.

    Narrowing without asking `aim_points` first is how an "area burst 1
    within 10" came to be offered twenty-one squares away.
    """
    from .query import creatures, squares

    legal_aims = set(aim_points(world, actor, p, augment))
    out: set[Square] = set()
    for other in creatures(world):
        if not alive(world, other):
            continue
        out |= squares(world, other) & legal_aims
    return sorted(out) + _clear_origins(world, actor, p, branch, augment, out, legal_aims)


def _clear_origins(world: World, actor: int, p, branch: int, augment: int,  # noqa: ANN001
                   stood_in: set[Square], legal_aims: set[Square]) -> list[Square]:
    """Empty squares that catch foes and nobody of the actor's own side. #2313.

    One for each set of foes, and none for a set that a choice sparing friends has
    all of already. Friends who are down count: they are caught like anybody else.
    """
    from .query import creatures, squares

    foes = set(enemies(world, actor))
    size = _burst_size(world, actor, p, branch, augment)
    near: dict[Square, set[int]] = {}
    for foe in foes:
        for sq in spread(squares(world, foe), size) & legal_aims:
            near.setdefault(sq, set()).add(foe)
    if not near:
        return []
    mine = team(world, actor)
    # A row that hits only foes spares friends wherever it lands.
    friends = set() if p.target_of(augment).side == "enemy" else {
        c for c in creatures(world) if team(world, c) is mine and alive(world, c)}
    close: set[Square] = set()
    for one in friends:
        close |= spread(squares(world, one), size)

    def hits(sq: Square) -> set[int]:
        return foes.intersection(candidates(world, actor, p, sq, branch, augment))

    # Only the foes a square could catch are asked about first: walls take away, never add.
    had = [hits(sq) for sq in stood_in if sq in near and sq not in close]
    spots = sorted((sq for sq in near if sq not in stood_in and sq not in close),
                   key=lambda sq: (-len(near[sq]), min(
                       distance(sq, at) for f in near[sq] for at in squares(world, f)), sq))
    out: list[Square] = []
    for sq in spots:
        if any(near[sq] <= got for got in had):
            continue
        got = hits(sq)
        if got and not any(got <= other for other in had):
            had.append(got)
            out.append(sq)
    return out


def _burst_size(world: World, actor: int, p, branch: int, augment: int) -> int:  # noqa: ANN001
    """How far the area reaches from its middle, for this creature."""
    reach = reach_of(world, actor, p, branch, augment)
    return reach.size + _stretched(world, actor, reach.kind,
                                   {"power": p.ref, "range_kind": reach.kind},
                                   printed=reach.size)


def _shift_offers(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Every shift this creature may be offered, at every cost it has.

    **Lifted out so the prone branch can call it.** `f2604` prints *"you
    can shift while prone"*, and `_movement`'s prone branch returns early
    after the crawl -- deliberately, because a prone creature may not walk
    or run. Falling through would have released both of those and the
    zone-repositioning block besides, so the shift is handed back here and
    the early return stays what it was.

    Gated on `can_shift`, which is `can_move` plus the one field: it reads
    `rules_for`, so a waiver recorded by `c.waive` is honoured.
    """
    from .movement import OVERHEAD, mode_of, reachable
    from .query import can_shift, legs

    out: list[Action] = []
    mover = legs(world, actor)
    if mover is None or not can_shift(world, mover):
        return out
    granted: dict[ActionType, int] = {}
    for (what, cost), squares_ in _granted(world, mover).items():
        if what != "shift":
            continue
        granted[cost] = max(granted.get(cost, 0), squares_)
    mode = mode_of(world, mover, None)
    seen: set[tuple[ActionType, Square]] = set()
    costs = {**dict.fromkeys(granted, 0), ActionType.MOVE: 0}
    for cost in sorted(costs, key=lambda a: a.value):
        if not encounter.can_spend(actor, cost):
            continue
        # **The ordinary move-action shift and a granted one are offered
        # separately**, and they used to be one `max()`. The baseline is
        # every creature's and no grant narrows it; a grant may name where
        # it has to end. Merging them handed the grant's reach to the
        # baseline *and* -- once `beside=` reached this menu -- would have
        # handed the baseline the grant's restriction, which is the worse
        # direction: a creature that may always shift one square would
        # have been refused every square but one.
        #
        # `_anchored` is `_teleports`' reader and it was its ONLY reader.
        # `c.grant_action(beside=)` has existed since `p3464` and a
        # granted shift ignored it, so `f3249`'s *"shift to a square
        # adjacent to the enemy"* was laid wide -- the whole ring within
        # one square rather than the squares beside the creature just
        # hit. The parameter was there; one of its two kinds of going
        # never asked.
        want: list[tuple[int, Callable[[Square], bool]]] = []
        if cost is ActionType.MOVE:
            want.append((1, lambda _dest: True))
        if granted.get(cost):
            want.append((granted[cost], _anchored(world, mover, "shift", cost)))
        for squares_, allowed in want:
            # Priced as a shift, to match `Cast.shift` and `execute`. A
            # creature exempt from difficult terrain only while shifting was
            # offered the same squares as one that is not.
            step = reachable(
                world, mover, squares_,
                mode="walk" if mode in OVERHEAD else None, kind="shift",
            )
            for dest in sorted(step):
                if not allowed(dest) or (cost, dest) in seen:
                    continue
                seen.add((cost, dest))
                out.append(
                    Action(kind="shift", cost=cost, dest=dest, path=(dest,))
                )
    return out


def _movement(world: World, encounter: Encounter, actor: int) -> list[Action]:
    from .conditions import rules_for
    from .movement import climb_offers, leaps
    from .query import can_move, can_run, can_walk, legs, speed

    out: list[Action] = []
    mover = legs(world, actor)
    if mover is None:
        return out
    if is_(world, mover, Condition.PRONE):
        # **Crawling**, which this withheld entirely: a prone creature was
        # offered 0 destinations where the printed action gives it half its
        # speed. The old comment read "stand up first", and standing is
        # indeed the usual answer -- but it is not the only legal one, and
        # the direction of the error matters. `Condition.PRONE` carries
        # `no_shift=True` off a printed line that says in the same breath
        # *"you can teleport, **crawl**, or be forced to move"*, so the
        # condition was costing more than the rules charge rather than less.
        #
        # Everything after this point stays withheld, which is why the
        # early return is kept: a shift is barred by that printed line, and
        # a prone creature cannot run.
        #
        # Priced and walked exactly as a move, because that is what the
        # printed action is -- *"if you leave a square adjacent to an enemy,
        # that enemy can make an opportunity attack"* is the ordinary walk's
        # provocation, not a special one. #995.
        if encounter.can_spend(actor, ActionType.MOVE) and can_walk(world, mover):
            # **`rules_for`, not a literal `// 2`.** The halving is a cost
            # of being prone, not a property of crawling, so it is
            # `Rules.halve_crawl` and a card may waive it -- `f3764` prints
            # *"you can crawl at your normal speed"*. Read per creature, so
            # the waiver recorded by `c.waive` is honoured here the way
            # `can_shift` honours `no_shift`.
            pace = speed(world, mover)
            if rules_for(world, mover, Condition.PRONE).halve_crawl:
                pace //= 2
            for dest, path in sorted(
                world.reachable_paths(mover, pace).items()
            ):
                out.append(
                    Action(
                        kind="crawl",
                        cost=ActionType.MOVE,
                        dest=dest,
                        path=tuple(path),
                    )
                )
        # **The shift, when something waived the bar.** `Condition.PRONE`
        # carries `no_shift=True`, so this is empty for every ordinary
        # prone creature and is the whole of `f2604` for one that waived
        # it. The return stays: a prone creature may not walk or run.
        out.extend(_shift_offers(world, encounter, actor))
        return out
    if encounter.can_spend(actor, ActionType.MOVE) and can_walk(world, mover):
        for dest, path in sorted(world.reachable_paths(mover, speed(world, mover)).items()):
            out.append(
                Action(
                    kind="move",
                    cost=ActionType.MOVE,
                    dest=dest,
                    path=tuple(path),
                )
            )
        # Over a pit or a fire that a walk would have to go round or through. #2555.
        out.extend(Action(kind="jump", cost=ActionType.MOVE, dest=dest, path=leap.path)
                   for dest, leap in sorted(leaps(world, mover).items()))
        # Up a side, or down one, with a check. #2200.
        out.extend(Action(kind="climb", cost=ActionType.MOVE, dest=dest,
                          path=(*offer.path, dest))
                   for dest, offer in sorted(climb_offers(world, mover).items()))
    # **Running.** Speed + 2, and you grant combat advantage until the
    # start of your next turn. The engine built no run action at all, so
    # seven content gates reading `kind_ == "run"` -- in fighter, avenger,
    # ardent, warlord and two monster files -- could never once fire, and
    # two engine docstrings promised it in the same breath ("cannot use
    # move actions to walk or run"). A printed rule modelled nowhere.
    #
    # `c.bonus("run")` is read here so a stance can print a longer one:
    # the ranger's is speed + 4 and grants nothing, which is a change to
    # this menu rather than a power with a body.
    # **`can_run`, not `can_walk`.** This gated on the walk, so the only way
    # to stop a creature running was `c.no_walk`, which stops it walking
    # too -- and `m5452a2`'s card is a walk that cannot be run. #670.
    if encounter.can_spend(actor, ActionType.MOVE) and can_run(world, mover):
        extra = 2 + _mods(world, mover, "run", {})
        far = speed(world, mover) + extra
        # Priced as a run, because `execute` walks it as one. Offering
        # options at walk prices and then charging run prices is the exact
        # split `World.difficult` exists to prevent.
        for dest, path in sorted(
            world.reachable_paths(mover, far, kind="run").items()
        ):
            out.append(Action(kind="run", cost=ActionType.MOVE, dest=dest, path=tuple(path)))

    # A shift is its own action: one square, and it provokes nothing.
    # Offered separately because walking to the same square and shifting
    # to it are different decisions with different consequences.
    #
    # One square for a move action is only the default. `c.shift_as` grants
    # a longer one, or one at a different cost -- a stance printing "you can
    # shift 2 squares as a move action" is a change to this menu and nothing
    # else, so it could not be written while the menu was a constant.
    #
    # `reachable` alone now -- `OVERHEAD` and `mode_of` went with the shift
    # block into `_shift_offers`, and the zone-repositioning block below
    # still prices a walk with it.
    from .movement import reachable

    # **`can_move`, not `can_walk`, and the difference is the whole point.**
    # `_movement` above gates its walk on `can_walk` and this gated on nothing,
    # so an immobilized or grabbed creature was offered seven shifts it could not
    # take -- seven squares a player would be shown as legal destinations for
    # something that cannot move. `movement.shift` refused them correctly, so the
    # rule was never broken; the menu was lying about it. #246.
    #
    # The weaker test is deliberate: `can_walk` also refuses a **rooted**
    # creature, and rooted is "cannot use move actions to walk or run" -- its own
    # docstring says such a creature "may still shift". Gating this on `can_walk`
    # would take the shift away from every row printing that line.
    #
    # **`can_shift` now, which is `can_move` plus the one field this is
    # about.** The paragraph above is unchanged and still the reason not to
    # use `can_walk`; what it missed is that a `no_shift` condition was not
    # consulted here at all, so the menu lied in the other direction too --
    # the prone branch's early return was the only thing withholding a
    # shift from a prone creature, and a condition that bars shifting
    # without barring movement had nothing stopping it. `can_shift` reads
    # `rules_for`, so a `f2604` waiver is honoured here as well.
    out.extend(_shift_offers(world, encounter, actor))

    # **Repositioning inside a zone that granted it.** `p16590`: "that
    # character can move from one square in the zone to another as a free
    # action". Bounded two ways -- the destination is a square of **the
    # zone named by the grant**, and it has to be somewhere an ordinary
    # walk could reach, so this is a cheaper move action and not a
    # teleport.
    #
    # **Camille settled the reading on `#1370` and it is the walk:**
    #
    # > *"yeah, walking. Speed doesn't matter really, because the free
    # > action can be repeated. So I think the only relevant part is the
    # > opportunity attack"*
    #
    # So this stays a walk and `perform` runs `movement.walk`, which is
    # what makes it provoke and pay for difficult terrain -- the half the
    # ruling calls the relevant one, and `drivers.zone_hop` pins it.
    #
    # **The `speed` filter below stays, and the ruling does not ask for it
    # to go.** Measured on the audit board: it excludes **zero** squares of
    # the granted zone (17 priced either way), because a close burst is at
    # most a few squares of cost against an ordinary speed. And where it
    # could bind -- a slowed character -- it still denies no destination,
    # for the reason the ruling gives: the free action repeats, so a capped
    # hop is a shorter hop taken more often, not a square taken away. It
    # costs clicks and never an outcome, which is why "speed doesn't matter
    # really" is the right reading and why removing the filter would be a
    # change with nothing behind it.
    if can_move(world, actor):
        for (what, cost), _n in sorted(_granted(world, actor).items()):
            if what != "move_in_zone":
                continue
            if not encounter.can_spend(actor, cost):
                continue
            from .zones import Zone as _Region

            zone = _granted_zone(world, actor, what, cost)
            region = world.get(zone, _Region) if zone >= 0 else None
            if region is None:
                continue
            spot = world.get(actor, Position)
            if spot is None or not (spot.squares & region.squares):
                # The grant is for a character standing **in** it; one that
                # has since left has nothing to move between.
                continue
            ways = reachable(world, actor, speed(world, mover), kind="walk")
            inside = region.squares & ways.keys()
            for dest in sorted(inside - spot.squares):
                out.append(Action(kind="move_in_zone", cost=cost,
                                  ref="move_in_zone", dest=dest,
                                  path=tuple(ways[dest])))

    # **Walking the companion, which nothing offered at all.** `f1336`
    # prints *"once per turn, you can move your familiar with a minor
    # action instead of a move action"*, and its marker had been pointed
    # at `c.grant_action(familiar=)` -- a keyword on the verb that
    # **re-prices** a menu line. There was no line to re-price: a
    # companion walks only when a row calls `c.move_companion`, which is
    # a body and not an action. `f2726`'s `mount` grant is the worked
    # case of the opposite error, where the action was already offered
    # and the grant was close to a no-op.
    #
    # So the word and its reader land together, which is what `GRANTABLE`
    # exists to enforce. One option per destination, because which square
    # the companion walks to is the owner's choice -- the same reasoning
    # the pull below records.
    #
    # **"Once per turn" is a latch and not a count on the grant.**
    # `c.grant_action` carries squares, not uses, and a menu that offered
    # the move again after it was taken would be strictly more generous
    # than the card. `Powers.latched` with `per_turn=True` is the store
    # every other once-a-turn payout in this tree uses, so there is one
    # answer to the question rather than a second.
    from .cast import Cast as _CastFor

    for (what, cost), far in _granted(world, actor).items():
        if what != "move_companion":
            continue
        if not encounter.can_spend(actor, cost):
            continue
        asker = _CastFor(world=world, me=actor, ref="actions:move_companion")
        if asker.latched("move_companion", per_turn=True):
            continue
        standing = asker.companion()
        if standing is None:
            continue
        here = world.get(standing, Position)
        if here is None:
            continue
        # The companion's own speed, which is what walks it -- `far` is
        # the grant's square count and is 1 by default, so a card naming
        # no distance must not shrink the move to one square.
        steps = max(far, speed(world, standing))
        for dest, way in sorted(reachable(world, standing, steps, kind="walk").items()):
            if dest not in here.squares:
                out.append(Action(kind="move_companion", cost=cost,
                                  targets=(standing,), dest=dest, path=tuple(way)))

    # **A granted move for the caster's own conjuration.** `#1396`. Three
    # rows print it and nothing offered it, so the thing stood where it
    # was conjured for the whole encounter.
    #
    # The subject is found by `Conjuration.by == actor` rather than
    # through `c.conjurations()`, which returns everybody's zones and
    # conjurations -- the wrong question here, where the grant is about
    # the caster's own. Same shape as the companion loop above.
    #
    # Its OWN speed walks it, as the companion's does: `far` is the
    # grant's square count and defaults to 1, so a card naming no
    # distance must not shrink the move to a single square.
    for (what, cost), far in _granted(world, actor).items():
        if what != "move_conjuration":
            continue
        if not encounter.can_spend(actor, cost):
            continue
        from .components import Conjuration as _Conj

        mine = [
            eid for eid in world.having(_Conj)
            if (got := world.get(eid, _Conj)) is not None and got.by == actor
        ]
        for subject in mine:
            spot = world.get(subject, Position)
            if spot is None:
                continue
            steps = max(far, speed(world, subject))
            for dest, way in sorted(reachable(world, subject, steps, kind="walk").items()):
                if dest not in spot.squares:
                    out.append(Action(kind="move_conjuration", cost=cost,
                                      targets=(subject,), dest=dest, path=tuple(way)))

    # **A granted close for the caster's own conjuration.** `#1396`. The
    # subject is found by `Conjuration.by == actor` for the reason the
    # move loop above gives: `c.conjurations()` returns everybody's, and
    # the grant is about the caster's own.
    #
    # One offer per standing conjuration rather than one for all of them,
    # which is the printed *"as many as it wishes"* -- the creature pays
    # the free action per portal and the card states no other limit.
    for (what, cost), _far in _granted(world, actor).items():
        if what != "close_conjuration":
            continue
        if not encounter.can_spend(actor, cost):
            continue
        from .components import Conjuration as _ConjClose

        for subject in [
            eid for eid in world.having(_ConjClose)
            if (got := world.get(eid, _ConjClose)) is not None
            and got.by == actor
        ]:
            out.append(Action(kind="close_conjuration", cost=cost,
                              targets=(subject,)))

    # **A granted attack for the caster's own conjuration.** `#1396`, the
    # other half of the same gap. Two rows print it.
    #
    # Aimed from the CONJURATION, as a command is aimed from the beast:
    # `_aimings` measures reach, cover and flanking from whichever actor
    # it is handed, and only the payer changes.
    #
    # **The ref is a coined `<parent>:attack` row and not the parent**,
    # because the parent's body conjures -- see `GRANTABLE`'s note. A
    # conjuration whose parent has no such row is simply not offered,
    # which is the honest answer for one nobody has written.
    for (what, cost), _n in _granted(world, actor).items():
        if what != "conjuration_attack":
            continue
        if not encounter.can_spend(actor, cost, purpose="command"):
            continue
        from .components import Conjuration as _ConjA
        from .dsl import _auto_targets as _auto_conj
        from .dsl import usable as _usable_conj

        for subject in sorted(
            eid for eid in world.having(_ConjA)
            if (got := world.get(eid, _ConjA)) is not None and got.by == actor
        ):
            held = world.get(subject, _ConjA)
            swing = _conjuration_swing(held.ref if held is not None else "")
            row = get(swing) if swing else None
            if row is None:
                continue
            # **Aimed by the ACTOR and sourced from the conjuration**, which
            # is the `terrain` branch's split and not the `command` one's.
            # Measured: a conjuration carries no `Side`, so
            # `dsl.candidates` from it returns **0** targets where the
            # caster's own returns 7 -- and `alive()` is False for a thing
            # with no `Health`, so aiming from the subject refuses with
            # *"no targets"*. The caster has the side and the numbers; the
            # conjuration has the square.
            #
            # **`board=True`**, for the reason `_terrain` gives in full: a
            # row that belongs to a thing on the floor is in no
            # `Powers.all`, and that gate would refuse every one of these.
            # It exempts that gate alone -- the prohibitions and usage bans
            # still apply.
            ok, _why = _usable_conj(world, actor, row, board=True)
            if not ok:
                continue
            spot = world.get(subject, Position)
            if spot is None:
                continue
            where = frozenset(spot.spans or {spot.square})
            try:
                caught, aimed = _auto_conj(world, actor, row, None, 0, 0, where)
            except Exception:
                caught, aimed = [], None
            if not caught:
                continue
            out.append(Action(kind="conjuration_attack", cost=cost,
                              ref=swing, origin=aimed, source=where,
                              targets=tuple(caught), subject=subject))

    # **Shedding light, which is an action and not a standing effect.**
    # `f2117`'s card gives the character the *option*; a row that simply
    # called `c.light` would light the board for the whole encounter and
    # never ask. The radius is the grant's square count, so the card's
    # "out to 4 squares" is `c.grant_action("shed_light", MINOR,
    # squares_=4)` and this does not restate it.
    #
    # Offered only while the light is not already shed, because the hold
    # is what the free action ends and two of them would want two
    # endings.
    # **Switching a familiar's mode, which is a printed MINOR for anybody
    # who has one.** Unlike `shed_light` above, this action exists
    # without a feat -- `c.familiar_mode` has always been able to do it
    # and nothing put it on the menu, so `f2258`'s "a free action instead
    # of a minor" had no cost to cheapen. #1472.
    #
    # **Dragging what you already hold, which is a granted action and not a
    # flag on the grab.** `f970b` prints "while you have the target grabbed
    # you can pull it 1 square as a minor action", and the marker for it
    # named `c.grab(pull_as_minor=)` -- a parameter on the hold. It cannot
    # be one: the clause is **a line in the action menu**, so a kwarg would
    # have had to grow its own entry here anyway and would only have hidden
    # where the work is. #888, split out of #560.
    #
    # One option per (victim, destination), because which square the victim
    # is dragged to is the puller's choice and the whole point of the line
    # -- the same reasoning `forced_squares` records for a push.
    from .movement import forced_squares
    from .types import Forced

    for (what, pull) in _granted(world, actor):
        if what != "pull_grabbed":
            continue
        if not encounter.can_spend(actor, pull):
            continue
        for victim in sorted(
                world.relations.targets(Relation.GRABBED_BY, actor)):
            spot = world.get(actor, Position)
            if spot is None:
                continue
            for dest in sorted(forced_squares(
                    world, victim, spot.square, Forced.PULL)):
                out.append(Action(
                    kind="pull_grabbed", cost=pull,
                    targets=(victim,), dest=dest, path=(dest,),
                ))
    # **And the two granted SLIDES, which are the same shape and a
    # different verb.** A pull must end nearer the puller; a slide names no
    # direction, so the destinations are every square the victim could be
    # forced to. `#1305` is why these are two words and not one:
    # `f1255b`'s victim is the creature it has grabbed and `p1471`'s is the
    # creature under its own effect, and those are different relations.
    #
    # `forced_squares` is asked with `Forced.SLIDE`, so the "must end
    # nearer" filter the pull needs is not applied to either.
    #
    # **A positive `what in (...)`, which is not a style choice.**
    # `drivers.granted_words` greps this file for `what == "<word>"` or
    # `what in (...)` to prove each granted word is consulted, and it
    # caught two earlier drafts of this: a loop over a tuple of words hid
    # the read entirely, and `what not in (...)` is invisible to the same
    # regex. Writing the test the way every other reader here writes it is
    # both what the gate asks for and the clearer form.
    #
    # The gate not seeing `not in` is a real narrowness, left alone
    # deliberately: widening it to accept an exclusion list would let a
    # word count as read because it appears in a list of words being
    # *skipped*, which is the bug this gate exists to catch.
    #
    # **Two literal constructions, not one `kind=what`.**
    # `drivers.kinds_named` asserts that **exactly one**
    # `Action(kind=...)` in this file takes an expression rather than a
    # constant -- `_manoeuvres`, off a granted word -- because that is a
    # blind spot in the grep it derives the action vocabulary from, and a
    # second one would not be covered by the union it builds. The first
    # draft of this used the loop variable and made it two, which the rule
    # caught on the next full run. Written out, both kinds are greppable
    # constants and the vocabulary stays derivable from the code.
    #
    # **Two gates to satisfy, and they pull in opposite directions.**
    #
    # `drivers.granted_words` greps this file for `what == "<word>"` or
    # `what in (...)` to prove every member of `GRANTABLE` is consulted --
    # so each word needs an explicit comparison, and a `what not in (...)`
    # guard is invisible to it. `drivers.kinds_named` greps for
    # `Action(kind=...)` and asserts **exactly one** construction takes an
    # expression rather than a constant, because a non-constant kind is a
    # blind spot in the vocabulary it derives -- so each kind needs a
    # literal.
    #
    # Written out per word satisfies both, and three earlier drafts each
    # failed one of them: a loop over a tuple of words hid the read, a
    # `not in` guard hid half of it, and `kind=what` made a second blind
    # spot. The gates caught all three. #1305, #1309.
    #
    # **A fourth draft failed a different way: it put a word in
    # `GRANTABLE` that nothing grants.** `surge_for_points` (`#1485`) is
    # an offer gated on holding a feat, not a word a card hands over, so
    # it has no `what ==` comparison and cannot have one -- and
    # `granted_words` went red for the whole suite until it came back
    # out. The tell is the direction: `GRANTABLE` is read by `_granted`,
    # so a word belongs here only if some card's `c.grant_action` can
    # name it. `kinds_named` is the gate a new **kind** owes, and it is
    # satisfied by the `Action(kind="...")` literal alone.
    #
    # **`take_object` (`#1641`) is the fifth time, and this paragraph
    # predicted it.** It is an unconditional offer -- the placer of an
    # object its own expended row left, gated on `Scenery.from_power`
    # and `query.lingers` -- so no card's `c.grant_action` names it and
    # it has no `what ==` comparison here. It was added to `GRANTABLE`
    # anyway and `granted_words` went red immediately, reporting
    # `no reader for ['take_object']`. The direction test above is what
    # settles it: a word belongs here only if something can **grant**
    # it, and an offer the engine makes on its own belongs only in the
    # kind vocabulary.
    for (what, cost) in _granted(world, actor):
        if what == "slide_grabbed":
            bond = Relation.GRABBED_BY
        elif what == "slide_subject":
            bond = Relation.SUBJECT_OF
        else:
            continue
        if not encounter.can_spend(actor, cost):
            continue
        spot = world.get(actor, Position)
        if spot is None:
            continue
        for victim in sorted(world.relations.targets(bond, actor)):
            for dest in sorted(forced_squares(
                    world, victim, spot.square, Forced.SLIDE)):
                if bond is Relation.GRABBED_BY:
                    out.append(Action(
                        kind="slide_grabbed", cost=cost, ref="slide_grabbed",
                        targets=(victim,), dest=dest, path=(dest,),
                    ))
                else:
                    out.append(Action(
                        kind="slide_subject", cost=cost, ref="slide_subject",
                        targets=(victim,), dest=dest, path=(dest,),
                    ))
    return out


#: The words `Cast.grant_action` may hand out -- **every one of them read in
#: this file**, which is the whole point of the set living here.
#:
#: `c.grant_action` lays a bonus under `"<what> as <cost>"` and nothing
#: validated the word, so a row could carry one nothing reads: it costs
#: nothing, does nothing, and the row still fires and still audits green.
#: That is #583, which cost nine rows, and it was **still live on one row**
#: when this set was written -- `m3617a3` handed an ally
#: `grant_action("attack", FREE)` and the ally never got an attack, because
#: no reader has ever looked for that word.
#:
#: So the rule is the one #583's own write-up asked for: *"add the reader in
#: `actions` at the same time as the word"*. Adding a word here without a
#: reader below is the same bug with a longer fuse, and
#: `drivers.granted_words` greps this file for the comparison that proves
#: each word is consulted -- planted both ways.
#:
#: `Cast.recast` deliberately does **not** come through `grant_action`: its
#: `what` is a power's ref, not a word, so it builds the same carrier by
#: hand and this set does not constrain it.
#: The label the shed-light hold carries, so the offer can tell whether
#: the light is already out and `_dropping` has one thing to end.
_SHED = "shed light"

GRANTABLE = frozenset({
    "aid_attack", "aid_defence", "command", "dismount", "drag", "escape",
    "instinctive", "mount", "move_zone", "pull_grabbed", "second_wind",
    "shift",
    # **`move_companion` arrived with its reader**, which is the rule
    # this set exists to enforce. `f1336` prints "once per turn, you can
    # move your familiar with a minor action instead of a move action",
    # and nothing offered moving a companion at all -- so unlike `mount`
    # there was no line to re-price. The offer and the `execute` branch
    # are both in this file; the once-a-turn half is `Powers.latched`.
    "move_companion",
    # **`move_conjuration` arrived with its reader**, the same rule.
    # `#1396`: three rows grant a conjuration a move -- `m1003a2`,
    # `m958a3`, `m2295a1` -- and nothing offered moving one at all.
    # `move_zone` is the wrong door and that issue says why: it takes a
    # `Zone`, and a conjuration is an entity with a `Conjuration`
    # component and a `Movement` of its own. The offer and the `execute`
    # branch are both in this file.
    "move_conjuration",
    # **`close_conjuration` arrived with its reader**, the same rule.
    # `#1396`: `m1003a2` prints *"it can close as many as it wishes with
    # a free action"* and nothing offered closing one, so a creature that
    # may hold three portals could never put one away.
    #
    # **A GRANTABLE word rather than `drop_cost` on the hold**, and the
    # distinction is the one `Effect.drop_cost`'s own note draws: a drop
    # cost makes a hold *endable for a price*, where this has to be a
    # thing the creature CHOOSES -- it reaches the action menu, the AI
    # weighs it, and `perform` charges for it. A cost alone reaches
    # none of that.
    #
    # *"As many as it wishes"* is why there is no latch: the offer is
    # emitted per standing conjuration, so closing two costs two free
    # actions and the card's own sentence is the limit.
    "close_conjuration",
    # **`conjuration_attack` arrived with its reader**, the same rule.
    # `#1396`: two rows print *"it can make another attack with the
    # sphere by spending a standard action"* and nothing offered one.
    #
    # **The subject cannot be the parent row**, which is the whole
    # difficulty: `command`'s branch runs `dsl.use` on the subject's own
    # ref, and a conjuring row's body *conjures* -- so re-running
    # `m2295a1` puts a second sphere on the board. The attack is
    # therefore a **coined row** of its own, `<parent>:attack`, which
    # does only the swing and measures it `from_=` the standing
    # conjuration. That is the same convention `#1438` landed for an item
    # granting a card printed inside its own block.
    "conjuration_attack",
    # **`shed_light` arrived with its reader**, which is this set's one
    # rule. `f2117` prints *"as a minor action, you can shed bright light
    # out to 4 squares until you end the light as a free action"*, and the
    # row's own comment had already worked out why `c.light` alone is the
    # wrong answer: *"writing it here would shed the light permanently,
    # which is a different and better feat."*
    #
    # So the offer and the `execute` branch are both in this file, and the
    # ending is the hold's own `drop_cost` -- `actions._dropping` already
    # offers a free action to end a hold that names one, so "until you end
    # it as a free action" needs no second word. #1459.
    "shed_light",
    # **`familiar_switch` arrived with its reader too**, and it is the
    # one word in this set whose action already existed as a *verb*.
    # `c.familiar_mode` switches a familiar between active and passive;
    # nothing offered it, so `f2258`'s *"with a free action on your turn
    # instead of a minor action"* had no cost to cheapen. The offer and
    # the `perform` branch are both in this file, the base cost is the
    # printed minor, and the once-a-turn half is `Powers.latched`.
    "familiar_switch",
    # **`move_in_zone` moves the CREATURE; `move_zone` moves the zone.**
    # Two words because they are opposite operations that read alike:
    # `move_zone` is the monster line "as a minor action it can move the
    # zone up to 3 squares", and `p16590` prints "that character can move
    # from one square in the zone to another as a free action", which
    # leaves the zone where it is. Its reader is `_granted_zone` plus the
    # offer below, in this file, which is what this set is for.
    "move_in_zone",
    # **The two granted slides arrived with their reader**, which is the
    # rule this set exists to enforce -- see `_movement` above. They are two
    # words rather than one because the victim comes off a different
    # relation in each: a grab for `f1255b`, `Relation.SUBJECT_OF` for
    # `p1471`. #1305.
    "slide_grabbed", "slide_subject",
    "stand",
    # **`bull_rush` arrived with its reader**, which is the rule this set
    # exists to enforce. `general_l.f2607` prints "you can bull rush in
    # place of a melee basic attack", and the thing that consults it is
    # `policy._granted_in_window` -- the opportunity window, which until
    # then built only `kind="power"` entries. Adding the word alone would
    # have been #583 again: carried, costing nothing, doing nothing, with
    # the row auditing green for the whole life of the fight. #1233.
    "bull_rush",
    # **`teleport` arrived with its reader too**, which is `_teleports`
    # below. Three cards print the same sentence `c.shift_as` already
    # says for a shift -- "you can teleport 3 squares as a move action",
    # "teleport 1 square as a minor action until the end of the
    # encounter" -- and the menu had **no teleport action at all**, so
    # there was nothing for the word to price. #1233.
    "teleport",
})


def _teleports(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Teleports a stance or an item has granted, by destination.

    **The menu had no teleport action at all**, which is why three rows
    carried `c.teleport_as()`. Teleporting is not something a creature may
    simply do -- it is granted, by a power that says so -- so unlike
    `_movement`'s walk there is no unconditional entry here and the list
    is empty for almost every creature.

    `c.shift_as` is the shape this mirrors and `c.teleport_as` the verb:
    both are a standing change to what an action buys, read back here
    rather than doing anything when the row runs.

    **Destinations are not filtered for a clear path, deliberately.**
    That is the whole of what teleporting is: a square it can see and stand
    in, whatever lies between. `reachable` would be the wrong reader: it walks.
    """
    from .grid import spread
    from .query import sees_square
    from .resolve import _mods

    out: list[Action] = []
    pos = world.get(actor, Position)
    if pos is None:
        return out
    unseen = _mods(world, actor, "teleports_unseen", {}) > 0
    for (what, cost), squares in sorted(_granted(world, actor).items()):
        if what != "teleport":
            continue
        if not encounter.can_spend(actor, cost):
            continue
        allowed = _anchored(world, actor, what, cost)
        for dest in sorted(spread(pos.squares, squares) - pos.squares):
            if not world.grid.passable(dest) or world.grid.occupant(dest):
                continue
            if not allowed(dest) or not (unseen or sees_square(world, actor, dest)):
                continue
            out.append(Action(kind="teleport", cost=cost, dest=dest,
                              path=(dest,)))
    return out


def _anchored(
    world: World, actor: int, what: str, cost: ActionType
) -> Callable[[Square], bool]:
    """Where a granted action is allowed to end, per the card that grants it.

    **A granted teleport used to end anywhere in range**, and two rows
    print otherwise: *"you must end the teleportation closer to the
    target"* (`p9432`) and *"to a space adjacent to you"* (`p3464`). The
    unanchored version is strictly stronger than either, so both rows were
    left out rather than written loose.

    `c.grant_action(toward=, beside=)` lays the anchor as a companion
    modifier holding the creature's entity id `+1`; this is the reader.
    Returns a predicate, so the destination loop above stays one `if`.

    **And `_shift_offers` is the second caller**, which it was not for as
    long as this existed. The anchor was written for a granted teleport
    and nothing else asked, so `c.grant_action("shift", ..., beside=)`
    could be laid, read back perfectly by `granted_actions`, and offer
    the whole ring within one square anyway. `f3249` is the row that
    found it -- *"shift to a square adjacent to the enemy"* -- and its
    marker named `actions.shift(must_end_adjacent=)`, a parameter that
    had been here all along pointed at one of the two kinds of going.

    No anchor is every square, which is what every other granting row
    prints and means this is a narrowing rather than a new rule.

    Measured with `grid.distance`, which that module's own docstring calls
    the only place the engine measures a distance -- `query.distance_between`
    takes two entities and a destination is not one yet.
    """
    from .query import granted_actions

    mine = world.get(actor, Position)
    here = mine.squares if mine is not None else frozenset()
    tests: list[Callable[[Square], bool]] = []
    for (key, word), raw in granted_actions(world, actor).items():
        if key != what or raw <= 0:
            continue
        # `granted_actions` partitions on " as ", so the cost half of an
        # anchor key arrives as "minor toward" -- which is exactly why it
        # is invisible to `_granted` and readable here.
        spend, _, anchor_word = word.partition(" ")
        if spend == cost.value and anchor_word == "in_zone":
            from .zones import Zone as _Region

            region = world.get(raw - 1, _Region)
            tests.append(lambda dest, region=region: (
                region is not None and dest in region.squares))
            continue
        if spend != cost.value or anchor_word not in ("toward", "beside"):
            continue
        anchor = raw - 1
        spot = world.get(anchor, Position)
        if spot is None:
            continue
        theirs = spot.squares
        if anchor_word == "beside":
            from .grid import spread as _spread

            ring = _spread(theirs, 1) - theirs
            tests.append(lambda dest, ring=ring: dest in ring)
        else:
            was = min(
                (distance(s, t) for s in here for t in theirs), default=99,
            )
            tests.append(
                lambda dest, was=was, theirs=theirs:
                min((distance(dest, t) for t in theirs), default=99) < was
            )
    if not tests:
        return lambda _dest: True
    return lambda dest: all(test(dest) for test in tests)



def granted_in_window(
    world: World, actor: int, provoker: int
) -> list[Action]:
    """What a feat put in the window that is **not** a power.

    `basic_options` above answers *"you can use <this row> in place of a
    melee basic attack"* and takes power refs, which was the whole of
    what this window could offer -- every `Action` it built was
    `kind="power"`. Two cards substitute something that is not a row:

    * `general_d.f942` -- *"you can shift 1 square as an opportunity
      action instead of making a melee basic attack"*
    * `general_l.f2607` -- *"you can bull rush in place of a melee basic
      attack"*

    Both are ordinary menu entries priced at a different action, which is
    exactly what `c.grant_action` says, so neither row needed a new verb
    once the window learned to read one. **This function is the reader**
    that makes `"bull_rush"` worth having in `actions.GRANTABLE` --
    `drivers.granted_words` requires a word and its reader to arrive
    together, and that rule is why the word was not simply added.

    **An option beside the basic, never a replacement for it**, which is
    the same call `basic_options` makes and for the printed reason: *"you
    **can**"*. Both are scored and the policy takes whichever it rates
    higher.

    `shift` is offered per reachable square because that is how
    `actions._movement` offers one, so `perform` needs no new branch for
    either kind -- it already executes `kind="shift"` with a `dest` and
    `kind="bull_rush"` against a target.
    """
    from .movement import reachable
    from .query import can_move

    out: list[Action] = []
    for (what, cost), squares in sorted(_granted(world, actor).items()):
        if cost is not ActionType.OPPORTUNITY:
            continue
        # **Written as `what == "..."` deliberately.**
        # `drivers.granted_words` greps this file for exactly that
        # comparison to prove each `GRANTABLE` word is consulted, and a
        # dict lookup keyed on the pair -- which is what this was first --
        # reads the same value and is invisible to it. Conforming is the
        # cheaper half of the trade: the gate's idiom is a text search by
        # design, because the fault it catches is a word carried with no
        # reader at all.
        if what == "shift" and can_move(world, actor):
            for dest in sorted(reachable(world, actor, squares, kind="shift")):
                out.append(
                    Action(kind="shift", cost=ActionType.OPPORTUNITY,
                           dest=dest, path=(dest,))
                )
        elif what == "bull_rush":
            out.append(
                Action(kind="bull_rush", cost=ActionType.OPPORTUNITY,
                       targets=(provoker,))
            )
    return out



def _granted_zone(
    world: World, actor: int, what: str, cost: ActionType
) -> int:
    """Which zone a granted action was tied to, or -1.

    `c.grant_action(in_zone=)` lays a companion modifier keyed
    `"<what> as <cost> in_zone"` holding the zone's entity id `+1`, the way
    `toward` and `beside` do -- and for the same reason `_anchored` records:
    `Mods` holds ints and an entity id is one, with the `+1` so a zone that
    happens to be entity 0 is not read as "no zone".

    **A separate word rather than `toward`**, which would have stored and
    read back perfectly and then been measured as a distance by `_anchored`.

    Returns -1 rather than 0 for "no zone", because 0 is a legal entity id.
    `granted_actions` partitions its key on `" as "`, so the cost half
    arrives as `"free in_zone"` -- invisible to `_granted`, readable here.
    """
    from .query import granted_actions

    for (key, word), raw in granted_actions(world, actor).items():
        if key != what or raw <= 0:
            continue
        spend, _, anchor_word = word.partition(" ")
        if spend == cost.value and anchor_word == "in_zone":
            return raw - 1
    return -1


def _cheap_aid_open(
    world: World, actor: int, what: str, cost: ActionType
) -> bool:
    """Is the **cheaper** aid still available, per the card that granted it?

    `f3535`: *"once per round, you can use the aid defense action as a
    minor action, but only if the chosen ally is bloodied."* Two
    narrowings on one granted option, and only one of them belongs here.

    **"Once per round" belongs at the offer**, because an option taken
    once and still listed is strictly more generous than the card. It is
    a latch, not a count on the grant -- `c.grant_action` carries squares
    rather than uses, which is the call `_shift_offers`' own note records
    for `move_companion` one screen up, so there is one answer to "has
    this been spent" rather than a second.

    **"Only if the chosen ally is bloodied" belongs at the offer too, but
    only as *satisfiability*.** Aid is offered per adjacent **enemy** and
    the ally is chosen when it resolves -- `_manoeuvres` says why, and it
    is deliberate: the cross product would put a dozen near-identical
    entries on one menu. So the honest gate here is "is there anybody
    this could legally help", and `execute` is what holds the choice to a
    bloodied ally. Offering the minor with no bloodied ally on the board
    would be an option that cannot be taken.

    The standard action is untouched either way. Both narrowings are on
    the granted cost, which is what keeps this a narrowing of an option
    rather than a change to the printed manoeuvre. `#1470`.
    """
    from .cast import Cast as _CastFor
    from .query import allies as _allies
    from .query import bloodied as _bloodied

    asker = _CastFor(world=world, me=actor, ref=f"actions:{what}")
    if _granted_flag(world, actor, what, cost, "once_a_round") and (
        asker.latched(f"{what} as {cost.value}")
    ):
        return False
    if _granted_flag(world, actor, what, cost, "bloodied_ally"):
        return any(
            alive(world, a) and _bloodied(world, a)
            for a in _allies(world, actor)
        )
    return True


#: The ref the surge-for-points offer builds its `Cast` under, and so the
#: first half of its `World.latches` key. Named once because the offer, the
#: `perform` branch and the peek below all have to agree on it.
_SURGE_POINTS = "actions:surge_for_points"


def _surge_for_points_open(world: World, actor: int) -> bool:
    """`f3625`'s second clause: *"once per encounter, as a minor action, you
    can lose a healing surge to gain 2 power points that expire at the end
    of your turn."*

    **An offer, not a granted row, and that is the correction the marker
    needed.** The row carried `c.grant_inline()` on the reading that this
    is "a card printed inside the feat with no ref of its own" -- but the
    printed sentence has no target line and no attack: it is a *minor
    action*, which is what this file offers. So nothing has to be coined.
    `#1484` is the ref question the other three rows on that symbol really
    do wait on; this row never did.

    **Peeks `World.latches` rather than calling `c.once_per_board`.** That
    verb is the right store and the wrong direction for a menu: it returns
    True the first time and *consumes* on asking, so building the offer
    with it would spend the encounter's one use merely by listing it.
    `perform` does the consuming, which is the only place a use should be
    spent.

    The surge is checked because the card spends one. **A `PowerPoints`
    component is deliberately NOT checked**, and the first draft of this
    gate did check it -- on the reasoning that `c.gain_points` "clamps
    into a pool that has to exist". That is true of the plain call and
    false of this one, which the verb's own docstring says outright:
    `expiring=` *"hands points over from outside the pool, so a character
    already at `maximum` must still take them"*, landing them in
    `PowerPoints.temporary`, and `Cast._pool` creates the component when
    it is absent. So the check refused a holder for whom the clause works
    perfectly -- measured on the audit board, which deals `f3625` to a
    character carrying no pool and had the offer closed.
    """
    from .cast import Cast as _Cast
    from .components import Health as _Health

    if (_SURGE_POINTS, actor) in world.latches:
        return False
    health = world.get(actor, _Health)
    if health is None or health.surges <= 0:
        return False
    return bool(_Cast(world=world, me=actor, ref=_SURGE_POINTS).feat("f3625"))


def _trading(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """One resource spent to get another, which is nobody else's category.

    `f3625` is the one card so far: a surge for 2 expiring power points.
    It is neither `_recovery` (which spends a surge to *heal*, and this
    heals nothing) nor `_spending` (a one-shot `Item` in somebody's hand).

    **Its own function because the first draft put it in `_movement`, and
    that was a bug rather than untidiness.** `_movement` returns early for
    a prone creature -- correctly, since a printed line bars shifting --
    so every offer appended after that point is withheld from anybody
    lying down. Measured: standing, the offer appears; prone, it does
    not, and nothing about being prone stops a character losing a surge.
    `hang_up` and `familiar_switch` are in the same place and have the
    same bug; moving those two changes a committed menu's order and so
    owes a replay re-record, which is `#1486` rather than this commit.
    """
    if not (_surge_for_points_open(world, actor)
            and encounter.can_spend(actor, ActionType.MINOR)):
        return []
    return [Action(kind="surge_for_points", cost=ActionType.MINOR)]


def _lit_worn(world: World, actor: int) -> frozenset[str]:
    """Worn items this creature has lit, and so could hang up. `#1475`.

    A worn ref whose own light is standing -- `c.illuminate` labels its
    hold with the row that laid it, and the lantern's row is the item's.
    Empty for everybody wearing nothing lit, which is every creature on
    every board until a row lights something it wears.
    """
    from .components import Gear as _Gear

    gear = world.get(actor, _Gear)
    if gear is None or not gear.worn:
        return frozenset()
    # Most worn items lay some effect on their wearer. #2795.
    lit = {e.by for e in world.effects.of(actor) if e.by and any(
        mod.what in ("light_radius", "dim_radius") for _, mod in e.mods)}
    return frozenset(
        m.ref for m in gear.worn.values()
        if any(by.startswith(m.ref) for by in lit)
    )


def _switch_open(world: World, actor: int, cost: ActionType) -> bool:
    """Is a familiar-mode switch still available this turn? `#1472`.

    `f2258` prints *"you can do so only once per turn"*, and that limit
    rides the **granted** cost: the printed minor action carries no such
    cap, so a creature paying the ordinary minor may switch as often as
    it has minors. Scoped the way `f3535`'s two narrowings are, and for
    the same reason -- the card narrows the option the feat adds, not the
    action everybody has.

    A latch, not a count on the grant, which is this file's recorded call
    for `move_companion`: `c.grant_action` carries squares rather than
    uses.
    """
    from .cast import Cast as _CastFor

    # **No early return for the printed minor, and a plant proved one
    # would be dead.** The flag is keyed per cost -- the grant writes
    # `"familiar_switch as free once_a_turn"` -- so asking about the
    # minor answers False by construction and the cap cannot reach it.
    # An `if cost is MINOR: return True` guard above this read as
    # defensive and changed no arm when removed, which is this repo's
    # test for a guard worth carrying.
    if not _granted_flag(world, actor, "familiar_switch", cost, "once_a_turn"):
        return True
    asker = _CastFor(world=world, me=actor, ref="actions:familiar_switch")
    return not asker.latched("familiar_switch", per_turn=True)


def _granted_flag(
    world: World, actor: int, what: str, cost: ActionType, word: str
) -> bool:
    """Does a granted action carry this narrowing? `#1470`.

    `c.grant_action(bloodied_ally=, once_a_round=)` lays a companion
    modifier keyed `"<what> as <cost> <word>"`, the way `toward`,
    `beside` and `in_zone` lay theirs; this reads the flag back.

    **A flag rather than a value**, which is the one difference from
    `_anchored` and `_granted_zone`: those carry an entity id `+1`
    because `Mods` holds ints and 0 is a legal id. There is nothing to
    carry here, so the modifier is 1 and its presence is the answer.

    `granted_actions` partitions its key on `" as "`, so the cost half
    arrives as `"minor bloodied_ally"` -- invisible to `_granted`, which
    is what keeps the narrowing from reading as a second grant at a cost
    nobody prints.
    """
    from .query import granted_actions

    want = f"{cost.value} {word}"
    for (key, half), raw in granted_actions(world, actor).items():
        if key == what and half == want and raw > 0:
            return True
    return False


def _granted(world: World, actor: int) -> dict[tuple[str, ActionType], int]:
    """`query.granted_actions`, with the cost as an `ActionType`."""
    from .query import granted_actions

    out: dict[tuple[str, ActionType], int] = {}
    for (what, word), n in granted_actions(world, actor).items():
        try:
            out[(what, ActionType(word))] = n
        except ValueError:  # a key that is not an action name is not one
            continue
    return out


def _other_bodies(world: World, actor: int) -> dict[Square, int]:
    """Which square holds which creature, **excluding anyone sharing the
    charger's own space.** #1639.

    `query.squares` answers a rider its **mount's** squares -- Camille's
    ruling, *"they can attack from any square on the horse"* -- so a
    mount's own four squares map to its **rider** in a plain walk of
    `creatures`. The rider then reads as a body standing in the mount's
    path: `_trample_charge`'s `len(crossed) != 1` rejected every line and
    `drivers.trample_charge` went from 27 of 27 to two failures and an
    `IndexError` on the next arm, reporting *"4 charge(s), 0 through the
    body"*.

    **A space test rather than a mount test**, because sharing is the
    property that matters and `movement.step` already names it: a rider is
    *"a sharer like a flyer overhead"*, and a flyer directly above is not
    in a ground charge's way either. Every printed trample is a mounted
    creature's, so the one creature guaranteed to share its space is the
    one it must not be asked to trample.

    Lifted out because both readers of this want the same rule and the
    first fix wrote it into one of them -- `_bodies_on` decides whether a
    charge needs `overrun` at all, so the two disagreeing would offer a
    line and then refuse to walk it.
    """
    from .query import creatures, squares

    ours = squares(world, actor)
    return {
        s: other
        for other in creatures(world)
        if other != actor and not (squares(world, other) & ours)
        for s in squares(world, other)
    }


def _bodies_on(world: World, actor: int, path: list[Square]) -> list[int]:
    """Who is standing on this path, in order. #1057.

    Used to decide whether a trampler's charge needs `overrun` at all. The
    answer is almost always empty -- `_charges` offers ordinary charges
    round obstacles, so only the straight line `_trample_charge` computes
    ever has anybody on it -- and that is the point: a charge that crosses
    nobody must still take its searched path, or every ordinary charge
    would start walking a worse route.
    """
    bodies = _other_bodies(world, actor)
    seen: list[int] = []
    for sq in path:
        who = bodies.get(sq)
        if who is not None and who not in seen:
            seen.append(who)
    return seen


def _trample_charge(
    world: World, actor: int, here: Square,
    lands: frozenset[Square] | set[Square], swing: Any,
    victim: int = -1,
) -> tuple[Square, list[Square], int] | None:
    """The straight line that charges **through** one body, or None. #1057.

    Returns `(destination, the line walked, who got trampled)`.

    The printed clause is one sentence and every clause of it is a
    condition here: *"When charging, the creature can move through one
    Medium or smaller creature's space and make a stamp attack against
    that creature. The creature must end its move in an unoccupied
    space."*

    * **the straight line**, because that is what `movement.overrun`
      walks. A charge's ordinary path comes from `reachable_paths`, which
      searches round obstacles; a trample does not get to search, so the
      geometry is `movement._line` and nothing else;
    * **exactly one** body crossed. Not "at most one" -- a line crossing
      two is a line the card does not permit, so it is not offered rather
      than offered and truncated. And not zero: that is an ordinary charge
      and `_charges` already has it, so offering it here would duplicate
      every charge in the menu;
    * **Medium or smaller**, by `Size.order`, which exists for this
      comparison;
    * **ending somewhere free**, which rules out stopping on the body;
    * and the same three constraints an ordinary charge carries -- within
      the swing's reach of the target, at least 2 squares travelled, and
      every step closing.

    Closest first, because a trample is a charge and a charge takes the
    shortest line it can.
    """
    from itertools import pairwise

    from .components import Position
    from .grid import distance, footprint
    from .movement import _line, cuts_corner
    from .query import speed
    from .types import Size

    mine = world.get(actor, Position)
    if mine is None:
        return None
    # `victim` is who the charge is aimed at, so "+2 to speed when
    # charging an enemy marked by you" reaches the trample line as well as
    # the ordinary one. -1 means the caller did not say, which keeps a
    # gate on `target` correctly false rather than guessing. #1515.
    reach = speed(world, actor,
                  {"charge": True, "target": victim}
                  if victim >= 0 else {"charge": True})
    bodies = _other_bodies(world, actor)
    best: tuple[Square, list[Square], int] | None = None
    for dest in sorted(lands):
        line = _line(here, dest)
        steps = line[1:]
        if not steps or len(steps) > reach or distance(here, dest) < 2:
            continue
        # Every step closes on the target, the same test an ordinary charge
        # makes -- a line that wanders is not a charge however straight it
        # is.
        was = min(distance(here, s) for s in lands)
        closing = True
        for step_at in steps:
            now = min(distance(step_at, s) for s in lands)
            if now > was:
                closing = False
                break
            was = now
        if not closing:
            continue
        crossed = {bodies[s] for s in steps if s in bodies}
        if any(cuts_corner(world, actor, footprint(a, mine.size), footprint(b, mine.size))
               for a, b in pairwise(line)):
            continue
        # The destination must be free. It is in `bodies` when somebody is
        # standing there, and `crossed` would then hold them -- but the
        # test is stated separately because "ends unoccupied" is its own
        # printed sentence and a future change to `crossed` must not
        # silently drop it.
        if dest in bodies:
            continue
        if len(crossed) != 1:
            continue
        victim = next(iter(crossed))
        theirs = world.get(victim, Position)
        if theirs is None or theirs.size.order > Size.MEDIUM.order:
            continue
        if best is None or len(steps) < len(best[1]) - 1:
            best = (dest, line, victim)
    return best


def _charges(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Run at somebody and swing. One option per enemy, not per square.

    A charge is a standard action that spends the move as well, and the printed
    rule puts **two** constraints on the movement that this did not enforce:

    * the move must end **at least 2 squares from where you started** -- "at
      least one square" was what this docstring claimed and the code allowed;
    * **every square of the movement must bring you closer to the target.**

    Then a melee basic attack, or a row that may replace one, or a bull rush, at +1.

    **Both were missing and it was a free bonus rather than a real choice.**
    Measured over sixteen fights before the fix: of 2,112 charges offered,
    **1,072 ended fewer than two squares from the start** -- every one of them a
    single sidestep -- and **986 contained a square that did not close**. A
    creature already adjacent could step one square sideways, stay adjacent, and
    swing at +1, which is strictly better than standing still and attacking. The
    AI took it constantly, which is what a free bonus looks like.

    A charge is simply **unavailable** when no closing path exists -- going round
    a pillar is a move, not a charge -- so the filter is the rule rather than a
    preference.

    Offered per enemy rather than per destination: a dozen squares around one
    target are the same decision, and the shortest legal one is what anybody
    would take.
    """
    from .cast import Cast
    from .charge import SHOVE, runs, swings

    known = world.get(actor, Powers)
    if known is None or not known.basic:
        return []
    if not (encounter.can_spend(actor, ActionType.STANDARD)
            and encounter.can_spend(actor, ActionType.MOVE)):
        return []
    # One option per blow and foe, so the policy scores a swap against the plain swing.
    # The shove is asked with them, since the ways there are the dear part. It is the
    # bull rush of the menu with a run before it: a foe is beside you or it isn't. #2371.
    shover = Cast(world=world, me=actor, ref="manoeuvre:bull_rush")
    out: list[Action] = []
    for r in runs(world, actor, blows=[*swings(world, actor), SHOVE]):
        if r.ref != SHOVE:
            out.append(Action(kind="charge", cost=ActionType.STANDARD, ref=r.ref,
                              targets=(r.foe,), dest=r.dest, path=r.path))
        elif shover._manoeuvrable(r.foe, "bull_rush"):
            out.append(Action(kind="bull_rush", cost=ActionType.STANDARD, ref=r.ref,
                              targets=(r.foe,), dest=r.dest, path=r.path))
    return out


def _releasing(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """*"You can end a grab as a free action."* PHB page 290, and the action
    summary on page 289 lists **End a grab -- Let go of an enemy** under
    FREE ACTIONS.

    **The other half of the printed Sustaining a Grab bullet**, and until now
    the engine had neither half of the grabber's side: `escape.py` clearing
    `GRABBED_BY` on a won escape check was the **only** place a grab ever
    ended. The page gives four ends and this is the second of them; the other
    two -- a release when a condition bars the grabber's opportunity actions,
    and a release on moving away -- are `#1595` and are not built here.

    Offered **per creature held**, so a grabber holding two lets go of one
    and keeps the other. `targets` carries which, because `subject` is an
    effect id elsewhere in this file and a victim is not one.

    Found by chasing `i2393p1`, whose *"until you command it to cease"* had
    no door at all.
    """
    out: list[Action] = []
    if not encounter.can_spend(actor, ActionType.FREE):
        return out
    for victim in sorted(world.relations.targets(Relation.GRABBED_BY, actor)):
        out.append(Action(
            kind="release_grab", cost=ActionType.FREE,
            targets=(victim,), ref="release_grab",
        ))
    return out


def _sustaining(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Keeping a sustained effect going, deliberately.

    Mostly you do not need this: an effect whose action is still unspent
    sustains itself at the end of your turn (`Effects._sustain_by_default`).
    It is here for the two cases where the default is not what you want --
    sustaining early, and choosing which of two effects gets the one minor
    you have.
    """
    out: list[Action] = []
    for eff in sorted(world.effects.live.values(), key=lambda e: e.id):
        if eff.source != actor or eff.sustain_cost is None:
            continue
        if eff.sustained >= world.round:
            continue  # already going this round
        if not encounter.can_spend(actor, eff.sustain_cost):
            continue
        # **A printed Sustain may ask something beyond the action.**
        # `p13804`: *"you must be in the zone to sustain it"* -- and
        # `sustain_cost` says only what it costs. Gated on the offer, not
        # the payout, which is `drop_when`'s reasoning: an offer taken and
        # then refused would spend the action for nothing.
        if eff.sustain_when is not None and not eff.sustain_when(world, actor):
            continue
        out.append(
            Action(kind="sustain", cost=eff.sustain_cost, subject=eff.id, ref=eff.label)
        )
    return out


def _coming_back(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """What a creature off the board may end to come back, if nothing else holds it. #2566."""
    if not can_act(world, actor, ignoring=Condition.REMOVED):
        return []
    return [a for a in _dropping(world, encounter, actor)
            if a.kind == "drop" and world.effects.live[a.subject or 0].drop_while_gone]


def _dropping(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Ending something deliberately, where the printed line allows it.

    "Reverting to your normal form is a minor action" is the shape: the
    effect is yours, it is not going to expire on its own, and stepping out
    of it costs something. Nothing could say that before -- an effect was
    only ever ended by its duration running out.

    **It also hosts the two worn-light offers**, which are neither
    endings nor movements: `shed_light` lights a worn lantern and
    `hang_up` puts it down working. Both lived in `_movement`, which
    returns early for a prone creature, so neither was offered to anybody
    lying down -- `#1486`. They are here rather than in a function of
    their own because `hang_up` genuinely *is* an ending and the pair
    belongs together; splitting them would put one offer about a lantern
    two functions away from the other.
    """
    from .components import Conjuration

    mine = list(world.effects.of(actor))
    # **A conjuration's effect is held by the conjuration**, which has no turn --
    # no `Health`, no `Side`, no initiative slot, deliberately. So an effect that
    # `c.endable` made droppable on a spectral hound was offered to nobody, and
    # "as a standard action you can dismiss it and make a close burst 1 attack
    # centred on its square" had no action to be. Offered to whoever conjured it,
    # which is the only creature the printed line can mean. #296.
    for _eid, conj in world.each(Conjuration):
        if conj.by != actor:
            continue
        held = world.effects.live.get(conj.effect or -1)
        if held is not None and held not in mine:
            mine.append(held)
    # **And an effect whose printed line names THIS creature as the one who
    # may end it**, wherever it sits. The conjuration branch above is the
    # same argument special-cased -- `#296`'s "the only creature the printed
    # line can mean" -- and `Effect.drop_by` is it made general: `p13861`'s
    # domination sits on the prisoner and is ended by the caster, and
    # `m6109a3`'s swallowing sits on the swallowed creature and is ended by
    # the monster. #1304.
    for held in world.effects.live.values():
        if held.drop_by == actor and held not in mine:
            mine.append(held)
    # **A second ender, at its own cost.** One printed line gives two --
    # `p11273`'s caster ends it as a free action and the held creature as
    # a minor -- and `drop_cost`/`drop_by` is a single pair. Collected
    # here so the loop below offers both without knowing which it has.
    # **And an effect whose printed line names a SET rather than a
    # creature.** *"You or an adjacent ally"* -- `i3484x1` -- is any one
    # of a group that changes as people walk, which neither `drop_by` nor
    # a second `drop_also` id can stand for. The predicate is asked for
    # every actor, so it is the collection gate; `drop_when` below is
    # still asked after it.
    for held in world.effects.live.values():
        if (held.drop_any is not None and held not in mine
                and held.drop_any(world, actor)):
            mine.append(held)
    seconds = {
        held.id: held.drop_also[0]
        for held in world.effects.live.values()
        if held.drop_also is not None and held.drop_also[1] == actor
    }
    for held in world.effects.live.values():
        if held.id in seconds and held not in mine:
            mine.append(held)
    out: list[Action] = []
    for eff in sorted(mine, key=lambda e: e.id):
        # The second ender's cost when this actor is that ender, and the
        # row's own otherwise -- so one effect can be free to its caster
        # and a minor to its victim.
        cost = seconds.get(eff.id, eff.drop_cost)
        if cost is None or not encounter.can_spend(actor, cost):
            continue
        # A card that names who may end it doesn't mean whoever it sits on. #2566.
        if (eff.drop_by not in (-1, actor) and eff.id not in seconds
                and not (eff.drop_any is not None and eff.drop_any(world, actor))):
            continue
        # **The condition gates the offer, not the payout.** `Effects.drop`
        # ends the effect before `drop_then` runs, so a payout that refused
        # itself for distance would have ended the thing for nothing. See
        # `Effect.drop_when`.
        if eff.drop_when is not None and not eff.drop_when(world, actor):
            continue
        out.append(
            Action(kind="drop", cost=cost, subject=eff.id, ref=eff.label)
        )
    # **Lighting one, moved here for the same reason and found by the
    # enumeration `#1486`'s close promised.** `shed_light` sat after
    # `_movement`'s prone early return too, so a prone creature could not
    # light a worn lantern -- and lighting one is no more a movement than
    # hanging it up. Measured both ways on one board: standing the offer
    # appears, prone it did not.
    # The cheaper cost **replaces** the minor rather than joining it, for
    # `_manoeuvres`' reason: two entries differing only in what they
    # spend is a choice no player makes the expensive way round.
    for (what, cost), far in _granted(world, actor).items():
        if what != "shed_light":
            continue
        if not encounter.can_spend(actor, cost):
            continue
        if any(e.label == _SHED for e in world.effects.of(actor)):
            continue
        # **The radius is not carried on the `Action`.** That dataclass
        # has thirteen fields and none of them means a distance of this
        # kind; `execute` re-reads the grant with the same `_granted`
        # call, which is one lookup and keeps the menu entry the same
        # shape as every other granted word.
        del far
        out.append(Action(kind="shed_light", cost=cost))

    # **Hanging a lit worn item up, moved here from `_movement`.**
    # `#1486`. It lived beside the other light offers, and `_movement`
    # returns early for a prone creature -- correctly, a printed line bars
    # a prone creature shifting -- so every offer appended after that
    # point was withheld from anybody lying down. Lying down does not stop
    # you putting a lantern on a hook.
    #
    # The cost, which the card prints none for: it is read off this
    # engine's own treatment of putting a light down rather than
    # invented.
    # `i1321x1`'s lantern *"hangs where you leave it"* -- a property, not
    # a priced action -- so the cost is read off this engine's own
    # treatment of putting a light down rather than invented:
    # `shed_light`'s hold carries `drop_cost = ActionType.FREE`, which is
    # the printed *"until you end the light as a free action"*. Same
    # thing one layer over, so the same price. #1475.
    #
    # Offered only to a creature actually wearing something it has lit,
    # which is `Gear.lit_worn` -- otherwise every character would carry
    # an entry for a lantern nobody has.
    for lit in sorted(_lit_worn(world, actor)):
        if encounter.can_spend(actor, ActionType.FREE):
            out.append(Action(kind="hang_up", cost=ActionType.FREE,
                              ref=lit))

    return out


def _wielding(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Drawing a weapon into a free hand. A minor action, as printed.

    **It puts nothing away.** What is in hand is sheathed for a minor of its own or
    let go of for nothing, unless a card prints the two together. #1961.

    Without it a character was stuck for the whole fight with whatever it
    started holding -- which matters now that a power's melee or ranged
    branch is offered on the strength of what is in hand. A ranger who put
    the bow away could never pick it up again.
    """
    from .components import Gear, Weapon

    gear = world.get(actor, Gear)
    # **`< 2` was here and it is the swapping case, not the drawing one.**
    # A character carrying exactly one weapon and holding nothing could
    # never take it back up -- which is word for word the fault this
    # function's own docstring says it exists to fix, "a ranger who put the
    # bow away could never pick it up again", one weapon short of being
    # caught. The `w.ref not in held` filter below already refuses to offer
    # what is in hand, so the guard was both redundant for the common case
    # and wrong for the single-weapon one. #689.
    if gear is None or not gear.weapons:
        return []
    # A minor is the rule; three rows buy their way out of it and
    # `c.draws_free` is what records that. `draws_left` is the "once per
    # turn" half -- spent, the cost goes back to the printed minor rather
    # than the draw going away.
    cheap = gear.draw_cost is not None and gear.draws_left != 0

    def price(w: Weapon) -> ActionType:
        # Priced per weapon, because "draw and attack with a dagger" makes
        # one weapon cheap and leaves the rest at the printed minor.
        if cheap and (not gear.draw_only or gear.draw_only == w.ref):
            return gear.draw_cost or ActionType.MINOR
        return ActionType.MINOR

    held = {w.ref for w in gear.held}
    out = []
    for i, w in enumerate(gear.weapons):
        if w.ref in held or w.end_of:
            continue
        cost = price(w)
        # A free swap is worth more than a second weapon in a light shield's hand. #2106.
        both = gear.draw_swaps and cost == gear.draw_cost and not gear.draw_half
        if not gear.room_for(w) or (both and gear.only_to_hold(w)):
            if gear.swapped_for(w) is None:
                continue
            if not (gear.draw_swaps and cheap and not gear.draw_half):
                if not gear.swaps_minor:
                    continue
                cost = ActionType.MINOR
        if encounter.can_spend(actor, cost):
            out.append(Action(kind="wield", cost=cost, subject=i, ref=w.ref))
    return out


def _letting_go(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Dropping what is in hand. Free, and it lies where the creature stands. #1961."""
    from .components import Gear

    gear = world.get(actor, Gear)
    if gear is None or world.turn != actor \
            or not encounter.can_spend(actor, ActionType.FREE):
        return []
    return [Action(kind="let_go", cost=ActionType.FREE, subject=i, ref=w.ref)
            for i, w in enumerate(gear.weapons)
            if not w.handless and not w.end_of and w.ref not in gear.stowed]


def _strapping(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Taking a shield off, or putting it back on. A standard action. #1961."""
    from .components import Gear

    gear = world.get(actor, Gear)
    if gear is None or not encounter.can_spend(actor, ActionType.STANDARD):
        return []
    if gear.shield and gear._shield_hand(gear.held):
        return [Action(kind="shield_off", cost=ActionType.STANDARD)]
    if gear.shield_off and gear.hands_free:
        return [Action(kind="shield_on", cost=ActionType.STANDARD)]
    return []


def _sheathing(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Putting a held weapon away. A minor action, as printed.

    **Camille's ruling on `#1706`, verbatim:**

      > *"I think we need to make rules for humanoid monsters to actually
      > use the equipment in their statblock. It should follow similar
      > rules to characters. Drawing a weapon is a minor action. Sheathing
      > a weapon is a minor action."*

    Drawing was already offered -- `_wielding`, one function up, at the
    printed minor. **Sheathing was the half with no door into the menu**,
    and the mechanism for it was already written and unreachable:
    `Cast.stow` has existed for the handful of cards that put something
    away, and its own docstring says it is *"only for a card that puts
    something away and takes up nothing"*. Nothing let a creature decide
    to.

    **Why it matters rather than being symmetry for its own sake.** A
    creature carrying three printed weapons holds two of them at most, and
    a Requirement naming the third is unaskable until a hand is free --
    `#1703`'s whole population. `_wielding` can take the third up, but
    `Gear.wield` then chooses what to displace; sheathing is how the
    creature chooses instead.

    **A natural weapon is not offered**, for `Gear.wield`'s own reason:
    it is not a thing that can be put down, and stowing one would be
    permanent -- the set persists, so a creature that sheathed its claws
    would never get them back.

    **The last weapon in hand IS offered.** Standing there empty-handed is
    a legal and sometimes wanted state -- a hand is what a Requirement
    naming a free hand reads, and `Gear.hands_free` is what reads it. No
    printed rule says a creature must keep something in its hands.
    """
    from .components import Gear, Weapon

    gear = world.get(actor, Gear)
    if gear is None:
        return []

    def price(w: Weapon) -> ActionType:
        if gear.draw_stows and gear.draw_cost is not None and gear.draws_left != 0 \
                and gear.draw_only in ("", w.ref):
            return gear.draw_cost
        return ActionType.MINOR

    return [
        Action(kind="sheathe", cost=price(w), subject=i, ref=w.ref)
        for i, w in enumerate(gear.weapons)
        if not w.handless and not w.end_of and w.ref not in gear.stowed
        and encounter.can_spend(actor, price(w))
    ]


def _loading(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Reloading an emptied weapon, at the printed minor.

    Offered the way `_wielding` offers a draw, and priced the same way: a
    minor is the rule, `c.loads_free` is what four rows use to buy out of
    it, and `loads_left` is the "once per turn" half -- spent, the cost
    goes back to the printed minor rather than the reload going away.

    Only a weapon in hand and actually empty is offered. Three weapons can
    ever be empty (`query.needs_loading`), so for every other creature in
    the game this returns `[]` after one set lookup. #675, #725.
    """
    from .components import Gear, Weapon
    from .query import needs_loading

    gear = world.get(actor, Gear)
    if gear is None or not gear.unloaded:
        return []
    cheap = gear.load_cost is not None and gear.loads_left != 0

    def price(w: Weapon) -> ActionType:
        # **By group as well as by ref**, which `draw_only` does not need
        # and this does: every card here names "a crossbow", and crossbow
        # is a group of three. Matched the way `Cast.wielding` matches a
        # printed word -- ref, then group -- rather than inventing a third
        # spelling of the same question.
        named = gear.load_only
        if cheap and (not named or named in (w.ref, w.group)):
            return gear.load_cost or ActionType.MINOR
        return ActionType.MINOR

    return [
        Action(kind="load", cost=price(w), ref=w.ref)
        for w in gear.held
        if w.ref in gear.unloaded and needs_loading(w)
        and encounter.can_spend(actor, price(w))
    ]


def _spending(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Eating the seed, expending the scroll -- a one-shot in somebody's hand.

    The creature spending it is generally not the creature that made it, and
    the payout is printed on the maker's row with the maker's numbers, so
    this cannot be a granted row: it is an `Item`, and the action to spend
    it is offered here or nowhere.
    """
    from .components import Item

    out: list[Action] = []
    for eid, item in sorted(world.each(Item)):
        if item.owner != actor or item.uses <= 0 or item.spend is None:
            continue
        cost = ActionType(item.cost)
        if not encounter.can_spend(actor, cost):
            continue
        out.append(Action(kind="item", cost=cost, subject=eid, ref=item.ref))
    return out


def _terrain(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """The board's own powers: a region a creature standing by it may use.

    **The printed shape, which is why this is an offer and not a verb.**

        Single-Use Terrain
        Standard Action      Requirement: You must be adjacent to the <x>.
        Check: Athletics check (hard DC) to shove the rock.

    Nobody owns it and nobody casts it. It is on the floor, and any creature
    that can reach it may spend an action on it -- so the only place it can
    enter the game is the action menu, the same route `move_zone` takes and
    for the same reason. 24 rows print this and **none of them could be
    written**: `usable` refuses a row that is in no `Powers.all`, which is
    every one of these. #980.

    **In *or* adjacent to, which is both printed wordings.** 16 of the 24
    say *"you must be adjacent to"* and 4 say *"in"* or *"on"*; `spread(sq,
    1)` covers both, and a creature standing in the region is adjacent to
    its own square by that reckoning. The remaining 4 print a requirement
    this cannot express (one wants a free hand, one a specific carried
    item) and those rows carry a marker rather than being offered wrongly.

    **The cost comes off the row's header, not from a constant.** 19 of 24
    are a standard action and 5 are not -- 2 minor, 2 move, 1 free -- so a
    hard-coded `STANDARD` would be wrong on a fifth of them. That is the
    header-is-data rule: the UI and the AI both price this entry without
    running the body, so the cost has to be declared.

    **`usable` is asked, with `board=True`.** That is what keeps a `todo=`
    row out of the menu, and it applies every prohibition about the *user*
    -- a creature barred from fire powers may not tip a brazier over. What
    it does not check is the feature's own limit, which is
    `Zone.power_spent` and is checked here: a spent single-use feature is
    not offered, and `perform` is what spends it.

    **This read `power_uses < 0` and so checked nothing.** `#1126`: a
    single-use feature decrements to 0, 0 is the value that means *no
    limit*, and nothing writes a negative -- so the gate passed a spent
    feature for ever and the sentence above was false for as long as it
    had been written down.

    **`targets` are enumerated now, which is `#1108`.** They used to be
    left empty on the reasoning that *"the row's own header carries its
    range and target line, so the attack is aimed by `dsl.use` the way
    every other row's is"*. True about the aiming, and it cost the AI the
    whole payoff: `doctrine`'s hit-point-swing loop walks
    `action.targets`, so an offer with none reads as worth nothing and a
    terrain power lost to **ending the turn by 0.001**.

    What is enumerated is **the decision the engine is going to make**, not
    an estimate of it: `perform` calls `dsl.use` with this same `origin`
    and `source`, and `_auto_targets` is deterministic, so the priced
    targets are the resolved ones. That is the whole argument for doing it
    here rather than offering one entry per placement -- which would also
    have re-opened `#1127`'s decision that a close blast is offered with no
    aim at all.

    They can go stale between the menu being drawn and the action being
    taken -- another creature's reaction, a slide -- which is already true
    of every `_aimings` offer and is why `perform` re-resolves rather than
    trusting them.

    The zone is still not carried on the `Action` -- `perform` finds it
    back by ref, for the reason the `move_zone` note gives: a field on
    `Action` widens a structure two readers consume without running
    anything.
    """
    from .dsl import _auto_targets, get, reach_of, usable
    from .zones import Zone

    out: list[Action] = []
    here = world.get(actor, Position)
    if here is None:
        return out
    # Every square the actor could be reaching from -- its own and the eight
    # around it. Compared against the zone's squares rather than walked per
    # square of the region, because a region is much the larger of the two.
    for _eid, zone in world.each(Zone):
        if not zone.power or not zone.squares or zone.power_spent:
            continue
        reach = max(1, zone.power_reach)
        near = {here.square} | set(spread({here.square}, reach))
        if not (near & zone.squares):
            continue
        p = get(zone.power)
        if p is None:
            continue
        if not encounter.can_spend(actor, p.action):
            continue
        ok, _why = usable(world, actor, p, board=True)
        if not ok:
            continue
        # **The attack comes out of the feature, not out of the user.** The
        # printed lines are "making an attack in a close blast 3" and "one
        # creature you choose in a close burst 5" -- both centred on the
        # thing on the floor, which may be five squares away. `Action.origin`
        # is what `dsl.area_of` reads for exactly this, so a blast aimed off
        # the user's own square would be the wrong squares rather than a
        # missing feature.
        #
        # Nearest square of the region, because a feature a creature is
        # standing beside is the one it is reaching for, and the printed
        # requirement is about that adjacency.
        # **`source` says where it comes out of; `origin` says where it is
        # aimed. They are different squares and this used to pass one for
        # both.** `#1127`.
        #
        # `area_of` reads `origin` as the **aim point** and builds the
        # shape from `source` -- so for a close blast the feature's own
        # square is never a legal aim (the placements are the ring two out
        # from it), `candidates` returned `[]`, and nine rows resolved with
        # no targets while reporting a successful use. Measured from a
        # feature two squares away: 16 legal placements, the best giving 5
        # targets, against 0 for the feature's own square.
        #
        # So a blast is offered with **no** origin and `_auto_targets`
        # picks the placement that catches most, which is what it does for
        # every other area power. An `area_burst` keeps the feature square,
        # because there `origin` really is the centre; a `close_burst`
        # ignores it and is centred by `source` alone.
        nearest = min(zone.squares, key=lambda sq: distance(here.square, sq))
        aimed_from_feature = reach_of(world, actor, p, 0, 0).kind == "close_blast"
        aim = None if aimed_from_feature else nearest
        here_from = frozenset(zone.squares)
        # **What `dsl.use` will pick, asked the same way it will ask.**
        # `#1108`. Wrapped because a geometry read on a half-built board can
        # raise and an offer must not: a menu that throws is worse than one
        # priced at nothing, which is what this is fixing.
        try:
            caught, _aimed = _auto_targets(world, actor, p, aim, 0, 0, here_from)
        except Exception:
            caught = []
        out.append(Action(kind="terrain", cost=p.action, ref=zone.power,
                          origin=aim, source=here_from,
                          targets=tuple(caught)))
    return out


def _picking_up(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Taking something up off the floor. A minor action, as printed.

    `Cast.disarm` has always dropped a weapon into a square as an `Item`
    with `owner=0`, `uses=0` and no `spend` -- which makes it invisible to
    `_spending`, the only thing that ever looked at an `Item`. So a
    disarmed weapon lay there permanently and nothing in the game could
    reach it, including the creature it had just been taken from.
    `docs/blocked.json`'s `cf:swordmage-f0` is the printed line that
    noticed: calling a bonded blade back to hand had no state to change.
    """
    from .components import Gear, Item, Position
    from .query import can_wield, squares

    out: list[Action] = []
    cost = ActionType.MINOR
    if not encounter.can_spend(actor, cost):
        return out
    here = squares(world, actor)
    for eid, item in sorted(world.each(Item)):
        if item.owner or item.weapon is None:
            continue
        where = world.get(eid, Position)
        if where is None or where.square not in here:
            continue
        # **The glossary's size refusals, read at the one place a
        # wrong-sized weapon can reach a hand.** `query.can_wield` holds
        # the three printed ones (PHB 220, Camille's call on `#1241`) and
        # had **no production caller at all** -- `Gear.melee`'s note says
        # so, and three content notes explained the model as *"correct and
        # inert today"* because nothing hands out a wrong-sized weapon.
        #
        # Taking one off the floor is exactly that, and it is the door the
        # three notes said did not exist: they read *"`c.pick_up()` does
        # not exist"*, written before it did.
        #
        # **Not offered rather than refused on use**, because the menu is
        # the place a refusal is free: a creature that cannot use the
        # thing has no reason to spend a minor picking it up, and
        # `_hiding`'s gate is the same shape one action over.
        gear = world.get(actor, Gear)
        if can_wield(world, actor, item.weapon) \
                or gear is None or not gear.room_for(item.weapon):
            continue
        out.append(Action(kind="pick_up", cost=cost, subject=eid, ref=item.ref))
    return out


def _picking(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Open Lock: a **standard action, adjacent to the lock**.

    The printed rule, and the engine offered no such action -- so half of
    `f3447` ("+4 to Thievery to open locks") had nothing to be a bonus to.
    That row was re-aimed three times, twice at the wrong gap: it was filed
    as a check not knowing what it was *for*, and the rules say these are
    named actions rather than purposes. #786, on Camille's #735 call. The
    sleight-of-hand half is deferred to the story engine, #787.

    **No board carries a lock today**, so this is legal nowhere until
    terrain grows one -- `Grid.locked`'s note says so, and the honest
    reading of the action being unreachable is that, not that the rule is
    broken. `drivers.open_lock` fills the map itself, which is how the rule
    is driven at all.

    Not in `GRANTABLE`: no card changes the cost of this one, and
    `c.grant_action`'s docstring is explicit that a word with no reader is
    carried, costs nothing and does nothing.
    """
    from .query import squares as occupies
    from .query import works_doors

    hung = [d for d in world.grid.doors if d.lock and d.shut]
    if not (world.grid.locked or hung) or not encounter.can_spend(
        actor, ActionType.STANDARD
    ) or not works_doors(world, actor):
        return []
    near = world.grid.around(occupies(world, actor), 1)
    return [
        Action(kind="open_lock", cost=ActionType.STANDARD, dest=sq)
        for sq in sorted(world.grid.locked)
        if sq in near and _once_a_door(world, actor, sq, near)
    ] + [Action(kind="open_lock", cost=ActionType.STANDARD, dest=at[0], side=at[1])
         for d in hung if (at := _across(world, actor, d))]


def _across(world: World, actor: int, door: Door
            ) -> tuple[Square, tuple[Square, Square]] | None:
    """The square beyond a door on a line, and the side it hangs on there, for whoever
    stands right at it. #2416."""
    from .query import squares as occupies

    mine = occupies(world, actor)
    return min((((b if a in mine else a), (a, b)) for a, b in door.sides
                if a in mine or b in mine), default=None)


def _nearest(world: World, actor: int, some: Iterable[Square]) -> Square:
    """The square of these nearest the actor, a diagonal being farther."""
    from .query import squares as occupies

    mine = occupies(world, actor)
    return min(some, key=lambda sq: (
        min((x - sq[0]) ** 2 + (y - sq[1]) ** 2 for x, y in mine), sq))


def _once_a_door(world: World, actor: int, sq: Square, near: Iterable[Square]) -> bool:
    """Is this the square to offer its door by? One door is one lock. #1936."""
    door = world.grid.door_at(sq)
    return door is None or sq == _nearest(world, actor, door.squares.intersection(near))


def door_held(world: World, actor: int, door: Door) -> bool:
    """Does more than a hand on the latch stop this creature opening it? #2300."""
    side = world.get(actor, Side)
    if door.stuck:
        return True
    if door.keys is not None and side is not None and side.team is door.keys:
        return False
    return door.barred or world.grid.lock_on(door) > 0


#: What the roll is for, as a row gates a bonus on it and the log tells it. #2300.
BREAK_PURPOSE, SHOVE_PURPOSE, LOCK_PURPOSE = "break objects", "door", "open lock"


def can_open(world: World, actor: int, door: Door) -> bool:
    """Would a minor action open this door for this creature? #2309."""
    from .query import works_doors

    return works_doors(world, actor) and not door_held(world, actor, door)


def break_dc(world: World, actor: int, door: Door) -> int:
    """The Strength DC at which this creature may force this shut door, 0 if it may not.

    An animal can't open one at all, so it may break even a door that isn't held, but
    only by a number the page gives. #2309."""
    from .query import works_doors

    if works_doors(world, actor):
        return _forcing(world, door)[0] if door_held(world, actor, door) else 0
    held = door.barred or world.grid.lock_on(door) > 0
    if door.stuck and not held:
        return door.stuck
    return door.breaks if door.breaks_printed else 0


def _forcing(world: World, door: Door) -> tuple[int, str]:
    """The DC and the purpose: to get a stuck one moving, or to break any other."""
    held = door.barred or world.grid.lock_on(door) > 0
    if door.stuck and not held:
        return door.stuck, SHOVE_PURPOSE
    return door.breaks, BREAK_PURPOSE


def door_odds(world: World, actor: int, action: Action) -> float:
    """The chance that this gets its door out of the way. #2300."""
    from .skills import modifier

    door = world.grid.door_at(action.dest, action.side) if action.dest else None
    if door is None or action.kind == "door":
        return 1.0
    mods = world.get(actor, Mods)
    if action.kind == "open_lock":
        has = modifier(world, actor, "thievery", purpose=LOCK_PURPOSE) + (
            mods.total("open_lock", {}) if mods is not None else 0)
        need = world.grid.lock_on(door)
    else:
        stats = world.get(actor, Stats)
        need, purpose = _forcing(world, door)
        has = stats.half_level + stats.mod(Ability.STR) if stats is not None else 0
        if mods is not None:
            # As `skills.ability_check` adds them up.
            key = f"ability:{Ability.STR.value}"
            ctx = {"actor": actor, "skill": key, "ability": Ability.STR.value,
                   "natural": None, "purpose": purpose}
            has += mods.total(key, ctx) + mods.total("ability_check", ctx)
    return max(0.0, min(1.0, (21 - need + has) / 20))


def _doors(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Opening, shutting and forcing a door beside you. #2300.

    The printed costs: a minor action to open or close one that isn't locked or
    stuck, a standard action with a Strength check otherwise. Nobody shuts one on
    whoever is standing in it. An animal does neither, and may break one the page
    gives a number for. #2309.
    """
    from .query import squares as occupies
    from .query import works_doors

    grid = world.grid
    if not grid.doors:
        return []
    out: list[Action] = []
    near = world.grid.around(occupies(world, actor), 1)
    for door in grid.doors:
        side: tuple[Square, Square] | None = None
        if door.sides:
            hung = _across(world, actor, door)
            if hung is None or door.broken:
                continue
            at, side = hung
            clear = not any(set(grid.bodies(a)) & set(grid.bodies(b)) for a, b in door.sides)
        else:
            beside = door.squares.intersection(near)
            if not beside or door.broken:
                continue
            at = _nearest(world, actor, beside)
            clear = not any(grid.bodies(s) for s in door.squares)
        if door.shut and not can_open(world, actor, door):
            if break_dc(world, actor, door) and encounter.can_spend(actor, ActionType.STANDARD):
                out.append(Action(kind="force_door", cost=ActionType.STANDARD, dest=at,
                                  side=side))
        elif works_doors(world, actor) and encounter.can_spend(actor, ActionType.MINOR) and (
                door.shut or clear):
            out.append(Action(kind="door", cost=ActionType.MINOR, dest=at, side=side,
                              ref="open" if door.shut else "shut"))
    return out


def _mounting(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Getting on, and getting off. Both printed move actions.

    **Offered by default rather than granted by a card**, which is the
    question #749 left open and the mounted-combat rules answered: it is a
    general move action for anybody beside a creature meeting the
    requirements, so `c.grant_action("mount", cost)` is only for a card that
    changes the **cost**. That is why `f2726`'s grant was close to a no-op
    and why its real gift is the size exception, not the action.

    Three rows had no moment at which they could become true. `c.ride` set
    the relation and nothing offered the action, so `m3227a2` and `m3230a2`
    -- whose whole line is "a creature of that size may ride it" -- were
    refused in play rather than merely incomplete.

    **Dismount is a peer, not an afterthought**, and is offered whenever
    mounted. The printed line moves the rider to an adjacent square, which
    `c.dismount` does; a rider carried by its mount is deliberately absent
    from the occupancy index, so clearing the relation without a step would
    leave it nowhere the grid can see.

    One entry per legal mount. `query.may_ride` is the single legality test
    and holds the size rule *and* its exception, so this never asks about
    size itself.
    """
    from .query import adjacent, creatures, may_ride

    out: list[Action] = []
    costs = {ActionType.MOVE} | {
        cost for (what, cost) in _granted(world, actor) if what == "mount"
    }
    for cost in sorted(costs, key=lambda a: a.value):
        if not encounter.can_spend(actor, cost):
            continue
        for beast in sorted(creatures(world)):
            if adjacent(world, actor, beast) and may_ride(world, actor, beast):
                out.append(Action(kind="mount", cost=cost, targets=(beast,)))

    off = {ActionType.MOVE} | {
        cost for (what, cost) in _granted(world, actor) if what == "dismount"
    }
    from .types import Relation

    if world.relations.sources(Relation.RIDDEN_BY, actor):
        for cost in sorted(off, key=lambda a: a.value):
            if encounter.can_spend(actor, cost):
                out.append(Action(kind="dismount", cost=cost))
    return out


def _recovery(world: World, encounter: Encounter, actor: int) -> list[Action]:
    from .movement import room_to_stand

    out: list[Action] = []
    # **And a row may forbid standing outright**, which `PINNED` beside it
    # could not say: that is a printed condition with its own card, and
    # `p13705`'s clause is *"cannot stand up until it begins a move action
    # not adjacent to your beast companion"* -- a prohibition that lifts on
    # a **position**. `c.cannot_stand` lays a gated modifier and the gate is
    # asked here, at the moment the creature tries, so the answer tracks
    # where it is rather than when it was knocked down.
    #
    # Asked with the actor in the context like every other gate, so a row
    # can narrow on who is standing as well as on the board.
    held = world.get(actor, Mods)
    pinned_by_a_row = (
        held is not None and bool(held.items)
        and held.total("cannot_stand", {"actor": actor}) > 0
    )
    if (
        is_(world, actor, Condition.PRONE)
        and not is_(world, actor, Condition.PINNED)
        and not pinned_by_a_row
        # Somebody else is in its space and there is nowhere to step. #1884.
        and room_to_stand(world, actor) != []
    ):
        # A move action to stand is the rule; `c.grant_action` is the
        # printed line that changes it ("allies within 3 squares of you can
        # stand up as a minor action"), which had nowhere to go while the
        # cost was written in here as a constant.
        costs = {ActionType.MOVE} | {
            cost for (what, cost) in _granted(world, actor) if what == "stand"
        }
        # "The target must take a standard action to stand up." #2737.
        if held is not None and held.items and held.total("stands_as_standard", {}) > 0:
            costs = {ActionType.STANDARD}
        for cost in sorted(costs, key=lambda a: a.value):
            if encounter.can_spend(actor, cost):
                out.append(Action(kind="stand", cost=cost))
    # Getting out of a grab. A move action by default, and the same
    # `_granted` road `stand` above takes, because "you can use the escape
    # action as a minor action" is a printed line and a constant here left
    # it nowhere to go.
    from .escape import fastened, grabbed, held_tight

    # **Or held fast by something with no grabber** -- a hold carrying an
    # `escape_dc` that names no `GRABBED_BY` pair, which is `i1481p1`'s
    # wall of thorns. Offered through the same door so the cost, the
    # granted-word road and the `Escaped` event are all shared: a row
    # watching for an escape must not have to know which kind it was.
    if ((grabbed(world, actor) and not held_tight(world, actor))
            or fastened(world, actor) is not None) and not (
            held is not None and held.items and held.total("cannot_escape", {}) > 0):
        hold = None if grabbed(world, actor) else fastened(world, actor)
        by = world.get(hold.source, Trap) if hold is not None else None
        costs = {ActionType.STANDARD if by is not None and by.slow_escape
                 else ActionType.MOVE} | {
            cost for (what, cost) in _granted(world, actor) if what == "escape"
        }
        for cost in sorted(costs, key=lambda a: a.value):
            if encounter.can_spend(actor, cost):
                out.append(Action(kind="escape", cost=cost))
    # **"As a minor action it can move the zone up to 3 squares."** Nine
    # monster rows print a line of this shape and none of them offered it:
    # `c.move_zone` has existed and worked, and `c.grant_action` knew four
    # words -- `shift`, `stand`, `escape`, `second_wind` -- so the fifth was
    # *carried*, which its own docstring warns "costs nothing and does
    # nothing". The word needed a reader, which is this. #583.
    #
    # **One entry per zone, and the destination is not enumerated here.**
    # `c.move_zone` already asks `World.decide` for a square when `to` is
    # None, bounded by the granted distance -- so offering every reachable
    # square per zone would both duplicate that and multiply the menu by
    # `spread()`. A creature may hold several zones (`m1003a2` prints "up
    # to three such portals at a time"), so *which* zone is the choice the
    # card actually asks about and it is the one this enumerates.
    #
    # **Its own zones, by `Zone.owner`.** The negative control the family
    # invites is moving somebody else's zone, which none of the four
    # existing granted words can get wrong because none of them takes an
    # object.
    #
    # An aura is refused, which is the printed rule and `c.move_zone`'s
    # own guard -- filtered here as well so the menu does not offer an
    # entry that would return False.
    #
    # The distance is not carried on the `Action`, which the UI and the AI read: `perform`
    # reads it back off the zone, as `c.grant_action(zone=)` laid it.
    from .zones import Zone as _Zone

    for zone, held in world.each(_Zone):
        if held.owner != actor or held.aura is not None or not held.squares:
            continue
        for cost in held.moves:
            if encounter.can_spend(actor, cost):
                out.append(Action(kind="move_zone", cost=cost, targets=(zone,)))

    health = world.get(actor, Health)
    known = world.get(actor, Powers)
    # Second wind is a character's action. Monsters carry surges -- one per
    # tier -- because leader rows spend them ("an adjacent ally can spend a
    # healing surge"), not so that every monster can heal itself for a
    # quarter of its hit points once a fight. Granting the surges without
    # this had them taking second wind the moment they were bloodied.
    if (
        world.get(actor, Build) is not None
        and health is not None
        and health.surges > 0
        and known is not None
        and known.times("second-wind") == 0
    ):
        # A standard by default, and cheaper where a row says so -- the
        # fighter's is a minor. Written the way `stand` above is, because
        # `SecondWind.cost` is read by a feat and a constant here would
        # have made that field permanently a standard.
        costs = {ActionType.STANDARD} | {
            cost for (what, cost) in _granted(world, actor) if what == "second_wind"
        }
        for cost in sorted(costs, key=lambda a: a.value):
            if encounter.can_spend(actor, cost):
                out.append(Action(kind="second_wind", cost=cost))
    # **Total defence.** A basic action anybody may take with a standard, and it was
    # missing from the menu entirely -- so a creature that had closed as far as it
    # could and still could not reach anything had nothing to do but end its turn.
    # Offered to monsters as well as characters: unlike a second wind it spends no
    # resource and no printed line is needed to permit it.
    if encounter.can_spend(actor, ActionType.STANDARD):
        out.append(Action(kind="total_defence", cost=ActionType.STANDARD))
    # **A coup de grace is a standard action anybody may take**, not a property
    # of any power -- and it was offered to nobody. `Cast.coup_de_grace` existed
    # and was reachable only from inside a power body, so the only coups de grace
    # in the game were the two a monster's own card spells out: the AI could never
    # take one and neither could a player. #251.
    #
    # One per adjacent helpless enemy, because the target is the whole decision.
    # Reach 1 rather than the creature's own: the printed action is made in melee,
    # and a row that finishes somebody at range is that row's own business.
    if encounter.can_spend(actor, ActionType.STANDARD):
        from .components import Powers as _Powers
        from .conditions import rules as condition_rules
        from .dsl import get as _get
        from .query import active as conditions_on

        # **The row it will swing is on the action**, which is what lets the
        # policy price it. Scored without a `ref` the option carries only its own
        # premium and none of the damage terms an attack gets, so an ordinary
        # swing at the same creature outscored it -- 9.47 against 7.90 -- and the
        # finisher was offered and never chosen, which is the same outcome as not
        # offering it. With the ref the policy reads the same expected damage it
        # reads for any attack and adds the premium on top.
        known = world.get(actor, _Powers)
        basic = known.basic if known is not None else "mba"
        row = _get(basic)
        if row is None or row.attack is None:
            basic = "mba"
        for foe in quarry(world, actor):
            if not alive(world, foe) or distance_between(world, actor, foe) > 1:
                continue
            if any(condition_rules(c).helpless for c in conditions_on(world, foe)):
                out.append(Action(kind="coup_de_grace", cost=ActionType.STANDARD,
                                  ref=basic, targets=(foe,)))
    return out


def _manoeuvres(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """The three basic manoeuvres anybody may elect: bull rush, grab, aid.

    **The menu offered some of 4e's basic manoeuvres and not others, and
    which made it in looked accidental**: coup de grace and total defence
    were first-class, grab existed as a verb nobody could choose, and bull
    rush and aid another were absent entirely. 26 rows *modify* one of the
    three and none of them makes one, so what was missing was the action and
    not a verb. #501, #510.

    Each is a standard action against an adjacent creature, so the offer is
    one walk over who is next to this one. A bull rush and a grab are
    attacks and respect the printed size rule; the two aid actions are not
    attacks at all and grant outright.

    **Aid is offered per enemy, and the ally is chosen when it resolves.**
    The printed line picks an adjacent *enemy* first -- "it chooses an enemy
    adjacent to it" -- and the ally second, which is the opposite way round
    from how it reads. Offering the cross product of enemies and allies
    would put a dozen near-identical entries on one menu and give `policy/`
    a dozen things to score that differ only in a pick it can make later.
    """
    out: list[Action] = []
    # **A cheaper aid is a granted action, so the standard is not the gate.**
    # f3535 prints "you can use the aid defense action as a minor action",
    # which `c.grant_action` records and `_granted` reads back. Returning
    # early on the standard alone dropped that entry on every turn the
    # standard was already spent -- which is most of the turns a minor
    # action is worth having.
    granted = _granted(world, actor)
    cheap = {
        what: cost
        for (what, cost), _ in granted.items()
        if what in ("aid_attack", "aid_defence")
        and cost is not ActionType.STANDARD
        and encounter.can_spend(actor, cost)
        and _cheap_aid_open(world, actor, what, cost)
    }
    standard = encounter.can_spend(actor, ActionType.STANDARD)
    if not standard and not cheap:
        return out
    # **A grab may reach further than the other two, so the three no longer
    # share one `> 1`.** `i2393x1` prints *"gain reach 2 for purposes of
    # grab attacks"* and `m5648a3` the same clause; both were refused by a
    # literal 1 here that consulted nothing per-creature. Read through
    # `dsl._stretched`, which is the door every other reach increase goes
    # through, with the `as_` the attack context already carries for a grab
    # -- so the modifier is an ordinary gated `c.bonus("reach", ...)` and
    # needs no vocabulary of its own.
    #
    # Bull rush and aid keep the printed 1 deliberately: no card in the
    # tree stretches either, and reading the same stretch for all three
    # would hand a grab-reach item a longer shove as well. #1491.
    from .dsl import _stretched

    grab_reach = 1 + _stretched(world, actor, "melee", {"as_": "grab"},
                                printed=1)
    grabs = standard and hand_for_a_grab(world, actor)
    for foe in quarry(world, actor):
        if not alive(world, foe) or distance_between(world, actor, foe) > 1:
            continue
        if standard:
            out.append(Action(kind="bull_rush", cost=ActionType.STANDARD,
                              targets=(foe,)))
        if grabs:
            out.append(Action(kind="grab", cost=ActionType.STANDARD,
                              targets=(foe,)))
        for what in ("aid_attack", "aid_defence"):
            # The cheaper cost replaces the standard rather than joining it:
            # two entries differing only in what they spend is a choice no
            # player would make the expensive way round, and `policy/` would
            # have to score both.
            cost = cheap.get(what)
            if cost is None and standard:
                cost = ActionType.STANDARD
            if cost is not None:
                out.append(Action(kind=what, cost=cost, targets=(foe,)))

    # **Appended as its own pass rather than widening the loop above.**
    # `legal` promises a deterministic order and `policy/` walks it, so a
    # grab reaching two squares has to ADD an entry without moving the
    # ones already offered -- rewriting the loop's gate reordered bull
    # rush and grab for every adjacent foe in the game, which is a
    # fixture change for a clause two rows print.
    if grabs and grab_reach > 1:
        for foe in quarry(world, actor):
            if not alive(world, foe):
                continue
            apart = distance_between(world, actor, foe)
            if 1 < apart <= grab_reach:
                out.append(Action(kind="grab", cost=ActionType.STANDARD,
                                  targets=(foe,)))
    return out


def _drags(world: World, encounter: Encounter, actor: int) -> list[Action]:
    """Walk up to half your speed and take somebody you hold with you. #2415."""
    from .movement import reachable
    from .query import can_move, can_walk, speed

    held = [who for who in sorted(world.relations.targets(Relation.GRABBED_BY, actor))
            if alive(world, who)]
    pos = world.get(actor, Position)
    if not held or pos is None or not (can_move(world, actor) and can_walk(world, actor)):
        return []
    # A card may make it cheaper, and the cheaper one stands in for the printed.
    costs = [cost for what, cost in _granted(world, actor) if what == "drag"]
    pay = next((cost for cost in (*costs, ActionType.STANDARD)
                if encounter.can_spend(actor, cost)), None)
    if pay is None:
        return []
    ways = reachable(world, actor, speed(world, actor) // 2, kind="walk")
    return [Action(kind="drag", cost=pay, targets=(who,), dest=dest,
                   path=tuple(way))
            for who in held for dest, way in sorted(ways.items()) if dest != pos.square]


# --------------------------------------------------------------------------
# Doing it
# --------------------------------------------------------------------------


def _charge_arrived(
    world: World, actor: int, ref: str, foes: Iterable[int],
    ran_from: Square | None,
) -> bool:
    """Did the run in get there? It *"must end the move at least 2 squares away
    from its starting position"*, and within reach of what it charged."""
    from .query import squares

    pos = world.get(actor, Position)
    if pos is None or (ran_from is not None and distance(ran_from, pos.square) < 2):
        return False
    p = get(ref)
    far = p.reach_of(0).size if p is not None and p.reach else 1
    mine = squares(world, actor)
    return all(
        world.grid.apart(mine, squares(world, foe)) <= max(1, far)
        for foe in foes
    )


def _charge_ends_the_turn(world: World, actor: int) -> None:
    """But "the charge does not end its turn": m3091a3."""
    budget = world.get(actor, Budget)
    if budget is not None and _mods(world, actor, "charge_on", {}) <= 0:
        budget.standard = budget.move = budget.minor = 0


def perform(world: World, encounter: Encounter, actor: int, action: Action) -> bool:
    """Spend the action and carry it out. False if it was not available."""
    bidden = mind(world, actor) != actor
    encounter.acting += 1
    try:
        done = _perform(world, encounter, actor, action)
    finally:
        encounter.acting -= 1
    if done and bidden and action.kind != "end":
        budget = world.need(actor, Budget)      # that was the one, free or not. #2587
        budget.standard = budget.move = budget.minor = 0
    # Whoever gives itself away keeps the good of being hidden until the whole action
    # is over, so not after a reaction inside it.
    if done and not encounter.acting:
        still_hidden(world, actor if action.kind in WALKS else None)
    return done


#: The kinds of action that walk, for the roll to stay hidden.
WALKS = frozenset({"move", "crawl", "run", "jump", "climb"})


def still_hidden(world: World, walked: int | None = None) -> None:
    """Whoever hid by a check and can no longer keep it up is seen again. #2322.

    It takes some cover or concealment from the watcher, though no longer superior or
    total. And whoever `walked` more than 2 squares rolls again. A card that makes
    somebody invisible lasts as long as the card says.
    """
    from .cast import HIDDEN_BY_CHECK, Cast
    from .query import (
        concealment_of,
        cover_between,
        light_concealment,
        moved_this_action,
    )
    from .resolve import _mods

    held: dict[int, set[int]] = {}
    for eff in list(world.effects.live.values()):
        if eff.label.endswith(HIDDEN_BY_CHECK):
            for kind, who, watcher in eff.relations:
                if world.relations.holds(kind, who, watcher):
                    held.setdefault(who, set()).add(watcher)
    for who, watchers in held.items():
        # Hidden by a card as well: the card decides.
        for eff in world.effects.of(who):
            if not eff.label.endswith(HIDDEN_BY_CHECK):
                watchers -= {w for k, s, w in eff.relations
                             if k is Relation.HIDDEN_FROM and s == who}
        bodies = _mods(world, who, HIDE_ALLY_COVER, {}) > 0
        for watcher in sorted(watchers):
            ctx = {"attacker": watcher, "target": who, "walked": walked}
            if not (_mods(world, who, HIDE_OPEN, ctx) > 0
                    or cover_between(world, watcher, who, ranged=bodies)
                    or concealment_of(world, who, {"attacker": watcher, "target": who})
                    or light_concealment(world, watcher, who)):
                world.relations.clear(
                    Relation.HIDDEN_FROM, who, watcher, "out in the open")
                watchers.discard(watcher)
        if who == walked and watchers and moved_this_action(world, who) > 2:
            cast = Cast(world=world, me=who, ref="hide")
            eyes = {w: cast.passive("perception", of=w) for w in watchers}
            _, total = cast._stealth_roll(max(eyes.values()))
            for watcher in sorted(w for w, sees in eyes.items() if sees > total):
                world.relations.clear(Relation.HIDDEN_FROM, who, watcher, "heard")


def _perform(world: World, encounter: Encounter, actor: int, action: Action) -> bool:
    from .events import Note
    from .movement import walk
    from .query import legs

    if action.kind == "end":
        return True
    from .components import Gear as _Gear

    gear = world.get(actor, _Gear) if action.weapon else None
    if gear is not None and gear.aiming != action.weapon:
        with gear.taking(action.weapon):
            return _perform(world, encounter, actor, action)
    # **Asked before the action is spent, not after.** `candidates()` filtered
    # these targets when the action was offered, but the board can move in
    # between -- an interrupt repositions somebody, and the aim goes stale. If
    # the swing is then refused for reach (#381), spending first would charge
    # the creature a standard action for an attack that never happened, and
    # `Encounter.spend` has no inverse to refund it with. So the legality is
    # re-asked here and a stale aim costs nothing.
    if action.kind == "power" and action.targets:
        from .dsl import _within_reach

        p = get(action.ref)
        if p is not None and not any(
            # No charge exemption needed: a charge is `kind == "charge"`, so it
            # never reaches this branch.
            _within_reach(world, actor, p, t, action.branch, action.augment)
            for t in action.targets
        ):
            return False
    # **`purpose=action.kind`, which is the whole of the threading.** Every
    # action a menu offers is spent here, once, generically -- so one
    # argument gives every kind a purpose and a purpose-restricted grant
    # (`Budget.earmarked`) can pay for the kind it was given for. `#1569`
    # priced this as "threading a purpose from the callers" and there are
    # no callers to thread: the 22 direct `Encounter.spend` sites are rows
    # paying for their own clauses and keep the empty default.
    if not encounter.spend(actor, action.cost, purpose=action.kind):
        return False

    if action.kind == "power":
        from .dsl import use

        p = get(action.ref)
        known = world.get(actor, Powers)
        if (
            p is not None
            and known is not None
            and action.cost is not p.action
            and (action.ref, action.cost) in _granted(world, actor)
        ):
            # A cheaper cast granted by `c.recast`, counted on a key of its
            # own: the row it re-prices is usually an at-will with no uses to
            # spend, and the limit printed is per turn rather than per day.
            key = _recast_key(action.ref, action.cost)
            known.used[key] = _recast_used(world, known, key) + 1
            known.last_round[key] = world.round
        return use(
            world,
            actor,
            action.ref,
            targets=list(action.targets) or None,
            origin=action.origin,
            spend=True,
            opportunity=action.cost is ActionType.OPPORTUNITY,
            branch=action.branch,
            augment=action.augment,
            variant=action.variant,
            weapon=action.weapon,
        )

    if action.kind == "instinctive":
        from .cast import Cast

        if action.subject is None:
            return False
        # Counted before it runs, on the carrier's key, so a body that
        # despawns the creature still spends the round's one use.
        known = world.get(actor, Powers)
        if known is not None:
            key = _recast_key("instinctive", action.cost)
            known.used[key] = _recast_used(world, known, key) + 1
            known.last_round[key] = world.round
        return Cast(world=world, me=actor, ref=action.ref).instinctive(action.subject)

    if action.kind == "command":
        from .components import Companion
        from .dsl import use

        if action.subject is None:
            return False
        beast = action.subject
        if not alive(world, beast) or not can_act(world, beast):
            return False
        if action.cost is not ActionType.STANDARD:
            # A granted cheaper command, counted on the carrier's key the way
            # `instinctive` is. The printed standard needs no counter: the
            # action itself is the limit.
            known = world.get(actor, Powers)
            if known is not None:
                key = _recast_key("command", action.cost)
                known.used[key] = _recast_used(world, known, key) + 1
                known.last_round[key] = world.round
        # "You gave it a command", which `turns._uncommanded` reads so that a
        # creature its owner *did* direct is not also run on instinct at the
        # end of the turn.
        mine = world.get(beast, Companion)
        if mine is not None:
            mine.commanded = world.round
        # `spend=False` because `perform` has already charged the owner, and
        # no `granted_by`: a warlord handing an ally a swing is a different
        # thing with riders of its own, and this swing is the beast's own.
        return use(
            world, beast, action.ref, targets=list(action.targets) or None, spend=False
        )

    # A crawl walks its path like a move, and is a separate `kind` only so
    # that the menu, the log and any row gating on it can tell the two
    # apart -- the squares and the provocation are a walk's. #995.
    # On a mount, all of these are the mount's. #2598.
    mover = legs(world, actor) if action.kind in {*WALKS, "shift"} else actor
    if mover is None:
        return False
    if action.kind in ("move", "crawl"):
        walk(world, mover, list(action.path))
        return True

    if action.kind == "jump":
        from .movement import jump, leaps

        leap = leaps(world, mover).get(action.dest) if action.dest else None
        return leap is not None and jump(world, mover, leap)

    if action.kind == "climb":
        from .movement import climb, climb_offers

        offer = climb_offers(world, mover).get(action.dest) if action.dest else None
        return offer is not None and climb(world, mover, offer)

    if action.kind == "delay":
        return encounter.delay_until(actor, action.subject or actor)

    if action.kind == "hide":
        from .cast import Cast

        # **The check lives in `c.hide(check=True)` now, and the DC was
        # invented here.** `dc=10 + world.round` is a number no card prints
        # and it drifted upward as the fight went on, so hiding got harder
        # the longer you waited for no printed reason. The printed
        # arrangement is Stealth against the watchers' **passive
        # Perception** -- `c.passive` exists for exactly this and says so --
        # plus the movement penalty, which was charged nowhere. #784.
        #
        # A failed check is still a spent minor and nothing else, which is
        # the risk this action has always carried.
        Cast(world=world, me=actor, ref="hide").hide(check=True)
        return True

    if action.kind == "ready":
        from .cast import Cast
        from .dsl import REGISTRY, use
        from .events import EnterSquare

        # **No local import of `Powers`, `When`, `alive` or `enemies`**, all
        # four of which are module-level here. A function-local import of a
        # name used earlier in the *same* function makes it local for the
        # whole body, so importing `Powers` here raised `F823` on
        # `perform`'s power branch three hundred lines above -- and importing
        # `When` silently orphaned the module-level one. `#996` recorded this
        # trap from the previous attempt and `ruff` caught it again here,
        # which is the only reason it is a comment rather than a bug.

        # **The payout is `use(..., opportunity=True)`, not `c.basic`.** A
        # readied action *is* an immediate reaction by the printed rules, and
        # `opportunity=True` is how this engine costs one -- `Cast.opportunity`
        # is a field the attack context reads, so a row saying "+2 AC against
        # opportunity attacks" applies to it. Swinging through `c.basic`
        # instead would land the same damage uncosted and invisible to every
        # row written about reactions.
        # **Its own name, and `held` was shared with two later bindings in
        # this same function.** `strike` below is a closure over it, so
        # `perform`'s other two `held =` lines (an `Effect` and a `None`)
        # are in the same scope -- which `ty` reports as `str | Effect |
        # None` and which is a real hazard rather than a complaint: the
        # closure is invoked long after `perform` returns, and an edit
        # moving either binding above its definition would have it capture
        # the wrong thing silently.
        readied = (world.get(actor, Powers) or Powers()).basic
        power = REGISTRY.get(readied) if readied else None
        if power is None:
            return False

        def strike(ev: object) -> None:
            mover = getattr(ev, "actor", -1)
            # The mover is standing in the square by the time this runs --
            # `movement.step` assigns `pos.square` and places the creature on
            # the grid *before* emitting, so reach is measured to where it
            # arrived and not to where it left. Proven on #996.
            if mover == actor or not alive(world, mover):
                return
            if mover not in enemies(world, actor):
                return
            # **No reach test here, and that is measured rather than
            # assumed.** `use` already refuses an out-of-reach melee swing on
            # its explicit-target arm -- that is `#381`, which found 100 such
            # swings -- and it does so with `_reach_of`, so a reach weapon
            # gets the 2 squares it actually reaches rather than a geometric
            # 1. An explicit `_within_reach` guard here was written first and
            # a plant proved it **dead**: removing it left every assertion in
            # `drivers.readied` green, including the out-of-reach ones.
            #
            # And the hold is not wasted by the refusal, which is the thing
            # that made the guard look necessary. `once` spends the watch on
            # a successful payout, not on being invoked: measured, a foe
            # stepping through three out-of-reach squares leaves the hold
            # live, and only the step into reach consumes it.
            # **Marked as readied, which is what lets a row ride it.**
            # Two monster traits are a bonus on a *readied* attack
            # (`m855a2`, `m933a2`) and their note says the absence exactly:
            # "there is no attack for the bonus to sit on and no way to
            # recognise one". `opportunity=True` is not enough -- it does
            # not tell a readied attack from any other reaction -- so the
            # kind travels in `granted_via`, which rows already read both
            # ways (`ev.granted_via`, `ctx.get("granted_via")`).
            #
            # **Deliberately the action kind and not a ref**, against that
            # field's usual convention: a readied action is an entry in the
            # menu rather than a row, so there is no ref to name. A new
            # `Cast` field would have been the alternative and is the more
            # expensive one -- a field on a repr-carrying dataclass is a
            # fixture re-record.
            use(world, actor, readied, targets=[mover], opportunity=True,
                granted_via="ready")

        # **`SONT` and `once` together are the printed spend rule.**
        # *"If the trigger doesn't occur or you choose to ignore it, you
        # can't use your readied action"* -- so the hold ends at the start of
        # the holder's next turn whether or not it fired, which `SONT` does;
        # and `once` stops one readied attack paying out down a whole line of
        # approaching enemies. A hold that silently persisted would be a free
        # attack every round, which is the `c.watch(once=True)` fault #540
        # already records.
        Cast(world=world, me=actor, ref="ready").watch(
            EnterSquare, strike, until=When.SONT, once=True, label="ready",
        )
        return True

    if action.kind == "search":
        from .cast import Cast
        from .components import Trap

        # **Rolled once against each candidate**, because the DCs differ and
        # one roll of Perception is the character looking around the room --
        # the alternative, a roll per trap, would let a party find the easy
        # trap and miss the hard one off the same look, which is not what
        # one minor action buys.
        #
        # A failed look is a spent minor and nothing else, which is the risk
        # `hide` above already carries.
        looking = Cast(world=world, me=actor, ref="search")
        for eid in action.targets:
            trap = world.get(eid, Trap)
            if trap is None or trap.found or trap.sprung:
                continue
            if trap.perception_dc is None:
                continue
            if looking.check("perception", trap.perception_dc):
                trap.found = True
        # **The action succeeded even when the look did not.** The minor is
        # spent either way, which is what makes searching a risk rather than
        # a free reveal.
        #
        # This used to say a `False` would "hand the minor back". It would
        # not: `perform` spends before it dispatches, so the cost is gone
        # whatever this returns. What a `False` does is make
        # `policy.take_turn` `return`, costing the searcher its standard and
        # move too -- which is the real reason, and a stronger one. Found
        # while writing the disable branch below, by a plant that stayed
        # green against the old claim. #955.
        return True

    if action.kind == "disable":
        from . import traps
        from .cast import Cast
        from .components import Trap
        from .query import adjacent

        # **One trap, one roll**, which is where this parts company with the
        # search above: that one rolls once against every candidate because
        # looking around the room is a single look, and this is a pair of
        # hands on one mechanism. `_disabling` offers an action per trap for
        # the same reason.
        eid = action.targets[0] if action.targets else None
        if eid is None:
            return False
        trap = world.get(eid, Trap)
        if (
            trap is None
            or not trap.found
            or trap.sprung
            or trap.disabled
            or not trap.disable_skill
            or trap.disable_dc is None
            or not adjacent(world, actor, eid)
        ):
            return False
        working = Cast(world=world, me=actor, ref="disable")
        rolled = working.check(trap.disable_skill, trap.disable_dc)
        if rolled:
            traps.disable(world, eid)
        # **A check that misses by 5 or more sets the trap off**, which is a
        # printed general rule and not a per-trap detail. PHB p189, the
        # Disable Trap entry:
        #
        #   > *"Fail by 4 or Less: Nothing happens. You can try again as a
        #   > new action. Fail by 5 or More: You trigger the trap."*
        #
        # This said the opposite -- *"some printed blocks spring the trap on
        # a bad roll and some do not, that is a per-trap detail this engine
        # does not carry a column for"* -- and the per-trap blocks are the
        # ones that print something *different* from the general rule, which
        # is what a countermeasure line is for. Reading them as the only
        # source left a fumbled disarm costing nothing but a standard, and
        # left `p11600` refused in play: its whole trigger is *"your
        # Thievery check triggers a trap"*.
        #
        # The margin comes off the roll rather than from a second test, so a
        # trap with no printed DC cannot be sprung by arithmetic on `None` --
        # the guard above has already refused that case.
        #
        # `by=actor`, and the trap attacks **the fumbler**: the page says
        # "you trigger the trap", so the character with their hands on it is
        # who it goes off at.
        elif trap.disable_dc - getattr(rolled, "total", trap.disable_dc) >= 5:
            traps.go_off(world, eid, actor, by=actor, why="disable")
        #
        # **True, and the reason is `policy`'s turn loop rather than the
        # cost.** `perform` spends before it dispatches, so a `False` here
        # could not hand the standard back if it wanted to -- what it does
        # instead is make `policy.take_turn` `return` outright, costing the
        # creature its **move and minor as well**. A failed disarm must not
        # end a turn. The `search` branch above said this the other way
        # round for #959's whole life and a plant found it: the claim was
        # unfalsifiable, because the cost is gone either way.
        return True

    if action.kind == "action_point":
        from .cast import Cast

        return Cast(world=world, me=actor, ref="action point").action_point(
            ActionType(action.ref or "standard")
        )

    if action.kind == "run":
        # **The penalty is paid only if the running happened.** `walk` returns
        # how many squares were covered and **0** when the creature cannot move,
        # and this threw that away -- so a creature that did not run granted
        # combat advantage until the start of its next turn for nothing, which
        # is worse than the shift case in #246: that one wasted an action, this
        # one hands the enemy a bonus. Found sweeping the other `perform`
        # branches after fixing the shift. #246.
        covered = walk(world, mover, list(action.path), kind="run")
        if not covered:
            return False
        # "You grant combat advantage until the start of your next turn."
        # Unless something says otherwise -- the ranger's stance is the
        # printed exception and turns this off with `run_exposed`.
        # **Two printed consequences, and only one was here.** The action is
        # speed + 2, *a -5 penalty to all your attack rolls* until the start
        # of your next turn, and granting combat advantage until the same
        # moment. The penalty was modelled nowhere, so running was cheaper in
        # this engine than on the page and the policy was scoring it that
        # way. Two rows wait on it and both *change* it, which is why it is a
        # gated `Mod` rather than a number in `resolve`. #669.
        relations = [
            (Relation.GRANTS_CA_TO, actor, e)
            for e in enemies(world, actor)
            if alive(world, e)
        ] if _mods(world, actor, "run_exposed", {}) >= 0 else []
        # "You take only a -2 penalty" -- `i1695x1`. Softening, not a
        # replacement, so two sources cannot fight over which number wins;
        # clamped at 0 because nothing turns the penalty into a bonus.
        paid = max(0, RUN_PENALTY - _mods(world, actor, "run_softened", {}))
        mods = []
        if paid:
            # "No penalty on attack rolls **against your p3069 target**" --
            # `f2165`. Per-target, so the waiver has to be asked at the swing
            # with the attack context rather than when the running happened:
            # `resolve`'s ctx carries `target`, and `run_waived` is an
            # ordinary gated modifier like every other narrow permission here.
            def unwaived(ctx: dict[str, Any]) -> bool:
                return _mods(world, actor, "run_waived", ctx) <= 0

            mods = [(actor, Mod(what="attack", value=-paid, kind="untyped",
                                label="running", when=unwaived))]
        if relations or mods:
            world.effects.apply(
                actor, actor, When.SONT, label="running",
                relations=relations, mods=mods,
            )
        return True

    if action.kind == "charge":
        from .charge import blow, charging, go

        with charging(world, actor, action.ref):
            arrived = go(world, actor, action)
            # The move goes with it, and so does everything else: a charge ends your
            # turn whatever you have left, unless you spend an action point. Spent after
            # the walk, so an opportunity attack on the way in resolves normally.
            encounter.spend(actor, ActionType.MOVE)
            hit = arrived and blow(world, actor, action.ref, list(action.targets), spend=True)
        _charge_ends_the_turn(world, actor)
        return hit

    if action.kind == "teleport":
        # **`movement.teleport`, not `Cast.teleport`.** The verb takes a
        # number of squares and chooses; the menu has already chosen, so
        # this is the placement half and nothing else.
        from .movement import teleport as _tp

        return bool(_tp(world, actor, action.dest)) if action.dest else False

    if action.kind == "shift":
        from .movement import shift

        # **Return what the move returned.** This said `True` unconditionally, so
        # a caller was told the shift succeeded while the creature stood exactly
        # where it was -- the silently-false shape, and `LinearPolicy.act` was
        # being told a wasted action had worked. #246.
        if action.dest is None:
            # A shift with no destination is a malformed option rather
            # than a refused one. Returning False is what every other
            # branch here does with one, and `movement.shift` would have
            # been handed `None`.
            return False
        return shift(world, mover, action.dest)

    if action.kind == "coup_de_grace":
        # The basic attack, with the auto-critical rule on top. A coup de grace
        # is "a standard action to use an attack power against a helpless foe",
        # and an action taken on its own has no row declaring anything -- so the
        # creature's own basic attack is what it uses. #251.
        #
        # `Cast.coup_de_grace` does the rest: it refuses a target that is not
        # actually helpless, it may miss, and a hit is a critical.
        from .cast import Cast
        from .components import Powers as _Powers
        from .dsl import get as _get

        # **Aliased** because a later branch in this function uses `Powers` from
        # its own local import, and binding the bare name here would make it a
        # local for the whole function -- so that branch raised
        # "referenced before assignment" whenever this one did not run.
        # `legal` already worked out which row this swings and put it on the
        # action, including the fallback for a basic that declares no attack
        # line. Trusting it keeps the two in step.
        known = world.get(actor, _Powers)
        ref = action.ref or (known.basic if known is not None else "mba")
        row = _get(ref)
        if row is None or row.attack is None:
            ref = "mba"
        cast = Cast(world=world, me=actor, ref=ref,
                    targets=list(action.targets),
                    target=action.targets[0] if action.targets else None)
        return cast.coup_de_grace()

    if action.kind == "spot":
        from .cast import Cast as _SpotCast
        from .components import STEALTH_RESULT
        from .components import Powers as _SpotPowers
        from .skills import check as _spot_check

        if not action.targets:
            return False
        quarry = action.targets[0]
        # The number to beat is the one the hider ROLLED, not a fresh check
        # and not its passive -- "don't make a new check". A creature hidden
        # by a row rather than by the hide action has no recorded roll, so
        # its passive Stealth stands in: that is the only number available,
        # and refusing to offer the spot at all would make such a creature
        # permanently unfindable.
        theirs = world.get(quarry, _SpotPowers)
        cast = _SpotCast(world=world, me=actor, ref="spot",
                         targets=[quarry], target=quarry)
        recorded = (theirs.charges.get(STEALTH_RESULT)
                    if theirs is not None else None)
        dc = recorded if recorded is not None else cast.passive(
            "stealth", of=quarry)
        found = _spot_check(world, actor, "perception", dc=dc,
                            target=quarry, purpose=SPOT_PURPOSE)
        mine = world.get(actor, _SpotPowers) or world.add(actor, _SpotPowers())
        if not found:
            # "You can't try again unless circumstances change."
            mine.charges[spot_failed(quarry)] = 1
            return True
        # **This pair only.** Being hidden is held per watcher, so a
        # successful spot reveals the quarry to the spotter and to nobody
        # else -- `clear_source` would reveal it to the whole board, which
        # is a different and much stronger outcome than the card gives.
        world.relations.clear(Relation.HIDDEN_FROM, quarry, actor, "spotted")
        return True

    if action.kind == "touch":
        from .events import Touched

        if not action.targets:
            return False
        # Announced and nothing else. What touching a thing *does* belongs
        # to the thing -- `i2208p2` keeps its own clause on a watch -- and
        # a branch that popped conjurations here would be the engine
        # deciding what every row's object is made of.
        world.bus.emit(Touched(actor=actor, thing=action.targets[0]))
        return True

    if action.kind == "send":
        # `Position` is module-level here; importing it locally too makes
        # every earlier read in this function an F823 -- ruff caught it.
        from .components import Commanded
        from .events import ObjectSent

        if not action.targets or action.dest is None:
            return False
        thing = action.targets[0]
        cmd = world.get(thing, Commanded)
        spot = world.get(thing, Position)
        # Re-checked here and not only in the offer. An action is decided
        # before it is performed and the board can move underneath it --
        # the commander can be slid out of tether range by something that
        # interrupts, and a recall ends the effect that `drop`s `Commanded`.
        if cmd is None or spot is None or cmd.by != actor:
            return False
        frm = spot.square
        # **Lift before placing, and only re-place what was indexed.**
        # `Grid.place` only adds, so re-placing without lifting leaves the
        # thing at both squares -- which is exactly how `c.swap` silently
        # broke "does not occupy its square" after its first use.
        #
        # And the re-place is **conditional**, which the driver caught: a
        # thing put down `solid=False` has a `Position` and no entry in
        # `grid.occupants` at all, so an unconditional place made
        # `i3221p1`'s floating gauntlet solid the first time it was sent
        # and the printed *"does not occupy its square"* false from then
        # on, with nothing to notice. Sending a thing must not change what
        # it is.
        was_solid = bool(world.grid.squares_of(thing))
        world.grid.lift(thing)
        spot.square = action.dest
        if was_solid:
            world.grid.place(thing, spot.squares)
        world.bus.emit(ObjectSent(
            actor=actor, thing=thing, frm=frm, to=action.dest,
        ))
        return True

    if action.kind == "diversion":
        from .cast import Cast
        from .components import Powers as _Powers
        from .skills import check as _check

        victims = [t for t in action.targets if alive(world, t)]
        if not victims:
            return False
        cast = Cast(world=world, me=actor, ref="diversion")
        # Spent whether or not it lands, like the feint beside it: "only
        # once per encounter" is about taking the action.
        known = world.get(actor, _Powers) or world.add(actor, _Powers())
        known.charges[DIVERSION_USE] = 1
        # **One Bluff check against every watcher**, which the page states
        # outright: *"A creature can make the check against multiple
        # targets at once, opposing the passive Insight of each target with
        # a single Bluff check."* So the roll happens once and is compared
        # per target, which is why `CheckResult.total` is read rather than
        # the check being made per victim.
        #
        # `dc=` is the easiest watcher, so the announced success means "it
        # fooled at least one". Per-target resolution is the comparison
        # below; the dc is here so a row answering `SkillCheck` sees a
        # number that means something rather than 0.
        insight = {t: cast.passive("insight", of=t) for t in victims}
        bluff = _check(world, actor, "bluff", dc=min(insight.values()),
                       purpose=DIVERSION_PURPOSE)
        # `>=`, which is what `skills.check` itself does with a `dc`:
        # `ev.success = ev.dc <= 0 or ev.total >= ev.dc`.
        fooled = [t for t in victims if bluff.total >= insight[t]]
        if not fooled:
            return True
        # **Who hides is the beneficiary**, `f1270`'s *"create a diversion
        # to hide for one ally ... instead of for yourself"*. The Bluff is
        # the actor's -- it is the actor making the diversion -- and the
        # Stealth is the hider's, which is the reading the printed sentence
        # gives: the ally is the one becoming hidden.
        hider = _bluff_beneficiary(world, actor, cast)
        sneaking = Cast(world=world, me=hider, ref="diversion")
        perception = {t: sneaking.passive("perception", of=t) for t in fooled}
        stealth = _check(world, hider, "stealth",
                         dc=min(perception.values()),
                         purpose=DIVERSION_PURPOSE)
        for t in fooled:
            if stealth.total >= perception[t]:
                # **Until the end of the current turn**, which is the
                # printed duration; the other printed limb -- "until
                # immediately after the hidden creature makes an attack" --
                # is `resolve.attack` breaking it for whoever swung, which
                # `Cast.hide` already relies on.
                sneaking.hide(from_=t, until=When.EOT)
        return True

    if action.kind == "feint":
        # `_Powers` is aliased: a later branch of this same function imports
        # `Powers` too, and a bare name assigned in one branch makes it local
        # to the whole of `execute` -- which ruff's F823 caught as a read
        # before assignment on that other branch.
        from .cast import Cast
        from .components import Powers as _Powers
        from .skills import check as _check

        if not action.targets:
            return False
        victim = action.targets[0]
        # **No row, so no ref**, the same as a manoeuvre: nothing declares
        # the feint, so the `Cast` is built on the action's own name and
        # `c.ref` is what the log and the modifier's label read.
        cast = Cast(world=world, me=actor, ref="feint",
                    targets=[victim], target=victim)
        # Spent whether or not it lands. "Only once per encounter" is about
        # taking the action, and a failed feint is a spent standard the way
        # a failed hide is a spent minor.
        known = world.get(actor, _Powers) or world.add(actor, _Powers())
        known.charges[FEINT_USE] = 1
        # Against **passive** Insight, as the sub-entry prints -- not an
        # opposed Insight check, which is what the general Bluff entry
        # offers for a target actively trying to see through a deception.
        rolled = _check(world, actor, "bluff",
                        dc=cast.passive("insight", of=victim),
                        target=victim, purpose=FEINT_PURPOSE)
        if not rolled:
            return True
        # **Against that target only**, which is why this is
        # `gains_advantage` with a gate rather than `grants_advantage` on
        # the victim: the feinting creature has the advantage, and only
        # when swinging at the creature it fooled.
        # **`on=actor`, and the bare call was wrong.** `Cast._who(None)`
        # returns `self.target`, so without this the modifier lands on the
        # creature that was fooled -- which is `content/CLAUDE.md`'s
        # "commonest single mistake", committed here in engine code.
        # Measured before the fix: the Bluff check succeeded on three of
        # nine seeds and `has_combat_advantage` was False on all nine.
        # **The benefit may go to an ally instead**, which is `f1270`'s
        # *"instead of for yourself"*. `_bluff_beneficiary` answers the
        # actor unless the holder carries `BLUFF_FOR_ALLY` and an eligible
        # ally is picked -- so every creature without the feat keeps
        # today's behaviour exactly.
        gains = _bluff_beneficiary(world, actor, cast)
        cast.gains_advantage(
            lambda ctx: ctx.get("target") == victim,
            on=gains,
            until=When.EONT,
        )
        return True

    if action.kind in ("bull_rush", "grab", "aid_attack", "aid_defence"):
        # **No row, so no ref**, the same as a coup de grace: a manoeuvre is
        # an action taken on its own and nothing declares it. The `Cast` is
        # built on the manoeuvre's own name so `c.ref` says which one this is
        # -- which is what a `Note` and the log read.
        from .cast import Cast
        from .query import allies as _allies

        if not action.targets:
            return False
        foe = action.targets[0]
        cast = Cast(world=world, me=actor, ref=f"manoeuvre:{action.kind}",
                    targets=[foe], target=foe,
                    opportunity=action.cost is ActionType.OPPORTUNITY)
        if action.kind == "bull_rush" and action.path:
            from .charge import charging, go

            with charging(world, actor):
                arrived = go(world, actor, action)
                encounter.spend(actor, ActionType.MOVE)
                cast.charge = True
                pushed = arrived and cast.bull_rush(on=foe)
            _charge_ends_the_turn(world, actor)
            return pushed
        if action.kind == "bull_rush":
            return cast.bull_rush(on=foe)
        if action.kind == "grab":
            return cast.grab_attempt(on=foe)
        # The two aid actions choose the ally here rather than at offer time
        # -- see `_manoeuvres`. With nobody to help, aiding is not an action
        # this creature can usefully take, so it is refused rather than
        # spending a standard action on nothing.
        friends = [a for a in _allies(world, actor) if alive(world, a)]
        # **A card that granted the cheaper aid may have narrowed WHO it
        # helps, and this is the only place that can hold it.** `f3535`
        # prints *"only if the chosen ally is bloodied"*, and the ally is
        # chosen here rather than at offer time -- see `_manoeuvres`. The
        # offer checks only that such an ally exists; this is what stops
        # the minor action aiding a healthy one.
        #
        # **Scoped to the granted cost.** Paying the printed standard
        # action aids anybody, which is the rule for everybody; the
        # narrowing rides the option the feat added.
        from .query import bloodied as _bloodied_for_aid
        cheap_cost = action.cost is not ActionType.STANDARD
        if cheap_cost and _granted_flag(
            world, actor, action.kind, action.cost, "bloodied_ally"
        ):
            friends = [a for a in friends if _bloodied_for_aid(world, a)]
        if not friends:
            return False
        ally = cast.choose(friends, "which ally to aid") or friends[0]
        if action.kind == "aid_attack":
            took = cast.aid_attack(foe, ally) is not None
        else:
            took = cast.aid_defence(foe, ally) is not None
        # **The latch is spent on the use, not on the offer**, so an aid
        # that refused costs nothing. `_cheap_aid_open` is the reader.
        if took and cheap_cost and _granted_flag(
            world, actor, action.kind, action.cost, "once_a_round"
        ):
            cast.latch(f"{action.kind} as {action.cost.value}")
        return took

    if action.kind == "stabilise":
        # **No row, so no ref**, the same as a manoeuvre: nothing declares
        # this and the `Cast` is built on the action's own name so the log
        # says which one it was.
        from .skills import check as roll_check

        if not action.targets:
            return False
        friend = action.targets[0]
        # Re-checked here rather than trusted from offer time: a creature
        # can stop being dying between the menu being built and the action
        # being taken -- somebody else may have stabilised them, or they
        # may have rolled a 20 and stood up.
        if not is_(world, friend, Condition.DYING):
            return False
        if is_(world, friend, Condition.STABLE):
            return False
        got = roll_check(world, actor, "heal", STABILISE_DC)
        if not got.success:
            world.bus.emit(Note(
                text=f"{actor} fails to stabilise {friend} "
                     f"({got.total} vs {STABILISE_DC})"))
            return True
        world.effects.apply(
            friend, actor, When.ENCOUNTER, label="stabilised",
            conditions=(Condition.STABLE,),
        )
        world.bus.emit(Note(
            text=f"{actor} stabilises {friend} "
                 f"({got.total} vs {STABILISE_DC})"))
        return True

    if action.kind == "burn_body":
        from .cast import Cast

        if not action.targets or not can_burn(world, actor, action.targets[0]):
            return False
        body = action.targets[0]
        world.need(body, Undying).burned = True
        world.bus.emit(Note(text=f"{actor} burns the body of {body}"))
        Cast(world=world, me=actor, ref="burn-body").kill(on=body)
        return True

    if action.kind in ("use_second_wind", "grant_save"):
        # Shaped like `stabilise` above, and re-checking at execution for
        # the same reason: the menu was built before anything else on this
        # turn happened, so the ally may have taken its own second wind or
        # saved against the effect in between.
        from .cast import Cast
        from .skills import check as roll_check

        if not action.targets:
            return False
        friend = action.targets[0]
        if distance_between(world, actor, friend) > 1 or not alive(world, friend):
            return False

        if action.kind == "use_second_wind":
            health = world.get(friend, Health)
            known = world.get(friend, Powers)
            if (
                world.get(friend, Build) is None
                or health is None
                or health.surges <= 0
                or known is None
                or known.times("second-wind") > 0
            ):
                return False
            got = roll_check(world, actor, "heal", FIRST_AID_WIND_DC,
                             target=friend, purpose="second wind")
            if not got.success:
                world.bus.emit(Note(
                    text=f"{actor} fails to grant {friend} a second wind "
                         f"({got.total} vs {FIRST_AID_WIND_DC})"))
                return True
            # **`defences=False` and `cost=NONE`, both printed.** "without
            # the character having to spend an action" is the cost, and
            # "doesn't gain the defense bonuses" is the parameter -- which
            # `f3710` exists to hand back, so neither is a default worth
            # quietly changing.
            #
            # `purpose="second wind"` on the check above is what `f3710`
            # and `f1390` read to know which Heal check this was:
            # `skills.check` stamps it on `CheckDeclared` and `SkillCheck`.
            Cast(world=world, me=actor, ref="first-aid").second_wind(
                on=friend, cost=ActionType.NONE, defences=False)
            world.bus.emit(Note(
                text=f"{actor} grants {friend} a second wind "
                     f"({got.total} vs {FIRST_AID_WIND_DC})"))
            return True

        pending = [e for e in world.effects.of(friend)
                   if e.when is When.SAVE_ENDS]
        if not pending:
            return False
        got = roll_check(world, actor, "heal", FIRST_AID_SAVE_DC,
                         target=friend, purpose="saving throw")
        if not got.success:
            world.bus.emit(Note(
                text=f"{actor} fails to grant {friend} a save "
                     f"({got.total} vs {FIRST_AID_SAVE_DC})"))
            return True
        # **The immediate save, which is the first of the two printed
        # outcomes.** The page offers "or the ally gets a +2 bonus to a
        # saving throw at the end of his or her next turn" as the
        # alternative; the immediate one is taken because it is the one
        # that resolves now and `policy/` can score, and because the
        # deferred form needs a bonus keyed to a throw that has not
        # happened. Said here rather than left as a silent pick.
        world.effects.save(pending[0])
        world.bus.emit(Note(
            text=f"{actor} grants {friend} a save "
                 f"({got.total} vs {FIRST_AID_SAVE_DC})"))
        return True

    if action.kind == "stand":
        from .movement import rises, stand

        # A failed check is a spent action all the same.
        return not rises(world, actor) or stand(world, actor)

    if action.kind == "move_companion":
        # The grant says a square and `Cast.move` is what walks anybody,
        # so this goes through it rather than writing a `Position` by
        # hand -- a direct write leaves `Grid.occupants` stale, which is
        # the fault the pull below records.
        from .cast import Cast as _Cast
        from .movement import walk as _walk

        walker = _Cast(world=world, me=actor, ref="move-companion")
        standing = walker.companion()
        if standing is None or action.dest is None:
            return False
        moved = _walk(world, standing, list(action.path) or [action.dest])
        if moved:
            # **Spent only when it moved**, so a walk that was refused --
            # no room, a condition -- does not burn the turn's one use.
            walker.latch("move_companion", per_turn=True)
        return bool(moved)

    if action.kind == "move_conjuration":
        # Through `movement.walk`, for the reason the companion branch
        # above gives: a direct `Position` write leaves `Grid.occupants`
        # stale. No latch -- unlike `f1336`'s familiar move, none of the
        # three cards prints a once-a-turn limit, and inventing one would
        # be stricter than print.
        from .movement import walk as _walk_conj

        subject = action.targets[0] if action.targets else None
        if subject is None or action.dest is None:
            return False
        return bool(_walk_conj(world, subject, list(action.path) or [action.dest]))

    if action.kind == "close_conjuration":
        # **Through the hold rather than by despawning.** `Cast.conjure`
        # hangs `on_end=[lambda: self._banish(eid)]` on the effect it
        # applies and stamps the id onto `Conjuration.effect`, so ending
        # that effect is what takes the thing off the board *and* its
        # aura, its flanking mark and its threat ring with it. A direct
        # `despawn` would leave every one of those modifiers behind --
        # which is the half `c.conjure`'s own notes say the duration is
        # there to carry.
        subject = action.targets[0] if action.targets else None
        if subject is None:
            return False
        from .components import Conjuration as _ConjEnd

        conj = world.get(subject, _ConjEnd)
        if conj is None:
            return False
        held = world.effects.live.get(getattr(conj, "effect", None))
        if held is None or held.ended:
            return False
        world.effects.end(held, "closed")
        return True

    if action.kind == "conjuration_attack":
        # **`source=` the conjuration's squares, so the swing is measured
        # from the thing rather than from its maker.** The numbers stay
        # the maker's, which is what the printed line means by *"an
        # attack with the sphere"* -- the same split `Cast.command`'s own
        # docstring draws for a summon.
        #
        # `spend=False` because `perform` has already charged the payer.
        from .dsl import use as _use_conj

        subject = action.subject
        if subject is None or not action.ref:
            return False
        spot = world.get(subject, Position)
        # **`board=True`**, the same exemption the offer used and for the
        # same reason -- `usable` refuses a row in no `Powers.all`, and a
        # conjuration's swing is in nobody's. Omitting it here while the
        # offer carried it was the first draft: the action appeared in the
        # menu, `perform` charged the standard, and `use` then refused with
        # *"not known"* -- one `ActionSpent` event and nothing else, which
        # is the worst of both.
        #
        # `origin` is carried too, because `_auto_targets` picked the aim
        # when it priced the offer and `dsl.area_of` reads it: dropping it
        # re-aims a blast at a different placement than the one the menu
        # was scored on.
        return _use_conj(
            world, actor, action.ref,
            targets=list(action.targets) or None,
            origin=action.origin,
            source=(frozenset(spot.spans or {spot.square})
                    if spot is not None else None),
            spend=False,
            board=True,
        )

    if action.kind == "hang_up":
        # `c.leave_hanging` is the whole of it: `equipment.unequip` takes
        # the item off, `Gear.left_hanging` records that it is still
        # working, and the object carries the light and the leash. The
        # radius and the tether are the card's, read off the hold the
        # item's own row laid rather than restated here.
        from .cast import Cast as _Cast

        if not action.ref:
            return False
        hanger = _Cast(world=world, me=actor, ref="actions:hang_up")
        return hanger.leave_hanging(
            action.ref, light=10, speed=10, leash=10, on=actor,
            until=When.ENCOUNTER,
        ) is not None

    if action.kind == "surge_for_points":
        # Order matters and the card fixes it: the surge is *lost* and the
        # points are what it buys, so a holder with no surge to lose must
        # not be handed the points. `_surge_for_points_open` has already
        # refused that case; this re-reads the spend's own answer rather
        # than trusting the gate, because the menu is built once a turn and
        # a surge can go in between.
        from .cast import Cast as _Cast

        payer = _Cast(world=world, me=actor, ref=_SURGE_POINTS)
        if not payer.spend_surge(on=actor):
            return False
        payer.once_per_board(actor)
        payer.gain_points(2, who=actor, expiring=When.EOT)
        return True

    if action.kind == "familiar_switch":
        # **The verb already existed; this is only the menu entry.**
        # `c.familiar_mode` refuses a switch to the mode the familiar is
        # already in, so the other mode is read off `Companion.passive`
        # rather than asked for -- an `Action` carries no mode field and
        # a menu offering both directions would list one that refuses.
        from .cast import Cast as _Cast
        from .components import Companion as _Comp

        mover = _Cast(world=world, me=actor, ref="actions:familiar_switch")
        pet = mover.familiar()
        if pet is None:
            return False
        mine = world.get(pet, _Comp)
        if mine is None:
            return False
        if not mover.familiar_mode("active" if mine.passive else "passive"):
            return False
        # Spent on the use, so a switch that refused costs nothing.
        if action.cost is not ActionType.MINOR and _granted_flag(
            world, actor, "familiar_switch", action.cost, "once_a_turn"
        ):
            mover.latch("familiar_switch", per_turn=True)
        return True

    if action.kind == "take_object":
        # **The emit is AFTER the despawn, deliberately.** A recharge
        # predicate is handed the event and may go and look at the
        # board; an object half-removed -- off the grid index but still
        # carrying a `Position` -- is the state `terrain.put`'s own
        # `solid=False` branch warns about, and no listener should ever
        # see it. So the object is gone first and the event carries
        # everything a reader could have wanted off it.
        #
        # Re-read rather than trusted from the `Action`: the menu was
        # built at the top of the turn and anything could have broken
        # the thing since. #1641.
        from .components import Ident as _Ident
        from .components import Position as _Pos
        from .components import Scenery as _Scenery
        from .events import ObjectTaken as _Taken

        thing = action.targets[0] if action.targets else None
        prop = world.get(thing, _Scenery) if thing is not None else None
        if thing is None or prop is None:
            return False
        if prop.fastened or distance_between(world, actor, thing) > 1:
            return False
        # **`Scenery.takeable` is the other kind of taking and it comes
        # first**, because it asks neither of the two questions below:
        # *"fruit anybody at all can take"* is not about who placed the
        # thing and not about recharging the power that did. `#1642`.
        #
        # What moves is the `Item` the thing carries -- its owner becomes
        # the taker -- and everything downstream is already written:
        # `actions.legal` offers spending it to whoever holds it, and
        # `Item.spend` is the payout `c.give` has always built. The object
        # itself is despawned the same way, through the same event, so a
        # listener sees one shape of taking rather than two.
        if prop.takeable:
            from .components import Item as _Item

            loose = world.get(thing, _Item)
            if loose is None or loose.owner or loose.uses <= 0:
                return False
            loose.owner = actor
            where = world.get(thing, _Pos)
            square = where.square if where is not None else None
            named = world.get(thing, _Ident)
            world.grid.lift(thing)
            # **The `Item` is re-spawned on its own entity, because the
            # one it rode on is about to go.** `despawn` takes every
            # component with it, so moving the owner on a component of a
            # dying entity would hand the taker nothing -- found by the
            # thing vanishing out of `c.carrying` the moment it was taken.
            world.spawn(_Item(
                ref=loose.ref, owner=actor, by=loose.by, uses=loose.uses,
                spend=loose.spend, cost=loose.cost,
            ))
            world.despawn(thing)
            world.bus.emit(_Taken(
                actor=actor, thing=thing, square=square,
                thing_kind=prop.kind,
                ref=getattr(named, "ref", "") or "",
                from_power=prop.from_power,
            ))
            return True
        if prop.by != actor:
            return False
        from .query import lingers as _lingers

        if _lingers(world, prop.from_power, by=actor):
            # Re-asked here as well as in the offer, because the menu was
            # built at the top of the turn and the row may have laid
            # something since -- an interrupt, a trigger, another use.
            return False
        where = world.get(thing, _Pos)
        square = where.square if where is not None else None
        named = world.get(thing, _Ident)
        world.grid.lift(thing)
        world.despawn(thing)
        world.bus.emit(_Taken(
            actor=actor, thing=thing, square=square,
            thing_kind=prop.kind,
            ref=getattr(named, "ref", "") or "",
            from_power=prop.from_power,
        ))
        return True

    if action.kind == "shed_light":
        # `Cast.light` is what the 15 printed rows use, so the radius
        # resolves one way for all of them. The hold carries a free
        # `drop_cost`, which is the printed *"until you end the light as a
        # free action"* -- `_dropping` above offers that ending already,
        # so no second granted word is needed.
        from .cast import Cast as _Cast

        lighter = _Cast(world=world, me=actor, ref=_SHED)
        radius = max(
            (far for (what, _), far in _granted(world, actor).items()
             if what == "shed_light"),
            default=0,
        )
        if not radius:
            return False
        held = lighter.light(radius, on=actor, until=When.ENCOUNTER)
        if held is None:
            return False
        held.label = _SHED
        held.drop_cost = ActionType.FREE
        world.bus.emit(Note(text=f"{actor} sheds light {radius}"))
        return True

    if action.kind == "drag":
        from .cast import Cast

        who = action.targets[0]
        cast = Cast(world=world, me=actor, ref="manoeuvre:drag", targets=[who], target=who)
        if not cast.move_grabbed(on=who):
            return False
        with cast.hauling(only=who):
            return walk(world, actor, list(action.path)) > 0

    if action.kind == "pull_grabbed":
        # The grant says a square; `forced` is what moves anybody, so the
        # pull goes through it rather than writing a `Position` by hand --
        # a direct write leaves `Grid.occupants` stale and the board reads
        # empty afterwards.
        from .cast import Cast as _Cast
        from .movement import forced
        from .types import Forced

        # **It rolls now, and it did not.** *"You can move a creature you
        # have grabbed"* is a printed manoeuvre with an attack, and this
        # branch went straight to `forced` -- so dragging a held creature
        # succeeded unconditionally and cost nothing, strictly more
        # generous than print and reported by nothing.
        #
        # `cf:fighter-weaponmaster-f3s2` found it: its *"+2 to the attack
        # rolls of ... attacks to move a creature you're grabbing"* had no
        # attack to gate on. `Cast.move_grabbed` is the roll and
        # `as_="move_grabbed"` is what that row reads. `#1276`.
        moved = False
        for victim in action.targets:
            roller = _Cast(world=world, me=actor, ref="move-grabbed")
            if not roller.move_grabbed(on=victim):
                continue
            forced(world, actor, victim, Forced.PULL, 1, to=action.dest)
            moved = True
        return moved

    if action.kind in ("slide_grabbed", "slide_subject"):
        # **No attack roll, which is the difference from the pull above.**
        # That one is a printed manoeuvre -- *"you can move a creature you
        # have grabbed"* -- and 4e makes a manoeuvre an attack. These two
        # are a power's own granted clause: *"you can slide the target 1
        # square as a minor action"* says nothing about rolling, and a roll
        # here would be the opposite of `#1276`'s correction -- stricter
        # than print rather than more generous.
        #
        # Through `forced` for the reason the pull gives: a direct
        # `Position` write leaves `Grid.occupants` stale. `#1305`.
        from .movement import forced
        from .types import Forced

        shifted = False
        for victim in action.targets:
            # **`power=action.ref` is the word**, and it is what lets the
            # granting row see its own grant spent: `p1471`'s "once per
            # round" has no per-round store to live in, so the row watches
            # `ForcedMove` for this stamp and revokes the grant until its
            # next turn. Without the stamp it would have to guess from
            # geometry and would revoke on any other row's slide.
            if forced(
                world, actor, victim, Forced.SLIDE, 1,
                to=action.dest, power=action.ref,
            ):
                shifted = True
        return shifted

    if action.kind == "mount":
        # Through `Cast.ride`, not `relations.set`, so the one verb content
        # uses is the one the menu uses. The legality was settled on the
        # offer side by `query.may_ride`; re-asking here would duplicate the
        # size rule and its exception in a second place.
        from .cast import Cast

        for beast in action.targets:
            Cast(world=world, me=actor, ref="action:mount").ride(on=beast)
        return True

    if action.kind == "dismount":
        # `c.dismount` moves the rider out, which is the printed line, and
        # clears the relation before stepping -- `movement.step` carries a
        # rider with its mount, so a step taken while still astride would
        # move the pair rather than set one down.
        from .cast import Cast

        Cast(world=world, me=actor, ref="action:dismount").dismount(
            to=action.dest)
        return True

    if action.kind == "open_lock":
        # The `+4` is read **per check** off a key of its own, not as a
        # blanket Thievery bonus -- which is the one thing all three of
        # `f3447`'s readings agreed on, because a standing bonus to the
        # skill would raise every other use of it.
        from .skills import check

        door = world.grid.door_at(action.dest, action.side) if action.dest else None
        dc = world.grid.lock_on(door) if door else world.grid.locked.get(action.dest, 0)
        mods = world.get(actor, Mods)
        helped = mods.total("open_lock", {}) if mods is not None else 0
        if check(world, actor, "thievery", dc, bonus=helped, purpose=LOCK_PURPOSE):
            # Only the lock goes. A door stays shut until somebody opens it, as a
            # minor action. #1936.
            if door is not None:
                world.grid.unlock(door)
            else:
                world.grid.locked.pop(action.dest, None)
        return True

    if action.kind in ("door", "force_door"):
        from .events import DoorMoved
        from .skills import ability_check

        door = world.grid.door_at(action.dest, action.side) if action.dest else None
        if door is None:
            return False
        shut = action.kind == "door" and not door.shut
        if action.kind == "force_door":
            need, purpose = _forcing(world, door)
            broken = purpose == BREAK_PURPOSE
            if not ability_check(world, actor, Ability.STR, need, purpose=purpose):
                return True
            door.broken = broken
        world.grid.swing(door, shut=shut)
        world.bus.emit(DoorMoved(actor=actor, squares=tuple(sorted(door.squares)),
                                 shut=shut, broken=door.broken, picked=door.picked))
        return True

    if action.kind == "escape":
        from .escape import attempt

        # A failed attempt is a spent move action and nothing else, the
        # way a failed `hide` is a spent minor.
        attempt(world, actor)
        return True

    if action.kind == "move_zone":
        from .zones import Zone as _Moved

        zone = action.targets[0] if action.targets else None
        held = world.get(zone, _Moved) if zone is not None else None
        reach = held.moves.get(action.cost, 0) if held is not None else 0
        if zone is None or reach <= 0:
            return False
        # Imported here because `perform` binds `Cast` in a branch further
        # down, which makes the name local to the whole function.
        from .cast import Cast
        # `c.move_zone` asks `World.decide` for the square when `to` is
        # None, and re-checks the aura rule and the zone's existence -- so
        # this neither duplicates the destination search nor trusts the
        # menu's view of a board that may have moved since it was drawn.
        return Cast(world=world, me=actor, ref="move_zone").move_zone(zone, reach)

    if action.kind == "cow":
        from .cast import Cast as _CowCast

        # Re-checked by the verb rather than here: every refusal the card
        # prints lives in `Cast.surrender`, so the menu and a power that
        # grants the timing ask one question and get one answer.
        foe = action.targets[0] if action.targets else -1
        if foe < 0:
            return False
        return _CowCast(world=world, me=actor, ref="skill:intimidate").surrender(on=foe)

    if action.kind == "ally_check":
        from .cast import Cast as _Cast
        from .dsl import get as _get
        from .dsl import usable as _usable
        from .dsl import use as _use_row

        # **Re-checked here rather than trusted from the menu**, like the
        # branches below and for the stated reason: the owner may have used
        # the row, moved away or spent its last surge since the offer was
        # drawn.
        #
        # **Defensive, and no fixture reds it**: `drivers.ally_unlocks`
        # draws the menu and performs immediately, so nothing moves in
        # between, and the plant deleting this re-check passes. Kept
        # because every neighbouring branch keeps the same one on the same
        # argument -- not claimed as load-bearing.
        owner = action.targets[0] if action.targets else -1
        p = _get(action.ref or "")
        if p is None or p.by_ally_check is None or owner < 0:
            return False
        if distance_between(world, actor, owner) > 1:
            return False
        if not _usable(world, owner, p)[0]:
            return False
        skill, dc = p.by_ally_check
        # The ALLY rolls it -- `who=actor` -- and the ref is the row being
        # freed, so the check is logged against the card it belongs to.
        helper = _Cast(world=world, me=actor, ref=action.ref or "")
        if not helper.check(skill, dc, who=actor):
            return False
        # **The owner uses the row and pays no action for it.** `perform`
        # has already charged the ALLY its standard; `use` charges the
        # usage -- the daily -- to the owner, which is the printed split.
        return bool(_use_row(world, owner, action.ref or ""))

    if action.kind == "move_in_zone":
        from .movement import walk as _walk
        from .zones import Zone as _Region

        # **Re-checked here rather than trusted from the menu**, the way the
        # `terrain` branch below is and for the same reason: the board may
        # have moved since the offer was drawn -- the zone can have ended,
        # or somebody acting first can have taken the square.
        zone = _granted_zone(world, actor, "move_in_zone", action.cost)
        region = world.get(zone, _Region) if zone >= 0 else None
        if region is None or action.dest is None:
            return False
        if action.dest not in region.squares:
            return False
        spot = world.get(actor, Position)
        if spot is None or not (spot.squares & region.squares):
            return False
        # A walk, so it provokes and pays for terrain -- see the offer's
        # note on which reading of the card this is.
        return _walk(world, actor, list(action.path) or [action.dest]) > 0

    if action.kind == "terrain":
        from .dsl import use as _use
        from .zones import Zone as _TZone

        # Found back by ref rather than carried on the `Action` -- see the
        # offer. The board may have moved since the menu was drawn, so a
        # region that has gone, or been spent by somebody else acting first,
        # refuses here rather than being trusted.
        holder = next(
            (z for _e, z in world.each(_TZone)
             if z.power == action.ref and not z.power_spent),
            None,
        )
        if holder is None:
            return False
        ran = _use(world, actor, action.ref, spend=False, board=True,
                   origin=action.origin,
                   source=action.source or frozenset(holder.squares))
        # **Decremented after, and only on a use that happened.** A row that
        # refuses in its own body -- a failed requirement it checks itself --
        # must not consume a single-use feature, and this is the printed
        # reading: the card spends the terrain on the attack, not on the
        # attempt. `power_uses` of 0 is no limit and stays 0.
        #
        # **And the flag is what records the limit running out.** `#1126`:
        # decrementing 1 to 0 wrote the value that means *unlimited*, so one
        # use of a `Single-Use Terrain` feature made it at-will. The count
        # still counts; `power_spent` is what the gate reads.
        if ran and holder.power_uses > 0:
            holder.power_uses -= 1
            if holder.power_uses == 0:
                holder.power_spent = True
        return ran

    if action.kind == "sustain":
        eff = world.effects.live.get(action.subject or -1)
        if eff is None:
            return False
        world.effects.sustain(eff)
        world.bus.emit(Note(text=f"{eff.label or eff} sustained"))
        return True

    if action.kind == "load":
        from .components import Gear

        gear = world.get(actor, Gear)
        if gear is None or not action.ref or action.ref not in gear.unloaded:
            return False
        gear.unloaded.discard(action.ref)
        # Only a reload that actually used the cheap rate spends the
        # allowance, exactly as a draw does.
        if gear.load_cost is not None and action.cost == gear.load_cost \
                and gear.loads_left > 0:
            gear.loads_left -= 1
        from .events import WeaponLoaded

        world.bus.emit(WeaponLoaded(actor=actor, ref=action.ref,
                                    cost=action.cost))
        return True
    if action.kind == "wield":
        from .components import Gear

        gear = world.get(actor, Gear)
        if gear is None or action.subject is None:
            return False
        if not 0 <= action.subject < len(gear.weapons):
            return False
        taken = gear.weapons[action.subject]
        half = False
        both = gear.draw_swaps and not gear.draw_half and action.cost == gear.draw_cost
        if gear.room_for(taken) and not (both and gear.only_to_hold(taken)):
            # "Draw a weapon and then draw another": the first is half of one use.
            half = gear.draw_swaps and not gear.draw_half \
                and action.cost == gear.draw_cost
        else:
            from .cast import Cast

            away = gear.swapped_for(taken)
            swaps = gear.swaps_minor if action.cost is ActionType.MINOR else (
                gear.draw_swaps and not gear.draw_half
                and action.cost == gear.draw_cost)
            if away is None or not swaps:
                return False
            Cast(world=world, me=actor, ref="wield").stow(away.ref)
            gear.last_sheathed = away.ref
        gear.wield(taken)
        # Only a draw that actually used the cheap rate spends the
        # allowance; one taken at the printed minor leaves it alone.
        if gear.draw_cost is not None and action.cost == gear.draw_cost \
                and gear.draws_left > 0 and not half:
            gear.draws_left -= 1
        gear.draw_half = half
        # **The other door, so the event means "which weapon is in hand"
        # rather than "a content row said so".** `c.draw` is the free
        # taking-up a row has already paid for; this is the printed minor
        # the action menu offers, and both change the same fact.
        from .events import WeaponHeld

        world.bus.emit(WeaponHeld(
            actor=actor, ref=gear.weapons[action.subject].ref, drawn=True,
        ))
        world.bus.emit(Note(text=f"{actor} takes up {gear.weapons[action.subject].ref}"))
        return True

    if action.kind == "sheathe":
        # **Through `Cast.stow` rather than writing `Gear.stowed` here**,
        # which is the same argument the `wield` branch above makes about
        # `WeaponHeld`: one fact, two doors, and the event has to mean
        # "which weapon is in a creature's hand changed" rather than "a
        # content row said so". `stow` emits it with `drawn=False`, which
        # is the field that exists for exactly this case.
        from .cast import Cast
        from .components import Gear

        gear = world.get(actor, Gear)
        if gear is None or action.subject is None:
            return False
        if not 0 <= action.subject < len(gear.weapons):
            return False
        weapon = gear.weapons[action.subject]
        if weapon.handless or weapon.end_of or weapon.ref in gear.stowed:
            return False
        # The same refusals the offer applies, asserted here too because an
        # action can arrive without having been offered -- every driver
        # rule builds one by hand. One rule, both doors; `pick_up` below
        # says the same thing.
        if not Cast(world=world, me=actor, ref="sheathe").stow(weapon.ref):
            return False
        gear.last_sheathed = weapon.ref
        if gear.draw_stows and action.cost == gear.draw_cost and gear.draws_left > 0:
            gear.draws_left -= 1
        return True

    if action.kind == "let_go":
        from .cast import Cast
        from .components import Gear
        from .events import WeaponHeld

        gear = world.get(actor, Gear)
        if gear is None or action.subject is None \
                or not 0 <= action.subject < len(gear.weapons):
            return False
        weapon = gear.weapons[action.subject]
        if weapon.handless or weapon.end_of or weapon.ref in gear.stowed:
            return False
        if not Cast(world=world, me=actor, ref="let_go").disarm(on=actor, weapon=weapon):
            return False
        world.bus.emit(WeaponHeld(actor=actor, ref=weapon.ref, drawn=False))
        return True

    if action.kind in ("shield_off", "shield_on"):
        from .components import Defenses, Gear
        from .types import Defense

        gear, held = world.get(actor, Gear), world.get(actor, Defenses)
        if gear is None:
            return False
        off = action.kind == "shield_off"
        weight = gear.shield if off else gear.shield_off
        if not weight or (not off and not gear.hands_free):
            return False
        gear.shield, gear.shield_off = (0, weight) if off else (weight, 0)
        for d in (Defense.AC, Defense.REF):
            if held is not None and d in held.values:
                held.values[d] += -weight if off else weight
        world.bus.emit(Note(
            text=f"{actor} {'takes off' if off else 'puts on'} a shield"))
        return True

    if action.kind == "pick_up":
        from .components import Gear, Item
        from .query import can_wield

        # **Bound once rather than `action.subject or -1`**, which is the
        # same refusal written so a reader -- and `ty` -- can see it. The
        # old idiom is also falsy for subject `0`; no entity is ever 0
        # (`World.spawn` increments before it hands one out), so that was
        # latent rather than live, and it is gone either way.
        subject = action.subject
        if subject is None:
            return False
        item = world.get(subject, Item)
        gear = world.get(actor, Gear)
        if item is None or item.owner or item.weapon is None or gear is None:
            return False
        # The same refusal the offer above applies, asserted here too
        # because an action can arrive without having been offered --
        # `c.grant_action` hands words out and a hand-built `Action` is
        # what every driver rule uses. One rule, both doors.
        if can_wield(world, actor, item.weapon) or not gear.room_for(item.weapon):
            return False
        gear.weapons.append(item.weapon)
        gear.wield(item.weapon)
        world.despawn(subject)
        world.bus.emit(Note(text=f"{actor} picks up {item.weapon.ref}"))
        return True

    if action.kind == "item":
        from .components import Item

        subject = action.subject
        if subject is None:
            return False
        item = world.get(subject, Item)
        if item is None or item.owner != actor or item.uses <= 0:
            return False
        item.uses -= 1
        if item.spend is not None:
            item.spend(actor)
        world.bus.emit(Note(text=f"{actor} spends {item.ref}"))
        if item.uses <= 0:
            world.despawn(subject)
        return True

    if action.kind == "release_grab":
        victim = action.targets[0] if action.targets else None
        if victim is None:
            return False
        # **End the hold, not just the relation**, which is the one place
        # this differs from how `escape.py` lets go. A grab is an `Effect`
        # carrying `relations=[(GRABBED_BY, holder, who)]` and a
        # `sustain_cost`; clearing the relation alone leaves that effect
        # live, so `_sustaining` would go on offering to sustain a grab that
        # no longer exists while `_releasing` stopped offering to end it.
        # Ending the effect tears the relation down with it.
        #
        # The relation is cleared directly as a fallback, for a grab a row
        # laid by hand rather than through `c.grab` -- 21 content sites set
        # relations themselves.
        held = next(
            (
                e for e in world.effects.live.values()
                if str(e.label).endswith("grab")
                and e.owner == victim
                and e.source == actor
            ),
            None,
        )
        if held is not None:
            world.effects.end(held, "released")
        else:
            world.relations.clear(
                Relation.GRABBED_BY, actor, victim, "released",
            )
        world.bus.emit(Note(text=f"{actor} lets go of {victim}"))
        return True
    if action.kind == "drop":
        eff = world.effects.live.get(action.subject or -1)
        if eff is None:
            return False
        payout = eff.drop_then
        # **A test the ending has to pass, where the action is spent
        # either way.** `p13878` prints *"the target can take a move
        # action to make an opposed check ... if it succeeds, the ongoing
        # damage ends"* -- so a failure costs the move and leaves the
        # burn. `perform` has already charged the action by the time this
        # runs, which is exactly the printed order.
        if eff.drop_check is not None and not eff.drop_check(world, actor):
            world.bus.emit(
                Note(text=f"{actor} fails to shake off {eff.label}")
            )
            return True
        world.effects.end(eff, "ended deliberately")
        # After the end, not before: the printed trades read "end the
        # effect to gain X", and a payout that lays an effect of its own
        # must not be swept up by the ending it was paid for.
        if payout is not None:
            payout()
        return True

    if action.kind == "second_wind":
        # Characters only, the same rule `legal` applies. A monster carries
        # surges so that a leader row can spend one; it does not spend them
        # itself unless a printed line says so. Checked here as well because
        # `perform` is reachable from the API and the policy without going
        # through `legal`.
        if world.get(actor, Build) is None:
            return False
        from .cast import Cast

        return Cast(world=world, me=actor, ref="second-wind").second_wind(
            cost=action.cost
        )

    if action.kind == "total_defence":
        from .cast import Cast

        return Cast(world=world, me=actor, ref="total-defence").total_defence()

    return False


def recharge(world: World, actor: int) -> None:
    """Roll for any recharge power the creature has spent.

    Monsters only -- nothing a character carries recharges on a die.
    """
    known = world.get(actor, Powers)
    if known is None:
        return
    for ref in sorted(known.spent):
        p = get(ref)
        if p is None or p.usage is not Usage.RECHARGE:
            continue
        # A row may print a die, a state, or both -- and one that prints only
        # a state has `recharge=0`, which the old gate dropped before it could
        # be asked. #489.
        if p.recharge <= 0 and p.recharge_while is None:
            continue
        # **A d6, not a d20.** A printed "Recharge 6" is *roll a d6, recharge on a 6* --
        # one chance in six. Rolling a d20 against the same threshold made it
        # `P(d20 >= 6) = 15/20`, so:
        #
        #     declared        was        is
        #     recharge=6      75%        17%
        #     recharge=5      80%        33%
        #     recharge=4      85%        50%
        #
        # **307 of the 314 declared recharge values in `content/` are `recharge=6`**, so
        # effectively every recharge row in the tree fired about 4.5 times too often.
        # Measured in play before the fix: one elite's 2d10+6-and-stun fired on 10 of 13
        # acting rounds in one fight and 4 of 8 in another -- 14/21, against a printed 17%.
        #
        # It lands hardest where it is least visible. A recharge row is where an elite or a
        # solo keeps most of its damage and a standard monster mostly has none, so the
        # error was concentrated in exactly the encounter shapes that read as too long and
        # too lethal. #320.
        #
        # `roll` rather than `die`, because `die` does not append to `Rng.rolls` and this
        # module's contract is that every draw is recorded in order.
        #
        # **The die is rolled first, and that ordering is deliberate.** This
        # module's contract is that every draw is recorded in `Rng.rolls` in
        # order, so short-circuiting on a state that happens to be true would
        # drop a draw a fixture has already recorded. Asking the state first
        # would have re-recorded every replay fixture holding a recharge row.
        rolled = world.rng.roll("1d6").total if p.recharge > 0 else 0
        # **And now the modifiers, which this roll consulted none of.**
        # Four cards print one and three of them had written down that it
        # could not be said: `p14222` ("roll twice and use the lower
        # result"), `m2555a4` and `m2867a4` ("a +1 bonus to any recharge
        # rolls"), and `p2593` ("cannot recharge its powers as long as it
        # is marked"). Two carried markers naming `actions.recharge`; the
        # other two carried a `c.note` and no marker at all.
        #
        # **Read after the die, never before**, which is this block's one
        # constraint and the reason it sits here: the comment above states
        # the contract -- every draw is recorded in `Rng.rolls` in order,
        # so short-circuiting on a state before rolling would drop a draw a
        # fixture has already recorded.
        #
        # The **second** die is rolled only when disadvantage is live, for
        # the same reason: rolling it unconditionally would add a draw to
        # every fixture holding a recharge row.
        held = world.get(actor, Mods)
        if held is not None and held.items:
            gate = {"actor": actor, "power": ref}
            if held.total("no_recharge", gate) > 0:
                continue
            if p.recharge > 0 and held.total("recharge_low", gate) > 0:
                rolled = min(rolled, world.rng.roll("1d6").total)
            rolled += held.total("recharge", gate)
        by_die = p.recharge > 0 and rolled >= p.recharge
        back = by_die
        if not back and p.recharge_while is not None:
            back = p.recharge_while(world, actor)
        if back:
            # **Announced BEFORE the restore, and the restore is the
            # callback.** `PowerRecharged` is a proposal now -- `p2975`
            # prints "the power instead does not recharge" -- and it used
            # to be announced after `known.restore(ref)`, so a listener
            # could read it and could not stop it. `Decision`'s own rule
            # is that the work goes in `emit`'s second argument, "so
            # reading the agreed answer is the natural thing to write and
            # the stale local is not in scope".
            #
            # A row whose printed clause ends "until it recharges this
            # ability" had no moment to end on -- `m1032a1` is the case
            # and there is no `When` for it. #605.
            #
            # **`by_die` and not `back`**, which the first draft had: a row
            # printing both a die and a condition rolls the die either way
            # (the ordering above is deliberate, so a fixture's recorded
            # draws stay in order), so reporting `rolled` whenever anything
            # restored the row announced a die that had **missed** as the
            # reason it came back. Driven over 59 boards: the field showed
            # 3, 4, 5 and 6 for a row that needs a 6.
            from .events import PowerRecharged

            world.bus.emit(
                PowerRecharged(
                    actor=actor, ref=ref, rolled=rolled if by_die else 0,
                ),
                lambda ev: known.restore(ev.ref),
            )
