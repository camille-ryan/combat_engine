"""A town the party explores in whatever order it likes. #1795.

Some books are a place and not a road, and leave it to the players what to see first.
Between two scenes the party picks a place, as it picks a door in a dungeon. On the way
there it may be found by one of the fights the book gives no place. Once it has what it
came for it can leave, and what it never saw it never saw.

> *"Actually showing me the map and letting me choose where to go might be a good way to
> break up the slog too."* -- Camille, 2026-12-27
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .doors import ONWARD, Door

if TYPE_CHECKING:
    from .module import Scene

#: How often one of the `roaming` fights finds a party on its way. Ours, a working
#: value until Camille says otherwise.
MEETS = 1 / 3

#: What the party may do where a fight waits: go in, creep up on them, have them come out
#: to where it lies in wait (#2404), creep past, or turn back.
IN, UP, LURE, PAST, BACK = "in", "up", "lure", "past", "back"
#: As a player reads them.
SAYS = {IN: "Go in.", UP: "Creep up on them, to strike first.",
        LURE: "Draw them out, and lie in wait.", PAST: "Try to get past without being heard.",
        BACK: "Turn back, and leave this for later."}
#: Asked with those that are open, before a fight at a place. Answers with one.
Near = Callable[[tuple[str, ...]], str]


@dataclass(frozen=True)
class Place:
    """One spot the party can go to, by what is known of it from outside."""

    id: str
    #: What the party's own map calls it.
    name: str
    looks: str
    #: What happens there, in order. None: there is nothing but to look at.
    scenes: tuple[str, ...] = ()
    #: Where it is on the picture, from the left and from the top, 0 to 1.
    at: tuple[float, float] | None = None
    #: Any one of these done and the party knows there is something to find here.
    told_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class Town:
    name: str
    #: The scene after which the party is free to go where it likes.
    opens: str
    #: The scene that leaves the town for good, and what is said of it.
    out: str
    out_says: str
    #: What has to be done before the party can leave.
    needs: tuple[str, ...]
    places: tuple[Place, ...]
    #: Fights that belong to no place. Each finds the party once at most.
    roaming: tuple[str, ...] = ()
    #: The picture the party was given, beside the adventure's file, and its size.
    picture: str = ""
    size: tuple[int, int] = field(default=(0, 0))
    #: The scene in which they are given the map. None: they know the town once in it.
    given_in: str = ""
    #: What comes straight after a place's scene, or is a turn of it, by that scene: the
    #: talk is at the place, and so is the fight it ends in.
    follow: Mapping[str, str] = field(default_factory=dict)

    def open(self, been: Sequence[str]) -> bool:
        return self.opens in been and self.out not in been

    def of(self, scene: str) -> Place | None:
        scene = self.follow.get(scene, scene)
        return next((p for p in self.places if scene in p.scenes), None)

    def goes_on(self, scene: Scene, been: Sequence[str]) -> str:
        """What follows here, before the party goes anywhere else."""
        on = scene.exits[0] if scene.exits else ""
        return on if on in self.follow and on not in been else ""

    def known(self, place: Place, been: Sequence[str]) -> bool:
        return not place.told_by or any(s in been for s in place.told_by)

    def ways(self, scenes: Mapping[str, Scene], scene: Scene,
             been: Sequence[str]) -> tuple[Door, ...]:
        """Every place with something left to do that the party knows of, and the way
        out once it has what it needs. The one the book comes to next is first."""
        if on := self.goes_on(scene, been):
            return (Door(on, ONWARD),)
        seen = {*been, scene.id}
        found = {}
        for place in self.places:
            left = next((s for s in place.scenes if s not in seen), "")
            if left and self.known(place, [*seen]):
                found[left] = Door(left, f"{place.name}. {place.looks}",
                                   back=any(s in seen for s in place.scenes))
        if seen.issuperset(self.needs):
            found[self.out] = Door(self.out, self.out_says)
        walked, on = {scene.id}, scene.id
        while exits := scenes[on].exits:
            on = exits[0]
            if on in found or on in walked:
                break
            walked.add(on)
        first = on if on in found else next(iter(found), "")
        return tuple(found[s] for s in (first, *(s for s in found if s != first)) if s)


def _follow(scenes: Mapping[str, Scene], heads: Sequence[str],
            named: set[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for head in heads:
        stack = [head]
        while stack:
            scene = scenes.get(stack.pop())
            for on in (*scene.exits[:1], *(a.leads_to for a in scene.affordances)) if scene else ():
                if on in scenes and on not in named and on not in found:
                    found[on] = head
                    stack.append(on)
    return found


def read(raw: Any, scenes: Mapping[str, Scene], problems: list[str]) -> Town | None:
    if not raw:
        return None
    where = "town"
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object")
        return None
    before = len(problems)
    if odd := sorted(set(raw) - {"name", "opens", "out", "out_says", "needs", "places",
                                 "roaming", "picture", "size", "given_in"}):
        problems.append(f"{where}: does not know {', '.join(odd)}")
    words = {k: str(raw.get(k, "")).strip() for k in ("name", "opens", "out", "out_says")}
    problems += [f"{where}: needs {k!r}" for k, said in words.items() if not said]
    given_in = str(raw.get("given_in", "")).strip()
    needs, roaming = (tuple(map(str, raw.get(k) or ())) for k in ("needs", "roaming"))
    places = []
    for i, one in enumerate(raw.get("places") or ()):
        one = one if isinstance(one, dict) else {}
        at = one.get("at")
        if at is not None and not (isinstance(at, list) and len(at) == 2 and all(
                isinstance(n, int | float) and 0 <= n <= 1 for n in at)):
            problems.append(f"{where}: place {i + 1}: 'at' is two numbers from 0 to 1")
            at = None
        place = Place(*(str(one.get(k, "")).strip() for k in ("id", "name", "looks")),
                      scenes=tuple(map(str, one.get("scenes") or ())),
                      at=(float(at[0]), float(at[1])) if at else None,
                      told_by=tuple(map(str, one.get("told_by") or ())))
        if odd := sorted(set(one) - {"id", "name", "looks", "scenes", "at", "told_by"}):
            problems.append(f"{where}: place {i + 1} does not know {', '.join(odd)}")
        if not (place.id and place.name and place.looks):
            problems.append(f"{where}: place {i + 1} needs 'id', 'name' and 'looks'")
        places.append(place)
    picture, size = str(raw.get("picture", "")).strip(), raw.get("size") or [0, 0]
    if "/" in picture or "\\" in picture:
        problems.append(f"{where}: 'picture' is a file's name, beside the adventure's own")
    if bool(picture) != (isinstance(size, list) and len(size) == 2 and all(
            type(n) is int and n > 0 for n in size)):
        problems.append(f"{where}: a 'picture' and its 'size', two whole numbers, come together")
        size = [0, 0]
    if len({p.id for p in places}) < len(places) or not places:
        problems.append(f"{where}: needs places, each with its own 'id'")
    used = [s for p in places for s in p.scenes]
    named = [*used, *roaming, *needs, words["opens"], words["out"], given_in,
             *(s for p in places for s in p.told_by)]
    problems += [f"{where}: {s!r} is not a scene" for s in sorted({*named} - {*scenes}) if s]
    alone = [*used, *roaming, words["opens"], words["out"]]
    if twice := sorted({s for s in alone if alone.count(s) > 1}):
        problems.append(f"{where}: {', '.join(twice)} can only be in one place")
    follow = _follow(scenes, [*used, *roaming], {*alone, *needs, given_in})
    problems += [f"{where}: {s!r} roams, and is not a fight" for s in roaming
                 if s in scenes and not any(scenes[x].kind == "combat" for x in (
                     s, *(x for x, head in follow.items() if head == s)))]
    if len(problems) > before:
        return None
    town = Town(words["name"], words["opens"], words["out"], words["out_says"], needs,
                tuple(places), roaming, picture, (size[0], size[1]), given_in, follow)
    # Can everything be reached, and can the party leave?
    been = {town.opens}
    while more := {s for p in places if town.known(p, [*been]) for s in p.scenes} - been:
        been |= more
    if lost := sorted({*needs, *used} - been):
        problems.append(f"{where}: nothing ever tells the party of {', '.join(lost)}")
        return None
    return town


def shown(town: Town, been: Sequence[str], ways: Sequence[Door], here: str,
          notes: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """The map a player is shown. **Nothing of what waits anywhere**: a place is its name
    and its looks, and `notes` is what the party found out there itself."""
    out = []
    for place in town.places:
        option = next((n for n, d in enumerate(ways) if d.to in place.scenes), None)
        done = [s for s in place.scenes if s in been]
        why = ""
        if option is None:
            why = ("You have been all through it." if done and len(done) == len(place.scenes)
                   else "You know of nothing to do there.")
        out.append({"id": place.id, "name": place.name, "at": place.at, "known": True,
                    "been": bool(done), "looks": place.looks, "option": option, "why": why,
                    "notes": list(notes.get(place.id, ())), "kind": "place"})
    at = town.of(here)
    return {"title": town.name, "picture": town.picture, "size": list(town.size),
            "here": at.id if at else "", "places": out, "ways": []}
