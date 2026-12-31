"""Facts derived from the board, asked rather than stored.

Combat advantage is the reason this module exists. A dozen unrelated things
grant it -- flanking, prone, blinded, stunned, a power that says so -- and
storing a flag means every one of them has to remember to take it back. So
nothing stores it; it is recomputed from the board whenever an attack asks.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from functools import cache, lru_cache
from typing import TYPE_CHECKING, Any

from .components import (
    Barrier,
    Budget,
    Build,
    Companion,
    Conditions,
    Conjuration,
    Defences,
    Defenses,
    Gear,
    Health,
    Ident,
    Initiative,
    Mods,
    Movement,
    Position,
    Powers,
    Scenery,
    Shapes,
    Side,
    Stats,
    Trap,
    Weapon,
)
from .conditions import (
    rules,
    rules_for,
)
from .conditions import rules_for as _rules_for
from .grid import Square, footprint, linked_spread
from .grid import spread as spread  # content asks for it here
from .types import (
    DEFENCES,
    Ability,
    ActionType,
    Condition,
    Cover,
    DamageType,
    Defense,
    Keyword,
    Light,
    Relation,
    Size,
    Team,
)
from .types import Relation as _Relation

if TYPE_CHECKING:
    from .dsl import Power
    from .ecs import World


def since_turn_began(world: World, eid: int) -> list[Any]:
    """Everything that has happened since this creature's own turn began.

    **The log is the only record of what a creature has done or had done to
    it.** Nothing on a creature remembers who hurt it or what it has
    already hit, and a flag would need its own reset watch for a fact the
    log already answers.

    This module held **no log walk at all** before, which is why 63 content
    files grew their own: 74 functions reach into `world.bus.log`, 21 of
    them bounded exactly this way, and five helper names are defined in
    more than one file -- `_hit_me_since_my_turn` in three. Each copy
    re-derived the same two subtleties:

    * the scan stops at **this creature's** `TurnStart`, not at any;
    * a **ghost** turn does not count. A ghost turn is a dead creature's,
      ticked so durations measured against it can end, so the branch is
      unreachable for a creature actually using a row -- which is why one
      of the three copies omitted it with no consequence. Kept here
      because a shared reader should settle the question rather than leave
      21 authors to flip a coin on it.

    Oldest first, so a caller reading "the enemy you hit this turn" gets
    them in the order they happened.
    """
    from .events import TurnStart

    out: list[Any] = []
    for past in reversed(world.bus.log):
        if isinstance(past, TurnStart) and past.actor == eid and not past.ghost:
            break
        out.append(past)
    out.reverse()
    return out


def began_turn_bloodied(world: World, eid: int) -> bool:
    """"You must have started this turn bloodied." Three rows print it. #2388.

    The first change to its hit points since then, undone; with none, as it is now.
    """
    from .events import DamageApplied, Healed

    health = world.get(eid, Health)
    if health is None:
        return False
    began = health.hp
    for ev in since_turn_began(world, eid):
        if isinstance(ev, DamageApplied) and ev.target == eid:
            began = ev.hp + ev.amount
            break
        if isinstance(ev, Healed) and ev.target == eid and not ev.cancelled:
            began = ev.hp - ev.amount
            break
    return 0 < began <= health.max_hp // 2


def my_hits_this_turn(world: World, eid: int) -> list[Any]:
    """Every blow this creature has landed since its own turn began.

    The reader for "you must have hit an enemy during this turn", which
    three rows print and six rows' docstrings each claimed was unrecorded.
    It was recorded all along -- `monsters/level_05/lurkers_sa._landed_with`
    has been doing it as a `requires=` gate -- just not anywhere another
    row could reach.

    **Returns the hits, not a yes or no**, because the cards need more than
    the Requirement: `i3151p1` teleports allies *"adjacent to the enemy you
    hit this turn"*, so it needs the victim, and `p15928` narrows to "a
    weapon attack", so it needs each hit's power to ask its header. A bool
    would have served one row of the three.
    """
    from .events import Hit

    return [e for e in since_turn_began(world, eid)
            if isinstance(e, Hit) and e.attacker == eid]


def my_misses_this_turn(world: World, eid: int) -> list[Any]:
    """Every swing this creature has **missed** with since its turn began.

    The mirror of `my_hits_this_turn`, and not a nicety: `i1132p1` prints
    *"you must have **missed** an enemy with a melee attack during this
    turn"* and then attacks "the same enemy". Nothing else in the corpus
    reads a miss this way, but one row needing it is the difference
    between the row being written and being mis-marked -- and it *was*
    mis-marked, by me, at `81e1e08`: I re-pointed it to a hit-shaped
    symbol off a docstring that had said "hit or missed" and been right.

    `Miss` carries the same `attacker` and `target` as `Hit`, so this is
    the same walk with one isinstance changed.
    """
    from .events import Miss

    return [e for e in since_turn_began(world, eid)
            if isinstance(e, Miss) and e.attacker == eid]


def hit_me_this_turn(world: World, eid: int) -> set[int]:
    """Who has landed a blow on this creature since its turn began.

    The mirror of `my_hits_this_turn`, and the one that already existed --
    three times, in `monsters/level_04/lurkers_sa`,
    `monsters/level_04/skirmishers_sa` and `monsters/level_12/soldiers_sa`,
    each as a private `_hit_me_since_my_turn`.

    **Ask it inside the gate, never when the action is spent.** A creature
    spends a minor action before being hit as often as after, so a set
    taken early is stale the moment anybody lands a blow -- the point
    `soldiers_sa`'s copy makes and the reason this is a function rather
    than something cached.
    """
    from .events import Hit

    return {
        e.attacker for e in since_turn_began(world, eid)
        if isinstance(e, Hit) and e.target == eid
    }


def creatures(world: World) -> list[int]:
    """Everything that can be targeted, flanked, covered or walked around.

    A companion is one of these. It has hit points and a square and is a
    legitimate target, which is the whole reason it is not a `Conjuration`.

    A trap that can be broken has both too and is not one: `dsl.candidates` offers it. #2076.
    """
    return [e for e in world.having(Health, Position) if world.get(e, Trap) is None]


def combatants(world: World) -> list[int]:
    """The narrower question: who takes turns and decides the fight.

    `creatures` answered four questions at once -- the initiative roster,
    the target pool, the win condition and the render list -- and that was
    fine for as long as everything on the board wanted the same answer to
    all four. A companion wants to be targeted and wants no turn, so the
    questions had to come apart. Only three callers need this one, all in
    `turns.py`: rolling initiative, `over`, and `winner`.

    Kept as a subtraction rather than a component test at every call site,
    so anything later that is targetable-but-not-a-combatant lands here by
    adding itself to one list.
    """
    return [
        e
        for e in creatures(world)
        if world.get(e, Companion) is None
        and world.get(e, Barrier) is None
        # An attackable conjuration -- a shade, an illusory double. It has
        # `Health` so that it can be aimed at and killed, and that is the
        # only reason; it takes no turn and does not decide the fight.
        # Added here rather than tested at every call site, which is what
        # the paragraph above asks for. #714.
        and world.get(e, Conjuration) is None
        # **A destructible thing in the room** -- a crate, a statue, a
        # barricade. The fourth subtraction, and `#714`'s note above is its
        # design argument word for word: it has `Health` so that it can be
        # aimed at and broken, that is the only reason, and it takes no
        # turn.
        #
        # Without this a `Scenery` given `Health` lands in the initiative
        # roster and gets **asked what it wants to do**. `Encounter.winner`
        # was already safe -- it reads `team()`, which is `None` for a thing
        # with no `Side`, and `None` is discarded -- so the fault is a crate
        # taking a turn rather than a fight that cannot end. #988.
        and world.get(e, Scenery) is None
    ]


def turn_takers(world: World) -> list[int]:
    """The initiative roster: who gets a slot in the order.

    **The inverse of the case `combatants` was built for**, which is why it
    could not go there. That function's note says it is "kept as a
    subtraction rather than a component test at every call site, so anything
    later that is targetable-but-not-a-combatant lands here by adding itself
    to one list" -- and a trap is the other way round: it takes a turn and is
    **not** a target. A subtraction from `creatures` has nowhere to put
    something that is not a creature at all.

    So `creatures` -> `combatants` -> this is the third cut of what used to
    be one question, and the split is the same shape as the second: the
    roster, the win condition and the target pool wanted the same answer
    until something on the board wanted different ones.

    `Trap`'s docstring says having no `Health` and no `Side` is what keeps it
    out of `creatures`, "so it takes no turn, holds no initiative slot, and
    grants nobody cover" -- three consequences of one absence. Only the first
    changes here. A trap gains no `Health`, stays out of `creatures`, and so
    goes on being untargetable and granting nobody cover; whether it should
    be attackable is #955's question and a different one.

    **An `Initiative` is the test, and it is the printed signal rather than a
    rule of ours.** A trap block that prints an initiative modifier is saying
    it acts on its own count; `arm` gives one only to those rows. A pressure
    plate prints none, gets none, and is absent from here -- so the
    single-shot case DMG2 describes, and `arm` already implements, is
    untouched.

    Used by the roster alone. `Encounter.over` and `.winner` keep
    `combatants`, deliberately: a trap is not a side and a standing one must
    not be able to stop a fight ending. #956.
    """
    roster = combatants(world)
    seen = set(roster)
    return roster + [
        e
        for e in world.having(Trap, Position, Initiative)
        if e not in seen
    ]


def own_squares(world: World, eid: int) -> frozenset[Square]:
    """The footprint this creature's own size earns, ignoring any mount.

    The narrow half of `squares`, for the one question print answers
    differently: how big an area a creature's **close burst** covers. See
    `squares` for why a rider's space is otherwise its mount's.
    """
    pos = world.get(eid, Position)
    return pos.squares if pos else frozenset()


def squares(world: World, eid: int) -> frozenset[Square]:
    """The space this creature occupies -- **its mount's, if it is riding
    one.**

    A Medium rider on a Large mount used to occupy **one** of the mount's
    four squares, so every question about its reach, adjacency and line of
    effect was answered from a *corner* of the space it is supposed to
    hold. Measured on `#1639`:

        mount squares   [(6,8), (6,9), (7,8), (7,9)]   large
        rider squares   [(6,8)]                        medium
        distance to the same foe:   mount 0,  rider 1

    `m5319a3`'s clause -- *"the rider makes a basic attack against the
    target of the charge"* -- returned False on all 48 attempts for
    exactly that: the mount's footprint reached the victim and the rider's
    single square was one short.

    The engine already half agreed, which is what made it an
    inconsistency rather than a gap: `movement.step` lifts the passenger
    into the mount's arrival square and declines to re-index because *"a
    rider is a sharer like a flyer overhead"*. The **position** was shared
    and the **space** was not.

    Camille's ruling, with a reference and the qualification that is the
    whole of the design:

    > *"Reference https://dnd4.fandom.com/wiki/Mount*
    >
    > *The knight can choose which square they are in at time of attack.
    > Basically they can attack from any square on the horse, but if they
    > are using a close burst power, the area does not become bigger."*

    So **this** reader answers the mount's squares -- *"attack from any
    square on the horse"* -- and `own_squares` is what a close burst and a
    close blast are built from, so the area does not grow. One reader for
    the 97 declared rows that read a rider or a mount, which is the shape
    `#1639` picked over teaching every new row the rule.

    **Not `Position.size`**, which was the cheaper option and wrong in
    another direction: the rider would become a Large *target*, earn a
    Large creature's own reach, and so on.

    **One test, not two.** A guard for *"a creature carrying a rider is a
    mount and keeps its own footprint"* was written first, because
    `audit.board` records the caster as a mount **and** as a rider at
    once. It is **redundant** against the saddle test below and was
    removed after being measured so: with it gone, `f1491` and `m5319a3`
    hold their verdicts and all eight arms of `drivers.rider_space` pass.
    A creature being ridden is standing where it stands, so it fails the
    saddle test on its own.
    """
    pos = world.get(eid, Position)
    if pos is None:
        return frozenset()
    for mount in world.relations.sources(Relation.RIDDEN_BY, eid):
        seat = world.get(mount, Position)
        # **Only while it is actually in the saddle.** A rider occupies
        # its mount's space *because it is on the mount*, so the test is
        # that its own square is one of the mount's -- which is the state
        # `movement.step` maintains on every real move, lifting the
        # passenger into the mount's arrival square.
        #
        # Without this the relation alone moved a creature's reported
        # space to somewhere it was not standing, and `audit.board`
        # declares a rider it never seats: it stages the caster as a
        # mount *and* as a rider of a second ally, deliberately, so that
        # both *"its rider"* and *"your mount"* work for the 16 rows that
        # print them. Measured, `f1491` -- a row about an invoker
        # covenant with no mount clause at all -- went from `runs=1` to
        # `runs=0`, because an ally declared a rider was reported at the
        # caster's squares while standing elsewhere.
        #
        # Seating the board's declared riders instead was tried and is
        # worse: it stacks a whole party into one square and takes
        # `m5319a3` down with it. The position is the fact; the relation
        # is a claim about it.
        if seat is not None and pos.square in seat.squares:
            # One mount, by construction -- `c.mount` clears any previous
            # relation -- so the first seat found is the answer. Written
            # as a loop rather than `next(iter(...))` so a creature whose
            # mount has lost its `Position`, or has wandered off it, falls
            # through to its own footprint instead of raising.
            return seat.squares
    return pos.squares


def hand_squares(world: World, eid: int) -> frozenset[Square]:
    """Where this creature reaches **from**. Its own squares, normally.

    `sight_squares` below is the sibling: that one answers where sight is
    traced from, this one where a hand arrives. The two are separate
    because one card lends each and no card lends both --
    `i3221p1`'s gauntlet reaches without seeing, and `p12407`'s borrowed
    sight line sees without reaching.

    **A frozenset, to match `squares`**, for the reason `sight_squares`
    gives: every reader here walks a set because a creature can occupy
    several, and a bare `Square` would make this the one origin reader
    with a different shape.

    **The lent square REPLACES the body's**, which is what the card says:
    the gauntlet has left the hand, so the hand is where the gauntlet is
    and not in two places. A row that meant "either" would want a union
    and should say so.
    """
    from .components import HandsAt

    lent = world.get(eid, HandsAt)
    if lent is not None and lent.square is not None:
        return frozenset({lent.square})
    return squares(world, eid)


def sight_squares(world: World, eid: int) -> frozenset[Square]:
    """Where this creature's line of sight is traced **from**.

    Its own squares, unless something lent it one: *"you can determine your
    line of sight from that square"* is `p12407`'s whole printed Effect and
    there was nothing that could hold a square-valued sight origin --
    `dsl.measured_from` answers an entity and is read only for ranged and
    area ranges, so it moves where an attack is measured from rather than
    what the creature can see.

    **A frozenset of one, to match `squares`.** Every reader here walks a
    set of squares because a creature can occupy several, and answering a
    bare `Square` would have made this the one origin reader with a
    different shape -- which is how a caller comes to handle the ordinary
    case and not the lent one.

    Sight, deliberately, and not line of **effect**. The card says line of
    sight; what a power can reach is a different question and `squares` is
    still what answers it, so lending an eye does not lend a firing
    position. #1283.
    """
    from .components import Senses

    lent = world.get(eid, Senses)
    if lent is not None:
        # **A lent body first.** `sight_from_who` is the creature-valued
        # form -- *"you can see and hear as if you were in the target's
        # space"* -- and it resolves through `squares` so the eye follows
        # the body as it moves, where a lent square stays put. Nothing
        # prints both, and a body is the more specific of the two.
        #
        # Falls back when that creature has left the board, which is the
        # same proviso `dsl._lenders` carries for a borrowed origin: a
        # scryed creature that dies leaves the watcher looking out of its
        # own eyes rather than out of nowhere.
        if lent.sight_from_who:
            theirs = squares(world, lent.sight_from_who)
            if theirs:
                return theirs
        if lent.sight_from is not None:
            return frozenset({lent.sight_from})
        # **Added, where `sight_from` replaced.** "You can see from both
        # your location and that spot" is a second vantage; asked after the
        # two replacing forms, because a row that moved the eye has said
        # where it is and a union would put it back.
        if lent.sight_also:
            return squares(world, eid) | frozenset(lent.sight_also)
    return squares(world, eid)


def team(world: World, eid: int) -> Team | None:
    side = world.get(eid, Side)
    return side.team if side else None


def allies(world: World, eid: int, *, companions: bool = False) -> list[int]:
    """Allies never include the creature itself, nor anybody's companion.

    A companion is on your side and in the target pool, which is what makes
    it targetable -- and it meant "each ally adjacent to your spirit
    companion" healed, buffed or slid the spirit itself. Silently: the row
    read correctly and did one thing too many, and three shaman rows had to
    filter it out by hand before this default existed.

    `companions=True` for the rare row that really does mean the pet.
    """
    mine = team(world, eid)
    if mine is None:
        return []
    return [
        o
        for o in creatures(world)
        if o != eid
        and team(world, o) is mine
        and (companions or world.get(o, Companion) is None)
        # A wall you raised stands on your side so that your enemies may
        # attack it. It is not an ally: "each ally in the burst" would heal
        # the masonry.
        and world.get(o, Barrier) is None
        # And a shade you conjured, for the same reason and with the same
        # consequence if it were left in: it stands on your side so that
        # your enemies may attack it, and "each ally within 5" must not
        # heal it or buff it. #714.
        and world.get(o, Conjuration) is None
    ]


def mind(world: World, eid: int) -> int:
    """Who decides what this creature does now: itself, or whoever dominates it. #2587.

    *"The creature can't take actions voluntarily. Instead, the dominator chooses a single
    action for the creature to take on the creature's turn."* Only on that turn: away from
    it a dominated creature has nothing to choose. A trap has no mind to lend.
    """
    if world.turn != eid or Condition.DOMINATED not in active(world, eid):
        return eid
    for eff in reversed(world.effects.of(eid)):
        if eff.suspended or not (Condition.DOMINATED in eff.conditions or any(
                kind is Relation.DOMINATED_BY for kind, *_ in eff.relations)):
            continue
        master = next((s for kind, s, _ in eff.relations if kind is Relation.DOMINATED_BY),
                      eff.source)
        if master != eid and world.get(master, Side) is not None:
            return master
    return eid


def quarry(world: World, eid: int) -> list[int]:
    """Whom an attack on "one creature" may be aimed at: its foes, and its friends as well
    if somebody else is choosing. *"The creature's allies remain its allies."* #2587."""
    if mind(world, eid) == eid:
        return enemies(world, eid)
    return [*enemies(world, eid),
            *(a for a in allies(world, eid, companions=True) if alive(world, a))]


def enemies(world: World, eid: int) -> list[int]:
    mine = team(world, eid)
    if mine is None:
        return []
    return [
        o
        for o in creatures(world)
        if team(world, o) is not None and team(world, o) is not mine and alive(world, o)
    ]


#: The one load property the table prices. Seven weapons print `load free`
#: and three print this; nothing prints a third form. Named rather than
#: spelled inline at each site, because a misspelling here reads exactly
#: like a weapon that needs no loading -- the uniformly-dead gate this
#: repository keeps finding.
COSTED_LOAD = "load minor"


def needs_loading(weapon: Any) -> bool:
    """Does firing this weapon leave it empty until somebody reloads it?

    True only for the three weapons whose printed properties include
    `load minor` -- `w3629` crossbow, `w3659` superior-crossbow, `w3662`
    blowgun. `load free` is a load the rules charge nothing for, so a
    weapon carrying it is always ready and this answers False; so does
    every weapon with no load property at all, which is most of them.

    A free function rather than a `Weapon` method because `Weapon` is a
    data record read by the ETL, the wire and `chargen` alike, and the
    question is the engine's. #675, #725.

    **Falls back to the PRINTED row when the copy in hand carries no
    properties, which is the whole of why a monster could never reload.**
    `content.loader._in_hand` deliberately drops `properties` when it
    hands a creature its printed gear, and its own note gives the reason:
    a stat block prints its own damage, so carrying `high crit` across
    turned `m4851a2`'s crit from 16 to 27. That rule is right and must
    stay -- but it also emptied the one property this question is about,
    so a creature holding a crossbow answered False and
    `actions._loading` never offered the reload. `#1220` found the
    symptom and `#1696` armed the creatures without fixing it.

    So the load property is read from the **weapon table**, by ref, when
    the object in hand has none. That separates *what the weapon is* --
    which the printed table owns -- from *what this creature's copy
    carries for damage*, which the stat block owns. It cannot
    reintroduce the crit bug, because nothing here touches damage.

    An object that carries its own properties is still believed first: a
    character's `Weapon` comes from `weapon_from_printed` with the set
    intact, and a card that reshapes one -- `Cast.as_weapon(base=)` --
    must be able to say so.
    """
    carried = getattr(weapon, "properties", None)
    if carried:
        return COSTED_LOAD in carried
    ref = getattr(weapon, "ref", "") or ""
    if not ref:
        return False
    from combat_engine import weapons as printed_weapons

    row = printed_weapons.row(ref)
    return COSTED_LOAD in (getattr(row, "properties", None) or ())


def ready_to_fire(world: World, eid: int, weapon: Any) -> bool:
    """Is this weapon loaded, for a creature that has to load it?

    **A weapon that needs no loading is always ready**, which is the half a
    caller must not have to remember: asking this about a longbow has to
    answer True, or every bow in the game stops firing.
    """
    from .components import Gear

    if not needs_loading(weapon):
        return True
    gear = world.get(eid, Gear)
    if gear is None:
        return True
    return getattr(weapon, "ref", "") not in gear.unloaded


def ready_to_throw(world: World, eid: int) -> bool:
    """Has this creature a copy of its throwable left to throw?

    The sibling of `ready_to_fire` above and answers True in all the same
    ways, which is the half a caller must not have to remember: **a weapon
    nobody stocked is always ready.** `Gear.thrown_left` records a count
    only for what `chargen` dealt, so a monster -- which carries no `Gear`
    at all until `#516` -- and any weapon that arrived by some other road
    are untouched by this, rather than refused.

    False only for a tracked throwable that has been thrown down to zero,
    which is the whole of "one net is infinite nets". #520.
    """
    from .components import Gear

    gear = world.get(eid, Gear)
    if gear is None:
        return True
    arm = gear.thrown
    if arm is None or arm.ref not in gear.thrown_left:
        return True
    return gear.thrown_left[arm.ref] > 0


def swung(world: World, eid: int, ctx: dict[str, Any]) -> Weapon | None:
    """Which weapon made this attack, or None for a punch.

    **Ask this, and not `Gear.main`, for anything an attack is paid.** `main` is
    what is in the hand, and a bow is in the hand of an archer who punches. #1953.

    `ctx` is an attack's or a blow's context. A caller with only a row in mind
    passes `{"power": ref}`.
    """

    gear = world.get(eid, Gear)
    if gear is None or gear.barehanded(ctx.get("power") or ""):
        return None
    # The roll names the weapon, and an off-hand blow is not made with `main`. #1986.
    named = ctx.get("weapon")
    if named:
        arm = next((w for w in gear.weapons if w.ref == named), None)
        if arm is not None:
            return arm
    if ctx.get("ranged") and gear.aimed is not None:
        return gear.aimed
    if named == "" and not gear.melee:
        return None  # a row riding on a punch
    return gear.main


def swung_by(world: World, ev: Any) -> Weapon | None:
    """`swung`, asked of an attack event."""
    return swung(world, ev.attacker, ev.ctx or {"power": ev.power})


def struck_with(world: World, eid: int, by: Any, *words: str, hands: int = 0,
                prop: str = "", implement: bool = False) -> bool:
    """Was this attack made with a weapon of one of those groups?

    For a card that says *"when you are attacking with an axe"*, where
    `Cast.wielding` says only that one is in some hand. `by` is the context of a
    roll or a blow, or an attack event. `words` are printed groups or weapon refs,
    `hands` is 1 or 2 where the card says so, `prop` a property it asks for. A
    spell does not count, unless `implement=True`: then the thing it was cast
    through is asked. #1986.
    """
    ctx = by if isinstance(by, dict) else (getattr(by, "ctx", None) or {"power": by.power})
    if ctx.get("weapon") == "":
        gear = world.get(eid, Gear)
        through = ctx.get("implement") if implement else None
        arm = next((w for w in gear.weapons if through and through in (w.ref, w.item)),
                   None) if gear is not None else None
    else:
        arm = swung(world, eid, ctx)
    return (arm is not None and any(arm.of_group(w) or arm.ref == w for w in words)
            and (not hands or arm.two_handed == (hands == 2))
            and (not prop or prop in arm.properties))


def rolled_with(world: World, eid: int, by: Any, ability: Ability) -> bool:
    """Does this creature make that attack with this ability?

    For a card that says *"your Charisma attacks"*. An attack may offer two abilities, or
    take one from its holder, so what is printed on it is not the answer. `by` is the
    context of a roll or a blow, or an attack event. #2727.
    """
    from .dsl import get

    ref = str((by.get("power") if isinstance(by, dict) else by.power) or "")
    line = getattr(get(ref), "attack", None)
    return (line is not None and line.ability is not None
            and line.ability_for(world, eid, ref) is ability)


#: The slots of a thing that is held and attacked with, not worn.
IN_HAND = ("weapon", "implement")


def unused(world: World, eid: int, ref: str, power: str) -> bool:
    """Is `ref` a row of the weapon in this creature's hand, while it punches?

    Every such card says *"with this weapon"*, and a punch is not. `power` is the
    row the creature attacked with. #1953.
    """
    if not ref.startswith("i"):
        return False
    from .components import Gear

    gear = world.get(eid, Gear)
    if gear is None or not gear.barehanded(power):
        return False
    base = re.match(r"i\d+", ref)
    return base is not None and any(
        m.ref == base[0] for m in gear.worn.values() if m.slot in IN_HAND)


def unused_by(world: World, eid: int, ref: str, ev: Any) -> bool:
    """`unused`, asked of something this creature just did."""
    who = next((w for name in ("attacker", "actor", "source")
                if (w := getattr(ev, name, None)) is not None), None)
    return who == eid and unused(
        world, eid, ref, getattr(ev, "power", "") or getattr(ev, "detail", "") or "")


def holding(world: World, eid: int, what: str = "") -> list[Any]:
    """What this creature has in hand, filtered by a printed word.

    `""` is everything held. `"magic"` is anything with an enhancement
    bonus, which is what "a creature wielding a magic item" means; anything
    else is matched the way `c.wielding` matches it -- a group, a property,
    or `"implement"`.
    """
    from .components import Gear

    gear = world.get(eid, Gear)
    if gear is None:
        return []
    out = list(gear.held)
    if what == "magic":
        return [w for w in out if w.enhancement > 0]
    if what:
        # By name as well as by group. A card naming one weapon -- "you
        # must be wielding a whip" -- has no group to ask for: a whip is
        # filed under flail, and so are thirteen other things.
        #
        # **`slug`, not `ref`.** This built `f"w:{what.replace(' ', '-')}"` and
        # compared it to the ref, which only worked while a ref *was* the
        # slugified name. The ref is the compendium id now (#339) and the name
        # has its own field, so the question is asked of the field that answers
        # it. It would not have raised -- it would have matched nothing.
        # **A ref matches too, and content needs that one.** A card saying
        # "you must be wielding <one named weapon>" has no group to ask for,
        # and the only other handle was the slug -- which *is* the printed
        # name, and a printed name may not enter a tracked file. So a row
        # obeying the naming rule had nothing to pass, and `general_q`'s
        # four `_wielding(...)` sites show what that costs: somebody
        # resolved the name to a ref and got `m5466a0`, a **monster power**
        # that happens to share the weapon's printed name. The Requirement
        # was false for every creature in the game and the docstring
        # rationalised it as a chargen limitation.
        named = what.replace(" ", "-")
        printed = [
            w for w in out
            if what in w.properties or w.group == what or w.category == what
            or w.slug == named or w.ref == what
        ]
        if printed:
            return printed
        # **A waiver counts here too, and `#1276` is why.** `Gear.counts_as`
        # is how a creature says a thing in hand is also something else, and
        # `Cast.wielding` has consulted it for a printed Requirement all
        # along -- but the **implement kind** question is asked here, by
        # ref, because all eight implements share `group="implement"` and
        # differ only by `chargen`'s invented ref. So
        # `cf:wizard-bladesinger-f0`'s *"the weapon also counts as a wand
        # for you"* had a writer and no reader on this path.
        #
        # Asked only when the printed test found nothing, so a character
        # with no waiver takes exactly the list it always did -- the same
        # ordering `Cast.wielding` uses and for the same reason.
        from .cast import _weapon_is

        if any(satisfies == what and _weapon_is(w, holding)
               for w in out
               for holding, satisfies in gear.counts_as):
            return out
        return printed
    return out


def scenery(
    world: World,
    kind: str = "",
    *,
    within: int = 0,
    of: int | None = None,
    loose: bool = False,
    material: str = "",
    min_size: Size | None = None,
) -> list[int]:
    """What is standing on the map that is not a creature.

    `kind` is the printed word -- "fire", "object" -- and `""` is all of it.
    `within` measures from `of`, which is what a Requirement line reading
    "you must be adjacent to a fire" asks; `loose` drops the ones bolted
    down or in somebody's hands.

    **It matches the noun OR the category**, which is `#1317`: a module
    names its thing with the printed word from its own scene -- "crate",
    "brazier" -- and every row's target line asks for `"object"`, so an
    exact match on the noun meant no fielded objective thing could be the
    target of a row printing *"creature or object"*. Six rows carry
    `objects=True` and none of them could reach one.

    So `scenery(world, "object")` finds a crate whose category is
    `"object"` as well as a thing whose noun is, and
    `scenery(world, "fire")` still finds only a fire -- nothing carries
    `"fire"` as a category, and the narrowing a Requirement depends on is
    untouched.

    **`material` and `min_size` are a separate narrowing each**, not more
    values of `kind`, because `p15831`'s Requirement reads *"a Medium or
    larger tree **or other wooden object**, such as a door or a table"* --
    one material and three nouns, which share nothing but the substance.
    They compound with `kind` rather than replacing it, so
    `scenery(world, "tree")` is still the noun question that 14 unmarked
    rows ask and `scenery(world, material="wood", min_size=Size.MEDIUM)` is
    this one. #1321.

    `min_size` reads `Position.size`, which scenery already carries --
    `terrain.put(size=)` writes it and `object_defences` reads it off DMG
    p65 -- so the size half of that Requirement needed nothing new.

    A module-level function as well as `c.scenery`, because a `requires=`
    gate is handed `(world, eid)` and no `Cast` -- the same split
    `moving_as` has.
    """
    out = []
    for eid, thing in sorted(world.each(Scenery)):
        if kind and kind not in (thing.kind, thing.category):
            continue
        if material and thing.material != material:
            continue
        if min_size is not None:
            where = world.get(eid, Position)
            if where is None or where.size.order < min_size.order:
                continue
        if loose and (thing.fastened or thing.by):
            continue
        if within and (of is None or distance_between(world, of, eid) > within):
            continue
        out.append(eid)
    return out


def alive(world: World, eid: int) -> bool:
    h = world.get(eid, Health)
    return h is not None and h.hp > h.dying_at


def surge_value(world: World, eid: int) -> int:
    """What one healing surge is worth: a quarter of maximum, modified.

    `Health.surge_value` is a property computed on every read, so there was
    nothing to hang a change on and two races print one. Read through here
    the way `speed` is, so a single `c.bonus("surge_value", n)` reaches
    every place a surge is cashed -- the second wind and the natural
    twenty on a death save included -- rather than only the rows that
    happened to ask the same way.
    """
    health = world.get(eid, Health)
    if health is None:
        return 0
    mods = world.get(eid, Mods)
    base = health.surge_value + (mods.total("surge_value") if mods else 0)
    return max(0, base)


