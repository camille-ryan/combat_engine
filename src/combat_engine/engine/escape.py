"""Getting out of a grab.

A grabbed creature spends a move action and rolls one check: Acrobatics
against the grabber's Reflex, or Athletics against its Fortitude. On a
success the hold is gone and it may shift a square. That is the whole of
the printed action, and until now the engine had none of it -- `c.grab`
laid a relation that only the grabber could ever end.

Three modifier keys, and which creature carries each is the point:

* **`escape`** -- on the creature struggling. Every row that touches this
  writes to it. Deliberately not `skill:acrobatics`: a bonus to getting
  out of a grab is not a bonus to tumbling, and writing it as one would
  have raised every unrelated check the creature ever made.
* **`grab_defence`** -- on the grabber, added to the number the check must
  beat. "A bonus to your defences when preventing an escape from your
  grab" is about the hold, not about the holder in general.
* **`grab_vs_fort`** -- on the grabber. Any positive value measures every
  attempt against its Fortitude whichever skill is rolled, which is the
  one printed line that changes the pairing.

The check is rolled through `skills.check`, so the interrupt window it
opens is the same one a Trigger on `SkillCheck` answers, and the modifiers
are totalled after that window as they are everywhere else.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .events import Escaped
from .query import defence
from .resolve import _mods
from .skills import check, modifier
from .types import Defense, Relation

if TYPE_CHECKING:
    from .ecs import World

#: The two skills the action offers and the defence each is measured
#: against. Both are printed; the creature picks.
SKILLS: dict[str, Defense] = {
    "acrobatics": Defense.REF,
    "athletics": Defense.FORT,
}


def holders(world: World, eid: int) -> list[int]:
    """Everyone holding this creature in a grab."""
    return world.relations.sources(Relation.GRABBED_BY, eid)



def let_go(world: World, grabber: int, *, why: str = "released",
           victim: int | None = None) -> list[int]:
    """The grabber releases, which the page gives three ways and this
    engine gave none. `#1595`.

    PHB (Deluxe) pdf page 290, the Grab entry, and the action summary on
    page 289:

    > ✦ **Sustaining a Grab**: You sustain a grab as a minor action.
    > **You can end a grab as a free action.**
    >
    > ✦ **Effects that End a Grab**: If you are affected by a condition
    > that prevents you from taking opportunity actions (such as dazed,
    > stunned, surprised, or unconscious), **you immediately let go of a
    > grabbed enemy**. **If you move away from the creature you're
    > grabbing, you let go and the grab ends.**

    `escape.attempt` was the only site in the engine that cleared
    `Relation.GRABBED_BY`, with reason `"escaped"` -- so a grab ended
    exactly one of the four printed ways, and the other three looked
    like a victim who had not escaped yet, which is a legal state.

    **One door for all three**, because the three differ only in *when*
    they fire and in the reason recorded: a free action, a condition
    landing, and the grabber walking off. Each caller passes its own
    `why`, which is what a listener and a log reader need to tell them
    apart -- `"escaped"` stays the victim's.

    Returns who was let go, so a caller can tell a real release from a
    creature that was holding nobody. `victim=` narrows it to one, for
    the printed *"let go of a grabbed enemy"* on a row that names which.

    **The HOLD is ended, not just the relation**, which
    `actions.release_grab` already knew and is the one thing a second
    implementation of this would get wrong. A grab is an `Effect`
    carrying `relations=[(GRABBED_BY, holder, who)]` and a
    `sustain_cost`; clearing the relation alone leaves that effect live,
    so `actions._sustaining` goes on offering to sustain a grab that no
    longer exists while `_releasing` stops offering to end it. The
    relation is cleared directly as a fallback, for a grab a row laid by
    hand rather than through `c.grab` -- 21 content sites set relations
    themselves.
    """
    held = [v for v in world.relations.targets(Relation.GRABBED_BY, grabber)
            if victim is None or v == victim]
    for one in held:
        hold = next(
            (
                e for e in world.effects.live.values()
                if str(e.label).endswith("grab")
                and e.owner == one
                and e.source == grabber
            ),
            None,
        )
        if hold is not None:
            world.effects.end(hold, why)
        if one in world.relations.targets(Relation.GRABBED_BY, grabber):
            world.relations.clear(Relation.GRABBED_BY, grabber, one, why)
    return held


def kept_within(world: World, grabber: int, victim: int) -> int:
    """How far off the card says this grab can be kept, or 0. #2674."""
    pair = (Relation.GRABBED_BY, grabber, victim)
    return max((e.held_within for e in world.effects.live.values() if pair in e.relations),
               default=0)


