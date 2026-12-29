"""A campaign written down, which nothing in this repository has ever been.

A grep for `json.dump` across `src/` and `scripts/` finds the ETL writing the
database and the localisation, the transcript writer, and the replay recorder.
**No character, party or session is ever serialised.** The root `CLAUDE.md`
says it in one clause against `chargen`: *"Persistence does not exist."* #792.

## Why a seed is not enough here, when it is everywhere else

The rest of this project persists by **reproducibility**. A transcript's first
line re-runs the fight; `replay.py` pins seven fixtures and a divergence from
one is always a code change. That is exactly right for a fight, which is a
pure function of a seed.

A campaign is not. It is the accumulated consequences of choices a person
made -- which scene they went to, what they said, whether the challenge was
won -- and no seed reproduces a person. So this is the one thing here that has
to be written down rather than re-derived, and that is also why `saves/` is
git-ignored: a save is one person's game.

## The seam already existed

`story.Sheet` -- the #72 answer -- is a flat dataclass of scalars and lists,
mirroring `chargen.Character` field for field plus the wear. So a party is
`asdict` and back with no new model, and the character is **rebuilt from its
class every load** rather than stored: a content wave or a rules fix reaches a
saved party, and only the wear is carried. That is the same argument `_wear`
makes for why wear is laid after `spawn` rather than instead of it.

`version` is written because the first thing that will happen to this format
is that it changes. A load that does not recognise the version says so rather
than half-reading a file.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from random import Random
from typing import Any

from combat_engine import chargen
from combat_engine.chargen import themes
from combat_engine.db import ROOT

from . import Party, Sheet
from . import graph as graph_mod
from .away import Caught
from .raising import Dead

#: Bumped whenever a field is removed or changes meaning. Adding one does not
#: need it -- `_sheet` ignores keys it does not know and defaults the rest.
VERSION = 1

#: Git-ignored, beside `logs/`. One file per campaign.
SAVES = ROOT / "saves"


#: Who the party is when the model has to play them. Defaults by class, so a
#: party built before personas existed still plays -- a nameless companion is
#: a worse companion and not a broken one.
DEFAULT_WANTS = {
    "ardent": "to leave everybody here in better heart than you found them",
    "artificer": "to see how the thing was made, and make a better one",
    "assassin": "to know everybody's secret and give away none",
    "avenger": "to find out who is behind this and see them answer for it",
    "barbarian": "to win a name that is told at the fire",
    "bard": "to have the whole tale, above all the part people leave out",
    "battlemind": "to be tested by something worthy of it",
    "cleric": "to know the people you travel with are worth saving",
    "druid": "to find what has upset the wild here and set it right",
    "fighter": "to be where the fighting is and be paid for it",
    "invoker": "to learn what the gods want with this place",
    "monk": "to understand before striking",
    "paladin": "to do this the right way, whatever it costs",
    "psion": "to find out what people here are not saying",
    "ranger": "to be outdoors and moving",
    "rogue": "a bigger share than anyone has offered",
    "runepriest": "to read the old writing here before somebody ruins it",
    "seeker": "to find what does not belong here and send it back",
    "shaman": "to hear what the dead of this place have to say",
    "sorcerer": "to see how far your power goes, and be admired for it",
    "swordmage": "to protect somebody who cannot protect themselves",
    "vampire": "to be trusted in spite of what you are",
    "warden": "to keep this land and its people standing",
    "warlock": "to find out what the bargain is really for",
    "warlord": "to get everyone home",
    "wizard": "to understand the thing nobody else has noticed",
}

#: What a class not in the table wants, and what stories begun before #2355 hold for most.
ANY_WANT = "to come out of this better off"


#: Invented given names for a dealt party. **Every one checked by hand
#: against the localisation**, which `story/CLAUDE.md` requires because
#: authoring flavour into a tracked file is a third way to leak a printed
#: name and neither gate covers it -- `leaks.py --cited` needs a cited ref
#: and an invention cites none.
#:
#: The check is: reduce every name, plural, possessive and alias field in
#: `localization/names.json` to its word tokens -- 23,881 of them -- and drop
#: any candidate whose lowercase form is in that set. It was held to its own
#: controls first, because a filter that catches nothing looks identical to a
#: clean candidate list: three names from an earlier draft collided and all
#: three were caught, two nonsense strings were not. **All three collisions
#: were ordinary English nouns that are also printed names**, which is
#: exactly the case `leaks.py`'s wide walk waives as ordinary vocabulary --
#: so passing that gate would not have caught any of them. That is why the
#: rule says by hand.
#:
#: **One word each, deliberately.** A two-word invented name multiplies the
#: collision surface and is the precise shape the wide walk waives, so a
#: surname would be the least checkable thing here.
GIVEN_NAMES = (
    "Aldric", "Brynn", "Caius", "Dorsa", "Eilif", "Fennick", "Gerta",
    "Halvard", "Imrelle", "Joss", "Kestra", "Lumen", "Maret", "Norwen",
    "Orrin", "Peska", "Rhian", "Torvin", "Ulla", "Vesper", "Wren",
    "Yarrow", "Zeph", "Calla", "Dreng", "Ebba", "Faron", "Gull",
    "Hesper", "Isolde", "Jorund", "Kael", "Linnet", "Mabon", "Nessa",
    "Oriel", "Perrin", "Soren", "Tamsin", "Ulrich", "Vadim", "Welles",
    "Ysolde", "Anka", "Bertin", "Cleve", "Darrow", "Edda", "Flenn",
    "Garrick", "Hollis", "Ivar", "Jessa", "Korin", "Lisbet", "Marek",
    "Nadia", "Osric", "Petra", "Quintus", "Rulf", "Selva", "Thorne",
    "Udo", "Vanya", "Wilmot", "Yannic", "Zora", "Alcuin", "Bryda",
    "Corvin", "Delphine", "Esben", "Fiora", "Gunnar", "Hilde", "Ingrid",
    "Jarek", "Kiara", "Lazlo", "Mirel", "Nolan", "Odette", "Pell",
    "Rhoda", "Sten", "Tova", "Urien", "Volund", "Weslin",
)


@dataclass
class Persona:
    """Who a character is, as opposed to what they can do.

    **`chargen` models none of this.** `Character` carries class, level,
    build, feats, race and powers, and no name, background or voice at all --
    so solo play had four party members for the model to speak for and
    nothing to speak from. #803.

    It lives in the save rather than the tree because it is generated prose,
    and the charter is plain about that: a generated name in a column is
    indistinguishable from a leaked one.
    """

    name: str = ""
    voice: str = ""
    wants: str = ""
    #: A sentence or two on who this person is, beyond what they want.
    #:
    #: **Not on the sheet and not derivable from it**, which is the whole
    #: reason it lives here. `Sheet.background` is a *ref* and the
    #: `background` table is `(ref, skills)` with no narrative text
    #: anywhere, so "background" reduces to a skill pair and personality
    #: does not exist in `chargen` at all. Measured before adding this,
    #: rather than assumed.
    #:
    #: Round-trips for free: `to_dict` uses `asdict` and both readers filter
    #: on `__dataclass_fields__`, so this needed no serialisation change.
    #: That is worth saying because `Campaign` is otherwise hand-serialised
    #: and a field written and not read resets silently on every load.
    personality: str = ""
    #: How they come to be in the party, said to them: `tavern.join`. #1768.
    tie: str = ""

    @classmethod
    def drawn(cls, who: str, name: str) -> Persona:
        """A dealt character with an invented name rather than a class noun.

        **Replaces `by_class` as the default, and that is the point of
        `#1772`.** `by_class` set `name = cls.title()`, so the companion
        prompt rendered literally *"You are Cleric, a cleric and a member of
        the adventuring party"* -- training on which teaches a model that a
        character **is** their class.

        `story/NOTES.md` predicted the consequence and it is measurable:
        *"the party's own names are class nouns and the DM is already
        writing 'the cleric', 'the wizard' ... The prediction is that this
        dissolves when characters have names."*

        `wants` still comes from the class table, which is a different thing
        -- what somebody wants is a role in the party, where a name is not.

        **The name is handed in, not drawn here**, because uniqueness is a
        property of the *party* and not of one character. `draw_personas` is
        the thing that owns the stream and samples without replacement -- two
        characters called the same thing reads as a bug, which is the lesson
        already recorded in `by_class` below about a party of "Cleric 2,
        Rogue 3, Wizard 4".
        """
        word = (who or "adventurer").strip().lower()
        return cls(
            name=name,
            voice="",
            wants=DEFAULT_WANTS.get(word, ANY_WANT),
        )

    @classmethod
    def by_class(cls, who: str, nth: int = 0) -> Persona:
        """A serviceable default, so a party without personas still plays.

        `nth` is which one of that class this is, and it only shows when
        there is more than one -- a lone cleric is "Cleric", not "Cleric 2".
        The first draft numbered by party slot and produced a party of
        Cleric 2, Rogue 3 and Wizard 4, which reads as a bug.
        """
        word = (who or "adventurer").strip().lower()
        return cls(
            name=word.title() if nth == 0 else f"{word.title()} {nth + 1}",
            voice="",
            wants=DEFAULT_WANTS.get(word, ANY_WANT),
        )


#: What a character is asked about themselves, once, at the start of a
#: campaign. **A verbatim literal with one `.format` slot and never
#: reflowed** -- `story/CLAUDE.md` records a reflow of word-for-word
#: identical text flipping this model 5 times of 5 to a different stable
#: answer, invisibly in a diff.
#:
#: It is given the **class** and not the name, because the class is what the
#: sheet actually says and a name the model picked out of a table tells it
#: nothing. And it is asked for two sentences about temperament rather than
#: for a biography: an invented history becomes canon the moment it reaches
#: a prompt, and nothing here has checked it against the module.
INVENT_PERSONALITY = """\
You are writing one line of character description for a tabletop game.

