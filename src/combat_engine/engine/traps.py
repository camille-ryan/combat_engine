"""Delaying and disabling a trap: the state, not the action that reaches it.

The printed rule, DMG p84, and the last sentence is the one that decides the
shape:

> *"Most traps can be disabled or delayed with the Thievery skill… When a
> character delays a trap, the trap stops functioning for a period of time
> (until the end of the character's next turn, with a 50% chance each round
> that it reactivates after that). Disabling a trap takes the trap out of
> commission until someone makes the effort to repair or reset it. **While
> it's delayed or disabled, the trap effectively isn't there.**"*

So this is **one suppression with two lifetimes**, not two behaviours. A
delayed trap and a disabled trap are equally absent while they last; the only
difference is whether the state ever lifts on its own. That is why there is a
single reader, `suppressed`, and why nothing here asks which of the two put
the trap to sleep.

`#955` scoped the engine half as needing to *"say which of the three
consequences it touches"* -- `Trap` having no `Health`, being outside
`query.creatures`, and taking no turn. This touches **none** of them: a
suppressed trap still has no hit points, still is not a creature, and still
holds no initiative slot. It simply does not fire. Being attackable is the
separate question that issue names, and it is not answered here.

**The Thievery action is deliberately absent.** `#955` holds it on `#1016`'s
policy weighting, and a menu entry nothing scores is a different piece of
work. What is here is the state 44 printed blocks describe, reachable by a
caller -- so the action, when it lands, has something to set.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from random import Random
from typing import TYPE_CHECKING, Any

from .components import (
    Conditions,
    Defences,
    Defenses,
    Health,
    Initiative,
    Mod,
    Mods,
    Movement,
    Position,
    Side,
    Trap,
)
from .durations import When
from .events import (
    Bloodied,
    DamageApplied,
    DoorMoved,
    Dropped,
    EffectApplied,
    EnterSquare,
    Hit,
    Miss,
    Moved,
    Note,
    PowerResolved,
    PowerUsed,
    TrapSprung,
    TurnEnd,
    TurnStart,
)
from .grid import area_burst, blast_placements, distance, spread
from .resolve import attack
from .rng import dice_or_flat
from .types import DEFENCES, Condition, DamageType, Defense, Forced, Relation, Team

if TYPE_CHECKING:
    from .ecs import World
    from .grid import Door, Square

#: What the reactivation roll has to beat on a d20. The page says "a 50%
#: chance each round", and a d20 at 11+ is that -- expressed on a die the
#: `Rng` already logs and that `Rng.loaded` can pin, rather than on a coin
#: flip no instrument can steer. A `die(2)` would have been the obvious
#: spelling and would have made both branches of this rule unassertable.
REACTIVATES_ON = 11


def notice(world: World) -> None:
    """Every trap the party sees without looking for it is found. #2301.

    The best passive Perception on the party's side against the trap's own number. A
    block that prints none can't be found this way. Asked as each turn begins, since a
    hero may wake, or gain a bonus, in the middle of a fight.
    """
    from .query import alive, creatures
    from .skills import passive

    unseen = [trap for _, trap in world.each(Trap)
              if trap.perception_dc is not None and not trap.found and not trap.sprung]
    if not unseen:
        return
    best = max((passive(world, eid, "perception") for eid in creatures(world)
                if alive(world, eid) and (side := world.get(eid, Side)) is not None
                and side.team is Team.PC), default=0)
    for trap in unseen:
        trap.found = best >= (trap.perception_dc or 0)


def delay(world: World, eid: int, by: int) -> bool:
    """Stop a trap functioning until the end of `by`'s next turn.

    After that anchor it gets a 50% chance a round to come back -- see
    `suppressed`, which rolls it lazily rather than on a hook.

    The anchor is **the round after this one**, which is where "the end of
    the character's next turn" lands for a creature that acts once a round.
    Holding the turn index instead would be more precise and less true: a
    delayer who is dazed, dead or skipped never reaches that turn, and the
    trap would stay off for the rest of the fight on a technicality.
    """
    trap = world.get(eid, Trap)
    if trap is None or trap.disabled:
        return False
    trap.delayed_until = world.round + 1
    trap.delay_check = -1
    world.bus.emit(Note(text=f"{trap.ref} is delayed by {by}"))
    return True


def disable(world: World, eid: int) -> bool:
    """Take a trap out of commission until somebody repairs or resets it.

    No expiry, because the page gives it none: *"until someone makes the
    effort to repair or reset it"*, and nothing in a fight does that.
    """
    trap = world.get(eid, Trap)
    if trap is None:
        return False
    trap.disabled = True
    trap.delayed_until = None
    world.bus.emit(Note(text=f"{trap.ref} is disabled"))
    return True


def suppressed(world: World, eid: int) -> bool:
    """Is this trap currently not there? The one reader.

    **Lazy, and decided once a round.** The reactivation could have been a
    `RoundEnd` listener; reading it here instead means there is no install
    step to forget and no ordering question about whether the roll happens
    before or after a creature's move. It is the same shape as
    `movement.swims`, and for the same reason: the answer has to be stable
    within the round it is asked in, or a trap would be absent when the menu
    was drawn and present when the square was entered.

    A creature that is not a trap is not suppressed, so a caller may ask
    about anything.
    """
    trap = world.get(eid, Trap)
    if trap is None:
        return False
    if trap.disabled:
        return True
    if trap.delayed_until is None:
        return False
    if world.round <= trap.delayed_until:
        return True
    # Past the anchor: 50% a round. Rolled at most once per round, and the
    # answer stands for the rest of it -- `delay_check` is what remembers
    # that this round has already been decided.
    if trap.delay_check != world.round:
        trap.delay_check = world.round
        if world.rng.d20().total >= REACTIVATES_ON:
            trap.delayed_until = None
            world.bus.emit(Note(text=f"{trap.ref} reactivates"))
            return False
    return True


#: Which defence a trap's printed word names. `"ref"` is the common one and
#: the fallback: 4 in 5 printed blocks roll against Reflex, which is what
#: `content.terrain`'s own table said before this moved.
_DEFENCES = {
    "ac": Defense.AC,
    "fort": Defense.FORT,
    "fortitude": Defense.FORT,
    "ref": Defense.REF,
    "reflex": Defense.REF,
    "will": Defense.WILL,
    "any": Defense.ANY,
}


def _secondary(world: World, eid: int, victim: int, trap: Trap) -> bool:
    """The printed Secondary Attack the primary's hit causes. `#1709`.

    **17 blocks print one and nothing made it.** `arm` read the primary's
    four columns and there was nowhere a second attack could come from, so
    every one of those clauses was dropped -- and a trap is not a declared
    row, so no `never_refs`, `silent_refs` or `blocked.py` queue could say
    so. The same invisibility `#1367` found for the rider.

    **Only on a hit, which is what the page prints.** The caller reaches
    this after the primary's damage and riders, so a missed primary makes
    no secondary. The two blocks whose secondary has its OWN action or
    trigger are not in these fields at all -- the ETL leaves them NULL on
    purpose, because this function can only express the follows-the-hit
    reading.

    **Its own rider and not the primary's.** `Trap.secondary_rider` is a
    separate field for the reason its own note gives: 7 of the 17 carry
    one and some of those blocks carry a rider on the primary too, so one
    field could not tell a trap whose two attacks each end on a save from
    one that ends once.

    **No damage expression**, deliberately. A secondary's Hit line is
    usually an effect rather than dice -- a push, a prone, a burn -- and
    the printed dice where they exist are inside prose this ETL does not
    parse. Inventing one would be the fabrication `#981` forbids; the
    rider is the part the page states in a shape a column can hold.
    """
    bonus, where = getattr(trap, "secondary", (0, ""))
    if not bonus:
        return False
    if not attack(world, eid, victim, bonus,
                  _DEFENCES.get(where, Defense.REF), power=trap.ref):
        return False
    amount, kind = getattr(trap, "secondary_rider", (0, ""))
    if amount:
        try:
            dtype = DamageType(kind) if kind else DamageType.UNTYPED
        except ValueError:
            dtype = DamageType.UNTYPED
        world.effects.apply(
            victim, eid, When.SAVE_ENDS,
            label=f"{trap.ref} secondary ongoing {amount}",
            ongoing=(amount, dtype), by=trap.ref,
        )
    return True


def _holds(world: World, eid: int) -> list[tuple[int, Any]]:
    """Whoever this trap has in its grip, and the effect that is it: a grab, a hold that
    lasts until they get out, or being shut up inside. #2579."""
    return [(who, eff) for who in list(world.having(Health)) for eff in world.effects.of(who)
            if eff.source == eid and (eff.escape_dc or eff.relations
                                      or Condition.REMOVED in eff.conditions)]