def holding(world: World, eid: int) -> list[int]:
    """Whoever this creature has grabbed. The mirror of `holders`."""
    return world.relations.targets(Relation.GRABBED_BY, eid)

def grabbed(world: World, eid: int) -> bool:
    return bool(holders(world, eid))


def held_tight(world: World, eid: int) -> bool:
    """*"The target cannot attempt to escape the grab"*, by every hold on it: p10481. #2388."""
    held = holders(world, eid)
    return bool(held) and all(
        _mods(world, eid, "no_escape", {"actor": eid, "holder": who}) > 0 for who in held)


def fastened(world: World, eid: int):  # noqa: ANN201
    """The hold this creature could escape from that **nobody is holding**.

    *"Restrained within the wall (escape DC 20 ends)"* -- `i1481p1`. Seven
    cards print an escape-ends duration; **six** are monster powers where a
    creature has swallowed or pinned you, so a `GRABBED_BY` pair exists and
    `holders` finds it. This one is a wall of thorns: `c.wall` returns the
    *zone*, and a `Barrier` entity stands there only when the wall has hit
    points, which this card's does not. So there is nothing to be the
    grabber and everything below `holders` was unreachable.

    **Not a new `When` rung**, which was the first instinct and is wrong:
    the wall lasts until the end of its caster's next turn, so the restraint
    is bounded by the wall already and *"escape ends"* is an **early out**
    rather than a duration. `Effect.escape_dc` has carried the number all
    along; what was missing was a way to reach a hold that has one without a
    pair naming it.

    The largest DC wins if a creature is caught in two, the same way
    `_printed_dc` resolves and for its stated reason: a hold is never made
    easier by an extra effect nobody asked about.
    """
    best = None
    for eff in world.effects.live.values():
        if eff.ended or not eff.escape_dc or eff.owner != eid:
            continue
        # A grab is `holders`' business. This is only for a hold whose
        # escape DC names no pair, so the two paths cannot both claim one
        # effect and roll twice against it.
        if any(kind is Relation.GRABBED_BY for kind, _s, _t in eff.relations):
            continue
        if best is None or eff.escape_dc > best.escape_dc:
            best = eff
    return best


def _printed_dc(world: World, eid: int, holder: int) -> int:
    """The DC this particular hold prints, or 0 for "read it off the grabber".

    Found through the effect rather than the relation, because a relation
    carries no numbers -- `c.grab` stamps `escape_dc` on the `Effect` whose
    `relations` names the pair. **Per hold, not per creature**: two grabbers
    on one victim can print different numbers, and `attempt` has already
    chosen which of them this struggle is against.

    The largest wins if one holder somehow laid two, which is the same way
    `grab_defence` resolves and is the conservative direction -- a hold is
    never made easier by an extra effect nobody asked about.
    """
    found = 0
    for eff in world.effects.live.values():
        if not eff.escape_dc:
            continue
        if any(
            kind is Relation.GRABBED_BY and s == holder and t == eid
            for kind, s, t in eff.relations
        ):
            found = max(found, eff.escape_dc)
    return found