Describe the TEMPERAMENT of a {cls}: how they behave with other people, what
they are like to travel with. Two short sentences.

Do not give them a name. Do not give them a history, a home, a family or a
quest. Do not mention their class, their level or anything they can do.
Write only what they are like.
"""


def invent_personality(cls_: str, ask: Callable[[str], str] | None) -> str:
    """Two sentences on a character's temperament, or `""`.

    **`ask` is a callable and not a `Role`, so `story` keeps no opinion
    about which model answers** -- the caller owns that, which is the same
    seam `llm.Role` exists for. `None` means nobody is serving, and the
    answer is then **empty rather than invented locally**: a canned
    personality table keyed on class would reintroduce exactly the
    class-shaped identity `#1772` exists to remove, which is the one
    fallback that would be worse than none.

    Anything the model returns is kept as-is. It is prose about somebody who
    does not exist yet, so there is nothing for it to contradict -- which is
    why this is asked **once at the start** and not per scene, where it
    would be invention competing with canon.
    """
    if ask is None:
        return ""
    try:
        said = ask(INVENT_PERSONALITY.format(cls=cls_)).strip()
    except Exception:
        # A model failing to answer should cost this character a
        # description, not end the campaign before it starts.
        return ""
    return " ".join(said.split())


def draw_personas(party: Party, rng: Random,
                  ask: Callable[[str], str] | None = None) -> list[Persona]:
    """One persona per sheet: an invented name, a want, a temperament.

    **Sampled without replacement**, so no two characters share a name.
    `GIVEN_NAMES` is far longer than any party, and a party larger than the
    table falls back to re-drawing rather than refusing -- a repeated name is
    worse than a crash only in theory, and a party of ninety is not a thing.

    The stream is the caller's. `run.begin` derives it from the campaign
    seed so a replay pins, which is the same discipline as every scene
    drawing from its own stream.
    """
    pool = list(GIVEN_NAMES)
    rng.shuffle(pool)
    out: list[Persona] = []
    for slot, sheet in enumerate(party.sheets):
        name = pool[slot] if slot < len(pool) else rng.choice(GIVEN_NAMES)
        who = Persona.drawn(sheet.cls, name)
        who.personality = invent_personality(sheet.cls, ask)
        out.append(who)
    return out


@dataclass
class Finished:
    """An adventure the party played to its end. #1916."""

    module: str
    visited: list[str] = field(default_factory=list)


