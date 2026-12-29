"""What an encounter on a page is *for*, in terms this edition can build.

An adventure from another edition states its fights in numbers that mean
nothing here. Camille, 2026-12-22:

> *"The edition conversion requires that we get the gist of an encounter, and
> then the 4e encounter constructer can pick relevant number and level of
> monsters and reflavor (or not) to match that gist."*

So a model reads one page and says who is there, what part each plays and how
dangerous it feels; `cast_list` does the rest. **No number is taken from the
page but a count of bodies.**

**Most encounters are not fights.** An adventure is full of people who fight
only if the party makes them, and fielding those killed the party in every
one of 24 runs. So a fight starts by itself only when the page has somebody
attack whatever the party does. Everybody else is a scene to talk through,
with the fight behind a choice.

The questions are asked apart, because asked together the model called every
encounter a fight:

* `STANCE` -- is anybody here at all, and is a straight fight hopeless?
* `NIGHT` -- does the party sleep? A book says so in passing, and a party that
  never rests dies early.
* `STARTS` -- for each being, who starts it. Then `PROVE`, about one being at
  a time, because the first answer finds every attacker and some extra.
* `STILL` and `CLAIM` -- of whoever is left, what they do to heroes who only stand there,
  and whether they start it. A page where neither says so of anybody waits. #1871.
* `NOW` -- asked when somebody attacks: is it run from this page, or is this
  the chapter telling the DM about it beforehand?
* `BEINGS` -- what they are, asked about one side of the fight at a time.
* `HARD` -- only the author's own words make a fight harder than usual. Asked
  how dangerous it looked, the model called half the book deadly.
* `INTENT` and `TRIGGER` -- for somebody who fights only if provoked: what
  they are after, for the DM to play, and what provokes them, which becomes a
  way into the fight. Asked in one question they came out wrong.

`plans/20261214-ner-bakeoff.md` has the measurements.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Container
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from .importer import _CHAPTER
from .intake import foes_listed, traps_in
from .module import RANKS, ROLES, SETS_OFF, START_FIGHT
from .sight import FIGHT, title_only

if TYPE_CHECKING:
    from . import llm

#: What a scene can be meant as. `none` is a page with nobody to oppose the
#: party, which is most of an adventure.
STANCES = ("fight", "talk", "avoid", "none")

#: When the party sleeps, against what happens on the page.
NIGHTS = ("before", "after", "no")

#: How hard the page says it is -> `module.DIFFICULTY`.
HARDNESS = {"easy": "easy", "normal": "standard", "hard": "hard"}

SIDES = ("foe", "ally", "victim", "bystander")

#: Bodies fielded for "too many to count". The budget clamps it, out loud.
HORDE = 12

#: **A verbatim literal**, like every prompt here: a reflow has flipped a
#: model's answer.
STANCE = """\
You help convert an old fantasy adventure to a different game. Decide what ONE encounter on the page is meant to be. Many are not battles.

First find the sentence that best shows how the author expects it to go. Look for: being outnumbered or told that fighting is hopeless; beings who would rather talk, bargain or be reasoned with; advice to run, hide, sneak or trick; or beings who attack on sight and can be beaten.

Then choose:
talk   they would sooner talk, or words can settle it, even if they fight when attacked
avoid  the page says or shows that a straight fight would be lost: far too many, far too strong, or told to flee or sneak
fight  a battle is likely and the heroes can win it
none   nobody on the page would oppose the heroes: background, advice, travel, a place, a trap, or only statistics

Reply with only JSON: {"quote": the sentence copied exactly from the page, "stance": "talk", "avoid", "fight" or "none"}"""  # noqa: E501

BEINGS = """\
You help convert an old fantasy adventure to a different game. Its combat numbers do not carry over, so describe the GIST of one encounter.

Reply with only JSON:
{"beings": [{"name": the page's own name for them, "count": how many, or 0 when too many to count, or -1 when there is one for each hero,
   "side": one of foe (would oppose the heroes here), ally (helps them or needs their help), victim (captive, dead or being harmed), bystander,
   "role": one of soldier (holds a line), brute (hits hard), skirmisher (mobile), artillery (attacks from range), controller (spells and tricks), lurker (hides and ambushes),
   "rank": one of minion (a nobody who falls in one hit), standard, elite (a leader or champion, worth two), solo (fights the whole party alone),
   "nature": the ONE word from THE WORD LIST that best says what sort of being it is,
   "theme": ONE more word from THE WORD LIST only if the page plainly shows it, else ""}],
 "danger": one of easy, standard, hard, deadly, overwhelming,
 "arrives_later": who joins and what brings them, or "",
 "goal": what the foes want,
 "special": terrain, hazards and tricks worth keeping, no numbers}