def _reaching(also: tuple[tuple[Any, ...], ...], far: int) -> tuple[tuple[Any, ...], ...]:
    """These attacks of a trap, each reaching this far."""
    return tuple((word, far, *how[1:]) for word, *how in also)


@contextmanager
def _as(trap: Trap, over: dict[str, Any]) -> Iterator[None]:
    """The trap with another of its attacks for the length of the block."""
    was = {key: getattr(trap, key) for key in over}
    for key, value in over.items():
        setattr(trap, key, value)
    try:
        yield
    finally:
        for key, value in was.items():
            setattr(trap, key, value)


def _breaks(world: World, eid: int) -> None:
    """At 0 hit points: its last attack if it has one, and nobody is held any more. #2579.

    `("attack", {...})` goes off once more, with what the card changes about it;
    `("rubble", n)` leaves rough ground that far round it, and `("free", ...)` is what
    happens to whoever comes out. `("falls",)` attacks once on a turn it rolls for now.
    """
    trap = world.need(eid, Trap)
    does = {what: how for what, *how in trap.when_broken}
    if "falls" in does and not suppressed(world, eid):
        trap.goes_on, trap.found = ("after", 1), True
        wake(world, eid)
        return
    if "attack" in does and not suppressed(world, eid):
        with _as(trap, does["attack"][0]):
            go_off(world, eid, why="broken")
    disable(world, eid)
    if "rubble" in does:
        _roughen(world, eid, spread(frozenset(world.need(eid, Position).squares),
                                    does["rubble"][0]))
    for who, eff in _holds(world, eid):
        world.effects.end(eff, "it is broken")
        _play(world, eid, who, trap, tuple(does.get("free", ())))


def _answers(world: World, eid: int) -> Callable[[PowerResolved], None]:
    """What an attack on it brings, once that attack is over. #2579.

    `("wake",)` sets it off, `("attack", {...})` is an immediate reaction, so once a
    round, with what the card changes about it,
    `("hurts", n, type, far)` harms everybody that near on a hit, and `("draws", n)` is a
    bonus to its next attack on whoever attacked it.
    """
    from .query import alive, creatures, squares

    trap, answered = world.need(eid, Trap), [-1]

    def struck(ev: PowerResolved) -> None:
        blows = [roll for roll in ev.rolls if roll.target == eid]
        if not blows or suppressed(world, eid):
            return
        for what, *how in trap.when_struck:
            if what == "wake":
                wake(world, eid)
            elif what == "attack" and answered[0] != world.round:
                answered[0] = world.round
                with _as(trap, how[0] if how else {}):
                    go_off(world, eid, ev.actor, why="struck")
            elif what == "draws":
                mods = world.need(eid, Mods).items
                mods[:] = [m for m in mods if m.label != f"drawn {ev.actor}"]
                mods.append(Mod("attack", how[0], label=f"drawn {ev.actor}",
                                when=lambda ctx, at=ev.actor: ctx.get("target") == at))
            elif what == "hurts":
                points, kind, far = how
                here = world.grid.around(frozenset(world.need(eid, Position).squares), far)
                for _ in (b for b in blows if b.hit):
                    for who in sorted(creatures(world)):
                        if alive(world, who) and not here.isdisjoint(squares(world, who)):
                            world.damage(eid, who, points, DamageType(kind), detail=trap.ref)

    return struck


def _half_from(kinds: tuple[str, ...]) -> Callable[[dict[str, Any]], bool]:
    """*"Half damage from melee and ranged attacks."* Asked of each blow. #2579."""
    from .dsl import get

    def asks(ctx: dict[str, Any]) -> bool:
        row = get(str(ctx.get("power") or ""))
        return bool(ctx.get("from_attack")) and row is not None \
            and row.reach_of(int(ctx.get("branch") or 0)).kind in kinds

    return asks


