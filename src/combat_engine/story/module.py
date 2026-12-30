"""What a published adventure looks like once it is a thing the engine can read.

A module is a **graph of scenes**. `story/__init__.py` can field one fight; this
is what says there are twenty of them, what sort of thing each one is, and which
one comes next. #789.

## It describes the scene, never the stat block

Every field here is edition-neutral on purpose, because the ask is to drop in
modules from other editions and have the engine pick appropriate 4e challenges.
So a combat scene says *four of something goblin-ish, skirmishers, a standard
fight* -- a count, some words, a role and a difficulty band. It does not say
`m1433`, and it does not say a hit-dice count or a challenge rating either.
Turning a published difficulty into a band is a judgement made **once, by
whoever converts the module**, because that reader can see the page; a
conversion table living in here would be wrong for some editions, silently, and
would go stale as more were added.

What reads these words is `story/cast_list.py`, and it tries the module's own
creature name against the localisation first -- for a 4e module that answers
almost everything (39 of 39 measured, #790) and the words are never consulted.
They are what the fallback has to work from when the name resolves to nothing,
which is every module from every other edition.

## JSON, hand-validated

A module is **user-supplied data**, dropped into a git-ignored directory by
somebody who owns the adventure. It is not code and must never be `exec`'d, so
it is JSON rather than a Python file -- which is a real departure from the rest
of the tree, where every row is hand-written Python, and the reason is that no
other data in this repository arrives from outside it.

Validation is hand-written for the same reason the rest of the project is: a
schema library would turn a wrong word into a stack trace about types, and what
an author needs is *which of the closed vocabularies they missed*. Every problem
in the file is collected and reported at once, because a converter fixing twenty
scenes should not have to run the validator twenty times.

## The vocabularies are closed, and that is the point

`terrain`, `primary`/`secondary`, `role`, `rank`, `kind` and `difficulty` are
all checked against sets the engine already owns. The precedent is
`Cast.TERRAIN_WORDS`, which became a closed set after #539 found seven gates
across six files asking for words no board would ever carry -- invisible,
because every gate was False anyway. A module naming `wet` instead of `aquatic`
would field a fight with no terrain and look exactly like one that worked.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping, Sequence, Set
from dataclasses import dataclass, field, fields, replace
from functools import cache
from pathlib import Path
from typing import Any

from combat_engine.chargen.languages import SPOKEN
from combat_engine.dc import BANDS
from combat_engine.engine.cast import DIFFICULT_LABELS, TERRAIN_WORDS
from combat_engine.engine.skills import SKILLS
from combat_engine.engine.types import Ability, Size
from combat_engine.story.journey import GOING

from . import doors as doors_mod
from . import sight
from .aid import Aid
from .aid import read as read_aid
from .away import Beaten, Leaving, read_beaten
from .away import read as read_leaving
from .bars import Bars
from .bars import read as read_bars
from .battlemap import Plan
from .battlemap import read as read_map
from .cure import Healer
from .cure import read as read_healer
from .danger import EVERYWHERE, Danger
from .danger import read as read_danger
from .deadline import Deadline
from .deadline import read as read_deadline
from .doors import Door
from .doors import read as read_doors
from .objective import KINDS as OBJECTIVES
from .objective import POSITIONS, THING_KINDS, Objective
from .objective import ROUNDS as OBJECTIVE_ROUNDS
from .objective import SHARE as OBJECTIVE_SHARE
from .plan import Floor
from .plan import read as read_plan
from .quake import Quake
from .quake import read as read_quake
from .rite import Rite
from .rite import read as read_rite
from .shop import Shop
from .shop import read as read_shop
from .sway import Sway
from .sway import read as read_sway
from .thrown import Thrown
from .thrown import read as read_thrown
from .town import Town
from .town import read as read_town
from .unquiet import Unquiet
from .unquiet import read as read_unquiet
from .weaken import Weakens
from .weaken import read as read_weakens

#: The shape a printed terrain ref takes. `#458`.
#:
#: Narrower than `cast._REF_LABEL` on purpose: that one answers *"is this
#: any row ref"* and a scene's ground may only be **terrain**, so a
#: disease or a deity ref is still refused here. `x2_` is the terrain
#: table's index in `etl/build.py`'s `_ALIAS_TABLES`.
_REF_SHAPE = re.compile(r"x2_\d+")

#: What sort of thing a scene is. The first four are the four the module in
#: `modules/` is made of -- its outline has a heading for each -- and the last
#: two are printed kinds no converted adventure holds, because both are DM
#: technique rather than adventure text.
#:
#: `rest` is a scene rather than a property of the edge between two, because a
#: module says where the party may rest and that is a decision with a position
#: in the story. `turns.short_rest` and `Party.rest` are what it runs.
#:
#: **This comment said "Four" for two kinds longer than it was true**, which
#: is the cheapest possible instance of the stale-count problem the root
#: `CLAUDE.md` is mostly about. Count the tuple.
KINDS = ("roleplay", "skill_challenge", "combat", "rest", "puzzle", "vignette")

#: What shape a stated room may be. An octagon and an irregular chamber
#: need nothing new -- a cut corner is blocking squares, the same
#: mechanism a pillar already uses. #974.
#: `divided` has a wall across it with ways through. #2056.
ROOM_KINDS = ("rectangle", "octagon", "irregular", "divided", "gated")

#: The smallest room a wall can cross with both sides still able to stand and
#: a way through for the biggest creatures.
DIVIDED_MIN = (12, 9)

#: The most pillars, trees and stones a page can put in a room. #2057.
SOLID_MAX = 24

#: The smallest room worth fighting in, and the largest the engine will
#: build. The printed table runs 6x8 to 10x16; the floor in use is 16x12,
#: so the ceiling is set by what exists rather than by the table.
ROOM_MIN, ROOM_MAX = 5, 24

#: How hard a fight is, as a multiplier on `story.budget(level)` -- which is
#: itself one standard monster per character, read off the database rather than
#: from a table here.
#:
#: Four bands rather than a number, because that is what a published adventure
#: prints and what a converter can judge from the page. A module that states an
#: XP figure outright can give `xp` instead and skip the band entirely.
DIFFICULTY = {"easy": 0.75, "standard": 1.0, "hard": 1.5, "deadly": 2.0}

#: The printed ranks. `story.WORTH` prices them.
RANKS = ("standard", "elite", "solo", "minion")

#: The printed roles, as the `monster` table spells them. `minion` appears in
#: that column too but is a rank here, which is the same split `loader.pick`
#: makes with its separate `rank=` and `minion=` arguments.
ROLES = ("soldier", "brute", "artillery", "skirmisher", "controller", "lurker")

#: The three columns this reads, **by name**, and the order the callers
#: unpack. Named rather than `SELECT *` for the reason `dc.py` gives: a
#: positional read goes wrong silently the day the importer adds a column.
#: A fourth, `advantages`, is read on its own below.
_COLUMNS = ("successes", "moderate", "hard")

#: How many rows the glossary prints. A short table is the failure that
#: looks like a working one -- a lookup against three rows of five reads
#: exactly like a lookup against all of them.
_ROWS = 5


@cache
def complexity_table() -> dict[int, tuple[int, int, int]]:
    """`complexity -> (successes needed, moderate checks, hard checks)`.

    The printed table, **read out of `rules_complexity`** rather than
    transcribed. `#1001` imported it; this is the half that retires the copy,
    and `#1049` is the issue.

    What the copy cost, which is why it is worth retiring rather than
    leaving reconciled: its first draft had the success counts right and the
    **DCs wrong** -- it assumed every primary check rolls at moderate, where
    the printed shape escalates from four moderate at complexity 1 to eight
    moderate and four hard at 5. A challenge built from all-moderate checks
    is a materially easier thing than the book's, and it would have looked
    correct forever. `check.py --only rules` caught nothing then because
    there was nothing to compare against; now there is no copy to be wrong.

    **Lazy and cached rather than read at import**, which is `dc.py`'s
    reasoning and applies here with more force: a `game.db` built before
    `#1001`'s column existed would otherwise make the whole package
    unimportable, taking down every instrument that would have explained
    why. Deferred, a stale database is a raise in the caller that asked.

    The `@cache` means a rebuild inside one process is not seen. These are
    printed numbers a re-import cannot change, and the instruments run the
    ETL in a separate process from its readers.
    """
    from combat_engine.db import game

    rows = {
        int(row["complexity"]): tuple(int(row[c]) for c in _COLUMNS)
        for row in game().execute(
            f"SELECT complexity, {', '.join(_COLUMNS)} FROM rules_complexity"
        )
    }
    if len(rows) != _ROWS:
        raise ValueError(
            f"rules_complexity holds {len(rows)} of {_ROWS} printed rows, so"
            f" no skill challenge can be sized -- rebuild the database"
            f" (`scripts/build.py`). See #1001 for the import."
        )
    return rows


@cache
def advantages(complexity: int) -> int:
    """How many advantages the table gives a challenge of this complexity. #2375."""
    from combat_engine.db import game

    row = game().execute("SELECT advantages FROM rules_complexity WHERE complexity = ?",
                         (complexity,)).fetchone()
    return int(row["advantages"]) if row else 0


#: What a successful secondary skill check is worth. Both readings are printed
#: and a module says which it means; this is the default when it does not.
#:
#: **`bonus` is the default, and that is a measured call rather than a taste.**
#: With `success`, the fixture challenge was won 5 times out of 5 and three of
#: its four successes came from easy-DC secondary rolls -- the party finds its
#: best secondary, rolls at a DC nine levels easier, and the primary skills the
#: challenge is *about* barely come up. Capping each secondary at one use does
#: not fix it, because there are usually three of them and a complexity-1
#: challenge needs four successes.
#:
#: As a bonus to the next primary check, a secondary does what the word means:
#: it helps, from an angle, and the challenge is still decided on the skills it
#: named first.
#:
#: **`success` was the other option and it is gone.** Camille's call,
#: 2026-10-30, asked directly and answered "yes" to retiring it. Three
#: things agreed:
#:
#: * **DMG2 does not list it.** Its five printed secondary effects are
#:   cancel a failure, give a bonus, grant a reroll, open another skill,
#:   and raise a primary's success cap -- and the standing instruction is
#:   that DMG2 wins where the two books differ. #984.
#: * **the measurement above**, which was already recorded here;
#: * **nothing used it.** Measured before cutting: the one converted
#:   challenge sets `bonus`, and no driver referenced it.
#:
#: The field stays, so a module that spells `secondary_grants: "bonus"`
#: still parses and a module that spells `"success"` is now refused
#: rather than silently reinterpreted.
SECONDARY_GRANTS = ("bonus",)

#: What a secondary success adds to the next primary check under `bonus`.
SECONDARY_BONUS = 2

#: What a failed secondary does when its page does not count it as a failure:
#: nothing, or it makes the next check that much harder. #2237.
MISSES = ("nothing", "harder")

#: DMG2's five printed effects a successful secondary check can accomplish,
#: as `Try.grants`. The book lists them as alternatives for one check, so a
#: module picks one **per skill** rather than one per challenge -- which is
#: the difference between this and `SECONDARY_GRANTS`, the older scene-wide
#: field that now holds only `bonus`.
#:
#: * `bonus` -- +2 to the next primary check. The default and the only one
#:   any converted challenge uses.
#: * `cancel` -- take a failure back off the tally.
#: * `reroll` -- the next primary check that fails is rolled again.
#: * `open` -- `grants_to` becomes usable as a primary for the rest of the
#:   challenge.
#: * `raise_cap` -- `grants_to`'s success cap goes up by one.
#:
#: **Two of them need a `grants_to` and three must not have one**, which is
#: checked at parse: an effect aimed at nothing, or carrying a target it
#: cannot use, is an authoring mistake that would otherwise be silent.
SECONDARY_EFFECTS = ("bonus", "cancel", "reroll", "open", "raise_cap")

#: The effects that name another skill. The rest are refused one.
SECONDARY_NEEDS_TARGET = ("open", "raise_cap")

#: DMG2's two printed group-check thresholds, as `Try.group`.
#:
#: > *"In a group check, everyone makes a specified skill check, and the
#: > group scores a success if at least a certain number of characters beats
#: > the set DC. For example, you might call for a group Endurance check,
#: > with the group succeeding if at least half the characters succeed [...]
#: > but if even just one character succeeds, the group gets [the success]."*
#:
#: **Words, not a count.** `half` depends on how many characters are
#: standing, which a module cannot know when it is written -- and these two
#: are what the page prints. "A certain number" would allow an arbitrary
#: threshold; that is a house rule rather than a fidelity gap and is left
#: out deliberately. #984.
GROUP_THRESHOLDS = ("half", "one")

#: The action a skill check costs **inside a fight**, from DMG2 chapter 3:
#: *"In an in-combat skill challenge, each skill check needs an associated
#: action type -- standard, move, or minor. Using move or minor actions for
#: skill checks can make it easier for the characters to fight and pursue
#: the challenge at the same time."*
#:
#: So the cost is **per check, not per scene** -- which is the field
#: `Scene.primary` was short by, and the reason an in-combat challenge could
#: not be declared. DMG1's own worked sample prints four skills at three
#: different costs, so one cost for the whole scene was never going to
#: express it.
#:
#: Spelled as the engine spells them, because `run` hands each straight to
#: `Encounter.spend` through `ActionType` -- a fourth word here would be a
#: word with no action behind it.
IN_COMBAT_ACTIONS = ("standard", "move", "minor")

#: The hardest an in-combat challenge may be. DMG2, stating it as a rule
#: rather than as advice: *"Don't create challenges of complexity 3 or
#: higher that you intend to take place in the midst of combat -- there
#: won't be enough monsters to keep the characters busy, or the challenge
#: will take up too much of the party's attention."*
#:
#: DMG1 agrees from the other direction -- *"for challenges that work as
#: part of a combat encounter, set the complexity lower"* -- and its worked
#: sample is complexity 2. So this is a bound both books state and it makes
#: the feature smaller than it looks: 4 or 6 successes, never 12.
IN_COMBAT_MAX = 2

#: How many failures lose a challenge, whatever its complexity. A page may
#: print its own number: see `Scene.failures`.
FAILURES = 3


class ModuleError(Exception):
    """A module file that cannot be played, with every reason at once."""

    def __init__(self, path: Path, problems: list[str]) -> None:
        self.path = path
        self.problems = problems
        lines = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"{path}: {len(problems)} problem(s)\n{lines}")


#: What a ref looks like: a letter-prefixed id, optionally with a card
#: suffix -- `m1234`, `m1234a5`, `p704`, `cf:cleric-warpriest-f11s3`.
#: Deliberately loose about the *body*: this only has to tell a ref from a
#: printed word, and `reflavour.apply` is what refuses one that resolves to
#: nothing. #985.
_REF_SHAPED = re.compile(r"^(?:[a-z]{1,3}:)?[a-z]\d[\w:-]*$|^[a-z]{2,3}:[\w-]+$")
#: "Area 940: ", "Encounter C2: ", "B12: " before what a scene is called.
_NUMBERED = re.compile(r"^(?:[A-Za-z]+ )?(?:[A-Za-z]-?)?\d+[A-Za-z]?(?:-\d+)?: *(?=\S)")


@dataclass(frozen=True)
class TrapSpec:
    """A trap or hazard the page prints in a fight, by its name or `t:` ref.

    Looked up among traps only. One that is not found is said and left out:
    a random trap is not what the page meant. #2002.
    """

    name: str = ""
    count: int = 1
    #: It takes its turns from round one, and waits for nobody to set it off. #2250.
    awake: bool = False
    #: It neither hurts the scene's foes nor is set off by them.
    spares_foes: bool = False


#: What can bring a line of foes in, besides a round (`at`). #2015.
#:
#: `heard the fight` is not here: that is a walk, so it is a round.
WHENS = {
    #: This power hits somebody. A ref.
    "hit_by": str,
    #: This many of their own kind are dead.
    "fallen": int,
    #: No more than this many of the others are up, with everybody a round brings in, and
    #: at least one is.
    "left": int,
    #: This many heroes are bloodied at once.
    "bloodied_heroes": int,
    #: A d20 at the top of each round after the first comes up this or higher.
    "roll": int,
    #: Everybody of this name has had a turn, or is dead. They come in right
    #: behind the last of those and stay there in the order. #2297.
    "acted": str,
    #: A hero has come onto a square of this letter of the map. #2435.
    "reached": str,
}


@dataclass(frozen=True)
class Until:
    """Everything here has to be so. 0, False and empty ask nothing. #1873."""

    bloodied: bool = False
    #: At this many hit points or fewer.
    hp: int = 0
    #: No more than this many of its side still fighting, itself counted.
    left: int = 0
    #: This many of somebody are dead: the page's name for them, and how many.
    fallen: tuple[tuple[str, int], ...] = ()
    #: What it does then: a word of `STOPS`. #2067.
    how: str = "runs"


#: Where a line of foes starts. `beside` takes a name from the scene. #2056.
SPREAD, WAY, BESIDE = "spread", "in the way", "beside"
#: For a line that comes later, over the wall of a `gated` room. #2053.
OVER = "over the wall"

#: On a map, what puts a foe in the fight: only that it sees the party, or nothing, as
#: it is in it from the start. Nothing said: it sees or hears. #2297.
SEES, START = JOINS = ("sees", "start")

#: How a foe stops.
STOPS = ("runs", "yields")


@dataclass(frozen=True)
class Talk:
    """What it takes to make a foe give up that would not by itself."""

    #: What a player is offered: "tell her that she has lost".
    what: str
    skills: tuple[str, ...]
    dc: int
    #: Only from somebody who is not bloodied.
    unbloodied: bool = False


@dataclass(frozen=True)
class Quits:
    """When a foe stops fighting, by the page. The first of `when` that is so."""

    when: tuple[Until, ...] = ()
    #: The page's own words as it does, to the players.
    says: str = ""
    #: Swing at one that gave up, even a miss, and all of this line that gave
    #: up are back in the fight. Else it takes a wound, and wakes only that
    #: one. #2067.
    together: bool = False
    #: It gives up only if a hero wins this roll, for a standard action. They may
    #: try again.
    talk: Talk | None = None


@dataclass(frozen=True)
class FoeSpec:
    """One line of a scene's opposition: *four of something, roughly like this*.

    `name` is the module's own word for the creature and is the **only** field
    that usually matters -- `cast_list` looks it up in the localisation and for
    a 4e module it resolves. Everything below it is what the fallback works
    from, and what a module from another edition will be carrying instead.
    """

    count: int = 1
    #: What the module calls it. Lives only in the git-ignored module file;
    #: never written to `game.db`, never put in a spec.
    name: str = ""
    #: Origin, kind and keyword words -- matched against the creature's own
    #: `keywords`, `kind` and `origin` columns when the name does not resolve.
    words: tuple[str, ...] = ()
    role: str = ""
    rank: str = "standard"
    #: The level the page prints for it. Read only when somebody else has to
    #: stand in. 0 is "the page gives none". #1997.
    level: int = 0
    #: The round this line walks on. 1 is on the board before the first
    #: turn, which is what every line meant before arrivals existed. #962.
    at: int = 1
    #: Repeat every this many rounds from `at`. 0 is "once".
    #:
    #: The module's own wave prints *"at the start of each round, three
    #: more emerge"*, so a repeat is the shape it needs rather than a list
    #: of rounds.
    every: int = 0
    #: The last round a repeat may arrive on. **Required with `every`**, and
    #: refused without it: *"they keep coming until the building is
    #: a round cap, and unbounded reinforcements are an unbounded fight.
    until: int = 0
    #: Does this line earn XP. The module states its own cutoff -- only
    #: its earliest waves count toward the reward -- which is also what
    #: keeps a ten-round fight from being worth an arbitrary amount.
    #:
    #: On a line of allies: do they take a share of the party's XP. #2017.
    worth: bool = True
    #: On a line of allies: no more of them than there are heroes. #2017.
    per_hero: bool = False
    #: On a line of allies: the earlier fight they were in. Only as many as
    #: lived through it are here, and none if it was never fought. #2017.
    lived: str = ""
    #: On a line of allies: here only if this has happened, and not if that has. Each
    #: is a flag or an earlier scene. #2017.
    comes_if: str = ""
    unless: str = ""
    #: On a line of allies: healing surges the page prints for one. They then fall
    #: like a hero, and lie there until helped, where others die at 0. #2017.
    surges: int = 0
    #: On a line of foes with `quits`: the flag that goes up if one of them gave up or
    #: got away, and lives. #2017.
    spared: str = ""
    #: Cards this line also has, by **ref**. #985.
    #:
    #: DMG2's theme step 4 adds powers to a stat block, and this is the
    #: only way a module can ask for it. **Refs, never names** -- the rest
    #: of this dataclass takes the module's own words because a module from
    #: another edition carries words, but a card has no fallback: a word
    #: here would be a printed name in a field the engine reads, and there
    #: is nothing to match it against.
    #:
    #: The first field on this spec that states a *reflavour*. `levels` is
    #: computed by `cast_list` from the level gap rather than asked for, so
    #: there was no precedent and this is it.
    powers: tuple[str, ...] = ()
    #: What brings them, for a line no round brings: a word of `WHENS` and its
    #: value. In place of `at`. #2015.
    when: tuple[str, str | int] | None = None
    #: Who has to be up to bring this line in: the page's name, and how many.
    #: With fewer of them it never comes. #2018.
    needs: tuple[tuple[str, int], ...] = ()
    #: The page's own words as they arrive, to the players.
    says: str = ""
    #: When it runs or gives up. None fights to the death. #1873.
    #: The page's own hit points, for one the book makes tougher or weaker than
    #: the creature it is.
    hp: int = 0
    #: How big the page says it is, for one whose creature here is another size. #2481.
    size: str = ""
    #: What it has left as it comes in, where the page has it hurt already.
    hurt: int = 0
    #: Powers it has used already, by ref, where the page says so.
    spent: tuple[str, ...] = ()
    quits: Quits | None = None
    #: Where it starts, in the page's sense: a word, and a name for `beside`.
    #: None keeps the row everybody is dealt into. #2056.
    stands: tuple[str, str] | None = None
    #: The foes here who act first, by name: these go right after them all fight. #2297.
    goes_after: str = ""
    #: The foes here it starts on the back of, by name: one each. #2392.
    rides: str = ""
    #: It is on nobody's side, and fights the party's other foes as well. #2393.
    apart: bool = False
    #: Can it open a door in the fight? None goes by what it is: an animal or a mindless
    #: thing can't, and the page may say that this one does, or that this one doesn't. #2309.
    opens_doors: bool | None = None
    #: On a map, what puts it in the fight. A word of `JOINS`, or empty: it
    #: sees the party or hears the fight. #2297.
    joins: str = ""
    #: The letter of the map it starts at, or comes in at. Two lines of one name need
    #: it, or either may stand on the other's squares. #2417.
    spot: str = ""

    @property
    def arrives(self) -> bool:
        """Is this line a reinforcement rather than part of the opening board."""
        return self.at > 1 or bool(self.every) or self.when is not None

    def due(self, round_now: int) -> bool:
        """Does this line walk on at the start of `round_now`."""
        if round_now < self.at:
            return False
        if round_now == self.at:
            return True
        if not self.every:
            return False
        if self.until and round_now > self.until:
            return False
        return (round_now - self.at) % self.every == 0


#: What a quest is, and what it is worth saying about one.
#:
#: The DMG lists quests first among what an adventure is made of, and sets a
#: level's budget as *"six to eight encounters, one major quest, and one
#: minor quest per character"* -- so a quest is a third of the level's XP
#: structure rather than decoration. The converted adventure prints two and
#: nothing carried either.
#:
#: > **Major quests** [...] are the main story arc. **Minor quests** are the
#: > subplots [...] Often, minor quests matter primarily to a particular
#: > character or perhaps a subset of the party.
QUEST_KINDS = ("major", "minor")

#: The states a quest moves through. **Not a boolean per quest**, which is
#: what #940's comment rules out:
#:
#: > *You can present quests that conflict with each other* -- so two active
#: > quests may be mutually exclusive, and completing one must be able to
#: > fail the other. A set of independent booleans cannot express that.
#:
#: `""` is a quest the module declares and has not offered yet, which is the
#: mid-combat grant the same comment names: *"the characters gain a minor
#: quest"* in a scene that is not a roleplay scene.
QUEST_STATES = ("", "open", "done", "failed")

#: What a scene may charge the party for losing it.
#:
#: Camille's ruling -- *"skill challenges should never prevent the plot from
#: progressing"* -- is DMG2's printed rule, and DMG2 answers the obvious
#: follow-up:
#:
#: > *focus the challenge on what the PCs' necessary victory costs them,
#: > rather than on winning or losing. On either a success or a failure, the
#: > characters will move on to the same obstacle. However, on a failure,
#: > they move on at a significant disadvantage.*
#:
#: So a loss costs something and the exit is unchanged. `on_failure` is still
#: there for the modules that branch; this is the option for the ones that
#: should not have to.
#:
#: **One mechanism for every kind, not one for challenges.** #975's own
#: comment makes the case: DMG2's three-position taxonomy -- clean, at a
#: cost, failed -- names *"fewer healing surges or daily powers"* for a
#: costly **combat** win and this body proposes the same list for a lost
#: challenge. Keying it on `Scene.kind` would build it twice.
#: `failure` is the one that lands later: another challenge, named by
#: `Cost.scene`, starts that many failures down. #1931.
#: `success` lands the same way and asks that many more to win. #1947.
COSTS = ("surge", "action point", "rest", "failure", "success",
         "encounter power", "daily power")

#: The costs that can last until the adventure is over. #1948.
LASTING = ("surge", "encounter power", "daily power")

#: The costs that wait for a later challenge, named by `Cost.scene`.
LATER = ("failure", "success")

#: Environmental dangers and the Endurance DC each one imposes, printed.
#:
#: **Fixed numbers, not a level band.** `dc.py`'s table scales with level
#: because a skill challenge is pitched at the party; weather is not, and the
#: page prints one DC per condition. Reading these off `dc(level, band)`
#: would have made frigid cold easier for a stronger party, which is the
#: opposite of what the rule says.
#:
#: A separate vocabulary from `TERRAIN_WORDS`, which is what a *board* is
#: made of -- ice, snow, aquatic. A snowstorm a party walks through for eight
#: hours and a patch of ice they fight on are different facts. #971.
DANGERS = {
    "severe weather": 20,
    "high altitude": 21,
    "cold": 22,
    "heat": 22,
    "extreme altitude": 26,
    "frigid cold": 26,
    "stifling heat": 26,
    # **Two rows this table was short of, read off the page rather than off
    # the issue that quoted it.** `#971` quoted the rule and seven
    # conditions; the printed table has **nine**. Found by extracting the
    # page from `resources/` before writing the deprivation half, which is
    # the standing rule about a quoted table -- and here it was the code
    # that was short rather than the quote that was wrong.
    "pervasive smoke or ash": 26,
    "pervasive necromantic energy": 31,
}

#: How long the rule of three gives a character before the checks start,
#: **in days**, by what they are going without. DMG p159, read off the page:
#:
#: > *"When deprived of food, water, or air, the rule of three applies. An
#: > adventurer can handle three weeks without food, three days without
#: > water, and three minutes without air outside of strenuous
#: > situations."*
#:
#: **Air is deliberately absent.** Three minutes is rounds, not days, and
#: it is the in-fight rule -- `engine/suffocation.py`, `#1115`. A scene
#: clock cannot express it and a module stating `without: [air]` would be
#: asking this component for the wrong rule, so the validator refuses the
#: word rather than quietly charging a day for it.
#:
#: Three weeks is 21 days, stated as the arithmetic rather than as 21 so
#: the page's own words are checkable against it. #971.
DEPRIVATIONS = {
    "food": 3 * 7,
    "water": 3,
}