def _best(world: World, eid: int) -> str:
    """Which skill the creature would rather roll.

    By its own modifier and nothing else. Comparing the two *defences*
    would be closer to what a player does, but a creature does not know
    the numbers it is being measured against, and the cheap answer is the
    one a policy can reproduce.
    """
    return max(SKILLS, key=lambda s: modifier(world, eid, s))


def attempt(
    world: World,
    eid: int,
    *,
    holder: int | None = None,
    skill: str = "",
    bonus: int = 0,
    auto: bool = False,
) -> bool:
    """One escape attempt. True if the creature got free.

    `auto` is "you escape a grab automatically", which is printed without a
    roll -- so no check is made and none is announced, and a row watching
    for the check must not see one that never happened.
    """
    held = holders(world, eid)
    if not held:
        # **A hold with an escape DC and nobody holding it.** See
        # `fastened`: a wall of thorns has no grabber to name, so the whole
        # of this function was unreachable for it. Resolved here rather
        # than in a second entry point so the check, its `purpose` and the
        # `Escaped` event are the same ones every other escape emits -- a
        # row watching for an escape must not have to know which kind it
        # was.
        caught = fastened(world, eid)
        if caught is None:
            return False
        picked = skill if skill in SKILLS else _best(world, eid)
        ctx = {"actor": eid, "holder": caught.source, "skill": picked}
        won = True
        if not auto:
            won = bool(check(
                world, eid, picked, dc=caught.escape_dc, purpose="escape",
                bonus=bonus + _mods(world, eid, "escape", ctx),
            ))
        if won:
            from .cast import Cast
            world.effects.end(caught, "escaped")
            Cast(world=world, me=eid, ref="escape").shift(1)
        # `holder` is whoever laid the hold, which is the honest answer and
        # keeps the event's shape: there is no grabber, and `0` would read
        # as entity zero rather than as "nobody".
        world.bus.emit(Escaped(
            actor=eid, holder=caught.source, skill=picked, success=won,
        ))
        return won
    who = holder if holder in held else held[0]
    picked = skill if skill in SKILLS else _best(world, eid)
    ctx = {"actor": eid, "holder": who, "skill": picked}

    won = True
    if not auto:
        # **A printed DC replaces the defence; it does not add to it.** The
        # card states the number to beat outright on 58 rows, and 53 of them
        # print one that is neither the grabber's Fortitude nor its Reflex --
        # almost always lower -- so computing it from the grabber made those
        # holds 3 to 7 points too hard to escape. `grab_defence` stays
        # additive on top of whichever number we started from, because "a
        # bonus to your defences when preventing an escape" is a rider on the
        # hold either way. #421.
        printed = _printed_dc(world, eid, who)
        vs = Defense.FORT if _mods(world, who, "grab_vs_fort", ctx) > 0 else SKILLS[picked]
        base = printed if printed else defence(world, who, vs, ctx)
        dc = base + _mods(world, who, "grab_defence", ctx)
        # **`purpose="escape"`, which is what makes the check knowable as
        # part of this action.** `cf:rogue-thief-f18` pays *"on an
        # Acrobatics check or an Athletics check as part of the escape
        # action"* and nothing could say which action a check belonged
        # to, so the row kept its marker rather than grant the skills
        # outright -- which would have rolled twice on every climb.
        # `skills.check` has taken `purpose` all along and four callers
        # pass one. `#1276`.
        won = bool(check(
            world, eid, picked, dc=dc, purpose="escape",
            bonus=bonus + _mods(world, eid, "escape", ctx)
        ))

    if won:
        from .cast import Cast

        world.relations.clear(Relation.GRABBED_BY, who, eid, "escaped")
        # "You can shift 1 square as part of the escape." Part of it, so it
        # costs nothing further and happens before anything answers the
        # attempt -- a row that slides the creature that got away must find
        # it where the escape left it.
        Cast(world=world, me=eid, ref="escape").shift(1)
    world.bus.emit(Escaped(actor=eid, holder=who, skill=picked, success=won))
    return won
