"""Where a party may go next, when the book is a map and not a road. #1795.

A room lists its `Door`s. The party is offered every unplayed room it has seen
a door to, from here or from any room it has been in that joins on to here. The
first one offered is where the book would go, so a party that is never asked
plays the book's own order.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .module import Scene

#: What the book's own next step is called when no door describes it.
ONWARD = "Go on."


@dataclass(frozen=True)
class Door:
    """One way out of a room, by what is seen of it.

    `says` is shown to a player, from wherever they stand, so it says which
    room the door is in and never what is behind it.
    """

    to: str
    says: str
    #: Rooms that have to be done before it opens: the page's keys. Shut, it
    #: is not offered.
    needs: tuple[str, ...] = ()
    #: Filled in by `ways`: this one is in a room further back, not here.
    back: bool = False


#: Asked once a room is over and there is more than one way to go. Answers
#: with a room's id; anything else takes the first.
Ask = Callable[[tuple[Door, ...]], str]


def read(raw: Any, where: str, problems: list[str]) -> tuple[Door, ...]:
    if raw and not isinstance(raw, list):
        problems.append(f"{where}: 'doors' must be a list")
        return ()
    out: list[Door] = []
    for i, one in enumerate(raw or ()):
        one = one if isinstance(one, dict) else {}
        door = Door(str(one.get("to", "")).strip(),
                    str(one.get("says", "")).strip(),
                    tuple(str(n).strip() for n in one.get("needs") or ()))
        if not door.to or not door.says:
            problems.append(
                f"{where}: door {i + 1} needs 'to', a scene, and 'says', what a "
                "player sees of it")
        elif door.to in {d.to for d in out}:
            problems.append(f"{where}: two doors go to {door.to!r}")
        else:
            out.append(door)
    return tuple(out)


def ways(
    scenes: Mapping[str, Scene], scene: Scene, been: Sequence[str],
    hidden: Set[tuple[str, str]] = frozenset(),
) -> tuple[Door, ...]:
    """Every way on from `scene`, the book's own first. `()` ends the module.

    `been` is what the campaign has played, `scene` with it. A module with no
    doors has one way on: the first exit, played already or not. `hidden` is
    each secret door not found yet, as the room it is in and where it goes.
    """
    onward = scene.exits[0] if scene.exits else ""
    if not any(s.doors for s in scenes.values()):
        return (Door(onward, ONWARD),) if onward else ()
    if not onward:
        return ()
    seen = {*been, scene.id}
    if (not scene.doors and onward not in seen
            and {a.leads_to for a in scene.affordances if a.leads_to} == {onward}):
        # Whatever they do here, this is what comes of it: a false welcome.
        return (Door(onward, ONWARD),)

    # From here, and from the room the book goes to next, so that a scene
    # outside the walls does not lose the way back in.
    joined, stack = {scene.id, onward}, [scene.id, onward]
    while stack:
        for door in scenes[stack.pop()].doors:
            if door.to in seen and door.to not in joined:
                joined.add(door.to)
                stack.append(door.to)
    found: dict[str, Door] = {}
    # This room's own doors first: they are the words a player knows best.
    for sid in (scene.id, *(s for s in scenes if s != scene.id)):
        if sid in joined and sid in seen:
            for door in scenes[sid].doors:
                if (door.to not in seen and seen.issuperset(door.needs)
                        and (sid, door.to) not in hidden):
                    found.setdefault(
                        door.to, replace(door, back=sid != scene.id))

    # A room no door has led to yet is not where to go while a room before it
    # is waiting: a party back from town early has not found the stair down.
    order = list(scenes)
    room = any(d.to == onward for s in scenes.values() for d in s.doors)
    unmet = (onward not in found and room
             and any(order.index(s) < order.index(onward) for s in found))
    secret = {to for _, to in hidden}
    if onward not in seen and not unmet and onward not in secret:
        first = found.pop(onward, None) or Door(onward, ONWARD)
    elif found:
        first = found.pop(next(s for s in order if s in found))
    else:
        # Everything here is done: along the book to what is not.
        walked: set[str] = set()
        while onward in seen | secret and onward not in walked:
            walked.add(onward)
            after = scenes[onward].exits
            onward = after[0] if after else ""
        return (Door(onward, ONWARD),) if onward and onward not in walked else ()
    return (first, *(found[s] for s in order if s in found))