#: What the first check after the grace period has to beat, and what each
#: one after it adds.
#:
#: > *"At the end of the time period (three weeks, three days, or three
#: > minutes), the character must succeed on a DC 20 Endurance check.
#: > Success buys the character another day (if hungry or thirsty), or
#: > round (if unable to breathe). Then the check is repeated at DC 25,
#: > then at DC 30, **and so on**."*
#:
#: **"And so on" is why there is no ceiling here.** The obvious reading of
#: "20, then 25, then 30" is a three-step ladder that stops, and `#971`'s
#: own comment quoted it as *"the escalating DC 20/25/30"* -- which would
#: cap a two-month starvation at a DC a level-30 character passes on a 1.
#: The page does not stop, so neither does this.
DEPRIVATION_DC = 20
DEPRIVATION_STEP = 5


#: *"Every eight hours within an area of environmental danger, the character
#: must succeed on an Endurance check."*
EXPOSURE_HOURS = 8

#: *"During the six hours that include extended rest, the character gets a
#: +2 bonus to Endurance checks because he's resting and not exerting
#: himself."*
SHELTERED = 2


#: How ready the opposition is when the party arrives. The DMG's four
#: monster-readiness states, and the two in the middle are the ones with a
#: consequence here: asleep or distracted and the defenders are **surprised**,
#: which is a free round for the party.
#:
#: **The Stealth contest is deliberately skipped.** The book offers it as the
#: fuller version -- the party member with the lowest Stealth rolls once for
#: the group, against passive Perception -- but a converted adventure *states*
#: in its prose that a creature is dozing by a fire rather than asking the DM
#: to roll for it. So the module says, and the printed modifiers that only
#: feed that contest (-5 asleep, -2 distracted) are **not** carried: a
#: modifier nothing consults is this project's commonest bug.
#:
#: `alert` is accepted and does nothing yet, which is said out loud rather
#: than implied -- its printed effects are active Perception each round,
#: prepared defences and the best positions, and none of those has a
#: mechanism here. #945.
READINESS = ("ready", "asleep", "distracted", "alert")

#: The states that hand the party a surprise round.
CAUGHT = ("asleep", "distracted")

#: What a timeline entry counts in. Scenes played and extended rests taken
#: are the two units the book's own examples use -- *"a festival day"*, *"the
#: night of the full moon"* -- and a tick per scene transition is the coarsest
#: thing that can express any of them. Deliberately **not** a real clock.
UNITS = ("scene", "rest")


@dataclass(frozen=True)
class Quest:
    """Why the party is doing any of this, and what finishes it.

    `done_when` is a **scene id or an affordance id**, both of which the
    module already names, so nothing new has to be invented for a quest to
    know when it is over.

    `offered_by` is the scene that grants it, for a quest the party does
    not start with. Any kind of scene may grant one.

    `fails` names other quests this one's completion ends -- the conflict
    case, which is why a quest has a state rather than a flag.

    `xp` is the figure the page prints, which is the whole party's. #1976.
    """

    id: str
    kind: str = "major"
    xp: int = 0
    done_when: str = ""
    offered_by: str = ""
    fails: tuple[str, ...] = ()
    says: str = ""
    #: An ally in the `done_when` fight, by the name the scene gives. If they
    #: die in it the quest is failed, even if the fight is won. #2069.
    keeps: str = ""
    #: What the page pays the party for it, in gold, all of them together. #2237.
    coins: int = 0


@dataclass(frozen=True)
class Warned:
    """What is different here if somebody ran from an earlier fight. #2098.

    One that gave up warns nobody. `by` is any of these fights, or a talk that
    went wrong: losing that is a warning by itself. #2239.
    """

    by: tuple[str, ...] = ()
    #: Only these bring word, by the page's name. Empty is anybody.
    who: tuple[str, ...] = ()
    #: How ready they are then, in place of the scene's own.
    readiness: str = ""
    #: The round those who ran come in: 1 is here from the start, 0 not at
    #: all. They were paid for when they ran.
    join: int = 0
    #: Read to the players on arriving.
    says: str = ""

    def brings(self, name: str) -> bool:
        return not self.who or name in self.who

    def told(self, fled: dict[str, dict[str, list[int]]],
             lost: Collection[str] = ()) -> bool:
        """Did word get here, given who ran from where and which talks failed?"""
        return bool(set(self.by) & set(lost)) or any(
            self.brings(name) for one in self.by for name in fled.get(one, ()))


@dataclass(frozen=True)
class Bite:
    """What a failure in a long challenge does, when it happens. #2374.

    A page may print one for each: talk of the party, then guards who are ready for
    it. It holds in every fight the challenge covers, unless the party wins it.
    """

    #: How many failures bring it on.
    at: int
    #: Read to the players then, and kept, under this name.
    says: str
    about: str
    #: Nobody there is asleep, idle or crept up on any more.
    rouses: bool = False
    #: And they lie in wait, where the page has none waiting already.
    ambush: Ambush | None = None


@dataclass(frozen=True)
class ReadIf:
    """Words a scene opens with only if the quests went a certain way. #2069.

    Every part that is stated has to hold. `least` and `most` count how many
    of `among` are done.
    """

    says: str = ""
    done: tuple[str, ...] = ()
    undone: tuple[str, ...] = ()
    among: tuple[str, ...] = ()
    least: int | None = None
    most: int | None = None

    def holds(self, quests: dict[str, str]) -> bool:
        """Whether these are the words, given each quest's state."""
        def did(ident: str) -> bool:
            return quests.get(ident) == "done"

        many = sum(did(q) for q in self.among)
        return (
            all(did(q) for q in self.done)
            and not any(did(q) for q in self.undone)
            and (self.least is None or many >= self.least)
            and (self.most is None or many <= self.most)
        )


@dataclass(frozen=True)
class Cost:
    """What losing this scene costs, applied with the exit unchanged.

    `says` is shown **before** the scene runs, because DMG2's framing
    advice is to *"build tension by showing players the negative
    consequences of failure"* -- a cost discovered afterwards is a
    punishment, and one stated beforehand is a stake.
    """

    what: str = "surge"
    #: How many, per character.
    each: int = 1
    says: str = ""
    #: The challenge a `failure` or `success` cost lands on.
    scene: str = ""
    #: Charged only when the successes scored are in this range, both ends
    #: included. Pages price a lost challenge by how well it went. `None` is
    #: no bound, which is a flat cost. #1931.
    least: int | None = None
    most: int | None = None
    #: No rest gives it back until the adventure is over. #1948.
    lasting: bool = False

    @property
    def tiered(self) -> bool:
        return self.least is not None or self.most is not None

    def due(self, successes: int) -> bool:
        return ((self.least is None or successes >= self.least)
                and (self.most is None or successes <= self.most))


@dataclass(frozen=True)
class Gift:
    """What a won talk costs. A party that cannot pay it has not won. #2237."""

    gp: int
    #: Successes with this skill bring it down: `(how many, the new price)`.
    skill: str = ""
    less: tuple[tuple[int, int], ...] = ()

    def price(self, won_with: Mapping[str, int]) -> int:
        had = won_with.get(self.skill, 0)
        return min([self.gp, *(gp for at, gp in self.less if had >= at)])


def _as_gift(raw: Any, where: str, skills: Collection[str],
             problems: list[str]) -> Gift | None:
    if raw is None:
        return None
    try:
        out = Gift(raw["gp"], raw.get("skill", ""),
                   tuple((r["at"], r["gp"]) for r in raw.get("less", ())))
        good = (not set(raw) - {"gp", "skill", "less"}
                and all(type(n) is int and n > 0
                        for n in (out.gp, *(n for r in out.less for n in r)))
                and bool(out.less) == bool(out.skill)
                and (not out.skill or out.skill in skills))
    except (KeyError, TypeError, AttributeError):
        good = False
    if not good:
        problems.append(
            f"{where}: a gift is gp, and maybe skill (a primary one) with less, a list "
            f"of at (successes) and gp, on a skill challenge; got {raw!r}")
        return None
    return out


@dataclass(frozen=True)
class Learned:
    """Something a challenge tells the party once they score this many. #1931.

    Won or lost: the page that needs it prints a losing party's share of what
    a winning one hears, by successes.
    """

    at: int
    says: str
    #: Who or what it is about, by name. **The DM finds it again by this**, so
    #: it is the word a player would use when they ask.
    about: str


@dataclass(frozen=True)
class Timed:
    """One timeline entry: a scene that happens *to* the party, on the clock.

    The DMG's structural tool for an adventure that is not a dungeon --
    events that fire whether or not the party went looking, and the half
    that makes it not railroading:

    > *events on the timeline could trigger **unless** the characters
    > manage to prevent them*

    So an entry carries both halves. `when` and `unit` are when it is due;
    `unless` is what cancels it, and is either a scene id the party has
    already played or a module flag that is non-zero. An entry with no
    `unless` is inevitable, which the book also allows -- a solar eclipse
    is nobody's fault.

    `says` is told to the players when the entry is announced, because
    DMG2 is explicit that a deadline is no use as pacing if it is a
    secret: *"Tell the players up front."*
    """

    when: int = 0
    scene: str = ""
    unit: str = "scene"
    #: A scene id already played, or a flag that is non-zero. Either
    #: cancels the entry for good.
    unless: str = ""
    says: str = ""


@dataclass(frozen=True)
class Grant:
    """Something the scene hands the party.

    `what` is the module's own word for it **or** the item ref, and
    `loot.find` takes either -- the same dual shape `Objective.foes` has.
    A converted module writes what the page printed; the tracked fixture
    writes the ref, because a name must not enter a tracked file.

    Any kind of scene may carry one. An adventure hands things over in a
    conversation, at the end of a fight and over a night's rest, so this
    is in no kind's `unused` list.
    """

    #: The module's word for the thing, or its item ref.
    what: str = ""
    count: int = 1


#: Every place a thing can be worn, as `item.slot` spells it.
WORN = ("weapon", "implement", "armor", "neck", "arms", "head", "hands",
        "feet", "waist", "ring")


@dataclass(frozen=True)
class Find:
    """One thing in a scene's printed treasure. #1930.

    **An item or a price, never both.** `gp` is what the page says a gem or
    a jewel is worth, and those become coins the way the page converts them.
    Without it this is a magic item: the page's own word for it, or a level
    and no word where the page leaves the choice to the table.
    """

    what: str = ""
    gp: float = 0
    #: The item's level. With `what`, the rung that was found, and what to
    #: give instead when no item by that name is written.
    level: int = 0
    count: int = 1
    #: Where the page leaves the choice open: the kinds of item it may be, as
    #: `item.slot` spells them, up to that level, and how rare. #2216.
    of: tuple[str, ...] = ()
    rarity: str = ""


@dataclass(frozen=True)
class Haul:
    """What a page says is there to be taken, for the whole party. #1930."""

    #: In gold pieces, so 40 silver is 4.
    coins: float = 0
    finds: tuple[Find, ...] = ()


#: The choices `gist.weave` writes on a scene whose fight waits on the party.
START_FIGHT = "start-a-fight"
SETS_OFF = "sets-off-"

#: How many beats a roleplay scene runs before it gives up and takes its first
#: exit. A backstop, not a target -- a scene that has not resolved in six
#: exchanges is a scene the module did not finish writing, and a loop with no
#: bound is worse than an early exit.
MAX_BEATS = 6


@dataclass(frozen=True)
class Puzzle:
    """A challenge aimed at the player rather than at the character. #960.

    The DMG gives a third of its noncombat chapter to this and the design
    constraint is its own sentence: a puzzle *"tests the capabilities of the
    players at the table instead of their characters"* and, unlike a trap
    or a skill challenge, *"does not"* involve die rolling to represent what
    a character can do.

    So there is almost no mechanism here: a prompt, the answers that count,
    and a way to be stuck without the story stopping. Four of the book's
    forms are pure text and need nothing else -- a riddle, a logic puzzle, a
    cryptogram, a message concealed in prose. The grid forms want a rendered
    prop and are out of scope for a text engine.

    **`answers` is matched loosely and that is deliberate.** A player types
    a word, not a key: case, surrounding punctuation and articles are
    stripped before comparing, because refusing *"The crown"* against
    *"crown"* would be the engine testing typing rather than solving. A
    module that wants one exact spelling states exactly one answer; a module
    that wants synonyms states several.

    **`clues` is spent in order, one per successful check.** The printed
    rule gives three kinds of hint -- *"a small part of the puzzle, one
    right move, or a clue toward a new way of thinking about the puzzle"* --
    which is a progression, so the order a module writes them in is the
    order they arrive.
    """

    prompt: str
    #: What counts as solved. Empty is refused at load: a puzzle nobody can
    #: answer is a scene that can only ever end stuck, which reads exactly
    #: like a puzzle nobody solved.
    answers: tuple[str, ...] = ()
    clues: tuple[str, ...] = ()
    #: Which checks the "get a clue" rule may roll. The page says
    #: *"Intelligence checks or various skill checks"*, so a module states
    #: which, and the default is the five knowledge skills -- the ones an
    #: Intelligence score is read through in this engine, since a bare
    #: ability check is not something `skills.check` expresses.
    skills: tuple[str, ...] = ()
    #: How many answers before the party gives up. Three, because the
    #: printed concession is a *hint* per check rather than an unlimited
    #: retry, and an unbounded loop is what `#965`'s walk guard exists for.
    tries: int = 3
    #: Solved by saying things in an order: each list is one order, each step
    #: in it the words that name that step. **Every one of them has to be
    #: right**, so a key and the hole it goes in are two lists. #2207.
    orders: tuple[tuple[tuple[str, ...], ...], ...] = ()
    #: What the players are told as they give up, where the page says how the
    #: party gets on without the answer.
    stuck: str = ""
    #: Whether solving it earns XP. A page that prices its encounters and
    #: gives this one no number says no.
    worth: bool = True


#: The printed five, DMG2 page 22, in the order the page bullets them. Kept
#: whole even though one is built, because the set is the vocabulary and
#: re-deriving it from the page is the cost `#976` already paid once.
#:
#: **Only `interaction` is built**, and the parse refuses the other four
#: rather than accepting them inert. Each of those four turns on *"Tell them
#: whom they will portray -- their own characters or other NPCs"*, which is a
#: slot-to-persona binding this engine does not have: `Campaign.control` maps
#: a slot to human-or-AI and nothing maps a slot to somebody who is not the
#: character sitting in it. `interaction` is the one type where everybody
#: plays themselves, which is why the issue called it the type needing
#: nothing new -- and it was right.
#:
#: **Four of the five are the page's own words and the second is not**, which
#: is the one rule biting a vocabulary: the page's word for it is part of a
#: printed power's name, so `leaks.py` refused it and `lookback` is the
#: substitute. Nothing reads these strings but the refusal below and a module
#: author, so the cost is one word of fidelity in a list that is documentation
#: either way. Worth knowing that `dream` is **also** part of a printed name
#: and passes only because the gate waives it as a common word -- the blind
#: spot `--cited` exists for, and acceptable here because an author writing
#: `dream` in this field means the English word.
VIGNETTE_TYPES = ("interaction", "lookback", "dream", "transition", "teaser")

#: The types whose slot binding exists. See `VIGNETTE_TYPES`.
VIGNETTE_BUILT = ("interaction",)


@dataclass(frozen=True)
class Side:
    """One party to a vignette's conflict, and what it is after.

    *"Then lay out the conflict that drives the scene, preferably between
    two characters or sets of characters. Establish the goal each side
    pursues."* So a side is a set of participants plus one goal, and both
    halves are required -- a side with no goal cannot be said to have
    achieved it, which is what decides the scene's outcome below.
    """

    name: str
    goal: str
    #: Party slots on this side. A slot on no side is in the scene and not in
    #: the conflict, which the page allows: *"designating which players you
    #: want to participate"* is a selection, not the whole table.
    slots: tuple[int, ...] = ()
    #: Affordance ids that mean **this side got its goal**. The printed
    #: conclusion is stated in exactly those terms -- the players either
    #: *"compromise, allowing both sides to achieve their goals"*, or *"one
    #: side capitulates"* -- so the module says which won affordance counts
    #: as whose goal, and `run._vignette` reads the two answers off
    #: `Playing.found`. No judging, and no model.
    wins: tuple[str, ...] = ()


@dataclass(frozen=True)
class Vignette:
    """A scene that is a conflict and two goals, resolved by talking. #976.

    DMG2 gives this its own section and its resolution mechanism is the
    reason it belongs here rather than under `skill_challenge`: *"Vignettes
    can unfold through dialogue alone, without resorting to skill checks."*
    So the mechanical content of a vignette is almost entirely the framing --
    who is in it, what the conflict is, what each side wants -- and the beat
    loop already plays the rest.

    **The difference from a `roleplay` scene is not the beats, it is the
    stakes.** `run._roleplay` returns immediately for a scene with no
    affordances, NPCs or lore, because a scene with nothing written to do is
    its brief printed and on. A vignette has something to do with none of
    those three: two characters want incompatible things. That is why it is
    a kind and not a flag.

    **Three outcomes, which is the page's own list** -- compromise, where
    both sides reach their goal; capitulation, where one does; and impasse,
    where neither does. The third is not a failure: *"An impasse can be a
    strong outcome because it leaves unanswered questions the players can
    deal with in subsequent scenes."*
    """

    conflict: str
    #: Exactly two. *"preferably between two characters or sets of
    #: characters"* -- and more than two makes "both sides" meaningless,
    #: which is the phrase the whole conclusion is written in.
    sides: tuple[Side, ...] = ()
    kind: str = "interaction"


@dataclass(frozen=True)
class Tongue:
    """Words in a language, and what they mean to a hero who has it. #2176.

    Without one, the player is told only that nobody knows the language.
    """

    language: str
    means: str


@dataclass(frozen=True)
class Notice:
    """What a sharp-eyed character sees or hears just before a fight. #1928.

    Everybody rolls once per skill and whoever beats `dc` is told `says`. It
    costs no action. Not `Lore`, which a character already knew and which a
    fight never reads.
    """

    skill: str
    #: The page's number, and required: a line nobody priced is read-aloud
    #: text and belongs in `sets`.
    dc: int
    #: The page's own words, shown to the player as they are.
    says: str
    #: What it is about, by the word a player would ask with, as
    #: `Learned.about` is. Empty is shown once and not kept. #1935.
    about: str = ""
    #: What only a hero with the language makes out, of those who beat `dc`. With
    #: one, `dc` may be 0, for words nobody can miss, and `says` may be empty.
    tongue: Tongue | None = None


@dataclass(frozen=True)
class Found:
    """A letter, a map or a mark the party finds once the fight is won. #1964.

    Books put their clues here, and a converted fight had nowhere to keep one.
    """

    says: str
    #: What it is, by the word a player would ask with. The record is read by it.
    about: str
    #: Both only when the page makes somebody look for it.
    skill: str = ""
    dc: int = 0
    #: The room this lets the party into: a secret door. Until it is found the
    #: door there is not a way on, not even as the book's next step. #2167.
    opens: str = ""
    #: What is written on it, where that is not in Common.
    tongue: Tongue | None = None


@dataclass(frozen=True)
class Ambush:
    """The other side is hiding, and who fails to notice loses a round. #1947.

    Pages print it four ways: a roll or a passive score, and either each
    character answers for themself or one who notices is enough for everybody.
    """

    dc: int
    skill: str = "perception"
    #: Compare the passive score instead of rolling.
    passive: bool = False
    #: One who notices is enough: nobody is caught.
    warns: bool = False
    #: One who notices gives the party the free round instead.
    turns: bool = False
    #: Missing it costs nothing. Only with `turns`.
    safe: bool = False
    #: A flag that is up, or a scene already played, and nobody is ambushed.
    unless: str = ""
    #: They only hide if word got here: the scene's `warned` says whose.
    told: bool = False


@dataclass(frozen=True)
class Feature:
    """A terrain power an author places in a room. `#1107`.

    `#980` built the mechanism -- a region carries a ref (`Zone.power`),
    `actions._terrain` offers it to whoever stands within
    `Zone.power_reach`, and `perform` runs it through
    `dsl.use(board=True)`. `Zones.create(power=...)` is the writer and its
    only caller was a driver rule, so nothing put one on a floor.

    **A position word, never coordinates**, which is the same reasoning
    `objective.POSITIONS` and `formation.BANDS` are built on: an author
    knows "the west end of the room" and does not know the board is 16x12.
    `objective.area` is the resolver, reused rather than re-derived.
    """

    #: The terrain power's ref -- an `x2_` row. Checked against the
    #: `terrain` table at load, so a typo is refused rather than placed as
    #: a region nobody can use.
    ref: str
    #: Where it sits, one of `objective.POSITIONS`.
    position: str = "centre"
    #: How many times it may be used. **0 means no limit**, which is the
    #: printed `At-Will Terrain`; a `Single-Use Terrain` row writes 1. The
    #: same convention `Zone.power_uses` already uses, so this is carried
    #: rather than translated.
    uses: int = 0
    #: How near a creature has to stand. 1 is adjacent, which covers both
    #: the printed *"adjacent to"* and *"in a square of"* -- a creature in
    #: the region is within 1 of its own square. One printed row wants 5.
    #:
    #: **0 is refused, and not because it would offer the feature to
    #: nobody.** `actions._terrain` does `reach = max(1, zone.power_reach)`,
    #: so 0 is clamped to 1 and behaves identically -- measured. It is
    #: refused because it *reads* as unset while silently meaning 1, which
    #: is the same call `formation`'s spread makes: *"zero is an unset
    #: value; a player wanting shoulder to shoulder writes 1."*
    reach: int = 1


#: A page that asks for plain Strength, and no skill: a gate forced open. #2223.
PLAIN = {"strength": Ability.STR, "constitution": Ability.CON,
         "dexterity": Ability.DEX, "intelligence": Ability.INT,
         "wisdom": Ability.WIS, "charisma": Ability.CHA}


@dataclass(frozen=True)
class Obstacle:
    """A thing in a fight a character can work on with a skill. `#1837`.

    A lock, a climbable wall, a pit to get out of, a roof that may not
    hold. Every uncovered printed check in one converted adventure was one
    of those four, and **none of the existing fields is their home**:
    `lore` is what a character already knows, `affordances` wants a beat
    loop a fight does not run, `primary`/`secondary` are a challenge's
    tally, and `terrain` is words with no skill and no DC. So a converter
    had nowhere to put a printed `Thievery DC 15` and wrote it into the
    `brief` as prose, where the engine never saw it.

    **Not `features`, which is already taken** by `#1107`'s terrain powers
    -- an `x2_` row placed on the floor. These are the opposite: nothing
    is written for them and the module states the whole thing.

    **A check costs an action, the same as an in-combat challenge's.**
    `#922` settled that for the other mechanism and the argument is
    identical: a free roll in the middle of a fight is strictly better
    than the same roll in a challenge, and nothing printed says it should
    be. So `action` is **required** rather than defaulted -- defaulting to
    `standard` is the silent wrong answer, and defaulting to a move is
    worse.

    **Scene-level, and that is a stated limit rather than the finished
    shape.** Eight of the ten printed checks name a thing that is the only
    one of its kind in the room; two name a specific door among several,
    and one a roof the party may be standing on. Those three want a
    square, `Grid.blocking` already knows which squares are which, and
    this carries no position -- so they are representable here only as
    "a locked door in this room". `#1837` holds that half.
    """

    #: **What the page calls it**, in the page's words -- `a locked tower
    #: door`. Printed when the check is offered and when it is made, so a
    #: reader can tell which of two obstacles was worked on.
    what: str
    #: A skill, or an ability by its whole name, one of `PLAIN`.
    skill: str
    #: **The printed DC, taken as printed.** Zero means the module stated
    #: none and `dc.py` answers for the scene's level instead -- which is
    #: the cross-edition case, where a 2e page gives a difficulty in words
    #: and the figure has to come from the table. A 4e page prints the
    #: number and *"the printed row wins over a printed table"*.
    dc: int = 0
    #: One of `IN_COMBAT_ACTIONS`. Required: see the class docstring.
    action: str = ""
    #: **Consecutive successes**, for the one printed check that wants two
    #: -- a metal door that has to be worked twice without a slip. A
    #: failure puts it back to zero, which is what *consecutive* means and
    #: is the difference from a challenge's running tally.
    needs: int = 1
    #: **Where on the board it is**, one of `objective.POSITIONS`, or empty
    #: for a thing that is a feature of the *scene* -- a climbable wall, a
    #: pit, the only roof in the room. Empty is the default and is what
    #: every obstacle converted before `#1842` holds, so nothing moves
    #: until a module writes one.
    #:
    #: Wanted by about a fifth of them: of 80 obstacle-shaped printed
    #: checks on combat pages, **18 (22%) name a located instance** -- *the
    #: northern set of doors*, *the central statue*, two towers whose
    #: *"doors are locked"*. Without this a module can say "a locked door
    #: in this room" and cannot say which, so two of them are one obstacle
    #: twice.
    #:
    #: A position word and never coordinates, for the reason
    #: `Feature.position` and `formation.BANDS` both give: an author knows
    #: "the west end" and does not know the board is 16x12.
    #: `objective.area` is the resolver, reused rather than re-derived.
    position: str = ""
    #: **How near a character has to stand, and `0` means standing *in*
    #: it.** The distinction `#1842` left open: *"a roof that may not
    #: hold"* is the square the character is **on**, a locked door is one
    #: it stands **beside**, and those are different relationships to a
    #: square.
    #:
    #: 0 expresses the first because the reader here does not clamp.
    #: `Feature.reach` **refuses** 0 and this accepts it, which is a
    #: deliberate difference rather than a copy gone wrong: that refusal
    #: exists because `actions._terrain` does `max(1, zone.power_reach)`,
    #: so a 0 there reads as unset while silently meaning 1.
    #: `_obstacle_try` has no such clamp, so 0 here means what it says.
    #:
    #: Read only when `position` is set. A reach with no position is a
    #: field that is never consulted, so it is **refused at parse** rather
    #: than ignored -- the drawable-and-inert fault.
    reach: int = 1
    #: Done, nobody else arrives: the house they come out of is rubble. Such a
    #: thing may have no `skill`, where the page asks for the action and no
    #: roll. Nobody bothers once there is nobody left to stop. #2018.
    stops: bool = False
    #: Done, the fight is over and nobody else arrives: what the players are
    #: told then. **Offered only to a hero a person plays**, since finding it
    #: out is the point, and `what` must not say what it does. #2166.
    ends: str = ""
    #: Done, it lands on whoever is there: a catapult. It may be done again and
    #: again, unless `once`. `thrown.py`.
    throws: Thrown | None = None
    once: bool = False
    #: Done, the scene's `rite` comes to nothing more: what the players are told.
    breaks: str = ""
    #: Done, the scene's `bars` are out of the way: what the players are told.
    #: With no `position` it is the gate itself they work at, so they stand by it.
    opens: str = ""
    #: Done, an ally of this name comes, who is not here until then, and acts right
    #: after whoever called. `says` is what the players are told. #2017.
    calls: str = ""
    says: str = ""
    #: Done, a foe loses hit points, or is worse at something for good. #2571.
    weakens: Weakens | None = None
    #: It is here only if this has happened: a flag, or a scene they have been to.
    comes_if: str = ""


