"""Making a hero on a page: every step at once, with the suggested picks filled in. #1950.

`story/maker.interview` asks one question at a time and takes an index back. Here it runs
to the end on every call, answering with what the player picked and with its own suggestion
for the rest. So nothing is held open between requests, going back is only sending
different answers, and there is a whole hero to show from the first click.
"""

from __future__ import annotations

from collections import Counter
from functools import cache

from combat_engine import chargen
from combat_engine.db import localisation
from combat_engine.engine import World
from combat_engine.engine.components import Gear, Health, Skills
from combat_engine.engine.dsl import get
from combat_engine.engine.events import Bus
from combat_engine.engine.grid import Grid
from combat_engine.engine.query import defence, speed
from combat_engine.engine.rng import Rng
from combat_engine.engine.types import Ability, Defense
from combat_engine.story import Party, Sheet, maker
from combat_engine.story import save as saves

from . import dto
from .mini import mini
from .wire import Wire, names_enabled

#: The steps in the order a player takes them, with the questions each one holds.
STEPS = (
    ("class", "Class", ("class",)),
    ("build", "Build", ("chassis", "build")),
    ("race", "People", ("race",)),
    ("ability", "Ability scores", ("ability",)),
    ("skill", "Skills", ("skill",)),
    ("power", "Powers", ("power",)),
    ("feat", "Feats", ("feat",)),
    ("item", "Gear", ("item",)),
)

#: Which jobs a group wants filled first.
ROLES = ("defender", "leader", "striker", "controller")

JOBS = {
    "defender": "Stands in front and holds enemies there.",
    "leader": "Heals friends and makes them better.",
    "striker": "Hurts one enemy badly.",
    "controller": "Hits many enemies, or gets in their way.",
}

ABILITIES = {
    "str": "Strength", "con": "Constitution", "dex": "Dexterity",
    "int": "Intelligence", "wis": "Wisdom", "cha": "Charisma",
}

OFTEN = {
    "at-will": ("every turn", "You can use these again and again."),
    "encounter": ("once each fight", "Back after a short rest."),
    "daily": ("once each day", "Back after a long rest."),
    "utility": ("to help", "These help you or your friends."),
}


def suggested_class(party: Party) -> tuple[str, str]:
    """The class to offer first, and why, by which jobs the group has filled."""
    have = [chargen.CLASSES[s.cls].role for s in party.sheets if s.cls in chargen.CLASSES]
    taken = {s.cls for s in party.sheets}
    role = next((r for r in ROLES if r not in have), "")
    # The book doubles up on defender first, then striker.
    want = role or min(("defender", "striker"), key=have.count)
    cls = next((c for c, line in chargen.CLASSES.items()
                if line.role == want and c not in taken), "fighter")
    if not have:
        return cls, "Pick the one you like. Every group needs somebody in front."
    if role:
        return cls, f"Your group has no {role} yet, so one is suggested."
    return cls, f"Your group has every job filled. A second {want} helps most."


def _group(name: str) -> tuple[Party, list[saves.Persona]]:
    """A saved group, or an empty one nobody has saved yet."""
    if not name.strip() or not saves.party_path(name).exists():
        return Party(), []
    return saves.load_party(name), saves.load_personas(name)


class _Asked:
    """Every question of one run, and what it was answered."""

    def __init__(self, answers: dict[str, str], cls: str) -> None:
        self.answers = answers
        self.cls = cls
        self.seen: Counter[str] = Counter()
        self.slots: list[tuple[str, maker.Question, int, int]] = []

    def __call__(self, q: maker.Question) -> int:
        kind = ":".join(str(w) for w in (q.key, q.kind, q.level or "") if w)
        slot = f"{kind}:{self.seen[kind]}"
        self.seen[kind] += 1
        refs = [o.ref for o in q.options]
        first = refs.index(self.cls) if q.key == "class" and self.cls in refs else q.default
        said = self.answers.get(slot, "")
        took = refs.index(said) if said in refs else first
        q.meant = said in refs
        self.slots.append((slot, q, took, first))
        return took

    @property
    def standing(self) -> dict[str, str]:
        return {slot: self.answers[slot] for slot, q, took, _ in self.slots
                if self.answers.get(slot) == q.options[took].ref}


def _run(level: int, seed: int, party: Party, answers: dict[str, str]) -> tuple[Sheet, _Asked]:
    import combat_engine.content  # noqa: F401 -- registers the rows

    asked = _Asked(answers, suggested_class(party)[0])
    return maker.interview(asked, level=level, seed=seed, show=None), asked


# ---------------------------------------------------------------- words


