"""Making a hero on a page: every step at once, with the suggested picks filled in. #1950.

`story/maker.interview` asks one question at a time and takes an index back. Here it runs
to the end on every call, answering with what the player picked and with its own suggestion
for the rest. So nothing is held open between requests, going back is only sending
different answers, and there is a whole hero to show from the first click.
"""

from __future__ import annotations

import dis
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import replace
from functools import cache
from itertools import pairwise
from typing import Any

from combat_engine import chargen
from combat_engine.chargen import choices, languages, themes
from combat_engine.chargen.languages import SPOKEN
from combat_engine.db import game, localisation
from combat_engine.engine import Bus, Encounter, Grid, World
from combat_engine.engine.basic import MELEE, RANGED
from combat_engine.engine.components import Gear, Health, Powers, Skills
from combat_engine.engine.dsl import REGISTRY, get
from combat_engine.engine.query import defence, speed
from combat_engine.engine.rng import Rng
from combat_engine.engine.skills import SKILLS
from combat_engine.engine.types import Ability, ActionType, Defense
from combat_engine.ratings import UNRATED, rating
from combat_engine.story import Party, Sheet, fielded, maker, tavern
from combat_engine.story import save as saves

from . import beasts, combos, dto, hero_gear, hero_names, starting
from . import looks as looks_mode
from .mini import HEAD_OF, mini
from .skilled import Skilled, beside
from .wire import Wire, names_enabled

#: The steps in the order a player takes them, with the questions each one holds.
STEPS = (
    ("class", "Class", ("class",)),
    ("build", "Build", ("chassis", "build", "beast", "fork")),
    ("race", "Ancestry", ("race", "boost", "trait")),
    ("background", "Background", ("background", "knack")),
    ("god", "God", ("god",)),
    ("theme", "Theme", ("theme",)),
    ("ability", "Ability scores", ("way", "ability", "buy")),
    ("skill", "Skills", ("skill",)),
    ("arms", "Weapons", ("arms",)),
    ("power", "Powers", ("borrow", "known", "power")),
    ("feat", "Feats", ("feat",)),
    ("item", "Magic items", ("item",)),
)

#: Lists too long to read a whole card at a time.
#: The tag on a weapon that costs a feat, and the button that shows only those.
NEEDS_FEAT = "Requires feat"
#: A hero trained with this many weapons or fewer sees all of those first.
FEW = 12
BROWSED = ("class", "race", "background", "god", "theme", "fork", "power", "known", "borrow",
           "feat")

#: Which jobs a group wants filled first.
ROLES = ("defender", "leader", "striker", "controller")

JOBS = {
    "defender": "Stands in front and holds enemies there.",
    "leader": "Heals friends and makes them better.",
    "striker": "Hurts one enemy badly.",
    "controller": "Hits many enemies, or gets in their way.",
}

GUARDS = {"fort": "Fortitude", "ref": "Reflex", "will": "Will"}
ABILITIES = {
    "str": "Strength", "con": "Constitution", "dex": "Dexterity",
    "int": "Intelligence", "wis": "Wisdom", "cha": "Charisma",
}
HANDS = {"one-handed": "One-handed weapons", "two-handed": "Two-handed weapons"}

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


#: How many gods to offer beside a feat that needs one of them.
FEW_GODS = 4
#: As many ancestries as a line can name.
FEW_NAMES = 5


def _kindest(gods: tuple[str, ...]) -> list[str]:
    """A few of these gods: those that aren't evil first, then in the book's order."""
    return sorted(gods, key=lambda g: (
        "evil" in chargen.alignment_of(g), int(g.rpartition("_")[2])))[:FEW_GODS]


def _group(name: str) -> tuple[Party, list[saves.Persona]]:
    """A saved group, or an empty one nobody has saved yet."""
    if not name.strip() or not saves.party_path(name).exists():
        return Party(), []
    return saves.load_party(name), saves.load_personas(name)


#: Swings with another ability than Strength, so it does nothing for the strong.
ANY_ABILITY = "f1016"
#: Teaches the beast a skill.
BEAST_LEARNS = "f754"


def _arms(feat: str) -> bool:
    """Whether a feat teaches a weapon."""
    row = get(feat)
    return row is not None and any(w.startswith("w") for w in row.proficiency)


@cache
def _names(feat: str) -> frozenset[str]:
    """The kinds of weapon and implement a feat's page names."""
    row = game().execute("SELECT spec FROM feat WHERE ref = ?", (feat,)).fetchone()
    kinds = {w.group for w in chargen.PRINTED.values()} | {
        w.slug.replace("-", " ") for w in chargen.IMPLEMENTS.values()}
    said = (row["spec"] or "").lower() if row is not None else ""
    return frozenset(k for k in kinds if k and re.search(rf"\b{k}s?\b", said))


def _handy(feat: str, arms: list[chargen.Weapon]) -> bool:
    """Whether a feat about a kind of weapon is about one of these."""
    kinds = _names(feat)
    return not kinds or any(
        w.of_group(k) or w.slug.replace("-", " ") == k for w in arms for k in kinds)


class _Asked:
    """Every question of one run, and what it was answered."""

    def __init__(self, answers: dict[str, str], cls: str) -> None:
        self.answers = answers
        self.cls = cls
        #: The class of this run, once it is answered.
        self.of = cls
        self.seen: Counter[str] = Counter()
        self.slots: list[tuple[str, maker.Question, int, int]] = []
        self.chassis = ""
        self.build = ""
        self.race = ""
        #: The background, and the skills it put on the class's list. #2419.
        self.past = ""
        self.learned: tuple[str, ...] = ()

    def _leg(self) -> chargen.Build:
        return chargen.build_of(self.of, self.build, self.chassis)

    def _holding(self) -> list[chargen.Weapon]:
        arms = chargen.starting_arms(chargen.CLASSES[self.of], self._leg(), self.race)
        picked = [chargen.PRINTED[ref] for at, ref in self.answers.items()
                  if at.startswith("arms:") and ref in chargen.PRINTED]
        return [w for w in arms if w.group == "implement"] + picked if picked else arms

    def _skilled(self, skill: str) -> int:
        """How good this hero could be at a skill: its ability, and any training."""
        leg, ability = self._leg(), SKILLS[skill]
        line = chargen.RACES.get(self.race)
        raised = line.taken(leg) if line is not None else []
        return (chargen.scores_for(chargen.CLASSES[self.of], leg)[ability]
                + 2 * (ability in raised)
                + 10 * (skill in self.learned or skill in {
                    s.lower() for s in chargen.skill_pool(self.of, self.chassis)[0]}))

    def _best(self, q: maker.Question, kind: str, slot: str) -> int:
        """Which option to suggest: the best for this hero.

        A question's own default is what a dealt hero gets, and that is drawn by
        chance so that dealt heroes differ. Marked "Suggested", it was bad advice
        a third of the time. #2024.
        """
        refs = [o.ref for o in q.options]
        if refs[q.default] == maker.NONE:
            return q.default
        if q.key == "god" and maker.NONE in refs:
            return refs.index(maker.NONE)
        if q.key == "chassis":
            return refs.index(ordinary_kind(self.of))
        if q.key == "build":
            line = chargen.RACES.get(self.answers.get("race:0", ""))
            return next((i for i, ref in enumerate(refs) if line is not None
                         and raises(line, chargen.build_of(self.of, ref)) < 2), 0)
        if q.key == "race":
            leg = self._leg()
            q.options.sort(key=lambda o: raises(chargen.RACES[o.ref], leg))
            return 0
        if q.key == "background":
            # One of no published setting, where the +2 is all there is to it.
            plain = {ref for ref, _ in chargen._background_pool()}
            q.options.sort(key=lambda o: (o.ref not in plain, -max(
                map(self._skilled, chargen.background_skills(o.ref)), default=0)))
            return 0
        if q.key == "language":
            q.options.sort(key=lambda o: -SPOKEN.get(o.ref, 0))
            others = {ref for at, ref in self.answers.items()
                      if at != slot and at.startswith("language:")}
            return next((i for i, o in enumerate(q.options) if o.ref not in others), 0)
        if q.key == "knack":
            return max((i for i, ref in enumerate(refs) if ref in SKILLS),
                       key=lambda i: self._skilled(refs[i]))
        if q.key == "opens" and themes.asks(q.kind):
            return q.default
        if q.key == "opens" and set(refs) <= SKILLS.keys():
            # The beast's own numbers are not the hero's. Only what it notices is ever read.
            if q.kind == BEAST_LEARNS:
                return refs.index("perception") if "perception" in refs else 0
            return max(range(len(refs)), key=lambda i: self._skilled(refs[i]))
        if q.key == "opens" and set(refs) == HANDS.keys():
            near = next((w for w in reversed(self._holding())
                         if w.ranged is None and w.group != "implement"), None)
            return refs.index("two-handed" if near and near.two_handed else "one-handed")
        if q.key == "opens":
            return 0
        if q.key == "fork" and PLAIN in refs:
            return refs.index(PLAIN)
        if q.key not in ("skill", "power", "known", "fork", "feat", "item"):
            return q.default
        good = refs
        if q.key in ("known", "fork"):
            # What the dealer drew comes first where the guides tie.
            good = sorted(refs, key=lambda ref: (
                -(rating(ref, self.of) or UNRATED), ref not in q.usual))
        elif q.key == "skill":
            good = sorted(refs, key=lambda ref: -self._skilled(ref))
        elif q.key == "item":
            good = [o.ref for o in sorted(q.options, key=lambda o: -o.score)]
        elif q.key == "feat":
            # The game draws the weapon a feat teaches, so a guess here put a
            # net in the hand of somebody who had picked a sword.
            arms = self._holding()
            good = [ref for ref in refs if ref in q.suits and not _arms(ref)
                    and _handy(ref, arms)
                    and not (ref == ANY_ABILITY and self._leg().primary is Ability.STR)
                    ] or refs
            # The class guides first: the ranking counts how many feats build on
            # one, which made one feat the best for nearly every class.
            good.sort(key=lambda ref: -(rating(ref, self.of) or UNRATED))
        good = [ref for ref in good if ref != maker.NONE]
        if q.usual:
            q.usual = tuple(good[:len(q.usual)])
        later = {ref for at, ref in self.answers.items()
                 if at != slot and at.startswith(f"{kind}:")}
        return refs.index(next((ref for ref in good if ref not in later), good[0]))

    def __call__(self, q: maker.Question) -> int:
        kind = ":".join(str(w) for w in (q.key, q.kind, q.level or "") if w)
        slot = f"{kind}:{self.seen[kind]}"
        self.seen[kind] += 1
        if q.key == "class":
            refs = [o.ref for o in q.options]
            first = refs.index(self.cls) if self.cls in refs else q.default
        else:
            first = self._best(q, kind, slot)
            refs = [o.ref for o in q.options]
        said = self.answers.get(slot, "")
        took = refs.index(said) if said in refs else first
        # Unmeant, these two are drawn again later, and the page would show one
        # thing and make another.
        q.meant = said in refs or q.key in ("build", "opens")
        if q.key == "class":
            self.of = refs[took]
        elif q.key in ("chassis", "build", "race"):
            setattr(self, q.key, refs[took])
        elif q.key in ("background", "knack"):
            self.past = refs[took] if q.key == "background" else self.past
            self.learned = chargen.background_learned(
                self.past, [f"background:{self.past}:{refs[took]}"] if q.key == "knack" else [])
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
    if row.action is ActionType.NONE:
        facts = [f for f in facts if f != "Personal"]
    else:
        facts.append(f"{str(row.action).replace('_', ' ')} action")
    return ", ".join(facts), _printed(ref)