def is_summoned(world: World, eid: int, by: int | None = None) -> bool:
    """Did a power summon this creature onto the board? `by` narrows to whose.

    *"An enemy hits a creature you summoned"*, *"an allied beast **or**
    summoned creature"* -- four item rows print it and each approximated it
    with "every companion and servant the relations hold", which is wider
    than the print in a way one of the cards names outright: `i3422p1` lists
    a beast and a summon as two different things, so a reading that counts
    both cannot be what it means.

    **`Companion.kind == "summon"` looked like the discriminator and is
    not.** `Cast.summon_inline` does spawn with exactly that -- but
    `Cast.summon`, whose own comment calls it *"the path every row uses"*,
    goes through `loader.spawn` and builds no `Companion` at all, because a
    `Companion` takes no turn and a summon on that path is given one. So
    reading `kind` is correct for the rarer path and **silently False for
    the common one**, which is the shape of this component's whole
    failure mode. `Summon` is the fact, recorded on both paths.

    `by` is the owner, for the three cards that print *"you summoned"*
    rather than *"a summoned creature"*. `None` asks the wider question,
    which is `i3422p1`'s.

    A `Conjuration` is deliberately **not** one of these. It is a thing a
    power put on the board that is not a creature -- a sphere of flame --
    and these cards are about something that can be hit and can shift.
    """
    from .components import Summon

    mine = world.get(eid, Summon)
    if mine is None:
        return False
    return by is None or mine.by == by


def targetable(world: World, eid: int) -> bool:
    """Can a power be aimed at this, and land on it?

    `alive` was the whole answer for as long as everything on the board had
    hit points. Scenery has none and is still a legitimate target -- "one
    Medium or smaller object" is a printed target line -- and `alive` is
    false for it forever, so a row aimed at a crate was dropped between
    being chosen and being run without a word.

    **And a creature removed from play is not a target**, which is
    `#1329`: `REMOVED` meant `cannot_act` plus `cannot_move`, so a
    swallowed victim could be attacked *inside* the monster. Asked
    through `Rules.off_the_board` rather than by naming the condition,
    so a second printed way of leaving the board needs no edit here.
    """
    if off_the_board(world, eid):
        return False
    return alive(world, eid) or world.get(eid, Scenery) is not None


def off_the_board(world: World, eid: int) -> bool:
    """Is this creature removed from play? `#1329`.

    Any standing condition whose `Rules` say so, which today is
    `REMOVED` alone. A reader rather than a condition test, because the
    printed phrase is about the *state* and two cards could reach it by
    different words.
    """

    return any(_rules_for(world, eid, c).off_the_board
               for c in active(world, eid))


#: The label a `c.considered_bloodied` hold carries. One string, read in
#: two places, so neither can drift from the other.
COUNTS_AS_BLOODIED = "counts-as-bloodied"

#: The hold `c.appears_unbloodied` lays -- `COUNTS_AS_BLOODIED` run
#: backwards, and `p16001` is the card: *"enemy attacks never treat you as
#: being bloodied"*.
#:
#: Read only when `bloodied` is given an `asked_by`, because the clause is
#: about who is looking. A hold that answered the askerless question would
#: hide the state from the creature's own rows as well, which no card says.
HIDES_BLOODIED = "hides-bloodied"


#: "Treated as bloodied by" this creature alone. See `Cast.sees_bloodied`. #2737.
SEES_BLOODIED = "sees bloodied"


def sees_bloodied(world: World, asker: int, eid: int) -> bool:
    """Is `eid` bloodied as far as `asker` is concerned, whatever its hit points?"""
    mods = world.get(asker, Mods)
    return (mods is not None and bool(mods.items)
            and mods.total(SEES_BLOODIED, {"target": eid}) > 0)


def bloodied(world: World, eid: int, *, asked_by: int = -1) -> bool:
    """Is this creature bloodied -- by its hit points, or by a card saying so.

    **`Health.bloodied` is the arithmetic and not the whole question.** Four
    printed rows make a creature count as bloodied *without* taking it
    there -- "bloodied for all purposes" -- and a property on the component
    has no `world` in scope, so it cannot see an effect. The arithmetic
    stays where it is and this is the question.

    A module-level function as well as `Cast.bloodied`, because a
    `requires=` gate is handed `(world, eid)` and no `Cast` -- which is why
    eleven of the hand-rolled reads in `content/` are walrus expressions
    inside a lambda. There was nothing to call. #716.
    """
    from .components import Health

    # **`asked_by` is who wants to know, and only one clause cares.**
    # `p16001` prints *"enemy attacks never treat you as being bloodied"* --
    # from the creature's own side it is bloodied as usual, and its own
    # rows that need it to be go on working. So the default is "nobody
    # asked": a reader that has an asker in hand passes one, and the 585
    # that do not are unchanged.
    #
    # **`asked_by >= 0` is an early-out, not a second gate**, and a plant
    # established that: removing it changes nothing, because the enemy
    # test below cannot match `-1` either. It stays because this function
    # is asked constantly and the test it skips walks every effect on the
    # creature -- but the clause that decides is the enemy test, which is
    # what the driver plants.
    if asked_by >= 0 and any(
        eff.label == HIDES_BLOODIED for eff in world.effects.of(eid)
    ) and asked_by in enemies(world, eid):
        return False
    health = world.get(eid, Health)
    if health is not None and health.bloodied:
        return True
    if asked_by >= 0 and sees_bloodied(world, asked_by, eid):
        return True
    return any(
        eff.label == COUNTS_AS_BLOODIED for eff in world.effects.of(eid)
    )


def conscious(world: World, eid: int) -> bool:
    return alive(world, eid) and not is_(world, eid, Condition.UNCONSCIOUS)


def provoked_by_moving(world: World, taker: int, who: int) -> bool:
    """"If a move provoked the attack": is `taker` answering a step of `who`'s right now?

    Leaving a square gives the opening, and so does shooting or an area power beside
    somebody. #2630.
    """
    window = world.provocation
    return (window is not None and window.actor == taker and window.provoker == who
            and getattr(window, "step", None) is not None)


def is_(world: World, eid: int, c: Condition) -> bool:
    conds = world.get(eid, Conditions)
    return conds is not None and conds.has(c)


def active(world: World, eid: int) -> list[Condition]:
    conds = world.get(eid, Conditions)
    return conds.active if conds else []


def familiar_of(world: World, eid: int) -> int | None:
    """The familiar this creature keeps, whichever mode it is in.

    The selection `Cast.familiar` has always made, moved here because the
    *other* half -- "and is it active" -- was hand-written in four content
    files under four different names, and two of them are `requires=` gates
    that get `(world, eid)` and no `Cast` at all. One of the two shapes had
    to live somewhere both could reach.

    A familiar is a `Companion` with `kind == "familiar"`, falling back to
    whatever single companion the creature has when nothing named one. The
    fallback cannot pick the wrong body: a class that keeps a familiar keeps
    no spirit and no beast.
    """
    # **`need`, which also retires two suppressions.** `world.having`
    # yields the entities that carry the component, so `get` straight
    # after can only be it -- and the `ty: ignore` on each of these lines
    # was papering over exactly that. `need` raises namefully if the
    # store ever disagrees with its own index.
    mine = [
        e for e in world.having(Companion)
        if world.need(e, Companion).owner == eid
    ]
    named = [e for e in mine
             if world.need(e, Companion).kind == "familiar"]
    if named:
        return named[0]
    return mine[0] if mine else None


def familiar_active(world: World, eid: int) -> int | None:
    """The familiar, if the printed cards would call it active.

    *"Requirement: your familiar must be in its active state"* is printed on
    six rows across three files, and each file asked it by hand off
    `Companion.passive` alone. **That is one condition short.** A destroyed
    familiar keeps its `Companion` row -- `resolve._die` leaves the body an
    entity on purpose -- and `passive` is not a field death touches, so a
    corpse answered "active" for ever and every one of those six rows paid
    out on it.

    So: owned, a familiar, not passive, **and not dead**.

    The last clause has one waiver, and it is a printed one rather than a
    convenience: `f2257` is *"when your familiar is destroyed, treat your
    familiar as in its active state until the end of your next turn"*. That
    is exactly this test being told to skip its new half, for a span, so it
    is read here as a modifier on the **owner** -- not on the familiar,
    whose own effects `_die` tears down, and which would be the one place a
    waiver about being dead could not survive.
    """
    who = familiar_of(world, eid)
    if who is None:
        return None
    pet = world.get(who, Companion)
    if pet is None or pet.passive:
        return None
    if is_(world, who, Condition.DEAD) and not familiar_echoes(world, eid):
        return None
    return who


def familiar_echoes(world: World, eid: int) -> bool:
    """Is this creature's familiar held in its active state past death?

    `f2257`'s span. Gated through `Mods` on the owner, the convention
    `may_enter` and `immune_to` use, so the duration is an ordinary effect
    that an ordinary turn boundary ends.
    """
    mods = world.get(eid, Mods)
    if mods is None or not mods.items:
        return False
    return mods.total("familiar_past_death", {"owner": eid}) > 0


def distance_between(world: World, a: int, b: int) -> int:
    return world.grid.apart(squares(world, a), squares(world, b))


def adjacent(world: World, a: int, b: int) -> bool:
    """Next to each other -- **or joined by a link.**

    A link makes two squares adjacent "for movement or making melee
    attacks", and `Grid.links` was read by `movement.reachable` and
    nothing else, so the melee half of the printed sentence was silently
    dropped. The cost is one `dict.get` on a mapping that is empty in
    every fight where nobody has made a link.
    """
    mine = squares(world, a)
    theirs = squares(world, b)
    if world.grid.around(mine, 1) & theirs:
        return True
    return bool(world.grid.links and linked_spread(world.grid.links, mine, 1) & theirs)


# -- numbers ----------------------------------------------------------------


def moving_as(world: World, eid: int, mode: str) -> bool:
    """Is this creature moving that way right now?

    Here as well as on `Cast` because `requires=` is handed `(world, eid)`
    and no `Cast` exists yet -- so a Requirement could not say the same
    sentence the body says, and had to read the component directly. The same
    split `has_combat_advantage` already has.
    """
    mv = world.get(eid, Movement)
    return bool(mv and mv.using == mode)


def charging(world: World, eid: int) -> bool:
    """Is this creature in the middle of a charge?

    Not the same question as the attack context's `charge`, and the
    difference is the whole reason this exists. That key says *this attack
    is the charge's attack* and is read by whoever is swinging; three rows
    ask about the creature **doing** the charging, and one of them is a
    defence bonus -- so the attack it has to survive is somebody else's
    opportunity swing provoked on the way in, where the attacker's context
    carries no charge at all.

    True from the first step of the run to the end of the swing, which is
    what "while charging" spans. `Movement.charging` is the flag and
    `actions.execute` and `Cast.charge_at` are the two doors that set it.
    #732.
    """
    mv = world.get(eid, Movement)
    return mv is not None and mv.charging


def openings_drawn(world: World, eid: int) -> int:
    """How many opportunity attacks were made at this creature on the charge it is making."""
    from .events import AttackDeclared, MoveStart

    drawn = 0
    for past in reversed(world.bus.log):
        if isinstance(past, MoveStart) and past.actor == eid and past.kind_ == "charge":
            return drawn
        drawn += isinstance(past, AttackDeclared) and past.target == eid and past.opportunity
    return 0


def moved_this_action(world: World, eid: int) -> int:
    """How many squares this creature entered during its current move action.

    The number the printed Stealth rule is about -- *"-5 if you moved more
    than 2 squares during that action"* -- and nothing counted it, so the
    penalty had no value and four rows that only ever waive it had nothing
    to waive. #784.

    **Squares, not budget.** `movement.walk` returns a cost that charges 2
    for a difficult square, so a creature that crossed two squares of rough
    ground has spent 4 and moved 2. The card counts squares.

    0 between move actions and at the top of a turn, so a creature that has
    not moved reads 0 rather than whatever it did last turn.
    """
    mv = world.get(eid, Movement)
    return mv.went if mv is not None else 0


#: Enemies a creature may count as its nearest, whatever the distance.
#:
#: `cf:shaman-f0s3`: *"your allies can treat any enemy adjacent to your
#: spirit companion as their nearest enemy."* A **permission**, so it is
#: stored as the ids it adds rather than as a replacement -- the real
#: nearest stays nearest, and these join it.
#:
#: On `Mods` like any other modifier so that it ends with its effect, and
#: keyed per enemy id because the clause names a set and not a number:
#: `nearest:also:<id>`. `Mods.total` summing is harmless here, since any
#: positive total means "counts".
def counts_as_nearest(eid: int) -> str:
    """The effect label that makes `eid` count among somebody's nearest.

    A **label builder**, not a reader -- which is why it sits beside
    `nearest_enemy` rather than among the questions: one builds the string
    `c.counts_as_nearest` lays and the other is what reads it back. Kept
    as a function rather than an f-string at both ends for the reason
    every other reserved label in this module is: two spellings of one key
    is a modifier nothing consults.

    It had no docstring at all, which `scripts/symbols.py` refuses -- a
    reader cannot be documented into `docs/symbols/reading.md` without
    one, and an undocumented reader is one somebody files a gap for.
    """
    return f"nearest:also:{eid}"


def nearest_enemy(world: World, of: int, *, seen: bool = False) -> list[int]:
    """Which enemies count as nearest to that creature.

    A **list**, because two enemies can tie at the same distance and
    because one card adds more -- so a caller asking "am I its nearest"
    tests membership rather than equality.

    **Promoted from `content/powers/druid/summons.nearest`**, which had the
    measurement right and sat where only one family could reach it: six
    printed cards ask this question and each answered it for itself, which
    is the shape `a-marker-may-name-the-writer-when-the-reader-is-the-bug`
    describes. Its reasoning is kept verbatim -- measured from the creature
    rather than from its summoner, because *"the nearest bloodied creature
    **it** can charge"* is the only measurement the printed clauses make.

    **Not `Cast._nearest_first`**, which orders *squares* by how near a
    creature they leave you. Different question, already working.

    `counts_as_nearest` above is read here, so a row that widens what
    counts does not have to be consulted by every caller separately.

    `seen` for a card that says "that you can see": one out of sight is passed over,
    and does not stand in the way of the next. #2457.
    """
    from .components import Mods

    foes = [e for e in enemies(world, of) if alive(world, e)
            and (not seen or (line_of_sight(world, of, e) and not unseen_by(world, of, e)))]
    if not foes:
        return []
    away = {}
    for foe in foes:
        mine, theirs = squares(world, of), squares(world, foe)
        if not mine or not theirs:
            continue
        away[foe] = world.grid.apart(mine, theirs)
    if not away:
        return []
    least = min(away.values())
    out = {e for e, d in away.items() if d == least}
    mods = world.get(of, Mods)
    if mods is not None:
        out |= {e for e in away
                if mods.total(counts_as_nearest(e), {}) > 0}
    return sorted(out)


def must_attack(eid: int = 0) -> str:
    """The effect label that compels whom a creature may attack. `#1390`.

    A **label builder**, like `counts_as_nearest` above and for the same
    stated reason: two spellings of one key is a modifier nothing
    consults. With no argument it is the prefix the existence scan in
    `dsl.candidates` looks for; with one it names a specific creature.

    Three spellings, which is the whole vocabulary:

        must_attack:nearest_enemy      "the nearest foe/enemy"
        must_attack:nearest_creature   "the nearest creature", any side
        must_attack:<eid>              one remembered creature

    **The selector is resolved at READ time, not when it is laid**, which
    is the point of storing a word rather than a creature: "the nearest"
    changes as everyone moves, so freezing it at lay time would compel a
    creature to chase whoever happened to be closest when the disease
    took hold.
    """
    return f"must_attack:{eid}" if eid else "must_attack:"


#: The computed selectors `must_attack` understands, as whole labels.
#: Named rather than spelled out at the sites that test them.
#:
#: The `:seen` pair are the two cards printing *"the nearest creature in
#: its line of sight"* -- `x5_25` and `x5_34`. A suffix rather than a
#: separate key so the existence scan in `compelled_targets` stays one
#: prefix test over four spellings instead of four.
MUST_NEAREST_ENEMY = "must_attack:nearest_enemy"
MUST_NEAREST_CREATURE = "must_attack:nearest_creature"
MUST_NEAREST_ENEMY_SEEN = "must_attack:nearest_enemy:seen"
MUST_NEAREST_CREATURE_SEEN = "must_attack:nearest_creature:seen"


def nearest_creature(world: World, of: int) -> list[int]:
    """Which creatures count as nearest to that one, **either side**.

    The sibling of `nearest_enemy` above, and it exists because the
    printed sentences are not all about enemies. Of the 11 rows `#1390`
    compels, **8 say "creature"** and only 3 say foe or enemy -- a
    disease or a domination turns the victim on whoever is closest,
    including its own allies, which is the whole horror of the card:

    > *"While bloodied, the target succumbs to madness and attacks the
    > nearest creature."* -- `x5_18`

    So `nearest_enemy` is the wrong reader for most of the family, and
    using it would have made a maddened creature politely avoid its
    friends.

    A **list**, for `nearest_enemy`'s reasons: creatures tie at the same
    distance, and a caller asks "am I among the nearest" rather than
    "am I the nearest".

    **`counts_as_nearest` is deliberately NOT read here.** That is a
    permission about somebody's nearest *enemy* -- *"your allies can
    treat any enemy adjacent to your spirit companion as their nearest
    enemy"* -- and widening an any-side measurement with it would let a
    shaman's spirit decide whom a maddened ally mauls. Different
    question; the one card that grants it says "enemy".

    Excludes `of` itself, since a creature compelled to attack the
    nearest creature is not thereby compelled to attack itself.
    """

    others = [
        c for c in creatures(world)
        if c != of and alive(world, c)
    ]
    if not others:
        return []
    mine = squares(world, of)
    if not mine:
        return []
    away = {}
    for who in others:
        theirs = squares(world, who)
        if not theirs:
            continue
        away[who] = world.grid.apart(mine, theirs)
    if not away:
        return []
    least = min(away.values())
    return sorted(c for c, d in away.items() if d == least)


def _narrow(
    world: World,
    actor: int,
    among: Callable[[World, int], list[int]],
    seen: bool,
) -> set[int]:
    """`among`'s answer, restricted to what `actor` can see if `seen`.

    **Measured over the visible, not filtered after.** *"The target
    attacks the nearest creature in its line of sight"* -- `x5_25`,
    `x5_34` -- so a wall does not merely remove the nearest creature from
    the pool and leave it empty: it makes somebody further off *the*
    nearest. Taking "nearest" first and then dropping the unseen would
    compel a creature to attack a target it cannot reach and then bar
    every power, which is a frozen turn rather than the printed one.

    So the distance measurement runs over the visible set, which is why
    this re-measures rather than intersecting.
    """
    if not seen:
        return set(among(world, actor))
    pool = {c for c in creatures(world) if c != actor and alive(world, c)}
    # **The same two questions `Cast.can_see` composes**, deliberately,
    # because there is no single `query.can_see` to call -- that verb is
    # `line_of_sight(...) and not unseen_by(...)` and the first draft of
    # this helper cited a reader that does not exist. Both halves are
    # needed: line of sight alone answers True for a creature that is
    # invisible to the asker, which is the bug `#1283` fixed in the verb.
    visible = {
        c for c in pool
        if line_of_sight(world, actor, c) and not unseen_by(world, actor, c)
    }
    if not visible:
        return set()

    mine = squares(world, actor)
    if not mine:
        return set()
    away = {}
    for who in visible:
        theirs = squares(world, who)
        if theirs:
            away[who] = world.grid.apart(mine, theirs)
    if not away:
        return set()
    least = min(away.values())
    near = {c for c, d in away.items() if d == least}
    # The side filter, applied to the visible measurement rather than
    # before it: `nearest_enemy` is passed in to say which side matters.
    if among is nearest_enemy:
        foes = set(enemies(world, actor))
        near &= foes
    return near


def compelled_targets(world: World, actor: int) -> set[int] | None:
    """Whom `actor` is compelled to attack, or `None` if it is free. `#1390`.

    Camille's ruling, asked whether a printed *"it must attack the nearest
    creature"* binds the engine or merely advises the AI:

    > *"Yes, same thing. And if a creature has something like 'you can
    > only use this power against the nearest enemy', then it must use
    > instead a valid power that it has. I think this also makes it
    > cheaper - limit the action space to only the valid targets and then
    > bar any powers that don't meet that criteria."*

    So this narrows the **legal** pool rather than expressing a
    preference, and the distinction matters because it binds a human
    player too -- which is the test that ruling turned on.

    **`None` and `set()` are different answers and both are load-bearing.**
    `None` means nothing compels this creature, so every candidate stands;
    an empty set means it is compelled and no legal target exists, so
    every attack is barred. Collapsing them to a falsy check would make a
    compelled creature with nobody in reach attack freely, which is the
    opposite of the ruling.

    **Costs one scan of `Mods.items` on the ordinary board.** That shape
    is `dsl.candidates`'s own precedent for `ignore_line_of_effect`,
    recorded there: *"the existence check is a scan of `Mods.items` rather
    than a `total()`, and that is the whole of what keeps this off the hot
    path."* Nobody carries the key, so this answers `None` and the
    distance measurements below never happen.

    **The intersection, when more than one compulsion is laid.** Two
    diseases both compelling the nearest creature agree; a disease and a
    grab may not, and a creature cannot satisfy neither. So the answers
    are intersected, which can legitimately be empty -- see above.
    """
    from .components import Mods

    mods = world.get(actor, Mods)
    if mods is None:
        return None
    # The existence scan: a prefix test over the labels already there,
    # which is cheap and False on every board nobody is compelled on.
    laid = [m.what for m in mods.items if m.what.startswith(must_attack())]
    if not laid:
        return None
    pools: list[set[int]] = []
    for label in laid:
        if mods.total(label, {}) <= 0:
            # Laid and then cancelled, or gated off. `total` is only paid
            # for labels that exist, which is why the scan comes first.
            continue
        if label in (MUST_NEAREST_ENEMY, MUST_NEAREST_ENEMY_SEEN):
            pools.append(_narrow(
                world, actor, nearest_enemy, label.endswith(":seen")))
        elif label in (MUST_NEAREST_CREATURE, MUST_NEAREST_CREATURE_SEEN):
            pools.append(_narrow(
                world, actor, nearest_creature, label.endswith(":seen")))
        else:
            who = label.removeprefix(must_attack())
            if who.isdigit():
                pools.append({int(who)})
    if not pools:
        return None
    out = pools[0]
    for more in pools[1:]:
        out &= more
    return out


#: The three `Cast` verbs that move **the creature using the power**.
#:
#: Derived rather than guessed: each takes a `who=` and resolves it with
#: `self.me if who is None else who`, so a bare call moves the caster.
#: `c.slide`, `c.push` and `c.pull` are deliberately absent -- those are
#: forced movement of a *target*, which is not "a power that allows you to
#: move".
_SELF_MOVERS = frozenset({"shift", "move", "teleport"})


@cache
def power_moves(ref: str) -> bool:
    """Does using this row let its **user** move? #1093's technique.

    *"When you use a fighter attack power that allows you to move"* --
    `f2791` -- and `Power` carries 44 declared fields, not one of which
    says a row moves its user. `reach`, `target` and `keywords` are the
    three a reader might hope for and all three are about where the attack
    goes.

    So it is read off the body, as an `ast` walk, which is the technique
    `chargen._does_more_than_damage` uses for the same kind of question.

    **`f2791`'s own note argued against doing this and its premise was
    stale.** It said that reader "splits on the substring `"c."` and
    misclassifies 460 of 23,068 bodies (#1093), so it is not a thing to
    build a printed clause on". `#1093` is what **fixed** that: the
    function walks an `ast` now and its docstring records all three bugs
    the substring version had. The objection was right about the old
    implementation and is no longer about anything.

    **The honest limit is the one that reader states too**: a row that
    moves its user by calling a *helper* is invisible here, because the
    walk sees `c.<verb>` and not what a helper does. That makes this
    answer a floor -- it can say "this row moves you" and cannot prove the
    negative -- which is the right direction for a card granting a
    benefit: a missed row loses a waiver it should have had, where a false
    positive hands one out.

    A bare call is what counts. `c.shift(1)` moves the caster; a
    `who=` naming somebody else does not, so an explicit `who=` that is
    not `c.me` is skipped.
    """
    import ast
    import inspect
    import textwrap

    from .dsl import get

    declared = get(ref)
    if declared is None or declared.body is None:
        return False
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(declared.body)))
    except (OSError, TypeError, SyntaxError):
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if not (isinstance(fn, ast.Attribute) and fn.attr in _SELF_MOVERS):
            continue
        if not (isinstance(fn.value, ast.Name) and fn.value.id == "c"):
            continue
        who = next((k.value for k in node.keywords if k.arg == "who"), None)
        if who is None:
            return True
        # `who=c.me` is the caster said out loud; anything else is not.
        if (isinstance(who, ast.Attribute) and who.attr == "me"
                and isinstance(who.value, ast.Name) and who.value.id == "c"):
            return True
    return False


#: The `Cast` verbs that **lay** one named condition, by the member each
#: lays. Writers only: `c.marked` and `c.shaped` return `bool` and are
#: readers, and `c.dying` is a property -- all three name a condition and
#: none of them applies one, so a reader built off the names alone would
#: have reported three conditions no body ever imposes.
_CONDITION_VERBS: dict[str, str] = {
    "blinded": "BLINDED",
    "cannot_shift": "CANNOT_SHIFT",
    "dazed": "DAZED",
    "immobilized": "IMMOBILIZED",
    "insubstantial": "INSUBSTANTIAL",
    "prone": "PRONE",
    "slowed": "SLOWED",
    "stunned": "STUNNED",
    "unconscious": "UNCONSCIOUS",
    "weakened": "WEAKENED",
}


@cache
def power_conditions(ref: str) -> frozenset[Condition]:
    """Which conditions this row's body **applies**. `#1093`'s technique.

    *"You gain a +2 bonus to all defences against any attack that would
    immobilize, restrain or slow you"* -- `f2364` and `f2365`, the same
    printed clause one class apart -- and a defence is settled before the
    attacking body has run, so there is nothing on the board yet to test.
    `Power` carries 44 declared fields and not one says which conditions a
    row imposes; they are all applied from the body.

    So it is read off the body as an `ast` walk, which is what
    `query.power_moves` and `chargen._does_more_than_damage` do for the
    same kind of question. `resolve`'s attack context carries the answer
    under `"conditions"`, the key name and the `frozenset` type the
    **saving-throw** context has used all along -- `f2365`'s own note is
    what pointed out that one context had it and the other did not.

    Both doors are read: the ten verbs that each lay one named condition,
    and `c.condition(Condition.X, ...)` for every literal member named in
    one. Writers only -- `c.marked` and `c.shaped` are `bool` readers and
    `c.dying` is a property, so a walk keyed on the names alone would
    report conditions nothing imposes.

    **The honest limit is `power_moves`', and the direction is the same.**
    A body that applies a condition through a *helper* is invisible here,
    because the walk sees `c.<verb>` and not what a helper does, and a
    member reached through a variable rather than a literal is invisible
    too. So this is a **floor**: it can say a row immobilises and cannot
    prove that one does not. For a card granting a defence that is the
    safe direction -- a missed row loses a bonus it should have had, where
    a false positive hands one out against an attack that was never going
    to immobilise anybody.

    `on=c.me` is skipped: a body that dazes *itself* is not an attack that
    would daze the target, and four rows do exactly that.
    """
    import ast
    import inspect
    import textwrap

    from .dsl import get

    declared = get(ref)
    if declared is None or declared.body is None:
        return frozenset()
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(declared.body)))
    except (OSError, TypeError, SyntaxError):
        return frozenset()
    found: set[Condition] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if not (isinstance(fn, ast.Attribute)
                and isinstance(fn.value, ast.Name) and fn.value.id == "c"):
            continue
        on = next((k.value for k in node.keywords if k.arg == "on"), None)
        if (isinstance(on, ast.Attribute) and on.attr == "me"
                and isinstance(on.value, ast.Name) and on.value.id == "c"):
            continue
        if fn.attr in _CONDITION_VERBS:
            found.add(Condition[_CONDITION_VERBS[fn.attr]])
        elif fn.attr == "condition":
            for arg in node.args:
                if (isinstance(arg, ast.Attribute)
                        and isinstance(arg.value, ast.Name)
                        and arg.value.id == "Condition"):
                    member = getattr(Condition, arg.attr, None)
                    if member is not None:
                        found.add(member)
    return frozenset(found)


def displaced_this_action(world: World, eid: int) -> int:
    """How far this creature has ENDED UP from where its move action began.

    *"If you end your movement at least 3 squares away from your starting
    position"* -- `cf:rogue-scoundrel-f1s2`, and `f2429` lowers the 3 to a
    2. Nothing answered it, and the row's own note had the gap filed one
    layer up as a `c.hide(cover=)` parameter. #1250.

    **Not `moved_this_action`, which is the other question.** That counts
    squares *entered*, which is what the Stealth penalty asks -- *"-5 if
    you moved more than 2 squares during that action"* -- and a creature
    that walks a circle enters four squares and ends where it began. One
    number cannot serve both clauses, and the card prints both in the same
    sentence.

    0 when no move action has begun, so a creature standing still reads 0
    rather than whatever it did last turn: `Movement.went_from` is cleared
    with the action economy, beside `went`.
    """
    from .grid import distance

    mv = world.get(eid, Movement)
    if mv is None or mv.went_from is None:
        return 0
    pos = world.get(eid, Position)
    if pos is None:
        return 0
    # **The NEAREST of its own squares to the origin**, for a creature
    # larger than one square: `Position.square` is only its anchor, and
    # the printed clause is about where the creature is. Nearest rather
    # than furthest because the clause buys the creature a benefit, so the
    # conservative reading is the right direction -- a Large creature does
    # not qualify on the strength of its back half.
    mine = squares(world, eid)
    if not mine:
        return distance(mv.went_from, pos.square)
    return min(distance(mv.went_from, sq) for sq in mine)


def can_wield(world: World, eid: int, weapon: Weapon) -> str:
    """Why this creature cannot use that weapon, or `""` if it can.

    The glossary entry *Weapons and Size*, PHB 220. Camille, asked on
    `#1241` whether to build the weapon-size model at all, 2026-11-11:

      > *"reference the glossary entry in the compendium entitled weapons
      > and size. Build it."*

    Three of the entry's rules are refusals and they are the three here.
    Quoted rather than paraphrased, because each turns on a word:

    * *"a Small character (such as a halfling) can't use a two-handed
      weapon"* -- no melee/ranged qualifier, and the tables mark a crossbow
      Two-Handed. **This is the one that bites today**: 4 of the 5 Small
      characters in a 78-character deal were holding one. `#1246`.
    * *"A creature can't use an undersized one-handed weapon at all; its
      hand is too large to effectively hold the weapon's small grip."*
      One-handed only -- an undersized *two-handed* weapon is not refused
      by the page, so it is not refused here.
    * *"Creatures can't use weapons designed for creatures larger than
      themselves."* This is the one `rt:r10-t0` waives, through
      `Gear.oversized`.

    **A reason rather than a bool**, so a caller can say which rule
    refused -- a bare False would have made the three indistinguishable at
    the one place that reports them.

    The entry's other four rules are not refusals and are not here: the
    damage-die step for Large and larger wielders (a stat block prints a
    finished number, so the engine does not rescale one), the Large
    two-handed-as-one-handed allowance, the versatile clause, and the reach
    bonus for a creature with natural reach.
    """
    from .components import Gear, Position

    pos = world.get(eid, Position)
    mine = pos.size if pos is not None else Size.MEDIUM
    gear = world.get(eid, Gear)
    allowance = gear.oversized if gear is not None else 0

    if mine is Size.SMALL and weapon.hands == "two-handed":
        return "a small wielder cannot use a two-handed weapon"

    # **A fourth refusal, and this one is not the glossary's.**
    # `cf:monk-f1` prints *"you must have a hand free to use your `w3678`,
    # even if you're kicking, kneeing, elbowing, or head-butting"* -- so a
    # natural weapon is refused when both hands are full. `Gear.natural`
    # and not the group: `w3635` and `w3724` are unarmed-group weapons a
    # character buys and holds.
    #
    # **`Gear.melee` is what actually enforces it**, because this function
    # has no production caller -- only `drivers`. That is a finding about
    # the `#1241` glossary work rather than about the monk, and it is why
    # the refusal lives in `melee` as well: a rule written only here would
    # be read by nobody, which is the shape `engine/CLAUDE.md` opens with.
    # Carried here too so the two cannot disagree the day somebody wires
    # this up. `#1276`.
    if weapon.natural and gear is not None and gear.hands_free < 1:
        return "a natural weapon needs a hand free"

    # **Medium and smaller are one band, and that is the page talking
    # rather than a convenience.** *"Small characters use the same weapons
    # that Medium creatures do"*, and *"Large, Huge, and Gargantuan
    # creatures use weapons that are specially sized for them"* -- so only
    # the three big categories are a separate weapon, and the tables are
    # the rest. Comparing the raw `Size.order` instead refused a Small
    # character an ordinary Medium weapon, which is the opposite of the
    # first sentence; `drivers.weapon_size`'s last arm caught it.
    #
    # The same collapse `Size.squares` already makes for the grid, and for
    # a related reason: Tiny, Small and Medium are not meaningfully
    # different scales here.
    def band(size: Size) -> int:
        return max(Size.MEDIUM.order, size.order)

    ours, theirs = band(mine), band(weapon.size)
    if theirs < ours and weapon.hands == "one-handed":
        return "an undersized one-handed weapon has too small a grip"
    if theirs > ours + allowance:
        return "the weapon is made for a larger creature"
    return ""