@dataclass
class Campaign:
    """Where a party has got to, and what it cost them."""

    module: str
    #: The campaign's own seed. Every scene derives its stream from this and
    #: its own id, so replaying a campaign replays its fights.
    seed: int = 0
    #: The scene about to be played. Empty means the module is finished.
    scene: str = ""
    #: **Why** it finished, when it has. Empty while it is still running.
    #:
    #: `finished` is `not scene`, and that one boolean could not tell a
    #: module played to its end from a party wiped out halfway -- both
    #: simply stop having a next scene. So a save, a results screen or a
    #: later consequence could not ask which happened. `#1230`.
    #:
    #: Camille's ruling there, 2026-11-10, verbatim:
    #:
    #:   > *"campaign over should be the default. Let's leave open the
    #:   > option to have other consequences though when I do more work on
    #:   > the story engine."*
    #:
    #: So the default is unchanged -- a wipe still stops the campaign -- and
    #: this is the hook the second sentence asks for: a retreat, a capture
    #: or a restart reads this and decides, instead of having to re-derive
    #: "did everybody die" from a party that no longer has sheets.
    #:
    #: A string rather than an enum deliberately: the vocabulary is not
    #: settled, and the words it holds today (`"module"`, `"wiped"`,
    #: `"late"`, #2206, and `"hero"`, #2198) are the states that exist. An
    #: enum would invite one more before anybody has decided what it means.
    ended: str = ""
    #: Adventures this party finished and then played on from, oldest first,
    #: each with the scenes it saw there. **Being in here is what opens an
    #: adventure's ending facts**, so only `run.play_on` writes it. #1916.
    past: list[Finished] = field(default_factory=list)
    visited: list[str] = field(default_factory=list)
    party: Party = field(default_factory=Party)
    #: Campaign resources a module names -- a reputation score, a door left
    #: unlocked. Declared by the module with its starting values.
    flags: dict[str, int] = field(default_factory=dict)
    #: Lore rows already rolled, as `<scene>:<fact>`. **On the campaign and
    #: not on `Playing`**, which is rebuilt every time a scene is entered --
    #: so a `once` row tracked there was re-rolled on a revisit while its
    #: docstring claimed otherwise. Whether a character knows a thing is not
    #: re-decided by walking back into the room.
    recalled: list[str] = field(default_factory=list)
    #: Who has told the party their name. `"*"` is everybody, for a story from before
    #: this was kept. #2353.
    met: list[str] = field(default_factory=list)
    #: One line per scene played, for a recap. Not a transcript: a fight's
    #: blow-by-blow goes to `logs/` and is re-runnable from its seed.
    log: list[str] = field(default_factory=list)
    #: Who each character is, by the same position `harvest` matches on.
    personas: list[Persona] = field(default_factory=list)
    #: `"human"` or `"ai"` per party slot. **The whole difference between the
    #: two playstyles**: solo is one human and the rest played, party is all
    #: human. One field rather than two flows, so the loop cannot drift the
    #: way encounter setup did when it existed twice (#229).
    control: list[str] = field(default_factory=list)
    #: Encounters completed since the last extended rest, **weighted by the
    #: printed rule** rather than counted flat -- see `Scene.counts_toward`.
    #: Two of these is a milestone and an action point.
    #:
    #: On the campaign rather than on `Party`, because it is a fact about
    #: the day and not about any character, and because an extended rest
    #: has to reset it from `run.step`, which is where the rest happens.
    encounters: int = 0
    #: How long the party has gone without each thing, **in hours**, by
    #: what they are going without. `#971`.
    #:
    #: **Hours and not days**, because a scene is hours: three eight-hour
    #: marches are a day of thirst and a field counting days would read 0
    #: for all three. Days fall out of it with `// 24`.
    #:
    #: **On the campaign and not on a `Sheet`**, because it is a fact about
    #: the journey rather than about any character -- the party goes
    #: thirsty together, and the escalating DC is the same number for all
    #: of them because they all started at the same moment. A per-sheet
    #: counter would also have to be kept in step across a party that
    #: splits and rejoins, which nothing else here does.
    #:
    #: The *debt* is per sheet (`Sheet.withheld`) because surges are; the
    #: *clock* is shared. Reset to 0 by a scene that does not name the
    #: cause, which is the party eating or drinking.
    without: dict[str, int] = field(default_factory=dict)
    #: Extended rests taken. The second of the two units a timeline entry
    #: can be due in; scenes played is `len(visited)` and needs no field.
    rests: int = 0
    #: Rests taken between scenes: `[scenes played by then, a night's sleep?]`.
    #: A rest scene is in `visited` and is not repeated here. #1981.
    camps: list[list[int]] = field(default_factory=list)
    #: The last night gave the party something. Read through `run.morning`.
    woke_fresh: bool = True
    #: `"short"` or `"night"`, asked for during a scene and taken after it.
    wants_rest: str = ""
    #: The players have been told somebody needs a night. A night clears it.
    told_worn: bool = False
    #: What a player has to be told about a hero the rules have changed since the
    #: last time, once: who, and what. #2400, #2385.
    changed: list[str] = field(default_factory=list)
    #: The place they were last warned not to sleep in, by scene id. #2029.
    uneasy: str = ""
    #: What each of the module's `unquiet` tables has thrown. #2029.
    unquiet: dict[str, dict] = field(default_factory=dict)
    #: The nights slept as each of the module's `deadlines` began. #2206.
    due: dict[str, int] = field(default_factory=dict)
    #: The scene a broken rest put off, while what broke it is played.
    put_off: str = ""
    #: Where in a town the party was going, while what found it on the way is played.
    bound: str = ""
    #: The room the party was lying in, while the next to be played is one whose
    #: creatures are coming to them there. `unquiet.Calls`.
    called: str = ""
    #: The room just finished, while which door to take is still to be asked.
    #: `run.ways_on`, `run.take`. #2180.
    fork: str = ""
    #: Timeline entries already fired or cancelled, by `<when><unit>:<scene>`.
    #: **Without this an entry fires every transition once its tick passes**,
    #: because "due" is a comparison against a counter that only goes up.
    fired: list[str] = field(default_factory=list)
    #: What each scene's fight killed, by scene id -> ref -> how many.
    #:
    #: **The DMG states this as a rule twice** -- *"when the characters kill a
    #: monster, it stays dead"*, and again that a revisited site *"shouldn't
    #: just reset to the state it was in the first time around"*. A scene the
    #: module routes back to was fielding its whole cast again, so the party
    #: walked into a room it had cleared and the dead were standing up.
    #:
    #: A **count per ref**, not a set: a scene fielding four of the same
    #: creature that lost three of them must field one on a revisit, and a
    #: set cannot say that. Accumulated across revisits.
    #:
    #: On the campaign for the same reason `recalled` is -- `Playing` is
    #: rebuilt every time a scene is entered, so anything tracked there is
    #: re-decided by walking back into the room. #970.
    cleared: dict[str, dict[str, int]] = field(default_factory=dict)
    #: Who fought beside the party and lived, by fight: the page's name, and
    #: how many. The last time it was fought is the one that counts. #2017.
    beside: dict[str, dict[str, int]] = field(default_factory=dict)
    #: How the last fight left each of them, by name. `friends.py`. #2304.
    worn: dict[str, list[dict]] = field(default_factory=dict)
    #: Languages somebody has for a day by a ritual: `rests` then, and who. #1761.
    glossed: dict[str, list] = field(default_factory=dict)
    #: Who ran from which fight, by scene id: the page's name, and the hit
    #: points of each who has not been met again, 0 for one that has had a
    #: night to heal. **A name stays listed with
    #: none left**: somebody still got away. #2098, #2100.
    fled: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    #: Fights won, by scene id. What makes a place safe to sleep in. #2030.
    won: list[str] = field(default_factory=list)
    #: Skill challenges lost, by scene id: somebody inside knows by now. #2239.
    lost: list[str] = field(default_factory=list)
    #: The party's standing marching order: a band per slot, and how far
    #: apart. Empty means the single column placement has always used, so
    #: a campaign saved before this plays exactly as it did. #994.
    #:
    #: On the campaign rather than the scene because the rules call it a
    #: *standing* arrangement a player sets once and may change at any
    #: time, not something a module re-authors per fight.
    #: The outcome of each decided scene, oldest first. Read by
    #: `tension.footing` to pitch the next scene, and **bounded** -- only
    #: the last few matter, which is what keeps the loop from converging on
    #: a game nobody can lose. #977.
    #: The next short rest is denied, because a scene was lost and said
    #: that was the cost. Cleared by the rest it denies. #975.
    denied: bool = False
    #: Challenge scene id -> failures it will start with, because an earlier
    #: scene was lost. Spent when that challenge opens. #1931.
    behind: dict[str, int] = field(default_factory=dict)
    #: The same, for successes it will need on top of its own. #1947.
    harder: dict[str, int] = field(default_factory=dict)
    #: Challenges that run on between scenes, by scene id. `long.py`. #2374.
    long: dict[str, dict] = field(default_factory=dict)
    #: Quest id -> one of `module.QUEST_STATES`. **A state per quest, not
    #: a boolean**, because quests can conflict: completing one must be
    #: able to fail another, which a set of flags cannot express. #940.
    quests: dict[str, str] = field(default_factory=dict)
    record: list[str] = field(default_factory=list)
    formation: list[str] = field(default_factory=list)
    #: Finds the page lets a player pick, and nobody has yet: `name` is whose pick
    #: it is, and `level`, `of` and `rarity` are what it may be. #2216.
    picks: list[dict] = field(default_factory=list)
    #: What a dealer is selling for the party, and since when. `sale.py`.
    consigned: list[dict] = field(default_factory=list)
    #: This visit to a shop: whether they asked around, and what each buyer has spent.
    #: `sale._visit`.
    visit: dict = field(default_factory=dict)
    #: Heroes who are dead for good, and might be brought back. #2201.
    dead: list[Dead] = field(default_factory=list)
    #: Heroes the foes have, since the party ran from a fight; and which fights those
    #: were, by scene id. `away.py`.
    caught: list[Caught] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    spread: int = 2
    #: Party indices already told they have enough XP, so the line is said
    #: once rather than every scene from then on. Indices and not sheets,
    #: the same position-matching `harvest` uses. #967.
    #: How many of the level's six monetary parcels the party has found.
    #: #969.
    parcels: int = 0
    #: The party level those parcels belong to. A new level has its own lot.
    parcel_level: int = 0
    #: What the party has found so far in this campaign, in gold: coins, and
    #: items at market price. #1930.
    found: float = 0
    #: (level, XP) the party began at, which is where being behind is counted
    #: from. Empty in an older save, and set to now when that is played.
    began: tuple[int, ...] = ()
    #: Gold too little to share out, kept for the next find.
    change: float = 0
    #: Places whose printed treasure is already taken.
    looted: list[str] = field(default_factory=list)
    advanced: list[int] = field(default_factory=list)
    #: Pay DMG2's drama reward. **Off by default and per campaign**, which
    #: is the book's own framing: *"you should grant drama rewards for
    #: vignettes only if you rely on them in any given session."* #967.
    drama: bool = False
    #: How the last fight went, one phrase from `beat.FIGHTS`, waiting for
    #: the next conversation's DM to narrate from. Spent on read. #943.
    aftermath: str = ""
    #: What the DM made up at this table, which binds from then on. **In the
    #: save and not in a file beside it**: that file was named after the
    #: adventure, so every campaign of it began with the last one's
    #: inventions already true. #1920.
    told: graph_mod.Graph = field(default_factory=graph_mod.Graph)

    @property
    def clock(self) -> dict[str, int]:
        """What a timeline entry is compared against.

        Scenes played and extended rests taken. Deliberately not a real
        clock -- the book's own units are days and sessions, and a tick per
        scene transition is the coarsest thing that expresses any of its
        examples.
        """
        return {"scene": len(self.visited), "rest": self.rests}

    @property
    def milestones(self) -> int:
        """Milestones reached since the last extended rest.

        Camille's ruling on #666: *"an adventuring day consists of 4-5
        encounters, and a milestone is every two encounters."* So this is
        `encounters // 2`, over the weighted count -- `day.milestones` is
        the same arithmetic over the legs of an arcade day.
        """
        return self.encounters // 2

    def persona(self, slot: int) -> Persona:
        """Who slot N is, falling back to a default by class."""
        if slot < len(self.personas) and self.personas[slot].name:
            return self.personas[slot]
        sheets = self.party.sheets
        cls_ = sheets[slot].cls if slot < len(sheets) else ""
        nth = sum(1 for s in sheets[:slot] if s.cls == cls_)
        return Persona.by_class(cls_, nth)

    def controls(self, slot: int) -> str:
        """`"human"` or `"ai"`. Unset is human, which is the safe default --
        a character nobody has decided about should wait for a person rather
        than be spoken for."""
        if slot < len(self.control):
            return self.control[slot]
        return "human"

    def bury(self) -> list[str]:
        """Take the dead out of the party, by name. #923.

        `Party.bury` drops the sheets and hands back the slots they held.
        The work here is the other three lists, which run **parallel to
        `sheets` by index** -- `personas`, `control` and `formation` -- so
        dropping a sheet alone would hand a dead character's name, who is
        playing them and their marching position to whoever was behind them.
        Measured as a real hazard rather than a theoretical one: `persona`
        and `controls` both index straight into their list by slot.

        **The names are read before the removal**, because afterwards the
        slot that described somebody describes somebody else.

        **And the slots come from `Party`, never from a second copy of the
        test here.** The first draft computed its own `down` list, which a
        plant caught by staying green: changing `Party.bury`'s test left
        every assertion passing, because this short-circuited on its own
        answer and never reached it. Two readings of one rule is how the
        sheets and the parallel lists come to drop different slots. Same
        fault and same fix as #1014.

        Returns who left, so the caller can say so. A character vanishing
        from the party in silence is the failure mode this whole component
        is warned about.
        """
        doomed = self.party.doomed()
        if not doomed:
            return []
        names = [self.persona(i).name or self.party.sheets[i].cls.title()
                 for i in doomed]
        self.dead += [Dead(
            sheet=self.party.sheets[i], who=self.persona(i), name=name,
            control=self.controls(i), slot=i, night=self.rests,
            place=self.formation[i:i + 1]) for i, name in zip(doomed, names, strict=True)]
        # What `Party.bury` *actually* removed, rather than what this
        # predicted it would -- so the two can never disagree.
        gone = self.party.bury()
        for parallel in (self.personas, self.control, self.formation):
            # Back to front, for the reason `Party.bury` gives: a removal
            # shifts every index after it.
            for i in reversed(gone):
                if i < len(parallel):
                    del parallel[i]
        return names

    @property
    def finished(self) -> bool:
        return not self.scene

    def note(self, line: str) -> None:
        self.log.append(line)


