"""Making a hero on a page: every step at once, with the suggested picks filled in. #1950.

`story/maker.interview` asks one question at a time and takes an index back. Here it runs
to the end on every call, answering with what the player picked and with its own suggestion
for the rest. So nothing is held open between requests, going back is only sending
different answers, and there is a whole hero to show from the first click.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from functools import cache
from typing import Any

from combat_engine import chargen
from combat_engine.db import localisation
from combat_engine.engine.components import Gear, Health, Skills
from combat_engine.engine.dsl import get
from combat_engine.engine.query import defence, speed
from combat_engine.engine.types import Ability, Defense
from combat_engine.story import Party, Sheet, maker
from combat_engine.story import save as saves

from . import dto, hero_gear, hero_names
from .mini import mini
from .wire import Wire, names_enabled

#: The steps in the order a player takes them, with the questions each one holds.
STEPS = (
    ("class", "Class", ("class",)),
    ("build", "Build", ("chassis", "build")),
    ("race", "People", ("race", "boost", "trait")),
    ("ability", "Ability scores", ("ability",)),
    ("skill", "Skills", ("skill",)),
    ("arms", "Weapons", ("arms",)),
    ("power", "Powers", ("borrow", "power")),
    ("feat", "Feats", ("feat",)),
    ("item", "Magic items", ("item",)),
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


@cache
def ordinary_kind(cls: str) -> str:
    """The kind of a class to suggest: one that picks its powers.

    The dealer draws any kind, and some have none to pick. Guessed for a player
    who skipped the step, that left the Powers step empty. #1950.
    """
    def picks(kind: str) -> int:
        slots: list[str] = []

        def count(slot: chargen.PowerSlot) -> str:
            slots.append(slot.kind)
            return slot.dealt

        chargen.dealt_hand(0, cls, 1, chargen.legs_for(cls, kind)[0],
                           who_chassis=kind, choose=count)
        return len(slots)

    kinds = chargen.declared_chassis(cls)
    if chargen.ORIGINAL in kinds and picks(chargen.ORIGINAL):
        return chargen.ORIGINAL
    return max(kinds, key=picks)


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
        #: The class of this run, once it is answered.
        self.of = cls
        self.seen: Counter[str] = Counter()
        self.slots: list[tuple[str, maker.Question, int, int]] = []

    def __call__(self, q: maker.Question) -> int:
        kind = ":".join(str(w) for w in (q.key, q.kind, q.level or "") if w)
        slot = f"{kind}:{self.seen[kind]}"
        self.seen[kind] += 1
        refs = [o.ref for o in q.options]
        first = q.default
        if q.key == "class":
            self.of = self.cls if self.cls in refs else refs[first]
            first = refs.index(self.of)
        elif q.key == "chassis":
            first = refs.index(ordinary_kind(self.of))
        said = self.answers.get(slot, "")
        took = refs.index(said) if said in refs else first
        q.meant = said in refs
        if q.key == "class":
            self.of = refs[took]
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
    return _corrected(
        str((localisation().get(ref) or {}).get("rules_text") or "")).strip()


#: The compendium's own dated notes, printed into the middle of a card.
_NOTE = re.compile(
    r"\s*\b(?:Update|Revision|Deletion|Addition) \(\d{1,2}/\d{1,2}/\d{4}\)\s*")
_SAYS_NOTHING = re.compile(r"(?:Updated|Changed) (?:in|to)\b[^\n]*\n?")


def _corrected(text: str) -> str:
    """The card without its dates and its *updated in* lines.

    A note that changes a rule stays, as a correction: the card above it still
    has the old wording, so without it a player would choose on a wrong rule.
    """
    card, *notes = _NOTE.split(text)
    for note in notes:
        rest = _SAYS_NOTHING.sub("", note, count=1) if _SAYS_NOTHING.match(note) else (
            "Correction: " + re.sub(r"^Page \d+[.:] ", "", note))
        card += f"\n{rest}" if rest.strip() else ""
    return card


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


#: What a trait that borrows a power gives, in our words.
_BORROWED = {"rt:r7-t4": "One more power you can use every turn, from your own class.",
             "rt:r6-t3": "A power from another class, once each fight."}


def _race(ref: str) -> tuple[str, str]:
    """All a people give: numbers in our words, then each trait and power as printed."""
    line = chargen.RACES[ref]
    ups = [f"+2 {ABILITIES[a.value]}" for a in line.fixed]
    if line.choices:
        ups.append("+2 " + " or ".join(ABILITIES[a.value] for a in line.choices))
    elif not ups:
        ups.append("+2 to one ability you choose")
    facts = [", ".join(ups)]
    if line.skills:
        facts.append(", ".join(f"+{n} {_title(s)}" for s, n in line.skills))
    if chargen.feat_slots(1, ref) > chargen.feat_slots(1):
        facts.append("One more feat")
    if chargen.race_skill_pool("fighter", ref):
        facts.append("One more skill")
    if line.surges:
        facts.append(f"{abs(line.surges)} {'more' if line.surges > 0 else 'fewer'} healing surge")
    if line.initiative:
        facts.append(f"+{line.initiative} to act first")
    facts.append(SIGHT.get(line.vision.lower(), ""))
    facts.append(f"Speed {line.speed}")
    facts += [f"{_title(how)} {n}" for how, n in sorted(line.modes.items())]
    facts.append(line.size.value.capitalize())
    table = localisation() if names_enabled() else {}
    said = []
    for row in [*(f"rt:{ref}-t{at}" for at in range(20)), *line.powers]:
        if text := _printed(row):
            said.append(f"{(table.get(row) or {}).get('name') or ''}: {text}")
    return ". ".join(f for f in facts if f) + ".", "\n\n".join(said)


SIGHT = {"low-light": "Sees in dim light", "darkvision": "Sees in the dark"}


def _item(ref: str) -> tuple[str, str]:
    blocks = [_printed(f"{ref}{kind}{n}") for kind in "xp" for n in range(1, 6)]
    return "", "\n".join(b for b in blocks if b)


@cache
def _class_mini(cls: str) -> dto.MiniDTO:
    """A class with the gear its page starts it on, and nothing a feat handed over."""
    world = hero_gear.blank_world(0)
    eid = chargen.spawn(world, chargen.Character(cls, 1), (3, 3))
    line, build, gear = chargen.CLASSES[cls], chargen.build_of(cls), world.need(eid, Gear)
    gear.weapons = chargen.starting_arms(line, build)
    gear.stowed = set()
    gear.shield = chargen._shield_for(line, gear.weapons, build.free_hand)
    return mini(world, eid)


def face(sheet: Sheet) -> dto.MiniDTO:
    """What a hero's paper mini is made of, from the sheet alone."""
    world = hero_gear.blank_world(0)
    return mini(world, chargen.spawn(world, sheet.character, (3, 3)))