#: The printed run-up: *"if you move at least 2 squares before making the
#: jump"*. PHB 183, under Athletics.
RUN_UP = 2


def has_running_start(world: World, eid: int) -> bool:
    """Does this creature's next jump get the running-start divisor?

    The printed rule is one sentence under Athletics/Jump (PHB 183):

      > *"Running Start: If you move at least 2 squares before making the
      > jump, divide your check result by 5, not 10."*

    So the base is the **standing** jump and a run-up is the improvement,
    which is the direction worth saying out loud -- `p9301` already read
    `// 10` and was correct, and the clause it was missing makes the jump
    *longer* rather than shorter. The page's own worked example settles it:
    a result of 24 is 4.8 squares with a run-up and 2.4 without.

    Two ways to have one, which is why this reader exists rather than the
    rows asking `moved_this_action` themselves:

    * **Run up to it** -- `Movement.went >= RUN_UP`. `went` counts the
      squares of the creature's most recent walk and `dsl.use` does not
      clear it, so a walk earlier in the turn is still visible when the
      jumping row's body runs. That is the printed condition rather than a
      convenience: a walk before the jump is what the sentence asks for.
    * **Be granted one** -- `c.running_start`, for the cards that say a
      creature is *always* considered to have one, or that one particular
      jump counts as having one.

    It answers about the creature, not about a jump, because nothing in
    this engine models a jump as a thing with properties -- `c.jump` takes
    a number of squares and the divisor belongs to the row holding the
    card.
    """
    mv = world.get(eid, Movement)
    if mv is None:
        return False
    return bool(mv.run_up) or mv.went >= RUN_UP


def ran_this_action(world: World, eid: int) -> bool:
    """Was this creature's current move action a **run**?

    The other half of the Stealth rule, where running is -10 rather than
    -5. Off `Movement.went_kind`, which `movement.walk` stamps from the
    `kind` it was handed -- the same word `MoveStart.kind_` carries and
    `movement.PRICED_KINDS` prices, so "ran" needed no new bookkeeping.
    """
    mv = world.get(eid, Movement)
    return mv is not None and mv.went_kind == "run"


def speed(world: World, eid: int, ctx: dict[str, Any] | None = None) -> int:
    """How far this creature moves, for the kind of move it is making.

    `ctx` is the attack context's `{"charge": True}` and nothing else so far.
    It was `{}` at every call site, so "+4 to speed when charging" -- a gate
    on a key the context did not carry -- was silently false, and ungating it
    would have been a bonus to all movement, which is not the printed line.
    The three places that measure a charge's run pass the word; everything
    else measures an ordinary move and passes nothing.

    **And `target` now, which is WHO is being charged.** `i1333x1` prints
    *"when charging an enemy marked by you, you gain a +2 item bonus to
    speed"* -- a gate on the victim, not on the charge -- and the context
    carried only the word, so the run was longer against every enemy. All
    four sites that measure a charge know their victim or can be asked
    per foe; `actions.legal` reads the base once and re-measures only
    when a creature's answer differs, so a board with no such row pays
    one extra `speed` call per enemy and nothing else. #1515.

    An ordinary move passes neither key, so a gate on `target` is
    correctly false for it.
    """
    mv = world.get(eid, Movement)
    if mv is None:
        return 0
    # **Swimming without a swim speed is a skill check, and it answers
    # here** -- because this is the one place speed resolves, so the crawl's
    # half, the run's +2 and `Cast.speed_of` all read the same number rather
    # than three callers each remembering to ask. DMG p44, PHB p183, #949.
    #
    # `None` is "not a swim" and leaves the land speed alone; a number is
    # the printed answer, and **0 is a failed check** rather than an absent
    # one -- which is why this returns rather than falling through to the
    # modifiers. A creature that failed its check stays where it is, and a
    # speed bonus does not buy its way past a failure.
    #
    # **The terrain test is inline and first, deliberately.** This function
    # is the most-called read in the engine -- every menu draw asks it per
    # creature -- so the dry-land path must stay one set membership test.
    # Calling into `movement.swims` unconditionally put a module import and
    # a second component fetch on that path for every creature in every
    # fight, to answer "no" in all of them.
    if "aquatic" in getattr(world, "terrain", frozenset()):
        from .movement import swims

        swum = swims(world, eid)
        if swum is not None:
            return swum
    # **And climbing, which answers the same way for the same reason.** PHB
    # p183 gives Climb and Swim the same shape on the same page, so the same
    # three-way answer applies: `None` is "not a climb", a number is the
    # printed budget and 0 is a failed check that a speed bonus must not buy
    # past.
    #
    # Gated on the square being a climbable surface before the import, which
    # is the cheap test `swims` makes of the terrain -- `Grid.climb_dc` is
    # empty on every board today, so the ordinary path stays one dict lookup
    # on the hottest read in the engine. #1300.
    if world.grid.climb_dc:
        from .movement import climbs

        climbed = climbs(world, eid)
        if climbed is not None:
            return climbed
    base = mv.speed
    # **A block printing "Speed 0, fly 6" moves by flying, and until now it
    # did not move at all.** `Movement.speed` is the printed land speed and
    # every budget in `actions.py` -- walk, shift, charge, run -- reads this
    # function, so a creature with no land speed got 0 squares for all four.
    # Measured over `game.db`: **47 of 3,142 stat blocks** are speed 0 with a
    # mode, and they were immobile in every fight.
    #
    # Restricted to flight **deliberately**, and the corpus is why it costs
    # nothing: all 47 can fly (45 fly-only, 2 fly and swim), so there is no
    # climb-only or swim-only block to leave behind. Those two would need a
    # surface and water to be a budget at all -- `swims` and `climbs` above
    # answer them from the terrain, which is the right place -- and writing a
    # general "best mode" fallback here would have invented a rule for cases
    # the corpus does not contain.
    #
    # Before the `speed` modifier, so a bonus adds to the flier's own number
    # rather than replacing it.
    if base == 0:
        flying = mv.modes.get("fly", 0)
        if isinstance(flying, int) and flying > 0:
            base = flying
    mods = world.get(eid, Mods)
    if mods is not None:
        base += mods.total("speed", ctx or {})
    return _after_conditions(world, eid, base)


def _after_conditions(world: World, eid: int, base: int) -> int:
    """What a condition does to a distance already worked out.

    Lifted out of `speed` so the `mode=` read cannot drift from the land
    read: a dazed flier and a dazed walker are capped and halved by the
    same code rather than by two copies of it.
    """
    halved = False
    for c in active(world, eid):
        # `rules_for`, not `rules`: a dozen rows waive part of what a
        # condition costs without lifting the condition itself. #508.
        r = rules_for(world, eid, c)
        cap = r.speed_cap
        if cap is not None:
            base = min(base, cap)
        halved = halved or r.halve_speed
        if r.cannot_move:
            return 0
    if halved:
        base //= 2
    return max(0, base)


def mode_speed(world: World, eid: int, mode: str) -> int:
    """How far this creature moves **in one named mode**. `"fly"`, `"climb"`,
    `"swim"`, `"burrow"`, `"teleport"` -- whatever `Movement.modes` holds.

    `speed` answers "how far does it move", which is the land budget plus
    the flight fallback above; this answers "how far is its climb", which
    is a different question and had no reader. Two rows print a sentence
    about one mode's own distance -- `i1066p1`'s summon is `speed=0,
    modes={"fly": 6}` and `i839p1` doubles *climbing* movement somebody
    else granted -- and both could only reach `Movement.modes` by hand.

    **The `"speed"` modifier is deliberately not added.** It is the land
    bonus, and whether "+2 speed" lengthens a climb is a printed question
    nobody here has answered; adding it would decide that silently. The
    condition layer *is* applied, because a dazed creature's flight is
    capped by the same sentence that caps its walk.

    0 for a mode the creature does not have, which reads the same as a
    mode it has at 0 -- `Movement.modes` does not distinguish them and no
    printed row asks.
    """
    mv = world.get(eid, Movement)
    if mv is None:
        return 0
    far = mv.modes.get(mode, 0)
    if not isinstance(far, int) or far <= 0:
        return 0
    return _after_conditions(world, eid, far)


def level_term(world: World, eid: int, scale: str) -> int:
    """What this creature's level is worth, under the current setting."""
    stats = world.get(eid, Stats)
    level = stats.level if stats else 1
    if scale == "pc":
        return world.scaling.pc(level)
    if scale == "monster":
        return world.scaling.monster(level)
    return 0


def lends(world: World, eid: int, what: str) -> int | None:
    """Who this creature borrows `what` from, if anybody.

    `Relation.LENDS_NUMBERS` carries which numbers on its `via`:
    `defences`, or `skills:a+b` for a named list. `what` is matched
    against both -- `"defences"`, or `"skill:stealth"`.

    First lender wins. No card lends a creature two sets of numbers, and
    composing them would invent a rule no page states -- the same
    reasoning, and the same words, as `dsl._reshaped`.
    """

    for lender in world.relations.targets(_Relation.LENDS_NUMBERS, eid):
        words = set(
            world.relations.via(_Relation.LENDS_NUMBERS, eid, lender)
            .split(",")
        )
        if what in words:
            return lender
        if what.startswith("skill:"):
            named = {
                one
                for w in words if w.startswith("skills:")
                for one in w.split(":", 1)[1].split("+")
            }
            # `*` is "every check", which `i1662p1` prints and `f3777`
            # does not -- see `Cast.lend_checks`.
            if "*" in named or what.split(":", 1)[1] in named:
                return lender
    return None


def defence(world: World, eid: int, d: Defense, ctx: dict | None = None) -> int:
    """A defence as the attacker sees it: base, level, modifiers, conditions.

    The stored value has no level in it -- see `engine/scaling.py` -- so this
    is the one place a defence gains one, and turning scaling off turns it
    off everywhere at once.

    **`Defense.ANY` resolves here**, to the lowest of the four. A printed
    "vs. Any" hits if it would hit any defence, and one roll against the
    weakest answers that identically -- so the whole construction is a
    lookup rather than four rolls. Doing it here rather than in a row is
    what makes it correct: the row that needed it first chose its target
    defence from `Defenses.base`, which carries no level, no modifier and
    no condition, so a creature whose Reflex was being penalised was still
    attacked on whatever it was weakest at before the fight started. #360.
    """
    if d is Defense.ANY:
        return min(defence(world, eid, each, ctx) for each in DEFENCES)
    defs = world.need(eid, Defenses)
    base = defs.base(d) + level_term(world, eid, defs.scale)
    # **"The creature can use your defenses in place of its own (not
    # including any temporary bonuses or penalties)."** A substitution of
    # the untouched number -- the lender's printed defence and its level
    # term -- and nothing else moves: the borrower's own modifiers and
    # conditions still apply on top, which is what the parenthetical
    # excludes and what a difference between the two creatures could not
    # express. A difference drifts the moment either one is modified, and
    # a defence is what a fight spends its time changing.
    borrowed = lends(world, eid, "defences")
    if borrowed is not None:
        lent = world.get(borrowed, Defenses)
        if lent is not None:
            base = lent.base(d) + level_term(world, borrowed, lent.scale)
    mods = world.get(eid, Mods)
    if mods is not None:
        base += mods.total(d.value, ctx or {})
    for c in active(world, eid):
        rules = rules_for(world, eid, c)
        base += rules.defences.get(d, 0)
        # **The gated half, and the gate is the whole of its correctness.**
        # Prone's printed bonus applies only to a ranged attack from a
        # nonadjacent enemy, so a flat `+2 vs ranged` would be wrong for an
        # adjacent archer and a flat `+2` wrong for everything. Both halves
        # come out of the context the caller already passes -- `ranged` and
        # `attacker`, two of the 23 keys `resolve.attack` builds.
        #
        # **No context means no bonus**, which is the safe direction here
        # and deliberate: the ~60 callers that ask about a creature rather
        # than about a swing cannot say whether an attack is ranged, and
        # claiming the bonus for them would raise a defence against a melee
        # attack. A reader wanting the forecast has to name the attacker.
        if rules.ranged_defences and ctx:
            shooter = ctx.get("attacker")
            if (ctx.get("ranged") and isinstance(shooter, int)
                    and not adjacent(world, shooter, eid)):
                base += rules.ranged_defences.get(d, 0)
    return base


def attack_penalty(world: World, eid: int) -> int:
    """What the attacker's own conditions cost it, before modifiers."""
    return sum(rules_for(world, eid, c).attack for c in active(world, eid))


def deals_half(world: World, eid: int) -> bool:
    return any(rules_for(world, eid, c).weakened for c in active(world, eid))


@cache
def deals_damage(ref: str, *, over_time: bool = True) -> bool:
    """Does this power *normally* deal damage -- from either of the two
    places damage comes from?

    **The header alone is the trap, and `i1560p1`'s own docstring called
    it.** Several cards end "if the power doesn\'t normally deal damage, no
    extra damage is dealt", and `get(ref).damage is None` looks like the
    question. It is not: **3,518** declared rows carry `damage=None` in the
    header and deal damage in the body through `c.damage`, `p992` among
    them. A header-only gate would have suppressed the rider on most of the
    rows that should get it -- which is the fault pointed the other way, and
    the reason that row carried a symbol instead of a fix.

    So both places are read: the declared expression, or a damage call in
    the body. `7,015` rows say it in the header, `3,518` only in the body.

    **"Normally" is the row, not the roll.** A power that happens to roll
    zero still normally deals damage, and one that deals it only through a
    *rider* does not -- so this reads what the row can do and never the
    event.

    Cached: the answer is static for a given ref, and it reads source.
    Unknown ref answers **False**, because a rider cannot pay out on a power
    nobody declared and the alternative pays on every typo. #782.

    `over_time=False` leaves out one that only lays damage over time.
    """
    import ast
    import inspect
    import textwrap

    from .dsl import get

    row = get(ref)
    if row is None:
        return False
    if row.damage is not None:
        return True
    fn = next((getattr(row, a) for a in ("body", "fn", "func")
               if callable(getattr(row, a, None))), None)
    # **`ast`, not a regex over the source.** `inspect.getsource` includes
    # the docstring, and a row explaining *why* it does not call `c.damage`
    # would have matched a text search -- a false positive in the direction
    # that pays the rider on a power the card excludes. A `Call` node cannot
    # be in a docstring or a comment.
    #
    # A helper the body hands its `Cast` to is read as well: 27 rows deal all their
    # damage in one. #2713.
    todo: list[Any] = [fn]
    seen: set[Any] = set()
    while todo:
        fn: Any = todo.pop()
        code = getattr(fn, "__code__", None)
        if code is None or code in seen:
            continue
        seen.add(code)
        try:
            tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        except (OSError, TypeError, SyntaxError):
            continue
        known = {**fn.__globals__, **{
            name: cell.cell_contents for name, cell in zip(
                code.co_freevars, fn.__closure__ or (), strict=True)}}
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            if isinstance(n.func, ast.Attribute):
                if n.func.attr in {"damage", "half_damage", "flat"} or (over_time and (
                        n.func.attr == "ongoing" or any(k.arg == "ongoing" for k in n.keywords))):
                    return True
            elif isinstance(n.func, ast.Name) and any(
                    isinstance(a, ast.Name) and a.id == "c" for a in n.args):
                todo.append(known.get(n.func.id))
    return False


def takes_extra(hit: Any) -> bool:
    """"An effect that deals no damage cannot deal extra damage": may this hit be added to?

    Asked before a once-a-turn use is spent on somebody's `Hit`, or traded for something
    else. It reads the card; what the hit then deals, `engine/settle.py` waits for. Damage
    over time alone does not count: no roll is made for it. A trap, or anything else that
    is no row, may be added to. #2713.
    """
    from .dsl import get

    ref = getattr(hit, "power", "")
    return not ref or get(ref) is None or deals_damage(ref, over_time=False)


#: Roles whose whole point is to stay out of melee, whatever else they can
#: also do. Read alongside what a creature *can* reach with, because the two
#: answer different questions.
_STANDOFF = {"artillery", "controller", "lurker"}


def range_profile(world: World, eid: int) -> str:
    """What this creature can reach with: melee, ranged, hybrid, or none.

    Derived from its own declared rows rather than written down anywhere.
    A hand-applied tag would be one more thing to keep in step with the
    content, and the content already says it -- every row carries its reach
    in the header, which is exactly the point of the header being data.
    """
    from .components import Powers
    from .dsl import branches_for, get, reach_of

    known = world.get(eid, Powers)
    if known is None:
        return "none"
    near = far = False
    for ref in known.all:
        p = get(ref)
        if p is None or not p.is_attack:
            continue
        # Through the per-creature readers: a feat that offers this creature
        # a ranged aiming of a melee row changes what it *prefers*, and the
        # AI reads this to decide whether to close. Reading the print alone
        # made the fourth site the one the grant was missed at. #614.
        for branch in branches_for(world, eid, p):
            kind = reach_of(world, eid, p, branch).kind
            far = far or kind in ("ranged", "area_burst")
            near = near or kind in ("melee", "close_burst", "close_blast")
    if far and near:
        return "hybrid"
    return "ranged" if far else "melee" if near else "none"


def prefers_range(world: World, eid: int) -> bool:
    """Does this creature want to be *out* of melee?

    Capability alone does not say. Nearly every ranged monster also carries
    a melee basic, so by reach almost none of them are purely ranged -- at
    the heroic tier it is 44 melee and 25 hybrid, and not one pure shooter.
    What separates an artillery that happens to have claws from a brute
    that happens to throw something is the role it was written for, which
    the stat block already records.
    """
    profile = range_profile(world, eid)
    if profile in ("melee", "none"):
        return False
    if profile == "ranged":
        return True
    return (stat_block(world, eid).get("role") or "") in _STANDOFF


def stat_block(world: World, eid: int) -> Mapping[str, Any]:
    """The compendium row behind a creature, or `{}` if it has none.

    **The one place `query` reaches into `content`.** `engine/CLAUDE.md` counts
    those sites and asks that no sixth be added; this is written so there is one
    fewer. It was two reads of the identical shape -- `standoff` here and
    `Cast._stat_block` -- and `Cast` now delegates, so the seam goes from five
    sites to four.

    A character, a companion and a summon are all typeless: only an `Ident`
    naming an `m` ref has a block to read.
    """

    ident = world.get(eid, Ident)
    if ident is None or not ident.ref.startswith("m"):
        return {}
    from combat_engine.content.loader import card

    try:
        return card(ident.ref)
    except Exception:          # a ref with no row is simply typeless
        return {}


def alignment(world: World, eid: int) -> str:
    """The printed alignment word, or `""` for a creature with no stat block.

    One of `unaligned`, `evil`, `chaotic evil`, `good`, `lawful good`, `any`
    -- the six the page prints, as `monster.alignment` stores them since
    `#1421`. Four heroic rows print a clause about it and none could ask:
    *"against an evil immortal creature"*, *"if the target is evil or
    chaotic evil"*, *"an evil creature that uses this weapon"*, *"against
    evil creatures"*.

    **The word and not a boolean**, because `i2195p1` is about the
    difference: it dazes an evil target and dazes a *chaotic* evil one save
    ends, so a reader answering only "is it evil" collapses the thing that
    row says. `evil_at` below is the common question written over this one.

    **`""` for a character, a companion or a summon, and that is the honest
    answer rather than a default.** Those are typeless -- `stat_block`
    returns `{}` -- and the page prints no alignment for a player character.
    Defaulting to `unaligned` would be worse than empty in the direction
    that matters: it reads like a fact. Every caller should treat `""` as
    "not known to be", which is what `evil_at` does.

    **`any` is not `evil`.** 44 creatures in `game.db` print it, meaning
    their alignment is not fixed, and a row paying out against evil
    creatures must not pay against those -- the whole reason the column
    holds six words rather than a flag.
    """
    return str(stat_block(world, eid).get("alignment") or "")


def evil_at(world: World, eid: int) -> bool:
    """Is this creature printed as evil -- either sort of evil.

    The question three of the four rows actually ask. `chaotic evil` counts:
    a card saying "an evil creature" means both printed shades, and only
    `i2195p1` separates them, which it does by reading `alignment` itself.

    False for a creature with no stat block, and false for `any` -- see
    `alignment` above for why neither is a default standing in for a fact.
    """
    return alignment(world, eid) in ("evil", "chaotic evil")


def hindering_at(world: World, square: Square) -> bool:
    """Does any live zone make this square hindering terrain?

    The readable half of `c.zone(hindering=)`. Four content rows already
    print a constraint about this category and none could ask -- "but not
    into hindering terrain" is a limit on where a push or a teleport may
    put somebody, and with no reader each of them dropped the clause.

    A property of the **square**, not of a creature, because that is what
    the printed constraints are about: a destination is or is not hindering
    before anybody stands in it.

    Hurting is deliberately the test and sight is not. The category hinders
    and damages while leaving line of sight alone, which is what separates
    it from `blocks_sight` and from `obscured`. #952.
    """
    return any(
        zone.hindering and square in zone.squares
        for _eid, zone in world.zones.all()
    )


def is_minion(world: World, eid: int) -> bool:
    """Is this creature a minion? Read off its stat block's own column.

    **Here rather than only on `Cast`** because two layers need it and the
    rule is not a row's to apply. `Cast.is_minion` is what a content row
    gating on "a nonminion enemy" asks; `resolve.deal_damage` needs the same
    answer with no `Cast` in hand, and a read hand-written in two places is
    the bug rather than the convenience. `Cast.is_minion` delegates here.

    **The column, never a hit point count.** They agree on almost every row
    -- a minion is printed with one -- but the corpus says not always:
    **384** rows carry the column and all 384 have 1 hp, while **2** rows
    have 1 hp and are *not* minions. So `max_hp <= 1` is wrong for those two
    and wrong for anything ground down to one, a `Summon(hp=1)`, or a
    conjuration standing in for a creature.

    A creature with no stat block -- a character, a companion, a summon --
    is never a minion, which is the printed rule and falls out of
    `stat_block` returning `{}`.
    """
    return bool(stat_block(world, eid).get("minion"))


def race_of(world: World, eid: int) -> str:
    """A character's race, by ref -- `r4` -- or `""` for anything without one.

    **The race was on the board all along.** #411 reports it "discarded at
    creation and cannot be recovered", and two content files say the same in
    their docstrings ("nothing carries a creature's race"). It is in
    `Build.choices` as `race:<ref>`, put there deliberately and documented on
    `chargen.Character.race` -- the same way the warlock's pact element rides
    there. What was missing was a reader, which is why three separate rows
    worked around it: a local `_has_race` in `items/head.py` scanned `Powers.known` for an
    `rt:<race>-` trait, and two more rows carry `dropped=("c.race_of()",)`
    having named this verb exactly.

    **A ref, never a word.** `kinds_of` answers a creature's *type* words and a
    race is not one of them -- a character has no type line, and the origin
    sentence 21 races print gives a shared word (`fey` is r3's and r4's and
    every other fey creature's), so matching on it answers the wrong question.
    The ref is also the only spelling allowed in a tracked file: `cls` holds
    `r33` for a racial power for precisely this reason.

    Empty for a monster, which carries its race in its own type line and should
    be asked with `is_kind` instead.
    """
    from .components import Build

    held = world.get(eid, Build)
    if held is None:
        return ""
    for choice in held.choices:
        if choice.startswith("race:"):
            return choice.split(":", 1)[1]
    return ""


@lru_cache(maxsize=1)
def _race_skills() -> dict[str, tuple[tuple[str, int], ...]]:
    """`race_skill`, by race ref. One read of the database, cached.

    A race absent from the mapping printed no skill-bonus line. See the
    table's own comment: for `r7` that is a **fact** -- its benefit is an
    extra trained skill of the character's choosing -- and for nine variant
    races it means the page restates only its differences from a parent. A
    reader must not fill either one in. #694.
    """
    from combat_engine.db import game

    out: dict[str, list[tuple[str, int]]] = {}
    try:
        rows = game().execute("SELECT race, skill, bonus FROM race_skill")
    except Exception:
        return {}
    for race, skill, bonus in rows:
        out.setdefault(race, []).append((skill, int(bonus)))
    return {race: tuple(pairs) for race, pairs in out.items()}


def race_skills(race: str) -> tuple[tuple[str, int], ...]:
    """Which skills that race is good at, as `(skill, bonus)` pairs.

    The racial twin of `class_skill`, which `chargen` has read since #565.
    `race_of` answers *which* race a character is and said nothing about
    what it is good at, and `f2900` is the row that needs the second half:
    *"a +2 racial bonus to one skill to which the chosen race gains a
    bonus"*. #694.

    **Takes a ref, like everything else about a race** -- `race_skills("r1")`
    -- and not a creature, because the race a row asks about is often not
    the one the character is: `f2900`'s is a race the changeling *imitates*.
    Ask `race_of` first when the caster's own is what is wanted.

    Empty for a race printing no such line, and that is not the same as "no
    bonus to anything": see `_race_skills`.
    """
    return _race_skills().get(race, ())


@lru_cache(maxsize=1)
def race_sizes() -> dict[str, str]:
    """Every printed race's ref and size word, from the database.

    Here because "any Medium humanoid" is a printed pool and not a list
    anybody should keep by hand: `p2472` prints exactly that, and `f2900`
    chooses out of it. Lowercase, and empty for the nine variant races whose
    page leaves the column blank and prints the size in their traits.
    """
    from combat_engine.db import game

    try:
        return {ref: (size or "").lower()
                for ref, size in game().execute("SELECT ref, size FROM race")}
    except Exception:
        return {}


def races_sized(size: str) -> tuple[str, ...]:
    """Every race of that printed size, by ref, in ref order.

    `races_sized("medium")` is the pool `p2472` prints -- "the appearance of
    any Medium humanoid" -- and the one `f2900` chooses a race from.
    """
    want = size.strip().lower()
    return tuple(sorted(
        ref for ref, printed in race_sizes().items() if printed == want
    ))


def _type_word(raw: str) -> str:
    """One type word, as a power asks for it.

    The compendium's type line parenthesises its subtypes -- `"(undead)"`,
    `"spider)"`, `"(mount"` -- and 60 of the 144 distinct words carry a
    stray bracket on at least one block, `undead` on all 393 of them. So the
    strip is not cosmetic: without it `c.is_kind("undead")` is False
    everywhere.

    **Pulled out so `kinds_of` and `printed_kinds` cannot disagree.** They
    did for one draft: `printed_kinds` read the raw column and reported
    `spider` absent from a corpus with 33 spiders in it, which nearly got
    filed as a 393-block ETL bug. The live reader had been right all along.
    """
    return raw.strip("() ,.").lower()


def inside_count(world: World, eid: int) -> int:
    """How many creatures that one has swallowed.

    The reader a **Requirement** needs: `requires=` is handed
    `(world, eid)` and has no `Cast`, so `c.swallowed_by` cannot serve it.
    `m412a2` prints *"must not have two creatures removed from play"* and
    counted live effects whose `source` was the swallower and whose label
    matched its own -- which worked only because it was the only card
    using that label. #1489.
    """
    from .types import Relation

    return len(world.relations.targets(Relation.SWALLOWED_BY, eid))


@lru_cache(maxsize=1)
def _trait_gated() -> dict[str, str]:
    """Item ref -> the racial trait ref its printed Requirement names.

    `item.requires_trait`, one read, cached. Empty when the column is
    absent, which is a database built before that importer landed rather
    than a game whose items restrict nothing -- the same distinction
    `_item_sets` draws above, and harmless here because the one reader
    counts and a count of zero is the honest answer either way.
    """
    from combat_engine.db import game

    try:
        rows = game().execute(
            "SELECT ref, requires_trait FROM item WHERE requires_trait != ''"
        ).fetchall()
    except Exception:
        return {}
    return {ref: trait for ref, trait in rows}


def trait_gated_worn(world: World, eid: int) -> int:
    """How many worn items name a racial trait this creature **has**.

    `f443` prints *"for each r28 component you have, your p2485 racial
    power grants 1 extra temporary hit point"*. A component is an ordinary
    magic item whose printed Requirement names a racial trait -- the
    category page says they *"have categories, such as armor, weapons,
    implements, clothing, rings, and wondrous items, and they occupy
    [its] item slots"* -- so counting them is a `Gear.worn` read and not a
    new component. #1576, #1585.

    **Gated on holding the trait, not on matching the race.** The trait
    ref embeds its race (`rt:<race>-<n>`), so a prefix test on
    `race_of` would get the same answer on this corpus and would be
    answering a different question: a character who somehow wears a
    component without the trait is not entitled to the bonus, and the
    trait is what the page names. `Powers.known` carries racial traits by
    ref -- the same place `race_of`'s docstring records three rows
    scanning for an `rt:<race>-` entry -- so this asks it directly.

    `Gear.worn` rather than `Gear.carried`: a component is *"attached to
    or embedded in"* the creature and occupies a slot, which is what
    `worn` means. `equipment.equip`'s own comment is why one read is
    enough -- it records **every** magic item on the creature, the
    wielded weapon included.

    0 for a creature with no `Gear` or no `Powers`, which is every
    monster.
    """
    gear = world.get(eid, Gear)
    powers = world.get(eid, Powers)
    if gear is None or powers is None:
        return 0
    held = set(powers.known)
    gated = _trait_gated()
    return sum(1 for magic in gear.worn.values() if gated.get(magic.ref) in held)


@lru_cache(maxsize=1)
def _item_sets() -> dict[str, tuple[str, ...]]:
    """`item_set`, members by set ref and in printed order. One read, cached.

    Empty when the table is absent, which is a database built before the
    `item_set` importer landed and **not** a game with no sets. `set_of`
    returning `""` cannot tell those apart, which is why the raise is on
    `Cast.item_set` rather than here: a row whose own item is in no set is
    an authoring fault, and an empty table is a stale `game.db`.

    Four of the 68 members name an item with no row in `game.db` at all.
    They stay in the mapping: membership is what the set page printed, and
    an item the game does not hold simply never turns up in `Gear`, which
    is the right count rather than a missing one. #1478.
    """
    from combat_engine.db import game

    out: dict[str, list[str]] = {}
    try:
        rows = game().execute(
            "SELECT set_ref, member_ref FROM item_set ORDER BY set_ref, ord"
        )
    except Exception:
        return {}
    for set_ref, member in rows:
        out.setdefault(set_ref, []).append(member)
    return {ref: tuple(members) for ref, members in out.items()}


@lru_cache(maxsize=512)
def set_of(item_ref: str) -> str:
    """Which printed set an item belongs to, or `""` for the ones in none.

    Takes the **entry** ref — `i2176`, not `i2176x1` — because a set groups
    objects and not the rows printed on them. `dsl.entry_of` turns one into
    the other and `Cast.item_set` is where that happens.

    Cached per ref rather than built as a reverse mapping: 15 sets is a
    short walk, and a reverse dict would have to decide what to do about an
    item in two sets. Nothing in the data is, and inventing an answer for
    it here would be a guess nobody could see.
    """
    for set_ref, members in _item_sets().items():
        if item_ref in members:
            return set_ref
    return ""