#: A line of a power's card, and the plain damage most of them open with.
_LINE = re.compile(r"^\s*(Hit|Effect|Miss|Attack|Trigger)\s*:\s*(.+)$", re.M)
_DAMAGE = re.compile(
    r"^(?:\d*\[W\]|\d+d\d+|\d+|Half|Your|\w+ modifier)[^.,;]*?\bdamage(?:\s*\([^)]*\))?"
    r"(?:,? (?:and|plus)\b|[.,;]|$)\s*", re.I)


def _does(ref: str, text: str) -> str:
    """What sets a power apart, for its small card: what it does besides damage."""
    row = get(ref)
    said: dict[str, str] = {}
    for what, line in _LINE.findall(text):
        said.setdefault(what, line.strip())
    parts = []
    if row is not None and str(row.action) not in ("standard", "none"):
        word = str(row.action).replace("_", " ")
        parts.append(_title(word.removeprefix("immediate ")) + (
            "." if word.startswith("immediate") else " action."))
    if (row is not None and row.reach is not None
            and not str(row.reach).startswith(("Melee", "Personal"))):
        parts.append(f"{row.reach}.")
    more = _DAMAGE.sub("", said.get("Hit", ""), count=1)
    aim = re.search(r"\+ (\d+) vs", said.get("Attack", ""))
    if aim:
        parts.append(f"+{aim[1]} to hit.")
    if more:
        parts.append(more[0].upper() + more[1:])
    elif said.get("Effect"):
        parts.append(said["Effect"])
    elif said.get("Miss"):
        parts.append(f"Miss: {said['Miss']}")
    elif said.get("Hit"):
        parts.append(said["Hit"])
        if row is not None and row.attack is not None and row.attack.vs is not Defense.AC:
            parts.append(f"Against {row.attack.vs.name.capitalize()}.")
    return " ".join(parts)


#: A feat whose own words say that you get a power, and nothing else.
_ONLY = re.compile(r"You (?:can (?:use|invoke)|gain|have)\b[^.]*\.", re.I)


#: What a trait that borrows a power gives, in our words.
_BORROWED = {"rt:r7-t4": "One more power you can use every turn, from your own class.",
             "rt:r6-t3": "A power from another class, once each fight."}


def raises(line: chargen.RaceLine, leg: chargen.Build) -> int:
    """0 for both of a build's abilities, 1 for its main, 2 for its second, 3 for neither.

    By what goes on the sheet, so a free +2 counts once. #2024.
    """
    up = line.taken(leg)
    return 2 * (leg.primary not in up) + (leg.secondary not in up)


def _raised(line: chargen.RaceLine, leg: chargen.Build) -> str:
    main, second = ABILITIES[leg.primary.value], ABILITIES[leg.secondary.value]
    return (f"Raises {main} and {second}", f"Raises {main}, not {second}",
            f"Raises {second}, not {main}",
            f"Raises neither {main} nor {second}")[raises(line, leg)]


def _ups(line: chargen.RaceLine, short: bool = False) -> str:
    """Which abilities an ancestry raises. `short` for a small card, which cuts a long line."""
    said = {a: a.capitalize() for a in ABILITIES} if short else ABILITIES
    ups = [f"+2 {said[a.value]}" for a in line.fixed]
    if line.choices:
        ups.append("+2 " + " or ".join(said[a.value] for a in line.choices))
    elif not ups:
        ups.append("+2 to one ability you choose")
    return ", ".join(ups)


def _race(ref: str) -> tuple[str, str]:
    """All an ancestry gives: numbers in our words, then each trait and power as printed."""
    line = chargen.RACES[ref]
    facts = [_ups(line)]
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
    # A variant's own, then what it keeps of its parent's. #1979.
    kept = [r for r in line.traits if line.parent and r.startswith(f"rt:{line.parent}-")]
    for row in [*(f"rt:{ref}-t{at}" for at in range(20)), *kept]:
        if text := _printed(row):
            said.append(f"{(table.get(row) or {}).get('name') or ''}: {text}")
    return ". ".join(f for f in facts if f) + ".", "\n\n".join(said)


SIGHT = {"low-light": "Sees in dim light", "darkvision": "Sees in the dark"}


def _item(ref: str) -> tuple[str, str]:
    blocks = [_printed(f"{ref}x{n}") for n in range(1, 6)]
    return "", "\n".join(b for b in blocks if b)


def _comes_with(item: str) -> list[str]:
    return [f"{item}p{n}" for n in range(1, 6)]


#: `f3247` hands over three of these, picked when a fight starts.
_WILD = "wild talent"

#: A feature, a trait or a feat, and not the card of a power one of them hands over.
_ALWAYS = re.compile(r"cf:[\w-]+?-f\d+(?:s\d+)?|rt:r\d+-t\d+|f\d+|x7_\w+")


@cache
def _cards() -> dict[str, tuple[str, ...]]:
    """A feat and the cards printed under it: `f943` and `f943b`."""
    found: dict[str, list[str]] = {}
    for ref in REGISTRY:
        if own := re.fullmatch(r"(f\d+)[b-z]\w*", ref):
            found.setdefault(own[1], []).append(ref)
    return {feat: tuple(sorted(own)) for feat, own in found.items()}


def _hands_over(ref: str) -> Iterable[str]:
    """The rows this one gives by name. Read off its own code, the only place that says
    which of the powers a card mentions it gives, and which it changes or takes."""
    row = get(ref)
    steps = list(dis.get_instructions(row.body)) if row is not None else []
    each: tuple[str, ...] = ()
    for step, after in pairwise(steps):
        if after.opname == "GET_ITER":
            # `for ref in ("p1", "p2"):`, and the name of the loop is what is given.
            each = step.argval if isinstance(step.argval, tuple) else ()
        elif step.argval == "grant_row":
            named = after.argval if after.opname == "LOAD_CONST" else None
            yield from (r for r in ([named] if named else each) if r in REGISTRY)


@cache
def feat_powers(feat: str) -> tuple[str, ...]:
    """What a feat gives, without what it leaves the player to pick: that is asked. #2346."""
    if feat == "f3247":
        return tuple(sorted(r for r, row in REGISTRY.items() if row.cls == _WILD))
    own = _cards().get(feat, ())
    return tuple(dict.fromkeys([*own, *(p for r in (feat, *own) for p in _hands_over(r))]))