@dataclass(frozen=True)
class Try:
    """One of a challenge's skills, and what either result means.

    The challenge-side twin of an `Affordance`'s `win`/`lose`. Both are
    **facts** -- what is true because the roll went that way -- not
    narration: the DM is handed them to deliver, and may not state more.
    """

    skill: str
    win: str = ""
    lose: str = ""
    #: **The words a player would type**, exactly as `Affordance.what` is,
    #: and for exactly the same reason: it is the only thing the matcher
    #: compares a declared intent against. A skill *name* is not that.
    #:
    #: Measured through the shipped `Director.match`, four intents against
    #: the converted chapter-1 challenge's three skills, three runs each
    #: way at temperature 0 -- and perfectly stable, so these are two
    #: different answers rather than noise:
    #:
    #:     bare skill name        3/12 correct
    #:     a written phrasing    12/12 correct
    #:
    #: The failure is the dangerous one rather than a shrug. Every run,
    #: *"I draw my sword and look for someone to hit"* matched **athletics**
    #: while *"I grab a blanket and start beating down the flames"* matched
    #: **none** -- the matcher inventing an affordance, which is the one
    #: thing the enum-constrained design exists to prevent.
    #:
    #: Empty is fine and is what every converted challenge holds. A
    #: challenge with no phrasings simply cannot run beats; it still rolls
    #: exactly as it does today. #932.
    what: str = ""
    #: **What a successful check with this secondary skill accomplishes**,
    #: from `SECONDARY_EFFECTS`. DMG2: *"a successful check with a secondary
    #: skill can accomplish one of the following effects"* -- so the choice
    #: is printed **per skill**, not per challenge, which is why it lives
    #: here and not beside `Scene.secondary_grants`.
    #:
    #: Empty means *use the scene's `secondary_grants`*, which is `bonus`
    #: and is what every converted challenge gets. So this field changes
    #: nothing until a module writes it. #984.
    #:
    #: Ignored on a **primary** skill: the printed list is about what a
    #: secondary buys, and a primary already scores. Refused at parse
    #: rather than dropped, so a module that writes one in the wrong place
    #: hears about it.
    grants: str = ""
    #: **Everybody rolls this one**, from `GROUP_THRESHOLDS` -- `half` or
    #: `one`. Empty is the ordinary per-character check, which is every
    #: skill in every converted challenge.
    #:
    #: Only on a **primary**: a group check scores the challenge, and a
    #: secondary assists. Refused at parse on a secondary rather than
    #: ignored there.
    group: str = ""
    #: Which skill the effect is aimed at, for the two that need a target:
    #: `open` says which skill becomes usable, `raise_cap` says whose cap
    #: rises. Empty for the three that do not. Refused at parse if the
    #: effect needs one and it is missing, or carries one it cannot use.
    grants_to: str = ""
    #: **What this check costs on a turn**, from `IN_COMBAT_ACTIONS`. Only
    #: on a `combat` scene's challenge, where it is **required** on every
    #: skill -- the printed rule says each check needs one, and a check with
    #: no cost would be a free roll in the middle of a fight, which is the
    #: one thing that makes an in-combat challenge strictly better than a
    #: standalone one.
    #:
    #: Refused on a standalone challenge rather than ignored: outside a
    #: fight nothing spends an action, so a module writing one has written a
    #: field that is never read. #922.
    action: str = ""
    #: How much the printed DC goes up each time the skill is used. One that
    #: rises may be used again even as a secondary. #1931.
    rises: int = 0
    #: What a success lets loose, in turn: a brazier, then a basin. Each is
    #: good for one success, and after the last the skill is of no more use
    #: here. Only in a fight. `thrown.py`.
    throws: tuple[Thrown, ...] = ()
    #: How many successes one success is worth. A page where picking the lock
    #: opens the door outright gives it all of them. #1931.
    counts: int = 1
    #: After this many failures the skill is of no more use here. 0 is no end. #2237.
    misses: int = 0
    #: A secondary's failure, from `MISSES`. Empty is a failure like any other.
    miss: str = ""
    #: **The DC the page prints for this skill**, preferred over the band.
    #:
    #: Root `CLAUDE.md`: *"The printed row wins over a printed table"*. The
    #: prescriptive table here is `rules_complexity` read through
    #: `dc(level, band)`; the printed row is the adventure's own
    #: `Acrobatics (DC 10)`. Four of six converted adventures print them, 49
    #: checks in all, so this is the normal case rather than one quirk.
    #:
    #: 0 means the page priced nothing and the band decides, which is every
    #: challenge the engine sizes itself. Where it is set, two things stop
    #: applying to that skill and both follow from the rule rather than
    #: being choices:
    #:
    #: * **the escalation no longer prices it.** `Scene.bands` lays out how
    #:   many checks are moderate and how many hard; a skill the page priced
    #:   does not read that sequence. The *count* of successes still comes
    #:   from the complexity -- only the number on the die's target moves.
    #: * **`tension` does not shift it.** That lever moves a check one band,
    #:   and a printed DC is not on a band.
    #:
    #: Preferred for a **secondary** too, where the default is a deliberate
    #: nine levels easier (`#984`). A printed secondary DC is a printed row
    #: by the same rule -- but the measurement that made `bonus` the default
    #: secondary grant was taken with the easy DC in place, so a module that
    #: prints one moves a balance figure that was set deliberately. #1792.
    dc: int = 0


@dataclass(frozen=True)
class Affordance:
    """Something a character can try in this scene, and what it costs.

    **The thing that makes a small model usable.** Asked to decide freely
    which declared intents needed a check, `qwen2.5:7b` got one of three
    right and the wrong one broke an instruction that was in its prompt
    verbatim. Handed this list and asked to *match*, it got 3 of 3 across
    three runs at temperature 0. Classification against a closed set is a
    different task from open judgement, and a 7B is on the right side of the
    line for one and the wrong side for the other. #801.

    `win` and `lose` are the facts the DM may state afterwards. Everything
    else it may not -- which is the whole of how canon is held.
    """

    id: str
    #: **The words a player would type.** This is the only thing the matcher
    #: compares an intent against, so it is not a label ("insight") and it is
    #: not a note to the DM either -- it is the phrasing somebody at a
    #: keyboard would actually use, and listing two or three phrasings is
    #: normal and helps.
    #:
    #: The second half of that was learnt expensively. A tavern scene ran
    #: four beats in which **every one of eight intents matched `none`**,
    #: including "go to bed" three times, while an affordance to leave sat
    #: open the whole time. Its text was *"take the rooms and go, blind or
    #: otherwise"* -- where "blind or otherwise" means whether the party
    #: spotted the ambush waiting outside, which is a distinction the DM has
    #: and the player does not. Nobody types that.
    #:
    #: Replaying those exact strings against *"go to bed, turn in, take the
    #: room, or leave the tavern for the night"*, with nothing else changed,
    #: took it from 0 of 4 to 3 of 4 -- and the fourth, "check outside",
    #: correctly stayed `none`. **The matcher was right and the text was
    #: wrong**, which is worth knowing before anyone tunes the matcher: it
    #: scores 3 of 3 on a driver and 0 of 8 here, and the difference is the
    #: module.
    #:
    #: **Transitions are the worst offenders, every time.** Ending a scene
    #: is the thing most naturally described from outside it -- "stop asking
    #: and let the host come to his point", "cross the last of the ground to
    #: the well house". All five in the first chapter were written that way.
    what: str = ""
    skill: str = ""
    band: str = "moderate"
    #: The number the page printed, which **wins over `band`**. Zero means
    #: the module did not state one and the band is used.
    #:
    #: A band is a translation and translations lose. The adventure in hand
    #: prints 8, 12, 15 and 19 on its knowledge ladder; at level 1 the bands
    #: are 8, 12 and 19, so **15 has no band** and both rows carrying it had
    #: to be rounded up to hard -- making two facts meaningfully harder than
    #: the author set them. There is no reason to guess when the page says
    #: the number.
    #:
    #: It does not scale with the party's level, and that is the point: the
    #: module stated a number for the adventure it is. A band is what to
    #: reach for when it did not.
    dc: int = 0
    win: str = ""
    lose: str = ""
    #: Once each, like a challenge's secondary skills, so a party cannot
    #: grind one affordance until it lands.
    once: bool = True
    #: Taking this ends the scene and goes there. Empty leaves the scene
    #: running until `max_beats`.
    leads_to: str = ""
    #: A flag that goes up when this comes off, for a later scene to ask
    #: about. Declared in the module's `flags`. #1947.
    flag: str = ""
    #: On offer only if this quest is done, or only if it is not. #2069.
    if_done: str = ""
    unless_done: str = ""
    #: On offer only while this person of the scene's is there: see `Npc.lived`. #2304.
    who: str = ""

    def offered(self, quests: dict[str, str]) -> bool:
        """Whether the quests, as they went, leave this open to try."""
        return ((not self.if_done or quests.get(self.if_done) == "done")
                and (not self.unless_done
                     or quests.get(self.unless_done) != "done"))

    @property
    def rolls(self) -> bool:
        """Does trying this put dice on the table?

        An affordance with no skill is a thing a character can simply do --
        open the door, hand over the money -- which still matters because it
        is a thing the module *said* they could do, and the DM may then speak
        to its `win` text.
        """
        return bool(self.skill)


@dataclass(frozen=True)
class Lore:
    """Something a character may simply know, rolled for when a scene opens.

    **Nobody declares this.** An affordance is matched against a stated
    intent; this fires on its own, because recalling what you know about a
    stolen jewel is not a thing you announce. Every character rolls their
    own check and each who passes learns it independently -- which is how a
    table does it, and which makes the interesting output *who* knew rather
    than whether anybody did.

    That reframing is forced by the arithmetic. With five characters rolling
    at level 1, the chance somebody passes is **100% at easy and 97-100% at
    moderate**; only hard stays a real question, at 52-89% depending on the
    skill. So a band here does not withhold anything and must not be used to
    try: it decides how likely the party is to have it and, through that,
    whose mouth it comes out of. **A fact that must stay unavailable gets no
    `Lore` row at all** -- it belongs to an NPC who knows it, or to an
    affordance that prises it out of them.

    This is the shape the source material is already in. 78 of 143 DC sites
    in the module in hand gate a fact rather than an action, most of them
    written as a skill heading with a ladder of numbered facts beneath it.
    """

    fact: str
    skill: str
    #: Found without dice, when the party can take its time. #942.
    #:
    #: DMG chapter 5's searching rule, paraphrased rather than quoted: a
    #: party with time to search is treated as eventually rolling a 20, so
    #: the check is settled with the best result it could roll.
    #: So this row is not rolled -- it is compared against
    #: `Table.automatic`, which is the party's best modifier plus twenty,
    #: and either the party has it or it is out of reach.
    #:
    #: **It does not withhold anything a roll would have given.** With five
    #: characters rolling, this class's own docstring measures easy and
    #: moderate at 97-100%; making those certain changes almost nothing and
    #: removes a die nobody was really consulting. What it changes is
    #: **hard**, which goes from a 52-89% question to a flat yes or no --
    #: which is what the page intends for a party that is not pressed.
    #:
    #: Pairs with `Scene.pressed`: under a time constraint the page's
    #: exception applies and the row is rolled like any other.
    certain: bool = False
    band: str = "moderate"
    #: The number the page printed, which **wins over `band`**. Zero means
    #: the module did not state one and the band is used.
    #:
    #: A band is a translation and translations lose. The adventure in hand
    #: prints 8, 12, 15 and 19 on its knowledge ladder; at level 1 the bands
    #: are 8, 12 and 19, so **15 has no band** and both rows carrying it had
    #: to be rounded up to hard -- making two facts meaningfully harder than
    #: the author set them. There is no reason to guess when the page says
    #: the number.
    #:
    #: It does not scale with the party's level, and that is the point: the
    #: module stated a number for the adventure it is. A band is what to
    #: reach for when it did not.
    dc: int = 0

    #: Rolled once per campaign rather than once per visit. A thing you
    #: either know or do not is not re-rolled because you walked back in.
    once: bool = True
    #: The affordance that has to be **won** before this is even rolled for.
    #: Empty means it fires when the scene opens, which is most of it.
    #:
    #: **For knowledge the module gates behind doing something**, which it
    #: routinely does: the adventure's tavern ladder is introduced as
    #: *"checks around the taverns that evening"*, so those eight facts are
    #: what you learn by going and asking, not what you walk into dinner
    #: knowing. Authored without this, all eight fired in the opening beat
    #: as a stack of eight "You know:" lines before the player had typed a
    #: word -- an exposition dump, and mistimed on top.
    #:
    #: Same shape and same reason as `Npc.unseen`: the gate is an affordance
    #: that must be *won*, because a failed check reveals nothing.
    after: str = ""


@dataclass(frozen=True)
class Person:
    """Somebody the module has, as opposed to somebody in one scene.

    > *Keep track of the way you have important NPCs act so you can
    > maintain consistency if the same character appears again.*

    We could not: `Npc` lived on a `Scene` and nowhere else, so the same
    person across three scenes was three independent entries and nothing
    made them agree. Voice and looks drifted, `wants` could contradict
    itself, and a name typo made a second person in silence.

    **The split is the one #944 settles in its own last paragraph**:
    `wants`, `voice` and `looks` are the person's and live here;
    `knows`, `hides` and `unseen` are the scene's and stay on `Npc`,
    because what somebody will tell you depends on where you meet them.

    This is also the half `story/graph.py` deliberately does not carry: a
    graph records what is *true* about a person, and how they are *played*
    is a presentation property rather than a fact.
    """

    name: str
    wants: str = ""
    voice: str = ""
    looks: str = ""


@dataclass(frozen=True)
class Npc:
    """Somebody in the scene for the model to play.

    `knows` is what they may say. **`hides` is withheld from the prompt
    entirely** rather than included with an instruction not to reveal it:
    a 7B told a secret and told not to tell it is a 7B one unlucky sample
    away from telling it, and the cheapest way to keep a secret from a model
    is not to give it one.
    """

    name: str
    wants: str = ""
    knows: tuple[str, ...] = ()
    hides: tuple[str, ...] = ()
    voice: str = ""
    #: Who they physically are, in the page's own words. **Because scene
    #: text does not travel and a recurring character does.**
    #:
    #: The adventure introduces one as *"a thin, bald human friar named
    #: in a single clause"* -- in the opening scene's read-aloud. Three scenes later the
    #: DM sees only that scene's text, which is somebody else's speech, so
    #: it had nothing about that character and guessed: *"Orsa nodded slightly, her
    #: eyes downcast"*, twice in one scene, for a character the player had
    #: read described as a man one scene earlier.
    #:
    #: `voice` is how they speak and was never meant to carry this. A
    #: description belongs on the person, not in the prose of whichever
    #: scene happened to introduce them.
    #:
    #: **Lead with the pronoun.** Measured, n=10 per arm, by exact search
    #: rather than a judge: the DM used a pronoun for a described character
    #: **2 of 10** times with the description written as prose, 4 of 10
    #: with no description at all, and **8 of 10** with "a man, he/him"
    #: first. The rest were vague constructions that avoid referring to
    #: the person.
    #:
    #: It is **not** a fix for a wrong pronoun, and the field does not
    #: claim to be: zero of thirty samples misgendered anybody, while live
    #: play produced it twice. The probe cannot reproduce it, which is true
    #: of every probe in this component.
    looks: str = ""
    #: The affordance that has to be **won** before this person is in the
    #: scene at all. Empty means they are there from the first beat, which
    #: is almost everybody.
    #:
    #: **`hides` hides facts; this hides the person**, and the gap between
    #: those two cost a whole scene. A watcher planted in a tavern -- whose
    #: entire function is to be noticed by a Perception check, bolt, and
    #: lead to an ambush -- was in the cast list from beat one, so the DM
    #: gave him a friendly speaking line in all four beats. He greeted the
    #: party, complimented the room, and "slipped away unnoticed" three
    #: times while remaining at the door. His `wants` said *not to be
    #: noticed*. Nothing could act on that, because a name in the cast list
    #: is an invitation to write them a line.
    #:
    #: The player's verdict was the plainest statement of the bug: *"who is
    #: he and why do I care?"* -- which is exactly right, because the reveal
    #: that was supposed to make him matter never fired, and he had been
    #: chatting pleasantly for four beats before it would have.
    unseen: str = ""
    #: How they come in, for somebody who joins a talk after it has begun: "comes down
    #: the stairs". Said once, by the code, after the first exchange. In `looks` it was
    #: read out every beat, and one man came down the stairs three times. #2354.
    comes: str = ""
    #: Here only if they fought beside the party in this fight and lived; and what is
    #: read out then. The same name as on that fight's line of allies. #2304.
    lived: str = ""
    arrives: str = ""

    @property
    def aims(self) -> str:
        """What a writer may be told they want: nothing, from one who hides something.

        "The guests asleep in his hut" gives the plot away as surely as the plot does, and
        one who has read it steers towards it. Asked to keep it back they don't. #2638.
        """
        return "" if self.hides else self.wants


#: A way of coming in, as one part of how somebody looks: "; comes down the stairs".
_COMES_IN = re.compile(
    r"(?:^|(?<=[;,.])\s*)((?:comes|walks|steps|strides|climbs|hurries|bursts|rides|arrives|"
    r"enters|appears|descends|emerges)\b(?=[^;.]*\b(?:in|into|inside|down|up|out|through|from|"
    r"join\w*|later|after)\b)[^;.]*)[;.]?", re.I)