def set_items_on(
    world: World, eid: int, set_ref: str, *, carried: bool = False
) -> int:
    """How many items of that set the creature **wears or wields**.

    `Gear.worn` is the one honest place to count from and
    `equipment.equip`'s own comment is why: it records *every* magic item
    on the creature **including the one that is a weapon**, because the
    weapon additionally carries the bonus but "what magic is this creature
    carrying" has to have one answer. `i433` is the case that needs it —
    five members across feet, implement, weapon and neck — so a set
    spanning hands and body counts from one read rather than four.

    `carried=True` adds `Gear.carried`, the pack rather than the body. One
    of the three printed clauses says *have* where the other two say *wears
    or wields*, and that is the difference.

    `Gear.left_hanging` is deliberately counted by **neither**: a lantern
    left working on the floor is on no other list by construction (#1475),
    and no printed set clause asks about a set item put down.
    """
    gear = world.get(eid, Gear)
    if gear is None:
        return 0
    members = _item_sets().get(set_ref, ())
    if not members:
        return 0
    have = {magic.ref for magic in gear.worn.values()}
    if carried:
        have |= set(gear.carried)
    return sum(1 for ref in members if ref in have)


@lru_cache(maxsize=1)
def block_categories() -> dict[str, str]:
    """Every item block's printed category, by **block** ref.

    `feat_categories`' sibling and written to its shape for the same
    reasons. Keyed by the block (`i476x1`) rather than the item (`i476`),
    because what a row is handed is the ref of the power being used --
    `ctx["power"]` in an attack context, `ev.power` on a `Hit` -- and
    making every caller map block to entry first is the lookup this table
    exists to save.

    **Four cards want it and they want it in three different wordings**:
    *"attack rolls with alchemical items"* (`i476x1`), *"consumable
    alchemical item powers"* (`i468x1`), and two feats about using one. So
    this returns the category string and lets the row compare, rather than
    offering an `is_alchemical` that would have to guess which of the two
    categories each card means. `Consumable` and `Alchemical Item` are
    separate values in the column and the cards do distinguish them.

    Without it each of those rows would have hand-rolled the same join and
    the tree would hold four spellings of one question -- the synonym fault
    `content/CLAUDE.md` is about, which cost twelve rows a false ready
    once.

    Cached for `feat_categories`' reason: one query, and the database does
    not change inside a run.
    """
    from combat_engine.db import game

    try:
        return {
            ref: (category or "")
            for ref, category in game().execute(
                "SELECT b.ref, i.category FROM item_block b "
                "JOIN item i ON i.ref = b.item_ref"
            )
        }
    except Exception:
        # Same bargain as `feat_categories`: a tree with no built database
        # still has to answer, and a row raising because `game.db` is
        # absent is a worse fault than an empty table.
        return {}


@lru_cache(maxsize=1)
def feat_categories() -> dict[str, str]:
    """Every feat's printed category, by ref, from the database.

    The bracket after a feat's printed name -- `feat.category` -- and the
    only thing in this engine that reads it. Nine feats carry `Rune`, and
    `f2613` pays a bonus "equal to the number of rune feats you have".

    **The table is also the test for what a feat is.** A feat is an ordinary
    row in `Powers.known` with nothing in its header to mark it one, so
    "which of these refs are feats" was unanswerable from the registry;
    being in this table is exactly it.

    Cached: one query, and the database does not change inside a run -- the
    bargain `printed_kinds` below strikes for the same reason.
    """
    from combat_engine.db import game

    try:
        return {ref: (category or "") for ref, category in game().execute(
            "SELECT ref, category FROM feat")}
    except Exception:
        # A tree with no built database still has to answer. Content asks
        # this through `c.feats`, and a row raising because `game.db` is
        # absent would be a worse fault than a count of nought.
        return {}


def feats_of(world: World, eid: int, category: str = "") -> tuple[str, ...]:
    """The feats this creature has, by ref, optionally of one category.

    `f2613`, `f2614` and `f2615` all pay something "equal to the number of
    rune feats you have", and nothing counted a character's feats at all --
    `RUNE_FEATS = ("c.feats(category=)",)` is the marker all three carried
    and `defenders_b.py` has held that spelling since before the reader
    existed. #692.

    **Matched as a substring, case-folded**, because two cells carry a comma
    and one of them is a single category naming three classes -- `leaks.py`'s
    category walk records measuring that rather than splitting on it. "Rune"
    matches `Rune` and nothing else in the corpus.
    """
    known = world.get(eid, Powers)
    if known is None:
        return ()
    every = feat_categories()
    mine = [ref for ref in known.known if ref in every]
    if category:
        want = category.strip().lower()
        mine = [ref for ref in mine if want in every[ref].lower()]
    return tuple(mine)


@lru_cache(maxsize=1)
def printed_kinds() -> frozenset[str]:
    """Every type word the corpus prints, from the database.

    The vocabulary `kinds_of` answers *out of*, enumerated for the one
    caller that has to validate a word before any creature exists to ask
    about: `c.ignores_difficult(made_by=)`, which takes a sort of creature
    and must refuse a sort of going.

    **Not a hand-kept set**, and that is the point -- there are 101 of these
    and they come off `monster.keywords`, `monster.kind` and
    `monster.origin`, so a literal list here would be wrong by the next
    import. `DIFFICULT_LABELS` is a closed set because *nothing* writes a
    sort of going but this engine; type words are data.

    Cached: one query, read at validation time, and the database does not
    change inside a run.
    """
    import json

    from combat_engine.db import game

    out: set[str] = set()
    with game() as db:
        for row in db.execute(
            "SELECT keywords, kind, origin FROM monster"
        ).fetchall():
            out |= set(json.loads(row[0] or "[]"))
            for word in (row[1], row[2]):
                if word:
                    out.add(word)
    # The same strip `kinds_of` applies, through the same function.
    return frozenset(w for w in (_type_word(w) for w in out) if w)


def on_build(world: World, eid: int, choice: str) -> bool:
    """Does this character stand on that leg of its class's fork?

    **Lifted out of `Cast` so the header gate can ask it**, which is the
    whole point. A class feature's options gate themselves on their own leg
    two different ways -- nine of the fourteen with `c.build("f0sN")` in the
    body, and five with `requires=on_leg(...)` in the header -- and six feats
    hand a character another leg's option. With the answer living in two
    places, `c.set_build` could reach the body gate and not the header one,
    so `f1217` and `f2989` would have been handed a row that still refused
    itself and the fault would have looked like the verb not working.

    `content.features.builds.on_leg` and `Cast.build` are both one line over
    this now. Same reason `kinds_of` was lifted, and the same reason
    `c.in_form` delegates here.

    Off `Build.choices`, which chargen writes once, plus anything
    `c.set_build` has laid and minus anything it took away. The displaced
    word has to stop answering: `f2989` replaces one covenant manifestation
    with another and a character on both is wrong in the same way a creature
    with two origins is.
    """
    want = choice.strip().lower()
    added = False
    for eff in world.effects.of(eid):
        # **Searched for, not anchored**, and both halves collected before
        # either is answered -- the same two traps `kinds_of` documents. The
        # label leads with the laying row's ref so `audit._claimed` can
        # credit it (#374), and `build:` is a substring of `unbuild:`.
        #
        # Returning on the first match instead would make the answer depend
        # on effect iteration order the moment one row adds a leg and
        # another takes it away.
        tag = eff.label
        if f"unbuild:{want}" in tag:
            return False
        added = added or f"build:{want}" in tag
    if added:
        return True
    held = world.get(eid, Build)
    return held is not None and want in held.choices


def build_choice(world: World, eid: int, prefix: str) -> str:
    """**Which** of something a character was dealt, where `on_build` asks
    whether it was dealt a named one.

    `Build.choices` is a set of words, and three of them are `key:value`
    pairs rather than plain legs -- `race:`, `race2:` and `multiclass:`.
    `on_build` can only confirm a value somebody already knows, so a row
    that has to *learn* the value had no way to ask. Both of the pairs
    added for that purpose say so in `Character.choices`' own comments:

        Carried at all because `f3568` has to read it from the board
        Carried at all because the fact has to reach the board: `f1120`
        rolls Charisma for "any attack power gained through a multiclass
        feat"

    -- and neither row could, because nothing read a prefix. Written here
    beside `on_build` rather than on `Cast` for `on_build`'s own reason: a
    header gate must be able to give the same answer as a body.

    `""` when the character has no such entry, which is almost every
    character for every one of these keys. Takes the prefix with or
    without its colon.

    **Only `Build.choices` and deliberately not `c.set_build`'s effects.**
    Those carry a bare leg word, so there is no value to parse out of one,
    and a row laying `build:race2:rX` to rewrite which second race a
    revenant chose is not a thing any card does. If one ever does, this is
    where it goes, and the two traps `on_build` records about ordering
    apply.
    """
    key = prefix if prefix.endswith(":") else f"{prefix}:"
    held = world.get(eid, Build)
    if held is None:
        return ""
    found = sorted(c[len(key):] for c in held.choices if c.startswith(key))
    # **Sorted and first, rather than raising on two.** A second entry
    # under one key is a chargen fault rather than something a row can do
    # anything about, and a row in the middle of a fight is the wrong
    # place to find out. Sorted so the answer is at least stable.
    return found[0] if found else ""


def kinds_of(
    world: World, eid: int, *, friendly: bool = False
) -> frozenset[str]:
    """A creature's type words: undead, goblin, beast, natural, and so on.

    Lifted out of `Cast` so `dsl.candidates` can ask it. A target line reading
    "each undead creature in the burst" is a restriction on the pool, and while
    this lived on `Cast` the only place to ask it was the body -- which means the
    row was offered against creatures it would then decline.

    Off the stat block's own type line, plus anything `c.set_origin` has written
    on and minus anything that took one away. A character has no type line, and
    nineteen races print a sentence that gives one a word anyway.

    **`friendly` admits the words a card gives only where the effect
    helps.** `i1536x1` prints *"you are considered a devil for the
    purpose of any beneficial effect"*, and the engine grades no effect
    that way -- so the proxy is the **asker's side**, which `dsl.candidates`
    has and this function does not. False by default, so every existing
    caller is unchanged and a conditional word is withheld unless
    somebody asks for it: the safe direction, since the harm the clause
    guards against is being picked out as a target.
    """
    words: set[str] = set()
    gone: set[str] = set()
    for eff in world.effects.of(eid):
        # **Searched for, not anchored.** The label leads with the laying
        # row's ref so that `audit._claimed` can credit it (#374), so the
        # marker is no longer at position zero. `unorigin:` is tested first
        # because `origin:` is a substring of it and splitting on the shorter
        # one would read "natural" out of "unorigin:natural".
        tag = eff.label
        if "unorigin:" in tag:
            gone.add(tag.split("unorigin:", 1)[1])
        elif "kindorigin:" in tag:
            # **A word the creature counts as only where the effect
            # helps it.** `i1536x1` prints *"you are considered a devil
            # for the purpose of any beneficial effect"*, and written
            # unconditionally it hands anti-devil attacks a free target.
            # `friendly` is the asker's side -- see `set_origin
            # (beneficial_only=)` for what that proxy does and does not
            # cover.
            #
            # Tested before the bare `origin:` for the same reason
            # `unorigin:` is: both contain it as a substring.
            if friendly:
                words.add(tag.split("kindorigin:", 1)[1])
        elif "origin:" in tag:
            words.add(tag.split("origin:", 1)[1])
    row = stat_block(world, eid)
    if row:
        import json

        words |= set(json.loads(row.get("keywords") or "[]"))
        for column in ("kind", "origin"):
            if row.get(column):
                words.add(row[column])
    elif world.get(eid, Build) is not None:
        # **Every player character is a natural humanoid**, and nothing on
        # any race's page says so -- which is exactly why nothing had it.
        # Camille's ruling, #542: the races that print a type sentence are
        # not the only ones with a type, they are the ones carrying an
        # *additional* one. The compendium omits the universal half because
        # it is the default, so there was never anything to parse and #537's
        # ETL half is withdrawn.
        #
        # Measured before: every character answered `[]` while every monster
        # answered three or four words, so `humanoid` -- the second
        # most-asked type word in the tree, 22 sites -- was False for the
        # whole party. A monster that raises slain humanoids raised nobody,
        # and a target line restricted to humanoids was offered against an
        # empty pool.
        #
        # **Keyed on `Build`, not on the absence of a stat block.** `Build`
        # is added in exactly one place, `chargen.spawn`, and
        # `actions.py:967` and `:1428` already use `world.get(actor, Build)
        # is not None` to mean "is a player character". Keying on the
        # missing stat block instead would also catch the audit dummy, whose
        # `types=` knob depends on having *no* words unless given some --
        # so rows gating on `humanoid` would start passing on the board and
        # the change would hide faults rather than find them.
        #
        # The 19 races whose page names a different origin lay it with
        # `c.set_origin(..., instead_of="natural")`, and the `unorigin:`
        # subtraction below takes `natural` off. An origin is exclusive; a
        # keyword like `undead` or `reptile` is additive and needs no
        # exception here.
        words |= {"natural", "humanoid"}
    # The type line parenthesises its subtypes -- "(undead)" -- and a power
    # asking whether something is undead should not have to know.
    return frozenset(
        word
        for word in (_type_word(w) for w in words)
        if word and word not in gone
    )


def works_doors(world: World, eid: int) -> bool:
    """Can this creature work a latch, a bar or a lock at all? #2309.

    Asked whether animals should open doors in a fight, Camille, 2026-12-28:

    > *"no, they shouldn't. If the doors have a break dc they can try that"*

    An animal is a `beast` that isn't a `magical beast`: the books' own word for one.
    Claude's reading: a mindless creature (Intelligence 1) can't either, and what the
    adventure says of a creature wins. Heroes always can.
    """
    moves = world.get(eid, Movement)
    if moves is not None and moves.opens_doors is not None:
        return moves.opens_doors
    if world.get(eid, Build) is not None:
        return True
    stats = world.get(eid, Stats)
    if stats is not None and stats.score(Ability.INT) <= 1:
        return False
    words = kinds_of(world, eid)
    return "beast" not in words or bool(words & {"magical", "humanoid"})


def telepathy_of(world: World, eid: int) -> int:
    """How far this creature's telepathy reaches, in squares. 0 for none.

    **A radius, not a sense.** Five rows print it and four use it only to
    measure creatures within it -- "mark each enemy within the range of
    your telepathy", "each ally within your telepathy range". None asks
    whether anything is perceived, so this is deliberately not a
    `Senses`/`has_sense` entry: three further rows mention telepathy as
    *communication* ("communication, not a fight") and want nothing from
    it.

    **Zero is the answer for every creature but two races**, and that has
    to make the readers no-ops rather than board-wide. A missing radius
    must not mark every enemy on the map, which is the direction a `None`
    meaning "unbounded" would fail in. #665.
    """
    from .components import Mods

    held = world.get(eid, Mods)
    if held is None or not held.items:
        return 0
    return max(0, held.total("telepathy", {}))


def sheltered_from(world: World, actor: int, target: int) -> bool:
    """Does this creature have cover or concealment against that one?

    `m3675a2`'s printed target line: "one creature in the burst the m3675
    has concealment or cover against". One reader rather than a `Target`
    field each, because **the two halves are not the same kind of
    question** -- concealment is a property of the creature alone and does
    not vary by who is looking, while cover is traced between two squares.
    So the disjunction cannot be `Target.any_of` over two fields: one of
    them would be constant across the pool, and a field that answers the
    same for every candidate is a Requirement wearing a target line's
    clothes.

    Asked **outward from the actor**, like every relational half of
    `dsl._stands_right`: `cover_between(world, target, actor)` is the cover
    the target faces when shooting back, which is the actor's cover from it.
    Getting that round the wrong way reads as "the target has cover", which
    is a different card. #656.
    """
    return (
        concealment_of(world, actor) is not Cover.NONE
        or cover_between(world, target, actor) is not Cover.NONE
    )


def acting_independently(world: World, eid: int) -> bool:
    """Is this companion acting on its own this round?

    **The state was on the board and a docstring said it was not.** Eight
    ranger feats print "while your beast companion acts independently" and
    all eight were marked for a mode that "does not exist" -- while
    `Companion.commanded` has recorded "the round its owner last spent an
    action on it" since summons were written, and `turns._uncommanded`
    already reads it to run a summon's Instinctive Effect. #661.

    False for anything that is not a companion: a creature taking its own
    turn is not acting independently of anybody.
    """
    from .components import Companion

    mine = world.get(eid, Companion)
    return mine is not None and mine.commanded != world.round


def surface(world: World, eid: int, *words: str) -> bool:
    """Is it standing on that sort of ground? `Cast.surface` says more.

    Any of its squares, not all of them: a Large creature half on stone is
    standing on stone. False where the board never said what its ground is.
    """
    from .grid import SURFACE_WORDS

    bad = sorted(set(words) - SURFACE_WORDS)
    if bad or not words:
        raise ValueError(
            f"surface({bad or 'no word'}) -- not in the surface vocabulary;"
            f" it holds {sorted(SURFACE_WORDS)}")
    grid = world.grid
    return any((grid.material.get(sq) or grid.ground) in words
               for sq in grid.squares_of(eid))


def is_gone(world: World, eid: int) -> bool:
    """Is this creature at or below the point where it dies? True from the blow itself,
    before it is told of. False for what has no hit points."""
    health = world.get(eid, Health)
    return health is not None and health.hp <= health.dying_at


def on_the_ground(world: World, eid: int) -> bool:
    """Is this creature in contact with the floor?

    What five rows' target lines ask: "targets enemies in the burst touching
    the ground", "affects only creatures in contact with the ground", and
    `m5741a5`'s negative, "a nonflying creature's space".

    **Two inputs, and neither alone is the printed test.** `falling.height`
    is the altitude and `falling.airborne` is how the creature is moving
    right now -- a *hovering* creature at height 0 is not touching the
    ground, and a *climbing* one is holding on to a wall, which is why
    `falling.AIRBORNE` counts climbing and says so.

    **Not the content `_airborne` in `level_05/skirmishers.py`**, which asks
    whether the creature *has* a fly speed. That is a different question and
    a deliberate one where it is used -- flight can be taken away, so having
    the mode is the whole of the question for a row about what a creature
    can do. It is the wrong half for a target line about where the creature
    is, and `m216a2` was using it for exactly that. #660.

    Lifted into `query` for the reason `kinds_of` was: while the test lives
    in a body, the only place to ask is the body, so the row is offered
    against creatures it then declines.
    """
    from .falling import airborne, height

    return height(world, eid) == 0 and not airborne(world, eid)


def living(world: World, eid: int) -> bool:
    """Is this a living creature? Ten rows print the word as a restriction.

    **"Living" is not a type word that anything writes down.** Every card
    meaning it is drawing the line against the undead, and every row in the
    tree spells it by hand as `not c.is_kind("undead")` -- so this is that
    read, named once, rather than a new word for anybody to lay.

    The clause it answers is a *target* restriction nine times out of ten --
    "one living creature", "a bloodied, living enemy", "living creatures in
    the burst" -- which is why it belongs here next to `kinds_of` and not on
    `Cast`: `dsl.candidates` has to ask it to narrow the pool, and a row that
    asks in its body has already been offered against creatures it will then
    decline.

    **The both-words case is the whole reason this needs a function.** Two
    races print "you are both living and undead", so they carry *both*
    words, and the plain reading -- undead means not living -- makes them
    neither. `racial._BOTH` records that and both rows dropped their living
    half for it. So `living` is spelled the other way round: the word wins
    where it is present, and its absence only matters when `undead` is
    there to argue with.

    **Constructs are the half a negative set cannot say**, and #411 wrote
    the exact test down before anything could implement it: *"not undead,
    and not construct unless it carries living"*. Twenty-five stat blocks
    carry **both** `living` and `construct` and the cards call them living,
    while a construct with neither word is not -- so `kinds_without={
    "undead"}` admits a non-living construct and `kinds_without={"undead",
    "construct"}` refuses the twenty-five. Seven rows have carried that
    exception as a marker. It is one `if` here, and it was never a field on
    `Target` nor anything `chargen` could store.

    So the word wins where present, and absence is only read against the
    two words that argue with it.

    Before #542 a player character carried no type words at all, so this
    would have answered True for the party by accident rather than on
    purpose -- which is a different thing and would have broken the moment
    anything undead joined it.
    """
    words = kinds_of(world, eid)
    if "living" in words:
        return True
    return "undead" not in words and "construct" not in words


def taking_ongoing(
    world: World, eid: int, types: frozenset[DamageType] = frozenset()
) -> bool:
    """Is this creature burning? Of any of `types`, or of any type at all.

    `Effect.ongoing` is an `(amount, dtype)` pair, so the question was already
    answerable and had no reader -- which meant a target line reading "one
    creature taking ongoing poison damage" had to be asked in the body, after
    the row had been offered against creatures it would decline.

    **The type is not optional for most of them.** Seven of the eight rows that
    wanted this name a damage type and one does not, so a bare "is it burning"
    would accept a creature alight from the wrong source in seven cases out of
    eight.
    """
    for eff in world.effects.of(eid):
        burn = getattr(eff, "ongoing", None)
        if not burn:
            continue
        amount, dtype = burn
        if amount and (not types or dtype in types):
            return True
    return False


def hand_for_a_grab(world: World, eid: int) -> bool:
    """"You must have at least one hand free to make a grab attempt." #1969.

    A sword and a shield leave none, nor does a two-handed weapon. A card may waive it:
    `grab_handless`. #1491.
    """
    mods = world.get(eid, Mods)
    if mods is not None and mods.items and mods.total("grab_handless", {}) > 0:
        return True
    gear = world.get(eid, Gear)
    return gear is None or gear.hands_free > 0


def is_trap(world: World, eid: int) -> bool:

    return world.get(eid, Trap) is not None


def is_conjuration(world: World, eid: int) -> bool:

    return world.get(eid, Conjuration) is not None


def can_act(world: World, eid: int, *, ignoring: Condition | None = None) -> bool:
    """Can this creature take an action at all.

    **An allowance beats `cannot_act`, and it has to be read here rather
    than where the menu is built.** `Powers.acts_despite` is the
    **allow**-list three cards print -- a minor action while surprised,
    and releasing a seed while swallowed -- and `actions.legal` returns a
    bare `end` before it offers anything, while `dsl.usable`, `_readying`
    and the companion offers each test this predicate on their own. So
    filtering a menu downstream changes nothing: measured at 391 options
    before the condition and `[('end', 'none')]` after, with the
    allowance set and read correctly.

    What the allowance does **not** do is hand the creature its turn.
    The restriction lives where `forbidden_actions` already does --
    `dsl.usable` refuses a row whose action type is not named, and
    `actions.legal` keeps only those costs -- so a surprised character
    with a minor allowance is offered its minor and nothing else. `#1473`.
    """
    # A trap and a conjuration have no hit points to be unconscious about.
    # Without this they failed `conscious` and could never make the attack
    # they exist to make.
    if is_trap(world, eid) or is_conjuration(world, eid):
        return True
    # "When it drops to 0 hit points, it charges": a card may look past that too.
    if ignoring is not Condition.UNCONSCIOUS and not conscious(world, eid):
        return False
    held = [c for c in active(world, eid) if c is not ignoring]
    if not any(rules(c).cannot_act for c in held):
        return True
    from .components import Powers

    known = world.get(eid, Powers)
    if known is None or not known.acts_despite:
        return False
    # **The allowance must be keyed to a condition that is actually
    # holding**, or it hands a turn back for the wrong reason. Found by
    # probing `#1676`: a creature **surprised** while carrying a
    # STUNNED-keyed allowance read as able to act here, and the caps in
    # `actions.legal` and `dsl.usable` then correctly declined to apply
    # (the key does not match) -- so it was offered the **whole** menu,
    # 432 options, where without any allowance it gets `end` alone.
    #
    # Three readers, one test, which is the same argument `action_barred`
    # itself was lifted out for. Empty `acts_despite_under` means any,
    # so every caller that predates `#1676` is unchanged.
    if not known.acts_despite_under:
        return True
    return bool(known.acts_despite_under
                & frozenset(c for c in held if rules(c).cannot_act))


def action_barred(world: World, eid: int) -> bool:
    """Is something imposing `cannot_act` on this creature right now?

    **The question `Powers.acts_despite` is only meaningful under.** That
    field is an allow-list -- *"a minor action while surprised"* -- and so
    it is a **cap**: `actions.legal` keeps only the costs it names and
    `dsl.usable` refuses a row whose action type is not among them. Both
    of those are correct **while the creature is blocked** and are a cage
    the rest of the time, because every content caller lays the allowance
    unconditionally and for the whole encounter:

    * one head item, on arming -- and its own note says gating it *"would
      mean re-arming the trait at the moment the condition landed, which
      nothing does"*;
    * two brute stat blocks, measured at six of seven rows refused,
      including both printed attacks, while `can_act` answered True.

    So the condition belongs here, once, rather than in each reader --
    and this is the same test `can_act` already makes inline two
    functions up, lifted so the three cannot come to disagree. `#1686`.

    `ignoring` is deliberately not a parameter: `can_act` takes it for one
    printed shape (a reaction whose trigger is being affected by the
    condition it shrugs off), and a cap waived for a condition that is
    still standing would hand the creature its whole turn.

    **An unconscious creature answers False here**, where `can_act`
    answers False for it on a different ground -- it checks `conscious`
    before it looks at any condition. So this does not cap a creature at
    0 hit points, and that is harmless rather than an oversight:
    `dsl.usable` refuses such a row with *"cannot act"* through its own
    `can_act` test, measured on a board with the allowance laid. Said
    here because the asymmetry is the first thing a reader comparing the
    two functions will notice.
    """
    return bool(barred_by(world, eid))


def barred_by(world: World, eid: int) -> frozenset[Condition]:
    """Which conditions are imposing `cannot_act` on this creature now.

    `action_barred` answers *whether* anything is; this answers *what*,
    which is what an allowance keyed on a condition has to compare
    against. *"While stunned or dominated, it can take free actions"*
    names two, and `Powers.acts_despite` carries only a cost -- so
    without this the allowance held for every other way a creature stops
    acting. `#1676`.

    A trap and a conjuration answer the empty set, matching
    `action_barred`: nothing bars them, so no allowance is keyed on
    anything.
    """
    if is_trap(world, eid) or is_conjuration(world, eid):
        return frozenset()
    return frozenset(c for c in active(world, eid) if rules(c).cannot_act)


def refusals(world: World) -> list[Callable[[Any], bool]]:
    """Every standing refusal of a free attack: `c.no_provoke`'s and `c.no_openings`'s."""
    return [e.refuses for e in world.effects.live.values()
            if e.refuses is not None and not e.suspended]


def can_answer(world: World, eid: int) -> bool:
    """Has this creature an opportunity action to take, whoever gives it the opening?"""
    if world.get(eid, Budget) is None:      # a conjured thing, which never strikes. #2711
        return False
    fight = world.encounter
    return can_react(world, eid) if fight is None else fight.can_spend(eid, ActionType.OPPORTUNITY)


def attack_rolls_twice(world: World, eid: int, ctx: dict[str, Any]) -> bool:
    """Does something standing let this attack be rolled twice, the better one kept? #2401.

    For a forecast. What rolls the second die in a fight is the row that said so.
    """
    from .components import Mods

    mods = world.get(eid, Mods)
    return mods is not None and mods.total("attack_rolls_twice", ctx) > 0


def free_swings(world: World, mover: int, foes: list[int], kind: str = "walk",
                mode: str = "walk", step: tuple | None = None,
                able: bool = False) -> list[int]:
    """Those of `foes` who may swing at `mover` as it walks out of their reach. #2366.

    **It doesn't say it leaves their reach**: that is the asker's to know. `movement.step`
    opens the same window, and the refusals asked here are the ones that cancel it. They
    are asked from where everybody stands now, before the first step. `step` is what the
    window holds of the space left and the one stepped to. #2390. `able` says that who has
    an opportunity action left was asked already.
    """
    from .events import OpportunityWindow

    if not able:
        foes = [f for f in foes if can_answer(world, f)]
    said = refusals(world) if foes else []
    if not said:
        return foes
    out = []
    for f in foes:
        window = OpportunityWindow(
            actor=f, provoker=mover, why="moved away", kind_=kind, mode=mode)
        if step is not None:
            window.step = step  # ty: ignore[missing-attribute]
        if not any(no(window) for no in said):
            out.append(f)
    return out


def can_react(world: World, eid: int, *, ignoring: Condition | None = None) -> bool:
    """Can this creature spend an immediate action?

    `ignoring` waives **one** condition, and exists for one printed shape:
    a row whose trigger is being affected by a condition, answering with
    an immediate interrupt that shrugs it off. `Effects.apply` installs
    the condition before announcing it -- deliberately, because announcing
    first let a listener end the effect while its modifiers were still
    unattached and leave them on the creature forever -- so by the time
    the row is offered, the creature already has the thing it exists to
    remove. Dazed and stunned both stop you reacting, which are exactly
    the two conditions such a line is printed for.

    One condition, not a general waiver: a creature stunned a round ago
    still cannot answer, and should not.

    **And a denial that is not a condition at all**, which is the second
    term below. `Rules.no_reactions` is reachable only through daze,
    domination and stun, and all three carry a great deal a card printing
    *"the target cannot take immediate actions"* does not say -- losing
    your action, granting combat advantage. `p13855`, `p5857` and `p12743`
    each recorded that in their own docstrings and `p13855` kept a marker
    for it, naming a **writer** rather than the flag: the flag existed, so
    naming it made `todo.py` report ARRIVED and go red.

    `Cast.no_immediate` is that writer and files an ordinary modifier, so
    the duration and the stacking come from `Effects` rather than from a
    new store. Read here because this is the one gate -- two callers, both
    in `turns.py` -- so the denial cannot be honoured in one place and
    missed in another. #1285.
    """
    from .components import Mods

    mods = world.get(eid, Mods)
    if mods is not None and mods.total("no_reactions", {}) > 0:
        return False
    return can_act(world, eid, ignoring=ignoring) and not any(
        rules(c).no_reactions for c in active(world, eid) if c is not ignoring
    )


def mimicking(world: World, eid: int, who: int) -> bool:
    """Is this creature wearing **that** creature's appearance?

    `in_form` beside this answers which *kind* of shape a creature is in --
    `humanoid`, `beast`, `hybrid` -- and would answer yes to any disguise at
    all. `f1555` needs the narrower question: *"if you use your change shape
    racial power to assume the appearance of your p3069 target, you gain
    combat advantage against that creature"*.

    **Strict where `in_form` is permissive**, and the asymmetry is the point.
    `in_form` answers True when nothing has been recorded, because a creature
    that has not changed shape is in whatever shape its stat block found it
    in and guessing would refuse half a shapechanger's card. There is no such
    default here: nobody wears a particular creature's face by accident, so an
    unrecorded answer is False and a row gated on this pays nothing until a
    form actually named somebody.

    Reads `Shapes.mimics`, which `Cast.form(mimics=)` maintains.
    """
    from .components import Shapes

    worn = world.get(eid, Shapes)
    return worn is not None and who in worn.mimics


def in_form(world: World, eid: int, *names: str) -> bool:
    """Is this creature in one of the named forms?

    "Requirement: it must be in beast or hybrid form" is 58 rows across the
    tree, and the words are the 4e categories -- `humanoid`, `beast`,
    `hybrid` -- rather than the species the card prints, because a species is
    a printed name and `races/` already holds refs for that reason.

    **Permissive when nothing has been recorded**, which is not a shortcut:
    the convention is `_in_shapes`' and its note states the reasoning -- a
    creature that has not changed shape is in whatever shape it was found in,
    the stat block does not say which, so no attack is ruled out. Guessing a
    starting form instead would silently refuse half of a shapechanger's
    card on the strength of something nobody printed.

    With no names it answers whether the creature is in *any* recorded form,
    which is the other side of the same question -- see `shifted`.
    """
    held = world.get(eid, Shapes)
    live = held.live if held is not None else set()
    if not live:
        return True
    wanted = {n.strip().lower() for n in names if n.strip()}
    return bool(live & wanted) if wanted else True