def _sheet(raw: dict) -> Sheet:
    """A `Sheet` from a saved dict, tolerant of a field it has not met.

    Unknown keys are dropped rather than raising, so a save written by a newer
    build loads in an older one minus whatever it did not understand. A missing
    key takes the dataclass default, which is what a save written before a
    field existed should get.
    """
    known = {f for f in Sheet.__dataclass_fields__}
    sheet = Sheet(**{k: v for k, v in raw.items() if k in known})
    _catch_up(sheet)
    # A hero who still owes a level goes back to `before`, so that needs it too.
    if sheet.owed:
        was = sheet.before
        _catch_up(was)
        sheet.owed = was.choosable()
    return sheet


#: What a player is told of each made-up feature a saved hero may hold: the printed row
#: some builds have for it, the line for them, and the line for everybody else.
_GONE = {
    "cf:avenger-oath": (
        "p3069", "{who} swears the oath as the book has it now: a minor action, once a "
        "fight, and once more each time that foe drops.", ""),
    "cf:barbarian-aura": (
        "cf:barbarian-berserker-f1",
        "{who}'s aura isn't up from the start of a fight any more. Raising it takes a minor "
        "action, as the book has it.",
        "{who} no longer has an aura. The book gives it to another kind of barbarian."),
    "cf:rogue-tactic-stealth": (
        "cf:rogue-scoundrel-f1s2",
        "{who} can hide at the end of a move only with cover, or where it's hard to see, "
        "as the book has it.",
        "{who} no longer gets a free try at hiding after a move. The book gives it to "
        "another kind of rogue."),
    "cf:rogue-tactic-club": (
        "cf:rogue-scoundrel-f1s3",
        "{who} adds their Strength once to a rattling blow with a club or a mace, and not "
        "twice.",
        "{who} no longer has the trick with clubs and maces. The book gives it to another "
        "kind of rogue."),
}


