"""Turning the engine's state into what the page reads.

One direction only. Nothing here decides anything or touches the world; it
reads and formats. The action list in particular comes straight from
`actions.legal` -- the page and any policy are shown the same options in the
same order, so a click cannot do something a policy could not have chosen.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace
from functools import lru_cache
from typing import Any

from combat_engine.content.loader import rank_of
from combat_engine.engine import (
    Action,
    Budget,
    Conditions,
    Defences,
    Defenses,
    Gear,
    Health,
    Ident,
    Initiative,
    Position,
    Powers,
    Side,
    Stats,
    Team,
    World,
    get,
    traps,
    usable,
)
from combat_engine.engine.actions import legal
from combat_engine.engine.basic import MELEE, RANGED
from combat_engine.engine.components import Mod, Mods, Movement, Trap
from combat_engine.engine.dsl import (
    aim_points,
    area_of,
    candidates,
    keywords_of,
    leaves_an_opening,
    reach_of,
    unmet_requirement,
)
from combat_engine.engine.durations import When
from combat_engine.engine.events import (
    ActionSpent,
    AttackRolled,
    ConditionApplied,
    Died,
    Dropped,
    EffectExpired,
    Event,
    ForcedMove,
    Moved,
    MoveStart,
    PowerResolved,
    PowerUsed,
    Rerolled,
    SavingThrow,
    TrapSprung,
    TurnEnd,
    TurnStart,
)
from combat_engine.engine.grid import HUNG
from combat_engine.engine.made import Share
from combat_engine.engine.movement import Climb, climb_offers, leaps, risk_along, swim_dc
from combat_engine.engine.query import (
    alive,
    creatures,
    defence,
    is_,
    legs,
    mind,
    speed,
    squares,
    surge_value,
)
from combat_engine.engine.skills import modifier
from combat_engine.engine.types import (
    ActionType,
    Condition,
    DamageType,
    Defense,
    Relation,
    Usage,
)
from combat_engine.engine.zones import Zone
from combat_engine.etl.sanitise import possessive
from combat_engine.policy.threat import expected_vs, keep_up
from combat_engine.story.danger import SHUT
from combat_engine.story.quits import Apart
from combat_engine.story.seat import Way

from . import asks, dangers, dto, picking, sums, terms
from .mini import mini
from .session import Session
from .wire import Wire, _spec_lines, part_of, printed_rules


def _points(n: int) -> str:
    return "point" if n == 1 else "points"


def _squares(some: list) -> str:
    return f"{len(some)} square{'' if len(some) == 1 else 's'}"


def _wet(world: Any) -> bool:
    return "aquatic" in getattr(world, "terrain", ())


def _speed(world: Any, eid: int) -> int:
    """A creature's speed, and no dice for asking.

    In the water the first to ask in a round rolls to swim. Drawing the page may not be
    the first: a roll can set off a hero's reaction, and there is nobody to ask. #2161.
    """
    mv = world.get(eid, Movement)
    if (mv is not None and _wet(world)
            and not mv.modes.get("swim") and mv.swim_round != world.round):
        return mv.speed
    return speed(world, eid)


_AFOOT = {"ceiling": "along ceilings"}


def _ways(world: Any, eid: int) -> list[str]:
    """How it gets about but on foot. Going through things has no speed of its own. #2741."""
    mv = world.get(eid, Movement)
    return [how if how == "phasing" else f"{_AFOOT.get(how, how)} {far}"
            for how, far in sorted(mv.modes.items())] if mv is not None else []


def _early(session: Session, eid: int) -> list[str]:
    """What it does outside its turn, at a count of its own. #2738."""
    return [f"Acts once more each round, at initiative {one.at}. That is not a turn"
            for one in session.encounter.counts if one.eid == eid]


def _not_a_pc(world: Any, eid: int) -> bool:
    """Is this creature on the board and not on the party's side?

    **One lookup.** This was two `world.get(e, Side)` calls in one
    comprehension -- a truthiness guard and then `.team` on a second
    call -- so the guard could not narrow the read and the store was
    asked twice per creature to answer one question. `#1278`.
    """
    side = world.get(eid, Side)
    return side is not None and side.team is not Team.PC


def state(session: Session, seq: int = 0) -> dto.EncounterStateDTO:
    session.wire.refresh(session.world)
    world, wire = session.world, session.wire
    actor = session.current
    # On a creature's turn these would be what it may do, which is nobody's to press.
    options = session.options() if session.awaiting else []

    return dto.EncounterStateDTO(
        id=session.id,
        round=world.round,
        seed=session.seed,
        status=session.status,
        current=wire.id(actor),
        awaiting_input=session.awaiting,
        ruled_by=_name(session, ruler) if actor is not None and (
            ruler := mind(world, actor)) != actor else "",
        winner=session.encounter.winner.value if session.encounter.winner else None,
        rounds=world.round if session.encounter.finished else None,
        board=board(session),
        actors=[actor_dto(session, eid) for eid in initiative(session)],
        options=[option_dto(session, i, o) for i, o in enumerate(options)],
        roster=roster(session, options),
        basics=basics(session, options),
        economy=economy(session),
        movement=movement(session, options),
        pending=pending(session),
        run=dto.RunDTO.model_validate(run) if (run := session.running()) else None,
        hands=dto.HandsDTO.model_validate(who) if (who := session.hands()) else None,
        spends=[dto.SpendDTO.model_validate(one) for one in session.spends()],
        habits=asks.cards(session),
        seq=len(world.bus.log),
        scaling=world.scaling.describe(),
    )


def initiative(session: Session) -> list[int]:
    """Everyone, in the order they take their turns.

    `creatures` is the order the world spawned them in, which is nobody's
    turn order -- and it is what the page's initiative strip was drawing,
    because the strip is `actors` and nothing else ever sorted it.
    `Encounter.order` is the roll, and the dead keep their slot in it.

    Anything not in that list -- something summoned mid-fight, or a snapshot
    taken before the fight started -- follows in spawn order rather than
    being dropped.
    """
    order = {eid: i for i, eid in enumerate(session.encounter.order)}
    late = len(order)
    return sorted(creatures(session.world), key=lambda eid: order.get(eid, late))


# --------------------------------------------------------------------------
# The board
# --------------------------------------------------------------------------