@dataclass(frozen=True)
class Scene:
    """One beat of the adventure, and where it can lead.

    One dataclass for all four kinds rather than four classes, because the
    graph wants a single node type and the fields a kind does not use are
    simply empty. `kind` is what decides which of them are read, and `_check`
    is what refuses a scene that fills in the wrong ones -- a `rest` scene with
    a foe list is an authoring mistake and should not play as an empty fight.
    """

    id: str
    kind: str
    name: str = ""
    #: The module's own prose for this scene, **written for the DM** --
    #: because that is what an adventure is made of. It routinely states the
    #: plot: who is lying, what they actually want, what is waiting in the
    #: next room. Only the DM prompt sees it.
    brief: str = ""
    #: What a character standing here can see, hear and be told. This is the
    #: half that is printed and the half the companions are given.
    #:
    #: **It falls back to `brief`, and the fallback is a known hazard rather
    #: than a convenience.** Every module converted before this field existed
    #: has only a brief, so defaulting keeps them playing exactly as they did
    #: -- and chapter 1 of the local module opened by printing, in its own
    #: words, that the friendly friar serves a snake god and means to set two
    #: enemies on each other. That is the whole chapter, read out before
    #: anybody speaks, and then handed to four companions who proceed to play
    #: characters who know it.
    #:
    #: `Npc.hides` was built against exactly this and works: the friar's three
    #: secrets sit in `hides` and never reach a prompt. The brief handed them
    #: over regardless. A careful mechanism on one field is worth nothing while
    #: the field beside it is unguarded. #805.
    sets: str = ""
    #: Which chapter and session of the published adventure this came from.
    #: Carried for reporting only -- the graph is what plays.
    chapter: str = ""
    #: The pages of the book this came from, `"12-15"`, as `_pages` states
    #: them. Usually empty: `reached.place` works it out. #1915.
    pages: str = ""
    #: **The location this scene happens at**, when that is not the scene
    #: itself. Scenes sharing a `place` share their per-location memory --
    #: what was killed here, and which `once` lore has been rolled.
    #:
    #: Empty means the scene *is* its own place, which is every module on
    #: disk and the behaviour `#970` built: *"when the characters kill a
    #: monster, it stays dead"*, keyed on `scene.id`. That works for a
    #: revisit written as the **same** scene, and Camille's authoring is
    #: the other shape:
    #:
    #: > *"Even if you revisit the same destination in a later scene, it's
    #: > a different scene."*
    #:
    #: Reproduced before this field existed: a two-scene revisit fielded
    #: the same two creatures twice and `cleared` carried two keys -- the
    #: dead stood up, and the module validated and played. `#1814`.
    place: str = ""
    #: Scene ids this one may lead to. The first is the default. An empty tuple
    #: ends the module.
    exits: tuple[str, ...] = ()
    #: The ways out of this room, when the book is a map. `doors.py`.
    doors: tuple[Door, ...] = ()
    #: What this scene hands the party, applied when it plays. Any kind may
    #: carry one -- see `Grant` and `loot.hand_over`.
    grants: tuple[Grant, ...] = ()
    #: The page's own treasure, found when the scene is not lost. A module
    #: with any of these gets no made-up parcels but to catch up. #1930.
    treasure: Haul | None = None
    #: Environmental dangers the party is exposed to while this scene
    #: happens, from `DANGERS`. Any kind may carry them: a conversation on
    #: a mountainside is as cold as a fight on one.
    exposure: tuple[str, ...] = ()
    #: What the party goes **without** while this scene happens, from
    #: `DEPRIVATIONS`. Food and water; air is the in-fight rule and the
    #: validator refuses the word.
    #:
    #: Separate from `exposure` and not a tenth danger in it, because the
    #: two are relieved by different things and charged on different
    #: clocks: a danger is a check every eight hours and ends when the
    #: party walks out of it, a deprivation is a grace period of days then
    #: a check a day, and ends when they eat. #971.
    without: tuple[str, ...] = ()
    #: How long the scene takes, in hours. Only read when `exposure` or
    #: `without` is stated -- an Endurance check falls due every
    #: `EXPOSURE_HOURS` for a danger, and once a day for a deprivation
    #: after its grace period.
    hours: int = 0
    #: Is the party under a time constraint here. #942.
    #:
    #: DMG chapter 5's searching rule is automatic *"unless the characters
    #: are under a time constraint"*, and this is that exception. A
    #: `certain` lore row in a pressed scene is **rolled** like any other,
    #: because the page's whole argument for skipping the dice is that the
    #: party can keep looking until it rolls a 20 -- and a party that
    #: cannot keep looking does not get that.
    #:
    #: Default `False`, so a module that says nothing gets the automatic
    #: result, which is what the page's "unless" implies.
    pressed: bool = False
    #: What losing this scene costs. Any kind may carry one -- see `Cost`.
    cost: tuple[Cost, ...] = ()
    #: What is learned here, by successes scored. Challenges only.
    learns: tuple[Learned, ...] = ()

    # -- roleplay ------------------------------------------------------------
    #: Who is here to be talked to.
    npcs: tuple[Npc, ...] = ()
    #: What can be tried. An empty list makes the scene a read-aloud that
    #: advances, which is what every scene was before this existed.
    affordances: tuple[Affordance, ...] = ()
    #: Sensory details the DM may spend, **one per beat, each once**.
    #:
    #: The book's own model of scene text is an opening description plus a
    #: pool consumed as the scene runs, not one block re-presented every
    #: beat:
    #:
    #: > *You don't need to pile atmospheric details into your very first
    #: > description [...] listing a variety of details that might appear
    #: > to every sense, and break them out to add some flair to your
    #: > narratives as the adventure progresses.*
    #:
    #: Same shape as `Affordance.once` and `Playing.spent`, and the point
    #: is that a spent detail **leaves the prompt** -- so anything
    #: one-time stops being re-offered because it is no longer there to
    #: read, rather than because the DM was told not to repeat it. #936.
    details: tuple[str, ...] = ()
    #: Lines of the scene's text that somebody here tells, as `(who, line)`. They are in
    #: that person's `knows`, and what never came up is said as the talk ends. #2353.
    to_tell: tuple[tuple[str, str], ...] = ()
    #: What a character may already know, rolled for when the scene opens.
    lore: tuple[Lore, ...] = ()
    max_beats: int = MAX_BEATS

    # -- combat ------------------------------------------------------------
    difficulty: str = "standard"
    #: Overrides `difficulty` when the module prints a real XP figure. On a skill
    #: challenge, what winning it pays in place of the table's figure.
    xp: int = 0
    terrain: tuple[str, ...] = ()
    #: How much difficult terrain the party crosses getting here, from
    #: `journey.GOING`. Sets the distance a day's travel covers.
    #:
    #: **Its own field and not a `terrain` word**, which was the issue's
    #: suggestion: `TERRAIN_WORDS` is the combat board's vocabulary --
    #: light levels, weather, footing -- and 2 of its 13 entries are
    #: landscape at all. One symbol serving two needs is what the root
    #: rules file forbids. #937.
    going: str = ""
    foes: tuple[FoeSpec, ...] = ()
    #: What the page lists beside its creatures. **A scene that lists any is
    #: given those and no drawn ones.** #2002.
    traps: tuple[TrapSpec, ...] = ()
    tactics: str = ""
    #: How ready the opposition is -- see `READINESS`. `asleep` or
    #: `distracted` gives the party a surprise round.
    readiness: str = "ready"
    #: What the fight is *for*, when it is for something other than killing
    #: everything. `None` is the overwhelming majority and means the scene is
    #: fielded, played and judged exactly as it was before objectives existed
    #: -- see `story/objective.py` and `run._fight`.
    objective: Objective | None = None
    #: **Terrain powers an author puts in this room.** `#1107`. Each is a
    #: region carrying a usable row -- `#980`'s mechanism -- and nothing
    #: placed one until now, so the row could be used and could not be
    #: reached.
    #:
    #: **A scene's own dressing, not the board dresser**, and `#1083`
    #: settled which. `content.terrain.dress` runs on *every* board, so
    #: putting a terrain power there would make it weather: a free attack
    #: on every audit board, every `replay` fixture and every scorecard
    #: fight, which is a balance change rather than a wiring one. `#1083`'s
    #: ruling is that terrain lives in modules and only in modules, and
    #: this is that ruling applied to the power half.
    features: tuple[Feature, ...] = ()
    #: What in this room hurts whoever goes near it, by the page. #2052.
    dangers: tuple[Danger, ...] = ()
    #: What keeps one side out until it is broken or opened. `bars.py`.
    bars: Bars | None = None
    #: What one of the foes works at while the others fight. `rite.py`.
    rite: Rite | None = None
    #: When one of the foes asks an ally to change sides. `sway.py`.
    sway: Sway | None = None
    #: Who helps a hero to a second wind and does not fight. `aid.py`.
    aid: Aid | None = None
    #: The ground that shakes under everybody, for a while. `quake.py`.
    quake: Quake | None = None
    #: Where the party can buy and sell, just before this scene and just after.
    shop: Shop | None = None
    #: Who can cure a disease here or raise the dead, just before this scene and just
    #: after. `cure.py`, `raising.py`.
    healer: Healer | None = None
    #: What happens to a party that runs from this fight, where the page says. `away.py`.
    leaving: Leaving | None = None
    #: What the page says becomes of them if all of them fall. None ends the story. #2394.
    beaten: Beaten | None = None
    #: Things in this fight a character can work on with a skill --
    #: a lock, a wall, a pit. **Combat only**, and refused on every
    #: other kind: nothing outside a fight spends the action they
    #: cost, so a module writing one elsewhere has written a field
    #: that is never read. `#1837`.
    obstacles: tuple[Obstacle, ...] = ()
    #: What may be noticed just before the first turn. Combat only. #1928.
    notices: tuple[Notice, ...] = ()
    #: Told once the fight or the challenge is not lost.
    finds: tuple[Found, ...] = ()
    #: The party is the one caught out. Combat only. #1947.
    ambush: Ambush | None = None
    #: The page says these can be surprised, if the party is quiet. Not that
    #: they are: that is `readiness`. A warning ends it. #2099.
    sneak: bool = False

    #: How big the room is, and what shape: `(width, height, kind)`, with
    #: `kind` one of `ROOM_KINDS`. Empty leaves the board the floor every
    #: fight has always been. #974.
    #:
    #: The printed table rolls one of ten chambers and **nine of them are
    #: smaller than that floor**, so a module that states its room is
    #: usually asking for a tighter fight than the default -- which is the
    #: point: a 6x8 chamber and a 10x16 hall are different fights with the
    #: same cast.
    #: `None` when the module says nothing, not an empty tuple: the field
    #: is `(width, height, kind)` and `()` is not that shape, which cost
    #: five type-ignore directives and a red `ruff` walk before anybody
    #: read them. #1017.
    room: tuple[int, int, str] | None = None

    #: What stands in the room to hide behind, in the page's words, and how
    #: many of each. Empty leaves the board its random pillars. #2057.
    solid: tuple[tuple[str, int], ...] = ()

    #: The page's own map, square by square, in place of both of those. #2297.
    map: Plan | None = None

    #: Creatures fighting **on the party's side**. #961.
    #:
    #: The imported adventure's encounter chapter is built on these: it
    #: says each of its encounters includes one or more allies, controlled
    #: by the players, and then prints a roster for every one of them --
    #: typically a handful of minion guards with map positions. Four of its
    #: encounters cannot be fielded as written without this.
    #:
    #: A `FoeSpec` on the other side, deliberately: the same `count`,
    #: `name`, `words`, `role` and `rank`, drawn by the same tiers, and
    #: arriving on the same schedule if the module says so. A second
    #: near-identical spec type would be a second set of rules to keep in
    #: step.
    #:
    #: **Not a companion character.** DMG2's companion is a party member
    #: built from formulas and it explicitly rules out the minions this
    #: fields -- *"minions are too weak to help out the party"*. That is
    #: #1015.
    allies: tuple[FoeSpec, ...] = ()

    # -- skill challenge ----------------------------------------------------
    complexity: int = 0
    #: How many failures lose it, where the page prints its own number. 0 is
    #: the rule's three. Early books print six. #1931.
    failures: int = 0
    #: Successes the party starts with, where the page gives one for the way
    #: they came.
    ahead: int = 0
    #: The page pays this challenge's XP even to a party that loses it. #1931.
    xp_if_lost: bool = False
    #: What a party does that stops talking and starts the fight `on_failure` leads
    #: to: "draw your swords". Only a player ever chooses it. #2237.
    attack: str = ""
    #: What talking somebody round costs the party in gold. #2237.
    gift: Gift | None = None
    #: Per-skill prose: what is now true because a check went that way.
    #: **The gap that blocked the beat loop on a challenge** (#932): an
    #: `Affordance` carries `win`/`lose` and `Director.react` is handed
    #: them and told to deliver them, which is what keeps the DM narrating
    #: the adventure rather than inventing it. A challenge's skills were
    #: bare strings with no text at all, so wiring the loop in would have
    #: given the DM a roll to narrate and nothing to narrate from.
    #:
    #: `primary` and `secondary` stay tuples of names, so every reader of
    #: them is unchanged; this sits alongside and is looked up by skill.
    tries: tuple[Try, ...] = ()
    #: The level this scene is pitched at. Defaults to the party's when 0.
    #:
    #: Read by the DCs **and by the monster draw**. Camille, 2026-12-13,
    #: on being shown that the two had drifted apart: *"The level the DCs
    #: are read at and the level the combats are based on should be the
    #: same right?"* They should, and they were not -- `cast_list` took
    #: `module.party_level` and ignored this, so the one converted scene
    #: that sets it, a **level-2 encounter in a level-1 module**, read
    #: its DCs at 2 and fielded level-1 creatures.
    #:
    #: **It pitches the selection, not the size.** Which creatures are
    #: eligible comes from here; how many the budget affords stays the
    #: party's, because a fight is sized for the people in it. `#1836`.
    level: int = 0
    #: The scenes this challenge runs through, a check or two before each, and what
    #: stands in the way there: each a small challenge scene. `long.py`. #2374.
    spans: tuple[str, ...] = ()
    hurdles: tuple[Scene, ...] = ()
    #: At most this many of the hurdles where everybody rolls, spread out by `long._next`.
    #: Without it all of them come, in the order they are written.
    surprises: int | None = None
    #: What each failure does as it comes, and what else moves the tally: a foe who gets
    #: away from a fight it covers (by name, or `("",)` for any), and choices won.
    steps: tuple[Bite, ...] = ()
    escapes: tuple[str, ...] = ()
    feeds: tuple[tuple[str, int], ...] = ()
    primary: tuple[str, ...] = ()
    secondary: tuple[str, ...] = ()
    #: How many successes one primary skill may contribute, by skill.
    #: A skill not named here takes the default -- see `Scene.cap_for`.
    #: #984.
    caps: tuple[tuple[str, int], ...] = ()
    #: Skills the page says always fail here, each with what is told of it, or "".
    fails: tuple[tuple[str, str], ...] = ()
    #: `"bonus"`, which is the only one left -- see `SECONDARY_GRANTS`.
    secondary_grants: str = "bonus"
    #: Where success and failure lead. Both fall back to `exits` when empty,
    #: so a challenge that only gates flavour needs neither.
    on_success: str = ""
    on_failure: str = ""

    # -- rest ---------------------------------------------------------------
    extended: bool = False
    #: Why the party cannot stop for five minutes once this scene is over, and
    #: why it cannot sleep here. **Said to the players**, so it is written to
    #: them. Empty is the printed default: nothing stops them. #1981.
    no_rest: str = ""
    no_night: str = ""
    #: Fights that make it safe to sleep here once all are won, by scene id.
    #: Empty is never. #2030.
    night_after: tuple[str, ...] = ()
    #: They can sleep here after all, and start the next day this many healing
    #: surges short. `no_night` is then the warning, given once. #2029.
    night_costs: int = 0
    #: What happens while they sleep here, where the page says so.
    asleep: str = ""
    #: The page's own ending, read out if nobody in the party lives through
    #: this fight. **Said to the players.** #2027.
    if_wiped: str = ""
    #: What is read after `sets`, by how the quests went. #2069.
    read_if: tuple[ReadIf, ...] = ()
    #: What a foe that got away from an earlier fight changes here. #2098.
    warned: Warned | None = None

    #: The puzzle a `puzzle` scene runs. #960.
    puzzle: Puzzle | None = None

    #: The conflict a `vignette` scene runs. #976.
    vignette: Vignette | None = None

    def affordance(self, wanted: str) -> Affordance | None:
        """One by id, or `None`. `"none"` is a legal answer and means nothing."""
        return next((a for a in self.affordances if a.id == wanted), None)

    @property
    def title(self) -> str:
        """Its name for a player, less the book's number: that tells how many there are."""
        return _NUMBERED.sub("", self.name)

    @property
    def seen(self) -> str:
        """What is shown and what the companions are told.

        One accessor rather than `scene.sets or scene.brief` at each of the
        three call sites, because the whole bug was that the three sites did
        not agree about who they were writing for.
        """
        return self.sets or self.brief

    @property
    def share(self) -> float:
        """What fraction of a standard encounter's budget this fight is worth."""
        return DIFFICULTY.get(self.difficulty, 1.0)

    def means(self, skill: str, *, won: bool) -> str:
        """What a check with this skill turning out that way means.

        Empty when the module said nothing, which is every challenge
        converted so far -- so a caller prints the roll and no more, which
        is exactly what it did before. #932.
        """
        for said in self.tries:
            if said.skill == skill.lower():
                return said.win if won else said.lose
        return ""

    @property
    def in_combat_challenge(self) -> bool:
        """Does this scene run a challenge **inside** its fight? `#922`.

        A `combat` scene that states a complexity, which is DMG2's named
        category: *"When a skill challenge occurs in a combat setting, it
        effectively replaces one or more monsters in the encounter."*

        Derived rather than a field, so there is no way to write a scene
        that claims to be one and carries no challenge, or carries one and
        does not claim it. The three categories DMG2 names map onto this
        tree as: in-combat is here, an *encounter* challenge is a
        `skill_challenge` scene, and a *structure* challenge is `#937`'s
        journey.
        """
        return self.kind == "combat" and bool(self.complexity)

    @property
    def where(self) -> str:
        """The key for anything remembered about this **location**. `#1814`.

        `place` when the module names one, the scene's own id otherwise --
        so every module on disk keys exactly as it did before this existed.

        **One accessor, because two derivations is how they disagree.**
        `cleared` and the `once` lore key are both per-location and were
        both written `scene.id` in different files; a module naming a
        place would have had one of them follow it and not the other.
        """
        return self.place or self.id

    def action_for(self, skill: str) -> str:
        """What a check with this skill costs on a turn, or `""`.

        One of `IN_COMBAT_ACTIONS`. Only an in-combat challenge has these
        and `parse` requires one on every skill there, so an empty answer
        from a scene that *is* one means the skill is not in the challenge
        at all -- which is what `run` reads it as, refusing rather than
        rolling free.
        """
        for said in self.tries:
            if said.skill == skill.lower():
                return said.action
        return ""

    def grants_of(self, skill: str) -> tuple[str, str]:
        """What a successful secondary check with this skill buys.

        `(effect, aimed_at)`, from `SECONDARY_EFFECTS`. Falls back to the
        scene's `secondary_grants` -- `bonus` -- when the skill said
        nothing, which is every converted challenge, so this answers
        `("bonus", "")` for all of them and changes nothing until a module
        writes a `grants`.

        A sibling of `means` rather than part of it, because that one
        answers what to *say* and this one what to *do*, and a caller
        wanting one almost never wants the other.
        """
        for said in self.tries:
            if said.skill == skill.lower() and said.grants:
                return said.grants, said.grants_to
        return self.secondary_grants, ""

    def group_of(self, skill: str) -> str:
        """The group-check threshold for this skill, or `""` for a normal one.

        Answers `""` for every skill of every converted challenge, so a
        caller that routes on it keeps rolling exactly as it did. The two
        values are `half` and `one`; `needed_of` turns one into a count once
        the party size is known, which a `Scene` cannot be.
        """
        for said in self.tries:
            if said.skill == skill.lower() and said.group:
                return said.group
        return ""

    def counts_toward(self, party_level: int) -> int:
        """How many encounters this scene is worth toward a milestone.

        The printed rule weights the count by level difference rather than
        taking every fight as one, and says so in as many words: an
        encounter **two or more levels lower** than the characters "is
        really easy, and it shouldn't contribute toward a milestone", while
        one **four or more levels higher** "should count as two
        encounters".

        So: 0, 1 or 2, and only a `combat` scene counts at all. The same
        page is explicit that a quest does not -- *"don't count a quest as
        an encounter for the purposes of earning action points"* -- and a
        conversation or a challenge is not an encounter either, which is
        what makes the `kind` test the rule rather than a shortcut.

        `level` falls back to the party's, which is the overwhelming
        majority of scenes and weighs 1.
        """
        if self.kind != "combat":
            return 0
        gap = (self.level or party_level) - party_level
        if gap <= -2:
            return 0
        return 2 if gap >= 4 else 1

    @property
    def needs(self) -> int:
        """Successes this challenge wants before `allowed` failures."""
        return complexity_table().get(self.complexity, (0, 0, 0))[0]

    @property
    def allowed(self) -> int:
        """How many failures lose this challenge."""
        return self.failures or FAILURES

    @property
    def capped(self) -> bool:
        """Can a per-skill cap apply here at all. #984.

        DMG2: *"limiting the number of successes that any particular
        skill can contribute. A good maximum is equal to the complexity
        of the challenge."* That is the bottleneck rule -- *"if only one
        skill does the heavy lifting, you need to rethink the
        challenge"* -- and it needs enough skills to go round.

        **It does not go round in the one converted challenge**, which is
        complexity 1 with three primary skills and wants four successes:
        a cap of one each allows three, so the party could not win at
        all. A default that makes a printed challenge unwinnable is
        wrong, so the cap is withheld rather than applied, and
        `_challenge` says so.
        """
        if not self.primary or self.complexity < 1:
            return False
        return len(self.primary) * self.complexity >= self.needs

    def cap_for(self, skill: str) -> int:
        """How many successes this skill may contribute. 0 means no cap.

        A module's own figure wins -- DMG2's samples print one (*"this
        skill can be used to gain 1 success in this challenge"*) -- and
        is applied whether or not the default would have been.
        """
        for named, most in self.caps:
            if named == skill.lower():
                return most
        return self.complexity if self.capped else 0

    @property
    def most(self) -> int | None:
        """The most successes this challenge's skills allow. None is no end."""
        caps = [(self.cap_for(s), self.trying(s).counts) for s in self.primary]
        if not all(cap for cap, _n in caps):
            return None
        return self.ahead + sum(cap * n for cap, n in caps)

    def trying(self, skill: str) -> Try:
        """What the module wrote for a skill, or an empty entry."""
        return next((t for t in self.tries if t.skill == skill.lower()),
                    Try(skill=skill.lower()))

    def printed_dc(self, skill: str) -> int:
        """The DC the page prints for this skill. 0 means it printed none.

        Answers off `tries`, where a skill written as a bare string carries
        no entry at all and so answers 0 -- which is what every challenge
        converted before `#1792` holds.

        **One answer per skill**, because a skill listed across `primary`
        and `secondary` is already refused at parse: without that refusal
        this would have to pick a side and `band_of` picks the primary, so
        the two would disagree.
        """
        for said in self.tries:
            if said.skill == skill.lower():
                return said.dc
        return 0

    @property
    def bands(self) -> tuple[str, ...]:
        """The DC band of each primary check, in order, moderate first.

        The printed mix laid out as a sequence, so a challenge escalates: the
        hard checks are the last ones, which is where a party is already
        carrying failures. `challenge.py` reuses the final band once the
        sequence runs out, because failures mean more checks get rolled than
        the table lists.
        """
        _, moderate, hard = complexity_table().get(self.complexity,
                                                  (0, 0, 0))
        return ("moderate",) * moderate + ("hard",) * hard


@dataclass(frozen=True)
class Module:
    """A whole adventure: every scene, and which one opens it."""

    id: str
    scenes: dict[str, Scene] = field(default_factory=dict)
    start: str = ""
    party_level: int = 1
    party_size: int = 4
    #: Recorded so a reader knows what was converted. **Nothing branches on
    #: it** -- see the module docstring. It is provenance, not a switch.
    edition: str = ""
    #: Campaign resources the adventure names, and their starting values --
    #: a reputation score, a body count, a door left unlocked. The module in
    #: `modules/` counts one of these and spends it on rewards.
    flags: dict[str, int] = field(default_factory=dict)
    #: The people this module has, by name -- their `wants`, `voice` and
    #: `looks`, which travel between scenes. A scene naming one of them
    #: inherits those, and a scene that **contradicts** one is refused.
    #: Empty for every module written before this, which then behaves
    #: exactly as it did. #944.
    cast: tuple[Person, ...] = ()
    #: Why the party is doing any of this. Empty for every module written
    #: before this. #940.
    quests: tuple[Quest, ...] = ()
    #: Events that fire on the clock rather than on what the party did.
    #: Empty for every module converted so far, which is why nothing plays
    #: differently until one states an entry. See `Timed` and `run._due`.
    timeline: tuple[Timed, ...] = ()
    #: What may break a rest, and where. `unquiet.py`.
    unquiet: tuple[Unquiet, ...] = ()
    #: The town this book is, and not a road. `town.py`.
    town: Town | None = None
    #: Where the rooms are on the book's own map, a floor at a time. `plan.py`.
    plan: tuple[Floor, ...] = ()
    #: What has to be reached in time. `deadline.py`.
    deadlines: tuple[Deadline, ...] = ()

    def scene(self, scene_id: str) -> Scene:
        return self.scenes[scene_id]

    @property
    def by_chapter(self) -> bool:
        """Do its scenes carry the level of the chapter they are in? #1974.

        A converted older book states one nearly everywhere. A 4e book states
        one on a challenge, where it only says how hard the rolls are.
        """
        return 2 * sum(bool(s.level) for s in self.scenes.values()) \
            > len(self.scenes)

    def next_of(self, scene: Scene, chose: str = "",
                been: Sequence[str] = (),
                hidden: Set[tuple[str, str]] = frozenset()) -> str:
        """Where play goes from here. `""` ends the module.

        A choice is honoured only if the scene actually lists it, which is the
        same refusal `dm.py`'s `advance` tool makes -- a campaign that can jump
        anywhere is not a campaign.
        """
        if chose and chose in scene.exits:
            return chose
        open_ = self.ways(scene, been, hidden)
        return open_[0].to if open_ else ""

    def ways(self, scene: Scene, been: Sequence[str],
             hidden: Set[tuple[str, str]] = frozenset()) -> tuple[doors_mod.Door, ...]:
        """Every way on from here, the book's own first."""
        if self.town and self.town.open([*been, scene.id]):
            return self.town.ways(self.scenes, scene, been)
        return doors_mod.ways(self.scenes, scene, been, hidden)


def _as_objective(raw: Any, where: str,
                  problems: list[str]) -> Objective | None:
    """What the fight is for, or `None` when the scene does not say.

    **`None` and `{"kind": "defeat_all"}` are different answers** and both are
    legal. The first means no watcher is built and `_fight` keeps its original
    win condition; the second means the watcher runs and has to agree with it.
    Collapsing them would have made the no-objective control in `drivers.py`
    untestable, because there would be no way to field a fight that did *not*
    go through the new code.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append(
            f"{where}: an objective must be an object, got {type(raw).__name__}")
        return None
    kind = str(raw.get("kind", "defeat_all")).strip().lower()
    if kind not in OBJECTIVES:
        problems.append(
            f"{where}: objective {kind!r} is not one of {', '.join(OBJECTIVES)}")
        return None
    position = str(raw.get("position", "")).strip().lower()
    if kind in THING_KINDS:
        # **`escort` is the only one of the four that takes a position**, and
        # it needs one: it is the band the thing has to reach. Defaulted to
        # `east` rather than refused, which mirrors `hold` defaulting to
        # `west` -- the party spawns in the west, so it holds its own end and
        # escorts toward the other.
        if kind == "escort":
            if not position:
                position = "east"
            if position not in POSITIONS:
                problems.append(
                    f"{where}: position {position!r} is not one of "
                    f"{', '.join(POSITIONS)}")
                position = ""
        elif position:
            problems.append(f"{where}: objective {kind!r} takes no position")
    elif kind == "hold":
        if not position:
            # Defaulted rather than refused: the party spawns in the west, so
            # it defends its own end. `objective.py` explains the placement.
            position = "west"
        if position not in POSITIONS:
            problems.append(
                f"{where}: position {position!r} is not one of "
                f"{', '.join(POSITIONS)}")
            position = ""
    elif position:
        problems.append(f"{where}: objective {kind!r} takes no position")
    rounds = raw.get("rounds", OBJECTIVE_ROUNDS)
    if not isinstance(rounds, int) or rounds < 1:
        problems.append(f"{where}: objective rounds must be a positive integer")
        rounds = OBJECTIVE_ROUNDS
    share = raw.get("share", OBJECTIVE_SHARE)
    if not isinstance(share, int | float) or not 0 < float(share) < 1:
        problems.append(f"{where}: objective share must be between 0 and 1")
        share = OBJECTIVE_SHARE
    harder, easier = bool(raw.get("harder")), bool(raw.get("easier"))
    if harder and easier:
        # Refused rather than cancelled out, because an author who wrote both
        # meant one of them and a silent no-op hides which.
        problems.append(f"{where}: an objective cannot be both harder and easier")
        harder = easier = False
    foes = tuple(str(f).strip() for f in raw.get("foes", ()) if str(f).strip())
    if kind == "defeat_foe" and not foes:
        problems.append(f"{where}: defeat_foe needs at least one ref in foes")
    elif kind != "defeat_foe" and foes:
        problems.append(f"{where}: objective {kind!r} takes no foes")
    # **`None` when unstated, so `0` can mean nought.** They were the same
    # value, and `watcher` tested `not objective.leaks` -- so a module
    # asking for no leaks at all got the party-size default instead. #1017.
    leaks = raw.get("leaks")
    if leaks is not None and (not isinstance(leaks, int) or leaks < 0):
        problems.append(f"{where}: objective leaks must be a whole number")
        leaks = None
    # **Refused when a thing-kind names no thing**, because every one of the
    # four would otherwise be fielded with nothing and judged against
    # nothing. `Watch._judge`'s never-fielded guard would report it honestly
    # unmet, but a module that cannot ever win is a module fault and belongs
    # in `problems` where the author sees it.
    thing = str(raw.get("thing", "")).strip().lower()
    if kind in THING_KINDS and not thing:
        problems.append(f"{where}: objective {kind!r} needs a thing to act on")
    elif kind not in THING_KINDS and thing:
        problems.append(f"{where}: objective {kind!r} takes no thing")
    hp = raw.get("hp", 0)
    if not isinstance(hp, int) or hp < 0:
        problems.append(f"{where}: objective hp must be a whole number")
        hp = 0
    elif hp and kind not in THING_KINDS:
        problems.append(f"{where}: objective {kind!r} takes no hp")
        hp = 0
    # **What the thing weighs, validated exactly as `hp` is.** Camille's
    # ruling on `#1308` is that the scene states it -- so a module may, and
    # a module that gets it wrong hears about it here rather than fielding
    # a crate of -5 pounds. `0` is not recorded and is the default.
    weight = raw.get("weight", 0)
    if not isinstance(weight, int) or weight < 0:
        problems.append(f"{where}: objective weight must be a whole number")
        weight = 0
    elif weight and kind not in THING_KINDS:
        problems.append(f"{where}: objective {kind!r} takes no weight")
        weight = 0
    return Objective(
        kind=kind, foes=foes, share=float(share), rounds=rounds,
        position=position, leaks=leaks, harder=harder, easier=easier,
        says=str(raw.get("says", "")).strip(), thing=thing, hp=hp,
        weight=weight,
    )


def _as_room(
    raw: Any, where: str, problems: list[str],
) -> tuple[int, int, str] | None:
    """A stated chamber, or `None` for the floor every fight has used. #974."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append(
            f"{where}: a room must be an object with width and height, got "
            f"{type(raw).__name__}")
        return None
    size = []
    for side in ("width", "height"):
        got = raw.get(side)
        if not isinstance(got, int) or not ROOM_MIN <= got <= ROOM_MAX:
            problems.append(
                f"{where}: room {side} must be an integer between "
                f"{ROOM_MIN} and {ROOM_MAX}, got {got!r}")
            return None
        size.append(got)
    kind = str(raw.get("kind", "rectangle")).strip().lower()
    if kind not in ROOM_KINDS:
        problems.append(
            f"{where}: room kind {kind!r} is not one of "
            f"{', '.join(ROOM_KINDS)}")
        return None
    if kind in ("divided", "gated") and (size[0] < DIVIDED_MIN[0]
                                         or size[1] < DIVIDED_MIN[1]):
        problems.append(
            f"{where}: a {kind} room is at least {DIVIDED_MIN[0]} wide and "
            f"{DIVIDED_MIN[1]} high, got {size[0]}x{size[1]}")
        return None
    return (size[0], size[1], kind)


def _as_solid(
    raw: Any, where: str, problems: list[str],
) -> tuple[tuple[str, int], ...]:
    """The pillars, trees or stones a page puts in the room. #2057."""
    if raw is None:
        return ()
    if (not isinstance(raw, dict) or not raw
            or not all(str(name).strip() and type(many) is int and many > 0
                       for name, many in raw.items())
            or sum(raw.values()) > SOLID_MAX):
        problems.append(
            f"{where}: solid is what stands in the room and how many, like "
            f"{{'pillar': 4}}, {SOLID_MAX} at most, got {raw!r}")
        return ()
    return tuple((str(name).strip(), many) for name, many in raw.items())


def _as_when(
    raw: dict, where: str, problems: list[str],
) -> tuple[str, str | int] | None:
    """What brings this line in, or None for a line a round brings. #2015."""
    said = raw.get("when")
    if said is None:
        return None
    if not isinstance(said, dict) or len(said) != 1:
        problems.append(
            f"{where}: when is one word and its value, like "
            f"{{'fallen': 1}}, got {said!r}")
        return None
    word, value = next(iter(said.items()))
    if word not in WHENS:
        problems.append(
            f"{where}: when {word!r} is not one of {', '.join(WHENS)}")
        return None
    if both := [k for k in ("at", "every", "until") if k in raw]:
        problems.append(
            f"{where}: when and {', '.join(both)} both say when this line "
            "comes; keep one")
    if word == "acted":
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{where}: when acted takes a foe's name, got {value!r}")
            return None
        return word, value.strip()
    if word == "reached":
        if not isinstance(value, str):
            problems.append(f"{where}: when reached takes a letter of the map, got {value!r}")
            return None
        return word, value
    if WHENS[word] is str:
        if not isinstance(value, str) or not _REF_SHAPED.match(value):
            problems.append(
                f"{where}: when {word} takes a power's ref like `m1234a5`, "
                f"got {value!r}")
            return None
        return word, value
    most = 20 if word == "roll" else 99
    if (not isinstance(value, int) or isinstance(value, bool)
            or not 1 <= value <= most):
        problems.append(
            f"{where}: when {word} takes a number from 1 to {most}, "
            f"got {value!r}")
        return None
    return word, value


def _as_needs(
    raw: Any, where: str, problems: list[str],
) -> tuple[tuple[str, int], ...]:
    """Who has to be up for this line to come, or nobody. #2018."""
    if raw is None:
        return ()
    if (not isinstance(raw, dict) or not raw
            or not all(isinstance(n, int) and not isinstance(n, bool) and n > 0
                       for n in raw.values())):
        problems.append(
            f"{where}: needs is a name and how many of them, like "
            f"{{'Jailer': 1}}, got {raw!r}")
        return ()
    return tuple((str(k).strip(), n) for k, n in raw.items())


def _as_quits(raw: Any, where: str, problems: list[str]) -> Quits | None:
    """When this foe stops, or None for one that never does. #1873."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) - {
            "when", "how", "says", "together", "talk"}:
        problems.append(
            f"{where}: quits takes when, how, says, together and talk, got {raw!r}")
        return None
    how = raw.get("how", "runs")
    if how not in STOPS:
        problems.append(
            f"{where}: quits how {how!r} is not one of {', '.join(STOPS)}")
        return None
    said = raw.get("when")
    if not isinstance(said, list) or not said:
        problems.append(
            f"{where}: quits when is a list, and any one of it will do")
        return None

    def count(got: Any) -> bool:
        return isinstance(got, int) and not isinstance(got, bool) and got > 0

    whens = []
    for one in said:
        fallen = one.get("fallen", {}) if isinstance(one, dict) else None
        if (not isinstance(one, dict) or not one
                or set(one) - {"bloodied", "hp", "left", "fallen", "how"}
                or set(one) == {"how"}
                or one.get("how", how) not in STOPS
                or one.get("bloodied", True) is not True
                or any(k in one and not count(one[k]) for k in ("hp", "left"))
                or not isinstance(fallen, dict)
                or ("fallen" in one and not fallen)
                or not all(count(n) for n in fallen.values())):
            problems.append(
                f"{where}: quits when takes bloodied (true), hp, left (counts), "
                "fallen (a name and a count) and its own how beside one of "
                f"those, got {one!r}")
            continue
        whens.append(Until(
            bloodied="bloodied" in one, hp=one.get("hp", 0),
            left=one.get("left", 0),
            fallen=tuple((str(k).strip(), n) for k, n in fallen.items()),
            how=one.get("how", how)))
    together = raw.get("together", False)
    if not isinstance(together, bool) or (
            together and all(w.how != "yields" for w in whens)):
        problems.append(
            f"{where}: quits together is true or false, and only for one that "
            "gives up")
        return None
    talk = None
    if (said := raw.get("talk")) is not None:
        from combat_engine.engine.skills import SKILLS

        if (not isinstance(said, dict) or set(said) - {"unbloodied"}
                != {"what", "skills", "dc"} or not str(said["what"]).strip()
                or not isinstance(said["skills"], list) or not said["skills"]
                or not set(said["skills"]) <= set(SKILLS) or not count(said["dc"])
                or not isinstance(said.get("unbloodied", False), bool)
                or any(w.how != "yields" for w in whens)):
            problems.append(
                f"{where}: quits talk is for one that yields: 'what' a hero does, "
                f"its 'skills' and 'dc', and maybe 'unbloodied', got {said!r}")
            return None
        talk = Talk(str(said["what"]).strip(), tuple(said["skills"]), said["dc"],
                    said.get("unbloodied", False))
    return Quits(tuple(whens), str(raw.get("says", "")).strip(), together, talk)


def _as_stands(
    raw: Any, where: str, problems: list[str],
) -> tuple[str, str] | None:
    """Where this line starts, or None for the row it is dealt into. #2056."""
    if raw is None:
        return None
    if raw in (SPREAD, WAY, OVER):
        return (raw, "")
    if (isinstance(raw, dict) and set(raw) == {BESIDE}
            and isinstance(raw[BESIDE], str) and raw[BESIDE].strip()):
        return (BESIDE, raw[BESIDE].strip())
    problems.append(
        f"{where}: stands is {SPREAD!r}, {WAY!r}, {OVER!r} or {{{BESIDE!r}: a name}}, "
        f"got {raw!r}")
    return None


