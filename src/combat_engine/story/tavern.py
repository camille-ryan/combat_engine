"""Before an adventure: who comes with you. #1768.

Camille, 2026-12-23:

> *"Right now I'm envisioning that the player makes one character for sure.
> They can decide to make others or hire npcs at a tavern or guild to fill
> out the party. I like the idea of havnig a vignette to do this before an
> adventure."*

and 2026-12-13, on saying who you travel with:

> *"I could say I'm traveling with my friend Bezabel ... mage is not a
> class, and the system should be able to resolve it to wizard (through LLM
> not hardcoded)"*

`gather` puts one question at a time, the way `maker.interview` does, so a
terminal, a page and an instrument can all drive it. It ends when the player
sets out, with as few people as they like.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from random import Random

from combat_engine import chargen
from combat_engine.db import localisation

from . import Sheet, llm, maker, plain
from .save import GIVEN_NAMES, Campaign, Persona, invent_personality

#: How many people are looking for an adventure, beyond the places to fill.
SPARE = 2

#: What a hero of each role is for, in words a player knows.
DOES = {
    "defender": "stands in front and keeps foes off the others",
    "leader": "heals people and helps them fight better",
    "striker": "hits one foe very hard",
    "controller": "hits many foes at once and slows them down",
}

OPENING = (
    "There is an inn on the way, the sort where people wait for company on the road. Nobody "
    "sets out from here alone if they can help it.")


#: Smaller fights are still harder for fewer: nobody is there to stand you up.
SHORT = ("The fights ahead are meant for {n}. They get smaller for fewer, "
         "but with nobody to help you up they are more dangerous.")
ALONE = " A hero alone will lose most of them."


@dataclass
class Comer:
    """Somebody who may come along."""

    sheet: Sheet
    who: Persona
    #: `made`, `friend` or `asked`.
    how: str = "asked"
    #: What they are to the player's hero, in the player's word: `friend`.
    tie: str = ""

    def line(self) -> str:
        race = race_word(self.sheet.race)
        return (f"{self.who.name}, {_a(race + ' ' + self.sheet.cls)}: "
                if race else f"{self.who.name}, {_a(self.sheet.cls)}: "
                ) + DOES.get(chargen.class_role(self.sheet.cls), "fights")


def _a(word: str) -> str:
    return f"{'an' if word[:1] in 'aeiou' else 'a'} {word}"


def race_word(ref: str) -> str:
    return str((localisation().get(ref) or {}).get("name", "")).lower()


def _wanted(sheets: list[Sheet], rng: Random, count: int) -> list[str]:
    """Classes to offer: the roles nobody has first, no class twice."""
    pool = sorted(set(chargen.CLASSES) - {s.cls for s in sheets})
    rng.shuffle(pool)
    out: list[str] = []
    have = [chargen.class_role(s.cls) for s in sheets]
    while pool and len(out) < count:
        # The role the party and those already offered have least of.
        pick = min(pool, key=lambda c: have.count(chargen.class_role(c)))
        pool.remove(pick)
        have.append(chargen.class_role(pick))
        out.append(pick)
    return out


def _name(taken: set[str], rng: Random) -> str:
    free = [n for n in GIVEN_NAMES if n not in taken]
    return rng.choice(free or list(GIVEN_NAMES))


def looking(sheets: list[Sheet], names: set[str], *, count: int, level: int,
             seed: str) -> list[Comer]:
    """The people at the inn looking for an adventure. They share alike: #1962."""
    rng, taken, out = Random(f"{seed}:tavern"), set(names), []
    for n, cls in enumerate(_wanted(sheets, rng, count)):
        name = _name(taken, rng)
        taken.add(name)
        out.append(Comer(
            maker.dealt(cls, level=level, seed=_number(f"{seed}:{n}"),
                        themed=True),
            Persona.drawn(cls, name)))
    return out


def _number(key: str) -> int:
    return Random(key).randrange(1 << 30)


# -- somebody the player describes ------------------------------------------

_DESCRIBE = """\
A player says who is travelling with them. Fill in what the player said about
that person.

name: the person's name, exactly as the player wrote it. Empty if there is none.
race: the closest in the list. "not said" if the player did not say.
tie: what the person is to the player, in one word the player wrote, such as
friend or sister. Empty if the player did not say.
"""