def _changed(raw: dict) -> list[str]:
    """What to tell the player of each hero `_catch_up` takes something from."""
    out = []
    names = [str(p.get("name", "")) for p in raw.get("personas", ())]
    for n, one in enumerate(raw.get("party", ())):
        if not (gone := [ref for ref in _GONE if ref in one.get("powers", ())]):
            continue
        hand = _sheet(one).powers
        who = (names[n] if n < len(names) else "") or f"The {one.get('cls', 'hero')}"
        for ref in gone:
            printed, theirs, others = _GONE[ref]
            out.append((theirs if printed in hand else others).format(who=who))
    return out


def _dead(raw: dict) -> Dead:
    kept: dict[str, Any] = {**raw, "sheet": _sheet(raw["sheet"]),
                            "who": Persona(**raw["who"])}
    return Dead(**kept)


def _caught(raw: dict) -> Caught:
    kept: dict[str, Any] = {**raw, "one": _dead(raw["one"])}
    return Caught(**kept)


def _catch_up(sheet: Sheet) -> None:
    """Give a saved hero what was written after they passed its level."""
    from .maker import train

    # A theme's features, and the usual answer to a choice on one. #2011.
    sheet.powers = chargen.mended(
        sheet.cls, sheet.character.chosen.name, sheet.powers)
    sheet.powers = themes.caught_up(sheet.theme, sheet.level, sheet.powers)
    who = sheet.character
    open_ = [p for p in sheet.powers if themes.asks(p)
             and not any(c.startswith(f"option:{p}:") for c in sheet.choices)]
    sheet.choices = [*sheet.choices, *sorted(chargen._build_options(
        open_, None, who.chosen.name, key=f"{sheet.cls}:caught-up"))]
    # A feat taken at a level-up used to train nothing. #2130.
    who = train(sheet.character, None)
    sheet.skills, sheet.choices = list(who.skills), list(who.choices_pinned)