def _trait_name(ref: str) -> str:
    return str((localisation().get(ref) or {}).get("name", "")) if names_enabled() else ""


def _option(q: maker.Question, option: maker.Option, cls: str, wire: Wire,
            trained: set[str], sheet: Sheet, fixer: hero_gear.Fixer,
            locked: list[str]) -> dto.HeroOptionDTO:
    ref = option.ref
    label, facts, text, face, suits = ref, "", "", None, True
    more: dict[str, Any] = {}
    if ref == maker.NONE:
        label = "Nothing"
        known = max(sheet.character.line.shield, chargen.armour_opened(sheet.feats)[1])
        if q.kind == "off" and known and not chargen.build_of(cls, sheet.build).free_hand:
            label = "Heavy shield" if known > 1 else "Light shield"
            facts = f"+{known} to Armor and Reflex."
    elif ref == chargen.LIGHT_SHIELD:
        label, facts = "Light shield", "+1 to Armor and Reflex. That hand can still hold a thing."
    elif q.key == "class":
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
    elif q.key in ("ability", "boost"):
        label = ABILITIES[ref]
    elif ref == chargen.EMPTY_HAND:
        label, facts = "Nothing", "Some powers need a free hand."
    elif q.key == "trait":
        label = wire.power(ref)
        if ref.startswith("rt:"):
            label = _trait_name(ref) or label
            facts, text = _BORROWED.get(ref, ""), _printed(ref)
        else:
            facts, text = _power(ref)
    elif q.key in ("arms", "opens"):
        arm = chargen.PRINTED[ref]
        label, facts, more["shelf"] = (
            _title(arm.slug), hero_gear.facts(arm), arm.group.capitalize())
    elif q.key == "skill":
        label = _title(ref)
    elif q.key in ("power", "borrow"):
        label, (facts, text) = wire.power(ref), _power(ref)
        row = get(ref)
        suits = row is None or q.key == "borrow" or option.ref in q.suits
        if q.key == "borrow" and row is not None:
            more["shelf"] = _title(row.cls.lower())
        elif row is not None and row.cls.lower() in trained:
            facts += f". From your {row.cls.lower()} training"
        more["why"], more["fixes"] = fixer.why(ref)
    elif q.key == "feat":
        label, text, suits = wire.power(ref), _printed(ref), ref in q.suits
        facts = hero_gear.teaches(ref)
        more["leads"] = hero_gear.leads(ref, locked, fixer)
        on = hero_gear.after(ref, sheet.feats)
        more["follows"] = wire.power(on) if on else ""
        more["shelf"] = hero_gear.sort_of(ref)
    elif q.key == "item":
        label, (facts, text) = wire.item(ref), _item(ref)
    return dto.HeroOptionDTO(
        ref=ref, label=label, facts=facts, text=text, suits=suits, mini=face, **more)