def _usage(ref: str) -> str:
    """How often, for a power. A feature or a feat is always there."""
    row = get(ref)
    if row is None or (row.action is ActionType.NONE and _ALWAYS.fullmatch(ref)):
        return ""
    return str(row.usage)


def _powers(refs: Iterable[str], wire: Wire) -> list[dto.HeroPowerDTO]:
    """The powers a pick brings, as printed."""
    return [dto.HeroPowerDTO(name=wire.power(ref), usage=_usage(ref), text=_printed(ref))
            for ref in refs if get(ref) is not None]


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
    if q.key == "theme":
        return _theme(ref, wire, sheet)
    if q.key == "god":
        return _god(ref, wire, cls)
    if q.key in ("out", "in") and ref == maker.NONE:
        return dto.HeroOptionDTO(ref=ref, label="Keep what you have")
    if q.key in ("out", "in"):
        # A trade is of a feat, a power or a skill, and each is shown as itself.
        q = replace(q, key="skill" if get(ref) is None else
                    "feat" if ref in hero_gear.feat_gates() else "power", suits=frozenset((ref,)))
        more["shelf"] = f"Your {q.key}s"
    if ref == maker.NONE:
        label = "Nothing"
        known = max(sheet.character.line.shield, chargen.armour_opened(sheet.feats)[1])
        leg = chargen.build_of(cls, sheet.build, sheet.chassis)
        # What this hero is handed: nothing, where an implement has that hand.
        line = sheet.character.line
        if known == line.shield:
            known = chargen._shield_for(line, [w for w in line.weapons if not w.ranged])
        if q.kind == "off" and known and not leg.free_hand:
            label = "Heavy shield" if known > 1 else "Light shield"
            facts = f"+{known} to Armor and Reflex."
    elif ref == chargen.LIGHT_SHIELD:
        label, facts = "Light shield", "+1 to Armor and Reflex. That hand can still hold a thing."
    elif q.key == "class":
        role = chargen.CLASSES[ref].role
        label, facts, face = _title(ref), f"{role.capitalize()}. {JOBS[role]}", _class_mini(ref)
        more["powers"] = _powers(starting.of_class(ref), wire)
        if any(starting.of_kind(ref, kind) for kind in starting.kinds(ref)):
            more["brief"] = facts
            facts += " Each kind of it starts with powers of its own. You pick the kind next."
    elif q.key == "chassis":
        label = _title(wire.build(cls, ref)) if wire.show_names else ref
        more["powers"] = _powers(starting.of_kind(cls, ref), wire)
    elif q.key == "build":
        leg = chargen.build_of(cls, ref)
        label = _title(wire.build(cls, ref)) if wire.show_names else ref
        facts = (f"Fights with {ABILITIES[leg.primary.value]}, "
                 f"then {ABILITIES[leg.secondary.value]}.")
        text = _printed(f"cf:{cls}-{ref}")
        more["powers"] = _powers(starting.of_build(cls, ref, sheet.chassis), wire)
    elif q.key == "beast":
        label, facts, text = wire.power(ref), beasts.facts(ref, sheet.level), _printed(ref)
    elif q.key == "race":
        label, (facts, text) = wire.power(ref), _race(ref)
        line = chargen.RACES[ref]
        more["brief"] = _ups(line, short=True)
        more["powers"] = _powers(line.powers, wire)
        more["shelves"] = [ABILITIES[a.value] for a in (*line.fixed, *line.raises)]
        leg = chargen.build_of(cls, sheet.build, sheet.chassis)
        more["heading"], more["both"] = _raised(line, leg), raises(line, leg) == 0
        # The class's own gear, on somebody of this ancestry.
        face = _class_mini(cls).model_copy(update={"head": HEAD_OF.get(ref, "human")})
    elif q.key == "way":
        label = ("Use these six numbers" if ref == maker.DEALT
                 else f"Buy your own with {chargen.BUY_POINTS} points")
    elif q.key == "buy":
        label = ref
    elif q.key in ("ability", "boost"):
        label = ABILITIES[ref]
    elif q.key == "rise":
        label, has = ABILITIES[ref], option.score
        facts = f"{has:.0f} now, {has + 1:.0f} after." + (
            " It helps right away." if has % 2 else " It helps once it goes up again.")
    elif ref == chargen.EMPTY_HAND:
        label, facts = "Nothing", "Some powers need a free hand."
    elif q.key == "trait":
        label = wire.power(ref)
        if ref.startswith("rt:"):
            label = _trait_name(ref) or label
            facts, text = _BORROWED.get(ref, ""), _printed(ref)
        else:
            facts, text = _power(ref)
            more["usage"] = _usage(ref)
    elif q.key == "opens" and ref in chargen.SUPERIOR:
        label, facts = wire.item(ref), hero_gear.implement_facts(ref)
        more["shelf"] = _title(chargen.SUPERIOR[ref].slug)
    elif q.key == "opens" and get(ref) is not None:
        label, (facts, text) = wire.power(ref), _power(ref)
        more["usage"] = _usage(ref)
        # Three classes have one feature of the same name.
        if ref.startswith("cf:") and any(
                o.ref != ref and wire.power(o.ref) == label for o in q.options):
            label += f" ({ref[3:].partition('-')[0]})"
    elif q.key == "opens" and (ref.startswith("cf:") or ref in chargen.RACES):
        label, text = wire.power(ref), _printed(ref)
    elif q.key == "opens" and ref in GUARDS:
        label = GUARDS[ref]
    elif q.key == "opens" and ref in HANDS:
        label = HANDS[ref]
    elif q.key == "opens" and ref in ABILITIES:
        who = sheet.character
        has = chargen.scores_at(who, who.line, chargen.build_of(cls, sheet.build, sheet.chassis))
        label, facts = ABILITIES[ref], f"Yours is {has[Ability(ref)]}."
    elif q.key == "opens" and ref.startswith(("i", "x10_")) and ref[1:2].isdigit():
        label, text = _fork(ref, wire)
    elif q.key == "opens" and ref not in chargen.PRINTED:
        label = _title(ref.removeprefix("w:"))
    elif q.key in ("arms", "opens"):
        arm = chargen.PRINTED[ref]
        label, facts, more["shelf"] = (
            _title(arm.slug), hero_gear.facts(arm), arm.group.capitalize())
    elif q.key == "language":
        label = _tongue(ref, wire)
        facts = f"{SPOKEN[ref]} kinds of foe up to level 10 speak it." if ref in SPOKEN else ""
    elif q.key == "knack":
        label = _knack(ref, sheet.background)
        facts = ("You can pick it with your trained skills. It is not trained by itself."
                 if ref.startswith("learn:") else "")
    elif q.key == "skill":
        label = _title(ref)
        if ref in chargen.background_learned(sheet.background, sheet.choices):
            facts = "On your class's list because of your background."
    elif q.key == "background":
        label = wire.power(ref).rpartition(" - ")[2]
        text, more["brief"] = _past(ref)
        learns = chargen.background_learnable(ref, sheet.cls, sheet.chassis)
        facts = more["brief"]
        if chargen.background_skills(ref):
            if learns:
                facts += f", or {_either([_title(s) for s in learns])} as a class skill"
            if ref in languages.TONGUES:
                facts += f", or {_tongues(languages.TONGUES[ref])}"
        more["wants"] = _wants(ref)
        more["shelf"], *more["shelves"] = _past_shelves(ref)
    elif q.key == "fork":
        label, text = _fork(ref, wire)
        facts = FORK_WORDS.get(ref, "")
        more["brief"] = facts or text
        more["powers"] = _powers(_brings(ref), wire)
    elif q.key in ("power", "known", "ready", "borrow"):
        label, (facts, text) = wire.power(ref), _power(ref)
        row = get(ref)
        more["brief"] = _does(ref, text)
        more["usage"] = _usage(ref)
        if q.kind == "utility":
            # One list holds all three kinds.
            more["shelf"] = more["usage"].capitalize()
        suits = row is None or q.key != "power" or option.ref in q.suits
        if q.key == "borrow" and row is not None:
            more["shelf"] = _title(row.cls.lower())
        elif row is not None and row.cls == sheet.theme != "":
            facts += ". From your theme"
            suits = True
        elif row is not None and row.cls.lower() in trained:
            facts += f". From your {row.cls.lower()} training"
        more["why"], more["fixes"] = fixer.why(ref)
        if q.key == "borrow" and ref in sheet.powers:
            more["why"], more["fixes"] = "You have this one already.", []
    elif q.key == "feat":
        label, text, suits = wire.power(ref), _printed(ref), ref in q.suits
        facts = hero_gear.teaches(ref)
        more["brief"] = facts or text.partition("Benefit")[2].lstrip(" :\n") or text
        gives = feat_powers(ref)
        more["powers"] = _powers(gives, wire)
        if len(gives) == 1 and _ONLY.fullmatch(more["brief"].strip()):
            more["brief"] = _does(gives[0], more["powers"][0].text) or more["brief"]
        more["leads"] = hero_gear.leads(ref, locked, fixer)
        on = hero_gear.after(ref, sheet.feats)
        more["follows"] = wire.power(on) if on else ""
        more.setdefault("shelf", hero_gear.sort_of(ref))
    elif q.key == "item":
        label, (facts, text) = wire.item(ref), _item(ref)
        more["powers"] = _powers(_comes_with(ref), wire)
    return dto.HeroOptionDTO(
        ref=ref, label=label, facts=facts, text=text, suits=suits, mini=face, **more)