def to_dict(campaign: Campaign) -> dict:
    return {
        "version": VERSION,
        "module": campaign.module,
        "seed": campaign.seed,
        "scene": campaign.scene,
        # Why it ended, beside the fact that it did. Written here *and* read
        # back below, per the warning this function already carries.
        "ended": campaign.ended,
        "past": [asdict(p) for p in campaign.past],
        "visited": list(campaign.visited),
        "flags": dict(campaign.flags),
        "log": list(campaign.log),
        "recalled": list(campaign.recalled),
        "met": list(campaign.met),
        "party": [asdict(s) for s in campaign.party.sheets],
        "personas": [asdict(p) for p in campaign.personas],
        "control": list(campaign.control),
        # **`Campaign` is hand-serialised, unlike `Sheet`.** A new field here
        # has to be written in both directions or it silently resets on
        # every load -- which is what happened to `encounters` until a
        # driver asked, reading 0 where the campaign held 2. `Sheet` gets
        # this for free through `asdict` and `_sheet`'s tolerant filter.
        "encounters": campaign.encounters,
        "rests": campaign.rests,
        "camps": [list(c) for c in campaign.camps],
        "woke_fresh": campaign.woke_fresh,
        "wants_rest": campaign.wants_rest,
        "told_worn": campaign.told_worn,
        "changed": list(campaign.changed),
        "uneasy": campaign.uneasy,
        "unquiet": campaign.unquiet,
        "due": campaign.due,
        "put_off": campaign.put_off,
        "called": campaign.called,
        "fork": campaign.fork,
        "bound": campaign.bound,
        # **The one field that was missing, and it was the whole class above
        # rather than a near miss**: `without` was declared, read and written
        # by `deprive`, and in neither direction here, so a party three days
        # thirsty reloaded as a party that had never gone without. 56 hours
        # became 0. #1816.
        #
        # A field-by-field diff of the dataclass against these keys says it
        # is alone -- 25 declared, 24 carried before this line.
        "without": dict(campaign.without),
        "fired": list(campaign.fired),
        "cleared": {k: dict(v) for k, v in campaign.cleared.items()},
        "beside": {k: dict(v) for k, v in campaign.beside.items()},
        "worn": copy.deepcopy(campaign.worn),
        "glossed": {k: list(v) for k, v in campaign.glossed.items()},
        "fled": {k: {n: list(hp) for n, hp in v.items()}
                 for k, v in campaign.fled.items()},
        "denied": campaign.denied,
        "behind": campaign.behind,
        "harder": campaign.harder,
        "long": copy.deepcopy(campaign.long),
        "quests": dict(campaign.quests),
        "advanced": list(campaign.advanced),
        "parcels": int(campaign.parcels),
        "parcel_level": int(campaign.parcel_level),
        "found": campaign.found,
        "began": list(campaign.began),
        "change": campaign.change,
        "looted": list(campaign.looted),
        "won": list(campaign.won),
        "lost": list(campaign.lost),
        "drama": bool(campaign.drama),
        "aftermath": str(campaign.aftermath),
        "record": list(campaign.record),
        "formation": list(campaign.formation),
        "picks": [dict(p) for p in campaign.picks],
        "consigned": [dict(c) for c in campaign.consigned],
        "visit": copy.deepcopy(campaign.visit),
        "dead": [asdict(d) for d in campaign.dead],
        "caught": [asdict(c) for c in campaign.caught],
        "left": list(campaign.left),
        "spread": campaign.spread,
        "told": graph_mod.to_dict(campaign.told),
    }


