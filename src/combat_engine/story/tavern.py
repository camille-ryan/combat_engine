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
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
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
    #: What the player did not say, or said in a way we had to guess at, to them.
    guessed: list[str] = field(default_factory=list)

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


def _name(taken: set[str], rng: Random, pool: Sequence[str] = GIVEN_NAMES) -> str:
    free = [n for n in pool if n not in taken]
    return rng.choice(free or list(GIVEN_NAMES))


def clash(name: str, taken: set[str]) -> str:
    """Whoever has this name already, or `""`. #2423.

    By the first name, which is how a typed line asks somebody.
    """
    first = name.split()[:1]
    return next((n for n in sorted(taken) if first and [
        w.casefold() for w in n.split()[:1]] == [first[0].casefold()]), "")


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
people: the word the player wrote for what people or creature they are, such as
centaur or human. Empty if the player did not say.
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

#: Asked only about a word we don't know. It took a knight and a friend for a people.
#: Like this it was right for 47 words in 52, and the other five were creatures it took
#: for a job. #2343.
_BORN = (
    "A word somebody used for a person in a fantasy story. Sort it.\n\n"
    "born as it: a people or a kind of creature, such as centaur, giant or lizardfolk\n"
    "not born as it: a job, a rank, an age or how somebody is known, such as soldier, "
    "captain, old man or friend\n")
BORN = "born as it"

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
            "people": {"type": "string"},
            "tie": {"type": "string"},
        },
        "required": ["name", "race", "people", "tie"],
    }


#: Other words for one of them, by ref.
_ALSO = {"dark elf": "r16", "high elf": "r3", "hobbit": "r5"}


def _forms(word: str) -> list[str]:
    """Every usual form of a people's name: one of them, many, and *like them*."""
    out = [word, f"{word}s", f"{word}en"]
    if word.endswith("f"):
        out += [f"{word[:-1]}v{end}" for end in ("es", "en", "ish", "in")]
    if word.endswith("e"):
        out.append(f"{word[:-1]}ish")
    elif len(word) > 4 or re.search(r"[^aeiou]{2}$", word):
        out.append(f"{word}ish")
    return out


def _peoples() -> dict[str, tuple[str, ...]]:
    """Each form a player may write, in small letters, to the refs it may mean.

    More than one where two kinds share a last word and nobody has it alone.
    """
    names = {ref: re.sub(r"\s*\(.*", "", race_word(ref)) for ref in chargen.RACES}
    names = {ref: name for ref, name in names.items() if name}
    said = [(name, ref) for ref, name in names.items()] + [
        (word, ref) for word, ref in _ALSO.items() if ref in names]
    out: dict[str, tuple[str, ...]] = {}
    for name, ref in said:
        for form in _forms(name):
            out.setdefault(form, (ref,))
    kinds: dict[str, list[str]] = {}
    for ref, name in names.items():
        if " " in name:
            kinds.setdefault(name.split()[-1], []).append(ref)
    for word, refs in kinds.items():
        for form in _forms(word):
            out.setdefault(form, tuple(refs))
    return out


def _named_people(line: str) -> list[tuple[str, tuple[str, ...]]]:
    """The peoples a line names, first one first: the words, and the refs."""
    known = _peoples()
    either = "|".join(re.sub(r"\\?[ -]", r"[\\s-]?", re.escape(w)) for w in known)
    if not either:
        return []
    flat = {re.sub(r"[\s-]", "", w): refs for w, refs in known.items()}
    return [(m[0], flat[re.sub(r"[\s-]", "", m[0].lower())])
            for m in re.finditer(rf"(?<!\w)(?:{either})(?!\w)", line, re.I)]


def _nearly(line: str, ref: str) -> str:
    """The word in the line that is this people's name spelled wrong, or `""`."""
    forms = [w for w, refs in _peoples().items() if refs == (ref,)]
    return next((w for w in re.findall(r"[\w-]{4,}", line) if any(
        SequenceMatcher(None, w.lower(), f).ratio() >= 0.75 for f in forms)), "")


def _is_born(word: str, role: llm.Role | None) -> bool:
    if role is None:
        return False
    try:
        return llm.structured(role, [
            {"role": "system", "content": _BORN}, {"role": "user", "content": word}], {
                "type": "object",
                "properties": {"kind": {
                    "type": "string", "enum": [BORN, f"not {BORN}"]}},
                "required": ["kind"]}, tag="born").get("kind") == BORN
    except llm.NoModel:
        return False