#: A class's choice that is a yes or a no. The game prints a name for the yes only.
PLAIN = "plain"
FORK_WORDS = {
    PLAIN: "Keep the armor and the shield of an ordinary one.",
    "archer": "Learn every military bow and crossbow. "
              "Give up chainmail and the light shield.",
}


#: *"You also gain the following powers"*, and the card stops there. What each
#: domain's row hands over at the first level. `drivers.inside_choices` holds it to that.
DOMAIN_POWERS = {
    f"cf:cleric-warpriest-f1s{n}": tuple(f"p{i}" for i in range(first, first + 4))
    for n, first in enumerate(
        (14233, 13939, 16418, 13706, 14246, 14258, 12634, 12647, 14271))}


def _brings(ref: str) -> Iterable[str]:
    if ref.startswith("i"):
        return _comes_with(ref)
    return DOMAIN_POWERS.get(ref) or chargen.CHOICE_POWERS.get(ref, ())


def _fork(ref: str, wire: Wire) -> tuple[str, str]:
    """What one of a class's inside choices is called, and its card."""
    if ref in FORK_WORDS:
        return ("With a bow" if ref != PLAIN else "Without"), ""
    if ref.startswith("i"):
        return wire.item(ref), _item(ref)[1]
    return wire.power(ref), _printed(ref)


#: What the compendium prints among a background's own words, up to its setting.
_HEADING = re.compile(r"(?:^|\s)(?:Type: .*?)?Campaign Setting: ")


def _setting(ref: str) -> str:
    """The published setting a background is of, or `""`: for none, or with names off."""
    row = localisation().get(ref) if names_enabled() else None
    return str((row or {}).get("setting") or "")


def _past(ref: str) -> tuple[str, str]:
    """A background's own words, and what it gives in ours. #2419."""
    before, _, after = _HEADING.sub("\0", _printed(ref), count=1).rpartition("\0")
    after = after.removeprefix(_setting(ref) or "General").lstrip()
    if wants := _wants(ref):
        after = re.sub(rf"^Prerequisites? ?: ?{re.escape(wants)}\s*", "", after)
    words, _, rest = after.partition("Associated Skills:")
    own = "Benefit" + rest.partition("Benefit")[2] if "Benefit" in rest else ""
    text = "\n".join(filter(None, (part.strip() for part in (before, words, own))))
    own = chargen.background_benefit(ref)
    gives = [f"+{n} to {'initiative' if what == 'initiative' else _title(what)}"
             for what, n in own.bonus.items()]
    if own.learns:
        gives.append(f"{_either([_title(s) for s in own.learns], 'and')} as "
                     + ("class skills" if len(own.learns) > 1 else "a class skill"))
    if ref in languages.GIVES:
        gives.append(_tongues(languages.GIVES[ref][1:]))
    elif ref in languages.CHOICES:
        gives.append(_tongues(languages.CHOICES[ref][0][2]))
    if skills := [_title(s) for s in chargen.background_skills(ref)]:
        gives.insert(0, f"+2 to {_either(skills)}")
    elif ref in languages.TONGUES:
        gives.append(_tongues(languages.TONGUES[ref]))
    said = "; ".join(gives)
    if own.owed or not gives:
        what = "The language" if own.owed == ("language",) else "The rest" if gives else "What"
        said += f"{'. ' if gives else ''}{what} it gives is not in the game yet."
    return text, said


def _tongues(words: Sequence[str]) -> str:
    """What a page gives of languages: the one it names, or a choice."""
    few = len(words) <= FEW_NAMES
    return f"{_either([w.title() for w in words])} as a language" if few else (
        "a language of your choice")


def _knack(ref: str, past: str = "") -> str:
    """What a background can leave a hero with: +2 to a skill, a class skill, a language."""
    if ref == "language":
        said = _tongues(languages.TONGUES[past]) if past else "a language"
        return said[:1].upper() + said[1:]
    return f"+2 to {_title(ref)}" if ref in SKILLS else (
        f"{_title(ref.removeprefix('learn:'))} as a class skill")


@cache
def _background_kinds() -> dict[str, str]:
    return {r["ref"]: r["kind"] or "" for r in game().execute("SELECT ref, kind FROM background")}


def _past_shelves(ref: str) -> list[str]:
    """Its published setting, where it has one, and the kind of thing it is."""
    kind, setting = _background_kinds().get(ref, ""), _setting(ref)
    kind = {"Racial": "Ancestry", "Campaign": "" if setting else kind}.get(kind, kind)
    return [w for w in (setting, kind) if w] or ["Other"]


def _barred(ref: str, lacks: tuple[str, ...], wire: Wire) -> dict[str, Any]:
    """Why a hero may not have a background, and the gods who would open it. #2421."""
    words, gods, wants = [], [], ""
    for node in chargen._background_needs()[ref]["all"]:
        some = node.get("any", [node])
        kind = next(iter(some[0]))
        if (kind if kind != "ref" else "feat") not in lacks:
            continue
        names = [one[kind] for one in some]
        if kind in ("race", "deity", "ref"):
            names = [wire.power(r) for r in names]
        few = _either(names)
        if len(names) > FEW_NAMES:
            # More than a line holds. The page's own words are shorter.
            few, wants = "certain ancestries", _wants(ref)
        words.append({"race": f"Only for {few}.", "class": f"Only for {tavern._a(few)}.",
                      "source": f"Only for {tavern._a(few)} hero.",
                      "deity": f"Needs to follow {few}.",
                      "ref": f"Needs the feat {few}, and feats come later."}[kind])
        if lacks == ("deity",):
            gods = [one[kind] for one in some]
    return {"closed": True, "why": " ".join(words), "wants": wants, "fixes": [
        dto.HeroFixDTO(label=f"Follow {wire.power(god)}", answers={"god:0": god})
        for god in _kindest(tuple(gods))]}


def _theme(ref: str, wire: Wire, sheet: Sheet) -> dto.HeroOptionDTO:
    """A theme: the power it starts with, and those it adds to choose from later."""
    if ref == maker.NONE:
        return dto.HeroOptionDTO(ref=ref, label="No theme", facts="A hero does not need one.")
    pair = themes.EITHER.get(ref, ())
    first = list(dict.fromkeys([*themes.starts_with(ref), *pair]))
    powers = _powers(first, wire)
    more = [(themes.comes_at(r), r) for r in themes.gives(ref, chargen.HEROIC_TOP)
            if r not in first]
    more += [(REGISTRY[r].level, r) for r in themes.later(ref)]
    for level, own in sorted(more, key=lambda m: m[0]):
        [power] = _powers([own], wire)
        if f"level {level}" not in power.name:
            power = power.model_copy(update={"name": f"{power.name} (level {level})"})
        powers.append(power)
    short = themes.lacks(ref, sheet.race, sheet.cls, sheet.skills)
    why = []
    if "race" in short:
        why.append(f"Only for {_either([wire.power(r) for r in short['race']])}.")
    if "class" in short:
        why.append(f"Only for a {_either(list(short['class']))}.")
    if "skill" in short:
        why.append(f"Needs training in {_either([_title(s) for s in short['skill']])}.")
    if first:
        start = "one of the first two powers" if pair else "the first power"
        facts = (f"You start with {start}. Features come by themselves. "
                 "Later powers can replace a class power.")
        brief = _does(first[0], powers[0].text) or powers[0].text.partition("\n")[0]
    else:
        facts = ("What it gives at level 1 is not in the game yet. "
                 "Its later powers can take the place of a class power.")
        brief = "Nothing at level 1 yet."
    unseen = themes.UNSEEN.get(ref)
    return dto.HeroOptionDTO(
        ref=ref, label=wire.power(ref), facts=facts, brief=brief,
        powers=powers, why=" ".join(why), wants=_wants(ref),
        unchecked=f"It asks for a certain {unseen}. The game does not keep that, "
                  "so it is up to you." if unseen else "")


def _domains(ref: str) -> str:
    said = sorted(_title(word) for word in chargen.domains_of(ref))
    return ", ".join(said) or "No domains listed"


def _god(ref: str, wire: Wire, cls: str) -> dto.HeroOptionDTO:
    """A god: what they stand for, and what they are the god of. #2345."""
    if ref == maker.NONE:
        return dto.HeroOptionDTO(ref=ref, label="No god", facts=(
            f"A {cls} does not need one. Some feats do."))
    way = chargen.alignment_of(ref)
    facts = f"{_title(way)}. {_domains(ref)}."
    # A paladin's and an invoker's page ask for the same alignment as the god's.
    same = cls in ("paladin", "invoker")
    return dto.HeroOptionDTO(
        ref=ref, label=wire.power(ref), facts=facts, brief=facts, text=_printed(ref).lstrip(" ,"),
        shelf="Evil" if "evil" in way else _title(way),
        unchecked=f"{_title(hero_gear.a(cls))} is as their god is, so your hero would be {way}."
        if same and way else "")