#: Asked alone. With the bare names in the same call as the rest it was right
#: for 6 lines in 20, and like this for 40 in 42. **The common ones are first**:
#: in another order a mage was a sorcerer. #1768.
_CLASS = """\
A player describes somebody. Which kind of hero is that person?

fighter: a trained soldier or knight with a weapon and heavy armour
wizard: the usual kind of magic user, who learned spells by study
rogue: a thief, burglar or sneak who fights with small blades
cleric: a priest who heals and calls on a god
ranger: a hunter, tracker or archer of the wild
paladin: a holy warrior or knight sworn to a god
barbarian: a wild warrior who fights in a rage
bard: a musician, singer or storyteller with magic
druid: a keeper of nature who turns into animals
monk: fights unarmed, with fists and feet
warlock: got magic from a bargain with a dark power
sorcerer: born with wild magic in the blood
warden: a guardian who draws strength from the land and takes wild shapes
swordmage: fights with a sword and arcane magic together
battlemind: a warrior who uses the power of the mind to fight up close
warlord: an officer who leads others in battle and gives orders
shaman: speaks with spirits and has a spirit companion
ardent: stirs and shares feelings with the power of the mind
artificer: an inventor who makes machines and magic items
runepriest: a priest who fights with holy runes
avenger: a holy killer who hunts the enemies of a god
assassin: a hired killer who uses shadows and poison
vampire: an undead who drinks blood
invoker: speaks the words of a god to strike foes from afar
psion: reads and moves things with the power of the mind
seeker: a hunter whose arrows carry nature spirits
"""

NOT_SAID = "not said"


def _classes() -> list[str]:
    """Every class, in the order `_CLASS` has them."""
    said = re.findall(r"(?m)^(\w+): ", _CLASS)
    return sorted(chargen.CLASSES, key=lambda c: (
        said.index(c) if c in said else len(said), c))


def _describe_schema() -> dict:
    races = sorted({race_word(r) for r in chargen.RACES} - {""})
    return {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "race": {"type": "string", "enum": [NOT_SAID, *races]},
            "tie": {"type": "string"},
        },
        "required": ["name", "race", "tie"],
    }


def describe(line: str, role: llm.Role | None) -> dict[str, str]:
    """`name`, `race` (a ref), `cls` and `tie`, each empty when not said.

    **A name and a tie must be words the player wrote**, and a race must be
    named. A class need not be: *mage* is the case this exists for.
    """
    got: dict = {}
    if role is not None:
        try:
            got = llm.structured(role, [
                {"role": "system", "content": _DESCRIBE},
                {"role": "user", "content": line}],
                _describe_schema(), tag="describe")
            got |= llm.structured(role, [
                {"role": "system", "content": _CLASS},
                {"role": "user", "content": line}], {
                    "type": "object",
                    "properties": {"class": {
                        "type": "string",
                        "enum": _classes()}},
                    "required": ["class"]}, tag="class")
        except llm.NoModel:
            got = {}
    races = {race_word(r): r for r in reversed(list(chargen.RACES))}
    races.pop("", None)
    cls = str(got.get("class", ""))
    if cls not in chargen.CLASSES:
        cls = next((c for c in sorted(chargen.CLASSES) if _in(c, line)), "")
    # The longest name first: one race's name can end in another's.
    race = next((r for r in sorted(races, key=len, reverse=True)
                 if _in(r, line)), "")
    name = " ".join(str(got.get("name", "")).split())
    if not name or not _in(name, line):
        name = _a_name(line, {*races, *chargen.CLASSES})
    tie = str(got.get("tie", "")).strip().lower()
    if not tie.isalpha() or tie in {cls, race, name.lower()} or not re.search(
            rf"\bmy (?:[\w-]+ ){{0,2}}{tie}\b", line, re.I):
        tie = "friend" if _in("friend", line) else ""
    # **Only a name and a tie say nothing about a class**, and it guessed.
    if not _in(cls, line) and not {
            w for w in re.findall(r"[a-z]{3,}", line.lower())
            } - _NOTHING_SAID - set(
                re.findall(r"[a-z]+", f"{tie} {race} {name.lower()}")):
        cls = ""
    return {"name": name, "race": races.get(race, ""), "cls": cls, "tie": tie}


_NOTHING_SAID = frozenset((
    "and", "called", "named", "with", "the", "old", "young", "little", "big",
    "best", "dear", "travelling", "traveling", "this", "that", "his", "her",
    "their", "name", "who", "also", "just", "from", "home"))