def give_body(world: World, eid: int, body: tuple[Health, Defenses, Defences],
              *, no_miss: bool = False, half_from: tuple[str, ...] = ()) -> None:
    """This trap can be attacked, and at 0 hit points it is done for. #2076.

    It has no `Side`, so it is nobody's foe: `breakable` says who may aim at it.
    """
    for part in body:
        world.add(eid, part)
    if half_from:
        world.add(eid, Conditions(counts={Condition.INSUBSTANTIAL: 1}))
        world.need(eid, Defences).half_when.append(_half_from(half_from))
    if world.need(eid, Trap).when_struck:
        world.bus.on(PowerResolved, _answers(world, eid), owner=eid)

        def drawn(ev: Hit | Miss) -> None:
            if ev.attacker == eid:
                items = world.need(eid, Mods).items
                items[:] = [m for m in items if m.label != f"drawn {ev.target}"]

        for kind in (Hit, Miss):
            world.bus.on(kind, drawn, owner=eid)
    world.add(eid, Mods(items=[Mod("no_miss_damage", 1, label="trap")] if no_miss else []))

    def fell(ev: Dropped) -> None:
        if ev.actor == eid:
            _breaks(world, eid)

    def sheds(ev: EffectApplied) -> None:
        """It never saves, so nothing that waits for a save stays on it."""
        if ev.target == eid and ev.save_ends:
            for effect in list(world.effects.of(eid)):
                world.effects.end(effect, "a thing")

    world.bus.on(Dropped, fell, owner=eid)
    world.bus.on(EffectApplied, sheds, owner=eid)


def breakable(world: World, actor: int) -> list[int]:
    """The traps this creature may pick as a target: a hero's, and only known ones. #2076."""
    side = world.get(actor, Side)
    if side is None or side.team is not Team.PC:
        return []
    return [eid for eid, trap in world.each(Trap)
            if trap.found and not trap.disabled and world.get(eid, Health) is not None
            # One that is spent is let be, unless it has hold of somebody.
            and not (trap.sprung and trap.initiative is None and not _holds(world, eid))
            and world.need(eid, Health).hp > 0
            and not (trap.hit_awake and world.get(eid, Initiative) is None)
            and not (trap.each_square and len(world.need(eid, Position).squares) > 1)]


def covers(world: World, eid: int) -> frozenset[Square]:
    """Every square this trap can hit from where it is. #2075.

    The one answer to that question: `prey` picks from it, and the AI prices it.
    """
    trap, at = world.get(eid, Trap), world.get(eid, Position)
    if trap is None or at is None:
        return frozenset()
    if trap.lies:
        return trap.lies
    own = frozenset(at.squares)
    far = {"melee": trap.size, "burst": trap.size, "blast": trap.size,
           "ranged": trap.range, "area": trap.range + trap.size}.get(trap.shape, 0)
    if far <= 0:
        return own
    # A square behind a wall is out of it. A trap has no body in its own square, so
    # whoever stands there is hit too.
    return own | frozenset(
        s for s in world.grid.around(own, far) if world.grid.inside(s)
        and world.grid.line_of_effect(at.square, s))


def plate(world: World, eid: int) -> frozenset[Square]:
    """The squares that set it off: its own, or as far as its card says. #2075."""
    trap, at = world.get(eid, Trap), world.get(eid, Position)
    if trap is None or at is None:
        return frozenset()
    if trap.woken_on and ("step",) not in trap.woken_on and not (
            any(what == "opens" for what, *_ in trap.woken_on) and not _doors(world, eid)):
        return frozenset()   # one that waits for a door, where none is drawn, has a step
    own = frozenset(at.squares)
    if trap.wakes <= 0:
        return own
    return own | frozenset(
        s for s in world.grid.around(own, trap.wakes) if world.grid.inside(s)
        and world.grid.line_of_effect(at.square, s))


#: "This movement does not trigger any traps." See `Cast.passes_traps`. #2737.
PASSES_TRAPS = "passes traps"


def sets_off(world: World, eid: int, who: int) -> bool:
    """Would this creature set it off by being on its plate? #2075."""
    from .query import alive

    trap, side = world.get(eid, Trap), world.get(who, Side)
    # Health is what tells a creature from the scenery and the zones.
    if trap is None or world.get(who, Health) is None or not alive(world, who):
        return False
    # Whoever flies or jumps over a plate doesn't step on it. #2555.
    going = world.get(who, Movement)
    if going is not None and going.passing and trap.wakes <= 0:
        return False
    steps = world.get(who, Mods)
    if steps is not None and steps.items and steps.total(PASSES_TRAPS, {}) > 0:
        return False
    if trap.woken_by != "heroes" and not trap.spares_foes:
        return True
    return side is None or side.team is Team.PC


def wake(world: World, eid: int) -> bool:
    """It is set off: from now on it has a turn. False if it has none to take. #2075."""
    trap = world.get(eid, Trap)
    if trap is None or trap.initiative is None or world.get(eid, Initiative) is not None:
        return False
    world.add(eid, Initiative(bonus=trap.initiative))
    if trap.roughens == "wakes":
        own = frozenset(world.need(eid, Position).squares)
        _roughen(world, eid, covers(world, eid) if trap.rough is None else
                 own | world.grid.around(own, trap.rough))
    enc = getattr(world, "encounter", None)
    if enc is not None and getattr(enc, "started", False):
        enc.join(eid)
    return True


def _doors(world: World, eid: int) -> list[Door]:
    """The doors on its squares or right beside them."""
    by = world.grid.around(frozenset(world.need(eid, Position).squares), 1)
    return [d for d in world.grid.doors if not by.isdisjoint(d.squares)]