def _needs_god(ref: str, gods: tuple[str, ...], wire: Wire) -> str:
    """What a feat shut for want of a god asks for."""
    asked = choices._asks_a_god(hero_gear.feat_gates()[ref])
    words = [wire.power(r) for key, r in asked if key == "deity"]
    of = [w for key, w in asked if key == "deity_domain"]
    if of:
        words.append(f"a god of the {_either(of)} domain")
    return f"Needs to follow {_either(words)}."


def _needs_beast(fit: tuple[str, ...], wire: Wire) -> str:
    return f"Only for a hero whose beast is {_either([beasts.called(b, wire) for b in fit])}."


def _names_one(node: object, refs: Iterable[str]) -> bool:
    """Does a feat's gate name one of these, in its own words or in a printed term's?"""
    return any(value in refs or (key == "term" and _names_one(
        chargen.TERM_MEANS.get(str(value)), refs)) for key, value in hero_gear._atoms(node))


def _shut_gifts(sheet: Sheet) -> dict[str, tuple[str, ...]]:
    """The feats only this hero's pick of its ancestry's "choose one" closes, and which of
    the others would open each. #2719."""
    who, line = sheet.character, chargen.RACES.get(sheet.race)
    if line is None or len(line.fork) < 2:
        return {}
    held, key = [*who.powers, *who.feats], f"manifest:{sheet.race}:"
    rest = [c for c in sheet.choices if not c.startswith(key)]
    each = {leg: chargen.replace(sheet, choices=[*rest, key + leg]).character
            for leg in line.fork}
    out = {}
    for ref, node in hero_gear.feat_gates().items():
        if (ref in held or not _names_one(node, each)
                or not choices._written(ref) or chargen.meets(node, who, held)):
            continue
        if fit := tuple(leg for leg, other in each.items() if chargen.meets(node, other, held)):
            out[ref] = fit
    return out


def _needs_gift(fit: tuple[str, ...], wire: Wire) -> str:
    return f"Needs {_either([wire.power(leg) for leg in fit])} from your ancestry."


def _wants(ref: str) -> str:
    """What the page itself asks for, or `""` with names off or none on this machine."""
    row = localisation().get(ref) if names_enabled() else None
    return str((row or {}).get("prerequisite") or "").strip()


def _either(words: list[str], how: str = "or") -> str:
    return f" {how} ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


# ---------------------------------------------------------------- the hero


def _buying(sheet: Sheet, chosen: bool) -> dto.HeroBuyDTO:
    """The six scores being bought, and what each could do next. #2347."""
    has = {a: sheet.scores[a.value] for a in Ability}
    left = chargen.BUY_POINTS - chargen.points_spent(has.values())
    who = sheet.character if chosen else replace(sheet, race=chargen.NO_RACE).character
    total = chargen.scores_at(who, who.line, who.chosen)
    dealt = chargen.scores_for(who.line, who.chosen)
    weak = min(Ability, key=lambda a: dealt[a])
    out = []
    for a, value in has.items():
        most, least = max(chargen.SCORE_COST), min(chargen.SCORE_COST)
        cost = chargen.SCORE_COST[value + 1] - chargen.SCORE_COST[value] if value < most else 0
        lower = [v - (b is a) for b, v in has.items()]
        out.append(dto.HeroScoreDTO(
            slot=f"buy:{a.value}:0", label=ABILITIES[a.value], value=value,
            total=total[a], modifier=(total[a] - 10) // 2, cost=cost,
            no_up=f"{most} is the most you can buy." if value == most else
            f"That costs {cost}, and you have {left} left." if cost > left else "",
            no_down=f"{least} is the least." if value == least else
            "" if chargen.can_buy(lower) else "Only one score can be under 10."))
    return dto.HeroBuyDTO(
        points=chargen.BUY_POINTS, left=left, scores=out,
        fresh={f"buy:{a.value}:0": str(8 if a is weak else 10) for a in Ability})


def _points(many: int) -> str:
    return f"{many} point{'' if many == 1 else 's'}"


def _hero(sheet: Sheet, wire: Wire) -> tuple[dto.HeroSheetDTO, Gear]:
    """The numbers of a hero as it stands on the board."""
    world, eid = fielded(sheet.character)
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
        looks=sheet.looks,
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
        speaks=[_tongue(word, wire) for word in sheet.speaks],
        holds=hero_gear.listed(held) if held else "",
        belt=hero_gear.listed(belt) if belt else "",
    ), gear


def _fork_title(ref: str, wire: Wire) -> str:
    if ref == chargen.SECOND_PRAYER:
        return "A second prayer"
    return wire.power(ref) if wire.show_names else "A choice your class gives you"


def _tongue(ref: str, wire: Wire) -> str:
    """A language. A people's own goes by their name."""
    return wire.power(ref) if ref in chargen.RACES else _title(ref)


#: A block of an item, as `i2775x1` and `i1392p1` are.
ITEMS_OWN = re.compile(r"i\d+[a-z]")


def _giver(q: maker.Question) -> str:
    """What a choice comes with, in a word for the player."""
    if themes.asks(q.kind):
        return "theme"
    if q.kind in chargen.background_picks():
        return "background"
    if any(q.kind in line.granted() for line in chargen.RACES.values()):
        return "ancestry"
    return "item" if ITEMS_OWN.match(q.kind) else "feat"


def _of_theme(made: dict[str, list[dto.HeroSlotDTO]],
              asked: dict[str, maker.Question]) -> dict[str, list[dto.HeroSlotDTO]]:
    """The choices a theme brings, taken off the lists a feat's and a class's are on. #2011."""
    own = {}
    for key in ("opens", "skill", "language"):
        slots = made.get(key, [])
        own[key] = [s for s in slots if _giver(asked[s.id]) == "theme"]
        made[key] = [s for s in slots if s not in own[key]]
    return own


def _groups(key: str, slots: list[dto.HeroSlotDTO], asked: dict[str, maker.Question],
            wire: Wire) -> list[dto.HeroGroupDTO]:
    """Slots filled from the same list are one group: *pick 2 of these*."""
    out: list[dto.HeroGroupDTO] = []
    last = None
    for slot in slots:
        q = asked[slot.id]
        same = (key if key == "rise" else (q.kind, q.level) if key == "power" else
                (q.key, q.kind) if q.key in ("known", "fork") else
                (key, q.kind) if key in ("skill", "language") else slot.id)
        if out and same == last:
            out[-1].slots.append(slot)
            if key == "language":
                best = [o.ref for o in out[-1].slots[0].options]
                out[-1].suggested = best[:len(out[-1].slots)]
            continue
        last = same
        note = ""
        title = slot.prompt
        if q.key == "borrow":
            title = "One more power from your ancestry"
            note = "Your ancestry's trait gives it. Change the trait on the Ancestry step."
        elif q.key in ("known", "fork"):
            title = _fork_title(q.kind, wire)
            if q.kind in maker.BOOKS:
                note = "Both go in your book. You have one of them ready for a fight."
        elif q.key == "ready":
            title = "Which of the two is ready?"
        elif key == "power":
            when, note = OFTEN[q.kind]
            title = f"A power to use {when}" if q.kind != "utility" else "A power to help"
            title += f" (level {q.level})"
        elif key == "feat" and len(slots) > 1:
            title = f"Feat {len(out) + 1} of {len(slots)}"
        elif key == "feat":
            title = "Your feat"
        elif key == "rise":
            title = "Two abilities go up by 1"
        elif key == "skill" and q.kind in hero_gear.feat_gates():
            title = f"{wire.power(q.kind)}: a skill to be trained in"
        elif key == "language":
            many = sum(asked[s.id].kind == q.kind for s in slots)
            title = "Languages you also speak" if many > 1 else "A language you also speak"
            by = ("Your ancestry" if q.kind == "born" else
                  wire.power(q.kind) if wire.show_names else f"Your {_giver(q)}")
            note = (f"{by} gives {'them' if many > 1 else 'it'}. Some notes and shouts "
                    "make sense only to somebody who speaks the language.")
        elif key == "skill" and not q.kind:
            title = "Skills you are trained in"
        elif key == "opens" and wire.show_names and not note:
            # Two feats may ask the same thing in the same words.
            note = f"For your {_giver(q)}: {wire.power(q.kind)}."
        out.append(dto.HeroGroupDTO(
            title=title, note=note, slots=[slot], browse=q.key in BROWSED,
            ranked=q.key not in ("theme", "god"),
            # A trait nobody picked is drawn later, so nothing here stands for it.
            suggested=[] if q.key in ("trait", "borrow")
            else list(q.usual) or [slot.suggested]))
    return out


