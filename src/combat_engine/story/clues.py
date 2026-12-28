"""What the players have to work out, and what points them there. #1949.

Camille, 2026-12-23, on an article about writing mysteries:

> *"But I also like the advice here"*

The idea, in our words: players miss some of what they are shown, so whatever
they must work out wants at least three things pointing to it.

**A person says what has to be worked out and which lines point to it; code
proves the lines.** A clue is the adventure's own words, and it counts only if
those words are in something the players can be shown, no later than the scene
they need it for. What only the DM reads (`brief`, `hides`, `tactics`) is never
a clue.

It lives beside the module, in `modules/<id>/clues.json`, and play does not
read it yet.
"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .module import Module, Scene

ENOUGH = 3


@dataclass(frozen=True)
class Line:
    """One thing the players can be shown, and what it takes."""

    scene: str
    how: str
    text: str
    #: Nothing is rolled and nobody has to be asked.
    free: bool = False


def lines(scene: Scene) -> Iterator[Line]:
    """Everything in a scene that can reach the players."""
    def line(how: str, text: str, free: bool = False) -> Iterator[Line]:
        if text.strip():
            yield Line(scene.id, how, text, free)

    yield from line("read aloud", scene.seen, True)
    for d in scene.details:
        # Offered to the DM, who may leave it out.
        yield from line("if the DM works it in", d)
    for row in scene.lore:
        yield from line("known without a roll" if row.certain and not row.after
                        else f"{row.skill} roll", row.fact,
                        row.certain and not row.after)
    for npc in scene.npcs:
        yield from line(f"read aloud, if {npc.name} lived", npc.arrives)
        for k in npc.knows:
            yield from line(f"if they ask {npc.name}", k)
    for a in scene.affordances:
        yield from line(f"if they {a.what.split(';')[0]}", a.win)
        yield from line(f"if they fail to {a.what.split(';')[0]}", a.lose)
    for n in scene.notices:
        yield from line(f"{n.skill} roll" if n.dc else "read aloud", n.says, not n.dc)
        if n.tongue:
            yield from line(f"if a hero knows {n.tongue.language}", n.tongue.means)
    for foe in scene.foes:
        yield from line("when they come into the fight", foe.says)
    for f in scene.finds:
        yield from line(f"{f.skill} roll" if f.skill else "found afterwards",
                        f.says, not f.skill)
        if f.tongue:
            yield from line(f"if a hero knows {f.tongue.language}", f.tongue.means)
    for text in (scene.puzzle.clues if scene.puzzle else ()):
        yield from line("part of the puzzle", text, True)
    for skill in (*scene.primary, *scene.secondary):
        yield from line(f"{skill} in the challenge",
                        scene.means(skill, won=True))
    for got in scene.learns:
        yield from line(f"{got.at} successes in the challenge", got.says)


@dataclass(frozen=True)
class Finding:
    """One thing to work out, and the lines that were proved."""

    id: str
    what: str
    by: str
    clues: tuple[Line, ...]

    def worries(self) -> list[str]:
        """What is thin about it. Empty when it is sound."""
        out = []
        if len(self.clues) < ENOUGH:
            out.append(f"{len(self.clues)} of {ENOUGH} clues")
        if self.clues and not any(c.free for c in self.clues):
            out.append("every clue needs a roll or the right question")
        if len(self.clues) > 1 and len({c.scene for c in self.clues}) == 1:
            out.append("every clue is in one scene")
        return out


def order(module: Module) -> dict[str, int]:
    """How far into the adventure each scene can first be reached."""
    far = {module.start: 0}
    todo = deque([module.start])
    while todo:
        at = todo.popleft()
        scene = module.scenes[at]
        for to in (*scene.exits, scene.on_success, scene.on_failure,
                   *(a.leads_to for a in scene.affordances)):
            if to and to in module.scenes and to not in far:
                far[to] = far[at] + 1
                todo.append(to)
    return far


def _plain(text: str) -> str:
    return " ".join(text.lower().split())


def read(raw: list[dict], module: Module) -> list[Finding]:
    """The list, checked. Raises `ValueError` naming everything wrong."""
    far, out, wrong = order(module), [], []
    for row in raw:
        name, by = str(row.get("id", "")), str(row.get("by", ""))
        if not name or not row.get("what"):
            wrong.append(f"{name or 'one'} has no id or does not say what")
        if by not in module.scenes:
            wrong.append(f"{name}: there is no scene {by!r}")
            continue
        found: list[Line] = []
        for clue in row.get("clues", ()):
            at, says = str(clue.get("scene", "")), _plain(clue.get("says", ""))
            if at not in module.scenes or not says:
                wrong.append(f"{name}: a clue needs a scene and its words, "
                             f"not {clue!r}")
                continue
            hit = next((x for x in lines(module.scenes[at])
                        if says in _plain(x.text)), None)
            if hit is None:
                wrong.append(f"{name}: nothing the players are shown in {at} "
                             f"says {says!r}")
            elif far.get(at, len(far)) > far.get(by, 0):
                wrong.append(f"{name}: {at} comes after {by}, too late")
            elif hit in found:
                wrong.append(f"{name}: {says!r} is in a line already counted")
            else:
                found.append(hit)
        out.append(Finding(name, str(row.get("what", "")), by, tuple(found)))
    if wrong:
        raise ValueError("\n".join(wrong))
    return out


def load(path: Path, module: Module) -> list[Finding]:
    return read(json.loads(path.read_text()), module)