def in_the_shape_of(ref: str) -> Callable[[World, int], bool]:
    """A `requires=`: the creature stands in the shape that row gives. #2428.

    Not `in_form`, which allows everything to a creature that has taken no shape: this
    is for an attack a hero has only while the shape lasts.
    """
    return lambda world, eid: any(
        held.is_form and held.label == ref for held in world.effects.of(eid))


def shaped(world: World, eid: int) -> bool:
    """Has this creature taken a shape that is not its own?

    "A +1 bonus to all defences against creatures not in their natural form"
    asks this, and it is the complement of `in_form` rather than a call to it
    with no arguments: that one is permissive about an unrecorded shape
    because a Requirement should not refuse an attack, where this one has to
    answer *no* for a creature nobody has transformed.

    **Named `shaped` after `Condition.SHAPED`, which is the convention**, and
    renamed from `shifted` because that was a false friend of `c.shift` --
    they sat on consecutive lines of an alphabetical dump, so `if
    c.shifted():` after a `c.shift(2)` read as the obvious way to ask whether
    the step happened and was always False unless the creature was
    polymorphed. No row ever called it, which is the only reason the rename
    costs nothing. #595.
    """
    held = world.get(eid, Shapes)
    return bool(held is not None and held.live)


def takes_half(
    world: World,
    eid: int,
    dtypes: frozenset[DamageType] = frozenset(),
    ctx: dict[str, Any] | None = None,
) -> bool:
    """Insubstantial: everything that reaches this creature is halved.

    `dtypes` is the whole type of the blow being asked about, and the answer
    is False when the trait excepts any of them -- "takes half damage from
    any damage source, **except those that deal force damage**", which six
    stat blocks print and `Rules.insubstantial` is a bool and cannot say.

    **The exception is read off the creature**, from `Defences.half_except`,
    not off the effect that laid the trait. That would be wrong if a creature
    ever held two insubstantial traits with different exceptions, and no
    printed block does -- so the simplification costs nothing and keeps this
    a question the damage path can ask with what it already has in hand.

    Called with no `dtypes` it answers the old question, which is what every
    caller asking about the creature rather than a blow wants.

    **`ctx` is for a trait scoped to one attacker** -- `Defences.half_when`,
    #747. **Any** source applying is enough: `half_always` counts the
    ungated ones and each gate is asked about this blow. Reading an empty
    gate list as "unconditional" instead was the first draft's mistake and
    got the common case backwards -- a creature with a gated trait has a
    non-empty list, and an ungated trait laid beside it left no mark, so the
    gate silently suppressed it.

    **A caller with no blow in hand needs no special case.** The drivers
    suite and the policy readers ask `takes_half(world, eid)`, and handing
    the predicate `{}` makes a gate that reads `ctx["source"]` answer False
    -- the conservative answer to "is this creature hard to hurt" asked in
    the abstract, and the one that keeps a gated trait from reading as a
    blanket one.
    """
    if not any(rules(c).insubstantial for c in active(world, eid)):
        return False
    held = world.get(eid, Defences)
    if held is not None and (held.half_when or held.half_always):
        applies = held.half_always > 0 or any(
            gate(ctx or {}) for gate in list(held.half_when)
        )
        if not applies:
            return False
    if held is None or not held.half_except:
        return True
    # "Except those that deal force damage" excepts the *source*, not the
    # part: a blow that is half force and half cold is one damage source
    # dealing force damage, so none of it is halved.
    return not (set(dtypes) & held.half_except.keys())


def can_shift(world: World, eid: int) -> bool:
    """A shift is barred separately from a walk, and by different powers.

    **`rules_for` and not `rules`**, which is the difference between the
    book's table and this creature's. `f2604` prints *"you can shift while
    prone"* -- a waiver on one field of `Condition.PRONE` -- and
    `Conditions.waived` is where `c.waive` records it. Reading the global
    table made that record invisible here, so the waiver could be laid and
    the shift still refused: `movement.shift` goes through this, so the
    refusal was total and no body could work around it.
    """
    return can_move(world, eid) and not any(
        rules_for(world, eid, c).no_shift for c in active(world, eid))


def can_move(world: World, eid: int) -> bool:
    from .components import Movement

    move = world.get(eid, Movement)
    despite = move.despite if move is not None else None
    return can_act(world, eid, ignoring=despite) and not any(
        rules(c).cannot_move for c in active(world, eid) if c is not despite)


def may_attack(world: World, eid: int, target: int) -> bool:
    """Has nothing told this creature it cannot attack that one? `c.cannot_attack`. #2370."""
    return not any(e.bars is not None and not e.suspended and e.bars(target)
                   for e in world.effects.of(eid))


def can_charge(world: World, eid: int) -> bool:
    """"The target cannot charge." It may still walk, run and shift.

    **Narrower than `can_walk`, and `can_walk` is not a substitute.**
    `c.no_walk` bars the charge inside `movement.walk` -- `#301` widened
    that test when a charge began passing `kind="charge"` -- but
    `actions._charges` never consulted it, so a rooted creature is still
    *offered* charges it cannot make. Measured: under `no_walk` the menu
    kept four of them while the moves went 156 to 0. And `no_walk` roots
    the creature, which the cards printing only "cannot charge" do not
    say -- `p15984` slows its target, and a slowed creature walks. #1345.

    Held as a modifier for `can_walk`'s reason: nothing else about the
    creature changes. `actions._charges` is the one reader, so the menu
    stops offering the run-up and a policy cannot pick one either. #1345.
    """
    mods = world.get(eid, Mods)
    return not (mods is not None and mods.items and mods.total("no_charge", {}) > 0)


def can_walk(world: World, eid: int) -> bool:
    """"It cannot use move actions to walk or run", but it may still shift.

    The exact mirror of `c.cannot_shift`, and neither condition says it:
    `immobilized` bars the shift as well, which is a stronger card than the
    rows printing this one. Held as a modifier rather than a condition
    because nothing else about the creature changes -- it is not slowed, it
    grants nothing, it is simply not going anywhere on its feet.
    """
    if not can_move(world, eid):
        return False
    mods = world.get(eid, Mods)
    return not (mods is not None and mods.items and mods.total("no_walk", {}) > 0)


def can_run(world: World, eid: int) -> bool:
    """"It cannot run", with the walk left alone.

    The run-only mirror of `can_walk`, and the reason it is a separate
    reader rather than a flag inside that one: `c.no_walk` is documented
    as *"it cannot use move actions to walk **or** run"*, so the only
    prohibition this engine had took both. `m5452a2`'s whole card is a
    move action spelled out -- it walks its speed and cannot run -- so
    taking the walk away is not an option there. The walk **is** the row.

    Refuses whatever `can_walk` refuses, because a creature that cannot
    walk cannot run either; `no_run` is the extra bar on top. The same
    relationship `c.cannot_shift` has to `c.no_walk`, and this file's own
    note on that pair gives the reason it matters: *"a row printing only
    one half was being written as the stronger card or dropped"*, which is
    exactly what had happened. #670.
    """
    if not can_walk(world, eid):
        return False
    mods = world.get(eid, Mods)
    return not (mods is not None and mods.items and mods.total("no_run", {}) > 0)


# -- combat advantage -------------------------------------------------------


#: The attack shapes that are **not** a melee attack, named rather than
#: derived as "anything but melee". `#1201`.
#:
#: `Range.kind` takes seven values across the corpus -- `personal` 11,075,
#: `melee` 6,996, `ranged` 2,820, `close_burst` 1,788, `close_blast` 633,
#: `area_burst` 576, `wall` 9 -- and `personal` is the reason this is a
#: list. A personal-range row is usually a trait rather than an attack,
#: and a `not == "melee"` test would have called one a ranged attack and
#: taken combat advantage away from a swing that is melee in everything
#: but its header. Measured: replacing the negation with this list moves
#: **no** fixture and no sampled row, so nothing in the corpus relies on
#: either reading -- which is exactly when the narrower one is free.
_NOT_MELEE = frozenset({
    "ranged", "close_burst", "close_blast", "area_burst", "wall",
})


def grants_ca(world: World, eid: int, mode: str = "") -> bool:
    """True when the creature grants combat advantage to everyone.

    `mode` is the attack's `Range.kind` -- `"melee"`, `"ranged"`,
    `"close"`, `"area"` -- when the question is about a **swing**, and
    `""` when it is about a pair of creatures.

    **Why that distinction rather than a default.** `#1201`. Prone grants
    combat advantage to a *melee* attacker only, which is the one printed
    restriction in the family: `BLINDED`, `DAZED`, `DOMINATED`, `DYING`,
    `HELPLESS`, `RESTRAINED` and `STUNNED` print it unrestricted. So a
    condition carrying `melee_ca_only` is skipped when the mode is known
    and is not melee, and counted when the mode is unknown -- because the
    callers that pass nothing are asking *"does this creature grant combat
    advantage at all"*, which for a prone creature is yes.

    The one caller that decides a roll -- `resolve.attack` -- passes the
    mode, so the answer that reaches a die is the narrow one.
    """
    narrow = mode in _NOT_MELEE
    return any(
        rules.grants_ca and not (narrow and rules.melee_ca_only)
        for c in active(world, eid)
        if (rules := rules_for(world, eid, c))
    )


@cache
def conjurable_weapons(hands: str = "one-handed") -> tuple[tuple[str, ...], ...]:
    """The printed melee weapons a row may conjure, as `(ref, slug, damage,
    group, properties)`.

    Read out of `game.db`'s `weapon` table, which this module already
    reaches five times over for races and skills -- `db.py` sits below
    every component and that is what it is for. **Not `chargen.PRINTED`**,
    which holds the same table and lives where `engine/` may not reach:
    four function-local leaks are allowed and `engine/CLAUDE.md` says not
    to add a fifth.

    `p15895` is why this exists. Its card conjures *"a shadow-wrought
    weapon"* and prints no weapon type and no damage die -- only the
    enhancement bonus and the critical rider -- so the shape is the
    player's choice, exactly as `c.grant_armor` reads *"a type of armor
    with which you have proficiency"*. Offering the printed shapes
    invents nothing; naming a die would have.

    Cached, because the table does not change within a process and this is
    asked once per conjuring.
    """
    from combat_engine.db import game

    # **`grp` and `melee`, which are the column names.** The table calls
    # the weapon group `grp` -- `group` is reserved -- and says melee with
    # a flag rather than by a null range: `w3594` is melee **and** carries
    # a thrown range, so filtering on the range would have dropped it.
    try:
        rows = game().execute(
            "SELECT ref, slug, damage, grp, properties, proficiency "
            "FROM weapon WHERE hands = ? AND melee = 1 ORDER BY ref",
            (hands,),
        ).fetchall()
    except Exception:
        return ()
    return tuple(tuple("" if v is None else str(v) for v in row) for row in rows)


def threatened_by(world: World, eid: int) -> list[int]:
    """Every enemy whose reach covers this creature right now.

    The **public** reader for what `movement._threat` answers one pair at a
    time, and the set a printed *"provokes opportunity attacks"* needs:
    that phrase names nobody, so it means whoever threatens, and
    `c.provoke` can only open a window for an attacker a row names.

    **Adjacency is not a substitute**, which is why this walks the reach
    rather than the ring: `c.threatens(2)` exists and a reach-2 creature
    covering the square would be left out of an adjacency test. `p11790`'s
    note is where that was worked out.

    Sorted, because the windows open in this order and a fight that
    replays has to open them the same way twice.
    """
    from .movement import _threat

    return sorted(
        foe
        for foe in enemies(world, eid)
        if alive(world, foe) and can_act(world, foe)
        and world.grid.around(squares(world, foe), _threat(world, foe, eid))
        & squares(world, eid)
    )


def types_of(ev: Any, among: Collection[DamageType] | None = None) -> tuple[DamageType, ...]:
    """Every type the blow in this event was, or those of them a card lists. Untyped damage
    has none. "Resist 10 to the triggering damage type" is one resistance for each. #2388."""
    kinds = ev.types() if hasattr(ev, "types") else ()
    return tuple(k for k in kinds
                 if k is not DamageType.UNTYPED and (among is None or k in among))


def types_in(ctx: dict[str, Any]) -> tuple[DamageType | str, ...]:
    """Every damage type of the blow, or of the burn, a gate is being asked about.

    `ctx["dtype"]` is one of them: a blow of cold and radiant damage is radiant, and a gate
    reading the one key missed it whenever radiant was printed second. `ev.types()` is the
    same question of an event. #2388.
    """
    one = ctx.get("dtype")
    return tuple(ctx.get("dtypes") or (() if one is None else (one,)))


def ignores_difficult(
    world: World, eid: int, *, kind: str = "", when: str = "",
) -> bool:
    """Does this creature already cross rough ground for nothing?

    The **public reader** for what `Cast.ignores_difficult` writes, and the
    reason it exists is `p13701`: *"if you already ignore difficult terrain
    when shifting, you can shift 3 squares instead of 2"*. That has to be
    asked **before** the row grants the exemption itself, and the only
    readers were the setter and a private helper -- so asking after the
    fact would always answer yes, which is a worse answer than none.

    `kind` names a sort of going and defaults to "every sort", which is
    what a bare `c.ignores_difficult()` grants. `when` names a kind of
    move -- `"shift"`, `"charge"`, `"run"` -- and a creature exempt from
    **all** movement is exempt when it shifts too, which is why the
    unscoped set is consulted on both paths.
    """
    from .components import Movement

    moves = world.get(eid, Movement)
    if moves is None:
        return False
    word = kind.lower() or "*"
    blanket = moves.ignores
    if word in blanket or "*" in blanket:
        return True
    if not when:
        return False
    scoped = moves.ignores_when.get(when.lower()) or set()
    return word in scoped or "*" in scoped


def grants_ca_beside(world: World, eid: int) -> bool:
    """Does standing next to this conjuration make a creature grant combat
    advantage?

    `c.conjure(grants_ca=True)` lays the modifier read here, exactly as
    `c.can_flank` lays `can_flank` for the sibling clause one function
    below. One row prints it: a shadow servant beside which *"creatures
    other than you grant combat advantage"*.
    """
    mods = world.get(eid, Mods)
    return mods is not None and bool(mods.items) and mods.total("ca_ring") > 0


def _beside_a_granting_conjuration(world: World, target: int) -> bool:
    """Is that creature standing next to a conjuration whose ring it is not
    exempt from?

    **A geometric route rather than a held effect**, which is the whole
    reason the clause needed one. `c.grants_advantage` names the creature
    that grants at the moment the hold is laid, and this clause is about
    whoever happens to be standing there when the question is asked -- a
    creature that walks into the ring afterwards is not covered by a hold
    laid before it arrived. A ring *zone* would not do it either: the card
    gives the servant a move-action teleport, so the ring travels with it,
    and a zone would have to be re-laid on every hop.

    **"Creatures other than you"**: the conjurer is exempt, and it is free
    to ask -- `Conjuration.by` is already the conjurer's entity id, so no
    new field and no context key are needed to say it.

    Not `Effect.source`, which is what this reached for first and is a
    silent wrong answer here: `Conjuration.effect` is an effect **id**, an
    `int`, so `getattr(conj.effect, "source", None)` is always `None` and
    the exemption never fired. It takes a board where the conjurer is
    beside its own servant to see that, which is why it is written down.
    """

    for other, conj in world.each(Conjuration):
        if other == target or not grants_ca_beside(world, other):
            continue
        if conj.by == target:
            continue
        if adjacent(world, other, target):
            return True
    return False


def can_flank(world: World, eid: int) -> bool:
    """May this companion stand in the far square and count?

    No, by default, and `allies` leaves companions out for exactly that
    reason: a spirit standing in the right place is furniture. "Your
    familiar can flank with you or your allies" is the printed line that
    turns one on, and `c.can_flank` lays the modifier read here.
    """
    mods = world.get(eid, Mods)
    return mods is not None and bool(mods.items) and mods.total("can_flank") > 0


def flankers(world: World, eid: int) -> list[int]:
    """Who may hold the other side of a creature for `eid`.

    Its allies, plus any companion told it can flank, plus any **conjuration
    on its side** told the same. `allies` excludes both companions and
    conjurations on purpose -- "each ally adjacent to your spirit companion"
    must not mean the spirit, and "each ally within 5 squares" must not heal
    your illusory double -- so both exceptions are made here instead of
    widening that default.

    The conjuration half is `p13442`'s *"your allies can flank with the
    <conjuration>"*. It is a standing property of the thing conjured rather
    than a question asked at a call site, which is why `c.conjure(flanks=)`
    lays it and this reads it: `flanked_by` is reached from
    `has_combat_advantage` and from the menu, so a parameter there would
    have had to be threaded through every caller to be worth anything.
    """
    conjured = [
        o for o in _side_conjurations(world, eid) if can_flank(world, o)
    ]
    return [
        o
        for o in (*allies(world, eid, companions=True), *conjured)
        if (world.get(o, Companion) is None or can_flank(world, o))
        # **"Cannot flank with its allies", from the far side.** A creature
        # under that clause is no use holding the other half of a flank
        # either, so it drops out of everybody's list of partners -- not
        # only out of its own attacks. `c.cannot_flank` lays it. #1299.
        and not _barred_from_flanking(world, o)
    ]


def _side_conjurations(world: World, eid: int) -> list[int]:
    """Conjurations standing on this creature's side.

    `allies` subtracts them deliberately -- see its own note -- so this is
    the one place that adds them back, and only for flanking.

    Keyed on who conjured the thing rather than on a team, because that is
    what `Conjuration` carries and it is the same question: the conjurer is
    `eid` itself or one of its allies.
    """

    mine = {eid, *allies(world, eid, companions=True)}
    return [
        thing
        for thing in world.having(Conjuration)
        if (world.get(thing, Conjuration) or Conjuration(ref="", by=-1)).by
        in mine
    ]


def _flanks_anyhow(world: World, eid: int) -> int:
    """`c.flanks_from_anywhere`: 1 for itself, 2 for the allies beside the enemy as well."""
    mods = world.get(eid, Mods)
    return mods.total("flanks_from_anywhere", {}) if mods is not None and mods.items else 0


def _barred_from_flanking(world: World, eid: int) -> bool:
    """Is this creature under a printed "cannot flank" clause?

    Read with an empty context on purpose, and `c.cannot_flank` takes no
    `when=` to match: this is asked about one creature with no pair in
    hand, so a gate wanting `attacker` and `target` could never be
    satisfied here. See that verb. #1299.
    """
    mods = world.get(eid, Mods)
    # `bool(...)`, because `mods.items and ...` is the LIST when the list
    # is empty, so this returned `[]` rather than `False` for every
    # creature carrying no modifiers -- falsy, so no caller was ever
    # wrong, and the annotation said `bool`.
    if Condition.DOMINATED in active(world, eid):       # the third line of it. #2587
        return True
    return bool(mods is not None and mods.items
                and mods.total("cannot_flank", {}) > 0)


def _near(world: World, eid: int, space: frozenset[Square]) -> bool:
    """Is that creature next to this *space*, rather than to a creature?

    `adjacent` takes two entities and reads both their positions, which
    cannot answer "would it be adjacent to the square it is moving to".
    Same body, including the link read -- a link makes two squares adjacent
    for melee, and `flanked_by` is a melee question.
    """
    return _near_space(world, squares(world, eid), space)


def _near_space(
    world: World, mine: frozenset[Square], space: frozenset[Square]
) -> bool:
    """`_near`, asked of a square set rather than of a creature.

    Split out because a creature lent a square it is not standing in is
    next to things its body is not -- see `_flank_stand_ins`. Everything
    `_near` did is here; that function is now one line over it.
    """
    if world.grid.around(mine, 1) & space:
        return True
    return bool(
        world.grid.links and linked_spread(world.grid.links, mine, 1) & space
    )


def _flank_stand_ins(
    world: World, attacker: int, mine: frozenset[Square],
    space: frozenset[Square],
) -> frozenset[Square]:
    """Squares a reach weapon lets its wielder count as standing in.

    *"Choose an unoccupied square within reach of you and adjacent to the
    target; you are considered to occupy that square for the purpose of
    determining if you flank."* `c.flanks_from_reach` lays the flag and
    its number is how far the lent square may be from the body.

    **Read here rather than in the row, which is the whole point.** The
    row that prints this had the question answered its own way, through
    `c.gains_advantage`, and that route reaches `has_combat_advantage`
    only -- so the +2 arrived and *"an enemy you flank"* did not.
    `Target(flanked=True)` and the thirty-odd content rows that call
    `flanked_by` all come through here, so one read serves every one of
    them.

    **The printed gate is "a target that is not adjacent to you"** and it
    is enforced here, not left to the row. Without it the lent square is a
    second vantage for a creature that already has one: standing beside
    the target with an ally on a square that does not oppose you, the lent
    square could be made to oppose the ally, which is stronger than the
    card and would never show up as a failure.

    The square has to be empty and passable -- "unoccupied" is printed --
    and choosing one is read as *"is there one"*: it costs no action, no
    movement and no duration, so a player who has a qualifying square
    always takes it and the existential answer is what optimal play
    produces.
    """
    mods = world.get(attacker, Mods)
    if mods is None or not mods.items:
        return frozenset()
    gap = mods.total("flank_from_reach", {})
    if gap <= 0 or _near_space(world, mine, space):
        return frozenset()
    grid = world.grid
    return frozenset(
        stand
        for stand in grid.around(mine, gap) & grid.around(space, 1)
        if stand not in mine
        and grid.passable(stand)
        and grid.occupant(stand) is None
    )


def flanked_by(
    world: World, target: int, attacker: int, *, at: Square | None = None
) -> bool:
    """Is `target` flanked by `attacker` and one of its allies?

    Both flankers must be able to attack -- a stunned ally standing in the
    right square is furniture, and the printed rule says so.

    **`at` asks the question about a square the creature is not standing
    in yet**, which is what *"an enemy flanked by you **moves out of the
    flanked position**"* needs: the trigger fires on `MoveStart`, so the
    enemy is still in its old square and the only way to tell a move that
    breaks the flank from one that does not is to ask about the
    destination. `p14393`.

    It overrides the **target's** space and nothing else: the flankers are
    where they are, and a move by the flanked creature is the only thing
    the printed line is about. Both the adjacency test and `Grid.flanks`
    read the overridden space, which they must -- answering adjacency from
    the old square and the flank from the new one would be a third
    position nobody is in.

    **A square the attacker is lent rather than standing in** comes from
    `_flank_stand_ins`, which is the other half of the same idea and is
    read off the creature instead of passed in. `at=` could be a parameter
    because one caller asks about one move; the reach-weapon case is a
    standing fact about the wielder, and its readers -- `Target(flanked=
    True)`, `has_combat_advantage`, thirty-odd content rows -- do not know
    the feat exists and should not have to.

    Written here rather than in the row for the reason a hand-rolled read
    always wants: `world.grid.flanks(a, b, space)` over two nested square
    loops, plus `can_act` on both flankers and the `#1299` bar, is this
    function's whole body -- a copy in a content file is a second answer
    to one question, and `i2654x1` is already a second claimant on the
    event this serves.
    """
    if at is not None:
        # The target's own size, so a Large creature's destination is the
        # four squares it would occupy. `Position.size` rather than a
        # `size_of` helper, which `dsl` has and this module does not --
        # one reader, written where it is read.
        there = world.get(target, Position)
        space = footprint(at, there.size) if there is not None else frozenset()
    else:
        space = squares(world, target)
    if not can_act(world, attacker):
        return False
    # The near side of the same clause. `flankers` drops a barred ally out
    # of the partner list; this is the barred creature's own swing. #1299.
    if _barred_from_flanking(world, attacker):
        return False
    # A reach weapon's lent square, which the attacker counts as occupying
    # without standing in it -- so it widens the adjacency test below and
    # the pairs the flank loop walks, and nothing else. Empty for every
    # creature that has not been given one, which is all but one feat.
    mine = squares(world, attacker)
    mine |= _flank_stand_ins(world, attacker, mine, space)
    if not _near_space(world, mine, space):
        return False
    # **"You can flank from either square and can flank with yourself."**
    # `p13051` prints it, and it is the one case where the two flankers are
    # one creature -- so it is asked before the partner loop rather than
    # inside it, where `mate == attacker` would have to be special-cased
    # against every other reader of `flankers`.
    #
    # **Gated on a modifier and not on spanning**, which is the whole care
    # needed here: a Large creature covers four squares and does *not*
    # flank by itself. Only a row that prints the permission lays the flag.
    #
    # **A lent square is deliberately not one of the two**, which is why
    # this reads the body and `mine` above does not: a lent square plus a
    # real one would let a Medium creature flank itself, and the card that
    # prints self-flanking is about a creature standing in two squares at
    # once. Combining them is an interaction neither card prints.
    body = squares(world, attacker)
    if len(body) > 1:
        mods = world.get(attacker, Mods)
        if mods is not None and mods.items \
                and mods.total("flank_alone", {}) > 0:
            pair = sorted(body)
            for n, a in enumerate(pair):
                for b in pair[n + 1:]:
                    if world.grid.flanks(a, b, space):
                        return True
    mates = flankers(world, attacker)
    # "You and those allies are considered to be flanking": no line through it. #2744.
    own = _flanks_anyhow(world, attacker) > 0
    if any((own or _flanks_anyhow(world, e) > 1) and e != target and can_act(world, e)
           and _near(world, e, space) for e in mates):
        return True
    for mate in mates:
        # **`can_act` needs no exception for a conjuration**, and a plant
        # is what established that: a waiver was written here on the
        # reasoning that "a conjuration never acts, so the furniture rule
        # is asking the wrong question", and removing it changed nothing.
        # `can_act`'s own first line is *"a trap and a conjuration have no
        # hit points to be unconscious about"* -- it already answers True.
        # Dead code on a hot path, deleted rather than kept for comfort.
        if mate == target or not can_act(world, mate) or not _near(
            world, mate, space
        ):
            continue
        for a in mine:
            for b in squares(world, mate):
                if world.grid.flanks(a, b, space):
                    return True
    return False


def has_combat_advantage(
    world: World, attacker: int, target: int, power: str = "",
    hand: str = "", mode: str = "", weapon: str = "",
) -> bool:
    """Does `attacker` have combat advantage against `target`.

    **`world.weighing_advantage` is what makes a card that COPIES a grant askable**, and
    it was already here. `p16112` prints *"when one enemy in the aura
    grants combat advantage to you or an ally, that enemy grants it to you
    and each ally"*, and its marker's note said the question could not be
    asked without reading the answer: `c.grants_advantage(when=)` lays a
    `grants_ca_to` modifier and the gate would consult the same bucket.

    Measured, and the note's conclusion does not follow:

    * a member asking about its **own** grant never reaches the gate -- the
      relation branch answers True first;
    * a member asking about **another's** finds that other's real reason,
      because the pair being asked is different and not in flight;
    * and in the all-copy case, where no member has any other reason, the
      recursion bottoms out **False** rather than looping, because every
      pair it would need is already in flight.

    So there is no order-dependence to remove and no exclusion to add. I
    built a `without=<ref>` parameter for this, could not make a plant red
    it either as a relation filter or as a modifier filter, and took it out
    again: a parameter nothing consults is this component's commonest bug
    wearing a different hat. `drivers.copied_advantage` asserts the
    order-independence directly instead, by asking in both directions.
    """
    # Pairs whose combat advantage is being resolved right now.
    #
    # `has_combat_advantage` reads a `gains_ca_when` modifier, so a row printing
    # "gains combat advantage while an ally has it" asks this function again from
    # inside its own gate -- and two creatures each carrying that clause is a
    # cycle, not deep recursion. Reproduced with two copies of one level-10
    # creature and a single call: `RecursionError`.
    #
    # **False for a pair already in flight is the right answer, not merely the
    # safe one.** "An ally has combat advantage" means independently of me; a
    # cycle has no independent answer, so there is nothing truthful to return.
    #
    # Lived in `content/monsters/level_10/soldiers_sa.py` as a local
    # `_RESOLVING_CA` -- the right call for a content wave, but it guarded two
    # rows and the next row of the shape would crash again. #376.
    if (attacker, target) in world.weighing_advantage:
        return False
    world.weighing_advantage.add((attacker, target))
    try:
        return _has_combat_advantage(world, attacker, target, power, hand,
                                     mode, weapon)
    finally:
        world.weighing_advantage.discard((attacker, target))