class SaveError(Exception):
    """A save or party file this build cannot read, with the reason.

    **An ordinary exception, because these four conditions are a caller's
    to report.** All four used to raise `SystemExit`, which inherits from
    `BaseException` and so passes through every handler -- and `api/`
    serves two of them. Measured: a party file at the wrong version made
    `GET /api/party/<name>/swaps` raise out of the request and take the
    server down, and the hand-written existence check `api/app.py` carries
    for this family could not help, because the file *exists*. #1852.

    `module.ModuleError` is the same idea for a module file, and this is
    deliberately a second type rather than a shared one: a caller wants to
    answer 404 for a missing *party* and 400 for a malformed *module*, and
    one class would make that an `isinstance` on the message.
    """


def _fitted(party: Party, seed: int) -> Party:
    """A save from before #2213 may hold a grown hero with no magic items."""
    for sheet in party.sheets:
        if sheet.level > 1 and not sheet.kit and not sheet.packed:
            sheet.fit_out(seed)
    return party


def from_dict(raw: dict) -> Campaign:
    got = raw.get("version", 0)
    if got != VERSION:
        raise SaveError(
            f"this save is version {got} and this build reads version "
            f"{VERSION}. Start a new campaign, or check out the build that "
            "wrote it."
        )
    return Campaign(
        module=str(raw.get("module", "")),
        seed=int(raw.get("seed", 0)),
        # `or`: a wiped party's save used to say null here.
        scene=str(raw.get("scene") or ""),
        # The other direction of `to_dict`'s `ended`. Defaults empty, so a
        # save written before this field existed loads as "still running",
        # which is the only honest answer for one that never recorded why.
        ended=str(raw.get("ended", "")),
        # Absent on an older save, which is a party that has not played on,
        # so everything stays locked. #1916.
        past=[Finished(module=str(p.get("module", "")),
                       visited=[str(s) for s in p.get("visited", ())])
              for p in raw.get("past", ())],
        visited=[str(s) for s in raw.get("visited", ())],
        flags={str(k): int(v) for k, v in (raw.get("flags") or {}).items()},
        log=[str(line) for line in raw.get("log", ())],
        recalled=[str(k) for k in raw.get("recalled", ())],
        met=[str(k) for k in raw.get("met", ["*"] if raw.get("visited") else ())],
        party=_fitted(Party(sheets=[_sheet(s) for s in raw.get("party", ())]),
                      int(raw.get("seed", 0))),
        told=(graph_mod.from_dict(raw["told"]) if raw.get("told")
              else graph_mod.Graph()),
        personas=[
            Persona(**{k: str(v) for k, v in p.items()
                       if k in Persona.__dataclass_fields__})
            for p in raw.get("personas", ())
        ],
        control=[str(c) for c in raw.get("control", ())],
        # Defaults to 0, so a save written before milestones existed reads
        # as "no encounters since the last extended rest" -- which is the
        # safe direction and needs no `VERSION` bump to refuse the file.
        encounters=int(raw.get("encounters", 0) or 0),
        rests=int(raw.get("rests", 0) or 0),
        # Absent on every save written before #1816, which reads as "has
        # gone without nothing" -- the same safe direction as `encounters`
        # above, and no `VERSION` bump, because an old save genuinely does
        # not know the answer and a clean clock is the generous reading.
        without={
            str(k): int(n) for k, n in (raw.get("without") or {}).items()
        },
        fired=[str(k) for k in raw.get("fired", ())],
        cleared={
            str(k): {str(r): int(n) for r, n in (v or {}).items()}
            for k, v in (raw.get("cleared") or {}).items()
        },
        glossed={str(k): [int(v[0]), str(v[1])]
                 for k, v in (raw.get("glossed") or {}).items()},
        worn=copy.deepcopy(raw.get("worn") or {}),
        beside={
            str(k): {str(n): int(c) for n, c in (v or {}).items()}
            for k, v in (raw.get("beside") or {}).items()
        },
        fled={
            str(k): {str(n): [int(x) for x in hp] for n, hp in (v or {}).items()}
            for k, v in (raw.get("fled") or {}).items()
        },
        denied=bool(raw.get("denied", False)),
        camps=[[int(n) for n in c] for c in raw.get("camps") or []],
        woke_fresh=bool(raw.get("woke_fresh", True)),
        wants_rest=str(raw.get("wants_rest", "")),
        told_worn=bool(raw.get("told_worn", False)),
        changed=[*raw.get("changed", ()), *_changed(raw)],
        uneasy=str(raw.get("uneasy", "")),
        unquiet={str(k): dict(v) for k, v in (raw.get("unquiet") or {}).items()},
        due={str(k): int(v) for k, v in (raw.get("due") or {}).items()},
        put_off=str(raw.get("put_off", "")),
        called=str(raw.get("called", "")),
        fork=str(raw.get("fork", "")),
        bound=str(raw.get("bound", "")),
        behind={str(k): int(v) for k, v in (raw.get("behind") or {}).items()},
        harder={str(k): int(v) for k, v in (raw.get("harder") or {}).items()},
        long={str(k): dict(v) for k, v in (raw.get("long") or {}).items()},
        quests={str(k): str(v)
                for k, v in (raw.get("quests") or {}).items()},
        advanced=[int(i) for i in (raw.get("advanced") or [])],
        parcels=int(raw.get("parcels", 0) or 0),
        parcel_level=int(raw.get("parcel_level", 0) or 0),
        found=float(raw.get("found", 0) or 0),
        began=tuple(int(n) for n in raw.get("began", ()) or ()),
        change=float(raw.get("change", 0) or 0),
        looted=[str(p) for p in raw.get("looted", ()) or ()],
        won=[str(p) for p in raw.get("won", ()) or ()],
        lost=[str(p) for p in raw.get("lost", ()) or ()],
        drama=bool(raw.get("drama", False)),
        aftermath=str(raw.get("aftermath", "")),
        record=[str(o) for o in raw.get("record", ())],
        formation=[str(b) for b in raw.get("formation", ())],
        picks=[dict(p) for p in raw.get("picks", ())],
        consigned=[dict(c) for c in raw.get("consigned", ())],
        visit=copy.deepcopy(raw.get("visit", {})),
        dead=[_dead(d) for d in raw.get("dead", ())],
        caught=[_caught(c) for c in raw.get("caught", ())],
        left=[str(s) for s in raw.get("left", ())],
        spread=int(raw.get("spread", 2) or 2),
    )


