"""The map a party draws of a place with doors, as it goes. #1795.

Each room it has been in, and each door it saw there. **A door says what is seen of it and
never what is behind it**, so a room nobody has been in is not here, not even by where it
is: its door is drawn halfway along the way to it.

> *"Actually showing me the map and letting me choose where to go might be a good way to
> break up the slog too."* -- Camille, 2026-12-27
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .doors import Door

if TYPE_CHECKING:
    from .module import Scene

SHUT = "You can't go through there now."


@dataclass(frozen=True)
class Room:
    #: What happens in this room, one after another or one instead of another.
    scenes: tuple[str, ...]
    #: From the left and from the top of its floor, 0 to 1. None: not on the book's map.
    at: tuple[float, float] | None = None


@dataclass(frozen=True)
class Floor:
    name: str
    rooms: tuple[Room, ...]


def read(raw: Any, scenes: Mapping[str, Scene], problems: list[str]) -> tuple[Floor, ...]:
    if raw and not isinstance(raw, list):
        problems.append("plan: must be a list of floors")
        return ()
    before, floors, used = len(problems), [], []
    for i, one in enumerate(raw or ()):
        one = one if isinstance(one, dict) else {}
        where = f"plan: floor {i + 1}"
        if odd := sorted(set(one) - {"name", "rooms"}):
            problems.append(f"{where} does not know {', '.join(odd)}")
        rooms = []
        for j, room in enumerate(one.get("rooms") or ()):
            room = room if isinstance(room, dict) else {}
            at = room.get("at")
            if odd := sorted(set(room) - {"scenes", "at"}):
                problems.append(f"{where}, room {j + 1} does not know {', '.join(odd)}")
            if not (isinstance(at, list) and len(at) == 2 and all(
                    isinstance(n, int | float) and 0 <= n <= 1 for n in at)):
                problems.append(f"{where}, room {j + 1}: 'at' is two numbers from 0 to 1")
                continue
            rooms.append(Room(tuple(map(str, room.get("scenes") or ())),
                              (float(at[0]), float(at[1]))))
            if not rooms[-1].scenes:
                problems.append(f"{where}, room {j + 1} needs 'scenes'")
            used += rooms[-1].scenes
        if not str(one.get("name", "")).strip() or not rooms:
            problems.append(f"{where} needs 'name' and 'rooms'")
        floors.append(Floor(str(one.get("name", "")).strip(), tuple(rooms)))
    problems += [f"plan: {s!r} is not a scene" for s in sorted({*used} - {*scenes})]
    problems += [f"plan: {s!r} is in two rooms" for s in sorted(
        {s for s in used if used.count(s) > 1})]
    return () if len(problems) > before else tuple(floors)


def shown(floors: Sequence[Floor], scenes: Mapping[str, Scene], been: Sequence[str],
          ways: Sequence[Door], here: str, hidden: set[tuple[str, str]],
          notes: Mapping[str, Sequence[str]]) -> dict[str, Any] | None:
    """What a player is shown, as `town.shown` has it. None: they are in no such place yet.

    One floor is drawn, the one they are on or were on last. The rest is in the list.
    """
    drawn = {s for f in floors for r in f.rooms for s in r.scenes}
    loose = tuple(Room((s.id,)) for s in scenes.values() if s.doors and s.id not in drawn)
    rooms = [(f.name, r) for f in floors for r in f.rooms] + [("", r) for r in loose]
    of = {s: r for _, r in rooms for s in r.scenes}
    seen = [s for s in been if s in of]
    if not seen or not any(scenes[s].doors for s in seen):
        return None
    last = here if here in of else seen[-1]
    on = next((name for name, r in rooms if last in r.scenes and r.at), "")
    at = {id(r): r.at for name, r in rooms if name == on and on}
    ids = {id(of[s]): next(x for x in of[s].scenes if x in seen) for s in seen}
    option = {way.to: n for n, way in enumerate(ways)}
    out, roads, used = [], [], set()
    for _, room in rooms:
        if id(room) not in ids:
            continue
        me, mine = ids[id(room)], [s for s in room.scenes if s in seen]
        out.append({"id": me, "name": scenes[mine[0]].title, "at": at.get(id(room)),
                    "known": True, "been": True, "looks": "", "option": None, "why": "",
                    "notes": [n for s in mine for n in notes.get(s, ())], "kind": "room"})
        for n, door in enumerate(d for s in mine for d in scenes[s].doors):
            to = of.get(door.to)
            if to is not None and id(to) in ids:
                if ids[id(to)] != me and [ids[id(to)], me] not in roads:
                    roads.append([me, ids[id(to)]])
                continue
            if any((s, door.to) in hidden for s in mine):
                continue
            spot, end = at.get(id(room)), at.get(id(to)) if to else None
            half = ((spot[0] + end[0]) / 2, (spot[1] + end[1]) / 2) if spot and end else None
            pick = option.get(door.to) if {*door.needs} <= {*been} else None
            used.add(pick)
            out.append({"id": f"{me}/{n}", "name": "A way you haven't taken", "at": half,
                        "known": True, "been": False, "looks": door.says, "option": pick,
                        "why": "" if pick is not None else SHUT, "notes": [], "kind": "door"})
            roads.append([me, f"{me}/{n}"])
    # Nobody may be asked about a way the map has not got.
    out += [{"id": f"on/{n}", "name": "On from here", "at": None, "known": True, "been": False,
             "looks": way.says, "option": n, "why": "", "notes": [], "kind": "door"}
            for n, way in enumerate(ways) if n not in used]
    mine = of.get(here)
    return {"title": on, "picture": "", "size": [0, 0],
            "here": ids.get(id(mine), "") if mine else "", "places": out, "ways": roads}