def _as_foe(raw: Any, where: str, problems: list[str]) -> FoeSpec:
    if not isinstance(raw, dict):
        problems.append(f"{where}: a foe must be an object, got {type(raw).__name__}")
        return FoeSpec()
    count = raw.get("count", 1)
    if not isinstance(count, int) or count < 1:
        problems.append(f"{where}: count must be a positive integer, got {count!r}")
        count = 1
    role = str(raw.get("role", "")).strip().lower()
    if role and role not in ROLES:
        problems.append(f"{where}: role {role!r} is not one of {', '.join(ROLES)}")
    rank = str(raw.get("rank", "standard")).strip().lower()
    if rank not in RANKS:
        problems.append(f"{where}: rank {rank!r} is not one of {', '.join(RANKS)}")
        rank = "standard"
    words = tuple(str(w).strip().lower() for w in raw.get("words", ()) if str(w).strip())
    size = str(raw.get("size", "")).strip().lower()
    if size and size not in list(Size):
        problems.append(f"{where}: size {size!r} is not one of {', '.join(Size)}")
        size = ""

    def whole(key: str, floor: int = 0) -> int:
        got = raw.get(key, 0)
        if not isinstance(got, int) or got < floor:
            problems.append(
                f"{where}: {key} must be an integer of at least {floor}, "
                f"got {got!r}")
            return 0
        return got

    at = whole("at") or 1
    if "at" in raw and (not isinstance(raw["at"], int) or raw["at"] < 1):
        problems.append(f"{where}: at must be round 1 or later, got {raw['at']!r}")
        at = 1
    every = whole("every")
    until = whole("until")
    # **A repeat must be capped.** The module's own wave stops on either a
    # landmark being destroyed or a round cap -- the round cap is the half
    # this can express, and without it a wave fields a creature every round until
    # `MAX_ROUNDS`, which is an unbounded fight and, if it earned XP, an
    # unbounded reward.
    if every and not until:
        problems.append(
            f"{where}: a repeating wave needs `until` -- reinforcements with "
            "no last round are an unbounded fight")
    if until and not every:
        problems.append(
            f"{where}: `until` only means something with `every`; a wave "
            "that arrives once arrives on `at`")
    if until and every and until < at:
        problems.append(
            f"{where}: until {until} is before at {at}, so this wave never "
            "arrives")
    # **Refs, and refused if they are not ref-shaped.** A card is the one
    # field here with no name fallback, so a module writing a word gets
    # told rather than silently fielding a creature with nothing added --
    # `reflavour.apply` would drop an unresolvable ref in silence, which is
    # the right behaviour there and the wrong place to find out.
    def cards(key: str) -> tuple[str, ...]:
        said, got = raw.get(key, ()), ()
        if not said:
            return ()
        if isinstance(said, str) or not isinstance(said, (list, tuple)):
            problems.append(
                f"{where}: `{key}` is a list of refs, not {type(said).__name__}")
            return ()
        for one in said:
            ref = str(one).strip()
            if not _REF_SHAPED.match(ref):
                problems.append(
                    f"{where}: `{key}` takes a ref like `m1234a5`,"
                    f" not {ref!r} -- a card has no name fallback")
                continue
            got += (ref,)
        return got

    return FoeSpec(
        count=count, name=str(raw.get("name", "")).strip(),
        words=words, role=role, rank=rank, level=whole("level"),
        hp=whole("hp"), hurt=whole("hurt"), size=size,
        at=at, every=every, until=until,
        worth=bool(raw.get("worth", True)),
        per_hero=bool(raw.get("per_hero", False)),
        lived=str(raw.get("lived", "")).strip(),
        comes_if=str(raw.get("comes_if", "")).strip(),
        unless=str(raw.get("unless", "")).strip(),
        surges=whole("surges"),
        spared=str(raw.get("spared", "")).strip(),
        powers=cards("powers"), spent=cards("spent"),
        when=_as_when(raw, where, problems),
        needs=_as_needs(raw.get("needs"), where, problems),
        quits=_as_quits(raw.get("quits"), where, problems),
        stands=_as_stands(raw.get("stands"), where, problems),
        goes_after=str(raw.get("goes_after", "")).strip(),
        rides=str(raw.get("rides", "")).strip(),
        apart=bool(raw.get("apart", False)),
        opens_doors=raw.get("opens_doors"),
        joins=str(raw.get("joins", "")).strip(),
        spot=str(raw.get("spot", "")).strip(),
        says=str(raw.get("says", "")).strip(),
    )


def _as_trap(raw: Any, where: str, problems: list[str]) -> TrapSpec:
    if not isinstance(raw, dict) or not str(raw.get("name", "")).strip():
        problems.append(f"{where}: a trap is an object with a name")
        return TrapSpec()
    count = raw.get("count", 1)
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        problems.append(
            f"{where}: a trap's count must be a positive integer, got {count!r}")
        count = 1
    if left := sorted(set(raw) - {"name", "count", "awake", "spares_foes"}):
        problems.append(f"{where}: a trap has no {', '.join(left)}")
    for key in ("awake", "spares_foes"):
        if not isinstance(raw.get(key, False), bool):
            problems.append(f"{where}: a trap's {key} is true or false, got {raw[key]!r}")
    return TrapSpec(name=str(raw["name"]).strip(), count=count,
                    awake=raw.get("awake") is True,
                    spares_foes=raw.get("spares_foes") is True)


def _as_quest(raw: Any, where: str, problems: list[str]) -> Quest | None:
    """One quest. Its scene and affordance ids are checked in `parse`."""
    if not isinstance(raw, dict):
        problems.append(f"{where}: a quest must be an object")
        return None
    ident = str(raw.get("id", "")).strip()
    if not ident:
        problems.append(f"{where}: a quest needs an id")
        return None
    kind = str(raw.get("kind", "major")).strip().lower() or "major"
    if kind not in QUEST_KINDS:
        problems.append(
            f"{where}: quest {ident!r} is {kind!r}; it must be one of "
            f"{', '.join(QUEST_KINDS)}"
        )
        kind = "major"
    xp = raw.get("xp", 0)
    if not isinstance(xp, int) or isinstance(xp, bool) or xp < 0:
        problems.append(
            f"{where}: quest {ident!r} has xp {xp!r}; it must be a "
            "non-negative integer"
        )
        xp = 0
    coins = raw.get("coins", 0)
    if not isinstance(coins, int) or isinstance(coins, bool) or coins < 0:
        problems.append(f"{where}: quest {ident!r} pays {coins!r}; coins is the whole "
                        "party's gold, a number that is not below zero")
        coins = 0
    done = str(raw.get("done_when", "")).strip()
    if not done:
        problems.append(
            f"{where}: quest {ident!r} has no `done_when`, so nothing could "
            "ever complete it -- name the scene or affordance that does"
        )
        return None
    return Quest(
        id=ident, kind=kind, xp=xp, done_when=done,
        offered_by=str(raw.get("offered_by", "")).strip(),
        fails=tuple(str(f).strip() for f in raw.get("fails", ())
                    if str(f).strip()),
        says=str(raw.get("says", "")).strip(),
        keeps=str(raw.get("keeps", "")).strip(),
        coins=coins,
    )


def _as_warned(raw: Any, where: str, problems: list[str]) -> Warned | None:
    """What a warning changes. Its scenes are checked in `parse`. #2098."""
    if raw is None:
        return None
    if (not isinstance(raw, dict)
            or set(raw) - {f.name for f in fields(Warned)}
            or not isinstance(raw.get("by"), list) or not raw["by"]
            or not all(isinstance(x, str) for x in raw["by"])
            or not isinstance(raw.get("who", []), list)
            or not all(isinstance(x, str) for x in raw.get("who", []))
            or raw.get("readiness", "ready") not in READINESS
            or not isinstance(raw.get("join", False), int)
            or raw.get("join", 0) < 0
            or not isinstance(raw.get("says", ""), str)):
        problems.append(
            f"{where}: warned takes by (a list of fights), who (names), "
            f"readiness, join (true, or a round) and says, got {raw!r}")
        return None
    out = Warned(tuple(raw["by"]), tuple(raw.get("who", [])),
                 raw.get("readiness", ""),
                 int(raw.get("join", 0)), raw.get("says", "").strip())
    if not (out.readiness or out.join or out.says):
        problems.append(f"{where}: warned changes nothing here")
        return None
    return out


def _as_read_if(raw: Any, where: str, problems: list[str]) -> ReadIf | None:
    """One `read_if` entry. Its quest ids are checked in `parse`."""
    names = {f.name for f in fields(ReadIf)}
    if not isinstance(raw, dict) or set(raw) - names:
        problems.append(f"{where}: read_if takes {', '.join(sorted(names))}, "
                        f"got {raw!r}")
        return None
    says = str(raw.get("says", "")).strip()
    if not says:
        problems.append(f"{where}: a read_if with no `says` reads nothing")
    lists = {}
    for key in ("done", "undone", "among"):
        got = raw.get(key, ())
        if not isinstance(got, (list, tuple)):
            problems.append(f"{where}: read_if `{key}` must be a list of quests")
            got = ()
        lists[key] = tuple(str(x).strip() for x in got)
    least, most = raw.get("least"), raw.get("most")
    for key, n in (("least", least), ("most", most)):
        if n is not None and (not isinstance(n, int) or isinstance(n, bool)
                              or not 0 <= n <= len(lists["among"])):
            problems.append(f"{where}: read_if `{key}` must be from 0 to the "
                            f"number of quests in `among`, got {n!r}")
            return None
    if bool(lists["among"]) != (least is not None or most is not None):
        problems.append(f"{where}: read_if needs `among` and a `least` or "
                        "`most` together")
    if not any(lists.values()):
        problems.append(f"{where}: a read_if that names no quest is always "
                        "read, so it belongs in `sets`")
    return ReadIf(says=says, least=least, most=most, **lists)


def _as_cost(raw: Any, where: str, problems: list[str]) -> Cost | None:
    """One `cost` entry. The vocabulary is closed, like every other here."""
    if not isinstance(raw, dict):
        problems.append(f"{where}: a cost must be an object")
        return None
    what = str(raw.get("what", "")).strip().lower()
    if what not in COSTS:
        problems.append(
            f"{where}: cost {what!r} is not one of {', '.join(COSTS)}"
        )
        return None
    each = raw.get("each", 1)
    if not isinstance(each, int) or isinstance(each, bool) or each < 1:
        problems.append(
            f"{where}: cost {what!r} has each {each!r}; it is how many per "
            "character and must be a positive integer"
        )
        each = 1
    scene = str(raw.get("scene", "")).strip()
    if (what in LATER) != bool(scene):
        problems.append(
            f"{where}: a {' or '.join(LATER)} cost names the 'scene' it lands "
            "on, and no other cost does"
        )
    lasting = raw.get("lasting", False)
    if not isinstance(lasting, bool) or (lasting and what not in LASTING):
        problems.append(
            f"{where}: lasting is {lasting!r} on a {what!r} cost; it is true "
            f"or false, and only for {', '.join(LASTING)}")
        lasting = False
    bounds: dict[str, int | None] = {}
    for key in ("least", "most"):
        n = raw.get(key)
        if n is not None and (
                not isinstance(n, int) or isinstance(n, bool) or n < 0):
            problems.append(f"{where}: {key} is {n!r}; it is a number of "
                            "successes")
            n = None
        bounds[key] = n
    least, most = bounds["least"], bounds["most"]
    if least is not None and most is not None and least > most:
        problems.append(f"{where}: least {least} is above most {most}, so it "
                        "could never be charged")
    return Cost(what=what, each=each, says=str(raw.get("says", "")).strip(),
                scene=scene, least=least, most=most, lasting=lasting)


def _as_learned(raw: Any, where: str, problems: list[str]) -> Learned | None:
    at = raw.get("at") if isinstance(raw, dict) else None
    says = str(raw.get("says", "")).strip() if isinstance(raw, dict) else ""
    about = str(raw.get("about", "")).strip() if isinstance(raw, dict) else ""
    if (not isinstance(at, int) or isinstance(at, bool) or at < 0
            or not says or not about):
        problems.append(f"{where}: must be an object with 'at', a number of "
                        "successes, 'says', and 'about', who or what it "
                        "concerns")
        return None
    return Learned(at=at, says=says, about=about)


def _as_timed(raw: Any, where: str, problems: list[str]) -> Timed | None:
    """One timeline entry. Its `scene` and `unless` are checked in `parse`,
    which is the only place that knows every scene id and flag."""
    if not isinstance(raw, dict):
        problems.append(f"{where}: a timeline entry must be an object")
        return None
    scene = str(raw.get("scene", "")).strip()
    if not scene:
        problems.append(f"{where}: a timeline entry needs a 'scene' to fire")
        return None
    when = raw.get("when", 0)
    if not isinstance(when, int) or isinstance(when, bool) or when < 1:
        problems.append(
            f"{where}: when is {when!r}; it is which tick the entry is due "
            "on and must be a positive integer"
        )
        return None
    unit = str(raw.get("unit", "scene")).strip().lower()
    if unit not in UNITS:
        problems.append(
            f"{where}: unit {unit!r} is not one of {', '.join(UNITS)}"
        )
        unit = "scene"
    return Timed(
        when=when, scene=scene, unit=unit,
        unless=str(raw.get("unless", "")).strip(),
        says=str(raw.get("says", "")).strip(),
    )


def _as_tongue(raw: Any, where: str, problems: list[str]) -> Tongue | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {"language", "means"}:
        problems.append(f"{where}: tongue is an object with 'language' and 'means'")
        return None
    language = str(raw["language"]).strip().lower()
    means = str(raw["means"]).strip()
    if language not in SPOKEN or language == "common":
        problems.append(f"{where}: {raw['language']!r} is not a language somebody may "
                        f"lack. Known: {', '.join(w for w in SPOKEN if w != 'common')}")
        return None
    if not means:
        problems.append(f"{where}: tongue needs what the words mean")
        return None
    return Tongue(language, means)


def _as_notice(raw: Any, where: str, problems: list[str]) -> Notice | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object with 'skill', 'dc' and "
                        "'says'")
        return None
    skill = str(raw.get("skill", "")).strip().lower()
    says = str(raw.get("says", "")).strip()
    before = len(problems)
    dc = _stated_dc(raw, where, "it", problems)
    tongue = _as_tongue(raw.get("tongue"), where, problems)
    plain = tongue is not None and not dc and not skill
    if skill not in SKILLS and not plain:
        problems.append(f"{where}: {skill!r} is not a skill. Known: "
                        f"{', '.join(sorted(SKILLS))}")
    if not says and tongue is None:
        problems.append(f"{where}: says nothing, so passing it is worth "
                        "nothing")
    if not dc and not plain and len(problems) == before:
        problems.append(f"{where}: needs the page's 'dc'. Without a number "
                        "everybody sees it, and it belongs in 'sets'")
    if len(problems) > before:
        return None
    return Notice(skill=skill, dc=dc, says=says,
                  about=str(raw.get("about", "")).strip(), tongue=tongue)


def _as_found(raw: Any, where: str, problems: list[str]) -> Found | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object with 'says' and 'about'")
        return None
    said = {k: str(raw.get(k, "")).strip()
            for k in ("says", "about", "skill", "opens")}
    before = len(problems)
    dc = _stated_dc(raw, where, "it", problems)
    tongue = _as_tongue(raw.get("tongue"), where, problems)
    for name in ("says", "about"):
        if not said[name]:
            problems.append(f"{where}: needs {name!r}")
    if said["skill"] and said["skill"].lower() not in SKILLS:
        problems.append(f"{where}: {said['skill']!r} is not a skill. Known: "
                        f"{', '.join(sorted(SKILLS))}")
    if bool(said["skill"]) != bool(dc) and len(problems) == before:
        problems.append(f"{where}: a search needs both 'skill' and 'dc', and "
                        "something lying in plain sight has neither")
    if len(problems) > before:
        return None
    return Found(says=said["says"], about=said["about"],
                 skill=said["skill"].lower(), dc=dc, opens=said["opens"],
                 tongue=tongue)


_AMBUSH = ("passive", "warns", "turns", "safe", "told")


def _as_ambush(raw: Any, where: str, problems: list[str]) -> Ambush | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append(f"{where}: ambush must be an object with the 'dc' "
                        "that notices it")
        return None
    before = len(problems)
    if extra := sorted(set(raw) - {"dc", "skill", "unless", *_AMBUSH}):
        problems.append(f"{where}: ambush does not know {', '.join(extra)}")
    skill = str(raw.get("skill", "perception")).strip().lower()
    if skill not in SKILLS:
        problems.append(f"{where}: ambush skill {skill!r} is not a skill")
    dc = _stated_dc(raw, where, "the ambush", problems)
    if not dc and len(problems) == before:
        problems.append(f"{where}: ambush needs the page's 'dc'")
    if raw.get("safe") and not raw.get("turns"):
        problems.append(f"{where}: an ambush that is safe to miss and turns "
                        "nothing round does nothing")
    if raw.get("turns") and not (raw.get("warns") or raw.get("safe")):
        problems.append(f"{where}: an ambush that turns round needs 'warns': "
                        "a hero nobody warned would be caught by monsters who "
                        "are caught themselves")
    for name in _AMBUSH:
        if not isinstance(raw.get(name, False), bool):
            problems.append(f"{where}: ambush {name} is true or false")
    if len(problems) > before:
        return None
    return Ambush(dc=dc, skill=skill,
                  unless=str(raw.get("unless", "")).strip(),
                  **{name: raw.get(name, False) for name in _AMBUSH})


def _as_haul(raw: Any, where: str, problems: list[str]) -> Haul | None:
    """A scene's `treasure`. Item words are not looked up here: see `_as_grant`."""
    if raw is None:
        return None
    before = len(problems)

    def number(got: Any, what: str) -> float:
        if isinstance(got, bool) or not isinstance(got, int | float) or got < 0:
            problems.append(f"{where}: treasure {what} is {got!r}, and it is "
                            "an amount of gold")
            return 0
        return got

    if not isinstance(raw, dict):
        problems.append(f"{where}: treasure must be an object")
        return None
    if extra := sorted(set(raw) - {"coins", "finds"}):
        problems.append(f"{where}: treasure does not know {', '.join(extra)}")
    coins = number(raw.get("coins", 0), "coins")
    finds: list[Find] = []
    for item in raw.get("finds", ()) or ():
        if not isinstance(item, dict) or set(item) - {
                "what", "gp", "level", "count", "of", "rarity"}:
            problems.append(f"{where}: a find has a 'what', a 'gp', a 'level', "
                            f"a 'count', an 'of' and a 'rarity', not {item!r}")
            continue
        of, rarity = item.get("of", []), item.get("rarity", "")
        if (not isinstance(of, list) or not set(of) <= set(WORN)
                or rarity not in ("", "Common", "Uncommon", "Rare")
                or ((of or rarity) and (item.get("what") or not item.get("level")))):
            problems.append(f"{where}: 'of' and 'rarity' go with a level and no 'what': "
                            f"a list out of {', '.join(WORN)}, and Common, Uncommon or "
                            f"Rare, not {item!r}")
            continue
        what = str(item.get("what", "")).strip()
        gp = number(item.get("gp", 0), f"{what!r} gp")
        level, count = item.get("level", 0), item.get("count", 1)
        if any(isinstance(n, bool) or not isinstance(n, int) or n < low
               for n, low in ((level, 0), (count, 1))):
            problems.append(f"{where}: find {what!r} has a level or a count "
                            "that is not a whole number")
            continue
        if gp and (level or not what):
            problems.append(f"{where}: a find worth gold needs a 'what' and "
                            "no 'level', which is a magic item's")
        if not what and not level:
            problems.append(f"{where}: a find needs a 'what' or a 'level'")
        finds.append(Find(what=what, gp=gp, level=level, count=count,
                          of=tuple(of), rarity=rarity))
    if not coins and not finds:
        problems.append(f"{where}: treasure holds nothing")
    if len(problems) > before:
        return None
    return Haul(coins=coins, finds=tuple(finds))


def _as_grant(raw: Any, where: str, problems: list[str]) -> Grant | None:
    """One `grants` entry.

    Deliberately **not** resolved here. `_as_scene` runs at validation time
    and must work with no database -- `--validate` is the one command a
    converter runs before anything is built -- so whether the word matches
    an item is `loot.find`'s question at grant time, and an unmatched one
    is reported there rather than refused here.
    """
    if not isinstance(raw, dict):
        problems.append(f"{where}: a grant must be an object")
        return None
    what = str(raw.get("what", "")).strip()
    if not what:
        problems.append(f"{where}: a grant needs a 'what' -- an item ref, or "
                        "the module's own word for the thing")
        return None
    count = raw.get("count", 1)
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        problems.append(
            f"{where}: grant {what!r} has count {count!r}; it must be a "
            "positive integer"
        )
        count = 1
    return Grant(what=what, count=count)


def _as_person(raw: Any, where: str, problems: list[str]) -> Person | None:
    """One cast entry: the half of a character that travels."""
    if not isinstance(raw, dict):
        problems.append(f"{where}: a cast entry must be an object")
        return None
    name = str(raw.get("name", "")).strip()
    if not name:
        problems.append(f"{where}: a cast entry needs a name")
        return None
    return Person(
        name=name,
        wants=str(raw.get("wants", "")).strip(),
        voice=str(raw.get("voice", "")).strip(),
        looks=str(raw.get("looks", "")).strip(),
    )


def _agree(scene_id: str, npcs: tuple[Npc, ...], cast: dict[str, Person],
           problems: list[str]) -> tuple[Npc, ...]:
    """Fill a scene's npcs from the cast, and refuse a contradiction.

    **Inherit when the scene is silent, refuse when it disagrees.** The
    alternative -- preferring one side -- is how the drift in #944 stayed
    invisible: whichever value won, the other was written down and
    ignored, and nothing said so. A module that means to change somebody
    changes the cast entry.

    A name not in the cast is left alone rather than refused, because a
    walk-on who appears once is legitimate and a cast is not required to
    be exhaustive. What that costs is the typo case: a misspelling makes a
    walk-on rather than a complaint. Said out loud here because #944 hoped
    the refusal would fall out for free, and it only does if the cast is
    exhaustive -- which would refuse every one-scene character.
    """
    # No `if not cast` fast path: with an empty cast every npc takes the
    # walk-on branch and comes back unchanged, so the guard changed
    # nothing -- a plant that removed it stayed green. Fifth dead guard of
    # this shape on this branch.
    out: list[Npc] = []
    for who in npcs:
        known = cast.get(who.name)
        if known is None:
            out.append(who)
            continue
        for field_ in ("wants", "voice", "looks"):
            mine = getattr(who, field_)
            theirs = getattr(known, field_)
            if mine and theirs and mine != theirs:
                problems.append(
                    f"scene {scene_id!r}: npc {who.name!r} sets {field_} to "
                    f"{mine!r} and the cast says {theirs!r} -- change the "
                    "cast entry rather than contradicting it here"
                )
        out.append(replace(
            who,
            wants=who.wants or known.wants,
            voice=who.voice or known.voice,
            looks=who.looks or known.looks,
        ))
    return tuple(out)


def _as_npc(raw: Any, where: str, problems: list[str]) -> Npc | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: an npc must be an object")
        return None
    name = str(raw.get("name", "")).strip()
    if not name:
        problems.append(f"{where}: an npc needs a name")
        return None
    def lines(key: str) -> tuple[str, ...]:
        got = raw.get(key, ())
        if isinstance(got, str):
            got = [got]
        return tuple(str(x).strip() for x in got if str(x).strip())
    looks, comes = str(raw.get("looks", "")).strip(), str(raw.get("comes", "")).strip()
    if way := _COMES_IN.search(looks):
        comes = comes or way[1].strip(" ,")
        looks = (looks[:way.start()] + looks[way.end():]).strip(" ;,")
    return Npc(
        name=name, wants=str(raw.get("wants", "")).strip(),
        knows=lines("knows"), hides=lines("hides"),
        voice=str(raw.get("voice", "")).strip(), looks=looks, comes=comes,
        unseen=str(raw.get("unseen", "")).strip(),
        lived=str(raw.get("lived", "")).strip(),
        arrives=str(raw.get("arrives", "")).strip(),
    )


def _stated_dc(raw: Any, where: str, what: str,
               problems: list[str]) -> int:
    """The DC the page printed, or 0. One reader for both callers.

    A negative or non-integer DC is refused rather than coerced: a module
    carrying `"dc": "hard"` has made a category mistake, and silently
    reading it as 0 would fall back to the band and look like it worked.
    """
    got = raw.get("dc", 0)
    if got in (0, None, ""):
        return 0
    if not isinstance(got, int) or isinstance(got, bool) or got < 1:
        problems.append(
            f"{where}: {what} has dc {got!r}; a stated DC is a positive "
            "integer, or leave it out and the band is used"
        )
        return 0
    return got


def _whole(raw: Any, key: str, least: int, where: str, skill: str,
           problems: list[str]) -> int:
    """A whole number no lower than `least`, which is also the default."""
    got = raw.get(key, least)
    if not isinstance(got, int) or isinstance(got, bool) or got < least:
        problems.append(f"{where}: '{skill}' has {key} {got!r}; it must be a "
                        f"whole number, {least} or more")
        return least
    return got


def _as_lore(raw: Any, where: str, problems: list[str]) -> Lore | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: a lore entry must be an object")
        return None
    fact = str(raw.get("fact", "")).strip()
    if not fact:
        problems.append(f"{where}: a lore entry needs a 'fact'")
        return None
    skill = str(raw.get("skill", "")).strip().lower()
    if skill not in SKILLS:
        # **A lore row without a skill is refused, where an affordance
        # without one is fine.** An affordance with no skill is a thing a
        # character may simply do; lore with no skill is a fact nobody
        # rolls for, which is not knowledge-you-might-have, it is just a
        # sentence -- and it would arrive every scene for everybody.
        problems.append(
            f"{where}: lore {fact[:40]!r} needs a skill to recall it by; "
            f"one of: {', '.join(sorted(SKILLS))}"
        )
        return None
    band = str(raw.get("band", "moderate")).strip().lower()
    if band not in BANDS:
        problems.append(
            f"{where}: lore {fact[:40]!r} has band {band!r}; "
            f"one of: {', '.join(BANDS)}"
        )
        band = "moderate"
    return Lore(fact=fact, skill=skill, band=band,
                dc=_stated_dc(raw, where, f"lore {fact[:30]!r}", problems),
                once=bool(raw.get("once", True)),
                certain=bool(raw.get("certain", False)),
                after=str(raw.get("after", "")).strip())


