"""A roleplay scene, played a beat at a time.

Before this a roleplay scene printed the module's text and advanced. Nobody
spoke and nothing was decided. #800.

## The loop

    situation     the scene's brief on the first beat, the last reaction after
      -> declare  every actor says what they say and what they try
      -> match    each intent -> one affordance, or "none"
      -> roll     `skills.check` on the scratch board, in the engine
      -> react    one call: what the people in the scene say back
      -> again, or out through an affordance that leads somewhere

**One intent each, then adjudicate**, which is Camille's shape and is also
the only affordable one: the local model generates about 18 tokens a second
and serves one request at a time, so a beat is paced by how many characters
the model plays. Characters still answer each other, because each beat is
given the last few.

## Who decides what

The division is the whole design, and it follows from what a 7B measurably
can and cannot do (#801):

| | |
|---|---|
| what a character says | the model. It is good at this. |
| which affordance that attempts | the model, **matching a closed list** |
| whether it succeeds | `skills.check`, in the engine, on real dice |
| what is true afterwards | the module's `win`/`lose` text |
| how an NPC reacts | the model, given only facts it was handed |
| when the scene ends | the module -- `leads_to`, or `max_beats` |

The model never rolls, never decides a DC, never states a fact it was not
given, and cannot name an affordance that does not exist -- the enum is the
guarantee, the same one `dm.py` uses for scene exits.

## It runs with no model at all

`Director(scripted=True)` answers every call from canned text. That is what
`check.py` uses, and it is not a toy: the loop, the matching bookkeeping, the
`once` rule, the rolls and the ending are all the same code. Only the words
differ, which is the part no instrument can judge anyway.
"""

from __future__ import annotations

import collections
import json
import math
import re
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from combat_engine.dc import dc as dc_for
from combat_engine.engine.skills import CheckResult

from . import heard, llm, meant, onrecord, tabletalk, whosays
from .graph import Fact
from .module import SETS_OFF, START_FIGHT, Affordance, Scene
from .table import Table

#: How many beats of history a prompt carries. Enough that a character can
#: answer what was just said to them, few enough that a long scene does not
#: grow the prompt without bound -- the context is 8k and the scene brief,
#: the cast and the affordances are already in it.
RECALL = 3

#: Words carrying no position, so two people disagreeing about the same thing
#: are not called restaters for sharing them. Deliberately short: the length
#: filter in `position` already drops most of them, and a long list would be
#: this file deciding what an argument is made of.
_FILLER = frozenset((
    "that", "this", "they", "them", "then", "than", "with", "what", "when",
    "will", "would", "have", "want", "wont", "your", "youre", "their",
    "there", "theyre", "about", "into", "from", "here", "were", "well",
    "just", "only", "cant", "dont", "isnt", "arent", "been", "being",
    "said", "says", "tell", "told", "like", "really", "think",
))

#: How much of an actor's own earlier wording has to come back before it reads
#: as a restatement rather than a new argument.
#:
#: **Measured on hand-written pairs rather than on live play, and that is the
#: honest limit of it.** Twelve pairs, all in `drivers.py vignette`:
#:
#: ```
#: four restatements, same position reworded      0.333  0.500  0.667  0.714
#: four new arguments, subject changed            0.000  0.000  0.000  0.000
#: four new arguments ON THE SAME SUBJECT         0.077  0.083  0.111  0.200
#: ```
#:
#: The third row is the one that set the number. An argument that changes the
#: subject scores nothing and would separate at any threshold; one that
#: stays on the subject and reuses its nouns reaches **0.20**, against a
#: lowest restatement of **0.333**. So the gap is real and it is narrow --
#: 0.13 wide -- and 0.30 sits inside it nearer the restatements, because a
#: missed stall costs a nudge and a false one costs a scene ending early.
#:
#: What is **not** measured is how often a live model restates, because no
#: companion intent is on disk anywhere: `logs/*.jsonl` carries the player's
#: own typed lines and the DM's paragraphs and nothing any companion
#: declared. So this measure is known to separate the distinction the page
#: names, and its live firing rate is unknown. #976.
RESTATE = 0.30

#: Consecutive beats of **both** sides restating before the scene concludes.
#:
#: Two, because the page makes restating a nudge first and a stop second:
#: *"If this stalemate happens, nudge the proceedings along by suggesting a
#: new argument [...] If the players remain dug in, move to the next stage."*
#: So one stalled beat buys a nudge and the second ends the scene -- at one
#: the nudge could never be read, and the issue proposing this as the stop
#: condition outright had the printed order the other way round.
DUG_IN = 2


def position(intent: Intent) -> frozenset[str]:
    """The content words of what one actor said and did.

    A set rather than a sequence, because a restatement is *"the same
    position"* and not the same sentence -- the page's own example has a
    player making one point three ways. `story/CLAUDE.md` already measured
    verbatim repetition at essentially zero across the DM's replies, so a
    phrase match would never fire.
    """
    words = re.findall(r"[a-z]+", f"{intent.speech} {intent.doing}".lower())
    return frozenset(w for w in words if len(w) > 3 and w not in _FILLER)


def restated(now: Intent, earlier: Iterable[Intent]) -> float:
    """How much of this actor's own earlier wording is back, 0.0 to 1.0.

    Jaccard against **each** earlier line separately and the largest taken,
    not against the pooled history: pooling makes a long scene look
    repetitive by itself, since the union keeps growing while one line stays
    the same length.
    """
    mine = position(now)
    if not mine:
        return 0.0
    best = 0.0
    for was in earlier:
        theirs = position(was)
        if not theirs:
            continue
        best = max(best, len(mine & theirs) / len(mine | theirs))
    return best


def restating(playing: Playing, intents: list[Intent]) -> set[int]:
    """Which slots are repeating themselves rather than arguing. #976.

    *"You can tell that players have dug in their heels when proponents of
    each side begin to restate their positions."* Each actor is compared
    against **their own** earlier lines in this scene only -- agreeing with
    somebody is not restating, and two characters on one side are expected
    to sound alike.
    """
    out: set[int] = set()
    for intent in intents:
        earlier = [
            was for beat in playing.beats for was in beat.intents
            if was.slot == intent.slot
        ]
        if earlier and restated(intent, earlier) >= RESTATE:
            out.add(intent.slot)
    return out


@dataclass(frozen=True)
class Actor:
    """Somebody taking a turn in the scene."""

    slot: int
    name: str
    cls: str
    #: `"human"` or `"ai"`. The only difference between the two playstyles.
    control: str = "ai"
    voice: str = ""
    wants: str = ""
    #: The skills this character is trained in, lowercased, as `Sheet.skills`
    #: holds them. **Structured, where `sheet` below is prose**: `joins` asks
    #: whether a scene's open affordances need something this character is
    #: good at, and that is a set intersection rather than a sentence.
    skills: tuple[str, ...] = ()
    #: What this character's sheet says about them, as a sentence, already
    #: prefixed with its own newline -- or `""`.
    #:
    #: **Empty leaves `_COMPANION` byte-identical to the prompt that was
    #: measured**, which is why the newline lives in the value rather than in
    #: the literal. A party with no sheet context gets exactly the prompt it
    #: got before `#1772`, and a reflow of word-for-word identical text has
    #: flipped this model 5 times of 5, invisibly in a diff.
    #:
    #: **Rendered by the caller, not here.** `run.actors_for` owns it because
    #: it is the only place holding both the `Sheet` and the `Persona`, and
    #: because resolving a race ref to a printed word needs the localisation
    #: -- which `beat.py` has no business reaching for.
    #:
    #: **No level, and no other number.** `story/CLAUDE.md`: no arithmetic
    #: reaches a prompt, because a number in a prompt is a number the model
    #: quotes back. Level is the most quotable figure on a sheet, so trained
    #: skills, race and temperament go in and everything countable stays out.
    sheet: str = ""
    #: What a player may call them: a name, a class, an ancestry. #2373.
    calls: tuple[str, ...] = ()

    @property
    def played(self) -> bool:
        return self.control == "ai"


@dataclass(frozen=True)
class Intent:
    """What one actor declared."""

    slot: int
    name: str
    speech: str = ""
    doing: str = ""
    #: True for a companion the model plays. **The DM treats the two
    #: differently**: a companion's intent is raw material it writes into
    #: prose, because the player never saw it; the person's own typed line is
    #: already on their screen and must come back untouched.
    #:
    #: **Last, not third.** Added in the middle, it silently took the
    #: `speech` argument of every positional `Intent(slot, name, speech,
    #: doing)` in the tree -- including the three in `affordance_match`,
    #: the driver that holds a live model to 3 of 3. Nothing went red;
    #: `ty` named it.
    played: bool = False
    #: What a companion is out to do, to go after "Fiora wants to". Empty when it is
    #: nothing to announce. #2355.
    wants: str = ""
    #: What a player's line asks, in the third person. A question
    #: that names nobody reads as typed. Empty when it asks nothing. #1917.
    asks: str = ""
    #: The note that answers it, from `Director.answering`. Empty when nobody
    #: here knows, and then the DM is told that.
    answer: str = ""
    #: Why there is no `answer`: `later`, `unknown` or `invent`. See
    #: `Director.settle`. Never the held-back text itself.
    unsaid: str = ""
    #: Who or what the question was about, for a put-off.
    about: str = ""
    #: The question as `asks` first had it. `settle` clears `asks` when nobody
    #: here can answer, and the reply still has to be found again later.
    wondered: str = ""
    #: The note `answer` was built on, before what was said about it earlier.
    note: str = ""
    #: What the person asked said back, and who that was. Written first, and
    #: shown word for word.
    says: str = ""
    answered_by: str = ""
    #: What they wonder while they look at something: for the DM, and nobody there. #2638.
    looks: str = ""
    #: Whom the words are for, put in front of them by `heard.read_line`. The player
    #: did not type it there and does not read it there.
    to: str = ""

    def __str__(self) -> str:
        said = f'"{self.speech}"' if self.speech else ""
        does = f"({self.doing})" if self.doing else ""
        return f"{self.name}: {' '.join(x for x in (said, does) if x)}".strip()

    @property
    def shown(self) -> str:
        """The same for the player to read, without the name they did not type."""
        return str(replace(self, speech=self.speech.removeprefix(f"{self.to}, "))
                   if self.to else self)


#: How close a check was, as a word rather than a number. The DMG names the
#: failure this exists to fix -- *"You know you've fallen into this trap when
#: the table chatter is: 'That's 26 against AC,' 'You hit, now roll damage,'
#: '31 points'"* -- and prescribes using the numbers as narration material
#: instead: *"If 26 is barely a hit [...] say: 'You swing wildly, and the
#: [r1] brings his shield up just a second too late.'"*
#:
#: **A closed set, like every other model input here.** The DM is given the
#: manner and never the arithmetic: a margin is not a truth claim, so this is
#: the one thing about a roll the model may colour. The fact itself stays the
#: module's. #943.
MARGINS = ("barely", "clearly", "nowhere near")

#: Within this many either way is "barely". Three is a quarter of a d20's
#: spread and the width of a single ability modifier, so it is the band where
#: a reader would accept "only just" -- wider and a comfortable success reads
#: as a near miss.
CLOSE = 3


#: The margin as **prose rather than a token**, which is the whole of
#: `#1806`'s fix. `MARGINS` stays as the derived vocabulary -- it is what
#: `margin()` computes and what any reader of a ruling should get -- and
#: this is only how it reaches a prompt.
#:
#: Measured first: the bracketed form was printed verbatim, re-bracketed,
#: in 1 of the 19 prompts that carried one. `story/CLAUDE.md` says a secret
#: is withheld from a prompt and never forbidden in one, and withholding is
#: not available here because the margin is narration material the dice
#: already produced. So the third option: make it unquotable by making it
#: already quotable harmlessly. A model that prints *"and it was a close
#: thing"* has written a sentence; one that prints `[barely]` has leaked a
#: field.
MARGIN_SAID = {
    "barely": "Show how nearly it went the other way",
    "clearly": "Show how easily it came",
    "nowhere near": "Show how far off it was",
}


#: Over what the rolls settled, for whoever writes the reply. #943.
FOUND_OUT = """\
THE PARTY HAS JUST FOUND THIS OUT, and has been told it in plain words. Do not
tell it again. The last clause of each line is how narrowly it went: let what
you write look like that.
"""


#: After "It works" or "It fails", where the deed itself is told. #943.
NARROWLY = {
    (True, "barely"): ", but only just",
    (True, "clearly"): ", and easily",
    (False, "barely"): ", but only by a little",
    (False, "nowhere near"): ", by a long way",
}
#: The same for a reply about the place, which reads out what it is told of the dice.
NOW_TRUE = """\
THE ONE THING THAT IS DIFFERENT NOW. The player has been told it in plain words, so do not
tell it again:
"""


def _now_true(rulings: Iterable[Ruling]) -> list[str]:
    """What the rolls settled, and how narrowly, in words."""
    return [f"{r.fact.rstrip('.')}. {MARGIN_SAID[margin(r.roll.total, r.dc)]}."
            if r.rolled and r.roll is not None and r.dc else r.fact
            for r in rulings if r.fact and not r.exit]


def _one_detail(playing: Playing) -> list[str]:
    """The scene's next spare detail, once each, after the opening. #936."""
    spare = next((d for d in playing.scene.details
                  if playing.beats and f"detail:{d}" not in playing.spent), "")
    if not spare:
        return []
    playing.spent.add(f"detail:{spare}")
    return ["ONE DETAIL to work in, if it fits -- it will not be "
            f"offered again:\n{spare}"]


def margin(total: int, dc: int) -> str:
    """How close this check came, as one of `MARGINS`.

    Derived rather than asked of the model, which is the whole discipline:
    the engine already produced the numbers and a word computed from them
    cannot be wrong in the way a model's guess can.
    """
    gap = total - dc
    if abs(gap) <= CLOSE:
        return "barely"
    return "clearly" if gap > 0 else "nowhere near"


#: How a fight went, as one phrase from a closed set. The combat half of
#: #943, and the same discipline as `MARGINS` one definition up: derived
#: from what the engine already produced, handed to the DM as narration
#: material, and never a number.
#:
#: A story fight printed `Won in 4 rounds` and sent the blow-by-blow to a
#: transcript file nobody reads during play -- *"there is a whole encounter
#: of this material and none of it is narrated"*.
FIGHTS = ("a rout", "hard-won", "a near thing", "a defeat")


def aftermath(won: bool, bloodied: int, down: int) -> str:
    """How the fight went, as one of `FIGHTS`.

    **Read off two printed states and nothing else.** *Bloodied* is the
    game's own word for half hit points and *down* is nought or less, so
    neither is a threshold invented here -- which was the alternative, and
    a round count would have been one: "short" has no printed definition.

    Ordered worst-first among the wins, because the worst thing that
    happened to the party is what a narrator leads with.
    """
    if not won:
        return "a defeat"
    if down:
        return "a near thing"
    if bloodied:
        return "hard-won"
    return "a rout"


@dataclass(frozen=True)
class Ruling:
    """What the engine made of one intent."""

    slot: int
    name: str
    #: An affordance id, or `"none"` when the intent simply happens.
    affordance: str = "none"
    skill: str = ""
    dc: int = 0
    roll: CheckResult | None = None
    won: bool = False
    #: The module's own `win` or `lose` text. The only fact the DM may state
    #: about this ruling.
    fact: str = ""
    #: The whole party rolled, so there is an outcome and no one die to show for it.
    together: bool = False

    @property
    def rolled(self) -> bool:
        return self.together or self.roll is not None

    #: This ruling ended the scene, so its fact is narration rather than
    #: something anybody in the room said or did. #807.
    exit: bool = False

    def __str__(self) -> str:
        if self.affordance == "none":
            return f"  {self.name}: no roll"
        if not self.rolled:
            return f"  {self.name}: {self.affordance}"
        mark = "+" if self.won else "-"
        if self.roll is None:
            return f"  {mark} {self.name}: {self.affordance} [{self.skill}, all together]"
        return (
            f"  {mark} {self.name}: {self.affordance} "
            f"[{self.skill} d20={self.roll.natural} "
            f"total={self.roll.total} vs {self.dc}]"
        )


@dataclass(frozen=True)
class Recalled:
    """A fact somebody in the party simply knew, and who knew it.

    **Who matters more than whether.** Five characters rolling at level 1
    pass an easy check 100% of the time and a moderate one 97-100%, so the
    band does not decide availability -- it decides whose mouth the fact
    comes out of, and that is what shapes the prose. The player's own
    recall is told to them directly; a companion's is something the
    companion says.
    """

    fact: str
    skill: str
    dc: int
    #: Every character who passed, in party order. Empty means nobody did
    #: and the fact is not in the scene.
    knew: list[tuple[int, str]] = field(default_factory=list)
    #: True when one of the knowers is the person at the keyboard.
    mine: bool = False


@dataclass
class Beat:
    """One exchange."""

    n: int
    situation: str
    intents: list[Intent] = field(default_factory=list)
    rulings: list[Ruling] = field(default_factory=list)
    reaction: str = ""
    #: What was already on record about the things the party named, and
    #: how well the speaker would know each. Handed to the DM so an
    #: invention agrees with what came before.
    standing: list[Standing] = field(default_factory=list)
    #: What the party already knew, rolled when the scene opened. Only the
    #: first beat of a scene has any.
    recalled: list[Recalled] = field(default_factory=list)
    #: Which companions were asked to come in this beat. Empty is normal and
    #: is the common case -- see `Director.joins`.
    joined: list[int] = field(default_factory=list)
    #: Set when an affordance ended the scene; the id it leads to.
    leads_to: str = ""
    #: The closing line, when the affordance that ended the scene had one.
    #: Printed as narration. **Not given to the DM** -- see `Ruling.exit`.
    exit_line: str = ""


@dataclass
class Playing:
    """A roleplay scene in progress."""

    scene: Scene
    #: What can be attempted, when it is **not** the scene's own
    #: affordances. Empty for every roleplay scene, which is why nothing
    #: moves for them. #932 sets it to a challenge's skills, so
    #: `Director.match` turns a declared intent into one of those instead.
    #:
    #: A field rather than a subclass because `one_beat` is handed a
    #: `Playing` and nothing else, and the matcher asks it what is open.
    options: tuple[Affordance, ...] = ()
    beats: list[Beat] = field(default_factory=list)
    #: Affordance ids already taken, for the `once` rule.
    spent: set[str] = field(default_factory=set)
    #: What happened just before this scene, for the DM to narrate from.
    #: Carries the last fight's `aftermath` into the conversation after it,
    #: which is the only reader the combat half of #943 has -- a derived
    #: phrase nothing reads is the same as no phrase.
    carried: str = ""
    #: Where a skill challenge stands, as prose, rebuilt after every check.
    #: Empty for every other kind of scene, and the block below renders
    #: byte-identical when it is -- which is this module's rule for adding
    #: a slot to a measured prompt. `challenge.standing` builds it; nothing
    #: here knows what a tally is.
    standing_now: str = ""
    #: Facts the party has learnt, which later beats may refer back to.
    learnt: list[str] = field(default_factory=list)
    #: What the adventure's pages say, built by `scripts/ingest.py`. Read
    #: only: the DM may invent past it and must not contradict it.
    canon: Any = None
    #: Whether the party has got far enough for somebody to say a fact.
    #: `None` holds nothing back, which is a graph nobody has sorted. #1915.
    may_say: Callable[[Any], bool] | None = None
    #: What this table has established, including what the DM made up.
    #: Written to during play and saved with the campaign.
    told: Any = None
    #: What the last reply made up, being sorted while the player types, and
    #: how many such lines were kept so far. See `keep_made_up`. #1919.
    keeping: llm.Later | None = None
    kept: int = 0
    #: Subjects whose new details were lost because the sorting call failed.
    unsorted: list[str] = field(default_factory=list)
    #: Lore facts already rolled for, so a `once` row is not re-rolled on
    #: a second visit. Carried in from the campaign, not reset per scene.
    asked: set[str] = field(default_factory=set)
    #: What the code has asked somebody by itself, once a scene. #2639.
    asides: list[str] = field(default_factory=list)
    #: Slots with something of their own to try this beat, so nobody counts
    #: them as free to help. Set before the first roll. #1931.
    trying: set[int] = field(default_factory=set)
    #: Affordance ids actually **won**. `spent` is not the same thing -- it
    #: includes failures, and a failed Perception does not reveal anybody.
    found: set[str] = field(default_factory=set)
    leads_to: str = ""
    #: Asked of a player's own line: may the party rest? `""` when it is not
    #: about that. `resting` is what the DM is told this beat, by slot. #1981.
    rests: Callable[[str], str] | None = None
    resting: dict[int, str] = field(default_factory=dict)
    #: Who has come in since the scene began. See `Npc.comes`.
    came: set[str] = field(default_factory=set)
    #: What the party is, by name: "a deva invoker". The DM is told, so that it
    #: does not call one of them by another's trade.
    party: dict[str, str] = field(default_factory=dict)
    #: Whose names the party has been given. `None` where nobody keeps count. #2353.
    met: set[str] | None = None
    #: What a companion would try next, by slot, and what can give nothing more. Set
    #: by a challenge, where a wasted try costs the party. #2363.
    way: Callable[[int], Affordance | None] | None = None
    shut: Callable[[str], bool] | None = None
    taking: dict[int, Affordance] = field(default_factory=dict)
    #: What a player's own line comes to in a challenge, or why it can do nothing. Then
    #: `tells` says so and they are asked again, before anybody rolls. #2365.
    takes: Takes | None = None
    tells: Callable[[Intent, str], None] | None = None
    #: Says what could be tried if that is what a line asks. It is free. #2363.
    hints: Callable[[Intent], bool] | None = None
    #: Hears what everybody is about to try, before the first roll. #2652.
    tried: Callable[[list[Intent]], None] | None = None
    #: Shown the exchange once whoever was spoken to has answered, while what a friend
    #: adds is still being written. #2654.
    answered: Callable[[Beat], None] | None = None
    #: Tries nobody listed that the DM allows, by id.
    allowed_too: dict[str, Affordance] = field(default_factory=dict)
    #: A companion the player asked, and the words they were asked with. Theirs is the
    #: check this beat, and nobody else's. #2373.
    asked_to: dict[int, str] = field(default_factory=dict)

    def cast(self) -> tuple:
        """Who is in the scene as far as anybody can tell.

        An NPC with `unseen` set is not here until that affordance is won.
        **Not "here but keep quiet about them"** -- withheld from the prompt
        entirely, which is the call `Npc.hides` already makes for a fact and
        this file keeps re-learning: a name in a cast list is an invitation
        to write them a line, and no instruction above it outweighs that.
        """
        return tuple(
            n for n in self.scene.npcs
            if (not n.unseen or n.unseen in self.found)
            and (not n.comes or n.name in self.came)
        )

    def strangers(self) -> list[str]:
        """Who here has a name that the party has not been given. #2353.

        Not "the guard": a scene that calls somebody that has no name to give. Nor
        somebody who hides who they are, or whom the scene's own text has named.
        """
        if self.met is None or "*" in self.met:
            return []
        out = []
        for n in self.cast():
            first = n.name.split()[0]
            text = f"{self.scene.brief} {self.scene.seen}"
            if n.name in self.met or not n.name[0].isupper() or re.search(
                    rf"\b(?:[Tt]he|[Aa]n?) {re.escape(first.lower())}\b", text) or re.search(
                    rf"\b{re.escape(first)}\b", self.scene.sets) or any(
                    re.search(r"\b(?:name|who (?:he|she|they) (?:is|are)|really)\b", h)
                    for h in n.hides):
                continue
            out.append(n.name)
        return out

    def next_in(self) -> Any:
        """Who joins now that the talk is under way, one at a time. #2354."""
        return next((n for n in self.scene.npcs if n.comes and n.name not in self.came
                     and (not n.unseen or n.unseen in self.found)), None)

    #: Consecutive beats in which **both** sides of a vignette's conflict had
    #: somebody restating. Only ever written for a vignette scene, so the
    #: other five kinds end exactly where they ended before. #976.
    #:
    #: **The write in `one_beat` is the guard that matters, not the read
    #: below**, and a plant said so: removing `scene.vignette is not None`
    #: from `over` stayed green, because nothing writes `stalled` for a
    #: scene with no vignette so it is 0 for ever. The read is
    #: belt-and-braces and cannot be reddened today; it is kept because a
    #: future writer of this field should not have to find the read.
    stalled: int = 0
    #: How many beats the **player** asked for past the scene's own
    #: `max_beats`. 0 for every headless run, which is what keeps
    #: `check.py`'s suite terminating and every recorded campaign byte for
    #: byte what it was.
    #:
    #: Recorded rather than only printed, for the reason this component
    #: keeps re-learning: the board does not outlive the fight and a
    #: `Playing` does not outlive the scene, so an effect nothing records
    #: cannot be asserted on. #1765.
    extended: int = 0

    @property
    def allowed(self) -> int:
        """How many beats this scene may run, including any the player bought.

        `extended` is 0 everywhere but an interactive run, so this is
        `scene.max_beats` for every headless path and every recorded
        campaign. It is a property rather than two reads because `over` and
        `out_of_beats` must agree about the bound -- if `over` ended the
        scene on a number `out_of_beats` had not reached, the loop would
        ask the player for more beats and then stop anyway, which is the
        first thing this change got wrong.
        """
        return self.scene.max_beats + self.extended

    @property
    def out_of_beats(self) -> bool:
        """Is the ONLY thing ending this scene that it ran out of beats?

        The question `play_scene` has to ask before offering a player more:
        a scene that reached a transition, or a vignette whose sides are
        dug in, has **resolved**, and offering to extend that would reopen a
        scene the fiction has closed. Running out of beats is the one ending
        that is the engine's arithmetic rather than the scene's own answer.
        """
        if self.leads_to:
            return False
        if self.scene.vignette is not None and self.stalled >= DUG_IN:
            return False
        return len(self.beats) >= self.allowed

    @property
    def over(self) -> bool:
        if self.scene.vignette is not None and self.stalled >= DUG_IN:
            # *"If the players remain dug in, move to the next stage."* The
            # scene concludes; `run._vignette` reads the goals to say how.
            return True
        return bool(self.leads_to) or len(self.beats) >= self.allowed

    def open_affordances(self) -> list[Affordance]:
        return [
            a for a in (self.options or self.scene.affordances)
            if not (a.once and a.id in self.spent)
        ]

    def affordance(self, wanted: str) -> Affordance | None:
        """One by id, honouring `options`. `"none"` means nothing.

        `Scene.affordance` reads the scene's own list and is right for a
        roleplay scene. A challenge's attemptables are its **skills**, which
        live on the challenge and not on `scene.affordances`, so the lookup
        has to ask the same place the matcher was offered. #932.
        """
        if self.options:
            return next((a for a in self.options if a.id == wanted),
                        self.allowed_too.get(wanted))
        return self.scene.affordance(wanted)

    def recent(self, me: str = "") -> str:
        """The last few beats, for a prompt. `me` is not shown themselves.

        **A character is not shown its own past turn, nor the DM narrating
        it.** `#1805`: asked what she does, a companion was handed her own
        previous line and the DM's third-person narration of it -- *"She
        whispers, 'Dalmir,'"* -- and returned `{"speech": "Kestra
        whispers, "}`, copying the narration's grammar into her own mouth.
        It compounds across turns: `'Dalmir'`, then `'Kestra whispers,'`,
        then `'Kestra whispers, her voice low and thoughtful.'`

        `story/CLAUDE.md` already names the mechanism, for the DM's side of
        the same loop: *"A companion's intent came out of the model that is
        about to answer it, so resolving it feeds the model its own output
        back as a thing to be consistent with. That is a loop, not
        consistency."* The rule was applied to what the DM mines and not to
        what a companion is shown.

        **Measured before and after** by `beats.given`'s input counts, which
        exist for this: `history_malformed` and `narrated_self`.

        A sentence is dropped rather than edited, and sentences split on
        **punctuation** -- which is reliable where splitting prose on
        conjunctions is not. 48% of this engine's facts split into
        unjudgeable fragments on `and`, measured, so the same mistake is
        not made here.

        `recent()` with no argument is byte-identical to what it was, so a
        caller that does not name anybody gets the prompt that was
        measured.
        """
        out: list[str] = []
        for beat in self.beats[-RECALL:]:
            out += [f"  {i.name} (your companion) said: {i}"
                    for i in beat.intents if not me or i.name != me]
            if beat.reaction:
                said = (_without(beat.reaction, me) if me
                        else beat.reaction)
                if said:
                    out.append(f"  They answered: {said}")
        return "\n".join(out)


