"""What a creature's paper mini is made of: an outline, a head, and its real gear.

The page draws; this only says which parts. Nothing here is a rule, and nothing here is
a name: an outline is a plain word (`snake`, `person`) and everything else is a ref or a
word off a mechanical table.

`mini_shapes.tsv` holds one line per monster ref. Its last column says how the answer is
known, so a weak one can be found again and looked up:

* `t` -- the card settles it: its keywords, attacks or description.
* `b` -- a book describes the creature. `w` -- a web page does.
* `k` -- recognised, with no source found. `u` -- a guess.

`forms.tsv` holds one line per power that changes how somebody looks: its ref, which of
the card's shapes (`-` for the only one), the outline, the head and the skin. A `-` in
one of those three leaves it alone, so somebody given only a head still holds their sword.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from combat_engine.db import game
from combat_engine.engine import query
from combat_engine.engine.components import Barrier, Gear, Ident, Powers, Weapon
from combat_engine.engine.ecs import World
from combat_engine.engine.events import (
    ActionSpent,
    EffectApplied,
    EffectExpired,
    EffectSuspended,
    Event,
    Note,
    PowerResolved,
    Transformed,
    TurnEnd,
    WeaponHeld,
)

from . import dto

SHAPES = Path(__file__).with_name("mini_shapes.tsv")
FORMS = Path(__file__).with_name("forms.tsv")

#: What a `beast` may be drawn as, the first until a player picks. A card that says only
#: "an animal" leaves it to whoever turns into it.
BEASTS = ("wolf", "cat", "bear", "boar", "horse", "bull", "rat")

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
def forms() -> dict[tuple[str, str], tuple[str, str, str]]:
    """Outline, head and skin, by the power's ref and the card's word for the shape."""
    out = {}
    for line in FORMS.read_text().splitlines():
        ref, word, *looks = line.split("\t")
        shape, head, coat = ("" if x == "-" else x for x in looks)
        out[ref, "" if word == "-" else word] = (shape, head, coat)
    return out


def form_of(world: World, eid: int) -> tuple[str, str, str] | None:
    """What this creature has been turned into, if anything: the last of them to land.

    A form is laid by `Cast.form`, or is the plain hold a power leaves under its own ref.
    What else the power gives has more words in its label, and is looked at only where
    `forms.tsv` names those words.
    """
    for eff in reversed(world.effects.of(eid)):
        ref = eff.by or eff.label
        if eff.suspended:
            continue
        word = eff.label.removeprefix(ref).removesuffix(" form").strip()
        found = forms().get((ref, word)) or (
            forms().get((ref, "")) if eff.is_form or eff.label == ref else None)
        if found:
            return found
    return None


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
    # Whoever has thrown the last of them has nothing left in that hand.
    held = [_weapon(w) for w in gear.held if gear.thrown_left.get(w.ref, 1) > 0]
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
    known = world.get(eid, Powers)
    beasts = [] if ref.startswith("m") or known is None or not any(
        forms().get((r, ""), ("",))[0] == "beast" for r in known.all) else list(BEASTS)
    form = form_of(world, eid) or ("", "", "")
    if form[0]:
        # The whole body, with whatever it wore and held gone into it. A ghost of
        # somebody still has their face.
        return dto.MiniDTO(shape=form[0], coat=form[2], beasts=beasts,
                           head=head if form[0] == "ghost" else "")
    return dto.MiniDTO(
        shape=shape,
        head=form[1] or head,
        coat=form[2],
        beasts=beasts,
        armour=armour,
        shield=shield or gear.shield,
        cloak="neck" in gear.worn,
        helm="head" in gear.worn,
        held=held,
        stowed=stowed,
        throws=throws(ref) if ref.startswith("m") else "",
    )


#: After which events to look. One is enough for each way a mini can change: a weapon let
#: go of or knocked away is only a `Note`. Looking after every event is ten times the work.
LOOK_AFTER = (WeaponHeld, Note, PowerResolved, ActionSpent, EffectApplied, EffectExpired,
              EffectSuspended, Transformed, TurnEnd)


class Watch:
    """Remembers after which event a creature's mini became another one. #2330.

    The page gets one picture of the board for a whole run of turns. Without this, somebody
    who drew a sword and swung it swung with an empty hand until everybody had moved.
    """

    def __init__(self, world: World) -> None:
        self.world = world
        self.known = {eid: self._key(eid) for eid, _ in world.each(Ident)}
        #: The minis that changed, by the event's number.
        self.after: dict[int, dict[int, dto.MiniDTO]] = {}
        for kind in LOOK_AFTER:
            world.bus.on(kind, self._look, late=True)

    def _key(self, eid: int) -> tuple:
        """What `mini` reads of it that can change in a fight, and cheaper than drawing."""
        gear, ident = self.world.get(eid, Gear) or Gear(), self.world.need(eid, Ident)
        return (ident.ref, form_of(self.world, eid), gear.armour, gear.shield,
                tuple(w.ref for w in gear.weapons), tuple(sorted(gear.stowed)),
                tuple(ref for ref, left in gear.thrown_left.items() if left <= 0))

    def _look(self, ev: Event) -> None:
        for eid, _ in list(self.world.each(Ident)):
            now = self._key(eid)
            if self.known.get(eid, now) != now:
                self.after.setdefault(ev.seq, {})[eid] = mini(self.world, eid)
            self.known[eid] = now