def _feat_arms(steps: dict[str, list[dto.HeroSlotDTO]], fixer: hero_gear.Fixer, sheet: Sheet,
               gear: Gear, wire: Wire, questions: dict[str, maker.Question],
               standing: dict[str, str]) -> None:
    """Put each weapon that needs a feat on the list it belongs to. #2114.

    Camille: *"It should instead be in the two main sections with a different colored
    border, and a little "requires feat" attached to the border."*

    Picking one takes the feat. It is then the list's pick, and the feat goes back
    when it is unpicked or another weapon takes its place.
    """
    slots = {s.id: s for s in steps.get("arms", ())}
    leg = chargen.build_of(sheet.cls, sheet.build, sheet.chassis)
    unknown = maker.untrained(sheet.character.line, leg, sheet.race)
    feats = {s: q for s, q in questions.items() if s.startswith("feat:")}

    def opens(feat: str) -> set[str]:
        row = get(feat)
        return set(row.proficiency) if row is not None else set()

    # What the player's own feats teach, and which pick each came with.
    known: dict[str, str] = {}
    for slot in feats:
        feat = standing.get(slot, "")
        mine = {standing.get(f"opens:{feat}:0", "")} if feat in maker.ANY_WEAPON else opens(feat)
        known |= dict.fromkeys(mine & set(unknown), slot)
    free = [s for s in feats if s not in standing]
    held = [w.ref for w in gear.held]

    def back(slot: str) -> dict[str, str]:
        mine = f"opens:{standing[slot]}:"
        return {slot: "", f"{mine}0": "", **{s: "" for s in standing if s.startswith(mine)}}

    for slot_id, far in (("arms:main:0", False), ("arms:far:0", True)):
        slot = slots.get(slot_id)
        if slot is None:
            continue
        refs = [r for r in unknown if bool(chargen.PRINTED[r].ranged) == far]
        if slot_id not in standing:
            slot.learnt = next(iter(sorted((r for r in refs if r in known),
                                           key=lambda r: r not in held)), "")
        # One weapon in place of another costs no second feat.
        open_ = [known[slot.learnt]] if slot.learnt else free
        gone = back(open_[0]) if slot.learnt else {}
        # A feat two picks offer goes in the first of them.
        offered = {o.ref: s for s in reversed(open_) for o in feats[s].options}
        few = len(slot.options) <= FEW
        for ref in refs:
            arm = chargen.PRINTED[ref]
            # A feat made for the weapon first: a chain may start there.
            ways = sorted((f for f in offered if f in maker.ANY_WEAPON or ref in opens(f)),
                          key=lambda f: f in maker.ANY_WEAPON)
            why, fixes = "", []
            if ref == slot.learnt:
                feat = standing[known[ref]]
                fixes = [dto.HeroFixDTO(label=f"Give back the feat: {wire.power(feat)}",
                                        answers=gone)]
            elif ref in known:
                feat = standing[known[ref]]
                fixes = [dto.HeroFixDTO(label="Hold this one", answers={slot_id: ""})]
            elif ways:
                feat = ways[0]
                fixes = [dto.HeroFixDTO(
                    label=f"Take the feat: {wire.power(f)}",
                    answers=gone | {offered[f]: f, slot_id: ""} | (
                        {f"opens:{f}:0": ref} if f in maker.ANY_WEAPON else {}))
                    for f in ways]
            elif open_:
                continue
            else:
                feat, why = "", "You have no feat left for it."
            slot.options.append(dto.HeroOptionDTO(
                ref=ref, label=_title(arm.slug), facts=hero_gear.facts(arm),
                shelf=arm.group.capitalize(), shelves=[NEEDS_FEAT], asks=NEEDS_FEAT,
                leads=[f"Takes the feat: {wire.power(feat)}."] if feat else [],
                closed=bool(why), why=why, fixes=fixes))
        # Best first, all in one list. Somebody trained with few sees those first.
        slot.options.sort(key=lambda o: (
            o.ref in chargen.PRINTED, few and bool(o.asks),
            maker._best_weapon(chargen.PRINTED[o.ref]) if o.ref in chargen.PRINTED else ()))
    main = slots.get("arms:main:0")
    if main is not None and main.learnt and chargen.PRINTED[main.learnt].hands != "one-handed":
        # Both hands are full, so there is no other hand to ask about. #2113.
        steps["arms"] = [s for s in steps["arms"] if s.id != "arms:off:0"]


def _note(key: str, party: Party, sheet: Sheet, hero: dto.HeroSheetDTO, empty: bool) -> str:
    if key == "class":
        return suggested_class(party)[1]
    if key == "background":
        return "What your hero did before. Most add 2 to one skill."
    if key == "god":
        return "Some feats ask for a certain god, or for one of a certain domain."
    if key == "theme":
        return "A calling on top of your class. You can go without."
    if key == "ability":
        return ("Put the biggest numbers where your powers need them. "
                "Your ancestry's +2 comes after.")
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


def _ancestry_note(sheet: Sheet, wire: Wire, chosen: bool, built: bool) -> str:
    many = len(chargen.legs_for(sheet.cls, sheet.chassis)) > 1
    build = _title(wire.build(sheet.cls, sheet.build)) if wire.show_names else sheet.build
    said = f"Best first for {build}" if many else f"Best first for a {sheet.cls}"
    said += ". " if built or not many else (
        ", the build we suggest. Pick another on the Build step and this order changes. ")
    return said + ("" if chosen else "None is picked yet. The picture is only a guess.")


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
            step="race", label="Your ancestry may give one more power. Choose its trait")
    return None


def _is_card(ref: str) -> bool:
    """A power with a card of its own: not a feature, a weapon's, or a plain attack."""
    row = get(ref)
    return row is not None and ref not in (MELEE, RANGED) and ref[0] not in "iw" and (
        row.action is not ActionType.NONE or (ref[0] == "p" and row.on is not None))


def _carried(sheet: Sheet, seed: int) -> list[str]:
    """The powers this hero has when a fight begins."""
    world = World(bus=Bus(), grid=Grid(8, 8), rng=Rng(seed))
    me = chargen.spawn(world, sheet.character, (3, 3))
    Encounter(world).start()
    return list(world.need(me, Powers).all)


def _given(sheet: Sheet, slots: list[dto.HeroSlotDTO], settled: dict[str, str],
           wire: Wire) -> list[dto.HeroGivenDTO]:
    """The powers this hero has and is not asked for, by what gives each. #2442.

    Read off the hero as they would stand in a fight, so none is missed and none is told of
    that they don't have. Where it comes from is only a label. What comes with a suggestion
    nobody has taken is left out, but for the kind and the build, which the step's own lists
    go by too.
    """
    asked = {s.picked or s.suggested for s in slots}
    # Two boards: what only one of them has was dealt by its dice, and nobody can say
    # beforehand which it will be. A bladesinger's book is. #2466.
    one, two = (_carried(sheet, seed) for seed in (0, 1))
    held = [ref for ref in one if ref in two and ref not in asked and _is_card(ref)]
    sure = set(settled.values())
    line = chargen.RACES.get(sheet.race)

    def titled(ref: str) -> str:
        return _title(wire.build(sheet.cls, ref)) if wire.show_names else ref

    kind = f"From your kind of {sheet.cls}: {titled(sheet.chassis)}"
    inside = [s.picked or s.suggested for s in slots
              if s.id.split(":")[0] in ("fork", "opens") or s.picked in chargen.CHOICE_POWERS]
    sources: list[tuple[str, Iterable[str]]] = [
        ("From your ancestry" if sheet.race in sure else "",
         [*(line.powers if line else ()), *(r for r in held if r.startswith("rt:"))]),
        ("From your theme" if sheet.theme in sure else "", themes.gives(sheet.theme, sheet.level)),
        *((f"From a feat: {wire.power(f)}" if f in sure else "", feat_powers(f))
          for f in sheet.feats),
        (f"Every {sheet.cls} has it", starting.of_class(sheet.cls)),
        (kind, starting.of_kind(sheet.cls, sheet.chassis) if sheet.chassis else ()),
        *((f"From {_title(wire.power(r))}", _brings(r)) for r in inside),
        (f"From your build: {titled(sheet.build)}",
         starting.of_build(sheet.cls, sheet.build, sheet.chassis) if sheet.build else ()),
    ]
    by = {}
    for label, refs in sources:
        for ref in refs:
            by.setdefault(ref, label)
    return [dto.HeroGivenDTO(ref=ref, name=wire.power(ref), usage=_usage(ref),
                             facts=_power(ref)[0], text=_printed(ref), by=label)
            for ref in dict.fromkeys(held)
            if (label := by.get(ref, "From your class and what you chose in it"))]