def _has_combat_advantage(
    world: World, attacker: int, target: int, power: str = "",
    hand: str = "", mode: str = "", weapon: str = "",
) -> bool:
    # "You do not grant combat advantage to any of your enemies" suppresses
    # every route at once, so it is asked first -- unlike `unflankable`
    # below, which is one branch and lets a hidden or granting attacker
    # through. Four rows across runepriest, swordmage and battlemind print
    # the wider sentence, and each was left out because the +2 is computed
    # here from the board and no modifier could reach it.
    # The pair is handed to the gate. Both of these were read with an empty
    # context, so `c.no_advantage(when=...)` and `c.cannot_be_flanked(when=)`
    # would have been silently false -- and the printed lines are narrow:
    # "you do not grant combat advantage to *those* creatures", "unless both
    # of you are flanked". Without the names there is nothing to ask about.
    # **`power` is here because fifteen rows narrow by it** -- "with your cold
    # powers", "for close blast powers" -- and without it those gates could only
    # ever have been silently true. Empty for the callers that are asking about a
    # pair of creatures rather than about a swing, which is most of the sixty-odd
    # of them, and a gate wanting a keyword is then correctly False: nothing can
    # claim a power's narrowing when no power has been named.
    # **`hand` is here for the reason `power` above is**, and the comment
    # above is the precedent: *"without it those gates could only ever have
    # been silently true."* `p7399` grants combat advantage *"for the next
    # attack you make with an off-hand weapon"*, and the narrowing had
    # nowhere to be read -- `resolve.attack` has carried `hand` in the
    # **attack** context since `#1276`, and this is a different context
    # built three keys wide.
    #
    # Empty for the sixty-odd callers asking about a pair of creatures
    # rather than about a swing, and a gate wanting a hand is then
    # correctly False -- nothing can claim an off-hand narrowing when no
    # hand has been named. Same bargain `power` strikes. #1311.
    # **`weapon` is here for the reason `hand` above is, and the row that
    # wanted it had its clause silently dead.** `p11750` prints *"the
    # first target you attack with a weapon affected by this power"*, and
    # `_one_shot_advantage`'s gate reads `ctx.get("weapon")` -- laid on
    # `gains_ca_when`, which is read with **this** dict and not with the
    # attack context.
    #
    # Measured before the fix: the gate answers `True` when handed a
    # context carrying the named weapon, `False` when handed another
    # weapon, and `False` on `ca_ctx` as built -- so the grant never paid
    # on any swing. That row's own docstring argued the opposite (*"the
    # attack context carries `weapon` ... so the gate can compare"*) and
    # its marker was removed on that reading. The attack context does
    # carry it; this is a different context, which is exactly what
    # `#1245` is about.
    #
    # Empty for the sixty-odd callers asking about a pair of creatures
    # rather than a swing, and a gate wanting a weapon is then correctly
    # False. Same bargain `power` and `hand` strike.
    ca_ctx = {
        "attacker": attacker, "target": target, "power": power, "hand": hand,
        "weapon": weapon,
    }
    denied = world.get(target, Mods)
    if denied is not None and denied.items and denied.total("no_advantage", ca_ctx) > 0:
        return False
    # **And the same suppression from the attacker's side**, which none of
    # the routes below can say: every one of them asks about the *target*,
    # so "this creature grants combat advantage" is sayable and "this
    # creature may not benefit from one" was not. Three rows print the
    # blanket form -- "the target cannot gain combat advantage" -- and all
    # three had to fake it or drop it. `p5033` is the worked case: it laid a
    # -2 attack penalty gated on `ctx["advantage"]`, cancelling the bonus
    # arithmetically, and its own docstring named the hole that leaves -- a
    # row of the enemy's that *reads* advantage still saw it.
    #
    # Asked here, above every route, for the reason `no_advantage` is:
    # the sentence is unconditional. #1299.
    blocked = world.get(attacker, Mods)
    if blocked is not None and blocked.items \
            and blocked.total("no_ca_gained", ca_ctx) > 0:
        return False
    # **The mode, for the one condition that narrows by it.** `#1201`:
    # prone grants combat advantage to a melee attacker only. `mode` is
    # empty for the callers asking about a pair rather than a swing, and
    # `grants_ca` counts the grant in that case -- a prone creature does
    # grant combat advantage, just not to everybody.
    if grants_ca(world, target, mode):
        return True
    if world.relations.holds(Relation.GRANTS_CA_TO, target, attacker):
        return True
    # **The geometric route**, which none of the held forms above can say:
    # they each name the granting creature when the hold is laid, and this
    # one is about whoever is standing beside a conjuration right now.
    #
    # Asked without the gate context deliberately -- the only narrowing the
    # printed line carries is "creatures other than you", which is the
    # conjurer and is read off the conjuration itself.
    if _beside_a_granting_conjuration(world, target):
        return True
    # **A creature climbing grants combat advantage**, which is a printed
    # rule the engine did not have -- and two rows waited on it from
    # opposite sides, each having written down that it was missing:
    #
    # * `m6371a0` prints *"can climb at full speed and does not grant
    #   combat advantage while doing so"* -- a card that **waives** the
    #   rule, which is the strongest evidence the rule is the baseline. It
    #   was marked `out_of_combat=True` on the reasoning that "nothing
    #   grants combat advantage automatically for doing it -- there is no
    #   rule here to lift".
    # * `p16066` prints *"climbing or balancing doesn't cause you to grant
    #   combat advantage"* and carried a marker whose note said the same:
    #   "there is nothing here to waive".
    #
    # `Movement.using` is the state and `movement.step` sets it, so this
    # asks what the creature is doing rather than what it could do --
    # `c.moving_as`'s own distinction.
    #
    # **Balancing is not modelled at all**, so that half of `p16066`'s
    # clause is vacuous rather than dropped: nothing can put a creature in
    # a balancing state, so nothing can make one grant for it.
    if moving_as(world, target, "climb") and not (
        (steady := world.get(target, Mods)) is not None
        and bool(steady.items)
        and steady.total("climbs_steadily", ca_ctx) > 0
    ):
        return True
    # The gated form of the same sentence. `c.grants_advantage(when=)` cannot use the
    # relation above, because a relation carries no predicate and this function returns
    # as soon as it holds -- so the conditional version lays a modifier instead and is
    # read here, with the same `ca_ctx` the two suppressing keys already get.
    granting = world.get(target, Mods)
    if granting is not None and granting.items \
            and granting.total("grants_ca_to", ca_ctx) > 0:
        return True
    # **The same sentence from the attacker's side, which the three routes above
    # cannot say.** All of them live on the *target*, so "this creature grants
    # combat advantage" is sayable and "I gain combat advantage against anything
    # immobilized" is not -- there is no creature to lay it on, the set is
    # whatever happens to be immobilized at the moment of the swing. Fifteen rows
    # print the second shape and each was waiting on a verb; `c.gains_advantage`
    # lays this and it is read here with the same context.
    gaining = world.get(attacker, Mods)
    if gaining is not None and gaining.items \
            and gaining.total("gains_ca_when", ca_ctx) > 0:
        return True
    if unseen_by(world, target, attacker):
        return True
    # "Enemies cannot gain combat advantage by flanking it" is a printed
    # trait and there was no way to suppress this one branch -- the whole
    # question was answered from the board with nothing on the creature
    # able to speak to it.
    mods = world.get(target, Mods)
    if mods is not None and mods.items and mods.total("unflankable", ca_ctx) > 0:
        return False
    return flanked_by(world, target, attacker)


def hidden_from(world: World, eid: int) -> set[int]:
    """Who cannot see this creature."""
    return {
        w
        for w in world.relations.targets(Relation.HIDDEN_FROM, eid)
        if not sees_through(world, w, eid)
    }


def lift_limit(world: World, eid: int) -> int:
    """The most weight, in pounds, this creature can lift off the ground.

    PHB p223, *Carrying, Lifting, and Dragging*, verbatim:

    > *"Multiply your Strength score by 10. That's the weight, in pounds,
    > that you can carry around without penalty. This amount of weight is
    > considered a normal load. Double that number (Strength x 20). That's
    > the maximum weight you can lift off the ground."*

    So this is the **heavy** load and not the normal one, because *"you can
    lift"* is the printed phrase two rows use and the page attaches it to
    the doubled number. The normal load is `lift_limit // 2` and nothing
    asks for it yet.

    Off the **score**, not the modifier, which is the one thing to get
    wrong here: Strength 18 lifts 360 pounds and not 80.

    `drag_limit` below is the third number on the same page. #1307.
    """
    from .components import Stats
    from .types import Ability

    stats = world.get(eid, Stats)
    return 0 if stats is None else max(0, stats.score(Ability.STR) * 20)


def drag_limit(world: World, eid: int) -> int:
    """The most weight this creature can push or drag along the ground.

    *"Five times your normal load (Strength x 50) is the most weight you
    can push or drag along the ground."* Same page as `lift_limit`, and
    kept beside it so the two cannot drift: a row asking to shove a statue
    aside wants this one and a row asking to pick it up wants that one.

    No row in the tree reads this yet. It is here because the page gives
    the three numbers as one rule and splitting them across two changes is
    how one of them ends up derived from memory. #1307.
    """
    from .components import Stats
    from .types import Ability

    stats = world.get(eid, Stats)
    return 0 if stats is None else max(0, stats.score(Ability.STR) * 50)


def granted_actions(world: World, eid: int) -> dict[tuple[str, str], int]:
    """Things this creature may do for a different action than usual.

    Keyed `(what, cost)` -- `("shift", "minor")` -- with the value being how
    far, where that means anything. A stance reading "you can shift 2
    squares as a move action" changes the menu rather than doing anything,
    and `actions.legal` builds that menu from the rules alone: a shift was
    one square for a move action, full stop, so the whole family of rows
    granting a cheaper or longer one had nowhere to be written.
    """
    mods = world.get(eid, Mods)
    if mods is None or not mods.items:
        return {}
    out: dict[tuple[str, str], int] = {}
    for m in mods.items:
        what, sep, cost = m.what.partition(" as ")
        if not sep:
            continue
        n = mods.total(m.what, {})
        if n > 0:
            out[(what, cost)] = max(out.get((what, cost), 0), n)
    return out


def rideable_by(world: World, mount: int) -> frozenset[str]:
    """Which rider sizes this creature may carry **despite the size rule**.

    The printed rule is that a mount must be *larger than* its rider, and
    three rows relax it from two directions: a monster whose line is "a
    Medium creature can ride this" and a feat whose line is "if your
    companion is **your size or larger**". Both mounts involved are Medium,
    so a Medium rider is barred outright by the general rule -- which makes
    those lines real exceptions rather than restatements, and that was worth
    measuring before building two facilities for one rule. #749.

    Empty for almost every creature, which is what the ordinary rule means.
    """
    mods = world.get(mount, Mods)
    if mods is None or not mods.items:
        return frozenset()
    out = set()
    for m in mods.items:
        what, sep, size = m.what.partition("rideable:")
        if sep and not what and mods.total(m.what, {}) > 0:
            out.add(size)
    return frozenset(out)


def willing_mount(world: World, rider: int, mount: int) -> bool:
    """Would this creature let that one ride it? The second printed rule:
    *"Willing: The creature must be a willing mount."*

    Never an enemy. On the rider's side, and one of: its type line prints "mount", it was
    called up as one (an associate block's kind, which `Ident.role` holds),
    or a card says who may ride it. Being a big friend is not enough.

    A card that puts somebody on an enemy uses `c.ride` and never asks. #2391.
    """
    side = team(world, rider)
    if side is None:
        return False
    if team(world, mount) is not side:
        # A beast on nobody's side, once a card says who may ride it.
        return team(world, mount) is Team.NEUTRAL and bool(rideable_by(world, mount))
    ident = world.get(mount, Ident)
    return (
        "mount" in kinds_of(world, mount)
        or (ident is not None and ident.role == "mount")
        or bool(rideable_by(world, mount))
    )


def steed(world: World, rider: int) -> int | None:
    """The friendly mount this creature sits on, whose legs it goes by. #2598.

    Not an enemy it clings to: the card that put it there says how that moves.
    """
    side, mine = team(world, rider), squares(world, rider)
    return next((m for m in world.relations.sources(Relation.RIDDEN_BY, rider)
                 if team(world, m) in (side, Team.NEUTRAL) and alive(world, m)
                 and mine and mine <= squares(world, m)), None)


def legs(world: World, eid: int) -> int | None:
    """Whose movement it is when this creature walks, shifts, runs or charges: its own, or
    its mount's. None if it has none, as the mount takes turns of its own. #2598.

    *"On your turn, you and your mount combined can take a normal set of actions."* And
    of a monster's mount: *"let them take their full actions separately"*, the rider moving
    along with it.
    """
    beast = steed(world, eid)
    if beast is None:
        return eid
    enc = getattr(world, "encounter", None)
    return None if enc is not None and beast in enc.order else beast


def may_ride(world: World, rider: int, mount: int) -> bool:
    """Is this pairing a legal mount: willing, and by size or by exception?

    The one legality test, read from whichever side the card wrote its
    exception -- `rideable_by` is laid on the **mount** and a feat relaxing
    the rule for its own companion lays it there too, with `on=`. #749's
    comment is explicit that the two "gaps" are one rule relaxed from two
    directions, and this is where that unification lives.

    A creature cannot ride itself, and neither end may already be in a
    mounted pairing -- the printed rule is one rider and one mount.
    """
    from .components import Position
    from .types import Relation

    if rider == mount or not alive(world, mount) or not alive(world, rider):
        return False
    if world.relations.targets(Relation.RIDDEN_BY, mount):
        return False      # already carrying somebody
    if world.relations.sources(Relation.RIDDEN_BY, rider):
        return False      # already astride something
    if not willing_mount(world, rider, mount):
        return False
    here = world.get(rider, Position)
    there = world.get(mount, Position)
    if here is None or there is None:
        return False
    if there.size.order > here.size.order:
        return True
    return str(here.size) in rideable_by(world, mount)


def immune_to(
    world: World,
    eid: int,
    cond: Condition | Keyword,
    source: int | None = None,
    power: str = "",
) -> bool:
    """Can this condition not be laid on this creature at all?

    Distinct from curing one: "you cannot be marked or slowed until the end
    of your next turn" is a window in which the condition never arrives,
    and stripping it afterwards is a different sentence that leaves every
    rider hung on `ConditionApplied` already paid out.

    **A `Keyword` asks the other printed immunity** -- "Immune fear",
    "Immune charm", "Immune sleep" -- which is to a whole class of effect
    rather than to a condition. One function for both because the printed
    word is the same word and the modifier label already is: `Condition`
    and `Keyword` are both `StrEnum`, so `f"immune to {cond.value}"` needed
    no change at all, and a row laying either through `c.immune` is read
    here without knowing which kind it was.

    **The standing half came from a column that was being thrown away.**
    `monster.immune` holds these tokens and `loader._stat_block` filtered it
    to `DamageType` members, so **disease on 488 monsters, fear on 61, gaze
    on 36, sleep on 31 and charm on 27** were read out of `game.db` and
    dropped. `Defences.immune_keywords` keeps them now, which is why this
    reader answers True for a creature nobody cast anything on. Two feats
    (`f2107b`, `f3402`) were marked `dropped=` for want of it while the
    facts were already in the database. #560.

    Damage immunity is **not** asked here and deliberately so:
    `Defences.immune` is a set of `DamageType` read in
    `resolve.deal_damage`, which is a different question (how much of a blow
    lands) from this one (whether an effect may arrive at all). A
    `DamageType` reaching this function would answer off `immune_keywords`,
    where it is never stored, and correctly report False -- but the caller
    would be asking the wrong reader, so the loader excludes those tokens
    rather than letting both sets hold them.
    """
    shields = world.get(eid, Defences)
    if isinstance(cond, Keyword):
        if shields is not None and cond in shields.immune_keywords:
            return True
    # **The standing CONDITION immunity, which is the third vocabulary a
    # printed Immune line names.** *"Immune blinded, gaze"* holds one of
    # each: the keyword half was honoured above since `#560` and the
    # condition half had nowhere to be stored, so it was read out of the
    # database and dropped exactly as the keywords once were -- 33 stat
    # blocks print `blinded`, 10 `dazed`, and a handful each of `slowed`,
    # `restrained`, `immobilized`, `dominated` and `stunned`.
    #
    # Asked before the `Mods` walk below rather than after, because the
    # two are different sentences and only one of them is a window: this
    # is a standing property of the creature, where a `Mods` entry is
    # *"you cannot be slowed until the end of your next turn"*. Order
    # makes no difference to the answer and this way the cheap test is
    # first. #1685.
    elif shields is not None and cond in shields.immune_conditions:
        return True
    mods = world.get(eid, Mods)
    if mods is None or not mods.items:
        return False
    # **The context, which used to be `{}`.** `Mods.total` evaluates a modifier's
    # gate through `applies(ctx)`, so an empty dict let a gated immunity be written
    # and then asked a question it could not answer. Keys follow the convention in
    # `escape` and `skills`: the participants by name, plus what is being resisted.
    #
    # **`power` is the row doing the laying**, which the context carried the
    # creature instead of -- so "immune to slow and immobilize caused by cold
    # powers" could not be written while `c.immune(when=)` happily accepted it.
    # The ref rather than the keywords, the way `no_provoke` passes `ctx["why"]`:
    # a gate asks `Keyword.COLD in get(ctx["power"]).keywords` and the keyword
    # list stays where it lives. **A monster ability answers that too** -- a
    # stat block's ability is an ordinary declared row with its own keywords, so
    # "caused by a cold power" covers a monster's cold breath and a wizard's
    # spell alike, which is what the printed word means.
    #
    # Empty, not None, for a condition arriving from no row -- a failed save, a
    # trap, a zone's own clause -- matching how the damage context settled on
    # `source` plus `from_attack` rather than a nullable attacker (#302). A
    # keyword gate is then correctly False: nothing can claim a power's
    # narrowing when no power has been named.
    ctx = {"cond": cond.value, "target": eid, "source": source, "power": power}
    return mods.total(f"immune to {cond.value}", ctx) > 0


def immune_to_power(
    world: World, eid: int, power: str, *, caster: int | None = None
) -> Keyword | None:
    """A keyword of `power` this creature's printed immunity covers, or None.

    **The half `immune_to` above could not be asked.** That one answers about
    a `Condition` or about one named `Keyword`; the printed line is *"Immune
    poison"*, which is immunity to a whole class of **power**, and nothing
    was turning a row's ref into the keywords to test. So a creature immune
    to poison took every condition a poison power imposed:
    `Effects.apply`'s immunity filter is handed the conditions and never the
    row's keywords.

    Measured off `monster.immune`: **744 creatures** carry a token that is
    also a `Keyword` -- poison on 336, disease on 467, fear, charm, gaze,
    sleep and seven damage-typed words besides. `loader._stat_block` has
    kept them in `Defences.immune_keywords` since `#560`, and until now the
    only reader was a `Keyword` asked by name from four feats.

    **Returns the keyword rather than a bool**, so the caller can say which
    one refused the effect. A `Note` reading "immune to poison" is worth
    more than one reading "immune", and the four content gates that ask
    `immune_to(..., Keyword.FEAR)` show the keyword is what a reader wants.

    `dsl.keywords_of` rather than `Power.keywords`, for that function's own
    reason: 12 feats grant a row a keyword for one character, and a grant
    honoured at 21 of 22 readers is this component's commonest bug. The
    caster is who the grant would belong to.

    Damage immunity is **not** asked here, exactly as in `immune_to`:
    `Defences.immune` is a set of `DamageType` read in
    `resolve.deal_damage`, which answers how much of a blow lands rather
    than whether an effect may arrive.
    """
    if not power:
        return None
    shields = world.get(eid, Defences)
    if shields is None or not shields.immune_keywords:
        return None
    from .dsl import get, keywords_of

    declared = get(power)
    if declared is None:
        return None
    for word in sorted(keywords_of(world, caster, declared), key=str):
        if word in shields.immune_keywords:
            return word
    return None


#: Which knowledge skill identifies a creature, by the word its stat block
#: carries. PHB p182-188, one sentence per skill:
#:
#:     Arcana         elemental, fey or shadow origin, or a construct
#:     Dungeoneering  aberrant origin
#:     Nature         natural origin
#:     Religion       immortal origin, or the undead keyword
#:
#: Measured over `monster.origin`: natural 2109, fey 289, elemental 271,
#: aberrant 191, shadow 183, immortal 99 -- so the four sentences cover every
#: creature in the corpus with nothing left over, which is why this is a
#: mapping and not a mapping plus a guess.
#:
#: **Ordered, because two words can both apply.** An undead construct is not
#: in the corpus today, and if one arrives the printed sentences give no
#: tiebreak -- so the order is declared here rather than left to set
#: iteration, which would answer differently between runs.
KNOWLEDGE_SKILLS: tuple[tuple[str, str], ...] = (
    ("undead", "religion"),
    ("immortal", "religion"),
    ("aberrant", "dungeoneering"),
    ("construct", "arcana"),
    ("elemental", "arcana"),
    ("fey", "arcana"),
    ("shadow", "arcana"),
    ("natural", "nature"),
)

#: What a monster knowledge check has to beat, by what it asks. PHB p181:
#:
#:     Name, type, and keywords        15
#:     Powers                          20
#:     Resistances and vulnerabilities 25
#:     Paragon tier creature           +5
#:     Epic tier creature             +10
#:
#: **Not `dc.py`'s level bands**, which is the trap worth naming: that table
#: is the general skill-DC ladder and this is a separate printed table with
#: its own numbers. A card may still *refer* to the banded hard DC --
#: `p14137` does -- and that is the card comparing a result against a
#: different yardstick, not this check's own DC.
KNOWLEDGE_DC: dict[str, int] = {"name": 15, "powers": 20, "resistances": 25}


@cache
def _printed_kinds() -> dict[str, str]:
    """Every power's printed KIND, by ref, lowercased.

    *Attack*, *Utility*, *Theme*, *Racial*, *Feature* or *Pact* -- the word
    at the top of the card, which decides nothing mechanically and which two
    printed lines filter on.

    **The column was there and nothing read it.** `power.kind` holds the
    word for all 4,401 rows (Attack 2457, Utility 1389, Theme 322, Racial
    155, Feature 73, Pact 5); `loader.py` reads a *monster's* `kind` as its
    role, which is a different column of the same name, and `dsl.Power` has
    no field for this one. So a row filtering "an encounter **utility**
    power" had nothing to ask and handed back attack powers as readily.

    Read once and cached, because the question is about print and print does
    not change inside a process.
    """
    from combat_engine.db import game

    return {
        ref: (kind or "").strip().lower()
        for ref, kind in game().execute("SELECT ref, kind FROM power")
    }


def printed_kind(ref: str) -> str:
    """The word at the top of that card, lowercased, or "".

    A **header** fact rather than a board one, so it takes no world: two
    characters holding the same row hold the same card.

    Empty for a ref with no `power` row -- a feat, an item block, a monster
    ability -- which is the honest answer and not a fallback: those cards
    print no Attack/Utility line to read.
    """
    return _printed_kinds().get(ref, "")


def provoked_by_allies(world: World, watcher: int, mover: int) -> bool:
    """Does `watcher` take opportunity attacks against its own `mover` ally?

    *"Your allies provoke opportunity attacks from you"* -- `p16539`, a
    stance a bloodied creature assumes. The ordinary rule is that only an
    enemy's opening is yours to punish, and both provocation sites say so
    in one line: `movement.step` filters its already-side-agnostic
    `watchers` with `if other not in foes`, and `dsl._survive_provoking`
    -- the ranged-power provocation -- iterates `enemies(world, actor)`.

    Two conditions: the watcher holds the trait live, and `mover` really is
    its ally.

    The held effect is the authority on "live", not the dict key: an effect
    suspended by `durations.suspend` stays in place with its flag set, and
    a membership test alone would read a lifted trait as held.

    **A `watcher == mover` guard was written here and then deleted as dead
    code**, which a plant proved rather than suggested: removing it changed
    no assertion, because `query.allies` excludes the creature itself, so
    the ally test below already answers False for a creature asking about
    its own move. Two spellings of one rule is the drift this module keeps
    paying for.

    **And the ally test is a narrowing no plant can red on a two-side
    board**, which is worth saying rather than implying coverage. Forcing
    it to `True` leaves every assertion green, because neither caller can
    double-open: `movement.step` reads `if other not in foes and not
    provoked_by_allies(...)`, so the ordinary side test short-circuits ahead
    of this for an enemy, and `_survive_provoking` unions this into a `set`.
    It is kept because what it excludes is a mover on **neither** side,
    which those two structures do not cover and a printed "your allies" does
    not include.
    """
    holds = world.ally_provokers.get(watcher)
    if not holds:
        return False
    if not any(not eff.suspended and not eff.ended for eff in holds):
        return False
    return mover in allies(world, watcher)


def knowledge_skill(world: World, eid: int) -> str:
    """Which knowledge skill identifies that creature, or "".

    Off `kinds_of`, so a row that gave a creature an origin with
    `c.set_origin` is honoured and one that took it away is too -- the stat
    block is not asked directly for that reason.

    Empty for a creature no printed sentence covers, which is nothing in the
    corpus today and is an honest answer rather than a fallback: guessing a
    skill would make the check rollable against a creature the rules give no
    way to identify.
    """
    words = kinds_of(world, eid)
    for word, skill in KNOWLEDGE_SKILLS:
        if word in words:
            return skill
    return ""


def knowledge_dc(world: World, eid: int, learn: str = "name") -> int:
    """The printed DC to learn that much about that creature.

    The tier adjustment is the creature's own level, which is what *"paragon
    tier creature"* means -- not the asker's.
    """
    base = KNOWLEDGE_DC.get(learn, KNOWLEDGE_DC["name"])
    row = stat_block(world, eid)
    level = int((row or {}).get("level") or 0)
    if level >= 21:
        return base + 10
    if level >= 11:
        return base + 5
    return base


def holds_somebody(world: World, eid: int) -> bool:
    """Is this creature holding anyone in a grab? "Requirement: you must
    have a creature grabbed."

    **A `requires=` gate is called as `(world, actor)`**, before there is a
    `Cast` at all -- `dsl.can_branch` invokes it straight from `usable` -- so
    the three readers on `Cast` were all unreachable from a Requirement. The
    only `(world, eid)` form in the tree lived in
    `content/powers/fighter/holds.py`, which meant monster files imported from
    a fighter power file to ask this. #362.

    Two agents and I guessed three different wrong modules for it in one
    afternoon (`engine.query`, `components.Relation`, `engine.types`), which is
    the argument for it living in the module whose whole job is
    `(world, ...)` questions.
    """
    return bool(world.relations.targets(Relation.GRABBED_BY, eid))


def held_by(world: World, eid: int) -> list[int]:
    """Everyone holding this creature in a grab. `holds_somebody`'s mirror.

    `Cast.grabbed_by` delegates here so there is one implementation, and a
    `requires=` gate can ask the question without a `Cast`.
    """
    from .escape import holders

    return holders(world, eid)


def notices(world: World, watcher: int, zone: int) -> bool:
    """Has this creature noticed that zone? Resolved once, on the first ask.

    **Every zone in the game answers True in one comparison**, because
    `Zone.perception_dc` is 0 for all but one card. `p13611`:

      > *"Without a Perception check (DC 10 + your level + your Wisdom
      > modifier), your enemies notice neither the zone nor your use of
      > this power."*

    **The owner's own side always notices it.** The card divides the world
    into the ranger and "your enemies", and nothing about laying a snare
    hides it from the person who laid it -- which is also what keeps the
    page honest, since `api/wire.py` renders one view and that view is the
    party's.

    **Passive Perception, and the printed rule is why.** PHB p186: *"If
    you want to use the skill actively, you need to take a minor action or
    spend 1 minute listening or searching."* A creature that has spent
    neither is noticing passively, which is `skills.passive` -- 10 plus
    the modifier. An active look is `actions._spotting`'s minor and is a
    different door; this one costs nothing and is what "notices" means
    when nobody is looking.

    **Resolved on the FIRST ASK and recorded, which is the design question
    `#1382` parked.** The card prints a DC and no trigger, and there is no
    "a creature could now see this" event on the bus -- inventing one
    would be a rule the page does not print. The first ask is the first
    time the answer matters, so it cannot be missed and it cannot fire
    early. Recording it in `Zone.noticed` is what stops the same creature
    being asked twice and getting two answers.

    **A failure is recorded too -- by absence, and that is a real
    limitation rather than an oversight.** `noticed` holds only the
    creatures that passed, so a creature whose passive total loses is
    asked again on the next ask and loses again: `passive` is
    deterministic, so the answer is stable for as long as nothing modifies
    the creature's Perception. A bonus arriving mid-fight therefore lets
    it notice, which is the behaviour a reader would want and is not
    something the card speaks to either way.
    """
    from .skills import passive
    from .zones import Zone

    region = world.get(zone, Zone)
    if region is None or not region.perception_dc:
        return True
    if watcher == region.owner or watcher in allies(world, region.owner):
        return True
    if watcher in region.noticed:
        return True
    if passive(world, watcher, "perception") >= region.perception_dc:
        region.noticed.add(watcher)
        return True
    return False


def sees_invisible(world: World, eid: int) -> bool:
    """Does this creature see what is hidden from everybody else?

    A modifier rather than a condition, because it is granted for a
    duration by a power and nothing about the creature itself changes.
    """
    mods = world.get(eid, Mods)
    return mods is not None and bool(mods.items) and mods.total("see_invisible", {}) > 0


def sees_through(world: World, watcher: int, who: int) -> bool:
    """Can this watcher see that creature whatever it is hiding behind?

    `sees_invisible` is the unlimited answer and was the only one, so
    "truesight 5" and "that creature cannot become invisible to you" -- a
    radius and a named creature -- had nothing to be written as. Both are
    modifiers rather than conditions for the same reason `see_invisible` is.
    """
    if sees_invisible(world, watcher):
        return True
    mods = world.get(watcher, Mods)
    if mods is None or not mods.items:
        return False
    if mods.total(f"truesight:{who}", {}) > 0:
        return True
    # **One named creature, within a distance** -- the third shape, and the
    # one neither key above can say: `truesight` measures from the watcher
    # and ignores who, `truesight:<eid>` names a creature at any range.
    # `i3560x1` prints both halves at once.
    #
    # A separate key rather than a second meaning for the value stored
    # above, because twenty-odd callers pass `of=` with no radius and store
    # `max(1, radius)` of 1 -- reading that as a distance would have cut
    # every one of them to one square, silently, with each row still
    # firing.
    close = mods.total(f"truesight_within:{who}", {})
    if close > 0 and distance_between(world, watcher, who) <= close:
        return True
    reach = mods.total("truesight", {})
    if reach > 0 and distance_between(world, watcher, who) <= reach:
        return True
    # **A radius around somebody ELSE**, which neither key above can say:
    # `truesight` measures from the watcher and `truesight:<eid>` names
    # one creature. *"You can see any invisible creatures adjacent to
    # your spirit companion"* -- `i2923x1` -- measures from a third
    # creature, so the key carries the anchor and the reach is read per
    # anchor. `Cast.see_invisible(within=, of=)` is the writer.
    for mod in mods.items:
        key = getattr(mod, "what", "")
        if not key.startswith("truesight_near:"):
            continue
        anchor = key.split(":", 1)[1]
        if anchor == "spirit":
            anchors = [e for e in world.having(Companion)
                       if (pet := world.need(e, Companion)).owner == watcher
                       and pet.kind == "spirit"]
        elif anchor.isdigit():
            anchors = [int(anchor)]
        else:
            continue
        near = mods.total(key, {})
        if near > 0 and any(distance_between(world, a, who) <= near for a in anchors):
            return True
    return False


def sight_capped(world: World, watcher: int, who: int) -> bool:
    """Is that creature simply too far off for this watcher to see?

    "The target does not have line of sight to any creature more than 3
    squares away from it" is a cap on sight rather than the loss of it, so
    `Condition.BLINDED` says something else and nothing else came close.
    """
    mods = world.get(watcher, Mods)
    if mods is None or not mods.items:
        return False
    cap = mods.total("sight_range", {})
    return cap > 0 and distance_between(world, watcher, who) > cap


def blinded(world: World, eid: int) -> bool:
    """Can this creature see at all?

    **The reader `Rules.blind` never had.** `conditions.py` declares the flag and
    sets it for `Condition.BLINDED`, and nothing in the engine consulted it -- so
    a blinded creature granted combat advantage and took its -2, because those
    two have readers, and could still see perfectly well. Every sight question in
    the tree answered as though it were not blind.

    Read off the flag rather than testing `Condition.BLINDED` directly, so that a
    second condition meaning "cannot see" only has to say so in `RULES`. #406.
    """
    return any(rules(c).blind for c in active(world, eid))


#: "Enemies 5 or more squares away cannot see him." See `Cast.unseen_from`. #2737.
UNSEEN_FROM_AFAR = "unseen from afar"


def unseen_by(world: World, watcher: int, who: int) -> bool:
    """Is `who` invisible to `watcher`?

    The relation alone was the whole answer, so "you can see invisible
    creatures" -- printed by two classes and every darkvision-adjacent
    monster trait -- had nothing to switch off. Asked here rather than at
    each of the two places that read `HIDDEN_FROM`, so the sight and the
    combat advantage can never disagree.

    **Blindness is asked first and answers everything.** A creature that cannot
    see does not see anybody, hidden or not, and `sight_capped`'s docstring said
    as much while pointing elsewhere: "a cap on sight rather than the loss of it,
    so `Condition.BLINDED` says something else". That something else was nowhere
    until #406.
    """
    if blinded(world, watcher):
        return True
    if sight_capped(world, watcher, who):
        return True
    if revealed(world, who):
        return False
    hidden = world.relations.holds(Relation.HIDDEN_FROM, who, watcher)
    if not hidden and (veil := world.get(who, Mods)) is not None and veil.items:
        far = veil.total(UNSEEN_FROM_AFAR, {"attacker": watcher})
        hidden = far > 0 and distance_between(world, watcher, who) >= far
    return hidden and not sees_through(world, watcher, who)


def revealed(world: World, who: int) -> bool:
    """Has this creature been stripped of the benefit of invisibility? #774.

    **The target's side of the waiver, where `sees_through` is the
    watcher's.** Two monster rows print "the target cannot benefit from
    invisibility or concealment" -- the concealment half is `c.no_cover`,
    and the invisibility half had nowhere to be written, because the only
    waiver was on whoever was looking. A row printing the second cannot be
    written as the first: giving the caster see-invisible lets it see *every*
    hidden creature, which is a much bigger rule than the card.

    Held as a labelled effect rather than a `Mods` key, because `unseen_by`
    is asked with no attack context and `Mods.total` wants one -- the same
    reason `c.set_origin` and `c.deals` hold their words this way.
    """
    return any(" revealed" in eff.label for eff in world.effects.of(who))


#: What `c.conceal(area=True)` lays beside `"concealment"`: the concealment that counts
#: against an area attack too. #2321.
CONCEALED_FROM_AREA = "concealment:area"


def no_action_points(world: World, eid: int) -> bool:
    """Whether something stops it from gaining or using action points: `c.no_action_points`."""
    mods = world.get(eid, Mods)
    return mods is not None and mods.total("no_action_points") > 0