@dataclass
class Described:
    """What a player said about somebody. Each is empty when not said."""

    name: str = ""
    #: The ref of their people.
    race: str = ""
    cls: str = ""
    tie: str = ""
    #: The player's own word for a people, where it is none of ours or more than one.
    people: str = ""
    #: Which ones that word may mean. Empty: any.
    kinds: tuple[str, ...] = ()
    #: The player wrote the class. Else it was read into what they said.
    plain: bool = True


def describe(line: str, role: llm.Role | None) -> Described:
    """**A name and a tie must be words the player wrote**, and so must a people, in any
    form. A class need not be: *mage* is the case this exists for.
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
    out = Described()
    cls = str(got.get("class", ""))
    if cls not in chargen.CLASSES:
        cls = next((c for c in sorted(chargen.CLASSES) if _in(c, line)), "")

    heard = _named_people(line)
    model = next((r for r in chargen.RACES if race_word(r) == got.get("race")
                  and race_word(r)), "")
    word = ""
    if heard:
        # The first one said, unless the model is sure it is another of them.
        word, refs = next((h for h in heard if h[1] == (model,)), heard[0])
        if len(refs) == 1:
            out.race = refs[0]
        else:
            out.people, out.kinds = word, refs
    elif model and (word := _nearly(line, model)):
        out.race = model
    else:
        people = str(got.get("people", "")).strip().strip(".,").lower()
        if (people and _in(people, line) and people not in _NOTHING_SAID
                and people not in chargen.CLASSES and _is_born(people, role)):
            out.people = word = people

    theirs = {w.lower() for w, _ in heard} | {word.lower()} - {""}
    out.name = _their_name(line, str(got.get("name", "")), theirs)
    tie = str(got.get("tie", "")).strip().lower()
    if (not tie.isalpha() or tie in {*_NOTHING_SAID, cls, *theirs, out.name.lower()}
            or not re.search(rf"\bmy (?:[\w-]+ ){{0,2}}{tie}\b", line, re.I)):
        kin = re.search(rf"\bmy (?:[\w-]+ )?({_KIN})\b", line, re.I)
        tie = kin[1].lower() if kin else "friend" if _in("friend", line) else ""
    out.tie = tie
    # **Only a name, a people and a tie say nothing about a class**, and it guessed.
    if not _in(cls, line) and not {
            w for w in re.findall(r"[a-z]{3,}", line.lower())
            } - _NOTHING_SAID - set(re.findall(
                r"[a-z]+", f"{tie} {' '.join(theirs)} {out.name.lower()}")):
        cls = ""
    out.cls, out.plain = cls, bool(cls) and _in(cls, line)
    return out


_NOTHING_SAID = frozenset((
    "and", "called", "named", "with", "the", "old", "young", "little", "big",
    "best", "dear", "travelling", "traveling", "this", "that", "his", "her",
    "their", "name", "who", "also", "just", "from", "home"))

#: What somebody may be to the player, for when there is no model to ask.
_KIN = ("friend|brother|sister|cousin|father|mother|son|daughter|uncle|aunt|nephew|niece|"
        "husband|wife|twin|teacher|student|neighbour|neighbor|partner|servant|companion")

#: Words that never begin a name.
_NO_NAME = _NOTHING_SAID | {
    "a", "an", "my", "our", "i", "i'm", "me", "we", "is", "are", "was", "he",
    "she", "they", "it", "of", "in", "on", "to", "for", "or", "some", "somebody",
    "someone", "one", "another", "bring", "brings", "want", "please", "there",
    *_KIN.split("|")}


def _in(word: str, line: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", line, re.I) is not None


def _their_name(line: str, offered: str, theirs: set[str]) -> str:
    """What the player called them, or `""`. `offered` is the model's answer.

    A people, a class or a describing word is no name, however it is written.
    """
    line, offered = (said.replace("\u2019", "'") for said in (line, offered))
    ours = {part for word in (*theirs, *chargen.CLASSES)
            for part in re.split(r"[\s-]", word)} | theirs
    word = r"[^\W\d_][\w'-]*"

    def trimmed(said: str) -> str:
        words = re.findall(word, said)
        while words and words[0].lower() in _NO_NAME:
            words.pop(0)
        end = next((i for i, w in enumerate(words) if w.lower() in ours), len(words))
        words = words[:end]
        while words and words[-1].lower() in _NO_NAME:
            words.pop()
        return " ".join(words)

    def shown(name: str) -> bool:
        """Does the line use it as a name?"""
        at = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", line)
        if at is None:
            return False
        before, after = line[:at.start()].rstrip(), line[at.end():].lstrip()
        if re.search(r"\b(?:named|called|name is|name's)$", before, re.I):
            return True
        last = (re.findall(word, before) or [""])[-1].lower()
        if last in {"a", "an"}:
            return False
        if not before.strip(" -\"'"):     # it opens the line, where all have a capital
            return not after or re.match(
                r"[,:;.(-]|(?:the|is|who|an?|my)\b", after) is not None
        return name[0].isupper() or (
            re.search(rf"\bmy (?:[\w-]+ ){{0,2}}{re.escape(name)}\b", line) is not None
            and last not in {"my", *_NOTHING_SAID})

    found = re.search(rf"\b(?:named|called|name is|name's)\s+({word}(?: {word})?)",
                      line, re.I)
    beside = re.search(rf"\bmy (?:[\w-]+ )?(?:{_KIN}) ({word})(?=$|[,.])", line, re.I)
    for said in (offered, found[1] if found else "", beside[1] if beside else "",
                 *re.findall(r"(?<=[\w,'] )[A-Z][\w'-]+", line),
                 *re.findall(f"^{word}", line)):
        name = trimmed(" ".join(said.split()))
        if name and _in(name, line) and shown(name):
            return name if name != name.lower() else name.title()
    return ""


#: `(race, names taken) -> names`: what to call one of that people.
Namer = Callable[[str, set[str]], Sequence[str]]


def friend(said: Described, sheets: list[Sheet], names: set[str], *, level: int,
           seed: str, names_for: Namer | None = None) -> Comer:
    """Who the player described. What they did not say is dealt, and told."""
    rng = Random(f"{seed}:friend")
    cls = said.cls or _wanted(sheets, rng, 1)[0]
    sheet = maker.dealt(cls, level=level, race=said.race,
                        seed=_number(f"{seed}:friend"), themed=True)
    pool = names_for(sheet.race, names) if names_for else GIVEN_NAMES
    guessed = [what for what, known in (
        ("name", said.name), ("ancestry", said.race), ("class", said.cls)) if not known]
    return Comer(sheet, Persona.drawn(cls, said.name or _name(names, rng, pool)),
                 "friend", said.tie, guessed)


# -- the evening ------------------------------------------------------------


#: Where what is known of a companion comes from, and how a tie with one begins who was
#: met at the inn.
BEFORE, MET = "before the adventure", "You met "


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
        who.tie = f"{MET}{lead} at an inn today and were asked to join this adventure."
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
        campaign.told.remember(who.name, fact, where=BEFORE)
    if not campaign.visited:
        campaign.began = (sheets[0].level, sheets[0].xp)


def leave(campaign: Campaign, slot: int) -> Comer:
    """Send somebody away before the party sets out, and take back what `join` wrote. #2344.

    Nobody remembers a person who never came. Not the first hero, whom the others know.
    """
    if not 0 < slot < len(campaign.party.sheets):
        raise ValueError("Nobody there can be sent away.")
    who, control = campaign.persona(slot), campaign.controls(slot)
    how = ("made" if control == "human" else
           "asked" if who.tie.startswith(MET) else "friend")
    sheet = campaign.party.sheets.pop(slot)
    for beside in (campaign.personas, campaign.control, campaign.formation):
        if slot < len(beside):
            del beside[slot]
    campaign.told.forget(who.name, BEFORE)
    who.tie = ""
    return Comer(sheet, who, how)


def gather(
    campaign: Campaign, places: int, *,
    answer: maker.Answerer,
    tell: Callable[[str], str],
    make: Callable[[], Comer | None],
    say: Callable[[str], None],
    ask: Callable[[str], str] | None = None,
    role: llm.Role | None = None,
    names_for: Namer | None = None,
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
    # A party that came full is not stopped. One that filled up here still may be.
    if len(sheets) >= places and not any(p.tie for p in campaign.personas):
        return
    say(OPENING)
    level = max(s.level for s in sheets)
    seed = f"{campaign.seed}:{campaign.module}"

    def names() -> set[str]:
        return {campaign.persona(n).name for n in range(len(sheets))}

    waiting = looking(sheets, names(), count=places - len(sheets) + SPARE,
                       level=level, seed=seed)
    while True:
        left = places - len(sheets)
        for n, c in enumerate(waiting):
            if c.how != "made" and clash(c.who.name, names()):
                c.who.name = _name(names() | {w.who.name for w in waiting},
                                   Random(f"{seed}:{len(sheets)}:{n}"))
        options = [maker.Option(ref=f"ask {c.who.name}", why=c.line(), sheet=c.sheet)
                   for c in waiting] + [
            maker.Option("friend", why="somebody you already travel with"),
            maker.Option("make", why="make another hero of your own"),
        ] if left else []
        options.append(maker.Option("set out", why="go alone" if len(sheets) == 1
                       else f"go as {plain.some(len(sheets), 'hero', 'heroes')}"))
        # One each, so a page can put it beside them. #2344.
        options += [maker.Option(f"leave {n}", why=f"send away {_who(campaign, n)}")
                    for n in range(1, len(sheets))]
        at = answer(maker.Question(
            key="company",
            prompt=f"Who comes with you? There {'is' if left == 1 else 'are'} "
                   f"{plain.some(left, 'place')} left." if left
            else "That is everybody. Are you ready to go?",
            options=options))
        picked = options[at].ref
        if picked == "set out" and not left:
            say("You set out in the morning.")
            return
        if picked == "set out":
            say(f"You set out as you are. {SHORT.format(n=places)}"
                + (ALONE if len(sheets) == 1 else ""))
            return
        if picked.startswith("leave "):
            gone = leave(campaign, int(picked.split()[1]))
            say(f"{gone.who.name} is not coming after all.")
            if gone.how != "friend":
                waiting.append(gone)
            continue
        if picked == "friend":
            found = _described(sheets, names(), level, f"{seed}:{len(sheets)}", role,
                               answer, tell, names_for)
            if found is None:
                continue
            comer = found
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


def _who(campaign: Campaign, slot: int) -> str:
    sheet = campaign.party.sheets[slot]
    return f"{campaign.persona(slot).name}, {_what(sheet.race, sheet.cls)}"


def _what(race: str, cls: str) -> str:
    return _a(f"{race_word(race)} {cls}".strip())


def _pick(answer: maker.Answerer, key: str, prompt: str, refs: Sequence[str],
          words: Callable[[str], str]) -> str:
    """One of these, or `""` for none of them."""
    options = [maker.Option(ref, why=words(ref)) for ref in refs]
    options.append(maker.Option("none", why="none of these"))
    picked = options[answer(maker.Question(key=key, prompt=prompt, options=options))].ref
    return "" if picked == "none" else picked


def _described(sheets: list[Sheet], names: set[str], level: int, seed: str,
               role: llm.Role | None, answer: maker.Answerer, tell: Callable[[str], str],
               names_for: Namer | None) -> Comer | None:
    """Somebody the player describes, shown to them before they join. #2343.

    **Never another people without a word**: one we don't have is asked about, and what
    nobody said is told as our own pick.
    """
    peoples = sorted((r for r in chargen.RACES if race_word(r)), key=race_word)
    line = tell("Who are they? A name, and what they are like.").strip()
    said = describe(line, role) if line else None
    while said is not None:
        cls = said.cls or "hero"
        # Who plays a hero and what is remembered of them go by the name.
        if has := clash(said.name, names):
            new = tell(f"{has} is with you already. What is this one called?")
            said.name = " ".join(new.split())[:40]
            if clash(said.name, names):
                said.name = ""
        if said.people and not said.race:
            said.race = _pick(
                answer, "people",
                f"There is more than one kind of {said.people} here. Which is it?" if said.kinds
                else f"There is no ancestry here called {said.people}. Which is nearest?",
                said.kinds or peoples, lambda r, c=cls: _what(r, c))
            said.people = ""
        comer = friend(said, sheets, names, level=level, seed=f"{seed}:{line}",
                       names_for=names_for)
        ours = [w for w in comer.guessed if w != "class" or said.plain]
        about = f" They are your {said.tie}." if said.tie else ""
        if ours:
            about += f" We did not catch their {plain.listed(ours)}, so we picked."
        if said.cls and not said.plain:
            about += f" {_a(said.cls).capitalize()} is the nearest we have to what you said."
        does = {
            "yes": "yes, they come along", "again": "say it again",
            "name": "give them another name", "people": "give them another ancestry",
            "class": "give them another class", "nobody": "nobody after all"}
        at = answer(maker.Question(
            key="friend", prompt=f"{comer.line()}.{about} Is that who you mean?",
            options=[maker.Option(ref, why=why, sheet=comer.sheet if ref == "yes" else None)
                     for ref, why in does.items()]))
        picked = [*does][at]
        if picked == "yes":
            return comer
        if picked == "nobody":
            return None
        if picked == "again":
            line = tell("Who are they? A name, and what they are like.").strip()
            said = describe(line, role) if line else None
        elif picked == "name":
            said.name = " ".join(tell("What is their name?").split())[:40] or said.name
        elif picked == "people":
            said.race = _pick(answer, "people", "Which ancestry are they?", peoples,
                              lambda r, c=cls: _what(r, c)) or said.race
        else:
            new = _pick(answer, "class", "What are they?", _classes(), _a)
            said.cls, said.plain = new or said.cls, bool(new) or said.plain
    return None