# ---------------------------------------------------------------- the hero


def _hero(sheet: Sheet, wire: Wire) -> tuple[dto.HeroSheetDTO, Gear]:
    """The numbers of a hero as it stands on the board."""
    world = hero_gear.blank_world(0)
    eid = chargen.spawn(world, sheet.character, (3, 3))
    health, gear = world.need(eid, Health), world.need(eid, Gear)
    skills = world.get(eid, Skills)
    held = hero_gear.hands(gear)
    belt = [hero_gear.a(hero_gear.words(w)) for w in gear.weapons if w.ref in gear.stowed]
    known = sheet.race in chargen.RACES and wire.show_names
    race = f"{wire.power(sheet.race)} " if known else ""
    title = f"{race}{sheet.cls}, level {sheet.level}"
    return dto.HeroSheetDTO(
        title=title[0].upper() + title[1:],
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
        holds=hero_gear.listed(held) if held else "",
        belt=hero_gear.listed(belt) if belt else "",
    ), gear


def _groups(key: str, slots: list[dto.HeroSlotDTO],
            asked: dict[str, maker.Question]) -> list[dto.HeroGroupDTO]:
    """Slots filled from the same list are one group: *pick 2 of these*."""
    out: list[dto.HeroGroupDTO] = []
    last = None
    for slot in slots:
        q = asked[slot.id]
        same = ((q.kind, q.level) if q.key == "power" else
                (key, q.kind) if key == "skill" else slot.id)
        if out and same == last:
            out[-1].slots.append(slot)
            continue
        last = same
        note = ""
        title = slot.prompt
        if q.key == "borrow":
            title = "One more power from your people"
            note = "Your people's trait gives it. Change the trait on the People step."
        elif key == "power":
            when, note = OFTEN[q.kind]
            title = f"A power to use {when}" if q.kind != "utility" else "A power to help"
            title += f" (level {q.level})"
        elif key == "feat" and len(slots) > 1:
            title = f"Feat {len(out) + 1} of {len(slots)}"
        elif key == "feat":
            title = "Your feat"
        elif key == "skill" and not q.kind:
            title = "Skills you are trained in"
        out.append(dto.HeroGroupDTO(
            title=title, note=note, slots=[slot],
            suggested=list(q.usual) or [slot.suggested]))
    return out


