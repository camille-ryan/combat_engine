"""Which of a hero's choices its gear can use, why not, and what would fix it. #1950.

**No power is hidden from a player.** Camille, 2026-12-23:

> *"I'm not sure about the decision to hide incompatible powers. There needs to be a
> path for characters to take the exotic weapon feats and power chains."*

So one the hero's weapon cannot make is shown greyed, with the reason and the way in.
Whether it works is always `chargen.gear_cost`'s answer, which asks the row itself.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import replace
from functools import cache

from combat_engine import chargen
from combat_engine.chargen.choices import feat_gates
from combat_engine.engine import World
from combat_engine.engine.components import Gear, Weapon
from combat_engine.engine.dsl import get
from combat_engine.engine.events import Bus
from combat_engine.engine.grid import Grid
from combat_engine.engine.rng import Rng
from combat_engine.story import Sheet, maker

from . import dto
from .wire import Wire


def blank_world(seed: int) -> World:
    return World(bus=Bus(), grid=Grid(8, 8), rng=Rng(seed))


def words(arm: Weapon) -> str:
    return arm.slug.replace("-", " ")


def a(word: str) -> str:
    return f"{'an' if word[:1] in 'aeiou' else 'a'} {word}"


def listed(things: list[str], last: str = "and") -> str:
    return things[0] if len(things) < 2 else f"{', '.join(things[:-1])} {last} {things[-1]}"


def facts(arm: Weapon) -> str:
    said = [f"{arm.damage} damage", f"+{arm.proficiency} to hit",
            f"range {arm.ranged[0]}" if arm.ranged else (arm.hands or "one-handed")]
    if arm.reach > 1:
        said.append(f"reach {arm.reach}")
    more = sorted(p for p in arm.properties
                  if p not in (arm.hands, "reach", "small") and p != arm.group)
    return ", ".join(said) + f". {', '.join([arm.group, *more]).capitalize()}."


#: What each property of a better implement does, for heroes up to level 10. #2122.
#: `engine/equipment.py` pays them.
DOES = {
    "accurate": "+1 to hit",
    "distant": "+2 squares of range",
    "shielding": "a hit gives you +1 to Armor and Reflex for a turn",
    "unstoppable": "+1 to hit against Fortitude",
    "undeniable": "+1 to hit against Will",
    "unerring": "+1 to hit against Reflex",
    "empowered_crit": "critical hits deal 1d10 more damage",
    "forceful": "pushes, pulls and slides go 1 square farther",
    "deadly": "+1 damage",
    "mobile": "after a hit you can shift as a minor action",
    "blinking": "a hit with a teleportation power hides you for a turn",
    "reaching": "+1 reach in melee",
}


def implement_facts(ref: str) -> str:
    said = [f"+2 {p.partition(':')[2]} damage" if p.startswith("energized:") else DOES[p]
            for p in chargen.SUPERIOR_IMPLEMENTS[ref]]
    line = ", ".join(said)
    return f"{line[0].upper()}{line[1:]}."


def hands(gear: Gear) -> list[str]:
    """What is in the hero's hands, in words."""
    held = [words(w) for w in gear.held if not w.worn]
    # The plain one is still worn beside a better one of its kind: said once.
    held += dict.fromkeys(words(w) for w in gear.held if w.worn)
    if gear.shield:
        held.append("heavy shield" if gear.shield == 2 else "light shield")
    if len(held) == 2 and held[0] == held[1]:
        return [f"two {held[0]}s"]
    return [a(h) for h in held]


def works(ref: str, arms: Iterable[Weapon], shield: int = 0,
          counts_as: Iterable[tuple[str, str]] = (), belt: Iterable[Weapon] = (),
          under: int = chargen.NEVER) -> bool:
    return chargen.gear_cost(ref, list(arms), list(belt), shield, counts_as) < under


