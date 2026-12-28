"""What may break a rest in some places, by the page's own table. #2029.

A die is thrown each time the party rests there. A quiet rest can make the
next throw worse. **What happens happens once**, and the rest it breaks gives
nothing: a line is read and the party lies down again, or a scene is played
first and they go back to what they were doing.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from random import Random
from typing import Any

from . import asked

DIE = 20


@dataclass(frozen=True)
class Grips:
    """A spirit that gets into a hero, and strikes at a friend through them."""

    #: Its bonus against Will.
    attack: int
    #: What the players hear when it strikes, and not a word before that.
    says: str


@dataclass(frozen=True)
class Calls:
    """A noise that brings out whoever is in a room close by."""

    #: Where the party lies, and the room that hears it from there.
    rooms: tuple[tuple[str, str], ...]
    #: Read as they come, in place of what is seen on walking into their room.
    says: str

    def heard(self, at: str) -> str:
        return dict(self.rooms).get(at, "")


@dataclass(frozen=True)
class Event:
    """One line of the table, from `least` up to where the next begins."""

    least: int
    says: str
    #: Played there and then. It has no exits: the party goes on as it was.
    scene: str = ""
    #: Something tries to get into the hero with the lowest Will.
    grips: Grips | None = None
    #: The creatures of a room nearby come, and are fought where the party lay.
    calls: Calls | None = None
    #: Somebody who sells answers, until the party moves on.
    sells: asked.Sells | None = None


@dataclass(frozen=True)
class Unquiet:
    """One place and its table."""

    where: tuple[str, ...]
    events: tuple[Event, ...]
    #: Only a night there is thrown for.
    night: bool = False
    #: Added to the next throw by each quiet rest, until something happens.
    add: int = 0
    #: Thrown for only once one of these has been played: somebody has to
    #: know the party is there. Empty is from the start.
    after: tuple[str, ...] = ()

    def covers(self, scene: str) -> bool:
        return scene in self.where or any(e.scene == scene for e in self.events)


#: What a campaign keeps of one table: the throws made, what the next one
#: adds, and the `least` of each thing that has happened.
Kept = dict[str, Any]


def throw(
    table: Unquiet, kept: Kept, scene: str, *, night: bool,
    been: Collection[str], seed: int,
) -> tuple[Event | None, int]:
    """What this rest brings, and the number thrown, 0 for no throw at all."""
    if not table.covers(scene) or (table.night and not night) \
            or (table.after and not set(table.after) & set(been)):
        return None, 0
    kept["throws"] = kept.get("throws", 0) + 1
    done, add = kept.setdefault("done", []), kept.get("add", 0)
    rng = Random(f"{seed}:{kept['throws']}")
    lines = sorted(table.events, key=lambda e: e.least, reverse=True)
    # Met already some other way: on a road through town, say.
    done += [e.least for e in lines if e.scene and e.scene in been and e.least not in done]
    # One that has happened is thrown again, and never for ever: with enough
    # added, only the last line can come up.
    for _ in range(DIE):
        got = rng.randint(1, DIE) + add
        event = next((e for e in lines if got >= e.least), None)
        if event is None or event.least not in done:
            break
    else:
        event = None
    if event is None:
        kept["add"] = add + table.add
    else:
        kept["add"] = 0
        done.append(event.least)
    return event, got


def _read_grips(raw: Any, at: str, problems: list[str]) -> Grips | None:
    if not isinstance(raw, dict) or set(raw) != {"attack", "says"} \
            or type(raw["attack"]) is not int or not str(raw["says"]).strip():
        problems.append(f"{at}: 'grips' is its 'attack' against Will, and what it "
                        "'says' when it strikes")
        return None
    return Grips(raw["attack"], str(raw["says"]).strip())


def _read_calls(raw: Any, at: str, problems: list[str]) -> Calls | None:
    if not isinstance(raw, dict) or set(raw) != {"rooms", "says"} \
            or not isinstance(raw["rooms"], dict) or not raw["rooms"] \
            or not str(raw["says"]).strip():
        problems.append(f"{at}: 'calls' is its 'rooms', each room with the one that "
                        "hears it from there, and what it 'says' as they come")
        return None
    return Calls(tuple((str(k), str(v)) for k, v in raw["rooms"].items()),
                 str(raw["says"]).strip())


def read(raw: Any, where: str, problems: list[str]) -> Unquiet | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object")
        return None
    before = len(problems)
    events = []
    for i, one in enumerate(raw.get("events") or ()):
        at = f"{where}, event {i + 1}"
        one = one if isinstance(one, dict) else {}
        least, says = one.get("least"), str(one.get("says", "")).strip()
        if type(least) is not int or not 1 < least <= DIE:
            problems.append(f"{at}: 'least' is the lowest throw that brings it, "
                            f"from 2 to {DIE}")
        elif not says:
            problems.append(f"{at}: needs 'says', what the players are told")
        elif least in {e.least for e in events}:
            problems.append(f"{at}: two events start at {least}")
        else:
            events.append(Event(least, says, str(one.get("scene", "")).strip(),
                                _read_grips(one["grips"], at, problems)
                                if "grips" in one else None,
                                _read_calls(one["calls"], at, problems)
                                if "calls" in one else None,
                                asked.read(one["sells"], at, problems)
                                if "sells" in one else None))
    add, places = raw.get("add", 0), raw.get("where") or ()
    if type(add) is not int or add < 0:
        problems.append(f"{where}: 'add' is a whole number")
    if not isinstance(places, list) or not places or not raw.get("events"):
        problems.append(f"{where}: needs 'where', a list of scenes, and 'events'")
    elif astray := {r for e in events if e.calls for r, _ in e.calls.rooms} - set(places):
        problems.append(f"{where}: 'calls' from {sorted(astray)}, where it is not thrown")
    if len(problems) > before:
        return None
    return Unquiet(
        where=tuple(map(str, places)), events=tuple(events),
        night=bool(raw.get("night", False)), add=add,
        after=tuple(map(str, raw.get("after") or ())))