def _without(said: str, who: str) -> str:
    """`said` with every sentence naming `who` taken out.

    **Dropped, not reworded.** Rewriting a sentence out of the third
    person would be this layer inventing prose, and what it narrates is
    already on the player's screen. A reply that was *entirely* about this
    character comes back empty, and the caller omits the line rather than
    printing an empty heading -- which is the honest answer: there is
    nothing in it they did not already do.
    """
    if not who:
        return said
    parts = re.split(r"(?<=[.!?])\s+", said)
    kept: list[str] = []
    dropping = False
    for part in parts:
        named = re.search(rf"\b{re.escape(who)}\b", part)
        # **A pronoun continuation goes with the sentence it continues.**
        # The first draft matched the NAME only, and so kept the exact
        # sentence this exists to remove: *"She whispers, 'Dalmir,' her
        # voice barely above a murmur."* -- which names nobody. Once a
        # sentence about this character is dropped, the following ones
        # carry on about them in the third person until somebody else is
        # named, so the drop carries on with them.
        pronoun = re.match(r"\s*(He|She|They|His|Her|Their)\b", part)
        # **Subject position, not anywhere in the sentence.** The first
        # version searched the whole sentence and so kept *"She whispers,
        # 'Dalmir,' her voice barely above a murmur"* -- because it
        # mentions Dalmir. He is what she SAYS; she is who it is about.
        other = re.match(r"\s*(?!He\b|She\b|They\b|His\b|Her\b|Their\b)"
                         r"[A-Z][a-z]{2,}", part)
        if named:
            dropping = True
            continue
        if dropping and pronoun and not other:
            continue
        dropping = False
        kept.append(part)
    return " ".join(kept).strip()


#: `(actor, situation) -> (speech, doing)`, and `True` after them if the line is the
#: player's own try whoever it names. #2373.
AskHuman = Callable[
    [Actor, str], tuple[str, str] | tuple[str, str, bool] | tuple[str, str, bool, str]]
#: `(intent, matched id) -> (what they try, "")`, or `(None, why it is no use)`.
Takes = Callable[["Intent", str], tuple["Affordance | None", str]]
#: How often one line is sent back in an exchange. After that it is only talk.
SENT_BACK = 3


# -- prompts ----------------------------------------------------------------
#
# Kept here rather than in `llm.py` so the model layer stays a transport and
# every word the model is given is in the file that explains why.

#: **"You are a player character being spoken TO" is doing real work here**,
#: and so is where the ask sits. The first draft framed the character and
#: then ended the prompt with the DM's last line; the model continued *that*
#: voice, and a cleric answered as the friar in 2 of 3 samples -- once
#: offering the party a map on the friar's behalf. Naming who said what, and
#: ending with "X, what do you say and do?", took it to 4 of 4 in character.
_COMPANION = """\
You are {name}, a {cls} and a member of the adventuring party. {voice}
Right now you want: {wants}{sheet}

You are a PLAYER CHARACTER being spoken TO. You are not any of the other \
people in this scene.

Never speak or act for anyone but {name}. Never repeat a line somebody else \
just said. Do not decide whether anything you try works -- that is not yours \
to say.

Work with what is actually in the scene. Do not introduce an object, a \
person or a place that has not been mentioned to you. Reach for what is \
there.\
"""

_MATCH = """\
Match each declared intent to the one thing it attempts, or to "none".

"none" is the right answer for talking, asking a question, agreeing, \
refusing, looking at something in plain view, or anything with no real \
uncertainty. Most intents are "none". Do not stretch an intent to fit \
something it is not.\
"""

#: **The first draft parroted.** Told to "write what the people in the scene
#: say and do in response to the party" and then handed the party's lines, a
#: 7B reprinted them and added a line of its own. Saying whose replies it
#: writes -- and forbidding a party line outright -- fixed it in one go: the
#: friar answers, uses a fact he was given, and the party's words appear
#: nowhere.
#: **Measured, n=10 per arm, `qwen2.5:7b` at 0.6, judged by a model held to
#: a positive and a negative control first.** Two facts per reply; `echo`
#: counts a note coming back word for word, `covered` a judge saying it got
#: across however worded:
#:
#:     old   echo 20/20   covered 20/20
#:     v2    echo  1/20   covered 14/20     <- this prompt
#:     v3    echo  5/20   covered 16/20
#:
#: `old` is not a DM. It is a copier: 10 of 10 samples came back *character
#: for character identical*, because restating a list needs no model at all.
#: That is what the live chapter-1 session read like -- three bullet facts
#: with blank lines between them, under the heading "DM:".
#:
#: Neither replacement dominates, so this is a choice and not an
#: improvement: v3 buys two more facts for a five-fold echo relapse. The
#: echo is the worse fault, so v2. **The 6 facts in 20 that v2 drops are a
#: real cost and are #809** -- they stay in `playing.learnt` and in the
#: campaign log, so nothing is lost from the record, but a player does not
#: hear them. v3 is the evidence that more prompt words trade one fault for
#: the other rather than fixing either; the answer there is structural.
#:
#: Word overlap cannot score coverage here, and the first version of this
#: probe used it and reported a collapse that was not there -- the arms
#: differ precisely in how much they re-word, so overlap is biased against
#: the one under test. A judge answers it; a judge with controls answers it
#: honestly.
#: How well somebody might know a subject. Three options of the same kind,
#: ordered, so the DM can be handed a register rather than a boolean.
KNOWING = ("well", "vaguely", "not at all")

#: **Both failure modes named, because naming one caused the other.** The
#: first version ended *""not at all" is a common and correct answer. Do
#: not stretch to make somebody knowledgeable."* -- written to stop a
#: tavern cook explaining a distant city's politics, and it duly made a
#: gate sergeant ignorant of who runs her own keep. Measured on twelve
#: obvious cases, six each way: **11/12 then, 12/12 now**, and balanced
#: 6/6 on both sides rather than solving one pole by giving up the other.
_WHO_ANSWERS = """\
Say who answers the party. One person, almost always.

The person spoken to answers. If nobody was spoken to, the person whose
business it is answers. The others are present and busy and do not need a
line; a servant who poured wine last time does not have to pour it again.

Answer "everyone" only when the party addressed the room, or when
something has happened that all of them would react to at once.\
"""


_WOULD_KNOW = """\
Say how well this person would know about the subject.

Judge it from who they are and what they do. Somebody knows their own
trade, their own town and their own faith well. They know a distant city's
business, another profession's craft, or a scholar's speciality not at all.

Both mistakes are real. Do not make somebody an expert in everything, and
do not make them ignorant of their own life.\
"""


_RECORD = """\
You keep the record of a story, and somebody has said a new line.

First copy the line of the record that is about the same thing as the new
line: the same person's job, the same place's direction, the same family, the
same death. If no line of the record is about the same thing, write "none".

Then compare them.
- "says the same": the new line repeats that line in other words
- "cannot both be true": if the record is right, the new line is wrong
- "nothing in the record about it": the new line is about something the record leaves out"""

#: In the order `_RECORD` gives them. Only the last is kept.
_COMPARED = ("says the same", "cannot both be true",
             "nothing in the record about it")


_TURN_TO = """\
You decide who the next moment belongs to.

Most of the time a scene is carried by one or two people and the rest are \
listening. Answer "nobody" when nothing has happened that the others would \
react to -- that is the common case and it is not a failure. Name one \
person when the moment is theirs: somebody addressed them, or it touches \
what they want, or their skill is the thing the situation needs. Answer \
"everyone" only when the whole party is being asked something or the \
situation has changed for all of them.

Do not spread turns around to be fair. You are not taking turns.\
"""


#: An order to be told something is a question too.
_TELL = re.compile(
    r"(?:tell (?:me|us)|say(?: plainly)?|explain)\s+"
    r"(?=(?:who|what|which|where|when|why|how|about|everything)\b)",
    re.I)
#: "Oda, who ..." -- who the question is put to.
_TO = re.compile(r"([A-Z][\w'\u2019-]*(?: [A-Z][\w'\u2019-]*)*),\s+(?=\w)")
_PARTY = "the party"
_THIRD = {
    "you": "they", "your": "their", "yours": "theirs", "yourself": "themself",
    "i": _PARTY, "we": _PARTY, "me": _PARTY, "us": _PARTY,
    "my": "the party's", "our": "the party's", "am": "is",
}


#: How many earlier questions a new one is compared with.
RECALLED = 6

#: What the DM is handed when the same thing is asked again.
SAID_BEFORE = """\
{note}
  They have already answered this once, and they keep to what they said: {said}"""


#: How many lines of the book a made-up answer is checked against.
NEAREST = 10
_COMMON = frozenset((
    "the", "and", "are", "was", "were", "his", "her", "him", "she", "they",
    "them", "their", "for", "with", "that", "this", "you", "your", "our",
    "does", "did", "how", "what", "who", "where", "when", "why", "which",
    "will", "would", "could", "can", "have", "has", "had", "been", "there",
    "here", "from", "not", "but", "one", "into", "about"))


def nearest(text: str, record: list[str]) -> list[str]:
    """The lines of a record that share the rarest words with `text`."""
    def words(s: str) -> set[str]:
        return {w[:6] for w in re.findall(r"[a-z]{3,}", s.lower())
                if w not in _COMMON}
    lines = list(dict.fromkeys(record))
    held = [words(x) for x in lines]
    seen = collections.Counter(w for h in held for w in h)
    want = words(text)
    scored = [(sum(math.log((1 + len(lines)) / seen[w]) for w in want & h), -n)
              for n, h in enumerate(held)]
    return [lines[-n] for s, n in sorted(scored, reverse=True)[:NEAREST] if s]


#: Says something about somebody, a number, a way or a death without a word of the record.
_CLAIMS = re.compile(
    r"\b(?:he|she|they|him|her|them|his|their|we|our|two|three|four|five|six|seven|eight|nine"
    r"|ten|dozen|no|not|never|nobody|none|\w+n['\u2019]t|north|south|east|west|dead|alive|died)\b",
    re.I)


def _could_clash(line: str, record: list[str]) -> bool:
    """Whether a sentence is worth holding against the record. #2666.

    Each one asked about is most of a second that the player waits. "Nothing to see
    here." has nothing to go wrong. Of 32 clashes the model catches in 48, none is left
    out by this, and a third of what was asked in play is.
    """
    return len(re.findall(r"[A-Za-z'\u2019]+", line)) > 3 and bool(
        nearest(line, record) or _CLAIMS.search(line))


def sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:] + (
        "" if text.rstrip("\"\u201d')")[-1:] in ".!?" else ".")


_QUESTION = re.compile(
    r"(?:is|are|was|were|do|does|did|has|have|can|could|will|would|how|why|what|who|where"
    r"|when|which)\b", re.IGNORECASE)


def deed(what: str) -> str:
    """The first thing an affordance's words say somebody does, `""` if they only ask."""
    return next((part for one in what.split(";") if (part := one.strip())
                 and not _QUESTION.match(part)), "")


def touched(actor: Actor, playing: Playing) -> bool:
    """Whether the last exchange was about this companion in person. #2654.

    Somebody spoke to them or of them by name, or of their class or ancestry, or they
    knew something. **Not twice running**: the answer to a friend names the friend.
    """
    if not playing.beats:
        return False
    last = playing.beats[-1]
    if any(i.slot == actor.slot for i in last.intents):
        return False
    if any(name == actor.name for r in last.recalled for _, name in r.knew):
        return True
    said = "\n".join(x for x in last.reaction.splitlines()
                     if not x.strip().startswith(actor.name))
    aloud = " ".join(re.findall(r'["\u201c]([^"\u201d]*)["\u201d]', said))

    def has(words: Iterable[str], text: str) -> bool:
        return any(re.search(rf"\b{re.escape(w)}s?\b", text, re.I) for w in words)

    own = {w for w in actor.name.split() if w[0].isupper()}
    # Nearly everybody a party meets says "human" of somebody else.
    kind = {w for w in actor.calls if w not in own and w.lower() != "human"}
    return has(own, said) or has(kind, aloud)


def _put_to(playing: Playing, intent: Intent) -> bool:
    """Whether what a companion says is put to somebody there. #2654."""
    return "?" in intent.speech or any(
        re.search(rf"\b{re.escape(w)}\b", intent.speech)
        for n in playing.cast() for w in n.name.split() if w[0].isupper())


def _besides(playing: Playing, beat: Beat) -> list[str]:
    """What was tried and known in an exchange somebody answered in."""
    typed = {i.slot for i in beat.intents if not i.played}
    out = []
    for r in beat.rulings:
        if not r.fact or r.exit:
            continue
        chosen = playing.affordance(r.affordance)
        tried = deed(chosen.what) if chosen else ""
        if tried and r.slot not in typed:
            out.append(f"{r.name} tries to {tried}.")
        out.append(sentence(r.fact))
    return out


def _unspoken(text: str) -> str:
    """Without stage directions between asterisks."""
    return " ".join(re.sub(r"\*[^*]*\*", " ", text).split())


#: A person the page says will not speak.
_MUTE = re.compile(r"\bhe says nothing\b|\b(?:she|it) says nothing\b"
                   r"|\bthey say nothing\b|\bwill not (?:speak|be drawn)\b"
                   r"|\bcannot speak\b", re.I)
SILENT = "{who} does not answer."
#: Said by the code when the model twice would not say what the note says.
TELLS = "{who} tells you this: {note}"


def _from_page(who: str, note: str, asks: str) -> str:
    """The note's own words, no more of it than answers.

    A page's note can be a paragraph with stage directions. What somebody says
    aloud in it, or tells in the first person, is said; the rest is told.
    """
    note = _LABEL.sub("", note)
    aloud = " ".join(re.findall(r'["\u201c]([^"\u201d]{20,})["\u201d]?', note))
    lines = [x.strip() for x in re.findall(r"[^.!?]+[.!?]*", aloud or note)
             if len(x.split()) > 2] or [note]
    best = nearest(asks, lines)[:2] or lines[:2]
    said = " ".join(x for x in lines if x in best)
    mine = aloud or re.search(r"\b(?:I|my|me)\b", said)
    return said if mine else TELLS.format(who=whosays.begins(who), note=said)


_WHOSE = """\
An adventure book lists what a person can tell the heroes. In a note, "his" or "her" can mean \
the person telling it, or somebody else.
First write out who the marked word stands for, in a few words. Then choose."""
_HE_OR_SHE = re.compile(r"\b(?:he|she|him|his|her|hers|himself|herself)\b", re.I)
#: "Him", and the "her" that isn't followed by what is hers, or may not be: "let her send".
_TO_THEM = re.compile(
    r"\bhim\b|\bher\b(?!\s+[a-z])|\bher\s+(?:a|an|the|in|to|on|at|for|from|with|and|or|as|by|of"
    r"|off|out|up|when|while|before|after|if|because|until|here|there|about|into)\b"
    r"|\b(?:let|made?|makes?|g[ia]ves?|offer(?:s|ed)?|paid|pays?|told|tells?|sent|sends?|ask(?:s|ed)?"
    r"|show(?:s|ed)?|sold|sells?|ow(?:es?|ed)|brought|brings?|promised?|promises|left|leaves?)"
    r"\s+her\b", re.I)
#: Asks whether they did it, which `Director.own` files under what happened.
_DID_THEY = re.compile(r"\byour (?:own )?(?:doing|idea|work|plan|fault)\b"
                       r"|\b(?:did|was it|were) you\b", re.I)
_BE = {"is": "am", "was": "was", "has": "have", "does": "do"}


def _drags_them_in(says: str, note: str) -> bool:
    """Is a fact with nothing about the players in it told as if it were?

    "The lord of the keep" was told as "You are the lord of the keep". #2199.
    """
    them = r"\b(?:you|your|yours|yourself)\b"
    return bool(re.search(them, says, re.I)) and not re.search(
        rf"{them}|\b(?:they|them|their|theirs|the party)\b", note, re.I)


def _as_me(says: str) -> str:
    """A note about the speaker, "the attack was his", in their own mouth.

    `""` where a verb would have to be guessed at.
    """
    out = re.sub(r"\b(?:he|she) (is|has|does)\b", lambda m: f"I {_BE[m[1]]}",
                 says, flags=re.I)
    if re.search(r"\b(?:he|she) (?:\w+ly )?(?!was\b|always\b)\w+s\b", out, re.I):
        return ""
    out = re.sub(r"\b(?:his|hers)\b(?=\s*(?:[,.;:!?]|$|and\b|but\b))", "mine", out,
                 flags=re.I)
    for old, new in ((r"he|she", "I"), (r"himself|herself", "myself"),
                     (r"his", "my"), (r"him", "me"),
                     (r"her(?=\s+[a-z])", "my"), (r"her", "me")):
        out = re.sub(rf"\b(?:{old})\b", new, out, flags=re.I)
    return out[:1].upper() + out[1:]


#: Another many a "they" could be: "wait for the guards until they please".
_OTHERS = re.compile(
    r"\b(?!(?:his|its|this|is|was|has|as|always|unless|pass|across)\b)\w+s\b"
    r"|\b(?:people|folk|men|women|children|watch|patrol|both|others?|and)\b", re.I)


def _to_you(note: str) -> str:
    """A note with "the party" as "you", and the "they" that can only be them. #2668.

    Not every one: "the party should know they are coming" is about somebody else.
    """
    note = re.sub(r"(\bthe party and \w+) them\b", r"\1 you", note, flags=re.I)
    note = re.sub(
        r"(\bthe party\b)([^.;]*?)\bthey(?= (?:wish|like|want|please|choose|care|need)\b)",
        lambda m: m[0] if _OTHERS.search(m[2]) else f"{m[1]}{m[2]}you", note, flags=re.I)
    return re.sub(r"\b(?:the|The) party\b", "you", note)


def _by_name(who: str, says: str) -> str:
    """"Tam has had it for years," said by Tam, as "I have had it". #2641.

    As it was where a verb would have to be guessed at, or somebody else is in it.
    """
    name = rf"^(?:{re.escape(who)}|{re.escape(who.split()[0])}) "
    if _HE_OR_SHE.search(says) or not re.match(name, says):
        return says
    says = re.sub(rf"{name}(?=(?:is|has|does)\b)", "He ", says)
    return _as_me(re.sub(rf"{name}(\w+[^aeious])s\b", r"I \1", says)) or says


def _gives_away(note: str, hides: list[str]) -> bool:
    """Does a note say most of what somebody here is hiding?"""
    def words(s: str) -> set[str]:
        return {w[:6] for w in re.findall(r"[a-z]{3,}", s.lower())
                if w not in _COMMON}
    held = words(note)
    return any(len(words(h) & held) >= max(3, 0.6 * len(words(h)))
               for h in hides)


def has_told(said: str, note: str) -> bool:
    """Has this note been told, going by the words that matter?"""
    return _gives_away(said, [note])


def printed(playing: Playing) -> tuple[list[str], list[str]]:
    """The book's lines: what may be said by now, and what may not."""
    open_: list[str] = []
    shut: list[str] = []
    # What somebody here is up to is theirs to keep, whoever may read the page by now.
    here = [n.name.split()[0] for n in playing.scene.npcs if n.name[:1].isupper()]
    theirs = re.compile(rf"\b(?:{'|'.join(map(re.escape, here)) or '(?!)'})\b")
    for e in playing.canon.entities.values() if playing.canon else ():
        for f in e.facts:
            line = " ".join(f"{e.name}: {f.text}".split())
            said = tabletalk.told(f.text)
            ok = said and (playing.may_say is None or playing.may_say(f)) and not (
                theirs.search(line) and whosays.schemes(f.text))
            (open_ if ok else shut).append(line)
    return open_, shut


def settled(playing: Playing) -> list[str]:
    """What this party's own story has established, a line each. #1934.

    A line is kept as it was said, "He keeps bees", under the name it is about. Read
    back by itself it has to say who.
    """
    here = {n.name for n in playing.scene.npcs}
    out = []
    for e in playing.told.entities.values() if playing.told else ():
        for f in e.facts if e.name not in here else ():
            if f.source == "page":
                continue
            text = re.sub(r"^(?:He|She|It)\b(?!')", e.name, f.text)
            text = " ".join(re.sub(r"^(?:His|Her|Its)\b", f"{e.name}'s", text).split())
            line = _on_record(replace(f, text=text))
            out.append(line if text.startswith(e.name) else f"{e.name}: {line}")
    return out