def in_play(ref: str, gear: Gear) -> bool:
    """Can the finished hero use it, with one draw if need be?"""
    belt = [w for w in gear.weapons if w.ref in gear.stowed]
    held = [w for w in gear.weapons if w.ref not in gear.stowed]
    return works(ref, held, gear.shield, gear.counts_as, belt)


@cache
def makers_of(ref: str) -> frozenset[str]:
    """The printed weapons that can make this power on their own."""
    return frozenset(w.ref for w in chargen.PRINTED.values()
                     if w.ref in chargen._bought_weapons() and works(ref, [w]))


@cache
def needs(ref: str) -> str:
    """What the power asks for, in words."""
    alone = [chargen.PRINTED[r] for r in makers_of(ref)]
    if not alone:
        spare = next(w for w in chargen.PRINTED.values() if w.slug == "short-sword")
        if works(ref, [spare, spare]):
            return "a weapon in each hand"
        if works(ref, [spare], 2):
            return "a shield"
        return "gear you cannot start with"
    if all(not works(ref, [w], 2) for w in alone if w.hands == "one-handed") and any(
            w.hands == "one-handed" for w in alone):
        return "a free hand"
    groups = sorted({w.group for w in alone if w.group})
    if len(alone) <= 3:
        return listed(sorted(a(words(w)) for w in alone), "or")
    if len(groups) <= 4:
        return listed([a(g) for g in groups], "or")
    for said, true in (
        ("a two-handed weapon", lambda w: w.hands == "two-handed"),
        ("a one-handed weapon", lambda w: w.hands == "one-handed"),
        ("a melee weapon", lambda w: not w.ranged),
        ("a ranged weapon", lambda w: bool(w.ranged)),
    ):
        if all(true(w) for w in alone):
            return said
    return "a different weapon"