def _pickable(made: dict[str, list[dto.HeroSlotDTO]]) -> list[dto.HeroOptionDTO]:
    """The powers and the feats on offer, everywhere but among what one would give up."""
    return [o for key in ("power", "known", "borrow", "feat", "in", "trait")
            for slot in made.get(key, ()) for o in slot.options]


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
        hero = _hero(bare, wire)[0].model_copy(update={"mini": hero.mini, "speaks": []})
    # Only what is picked or given: a suggestion is not a training yet.
    unpicked = {q.options[took].ref for slot, q, took, _ in asked.slots
                if q.key == "skill" and slot not in settled}
    trained_in = [s for s in sheet.skills if s not in unpicked]
    hero.skills = [_title(s) for s in sorted(trained_in)]
    skills = beside(party, taken, replace(
        sheet, skills=trained_in, race=sheet.race if chosen else chargen.NO_RACE)) if any(
            not s.down for s in party.sheets) else []
    hero.unpicked = len(unpicked)
    if chosen:
        # A feat or theme only suggested gives nothing yet.
        sure = set(settled.values())
        spoken = languages.given(sheet.race, sure & set(sheet.feats),
                                 sheet.theme if sheet.theme in sure else "", level,
                                 sheet.background if sheet.background in sure else "",
                                 sheet.choices)[0]
        asks = [slot for slot, q, _, _ in asked.slots
                if q.key == "language" and (q.kind == "born" or q.kind in sure)]
        spoken += [settled[slot] for slot in asks if slot in settled]
        hero.speaks = [_tongue(word, wire) for word in dict.fromkeys(spoken)]
        hero.unspoken = sum(slot not in settled for slot in asks)
    hero.god = wire.power(sheet.worships) if "god:0" in settled and sheet.worships else ""
    hero.beast = beasts.of(sheet, wire) if beasts.SLOT in settled else ""
    others = beasts.shut(sheet)
    gifts = _shut_gifts(sheet) if chosen else {}
    trained = {s.lower() for s in sheet.skills}

    questions = {slot: q for slot, q, _, _ in asked.slots}
    picked = {slot: q.options[took].ref for slot, q, took, _ in asked.slots}
    fixer = hero_gear.Fixer(sheet, gear, questions, picked, answers, wire)
    offered = dict.fromkeys(o.ref for q in questions.values() if q.key in ("power", "known")
                            for o in q.options if o.ref != maker.NONE)
    locked = [p for p in offered if not hero_gear.in_play(p, gear)]
    made: dict[str, list[dto.HeroSlotDTO]] = {}
    for slot, q, took, first in asked.slots:
        if not chosen and (q.key in ("boost", "trait", "borrow") or q.kind == "born"
                           or (q.key == "opens" and _giver(q) == "ancestry")):
            continue
        # Beside the two it is about.
        made.setdefault("known" if q.key == "ready" else q.key, []).append(dto.HeroSlotDTO(
            id=slot, prompt=q.prompt, picked=q.options[took].ref,
            suggested=q.options[first].ref,
            options=[_option(q, o, sheet.cls, wire, trained, sheet, fixer, locked)
                     for o in q.options] + [
                _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet,
                        fixer, locked).model_copy(update={
                            "closed": True, "why": q.refused_why
                            or "You have no power to trade for this."})
                for ref in q.refused] + [
                _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet,
                        fixer, locked).model_copy(update={
                            "closed": True, "why": _needs_god(ref, gods, wire),
                            "fixes": [dto.HeroFixDTO(
                                label=f"Follow {wire.power(god)}",
                                answers={"god:0": god}) for god in _kindest(gods)]})
                for ref, gods in q.godless.items()] + [
                _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet,
                        fixer, locked).model_copy(update={
                            "closed": True, "why": _needs_beast(fit, wire),
                            "fixes": [dto.HeroFixDTO(label=f"Take {beasts.called(b, wire)}",
                                                     answers={beasts.SLOT: b}) for b in fit]})
                for ref, fit in others.items() if q.key == "feat"] + [
                _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet,
                        fixer, locked).model_copy(update={
                            "closed": True, "why": _needs_gift(fit, wire),
                            "fixes": [dto.HeroFixDTO(label=f"Take {wire.power(leg)}",
                                                     answers={"trait:0": leg}) for leg in fit]})
                for ref, fit in gifts.items() if q.key == "feat"] + [
                _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet,
                        fixer, locked).model_copy(update=_barred(ref, lacks, wire))
                for ref, lacks in q.barred.items()],
        ))
    _feat_arms(made, fixer, sheet, gear, wire, questions, settled)
    own = _of_theme(made, questions)
    # A choice stands with what brings it. #2441.
    brought = {"ancestry": "race", "item": "item"}
    opens = {step: [s for s in made.get("opens", ())
                    if brought.get(_giver(questions[s.id]), "feat") == step]
             for step in ("race", "item", "feat")}
    tongues = made.pop("language", [])
    steps = []
    for key, title, keys in STEPS:
        slots = [s for k in keys for s in made.get(k, ())]
        steps.append(dto.HeroStepDTO(
            key=key, title=title,
            note=(_ancestry_note(sheet, wire, chosen, "build:0" in settled)
                  if key == "race" else _note(key, party, sheet, hero, not slots)),
            link=_link(key, sheet, settled, slots, wire),
            groups=_groups(key, slots, questions, wire)))
        if key in opens:
            steps[-1].groups += _groups("opens", opens[key], questions, wire)
        if key in ("race", "background", "feat"):
            steps[-1].groups += _groups("language", [
                s for s in tongues if key == (
                    "race" if questions[s.id].kind == "born" else _giver(questions[s.id]))],
                questions, wire)
        if key == "theme":
            for kind, more in own.items():
                steps[-1].groups += _groups(kind, more, questions, wire)
    given = next(s for s in steps if s.key == "power").given = _given(
        sheet, [s for x in steps for g in x.groups for s in g.slots], settled, wire)
    # What is only suggested so far, or comes with a suggestion, is nobody's yet.
    combos.light(_pickable(made), [*settled.values(), *(p.ref for p in given)],
                 combos.friends(party, taken), combos.hands(gear), wire)

    buying = None
    if picked.get("way:0") == maker.BOUGHT:
        buying = _buying(sheet, chosen)
        next(s for s in steps if s.key == "ability").buying = buying
    standing = settled
    odd = next((o.why for s in made.get("theme", ()) for o in s.options
                if o.ref == sheet.theme and o.why), "")
    warnings = [f"{wire.power(sheet.theme)}: {odd} You can keep it all the same."] if odd else []
    warnings += [
        f"{wire.power(p)} will not work. {fixer.why(p)[0]} You can keep it all the same."
        for p in sheet.powers if p in locked
    ] + [
        f"{wire.power(ref)} is gone: one of your feats trades it for another power."
        for slot, ref in picked.items()
        if slot.startswith("power:") and ref != maker.NONE and ref not in sheet.powers
    ]
    if buying and buying.left:
        warnings.append(f"You have {_points(buying.left)} left to spend on ability scores.")
    return dto.HeroDraftDTO(
        steps=steps, hero=hero, level=level,
        names=hero_names.names_for(sheet.race if chosen else "", set(taken), seed),
        answers=standing, warnings=warnings, skills=skills,
        lacks=Skilled(replace(party, sheets=[*party.sheets, *(
            [sheet] if "class:0" in settled else [])]), []).lacks() if skills else [],
        undone=[_said(slot, ref, wire) for slot, ref in answers.items()
                if slot not in standing],
    )


LEVEL_STEPS = (
    ("rise", "Abilities", ("rise",)),
    ("fork", "Class", ("fork",)),
    ("power", "Powers", ("known", "power")),
    ("feat", "Feats", ("feat", "opens", "skill", "language")),
    ("theme", "Theme", ("opens", "skill", "language")),
    ("swap", "Trade", ("out", "in")),
)


def grown(sheet: Sheet, seed: int, answers: dict[str, str]) -> tuple[Sheet, _Asked]:
    """The hero one level on, as picked so far. The sheet handed in is untouched. #1951."""
    import combat_engine.content  # noqa: F401 -- registers the rows

    asked = _Asked(answers, sheet.cls)
    # Nothing asks these again, and what is best hangs on them.
    asked.chassis, asked.build, asked.race = sheet.chassis, sheet.build, sheet.race
    after = replace(sheet)
    after.grow(maker.level_up(sheet, asked, seed=seed))
    return after, asked


def _sure_of(after: Sheet, open_: dict[str, str], questions: dict[str, maker.Question]) -> Sheet:
    """Without the skills and feats that are only suggested so far."""
    unsure = {key: {ref for slot, ref in open_.items() if questions[slot].key == key}
              for key in ("skill", "feat")}
    return replace(after, skills=[s for s in after.skills if s not in unsure["skill"]],
                   feats=[f for f in after.feats if f not in unsure["feat"]])