def _bare(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _same(one: str, two: str) -> bool:
    """The same question, give or take a word?"""
    a, b = set(_bare(one)), set(_bare(two))
    return bool(a) and len(a & b) / len(a | b) >= 0.8


def _to_the_word(one: str, two: str) -> bool:
    a, b = (re.findall(r"[a-z0-9']+", x.lower()) for x in (one, two))
    return bool(a) and a == b


def _new_names(says: str, known: str) -> list[str]:
    """Names in an answer that nothing on record has."""
    # "Yes, Master" names nobody.
    # "The King's Road" on the page has the King in it.
    seen = {w.removesuffix("'s") for w in _bare(known.replace("\u2019", "'"))}
    seen |= {*_bare(known), "master", "mistress", "sir", "madam", "lord",
            "lady", "father", "sister", "brother", "friend", "friends"}
    return [w for w in re.findall(r"(?<=[a-z,;] )[A-Z][a-z]{2,}", says)
            if w.lower() not in seen]


#: "Enjoy the night" and "in the days of old" give no length.
_TIME = re.compile(
    r"\b(?<!the )(?:minute|hour|day|night|week|fortnight|month|moon|season|year|decade|"
    r"centur(?:y|ie)|generation)s?\b", re.I)


def _times(says: str, known: str) -> list[str]:
    """Lengths of time in an answer that nothing on record gives."""
    seen = {w.lower().rstrip("s") for w in _TIME.findall(known)}
    return [w for w in _TIME.findall(says) if w.lower().rstrip("s") not in seen]


_WHOLE = re.compile(r"\b(?:every|everyone|everybody|all|none|never|always|"
                    r"nobody|no one)\b", re.I)


def _stretched(says: str, known: str) -> bool:
    """"Every last one", where the note says "most"."""
    # "As always", "that is all" and "there is none" claim nothing about all.
    says = re.sub(r"\bas always\b|\bthat(?: i|')s all\b|\bthere(?: i|')s none\b",
                  "", says, flags=re.I)
    # "Every errand" on the page is "all of it" in the answer.
    none = {"none", "never", "nobody", "no one"}

    def sides(text: str) -> set[bool]:
        return {w.lower() in none for w in _WHOLE.findall(text)}
    return bool(sides(says) - sides(known))


#: A sentence about whoever says it or whoever hears it.
_OWN_LINE = re.compile(r"\b(?:I|my|me|you|your|we|our|us|let's)\b", re.I)

#: A note written about the speaker or the party, so it cannot be said as it
#: stands.
_ABOUT_THEM = re.compile(r"\b(?:he|she|his|her|they|them|their|theirs|the party)\b", re.I)


def spoken(reply: str) -> str:
    """The words said aloud in a reply, or `""`."""
    return " ".join(" ".join(re.findall(
        r'["\u201c]([^"\u201d]+)["\u201d]?', reply)).split())


def not_the_players(reply: str, names: list[str]) -> str:
    """The DM's reply without lines it wrote for a player's character.

    Whole sentences go, and only ones that **open** with the character
    speaking or acting: "Sten nods." and "Sten: ..." but not "Sten, sit
    down", which is somebody talking to them. Nothing is reworded. If that
    would leave nothing, the reply is kept.
    """
    # Speech that ends its own sentence ends the part: `"Go." Sten nods.`
    parts = re.findall(
        r'["\u201c][^"\u201d]*[.!?]["\u201d]\s+(?=[A-Z])'
        r'|(?:[^.!?"\u201c\n]'
        r'|["\u201c][^"\u201d]*["\u201d](?<![.!?]["\u201d](?=\s+[A-Z])))+[.!?]*\s*'
        r'|\s+|.', reply)
    who = "|".join(re.escape(n) for n in names if n)
    if not who:
        return reply
    acts = re.compile(rf"\s*(?:{who})(?:\s*:|\s+[a-z]"
                      rf"|,[^,.!?\"]*,\s+[a-z]+(?:s|ed)\b)")
    # A line straight after belongs to them too, unless it says who spoke.
    line = re.compile(r'\s*["\u201c][^"\u201d]*["\u201d]'
                      r"\s*(?:(?:he|she|they)\b.*)?[.!?]*\s*$", re.S)
    kept: list[str] = []
    cut = False
    for part in parts:
        if not part.strip():
            kept.append(part)
            continue
        cut = bool(acts.match(part) or (cut and (
            line.match(part) or re.match(r"(?:He|She|They)\s+[a-z]", part))))
        if not cut:
            kept.append(part)
    return "".join(kept).strip() or reply


def reported(speech: str) -> str:
    """What a player's line asks, turned round to the third person. #1917.

    `""` when it asks nothing. **By rule, and a model was tried**: a 7B
    handed the line straight back, and made questions out of plain
    statements.
    """
    said: list[str] = []
    to = ""
    for part in re.findall(r"[^.?!]+[.?!]*", speech):
        line = part.strip()
        if named := _TO.match(line):
            to, line = named[1], line[named.end():]
        told = _TELL.match(line)
        if told:
            line = line[told.end():]
        elif not line.endswith("?"):
            continue
        line = re.sub(
            r"\b(?:you|your|yours|yourself|I|we|me|us|my|our|am)\b",
            lambda m: _THIRD[m[0].lower()], line.rstrip(" .?!,"), flags=re.I)
        first, _, rest = line.partition(" ")
        said.append(" ".join(x for x in (first.lower(), rest) if x)
                    if first.lower() in _OPENERS else line)
    if not said:
        return ""
    return "; ".join(said) + (f" (put to {to})" if to else "")


#: A player's own line asking to stop. Read by rule, so it works with no model.
_ASKS_NIGHT = re.compile(
    r"\b(?:make|set up|pitch|strike up) camp\b|\b(?:long|extended) rest\b"
    r"|\b(?:rest|sleep|camp|bed down|stop)\b[^.?!]{0,20}\b(?:for the night(?! \w)|"
    r"until (?:morning|dawn|tomorrow))\b|\bspend the night\b"
    r"|\b(?:we|let's|let us)(?: \w+){0,3} sleep\b", re.I)
_ASKS_REST = re.compile(
    r"\bshort rest\b|\b(?:we|let's|let us|party|I|I'd)(?: \w+){0,4}(?<! the) (?:rest|take "
    r"(?:a|five|ten) (?:breather|minutes)|catch (?:our|my) breath)\b"
    r"|\btake (?:a|some) rest\b", re.I)
#: What makes a clause something other than asking: a refusal, a condition, or
#: talk of somebody else's rest.
_NOT_ASKED = re.compile(
    r"\b(?:not|never|no|don't|won't|can't|cannot|rest of|did|you|if|when|"
    r"before|after|while|until we)\b", re.I)
_CLAUSE = re.compile(r"[,.?!;:]+|\s-+\s|\b(?:but|so|then)\b", re.I)


def asks_to_rest(line: str) -> str:
    """`"night"`, `"short"`, or `""` if this is not somebody asking to stop.

    Judged a clause at a time: "we can't go on like this, let's rest" refuses
    one thing and asks for another.
    """
    asks = [part for part in _CLAUSE.split(line.replace("\u2019", "'"))
            if not _NOT_ASKED.search(part)]
    return ("night" if any(map(_ASKS_NIGHT.search, asks))
            else "short" if any(map(_ASKS_REST.search, asks)) else "")


def _not_resting(speech: str) -> str:
    """What else they said. Asking to rest is answered by the DM, not looked up."""
    return "".join(part for part in re.findall(r"[^.?!]+[.?!]*", speech)
                   if not asks_to_rest(part))


_OPENERS = frozenset((
    "who", "whose", "what", "which", "where", "when", "why", "how", "is",
    "are", "was", "were", "has", "have", "had", "do", "does", "did", "can",
    "could", "will", "would", "should", "may", "might", "the", "their",
    "anything", "anyone", "any", "about", "everything"))

#: What the DM is told to do with a question it holds the answer to. #1917.
#:
#: **Asking it not to invent did not work**: told to say "I do not know" when
#: the notes were silent, a 7B said so and then invented a leader anyway. So
#: `Director.answering` settles which it is first, and the DM is handed one.
KNOWN = """\
  {name} wants to know: {asks}.
  Whoever here would know tells them this, in their own voice, and stops
  there: {note}"""

#: The book answers it on a page the party has not reached. **The DM is not
#: told the question**, only what it was about: told the question and told not
#: to answer, a 7B answered it anyway, and described a man the book describes
#: otherwise. It is not the person not knowing, either -- told that, people
#: denied knowing the way to their own hall.
LATER = """\
  {name} has asked a question about {about}, and the person asked will not
  answer it yet. They {dodge}. They say nothing else
  about {about}."""

#: Said whenever somebody asked something. It used to reach the DM only with
#: `[ATTEMPTED ONLY]`, which a question does not carry, and without it the
#: DM wrote the player's question out as a line for their character.
NOT_YOURS = """\
For THE PLAYER, do not write what their character does or says at all, and do
not repeat the question: they typed it and it is on their screen. Start with
the person who answers."""

#: How somebody puts a question off. Picked in code, one a beat, because a
#: list of them in the prompt comes back as the answer.
DODGES = (
    "ask {name} why they want to know that, and wait for a reason",
    "say they will not talk about it here, and what would change their mind",
    "say what they want from {name} first, before they answer",
    "admit there is an answer, and that it worries them to give it",
)

_PICK = """\
Somebody asked a question. You are given numbered notes. Which note says the
answer?

Pick a note only if a person who read nothing but that note could answer the
question. A note that only mentions the same name does not answer it. If no
note answers it, pick none."""

_ANSWER = """\
You are a person in a story, and somebody has just asked you a question. Say
your answer out loud.

Answer the question itself, first. One or two short sentences, in your own
voice. Say only what comes out of your mouth: no actions, no names of speakers.

If you are given THE ANSWER, tell them that. If you are not, answer from who
you are and what you know. A small thing about your own life or habits you may
make up. If it is a fact about somebody else, or a place, or what happened, and
nothing you know says it, say plainly that you do not know."""

_RETELL = """\
You are a person in a story. Tell somebody THE FACT out loud, in your own
voice, in one short sentence. If it is about you, say "I". If it calls the
people you are talking to "they", say "you". Add nothing to it and leave out
nothing that matters. Say only what comes out of your mouth: no
actions, no names of speakers."""

_UNSURE = """\
You are a person in a story, and somebody has asked you something you do not
know. Tell them you do not know, in your own voice, in one or two short
sentences. Do not guess and do not tell them anything about it. Say only what
comes out of your mouth: no actions, no names of speakers."""

_PARTLY = """\
You are a person in a story, and somebody has asked you something. You do not
know the answer, but you know something near it. In your own voice, say that
you are not sure, then tell them WHAT YOU CAN TELL THEM. One or two short
sentences. If it is about you, say "I". Do not guess and add nothing. Say only
what comes out of your mouth: no actions, no names of speakers."""

#: Nobody wrote an answer, and it is a small thing. Camille on #830: made-up things are
#: wanted, and "MUST be consistent with the rest of the story". #2639.
_SMALL = """\
You are a person in a story, and somebody has asked you about something small.
Nobody has written down what you say, so make it up: a small, plain, everyday
answer that fits who you are and THE PLACE. One or two short sentences, in your
own voice. Answer the question itself, first.

Bring in no names, no numbers, no secrets, no danger, no treasure, no way in or
out, and nothing about who is in charge or what anybody has done or means to
do. Say only what comes out of your mouth: no actions, no names of speakers."""

#: A player looks at something and wonders. A verbatim literal. #2638.
_SEES = """\
You tell a player what their hero sees, hears or feels when they look closely at
something. Write one or two short sentences in "happens", to the player, as
"you". Answer what they wonder about, first.

If THE PLACE or ALSO TRUE THERE says it, tell them that. If not, make up
something small and plain that fits: how worn a thing is, a mark, a colour, a
smell, a sound, the look on a face. Say it as it is, and do not say what it
means.

Bring in no names, no numbers, no secrets, no hidden things, no danger, no
treasure and no way in or out. Nobody speaks, and nothing changes. Do not name
anybody in the party, and do not write what they say, think or feel."""

_KIND = """\
Somebody asks a person a question. Which kind of question is it?
- "small talk": food and drink, the weather, clothes, pets, daily work, habits,
  sleep, smells and sounds, what they like, their own family and feelings, what
  they call a thing, how a thing feels or tastes
- "it matters": who somebody is, who leads, where somebody or something is, how
  many there are, what happened or will happen, plans, danger, treasure, magic,
  a way in or out, a price, help or leave to do something"""
_KINDS = ("small talk", "it matters")

#: What a small answer may not bring in, unless it is there already.
_BIG = re.compile(
    r"\b(?:passage|tunnel|secrets?|hidden|trap|treasure|gold|silver|price|coins?|magic\w*|"
    r"ritual|curse\w*|leader|chief|boss|master|king|queen|lord|lady|captain|guards?|"
    r"patrol|map|way (?:in|out|through|past)|kill\w*|murder\w*|dead|died|dies|attack\w*|"
    r"army|war|plans?|prisoners?|captives?|stole\w*|spy|spies|enem(?:y|ies)|\d+|three|four|"
    r"five|six|seven|eight|nine|ten|dozens?|hundreds?|thousands?)\b", re.I)

#: Nor a look: it would be followed, and it leads nowhere. #2638.
_CLUE = re.compile(
    r"\b(?:(?:foot|hoof|paw|boot)?(?:prints?|steps)|footfalls?|tracks?|trails?|traces?|claw\w*|"
    r"blood\w*|stains?|cry|cries|scream\w*|howl\w*|growl\w*|moan\w*|sobs?|sobbing|chant\w*|"
    r"wail\w*|weep\w*|shriek\w*|groan\w*|indent\w*|notch\w*|"
    r"locks?|locked|mechanisms?|levers?|doors?|doorways?|hatch|writing|written|letters?|runes?|"
    r"symbols?|sigils?|carv\w+|engrav\w+|inscri\w+|voices?|whisper\w*|laugh\w*|figures?|"
    r"shadows?|somebody|someone|suddenly|leading|heading|recent(?:ly)?|fresh)\b", re.I)

#: Where the page has a crowd, or the noise of one, these are no news. #2721.
_CROWD = re.compile(
    r"\b(?:crowd\w*|busy|bustl\w*|noisy|noise from|alehouse|tavern|taproom|inn|market\w*|stalls?|"
    r"bazaar|festival|customers|patrons|townsfolk|villagers|drinkers|revel\w*)\b", re.I)
_OF_A_CROWD = re.compile(r"(?:voices?|laugh\w*|somebody|someone)$", re.I)

#: Skills that no look is a try at.
_OF_HANDS = frozenset(("athletics", "acrobatics", "thievery", "stealth", "endurance", "bluff",
                       "diplomacy", "intimidate"))

_HEARS = re.compile(r"\b(?:listen\w*|hear\w*|ears?|sounds?|noises?)\b", re.I)
_SMELLS = re.compile(r"\b(?:smell\w*|sniff\w*|scent\w*|stink\w*)\b", re.I)

#: Nor may it move the hero, or put a thing in their hands.
_MOVES = re.compile(
    r"\bin your (?:\w+ )?(?:hands?|fingers|palms?|pack|pocket)\b|\byou and your\b|"
    r"\byou (?:decide|follow|climb|walk|make your way|approach|enter|leave|go|move|reach|"
    r"pull|take|pick|hold|carry|grab|set off|head|step|push|open)\b"
    r"|\bI (?:\w+ly )?(?:pick|take|hold|grab|pull|push|open|climb|walk|step|carry)\b", re.I)

#: What a look may not add: somebody's guess at what is going on.
_MEANS = re.compile(
    r"\b(?:suggest\w*|as (?:if|though) (?:some|it (?:is|were) (?:waiting|watching))\w*|"
    r"like some(?:one|body|thing) is|feeling (?:that|like|of)|sense (?:of|that)|you feel (?:un\w+|"
    r"watched|like|that)|hint(?:s|ing) (?:at|that)|sign(?:s)? of|must have been|tugs?)\b", re.I)

#: "I do not know", said once each. #2639.
_NO_IDEA_LINES = (
    "I do not know.",
    "That is more than I can tell you.",
    "You would have to ask somebody else.",
    "I have no answer to that.",
)
#: What the page has them sell, or tell on a condition. It isn't given away. #2639.
_FOR_SOMETHING = re.compile(
    r"\b(?:price|costs?|fees?|pay(?:s|ing|ment)?|sells?|silver|gold|coins?|gp|sp|in (?:return|"
    r"exchange)|bargain|bribe\w*|unless|only (?:if|when|after|once)|if (?:the party|you|they|asked|"
    r"pressed|the characters)|refus\w+|reluctant\w*|won't (?:say|tell)|check|DC)\b", re.I)
#: Put to them by the code when they have had nothing to say twice running.
_OF_THEIR_DAY = "What is it like here for you, from day to day?"


def _empty(says: str) -> bool:
    """Is there nothing in it but not knowing? "I... I don't know. I really don't." too."""
    says = re.sub(r"\.{2,}|\u2026", " ", says.replace("\u2019", "'"))
    return all(_NOT_SURE.search(x) or x.strip() in _NO_IDEA_LINES or re.search(
        r"\b(?:could(?: not|n't) (?:tell|say)|no idea|really don't)\b", x, re.I)
        for x in re.findall(r"[^.!?]+[.!?]*", says) or [""])


_OWN = """\
Somebody asked a person a question. In the question, "they" and "their" mean
the person asked. What is it about?
- "the person asked": their own life, habits, feelings, plans or belongings
- "something else": another person (who leads them, who hired them), a place, a
  thing, or what happened"""
_OWNS = ("the person asked", "something else")

PUT_OFFS = (
    "Why do you want to know that?",
    "I will not talk about that here.",
    "Let us speak of something else.",
    "I would rather not talk about that. It worries me.",
)

#: For what the book answers further on and this person is not hiding. Asked
#: who leads the raiders, a friendly man said "that is worth something to me".
#: None of these says there is no answer, so none goes against the page.
NOT_YET = (
    "I could not tell you.",
    "I am not the one to ask about that.",
    "That I cannot say. You may find out for yourselves.",
)

_FITS = """\
Somebody asked a question. You are given one note. First write what the
question wants to be told: a person, a place, a reason, a price, a number, a
way to do something, what a thing is, or yes or no. Then write what the note
tells about that, in the note's own words, or "nothing". Then say how much of
an answer the note is. It need not say everything. A note about the
same person or place that does not touch the question is no answer."""
_FIT = ("it answers", "it does not answer")
_HOW_MUCH = re.compile(r"\b(?:how (?:many|much|long|far|old|often)|when)\b", re.I)
_NOT_SURE = re.compile(r"\b(?:not (?:sure|certain|know)|do(?:es)?n't know"
                       r"|(?:cannot|can't|could not) say)\b", re.I)
#: "Oda knows: he watches" and "I know: he watches": a note, not speech.
_LABEL = re.compile(r"^(?:[\w' -]{1,40}? (?:knows|notices?)|[^:.!?\"]{2,40}):\s*")


#: What the DM hears once the question has been answered.
ANSWERED = """\
  {name} asked {who} a question, and {who} has answered it, just above:
  "{says}"
  That is done. Do not answer it again, repeat it or add to it."""

_DM = """\
You write the replies of the people the party is talking to. Nobody else.

Write what THEY say back and what THEY do. Two or three sentences, in their \
voice.

Never say whether anything worked; that is already decided.
Never describe the party moving, arriving or leaving.

**Two kinds of party member, and they are handled oppositely.**

THE PLAYER's line was typed by the person reading you and is already on \
their screen. Never repeat it, never restate it, never write another one \
for them. **Never narrate their character at all** -- not their words, not \
their actions, not their face, not what they are thinking. They decide what \
their character does; you decide what the world does back.

THE COMPANIONS' lines were not shown to anybody. They are **yours to \
write**: work what each of them said and did into your paragraph, in their \
voice, as part of what happens. Do not list them and do not caption them \
with their names on separate lines -- it is one piece of prose in which \
those things happen. Say only what they actually said or did; you are \
putting it into words, not deciding it.

**The facts you are given are notes, not lines.** Each one is something that
is now true. Deliver all of them the way the people here would -- in speech,
in what they do, in what shows on a face. Never copy a note back as a
sentence and never present them as a list. One short paragraph.

**A party member's line is what they said, not what is true.** If one of \
them refers to a thing that is not in the scene, that thing is not there and \
you do not describe it. The scene and the facts below are all that exists.

**Only the people listed under WHO IS HERE are here.** The scene will \
mention others -- who runs the place, who is feared, who has gone missing. \
They are elsewhere. Do not give them a line, an entrance or an action.

**And the party is only the people whose lines you were given.** No other \
adventurer is travelling with them. Do not invent a companion, and do not \
name a kind of adventurer nobody here is.\
"""


def _match_schema(names: list[str], ids: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "picks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "who": {"type": "string", "enum": names},
                        "attempts": {"type": "string", "enum": [*ids, "none"]},
                    },
                    "required": ["who", "attempts"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["picks"],
        "additionalProperties": False,
    }


_SPEAK_SCHEMA = {
    "type": "object",
    "properties": {
        "speech": {"type": "string", "description": "what they say aloud"},
        "doing": {"type": "string", "description": "what they try to do"},
    },
    "required": ["speech", "doing"],
    "additionalProperties": False,
}


#: What a companion is asked when nobody has told them what to do. #2355.
#: **A verbatim literal**, measured on 30 scenes.
_OWN_IDEA = """\
{name}, first decide on one thing you want to get done here. It has to be something in \
this scene, and your own idea: a question to somebody here, an offer, an objection, a \
thing to look into or to try. Following along, agreeing, thanking, keeping watch and \
being ready are not things to get done. If nothing here is any business of yours, \
write "nothing".

Write it to finish the sentence "{name} wants to ...", in five to fifteen words, and \
say exactly who or what it is about.

Then what do you say, and what do you do to get it done? One sentence each, in \
{name}'s voice.\
"""

_OWN_IDEA_SCHEMA = {
    **_SPEAK_SCHEMA,
    "properties": {"wants_to": {"type": "string"}, **_SPEAK_SCHEMA["properties"]},
    "required": ["wants_to", *_SPEAK_SCHEMA["required"]],
}

#: Going along is nothing to announce.
_NO_IDEA = re.compile(
    r"(?:nothing|none|no\b|follow|agree|thank|keep watch|keep an eye|stay|wait|be ready"
    r"|remain|stand guard)", re.I)


def notable(wants_to: str, always: str = "") -> str:
    """What comes after "Fiora wants to", or "" when it is nothing to announce: no idea,
    going along, or only what this hero wants everywhere (`always`)."""
    said = " ".join(wants_to.split()).strip(" .\"'")
    said = re.sub(r"^(?:\S+ )?wants? to |^to ", "", said, flags=re.I)
    mine = {w[:5] for w in re.findall(r"[a-z]{4,}", said.lower())}
    ever = {w[:5] for w in re.findall(r"[a-z]{4,}", always.lower())}
    if (len(said.split()) < 3 or _NO_IDEA.match(said) or in_another_script(said)
            or len(mine & ever) * 2 > len(mine)):
        return ""
    return said[0].lower() + said[1:]


#: Scripts a reply must not be written in. **A deterministic catch instead
#: of a prompt instruction**, on Camille's call.
#:
#: The instruction did not work: `_COMPANION` carried three sentences of it
#: -- *"not a phrase, not a clause, not one word in another script"* -- and
#: `qwen2.5:7b-instruct` still returned **3 of 24** declarations with CJK in
#: them, one of them entirely so. A rule the model ignores is paid for on
#: every call and collected on none.
#:
#: Ranges rather than a library: CJK, kana, Hangul and the full-width forms.
#: Latin accents are **not** here -- a name may legitimately carry one and
#: this must not fire on it.
_OTHER_SCRIPT = re.compile(
    "[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff"
    "\uac00-\ud7af\uff00-\uffef]"
)


#: The typographic apostrophe, U+2019, as an escape rather than itself:
#: `ruff`'s RUF001 refuses the ambiguous character in a literal, and the two
#: are indistinguishable in most fonts while `_echoes` compares words that
#: may use either.
CURLY = chr(0x2019)

#: Consecutive words that make a restatement. Six, the number `beats.py`
#: scores `echo` with: three fires on ordinary English and ten misses a
#: sentence reused with one word changed.
ECHO_RUN = 6


def _echoes(line: str, said: str, run: int = ECHO_RUN) -> bool:
    """Does `said` reuse `run` consecutive words of `line`?

    Written here rather than imported because `story/` must not reach into
    `scripts/`, and a three-line shingle is not a rule stated twice.
    """
    def words(text: str) -> list[str]:
        return re.findall(r"[a-z0-9']+", text.lower().replace(CURLY, "'"))

    want, got = words(line), words(said)
    if len(want) < run:
        return bool(want) and " ".join(want) in " ".join(got)
    grams = {tuple(got[i:i + run]) for i in range(len(got) - run + 1)}
    return any(tuple(want[i:i + run]) in grams
               for i in range(len(want) - run + 1))


def unsaid_last_beat(playing: Playing, lines: tuple[str, ...]) -> list[str]:
    """`lines` minus whatever the PREVIOUS reply already said.

    **A cooldown of one beat, not a retirement**, and the difference is the
    whole fix. `#1801` was tried twice as a spend and both arms measured
    worse: retiring a line when it was offered took knows-delivery from
    53.8% to 3.8%, and retiring it when it was *said* to 42.3%.

    The inputs say why. Across three captured seeds the DM used a `knows`
    line **13 times on the first beat it was offered and 20 times on a
    later beat** -- so re-use is 60% of how this block gets used at all,
    and retiring a said line removes most of the usage rather than a
    defect sitting on top of it.

    What a player actually experiences is narrower: of 12 repeat-sayings,
    **7 were on consecutive beats** -- including one line said three times
    running. So the thing to stop is twice in a row, which costs one beat
    of availability instead of all of them.

    **The shingle is the right detector here and the measurement says so.**
    120 real `(knows line, previous reply)` pairs, scored against the enum
    judge after its own controls:

        detector          caught  missed  false+      ms
        6-word shingle        15       9       0     0.0
        66M head >0.2         18       6       2    26.2
        66M head >0.1         22       2       7    26.2
        enum judge            24       0       0  2776.7

    **Zero false positives at 62% recall**, free. A false positive is the
    expensive error on this path -- withholding a line nothing restated
    costs delivery, which is the whole failure mode of the two withdrawn
    arms -- so precision is what matters and the shingle has all of it.
    The head would buy recall at 2 false positives and 26ms; that is
    `#1803`'s call to make, not this function's.

    **And the A/B could not resolve this, which is stated rather than
    hidden.** An arm over 72 beats moved the verbatim-repeat count 12 -> 19
    and the back-to-back count 7 -> 9, in the *wrong* direction -- but the
    cooldown fired only 3 times in 74 `May say` blocks in that run, and
    each reply becomes the next beat's situation, so the two runs are two
    different conversations rather than one comparison. The justification
    above is the detector measured directly, which is the thing this code
    actually does.

    **And it cannot touch `covered`.** That metric's denominator is the
    ruling and recalled facts; `Npc.knows` is not in it. The only thing
    this trades against is knows-delivery, measured by the same harness
    that measured the two withdrawn arms.

    **Never starves.** If the previous reply happened to use everything
    this person has, the full list goes over -- an NPC with nothing left to
    say is worse than one repeating themselves.
    """
    last = playing.beats[-1].reaction if playing.beats else ""
    if not last:
        return list(lines)
    left = [line for line in lines if not _echoes(line, last)]
    return left or list(lines)


def in_another_script(said: str) -> bool:
    """Is any of this written in a script the table cannot read?

    **Deterministic and microseconds**, which is the whole argument for it
    over an instruction: it costs nothing on the calls that are fine and it
    catches the ones that are not.
    """
    return bool(_OTHER_SCRIPT.search(said))


def _whole(said: str) -> str:
    """Cut back to the last finished sentence.

    **The DM writes to its token budget, not to its instructions**, so a
    reply ends where the budget does -- which is mid-word 11% of the time
    in the transcripts on record, once leaving a servant saying
    `"Father,` and stopping.

    Measured before reaching for this: the prompt already asks for "two or
    three sentences" and a "short paragraph", and firming that up moved a
    reply from 135 words to 128, which is noise. Halving the budget gave
    68-word replies cut off **four and five times in five**. The length is
    not promptable and a smaller cap only breaks more sentences, so the
    honest fix is to stop mid-sentence endings rather than to argue about
    length.

    A reply with no sentence end at all is returned whole: better a ragged
    paragraph than an empty one.
    """
    said = said.strip()
    # **A quote mark only ends a sentence when it follows a stop.** Taking
    # any quote as a terminator cut `...Orsa moves to the door and says, "`
    # at the *opening* quote, which is the same dangling fragment one
    # character shorter.
    # **No length threshold.** A first version kept the text whole unless
    # the trim left more than 40 characters, which refused the very cases
    # it was for -- `He nods. "Aye." Orsa moves to the door and says, "`
    # has its last finished sentence at character 15. If a complete
    # sentence exists, that is the reply; what follows it is the part the
    # budget cut off.
    ends = list(re.finditer(r'[.!?][")\u201d]?', said))
    return said[:ends[-1].end()].strip() if ends else said


@dataclass(frozen=True)
class Standing:
    """What is already true about something the player just named.

    Handed to the DM so an invention agrees with what came before.
    **Consistency is supplied, not requested** -- the knighthood that
    killed off a man the adventure has alive was not wrong for being
    invented, it was wrong for contradicting two sentences the page
    prints, and a DM holding those two sentences does not write it.
    """

    about: str
    #: Sentences from the adventure and from this table's own play. The
    #: DM may not contradict these.
    facts: tuple[str, ...] = ()
    #: `well`, `vaguely` or `not at all` -- how well the speaker would
    #: know, which sets the register rather than permitting or forbidding.
    knows: str = "vaguely"
    #: Names one hop out along the graph's edges. Context, not permission:
    #: it tells the DM what this thing is tied to so an invention lands in
    #: the right part of the world. Empty until #934 drew any edges -- the
    #: graph had 99 entities and 0 links, so this was always empty and
    #: nothing read it.
    near: tuple[str, ...] = ()
    #: What the book says about it that the party has not reached. **Never
    #: rendered**: `Director.settle` compares a question with it, and a new
    #: detail is checked against it before it is kept. #1915.
    held: tuple[str, ...] = ()
    #: This standing is about **two** things and how they connect. The
    #: message is different in kind: a speaker can know both perfectly
    #: well and there still be nothing on record tying them together,
    #: which the `not at all` register would state as ignorance.
    pair: bool = False

    def __str__(self) -> str:
        """The line the DM is handed. The three cases read differently.

        **A speaker who knows nothing must not be invited to invent.** The
        first version ended every factless case with "anything you say
        about it becomes true", including the ones where the guard had
        just said this person has never heard of it -- which is the
        licence the guard exists to withhold.
        """
        hop = (f"\n    (connected to: {', '.join(self.near)})"
               if self.near else "")
        if self.facts:
            return (f"{self.about} -- already true, do not contradict:\n"
                    + "\n".join(f"    - {f}" for f in self.facts) + hop)
        if self.pair:
            # **Camille's complaint, answered in the negative case.** The
            # pair question returning silence is what opened #934; saying
            # nothing connects them is an answer and improvising a
            # connection is not.
            return (f"{self.about} -- nothing on record connects them. Say "
                    "so if asked; do not invent a tie between them." + hop)
        if self.knows == "not at all":
            return (f"{self.about} -- this speaker has never heard of it. "
                    "Have them say so plainly. Do not invent an answer.")
        hedge = "" if self.knows == "well" else ", and should hedge"
        return (f"{self.about} -- nothing is on record. This speaker would "
                f"know it {self.knows}{hedge}. What they say about it "
                "becomes true, so keep it small and keep it consistent.")


#: How many one-hop neighbours go in a `Standing`. A hub has 33 of them in
#: the one converted module, and a prompt listing all 33 is noise that
#: crowds out the facts the line exists to carry.
NEAR = 6

#: Capitalised words that are not somebody's name. Short, because the cost
#: of a miss is small -- an extra "nobody here has heard of that" line -- and
#: the cost of over-filtering is the bug this exists to fix.
NOT_A_NAME = frozenset({
    "i", "a", "an", "the", "and", "or", "but", "if", "so", "then", "than",
    "that", "this", "these", "those", "there", "here", "what", "when",
    "where", "who", "whom", "whose", "why", "how", "which", "he", "she",
    "it", "we", "they", "you", "me", "him", "her", "us", "them", "my",
    "your", "his", "our", "their", "its", "is", "are", "was", "were", "be",
    "been", "being", "do", "does", "did", "have", "has", "had", "can",
    "could", "will", "would", "shall", "should", "may", "might", "must",
    "let", "yes", "no", "not", "never", "always", "one", "two", "three",
    "four", "five", "six", "seven", "eight", "nine", "ten", "mr", "mrs",
    "ms", "sir", "lady", "lord", "god", "gods",
})

#: A capitalised word of at least three letters, with any possessive
#: dropped, **and not at the start of a sentence**.
#:
#: English capitalises a sentence opener, so a capital in that position
#: carries no evidence of being a name -- and taking it anyway is what made
#: *"Tell me about your brass compass."* produce a standing about `Tell`,
#: breaking an assertion a previous session wrote on purpose. The cost is
#: that a player who opens with a bare name (*"Khellis, who is he?"*) is
#: missed; the benefit is that ordinary typing does not produce noise.
_PROPER = re.compile(r"(?<![\w'])([A-Z][a-z]{2,})(?:'s)?(?![\w'])")

#: What ends a sentence, so the capital after it is an opener.
_ENDS = ".!?\n"


def unresolved(text: str, known: Iterable[str]) -> list[str]:
    """Proper nouns in a line the graph could not account for.

    Camille, playing 2026-10-29:

    > *"I asked about the relationship between Khellis and Orveth and got no
    > answer, not even an 'I don't know'."*

    **A name the graph has never heard of produced no `Standing` at all**,
    so `would_know` never ran and its `not at all` branch -- *"say so
    plainly rather than improvise"* -- could not fire. That branch worked
    only for an entity that *exists* and has no facts, which is the one
    case where the player needs it least. `mentions()` finding nothing for
    a noun the player clearly named is itself information, and this is
    what turns it into some.

    `known` is every name already accounted for -- resolved by the graph
    or already given a `Standing` this beat. **One dedupe layer rather than
    two**: `one_beat` kept its own list of what the graph had matched, and
    a plant that emptied that list stayed green because the caller's `seen`
    set was doing the same job one line later. Dead bookkeeping no plant
    can redden is dead bookkeeping.

    **A capitalisation heuristic rather than a model call**, deliberately:
    `check.py` runs the whole loop with no model, so an extractor that
    needed one would be untested on the path that matters. The failure
    mode is mild and in the right direction -- a false positive costs one
    "nobody here has heard of that", a false negative is the silence this
    is fixing.
    """
    said = text or ""
    taken = " ".join(known).lower()
    out: list[str] = []
    for hit in _PROPER.finditer(said):
        word = hit.group(1)
        # A sentence opener is capitalised by grammar, not by being a name.
        # `finditer` rather than `findall` because the only way to know is
        # the offset: the first word of the line, or the first after `.!?`.
        before = said[:hit.start()].rstrip()
        # `"Look, we can pay"` opens a sentence too, and so does `I say, "Look"`. #2718.
        spoken = before.rstrip("\"\u201c")
        if spoken != before and spoken.rstrip()[-1:] in ("", ",", ":", *_ENDS):
            continue
        if not before or before[-1] in _ENDS:
            continue
        low = word.lower()
        if low in NOT_A_NAME or low in taken or word in out:
            continue
        out.append(word)
    return out


def _on_record(fact: Fact) -> str:
    """One fact as the DM reads it. Seen by some of the party, it says who:
    the person they are asking was not there. #1935."""
    if fact.source != "earned" or not fact.told_by:
        return fact.text
    return f"Only {' and '.join(fact.told_by)} noticed this: {fact.text}"


def _sort_out(playing: Playing, found: Iterable[Any], facts: list[str],
              held: list[str]) -> None:
    """Put each fact with what may be said, or with what is held back.

    A printed fact loses what is only for the person running the game, and
    one that was nothing else is held: the book does have an answer there.
    """
    for fact in found:
        text = _on_record(fact)
        if fact.source != "page":
            facts.append(text)
            continue
        said = tabletalk.told(text)
        if said and (playing.may_say is None or playing.may_say(fact)):
            facts.append(said)
        else:
            held.append(text)


def standing(playing: Playing, mention: str, *, speaker: str,
             director: Director, looks: str = "",
             wants: str = "") -> Standing:
    """Everything on record about one thing, from both layers.

    Canon first, then what this table has established, because that is the
    order they bind in. The guard is only asked when the speaker is going
    to have to improvise -- if the record already answers, how well they
    would know is beside the point.
    """

    facts: list[str] = []
    held: list[str] = []
    near: list[str] = []
    for layer in (playing.canon, playing.told):
        if layer is None:
            continue
        found = layer.find(mention)
        if found is not None:
            _sort_out(playing, found.facts, facts, held)
            # **One hop out, which is what the edges are for.** `around`
            # returned nothing at all until #934, so this is the first
            # thing in the tree that reads an edge.
            near += [other.name for other in layer.around(found)]
    if playing.may_say is not None:
        # A tie to somebody not met yet is a secret of its own.
        said = " ".join([playing.scene.seen, *facts])
        near = [n for n in near if n in said]
    if facts or held:
        return Standing(about=mention, facts=tuple(dict.fromkeys(facts)),
                        knows="well", held=tuple(dict.fromkeys(held)),
                        near=tuple(dict.fromkeys(near))[:NEAR])
    return Standing(about=mention,
                    near=tuple(dict.fromkeys(near))[:NEAR],
                    knows=director.would_know(speaker, mention, looks=looks,
                                              wants=wants))


def linking(playing: Playing, one: str, two: str) -> Standing:
    """How two things the player named in one line are connected. #934.

    Camille, playing 2026-10-29:

    > *"I asked about the relationship between Khellis and Orveth and got
    > no answer, not even an 'I don't know'."*

    #933 fixed the half where a name the graph had never heard of produced
    no `Standing`. **This is the other half**: both names resolving and the
    answer still being two separate fact lists, because `mentions` looks
    each one up independently and nothing asked about the pair.

    `Graph.between` is the lookup, and what it returns is the **sentence**
    that names both rather than a relation word -- which is the thing a DM
    can actually read out. When it returns nothing, the standing says
    nothing connects them, which is an answer.
    """
    facts: list[str] = []
    held: list[str] = []
    for layer in (playing.canon, playing.told):
        if layer is None:
            continue
        first, second = layer.find(one), layer.find(two)
        if first is None or second is None:
            continue
        _sort_out(playing, layer.between(first, second), facts, held)
    return Standing(about=f"{one} and {two}", pair=True,
                    facts=tuple(dict.fromkeys(facts)),
                    held=tuple(dict.fromkeys(held)),
                    knows="well" if facts else "vaguely")


def _spoke_recently(playing: Playing, slot: int) -> int:
    """How many beats ago this slot last declared. Large means a long time.

    Used only to break a tie between characters with an equal stake, so the
    same one does not take every moment of a scene they all care about.
    """
    for ago, beat in enumerate(reversed(playing.beats), start=1):
        if any(i.slot == slot for i in beat.intents):
            return ago
    return len(playing.beats) + 1


def stake_in(actor: Actor, playing: Playing) -> int:
    """How much this character has riding on the scene right now.

    **Derived, not asked.** `joins` used to spend a model call on which
    single companion to turn to -- 1 of the 4.5 calls a beat makes, 22% of a
    session. Measured over two whole playthroughs, that call **collapsed
    onto one or two characters and left the rest mute for the entire
    campaign**: 18 beats gave slot 1 twelve moments, slot 3 six, and three
    characters none; 16 beats gave slot 4 ten, slot 1 four, slot 3 two.

    A blind rotation would fix the muteness and lose the point, which is
    Camille's: *"I would greatly prefer something akin to 'does this
    character have a stake right now'. At a real table, often times certain
    characters will be mostly silent during some scenes."*

    So a stake is two things the module already states, and both are a
    lookup rather than a judgement:

    * **a skill they are trained in that an open affordance asks for.** The
      scene says which skills act on it and `chargen` says who is trained,
      so "this is yours" is a set intersection. Weighted above recall,
      because it is about what they can do *now*;
    * **something they knew that has already come up**, which is this
      character having been established as the one who knows about it.

    Zero is a real answer and is the half of Camille's note that matters:
    a character with no stake in a scene is quiet, and that is a table
    working rather than a party failing.
    """
    mine = set(actor.skills)
    score = 0
    # What the scene can be acted on with. Weighted highest: this is the
    # character being able to *do* the thing in front of them.
    score += 2 * len(mine & {a.skill for a in playing.open_affordances()
                             if a.skill and not (playing.shut and playing.shut(a.id))})
    # What the scene rewards knowing. A `Lore` row names its own skill, so
    # a scene whose lore is Nature is a scene a tracker has a stake in even
    # when nothing can be *attempted* with Nature.
    score += len(mine & {row.skill for row in playing.scene.lore
                         if row.skill})
    # **Exposure rolls Endurance**, which is the printed rule `_checks_due`
    # quotes -- *"the character must succeed on a DC 20 Endurance check"*.
    # Read off the engine rather than invented, so a scene of cold and
    # hunger is one the hardy character carries.
    if playing.scene.exposure and "endurance" in mine:
        score += 2
    # Already established as the one who knows about this.
    for beat in playing.beats:
        for recalled in beat.recalled:
            if any(name == actor.name for _, name in recalled.knew):
                score += 1
    return score


#: How the runner draws one candidate from the weights this layer scores:
#: `(candidates, weights, beat index) -> chosen`.
#:
#: **A callable rather than a seed**, because `drivers.dm_constraints`
#: asserts the model layer cannot generate a number, and handing it a seed
#: is handing it an RNG one indirection further out.
#:
#: The beat index is **passed rather than counted**, so a picker holds no
#: state: module-level state keyed by scene would leak across campaigns and
#: break a replay.
Picker = Callable[[list["Actor"], list[int], int], "Actor"]


def weighed(played: list[Actor], playing: Playing) -> list[int]:
    """One weight per candidate: `1 + stake`.

    **`1 +`, so nobody is impossible.** Camille's note is that a character
    with no stake is *"mostly silent during some scenes"*, not mute -- and a
    weight of zero would make the quiet one unreachable for a whole scene
    rather than unlikely in it. The floor also removes the all-zero special
    case: a rest with no affordances and no lore gives everyone 1, which is
    the fair draw.
    """
    return [1 + stake_in(a, playing) for a in played]


def _with_the_stake(played: list[Actor], playing: Playing,
                    pick: Picker | None = None) -> Actor:
    """Whose moment this is. Never a model call, and never a roll **here**.

    **The draw belongs to the runner, not to this layer.** `drivers.dm_constraints`
    asserts that *nothing in the model layer can generate a number* (#794),
    and it caught an RNG constructed here for exactly this choice. It is
    right: this file is the model layer, and a module that can roll is a
    module that can decide something the dice own.

    So the split is **this layer scores and the caller rolls**. `weighed`
    gives one weight per candidate from what the scene states; `run.py`
    hands in a `pick` carrying the campaign's own stream, the same way
    `run.step(choose=)` already supplies a chooser.

    With no `pick` the highest weight wins. That keeps the fallback
    deterministic and RNG-free -- which is what an instrument wants, and
    what `--no-llm` gets.
    """
    weights = weighed(played, playing)
    if pick is not None:
        return pick(played, weights, len(playing.beats))
    best = max(weights)
    return next(a for a, w in zip(played, weights, strict=True)
                if w == best)


#: **A verbatim literal.** Measured on 35 scenes, one line each, 14B.
CALM = (
    "NO FIGHT HAS STARTED. Nobody here has attacked, and nobody attacks, casts"
    " at or grabs anybody in what you write now. They can warn, threaten, bar"
    " the way or watch. Whether it comes to blows is for the party to choose.")


@dataclass
class Director:
    """Everything that needs a model, and the version that needs none."""

    roles: dict[str, llm.Role] = field(default_factory=llm.roles_for)
    spend: llm.Spend = field(default_factory=llm.Spend)
    #: No model at all. Every answer below is canned and deterministic, which
    #: is what lets `check.py` run the whole loop offline.
    scripted: bool = False
    #: How `joins` draws whose moment a beat is, or `None` for "highest
    #: stake wins". `run.py` supplies one carrying the campaign's own
    #: stream; this layer may not roll. See `_with_the_stake`.
    pick: Picker | None = None
    #: Told which companions are about to speak, by slot, before the player is
    #: asked, so the page can say whose moment it is. #1776.
    moment: Callable[[list[int]], None] | None = None
    #: Told what each of them is out to do, once they know: a slot, and what goes after
    #: "Fiora wants to", or "" for nothing worth waiting for. From a worker thread, and
    #: never after the player has answered. #2355.
    wanting: Callable[[int, str], None] | None = None
    #: **Where the DM's phase goes, when anybody is listening.** #931.
    #:
    #: `on(phase, chunk)` with `phase` one of `llm.PHASES`. Set it and
    #: `react` streams, so a UI can show *"thinking…"* for exactly as long
    #: as the model is thinking rather than for a guessed interval;
    #: leave it `None` and the non-streaming path runs unchanged, which is
    #: what `check.py` does and must keep doing -- it may never depend on
    #: a server.
    #:
    #: **On `react` alone, and that is `#931`'s own call.** Every other
    #: model call in a beat returns a JSON enum through `structured`, and
    #: a partial object is worth nothing, so streaming them would buy a
    #: phase nobody can use at the cost of a second parser.
    #:
    #: A plain field rather than a subclass, because `scripted` already
    #: establishes that this class carries its own switches.
    phases: Callable[[str, str], None] | None = None
    #: Every class and ancestry there is, so a stranger's is noticed. `run.py` fills it.
    sorts: tuple[str, ...] = ()
    #: How often nothing the model wrote was fit to be said.
    fell_back: int = 0
    #: What was wrong with each line sent back, in order.
    refused: list[str] = field(default_factory=list)
    #: Whom each typed line was taken to be for, so that it is asked once. #2638.
    meant_for: dict[tuple[str, str], str] = field(default_factory=dict)
    #: Whether the "his" in somebody's note is their own, asked once for each. #2663.
    whose: dict[tuple[str, str], bool] = field(default_factory=dict)

    # -- declaring ---------------------------------------------------------

    def joins(self, playing: Playing, actors: list[Actor]) -> list[int]:
        """Which companions speak up this beat. The human always does.

        **Everyone acting every beat is not how a table works**, and it was
        the clunkiest thing about playing this: four declarations and a
        reply, four more declarations and a reply, whether or not three of
        those characters had anything to add. In real play the DM mostly
        talks to whoever is driving the scene and turns to the others when
        the moment is actually theirs.

        So the human is asked every beat -- they are the one at the keyboard
        and the scene is theirs to drive -- and this decides who else comes
        in. One name, everyone, or nobody.

        It is a **classification over a closed set**, which is the side of
        the line a small model is on: 3 of 3 matching against a list where
        it was 1 of 3 judging freely (#801). The enum means it cannot name
        somebody who is not in the party.
        """
        played = [a for a in actors if a.played]
        if not played:
            return []
        if self.scripted:
            # Everyone, so an instrument sees the whole loop and the
            # existing assertions about a four-actor beat still hold.
            return [a.slot for a in played]
        return [_with_the_stake(played, playing, self.pick).slot]

    def answers(self, playing: Playing, intents: list[Intent]) -> list[str]:
        """Which of the people here actually respond. Usually one.

        **A name in a prompt is an invitation to write them a line**, and
        with three people cast the DM gave all three a line in every beat
        of a scene -- three paragraphs an exchange, two of them the same
        servant adjusting the same plates. That is the fourth time this
        component has met the same rule, after `Npc.hides`, `brief` versus
        `sets`, and an unnoticed watcher. The fix is the one that worked
        each time: **withhold rather than instruct.** Only the people
        chosen here reach the prompt at all.

        Same shape as `joins` one layer over, and the same reason it is
        safe to ask a small model: a closed set, with every option the
        same kind of thing -- a name.
        """
        here = [n.name for n in playing.cast()]
        if self.scripted or len(here) <= 1:
            return here
        # Whom the player names answers, and no model is asked.
        typed = " ".join(f"{i.speech} {i.doing}" for i in intents if not i.played)
        if one := whosays.named_in(typed, here):
            # Asked about somebody, the one they were talking with answers. #2433.
            last = playing.beats[-1].reaction if playing.beats else ""
            others = sorted((n for n in here if n != one and n in last), key=last.index)
            return [others[0] if others and whosays.talked_about(typed, one) else one]
        schema = {"type": "object",
                  "properties": {"who": {"enum": [*here, "everyone"]}},
                  "required": ["who"]}
        told = [f"THE SCENE: {playing.scene.seen}",
                "WHO IS HERE:\n" + "\n".join(
                    f"- {n.name}: wants {n.wants}" for n in playing.cast())]
        if intents:
            told.append("WHAT THE PARTY JUST DID:\n"
                        + "\n".join(str(i) for i in intents))
        got = llm.structured(
            self.roles["match"],
            [{"role": "system", "content": _WHO_ANSWERS},
             {"role": "user", "content": "\n\n".join(told)}],
            schema, tag="answers")
        self.spend.note("answers", ok=bool(got))
        picked = str(got.get("who", ""))
        if picked == "everyone":
            return here
        return [picked] if picked in here else here[:1]

    def would_know(self, who: str, about: str, *, looks: str = "",
                   wants: str = "") -> str:
        """Would this character know about that? One of `KNOWING`.

        **A guard in front of invention, on Camille's call.** Making things
        up is wanted -- *"it's actually intended behavior for the DM to
        make things up and them to become canon"* -- but an unguarded DM
        gives a tavern halfling the provenance of a jewel in another city,
        and the player has no way to tell that from the adventure's own
        text.

        So the question is asked before the inventing: would *this* person
        plausibly know about *that*? The answer sets the register the DM
        writes in, which is what makes the prose carry it naturally --
        `"well"` licenses a confident answer, `"vaguely"` a half-remembered
        one, `"not at all"` an honest shrug.

        It is a **classification over a closed set**, which is the side of
        the line a 7B is measurably on: 3 of 3 matching against a list
        where it was 1 of 3 judging freely (#801). And the three options
        are the same *kind* of phrase, because an enum whose options differ
        in kind biases the answer -- "the Fighter" against "somebody else"
        scored 3/4 on a 7B and 3/5 on a 14B, failing identically, and
        naming both sides took it to 6/6.
        """
        if self.scripted or not about.strip():
            return "vaguely"
        schema = {"type": "object",
                  "properties": {"how_well": {"enum": list(KNOWING)}},
                  "required": ["how_well"]}
        told = [f"THE PERSON: {who}"]
        if looks:
            told.append(f"WHO THEY ARE: {looks}")
        if wants:
            told.append(f"WHAT THEY WANT: {wants}")
        told.append(f"THE SUBJECT: {about}")
        got = llm.structured(
            self.roles["match"],
            [{"role": "system", "content": _WOULD_KNOW},
             {"role": "user", "content": "\n\n".join(told)}],
            schema, tag="know")
        self.spend.note("know", ok=bool(got))
        answer = str(got.get("how_well", ""))
        return answer if answer in KNOWING else "not at all"

    def adds(self, about: str, facts: tuple[str, ...],
             reply: str, *, speaking: bool = False) -> list[str]:
        """The spoken lines of a reply that tell something new. #1919.

        **Copying the nearest line first is what makes it work.** Asked
        straight, a 7B let 3 of 10 clashes through, and asked yes or no all
        10. This way: 2 of 17 on lines it was not tuned on, with every
        repeat dropped and all 14 new facts kept.
        """
        if self.scripted:
            return []
        shown = "\n".join(f"- {f[:300]}" for f in facts)
        out: list[str] = []
        for line in lines_about(about, reply, speaking=speaking):
            got = llm.structured(self.roles["match"], [
                {"role": "system", "content": _RECORD},
                {"role": "user", "content":
                 f"THE SUBJECT: {about}\n\nTHE RECORD:\n{shown}\n\n"
                 f"THE NEW LINE, about {about}: {line}"},
            ], {"type": "object", "properties": {
                "record_line": {"type": "string"},
                "verdict": {"type": "string", "enum": list(_COMPARED)}},
                "required": ["record_line", "verdict"]}, tag="keep")
            if got.get("verdict") not in _COMPARED:
                raise llm.NoModel(f"no verdict on a line about {about}")
            if got["verdict"] == _COMPARED[-1]:
                out.append(line)
        return out

    def declare(self, actor: Actor, playing: Playing, situation: str) -> Intent:
        if self.scripted:
            # Deterministic, and deliberately plain: an instrument reading
            # this should be able to tell a loop that ran from a loop that
            # produced interesting noise.
            return Intent(
                slot=actor.slot, name=actor.name, played=True,
                speech=f"{actor.name} has something to say.",
                doing=f"{actor.name} looks around.",
            )
        scene = playing.scene
        who = [
            f"{n.name}"
            + (f", {n.looks}" if n.looks else "")
            + f" -- {n.voice or 'speaking plainly'}"
            for n in playing.cast()
        ]
        told = [f"The scene: {scene.seen}"]
        if who:
            told.append("Who is here, speaking to you: " + "; ".join(who))
        # **A companion is told their own side's goal and the other side's,
        # because both are things their character knows.** The conflict is
        # out loud in the room; withholding the opponent's goal would make
        # the companion argue with somebody whose position they cannot hear,
        # which is the opposite of the `Npc.hides` case -- that withholds a
        # *secret*, and a stated goal is not one.
        if scene.vignette is not None:
            mine = next(
                (s for s in scene.vignette.sides if actor.slot in s.slots),
                None)
            told.append(
                f"The conflict: {scene.vignette.conflict}\n"
                + "\n".join(
                    f"{s.name} wants: {s.goal}"
                    + ("   <-- this is your side" if s is mine else "")
                    for s in scene.vignette.sides))
        if playing.learnt:
            told.append("What the party has worked out: " + "; ".join(playing.learnt))
        # **Named, so this character is not shown themselves.** `#1805`.
        mine = playing.recent(actor.name)
        if mine:
            told.append("What just happened:\n" + mine)
        elif situation:
            told.append(f"What just happened:\n  {situation}")
        # **Last, and it has to be last.** See `_COMPANION`: whatever ends the
        # prompt is the voice the model continues, so the prompt ends by
        # naming this character and asking them.
        way = None
        if words := playing.asked_to.get(actor.slot):
            told.append(f"Somebody in the party has just asked {actor.name}: \"{words}\" "
                        f"{actor.name} says yes and does that now, and nothing else.")
        elif (way := playing.taking.get(actor.slot)) is not None:
            told.append(f"What {actor.name} does now: {way.what or way.id}.")
        own = not words and way is None and scene.vignette is None
        told.append(
            _OWN_IDEA.format(name=actor.name) if own else
            f"{actor.name}, what do you say, and what do you do? "
            "One sentence each, in their voice."
        )
        shape = _OWN_IDEA_SCHEMA if own else _SPEAK_SCHEMA
        messages = [
            {"role": "system", "content": _COMPANION.format(
                name=actor.name, cls=actor.cls,
                voice=actor.voice or "", wants=actor.wants or "to get through this",
                sheet=actor.sheet,
            )},
            {"role": "user", "content": "\n\n".join(told)},
        ]
        got = llm.structured(self.roles["companion"], messages, shape, tag="companion")
        # **One re-ask when the reply is in another script, and only then.**
        # The instruction this replaced was paid for on every call and
        # caught none of the 3 in 24 that came back with CJK in them.
        #
        # **Once, not until it passes.** A loop would turn a rare quirk into
        # an unbounded stall, and `story/CLAUDE.md`'s argument against
        # retries holds: a wrong answer is cheap by design, so a missing one
        # should be too. If the second try is no better the beat goes on
        # without this character -- a quiet turn rather than a hang.
        if in_another_script(str(got.get("speech", ""))
                             + str(got.get("doing", ""))):
            got = llm.structured(self.roles["companion"], messages, shape,
                                 tag="companion")
            if in_another_script(str(got.get("speech", ""))
                                 + str(got.get("doing", ""))):
                self.spend.note("companion", ok=False)
                return Intent(slot=actor.slot, name=actor.name, played=True)
        # **`speech or doing` and not `got`**, because `_SPEAK_SCHEMA`
        # requires both as strings and `{"speech": "", "doing": ""}` is
        # therefore valid and truthy -- so `Spend.empty` could not see a
        # companion who said and did nothing. `#1827`.
        #
        # **An empty pair is a failure here, and the prompt is what says
        # so.** This was checked rather than assumed, because the same
        # shape in `match` is the *commonest correct answer* and the fix
        # there was the opposite. The two prompts disagree outright:
        # `_MATCH` says *"Most intents are 'none'"*, while this call ends
        # by asking *"what do you say, and what do you do? One sentence
        # each"* and `_COMPANION` nowhere permits silence.
        #
        # The file's own precedent agrees: the re-ask path above already
        # records `ok=False` and returns a speechless `Intent` when the
        # reply comes back in another script. A companion contributing
        # nothing was already a failure; it just was not counted when the
        # model produced two empty strings instead of unusable ones.
        #
        # **`or`, not `and`**: a companion who speaks without acting has
        # still given the beat a line, and the ledger's question is
        # whether the call gave *nothing*.
        self.spend.note("companion", ok=bool(got.get("speech")
                                             or got.get("doing")))
        return Intent(
            slot=actor.slot, name=actor.name, played=True,
            speech=str(got.get("speech", "")).strip(),
            doing=str(got.get("doing", "")).strip(),
            wants=(way.what if way is not None
                   else notable(str(got.get("wants_to", "")), actor.wants)),
        )

    # -- matching ----------------------------------------------------------

    def match(self, playing: Playing, intents: list[Intent]) -> dict[int, str]:
        """`slot -> affordance id or "none"`, for every intent.

        **One call for all of them**, which is both what the measurement in
        #801 was taken on -- three intents, one call, 3 of 3 -- and the only
        affordable shape, since a default ollama generates one request at a
        time.
        """
        open_ = playing.open_affordances()
        if not open_ or not intents:
            return {i.slot: "none" for i in intents}
        if self.scripted:
            # The scripted loop takes nothing. It exercises the bookkeeping
            # around matching without pretending to a judgement it has not
            # made -- a canned "always take the first affordance" would make
            # the `once` rule and the ending look tested when they were only
            # being driven.
            return {i.slot: "none" for i in intents}

        names = [i.name for i in intents]
        ids = [a.id for a in open_]
        told = [
            "THINGS THAT CAN BE ATTEMPTED HERE:",
            *(f"- {a.id}: {a.what}" for a in open_),
            "",
            "DECLARED INTENTS:",
            *(f"- {i}" for i in intents),
        ]
        got = llm.structured(
            self.roles["match"],
            [
                {"role": "system", "content": _MATCH},
                {"role": "user", "content": "\n".join(told)},
            ],
            _match_schema(names, ids),
            tag="match",
        )
        # **`got.get("picks")` and not `got`, because the answer can be
        # structurally present and semantically empty.** `{"picks": []}`
        # validates and is truthy, so `Spend.empty` -- the counter whose
        # whole job is to report "N gave nothing" -- could not see a call
        # that ruled on nobody. `#1825`.
        #
        # **The outcome is deliberately NOT changed.** `out` below is
        # pre-filled with `"none"` for every intent, and `_MATCH` says in
        # as many words that *"most intents are 'none'"* -- so an empty
        # answer already produces the commonest correct result and the
        # party is not harmed by one. What was wrong is only that the
        # ledger called it a success, which makes a dead matcher
        # indistinguishable from a quiet scene in the one place a run
        # reports on itself.
        #
        # This corrects the issue as I filed it: I claimed an empty array
        # meant "every declared intent is quietly dropped", and the
        # pre-fill means it does not. The defect is diagnosability, not
        # correctness, and `minItems` is therefore the wrong fix -- it
        # would force rows that the pre-fill already supplies.
        self.spend.note("match", ok=bool(got.get("picks")))
        by_name = {i.name: i.slot for i in intents}
        out = {i.slot: "none" for i in intents}
        for pick in got.get("picks", ()):
            slot = by_name.get(str(pick.get("who", "")))
            wanted = str(pick.get("attempts", "none"))
            if slot is not None and (wanted == "none" or wanted in ids):
                out[slot] = wanted
        return out

    # -- reacting ----------------------------------------------------------

    def settle(self, playing: Playing, intent: Intent,
               standing: list[Standing], held: tuple[str, ...] = ()) -> Intent:
        """Decide what a question gets: a note, a put-off, or nothing said.

        **`held` is what the party has not reached yet, and it goes to this
        call and never to the DM.** A held fact that answers the question
        means the book has an answer, so inventing one would contradict it
        later: the person puts the question off. #1915, #1917.

        Nothing here is `Npc.hides`. The caller keeps `held` out of the DM's
        `standing` as well, whatever this returns.
        """
        if self.scripted or not intent.asks:
            return intent
        scene = playing.scene
        notes: list[str] = re.findall(r"[^.!?]+[.!?]+",
                                      tabletalk.told(scene.seen))
        for npc in scene.npcs:
            # **Not who is here and what they want.** Offered as a note it was
            # picked as the answer to "who is your leader?", and an answer
            # with a note is not checked against the book: a leader was made
            # up where the book names one.
            notes += [f"{npc.name} knows: {k}" for k in npc.knows]
            # What they have already told somebody about themself.
            mine = playing.told.find(npc.name) if playing.told else None
            notes += [f"{npc.name} has said: {f.text}"
                      for f in (mine.facts if mine else ())]
        # **A page says what somebody hides in the words that hide it**: "he
        # keeps hidden that he is the only one" was offered as his answer.
        # Only the book's lines: what is in `knows` may be said.
        hides = [h for npc in scene.npcs for h in npc.hides]
        facts = [f for s in standing for f in s.facts]
        notes += [f for f in facts if not _gives_away(f, hides)]
        held = (*held, *(f for f in facts if _gives_away(f, hides)))
        # **The book's nearest lines, whoever they are about.** A question
        # rarely names what answers it: "who leads them" names nobody.
        open_, shut = printed(playing)
        shut += [n for n in open_ if _gives_away(n, hides)]
        open_ = [n for n in open_ if n not in shut]
        near = nearest(intent.asks, [*open_, *shut])
        notes += [n for n in near if n in open_]
        held = (*held, *(n for n in near if n not in open_))
        # What was established in play, by the same search and on a list of its
        # own: "that key we found" does not say the name it is filed under. #1934.
        # **Looked at before the rest are picked from.** Among them one was picked for
        # sharing a word: "do wolves come here?" got who pays for wolf skins.
        ours = nearest(intent.asks, settled(playing))
        if (got := self._which(ours, intent.asks)) and self._fits(ours[got - 1], intent.asks):
            if _gives_away(ours[got - 1], hides):
                held = (*held, ours[got - 1])
            else:
                notes.append(ours[got - 1])
        notes = [" ".join(n.split()) for n in dict.fromkeys(notes)]
        about = standing[0].about if standing else ""
        # **What was said to an earlier question answers it again.** A note
        # was picked that did not hold the answer, the DM filled the gap, and
        # asked again it filled it differently. #1917.
        before = [(i, spoken(b.reaction)) for b in playing.beats
                  for i in b.intents
                  if i.wondered and i.unsaid != "later" and spoken(b.reaction)]
        earlier = [f"Asked {i.wondered}, they answered: {said}"
                   for i, said in before[-RECALLED:]]
        every = (notes + earlier + [" ".join(h.split()) for h in held])
        got = self._which(every, intent.asks)
        if got > len(notes) + len(earlier):
            # **Looked at again, as a note is.** Taken on one pick, half the
            # questions put off had nothing to hide: "have you rooms?" #1917.
            if self._fits(every[got - 1], intent.asks):
                return replace(intent, unsaid="later", about=about)
            got = self._which(every[:len(notes) + len(earlier)], intent.asks)
        if got:
            if got > len(notes):
                was, said = before[-RECALLED:][got - len(notes) - 1]
                note = was.note
            else:
                note = notes[got - 1]
            again = [said for i, said in before if note and i.note == note]
            if got > len(notes) and said not in again:
                again.append(said)
            if again:
                return replace(intent, note=note, answer=SAID_BEFORE.format(
                    note=note, said=" ".join(dict.fromkeys(again)))
                    .strip())
            return replace(intent, note=note, answer=note)
        # Nobody wrote an answer. The DM is **not** told there was a question:
        # asked to make one up, 10 in 35 went against the book, and neither a
        # 7B nor a 14B could tell which. So it reacts as it always has.
        return replace(intent, asks="")

    def answer(self, playing: Playing, intent: Intent,
               standing: list[Standing], held: tuple[str, ...]) -> Intent:
        """What the person asked says back, written before the DM writes. #1917.

        One job for one call. Folded into the DM's paragraph the answer was
        lost among the companions, or never came.

        **Each repair below names the question that needs it** (`asked:`), and
        how many of 240 test questions it touched on 2026-12-25 with the 7b
        model. With another model, ask those again before keeping one. #2032.
        """
        scene = playing.scene
        if self.scripted or not intent.wondered or not scene.npcs:
            return intent
        # **The same question gets the same words**, from here and not from
        # the model: asked twice it answered twice, and not alike.
        for b in reversed(playing.beats):
            for i in b.intents:
                if i.says and _same(i.wondered, intent.wondered):
                    return replace(intent, says=i.says,
                                   answered_by=i.answered_by)
        npc = self._asked(playing, intent)
        # asked: what one who will not speak wants with us. 2.
        if any(_MUTE.search(k) for k in npc.knows):
            return replace(intent, says=SILENT, answered_by=npc.name)
        # "Name: the keep's lord" does not read as saying who the lord is.
        # asked: who is the lord here? 1.
        intent = replace(intent, note=re.sub(
            r"^(?![^:]* knows:)([^:.!?\"]{2,40}): (?=(?:the|an?)\b)", r"\1 is ",
            intent.note))
        # **Picked once and then looked at again.** The pick is made from a long
        # list, and 14 of 51 notes it chose did not answer: asked who a man
        # was, it was given a line about a place, and made the rest up.
        # asked: what is good to eat here? (The note said who owns the inn.) 75.
        if intent.note and not self._fits(intent.note, intent.speech):
            intent = replace(intent, note="")
        if not intent.note and intent.unsaid != "later" and (
                got := self._which(list(npc.knows), intent.speech)) and \
                self._fits(npc.knows[got - 1], intent.speech):
            # Picked from their own short list, where the long one had none.
            # asked: how do we get inside? 18.
            intent = replace(intent, note=npc.knows[got - 1])
        # Asked three times over it was 4 seconds of a 10 second wait. #2666.
        secret: bool | None = None
        if not intent.note and intent.unsaid != "later" and (secret := any(
                self._fits(h, intent.speech) for h in npc.hides)):
            # What they hide is the answer. The writer is not shown it, and
            # guessed it: a sage said how little he could do. #1917.
            # asked: will you come with us? 22.
            intent = replace(intent, unsaid="later")
        small = not intent.note and self.small_talk(intent.speech)
        if intent.unsaid == "later" and secret is None:
            secret = any(self._fits(h, intent.speech) for h in npc.hides)
        if intent.unsaid == "later" and not (small and not secret):
            # Written here and not by the model, which wandered off instead.
            # asked: what are you so afraid of? 38.
            lines = PUT_OFFS if secret else NOT_YET
            # One not yet used here, while there is one: the same words twice sound canned.
            used = {i.says for b in playing.beats for i in b.intents}
            lines = [x for x in lines if x not in used] or lines
            return replace(intent, answered_by=npc.name, says=lines[
                zlib.crc32(intent.wondered.encode()) % len(lines)])
        notes = [" ".join(n.split()) for n in re.findall(
            r"[^.!?]+[.!?]+", tabletalk.told(scene.seen))]
        hides = [h for n in scene.npcs for h in n.hides]
        notes += list(npc.knows) + [f for s in standing for f in s.facts
                                    if not _gives_away(f, hides)]
        before = [f'- asked "{i.speech}", you said: {i.says}'
                  for b in playing.beats for i in b.intents if i.says]
        voice = f" You speak like this: {npc.voice}." if npc.voice else ""
        who = f"YOU ARE {npc.name}. {npc.looks}." + (
            f" You want {npc.aims}." if npc.aims else "") + voice
        told = [who]
        system = _ANSWER
        bare = intent.note.removeprefix(f"{npc.name} knows: ")
        told.append("WHAT YOU KNOW:\n" + "\n".join(
            f"- {n}" for n in dict.fromkeys(notes)))
        if before:
            told.append("WHAT YOU HAVE ALREADY SAID. Keep to it:\n"
                        + "\n".join(before[-RECALLED:]))
        told.append(f'THEY ASK YOU: "{intent.speech}"')
        if intent.note:
            told.append(f"THE ANSWER: {bare}")
        # What is made up is checked against the whole book, pages not
        # reached included, and only `clash` reads those. What came from a
        # note is checked against what this person knows: against the book, 4
        # good answers in 16 were thrown out.
        open_, shut = printed(playing)
        record = [" ".join(x.split()) for x in (
            notes if intent.note else (
                *notes, *held, *open_, *shut, *settled(playing)))]
        mine = not intent.note and intent.unsaid != "later" and self.own(
            npc.name, intent.wondered)
        near = nearest(intent.speech.replace(npc.name.split()[0], ""),
                       list(npc.knows))[:1]
        if small:
            place = tabletalk.told(scene.seen)
            if says := self._small(npc, who, place, intent.speech, before, record):
                if playing.told is not None:
                    # So that it isn't denied later.
                    playing.told.remember(npc.name, says, where=scene.id)
            else:
                says = self._instead(playing, npc, who, intent.speech, PUT_OFFS[2], before,
                                     record, [])
            return replace(intent, says=says, answered_by=npc.name)
        if not intent.note and not mine:
            told = [who, f'THEY ASK YOU: "{intent.speech}"']
            # asked: how many guards does he keep? Nobody's note says. 78, and 23
            # of them had a note near enough to tell (`_PARTLY`).
            system = _UNSURE
            if near:
                told.append(f"WHAT YOU CAN TELL THEM: {near[0]}")
                system = _PARTLY
        for again in range(2):
            got = llm.chat(self.roles["dm"], [
                {"role": "system", "content": system},
                {"role": "user", "content": "\n\n".join(told)}], tag="answer")
            says = " ".join(got.replace('"', " ").replace("\u201c", " ")
                            .replace("\u201d", " ").split())
            # asked: why don't you just leave? It came back with "*breaks off*". 2.
            says = tabletalk.said(_unspoken(says))
            if whosays.as_another(npc.name, says):
                says = _by_name(npc.name, says)
            if system == _PARTLY:
                # It was told to add nothing and it added a ritual.
                # asked: how long will your ritual take? 5, and 2 told again.
                kept = []
                for x in re.findall(r"[^.!?]+[.!?]*", says):
                    tail = re.split(r",? but ", x, maxsplit=1)
                    if (_NOT_SURE.search(tail[0]) and len(tail) == 1) or \
                            self._compare(tail[-1], near) == _COMPARED[0]:
                        kept.append(x.strip())
                says = " ".join(kept) or "I do not know."
                if near and not self._any_same(says, near):
                    says = self._retell(who, replace(intent, note=near[0]))
                    if not _NOT_SURE.search(says):
                        says = f"I am not sure. {says}"
            elif intent.note:
                # The first sentence answers. A later one about the world has
                # to be on record; one about themselves may be their own.
                # asked: how is the man we carried back? 18.
                one, *rest = re.findall(r"[^.!?]+[.!?]*", says) or [""]
                says = " ".join([one.strip(), *(
                    x.strip() for x in rest
                    if _OWN_LINE.search(x)
                    or self._compare(x, [bare, *nearest(x, record)])
                    == _COMPARED[0])]).strip()
            else:
                # Made up, which is allowed about themselves and not about
                # the world. asked: what are those chains for? 18.
                says = " ".join(
                    x.strip() for x in re.findall(r"[^.!?]+[.!?]*", says)
                    if _OWN_LINE.search(x)
                    or len(x.split()) < 4
                    or self._compare(x, nearest(x, record)) == _COMPARED[0]
                ) or "I do not know."
            # asked: what happened to those who fell behind? It told it as a story:
            # "I said, my voice low". 0 now, so the first to try without.
            says = " ".join(x.strip() for x in re.findall(r"[^.!?]+[.!?]*", says)
                            if not re.search(r"\b(?:I said|my voice)\b", x))
            if not again and whosays.as_another(npc.name, says, intent.speech):
                # asked: is this lantern yours? "Tam has had it for years," said Tam. #2641.
                told.append(f"LAST TIME IT WENT WRONG: you are {npc.name}. Say \"I\" and "
                            "\"my\" of yourself, and not your name.")
                continue
            if says and self._tells(says, npc.hides, list(npc.knows)):
                # The writer never sees what is hidden. This reader does.
                # asked: did you wait for your escort? 2.
                says = PUT_OFFS[3]
                break
            if not again and whosays.reads_out(says, npc.voice):
                # Some are written as stage directions, and it read them out.
                # asked: which way is it to the hold? 2.
                told[0] = who.removesuffix(voice)
                continue
            # Who and how long are what it makes up, and `clash` passes them:
            # a mayor, a clan's leader, "more seasons than I can count".
            # asked: how far is it to the keep? 2.
            known = " ".join((who, intent.speech, *(
                notes if intent.note else record), intent.note))
            if _new_names(says, known) or (not mine and _times(says, known)):
                says = ("I could not tell you exactly."
                        if _HOW_MUCH.search(intent.speech) else "I do not know.")
                if again:
                    break
                continue
            # The note's own words cannot go against the record, and were
            # refused for it. asked: who is the lord here? #2199.
            if not says or (intent.note and _to_the_word(says, bare)) or (not (
                    intent.note and _stretched(says, known)) and not self.clash(
                    says, record, intent.wondered)):
                break
            # asked: who are the mages of this hall? 19 asked again, and 11 of
            # those still went against the record.
            if again:
                says = self._retell(who, intent)
        # One that already says "my" is not read out. asked: why did your clan
        # leave? #2199.
        if intent.note and (_LABEL.match(says) or (_same(says, bare) and not (
                _OWN_LINE.search(says) and not _OWN_LINE.search(bare)) and (
                _ABOUT_THEM.search(bare) or npc.name.split()[0] in bare))):
            told_ = _LABEL.sub("", self._retell(who, replace(intent, note=bare)))
            # About the speaker in the third person is worse than read out.
            # So is telling the players that they are the lord of the keep.
            # asked: what does a night here cost? 4.
            says = _LABEL.sub("", says) if re.match(
                r"(?:he|she|his|her|they|their)\b", told_, re.I) or (
                re.match(r"you\b", told_, re.I)
                and not _ABOUT_THEM.search(bare)) else told_
        if intent.note and _HE_OR_SHE.search(says) and not _OWN_LINE.search(says) \
                and not re.search(r"(?<!^)\b[A-Z][a-z]", bare) \
                and (_DID_THEY.search(intent.speech)
                     or self.own(npc.name, intent.speech)):
            # asked: was that attack your doing? It said "he" of himself. 0 now.
            says = _as_me(says) or TELLS.format(
                who=whosays.begins(npc.name), note=says)
        if whosays.as_another(npc.name, says, intent.speech):
            # asked: where is he, then? Of the one who was asked. #2433. To any other
            # question it is no answer at all. #2641.
            says = ("That is me you are asking about."
                    if whosays.asks_after(npc.name, intent.speech) else " ".join(
                        x.strip() for x in re.findall(r"[^.!?]+[.!?]*", says)
                        if not whosays.as_another(npc.name, x, intent.speech))
                    or (_from_page(npc.name, bare, intent.speech) if intent.note
                        else "I do not know."))
        elif gone := whosays.not_here(says, [
                n.name for n in playing.cast()], intent.speech):
            # asked: and the other one, is he with you? The other one was at the fire. #2433.
            says = f"{gone} is right here."
        if intent.note and not _NOT_SURE.search(bare) and all(
                _NOT_SURE.search(x) or "could not tell you" in x
                for x in re.findall(r"[^.!?]+[.!?]*", says) or [""]):
            # They hold the answer. "I do not know" over it is a lie, and
            # three in 40 were. #1917.
            # asked: how do you know where it is? 3.
            says = _from_page(npc.name, bare, intent.speech)
        if in_another_script(says):
            # asked: what do people do for fun here? It went on in Chinese from the fourth word.
            says = " ".join(x.strip() for x in re.findall(r"[^.!?\u3002]+[.!?\u3002]*", says)
                            if not in_another_script(x)) or (
                _from_page(npc.name, bare, intent.speech) if intent.note else "I do not know.")
        if not intent.note and _empty(says):
            says = self._instead(playing, npc, who, intent.speech, says, before, record,
                                 near if system == _PARTLY else [])
        return replace(intent, says=sentence(says), answered_by=npc.name)

    def for_whom(self, playing: Playing, typed: Intent, friends: list[str]) -> str:
        """Whom a typed line is meant for, where no rule says: see `meant`. #2638.

        `""` where nobody asks a model, or in a scene that runs by rules of its own.
        """
        scene = playing.scene
        line = heard.in_order(typed.speech, typed.doing).strip()
        if self.scripted or not line or scene.vignette is not None or playing.options:
            return ""
        if (line, scene.id) not in self.meant_for:
            self.meant_for[line, scene.id] = meant.whom(
                self.roles["match"], line, tabletalk.told(scene.seen),
                [f"{n.name}, {n.looks}" for n in playing.cast()], friends)
        return self.meant_for[line, scene.id]

    def small_talk(self, asks: str) -> bool:
        """Is it a small thing, which they may make up an answer to? #2639."""
        got = llm.structured(self.roles["match"], [
            {"role": "system", "content": _KIND},
            {"role": "user", "content": f"THE QUESTION: {asks}"},
        ], {"type": "object", "properties": {"kind": {
            "type": "string", "enum": list(_KINDS)}}, "required": ["kind"]})
        return got.get("kind") == _KINDS[0]

    def _small(self, npc: Any, who: str, place: str, asks: str, before: list[str],
               record: list[str]) -> str:
        """Something small of their own, or `""` when both tries brought in too much. #2639."""
        # Not what they are after, nor a voice that "names the price before the goods":
        # every answer was a deal the game can't keep.
        voice = ",".join(x for x in npc.voice.split(",") if not _FOR_SOMETHING.search(x))
        told = [f"YOU ARE {npc.name}. {npc.looks}." + (
            f" You speak like this: {voice.strip()}." if voice.strip() else ""),
            f"THE PLACE: {place}"]
        # Not where they did not know: it said the whole of that again.
        before = [x for x in before if not _NOT_SURE.search(x)]
        if before:
            told.append("WHAT YOU HAVE ALREADY SAID. Keep to it:\n"
                        + "\n".join(before[-RECALLED:]))
        told.append(f'THEY ASK YOU: "{asks}"')
        known = " ".join((who, place, asks, *before, *npc.knows))
        have = {w.lower() for w in _BIG.findall(" ".join((place, asks)))}
        for _ in range(3):
            got = llm.chat(self.roles["dm"], [
                {"role": "system", "content": _SMALL},
                {"role": "user", "content": "\n\n".join(told)}], tag="answer")
            says = tabletalk.said(_unspoken(" ".join(
                re.sub(r'["\u201c\u201d]', " ", got).split())))
            # What it said before comes back in front of the answer, and it goes on and on.
            says = whosays.new_only(says, before)
            says = " ".join(x.strip() for x in re.findall(r"[^.!?]+[.!?]*", says)[:3])
            if whosays.reads_out(says, npc.voice):
                # asked: when did you last eat? "Trips over my own feet." #2720.
                told[0] = f"YOU ARE {npc.name}. {npc.looks}."
                self.refused.append("they said how they speak")
                continue
            big = [w for w in _BIG.findall(says) if w.lower() not in have]
            if says and not big and not _empty(says) and not in_another_script(says) \
                    and not _new_names(says, known) \
                    and not whosays.as_another(npc.name, says, asks) \
                    and not self._tells(says, npc.hides, list(npc.knows)) \
                    and not self.clash(says, record, asks):
                return sentence(says)
            self.refused.append(f"a small answer: {big or says[:80]}")
            # Told nothing new, it writes the same line three times.
            told.append(f"LAST TIME IT WENT WRONG: you brought in \"{big[0]}\"." if big else
                        f'LAST TIME IT WENT WRONG: "{says}" Say something else.')
        return ""

    def _instead(self, playing: Playing, npc: Any, who: str, asks: str, says: str,
                 before: list[str], record: list[str], tried: list[str]) -> str:
        """They can't answer it, so they say so in new words and tell something they can.

        The next thing the page has them tell. With none left, and nothing said last time
        either, something small of their own: never a dead end twice running. #2639.
        """
        scene = playing.scene
        mine = [i.says for b in playing.beats for i in b.intents
                if i.says and i.answered_by == npc.name]
        used = " ".join(mine)
        line = says if says not in used else next(
            (x for x in _NO_IDEA_LINES if x not in used), _NO_IDEA_LINES[-1])
        so_far = " ".join(b.reaction for b in playing.beats)
        fresh = [k for k in dict.fromkeys((*nearest(asks, list(npc.knows)), *npc.knows))
                 if not _MUTE.search(k) and not whosays.staged(k)
                 and not _FOR_SOMETHING.search(k) and k not in playing.asides
                 and k not in tried and not _gives_away(so_far, [k])]
        for told in fresh[:2]:
            note = tabletalk.told(told)
            if note and (news := whosays.own_words(npc.name, note) or self._news(npc, note)):
                playing.asides.append(told)
                return f"{line} {news}"
        if mine and _empty(mine[-1]) and _OF_THEIR_DAY not in playing.asides and (
                own := self._small(npc, who, tabletalk.told(scene.seen), _OF_THEIR_DAY,
                                   before, record)):
            playing.asides.append(_OF_THEIR_DAY)
            return f"{line} {own}"
        return line

    def _retell(self, who: str, intent: Intent) -> str:
        """The note itself, said aloud, when both answers were refused.

        "I do not know" was said over a note that held the answer: an
        innkeeper asked where to sleep did not know. #1917.
        """
        if not intent.note:
            return "I do not know."
        got: str = llm.chat(self.roles["dm"], [
            {"role": "system", "content": _RETELL},
            {"role": "user", "content": f"{who}\n\nTHE FACT: {intent.note}"},
        ], tag="answer")
        says = tabletalk.said(" ".join(re.sub(r'["\u201c\u201d]', " ", got).split()))
        known = f"{who} {intent.note}"
        says = _unspoken(says)
        if not says or _new_names(says, known) or _times(says, known) \
                or _drags_them_in(says, intent.note) or self.clash(says, [intent.note]):
            return "I do not know."
        return says

    def own(self, name: str, asks: str) -> bool:
        """Is it about the person asked? Then they may make a little up."""
        got = llm.structured(self.roles["match"], [
            {"role": "system", "content": _OWN},
            {"role": "user", "content":
             f"THE PERSON ASKED: {name}\nTHE QUESTION: {asks}"},
        ], {"type": "object", "properties": {"about": {
            "type": "string", "enum": list(_OWNS)}}, "required": ["about"]})
        return got.get("about") == _OWNS[0]

    def _asked(self, playing: Playing, intent: Intent) -> Any:
        """Who a question is for: whoever it names, or whose note it is."""
        npcs = playing.cast() or playing.scene.npcs
        named = [n for n in npcs if re.search(
            rf"(?:^|,\s*){re.escape(n.name.split()[0])}(?=\s*[,.?!]|$)",
            intent.speech)]
        last = next((i.answered_by for b in reversed(playing.beats)
                     for i in b.intents if i.answered_by), "")
        was = next((n for n in npcs if n.name == last or (
                    not last and playing.beats
                    and n.name in playing.beats[-1].reaction)), None)
        if named and was and whosays.talked_about(intent.speech, named[0].name):
            return was      # "And what of Tam, is he with you?" #2433
        if named:
            return named[0]
        for text in (intent.wondered.rpartition("(put to ")[2]
                     if "(put to " in intent.wondered else "", intent.note):
            for n in npcs:
                if text and text.startswith(n.name.split()[0]):
                    return n
        return next((n for n in npcs if n.name == last), npcs[0])

    def _tells(self, says: str, hides: list[str], knows: list[str]) -> bool:
        """Does it let out something this person is hiding?

        What the author lets them say is not let out, however near it is.
        """
        return any(self._compare(line, [h]) == _COMPARED[0]
                   and not (knows and self._compare(line, knows) == _COMPARED[0])
                   for h in hides
                   for line in re.findall(r"[^.!?]+[.!?]*", says))

    def _compare(self, line: str, record: list[str]) -> str:
        shown = "\n".join(f"- {f[:300]}" for f in dict.fromkeys(record))
        return str(llm.structured(self.roles["match"], [
            {"role": "system", "content": _RECORD},
            {"role": "user", "content":
             f"THE RECORD:\n{shown}\n\nTHE NEW LINE: {line.strip()}"},
        ], {"type": "object", "properties": {
            "record_line": {"type": "string"},
            "verdict": {"type": "string", "enum": list(_COMPARED)}},
            "required": ["record_line", "verdict"]}, tag="keep").get("verdict"))

    def _any_same(self, says: str, record: list[str]) -> bool:
        return any(self._compare(re.split(r",? but ", x, maxsplit=1)[-1], record)
                   == _COMPARED[0] for x in re.findall(r"[^.!?]+[.!?]*", says))

    def clash(self, says: str, record: list[str], about: str = "") -> bool:
        """Does any of this go against what is on record? `about`: what it answers."""
        near = nearest(f"{about} {says}", record)
        whole = onrecord.shown(near, record)
        for line in re.findall(r"[^.!?]+[.!?]*", says):
            if whole and _could_clash(line, near):
                wrong = onrecord.against(self.roles["match"], line, whole)
                if wrong is None:       # no odds from this one, so the form it was before
                    wrong = self._compare(line, near) == _COMPARED[1]
                if wrong:
                    return True
        return False

    def _fits(self, note: str, asks: str) -> bool:
        """Does this note answer the question at all? 0 of 14 that do not got
        through, and 4 of 25 that do were turned away. #1917.
        """
        got = llm.structured(self.roles["match"], [
            {"role": "system", "content": _FITS},
            {"role": "user", "content":
             f"THE QUESTION: {asks}\n\nTHE NOTE: {note[:400]}"},
        ], {"type": "object", "properties": {
            "wants": {"type": "string"}, "told": {"type": "string"},
            "verdict": {"type": "string", "enum": list(_FIT)}},
            "required": ["wants", "told", "verdict"]})
        return got.get("verdict") == _FIT[0]

    def _which(self, notes: list[str], asks: str) -> int:
        """The number of the note that answers, from 1. 0 for none."""
        if not notes:
            return 0
        listed = "\n".join(f"{n}. {x[:400]}" for n, x in enumerate(notes, 1))
        got = llm.structured(self.roles["match"], [
            {"role": "system", "content": _PICK},
            {"role": "user",
             "content": f"NOTES:\n{listed}\n\nTHE QUESTION: {asks}"},
        ], {
            "type": "object",
            "properties": {"note": {
                "type": "string",
                "enum": [str(n) for n in range(1, len(notes) + 1)] + ["none"],
            }},
            "required": ["note"],
        }).get("note", "none")
        return int(got) if str(got).isdigit() else 0

    def react(self, playing: Playing, intents: list[Intent],
              rulings: list[Ruling],
              recalled: list[Recalled] | None = None,
              standing: list[Standing] | None = None) -> str:
        if self.scripted:
            facts = [r.fact for r in rulings if r.fact and not r.exit]
            facts += [r.fact for r in (recalled or []) if r.knew and not r.mine]
            return " ".join(facts) if facts else "The moment passes."
        scene = playing.scene
        # **People answer on a form, one line each.** The free paragraph below is
        # for a challenge, a quarrel in the party and a place with nobody in it.
        if scene.vignette is None:
            typed = [i for i in intents if not i.played]
            if typed and all(i.looks for i in typed) and not any(
                    r.affordance and r.affordance != "none" for r in rulings):
                return self.sees(playing, typed)
            if playing.cast() and not playing.options and not any(i.looks for i in typed):
                return self.people_say(
                    playing, intents, rulings, recalled or [], standing or [])
            return self.place_says(playing, intents, rulings, standing or [])
        # **Only the people answering reach the prompt.** The rest are
        # in the scene and are not in the list, because a name in the
        # list gets a line. #850.
        speaking = set(self.answers(playing, intents))
        cast = [n for n in playing.cast() if n.name in speaking] \
            or list(playing.cast())[:1]
        who = [
            f"{n.name}" + (f": wants {n.aims}." if n.aims else ":")
            + (f" Is {n.looks}." if n.looks else "")
            + (f" Speaks {n.voice}." if n.voice else "")
            + ("" if not n.knows else " May say: "
               + "; ".join(unsaid_last_beat(playing, n.knows)))
            for n in cast
        ]
        # `hides` is not here and never is. See `module.Npc`.
        #
        # **`seen`, not `brief`, and that reverses what #805 decided.** The
        # reasoning there was that this reader *is* the DM, so it should have
        # the DM's text. Playing it refuted that in one scene: handed a brief
        # saying the friendly patron is not what he appears, the model put
        # the line in a gate sergeant's mouth and told the player, in the
        # opening conversation, that he is "a genial sort, but not what he
        # seems."
        #
        # The mistake was treating "the DM" as a reader. **Everything this
        # call produces is shown to the player**, so it is a writer of
        # player-facing text and the secrets have no business in its prompt
        # -- the same reasoning `Npc.hides` already rests on, which this
        # reader was routing around. A secret withheld from one field and
        # handed over in the field beside it is not withheld. #829.
        #
        # So **no prompt in this file gets `brief`.** It stays what a person
        # reading the module reads. What the DM needs to stay in character --
        # who is here, what they want, what they may say -- is below, and is
        # written for exactly that.
        # **The scene's text on the opening beat only, and a detail after
        # that.** Camille, playing: *"I'm still seeing some repetition ...
        # [the host] said (again) that I can ask around about his
        # reputation."* The block was in every beat's prompt, so a
        # one-time offer written into the prose was re-read by the model
        # every beat with nothing recording that it had been made.
        #
        # Measured on the finished chapter, verbatim repetition was
        # essentially zero -- 0 four-word phrases across three or more
        # replies -- so this is **topic recurrence**, and the cause is
        # structural rather than the model failing. The book's own model
        # is an opening description plus a pool consumed as the scene
        # runs, so a spent detail *leaves the prompt* and a one-time offer
        # stops being re-made because it is not there to read.
        #
        # `recent()` carries the situation after beat one, which is what
        # the text was standing in for. #936.
        told = [] if playing.beats else [f"THE SCENE: {scene.seen}"]
        told += _one_detail(playing)
        if who:
            told.append("WHO IS HERE:\n" + "\n".join(who))
        # **A fight the party has not chosen has not started**, said every
        # beat until it does. Without it the DM had somebody attack in 6 of
        # 35 such scenes, before any dice. #1881.
        if any(a.id == START_FIGHT for a in scene.affordances) and not any(
                r.affordance == START_FIGHT or r.affordance.startswith(SETS_OFF)
                for r in rulings):
            told.append(CALM)
        if playing.resting:
            told += dict.fromkeys(playing.resting.values())
        # **A vignette's framing, every beat and not only the opening one.**
        # The opposite call from `THE SCENE` one block up, and for the
        # opposite reason: that text contains one-time offers, which is why
        # it is spent. A conflict and two goals are the *standing* state of
        # the scene -- forgetting them after beat one is how a conflict
        # scene becomes a chat -- and they carry nothing that can be
        # re-offered.
        if scene.vignette is not None:
            told.append(
                "THE CONFLICT in this scene, and what each side wants. Keep"
                " the pressure on it; do not resolve it for them:\n"
                f"  {scene.vignette.conflict}\n"
                + "\n".join(f"  {side.name} wants: {side.goal}"
                            for side in scene.vignette.sides))
            if playing.stalled:
                # *"nudge the proceedings along by suggesting a new argument
                # or negotiating position that one or the other side might
                # adopt."* A suggestion, which is why it is phrased as
                # something somebody here raises rather than as a fact: the
                # standing rule in this file is that nothing the model
                # writes becomes true.
                told.append(
                    "THEY ARE REPEATING THEMSELVES -- both sides have"
                    " restated the position they already took. Do not"
                    " summarise the argument again. Put ONE new argument or"
                    " offer into somebody's mouth that one side might take"
                    " up: a concession, a price, a thing neither of them has"
                    " weighed yet.")
        # **A challenge's attemptables, every beat, and the reasoning is
        # the vignette branch's one line for line.** #1145.
        #
        # `THE SCENE` is withheld after beat one because it holds one-time
        # offers. A **roleplay** scene survives that: `WHO IS HERE` and a
        # vignette's conflict are re-sent every beat and keep the model
        # where it is. A challenge has neither -- no npcs, no vignette --
        # so after beat one the DM held a spent detail, `recent()`, and
        # nothing at all that said where it was.
        #
        # Measured by playing the chapter-1 challenge with a live model:
        # beat one was on-scene, and beats two, three and four narrated a
        # **door**. There is no door in that room and nobody mentioned
        # one.
        #
        # These carry nothing re-offerable, which is the test the vignette
        # branch states for itself: an attemptable is a description of an
        # action, not an offer that gets consumed. `playing.options` is
        # non-empty only on the challenge path (`run._challenge_options`),
        # so this selects it without asking about `scene.kind`.
        if playing.options:
            told.append(
                "WHAT CAN BE ATTEMPTED here, and it is the whole of what"
                " this scene is about. Write about these things and the"
                " room they are in; do not invent somewhere else for them"
                " to be:\n"
                + "\n".join(f"  {a.what or a.id}"
                            for a in playing.open_affordances()))
        # **An intent that matched nothing changes nothing**, and the DM
        # has to be told which those were. It was not, and the result was
        # that the one thing this layer refuses -- the model deciding what
        # is true -- came back in through the door marked "reaction":
        #
        #   "I fly up to the rafters"  ->  "Well done, my friend. Up there,
        #                                   you can keep an eye on the place."
        #
        # A 1st-level fighter granted flight, in prose, with no roll and no
        # affordance. "I set the tavern on fire" was likewise treated as
        # having happened and then waved away. The matcher had answered
        # `none` to all of it, correctly; `none` means *no dice*, and
        # nothing downstream read it as *no effect*.
        nothing = {
            r.slot for r in rulings
            if not r.affordance or r.affordance == "none"
        } | {i.slot for i in intents
             if not any(r.slot == i.slot for r in rulings)}
        # It has an answer, above. "It did not work" beside "it will" is two.
        nothing -= set(playing.resting)
        # A question is not an attempt that failed. Marked as one, it was
        # met with a refusal.
        nothing -= {i.slot for i in intents if i.asks or i.says or i.looks}
        mine = [i for i in intents if not i.played]
        theirs = [i for i in intents if i.played]
        def mark(i: Intent) -> str:
            return f"{i}" + ("   [ATTEMPTED ONLY]" if i.slot in nothing else "")

        ruled = {r.slot: r for r in rulings}

        def gist(i: Intent) -> str:
            """What a player intent was trying, and what it got.

            **The RULING, not the affordance's label.** Step 1 of
            `plans/20261210-dm-arms.md` sent `Affordance.what` and measured
            `covered` 21.7% -> 15.9%, below the worst baseline seed, while
            hitting its own target exactly. The diagnosis on the plan is
            that `what` is the module's *generic* phrasing -- "ask about the
            people who went missing" -- where the typed sentence was
            specific, so the DM had less to answer.

            A ruling's `fact` is what the dice actually settled and is
            already canon, so it carries the specificity back without
            carrying the player's voice. Where the roll was lost there is no
            fact, and the honest line is that they tried and it did not
            land.

            **Known confound, stated before the arm ran.** The fact is also
            in `WHAT IS NOW TRUE`, so this hands it over twice. A rise in
            `covered` could therefore be emphasis rather than comprehension
            -- which is exactly the pair `#809` built `echo` for: if
            coverage rises and echo rises with it, the DM is copying a line
            it was shown twice.

            `"none"` is the common case -- 3 of 7 beats in manual play --
            and is said plainly rather than dressed up: an intent the
            matcher could not place is a real event the DM has to react to,
            and pretending it matched something would invent a ruling.
            """
            aid = getattr(ruled.get(i.slot), "affordance", "none")
            asked = ANSWERED.format(
                name=i.name, who=i.answered_by, says=i.says) if i.says else (
                KNOWN if i.answer else LATER
                     ).format(
                name=i.name, asks=i.asks, note=i.answer,
                about=i.about or "something",
                dodge=DODGES[zlib.crc32(i.asks.encode()) % len(DODGES)]
                .format(name=i.name)) if i.asks or i.says else ""
            if asked and aid == "none":
                return asked
            tail = "   [ATTEMPTED ONLY]" if i.slot in nothing else ""
            if aid == "none" and i.slot in playing.resting:
                return f"  {i.name}: asked to rest, which is answered above"
            if aid == "none":
                return (f"  {i.name}: something this scene has no answer "
                        f"for -- react to them, invent nothing{tail}")
            # **The attempt AND the outcome**, because either alone is
            # wrong. The label alone is what Step 1 sent and it is generic.
            # The fact alone reads as the intent -- a first draft rendered
            # a LOST roll as "tried for -- nobody wants to be the one who
            # said it", which says they were trying for the failure.
            # `Ruling.fact` is the outcome whichever way the dice went.
            aff = playing.affordance(aid)
            what = (getattr(aff, "what", "") or "").strip() if aff else aid
            got = ruled.get(i.slot)
            fact = (getattr(got, "fact", "") or "").strip() if got else ""
            line = f"  {i.name}: tried to {what}"
            line = f"{line} -- {fact}{tail}" if fact else f"{line}{tail}"
            return f"{line}\n{asked}" if asked else line

        # **The player's own sentence is not handed over at all**, and
        # that reverses what this block used to do. It supplied the typed
        # line under a heading reading *"already on their screen, do not
        # rewrite"* -- and it was rewritten: measured at 3 of 12 beats on
        # one playthrough and 1 of 7 on another, including a speech put in
        # a fighter's mouth that the player never typed.
        #
        # `story/CLAUDE.md` has the rule and this reader was the exception
        # to it: *"A secret is withheld from a prompt, never forbidden in
        # one. A 7B told a secret and told not to tell it is one unlucky
        # sample from telling it."* The field **beside** this one already
        # obeys it -- a player's own recall is deliberately not supplied,
        # for the stated reason that handing it over "would get it
        # paraphrased into somebody else's mouth". Same hazard, same fix,
        # finally applied to the same side.
        #
        # **But the DM still has to know the player acted.** Dropping the
        # block outright reproduces the fault the `if not intents` branch
        # below exists for: a beat with nothing about the party drew an
        # answer to a proposal nobody had made. And it would fire often --
        # 3 of 7 beats in manual play matched no affordance at all.
        #
        # So what goes over is the **scene's own wording for what was
        # tried**, never the player's: `Affordance.what` is authored module
        # text and is already canon, where the typed sentence is the
        # player's voice. That is the same shape as everything else on this
        # path -- a roll reaches the DM as a word from a closed set and
        # never as a total.
        if mine:
            told.append(
                "THE PLAYER acted this beat. What they were trying, in the "
                "scene's own words -- their sentence is on their screen "
                "and is not yours to write:\n"
                + "\n".join(gist(i) for i in mine))
            if any(i.asks for i in mine):
                told.append(NOT_YOURS)
        if theirs:
            told.append(
                "THE COMPANIONS -- not shown to anybody, write these into "
                "your paragraph:\n" + "\n".join(mark(i) for i in theirs))
        # **Only a companion's recall is the DM's to deliver.** What the
        # player themselves remembered is printed to them directly, in
        # their own second person -- handing it here would get it
        # paraphrased into somebody else's mouth, which is the fault the
        # `[ATTEMPTED ONLY]` split already exists for one row up.
        theirs_known = [r for r in (recalled or [])
                        if r.knew and not r.mine]
        if theirs_known:
            told.append(
                "WHAT A COMPANION KNOWS, unprompted. Have them say it, in "
                "their own words, as part of your paragraph:\n"
                + "\n".join(
                    f"- {r.knew[0][1]} knows: {r.fact}" for r in theirs_known))
        # **Nobody spoke, so there is nothing to answer.** With the
        # scripted input exhausted, a beat with no intents at all still
        # drew "I appreciate your enthusiasm, but I insist we wait until
        # morning" -- an answer to a proposal nobody had made. The prompt
        # listed no party lines and said nothing about their absence, and
        # the model filled the gap, which is what it does with a gap.
        if not intents:
            told.append(
                "NOBODY IN THE PARTY SAID OR DID ANYTHING this beat. Do "
                "not answer them, do not thank them, do not agree or "
                "refuse -- there is nothing to answer. Write what the "
                "people here do in the silence: wait, fill it, press, lose "
                "patience, turn to something else.")
        # **What is already true about what they asked about.** Camille's
        # ruling is that inventing is wanted and contradicting is not, so
        # the record is supplied rather than the restraint requested: a DM
        # holding the two sentences the page prints about a missing man
        # does not write him dead.
        # **Where the challenge stands, after this beat's check.** The one
        # thing a challenge beat has that a roleplay beat does not: a
        # direction. Without it a success and a failure read the same --
        # the DM is handed the `Try` prose for the result and nothing about
        # whether the party is nearer the goal or nearer the cost, so the
        # scene becomes a sequence of unrelated moments.
        #
        # **The stake is announced and the scaffolding is not**, which is
        # `#1767`'s reading of the published advice: the tally, the DCs and
        # the totals stay out, and what the party can feel stays in.
        # `challenge.standing` is where the wording lives, because this
        # module knows nothing about bands or tallies and should not start.
        # **"Notes for you, never a line to print"**, because the first
        # version was printed: the model ended a player-facing paragraph
        # with the standing sentence verbatim. `challenge.standing` carries
        # the other half of that fix -- it now speaks to the writer rather
        # than about the world -- and this heading says which of the two
        # kinds of thing in this prompt it is.
        if playing.standing_now:
            told.append(
                "WHERE THIS LEAVES THEM -- notes for you, never a line to "
                "print. Write the direction into the picture rather than "
                "stating it:\n"
                + playing.standing_now)
        if standing:
            told.append(
                "WHAT THEY ASKED ABOUT. Anything listed as already true is "
                "fixed and you may not contradict it; you may add to it:\n"
                + "\n".join(f"  {st}" for st in standing))
        if nothing:
            # **"Show them trying" is an invitation to write the player**,
            # and it was taken: typing "(I wait and eat.)" came back as the
            # Fighter gripping the table, narrowing their eyes, and saying
            # "I ain't trustin' this banker no more than I trust a snake in
            # the grass" -- a speech and a hostile action from two words of
            # input. Nothing in the prompt licensed that except this
            # sentence, which asked for exactly it.
            #
            # So the instruction splits the way everything else about the
            # two kinds of party member already does: for a companion the
            # DM writes the attempt, for the person at the keyboard it
            # writes only what they meet.
            #
            # **Unmeasured, deliberately recorded as such.** Three attempts
            # at a detector failed: a judge got both of its own controls
            # wrong twice, and an enum over "who acts" managed 3 of 4 --
            # calling "the host sets down his cup and waits" an action by
            # the Fighter. An exact search for the character's name cannot
            # tell narration from an NPC addressing them, which is wanted.
            # So this ships on one observed fault and three precedents in
            # this same prompt where the player/companion split did hold,
            # and the next playthrough is the evidence.
            told.append(
                "[ATTEMPTED ONLY] means it did not work and nothing in the "
                "world changed. Write only what they MEET -- a refusal, an "
                "obstacle, somebody's reaction, or simply that it does not "
                "happen. Never show it succeeding.\n"
                "For THE PLAYER, do not write what their character does or "
                "says at all, not even the attempt: they typed it and it is "
                "on their screen. Write the world's answer to it.")
        # **Unattributed, and that is a fix.** Labelling each fact with the
        # party member who earned it -- "Pike: she adds a map to the fee" --
        # read to the model as *Pike* doing it, and the DM duly wrote a line
        # and an action for a party member, which the prompt forbids in as
        # many words. A fact is a thing that is now true, not a thing
        # somebody did.
        # **The manner, beside the fact.** The DMG's complaint is that a
        # table describing events in rules terms has thrown away narration
        # material the dice already produced -- so a ruling that was close
        # says so, in one word from `MARGINS`, and the model has something
        # to write *how* from. The arithmetic itself is still withheld: a
        # margin is not a truth claim, a d20 is not either, and handing
        # over "total=25 vs 12" invites the model to quote it back. #943.
        facts = _now_true(rulings)
        told.append(
            "WHAT IS NOW TRUE. **The player has already been shown these "
            "in plain words.** Do not restate them and do not explain "
            "them. Write what the people here say and do in the light of "
            "them -- a reaction, a change of manner, what somebody does "
            "next. Add nothing beyond them.\n"
            "The last clause of each line is **how narrowly it went**. "
            "Write that into the picture -- a hand that almost closed, a "
            "guard who nearly did not look up:\n"
            + "\n".join(f"- {f}" for f in facts)
            if facts else
            "NOTHING NEW IS TRUE." if any(i.asks for i in intents) else
            "NOTHING NEW IS TRUE. Nobody learnt anything; react only."
        )
        # **One prompt, two transports.** #931. The messages are built
        # once and handed to whichever path is wanted, because
        # `story/CLAUDE.md` records a reflow of identical words flipping
        # this model 5 of 5 -- so a streaming branch that assembled its
        # own copy would be a different prompt wearing the same text.
        asked = [
            {"role": "system", "content": _DM},
            {"role": "user", "content": "\n\n".join(told)},
        ]
        # **What this call was handed, and what was kept back.** Only the
        # code that assembles the prompt knows this, which is why it is
        # recorded here rather than derived later: `scripts/beats.py`
        # re-derived it and was wrong five separate ways -- it counted facts
        # the DM never saw, could not tell a withheld line from a licensed
        # one, and scored the adventure's own cast as inventions. Every one
        # of those was the scorer guessing at what this function knows.
        #
        # Built only when something is capturing, so an ordinary session
        # pays nothing for it.
        supplied = None
        if llm.capturing():
            supplied = {
                "scene": scene.id,
                "beat": len(playing.beats) + 1,
                "facts": [r.fact for r in rulings if r.fact],
                "recalled": [r.fact for r in (recalled or [])
                             if r.knew and not r.mine],
                # The two halves a scorer cannot see from the outside.
                "withheld_recalled": [r.fact for r in (recalled or [])
                                      if r.fact and (not r.knew or r.mine)],
                # `cast` is the `Npc` objects actually in the prompt;
                # `speaking` is only their names.
                "licensed": [line for npc in cast for line in npc.knows],
                "hidden": [line for npc in playing.cast()
                           for line in npc.hides],
                "here": sorted(speaking),
                "declared": [i.slot for i in intents],
            }
        speak = llm.stream if self.phases is not None else llm.chat
        text = (speak(self.roles["dm"], asked, self.phases,
                      tag="dm", supplied=supplied)
                if self.phases is not None
                else speak(self.roles["dm"], asked,
                           tag="dm", supplied=supplied)).strip()
        # Same catch as `declare`, same single re-ask, same reason.
        if in_another_script(text):
            text = (speak(self.roles["dm"], asked, self.phases,
                          tag="dm", supplied=supplied)
                    if self.phases is not None
                    else speak(self.roles["dm"], asked,
                               tag="dm", supplied=supplied)).strip()
            if in_another_script(text):
                self.spend.note("dm", ok=False)
                return "The moment passes."
        self.spend.note("dm", ok=bool(text))
        return _whole(text) or "The moment passes."


    def people_say(self, playing: Playing, intents: list[Intent],
                   rulings: list[Ruling], recalled: list[Recalled],
                   standing: list[Standing], *, only: str = "", just: str = "") -> str:
        """What the people here do and say back, each under their own name. #2354.

        Several who answer are written one at a time (`only`), each from what they want
        themselves and what was `just` said aloud: in one call every line came from a
        model that had read everybody's aims. #2653.

        Each line is read by `whosays.wrong` and `clash`. One that fails is asked for
        again with the reason, once. After that the page's own words are used.
        """
        scene, here = playing.scene, playing.cast()
        chosen = [only] if only else self.answers(playing, intents)
        # By name, so three people who are all "the guard" are one voice: asked for one by
        # name they came back as three, without end. #2750.
        cast = list({n.name: n for n in reversed(here) if n.name in chosen}.values())[::-1] or (
            list(here)[:1])
        if len(cast) > 1:
            for n in cast:
                just += " " * bool(just) + self.people_say(
                    playing, intents, rulings, recalled, standing, only=n.name, just=just)
            return just
        if any(_MUTE.search(k) for n in cast for k in n.knows):
            return SILENT.format(who=whosays.begins(cast[0].name))
        so_far = " ".join(b.reaction for b in playing.beats)
        told = [f"THE SCENE: {tabletalk.told(scene.seen)}"]
        if any(a.id == START_FIGHT for a in scene.affordances) and not any(
                r.affordance == START_FIGHT or r.affordance.startswith(SETS_OFF)
                for r in rulings):
            told.append(CALM)
        fresh: dict[str, list[str]] = {}
        tell: dict[str, str] = {}
        new_here = playing.strangers()
        typed = [x for i in intents if not i.played for x in (i.speech, i.doing) if x]
        for n in cast:
            fresh[n.name] = [k for k in n.knows
                             if not _gives_away(so_far, [k]) and not _MUTE.search(k)]
            # One thing a time, and the nearest to what the player said. Handed the
            # whole list they told none of it and talked about the weather.
            tell[n.name] = "" if just else tabletalk.told(next(iter(
                nearest(" ".join(typed or [i.speech for i in intents]), fresh[n.name])
                or fresh[n.name]), ""))
            told.append("\n".join(x for x in (
                f"WHO ANSWERS: {n.name}" + (f", {n.looks}" if n.looks else ""),
                f"  wants: {n.aims}" if n.aims else "",
                f"  speaks like this: {n.voice}" if n.voice else "",
                "  has never met them, and has just given them this name"
                if n.name in new_here else "",
                "  has told them already: " + "; ".join(
                    k for k in n.knows if k not in fresh[n.name])
                if len(fresh[n.name]) < len(n.knows) else "",
            ) if x))
        if playing.party:
            told.append("THE PARTY, who are being spoken to: " + "; ".join(
                f"{name}, {what}" for name, what in playing.party.items()))
        if mine := playing.recent():
            told.append("WHAT WAS SAID BEFORE:\n" + mine)
        elif playing.carried:
            told.append(f"BEFORE THIS: {playing.carried}")
        did = {r.slot for r in rulings if r.affordance and r.affordance != "none"}
        helper = " and ".join(i.name for i in intents if i.slot in playing.asked_to)
        now = [f'{i.name} asks {helper}, of the party: "{i.speech or i.doing}"'
               if helper and not i.played else f"{i.name} " + "; ".join(x for x in (
            f'says: "{i.speech}"' if i.speech else "",
            f"{'does' if i.slot in did else 'tries'} this: {i.doing}" if i.doing else "")
            if x)
            for i in intents if not i.says and (
                i.speech or not i.played or i.slot in playing.asked_to)]
        if any(not i.played for i in intents):
            first = helper or next(i.name for i in intents if not i.played)
            now.append(f"They answer {first} before anybody else.")
        told += dict.fromkeys(playing.resting.values())
        if standing:
            told.append("TRUE ABOUT WHAT THEY SPOKE OF, and you do not contradict it:\n"
                        + "\n".join(f"  {st}" for st in standing))
        if theirs := [r for r in recalled if r.knew and not r.mine]:
            told.append("ONE OF THE PARTY KNEW THIS, and has said it:\n" + "\n".join(
                f"- {r.knew[0][1]} knows: {r.fact}" for r in theirs))
        if facts := _now_true(rulings):
            told.append(FOUND_OUT + "\n".join(f"- {f}" for f in facts))
        # A prisoner let out went on begging for it: only what came of this line was told. #2658.
        if done := dict.fromkeys(r.fact for b in playing.beats for r in b.rulings
                                 if r.won and r.fact and not r.exit):
            told.append("DONE EARLIER IN THIS TALK, and still so:\n"
                        + "\n".join(f"- {f}" for f in done))
        told += _one_detail(playing)
        told.append("WHAT THE PARTY JUST SAID AND DID. What somebody only tries has "
                    "changed nothing:\n" + "\n".join(now) if intents else
                    "NOBODY IN THE PARTY SAID OR DID ANYTHING. They wait to hear more.")
        if just:
            told.append(f"JUST SAID IN ANSWER, by somebody else here:\n{just}")
        everybody = [n.name for n in here]
        record = re.findall(r"[^.!?]+[.!?]+", tabletalk.told(scene.seen))
        kept: dict[str, tuple[str, str]] = {}
        why: dict[str, str] = {}
        if self.phases is not None:
            self.phases("content", "")
        for _ in range(2):
            asked = [n for n in cast if n.name not in kept]
            if not asked:
                break
            more = [f"LAST TIME IT WENT WRONG: {x}." for x in dict.fromkeys(why.values())]
            got = llm.structured(self.roles["dm"], [
                {"role": "system", "content": whosays.SYSTEM},
                {"role": "user", "content": "\n\n".join((*told, *more))},
            ], whosays.schema([n.name for n in asked]), tag="dm")
            self.spend.note("dm", ok=bool(got.get("lines")))
            for row in got.get("lines", ()):
                npc = next((n for n in asked if n.name == row.get("who")), None)
                if npc is None or npc.name in kept:
                    continue
                does, says = whosays.clean(
                    npc.name, str(row.get("does", "")), str(row.get("says", "")))
                says = tabletalk.said(says)
                held = [*record, *npc.knows, npc.aims, npc.looks]
                near = nearest(says, held)
                if does and (whosays.did(does, so_far) or (
                        "beard" in does and "beard" not in npc.looks)):
                    does = ""
                own = [*npc.knows, npc.aims, npc.looks]
                why[npc.name] = (
                    "it was in another alphabet" if in_another_script(does + says)
                    else whosays.wrong(
                        npc.name, does, says, voice=npc.voice, here=everybody,
                        knows=" ".join((scene.seen, *own, *playing.learnt, *typed,
                                        so_far)),
                        party=playing.party, sorts=self.sorts,
                        before=[b.reaction for b in playing.beats], typed=typed)
                    or ("it gave away what they keep to themselves"
                        if _gives_away(says, list(npc.hides)) else "")
                    or (f"it went against what is true: {' '.join(near[:3])}"
                        if says and self.clash(says, held) else ""))
                if why[npc.name]:
                    self.refused.append(why[npc.name])
                else:
                    kept[npc.name] = does, says
                    del why[npc.name]
        # **And the one who answers tells them something**, one thing an exchange.
        # Handed its notes with the rest, a 7B told none of them; with a box of their
        # own on the form it wrote about something else. This call does only that.
        after = ""
        first = cast[0].name
        if news := tell[first]:
            news_told = whosays.own_words(first, news) or (
                "" if whosays.staged(news) else self._news(cast[0], news))
            if news_told:
                does, says = kept.get(first, ("", ""))
                kept[first] = does, self._and_tells(says, news, news_told)
            else:
                # Told as the story goes on, it may still be a clue.
                after = sentence(news) if whosays.about_them(first, news) else TELLS.format(
                    who=whosays.begins(first), note=sentence(news))
        # Whoever the party has not met says their name. Asked to, a 7B did not.
        for name, (does, says) in kept.items():
            if name in new_here and name.split()[0] not in " ".join((says, *typed)):
                kept[name] = does, f"I am {name}. {says}".strip()
        if playing.met is not None:
            playing.met |= {*kept, *([first] if after else ()), *(
                n.name for n in here if n.name.split()[0] in scene.sets)}
        out = [whosays.shown(name, *line) for name, line in kept.items()]
        out += [after] if after else []
        self.fell_back += not kept
        return " ".join(out) or f"{whosays.begins(first)} waits for you to go on."

    def sees(self, playing: Playing, typed: list[Intent]) -> str:
        """What a hero sees who looks at something and wonders about it. #2638.

        From what the players have been told of the place. Where that is silent, something
        small. **Where the book has an answer they have not reached, they can't tell**: the
        model is not shown it, and nothing is made up over it.
        """
        scene = playing.scene
        words = " ".join(x for i in typed for x in (i.speech, i.doing) if x)
        asks = "; ".join(i.looks for i in typed)
        hides = [h for n in scene.npcs for h in n.hides]
        open_, shut = printed(playing)
        seen = re.findall(r"[^.!?]+[.!?]+", tabletalk.told(scene.seen))
        # What earlier looks found, and not the talk: shown that, it went on with it.
        mine = playing.told.find(scene.name or scene.id) if playing.told else None
        looked = [f.text for f in mine.facts] if mine else []
        true = [" ".join(x.split()) for x in dict.fromkeys(
            (*seen, *(tabletalk.told(d) for d in scene.details), *playing.learnt,
             *(x for x in open_ if not _gives_away(x, hides)), *looked)) if x.strip()]
        kept = [*hides, *shut, *(tabletalk.told(k) for n in scene.npcs for k in n.knows)]
        near = nearest(words, kept)
        # The book's own line on the thing they look at, if it has one. #2638.
        # asked: I peek in, anyone moving? "Nothing stands out", in a house on fire.
        # Asked what it smells of, the way it looks is no answer.
        sense = next((x for x in (_HEARS, _SMELLS) if x.search(words)), None)
        plain = next((sentence(x) for x in nearest(words, seen)
                      if sense is None or sense.search(x)), "")
        if (got := self._which(near, asks)) and self._fits(near[got - 1], asks):
            return plain or "You can't tell that from here."
        told = [f"THE PLACE: {tabletalk.told(scene.seen)}"]
        if about := [x for x in dict.fromkeys((*nearest(words, true), *looked[-3:]))
                     if x not in seen]:
            told.append("ALSO TRUE THERE:\n" + "\n".join(f"- {x}" for x in about))
        told.append(f"THE PLAYER LOOKS, AND WONDERS: {words}")
        known = " ".join((scene.seen, *true, words))
        # By the place, and not by what was typed: "any footprints?" is no word that there are.
        have = {w.lower() for x in (_BIG, _CLUE) for w in x.findall(" ".join((scene.seen, *true)))}
        check: dict[str, Any] = {
            # "Faded" is a colour here, and nothing that has just happened.
            "place": f"{known} faded worn crumbling", "typed": [words], "notes": "",
            "party": list(playing.party),
            "kinds": list(playing.party.values())}

        crowd = _CROWD.search(" ".join((scene.seen, *true)))

        def amiss(line: str) -> str:
            big = [w for x in (_BIG, _CLUE) for w in x.findall(line) if w.lower() not in have
                   and not (crowd and _OF_A_CROWD.match(w))]
            return ("it was in another alphabet" if in_another_script(line) else
                    f'you brought in "{big[0]}"' if big else
                    "you brought in a name" if _new_names(line, known) else
                    whosays.amiss(line, **check) or
                    ("you said what it means" if _MEANS.search(line) else "") or
                    ("you wrote what the hero does" if _MOVES.search(line)
                     and not _MOVES.search(words) else ""))

        why = ""
        for _ in range(3):
            more = [f"LAST TIME IT WENT WRONG: {why}."] if why else []
            made = llm.structured(self.roles["dm"], [
                {"role": "system", "content": _SEES},
                {"role": "user", "content": "\n\n".join((*told, *more))},
            ], whosays.HAPPENS, tag="dm")
            happens = tabletalk.said(" ".join(str(made.get("happens", "")).split()))
            self.spend.note("dm", ok=bool(happens))
            why = amiss(happens)
            if why:
                # One sentence too many, and the first answered it: the good one is kept.
                parts = [x.strip() for x in re.findall(r"[^.!?]+[.!?]*", happens)]
                if len(parts) > 1 and not amiss(parts[0]):
                    happens, why = parts[0], ""
            if not why and self.clash(happens, [*true, *kept], words):
                why = "it went against what is true there"
            if not why:
                if playing.told is not None:
                    # So that the next look finds it as it was.
                    playing.told.remember(scene.name or scene.id, happens, where=scene.id,
                                          kind="place")
                return sentence(happens)
            self.refused.append(why)
        self.fell_back += 1
        # asked: can I hear anything outside? "You look closely". #2638.
        return plain or (
                "You listen, and hear nothing out of the ordinary." if _HEARS.search(words) else
                "You smell nothing out of the ordinary." if _SMELLS.search(words) else
                "You look closely, and nothing about it stands out.")

    def _and_tells(self, says: str, note: str, news: str) -> str:
        """What they say, and then the news: not twice, and not after denying it. #2642."""
        parts = [x.strip() for x in re.findall(r"[^.!?]+[.!?]*", says)]
        near = [x for x in parts if whosays.touches(x, note)]
        denied = [x for x in near if whosays.denies(x)]
        if near and not denied and (has_told(says, note) or self._any_same(
                " ".join(near), [note])):
            return says
        return " ".join((*(x for x in parts if x not in denied), news)).strip()

    def place_says(self, playing: Playing, intents: list[Intent],
                   rulings: list[Ruling], standing: list[Standing]) -> str:
        """What happens where they are, when nobody there answers them. #2364.

        The place is told again every time, ahead of what was written last. A free
        paragraph that made up a room had the next three replies set in it.
        """
        scene = playing.scene
        typed = [x for i in intents if not i.played for x in (i.speech, i.doing) if x]
        before = [b.reaction for b in playing.beats]
        ways = " ".join(f"{a.what} {a.win} {a.lose}" for a in
                        (*playing.options, *scene.affordances))
        ways += " ".join(f"{t.win} {t.lose}" for t in scene.tries)
        said = [x for b in playing.beats for i in b.intents if not i.played
                for x in (i.speech, i.doing)]
        place = " ".join((scene.seen, scene.brief, *scene.details, ways,
                          *(r.fact for r in rulings if r.fact),
                          *playing.learnt, *typed, *said))
        ruled = {r.slot: r for r in rulings}
        floor = ""
        told = [f"WHERE THEY ARE: {tabletalk.told(scene.seen)}"]
        if mine := playing.recent():
            told.append("WHAT WAS WRITTEN BEFORE, all of it at that place:\n" + mine)
        elif playing.carried:
            told.append(f"BEFORE THIS: {playing.carried}")
        tried = []
        for i in intents:
            r = ruled.get(i.slot)
            way = playing.affordance(r.affordance) if r and r.affordance else None
            if not i.played and playing.asked_to:
                # The one who was asked is below, with the words they were asked in.
                continue
            # The player's own words: the way's are the list's, and one line of it covers
            # a wall, a roof and a river. Only a companion who was asked has a name.
            if (i.played and way is None and playing.way is not None
                    and any(not x.played for x in intents)):
                # A friend with no roll. "It changes nothing" was told of the player, and
                # their deed was written in place of the typed one. #2635.
                continue
            who, own = i.name, heard.deed(i.doing or i.speech)
            if i.slot in playing.asked_to:
                who = f"{i.name}, a companion, does this because the player asked"
                own = heard.deed(playing.asked_to[i.slot])
            elif i.played:
                who, own = "One of the companions", (
                    "" if way is not None else i.doing or i.speech)
            how = "It changes nothing" if r is None or way is None else (
                "It works" if r.won else "It fails") if r.rolled else (
                "It works" if r.fact else "Nothing more comes of it")
            if r is not None and r.together:
                # "It works" alone left a third of the replies unclear. #2620.
                how = ("It works, and everybody gets past it" if r.won
                       else "It fails, and it goes badly for everybody")
            if r is not None and way is not None and r.rolled and r.roll is not None and r.dc:
                how += NARROWLY.get((r.won, margin(r.roll.total, r.dc)), "")
            own_words = bool(own.strip(" ."))
            own = own.rstrip(".") or f"tries to {way.what or way.id}" if way else own
            if not i.played or i.slot in playing.asked_to:
                floor = f"{how}."
            if (own_words and way is not None and way.what and r is not None and r.rolled
                    and playing.way is not None):
                # What the try was for. "It works" alone left out what it won. #2635.
                how += (f", and this is what they get done: {way.what}" if r.won else
                        f". They do not manage to {way.what}, and what happens shows it")
            tried.append(f"{who}: {own}. {how}.")
        told.append("WHAT WAS TRIED:\n" + "\n".join(tried) if tried else
                    "NOBODY IN THE PARTY SAID OR DID ANYTHING. Time passes there.")
        # How narrowly is up with the deed: "the narrowness of your success is evident". #2377.
        if facts := [r.fact for r in rulings if r.fact and not r.exit]:
            told.append(NOW_TRUE + "\n".join(f"- {f}" for f in facts))
        # Not how the tally stands. It was read out ("the way through is closer"), and
        # the page shows it. #2377.
        told += _one_detail(playing)
        told += dict.fromkeys(playing.resting.values())
        if standing:
            told.append("TRUE ABOUT WHAT THEY SPOKE OF, and you do not contradict it:\n"
                        + "\n".join(f"  {st}" for st in standing))
        asked = [i.name for i in intents if i.slot in playing.asked_to]
        if len(asked) > 1:
            told.append(f"The first sentences show {' and '.join(asked)} each doing what "
                        "they were asked, by name, and not the player.")
        elif asked:
            told.append(f"The first sentence shows {asked[0]} doing it, by name, and not "
                        "the player.")
        known: dict[str, Any] = {
            "place": place, "typed": typed, "notes": "",
            "party": [n for n in (*playing.party, *(i.name for i in intents))
                      if n not in asked],
            "kinds": [k for n, k in playing.party.items() if n not in asked]}
        if self.phases is not None:
            self.phases("content", "")
        happens = why = ""
        for _ in range(2):
            more = [f"LAST TIME IT WENT WRONG: {why}."] if why else []
            got = llm.structured(self.roles["dm"], [
                {"role": "system", "content": whosays.PLACE},
                {"role": "user", "content": "\n\n".join((*told, *more))},
            ], whosays.HAPPENS, tag="dm")
            # A sentence it has used before goes; the rest of the reply can stay.
            happens = whosays.new_only(" ".join(
                str(got.get("happens", "")).split()), before)
            self.spend.note("dm", ok=bool(happens))
            why = ("it was in another alphabet" if in_another_script(happens) else
                   whosays.amiss(happens, **known) or
                   (whosays.not_by(happens, asked[0]) if asked else ""))
            if not why:
                break
            self.refused.append(why)
        if why:
            self.fell_back += 1
            happens = "" if in_another_script(happens) else whosays.sound(happens, **known)
            if asked and whosays.not_by(happens, asked[0]):
                # The player gave it to somebody, and "you" would take it back. #2373.
                happens = whosays.given_to(happens, asked[0])
        # With nothing left of it, somebody who had typed a line got no answer at all.
        return sentence(happens) if happens else floor

    def parting(self, scene: Scene, who: str, note: str) -> str:
        """What somebody still had to tell, as it is told at the end of the talk. #2640."""
        note = tabletalk.told(note)
        if not note or whosays.only_promises(note):
            return ""
        if said := whosays.own_words(who, note):
            return whosays.shown(who, "", said)
        npc = next((n for n in scene.npcs if n.name == who), None)
        if npc is not None and not self.scripted and not whosays.staged(note) and (
                news := self._news(npc, note)):
            return whosays.shown(who, "", news)
        return whosays.by_their_name(who, sentence(note))

    def _their_own(self, npc: Any, note: str) -> str:
        """A note with "his" or "her" further in, as "my" where it's the teller's. #2663.

        Asked to choose, the small model said "the person telling it" 59 times in 60. What it
        writes first is right: of 60 notes it named the teller in 21 of the 30 about them,
        and in none of the 30 about somebody else. 15 of the 21 can be put as "my" safely.
        """
        there = [*_HE_OR_SHE.finditer(note)]
        # With a man and a woman in it, no one answer is right for both. And "hauling him
        # off" was somebody else, whom only another note told of.
        if not there or there[0].start() == 0 or _TO_THEM.search(note) or len(
                {m[0].lower() in ("he", "him", "his", "himself") for m in there}) > 1:
            return note
        if (npc.name, note) not in self.whose:
            at = there[0]
            got = llm.structured(self.roles["match"], [
                {"role": "system", "content": _WHOSE},
                {"role": "user", "content":
                 f"THE PERSON TELLING IT: {npc.name}, {npc.looks}\n"
                 f"THE NOTE: {note[:at.start()]}[{at[0]}]{note[at.end():]}"},
            ], {"type": "object", "properties": {
                "stands_for": {"type": "string"},
                "who": {"type": "string", "enum": ["the person telling it", "somebody else"]}},
                "required": ["stands_for", "who"]})
            # "Kedra's clan", for the "her" of "her clan", is Kedra.
            means = re.sub(r"['\u2019]s\b.*", "", str(got.get("stands_for", "")).lower()).split()
            self.whose[npc.name, note] = bool(means) and (
                {*means} <= {*npc.name.lower().split()}
                or means == ["the", "person", "telling", "it"])
        return (_as_me(note) or note) if self.whose[npc.name, note] else note

    def _news(self, npc: Any, note: str) -> str:
        """One note of the page's as this person says it, or `""` if it won't come right."""
        who = f"YOU ARE {npc.name}. {npc.looks}." + (
            f" You speak like this: {npc.voice}." if npc.voice else "")
        note = whosays.one_of_us(npc.name, _to_you(note))
        note = self._their_own(npc, note)
        says = sentence(self._retell(who, Intent(slot=-1, name="", note=note)))
        if _HE_OR_SHE.match(note) and (_HE_OR_SHE.search(says) or says.startswith("You ")):
            # It is about the speaker, who said "he" of himself. "Him" is somebody else.
            says = "" if re.search(r"\bhim\b", note) else sentence(_as_me(note))
        says = re.sub(r"\b(?!I\b)([A-Z]{3,})\b", lambda m: m[1].lower(), says)
        if re.search(r"\bme myself\b", says):
            return ""
        # One who "names the price before the goods" put a price on it. #2639.
        more = {w.lower() for w in _BIG.findall(says) + _FOR_SOMETHING.findall(says)} - {
            w.lower() for w in _BIG.findall(note) + _FOR_SOMETHING.findall(note)}
        return says if whosays.told_it(note, says) and not more and not (
            _HE_OR_SHE.match(says) or whosays.as_another(npc.name, says)) else ""


# -- the loop ---------------------------------------------------------------


#: How a matched intent becomes a `Ruling`. #932.
#:
#: Handed `(playing, table, intent, chosen, party_level)` and returns the
#: ruling, so a caller can score the roll by its own rules. The default is
#: `roll_affordance` below and is what every existing caller gets.
Resolver = Callable[["Playing", Table, "Intent", Any, int], "Ruling"]


def roll_affordance(
    playing: Playing, table: Table, intent: Intent, chosen: Any,
    party_level: int,
) -> Ruling:
    """The ordinary way an affordance resolves: one check against its DC.

    **A module function rather than four lines inside `one_beat`**, so the
    default path and a caller's own resolver cannot drift. `#932` needs the
    second: a skill challenge's roll applies the band reached, the per-skill
    cap, a carried bonus, a spent reroll, the secondary effects and the
    tally, and **none** of that is here. Presenting a challenge's skills as
    ordinary affordances would roll them through this door and silently lose
    every one -- a roll that looks like a success and was scored by the
    wrong rule, which is the shape `challenge.attempt`'s own group refusal
    exists to prevent.

    So the scoring stays in `challenge.py` and the conversation stays here.
    A flag would have put challenge vocabulary into this module, which knows
    nothing about bands or tallies and should not start.
    """
    scene = playing.scene
    if not chosen.rolls:
        # A thing a character can simply do. It still matters: the module
        # said it was possible, so its `win` text is now a fact.
        won, rolled, target = True, None, 0
    else:
        level = scene.level or party_level
        target = chosen.dc or dc_for(level, chosen.band)
        rolled = table.check(intent.slot, chosen.skill, target)
        won = rolled.success
    leaving = bool(chosen.leads_to) and won
    return Ruling(
        slot=intent.slot, name=intent.name, affordance=chosen.id,
        skill=chosen.skill if chosen.rolls else "",
        dc=target, roll=rolled, won=won,
        fact=chosen.win if won else chosen.lose,
        exit=leaving)


_THEM = frozenset(("he", "she", "it", "they", "his", "her", "its", "their",
                   "him", "them"))
#: How a line that carries on about somebody opens.
_STILL = re.compile(
    r"(?:(?:and|but|well|aye|yes|no|oh),?\s+)?"
    r"(?:he|she|it|they|his|her|its|their)\b", re.I)


#: The speaker does not know. Theirs only: "he does not know his brother is
#: dead" is news about him.
_I_KNOW_NOT = re.compile(
    r"\bI(?:'m| am| was)? (?:\w+ly )?"
    r"(?:not (?:sure|certain)|have no idea"
    r"|(?:do not|don't|did not|didn't|can not|cannot|can't|could not|couldn't)"
    r" (?:\w+ly )?(?:know|say|tell|recall|remember))\b", re.I)
_CLAUSES = re.compile(r"[,;]? but |; ")


def no_news(line: str) -> bool:
    """Is all this says that the speaker does not know? #1919.

    By rule: the model called "I don't know where he is right now" new, and
    it went on record about him. "I don't know, but he drinks at the mill"
    has news in its second half, so it goes on to be judged.
    """
    said = line.replace("\u2019", "'")
    return bool(_I_KNOW_NOT.search(said)) and all(
        _I_KNOW_NOT.search(x) or len(x.split()) < 3
        for x in _CLAUSES.split(said))


def _with_news(reply: str) -> str:
    """The reply less what `no_news` drops. Empty if that was all of it."""
    left: list[bool] = []

    def spoken(m: re.Match[str]) -> str:
        kept = [x.strip() for x in re.findall(r"[^.!?]+[.!?]*", m[1])
                if x.strip() and not no_news(x)]
        left.append(bool(kept))
        return f'"{" ".join(kept)}"'
    text = re.sub(r'["\u201c]([^"\u201d]+)["\u201d]', spoken, reply)
    return text.strip() if any(left) or not left else ""


def lines_about(about: str, reply: str, *, speaking: bool = False,
                ) -> list[str]:
    """The spoken sentences of a reply that are about `about`.

    By rule, because a 7B asked whether a line is about somebody says yes to
    all of them. A line **names** the subject, or opens with "he", "it" and
    the like straight after one that did. The first line answers the
    question, so it may open that way too. A pronoun anywhere was tried and
    kept "The rain won't stop, and we can't go on without it." #1919.

    `speaking` is for somebody asked about themself, who says "I".
    """
    names = {w.lower() for w in re.findall(r"\w+", about)}
    names -= {"the", "of", "a", "an", "and", "old"}
    out: list[str] = []
    still = True
    for said in re.findall(r'["\u201c]([^"\u201d]+)["\u201d]?', reply):
        for part in re.findall(r"[^.!?]+[.!?]*", said):
            line = " ".join(part.split())
            words = {w.lower() for w in re.findall(r"\w+", line)}
            if len(words) < 3:
                continue
            named = bool(words & names) or (
                speaking and bool(words & {"i", "my", "me", "mine", "i'm"}))
            carries = still and bool(_STILL.match(line))
            # "You will find him there" is not kept, but does not end it.
            still = named or (still and bool(words & _THEM))
            if (named or carries) and not no_news(line) \
                    and not line.endswith(("?", "...", "\u2026")):
                out.append(line)
    return out


def keep_made_up(playing: Playing, director: Director, beat: Beat,
                 held: tuple[str, ...] = ()) -> None:
    """Start working out what this reply made up. `collect_kept` stores it.

    **Behind the player's typing**, which is time nobody is waiting through.
    With nothing on record the whole reply is kept, as it always was. With
    something on record only the lines that add to it are: a repeat is noise
    and a line that clashes would be a mistake made permanent. #1919.

    A put-off adds nothing and is not kept, and nor is "I do not know". An
    answer read off a note is
    compared with that note, because the note may not have held the answer and
    then the DM made one up. Everything is compared with `held` too, what the
    party has not reached: this call sees that and the DM never does.
    """
    if playing.told is None or not beat.reaction:
        return
    asked = [st for st in beat.standing
             if not st.pair and st.knows != "not at all"]
    if any(i.unsaid for i in beat.intents):
        return
    notes = tuple(i.answer for i in beat.intents if i.answer)
    speaker = playing.scene.npcs[0].name if playing.scene.npcs else ""
    about_them = not asked and notes and speaker
    if about_them:
        asked = [Standing(about=speaker)]
    if not asked:
        return

    def sort() -> list[tuple[str, str]]:
        made: list[tuple[str, str]] = []
        for st in asked:
            record = st.facts + notes + held
            try:
                lines = (director.adds(st.about, record, beat.reaction,
                                       **({"speaking": True} if about_them
                                          else {}))
                         if record else
                         [x for x in [_with_news(beat.reaction)] if x])
            except Exception:  # a dead model must not end the session
                playing.unsorted.append(st.about)
                continue
            made += [(st.about, x) for x in lines]
        return made

    playing.keeping = llm.start(sort)


def collect_kept(playing: Playing) -> None:
    """Store what `keep_made_up` found. Before anything reads the record."""
    if playing.keeping is None:
        return
    for about, line in playing.keeping.get() or ():
        held = playing.told.find(about)
        if held is None or line not in [f.text for f in held.facts]:
            playing.told.remember(about, line, where=playing.scene.id)
            playing.kept += 1
    playing.keeping = None


def askable(scene: Scene, actors: list[Actor]) -> dict[int, list[str]]:
    """What each companion may be called, less what somebody of the scene is called. #2373."""
    theirs = {w.lower() for n in scene.npcs for w in n.name.split()}
    return {a.slot: [w for w in a.calls if w.lower() not in theirs]
            for a in actors if a.played}


def _handed(playing: Playing, table: Table, actors: list[Actor], director: Director,
            typed: Intent, asked: heard.Asked) -> tuple[Affordance | None, str, int | None]:
    """Whose check a request in a typed line is: `(way, why not, slot)`. #2373.

    Of several who were asked, the one who is best at it. A name, a class or an ancestry
    that somebody of the scene also goes by is theirs. The slot is `None` when the line is
    the player's own, and so is a line that would take the party out of the scene.
    """
    party = askable(playing.scene, actors)
    wanted = director.match(playing, [replace(
        typed, speech="", doing=asked.deed)]).get(typed.slot, "none")
    way = playing.affordance(wanted) if wanted != "none" else None
    skill = heard.skill_named(asked.deed) or (way.skill if way is not None else "")
    best = max(asked.who, key=lambda i: (table.modifier(i, skill), -i)) if skill \
        else asked.who[0]
    if playing.takes is not None and (skill or wanted == "none"):
        way, why = playing.takes(
            replace(typed, slot=best, speech="", doing=asked.deed), wanted)
        if why:
            return None, why, best
        if way is not None and playing.affordance(way.id) is None:
            playing.allowed_too[way.id] = way
    if way is None:
        # Nothing to roll for. Somebody spoken to by name still answers, and so does
        # one of them asked as "one of my friends": who has been quiet longest. #2433.
        if asked.one:
            spoke = [i.slot for b in playing.beats for i in b.intents]
            best = min(asked.who, key=lambda i: (
                max((n for n, s in enumerate(spoke) if s == i), default=-1), i))
        return None, "", best if asked.one or len(asked.who) < len(party) else None
    return (way, "", best) if way.skill and not way.leads_to else (None, "", None)


def _and_the_rest(playing: Playing, table: Table, actors: list[Actor], director: Director,
                  typed: Intent, asks: list[heard.Asked], first: int) -> None:
    """The other companions a line asks something of, each with their own check. #2380.

    Each is then told only their own part of it. One who can't do it is said to the
    player, and holds nobody else up.
    """
    called = {a.slot: a.name for a in actors}
    for asked in asks[1:]:
        way, why, whom = _handed(playing, table, actors, director, typed, asked)
        if why and playing.tells is not None:
            playing.tells(replace(typed, speech="", doing=asked.deed), why)
        if why or whom is None or whom in playing.asked_to:
            continue
        playing.asked_to[first] = f"{called[first]}, {asks[0].deed}"
        playing.asked_to[whom] = f"{called[whom]}, {asked.deed}"
        if way is not None:
            playing.taking[whom] = way


def one_beat(
    playing: Playing, table: Table, actors: list[Actor], director: Director,
    *, ask_human: AskHuman, party_level: int,
    resolve: Resolver | None = None,
) -> Beat:
    """Declare, match, roll, react. One exchange.

    `resolve` is how a matched intent becomes a `Ruling`; see `Resolver`.
    `None` is `roll_affordance`, which is what every caller but `#932`'s
    challenge loop wants.
    """
    scene = playing.scene
    situation = (
        playing.beats[-1].reaction if playing.beats else scene.seen
    ) or scene.seen
    # **On the first beat only**, and before the scene's own text: it is
    # what the party walks in carrying. After beat one the situation is the
    # last reaction, and repeating the fight there would have the DM
    # narrating a battle three exchanges into the conversation after it.
    if not playing.beats and playing.carried:
        situation = f"{playing.carried}\n\n{situation}".strip()
    beat = Beat(n=len(playing.beats) + 1, situation=situation)

    # -- what the party already knows. First beat only: this is "what do you
    # know walking in", not something re-rolled each exchange.
    # Rows that fire on arrival, when the scene opens. A row waiting on an
    # affordance is rolled further down, the moment that affordance lands.
    if not playing.beats:
        beat.recalled = _recall(playing, table, actors, party_level)
        playing.learnt += [r.fact for r in beat.recalled if r.knew]

    # -- declare. **The companions think while the person is typing.**
    #
    # Everybody declares at once and nobody sees anybody else's intent --
    # that is the design, and it is what makes this safe: `situation` is
    # fixed above and `declare` reads only previous beats, so a companion's
    # answer does not depend on the human's line and never did. Starting
    # the work before the prompt is therefore **identical in behaviour** and
    # reclaims the one genuinely idle stretch in a beat.
    #
    # Worth being precise about where the saving comes from. `fan_out` buys
    # nothing against a default ollama, which generates one request at a
    # time -- but a person deciding what to say is several seconds of a GPU
    # doing nothing, and that is the time this takes back. `joins` asks no
    # model, so it is answered first and the player can be told. #1776.
    # **Where a player talks with somebody, a friend speaks up unasked only when what just
    # happened was about them**, and after the answer. It is written while the player
    # types, so put in front of the answer it was about something else in 106 of 120
    # lines. #2654.
    apart = bool(playing.way is None and playing.cast() and scene.vignette is None
                 and not director.scripted and any(not a.played for a in actors))
    joining = set(director.joins(playing, [
        a for a in actors if not (apart and a.played) or touched(a, playing)]))
    chosen = [a for a in actors if a.played and a.slot in joining]
    beat.joined = [a.slot for a in chosen]
    if director.moment is not None:
        director.moment(list(beat.joined))
    playing.taking = {} if playing.way is None else {
        a.slot: way for a in chosen if (way := playing.way(a.slot)) is not None}

    answered = all(a.played for a in actors)

    def think(actor: Actor) -> Intent:
        got = director.declare(actor, playing, situation)
        if director.wanting is not None and not answered and (
                not apart or _put_to(playing, got)):
            director.wanting(actor.slot, got.wants)
        return got

    pending = llm.start(lambda: llm.fan_out([
        (lambda a=a: think(a)) for a in chosen
    ]))

    #: What each player's own line comes to, by slot, where `takes` has said.
    own: dict[int, str] = {}
    playing.asked_to = {}
    for actor in actors:
        if actor.played:
            continue
        again = hinted = 0
        while True:
            speech, doing, *rest = ask_human(actor, situation)
            if not (speech or doing):
                break
            mine, to = rest[:1], str(rest[1]) if len(rest) > 1 else ""
            if to:
                speech = f"{to}, {speech}"
            typed = Intent(slot=actor.slot, name=actor.name, played=False,
                           speech=speech, doing=doing, to=to)
            if playing.hints is not None and hinted < LONGEST and playing.hints(typed):
                hinted += 1
                continue
            asks = [] if any(mine) else heard.requests(
                heard.in_order(typed.speech, typed.doing), askable(scene, actors),
                crowd=bool(playing.cast()))
            if not asks and not any(mine) and playing.cast():
                # "The wizard" is the one standing there, if one is. A friend's name is theirs.
                about = " ".join((scene.seen, *(n.looks for n in playing.cast()))).lower()
                names = {a.slot: a.name.lower().split() for a in actors}
                asks = [x for x in [heard.aside(speech, doing, {
                    slot: [w for w in ws if w.lower() in names[slot]
                           or not re.search(rf"\b{re.escape(w.lower())}\b", about)]
                    for slot, ws in askable(scene, actors).items()},
                    [n.name for n in playing.cast()])] if x]
                if not asks and director.for_whom(playing, typed, [
                        a.name for a in actors if a.slot != actor.slot]) == meant.FRIENDS:
                    asks = [heard.Asked(
                        tuple(sorted(askable(scene, actors))),
                        f"{speech} {doing}".strip(" ,.!?"), True)]
            way, why, whom = _handed(
                playing, table, actors, director, typed, asks[0]) if asks else (None, "", None)
            if whom is None and playing.takes is None:
                beat.intents.append(typed)
                break
            if whom is None and playing.takes is not None:
                way, why = playing.takes(
                    typed, director.match(playing, [typed]).get(actor.slot, "none"))
            if not why or again == SENT_BACK:
                beat.intents.append(typed)
                if whom is not None:
                    playing.asked_to = {whom: f"{speech} {doing}".strip()}
                    playing.taking = {} if way is None else {whom: way}
                    if not why:
                        _and_the_rest(playing, table, actors, director, typed, asks, whom)
                    break
                own[actor.slot] = "none" if way is None else way.id
                if way is not None and playing.affordance(way.id) is None:
                    playing.allowed_too[way.id] = way
                break
            again += 1
            if playing.tells is not None:
                playing.tells(typed, why)

    answered = True
    playing.resting = {
        i.slot: told for i in beat.intents if playing.rests is not None
        and (told := playing.rests(f"{i.speech} {i.doing}"))}

    thought = pending.get() or []
    if playing.asked_to:
        # In place of whoever was going to come in, and of what they had in mind.
        chosen = [a for a in actors if a.slot in playing.asked_to]
        beat.joined = [a.slot for a in chosen]
        if director.moment is not None:
            director.moment(list(beat.joined))
        thought = [director.declare(a, playing, situation) for a in chosen]
        # Asked, and going to roll for it, whether or not a line came back.
        thought = [replace(i, doing="gives it a try") if i.slot in playing.taking
                   and not (i.speech or i.doing) else i for i in thought]
    for intent in thought:
        if intent is not None and (intent.speech or intent.doing):
            beat.intents.append(intent)
    beat.intents.sort(key=lambda i: i.slot)

    # -- is the vignette dug in? ------------------------------------------
    # **Before `react`, because `react` is what delivers the nudge.** And
    # only for a vignette: `stalled` is the one field `Playing.over` reads
    # that is not the beat count, so writing it for an ordinary roleplay
    # scene would end conversations early across every converted module.
    if scene.vignette is not None:
        dug = restating(playing, beat.intents)
        both = all(
            any(slot in dug for slot in side.slots)
            for side in scene.vignette.sides
        ) if scene.vignette.sides else False
        playing.stalled = playing.stalled + 1 if both else 0

    # -- match, then roll
    # A companion in a challenge has had a way picked for them, and was told it. Their
    # own words are not matched: a small model put them all on one skill. #2363.
    if playing.asked_to:
        picks = {slot: way.id for slot, way in playing.taking.items()}
    elif playing.way is None:
        picks = director.match(playing, beat.intents)
        # "I look up. How high is it?" is not climbing it. #2638.
        for i in beat.intents:
            way = playing.affordance(picks.get(i.slot, "none"))
            if way is not None and not i.played and heard.only_looks(i.doing) and heard.wonders(
                    i.speech, i.doing, [n.name for n in playing.cast()]) and (
                    way.skill in _OF_HANDS or not (way.skill or heard.about_looking(way.what))):
                picks = {**picks, i.slot: "none"}
    else:
        picks = own if playing.takes is not None else director.match(
            playing, [i for i in beat.intents if not i.played])
        mine = set(picks.values())
        for slot, way in playing.taking.items():
            # What the player has just taken up is the player's. They help.
            picks[slot] = "none" if way.id in mine else way.id
    playing.trying = {slot for slot, wanted in picks.items() if wanted != "none"}
    if playing.tried is not None:
        playing.tried(beat.intents)
    for intent in (beat.intents if playing.way is None
                   else sorted(beat.intents, key=lambda i: i.played)):
        wanted = picks.get(intent.slot, "none")
        chosen = playing.affordance(wanted) if wanted != "none" else None
        if (chosen is not None and intent.played and playing.shut is not None
                and playing.shut(chosen.id)):
            chosen = None
        if (chosen is not None and chosen.leads_to and intent.played):
            # **A companion does not decide the party leaves.** Playing solo,
            # both transitions in a scene were taken by model-played
            # characters -- the wizard decided we would stop asking
            # questions and the ranger accepted the job -- while the person
            # at the keyboard was mid-conversation. The scene is theirs to
            # drive; a companion saying "let us get on with it" is a line,
            # not a decision.
            #
            # Costs nothing in `--party`, where every slot is human. And
            # the fallback is unchanged: a scene nobody exits runs to
            # `max_beats` and takes its first exit.
            chosen = None
        # Nor does one settle what a scene leaves to the player: with no roll in it, it's a
        # choice and not a try. One let a prisoner out while the player was asking him
        # something. "Mira, let him out" is the player's word, and is read as theirs. #2658.
        if (chosen is not None and intent.played and not chosen.skill
                and playing.way is None and any(not a.played for a in actors)):
            chosen = None
        if chosen is not None and chosen.once and chosen.id in playing.spent:
            # **Once means once, including twice in the same beat.** The
            # first version computed the open list before matching and only
            # spent an id afterwards, so two characters could take the same
            # affordance in one exchange -- measured, a cleric failed
            # `coax-the-dog` and a rogue passed it in the same beat, and the
            # DM was handed "the dog stays where it is" and "the dog comes
            # down" together and dutifully wrote both. The second character
            # is simply talking instead.
            chosen = None
        if chosen is None:
            beat.rulings.append(Ruling(slot=intent.slot, name=intent.name))
            continue
        playing.spent.add(chosen.id)
        ruling = (resolve or roll_affordance)(
            playing, table, intent, chosen, party_level)
        beat.rulings.append(ruling)
        leaving = ruling.exit
        if leaving:
            beat.leads_to = chosen.leads_to
            # **A transition's `win` is a stage direction, not a note.** It
            # is written as the party going somewhere -- "the party steps out
            # into the square" -- because that is what ending a scene is.
            # Handed to the DM under a heading reading "things the people
            # here say or do, never things a party member does", it made the
            # model write three party members acting in one reply, against
            # two prohibitions stated in the prompt verbatim. The data won.
            #
            # Withheld rather than forbidden, which is the call `Npc.hides`
            # already made for the same reason. #807.
            beat.exit_line = beat.rulings[-1].fact

    # -- what did they ask about, and what is already true of it?
    #
    # Only the player's own line is mined. A companion's intent came out
    # of the same model that is about to answer it, so resolving it would
    # feed the model its own output back as a thing to be consistent with
    # -- which is not consistency, it is a loop.
    if playing.canon is not None or playing.told is not None:
        recorded = any(
            getattr(layer, "entities", None)
            for layer in (playing.canon, playing.told) if layer is not None
        )
        collect_kept(playing)
        speaker = scene.npcs[0] if scene.npcs else None
        seen: set[str] = set()
        for intent in beat.intents:
            if intent.played:
                continue
            said = f"{intent.speech} {intent.doing}".strip()
            here: list[str] = []
            for layer in (playing.canon, playing.told):
                if layer is None:
                    continue
                for found in layer.mentions(said):
                    # Nor is a companion's name, in a line put to them, a question
                    # about them: a reply took it for one. #2373.
                    if found.name in here or (
                            playing.asked_to and found.name in playing.party):
                        continue
                    here.append(found.name)
                    if found.name in seen:
                        continue
                    seen.add(found.name)
                    beat.standing.append(standing(
                        playing, found.name, speaker=speaker.name if speaker
                        else "somebody here", director=director,
                        looks=speaker.looks if speaker else "",
                        wants=speaker.aims if speaker else ""))
            # **Two names in one line is a question about the pair**, and
            # it is the question that opened #934: both resolved, and the
            # answer was two separate fact lists with nothing about how
            # they connect. Only the first pair -- a line naming four
            # things would otherwise produce six standings and bury the
            # scene.
            #
            # `here` rather than `seen`: `seen` carries every name from
            # every earlier intent in the beat, so pairing off it would
            # tie together two things nobody mentioned together.
            if len(here) > 1:
                link = linking(playing, here[0], here[1])
                if link.about not in seen:
                    seen.add(link.about)
                    beat.standing.append(link)
            # **A name the graph does not hold still gets a `Standing`.**
            # It falls through `standing()` to `would_know`, which is where
            # the "not at all" register lives -- so the DM is told nobody
            # here has heard of it and can say so, instead of being handed
            # nothing about a subject the player plainly asked about. #933.
            #
            # **Only against a record that holds something.** An empty
            # graph means nothing has been ingested, not that the world is
            # empty, so a campaign with no graph behind it must not answer
            # every name with "nobody has heard of that" -- which is what
            # the `with_canon=False` control in `graph_administration`
            # caught this doing. Ignorance is only meaningful against a
            # record.
            for name in (unresolved(said, seen) if recorded else ()):
                seen.add(name)
                beat.standing.append(standing(
                    playing, name, speaker=speaker.name if speaker
                    else "somebody here", director=director,
                    looks=speaker.looks if speaker else "",
                    wants=speaker.aims if speaker else ""))

    # **What is held back leaves here and goes only to `settle`.** Something
    # the party has reached nothing about is not mentioned to the DM at all.
    held = tuple(dict.fromkeys(h for st in beat.standing for h in st.held))
    beat.standing = [replace(st, held=()) for st in beat.standing
                     if st.facts or not st.held]
    for n, intent in enumerate(beat.intents):
        said = (_not_resting(intent.speech) if intent.slot in playing.resting
                else intent.speech)
        # What a companion is asked is not for the people here to answer. #2433.
        asks = "" if intent.played or playing.asked_to else reported(said)
        if not intent.played and not playing.asked_to:
            here = [x.name for x in playing.cast()]
            if asks and heard.wonders(said, intent.doing, here):
                beat.intents[n], asks = replace(intent, looks=asks), ""
            elif here and not any(
                    r.slot == intent.slot and r.affordance and r.affordance != "none"
                    for r in beat.rulings) and director.for_whom(playing, intent, [
                        a.name for a in actors if a.slot != intent.slot]) == meant.NOBODY:
                beat.intents[n], asks = replace(
                    intent, looks=asks or intent.doing or said), ""
        if asks:
            beat.intents[n] = director.settle(
                playing, replace(intent, asks=asks, wondered=asks),
                beat.standing, held)
            beat.intents[n] = director.answer(
                playing, beat.intents[n], beat.standing, held)

    playing.learnt += [r.fact for r in beat.rulings if r.won and r.fact]
    # Won, not merely attempted: a failed Perception reveals nobody.
    playing.found |= {r.affordance for r in beat.rulings if r.won}

    # **Knowledge the module gated behind doing something, now that it is
    # done.** The adventure introduces its tavern ladder as "checks around
    # the taverns that evening", so those facts arrive when the party has
    # actually gone and asked -- not stacked on the opening beat before
    # anybody has spoken.
    opened = _recall(playing, table, actors, party_level, unlocked=True)
    beat.recalled += opened
    playing.learnt += [r.fact for r in opened if r.knew]

    # -- react
    business = [i for i in beat.intents if apart and i.played and i.slot not in playing.asked_to]
    # "I'll check the walls", said into a talk, got an answer from the shopkeeper. What is
    # put to nobody and tries nothing the scene has is left out.
    tried = {r.slot for r in beat.rulings if r.affordance and r.affordance != "none"}
    idle = {i.slot for i in business if i.slot not in tried and not _put_to(playing, i)}
    beat.intents = [i for i in beat.intents if i.slot not in idle]
    beat.rulings = [r for r in beat.rulings if r.slot not in idle]
    everything = beat.intents, beat.rulings
    if business := [i for i in business if i.slot not in idle]:
        beat.intents = [i for i in beat.intents if i not in business]
        theirs = [r for r in beat.rulings if any(r.slot == i.slot for i in business)]
        beat.rulings = [r for r in beat.rulings if r not in theirs]
    # A companion's own words, by the code: handed to the DM they came out of
    # somebody else's mouth. #2354.
    beside = [whosays.shown(i.name, "", whosays.by_name(i.name, said, director.sorts))
              for i in beat.intents if i.played
              and (said := whosays.clean(i.name, "", whosays.aloud(i.speech))[1])] if (
        scene.vignette is None and not director.scripted) else []
    # Asked for something with no roll in it, and what they said was no speech: the
    # player still sees that it was taken up. #2433.
    if not beside and playing.asked_to and not playing.taking and not director.scripted:
        beside = [f"{i.name} nods, and sees to it."
                  for i in beat.intents if i.slot in playing.asked_to and i.played]
    answers = [SILENT.format(who=whosays.begins(i.answered_by)) if i.says == SILENT
               else i.says if i.says.startswith(
                   TELLS.format(who=whosays.begins(i.answered_by), note=""))
               else f'{whosays.begins(i.answered_by)} says, "{i.says}"'
               for i in beat.intents if i.says]
    # **An answer is not followed by a paragraph from the DM.** Half the faults
    # were in it: people went on answering, and it acted for the player's own
    # hero. What the companions tried and knew is said by code. #1917.
    # Resting is the exception: only the DM is told what came of asking.
    # **A quiet word to a companion is not heard by whom it's about.** Shown the request,
    # they said "I appreciate the extra eye". A friend who goes and speaks to them, "Asel,
    # what are you hiding?", is answered. #2433.
    first = "|".join(re.escape(w) for n in playing.cast() for w in n.name.split())
    quiet = beside and not any(
        i.played and ("?" in i.speech or re.match(rf"\W*(?:{first})\b", i.speech))
        for i in beat.intents) and playing.cast() and playing.asked_to and not any(
        r.affordance != "none" for r in beat.rulings) and all(
        i.slot in playing.asked_to if i.played else heard.behind_their_back(
            f"{i.speech} {i.doing}", [w for n in playing.cast() for w in (n.name, n.looks)])
        for i in beat.intents)
    if quiet or (answers and not playing.resting):
        beat.reaction = " ".join(_besides(playing, beat))
    else:
        beat.reaction = director.react(
            playing, beat.intents, beat.rulings, beat.recalled, beat.standing)
        if not director.scripted and beat.reaction:
            beat.reaction = tabletalk.said(not_the_players(
                beat.reaction, [i.name for i in beat.intents if not i.played])
            ) or "The moment passes."
    if not answers:
        answers = beside
    beat.reaction = "\n\n".join(x for x in (*answers, beat.reaction) if x)
    if business:
        if not beat.leads_to and not playing.resting:
            if playing.answered is not None:
                playing.answered(beat)
            playing.beats.append(beat)
            theirs_said = [
                whosays.shown(i.name, "", whosays.by_name(i.name, said, director.sorts))
                for i in business
                if (said := whosays.clean(i.name, "", whosays.aloud(i.speech))[1])]
            then = tabletalk.said(director.react(playing, business, theirs, [], []))
            beat.reaction = "\n\n".join(
                x for x in (beat.reaction, *theirs_said, then) if x)
            playing.beats.pop()
        beat.intents, beat.rulings = everything
    # Whoever joins the talk does it now, once, and is here from the next exchange.
    if not beat.leads_to and (late := playing.next_in()) is not None:
        playing.came.add(late.name)
        way = re.sub(r"\b(?:them|the party)\b", "you", late.comes.rstrip("."))
        beat.reaction = f"{beat.reaction}\n\n{late.name} {way}.".strip()
    playing.beats.append(beat)
    keep_made_up(playing, director, beat, held)
    if beat.leads_to:
        playing.leads_to = beat.leads_to
    return beat


def _recall(playing: Playing, table: Table, actors: list[Actor],
            party_level: int, *, unlocked: bool = False) -> list[Recalled]:
    """Everybody rolls what they might know. Whoever passes, knows it.

    **Every character rolls their own**, rather than one roll for the party
    or the best modifier standing in for everyone. Two reasons and the
    second is the point of the feature: a character who is bad at History
    should be able to not know something, and the *set* of who knew is what
    decides how the fact reaches the player -- their own recall, or a
    companion telling them.

    A row whose `once` is set is rolled a single time per campaign, tracked
    on `Playing.asked`, because whether you know a thing is not re-decided
    by walking back into the room.
    """
    out: list[Recalled] = []
    for row in playing.scene.lore:
        # On arrival, the rows with no gate; after a win, only the rows
        # that gate on something now in `found`.
        if unlocked:
            if not row.after or row.after not in playing.found:
                continue
        elif row.after:
            continue
        # Per LOCATION, so a `once` row stays rolled when the party
        # returns as a different scene at the same place. `#1814`.
        key = f"{playing.scene.where}:{row.fact}"
        if row.once and key in playing.asked:
            continue
        playing.asked.add(key)
        # **The page's number first.** A band is the fallback for a module
        # that did not state one, and it is lossy -- this adventure prints
        # 15s that no band equals.
        target = row.dc or dc_for(playing.scene.level or party_level, row.band)
        knew: list[tuple[int, str]] = []
        mine = False
        # **A certain row is compared, not rolled.** #942. DMG chapter 5's
        # searching rule, paraphrased rather than quoted: a party with time
        # to search is treated as eventually rolling a 20, so the check is
        # settled with the best result it could roll -- the party's
        # automatic result either clears the DC or does not, and no die is
        # thrown. The verbatim sentence was here and `leaks.py` flagged it;
        # see `story/table.py`.
        #
        # **Unless the scene says they are pressed**, which is the page's
        # own exception: the argument for skipping the dice is that the
        # party can keep looking, and a party under a time constraint
        # cannot. Then it rolls like any other row.
        #
        # Credited to the one character who would have made it, through
        # `best`, rather than to everybody: the printed result *is* the
        # best member's, and saying the whole party found it would lose the
        # "whose mouth it comes out of" this function exists to answer.
        if row.certain and not playing.scene.pressed:
            got = table.automatic(row.skill)
            who = table.best(row.skill)
            if got >= target and who >= 0:
                found_by = next(
                    (a for a in actors if a.slot == who), None)
                if found_by is not None:
                    knew.append((found_by.slot, found_by.name))
                    mine = not found_by.played
            out.append(Recalled(fact=row.fact, skill=row.skill, dc=target,
                                knew=knew, mine=mine))
            continue
        for actor in actors:
            if table.check(actor.slot, row.skill, target).success:
                knew.append((actor.slot, actor.name))
                mine = mine or not actor.played
        out.append(Recalled(fact=row.fact, skill=row.skill, dc=target,
                            knew=knew, mine=mine))
    return out


#: Turns after which a talk ends without asking the player. Far past any real
#: one: it stops a program that never says it is done.
LONGEST = 60


def play_scene(
    scene: Scene, table: Table, actors: list[Actor], director: Director,
    *, ask_human: AskHuman, party_level: int,
    after: Callable[[Beat], None] | None = None,
    asked: set[str] | None = None,
    canon: Any = None,
    told: Any = None,
    may_say: Callable[[Any], bool] | None = None,
    carried: str = "",
    options: tuple[Affordance, ...] = (),
    resolve: Resolver | None = None,
    stop: Callable[[], bool] | None = None,
    may_end: Callable[[Playing], bool] | None = None,
    rests: Callable[[str], str] | None = None,
    party: dict[str, str] | None = None,
    way: Callable[[int], Affordance | None] | None = None,
    shut: Callable[[str], bool] | None = None,
    takes: Takes | None = None,
    tells: Callable[[Intent, str], None] | None = None,
    met: set[str] | None = None,
    hints: Callable[[Intent], bool] | None = None,
    tried: Callable[[list[Intent]], None] | None = None,
    answered: Callable[[Beat], None] | None = None,
) -> Playing:
    """Run a roleplay scene to its end.

    `after` is called with each beat the moment it finishes. **A person
    playing needs it and nothing else does**: without it the whole scene is
    assembled before a word of it is printed, so a human is asked what they
    say in beat 2 having seen nothing of beat 1 -- not the companions'
    lines, not their own roll, not the reply. Four prompts into a
    conversation that has not visibly started.
    """
    playing = Playing(scene=scene, asked=set(asked or ()), carried=carried,
                      canon=canon, told=told, options=options, rests=rests,
                      may_say=may_say, party=party or {}, way=way, shut=shut,
                      takes=takes, tells=tells, met=met, hints=hints, tried=tried,
                      answered=answered)
    # Nobody else is here to talk to, so whoever comes later is here already.
    if not playing.cast() and (first := playing.next_in()) is not None:
        playing.came.add(first.name)
    while not playing.over:
        made = one_beat(playing, table, actors, director,
                        ask_human=ask_human, party_level=party_level,
                        resolve=resolve)
        if after is not None:
            after(made)
        # **A second stop, asked after the beat.** A challenge ends when its
        # tally says so, not when the scene runs out of beats -- and asking
        # before the beat would run one exchange past the win. `playing.over`
        # stays the backstop, so a caller passing nothing is unchanged. #932.
        if stop is not None and stop():
            break
        # **The player is asked whether the scene is over, and only when
        # running out of beats is the only thing ending it.** Camille's ask:
        # *"a 'you may now end the scene' notifier ... Not clicking that
        # would allow things like asking for additional information."*
        #
        # The module's own `max_beats` is **when to ask**, and nothing cuts
        # off somebody who is still there, talking or only listening. #1765.
        #
        # **A caller passing nothing is unchanged**, which is every headless
        # path -- `check.py` plays with `beat.silent`, and a suite that
        # could be asked to continue would hang rather than fail.
        if may_end is None or not playing.out_of_beats:
            continue
        if len(playing.beats) >= LONGEST or may_end(playing):
            break
        playing.extended += 1
    return playing


def silent(_actor: Actor, _situation: str) -> tuple[str, str]:
    """An `AskHuman` that says nothing. What a headless run uses."""
    return "", ""


def as_json(playing: Playing) -> list[dict]:
    """A scene's beats, for the campaign log (#799).

    **Everything a reader needs to tell who did what**, which it did not
    carry. `played` was absent, so nothing downstream could distinguish the
    person at the keyboard from a model-played companion -- and an
    instrument written to ask "did the DM narrate the player's own
    character" read the first intent in the file and judged the wrong
    character for the whole run. A log that cannot answer who is who cannot
    answer anything about this loop.
    """
    return [
        {
            "beat": b.n,
            "situation": b.situation,
            "intents": [
                {"who": i.name, "slot": i.slot, "played": i.played,
                 "speech": i.speech, "doing": i.doing,
                 **({"asks": i.wondered, "note": i.note, "unsaid": i.unsaid}
                    if i.wondered else {})}
                for i in b.intents
            ],
            # Who the DM turned to, and what the party already knew. Both
            # are decisions the loop makes and neither was recorded, so a
            # transcript could not show an empty beat was *chosen* rather
            # than a failure, nor that a fact arrived by recall.
            "joined": list(b.joined),
            "recalled": [
                {"fact": r.fact, "skill": r.skill, "dc": r.dc,
                 "knew": [n for _, n in r.knew], "mine": r.mine}
                for r in b.recalled
            ],
            "rulings": [
                {
                    "who": r.name, "attempts": r.affordance, "skill": r.skill,
                    "dc": r.dc, "won": r.won, "fact": r.fact,
                    "d20": r.roll.natural if r.roll else 0,
                    "total": r.roll.total if r.roll else 0,
                }
                for r in b.rulings
            ],
            # **What the DM was told about the things the party named.**
            # Logged as the rendered string because that is exactly what
            # reaches the prompt -- `react` writes `f"  {st}"` and nothing
            # reads a field off it.
            #
            # It was absent, and that made the log unable to reconstruct a
            # DM call: `scripts/rebeat.py` replays logged beats to iterate a
            # prompt against fixed inputs, and a replay missing this block
            # is answering a different question. `as_json`'s own heading
            # says it carries "everything a reader needs" -- a reader and a
            # replay want different things, and this is the one the replay
            # needs.
            "standing": [str(st) for st in b.standing],
            "reaction": b.reaction,
            "leads_to": b.leads_to,
        }
        for b in playing.beats
    ]


def dumps(playing: Playing) -> str:
    return json.dumps(as_json(playing))