def _untrained(fixer: hero_gear.Fixer, sheet: Sheet, wire: Wire,
               picked: dict[str, str]) -> list[dto.HeroGroupDTO]:
    """Every weapon this hero has no training with, and the feat that gives it."""
    if not fixer.feat_slot:
        return []
    who = sheet.character
    refs = maker.untrained(who.line, chargen.build_of(sheet.cls, sheet.build), sheet.race)
    learnt = {picked[s] for s in picked if s.startswith("opens:")}
    for feat in sheet.feats:
        row = get(feat)
        learnt |= set(row.proficiency) if row is not None else set()
    options = []
    for ref in refs:
        arm = chargen.PRINTED[ref]
        fixes = [dto.HeroFixDTO(
            label=f"Learn it: {wire.power(feat)}",
            answers={fixer.feat_slot: feat} | (
                {f"opens:{feat}:0": ref} if feat in maker.ANY_WEAPON else {}))
            for feat in fixer.feats if feat in maker.ANY_WEAPON
            or ((row := get(feat)) is not None and ref in row.proficiency)]
        fixes += [dto.HeroFixDTO(label="Learn this one instead",
                                 answers={f"opens:{feat}:0": ref})
                  for feat in sheet.feats if feat in maker.ANY_WEAPON]
        if fixes or ref in learnt:
            options.append(dto.HeroOptionDTO(
                ref=ref, label=_title(arm.slug), facts=hero_gear.facts(arm),
                shelf=arm.group.capitalize(), fixes=[] if ref in learnt else fixes))
    if not options:
        return []
    took = next((o.ref for o in options if not o.fixes), "")
    return [dto.HeroGroupDTO(
        title="Weapons you are not trained with",
        fold="Want a weapon you aren't trained with? It costs a feat.",
        slots=[dto.HeroSlotDTO(id="learn", prompt="", picked=took, suggested="",
                               options=options)])]


def _note(key: str, party: Party, sheet: Sheet, hero: dto.HeroSheetDTO, empty: bool) -> str:
    if key == "class":
        return suggested_class(party)[1]
    if key == "ability":
        return "Put the biggest numbers where your powers need them. Your people's +2 comes after."
    if key == "power":
        if empty:
            return "Every power this kind of hero has comes with the class. There are none to pick."
        return ("A grey power does not work with what you hold. It says what would fix it, "
                "and you can pick it anyway.")
    if key == "arms":
        holds = f"In hand: {hero.holds}." if hero.holds else "Your hands are empty."
        return holds + (f" On your belt: {hero.belt}." if hero.belt else "")
    if key == "item":
        return "There is no magic to pick at this level." if empty else ""
    return ""


def _link(key: str, sheet: Sheet, settled: dict[str, str], slots: list[dto.HeroSlotDTO],
          wire: Wire) -> dto.HeroLinkDTO | None:
    """Where to go when an earlier step decides what this one asks."""
    if key != "power":
        return None
    if not slots and len(chargen.declared_chassis(sheet.cls)) > 1:
        kind = (_title(wire.build(sheet.cls, sheet.chassis)) if wire.show_names
                else sheet.chassis)
        return dto.HeroLinkDTO(
            step="build", label=f"Change the kind of {sheet.cls} (now {kind})")
    line = chargen.RACES.get(sheet.race)
    asks = line is not None and any(leg in maker.BORROWS for leg in line.fork)
    if asks and "race:0" in settled and not any(s.startswith("trait") for s in settled):
        return dto.HeroLinkDTO(
            step="race", label="Your people may give one more power. Choose their trait")
    return None