def _as_affordance(raw: Any, where: str, problems: list[str]) -> Affordance | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: an affordance must be an object")
        return None
    aid = str(raw.get("id", "")).strip()
    if not aid:
        problems.append(f"{where}: an affordance needs an id")
        return None
    what = str(raw.get("what", "")).strip()
    if not what:
        # **The matcher reads this, not the id.** An affordance with no
        # description gives the model a bare slug to compare an intent
        # against, which is the condition the measurement in #801 was *not*
        # taken under -- so it would be shipping on evidence that does not
        # cover it.
        problems.append(
            f"{where}: affordance {aid!r} needs a 'what' -- the matcher "
            "compares an intent against that sentence, not against the id"
        )
    skill = str(raw.get("skill", "")).strip().lower()
    if skill and skill not in SKILLS:
        problems.append(
            f"{where}: affordance {aid!r} names {skill!r}, which is not a "
            f"skill. Known: {', '.join(sorted(SKILLS))}"
        )
    band = str(raw.get("band", "moderate")).strip().lower()
    if band not in BANDS:
        problems.append(
            f"{where}: affordance {aid!r} has band {band!r}, not one of "
            f"{', '.join(BANDS)}"
        )
        band = "moderate"
    if skill and not (raw.get("win") or raw.get("lose")):
        # A roll with no stated consequence is a die thrown for nothing, and
        # the DM has no fact to speak to afterwards.
        problems.append(
            f"{where}: affordance {aid!r} rolls {skill} and says what neither "
            "winning nor losing does"
        )
    return Affordance(
        id=aid, what=what, skill=skill, band=band,
        dc=_stated_dc(raw, where, f"affordance {aid!r}", problems),
        win=str(raw.get("win", "")).strip(),
        lose=str(raw.get("lose", "")).strip(),
        once=bool(raw.get("once", True)),
        leads_to=str(raw.get("leads_to", "")).strip(),
        flag=str(raw.get("flag", "")).strip(),
        if_done=str(raw.get("if_done", "")).strip(),
        unless_done=str(raw.get("unless_done", "")).strip(),
        who=str(raw.get("who", "")).strip(),
    )


def _as_spans(raw: dict, where: str, kind: str, index: int,
              problems: list[str]) -> tuple[tuple[str, ...], tuple[Scene, ...]]:
    """What a challenge runs through, and each thing in the way there. #2374.

    A hurdle is read as a challenge scene of its own, so all the checks on one hold.
    A skill it names bare has the whole challenge's own row, and one that names no
    skills can be passed with any of them.
    """
    spans, given = raw.get("spans") or [], raw.get("hurdles") or []
    if not spans and not given:
        return (), ()
    if kind != "skill_challenge" or not isinstance(spans, list) or not (
            spans and isinstance(given, list) and given):
        problems.append(f"{where}: spans is a list of scenes and hurdles a list of what is "
                        "in the way there, on a skill challenge, and it takes both")
        return (), ()
    for name in ("on_success", "on_failure", "attack", "gift"):
        if raw.get(name):
            problems.append(f"{where}: {name} needs the challenge over where it began, and "
                            "one with spans is not")
    rows = {str(r.get("skill", "")).strip().lower(): r
            for key in ("primary", "secondary") for r in raw.get(key) or ()
            if isinstance(r, dict)}
    made = []
    for n, one in enumerate(given):
        if not isinstance(one, dict) or not str(one.get("sets", "")).strip():
            problems.append(f"{where}: hurdle {n + 1} needs a 'sets', what the party sees")
            continue
        ways = [rows.get(w.strip().lower(), w) if isinstance(w, str) else w
                for w in one.get("primary") or raw.get("primary") or ()]
        named = {str(w.get("skill", "") if isinstance(w, dict) else w).strip().lower()
                 for w in ways}

        def spare(row: Any, taken: set[str] = named) -> bool:
            return str(row.get("skill", "") if isinstance(row, dict) else row
                       ).strip().lower() not in taken

        scene = _as_scene({
            "id": f"{raw.get('id')}~{n + 1}", "kind": kind, "name": raw.get("name", ""),
            "sets": one["sets"], "brief": one.get("brief") or raw.get("brief", ""),
            "complexity": raw.get("complexity"), "level": raw.get("level", 0),
            "primary": ways,
            "secondary": [r for r in raw.get("secondary") or () if spare(r)],
            "fails": {s: t for s, t in dict(raw.get("fails") or {}).items() if spare(s)},
        }, index, problems)
        if scene is not None:
            made.append(scene)
    return tuple(str(s).strip() for s in spans), tuple(made)


def _as_moves(raw: dict, where: str, long: bool, problems: list[str],
              ) -> tuple[tuple[Bite, ...], tuple[str, ...], tuple[tuple[str, int], ...]]:
    """What a long challenge's failures do, and what else moves its tally. #2374."""
    steps, runs, feeds = raw.get("steps") or [], raw.get("escapes"), raw.get("feeds") or {}
    if (steps or runs or feeds or "surprises" in raw) and not long:
        problems.append(f"{where}: steps, escapes, feeds and surprises are for a challenge "
                        "with spans")
        return (), (), ()
    if type(raw.get("surprises", 0)) is not int or raw.get("surprises", 0) < 0:
        problems.append(f"{where}: surprises is how many at most, 0 or more")
    names = {f.name for f in fields(Bite)}
    bites = []
    for one in steps if isinstance(steps, list) else [steps]:
        if (not isinstance(one, dict) or set(one) - names
                or not isinstance(one.get("at"), int) or one["at"] < 1
                or not str(one.get("says", "")).strip()
                or not str(one.get("about", "")).strip()
                or not isinstance(one.get("rouses", False), bool)):
            problems.append(f"{where}: a step takes at (how many failures), says, about, and "
                            f"may take rouses and ambush, got {one!r}")
            continue
        bites.append(Bite(one["at"], one["says"].strip(), one["about"].strip(),
                          one.get("rouses", False),
                          _as_ambush(one.get("ambush"), where, problems)))
    if runs is not None and runs is not True and not (
            isinstance(runs, list) and runs and all(isinstance(x, str) and x for x in runs)):
        problems.append(f"{where}: escapes is true, or the names of who would tell")
        runs = None
    if not isinstance(feeds, dict) or not all(
            isinstance(n, int) and not isinstance(n, bool) and n for n in feeds.values()):
        problems.append(f"{where}: feeds is a choice and the successes it brings, for each, "
                        "or the failures, below 0")
        feeds = {}
    return (tuple(sorted(bites, key=lambda b: b.at)),
            ("",) if runs is True else tuple(runs or ()),
            tuple((str(k), n) for k, n in feeds.items()))