List every being present in THIS encounter, not elsewhere on the page. An ordinary person is human, unless the page says otherwise. Do not call anything undead or a construct unless it is. Use the old numbers only as clues to who is strong and who is weak; never copy them. Untrained workers and mobs are minions. Danger is for the whole encounter against four heroes: a few weak guards is easy."""  # noqa: E501

NOW = """\
You sort the pages of a fantasy adventure book for the person running it.

Answer which one this page mostly is:
now    it is run at the table from this page: it describes a place or a scene as it happens, says what the people or creatures here do when the heroes arrive, often with text to read aloud
about  it is told to the person running the game beforehand: what the chapter is about, the villain's plan, what happened before, a numbered list of what will happen, how a kind of creature behaves in general, or a roll of who lives somewhere

Reply with only JSON: {"clue": a few words copied from the page that show it, "page": "now" or "about"}"""  # noqa: E501

NIGHT = """\
You read one page of a fantasy adventure book. Decide whether the heroes get a night's sleep, or a day or more passes for them, in the story on this page.

before  it happens before the main events of this page: "the next night", "days later", "a full day's travel brings them", "while they are resting at the inn"
after   the page ends with it: they are offered beds, make camp, or stay the night
no      no such thing happens to the heroes. Also answer no when it is about other people, about how a place works at night, when something stops them before they can rest, or when only a few hours pass

Reply with only JSON: {"quote": the words copied exactly from the page that show it, or "" if none, "night": "before", "after" or "no"}"""  # noqa: E501

STARTS = """\
You help run a fantasy adventure where heroes may talk, sneak or fight. For each being on the page, decide who would START a fight with the heroes.

attacks  the page says they attack the heroes no matter what the heroes do, or unless the heroes stop them
if       they fight only if the heroes do something first: attack them, refuse, threaten, get caught sneaking, come too close, or get in their way. The page often says "if the PCs ..." or "if attacked". Also anyone standing guard, on duty or armed, when the page does not say they attack
no       they do not fight the heroes here: they talk, help, flee, hide, are captive, are busy with or fighting someone else, or are only mentioned