def draft(level: int, seed: int, group: str, answers: dict[str, str],
          party: Party | None = None, taken: tuple[str, ...] = ()) -> dto.HeroDraftDTO:
    """`party` is who the hero would join, where that is not a saved group."""
    if party is None:
        party, personas = _group(group)
        taken = tuple(p.name for p in personas)
    sheet, asked = _run(level, seed, party, answers)
    wire = Wire(show_names=names_enabled())
    hero, gear = _hero(sheet, wire)
    settled = asked.standing
    chosen = "race:0" in settled
    if not chosen:
        # The picture has to show somebody. The words and numbers wait. #1950.
        bare = replace(sheet, race=chargen.NO_RACE)
        hero = _hero(bare, wire)[0].model_copy(update={"mini": hero.mini})
    # Only what is picked or given: a suggestion is not a training yet.
    unpicked = {q.options[took].ref for slot, q, took, _ in asked.slots
                if q.key == "skill" and slot not in settled}
    hero.skills = [_title(s) for s in sorted(sheet.skills) if s not in unpicked]
    hero.unpicked = len(unpicked)
    trained = {s.lower() for s in sheet.skills}

    questions = {slot: q for slot, q, _, _ in asked.slots}
    picked = {slot: q.options[took].ref for slot, q, took, _ in asked.slots}
    fixer = hero_gear.Fixer(sheet, gear, questions, picked, answers, wire)
    offered = dict.fromkeys(o.ref for q in questions.values() if q.key == "power"
                            for o in q.options if o.ref != maker.NONE)
    locked = [p for p in offered if not hero_gear.in_play(p, gear)]
    made: dict[str, list[dto.HeroSlotDTO]] = {}
    for slot, q, took, first in asked.slots:
        if q.key in ("boost", "trait", "borrow") and not chosen:
            continue
        if q.key == "build" and not q.meant:
            # Drawn again once the people are known, so say what it came to.
            took = first = next(i for i, o in enumerate(q.options) if o.ref == sheet.build)
        made.setdefault(q.key, []).append(dto.HeroSlotDTO(
            id=slot, prompt=q.prompt, picked=q.options[took].ref,
            suggested=q.options[first].ref,
            options=[_option(q, o, sheet.cls, wire, trained, sheet, fixer, locked)
                     for o in q.options],
        ))
    steps = []
    for key, title, keys in STEPS:
        slots = [s for k in keys for s in made.get(k, ())]
        steps.append(dto.HeroStepDTO(
            key=key, title=title,
            note=("Nobody is picked yet. The picture is only a guess."
                  if key == "race" and not chosen
                  else _note(key, party, sheet, hero, not slots)),
            link=_link(key, sheet, settled, slots, wire),
            groups=_groups(key, slots, questions)))
        if key == "arms":
            steps[-1].groups += _untrained(fixer, sheet, wire, picked)
        if key == "feat":
            steps[-1].groups += _groups("opens", made.get("opens", []), questions)

    standing = settled
    warnings = [
        f"{wire.power(p)} will not work. {fixer.why(p)[0]} You can keep it all the same."
        for p in sheet.powers if p in locked
    ] + [
        f"{wire.power(ref)} is gone: one of your feats trades it for another power."
        for slot, ref in picked.items()
        if slot.startswith("power:") and ref != maker.NONE and ref not in sheet.powers
    ]
    return dto.HeroDraftDTO(
        steps=steps, hero=hero, level=level,
        names=hero_names.names_for(sheet.race if chosen else "", set(taken), seed),
        answers=standing, warnings=warnings,
        undone=[_said(slot, ref, wire) for slot, ref in answers.items()
                if slot not in standing],
    )


def _said(slot: str, ref: str, wire: Wire) -> str:
    """A pick that no longer stands, in words."""
    key = slot.split(":", 1)[0]
    if key in ("power", "feat", "race", "trait", "borrow"):
        return _trait_name(ref) or wire.power(ref)
    if key == "item":
        return wire.item(ref)
    if ref in chargen.PRINTED:
        return _title(chargen.PRINTED[ref].slug)
    return ABILITIES.get(ref) or _title(ref)


def _who(cls: str, before: list[Sheet], name: str = "") -> saves.Persona:
    who = saves.Persona.by_class(cls, sum(s.cls == cls for s in before))
    who.name = name.strip() or who.name
    return who


def made(level: int, seed: int, party: Party, answers: dict[str, str],
         name: str) -> tuple[Sheet, saves.Persona]:
    """The finished hero, and who they are."""
    sheet, _ = _run(level, seed, party, answers)
    return sheet, _who(sheet.cls, party.sheets, name)


def save(level: int, seed: int, group: str, answers: dict[str, str],
         name: str) -> dict[str, object]:
    """Add the hero to a saved group, making the group if there is none."""
    party, personas = _group(group)
    for at in range(len(personas), len(party.sheets)):
        personas.append(_who(party.sheets[at].cls, party.sheets[:at]))
    sheet, who = made(level, seed, party, answers, name)
    party.sheets.append(sheet)
    personas.append(who)
    saves.save_party(party, group, personas)
    return {"group": group, "name": personas[-1].name,
            "heroes": [p.name for p in personas]}