def listen(world: World, eid: int, strike: Callable[[int | None], None]) -> None:
    """What sets it off besides a step, off its card. #2252.

    `far` is in squares from its own: 0 is standing in it, None is anywhere.

    | word | goes off when |
    |---|---|
    | `("bloodied", there)` | anybody is bloodied; `there` moves it beside them |
    | `("attacks", far)` | somebody that near makes an attack |
    | `("uses", kinds, far)` | they use a power of one of these kinds, `item` among them |
    | `("struck", kinds, far)` | they are hit, by an attack of one of these kinds if any |
    | `("caught", kinds)` | it lies in the area of an attack of one of these kinds, if any |
    | `("hurt", far, spared)` | somebody that near takes damage, unless of a spared kind |
    | `("leaves",)` | somebody walks off one of its squares |
    | `("ends", far)` | somebody ends their turn that near |
    | `("opens", spared)` | a door on it or beside it is opened, unless `picked` or `broken` |
    | `("at once",)` | it attacks as it wakes, too |
    | `("same type",)` | from then on it deals the kind that woke it, and shrugs it off |
    | `("broken",)` | nothing here: it waits to be broken, and `_breaks` does the rest |
    | `("again", "turn" or "round")` | not spent by going off: once in each of these |

    It answers a power once that is over, by who stood where as it began.
    """
    from .dsl import get, keywords_of
    from .query import creatures, kinds_of, squares

    trap = world.need(eid, Trap)
    words = {what: how for what, *how in trap.woken_on}
    #: Each power now under way: whom it would set this off by, and who stood near.
    begun: dict[tuple[int, str], tuple[bool, set[int], set[str]]] = {}

    def near(who: int, far: int | None) -> bool:
        if far is None:
            return True
        own = frozenset(world.need(eid, Position).squares)
        return not world.grid.around(own, far).isdisjoint(squares(world, who)) if far else \
            not own.isdisjoint(squares(world, who))

    def counts(who: int) -> bool:
        return who != eid and world.get(who, Trap) is None and sets_off(world, eid, who)

    def now(who: int, said: Iterable[str] = ()) -> None:
        if suppressed(world, eid) or world.get(eid, Initiative) is not None:
            return
        if trap.initiative is not None:
            trap.found = True
            if "same type" in words:
                trap.damage_types = tuple(sorted(said))
                if (skin := world.get(eid, Defences)) is not None:
                    skin.immune |= {DamageType(k) for k in said}
            wake(world, eid)
            if "at once" in words:
                strike(who)
            return
        turn = (world.round, -1 if words.get("again") == ["round"] else world.turn or -1)
        if trap.sprung or trap.last_went == turn:
            return
        trap.last_went = turn
        trap.sprung = "again" not in words
        strike(who)
        if "caught" in words and trap.sprung:
            spreads(eid)

    def spreads(burst: int) -> None:
        """One patch that blows up sets off the others it reaches."""
        reached = covers(world, burst)
        for other, its in list(world.each(Trap)):
            if its.ref == trap.ref and not its.sprung and not suppressed(world, other) \
                    and not reached.isdisjoint(world.need(other, Position).squares):
                its.sprung = True
                go_off(world, other, why="caught")
                spreads(other)

    def kinds(ev: PowerUsed) -> set[str]:
        row = get(ev.power)
        said = {str(k.value) for k in keywords_of(world, ev.actor, row)}
        return said | ({"item"} if row is not None and row.cls == "item" else set())

    def begins(ev: PowerUsed) -> None:
        said, row = kinds(ev), get(ev.power)
        stood: set[int] = set()
        if "struck" in words and (not words["struck"][0] or said & set(words["struck"][0])):
            stood = {who for who in creatures(world) if near(who, words["struck"][1])}
        by_use = "uses" in words and counts(ev.actor) and bool(
            said & set(words["uses"][0])) and near(ev.actor, words["uses"][1])
        by_blow = "attacks" in words and counts(ev.actor) and row is not None \
            and row.attack is not None and near(ev.actor, words["attacks"][0])
        by_area = "caught" in words and row is not None and row.attack is not None \
            and not ev.area.isdisjoint(world.need(eid, Position).squares) \
            and (not words["caught"][0] or bool(said & set(words["caught"][0])))
        if by_use or by_blow or by_area or stood:
            begun[ev.actor, ev.power] = (by_use or by_blow or by_area, stood,
                                         said & set(words.get("uses", ((),))[0]))

    def over(ev: PowerResolved) -> None:
        going, stood, said = begun.pop((ev.actor, ev.power), (False, set(), set()))
        if going:
            now(ev.actor, said)
        for roll in ev.rolls:
            if roll.hit and roll.target in stood and counts(roll.target):
                now(roll.target, said)

    def bled(ev: Bloodied) -> None:
        if not counts(ev.actor) or world.get(eid, Initiative) is not None:
            return
        if words["bloodied"][0]:
            at = min(squares(world, ev.actor))
            free = [s for s in sorted(spread({at}, 1)) if world.grid.inside(s)
                    and world.grid.line_of_effect(at, s) and s not in squares(world, ev.actor)]
            world.need(eid, Position).square = free[0] if free else at
        now(ev.actor)

    def hurt(ev: DamageApplied) -> None:
        far, spared = words["hurt"]
        if ev.source != eid and counts(ev.target) and near(ev.target, far) \
                and spared not in kinds_of(world, ev.target):
            now(ev.target)

    def left(ev: Moved) -> None:
        if ev.kind_ in ("walk", "run", "charge") and counts(ev.actor) \
                and ev.from_ in world.need(eid, Position).squares:
            now(ev.actor)

    def ended(ev: TurnEnd) -> None:
        if not ev.ghost and counts(ev.actor) and near(ev.actor, words["ends"][0]):
            now(ev.actor)

    def opened(ev: DoorMoved) -> None:
        how = "broken" if ev.broken else "picked" if ev.picked else ""
        if not ev.shut and how not in words["opens"][0] and counts(ev.actor) \
                and any(d.squares == set(ev.squares) for d in _doors(world, eid)):
            now(ev.actor)

    if "opens" in words:
        world.bus.on(DoorMoved, opened, owner=eid)
    if "ends" in words:
        world.bus.on(TurnEnd, ended, owner=eid)
    if words.keys() & {"uses", "attacks", "struck", "caught"}:
        world.bus.on(PowerUsed, begins, owner=eid)
        world.bus.on(PowerResolved, over, owner=eid)
    if "bloodied" in words:
        world.bus.on(Bloodied, bled, owner=eid)
    if "hurt" in words:
        world.bus.on(DamageApplied, hurt, owner=eid)
    if "leaves" in words:
        world.bus.on(Moved, left, owner=eid)


def on_its_turn(world: World, eid: int, strike: Callable[[], None]) -> None:
    """Its first attack, or the one it has for somebody close, and then any other. #2110."""
    trap = world.need(eid, Trap)
    for what, *how in trap.also:
        if what == "near":
            with _as(trap, how[0]):
                close = prey(world, eid)
                if close:
                    go_off(world, eid)
            if close:
                break
    else:
        strike()
    for what, *how in trap.also:
        if what == "then":
            with _as(trap, how[0]):
                go_off(world, eid)