def concealment_of(
    world: World, target: int, ctx: dict[str, Any] | None = None, *,
    what: str = "concealment",
) -> Cover:
    """How hard this creature is to see, as an attack penalty.

    Cover is a fact about two positions and is traced. Concealment is a
    fact about the creature -- dim light, a blur, a cloak of shadow -- so
    it is a modifier it carries, and nothing read one until now. Seven
    classes print "you gain concealment" and every one of those rows was
    left out of the tree for want of this.

    `PARTIAL` is the ordinary case at -2; `SUPERIOR` is total concealment
    at -5, which is what `c.conceal(total=True)` sets.
    """
    mods = world.get(target, Mods)
    if mods is None or not mods.items:
        return Cover.NONE
    # The attack context, not `{}`. A gate reading a key the context does
    # not carry is silently false, so "partial concealment from creatures
    # more than 3 squares away" -- which is how several creatures print it
    # -- could not be written as concealment at all, and was hand-rolled as
    # a bare bonus to defences that wrongly stacked with cover.
    n = mods.total(what, ctx or {})
    if n >= int(Cover.SUPERIOR):
        return Cover.SUPERIOR
    return Cover.PARTIAL if n > 0 else Cover.NONE


def light_level(
    world: World, square: Square, dark_zones: list[Any] | None = None
) -> Light:
    """How well lit this square is.

    Two sources, worst wins: the terrain map (`Grid.light`) and any zone
    standing over the square that darkens it. A zone is checked because
    darkness is overwhelmingly *laid* rather than built into a board -- the
    rows asking for this are powers that put out the lights.

    Bright everywhere by default, so a board that never mentions light
    answers `BRIGHT` for every square and the attack path's light term is a
    no-op. 13 rows wait on this; it is the model the other seven light
    symbols are written against.

    **This does not read `Zone.obscured_for`**, and the asymmetry is
    deliberate. A directional obscurity is a fact about who is *looking*,
    and this function is handed a square and no looker -- so it answers the
    square's own grade, which is the conservative answer and the one the
    content readers want ("teleport me somewhere dim" is about the square,
    not about an onlooker). `light_concealment` has the attacker and asks
    `Zones.obscuring_for` for a scan already filtered to that looker.
    """
    worst = Light(world.grid.light.get(square, Light.BRIGHT))
    # `dark_zones` is the caller's own scan, passed in so a loop over the
    # target's squares does not re-walk every zone on the board for each one.
    if dark_zones is None:
        dark_zones = world.zones.dark()
    # **Sealed, for a darkness a card says cannot be illuminated.** Collected
    # in the same pass rather than a second walk, and only from a zone that
    # actually covers this square -- a sealed zone two squares away seals
    # nothing. #535.
    sealed = False
    for zone in dark_zones:
        if square in zone.squares:
            level = Light(zone.obscured)
            if _DARKER[level] > _DARKER[worst]:
                worst = level
            sealed = sealed or zone.no_light
    if worst is Light.BRIGHT:
        # **Still has to ask about a carried dimmer**, which is the one
        # thing that can make a bright square darker. The early return was
        # right while `c.light` was the only carried radius -- a light can
        # only brighten, so a square already bright had nothing to gain --
        # and `c.dim` is the opposite operation, so skipping the search left
        # every dimmer invisible on exactly the boards it is for. Caught by
        # `drivers.light_and_dim`'s first assertion. #687.
        return _dimmed(world, square)
    # **A sealed square stops here**, before the carrier walk, which is the
    # whole of what "cannot be illuminated" buys: the zone's own grade is the
    # answer and no radius overrides it. Asked after the bright-board early
    # return above, so a board nobody darkened pays nothing for this.
    #
    # A carried *dimmer* is not consulted either, and that is right rather
    # than an oversight: `worst` is already at least this zone's grade, and
    # the only thing a dimmer could do is darken it further -- which a
    # sealed darkness has no card asking for. If one ever does, this is the
    # line that has to learn about it. #535.
    if sealed:
        return worst
    if any(zone.lit and square in zone.squares for _zid, zone in world.zones.all()):
        return _dimmed(world, square)
    # **A carried light moves, so it cannot be written into the terrain.**
    # `c.light(n)` lays a radius on the creature and this is what reads it:
    # anything within that radius is bright however dark the square itself
    # is. Written as a search over carriers rather than a grid write because
    # the alternative is repainting the map on every step, which is the bug
    # `Zones.refresh` exists to avoid for the same reason.
    for eid, mods in world.each(Mods):
        if not mods.items:
            continue
        radius = mods.total("light_radius", {})
        if radius <= 0:
            continue
        for mine in squares(world, eid):
            if abs(mine[0] - square[0]) <= radius and abs(mine[1] - square[1]) <= radius:
                worst = Light.BRIGHT
                break
        else:
            continue
        break
    return _dimmed(world, square) if worst is Light.BRIGHT else worst


def _anyone_dimming(world: World) -> bool:
    """Is anybody on the board carrying a dimmer at all?

    The cheap half of the question `_dimmed` answers precisely, for
    `light_concealment`'s fast path. See the note there for why a dimmer
    cannot be skipped where a carried light can.
    """
    return any(
        m.what == "dim_radius"
        for _, mods in world.each(Mods)
        for m in mods.items
    )


def _dimmed(world: World, square: Square) -> Light:
    """`BRIGHT`, unless somebody standing near is carrying a dimmer.

    **Read after everything that brightens, and able to beat it.** Five rows
    shed *dim* light rather than bright, and one says outright what the
    order has to be: "this candle sheds dim light in a 2-square radius …
    **bright light within the candle's radius is reduced to dim light**". So
    a dimmer lowers bright to dim and never lightens a square that is
    already darker -- it is a reduction, not a level, which is why it cannot
    be `c.light` with a sign.

    `c.light` could not say this: it makes anything inside its radius bright
    "however dark the square itself is", the opposite operation, and the
    reason five rows sat `out_of_combat` on "light is not modelled" after
    the model landed (#686). #687.
    """
    for eid, mods in world.each(Mods):
        if not mods.items:
            continue
        shade = mods.total("dim_radius", {})
        if shade <= 0:
            continue
        for mine in squares(world, eid):
            if (abs(mine[0] - square[0]) <= shade
                    and abs(mine[1] - square[1]) <= shade):
                return Light.DIM
    return Light.BRIGHT


#: A sense with no printed range. The board is never more than a few dozen
#: squares across, so any number past it is "everywhere" -- and a sentinel is
#: better than `None` here because the value is summed through `Mods.total`
#: like every other modifier, and `None` would have to be special-cased at
#: every read.
UNLIMITED_SENSE = 100


#: The prefix a **suppressed** sense is keyed under -- `"no blindsight"`.
#:
#: A separate key rather than arithmetic on the sense's own, and `p16486`'s
#: note is the argument: the radius is summed through `Mods.total`, so
#: subtracting `UNLIMITED_SENSE` works until something grants the sense
#: twice and then the creature still has it. A suppressor cannot be
#: out-voted that way.
#:
#: Read by both `sees_in` and `has_sense`, which are the two questions
#: about a sense and have to agree -- that is the shape `#648` made a gate
#: out of.
NO_SENSE = "no "


def _suppressed(mods: Mods, sense: str) -> bool:
    """Has this sense been taken away, whatever its radius says?"""
    return mods.total(f"{NO_SENSE}{sense}", {}) > 0


#: The prefix a sense that cannot find **one named creature** is keyed under
#: -- `"undetected by darkvision"`, carried by the creature looked for.
#:
#: **Named `UNDETECTED_BY` and not `UNSEEN_BY`, which is a collision worth
#: avoiding rather than documenting.** `query.unseen_by` already exists one
#: screen up and asks a different question -- *is this creature invisible to
#: that watcher* -- so two meanings would have shared a word in one module.
#: `p16491`'s marker spelled it `c.unseen_by(sense=)`; the marker is retired
#: and the name was free to choose.
#:
#: **The mirror of `NO_SENSE` above and a different question.** That one is
#: on the *looker* and takes the sense away from it entirely; this is on the
#: *quarry* and leaves every other creature as visible as before.
#: `p16491` is the printed line -- *"creatures can't use darkvision,
#: blindsight, or tremorsense to detect you. You can be detected with other
#: senses as normal"* -- and a looker-side suppression would have blinded
#: the whole board in the dark rather than hiding one character.
#:
#: **Carried by the quarry rather than written onto every looker**, which
#: is the choice `Zone.obscured_for` records the argument for: a hold laid
#: on each enemy at cast time is wrong the moment one more walks in, and
#: this card lasts a round in a fight where they do.
#:
#: Read by `sees_in` when it is given `against=`, which `light_concealment`
#: passes because it is the one place that has both creatures.
UNDETECTED_BY = "unseen by "


def _undetected(world: World, quarry: int, sense: str) -> bool:
    """Does this creature refuse to be found by that sense?

    Asked of the quarry's own modifiers, so it costs nothing on the boards
    where nobody has laid one -- which is almost all of them.
    """
    mods = world.get(quarry, Mods)
    if mods is None or not mods.items:
        return False
    return mods.total(f"{UNDETECTED_BY}{sense}", {}) > 0


#: The order the levels compare in. `Light` is a `StrEnum`, so `<` on it is
#: alphabetical -- "bright" < "dark" < "dim" -- which is wrong twice over.
_DARKER = {Light.BRIGHT: 0, Light.DIM: 1, Light.DARK: 2}


def sees_in(
    world: World, eid: int, level: Light, distance: int = 0, *,
    against: int | None = None,
) -> bool:
    """Can this creature see normally at that light level?

    The senses are `Mods` keys rather than components, for the reason every
    other standing modifier is: they are granted for an encounter by a row
    and have to come off when it ends.

    * `darkvision` -- darkness is bright. Covers dim light too, which is why
      it is tested first: a creature that sees in the dark is not inconvenienced
      by shade.
    * `low_light` -- dim light is bright, darkness is not.
    * `blindsight` and `tremorsense` -- light is irrelevant entirely. They are
      separate keys because the printed ranges differ and a row may grant one
      without the other, and both answer True here.

    **`against` is who is being looked for**, and a sense that creature is
    `UNDETECTED_BY` does not answer. One card prints it -- *"creatures can't use
    darkvision, blindsight, or tremorsense to detect you"* -- and the
    narrowing is the whole of it: the same looker still sees everybody else
    in the dark, which a looker-side suppression could not say.

    Optional, so the two content callers and every other reader are
    unchanged. With no `against` the function answers exactly as before.
    """
    if level is Light.BRIGHT:
        return True
    mods = world.get(eid, Mods)
    if mods is None or not mods.items:
        return False

    def reaches(key: str) -> bool:
        """Does this sense answer, and does it reach that far?

        The printed range is the modifier's value and `0` means the sense is
        absent. `UNLIMITED_SENSE` is what the verbs store when the card
        prints no range, so the comparison needs no second branch.
        """
        if _suppressed(mods, key):
            return False
        # The quarry's refusal, which is a different creature's modifiers --
        # see `UNDETECTED_BY`. Asked after the looker's own suppression because
        # either one is enough to stop the sense answering.
        if against is not None and _undetected(world, against, key):
            return False
        radius = mods.total(key, {})
        return radius > 0 and radius >= distance

    if reaches("blindsight") or reaches("tremorsense") or reaches("darkvision"):
        return True
    return level is Light.DIM and reaches("low_light")


def has_sense(world: World, eid: int, sense: str) -> bool:
    """Does this creature have that named sense at all?

    `sees_in` answers the question the attack path asks -- *can you see at
    this level, this far* -- and three rows ask a different one: whether a
    creature **has** a sense, as a fact about it. "If the creature has
    darkvision, the penalty applies to all its attacks"; "creatures without
    darkvision are blinded while in the area"; "gains any blindsight or
    darkvision of an allied creature within 5 squares".

    So this is the per-key public reader `Mods` did not expose, and writing
    those three rows without it means guessing. One of them was written as a
    guess first and `audit` caught it firing 48 times and doing nothing.

    `sense` is the modifier key: `"darkvision"`, `"low_light"`,
    `"blindsight"`, `"tremorsense"`.
    """
    mods = world.get(eid, Mods)
    if mods is None or not mods.items or _suppressed(mods, sense):
        return False
    return mods.total(sense, {}) > 0


def sees_square(world: World, eid: int, to: Square) -> bool:
    """Can this creature see that square? *"You have to be able to see your
    destination"*, PHB 287, is what asks. #2625.

    Walls hide it, and a cloud between the two, and being blind, and a limit on how far
    one sees. Bodies don't. Nor does the dark: a card may send somebody into it.
    """
    eyes = sight_squares(world, eid)
    if to in eyes:
        return True
    if blinded(world, eid):
        return False
    from .grid import distance

    mods = world.get(eid, Mods)
    cap = mods.total("sight_range", {}) if mods is not None and mods.items else 0
    if cap > 0 and min(distance(eye, to) for eye in eyes) > cap:
        return False
    grid = world.grid
    fog = _fog(world, eid) - eyes - {to}
    if not (grid.blocking or grid.opaque or fog):
        return True
    return any(grid.unobstructed(eye, to, grid.blocking | fog, grid.opaque) for eye in eyes)


def light_concealment(
    world: World, attacker: int, target: int, *,
    target_at: Square | None = None,
) -> Cover:
    """The concealment the target gets from standing somewhere badly lit.

    **Kept apart from `concealment_of` on purpose.** That one answers "what
    is this creature carrying", is called from thirty-odd content rows with
    only a target, and 60 of those calls would have had to change to pass an
    attacker. Light is a fact about a square *and* about who is looking --
    darkness conceals from me and not from the creature with darkvision --
    so it cannot be a modifier the target carries.

    `resolve.attack_mods` takes the larger of this, cover and carried
    concealment, which is the printed rule that they do not add.
    """
    # **The bright-board fast path, and it is not an optimisation to taste.**
    # This runs on *every attack*, and the first version walked the zone list
    # once per square of the target before concluding that a board nobody has
    # darkened is bright. Measured: the wide audit went from ~43 minutes to a
    # projected ~73. So the cheapest question is asked first -- is there any
    # light on this board at all -- and on every board that never mentions
    # light the answer is no and nothing else is read.
    # **A carried dimmer is the third source and cannot be skipped**, which
    # is the asymmetry with `c.light`: a carried *light* only ever removes
    # concealment, so on a board the fast path calls bright there was none
    # to remove and skipping the carrier walk is free. A carried *dimmer*
    # creates concealment, so a board with nothing painted and no zone can
    # still conceal somebody. `drivers.light_and_dim` caught this with the
    # assertion that matters -- the level went dim and the attack penalty
    # stayed zero. #687.
    #
    # Scanned by key rather than through `Mods.total`: no gating, no
    # stacking arithmetic, just "does anybody carry one". That is a flat
    # pass over about ten creatures, where the thing this fast path exists
    # to avoid was walking the *zone list once per square of the target*.
    if (not world.grid.light and not world.zones.darkening
            and not _anyone_dimming(world)):
        return Cover.NONE
    # **Filtered by who is looking**, which is the one place that can be
    # done: this function has the attacker and `light_level` does not. Four
    # rows print an obscurity with a side, and a zone whose side excludes
    # this attacker is simply not in the scan -- so the whole chain below
    # reads as if it were not there, rather than every reader learning
    # about directions.
    dark_zones = world.zones.obscuring_for(attacker)

    # The distance matters: a sense with a printed range stops answering past
    # it, which is the whole of what the range is for.
    far = distance_between(world, attacker, target)
    # `against=target`, because this is the one place with both creatures --
    # the same reason the side-filtered zone scan above lives here.
    if sees_in(world, attacker, Light.DARK, far, against=target):
        return Cover.NONE
    # **`target_at` reads the same question about a square the target has
    # left**, the `cover_between(target_at=)` trick and for the same
    # reason: `obscurity_gained_in_move` compares two readings and a
    # second implementation would drift from this one. Everything above --
    # the fast path, the side-filtered zones, the sense range -- is shared.
    worst = Light.BRIGHT
    for square in ([target_at] if target_at is not None
                   else squares(world, target)):
        level = light_level(world, square, dark_zones)
        if _DARKER[level] > _DARKER[worst]:
            worst = level
    if sees_in(world, attacker, worst, far, against=target):
        return Cover.NONE
    if worst is Light.DARK:
        return Cover.SUPERIOR
    return Cover.PARTIAL if worst is Light.DIM else Cover.NONE


def cover_waived(
    world: World, attacker: int, target: int, ctx: dict[str, Any] | None = None
) -> int:
    """How much cover and concealment this pairing simply does not count.

    Two printed sentences meet here and they are aimed at opposite ends of
    the attack: "you ignore cover and concealment" sits on the attacker,
    "the target does not benefit from cover against you" sits on the
    target. `resolve.attack` took an `ignore_cover` argument and nothing
    else, so both could only be said for the length of one `c.strike`.

    The larger of the two answers, not their sum, because each is a
    statement about the same penalty. `Cover.PARTIAL` waives the ordinary
    -2 and leaves superior cover standing, which is what "partial cover or
    partial concealment" prints.

    **This is the waiver for cover specifically.** Four rows print sight
    that passes concealment and *not* cover -- "sees a wounded creature
    however well hidden" -- and `concealment_waived` is that one. Reading
    one number for both is what made those four unwritable: laying the
    broad waiver would let the creature shoot through a wall for free,
    which `m5426a0`'s note calls "a bigger rule than the card".
    """
    ctx = ctx or {}
    mine = world.get(attacker, Mods)
    theirs = world.get(target, Mods)
    return max(
        mine.total("ignore_cover", ctx) if mine is not None and mine.items else 0,
        theirs.total("no_cover", ctx) if theirs is not None and theirs.items else 0,
    )


def cover_capped(
    world: World, attacker: int, target: int, ctx: dict[str, Any] | None = None
) -> int:
    """The most this pairing can be penalised for cover or concealment.

    *"...and take only a -2 penalty to attack rolls against a target that
    has total concealment or superior cover"* -- `f2354`. A **cap**, and
    `cover_waived` above could not say it: that one is a threshold, so
    the only numbers available to it are "all of the penalty" and "none
    of it", and waiving the -5 outright would beat superior cover for
    free.

    **One card prints this and the stacking question is therefore
    unanswered.** `Mods.total` with a non-stacking `kind` hands back the
    **largest** single cap, which is the loosest -- and a reader might
    reasonably expect the tightest, since each is a limit. Neither is
    printed anywhere, so the code does the ordinary thing the modifier
    system already does and this paragraph says which rather than a
    docstring claiming a rule the body does not implement. The day a
    second card prints a cap, that is the question to settle.

    `0` is no cap, which is every creature nothing has given one, so
    `resolve` reads it and does nothing for all of them.
    """
    ctx = ctx or {}
    mine = world.get(attacker, Mods)
    if mine is None or not mine.items:
        return 0
    return max(0, mine.total("cover_cap", ctx))


def concealment_cap(
    world: World, attacker: int, target: int,
    ctx: dict[str, Any] | None = None,
) -> int | None:
    """The most concealment this attacker will grant that target, or None.

    `f3452` prints *"while you are blinded or in darkness, creatures
    within 2 squares of you have concealment rather than **total**
    concealment"* -- a **ceiling** on a number `resolve` has already
    worked out, and the existing reader cannot express it.

    `concealment_waived` is a **threshold**: `if from_concealment <=
    waived` it goes to zero. Waiving at the partial grade leaves total
    concealment untouched, and waiving at the total grade clears it
    altogether and makes the feat far stronger than print. Neither is
    "-5 becomes -2".

    So this is read **after** the waiver and applied with `min`, and it
    is `Mods.cap` rather than `Mods.total` because summing two ceilings
    or taking the larger would both loosen one. None means no card has
    laid a ceiling, which a caller must not confuse with a ceiling of
    0 -- that would waive the penalty altogether. #1528.

    Laid on the **attacker**, because the printed sentence is about what
    the holder sees.
    """

    mods = world.get(attacker, Mods)
    if mods is None:
        return None
    asked = dict(ctx or {})
    asked.setdefault("attacker", attacker)
    asked.setdefault("target", target)
    return mods.cap("concealment_cap", asked)


def concealment_waived(
    world: World, attacker: int, target: int, ctx: dict[str, Any] | None = None
) -> int:
    """How much **concealment** this pairing does not count. #771.

    Everything `cover_waived` answers, because "you ignore cover and
    concealment" covers this half too -- plus the narrower sentence that
    only exists here: `c.ignore_cover(concealment_only=True)`, which is
    four monster and feat rows whose sight passes a fog bank and stops at a
    wall.

    So the two readers are deliberately **nested, not parallel**: anything
    waiving cover waives concealment, and not the reverse. Written the
    other way round, a creature printed as seeing through concealment
    would have been handed cover too.
    """
    ctx = ctx or {}
    mine = world.get(attacker, Mods)
    narrow = (
        mine.total("ignore_concealment", ctx)
        if mine is not None and mine.items
        else 0
    )
    # **And the target-side half of that narrow sentence**, which was the
    # one empty cell of the four: `no_cover` is target-side and waives both,
    # `ignore_concealment` is concealment-only and attacker-side, and
    # "creatures do not benefit from concealment while within the zone" is
    # neither. Read here and **not** in `cover_waived`, which is what keeps
    # a zone of light from stripping cover as well. #1301.
    theirs = world.get(target, Mods)
    denied = (
        theirs.total("no_concealment", ctx)
        if theirs is not None and theirs.items
        else 0
    )
    return max(cover_waived(world, attacker, target, ctx), narrow, denied)


def kind_waived(
    world: World, asker: int, target: int, word: str, ref: str = ""
) -> bool:
    """Does `asker` get to treat `target` as `word` although it is not?

    *"When you use a divine power that normally targets undead, you can also
    target creatures of the elemental origin."* The restriction is checked
    against the **target's** type words; the permission to widen it belongs
    to the **attacker**. So this is the one reader where the waiver is laid
    on one creature and asked about another, and getting that round the
    wrong way makes the feat widen what can be aimed *at its owner*.

    Laid by `c.counts_as(word, kind=...)`, which carries an optional
    `keyword=` for the commonest form of the sentence -- "a *divine* power"
    -- read off the row now running rather than the waiver. `dsl.keywords_of`
    is used and not the header, so a power *granted* the keyword counts, which
    is the more faithful reading of "a divine power".

    **Only the body gate needs this, measured.** Two rows in the corpus
    restrict their printed *target line* to undead and both are monster
    abilities with no divine keyword, so no waiver can ever reach
    `dsl._stands_right`. Every divine row that restricts to undead does it
    in its body through `Cast.is_kind` -- twelve of them -- which is why this
    is read there and `dsl` is left alone. Widen the measurement before
    adding a second reader.
    """
    wanted = word.lower()
    carried: frozenset[str] | None = None

    for eff in world.effects.of(asker):
        tag = eff.label
        if "kindwaiver:" not in tag:
            continue
        spec = tag.split("kindwaiver:", 1)[1].split(" ", 1)[0]
        asked, _, rest = spec.partition(">")
        also, _, needs = rest.partition(":")
        if asked.lower() != wanted:
            continue
        if needs:
            if not ref:
                continue
            if carried is None:
                # **`dsl.keywords_of`, never `Power.keywords`.** Its own
                # docstring is the reason: 12 feats grant a row a keyword for
                # one character, which header data cannot say, and a grant
                # honoured at 21 of 22 readers is this component's commonest
                # bug. Resolved once per call rather than per waiver.
                from .dsl import get, keywords_of

                carried = frozenset(
                    str(getattr(k, "value", k)).lower()
                    for k in keywords_of(world, asker, get(ref))
                )
            if needs.lower() not in carried:
                continue
        if also.lower() in kinds_of(world, target):
            return True
    return False


#: The allies of whoever this creature grabs count it as an enemy for cover. #2737.
HELD_IS_COVER = "held is cover"


def cover_between(
    world: World, attacker: int, target: int, *, ranged: bool = False,
    ctx: dict | None = None, target_at: Square | None = None,
    centre: frozenset[Square] = frozenset(), melee: bool = False,
) -> Cover:
    """The worst cover the target has, measured from the attacker's best square.

    `centre` is where an area burst is centred: its cover counts from there, not from
    whoever threw it. #2314.

    Worked out at the moment of the attack by tracing corner to corner --
    `Grid.cover` does the drawing -- rather than stored anywhere, because
    cover is a fact about two positions and both of them move.

    **Terrain always blocks. Creatures block only a ranged attack, and only
    the target's own allies do.** Both halves of that were wrong: every
    creature on the board was counted, for every kind of attack, so a
    fighter in a melee got a cover penalty for the enemy standing beside its
    target, and the target's enemies were sheltering it from its friends.
    Somebody in your way is cover your side gave you.

    **`ctx` is the attack, and it reaches only the carried half.** The trace
    needs no context -- it is two positions -- but a *carried* `"cover"`
    modifier can be gated, and until this parameter existed the gate was
    handed `{}` and read false. `concealment_of` has taken the context from
    the start and sits one line below this call in `resolve.attack`, so the
    asymmetry was the bug rather than a design: `c.conceal(when=)` could say
    "concealment from creatures more than 3 squares away" and
    `c.cover(when=)` could not say "cover against ranged attacks". Four rows
    print the second. #644.

    Callers with no attack in hand pass nothing and get today's behaviour: a
    gated carried modifier reads false, so it is not counted. That
    under-offers rather than over-delivers, which is the right way round for
    `actions.py`'s hide check -- the alternative is sheltering a creature
    from a sword because a gate it could not evaluate defaulted open.
    """
    # **`target_at` asks the same question about a square the target is
    # not standing on any more**, which is what "did you *gain* cover"
    # needs: the comparison is two readings of this one function, so the
    # tracing, the blockers and the carried cover cannot drift between
    # them. `cover_gained_in_move` is the caller.
    theirs = [target_at] if target_at is not None else squares(world, target)
    mine = centre or squares(world, attacker)
    if not theirs or not mine:
        return Cover.NONE

    # A zone of darkness or fog. The flag was stored and nothing ever read
    # it, so such a zone blocked nothing -- the whole point of the zone.
    # Counted for every attack, not just ranged ones: it is terrain, not a
    # creature, and terrain has always blocked both.
    bodies: set[Square] = set(_blinding_squares(world, attacker, target))
    mods = world.get(target, Mods)
    if ranged and not (mods is not None and mods.total("no_cover_from_bodies", ctx or {})):
        side = team(world, target)
        bodies |= {
            sq
            for other in creatures(world)
            if other not in (attacker, target)
            and alive(world, other)
            and team(world, other) is side
            for sq in squares(world, other)
        }
        bodies |= {
            sq
            for by, held in world.relations.pairs(Relation.GRABBED_BY)
            if held not in (attacker, target)
            and (grip := world.get(by, Mods)) is not None
            and grip.total(HELD_IS_COVER, {}) > 0
            for sq in squares(world, held)
        }

    best = Cover.SUPERIOR
    for src in mine:
        for dst in theirs:
            best = min(best, world.grid.cover(src, dst, blockers=bodies, melee=melee))
    return max(best, _carried_cover(world, target, ctx))


def cover_gained_in_move(world: World, eid: int, against: int) -> bool:
    """Did this creature gain cover from `against` during its own turn?

    *"If you move into an obscured space or gain cover before making a
    ranged attack with this exploit"* -- `f1296` on `p971`, and the clause
    sat `dropped` with the note *"nobody has written it, which is a
    reader-shaped gap"*. Its recipe is followed exactly:

    * `since_turn_began` gives this creature's turn so far;
    * `Moved` carries **both ends** of each step, so `from_` on the first
      one is the square the turn's movement began in;
    * `cover_between` read twice -- from there and from here -- is the
      comparison.

    **A change, not a state, which is the whole point of the symbol.** The
    state reading is the wrong rule: a ranger standing permanently behind
    a pillar would collect this every turn without moving, which is
    strictly stronger than the card. So this is False for a creature that
    has not moved, however much cover it has.

    **Graded, not a flag.** `resolve.attack` takes
    `int(cover_between(...))` and subtracts it, so ordinary and superior
    are different numbers -- and "gained cover" means the number went
    **up**, which includes none-to-ordinary and ordinary-to-superior.

    **One function read twice, never two computations.** `cover_between`
    traces corner to corner, folds in creature blockers and takes
    `max(..., _carried_cover)`; reimplementing the "before" half here
    would be a second answer to drift from the first. `target_at` is the
    override that makes one function serve both.

    The honest limit: the blockers are read off the board as it is **now**,
    so a creature that also moved is counted where it currently stands.
    The alternative is replaying the whole board's movement, and the card
    is about the mover's own change of square.
    """
    began = _turn_began_at(world, eid)
    if began is None:
        return False
    now = cover_between(world, against, eid)
    was = cover_between(world, against, eid, target_at=began)
    return int(now) > int(was)


def _turn_began_at(world: World, eid: int) -> Square | None:
    """The square this creature's turn's movement started from.

    `None` when it has not moved, which is what makes both readers below
    answer False for a creature that is merely standing somewhere good --
    the printed clauses pay for a *change*.

    `Moved` carries both ends of each step, so the first one's `from_` is
    the answer and no separate record is needed.
    """
    from .events import Moved

    steps = [e for e in since_turn_began(world, eid)
             if isinstance(e, Moved) and e.actor == eid]
    return steps[0].from_ if steps else None


def obscurity_gained_in_move(world: World, eid: int, against: int) -> bool:
    """Did this creature move into a worse-lit square during its turn?

    *"If you move into an obscured space or gain cover"* -- `f1296` on
    `p971` prints both halves, and this is the first. A sibling of
    `cover_gained_in_move` on purpose rather than a widening of it: that
    one's name says cover, and one function answering two printed
    conditions is the overloading this tree keeps paying for.

    Graded through `light_concealment`, which turns a `Light` into the
    same `Cover` scale the attack path subtracts -- so dim-to-dark counts
    as well as bright-to-dim. `Light` is a `StrEnum` with no numeric
    order, so comparing the levels directly would have been comparing
    strings.

    `against` is read because light is a fact about the square **and**
    about who is looking: `light_concealment`'s own docstring makes that
    distinction against `concealment_of`, and a creature with darkvision
    is unobscured by darkness.
    """
    began = _turn_began_at(world, eid)
    if began is None:
        return False
    now = light_concealment(world, against, eid)
    was = light_concealment(world, against, eid, target_at=began)
    return int(now) > int(was)


def cover_granters(world: World, attacker: int, target: int) -> list[int]:
    """Which of `target`'s allies are the ones sheltering it from `attacker`.

    `cover_between` answers *how much* cover there is and never *who* is
    giving it, and one item prints the second question: "each enemy granting
    your target cover takes damage". So this asks it the only way it can be
    asked -- take each ally out of the blockers and see whether the cover
    falls. A body nobody is standing behind changes nothing and does not come
    back.

    **Asked per candidate, with that candidate as the only blocker** -- and
    the first version of this asked the opposite question and was wrong.

    It tested whether *removing* each ally reduced the cover, argued at
    length that this was "the printed reading", and was empty exactly when
    the right answer is largest: two allies each individually sufficient
    means removing either leaves the other blocking, so nobody's removal
    matters and nobody is charged. Measured, with the target plainly in
    cover both times:

        a and b stacked, one behind the other:  cover PARTIAL, granters []
        a and b side by side, off the line:     cover PARTIAL, granters []

    So `i778x1` paid out nothing whenever the cover had any redundancy,
    which is most of a real board. Its driver rule passed because the rule's
    own setup put exactly one blocker in the line -- the single arrangement
    where the two readings agree, and therefore no evidence for either.
    #651.

    **And this question already had an answer in the tree.** A content
    helper asked it the sole-blocker way with three callers -- a warlord
    style feat, a ranger one, and a thunder weapon -- before this function
    existed. Adding a fourth implementation rather than finding the first
    three is the fault; `Grid.cover` is the call all of them make, so now
    there is one reader and they cannot disagree.

    Whether a row charges **one** of them or **each** is the row's to
    decide, not this function's: one card prints "one enemy providing cover"
    and another prints "each enemy granting cover". The set comes back whole
    and the row indexes it or loops.

    Ranged only, because that is the only kind of attack a creature can be
    cover against: `cover_between`'s `bodies` set is empty for a melee swing,
    so this is empty too and the caller gets a `[]` rather than a wrong name.
    Terrain is never a granter -- it has no entity to charge -- and neither is
    a carried modifier, for the same reason. #644.
    """
    theirs = squares(world, target)
    mine = squares(world, attacker)
    if not theirs or not mine:
        return []

    side = team(world, target)
    allies_ = [
        other
        for other in creatures(world)
        if other not in (attacker, target)
        and alive(world, other)
        and team(world, other) is side
        and squares(world, other)
    ]
    if not allies_:
        return []

    def traced(body: set[Square]) -> Cover:
        best = Cover.SUPERIOR
        for src in mine:
            for dst in theirs:
                best = min(best, world.grid.cover(src, dst, blockers=body))
        return best

    # **Terrain has to be subtracted, and it was not.** `Grid.cover` unions
    # `self.blocking` into its obstacles on every call, so passing one
    # creature's body still counts every wall on the board -- which made a
    # single pillar between shooter and target turn **every** ally into a
    # granter. The pre-existing content helper this reader replaced had the
    # same flaw and three rows called it, so a feat punishing "the enemy
    # giving your target cover" charged a bystander whenever the cover was
    # really a wall.
    #
    # Found by the redundancy control added for #651, which is the second
    # thing that control caught and was not what it was written for.
    bare = traced(set())
    return [
        other
        for other in allies_
        if traced(set(squares(world, other))) > bare
    ]