def _printed(ref: str) -> str:
    """A row's whole printed text, or `""` with names off or none on this machine."""
    if not names_enabled():
        return ""
    return str((localisation().get(ref) or {}).get("rules_text") or "").strip()


def _title(word: str) -> str:
    return word.replace("-", " ").capitalize()


def _power(ref: str) -> tuple[str, str]:
    row = get(ref)
    if row is None:
        return "", _printed(ref)
    facts = [str(row.reach)] if row.reach is not None else []
    if row.attack is not None:
        by = row.attack.ability
        facts.append(
            f"{ABILITIES.get(by.value, '')} against {row.attack.vs.value.upper()}".strip()
            if isinstance(by, Ability) else f"against {row.attack.vs.value.upper()}")
    facts.append(f"{str(row.action).replace('_', ' ')} action")
    return ", ".join(facts), _printed(ref)


def _race(ref: str) -> tuple[str, str]:
    line = chargen.RACES[ref]
    ups = [f"+2 {ABILITIES[a.value]}" for a in line.fixed]
    if line.choices:
        ups.append("+2 " + " or ".join(ABILITIES[a.value] for a in line.choices))
    facts = f"{', '.join(ups)}. Speed {line.speed}. {line.size.value.capitalize()}."
    table = localisation() if names_enabled() else {}
    traits = []
    for at in range(20):
        row = table.get(f"rt:{ref}-t{at}") or {}
        if row.get("rules_text"):
            traits.append(f"{row.get('name') or ''}: {row['rules_text']}".lstrip(": "))
    return facts, "\n".join(traits)


def _item(ref: str) -> tuple[str, str]:
    blocks = [_printed(f"{ref}{kind}{n}") for kind in "xp" for n in range(1, 6)]
    return "", "\n".join(b for b in blocks if b)


@cache
def _class_mini(cls: str) -> dto.MiniDTO:
    """A class with the gear its page starts it on, and nothing a feat handed over."""
    world = _world(0)
    eid = chargen.spawn(world, chargen.Character(cls, 1), (3, 3))
    line, build, gear = chargen.CLASSES[cls], chargen.build_of(cls), world.need(eid, Gear)
    gear.weapons = chargen.starting_arms(line, build)
    gear.stowed = set()
    gear.shield = chargen._shield_for(line, gear.weapons, build.free_hand)
    return mini(world, eid)


def _option(q: maker.Question, option: maker.Option, cls: str, wire: Wire,
            trained: set[str]) -> dto.HeroOptionDTO:
    ref = option.ref
    label, facts, text, face, suits = ref, "", "", None, True
    if q.key == "class":
        role = chargen.CLASSES[ref].role
        label, facts, face = _title(ref), f"{role.capitalize()}. {JOBS[role]}", _class_mini(ref)
    elif q.key == "chassis":
        label = _title(wire.build(cls, ref)) if wire.show_names else ref
    elif q.key == "build":
        leg = chargen.build_of(cls, ref)
        label = _title(wire.build(cls, ref)) if wire.show_names else ref
        facts = (f"Fights with {ABILITIES[leg.primary.value]}, "
                 f"then {ABILITIES[leg.secondary.value]}.")
        text = _printed(f"cf:{cls}-{ref}")
    elif q.key == "race":
        label, (facts, text) = wire.power(ref), _race(ref)
    elif q.key == "ability":
        label = ABILITIES[ref]
    elif q.key == "skill":
        label = _title(ref)
    elif q.key == "power":
        label, (facts, text) = wire.power(ref), _power(ref)
        row = get(ref)
        suits = row is None or option.ref in q.suits
        if row is not None and row.cls.lower() in trained:
            facts += f". From your {row.cls.lower()} training"
    elif q.key == "feat":
        label, text = wire.power(ref), _printed(ref)
    elif q.key == "item":
        label, (facts, text) = wire.item(ref), _item(ref)
    return dto.HeroOptionDTO(
        ref=ref, label=label, facts=facts, text=text, suits=suits, mini=face)


# ---------------------------------------------------------------- the hero


def _world(seed: int) -> World:
    return World(bus=Bus(), grid=Grid(8, 8), rng=Rng(seed))


def _hero(sheet: Sheet, wire: Wire) -> dto.HeroSheetDTO:
    world = _world(0)
    eid = chargen.spawn(world, sheet.character, (3, 3))
    health, gear = world.need(eid, Health), world.need(eid, Gear)
    skills = world.get(eid, Skills)
    held = [w.slug.replace("-", " ") for w in gear.held]
    if gear.shield:
        held.append("heavy shield" if gear.shield == 2 else "light shield")
    race = wire.power(sheet.race) if sheet.race else ""
    return dto.HeroSheetDTO(
        title=f"{race} {sheet.cls}, level {sheet.level}".strip(),
        mini=mini(world, eid),
        numbers=[
            ("Hit points", health.max_hp),
            ("Healing surges", health.max_surges),
            ("Armor", defence(world, eid, Defense.AC)),
            ("Fortitude", defence(world, eid, Defense.FORT)),
            ("Reflex", defence(world, eid, Defense.REF)),
            ("Will", defence(world, eid, Defense.WILL)),
            ("Speed", speed(world, eid)),
        ],
        skills=[_title(s) for s in sorted(skills.trained if skills else ())],
        holds=" and ".join(held),
    )