def level_draft(sheet: Sheet, name: str, seed: int, answers: dict[str, str],
                party: Party | None = None, names: tuple[str, ...] = (),
                place: int = 0) -> dto.HeroDraftDTO:
    """What a new level gives this hero, and what is left to the player. #1951.

    `party` is who they are in, at `place`, for the list of skills. #2403.
    """
    after, asked = grown(sheet, seed, answers)
    wire = Wire(show_names=names_enabled())
    was, (hero, gear) = _hero(sheet, wire)[0], _hero(after, wire)
    hero.title = f"{name}, level {after.level}"
    hero.god = wire.power(sheet.worships) if sheet.worships else ""
    hero.beast = beasts.of(after, wire)
    others, gifts = beasts.shut(sheet), _shut_gifts(sheet)
    standing = asked.standing
    questions = {slot: q for slot, q, _, _ in asked.slots}
    picked = {slot: q.options[took].ref for slot, q, took, _ in asked.slots}
    # As on the page for a new hero: a language only suggested is not spoken yet, and a
    # feat only suggested gives none. #2176.
    open_ = {slot: picked[slot] for slot in picked if slot not in standing}
    unsure = {ref for slot, ref in open_.items() if questions[slot].key == "feat"}
    unsaid = [ref for slot, ref in open_.items()
              if questions[slot].key == "language" and questions[slot].kind not in unsure]
    sure = replace(after, feats=[f for f in after.feats if f not in unsure])
    hero.speaks = [_tongue(word, wire) for word in sure.speaks if word not in unsaid]
    hero.unspoken = len(unsaid)
    # The new feat first: it is the one slot a fix may fill.
    new = [f for f in after.feats if f not in sheet.feats]
    front = replace(after, feats=[*new, *(f for f in after.feats if f not in new)])
    fixer = hero_gear.Fixer(front, gear, questions, picked, answers, wire)
    offered = dict.fromkeys(o.ref for q in questions.values() if q.key in ("power", "known")
                            for o in q.options)
    locked = [p for p in [*offered, *after.powers] if not hero_gear.in_play(p, gear)]
    trained = {s.lower() for s in after.skills}
    made: dict[str, list[dto.HeroSlotDTO]] = {}
    for slot, q, took, first in asked.slots:
        options = [_option(q, o, sheet.cls, wire, trained, sheet, fixer, locked)
                   for o in q.options]
        options += [
            _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet, fixer,
                    locked).model_copy(update={"closed": True,
                                               "why": _needs_god(ref, gods, wire)})
            for ref, gods in q.godless.items()]
        options += [
            _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet, fixer,
                    locked).model_copy(update={"closed": True, "why": _needs_gift(fit, wire)})
            for ref, fit in gifts.items() if q.key == "feat"]
        # The beast one has is the beast one keeps, so there is no fix.
        options += [
            _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet, fixer,
                    locked).model_copy(update={"closed": True, "why": _needs_beast(fit, wire)})
            for ref, fit in others.items() if q.key == "feat"]
        options += [
            _option(q, maker.Option(ref=ref), sheet.cls, wire, trained, sheet, fixer,
                    locked).model_copy(update={"closed": True, "why": q.refused_why})
            for ref in q.refused if q.refused_why]
        if q.key in ("out", "in"):
            for option in options:
                option.fixes = []
        made.setdefault("known" if q.key == "ready" else q.key, []).append(dto.HeroSlotDTO(
            id=slot, prompt=q.prompt, picked=q.options[took].ref,
            suggested=q.options[first].ref, options=options))
    combos.light(_pickable(made), [*sheet.powers, *sheet.feats, *standing.values(),
                                   *(str(i["ref"]) for i in sheet.kit)],
                 combos.friends(party, names, place) if party else [], combos.hands(gear), wire)
    own = _of_theme(made, questions)
    steps = []
    for key, title, keys in LEVEL_STEPS:
        groups = [g for k in keys for g in _groups(
            k, (own if key == "theme" else made).get(k, []), questions, wire)]
        if groups:
            steps.append(dto.HeroStepDTO(key=key, title=title, groups=groups))
    out, into = picked.get("out:0", maker.NONE), next(
        (r for s, r in picked.items() if s.startswith("in:")), maker.NONE)
    for step in steps:
        if step.key == "swap":
            step.note = "You may change one thing you chose before. You do not have to."
            for group in step.groups:
                group.suggested = []
    gains = [dto.GainDTO(
        what={"rise": "Goes up by 1", "power": "You learn", "feat": "Your new feat",
              "opens": f"Your {_giver(q)} gives you", "skill": f"Your {_giver(q)} trains you in",
              "fork": "Your class gives you", "language": "You also speak",
              "known": "You learn", "ready": "Ready for a fight"}[q.key],
        name=_said(slot, picked[slot], wire), guess=slot not in standing)
        for slot, q, _, _ in asked.slots if q.key not in ("out", "in")]
    # What the class and the theme give with nothing to pick.
    asked_of = {q.kind for q in questions.values()}
    came = [p for p in after.powers if p not in sheet.powers]
    ours = set(themes.gives(after.theme, after.level))
    gains += [dto.GainDTO(what=f"Your {'theme' if ref in ours else 'class'} gives you",
                          name=wire.power(ref), text=_printed(ref) if ref in ours else "")
              for ref in came if (ref.startswith("cf:") or ref in ours)
              and not asked_of & {ref, chargen.EXTRA_PICKS.get(ref, ref)}
              and not any(p.startswith(f"{ref}s") for p in came)]
    if into != maker.NONE:
        gains.append(dto.GainDTO(what=f"In place of {_said('out', out, wire)}",
                                 name=_said("in", into, wire)))
    warnings = [f"{wire.power(p)} will not work. {fixer.why(p)[0]} You can keep it all the same."
                for p in after.powers if p in locked and p not in sheet.powers]
    if out != maker.NONE and into == maker.NONE:
        warnings.append(f"Pick what to take in place of {_said('out', out, wire)}, "
                        "or you keep it.")
    return dto.HeroDraftDTO(
        steps=steps, hero=hero, level=after.level, rising=True, before=was.numbers,
        gains=gains, answers=standing, warnings=warnings,
        skills=beside(replace(party, sheets=[
            *party.sheets[:place], sheet, *party.sheets[place + 1:]]), names,
            _sure_of(after, open_, questions), place) if party else [],
        undone=[_said(slot, ref, wire) for slot, ref in answers.items()
                if slot not in standing])


def _said(slot: str, ref: str, wire: Wire) -> str:
    """A pick, in words."""
    key = slot.split(":", 1)[0]
    if key == "fork":
        return _fork(ref, wire)[0]
    if key == "buy":
        return f"{ABILITIES[slot.split(':')[1]]} {ref}"
    if key == "way":
        return "buying your scores" if ref == maker.BOUGHT else "the six numbers"
    if key == "god" and ref == maker.NONE:
        return "No god"
    if key == "knack":
        return _knack(ref)
    if key in ("power", "known", "ready", "feat", "race", "trait", "borrow", "background",
               "god", "theme", "beast") or (key in ("out", "in", "opens") and get(ref) is not None):
        return _trait_name(ref) or wire.power(ref)
    if key == "item" or ref in chargen.SUPERIOR:
        return wire.item(ref)
    if ref in chargen.PRINTED:
        return _title(chargen.PRINTED[ref].slug)
    return ABILITIES.get(ref) or _title(ref)


def _who(cls: str, before: list[Sheet], name: str = "") -> saves.Persona:
    who = saves.Persona.by_class(cls, sum(s.cls == cls for s in before))
    who.name = name.strip() or who.name
    return who


def _alone(who: saves.Persona, typed: str, taken: Iterable[str]) -> None:
    """No two of a party share a name: what is remembered of a hero, who plays them and who
    a typed line asks all go by it. One the player typed is refused, ours is changed. #2422."""
    held = {name for name in taken if name.strip()}
    if typed.strip():
        if had := tavern.clash(who.name, held):
            raise ValueError(f"somebody in the party is called {had} already. "
                             "Give this hero another name.")
        return
    word, nth = who.name.rstrip(" 0123456789"), 1
    while who.name in held:
        nth += 1
        who.name = f"{word} {nth}"


def made(level: int, seed: int, party: Party, answers: dict[str, str],
         name: str, looks: looks_mode.Looks | None = None,
         taken: Iterable[str] = ()) -> tuple[Sheet, saves.Persona]:
    """The finished hero, and who they are. `taken` is what the others are called."""
    sheet, _ = _run(level, seed, party, answers)
    sheet.looks = looks_mode.clean(looks or {})
    who = _who(sheet.cls, party.sheets, name)
    _alone(who, name, taken)
    return sheet, who


def save(level: int, seed: int, group: str, answers: dict[str, str],
         name: str, looks: looks_mode.Looks | None = None) -> dict[str, object]:
    """Add the hero to a saved group, making the group if there is none."""
    with looks_mode.WRITING:
        party, personas = _group(group)
        for at in range(len(personas), len(party.sheets)):
            personas.append(_who(party.sheets[at].cls, party.sheets[:at]))
        sheet, who = made(level, seed, party, answers, name, looks,
                          [p.name for p in personas])
        party.sheets.append(sheet)
        personas.append(who)
        saves.save_party(party, group, personas)
    return {"group": group, "name": personas[-1].name,
            "heroes": [p.name for p in personas]}