def _on(world: World, squares: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """Those on the board. What is laid near an edge reaches past it, and the table drew
    its rocks beside the board. #2285."""
    return sorted(sq for sq in squares if world.grid.inside(sq))


def board(session: Session) -> dto.BoardDTO:
    world, wire = session.world, session.wire
    floor = [(x, y) for x in range(world.grid.width) for y in range(world.grid.height)
             if (x, y) not in world.grid.blocking]
    stand = {zone.label: session.props[zone.label] for _eid, zone in world.each(Zone)
             if zone.label in session.props}
    # The land is told as things, once, though its brush is a zone of the board as well.
    land = {(ground.what, frozenset(session.plan.at(letter)))
            for letter, ground in session.plan.ground} if session.plan else set()
    return dto.BoardDTO(
        width=world.grid.width,
        height=world.grid.height,
        blocking=sorted(world.grid.blocking),
        heights=[dto.HeightDTO(up=up, slope=slope, squares=squares)
                 for (up, slope), squares in terms.levels(world.grid).items()],
        edges=[dto.EdgeDTO(squares=pair, kind=edge.kind, what=edge.what, does=terms.line(edge))
               for pair, edge in sorted(world.grid.edges.items()) if edge.kind not in HUNG],
        # A door has its own frame on the page, and a broken one is only a gap.
        doorways=[way for way in session.doorways if not any(
            set(way) == door.squares for door in world.grid.doors if not door.sides)] + [
            sorted(door.squares) for door in world.grid.doors if door.broken and not door.sides],
        doors=[dto.DoorDTO(
            squares=sorted(door.squares), sides=sorted(door.sides), kind=door.kind,
            what=door.what, shut=door.shut, stuck=door.stuck > 0,
            locked=world.grid.lock_on(door) > 0, barred=door.barred,
            does=terms.door(world, door),
        ) for door in world.grid.doors if not door.broken],
        difficult=_on(world, world.difficult()),
        # **The rule existed for nine days before anything served it.**
        # `Zone.blocks_sight` landed in `3905bae`, `query.py` reads it inside
        # line of sight, and `cast.py` lays it -- while this field was `[]`, so
        # the page drew no obscuring square and `board.js` had a `t-obscuring`
        # class nothing could ever reach.
        #
        # #333 was filed as "the engine has no concept of obscuring terrain" on
        # the strength of a `grep` for "obscur", which could not have found it:
        # the engine spells it `blocks_sight`. The half that really was missing
        # is the *grade* -- concealment against total concealment -- and that is
        # #424.
        obscuring=_on(world, (
            square
            for _eid, zone in world.each(Zone)
            if zone.blocks_sight
            for square in zone.squares
        )),
        zones=[
            dto.ZoneDTO(
                id=wire.zone(eid),
                owner=wire.id(zone.owner),
                squares=_on(world, zone.squares),
                label=wire.power(zone.label),
                does=[t for t in session.dangers[zone.label]
                      if not (zone.hindering and t.startswith(dangers.UNLIT))]
                if zone.label in session.dangers
                else terms.zone(world, zone, printed_rules(zone.label.removesuffix(" aura"))),
                made_of=session.made_of.get(zone.label, ""),
                prop=stand[zone.label][0] if zone.label in stand else "",
                prop_at=stand[zone.label][1](zone.squares, floor)
                if zone.label in stand else [],
            )
            for eid, zone in world.each(Zone)
            if (zone.label, frozenset(zone.squares)) not in land
        ] + [
            dto.ZoneDTO(id=f"place_{n}", owner=None, squares=sorted(squares),
                        label=what, does=how, made_of="task")
            for n, (who, when, what, how, squares) in enumerate(session.places)
            if (who, when) == (session.current, world.round)
        ],
        things=_things(session) + _land(session),
        ground=[dto.GroundDTO(label=what, does=says, squares=squares)
                for what, says, squares in terms.ground(world, {
                    sq for door in world.grid.doors if not (door.broken or door.sides)
                    for sq in door.squares
                } | {sq for _what, squares in land for sq in squares})],
        floors=[dto.FloorDTO(of=word, squares=sorted(squares))
                for word, squares in (session.plan.floors if session.plan else ())],
        water=dangers.water(swim_dc(world)) if _wet(world) else "",
    )


def _noticed(world, trap) -> bool:  # noqa: ANN001
    """Would anybody on the party's side spot this before it fires?

    **Passive Perception against the trap's own printed DC.** Not a roll and
    no stored discovery state: passive is 10 + the modifier, which is the
    convention `skills.py` states -- a row that must beat somebody's notice
    "asks `passive` rather than inventing a DC" -- and computing it per
    render means there is nothing to keep in sync.

    Any living character, because the board is shown to whoever plays the
    party and one of them noticing is the party noticing.

    `None` is **not** "everybody sees it". 275 of the 631 printed traps give
    no Perception DC, and the honest reading of a block that prints none is
    that it cannot be found in advance -- so it stays off the wire until it
    springs.

    **Or somebody has found it by looking** -- `trap.found`, set by the
    active search (#959). Passive remains a computation and the roll
    remains a stored bit, which is the split that keeps each honest: the
    passive half cannot drift, and the rolled half cannot be forgotten.

    A search never finds one that prints no DC. The engine marks it found where its
    card says that anybody sees it, and once it has gone off. #2578.
    """
    from combat_engine.engine.skills import passive

    if trap.found:
        return True
    if trap.perception_dc is None:
        return False
    return any(
        passive(world, eid, "perception") >= trap.perception_dc
        for eid in creatures(world)
        if alive(world, eid)
        and (side := world.get(eid, Side)) is not None
        and side.team is Team.PC
    )


#: What a roll was made for, and what came of it. The action is gone either way. #2300.
_AT_THE_DOOR = {
    "door": ("pushes at a door", "it gives", "it holds"),
    "break objects": ("tries to break a door down", "it gives", "it holds"),
    "open lock": ("picks at a lock", "it opens", "it stays shut"),
    "jump": ("jumps", "far enough", "it falls short"),
    "climb": ("climbs", "it goes up", "it gets no further"),
}


def _door_line(who: str, moved: dict) -> str:
    how = ("breaks down" if moved["broken"] else "shuts" if moved["shut"]
           else "picks the lock of and opens" if moved.get("picked") else "opens")
    return f"{who} {how} a door"


def _land(session: Session) -> list[dto.ThingDTO]:
    """What a scene's own map has on it, each patch by itself. #2297."""
    plan, out = session.plan, []
    if plan is None:
        return []
    for letter, ground in plan.ground:
        left = set(plan.at(letter))
        while left:
            patch, edge = set(), {min(left)}
            while edge:
                patch |= edge
                edge = {sq for sq in left - patch if any(
                    abs(sq[0] - x) + abs(sq[1] - y) == 1 for x, y in edge)}
            left -= patch
            out.append(dto.ThingDTO(
                id=f"land_{letter}{min(patch)[0]}_{min(patch)[1]}", kind="scenery", land=True,
                squares=sorted(patch), label=ground.what,
                up=ground.up,
                flat=not ground.cover and not ground.hides
                and not patch & session.world.grid.blocking,
                does=terms.land(session.world, ground, patch)))
    return out


def _is_land(session: Session, label: str) -> bool:
    return session.plan is not None and any(g.what == label for _, g in session.plan.ground)


def _seen_trap(world, eid: int, trap, fired: set[int]) -> bool:  # noqa: ANN001
    return trap.sprung or eid in fired or _noticed(world, trap)


def _aimed_at(session: Session, action: Action) -> list[str]:
    """Who or what an option is used on, by the ids the board sends them under.

    Looking about is used on nothing: its targets are what is hidden, and are not told.
    """
    from combat_engine.engine.components import Trap

    world, wire = session.world, session.wire
    if action.kind == "search":
        return []
    out = []
    for eid in action.targets:
        if known := wire.id(eid):
            out.append(known)
        elif world.get(eid, Zone) is not None:
            out.append(wire.zone(eid))
        elif (trap := world.get(eid, Trap)) is None or _seen_trap(
            world, eid, trap,
            {ev.trap for ev in world.bus.log if isinstance(ev, TrapSprung)},
        ):
            out.append(wire.thing(eid))
    return out


def _choice(session: Session, action: Action) -> dict[str, Any]:
    """Who may be picked for a power on "up to N creatures", for its option. #2461."""
    world = session.world
    found = picking.choice(world, session.current, action)
    if found is None:
        return {}
    ids = {e: i for e in found.pool for i in _aimed_at(session, replace(action, targets=(e,)))}
    return {"most": found.most, "pool": list(ids.values()), "beside": {
        ids[e]: [ids[o] for o in mates if o in ids]
        for e, mates in found.beside(world).items() if e in ids}}


def picked(session: Session, index: int, ids: list[str]) -> list[int]:
    """The player's pick, from the ids the board sent them under."""
    options = session.options()
    if not ids or not 0 <= index < len(options):
        return []
    found = picking.choice(session.world, session.current, options[index])
    known = {i: e for e in (found.pool if found else ())
             for i in _aimed_at(session, replace(options[index], targets=(e,)))}
    whom = [known[i] for i in ids if i in known]
    if found is None or len(whom) < len(ids) or not found.fits(session.world, whom):
        raise LookupError("That power cannot be used on those.")
    return whom


def _may_be_hit(world, eid: int) -> bool:  # noqa: ANN001
    """Would the engine let a hero attack this trap? Not one that is done, unless it has
    hold of somebody."""
    return any(eid in traps.breakable(world, who) for who, side in world.each(Side)
               if side.team is Team.PC)


def _body(world, eid: int, trap, does: list[str]) -> dict[str, Any]:  # noqa: ANN001
    """What a trap does, and what it takes to break it where its card says. #2076."""
    health, pos = world.get(eid, Health), world.get(eid, Position)
    # Hit points that are one square's own say nothing of a trap on several.
    if health is None or pos is None or (trap.each_square and len(pos.squares) > 1):
        return {"does": does}
    awake = world.get(eid, Initiative) is not None
    if health.hp <= 0:
        # One that is about to fall still has its attack to make. #2579.
        does = ["Broken"] if trap.disabled or not awake else does
    elif trap.hit_awake and not awake:
        does = [*does, "Can be attacked once it is set off"]
    elif _may_be_hit(world, eid):
        # One its card has no number for is set out of reach, and is left out.
        has = [f"{word} {defence(world, eid, d)}" for word, d in (
            ("AC", Defense.AC), ("Fortitude", Defense.FORT), ("Reflex", Defense.REF),
            ("Will", Defense.WILL)) if world.need(eid, Defenses).values[d] < 90]
        does = [*does, f"Can be attacked: {', '.join(has)}"]
        does += dangers.struck(trap, awake)
    res = world.get(eid, Defences)
    return {"does": does, "hp": max(0, health.hp), "hp_max": health.max_hp,
            "resist": _damage_line(res.resist if res else {}),
            "vulnerable": _damage_line(res.vulnerable if res else {}),
            "immune": ", ".join(sorted(d.value for d in res.immune)) if res and res.immune
            else None}


def _things(session: Session) -> list[dto.ThingDTO]:
    """Traps, scenery and conjurations -- the board's non-creatures.

    Scenery and conjurations always. They hold their squares through
    `grid.place`, so they have been blocking movement with nothing drawn to
    say why, which is the more visible half of the bug.

    A trap only once it has gone off or somebody has noticed it: an unsprung
    one is hidden by construction, and shipping every trap's square would
    tell the player something no character has discovered.
    """
    from combat_engine.engine.components import Barrier, Conjuration, Scenery, Trap

    world, wire = session.world, session.wire
    out: list[dto.ThingDTO] = []
    # One that attacks every round is never `sprung`, and its first shot gives it away.
    fired = {ev.trap for ev in world.bus.log if isinstance(ev, TrapSprung)}
    for eid, trap in world.each(Trap):
        if not _seen_trap(world, eid, trap, fired):
            continue
        pos = world.get(eid, Position)
        awake = world.get(eid, Initiative) is not None
        out.append(dto.ThingDTO(
            id=wire.thing(eid), kind="trap",
            squares=sorted(pos.squares) if pos else [],
            label=wire.power(trap.ref), sprung=trap.sprung, over=trap.disabled,
            **_body(world, eid, trap, dangers.trap(trap, awake, world.round)),
            # One that is spent or turned off hits nobody.
            covers=[] if trap.disabled or dangers.spent(trap, awake)
            else sorted((traps.plate(world, eid) or (pos.squares if pos else ()))
                        if dangers.only_who_woke_it(trap) else traps.covers(world, eid)),
        ))
    for eid, prop in world.each(Scenery):
        pos = world.get(eid, Position)
        out.append(dto.ThingDTO(
            id=wire.thing(eid), kind="scenery",
            squares=sorted(pos.squares) if pos else [],
            label=prop.kind or "object",
            fence=world.get(eid, Barrier) is not None,
            does=terms.scenery(world, eid, pos.squares) if pos else [],
        ))
    for eid, conj in world.each(Conjuration):
        pos = world.get(eid, Position)
        out.append(dto.ThingDTO(
            id=wire.thing(eid), kind="conjuration",
            squares=sorted(pos.squares) if pos else [],
            label=wire.power(conj.ref),
            does=terms.scenery(world, eid, pos.squares) if pos else [],
        ))
    for eid, bar in world.each(Barrier):
        # A row's wall is a zone already. With hit points either is an actor. A fence off
        # the scene's map is scenery, above.
        if (world.get(eid, Health) is None and world.need(eid, Ident).ref == "bars:"
                and world.get(eid, Scenery) is None):
            out.append(dto.ThingDTO(
                id=wire.thing(eid), kind="gate", squares=sorted(bar.squares),
                label=wire.labels.get(wire.thing(eid), "gate"), does=session.bars))
    return out


def actor_dto(session: Session, eid: int) -> dto.ActorDTO:
    world, wire = session.world, session.wire
    health = world.need(eid, Health)
    pos = world.need(eid, Position)
    stats = world.get(eid, Stats)
    side = world.get(eid, Side)
    conds = world.get(eid, Conditions)
    res = world.get(eid, Defences)
    ident = world.need(eid, Ident)

    return dto.ActorDTO(
        id=wire.id(eid) or str(eid),
        label=wire.label(eid),
        calling=wire.callings.get(wire.id(eid) or "", ""),
        does=(session.bars if eid in wire.built else []) + _early(session, eid),
        side="pc" if side and side.team is Team.PC else "npc",
        apart=world.get(eid, Apart) is not None and side is not None
        and side.team is Team.NEUTRAL,
        square=pos.square,
        squares=sorted(pos.squares),
        up=pos.height,
        rides=next((on for mount in world.relations.sources(Relation.RIDDEN_BY, eid)
                    if (on := wire.id(mount)) is not None
                    and pos.squares & world.need(mount, Position).squares), None),
        hp=health.hp,
        hp_max=health.max_hp,
        temp_hp=health.temp,
        surges=health.surges,
        # **`max_surges`, not `surges` twice.** Both read the same field, so the pair
        # could never disagree and the page's "Surges 3 / 3" was full for the whole of
        # every fight however many had been spent. `Health.max_surges` is the right
        # source and has been there all along -- it exists precisely because "`surges`
        # is spent down during the day".
        #
        # It matters more than a cosmetic: surges are what #267 says a fight costs, so
        # a recording taken off this DTO could not show the one quantity the attrition
        # metric is made of.
        surges_max=health.max_surges,
        bloodied=health.bloodied,
        bloodied_value=health.max_hp // 2,
        dead=not alive(world, eid),
        ac=defence(world, eid, Defense.AC),
        fort=defence(world, eid, Defense.FORT),
        ref=defence(world, eid, Defense.REF),
        will=defence(world, eid, Defense.WILL),
        conditions=[c.value for c in (conds.active if conds else [])],
        effects=_effects(session, eid),
        traits=_traits(session, eid),
        is_current=eid == session.current,
        level=stats.level if stats else 1,
        role=_monster_field(ident.ref, "role"),
        rank=rank_of(ident.ref),
        size=pos.size.value,
        # On a horse, the horse's. #2598.
        speed=_speed(world, legs(world, eid) or eid),
        ways=_ways(world, legs(world, eid) or eid),
        initiative_mod=(init.bonus if (init := world.get(eid, Initiative)) else 0),
        senses=_monster_field(ident.ref, "senses"),
        mtype=_monster_field(ident.ref, "kind"),
        origin=_monster_field(ident.ref, "origin"),
        resist=_damage_line(res.resist if res else {}),
        vulnerable=_damage_line(res.vulnerable if res else {}),
        immune=", ".join(sorted(d.value for d in res.immune)) if res and res.immune else None,
        threat=_threat(session, eid),
        subtypes=None,
        mini=mini(world, eid),
        looks=sheet.looks if (sheet := session.saved.get(eid)) else None,
    )


def _armed_trait(effect) -> bool:  # noqa: ANN001
    """Is this "how the creature works" rather than "what has happened to it"?

    `Encounter._arm_traits` runs every `action=NONE` row at the top of a
    fight -- a rogue's extra damage, a fighter's answer to being ignored --
    and each holds a live subscription, so each is a real `Effect`. None of
    them carries a condition, a modifier, a relation or ongoing damage,
    because there is nothing to *describe*: the row is simply watching.

    On the card they came out as `- until end of fight`, a dash where a
    description goes, and they drove the amber warning dots under the
    initiative chip -- so every fighter opened a fight already looking
    afflicted. A player cannot tell one from a save-ends stun, and the
    difference is the whole of what the list is for.

    Identified by shape rather than by a flag: the creature is its own
    source and the effect says nothing. Both halves are needed -- a power
    a creature uses on itself is also its own source, but it describes
    something.
    """
    return (
        effect.owner == effect.source
        and not effect.conditions
        and not effect.mods
        and not effect.relations
        and not effect.ongoing
    )


#: What a bonus is to, in words. One with no line here is how a rule is wired up inside,
#: not something to read: the row that gave it is named instead.
_BONUS_TO = {
    "attack": "to hit", "damage": "damage", "ac": "to Armor", "fort": "to Fortitude",
    "ref": "to Reflex", "will": "to Will", "save": "to saving throws", "speed": "speed",
    "reach": "reach", "range": "range", "skill": "to skill checks", "escape": "to escape",
    "surge_value": "hit points from each healing surge", "resist": "resistance",
    "temp_hp": "temporary hit points", "concealment": "cover from sight",
}
#: The same, for what somebody simply has.
_HAS = {"darkvision": "sees in the dark", "unflankable": "cannot be flanked",
        "ignore_cover": "ignores cover", "ignore_concealment": "ignores concealment"}
_TIES = {Relation.GRANTS_CA_TO: "gives combat advantage to"}


#: A condition whose own word reads wrong in a sentence.
_READS = {"removed": "off the board"}
#: Those that don't follow "is", as they come and as they go.
_STATES = {
    "cannot shift": ("cannot shift", "can shift again"),
    "only one action": ("gets only one action", "gets all its actions again"),
    "shaped": ("changes shape", "is back in its own shape"),
    "surrendered": ("surrenders", "fights again"),
}


#: How the engine's own notes open: whoever it is about by number, and what they do.
_DOER = re.compile(r"^(\d+) (?=(?:sheds|takes|picks|spends|lets|fail(?:s|ed)|stops|regains|gains"
                   r"|prepares|draws|stows|drops|calls|carries|is|descends|catches|placed"
                   r"|stands|cannot|stays) )|^(\d+) (?=stands$)")


#: Notes that name two. An attack an interrupt has made impossible, #2694, and a body burned
#: so that it stays down, #2690.
_BETWEEN = re.compile(r"^(\d+)('s attack on | burns the body of )(\d+)")


def _noted(session: Session, text: str) -> str:
    """A note of the engine's, with a name where it has a number."""
    if two := _BETWEEN.match(text):
        return (f"{_name(session, int(two[1]))}{two[2]}{_name(session, int(two[3]))}"
                f"{text[two.end():]}")
    who = _DOER.match(text)
    if who is None:
        return session.wire.in_text(text)
    return (f"{_name(session, int(who[1] or who[2]))} "
            f"{session.wire.in_text(text[who.end():])}")


def _state(word: str, *, over: bool = False) -> str:
    """What to say of whoever a condition comes on, or leaves."""
    if word in _STATES:
        return _STATES[word][over]
    return f"is {'no longer ' if over else ''}{_READS.get(word, word)}"


def _bonus(mod: Mod) -> str:
    value, what = mod.value, mod.what
    if what in _HAS:
        return _HAS[what]
    if what.startswith(("immune to ", "ignore resist ")):
        return what.replace("ignore resist", "ignores resistance to")
    to = f"to {what[6:].capitalize()}" if what.startswith("skill:") else _BONUS_TO.get(what, "")
    if not to:
        return ""
    if mod.roll is not None and not mod.dice:
        # A number read afresh at each roll. What it is now says nothing of the next.
        return f"a changing bonus {to if to.startswith('to ') else f'to {to}'}"
    rolled = "".join(d if d[:1] in "+-" else f"+{d}" for d in mod.dice)
    much = f"{rolled}{value:+d}" if rolled and value else rolled or f"{value:+d}"
    if what == "damage" and mod.dtype:
        to = f"{' and '.join(t.value for t in mod.dtype)} damage"
    # Most of these count only for some blows, and which is in the row's own code.
    return f"{much} {to}{', at times' if rolled and mod.when is not None else ''}"


def _row_of(effect) -> str:  # noqa: ANN001
    """The row an effect comes from: "p164 slowed", or "zone p164" for what holds a zone."""
    return next(iter(effect.label.removeprefix("zone ").split()), "")


def condition_dto(session: Session, effect) -> dto.ConditionDTO:  # noqa: ANN001
    wire = session.wire
    bits = [_READS.get(c.value, c.value) for c in effect.conditions]
    if effect.ongoing:
        bits.append(f"ongoing {effect.ongoing[0]} {effect.ongoing[1].value}")
    bits += [said for _eid, mod in effect.mods if (said := _bonus(mod))]
    ties: dict[Relation, list[str]] = {}
    for kind, source, target in effect.relations:
        # Some ties run from whoever bears it and some to them. Name the other one.
        other = target if source == effect.owner else source
        ties.setdefault(kind, []).append(_name(session, other))
    for kind, names in ties.items():
        whom = ", ".join(dict.fromkeys(names)) if len(names) < 4 else f"{len(names)} others"
        bits.append(f"{_TIES.get(kind) or kind.value.replace('_', ' ')} {whom}")
    if effect.sustain_cost is not None:
        # Said plainly, because the rule here is not the printed one: this
        # keeps itself going unless the action it names goes elsewhere.
        bits.append(f"holds unless you spend your {effect.sustain_cost.value}")
    label = _row_of(effect)
    by = wire.power(label) if label else ""
    if wire.show_names and by == label and get(label) is not None:
        by = ""  # a class's own rule with no printed name
    return dto.ConditionDTO(
        name=by,
        text=", ".join(dict.fromkeys(bits)) or by or "something is at work here",
        duration=_duration_text(session, effect),
        source=wire.id(effect.source),
        ongoing=effect.ongoing[0] if effect.ongoing else 0,
        ongoing_type=effect.ongoing[1].value if effect.ongoing else None,
        save_ends=effect.when is When.SAVE_ENDS,
    )


def _effects(session: Session, eid: int) -> list[dto.ConditionDTO]:
    """What is on a creature. One rule that gives three bonuses is one line."""
    out: list[dto.ConditionDTO] = []
    for effect in (*session.world.effects.of(eid), *session.world.effects.sustaining(eid)):
        if _armed_trait(effect):
            continue
        new = condition_dto(session, effect)
        same = next((o for o in out if new.name and not (o.ongoing or new.ongoing)
                     and (o.name, o.duration, o.source) == (new.name, new.duration, new.source)),
                    None)
        if same is None:
            out.append(new)
        elif new.text != new.name and new.text not in same.text:
            same.text = new.text if same.text == same.name else f"{same.text}, {new.text}"
    return out


def _duration_text(session: Session, effect) -> str:  # noqa: ANN001
    """Say whose clock it is on, not just what kind of clock it is.

    Falls back to the duration's own words rather than raising. This was a
    bare dict lookup and `When.EOT` was missing from it, so the first row
    in the tree to use that duration took down the whole render -- a
    `KeyError` out of `state`, which is every card, every token and the
    initiative strip, not just the one effect. A duration nobody has
    phrased yet should read a little flatly, not blank the screen.
    """
    # **The possessive comes from the localisation, not from `+ "'s"`.** A name
    # ending in s or z takes a bare apostrophe and 8% of them do, so building it
    # here was wrong once in twelve on the line a player reads most often. #350.
    who = _whose(session, effect.clock)
    return {
        When.EOT: f"end of {who} turn",
        When.EOYT: f"end of {who} turn",
        When.EONT: f"end of {who} next turn",
        When.EOTAN: f"end of {who} turn after next",
        When.SONT: f"start of {who} next turn",
        When.EOTNT: f"end of {who} next turn",
        When.SOTNT: f"start of {who} next turn",
        When.SAVE_ENDS: "save ends",
        When.ENCOUNTER: "end of the fight",
        When.STANCE: "stance",
        When.SUSTAIN: "while sustained",
        When.INSTANT: "instant",
    }.get(effect.when, effect.when.value)


def _damage_line(values: dict) -> str | None:
    # "Resist 10 all" is held as every kind there is. What is above that for one is told too.
    every = min(values.values()) if set(values) == set(DamageType) else 0
    said = [f"{every} all"] if every else []
    return ", ".join([*said, *(f"{n} {d.value}" for d, n in sorted(values.items())
                               if n != every)]) or None


def _monster_field(ref: str, column: str) -> str | None:
    if not ref.startswith("m"):
        return None
    from combat_engine.content.loader import load

    try:
        return load(ref).row.get(column) or None
    except KeyError:
        return None


def _threat(session: Session, eid: int) -> float:
    """How dangerous this creature is, as a share of the **other side's** health.

    Deliberately the scorer's kind of number rather than raw damage: a flat
    figure quietly changes meaning as the party levels, and two creatures on one
    board are being compared here.

    **This promised that and returned a hit probability.** It computed
    `max(hit_chance)` over the creature's rows -- a number between 0 and 1 with
    nothing to do with hit points -- so a solo with one inaccurate, devastating
    attack reported *lower* threat than a minion that hits often, and the
    comparison inverted exactly where it mattered. #262.

    `policy.threat.threat` computes the figure this docstring always described --
    best case over three rounds, over the opposing side's pool -- so it is called
    rather than written again. An `api` -> `policy` import, which the seam allows:
    nothing imports `api` in Python at all.

    **Whose health is the other side's, not "one character's"**, which is what
    the old wording said and `#262` asks to be settled. Said on `CreatureDTO`
    too, because a consumer cannot tell a share of a pool from a probability by
    looking at it -- both are small floats.
    """
    from combat_engine.policy.threat import threat as danger

    return round(danger(session.world, eid), 3)


# --------------------------------------------------------------------------
# Options and the roster
# --------------------------------------------------------------------------


def option_dto(session: Session, index: int, action: Action) -> dto.OptionDTO:
    world = session.world
    actor = session.current
    p = get(action.ref) if action.ref else None

    affected: list = []
    if p is not None and p.reach.kind in ("close_burst", "close_blast", "area_burst"):
        # **`source` as well as `origin`, or the page draws the wrong
        # squares.** `#1129`. `origin` is where a power is *aimed* and
        # `source` is where it comes *out of*; for a terrain power those
        # differ, and `area_of` builds the shape from `source`. Without it
        # the page fanned a blast out of the character while the engine
        # resolved it out of the feature on the floor -- the player saw the
        # attack in one place and the damage land in another.
        #
        # `action.source` is empty for every ordinary power, and empty
        # means the actor, so this is a no-op on all of them. `#1127`
        # threaded the field; this is the one render site that has an
        # `Action` in scope to read it from.
        affected = sorted(
            area_of(world, actor, p, action.origin,
                    source=action.source or None)
        )

    way, doing = _way(session, action, p, actor)
    return dto.OptionDTO(
        index=index,
        kind=action.kind,
        label=_option_label(session, action, p, actor),
        cost=action.cost.value,
        text=_takes(session, action, actor) if actor else "",
        targets=_aimed_at(session, action),
        **_choice(session, action),
        dest=action.dest,
        side=action.side,
        origin=action.origin,
        weapon=_weapon_word(session, actor, action.weapon) if action.weapon and actor else "",
        way=way,
        doing=doing,
        affected=affected,
        path=list(action.path),
        forecast=_forecast(session, action, p),
        notes=_notes(session, action, p),
        pays=_pays(session, action).value,
        affordable=session.encounter.can_spend(actor, action.cost) if actor else False,
        cost_note=_cost_note(session, action),
        score=round(session.policy.score(world, session.encounter, actor, action), 2)
        if actor
        else 0.0,
    )


def _takes(session: Session, action: Action, actor: int) -> str:
    """Getting up and getting free: the action it takes, which a foe can make dearer, and
    the roll, which can fail with the action gone. #2737."""
    from combat_engine.engine.escape import fastened, grabbed

    world, roll, dc = session.world, "", 0
    if action.kind == "stand":
        mods = world.get(actor, Mods)
        dc = mods.total("stand_dc", {}) if mods is not None else 0
        roll = "Strength" if dc > 0 else ""
    elif action.kind == "escape":
        roll = "the better of Acrobatics and Athletics"
        hold = None if grabbed(world, actor) else fastened(world, actor)
        dc = hold.escape_dc if hold is not None else 0
    else:
        return ""
    said = f"Takes your {_pays(session, action).value} action"
    return said + (f". Roll {roll}{f' against DC {dc}' if dc else ''}. "
                   "A failed try still uses the action" if roll else "")


def _notes(session: Session, action: Action, p) -> list[str]:  # noqa: ANN001
    """What the option costs beyond its action, in words.

    Right now that is one thing: a ranged or area power used with somebody
    adjacent hands them a free attack, and a player who cannot see that
    coming will take it every time.
    """
    from combat_engine.engine.query import adjacent, alive, can_answer

    world, actor = session.world, session.current
    if p is None or actor is None:
        return []
    # Of the half this option uses: a stab does not provoke and a throw does. #2338. And of
    # each foe: some cannot strike back now, and some rows give them no opening. #2361.
    close = [
        e
        for e in world.entities
        if e != actor
        and alive(world, e)
        and adjacent(world, actor, e)
        and _not_a_pc(world, e)
        and can_answer(world, e)
        and leaves_an_opening(world, actor, p, action.branch, action.augment, e)
    ]
    if not close:
        return []
    who = ", ".join(session.wire.label(e) for e in close)
    return [f"provokes an opportunity attack from {who}"]


def two_ways(world: World, actor: int, p) -> bool:  # noqa: ANN001
    """Whether this can be used up close and from afar, by this creature."""
    kinds = {reach_of(world, actor, p, b).kind for b in p.branches}
    return {"melee", "ranged"} <= kinds


def _way(session: Session, action: Action, p, actor: int | None) -> tuple[str, str]:  # noqa: ANN001
    """How an attack on somebody is made, as one word and as a button says it. #2338."""
    from combat_engine.engine.components import Gear
    from combat_engine.engine.types import Keyword

    if p is None or actor is None or action.kind != "power" or not p.is_attack_at(action.augment):
        return "", ""
    kind = reach_of(session.world, actor, p, action.branch, action.augment).kind
    if kind not in ("melee", "ranged"):
        return "", ""
    gear = session.world.get(actor, Gear)
    arm = None
    if gear is not None and Keyword.WEAPON in p.keywords:
        arm = next((w for w in gear.weapons if w.ref == action.weapon), None) or (
            gear.main if kind == "melee" else gear.aimed)
    if arm is None:
        return kind, "from up close" if kind == "melee" else "from afar"
    word = _weapon_word(session, actor, arm.ref)
    if kind == "melee":
        return kind, f"{'stab' if arm.group in ('light blade', 'spear') else 'hit'} with the {word}"
    return ("shoot", f"shoot the {word}") if arm.ranged else ("throw", f"throw the {word}")


def _weapon_word(session: Session, actor: int, ref: str) -> str:
    """What to call the weapon this option takes up.

    `Weapon.slug` is the printed word and it is mechanics -- thirty weapon
    names are in `sanitise.RULES_TERMS` and none is in `names.json` -- so it is
    the right thing to show and the only place it lives now that `ref` is the
    compendium id (#339).

    `Gear.weapons` is everything the creature has and `held` is the subset not
    in `stowed`, so this asks the whole list: the point of the option is that
    the weapon is **not** in hand yet.

    Falls back to the ref, which is honest if unlovely, rather than un-slugging
    it and inventing a word -- which is what the line before this one did.
    """
    from combat_engine.engine.components import Gear

    gear = session.world.get(actor, Gear)
    if gear is not None:
        for weapon in gear.weapons:
            if weapon.ref == ref and weapon.slug:
                return weapon.slug.replace("-", " ")
    return ref


def row_label(session: Session, actor: int, ref: str) -> str:
    """What this row is called, with a magic item named after the base it is on.

    Camille's rule on #346: an enchanted weapon should say what *kind* of
    weapon it is, whether or not it is currently in hand. The pairing that
    makes it answerable is `Weapon.item` -- `equipment._onto_weapon` writes
    the item's ref onto the weapon it was laid on -- so the base type is known
    from the creature's gear and does not depend on what it happens to be
    holding.

    **That pairing is the only thing that can answer it.** `item.base` is a
    *restriction* and not a type: 8 of the 15 read `["any melee"]`, so there
    is no base to name without knowing which weapon the item went onto.

    `Gear.weapons` rather than `held`, deliberately and for `_weapon_word`'s
    reason: a stowed weapon is still a weapon this creature owns, and the
    whole point of the rule is that the display does not change when it is
    put away.
    """
    from combat_engine.api.wire import item_of
    from combat_engine.engine.components import Gear

    owner = item_of(ref)
    if not owner:
        return session.wire.power(ref)
    gear = session.world.get(actor, Gear)
    slug = ""
    if gear is not None:
        for weapon in gear.weapons:
            if weapon.item == owner and weapon.slug:
                slug = weapon.slug.replace("-", " ")
                break
        if not slug:
            slug = _worn_base(owner, gear)
    return session.wire.item(ref, slug=slug)


@lru_cache(maxsize=1)
def _item_categories() -> dict[str, str]:
    """Every item's category, which is what says *which* base to substitute.

    Read once. `category` is one of the gated, sayable columns -- the
    vocabulary is `Weapon`, `Armor`, `Arms`, `Implement` and the rest, none
    of which is a printed name.
    """
    from combat_engine.db import game

    return {row["ref"]: row["category"] or ""
            for row in game().execute("SELECT ref, category FROM item")}


def _worn_base(owner: str, gear: Any) -> str:
    """The armour or shield this item is laid on, as a display word.

    **No pairing needed, and that is the difference from the weapon half.**
    `equipment._onto_weapon` writes the item's ref onto `Weapon.item`
    because a character holds several weapons and the clause is about one of
    them. A character wears **one** suit of armour and carries **one**
    shield, so `Gear.armour` and `Gear.shield` already name the base
    unambiguously -- there is nothing to pair.

    Checked rather than assumed: over four dealt parties, every one of 16
    characters holding an `Armor` item held exactly **one**, so there is no
    case where two armour enchantments would both claim the worn suit.

    The word comes from `combat_engine.armour` and not from `Gear.armour`
    directly, because the field is not the printed word -- every reader in
    the tree says `chain` and the page prints `Chainmail`. #346, #452.
    """
    from combat_engine.armour import ARMOUR_WORD, SHIELD_WORD

    category = _item_categories().get(owner, "")
    if category == "Armor":
        return ARMOUR_WORD.get(getattr(gear, "armour", ""), "")
    if category == "Arms":
        return SHIELD_WORD.get(int(getattr(gear, "shield", 0) or 0), "")
    return ""


#: The buttons whose kind is not already the words for it.
_KIND_WORDS = {
    "stand": "stand up",
    "end": "end turn",
    "cow": "frighten a foe into giving up",
    "aid_attack": "aid an ally's attack",
    "aid_defence": "aid an ally's defence",
    "diversion": "create a diversion",
    "ready": "ready an action",
    "search": "search the area",
    "shield_off": "take off your shield",
    "shield_on": "put on your shield",
    "use_second_wind": "help an ally use their second wind",
    "burn_body": "burn the body for good",
}


def _odds(session: Session, actor: int, action: Action) -> str:
    from combat_engine.engine.actions import door_odds

    return f"{door_odds(session.world, actor, action):.0%}"


def _ending(session: Session, action: Action, actor: int) -> str:
    """Which effect is ended or kept up, and on whom where that is somebody else."""
    effect = session.world.effects.live.get(action.subject or -1)
    if effect is None:
        return ""
    # `Cast.dismissable` names its hold so: a creature its caster may send away. #2567.
    if action.kind == "drop" and effect.label.endswith(" dismiss"):
        return f"send away {session.wire.label(effect.owner)}"
    known = condition_dto(session, effect)
    does = ("keep up" if action.kind == "sustain"
            else "try to shake off" if effect.drop_check is not None else "end")
    said = f"{does} {known.name or known.text}"
    borne = session.wire.id(effect.owner)
    if effect.owner != actor and borne:
        said += f" on {_name(session, effect.owner)}"
    # The page takes two choices with the same words for one, so a second effect of the same
    # row says where its zone lies, or what it does.
    cost = "sustain_cost" if action.kind == "sustain" else "drop_cost"
    if any(e.id != effect.id and _row_of(e) == _row_of(effect) and e.source == effect.source
           and getattr(e, cost) is not None
           and (e.owner == effect.owner or not (borne or session.wire.id(e.owner)))
           for e in session.world.effects.live.values()):
        zone = session.world.get(effect.owner, Zone)
        if zone is not None and zone.squares:
            said += f" at {sorted(zone.squares)[len(zone.squares) // 2]}"
        elif known.name and known.text != known.name:
            said += f": {known.text}"
    return said


def _option_label(session: Session, action: Action, p, actor: int = 0) -> str:  # noqa: ANN001
    """What this option says on its button.

    An area power gets one option per square it may be centred on, and they
    are genuinely different choices -- so the label has to say which. Without
    the origin, a burst with thirty placements is thirty buttons reading the
    same words, and a player cannot tell them apart or see that the list is
    ordered by what each one catches.
    """
    to = tuple(action.dest or ())
    wire = session.wire
    if action.kind == "power":
        name = wire.power(action.ref)
        way, doing = _way(session, action, p, actor)
        # Said where it could have been done another way, or is not what one would think.
        if doing and (action.weapon or way == "throw" or two_ways(session.world, actor, p)):
            name += f", {doing}"
        elif action.weapon:
            name += f", with the {_weapon_word(session, actor, action.weapon)}"
        # Otherwise two options on one target read the same and cost differently.
        if action.augment:
            name += f" (+{action.augment} power point{'s' if action.augment > 1 else ''})"
        who = ", ".join(_name(session, t) for t in action.targets)
        if found := picking.choice(session.world, actor, action):
            who = f"up to {found.most} of {len(found.pool)}"
        if action.origin is not None:
            spot = f"at {tuple(action.origin)}"
            return f"{name} {spot} -> {who}" if who else f"{name} {spot}"
        return f"{name} -> {who}" if who else name
    if action.kind == "move":
        return f"move to {to}"
    if action.kind == "door":
        return f"{action.ref} the door"
    if action.kind == "force_door":
        return f"force the door (Strength, {_odds(session, actor, action)})"
    if action.kind == "open_lock" and action.dest and session.world.grid.door_at(action.dest):
        return f"pick the lock (Thievery, {_odds(session, actor, action)})"
    if action.kind == "shift":
        return f"shift to {to}"
    if action.kind == "instinctive" and action.subject is not None:
        return f"{wire.label(action.subject)} acts on instinct"
    if action.kind == "command" and action.subject is not None:
        who = ", ".join(_name(session, t) for t in action.targets)
        mine = wire.label(action.subject)
        return f"command {mine} to attack {who}" if who else f"command {mine}"
    if action.kind == "run":
        return f"run to {to}"
    if action.kind == "jump":
        return f"jump to {to}"
    if action.kind == "climb":
        return f"climb to {to}"
    if action.kind == "drag":
        return f"drag {_name(session, action.targets[0])} along to {to}"
    if action.kind == "wield":
        # **Which weapon.** Every swap read "wield", so three of them on a
        # ranger's card were the same word three times.
        #
        # **From the weapon's `slug`, not from un-slugging the ref.** This read
        # `action.ref.removeprefix('w:').replace('-', ' ')` under a comment
        # saying "there is no name to look up and no name to leak -- the ref is
        # the word already", which was the admission that the ref *was* the
        # printed name: this built a player-facing label out of an identifier,
        # around `wire`, so `CE_NAMES=off` served the name here too. #342's
        # shape in a second place.
        #
        # It is also what #339 would have broken -- the ref is `w3611` now, so
        # this printed "take up w3611" until it asked the right field.
        return f"take up {_weapon_word(session, actor, action.ref)}"
    if action.kind == "let_go":
        return f"drop {_weapon_word(session, actor, action.ref)}"
    if action.kind == "hang_up":
        return f"hang up {session.wire.power(action.ref)}, still lit"
    if action.kind == "sheathe":
        return f"put away {_weapon_word(session, actor, action.ref)}"
    if action.kind == "action_point":
        return f"spend an action point for a {action.ref} action"
    if action.kind in ("drop", "sustain") and (said := _ending(session, action, actor)):
        return said
    # A kind nobody has worded yet still loses its underscores.
    return _KIND_WORDS.get(action.kind, action.kind.replace("_", " "))


def _pays(session: Session, action: Action) -> ActionType:
    """Which action slot this really costs.

    A move made with the move action already gone is paid out of the standard
    action. The page offered it as free and the server charged the attack,
    until that was said on the wire.
    """
    from combat_engine.engine.types import DOWNGRADES

    actor = session.current
    budget = session.world.get(actor, Budget) if actor else None
    if budget is None or action.cost not in DOWNGRADES:
        return action.cost
    for slot in DOWNGRADES[action.cost]:
        if getattr(budget, slot.value) > 0:
            return slot
    return action.cost


def _cost_note(session: Session, action: Action) -> str | None:
    paid = _pays(session, action)
    if paid is action.cost:
        return None
    return f"spends your {paid.value} action"


def _forecast(session: Session, action: Action, p) -> dto.ForecastDTO | None:  # noqa: ANN001
    if p is None or p.attack is None or not action.targets:
        return None
    world = session.world
    actor = session.current
    if actor is None:
        return None
    how = "charge" if action.kind == "charge" else ""  # +1 to hit, and more by some rows. #2219
    parts: list[list[Share]] = [[] for _ in action.targets]
    chances = [c for t, into in zip(action.targets, parts, strict=True)
               if (c := p.hit_chance(world, actor, t, action.branch, action.augment,
                                     weapon=action.weapon, how=how, into=into)) is not None]
    if len(chances) != len(action.targets):
        return None
    mean = sum(chances) / len(chances)
    # What the computer's heroes go by: the row tried out on a scratch board, with this
    # weapon, and priced against this target. The chance to hit is in it.
    arm = (action.weapon, action.branch) if action.weapon or action.branch else None
    keep_up(world)  # or a strike spent since is still counted
    deals = [expected_vs(world, actor, action.ref, t, arm=arm, how=how) for t in action.targets]
    # A blast that catches friends does not count what they take as gain.
    team = world.need(actor, Side).team
    friendly = [(s := world.get(t, Side)) is not None and s.team is team for t in action.targets]
    expected = sum(d for d, f in zip(deals, friendly, strict=True) if not f)
    harm = sum(d for d, f in zip(deals, friendly, strict=True) if f)
    kills = sum(
        1
        for t, c, d, f in zip(action.targets, chances, deals, friendly, strict=True)
        if not f and c > 0.5 and (h := world.get(t, Health)) and h.hp <= d / c
    )
    return dto.ForecastDTO(
        hit_chance=round(mean, 3),
        expected_damage=round(expected, 1),
        kills_likely=kills,
        summary=f"{mean:.0%} to hit"
                + (f" ({why})" if (why := sums.because(session.wire, parts)) else "")
                + (f", about {expected:.0f} damage on average" if expected >= 0.5 else "")
                + (f", and {harm:.0f} to friends" if harm >= 0.5 else ""),
    )


def _traits(session: Session, eid: int) -> list[dto.PowerDTO]:
    """What is simply true of this creature, as opposed to what it can do.

    A trait is armed when the fight starts and is never chosen, so it has no
    place among the things a player picks -- offering them there put five
    rogue class features in the action list, each showing a raw ref because
    a feature has no printed name to look up. Shown here instead, where the
    card can say "this is how you work".
    """
    from combat_engine.engine.types import ActionType

    known = session.world.get(eid, Powers)
    if known is None:
        return []
    out: list[dto.PowerDTO] = []
    for ref in known.all:
        p = get(ref)
        if p is None or p.action is not ActionType.NONE:
            continue
        printed = session.wire.printed(ref)
        out.append(
            dto.PowerDTO(
                name=row_label(session, eid, ref),
                action=p.action.value,
                cost=p.action.value,
                usage="always on",
                range_text=str(p.reach),
                keywords=[k.value for k in keywords_of(session.world, eid, p)],
                attack_text=None,
                damage=printed.get("damage") or None,
                requirement_text=session.wire.in_text(
                    printed.get("requirement") or p.requires_text or ""
                ) or None,
                # **Through `in_text`, like `requirement_text` above.** A
                # printed Trigger carries refs and names alike, and
                # `CE_NAMES=off` must serve refs -- `api/CLAUDE.md`
                # records that a trap label was added this way and *"only
                # the check caught that it needed testing both ways"*.
                # `#1715`.
                trigger_text=session.wire.in_text(
                    printed.get("trigger") or "") or None,
                hit_text=printed.get("hit") or None,
                miss_text=None,
                effect_text=printed.get("effect") or None,
                targets=session.wire.in_text(str(p.target)),
                available=False,
                reason=None,
                squares=[],
                footprints={},
                aimed=[],
                option_index=None,
                option_indices=[],
                option_label=None,
            )
        )
    return out


def roster(session: Session, options: list[Action]) -> list[dto.PowerDTO]:
    """The acting creature's whole kit, usable or not.

    Everything it carries, with a reason on the ones it cannot use, because
    "the attack you would get by closing two squares" is exactly what a
    player needs to see and the legal-action list cannot show it.
    """
    world = session.world
    actor = session.current
    if actor is None:
        return []
    known = world.get(actor, Powers)
    if known is None:
        return []

    by_ref: dict[str, list[int]] = {}
    for i, action in enumerate(options):
        # A charge carries the ref of the swing it ends with, and is not a way to use it.
        if action.ref and action.kind == "power":
            by_ref.setdefault(action.ref, []).append(i)

    # The same order `session.roster_refs` produces, because the page sends
    # back a position in this list and both ends have to agree on it.
    out: list[dto.PowerDTO] = []
    for ref in session.roster_refs():
        p = get(ref)
        if p is None:
            continue
        ok, why = usable(world, actor, p)
        # Both halves of a two-branch row, unioned. The squares are what the
        # board offers, and a click resolves to the first option that reaches
        # it -- so an adjacent enemy is taken in melee and a distant one at
        # range, which is what a player means by clicking either.
        aims_at = sorted(
            {sq for b in p.branches for sq in _clickable(world, actor, p, b)}
        )
        indices = by_ref.get(ref, [])
        printed = session.wire.printed(ref)
        affordable = session.encounter.can_spend(actor, p.action)
        if not affordable and ok:
            ok, why = False, f"no {p.action.value.replace('_', ' ')} action left"
        elif why == "cannot act":
            why = _stopped(session, actor)
        elif why == "expended":
            why = "already used today" if p.usage is Usage.DAILY else "already used this fight"
        elif why == "cannot be used right now":
            why = _barred(session, actor, ref)
        elif why == "requirement not met" and ref == RANGED:
            why = "needs a ranged or thrown weapon in hand"
        elif ok and p.out_of_combat:
            why = "not for use in a fight"
        elif ok and (p.trigger or p.triggers) and not p.also_chosen:
            why = "waits for its trigger"
        out.append(
            dto.PowerDTO(
                name=row_label(session, actor, ref),
                action=p.action.value,
                cost=p.action.value,
                usage=p.usage.value + (f" {p.recharge}+" if p.recharge else ""),
                range_text=str(p.reach),
                keywords=[k.value for k in keywords_of(world, actor, p)],
                attack_text=printed.get("attack") or (str(p.attack) if p.attack else None),
                damage=printed.get("damage") or None,
                requirement_text=session.wire.in_text(
                    printed.get("requirement") or p.requires_text or ""
                ) or None,
                # **Through `in_text`, like `requirement_text` above.** A
                # printed Trigger carries refs and names alike, and
                # `CE_NAMES=off` must serve refs -- `api/CLAUDE.md`
                # records that a trap label was added this way and *"only
                # the check caught that it needed testing both ways"*.
                # `#1715`.
                trigger_text=session.wire.in_text(
                    printed.get("trigger") or "") or None,
                hit_text=printed.get("hit") or None,
                miss_text=printed.get("miss") or None,
                effect_text=printed.get("effect") or None,
                targets=session.wire.in_text(str(p.target)),
                available=bool(indices),
                # A requirement can name another power by its ref.
                reason=None if indices else session.wire.in_text(why or "cannot be used here"),
                squares=aims_at,
                in_fight=not p.out_of_combat,
                basic=ref in (MELEE, RANGED),
                item=ref.startswith("i"),
                given=bool(part_of(ref)),
                own_doing=_own_doing(p),
                unready=not indices and unmet_requirement(world, actor, p) and _own_doing(p),
                waits=not indices and (
                    (unmet_requirement(world, actor, p) and not _own_doing(p))
                    or (bool(p.trigger or p.triggers) and not p.also_chosen)
                ),
                shows=sorted(
                    {sq for b in p.branches for sq in _shows(world, actor, p, b)}
                ),
                footprints=_footprints(world, actor, p, aims_at),
                aimed=[],
                two_ways=two_ways(world, actor, p),
                option_index=indices[0] if indices else None,
                option_indices=indices,
                option_label=" or ".join(
                    p.label_of(b) for b in p.branches
                ) if len(p.branches) > 1 else None,
                affordable=affordable,
                pays=_pays(session, options[indices[0]]).value if indices else None,
                cost_note=_cost_note(session, options[indices[0]]) if indices else None,
            )
        )
    return out


#: What a hero can bring about on their own turn, as a card's Requirement says it. Told by
#: its words: a row only answers yes or no. What isn't here needs other gear or somebody
#: else's move, and waits in its tray. #2378.
_OWN_DOING = re.compile(
    r"during this turn|\b(beast|guardian) form|spirit companion must be present|be hidden"
    r"|be flanking|be prone|a creature grabbed|(have|in) (cover|concealment|dim light)"
    r"|adjacent to (a creature|an enemy|the same enemy)|squares of at least"
    r"|used your second wind|must be active", re.IGNORECASE)


def _own_doing(p) -> bool:  # noqa: ANN001
    """Can the hero's own turn make this one ready?"""
    asks = _spec_lines(p.ref).get("requirement") or p.requires_text or ""
    return bool(p.requires) and bool(_OWN_DOING.search(asks))


def _clickable(world, actor: int, p, branch: int = 0) -> list:  # noqa: ANN001
    """The squares a player may click to use this power.

    Two different questions wear the same name. For a melee or ranged power
    it is *where a target may be standing* -- the reach. For a burst or a
    blast it is *where the power may be centred*, which for an area burst 1
    within 10 is everywhere within ten and for a blast 3 is the ring two out.

    Handing back the covered area for an area power is why one could not be
    aimed: the page highlighted the squares the burst would fill if cast on
    the caster's own head, and a click anywhere else did nothing.
    """
    if not p.is_attack:
        return []
    if p.reach_of(branch).kind in ("area_burst", "close_blast"):
        return aim_points(world, actor, p)
    return sorted(area_of(world, actor, p, None, branch))


def _shows(world, actor: int, p, branch: int = 0) -> list:  # noqa: ANN001
    """What a power covers, for a row there is nothing to click on.

    **Not `squares`, and that is the whole point.** `squares` carries three
    jobs on the page -- what to light, what a board click will accept, and
    whether the row is offered at all -- so filling it for a row that takes
    no aim invents a clickable square `Session.aim` then refuses, which is
    the dead click #139 existed to remove.

    263 of the 1441 burst and blast rows are not attacks: a channel
    divinity handing every ally resist 5, a burst that buffs. `_clickable`
    returns nothing for them, correctly, and the board drew nothing at all
    -- so a player picking a burst 5 could not see who was caught. The
    squares were computable the whole time; `area_of` has never cared
    whether the row rolls an attack, which is why `option_dto.affected`
    gets this right and the enumerated mode was never broken.
    """
    if p.is_attack:
        return []
    if p.reach_of(branch).kind not in ("close_burst", "close_blast", "area_burst"):
        return []
    return sorted(area_of(world, actor, p, None, branch))


def _footprints(world, actor: int, p, aims_at: list) -> dict[str, list]:  # noqa: ANN001
    """What each aim square would actually catch.

    Only for the two shapes where the square you click is not the square you
    hit. A player placing a blast 3 could see the ring it may be pointed at
    and nothing about what it would cover, so the choice was made blind and
    read afterwards off the log. The shape is a rule, which is why it is
    worked out here and not in the browser.
    """
    if p.reach.kind not in ("area_burst", "close_blast"):
        return {}
    return {f"{x},{y}": sorted(area_of(world, actor, p, (x, y))) for x, y in aims_at}


#: What the page always has a place for: its name, its usual cost, what it does.
_BASICS = {
    "second_wind": ("Second wind", ActionType.STANDARD,
                    "Spend a healing surge to heal, and defend better until your next turn."),
    "total_defence": ("Total defence", ActionType.STANDARD,
                      "+2 to all defences until your next turn."),
    "ready": ("Ready an action", ActionType.STANDARD,
              "Hold an attack for when an enemy moves close."),
    "action_point": ("Action point", ActionType.FREE, "Take one more action this turn."),
    "hide": ("Hide", ActionType.MINOR,
             "Get out of sight of the enemies you have superior cover or total concealment "
             "from. Stealth, against what each of them notices. One that can't see you has to "
             "guess where you are, and you have combat advantage against it."),
}


#: The same, on a board with a door on it. #2300.
_AT_A_DOOR = {
    "door": ("Open or shut a door", ActionType.MINOR,
             "A door beside you that isn't locked, barred or stuck."),
    "force_door": ("Force a door", ActionType.STANDARD,
                   "Push a stuck door open, or break one that is locked or barred. "
                   "Strength."),
    "open_lock": ("Pick a lock", ActionType.STANDARD,
                  "The door still has to be opened after. Thievery."),
}

#: And for whoever has hold of somebody. #2415.
_HOLDING = {
    "drag": ("Drag along", ActionType.STANDARD,
             "Walk up to half your speed and take somebody you hold with you. Strength "
             "against Fortitude: if it fails, nobody moves."),
}

#: Beside a monster that is down and will get up. #2690.
_LYING = {
    "burn_body": ("Burn the body", ActionType.STANDARD,
                  "This one gets up again on its next turn. Burn it and it stays down. "
                  "No roll."),
}


def basics(session: Session, options: list[Action]) -> list[dto.BasicDTO]:
    """The actions that are not powers, with a reason on the ones not offered.

    Whether one is on offer is read off the option list. Only the reason is worked out
    here, since the engine leaves these out without saying why.
    """
    actor = session.current
    if actor is None or not session.awaiting:
        return []
    offered = {o.kind for o in options}
    return [
        dto.BasicDTO(kind=kind, label=label, cost=cost.value, text=text,
                     reason=None if kind in offered else _why_not(session, actor, kind, cost))
        for kind, (label, cost, text) in (
            _BASICS | (_AT_A_DOOR if session.world.grid.doors else {})
            | (_HOLDING if any(alive(session.world, e) for e in session.world.relations.targets(
                Relation.GRABBED_BY, actor)) else {})
            | (_LYING if "burn_body" in offered else {})).items()
    ]


def _why_not(session: Session, actor: int, kind: str, cost: ActionType) -> str:
    from combat_engine.engine.components import ActionPoints
    from combat_engine.engine.query import can_act, no_action_points

    world = session.world
    if not can_act(world, actor):
        return _stopped(session, actor)
    if kind == "second_wind":
        known, health = world.get(actor, Powers), world.get(actor, Health)
        if known is not None and known.times("second-wind"):
            return "already used this fight"
        if health is None or health.surges <= 0:
            return "no healing surges left"
    if kind == "action_point":
        pool = world.get(actor, ActionPoints)
        if pool is None or pool.points <= 0:
            return "no action points left"
        if no_action_points(world, actor):
            return "something stops you from using action points"
        return "already spent one"
    if kind == "hide" and (why := _no_hiding(session, actor)):
        return why
    if kind in _AT_A_DOOR and (why := _no_door(session, actor, kind)):
        return why
    if not session.encounter.can_spend(actor, cost):
        return f"no {cost.value} action left"
    return "not available now"


def _no_hiding(session: Session, actor: int) -> str:
    """Why there is nobody to hide from, or `""` where there is somebody. #2683."""
    from combat_engine.engine.actions import HIDE_CONCEAL, HIDE_COVER, may_hide_from
    from combat_engine.engine.query import enemies, hidden_from
    from combat_engine.engine.resolve import _mods

    world = session.world
    if may_hide_from(world, actor):
        return ""
    if not {e for e in enemies(world, actor) if alive(world, e)} - hidden_from(world, actor):
        return "no enemy can see you now"
    less = any(_mods(world, actor, what, {}) > 0 for what in (HIDE_COVER, HIDE_CONCEAL))
    return ("you need " + ("more" if less else "superior") + " cover or "
            + ("" if less else "total ") + "concealment from an enemy")


def _no_door(session: Session, actor: int, kind: str) -> str:
    """What is wrong with the doors beside somebody, or `""` for nothing."""
    from combat_engine.engine.actions import door_held
    from combat_engine.engine.grid import spread
    from combat_engine.engine.query import squares

    world = session.world
    mine = squares(world, actor)
    near = spread(mine, 1)
    # One on a line is worked by who stands right at it.
    beside = [d for d in world.grid.doors if not d.broken and (
        any(mine & {*pair} for pair in d.sides) if d.sides else near & d.squares)]
    if not beside:
        return "no door beside you"
    door = beside[0]
    if kind == "open_lock":
        return "" if world.grid.lock_on(door) else "it isn't locked"
    if kind == "force_door":
        return "" if door.shut and door_held(world, actor, door) else "it isn't held shut"
    if door.shut and door_held(world, actor, door):
        return "the door is " + (
            "stuck" if door.stuck else "barred" if door.barred else "locked")
    bodies = world.grid.bodies
    if not door.shut and any(
            {*bodies(a)} & {*bodies(b)} for a, b in door.sides or [(s, s) for s in door.squares]):
        return "somebody stands in it"
    return ""


def _stopped(session: Session, actor: int) -> str:
    """Which condition is taking the turn away."""
    from combat_engine.engine.conditions import rules
    from combat_engine.engine.query import active

    words = [c.value for c in active(session.world, actor) if rules(c).cannot_act]
    return f"you are {' and '.join(words)}" if words else "cannot act"


def _barred(session: Session, actor: int, ref: str) -> str:
    """What has taken a power away. For good, or for how long, is not known here."""
    world = session.world
    known = world.get(actor, Powers)
    by = next((e for e in world.effects.of(actor)
               if e.by and e.label == f"{e.by} forbids {ref}"), None)
    if by is None or by.by == ref or (known is not None and ref in known.spent_out):
        return "already used"
    if by.source == actor and by.by.startswith("cf:"):
        return "given up for another class feature"
    if by.source == actor and by.by.startswith("f"):
        return f"given up for {session.wire.power(by.by)}"
    return f"{session.wire.power(by.by)} stops it for now"


def _stuck(session: Session, actor: int) -> str:
    """Which condition keeps somebody where they are, and what to do about lying down."""
    from combat_engine.engine.conditions import rules
    from combat_engine.engine.query import active

    mover = legs(session.world, actor)
    if mover is None:
        return f"{_name(session, actor)} rides, and the mount moves on its own turn"
    if mover != actor and Condition.PRONE in active(session.world, mover):
        return f"{_name(session, mover)} is lying down"
    actor = mover
    now = active(session.world, actor)
    if held := [c.value for c in now if rules(c).cannot_move]:
        return f"{_name(session, actor)} is {' and '.join(held)} and can't move"
    if Condition.PRONE in now:
        return f"{_name(session, actor)} is lying down. Stand up first: see Other moves"
    return ""


def economy(session: Session) -> dto.EconomyDTO:
    actor = session.current
    budget = session.world.get(actor, Budget) if actor else None
    if budget is None:
        return dto.EconomyDTO()
    spent = [
        name
        for name, left in (("standard", budget.standard), ("move", budget.move),
                           ("minor", budget.minor))
        if left <= 0
    ]
    buys = {}
    if budget.standard > 0:
        buys["standard"] = "standard, move or minor"
    if budget.move > 0:
        buys["move"] = "move or minor"
    if budget.minor > 0:
        buys["minor"] = "minor"
    return dto.EconomyDTO(spent=spent, buys=buys, surprise=session.encounter.surprise_round)


def movement(session: Session, options: list[Action]) -> dto.MovementDTO | None:
    """Where the acting creature can walk this turn, and what it costs there.

    `free` and `risky` are inside the creature's **speed** -- this is one move
    action, not two -- and they split by **risk**, not by cost. `risky` is
    the squares whose route provokes an opportunity attack or walks through
    an enemy's zone; `free` is the rest. A square two moves' worth of
    difficult ground away is still green if nothing can hit you on the way,
    which is the question a player is actually asking.

    It used to split by cost, while the page's own legend said "move,
    provokes" -- so the colour meant one thing and the key beside it
    promised another.

    An earlier version had the second list mean "reachable by spending the
    standard action as a second move", which doubled the highlighted range
    and told a player they could walk twice as far as they could.

    Every route comes too. The page draws one when the player points at a
    square, and it must be the same route the move would take -- working it
    out a second time in JavaScript is how the drawn path and the walked
    path come to disagree.

    **Read off the engine's own move, run and shift options** rather than
    worked out again here. This used to call `movement.reachable` a second
    time with its own budget and its own mode, which is the same shape of
    mistake as recomputing the path in JavaScript, and it diverged three
    ways that were each a square the board painted and `walk_to` then
    refused: a prone creature got a full green range while `_movement`
    offered nothing until it stood up; a stance granting "shift 2 squares as
    a move action" was drawn as one square; and running had no list at all.
    Every square here is now a square some option ends on, so a click can
    always be resolved to one.
    """
    world = session.world
    actor = session.current
    if actor is None or session.encounter.finished:
        return None
    if world.get(actor, Budget) is None:
        return None

    free: list = []
    risky: list = []
    run: list = []
    shift: list = []
    paths: dict[str, list] = {}
    warnings: dict[str, str] = {}
    # A walk's route is the one to draw when a square is reachable both ways:
    # a shift carries only its destination, and a run over the same ground is
    # the same line. Ranked so the better route wins whatever order the
    # options arrive in.
    rank = {"move": 3, "run": 2, "shift": 1}
    best: dict[str, int] = {}
    jumps: dict[str, dto.JumpDTO] = {}
    # Whose feet they are: a rider goes by its mount's. #2598.
    mover = legs(world, actor) or actor
    over = leaps(world, mover) if any(a.kind == "jump" for a in options) else {}
    springs = modifier(world, mover, "athletics", purpose="jump") if over else 0
    climbs: dict[str, dto.JumpDTO] = {}
    sides = climb_offers(world, mover) if any(a.kind == "climb" for a in options) else {}
    grips = modifier(world, mover, "athletics", purpose="climb") if sides else 0
    for action in options:
        if action.kind == "jump" and action.dest in over:
            lands = max(0.0, min(1.0, (21 - over[action.dest].dc + springs) / 20))
            why = risk_along(world, mover, list(action.path), leap=over[action.dest].length)
            sure = "Sure to land there" if lands >= 1 else (
                f"{lands:.0%} to land there (Athletics), or it comes down short")
            jumps[f"{action.dest[0]},{action.dest[1]}"] = dto.JumpDTO(
                path=list(action.path), risky=bool(why) or lands < 1,
                says=sure + (f". It {why}" if why else ""))
            continue
        if action.kind == "climb" and action.dest in sides:
            climbs[f"{action.dest[0]},{action.dest[1]}"] = _climb(
                world, mover, sides[action.dest], grips)
            continue
        if action.kind not in rank or action.dest is None:
            continue
        square = tuple(action.dest)
        key = f"{square[0]},{square[1]}"
        path = list(action.path)
        why = risk_along(world, mover, path)
        if best.get(key, 0) < rank[action.kind]:
            best[key] = rank[action.kind]
            paths[key] = path
            if why:
                warnings[key] = why
            else:
                warnings.pop(key, None)
        if action.kind == "shift":
            shift.append(square)
        elif action.kind == "run":
            run.append(square)
        elif why:
            risky.append(square)
        else:
            free.append(square)

    mv = world.get(mover, Movement)
    # Only whoever has rolled this round: asking is not to roll. See `_speed`.
    sank = (mv is not None and _wet(world) and not mv.modes.get("swim")
            and mv.swim_round == world.round and not mv.swim_squares)
    return dto.MovementDTO(
        why_not=(f"{_name(session, mover)} could not swim this round" if sank
                 else _stuck(session, actor)),
        free=sorted(free),
        risky=sorted(risky),
        shift=sorted(shift),
        run=sorted(run),
        jumps=jumps,
        climbs=climbs,
        paths=paths,
        warnings=warnings,
    )


def _climb(world: World, actor: int, offer: Climb, grips: int) -> dto.JumpDTO:
    """One climb, its chance, and what a bad roll does. #2200."""
    does = max(0.0, min(1.0, (21 - offer.dc + grips) / 20))
    up = world.grid.floor(offer.to) >= world.need(actor, Position).height
    # Five short is a fall, but only for one who hangs on the side already.
    held = world.need(actor, Movement).scaling is not None
    said = "Sure to climb" if does >= 1 else f"{does:.0%} to climb"
    said += f" {5 * offer.far} feet {'up' if up else 'down'}"
    if does < 1:
        said += f" (Athletics DC {offer.dc}). " + (
            "If it fails by 5, you fall" if held else "If it fails, you stay at the foot")
    if offer.far < offer.left:
        said += f". {5 * (offer.left - offer.far)} feet are left after that"
    why = risk_along(world, actor, list(offer.path))
    return dto.JumpDTO(path=[*offer.path, offer.to], risky=bool(why) or does < 1,
                       says=said + (f". It {why}" if why else ""))


def _triggered(session: Session, q: Any) -> str:
    """What would be used, why now, and who it is about. The card's own words name nobody,
    and a strike is easily thrown away on a foe with one hit point left."""
    ref = next((str(o).partition("#")[0] for o in q.options if o), "")
    # Two triggers may share one printed line, and it is said once.
    row = get(ref)
    texts = list(dict.fromkeys(t.text for t in row.triggers if t.text)) if row else []
    why = session.wire.in_text(", ".join(texts) or q.prompt)
    said = f"Use {session.wire.power(ref)}? {why[:1].upper()}{why[1:]}"
    world = session.world
    now = world.bus.log[-1] if world.bus.log else None
    who = next((e for name in ("target", "attacker", "provoker", "source", "actor")
                if (e := getattr(now, name, None)) is not None and e != q.chooser
                and world.get(e, Health) is not None), None)
    if who is None:
        return said
    left = max(0, world.need(who, Health).hp)
    return f"{said}: {_name(session, who)}, {left} hit point{'' if left == 1 else 's'} left"


def _in_use(world: World) -> PowerUsed | None:
    """The power being used right now: the last one begun that is not over."""
    over: dict[tuple[int, str], int] = {}
    for e in reversed(world.bus.log):
        if isinstance(e, PowerResolved):
            over[e.actor, e.power] = over.get((e.actor, e.power), 0) + 1
        elif isinstance(e, PowerUsed):
            if not over.get((e.actor, e.power)):
                return e
            over[e.actor, e.power] -= 1
    return None


def _surge(session: Session, who: int) -> str:
    """Who heals this hero, what a surge is worth, and how many are left. #2286."""
    world, health = session.world, session.world.need(who, Health)
    use = _in_use(world)
    by = "" if use is None else (
        f" It is for {session.wire.power(use.power)}." if use.actor == who
        else f" {_name(session, use.actor)} uses {session.wire.power(use.power)}.")
    worth = surge_value(world, who)
    left = f", and {health.surges} surge{'' if health.surges == 1 else 's'} left" if (
        health.surges > 0) else ""
    return (f"Spend a healing surge?{by} {_name(session, who)} has {max(0, health.hp)} of "
            f"{health.max_hp} hit points{left}. A surge is worth {worth}.")


#: The word of a question that stands for a creature, the plainest first.
_IT = (re.compile(r"\bthe target\b"), re.compile(r"\b(it|them)\b"), re.compile(r"\bits\b"))


def _named(session: Session, asks: str, about: int) -> str:
    """The question with the creature's name for its first "it". #2264."""
    found = next(((word, m) for word in _IT if (m := word.search(asks))), None)
    if found is None:
        return f"{_name(session, about)}: {asks}"
    name = session.wire.possessive(about) if found[0] is _IT[-1] else _name(session, about)
    # "Slide Goblin 1 1 square" is hard to read.
    after = re.sub(r"^ (?=\d)", " by ", asks[found[1].end():])
    return asks[:found[1].start()] + name + after


def _asks(session: Session, q: Any) -> str:
    """The question in words. Which weapon is asked with only the power's ref. #2160."""
    if q.kind == "weapon":
        return f"Which weapon for {session.wire.power(q.prompt)}?"
    if q.kind == "trigger":
        return _triggered(session, q)
    if q.kind == "may" and q.prompt == "mark it":
        # Asked as the roll lands, so the last one this hero made is the one it is about.
        foe = session.world.about if session.world.about is not None else next(
            (e.target for e in reversed(session.world.bus.log)
             if isinstance(e, AttackRolled) and e.attacker == q.chooser), None)
        if foe is not None:
            return (f"Mark {_name(session, foe)}? It is then worse at hitting anybody but"
                    f" {_name(session, q.chooser)}.")
    if q.kind == "may" and q.prompt in ("spend a healing surge", "spend a surge"):
        return _surge(session, q.chooser)
    said = session.wire.in_text(q.prompt)
    if q.kind == "may" and session.world.about is not None:
        said = _named(session, said, session.world.about)
    # "spend a healing surge" alone reads as an order.
    asks = q.kind == "may" or said.lower().startswith(("who ", "which ", "what ", "where "))
    ends = "?" if asks and said[-1:] not in "?.!" else ""
    return said[:1].upper() + said[1:] + ends


def _strikes(session: Session, hits: tuple[int, ...]) -> str:
    """Whom a thing in the room would strike, friends first. #2165."""
    sides: dict[bool, list[str]] = {True: [], False: []}
    for eid in hits:
        side = session.world.get(eid, Side)
        sides[side is not None and side.team is Team.PC].append(_name(session, eid))
    said = [f"{who}: {', '.join(names)}" for who, names in (
        ("your friends", sides[True]), ("foes", sides[False])) if names]
    return f". It strikes {'; '.join(said)}" if said else ""


def one_thing(ways: list[Way]) -> bool:
    """Whether these are one thing to do, by different skills."""
    return len(ways) > 1 and len({way.what for way in ways}) == 1 and all(w.skill for w in ways)


def _answer(session: Session, option: object) -> str:
    """An answer in words. A blank one is how the engine writes no to a reaction."""
    if option == "":
        return "No"
    if isinstance(option, bool):
        return "Yes" if option else "No"
    if isinstance(option, Way):
        roll = f", {option.skill.capitalize()}" if option.skill else ""
        chance = round(option.odds * 100)
        odds = "" if not option.skill else (
            f", works {chance} times in 100" if chance else ", too hard: it almost never works")
        q = session.gate.question
        if q is not None and one_thing([w for w in q.options if isinstance(w, Way)]):
            cost = "" if option.action == "free" else f", {option.action} action"
            return f"{option.skill.capitalize()}{cost}{odds}{_strikes(session, option.hits)}"
        what = option.what[:1].upper() + option.what[1:]
        return f"{what} ({option.action} action{roll}{odds}){_strikes(session, option.hits)}"
    said = str(option)
    # `p1#2` is `p1` as a feat of the hero's has changed it.
    ref, _, changed = said.partition("#")
    if get(ref) is not None:
        return session.wire.power(ref) + (f", changed ({changed})" if changed else "")
    return session.wire.in_text(said)


def pending(session: Session) -> dto.PendingDTO | None:
    q = session.gate.question
    if q is None:
        return None
    wire = session.wire
    answers = []
    for i, option in enumerate(q.options):
        if q.kind == "weapon":
            word = _weapon_word(session, q.chooser, option)
            answers.append(dto.PendingAnswerDTO(index=i, label=word[:1].upper() + word[1:]))
        elif isinstance(option, int) and not isinstance(option, bool) and q.kind != "amount":
            answers.append(dto.PendingAnswerDTO(
                index=i, label=_name(session, option), actor=wire.id(option),
                squares=squares_of(session, option)))
        elif isinstance(option, tuple) and len(option) == 2:
            answers.append(
                dto.PendingAnswerDTO(index=i, label=f"{option}", squares=[option])
            )
        else:
            hits = option.hits if isinstance(option, Way) else ()
            answers.append(dto.PendingAnswerDTO(
                index=i, label=_answer(session, option),
                shows=[sq for hit in hits for sq in squares_of(session, hit)]))
    return dto.PendingDTO(
        kind=q.kind,
        chooser=wire.id(q.chooser) or str(q.chooser),
        prompt=_asks(session, q),
        answers=answers,
        about=squares_of(session, session.world.about)
        if q.kind == "may" and session.world.about is not None else [],
        # No answer is the engine's pick where the story only offers something.
        default=-1 if q.kind == "way" else 0,
        habit=asks.of_question(session) if q.kind == "trigger" else None,
    )


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------


#: Engine event names, in the vocabulary the page speaks.
#:
#: The page was written against the first attempt's event names and came over
#: unchanged, so this is where the two meet. Three of these are load-bearing
#: -- `anim.js` plays exactly `moved`, `attack_rolled` and `attack_hit`, and
#: an event under any other name is logged and not shown. The rest are here so
#: the whole stream reads in one idiom rather than two.
WIRE_KIND = {
    "Moved": "moved",
    "MoveStart": "move_start",
    "MoveEnd": "move_end",
    "AttackDeclared": "attack_declared",
    "AttackRolled": "attack_rolled",
    "Hit": "attack_hit",
    "Miss": "attack_miss",
    "DamageApplied": "damage_taken",
    "DamageRolled": "damage_rolled",
    "Healed": "healed",
    "TempHP": "temp_hp",
    "Bloodied": "bloodied",
    "Dropped": "dropped",
    "Died": "died",
    "ConditionApplied": "condition_applied",
    "ConditionEnded": "condition_ended",
    "RelationSet": "relation_set",
    "RelationCleared": "relation_cleared",
    "SavingThrow": "saving_throw",
    "EffectExpired": "effect_expired",
    "PowerUsed": "power_used",
    "TurnStart": "turn_start",
    "TurnEnd": "turn_end",
    "RoundStart": "round_start",
    "RoundEnd": "round_end",
    "ZoneCreated": "zone_created",
    "ZoneEnded": "zone_ended",
    "ZoneEntered": "zone_entered",
    "ZoneExited": "zone_exited",
    "ForcedMove": "forced_move",
    "OpportunityWindow": "opportunity",
    "EnterSquare": "entered_square",
    "LeaveSquare": "left_square",
    "AdjacencyGained": "adjacent_gained",
    "AdjacencyLost": "adjacent_lost",
    "DoorMoved": "door_moved",
    "Note": "note",
}


def _less(d: dict) -> str:
    """Why a blow took off less than was rolled. Only a sum that adds up is told. #2210."""
    whole, resisted = d.get("halved", 0), d.get("resisted", 0)
    if whole and not resisted and d["amount"] == whole // 2:
        return f"half of {whole}: insubstantial"
    return ", ".join([*(["halved: insubstantial"] if whole else []),
                      *([f"{resisted} resisted"] if resisted else [])])


def _soaked(d: dict) -> str:
    """`_less`, and what temporary hit points took."""
    if not d["amount"] and not d["absorbed"]:
        return "all of it resisted" if d.get("resisted") else _less(d)
    spare = f"{d['absorbed']} off temporary hit points" if d["absorbed"] else ""
    return ", ".join(filter(None, (_less(d), spare)))


def _struck(session: Session, eid: int) -> str | None:
    """Who a blow was aimed at, or the trap, by the id the board has it under. #2076."""
    trap = session.world.get(eid, Trap)
    if trap is not None and trap.found and session.world.get(eid, Health) is not None:
        return session.wire.thing(eid)
    return session.wire.id(eid)


def event_dto(session: Session, event: Event) -> dto.EventDTO:
    wire = session.wire
    data = event.wire()
    actor = data.get("actor") or data.get("attacker") or data.get("source")
    target = data.get("target")
    payload = {k: _wire_value(wire, k, v) for k, v in data.items()}
    # `Moved` spells its fields `from_` and `to` because `from` is a keyword
    # in Python and is not one in JavaScript.
    if "from_" in payload:
        payload["from"] = payload.pop("from_")
    if thrown := _thrown(event):
        payload["dice"] = thrown
    if getattr(event, "leapt_", False):
        payload["leapt"] = True
    if event.kind == "DamageApplied" and (less := _less(data)):
        payload["less"] = less
    if changed := session.minis.after.get(event.seq):
        payload["minis"] = {wire.id(eid): new.model_dump() for eid, new in changed.items()
                            if wire.id(eid)}
    return dto.EventDTO(
        # One-based on the wire. The page treats `from` as exclusive and only
        # animates events newer than its cursor, which starts at zero -- so a
        # zero-based first event is never shown.
        seq=event.seq + 1,
        kind=WIRE_KIND.get(event.kind, event.kind),
        actor=wire.id(actor) if isinstance(actor, int) else None,
        target=_struck(session, target) if isinstance(target, int) else None,
        text=narrate(session, event),
        data=payload,
    )


def _thrown(event: Event) -> dict[str, int | list[int]] | None:
    """The damage dice behind a blow, as they came up. None when none were rolled.

    `resolve.deal_damage` hangs the roll on the event beside its fields, so `wire()` does
    not carry it. A critical hit has none: it takes the highest instead of rolling.
    """
    roll = getattr(event, "roll", None) if event.kind == "DamageRolled" else None
    found = re.match(r"\d*d(\d+)", roll.expr) if roll is not None else None
    if roll is None or found is None or not roll.dice:
        return None
    return {"sides": int(found[1]), "rolled": list(roll.dice)}


def _wire_value(wire: Wire, key: str, value):  # noqa: ANN001, ANN202
    """Translate the payload keys that hold a creature id."""
    holders = ("actor", "attacker", "source", "target", "other", "provoker", "owner")
    if key in holders and isinstance(value, int):
        return wire.id(value) or value
    if key == "targets" and isinstance(value, list):
        return [wire.id(v) or v for v in value]
    if key == "power" and isinstance(value, str):
        return wire.power(value)
    return value


#: Events that begin a new sentence. Everything after one, up to the next,
#: is part of the same thing happening.
SPAN_STARTS = {
    "RoundStart", "TurnStart", "PowerUsed", "MoveStart",
}  # fmt: skip


def _opening(event: Event) -> bool:
    """Whether somebody is about to strike at an opening. Spent just before the blow."""
    return isinstance(event, ActionSpent) and event.cost is ActionType.OPPORTUNITY


#: Somebody's power, as (who, which).
Whose = tuple[int, str]


class Telling:
    """Cuts the log into sentences, and knows whose power each goes on with.

    A power can be broken into by another: a shield goes up between the roll and the
    damage. What comes after is the first one's again, and has to say so, or the log reads
    as if the shield did the damage.
    """

    def __init__(self) -> None:
        self._span: list[Event] = []
        #: The powers begun and not over, the innermost last.
        self._open: list[Whose] = []
        self._over = False
        #: The blows among them struck at an opening. A walk goes on after one.
        self._blows: list[Whose] = []
        #: The power the sentence in hand goes on with, when it does not begin with one.
        self._within: Whose | None = None
        #: Whose power the last line shown was about.
        self._shown: Whose | None = None

    def tell(self, session: Session, done: tuple[list[Event], Whose | None],
             ) -> tuple[str, list[dto.BitDTO]]:
        """A sentence that is over, in words, and cut at the numbers that say more. It says
        whose power goes on only where a line about something else was shown since: what cut
        in may have had nothing to say."""
        span, within = done
        numbers: list[sums.Number] = []
        text = narrate_span(session, span, None if within == self._shown else within, numbers)
        if text:
            self._shown = next(((e.actor, e.power) for e in span if isinstance(e, PowerUsed)),
                               within)
        return text, sums.bits(session.wire, text, numbers)

    def cut(self) -> None:
        """The story said something in between."""
        self._shown = None

    def close(self) -> tuple[list[Event], Whose | None]:
        """The sentence in hand, which is over."""
        said, self._span = self._span, []
        return said, self._within

    def add(self, event: Event) -> tuple[list[Event], Whose | None]:
        """Take the next event. Returns the sentence it ends, empty if it ends none."""
        # What is spent on an opening begins the sentence, and the blow goes on with it.
        blow = isinstance(event, PowerUsed) and bool(self._span) and _opening(
            self._span[0]) and not any(isinstance(e, PowerUsed) for e in self._span)
        starts = _opening(event) or (event.kind in SPAN_STARTS and not blow)
        done = self.close() if starts or self._over else ([], None)
        if event.kind == "TurnStart":
            self._open.clear()  # one that never said it was over
            self._blows.clear()
        if not self._span:
            self._within = self._open[-1] if self._open and not starts else None
        self._over = False
        self._span.append(event)
        if isinstance(event, PowerUsed):
            self._open.append((event.actor, event.power))
            if blow:
                self._blows.append(self._open[-1])
        elif isinstance(event, PowerResolved) and (event.actor, event.power) in self._open:
            while self._open.pop() != (event.actor, event.power):
                pass
            self._over = bool(self._open)
            if (event.actor, event.power) in self._blows:
                self._blows.remove((event.actor, event.power))
                self._over = True
        return done


#: How a move reads, by the `kind_` every movement event carries. Walking
#: is the unmarked case and stays plain.
_MOVE_VERB = {
    "walk": "moves to",
    "shift": "shifts to",
    "run": "runs to",
    "teleport": "teleports to",
    "charge": "charges to",
    "push": "is pushed to",
    "pull": "is pulled to",
    "slide": "is slid to",
    "fly": "flies to",
}
#: What was done to somebody who did not move themselves.
_FORCED = {"push": "pushed", "pull": "pulled", "slide": "slid"}


def _ruled(session: Session, event: Event) -> str:
    """Who decides for whoever's turn this is, when it is not them. #2587."""
    master = session.ruled.get(event.seq)
    return "" if master is None else f", and {_name(session, master)} decides what they do"


def _moved(d: dict) -> str:
    """"moves to" for a walk, and the truth for everything else.

    `Moved`, `MoveStart` and `MoveEnd` have all carried `kind_` for a long
    time and nothing in `api/` read it, so every kind of movement printed
    as "moves to". That makes an opportunity attack impossible to reason
    about from the log -- a shift provokes nothing and a walk does -- and
    a run, which is new, provokes exactly like a walk while covering two
    more squares.
    """
    return _MOVE_VERB.get(d.get("kind_", "walk") or "walk", "moves to")

def _worsened(session: Session, events: list[Event], end: dict) -> bool:
    """Has this hold only made way for the next of the same thing, on a failed save? #2573."""
    ref = end["what"].partition("[")[2].split(" ")[0]
    return bool(ref) and any(
        isinstance(e, ConditionApplied) and e.target == end["actor"] for e in events) and any(
        isinstance(e, SavingThrow) and e.actor == end["actor"] and not e.saved for e in events
    ) and any(one.label.split(" ")[0] == ref for one in session.world.effects.of(end["actor"]))


def _brought(session: Session, end: Event) -> list[int]:
    """Whoever was pulled along, step by step, by the walk that `end` is the end of.

    Looks back over the whole walk, since a blow on the way cuts its line in two. #2415.
    """
    log, walker = session.world.bus.log, end.wire()["actor"]
    walk = log[:max(end.seq, 0)]
    begun = next((i for i in range(len(walk) - 1, -1, -1)
                  if isinstance(it := walk[i], MoveStart) and it.actor == walker), len(walk))
    walk = walk[begun:]
    shoved = {e.target for e in walk if isinstance(e, ForcedMove)}
    return list(dict.fromkeys(e.actor for e in walk if isinstance(e, Moved)
                              and e.kind_ == "pull" and e.actor not in {walker, *shoved}))


def _put_back(events: list[Event], end: dict) -> bool:
    """Did a trap that missed put them back where they set out from? #2522."""
    steps = [e for e in events if isinstance(e, Moved) and e.actor == end["actor"]]
    return bool(steps) and steps[-1].kind_ == "place" and (
        tuple(steps[0].from_) == tuple(steps[-1].to) == tuple(end["at"]))


#: A class's edge over everybody who has not acted yet. It ends for each as they
#: act, a line for every creature in the fight, and nobody was told it began.
#: And what lasts only for this turn is over with it, or as soon as it has been of use.
_SLOW = re.compile(r"\[cf:\S+ advantage, start of target's next turn\]"
                   r"|, end of (?:this|source's) turn\]$")
#: What damage that comes back every turn is called, in `DamageApplied.detail`.
_ONGOING = re.compile(r", ongoing \d+ (\w+)\]$")


_WHENS = "|".join(re.escape(w.value) for w in When)


def _effect_name(session: Session, what: str) -> str:
    """The name of an effect, out of `Effect.__str__`, which is written for debugging.

    That reads `e7[<label> <what it does>, <how long>]`, and the label opens with the ref
    of the row that laid it, or a plain word for one no row did.
    """
    wire = session.wire
    # What a danger of the room leaves is under its name, which can be several words.
    for floor in session.dangers:
        if re.match(rf"e\d+\[{re.escape(floor)}\b", what):
            return floor
    found = re.match(r"e\d+\[([^\s,\]]+)", what)
    if not found:
        return wire.in_text(what)
    label = found[1]
    if label in ("mba", "rba"):
        return wire.power(label)
    if label.replace("-", "").isalpha():
        # It can be several words, up to how long the effect lasts.
        words = re.match(rf"e\d+\[(.+?), (?:{_WHENS})\b", what)
        # A second wind helps four defences, and is one thing.
        said = re.sub(r" \w+[+-]\d+$", "", words[1]) if words else label
        return wire.in_text(said).replace("-", " ")
    return wire.power(label)


#: What the rules put on anything that falls, and so not worth a word of its own.
_FALLEN = {"dead", "dying", "unconscious", "prone"}

#: What a trait leaves in the log when it looked and had nothing to do.
_IDLE = {"PowerUsed", "PowerResolved", "ActionSpent"}


def _idle_trait(events: list[Event]) -> bool:
    """Whether this is only a trait being switched on, or one that did nothing.

    Nobody chose either, and a fight opens with dozens. A trait set off by something
    keeps its line when anything came of it: it is why somebody just moved. #1913.
    """
    p = get(events[0].wire()["power"]) if events[0].kind == "PowerUsed" else None
    if p is None or p.action is not ActionType.NONE:
        return False
    kinds = {e.kind for e in events}
    # Something set it off only when it says what did.
    set_off = (p.trigger or p.triggers) and events[0].wire().get("trigger")
    return not set_off or ("PowerResolved" in kinds and kinds <= _IDLE)


def _name(session: Session, eid: int | None) -> str:
    """What to call anything on the board. `label` has a word only for a creature."""
    from combat_engine.engine.components import Conjuration, Scenery, Trap

    world, wire = session.world, session.wire
    if eid is None or wire.id(eid):
        return wire.label(eid)
    for part in (Trap, Conjuration):
        if (found := world.get(eid, part)) is not None:
            return wire.power(found.ref)
    if (zone := world.get(eid, Zone)) is not None:
        return wire.power(zone.label)
    prop = world.get(eid, Scenery)
    return (prop.kind or "object") if prop is not None else wire.label(eid)


def _whose(session: Session, eid: int | None) -> str:
    """`_name`, in the possessive."""
    wire = session.wire
    if eid is None or wire.id(eid):
        return wire.possessive(eid)
    return possessive(_name(session, eid))


def _saved_first(events: list[Event]) -> list[Event]:
    """What a save ended, told with the save. The engine says it last, after what the
    end leaves behind, and then a slow that has just begun reads as if it were over."""
    out = list(events)
    for save in [e for e in events if isinstance(e, SavingThrow) and e.saved]:
        for over in [e for e in out if isinstance(e, EffectExpired) and e.why == "saved"
                     and (e.actor, e.what) == (save.actor, save.against)]:
            out.remove(over)
            out.insert(out.index(save) + 1, over)
    return out


class _End(str):
    """A line about something that is over: `what`, for `who`, or for nobody."""

    who: str
    what: str


def _an_end(who: str, what: str) -> _End:
    line = _End(f"{who}: {what} ends" if who else f"{what} ends")
    line.who, line.what = who, what
    return line


def _ends_once(lines: list[str]) -> list[str]:
    """One thing that ends for several in a row is one line, and an aura that is gone with
    it is not said to end by itself."""
    ending = {line.what for line in lines if isinstance(line, _End) and line.who}
    out: list[str] = []
    run: dict[str, list[str]] = {}

    def flush() -> None:
        for what, who in run.items():
            out.append(_an_end("".join(who), what) if len(who) < 2 else
                       f"{what} ends for {', '.join(who[:-1])} and {who[-1]}")
        run.clear()

    for line in lines:
        if not isinstance(line, _End):
            flush()
            out.append(line)
        elif line.who:
            run.setdefault(line.what, []).append(line.who)
        elif line.what not in ending:
            run.setdefault(line.what, [])
    flush()
    return out


#: What was rolled a second time, where a plain "rolls again" would not say.
AGAIN = {"save": "the save ", "check": "the check ", "initiative": "initiative "}


def _again(session: Session, ev: Rerolled, used: set[str]) -> str:
    """Both dice and the one that counts: a power that keeps the better one can show
    the first number twice. #2451. `used`: the powers this line has named already."""
    why = f" ({session.wire.power(ev.by)})" if ev.by and ev.by not in used else ""
    if ev.replaced:
        what = "damage die" if ev.roll == "crit_damage" else "roll"
        return f"{_whose(session, ev.actor)} {what} of {ev.old} becomes {ev.new}{why}"
    return (f"{_name(session, ev.actor)} rolls {AGAIN.get(ev.roll, '')}again{why}: "
            f"{ev.old}, then {ev.die}, and the {ev.new} counts")


def narrate_span(session: Session, events: list[Event],
                 within: Whose | None = None,
                 numbers: list[sums.Number] | None = None) -> str:
    """One sentence for one thing that happened. `within` is whose power goes on in it,
    when something else came between. `numbers` is filled with the rolls and damage in it.

    The page shows these and hides the raw event lines behind a checkbox, so
    this is the log a player actually reads. Composed from a span rather than
    per event because "rolled 19", "hit" and "took 5 damage" are three events
    and one sentence, and reading them as three is reading a transcript
    instead of a fight.
    """
    wire = session.wire
    if not events:
        return ""

    lines: list[str] = []
    #: What breaks, where a creature falls and dies: a gate, or a trap. #2076.
    built = {*wire.built, *(e for e, _ in session.world.each(Trap))}
    fell = {e.actor for e in events if isinstance(e, Dropped | Died)}
    # What answered the blow may have cut its line in two, with the fall in the first.
    fell |= {e.target for e in events if isinstance(e, ConditionApplied)
             and str(e.condition) in ("dead", "dying")}
    died = {e.actor for e in events if isinstance(e, Died)}
    #: Where in `lines` what each one took is told: where the first of it landed.
    at: dict[int, int] = {}
    damage: dict[int, int] = {}
    less: dict[int, list[str]] = {}
    blows: dict[int, list[Event]] = {}
    # The dangerous floor that did it, or "" for anybody else.
    by: dict[int, list[str]] = {}
    shoved, far = (0, "", ""), 0
    # How many lines about something ending come last. A roll and what came of it stay
    # together, and what the roll used up is told after both.
    ended = 0
    # What a save ends is told right after it, and says what the save was against.
    over = {(e.actor, e.what) for e in events
            if isinstance(e, EffectExpired) and e.why == "saved"}

    def result(said: str) -> None:
        lines.insert(len(lines) - ended, said)

    for event in _saved_first(events):
        told = len(lines)
        d = event.wire()
        kind = event.kind
        if event.cancelled and kind != "PowerUsed":
            continue  # a push on what can't be moved: it did not happen
        if kind == "PowerUsed":
            if not _idle_trait(events):
                row = get(d["power"])
                how = "" if not _opening(events[0]) else (
                    " as an opportunity attack" if row is not None and row.attack
                    else " as an opportunity action")
                lines.append(f"{_name(session, d['actor'])} uses {wire.power(d['power'])}{how}")
        elif kind == "Boosted" and d["amount"]:
            lines.append(f"{_whose(session, d['rolled_by'])} roll goes "
                         f"{'up' if d['amount'] > 0 else 'down'} by {abs(d['amount'])}")
        elif isinstance(event, Rerolled):
            lines.append(_again(session, event, {
                e.power for e in events if isinstance(e, PowerUsed)}))
        elif kind == "TrapSprung":
            lines.append(f"{_name(session, d['trap'])} goes off")
        elif kind == "AttackRolled":
            whom, rolled = f"{_name(session, d['target'])}: ", f"{d['natural']}{d['bonus']:+d}"
            if numbers is not None:
                numbers.append(sums.Number(whom, rolled, (event,)))
            lines.append(
                f"{whom}{rolled} "
                f"vs {d['vs'].upper()} {d['defence']}"
                + (" with combat advantage" if d.get("advantage") else "")
            )
        elif kind == "Hit":
            result("critical hit!" if d.get("critical") else "hit")
        elif kind == "Miss":
            result("miss")
        elif kind == "DamageApplied" and (d["amount"] or d["absorbed"] or _less(d)):
            if d["target"] not in at:
                at[d["target"]] = len(lines)
                lines.append("")
            damage[d["target"]] = damage.get(d["target"], 0) + d["amount"]
            less.setdefault(d["target"], []).append(_soaked(d))
            blows.setdefault(d["target"], []).append(event)
            floor = d.get("detail", "")
            if (lasting := _ONGOING.search(floor)) is not None:
                floor = f"ongoing {'damage' if lasting[1] == 'untyped' else lasting[1]}"
            elif floor not in session.dangers:
                floor = ""
            if floor not in by.setdefault(d["target"], []):
                by[d["target"]].append(floor)
        elif kind in ("Healed", "TempHP") and d["amount"] and not d.get("swallowed"):
            verb = "heals" if kind == "Healed" else "gains"
            what = "" if kind == "Healed" else f" temporary hit {_points(d['amount'])}"
            lines.append(f"{_name(session, d['target'])} {verb} {d['amount']}{what}")
        elif kind == "ConditionApplied" and not (
                d["target"] in {*built, *fell} and d["condition"] in _FALLEN):
            lines.append(f"{_name(session, d['target'])} {_state(d['condition'])}")
        elif kind == "Note" and (d["text"].endswith(" stops moving") or _BETWEEN.match(d["text"])):
            lines.append(_noted(session, d["text"]))
        elif kind == "ForcedMove":
            floor = d["power"] if d["power"] in session.dangers else ""
            this = (d["target"], _FORCED[d["how"]], floor)
            # Water and a quake carry a square at a time, and that is one ride. A quake
            # goes by plain words, where a power has a ref.
            if (floor or " " in d["power"]) and this == shoved:
                lines.pop()
                far += d["squares"]
            else:
                shoved, far = this, d["squares"]
            lines.append(f"{_name(session, d['target'])} is {_FORCED[d['how']]} {far}"
                         + (f" by {floor}" if floor else ""))
        elif kind == "Bloodied":
            lines.append(f"{_name(session, d['actor'])} is "
                         + ("half broken" if d["actor"] in built else "bloodied"))
        elif kind == "Dropped" and (d["actor"] in built or d["actor"] not in died):
            lines.append(f"{_name(session, d['actor'])} "
                         + ("breaks" if d["actor"] in built else "goes down"))
        elif kind == "Died" and d["actor"] not in built:
            lines.append(f"{_name(session, d['actor'])} dies")
        elif kind == "SavingThrow":
            who, what = _name(session, d["actor"]), _effect_name(session, d["against"])
            if not d["saved"]:
                lines.append(f"{who} fails a save against {what} ({d['natural']})")
            elif (d["actor"], d["against"]) not in over:
                lines.append(f"{who} saves against {what}")
            elif f"{who}: {what} ends" not in lines:
                lines.append(f"{who} saves")
        # An aura goes where its owner goes: how many squares it has says nothing.
        elif kind == "ZoneCreated" and not _is_land(session, d["label"]) and (
                d["label"] not in session.dangers) and not (
                (zone := session.world.get(d["zone"], Zone)) is not None and zone.aura):
            lines.append(f"{wire.power(d['label'])} covers {_squares(d['squares'])}")
        elif kind == "SkillCheck" and d["purpose"] in _AT_THE_DOOR:
            does, won, lost = _AT_THE_DOOR[d["purpose"]]
            # Nothing to beat, so the roll says nothing.
            rolled = "" if d["dc"] <= 0 else (
                f": {d['natural']}{d['total'] - d['natural']:+d} vs {d['dc']}")
            lines.append(f"{_name(session, d['actor'])} {does}{rolled}, "
                         + (won if d["success"] else lost))
        elif kind == "DoorMoved":
            lines.append(_door_line(_name(session, d["actor"]), d))
        elif kind == "MoveEnd":
            does = "is back at" if _put_back(events, d) else _moved(d)
            along = [_name(session, one) for one in _brought(session, event)]
            lines.append(f"{_name(session, d['actor'])} {does} {tuple(d['at'])}"
                         + (f", dragging {' and '.join(along)} along" if along else ""))
        elif kind == "TurnStart" and not d.get("ghost"):
            lines.append(f"{_whose(session, d['actor'])} turn" + _ruled(session, event))
        # Everything ends with the fight. Told, it buries the last blow. Floor that opens
        # is told by the story, and as nothing that ends. #2434.
        elif (kind == "EffectExpired" and d["why"] not in ("died", "encounter over")
              and not _SLOW.search(d["what"])
              and not _worsened(session, events, d)
              and not _effect_name(session, d["what"]).endswith(SHUT)):
            # One hold can be several effects, all ending at once under one name.
            who = _name(session, d["actor"])
            what = re.sub(r"^zone (?=.)", "", _effect_name(session, d["what"]))
            # A conjured thing or a zone is off the board by now, and has no name left.
            line = _an_end(who if who != "?" else "", what)
            if d["why"] == "stood up":
                line = f"{who} stands up"
            if line not in lines and line != "zone ends":
                lines.append(line)
                ended += 1
                continue
        if len(lines) > told and kind not in ("Hit", "Miss"):
            ended = 0

    for who, amount in damage.items():
        # Several blows are told as one sum, and one blow's reason is not the sum's.
        whys = less[who]
        why = (whys[0] if len(whys) == 1 else
               "each halved: insubstantial" if all("insubstantial" in w for w in whys) else "")
        floor = "" if "" in by[who] else " and ".join(by[who])
        takes, much = f"{_name(session, who)} takes ", str(amount or "no damage")
        if numbers is not None:
            numbers.append(sums.Number(takes, much, tuple(blows[who])))
        lines[at[who]] = (f"{takes}{much}"
                          + (f" from {floor}" if floor else "") + (f" ({why})" if why else ""))
    lines = _ends_once(lines)
    # A turn it had no use for, and not one that went wrong. #2497.
    if len(lines) == 1 and isinstance(events[0], TurnStart) and any(
            isinstance(e, TurnEnd) and e.actor == events[0].actor for e in events) and (
            session.world.get(events[0].actor, Trap) is not None):
        lines[0] += ", and it does nothing"
    if lines and within is not None:
        whose, which = _name(session, within[0]), wire.power(within[1])
        # A class's own rule can have no printed name, and its ref is no word to read.
        nameless = wire.show_names and which == within[1]
        lines.insert(0, f"{whose} goes on" + ("" if nameless else f" with {which}"))
    return ", ".join(lines)


def narrate(session: Session, event: Event) -> str:
    """One readable line. Names, not ids; no rules meaning of its own."""
    wire = session.wire
    d = event.wire()

    def who(key: str) -> str:
        v = d.get(key)
        return _name(session, v) if isinstance(v, int) else "?"

    kind = event.kind
    if kind == "RoundStart":
        return f"Round {d['round']}"
    if kind == "TurnStart":
        return f"{_whose(session, d['actor'])} turn" + (
            " (dead)" if d.get("ghost") else _ruled(session, event))
    if kind == "TurnEnd":
        return ""
    if kind == "PowerUsed":
        return f"{who('actor')} uses {wire.power(d['power'])}"
    if kind == "DoorMoved":
        return _door_line(who("actor"), d)
    if kind == "TrapSprung":
        return f"{who('trap')} goes off"
    if kind == "AttackRolled":
        return (
            f"{who('attacker')} rolls {d['natural']}{d['bonus']:+d} = {d['total']} "
            f"vs {d['vs'].upper()} {d['defence']}"
            + (" (combat advantage)" if d.get("advantage") else "")
        )
    if kind == "Hit":
        return f"hit{' -- critical!' if d.get('critical') else ''}"
    if kind == "Miss":
        return "miss"
    if kind == "DamageRolled":
        thrown = _thrown(event)
        if thrown is None:
            return f"{d['amount']} damage, no dice rolled"
        return f"{d['amount']} damage, d{thrown['sides']} rolled {thrown['rolled']}"
    if kind == "DamageApplied":
        # Two different reductions and the reader cannot tell them apart
        # from the number alone: `absorbed` is temporary hit points spent,
        # `resisted` is what the defences took off before that.
        parts = [
            f"{d[k]} {k}" for k in ("resisted", "absorbed") if d.get(k)
        ]
        tail = f" ({', '.join(parts)})" if parts else ""
        return f"{who('target')} takes {d['amount']} damage{tail}, now on {d['hp']}"
    if kind == "Healed":
        return f"{who('target')} heals {d['amount']}, now on {d['hp']}"
    if kind == "TempHP":
        return f"{who('target')} gains {d['amount']} temporary hit {_points(d['amount'])}"
    if kind == "Bloodied":
        return f"{who('actor')} is bloodied"
    if kind == "Dropped":
        return f"{who('actor')} drops"
    if kind == "Died":
        return f"{who('actor')} dies"
    if kind == "ConditionApplied":
        return f"{who('target')} {_state(d['condition'])} ({d['duration']})"
    if kind == "ConditionEnded":
        return f"{who('target')} {_state(d['condition'], over=True)} ({d['why']})"
    if kind == "SavingThrow":
        return (
            f"{who('actor')} saves: {d['natural']}{d['bonus']:+d} -- "
            + ("saved" if d["saved"] else "failed")
        )
    if kind == "MoveEnd":
        return f"{who('actor')} {_moved(d)} {tuple(d['at'])}"
    if kind == "ForcedMove":
        if event.cancelled:
            return f"{who('target')} is not moved"
        return f"{who('target')} is {_FORCED[d['how']]} {d['squares']} by {who('source')}"
    if kind == "OpportunityWindow":
        return f"{who('actor')} gets an opportunity attack on {who('provoker')}"
    if kind == "ZoneCreated":
        return f"{wire.power(d['label'])} covers {_squares(d['squares'])}"
    if kind == "EffectExpired":
        return f"{who('actor')}: {_effect_name(session, d['what'])} ends ({wire.in_text(d['why'])})"
    if kind == "Note":
        return _noted(session, d.get("text", ""))
    return ""


def legal_for(session: Session) -> list[Action]:
    actor = session.current
    if actor is None:
        return []
    return legal(session.world, session.encounter, actor)


def is_down(session: Session, eid: int) -> bool:
    return is_(session.world, eid, Condition.DYING)


def has_gear(session: Session, eid: int) -> bool:
    return session.world.get(eid, Gear) is not None


def defences_of(session: Session, eid: int) -> Defenses:
    return session.world.need(eid, Defenses)


def all_candidates(session: Session, ref: str) -> list[int]:
    p = get(ref)
    actor = session.current
    if p is None or actor is None:
        return []
    return candidates(session.world, actor, p)


def aims(session: Session, ref: str) -> list:
    p = get(ref)
    actor = session.current
    if p is None or actor is None:
        return []
    return aim_points(session.world, actor, p)


def squares_of(session: Session, eid: int):  # noqa: ANN201
    return sorted(squares(session.world, eid))