Reply with only JSON: {"beings": [{"name": the page's own name for them, "does": the words copied exactly from the page that show them attacking the heroes, or how else they treat them, "starts": "attacks", "if" or "no"}]}"""  # noqa: E501

PROVE = """\
You help run a fantasy adventure where heroes may talk, sneak or fight. Someone thinks the being named below attacks the heroes on this page. Check it against the page.

First say in a few words what makes the fight happen. Then choose:
starts    they come at the heroes themselves, even if the heroes have done nothing to them
provoked  it takes something the heroes do first: attacking, breaking in, sneaking, refusing, meddling, or joining a battle that is not theirs
others    they are attacking or fighting someone other than the heroes
none      the page does not have them attacking anyone: they are guarding, talking, held, willing to fight, or only described

Reply with only JSON: {"cause": a few words, "answer": "starts", "provoked", "others" or "none"}"""  # noqa: E501

STILL = """\
You help run a fantasy adventure. The heroes come to what this page describes. They stand still, keep their weapons away and say nothing. Using only the page, say what the being named below does to them.

attacks  the page has it come at the heroes and hurt them
leaves   the page has it get away, hide, or be gone before there is a fight
else     anything else: it talks, waits, guards, works, warns, takes or wants something, fights somebody who isn't a hero, or the page doesn't say

Reply with only JSON: {"quote": the words copied exactly from the page that show it, "answer": "attacks", "leaves" or "else"}"""  # noqa: E501

CLAIM = """\
You check one claim about a page of a fantasy adventure. The claim is that the being named below starts a fight with the heroes on this page.

yes   the page has it attack the heroes, though they did nothing to it
no    the heroes start it, by getting in its way, stopping it, attacking or refusing; or it gets away before there is a fight; or it attacks somebody else; or the page never has it attack

Reply with only JSON: {"quote": the words copied exactly from the page that settle it, "answer": "yes" or "no"}"""  # noqa: E501

INTENT = """\
You help run a fantasy adventure. Say what the being named below is up to when the heroes meet it on this page. Use only what the page says. Leave a field "" when the page does not say.

wants  what it is after, in one short plain phrase
doing  what the heroes see it doing when they meet it, in one short plain phrase
hides  anything it keeps from the heroes or lies about, else ""

Reply with only JSON: {"wants": "", "doing": "", "hides": ""}"""  # noqa: E501

TRIGGER = """\
You help run a fantasy adventure where heroes may talk, sneak or fight. Find what the heroes would have to do to make the being named below attack them.

Look for a sentence such as "if the PCs ...", "unless the PCs ...", "when they ...", or one that says what makes it angry or brings it down on them. Copy that sentence exactly. Then say the trigger as something a hero does, like "walk up to the gate" or "refuse to pay".

Being stopped, questioned or disarmed is not being attacked. If the page never says what sets it off, leave both "".

Reply with only JSON: {"quote": the sentence copied exactly from the page, or "", "trigger": what a hero does, or ""}"""  # noqa: E501

#: **Verbatim.** On 70 triggers of four books, judged by somebody who hadn't seen these
#: answers, it drops 28 of 44 wrong ones and 3 of 26 right ones. Asking whether a hero can
#: choose to do it, on top, lost four more right ones and dropped nothing much. #1870.
SETS = """\
You check one claim about a page of a fantasy adventure. The claim is that when the heroes do a certain thing, a certain being attacks them because of it.

First copy the sentence of the page that says what the being does when the heroes do that. Then answer.

yes  the sentence says the being attacks, fights or strikes the heroes when they do it
no   the being does something else: it runs, talks, helps, warns, follows, or arrests; or somebody else attacks; or the page never says

Reply with only JSON: {"quote": the sentence, copied exactly, or "", "answer": "yes" or "no"}"""  # noqa: E501

HARD = """\
You help run a fantasy adventure. Does the page SAY how hard this fight is meant to be for the heroes?

Only the author's own words about the odds count, such as "outmatched", "a tough fight" or "easily beaten". Old game numbers do not count, and neither does how frightening someone sounds.

easy    the page says the heroes should win it easily
hard    the page says the heroes may well lose, or are outmatched
normal  the page does not say

Reply with only JSON: {"quote": the author's words about the odds, copied exactly, or "", "hard": "easy", "normal" or "hard"}"""  # noqa: E501

#: Not told to the model: words every creature carries, or none is known by.
_PLAIN = frozenset({
    "tiny", "small", "medium", "large", "huge", "gargantuan", "magical",
    "male", "female", "one", "living", "blind", "mount", "natural"})


@lru_cache(maxsize=1)
def vocabulary(least: int = 8) -> tuple[str, ...]:
    """The kind words `cast_list` can match on, commonest first.

    Read off the database, so the model chooses among words that find
    something. A word a handful of creatures carry finds too little.
    """
    from combat_engine.db import game

    seen: Counter[str] = Counter()
    for (said,) in game().execute(
            "SELECT keywords FROM monster WHERE xp > 0"):
        seen.update({w.strip("() ").lower() for w in json.loads(said or "[]")})
    return tuple(w for w, n in seen.most_common()
                 if n >= least and w and " " not in w and w not in _PLAIN)


def _schemas(words: tuple[str, ...]) -> tuple[dict[str, Any], dict[str, Any]]:
    text = {"type": "string", "maxLength": 300}
    being = {
        "name": {"type": "string", "maxLength": 60},
        "count": {"type": "integer", "minimum": -1, "maximum": 999},
        "side": {"enum": list(SIDES)},
        "role": {"enum": list(ROLES)},
        "rank": {"enum": list(RANKS)},
        "nature": {"enum": list(words)},
        "theme": {"enum": ["", *words]},
    }
    reply = {
        "beings": {"type": "array", "maxItems": 8, "items": {
            "type": "object", "properties": being, "required": list(being)}},
        "danger": {"enum": ["easy", "standard", "hard", "deadly",
                            "overwhelming"]},
        "arrives_later": text, "goal": text, "special": text,
    }
    return (
        {"type": "object", "required": ["quote", "stance"], "properties": {
            "quote": text, "stance": {"enum": list(STANCES)}}},
        {"type": "object", "required": list(reply), "properties": reply},
    )


_WHEN = {"type": "object", "required": ["clue", "page"], "properties": {
    "clue": {"type": "string", "maxLength": 160},
    "page": {"enum": ["now", "about"]}}}
_SLEPT = {"type": "object", "required": ["quote", "night"], "properties": {
    "quote": {"type": "string", "maxLength": 200},
    "night": {"enum": list(NIGHTS)}}}


_WHO = {"type": "object", "required": ["beings"], "properties": {"beings": {
    "type": "array", "maxItems": 8, "items": {
        "type": "object", "required": ["name", "does", "starts"],
        "properties": {
            "name": {"type": "string", "maxLength": 60},
            "does": {"type": "string", "maxLength": 200},
            "starts": {"enum": ["attacks", "if", "no"]}}}}}}
_PROOF = {"type": "object", "required": ["cause", "answer"], "properties": {
    "cause": {"type": "string", "maxLength": 160},
    "answer": {"enum": ["starts", "provoked", "others", "none"]}}}
_STILL = {"type": "object", "required": ["quote", "answer"], "properties": {
    "quote": {"type": "string"}, "answer": {"enum": ["attacks", "leaves", "else"]}}}
_CLAIM = {"type": "object", "required": ["quote", "answer"], "properties": {
    "quote": {"type": "string"}, "answer": {"enum": ["yes", "no"]}}}
_ODDS = {"type": "object", "required": ["quote", "hard"], "properties": {
    "quote": {"type": "string", "maxLength": 200},
    "hard": {"enum": list(HARDNESS)}}}
_LINE = {"type": "string", "maxLength": 260}
_AIMS = {"type": "object", "required": ["wants", "doing", "hides"],
         "properties": {"wants": _LINE, "doing": _LINE, "hides": _LINE}}
_SET = {"type": "object", "required": ["quote", "answer"],
        "properties": {"quote": {"type": "string"},
                       "answer": {"type": "string", "enum": ["yes", "no"]}}}
_SPARK = {"type": "object", "required": ["quote", "trigger"],
          "properties": {"quote": _LINE, "trigger": _LINE}}

#: How many of the people on a page get lines to say. The rest only fight.
SPEAKERS = 3


@dataclass
class Gist:
    """One page's encounter. `foes` is ready for a scene's own field."""

    #: One of `STANCES`, or `"told"`: an attack this page only talks about.
    stance: str
    #: The page's own words for why, or `""` when it did not ground.
    quote: str = ""
    difficulty: str = ""
    #: Who attacks whatever the party does.
    foes: list[dict[str, Any]] = field(default_factory=list)
    #: Who fights only if the party makes them.
    wary: list[dict[str, Any]] = field(default_factory=list)
    #: The wary as people: `name`, `wants`, `doing`, and the `trigger` that
    #: sets them off, which is `""` unless the page's own words say it.
    people: list[dict[str, str]] = field(default_factory=list)
    later: str = ""
    goal: str = ""
    special: str = ""
    night: str = "no"
    #: The page's words for the night. A rest is a gift, so no words, no rest.
    slept: str = ""
    #: Who is in the fight is the page's own list, and not what the model made of it.
    listed: bool = False


def _foe(being: dict[str, Any], party: int, *,
         company: bool = False) -> dict[str, Any]:
    """One foe line, with the corrections the model needs.

    **A group is not elite.** It ranks trained soldiers that way whatever
    their number, and an elite costs double, so three riders came out as one.

    **Nor is anybody a solo in company.** A solo is built to face the whole
    party by itself; one with eight helpers was the fight nobody survived.

    **Two for each hero is a crowd, and a crowd is minions.** The hardest fight has no
    room for that many of anything else, so twenty came out as five. #1840.
    """
    count = int(being.get("count") or 0)
    count = party if count < 0 else count or HORDE
    rank = being["rank"]
    if count != 1 and rank in ("elite", "solo"):
        rank = "standard"
    elif company and rank == "solo":
        rank = "elite"
    if count >= 2 * party:
        rank = "minion"
    words = dict.fromkeys(w for w in (being["nature"], being["theme"]) if w)
    return {"count": count,
            "name": " ".join(being["name"].split()), "words": list(words),
            "role": being["role"], "rank": rank}


def reader(role: llm.Role,
           party: int = 4) -> Callable[[str, str], Gist | None]:
    """`(encounter, page text) -> Gist`, or `None` when no model answers.

    The role is the caller's to name: this was measured on a 14B and the
    default 7B was not tried. `party` is how many "one for each hero" means.
    """
    from . import llm
    from .ground import ground

    words = vocabulary()
    first, second = _schemas(words)

    def ask(system: str, title: str, body: str, schema: dict,
            what: str = "THE ENCOUNTER") -> dict:
        about = f"\n\n{what}: {title}" if title else ""
        return llm.structured(role, [
            {"role": "system", "content": system},
            {"role": "user", "content": f"THE PAGE:\n{body}{about}"},
        ], schema, tag="gist")

    def attacks(being: dict[str, Any], body: str) -> bool:
        """The page has them attack, and its sentence has no `if` in it."""
        return being["starts"] == "attacks" and not _only_if(
            being["does"], body) and ask(
            PROVE, being["name"], body, _PROOF,
            "THE BEING").get("answer") == "starts"

    def comes(name: str, body: str) -> bool:
        """Do they go for heroes who did nothing? Either question will do."""
        about = f"THE PAGE:\n{body}\n\nTHE BEING: {name}"
        return any(llm.structured(role, [
            {"role": "system", "content": which}, {"role": "user", "content": about},
        ], schema, tag="gist").get("answer") == want for which, schema, want in (
            (STILL, _STILL, "attacks"), (CLAIM, _CLAIM, "yes")))

    def trigger(name: str, body: str, *, plot: bool = False) -> str:
        """What sets them off. `plot` counts a line of the page's outline."""
        told = ask(TRIGGER, name, body, _SPARK, "THE BEING")
        hit = ground(told.get("quote", ""), body)
        if not hit or (not plot and _in_outline(body.find(hit[0]), body)):
            return ""
        if _is_rules(body.find(hit[0]), body):
            return ""
        return " ".join(told["trigger"].split()).rstrip(".")

    def person(name: str, body: str) -> dict[str, str]:
        # `hides` is asked for so that a secret has somewhere to go other
        # than `wants`. It is mostly invented, so it is not kept.
        aim = ask(INTENT, name, body, _AIMS, "THE BEING")
        spark = trigger(name, body)
        if spark and not _just_attacked(spark):
            told = ask(SETS, f"{name}\nTHE HEROES: {spark}", body, _SET, "THE BEING")
            if told["answer"] == "no" or not ground(told["quote"], body):
                spark = ""
        return {"name": name, "wants": aim["wants"].strip().rstrip("."),
                "doing": aim["doing"].strip().rstrip("."),
                "trigger": "" if _just_attacked(spark) else spark}

    def side(names: list[str], body: str,
             out: Gist) -> list[dict[str, Any]]:
        """These beings and nobody else on the page, as foe lines."""
        if not names:
            return []
        told = ask(f"{BEINGS}\n\nTHE WORD LIST: {', '.join(words)}",
                   f"the fight with {', '.join(names)}", body, second)
        out.later = out.later or told["arrives_later"]
        out.goal = out.goal or told["goal"]
        out.special = out.special or told["special"]
        wanted = [_stems(n) for n in names]
        them = [b for b in told.get("beings", ())
                if len(b["name"].strip()) > 1
                and any(_stems(b["name"]) & w for w in wanted)]
        return [_foe(b, party, company=len(them) > 1) for b in them]

    def enrolled(rows: list[dict[str, Any]], body: str, out: Gist) -> list[dict[str, Any]]:
        """Everybody on the page's list and nobody else, as many as it says.

        The model only tells what each one is. Asked who attacks, it split half of
        these fights in two, or left somebody out. #2553.
        """
        known = side([row["name"] for row in rows], body, out)
        foes = []
        for row in rows:
            mine = _stems(row["name"])
            like = min((f for f in known if _stems(f["name"]) & mine), default=None,
                       key=lambda f: len(_stems(f["name"]) ^ mine))
            foes.append(_foe({"name": row["name"], "nature": "", "theme": "", "role": "brute",
                              "rank": "standard", **(like or {}), "count": row["count"]},
                             party, company=len(rows) > 1) | (
                                 {"words": like["words"]} if like else {}))
        return foes

    def read(title: str, body: str) -> Gist | None:
        try:
            meant = ask(STANCE, title, body, first)
            if meant.get("stance") not in STANCES:
                return None
            shown = ground(meant["quote"], body)
            out = Gist(meant["stance"], shown[0] if shown else "")
            slept = ask(NIGHT, "", body, _SLEPT)
            said = ground(slept.get("quote", ""), body)
            if said and slept["night"] != "no":
                out.night, out.slept = slept["night"], said[0]
            # Fighting numbers for one or two: somebody is there, whatever else the page is for.
            missed = out.stance == "none" and 0 < len(_FIGURES.findall(body)) <= _TABLE
            if missed:
                out.stance = "talk"
            if out.stance == "none":
                return out
            if rows := foes_listed(body):
                out.listed = True
                them = enrolled(rows, body, out)
                if out.stance == "talk":
                    out.wary = them
                    out.people = [person(f["name"], body) for f in them[:SPEAKERS]]
                else:
                    out.foes = them
                odds = ask(HARD, "", body, _ODDS)
                out.difficulty = HARDNESS[
                    odds["hard"] if ground(odds.get("quote", ""), body) else "normal"]
                return out
            who = [b for b in ask(STARTS, "", body, _WHO).get("beings", ())
                   if b["starts"] != "no"]
            # **Both answers have to say so.** Two hundred who stop the party
            # and take its weapons read as attackers one by one; the page as
            # a whole reads as talk. Wrong this way round, the fight waits
            # behind a choice. Wrong the other way, the party dies.
            start = [
                b["name"] for b in who if attacks(b, body)
                # The page says what sets them off, and it is being attacked.
                and not _just_attacked(trigger(b["name"], body, plot=True))]
            if start and out.stance == "talk":
                # Somebody to talk with and a pack of wolves can share a page. #2353.
                dumb = [f["name"] for f in side(start, body, out)
                        if _SPEECHLESS & set(f["words"])]
                start = [n for n in start
                         if any(_stems(n) & _stems(d) for d in dumb)]
            # All of them or none: of guards and their captain only the captain is said to. #1871.
            if not any(comes(n, body) for n in start):
                start = []
            if start and ask(NOW, "", body, _WHEN).get("page") == "about":
                out.stance = "told"
                return out
            out.foes = side(start, body, out)
            out.wary = side(
                [b["name"] for b in who if b["name"] not in start], body, out)
            out.people = [person(f["name"], body)
                          for f in out.wary[:SPEAKERS]]
            if out.foes or out.wary:
                odds = ask(HARD, "", body, _ODDS)
                out.difficulty = HARDNESS[
                    odds["hard"] if ground(odds.get("quote", ""), body)
                    else "normal"]
            elif missed:
                out.stance = "none"
        except llm.NoModel:
            return None
        return out

    return read


#: What an older edition prints for somebody who may fight: "AC 5; ...; hp 17". The fourth
#: writes HP, and `foes_listed` reads its pages.
_FIGURES = re.compile(r"\bAC\b[^\n]{0,200}?\bhp\b|\bhp\b[^\n]{0,200}?\bAC\b")
#: More than this on a page is a table of everybody in the book.
_TABLE = 4


def _stems(name: str) -> set[str]:
    """The words of a name, near enough to match a plural to its singular."""
    return {re.sub(r"(?<=[^s])s$", "", re.sub(r"ies$", "y", re.sub(r"ves$", "f", w)))[:5]
            for w in re.findall(r"[a-z]{3,}", name.lower())
            if w not in ("the", "and")}


_NUMBERED = re.compile(r"(?m)^[ \t]*(\d{1,2})[.)][ \t]+\S")
#: The longest a step of a plot gets, in letters. The ten measured stay under.
_STEP = 500
_HEROES = re.compile(r"\b(PCs?|heroes|party|adventurers|characters)\b", re.I)


def _in_outline(at: int, page: str) -> bool:
    """Is this spot inside a numbered list of what the heroes will do?

    A chapter may open with its plot, one numbered line a step. That says
    what happens next, not what makes somebody attack. A map key or a set of
    directions is numbered too, and does not talk about the heroes, or goes
    on for long at each one. #1870.
    """
    runs: list[list[int]] = []
    for m in _NUMBERED.finditer(page):
        if int(m[1]) == 1:
            runs.append([m.start()])
        elif runs and int(m[1]) == len(runs[-1]) + 1:
            runs[-1].append(m.start())
    for run in runs:
        gap = re.compile(r"\n[ \t]*\n").search(page, run[-1])
        end = min(gap.start() if gap else len(page), run[-1] + _STEP)
        steps = [page[a:b] for a, b in
                 zip(run, [*run[1:], end], strict=True)]
        # Not the last: nobody can tell where that one stops.
        long = sum(len(s) > _STEP for s in steps[:-1]) * 2 >= len(run) - 1
        if (len(run) >= 4 and not long and run[0] <= at < end
                and sum(bool(_HEROES.search(s)) for s in steps) * 2 > len(run)):
            return True
    return False


_DICE = re.compile(r"\b\d*d\d+\b"
                   r"|[+\u2212-]\d+ (?:[\w-]+ ){0,2}(?:bonus|penalty)\b", re.I)


def _is_rules(at: int, page: str) -> bool:
    """Does the sentence at this spot roll dice or give a bonus?

    A page with a monster's numbers on it has an `if` in every power: *ends
    its move four squares away, deals 1d6 extra*. That is what the power
    does, not what makes anybody attack. #1870.
    """
    ends = [m.end() for m in re.finditer(r"[.!?:]\s+(?=[A-Z\"\u201c])|\n\s*\n", page)]
    start = max((e for e in ends if e <= at), default=0)
    stop = min((e for e in ends if e > at), default=len(page))
    return bool(_DICE.search(page[start:stop]))


def _just_attacked(trigger: str) -> bool:
    """Is this trigger nothing but the party attacking? That is a choice in
    every scene already."""
    return " or " not in trigger and "," not in trigger and bool(re.match(
        r"(to )?(attack|fight|strike|(initiate|start|begin) (a )?"
        r"(combat|fight|battle))", trigger.strip(), re.I))


def _only_if(quote: str, body: str) -> bool:
    """Is the page's own sentence for this an `if`?

    The model copies *"If he is attacked, he fights"* and answers that he
    attacks. Words it cannot find on the page prove nothing either way.
    """
    from .ground import ground

    hit = ground(quote, body)
    if not hit:
        return False
    at = body.find(hit[0])
    start = max(body.rfind(c, 0, at) for c in ".!?\n") + 1
    ends = [body.find(c, at + len(hit[0]) - 1) for c in ".!?\n"]
    end = min((e for e in ends if e > 0), default=len(body))
    return bool(re.search(r"\bif\b", body[start:end], re.I))


#: What nobody has a talk with, whatever the rest of its page is about.
_SPEECHLESS = frozenset({"beast", "swarm", "ooze", "plant"})

#: Doing this already, or waiting to. A page is mostly about its fight, so this
#: is what comes back for somebody who has not been provoked yet, and a DM told
#: it plays it. #1881.
_FIGHTING = re.compile(
    r"\b(?:attack|fight|charg|slaughter|strik|ambush|in wait|scrag|combat"
    r"|battle|engag|slam|captur)\w*", re.I)

#: What a page with no heading is called when the model is asked about it.
_UNNAMED = "the main encounter on this page"


def _title(scene: dict[str, Any], page: int, body: str) -> str:
    """What to call this page's encounter when asking about it."""
    if page == _pages(scene)[0]:
        return str(scene.get("name") or _UNNAMED)
    heads = re.findall(r"^#+\s+(.+?)\s*$", body, re.M)
    return heads[0] if heads else _UNNAMED


def _pages(scene: dict[str, Any]) -> range:
    lo, _, hi = str(scene.get("_pages", "0-0")).partition("-")
    return range(int(lo), int(hi or lo) + 1)


def chapters(outline: list[dict[str, Any]]) -> set[int]:
    """The first page of each chapter.

    A contents page lists them all too, so the last page a title is on wins.
    """
    return set({
        " ".join(h["title"].lower().split()): int(h["page"]) for h in outline
        if _CHAPTER.match(h["title"].strip())}.values())


def weave(raw: dict[str, Any], page_text: Callable[[int], str],
          read: Callable[[str, str], Gist | None],
          say: Callable[[str], None] = print,
          chapters: Container[int] = (),
          sight: Callable[[int, str], str | None] | None = None,
          ) -> dict[str, Any]:
    """The same adventure with every page's encounter put in.

    **An encounter on a later page of a scene becomes a scene after it.** A
    heading can run for seven pages and hold several, and asking once per
    scene found five fights in a whole book.

    **Whoever fights only if provoked gets a scene to talk in**, with a
    choice that starts the fight and another for whatever sets them off. That
    fight is off the road: nobody reaches it who did neither. They stand in
    the scene as people, because a DM told only the place played nobody.

    **Rests go in where they are owed.** A night where the page gives one and
    where a chapter starts (`chapters`, their first pages), but only if there
    may have been a fight since the last; and the usual five minutes between two
    fights with no night between them.

    **`sight` says what the players are told on arriving**, for every scene
    that does not say already. Without it the raw page is shown to them.

    `raw` is not changed. Fights it already had are asked about again rather
    than trusted, since they came from the reader this replaces.
    """
    scenes: list[dict[str, Any]] = []
    #: Fights behind a choice, by the scene that offers them.
    aside: dict[str, dict[str, Any]] = {}
    last: set[str] = set()
    listed: list[set[str]] = []
    over = 0
    #: A fight since the last night, and since the last rest of any kind.
    tired = winded = False
    rests = 0

    def rest(at: int, page: int, why: str, *, night: bool) -> int:
        """Put one in at `at`. How many went in."""
        nonlocal tired, winded, rests
        if not (tired if night else winded):
            return 0
        tired, winded = tired and not night, False
        rests += 1
        scenes.insert(at, {
            "id": f"gist-rest-{rests}", "kind": "rest", "extended": night,
            "name": "A Night's Sleep" if night else "Catching Breath",
            "_pages": f"{page}-{page}", "brief": why})
        say(f"p{page}: {'a night' if night else 'five minutes'} -- {why[:70]}")
        return 1

    def field_it(scene: dict[str, Any], page: int, title: str, got: Gist,
                 spot: int) -> None:
        nonlocal tired, winded, last, listed, over
        if got.listed or page == over:
            them = [_stems(f["name"]) for f in got.foes + got.wary]
            if all(any(a <= b or b <= a for b in listed) for a in them):
                # Its foes' numbers are overleaf, headed "3 Barn Rats" or not. #1821.
                say(f"p{page}: the fight before it again, not fielded twice")
                return
        if got.listed:
            listed, over = them, page + 1
        note = {"page": page, **asdict(got)}
        first = page == _pages(scene)[0]
        level = {"level": scene["level"]} if scene.get("level") else {}
        name = scene["name"] if title == _UNNAMED else title
        here = {"name": name, "_pages": f"{page}-{page}", **level,
                "brief": " ".join(page_text(page).split())[:1200]}
        # The page's own list has the traps too, and a scene with no fight takes none. #2554.
        armed = {"traps": traps} if (traps := traps_in(page_text(page))) else {}
        base = scene["id"] if first else f"{scene['id']}-p{page}"
        if got.wary:
            if got.foes:
                rest(spot, page, "The party stops to get its breath back.",
                     night=False)
            talk = scene
            if not first:
                talk = {"id": base, "kind": "roleplay", **here}
                scenes.append(talk)
            talk["_gist"] = [note]
            if got.people:
                talk["npcs"] = [{
                    "name": p["name"], "wants": p["wants"],
                    "looks": "" if _FIGHTING.search(p["doing"])
                    else p["doing"]} for p in got.people]
            aside[base] = {
                "id": f"{base}-if", "kind": "combat", **here,
                "foes": got.wary, **armed, "difficulty":
                    "deadly" if got.stance == "avoid" else got.difficulty}
            tired = winded = True
        names = {f["name"].lower() for f in got.foes}
        if not names:
            return
        if names <= last:
            # A page of statistics restates the fight before it. #1821.
            say(f"p{page}: the fight before it again, not fielded twice")
            return
        last = names
        fight = {"kind": "combat", "foes": got.foes, **armed,
                 "difficulty": got.difficulty, "_gist": [note]}
        if got.wary:
            scenes.append({"id": f"{base}-fight", **here, **fight})
        else:
            rest(spot, page, "The party stops to get its breath back.",
                 night=False)
            if first:
                scene |= fight
            else:
                scenes.append({"id": base, **here, **fight})
        tired = winded = True

    for old in raw["scenes"]:
        scene = {k: v for k, v in old.items()
                 if k not in ("foes", "difficulty", "exits")}
        scene["kind"] = "roleplay"
        # The DM's half. `convert.py --skeleton` leaves it for here.
        scene.setdefault("brief", " ".join(
            page_text(_pages(scene)[0]).split())[:1200])
        scenes.append(scene)
        for page in _pages(scene):
            #: Before the scene on its first page, after it on any other.
            spot = len(scenes) - (page == _pages(scene)[0])
            if page in chapters:
                spot += rest(spot, page, "One chapter ends and the party "
                             "rests before the next.", night=True)
            body = page_text(page)
            if not body.strip():
                continue
            title = _title(scene, page, body)
            got = read(title, body)
            if got is None:
                say(f"p{page}: no answer")
                continue
            say(f"p{page} {title[:40]!r}: {got.stance} {got.difficulty} "
                + ", ".join(f"{f['count']} {f['name']}" for f in got.foes)
                + (" | if provoked: " + ", ".join(
                    f"{f['count']} {f['name']}" for f in got.wary)
                   if got.wary else ""))
            if got.night == "before":
                spot += rest(spot, page, got.slept, night=True)
            if got.foes or got.wary:
                field_it(scene, page, title, got, spot)
            if got.night == "after":
                rest(len(scenes), page, got.slept, night=True)
    for here, after in pairwise(scenes):
        here["exits"] = [after["id"]]
    scenes[-1]["exits"] = []
    for scene in scenes:
        if (fight := aside.get(scene["id"])) is None:
            continue
        them = ", ".join(f["name"] for f in fight["foes"])
        fight["exits"] = list(scene["exits"])
        sparks = {p["trigger"]: p["name"]
                  for p in scene["_gist"][0]["people"] if p["trigger"]}
        scene["affordances"] = [
            {"id": START_FIGHT, "leads_to": fight["id"],
             "what": f"attack {them}, draw weapons, or start a fight",
             "win": f"the party attacks {them}"},
            *({"id": f"{SETS_OFF}{n}", "leads_to": fight["id"], "what": what,
               "win": f"that sets off {who}"}
              for n, (what, who) in enumerate(sparks.items(), 1)),
            *({"id": "move-on", "leads_to": on,
               "what": "leave them be, go around them, or carry on",
               "win": "the party goes on its way without a fight"}
              for on in scene["exits"])]
    scenes += aside.values()
    told: set[int] = set()
    for scene in scenes:
        if not sight or scene["kind"] == "rest" or scene.get("sets"):
            continue
        body = page_text(page := _pages(scene)[0])
        if page in told and scene["kind"] == "combat":
            # Reached by talking on this same page, which said it already.
            scene["sets"] = FIGHT
            continue
        told.add(page)
        scene["sets"] = (body.strip() and sight(page, body)) or title_only(scene)
    return {**raw, "scenes": scenes}