def also(world: World, eid: int) -> None:
    """What sets off its other attacks, each with what is different in it. #2110.

    | word | it comes |
    |---|---|
    | `("then", {...})` | on its turn, after the first |
    | `("near", {...})` | on its turn, in place of the first, if it can reach anybody |
    | `("enters", far, often, {...})` | when somebody comes onto a square that near |
    | `("leaves", far, often, {...})` | when somebody walks away from one |
    | `("starts", far, often, {...})` | when somebody starts their turn there |
    | `("stays", far, often, {...})` | when they end it there without having moved |

    `often` is `"turn"`, once in each, or `"once"` in the fight.
    """
    from .query import squares

    trap = world.need(eid, Trap)
    #: When each last came, and where everybody stood as their turn began.
    came: dict[int, tuple[int, int]] = {}
    began: dict[int, frozenset[Square]] = {}

    def comes(what: str, who: int, where: Iterable[Square]) -> None:
        if trap.woke is not None and trap.size != (wide := 1 + world.round - trap.woke):
            trap.size = wide
            trap.also = _reaching(trap.also, wide)
        if who == eid or world.get(who, Trap) is not None or not sets_off(world, eid, who):
            return
        turn, where = (world.round, world.turn or -1), frozenset(where)
        for n, (word, *how) in enumerate(trap.also):
            if word != what or suppressed(world, eid):
                continue
            far, often, over = how
            own = frozenset(world.need(eid, Position).squares)
            if (world.grid.around(own, far) if far else own).isdisjoint(where) \
                    or came.get(n) == turn or (often == "once" and n in came):
                continue
            came[n] = turn
            with _as(trap, over):
                go_off(world, eid, who, why=what)

    def starts(ev: TurnStart) -> None:
        if not ev.ghost and world.get(ev.actor, Position) is not None:
            began[ev.actor] = frozenset(squares(world, ev.actor))
            comes("starts", ev.actor, began[ev.actor])

    def ends(ev: TurnEnd) -> None:
        if not ev.ghost and world.get(ev.actor, Position) is not None:
            here = frozenset(squares(world, ev.actor))
            if began.get(ev.actor) == here:
                comes("stays", ev.actor, here)

    def left(ev: Moved) -> None:
        if ev.kind_ in ("walk", "run", "charge"):
            comes("leaves", ev.actor, [ev.from_])

    world.bus.on(EnterSquare, lambda ev: comes("enters", ev.actor, [ev.square]), owner=eid)
    world.bus.on(Moved, left, owner=eid)
    world.bus.on(TurnStart, starts, owner=eid)
    world.bus.on(TurnEnd, ends, owner=eid)


def spare_foes(world: World, eid: int) -> None:
    """The scene says this trap leaves its monsters alone. #2250."""
    world.need(eid, Trap).spares_foes = True


def prey(world: World, eid: int, victim: int | None = None) -> list[int]:
    """Who this trap attacks when it goes off now. #2075."""
    return _aim(world, eid, victim)[0]


def _aim(world: World, eid: int, victim: int | None = None,
         ) -> tuple[list[int], frozenset[Square]]:
    """Who it attacks, and the squares its burst, blast or area covers.

    `victim` is whoever set it off. A card with no shape read, and a melee that was set
    off, attack that one. A burst is around the trap. A shot, an area and a melee on the
    trap's own turn take one creature in reach **by chance, because a trap has no mind**,
    and a blast faces it. Somebody standing before somebody down, as for everybody. #328.
    """
    from .query import alive, bloodied, creatures, kinds_of, line_of_sight, squares

    trap, at = world.get(eid, Trap), world.get(eid, Position)
    if trap is None or at is None or trap.aims == "nobody":
        return [], frozenset()
    if victim is not None and (trap.shape in ("", "melee") or trap.aims == "trigger"):
        return [victim], frozenset()
    spared = trap.aims == "enemies" or trap.spares_foes
    left_out = frozenset(trap.spares or ())

    def among(area: frozenset[Square]) -> list[int]:
        return [e for e in sorted(creatures(world)) if alive(world, e)
                and not area.isdisjoint(squares(world, e))
                and not (left_out and kinds_of(world, e) & left_out)
                and not (spared and (side := world.get(e, Side)) is not None
                         and side.team is not Team.PC)]

    if trap.lies:
        return among(trap.lies), trap.lies
    near = among(covers(world, eid))
    if trap.aims == "bloodied":
        near = [e for e in near if bloodied(world, e)]
    one = trap.shape in ("melee", "ranged") or trap.aims == "trigger"
    if not near or (trap.shape in ("", "burst") and not one):
        return near, covers(world, eid) if trap.shape == "burst" else frozenset()
    if victim in near:
        mark = victim
    else:
        seen = near if trap.shape not in ("ranged", "area") else [
            e for e in near if line_of_sight(world, eid, e)
            and min(distance(at.square, s) for s in squares(world, e)) <= trap.range]
        up = [e for e in seen if world.need(e, Health).hp > 0] or seen
        if not up:
            return [], frozenset()
        # Dice of its own, so a trap that looks about moves nobody else's roll.
        mark = Random(f"{world.rng.seed}/{eid}/{world.round}").choice(up)
    if one:
        return [mark], frozenset()
    body = squares(world, mark)
    if trap.shape == "area":
        middle = min(body, key=lambda s: (distance(s, at.square), s))
        blast = area_burst(middle, trap.size)
    else:
        own = frozenset(at.squares)
        # The placement that has the mark nearest its middle.
        middle = min((c for c, area in blast_placements(own, trap.size).items()
                      if not area.isdisjoint(body)), default=None,
                     key=lambda c: (min(distance(c, s) for s in body), c))
        if middle is None:
            return [mark], frozenset()      # it stands on the trap itself
        blast = blast_placements(own, trap.size)[middle]
    origin = middle if trap.shape == "area" else at.square
    area = frozenset(s for s in blast if world.grid.line_of_effect(origin, s))
    return among(area), area


def _roughen(world: World, eid: int, area: Iterable[Square]) -> None:
    """*"The burst area becomes difficult terrain."* #2734."""
    trap, rough = world.need(eid, Trap), world.grid.difficult
    new = [sq for sq in sorted(area) if world.grid.inside(sq)
           and sq not in world.grid.blocking and sq not in rough]
    rough.update(dict.fromkeys(new, "rubble"))
    if trap.roughens != "turn" or not new:
        return
    left = 1 + (world.turn == eid)      # the turn it is on now isn't its next

    def over(ev: TurnEnd) -> None:
        nonlocal left
        if ev.actor != eid:
            return
        left -= 1
        if not left:
            world.bus.off(sub)
            for sq in new:
                rough.pop(sq, None)

    sub = world.bus.on(TurnEnd, over, owner=eid)