def _as_scene(raw: Any, index: int, problems: list[str]) -> Scene | None:
    where = f"scene {index}"
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object, got {type(raw).__name__}")
        return None
    scene_id = str(raw.get("id", "")).strip()
    if not scene_id:
        problems.append(f"{where}: needs an id")
        return None
    where = f"scene {scene_id!r}"

    kind = str(raw.get("kind", "")).strip().lower()
    if kind not in KINDS:
        problems.append(f"{where}: kind {kind!r} is not one of {', '.join(KINDS)}")
        return None

    if raw.get("quests"):
        # Read by nothing here, so five printed ones never paid. #1975.
        problems.append(
            f"{where}: `quests` go at the top of the module, beside `scenes`. "
            "`offered_by` is the id of the scene that gives one")

    terrain = tuple(str(w).strip().lower() for w in raw.get("terrain", ()) if str(w).strip())
    for word in terrain:
        # **A printed terrain ref is allowed beside the closed vocabulary.**
        # Camille's call on `#458`, asked directly: *"A would be better"* --
        # use the real imported terrain on the battle map rather than only
        # the invented words. 145 rows are in `game.db` and a scene could
        # not name one, because this set is closed.
        #
        # `engine.cast._REF_LABEL` takes the `x<N>_<id>` shape now, so the
        # board accepts the label; this is the other half, and without it a
        # module naming a real ref is refused at load.
        #
        # **The honest limit, which `#458` states and this does not fix:**
        # the ref makes the square named and rough. A fantastic-terrain
        # row's printed *effect* stays unbuilt, because `effect` and
        # `usage` are prose. So a named hazard behaves like rough ground
        # until somebody builds the effect -- Camille chose that over
        # generic rubble knowing it.
        #
        # The closed set stays closed for *words*, which is what `#539`
        # built it for: seven gates across six files asked for words no
        # board would carry, and every one was silently False.
        if word not in TERRAIN_WORDS and not _REF_SHAPE.fullmatch(word):
            problems.append(
                f"{where}: terrain {word!r} is neither a terrain word nor a "
                f"printed terrain ref. Known words: "
                f"{', '.join(sorted(TERRAIN_WORDS))}"
            )

    going = str(raw.get("going", "")).strip().lower()
    if going and going not in GOING:
        problems.append(
            f"{where}: going {going!r} is not one of "
            f"{', '.join(sorted(GOING))}"
        )

    difficulty = str(raw.get("difficulty", "standard")).strip().lower()
    if difficulty not in DIFFICULTY:
        problems.append(
            f"{where}: difficulty {difficulty!r} is not one of "
            f"{', '.join(sorted(DIFFICULTY))}"
        )
        difficulty = "standard"

    # **Both forms accepted**: a bare skill name, which is what every
    # converted scene holds, or an object carrying what either result
    # means. Mixing them in one list is fine -- a module adding prose to
    # the two skills the page describes should not have to rewrite the
    # other four.
    def _skills(key: str) -> tuple[tuple[str, ...], list[Try]]:
        names: list[str] = []
        said: list[Try] = []
        for item in raw.get(key, ()):
            if isinstance(item, dict):
                skill = str(item.get("skill", "")).strip().lower()
                if not skill:
                    problems.append(
                        f"{where}: a {key} entry has no skill: {item!r}")
                    continue
                names.append(skill)
                grants = str(item.get("grants", "")).strip().lower()
                aimed = str(item.get("grants_to", "")).strip().lower()
                if grants and grants not in SECONDARY_EFFECTS:
                    problems.append(
                        f"{where}: {key} '{skill}' grants {grants!r}, which is "
                        f"not one of {', '.join(SECONDARY_EFFECTS)}")
                    grants = ""
                # **A primary may not carry one.** DMG2's list is about what a
                # *secondary* buys; a primary already scores. Dropping it
                # silently would leave a module believing a written effect
                # fires, which is the shape the `unused` table exists for.
                if grants and key == "primary":
                    problems.append(
                        f"{where}: primary '{skill}' carries grants "
                        f"{grants!r} -- the printed effects are what a "
                        f"SECONDARY check buys, and a primary scores already")
                    grants = ""
                if grants in SECONDARY_NEEDS_TARGET and not aimed:
                    problems.append(
                        f"{where}: {key} '{skill}' grants {grants!r} and names "
                        f"no grants_to -- that effect is aimed at a skill")
                    grants = ""
                if aimed and grants not in SECONDARY_NEEDS_TARGET:
                    problems.append(
                        f"{where}: {key} '{skill}' names grants_to {aimed!r} "
                        f"but grants {grants or 'nothing'!r}, which aims at "
                        f"no skill")
                    aimed = ""
                group = str(item.get("group", "")).strip().lower()
                if group and group not in GROUP_THRESHOLDS:
                    problems.append(
                        f"{where}: {key} '{skill}' is a group check needing "
                        f"{group!r}, which is not one of "
                        f"{', '.join(GROUP_THRESHOLDS)}")
                    group = ""
                # **A secondary may not be a group check.** A group check
                # scores the challenge; a secondary assists one. Accepting it
                # here would field a party-wide roll whose success buys a +2,
                # which is neither of the two printed things.
                if group and key == "secondary":
                    problems.append(
                        f"{where}: secondary '{skill}' is marked as a group "
                        f"check -- a group check scores the challenge, so it "
                        f"belongs on a primary")
                    group = ""
                costs = str(item.get("action", "")).strip().lower()
                if costs and costs not in IN_COMBAT_ACTIONS:
                    problems.append(
                        f"{where}: {key} '{skill}' costs {costs!r}, which is "
                        f"not one of {', '.join(IN_COMBAT_ACTIONS)}")
                    costs = ""
                # The same reader `Lore` and `Affordance` use, rather than a
                # third spelling of it: all three mean "the DC the page
                # printed, or 0 and use the band". #1792.
                printed = _stated_dc(item, where, f"{key} {skill!r}", problems)
                rises = _whole(item, "rises", 0, where, skill, problems)
                counts = _whole(item, "counts", 1, where, skill, problems)
                misses = _whole(item, "misses", 0, where, skill, problems)
                miss = item.get("miss", "")
                if miss and (miss not in MISSES or key != "secondary"):
                    problems.append(f"{where}: {key} '{skill}' miss {miss!r}: only on a "
                                    f"secondary, one of {', '.join(MISSES)}")
                    miss = ""
                lets_go = item.get("throws", [])
                if lets_go and (not isinstance(lets_go, list) or kind != "combat"
                                or key == "secondary"):
                    problems.append(
                        f"{where}: {key} '{skill}' throws: a list, on a fight's "
                        "own primary skill")
                    lets_go = []
                lets_go = [read_thrown(r, f"{where}: {key} '{skill}' throw {n + 1}",
                                       problems) for n, r in enumerate(lets_go)]
                if rises and not printed:
                    problems.append(
                        f"{where}: {key} '{skill}' rises with use, which "
                        "needs a dc to rise from")
                if counts != 1 and key == "secondary":
                    problems.append(
                        f"{where}: secondary '{skill}' cannot count as "
                        "successes -- it only helps")
                    counts = 1
                said.append(Try(
                    skill=skill,
                    rises=rises,
                    counts=counts,
                    misses=misses, miss=miss,
                    throws=tuple(filter(None, lets_go)),
                    dc=printed,
                    win=str(item.get("win", "")).strip(),
                    lose=str(item.get("lose", "")).strip(),
                    what=str(item.get("what", "")).strip(),
                    grants=grants,
                    grants_to=aimed,
                    group=group,
                    action=costs))
                continue
            if str(item).strip():
                names.append(str(item).strip().lower())
        return tuple(names), said

    primary, primary_says = _skills("primary")
    secondary, secondary_says = _skills("secondary")
    tries = tuple(primary_says + secondary_says)

    # -- the puzzle, which is a block rather than a list of them ----------
    #
    # One per scene, because the printed thing is *the* puzzle a room holds
    # and a scene with two is two scenes. `None` when the module writes
    # nothing, which is what the kind check below refuses for a `puzzle`
    # scene. #960.
    puzzle: Puzzle | None = None
    raw_puzzle = raw.get("puzzle")
    if isinstance(raw_puzzle, dict):
        answers = tuple(
            str(a).strip() for a in (raw_puzzle.get("answers") or ())
            if str(a).strip()
        )
        clues = tuple(
            str(c).strip() for c in (raw_puzzle.get("clues") or ())
            if str(c).strip()
        )
        skills = tuple(
            str(sk).strip().lower()
            for sk in (raw_puzzle.get("skills") or ())
            if str(sk).strip()
        )
        for skill in skills:
            if skill not in SKILLS:
                problems.append(
                    f"{where}: puzzle skill {skill!r} is not a skill."
                    f" Known: {', '.join(sorted(SKILLS))}"
                )
        prompt = str(raw_puzzle.get("prompt", "")).strip()
        if not prompt:
            problems.append(f"{where}: a puzzle needs a 'prompt' to pose")
        # **An unanswerable puzzle is refused rather than run.** A scene
        # with no accepted answer can only ever end stuck, and a stuck
        # puzzle and an unsolvable one print the same thing -- which is
        # the silently-false shape this component is warned about.
        raw_orders = raw_puzzle.get("orders") or []
        good = isinstance(raw_orders, list) and all(
            isinstance(o, list) and len(o) > 1 and all(
                isinstance(s, list) and s and all(
                    isinstance(w, str) and w.strip() for w in s) for s in o)
            for o in raw_orders)
        if not good:
            problems.append(f"{where}: 'orders' is a list of orders, each at least "
                            "two steps, each step the words that name it")
        orders = tuple(tuple(tuple(w.strip().lower() for w in s) for s in o)
                       for o in raw_orders) if good else ()
        if not isinstance(raw_puzzle.get("worth", True), bool):
            problems.append(f"{where}: a puzzle's 'worth' is true or false")
        if not answers and not orders:
            problems.append(
                f"{where}: a puzzle needs at least one accepted answer;"
                f" with none it can only ever end stuck, which reads"
                f" exactly like a puzzle nobody solved"
            )
        got = int(raw_puzzle.get("tries", 3) or 3)
        if got < 1:
            problems.append(
                f"{where}: a puzzle needs at least one try, not {got}")
        puzzle = Puzzle(
            prompt=prompt, answers=answers, clues=clues,
            skills=skills, tries=max(1, got), orders=orders,
            stuck=str(raw_puzzle.get("stuck", "")).strip(),
            worth=raw_puzzle.get("worth", True) is not False,
        )
    elif raw_puzzle is not None:
        problems.append(f"{where}: 'puzzle' must be an object, not a list")
    if kind == "puzzle" and puzzle is None:
        problems.append(f"{where}: a puzzle scene needs a 'puzzle' block")

    for skill in (*primary, *secondary):
        if skill not in SKILLS:
            problems.append(
                f"{where}: {skill!r} is not a skill. Known: {', '.join(sorted(SKILLS))}"
            )
    seen_twice = {s for s in (*primary, *secondary)
                  if (primary + secondary).count(s) > 1}
    if seen_twice:
        # A skill listed twice is two different DCs for one skill, and
        # `band_of` answers with the primary -- so the secondary entry is
        # silently dead, along with any prose on it.
        problems.append(
            f"{where}: {', '.join(sorted(seen_twice))} listed more than "
            "once across primary and secondary")

    complexity = raw.get("complexity", 0)
    if not isinstance(complexity, int) or complexity < 0:
        problems.append(f"{where}: complexity must be an integer, got {complexity!r}")
        complexity = 0
    if kind == "skill_challenge" and complexity not in complexity_table():
        problems.append(
            f"{where}: a skill challenge needs a complexity in "
            f"{min(complexity_table())}-{max(complexity_table())},"
            f" got {complexity}"
        )
    # **Two kinds of scene roll a challenge now, and that is the whole of
    # `#922`.** A `combat` scene carrying a complexity is DMG2's *in-combat
    # challenge*, which shares the fight's board -- so every test below that
    # used to read `kind == "skill_challenge"` is really asking *"does this
    # scene roll a challenge"*, and asking the narrower question would have
    # left an in-combat challenge with none of the checks the standalone one
    # gets.
    #
    # A `combat` scene with **no** complexity is an ordinary fight and is
    # untouched, which is what keeps every converted module playing exactly
    # as it did.
    in_combat = kind == "combat" and bool(complexity)
    rolls = kind == "skill_challenge" or in_combat
    if kind == "skill_challenge" and not primary:
        problems.append(f"{where}: a skill challenge needs at least one primary skill")
    if in_combat and not primary:
        problems.append(
            f"{where}: states a complexity, so it runs an in-combat "
            "challenge, and needs at least one primary skill to roll")
    if tries and not rolls:
        problems.append(
            f"{where}: a {kind} scene states what a skill check means, but "
            "only a scene that rolls a challenge uses them")

    # **Complexity 1 or 2, because both books say so.** See `IN_COMBAT_MAX`.
    # Refused rather than clamped: a module that wrote 4 meant a challenge
    # this shape cannot carry, and silently halving it would field a
    # different scene than the one the author described.
    if in_combat and complexity > IN_COMBAT_MAX:
        problems.append(
            f"{where}: an in-combat challenge is complexity 1-"
            f"{IN_COMBAT_MAX} and this states {complexity}. The printed "
            "reason is that a harder one leaves too few monsters to keep "
            "the rest of the party busy -- a standalone skill_challenge "
            "scene is where a bigger one belongs")

    # **Every check in a fight costs a named action.** The printed rule is
    # per check, so a partly-costed challenge would hand some skills a free
    # roll mid-fight. Named rather than defaulted to `standard`: the sample
    # that motivated this has an Endurance check every character makes as a
    # free action and a Perception check that buys somebody else a bonus, so
    # a default would quietly make three of its four skills wrong.
    if in_combat:
        costed = {t.skill for t in tries if t.action}
        want = set(primary) | set(secondary)
        if costed != want:
            missing = sorted(want - costed)
            problems.append(
                f"{where}: {', '.join(missing)} name no 'action'. An "
                "in-combat check costs a standard, move or minor action on "
                "the turn it is made, and the printed rule states one per "
                "check -- an uncosted check is a free roll in the middle of "
                "a fight")
    # And the mirror: outside a fight nothing spends an action, so a cost
    # written there is read by nothing.
    if not in_combat:
        costed = sorted({t.skill for t in tries if t.action})
        if costed:
            problems.append(
                f"{where}: {', '.join(costed)} state an 'action', but a "
                f"{kind} scene spends no actions -- an action cost is only "
                "read by an in-combat challenge, which is a combat scene "
                "that states a complexity")

    # **A phrasing that is just the skill name is refused**, because it is
    # the exact thing measured at 3 of 12 -- and the three failures include
    # the matcher putting an intent with nothing to match onto a skill. An
    # author writing `"what": "athletics"` has written something that looks
    # filled in and performs worse than leaving it empty, which is the
    # shape of mistake worth a refusal rather than a note. #932.
    bare = sorted({t.skill for t in tries
                   if t.what and t.what.strip().lower() == t.skill})
    if bare:
        problems.append(
            f"{where}: {', '.join(bare)} states a phrasing that is just the "
            "skill name. `what` is the words a player would type -- a bare "
            "name matched 3 of 12 declared intents against 12 of 12 for a "
            "written phrasing, and stretched an unrelated intent onto a "
            "skill every run"
        )
    # **All of them or none of them.** A challenge where some skills carry a
    # phrasing and others do not is one the player can only half engage
    # with: the matcher is offered the phrased ones and the rest are
    # unreachable by any intent, silently. That is a cap nobody printed.
    phrased = {t.skill for t in tries if t.what}
    if phrased and phrased != set(primary) | set(secondary):
        missing = sorted((set(primary) | set(secondary)) - phrased)
        problems.append(
            f"{where}: {', '.join(missing)} carry no `what`, while other "
            "skills in the same challenge do. Either all of them are "
            "reachable by a declared intent or none are -- a partly phrased "
            "challenge silently hides the rest from the matcher"
        )

    failures = raw.get("failures", 0)
    if not isinstance(failures, int) or isinstance(failures, bool) or (
            "failures" in raw and failures < 1):
        problems.append(f"{where}: failures must be a positive integer, got "
                        f"{failures!r}")
        failures = 0
    ahead = raw.get("ahead", 0)
    if not isinstance(ahead, int) or isinstance(ahead, bool) or ahead < 0:
        problems.append(f"{where}: ahead must be a positive integer, got "
                        f"{ahead!r}")
        ahead = 0
    if ahead and not rolls:
        problems.append(f"{where}: ahead is only read where a challenge is "
                        "rolled")
    if raw.get("if_wiped") and kind != "combat":
        problems.append(f"{where}: if_wiped is what is read when a fight kills "
                        f"the whole party, and a {kind} scene has no fight")
    if_lost = raw.get("xp_if_lost", False)
    if not isinstance(if_lost, bool):
        problems.append(f"{where}: xp_if_lost must be true or false, got "
                        f"{if_lost!r}")
        if_lost = False
    if (failures or if_lost) and not rolls:
        problems.append(f"{where}: a {kind} scene says how a challenge is "
                        "lost, but only a scene that rolls one loses one")
    attack = raw.get("attack", "")
    if not isinstance(attack, str) or (
            attack and (kind != "skill_challenge" or not raw.get("on_failure"))):
        problems.append(f"{where}: attack is words, on a skill challenge whose "
                        "on_failure is the fight they start")
        attack = ""
    gift = _as_gift(raw.get("gift"), where,
                    primary if kind == "skill_challenge" else (), problems)
    if gift is not None and kind != "skill_challenge":
        problems.append(f"{where}: a gift is for a skill challenge")
    if in_combat and if_lost:
        # Its fight pays, and the challenge inside it pays nothing yet.
        problems.append(f"{where}: xp_if_lost is only read on a standalone "
                        "challenge")

    caps: list[tuple[str, int]] = []
    for skill, most in dict(raw.get("caps") or {}).items():
        name = str(skill).strip().lower()
        if name not in (*primary, *secondary):
            problems.append(
                f"{where}: a cap names {name!r}, which this challenge does "
                "not list")
            continue
        if not isinstance(most, int) or most < 1:
            problems.append(
                f"{where}: the cap on {name!r} must be a positive integer, "
                f"got {most!r}")
            continue
        caps.append((name, most))
    if caps and not rolls:
        problems.append(
            f"{where}: a {kind} scene caps a skill, but only a scene "
            "that rolls a challenge rolls them")
    fails: list[tuple[str, str]] = []
    doomed = raw.get("fails") or {}
    if not isinstance(doomed, dict) or not all(isinstance(t, str) for t in doomed.values()):
        problems.append(f"{where}: fails is a skill and what is told of it, for each")
        doomed = {}
    for skill, told in doomed.items():
        name = str(skill).strip().lower()
        if name not in SKILLS or name in (*primary, *secondary):
            problems.append(f"{where}: fails names {name!r}, which must be a skill "
                            "this challenge does not list")
            continue
        fails.append((name, told.strip()))
    if fails and not rolls:
        problems.append(f"{where}: a {kind} scene says what always fails, but only a "
                        "scene that rolls a challenge reads it")
    # **A stated cap may not make the challenge unwinnable.** The default
    # withholds itself when it would (`Scene.capped`); a module's own
    # figure is trusted over the default, so it needs the same check or
    # the trust is a hole. Only when *every* primary is capped -- one
    # uncapped skill can carry the rest.
    if caps and rolls and primary:
        stated = dict(caps)
        if all(s in stated for s in primary):
            worth = {t.skill: t.counts for t in tries}
            most = ahead + sum(stated[s] * worth.get(s, 1) for s in primary)
            needs = complexity_table().get(complexity, (0, 0, 0))[0]
            if most < needs:
                problems.append(
                    f"{where}: the caps allow {most} success(es) and the "
                    f"challenge wants {needs}, so it could never be won")

    # **`assists`, not `grants`.** The name `grants` is used again 110
    # lines down for the scene's *loot* grants (#935), and the second
    # assignment won: `Scene.secondary_grants` has been receiving a
    # **tuple of items** since that field was added, so the string it
    # claims to hold was never there. `secondary_grants == "success"`
    # could not be true, which is why retiring that reading cost nothing
    # -- it had never once fired. Found by cutting the option and watching
    # a probe return `()` where a word was expected. #984.
    assists = str(raw.get("secondary_grants", "bonus")).strip().lower()
    if assists not in SECONDARY_GRANTS:
        problems.append(
            f"{where}: secondary_grants {assists!r} is not one of "
            f"{', '.join(SECONDARY_GRANTS)}"
        )
        assists = "bonus"
    overlap = set(primary) & set(secondary)
    if overlap:
        problems.append(
            f"{where}: {', '.join(sorted(overlap))} listed as both primary and "
            "secondary -- it would roll at two DCs"
        )

    spans, hurdles = _as_spans(raw, where, kind, index, problems)
    bites, escapes, feeds = _as_moves(raw, where, bool(spans), problems)

    foes = tuple(
        _as_foe(f, where, problems) for f in raw.get("foes", ())
    )
    allies = tuple(
        _as_foe(a, where, problems) for a in raw.get("allies", ())
    )
    here = {f.name for f in foes}
    for f in foes:
        for want in f.quits.when if f.quits else ():
            if missing := [n for n, _ in want.fallen if n not in here]:
                problems.append(
                    f"{where}: quits waits on {', '.join(missing)} falling, "
                    "and no foe here has that name")
        if f.needs and not f.arrives:
            problems.append(
                f"{where}: {f.name or 'a foe'} is here from the start, so "
                "needs has nothing to stop")
        for name, most in f.needs:
            if sum(g.count for g in foes
                   if g.name == name and not g.arrives) < most:
                problems.append(
                    f"{where}: needs {most} {name!r}, and fewer than that "
                    "are here from the start")
        if f.stands and f.stands[0] == OVER:
            if not f.arrives or "gated" not in str(raw.get("room")):
                problems.append(f"{where}: {f.name or 'a foe'} comes {OVER!r}, so it "
                                "comes later and the room is 'gated'")
        elif f.stands and f.arrives:
            problems.append(
                f"{where}: {f.name or 'a foe'} arrives later, so stands does "
                "not place it")
        if f.stands and f.stands[0] == BESIDE:
            by = [g for g in foes if g.name == f.stands[1]]
            if not by or any(
                    g.arrives or (g.stands and g.stands[0] == BESIDE)
                    for g in by):
                problems.append(
                    f"{where}: stands beside {f.stands[1]!r}, who has to be "
                    "another foe here from the start, with a place of its own")
    if any(a.stands for a in allies):
        problems.append(f"{where}: stands is for a foe; an ally's is not built")
    if any(a.needs for a in allies):
        problems.append(f"{where}: needs is for a foe that comes later")
    if any(a.quits for a in allies):
        problems.append(f"{where}: quits is for a foe; an ally's is not built")
    # **An ally is there from the start.** A round was accepted here and
    # ignored: they stood on the board before the first turn. #2017.
    if any(a.arrives for a in allies):
        problems.append(
            f"{where}: an ally is there from the start; one who comes later "
            "is not built")
    if len({a.worth for a in allies}) > 1:
        problems.append(
            f"{where}: some allies take a share of the XP and some do not; "
            "keep one")
    if any(f.per_hero for f in foes):
        problems.append(f"{where}: per_hero is for allies, not foes")
    first = {f.name.lower() for f in foes if not f.arrives and not f.goes_after}
    for f in (*foes, *allies):
        if f.goes_after and (f in allies or f.arrives or f.goes_after.lower() not in first):
            problems.append(
                f"{where}: {f.name} goes after {f.goes_after!r}. Both are foes who are "
                "here from the start, and nobody waits for one who waits")
    for f in (*foes, *allies):
        beasts = [g for g in foes if g.name.lower() == f.rides.lower()
                  and not (g.arrives or g.rides or g.goes_after)]
        if f.rides and (f in allies or f.arrives or f.goes_after
                        or sum(g.count for g in beasts) < f.count):
            problems.append(
                f"{where}: {f.name} rides {f.rides!r}. Both are foes who are here from the "
                "start, with a mount for each rider, and neither waits for others")
    if any(f.apart and (f in allies or f.quits or f.rides) for f in (*foes, *allies)) or (
            foes and all(f.apart for f in foes)):
        problems.append(f"{where}: apart is for a foe who fights some other foe here too, "
                        "on foot and to the end")
    if any(f.opens_doors not in (None, True, False) or (f.opens_doors is not None and f in allies)
           for f in (*foes, *allies)):
        problems.append(f"{where}: opens_doors is true or false, for a foe")
    if any(f.joins and (f.joins not in JOINS or f.arrives or f in allies or not raw.get("map"))
           for f in (*foes, *allies)):
        problems.append(f"{where}: joins is {' or '.join(JOINS)}, for a foe who is on "
                        "the scene's map from the start")
    if any(f.spot and (f in allies or not raw.get("map")) for f in (*foes, *allies)):
        problems.append(f"{where}: spot is a letter of the scene's map, for a foe")
    here = {f.name.lower() for f in foes if not f.arrives}
    for f in foes:
        if f.when and f.when[0] == "acted" and str(f.when[1]).lower() not in here:
            problems.append(f"{where}: {f.name} comes when {f.when[1]!r} have acted, "
                            "and no foe of that name is here from the start")
    if any(f.lived for f in foes):
        problems.append(f"{where}: lived is for allies, not foes")
    if any(f.comes_if or f.unless or f.surges for f in foes):
        problems.append(f"{where}: comes_if, unless and surges are for allies, not foes")
    if foes and all(f.when for f in foes):
        problems.append(
            f"{where}: every foe waits on `when`, so the fight never starts")
    armed = tuple(_as_trap(t, where, problems) for t in raw.get("traps", ()))
    wishes = {(t.name.casefold(), t.awake, t.spares_foes) for t in armed}
    if len(wishes) > len({name for name, *_ in wishes}):
        problems.append(f"{where}: one trap is listed twice, awake or sparing the foes "
                        "in one line and not in the other")
    if armed and kind != "combat":
        problems.append(
            f"{where}: a {kind} scene lists traps, but only a combat scene "
            "has a board to put one on")
    room = _as_room(raw.get("room"), where, problems)
    solid = _as_solid(raw.get("solid"), where, problems)
    if solid and kind != "combat":
        problems.append(
            f"{where}: a {kind} scene lists solid things, but only a combat "
            "scene has a board to stand them on")
    plan = read_map(raw["map"], where, [
        # A rider needs no square: it is on its mount's.
        (f.name, f.count, f.at <= 1 and f.when is None and not f.rides, f.spot)
        for f in foes],
        DIFFICULT_LABELS.__contains__, problems,
        [(t.name, t.count) for t in armed],
        [a.name for a in allies]) if raw.get("map") else None
    for f in foes:
        if f.when and f.when[0] == "reached" and (not raw.get("map") or (plan and not set(
                plan.at(str(f.when[1]))) - plan.shut)):
            problems.append(f"{where}: {f.name} comes when somebody has reached {f.when[1]!r}, "
                            "and the map has no such letter to walk on")
    if raw.get("map"):
        if kind != "combat":
            problems.append(f"{where}: a {kind} scene has a map, and only a "
                            "combat scene builds a board")
        # These are put down by our own words for a room, not by square. Until
        # they can be drawn too, a map with one would lie about where it is.
        if extra := [k for k in ("room", "solid", "features") if raw.get(k)]:
            problems.append(f"{where}: {', '.join(extra)} can't go on a map yet")
        if any(f.stands for f in foes):
            problems.append(f"{where}: with a map, the letters say who stands "
                            "where, not 'stands'")
    if room and kind != "combat":
        problems.append(
            f"{where}: a {kind} scene states a room, but only a combat "
            "scene builds a board")
    if allies and kind != "combat":
        problems.append(
            f"{where}: a {kind} scene lists allies, but only a combat scene "
            "fields anybody")
    npcs = tuple(
        n for n in (_as_npc(x, where, problems) for x in raw.get("npcs", ()))
        if n is not None
    )
    sets, to_tell = str(raw.get("sets", "")), ()
    if npcs and kind in ("roleplay", "rest"):
        sets, later = sight.told_later(sets, [n.name for n in npcs])
        notes = {who: [sight.as_note(x, who) for x in lines]
                 for who, lines in later.items()}
        npcs = tuple(replace(n, knows=(*notes.get(n.name, ()), *n.knows)) for n in npcs)
        to_tell = (*((who, x) for who, lines in later.items() for x in lines),
                   *((str(who), str(x)) for who, x in raw.get("to_tell", ())
                     if who in {n.name for n in npcs}))
    affordances = tuple(
        a for a in
        (_as_affordance(x, where, problems) for x in raw.get("affordances", ()))
        if a is not None
    )
    lore = tuple(
        x for x in (_as_lore(y, where, problems) for y in raw.get("lore", ()))
        if x is not None
    )
    seen_ids = [a.id for a in affordances]
    for aid in sorted({a for a in seen_ids if seen_ids.count(a) > 1}):
        same = [a for a in affordances if a.id == aid]
        # Two ways to do one thing, by how a quest went, are never both on
        # offer. #2069.
        if len(same) == 2 and any(
                a.if_done and a.if_done == b.unless_done
                for a, b in (same, same[::-1])):
            continue
        problems.append(f"{where}: two affordances share the id {aid!r}")
    # -- the vignette block, #976 ------------------------------------------
    vignette: Vignette | None = None
    raw_vig = raw.get("vignette")
    if isinstance(raw_vig, dict):
        vig_kind = str(raw_vig.get("kind", "interaction")).strip().lower()
        if vig_kind not in VIGNETTE_TYPES:
            problems.append(
                f"{where}: vignette kind {vig_kind!r} is not one of the"
                f" printed five: {', '.join(VIGNETTE_TYPES)}")
        elif vig_kind not in VIGNETTE_BUILT:
            # **Refused rather than accepted inert.** Each of the four turns
            # on telling a player *whom they portray*, and nothing here binds
            # a slot to anybody but the character in it -- so a module could
            # declare one of the four, get an ordinary conversation, and
            # nothing would say the type had been ignored.
            problems.append(
                f"{where}: vignette kind {vig_kind!r} is printed but not"
                f" built -- it needs a slot bound to somebody other than the"
                f" character in it, which nothing here does. Built:"
                f" {', '.join(VIGNETTE_BUILT)}. #976")
        conflict = str(raw_vig.get("conflict", "")).strip()
        if not conflict:
            problems.append(
                f"{where}: a vignette needs a 'conflict' -- the page frames"
                f" the whole scene on it")
        sides: list[Side] = []
        raw_sides = raw_vig.get("sides") or ()
        if not isinstance(raw_sides, list):
            problems.append(f"{where}: vignette 'sides' must be a list")
            raw_sides = ()
        for i, raw_side in enumerate(raw_sides):
            if not isinstance(raw_side, dict):
                problems.append(
                    f"{where}: vignette side {i + 1} must be an object")
                continue
            side_name = str(raw_side.get("name", "")).strip()
            goal = str(raw_side.get("goal", "")).strip()
            if not goal:
                problems.append(
                    f"{where}: vignette side {side_name or i + 1} has no"
                    f" 'goal'; the page says to establish the goal each side"
                    f" pursues, and the outcome is read off whether it was"
                    f" reached")
            slots = tuple(
                int(s) for s in (raw_side.get("slots") or ())
                if isinstance(s, int) or str(s).lstrip("-").isdigit()
            )
            wins = tuple(
                str(w).strip() for w in (raw_side.get("wins") or ())
                if str(w).strip()
            )
            for won in wins:
                if not any(a.id == won for a in affordances):
                    problems.append(
                        f"{where}: vignette side {side_name or i + 1} names"
                        f" {won!r} as its win, and no affordance has that id")
            sides.append(Side(name=side_name or f"side {i + 1}", goal=goal,
                              slots=slots, wins=wins))
        # **Exactly two, because "both sides" is the phrase the printed
        # conclusion is written in.** One side is not a conflict; three make
        # compromise ("allowing both sides to achieve their goals") and
        # capitulation ("one side capitulates to the other") undefined.
        if len(sides) != 2:
            problems.append(
                f"{where}: a vignette needs exactly two sides, got"
                f" {len(sides)} -- the printed conclusion is stated as"
                f" 'both sides' and 'one side capitulates to the other'")
        twice = sorted({
            s for side in sides for s in side.slots
            if sum(s in other.slots for other in sides) > 1
        })
        if twice:
            problems.append(
                f"{where}: slot(s) {', '.join(str(s) for s in twice)} are on"
                f" both sides of the vignette's conflict")
        vignette = Vignette(conflict=conflict, sides=tuple(sides),
                            kind=vig_kind)
    elif raw_vig is not None:
        problems.append(f"{where}: 'vignette' must be an object, not a list")
    if kind == "vignette" and vignette is None:
        problems.append(f"{where}: a vignette scene needs a 'vignette' block")

    if "none" in seen_ids:
        # The matcher's enum carries "none" for "this just happens", so an
        # affordance called that would be unreachable *and* would silently
        # swallow every intent the model meant to leave alone.
        problems.append(
            f"{where}: an affordance may not be called 'none' -- the matcher "
            "uses that word for an intent that needs no roll"
        )
    # **An `unseen` naming nothing leaves the person out of the scene for
    # good**, silently -- the worst shape of bug this file can emit, since
    # the scene plays and the character simply never appears.
    for row in lore:
        if row.after and row.after not in seen_ids:
            problems.append(
                f"{where}: lore {row.fact[:40]!r} waits on {row.after!r}, "
                "which is not an affordance here"
            )
    for person in npcs:
        if person.unseen and person.unseen not in seen_ids:
            problems.append(
                f"{where}: npc {person.name!r} is unseen until "
                f"{person.unseen!r}, which is not an affordance here"
            )
        if person.arrives and not person.lived:
            problems.append(f"{where}: npc {person.name!r} has 'arrives' and no 'lived', "
                            "so it is always read and belongs in 'sets'")
    details = tuple(
        str(d).strip() for d in raw.get("details", ()) or () if str(d).strip()
    )
    beats = raw.get("max_beats", MAX_BEATS)
    if not isinstance(beats, int) or beats < 1:
        problems.append(f"{where}: max_beats must be a positive integer")
        beats = MAX_BEATS
    exposure = tuple(
        str(w).strip().lower() for w in raw.get("exposure", ()) or ()
        if str(w).strip()
    )
    for word in exposure:
        if word not in DANGERS:
            problems.append(
                f"{where}: exposure {word!r} is not one of "
                f"{', '.join(sorted(DANGERS))}"
            )
    hours = raw.get("hours", 0)
    if not isinstance(hours, int) or isinstance(hours, bool) or hours < 0:
        problems.append(
            f"{where}: hours is {hours!r}; it is how long the scene takes "
            "and must be a non-negative integer"
        )
        hours = 0
    without = tuple(
        str(w).strip().lower() for w in raw.get("without", ()) or ()
        if str(w).strip()
    )
    for word in without:
        if word in ("air", "breath", "oxygen"):
            # **Named rather than lumped in with the typo case**, because a
            # module asking for air is asking a sound question of the wrong
            # component: three minutes is rounds, and the in-fight rule is
            # `engine.suffocation` (`#1115`). A bare "not one of food,
            # water" would read as a spelling mistake.
            problems.append(
                f"{where}: without {word!r} -- going without air is three "
                "MINUTES and is the in-fight rule (engine.suffocation), "
                "not a scene clock. A scene cannot charge it."
            )
        elif word not in DEPRIVATIONS:
            problems.append(
                f"{where}: without {word!r} is not one of "
                f"{', '.join(sorted(DEPRIVATIONS))}"
            )
    if exposure and not hours:
        problems.append(
            f"{where}: states exposure {list(exposure)} and no hours, so no "
            "Endurance check would ever fall due -- say how long it takes"
        )
    if without and not hours:
        problems.append(
            f"{where}: states without {list(without)} and no hours, so the "
            "rule of three's clock would never advance -- say how long it "
            "takes"
        )
    cost = tuple(
        c for c in (
            _as_cost(r, f"{where} cost {i + 1}", problems)
            for i, r in enumerate(raw.get("cost", ()) or ())
        ) if c is not None
    )
    learns = tuple(
        c for c in (
            _as_learned(r, f"{where} learns {i + 1}", problems)
            for i, r in enumerate(raw.get("learns", ()) or ())
        ) if c is not None
    )
    if not raw.get("complexity") and (learns or any(c.tiered for c in cost)):
        problems.append(f"{where}: counts successes and is not a challenge, so "
                        "there are none to count")
    # **Terrain powers this room holds.** `#1107`. Validated here rather
    # than at fielding time for the reason every other scene list is: a
    # module that names a row nobody can use should hear about it from
    # `--validate`, which is the one command a converter runs before
    # anything is built.
    features: list[Feature] = []
    for i, item in enumerate(raw.get("features", ()) or ()):
        at = f"{where} feature {i + 1}"
        if not isinstance(item, dict):
            problems.append(f"{at}: a feature is an object with a 'ref'")
            continue
        ref = str(item.get("ref", "")).strip()
        if not ref:
            problems.append(f"{at}: names no 'ref'")
            continue
        spot = str(item.get("position", "centre")).strip().lower() or "centre"
        if spot not in POSITIONS:
            problems.append(
                f"{at}: position {spot!r} is not one of"
                f" {', '.join(POSITIONS)}")
            continue
        uses = item.get("uses", 0)
        if not isinstance(uses, int) or isinstance(uses, bool) or uses < 0:
            problems.append(
                f"{at}: uses is {uses!r}; it is how many times the feature"
                " may be used and 0 means no limit, as the printed"
                " `At-Will Terrain` has it")
            continue
        reach = item.get("reach", 1)
        if not isinstance(reach, int) or isinstance(reach, bool) or reach < 1:
            problems.append(
                f"{at}: reach is {reach!r}; it is how near a creature has"
                " to stand and 1 is adjacent")
            continue
        features.append(Feature(ref=ref, position=spot, uses=uses,
                                reach=reach))
    # **Obstacles this fight holds.** `#1837`. Validated here for the
    # same reason as the terrain powers above: `--validate` is the one
    # command a converter runs, so it is where a bad check should surface.
    obstacles: list[Obstacle] = []
    # On a map, a place may be the letter of some ground, bars or a door. #2297.
    drawn = raw.get("map") if isinstance(raw.get("map"), dict) else {}
    letters = [k for k, said in (drawn.get("key") or {}).items()
               if isinstance(said, dict) and "is" in said]
    for i, item in enumerate(raw.get("obstacles", ()) or ()):
        at = f"{where} obstacle {i + 1}"
        if not isinstance(item, dict):
            problems.append(
                f"{at}: an obstacle is an object with 'what', 'skill' and "
                f"'action'")
            continue
        what = str(item.get("what", "")).strip()
        if not what:
            problems.append(
                f"{at}: says no 'what'. It is the page's own words for the "
                f"thing -- printed when the check is offered, so two locks "
                f"in one room can be told apart")
            continue
        skill = str(item.get("skill", "")).strip().lower()
        stops = item.get("stops", False)
        if not isinstance(stops, bool):
            problems.append(f"{at}: stops is true or false")
            continue
        if stops and all(f.arrives is False for f in foes):
            problems.append(f"{at}: stops arrivals, and nobody arrives here")
            continue
        ends = item.get("ends", "")
        if not isinstance(ends, str):
            problems.append(f"{at}: ends is what the players are told when it "
                            "ends the fight")
            continue
        if not skill and "dc" in item:
            problems.append(f"{at}: a dc needs the skill it is for")
            continue
        throws = None
        if "throws" in item:
            throws = read_thrown(item["throws"], at, problems)
            if throws is None:
                continue
            if stops or ends:
                problems.append(f"{at}: throws, so it does not stop or end "
                                "anything: that is another obstacle")
                continue
        once = item.get("once", False)
        if not isinstance(once, bool) or (once and throws is None):
            problems.append(f"{at}: once is true or false, on one that 'throws'")
            continue
        breaks = item.get("breaks", "")
        if not isinstance(breaks, str) or (breaks and (stops or ends or throws)):
            problems.append(f"{at}: breaks is what the players are told when it "
                            "puts an end to the rite, and it does nothing else")
            continue
        opens = item.get("opens", "")
        if not isinstance(opens, str) or (
                opens and (stops or ends or throws or breaks)):
            problems.append(f"{at}: opens is what the players are told when the "
                            "bars are out of the way, and it does nothing else")
            continue
        calls = item.get("calls") or {}
        if (not isinstance(calls, dict) or (calls and set(calls) != {"who", "says"})
                or not all(isinstance(x, str) and x.strip() for x in calls.values())
                or (calls and (stops or ends or throws or breaks or opens))):
            problems.append(f"{at}: calls is an ally here ('who') and what the players "
                            "are told as they come ('says'), and it does nothing else")
            continue
        weakens = None
        if "weakens" in item:
            weakens = read_weakens(item["weakens"], at, [f.name for f in foes], problems)
            if weakens is None:
                continue
            if stops or ends or throws or breaks or opens or calls:
                problems.append(f"{at}: weakens a foe, and does nothing else")
                continue
        if skill not in SKILLS and skill not in PLAIN and not (
                (stops or ends or throws or breaks or opens or calls or weakens)
                and not skill):
            problems.append(
                f"{at}: {skill!r} is not a skill. Known: "
                f"{', '.join([*sorted(SKILLS), *PLAIN])}")
            continue
        obstacle_dc = item.get("dc", 0)
        if (not isinstance(obstacle_dc, int) or isinstance(obstacle_dc, bool)
                or obstacle_dc < 0):
            problems.append(
                f"{at}: dc is {obstacle_dc!r}; it is the printed DC and 0 "
                f"means the page stated none, so `dc.py` answers for the "
                f"scene's level instead")
            continue
        costs = str(item.get("action", "")).strip().lower()
        if costs not in IN_COMBAT_ACTIONS:
            # **Required, not defaulted.** The same call `#922` made for an
            # in-combat challenge's skills: a check with no cost is a free
            # roll in a fight, and defaulting to `standard` is a number
            # nobody printed.
            problems.append(
                f"{at}: action is {costs!r} and every obstacle check needs "
                f"one of {', '.join(IN_COMBAT_ACTIONS)} -- a check that "
                f"costs nothing is a free roll in the middle of a fight")
            continue
        needs = item.get("needs", 1)
        if not isinstance(needs, int) or isinstance(needs, bool) or needs < 1:
            problems.append(
                f"{at}: needs is {needs!r}; it is how many CONSECUTIVE "
                f"successes the thing takes and 1 is the ordinary case")
            continue
        spot = str(item.get("position", "")).strip()
        spot = spot if spot in letters else spot.lower()
        if spot and spot not in (*POSITIONS, *letters):
            problems.append(
                f"{at}: position is {spot!r}, which is not one of "
                f"{', '.join(POSITIONS)}, nor a letter of ground on the scene's "
                f"map -- or leave it out and the thing "
                f"is a feature of the scene that anyone can work on")
            continue
        near = item.get("reach", 1)
        if not isinstance(near, int) or isinstance(near, bool) or near < 0:
            problems.append(
                f"{at}: reach is {near!r}; it is how many squares away a "
                f"character may stand, and 0 means standing IN it")
            continue
        # **A reach with no position is never read**, so it is refused
        # rather than carried: `_obstacle_try` consults it only once a
        # position has resolved to squares. That is the drawable-and-inert
        # fault -- an author writes a field and believes it fires. #1842.
        if "reach" in item and not spot:
            problems.append(
                f"{at}: names a reach of {near} and no position. Reach is "
                f"how near to the POSITION a character stands, so without "
                f"one it is never read")
            continue
        obstacles.append(Obstacle(what=what, skill=skill, dc=obstacle_dc,
                                  action=costs, needs=needs,
                                  position=spot, reach=near, stops=stops,
                                  ends=ends.strip(),
                                  throws=throws, once=once,
                                  breaks=breaks.strip(), opens=opens.strip(),
                                  calls=calls.get("who", "").strip(),
                                  says=calls.get("says", "").strip(),
                                  weakens=weakens,
                                  comes_if=str(item.get("comes_if", "")).strip()))
    if obstacles and kind != "combat":
        # Belt and braces beside the `unused` table below, which catches the
        # field by name. This catches it having been *parsed*, so the two
        # cannot disagree about which kinds may carry one.
        problems.append(
            f"{where}: obstacles are a fight's, and this is a {kind!r} "
            f"scene -- nothing outside a fight spends the action they cost")

    notices = tuple(
        n for n in (
            _as_notice(r, f"{where} notice {i + 1}", problems)
            for i, r in enumerate(raw.get("notices", ()) or ())
        ) if n is not None
    )

    finds = tuple(
        f for f in (
            _as_found(r, f"{where} find {i + 1}", problems)
            for i, r in enumerate(raw.get("finds", ()) or ())
        ) if f is not None
    )
    if finds and kind not in ("combat", "skill_challenge"):
        problems.append(
            f"{where}: 'finds' are told when a fight or a challenge is over, "
            f"and this is a {kind!r} scene -- something found by looking is an "
            "affordance here")

    place = str(raw.get("place", "")).strip()

    readiness = str(raw.get("readiness", "ready")).strip().lower() or "ready"
    if readiness not in READINESS:
        problems.append(
            f"{where}: readiness {readiness!r} is not one of "
            f"{', '.join(READINESS)}"
        )
        readiness = "ready"
    ambush = _as_ambush(raw.get("ambush"), where, problems)
    night_costs = raw.get("night_costs", 0)
    if not isinstance(night_costs, int) or isinstance(night_costs, bool) \
            or night_costs < 0:
        problems.append(f"{where}: night_costs is how many healing surges")
        night_costs = 0
    elif night_costs and not raw.get("no_night"):
        problems.append(f"{where}: night_costs needs no_night, which warns them")
    dangers = tuple(
        d for i, r in enumerate(raw.get("dangers", ()) or ())
        if (d := read_danger(r, f"{where} danger {i + 1}", problems,
                              plan.harms if plan else ())))
    rite = read_rite(raw["rite"], where, tuple(f.name for f in foes), problems
                     ) if raw.get("rite") else None
    aid = read_aid(raw["aid"], where, problems) if raw.get("aid") else None
    quake = read_quake(raw["quake"], where, problems) if raw.get("quake") else None
    shop = read_shop(raw["shop"], where, problems) if raw.get("shop") else None
    if shop and kind not in ("roleplay", "rest"):
        problems.append(f"{where}: a shop goes on a roleplay or a rest scene, "
                        f"not a {kind}")
    leaving = read_leaving(raw["leaving"], where, problems) if "leaving" in raw else None
    beaten = read_beaten(raw["beaten"], where, problems) if "beaten" in raw else None
    if beaten and kind != "combat":
        problems.append(f"{where}: 'beaten' goes on a fight, not a {kind}")
    if leaving and kind != "combat":
        problems.append(f"{where}: 'leaving' goes on a fight, not a {kind}")
    healer = read_healer(raw["healer"], where, problems) if raw.get("healer") else None
    if healer and kind not in ("roleplay", "rest"):
        problems.append(f"{where}: a healer goes on a roleplay or a rest scene, "
                        f"not a {kind}")
    sway = read_sway(raw["sway"], where, tuple(f.name for f in foes),
                     tuple(a.name for a in allies), SKILLS.__contains__, problems
                     ) if raw.get("sway") else None
    bars = read_bars(raw["bars"], where, tuple(f.name for f in foes), problems
                     ) if raw.get("bars") else None
    if plan and {d.position for d in dangers if not d.follows} - {EVERYWHERE} != {
            *plan.harms}:
        problems.append(f"{where}: on a map a danger's 'position' is a letter that is "
                        f"'danger', or {EVERYWHERE!r}, and each such letter has one")
    if plan and any(not d.beside for d in dangers for k, g in plan.ground
                    if k == d.position and g.kind == "solid"):
        problems.append(f"{where}: a danger that is solid needs 'beside', how far it reaches")
    if plan and bool(raw.get("bars")) != bool(plan.gate):
        problems.append(f"{where}: 'bars', and a letter on the map that is bars, come "
                        "together")
    elif not raw.get("map") and bool(raw.get("bars")) != (
            room is not None and room[2] == "gated"):
        problems.append(f"{where}: 'bars' and a 'gated' room come together")
    if plan and (any(o.position in POSITIONS for o in obstacles)
                 or (raw.get("objective") or {}).get("position")):
        problems.append(f"{where}: a 'position' word can't go on a map yet")
    for o in obstacles:
        if o.calls and [a.name for a in allies].count(o.calls) != 1:
            problems.append(f"{where}: {o.what!r} calls {o.calls!r}, and that has to be "
                            "one line of allies here")
    for f in (*foes, *allies):
        if f.spared and (f in allies or f.quits is None):
            problems.append(f"{where}: {f.name!r} is spared, which is for foes who "
                            "can give up or get away ('quits')")
    if any(o.opens for o in obstacles) and bars is None:
        problems.append(f"{where}: an obstacle opens the 'bars', and there are none")
    if bars is not None and not bars.hp and not any(o.opens for o in obstacles):
        problems.append(f"{where}: bars with no numbers can't be broken, so an obstacle "
                        "has to open them ('opens')")
    if any(o.breaks for o in obstacles) and rite is None:
        problems.append(f"{where}: an obstacle breaks a 'rite', and there is none")
    if len({d.name for d in dangers}) < len(dangers):
        problems.append(f"{where}: two dangers share a name; use 'count'")
    for d in dangers:
        if d.follows and d.follows not in {f.name.lower() for f in foes}:
            problems.append(f"{where}: {d.name} follows {d.follows!r}, and no "
                            "foe here is called that")
        if (d.runs or d.once_each) and d.runs not in ({"", *(k for k, _ in plan.ground)}
                                                      if plan else ()):
            problems.append(f"{where}: {d.name}: 'runs' is a letter on the page's map, and "
                            "'once_each' needs that map too")
        if d.opens == "quake" and quake is None:
            problems.append(f"{where}: {d.name} opens after a 'quake', and there is none")
        if d.quenched and not in_combat:
            problems.append(f"{where}: {d.name} goes out when this fight's own "
                            "challenge is won, and it has none")
    if ambush and readiness in CAUGHT:
        problems.append(f"{where}: the opposition is {readiness} and in "
                        "ambush. Only one side can be caught out")
    sneak = raw.get("sneak", False)
    if not isinstance(sneak, bool) or (sneak and (
            kind != "combat" or ambush or readiness in CAUGHT)):
        problems.append(
            f"{where}: sneak is true or false, for a fight where nobody is "
            "caught out already")
    objective = _as_objective(raw.get("objective"), where, problems)
    grants = tuple(
        g for g in (
            _as_grant(r, f"{where} grant {i + 1}", problems)
            for i, r in enumerate(raw.get("grants", ()) or ())
        ) if g is not None
    )
    haul = _as_haul(raw.get("treasure"), where, problems)
    if kind == "combat" and not foes:
        problems.append(f"{where}: a combat scene needs at least one foe line")

    # **A field the kind does not use is an authoring mistake, not a default.**
    # A rest scene carrying a foe list plays as a rest and silently drops the
    # fight; a roleplay scene carrying a complexity never counts a success.
    # Both read exactly like a scene that works, which is why they are refused.
    unused = {
        "roleplay": ("foes", "terrain", "complexity", "primary", "secondary",
                     "objective", "readiness", "features", "obstacles", "notices",
                     "ambush", "dangers", "rite", "bars", "sway",
                     "aid", "quake"),
        # `details` belongs to the kinds that run beats to spend them, which
        # is roleplay **and rest** since #937 -- not roleplay alone, as this
        # comment said while a rest scene had no beats to run.
        # **`lore` too.** A challenge reads `primary`/`secondary` and
        # nothing walks its lore rows: only `_roleplay` does, and a
        # challenge never reaches it. `#1793`.
        "skill_challenge": ("foes", "terrain", "affordances", "objective",
                            "readiness", "details", "features", "obstacles", "lore",
                            "notices", "ambush", "dangers", "rite", "bars", "sway",
                     "aid", "quake"),
        # **`complexity`, `primary` and `secondary` are no longer refused
        # here, and that is `#922`.** A combat scene carrying them is
        # DMG2's in-combat challenge: *"When a skill challenge occurs in a
        # combat setting, it effectively replaces one or more monsters in
        # the encounter."* The bounds that make it a different thing from a
        # standalone challenge -- complexity 1-2, an action cost per check
        # -- are checked above rather than by refusing the fields outright.
        #
        # `affordances`, `details` and `lore` stay refused: a fight runs
        # no beat loop, so all three would be written and never read.
        #
        # **`lore` was accepted and inert until `#1793`**, and it was not
        # theoretical: a converter wrote two `lore` rows on an encounter
        # to carry a printed `Thievery DC 15` lock and a printed
        # `Athletics DC 20` climb, `--validate` accepted them, and
        # `converted.py` then reported the scene as **covered** because
        # the rows existed. Two printed checks converted into nothing and
        # an instrument called it fine. Verified before refusing: every
        # read of `scene.lore` is inside `_roleplay` or the beat loop it
        # drives, which `roleplay`, `vignette` and `rest` reach and a
        # fight does not.
        "combat": ("affordances", "details", "lore"),
        # **A rest scene may carry a conversation.** `npcs`, `affordances`,
        # `lore` and `details` were refused here because nothing ran the
        # beat loop on a rest scene, which is the half of #937 that kept it
        # open: there was nowhere to put *"you make camp and the rain
        # finally stops"*. The fight fields stay refused -- a rest scene
        # with a foe list still plays as a rest and silently drops the
        # fight, which is what this whole check is about.
        "rest": ("foes", "terrain", "complexity", "primary", "secondary",
                 "objective", "readiness", "features", "obstacles", "notices",
                 "ambush", "dangers", "rite", "bars", "sway",
                     "aid", "quake"),
        # **A puzzle tests the player, not the character**, which is the
        # printed design constraint and decides this list: no foes, no
        # objective, no complexity, and none of the beat-loop fields. The
        # one check it does roll is the "get a clue" hint, which lives in
        # the `puzzle` block rather than in `primary`/`secondary` -- those
        # are a skill challenge's tally and a puzzle has no tally. #960.
        "puzzle": ("foes", "terrain", "complexity", "primary", "secondary",
                   "objective", "readiness", "affordances", "npcs", "lore",
                   "details", "features", "obstacles", "notices", "ambush", "dangers",
                   "rite", "bars", "sway",
                     "aid", "quake"),
        # **A vignette keeps every beat-loop field and loses every fight
        # field.** It is a conversation with stakes, so `affordances`,
        # `npcs`, `lore` and `details` all do their usual work -- an
        # affordance is how a side's goal is *reached*, which is what
        # `Side.wins` names. What it must not carry is a tally
        # (`primary`/`secondary`/`complexity`): the printed resolution is
        # *"dialogue alone, without resorting to skill checks"*, so a
        # challenge's success count would be a second mechanism deciding
        # the same scene.
        "vignette": ("foes", "terrain", "complexity", "primary",
                     "secondary", "objective", "readiness", "features",
                     "obstacles", "notices", "ambush", "dangers", "rite", "bars", "sway",
                     "aid", "quake"),
    }[kind]
    # **And `puzzle` belongs to the one kind that runs one.** A block on any
    # other scene is written and never read, which is the fault the whole
    # `unused` check is about -- it is listed here rather than in the table
    # above because the table is keyed the other way round.
    if kind != "puzzle" and raw.get("puzzle"):
        problems.append(
            f"{where}: a {kind} scene must not carry 'puzzle' --"
            f" only a puzzle scene runs one")
    if kind != "vignette" and raw.get("vignette"):
        problems.append(
            f"{where}: a {kind} scene must not carry 'vignette' --"
            f" only a vignette scene runs one")
    for name in unused:
        if raw.get(name):
            problems.append(f"{where}: a {kind} scene must not carry {name!r}")

    return Scene(
        id=scene_id, kind=kind,
        name=str(raw.get("name", "")).strip(),
        brief=str(raw.get("brief", "")),
        sets=sets, to_tell=to_tell,
        chapter=str(raw.get("chapter", "")).strip(),
        pages=str(raw.get("_pages", "") or ""),
        exits=tuple(str(e).strip() for e in raw.get("exits", ()) if str(e).strip()),
        doors=read_doors(raw.get("doors"), f"scene {scene_id!r}", problems),
        grants=grants,
        treasure=haul,
        exposure=exposure,
        without=without,
        hours=hours,
        pressed=bool(raw.get("pressed", False)),
        cost=cost,
        failures=failures,
        ahead=ahead,
        xp_if_lost=if_lost,
        attack=attack.strip(),
        gift=gift,
        learns=learns,
        features=tuple(features),
        dangers=dangers,
        rite=rite, bars=bars, sway=sway, aid=aid, quake=quake, shop=shop, healer=healer,
        leaving=leaving,
        beaten=beaten,
        place=place,
        obstacles=tuple(obstacles),
        notices=notices,
        finds=finds,
        ambush=ambush,
        sneak=sneak is True,
        npcs=npcs,
        affordances=affordances,
        details=details,
        lore=lore,
        max_beats=beats,
        difficulty=difficulty,
        xp=int(raw.get("xp", 0) or 0),
        terrain=terrain,
        going=going,
        foes=foes,
        traps=armed,
        allies=allies,
        room=room,
        map=plan,
        solid=solid,
        tactics=str(raw.get("tactics", "")),
        readiness=readiness,
        objective=objective,
        complexity=complexity,
        level=int(raw.get("level", 0) or 0),
        spans=spans, hurdles=hurdles, steps=bites, escapes=escapes, feeds=feeds,
        surprises=raw.get("surprises"),
        primary=primary,
        secondary=secondary,
        tries=tries,
        puzzle=puzzle,
        vignette=vignette,
        caps=tuple(caps),
        fails=tuple(fails),
        secondary_grants=assists,
        on_success=str(raw.get("on_success", "")).strip(),
        on_failure=str(raw.get("on_failure", "")).strip(),
        extended=bool(raw.get("extended", False)),
        no_rest=str(raw.get("no_rest", "")).strip(),
        no_night=str(raw.get("no_night", "")).strip(),
        night_costs=night_costs,
        night_after=tuple(str(x).strip() for x in raw.get("night_after", ())),
        warned=_as_warned(raw.get("warned"), where, problems),
        asleep=str(raw.get("asleep", "")).strip(),
        if_wiped=str(raw.get("if_wiped", "")).strip(),
        read_if=tuple(r for r in (_as_read_if(x, where, problems)
                                  for x in raw.get("read_if", ()) or ()) if r),
    )