def _in(word: str, line: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", line, re.I) is not None


def _a_name(line: str, not_these: set[str]) -> str:
    """A capitalised word that does not open the line, or `""`."""
    for word in re.findall(r"(?<=[\w,'\u2019] )[A-Z][\w'\u2019-]+", line):
        if word.lower() not in not_these and word not in {"I", "I'm", "I\u2019m"}:
            return word
    return ""


def friend(line: str, sheets: list[Sheet], names: set[str], *, level: int,
           seed: str, role: llm.Role | None = None) -> Comer:
    """Who the player described. What they did not say is dealt."""
    said, rng = describe(line, role), Random(f"{seed}:friend:{line}")
    cls = said["cls"] or _wanted(sheets, rng, 1)[0]
    sheet = maker.dealt(cls, level=level, race=said["race"],
                        seed=_number(f"{seed}:friend:{line}"), themed=True)
    return Comer(sheet, Persona.drawn(cls, said["name"] or _name(names, rng)),
                 "friend", said["tie"])


# -- the evening ------------------------------------------------------------


def join(campaign: Campaign, comer: Comer) -> None:
    """Put somebody in the party, and write down how they came to be in it."""
    sheets = campaign.party.sheets
    # Three lists run beside `sheets` by index and may be short of it.
    for slot in range(len(campaign.personas), len(sheets)):
        campaign.personas.append(campaign.persona(slot))
    for slot in range(len(campaign.control), len(sheets)):
        campaign.control.append(campaign.controls(slot))
    lead = campaign.personas[0].name if campaign.personas else ""
    who = comer.who
    if lead and comer.how == "asked":
        who.tie = f"You met {lead} at an inn today and were asked to join this adventure."
        fact = (f"{lead} met {who.name} at an inn and asked them to join, just "
                "before setting out.")
    elif lead and comer.how == "friend":
        what = f"{lead}'s {comer.tie}" if comer.tie else f"known to {lead}"
        who.tie = f"You are {what}, and you have travelled together before."
        fact = f"{who.name} is {what}, and they have travelled together before."
    else:
        fact = ""
    sheets.append(comer.sheet)
    campaign.personas.append(who)
    campaign.control.append("human" if comer.how == "made" else "ai")
    if fact:
        campaign.told.remember(who.name, fact, where="before the adventure")
    if not campaign.visited:
        campaign.began = (sheets[0].level, sheets[0].xp)


def gather(
    campaign: Campaign, places: int, *,
    answer: maker.Answerer,
    tell: Callable[[str], str],
    make: Callable[[], Comer | None],
    say: Callable[[str], None],
    ask: Callable[[str], str] | None = None,
    role: llm.Role | None = None,
) -> None:
    """Fill the party up to `places`, or stop when the player sets out.

    `tell` asks for a line of text, `make` runs the hero maker and may come
    back with nobody. The first pick on offer is always somebody at the inn, so taking
    every default fills the party.
    """
    sheets = campaign.party.sheets
    if not sheets:
        comer = make()
        if comer is None:
            return
        comer.how = "made"
        join(campaign, comer)
    if len(sheets) >= places:
        return
    say(OPENING)
    level = max(s.level for s in sheets)
    seed = f"{campaign.seed}:{campaign.module}"

    def names() -> set[str]:
        return {campaign.persona(n).name for n in range(len(sheets))}

    waiting = looking(sheets, names(), count=places - len(sheets) + SPARE,
                       level=level, seed=seed)
    while len(sheets) < places:
        left = places - len(sheets)
        options = [maker.Option(ref=f"ask {c.who.name}", why=c.line(), sheet=c.sheet)
                   for c in waiting]
        options += [
            maker.Option("friend", why="somebody you already travel with"),
            maker.Option("make", why="make another hero of your own"),
            maker.Option("set out", why="go alone" if len(sheets) == 1
                         else f"go as {plain.some(len(sheets), 'hero', 'heroes')}"),
        ]
        at = answer(maker.Question(
            key="company",
            prompt=f"Who comes with you? There {'is' if left == 1 else 'are'} "
                   f"{plain.some(left, 'place')} left.",
            options=options))
        picked = options[at].ref
        if picked == "set out":
            say(f"You set out as you are. {SHORT.format(n=places)}"
                + (ALONE if len(sheets) == 1 else ""))
            return
        if picked == "friend":
            line = tell("Who are they? A name, and what they are like.").strip()
            if not line:
                continue
            comer = friend(line, sheets, names(), level=level, seed=seed,
                           role=role)
        elif picked == "make":
            found = make()
            if found is None:
                continue
            comer = found
            comer.how = "made"
        else:
            comer = waiting.pop(at)
        if comer.how != "made" and ask is not None:
            comer.who.personality = invent_personality(comer.sheet.cls, ask)
        join(campaign, comer)
        say(f"{comer.line()}. They are coming with you.")
    say("That is everybody. You set out in the morning.")