def go_off(
    world: World, eid: int, victim: int | None = None, *, by: int = 0,
    why: str = "stepped", attack_bonus: int | None = None, damage: str = "",
) -> int:
    """The trap goes off at everybody it can hit. How many it hit. #2075.

    One attack roll each, and the damage rolled once for all of them.
    """
    trap = world.get(eid, Trap)
    if trap is None or suppressed(world, eid):
        return 0
    trap.found = True       # it has shown itself
    if trap.any_type:
        trap.damage_types = (world.rng.choice(list(trap.any_type)),)
    hits = 0
    dice = damage or trap.damage
    marks, area = _aim(world, eid, victim)
    rolled = world.rng.roll(dice_or_flat(dice)).total if dice and len(marks) > 1 else None
    for who in marks:
        hits += fire(world, eid, who, by=by, why=why, attack_bonus=attack_bonus,
                     damage=damage, rolled=rolled)
    if trap.roughens in ("fight", "turn"):
        _roughen(world, eid, area)
    if trap.lies is not None and not trap.lies:
        trap.lies = area
    if trap.grows and trap.woke is None:
        trap.woke, trap.also = world.round, trap.grows
    keeps_on(world, eid, victim or by)
    return hits


def keeps_on(world: World, eid: int, who: int) -> None:
    """It has gone off for the first time, and from now on has a turn of its own.

    | `Trap.goes_on` | its turn comes |
    |---|---|
    | `("after", turns)` | right after `who`, who set it off |
    | `("first", turns)` | one count above the first of the heroes |
    """
    trap, enc = world.need(eid, Trap), getattr(world, "encounter", None)
    if trap.goes_on is None or world.get(eid, Initiative) is not None \
            or enc is None or not getattr(enc, "started", False):
        return
    trap.sprung, trap.initiative = False, 0
    world.add(eid, Initiative())
    if trap.goes_on[0] == "after":
        enc.join(eid, beside=who)
    else:
        enc.join(eid, count=1 + max(
            (world.need(one, Initiative).rolled for one in enc.order
             if (side := world.get(one, Side)) is not None and side.team is Team.PC), default=0))


def tires(world: World, eid: int) -> None:
    """One more of the turns its card gives it is over. After the last it is spent."""
    trap = world.need(eid, Trap)
    if trap.goes_on is not None and trap.goes_on[1]:
        trap.goes_on = trap.goes_on[0], trap.goes_on[1] - 1
        if not trap.goes_on[1]:
            trap.sprung, trap.initiative = True, None


#: The eight ways a thing can be thrown.
_ROUND = [(x, y) for x in (-1, 0, 1) for y in (-1, 0, 1) if x or y]

#: How long a card says a condition lasts. `trap` is the end of the trap's own next turn,
#: `next` the start of it.
_LASTS = {"save": When.SAVE_ENDS, "turn": When.EOTNT, "start": When.SOTNT,
          "trap": When.EONT, "next": When.SONT, "fight": When.ENCOUNTER}

#: The numbers a card's word for a penalty lowers.
_LESS = {"attack": ("attack",), "saves": ("save",), "checks": ("skill", "ability_check"),
         "will": (Defense.WILL.value,), "defences": tuple(d.value for d in DEFENCES)}


def _burning(points: int, kinds: str) -> dict[str, Any]:
    """Damage each turn, of one type, of several at once, or of none."""
    types = tuple(DamageType(k) for k in kinds.split())
    return {"ongoing": (points, types[0] if types else DamageType.UNTYPED),
            "ongoing_types": types if len(types) > 1 else ()}


def _already(world: World, eid: int, victim: int,
             steps: tuple[tuple[Any, ...], ...]) -> tuple[tuple[tuple[Any, ...], ...], bool]:
    """What to play on this victim, and whether it takes the damage. #2575.

    *"If the target is already prone, it takes no damage, but its turn ends"* stands in
    place of the rest of the hit, and is asked before any of it.
    """
    from .query import has_combat_advantage, is_

    def so(word: str) -> bool:
        if word == "bloodied":
            return world.need(victim, Health).bloodied
        if word == "advantage":
            return has_combat_advantage(world, eid, victim)
        return is_(world, victim, Condition(word))

    for what, *how in steps:
        if what in ("already", "spared") and any(so(word) for word in how[0].split()):
            return tuple(how[1:]), what == "already"
    return tuple(s for s in steps if s[0] not in ("already", "spared")), True


def _play(world: World, eid: int, victim: int, trap: Trap,
          steps: tuple[tuple[Any, ...], ...], crit: bool = False, beat: int = 1) -> None:
    """What a card does beside plain damage, in printed order. #2522, #2253.

    `beat` is how many defences the roll got past, for one that attacks them all.
    """
    from .movement import forced, step_back, stop_here
    from .query import alive, speed, squares

    for what, *how in steps:
        if not alive(world, victim):
            return
        if what == "damage":
            dice, kind = how
            points = world.need(victim, Health).max_hp // 2 if dice == "bloodied value" \
                else world.rng.roll(dice_or_flat(dice)).total
            world.damage(eid, victim, points,
                         DamageType(kind) if kind else DamageType.UNTYPED, detail=trap.ref)
        elif what == "ongoing":
            _hold(world, eid, victim, trap, "", "save", burn=how)
        elif what == "heal":
            world.heal(eid, victim, how[0])
        elif what == "over":
            stop_here(world, victim)
            if world.encounter is not None and world.turn == victim:
                world.encounter.end_turn()
        elif what == "back":
            step_back(world, victim)
        elif what == "stop":
            stop_here(world, victim)
        elif what == "surge":
            health = world.need(victim, Health)
            health.surges = max(0, health.surges - 1)
        elif what == "both":
            _play(world, eid, victim, trap, tuple(how))
        elif what == "crit":        # this on a critical hit, and otherwise the next
            _play(world, eid, victim, trap, tuple(how[:1] if crit else how[1:]))
        elif what == "twice":       # for a roll that got past two defences or more
            if beat > 1:
                _play(world, eid, victim, trap, tuple(how))
        elif what == "near":        # this if they are that near it now, else the next
            own, body = world.need(eid, Position).squares, squares(world, victim)
            close = min(distance(a, b) for a in own for b in body) <= how[0]
            _play(world, eid, victim, trap, tuple(how[1:2] if close else how[2:]))
        elif what == "teleport":
            _scatter(world, victim, how[0])
        elif what == "roll":        # a die, and the last line whose number it reached
            faces, *lines = how
            got = world.rng.die(faces)
            _play(world, eid, victim, trap,
                  next((tuple(does) for n, *does in reversed(lines) if got >= n), ()))
        elif what in ("push", "pull", "slide"):
            far = speed(world, victim) if how[0] == "speed" else how[0]
            if far == "out":        # to the nearest square its burst doesn't reach
                own = world.need(eid, Position).squares
                far = trap.size + 1 - min(distance(a, b) for a in own
                                          for b in squares(world, victim))
            to = None
            if how[1:] == ["pit"]:
                to = _pit(world, victim)
            elif how[1:]:   # in a direction nobody chooses
                x, y = world.need(victim, Position).square
                dx, dy = world.rng.choice(_ROUND)
                to = x + dx * far, y + dy * far
            # Measured from the nearest square of one that lies on many.
            spot = world.need(victim, Position).square
            anchor = min(world.need(eid, Position).squares, key=lambda s: (distance(s, spot), s))
            forced(world, eid, victim, Forced(what), far, anchor=anchor, power=trap.ref, to=to)
        elif what == "fall":
            from .falling import drop

            drop(world, victim, how[0], by=eid)
        elif what == "grab":
            world.effects.apply(
                victim, eid, When.ENCOUNTER, label=f"{trap.ref} grab",
                relations=[(Relation.GRABBED_BY, eid, victim)], escape_dc=how[0],
                by=trap.ref, **(_burning(how[1], how[2]) if how[1:] else {}))
        elif what in ("dies", "drops"):
            from .resolve import _check_down

            health = world.need(victim, Health)
            was_up = health.hp > 0
            health.hp = health.dying_at if what == "dies" else min(health.hp, 0)
            _check_down(world, victim, health, source=eid, power=trap.ref, was_up=was_up)
        elif what == "hold":
            words, lasts, *more = how
            _hold(world, eid, victim, trap, words, lasts, **(more[0] if more else {}))
        else:
            _hold(world, eid, victim, trap, what, how[0] if how else "fight")