def parse(raw: dict, path: Path) -> Module:
    """A `Module` from already-decoded JSON. Raises `ModuleError`."""
    problems: list[str] = []
    module_id = str(raw.get("id", "")).strip()
    if not module_id:
        problems.append("the module needs an id")

    cast_list = tuple(
        c for c in (
            _as_person(r, f"cast entry {i + 1}", problems)
            for i, r in enumerate(raw.get("cast", ()) or ())
        ) if c is not None
    )
    cast = {c.name: c for c in cast_list}
    if len(cast) != len(cast_list):
        problems.append(
            "the cast names somebody twice, so a scene naming them could "
            "inherit either entry"
        )

    scenes: dict[str, Scene] = {}
    order: list[str] = []
    for i, raw_scene in enumerate(raw.get("scenes", ())):
        scene = _as_scene(raw_scene, i, problems)
        if scene is None:
            continue
        if scene.npcs:
            scene = replace(
                scene, npcs=_agree(scene.id, scene.npcs, cast, problems))
        if scene.id in scenes:
            problems.append(f"scene {scene.id!r}: declared twice")
            continue
        scenes[scene.id] = scene
        order.append(scene.id)

    if not scenes:
        problems.append("the module has no scenes")

    start = str(raw.get("start", "")).strip() or (order[0] if order else "")
    if start and start not in scenes:
        problems.append(f"start {start!r} is not a scene in this module")

    # **Every edge resolves, and that is checked here rather than at play
    # time.** A dangling exit is a campaign that stops dead three hours in,
    # which is the worst possible moment to discover a typo.
    # **A place may not be another scene's id.** `cleared` and the `once`
    # lore key are both `Scene.where`, so a place colliding with a scene id
    # would silently share that scene's memory -- `#1814`'s bug arriving
    # from the other direction.
    for scene in scenes.values():
        if scene.place and scene.place != scene.id and scene.place in scenes:
            problems.append(
                f"scene {scene.id!r}: place {scene.place!r} is another "
                f"scene's id, so the two would share what was killed there "
                f"and which lore was rolled. Name a place that is not a "
                f"scene")

    choices = {a.id for s in scenes.values() for a in s.affordances}
    for scene in scenes.values():
        for named, _n in scene.feeds:
            if named not in choices:
                problems.append(f"scene {scene.id!r}: feeds on {named!r}, which is no choice "
                                "in this module")
        for to in scene.spans:
            if to not in scenes or to == scene.id:
                problems.append(f"scene {scene.id!r}: spans {to!r}, which is not another "
                                "scene of this module")
        if scene.attack and (to := scenes.get(scene.on_failure)) and to.kind != "combat":
            problems.append(f"scene {scene.id!r}: attack starts the fight that "
                            f"on_failure names, and {to.id!r} is not a fight")
        edges = [*scene.exits, scene.on_success, scene.on_failure]
        edges += [a.leads_to for a in scene.affordances]
        edges += [s for d in scene.doors for s in (d.to, *d.needs)]
        for item in scene.finds:
            if item.opens and item.opens not in {d.to for d in scene.doors}:
                problems.append(f"scene {scene.id!r}: finding {item.about!r} "
                                f"opens {item.opens!r}, and no door here goes there")
            elif item.opens in scenes and not scenes[item.opens].exits:
                problems.append(f"scene {scene.id!r}: {item.opens!r} ends the "
                                "adventure, so it cannot be behind a secret door")
        for exit_id in edges:
            if exit_id and exit_id not in scenes:
                problems.append(f"scene {scene.id!r}: exit {exit_id!r} is not a scene")

    flags = {
        str(k): int(v) for k, v in (raw.get("flags") or {}).items()
        if isinstance(v, int)
    }

    # The same typo as a timeline's `unless`, from both ends: a flag nobody
    # declared is one nothing can wait for. #1947.
    for scene in scenes.values():
        for a in scene.affordances:
            if a.flag and a.flag not in flags:
                problems.append(
                    f"scene {scene.id!r}: {a.id!r} puts up flag {a.flag!r}, "
                    "which 'flags' does not declare")
        for who in scene.npcs:
            fight = scenes.get(who.lived)
            if who.lived and (fight is None or all(
                    a.name != who.name for a in fight.allies)):
                problems.append(f"scene {scene.id!r}: npc {who.name!r} lived through "
                                f"{who.lived!r}, which is not a fight with an ally of "
                                "that name")
        problems += [f"scene {scene.id!r}: {a.id!r} is about {a.who!r}, who is not an npc here"
                     for a in scene.affordances
                     if a.who and all(n.name != a.who for n in scene.npcs)]
        off = scene.ambush.unless if scene.ambush else ""
        problems += [f"scene {scene.id!r}: {f.name!r} puts up flag {f.spared!r}, which "
                     "'flags' does not declare"
                     for f in scene.foes if f.spared and f.spared not in flags]
        for ally in scene.allies:
            for what in filter(None, (ally.comes_if, ally.unless)):
                if what == scene.id or (what not in flags and what not in scenes):
                    problems.append(
                        f"scene {scene.id!r}: {ally.name!r} waits on {what!r}, which is "
                        "neither a flag nor another scene")
        problems += [f"scene {scene.id!r}: {o.what!r} waits on {o.comes_if!r}, which is "
                     "neither a flag nor another scene" for o in scene.obstacles
                     if o.comes_if and (o.comes_if == scene.id or (
                         o.comes_if not in flags and o.comes_if not in scenes))]
        if off and off not in flags and off not in scenes:
            problems.append(
                f"scene {scene.id!r}: its ambush is off for {off!r}, which is "
                "neither a scene nor a declared flag")

    timeline = tuple(
        t for t in (
            _as_timed(r, f"timeline entry {i + 1}", problems)
            for i, r in enumerate(raw.get("timeline", ()) or ())
        ) if t is not None
    )
    unquiet = tuple(
        t for t in (
            read_unquiet(r, f"unquiet {i + 1}", problems)
            for i, r in enumerate(raw.get("unquiet", ()) or ())
        ) if t is not None)
    deadlines = tuple(
        d for i, r in enumerate(raw.get("deadlines", ()) or ())
        if (d := read_deadline(r, f"deadline {i + 1}", scenes, problems)))
    town = read_town(raw.get("town"), scenes, problems)
    plan = read_plan(raw.get("plan"), scenes, problems)
    broken = [e.scene for t in unquiet for e in t.events if e.scene]
    for named in {*broken, *(s for t in unquiet for s in (*t.where, *t.after)),
                  *(a.before for t in unquiet for e in t.events if e.sells
                    for a in e.sells.answers if a.before)}:
        if named not in scenes:
            problems.append(f"unquiet: {named!r} is not a scene")
        elif named in broken and scenes[named].exits and not (
                town and named in town.roaming):
            problems.append(f"scene {named!r}: breaks a rest, so it has no "
                            "exits: the party goes on as it was")
    for named in {to for t in unquiet for e in t.events if e.calls
                  for _at, to in e.calls.rooms}:
        if named not in scenes or scenes[named].kind != "combat":
            problems.append(f"unquiet: {named!r} is called out and is not a fight")
    for one in scenes.values():
        for item in one.learns:
            if item.at > one.needs:
                problems.append(
                    f"scene {one.id!r}: something is learned at {item.at} "
                    f"successes and the challenge ends at {one.needs}")
        for item in one.cost:
            if item.least is not None and item.least >= one.needs:
                problems.append(
                    f"scene {one.id!r}: a cost starts at {item.least} "
                    f"successes and {one.needs} wins, so it is never charged")
            if not item.scene:
                continue
            hit = scenes.get(item.scene)
            if hit is None or not hit.complexity or hit.id == one.id:
                problems.append(
                    f"scene {one.id!r}: a {item.what} cost lands on "
                    f"{item.scene!r}, which is not another challenge here")
            elif (item.what == "success" and hit.most is not None
                    and hit.most < hit.needs + item.each):
                problems.append(
                    f"scene {one.id!r}: a success cost makes {item.scene!r} "
                    f"want {hit.needs + item.each} and its skills allow "
                    f"{hit.most}, so it could never be won")
    for i, entry in enumerate(timeline):
        where = f"timeline entry {i + 1}"
        if entry.scene not in scenes:
            problems.append(
                f"{where}: fires {entry.scene!r}, which is not a scene"
            )
        # **`unless` is a scene id or a flag, and a typo in it is the worst
        # kind of mistake here**: an entry whose cancel condition can never
        # be true is an inevitable event wearing an escape hatch, and it
        # would play as though the party simply never managed to stop it.
        if entry.unless and entry.unless not in scenes and entry.unless not in flags:
            problems.append(
                f"{where}: unless {entry.unless!r} is neither a scene nor a "
                "declared flag, so nothing could ever cancel this entry"
            )

    # Unreachable scenes are reported, not refused: a converter working through
    # a long module has half a graph for a while, and `--validate` is the tool
    # that should tell them which half.
    #
    # **A timeline's own scenes are roots.** Nothing exits to them by
    # construction -- that is what being on the clock means -- so without
    # this every timed event reported "nothing leads to it" and the one
    # genuine orphan would be lost among them.
    for one in scenes.values():
        if one.beaten and (one.beaten.to not in scenes or one.beaten.to == one.id):
            problems.append(f"scene {one.id!r}: those beaten here wake in "
                            f"{one.beaten.to!r}, which is no other scene")
    if start in scenes:
        roots = [start, *(t.scene for t in timeline if t.scene in scenes),
                 *(s for s in broken if s in scenes)]
        if town:
            roots += [*town.roaming, town.out, *(s for p in town.places for s in p.scenes)]
        seen, stack = set(roots), list(roots)
        while stack:
            here = scenes[stack.pop()]
            onward = [*here.exits, here.on_success, here.on_failure]
            onward += [a.leads_to for a in here.affordances]
            onward += [d.to for d in here.doors]
            onward += [here.beaten.to] if here.beaten else []
            for exit_id in onward:
                if exit_id in scenes and exit_id not in seen:
                    seen.add(exit_id)
                    stack.append(exit_id)
        for orphan in order:
            if orphan not in seen:
                problems.append(f"scene {orphan!r}: nothing leads to it")

    # **A challenge no harder than the party is numerous.** DMG2:
    #
    # > *As a guideline, make skill challenge complexity no higher than 1
    # > above the number of characters in the party.*
    #
    # So a party of two should not face a complexity-4 challenge. Checked
    # here rather than in `_as_scene` because the party size is the
    # module's and a scene does not know it -- which is why the harder
    # refusal (a complexity outside the table) has existed for longer than
    # this easier one. #939.
    quests = tuple(
        q for q in (
            _as_quest(r, f"quest {i + 1}", problems)
            for i, r in enumerate(raw.get("quests", ()) or ())
        ) if q is not None
    )
    by_id = {q.id: q for q in quests}
    if len(by_id) != len(quests):
        problems.append("the module names the same quest twice")
    affordances = {
        a.id for s in scenes.values() for a in s.affordances
    }
    for scene in scenes.values():
        for ally in scene.allies:
            before = scenes.get(ally.lived)
            if ally.lived and (
                    before is None or before is scene or not ally.name
                    or ally.name not in {a.name for a in before.allies}):
                problems.append(
                    f"scene {scene.id!r}: {ally.name!r} lived through "
                    f"{ally.lived!r}, which is not an earlier fight with "
                    "an ally of that name")
    for quest in quests:
        where = f"quest {quest.id!r}"
        if quest.done_when not in scenes and quest.done_when not in affordances:
            problems.append(
                f"{where}: `done_when` is {quest.done_when!r}, which is "
                "neither a scene nor an affordance in this module"
            )
        if quest.offered_by and quest.offered_by not in scenes:
            problems.append(
                f"{where}: `offered_by` is {quest.offered_by!r}, which is "
                "not a scene in this module"
            )
        # **The trivially redundant case.** DMG2: *"don't reward the
        # characters twice for the same actions [...] 'defeat ten
        # encounters of your level' isn't a quest."* A quest finished by
        # the very scene that grants it is paid for arriving, which is the
        # clearest instance and the only one checkable without walking
        # every path. The general case -- a goal the scenes it spans
        # satisfy anyway -- is a reachability question and is left on the
        # issue.
        if quest.offered_by and quest.offered_by == quest.done_when:
            problems.append(
                f"{where}: granted and completed by the same scene "
                f"{quest.done_when!r}, so it pays the party for arriving"
            )
        fight = scenes.get(quest.done_when)
        if quest.keeps and (fight is None or quest.keeps not in
                            {a.name for a in fight.allies}):
            problems.append(
                f"{where}: keeps {quest.keeps!r}, who is not an ally in "
                f"{quest.done_when!r}, so nothing could tell if they lived")
        for other in quest.fails:
            if other not in by_id:
                problems.append(
                    f"{where}: fails {other!r}, which is not a quest in "
                    "this module"
                )
            elif other == quest.id:
                problems.append(f"{where}: fails itself")

    for scene in scenes.values():
        if bad := sorted({q for r in scene.read_if
                          for q in (*r.done, *r.undone, *r.among)} - set(by_id)):
            problems.append(f"scene {scene.id!r}: read_if names {bad}, not a "
                            "quest in this module")
        if bad := sorted({q for a in scene.affordances
                          for q in (a.if_done, a.unless_done) if q} - set(by_id)):
            problems.append(f"scene {scene.id!r}: an affordance waits on {bad}, "
                            "not a quest in this module")
        if scene.ambush and scene.ambush.told and scene.warned is None:
            problems.append(f"scene {scene.id!r}: its ambush waits to be told, "
                            "and it has no warned to say by whom")
        if scene.warned and (scene.kind != "combat" or scene.id in scene.warned.by):
            problems.append(f"scene {scene.id!r}: warned is for a fight, and by "
                            "an earlier one")
        warned = scene.warned
        if warned and (warned.join or warned.who) and all(
                one in scenes and scenes[one].kind == "skill_challenge"
                for one in warned.by):
            problems.append(f"scene {scene.id!r}: warned by a talk alone, so "
                            "nobody ran who could join or bring word")
        for one in warned.by if warned else ():
            if one in scenes and scenes[one].kind == "skill_challenge":
                continue
            if one not in scenes or not any(
                    w.how == "runs" and warned and warned.brings(f.name)
                    for f in scenes[one].foes if f.quits
                    for w in f.quits.when):
                problems.append(f"scene {scene.id!r}: warned by {one!r}, where "
                                "nobody ever runs")
        if scene.night_after and not scene.no_night:
            problems.append(
                f"scene {scene.id!r}: night_after says when a night is safe "
                "again, and no_night does not refuse one")
        if bad := [x for x in scene.night_after
                   if x not in scenes or scenes[x].kind != "combat"]:
            problems.append(
                f"scene {scene.id!r}: night_after names {', '.join(bad)}, "
                "which is not a fight here")

    size = int(raw.get("party_size", 4) or 4)
    for scene in scenes.values():
        # No `kind != "skill_challenge"` guard: `complexity` is in every
        # other kind's `unused` list, so a non-challenge scene is refused
        # for carrying one at all and always has 0 here. A plant that
        # removed the guard changed nothing -- sixth dead guard of this
        # shape on this branch.
        if scene.complexity > size + 1:
            problems.append(
                f"scene {scene.id!r}: complexity {scene.complexity} for a "
                f"party of {size} -- the printed guideline is no higher "
                f"than one above the party's number, so {size + 1} is the "
                "most this module should ask for"
            )

    level = raw.get("party_level", 1)
    if not isinstance(level, int) or not 1 <= level <= 30:
        problems.append(f"party_level must be 1-30, got {level!r}")
        level = 1

    if problems:
        raise ModuleError(path, problems)
    return Module(
        id=module_id, scenes=scenes, start=start,
        party_level=level,
        party_size=size,
        edition=str(raw.get("edition", "")).strip(),
        flags=flags,
        cast=cast_list,
        quests=quests,
        timeline=timeline,
        unquiet=unquiet, deadlines=deadlines, town=town, plan=plan,
    )


def load(path: str | Path) -> Module:
    """Read and validate a module file.

    **A missing file raises `ModuleError`, not `SystemExit`.** It used to
    raise the latter, and that was the odd one out in this function's own
    body -- bad JSON and a non-object top level both raise `ModuleError`
    three lines below. `SystemExit` inherits from `BaseException`, so it
    passes through every ordinary handler: `api/app.py`'s story route
    guards this exact case with `except (OSError, ModuleError)` and could
    not catch it, and a web client asking for a module that is not there
    took the request down instead of being told. #1852.

    A library has no standing to end the process. `play.py` already wraps
    both of its `load` calls in `except ModuleError` and prints, which is
    where a message to a terminal belongs.
    """
    path = Path(path)
    if not path.exists():
        raise ModuleError(path, ["the file is missing"])
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise ModuleError(path, [f"not valid JSON: {exc}"]) from exc
    if not isinstance(raw, dict):
        raise ModuleError(path, ["the top level must be an object"])
    from .floors import laid  # it reads scenes, and this makes them

    return laid(parse(raw, path))
