"""What a creature's paper mini is made of: an outline, a head, and its real gear.

The page draws; this only says which parts. Nothing here is a rule, and nothing here is
a name: an outline is a plain word (`snake`, `person`) and everything else is a ref or a
word off a mechanical table.

`mini_shapes.tsv` holds one line per monster ref. Its last column says how the answer is
known, so a weak one can be found again and looked up:

* `t` -- the card settles it: its keywords, attacks or description.
* `b` -- a book describes the creature. `w` -- a web page does.
* `k` -- recognised, with no source found. `u` -- a guess.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from combat_engine.db import game
from combat_engine.engine import query
from combat_engine.engine.components import Barrier, Gear, Ident, Weapon
from combat_engine.engine.ecs import World

from . import dto

SHAPES = Path(__file__).with_name("mini_shapes.tsv")

#: The reaches that leave the hand.
FAR = ("ranged", "area_burst", "close_blast")

#: Which head a playable race wears, by race ref. One missing here is drawn as `human`.
HEADS = {
    "dwarf": ("r2", "r42", "r54", "r55"),
    "elf": ("r3", "r4", "r6", "r16", "r17", "r18", "r56", "r57", "r58", "r59", "r61", "r64"),
    "small": ("r5", "r20", "r66", "r69"),
    "lizard": ("r1", "r23", "r67", "r68"),
    "goblin": ("r10", "r21", "r22"),
    "orc": ("r25", "r36"),
    "horned": ("r8", "r62"),
    "pale": ("r14", "r26", "r47", "r52", "r53"),
    "stone": ("r28", "r49"),
    "plant": ("r44", "r60"),
    "dog": ("r19",),
    "bull": ("r24",),
    "frog": ("r41",),
    "bird": ("r43",),
    "insect": ("r51",),
}
HEAD_OF = {race: head for head, races in HEADS.items() for race in races}


@cache
def shapes() -> dict[str, tuple[str, str]]:
    """Outline and head, by monster ref."""
    out = {}
    for line in SHAPES.read_text().splitlines():
        ref, shape, head, _known = line.split("\t")
        out[ref] = (shape, "" if head == "-" else head)
    return out


@cache
def _hands() -> dict[str, str]:
    """`one-handed` or `two-handed`, by weapon slug. A monster's weapon does not say."""
    return dict(game().execute("SELECT slug, hands FROM weapon WHERE slug IS NOT NULL").fetchall())


@cache
def _worn(ref: str) -> tuple[str, int, tuple[str, ...]]:
    """A monster's printed armour, shield and focuses.

    Off its equipment line and not `Gear`, which leaves a monster in cloth and drops its
    focus: the printed numbers already count both, so the board never needed to know.
    """
    from combat_engine.content.loader import load

    armour, shield, focus = "", 0, []
    try:
        printed = json.loads(load(ref).row.get("equipment") or "[]")
    except KeyError:
        return armour, shield, ()
    for piece in printed:
        if piece["kind"] == "armour":
            armour = piece["slug"]
        elif piece["kind"] == "shield":
            shield = 2 if piece["slug"] == "heavy" else 1
        elif piece["kind"] == "implement":
            focus.append(piece["slug"].replace(" ", "-"))
    return armour, shield, tuple(focus)


@cache
def throws(ref: str) -> str:
    """The damage type of a monster's attack from afar, its at-will before any other."""
    from combat_engine.content.loader import load
    from combat_engine.engine.dsl import get
    from combat_engine.engine.types import DamageType, Usage

    try:
        rows = [get(p["ref"]) for p in load(ref).abilities]
    except KeyError:
        return ""
    far = []
    for p in rows:
        if p is None or p.reach is None or p.reach.kind not in FAR:
            continue
        words = {str(k) for k in p.keywords or ()}
        kind = next((d.value for d in DamageType if d.value in words), "")
        if kind or p.attack:
            far.append((p.usage is not Usage.AT_WILL, kind or "plain"))
    return min(far, key=lambda f: f[0])[1] if far else ""


def _weapon(weapon: Weapon) -> dto.MiniWeaponDTO:
    return dto.MiniWeaponDTO(
        slug=weapon.slug, group=weapon.group, hands=weapon.hands or _hands().get(weapon.slug, "")
    )


def mini(world: World, eid: int) -> dto.MiniDTO:
    ref = world.need(eid, Ident).ref
    if world.get(eid, Barrier) is not None:
        # `bars:` is a scene's gate, across a gap. Any other is a wall a power raised.
        return dto.MiniDTO(shape="gate" if ref == "bars:" else "wall")
    gear = world.get(eid, Gear) or Gear()
    held = [_weapon(w) for w in gear.held]
    stowed = [_weapon(w) for w in gear.weapons if w.ref in gear.stowed]
    if ref.startswith("m"):
        shape, head = shapes().get(ref, ("", ""))
        armour, shield, focus = _worn(ref)
        held += [dto.MiniWeaponDTO(slug=f, group="implement") for f in focus]
    else:
        shape, head = "person", HEAD_OF.get(query.race_of(world, eid), "human")
        armour, shield = gear.armour, gear.shield
    # A focus is held as well as a weapon. The weapon goes in the front hand.
    held.sort(key=lambda w: w.group == "implement")
    return dto.MiniDTO(
        shape=shape,
        head=head,
        armour=armour,
        shield=shield or gear.shield,
        cloak="neck" in gear.worn,
        helm="head" in gear.worn,
        held=held,
        stowed=stowed,
        throws=throws(ref) if ref.startswith("m") else "",
    )