def _pit(world: World, victim: int) -> Square | None:
    """The nearest square of a danger the room has, such as the pit a card shoves toward.
    None where the board has none: then it is a shove like any other."""
    at = world.need(victim, Position).square
    return min((sq for _eid, zone in world.zones.all()
                if zone.harm is not None and "enter" in zone.harm.when for sq in zone.squares),
               key=lambda sq: (distance(at, sq), sq), default=None)


def _scatter(world: World, victim: int, dice: str) -> None:
    """"Teleports 1d4 squares to a random unoccupied space." One way of the eight, and
    another where it can't stand there; with no room anywhere it stays. #2575."""
    from .movement import _clear, standing_at, teleport

    at, far = world.need(victim, Position), world.rng.roll(dice_or_flat(dice)).total
    x, y = at.square
    ways = [to for dx, dy in _ROUND if _clear(
        world, victim, standing_at(at, to := (x + dx * far, y + dy * far)))]
    if ways:
        teleport(world, victim, world.rng.choice(ways))


def _hold(world: World, eid: int, victim: int, trap: Trap, words: str, lasts: str, *,
          burn: Any = None, worse: tuple[Any, ...] | None = None,
          after: tuple[Any, ...] | None = None, saves: int = 0, escape: int = 0,
          fails: tuple[Any, ...] | None = None, less: tuple[int, str] | None = None,
          weak: tuple[int, str] | None = None, open_: bool = False,
          unseen: bool = False) -> None:
    """Conditions and a burn that end together.

    `worse` is what takes their place on a failed save, `after` what is left when they
    end (not for one that a save ends and they escaped from), `saves` what the card adds
    to each save, and `escape` the number that gets one out. No card prints both of the first
    two for one hold: `after` would come as it worsened. #2253.

    `fails` happens on each failed save and ends nothing. `less` is a penalty, to the
    words of `_LESS`. `weak` is extra damage taken, from one type or from all, and
    `open_` grants everybody combat advantage. `unseen` is invisible to its foes. #2575.
    """
    from .query import alive, enemies

    mods = [Mod(what=key, value=-less[0], label=trap.ref)
            for word in less[1].split() for key in _LESS[word]] if less else []
    if open_:
        mods.append(Mod(what="grants_ca_to", value=1, kind=trap.ref, label=trap.ref))
    defences = world.get(victim, Defences) or world.add(victim, Defences())
    kind = DamageType(weak[1]) if weak and weak[1] else None
    soft = (kind, weak[0] if weak else 0, lambda _ctx: True)

    def weaken() -> None:
        defences.vulnerable_when.append(soft)

    def left() -> None:
        out = lasts == "save" and held is not None and held.ended_by == "escaped"
        if after and not out and not world.effects.closing and alive(world, victim):
            _play(world, eid, victim, trap, (after,))

    def failed(held: Any) -> None:
        if worse:
            world.effects.end(held)
        _play(world, eid, victim, trap, tuple(s for s in (worse, fails) if s))

    said = words or (f"ongoing {burn[0]}" if burn else f"-{less[0]} {less[1]}" if less
                     else f"vulnerable {weak[0]}" if weak else "invisible" if unseen
                     else "advantage")
    if weak:
        weaken()
    held = world.effects.apply(
        victim, eid, _LASTS[lasts], label=f"{trap.ref} {said}",
        conditions=tuple(Condition(word) for word in words.split()),
        mods=[(victim, m) for m in mods],
        relations=[(Relation.HIDDEN_FROM, victim, e) for e in enemies(world, victim)]
        if unseen else (),
        escalate=failed if worse or fails else None, on_end=[left] if after else (),
        on_suspend=[lambda: defences.vulnerable_when.remove(soft)] if weak else (),
        on_resume=[weaken] if weak else (),
        save_mod=saves, escape_dc=escape, by=trap.ref,
        **(_burning(*burn) if burn else {}))


