"""The powers a hero starts with before picking any: by class, by kind of it, by build.

Read off a board, from a hero who has them. Every kind of every class takes seconds, and
the first page shows all the classes, so what a class and a kind give is kept in
`starting.tsv`. `drivers.py starting_powers` holds the file to the board. After a change
to what a class starts with, write it again:

    uv run python -m combat_engine.api.starting
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from combat_engine import chargen
from combat_engine.engine.components import Powers
from combat_engine.engine.dsl import get
from combat_engine.engine.types import ActionType
from combat_engine.story import fielded

KEPT = Path(__file__).with_name("starting.tsv")


@cache
def begins(cls: str, build: str, chassis: str) -> frozenset[str]:
    """The powers a hero of this kind has before picking any, off a board."""
    world, eid = fielded(chargen.Character(cls, 1, build=build, chassis=chassis, race="r7",
                                           feats=["f44"]))
    return frozenset(
        r for r in world.need(eid, Powers).known
        if r.startswith(("cf:", "p")) and (row := get(r)) is not None
        and row.action is not ActionType.NONE
        and (r.startswith("cf:") or not row.cls or not row.level))


def kinds(cls: str) -> tuple[str, ...]:
    return chargen.declared_chassis(cls) or (chargen.chassis_of(cls),)


def _every_build(cls: str, chassis: str) -> frozenset[str]:
    return frozenset.intersection(
        *(begins(cls, leg.name, chassis) for leg in chargen.legs_for(cls, chassis)))


def worked_out(cls: str) -> dict[str, list[str]]:
    """What every hero of this class starts with, under `""`, and what one kind adds."""
    by_kind = {kind: _every_build(cls, kind) for kind in kinds(cls)}
    shared = frozenset.intersection(*by_kind.values())
    return {"": sorted(shared), **{k: sorted(has - shared) for k, has in by_kind.items()}}


@cache
def _kept() -> dict[tuple[str, str], list[str]]:
    lines = (line.split("\t") for line in KEPT.read_text().splitlines() if line)
    return {(cls, "" if kind == "-" else kind): refs.split() for cls, kind, refs in lines}


def of_class(cls: str) -> list[str]:
    return _kept().get((cls, ""), [])


def of_kind(cls: str, chassis: str) -> list[str]:
    return _kept().get((cls, chassis), [])


def of_build(cls: str, build: str, chassis: str) -> list[str]:
    """What this build has that its class and kind have not said already. #2346."""
    chassis = chassis or chargen.chassis_of(cls)
    return sorted(begins(cls, build, chassis) - {*of_class(cls), *of_kind(cls, chassis)})


def write() -> None:
    KEPT.write_text("".join(
        f"{cls}\t{kind or '-'}\t{' '.join(refs)}\n"
        for cls in sorted(chargen.CLASSES) for kind, refs in worked_out(cls).items() if refs))
    _kept.cache_clear()


if __name__ == "__main__":
    write()