def path_for(name: str) -> Path:
    """Where a campaign by that name lives. Names are not paths.

    `Path(name).name` rather than the name as given: a save id comes off the
    command line and a module file, and neither should be able to write
    outside `saves/`.
    """
    return SAVES / f"{Path(name).name}.json"


def save(campaign: Campaign, name: str) -> Path:
    """Write a campaign. Returns where it went."""
    SAVES.mkdir(parents=True, exist_ok=True)
    where = path_for(name)
    where.write_text(json.dumps(to_dict(campaign), indent=2) + "\n")
    return where


def unclaimed(campaign: Campaign) -> int:
    """How many made-up facts sit in the old file for this adventure. #1920.

    Every campaign of the adventure wrote to it and nothing says which, so
    they are counted and said, never loaded and never deleted.
    """
    where = SAVES / f"{campaign.module}.told.json"
    return sum(len(e.facts)
               for e in graph_mod.load(where).entities.values())


def load(name: str) -> Campaign:
    """Read a campaign back."""
    where = path_for(name)
    if not where.exists():
        raise SaveError(f"{where} is missing. Start one with --play.")
    return from_dict(json.loads(where.read_text()))


#: Where a party lives, as opposed to a campaign. Same directory, different
#: thing: a party is the characters, a campaign is a party plus where it has
#: got to. Keeping them apart is what lets somebody build a group once and
#: play several adventures with it.
def party_path(name: str) -> Path:
    return SAVES / f"{Path(name).name}{PARTY_SUFFIX}"


def save_party(party: Party, name: str,
               personas: list[Persona] | None = None) -> Path:
    SAVES.mkdir(parents=True, exist_ok=True)
    where = party_path(name)
    where.write_text(
        json.dumps(
            {
                "version": VERSION,
                "party": [asdict(s) for s in party.sheets],
                "personas": [asdict(p) for p in personas or ()],
            },
            indent=2,
        )
        + "\n"
    )
    return where


def load_personas(name: str) -> list[Persona]:
    """Who a hand-made party are. `[]` when the file predates personas."""
    where = party_path(name)
    if not where.exists():
        return []
    raw = json.loads(where.read_text())
    return [
        Persona(**{k: str(v) for k, v in p.items()
                   if k in Persona.__dataclass_fields__})
        for p in raw.get("personas", ())
    ]


def load_party(name: str) -> Party:
    where = party_path(name)
    if not where.exists():
        raise SaveError(
            f"{where} is missing. Make one with: "
            f"uv run scripts/play.py --new-character --party {Path(name).name}"
        )
    raw = json.loads(where.read_text())
    got = raw.get("version", 0)
    if got != VERSION:
        raise SaveError(f"that party is version {got}; this build reads {VERSION}.")
    return Party(sheets=[_sheet(s) for s in raw.get("party", ())])


#: What `save_party` appends, so the two listings below can tell a party
#: file from a campaign one. Written once rather than spelled out at each
#: site, because that is exactly how they came to disagree.
PARTY_SUFFIX = ".party.json"


def names() -> list[str]:
    """Every saved campaign on this machine.

    **`*.json` matches `*.party.json` too**, so this reported a party as a
    campaign and the name it gave was unloadable: `removesuffix(".json")`
    leaves `my-party.party`, and `load(...)` on that looks for
    `my-party.party.json` -- which exists, is a party, and fails the
    version check with a message about a campaign. Measured on this
    machine when `party_names` was written: **3 of 4 entries were party
    files**, and only one was a campaign.

    Nothing reported it because the two writers never shared a reader
    until `#1445` wanted a save picker. A page listing these would have
    offered three campaigns that cannot be opened.
    """
    if not SAVES.exists():
        return []
    return sorted(
        p.name.removesuffix(".json") for p in SAVES.glob("*.json")
        if not p.name.endswith(PARTY_SUFFIX)
    )


def party_names() -> list[str]:
    """Every saved party on this machine, as `save_party` named them.

    The sibling of `names` above and the reason its filter exists: these
    two listings read one directory and had no way to tell each other's
    files apart. `#1445`'s save picker is the first reader of either.
    """
    if not SAVES.exists():
        return []
    return sorted(
        p.name.removesuffix(PARTY_SUFFIX)
        for p in SAVES.glob(f"*{PARTY_SUFFIX}")
    )