def fire(
    world: World, eid: int, victim: int, *, by: int = 0, why: str = "stepped",
    attack_bonus: int | None = None, damage: str = "", rolled: int | None = None,
) -> bool:
    """Set a trap off at one creature. True if the attack hit.

    **The firing was a closure in `content/terrain.py` and nothing outside
    could reach it**, which is why a trap could only ever go off the two
    ways that closure was wired for: a plate stepped on, and an ongoing
    trap's own turn. *"You trigger the trap"* -- PHB p189, a Thievery check
    failed by 5 or more -- had nowhere to go, and `p11600` was refused in
    play for want of the moment.

    Here rather than there because the numbers are printed **data** and the
    firing is a **rule**: `Trap.attack`, `Trap.defence` and `Trap.damage`
    carry the page, and this module already owns the suppression state that
    decides whether a trap is there at all.

    **A suppressed trap fires nothing**, whatever asks -- DMG p84's *"while
    it's delayed or disabled, the trap effectively isn't there"* -- so a row
    cannot spring a disabled trap and neither can a fumbled disarm. That is
    one test here instead of one at each caller.

    `TrapSprung` is announced **before** the attack, so a row answering it
    as an immediate interrupt acts while the blow is still coming. `why`
    says how it came to fire and `by` who caused it, which are different
    questions from `victim`: the character who fumbles a disarm sets it off
    and the trap may then attack somebody else.

    `attack_bonus` and `damage` override the stored numbers, for the caller
    that has a printed fallback of its own. `arm` passes them for a block
    that prints neither, because an invented number must not be stored on
    the component as though the book had printed it (#981).
    """
    from .query import alive, defence

    trap = world.get(eid, Trap)
    if trap is None or suppressed(world, eid):
        return False
    if world.get(victim, Health) is None or not alive(world, victim):
        return False
    bonus = trap.attack if attack_bonus is None else attack_bonus
    dice = damage or trap.damage
    # **The flag is written here, which is the one door.** `#1403`.
    # `Trap.sprung` was assigned in exactly one place in the tree --
    # `content/terrain.py`'s `EnterSquare` handler, the plate going off
    # under somebody -- so a trap set off any other way attacked without
    # recording that it had. `i1371p1` is the measured case: its card
    # springs the trap when the disarm check misses by 5 or more, and the
    # log read `TrapSprung, AttackDeclared, AttackRolled, Miss` with
    # `sprung=False` afterwards.
    #
    # What that cost: `i1371p1`'s own guard is `not trap.sprung`, and so
    # is the standard `disable` action's, so a single-shot trap that had
    # already gone off under a fumbled disarm could be fumbled **again**,
    # attacking each time. `terrain.arm`'s docstring says what the flag is
    # for: *"a plate that goes off and does not reset is what the flag was
    # written for"*.
    #
    # **An ongoing trap is exempt, and that is not a nicety.** `arm`
    # branches on a printed `Initiative` and says `sprung` is
    # "deliberately not consulted" for one, because such a trap is defined
    # by not being done after a single attack. Setting it unconditionally
    # would retire every ongoing trap after its first attack -- the more
    # expensive bug of the two, which is why the gate reads the same
    # signal `arm` does: a trap in the initiative order has an
    # `Initiative` component, which is exactly what `query.turn_takers`
    # tests for.
    if world.get(eid, Initiative) is None and trap.initiative is None \
            and not any(what == "again" for what, *_ in trap.woken_on) and not trap.grows:
        trap.sprung = True
    world.bus.emit(TrapSprung(trap=eid, victim=victim, by=by, why=why))
    # Through `resolve.attack` with the trap itself as the attacker, so
    # `query.is_trap(ctx["attacker"])` is true for the rows that ask and a
    # bonus hung on the trap by a power is read like anybody else's.
    landed = attack(world, eid, victim, bonus,
                    _DEFENCES.get(trap.defence, Defense.REF), power=trap.ref)
    does, hurt = _already(world, eid, victim, trap.on_a_hit) if landed else ((), True)
    # *"For each defense hit"*: one roll, held up to all four. #2575.
    beat = 1
    if landed and trap.defence == "any":
        ctx = {"attacker": eid, "power": trap.ref}
        beat = max(1, sum(landed.natural == 20 or landed.total >= defence(world, victim, d, ctx)
                          for d in DEFENCES))
    if dice and hurt and (landed or trap.half_on_a_miss):
        kinds = tuple(DamageType(k) for k in trap.damage_types)
        full = world.rng.roll(dice_or_flat(dice)).total if rolled is None else rolled
        full += sum(world.rng.roll(dice_or_flat(dice)).total for _ in range(beat - 1))
        world.damage(eid, victim, full if landed else full // 2,
                     kinds[0] if kinds else DamageType.UNTYPED,
                     detail=trap.ref, dtypes=kinds if len(kinds) > 1 else ())
    if not landed:
        _play(world, eid, victim, trap, trap.on_a_miss)
        return False
    if trap.on_a_hit:
        _play(world, eid, victim, trap, does, landed.critical, beat)
        _secondary(world, eid, victim, trap)
        return True
    # **And the printed save-ends burn, which nothing applied.**
    # `check.py --only rules` has named this on every run: *"303 of 631
    # printed traps carry a save-ends rider and `terrain.arm` applies
    # none"*. `#1367`.
    #
    # Here rather than in `arm`, because it is a consequence of the
    # **attack** and not of the trap standing there: a trap that misses
    # lands no burn, which is what the `return False` above already says
    # about the damage.
    #
    # The trap is the `source`, as it is for the damage, so
    # `query.is_trap(ctx["attacker"])` answers for a rider hung on it and
    # the burn is attributable to the block rather than to whoever walked
    # in. And `When.SAVE_ENDS` is the printed clause: one saving throw,
    # which is what a single effect carrying the burn gives.
    # **The condition half of the same printed clause**, resolved from the
    # names `content.terrain.TRAP_CONDITION` holds. Names rather than
    # members there because that table is content and `Condition` is an
    # engine type; the lookup is here, which is also where the burn is
    # applied, so one clause stays one `effects.apply`.
    #
    # An unknown name is skipped rather than raised on, which is the same
    # fallback the damage type below takes and for the same reason: a
    # printed word this engine does not model should cost the rider, not
    # the attack.
    laid = tuple(
        getattr(Condition, name) for name in getattr(trap, "condition", ())
        if hasattr(Condition, name)
    )
    amount, kind = getattr(trap, "rider", (0, ""))
    if laid and not amount:
        # The condition alone -- 95 of the 102 traps in that table print no
        # ongoing burn beside it, so this is the commoner arm.
        world.effects.apply(
            victim, eid, When.SAVE_ENDS,
            label=f"{trap.ref} {laid[0].name.lower()}",
            conditions=laid, by=trap.ref,
        )
    if amount:
        try:
            dtype = DamageType(kind) if kind else DamageType.UNTYPED
        except ValueError:
            # A printed word that is not a damage type this engine knows.
            # Untyped is the honest fallback: the points still land and
            # nothing claims a resistance it cannot name.
            dtype = DamageType.UNTYPED
        # **One effect carrying both**, which is what `(save ends both)`
        # prints: a single saving throw ends the burn and the condition
        # together. Two effects would be two saves, which is stronger than
        # the page for the creature and weaker for the trap.
        world.effects.apply(
            victim, eid, When.SAVE_ENDS, label=f"{trap.ref} ongoing {amount}",
            ongoing=(amount, dtype), conditions=laid, by=trap.ref,
        )
    _secondary(world, eid, victim, trap)
    return True