def _groups(key: str, slots: list[dto.HeroSlotDTO],
            asked: dict[str, maker.Question]) -> list[dto.HeroGroupDTO]:
    """Slots filled from the same list are one group: *pick 2 of these*."""
    out: list[dto.HeroGroupDTO] = []
    last = None
    for slot in slots:
        q = asked[slot.id]
        same = (q.kind, q.level) if key == "power" else key if key == "skill" else slot.id
        if out and same == last:
            out[-1].slots.append(slot)
            continue
        last = same
        note = ""
        title = slot.prompt
        if key == "power":
            when, note = OFTEN[q.kind]
            title = f"A power to use {when}" if q.kind != "utility" else "A power to help"
            title += f" (level {q.level})"
        elif key == "skill":
            title = "Skills you are trained in"
        out.append(dto.HeroGroupDTO(title=title, note=note, slots=[slot]))
    return out


def _note(key: str, party: Party, sheet: Sheet, hero: dto.HeroSheetDTO, empty: bool) -> str:
    if key == "class":
        return suggested_class(party)[1]
    if key == "ability":
        return "Put the biggest numbers where your powers need them. Your people's +2 comes after."
    if key == "power":
        if empty:
            return "Every power this kind of hero has comes with the class. There are none to pick."
        return "Powers your gear cannot make are left out."
    if key == "item":
        holds = f"You start with a {hero.holds}" if hero.holds else "You start with empty hands"
        why = ". That suits the build, powers and feats you have." if hero.holds else "."
        return holds + why + (" There is no magic to pick at this level." if empty else "")
    return ""


def draft(level: int, seed: int, group: str, answers: dict[str, str]) -> dto.HeroDraftDTO:
    party, _ = _group(group)
    sheet, asked = _run(level, seed, party, answers)
    wire = Wire(show_names=names_enabled())
    hero = _hero(sheet, wire)
    trained = {s.lower() for s in sheet.skills}

    questions = {slot: q for slot, q, _, _ in asked.slots}
    made: dict[str, list[dto.HeroSlotDTO]] = {}
    for slot, q, took, first in asked.slots:
        if q.key == "build" and not q.meant:
            # Drawn again once the people are known, so say what it came to.
            took = first = next(i for i, o in enumerate(q.options) if o.ref == sheet.build)
        made.setdefault(q.key, []).append(dto.HeroSlotDTO(
            id=slot, prompt=q.prompt, picked=q.options[took].ref,
            suggested=q.options[first].ref,
            options=[_option(q, o, sheet.cls, wire, trained) for o in q.options],
        ))
    steps = []
    for key, title, keys in STEPS:
        slots = [s for k in keys for s in made.get(k, ())]
        steps.append(dto.HeroStepDTO(
            key=key, title=title, note=_note(key, party, sheet, hero, not slots),
            groups=_groups(key, slots, questions)))

    standing = asked.standing
    return dto.HeroDraftDTO(
        steps=steps, hero=hero, answers=standing,
        undone=[_said(slot, ref, wire) for slot, ref in answers.items()
                if slot not in standing],
    )


def _said(slot: str, ref: str, wire: Wire) -> str:
    """A pick that no longer stands, in words."""
    key = slot.split(":", 1)[0]
    if key in ("power", "feat", "race"):
        return wire.power(ref)
    if key == "item":
        return wire.item(ref)
    return ABILITIES.get(ref) or _title(ref)


def save(level: int, seed: int, group: str, answers: dict[str, str],
         name: str) -> dict[str, object]:
    """Add the hero to a saved group, making the group if there is none."""
    party, personas = _group(group)
    sheet, _ = _run(level, seed, party, answers)

    def usual(at: int) -> saves.Persona:
        cls = party.sheets[at].cls
        return saves.Persona.by_class(cls, sum(s.cls == cls for s in party.sheets[:at]))

    party.sheets.append(sheet)
    while len(personas) < len(party.sheets):
        personas.append(usual(len(personas)))
    if name.strip():
        personas[-1].name = name.strip()
    saves.save_party(party, group, personas)
    return {"group": group, "name": personas[-1].name,
            "heroes": [p.name for p in personas]}