class Fixer:
    """What would make a power usable, for one draft."""

    def __init__(self, sheet: Sheet, gear: Gear, slots: dict[str, maker.Question],
                 picked: dict[str, str], answers: dict[str, str], wire: Wire) -> None:
        self.sheet, self.gear, self.wire, self.answers = sheet, gear, wire, answers
        self._gear: dict[str, Gear] = {}
        # The build before any hand was kept free, or no fix could bring a shield.
        who = sheet.character
        self.line, self.build = who.line, chargen.build_of(sheet.cls, sheet.build, sheet.chassis)
        self.options = {k: [o.ref for o in slots[f"arms:{k}:0"].options]
                        for k in ("main", "off", "far") if f"arms:{k}:0" in slots}
        if "main" in self.options:
            # What the build starts with is the first thing to go back to.
            usual = slots["arms:main:0"].dealt
            self.options["main"].sort(key=lambda r: r != usual)
        self.now = {k: picked.get(f"arms:{k}:0", maker.NONE) for k in ("main", "off", "far")}
        self.unknown = maker.untrained(self.line, self.build, sheet.race)
        feats = [k for k in slots if k.startswith("feat:")]
        # The pick least likely to be missed: one not made yet, else the last.
        self.feat_slot = next((k for k in feats if k not in answers), (feats or [""])[-1])
        self.feats = [o.ref for o in slots[self.feat_slot].options] if self.feat_slot else []

    def _sets(self) -> Iterator[dict[str, str]]:
        """Other ways to start, the smallest change first."""
        off, far = self.options.get("off", []), self.options.get("far", [])
        for o in off:
            yield {**self.now, "off": o}
        for f in far:
            yield {**self.now, "far": f}
        for m in self.options.get("main", []):
            yield {**self.now, "main": m, "off": maker.NONE}
        one = [m for m in self.options.get("main", [])
               if m in chargen.PRINTED and chargen.PRINTED[m].hands == "one-handed"]
        light = [w.ref for w in chargen.trained_arms(self.line, self.build, self.sheet.race)
                 if "off-hand" in w.properties and not w.ranged]
        if one and light:
            yield {**self.now, "main": one[0], "off": light[0]}

    def _shield(self, arms: list[Weapon], chosen: bool = False) -> int:
        return chargen._shield_for(self.line, arms, self.build.free_hand, chosen)

    def weapon(self, ref: str) -> dto.HeroFixDTO | None:
        # One that is ready at once, before one that takes a draw first.
        return self._weapon(ref, 1) or self._weapon(ref, chargen.NEVER)

    def _weapon(self, ref: str, under: int) -> dto.HeroFixDTO | None:
        for way in self._sets():
            chosen = [r for r in (way["main"], way["off"], way["far"]) if r != maker.NONE]
            if not chosen or way == self.now:
                continue
            arms = chargen.starting_arms(self.line, self.build, self.sheet.race, chosen)
            shield = 0 if chargen.EMPTY_HAND in chosen else self._shield(
                arms, chargen.LIGHT_SHIELD in chosen)
            if chargen.LIGHT_SHIELD in chosen:
                shield = min(shield, 1)
            if not works(ref, arms, shield, self.build.counts_as, under=under):
                continue
            moved = {k: v for k, v in way.items() if v != self.now[k]}
            if set(moved) == {"far"}:
                label = f"Carry {a(words(chargen.PRINTED[way['far']]))}"
            else:
                held = [a(words(chargen.PRINTED[r])) for r in (way["main"], way["off"])
                        if r in chargen.PRINTED]
                if way["off"] == chargen.EMPTY_HAND:
                    held.append("a free hand")
                if shield:
                    held.append("a shield")
                label = f"Start with {listed(held)}"
            # An empty answer takes a pick back: a two-handed weapon has no other hand.
            first = chargen.PRINTED.get(way["main"])
            two = first is not None and first.hands != "one-handed"
            return dto.HeroFixDTO(label=label, answers={
                f"arms:{k}:0": "" if k == "off" and two else v for k, v in moved.items()})
        return None

    def _with(self, ref: str, feat: str, weapon: str = "") -> bool:
        """Does taking the feat really do it? Only a hero built with it can say."""
        return in_play(ref, self._gear_with(feat, ref, weapon=weapon))

    def opened_by(self, feat: str, powers: Iterable[str]) -> list[str]:
        """The powers the feat's own weapon makes usable, of those that are not."""
        row = get(feat)
        arms = set(row.proficiency) if row is not None else set()
        mine = [p for p in powers if arms & makers_of(p)]
        if mine and feat not in self._gear:
            self._gear[feat] = self._gear_with(feat)
        return [p for p in mine if in_play(p, self._gear[feat])]

    def _gear_with(self, feat: str, *more: str, weapon: str = "") -> Gear:
        who = self.sheet.character
        at = int(self.feat_slot.split(":")[1])
        feats = [*who.feats[:at], feat, *who.feats[at + 1:]]
        # A weapon a player takes a feat for is held, as the hero maker has it: the
        # new feat's is, and that of the feat it replaces no longer.
        gone = {f"hold:{w.ref}" for w in chargen.proficiency(who.feats[at:at + 1])}
        gone |= {f"hold:{p.rsplit(':', 1)[1]}" for p in who.choices_pinned
                 for f in who.feats[at:at + 1] if p.startswith(f"option:{f}:")}
        new = [w.ref for w in chargen.proficiency([feat])] + ([weapon] if weapon else [])
        holds = {f"hold:{r}" for r in new if f"arms:{maker.job_of(r)}:0" not in self.answers}
        pins = {p for p in who.choices_pinned if p not in gone} | holds
        if weapon:
            mine = f"option:{feat}:"
            pins = {p for p in pins if not p.startswith(mine)}
            pins.add(mine + weapon)
        world = blank_world(0)
        eid = chargen.spawn(world, replace(
            who, feats=feats, powers=[*who.powers, *more],
            choices_pinned=tuple(sorted(pins))), (3, 3))
        return world.need(eid, Gear)

    def feat(self, ref: str) -> dto.HeroFixDTO | None:
        opens = makers_of(ref)
        for feat in self.feats:
            row = get(feat)
            if row is None or not row.proficiency:
                continue
            shield = needs(ref) == "a shield" and chargen.armour_opened([feat])[1] > 0
            if (shield or opens & set(row.proficiency)) and self._with(ref, feat):
                return dto.HeroFixDTO(label=f"Take the feat: {self.wire.power(feat)}",
                                      answers={self.feat_slot: feat})
        # No feat is made for that weapon: one that opens any single weapon.
        for feat in (f for f in maker.ANY_WEAPON if f in self.feats):
            for arm in self.unknown:
                if arm in opens and self._with(ref, feat, arm):
                    return dto.HeroFixDTO(
                        label=f"Learn the {words(chargen.PRINTED[arm])}:"
                              f" {self.wire.power(feat)}",
                        answers={self.feat_slot: feat, f"opens:{feat}:0": arm})
        return None

    def why(self, ref: str) -> tuple[str, list[dto.HeroFixDTO]]:
        """`("", [])` for a power this hero can use."""
        if in_play(ref, self.gear):
            return "", []
        held = hands(self.gear)
        have = f"You hold {listed(held)}." if held else "Your hands are empty."
        fixes = [f for f in (self.weapon(ref), self.feat(ref)) if f is not None]
        stuck = "" if fixes else " Nothing you can pick right now would fix it."
        return f"Needs {needs(ref)}. {have}{stuck}", fixes