def _carried_cover(world: World, target: int, ctx: dict | None = None) -> Cover:
    """Cover a creature carries rather than one it stands behind.

    Everything here traces two positions, so "you and your allies have cover
    while within the zone" had nowhere to go: the zone is not an obstacle
    between anybody, and `blocks_sight` is terrain that blinds both sides.
    Read into this answer rather than added as a third term in
    `resolve.attack`, so that it takes the larger with concealment the way
    traced cover does instead of stacking with it.
    """
    mods = world.get(target, Mods)
    if mods is None or not mods.items:
        return Cover.NONE
    n = mods.total("cover", ctx or {})
    if n >= int(Cover.SUPERIOR):
        return Cover.SUPERIOR
    return Cover.PARTIAL if n > 0 else Cover.NONE


def _blinding_squares(world: World, attacker: int, target: int) -> set[Square]:
    """Squares of sight-blocking zones, minus the ones either party stands in.

    A creature inside the fog is not sheltered from the rest of it, and the
    one standing in it cannot use it as cover against the world outside.
    """
    return _fog(world, attacker) - squares(world, attacker) - squares(world, target)


def _fog(world: World, attacker: int) -> set[Square]:
    """Every square this creature's sight stops at."""
    zones = getattr(world, "zones", None)
    out: set[Square] = set()
    if zones is None:
        return out
    for _eid, zone in zones.all():
        # **`exempt` is about the looker, not the target.** "Blocks line of
        # sight for every creature except this one" means the exempt
        # creature sees through its own cloud; it does not mean everybody
        # else can see *it*. So the attacker is the one asked, and a zone
        # exempting only the target still blinds the attacker. #Zone.exempt.
        if zone.blocks_sight and attacker not in zone.exempt and not (
                zone.seen_through and has_sense(world, attacker, zone.seen_through)):
            out |= set(zone.squares)
    return out


#: The AC and Reflex bonus each shield grants, by `Gear.shield` index, read
#: from the `armour` table on first ask. Not a literal `{1: 1, 2: 2}`: the
#: numbers are printed and this component does not derive a printed number,
#: which is the rule `etl/CLAUDE.md` states and `trap.perception_dc` is the
#: worked example of. That they happen to equal the index is a coincidence
#: worth not relying on.
_SHIELD_AC: dict[int, int] | None = None


def shield_bonus(world: World, eid: int) -> int:
    """What this creature's shield adds to AC and Reflex. 0 for none.

    Nine rows wanted this number and none could ask for it: a shield's
    contribution is folded into the AC the sheet was built with, and
    `Gear.shield` was a bare `bool` -- so "your shield bonus also applies
    to Fortitude", "raises the light shield's bonus by one" and "trade the
    shield's bonus to AC and Reflex for damage" had nothing to read. The
    kind was known on the class line all along and chargen flattened it on
    the way into `Gear`; see `Gear.shield`.

    `world` is taken and unused by design, so a caller does not have to
    know that: it keeps the signature the other `query` readers have and
    leaves room for a shield granted by something other than gear.
    """
    global _SHIELD_AC
    from .components import Gear

    gear = world.get(eid, Gear)
    held = int(getattr(gear, "shield", 0) or 0) if gear is not None else 0
    if held <= 0:
        return 0
    if _SHIELD_AC is None:
        from combat_engine.db import game

        rows = game().execute(
            "SELECT type, ac_bonus FROM armour WHERE type LIKE '%shield%'"
        ).fetchall()
        found: dict[int, int] = {}
        for row in rows:
            # `light shields` is index 1 and `heavy shields` index 2, which
            # is the order the class line records and `chargen` prints.
            where = 1 if str(row["type"]).startswith("light") else 2
            found.setdefault(where, int(row["ac_bonus"] or 0))
        _SHIELD_AC = found
    return _SHIELD_AC.get(held, 0)


def terrain(world: World, word: str) -> bool:
    """Does the board declare that word? The reading behind `c.terrain`.

    Here rather than only on `Cast` because a printed **Requirement** is a
    `requires=(world, eid)` gate and has no `Cast` to ask -- `p9342`'s
    *"you must be in an urban environment"* is the case. `Cast.terrain`
    delegates, so the vocabulary check and the light default cannot drift
    between the two readers.

    **An unknown word raises**, which is `Cast.terrain`'s own discipline
    and the reason it exists: `#539` found seven gates spelled for words no
    board could carry -- `water` beside `aquatic`, `icy` beside `ice` --
    and every one read exactly like a gate asking the right thing, because
    `World.terrain` was empty and all of them were False.

    **A board declaring no light level is in bright light**, which is
    Camille's ruling on `#539` and is answered here rather than written
    into `World.terrain`: stuffing `bright` into the set would make it
    non-empty on every board and anything iterating it would describe a
    light level nobody declared.

    Not used by `query.speed`'s aquatic test, deliberately -- that one is
    inline because it is the most-called read in the engine and must stay a
    single set membership test. One call site staying inline for a measured
    reason is not the drift this function prevents.
    """
    from .cast import _LIGHT_WORDS, TERRAIN_WORDS

    # **Folded before the check, not after, because `Cast.terrain` tests
    # `word.lower() not in TERRAIN_WORDS`.** Validating the word as given
    # would have made this reader raise on `"URBAN"` where the method
    # accepts it -- so the delegation below would have been nearly
    # behaviour-preserving, which is the kind of nearly that ships.
    asked = word.lower()
    if asked not in TERRAIN_WORDS:
        raise ValueError(
            f"{word!r} is not a terrain word. The printed vocabulary is"
            f" {sorted(TERRAIN_WORDS)}"
        )
    here = getattr(world, "terrain", frozenset())
    if asked == "bright" and not (set(here) & set(_LIGHT_WORDS)):
        return True
    return asked in here


def can_hear(world: World, listener: int, speaker: int) -> bool:
    """Can `listener` hear `speaker`? Three cards print it that way.

    *"One ally who can hear you"* is the printed phrase, and it is a
    question about the **listener** -- which is why the arguments are in
    that order and why the row supplies the range from its own target line
    rather than this guessing one.

    **Composed from what exists rather than a new sense model.** There is
    no `Senses` component; what there is:

    * `Condition.DEAFENED`, which until now **nothing in the engine read**.
      Its `Rules` entry is entirely default, so the condition was inert --
      laid by seven content rows and consulted by none of them. This is its
      first reader, which is the point: a condition nobody asks about is
      `engine/CLAUDE.md`'s "silently false" shape waiting to happen.
    * `query.sealed`, asked of **both** parties, because being sealed inside
      something is out of reach in both directions -- a speaker nobody can
      hear and a listener who can hear nobody are the same answer.

    **Deliberately not a line-of-effect test.** Sound goes round corners,
    and `line_of_effect` is about what a power can reach; using it here
    would make a shout through a doorway fail. Cover and concealment are
    likewise about seeing, not hearing.

    **One row already hand-rolls this** -- `powers/warlord/level_3.py` does
    `not c.is_(Condition.DEAFENED, on=a)` for the same printed phrase -- and
    three more carry a marker for it. A read written out by hand in one file
    and marked as missing in three is the shape where the *reader* is the
    gap, not the rows.
    """
    if is_(world, listener, Condition.DEAFENED):
        return False
    # **And whether the speaker can speak, which this never asked.** Every
    # clause above is about the listener or about being shut in; a creature
    # struck silent was still heard by everybody, so *"cannot speak
    # intelligibly or deliver any effect that relies on speech"* named a
    # clause with no mechanism. `c.cannot_speak` lays the modifier.
    #
    # Read here rather than as a second condition for the reason this
    # docstring already gives about `Condition.DEAFENED`: a state nobody
    # consults is inert, and hearing already has exactly one reader.
    # **A zone that silences, asked of BOTH parties.** `i3470p1` prints
    # *"no sound can be made in the zone, and no noise from outside the
    # zone can be heard in it or through it"* -- so a speaker inside one
    # is unheard and a listener inside one hears nothing from outside.
    # Both fall out of one membership test, which is the arrangement
    # `sealed` already has here and for the stated reason: a speaker
    # nobody can hear and a listener who can hear nobody are the same
    # answer.
    #
    # **"Or through it" IS written now, and the argument against it was
    # wrong in one step.** This comment used to read: *"that is a design
    # decision rather than an omission: this function is deliberately not
    # a line-of-effect test -- sound goes round corners -- so a line
    # crossing the zone has nothing to be tested against without
    # contradicting it."*
    #
    # The step that does not follow is the last one. "Sound goes round
    # corners" is a claim about **walls**, which is why `line_of_effect`
    # is not consulted here and why a shout through a doorway must not
    # fail. It says nothing about a region whose printed text is *"no
    # noise from outside the zone can be heard in it or through it"* --
    # that card states a sound blocker outright, and the root rule is
    # that a printed row wins over a general model. The zone is an
    # **exception** to the default, not a contradiction of it.
    #
    # And the implementation keeps both true at once, which is what
    # settles it. `Grid.unobstructed` is permissive -- any clear
    # corner-to-corner line is enough -- so the zone silences only when
    # it lies between the two on **every** path. Sound still goes round
    # the zone exactly as it goes round a corner; what it cannot do is
    # pass through. Walls are never in the obstacle set here.
    #
    # Skipped when neither creature is in a zone at all, which is every
    # board that never makes one. #1460.
    for _eid, zone in world.zones.all():
        if not zone.silences:
            continue
        # **Squares, not `Zones.occupants`.** That index is refreshed
        # after the entry events fire, so a reader asked mid-emit sees
        # the membership as it was -- `refresh` assigns `inside[eid]`
        # once the loop is done. Hearing is asked from anywhere, so the
        # live geometry is the only safe source.
        where = zone.squares
        if squares(world, listener) & where or squares(world, speaker) & where:
            return False
        # *"or through it"*. Asked of every square-pair because a Large
        # creature occupies several and a single pair would answer for
        # one corner of it: sound gets through if **any** pair has a line
        # the zone misses, which is the same permissiveness
        # `unobstructed` applies within a pair.
        if not any(
            world.grid.unobstructed(here, there, where)
            for here in squares(world, listener)
            for there in squares(world, speaker)
        ):
            return False
    mine = world.get(speaker, Mods)
    if mine is not None and mine.items and mine.total("cannot_speak") > 0:
        return False
    return not sealed(world, listener, speaker) and not sealed(world, speaker, listener)


def sealed(world: World, eid: int, other: int | None = None) -> bool:
    """Is this creature inside something, out of reach in both directions?

    A property of the creature rather than of its square: the square it
    stepped into is solid and already stops everybody else's line. `c.merge`
    sets it, and `c.shut_in`, which can leave a line to one `other`.
    """
    mods = world.get(eid, Mods)
    return mods is not None and bool(mods.items) and mods.total("sealed", {"other": other}) > 0


def cut_off(world: World, a: int, b: int) -> bool:
    """Has `a` no line to `b`, wherever they stand? One of them is sealed in, or `a` has
    shut itself up and can still be reached. #2388."""
    if sealed(world, a, b) or sealed(world, b, a):
        return True
    mods = world.get(a, Mods)
    return mods is not None and bool(mods.items) and mods.total("shut_up", {"other": b}) > 0


def line_of_effect(world: World, a: int, b: int) -> bool:
    if cut_off(world, a, b):
        return False
    return any(
        world.grid.line_of_effect(src, dst)
        for src in squares(world, a)
        for dst in squares(world, b)
    )


def line_of_sight(world: World, watcher: int, who: int) -> bool:
    """`line_of_effect` traced from wherever the watcher is **looking** from.

    The same geometry and one different origin: `sight_squares` for the
    watcher, its own `squares` for the thing looked at. With nothing lent
    the two readers answer the same set, so this is `line_of_effect`
    exactly -- which is the property that lets `c.can_see` come through here
    without re-judging a single existing row.

    **Asymmetric on purpose.** A lent eye is the watcher's, so only the
    watcher's end moves; a creature does not become visible from a square
    somebody else borrowed.

    `sealed` is still asked of both, unchanged from `line_of_effect`. The
    card lends a line of sight and says nothing about being shut inside
    something, so this stays where it was rather than guessing: see
    `root CLAUDE.md` on never deriving what the page does not print. #1283.
    """
    if cut_off(world, watcher, who):
        return False
    return any(
        world.grid.line_of_effect(src, dst)
        for src in sight_squares(world, watcher)
        for dst in squares(world, who)
    )


def lingers(world: World, ref: str, *, by: int | None = None) -> bool:
    """Is anything this power laid still in play?

    The question a card asks as **"recharges when no creature is affected by
    this power"** -- and the reason `Power.recharge_while` exists rather than
    a `Trigger`. There is no moment to watch: the last effect goes away when
    its owner saves, or dies, or it expires, or it is suspended, or the
    creature holding it drops. Subscribing to all five and re-asking is both
    the hard way and the fragile way, because missing one route leaves the
    power gone for the rest of the fight and says nothing.

    Matched on the effect's `label`, which is how an effect is tied back to
    the row that laid it -- `Effect.source` is the *entity* that cast it, not
    the card. Every verb these rows use already labels with the ref and has
    done since before this was written: `c.condition` passes `self.ref`,
    `c.dominate` passes `f"{self.ref} dominate"`, `c.form` passes
    `label or self.ref`. So this reads a convention rather than needing one
    imposed.

    A zone counts, which is what "when all of this power's <zones> have
    ended" needs: a zone's effect is owned by the zone entity, so nothing the
    caster owns mentions it -- the same blind spot `Effects.sustaining`
    records -- but the label still names the row.

    **`by=` narrows to one creature's own handiwork, and matters whenever two
    of a kind are on the board.** Two of these monsters appear as a pair in
    their own stat block, so without it either one's hold keeps both their
    powers spent.
    """
    return any(
        (eff.label == ref or eff.label.startswith(f"{ref} "))
        and (by is None or eff.source == by)
        for eff in world.effects.live.values()
    )

def granted_amount(
    world: World,
    eid: int,
    ref: str,
    default: int,
    ctx: dict[str, Any] | None = None,
) -> int:
    """How big a number a named mechanic hands out, for this creature.

    **`Cast.amount_for`'s body, moved down here so it has one reader.**
    `resolve._mark_penalty` needs the same question and has no `Cast` -- it
    holds a `world` and the creatures -- and the obvious shape was to repeat
    the four lines there. That is a second reader of one store, which drifts:
    `Weapon.hands` answered differently by provenance for exactly that reason
    (#562), and a whole session went into reconciling it. `query.py` is below
    both and already has 325 importers.

    **The largest wins**, where `dice_for` takes the first that matches. Two
    rows raising one grant are not additive and the better applies -- and
    taking the first would make the answer depend on the order the effects
    were laid, which is not a rule anybody printed.

    **The default is a fallback, not a floor.** `drivers.aid_grants` caught
    that written as `max(default, ...)`: `f2444` sets its granted bonus to 0
    because its reroll *replaces* the +2, and a floor quietly kept the 2.
    """
    known = world.get(eid, Powers)
    if known is None:
        return default
    seen = ctx or {}
    # **An entry may be a callable, counted here rather than when it was
    # laid.** `f2440`'s penalty is "-2 or the number of enemies adjacent
    # to you, whichever is worse", and that count changes as the fight
    # moves -- a number fixed at arming would be whatever stood beside
    # the marker when the trait went up. `Mods.total` resolves `Mod.roll`
    # at the same moment and for the same reason.
    # `int(...)` rather than passing the value straight to `max`: the
    # store holds `object`, so a callable entry's return type is unknown
    # and `max` cannot be told the values are comparable. Every printed
    # amount here is a number -- `f2440`'s is a count of adjacent enemies
    # -- so the cast is a statement of that rather than a conversion, and
    # a non-numeric entry now raises where it used to compare unpredictably.
    laid = [int(a() if callable(a) else a)  # ty: ignore[invalid-argument-type]
            for a, gate in known.amounts.get(ref, ())
            if gate is None or gate(seen)]
    return max(laid) if laid else default


def leash_of(
        world: World, eid: int,
) -> tuple[frozenset[tuple[int, int]], int] | None:
    """Where this creature is tethered and how far it may stray, or None.

    Resolves a creature anchor to that creature's **current** square, which
    is the half that makes "no more than 2 squares from a held creature"
    work while the holder moves. A dead or departed anchor returns None --
    the leash is cut rather than measured against a corpse's last position.
    #512.
    """
    from .components import Leash, Position

    tie = world.get(eid, Leash)
    if tie is None or tie.radius <= 0:
        return None
    if tie.anchors:
        # **Any one of them satisfies the tether**, which is `p13318`'s
        # printed "one or more". A dead or departed anchor drops out of the
        # set rather than cutting the leash, because the others still hold
        # it -- where a single dead anchor cuts it outright, below. The
        # whole set being gone is the same case as that one.
        live = {
            at.square
            for who in sorted(tie.anchors)
            if alive(world, who)
            and (at := world.get(who, Position)) is not None
        }
        return (frozenset(live), tie.radius) if live else None
    if tie.to is not None:
        if not alive(world, tie.to):
            return None
        at = world.get(tie.to, Position)
        return (frozenset({at.square}), tie.radius) if at is not None else None
    return ((frozenset({tie.square}), tie.radius)
            if tie.square is not None else None)


def kept_away_from(world: World, eid: int) -> tuple[Square, int] | None:
    """The square this creature may not get closer to, and how close it is.

    `(anchor_square, distance_now)`, so the caller's test is
    `grid_distance(sq, anchor) >= distance_now` -- which is *"cannot move
    closer"* exactly. The distance is measured **now** rather than stored
    when the effect landed, for the reason `Leash.away_from` gives: the
    clause forbids reducing the gap, and a frozen number would pin a
    creature the anchor had since walked towards.

    `None` when there is no such hold, when the anchor is dead or gone, or
    when this creature has no position to measure from -- the same three
    waivers `leash_of` makes, and a dead anchor cuts the restriction rather
    than measuring against a corpse. #728.

    **The return type said `tuple[int, int]` and that was wrong.** The
    first element is a `Square` -- itself a `tuple[int, int]` -- so the
    pair is `tuple[Square, int]`, and the declared type described a pair
    of ints. Nothing broke at runtime, because `movement.ranged_paths`
    unpacks it as `anchor, now` and uses `anchor` as a square; but a
    reader going by the signature would pass the wrong thing to
    `grid_distance`. `#1278`.
    """
    from .components import Leash, Position
    from .grid import distance as grid_distance

    tie = world.get(eid, Leash)
    if tie is None or tie.away_from is None:
        return None
    if not alive(world, tie.away_from):
        return None
    anchor = world.get(tie.away_from, Position)
    mine = world.get(eid, Position)
    if anchor is None or mine is None:
        return None
    return (anchor.square, grid_distance(mine.square, anchor.square))


def since_turn_ended(world: World, eid: int) -> int:
    """The `seq` after which something counts as "since the end of your last
    turn".

    **The bus log already answers this and two rows said nothing did.**
    `i2303p1`'s note read "nothing asks the world who has attacked whom
    since when" and `i2803p1`'s "nothing keeps that history: the events are
    gone by the time this row is asked" -- and neither is true. `Bus.log`
    keeps every event of the fight with a monotonic `seq`, and `TurnEnd`
    carries the actor, so the boundary is one `max()` and the history is a
    slice. No component, no writer, nothing to keep in step.

    `-1` when this creature has not ended a turn yet, which makes the whole
    fight so far count -- the right answer for a row used in round one,
    where "since the end of your last turn" is "since the fight began".
    """
    return max(
        (
            e.seq
            for e in world.bus.log
            if e.kind == "TurnEnd" and getattr(e, "actor", None) == eid
        ),
        default=-1,
    )


def turn_began_at(world: World, eid: int) -> int:
    """The log position where this creature's own turn began, or -1.

    The boundary half of `since_turn_began`, which returns the events
    themselves. Two readers wanted the number instead -- a predicate
    bounded to "during your turn" has nothing to do with the list -- and
    deriving it by taking the first event of that list is wrong on a turn
    where nothing has happened yet: the list is empty and there is no
    first.

    -1 for a creature whose turn has not begun in the log, so a
    `seq > mark` test reads the whole log rather than nothing. That is the
    right direction to fail: a card asking "during your turn" on a board
    with no turns is asking about everything that has happened.
    """
    from .events import TurnStart

    for past in reversed(world.bus.log):
        if isinstance(past, TurnStart) and past.actor == eid and not past.ghost:
            return past.seq
    return -1


def resting(world: World, eid: int | None = None) -> bool:
    """Is the party between fights, having rested?

    *"Requirement: You must be taking a short rest"* -- 26 printed rows,
    two of them powers that carried `dropped=("query.resting()",)`. Both
    were offered in the middle of a fight, which their cards forbid, so
    this closes a wrong offer rather than opening a new one.

    **`eid` is accepted and ignored, deliberately.** A rest is a property
    of the party's situation rather than of one creature -- the whole group
    stops for five minutes -- so there is no per-creature answer to give.
    The parameter is here because every `requires=` predicate is called
    with a creature, and a reader whose signature lied about that would be
    the next thing somebody worked around.

    True for an extended rest as well as a short one: every printed line
    this answers says *a* rest, and an extended one is a superset.
    """
    return bool(world.resting)


def area_struck_by(world: World, ev: Any) -> frozenset[Square]:
    """The squares the attack behind this event covered, or empty.

    *"If the shift places you outside the area of the triggering
    attack"* -- `p13034`, whose note said "nothing on `Cast` asks whether a
    square is still inside the attack's area". Nothing on `Cast` does, and
    the area is **on the bus**: `Cast.used` puts it on `PowerUsed`, which
    is announced before the roll that produced this `Hit`.

    **`PowerUsed` had no reader at all for that field** before this -- the
    engine computed the area, announced it, and nobody asked. Which is why
    the field being there was not enough on its own.

    Matched on the attacker **and** the power, walking back from the newest
    entry, because one creature can use the same row twice in a round and
    the nearest announcement is the one this event came out of.

    Empty for an attack that announced no area -- a melee or a plain ranged
    row -- which is the honest answer and is what the caller wants: a
    creature cannot step out of an area that was never drawn.
    """
    from .events import PowerUsed

    power = getattr(ev, "power", "") or ""
    attacker = getattr(ev, "attacker", None)
    if attacker is None:
        return frozenset()
    for past in reversed(world.bus.log):
        if not isinstance(past, PowerUsed):
            continue
        if past.actor == attacker and past.power == power:
            return frozenset(getattr(past, "area", ()) or ())
    return frozenset()


def attacked_during_own_turn(world: World, eid: int) -> bool:
    """Has this creature declared an attack since its own turn began?

    *"Ends its turn without having made an attack"* -- four printed rows
    say it, and **three of them had each walked the log themselves**:
    `bard`'s `_idle_ally`, `m3084a1`'s hand-kept flag, and `p11172`, whose
    note read "a duration is a `When` and there is no way to add a
    condition to one". That last is true about durations and beside the
    point -- the clause is a watcher ending an effect, which rows do all
    the time.

    `_idle_ally`'s own docstring said "nothing records 'has attacked this
    turn'", and the function under it is the record. This is that walk,
    once, which is what `since_turn_began`'s note asks for: 74 functions
    reach into `world.bus.log` and five helper names are defined in more
    than one file.

    `AttackDeclared` rather than `Hit`, for `attacked_since`'s reason: the
    printed word is **attacked**, which a miss satisfies, and a cancelled
    declaration was still an attack made.

    **False for a creature whose turn has not started in the log**, which
    is the honest answer rather than a vacuous True: nothing it did can
    have been during a turn it has not taken.
    """
    from .events import AttackDeclared, TurnStart

    for past in reversed(world.bus.log):
        if isinstance(past, TurnStart) and past.actor == eid \
                and not getattr(past, "ghost", False):
            return False
        if isinstance(past, AttackDeclared) and past.attacker == eid:
            return True
    return False


def attacked_since(
    world: World, victim: int, by: int, *, since: int | None = None,
    opportunity: bool = False,
) -> bool:
    """Has that creature attacked this one since the boundary?

    `AttackDeclared` rather than `Hit`: the printed line is "a target that
    has **attacked** you", which a miss satisfies. Declared rather than
    rolled because a cancelled attack was still an attack made.

    **`opportunity` narrows it to an opportunity attack**, which `p10156`
    prints -- *"if that enemy attacked you with an opportunity attack
    during your turn"* -- and whose note said "nothing records an
    opportunity attack against a creature". Every attack event has carried
    an `opportunity` flag all along; what was missing was this reader
    asking about it. Same shape as the two rows `#757` found, which had
    each concluded nothing recorded an attack at all.
    """
    mark = since_turn_ended(world, victim) if since is None else since
    return any(
        e.seq > mark
        and e.kind == "AttackDeclared"
        and getattr(e, "attacker", None) == by
        and getattr(e, "target", None) == victim
        and (not opportunity or getattr(e, "opportunity", False))
        for e in world.bus.log
    )


def damaged_since(
    world: World,
    victim: int,
    by: int,
    *,
    since: int | None = None,
    or_an_ally: bool = False,
) -> bool:
    """Has that creature dealt damage to this one since the boundary?

    `or_an_ally` is the printed "dealt damage to you **or an ally**", which
    one of the two rows prints and the other does not. The ally list is
    read at the moment of the question rather than remembered, which is the
    same simplification `query.allies` makes everywhere else: a creature
    that has since changed sides is read as it stands now.
    """
    mark = since_turn_ended(world, victim) if since is None else since
    who = {victim}
    if or_an_ally:
        who |= set(allies(world, victim))
    return any(
        e.seq > mark
        and e.kind == "DamageApplied"
        and getattr(e, "source", None) == by
        and getattr(e, "target", None) in who
        and getattr(e, "amount", 0) > 0
        for e in world.bus.log
    )


def dropped_since(
    world: World,
    victim: int,
    by: int,
    *,
    since: int | None = None,
    or_an_ally: bool = False,
) -> bool:
    """Has that creature put this one on the floor since the boundary?

    `Dropped` and not a hit-point read: the event is announced for dying
    and for dead outright, which is what "reduced to 0 hit points or fewer"
    means, and a creature healed back up since would read False off its
    sheet while the printed clause still counts it.
    """
    mark = since_turn_ended(world, victim) if since is None else since
    who = {victim}
    if or_an_ally:
        who |= set(allies(world, victim))
    return any(
        e.seq > mark
        and e.kind == "Dropped"
        and getattr(e, "source", None) == by
        and getattr(e, "actor", None) in who
        for e in world.bus.log
    )


def difficulty(level: int, band: str) -> int | None:
    """The printed DC for a named difficulty at a level. `None` if unknown.

    4e prints many checks as a **band** rather than a number -- "Athletics
    check (hard DC)" -- against one table of Easy/Moderate/Hard DCs by
    level. `terrain.check_band` holds that word on 15 rows and
    `disease.dc_shape = 'band'` on 8, each with the DC left null for want of
    this. #491.

    **The table is `combat_engine/dc.py`, which reads `rules_dc`**, and
    this function is now only the band-and-level contract over it. It used
    to read a dict literal in `engine/difficulty.py` -- a second hand copy
    of the printed table, which `#1001` set out to retire and missed
    because it is reached only through this one function-local import. The
    two agreed on **90 of 90** cells when measured, so retiring it closed a
    latent hazard rather than a live one: the risk was never that a copy was
    wrong, it was that nothing could tell when one stopped being right.
    Two readers of one printed table can also drift from *each other*,
    which a column-against-column check cannot see. #1062.

    `dc.py` imports only `db.py` and sits below every component, so this is
    not a new seam -- `.importlinter`'s seventh contract already covers it,
    and `story/` has read it since `#949`.

    Three contracts this keeps that `dc.dc` does not, which is why the
    wrapper is not just a re-export:

    * **the band is normalised** -- `"HARD "` resolves, because this reads
      words off parsed rows rather than from a caller who typed them;
    * **an unrecognised band is `None`, not a raise.** `dc.dc` raises on
      purpose, which is right for a module author naming a band; here a
      bad word is a parse fault upstream and burying it behind an exception
      would lose the row;
    * **a non-integer level is `None`.** The 8 band-shaped diseases have a
      null level as well as a null DC, so this table cannot resolve them
      on its own and saying so is the honest answer.

    `None` therefore means *unknown*, never "no DC".

    The import stays **function-local and `dc.py` stays lazy.** Its
    docstring records why: an import-time read would make a `game.db` built
    before `rules_dc` existed unable to import the package at all. This is
    called on a board, so the deferral costs nothing.
    """
    from combat_engine.dc import BANDS
    from combat_engine.dc import dc as _dc

    if not isinstance(level, int):
        return None
    word = (band or "").strip().lower()
    if word not in BANDS:
        return None
    return _dc(level, word)

def spared_count(world: World, actor: int, p: Power,
                 origin: Square | None = None, branch: int = 0,
                 augment: int = 0) -> int:
    """How many squares a sparing allowance actually excluded. #1601.

    `i1997p1` lets a psionic area attack *"exclude a number of squares from
    the attack's blast or burst equal to your Wisdom modifier"*, and its
    Augment 2 pays *"2 extra psychic damage for each square excluded"*. This
    is that number.

    **Recomputed rather than recorded, and that is the whole design.** The
    issue's own reading was that the count has nowhere honest to live because
    `_without_spared` runs inside `area_of`, which is a query. True, and
    beside the point: the realised count is `min(allowance, allies standing
    in the area)`, a pure function of the board, so it can be *asked for*
    again instead of stored.

    It has to be, in fact. `i1997p1`'s body is one `c.spare_squares(...)`
    call -- it **arms** the allowance and returns -- while the Augment pays
    out on the next qualifying attack, which is a different power's
    resolution. A value recorded during this row's own targeting would be the
    wrong one by then.

    **The difference of two `area_of` calls**, so the answer cannot drift
    from the thing it describes: the same function, once with the hole and
    once without. The allowance is what the effect grants; this is what the
    board let it spend, which is smaller whenever fewer allies are standing
    in the blast than the allowance would cover.

    Zero when nothing is armed, when the range is not a burst or a blast, or
    when no ally stands inside -- all three of which `area_of` already
    decides, so none of them is re-tested here.
    """
    from .dsl import area_of

    whole = area_of(world, actor, p, origin, branch, augment, spare=False)
    holed = area_of(world, actor, p, origin, branch, augment)
    return len(whole) - len(holed)


def saving_from(effect: Any) -> Callable[[dict[str, Any]], bool]:
    """A gate for a save bonus or penalty: only a throw against this very effect. #2686"""
    return lambda ctx: effect is not None and ctx.get("effect") is effect


def saving_from_row(ref: str, source: int) -> Callable[[dict[str, Any]], bool]:
    """The same, for anything that creature laid with that power. Burns too, whose label
    is "ongoing 5" and names no power."""
    def gate(ctx: dict[str, Any]) -> bool:
        eff = ctx.get("effect")
        return eff is not None and eff.source == source and eff.by == ref

    return gate