# ------------------------------------------------------------- feat chains


def _atoms(node: object) -> Iterator[tuple[str, object]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("all", "any"):
                for one in value:
                    yield from _atoms(one)
            else:
                yield key, value


@cache
def follows() -> dict[str, tuple[str, ...]]:
    """Each feat that leads to others, and which."""
    out: dict[str, list[str]] = {}
    for ref, gate in feat_gates().items():
        row = get(ref)
        # The card a feat hands over sits in the same table under a suffix.
        if row is None or row.unfinished or not ref[1:].isdigit():
            continue
        for key, value in _atoms(gate):
            if key == "ref" and str(value).startswith("f"):
                out.setdefault(str(value), []).append(ref)
    return {k: tuple(v) for k, v in out.items()}


def leads(feat: str, powers: Iterable[str], fixer: Fixer) -> list[str]:
    """What taking this feat opens up: later feats, and powers its weapon can make."""
    out = []
    wire = fixer.wire
    gates = feat_gates()
    then = []
    for ref in follows().get(feat, ()):
        at = max((int(str(v)) for k, v in _atoms(gates[ref]) if k == "level"), default=1)
        then.append(wire.power(ref) + (f" (level {at})" if at > 1 else ""))
    if then:
        out.append(f"Leads to these feats: {', '.join(then)}.")
    made = [wire.power(p) for p in fixer.opened_by(feat, powers)]
    if made:
        out.append(f"Opens these powers: {', '.join(made)}.")
    return out


def teaches(feat: str) -> str:
    """What gear a feat lets its owner use, in our words."""
    row = get(feat)
    arms = [words(chargen.PRINTED[r]) for r in (row.proficiency if row else ())
            if r in chargen.PRINTED]
    armour, shield = chargen.armour_opened([feat])
    arms += [f"{kind} armor" for kind in sorted(armour)]
    if shield:
        arms.append("heavy shield" if shield > 1 else "light shield")
    return f"You learn to use: {', '.join(arms)}." if arms else ""


def after(feat: str, taken: Iterable[str]) -> str:
    """The feat already taken that this one builds on."""
    return next((t for t in taken if feat in follows().get(t, ())), "")


def sort_of(feat: str) -> str:
    """Which shelf of the list a feat goes on."""
    row = get(feat)
    if row is not None and any(w in chargen.PRINTED for w in row.proficiency):
        return "Opens a weapon"
    keys = {k for k, _ in _atoms(feat_gates().get(feat))}
    for key, said in (("race", "For your ancestry"), ("class", "For your class"),
                      ("ref", "Builds on what you have"), ("skill", "For a skill"),
                      ("ability", "For a high ability")):
        if key in keys:
            return said
    return "For anyone"
